"""GET /properties/{id}/access: who can access a property, for its landlords in an agency."""

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import bearer_for_role, login_as, me
from tests.factories import (
    audit_rows,
    create_agency,
    create_landlord_link,
    create_membership,
    create_property,
    create_self_managed_workspace,
    create_user,
)
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito, FakeIssuer

pytestmark = pytest.mark.integration


async def _member(
    engine: AsyncEngine, agency: uuid.UUID, role: str, name: str, **kw: Any
) -> uuid.UUID:
    user = await create_user(
        engine,
        sub=f"sub-{uuid.uuid4()}",
        email=f"{role}-{uuid.uuid4().hex[:8]}@example.test",
        full_name=name,
    )
    await create_membership(engine, agency, user, role, **kw)
    return user


@pytest.fixture
async def world(migrator_engine: AsyncEngine) -> dict[str, Any]:
    agency = await create_agency(migrator_engine, "Riverside Lettings")
    await _member(migrator_engine, agency, "agency_staff", "Sam Staff")
    await _member(migrator_engine, agency, "agency_admin", "Ada Admin")
    await _member(migrator_engine, agency, "agency_staff", "Pat Pending", status="pending")
    await _member(migrator_engine, agency, "agency_staff", "Rex Removed", status="removed")
    await _member(migrator_engine, agency, "tenant", "Tia Tenant")
    prop = await create_property(migrator_engine, agency)
    landlord = await _member(migrator_engine, agency, "landlord", "Lorna Landlord")
    await create_landlord_link(migrator_engine, agency, prop, landlord)
    other_landlord = await _member(migrator_engine, agency, "landlord", "Owen Other")
    return {
        "agency": agency,
        "property": prop,
        "landlord": landlord,
        "other_landlord": other_landlord,
    }


async def _headers(
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    engine: AsyncEngine,
    role: str,
    agency: uuid.UUID,
    user: uuid.UUID | None = None,
) -> dict[str, str]:
    caller = await bearer_for_role(issuer, idp, engine, role, agency, user)
    headers: dict[str, str] = caller["headers"]
    return headers


async def test_landlord_sees_agency_and_members_without_emails(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    world: dict[str, Any],
) -> None:
    h = await _headers(issuer, idp, migrator_engine, "landlord", world["agency"], world["landlord"])
    r = await client.get(f"/api/v1/properties/{world['property']}/access", headers=h)
    assert r.status_code == 200, r.text
    assert r.json() == {
        "agency_name": "Riverside Lettings",
        "managed_since": datetime.now(UTC).date().isoformat(),
        "members": [
            {"full_name": "Ada Admin", "role": "agency_admin"},
            {"full_name": "Sam Staff", "role": "agency_staff"},
        ],
    }
    assert "@" not in r.text
    rows = await audit_rows(migrator_engine, world["agency"], "property.access_view")
    assert [(a["outcome"], a["target_id"], a["metadata"]) for a in rows] == [
        ("allowed", str(world["property"]), {})
    ]


async def test_managed_since_is_when_the_caller_became_a_landlord(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    world: dict[str, Any],
) -> None:
    async with migrator_engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE property_landlords SET created_at = '2025-03-04T23:30:00+00' "
                "WHERE property_id = :p AND user_id = :u"
            ),
            {"p": world["property"], "u": world["landlord"]},
        )
    h = await _headers(issuer, idp, migrator_engine, "landlord", world["agency"], world["landlord"])
    r = await client.get(f"/api/v1/properties/{world['property']}/access", headers=h)
    assert r.json()["managed_since"] == "2025-03-04"


async def test_cookie_session_landlord(
    client: AsyncClient,
    cognito: FakeCognito,
    migrator_engine: AsyncEngine,
    world: dict[str, Any],
) -> None:
    async with migrator_engine.connect() as conn:
        sub = (
            await conn.execute(
                text("SELECT cognito_sub FROM users WHERE id = :u"), {"u": world["landlord"]}
            )
        ).scalar_one()
    await login_as(client, cognito, sub=sub, email=f"l-{uuid.uuid4().hex[:8]}@example.test")
    await me(client)
    r = await client.get(f"/api/v1/properties/{world['property']}/access")
    assert r.status_code == 200 and len(r.json()["members"]) == 2


@pytest.mark.parametrize("role", ["agency_admin", "agency_staff"])
async def test_staff_get_not_found(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    world: dict[str, Any],
    role: str,
) -> None:
    h = await _headers(issuer, idp, migrator_engine, role, world["agency"])
    r = await client.get(f"/api/v1/properties/{world['property']}/access", headers=h)
    assert r.status_code == 404 and r.json()["type"] == "not-found"
    assert await audit_rows(migrator_engine, world["agency"], "property.access_view") == []


async def test_other_landlord_unknown_and_other_agency_get_not_found(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    world: dict[str, Any],
) -> None:
    other = await _headers(
        issuer, idp, migrator_engine, "landlord", world["agency"], world["other_landlord"]
    )
    own = await _headers(
        issuer, idp, migrator_engine, "landlord", world["agency"], world["landlord"]
    )
    agency_b = await create_agency(migrator_engine)
    prop_b = await create_property(migrator_engine, agency_b)
    landlord_b = await _member(migrator_engine, agency_b, "landlord", "Bea B")
    await create_landlord_link(migrator_engine, agency_b, prop_b, landlord_b)
    for h, prop in [
        (other, world["property"]),
        (own, uuid.uuid4()),
        (own, prop_b),
    ]:
        r = await client.get(f"/api/v1/properties/{prop}/access", headers=h)
        assert r.status_code == 404, (prop, r.text)


async def test_tenant_has_no_properties_view(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    world: dict[str, Any],
) -> None:
    h = await _headers(issuer, idp, migrator_engine, "tenant", world["agency"])
    r = await client.get(f"/api/v1/properties/{world['property']}/access", headers=h)
    assert r.status_code == 403


async def test_not_found_in_a_self_managed_workspace(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    owner = await create_user(migrator_engine, sub=f"sub-{uuid.uuid4()}")
    workspace, _ = await create_self_managed_workspace(migrator_engine, owner)
    prop = await create_property(migrator_engine, workspace)
    await create_landlord_link(migrator_engine, workspace, prop, owner)
    co_owner = await _member(migrator_engine, workspace, "landlord", "Cody Co")
    await create_landlord_link(migrator_engine, workspace, prop, co_owner, is_primary=False)
    for role, user in [("owner_landlord", None), ("landlord", co_owner)]:
        h = await _headers(issuer, idp, migrator_engine, role, workspace, user)
        r = await client.get(f"/api/v1/properties/{prop}/access", headers=h)
        assert r.status_code == 404, (role, r.text)
