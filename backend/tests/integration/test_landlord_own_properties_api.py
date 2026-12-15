"""A landlord in an agency adds and edits their own properties (spec 2026-12-15)."""

from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import bearer_for_role, login_with_role
from tests.factories import (
    audit_rows,
    create_landlord_link,
    create_membership,
    create_property,
    create_user,
)
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito, FakeIssuer

pytestmark = pytest.mark.integration


def _body(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "address_line1": "7 Mill Lane",
        "town": "York",
        "postcode": "yo1 7aa",
        "jurisdiction": "england",
        "property_type": "house",
        "bedrooms": 3,
        "bathrooms": 1,
        "furnishing": "unfurnished",
    }
    body.update(overrides)
    return body


@pytest.fixture
async def landlord(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> dict[str, Any]:
    me = await login_with_role(client, cognito, idp, migrator_engine, "landlord")
    me["h"] = {"X-CSRF-Token": me["csrf"]}
    return me


async def _property_ids(engine: AsyncEngine, agency: UUID) -> set[UUID]:
    async with engine.connect() as conn:
        rows = await conn.execute(
            text("SELECT id FROM properties WHERE agency_id = :a"), {"a": agency}
        )
        return {r[0] for r in rows}


async def _town(engine: AsyncEngine, property_id: UUID) -> str:
    async with engine.connect() as conn:
        town: str = (
            await conn.execute(
                text("SELECT town FROM properties WHERE id = :p"), {"p": property_id}
            )
        ).scalar_one()
    return town


async def test_landlord_adds_a_property_and_becomes_its_primary_landlord(
    client: AsyncClient, landlord: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    r = await client.post("/api/v1/properties", headers=landlord["h"], json=_body())
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["postcode"] == "YO1 7AA" and body["approval_authority"] == "landlord"
    assert [(lo["user_id"], lo["is_primary"], lo["email"]) for lo in body["landlords"]] == [
        (str(landlord["user"]), True, None)
    ]
    assert body["landlords"][0]["membership_status"] == "active"
    assert body["can_manage"] is False and body["can_set_approval"] is True
    listed = (await client.get("/api/v1/properties")).json()["items"]
    assert [i["id"] for i in listed] == [body["id"]]
    rows = [
        (a["action"], a["outcome"], a["metadata"], a["actor_user_id"])
        for a in await audit_rows(migrator_engine, landlord["agency"])
        if a["target_id"] == body["id"]
    ]
    assert rows == [
        ("property.create", "allowed", {"approval_authority": "landlord"}, landlord["user"]),
        (
            "property.landlord_add",
            "allowed",
            {"landlord_user_id": str(landlord["user"]), "invited": False},
            landlord["user"],
        ),
    ]


async def test_landlord_may_send_an_explicit_null_landlord_and_landlord_authority(
    client: AsyncClient, landlord: dict[str, Any]
) -> None:
    r = await client.post(
        "/api/v1/properties",
        headers=landlord["h"],
        json=_body(landlord=None, approval_authority="landlord"),
    )
    assert r.status_code == 201, r.text


@pytest.mark.parametrize(
    "landlord_field",
    [
        "existing",
        {"invite": {"email": "someone-else@example.com", "full_name": "Someone Else"}},
    ],
)
async def test_landlord_cannot_name_another_landlord(
    client: AsyncClient,
    landlord: dict[str, Any],
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    landlord_field: Any,
) -> None:
    if landlord_field == "existing":
        other = await create_user(migrator_engine)
        await create_membership(migrator_engine, landlord["agency"], other, "landlord")
        landlord_field = {"user_id": str(other)}
    invited_before = dict(idp.users)
    r = await client.post(
        "/api/v1/properties", headers=landlord["h"], json=_body(landlord=landlord_field)
    )
    assert r.status_code == 422, r.text
    assert r.json()["errors"] == [
        {"loc": ["body", "landlord"], "msg": "You are the landlord of properties you add"}
    ]
    assert await _property_ids(migrator_engine, landlord["agency"]) == set()
    assert idp.users == invited_before  # no invite was sent


async def test_landlord_cannot_hand_decisions_to_the_agency(
    client: AsyncClient, landlord: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    r = await client.post(
        "/api/v1/properties", headers=landlord["h"], json=_body(approval_authority="agency")
    )
    assert r.status_code == 422, r.text
    assert r.json()["errors"] == [
        {
            "loc": ["body", "approval_authority"],
            "msg": "Properties you add start with you deciding applications",
        }
    ]
    assert await _property_ids(migrator_engine, landlord["agency"]) == set()


async def test_landlord_edits_own_property_and_gets_404_on_another_landlords(
    client: AsyncClient, landlord: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    agency = landlord["agency"]
    mine, theirs = (
        await create_property(migrator_engine, agency),
        await create_property(migrator_engine, agency),
    )
    other = await create_user(migrator_engine)
    await create_membership(migrator_engine, agency, other, "landlord")
    await create_landlord_link(migrator_engine, agency, mine, landlord["user"])
    await create_landlord_link(migrator_engine, agency, theirs, other)

    r = await client.patch(
        f"/api/v1/properties/{mine}", headers=landlord["h"], json={"town": "Leeds"}
    )
    assert r.status_code == 200, r.text
    assert r.json()["town"] == "Leeds"
    updated = await audit_rows(migrator_engine, agency, "property.update")
    assert [(u["outcome"], u["target_id"]) for u in updated] == [("allowed", str(mine))]

    for target in (theirs, uuid4()):
        r = await client.patch(
            f"/api/v1/properties/{target}", headers=landlord["h"], json={"town": "Hacked"}
        )
        assert r.status_code == 404 and r.json()["type"] == "not-found"
    assert await _town(migrator_engine, theirs) == "London"
    denied = [
        (d["target_id"], d["metadata"])
        for d in await audit_rows(migrator_engine, agency, "property.update")
        if d["outcome"] == "denied"
    ]
    assert denied[0] == (str(theirs), {"reason": "not_landlord"}) and len(denied) == 2


async def test_landlord_cannot_archive_or_change_landlords_of_own_property(
    client: AsyncClient, landlord: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    """These stay with the agency: 403 with a denied audit row, nothing changes. The approval
    setting stays with the landlord."""
    agency = landlord["agency"]
    prop = await create_property(migrator_engine, agency, approval_authority="landlord")
    co = await create_user(migrator_engine)
    await create_membership(migrator_engine, agency, co, "landlord")
    await create_landlord_link(migrator_engine, agency, prop, landlord["user"])
    await create_landlord_link(migrator_engine, agency, prop, co, is_primary=False)
    base = f"/api/v1/properties/{prop}"
    h = landlord["h"]
    refused = [
        await client.post(f"{base}/archive", headers=h),
        await client.post(f"{base}/landlords", headers=h, json={"user_id": str(co)}),
        await client.delete(f"{base}/landlords/{co}", headers=h),
        await client.put(f"{base}/landlords/{co}/primary", headers=h),
    ]
    assert [(r.status_code, r.json()["type"]) for r in refused] == [(403, "forbidden")] * 4
    denied = await audit_rows(migrator_engine, agency, "permission.properties.manage")
    assert len(denied) == 4 and {d["outcome"] for d in denied} == {"denied"}
    detail = (await client.get(base)).json()
    assert detail["archived_at"] is None
    assert [(lo["user_id"], lo["is_primary"]) for lo in detail["landlords"]] == [
        (str(landlord["user"]), True),
        (str(co), False),
    ]
    r = await client.put(
        f"{base}/approval-authority", headers=h, json={"approval_authority": "agency"}
    )
    assert r.status_code == 200 and r.json()["approval_authority"] == "agency"


async def test_agency_staff_see_and_edit_a_property_a_landlord_added(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    landlord = await bearer_for_role(issuer, idp, migrator_engine, "landlord")
    agency = landlord["agency"]
    r = await client.post("/api/v1/properties", headers=landlord["headers"], json=_body())
    assert r.status_code == 201, r.text  # bearer requests need no CSRF token
    prop = r.json()["id"]
    for role in ("agency_admin", "agency_staff"):
        staff = await bearer_for_role(issuer, idp, migrator_engine, role, agency)
        listed = await client.get("/api/v1/properties", headers=staff["headers"])
        assert prop in {i["id"] for i in listed.json()["items"]}
        detail = await client.get(f"/api/v1/properties/{prop}", headers=staff["headers"])
        assert detail.json()["can_manage"] is True
        assert detail.json()["landlords"][0]["user_id"] == str(landlord["user"])
        r = await client.patch(
            f"/api/v1/properties/{prop}", headers=staff["headers"], json={"bedrooms": 4}
        )
        assert r.status_code == 200 and r.json()["bedrooms"] == 4
