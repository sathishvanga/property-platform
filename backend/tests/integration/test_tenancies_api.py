from datetime import date, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import bearer_for_role, login_with_role
from tests.factories import (
    add_tenancy_tenant,
    audit_rows,
    complete_agreement,
    create_agency,
    create_application,
    create_landlord_link,
    create_listing,
    create_listing_photo,
    create_membership,
    create_property,
    create_tenancy,
    create_user,
    marketplace_row,
    set_last_login,
    set_user_erased,
    sync_listing,
)
from tests.fakes import FakeEmailSender, FakeIdentityProvider, FakeMediaStore
from tests.oidc_fakes import FakeCognito, FakeIssuer

pytestmark = pytest.mark.integration
START = date(2027, 1, 1)


@pytest.fixture
async def staff(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> dict[str, Any]:
    me = await login_with_role(client, cognito, idp, migrator_engine, "agency_staff")
    me["h"] = {"X-CSRF-Token": me["csrf"]}
    return me


async def _member(engine: AsyncEngine, agency: UUID, role: str = "applicant", **kw: Any) -> UUID:
    user = await create_user(engine, **kw)
    await create_membership(engine, agency, user, role)
    return user


async def _membership_status(
    engine: AsyncEngine, agency: UUID, user: UUID, role: str
) -> str | None:
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        status: str | None = (
            await conn.execute(
                text(
                    "SELECT m.status FROM memberships m JOIN roles r ON r.id = m.role_id "
                    "WHERE m.agency_id = :a AND m.user_id = :u AND r.key = :r"
                ),
                {"a": agency, "u": user, "r": role},
            )
        ).scalar_one_or_none()
    return status


def _new(property_id: UUID, tenants: list[dict[str, Any]], **overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "property_id": str(property_id),
        "start_date": START.isoformat(),
        "end_date": None,
        "rent_pence": 185000,
        "rent_frequency": "monthly",
        "notice_period_days": 30,
        "tenants": tenants,
    }
    body.update(overrides)
    return body


async def test_staff_creates_draft_with_member_and_invite(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    agency = staff["agency"]
    prop = await create_property(migrator_engine, agency, address_line1="12 River Street")
    landlord = await _member(migrator_engine, agency, "landlord", full_name="Lorna Landlord")
    await create_landlord_link(migrator_engine, agency, prop, landlord)
    member = await _member(migrator_engine, agency, full_name="Amelia Grant")
    r = await client.post(
        "/api/v1/tenancies",
        headers=staff["h"],
        json=_new(
            prop,
            [
                {"user_id": str(member), "is_lead": True},
                {"full_name": "Ben Grant", "email": "Ben@Example.com", "is_lead": False},
            ],
        ),
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert (
        body["status"] == "draft" and body["property_address"] == "12 River Street, London E14 5AB"
    )
    assert body["landlord_names"] == ["Lorna Landlord"] and body["can_manage"] is True
    assert (
        body["agency_name"]
        == (await client.get("/api/v1/auth/me")).json()["memberships"][0]["agency_name"]
    )
    tenants = [
        (t["full_name"], t["email"], t["is_lead"], t["pending_invite"]) for t in body["tenants"]
    ]
    assert tenants[0][0] == "Amelia Grant" and tenants[0][2:] == (True, False)
    assert tenants[1] == ("Ben Grant", "ben@example.com", False, True)
    create = await audit_rows(migrator_engine, agency, "tenancy.create")
    assert create[-1]["target_id"] == body["id"]
    assert create[-1]["metadata"] == {
        "property_id": str(prop),
        "application_id": None,
        "tenants": 2,
    }


@pytest.mark.parametrize(
    ("case", "status"),
    [
        ("non_member", 400),
        ("archived", 409),
        ("two_leads", 422),
        ("end_before_start", 422),
        ("duplicate_email", 422),
        ("user_and_invite", 422),
        ("other_agency_property", 404),
    ],
)
async def test_create_refusals(
    client: AsyncClient,
    staff: dict[str, Any],
    migrator_engine: AsyncEngine,
    case: str,
    status: int,
) -> None:
    agency = staff["agency"]
    prop = await create_property(migrator_engine, agency, archived=case == "archived")
    member = await _member(migrator_engine, agency)
    lead = {"user_id": str(member), "is_lead": True}
    body = _new(prop, [lead])
    if case == "non_member":
        body["tenants"] = [{"user_id": str(await create_user(migrator_engine)), "is_lead": True}]
    elif case == "two_leads":
        body["tenants"] = [lead, {"full_name": "B", "email": "b@example.com", "is_lead": True}]
    elif case == "end_before_start":
        body["end_date"] = START.isoformat()
    elif case == "duplicate_email":
        body["tenants"] = [
            {"full_name": "A", "email": "a@example.com", "is_lead": True},
            {"full_name": "A2", "email": "A@example.com"},
        ]
    elif case == "user_and_invite":
        body["tenants"] = [{**lead, "full_name": "X", "email": "x@example.com"}]
    elif case == "other_agency_property":
        other = await create_agency(migrator_engine)
        body["property_id"] = str(await create_property(migrator_engine, other))
    r = await client.post("/api/v1/tenancies", headers=staff["h"], json=body)
    assert r.status_code == status, r.text


async def test_patch_draft_then_frozen_fields_when_active(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    agency = staff["agency"]
    prop = await create_property(migrator_engine, agency)
    draft = await create_tenancy(migrator_engine, agency, prop, start_date=START)
    r = await client.patch(
        f"/api/v1/tenancies/{draft}",
        headers=staff["h"],
        json={"rent_pence": 190000, "end_date": "2027-12-31", "notice_period_days": 60},
    )
    assert r.status_code == 200, r.text
    assert (r.json()["rent_pence"], r.json()["end_date"]) == (190000, "2027-12-31")
    upd = await audit_rows(migrator_engine, agency, "tenancy.update")
    assert upd[-1]["metadata"] == {"fields": ["end_date", "notice_period_days", "rent_pence"]}
    bad = await client.patch(
        f"/api/v1/tenancies/{draft}", headers=staff["h"], json={"end_date": "2026-12-01"}
    )
    assert bad.status_code == 400

    active = await create_tenancy(
        migrator_engine,
        agency,
        await create_property(migrator_engine, agency),
        status="active",
        start_date=START,
    )
    for field, value in [
        ("rent_pence", 1),
        ("rent_frequency", "weekly"),
        ("start_date", "2027-02-01"),
        ("end_date", "2028-01-01"),
    ]:
        r = await client.patch(
            f"/api/v1/tenancies/{active}", headers=staff["h"], json={field: value}
        )
        assert r.status_code == 409, field
    # Sending the unchanged frozen values with a notice change is allowed.
    r = await client.patch(
        f"/api/v1/tenancies/{active}",
        headers=staff["h"],
        json={"rent_pence": 185000, "start_date": START.isoformat(), "notice_period_days": 90},
    )
    assert r.status_code == 200 and r.json()["notice_period_days"] == 90
    ended = await create_tenancy(
        migrator_engine, agency, await create_property(migrator_engine, agency), status="ended"
    )
    r = await client.patch(
        f"/api/v1/tenancies/{ended}", headers=staff["h"], json={"notice_period_days": 10}
    )
    assert r.status_code == 409
    r = await client.patch(
        f"/api/v1/tenancies/{draft}", headers=staff["h"], json={"rent_pence": None}
    )
    assert r.status_code == 422


async def test_set_tenants_draft_replaces_and_active_allows_lead_change_only(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    agency = staff["agency"]
    prop = await create_property(migrator_engine, agency)
    a, b = await _member(migrator_engine, agency), await _member(migrator_engine, agency)
    draft = await create_tenancy(migrator_engine, agency, prop)
    await add_tenancy_tenant(migrator_engine, agency, draft, user_id=a, is_lead=True)
    r = await client.put(
        f"/api/v1/tenancies/{draft}/tenants",
        headers=staff["h"],
        json={"tenants": [{"user_id": str(b), "is_lead": True}]},
    )
    assert r.status_code == 200, r.text
    assert [t["user_id"] for t in r.json()["tenants"]] == [str(b)]

    active = await create_tenancy(
        migrator_engine, agency, await create_property(migrator_engine, agency), status="active"
    )
    await add_tenancy_tenant(migrator_engine, agency, active, user_id=a, is_lead=True)
    await add_tenancy_tenant(migrator_engine, agency, active, user_id=b)
    swap = {"tenants": [{"user_id": str(a)}, {"user_id": str(b), "is_lead": True}]}
    r = await client.put(f"/api/v1/tenancies/{active}/tenants", headers=staff["h"], json=swap)
    assert r.status_code == 200, r.text
    assert [(t["user_id"], t["is_lead"]) for t in r.json()["tenants"]][0] == (str(b), True)
    upd = await audit_rows(migrator_engine, agency, "tenancy.update")
    assert upd[-1]["metadata"] == {"fields": ["lead_tenant"]}
    c = await _member(migrator_engine, agency)
    add = {"tenants": [*swap["tenants"], {"user_id": str(c)}]}
    r = await client.put(f"/api/v1/tenancies/{active}/tenants", headers=staff["h"], json=add)
    assert r.status_code == 409


async def test_activate_invites_grants_and_closes_listing(
    client: AsyncClient,
    staff: dict[str, Any],
    migrator_engine: AsyncEngine,
    idp: FakeIdentityProvider,
    media: FakeMediaStore,
) -> None:
    agency = staff["agency"]
    prop = await create_property(migrator_engine, agency)
    member = await _member(migrator_engine, agency)
    tenancy = await create_tenancy(migrator_engine, agency, prop, start_date=START)
    await add_tenancy_tenant(migrator_engine, agency, tenancy, user_id=member, is_lead=True)
    await add_tenancy_tenant(
        migrator_engine,
        agency,
        tenancy,
        invite_full_name="Ben Grant",
        invite_email="ben@example.com",
    )
    slug = "k3J9xQ2mP0aZ"
    listing = await create_listing(migrator_engine, agency, prop, status="published", slug=slug)
    photo = await create_listing_photo(migrator_engine, agency, listing)
    for size in ("large", "thumb"):
        await media.put(f"public/{slug}/{photo}/{size}.webp", b"x", "image/webp")

    await complete_agreement(migrator_engine, agency, tenancy)
    r = await client.post(f"/api/v1/tenancies/{tenancy}/activate", headers=staff["h"])
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "active"
    assert all(not t["pending_invite"] for t in body["tenants"])
    assert "ben@example.com" in idp.users
    assert await _membership_status(migrator_engine, agency, member, "tenant") == "active"
    async with migrator_engine.connect() as conn:
        invited_user = (
            await conn.execute(text("SELECT id FROM users WHERE email = 'ben@example.com'"))
        ).scalar_one()
        listing_row = (
            await conn.execute(
                text("SELECT status, accepting_applications FROM listings WHERE id = :l"),
                {"l": listing},
            )
        ).one()
    assert await _membership_status(migrator_engine, agency, invited_user, "tenant") == "pending"
    assert tuple(listing_row) == ("closed", False)
    assert media.keys("public/") == set()
    act = (await audit_rows(migrator_engine, agency, "tenancy.activate"))[-1]
    assert act["metadata"] == {"invited": 1, "granted": 1, "closed_listing_ids": [str(listing)]}
    close = (await audit_rows(migrator_engine, agency, "listing.close"))[-1]
    assert close["target_id"] == str(listing)
    assert close["metadata"] == {"reason": "tenancy_activated", "tenancy_id": str(tenancy)}


async def test_activation_emails_an_invited_tenant_who_already_has_an_account(
    client: AsyncClient,
    staff: dict[str, Any],
    migrator_engine: AsyncEngine,
    idp: FakeIdentityProvider,
    outbox: FakeEmailSender,
) -> None:
    """Spec 12, D19: of two invited tenants, the one who has signed in before gets the
    platform's email after the commit and the new one gets the provider's."""
    agency = staff["agency"]
    prop = await create_property(migrator_engine, agency)
    known, new = (f"tenant-{uuid4().hex[:10]}@example.com" for _ in range(2))
    await set_last_login(migrator_engine, await create_user(migrator_engine, email=known))
    tenancy = await create_tenancy(migrator_engine, agency, prop, start_date=START)
    await add_tenancy_tenant(
        migrator_engine, agency, tenancy, invite_full_name="Kay", invite_email=known, is_lead=True
    )
    await add_tenancy_tenant(
        migrator_engine, agency, tenancy, invite_full_name="Nell", invite_email=new
    )
    await complete_agreement(migrator_engine, agency, tenancy)
    r = await client.post(f"/api/v1/tenancies/{tenancy}/activate", headers=staff["h"])
    assert r.status_code == 200, r.text
    assert [e.to for e in outbox.of_type("access.invite")] == [known]
    assert list(idp.users) == [new] and idp.invites_resent == []
    invited = await audit_rows(migrator_engine, agency, "member.invite")
    assert [a["metadata"]["sent"] for a in invited] == [True, True]


async def test_activate_removes_the_closed_listing_from_the_marketplace(
    client: AsyncClient,
    staff: dict[str, Any],
    migrator_engine: AsyncEngine,
) -> None:
    agency = staff["agency"]
    prop = await create_property(migrator_engine, agency)
    member = await _member(migrator_engine, agency)
    tenancy = await create_tenancy(migrator_engine, agency, prop, start_date=START)
    await add_tenancy_tenant(migrator_engine, agency, tenancy, user_id=member, is_lead=True)
    listing = await create_listing(migrator_engine, agency, prop, status="published")
    await sync_listing(migrator_engine, agency, listing)
    assert await marketplace_row(migrator_engine, listing) is not None

    await complete_agreement(migrator_engine, agency, tenancy)
    r = await client.post(f"/api/v1/tenancies/{tenancy}/activate", headers=staff["h"])
    assert r.status_code == 200, r.text
    assert await marketplace_row(migrator_engine, listing) is None


async def test_activate_overlap_is_409_and_sends_no_invites(
    client: AsyncClient,
    staff: dict[str, Any],
    migrator_engine: AsyncEngine,
    idp: FakeIdentityProvider,
) -> None:
    agency = staff["agency"]
    prop = await create_property(migrator_engine, agency)
    await create_tenancy(
        migrator_engine, agency, prop, status="active", start_date=START, end_date=date(2027, 6, 30)
    )
    tenancy = await create_tenancy(migrator_engine, agency, prop, start_date=date(2027, 6, 30))
    await add_tenancy_tenant(
        migrator_engine,
        agency,
        tenancy,
        invite_full_name="Cy",
        invite_email="cy@example.com",
        is_lead=True,
    )
    await complete_agreement(migrator_engine, agency, tenancy)
    r = await client.post(f"/api/v1/tenancies/{tenancy}/activate", headers=staff["h"])
    assert r.status_code == 409
    assert "overlaps" in r.json()["detail"]
    assert idp.users == {}


@pytest.mark.parametrize("case", ["no_tenants", "not_draft", "mismatched_identity"])
async def test_activate_refusals(
    client: AsyncClient,
    staff: dict[str, Any],
    migrator_engine: AsyncEngine,
    idp: FakeIdentityProvider,
    case: str,
) -> None:
    agency = staff["agency"]
    prop = await create_property(migrator_engine, agency)
    status = "active" if case == "not_draft" else "draft"
    tenancy = await create_tenancy(migrator_engine, agency, prop, status=status)
    if case == "mismatched_identity":
        idp.users["dee@example.com"] = "sub-existing"
        idp.existing_attrs["dee@example.com"] = ("other@example.com", True)
        await add_tenancy_tenant(
            migrator_engine,
            agency,
            tenancy,
            invite_full_name="Dee",
            invite_email="dee@example.com",
            is_lead=True,
        )
    elif case == "not_draft":
        await add_tenancy_tenant(
            migrator_engine,
            agency,
            tenancy,
            user_id=await _member(migrator_engine, agency),
            is_lead=True,
        )
    await complete_agreement(migrator_engine, agency, tenancy)
    r = await client.post(f"/api/v1/tenancies/{tenancy}/activate", headers=staff["h"])
    assert r.status_code == 409
    async with migrator_engine.connect() as conn:
        db_status = (
            await conn.execute(text("SELECT status FROM tenancies WHERE id = :t"), {"t": tenancy})
        ).scalar_one()
    assert db_status == status


async def test_end_removes_tenant_membership_only_without_other_active_tenancy(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    agency = staff["agency"]
    only, both = (
        await _member(migrator_engine, agency, "tenant"),
        await _member(migrator_engine, agency, "tenant"),
    )
    tenancy = await create_tenancy(
        migrator_engine,
        agency,
        await create_property(migrator_engine, agency),
        status="active",
        start_date=date(2026, 1, 1),
    )
    await add_tenancy_tenant(migrator_engine, agency, tenancy, user_id=only, is_lead=True)
    await add_tenancy_tenant(migrator_engine, agency, tenancy, user_id=both)
    other = await create_tenancy(
        migrator_engine, agency, await create_property(migrator_engine, agency), status="active"
    )
    await add_tenancy_tenant(migrator_engine, agency, other, user_id=both, is_lead=True)

    early = await client.post(
        f"/api/v1/tenancies/{tenancy}/end",
        headers=staff["h"],
        json={"ended_on": "2025-12-31", "end_reason": "surrender"},
    )
    assert early.status_code == 400
    r = await client.post(
        f"/api/v1/tenancies/{tenancy}/end",
        headers=staff["h"],
        json={"ended_on": "2026-03-31", "end_reason": "notice_given"},
    )
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["ended_on"], r.json()["end_reason"]) == (
        "ended",
        "2026-03-31",
        "notice_given",
    )
    # Spec 9, D12: tenants keep their access after the end, until the tenancy is archived.
    assert await _membership_status(migrator_engine, agency, only, "tenant") == "active"
    assert await _membership_status(migrator_engine, agency, both, "tenant") == "active"
    end = (await audit_rows(migrator_engine, agency, "tenancy.end"))[-1]
    assert end["metadata"] == {"end_reason": "notice_given"}
    again = await client.post(
        f"/api/v1/tenancies/{tenancy}/end",
        headers=staff["h"],
        json={"ended_on": "2027-03-31", "end_reason": "notice_given"},
    )
    assert again.status_code == 409


async def test_list_filters_and_paging(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    agency = staff["agency"]
    prop = await create_property(migrator_engine, agency)
    ids = [await create_tenancy(migrator_engine, agency, prop) for _ in range(3)]
    active = await create_tenancy(
        migrator_engine, agency, await create_property(migrator_engine, agency), status="active"
    )
    await add_tenancy_tenant(
        migrator_engine,
        agency,
        active,
        user_id=await _member(migrator_engine, agency, full_name="Lead Person"),
        is_lead=True,
    )
    first = (await client.get(f"/api/v1/tenancies?property_id={prop}&limit=2")).json()
    assert len(first["items"]) == 2 and first["next_cursor"]
    second = (
        await client.get(
            f"/api/v1/tenancies?property_id={prop}&limit=2&cursor={first['next_cursor']}"
        )
    ).json()
    seen = [i["id"] for i in first["items"] + second["items"]]
    assert sorted(seen) == sorted(str(i) for i in ids) and second["next_cursor"] is None
    act = (await client.get("/api/v1/tenancies?status=active")).json()["items"]
    assert [(i["id"], i["lead_tenant_name"]) for i in act] == [(str(active), "Lead Person")]
    assert (await client.get("/api/v1/tenancies?cursor=bad")).status_code == 400


async def test_resolver_tenant_and_landlord_cross_access(
    client: AsyncClient,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    agency = await create_agency(migrator_engine)
    prop_a, prop_b = (
        await create_property(migrator_engine, agency),
        await create_property(migrator_engine, agency),
    )
    landlord_a = await _member(migrator_engine, agency, "landlord")
    await create_landlord_link(migrator_engine, agency, prop_a, landlord_a)
    t_a = await create_tenancy(migrator_engine, agency, prop_a, status="active")
    t_b = await create_tenancy(migrator_engine, agency, prop_b, status="active")
    tenant_a = await bearer_for_role(issuer, idp, migrator_engine, "tenant", agency)
    await add_tenancy_tenant(migrator_engine, agency, t_a, user_id=tenant_a["user"], is_lead=True)
    other_tenant = await _member(migrator_engine, agency, "tenant")
    await add_tenancy_tenant(migrator_engine, agency, t_b, user_id=other_tenant, is_lead=True)

    h = tenant_a["headers"]
    own = await client.get(f"/api/v1/tenancies/{t_a}", headers=h)
    assert own.status_code == 200 and own.json()["can_manage"] is False
    assert own.json()["tenants"][0]["email"] is None  # emails only for tenancies.manage
    assert (await client.get(f"/api/v1/tenancies/{t_b}", headers=h)).status_code == 404
    assert (await client.get(f"/api/v1/tenancies/{uuid4()}", headers=h)).status_code == 404
    listed = (await client.get("/api/v1/tenancies", headers=h)).json()["items"]
    assert [i["id"] for i in listed] == [str(t_a)]

    landlord = await bearer_for_role(issuer, idp, migrator_engine, "landlord", agency, landlord_a)
    lh = landlord["headers"]
    assert (await client.get(f"/api/v1/tenancies/{t_a}", headers=lh)).status_code == 200
    assert (await client.get(f"/api/v1/tenancies/{t_b}", headers=lh)).status_code == 404
    assert [
        i["id"] for i in (await client.get("/api/v1/tenancies", headers=lh)).json()["items"]
    ] == [str(t_a)]


async def test_denied_roles_get_403_and_audit(
    client: AsyncClient,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    landlord = await bearer_for_role(issuer, idp, migrator_engine, "landlord")
    agency = landlord["agency"]
    prop = await create_property(migrator_engine, agency)
    await create_landlord_link(migrator_engine, agency, prop, landlord["user"])
    tenancy = await create_tenancy(migrator_engine, agency, prop)
    h = landlord["headers"]
    r = await client.post("/api/v1/tenancies", headers=h, json=_new(prop, []))
    assert r.status_code == 403
    assert (
        await client.post(f"/api/v1/tenancies/{tenancy}/activate", headers=h)
    ).status_code == 403
    denied = await audit_rows(migrator_engine, agency, "permission.tenancies.manage")
    assert [d["outcome"] for d in denied] == ["denied", "denied"]
    applicant = await bearer_for_role(issuer, idp, migrator_engine, "applicant", agency)
    r = await client.get("/api/v1/tenancies", headers=applicant["headers"])
    assert r.status_code == 403


async def test_other_agency_tenancy_is_not_found_and_unchanged(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    other = await create_agency(migrator_engine)
    tenancy = await create_tenancy(
        migrator_engine, other, await create_property(migrator_engine, other)
    )
    h = staff["h"]
    assert (await client.get(f"/api/v1/tenancies/{tenancy}")).status_code == 404
    calls = [
        client.patch(f"/api/v1/tenancies/{tenancy}", headers=h, json={"rent_pence": 5}),
        client.put(f"/api/v1/tenancies/{tenancy}/tenants", headers=h, json={"tenants": []}),
        client.post(f"/api/v1/tenancies/{tenancy}/activate", headers=h),
        client.post(
            f"/api/v1/tenancies/{tenancy}/end",
            headers=h,
            json={"ended_on": "2027-01-01", "end_reason": "other"},
        ),
    ]
    for call in calls:
        assert (await call).status_code == 404
    async with migrator_engine.connect() as conn:
        row = (
            await conn.execute(
                text("SELECT status, rent_pence FROM tenancies WHERE id = :t"), {"t": tenancy}
            )
        ).one()
    assert tuple(row) == ("draft", 185000)


async def test_bearer_staff_creates_and_reads(
    client: AsyncClient,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    staff = await bearer_for_role(issuer, idp, migrator_engine, "agency_admin")
    prop = await create_property(migrator_engine, staff["agency"])
    r = await client.post(
        "/api/v1/tenancies",
        headers=staff["headers"],
        json=_new(
            prop,
            [{"full_name": "New Person", "email": "np@example.com", "is_lead": True}],
            end_date=(START + timedelta(days=364)).isoformat(),
        ),
    )
    assert r.status_code == 201, r.text
    got = await client.get(f"/api/v1/tenancies/{r.json()['id']}", headers=staff["headers"])
    assert got.json()["tenants"][0]["email"] == "np@example.com"


async def test_csrf_required_for_cookie_writes(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    prop = await create_property(migrator_engine, staff["agency"])
    r = await client.post("/api/v1/tenancies", json=_new(prop, []))
    assert r.status_code == 403 and r.json()["type"] == "csrf-failed"


async def test_invite_blanked_by_erasure_shows_erased_and_blocks_activation(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    agency = staff["agency"]
    tenancy = await create_tenancy(
        migrator_engine, agency, await create_property(migrator_engine, agency)
    )
    # Erasure (B12) blanks invite rows to '' rather than deleting them.
    await add_tenancy_tenant(
        migrator_engine, agency, tenancy, invite_full_name="", invite_email="", is_lead=True
    )
    body = (await client.get(f"/api/v1/tenancies/{tenancy}")).json()
    assert [(t["full_name"], t["email"]) for t in body["tenants"]] == [("Erased person", None)]
    await complete_agreement(migrator_engine, agency, tenancy)
    r = await client.post(f"/api/v1/tenancies/{tenancy}/activate", headers=staff["h"])
    assert r.status_code == 409


async def test_delete_draft_removes_rows_and_audits(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    agency = staff["agency"]
    prop = await create_property(migrator_engine, agency)
    tenancy = await create_tenancy(migrator_engine, agency, prop)
    await add_tenancy_tenant(
        migrator_engine,
        agency,
        tenancy,
        user_id=await _member(migrator_engine, agency),
        is_lead=True,
    )
    r = await client.delete(f"/api/v1/tenancies/{tenancy}", headers=staff["h"])
    assert r.status_code == 204, r.text
    async with migrator_engine.connect() as conn:
        left = (
            await conn.execute(
                text(
                    "SELECT (SELECT count(*) FROM tenancies WHERE id = :t), "
                    "(SELECT count(*) FROM tenancy_tenants WHERE tenancy_id = :t)"
                ),
                {"t": tenancy},
            )
        ).one()
    assert tuple(left) == (0, 0)
    row = (await audit_rows(migrator_engine, agency, "tenancy.delete_draft"))[-1]
    assert row["outcome"] == "allowed" and row["target_id"] == str(tenancy)
    assert row["metadata"] == {"property_id": str(prop), "application_id": None}
    assert (await client.get(f"/api/v1/tenancies/{tenancy}")).status_code == 404


@pytest.mark.parametrize("status", ["active", "ended"])
async def test_delete_non_draft_is_409_and_unchanged(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine, status: str
) -> None:
    agency = staff["agency"]
    tenancy = await create_tenancy(
        migrator_engine, agency, await create_property(migrator_engine, agency), status=status
    )
    r = await client.delete(f"/api/v1/tenancies/{tenancy}", headers=staff["h"])
    assert r.status_code == 409
    assert r.json()["detail"] == "Only a draft tenancy can be deleted"
    async with migrator_engine.connect() as conn:
        db_status = (
            await conn.execute(text("SELECT status FROM tenancies WHERE id = :t"), {"t": tenancy})
        ).scalar_one()
    assert db_status == status


async def test_delete_draft_denied_without_manage_and_other_agency_404(
    client: AsyncClient,
    staff: dict[str, Any],
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    landlord = await bearer_for_role(issuer, idp, migrator_engine, "landlord")
    agency = landlord["agency"]
    prop = await create_property(migrator_engine, agency)
    await create_landlord_link(migrator_engine, agency, prop, landlord["user"])
    tenancy = await create_tenancy(migrator_engine, agency, prop)
    r = await client.delete(f"/api/v1/tenancies/{tenancy}", headers=landlord["headers"])
    assert r.status_code == 403
    denied = await audit_rows(migrator_engine, agency, "permission.tenancies.manage")
    assert [d["outcome"] for d in denied] == ["denied"]

    other = await create_agency(migrator_engine)
    foreign = await create_tenancy(
        migrator_engine, other, await create_property(migrator_engine, other)
    )
    assert (
        await client.delete(f"/api/v1/tenancies/{foreign}", headers=staff["h"])
    ).status_code == 404


@pytest.mark.parametrize("status", ["active", "ended"])
async def test_db_trigger_refuses_deleting_non_draft_as_app_user(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine, status: str
) -> None:
    from tests.rls_helpers import assert_write_rejected

    agency = await create_agency(migrator_engine)
    tenancy = await create_tenancy(
        migrator_engine, agency, await create_property(migrator_engine, agency), status=status
    )
    await assert_write_rejected(
        app_engine,
        scope=agency,
        sql="DELETE FROM tenancies WHERE id = :t",
        params={"t": tenancy},
        expect="Only a draft tenancy can be deleted",
    )
    draft = await create_tenancy(
        migrator_engine, agency, await create_property(migrator_engine, agency)
    )
    async with app_engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        # The draft's untouched agreement goes first (as delete_draft does).
        await conn.execute(text("DELETE FROM agreements WHERE tenancy_id = :t"), {"t": draft})
        deleted = await conn.execute(text("DELETE FROM tenancies WHERE id = :t"), {"t": draft})
    assert deleted.rowcount == 1


async def _set_membership_removed(engine: AsyncEngine, agency: UUID, user: UUID) -> None:
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        await conn.execute(
            text("UPDATE memberships SET status = 'removed' WHERE user_id = :u"), {"u": user}
        )


async def test_activate_refuses_member_removed_since_the_draft(
    client: AsyncClient,
    staff: dict[str, Any],
    migrator_engine: AsyncEngine,
    idp: FakeIdentityProvider,
) -> None:
    agency = staff["agency"]
    member = await _member(migrator_engine, agency)
    tenancy = await create_tenancy(
        migrator_engine, agency, await create_property(migrator_engine, agency)
    )
    await add_tenancy_tenant(migrator_engine, agency, tenancy, user_id=member, is_lead=True)
    await add_tenancy_tenant(
        migrator_engine, agency, tenancy, invite_full_name="Ben", invite_email="ben@example.com"
    )
    await _set_membership_removed(migrator_engine, agency, member)
    await complete_agreement(migrator_engine, agency, tenancy)
    r = await client.post(f"/api/v1/tenancies/{tenancy}/activate", headers=staff["h"])
    assert r.status_code == 409
    assert "no longer have access" in r.json()["detail"]
    assert await _membership_status(migrator_engine, agency, member, "applicant") == "removed"
    assert await _membership_status(migrator_engine, agency, member, "tenant") is None
    assert idp.users == {}


async def test_delete_draft_from_approved_application_keeps_it_approved(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    agency = staff["agency"]
    prop = await create_property(migrator_engine, agency)
    listing = await create_listing(migrator_engine, agency, prop)
    lead = await _member(migrator_engine, agency)
    app = await create_application(
        migrator_engine,
        agency,
        listing,
        lead,
        status="approved",
        decided_by=lead,
        decision_reason="ok",
    )
    tenancy = await create_tenancy(migrator_engine, agency, prop, application_id=app)
    r = await client.delete(f"/api/v1/tenancies/{tenancy}", headers=staff["h"])
    assert r.status_code == 204, r.text
    async with migrator_engine.connect() as conn:
        status = (
            await conn.execute(text("SELECT status FROM applications WHERE id = :a"), {"a": app})
        ).scalar_one()
    assert status == "approved"
    row = (await audit_rows(migrator_engine, agency, "tenancy.delete_draft"))[-1]
    assert row["metadata"] == {"property_id": str(prop), "application_id": str(app)}


@pytest.mark.parametrize(
    ("start", "target", "allowed"),
    [
        ("active", "draft", False),
        ("ended", "draft", False),
        ("ended", "active", False),
        ("draft", "ended", False),
        ("active", "active", True),
        ("active", "ended", True),
    ],
)
async def test_db_trigger_limits_status_changes_as_app_user(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine, start: str, target: str, allowed: bool
) -> None:
    from tests.rls_helpers import assert_write_rejected

    agency = await create_agency(migrator_engine)
    tenancy = await create_tenancy(
        migrator_engine, agency, await create_property(migrator_engine, agency), status=start
    )
    sql = "UPDATE tenancies SET status = :s WHERE id = :t"
    if target == "ended":
        sql = (
            "UPDATE tenancies SET status = :s, ended_on = start_date, end_reason = 'other' "
            "WHERE id = :t"
        )
    if allowed:
        async with app_engine.begin() as conn:
            await conn.execute(
                text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)}
            )
            res = await conn.execute(text(sql), {"s": target, "t": tenancy})
        assert res.rowcount == 1
    else:
        await assert_write_rejected(
            app_engine,
            scope=agency,
            sql=sql,
            params={"s": target, "t": tenancy},
            expect="Invalid tenancy status change",
        )


async def test_draft_to_active_status_change_is_allowed_for_app_user(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    agency = await create_agency(migrator_engine)
    tenancy = await create_tenancy(
        migrator_engine, agency, await create_property(migrator_engine, agency)
    )
    async with app_engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        res = await conn.execute(
            text("UPDATE tenancies SET status = 'active', activated_at = now() WHERE id = :t"),
            {"t": tenancy},
        )
    assert res.rowcount == 1


async def test_refused_second_invite_commits_no_tenancy_writes(
    client: AsyncClient,
    staff: dict[str, Any],
    migrator_engine: AsyncEngine,
    idp: FakeIdentityProvider,
) -> None:
    agency = staff["agency"]
    tenancy = await create_tenancy(
        migrator_engine, agency, await create_property(migrator_engine, agency)
    )
    for name, email, lead in (("Ann", "ann@example.com", True), ("Bo", "bo@example.com", False)):
        await add_tenancy_tenant(
            migrator_engine,
            agency,
            tenancy,
            invite_full_name=name,
            invite_email=email,
            is_lead=lead,
        )
    idp.users["bo@example.com"] = "sub-existing"
    idp.existing_attrs["bo@example.com"] = ("other@example.com", True)
    await complete_agreement(migrator_engine, agency, tenancy)
    r = await client.post(f"/api/v1/tenancies/{tenancy}/activate", headers=staff["h"])
    assert r.status_code == 409
    async with migrator_engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT user_id, invite_email FROM tenancy_tenants WHERE tenancy_id = :t "
                    "ORDER BY invite_email"
                ),
                {"t": tenancy},
            )
        ).all()
        status = (
            await conn.execute(text("SELECT status FROM tenancies WHERE id = :t"), {"t": tenancy})
        ).scalar_one()
    assert [tuple(x) for x in rows] == [(None, "ann@example.com"), (None, "bo@example.com")]
    assert status == "draft"


async def test_activate_refuses_archived_property(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    agency = staff["agency"]
    tenancy = await create_tenancy(
        migrator_engine, agency, await create_property(migrator_engine, agency, archived=True)
    )
    await add_tenancy_tenant(
        migrator_engine,
        agency,
        tenancy,
        user_id=await _member(migrator_engine, agency),
        is_lead=True,
    )
    await complete_agreement(migrator_engine, agency, tenancy)
    r = await client.post(f"/api/v1/tenancies/{tenancy}/activate", headers=staff["h"])
    assert r.status_code == 409 and "archived" in r.json()["detail"]


async def test_activate_refuses_erased_linked_user(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    agency = staff["agency"]
    member = await _member(migrator_engine, agency)
    await set_user_erased(migrator_engine, member)
    tenancy = await create_tenancy(
        migrator_engine, agency, await create_property(migrator_engine, agency)
    )
    await add_tenancy_tenant(migrator_engine, agency, tenancy, user_id=member, is_lead=True)
    await complete_agreement(migrator_engine, agency, tenancy)
    r = await client.post(f"/api/v1/tenancies/{tenancy}/activate", headers=staff["h"])
    assert r.status_code == 409 and "erased" in r.json()["detail"]


async def test_set_tenants_on_ended_tenancy_is_409(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    agency = staff["agency"]
    ended = await create_tenancy(
        migrator_engine, agency, await create_property(migrator_engine, agency), status="ended"
    )
    member = await _member(migrator_engine, agency)
    r = await client.put(
        f"/api/v1/tenancies/{ended}/tenants",
        headers=staff["h"],
        json={"tenants": [{"user_id": str(member), "is_lead": True}]},
    )
    assert r.status_code == 409


async def test_invite_matching_listed_user_keeps_one_row_and_moves_lead(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    agency = staff["agency"]
    member = await _member(migrator_engine, agency, email="same@example.com")
    tenancy = await create_tenancy(
        migrator_engine, agency, await create_property(migrator_engine, agency)
    )
    await add_tenancy_tenant(migrator_engine, agency, tenancy, user_id=member)
    await add_tenancy_tenant(
        migrator_engine,
        agency,
        tenancy,
        invite_full_name="Same",
        invite_email="same@example.com",
        is_lead=True,
    )
    await complete_agreement(migrator_engine, agency, tenancy)
    r = await client.post(f"/api/v1/tenancies/{tenancy}/activate", headers=staff["h"])
    assert r.status_code == 200, r.text
    assert [(t["user_id"], t["is_lead"]) for t in r.json()["tenants"]] == [(str(member), True)]


async def test_landlord_sees_tenant_names_without_emails(
    client: AsyncClient,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    landlord = await bearer_for_role(issuer, idp, migrator_engine, "landlord")
    agency = landlord["agency"]
    prop = await create_property(migrator_engine, agency)
    await create_landlord_link(migrator_engine, agency, prop, landlord["user"])
    tenancy = await create_tenancy(migrator_engine, agency, prop, status="active")
    await add_tenancy_tenant(
        migrator_engine,
        agency,
        tenancy,
        user_id=await _member(migrator_engine, agency),
        is_lead=True,
    )
    r = await client.get(f"/api/v1/tenancies/{tenancy}", headers=landlord["headers"])
    assert r.status_code == 200
    assert r.json()["tenants"][0]["email"] is None and r.json()["can_manage"] is False


async def test_bearer_staff_deletes_draft(
    client: AsyncClient,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    staff = await bearer_for_role(issuer, idp, migrator_engine, "agency_admin")
    tenancy = await create_tenancy(
        migrator_engine,
        staff["agency"],
        await create_property(migrator_engine, staff["agency"]),
    )
    r = await client.delete(f"/api/v1/tenancies/{tenancy}", headers=staff["headers"])
    assert r.status_code == 204
