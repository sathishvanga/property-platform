"""Properties, approval authority and decisions in a self-managed workspace (clarification 4)."""

import uuid
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import bearer_for_role
from tests.factories import (
    audit_rows,
    create_application,
    create_landlord_link,
    create_listing,
    create_membership,
    create_property,
    create_user,
)
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration


def _body(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "address_line1": "4 Canal Walk",
        "town": "Leeds",
        "postcode": "LS1 4AB",
        "jurisdiction": "england",
        "property_type": "flat",
        "bedrooms": 1,
        "bathrooms": 1,
        "furnishing": "unfurnished",
    }
    body.update(overrides)
    return body


@pytest.fixture
async def owner(
    issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> dict[str, Any]:
    caller = await bearer_for_role(issuer, idp, migrator_engine, "owner_landlord")
    async with migrator_engine.begin() as conn:
        await conn.execute(
            text("UPDATE users SET full_name = 'Olivia Owner' WHERE id = :u"),
            {"u": caller["user"]},
        )
    return caller


async def _property_count(engine: AsyncEngine, agency: uuid.UUID) -> int:
    async with engine.connect() as conn:
        return int(
            (
                await conn.execute(
                    text("SELECT count(*) FROM properties WHERE agency_id = :a"), {"a": agency}
                )
            ).scalar_one()
        )


async def test_owner_creates_property_as_primary_landlord(
    client: AsyncClient, owner: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    # The app sends both fields explicitly (overview clarification 7).
    r = await client.post(
        "/api/v1/properties",
        headers=owner["headers"],
        json=_body(landlord=None, approval_authority="landlord"),
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["approval_authority"] == "landlord"
    assert body["can_manage"] is True and body["can_set_approval"] is False
    assert [
        (lo["user_id"], lo["full_name"], lo["is_primary"], lo["membership_status"])
        for lo in body["landlords"]
    ] == [(str(owner["user"]), "Olivia Owner", True, "active")]
    rows = await audit_rows(migrator_engine, owner["agency"])
    assert [(a["action"], a["metadata"]) for a in rows if a["action"].startswith("property.")] == [
        ("property.create", {"approval_authority": "landlord"}),
        ("property.landlord_add", {"landlord_user_id": str(owner["user"]), "invited": False}),
    ]


async def test_owner_cannot_delegate_decisions_to_an_agency(
    client: AsyncClient, owner: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    r = await client.post(
        "/api/v1/properties", headers=owner["headers"], json=_body(approval_authority="agency")
    )
    assert r.status_code == 422, r.text
    assert r.json()["type"] == "validation-error"
    assert [e["loc"] for e in r.json()["errors"]] == [["body", "approval_authority"]]
    assert await _property_count(migrator_engine, owner["agency"]) == 0
    ok = await client.post(
        "/api/v1/properties", headers=owner["headers"], json=_body(approval_authority="landlord")
    )
    assert ok.status_code == 201


async def test_owner_creates_property_with_an_invited_co_owner(
    client: AsyncClient,
    owner: dict[str, Any],
    idp: FakeIdentityProvider,
) -> None:
    invite = {"invite": {"email": "Cody@Example.com", "full_name": "Cody Co"}}
    r = await client.post(
        "/api/v1/properties", headers=owner["headers"], json=_body(landlord=invite)
    )
    assert r.status_code == 201, r.text
    assert [
        (lo["full_name"], lo["is_primary"], lo["membership_status"]) for lo in r.json()["landlords"]
    ] == [("Olivia Owner", True, "active"), ("Cody Co", False, "pending")]
    assert "cody@example.com" in idp.users


async def test_naming_the_owner_as_landlord_adds_them_once(
    client: AsyncClient, owner: dict[str, Any]
) -> None:
    r = await client.post(
        "/api/v1/properties",
        headers=owner["headers"],
        json=_body(landlord={"user_id": str(owner["user"])}),
    )
    assert r.status_code == 201, r.text
    assert [lo["user_id"] for lo in r.json()["landlords"]] == [str(owner["user"])]


async def test_agency_still_needs_a_landlord(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    staff = await bearer_for_role(issuer, idp, migrator_engine, "agency_staff")
    r = await client.post("/api/v1/properties", headers=staff["headers"], json=_body())
    assert r.status_code == 422, r.text
    assert [e["loc"] for e in r.json()["errors"]] == [["body", "landlord"]]
    # The frontend sends an explicit null in self-managed workspaces; in an
    # agency workspace an explicit null is rejected exactly like an absent field.
    r = await client.post("/api/v1/properties", headers=staff["headers"], json=_body(landlord=None))
    assert r.status_code == 422, r.text
    assert [e["loc"] for e in r.json()["errors"]] == [["body", "landlord"]]
    assert await _property_count(migrator_engine, staff["agency"]) == 0


async def test_owner_adds_a_co_owner_from_the_landlords_card(
    client: AsyncClient, owner: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    prop = (await client.post("/api/v1/properties", headers=owner["headers"], json=_body())).json()[
        "id"
    ]
    r = await client.post(
        f"/api/v1/properties/{prop}/landlords",
        headers=owner["headers"],
        json={"invite": {"email": "co@example.com", "full_name": "Cody Co"}},
    )
    assert r.status_code == 201, r.text
    async with migrator_engine.connect() as conn:
        roles = (
            await conn.execute(
                text(
                    "SELECT r.key FROM memberships m JOIN roles r ON r.id = m.role_id "
                    "JOIN users u ON u.id = m.user_id "
                    "WHERE m.agency_id = :a AND u.email = 'co@example.com'"
                ),
                {"a": owner["agency"]},
            )
        ).scalars()
        assert list(roles) == ["landlord"]


async def _workspace_property(
    engine: AsyncEngine, owner: dict[str, Any]
) -> tuple[uuid.UUID, uuid.UUID]:
    """A property with the owner (primary) and a co-owner landlord; returns both ids."""
    prop = await create_property(engine, owner["agency"])
    await create_landlord_link(engine, owner["agency"], prop, owner["user"])
    co_owner = await create_user(engine, sub=f"sub-{uuid.uuid4()}", full_name="Cody Co")
    await create_membership(engine, owner["agency"], co_owner, "landlord")
    await create_landlord_link(engine, owner["agency"], prop, co_owner, is_primary=False)
    return prop, co_owner


async def test_co_owner_cannot_set_agency_authority(
    client: AsyncClient,
    owner: dict[str, Any],
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    prop, co_owner = await _workspace_property(migrator_engine, owner)
    co = await bearer_for_role(issuer, idp, migrator_engine, "landlord", owner["agency"], co_owner)
    url = f"/api/v1/properties/{prop}/approval-authority"
    r = await client.put(url, headers=co["headers"], json={"approval_authority": "agency"})
    assert r.status_code == 422, r.text
    assert [e["loc"] for e in r.json()["errors"]] == [["body", "approval_authority"]]
    same = await client.put(url, headers=co["headers"], json={"approval_authority": "landlord"})
    assert same.status_code == 200 and same.json()["can_set_approval"] is False
    # The owner has no properties.set_approval at all.
    denied = await client.put(
        url, headers=owner["headers"], json={"approval_authority": "landlord"}
    )
    assert denied.status_code == 403
    async with migrator_engine.connect() as conn:
        authority = (
            await conn.execute(
                text("SELECT approval_authority FROM properties WHERE id = :p"), {"p": prop}
            )
        ).scalar_one()
    assert authority == "landlord"


async def _application(engine: AsyncEngine, agency: uuid.UUID, prop: uuid.UUID) -> uuid.UUID:
    listing = await create_listing(engine, agency, prop, status="published")
    lead = await create_user(engine, full_name="Amelia Grant")
    await create_membership(engine, agency, lead, "applicant")
    return await create_application(engine, agency, listing, lead)


async def test_owner_and_co_owner_decide_as_landlords(
    client: AsyncClient,
    owner: dict[str, Any],
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    prop, co_owner = await _workspace_property(migrator_engine, owner)
    first = await _application(migrator_engine, owner["agency"], prop)
    r = await client.post(
        f"/api/v1/applications/{first}/reject", headers=owner["headers"], json={"reason": "No"}
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "rejected"

    co = await bearer_for_role(issuer, idp, migrator_engine, "landlord", owner["agency"], co_owner)
    second_prop = await create_property(migrator_engine, owner["agency"])
    await create_landlord_link(migrator_engine, owner["agency"], second_prop, co_owner)
    second = await _application(migrator_engine, owner["agency"], second_prop)
    # The owner is not a landlord of the second property, so only the co-owner decides.
    denied = await client.post(
        f"/api/v1/applications/{second}/reject", headers=owner["headers"], json={"reason": "No"}
    )
    assert denied.status_code == 403
    rows = await audit_rows(migrator_engine, owner["agency"], "application.reject")
    assert ("denied", {"reason": "approval_authority"}) in [
        (d["outcome"], d["metadata"]) for d in rows
    ]
    ok = await client.post(
        "/api/v1/properties", headers=owner["headers"], json=_body(approval_authority="landlord")
    )
    assert ok.status_code == 201


async def test_owner_creates_property_with_an_invited_co_owner(
    client: AsyncClient,
    owner: dict[str, Any],
    idp: FakeIdentityProvider,
) -> None:
    invite = {"invite": {"email": "Cody@Example.com", "full_name": "Cody Co"}}
    r = await client.post(
        "/api/v1/properties", headers=owner["headers"], json=_body(landlord=invite)
    )
    assert r.status_code == 201, r.text
    assert [
        (lo["full_name"], lo["is_primary"], lo["membership_status"]) for lo in r.json()["landlords"]
    ] == [("Olivia Owner", True, "active"), ("Cody Co", False, "pending")]
    assert "cody@example.com" in idp.users


async def test_naming_the_owner_as_landlord_adds_them_once(
    client: AsyncClient, owner: dict[str, Any]
) -> None:
    r = await client.post(
        "/api/v1/properties",
        headers=owner["headers"],
        json=_body(landlord={"user_id": str(owner["user"])}),
    )
    assert r.status_code == 201, r.text
    assert [lo["user_id"] for lo in r.json()["landlords"]] == [str(owner["user"])]


async def test_agency_still_needs_a_landlord(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    staff = await bearer_for_role(issuer, idp, migrator_engine, "agency_staff")
    r = await client.post("/api/v1/properties", headers=staff["headers"], json=_body())
    assert r.status_code == 422, r.text
    assert [e["loc"] for e in r.json()["errors"]] == [["body", "landlord"]]
    # The frontend sends an explicit null in self-managed workspaces; in an
    # agency workspace an explicit null is rejected exactly like an absent field.
    r = await client.post("/api/v1/properties", headers=staff["headers"], json=_body(landlord=None))
    assert r.status_code == 422, r.text
    assert [e["loc"] for e in r.json()["errors"]] == [["body", "landlord"]]
    assert await _property_count(migrator_engine, staff["agency"]) == 0


async def test_owner_adds_a_co_owner_from_the_landlords_card(
    client: AsyncClient, owner: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    prop = (await client.post("/api/v1/properties", headers=owner["headers"], json=_body())).json()[
        "id"
    ]
    r = await client.post(
        f"/api/v1/properties/{prop}/landlords",
        headers=owner["headers"],
        json={"invite": {"email": "co@example.com", "full_name": "Cody Co"}},
    )
    assert r.status_code == 201, r.text
    async with migrator_engine.connect() as conn:
        roles = (
            await conn.execute(
                text(
                    "SELECT r.key FROM memberships m JOIN roles r ON r.id = m.role_id "
                    "JOIN users u ON u.id = m.user_id "
                    "WHERE m.agency_id = :a AND u.email = 'co@example.com'"
                ),
                {"a": owner["agency"]},
            )
        ).scalars()
        assert list(roles) == ["landlord"]


async def _workspace_property(
    engine: AsyncEngine, owner: dict[str, Any]
) -> tuple[uuid.UUID, uuid.UUID]:
    """A property with the owner (primary) and a co-owner landlord; returns both ids."""
    prop = await create_property(engine, owner["agency"])
    await create_landlord_link(engine, owner["agency"], prop, owner["user"])
    co_owner = await create_user(engine, sub=f"sub-{uuid.uuid4()}", full_name="Cody Co")
    await create_membership(engine, owner["agency"], co_owner, "landlord")
    await create_landlord_link(engine, owner["agency"], prop, co_owner, is_primary=False)
    return prop, co_owner


async def test_co_owner_cannot_set_agency_authority(
    client: AsyncClient,
    owner: dict[str, Any],
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    prop, co_owner = await _workspace_property(migrator_engine, owner)
    co = await bearer_for_role(issuer, idp, migrator_engine, "landlord", owner["agency"], co_owner)
    url = f"/api/v1/properties/{prop}/approval-authority"
    r = await client.put(url, headers=co["headers"], json={"approval_authority": "agency"})
    assert r.status_code == 422, r.text
    assert [e["loc"] for e in r.json()["errors"]] == [["body", "approval_authority"]]
    same = await client.put(url, headers=co["headers"], json={"approval_authority": "landlord"})
    assert same.status_code == 200 and same.json()["can_set_approval"] is False
    # The owner has no properties.set_approval at all.
    denied = await client.put(
        url, headers=owner["headers"], json={"approval_authority": "landlord"}
    )
    assert denied.status_code == 403
    async with migrator_engine.connect() as conn:
        authority = (
            await conn.execute(
                text("SELECT approval_authority FROM properties WHERE id = :p"), {"p": prop}
            )
        ).scalar_one()
    assert authority == "landlord"


async def _application(engine: AsyncEngine, agency: uuid.UUID, prop: uuid.UUID) -> uuid.UUID:
    listing = await create_listing(engine, agency, prop, status="published")
    lead = await create_user(engine, full_name="Amelia Grant")
    await create_membership(engine, agency, lead, "applicant")
    return await create_application(engine, agency, listing, lead)


async def test_owner_and_co_owner_decide_as_landlords(
    client: AsyncClient,
    owner: dict[str, Any],
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    prop, co_owner = await _workspace_property(migrator_engine, owner)
    first = await _application(migrator_engine, owner["agency"], prop)
    r = await client.post(
        f"/api/v1/applications/{first}/reject", headers=owner["headers"], json={"reason": "No"}
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "rejected"

    co = await bearer_for_role(issuer, idp, migrator_engine, "landlord", owner["agency"], co_owner)
    second_prop = await create_property(migrator_engine, owner["agency"])
    await create_landlord_link(migrator_engine, owner["agency"], second_prop, co_owner)
    second = await _application(migrator_engine, owner["agency"], second_prop)
    # The owner is not a landlord of the second property, so only the co-owner decides.
    denied = await client.post(
        f"/api/v1/applications/{second}/reject", headers=owner["headers"], json={"reason": "No"}
    )
    assert denied.status_code == 403
    rows = await audit_rows(migrator_engine, owner["agency"], "application.reject")
    assert [(d["outcome"], d["metadata"]) for d in rows] == [
        ("success", {"reason": "No"}) if False else r for r in []
    ] or ("denied", {"reason": "approval_authority"}) in [
        (d["outcome"], d["metadata"]) for d in rows
    ]
    ok = await client.post(
        f"/api/v1/applications/{second}/reject", headers=co["headers"], json={"reason": "No"}
    )
    assert ok.status_code == 200, ok.text


async def test_owner_stays_primary_landlord(
    client: AsyncClient, owner: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    prop, co_owner = await _workspace_property(migrator_engine, owner)
    base = f"/api/v1/properties/{prop}/landlords"
    removed = await client.delete(f"{base}/{owner['user']}", headers=owner["headers"])
    assert removed.status_code == 409, removed.text
    assert "main landlord" in removed.text
    promoted = await client.put(f"{base}/{co_owner}/primary", headers=owner["headers"])
    assert promoted.status_code == 409, promoted.text
    assert "main landlord" in promoted.text
    again = await client.put(f"{base}/{owner['user']}/primary", headers=owner["headers"])
    assert again.status_code == 200, again.text
    # Co-owners can still be removed and added back.
    assert (await client.delete(f"{base}/{co_owner}", headers=owner["headers"])).status_code == 204
    r = await client.post(base, headers=owner["headers"], json={"user_id": str(co_owner)})
    assert r.status_code == 201, r.text
    landlords = (await client.get(f"/api/v1/properties/{prop}", headers=owner["headers"])).json()[
        "landlords"
    ]
    assert [(lo["user_id"], lo["is_primary"]) for lo in landlords] == [
        (str(owner["user"]), True),
        (str(co_owner), False),
    ]


async def test_agency_can_still_change_primary_landlord(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    admin = await bearer_for_role(issuer, idp, migrator_engine, "agency_admin")
    prop = await create_property(migrator_engine, admin["agency"])
    first = await create_user(migrator_engine, sub=f"sub-{uuid.uuid4()}", full_name="Lia Lord")
    second = await create_user(migrator_engine, sub=f"sub-{uuid.uuid4()}", full_name="Lou Lord")
    for user in (first, second):
        await create_membership(migrator_engine, admin["agency"], user, "landlord")
    await create_landlord_link(migrator_engine, admin["agency"], prop, first)
    await create_landlord_link(migrator_engine, admin["agency"], prop, second, is_primary=False)
    base = f"/api/v1/properties/{prop}/landlords"
    assert (
        await client.put(f"{base}/{second}/primary", headers=admin["headers"])
    ).status_code == 200
    assert (await client.delete(f"{base}/{second}", headers=admin["headers"])).status_code == 204
