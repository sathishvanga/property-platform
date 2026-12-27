import asyncio
import uuid
from datetime import date, timedelta
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import login_as, me
from tests.factories import (
    audit_rows,
    create_agency,
    create_landlord_link,
    create_listing,
    create_membership,
    create_property,
    create_self_managed_workspace,
    create_user,
    make_operator,
    random_slug,
)
from tests.oidc_fakes import FakeCognito, FakeIssuer

pytestmark = pytest.mark.integration


async def _published(engine: AsyncEngine, **kw: Any) -> dict[str, Any]:
    agency = await create_agency(engine)
    prop = await create_property(engine, agency, jurisdiction=kw.pop("jurisdiction", "england"))
    slug = random_slug()
    listing = await create_listing(
        engine, agency, prop, slug=slug, status=kw.pop("status", "published"), **kw
    )
    return {"agency": agency, "property": prop, "listing": listing, "slug": slug}


async def _applicant(client: AsyncClient, cognito: FakeCognito) -> dict[str, Any]:
    """A brand-new self-signed-up user: a user-only session with no memberships."""
    sub, email = f"sub-{uuid.uuid4()}", f"amelia-{uuid.uuid4().hex[:8]}@example.com"
    r = await login_as(client, cognito, sub=sub, email=email, name="Amelia Grant")
    assert r.status_code == 302
    body = await me(client)
    assert body["memberships"] == []
    return {"sub": sub, "email": email, "h": {"X-CSRF-Token": body["csrf_token"]}}


def _form(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "move_in_date": (date.today() + timedelta(days=30)).isoformat(),
        "children_count": 1,
        "has_pets": True,
        "pets_detail": "One cat",
        "message": "We would love to rent the flat.",
        "lead": {
            "full_name": "Amelia Grant",
            "employment_status": "employed",
            "annual_income_pence": 4200000,
        },
        "joint_applicants": [
            {
                "full_name": "Sam Grant",
                "email": "Sam.Grant@Example.com",
                "employment_status": "self_employed",
                "annual_income_pence": 3100000,
            }
        ],
        "occupiers": [{"full_name": "Ben Grant", "email": None}],
    }
    body.update(overrides)
    return body


async def _memberships(engine: AsyncEngine, agency: UUID, sub: str) -> list[tuple[str, str]]:
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        rows = await conn.execute(
            text(
                "SELECT r.key, m.status FROM memberships m JOIN roles r ON r.id = m.role_id "
                "JOIN users u ON u.id = m.user_id WHERE m.agency_id = :a AND u.cognito_sub = :s"
            ),
            {"a": agency, "s": sub},
        )
        return [(r[0], r[1]) for r in rows]


async def test_user_only_session_applies_and_gets_reduced_view(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    world = await _published(migrator_engine, area_label="Canary Wharf")
    who = await _applicant(client, cognito)
    r = await client.post(f"/api/v1/apply/{world['slug']}", headers=who["h"], json=_form())
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == "submitted" and body["property_address"] == "Canary Wharf"
    assert (body["can_withdraw"], body["can_review"], body["can_decide"]) == (True, False, False)
    assert body["tenancy_id"] is None and body["decision"] is None
    people = [(p["kind"], p["full_name"], p["email"], p["checks"]) for p in body["people"]]
    assert people == [
        ("lead", "Amelia Grant", who["email"], []),
        ("joint_applicant", "Sam Grant", "sam.grant@example.com", []),
        ("occupier", "Ben Grant", None, []),
    ]
    assert await _memberships(migrator_engine, world["agency"], who["sub"]) == [
        ("applicant", "active")
    ]
    async with migrator_engine.connect() as conn:
        checks = (
            await conn.execute(
                text(
                    "SELECT p.kind, ct.key, c.status FROM application_checks c "
                    "JOIN application_people p ON p.id = c.application_person_id "
                    "JOIN check_types ct ON ct.id = c.check_type_id WHERE p.application_id = :a"
                ),
                {"a": body["id"]},
            )
        ).all()
    by_kind: dict[str, set[str]] = {}
    for kind, key, status in checks:
        assert status == "pending"
        by_kind.setdefault(kind, set()).add(key)
    applicant_checks = {"right_to_rent", "affordability", "previous_landlord_reference", "credit"}
    assert by_kind == {
        "lead": applicant_checks,
        "joint_applicant": applicant_checks,
        "occupier": {"right_to_rent"},  # every adult, but applicant-only checks skip occupiers
    }
    submit = (await audit_rows(migrator_engine, world["agency"], "application.submit"))[-1]
    assert submit["target_id"] == body["id"]
    assert submit["metadata"] == {"listing_id": str(world["listing"]), "people": 3, "checks": 9}
    assert "Grant" not in str(submit["metadata"])


async def test_applicant_switches_membership_and_lists_own_applications(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    world = await _published(migrator_engine, area_label="Bow")
    who = await _applicant(client, cognito)
    app_id = (
        await client.post(f"/api/v1/apply/{world['slug']}", headers=who["h"], json=_form())
    ).json()["id"]
    membership = (await me(client))["memberships"][0]["id"]
    r = await client.post(
        "/api/v1/auth/switch-membership", headers=who["h"], json={"membership_id": membership}
    )
    assert r.status_code in (200, 204), r.text
    items = (await client.get("/api/v1/applications")).json()["items"]
    assert [(i["id"], i["property_address"], i["lead_name"]) for i in items] == [
        (app_id, "Bow", "Amelia Grant")
    ]
    detail = (await client.get(f"/api/v1/applications/{app_id}")).json()
    assert all(p["checks"] == [] for p in detail["people"]) and detail["can_withdraw"] is True


@pytest.mark.parametrize(
    ("case", "status"),
    [
        ("unknown_slug", 404),
        ("bad_slug", 404),
        ("draft_listing", 404),
        ("closed_listing", 404),
        ("not_accepting", 409),
        ("second_open_application", 409),
        ("move_in_past", 422),
        ("too_many_people", 422),
        ("duplicate_emails", 422),
        ("lead_email_reused", 400),
    ],
)
async def test_apply_refusals(
    client: AsyncClient,
    cognito: FakeCognito,
    migrator_engine: AsyncEngine,
    case: str,
    status: int,
) -> None:
    listing_status = {"draft_listing": "draft", "closed_listing": "closed"}.get(case, "published")
    world = await _published(
        migrator_engine, status=listing_status, accepting_applications=case != "not_accepting"
    )
    who = await _applicant(client, cognito)
    slug, body = world["slug"], _form()
    if case == "unknown_slug":
        slug = random_slug()
    elif case == "bad_slug":
        slug = "not-a-slug"
    elif case == "second_open_application":
        first = await client.post(f"/api/v1/apply/{slug}", headers=who["h"], json=_form())
        assert first.status_code == 201
    elif case == "move_in_past":
        body["move_in_date"] = (date.today() - timedelta(days=1)).isoformat()
    elif case == "too_many_people":
        body["occupiers"] = [{"full_name": f"Person {i}"} for i in range(9)]
    elif case == "duplicate_emails":
        body["occupiers"] = [{"full_name": "Twin", "email": "sam.grant@example.com"}]
    elif case == "lead_email_reused":
        body["occupiers"] = [{"full_name": "Me Again", "email": who["email"].upper()}]
    r = await client.post(f"/api/v1/apply/{slug}", headers=who["h"], json=body)
    assert r.status_code == status, r.text


async def test_apply_needs_a_session_and_csrf(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    world = await _published(migrator_engine)
    assert (await client.post(f"/api/v1/apply/{world['slug']}", json=_form())).status_code == 401
    await _applicant(client, cognito)
    r = await client.post(f"/api/v1/apply/{world['slug']}", json=_form())
    assert r.status_code == 403 and r.json()["type"] == "csrf-failed"


async def test_apply_is_rate_limited_per_user(
    app: FastAPI, client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    app.state.settings.apply_rate_per_hour = 2
    who = await _applicant(client, cognito)
    codes = []
    for _ in range(3):
        world = await _published(migrator_engine)
        r = await client.post(f"/api/v1/apply/{world['slug']}", headers=who["h"], json=_form())
        codes.append(r.status_code)
    assert codes == [201, 201, 429]


async def test_bearer_user_without_membership_applies(
    client: AsyncClient, issuer: FakeIssuer, migrator_engine: AsyncEngine
) -> None:
    world = await _published(migrator_engine)
    sub = f"sub-{uuid.uuid4()}"
    await create_user(migrator_engine, sub=sub, email=f"b-{uuid.uuid4().hex[:8]}@example.com")
    h = {"Authorization": f"Bearer {issuer.access_token(sub)}"}
    r = await client.post(f"/api/v1/apply/{world['slug']}", headers=h, json=_form())
    assert r.status_code == 201, r.text
    assert await _memberships(migrator_engine, world["agency"], sub) == [("applicant", "active")]


async def test_existing_tenant_also_gets_an_applicant_membership(
    client: AsyncClient, issuer: FakeIssuer, migrator_engine: AsyncEngine
) -> None:
    world = await _published(migrator_engine)
    sub = f"sub-{uuid.uuid4()}"
    user = await create_user(migrator_engine, sub=sub)
    await create_membership(migrator_engine, world["agency"], user, "tenant")
    h = {"Authorization": f"Bearer {issuer.access_token(sub)}"}
    r = await client.post(f"/api/v1/apply/{world['slug']}", headers=h, json=_form())
    assert r.status_code == 201
    assert sorted(await _memberships(migrator_engine, world["agency"], sub)) == [
        ("applicant", "active"),
        ("tenant", "active"),
    ]


async def test_user_only_session_cannot_reach_agency_routes(
    client: AsyncClient, cognito: FakeCognito
) -> None:
    await _applicant(client, cognito)
    for path in ("/api/v1/applications", "/api/v1/properties", "/api/v1/listings"):
        assert (await client.get(path)).status_code == 403
    r = await client.get("/api/v1/check-types")
    assert r.status_code == 200
    assert [c["key"] for c in r.json()] == [
        "right_to_rent",
        "affordability",
        "previous_landlord_reference",
        "credit",
    ]
    assert r.json()[0] == {
        "key": "right_to_rent",
        "name": "Right to Rent",
        "applies_to": "every_adult",
        "required_in": ["england"],
    }


async def test_removed_applicant_membership_is_refused_and_stays_removed(
    client: AsyncClient, issuer: FakeIssuer, migrator_engine: AsyncEngine
) -> None:
    world = await _published(migrator_engine)
    sub = f"sub-{uuid.uuid4()}"
    user = await create_user(migrator_engine, sub=sub)
    await create_membership(migrator_engine, world["agency"], user, "applicant", "removed")
    h = {"Authorization": f"Bearer {issuer.access_token(sub)}"}
    r = await client.post(f"/api/v1/apply/{world['slug']}", headers=h, json=_form())
    assert r.status_code == 403, r.text
    assert r.json()["detail"] == "You cannot apply to this agency"
    assert await _memberships(migrator_engine, world["agency"], sub) == [("applicant", "removed")]
    denied = (await audit_rows(migrator_engine, world["agency"], "application.submit"))[-1]
    assert denied["outcome"] == "denied" and "Grant" not in str(denied["metadata"])


async def test_retention_removed_applicant_can_apply_again(
    client: AsyncClient, issuer: FakeIssuer, migrator_engine: AsyncEngine
) -> None:
    world = await _published(migrator_engine)
    sub = f"sub-{uuid.uuid4()}"
    user = await create_user(migrator_engine, sub=sub)
    await create_membership(migrator_engine, world["agency"], user, "applicant", "removed")
    async with migrator_engine.begin() as conn:
        await conn.execute(
            text("UPDATE memberships SET removed_by_retention = true WHERE user_id = :u"),
            {"u": user},
        )
    h = {"Authorization": f"Bearer {issuer.access_token(sub)}"}
    r = await client.post(f"/api/v1/apply/{world['slug']}", headers=h, json=_form())
    assert r.status_code == 201, r.text
    assert await _memberships(migrator_engine, world["agency"], sub) == [("applicant", "active")]
    async with migrator_engine.connect() as conn:
        flag = (
            await conn.execute(
                text("SELECT removed_by_retention FROM memberships WHERE user_id = :u"),
                {"u": user},
            )
        ).scalar_one()
    assert flag is False


async def test_pending_applicant_membership_proceeds(
    client: AsyncClient, issuer: FakeIssuer, migrator_engine: AsyncEngine
) -> None:
    world = await _published(migrator_engine)
    sub = f"sub-{uuid.uuid4()}"
    user = await create_user(migrator_engine, sub=sub)
    await create_membership(migrator_engine, world["agency"], user, "applicant", "pending")
    h = {"Authorization": f"Bearer {issuer.access_token(sub)}"}
    assert (
        await client.post(f"/api/v1/apply/{world['slug']}", headers=h, json=_form())
    ).status_code == 201
    assert await _memberships(migrator_engine, world["agency"], sub) == [("applicant", "active")]


async def test_refused_attempts_do_not_use_the_hourly_quota(
    app: FastAPI, client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    app.state.settings.apply_rate_per_hour = 1
    who = await _applicant(client, cognito)
    world = await _published(migrator_engine, accepting_applications=False)
    refused = await client.post(f"/api/v1/apply/{world['slug']}", headers=who["h"], json=_form())
    assert refused.status_code == 409
    ok = await _published(migrator_engine)
    assert (
        await client.post(f"/api/v1/apply/{ok['slug']}", headers=who["h"], json=_form())
    ).status_code == 201
    again = await _published(migrator_engine)
    assert (
        await client.post(f"/api/v1/apply/{again['slug']}", headers=who["h"], json=_form())
    ).status_code == 429


async def test_apply_is_rate_limited_per_ip(
    app: FastAPI, client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    who = await _applicant(client, cognito)
    app.state.settings.rate_limit_auth_per_minute = 1
    app.state.settings.trusted_proxy_hops = 1
    who["h"] = {
        **who["h"],
        "X-Forwarded-For": f"10.{uuid.uuid4().int % 250}.{uuid.uuid4().int % 250}.7",
    }
    codes = []
    for _ in range(2):
        world = await _published(migrator_engine)
        r = await client.post(f"/api/v1/apply/{world['slug']}", headers=who["h"], json=_form())
        codes.append(r.status_code)
    assert codes == [201, 429]


async def _bearer_user(issuer: FakeIssuer, engine: AsyncEngine) -> tuple[UUID, str, dict[str, str]]:
    sub = f"sub-{uuid.uuid4()}"
    user = await create_user(engine, sub=sub)
    return user, sub, {"Authorization": f"Bearer {issuer.access_token(sub)}"}


async def test_memberships_in_other_agencies_do_not_affect_apply(
    client: AsyncClient, issuer: FakeIssuer, migrator_engine: AsyncEngine
) -> None:
    other_a = await create_agency(migrator_engine)
    other_b = await create_agency(migrator_engine)
    # applicant in two other agencies applies to a third
    user, sub, h = await _bearer_user(issuer, migrator_engine)
    await create_membership(migrator_engine, other_a, user, "applicant")
    await create_membership(migrator_engine, other_b, user, "applicant")
    world = await _published(migrator_engine)
    r = await client.post(f"/api/v1/apply/{world['slug']}", headers=h, json=_form())
    assert r.status_code == 201, r.text
    # removed in one agency, applies to another
    user, sub, h = await _bearer_user(issuer, migrator_engine)
    await create_membership(migrator_engine, other_a, user, "applicant", "removed")
    world = await _published(migrator_engine)
    r = await client.post(f"/api/v1/apply/{world['slug']}", headers=h, json=_form())
    assert r.status_code == 201, r.text
    # removed in the target agency itself
    user, sub, h = await _bearer_user(issuer, migrator_engine)
    await create_membership(migrator_engine, other_a, user, "applicant")
    await create_membership(migrator_engine, world["agency"], user, "applicant", "removed")
    r = await client.post(f"/api/v1/apply/{world['slug']}", headers=h, json=_form())
    assert r.status_code == 403, r.text


async def _wait_for_lock_wait(engine: AsyncEngine) -> None:
    for _ in range(200):
        async with engine.connect() as conn:
            waiting = (
                await conn.execute(
                    text(
                        "SELECT count(*) FROM pg_stat_activity "
                        "WHERE usename = 'app_user' AND wait_event_type = 'Lock'"
                    )
                )
            ).scalar_one()
        if waiting:
            return
        await asyncio.sleep(0.02)
    raise AssertionError("apply never waited for a lock")


async def test_apply_locks_the_property_before_the_listing(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    """Final review I1: staff paths lock the property, then the listing. Apply must take the
    same order, so while staff hold the property apply waits without holding the listing."""
    world = await _published(migrator_engine)
    who = await _applicant(client, cognito)
    async with migrator_engine.connect() as staff:
        await staff.begin()
        await staff.execute(
            text("SELECT id FROM properties WHERE id = :p FOR UPDATE"), {"p": world["property"]}
        )
        task = asyncio.create_task(
            client.post(f"/api/v1/apply/{world['slug']}", headers=who["h"], json=_form())
        )
        try:
            await _wait_for_lock_wait(migrator_engine)
            async with migrator_engine.connect() as probe:
                await probe.begin()
                # Raises LockNotAvailable if apply already holds the listing row.
                await probe.execute(
                    text("SELECT id FROM listings WHERE id = :l FOR UPDATE NOWAIT"),
                    {"l": world["listing"]},
                )
                await probe.rollback()
        finally:
            await staff.rollback()
            r = await task
    assert r.status_code == 201, r.text


async def _user_full_name(engine: AsyncEngine, sub: str) -> str:
    async with engine.connect() as conn:
        name: str = (
            await conn.execute(
                text("SELECT full_name FROM users WHERE cognito_sub = :s"), {"s": sub}
            )
        ).scalar_one()
    return name


async def test_apply_fills_a_blank_account_name_from_the_lead_name(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    """Final review I4: hosted-UI sign-up collects no name, so the typed lead name fills it."""
    world = await _published(migrator_engine)
    sub, email = f"sub-{uuid.uuid4()}", f"noname-{uuid.uuid4().hex[:8]}@example.com"
    assert (await login_as(client, cognito, sub=sub, email=email, name="")).status_code == 302
    assert await _user_full_name(migrator_engine, sub) == ""
    h = {"X-CSRF-Token": (await me(client))["csrf_token"]}
    r = await client.post(f"/api/v1/apply/{world['slug']}", headers=h, json=_form())
    assert r.status_code == 201, r.text
    assert await _user_full_name(migrator_engine, sub) == "Amelia Grant"


async def test_apply_updates_the_account_name_to_the_typed_lead_name(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    """The applicant names themselves: the tenancy and later screens show the corrected name,
    not the account's old one (live test: form "Alex Morgan", tenancy "E2E applicant")."""
    world = await _published(migrator_engine)
    who = await _applicant(client, cognito)
    lead = {"full_name": "Typed Differently", "employment_status": "employed"}
    r = await client.post(f"/api/v1/apply/{world['slug']}", headers=who["h"], json=_form(lead=lead))
    assert r.status_code == 201, r.text
    assert await _user_full_name(migrator_engine, who["sub"]) == "Typed Differently"


async def test_apply_refuses_a_user_erased_after_authentication(
    client: AsyncClient,
    cognito: FakeCognito,
    migrator_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Final review M2: erasure commits after the session check but before apply reads the
    user. Apply reads the user FOR SHARE and refuses, so no personal data is written."""
    from app.applications import service
    from tests.factories import set_user_erased

    world = await _published(migrator_engine)
    who = await _applicant(client, cognito)
    async with migrator_engine.connect() as conn:
        user_id = (
            await conn.execute(
                text("SELECT id FROM users WHERE cognito_sub = :s"), {"s": who["sub"]}
            )
        ).scalar_one()
    original = service.listings_repo.published_listing_agency

    async def erase_then_lookup(db: Any, slug: str) -> UUID | None:
        await set_user_erased(migrator_engine, user_id)
        return await original(db, slug)

    monkeypatch.setattr(service.listings_repo, "published_listing_agency", erase_then_lookup)
    r = await client.post(f"/api/v1/apply/{world['slug']}", headers=who["h"], json=_form())
    assert r.status_code == 401, r.text
    async with migrator_engine.connect() as conn:
        count = (
            await conn.execute(
                text("SELECT count(*) FROM applications WHERE lead_user_id = :u"), {"u": user_id}
            )
        ).scalar_one()
    assert count == 0


@pytest.mark.parametrize("who_manages", ["agency_admin", "agency_staff", "landlord_of_property"])
@pytest.mark.parametrize("path", ["apply", "viewings/request"])
async def test_someone_who_manages_the_listing_cannot_apply_or_ask_to_view_it(
    client: AsyncClient,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
    who_manages: str,
    path: str,
) -> None:
    world = await _published(migrator_engine)
    sub = f"sub-{uuid.uuid4()}"
    user = await create_user(migrator_engine, sub=sub)
    role = "landlord" if who_manages == "landlord_of_property" else who_manages
    await create_membership(migrator_engine, world["agency"], user, role)
    if role == "landlord":
        await create_landlord_link(migrator_engine, world["agency"], world["property"], user)
    await _assert_refused_as_manager(client, issuer, migrator_engine, world, sub, path, role)


@pytest.mark.parametrize("path", ["apply", "viewings/request"])
async def test_a_workspace_owner_cannot_apply_or_ask_to_view_their_own_listing(
    client: AsyncClient, issuer: FakeIssuer, migrator_engine: AsyncEngine, path: str
) -> None:
    sub = f"sub-{uuid.uuid4()}"
    user = await create_user(migrator_engine, sub=sub)
    agency, _ = await create_self_managed_workspace(migrator_engine, user)
    prop = await create_property(migrator_engine, agency)
    slug = random_slug()
    listing = await create_listing(migrator_engine, agency, prop, slug=slug, status="published")
    world = {"agency": agency, "property": prop, "listing": listing, "slug": slug}
    await _assert_refused_as_manager(
        client, issuer, migrator_engine, world, sub, path, "owner_landlord"
    )


async def _assert_refused_as_manager(
    client: AsyncClient,
    issuer: FakeIssuer,
    engine: AsyncEngine,
    world: dict[str, Any],
    sub: str,
    path: str,
    role: str,
) -> None:
    if path == "apply":
        body, action = _form(), "application.submit"
        detail = "You manage this property, so you cannot apply for it"
    else:
        body = {
            "full_name": "Amelia Grant",
            "preferred_times": [
                {"date": (date.today() + timedelta(days=3)).isoformat(), "part": "morning"}
            ],
        }
        action = "viewing.request"
        detail = "You manage this property, so you cannot request a viewing of it"
    h = {"Authorization": f"Bearer {issuer.access_token(sub)}"}
    # The page knows before the form is filled in.
    check = await client.get(f"/api/v1/apply/{world['slug']}", headers=h)
    assert (check.status_code, check.json()) == (200, {"own_listing": True})
    r = await client.post(f"/api/v1/{path}/{world['slug']}", headers=h, json=body)
    assert (r.status_code, r.json()["detail"]) == (403, detail)
    assert await _memberships(engine, world["agency"], sub) == [(role, "active")]
    denied = (await audit_rows(engine, world["agency"], action))[-1]
    assert (denied["outcome"], denied["metadata"]) == ("denied", {"reason": "manages_listing"})


async def test_a_landlord_may_apply_for_another_landlords_property_in_the_same_agency(
    client: AsyncClient, issuer: FakeIssuer, migrator_engine: AsyncEngine
) -> None:
    world = await _published(migrator_engine)
    sub = f"sub-{uuid.uuid4()}"
    user = await create_user(migrator_engine, sub=sub)
    await create_membership(migrator_engine, world["agency"], user, "landlord")
    own = await create_property(migrator_engine, world["agency"])
    await create_landlord_link(migrator_engine, world["agency"], own, user)
    h = {"Authorization": f"Bearer {issuer.access_token(sub)}"}
    check = await client.get(f"/api/v1/apply/{world['slug']}", headers=h)
    assert (check.status_code, check.json()) == (200, {"own_listing": False})
    assert (await client.get("/api/v1/apply/AAAAAAAAAAAA", headers=h)).status_code == 404
    assert (await client.get(f"/api/v1/apply/{world['slug']}")).status_code == 401
    r = await client.post(f"/api/v1/apply/{world['slug']}", headers=h, json=_form())
    assert r.status_code == 201, r.text


@pytest.mark.parametrize("path", ["apply", "viewings/request"])
@pytest.mark.parametrize(
    ("who", "status"),
    [
        ("agency_admin", 403),
        ("agency_staff", 403),
        ("operator", 403),
        ("removed_staff", 201),
        ("landlord", 201),
        ("tenant", 201),
    ],
)
async def test_a_work_account_cannot_apply_or_ask_to_view_anywhere(
    client: AsyncClient,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
    who: str,
    status: int,
    path: str,
) -> None:
    """The role is held in another agency than the listing's."""
    user, sub, h = await _bearer_user(issuer, migrator_engine)
    if who == "operator":
        await make_operator(migrator_engine, user)
    else:
        other = await create_agency(migrator_engine)
        if who == "removed_staff":
            await create_membership(migrator_engine, other, user, "agency_staff", "removed")
        else:
            await create_membership(migrator_engine, other, user, who)
    world = await _published(migrator_engine)
    day = (date.today() + timedelta(days=3)).isoformat()
    viewing = {"full_name": "Amelia Grant", "preferred_times": [{"date": day, "part": "morning"}]}
    body = _form() if path == "apply" else viewing
    r = await client.post(f"/api/v1/{path}/{world['slug']}", headers=h, json=body)
    assert r.status_code == status, r.text
    if status == 201:
        return
    assert r.json()["detail"].startswith("You are signed in with a work account.")
    assert await _memberships(migrator_engine, world["agency"], sub) == []
    action = "application.submit" if path == "apply" else "viewing.request"
    denied = (await audit_rows(migrator_engine, world["agency"], action))[-1]
    assert (denied["outcome"], denied["metadata"]) == ("denied", {"reason": "work_account"})
