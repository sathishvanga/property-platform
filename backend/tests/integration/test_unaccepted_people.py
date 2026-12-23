"""Until a person accepts, a workspace reads only what it typed (spec 12, D47). The cases are
the ones from the security review: a workspace that anyone can create must not be able to
look an email up."""

import uuid
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import login_as, login_with_role, me
from tests.factories import (
    add_tenancy_tenant,
    complete_agreement,
    create_agency,
    create_membership,
    create_property,
    create_tenancy,
    create_user,
    set_last_login,
)
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito

pytestmark = pytest.mark.integration

AGENCY_BODY = {
    "contact_email": "office@example.com",
    "contact_phone": "0113 496 0000",
    "office_postcode": "LS1 5HD",
    "accept_terms": True,
}


def new_email(prefix: str = "person") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10]}@example.com"


async def sign_up_agency(
    client: AsyncClient, cognito: FakeCognito, name: str = "Review Lettings"
) -> dict[str, str]:
    """A brand-new person signs in and creates an agency through the API: the caller's
    headers for that agency."""
    r = await login_as(
        client,
        cognito,
        sub=f"sub-{uuid.uuid4()}",
        email=new_email("founder"),
        name="Founder Person",
    )
    assert r.status_code == 302, r.text
    headers = {"X-CSRF-Token": (await me(client))["csrf_token"]}
    r = await client.post(
        "/api/v1/agencies", json=AGENCY_BODY | {"name": name, "public_label": name}, headers=headers
    )
    assert r.status_code == 201, r.text
    r = await client.post(
        "/api/v1/auth/switch-membership",
        json={"membership_id": r.json()["membership_id"]},
        headers=headers,
    )
    assert r.status_code == 204, r.text
    return headers


async def make_victim(engine: AsyncEngine, name: str = "Victoria Realname") -> dict[str, Any]:
    """Someone with an account, a phone number and a life in another agency."""
    sub, email = f"sub-{uuid.uuid4()}", new_email("victim")
    user = await create_user(engine, sub=sub, email=email, full_name=name)
    await set_last_login(engine, user)
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE users SET phone = '07700 900123' WHERE id = :u"), {"u": user}
        )
    await create_membership(engine, await create_agency(engine), user, "tenant")
    return {"id": user, "sub": sub, "email": email, "name": name}


async def user_row(engine: AsyncEngine, user_id: UUID) -> tuple[str, str, bool]:
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT email::text, full_name, erased_at IS NOT NULL FROM users WHERE id = :u"
                ),
                {"u": user_id},
            )
        ).one()
    return row[0], row[1], row[2]


_IDS_AND_TIMES = {
    "membership_id",
    "user_id",
    "email",
    "created_at",
    "invited_at",
    "invite_expires_at",
    "since",
    "at",
}


def _shape(value: Any) -> Any:
    """The answer without ids, the typed email and moments in time (kept as present or
    absent), so the answers for two emails can be compared."""
    if isinstance(value, dict):
        return {k: (v is not None) if k in _IDS_AND_TIMES else _shape(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_shape(v) for v in value]
    return value


@pytest.mark.parametrize(("role", "send_invite"), [("landlord", False), ("tenant", True)])
async def test_a_known_and_an_unknown_email_get_the_same_answer(
    client: AsyncClient,
    cognito: FakeCognito,
    migrator_engine: AsyncEngine,
    role: str,
    send_invite: bool,
) -> None:
    victim = await make_victim(migrator_engine)
    headers = await sign_up_agency(client, cognito)
    group = "landlords" if role == "landlord" else "tenants"
    invites, pages, rows = {}, {}, {}
    for kind, email in (("known", victim["email"]), ("unknown", new_email("nobody"))):
        r = await client.post(
            "/api/v1/members/invite",
            json={
                "email": email,
                "full_name": "Typed Name",
                "role": role,
                "send_invite": send_invite,
            },
            headers=headers,
        )
        assert r.status_code == 201, r.text
        invites[kind] = r.json()
        assert (invites[kind]["full_name"], invites[kind]["email"]) == ("Typed Name", email)
        r = await client.get(f"/api/v1/people/{invites[kind]['user_id']}", headers=headers)
        assert r.status_code == 200, r.text
        pages[kind] = r.json()
        listed = (await client.get(f"/api/v1/people?group={group}", headers=headers)).json()
        rows[kind] = next(i for i in listed["items"] if i["user_id"] == invites[kind]["user_id"])
    assert invites["known"]["user_id"] == str(victim["id"])
    assert _shape(invites["known"]) == _shape(invites["unknown"])
    assert _shape(pages["known"]) == _shape(pages["unknown"])
    assert _shape(rows["known"]) == _shape(rows["unknown"])
    page = pages["known"]
    assert (page["full_name"], page["email"]) == ("Typed Name", victim["email"])
    assert (page["phone"], page["can_erase"], page["erase_blockers"]) == (None, False, [])
    assert page["erase_confirm_with"] == "full_name"
    assert (rows["known"]["full_name"], rows["known"]["email"]) == ("Typed Name", victim["email"])
    # Neither the search nor the team list gives the account's name away.
    by_account = await client.get(f"/api/v1/people?group={group}&q=Victoria", headers=headers)
    assert by_account.json()["total"] == 0
    by_typed = await client.get(f"/api/v1/people?group={group}&q=Typed", headers=headers)
    assert by_typed.json()["total"] == 2
    members = (await client.get("/api/v1/members?limit=100", headers=headers)).json()["items"]
    assert victim["name"] not in {m["full_name"] for m in members}
    assert "Victoria" not in str(pages) + str(rows) + str(invites) + str(members)


async def test_the_name_one_workspace_typed_is_not_shown_to_another(
    app: FastAPI, client: AsyncClient, cognito: FakeCognito
) -> None:
    email = new_email("shared")
    first = await sign_up_agency(client, cognito, "First Lettings")
    r = await client.post(
        "/api/v1/members/invite",
        json={"email": email, "full_name": "Name From First", "role": "landlord"},
        headers=first,
    )
    assert r.status_code == 201, r.text
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as other:
        second = await sign_up_agency(other, cognito, "Second Lettings")
        r = await other.post(
            "/api/v1/members/invite",
            json={"email": email, "full_name": "Name From Second", "role": "landlord"},
            headers=second,
        )
        assert r.status_code == 201, r.text
        assert r.json()["full_name"] == "Name From Second"
        page = (await other.get(f"/api/v1/people/{r.json()['user_id']}", headers=second)).json()
        assert page["full_name"] == "Name From Second"
    page = (await client.get(f"/api/v1/people/{r.json()['user_id']}", headers=first)).json()
    assert page["full_name"] == "Name From First"


async def test_once_the_person_accepts_the_workspace_reads_their_account(
    app: FastAPI, client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    victim = await make_victim(migrator_engine)
    headers = await sign_up_agency(client, cognito)
    r = await client.post(
        "/api/v1/members/invite",
        json={"email": victim["email"], "full_name": "Typed Name", "role": "landlord"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as theirs:
        r = await login_as(
            theirs, cognito, sub=victim["sub"], email=victim["email"], name=victim["name"]
        )
        assert r.status_code == 302, r.text
        r = await theirs.post(
            "/api/v1/auth/me/invites/accept",
            headers={"X-CSRF-Token": (await me(theirs))["csrf_token"]},
        )
        assert r.status_code == 204, r.text
    page = (await client.get(f"/api/v1/people/{victim['id']}", headers=headers)).json()
    assert (page["full_name"], page["phone"]) == ("Victoria Realname", "07700 900123")
    found = await client.get("/api/v1/people?group=landlords&q=Victoria", headers=headers)
    assert [i["full_name"] for i in found.json()["items"]] == ["Victoria Realname"]
    async with migrator_engine.connect() as conn:
        typed = (
            await conn.execute(
                text(
                    "SELECT invite_full_name, invite_email, accepted_at IS NOT NULL "
                    "FROM memberships WHERE user_id = :u AND role_id = "
                    "(SELECT id FROM roles WHERE key = 'landlord')"
                ),
                {"u": victim["id"]},
            )
        ).one()
    assert tuple(typed) == ("", "", True)


async def test_a_joint_landlord_added_with_a_property_stays_a_typed_name(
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
    detail = (await client.get(f"/api/v1/properties/{r.json()['id']}", headers=headers)).json()
    joint = next(lo for lo in detail["landlords"] if lo["user_id"] == str(victim["id"]))
    assert (joint["full_name"], joint["email"]) == ("Typed Sam", victim["email"])
    assert "Sam Solo" not in str(detail)
    statement = (await client.get("/api/v1/rent/landlords", headers=headers)).json()
    assert "Sam Solo" not in str(statement)
    page = (await client.get(f"/api/v1/people/{victim['id']}", headers=headers)).json()
    assert (page["full_name"], page["phone"], page["can_erase"]) == ("Typed Sam", None, False)


async def test_activating_a_tenancy_invites_a_listed_person_who_never_accepted(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    """A person added as a landlord without an invite, then put on a tenancy: activating it
    must not hand them access (and the workspace their account) without their Accept."""
    victim = await make_victim(migrator_engine)
    staff = await login_with_role(client, cognito, idp, migrator_engine, "agency_staff")
    headers, agency = {"X-CSRF-Token": staff["csrf"]}, staff["agency"]
    r = await client.post(
        "/api/v1/members/invite",
        json={
            "email": victim["email"],
            "full_name": "Typed Name",
            "role": "landlord",
            "send_invite": False,
        },
        headers=headers,
    )
    assert r.status_code == 201, r.text
    prop = await create_property(migrator_engine, agency)
    tenancy = await create_tenancy(migrator_engine, agency, prop)
    await add_tenancy_tenant(migrator_engine, agency, tenancy, user_id=victim["id"], is_lead=True)
    await complete_agreement(migrator_engine, agency, tenancy)
    r = await client.post(f"/api/v1/tenancies/{tenancy}/activate", headers=headers)
    assert r.status_code == 200, r.text
    assert [t["full_name"] for t in r.json()["tenants"]] == ["Typed Name"]
    async with migrator_engine.connect() as conn:
        rows = {
            r[0]: (r[1], r[2])
            for r in await conn.execute(
                text(
                    "SELECT r.key, m.status, m.accepted_at IS NOT NULL FROM memberships m "
                    "JOIN roles r ON r.id = m.role_id WHERE m.agency_id = :a AND m.user_id = :u"
                ),
                {"a": agency, "u": victim["id"]},
            )
        }
    assert rows == {"landlord": ("pending", False), "tenant": ("pending", False)}
    page = (await client.get(f"/api/v1/people/{victim['id']}", headers=headers)).json()
    assert (page["full_name"], page["phone"], page["can_erase"]) == ("Typed Name", None, False)


async def test_every_path_to_active_records_the_acceptance(migrator_engine: AsyncEngine) -> None:
    """The trigger: a row that becomes active is accepted, keeps that for good, and drops
    what was typed."""
    agency = await create_agency(migrator_engine)
    user = await create_user(migrator_engine, full_name="Typed Once")
    membership = await create_membership(migrator_engine, agency, user, "landlord", "pending")

    async def row() -> tuple[str, str, bool]:
        async with migrator_engine.connect() as conn:
            r = (
                await conn.execute(
                    text(
                        "SELECT status, invite_full_name, accepted_at IS NOT NULL "
                        "FROM memberships WHERE id = :m"
                    ),
                    {"m": membership},
                )
            ).one()
        return r[0], r[1], r[2]

    async def set_status(status: str) -> None:
        async with migrator_engine.begin() as conn:
            await conn.execute(
                text("UPDATE memberships SET status = :s WHERE id = :m"),
                {"s": status, "m": membership},
            )

    assert await row() == ("pending", "Typed Once", False)
    await set_status("removed")
    assert await row() == ("removed", "Typed Once", False)
    await set_status("active")
    assert await row() == ("active", "", True)
    await set_status("removed")
    await set_status("pending")
    assert await row() == ("pending", "", True)
