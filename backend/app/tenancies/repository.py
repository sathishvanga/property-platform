from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Select,
    and_,
    delete,
    exists,
    func,
    insert,
    literal,
    or_,
    select,
    tuple_,
    update,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.access.models import Membership, User
from app.listings.models import Listing, ListingPhoto
from app.properties.address import property_address_expr
from app.properties.models import Property
from app.properties.repository import lead_tenant_name_expr
from app.tenancies.models import Tenancy, TenancyTenant, last_day


@dataclass(frozen=True)
class TenancyRow:
    id: UUID
    agency_id: UUID
    property_id: UUID
    application_id: UUID | None
    status: str
    start_date: date
    end_date: date | None
    rent_pence: int
    rent_frequency: str
    notice_period_days: int
    ended_on: date | None
    end_reason: str | None
    created_at: datetime
    cancelled_at: datetime | None
    renews_tenancy_id: UUID | None
    archived_at: datetime | None


_TENANCY_COLUMNS = (
    Tenancy.id,
    Tenancy.agency_id,
    Tenancy.property_id,
    Tenancy.application_id,
    Tenancy.status,
    Tenancy.start_date,
    Tenancy.end_date,
    Tenancy.rent_pence,
    Tenancy.rent_frequency,
    Tenancy.notice_period_days,
    Tenancy.ended_on,
    Tenancy.end_reason,
    Tenancy.created_at,
    Tenancy.cancelled_at,
    Tenancy.renews_tenancy_id,
    Tenancy.archived_at,
)


@dataclass(frozen=True)
class TenantRow:
    id: UUID
    user_id: UUID | None
    invite_full_name: str | None
    invite_email: str | None
    is_lead: bool
    user_full_name: str | None
    user_email: str | None
    erased: bool


@dataclass(frozen=True)
class TenancyListRow:
    id: UUID
    property_id: UUID
    property_address: str
    status: str
    start_date: date
    end_date: date | None
    rent_pence: int
    rent_frequency: str
    lead_tenant_name: str | None
    created_at: datetime
    ended_on: date | None
    archived: bool


@dataclass(frozen=True)
class ClosedListing:
    id: UUID
    slug: str
    was_published: bool
    ready_photo_ids: list[UUID]


async def get_tenancy(
    db: AsyncSession, tenancy_id: UUID, *, for_update: bool = False
) -> TenancyRow | None:
    stmt = select(*_TENANCY_COLUMNS).where(Tenancy.id == tenancy_id)
    if for_update:
        stmt = stmt.with_for_update(of=Tenancy)
    row = (await db.execute(stmt)).one_or_none()
    return TenancyRow(*row) if row else None


async def insert_tenancy(db: AsyncSession, *, agency_id: UUID, values: dict[str, Any]) -> UUID:
    tenancy_id: UUID = (
        await db.execute(
            insert(Tenancy).values(agency_id=agency_id, **values).returning(Tenancy.id)
        )
    ).scalar_one()
    return tenancy_id


async def update_tenancy(db: AsyncSession, tenancy_id: UUID, values: dict[str, Any]) -> None:
    await db.execute(
        update(Tenancy).where(Tenancy.id == tenancy_id).values(**values, updated_at=func.now())
    )


async def list_tenants(db: AsyncSession, tenancy_id: UUID) -> list[TenantRow]:
    stmt = (
        select(
            TenancyTenant.id,
            TenancyTenant.user_id,
            TenancyTenant.invite_full_name,
            TenancyTenant.invite_email,
            TenancyTenant.is_lead,
            User.full_name,
            User.email,
            # Erased: the linked user was erased, or erasure blanked this invite row.
            or_(
                func.coalesce(User.erased_at.is_not(None), False),
                and_(TenancyTenant.user_id.is_(None), TenancyTenant.invite_email == ""),
            ),
        )
        .outerjoin(User, User.id == TenancyTenant.user_id)
        .where(TenancyTenant.tenancy_id == tenancy_id)
        .order_by(TenancyTenant.is_lead.desc(), TenancyTenant.created_at, TenancyTenant.id)
    )
    return [TenantRow(*r) for r in await db.execute(stmt)]


async def insert_tenant(
    db: AsyncSession,
    *,
    agency_id: UUID,
    tenancy_id: UUID,
    user_id: UUID | None,
    invite_full_name: str | None,
    invite_email: str | None,
    is_lead: bool,
) -> None:
    await db.execute(
        insert(TenancyTenant).values(
            agency_id=agency_id,
            tenancy_id=tenancy_id,
            user_id=user_id,
            invite_full_name=invite_full_name,
            invite_email=invite_email.lower() if invite_email else None,
            is_lead=is_lead,
        )
    )


async def delete_tenancy(db: AsyncSession, tenancy_id: UUID) -> None:
    """Draft tenancies only (a database trigger refuses any other status)."""
    await db.execute(delete(Tenancy).where(Tenancy.id == tenancy_id))


async def delete_tenants(db: AsyncSession, tenancy_id: UUID) -> None:
    await db.execute(delete(TenancyTenant).where(TenancyTenant.tenancy_id == tenancy_id))


async def delete_tenant(db: AsyncSession, tenant_id: UUID) -> None:
    await db.execute(delete(TenancyTenant).where(TenancyTenant.id == tenant_id))


async def set_lead(db: AsyncSession, tenancy_id: UUID, tenant_id: UUID) -> None:
    # Two statements: the one-lead unique index is checked row by row.
    await db.execute(
        update(TenancyTenant)
        .where(TenancyTenant.tenancy_id == tenancy_id, TenancyTenant.is_lead)
        .values(is_lead=False)
    )
    await db.execute(
        update(TenancyTenant).where(TenancyTenant.id == tenant_id).values(is_lead=True)
    )


async def link_invite(db: AsyncSession, tenant_id: UUID, user_id: UUID) -> None:
    """Turn an invite row into a user row (invite fields cleared)."""
    await db.execute(
        update(TenancyTenant)
        .where(TenancyTenant.id == tenant_id)
        .values(user_id=user_id, invite_full_name=None, invite_email=None)
    )


async def agency_member_ids(db: AsyncSession, agency_id: UUID, user_ids: list[UUID]) -> set[UUID]:
    """Which of these users hold a non-removed membership (any role) in the agency."""
    if not user_ids:
        return set()
    stmt = select(Membership.user_id).where(
        Membership.agency_id == agency_id,
        Membership.user_id.in_(user_ids),
        Membership.status != "removed",
    )
    return set((await db.execute(stmt)).scalars())


async def erased_user_ids(db: AsyncSession, user_ids: list[UUID]) -> set[UUID]:
    if not user_ids:
        return set()
    stmt = select(User.id).where(User.id.in_(user_ids), User.erased_at.is_not(None))
    return set((await db.execute(stmt)).scalars())


async def active_overlap_exists(
    db: AsyncSession,
    *,
    property_id: UUID,
    start: date,
    end: date | None,
    exclude_id: UUID,
    renewed_id: UUID | None = None,
) -> bool:
    """Same rule as the `tenancies_no_overlap` constraint (inclusive ranges, NULL end = open).
    `end` is the last day of the tenancy being checked; `renewed_id` (spec 9, D3) is the
    tenancy a renewal ends, left out here."""
    conditions = [
        Tenancy.property_id == property_id,
        Tenancy.status == "active",
        Tenancy.id.not_in([i for i in (exclude_id, renewed_id) if i is not None]),
        or_(last_day().is_(None), last_day() >= start),
    ]
    if end is not None:
        conditions.append(Tenancy.start_date <= end)
    return bool((await db.execute(select(exists().where(*conditions)))).scalar_one())


async def mark_active(db: AsyncSession, tenancy_id: UUID, actor: UUID) -> None:
    await update_tenancy(
        db, tenancy_id, {"status": "active", "activated_at": func.now(), "activated_by": actor}
    )


async def mark_ended(db: AsyncSession, tenancy_id: UUID, ended_on: date, reason: str) -> None:
    await update_tenancy(
        db, tenancy_id, {"status": "ended", "ended_on": ended_on, "end_reason": reason}
    )


async def set_scheduled_end(
    db: AsyncSession, tenancy_id: UUID, ended_on: date | None, reason: str | None
) -> None:
    """An active tenancy's scheduled last day and reason; None, None cancels it."""
    await update_tenancy(db, tenancy_id, {"ended_on": ended_on, "end_reason": reason})


async def mark_cancelled(db: AsyncSession, tenancy_id: UUID, actor: UUID) -> None:
    await update_tenancy(
        db, tenancy_id, {"status": "cancelled", "cancelled_at": func.now(), "cancelled_by": actor}
    )


async def mark_archived(db: AsyncSession, tenancy_id: UUID, actor: UUID | None) -> None:
    await update_tenancy(db, tenancy_id, {"archived_at": func.now(), "archived_by": actor})


async def has_other_current_tenancy(
    db: AsyncSession, *, user_id: UUID, exclude_tenancy_id: UUID
) -> bool:
    """Another tenancy of the person that keeps their access (spec 9, D12): a draft (a pending
    renewal needs it), active, or ended and not archived."""
    stmt = select(
        exists().where(
            TenancyTenant.user_id == user_id,
            TenancyTenant.tenancy_id == Tenancy.id,
            Tenancy.id != exclude_tenancy_id,
            or_(
                Tenancy.status.in_(("draft", "active")),
                and_(Tenancy.status == "ended", Tenancy.archived_at.is_(None)),
            ),
        )
    )
    return bool((await db.execute(stmt)).scalar_one())


async def renewal_of(db: AsyncSession, tenancy_id: UUID) -> tuple[UUID, str] | None:
    """The tenancy renewing this one (not cancelled) and its status, if any."""
    row = (
        await db.execute(
            select(Tenancy.id, Tenancy.status).where(
                Tenancy.renews_tenancy_id == tenancy_id, Tenancy.status != "cancelled"
            )
        )
    ).one_or_none()
    return (row[0], row[1]) if row else None


async def has_other_active_tenancy(
    db: AsyncSession, *, user_id: UUID, exclude_tenancy_id: UUID
) -> bool:
    stmt = select(
        exists().where(
            TenancyTenant.user_id == user_id,
            TenancyTenant.tenancy_id == Tenancy.id,
            Tenancy.status == "active",
            Tenancy.id != exclude_tenancy_id,
        )
    )
    return bool((await db.execute(stmt)).scalar_one())


async def close_open_listings(db: AsyncSession, property_id: UUID) -> list[ClosedListing]:
    """Close the property's draft or published listing (at most one by index)."""
    open_rows = (
        await db.execute(
            select(Listing.id, Listing.slug, Listing.status)
            .where(Listing.property_id == property_id, Listing.status != "closed")
            .with_for_update(of=Listing)
        )
    ).all()
    closed: list[ClosedListing] = []
    for listing_id, slug, status in open_rows:
        await db.execute(
            update(Listing)
            .where(Listing.id == listing_id)
            .values(
                status="closed",
                closed_at=func.now(),
                accepting_applications=False,
                updated_at=func.now(),
            )
        )
        photo_ids = list(
            (
                await db.execute(
                    select(ListingPhoto.id).where(
                        ListingPhoto.listing_id == listing_id, ListingPhoto.status == "ready"
                    )
                )
            ).scalars()
        )
        closed.append(ClosedListing(listing_id, slug, status == "published", photo_ids))
    return closed


async def list_tenancies(
    db: AsyncSession,
    *,
    visible: Select[tuple[UUID]] | None,
    property_id: UUID | None,
    status: str | None,
    limit: int,
    after: tuple[datetime, UUID] | None,
    archived: bool | None = None,
) -> list[TenancyListRow]:
    stmt = (
        select(
            Tenancy.id,
            Tenancy.property_id,
            property_address_expr(),
            Tenancy.status,
            Tenancy.start_date,
            Tenancy.end_date,
            Tenancy.rent_pence,
            Tenancy.rent_frequency,
            lead_tenant_name_expr(Tenancy.id),
            Tenancy.created_at,
            Tenancy.ended_on,
            Tenancy.archived_at.is_not(None),
        )
        .join(Property, Property.id == Tenancy.property_id)
        .order_by(Tenancy.created_at.desc(), Tenancy.id.desc())
        .limit(limit)
    )
    if visible is not None:
        stmt = stmt.where(Tenancy.id.in_(visible))
    if property_id is not None:
        stmt = stmt.where(Tenancy.property_id == property_id)
    if status is not None:
        stmt = stmt.where(Tenancy.status == status)
    if archived is not None:
        stmt = stmt.where(
            Tenancy.archived_at.is_not(None) if archived else Tenancy.archived_at.is_(None)
        )
    if after:
        stmt = stmt.where(
            tuple_(Tenancy.created_at, Tenancy.id) < tuple_(literal(after[0]), literal(after[1]))
        )
    return [TenancyListRow(*r) for r in await db.execute(stmt)]
