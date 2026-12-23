import argparse
import json
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app import cli
from app.core.config import Settings
from app.people import erasure
from tests.auth_helpers import bearer_for_role, make_session
from tests.factories import (
    add_application_person,
    add_tenancy_tenant,
    audit_rows,
    create_agency,
    create_application,
    create_application_check,
    create_landlord_link,
    create_listing,
    create_membership,
    create_property,
    create_tenancy,
    create_user,
    set_last_login,
)
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
NAME = "Amelia Grant"


@pytest.fixture(autouse=True)
def _no_retry_delay(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(erasure, "RETRY_DELAYS_SECONDS", (0.0, 0.0, 0.0))


@pytest.fixture
async def admin(
    idp: FakeIdentityProvider, issuer: FakeIssuer, migrator_engine: AsyncEngine
) -> dict[str, Any]:
    return await bearer_for_role(issuer, idp, migrator_engine, "agency_admin")


async def _person(engine: AsyncEngine, agency: UUID) -> dict[str, Any]:
    """An applicant with a rejected and a withdrawn application, a joint-applicant row on
    someone else's application, a row matching their email only, and a draft-tenancy invite."""
    email = f"amelia-{uuid4().hex[:8]}@example.com"
    sub = f"sub-{uuid4()}"
    user = await create_user(engine, email=email, sub=sub, full_name=NAME)
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE users SET phone = '07700 900123' WHERE id = :u"), {"u": user}
        )
    await create_membership(engine, agency, user, "applicant")
    prop = await create_property(engine, agency, address_line1="15 Alder Court")
    listing = await create_listing(engine, agency, prop, status="published")
    rejected = await create_application(
        engine,
        agency,
        listing,
        user,
        status="rejected",
        lead_full_name=NAME,
        lead_email=email,
        decision_reason="Poor references from a named landlord",
    )
    withdrawn = await create_application(
        engine, agency, listing, user, status="withdrawn", lead_full_name=NAME, lead_email=email
    )
    joint = await add_application_person(
        engine,
        agency,
        rejected,
        kind="joint_applicant",
        full_name="Sam Grant",
        email="sam@example.com",
        employment_status="employed",
        annual_income_pence=3000000,
    )
    await create_application_check(
        engine, agency, joint, "right_to_rent", status="failed", checked_by=user
    )
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        await conn.execute(
            text(
                "UPDATE application_checks SET note = 'Visa expired' "
                "WHERE application_person_id = :p"
            ),
            {"p": joint},
        )
        await conn.execute(
            text("UPDATE applications SET message = 'Hello', pets_detail = 'A cat' WHERE id = :a"),
            {"a": rejected},
        )
    someone = await create_user(engine)
    other_app = await create_application(engine, agency, listing, someone, status="rejected")
    as_joint = await add_application_person(
        engine,
        agency,
        other_app,
        kind="joint_applicant",
        full_name=NAME,
        user_id=user,
        email=email,
        employment_status="student",
    )
    await create_application_check(
        engine, agency, as_joint, "right_to_rent", status="failed", checked_by=someone
    )
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        await conn.execute(
            text(
                "UPDATE application_checks SET note = 'Own note' WHERE application_person_id = :p"
            ),
            {"p": as_joint},
        )
    by_email = await add_application_person(
        engine, agency, other_app, kind="occupier", full_name="A. Grant", email=email.upper()
    )
    draft = await create_tenancy(engine, agency, await create_property(engine, agency))
    invite = await add_tenancy_tenant(
        engine, agency, draft, invite_full_name=NAME, invite_email=email, is_lead=True
    )
    return {
        "user": user,
        "sub": sub,
        "email": email,
        "rejected": rejected,
        "withdrawn": withdrawn,
        "joint": joint,
        "as_joint": as_joint,
        "someone": someone,
        "by_email": by_email,
        "invite": invite,
        "other_app": other_app,
    }


async def test_person_record_lists_only_this_agency(
    client: AsyncClient,
    admin: dict[str, Any],
    migrator_engine: AsyncEngine,
) -> None:
    agency = admin["agency"]
    p = await _person(migrator_engine, agency)
    other = await create_agency(migrator_engine)
    await create_membership(migrator_engine, other, p["user"], "tenant", status="removed")
    r = await client.get(f"/api/v1/people/{p['user']}", headers=admin["headers"])
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["full_name"], body["email"], body["phone"], body["erased"]) == (
        NAME,
        p["email"],
        "07700 900123",
        False,
    )
    assert body["memberships"] == [{"role_key": "applicant", "status": "active"}]
    assert {a["id"] for a in body["applications"]} == {
        str(p["rejected"]),
        str(p["withdrawn"]),
        str(p["other_app"]),
    }
    assert body["applications"][0]["property_address"].startswith("15 Alder Court")
    assert body["tenancies"] == []
    assert body["can_erase"] is True and body["erase_blockers"] == []


async def test_unknown_or_other_agency_person_is_not_found(
    client: AsyncClient, admin: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    other = await create_agency(migrator_engine)
    stranger = await create_user(migrator_engine)
    await create_membership(migrator_engine, other, stranger, "tenant")
    for user_id in (stranger, uuid4()):
        assert (
            await client.get(f"/api/v1/people/{user_id}", headers=admin["headers"])
        ).status_code == 404
        r = await client.post(
            f"/api/v1/people/{user_id}/erase",
            headers=admin["headers"],
            json={"confirm_name": "Test User"},
        )
        assert r.status_code == 404


async def test_staff_can_view_but_not_erase_and_landlord_cannot_view(
    client: AsyncClient,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    staff = await bearer_for_role(issuer, idp, migrator_engine, "agency_staff")
    agency = staff["agency"]
    p = await _person(migrator_engine, agency)
    seen = await client.get(f"/api/v1/people/{p['user']}", headers=staff["headers"])
    assert seen.status_code == 200 and seen.json()["can_erase"] is False
    r = await client.post(
        f"/api/v1/people/{p['user']}/erase", headers=staff["headers"], json={"confirm_name": NAME}
    )
    assert r.status_code == 403
    landlord = await bearer_for_role(issuer, idp, migrator_engine, "landlord", agency)
    assert (
        await client.get(f"/api/v1/people/{p['user']}", headers=landlord["headers"])
    ).status_code == 403
    denied = {
        d["action"] for d in await audit_rows(migrator_engine, agency) if d["outcome"] == "denied"
    }
    assert {"permission.personal_data.erase", "permission.people.view"} <= denied


async def test_erase_blanks_every_listed_field(
    client: AsyncClient,
    admin: dict[str, Any],
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    agency = admin["agency"]
    p = await _person(migrator_engine, agency)
    await set_last_login(migrator_engine, p["user"])
    r = await client.post(
        f"/api/v1/people/{p['user']}/erase",
        headers=admin["headers"],
        json={"confirm_name": f" {NAME} "},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["full_name"], body["email"], body["phone"], body["erased"]) == (
        "Erased person",
        None,
        None,
        True,
    )
    assert body["memberships"] == [] and body["erase_blockers"] == ["already_erased"]
    assert body["can_erase"] is False

    async with migrator_engine.connect() as conn:
        user = (
            await conn.execute(
                text(
                    "SELECT full_name, phone, email::text, erased_at, last_login_at "
                    "FROM users WHERE id = :u"
                ),
                {"u": p["user"]},
            )
        ).one()
        people = (
            await conn.execute(
                text(
                    "SELECT id, full_name, email, employment_status, annual_income_pence "
                    "FROM application_people WHERE application_id = ANY(:a) OR user_id = :u "
                    "OR id = :e"
                ),
                {"a": [p["rejected"], p["withdrawn"]], "u": p["user"], "e": p["by_email"]},
            )
        ).all()
        apps = (
            await conn.execute(
                text(
                    "SELECT id, message, pets_detail, decision_reason, erased_at, status "
                    "FROM applications WHERE id = ANY(:a)"
                ),
                {"a": [p["rejected"], p["withdrawn"]]},
            )
        ).all()
        note = (
            await conn.execute(
                text("SELECT note FROM application_checks WHERE application_person_id = :p"),
                {"p": p["joint"]},
            )
        ).scalar_one()
        invite = (
            await conn.execute(
                text("SELECT invite_full_name, invite_email FROM tenancy_tenants WHERE id = :i"),
                {"i": p["invite"]},
            )
        ).one()
        memberships = (
            (
                await conn.execute(
                    text("SELECT status FROM memberships WHERE user_id = :u AND agency_id = :a"),
                    {"u": p["user"], "a": agency},
                )
            )
            .scalars()
            .all()
        )
    assert (user[0], user[1], user[2]) == ("", None, f"erased+{p['user']}@invalid") and user[3]
    assert user[4] is None  # when they last signed in goes too (spec 12)
    assert {row[0] for row in people} >= {p["joint"], p["as_joint"], p["by_email"]}
    assert all(row[1:] == ("", None, None, None) for row in people)
    for _id, message, pets, reason, erased_at, status in apps:
        assert (message, pets) == (None, None) and erased_at is not None
        assert reason == ("" if status == "rejected" else None)
    async with migrator_engine.connect() as conn:
        own_note = (
            await conn.execute(
                text("SELECT note FROM application_checks WHERE application_person_id = :p"),
                {"p": p["as_joint"]},
            )
        ).scalar_one()
    assert note is None and own_note is None and tuple(invite) == ("", "")
    assert set(memberships) == {"removed"}
    assert idp.disabled == [p["sub"]]
    erase = (await audit_rows(migrator_engine, agency, "person.erase"))[-1]
    assert erase["target_id"] == str(p["user"]) and erase["target_type"] == "person"
    assert erase["metadata"] == {
        "applications_erased": 2,
        "viewings_erased": 0,
        "agreements_kept": 0,
        "invites_erased": 1,
        "memberships_removed": 1,
        "notifications_deleted": 0,
        "messages_kept": 0,
    }
    assert await audit_rows(migrator_engine, agency, "person.erase.idp_disable") == []
    # Erased people render as "Erased person" in lists.
    listed = await client.get("/api/v1/applications", headers=admin["headers"])
    names = {i["id"]: i["lead_name"] for i in listed.json()["items"]}
    assert names[str(p["rejected"])] == "Erased person"


@pytest.mark.parametrize(
    "blocker",
    [
        "active_tenancy",
        "open_application",
        "open_application_email_only",
        "other_agency",
        "other_agency_pending",
        "staff_member",
    ],
)
async def test_erase_refusals(
    client: AsyncClient,
    admin: dict[str, Any],
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    blocker: str,
) -> None:
    agency = admin["agency"]
    user = await create_user(migrator_engine, full_name=NAME)
    await create_membership(migrator_engine, agency, user, "tenant")
    if blocker == "active_tenancy":
        tenancy = await create_tenancy(
            migrator_engine, agency, await create_property(migrator_engine, agency), status="active"
        )
        await add_tenancy_tenant(migrator_engine, agency, tenancy, user_id=user, is_lead=True)
    elif blocker == "open_application":
        listing = await create_listing(
            migrator_engine,
            agency,
            await create_property(migrator_engine, agency),
            status="published",
        )
        await create_application(migrator_engine, agency, listing, user, status="under_review")
    elif blocker == "open_application_email_only":
        listing = await create_listing(
            migrator_engine,
            agency,
            await create_property(migrator_engine, agency),
            status="published",
        )
        app_id = await create_application(
            migrator_engine,
            agency,
            listing,
            await create_user(migrator_engine),
            status="under_review",
        )
        async with migrator_engine.connect() as conn:
            email = (
                await conn.execute(text("SELECT email::text FROM users WHERE id = :u"), {"u": user})
            ).scalar_one()
        email_only = await add_application_person(
            migrator_engine, agency, app_id, kind="occupier", full_name="Occ", email=email.upper()
        )
    elif blocker.startswith("other_agency"):
        # Access the person accepted elsewhere, also when it was removed and is being given
        # back (waiting again, but once theirs). A row they never accepted is not a blocker:
        # see test_erasure_strangers.py (spec 12, D60).
        status = "pending" if blocker.endswith("pending") else "active"
        await create_membership(
            migrator_engine,
            await create_agency(migrator_engine),
            user,
            "tenant",
            status=status,
            accepted=True,
        )
    elif blocker == "staff_member":
        await create_membership(migrator_engine, agency, user, "agency_staff", status="pending")
    expected = (
        "other_agency"
        if blocker.startswith("other_agency")
        else "open_application"
        if blocker.startswith("open_application")
        else blocker
    )
    seen = (await client.get(f"/api/v1/people/{user}", headers=admin["headers"])).json()
    assert seen["erase_blockers"] == [expected] and seen["can_erase"] is False
    r = await client.post(
        f"/api/v1/people/{user}/erase", headers=admin["headers"], json={"confirm_name": NAME}
    )
    assert r.status_code == 409
    assert erasure.BLOCKER_TEXT[expected] in r.json()["detail"]
    assert idp.disabled == []
    if blocker == "open_application_email_only":
        async with migrator_engine.connect() as conn:
            row = (
                await conn.execute(
                    text("SELECT full_name FROM application_people WHERE id = :i"),
                    {"i": email_only},
                )
            ).scalar_one()
        assert row == "Occ"


async def test_erase_needs_the_exact_current_name_and_only_once(
    client: AsyncClient, admin: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    p = await _person(migrator_engine, admin["agency"])
    url = f"/api/v1/people/{p['user']}/erase"
    wrong = await client.post(url, headers=admin["headers"], json={"confirm_name": "amelia grant"})
    assert wrong.status_code == 400
    assert (
        await client.post(url, headers=admin["headers"], json={"confirm_name": NAME})
    ).status_code == 200
    again = await client.post(url, headers=admin["headers"], json={"confirm_name": NAME})
    assert again.status_code == 409
    assert again.json()["detail"] == (
        "This person's data can't be erased: their personal data has already been erased"
    )


async def test_identity_disable_is_retried_then_succeeds(
    client: AsyncClient,
    admin: dict[str, Any],
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    p = await _person(migrator_engine, admin["agency"])
    idp.disable_failures = 3  # first attempt and two retries fail, the last retry works
    r = await client.post(
        f"/api/v1/people/{p['user']}/erase", headers=admin["headers"], json={"confirm_name": NAME}
    )
    assert r.status_code == 200
    assert idp.disabled == [p["sub"]] and idp.disable_failures == 0
    assert await audit_rows(migrator_engine, admin["agency"], "person.erase.idp_disable") == []


async def test_identity_disable_final_failure_is_audited_and_retried_by_cli(
    client: AsyncClient,
    admin: dict[str, Any],
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    settings: Settings,
    capsys: pytest.CaptureFixture[str],
) -> None:
    agency = admin["agency"]
    p = await _person(migrator_engine, agency)
    idp.disable_failures = 4
    r = await client.post(
        f"/api/v1/people/{p['user']}/erase", headers=admin["headers"], json={"confirm_name": NAME}
    )
    assert r.status_code == 200 and r.json()["erased"] is True  # the erasure itself committed
    assert idp.disabled == []
    failed = await audit_rows(migrator_engine, agency, "person.erase.idp_disable")
    assert [(f["outcome"], f["target_id"]) for f in failed] == [("denied", str(p["user"]))]

    await cli._run(
        argparse.Namespace(command="retry-erasure-disable", user_id=p["user"]), settings, idp=idp
    )
    assert json.loads(capsys.readouterr().out) == {"user_id": str(p["user"]), "disabled": True}
    assert idp.disabled == [p["sub"]]
    async with migrator_engine.connect() as conn:
        global_row = (
            await conn.execute(
                text(
                    "SELECT outcome FROM audit_log WHERE agency_id IS NULL "
                    "AND action = 'person.erase.idp_disable' AND target_id = :t"
                ),
                {"t": str(p["user"])},
            )
        ).scalar_one()
    assert global_row == "allowed"


async def test_cli_retry_refuses_a_person_who_was_not_erased(
    migrator_engine: AsyncEngine, settings: Settings, idp: FakeIdentityProvider
) -> None:
    user = await create_user(migrator_engine)
    with pytest.raises(erasure.RetryRefused, match="not been erased"):
        await cli._run(
            argparse.Namespace(command="retry-erasure-disable", user_id=user), settings, idp=idp
        )
    with pytest.raises(erasure.RetryRefused, match="no such user"):
        await cli._run(
            argparse.Namespace(command="retry-erasure-disable", user_id=uuid4()), settings, idp=idp
        )


def test_cli_main_reports_a_refused_retry_on_stderr(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def refuse(args: argparse.Namespace, s: Settings) -> None:
        raise erasure.RetryRefused("this person has not been erased; nothing to retry")

    monkeypatch.setattr(cli, "_run", refuse)
    monkeypatch.setattr("sys.argv", ["app.cli", "retry-erasure-disable", str(uuid4())])
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 1
    assert "not been erased" in capsys.readouterr().err


async def test_other_agency_function_needs_scope_and_answers_only_a_boolean(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    a, b = await create_agency(migrator_engine), await create_agency(migrator_engine)
    user = await create_user(migrator_engine)
    await create_membership(migrator_engine, a, user, "applicant")
    await create_membership(migrator_engine, b, user, "tenant")
    # Someone a third workspace listed and who never accepted there: not "another agency".
    listed = await create_user(migrator_engine)
    await create_membership(migrator_engine, a, listed, "applicant")
    await create_membership(migrator_engine, b, listed, "tenant", status="pending")
    async with app_engine.begin() as conn:
        unscoped = (
            await conn.execute(text("SELECT person_other_agency_membership(:u)"), {"u": user})
        ).scalar_one()
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(a)})
        scoped = (
            await conn.execute(text("SELECT person_other_agency_membership(:u)"), {"u": user})
        ).scalar_one()
        never_accepted = (
            await conn.execute(text("SELECT person_other_agency_membership(:u)"), {"u": listed})
        ).scalar_one()
        assert never_accepted is False
        # app_user itself still cannot read agency B's memberships.
        visible_b = (
            await conn.execute(
                text("SELECT count(*) FROM memberships WHERE agency_id = :b"), {"b": b}
            )
        ).scalar_one()
    assert (unscoped, scoped, visible_b) == (False, True, 0)


async def test_other_agency_function_works_for_a_non_superuser_owner(
    migrator_engine: AsyncEngine,
) -> None:
    """The test migrator is a superuser; RDS's is not. Prove the owner policy is what makes the
    function work for an owner that is subject to row-level security."""
    a, b = await create_agency(migrator_engine), await create_agency(migrator_engine)
    user = await create_user(migrator_engine)
    await create_membership(migrator_engine, a, user, "applicant")
    await create_membership(migrator_engine, b, user, "tenant")
    call = text("SELECT person_other_agency_membership(:u)")
    async with migrator_engine.connect() as conn:
        trans = await conn.begin()
        try:
            await conn.execute(text("CREATE ROLE b12_fn_owner NOSUPERUSER NOBYPASSRLS NOLOGIN"))
            await conn.execute(text("GRANT app_migrator TO b12_fn_owner"))
            await conn.execute(text("GRANT SELECT ON memberships TO b12_fn_owner"))
            await conn.execute(text("GRANT USAGE ON SCHEMA public TO b12_fn_owner"))
            await conn.execute(
                text("ALTER FUNCTION person_other_agency_membership(uuid) OWNER TO b12_fn_owner")
            )
            await conn.execute(text("SET LOCAL ROLE app_user"))
            await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(a)})
            assert (await conn.execute(call, {"u": user})).scalar_one() is True

            # RED: without the owner policy the non-superuser owner cannot see the other agency
            await conn.execute(text("RESET ROLE"))
            await conn.execute(text("DROP POLICY memberships_owner_select ON memberships"))
            await conn.execute(text("SET LOCAL ROLE app_user"))
            assert (await conn.execute(call, {"u": user})).scalar_one() is False
        finally:
            await trans.rollback()


async def test_visibility_through_landlord_link_or_tenancy_tenant_only(
    client: AsyncClient, admin: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    agency = admin["agency"]
    prop = await create_property(migrator_engine, agency)
    landlord = await create_user(migrator_engine)
    await create_landlord_link(migrator_engine, agency, prop, landlord)
    tenant = await create_user(migrator_engine)
    tenancy = await create_tenancy(migrator_engine, agency, prop)
    await add_tenancy_tenant(migrator_engine, agency, tenancy, user_id=tenant, is_lead=True)
    for user in (landlord, tenant):
        r = await client.get(f"/api/v1/people/{user}", headers=admin["headers"])
        assert r.status_code == 200, r.text
    assert (
        len(
            (await client.get(f"/api/v1/people/{tenant}", headers=admin["headers"])).json()[
                "tenancies"
            ]
        )
        == 1
    )


async def test_other_agency_applications_and_tenancies_are_not_listed(
    client: AsyncClient, admin: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    agency = admin["agency"]
    user = await create_user(migrator_engine)
    await create_membership(migrator_engine, agency, user, "tenant")
    other = await create_agency(migrator_engine)
    other_prop = await create_property(migrator_engine, other)
    other_listing = await create_listing(migrator_engine, other, other_prop, status="published")
    await create_application(migrator_engine, other, other_listing, user, status="rejected")
    other_tenancy = await create_tenancy(migrator_engine, other, other_prop)
    await add_tenancy_tenant(migrator_engine, other, other_tenancy, user_id=user, is_lead=True)
    body = (await client.get(f"/api/v1/people/{user}", headers=admin["headers"])).json()
    assert body["applications"] == [] and body["tenancies"] == []


async def test_retry_erasure_disable_connects_as_app_user(
    monkeypatch: pytest.MonkeyPatch, settings: Settings, idp: FakeIdentityProvider
) -> None:
    urls: list[str] = []
    real = cli.create_async_engine

    def spy(url: str, **kw: Any) -> AsyncEngine:
        urls.append(url)
        return real(url, **kw)

    monkeypatch.setattr(cli, "create_async_engine", spy)
    with pytest.raises(erasure.RetryRefused):
        await cli._run(
            argparse.Namespace(command="retry-erasure-disable", user_id=uuid4()), settings, idp=idp
        )
    assert urls == [settings.database_url] and "retry-erasure-disable" in cli.APP_USER_COMMANDS


async def test_unexpected_provider_error_still_returns_the_completed_erasure(
    client: AsyncClient,
    admin: dict[str, Any],
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def boom(sub: str) -> None:
        raise RuntimeError("provider exploded")

    monkeypatch.setattr(idp, "disable_user", boom)
    p = await _person(migrator_engine, admin["agency"])
    r = await client.post(
        f"/api/v1/people/{p['user']}/erase", headers=admin["headers"], json={"confirm_name": NAME}
    )
    assert r.status_code == 200 and r.json()["erased"] is True
    rows = await audit_rows(migrator_engine, admin["agency"], "person.erase.idp_disable")
    assert [row["outcome"] for row in rows] == ["denied"]


async def test_erased_users_existing_sessions_are_cut_off(
    client: AsyncClient,
    app: FastAPI,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    agency = (await bearer_for_role(issuer, idp, migrator_engine, "agency_admin"))["agency"]
    sub = f"sub-{uuid4()}"
    user = await create_user(migrator_engine, sub=sub)
    membership = await create_membership(migrator_engine, agency, user, "applicant")
    sid, _ = await make_session(app, user_id=user, sub=sub, membership_id=membership)
    bearer = await bearer_for_role(issuer, idp, migrator_engine, "applicant", agency, user)
    client.cookies.set("session", sid)
    assert (await client.get("/api/v1/auth/me")).status_code == 200
    assert (await client.get("/api/v1/auth/me", headers=bearer["headers"])).status_code == 200
    async with migrator_engine.begin() as conn:
        await conn.execute(text("UPDATE users SET erased_at = now() WHERE id = :u"), {"u": user})
    assert (await client.get("/api/v1/auth/me")).status_code == 401
    assert await app.state.session_store.get(sid) is None
    client.cookies.clear()
    assert (await client.get("/api/v1/auth/me", headers=bearer["headers"])).status_code == 401


async def _invite_only_person(engine: AsyncEngine, agency: UUID, draft: UUID) -> dict[str, Any]:
    """A known applicant who is also an invite row (by email) on the given draft."""
    email = f"inv-{uuid4().hex[:8]}@example.com"
    user = await create_user(engine, email=email, full_name="Invite Person")
    await create_membership(engine, agency, user, "applicant")
    await add_tenancy_tenant(
        engine, agency, draft, invite_full_name="Invite Person", invite_email=email
    )
    return {"user": user, "email": email}


async def test_erasing_two_invite_people_in_one_draft(
    client: AsyncClient, admin: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    """Final review I3: blanked invite rows must not collide on the unique invite index."""
    agency = admin["agency"]
    draft = await create_tenancy(
        migrator_engine, agency, await create_property(migrator_engine, agency)
    )
    x = await _invite_only_person(migrator_engine, agency, draft)
    y = await _invite_only_person(migrator_engine, agency, draft)
    for who in (x, y):
        r = await client.post(
            f"/api/v1/people/{who['user']}/erase",
            headers=admin["headers"],
            json={"confirm_name": "Invite Person"},
        )
        assert r.status_code == 200, r.text
    async with migrator_engine.connect() as conn:
        emails = (
            (
                await conn.execute(
                    text("SELECT invite_email FROM tenancy_tenants WHERE tenancy_id = :t"),
                    {"t": draft},
                )
            )
            .scalars()
            .all()
        )
    assert emails == ["", ""]


async def test_person_without_a_name_is_confirmed_by_email(
    client: AsyncClient, admin: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    """Final review I4: self sign-up leaves full_name blank; erasure confirms with the email."""
    agency = admin["agency"]
    email = f"Nameless-{uuid4().hex[:8]}@Example.com"
    user = await create_user(migrator_engine, email=email, full_name="")
    await create_membership(migrator_engine, agency, user, "applicant")
    named = await create_user(migrator_engine, full_name=NAME)
    await create_membership(migrator_engine, agency, named, "applicant")

    person = (await client.get(f"/api/v1/people/{user}", headers=admin["headers"])).json()
    assert person["erase_confirm_with"] == "email" and person["can_erase"] is True
    assert (await client.get(f"/api/v1/people/{named}", headers=admin["headers"])).json()[
        "erase_confirm_with"
    ] == "full_name"

    url = f"/api/v1/people/{user}/erase"
    for typed in ("", " ", "someone@example.com"):
        r = await client.post(url, headers=admin["headers"], json={"confirm_name": typed})
        assert r.status_code in (400, 422), (typed, r.text)
    r = await client.post(
        url, headers=admin["headers"], json={"confirm_name": f"  {email.lower()}  "}
    )
    assert r.status_code == 200, r.text
    # A named person still needs the name, not the email.
    named_email = (await client.get(f"/api/v1/people/{named}", headers=admin["headers"])).json()[
        "email"
    ]
    r = await client.post(
        f"/api/v1/people/{named}/erase",
        headers=admin["headers"],
        json={"confirm_name": named_email},
    )
    assert r.status_code == 400


async def test_erasure_keeps_the_purge_date_of_applications_already_purged(
    client: AsyncClient, admin: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    """Final review M3: erasure does not overwrite applications.erased_at set by retention."""
    p = await _person(migrator_engine, admin["agency"])
    async with migrator_engine.begin() as conn:
        purged_at = (
            await conn.execute(
                text(
                    "UPDATE applications SET erased_at = now() - interval '30 days' "
                    "WHERE id = :a RETURNING erased_at"
                ),
                {"a": p["withdrawn"]},
            )
        ).scalar_one()
    r = await client.post(
        f"/api/v1/people/{p['user']}/erase", headers=admin["headers"], json={"confirm_name": NAME}
    )
    assert r.status_code == 200, r.text
    async with migrator_engine.connect() as conn:
        rows = dict(
            (
                await conn.execute(
                    text("SELECT id, erased_at FROM applications WHERE id IN (:w, :r)"),
                    {"w": p["withdrawn"], "r": p["rejected"]},
                )
            ).all()
        )
    assert rows[p["withdrawn"]] == purged_at
    assert rows[p["rejected"]] is not None and rows[p["rejected"]] > purged_at
