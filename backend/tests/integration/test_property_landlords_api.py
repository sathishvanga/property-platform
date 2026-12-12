from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import bearer_for_role, login_with_role
from tests.factories import (
    audit_rows,
    create_agency,
    create_landlord_link,
    create_membership,
    create_property,
    create_user,
)
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito, FakeIssuer

pytestmark = pytest.mark.integration


async def _landlord(engine: AsyncEngine, agency: UUID, name: str) -> UUID:
    user = await create_user(engine, full_name=name)
    await create_membership(engine, agency, user, "landlord")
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


@pytest.fixture
async def prop(staff: dict[str, Any], migrator_engine: AsyncEngine) -> dict[str, UUID]:
    agency = staff["agency"]
    property_id = await create_property(migrator_engine, agency)
    first = await _landlord(migrator_engine, agency, "First Owner")
    await create_landlord_link(migrator_engine, agency, property_id, first)
    return {"id": property_id, "first": first}


def _names(body: dict[str, Any]) -> list[tuple[str, bool]]:
    return [(lo["full_name"], lo["is_primary"]) for lo in body["landlords"]]


async def test_add_set_primary_and_remove(
    client: AsyncClient,
    staff: dict[str, Any],
    prop: dict[str, UUID],
    migrator_engine: AsyncEngine,
) -> None:
    second = await _landlord(migrator_engine, staff["agency"], "Second Owner")
    base = f"/api/v1/properties/{prop['id']}/landlords"
    r = await client.post(base, headers=staff["h"], json={"user_id": str(second)})
    assert r.status_code == 201, r.text
    assert _names(r.json()) == [("First Owner", True), ("Second Owner", False)]

    dup = await client.post(base, headers=staff["h"], json={"user_id": str(second)})
    assert dup.status_code == 409

    r = await client.put(f"{base}/{second}/primary", headers=staff["h"])
    assert r.status_code == 200 and _names(r.json()) == [
        ("Second Owner", True),
        ("First Owner", False),
    ]

    r = await client.delete(f"{base}/{second}", headers=staff["h"])
    assert r.status_code == 204
    body = (await client.get(f"/api/v1/properties/{prop['id']}")).json()
    assert _names(body) == [("First Owner", True)]  # promoted when the primary left

    last = await client.delete(f"{base}/{prop['first']}", headers=staff["h"])
    assert last.status_code == 409
    actions = [r["action"] for r in await audit_rows(migrator_engine, staff["agency"])]
    for action in (
        "property.landlord_add",
        "property.landlord_primary",
        "property.landlord_remove",
    ):
        assert action in actions


async def test_invite_new_landlord(
    client: AsyncClient,
    staff: dict[str, Any],
    prop: dict[str, UUID],
    idp: FakeIdentityProvider,
) -> None:
    r = await client.post(
        f"/api/v1/properties/{prop['id']}/landlords",
        headers=staff["h"],
        json={"invite": {"email": "co.owner@example.com", "full_name": "Co Owner"}},
    )
    assert r.status_code == 201, r.text
    added = next(lo for lo in r.json()["landlords"] if lo["full_name"] == "Co Owner")
    assert added["membership_status"] == "pending" and added["is_primary"] is False
    assert "co.owner@example.com" in idp.users


async def test_landlord_must_be_member_and_unknown_links_404(
    client: AsyncClient,
    staff: dict[str, Any],
    prop: dict[str, UUID],
    migrator_engine: AsyncEngine,
) -> None:
    base = f"/api/v1/properties/{prop['id']}/landlords"
    tenant = await create_user(migrator_engine)
    await create_membership(migrator_engine, staff["agency"], tenant, "tenant")
    r = await client.post(base, headers=staff["h"], json={"user_id": str(tenant)})
    assert r.status_code == 400
    stranger = uuid4()
    assert (await client.delete(f"{base}/{stranger}", headers=staff["h"])).status_code == 404
    assert (await client.put(f"{base}/{stranger}/primary", headers=staff["h"])).status_code == 404


async def test_no_landlord_changes_on_archived_property(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    agency = staff["agency"]
    archived = await create_property(migrator_engine, agency, archived=True)
    await create_landlord_link(
        migrator_engine, agency, archived, await _landlord(migrator_engine, agency, "A")
    )
    first = await _landlord(migrator_engine, agency, "A2")
    await create_landlord_link(migrator_engine, agency, archived, first, is_primary=False)
    other = await _landlord(migrator_engine, agency, "B")
    base = f"/api/v1/properties/{archived}/landlords"
    r = await client.post(base, headers=staff["h"], json={"user_id": str(other)})
    assert r.status_code == 409
    assert (await client.delete(f"{base}/{first}", headers=staff["h"])).status_code == 409
    assert (await client.put(f"{base}/{first}/primary", headers=staff["h"])).status_code == 409
    body = (await client.get(f"/api/v1/properties/{archived}")).json()
    assert _names(body) == [("A", True), ("A2", False)]


async def test_landlord_cannot_manage_landlords(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    prop: dict[str, UUID],
    staff: dict[str, Any],
    migrator_engine: AsyncEngine,
) -> None:
    landlord = await bearer_for_role(
        issuer, idp, migrator_engine, "landlord", agency_id=staff["agency"], user_id=prop["first"]
    )
    r = await client.post(
        f"/api/v1/properties/{prop['id']}/landlords",
        headers=landlord["headers"],
        json={"user_id": str(uuid4())},
    )
    assert r.status_code == 403


async def test_approval_authority_only_by_a_landlord_of_the_property(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    prop: dict[str, UUID],
    staff: dict[str, Any],
    migrator_engine: AsyncEngine,
) -> None:
    agency = staff["agency"]
    url = f"/api/v1/properties/{prop['id']}/approval-authority"
    # Staff hold properties.manage but not properties.set_approval.
    r = await client.put(url, headers=staff["h"], json={"approval_authority": "agency"})
    assert r.status_code == 403
    assert await audit_rows(migrator_engine, agency, "permission.properties.set_approval")

    outsider = await bearer_for_role(issuer, idp, migrator_engine, "landlord", agency_id=agency)
    r = await client.put(url, headers=outsider["headers"], json={"approval_authority": "agency"})
    assert r.status_code == 404

    owner = await bearer_for_role(
        issuer, idp, migrator_engine, "landlord", agency_id=agency, user_id=prop["first"]
    )
    r = await client.put(url, headers=owner["headers"], json={"approval_authority": "agency"})
    assert r.status_code == 200 and r.json()["approval_authority"] == "agency"
    row = (await audit_rows(migrator_engine, agency, "property.approval_authority"))[-1]
    assert row["metadata"] == {"from": "landlord", "to": "agency"}
    assert row["actor_user_id"] == prop["first"]
    bad = await client.put(url, headers=owner["headers"], json={"approval_authority": "tenant"})
    assert bad.status_code == 422


async def test_approval_authority_refused_on_archived_property(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    agency = await create_agency(migrator_engine)
    owner = await bearer_for_role(issuer, idp, migrator_engine, "landlord", agency_id=agency)
    archived = await create_property(migrator_engine, agency, archived=True)
    await create_landlord_link(migrator_engine, agency, archived, owner["user"])
    r = await client.put(
        f"/api/v1/properties/{archived}/approval-authority",
        headers=owner["headers"],
        json={"approval_authority": "agency"},
    )
    assert r.status_code == 409


@pytest.mark.parametrize("action", ["archive", "remove_landlord", "set_primary"])
async def test_landlord_cannot_archive_or_change_landlords(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    prop: dict[str, UUID],
    staff: dict[str, Any],
    migrator_engine: AsyncEngine,
    action: str,
) -> None:
    agency = staff["agency"]
    second = await _landlord(migrator_engine, agency, "Second Owner")
    await create_landlord_link(migrator_engine, agency, prop["id"], second, is_primary=False)
    owner = await bearer_for_role(
        issuer, idp, migrator_engine, "landlord", agency_id=agency, user_id=prop["first"]
    )
    base = f"/api/v1/properties/{prop['id']}"
    if action == "archive":
        r = await client.post(f"{base}/archive", headers=owner["headers"])
    elif action == "remove_landlord":
        r = await client.delete(f"{base}/landlords/{second}", headers=owner["headers"])
    else:
        r = await client.put(f"{base}/landlords/{second}/primary", headers=owner["headers"])
    assert r.status_code == 403
    denied = await audit_rows(migrator_engine, agency, "permission.properties.manage")
    assert denied and denied[-1]["outcome"] == "denied"
    body = (await client.get(base, headers=owner["headers"])).json()
    assert body["archived_at"] is None
    assert _names(body) == [("First Owner", True), ("Second Owner", False)]
