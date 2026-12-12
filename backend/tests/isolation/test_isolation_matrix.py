from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import login_with_role
from tests.factories import create_agency, create_membership, create_user
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito

pytestmark = pytest.mark.integration
ROLES = ["agency_admin", "agency_staff", "landlord", "tenant"]


@pytest.fixture
async def other_agency(migrator_engine: AsyncEngine) -> dict[str, UUID]:
    b = await create_agency(migrator_engine, "Agency B")
    admin_b = await create_membership(
        migrator_engine, b, await create_user(migrator_engine), "agency_admin"
    )
    pending_b = await create_membership(
        migrator_engine, b, await create_user(migrator_engine), "tenant", status="pending"
    )
    return {"agency": b, "admin": admin_b, "pending": pending_b}


@pytest.mark.parametrize("role", ROLES)
async def test_role_cannot_touch_other_agency(
    role: str,
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    other_agency: dict[str, UUID],
) -> None:
    me_a: dict[str, Any] = await login_with_role(client, cognito, idp, migrator_engine, role)
    h = {"X-CSRF-Token": me_a["csrf"]}
    b_ids = {str(other_agency["admin"]), str(other_agency["pending"])}

    listed = await client.get("/api/v1/members?limit=100")
    if listed.status_code == 200:
        assert b_ids.isdisjoint({m["membership_id"] for m in listed.json()["items"]})
    else:
        assert listed.status_code == 403

    audit = await client.get("/api/v1/audit?limit=100")
    if audit.status_code == 200:
        targets = {a["target_id"] for a in audit.json()["items"]}
        assert b_ids.isdisjoint(targets)
    else:
        assert audit.status_code == 403

    resend = await client.post(
        f"/api/v1/members/{other_agency['pending']}/resend-invite", headers=h
    )
    assert resend.status_code in (403, 404)
    remove = await client.delete(f"/api/v1/members/{other_agency['admin']}", headers=h)
    assert remove.status_code in (403, 404)
    switch = await client.post(
        "/api/v1/auth/switch-membership",
        json={"membership_id": str(other_agency["admin"])},
        headers=h,
    )
    assert switch.status_code == 403

    # Nothing in agency B changed.
    async with migrator_engine.connect() as conn:
        rows = (
            await conn.execute(
                text("SELECT id::text, status FROM memberships WHERE agency_id = :b"),
                {"b": other_agency["agency"]},
            )
        ).all()
    statuses: dict[str, str] = {r[0]: r[1] for r in rows}
    assert statuses[str(other_agency["admin"])] == "active"
    assert statuses[str(other_agency["pending"])] == "pending"
    assert idp.invites_resent == []


async def test_invite_always_lands_in_callers_agency(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    other_agency: dict[str, UUID],
) -> None:
    admin = await login_with_role(client, cognito, idp, migrator_engine, "agency_admin")
    r = await client.post(
        "/api/v1/members/invite",
        headers={"X-CSRF-Token": admin["csrf"], "X-Agency-Id": str(other_agency["agency"])},
        json={
            "email": "cross@example.com",
            "full_name": "Cross",
            "role": "tenant",
            "agency_id": str(other_agency["agency"]),
        },
    )
    assert r.status_code == 201
    async with migrator_engine.connect() as conn:
        agency_of_new = (
            await conn.execute(
                text("SELECT agency_id FROM memberships WHERE id = :m"),
                {"m": r.json()["membership_id"]},
            )
        ).scalar_one()
    assert agency_of_new == admin["agency"]


async def test_own_membership_in_other_agency_is_not_reachable_from_active_agency(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    other_agency: dict[str, UUID],
) -> None:
    admin = await login_with_role(client, cognito, idp, migrator_engine, "agency_admin")
    own_b = await create_membership(
        migrator_engine, other_agency["agency"], admin["user"], "tenant"
    )
    h = {"X-CSRF-Token": admin["csrf"]}
    assert (await client.delete(f"/api/v1/members/{own_b}", headers=h)).status_code == 404
    listed = (await client.get("/api/v1/members?limit=100")).json()["items"]
    assert str(own_b) not in {m["membership_id"] for m in listed}
