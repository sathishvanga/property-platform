"""Public marketplace reads (spec 6.1): search, detail, location suggestions, area counts.

Reads `marketplace_listings`, `marketplace_advertisers`, `postcode_sectors` and `postcodes`
only. Never sets an agency scope and never reads an agency table. Every read here passes through
`public_filter()`: hidden rows and the listings of a workspace that cannot advertise are left out.
"""

import math
import re
from datetime import date
from typing import Any
from uuid import UUID

from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, Field
from sqlalchemy import ColumnElement, Select, and_, exists, func, literal, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.listings.media_keys import public_url
from app.listings.schemas import PublicPhoto
from app.marketplace.models import (
    MarketplaceAdvertiser,
    MarketplaceListing,
    Postcode,
    PostcodeSector,
)
from app.marketplace.schemas import (
    PAGE_SIZE,
    RADII_MILES,
    SITEMAP_MAX_LISTINGS,
    AdvertiserOut,
    AreasOut,
    DistrictCountOut,
    LocationOut,
    MarketplaceCardOut,
    MarketplaceListingOut,
    SearchOut,
    SitemapEntryOut,
    SitemapOut,
    SortOrder,
    TownCountOut,
)
from app.properties.schemas import Furnishing, PropertyType, normalise_postcode

EARTH_RADIUS_MILES = 3958.8
NEAR_NOT_FOUND = "We couldn't find that postcode or place"
SECTOR = re.compile(r"[A-Z]{1,2}[0-9][A-Z0-9]? [0-9]")
DISTRICT = re.compile(r"[A-Z]{1,2}[0-9][A-Z0-9]?")
M = MarketplaceListing
A = MarketplaceAdvertiser


def public_filter() -> ColumnElement[bool]:
    """The one rule for what the public may see (spec 12, D13): the listing is not taken down
    and its workspace is active and can advertise. Every read in this module and the report
    form use it; nothing else may filter on `hidden_at` by itself. A workspace with no
    advertiser row is not shown (it fails closed)."""
    return and_(M.hidden_at.is_(None), exists().where(A.agency_id == M.agency_id, A.live))


def placed_by_postcode_data() -> ColumnElement[bool]:
    """True for a listing whose town is the postcode data's, not the advertiser's.

    The copy takes its town and its position from the postcode sector together
    (`sync._source`). When the sector is unknown (a postcode the data does not hold,
    and every Northern Ireland postcode) the copy has no position and its town is the one the
    advertiser typed for the property, which nobody has looked at. So a position means the
    town can be shown as a place in its own right; no position means it is only a word on that
    one listing."""
    return M.sector_lat.is_not(None)


class SearchQuery(BaseModel):
    """Query string of GET /search. Rents are whole pounds per month."""

    location: str | None = Field(None, min_length=1, max_length=100)
    # Exact town or postcode district only (area pages); `location` also matches area labels.
    town: str | None = Field(None, min_length=1, max_length=100)
    district: str | None = Field(None, min_length=1, max_length=10)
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
    where: list[ColumnElement[bool]] = [public_filter()]
    if q.location:
        where.append(_location(q.location))
    if q.town:
        where.append(func.lower(M.town) == re.sub(r"\s+", " ", q.town.strip()).lower())
    if q.district:
        where.append(M.postcode_district == q.district.upper().replace(" ", ""))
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
    # `public_filter()` already requires the advertiser row, so the join drops nothing; it only
    # brings the advertiser's kind, which the public listing shows too. An alias, so the
    # subquery inside `public_filter()` keeps its own FROM.
    advertiser = aliased(A)
    stmt: Select[Any] = (
        select(M, distance if distance is not None else literal(None), advertiser.is_agent)
        .join(advertiser, advertiser.agency_id == M.agency_id)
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
            available_from=row.available_from,
            accepting_applications=row.accepting_applications,
            advertiser_label=row.advertiser_label,
            advertiser_is_agent=is_agent,
            photo=_photo(row.slug, row.photos[0], base_url) if row.photos else None,
            distance_miles=round_half_mile(miles) if miles is not None else None,
        )
        for row, miles, is_agent in (await db.execute(stmt)).all()
    ]
    return SearchOut(
        items=items,
        page=q.page,
        page_size=PAGE_SIZE,
        total=total,
        total_pages=max(1, math.ceil(total / PAGE_SIZE)),
    )


def _advertiser_out(row: MarketplaceAdvertiser) -> AdvertiserOut:
    """What the advertiser states. A private landlord states nothing (the database constraint
    `agencies_stated_agency_only` keeps the copied fields empty for one)."""
    return AdvertiserOut(
        is_agent=row.is_agent,
        redress_scheme=row.redress_scheme,
        redress_number=row.redress_number,
        cmp_state=row.cmp_state,
        cmp_scheme=row.cmp_scheme,
        cmp_number=row.cmp_number,
        fees_url=row.fees_url,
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
    row = (await db.execute(select(M).where(M.slug == slug, public_filter()))).scalar_one_or_none()
    if row is None:
        return None
    advertiser = (
        await db.execute(select(A).where(A.agency_id == row.agency_id))
    ).scalar_one_or_none()
    return MarketplaceListingOut(
        **listing_out(row, base_url),
        advertiser=_advertiser_out(advertiser) if advertiser else None,
    )


def _like_prefix(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"{escaped}%"


async def locations(db: AsyncSession, q: str) -> list[LocationOut]:
    """Up to 10 towns, districts and areas with live listings that start with `q`."""
    pattern = _like_prefix(re.sub(r"\s+", " ", q.strip()))
    live = public_filter()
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


def district_order(district: str) -> tuple[str, int, str]:
    """Sort key that puts postcode districts in the order people read them: M4 before M14,
    EC1 before EC1A before EC2. As text, "M14" sorts before "M4"."""
    found = re.fullmatch(r"([A-Z]+)([0-9]+)(.*)", district.upper())
    if found is None:
        return (district.upper(), 0, "")
    return (found.group(1), int(found.group(2)), found.group(3))


async def areas(db: AsyncSession) -> AreasOut:
    """The towns and postcode districts with live listings, for the home page's list of areas,
    the area pages, the footer and the sitemap.

    Only places that come from the postcode data: a listing whose sector is unknown adds no
    town and no district, and is not counted in one, so text an advertiser typed never becomes
    a link on every page. The listing itself is still shown, and search still finds it by its
    town, district or area."""
    rows = await db.execute(
        select(M.town, M.postcode_district, func.count())
        .where(public_filter(), placed_by_postcode_data())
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
    for entry in towns.values():
        entry.districts.sort(key=lambda d: district_order(d.district))
    return AreasOut(towns=sorted(towns.values(), key=lambda t: t.slug))


async def sitemap(db: AsyncSession) -> SitemapOut:
    """Every live slug in one query, for sitemap.xml (one call instead of a page walk)."""
    rows = await db.execute(
        select(M.slug, M.updated_at)
        .where(public_filter())
        .order_by(M.published_at.desc(), M.listing_id)
        .limit(SITEMAP_MAX_LISTINGS)
    )
    return SitemapOut(listings=[SitemapEntryOut(slug=s, updated_at=u) for s, u in rows])
