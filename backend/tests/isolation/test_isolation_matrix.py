import re
from datetime import date, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import bearer_for_role, login_as, login_with_role, me
from tests.factories import (
    add_tenancy_tenant,
    audit_rows,
    create_agency,
    create_application,
    create_landlord_link,
    create_listing,
    create_listing_photo,
    create_membership,
    create_property,
    create_tenancy,
    create_user,
)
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


# ---------------------------------------------------------------------------------------------
# Part B: every properties, tenancies, listings, applications and people endpoint.
# ---------------------------------------------------------------------------------------------

LETTINGS_ROLES = ["agency_admin", "agency_staff", "landlord", "tenant", "applicant"]
AUTH_MODES = ["cookie", "bearer"]
FUTURE = (date.today() + timedelta(days=60)).isoformat()


async def _lettings_world(engine: AsyncEngine, agency: UUID | None = None) -> dict[str, UUID]:
    """One agency's records: a property with a landlord, a draft tenancy with a tenant, a
    published listing with a photo, and an application whose lead is an applicant member."""
    agency = agency or await create_agency(engine)
    prop = await create_property(engine, agency, approval_authority="agency")
    landlord = await create_user(engine, full_name="Lorna Landlord")
    await create_membership(engine, agency, landlord, "landlord")
    await create_landlord_link(engine, agency, prop, landlord)
    tenant = await create_user(engine, full_name="Tom Tenant")
    await create_membership(engine, agency, tenant, "tenant")
    tenancy = await create_tenancy(engine, agency, prop)
    await add_tenancy_tenant(engine, agency, tenancy, user_id=tenant, is_lead=True)
    listing = await create_listing(engine, agency, prop, status="published")
    photo = await create_listing_photo(engine, agency, listing)
    applicant = await create_user(engine, full_name="Amelia Grant")
    await create_membership(engine, agency, applicant, "applicant")
    application = await create_application(
        engine, agency, listing, applicant, lead_full_name="Amelia Grant"
    )
    async with engine.connect() as conn:
        person = (
            await conn.execute(
                text("SELECT id FROM application_people WHERE application_id = :a"),
                {"a": application},
            )
        ).scalar_one()
    return {
        "agency": agency,
        "property": prop,
        "landlord": landlord,
        "tenant": tenant,
        "tenancy": tenancy,
        "listing": listing,
        "photo": photo,
        "applicant": applicant,
        "application": application,
        "person": person,
    }


# (method, path template, json body, permission checked by the route)
RECORD_ENDPOINTS: list[tuple[str, str, Any, str]] = [
    ("GET", "/api/v1/properties/{property}", None, "properties.view"),
    ("PATCH", "/api/v1/properties/{property}", {"bedrooms": 3}, "properties.manage"),
    ("POST", "/api/v1/properties/{property}/archive", None, "properties.manage"),
    (
        "PUT",
        "/api/v1/properties/{property}/approval-authority",
        {"approval_authority": "landlord"},
        "properties.set_approval",
    ),
    (
        "POST",
        "/api/v1/properties/{property}/landlords",
        {"invite": {"email": "new-landlord@example.com", "full_name": "New Landlord"}},
        "properties.manage",
    ),
    ("DELETE", "/api/v1/properties/{property}/landlords/{landlord}", None, "properties.manage"),
    (
        "PUT",
        "/api/v1/properties/{property}/landlords/{landlord}/primary",
        None,
        "properties.manage",
    ),
    (
        "POST",
        "/api/v1/properties/{property}/listing",
        {
            "headline": "Flat",
            "description": "A flat.",
            "area_label": "Bow",
            "rent_pence": 100000,
            "rent_frequency": "monthly",
            "available_from": FUTURE,
        },
        "listings.manage",
    ),
    (
        "POST",
        "/api/v1/tenancies",
        {
            "property_id": "{property}",
            "start_date": FUTURE,
            "rent_pence": 100000,
            "rent_frequency": "monthly",
        },
        "tenancies.manage",
    ),
    ("GET", "/api/v1/tenancies/{tenancy}", None, "tenancies.view"),
    ("PATCH", "/api/v1/tenancies/{tenancy}", {"rent_pence": 120000}, "tenancies.manage"),
    (
        "PUT",
        "/api/v1/tenancies/{tenancy}/tenants",
        {"tenants": [{"user_id": "{tenant}", "is_lead": True}]},
        "tenancies.manage",
    ),
    ("DELETE", "/api/v1/tenancies/{tenancy}", None, "tenancies.manage"),
    ("POST", "/api/v1/tenancies/{tenancy}/activate", None, "tenancies.manage"),
    (
        "POST",
        "/api/v1/tenancies/{tenancy}/end",
        {"ended_on": FUTURE, "end_reason": "other"},
        "tenancies.manage",
    ),
    ("GET", "/api/v1/listings/{listing}", None, "listings.manage"),
    ("PATCH", "/api/v1/listings/{listing}", {"headline": "Changed"}, "listings.manage"),
    ("POST", "/api/v1/listings/{listing}/publish", None, "listings.manage"),
    ("POST", "/api/v1/listings/{listing}/close", None, "listings.manage"),
    ("POST", "/api/v1/listings/{listing}/photos", None, "listings.manage"),
    ("POST", "/api/v1/listings/{listing}/photos/{photo}/complete", None, "listings.manage"),
    (
        "PUT",
        "/api/v1/listings/{listing}/photos/order",
        {"photo_ids": ["{photo}"]},
        "listings.manage",
    ),
    ("DELETE", "/api/v1/listings/{listing}/photos/{photo}", None, "listings.manage"),
    ("GET", "/api/v1/applications/{application}", None, "applications.view"),
    ("POST", "/api/v1/applications/{application}/withdraw", None, "applications.apply"),
    (
        "PUT",
        "/api/v1/applications/{application}/people/{person}/checks/{check_type_key}",
        {"status": "passed"},
        "applications.review",
    ),
    ("POST", "/api/v1/applications/{application}/approve", None, "applications.decide"),
    (
        "POST",
        "/api/v1/applications/{application}/reject",
        {"reason": "No"},
        "applications.decide",
    ),
    ("GET", "/api/v1/people/{applicant}", None, "people.view"),
    (
        "POST",
        "/api/v1/people/{applicant}/erase",
        {"confirm_name": "Amelia Grant"},
        "personal_data.erase",
    ),
]

# Collection routes: checked by the list tests below instead of RECORD_ENDPOINTS.
LIST_ENDPOINTS: list[tuple[str, str, str]] = [
    ("/api/v1/properties", "properties.view", "property_id"),
    ("/api/v1/tenancies", "tenancies.view", "property_id"),
    ("/api/v1/listings", "listings.manage", "property_id"),
    ("/api/v1/applications", "applications.view", "property_id"),
]
COLLECTION_ROUTES = {
    ("GET", "/api/v1/properties"),
    ("POST", "/api/v1/properties"),
    ("GET", "/api/v1/tenancies"),
    ("GET", "/api/v1/listings"),
    ("GET", "/api/v1/applications"),
}
LETTINGS_PREFIXES = ("/properties", "/tenancies", "/listings", "/applications", "/people")


def _fill(value: Any, world: dict[str, UUID]) -> Any:
    if isinstance(value, str):
        return value.format(check_type_key="right_to_rent", **{k: str(v) for k, v in world.items()})
    if isinstance(value, list):
        return [_fill(v, world) for v in value]
    if isinstance(value, dict):
        return {k: _fill(v, world) for k, v in value.items()}
    return value


def _template(path: str) -> str:
    """'/api/v1/properties/{property}' -> '/api/v1/properties/{}' for route comparison."""
    return re.sub(r"\{[a-z_]+\}", "{}", path)


async def _role_permissions(engine: AsyncEngine, role: str) -> set[str]:
    async with engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT p.key FROM role_permissions rp JOIN roles r ON r.id = rp.role_id "
                "JOIN permissions p ON p.id = rp.permission_id WHERE r.key = :r"
            ),
            {"r": role},
        )
        return {r[0] for r in rows}


async def _caller(
    mode: str,
    role: str,
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    engine: AsyncEngine,
    agency: UUID,
) -> dict[str, str]:
    if mode == "cookie":
        me_a = await login_with_role(client, cognito, idp, engine, role, agency)
        return {"X-CSRF-Token": me_a["csrf"]}
    bearer = await bearer_for_role(issuer, idp, engine, role, agency)
    client.cookies.clear()
    headers: dict[str, str] = bearer["headers"]
    return headers


SNAPSHOT_SQL: list[tuple[str, str]] = [
    ("SELECT archived_at, bedrooms, approval_authority FROM properties WHERE id = :id", "property"),
    (
        "SELECT count(*), bool_or(is_primary) FROM property_landlords WHERE property_id = :id",
        "property",
    ),
    ("SELECT status, rent_pence FROM tenancies WHERE id = :id", "tenancy"),
    ("SELECT count(*) FROM tenancy_tenants WHERE tenancy_id = :id", "tenancy"),
    (
        "SELECT status, headline, accepting_applications FROM listings WHERE id = :id",
        "listing",
    ),
    ("SELECT count(*), max(status) FROM listing_photos WHERE listing_id = :id", "listing"),
    ("SELECT status FROM applications WHERE id = :id", "application"),
    (
        "SELECT count(*) FROM application_checks WHERE application_person_id = :id "
        "AND status <> 'pending'",
        "person",
    ),
    ("SELECT full_name, erased_at FROM users WHERE id = :id", "applicant"),
    ("SELECT count(*) FROM tenancies WHERE property_id = :id", "property"),
    ("SELECT count(*) FROM listings WHERE property_id = :id", "property"),
]


async def _snapshot(engine: AsyncEngine, world: dict[str, UUID]) -> list[tuple[Any, ...]]:
    """Everything the endpoints could change in one agency's world."""
    rows = []
    async with engine.connect() as conn:
        for sql, key in SNAPSHOT_SQL:
            rows.append(tuple((await conn.execute(text(sql), {"id": world[key]})).one()))
    return rows


def test_matrix_covers_every_lettings_route(app: FastAPI) -> None:
    """A new lettings route fails this test until it is added to the matrix."""
    routes = {
        (method.upper(), _template(path))
        for path, operations in app.openapi()["paths"].items()
        if path.startswith(tuple(f"/api/v1{p}" for p in LETTINGS_PREFIXES))
        for method in operations
    }
    covered = {(m, _template(p)) for m, p, _, _ in RECORD_ENDPOINTS} | COLLECTION_ROUTES
    assert routes == covered


@pytest.mark.parametrize("mode", AUTH_MODES)
@pytest.mark.parametrize("role", LETTINGS_ROLES)
async def test_lettings_records_of_other_agency_are_unreachable(
    role: str,
    mode: str,
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    world_b = await _lettings_world(migrator_engine)
    before = await _snapshot(migrator_engine, world_b)
    agency_a = await create_agency(migrator_engine)
    h = await _caller(mode, role, client, cognito, idp, issuer, migrator_engine, agency_a)
    permissions = await _role_permissions(migrator_engine, role)
    invited_before = dict(idp.users)
    got, expected = {}, {}
    for method, path, body, permission in RECORD_ENDPOINTS:
        r = await client.request(method, _fill(path, world_b), headers=h, json=_fill(body, world_b))
        got[(method, path)] = r.status_code
        expected[(method, path)] = 404 if permission in permissions else 403
    assert got == expected
    assert await _snapshot(migrator_engine, world_b) == before
    assert idp.users == invited_before and idp.disabled == []  # no invite, no disable
    if 403 in expected.values():
        denied = await audit_rows(migrator_engine, agency_a)
        assert any(d["outcome"] == "denied" for d in denied)


@pytest.mark.parametrize("mode", AUTH_MODES)
@pytest.mark.parametrize("role", LETTINGS_ROLES)
async def test_lettings_lists_never_show_other_agency(
    role: str,
    mode: str,
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    world_b = await _lettings_world(migrator_engine)
    agency_a = await create_agency(migrator_engine)
    h = await _caller(mode, role, client, cognito, idp, issuer, migrator_engine, agency_a)
    permissions = await _role_permissions(migrator_engine, role)
    b_ids = {str(v) for v in world_b.values()}
    for path, permission, filter_name in LIST_ENDPOINTS:
        for url in (f"{path}?limit=100", f"{path}?{filter_name}={world_b['property']}"):
            r = await client.get(url, headers=h)
            if permission not in permissions:
                assert r.status_code == 403, (url, r.text)
                continue
            assert r.status_code == 200, (url, r.text)
            assert b_ids.isdisjoint({i["id"] for i in r.json()["items"]}), url


@pytest.mark.parametrize("mode", AUTH_MODES)
async def test_resolvers_keep_people_to_their_own_records(
    mode: str,
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    """Same agency: landlord, tenant and applicant A see their records; B's are not found."""
    world_a = await _lettings_world(migrator_engine)
    world_b = await _lettings_world(migrator_engine, world_a["agency"])
    own = {
        "landlord": [
            f"/api/v1/properties/{world_a['property']}",
            f"/api/v1/tenancies/{world_a['tenancy']}",
            f"/api/v1/applications/{world_a['application']}",
        ],
        "tenant": [f"/api/v1/tenancies/{world_a['tenancy']}"],
        "applicant": [f"/api/v1/applications/{world_a['application']}"],
    }
    lists = {
        "landlord": ["/api/v1/properties", "/api/v1/tenancies", "/api/v1/applications"],
        "tenant": ["/api/v1/tenancies"],
        "applicant": ["/api/v1/applications"],
    }
    for role, paths in own.items():
        if mode == "cookie":
            await login_as(
                client,
                cognito,
                sub=await _sub(migrator_engine, world_a[role]),
                email=f"{role}-{uuid4().hex[:6]}@example.com",
            )
            h: dict[str, str] = {}
        else:
            client.cookies.clear()
            bearer = await bearer_for_role(
                issuer, idp, migrator_engine, role, world_a["agency"], world_a[role]
            )
            h = bearer["headers"]
        for path in paths:
            assert (await client.get(path, headers=h)).status_code == 200, (role, path)
            other = path.replace(str(world_a[_kind(path)]), str(world_b[_kind(path)]))
            assert (await client.get(other, headers=h)).status_code == 404, (role, other)
        b_ids = {str(v) for v in world_b.values()}
        for path in lists[role]:
            items = (await client.get(path, headers=h)).json()["items"]
            assert items and b_ids.isdisjoint({i["id"] for i in items}), (role, path)
        landlord_only = f"/api/v1/applications/{world_a['application']}/approve"
        if role == "applicant":
            assert (await client.post(landlord_only, headers=h)).status_code == 403


def _kind(path: str) -> str:
    return {
        "properties": "property",
        "tenancies": "tenancy",
        "applications": "application",
    }[path.split("/")[3]]


async def _sub(engine: AsyncEngine, user: UUID) -> str:
    async with engine.connect() as conn:
        sub: str = (
            await conn.execute(text("SELECT cognito_sub FROM users WHERE id = :u"), {"u": user})
        ).scalar_one()
    return sub


@pytest.mark.parametrize("mode", AUTH_MODES)
async def test_signed_in_user_without_membership_reaches_no_agency_route(
    mode: str,
    client: AsyncClient,
    cognito: FakeCognito,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    world = await _lettings_world(migrator_engine)
    sub = f"sub-{uuid4()}"
    email = f"nobody-{uuid4().hex[:8]}@example.com"
    if mode == "cookie":
        await login_as(client, cognito, sub=sub, email=email)
        h = {"X-CSRF-Token": (await me(client))["csrf_token"]}
    else:
        await create_user(migrator_engine, sub=sub, email=email)
        h = {"Authorization": f"Bearer {issuer.access_token(sub)}"}
    before = await _snapshot(migrator_engine, world)
    for method, path, body, _ in RECORD_ENDPOINTS:
        r = await client.request(method, _fill(path, world), headers=h, json=_fill(body, world))
        assert r.status_code == 403, (method, path, r.text)
    for path, _, _ in LIST_ENDPOINTS:
        assert (await client.get(path, headers=h)).status_code == 403
    assert await _snapshot(migrator_engine, world) == before
