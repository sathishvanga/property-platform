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
    create_agency,
    create_landlord_link,
    create_membership,
    create_property,
    create_tenancy,
    create_user,
    set_last_login,
    set_user_erased,
)
from tests.fakes import FakeEmailSender, FakeIdentityProvider
from tests.oidc_fakes import FakeCognito, FakeIssuer

pytestmark = pytest.mark.integration


def _body(landlord: dict[str, Any], **overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "reference": "REF-1",
        "address_line1": "Flat 3, 12 River Street",
        "address_line2": None,
        "town": "London",
        "postcode": " e14  5ab ",
        "jurisdiction": "england",
        "property_type": "flat",
        "bedrooms": 2,
        "bathrooms": 1,
        "furnishing": "furnished",
        "approval_authority": "landlord",
        "landlord": landlord,
    }
    body.update(overrides)
    return body


async def _landlord_member(engine: AsyncEngine, agency: UUID, status: str = "active") -> UUID:
    user = await create_user(engine, full_name="Lorna Landlord")
    await create_membership(engine, agency, user, "landlord", status=status)
    return user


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


async def test_staff_creates_property_with_existing_landlord(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    landlord = await _landlord_member(migrator_engine, staff["agency"])
    r = await client.post(
        "/api/v1/properties", headers=staff["h"], json=_body({"user_id": str(landlord)})
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["postcode"] == "E14 5AB" and body["reference"] == "REF-1"
    assert body["occupancy"] == "vacant" and body["current_tenancy"] is None
    assert body["can_manage"] is True and body["can_set_approval"] is False
    assert body["landlords"] == [
        {
            "user_id": str(landlord),
            "full_name": "Lorna Landlord",
            "email": body["landlords"][0]["email"],
            "is_primary": True,
            "membership_status": "active",
        }
    ]
    assert body["landlords"][0]["email"].endswith("@example.test")
    rows = await audit_rows(migrator_engine, staff["agency"])
    actions = {(r["action"], r["target_id"]) for r in rows}
    assert {("property.create", body["id"]), ("property.landlord_add", body["id"])} <= actions
    add = next(r for r in rows if r["action"] == "property.landlord_add")
    assert add["metadata"] == {"landlord_user_id": str(landlord), "invited": False}


async def test_create_with_invited_landlord(
    client: AsyncClient, staff: dict[str, Any], idp: FakeIdentityProvider
) -> None:
    r = await client.post(
        "/api/v1/properties",
        headers=staff["h"],
        json=_body({"invite": {"email": "New.Owner@Example.com", "full_name": "New Owner"}}),
    )
    assert r.status_code == 201, r.text
    landlord = r.json()["landlords"][0]
    assert landlord["membership_status"] == "pending" and landlord["full_name"] == "New Owner"
    assert "new.owner@example.com" in idp.users


async def test_an_invited_landlord_with_an_account_gets_the_platform_email(
    client: AsyncClient,
    staff: dict[str, Any],
    idp: FakeIdentityProvider,
    outbox: FakeEmailSender,
    migrator_engine: AsyncEngine,
) -> None:
    """Spec 12, D19: a person who has signed in before is invited with no provider call and
    is emailed by the platform after the property is saved; so is a landlord added later."""
    first, second = (f"owner-{uuid4().hex[:10]}@example.com" for _ in range(2))
    for email in (first, second):
        await set_last_login(migrator_engine, await create_user(migrator_engine, email=email))
    r = await client.post(
        "/api/v1/properties",
        headers=staff["h"],
        json=_body({"invite": {"email": first, "full_name": "Known Owner"}}),
    )
    assert r.status_code == 201, r.text
    assert r.json()["landlords"][0]["membership_status"] == "pending"
    assert [e.to for e in outbox.of_type("access.invite")] == [first]
    added = await client.post(
        f"/api/v1/properties/{r.json()['id']}/landlords",
        headers=staff["h"],
        json={"invite": {"email": second, "full_name": "Joint Owner"}},
    )
    assert added.status_code == 201, added.text
    assert [e.to for e in outbox.of_type("access.invite")] == [first, second]
    assert idp.users == {} and idp.invites_resent == []


@pytest.mark.parametrize("who", ["tenant_member", "other_agency_landlord", "unknown"])
async def test_initial_landlord_must_be_a_landlord_of_this_agency(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine, who: str
) -> None:
    if who == "tenant_member":
        user = await create_user(migrator_engine)
        await create_membership(migrator_engine, staff["agency"], user, "tenant")
    elif who == "other_agency_landlord":
        user = await _landlord_member(migrator_engine, await create_agency(migrator_engine))
    else:
        user = uuid4()
    r = await client.post(
        "/api/v1/properties", headers=staff["h"], json=_body({"user_id": str(user)})
    )
    assert r.status_code == 400
    assert (await client.get("/api/v1/properties")).json()["items"] == []


@pytest.mark.parametrize(
    "overrides",
    [
        {"landlord": {}},
        {"landlord": {"user_id": str(uuid4()), "invite": {"email": "a@b.test", "full_name": "A"}}},
        {"bedrooms": 21},
        {"bathrooms": -1},
        {"postcode": "NOT A POSTCODE"},
        {"jurisdiction": "france"},
        {"property_type": "castle"},
        {"address_line1": ""},
        {"reference": "x" * 51},
    ],
)
async def test_create_validation(
    client: AsyncClient, staff: dict[str, Any], overrides: dict[str, Any]
) -> None:
    body = {**_body({"user_id": str(uuid4())}), **overrides}
    r = await client.post("/api/v1/properties", headers=staff["h"], json=body)
    assert r.status_code == 422, r.text


async def test_list_search_filters_and_paging(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    agency = staff["agency"]
    occupied = await create_property(
        migrator_engine, agency, address_line1="1 Harbour Way", postcode="E14 9AA"
    )
    await create_property(migrator_engine, agency, address_line1="2 Mill Lane", reference="MILL-7")
    await create_property(migrator_engine, agency, address_line1="3 Old Road", archived=True)
    tenancy = await create_tenancy(
        migrator_engine,
        agency,
        occupied,
        status="active",
        start_date=date.today() - timedelta(days=10),
        rent_pence=185000,
    )
    tenant = await create_user(migrator_engine, full_name="Tia Tenant")
    await create_membership(migrator_engine, agency, tenant, "tenant")
    await add_tenancy_tenant(migrator_engine, agency, tenancy, user_id=tenant, is_lead=True)

    items = (await client.get("/api/v1/properties")).json()["items"]
    assert {i["address_line1"] for i in items} == {"1 Harbour Way", "2 Mill Lane"}
    harbour = next(i for i in items if i["address_line1"] == "1 Harbour Way")
    assert harbour["occupancy"] == "occupied"
    assert (harbour["rent_pence"], harbour["rent_frequency"]) == (185000, "monthly")
    assert harbour["lead_tenant_name"] == "Tia Tenant"

    async def addresses(query: str) -> set[str]:
        r = await client.get(f"/api/v1/properties?{query}")
        assert r.status_code == 200, r.text
        return {i["address_line1"] for i in r.json()["items"]}

    assert await addresses("q=harbour") == {"1 Harbour Way"}
    assert await addresses("q=e14%209a") == {"1 Harbour Way"}
    assert await addresses("q=mill-7") == {"2 Mill Lane"}
    assert await addresses("q=%25") == set()  # % is matched literally
    assert await addresses("occupancy=occupied") == {"1 Harbour Way"}
    assert await addresses("occupancy=vacant") == {"2 Mill Lane"}
    assert await addresses("archived=true") == {"3 Old Road"}

    first = (await client.get("/api/v1/properties?limit=1")).json()
    assert len(first["items"]) == 1 and first["next_cursor"]
    second = (await client.get(f"/api/v1/properties?limit=1&cursor={first['next_cursor']}")).json()
    assert len(second["items"]) == 1 and second["next_cursor"] is None
    assert first["items"][0]["id"] != second["items"][0]["id"]
    assert (await client.get("/api/v1/properties?cursor=bogus")).status_code == 400
    assert (await client.get("/api/v1/properties?occupancy=full")).status_code == 422


async def test_detail_shows_current_tenancy_and_erased_lead(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    agency = staff["agency"]
    prop = await create_property(migrator_engine, agency)
    landlord = await _landlord_member(migrator_engine, agency)
    await create_landlord_link(migrator_engine, agency, prop, landlord)
    start = date.today() - timedelta(days=5)
    tenancy = await create_tenancy(migrator_engine, agency, prop, status="active", start_date=start)
    tenant = await create_user(migrator_engine, full_name="Gone Person")
    await add_tenancy_tenant(migrator_engine, agency, tenancy, user_id=tenant, is_lead=True)
    await set_user_erased(migrator_engine, tenant)
    await set_user_erased(migrator_engine, landlord)

    body = (await client.get(f"/api/v1/properties/{prop}")).json()
    assert body["occupancy"] == "occupied" and body["let_from"] is None
    assert body["current_tenancy"] == {
        "id": str(tenancy),
        "status": "active",
        "start_date": start.isoformat(),
        "end_date": None,
        "rent_pence": 185000,
        "rent_frequency": "monthly",
        "lead_tenant_name": "Erased person",
        "ended_on": None,
    }
    assert body["landlords"][0]["full_name"] == "Erased person"
    assert body["landlords"][0]["email"] is None


async def test_future_tenancy_does_not_make_property_occupied(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    prop = await create_property(migrator_engine, staff["agency"])
    await create_tenancy(
        migrator_engine,
        staff["agency"],
        prop,
        status="active",
        start_date=date.today() + timedelta(days=20),
    )
    body = (await client.get(f"/api/v1/properties/{prop}")).json()
    assert body["occupancy"] == "vacant" and body["current_tenancy"]["status"] == "active"
    # Vacant today, and let from a known day: on the detail and in the list.
    [row] = (await client.get("/api/v1/properties")).json()["items"]
    assert body["let_from"] == row["let_from"] == body["current_tenancy"]["start_date"]


async def test_patch_updates_only_sent_fields(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    prop = await create_property(migrator_engine, staff["agency"], reference="OLD")
    r = await client.patch(
        f"/api/v1/properties/{prop}",
        headers=staff["h"],
        json={"postcode": "sw1a1aa", "bedrooms": 3, "reference": None},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["postcode"], body["bedrooms"], body["reference"]) == ("SW1A 1AA", 3, None)
    assert body["town"] == "London"
    update = (await audit_rows(migrator_engine, staff["agency"], "property.update"))[-1]
    assert update["metadata"] == {"fields": ["bedrooms", "postcode", "reference"]}

    for bad in ({"town": None}, {"bedrooms": 30}, {"postcode": "12345"}):
        assert (
            await client.patch(f"/api/v1/properties/{prop}", headers=staff["h"], json=bad)
        ).status_code == 422


async def test_archive_rules(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    agency = staff["agency"]
    for status in ("draft", "active"):
        prop = await create_property(migrator_engine, agency)
        await create_tenancy(migrator_engine, agency, prop, status=status)
        r = await client.post(f"/api/v1/properties/{prop}/archive", headers=staff["h"])
        assert r.status_code == 409, status

    prop = await create_property(migrator_engine, agency)
    await create_tenancy(migrator_engine, agency, prop, status="ended")
    r = await client.post(f"/api/v1/properties/{prop}/archive", headers=staff["h"])
    assert r.status_code == 200 and r.json()["archived_at"] is not None
    again = await client.post(f"/api/v1/properties/{prop}/archive", headers=staff["h"])
    assert again.status_code == 409
    patch = await client.patch(f"/api/v1/properties/{prop}", headers=staff["h"], json={"town": "X"})
    assert patch.status_code == 409
    assert await audit_rows(migrator_engine, agency, "property.archive")


async def test_landlord_sees_only_own_properties(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    me = await login_with_role(client, cognito, idp, migrator_engine, "landlord")
    agency = me["agency"]
    mine, theirs = (
        await create_property(migrator_engine, agency),
        await create_property(migrator_engine, agency),
    )
    co_landlord = await _landlord_member(migrator_engine, agency)
    await create_landlord_link(migrator_engine, agency, mine, me["user"])
    await create_landlord_link(migrator_engine, agency, mine, co_landlord, is_primary=False)
    await create_landlord_link(migrator_engine, agency, theirs, co_landlord)

    items = (await client.get("/api/v1/properties")).json()["items"]
    assert [i["id"] for i in items] == [str(mine)]
    detail = (await client.get(f"/api/v1/properties/{mine}")).json()
    assert detail["can_manage"] is False and detail["can_set_approval"] is True
    assert {lo["email"] for lo in detail["landlords"]} == {None}  # no co-landlord emails
    assert (await client.get(f"/api/v1/properties/{theirs}")).status_code == 404
    assert (await client.get(f"/api/v1/properties/{uuid4()}")).status_code == 404
    r = await client.post(
        f"/api/v1/properties/{mine}/archive", headers={"X-CSRF-Token": me["csrf"]}
    )
    assert r.status_code == 403  # archiving stays with the agency (properties.manage)
    denied = await audit_rows(migrator_engine, agency, "permission.properties.manage")
    assert denied and denied[-1]["outcome"] == "denied"


@pytest.mark.parametrize("role", ["tenant", "applicant"])
async def test_tenant_and_applicant_cannot_view_properties(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    role: str,
) -> None:
    me = await login_with_role(client, cognito, idp, migrator_engine, role)
    prop = await create_property(migrator_engine, me["agency"])
    assert (await client.get("/api/v1/properties")).status_code == 403
    assert (await client.get(f"/api/v1/properties/{prop}")).status_code == 403
    denied = await audit_rows(migrator_engine, me["agency"], "permission.properties.view")
    assert len(denied) == 2 and {d["outcome"] for d in denied} == {"denied"}


async def test_other_agency_property_is_not_found_and_unchanged(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    other = await create_agency(migrator_engine)
    prop = await create_property(migrator_engine, other)
    landlord = await _landlord_member(migrator_engine, other)
    await create_landlord_link(migrator_engine, other, prop, landlord)
    h = staff["h"]
    calls = [
        client.get(f"/api/v1/properties/{prop}"),
        client.patch(f"/api/v1/properties/{prop}", headers=h, json={"town": "Hacked"}),
        client.post(f"/api/v1/properties/{prop}/archive", headers=h),
        client.post(
            f"/api/v1/properties/{prop}/landlords", headers=h, json={"user_id": str(landlord)}
        ),
        client.delete(f"/api/v1/properties/{prop}/landlords/{landlord}", headers=h),
        client.put(f"/api/v1/properties/{prop}/landlords/{landlord}/primary", headers=h),
    ]
    for call in calls:
        assert (await call).status_code == 404
    assert prop not in {i["id"] for i in (await client.get("/api/v1/properties")).json()["items"]}
    async with migrator_engine.connect() as conn:
        town, archived = (
            await conn.execute(
                text("SELECT town, archived_at FROM properties WHERE id = :p"), {"p": prop}
            )
        ).one()
    assert (town, archived) == ("London", None)


async def test_bearer_staff_lists_and_creates(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    staff = await bearer_for_role(issuer, idp, migrator_engine, "agency_admin")
    landlord = await _landlord_member(migrator_engine, staff["agency"])
    r = await client.post(
        "/api/v1/properties", headers=staff["headers"], json=_body({"user_id": str(landlord)})
    )
    assert r.status_code == 201, r.text  # bearer requests need no CSRF token
    listed = await client.get("/api/v1/properties", headers=staff["headers"])
    assert [i["id"] for i in listed.json()["items"]] == [r.json()["id"]]


async def test_bearer_landlord_resolver_and_denial(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    agency = await create_agency(migrator_engine)
    a = await bearer_for_role(issuer, idp, migrator_engine, "landlord", agency_id=agency)
    b = await bearer_for_role(issuer, idp, migrator_engine, "landlord", agency_id=agency)
    prop_a = await create_property(migrator_engine, agency)
    prop_b = await create_property(migrator_engine, agency)
    await create_landlord_link(migrator_engine, agency, prop_a, a["user"])
    await create_landlord_link(migrator_engine, agency, prop_b, b["user"])
    assert (
        await client.get(f"/api/v1/properties/{prop_b}", headers=a["headers"])
    ).status_code == 404
    assert (
        await client.get(f"/api/v1/properties/{prop_a}", headers=a["headers"])
    ).status_code == 200
    existing = await _landlord_member(migrator_engine, agency)
    r = await client.post(
        "/api/v1/properties", headers=a["headers"], json=_body({"user_id": str(existing)})
    )
    assert r.status_code == 422  # a landlord adds properties only as their own landlord
    assert r.json()["errors"][0]["loc"] == ["body", "landlord"]


async def test_csrf_required_for_cookie_writes(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    prop = await create_property(migrator_engine, staff["agency"])
    r = await client.patch(f"/api/v1/properties/{prop}", json={"town": "X"})
    assert r.status_code == 403 and r.json()["type"] == "csrf-failed"
