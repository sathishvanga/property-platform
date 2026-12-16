from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    DateTime,
    Integer,
    Select,
    and_,
    case,
    exists,
    func,
    insert,
    literal,
    literal_column,
    select,
    tuple_,
    update,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.access.models import User
from app.core.display import ERASED_PERSON
from app.listings.models import Listing
from app.properties.address import property_address_expr
from app.properties.models import Property, PropertyLandlord
from app.viewings.models import OPEN_VIEWING_STATUSES, Viewing

# List order (spec 4.2): requests awaiting a time, oldest first; then booked viewings by start
# time; then ended viewings, newest first. Ended rows sort on a mirrored timestamp so that one
# ascending (group, timestamp, id) key covers all three and pages with a single cursor.
SORT_GROUP = case((Viewing.status == "requested", 0), (Viewing.status == "scheduled", 1), else_=2)
_MIRROR = literal_column("timestamptz '2400-01-01 00:00:00+00'", DateTime(timezone=True))
_EPOCH = literal_column("timestamptz '2000-01-01 00:00:00+00'", DateTime(timezone=True))
SORT_AT = case(
    (Viewing.status == "requested", Viewing.created_at),
    (Viewing.status == "scheduled", Viewing.starts_at),
    else_=_MIRROR - (Viewing.created_at - _EPOCH),
)


@dataclass(frozen=True)
class ViewingRow:
    id: UUID
    agency_id: UUID
    listing_id: UUID
    property_id: UUID
    requester_user_id: UUID
    status: str
    preferred_times: list[dict[str, Any]]
    message: str | None
    starts_at: datetime | None
    duration_minutes: int | None
    arrival_instructions: str | None
    applicant_confirmed_at: datetime | None
    outcome_at: datetime | None
    staff_note: str | None
    cancel_reason: str | None
    cancelled_at: datetime | None
    erased_at: datetime | None
    created_at: datetime
    updated_at: datetime
    headline: str
    area_label: str
    property_address: str
    requester_name: str
    requester_email: str
    requester_phone: str | None
    requester_erased: bool


@dataclass(frozen=True)
class ViewingListRow:
    id: UUID
    listing_id: UUID
    property_id: UUID
    requester_user_id: UUID
    headline: str
    area_label: str
    property_address: str
    requester_name: str
    status: str
    starts_at: datetime | None
    duration_minutes: int | None
    arrival_instructions: str | None
    applicant_confirmed_at: datetime | None
    cancel_reason: str | None
    created_at: datetime
    viewer_is_landlord: bool
    sort_group: int
    sort_at: datetime


def _requester_name() -> Any:
    return case((User.erased_at.is_not(None), literal(ERASED_PERSON)), else_=User.full_name)


async def get_viewing(db: AsyncSession, viewing_id: UUID) -> ViewingRow | None:
    """One viewing with its listing, address and requester (needs the agency scope)."""
    stmt = (
        select(
            Viewing.id,
            Viewing.agency_id,
            Viewing.listing_id,
            Viewing.property_id,
            Viewing.requester_user_id,
            Viewing.status,
            Viewing.preferred_times,
            Viewing.message,
            Viewing.starts_at,
            Viewing.duration_minutes,
            Viewing.arrival_instructions,
            Viewing.applicant_confirmed_at,
            Viewing.outcome_at,
            Viewing.staff_note,
            Viewing.cancel_reason,
            Viewing.cancelled_at,
            Viewing.erased_at,
            Viewing.created_at,
            Viewing.updated_at,
            Listing.headline,
            Listing.area_label,
            property_address_expr(),
            User.full_name,
            User.email,
            User.phone,
            User.erased_at.is_not(None),
        )
        .join(Listing, Listing.id == Viewing.listing_id)
        .join(Property, Property.id == Viewing.property_id)
        .join(User, User.id == Viewing.requester_user_id)
        .where(Viewing.id == viewing_id)
    )
    row = (await db.execute(stmt)).one_or_none()
    return ViewingRow(*row) if row else None


async def has_open_viewing(db: AsyncSession, listing_id: UUID, user_id: UUID) -> bool:
    stmt = select(
        exists().where(
            Viewing.listing_id == listing_id,
            Viewing.requester_user_id == user_id,
            Viewing.status.in_(OPEN_VIEWING_STATUSES),
        )
    )
    return bool((await db.execute(stmt)).scalar_one())


async def set_user_phone(db: AsyncSession, user_id: UUID, phone: str) -> None:
    """The phone given with a request is saved to the account (spec D10); erasure blanks it."""
    stmt = update(User).where(User.id == user_id, User.phone.is_distinct_from(phone))
    await db.execute(stmt.values(phone=phone))


async def insert_viewing(db: AsyncSession, values: dict[str, Any]) -> UUID:
    viewing_id: UUID = (
        await db.execute(insert(Viewing).values(**values).returning(Viewing.id))
    ).scalar_one()
    return viewing_id


async def list_viewings(
    db: AsyncSession,
    *,
    visible: Select[tuple[UUID]] | None,
    viewer_id: UUID,
    listing_id: UUID | None,
    property_id: UUID | None,
    status: str | None,
    outcome_needed: bool,
    limit: int,
    after: tuple[int, datetime, UUID] | None,
) -> list[ViewingListRow]:
    viewer_is_landlord = exists().where(
        PropertyLandlord.property_id == Viewing.property_id,
        PropertyLandlord.user_id == viewer_id,
    )
    stmt = (
        select(
            Viewing.id,
            Viewing.listing_id,
            Viewing.property_id,
            Viewing.requester_user_id,
            Listing.headline,
            Listing.area_label,
            property_address_expr(),
            _requester_name(),
            Viewing.status,
            Viewing.starts_at,
            Viewing.duration_minutes,
            Viewing.arrival_instructions,
            Viewing.applicant_confirmed_at,
            Viewing.cancel_reason,
            Viewing.created_at,
            viewer_is_landlord,
            SORT_GROUP,
            SORT_AT,
        )
        .join(Listing, Listing.id == Viewing.listing_id)
        .join(Property, Property.id == Viewing.property_id)
        .join(User, User.id == Viewing.requester_user_id)
        .order_by(SORT_GROUP, SORT_AT, Viewing.id)
        .limit(limit)
    )
    if visible is not None:
        stmt = stmt.where(Viewing.id.in_(visible))
    if listing_id is not None:
        stmt = stmt.where(Viewing.listing_id == listing_id)
    if property_id is not None:
        stmt = stmt.where(Viewing.property_id == property_id)
    if status is not None:
        stmt = stmt.where(Viewing.status == status)
    if outcome_needed:
        stmt = stmt.where(Viewing.status == "scheduled", Viewing.starts_at <= func.now())
    if after:
        stmt = stmt.where(
            tuple_(SORT_GROUP, SORT_AT, Viewing.id)
            > tuple_(
                literal(after[0], Integer),
                literal(after[1], DateTime(timezone=True)),
                literal(after[2]),
            )
        )
    return [ViewingListRow(*r) for r in await db.execute(stmt)]


async def summary(db: AsyncSession) -> tuple[int, int]:
    """(requests awaiting a time, booked viewings whose time has passed) in the scoped agency."""
    stmt = select(
        func.count().filter(Viewing.status == "requested"),
        func.count().filter(and_(Viewing.status == "scheduled", Viewing.starts_at <= func.now())),
    )
    awaiting, outcome_needed = (await db.execute(stmt)).one()
    return int(awaiting), int(outcome_needed)


@dataclass(frozen=True)
class LatestViewing:
    starts_at: datetime | None
    status: str
    staff_note: str | None


async def latest_for_application(
    db: AsyncSession, *, listing_id: UUID, user_id: UUID
) -> LatestViewing | None:
    """The person's latest viewing of the listing that was not cancelled (viewings spec D6:
    derived at read time, so it works whether they applied before or after viewing)."""
    stmt = (
        select(Viewing.starts_at, Viewing.status, Viewing.staff_note)
        .where(
            Viewing.listing_id == listing_id,
            Viewing.requester_user_id == user_id,
            Viewing.status != "cancelled",
        )
        .order_by(Viewing.created_at.desc(), Viewing.id.desc())
        .limit(1)
    )
    row = (await db.execute(stmt)).one_or_none()
    return LatestViewing(*row) if row else None


def _unchanged(seen: ViewingRow) -> Any:
    """The row is still as the caller read it: same status and no write since. Every write sets
    updated_at, so of two concurrent actions on one viewing exactly one matches."""
    return and_(
        Viewing.id == seen.id,
        Viewing.status == seen.status,
        Viewing.updated_at == seen.updated_at,
    )


async def _apply(db: AsyncSession, seen: ViewingRow, values: dict[str, Any]) -> bool:
    stmt = (
        update(Viewing)
        .where(_unchanged(seen))
        .values(**values, updated_at=func.now())
        .returning(Viewing.id)
    )
    return (await db.execute(stmt)).first() is not None


async def book(
    db: AsyncSession,
    seen: ViewingRow,
    *,
    starts_at: datetime,
    duration_minutes: int,
    arrival_instructions: str | None,
    by: UUID,
) -> bool:
    """Book or move the time; clears the requester's confirmation (spec D3)."""
    return await _apply(
        db,
        seen,
        {
            "status": "scheduled",
            "starts_at": starts_at,
            "duration_minutes": duration_minutes,
            "arrival_instructions": arrival_instructions,
            "scheduled_by": by,
            "scheduled_at": func.now(),
            "applicant_confirmed_at": None,
        },
    )


async def confirm(db: AsyncSession, seen: ViewingRow) -> bool:
    return await _apply(db, seen, {"applicant_confirmed_at": func.now()})


async def cancel(
    db: AsyncSession, seen: ViewingRow, *, reason: str, by: UUID, note: str | None
) -> bool:
    values: dict[str, Any] = {
        "status": "cancelled",
        "cancelled_by": by,
        "cancelled_at": func.now(),
        "cancel_reason": reason,
    }
    if note is not None:
        values["staff_note"] = note
    return await _apply(db, seen, values)


async def record_outcome(
    db: AsyncSession, seen: ViewingRow, *, outcome: str, by: UUID, note: str | None
) -> bool:
    """`outcome_at` is set when the outcome is first recorded and kept by a correction, so a
    correction does not restart the retention clock (app/people/retention.py)."""
    values: dict[str, Any] = {"status": outcome, "outcome_by": by}
    if seen.outcome_at is None:
        values["outcome_at"] = func.now()
    if note is not None:
        values["staff_note"] = note
    return await _apply(db, seen, values)
