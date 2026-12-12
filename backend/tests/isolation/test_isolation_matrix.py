from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import login_with_role
from tests.factories import create_agency, create_membership, create_user
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito, FakeIssuer

pytestmark = pytest.mark.integration
ROLES = ["agency_admin", "agency_staff", "landlord", "tenant"]
AUDIT_B_TARGET = "agency-b-audit-marker"


@pytest.fixture
async def other_agency(migrator_engine: AsyncEngine) -> dict[str, UUID]:
    b = await create_agency(migrator_engine, "Agency B")
    admin_b = await create_membership(
        migrator_engine, b, await create_user(migrator_engine), "agency_admin"
    )
    pending_b = await create_membership(
        migrator_engine, b, await create_user(migrator_engine), "tenant", status="pending"
    )
    async with migrator_engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(b)})
        await conn.execute(
            text(
                "INSERT INTO audit_log (agency_id, action, target_type, target_id, outcome) "
                "VALUES (:a, 'member.remove', 'membership', :t, 'allowed')"
            ),
            {"a": b, "t": AUDIT_B_TARGET},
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
        assert AUDIT_B_TARGET not in targets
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


async def test_me_lists_only_own_memberships_and_a_permissions(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    other_agency: dict[str, UUID],
) -> None:
    admin = await login_with_role(client, cognito, idp, migrator_engine, "agency_admin")
    body = (await client.get("/api/v1/auth/me")).json()
    listed = {m["id"] for m in body["memberships"]}
    assert listed == {str(admin["membership"])}
    assert body["active_membership_id"] == str(admin["membership"])
    assert "staff.invite" in body["permissions"]


async def test_audit_never_returns_other_agency_rows(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    other_agency: dict[str, UUID],
) -> None:
    await login_with_role(client, cognito, idp, migrator_engine, "agency_admin")
    items = (await client.get("/api/v1/audit?limit=100")).json()["items"]
    assert AUDIT_B_TARGET not in {a["target_id"] for a in items}


async def test_own_pending_membership_in_other_agency_cannot_be_resent(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    other_agency: dict[str, UUID],
) -> None:
    admin = await login_with_role(client, cognito, idp, migrator_engine, "agency_admin")
    own_b = await create_membership(
        migrator_engine, other_agency["agency"], admin["user"], "tenant", status="pending"
    )
    r = await client.post(
        f"/api/v1/members/{own_b}/resend-invite", headers={"X-CSRF-Token": admin["csrf"]}
    )
    assert r.status_code in (403, 404)
    assert idp.invites_resent == []


async def _bearer_admin(
    engine: AsyncEngine, idp: FakeIdentityProvider, issuer: FakeIssuer, agency: UUID
) -> tuple[UUID, UUID, dict[str, str]]:
    sub = f"sub-{uuid4()}"
    user = await create_user(engine, sub=sub, email=f"bearer-{uuid4().hex[:8]}@example.test")
    membership = await create_membership(engine, agency, user, "agency_admin")
    idp.totp_subs.add(sub)
    token = issuer.access_token(sub)
    return user, membership, {"Authorization": f"Bearer {token}"}


async def test_bearer_with_foreign_membership_header_is_refused(
    client: AsyncClient,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
    other_agency: dict[str, UUID],
) -> None:
    agency_a = await create_agency(migrator_engine, "Agency A")
    _, _, auth = await _bearer_admin(migrator_engine, idp, issuer, agency_a)
    for foreign in (other_agency["admin"], other_agency["pending"]):
        h = {**auth, "X-Membership-Id": str(foreign)}
        assert (await client.get("/api/v1/members?limit=100", headers=h)).status_code == 403
        assert (await client.get("/api/v1/audit?limit=100", headers=h)).status_code == 403
        resend = await client.post(
            f"/api/v1/members/{other_agency['pending']}/resend-invite", headers=h
        )
        assert resend.status_code in (403, 404)
        remove = await client.delete(f"/api/v1/members/{other_agency['admin']}", headers=h)
        assert remove.status_code in (403, 404)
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


async def test_bearer_with_own_other_agency_membership_is_scoped_to_that_agency_only(
    client: AsyncClient,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
    other_agency: dict[str, UUID],
) -> None:
    agency_a = await create_agency(migrator_engine, "Agency A")
    peer_a = await create_membership(
        migrator_engine, agency_a, await create_user(migrator_engine), "tenant"
    )
    user, own_a, auth = await _bearer_admin(migrator_engine, idp, issuer, agency_a)
    own_b = await create_membership(migrator_engine, other_agency["agency"], user, "agency_admin")
    h = {**auth, "X-Membership-Id": str(own_b)}
    listed = (await client.get("/api/v1/members?limit=100", headers=h)).json()["items"]
    ids = {m["membership_id"] for m in listed}
    assert str(other_agency["admin"]) in ids
    assert ids.isdisjoint({str(own_a), str(peer_a)})
    # Acting on agency A resources while scoped to B is refused.
    assert (await client.delete(f"/api/v1/members/{peer_a}", headers=h)).status_code == 404
    audit = (await client.get("/api/v1/audit?limit=100", headers=h)).json()["items"]
    assert str(peer_a) not in {a["target_id"] for a in audit}


async def test_invite_by_other_agency_does_not_rename_existing_user(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    other_agency: dict[str, UUID],
) -> None:
    sub = f"sub-{uuid4()}"
    email = f"shared-{uuid4().hex[:8]}@example.com"
    await create_user(migrator_engine, email=email, sub=sub, full_name="Real Name")
    idp.users[email] = sub  # same Cognito identity: invite resolves to the existing user
    admin = await login_with_role(client, cognito, idp, migrator_engine, "agency_admin")
    r = await client.post(
        "/api/v1/members/invite",
        headers={"X-CSRF-Token": admin["csrf"]},
        json={"email": email, "full_name": "Agency A Chosen Name", "role": "tenant"},
    )
    assert r.status_code == 201
    async with migrator_engine.connect() as conn:
        row = (
            await conn.execute(
                text("SELECT full_name, email::text FROM users WHERE cognito_sub = :s"),
                {"s": sub},
            )
        ).one()
    assert tuple(row) == ("Real Name", email)
