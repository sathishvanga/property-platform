"""Who a workspace may erase (spec 12, D48): only a person who accepted an invite to it or
came to it by their own act, and never a platform operator. The review's High finding was a
new agency adding any email without an invite and then erasing that person's account."""

import uuid

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.people.erasure import BLOCKER_TEXT
from app.people.erasure import NEVER_ACCEPTED_MESSAGE as NEVER_ACCEPTED
from tests.auth_helpers import login_as, login_with_role, me
from tests.factories import (
    create_agency,
    create_membership,
    create_user,
    make_operator,
    set_last_login,
    set_user_erased,
)
from tests.fakes import FakeEmailSender, FakeIdentityProvider
from tests.integration.test_unaccepted_people import (
    make_victim,
    new_email,
    sign_up_agency,
    user_row,
)
from tests.oidc_fakes import FakeCognito

pytestmark = pytest.mark.integration


async def test_erasure_is_refused_for_a_person_who_never_accepted(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    outbox: FakeEmailSender,
    migrator_engine: AsyncEngine,
) -> None:
    """The review's High finding: add any email without an invite, then erase the account."""
    victim = await make_victim(migrator_engine)
    headers = await sign_up_agency(client, cognito)
    answers = {}
    for kind, email in (("known", victim["email"]), ("unknown", new_email("nobody"))):
        r = await client.post(
            "/api/v1/members/invite",
            json={"email": email, "full_name": "x", "role": "landlord", "send_invite": False},
            headers=headers,
        )
        assert r.status_code == 201, r.text
        r = await client.post(
            f"/api/v1/people/{r.json()['user_id']}/erase",
            json={"confirm_name": "x"},
            headers=headers,
        )
        answers[kind] = (r.status_code, r.json()["detail"])
    assert answers["known"] == answers["unknown"] == (409, NEVER_ACCEPTED)
    assert await user_row(migrator_engine, victim["id"]) == (
        victim["email"],
        "Victoria Realname",
        False,
    )
    assert idp.disabled == []
    assert [e for e in outbox.sent if e.to == victim["email"]] == []


async def test_an_invite_that_was_sent_but_not_accepted_does_not_allow_erasure(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    victim = await make_victim(migrator_engine)
    headers = await sign_up_agency(client, cognito)
    r = await client.post(
        "/api/v1/members/invite",
        json={"email": victim["email"], "full_name": "x", "role": "tenant"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    membership = r.json()["membership_id"]
    for _ in range(2):  # while the invite waits, and after it is cancelled
        r = await client.post(
            f"/api/v1/people/{victim['id']}/erase", json={"confirm_name": "x"}, headers=headers
        )
        assert (r.status_code, r.json()["detail"]) == (409, NEVER_ACCEPTED)
        await client.delete(f"/api/v1/members/{membership}", headers=headers)
    assert (await user_row(migrator_engine, victim["id"]))[2] is False


async def test_a_platform_operator_is_never_erased_by_a_workspace(
    app: FastAPI,
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    sub, email = f"sub-{uuid.uuid4()}", new_email("ops")
    operator = await create_user(migrator_engine, sub=sub, email=email, full_name="Olive Operator")
    await set_last_login(migrator_engine, operator)
    await make_operator(migrator_engine, operator)
    # A workspace the operator never accepted: nothing about them, and no erasure.
    headers = await sign_up_agency(client, cognito)
    r = await client.post(
        "/api/v1/members/invite",
        json={"email": email, "full_name": "x", "role": "landlord", "send_invite": False},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    page = (await client.get(f"/api/v1/people/{operator}", headers=headers)).json()
    assert (page["full_name"], page["can_erase"], page["erase_blockers"]) == ("x", False, [])
    r = await client.post(
        f"/api/v1/people/{operator}/erase", json={"confirm_name": "x"}, headers=headers
    )
    assert (r.status_code, r.json()["detail"]) == (409, NEVER_ACCEPTED)
    # A workspace an operator did accept (a past tenant there): a blocker of its own.
    colleague = await create_user(migrator_engine, full_name="Colin Colleague")
    await set_last_login(migrator_engine, colleague)
    await make_operator(migrator_engine, colleague)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as other:
        admin = await login_with_role(other, cognito, idp, migrator_engine, "agency_admin")
        await create_membership(migrator_engine, admin["agency"], colleague, "tenant", "removed")
        h = {"X-CSRF-Token": admin["csrf"]}
        page = (await other.get(f"/api/v1/people/{colleague}", headers=h)).json()
        assert page["full_name"] == "Colin Colleague"
        assert (page["can_erase"], page["erase_blockers"]) == (False, ["platform_operator"])
        r = await other.post(
            f"/api/v1/people/{colleague}/erase",
            json={"confirm_name": "Colin Colleague"},
            headers=h,
        )
        assert r.status_code == 409
        assert "they are a platform operator" in r.json()["detail"]
    assert (await user_row(migrator_engine, colleague))[1:] == ("Colin Colleague", False)
    assert await user_row(migrator_engine, operator) == (email, "Olive Operator", False)
    assert idp.disabled == []
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as console:
        r = await login_as(console, cognito, sub=sub, email=email, name="Olive Operator")
        assert r.status_code == 302, r.text
        assert (await console.get("/api/v1/operator/overview")).status_code == 200


async def test_a_private_landlord_cannot_erase_a_joint_landlord_who_never_accepted(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    """The same hole from a private landlord's workspace: a joint landlord by email."""
    victim = await make_victim(migrator_engine, name="Sam Solo")
    r = await login_as(
        client, cognito, sub=f"sub-{uuid.uuid4()}", email=new_email("owner"), name="Owner Person"
    )
    assert r.status_code == 302, r.text
    headers = {"X-CSRF-Token": (await me(client))["csrf_token"]}
    r = await client.post(
        "/api/v1/workspaces",
        json={"name": "My properties", "public_label": "Private landlord"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    r = await client.post(
        "/api/v1/auth/switch-membership",
        json={"membership_id": r.json()["membership_id"]},
        headers=headers,
    )
    assert r.status_code == 204, r.text
    r = await client.post(
        "/api/v1/properties",
        json={
            "address_line1": "1 Test Street",
            "town": "Leeds",
            "postcode": "LS1 5HD",
            "jurisdiction": "england",
            "property_type": "flat",
            "bedrooms": 1,
            "bathrooms": 1,
            "furnishing": "furnished",
            "landlord": {"invite": {"email": victim["email"], "full_name": "Typed Sam"}},
        },
        headers=headers,
    )
    assert r.status_code == 201, r.text
    r = await client.post(
        f"/api/v1/people/{victim['id']}/erase", json={"confirm_name": "Typed Sam"}, headers=headers
    )
    assert (r.status_code, r.json()["detail"]) == (409, NEVER_ACCEPTED)
    assert (await user_row(migrator_engine, victim["id"]))[2] is False


async def _membership_rows(engine: AsyncEngine, user: uuid.UUID) -> dict[uuid.UUID, str]:
    async with engine.connect() as conn:
        rows = await conn.execute(
            text("SELECT agency_id, status FROM memberships WHERE user_id = :u"), {"u": user}
        )
        return {r[0]: r[1] for r in rows}


async def test_a_strangers_workspace_cannot_block_a_rightful_erasure(
    app: FastAPI,
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    """Spec 12, D60. Any workspace could stop another workspace erasing a person (as the
    person had asked) by adding that person's email: the row it made counted as "access to
    another agency". Only access the person accepted counts, and the rows they never
    accepted are removed with the erasure."""
    sub, email = f"sub-{uuid.uuid4()}", new_email("tenant")
    person = await create_user(migrator_engine, sub=sub, email=email, full_name="Tessa Tenant")
    await set_last_login(migrator_engine, person)
    # Two strangers: one adds the email without an invite, the other sends a real invite.
    strangers = []
    for send in (False, True):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as other:
            h = await sign_up_agency(other, cognito, "Stranger Lettings")
            r = await other.post(
                "/api/v1/members/invite",
                json={"email": email, "full_name": "T", "role": "landlord", "send_invite": send},
                headers=h,
            )
            assert r.status_code == 201, r.text
            strangers.append(r.json()["membership_id"])
    admin = await login_with_role(client, cognito, idp, migrator_engine, "agency_admin")
    headers = {"X-CSRF-Token": admin["csrf"]}
    await create_membership(migrator_engine, admin["agency"], person, "tenant")
    page = (await client.get(f"/api/v1/people/{person}", headers=headers)).json()
    assert (page["can_erase"], page["erase_blockers"]) == (True, [])
    r = await client.post(
        f"/api/v1/people/{person}/erase", json={"confirm_name": "Tessa Tenant"}, headers=headers
    )
    assert r.status_code == 200 and r.json()["erased"] is True, r.text
    assert (await user_row(migrator_engine, person))[1:] == ("", True)
    assert idp.disabled == [sub]
    # Every row is removed: the rightful workspace's and the two the person never accepted.
    rows = await _membership_rows(migrator_engine, person)
    assert len(rows) == 3 and set(rows.values()) == {"removed"}
    async with migrator_engine.connect() as conn:
        kept = (
            await conn.execute(
                text(
                    "SELECT count(*) FROM memberships WHERE id = ANY(:ids) "
                    "AND accepted_at IS NULL AND invite_full_name = 'T'"
                ),
                {"ids": strangers},
            )
        ).scalar_one()
    assert kept == 2  # what each stranger typed stays its own record of a removed row


async def test_access_the_person_accepted_elsewhere_still_blocks_erasure(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    admin = await login_with_role(client, cognito, idp, migrator_engine, "agency_admin")
    headers = {"X-CSRF-Token": admin["csrf"]}
    person = await create_user(migrator_engine, full_name="Tessa Tenant")
    await create_membership(migrator_engine, admin["agency"], person, "tenant")
    elsewhere = await create_agency(migrator_engine)
    await create_membership(migrator_engine, elsewhere, person, "landlord")  # accepted
    waiting = await create_agency(migrator_engine)
    await create_membership(migrator_engine, waiting, person, "tenant", status="pending")
    page = (await client.get(f"/api/v1/people/{person}", headers=headers)).json()
    assert (page["can_erase"], page["erase_blockers"]) == (False, ["other_agency"])
    r = await client.post(
        f"/api/v1/people/{person}/erase", json={"confirm_name": "Tessa Tenant"}, headers=headers
    )
    assert r.status_code == 409 and BLOCKER_TEXT["other_agency"] in r.json()["detail"]
    assert (await user_row(migrator_engine, person))[1:] == ("Tessa Tenant", False)
    # A refused erasure removes nothing anywhere.
    rows = await _membership_rows(migrator_engine, person)
    assert (rows[elsewhere], rows[waiting], rows[admin["agency"]]) == (
        "active",
        "pending",
        "active",
    )
    assert idp.disabled == []


async def test_the_removal_function_is_only_for_an_erased_person_and_other_workspaces(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    """`person_remove_unaccepted_elsewhere` runs with the owner's rights, so it must be of
    no use for anything but finishing an erasure."""
    here, there = await create_agency(migrator_engine), await create_agency(migrator_engine)
    person, erased = await create_user(migrator_engine), await create_user(migrator_engine)
    call = text("SELECT person_remove_unaccepted_elsewhere(:u)")
    for user in (person, erased):
        await create_membership(migrator_engine, here, user, "landlord", status="pending")
        await create_membership(migrator_engine, there, user, "landlord", status="pending")
    # Once accepted and waiting again (removed, then restored): real access, left alone.
    restored = await create_membership(
        migrator_engine,
        await create_agency(migrator_engine),
        erased,
        "tenant",
        "pending",
        accepted=True,
    )
    await set_user_erased(migrator_engine, erased)
    async with app_engine.connect() as conn:
        with pytest.raises(DBAPIError, match="an agency scope is needed"):
            await conn.execute(call, {"u": erased})
    async with app_engine.connect() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(here)})
        with pytest.raises(DBAPIError, match="only for a person whose data has been erased"):
            await conn.execute(call, {"u": person})
    async with app_engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(here)})
        await conn.execute(call, {"u": erased})
    assert set((await _membership_rows(migrator_engine, person)).values()) == {"pending"}
    rows = await _membership_rows(migrator_engine, erased)
    assert (rows[here], rows[there]) == ("pending", "removed")
    async with migrator_engine.connect() as conn:
        status = (
            await conn.execute(
                text("SELECT status FROM memberships WHERE id = :m"), {"m": restored}
            )
        ).scalar_one()
    assert status == "pending"
