# Public Marketplace Part 02: Backend API and Operator Tools Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The public marketplace API (search with filters and radius, listing detail, location suggestions, area counts), public reports with abuse controls and retention, the platform operator role with command-only grants and a 30-minute idle timeout, the operator API (reports queue, listing lookup, take down, restore, dismiss) with audit rows, the take-down banner field for the agency side, the apply refusal for taken-down listings, and the isolation matrix that pins it all.

**Architecture:** All new code lives in `app/marketplace/`. `search.py` and `public_router.py` serve `/api/v1/public/marketplace` from the copy and the postcode tables only, with no session and no agency scope. `reports.py` stores reports with a keyed hash of the IP and purges them in the daily job. `operators.py` adds `require_operator(permission)`, the session idle cap and the grant, revoke and list commands. `moderation.py` and `operator_router.py` serve `/api/v1/operator`, reading the copy, `listing_moderation` and `listing_reports`; a take-down writes the moderation record and hides the copy row in one transaction. `ListingOut` gains `moderation` from the open record.

**Tech Stack:** As part 01. No new dependencies.

**Spec:** `docs/superpowers/specs/2026-12-16-public-marketplace-design.md`, sections 3 (items 3, 6, 7), 4, 6.1, 7, 10, 11 (backend items). Overview, contracts and plan-writer notes: `docs/superpowers/plans/2026-12-16-marketplace-00-overview.md`. Builds on part 01 (`2026-12-16-marketplace-01-backend-data.md`).

## Global Constraints

Everything in the overview's "Global Constraints" applies. In addition, for this part:

- Public reads answer `Cache-Control: public, max-age=60`, the 410 included; reports answer `Cache-Control: no-store`.
- The public and operator routers never call `get_ctx`, `require` or `set_db_scope` with an agency; they read only `marketplace_listings`, `postcode_sectors`, `postcodes`, `listing_moderation`, `listing_reports` and `platform_operators`.
- Test settings raise `rate_limit_reports_per_hour` to 10,000 (like the other limits) so the shared Redis does not throttle tests; the rate-limit tests build their own app with the real limit and their own client address.
- Every verbatim message is in the overview's "Messages, verbatim" table.

## Plan-writer notes

The overview's notes 4 to 9, 16 to 18, 23 to 25, 31 and 32 apply to this part. Specific to it:

1. **Query model.** `GET /search` takes a Pydantic model as `Annotated[SearchQuery, Query()]`, so every filter is its own query parameter in the OpenAPI document and the public site gets typed parameters. Rules that span fields are checked in `search._check` and raised as `RequestValidationError` with `loc ("query", field)`, so they look like any other field error.
2. **Distance in SQL.** The haversine formula runs in Postgres on the sector centres (`least(a, 1.0)` guards rounding); listings without a position are filtered out only when `near` is used.
3. **Operator detail when a listing has left the copy.** The detail still answers when there is an open take-down or open reports for the slug, with `listing: null`; it answers 404 only when nothing at all is known about the slug.
4. **Concurrency.** A take-down locks the copy row (`FOR UPDATE`) before checking for an open record; a restore locks the open record. The unique index on open records is the last guard.
5. **Isolation matrix.** The public and operator routes are classified as outside the agency matrix (they never take an agency scope), and two new matrix tests pin the operator boundary in both directions: an operator without a membership gets 403 on every agency, property, application, tenancy, membership, people and workspace route (and nothing changes), and every member role gets 403 on every operator route (and nothing is taken down).

## File Structure

| File | Responsibility | Task |
|---|---|---|
| `backend/app/core/errors.py` (modify) | `Gone` (410) | A-1 |
| `backend/app/marketplace/schemas.py`, `search.py`, `public_router.py` (create) | Public API schemas, reads and routes | A-1 (router also A-2) |
| `backend/app/main.py` (modify) | Include the marketplace and operator routers | A-1, A-4 |
| `backend/tests/factories.py` (modify) | `take_down_row`, `make_operator` | A-1, A-3 |
| `backend/tests/integration/test_marketplace_public_api.py` (create) | Search, filters, sorts, paging, radius, 422s, 410 rules, locations, areas, shared limit | A-1 |
| `backend/app/core/config.py` (modify) | Report limit and salt; operator idle timeout | A-2, A-3 |
| `backend/app/core/ratelimit.py` (modify) | Window and detail parameters | A-2 |
| `backend/app/marketplace/reports.py` (create) | Submit, hash, purge | A-2 |
| `backend/app/cli.py` (modify) | Purge output; operator commands | A-2, A-3 |
| `backend/tests/conftest.py` (modify) | Test report limit | A-2 |
| `backend/tests/integration/test_marketplace_reports.py` (create) | Storage, honeypot, duplicates, 410, 422s, limit, retention, purge output | A-2 |
| `backend/tests/integration/test_retention.py`, `backend/tests/unit/test_config.py`, `backend/tests/unit/test_cli_openapi.py` (modify) | New purge output; salt rule; non-local settings need the salt | A-2 (config test also A-3) |
| `backend/app/auth/sessions.py`, `router.py`, `schemas.py` (modify) | Per-session idle cap; operators' sign-in; `operator_permissions` on `/me` | A-3 |
| `backend/app/marketplace/operators.py` (create) | `require_operator`, idle cap, commands | A-3 |
| `backend/tests/integration/test_platform_operators.py` (create) | Commands, `/me`, idle timeout, refusals, CSRF | A-3 (more in A-4) |
| `backend/tests/integration/test_sessions.py` (modify) | Shorter idle cap | A-3 |
| `backend/app/marketplace/moderation.py`, `operator_router.py` (create) | Operator API | A-4 |
| `backend/app/listings/schemas.py`, `repository.py`, `service.py` (modify) | `ListingOut.moderation` (banner) | A-4 |
| `backend/tests/integration/test_moderation_api.py` (create) | Queue, detail, take down everywhere, refusals, restore, dismiss, lookup, banner | A-4 |
| `backend/tests/isolation/test_isolation_matrix.py` (modify) | Route classification; operator boundary tests | A-1, A-2, A-4, A-5 |
| `frontend/openapi.json`, `frontend/src/api/schema.d.ts` (regenerate), `frontend/src/test/fixtures.ts` (modify) | New routes and fields | A-1 to A-4 |

## Task graph

| ID | Task | Depends on |
|---|---|---|
| A-1 | Public marketplace search, listing, locations and areas | part 01 |
| A-2 | Report a listing: abuse controls and retention | A-1 |
| A-3 | Platform operator role, commands and the 30-minute idle timeout | A-2 |
| A-4 | Operator API, take-down effects and the banner field | A-3 |
| A-5 | Isolation matrix for operators; full gate | A-4 |

---

### Task A-1: Public marketplace search, listing, locations and areas

**Depends on:** part 01 (D-5).

**Files:**
- Create: `backend/app/marketplace/public_router.py`, `backend/app/marketplace/schemas.py`, `backend/app/marketplace/search.py`, `backend/tests/integration/test_marketplace_public_api.py`
- Modify: `backend/app/core/errors.py`, `backend/app/main.py`, `backend/tests/factories.py`, `backend/tests/isolation/test_isolation_matrix.py`
- Regenerate (commands in the steps, never edited by hand): `frontend/openapi.json`, `frontend/src/api/schema.d.ts`

**Interfaces:**
- Consumes: `MarketplaceListing`, `PostcodeSector`, `Postcode` (part 01); `public_url` (`app/listings/media_keys.py`); `PublicPhoto`; `normalise_postcode`; `rate_limit("public", "rate_limit_public_per_minute")`; factories `sync_listing`, `new_sector`, `postcode_in`, `create_postcode_sector`.
- Produces:
  - `app.core.errors.Gone` (410, type `gone`, title "This property is no longer available").
  - `app.marketplace.schemas`: every schema in the overview's public and operator API contracts (`MarketplaceCardOut`, `SearchOut`, `MarketplaceListingOut`, `LocationOut`, `AreasOut`, `TownCountOut`, `DistrictCountOut`, `ReportIn`, `ReportReceivedOut`, `OperatorListingOut`, `ModerationOut`, `ReportOut`, `OperatorListingDetailOut`, `ReportGroupOut`, `ReportGroupsOut`, `TakeDownIn`, `RestoreIn`), `RADII_MILES`, `PAGE_SIZE = 24`.
  - `app.marketplace.search`: `SearchQuery`, `search(db, q, base_url) -> SearchOut`, `get_listing(db, slug, base_url)`, `locations(db, q)`, `areas(db)`, `resolve_near(db, raw)`, `distance_miles(lat, lng)`, `round_half_mile(miles)`, `area_slug(name)`, `listing_out(row, base_url) -> dict`, `NEAR_NOT_FOUND`.
  - Routes `GET /api/v1/public/marketplace/search`, `/listings/{slug}`, `/locations`, `/areas`.
  - Factory `take_down_row(engine, agency_id, listing_id, operator, reason="scam")`.

What this task proves: search by town, district or area label returns public cards only; every filter, the three sorts and paging (24 a page) work; radius search measures between sector centres, rounds to the half mile, sorts nearest first, defaults to 3 miles and leaves out listings without a position (only there); a postcode, sector, district or town works as the place; bad filters are 422 field errors with the exact messages; the detail answers 200 with public fields only, and 410 with the same reason-free body for taken-down, closed, unknown and malformed slugs, cached for 60 seconds; locations and areas list live listings only; no session is used; search and detail share the existing public limit.

- [ ] **Step 1: Write the failing tests**

`backend/tests/factories.py` (change):
```diff
diff --git a/backend/tests/factories.py b/backend/tests/factories.py
index 891b0fd..5191863 100644
--- a/backend/tests/factories.py
+++ b/backend/tests/factories.py
@@ -542,3 +542,19 @@ async def marketplace_row(engine: AsyncEngine, listing_id: UUID) -> dict[str, An
             )
         ).one_or_none()
     return dict(row._mapping) if row else None
+
+
+async def take_down_row(
+    engine: AsyncEngine, agency_id: UUID, listing_id: UUID, operator: UUID, reason: str = "scam"
+) -> None:
+    """An open take-down written directly, then the copy re-synced (test shortcut)."""
+    async with engine.begin() as conn:
+        await conn.execute(
+            text(
+                "INSERT INTO listing_moderation (listing_id, slug, agency_id, reason, note, "
+                "operator_user_id) SELECT id, slug, agency_id, :r, 'Test note', :o "
+                "FROM listings WHERE id = :l"
+            ),
+            {"l": listing_id, "o": operator, "r": reason},
+        )
+    await sync_listing(engine, agency_id, listing_id)
```

`backend/tests/integration/test_marketplace_public_api.py` (new file):
```python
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
) -> tuple[UUID, UUID, str]:
    """(agency, listing, slug) of a published listing already in the copy."""
    agency = await create_agency(engine)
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
        "advertiser_label",
        "photo",
        "distance_miles",
    }
    assert card["slug"] == slug and card["town"] == town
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
```

`backend/tests/isolation/test_isolation_matrix.py` (change):
```diff
diff --git a/backend/tests/isolation/test_isolation_matrix.py b/backend/tests/isolation/test_isolation_matrix.py
index b4a7934..123ea35 100644
--- a/backend/tests/isolation/test_isolation_matrix.py
+++ b/backend/tests/isolation/test_isolation_matrix.py
@@ -565,6 +565,12 @@ NOT_AGENCY_RECORD_ROUTES = {
     ("POST", "/api/v1/workspaces"),
     ("GET", "/api/v1/workspaces/current"),
     ("PATCH", "/api/v1/workspaces/current"),
+    # Public marketplace (sub-project 5a): no session and no agency scope; it reads only the
+    # public copy and the postcode tables. Tested in test_marketplace_public_api.py.
+    ("GET", "/api/v1/public/marketplace/search"),
+    ("GET", "/api/v1/public/marketplace/listings/{}"),
+    ("GET", "/api/v1/public/marketplace/locations"),
+    ("GET", "/api/v1/public/marketplace/areas"),
 }
 NON_API_ROUTES = {"/api/health/live", "/api/health/ready"}
 # The lettings permissions each role must hold (spec section 3), as literals.
```

- [ ] **Step 2: Run the tests to verify they fail**

Run (from `backend/`): `uv run pytest -q tests/integration/test_marketplace_public_api.py`
Expected: FAIL: every request answers 404 (the routes do not exist) and the factory import fails.

- [ ] **Step 3: Add `Gone`, the schemas, the reads and the public router**

`backend/app/core/errors.py` (change):
```diff
diff --git a/backend/app/core/errors.py b/backend/app/core/errors.py
index 597d6ed..63343a3 100644
--- a/backend/app/core/errors.py
+++ b/backend/app/core/errors.py
@@ -54,6 +54,12 @@ class Conflict(ProblemError):
     status, type_, title = 409, "conflict", "Conflict"
 
 
+class Gone(ProblemError):
+    """A public listing that is closed, taken down or unknown. The body never says which."""
+
+    status, type_, title = 410, "gone", "This property is no longer available"
+
+
 class RateLimited(ProblemError):
     status, type_, title = 429, "rate-limited", "Too many requests"
 
```

`backend/app/main.py` (change):
```diff
diff --git a/backend/app/main.py b/backend/app/main.py
index 6838353..fd70b3e 100644
--- a/backend/app/main.py
+++ b/backend/app/main.py
@@ -27,6 +27,7 @@ from app.core.redis import build_redis
 from app.listings.public_router import router as public_listings_router
 from app.listings.resolver import ListingResolver
 from app.listings.router import router as listings_router
+from app.marketplace.public_router import router as marketplace_router
 from app.people.router import router as people_router
 from app.properties.resolver import PropertyResolver
 from app.properties.router import router as properties_router
@@ -114,4 +115,6 @@ def create_app(
     app.include_router(applications_router)
     register_resolver("application", ApplicationResolver())
     app.include_router(people_router)
+    # Public marketplace: no agency scope, no resolver.
+    app.include_router(marketplace_router)
     return app
```

`backend/app/marketplace/public_router.py` (new file):
```python
"""Public marketplace API (spec 6.1): no session, no CSRF, no agency scope.

Every read answers with `Cache-Control: public, max-age=60` (the 410 too).
"""

import re
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db
from app.core.errors import Gone
from app.core.ratelimit import rate_limit
from app.marketplace import search
from app.marketplace.schemas import (
    AreasOut,
    LocationOut,
    MarketplaceListingOut,
    SearchOut,
)

router = APIRouter(prefix="/api/v1/public/marketplace", tags=["marketplace"])
CACHE_CONTROL = "public, max-age=60"
SLUG = re.compile(r"[A-Za-z0-9]{12}")
# Search and detail share the existing public limit (one bucket with the listing payload).
_public = [Depends(rate_limit("public", "rate_limit_public_per_minute"))]


def _base_url(request: Request) -> str:
    base: str = request.app.state.settings.media_public_base_url
    return base


@router.get("/search", response_model=SearchOut, dependencies=_public)
async def search_listings(
    q: Annotated[search.SearchQuery, Query()],
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> SearchOut:
    out = await search.search(db, q, _base_url(request))
    response.headers["Cache-Control"] = CACHE_CONTROL
    return out


@router.get(
    "/listings/{slug}",
    response_model=MarketplaceListingOut,
    dependencies=_public,
    responses={410: {"description": "Closed, taken down or unknown (the body never says which)"}},
)
async def get_listing(
    slug: str, request: Request, response: Response, db: AsyncSession = Depends(get_db)
) -> MarketplaceListingOut:
    out = await search.get_listing(db, slug, _base_url(request)) if SLUG.fullmatch(slug) else None
    if out is None:
        raise Gone(headers={"Cache-Control": CACHE_CONTROL})
    response.headers["Cache-Control"] = CACHE_CONTROL
    return out


@router.get("/locations", response_model=list[LocationOut], dependencies=_public)
async def suggest_locations(
    response: Response,
    q: Annotated[str, Query(min_length=2, max_length=60)],
    db: AsyncSession = Depends(get_db),
) -> list[LocationOut]:
    out = await search.locations(db, q)
    response.headers["Cache-Control"] = CACHE_CONTROL
    return out


@router.get("/areas", response_model=AreasOut, dependencies=_public)
async def list_areas(response: Response, db: AsyncSession = Depends(get_db)) -> AreasOut:
    out = await search.areas(db)
    response.headers["Cache-Control"] = CACHE_CONTROL
    return out
```

`backend/app/marketplace/schemas.py` (new file):
```python
from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.listings.schemas import PublicPhoto
from app.properties.schemas import Furnishing, PropertyType, RentFrequency

ReportReason = Literal["scam", "discriminatory", "misleading", "already_let", "offensive", "other"]
SortOrder = Literal["newest", "price_asc", "price_desc", "nearest"]
LocationKind = Literal["town", "district", "area"]
RADII_MILES = (0.5, 1.0, 3.0, 5.0, 10.0, 20.0)
PAGE_SIZE = 24


class MarketplaceCardOut(BaseModel):
    """One search result (spec 6.1). Public fields only."""

    model_config = ConfigDict(extra="forbid")
    slug: str
    headline: str
    town: str
    postcode_district: str
    area_label: str
    rent_pence: int
    rent_frequency: RentFrequency
    rent_pcm_pence: int
    bedrooms: int
    property_type: PropertyType
    advertiser_label: str
    photo: PublicPhoto | None
    # Rounded to the nearest half mile (at least 0.5); only when searching near a place.
    distance_miles: float | None


class SearchOut(BaseModel):
    items: list[MarketplaceCardOut]
    page: int
    page_size: int
    total: int
    total_pages: int


class MarketplaceListingOut(BaseModel):
    """The full public listing from the copy: spec 5.1 without the internal columns."""

    model_config = ConfigDict(extra="forbid")
    slug: str
    headline: str
    description: str
    area_label: str
    town: str
    postcode_district: str
    property_type: PropertyType
    bedrooms: int
    bathrooms: int
    furnishing: Furnishing
    rent_pence: int
    rent_frequency: RentFrequency
    rent_pcm_pence: int
    deposit_pence: int | None
    available_from: date
    accepting_applications: bool
    published_at: datetime
    advertiser_label: str
    photos: list[PublicPhoto]
    apply_path: str


class LocationOut(BaseModel):
    kind: LocationKind
    name: str


class DistrictCountOut(BaseModel):
    district: str
    slug: str
    count: int


class TownCountOut(BaseModel):
    name: str
    slug: str
    count: int
    districts: list[DistrictCountOut]


class AreasOut(BaseModel):
    towns: list[TownCountOut]


class ReportIn(BaseModel):
    """Public report form (spec 7.1). `website` is a honeypot that people never fill in."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    slug: str = Field(pattern=r"^[A-Za-z0-9]{12}$")
    reason: ReportReason
    note: str | None = Field(None, max_length=1000)
    contact_email: EmailStr | None = None
    website: str | None = Field(None, max_length=200)

    @field_validator("note", "contact_email", "website", mode="before")
    @classmethod
    def _blank_to_none(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value


class ReportReceivedOut(BaseModel):
    received: bool = True


# ---- Operator API (spec 7.3): public listing fields and report contents only ----


class OperatorListingOut(MarketplaceListingOut):
    hidden_at: datetime | None
    hidden_reason: ReportReason | None


class ModerationOut(BaseModel):
    reason: ReportReason
    note: str
    hidden_at: datetime


class ReportOut(BaseModel):
    id: UUID
    reason: ReportReason
    note: str | None
    contact_email: str | None
    created_at: datetime


class OperatorListingDetailOut(BaseModel):
    slug: str
    listing: OperatorListingOut | None  # None when it is no longer on the marketplace
    moderation: ModerationOut | None
    open_reports: list[ReportOut]


class ReportGroupOut(BaseModel):
    slug: str
    headline: str | None
    town: str | None
    on_marketplace: bool
    hidden: bool
    open_reports: int
    reasons: dict[str, int]
    latest_report_at: datetime


class ReportGroupsOut(BaseModel):
    items: list[ReportGroupOut]
    page: int
    total: int
    total_pages: int


class TakeDownIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    reason: ReportReason
    note: str = Field(min_length=1, max_length=1000)


class RestoreIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    note: str = Field(min_length=1, max_length=1000)
```

`backend/app/marketplace/search.py` (new file):
```python
"""Public marketplace reads (spec 6.1): search, detail, location suggestions, area counts.

Reads `marketplace_listings`, `postcode_sectors` and `postcodes` only. Never sets an agency
scope and never reads an agency table. Hidden rows are excluded from every read here.
"""

import math
import re
from datetime import date
from typing import Any
from uuid import UUID

from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, Field
from sqlalchemy import ColumnElement, Select, and_, func, literal, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.listings.media_keys import public_url
from app.listings.schemas import PublicPhoto
from app.marketplace.models import MarketplaceListing, Postcode, PostcodeSector
from app.marketplace.schemas import (
    PAGE_SIZE,
    RADII_MILES,
    AreasOut,
    DistrictCountOut,
    LocationOut,
    MarketplaceCardOut,
    MarketplaceListingOut,
    SearchOut,
    SortOrder,
    TownCountOut,
)
from app.properties.schemas import Furnishing, PropertyType, normalise_postcode

EARTH_RADIUS_MILES = 3958.8
NEAR_NOT_FOUND = "We couldn't find that postcode or place"
SECTOR = re.compile(r"[A-Z]{1,2}[0-9][A-Z0-9]? [0-9]")
DISTRICT = re.compile(r"[A-Z]{1,2}[0-9][A-Z0-9]?")
M = MarketplaceListing


class SearchQuery(BaseModel):
    """Query string of GET /search. Rents are whole pounds per month."""

    location: str | None = Field(None, min_length=1, max_length=100)
    near: str | None = Field(None, min_length=1, max_length=100)
    radius_miles: float | None = None
    min_rent_pcm: int | None = Field(None, ge=0, le=1_000_000)
    max_rent_pcm: int | None = Field(None, ge=0, le=1_000_000)
    min_beds: int | None = Field(None, ge=0, le=20)
    max_beds: int | None = Field(None, ge=0, le=20)
    property_type: list[PropertyType] = []
    furnishing: list[Furnishing] = []
    available_by: date | None = None
    accepting_applications: bool | None = None
    sort: SortOrder = "newest"
    page: int = Field(1, ge=1, le=1000)


def _invalid(field: str, message: str, value: object) -> RequestValidationError:
    return RequestValidationError(
        [{"type": "value_error", "loc": ("query", field), "msg": message, "input": value}]
    )


def _check(q: SearchQuery) -> None:
    """Rules across fields, as field errors (spec 6.1: bad filter values are 422)."""
    if q.location and q.near:
        raise _invalid("near", "Search in a place or near a place, not both", q.near)
    if q.radius_miles is not None and q.radius_miles not in RADII_MILES:
        raise _invalid(
            "radius_miles", "Choose a radius of 0.5, 1, 3, 5, 10 or 20 miles", q.radius_miles
        )
    if q.radius_miles is not None and not q.near:
        raise _invalid("radius_miles", "Choose a place to search near", q.radius_miles)
    if q.sort == "nearest" and not q.near:
        raise _invalid("sort", "Sorting by distance needs a place to search near", q.sort)
    if q.min_rent_pcm is not None and q.max_rent_pcm is not None:
        if q.min_rent_pcm > q.max_rent_pcm:
            raise _invalid(
                "max_rent_pcm", "The maximum rent must be at least the minimum", q.max_rent_pcm
            )
    if q.min_beds is not None and q.max_beds is not None and q.min_beds > q.max_beds:
        raise _invalid("max_beds", "The maximum bedrooms must be at least the minimum", q.max_beds)


async def resolve_near(db: AsyncSession, raw: str) -> tuple[float, float] | None:
    """Centre to measure from: a postcode's sector centre, a sector, a district (mean of its
    sectors) or a town (mean of its sectors). None when unknown."""
    text = re.sub(r"\s+", " ", raw.strip())
    try:
        postcode = normalise_postcode(text)
    except ValueError:
        postcode = None
    if postcode is not None:
        row = (
            await db.execute(
                select(PostcodeSector.lat, PostcodeSector.lng)
                .join(Postcode, Postcode.sector == PostcodeSector.sector)
                .where(Postcode.postcode == postcode)
            )
        ).one_or_none()
        return (row.lat, row.lng) if row else None
    upper = text.upper()
    if SECTOR.fullmatch(upper):
        where: ColumnElement[bool] = PostcodeSector.sector == upper
    elif DISTRICT.fullmatch(upper):
        where = PostcodeSector.district == upper
    else:
        where = func.lower(PostcodeSector.town) == text.lower()
    row = (
        await db.execute(
            select(func.avg(PostcodeSector.lat), func.avg(PostcodeSector.lng)).where(where)
        )
    ).one()
    return (float(row[0]), float(row[1])) if row[0] is not None else None


def distance_miles(lat: float, lng: float) -> ColumnElement[float]:
    """Great-circle distance from (lat, lng) to the row's sector centre (haversine)."""
    dlat = func.radians(M.sector_lat - lat) / 2
    dlng = func.radians(M.sector_lng - lng) / 2
    a = func.power(func.sin(dlat), 2) + func.cos(math.radians(lat)) * func.cos(
        func.radians(M.sector_lat)
    ) * func.power(func.sin(dlng), 2)
    return literal(2 * EARTH_RADIUS_MILES) * func.asin(func.sqrt(func.least(a, 1.0)))


def round_half_mile(miles: float) -> float:
    """Nearest half mile, never below half a mile ("about 0.5 miles" at the closest)."""
    return max(0.5, round(miles * 2) / 2)


def _location(text: str) -> ColumnElement[bool]:
    value = re.sub(r"\s+", " ", text.strip())
    return or_(
        func.lower(M.town) == value.lower(),
        M.postcode_district == value.upper().replace(" ", ""),
        func.lower(M.area_label) == value.lower(),
    )


def _filters(q: SearchQuery) -> list[ColumnElement[bool]]:
    where: list[ColumnElement[bool]] = [M.hidden_at.is_(None)]
    if q.location:
        where.append(_location(q.location))
    if q.min_rent_pcm is not None:
        where.append(M.rent_pcm_pence >= q.min_rent_pcm * 100)
    if q.max_rent_pcm is not None:
        where.append(M.rent_pcm_pence <= q.max_rent_pcm * 100)
    if q.min_beds is not None:
        where.append(M.bedrooms >= q.min_beds)
    if q.max_beds is not None:
        where.append(M.bedrooms <= q.max_beds)
    if q.property_type:
        where.append(M.property_type.in_(q.property_type))
    if q.furnishing:
        where.append(M.furnishing.in_(q.furnishing))
    if q.available_by is not None:
        where.append(M.available_from <= q.available_by)
    if q.accepting_applications is not None:
        where.append(M.accepting_applications.is_(q.accepting_applications))
    return where


def _photo(slug: str, photo: dict[str, Any], base_url: str) -> PublicPhoto:
    return PublicPhoto(
        large_url=public_url(base_url, slug, UUID(photo["id"]), "large"),
        thumb_url=public_url(base_url, slug, UUID(photo["id"]), "thumb"),
        width=photo["width"],
        height=photo["height"],
    )


async def search(db: AsyncSession, q: SearchQuery, base_url: str) -> SearchOut:
    _check(q)
    where = _filters(q)
    distance: ColumnElement[float] | None = None
    if q.near:
        centre = await resolve_near(db, q.near)
        if centre is None:
            raise _invalid("near", NEAR_NOT_FOUND, q.near)
        distance = distance_miles(*centre)
        # Listings without a position are left out of radius results only.
        where += [M.sector_lat.is_not(None), distance <= (q.radius_miles or 3.0)]
    count = select(func.count()).select_from(M).where(and_(*where))
    total = int((await db.execute(count)).scalar_one())
    orders: dict[str, list[ColumnElement[Any]]] = {
        "newest": [M.published_at.desc()],
        "price_asc": [M.rent_pcm_pence.asc(), M.published_at.desc()],
        "price_desc": [M.rent_pcm_pence.desc(), M.published_at.desc()],
        # _check guarantees `near` (so a distance) whenever this order is chosen.
        "nearest": [distance.asc() if distance is not None else M.published_at.desc()],
    }
    stmt: Select[Any] = (
        select(M, distance if distance is not None else literal(None))
        .where(and_(*where))
        .order_by(*orders[q.sort], M.listing_id)
        .offset((q.page - 1) * PAGE_SIZE)
        .limit(PAGE_SIZE)
    )
    items = [
        MarketplaceCardOut(
            slug=row.slug,
            headline=row.headline,
            town=row.town,
            postcode_district=row.postcode_district,
            area_label=row.area_label,
            rent_pence=row.rent_pence,
            rent_frequency=row.rent_frequency,
            rent_pcm_pence=row.rent_pcm_pence,
            bedrooms=row.bedrooms,
            property_type=row.property_type,
            advertiser_label=row.advertiser_label,
            photo=_photo(row.slug, row.photos[0], base_url) if row.photos else None,
            distance_miles=round_half_mile(miles) if miles is not None else None,
        )
        for row, miles in (await db.execute(stmt)).all()
    ]
    return SearchOut(
        items=items,
        page=q.page,
        page_size=PAGE_SIZE,
        total=total,
        total_pages=max(1, math.ceil(total / PAGE_SIZE)),
    )


def listing_out(row: MarketplaceListing, base_url: str) -> dict[str, Any]:
    """The public detail fields of a copy row, as keyword arguments."""
    return {
        "slug": row.slug,
        "headline": row.headline,
        "description": row.description,
        "area_label": row.area_label,
        "town": row.town,
        "postcode_district": row.postcode_district,
        "property_type": row.property_type,
        "bedrooms": row.bedrooms,
        "bathrooms": row.bathrooms,
        "furnishing": row.furnishing,
        "rent_pence": row.rent_pence,
        "rent_frequency": row.rent_frequency,
        "rent_pcm_pence": row.rent_pcm_pence,
        "deposit_pence": row.deposit_pence,
        "available_from": row.available_from,
        "accepting_applications": row.accepting_applications,
        "published_at": row.published_at,
        "advertiser_label": row.advertiser_label,
        "photos": [_photo(row.slug, p, base_url) for p in row.photos],
        "apply_path": f"/apply/{row.slug}",
    }


async def get_listing(db: AsyncSession, slug: str, base_url: str) -> MarketplaceListingOut | None:
    row = (
        await db.execute(select(M).where(M.slug == slug, M.hidden_at.is_(None)))
    ).scalar_one_or_none()
    return MarketplaceListingOut(**listing_out(row, base_url)) if row else None


def _like_prefix(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"{escaped}%"


async def locations(db: AsyncSession, q: str) -> list[LocationOut]:
    """Up to 10 towns, districts and areas with live listings that start with `q`."""
    pattern = _like_prefix(re.sub(r"\s+", " ", q.strip()))
    live = M.hidden_at.is_(None)
    parts = [
        select(literal("town").label("kind"), M.town.label("name"), literal(0).label("rank"))
        .where(live, M.town.ilike(pattern))
        .distinct(),
        select(literal("district"), M.postcode_district, literal(1))
        .where(live, M.postcode_district.ilike(pattern))
        .distinct(),
        select(literal("area"), M.area_label, literal(2))
        .where(live, M.area_label.ilike(pattern))
        .distinct(),
    ]
    union = parts[0].union(*parts[1:]).subquery()
    rows = await db.execute(
        select(union.c.kind, union.c.name).order_by(union.c.rank, union.c.name).limit(10)
    )
    return [LocationOut(kind=r.kind, name=r.name) for r in rows]


def area_slug(name: str) -> str:
    """URL part for a town or district: "Newcastle upon Tyne" -> "newcastle-upon-tyne"."""
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


async def areas(db: AsyncSession) -> AreasOut:
    rows = await db.execute(
        select(M.town, M.postcode_district, func.count())
        .where(M.hidden_at.is_(None))
        .group_by(M.town, M.postcode_district)
        .order_by(M.town, M.postcode_district)
    )
    towns: dict[str, TownCountOut] = {}
    for town, district, count in rows:
        slug = area_slug(town)
        if not slug:
            continue
        entry = towns.setdefault(slug, TownCountOut(name=town, slug=slug, count=0, districts=[]))
        entry.count += count
        entry.districts.append(
            DistrictCountOut(district=district, slug=area_slug(district), count=count)
        )
    return AreasOut(towns=sorted(towns.values(), key=lambda t: t.slug))
```

- [ ] **Step 4: Regenerate the client types (the schema changed)**

Run (from the repository root): `(cd backend && uv run python -m app.cli export-openapi --out ../frontend/openapi.json) && (cd frontend && npm run gen:api) && (cd frontend && npm run typecheck && npm run lint)`
Expected: the two generated files change; type-check and lint pass.

- [ ] **Step 5: Run the tests and the gate**

Run (from `backend/`): `uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest -q tests/integration/test_marketplace_public_api.py tests/isolation/test_isolation_matrix.py -k "public or covers_every_route or marketplace"`
Expected: PASS (20 selected tests).

- [ ] **Step 6: Commit**

```bash
git add backend/app/core/errors.py backend/app/main.py backend/app/marketplace/public_router.py backend/app/marketplace/schemas.py backend/app/marketplace/search.py backend/tests/factories.py backend/tests/integration/test_marketplace_public_api.py backend/tests/isolation/test_isolation_matrix.py frontend/openapi.json frontend/src/api/schema.d.ts
git commit -m "feat(backend): public marketplace search, listing, locations and areas" \
  --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```

---

### Task A-2: Report a listing: abuse controls and retention

**Depends on:** A-1.

**Files:**
- Create: `backend/app/marketplace/reports.py`, `backend/tests/integration/test_marketplace_reports.py`
- Modify: `backend/app/cli.py`, `backend/app/core/config.py`, `backend/app/core/ratelimit.py`, `backend/app/marketplace/public_router.py`, `backend/tests/conftest.py`, `backend/tests/integration/test_retention.py`, `backend/tests/isolation/test_isolation_matrix.py`, `backend/tests/unit/test_cli_openapi.py`, `backend/tests/unit/test_config.py`
- Regenerate (commands in the steps, never edited by hand): `frontend/openapi.json`, `frontend/src/api/schema.d.ts`

**Interfaces:**
- Consumes: `ReportIn`, `ReportReceivedOut`, `Gone`; `client_ip`; `ListingReport`, `MarketplaceListing`.
- Produces:
  - Settings `rate_limit_reports_per_hour: int = 5`, `report_ip_salt: str` (`LOCAL_REPORT_IP_SALT` default; outside `local` at least 32 characters and not the default).
  - `rate_limit(bucket, setting, *, window_seconds=60, detail=None)`.
  - `app.marketplace.reports`: `hash_ip(ip, salt) -> str`, `submit_report(db, body, *, ip, salt) -> bool`, `ReportPurge(ip_hashes_cleared, reports_deleted)`, `purge_reports(engine, *, now=None)`.
  - Route `POST /api/v1/public/marketplace/reports` (202).
  - `purge-applications` prints `{"purged", "report_ip_hashes_cleared", "reports_deleted"}`.

What this task proves: a report is stored with a keyed hash of the address and never logs its note or email; a repeat within a day and a filled honeypot answer exactly like a stored report but store nothing, and a day later the same address may report again; taken-down and unknown listings answer 410; malformed reports are 422; the sixth report in an hour from one address is 429 with the exact message and `Retry-After: 3600`; the daily job clears hashes older than 30 days and deletes reports resolved more than 12 months ago, and is idempotent; the salt is required outside local.

- [ ] **Step 1: Write the failing tests**

`backend/tests/conftest.py` (change):
```diff
diff --git a/backend/tests/conftest.py b/backend/tests/conftest.py
index e44a1ff..220b644 100644
--- a/backend/tests/conftest.py
+++ b/backend/tests/conftest.py
@@ -81,6 +81,7 @@ def settings(migrated_db: dict[str, str], redis_url: str) -> Settings:
         rate_limit_auth_per_minute=10_000,
         rate_limit_invite_per_minute=10_000,
         rate_limit_public_per_minute=10_000,
+        rate_limit_reports_per_hour=10_000,
         media_bucket="test-media",
         media_public_base_url="https://media.test/media",
     )
```

`backend/tests/integration/test_marketplace_reports.py` (new file):
```python
"""Public "Report this listing" (spec 7.1): abuse controls, storage and retention."""

import argparse
import json
import logging
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from asgi_lifespan import LifespanManager
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app import cli
from app.core.config import Settings
from app.main import create_app
from app.marketplace.reports import hash_ip, purge_reports
from tests.factories import (
    create_agency,
    create_listing,
    create_listing_photo,
    create_property,
    create_user,
    random_slug,
    sync_listing,
    take_down_row,
)
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito

pytestmark = pytest.mark.integration
URL = "/api/v1/public/marketplace/reports"


async def _live(engine: AsyncEngine) -> tuple[UUID, UUID, str]:
    agency = await create_agency(engine)
    slug = random_slug()
    listing = await create_listing(
        engine, agency, await create_property(engine, agency), status="published", slug=slug
    )
    await create_listing_photo(engine, agency, listing)
    await sync_listing(engine, agency, listing)
    return agency, listing, slug


async def _reports(engine: AsyncEngine, listing: UUID) -> list[dict[str, Any]]:
    async with engine.connect() as conn:
        rows = await conn.execute(
            text("SELECT * FROM listing_reports WHERE listing_id = :l ORDER BY created_at"),
            {"l": listing},
        )
        return [dict(r._mapping) for r in rows]


@pytest.fixture
async def from_ip(settings: Settings, cognito: FakeCognito) -> AsyncIterator[Any]:
    """Clients that each come from their own address."""
    app = create_app(settings, idp=FakeIdentityProvider(), http_transport=cognito.transport())
    async with LifespanManager(app) as m:
        clients: list[AsyncClient] = []

        def make(ip: str) -> AsyncClient:
            c = AsyncClient(transport=ASGITransport(app=m.app, client=(ip, 1)), base_url="http://t")
            clients.append(c)
            return c

        yield make
        for c in clients:
            await c.aclose()


async def test_a_report_is_stored_with_a_salted_ip_hash(
    from_ip: Any, migrator_engine: AsyncEngine, settings: Settings, caplog: pytest.LogCaptureFixture
) -> None:
    _, listing, slug = await _live(migrator_engine)
    caplog.set_level(logging.DEBUG)
    r = await from_ip("198.51.100.7").post(
        URL,
        json={
            "slug": slug,
            "reason": "scam",
            "note": "Asked for a deposit by bank transfer before any viewing",
            "contact_email": "reporter@example.com",
            "website": "",
        },
    )
    assert r.status_code == 202, r.text
    assert r.json() == {"received": True}
    assert r.headers["cache-control"] == "no-store"
    (row,) = await _reports(migrator_engine, listing)
    assert (row["reason"], row["listing_slug"], row["contact_email"]) == (
        "scam",
        slug,
        "reporter@example.com",
    )
    assert row["ip_hash"] == hash_ip("198.51.100.7", settings.report_ip_salt)
    assert "198.51.100.7" not in row["ip_hash"]
    assert (row["resolved_at"], row["resolution"]) == (None, None)
    # Notes and emails never reach the logs.
    assert "bank transfer" not in caplog.text and "reporter@example.com" not in caplog.text


async def test_duplicates_and_the_honeypot_answer_alike_without_storing(
    from_ip: Any, migrator_engine: AsyncEngine
) -> None:
    _, listing, slug = await _live(migrator_engine)
    same = from_ip("198.51.100.8")
    first = await same.post(URL, json={"slug": slug, "reason": "misleading"})
    again = await same.post(URL, json={"slug": slug, "reason": "offensive", "note": "Twice"})
    bot = await from_ip("198.51.100.9").post(
        URL, json={"slug": slug, "reason": "other", "website": "http://spam.test"}
    )
    other = await from_ip("198.51.100.10").post(URL, json={"slug": slug, "reason": "already_let"})
    assert [r.status_code for r in (first, again, bot, other)] == [202, 202, 202, 202]
    assert first.json() == again.json() == bot.json() == other.json()
    assert [r["reason"] for r in await _reports(migrator_engine, listing)] == [
        "misleading",
        "already_let",
    ]
    # A day later the same address may report the listing again.
    async with migrator_engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE listing_reports SET created_at = created_at - interval '25 hours' "
                "WHERE listing_id = :l"
            ),
            {"l": listing},
        )
    await same.post(URL, json={"slug": slug, "reason": "scam"})
    assert len(await _reports(migrator_engine, listing)) == 3


async def test_hidden_closed_or_unknown_listings_cannot_be_reported(
    from_ip: Any, migrator_engine: AsyncEngine
) -> None:
    agency, listing, slug = await _live(migrator_engine)
    await take_down_row(migrator_engine, agency, listing, await create_user(migrator_engine))
    client = from_ip("198.51.100.11")
    for target in (slug, random_slug()):
        r = await client.post(URL, json={"slug": target, "reason": "scam"})
        assert r.status_code == 410, r.text
    assert await _reports(migrator_engine, listing) == []


@pytest.mark.parametrize(
    "body",
    [
        {"slug": "short", "reason": "scam"},
        {"slug": "abcdefABCDEF", "reason": "rude"},
        {"slug": "abcdefABCDEF", "reason": "scam", "note": "x" * 1001},
        {"slug": "abcdefABCDEF", "reason": "scam", "contact_email": "not-an-email"},
        {"slug": "abcdefABCDEF", "reason": "scam", "extra": "field"},
    ],
)
async def test_bad_reports_are_422(client: AsyncClient, body: dict[str, Any]) -> None:
    assert (await client.post(URL, json=body)).status_code == 422


@pytest.fixture
async def limited(settings: Settings, cognito: FakeCognito) -> AsyncIterator[AsyncClient]:
    s = settings.model_copy(update={"rate_limit_reports_per_hour": 5})
    app = create_app(s, idp=FakeIdentityProvider(), http_transport=cognito.transport())
    async with LifespanManager(app) as m:
        transport = ASGITransport(app=m.app, client=("10.9.7.6", 1234))
        async with AsyncClient(transport=transport, base_url="http://test") as c:
            yield c


async def test_at_most_five_reports_an_hour_per_ip(
    limited: AsyncClient, migrator_engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.core.ratelimit._now", lambda: 1_700_003_600.0)
    slugs = [(await _live(migrator_engine))[2] for _ in range(6)]
    codes = [
        (await limited.post(URL, json={"slug": s, "reason": "scam"})).status_code for s in slugs
    ]
    assert codes == [202, 202, 202, 202, 202, 429]
    r = await limited.post(URL, json={"slug": slugs[0], "reason": "scam"})
    assert r.headers["retry-after"] == "3600"
    assert r.json()["detail"] == "Too many reports, please try again later"


async def test_retention_clears_old_ip_hashes_and_deletes_old_resolved_reports(
    from_ip: Any, migrator_engine: AsyncEngine, app_engine: AsyncEngine
) -> None:
    _, listing, slug = await _live(migrator_engine)
    for n in range(4):
        await from_ip(f"198.51.100.{20 + n}").post(URL, json={"slug": slug, "reason": "scam"})
    rows = await _reports(migrator_engine, listing)
    ids = [r["id"] for r in rows]
    now = datetime.now(UTC)
    async with migrator_engine.begin() as conn:
        for report_id, created, resolved in (
            (ids[0], now - timedelta(days=29), None),  # recent: keeps its hash
            (ids[1], now - timedelta(days=31), None),  # hash cleared, report kept (open)
            (ids[2], now - timedelta(days=400), now - timedelta(days=300)),  # kept (< 12 months)
            (ids[3], now - timedelta(days=500), now - timedelta(days=370)),  # deleted
        ):
            await conn.execute(
                text(
                    "UPDATE listing_reports SET created_at = :c, resolved_at = :r, "
                    "resolution = CASE WHEN CAST(:r AS timestamptz) IS NULL THEN NULL "
                    "ELSE 'dismissed' END WHERE id = :i"
                ),
                {"c": created, "r": resolved, "i": report_id},
            )
    result = await purge_reports(app_engine, now=now)
    assert result.ip_hashes_cleared >= 3 and result.reports_deleted >= 1
    after = {r["id"]: r for r in await _reports(migrator_engine, listing)}
    assert set(after) == {ids[0], ids[1], ids[2]}
    assert after[ids[0]]["ip_hash"] is not None
    assert after[ids[1]]["ip_hash"] is None and after[ids[2]]["ip_hash"] is None
    again = await purge_reports(app_engine, now=now)
    assert (again.ip_hashes_cleared, again.reports_deleted) == (0, 0)


async def test_the_daily_purge_command_also_purges_reports(
    settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    await cli._run(argparse.Namespace(command="purge-applications"), settings)
    out = json.loads(capsys.readouterr().out)
    assert set(out) == {"purged", "report_ip_hashes_cleared", "reports_deleted"}
```

`backend/tests/integration/test_retention.py` (change):
```diff
diff --git a/backend/tests/integration/test_retention.py b/backend/tests/integration/test_retention.py
index 1f22486..c0e4abc 100644
--- a/backend/tests/integration/test_retention.py
+++ b/backend/tests/integration/test_retention.py
@@ -229,7 +229,11 @@ async def test_cli_purge_applications_runs_as_app_user(
     rows = await _applications(migrator_engine, {application})
     assert rows[application][0] is True
     await cli._run(argparse.Namespace(command="purge-applications"), settings)
-    assert json.loads(capsys.readouterr().out) == {"purged": 0}
+    assert json.loads(capsys.readouterr().out) == {
+        "purged": 0,
+        "report_ip_hashes_cleared": 0,
+        "reports_deleted": 0,
+    }
 
 
 async def test_maintenance_function_returns_ids_only_to_app_user(
```

`backend/tests/isolation/test_isolation_matrix.py` (change):
```diff
diff --git a/backend/tests/isolation/test_isolation_matrix.py b/backend/tests/isolation/test_isolation_matrix.py
index 123ea35..413dad2 100644
--- a/backend/tests/isolation/test_isolation_matrix.py
+++ b/backend/tests/isolation/test_isolation_matrix.py
@@ -566,11 +566,13 @@ NOT_AGENCY_RECORD_ROUTES = {
     ("GET", "/api/v1/workspaces/current"),
     ("PATCH", "/api/v1/workspaces/current"),
     # Public marketplace (sub-project 5a): no session and no agency scope; it reads only the
-    # public copy and the postcode tables. Tested in test_marketplace_public_api.py.
+    # public copy and the postcode tables. Tested in test_marketplace_public_api.py and
+    # test_marketplace_reports.py.
     ("GET", "/api/v1/public/marketplace/search"),
     ("GET", "/api/v1/public/marketplace/listings/{}"),
     ("GET", "/api/v1/public/marketplace/locations"),
     ("GET", "/api/v1/public/marketplace/areas"),
+    ("POST", "/api/v1/public/marketplace/reports"),
 }
 NON_API_ROUTES = {"/api/health/live", "/api/health/ready"}
 # The lettings permissions each role must hold (spec section 3), as literals.
```

`backend/tests/unit/test_cli_openapi.py` (change):
```diff
diff --git a/backend/tests/unit/test_cli_openapi.py b/backend/tests/unit/test_cli_openapi.py
index b66e8aa..56ebb87 100644
--- a/backend/tests/unit/test_cli_openapi.py
+++ b/backend/tests/unit/test_cli_openapi.py
@@ -28,6 +28,7 @@ async def test_docs_routes_only_exist_in_local_env() -> None:
                 cognito_user_pool_id="p",
                 cognito_client_id="c",
                 cognito_domain="https://auth.test",
+                report_ip_salt="r" * 32,
             )
         )
         async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
```

`backend/tests/unit/test_config.py` (change):
```diff
diff --git a/backend/tests/unit/test_config.py b/backend/tests/unit/test_config.py
index 1ae0d1f..98bf990 100644
--- a/backend/tests/unit/test_config.py
+++ b/backend/tests/unit/test_config.py
@@ -64,3 +64,17 @@ def test_tests_do_not_read_a_developers_dotenv(
     (tmp_path / ".env").write_text("PP_MEDIA_BUCKET=from-dotenv\n")
     monkeypatch.chdir(tmp_path)
     assert Settings().media_bucket == ""
+
+
+def test_report_ip_salt_is_required_outside_local() -> None:
+    cognito = {
+        "cognito_user_pool_id": "eu-west-2_abc",
+        "cognito_client_id": "client",
+        "cognito_domain": "https://auth.example.co.uk",
+    }
+    with pytest.raises(ValidationError, match="report_ip_salt"):
+        Settings(env="dev", **cognito)
+    with pytest.raises(ValidationError, match="report_ip_salt"):
+        Settings(env="dev", report_ip_salt="too-short", **cognito)
+    assert Settings(env="dev", report_ip_salt="s" * 32, **cognito).report_ip_salt == "s" * 32
+    assert Settings().report_ip_salt  # local has a default
```

- [ ] **Step 2: Run the tests to verify they fail**

Run (from `backend/`): `uv run pytest -q tests/integration/test_marketplace_reports.py tests/integration/test_retention.py tests/unit/test_config.py`
Expected: FAIL: `ModuleNotFoundError: app.marketplace.reports`; the purge output and the salt setting do not exist yet.

- [ ] **Step 3: Add the settings, the rate-limit window, reports and their retention**

`backend/app/cli.py` (change):
```diff
diff --git a/backend/app/cli.py b/backend/app/cli.py
index cba25c6..c9adc5f 100644
--- a/backend/app/cli.py
+++ b/backend/app/cli.py
@@ -18,6 +18,7 @@ from app.auth.idp import CognitoIdentityProvider, IdentityProvider
 from app.core.config import Settings, get_settings
 from app.core.db import set_db_scope
 from app.marketplace.postcodes import PostcodeFileError, import_postcodes
+from app.marketplace.reports import purge_reports
 from app.marketplace.sync import rebuild_marketplace
 from app.people.erasure import RetryRefused, retry_erasure_disable
 from app.people.retention import purge_applications
@@ -148,7 +149,16 @@ async def _run(
                 purged = await purge_applications(
                     engine, retention_days=settings.application_retention_days
                 )
-            print(json.dumps({"purged": purged}))
+                reports = await purge_reports(engine)
+            print(
+                json.dumps(
+                    {
+                        "purged": purged,
+                        "report_ip_hashes_cleared": reports.ip_hashes_cleared,
+                        "reports_deleted": reports.reports_deleted,
+                    }
+                )
+            )
         elif args.command == "rebuild-marketplace":
             print(json.dumps((await rebuild_marketplace(engine)).as_dict()))
         elif args.command == "import-postcodes":
```

`backend/app/core/config.py` (change):
```diff
diff --git a/backend/app/core/config.py b/backend/app/core/config.py
index 62852ca..a336c3d 100644
--- a/backend/app/core/config.py
+++ b/backend/app/core/config.py
@@ -6,6 +6,8 @@ from urllib.parse import quote
 from pydantic import Field, model_validator
 from pydantic_settings import BaseSettings, SettingsConfigDict
 
+LOCAL_REPORT_IP_SALT = "local-only-report-ip-salt"
+
 
 class Settings(BaseSettings):
     model_config = SettingsConfigDict(
@@ -34,7 +36,10 @@ class Settings(BaseSettings):
 
     rate_limit_auth_per_minute: int = Field(30, ge=1)
     rate_limit_invite_per_minute: int = Field(20, ge=1)
-    rate_limit_public_per_minute: int = Field(60, ge=1)  # public listing payload, per IP
+    rate_limit_public_per_minute: int = Field(60, ge=1)  # public listing and marketplace reads
+    rate_limit_reports_per_hour: int = Field(5, ge=1)  # public "Report this listing", per IP
+    # Key for the salted hash of a reporter's IP address. Required outside local.
+    report_ip_salt: str = LOCAL_REPORT_IP_SALT
 
     # Number of trusted proxies appending to X-Forwarded-For (CloudFront + ALB = 2).
     trusted_proxy_hops: int = Field(0, ge=0)
@@ -80,6 +85,14 @@ class Settings(BaseSettings):
                 raise ValueError(f"missing settings for env={self.env}: {', '.join(missing)}")
         return self
 
+    @model_validator(mode="after")
+    def _report_salt_outside_local(self) -> Self:
+        if self.env != "local" and (
+            self.report_ip_salt == LOCAL_REPORT_IP_SALT or len(self.report_ip_salt) < 32
+        ):
+            raise ValueError("report_ip_salt must be set (32+ characters) outside local")
+        return self
+
     @model_validator(mode="after")
     def _no_s3_endpoint_override_outside_local(self) -> Self:
         if self.env != "local" and self.s3_endpoint_url:
```

`backend/app/core/ratelimit.py` (change):
```diff
diff --git a/backend/app/core/ratelimit.py b/backend/app/core/ratelimit.py
index f07eae4..8b39b70 100644
--- a/backend/app/core/ratelimit.py
+++ b/backend/app/core/ratelimit.py
@@ -26,17 +26,25 @@ def client_ip(request: Request, hops: int) -> str:
     return hosts[-hops] if len(hosts) >= hops else peer
 
 
-def rate_limit(bucket: str, setting: str) -> Callable[[Request], Awaitable[None]]:
+def rate_limit(
+    bucket: str,
+    setting: str,
+    *,
+    window_seconds: int = WINDOW_SECONDS,
+    detail: str | None = None,
+) -> Callable[[Request], Awaitable[None]]:
+    """At most `settings.<setting>` requests per client IP in each fixed window."""
+
     async def dependency(request: Request) -> None:
         settings = request.app.state.settings
         limit: int = getattr(settings, setting)
         ip = client_ip(request, settings.trusted_proxy_hops)
-        key = f"rl:{bucket}:{ip}:{int(_now() // WINDOW_SECONDS)}"
+        key = f"rl:{bucket}:{ip}:{int(_now() // window_seconds)}"
         async with request.app.state.redis.pipeline(transaction=True) as pipe:
             pipe.incr(key)
-            pipe.expire(key, WINDOW_SECONDS)
+            pipe.expire(key, window_seconds)
             count, _ = await pipe.execute()
         if count > limit:
-            raise RateLimited(headers={"Retry-After": str(WINDOW_SECONDS)})
+            raise RateLimited(detail, headers={"Retry-After": str(window_seconds)})
 
     return dependency
```

`backend/app/marketplace/public_router.py` (change):
```diff
diff --git a/backend/app/marketplace/public_router.py b/backend/app/marketplace/public_router.py
index c6a0505..4626f2e 100644
--- a/backend/app/marketplace/public_router.py
+++ b/backend/app/marketplace/public_router.py
@@ -1,6 +1,6 @@
 """Public marketplace API (spec 6.1): no session, no CSRF, no agency scope.
 
-Every read answers with `Cache-Control: public, max-age=60` (the 410 too).
+Every read answers with `Cache-Control: public, max-age=60` (the 410 too); reports never do.
 """
 
 import re
@@ -11,18 +11,21 @@ from sqlalchemy.ext.asyncio import AsyncSession
 
 from app.core.db import get_db
 from app.core.errors import Gone
-from app.core.ratelimit import rate_limit
-from app.marketplace import search
+from app.core.ratelimit import client_ip, rate_limit
+from app.marketplace import reports, search
 from app.marketplace.schemas import (
     AreasOut,
     LocationOut,
     MarketplaceListingOut,
+    ReportIn,
+    ReportReceivedOut,
     SearchOut,
 )
 
 router = APIRouter(prefix="/api/v1/public/marketplace", tags=["marketplace"])
 CACHE_CONTROL = "public, max-age=60"
 SLUG = re.compile(r"[A-Za-z0-9]{12}")
+TOO_MANY_REPORTS = "Too many reports, please try again later"
 # Search and detail share the existing public limit (one bucket with the listing payload).
 _public = [Depends(rate_limit("public", "rate_limit_public_per_minute"))]
 
@@ -76,3 +79,34 @@ async def list_areas(response: Response, db: AsyncSession = Depends(get_db)) ->
     out = await search.areas(db)
     response.headers["Cache-Control"] = CACHE_CONTROL
     return out
+
+
+@router.post(
+    "/reports",
+    response_model=ReportReceivedOut,
+    status_code=202,
+    dependencies=[
+        Depends(
+            rate_limit(
+                "reports",
+                "rate_limit_reports_per_hour",
+                window_seconds=3600,
+                detail=TOO_MANY_REPORTS,
+            )
+        )
+    ],
+)
+async def report_listing(
+    body: ReportIn, request: Request, response: Response, db: AsyncSession = Depends(get_db)
+) -> ReportReceivedOut:
+    settings = request.app.state.settings
+    stored = await reports.submit_report(
+        db,
+        body,
+        ip=client_ip(request, settings.trusted_proxy_hops),
+        salt=settings.report_ip_salt,
+    )
+    if stored:
+        await db.commit()
+    response.headers["Cache-Control"] = "no-store"
+    return ReportReceivedOut()
```

`backend/app/marketplace/reports.py` (new file):
```python
"""Public "Report this listing" (spec 7.1) and the retention of reports.

Abuse controls: the rate limit (5 an hour per IP) is a route dependency; here a filled honeypot
and a repeat report (same IP, same listing, within a day) both answer like a stored report
without storing anything. Report notes and contact emails are never logged or audited.
"""

import hashlib
import hmac
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import exists, func, insert, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.errors import Gone
from app.marketplace.models import ListingReport, MarketplaceListing
from app.marketplace.schemas import ReportIn

DUPLICATE_WINDOW = timedelta(days=1)
IP_HASH_KEPT_DAYS = 30


def hash_ip(ip: str, salt: str) -> str:
    """Keyed SHA-256 of the address: comparable for abuse checks, not reversible."""
    return hmac.new(salt.encode(), ip.encode(), hashlib.sha256).hexdigest()


async def submit_report(db: AsyncSession, body: ReportIn, *, ip: str, salt: str) -> bool:
    """True when a report row was stored (the caller commits). Every accepted outcome gets
    the same response, so a bot cannot tell which one it hit."""
    if body.website:
        return False
    listing = (
        await db.execute(
            select(MarketplaceListing.listing_id).where(
                MarketplaceListing.slug == body.slug, MarketplaceListing.hidden_at.is_(None)
            )
        )
    ).scalar_one_or_none()
    if listing is None:
        raise Gone()
    ip_hash = hash_ip(ip, salt)
    duplicate = await db.execute(
        select(
            exists().where(
                ListingReport.listing_id == listing,
                ListingReport.ip_hash == ip_hash,
                ListingReport.created_at > func.now() - DUPLICATE_WINDOW,
            )
        )
    )
    if duplicate.scalar_one():
        return False
    await db.execute(
        insert(ListingReport).values(
            listing_id=listing,
            listing_slug=body.slug,
            reason=body.reason,
            note=body.note,
            contact_email=str(body.contact_email) if body.contact_email else None,
            ip_hash=ip_hash,
        )
    )
    return True


@dataclass(frozen=True)
class ReportPurge:
    ip_hashes_cleared: int
    reports_deleted: int


async def purge_reports(engine: AsyncEngine, *, now: datetime | None = None) -> ReportPurge:
    """Daily, with the application purge: clear IP hashes older than 30 days and delete
    resolved reports 12 months after their resolution."""
    moment = now or datetime.now(UTC)
    async with AsyncSession(engine) as db:
        async with db.begin():
            cleared = await db.execute(
                text(
                    "UPDATE listing_reports SET ip_hash = NULL WHERE ip_hash IS NOT NULL "
                    "AND created_at < CAST(:now AS timestamptz) - make_interval(days => :days)"
                ),
                {"now": moment, "days": IP_HASH_KEPT_DAYS},
            )
            deleted = await db.execute(
                text(
                    "DELETE FROM listing_reports WHERE resolved_at IS NOT NULL "
                    "AND resolved_at < CAST(:now AS timestamptz) - interval '12 months'"
                ),
                {"now": moment},
            )
    return ReportPurge(cleared.rowcount, deleted.rowcount)  # type: ignore[attr-defined]
```

- [ ] **Step 4: Regenerate the client types (the schema changed)**

Run (from the repository root): `(cd backend && uv run python -m app.cli export-openapi --out ../frontend/openapi.json) && (cd frontend && npm run gen:api) && (cd frontend && npm run typecheck && npm run lint)`
Expected: the two generated files change; type-check and lint pass.

- [ ] **Step 5: Run the tests and the gate**

Run (from `backend/`): `uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest -q tests/integration/test_marketplace_reports.py tests/integration/test_retention.py tests/unit tests/integration/test_marketplace_public_api.py tests/isolation/test_isolation_matrix.py -k "not lettings_records and not self_managed and not property_creation and not lists_never and not resolvers"`
Expected: PASS (217 selected tests).

- [ ] **Step 6: Commit**

```bash
git add backend/app/cli.py backend/app/core/config.py backend/app/core/ratelimit.py backend/app/marketplace/public_router.py backend/app/marketplace/reports.py backend/tests/conftest.py backend/tests/integration/test_marketplace_reports.py backend/tests/integration/test_retention.py backend/tests/isolation/test_isolation_matrix.py backend/tests/unit/test_cli_openapi.py backend/tests/unit/test_config.py frontend/openapi.json frontend/src/api/schema.d.ts
git commit -m "feat(backend): report a listing, with abuse controls and retention" \
  --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```

---

### Task A-3: Platform operator role, commands and the 30-minute idle timeout

**Depends on:** A-2.

**Files:**
- Create: `backend/app/marketplace/operators.py`, `backend/tests/integration/test_platform_operators.py`
- Modify: `backend/app/auth/router.py`, `backend/app/auth/schemas.py`, `backend/app/auth/sessions.py`, `backend/app/cli.py`, `backend/app/core/config.py`, `backend/tests/factories.py`, `backend/tests/integration/test_sessions.py`, `backend/tests/unit/test_config.py`, `frontend/src/test/fixtures.ts`
- Regenerate (commands in the steps, never edited by hand): `frontend/openapi.json`, `frontend/src/api/schema.d.ts`

**Interfaces:**
- Consumes: `platform_operators`, the `platform_operator` role (part 01); `current_auth`, `get_store`, `AuthState`, `SessionStore`; `access.repository.permissions_for_role`; `audit`.
- Produces:
  - Setting `operator_session_idle_seconds: int = 1800` (300..86400).
  - `SessionData.idle_seconds: int | None = None`; `SessionStore` uses the smaller of the store default and the session's cap for expiry and TTL.
  - `app.marketplace.operators`: `OPERATOR_ROLE`, `OperatorCtx(user_id, permissions, db, auth)`, `is_operator(db, user_id)`, `operator_permissions(db, user_id) -> frozenset[str]`, `cap_session_idle(request, auth, store)`, `require_operator(permission)`, `OperatorRefused`, `grant_operator(engine, *, email, granted_by)`, `revoke_operator(engine, *, email)`, `list_operators(engine)`.
  - Sign-in sets `idle_seconds` for operators; `MeOut.operator_permissions: list[str]` (sorted).
  - Commands `grant-operator <email> --by <name>`, `revoke-operator <email>`, `list-operators` (owner role).
  - Factory `make_operator(engine, user_id)`.

What this task proves: operators are granted, listed and revoked only by command, with audit rows and clear refusals (unknown, erased, already an operator, not an operator); an operator without a membership signs in to a user-only session whose `/me` lists the operator permissions and whose idle timeout is 30 minutes; everyone else has no operator permissions and the default timeout; a session can carry a shorter idle cap but never a longer one.

- [ ] **Step 1: Write the failing tests**

`backend/tests/factories.py` (change):
```diff
diff --git a/backend/tests/factories.py b/backend/tests/factories.py
index 5191863..2d57e54 100644
--- a/backend/tests/factories.py
+++ b/backend/tests/factories.py
@@ -544,6 +544,15 @@ async def marketplace_row(engine: AsyncEngine, listing_id: UUID) -> dict[str, An
     return dict(row._mapping) if row else None
 
 
+async def make_operator(engine: AsyncEngine, user_id: UUID) -> None:
+    """Grant the platform operator role (what `grant-operator` does, without the audit row)."""
+    async with engine.begin() as conn:
+        await conn.execute(
+            text("INSERT INTO platform_operators (user_id, created_by) VALUES (:u, 'tests')"),
+            {"u": user_id},
+        )
+
+
 async def take_down_row(
     engine: AsyncEngine, agency_id: UUID, listing_id: UUID, operator: UUID, reason: str = "scam"
 ) -> None:
```

`backend/tests/integration/test_platform_operators.py` (new file):
```python
"""The platform operator role (spec 7.2): commands, sign-in, idle timeout, refusals."""

import argparse
import json
import uuid
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app import cli
from app.auth.sessions import SessionStore
from app.core.config import Settings
from app.marketplace.operators import (
    OperatorRefused,
    grant_operator,
    list_operators,
    revoke_operator,
)
from tests.auth_helpers import login_as, login_with_role, me
from tests.factories import create_user, make_operator, set_user_erased
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito

pytestmark = pytest.mark.integration
OPERATOR_PERMISSIONS = [
    "marketplace.listings.moderate",
    "marketplace.listings.view",
    "marketplace.reports.view",
]


async def _operator_rows(engine: AsyncEngine, action: str, user: uuid.UUID) -> list[str]:
    async with engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT outcome FROM audit_log WHERE agency_id IS NULL AND action = :a "
                "AND target_id = :t ORDER BY id"
            ),
            {"a": action, "t": str(user)},
        )
        return [r[0] for r in rows]


async def test_grant_list_and_revoke_by_command(migrator_engine: AsyncEngine) -> None:
    email = f"ops-{uuid.uuid4().hex[:8]}@example.com"
    user = await create_user(migrator_engine, email=email)
    assert await grant_operator(migrator_engine, email=email.upper(), granted_by="Owner") == user
    listed = {o["email"]: o for o in await list_operators(migrator_engine)}
    assert listed[email]["granted_by"] == "Owner" and listed[email]["granted_at"]
    with pytest.raises(OperatorRefused, match="already a platform operator"):
        await grant_operator(migrator_engine, email=email, granted_by="Owner")
    assert await revoke_operator(migrator_engine, email=email) == user
    assert email not in {o["email"] for o in await list_operators(migrator_engine)}
    with pytest.raises(OperatorRefused, match="not a platform operator"):
        await revoke_operator(migrator_engine, email=email)
    assert await _operator_rows(migrator_engine, "operator.grant", user) == ["allowed"]
    assert await _operator_rows(migrator_engine, "operator.revoke", user) == ["allowed"]


async def test_grant_refuses_unknown_and_erased_people(migrator_engine: AsyncEngine) -> None:
    with pytest.raises(OperatorRefused, match="must sign in once"):
        await grant_operator(migrator_engine, email="nobody@example.com", granted_by="Owner")
    email = f"gone-{uuid.uuid4().hex[:8]}@example.com"
    user = await create_user(migrator_engine, email=email)
    await set_user_erased(migrator_engine, user)
    with pytest.raises(OperatorRefused):
        await grant_operator(migrator_engine, email=f"erased+{user}@invalid", granted_by="Owner")


async def test_operator_commands_run_as_the_owner_and_print_json(
    settings: Settings,
    migrator_engine: AsyncEngine,
    capsys: pytest.CaptureFixture[str],
) -> None:
    email = f"ops-{uuid.uuid4().hex[:8]}@example.com"
    user = await create_user(migrator_engine, email=email)
    assert not {"grant-operator", "revoke-operator", "list-operators"} & cli.APP_USER_COMMANDS
    await cli._run(argparse.Namespace(command="grant-operator", email=email, by="Owner"), settings)
    assert json.loads(capsys.readouterr().out) == {"user_id": str(user), "operator": True}
    await cli._run(argparse.Namespace(command="list-operators"), settings)
    assert email in {o["email"] for o in json.loads(capsys.readouterr().out)}
    await cli._run(argparse.Namespace(command="revoke-operator", email=email), settings)
    assert json.loads(capsys.readouterr().out) == {"user_id": str(user), "operator": False}


async def _sign_in_operator(
    client: AsyncClient, cognito: FakeCognito, engine: AsyncEngine
) -> dict[str, Any]:
    sub, email = f"sub-{uuid.uuid4()}", f"ops-{uuid.uuid4().hex[:8]}@example.com"
    user = await create_user(engine, sub=sub, email=email)
    await make_operator(engine, user)
    r = await login_as(client, cognito, sub=sub, email=email)
    assert r.status_code == 302, r.text
    return {"user": user, "sub": sub, "email": email}


async def test_operator_without_membership_signs_in_with_operator_permissions(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine, app: FastAPI
) -> None:
    await _sign_in_operator(client, cognito, migrator_engine)
    body = await me(client)
    assert body["memberships"] == [] and body["active_membership_id"] is None
    assert body["permissions"] == []
    assert body["operator_permissions"] == OPERATOR_PERMISSIONS
    # The session carries the 30-minute idle timeout from sign-in.
    store: SessionStore = app.state.session_store
    sid = client.cookies.get("session")
    assert sid is not None
    data = await store.get(sid)
    assert data is not None and data.idle_seconds == 1800


async def test_other_people_have_no_operator_permissions_and_keep_the_default_timeout(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    app: FastAPI,
) -> None:
    await login_with_role(client, cognito, idp, migrator_engine, "agency_admin")
    assert (await me(client))["operator_permissions"] == []
    data = await app.state.session_store.get(client.cookies.get("session"))
    assert data is not None and data.idle_seconds is None
```

`backend/tests/integration/test_sessions.py` (change):
```diff
diff --git a/backend/tests/integration/test_sessions.py b/backend/tests/integration/test_sessions.py
index a77a404..97b8d59 100644
--- a/backend/tests/integration/test_sessions.py
+++ b/backend/tests/integration/test_sessions.py
@@ -198,3 +198,22 @@ async def test_touch_keeps_other_fields_from_the_stored_copy(redis: Redis) -> No
     assert await store.touch(sid) is True
     got = await store.get(sid)
     assert got is not None and got.active_membership_id == "m9" and got.last_seen == clock.now
+
+
+async def test_a_session_can_have_a_shorter_idle_timeout(redis: Redis) -> None:
+    clock = Clock()
+    store = SessionStore(redis, idle_seconds=600, absolute_seconds=1200, clock=clock)
+    data = _data(clock)
+    data.idle_seconds = 300  # platform operators (spec 2026-12-16, 7.2)
+    sid = await store.create(data)
+    assert 0 < await redis.ttl("sess:" + hashlib.sha256(sid.encode()).hexdigest()) <= 300
+    clock.now += 299
+    assert await store.get(sid) is not None and await store.touch(sid)
+    clock.now += 301
+    assert await store.get(sid) is None
+    # A longer value never extends the default.
+    longer = _data(clock)
+    longer.idle_seconds = 5000
+    sid = await store.create(longer)
+    clock.now += 601
+    assert await store.get(sid) is None
```

`backend/tests/unit/test_config.py` (change):
```diff
diff --git a/backend/tests/unit/test_config.py b/backend/tests/unit/test_config.py
index 98bf990..9203906 100644
--- a/backend/tests/unit/test_config.py
+++ b/backend/tests/unit/test_config.py
@@ -78,3 +78,9 @@ def test_report_ip_salt_is_required_outside_local() -> None:
         Settings(env="dev", report_ip_salt="too-short", **cognito)
     assert Settings(env="dev", report_ip_salt="s" * 32, **cognito).report_ip_salt == "s" * 32
     assert Settings().report_ip_salt  # local has a default
+
+
+def test_operator_idle_timeout_defaults_to_thirty_minutes() -> None:
+    assert Settings().operator_session_idle_seconds == 1800
+    with pytest.raises(ValidationError):
+        Settings(operator_session_idle_seconds=60)
```

`frontend/src/test/fixtures.ts` (change):
```diff
diff --git a/frontend/src/test/fixtures.ts b/frontend/src/test/fixtures.ts
index 6e2da72..ae6ecdb 100644
--- a/frontend/src/test/fixtures.ts
+++ b/frontend/src/test/fixtures.ts
@@ -42,6 +42,7 @@ export function meFixture(role: Role, overrides: Partial<Me> = {}): Me {
     permissions: PERMS[role],
     csrf_token: "csrf-test",
     new_memberships: [],
+    operator_permissions: [],
     ...overrides,
   };
 }
```

- [ ] **Step 2: Run the tests to verify they fail**

Run (from `backend/`): `uv run pytest -q tests/integration/test_platform_operators.py tests/integration/test_sessions.py tests/unit/test_config.py`
Expected: FAIL: `ModuleNotFoundError: app.marketplace.operators`; `SessionData` has no `idle_seconds`; `/me` has no `operator_permissions`.

- [ ] **Step 3: Add the session cap, the operator module, sign-in and `/me` changes and the commands**

`backend/app/auth/router.py` (change):
```diff
diff --git a/backend/app/auth/router.py b/backend/app/auth/router.py
index ab66511..b442771 100644
--- a/backend/app/auth/router.py
+++ b/backend/app/auth/router.py
@@ -28,6 +28,7 @@ from app.core.config import Settings
 from app.core.db import get_db, set_db_scope
 from app.core.errors import BadRequest, Forbidden, Unauthorized
 from app.core.ratelimit import rate_limit
+from app.marketplace.operators import is_operator, operator_permissions
 
 log = logging.getLogger(__name__)
 router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
@@ -153,6 +154,8 @@ async def _finish_callback(
     if outcome.refused or outcome.user_id is None:
         return _app_redirect(settings, "/?login_error=failed")
 
+    # Operators get the shorter idle timeout from the start (spec 7.2).
+    operator = await is_operator(db, outcome.user_id)
     old = request.cookies.get(settings.cookie_name)
     if old:
         await store.delete(old)  # rotate: never reuse a pre-login session id
@@ -170,6 +173,7 @@ async def _finish_callback(
             # None for a user-only session (no memberships yet, e.g. a new applicant).
             active_membership_id=str(outcome.membership.id) if outcome.membership else None,
             new_membership_ids=[str(i) for i in outcome.new_membership_ids],
+            idle_seconds=settings.operator_session_idle_seconds if operator else None,
         )
     )
     # Re-checked here even though only validated values are ever stored.
@@ -230,6 +234,7 @@ async def me(auth: AuthState = Depends(current_auth), db: AsyncSession = Depends
             for m in memberships
             if str(m.id) in pending_notice
         ],
+        operator_permissions=sorted(await operator_permissions(db, auth.user_id)),
     )
 
 
```

`backend/app/auth/schemas.py` (change):
```diff
diff --git a/backend/app/auth/schemas.py b/backend/app/auth/schemas.py
index 008469d..57cf4f9 100644
--- a/backend/app/auth/schemas.py
+++ b/backend/app/auth/schemas.py
@@ -33,6 +33,8 @@ class MeOut(BaseModel):
     permissions: list[str]
     csrf_token: str | None
     new_memberships: list[NewMembershipOut]
+    # Platform operator permissions (spec 2026-12-16, 7.2); empty for everyone else.
+    operator_permissions: list[str]
 
 
 class SwitchMembershipIn(BaseModel):
```

`backend/app/auth/sessions.py` (change):
```diff
diff --git a/backend/app/auth/sessions.py b/backend/app/auth/sessions.py
index ac10734..9c9a7f3 100644
--- a/backend/app/auth/sessions.py
+++ b/backend/app/auth/sessions.py
@@ -36,6 +36,8 @@ class SessionData:
     # Bumped every time access/refresh tokens are replaced, so a stale save cannot roll them back.
     token_version: int = 0
     new_membership_ids: list[str] = field(default_factory=list)
+    # A shorter idle timeout for this session (platform operators); None means the default.
+    idle_seconds: int | None = None
 
 
 class OAuthState(NamedTuple):
@@ -66,13 +68,16 @@ class SessionStore:
         self._absolute = absolute_seconds
         self._clock = clock
 
+    def _idle_for(self, data: SessionData) -> int:
+        return min(self._idle, data.idle_seconds) if data.idle_seconds else self._idle
+
     def _ttl(self, data: SessionData) -> int:
         remaining_absolute = self._absolute - (self._clock() - data.created_at)
-        return max(1, int(min(self._idle, remaining_absolute)))
+        return max(1, int(min(self._idle_for(data), remaining_absolute)))
 
     def _expired(self, data: SessionData) -> bool:
         now = self._clock()
-        return now - data.last_seen > self._idle or now - data.created_at > self._absolute
+        return now - data.last_seen > self._idle_for(data) or now - data.created_at > self._absolute
 
     async def create(self, data: SessionData) -> str:
         session_id = secrets.token_urlsafe(32)
```

`backend/app/cli.py` (change):
```diff
diff --git a/backend/app/cli.py b/backend/app/cli.py
index c9adc5f..742650e 100644
--- a/backend/app/cli.py
+++ b/backend/app/cli.py
@@ -17,6 +17,12 @@ from app.access.slugs import unique_agency_slug
 from app.auth.idp import CognitoIdentityProvider, IdentityProvider
 from app.core.config import Settings, get_settings
 from app.core.db import set_db_scope
+from app.marketplace.operators import (
+    OperatorRefused,
+    grant_operator,
+    list_operators,
+    revoke_operator,
+)
 from app.marketplace.postcodes import PostcodeFileError, import_postcodes
 from app.marketplace.reports import purge_reports
 from app.marketplace.sync import rebuild_marketplace
@@ -165,6 +171,14 @@ async def _run(
             # The owner role: the reference tables are read-only for the runtime role.
             result = await import_postcodes(engine, args.file, args.names)
             print(json.dumps(result.as_dict()))
+        elif args.command == "grant-operator":
+            user_id = await grant_operator(engine, email=args.email, granted_by=args.by)
+            print(json.dumps({"user_id": str(user_id), "operator": True}))
+        elif args.command == "revoke-operator":
+            user_id = await revoke_operator(engine, email=args.email)
+            print(json.dumps({"user_id": str(user_id), "operator": False}))
+        elif args.command == "list-operators":
+            print(json.dumps(await list_operators(engine)))
     finally:
         await engine.dispose()
 
@@ -184,6 +198,12 @@ def main() -> None:
     imp = sub.add_parser("import-postcodes")
     imp.add_argument("file", type=Path)
     imp.add_argument("--names", required=True, action="append", type=Path)
+    grant = sub.add_parser("grant-operator")
+    grant.add_argument("email")
+    grant.add_argument("--by", required=True, help="who is granting it (kept for review)")
+    revoke = sub.add_parser("revoke-operator")
+    revoke.add_argument("email")
+    sub.add_parser("list-operators")
     exp = sub.add_parser("export-openapi")
     exp.add_argument("--out", required=True, type=Path)
     args = parser.parse_args()
@@ -192,7 +212,7 @@ def main() -> None:
         return
     try:
         asyncio.run(_run(args, get_settings()))
-    except (SeedRefused, RetryRefused, PostcodeFileError) as exc:
+    except (SeedRefused, RetryRefused, PostcodeFileError, OperatorRefused) as exc:
         print(f"error: {exc}", file=sys.stderr)
         raise SystemExit(1) from None
     except TimeoutError:
```

`backend/app/core/config.py` (change):
```diff
diff --git a/backend/app/core/config.py b/backend/app/core/config.py
index a336c3d..6ca4f33 100644
--- a/backend/app/core/config.py
+++ b/backend/app/core/config.py
@@ -40,6 +40,8 @@ class Settings(BaseSettings):
     rate_limit_reports_per_hour: int = Field(5, ge=1)  # public "Report this listing", per IP
     # Key for the salted hash of a reporter's IP address. Required outside local.
     report_ip_salt: str = LOCAL_REPORT_IP_SALT
+    # Platform operators' sessions end after this much inactivity (spec 7.2).
+    operator_session_idle_seconds: int = Field(1800, ge=300, le=86400)
 
     # Number of trusted proxies appending to X-Forwarded-For (CloudFront + ALB = 2).
     trusted_proxy_hops: int = Field(0, ge=0)
```

`backend/app/marketplace/operators.py` (new file):
```python
"""The platform operator (spec 7.2): a platform-level role held through `platform_operators`,
never through an agency membership. Granted and revoked only by command.

An operator route uses `require_operator(permission)`: any signed-in user (with or without a
membership) who is an operator and whose role holds the permission. Operators get no agency
scope, so every agency route still answers 403 for an operator without a membership.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from fastapi import Depends, Request
from sqlalchemy import delete, func, insert, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.access import repository as access_repo
from app.access.models import User
from app.access.service import audit
from app.auth.deps import AuthState, current_auth, get_store
from app.auth.sessions import SessionStore
from app.core.db import get_db, set_db_scope
from app.core.errors import Forbidden, Unauthorized
from app.marketplace.models import PlatformOperator

OPERATOR_ROLE = "platform_operator"


@dataclass
class OperatorCtx:
    user_id: UUID
    permissions: frozenset[str]
    db: AsyncSession
    auth: AuthState


async def is_operator(db: AsyncSession, user_id: UUID) -> bool:
    found = await db.execute(
        select(PlatformOperator.user_id).where(PlatformOperator.user_id == user_id)
    )
    return found.first() is not None


async def operator_permissions(db: AsyncSession, user_id: UUID) -> frozenset[str]:
    """The operator role's permissions, or nothing for anyone who is not an operator."""
    if not await is_operator(db, user_id):
        return frozenset()
    return await access_repo.permissions_for_role(db, OPERATOR_ROLE)


async def cap_session_idle(request: Request, auth: AuthState, store: SessionStore) -> None:
    """Operator sessions end after `operator_session_idle_seconds` of inactivity. Sign-in sets
    it; this also covers a session that started before the person became an operator."""
    idle: int = request.app.state.settings.operator_session_idle_seconds
    if auth.session is None or auth.session_id is None or auth.session.idle_seconds == idle:
        return
    auth.session.idle_seconds = idle
    if not await store.save(auth.session_id, auth.session):
        raise Unauthorized()


def require_operator(permission: str) -> Callable[..., Awaitable[OperatorCtx]]:
    async def dependency(
        request: Request,
        auth: AuthState = Depends(current_auth),
        db: AsyncSession = Depends(get_db),
        store: SessionStore = Depends(get_store),
    ) -> OperatorCtx:
        await set_db_scope(db, user_id=auth.user_id)
        permissions = await operator_permissions(db, auth.user_id)
        if permission not in permissions:
            await audit(
                db,
                agency_id=None,
                actor_user_id=auth.user_id,
                action=f"permission.{permission}",
                outcome="denied",
                target_type="permission",
                target_id=permission,
            )
            await db.commit()
            raise Forbidden()
        await cap_session_idle(request, auth, store)
        return OperatorCtx(user_id=auth.user_id, permissions=permissions, db=db, auth=auth)

    return dependency


# ---- Commands: grant-operator, revoke-operator, list-operators (owner role) ----


class OperatorRefused(Exception):
    """The command cannot do what was asked; nothing was changed."""


async def _user_by_email(db: AsyncSession, email: str) -> tuple[UUID, datetime | None]:
    row = (
        await db.execute(
            select(User.id, User.erased_at).where(func.lower(User.email) == email.strip().lower())
        )
    ).one_or_none()
    if row is None:
        raise OperatorRefused(
            "no account with this email: the person must sign in once (or sign up) first"
        )
    return row[0], row[1]


async def grant_operator(engine: AsyncEngine, *, email: str, granted_by: str) -> UUID:
    async with AsyncSession(engine) as db:
        async with db.begin():
            user_id, erased_at = await _user_by_email(db, email)
            if erased_at is not None:
                raise OperatorRefused("this person's data has been erased")
            if await is_operator(db, user_id):
                raise OperatorRefused("this person is already a platform operator")
            await db.execute(
                insert(PlatformOperator).values(user_id=user_id, created_by=granted_by.strip())
            )
            await audit(
                db,
                agency_id=None,
                actor_user_id=None,
                action="operator.grant",
                outcome="allowed",
                target_type="user",
                target_id=str(user_id),
            )
    return user_id


async def revoke_operator(engine: AsyncEngine, *, email: str) -> UUID:
    async with AsyncSession(engine) as db:
        async with db.begin():
            user_id, _ = await _user_by_email(db, email)
            removed = await db.execute(
                delete(PlatformOperator)
                .where(PlatformOperator.user_id == user_id)
                .returning(PlatformOperator.user_id)
            )
            if removed.first() is None:
                raise OperatorRefused("this person is not a platform operator")
            await audit(
                db,
                agency_id=None,
                actor_user_id=None,
                action="operator.revoke",
                outcome="allowed",
                target_type="user",
                target_id=str(user_id),
            )
    return user_id


async def list_operators(engine: AsyncEngine) -> list[dict[str, str]]:
    """For the periodic review of operator accounts (spec 7.6)."""
    async with AsyncSession(engine) as db:
        rows = await db.execute(
            select(User.email, PlatformOperator.created_at, PlatformOperator.created_by)
            .join(User, User.id == PlatformOperator.user_id)
            .order_by(PlatformOperator.created_at)
        )
        return [
            {"email": r.email, "granted_at": r.created_at.isoformat(), "granted_by": r.created_by}
            for r in rows
        ]
```

- [ ] **Step 4: Regenerate the client types (the schema changed)**

Run (from the repository root): `(cd backend && uv run python -m app.cli export-openapi --out ../frontend/openapi.json) && (cd frontend && npm run gen:api) && (cd frontend && npm run typecheck && npm run lint)`
Expected: the two generated files change; type-check and lint pass.

- [ ] **Step 5: Run the tests and the gate**

Run (from `backend/`): `uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest -q tests/integration/test_platform_operators.py tests/integration/test_sessions.py tests/unit/test_config.py tests/integration/test_auth_routes.py tests/integration/test_cli.py tests/integration/test_owner_landlord_auth.py`
Expected: PASS (72 tests).

- [ ] **Step 6: Commit**

```bash
git add backend/app/auth/router.py backend/app/auth/schemas.py backend/app/auth/sessions.py backend/app/cli.py backend/app/core/config.py backend/app/marketplace/operators.py backend/tests/factories.py backend/tests/integration/test_platform_operators.py backend/tests/integration/test_sessions.py backend/tests/unit/test_config.py frontend/src/test/fixtures.ts frontend/openapi.json frontend/src/api/schema.d.ts
git commit -m "feat(backend): platform operator role, commands and 30-minute idle timeout" \
  --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```

---

### Task A-4: Operator API, take-down effects and the banner field

**Depends on:** A-3.

**Files:**
- Create: `backend/app/marketplace/moderation.py`, `backend/app/marketplace/operator_router.py`, `backend/tests/integration/test_moderation_api.py`
- Modify: `backend/app/listings/repository.py`, `backend/app/listings/schemas.py`, `backend/app/listings/service.py`, `backend/app/main.py`, `backend/tests/integration/test_platform_operators.py`, `backend/tests/isolation/test_isolation_matrix.py`, `frontend/src/test/fixtures.ts`
- Regenerate (commands in the steps, never edited by hand): `frontend/openapi.json`, `frontend/src/api/schema.d.ts`

**Interfaces:**
- Consumes: `require_operator`, `OperatorCtx`; `listing_out`; the operator schemas (A-1); `published_listing_agency` (part 01 change).
- Produces:
  - `app.marketplace.moderation`: `report_groups(db, page)`, `lookup(db, q, base_url)`, `detail(db, slug, base_url)`, `take_down(ctx, slug, *, reason, note)`, `restore(ctx, slug, *, note)`, `dismiss(ctx, slug)`.
  - Routes under `/api/v1/operator` as in the overview.
  - `ListingModerationOut(reason, hidden_at)`, `ListingOut.moderation`, `listings.repository.open_moderations(db, listing_ids)`.
  - Matrix constants `OPERATOR_ENDPOINTS`, `OPERATOR_ROUTES` (classified outside the agency matrix).

What this task proves: the queue groups open reports by listing with reason counts, newest first; the detail shows the listing as the public sees it and every open report; a take-down hides the listing from search at once, makes its page 410, refuses the apply link and the old public payload (404, like a closed listing), keeps existing applications, resolves open reports as `taken_down` and writes one audit row with the reason code only; restore brings a published listing back and keeps the record and both notes for review; dismiss resolves reports without touching the listing; refusals are 404, 409 or 422 with the exact messages; lookup finds published and hidden listings by text or slug; the agency sees the reason (never the note), and editing does not clear the take-down; an operator's session reaches the operator routes, ends after 30 idle minutes, gets the cap on first use if granted mid-session, refuses non-operators with an audited 403 and needs the CSRF token on writes.

- [ ] **Step 1: Write the failing tests**

`backend/tests/integration/test_moderation_api.py` (new file):
```python
"""Operator actions (spec 7.3, 7.4, 7.5): queue, lookup, take down, restore, dismiss."""

import uuid
from datetime import date, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.marketplace.schemas import OperatorListingOut
from tests.auth_helpers import bearer_for_role, login_as, me
from tests.factories import (
    create_agency,
    create_application,
    create_listing,
    create_listing_photo,
    create_membership,
    create_property,
    create_user,
    make_operator,
    marketplace_row,
    random_slug,
    sync_listing,
)
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito, FakeIssuer

pytestmark = pytest.mark.integration
OP = "/api/v1/operator"
PUBLIC = "/api/v1/public/marketplace"
APPLY_BODY = {
    "move_in_date": (date.today() + timedelta(days=30)).isoformat(),
    "lead": {"full_name": "Amelia Grant", "employment_status": "employed"},
}
OPERATOR_FIELDS = {
    "slug",
    "headline",
    "description",
    "area_label",
    "town",
    "postcode_district",
    "property_type",
    "bedrooms",
    "bathrooms",
    "furnishing",
    "rent_pence",
    "rent_frequency",
    "rent_pcm_pence",
    "deposit_pence",
    "available_from",
    "accepting_applications",
    "published_at",
    "advertiser_label",
    "photos",
    "apply_path",
    "hidden_at",
    "hidden_reason",
}


def test_operators_see_public_listing_fields_only() -> None:
    assert set(OperatorListingOut.model_fields) == OPERATOR_FIELDS


async def _live(engine: AsyncEngine, headline: str | None = None) -> dict[str, Any]:
    agency = await create_agency(engine)
    slug = random_slug()
    listing = await create_listing(
        engine,
        agency,
        await create_property(engine, agency),
        status="published",
        slug=slug,
        headline=headline or f"Flat {uuid.uuid4().hex[:8]}",
    )
    await create_listing_photo(engine, agency, listing)
    await sync_listing(engine, agency, listing)
    return {"agency": agency, "listing": listing, "slug": slug}


async def _report(client: AsyncClient, slug: str, reason: str, ip: str) -> None:
    r = await client.post(
        f"{PUBLIC}/reports",
        json={"slug": slug, "reason": reason, "note": f"note from {ip}"},
        headers={"X-Forwarded-For": ip},
    )
    assert r.status_code == 202, r.text


@pytest.fixture
async def operator(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> dict[str, Any]:
    sub, email = f"sub-{uuid.uuid4()}", f"ops-{uuid.uuid4().hex[:8]}@example.com"
    user = await create_user(migrator_engine, sub=sub, email=email)
    await make_operator(migrator_engine, user)
    await login_as(client, cognito, sub=sub, email=email)
    return {"user": user, "h": {"X-CSRF-Token": (await me(client))["csrf_token"]}}


async def _audit(engine: AsyncEngine, listing: UUID) -> list[tuple[str, Any, UUID]]:
    async with engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT action, metadata, actor_user_id FROM audit_log WHERE agency_id IS NULL "
                "AND target_type = 'listing' AND target_id = :t ORDER BY id"
            ),
            {"t": str(listing)},
        )
        return [(r[0], r[1], r[2]) for r in rows]


async def test_reports_queue_groups_open_reports_by_listing(
    client: AsyncClient, migrator_engine: AsyncEngine, operator: dict[str, Any]
) -> None:
    older, newer = await _live(migrator_engine), await _live(migrator_engine)
    # Reports arrive through the public route (the test client has no proxy hops, so
    # "X-Forwarded-For" is ignored and every report comes from the same address).
    await _report(client, older["slug"], "scam", "a")
    async with migrator_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO listing_reports (listing_id, listing_slug, reason, created_at) "
                "VALUES (:l, :s, 'scam', now() - interval '2 hours'), "
                "(:l, :s, 'misleading', now() - interval '1 hour')"
            ),
            {"l": older["listing"], "s": older["slug"]},
        )
    await _report(client, newer["slug"], "offensive", "b")
    r = await client.get(f"{OP}/reports")
    assert r.status_code == 200, r.text
    groups = {g["slug"]: g for g in r.json()["items"]}
    assert groups[older["slug"]]["reasons"] == {"misleading": 1, "scam": 2}
    assert groups[older["slug"]]["open_reports"] == 3
    assert groups[older["slug"]]["on_marketplace"] is True
    assert groups[older["slug"]]["hidden"] is False
    assert groups[newer["slug"]]["reasons"] == {"offensive": 1}
    order = [g["slug"] for g in r.json()["items"]]
    assert order.index(newer["slug"]) < order.index(older["slug"])  # newest report first


async def test_report_detail_shows_the_listing_and_every_open_report(
    client: AsyncClient, migrator_engine: AsyncEngine, operator: dict[str, Any]
) -> None:
    live = await _live(migrator_engine)
    await _report(client, live["slug"], "scam", "c")
    r = await client.get(f"{OP}/listings/{live['slug']}")
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body["listing"]) == OPERATOR_FIELDS
    assert body["moderation"] is None
    (report,) = body["open_reports"]
    assert (report["reason"], report["note"], report["contact_email"]) == (
        "scam",
        "note from c",
        None,
    )
    assert (await client.get(f"{OP}/listings/{random_slug()}")).status_code == 404


async def test_take_down_hides_everywhere_and_refuses_new_applications(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    operator: dict[str, Any],
) -> None:
    live = await _live(migrator_engine)
    slug, listing, agency = live["slug"], live["listing"], live["agency"]
    applicant = await create_user(migrator_engine)
    await create_membership(migrator_engine, agency, applicant, "applicant")
    application = await create_application(migrator_engine, agency, listing, applicant)
    await _report(client, slug, "scam", "d")
    h = operator["h"]

    r = await client.post(
        f"{OP}/listings/{slug}/take-down", headers=h, json={"reason": "scam", "note": "Fake"}
    )
    assert r.status_code == 200, r.text
    assert r.json()["listing"]["hidden_reason"] == "scam" and r.json()["open_reports"] == []
    assert r.json()["moderation"]["note"] == "Fake"
    row = await marketplace_row(migrator_engine, listing)
    assert row is not None and row["hidden_reason"] == "scam" and row["hidden_at"] is not None
    # Out of search at once, the public page 410, the apply link and old payload refused.
    assert (await client.get(f"{PUBLIC}/listings/{slug}")).status_code == 410
    found = (await client.get(f"{PUBLIC}/search", params={"location": "London"})).json()
    assert slug not in {i["slug"] for i in found["items"]}
    assert (await client.get(f"/api/v1/public/listings/{slug}")).status_code == 404
    someone = await bearer_for_role(issuer, idp, migrator_engine, "agency_admin")
    client.cookies.clear()
    bearer = {"Authorization": someone["headers"]["Authorization"]}
    applied = await client.post(f"/api/v1/apply/{slug}", json=APPLY_BODY, headers=bearer)
    assert applied.status_code == 404  # the same answer as a closed listing
    async with migrator_engine.connect() as conn:
        status = (
            await conn.execute(
                text(
                    "SELECT a.status, r.resolution FROM applications a, listing_reports r "
                    "WHERE a.id = :a AND r.listing_id = :l"
                ),
                {"a": application, "l": listing},
            )
        ).one()
    assert tuple(status) == ("submitted", "taken_down")  # existing application untouched
    assert await _audit(migrator_engine, listing) == [
        ("marketplace.take_down", {"reason": "scam"}, operator["user"])
    ]


async def test_take_down_restore_and_dismiss_refusals(
    client: AsyncClient, migrator_engine: AsyncEngine, operator: dict[str, Any]
) -> None:
    live = await _live(migrator_engine)
    slug, h = live["slug"], operator["h"]
    body = {"reason": "misleading", "note": "Wrong rent"}

    async def post(path: str, json: Any = None) -> tuple[int, str | None]:
        r = await client.post(f"{OP}/listings/{path}", headers=h, json=json)
        return r.status_code, r.json().get("detail")

    assert await post(f"{random_slug()}/take-down", body) == (
        404,
        "This listing is not on the marketplace",
    )
    assert await post(f"{slug}/restore", {"note": "x"}) == (409, "This listing is not taken down")
    assert await post(f"{slug}/dismiss") == (409, "There are no open reports for this listing")
    assert (await post(f"{slug}/take-down", body))[0] == 200
    assert await post(f"{slug}/take-down", body) == (409, "This listing is already taken down")
    for bad in (
        {"reason": "misleading"},
        {"reason": "nope", "note": "x"},
        {"reason": "scam", "note": ""},
    ):
        assert (await post(f"{slug}/take-down", bad))[0] == 422
    assert (await post(f"{slug}/restore", {}))[0] == 422


async def test_restore_returns_a_published_listing_to_search(
    client: AsyncClient, migrator_engine: AsyncEngine, operator: dict[str, Any]
) -> None:
    live = await _live(migrator_engine)
    slug, listing, h = live["slug"], live["listing"], operator["h"]
    await client.post(
        f"{OP}/listings/{slug}/take-down", headers=h, json={"reason": "other", "note": "Check"}
    )
    r = await client.post(f"{OP}/listings/{slug}/restore", headers=h, json={"note": "Checked"})
    assert r.status_code == 200, r.text
    assert r.json()["moderation"] is None and r.json()["listing"]["hidden_at"] is None
    assert (await client.get(f"{PUBLIC}/listings/{slug}")).status_code == 200
    assert (await client.get(f"/api/v1/public/listings/{slug}")).status_code == 200
    async with migrator_engine.connect() as conn:
        kept = (
            await conn.execute(
                text(
                    "SELECT note, restore_note, restored_by FROM listing_moderation "
                    "WHERE listing_id = :l"
                ),
                {"l": listing},
            )
        ).one()
    assert tuple(kept) == ("Check", "Checked", operator["user"])  # kept for review
    assert [a for a, _, _ in await _audit(migrator_engine, listing)] == [
        "marketplace.take_down",
        "marketplace.restore",
    ]
    restored = (await _audit(migrator_engine, listing))[-1]
    assert restored[1] in (None, {})  # notes are never audited


async def test_dismiss_resolves_reports_and_leaves_the_listing(
    client: AsyncClient, migrator_engine: AsyncEngine, operator: dict[str, Any]
) -> None:
    live = await _live(migrator_engine)
    await _report(client, live["slug"], "already_let", "e")
    r = await client.post(f"{OP}/listings/{live['slug']}/dismiss", headers=operator["h"])
    assert r.status_code == 200, r.text
    assert r.json()["open_reports"] == [] and r.json()["listing"]["hidden_at"] is None
    async with migrator_engine.connect() as conn:
        resolution = (
            await conn.execute(
                text("SELECT resolution FROM listing_reports WHERE listing_id = :l"),
                {"l": live["listing"]},
            )
        ).scalar_one()
    assert resolution == "dismissed"
    audited = await _audit(migrator_engine, live["listing"])
    assert [a for a, _, _ in audited] == ["marketplace.dismiss"]
    queue = (await client.get(f"{OP}/reports")).json()["items"]
    assert live["slug"] not in {g["slug"] for g in queue}


async def test_lookup_finds_published_and_hidden_listings(
    client: AsyncClient, migrator_engine: AsyncEngine, operator: dict[str, Any]
) -> None:
    marker = uuid.uuid4().hex[:10]
    shown = await _live(migrator_engine, headline=f"Sunny flat {marker}")
    hidden = await _live(migrator_engine, headline=f"Dark flat {marker}")
    await client.post(
        f"{OP}/listings/{hidden['slug']}/take-down",
        headers=operator["h"],
        json={"reason": "offensive", "note": "Photos"},
    )
    r = await client.get(f"{OP}/listings", params={"q": marker})
    assert r.status_code == 200, r.text
    assert {(i["slug"], i["hidden_reason"]) for i in r.json()} == {
        (shown["slug"], None),
        (hidden["slug"], "offensive"),
    }
    by_slug = (await client.get(f"{OP}/listings", params={"q": shown["slug"]})).json()
    assert [i["slug"] for i in by_slug] == [shown["slug"]]
    assert (await client.get(f"{OP}/listings", params={"q": "x"})).status_code == 422


async def test_the_agency_sees_the_take_down_and_editing_does_not_clear_it(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    operator: dict[str, Any],
) -> None:
    live = await _live(migrator_engine)
    await client.post(
        f"{OP}/listings/{live['slug']}/take-down",
        headers=operator["h"],
        json={"reason": "discriminatory", "note": "Wording"},
    )
    staff = await bearer_for_role(issuer, idp, migrator_engine, "agency_staff", live["agency"])
    client.cookies.clear()
    h = staff["headers"]
    r = await client.get(f"/api/v1/listings/{live['listing']}", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["moderation"]["reason"] == "discriminatory"
    assert set(r.json()["moderation"]) == {"reason", "hidden_at"}  # never the operator's note
    r = await client.patch(
        f"/api/v1/listings/{live['listing']}", headers=h, json={"headline": "Reworded"}
    )
    assert r.status_code == 200 and r.json()["moderation"]["reason"] == "discriminatory"
    row = await marketplace_row(migrator_engine, live["listing"])
    assert row is not None and row["headline"] == "Reworded"
    assert row["hidden_reason"] == "discriminatory"
    listed = await client.get("/api/v1/listings", headers=h)
    assert [i["moderation"]["reason"] for i in listed.json()["items"]] == ["discriminatory"]
```

`backend/tests/integration/test_platform_operators.py` (change):
```diff
diff --git a/backend/tests/integration/test_platform_operators.py b/backend/tests/integration/test_platform_operators.py
index 1683f77..47b66b9 100644
--- a/backend/tests/integration/test_platform_operators.py
+++ b/backend/tests/integration/test_platform_operators.py
@@ -1,8 +1,10 @@
 """The platform operator role (spec 7.2): commands, sign-in, idle timeout, refusals."""
 
 import argparse
+import hashlib
 import json
 import uuid
+from dataclasses import asdict
 from typing import Any
 
 import pytest
@@ -20,10 +22,10 @@ from app.marketplace.operators import (
     list_operators,
     revoke_operator,
 )
-from tests.auth_helpers import login_as, login_with_role, me
+from tests.auth_helpers import bearer_for_role, login_as, login_with_role, me
 from tests.factories import create_user, make_operator, set_user_erased
 from tests.fakes import FakeIdentityProvider
-from tests.oidc_fakes import FakeCognito
+from tests.oidc_fakes import FakeCognito, FakeIssuer
 
 pytestmark = pytest.mark.integration
 OPERATOR_PERMISSIONS = [
@@ -112,6 +114,7 @@ async def test_operator_without_membership_signs_in_with_operator_permissions(
     assert sid is not None
     data = await store.get(sid)
     assert data is not None and data.idle_seconds == 1800
+    assert (await client.get("/api/v1/operator/reports")).status_code == 200
 
 
 async def test_other_people_have_no_operator_permissions_and_keep_the_default_timeout(
@@ -125,3 +128,80 @@ async def test_other_people_have_no_operator_permissions_and_keep_the_default_ti
     assert (await me(client))["operator_permissions"] == []
     data = await app.state.session_store.get(client.cookies.get("session"))
     assert data is not None and data.idle_seconds is None
+
+
+async def _idle_for(store: SessionStore, sid: str, seconds: int) -> None:
+    """Pretend the session's last request was `seconds` ago."""
+    data = await store.get(sid)
+    assert data is not None
+    data.last_seen -= seconds
+    key = "sess:" + hashlib.sha256(sid.encode()).hexdigest()
+    await store._redis.set(key, json.dumps(asdict(data)))  # noqa: SLF001
+
+
+async def test_an_operator_session_ends_after_thirty_idle_minutes(
+    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine, app: FastAPI
+) -> None:
+    await _sign_in_operator(client, cognito, migrator_engine)
+    store: SessionStore = app.state.session_store
+    sid = client.cookies.get("session")
+    assert sid is not None
+    await _idle_for(store, sid, 29 * 60)
+    assert (await client.get("/api/v1/operator/reports")).status_code == 200  # slides on
+    await _idle_for(store, sid, 31 * 60)
+    assert (await client.get("/api/v1/operator/reports")).status_code == 401
+
+
+async def test_a_member_made_operator_mid_session_gets_the_cap_on_first_operator_request(
+    client: AsyncClient,
+    cognito: FakeCognito,
+    idp: FakeIdentityProvider,
+    migrator_engine: AsyncEngine,
+    app: FastAPI,
+) -> None:
+    admin = await login_with_role(client, cognito, idp, migrator_engine, "agency_admin")
+    await make_operator(migrator_engine, admin["user"])
+    sid = client.cookies.get("session")
+    assert (await app.state.session_store.get(sid)).idle_seconds is None
+    assert (await client.get("/api/v1/operator/reports")).status_code == 200
+    assert (await app.state.session_store.get(sid)).idle_seconds == 1800
+    # Still a member: agency routes keep working in the same session.
+    assert (await client.get("/api/v1/properties")).status_code == 200
+
+
+@pytest.mark.parametrize("mode", ["cookie", "bearer"])
+async def test_operator_routes_refuse_non_operators_and_audit_it(
+    mode: str,
+    client: AsyncClient,
+    cognito: FakeCognito,
+    idp: FakeIdentityProvider,
+    issuer: FakeIssuer,
+    migrator_engine: AsyncEngine,
+) -> None:
+    if mode == "cookie":
+        caller = await login_with_role(client, cognito, idp, migrator_engine, "agency_admin")
+        h = {"X-CSRF-Token": caller["csrf"]}
+    else:
+        caller = await bearer_for_role(issuer, idp, migrator_engine, "agency_admin")
+        h = caller["headers"]
+    r = await client.get("/api/v1/operator/reports", headers=h)
+    assert (r.status_code, r.json()["type"]) == (403, "forbidden")
+    async with migrator_engine.connect() as conn:
+        denied = (
+            await conn.execute(
+                text(
+                    "SELECT count(*) FROM audit_log WHERE agency_id IS NULL AND actor_user_id = :u "
+                    "AND action = 'permission.marketplace.reports.view' AND outcome = 'denied'"
+                ),
+                {"u": caller["user"]},
+            )
+        ).scalar_one()
+    assert denied == 1
+
+
+async def test_operator_writes_need_the_csrf_token(
+    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
+) -> None:
+    await _sign_in_operator(client, cognito, migrator_engine)
+    r = await client.post("/api/v1/operator/listings/abcdefABCDEF/dismiss")
+    assert (r.status_code, r.json()["type"]) == (403, "csrf-failed")
```

`backend/tests/isolation/test_isolation_matrix.py` (change):
```diff
diff --git a/backend/tests/isolation/test_isolation_matrix.py b/backend/tests/isolation/test_isolation_matrix.py
index 413dad2..e2d0a78 100644
--- a/backend/tests/isolation/test_isolation_matrix.py
+++ b/backend/tests/isolation/test_isolation_matrix.py
@@ -536,6 +536,16 @@ CREATE_ENDPOINTS: list[tuple[str, str, Any, str]] = [
 COLLECTION_ROUTES = {("GET", p) for p, _, _ in LIST_ENDPOINTS} | {
     (m, p) for m, p, _, _ in CREATE_ENDPOINTS
 }
+# Platform operator routes (method, template, json body).
+OPERATOR_ENDPOINTS: list[tuple[str, str, Any]] = [
+    ("GET", "/api/v1/operator/reports", None),
+    ("GET", "/api/v1/operator/listings?q=flat", None),
+    ("GET", "/api/v1/operator/listings/{slug}", None),
+    ("POST", "/api/v1/operator/listings/{slug}/take-down", {"reason": "scam", "note": "x"}),
+    ("POST", "/api/v1/operator/listings/{slug}/restore", {"note": "x"}),
+    ("POST", "/api/v1/operator/listings/{slug}/dismiss", None),
+]
+OPERATOR_ROUTES = {(m, p.split("?")[0].replace("{slug}", "{}")) for m, p, _ in OPERATOR_ENDPOINTS}
 # Routes that are deliberately outside this matrix. Every /api/v1 route must be in the matrix
 # or here, so a new route fails the coverage test until someone classifies it.
 NOT_AGENCY_RECORD_ROUTES = {
@@ -573,6 +583,9 @@ NOT_AGENCY_RECORD_ROUTES = {
     ("GET", "/api/v1/public/marketplace/locations"),
     ("GET", "/api/v1/public/marketplace/areas"),
     ("POST", "/api/v1/public/marketplace/reports"),
+    # Platform operator routes: never an agency scope, public listing fields and report
+    # contents only. Every member role is refused them (operator tests below).
+    *OPERATOR_ROUTES,
 }
 NON_API_ROUTES = {"/api/health/live", "/api/health/ready"}
 # The lettings permissions each role must hold (spec section 3), as literals.
```

`frontend/src/test/fixtures.ts` (change):
```diff
diff --git a/frontend/src/test/fixtures.ts b/frontend/src/test/fixtures.ts
index ae6ecdb..36fcb40 100644
--- a/frontend/src/test/fixtures.ts
+++ b/frontend/src/test/fixtures.ts
@@ -239,6 +239,7 @@ export function listingFixture(overrides: Partial<Schemas["ListingOut"]> = {}):
     closed_at: null,
     photos: [PHOTO_1, PHOTO_2],
     apply_path: "/apply/k3J9xQ2mP0aZ",
+    moderation: null,
     ...overrides,
   };
 }
```

- [ ] **Step 2: Run the tests to verify they fail**

Run (from `backend/`): `uv run pytest -q tests/integration/test_moderation_api.py tests/integration/test_platform_operators.py`
Expected: FAIL: the operator routes answer 404 and `ListingOut` has no `moderation`.

- [ ] **Step 3: Add the moderation service, the operator router and the banner field**

`backend/app/listings/repository.py` (change):
```diff
diff --git a/backend/app/listings/repository.py b/backend/app/listings/repository.py
index 9f8fbc2..1481592 100644
--- a/backend/app/listings/repository.py
+++ b/backend/app/listings/repository.py
@@ -20,6 +20,7 @@ from sqlalchemy.ext.asyncio import AsyncSession
 
 from app.access.models import Agency
 from app.listings.models import Listing, ListingPhoto
+from app.marketplace.models import ListingModeration
 from app.properties.address import property_address_expr
 from app.properties.models import Property
 from app.tenancies.models import Tenancy
@@ -193,6 +194,23 @@ async def list_photos(db: AsyncSession, listing_ids: list[UUID]) -> list[PhotoRo
     return [PhotoRow(*r) for r in await db.execute(stmt)]
 
 
+async def open_moderations(
+    db: AsyncSession, listing_ids: list[UUID]
+) -> dict[UUID, tuple[str, datetime]]:
+    """Open take-downs of these listings: listing id -> (reason, hidden at)."""
+    if not listing_ids:
+        return {}
+    rows = await db.execute(
+        select(
+            ListingModeration.listing_id, ListingModeration.reason, ListingModeration.hidden_at
+        ).where(
+            ListingModeration.listing_id.in_(listing_ids),
+            ListingModeration.restored_at.is_(None),
+        )
+    )
+    return {r[0]: (r[1], r[2]) for r in rows}
+
+
 async def get_photo(
     db: AsyncSession, listing_id: UUID, photo_id: UUID, *, for_update: bool = False
 ) -> PhotoRow | None:
```

`backend/app/listings/schemas.py` (change):
```diff
diff --git a/backend/app/listings/schemas.py b/backend/app/listings/schemas.py
index 700199f..02ecbca 100644
--- a/backend/app/listings/schemas.py
+++ b/backend/app/listings/schemas.py
@@ -63,6 +63,13 @@ class PhotoOut(BaseModel):
     large_url: str | None
 
 
+class ListingModerationOut(BaseModel):
+    """A platform take-down of this listing (spec 2026-12-16, 7.4): the reason code only."""
+
+    reason: Literal["scam", "discriminatory", "misleading", "already_let", "offensive", "other"]
+    hidden_at: datetime
+
+
 class ListingOut(BaseModel):
     id: UUID
     property_id: UUID
@@ -81,6 +88,7 @@ class ListingOut(BaseModel):
     closed_at: datetime | None
     photos: list[PhotoOut]
     apply_path: str
+    moderation: ListingModerationOut | None
 
 
 class PresignedPostOut(BaseModel):
```

`backend/app/listings/service.py` (change):
```diff
diff --git a/backend/app/listings/service.py b/backend/app/listings/service.py
index a33279b..4d5e439 100644
--- a/backend/app/listings/service.py
+++ b/backend/app/listings/service.py
@@ -22,6 +22,7 @@ from app.listings.media_keys import SIZES, private_key, public_key, public_url,
 from app.listings.models import MAX_PHOTOS_PER_LISTING
 from app.listings.schemas import (
     ListingIn,
+    ListingModerationOut,
     ListingOut,
     ListingUpdate,
     PhotoOut,
@@ -378,8 +379,12 @@ def _photo_out(media: MediaStore, agency_id: UUID, p: repo.PhotoRow) -> PhotoOut
 
 
 def _listing_out(
-    media: MediaStore, row: repo.ListingRow, photos: list[repo.PhotoRow]
+    media: MediaStore,
+    row: repo.ListingRow,
+    photos: list[repo.PhotoRow],
+    moderations: dict[UUID, tuple[str, datetime]],
 ) -> ListingOut:
+    taken_down = moderations.get(row.id)
     return ListingOut(
         id=row.id,
         property_id=row.property_id,
@@ -398,6 +403,9 @@ def _listing_out(
         closed_at=row.closed_at,
         photos=[_photo_out(media, row.agency_id, p) for p in photos if p.listing_id == row.id],
         apply_path=f"/apply/{row.slug}",
+        moderation=ListingModerationOut(reason=taken_down[0], hidden_at=taken_down[1])
+        if taken_down
+        else None,
     )
 
 
@@ -412,7 +420,8 @@ async def get_listing_detail(ctx: Ctx, media: MediaStore, listing_id: UUID) -> L
     row = await repo.get_listing(ctx.db, listing_id)
     if row is None:  # pragma: no cover - the resolver just saw it in this transaction
         raise NotFound(f"{KIND} not found")
-    return _listing_out(media, row, await repo.list_photos(ctx.db, [listing_id]))
+    photos = await repo.list_photos(ctx.db, [listing_id])
+    return _listing_out(media, row, photos, await repo.open_moderations(ctx.db, [listing_id]))
 
 
 def _cursor(cursor: str | None) -> tuple[datetime, UUID] | None:
@@ -446,7 +455,8 @@ async def list_listings(
     rows = rows[:limit]
     next_cursor = encode_cursor(rows[-1].created_at, str(rows[-1].id)) if more else None
     photos = await repo.list_photos(ctx.db, [r.id for r in rows])
-    items = [_listing_out(media, r, photos) for r in rows]
+    moderations = await repo.open_moderations(ctx.db, [r.id for r in rows])
+    items = [_listing_out(media, r, photos, moderations) for r in rows]
     return Page[ListingOut](items=items, next_cursor=next_cursor)
 
 
```

`backend/app/main.py` (change):
```diff
diff --git a/backend/app/main.py b/backend/app/main.py
index fd70b3e..8563339 100644
--- a/backend/app/main.py
+++ b/backend/app/main.py
@@ -27,6 +27,7 @@ from app.core.redis import build_redis
 from app.listings.public_router import router as public_listings_router
 from app.listings.resolver import ListingResolver
 from app.listings.router import router as listings_router
+from app.marketplace.operator_router import router as operator_router
 from app.marketplace.public_router import router as marketplace_router
 from app.people.router import router as people_router
 from app.properties.resolver import PropertyResolver
@@ -115,6 +116,7 @@ def create_app(
     app.include_router(applications_router)
     register_resolver("application", ApplicationResolver())
     app.include_router(people_router)
-    # Public marketplace: no agency scope, no resolver.
+    # Public marketplace and platform operators: no agency scope, no resolver.
     app.include_router(marketplace_router)
+    app.include_router(operator_router)
     return app
```

`backend/app/marketplace/moderation.py` (new file):
```python
"""Operator actions (spec 7.3): reports queue, listing lookup, take down, restore, dismiss.

Reads the public copy, `listing_moderation` and `listing_reports` only; never an agency table
and never an agency scope. Each action is one transaction and writes one audit row (no agency,
target the listing, metadata the reason code only; notes are never audited).
"""

import math
from collections import defaultdict
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.access.service import audit
from app.core.errors import Conflict, NotFound
from app.marketplace.models import ListingModeration, ListingReport, MarketplaceListing
from app.marketplace.operators import OperatorCtx
from app.marketplace.schemas import (
    ModerationOut,
    OperatorListingDetailOut,
    OperatorListingOut,
    ReportGroupOut,
    ReportGroupsOut,
    ReportOut,
)
from app.marketplace.search import listing_out

M = MarketplaceListing
GROUPS_PER_PAGE = 50
LOOKUP_LIMIT = 20


def _operator_listing(row: MarketplaceListing, base_url: str) -> OperatorListingOut:
    return OperatorListingOut(
        **listing_out(row, base_url), hidden_at=row.hidden_at, hidden_reason=row.hidden_reason
    )


async def _copy(db: AsyncSession, slug: str, *, lock: bool = False) -> MarketplaceListing | None:
    stmt = select(M).where(M.slug == slug)
    if lock:
        stmt = stmt.with_for_update()
    return (await db.execute(stmt)).scalar_one_or_none()


async def _open_moderation(
    db: AsyncSession, slug: str, *, lock: bool = False
) -> ListingModeration | None:
    stmt = select(ListingModeration).where(
        ListingModeration.slug == slug, ListingModeration.restored_at.is_(None)
    )
    if lock:
        stmt = stmt.with_for_update()
    return (await db.execute(stmt)).scalar_one_or_none()


async def _open_reports(db: AsyncSession, slug: str) -> list[ListingReport]:
    stmt = (
        select(ListingReport)
        .where(ListingReport.listing_slug == slug, ListingReport.resolved_at.is_(None))
        .order_by(ListingReport.created_at.desc())
    )
    return list((await db.execute(stmt)).scalars())


async def report_groups(db: AsyncSession, page: int) -> ReportGroupsOut:
    """Open reports grouped by listing, newest report first."""
    rows = await db.execute(
        select(
            ListingReport.listing_slug,
            ListingReport.reason,
            func.count(),
            func.max(ListingReport.created_at),
        )
        .where(ListingReport.resolved_at.is_(None))
        .group_by(ListingReport.listing_slug, ListingReport.reason)
    )
    reasons: dict[str, dict[str, int]] = defaultdict(dict)
    latest: dict[str, datetime] = {}
    for slug, reason, count, newest in rows:
        reasons[slug][reason] = count
        latest[slug] = max(newest, latest.get(slug, newest))
    ordered = sorted(latest, key=lambda s: (latest[s], s), reverse=True)
    chosen = ordered[(page - 1) * GROUPS_PER_PAGE : page * GROUPS_PER_PAGE]
    copies = {c.slug: c for c in (await db.execute(select(M).where(M.slug.in_(chosen)))).scalars()}
    items = [
        ReportGroupOut(
            slug=slug,
            headline=copies[slug].headline if slug in copies else None,
            town=copies[slug].town if slug in copies else None,
            on_marketplace=slug in copies,
            hidden=slug in copies and copies[slug].hidden_at is not None,
            open_reports=sum(reasons[slug].values()),
            reasons=dict(sorted(reasons[slug].items())),
            latest_report_at=latest[slug],
        )
        for slug in chosen
    ]
    total = len(ordered)
    return ReportGroupsOut(
        items=items, page=page, total=total, total_pages=max(1, math.ceil(total / GROUPS_PER_PAGE))
    )


async def lookup(db: AsyncSession, q: str, base_url: str) -> list[OperatorListingOut]:
    """Published or hidden listings by exact slug or headline text."""
    text = q.strip()
    pattern = "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    rows = await db.execute(
        select(M)
        .where(or_(M.slug == text, M.headline.ilike(pattern)))
        .order_by(M.published_at.desc(), M.listing_id)
        .limit(LOOKUP_LIMIT)
    )
    return [_operator_listing(r, base_url) for r in rows.scalars()]


async def detail(db: AsyncSession, slug: str, base_url: str) -> OperatorListingDetailOut:
    copy = await _copy(db, slug)
    moderation = await _open_moderation(db, slug)
    reports = await _open_reports(db, slug)
    if copy is None and moderation is None and not reports:
        raise NotFound("listing not found")
    return OperatorListingDetailOut(
        slug=slug,
        listing=_operator_listing(copy, base_url) if copy else None,
        moderation=ModerationOut(
            reason=moderation.reason, note=moderation.note, hidden_at=moderation.hidden_at
        )
        if moderation
        else None,
        open_reports=[
            ReportOut(
                id=r.id,
                reason=r.reason,
                note=r.note,
                contact_email=r.contact_email,
                created_at=r.created_at,
            )
            for r in reports
        ],
    )


async def _resolve_reports(db: AsyncSession, slug: str, resolution: str) -> int:
    resolved = await db.execute(
        update(ListingReport)
        .where(ListingReport.listing_slug == slug, ListingReport.resolved_at.is_(None))
        .values(resolved_at=func.now(), resolution=resolution)
        .returning(ListingReport.id)
    )
    return len(resolved.all())


async def _audit(ctx: OperatorCtx, action: str, listing_id: UUID, **metadata: Any) -> None:
    await audit(
        ctx.db,
        agency_id=None,
        actor_user_id=ctx.user_id,
        action=action,
        outcome="allowed",
        target_type="listing",
        target_id=str(listing_id),
        metadata=dict(metadata) or None,
    )


async def take_down(ctx: OperatorCtx, slug: str, *, reason: str, note: str) -> None:
    """Hide the listing at once: out of search, its page 410, its apply link refused (the
    database function behind apply skips open take-downs). Existing applications stay."""
    copy = await _copy(ctx.db, slug, lock=True)
    if copy is None:
        raise NotFound("This listing is not on the marketplace")
    if await _open_moderation(ctx.db, slug) is not None:
        raise Conflict("This listing is already taken down")
    moderation = ListingModeration(
        listing_id=copy.listing_id,
        slug=slug,
        agency_id=copy.agency_id,
        reason=reason,
        note=note,
        operator_user_id=ctx.user_id,
    )
    ctx.db.add(moderation)
    await ctx.db.flush()
    await ctx.db.execute(
        update(M)
        .where(M.listing_id == copy.listing_id)
        # now() is the transaction's start time: the same instant as the moderation row.
        .values(hidden_at=func.now(), hidden_reason=reason, updated_at=func.now())
    )
    await _resolve_reports(ctx.db, slug, "taken_down")
    await _audit(ctx, "marketplace.take_down", copy.listing_id, reason=reason)


async def restore(ctx: OperatorCtx, slug: str, *, note: str) -> None:
    """Close the take-down; the listing returns to search if it is still published."""
    moderation = await _open_moderation(ctx.db, slug, lock=True)
    if moderation is None:
        raise Conflict("This listing is not taken down")
    moderation.restored_at = func.now()
    moderation.restored_by = ctx.user_id
    moderation.restore_note = note
    await ctx.db.flush()
    await ctx.db.execute(
        update(M)
        .where(M.listing_id == moderation.listing_id)
        .values(hidden_at=None, hidden_reason=None, updated_at=func.now())
    )
    await _audit(ctx, "marketplace.restore", moderation.listing_id)


async def dismiss(ctx: OperatorCtx, slug: str) -> None:
    """Resolve the open reports as dismissed, leaving the listing as it is."""
    reports = await _open_reports(ctx.db, slug)
    if not reports:
        raise Conflict("There are no open reports for this listing")
    await _resolve_reports(ctx.db, slug, "dismissed")
    await _audit(ctx, "marketplace.dismiss", reports[0].listing_id)
```

`backend/app/marketplace/operator_router.py` (new file):
```python
"""Operator API (spec 7.3). Public listing fields and report contents only."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from app.marketplace import moderation
from app.marketplace.operators import OperatorCtx, require_operator
from app.marketplace.schemas import (
    OperatorListingDetailOut,
    OperatorListingOut,
    ReportGroupsOut,
    RestoreIn,
    TakeDownIn,
)

router = APIRouter(prefix="/api/v1/operator", tags=["operator"])
_reports = require_operator("marketplace.reports.view")
_view = require_operator("marketplace.listings.view")
_moderate = require_operator("marketplace.listings.moderate")


def _base_url(request: Request) -> str:
    base: str = request.app.state.settings.media_public_base_url
    return base


@router.get("/reports", response_model=ReportGroupsOut)
async def list_report_groups(
    page: Annotated[int, Query(ge=1, le=1000)] = 1, ctx: OperatorCtx = Depends(_reports)
) -> ReportGroupsOut:
    return await moderation.report_groups(ctx.db, page)


@router.get("/listings", response_model=list[OperatorListingOut])
async def lookup_listings(
    request: Request,
    q: Annotated[str, Query(min_length=2, max_length=120)],
    ctx: OperatorCtx = Depends(_view),
) -> list[OperatorListingOut]:
    return await moderation.lookup(ctx.db, q, _base_url(request))


@router.get("/listings/{slug}", response_model=OperatorListingDetailOut)
async def get_listing(
    slug: str, request: Request, ctx: OperatorCtx = Depends(_view)
) -> OperatorListingDetailOut:
    return await moderation.detail(ctx.db, slug, _base_url(request))


@router.post("/listings/{slug}/take-down", response_model=OperatorListingDetailOut)
async def take_down(
    slug: str, body: TakeDownIn, request: Request, ctx: OperatorCtx = Depends(_moderate)
) -> OperatorListingDetailOut:
    await moderation.take_down(ctx, slug, reason=body.reason, note=body.note)
    out = await moderation.detail(ctx.db, slug, _base_url(request))
    await ctx.db.commit()
    return out


@router.post("/listings/{slug}/restore", response_model=OperatorListingDetailOut)
async def restore(
    slug: str, body: RestoreIn, request: Request, ctx: OperatorCtx = Depends(_moderate)
) -> OperatorListingDetailOut:
    await moderation.restore(ctx, slug, note=body.note)
    out = await moderation.detail(ctx.db, slug, _base_url(request))
    await ctx.db.commit()
    return out


@router.post("/listings/{slug}/dismiss", response_model=OperatorListingDetailOut)
async def dismiss(
    slug: str, request: Request, ctx: OperatorCtx = Depends(_moderate)
) -> OperatorListingDetailOut:
    await moderation.dismiss(ctx, slug)
    out = await moderation.detail(ctx.db, slug, _base_url(request))
    await ctx.db.commit()
    return out
```

- [ ] **Step 4: Regenerate the client types (the schema changed)**

Run (from the repository root): `(cd backend && uv run python -m app.cli export-openapi --out ../frontend/openapi.json) && (cd frontend && npm run gen:api) && (cd frontend && npm run typecheck && npm run lint)`
Expected: the two generated files change; type-check and lint pass.

- [ ] **Step 5: Run the tests and the gate**

Run (from `backend/`): `uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest -q tests/integration/test_moderation_api.py tests/integration/test_platform_operators.py tests/integration/test_listings_api.py tests/integration/test_landlord_own_listings_api.py tests/isolation/test_isolation_matrix.py -k "not lettings_records and not self_managed and not property_creation and not lists_never and not resolvers"`
Expected: PASS (68 selected tests).

- [ ] **Step 6: Commit**

```bash
git add backend/app/listings/repository.py backend/app/listings/schemas.py backend/app/listings/service.py backend/app/main.py backend/app/marketplace/moderation.py backend/app/marketplace/operator_router.py backend/tests/integration/test_moderation_api.py backend/tests/integration/test_platform_operators.py backend/tests/isolation/test_isolation_matrix.py frontend/src/test/fixtures.ts frontend/openapi.json frontend/src/api/schema.d.ts
git commit -m "feat(backend): operator reports queue, lookup, take down, restore and dismiss" \
  --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```

---

### Task A-5: Isolation matrix for operators; full gate

**Depends on:** A-4.

**Files:**
- Modify: `backend/tests/isolation/test_isolation_matrix.py`

**Interfaces:**
- Consumes: `make_operator`, `sync_listing`, `_lettings_world`, `RECORD_ENDPOINTS`, `CREATE_ENDPOINTS`, `LIST_ENDPOINTS`, `OPERATOR_ENDPOINTS`, `_snapshot`, `_caller`, `_caller_agency`.
- Produces: `test_an_operator_without_membership_reaches_no_agency_route` (cookie and bearer) and `test_operator_routes_refuse_every_member_role` (six roles, cookie and bearer).

What this task proves: spec 7.3's boundary in both directions: an operator with no membership gets 403 on every agency, property, application, tenancy, membership, people and workspace route with nothing changed, while the operator routes answer; every member role, by cookie or bearer, gets 403 on every operator route and nothing is taken down.

- [ ] **Step 1: Write the failing tests**

`backend/tests/isolation/test_isolation_matrix.py` (change):
```diff
diff --git a/backend/tests/isolation/test_isolation_matrix.py b/backend/tests/isolation/test_isolation_matrix.py
index e2d0a78..1b8fa48 100644
--- a/backend/tests/isolation/test_isolation_matrix.py
+++ b/backend/tests/isolation/test_isolation_matrix.py
@@ -24,6 +24,8 @@ from tests.factories import (
     create_self_managed_workspace,
     create_tenancy,
     create_user,
+    make_operator,
+    sync_listing,
     workspace_owner,
 )
 from tests.fakes import FakeIdentityProvider
@@ -584,7 +586,7 @@ NOT_AGENCY_RECORD_ROUTES = {
     ("GET", "/api/v1/public/marketplace/areas"),
     ("POST", "/api/v1/public/marketplace/reports"),
     # Platform operator routes: never an agency scope, public listing fields and report
-    # contents only. Every member role is refused them (operator tests below).
+    # contents only. OPERATOR_ROUTES below pins that every other caller is refused.
     *OPERATOR_ROUTES,
 }
 NON_API_ROUTES = {"/api/health/live", "/api/health/ready"}
@@ -1321,3 +1323,86 @@ async def test_workspace_routes_reach_only_the_active_workspace(
     assert _problem(r) == FORBIDDEN
     assert await _names(migrator_engine, agency, other) == before
     assert (await _names(migrator_engine, own))[own] == ("Changed", "Changed label")
+
+
+async def _operator_headers(
+    mode: str,
+    client: AsyncClient,
+    cognito: FakeCognito,
+    issuer: FakeIssuer,
+    engine: AsyncEngine,
+) -> dict[str, str]:
+    """A platform operator with no membership anywhere."""
+    sub, email = f"sub-{uuid4()}", f"ops-{uuid4().hex[:8]}@example.com"
+    user = await create_user(engine, sub=sub, email=email)
+    await make_operator(engine, user)
+    client.cookies.clear()
+    if mode == "cookie":
+        await login_as(client, cognito, sub=sub, email=email)
+        return {"X-CSRF-Token": (await me(client))["csrf_token"]}
+    return {"Authorization": f"Bearer {issuer.access_token(sub)}"}
+
+
+@pytest.mark.parametrize("mode", AUTH_MODES)
+async def test_an_operator_without_membership_reaches_no_agency_route(
+    mode: str,
+    client: AsyncClient,
+    cognito: FakeCognito,
+    issuer: FakeIssuer,
+    migrator_engine: AsyncEngine,
+) -> None:
+    """Spec 7.3: operators cannot read or write any agency, property, application, tenancy,
+    membership or people route."""
+    world = await _lettings_world(migrator_engine)
+    h = await _operator_headers(mode, client, cognito, issuer, migrator_engine)
+    before = await _snapshot(migrator_engine, world)
+    for method, path, body, _ in [*RECORD_ENDPOINTS, *CREATE_ENDPOINTS]:
+        r = await client.request(method, _fill(path, world), headers=h, json=_fill(body, world))
+        assert _problem(r) == FORBIDDEN, (method, path, r.text)
+    for path, _, _ in LIST_ENDPOINTS:
+        assert _problem(await client.get(path, headers=h)) == FORBIDDEN, path
+    for method, path in (
+        ("GET", "/api/v1/members"),
+        ("GET", "/api/v1/audit"),
+        ("GET", "/api/v1/workspaces/current"),
+        ("PATCH", "/api/v1/workspaces/current"),
+    ):
+        r = await client.request(method, path, headers=h, json={"name": "X"})
+        assert _problem(r) == FORBIDDEN, (method, path)
+    assert await _snapshot(migrator_engine, world) == before
+    # ...while the operator routes answer.
+    assert (await client.get("/api/v1/operator/reports", headers=h)).status_code == 200
+
+
+@pytest.mark.parametrize("mode", AUTH_MODES)
+@pytest.mark.parametrize("role", LETTINGS_ROLES)
+async def test_operator_routes_refuse_every_member_role(
+    mode: str,
+    role: str,
+    client: AsyncClient,
+    cognito: FakeCognito,
+    idp: FakeIdentityProvider,
+    issuer: FakeIssuer,
+    migrator_engine: AsyncEngine,
+) -> None:
+    world = await _lettings_world(migrator_engine)
+    async with migrator_engine.connect() as conn:
+        slug = (
+            await conn.execute(
+                text("SELECT slug FROM listings WHERE id = :l"), {"l": world["listing"]}
+            )
+        ).scalar_one()
+    await sync_listing(migrator_engine, world["agency"], world["listing"])
+    agency = await _caller_agency(role, migrator_engine)
+    h = await _caller(mode, role, client, cognito, idp, issuer, migrator_engine, agency)
+    for method, path, body in OPERATOR_ENDPOINTS:
+        r = await client.request(method, path.format(slug=slug), headers=h, json=body)
+        assert _problem(r) == FORBIDDEN, (role, method, path, r.text)
+    async with migrator_engine.connect() as conn:
+        taken = (
+            await conn.execute(
+                text("SELECT count(*) FROM listing_moderation WHERE listing_id = :l"),
+                {"l": world["listing"]},
+            )
+        ).scalar_one()
+    assert taken == 0
```

- [ ] **Step 2: Run the tests to verify they fail**

Run (from `backend/`): `uv run pytest -q tests/isolation/test_isolation_matrix.py -k operator`
Expected: the two new tests are collected and PASS straight away (they pin behaviour built in A-3 and A-4); if either fails, fix the task that introduced the gap.

- [ ] **Step 3: OpenAPI drift check (the CI step)**

Run (from the repository root): `(cd backend && uv run python -m app.cli export-openapi --out ../frontend/openapi.json) && (cd frontend && npm run gen:api) && git diff --exit-code -- frontend/openapi.json frontend/src/api/schema.d.ts && (cd frontend && npm test)`
Expected: exit code 0; frontend 294 tests pass.

- [ ] **Step 4: Run the tests and the gate**

Run (from `backend/`): `uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest --cov=app --cov-report=term-missing --cov-fail-under=85 -q`
Expected: PASS (about 887 tests), total coverage about 98%. Re-run `tests/integration/test_deps.py::test_rotated_token_is_saved_even_if_the_request_is_cancelled` alone if it fails (overview note 32).

- [ ] **Step 5: Commit**

```bash
git add backend/tests/isolation/test_isolation_matrix.py
git commit -m "test(backend): isolation matrix for operators and the marketplace routes" \
  --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```

---

## Self-review against the spec

| Spec item | Where |
|---|---|
| 4: the public API reads only the copy and postcode tables, no agency scope, no credentials | `search.py`, `public_router.py`; `test_no_session_is_needed_and_none_is_used` |
| 6.1 `GET /search`: location, near and radius, rent, beds, type, furnishing, available by, accepting applications, four sorts, 24 a page | `test_filters_and_sorts`, `test_paging_is_24_per_page`, `test_radius_search_and_nearest_sort` |
| Card fields; distance "about N miles" to the half mile | `test_search_by_town_area_or_district_returns_public_cards`; `round_half_mile` |
| Unknown `near` 422 with the message; bad filters 422 with field errors | `test_bad_filters_are_422_field_errors`, `test_invalid_values_are_422` |
| Great-circle distance between sector centres; no position excluded from radius only | `distance_miles`; `test_radius_search_and_nearest_sort` |
| `GET /listings/{slug}`; hidden or absent 410 reason-free | `test_detail_and_the_410_rules` |
| `GET /locations` up to 10 live; `GET /areas` live counts | `test_locations_and_areas_list_live_listings_only` |
| `Cache-Control: public, max-age=60` except reports | public API tests; `test_a_report_is_stored_with_a_salted_ip_hash` |
| Shared public rate limit | `test_search_and_detail_share_the_public_limit` |
| 7.1 reasons, note up to 1,000, contact email | `ReportIn`; `test_bad_reports_are_422` |
| 5 an hour per IP; one per IP per listing per day; honeypot | `test_at_most_five_reports_an_hour_per_ip`, `test_duplicates_and_the_honeypot_answer_alike_without_storing` |
| Salted IP hash cleared after 30 days; resolved reports deleted after 12 months | `test_retention_clears_old_ip_hashes_and_deletes_old_resolved_reports`, `test_the_daily_purge_command_also_purges_reports` |
| Notes and emails never logged or audited | `test_a_report_is_stored_with_a_salted_ip_hash`; operator audit metadata (`test_restore_returns_a_published_listing_to_search`) |
| 7.2 `platform_operator` through `platform_operators`; command-only grant and revoke | Part 01 D-1; `test_grant_list_and_revoke_by_command`, `test_operator_commands_run_as_the_owner_and_print_json` |
| Operator with no membership lands in the operator area (API side: `/me`) | `test_operator_without_membership_signs_in_with_operator_permissions` |
| 30-minute operator idle timeout; agency sessions unchanged | `test_an_operator_session_ends_after_thirty_idle_minutes`, `test_other_people_have_no_operator_permissions_and_keep_the_default_timeout`, `test_a_session_can_have_a_shorter_idle_timeout` |
| Three operator permissions | Part 01 `test_operator_role_and_permissions_cannot_be_a_membership`; `/me` test |
| 7.3 queue, detail, take down (reason and note), restore (note), dismiss, lookup | `test_moderation_api.py` |
| Take-down effects: out of search, page 410, apply link refused, existing applications untouched, reports resolved | `test_take_down_hides_everywhere_and_refuses_new_applications` |
| Audit rows `marketplace.take_down`, `.restore`, `.dismiss`, reason code only | same file |
| 403 on every non-operator route for an operator; operator routes refuse others; matrix pins it | A-5 tests; `test_operator_routes_refuse_non_operators_and_audit_it` |
| 7.4 banner data for the agency; edit does not clear the take-down | `test_the_agency_sees_the_take_down_and_editing_does_not_clear_it` |
| 7.5 public fields and report contents only | `test_operators_see_public_listing_fields_only` |
| 7.6 compensating controls (command-only creation, timeout, narrow permissions, audit, list command) | A-3 and A-4 tests |
| 10 error table (bad filter, unknown near, 410, 429, sync failure, deposit) | Tests above; sync and deposit in part 01 |
| 11 isolation matrix | A-5 |
| OpenAPI drift check covers the new routes | A-1 to A-5 regeneration steps; A-5 drift check |

Placeholder scan: no "TBD", "TODO", "similar to Task", or step without its code. Names match the overview's contracts. Every diff and file above was generated from commits that were applied and tested in order in a scratch clone (results in the overview).
