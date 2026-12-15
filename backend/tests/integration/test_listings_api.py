from datetime import date, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import bearer_for_role, login_with_role
from tests.factories import (
    audit_rows,
    create_agency,
    create_listing,
    create_listing_photo,
    create_property,
    create_tenancy,
    random_slug,
)
from tests.fakes import FakeIdentityProvider, FakeMediaStore
from tests.oidc_fakes import FakeCognito, FakeIssuer

pytestmark = pytest.mark.integration
AVAILABLE = date(2027, 1, 15)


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


def _body(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "headline": "Bright two-bed flat near the river",
        "description": "A bright flat with a balcony.",
        "area_label": "Canary Wharf",
        "rent_pence": 145000,
        "rent_frequency": "monthly",
        "available_from": AVAILABLE.isoformat(),
        "accepting_applications": True,
    }
    body.update(overrides)
    return body


async def _status(engine: AsyncEngine, listing: UUID) -> str:
    async with engine.connect() as conn:
        status: str = (
            await conn.execute(text("SELECT status FROM listings WHERE id = :l"), {"l": listing})
        ).scalar_one()
    return status


async def test_create_get_and_update(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    agency = staff["agency"]
    prop = await create_property(migrator_engine, agency, address_line1="15 Alder Court")
    r = await client.post(f"/api/v1/properties/{prop}/listing", headers=staff["h"], json=_body())
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == "draft" and body["photos"] == []
    assert len(body["slug"]) == 12 and body["slug"].isalnum()
    assert body["apply_path"] == f"/apply/{body['slug']}"
    assert body["property_address"] == "15 Alder Court, London E14 5AB"
    created = (await audit_rows(migrator_engine, agency, "listing.create"))[-1]
    assert created["metadata"] == {"property_id": str(prop)}

    r = await client.patch(
        f"/api/v1/listings/{body['id']}",
        headers=staff["h"],
        json={"headline": "  New headline  ", "rent_pence": 150000},
    )
    assert r.status_code == 200, r.text
    assert (r.json()["headline"], r.json()["rent_pence"]) == ("New headline", 150000)
    upd = (await audit_rows(migrator_engine, agency, "listing.update"))[-1]
    assert upd["metadata"] == {"fields": ["headline", "rent_pence"]}
    assert (await client.get(f"/api/v1/listings/{body['id']}")).json()["headline"] == "New headline"
    bad = await client.patch(
        f"/api/v1/listings/{body['id']}", headers=staff["h"], json={"headline": None}
    )
    assert bad.status_code == 422


@pytest.mark.parametrize("case", ["open_listing", "archived", "too_long", "zero_rent"])
async def test_create_refusals(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine, case: str
) -> None:
    agency = staff["agency"]
    prop = await create_property(migrator_engine, agency, archived=case == "archived")
    body = _body()
    if case == "open_listing":
        await create_listing(migrator_engine, agency, prop)
    elif case == "too_long":
        body["headline"] = "x" * 121
    elif case == "zero_rent":
        body["rent_pence"] = 0
    r = await client.post(f"/api/v1/properties/{prop}/listing", headers=staff["h"], json=body)
    expected = {"open_listing": 409, "archived": 409, "too_long": 422, "zero_rent": 422}[case]
    assert r.status_code == expected


async def test_publish_requires_photo_and_vacancy_and_copies_to_public(
    client: AsyncClient,
    staff: dict[str, Any],
    migrator_engine: AsyncEngine,
    media: FakeMediaStore,
) -> None:
    agency = staff["agency"]
    prop = await create_property(migrator_engine, agency)
    slug = random_slug()
    listing = await create_listing(
        migrator_engine, agency, prop, slug=slug, available_from=AVAILABLE
    )
    no_photo = await client.post(f"/api/v1/listings/{listing}/publish", headers=staff["h"])
    assert no_photo.status_code == 409 and "photo" in no_photo.json()["detail"]
    await create_listing_photo(migrator_engine, agency, listing, status="pending")
    still = await client.post(f"/api/v1/listings/{listing}/publish", headers=staff["h"])
    assert still.status_code == 409  # pending photos do not count
    photo = await create_listing_photo(migrator_engine, agency, listing, position=1)
    for size in ("large", "thumb"):
        await media.put(f"private/{agency}/{listing}/{photo}/{size}.webp", b"img", "image/webp")

    # An active tenancy covering the available-from date blocks publishing...
    tenancy_end = AVAILABLE + timedelta(days=10)
    await create_tenancy(
        migrator_engine,
        agency,
        prop,
        status="active",
        start_date=date(2026, 1, 1),
        end_date=tenancy_end,
    )
    let = await client.post(f"/api/v1/listings/{listing}/publish", headers=staff["h"])
    assert let.status_code == 409 and "let" in let.json()["detail"]
    # ...but one ending before it does not.
    await client.patch(
        f"/api/v1/listings/{listing}",
        headers=staff["h"],
        json={"available_from": (tenancy_end + timedelta(days=1)).isoformat()},
    )
    r = await client.post(f"/api/v1/listings/{listing}/publish", headers=staff["h"])
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "published" and r.json()["published_at"]
    assert media.keys("public/") == {
        f"public/{slug}/{photo}/large.webp",
        f"public/{slug}/{photo}/thumb.webp",
    }
    for key in media.keys("public/"):  # short cache so removed photos expire within the CDN TTL
        assert media.cache_controls[key] == "public, max-age=3600"
    pub = (await audit_rows(migrator_engine, agency, "listing.publish"))[-1]
    assert pub["metadata"] == {"photos": 1}
    again = await client.post(f"/api/v1/listings/{listing}/publish", headers=staff["h"])
    assert again.status_code == 409
    # Moving a published listing onto a let date is refused.
    moved = await client.patch(
        f"/api/v1/listings/{listing}",
        headers=staff["h"],
        json={"available_from": AVAILABLE.isoformat()},
    )
    assert moved.status_code == 409


async def test_close_removes_public_copies_and_blocks_changes(
    client: AsyncClient,
    staff: dict[str, Any],
    migrator_engine: AsyncEngine,
    media: FakeMediaStore,
) -> None:
    agency = staff["agency"]
    prop = await create_property(migrator_engine, agency)
    slug = random_slug()
    listing = await create_listing(migrator_engine, agency, prop, status="published", slug=slug)
    photo = await create_listing_photo(migrator_engine, agency, listing)
    for size in ("large", "thumb"):
        await media.put(f"public/{slug}/{photo}/{size}.webp", b"img", "image/webp")
        await media.put(f"private/{agency}/{listing}/{photo}/{size}.webp", b"img", "image/webp")
    r = await client.post(f"/api/v1/listings/{listing}/close", headers=staff["h"])
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "closed" and r.json()["accepting_applications"] is False
    assert media.keys("public/") == set()
    assert len(media.keys("private/")) == 2  # private copies stay for the record
    closed = (await audit_rows(migrator_engine, agency, "listing.close"))[-1]
    assert closed["metadata"] == {"previous_status": "published"}
    assert (
        await client.post(f"/api/v1/listings/{listing}/close", headers=staff["h"])
    ).status_code == 409
    assert (
        await client.post(f"/api/v1/listings/{listing}/publish", headers=staff["h"])
    ).status_code == 409
    patch = await client.patch(
        f"/api/v1/listings/{listing}", headers=staff["h"], json={"headline": "x"}
    )
    assert patch.status_code == 409
    # A new listing can now be created for the property.
    new = await client.post(f"/api/v1/properties/{prop}/listing", headers=staff["h"], json=_body())
    assert new.status_code == 201


async def test_archive_refused_while_a_listing_is_published(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    agency = staff["agency"]
    prop = await create_property(migrator_engine, agency)
    listing = await create_listing(migrator_engine, agency, prop, status="published")
    r = await client.post(f"/api/v1/properties/{prop}/archive", headers=staff["h"])
    assert r.status_code == 409 and "listing" in r.json()["detail"]
    await client.post(f"/api/v1/listings/{listing}/close", headers=staff["h"])
    assert (
        await client.post(f"/api/v1/properties/{prop}/archive", headers=staff["h"])
    ).status_code == 200


async def test_list_filters_and_paging(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    agency = staff["agency"]
    prop = await create_property(migrator_engine, agency)
    closed = [
        await create_listing(migrator_engine, agency, prop, status="closed") for _ in range(2)
    ]
    open_ = await create_listing(migrator_engine, agency, prop)
    await create_listing_photo(migrator_engine, agency, open_)
    page = (await client.get(f"/api/v1/listings?property_id={prop}&limit=2")).json()
    assert len(page["items"]) == 2 and page["next_cursor"]
    rest = (
        await client.get(
            f"/api/v1/listings?property_id={prop}&limit=2&cursor={page['next_cursor']}"
        )
    ).json()
    ids = {i["id"] for i in page["items"] + rest["items"]}
    assert ids == {str(open_), *map(str, closed)}
    drafts = (await client.get(f"/api/v1/listings?property_id={prop}&status=draft")).json()["items"]
    assert [d["id"] for d in drafts] == [str(open_)]
    photo = drafts[0]["photos"][0]
    assert photo["status"] == "ready" and photo["thumb_url"].startswith(
        "https://media.test/get/private/"
    )


async def test_roles_without_listings_manage_are_denied_and_audited(
    client: AsyncClient,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    # Landlords hold listings.manage_own (test_landlord_own_listings_api.py); tenants hold
    # neither permission.
    tenant = await bearer_for_role(issuer, idp, migrator_engine, "tenant")
    agency = tenant["agency"]
    prop = await create_property(migrator_engine, agency)
    listing = await create_listing(migrator_engine, agency, prop)
    h = tenant["headers"]
    assert (await client.get("/api/v1/listings", headers=h)).status_code == 403
    assert (await client.get(f"/api/v1/listings/{listing}", headers=h)).status_code == 403
    r = await client.post(f"/api/v1/properties/{prop}/listing", headers=h, json=_body())
    assert r.status_code == 403
    denied = await audit_rows(migrator_engine, agency, "permission.listings.manage")
    assert len(denied) == 3 and {d["outcome"] for d in denied} == {"denied"}


async def test_other_agency_listing_is_not_found_and_unchanged(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    other = await create_agency(migrator_engine)
    prop = await create_property(migrator_engine, other)
    listing = await create_listing(migrator_engine, other, prop)
    photo = await create_listing_photo(migrator_engine, other, listing)
    h = staff["h"]
    responses = [
        await client.get(f"/api/v1/listings/{listing}"),
        await client.patch(f"/api/v1/listings/{listing}", headers=h, json={"headline": "x"}),
        await client.post(f"/api/v1/listings/{listing}/publish", headers=h),
        await client.post(f"/api/v1/listings/{listing}/close", headers=h),
        await client.post(f"/api/v1/listings/{listing}/photos", headers=h),
        await client.post(f"/api/v1/listings/{listing}/photos/{photo}/complete", headers=h),
        await client.put(
            f"/api/v1/listings/{listing}/photos/order", headers=h, json={"photo_ids": [str(photo)]}
        ),
        await client.delete(f"/api/v1/listings/{listing}/photos/{photo}", headers=h),
        await client.post(f"/api/v1/properties/{prop}/listing", headers=h, json=_body()),
        await client.get(f"/api/v1/listings/{uuid4()}"),
    ]
    assert [r.status_code for r in responses] == [404] * len(responses)
    listed = (await client.get(f"/api/v1/listings?property_id={prop}")).json()["items"]
    assert listed == []
    assert await _status(migrator_engine, listing) == "draft"


async def test_bearer_staff_creates_and_lists(
    client: AsyncClient,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    staff = await bearer_for_role(issuer, idp, migrator_engine, "agency_admin")
    prop = await create_property(migrator_engine, staff["agency"])
    r = await client.post(
        f"/api/v1/properties/{prop}/listing", headers=staff["headers"], json=_body()
    )
    assert r.status_code == 201
    items = (await client.get("/api/v1/listings", headers=staff["headers"])).json()["items"]
    assert [i["id"] for i in items] == [r.json()["id"]]


async def test_publish_cleans_up_and_explains_a_failed_copy(
    client: AsyncClient,
    staff: dict[str, Any],
    migrator_engine: AsyncEngine,
    media: FakeMediaStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    agency = staff["agency"]
    slug = random_slug()
    listing = await create_listing(
        migrator_engine, agency, await create_property(migrator_engine, agency), slug=slug
    )
    first = await create_listing_photo(migrator_engine, agency, listing, position=0)
    second = await create_listing_photo(migrator_engine, agency, listing, position=1)
    for photo in (first, second):
        for size in ("large", "thumb"):
            await media.put(f"private/{agency}/{listing}/{photo}/{size}.webp", b"i", "image/webp")
    real_copy = media.copy
    calls = {"n": 0}

    async def flaky(src: str, dst: str, *, cache_control: str | None = None) -> None:
        calls["n"] += 1
        if calls["n"] == 3:
            raise RuntimeError("s3 down")
        await real_copy(src, dst, cache_control=cache_control)

    monkeypatch.setattr(media, "copy", flaky)
    r = await client.post(f"/api/v1/listings/{listing}/publish", headers=staff["h"])
    assert r.status_code == 500
    assert media.keys("public/") == set()  # nothing non-public is left behind
    assert await _status(migrator_engine, listing) == "draft"


async def test_publish_with_a_missing_private_object_is_409_naming_the_photo(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine, media: FakeMediaStore
) -> None:
    agency = staff["agency"]
    listing = await create_listing(
        migrator_engine, agency, await create_property(migrator_engine, agency), slug=random_slug()
    )
    photo = await create_listing_photo(migrator_engine, agency, listing)
    r = await client.post(f"/api/v1/listings/{listing}/publish", headers=staff["h"])
    assert r.status_code == 409 and str(photo) in r.json()["detail"]
    assert media.keys("public/") == set()


async def test_draft_available_from_is_not_vacancy_checked(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    agency = staff["agency"]
    prop = await create_property(migrator_engine, agency)
    listing = await create_listing(migrator_engine, agency, prop)
    await create_tenancy(
        migrator_engine, agency, prop, status="active", start_date=date(2026, 1, 1), end_date=None
    )
    r = await client.patch(
        f"/api/v1/listings/{listing}",
        headers=staff["h"],
        json={"available_from": AVAILABLE.isoformat()},
    )
    assert r.status_code == 200  # only published listings are checked; publish checks the rest
