"""A landlord in an agency runs the listings of their own properties (spec 2026-12-15)."""

from datetime import date
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import bearer_for_role, login_with_role
from tests.factories import (
    audit_rows,
    create_landlord_link,
    create_listing,
    create_listing_photo,
    create_membership,
    create_property,
    create_user,
)
from tests.fakes import FakeIdentityProvider, FakeMediaStore
from tests.image_factory import image_bytes
from tests.oidc_fakes import FakeCognito, FakeIssuer

pytestmark = pytest.mark.integration
AVAILABLE = date(2027, 1, 15)
LISTING_BODY = {
    "headline": "Three-bed house by the river",
    "description": "A family house with a garden.",
    "area_label": "Bishopthorpe",
    "rent_pence": 125000,
    "rent_frequency": "monthly",
    "available_from": AVAILABLE.isoformat(),
    "accepting_applications": True,
}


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


async def _own_property(engine: AsyncEngine, agency: UUID, user: UUID) -> UUID:
    prop = await create_property(engine, agency)
    await create_landlord_link(engine, agency, prop, user)
    return prop


async def _other_landlords_property(engine: AsyncEngine, agency: UUID) -> UUID:
    other = await create_user(engine)
    await create_membership(engine, agency, other, "landlord")
    return await _own_property(engine, agency, other)


async def _listing_row(engine: AsyncEngine, listing: UUID) -> tuple[str, str]:
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text("SELECT status, headline FROM listings WHERE id = :l"), {"l": listing}
            )
        ).one()
    return row[0], row[1]


async def _upload(
    client: AsyncClient, h: dict[str, str], media: FakeMediaStore, agency: UUID, listing: str
) -> str:
    start = await client.post(f"/api/v1/listings/{listing}/photos", headers=h)
    assert start.status_code == 201, start.text
    photo: str = start.json()["photo_id"]
    await media.put(f"uploads/{agency}/{photo}", image_bytes(), "image/jpeg")
    done = await client.post(f"/api/v1/listings/{listing}/photos/{photo}/complete", headers=h)
    assert done.status_code == 200 and done.json()["status"] == "ready", done.text
    return photo


async def test_landlord_runs_the_whole_listing_lifecycle_on_own_property(
    client: AsyncClient,
    landlord: dict[str, Any],
    migrator_engine: AsyncEngine,
    media: FakeMediaStore,
) -> None:
    agency, h = landlord["agency"], landlord["h"]
    prop = await _own_property(migrator_engine, agency, landlord["user"])

    created = await client.post(f"/api/v1/properties/{prop}/listing", headers=h, json=LISTING_BODY)
    assert created.status_code == 201, created.text
    listing = created.json()["id"]
    assert (await client.get(f"/api/v1/listings/{listing}")).json()["status"] == "draft"
    edited = await client.patch(
        f"/api/v1/listings/{listing}", headers=h, json={"headline": "Family house by the river"}
    )
    assert edited.status_code == 200 and edited.json()["headline"] == "Family house by the river"
    first = await _upload(client, h, media, agency, listing)
    second = await _upload(client, h, media, agency, listing)
    order = await client.put(
        f"/api/v1/listings/{listing}/photos/order", headers=h, json={"photo_ids": [second, first]}
    )
    assert order.status_code == 200, order.text
    removed = await client.delete(f"/api/v1/listings/{listing}/photos/{first}", headers=h)
    assert removed.status_code == 204
    published = await client.post(f"/api/v1/listings/{listing}/publish", headers=h)
    assert published.status_code == 200 and published.json()["status"] == "published"
    slug = published.json()["slug"]
    assert media.keys(f"public/{slug}/") == {
        f"public/{slug}/{second}/large.webp",
        f"public/{slug}/{second}/thumb.webp",
    }
    closed = await client.post(f"/api/v1/listings/{listing}/close", headers=h)
    assert closed.status_code == 200 and closed.json()["status"] == "closed"

    rows = [
        (a["action"], a["outcome"], a["actor_user_id"])
        for a in await audit_rows(migrator_engine, agency)
        if a["target_id"] == listing
    ]
    assert rows == [
        (action, "allowed", landlord["user"])
        for action in (
            "listing.create",
            "listing.update",
            "listing.photo_add",
            "listing.photo_add",
            "listing.update",
            "listing.photo_remove",
            "listing.publish",
            "listing.close",
        )
    ]


async def test_landlord_gets_404_on_another_landlords_listing_and_each_attempt_is_audited(
    client: AsyncClient, landlord: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    agency, h = landlord["agency"], landlord["h"]
    theirs = await _other_landlords_property(migrator_engine, agency)
    listing = await create_listing(migrator_engine, agency, theirs, available_from=AVAILABLE)
    photo = await create_listing_photo(migrator_engine, agency, listing)
    base = f"/api/v1/listings/{listing}"
    responses = [
        await client.get(base),
        await client.patch(base, headers=h, json={"headline": "Hacked"}),
        await client.post(f"{base}/publish", headers=h),
        await client.post(f"{base}/close", headers=h),
        await client.post(f"{base}/photos", headers=h),
        await client.post(f"{base}/photos/{photo}/complete", headers=h),
        await client.put(f"{base}/photos/order", headers=h, json={"photo_ids": [str(photo)]}),
        await client.delete(f"{base}/photos/{photo}", headers=h),
        await client.post(f"/api/v1/properties/{theirs}/listing", headers=h, json=LISTING_BODY),
    ]
    assert [(r.status_code, r.json()["type"]) for r in responses] == [(404, "not-found")] * 9
    assert await _listing_row(migrator_engine, listing) == (
        "draft",
        "Bright two-bed flat near the river",
    )
    denied = [
        (d["action"], d["target_type"], d["target_id"], d["metadata"])
        for d in await audit_rows(migrator_engine, agency)
        if d["outcome"] == "denied"
    ]
    on_listing = [
        (action, "listing", str(listing), {"reason": "not_landlord"})
        for action in (
            "listing.view",
            "listing.update",
            "listing.publish",
            "listing.close",
            "listing.photo_add",
            "listing.photo_add",
            "listing.update",
            "listing.photo_remove",
        )
    ]
    assert denied == [
        *on_listing,
        ("listing.create", "property", str(theirs), {"reason": "not_landlord"}),
    ]


async def test_landlord_lists_only_the_listings_of_own_properties(
    client: AsyncClient, landlord: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    agency = landlord["agency"]
    mine = await _own_property(migrator_engine, agency, landlord["user"])
    theirs = await _other_landlords_property(migrator_engine, agency)
    own_listing = await create_listing(migrator_engine, agency, mine)
    await create_listing(migrator_engine, agency, theirs)
    listed = (await client.get("/api/v1/listings")).json()["items"]
    assert [i["id"] for i in listed] == [str(own_listing)]
    filtered = (await client.get(f"/api/v1/listings?property_id={theirs}")).json()["items"]
    assert filtered == []


async def test_agency_staff_see_edit_and_close_a_landlords_listing(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    landlord = await bearer_for_role(issuer, idp, migrator_engine, "landlord")
    agency = landlord["agency"]
    prop = await _own_property(migrator_engine, agency, landlord["user"])
    created = await client.post(
        f"/api/v1/properties/{prop}/listing", headers=landlord["headers"], json=LISTING_BODY
    )
    assert created.status_code == 201, created.text
    listing = created.json()["id"]
    staff = await bearer_for_role(issuer, idp, migrator_engine, "agency_staff", agency)
    listed = (await client.get("/api/v1/listings", headers=staff["headers"])).json()["items"]
    assert listing in {i["id"] for i in listed}
    r = await client.patch(
        f"/api/v1/listings/{listing}", headers=staff["headers"], json={"headline": "Edited"}
    )
    assert r.status_code == 200 and r.json()["headline"] == "Edited"
    r = await client.post(f"/api/v1/listings/{listing}/close", headers=staff["headers"])
    assert r.status_code == 200 and r.json()["status"] == "closed"
