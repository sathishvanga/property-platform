from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Select,
    delete,
    exists,
    func,
    insert,
    literal,
    or_,
    select,
    text,
    tuple_,
    update,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.access.models import Agency
from app.listings.models import Listing, ListingPhoto
from app.marketplace.models import ListingModeration
from app.properties.address import property_address_expr
from app.properties.models import Property
from app.tenancies.models import Tenancy


@dataclass(frozen=True)
class ListingRow:
    id: UUID
    agency_id: UUID
    property_id: UUID
    property_address: str
    slug: str
    status: str
    headline: str
    description: str
    area_label: str
    rent_pence: int
    rent_frequency: str
    deposit_pence: int | None
    available_from: date
    accepting_applications: bool
    published_at: datetime | None
    closed_at: datetime | None
    created_at: datetime


_LISTING_COLUMNS = (
    Listing.id,
    Listing.agency_id,
    Listing.property_id,
    property_address_expr(),
    Listing.slug,
    Listing.status,
    Listing.headline,
    Listing.description,
    Listing.area_label,
    Listing.rent_pence,
    Listing.rent_frequency,
    Listing.deposit_pence,
    Listing.available_from,
    Listing.accepting_applications,
    Listing.published_at,
    Listing.closed_at,
    Listing.created_at,
)


@dataclass(frozen=True)
class PhotoRow:
    id: UUID
    listing_id: UUID
    position: int
    status: str
    width: int | None
    height: int | None


@dataclass(frozen=True)
class PublicListingRow:
    slug: str
    agency_public_label: str
    agency_slug: str
    headline: str
    description: str
    area_label: str
    postcode: str
    property_type: str
    bedrooms: int
    bathrooms: int
    furnishing: str
    rent_pence: int
    rent_frequency: str
    deposit_pence: int | None
    available_from: date
    accepting_applications: bool
    listing_id: UUID


def _listing_select() -> Select[Any]:
    return select(*_LISTING_COLUMNS).join(Property, Property.id == Listing.property_id)


async def get_listing(
    db: AsyncSession, listing_id: UUID, *, for_update: bool = False
) -> ListingRow | None:
    stmt = _listing_select().where(Listing.id == listing_id)
    if for_update:
        stmt = stmt.with_for_update(of=Listing)
    row = (await db.execute(stmt)).one_or_none()
    return ListingRow(*row) if row else None


async def insert_listing(
    db: AsyncSession, *, agency_id: UUID, property_id: UUID, slug: str, values: dict[str, Any]
) -> UUID:
    listing_id: UUID = (
        await db.execute(
            insert(Listing)
            .values(agency_id=agency_id, property_id=property_id, slug=slug, **values)
            .returning(Listing.id)
        )
    ).scalar_one()
    return listing_id


async def update_listing(db: AsyncSession, listing_id: UUID, values: dict[str, Any]) -> None:
    await db.execute(
        update(Listing).where(Listing.id == listing_id).values(**values, updated_at=func.now())
    )


async def has_open_listing(db: AsyncSession, property_id: UUID) -> bool:
    stmt = select(exists().where(Listing.property_id == property_id, Listing.status != "closed"))
    return bool((await db.execute(stmt)).scalar_one())


async def has_published_listing(db: AsyncSession, property_id: UUID) -> bool:
    stmt = select(exists().where(Listing.property_id == property_id, Listing.status == "published"))
    return bool((await db.execute(stmt)).scalar_one())


async def vacant_on(db: AsyncSession, property_id: UUID, day: date) -> bool:
    """No active tenancy covers `day` (tenancies that end before it are ignored)."""
    covering = exists().where(
        Tenancy.property_id == property_id,
        Tenancy.status == "active",
        Tenancy.start_date <= day,
        or_(Tenancy.end_date.is_(None), Tenancy.end_date >= day),
    )
    return not bool((await db.execute(select(covering))).scalar_one())


async def list_listings(
    db: AsyncSession,
    *,
    visible: Select[tuple[UUID]] | None,
    property_id: UUID | None,
    status: str | None,
    limit: int,
    after: tuple[datetime, UUID] | None,
) -> list[ListingRow]:
    stmt = _listing_select().order_by(Listing.created_at.desc(), Listing.id.desc()).limit(limit)
    if visible is not None:
        stmt = stmt.where(Listing.id.in_(visible))
    if property_id is not None:
        stmt = stmt.where(Listing.property_id == property_id)
    if status is not None:
        stmt = stmt.where(Listing.status == status)
    if after:
        stmt = stmt.where(
            tuple_(Listing.created_at, Listing.id) < tuple_(literal(after[0]), literal(after[1]))
        )
    return [ListingRow(*r) for r in await db.execute(stmt)]


async def list_photos(db: AsyncSession, listing_ids: list[UUID]) -> list[PhotoRow]:
    if not listing_ids:
        return []
    stmt = (
        select(
            ListingPhoto.id,
            ListingPhoto.listing_id,
            ListingPhoto.position,
            ListingPhoto.status,
            ListingPhoto.width,
            ListingPhoto.height,
        )
        .where(ListingPhoto.listing_id.in_(listing_ids))
        .order_by(ListingPhoto.listing_id, ListingPhoto.position, ListingPhoto.created_at)
    )
    return [PhotoRow(*r) for r in await db.execute(stmt)]


async def open_moderations(
    db: AsyncSession, listing_ids: list[UUID]
) -> dict[UUID, tuple[str, datetime]]:
    """Open take-downs of these listings: listing id -> (reason, hidden at)."""
    if not listing_ids:
        return {}
    rows = await db.execute(
        select(
            ListingModeration.listing_id, ListingModeration.reason, ListingModeration.hidden_at
        ).where(
            ListingModeration.listing_id.in_(listing_ids),
            ListingModeration.restored_at.is_(None),
        )
    )
    return {r[0]: (r[1], r[2]) for r in rows}


async def get_photo(
    db: AsyncSession, listing_id: UUID, photo_id: UUID, *, for_update: bool = False
) -> PhotoRow | None:
    stmt = select(
        ListingPhoto.id,
        ListingPhoto.listing_id,
        ListingPhoto.position,
        ListingPhoto.status,
        ListingPhoto.width,
        ListingPhoto.height,
    ).where(ListingPhoto.id == photo_id, ListingPhoto.listing_id == listing_id)
    if for_update:
        stmt = stmt.with_for_update(of=ListingPhoto)
    row = (await db.execute(stmt)).one_or_none()
    return PhotoRow(*row) if row else None


async def count_live_photos(db: AsyncSession, listing_id: UUID) -> int:
    """Photos that count towards the limit: pending and ready (rejected ones do not)."""
    stmt = select(func.count()).where(
        ListingPhoto.listing_id == listing_id, ListingPhoto.status != "rejected"
    )
    return int((await db.execute(stmt)).scalar_one())


async def insert_photo(db: AsyncSession, *, agency_id: UUID, listing_id: UUID) -> UUID:
    next_position = (
        select(func.coalesce(func.max(ListingPhoto.position) + 1, 0))
        .where(ListingPhoto.listing_id == listing_id)
        .scalar_subquery()
    )
    photo_id: UUID = (
        await db.execute(
            insert(ListingPhoto)
            .values(agency_id=agency_id, listing_id=listing_id, position=next_position)
            .returning(ListingPhoto.id)
        )
    ).scalar_one()
    return photo_id


async def set_photo_ready(db: AsyncSession, photo_id: UUID, width: int, height: int) -> None:
    await db.execute(
        update(ListingPhoto)
        .where(ListingPhoto.id == photo_id)
        .values(status="ready", width=width, height=height)
    )


async def set_photo_rejected(db: AsyncSession, photo_id: UUID) -> None:
    await db.execute(
        update(ListingPhoto).where(ListingPhoto.id == photo_id).values(status="rejected")
    )


async def set_photo_position(db: AsyncSession, photo_id: UUID, position: int) -> None:
    await db.execute(
        update(ListingPhoto).where(ListingPhoto.id == photo_id).values(position=position)
    )


async def delete_photo(db: AsyncSession, photo_id: UUID) -> None:
    await db.execute(delete(ListingPhoto).where(ListingPhoto.id == photo_id))


async def published_listing_agency(db: AsyncSession, slug: str) -> UUID | None:
    agency: UUID | None = (
        await db.execute(text("SELECT published_listing_agency(:s)"), {"s": slug})
    ).scalar_one()
    return agency


async def get_public_listing(db: AsyncSession, slug: str) -> PublicListingRow | None:
    """Needs the listing's agency scope set (RLS); published listings only."""
    stmt = (
        select(
            Listing.slug,
            # Never the agency's (or a self-managed workspace's) internal name.
            Agency.public_label,
            Agency.slug,
            Listing.headline,
            Listing.description,
            Listing.area_label,
            Property.postcode,
            Property.property_type,
            Property.bedrooms,
            Property.bathrooms,
            Property.furnishing,
            Listing.rent_pence,
            Listing.rent_frequency,
            Listing.deposit_pence,
            Listing.available_from,
            Listing.accepting_applications,
            Listing.id,
        )
        .join(Property, Property.id == Listing.property_id)
        .join(Agency, Agency.id == Listing.agency_id)
        .where(Listing.slug == slug, Listing.status == "published")
    )
    row = (await db.execute(stmt)).one_or_none()
    return PublicListingRow(*row) if row else None
