import re
from datetime import UTC, date, datetime, timedelta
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
    create_application_check,
    create_attachment,
    create_complaint,
    create_conversation,
    create_deposit,
    create_deposit_deduction,
    create_evidence,
    create_follow_up,
    create_inspection,
    create_inspection_report,
    create_issue,
    create_landlord_link,
    create_listing,
    create_listing_photo,
    create_membership,
    create_message,
    create_notification,
    create_property,
    create_rent_account,
    create_rent_deduction,
    create_rent_entry,
    create_self_managed_workspace,
    create_tenancy,
    create_user,
    create_viewing,
    make_operator,
    observation,
    room,
    set_agreement_state,
    sync_listing,
    workspace_owner,
)
from tests.fakes import FakeEmailSender, FakeIdentityProvider
from tests.oidc_fakes import FakeCognito, FakeIssuer

pytestmark = pytest.mark.integration
ROLES = ["agency_admin", "agency_staff", "landlord", "tenant", "owner_landlord"]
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
    removed_user = await create_user(migrator_engine, full_name="Rhea Removed-B")
    removed_b = await create_membership(
        migrator_engine, b, removed_user, "landlord", status="removed"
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
    return {
        "agency": b,
        "admin": admin_b,
        "pending": pending_b,
        "removed": removed_b,
        "removed_user": removed_user,
    }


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


async def _memberships_of(engine: AsyncEngine, agency: UUID) -> list[tuple[Any, ...]]:
    async with engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT m.id, m.user_id, m.role_id, m.status, m.invite_sent_at "
                "FROM memberships m WHERE m.agency_id = :a ORDER BY m.id"
            ),
            {"a": agency},
        )
        return [tuple(r) for r in rows]


@pytest.mark.parametrize("mode", ["cookie", "bearer"])
@pytest.mark.parametrize("role", ["agency_admin", "agency_staff", "owner_landlord"])
async def test_member_actions_never_reach_another_agency(
    role: str,
    mode: str,
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    outbox: FakeEmailSender,
    migrator_engine: AsyncEngine,
    other_agency: dict[str, UUID],
) -> None:
    """Spec 12, section 12: restore, role change, remove, resend and the person page answer
    404 for another agency's rows (403 where the caller may not use the action at all), and
    nothing there changes. The caller's own membership in that agency is no way in either."""
    agency_b = other_agency["agency"]
    agency_a = await _caller_agency(role, migrator_engine)
    if mode == "cookie":
        who = await login_with_role(client, cognito, idp, migrator_engine, role, agency_a)
        h = {"X-CSRF-Token": who["csrf"]}
    else:
        who = await bearer_for_role(issuer, idp, migrator_engine, role, agency_a)
        client.cookies.clear()
        h = who["headers"]
    own_b = await create_membership(
        migrator_engine, agency_b, who["user"], "landlord", status="removed"
    )
    before = await _memberships_of(migrator_engine, agency_b)
    probes: list[tuple[str, str, Any]] = [
        ("POST", f"/api/v1/members/{other_agency['removed']}/restore", None),
        ("POST", f"/api/v1/members/{own_b}/restore", None),
        ("POST", f"/api/v1/members/{other_agency['admin']}/role", {"role": "agency_staff"}),
        ("POST", f"/api/v1/members/{other_agency['pending']}/resend-invite", None),
        ("DELETE", f"/api/v1/members/{other_agency['pending']}", None),
        ("DELETE", f"/api/v1/members/{other_agency['admin']}", None),
        ("GET", f"/api/v1/people/{other_agency['removed_user']}", None),
    ]
    admin_only = "/role"
    for method, path, body in probes:
        r = await client.request(method, path, headers=h, json=body)
        expected = FORBIDDEN if path.endswith(admin_only) and role != "agency_admin" else NOT_FOUND
        assert _problem(r) == expected, (role, method, path, r.text)
    # Resend all pending and leave take no id: they act on the caller's workspace only.
    for group in ("team", "landlords", "tenants"):
        r = await client.post("/api/v1/members/resend-pending", json={"group": group}, headers=h)
        assert r.status_code in (200, 403), (role, group, r.text)
        if r.status_code == 200:
            assert r.json() == {"sent": 0, "skipped": 0, "failed": 0}
    assert await _memberships_of(migrator_engine, agency_b) == before
    assert idp.invites_resent == [] and outbox.sent == []


@pytest.mark.parametrize("mode", ["cookie", "bearer"])
@pytest.mark.parametrize(
    "role", ["agency_admin", "agency_staff", "landlord", "tenant", "applicant", "owner_landlord"]
)
async def test_the_people_list_never_shows_another_agency(
    role: str,
    mode: str,
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
    other_agency: dict[str, UUID],
) -> None:
    """Spec 12, D16: every group, every state and a search for a name that only the other
    agency has. A role without `people.view` (or `staff.view` for the team) gets 403."""
    agency_b = other_agency["agency"]
    for member_role, name in (("agency_staff", "Stan Staff-B"), ("tenant", "Tia Tenant-B")):
        person = await create_user(migrator_engine, full_name=name)
        await create_membership(migrator_engine, agency_b, person, member_role)
    b_rows = await _memberships_of(migrator_engine, agency_b)
    b_ids = {str(r[0]) for r in b_rows} | {str(r[1]) for r in b_rows}
    agency_a = await _caller_agency(role, migrator_engine)
    if mode == "cookie":
        await login_with_role(client, cognito, idp, migrator_engine, role, agency_a)
        h: dict[str, str] = {}
    else:
        bearer = await bearer_for_role(issuer, idp, migrator_engine, role, agency_a)
        client.cookies.clear()
        h = bearer["headers"]
    local = await create_user(migrator_engine, full_name="Lena Local")
    await create_membership(migrator_engine, agency_a, local, "landlord")
    permissions = await _role_permissions(migrator_engine, role)
    if "people.view" in permissions:  # the list is not simply empty
        own = await client.get("/api/v1/people", params={"group": "landlords"}, headers=h)
        assert "Lena Local" in [i["full_name"] for i in own.json()["items"]]
    for group in ("team", "landlords", "tenants"):
        allowed = "people.view" in permissions and (group != "team" or "staff.view" in permissions)
        searches: list[dict[str, str]] = [{}, {"state": "removed"}, {"state": "invited"}]
        searches += [{"q": "-B"}, {"q": "Rhea", "state": "removed"}]
        for extra in searches:
            r = await client.get("/api/v1/people", params={"group": group} | extra, headers=h)
            if not allowed:
                assert _problem(r) == FORBIDDEN, (role, group, r.text)
                continue
            assert r.status_code == 200, (role, group, r.text)
            seen = {i["membership_id"] for i in r.json()["items"]}
            seen |= {i["user_id"] for i in r.json()["items"]}
            assert b_ids.isdisjoint(seen), (role, group, extra)
            assert "-B" not in r.text


async def _bearer_admin(
    engine: AsyncEngine, idp: FakeIdentityProvider, issuer: FakeIssuer, agency: UUID
) -> tuple[UUID, UUID, dict[str, str]]:
    sub = f"sub-{uuid4()}"
    user = await create_user(engine, sub=sub, email=f"bearer-{uuid4().hex[:8]}@example.test")
    membership = await create_membership(engine, agency, user, "agency_admin")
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

LETTINGS_ROLES = [
    "agency_admin",
    "agency_staff",
    "landlord",
    "tenant",
    "applicant",
    "owner_landlord",
]
# Roles that see every record of their agency or workspace.
AGENCY_WIDE_ROLES = ("agency_admin", "agency_staff", "owner_landlord")
AUTH_MODES = ["cookie", "bearer"]
FUTURE = (date.today() + timedelta(days=60)).isoformat()
BOOK_AT = (datetime.now(UTC) + timedelta(days=7)).isoformat()


async def _workspace_owner_of(engine: AsyncEngine, agency: UUID) -> UUID | None:
    """The owner of a self-managed workspace, or None for an agency."""
    async with engine.connect() as conn:
        owner: UUID | None = (
            await conn.execute(
                text("SELECT owner_user_id FROM agencies WHERE id = :a"), {"a": agency}
            )
        ).scalar_one()
    return owner


async def _caller_agency(role: str, engine: AsyncEngine) -> UUID:
    """Where a caller with `role` works: its own new workspace for the owner role, otherwise
    a new agency."""
    if role == "owner_landlord":
        workspace, _ = await create_self_managed_workspace(engine, await create_user(engine))
        return workspace
    return await create_agency(engine)


async def _lettings_world(
    engine: AsyncEngine, agency: UUID | None = None, approval_authority: str | None = None
) -> dict[str, UUID]:
    """One agency's records: a property with a landlord, a draft tenancy with a tenant, a
    published listing with a photo, an application whose lead is an applicant member, that
    applicant's viewing request for the listing, the draft's agreement under review (its
    unsigned file and the tenant's received signed copy), the tenant's tenancy conversation
    with one message and its attachment, the tenant's issue with a clean photo, the
    tenant's complaint, a routine inspection proposed for today on the draft tenancy with
    a shared report version whose flagged observation has a follow-up, and the tenant's earlier
    tenancy of the property (ended) with rent tracked and one payment.
    In a self-managed workspace the authority is `landlord` and the owner is a co-landlord
    (as on every property they create)."""
    agency = agency or await create_agency(engine)
    owner = await _workspace_owner_of(engine, agency)
    authority = approval_authority or ("agency" if owner is None else "landlord")
    prop = await create_property(engine, agency, approval_authority=authority)
    landlord = await create_user(engine, full_name="Lorna Landlord")
    await create_membership(engine, agency, landlord, "landlord")
    await create_landlord_link(engine, agency, prop, landlord)
    if owner is not None:
        await create_landlord_link(engine, agency, prop, owner, is_primary=False)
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
    await create_application_check(engine, agency, person, "affordability")  # apply makes these
    viewing = await create_viewing(engine, agency, listing, applicant)
    agreement = await set_agreement_state(engine, agency, tenancy, "under_agency_review")
    conversation = await create_conversation(engine, agency, prop, tenant, tenancy_id=tenancy)
    message = await create_message(engine, agency, conversation, tenant)
    attachment = await create_attachment(engine, agency, conversation, tenant, message_id=message)
    issue = await create_issue(engine, agency, prop, tenant, tenancy_id=tenancy)
    evidence = await create_evidence(
        engine, agency, prop, tenant, tenancy_id=tenancy, issue_id=issue
    )
    complaint = await create_complaint(engine, agency, prop, tenancy, tenant)
    created_by = owner if owner is not None else landlord
    inspection = await create_inspection(engine, agency, prop, created_by, tenancy_id=tenancy)
    flagged = uuid4()
    report = await create_inspection_report(
        engine,
        agency,
        inspection,
        created_by,
        shared=True,
        rooms=[room(observations=[observation(follow_up=True, observation_id=flagged)])],
    )
    follow_up = await create_follow_up(engine, agency, inspection, report, flagged)
    started = date.today() - timedelta(days=400)
    rent_tenancy = await create_tenancy(engine, agency, prop, status="ended", start_date=started)
    await add_tenancy_tenant(engine, agency, rent_tenancy, user_id=tenant, is_lead=True)
    await create_rent_account(engine, agency, rent_tenancy, created_by, first_due_on=started)
    rent_entry = await create_rent_entry(
        engine, agency, rent_tenancy, created_by, effective_on=started
    )
    deposit = await create_deposit(engine, agency, rent_tenancy, created_by, received_on=started)
    rent_deduction = await create_rent_deduction(engine, agency, prop, created_by)
    deposit_deduction = await create_deposit_deduction(
        engine, agency, rent_tenancy, deposit, created_by
    )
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
        "viewing": viewing,
        "agreement": agreement["agreement"],
        "agreement_file": agreement["unsigned"],
        "signer": agreement["signers"][0],
        "conversation": conversation,
        "message": message,
        "attachment": attachment,
        "issue": issue,
        "evidence": evidence,
        "complaint": complaint,
        "inspection": inspection,
        "follow_up": follow_up,
        "rent_tenancy": rent_tenancy,
        "rent_entry": rent_entry,
        "deposit": deposit,
        "rent_deduction": rent_deduction,
        "deposit_deduction": deposit_deduction,
        "version": 1,  # type: ignore[dict-item]  # the report version in paths
    }


# (method, path template, json body, permission checked by the route)
RECORD_ENDPOINTS: list[tuple[str, str, Any, str]] = [
    ("GET", "/api/v1/properties/{property}", None, "properties.view"),
    ("GET", "/api/v1/properties/{property}/access", None, "properties.view"),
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
    ("POST", "/api/v1/tenancies/{tenancy}/archive", None, "move_out.manage"),
    (
        "POST",
        "/api/v1/tenancies/{tenancy}/renewal",
        {
            "start_date": "2030-01-01",
            "end_date": None,
            "rent_pence": 100000,
            "rent_frequency": "monthly",
        },
        "tenancies.manage",
    ),
    ("GET", "/api/v1/tenancies/{tenancy}/move-out", None, "move_out.view"),
    (
        "PUT",
        "/api/v1/tenancies/{tenancy}/move-out",
        {
            "move_out_on": None,
            "keys_returned_on": None,
            "keys_note": "",
            "meters_read_on": None,
            "meter_readings": "",
            "deposit_response": "not_recorded",
            "deposit_returned_on": None,
            "note": "",
        },
        "move_out.manage",
    ),
    (
        "PUT",
        "/api/v1/tenancies/{tenancy}/move-out/forwarding-address",
        {"address": "1 Road"},
        "move_out.give_address",
    ),
    (
        "POST",
        "/api/v1/tenancies/{tenancy}/notice",
        {"given_by": "tenant", "given_on": "2026-01-01", "last_day": "2026-02-01", "note": ""},
        "move_out.manage",
    ),
    ("POST", "/api/v1/tenancies/{tenancy}/notice/withdraw", {"reason": "Hi"}, "move_out.manage"),
    (
        "POST",
        "/api/v1/tenancies/{rent_tenancy}/deposit/deductions",
        {
            "request_key": "7d0e3b9a-1c2f-4a5b-9c8d-6e7f8a9b0c1d",
            "category": "cleaning",
            "description": "Hi",
            "amount_pence": 100,
        },
        "move_out.manage",
    ),
    (
        "POST",
        "/api/v1/deposit-deductions/{deposit_deduction}/reverse",
        {"reason": "Hi"},
        "move_out.manage",
    ),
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
    ("DELETE", "/api/v1/tenancies/{tenancy}/end", None, "tenancies.manage"),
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
    ("GET", "/api/v1/viewings/{viewing}", None, "viewings.view"),
    ("POST", "/api/v1/viewings/{viewing}/schedule", {"starts_at": BOOK_AT}, "viewings.manage"),
    ("POST", "/api/v1/viewings/{viewing}/confirm", None, "viewings.request"),
    ("POST", "/api/v1/viewings/{viewing}/cancel", {"reason": "other"}, "viewings.manage"),
    ("POST", "/api/v1/viewings/{viewing}/outcome", {"outcome": "attended"}, "viewings.manage"),
    ("GET", "/api/v1/tenancies/{tenancy}/agreement", None, "agreements.view"),
    ("GET", "/api/v1/agreements/{agreement}", None, "agreements.view"),
    ("GET", "/api/v1/agreements/{agreement}/events", None, "agreements.view"),
    (
        "POST",
        "/api/v1/agreements/{agreement}/files/presign",
        {"kind": "unsigned"},
        "agreements.manage",
    ),
    (
        "POST",
        "/api/v1/agreements/{agreement}/files",
        {"upload_id": "{agreement_file}", "kind": "unsigned", "filename": "a.pdf"},
        "agreements.manage",
    ),
    (
        "GET",
        "/api/v1/agreements/{agreement}/files/{agreement_file}/download",
        None,
        "agreements.view",
    ),
    ("POST", "/api/v1/agreements/{agreement}/approve", None, "agreements.approve"),
    ("POST", "/api/v1/agreements/{agreement}/release", {}, "agreements.manage"),
    ("POST", "/api/v1/agreements/{agreement}/review", None, "agreements.manage"),
    ("POST", "/api/v1/agreements/{agreement}/signers/{signer}/accept", None, "agreements.manage"),
    (
        "POST",
        "/api/v1/agreements/{agreement}/signers/{signer}/correction",
        {"reason": "Unsigned"},
        "agreements.manage",
    ),
    (
        "POST",
        "/api/v1/agreements/{agreement}/complete",
        {"executed_file_id": "{agreement_file}"},
        "agreements.manage",
    ),
    ("POST", "/api/v1/agreements/{agreement}/cancel", {"reason": "Wrong"}, "agreements.manage"),
    (
        "POST",
        "/api/v1/conversations",
        {"kind": "tenancy", "tenancy_id": "{tenancy}", "subject": "Hi", "body": "Hello"},
        "messages.use",
    ),
    ("GET", "/api/v1/conversations/{conversation}", None, "messages.use"),
    ("GET", "/api/v1/conversations/{conversation}/messages", None, "messages.use"),
    ("POST", "/api/v1/conversations/{conversation}/messages", {"body": "Hi"}, "messages.use"),
    ("POST", "/api/v1/conversations/{conversation}/read", None, "messages.use"),
    (
        "POST",
        "/api/v1/conversations/{conversation}/attachments/presign",
        {"filename": "a.pdf", "size_bytes": 10},
        "messages.use",
    ),
    (
        "POST",
        "/api/v1/conversations/{conversation}/attachments/{attachment}/confirm",
        None,
        "messages.use",
    ),
    (
        "GET",
        "/api/v1/conversations/{conversation}/attachments/{attachment}/download",
        None,
        "messages.use",
    ),
    (
        "GET",
        "/api/v1/conversations/{conversation}/messages/{message}/deliveries",
        None,
        "messages.manage",
    ),
    (
        "POST",
        "/api/v1/issues",
        {"tenancy_id": "{tenancy}", "category": "other", "title": "Hi", "description": "Hello"},
        "issues.manage",
    ),
    (
        "POST",
        "/api/v1/issues/files/presign",
        {"tenancy_id": "{tenancy}", "filename": "a.jpg", "size_bytes": 10},
        "issues.manage",
    ),
    ("GET", "/api/v1/issues/{issue}", None, "issues.view"),
    ("GET", "/api/v1/issues/{issue}/updates", None, "issues.view"),
    ("POST", "/api/v1/issues/{issue}/updates", {"body": "Hi"}, "issues.view"),
    ("POST", "/api/v1/issues/{issue}/reopen", {"reason": "Hi"}, "issues.view"),
    ("PATCH", "/api/v1/issues/{issue}", {"priority": "high"}, "issues.update"),
    (
        "POST",
        "/api/v1/issues/{issue}/files/presign",
        {"filename": "a.jpg", "size_bytes": 10},
        "issues.view",
    ),
    (
        "POST",
        "/api/v1/complaints",
        {"tenancy_id": "{tenancy}", "category": "other", "title": "Hi", "description": "Hello"},
        "complaints.manage",
    ),
    (
        "POST",
        "/api/v1/complaints/files/presign",
        {"tenancy_id": "{tenancy}", "filename": "a.pdf", "size_bytes": 10},
        "complaints.manage",
    ),
    ("GET", "/api/v1/complaints/{complaint}", None, "complaints.view"),
    ("GET", "/api/v1/complaints/{complaint}/updates", None, "complaints.view"),
    (
        "POST",
        "/api/v1/complaints/{complaint}/updates",
        {"kind": "response", "body": "Hi"},
        "complaints.view",
    ),
    (
        "POST",
        "/api/v1/complaints/{complaint}/files/presign",
        {"filename": "a.pdf", "size_bytes": 10},
        "complaints.view",
    ),
    (
        "POST",
        "/api/v1/complaints/{complaint}/status",
        {"status": "acknowledged"},
        "complaints.manage",
    ),
    ("PATCH", "/api/v1/complaints/{complaint}", {"response_due_on": None}, "complaints.manage"),
    (
        "POST",
        "/api/v1/complaints/{complaint}/close",
        {"outcome": "upheld", "final_response": "Hi"},
        "complaints.manage",
    ),
    ("GET", "/api/v1/properties/{property}/inspection-plan", None, "inspections.view"),
    (
        "PUT",
        "/api/v1/properties/{property}/inspection-plan",
        {"interval_months": None},
        "inspections.manage",
    ),
    (
        "POST",
        "/api/v1/inspections",
        {"property_id": "{property}", "purpose": "routine", "planned_on": "2030-01-07"},
        "inspections.manage",
    ),
    ("GET", "/api/v1/inspections/{inspection}", None, "inspections.view"),
    ("GET", "/api/v1/inspections/{inspection}/updates", None, "inspections.view"),
    (
        "POST",
        "/api/v1/inspections/{inspection}/schedule",
        {"planned_on": "2030-01-08"},
        "inspections.manage",
    ),
    ("POST", "/api/v1/inspections/{inspection}/cancel", {}, "inspections.manage"),
    ("POST", "/api/v1/inspections/{inspection}/decline", {"reason": "Hi"}, "inspections.manage"),
    ("POST", "/api/v1/inspections/{inspection}/missed", {"reason": "Hi"}, "inspections.manage"),
    (
        "POST",
        "/api/v1/inspections/{inspection}/response",
        {"response": "suits"},
        "inspections.respond",
    ),
    (
        "PATCH",
        "/api/v1/inspections/{inspection}",
        {"tenant_comments_enabled": True},
        "inspections.manage",
    ),
    ("GET", "/api/v1/inspections/{inspection}/draft", None, "inspections.manage"),
    ("PUT", "/api/v1/inspections/{inspection}/draft", {"revision": 0}, "inspections.manage"),
    (
        "POST",
        "/api/v1/inspections/{inspection}/draft/start-from-previous",
        {"revision": 0, "include": "rooms"},
        "inspections.manage",
    ),
    (
        "POST",
        "/api/v1/inspections/{inspection}/files/presign",
        {"filename": "a.jpg", "size_bytes": 10},
        "inspections.manage",
    ),
    (
        "POST",
        "/api/v1/inspections/{inspection}/files",
        {"file_ids": ["{evidence}"]},
        "inspections.manage",
    ),
    ("POST", "/api/v1/inspections/{inspection}/reports", {"revision": 0}, "inspections.manage"),
    ("GET", "/api/v1/inspections/{inspection}/reports", None, "inspections.view"),
    ("GET", "/api/v1/inspections/{inspection}/reports/{version}", None, "inspections.view"),
    (
        "POST",
        "/api/v1/inspections/{inspection}/reports/{version}/share",
        None,
        "inspections.manage",
    ),
    (
        "POST",
        "/api/v1/inspections/{inspection}/reports/{version}/acknowledge",
        None,
        "inspections.respond",
    ),
    ("POST", "/api/v1/inspections/{inspection}/comments", {"body": "Hi"}, "inspections.view"),
    ("GET", "/api/v1/inspections/{inspection}/follow-ups", None, "inspections.view"),
    ("POST", "/api/v1/inspection-follow-ups/{follow_up}/done", {}, "inspections.manage"),
    # Rent (spec 6a): access is the tenancy's.
    ("GET", "/api/v1/tenancies/{rent_tenancy}/rent", None, "rent.view"),
    (
        "PUT",
        "/api/v1/tenancies/{rent_tenancy}/rent",
        {"first_due_on": "2026-01-01", "opening": "none"},
        "rent.manage",
    ),
    ("GET", "/api/v1/tenancies/{rent_tenancy}/rent/entries", None, "rent.view"),
    (
        "POST",
        "/api/v1/tenancies/{rent_tenancy}/rent/payments",
        {
            "request_key": "6f1d3c1e-5a43-4d7e-9a43-6b1f0c2d9e11",
            "amount_pence": 100,
            "received_on": "2026-01-01",
            "method": "cash",
        },
        "rent.manage",
    ),
    (
        "POST",
        "/api/v1/tenancies/{rent_tenancy}/rent/adjustments",
        {
            "request_key": "0b7e2f4a-1c9d-4e83-8f6a-3d2c1b0a9f87",
            "kind": "credit",
            "amount_pence": 100,
            "effective_on": "2026-01-01",
            "note": "Hi",
        },
        "rent.manage",
    ),
    ("POST", "/api/v1/rent/entries/{rent_entry}/reverse", {"reason": "Hi"}, "rent.manage"),
    ("GET", "/api/v1/rent/receipts/{rent_entry}", None, "rent.view"),
    (
        "PUT",
        "/api/v1/tenancies/{rent_tenancy}/rent/reminders",
        {"paused": True, "note": "Hi"},
        "rent.manage",
    ),
    # Deposits (spec 6c, 6.1): access is the tenancy's.
    ("GET", "/api/v1/tenancies/{rent_tenancy}/deposit", None, "rent.view"),
    (
        "PUT",
        "/api/v1/tenancies/{rent_tenancy}/deposit",
        {"amount_pence": 100, "received_on": "2026-01-01", "held_by": "landlord"},
        "rent.manage",
    ),
    (
        "POST",
        "/api/v1/tenancies/{rent_tenancy}/deposit/files/presign",
        {"filename": "a.pdf", "size_bytes": 10},
        "rent.manage",
    ),
    (
        "POST",
        "/api/v1/tenancies/{rent_tenancy}/deposit/files",
        {"file_ids": ["{evidence}"]},
        "rent.manage",
    ),
    # Deductions (spec 6c, 6.2): access is the property's.
    (
        "POST",
        "/api/v1/properties/{property}/rent-deductions",
        {
            "request_key": "3c9a7e52-0b1d-4f6e-a8c2-5d4e3f2a1b09",
            "dated_on": "2026-01-01",
            "category": "repair",
            "description": "Hi",
            "amount_pence": 100,
        },
        "rent.manage",
    ),
    ("POST", "/api/v1/rent-deductions/{rent_deduction}/reverse", {"reason": "Hi"}, "rent.manage"),
    # Statements (spec 6c, 6.2): the landlord must be linked to a property of the workspace; a
    # landlord may name only themselves.
    ("GET", "/api/v1/rent/statements/{landlord}", None, "rent.statements"),
    ("GET", "/api/v1/rent/statements/{landlord}/export", None, "rent.statements"),
    ("POST", "/api/v1/evidence/{evidence}/confirm", None, "issues.view"),
    ("GET", "/api/v1/evidence/{evidence}/download", None, "issues.view"),
    ("GET", "/api/v1/evidence/{evidence}/thumbnail", None, "issues.view"),
]

# Record routes answered only for a landlord of the property (agency roles get 404 too).
LANDLORD_ONLY_ROUTES = {"/api/v1/properties/{property}/access"}

# Routes that also accept the `_own` variant of their permission (migration 0012): a landlord
# reaches them for their own properties, so against anyone else's records they get 404.
OWN_VARIANT = {
    "properties.manage": "properties.manage_own",
    "listings.manage": "listings.manage_own",
}
OWN_ROUTES = {
    ("POST", "/api/v1/properties"),
    ("PATCH", "/api/v1/properties/{property}"),
    ("GET", "/api/v1/listings"),
    *((m, p) for m, p, _, perm in RECORD_ENDPOINTS if perm == "listings.manage"),
}


# Routes that accept a second permission besides their own: the requester cancels their own
# viewing with viewings.request (spec 2026-12-16 viewings, 6.2); a signer uploads their own
# signed copy with agreements.sign (spec 2026-12-13 agreements, section 5); a tenant reports
# an issue with issues.report and raises a complaint with complaints.raise, and evidence
# files of issues and complaints take either view permission (spec 8a, 6.2 and 7.3); a
# landlord requests an inspection with inspections.request (spec 8b, D5).
ALSO_ACCEPTS = {
    ("POST", "/api/v1/inspections"): "inspections.request",
    ("POST", "/api/v1/issues"): "issues.report",
    ("POST", "/api/v1/issues/files/presign"): "issues.report",
    ("POST", "/api/v1/complaints"): "complaints.raise",
    ("POST", "/api/v1/complaints/files/presign"): "complaints.raise",
    ("POST", "/api/v1/viewings/{viewing}/cancel"): "viewings.request",
    ("POST", "/api/v1/agreements/{agreement}/files/presign"): "agreements.sign",
    ("POST", "/api/v1/agreements/{agreement}/files"): "agreements.sign",
    ("POST", "/api/v1/evidence/{evidence}/confirm"): "complaints.view",
    ("GET", "/api/v1/evidence/{evidence}/download"): "complaints.view",
    ("GET", "/api/v1/evidence/{evidence}/thumbnail"): "complaints.view",
    ("PUT", "/api/v1/tenancies/{tenancy}/move-out/forwarding-address"): "move_out.manage",
}
# Confirm answers only the caller's own live upload binding (spec 8a, 7.3): any other file id,
# another workspace's included, is the spec's 422 "We could not find the uploaded file", which
# says nothing about the file. Holders of the permission get that instead of 404.
UPLOAD_BOUND_ROUTES = {("POST", "/api/v1/evidence/{evidence}/confirm")}
UPLOAD_NOT_FOUND = (422, "validation-error")


def _accepted(method: str, path: str, permission: str) -> set[str]:
    """The permissions a route accepts: its own, plus the `_own` variant on OWN_ROUTES and the
    second permission on ALSO_ACCEPTS."""
    accepted = {permission}
    if (method, path) in OWN_ROUTES:
        accepted.add(OWN_VARIANT[permission])
    if (method, path) in ALSO_ACCEPTS:
        accepted.add(ALSO_ACCEPTS[(method, path)])
    return accepted


# Collection routes: lists are checked by the list tests, creation by the creation test.
LIST_ENDPOINTS: list[tuple[str, str, str]] = [
    ("/api/v1/properties", "properties.view", "property_id"),
    ("/api/v1/tenancies", "tenancies.view", "property_id"),
    ("/api/v1/listings", "listings.manage", "property_id"),
    ("/api/v1/applications", "applications.view", "property_id"),
    ("/api/v1/viewings", "viewings.view", "property_id"),
    ("/api/v1/agreements", "agreements.view", "property_id"),
    ("/api/v1/conversations", "messages.use", "property_id"),
    ("/api/v1/issues", "issues.view", "property_id"),
    ("/api/v1/complaints", "complaints.view", "property_id"),
    ("/api/v1/inspections", "inspections.view", "property_id"),
    ("/api/v1/inspection-follow-ups", "inspections.view", "property_id"),
    ("/api/v1/rent", "rent.manage", "property_id"),
]
CREATE_ENDPOINTS: list[tuple[str, str, Any, str]] = [
    (
        "POST",
        "/api/v1/properties",
        {
            "address_line1": "1 New Road",
            "town": "London",
            "postcode": "E1 1AA",
            "jurisdiction": "england",
            "property_type": "flat",
            "bedrooms": 1,
            "bathrooms": 1,
            "furnishing": "furnished",
            "landlord": {"invite": {"email": "new-owner@example.com", "full_name": "New Owner"}},
        },
        "properties.manage",
    ),
]
# Derived, so a list or a creation route cannot be dropped from the tests without failing.
COLLECTION_ROUTES = {("GET", p) for p, _, _ in LIST_ENDPOINTS} | {
    (m, p) for m, p, _, _ in CREATE_ENDPOINTS
}
PROBE_EMAIL = "probe.admin@example.com"
# Platform operator routes (method, template, json body).
OPERATOR_ENDPOINTS: list[tuple[str, str, Any]] = [
    ("GET", "/api/v1/operator/reports", None),
    ("GET", "/api/v1/operator/listings?q=flat", None),
    ("GET", "/api/v1/operator/listings/{slug}", None),
    ("POST", "/api/v1/operator/listings/{slug}/take-down", {"reason": "scam", "note": "x"}),
    ("POST", "/api/v1/operator/listings/{slug}/restore", {"note": "x"}),
    ("POST", "/api/v1/operator/listings/{slug}/dismiss", None),
    # The operator console (spec 12, section 8.3).
    ("GET", "/api/v1/operator/overview", None),
    ("GET", "/api/v1/operator/workspaces", None),
    ("GET", "/api/v1/operator/workspaces/{workspace_id}", None),
    (
        "POST",
        "/api/v1/operator/workspaces/{workspace_id}/advertising",
        {"decision": "refuse", "reason": "a reason long enough"},
    ),
    (
        "POST",
        "/api/v1/operator/workspaces/{workspace_id}/suspend",
        {"reason": "a reason long enough"},
    ),
    (
        "POST",
        "/api/v1/operator/workspaces/{workspace_id}/reinstate",
        {"reason": "a reason long enough"},
    ),
    (
        "POST",
        "/api/v1/operator/workspaces",
        {
            "name": "Probe Lettings",
            "public_label": "Probe Lets",
            "admin_email": PROBE_EMAIL,
            "admin_full_name": "Probe Admin",
            "reason": "a reason long enough",
        },
    ),
    (
        "POST",
        "/api/v1/operator/workspaces/{workspace_id}/admins",
        {"email": PROBE_EMAIL, "full_name": "Probe Admin", "reason": "a reason long enough"},
    ),
    ("GET", "/api/v1/operator/operators", None),
    (
        "POST",
        "/api/v1/operator/operators",
        {"email": PROBE_EMAIL, "reason": "a reason long enough"},
    ),
    ("POST", "/api/v1/operator/operators/{user_id}/remove", {"reason": "a reason long enough"}),
    ("GET", "/api/v1/operator/activity", None),
    ("POST", "/api/v1/operator/accounts/lookup", {"email": PROBE_EMAIL}),
    ("POST", "/api/v1/operator/memberships/{membership_id}/resend-invite", None),
]
OPERATOR_ROUTES = {
    (m, re.sub(r"\{[a-z_]+\}", "{}", p.split("?")[0])) for m, p, _ in OPERATOR_ENDPOINTS
}
# Routes that are deliberately outside this matrix. Every /api/v1 route must be in the matrix
# or here, so a new route fails the coverage test until someone classifies it.
# Routes that need an active membership (get_ctx) but have no record id to aim at another
# agency: staff, audit, the active workspace and the session's membership switch. A platform
# operator without a membership must get 403 on all of them.
AGENCY_SCOPED_EXEMPT = {
    ("GET", "/api/v1/audit"),
    # The active workspace's renewal reminder settings (spec 9, D5). Tested in
    # test_renewal_settings_api.py.
    ("GET", "/api/v1/renewal-settings"),
    ("PUT", "/api/v1/renewal-settings"),
    ("GET", "/api/v1/members"),
    ("POST", "/api/v1/members/invite"),
    ("DELETE", "/api/v1/members/{}"),
    ("POST", "/api/v1/members/{}/resend-invite"),
    # People (spec 12, D16, D25, D26): the list reads only the active workspace, and each
    # action finds the membership inside it (404 otherwise) or takes no id at all. Tested in
    # test_people_list_api.py and test_member_actions_api.py, and against another agency by
    # test_member_actions_never_reach_another_agency and
    # test_the_people_list_never_shows_another_agency.
    ("GET", "/api/v1/people"),
    ("POST", "/api/v1/members/leave"),
    ("POST", "/api/v1/members/resend-pending"),
    ("POST", "/api/v1/members/{}/restore"),
    ("POST", "/api/v1/members/{}/role"),
    ("POST", "/api/v1/auth/switch-membership"),
    # "current" reads and edits only the active membership's agency. Tested in
    # test_workspaces_api.py and by test_workspace_routes_reach_only_the_active_workspace.
    ("GET", "/api/v1/workspaces/current"),
    ("PATCH", "/api/v1/workspaces/current"),
    # The same row again: the terms, the review request and the Get started checklist of the active
    # membership's workspace (spec 12). Tested in test_workspace_settings_api.py and
    # test_getting_started_api.py.
    ("POST", "/api/v1/workspaces/current/advertising-review"),
    ("POST", "/api/v1/workspaces/current/terms"),
    ("GET", "/api/v1/workspaces/current/getting-started"),
    ("POST", "/api/v1/workspaces/current/getting-started/dismiss"),
    # Counts for the active agency only (viewings.manage, which sees the whole agency anyway).
    # Tested in test_viewings_api.py.
    ("GET", "/api/v1/viewings/summary"),
    # Counts for the active agency only (agreements.manage sees the whole agency anyway).
    # Tested in test_agreements_api.py.
    ("GET", "/api/v1/agreements/summary"),
    # The activity feed (spec 7b, D2, D3): no permission of its own, each source filtered by
    # its record's resolver inside the active workspace. Tested in test_activity_isolation.py.
    ("GET", "/api/v1/activity"),
    # The Home tasks: no permission of its own, each source filtered by its record's resolver
    # inside the active workspace. Tested in test_home_tasks_api.py.
    ("GET", "/api/v1/home/tasks"),
    # The notification centre, preferences and own delivery status (spec 7a, 6.2): no
    # permission, the caller's own rows in the active workspace only. Tested in
    # test_notifications_api.py and by test_notification_routes_reach_only_own_rows.
    ("GET", "/api/v1/notifications"),
    ("GET", "/api/v1/notifications/summary"),
    ("POST", "/api/v1/notifications/{}/read"),
    ("POST", "/api/v1/notifications/read-all"),
    ("GET", "/api/v1/me/notification-preferences"),
    ("PUT", "/api/v1/me/notification-preferences"),
    ("GET", "/api/v1/me/notification-deliveries"),
    # Managing-side members of the active workspace (spec 8a, 7.1): no record id. Tested in
    # test_issue_updates_api.py.
    ("GET", "/api/v1/handlers"),
    # Counts over what the caller can see in the active workspace (spec 8a, 7.1 and 7.2).
    # Tested in test_cases_erasure_retention.py.
    ("GET", "/api/v1/issues/summary"),
    ("GET", "/api/v1/complaints/summary"),
    # Counts, properties overdue by their plan and the last message to tenants, over what the
    # caller can see in the active workspace (spec 8b, 7.6 and D7). Tested in
    # test_inspections_api.py.
    ("GET", "/api/v1/inspections/summary"),
    ("GET", "/api/v1/inspections/due-properties"),
    ("GET", "/api/v1/inspections/last-message"),
    # Rent totals over what the caller can see in the active workspace (spec 6a, 4.3). Tested
    # in test_rent_list_api.py.
    ("GET", "/api/v1/rent/summary"),
    # The active workspace's own reminder settings (spec 6b): one row per workspace, no record
    # id. Tested in test_rent_reminders_api.py.
    ("GET", "/api/v1/rent/reminder-settings"),
    ("PUT", "/api/v1/rent/reminder-settings"),
    # The landlords of the active workspace's properties (spec 6c, 6.2): no record id; a
    # landlord gets only themselves. Tested in test_rent_statements_api.py.
    ("GET", "/api/v1/rent/landlords"),
    # CSV exports over what the caller can see in the active workspace (spec 6c, 6.3); the
    # optional property filter goes through the property resolver. Tested in
    # test_rent_exports_api.py.
    ("GET", "/api/v1/rent/exports/charges"),
    ("GET", "/api/v1/rent/exports/payments"),
    ("GET", "/api/v1/rent/exports/arrears"),
}
# Sign-in and session routes: no agency records (part A tests cover them).
AUTH_EXEMPT = {
    ("GET", "/api/v1/auth/callback"),
    ("GET", "/api/v1/auth/login"),
    ("POST", "/api/v1/auth/logout"),
    ("GET", "/api/v1/auth/me"),
    # The caller's own name. Tested in test_user_sessions.py.
    ("PATCH", "/api/v1/auth/me"),
    ("POST", "/api/v1/auth/me/notices/dismiss"),
    # Activates the caller's own pending invites (spec 12, D21). Tested in test_invites.py.
    ("POST", "/api/v1/auth/me/invites/accept"),
}
# Global reference data, public lookups by slug, and sign-in-only routes that make the caller
# an applicant or the owner of a new workspace by design (tested in their own task files).
OPEN_EXEMPT = {
    ("GET", "/api/v1/check-types"),
    ("GET", "/api/v1/public/listings/{}"),
    ("POST", "/api/v1/apply/{}"),
    # Says only whether the caller runs this listing. Tested in test_apply_api.py.
    ("GET", "/api/v1/apply/{}"),
    ("POST", "/api/v1/viewings/request/{}"),
    ("POST", "/api/v1/workspaces"),
    # Makes the caller the admin of a new agency (spec 12, D1). Tested in
    # test_agency_signup_api.py.
    ("POST", "/api/v1/agencies"),
}
# Public marketplace (sub-project 5a): no session and no agency scope; it reads only the
# public copy and the postcode tables. Tested in test_marketplace_public_api.py and
# test_marketplace_reports.py.
MARKETPLACE_EXEMPT = {
    ("GET", "/api/v1/public/marketplace/search"),
    ("GET", "/api/v1/public/marketplace/listings/{}"),
    ("GET", "/api/v1/public/marketplace/locations"),
    ("GET", "/api/v1/public/marketplace/areas"),
    ("GET", "/api/v1/public/marketplace/sitemap"),
    ("POST", "/api/v1/public/marketplace/reports"),
}
# Platform operator routes: never an agency scope, public listing fields and report contents
# only. test_operator_routes_refuse_every_member_role pins that every other caller is refused.
OPERATOR_EXEMPT = set(OPERATOR_ROUTES)
# Every /api/v1 route must be in the matrix or here, so a new route fails the coverage test
# until someone classifies it.
NOT_AGENCY_RECORD_ROUTES = (
    AGENCY_SCOPED_EXEMPT | AUTH_EXEMPT | OPEN_EXEMPT | MARKETPLACE_EXEMPT | OPERATOR_EXEMPT
)
NON_API_ROUTES = {"/api/health/live", "/api/health/ready"}
# The lettings permissions each role must hold (spec section 3), as literals.
EXPECTED_LETTINGS_PERMISSIONS = {
    "agency_admin": {
        "properties.view",
        "properties.manage",
        "tenancies.view",
        "tenancies.manage",
        "listings.manage",
        "applications.view",
        "applications.review",
        "applications.decide",
        "people.view",
        "people.manage",  # migration 0024
        "workspace.manage",  # migration 0024: agency settings
        "personal_data.erase",
        "viewings.view",
        "viewings.manage",
        "agreements.view",
        "agreements.manage",
        "messages.use",
        "messages.manage",
        "move_out.view",
        "move_out.manage",
    },
    "agency_staff": {
        "properties.view",
        "properties.manage",
        "tenancies.view",
        "tenancies.manage",
        "listings.manage",
        "applications.view",
        "applications.review",
        "applications.decide",
        "people.view",
        "people.manage",  # migration 0024: landlords and tenants, never the team
        "viewings.view",
        "viewings.manage",
        "agreements.view",
        "agreements.manage",
        "messages.use",
        "messages.manage",
        "move_out.view",
        "move_out.manage",
    },
    # The two `_own` permissions: migration 0012. Owners never hold them.
    "landlord": {
        "properties.view",
        "properties.set_approval",
        "properties.manage_own",
        "tenancies.view",
        "listings.manage_own",
        "applications.view",
        "applications.decide",
        "viewings.view",  # read only (viewings spec D7)
        "agreements.view",
        "agreements.approve",
        "agreements.sign",
        "messages.use",
        "move_out.view",
    },
    "tenant": {
        "tenancies.view",
        "agreements.view",
        "agreements.sign",
        "messages.use",
        "move_out.view",
        "move_out.give_address",
    },
    "applicant": {
        "applications.view",
        "applications.apply",
        "viewings.view",
        "viewings.request",
        "agreements.view",
        "agreements.sign",
        "messages.use",
    },
    # agency_admin's lettings permissions; never properties.set_approval (migration 0011).
    "owner_landlord": {
        "properties.view",
        "properties.manage",
        "tenancies.view",
        "tenancies.manage",
        "listings.manage",
        "applications.view",
        "applications.review",
        "applications.decide",
        "people.view",
        "people.manage",  # migration 0024
        "workspace.manage",
        "personal_data.erase",
        "viewings.view",
        "viewings.manage",
        "agreements.view",
        "agreements.manage",
        "agreements.sign",
        "messages.use",
        "messages.manage",
        "move_out.view",
        "move_out.manage",
    },
}
LETTINGS_PERMISSIONS = {p for perms in EXPECTED_LETTINGS_PERMISSIONS.values() for p in perms}
NOT_FOUND = (404, "not-found")
FORBIDDEN = (403, "forbidden")


def _fill(value: Any, world: dict[str, UUID]) -> Any:
    if isinstance(value, str):
        return value.format(check_type_key="affordability", **{k: str(v) for k, v in world.items()})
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
    (
        "SELECT status, starts_at, applicant_confirmed_at, staff_note, cancel_reason "
        "FROM viewings WHERE id = :id",
        "viewing",
    ),
    (
        "SELECT status, title, landlord_approved_at, cancel_reason FROM agreements WHERE id = :id",
        "agreement",
    ),
    ("SELECT count(*) FROM agreement_files WHERE agreement_id = :id", "agreement"),
    ("SELECT count(*) FROM agreement_events WHERE agreement_id = :id", "agreement"),
    ("SELECT status, correction_reason FROM agreement_signers WHERE id = :id", "signer"),
    ("SELECT count(*) FROM agreements WHERE tenancy_id = :id", "tenancy"),
    (
        "SELECT subject, last_message_at, purged_at FROM conversations WHERE id = :id",
        "conversation",
    ),
    ("SELECT count(*) FROM messages WHERE conversation_id = :id", "conversation"),
    ("SELECT count(*) FROM conversation_reads WHERE conversation_id = :id", "conversation"),
    ("SELECT count(*) FROM conversations WHERE property_id = :id", "property"),
    (
        "SELECT message_id, scan_status, display_filename FROM message_attachments "
        "WHERE id = :id",
        "attachment",
    ),
    (
        "SELECT issue_id, issue_update_id, scan_status, display_filename, purged_at "
        "FROM evidence_files WHERE id = :id",
        "evidence",
    ),
    (
        "SELECT status, priority, handler_user_id, title, last_activity_at, "
        "(SELECT count(*) FROM issue_updates u WHERE u.issue_id = issues.id) "
        "FROM issues WHERE id = :id",
        "issue",
    ),
    ("SELECT count(*) FROM issues WHERE property_id = :id", "property"),
    (
        "SELECT status, handler_user_id, response_due_on, outcome, title, "
        "(SELECT count(*) FROM complaint_updates u WHERE u.complaint_id = complaints.id) "
        "FROM complaints WHERE id = :id",
        "complaint",
    ),
    ("SELECT count(*) FROM complaints WHERE property_id = :id", "property"),
    (
        "SELECT status, planned_on, tenant_comments_enabled, closed_reason, "
        "(SELECT count(*) FROM inspection_updates u WHERE u.inspection_id = inspections.id) "
        "FROM inspections WHERE id = :id",
        "inspection",
    ),
    ("SELECT count(*) FROM inspections WHERE property_id = :id", "property"),
    (
        "SELECT count(*), max(interval_months) FROM inspection_plans WHERE property_id = :id",
        "property",
    ),
    (
        "SELECT (SELECT count(*) FROM inspection_drafts d WHERE d.inspection_id = :id), "
        "(SELECT count(*) FROM inspection_reports r WHERE r.inspection_id = :id), "
        "(SELECT count(*) FROM inspection_acknowledgements a JOIN inspection_reports r "
        "ON r.id = a.report_id WHERE r.inspection_id = :id), "
        "(SELECT count(*) FROM evidence_files e WHERE e.inspection_id = :id)",
        "inspection",
    ),
    ("SELECT status, done_note, done_at FROM inspection_follow_ups WHERE id = :id", "follow_up"),
    (
        "SELECT a.first_due_on, a.charged_through, a.purged_at, a.reminders_paused_at, "
        "a.reminders_pause_note, "
        "(SELECT count(*) FROM rent_entries e WHERE e.tenancy_id = a.tenancy_id), "
        "(SELECT count(*) FROM rent_entries e WHERE e.tenancy_id = a.tenancy_id "
        "AND e.reversed_at IS NOT NULL) FROM rent_accounts a WHERE a.tenancy_id = :id",
        "rent_tenancy",
    ),
    (
        "SELECT d.amount_pence, d.held_by, d.reference, d.note, d.updated_at, d.purged_at, "
        "(SELECT count(*) FROM evidence_files e WHERE e.deposit_id = d.id) "
        "FROM tenancy_deposits d WHERE d.tenancy_id = :id",
        "rent_tenancy",
    ),
    (
        "SELECT count(*), count(reversed_at) FROM rent_deductions WHERE property_id = :id",
        "property",
    ),
]


async def _snapshot(engine: AsyncEngine, world: dict[str, UUID]) -> list[tuple[Any, ...]]:
    """Everything the endpoints could change in one agency's world."""
    rows = []
    async with engine.connect() as conn:
        for sql, key in SNAPSHOT_SQL:
            rows.append(tuple((await conn.execute(text(sql), {"id": world[key]})).one()))
        # An invite would add rows here.
        rows.append((await conn.execute(text("SELECT count(*) FROM users"))).one())
        rows.append((await conn.execute(text("SELECT count(*) FROM memberships"))).one())
    return rows


def _problem(r: Any) -> tuple[int, str]:
    """Status and problem type, so a CSRF 403 cannot pass as a permission 403."""
    body = r.json() if r.content else {}
    return r.status_code, body.get("type", "")


async def _all_items(
    client: AsyncClient, url: str, headers: dict[str, str]
) -> list[dict[str, Any]]:
    """Every item of a list, following the cursor to the last page."""
    items: list[dict[str, Any]] = []
    sep = "&" if "?" in url else "?"
    cursor: str | None = None
    while True:
        r = await client.get(url + (f"{sep}cursor={cursor}" if cursor else ""), headers=headers)
        assert r.status_code == 200, (url, r.text)
        body = r.json()
        items += body["items"]
        cursor = body["next_cursor"]
        if cursor is None:
            return items


async def _denied_count(engine: AsyncEngine, agency: UUID) -> int:
    return sum(1 for d in await audit_rows(engine, agency) if d["outcome"] == "denied")


async def _sub(engine: AsyncEngine, user: UUID) -> str:
    async with engine.connect() as conn:
        sub: str = (
            await conn.execute(text("SELECT cognito_sub FROM users WHERE id = :u"), {"u": user})
        ).scalar_one()
    return sub


async def _as_user(
    mode: str,
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    engine: AsyncEngine,
    role: str,
    agency: UUID,
    user: UUID,
) -> dict[str, str]:
    """Request headers for an existing member (the person who owns the records)."""
    client.cookies.clear()
    if mode == "cookie":
        r = await login_as(
            client,
            cognito,
            sub=await _sub(engine, user),
            email=f"{role}-{uuid4().hex[:6]}@example.com",
        )
        assert r.status_code == 302, r.text
        return {"X-CSRF-Token": (await me(client))["csrf_token"]}
    bearer = await bearer_for_role(issuer, idp, engine, role, agency, user)
    headers: dict[str, str] = bearer["headers"]
    return headers


def test_matrix_covers_every_route(app: FastAPI) -> None:
    """Every route of the API is in the matrix or in the reviewed exemption list above, so a
    new route fails this test until it is classified."""
    paths = app.openapi()["paths"]
    api_v1 = {
        (method.upper(), _template(path))
        for path, ops in paths.items()
        for method in ops
        if path.startswith("/api/v1/")
    }
    other = {path for path in paths if not path.startswith("/api/v1/")}
    assert other == NON_API_ROUTES
    covered = {(m, _template(p)) for m, p, _, _ in RECORD_ENDPOINTS} | COLLECTION_ROUTES
    exempt = {(m, _template(p)) for m, p in NOT_AGENCY_RECORD_ROUTES}
    assert covered.isdisjoint(exempt)
    assert api_v1 == covered | exempt  # unclassified routes and stale entries both fail
    buckets = [AGENCY_SCOPED_EXEMPT, AUTH_EXEMPT, OPEN_EXEMPT, MARKETPLACE_EXEMPT, OPERATOR_EXEMPT]
    assert sum(len(b) for b in buckets) == len(NOT_AGENCY_RECORD_ROUTES)  # buckets are disjoint
    # A new operator route cannot skip the member-role refusal test.
    operator_paths = {
        (m.upper(), _template(path))
        for path, ops in paths.items()
        if path.startswith("/api/v1/operator/")
        for m in ops
    }
    assert operator_paths == OPERATOR_ROUTES


async def test_role_permissions_match_the_spec(migrator_engine: AsyncEngine) -> None:
    """The matrix derives its expectations from the seed, so pin the seed to the spec."""
    for role, expected in EXPECTED_LETTINGS_PERMISSIONS.items():
        granted = await _role_permissions(migrator_engine, role)
        assert granted & LETTINGS_PERMISSIONS == expected, role


async def _assert_records_unreachable(
    world_b: dict[str, UUID],
    role: str,
    mode: str,
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    engine: AsyncEngine,
) -> None:
    """A caller with `role` in its own agency or workspace gets 404 (holds the permission) or
    403 with a denied audit row (does not) from every record route aimed at `world_b`, and
    nothing in `world_b` changes."""
    agency_a = await _caller_agency(role, engine)
    h = await _caller(mode, role, client, cognito, idp, issuer, engine, agency_a)
    permissions = await _role_permissions(engine, role)
    before = await _snapshot(engine, world_b)
    invited_before = dict(idp.users)
    denied_before = await _denied_count(engine, agency_a)
    got, expected = {}, {}
    for method, path, body, permission in RECORD_ENDPOINTS:
        r = await client.request(method, _fill(path, world_b), headers=h, json=_fill(body, world_b))
        got[(method, path)] = _problem(r)
        allowed = _accepted(method, path, permission) & permissions
        found = UPLOAD_NOT_FOUND if (method, path) in UPLOAD_BOUND_ROUTES else NOT_FOUND
        expected[(method, path)] = found if allowed else FORBIDDEN
    assert got == expected
    assert await _snapshot(engine, world_b) == before
    assert idp.users == invited_before and idp.disabled == []  # no invite, no disable
    # Every refusal leaves its own denied audit row.
    refusals = sum(1 for status in expected.values() if status == FORBIDDEN)
    assert await _denied_count(engine, agency_a) - denied_before >= refusals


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
    """Every role, including a workspace owner, against an agency's records."""
    world_b = await _lettings_world(migrator_engine)
    await _assert_records_unreachable(
        world_b, role, mode, client, cognito, idp, issuer, migrator_engine
    )


@pytest.mark.parametrize("mode", AUTH_MODES)
@pytest.mark.parametrize("role", LETTINGS_ROLES)
async def test_records_of_a_self_managed_workspace_are_unreachable(
    role: str,
    mode: str,
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    """Every agency role, and the owner of another workspace, against a landlord's
    self-managed workspace."""
    workspace, _ = await create_self_managed_workspace(
        migrator_engine, await create_user(migrator_engine)
    )
    world_b = await _lettings_world(migrator_engine, workspace)
    await _assert_records_unreachable(
        world_b, role, mode, client, cognito, idp, issuer, migrator_engine
    )


@pytest.mark.parametrize("mode", AUTH_MODES)
async def test_matrix_requests_work_in_the_callers_own_agency(
    mode: str,
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    """Positive control: the same requests against the caller's own records are neither 404 nor
    (for a role that holds the permission) 403, so a mis-built request cannot pass as isolation."""
    agency = await create_agency(migrator_engine)
    admin_permissions = await _role_permissions(migrator_engine, "agency_admin")
    for method, path, body, permission in RECORD_ENDPOINTS:
        world = await _lettings_world(migrator_engine, agency)
        if permission in admin_permissions and path not in LANDLORD_ONLY_ROUTES:
            h = await _caller(
                mode, "agency_admin", client, cognito, idp, issuer, migrator_engine, agency
            )
        else:  # only the record's own landlord or applicant may use this route
            role = (
                "landlord"
                if path in LANDLORD_ONLY_ROUTES
                else {
                    "properties.set_approval": "landlord",
                    "applications.apply": "applicant",
                    "viewings.request": "applicant",
                    "agreements.approve": "landlord",
                    "inspections.respond": "tenant",
                    "move_out.give_address": "tenant",
                }[permission]
            )
            h = await _as_user(
                mode, client, cognito, idp, issuer, migrator_engine, role, agency, world[role]
            )
        r = await client.request(method, _fill(path, world), headers=h, json=_fill(body, world))
        assert r.status_code not in (403, 404), (method, path, r.text)
        assert r.status_code < 500, (method, path, r.text)


@pytest.mark.parametrize("mode", AUTH_MODES)
async def test_owner_requests_work_in_their_own_workspace(
    mode: str,
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    """Positive control for the owner role: every route it holds the permission for works on
    its own workspace's records (the access route is for agency landlords only)."""
    workspace = await _caller_agency("owner_landlord", migrator_engine)
    permissions = await _role_permissions(migrator_engine, "owner_landlord")
    for method, path, body, permission in RECORD_ENDPOINTS:
        if permission not in permissions or path in LANDLORD_ONLY_ROUTES:
            continue
        world = await _lettings_world(migrator_engine, workspace)
        h = await _caller(
            mode, "owner_landlord", client, cognito, idp, issuer, migrator_engine, workspace
        )
        r = await client.request(method, _fill(path, world), headers=h, json=_fill(body, world))
        assert r.status_code not in (403, 404), (method, path, r.text)
        assert r.status_code < 500, (method, path, r.text)


@pytest.mark.parametrize("mode", AUTH_MODES)
async def test_landlord_own_routes_work_on_own_property_and_agency_actions_stay_refused(
    mode: str,
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    """Positive control for `_own` (spec 2026-12-15): a landlord's requests on their own
    property work for every route in OWN_ROUTES, while archive and landlord changes stay 403."""
    agency = await create_agency(migrator_engine)
    for method, path, body, permission in RECORD_ENDPOINTS:
        if permission not in OWN_VARIANT:  # only the agency-wide manage routes
            continue
        world = await _lettings_world(migrator_engine, agency)
        h = await _as_user(
            mode,
            client,
            cognito,
            idp,
            issuer,
            migrator_engine,
            "landlord",
            agency,
            world["landlord"],
        )
        r = await client.request(method, _fill(path, world), headers=h, json=_fill(body, world))
        if (method, path) in OWN_ROUTES:
            assert r.status_code not in (403, 404), (method, path, r.text)
            assert r.status_code < 500, (method, path, r.text)
        else:
            assert _problem(r) == FORBIDDEN, (method, path, r.text)
    for method, path, body, _ in CREATE_ENDPOINTS:
        own_body = {k: v for k, v in body.items() if k != "landlord"}
        r = await client.request(method, path, headers=h, json=own_body)
        assert r.status_code == 201, r.text


@pytest.mark.parametrize("mode", AUTH_MODES)
async def test_landlord_own_routes_never_reach_another_landlords_records(
    mode: str,
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    """Same agency: landlord A gets 404 from every `_own` route aimed at landlord B's
    property and listing, each refusal is audited, and nothing of B's changes."""
    world_a = await _lettings_world(migrator_engine)
    agency = world_a["agency"]
    world_b = await _lettings_world(migrator_engine, agency)
    h = await _as_user(
        mode, client, cognito, idp, issuer, migrator_engine, "landlord", agency, world_a["landlord"]
    )
    before = await _snapshot(migrator_engine, world_b)
    denied_before = await _denied_count(migrator_engine, agency)
    own_routes = [e for e in RECORD_ENDPOINTS if (e[0], e[1]) in OWN_ROUTES]
    for method, path, body, _ in own_routes:
        r = await client.request(method, _fill(path, world_b), headers=h, json=_fill(body, world_b))
        assert _problem(r) == NOT_FOUND, (method, path, r.text)
    assert await _snapshot(migrator_engine, world_b) == before
    assert await _denied_count(migrator_engine, agency) - denied_before == len(own_routes)
    listed = {i["id"] for i in await _all_items(client, "/api/v1/listings?limit=100", h)}
    assert listed == {str(world_a["listing"])}


@pytest.mark.parametrize("mode", AUTH_MODES)
@pytest.mark.parametrize("role", LETTINGS_ROLES)
async def test_property_creation_stays_in_the_callers_agency(
    role: str,
    mode: str,
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    world_b = await _lettings_world(migrator_engine)
    agency_a = await _caller_agency(role, migrator_engine)
    h = await _caller(mode, role, client, cognito, idp, issuer, migrator_engine, agency_a)
    permissions = await _role_permissions(migrator_engine, role)
    before = await _snapshot(migrator_engine, world_b)
    for method, path, body, permission in CREATE_ENDPOINTS:
        if permission not in permissions:  # a landlord adds a property as its own landlord
            body = {k: v for k, v in body.items() if k != "landlord"}
        r = await client.request(method, path, headers=h, json=body)
        if _accepted(method, path, permission) & permissions:
            assert r.status_code == 201, r.text
            created = r.json()["id"]
        else:
            assert _problem(r) == FORBIDDEN, r.text
            created = None
        async with migrator_engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT id, agency_id FROM properties WHERE id <> :b AND agency_id IN "
                        "(:a, :bag)"
                    ),
                    {"b": world_b["property"], "a": agency_a, "bag": world_b["agency"]},
                )
            ).all()
        assert [(str(i), a) for i, a in rows] == ([(created, agency_a)] if created else [])
    after = await _snapshot(migrator_engine, world_b)
    assert after[:-2] == before[:-2]  # other agency unchanged (user count changes by the invite)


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
    agency_a = await _caller_agency(role, migrator_engine)
    world_a = await _lettings_world(migrator_engine, agency_a)  # so the lists are not empty
    h = await _caller(mode, role, client, cognito, idp, issuer, migrator_engine, agency_a)
    permissions = await _role_permissions(migrator_engine, role)
    b_ids = {str(v) for v in world_b.values()}
    own_key = {
        "/api/v1/properties": "property",
        "/api/v1/tenancies": "tenancy",
        "/api/v1/listings": "listing",
        "/api/v1/applications": "application",
        "/api/v1/viewings": "viewing",
        "/api/v1/agreements": "agreement",
        "/api/v1/conversations": "conversation",
        "/api/v1/issues": "issue",
        "/api/v1/complaints": "complaint",
        "/api/v1/inspections": "inspection",
        "/api/v1/inspection-follow-ups": "follow_up",
        "/api/v1/rent": "rent_tenancy",
    }
    for path, permission, filter_name in LIST_ENDPOINTS:
        plain, filtered = path + "?limit=100", f"{path}?{filter_name}={world_b['property']}"
        if not _accepted("GET", path, permission) & permissions:
            for url in (plain, filtered):
                r = await client.get(url, headers=h)
                assert _problem(r) == FORBIDDEN, (url, r.text)
            continue
        ids = {i["id"] for i in await _all_items(client, plain, h)}
        assert b_ids.isdisjoint(ids), plain
        if role in AGENCY_WIDE_ROLES:  # agency-wide roles see all of A
            assert str(world_a[own_key[path]]) in ids, plain
        shown = {i["id"] for i in await _all_items(client, filtered, h)}
        assert b_ids.isdisjoint(shown), filtered
        if path != "/api/v1/properties":  # the other lists filter by property; this one has none
            assert shown == set(), filtered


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
            f"/api/v1/viewings/{world_a['viewing']}",
            f"/api/v1/agreements/{world_a['agreement']}",
        ],
        "tenant": [
            f"/api/v1/tenancies/{world_a['tenancy']}",
            f"/api/v1/agreements/{world_a['agreement']}",
        ],
        "applicant": [
            f"/api/v1/applications/{world_a['application']}",
            f"/api/v1/viewings/{world_a['viewing']}",
        ],
    }
    lists = {
        "landlord": [
            "/api/v1/properties",
            "/api/v1/tenancies",
            "/api/v1/applications",
            "/api/v1/viewings",
            "/api/v1/agreements",
        ],
        "tenant": ["/api/v1/tenancies", "/api/v1/agreements"],
        "applicant": ["/api/v1/applications", "/api/v1/viewings"],
    }
    for role, paths in own.items():
        h = await _as_user(
            mode,
            client,
            cognito,
            idp,
            issuer,
            migrator_engine,
            role,
            world_a["agency"],
            world_a[role],
        )
        for path in paths:
            assert (await client.get(path, headers=h)).status_code == 200, (role, path)
            other = path.replace(str(world_a[_kind(path)]), str(world_b[_kind(path)]))
            assert _problem(await client.get(other, headers=h)) == NOT_FOUND, (role, other)
        b_ids = {str(v) for v in world_b.values()}
        for path in lists[role]:
            items = await _all_items(client, path, h)
            assert items and b_ids.isdisjoint({i["id"] for i in items}), (role, path)
        if role == "applicant":  # permission denied, not a CSRF refusal
            approve = f"/api/v1/applications/{world_a['application']}/approve"
            assert _problem(await client.post(approve, headers=h)) == FORBIDDEN


@pytest.mark.parametrize("mode", AUTH_MODES)
async def test_resolvers_refuse_writes_on_other_peoples_records(
    mode: str,
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    """Same agency: a landlord, applicant or tenant cannot change another person's records.
    Each role also does the same kind of write on its own records, so a refusal is not a bug in
    the request."""
    world_a = await _lettings_world(migrator_engine, approval_authority="landlord")
    agency = world_a["agency"]
    world_b = await _lettings_world(migrator_engine, agency, approval_authority="landlord")
    world_c = await _lettings_world(migrator_engine, agency, approval_authority="landlord")
    before = await _snapshot(migrator_engine, world_b)
    invited = dict(idp.users)
    denied_before = await _denied_count(migrator_engine, agency)

    def login(role: str, world: dict[str, UUID]) -> Any:
        return _as_user(
            mode, client, cognito, idp, issuer, migrator_engine, role, agency, world[role]
        )

    # Landlord A on landlord B's property and application.
    h = await login("landlord", world_a)
    b_app, b_prop = world_b["application"], world_b["property"]
    for method, path, body in [
        ("POST", f"/api/v1/applications/{b_app}/approve", None),
        ("POST", f"/api/v1/applications/{b_app}/reject", {"reason": "No"}),
        (
            "PUT",
            f"/api/v1/properties/{b_prop}/approval-authority",
            {"approval_authority": "agency"},
        ),
    ]:
        r = await client.request(method, path, headers=h, json=body)
        assert _problem(r) == NOT_FOUND, (method, path, r.text)
    own = await client.post(f"/api/v1/applications/{world_a['application']}/approve", headers=h)
    assert own.status_code not in (403, 404), own.text
    own = await client.put(
        f"/api/v1/properties/{world_a['property']}/approval-authority",
        headers=h,
        json={"approval_authority": "agency"},
    )
    assert own.status_code == 200, own.text

    # Applicant C on applicant B's application and viewing.
    h = await login("applicant", world_c)
    r = await client.post(f"/api/v1/applications/{b_app}/withdraw", headers=h)
    assert _problem(r) == NOT_FOUND, r.text
    own = await client.post(f"/api/v1/applications/{world_c['application']}/withdraw", headers=h)
    assert own.status_code == 200, own.text
    b_viewing = world_b["viewing"]
    for suffix, body in [("/confirm", None), ("/cancel", {"reason": "applicant_cancelled"})]:
        r = await client.post(f"/api/v1/viewings/{b_viewing}{suffix}", headers=h, json=body)
        assert _problem(r) == NOT_FOUND, (suffix, r.text)
    own = await client.post(
        f"/api/v1/viewings/{world_c['viewing']}/cancel",
        headers=h,
        json={"reason": "applicant_cancelled"},
    )
    assert own.status_code == 200, own.text

    # Landlord A reads viewings of their own property but cannot act on them.
    h = await login("landlord", world_a)
    r = await client.post(
        f"/api/v1/viewings/{world_a['viewing']}/cancel", headers=h, json={"reason": "other"}
    )
    assert _problem(r) == FORBIDDEN, r.text

    # Tenant A uploads only to its own signer record, never to B's agreement.
    h = await login("tenant", world_a)
    presign = "/api/v1/agreements/{}/files/presign"
    signed = {"kind": "signed", "signer_id": str(world_b["signer"])}
    r = await client.post(presign.format(world_b["agreement"]), headers=h, json=signed)
    assert _problem(r) == NOT_FOUND, r.text
    r = await client.post(
        presign.format(world_a["agreement"]),
        headers=h,
        json={"kind": "signed", "signer_id": str(world_a["signer"])},
    )
    assert r.status_code == 200, r.text  # its own signer record

    # Tenant A holds no tenancy write permission, on B's tenancy or its own.
    refusals = 0
    for tenancy in (world_b["tenancy"], world_a["tenancy"]):
        for method, suffix, body in [
            ("PATCH", "", {"rent_pence": 1}),
            ("DELETE", "", None),
            ("PUT", "/tenants", {"tenants": []}),
            ("POST", "/activate", None),
            ("POST", "/end", {"ended_on": FUTURE, "end_reason": "other"}),
            ("DELETE", "/end", None),
        ]:
            r = await client.request(
                method, f"/api/v1/tenancies/{tenancy}{suffix}", headers=h, json=body
            )
            assert _problem(r) == FORBIDDEN, (method, suffix, r.text)
            refusals += 1
    assert await _snapshot(migrator_engine, world_b) == before
    assert idp.users == invited
    assert await _denied_count(migrator_engine, agency) - denied_before >= refusals


@pytest.mark.parametrize("mode", AUTH_MODES)
async def test_conversations_keep_tenants_and_landlords_to_their_own(
    mode: str,
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    """Same agency (spec 6.1 and D1): a tenant reads and writes only their tenancy's
    conversations, a landlord only their property's; landlords never see tenancy conversations
    on their own property, tenants never see property conversations, and nothing in B's
    conversations changes."""
    world_a = await _lettings_world(migrator_engine)
    agency = world_a["agency"]
    world_b = await _lettings_world(migrator_engine, agency)
    a_property_c = await create_conversation(
        migrator_engine, agency, world_a["property"], world_a["landlord"]
    )
    b_property_c = await create_conversation(
        migrator_engine, agency, world_b["property"], world_b["landlord"]
    )
    before = await _snapshot(migrator_engine, world_b)
    for role, own, refused in [
        (
            "tenant",
            world_a["conversation"],
            [world_b["conversation"], a_property_c, b_property_c],
        ),
        (
            "landlord",
            a_property_c,
            [world_a["conversation"], world_b["conversation"], b_property_c],
        ),
    ]:
        h = await _as_user(
            mode, client, cognito, idp, issuer, migrator_engine, role, agency, world_a[role]
        )
        assert (await client.get(f"/api/v1/conversations/{own}", headers=h)).status_code == 200
        for other in refused:
            for method, suffix, body in [
                ("GET", "", None),
                ("GET", "/messages", None),
                ("POST", "/messages", {"body": "Hi"}),
                ("POST", "/read", None),
                ("GET", f"/attachments/{world_a['attachment']}/download", None),
            ]:
                r = await client.request(
                    method, f"/api/v1/conversations/{other}{suffix}", headers=h, json=body
                )
                assert _problem(r) == NOT_FOUND, (role, method, suffix, r.text)
        listed = {c["id"] for c in await _all_items(client, "/api/v1/conversations", h)}
        assert listed == {str(own)}, role
    assert await _snapshot(migrator_engine, world_b) == before


def _kind(path: str) -> str:
    return {
        "properties": "property",
        "tenancies": "tenancy",
        "applications": "application",
        "viewings": "viewing",
        "agreements": "agreement",
        "conversations": "conversation",
    }[path.split("/")[3]]


# A pending membership is accepted by a cookie sign-in (invite acceptance), so it is a no-membership
# case for bearer tokens only.
@pytest.mark.parametrize(
    ("mode", "membership"),
    [
        ("cookie", "none"),
        ("cookie", "removed"),
        ("bearer", "none"),
        ("bearer", "pending"),
        ("bearer", "removed"),
    ],
)
async def test_signed_in_user_without_active_membership_reaches_no_agency_route(
    mode: str,
    membership: str,
    client: AsyncClient,
    cognito: FakeCognito,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    world = await _lettings_world(migrator_engine)
    sub = f"sub-{uuid4()}"
    email = f"nobody-{uuid4().hex[:8]}@example.com"
    user = await create_user(migrator_engine, sub=sub, email=email)
    if membership != "none":
        await create_membership(migrator_engine, world["agency"], user, "landlord", membership)
    if mode == "cookie":
        await login_as(client, cognito, sub=sub, email=email)
        h = {"X-CSRF-Token": (await me(client))["csrf_token"]}
    else:
        h = {"Authorization": f"Bearer {issuer.access_token(sub)}"}
    before = await _snapshot(migrator_engine, world)
    for method, path, body, _ in [*RECORD_ENDPOINTS, *CREATE_ENDPOINTS]:
        r = await client.request(method, _fill(path, world), headers=h, json=_fill(body, world))
        assert _problem(r) == FORBIDDEN, (method, path, r.text)
    for path, _, _ in LIST_ENDPOINTS:
        assert _problem(await client.get(path, headers=h)) == FORBIDDEN, path
    assert await _snapshot(migrator_engine, world) == before


async def _names(engine: AsyncEngine, *agencies: UUID) -> dict[UUID, tuple[str, str]]:
    async with engine.connect() as conn:
        rows = await conn.execute(
            text("SELECT id, name, public_label FROM agencies WHERE id = ANY(:ids)"),
            {"ids": list(agencies)},
        )
        return {r[0]: (r[1], r[2]) for r in rows}


@pytest.mark.parametrize("mode", AUTH_MODES)
async def test_workspace_routes_reach_only_the_active_workspace(
    mode: str,
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    agency = await create_agency(migrator_engine, "Agency Unchanged")
    other = await _caller_agency("owner_landlord", migrator_engine)
    own = await _caller_agency("owner_landlord", migrator_engine)
    before = await _names(migrator_engine, agency, other)

    h = await _caller(mode, "owner_landlord", client, cognito, idp, issuer, migrator_engine, own)
    assert (await client.get("/api/v1/workspaces/current", headers=h)).json()["id"] == str(own)
    r = await client.patch(
        "/api/v1/workspaces/current",
        headers=h,
        json={"name": "Changed", "public_label": "Changed label"},
    )
    assert r.status_code == 200 and r.json()["id"] == str(own)
    again = await client.post(
        "/api/v1/workspaces", headers=h, json={"name": "Second", "public_label": "Second"}
    )
    assert _problem(again) == (409, "workspace-exists")
    if mode == "bearer":  # another owner's membership in the header is refused
        _, other_membership, _ = await workspace_owner(migrator_engine, other)
        foreign = {**h, "X-Membership-Id": str(other_membership)}
        assert _problem(await client.get("/api/v1/workspaces/current", headers=foreign)) == (
            FORBIDDEN
        )
        r = await client.patch("/api/v1/workspaces/current", headers=foreign, json={"name": "X"})
        assert _problem(r) == FORBIDDEN

    # Agency staff hold no workspace.manage: the agency row is not theirs to edit.
    h = await _caller(mode, "agency_staff", client, cognito, idp, issuer, migrator_engine, agency)
    r = await client.patch("/api/v1/workspaces/current", headers=h, json={"name": "Changed"})
    assert _problem(r) == FORBIDDEN
    assert await _names(migrator_engine, agency, other) == before
    assert (await _names(migrator_engine, own))[own] == ("Changed", "Changed label")

    # Since migration 0024 an agency admin holds it (spec 12) and reaches its own row only.
    h = await _caller(mode, "agency_admin", client, cognito, idp, issuer, migrator_engine, agency)
    r = await client.patch("/api/v1/workspaces/current", headers=h, json={"name": "Agency Changed"})
    assert r.status_code == 200 and r.json()["id"] == str(agency)
    # The terms are accepted for that same row and no other.
    r = await client.post("/api/v1/workspaces/current/terms", headers=h)
    assert r.status_code == 200 and r.json()["id"] == str(agency)
    async with migrator_engine.connect() as conn:
        accepted = await conn.execute(
            text("SELECT id FROM agencies WHERE id = ANY (:ids) AND terms_accepted_at IS NOT NULL"),
            {"ids": [agency, other, own]},
        )
        assert set(accepted.scalars()) == {agency}
    after = await _names(migrator_engine, agency, other, own)
    assert after[agency] == ("Agency Changed", before[agency][1])
    assert (after[other], after[own]) == (before[other], ("Changed", "Changed label"))


@pytest.mark.parametrize("mode", AUTH_MODES)
@pytest.mark.parametrize("role", LETTINGS_ROLES)
async def test_notification_routes_reach_only_own_rows(
    mode: str,
    role: str,
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    """Another agency's notification, and another member's in the caller's own agency, are 404
    to mark read and never listed, counted or marked by "read all"; delivery rows likewise."""
    world_b = await _lettings_world(migrator_engine)
    other_b = await create_notification(
        migrator_engine,
        world_b["agency"],
        world_b["tenant"],
        world_b["agreement"],
        type_="agreement.released",
        category="agreements",
        target_type="agreement",
    )
    agency = await _caller_agency(role, migrator_engine)
    world_a = await _lettings_world(migrator_engine, agency)
    other_a = await create_notification(
        migrator_engine,
        agency,
        world_a["landlord"],
        world_a["agreement"],
        type_="agreement.approval_needed",
        category="agreements",
        target_type="agreement",
    )
    for a, u in ((world_b["agency"], world_b["tenant"]), (agency, world_a["landlord"])):
        async with migrator_engine.begin() as conn:
            await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(a)})
            await conn.execute(
                text(
                    "INSERT INTO notification_log (agency_id, recipient_user_id, type, status) "
                    "VALUES (:a, :u, 'agreement.released', 'sent')"
                ),
                {"a": a, "u": u},
            )
    h = await _caller(mode, role, client, cognito, idp, issuer, migrator_engine, agency)
    for target in (other_b, other_a):
        r = await client.post(f"/api/v1/notifications/{target}/read", headers=h)
        assert _problem(r) == NOT_FOUND, (role, r.text)
    assert (await client.post("/api/v1/notifications/read-all", headers=h)).status_code == 204
    listed = await _all_items(client, "/api/v1/notifications?limit=100", h)
    assert {n["id"] for n in listed}.isdisjoint({str(other_a), str(other_b)})
    assert (await client.get("/api/v1/notifications/summary", headers=h)).json()["unread"] == 0
    assert await _all_items(client, "/api/v1/me/notification-deliveries?limit=100", h) == []
    async with migrator_engine.connect() as conn:
        unread = (
            await conn.execute(
                text("SELECT count(*) FROM notifications WHERE id IN (:a, :b) AND read_at IS NULL"),
                {"a": other_a, "b": other_b},
            )
        ).scalar_one()
    assert unread == 2


async def _operator_headers(
    mode: str,
    client: AsyncClient,
    cognito: FakeCognito,
    issuer: FakeIssuer,
    engine: AsyncEngine,
) -> dict[str, str]:
    """A platform operator with no membership anywhere."""
    sub, email = f"sub-{uuid4()}", f"ops-{uuid4().hex[:8]}@example.com"
    user = await create_user(engine, sub=sub, email=email)
    await make_operator(engine, user)
    client.cookies.clear()
    if mode == "cookie":
        await login_as(client, cognito, sub=sub, email=email)
        return {"X-CSRF-Token": (await me(client))["csrf_token"]}
    return {"Authorization": f"Bearer {issuer.access_token(sub)}"}


@pytest.mark.parametrize("mode", AUTH_MODES)
async def test_an_operator_without_membership_reaches_no_agency_route(
    mode: str,
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    """Spec 7.3: operators cannot read or write any agency, property, application, tenancy,
    membership or people route."""
    world = await _lettings_world(migrator_engine)
    h = await _operator_headers(mode, client, cognito, issuer, migrator_engine)
    before = await _snapshot(migrator_engine, world)
    for method, path, body, _ in [*RECORD_ENDPOINTS, *CREATE_ENDPOINTS]:
        r = await client.request(method, _fill(path, world), headers=h, json=_fill(body, world))
        assert _problem(r) == FORBIDDEN, (method, path, r.text)
    for path, _, _ in LIST_ENDPOINTS:
        assert _problem(await client.get(path, headers=h)) == FORBIDDEN, path
    users_before = dict(idp.users)
    member_id = str(world["agency"])  # any id: the refusal comes before any lookup
    for method, path in sorted(AGENCY_SCOPED_EXEMPT):
        url = path.replace("{}", member_id)
        body: dict[str, Any] = {
            "name": "X",
            "email": "x@example.com",
            "full_name": "X",
            "role": "tenant",
            "membership_id": member_id,
        }
        r = await client.request(method, url, headers=h, json=body if method != "GET" else None)
        if path == "/api/v1/auth/switch-membership" and mode == "bearer":
            # Bearer clients cannot switch at all (refused before any lookup).
            assert r.status_code == 400, (method, path, r.text)
        else:
            assert _problem(r) == FORBIDDEN, (method, path, r.text)
    assert idp.users == users_before and idp.disabled == [] and idp.invites_resent == []
    if mode == "cookie":  # the refused switch left the session without a membership
        assert (await me(client))["active_membership_id"] is None
    assert await _snapshot(migrator_engine, world) == before
    # ...while the operator routes answer.
    assert (await client.get("/api/v1/operator/reports", headers=h)).status_code == 200


@pytest.mark.parametrize("mode", AUTH_MODES)
@pytest.mark.parametrize("role", LETTINGS_ROLES)
async def test_operator_routes_refuse_every_member_role(
    mode: str,
    role: str,
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    world = await _lettings_world(migrator_engine)
    async with migrator_engine.connect() as conn:
        slug = (
            await conn.execute(
                text("SELECT slug FROM listings WHERE id = :l"), {"l": world["listing"]}
            )
        ).scalar_one()
    await sync_listing(migrator_engine, world["agency"], world["listing"])
    agency = await _caller_agency(role, migrator_engine)
    h = await _caller(mode, role, client, cognito, idp, issuer, migrator_engine, agency)
    targets = {
        "slug": slug,
        "workspace_id": world["agency"],
        "user_id": uuid4(),
        "membership_id": uuid4(),
    }
    for method, path, body in OPERATOR_ENDPOINTS:
        r = await client.request(method, path.format(**targets), headers=h, json=body)
        assert _problem(r) == FORBIDDEN, (role, method, path, r.text)
    async with migrator_engine.connect() as conn:
        state = (
            await conn.execute(
                text("SELECT status, advertising_status FROM agencies WHERE id = :a"),
                {"a": world["agency"]},
            )
        ).one()
    assert tuple(state) == ("active", "approved")  # no member suspended or refused it
    assert PROBE_EMAIL not in idp.users  # and no identity was made for a refused invite
    async with migrator_engine.connect() as conn:
        taken = (
            await conn.execute(
                text("SELECT count(*) FROM listing_moderation WHERE listing_id = :l"),
                {"l": world["listing"]},
            )
        ).scalar_one()
    assert taken == 0
