"""Public marketplace API (spec 6.1): search, detail, locations and areas, no session."""

import secrets
import uuid
from collections.abc import AsyncIterator
from datetime import date, timedelta
from typing import Any
from uuid import UUID

import pytest
from asgi_lifespan import LifespanManager
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import Settings
from app.main import create_app
from tests.factories import (
    create_agency,
    create_listing,
    create_listing_photo,
    create_postcode_sector,
    create_property,
    create_self_managed_workspace,
    create_user,
    new_sector,
    postcode_in,
    random_slug,
    sync_listing,
    take_down_row,
)
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito

pytestmark = pytest.mark.integration
BASE = "/api/v1/public/marketplace"
TODAY = date.today()


def _town() -> str:
    return f"Zq{uuid.uuid4().hex[:8]}"


async def _live(
    engine: AsyncEngine,
    *,
    sector: str,
    town: str = "London",
    area_label: str = "Canary Wharf",
    rent_pence: int = 145000,
    rent_frequency: str = "monthly",
    bedrooms: int = 2,
    property_type: str = "flat",
    furnishing: str = "furnished",
    available_from: date | None = None,
    accepting_applications: bool = True,
    photo: bool = True,
    agency: UUID | None = None,
) -> tuple[UUID, UUID, str]:
    """(agency, listing, slug) of a published listing already in the copy."""
    agency = agency or await create_agency(engine)
    prop = await create_property(
        engine,
        agency,
        postcode=postcode_in(sector),
        town=town,
        bedrooms=bedrooms,
        property_type=property_type,
        furnishing=furnishing,
    )
    slug = random_slug()
    listing = await create_listing(
        engine,
        agency,
        prop,
        status="published",
        slug=slug,
        area_label=area_label,
        rent_pence=rent_pence,
        rent_frequency=rent_frequency,
        available_from=available_from or TODAY,
        accepting_applications=accepting_applications,
    )
    if photo:
        await create_listing_photo(engine, agency, listing)
    await sync_listing(engine, agency, listing)
    return agency, listing, slug


async def _slugs(client: AsyncClient, **params: Any) -> list[str]:
    r = await client.get(f"{BASE}/search", params=params)
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "public, max-age=60"
    return [i["slug"] for i in r.json()["items"]]


async def test_search_by_town_area_or_district_returns_public_cards(
    client: AsyncClient, migrator_engine: AsyncEngine
) -> None:
    sector, town = new_sector(), _town()
    await create_postcode_sector(migrator_engine, sector, town=town)
    _, _, slug = await _live(migrator_engine, sector=sector, area_label=f"Area {town}")
    r = await client.get(f"{BASE}/search", params={"location": town.upper()})
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["total"], body["page"], body["page_size"], body["total_pages"]) == (1, 1, 24, 1)
    (card,) = body["items"]
    assert set(card) == {
        "slug",
        "headline",
        "town",
        "postcode_district",
        "area_label",
        "rent_pence",
        "rent_frequency",
        "rent_pcm_pence",
        "bedrooms",
        "property_type",
        "available_from",
        "accepting_applications",
        "advertiser_label",
        "advertiser_is_agent",
        "photo",
        "distance_miles",
    }
    assert card["slug"] == slug and card["town"] == town
    assert card["available_from"] == TODAY.isoformat()
    assert card["accepting_applications"] is True and card["advertiser_is_agent"] is True
    assert card["photo"]["thumb_url"].startswith(f"https://media.test/media/{slug}/")
    assert card["distance_miles"] is None
    district = sector.split(" ")[0]
    assert await _slugs(client, location=district.lower()) == [slug]
    assert await _slugs(client, location=f"area {town}") == [slug]


async def test_filters_and_sorts(client: AsyncClient, migrator_engine: AsyncEngine) -> None:
    sector, town = new_sector(), _town()
    await create_postcode_sector(migrator_engine, sector, town=town)
    _, _, cheap = await _live(migrator_engine, sector=sector, rent_pence=90000, bedrooms=1)
    _, _, weekly = await _live(
        migrator_engine,
        sector=sector,
        rent_pence=30000,  # £1,300 a month
        rent_frequency="weekly",
        bedrooms=3,
        property_type="house",
        furnishing="unfurnished",
    )
    _, _, later = await _live(
        migrator_engine,
        sector=sector,
        rent_pence=200000,
        bedrooms=4,
        available_from=TODAY + timedelta(days=90),
        accepting_applications=False,
    )
    base = {"location": town}
    assert set(await _slugs(client, **base)) == {cheap, weekly, later}
    assert await _slugs(client, **base, min_rent_pcm=1000, max_rent_pcm=1500) == [weekly]
    assert await _slugs(client, **base, min_beds=3, max_beds=3) == [weekly]
    assert set(await _slugs(client, **base, property_type=["house", "studio"])) == {weekly}
    assert await _slugs(client, **base, furnishing="unfurnished") == [weekly]
    assert set(await _slugs(client, **base, available_by=TODAY.isoformat())) == {cheap, weekly}
    assert set(await _slugs(client, **base, accepting_applications="true")) == {cheap, weekly}
    assert await _slugs(client, **base, sort="price_asc") == [cheap, weekly, later]
    assert await _slugs(client, **base, sort="price_desc") == [later, weekly, cheap]
    assert await _slugs(client, **base) == [later, weekly, cheap]  # newest first


async def test_paging_is_24_per_page(client: AsyncClient, migrator_engine: AsyncEngine) -> None:
    sector, town = new_sector(), _town()
    await create_postcode_sector(migrator_engine, sector, town=town)
    for _ in range(25):
        await _live(migrator_engine, sector=sector, photo=False)
    first = (await client.get(f"{BASE}/search", params={"location": town})).json()
    second = (await client.get(f"{BASE}/search", params={"location": town, "page": 2})).json()
    assert (first["total"], first["total_pages"], len(first["items"])) == (25, 2, 24)
    assert len(second["items"]) == 1 and second["items"][0]["photo"] is None
    assert not {i["slug"] for i in first["items"]} & {i["slug"] for i in second["items"]}


async def test_radius_search_and_nearest_sort(
    client: AsyncClient, migrator_engine: AsyncEngine
) -> None:
    lat = 50.0 + secrets.randbelow(5000) / 10000  # a spot other tests do not use
    lng = -4.0 + secrets.randbelow(5000) / 10000
    centre, near, far, unknown = new_sector(), new_sector(), new_sector(), new_sector()
    town = _town()
    here = postcode_in(centre, "AB")
    await create_postcode_sector(
        migrator_engine, centre, town=town, lat=lat, lng=lng, postcodes=(here,)
    )
    await create_postcode_sector(migrator_engine, near, town=town, lat=lat + 0.02, lng=lng)
    await create_postcode_sector(migrator_engine, far, town=_town(), lat=lat + 0.12, lng=lng)
    _, _, a = await _live(migrator_engine, sector=centre)
    _, _, b = await _live(migrator_engine, sector=near)
    _, _, c = await _live(migrator_engine, sector=far)
    _, _, nowhere = await _live(migrator_engine, sector=unknown, town=town)  # no position
    mine = {a, b, c, nowhere}

    async def near_search(**params: Any) -> list[tuple[str, float]]:
        r = await client.get(f"{BASE}/search", params={"near": here, **params})
        assert r.status_code == 200, r.text
        return [(i["slug"], i["distance_miles"]) for i in r.json()["items"] if i["slug"] in mine]

    assert await near_search(radius_miles=1) == [(a, 0.5)]
    assert set(await near_search(radius_miles=3)) == {(a, 0.5), (b, 1.5)}
    assert await near_search(radius_miles=10, sort="nearest") == [(a, 0.5), (b, 1.5), (c, 8.5)]
    # A town or a sector works as the place too; no radius means 3 miles.
    assert {s for s, _ in await near_search()} == {a, b}
    r = await client.get(f"{BASE}/search", params={"near": centre.lower(), "radius_miles": 0.5})
    assert a in [i["slug"] for i in r.json()["items"]]
    r = await client.get(f"{BASE}/search", params={"near": town, "radius_miles": 3})
    assert {a, b} <= {i["slug"] for i in r.json()["items"]}
    # Listings without a position are left out of radius results only.
    assert nowhere not in {s for s, _ in await near_search(radius_miles=20)}
    assert nowhere in await _slugs(client, location=town)


NOT_FOUND = "We couldn't find that postcode or place"
BAD_FILTERS = [
    ({"near": "ZZ99 9ZZ"}, "near", NOT_FOUND),
    ({"near": "Nowhere Atall"}, "near", NOT_FOUND),
    ({"location": "Leeds", "near": "LS6"}, "near", "Search in a place or near a place, not both"),
    (
        {"near": "LS6", "radius_miles": 2},
        "radius_miles",
        "Choose a radius of 0.5, 1, 3, 5, 10 or 20 miles",
    ),
    ({"radius_miles": 1}, "radius_miles", "Choose a place to search near"),
    ({"sort": "nearest"}, "sort", "Sorting by distance needs a place to search near"),
    (
        {"min_rent_pcm": 900, "max_rent_pcm": 800},
        "max_rent_pcm",
        "The maximum rent must be at least the minimum",
    ),
    (
        {"min_beds": 3, "max_beds": 1},
        "max_beds",
        "The maximum bedrooms must be at least the minimum",
    ),
]


@pytest.mark.parametrize(("params", "field", "message"), BAD_FILTERS)
async def test_bad_filters_are_422_field_errors(
    client: AsyncClient, params: dict[str, Any], field: str, message: str
) -> None:
    r = await client.get(f"{BASE}/search", params=params)
    assert r.status_code == 422, r.text
    assert r.json()["errors"] == [{"loc": ["query", field], "msg": message}]


@pytest.mark.parametrize("params", [{"property_type": "castle"}, {"page": 0}, {"min_beds": -1}])
async def test_invalid_values_are_422(client: AsyncClient, params: dict[str, Any]) -> None:
    r = await client.get(f"{BASE}/search", params=params)
    assert r.status_code == 422
    assert r.json()["errors"][0]["loc"][0] == "query"


async def test_detail_and_the_410_rules(client: AsyncClient, migrator_engine: AsyncEngine) -> None:
    sector, town = new_sector(), _town()
    await create_postcode_sector(migrator_engine, sector, town=town)
    agency, listing, slug = await _live(migrator_engine, sector=sector, rent_pence=145000)
    r = await client.get(f"{BASE}/listings/{slug}")
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "public, max-age=60"
    body = r.json()
    assert body["slug"] == slug and body["town"] == town and body["apply_path"] == f"/apply/{slug}"
    assert body["deposit_pence"] is None and body["rent_pcm_pence"] == 145000
    assert not {"listing_id", "agency_id", "hidden_at", "postcode", "address_line1"} & set(body)

    hidden_agency, hidden, hidden_slug = await _live(migrator_engine, sector=sector)
    await take_down_row(migrator_engine, hidden_agency, hidden, await create_user(migrator_engine))
    closed_agency, closed, closed_slug = await _live(migrator_engine, sector=sector)
    async with migrator_engine.begin() as conn:
        await conn.execute(
            text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(closed_agency)}
        )
        await conn.execute(
            text("UPDATE listings SET status = 'closed', closed_at = now() WHERE id = :l"),
            {"l": closed},
        )
    await sync_listing(migrator_engine, closed_agency, closed)
    bodies = []
    for gone in (hidden_slug, closed_slug, random_slug(), "not-a-slug"):
        r = await client.get(f"{BASE}/listings/{gone}")
        assert r.status_code == 410, (gone, r.text)
        assert r.headers["cache-control"] == "public, max-age=60"
        bodies.append({k: v for k, v in r.json().items() if k != "request_id"})
    assert all(b == bodies[0] for b in bodies)  # reason-free: the same body every time
    assert bodies[0]["title"] == "This property is no longer available"
    assert hidden_slug not in await _slugs(client, location=town)


async def test_locations_and_areas_list_live_listings_only(
    client: AsyncClient, migrator_engine: AsyncEngine
) -> None:
    sector, town = new_sector(), _town()
    hidden_sector, hidden_town = new_sector(), _town()
    await create_postcode_sector(migrator_engine, sector, town=town)
    await create_postcode_sector(migrator_engine, hidden_sector, town=hidden_town)
    await _live(migrator_engine, sector=sector, area_label=f"{town} Park")
    await _live(migrator_engine, sector=sector)
    agency, hidden, _ = await _live(migrator_engine, sector=hidden_sector)
    await take_down_row(migrator_engine, agency, hidden, await create_user(migrator_engine))

    r = await client.get(f"{BASE}/locations", params={"q": town[:6].lower()})
    assert r.status_code == 200 and r.headers["cache-control"] == "public, max-age=60"
    assert r.json() == [{"kind": "town", "name": town}, {"kind": "area", "name": f"{town} Park"}]
    district = sector.split(" ")[0]
    r = await client.get(f"{BASE}/locations", params={"q": district})
    assert {"kind": "district", "name": district} in r.json()
    assert (await client.get(f"{BASE}/locations", params={"q": hidden_town})).json() == []
    assert (await client.get(f"{BASE}/locations", params={"q": "%_"})).json() == []
    assert (await client.get(f"{BASE}/locations", params={"q": "z"})).status_code == 422

    r = await client.get(f"{BASE}/areas")
    assert r.status_code == 200 and r.headers["cache-control"] == "public, max-age=60"
    towns = {t["name"]: t for t in r.json()["towns"]}
    assert towns[town] == {
        "name": town,
        "slug": town.lower(),
        "count": 2,
        "districts": [{"district": district, "slug": district.lower(), "count": 2}],
    }
    assert hidden_town not in towns


async def test_no_session_is_needed_and_none_is_used(
    client: AsyncClient, migrator_engine: AsyncEngine
) -> None:
    client.cookies.set("session", "not-a-session")
    r = await client.get(f"{BASE}/areas", headers={"Authorization": "Bearer junk"})
    assert r.status_code == 200


@pytest.fixture
async def limited(settings: Settings, cognito: FakeCognito) -> AsyncIterator[AsyncClient]:
    s = settings.model_copy(update={"rate_limit_public_per_minute": 2})
    app = create_app(s, idp=FakeIdentityProvider(), http_transport=cognito.transport())
    async with LifespanManager(app) as m:
        transport = ASGITransport(app=m.app, client=("10.9.8.7", 1234))
        async with AsyncClient(transport=transport, base_url="http://test") as c:
            yield c


async def test_search_and_detail_share_the_public_limit(
    limited: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.core.ratelimit._now", lambda: 1_700_000_100.0)
    codes = [
        (await limited.get(f"{BASE}/search")).status_code,
        (await limited.get(f"{BASE}/listings/{random_slug()}")).status_code,
        (await limited.get(f"{BASE}/areas")).status_code,
    ]
    assert codes == [200, 410, 429]


async def test_sitemap_lists_live_slugs_with_their_last_change(
    client: AsyncClient, migrator_engine: AsyncEngine
) -> None:
    sector = new_sector()
    await create_postcode_sector(migrator_engine, sector, town=_town())
    _, live, slug = await _live(migrator_engine, sector=sector)
    agency, hidden, hidden_slug = await _live(migrator_engine, sector=sector)
    await take_down_row(migrator_engine, agency, hidden, await create_user(migrator_engine))

    r = await client.get(f"{BASE}/sitemap")
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "public, max-age=60"
    entries = {e["slug"]: e for e in r.json()["listings"]}
    assert hidden_slug not in entries
    assert set(entries[slug]) == {"slug", "updated_at"}
    async with migrator_engine.connect() as conn:
        updated = (
            await conn.execute(
                text("SELECT updated_at FROM marketplace_listings WHERE listing_id = :l"),
                {"l": live},
            )
        ).scalar_one()
    assert entries[slug]["updated_at"].replace("Z", "+00:00") == updated.isoformat()


async def test_town_and_district_filters_match_only_that_place(
    client: AsyncClient, migrator_engine: AsyncEngine
) -> None:
    """Area pages use these: `location` would also match an area label of the same name."""
    sector, other_sector, town = new_sector(), new_sector(), _town()
    await create_postcode_sector(migrator_engine, sector, town=town)
    await create_postcode_sector(migrator_engine, other_sector, town=_town())
    _, _, in_town = await _live(migrator_engine, sector=sector)
    _, _, labelled = await _live(migrator_engine, sector=other_sector, area_label=town)
    assert set(await _slugs(client, location=town)) == {in_town, labelled}
    assert await _slugs(client, town=town.lower()) == [in_town]
    district = sector.split(" ")[0]
    assert await _slugs(client, town=town, district=district.lower()) == [in_town]
    assert await _slugs(client, district=other_sector.split(" ")[0], town=town) == []


async def test_the_sitemap_has_its_own_limit(
    limited: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The site builds sitemap.xml with the crawler's address: the public bucket being spent
    must not break it."""
    monkeypatch.setattr("app.core.ratelimit._now", lambda: 1_700_000_200.0)
    for _ in range(3):
        await limited.get(f"{BASE}/areas")
    assert (await limited.get(f"{BASE}/areas")).status_code == 429
    assert (await limited.get(f"{BASE}/sitemap")).status_code == 200


async def test_a_card_says_when_the_home_is_free_and_who_advertises_it(
    client: AsyncClient, migrator_engine: AsyncEngine
) -> None:
    """The card carries what the full listing already shows: the date, whether applications are
    open and whether the advertiser is a letting agent or a private landlord."""
    sector, town = new_sector(), _town()
    await create_postcode_sector(migrator_engine, sector, town=town)
    later = TODAY + timedelta(days=40)
    _, _, agent_slug = await _live(
        migrator_engine, sector=sector, available_from=later, accepting_applications=False
    )
    owner = await create_user(migrator_engine)
    workspace, _ = await create_self_managed_workspace(migrator_engine, owner)
    _, _, landlord_slug = await _live(migrator_engine, sector=sector, agency=workspace)

    r = await client.get(f"{BASE}/search", params={"town": town})
    assert r.status_code == 200, r.text
    cards = {c["slug"]: c for c in r.json()["items"]}
    assert set(cards) == {agent_slug, landlord_slug}
    agent, landlord = cards[agent_slug], cards[landlord_slug]
    assert (agent["available_from"], agent["accepting_applications"]) == (later.isoformat(), False)
    assert (agent["advertiser_is_agent"], landlord["advertiser_is_agent"]) == (True, False)
    assert landlord["advertiser_label"] == "Private landlord"
    assert (landlord["available_from"], landlord["accepting_applications"]) == (
        TODAY.isoformat(),
        True,
    )
    # Nothing on a card that the listing itself does not show, and the same values.
    for slug, card in cards.items():
        listing = (await client.get(f"{BASE}/listings/{slug}")).json()
        assert card["advertiser_is_agent"] is listing["advertiser"]["is_agent"]
        for field in ("available_from", "accepting_applications", "advertiser_label"):
            assert card[field] == listing[field]
        assert set(card) - set(listing) == {"photo", "distance_miles", "advertiser_is_agent"}


async def test_a_card_is_not_returned_once_its_workspace_cannot_advertise(
    client: AsyncClient, migrator_engine: AsyncEngine
) -> None:
    """The join that brings the advertiser's kind must not widen what the public sees."""
    sector, town = new_sector(), _town()
    await create_postcode_sector(migrator_engine, sector, town=town)
    agency, _, slug = await _live(migrator_engine, sector=sector)
    _, _, other = await _live(migrator_engine, sector=sector)
    assert set(await _slugs(client, town=town)) == {slug, other}
    async with migrator_engine.begin() as conn:
        await conn.execute(
            text("UPDATE agencies SET advertising_status = 'refused' WHERE id = :a"), {"a": agency}
        )
    assert await _slugs(client, town=town) == [other]
    r = await client.get(f"{BASE}/search", params={"town": town})
    assert r.json()["total"] == 1


async def test_areas_list_postcode_districts_in_natural_order(
    client: AsyncClient, migrator_engine: AsyncEngine
) -> None:
    """M4 comes before M14: as text the districts would sort the other way."""
    town = _town()
    letters = "ABCDEFGHJKLMNPRSTUWXYZ"
    prefix = "Z" + secrets.choice(letters)
    made = [f"{prefix}14", f"{prefix}4", f"{prefix}2A", f"{prefix}10", f"{prefix}2"]
    for district in made:
        sector = f"{district} {secrets.choice('0123456789')}"
        await create_postcode_sector(migrator_engine, sector, town=town)
        await _live(migrator_engine, sector=sector, town=town, photo=False)
    r = await client.get(f"{BASE}/areas")
    assert r.status_code == 200, r.text
    (entry,) = [t for t in r.json()["towns"] if t["name"] == town]
    assert [d["district"] for d in entry["districts"]] == [
        f"{prefix}2",
        f"{prefix}2A",
        f"{prefix}4",
        f"{prefix}10",
        f"{prefix}14",
    ]
    assert entry["count"] == 5


async def test_areas_leave_out_a_town_the_advertiser_typed(
    client: AsyncClient, migrator_engine: AsyncEngine
) -> None:
    """A listing whose postcode sector is not in the postcode data carries the town typed for
    the property. It is shown and found, but it makes no town and no district in the areas."""
    sector, town = new_sector(), _town()
    await create_postcode_sector(migrator_engine, sector, town=town)
    district = sector.split(" ")[0]
    # A known sector: the town is the postcode data's, whatever was typed for the property.
    _, _, placed = await _live(migrator_engine, sector=sector, town="Typed Over")
    # Unknown sectors (never loaded): one with a town of its own, one that types a real town.
    unknown, same_unknown = new_sector(), new_sector()
    typed_town = f"Zy{uuid.uuid4().hex[:8]} <b>typed</b>"
    typed_area = f"Area {uuid.uuid4().hex[:8]}"
    _, _, typed = await _live(
        migrator_engine, sector=unknown, town=typed_town, area_label=typed_area
    )
    _, _, same_name = await _live(migrator_engine, sector=same_unknown, town=town)

    r = await client.get(f"{BASE}/areas")
    assert r.status_code == 200, r.text
    towns = {t["name"]: t for t in r.json()["towns"]}
    # The real town counts only the listing the postcode data places there, in its district.
    assert towns[town] == {
        "name": town,
        "slug": town.lower(),
        "count": 1,
        "districts": [{"district": district, "slug": district.lower(), "count": 1}],
    }
    assert typed_town not in towns and "Typed Over" not in towns
    districts = {d["district"] for t in r.json()["towns"] for d in t["districts"]}
    assert districts.isdisjoint({unknown.split(" ")[0], same_unknown.split(" ")[0]})
    assert typed_town[:10] not in r.text

    # The listing itself is still shown, with the town as typed...
    detail = await client.get(f"{BASE}/listings/{typed}")
    assert detail.status_code == 200, detail.text
    assert (detail.json()["town"], detail.json()["postcode_district"]) == (
        typed_town,
        unknown.split(" ")[0],
    )
    # ...and still found: by its town, its district and its area, in the suggestions and in
    # the sitemap.
    assert await _slugs(client, location=typed_town) == [typed]
    assert await _slugs(client, town=typed_town) == [typed]
    assert await _slugs(client, location=unknown.split(" ")[0]) == [typed]
    assert await _slugs(client, location=typed_area) == [typed]
    assert set(await _slugs(client, town=town)) == {placed, same_name}
    suggested = (await client.get(f"{BASE}/locations", params={"q": typed_town[:10]})).json()
    assert {"kind": "town", "name": typed_town} in suggested
    sitemap = (await client.get(f"{BASE}/sitemap")).text
    assert typed in sitemap and same_name in sitemap and placed in sitemap


async def test_areas_are_empty_of_a_town_once_only_typed_listings_remain(
    client: AsyncClient, migrator_engine: AsyncEngine
) -> None:
    """Taking down the last listing the postcode data places in a town removes the town, even
    while a listing that only typed the same name is still live."""
    sector, town = new_sector(), _town()
    await create_postcode_sector(migrator_engine, sector, town=town)
    agency, placed, _ = await _live(migrator_engine, sector=sector)
    _, _, typed = await _live(migrator_engine, sector=new_sector(), town=town)

    def names(body: dict[str, Any]) -> set[str]:
        return {t["name"] for t in body["towns"]}

    assert town in names((await client.get(f"{BASE}/areas")).json())
    await take_down_row(migrator_engine, agency, placed, await create_user(migrator_engine))
    assert town not in names((await client.get(f"{BASE}/areas")).json())
    assert await _slugs(client, town=town) == [typed]
