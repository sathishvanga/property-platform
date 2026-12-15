"""Keeping `marketplace_listings` in step with the source tables (spec 5.2).

`sync_marketplace_listing` runs inside the caller's transaction, under the caller's agency
scope (row-level security), so a failure rolls the triggering change back. It recomputes the
row from the source: an upsert when the listing is published, a delete otherwise. The
take-down state comes from `listing_moderation`, so a rebuild never loses it.

Lock order (shared with `moderation.take_down` and `moderation.restore`): the copy row in
`marketplace_listings` first, then the open `listing_moderation` row, both FOR UPDATE. The sync
and an operator action on the same listing therefore serialise, and under READ COMMITTED the
moderation read that follows the wait sees the committed take-down or restore, so an agency
edit can never undo one. When the copy row does not exist yet (a first publish or a republish
of a taken-down listing) the open moderation row is the meeting point: restore locks it too.
Row locks, not advisory locks, so a whole-agency resync does not fill the lock table.
"""

import logging
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, delete, literal_column, or_, select, text
from sqlalchemy.dialects.postgresql import UUID as PgUUID
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.access.models import Agency
from app.core.db import set_db_scope
from app.listings.models import Listing, ListingPhoto
from app.marketplace.models import ListingModeration, MarketplaceListing, PostcodeSector
from app.marketplace.rules import postcode_district, postcode_sector, rent_pcm_pence
from app.properties.models import Property

log = logging.getLogger(__name__)

# The agency the transaction is scoped to; null (so nothing matches) when no scope is set.
SCOPED_AGENCY: ColumnElement[UUID] = literal_column(
    "nullif(current_setting('app.agency_id', true), '')::uuid", type_=PgUUID(as_uuid=True)
)

# Every column the sync writes, except the key and the bookkeeping timestamp.
CONTENT_COLUMNS = (
    "slug",
    "agency_id",
    "headline",
    "description",
    "area_label",
    "postcode_district",
    "postcode_sector",
    "sector_lat",
    "sector_lng",
    "town",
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
    "hidden_at",
    "hidden_reason",
)


async def _source(db: AsyncSession, listing_id: UUID) -> dict[str, Any] | None:
    """The public fields of a published listing, or None when it is not published (or not
    visible under the current scope)."""
    row = (
        await db.execute(
            select(
                Listing.slug,
                Listing.agency_id,
                Listing.headline,
                Listing.description,
                Listing.area_label,
                Listing.rent_pence,
                Listing.rent_frequency,
                Listing.deposit_pence,
                Listing.available_from,
                Listing.accepting_applications,
                Listing.published_at,
                Property.postcode,
                Property.town,
                Property.property_type,
                Property.bedrooms,
                Property.bathrooms,
                Property.furnishing,
                # Never the agency's (or a self-managed workspace's) internal name.
                Agency.public_label,
            )
            .join(Property, Property.id == Listing.property_id)
            .join(Agency, Agency.id == Listing.agency_id)
            .where(Listing.id == listing_id, Listing.status == "published")
        )
    ).one_or_none()
    if row is None:
        return None
    sector_code = postcode_sector(row.postcode)
    sector = (
        await db.execute(
            select(PostcodeSector.lat, PostcodeSector.lng, PostcodeSector.town).where(
                PostcodeSector.sector == sector_code
            )
        )
    ).one_or_none()
    moderation = (
        await db.execute(
            select(ListingModeration.hidden_at, ListingModeration.reason)
            .where(
                ListingModeration.listing_id == listing_id,
                ListingModeration.restored_at.is_(None),
            )
            # Waits for an in-flight restore, then rechecks restored_at (see the lock order).
            .with_for_update()
        )
    ).one_or_none()
    photos = (
        await db.execute(
            select(ListingPhoto.id, ListingPhoto.width, ListingPhoto.height)
            .where(ListingPhoto.listing_id == listing_id, ListingPhoto.status == "ready")
            .order_by(ListingPhoto.position, ListingPhoto.created_at)
        )
    ).all()
    return {
        "slug": row.slug,
        "agency_id": row.agency_id,
        "headline": row.headline,
        "description": row.description,
        "area_label": row.area_label,
        "postcode_district": postcode_district(row.postcode),
        "postcode_sector": sector_code,
        "sector_lat": sector.lat if sector else None,
        "sector_lng": sector.lng if sector else None,
        "town": sector.town if sector else row.town,
        "property_type": row.property_type,
        "bedrooms": row.bedrooms,
        "bathrooms": row.bathrooms,
        "furnishing": row.furnishing,
        "rent_pence": row.rent_pence,
        "rent_frequency": row.rent_frequency,
        "rent_pcm_pence": rent_pcm_pence(row.rent_pence, row.rent_frequency),
        "deposit_pence": row.deposit_pence,
        "available_from": row.available_from,
        "accepting_applications": row.accepting_applications,
        "published_at": row.published_at,
        "advertiser_label": row.public_label,
        "photos": [{"id": str(p.id), "width": p.width, "height": p.height} for p in photos],
        "hidden_at": moderation.hidden_at if moderation else None,
        "hidden_reason": moderation.reason if moderation else None,
    }


async def lock_copy_row(db: AsyncSession, listing_id: UUID) -> None:
    """The first lock of the lock order above. A no-op when the copy row does not exist."""
    await db.execute(
        select(MarketplaceListing.listing_id)
        .where(MarketplaceListing.listing_id == listing_id)
        .with_for_update()
    )


async def sync_marketplace_listing(db: AsyncSession, listing_id: UUID) -> None:
    """Recompute one row of the copy in the caller's transaction (spec 5.2)."""
    await lock_copy_row(db, listing_id)
    values = await _source(db, listing_id)
    if values is None:
        # Only a row of the scoped agency: an id from elsewhere is never touched.
        await db.execute(
            delete(MarketplaceListing).where(
                MarketplaceListing.listing_id == listing_id,
                MarketplaceListing.agency_id == SCOPED_AGENCY,
            )
        )
        return
    stmt = pg_insert(MarketplaceListing).values(listing_id=listing_id, **values)
    excluded = stmt.excluded
    await db.execute(
        stmt.on_conflict_do_update(
            index_elements=[MarketplaceListing.listing_id],
            set_={**{c: excluded[c] for c in CONTENT_COLUMNS}, "updated_at": text("now()")},
            # Unchanged rows are left alone, so updated_at means "last real change".
            where=or_(
                *(
                    getattr(MarketplaceListing, c).is_distinct_from(excluded[c])
                    for c in CONTENT_COLUMNS
                )
            ),
        )
    )


async def sync_property_listings(db: AsyncSession, property_id: UUID) -> None:
    """Every listing of a property (property edit or archive)."""
    ids = (await db.execute(select(Listing.id).where(Listing.property_id == property_id))).scalars()
    for listing_id in list(ids):
        await sync_marketplace_listing(db, listing_id)


async def sync_agency_listings(db: AsyncSession, agency_id: UUID) -> None:
    """Every listing of an agency (its public label changed)."""
    ids = (await db.execute(select(Listing.id).where(Listing.agency_id == agency_id))).scalars()
    for listing_id in list(ids):
        await sync_marketplace_listing(db, listing_id)


@dataclass
class RebuildResult:
    added: int = 0
    updated: int = 0
    removed: int = 0

    def __iadd__(self, other: "RebuildResult") -> "RebuildResult":
        self.added += other.added
        self.updated += other.updated
        self.removed += other.removed
        return self

    def as_dict(self) -> dict[str, int]:
        return {"added": self.added, "updated": self.updated, "removed": self.removed}


async def _snapshot(db: AsyncSession, agency_id: UUID) -> dict[UUID, tuple[Any, ...]]:
    columns = [getattr(MarketplaceListing, c) for c in CONTENT_COLUMNS]
    rows = await db.execute(
        select(MarketplaceListing.listing_id, *columns).where(
            MarketplaceListing.agency_id == agency_id
        )
    )
    return {r[0]: tuple(r[1:]) for r in rows}


async def rebuild_agency(db: AsyncSession, agency_id: UUID) -> RebuildResult:
    """Recompute every row of one agency. Needs the transaction scoped to `agency_id`."""
    before = await _snapshot(db, agency_id)
    await sync_agency_listings(db, agency_id)
    after = await _snapshot(db, agency_id)
    return RebuildResult(
        added=len(after.keys() - before.keys()),
        updated=sum(1 for k in after.keys() & before.keys() if after[k] != before[k]),
        removed=len(before.keys() - after.keys()),
    )


async def rebuild_marketplace(engine: AsyncEngine) -> RebuildResult:
    """`python -m app.cli rebuild-marketplace`: first load and repair. One transaction per
    agency, each scoped to that agency, so row-level security applies to every source read."""
    async with AsyncSession(engine) as db:
        async with db.begin():
            agencies = list((await db.execute(text("SELECT agencies_for_maintenance()"))).scalars())
    total = RebuildResult()
    for agency_id in agencies:
        async with AsyncSession(engine) as db:
            async with db.begin():
                await set_db_scope(db, agency_id=agency_id)
                total += await rebuild_agency(db, agency_id)
    log.info("marketplace rebuilt", extra={"fields": total.as_dict()})
    return total
