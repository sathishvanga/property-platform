"""Complaint rows (spec 8a, section 5). Every query runs under the agency scope (row-level
security); the resolver narrows further."""

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Select, and_, func, insert, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.complaints.models import Complaint, ComplaintUpdate
from app.properties.address import property_address_expr
from app.properties.models import Property
from app.tenancies.models import Tenancy


@dataclass(frozen=True)
class ComplaintRow:
    id: UUID
    reference_no: int
    property_id: UUID
    tenancy_id: UUID
    complainant_user_id: UUID
    recorded_by: UUID
    received_on: date
    category: str
    title: str
    description: str
    status: str
    handler_user_id: UUID | None
    response_due_on: date | None
    escalated_at: datetime | None
    outcome: str | None
    closed_at: datetime | None
    last_activity_at: datetime
    purged_at: datetime | None
    created_at: datetime
    address: str
    tenancy_status: str


@dataclass(frozen=True)
class UpdateRow:
    id: UUID
    complaint_id: UUID
    author_user_id: UUID
    kind: str
    visibility: str
    from_status: str | None
    to_status: str | None
    response_due_on: date | None
    outcome: str | None
    handler_user_id: UUID | None
    body: str
    blanked_at: datetime | None
    created_at: datetime


def complaint_query() -> Select[Any]:
    return (
        select(
            Complaint.id,
            Complaint.reference_no,
            Complaint.property_id,
            Complaint.tenancy_id,
            Complaint.complainant_user_id,
            Complaint.recorded_by,
            Complaint.received_on,
            Complaint.category,
            Complaint.title,
            Complaint.description,
            Complaint.status,
            Complaint.handler_user_id,
            Complaint.response_due_on,
            Complaint.escalated_at,
            Complaint.outcome,
            Complaint.closed_at,
            Complaint.last_activity_at,
            Complaint.purged_at,
            Complaint.created_at,
            property_address_expr(),
            Tenancy.status,
        )
        .join(Property, Property.id == Complaint.property_id)
        .join(Tenancy, Tenancy.id == Complaint.tenancy_id)
    )


async def get_complaint(db: AsyncSession, complaint_id: UUID) -> ComplaintRow | None:
    r = (await db.execute(complaint_query().where(Complaint.id == complaint_id))).one_or_none()
    return ComplaintRow(*r) if r else None


async def list_complaints(db: AsyncSession, stmt: Select[Any]) -> list[ComplaintRow]:
    return [ComplaintRow(*r) for r in await db.execute(stmt)]


async def insert_complaint(db: AsyncSession, values: dict[str, Any]) -> UUID:
    complaint_id: UUID = (
        await db.execute(
            insert(Complaint).values(**values, last_activity_at=func.now()).returning(Complaint.id)
        )
    ).scalar_one()
    return complaint_id


async def insert_update(db: AsyncSession, values: dict[str, Any]) -> UUID:
    """The wall-clock time, not the transaction's, so two updates written by one request
    (a priority and a handler change) keep their order in the timeline."""
    update_id: UUID = (
        await db.execute(
            insert(ComplaintUpdate)
            .values(**values, created_at=func.clock_timestamp())
            .returning(ComplaintUpdate.id)
        )
    ).scalar_one()
    return update_id


async def set_complaint(
    db: AsyncSession, complaint_id: UUID, values: dict[str, Any], *, bump: bool = True
) -> None:
    """`bump=False` for internal-only writes (internal notes, handler changes): they must not
    move `last_activity_at`, which the complainant and landlords can see or infer (spec D14)."""
    values = values | {"updated_at": func.now()}
    if bump:
        values["last_activity_at"] = func.now()
    await db.execute(update(Complaint).where(Complaint.id == complaint_id).values(**values))


def _update_query() -> Select[Any]:
    return select(
        ComplaintUpdate.id,
        ComplaintUpdate.complaint_id,
        ComplaintUpdate.author_user_id,
        ComplaintUpdate.kind,
        ComplaintUpdate.visibility,
        ComplaintUpdate.from_status,
        ComplaintUpdate.to_status,
        ComplaintUpdate.response_due_on,
        ComplaintUpdate.outcome,
        ComplaintUpdate.handler_user_id,
        ComplaintUpdate.body,
        ComplaintUpdate.blanked_at,
        ComplaintUpdate.created_at,
    )


async def list_updates(
    db: AsyncSession,
    complaint_id: UUID,
    *,
    shared_only: bool,
    after: tuple[datetime, UUID] | None,
    limit: int,
) -> list[UpdateRow]:
    """Oldest first, `limit` + 1 rows. Internal rows are filtered out in the query for the
    complainant, so counts and cursors never reveal them (spec 7.2)."""
    stmt = _update_query().where(ComplaintUpdate.complaint_id == complaint_id)
    if shared_only:
        stmt = stmt.where(ComplaintUpdate.visibility == "shared")
    if after is not None:
        at, id_ = after
        stmt = stmt.where(
            or_(
                ComplaintUpdate.created_at > at,
                and_(ComplaintUpdate.created_at == at, ComplaintUpdate.id > id_),
            )
        )
    stmt = stmt.order_by(ComplaintUpdate.created_at, ComplaintUpdate.id).limit(limit + 1)
    return [UpdateRow(*r) for r in await db.execute(stmt)]


async def get_update(db: AsyncSession, complaint_id: UUID, update_id: UUID) -> UpdateRow | None:
    r = (
        await db.execute(
            _update_query().where(
                ComplaintUpdate.complaint_id == complaint_id, ComplaintUpdate.id == update_id
            )
        )
    ).one_or_none()
    return UpdateRow(*r) if r else None


async def submitted_update_id(db: AsyncSession, complaint_id: UUID) -> UUID | None:
    found: UUID | None = (
        await db.execute(
            select(ComplaintUpdate.id).where(
                ComplaintUpdate.complaint_id == complaint_id, ComplaintUpdate.kind == "submitted"
            )
        )
    ).scalar_one_or_none()
    return found


async def internal_update_ids(db: AsyncSession, complaint_id: UUID) -> set[UUID]:
    rows = await db.execute(
        select(ComplaintUpdate.id).where(
            ComplaintUpdate.complaint_id == complaint_id, ComplaintUpdate.visibility == "internal"
        )
    )
    return set(rows.scalars())


async def lock_complaint(db: AsyncSession, complaint_id: UUID) -> str:
    status: str = (
        await db.execute(
            select(Complaint.status).where(Complaint.id == complaint_id).with_for_update()
        )
    ).scalar_one()
    return status
