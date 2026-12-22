"""Inspection rows (spec 8b, section 5). Every query runs under the agency scope (row-level
security); the resolver narrows further."""

from dataclasses import dataclass
from datetime import date, datetime, time
from typing import Any
from uuid import UUID

from sqlalchemy import Select, and_, exists, func, insert, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.inspections.models import (
    Inspection,
    InspectionAcknowledgement,
    InspectionDraft,
    InspectionReport,
    InspectionUpdate,
)
from app.issues.models import Issue
from app.properties.address import property_address_expr
from app.properties.models import Property, PropertyLandlord
from app.tenancies.models import Tenancy, TenancyTenant


@dataclass(frozen=True)
class InspectionRow:
    id: UUID
    reference_no: int
    property_id: UUID
    tenancy_id: UUID | None
    purpose: str
    purpose_label: str
    status: str
    requested_by: UUID | None
    preferred_on: date | None
    request_note: str
    planned_on: date | None
    time_from: time | None
    time_to: time | None
    notice_message: str
    scheduled_by: UUID | None
    tenant_comments_enabled: bool
    completed_at: datetime | None
    closed_reason: str
    last_activity_at: datetime
    purged_at: datetime | None
    created_by: UUID
    created_at: datetime
    address: str
    tenancy_status: str | None
    property_archived: bool
    has_draft: bool
    latest_version: int | None  # the latest version the caller can see
    latest_shared: int | None
    acknowledged_latest: bool  # by the caller
    response: str | None  # the household's latest reply since the visit was last proposed
    response_at: datetime | None
    response_note: str | None


@dataclass(frozen=True)
class UpdateRow:
    id: UUID
    inspection_id: UUID
    author_user_id: UUID
    kind: str
    visibility: str
    planned_on: date | None
    time_from: time | None
    time_to: time | None
    response: str | None
    report_version: int | None
    comments_enabled: bool | None
    follow_up_id: UUID | None
    issue_reference_no: int | None
    body: str
    blanked_at: datetime | None
    created_at: datetime


def latest_version(shared_only: bool) -> Any:
    """The latest version number of the outer inspection (shared versions only for tenants).
    Aliased, so it can sit inside other queries on the same tables."""
    report = aliased(InspectionReport)
    stmt = select(func.max(report.version_no)).where(report.inspection_id == Inspection.id)
    if shared_only:
        stmt = stmt.where(report.shared_with_tenants_at.is_not(None))
    return stmt.scalar_subquery()


def last_proposed() -> Any:
    """When the visit was last proposed (scheduled or rescheduled)."""
    proposal = aliased(InspectionUpdate)
    return (
        select(func.max(proposal.created_at))
        .where(
            proposal.inspection_id == Inspection.id,
            proposal.kind.in_(("scheduled", "rescheduled")),
        )
        .scalar_subquery()
    )


def _reply(column: Any) -> Any:
    return (
        select(column)
        .where(
            InspectionUpdate.inspection_id == Inspection.id,
            InspectionUpdate.kind == "response",
            InspectionUpdate.created_at > last_proposed(),
        )
        .order_by(InspectionUpdate.created_at.desc(), InspectionUpdate.id.desc())
        .limit(1)
        .scalar_subquery()
    )


def inspection_query(user_id: UUID, tenant_view: bool) -> Select[Any]:
    """Inspections with what the lists and the detail need. `tenant_view` counts shared
    versions only (spec 6.3)."""
    latest = latest_version(tenant_view)
    acknowledged = exists().where(
        InspectionReport.inspection_id == Inspection.id,
        InspectionReport.version_no == latest,
        InspectionAcknowledgement.report_id == InspectionReport.id,
        InspectionAcknowledgement.user_id == user_id,
    )
    return (
        select(
            Inspection.id,
            Inspection.reference_no,
            Inspection.property_id,
            Inspection.tenancy_id,
            Inspection.purpose,
            Inspection.purpose_label,
            Inspection.status,
            Inspection.requested_by,
            Inspection.preferred_on,
            Inspection.request_note,
            Inspection.planned_on,
            Inspection.time_from,
            Inspection.time_to,
            Inspection.notice_message,
            Inspection.scheduled_by,
            Inspection.tenant_comments_enabled,
            Inspection.completed_at,
            Inspection.closed_reason,
            Inspection.last_activity_at,
            Inspection.purged_at,
            Inspection.created_by,
            Inspection.created_at,
            property_address_expr(),
            Tenancy.status,
            Property.archived_at.is_not(None),
            exists().where(InspectionDraft.inspection_id == Inspection.id),
            latest,
            latest_version(True),
            acknowledged,
            _reply(InspectionUpdate.response),
            _reply(InspectionUpdate.created_at),
            _reply(InspectionUpdate.body),
        )
        .join(Property, Property.id == Inspection.property_id)
        .outerjoin(Tenancy, Tenancy.id == Inspection.tenancy_id)
    )


async def get_inspection(
    db: AsyncSession, inspection_id: UUID, user_id: UUID, tenant_view: bool
) -> InspectionRow | None:
    stmt = inspection_query(user_id, tenant_view).where(Inspection.id == inspection_id)
    r = (await db.execute(stmt)).one_or_none()
    return InspectionRow(*r) if r else None


async def list_inspections(db: AsyncSession, stmt: Select[Any]) -> list[InspectionRow]:
    return [InspectionRow(*r) for r in await db.execute(stmt)]


async def insert_inspection(db: AsyncSession, values: dict[str, Any]) -> UUID:
    inspection_id: UUID = (
        await db.execute(
            insert(Inspection)
            .values(**values, last_activity_at=func.now())
            .returning(Inspection.id)
        )
    ).scalar_one()
    return inspection_id


async def set_inspection(db: AsyncSession, inspection_id: UUID, values: dict[str, Any]) -> None:
    await db.execute(
        update(Inspection)
        .where(Inspection.id == inspection_id)
        .values(**values, last_activity_at=func.now(), updated_at=func.now())
    )


async def insert_update(db: AsyncSession, values: dict[str, Any]) -> UUID:
    """The wall-clock time, so two entries written by one request keep their order."""
    update_id: UUID = (
        await db.execute(
            insert(InspectionUpdate)
            .values(**values, created_at=func.clock_timestamp())
            .returning(InspectionUpdate.id)
        )
    ).scalar_one()
    return update_id


def _update_query() -> Select[Any]:
    return select(
        InspectionUpdate.id,
        InspectionUpdate.inspection_id,
        InspectionUpdate.author_user_id,
        InspectionUpdate.kind,
        InspectionUpdate.visibility,
        InspectionUpdate.planned_on,
        InspectionUpdate.time_from,
        InspectionUpdate.time_to,
        InspectionUpdate.response,
        InspectionUpdate.report_version,
        InspectionUpdate.comments_enabled,
        InspectionUpdate.follow_up_id,
        Issue.reference_no,
        InspectionUpdate.body,
        InspectionUpdate.blanked_at,
        InspectionUpdate.created_at,
    ).outerjoin(Issue, Issue.id == InspectionUpdate.issue_id)


async def list_updates(
    db: AsyncSession,
    inspection_id: UUID,
    *,
    everyone_only: bool,
    after: tuple[datetime, UUID] | None,
    limit: int,
) -> list[UpdateRow]:
    """Oldest first, `limit` + 1 rows. Tenants' entries are filtered before pagination, so
    counts and cursors never reveal the hidden ones (spec 6.3)."""
    stmt = _update_query().where(InspectionUpdate.inspection_id == inspection_id)
    if everyone_only:
        stmt = stmt.where(InspectionUpdate.visibility == "everyone")
    if after is not None:
        at, id_ = after
        stmt = stmt.where(
            or_(
                InspectionUpdate.created_at > at,
                and_(InspectionUpdate.created_at == at, InspectionUpdate.id > id_),
            )
        )
    stmt = stmt.order_by(InspectionUpdate.created_at, InspectionUpdate.id).limit(limit + 1)
    return [UpdateRow(*r) for r in await db.execute(stmt)]


async def get_update(db: AsyncSession, update_id: UUID) -> UpdateRow:
    r = (await db.execute(_update_query().where(InspectionUpdate.id == update_id))).one()
    return UpdateRow(*r)


async def is_landlord_of(db: AsyncSession, property_id: UUID, user_id: UUID) -> bool:
    found = await db.execute(
        select(PropertyLandlord.property_id).where(
            PropertyLandlord.property_id == property_id, PropertyLandlord.user_id == user_id
        )
    )
    return found.first() is not None


async def is_tenant_of(db: AsyncSession, tenancy_id: UUID, user_id: UUID) -> bool:
    found = await db.execute(
        select(TenancyTenant.id).where(
            TenancyTenant.tenancy_id == tenancy_id, TenancyTenant.user_id == user_id
        )
    )
    return found.first() is not None


async def tenancy_property(db: AsyncSession, tenancy_id: UUID) -> UUID | None:
    found: UUID | None = (
        await db.execute(select(Tenancy.property_id).where(Tenancy.id == tenancy_id))
    ).scalar_one_or_none()
    return found


async def lock_property(db: AsyncSession, property_id: UUID) -> bool:
    """The property's archived state under a share lock (lock order: property, tenancy,
    inspection)."""
    archived = (
        await db.execute(
            select(Property.archived_at.is_not(None))
            .where(Property.id == property_id)
            .with_for_update(read=True)
        )
    ).scalar_one()
    return bool(archived)


async def lock_tenancy(db: AsyncSession, tenancy_id: UUID, *, exclusive: bool = False) -> str:
    """The tenancy's status under a lock. Exclusive when a check-in or check-out is added, so
    two at once cannot both pass the one-open check (spec D2)."""
    status: str = (
        await db.execute(
            select(Tenancy.status)
            .where(Tenancy.id == tenancy_id)
            .with_for_update(read=not exclusive)
        )
    ).scalar_one()
    return status


@dataclass(frozen=True)
class LockedInspection:
    status: str
    purged: bool
    planned_on: date | None
    tenant_comments_enabled: bool


async def lock_inspection(db: AsyncSession, inspection_id: UUID) -> LockedInspection:
    """Status, whether purged, the planned date and the comments switch, re-read with the row
    locked."""
    status, purged_at, planned_on, comments = (
        await db.execute(
            select(
                Inspection.status,
                Inspection.purged_at,
                Inspection.planned_on,
                Inspection.tenant_comments_enabled,
            )
            .where(Inspection.id == inspection_id)
            .with_for_update()
        )
    ).one()
    return LockedInspection(status, purged_at is not None, planned_on, comments)


async def open_move(db: AsyncSession, tenancy_id: UUID, purpose: str) -> bool:
    found = await db.execute(
        select(Inspection.id).where(
            Inspection.tenancy_id == tenancy_id,
            Inspection.purpose == purpose,
            Inspection.status.in_(("requested", "scheduled")),
        )
    )
    return found.first() is not None


async def last_notice_message(db: AsyncSession) -> str:
    """The message the workspace used last (prefills the scheduling form, spec D7)."""
    found: str | None = (
        await db.execute(
            select(Inspection.notice_message)
            .where(Inspection.notice_message != "", Inspection.purged_at.is_(None))
            .order_by(last_proposed().desc().nulls_last(), Inspection.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    return found or ""


@dataclass(frozen=True)
class MoveInspection:
    """The latest check-in or check-out inspection of a tenancy, for sub-project 9 (spec 8b,
    D2; spec 9, D11). Read-only."""

    id: UUID
    reference_no: int
    status: str
    planned_on: date | None
    completed_at: datetime | None
    shared_with_tenants: bool


async def latest_move_inspection(
    db: AsyncSession, tenancy_id: UUID, purpose: str
) -> MoveInspection | None:
    shared = (
        select(InspectionReport.id)
        .where(
            InspectionReport.inspection_id == Inspection.id,
            InspectionReport.shared_with_tenants_at.is_not(None),
        )
        .exists()
    )
    row = (
        await db.execute(
            select(
                Inspection.id,
                Inspection.reference_no,
                Inspection.status,
                Inspection.planned_on,
                Inspection.completed_at,
                shared,
            )
            .where(
                Inspection.tenancy_id == tenancy_id,
                Inspection.purpose == purpose,
                Inspection.purged_at.is_(None),
            )
            .order_by(Inspection.created_at.desc(), Inspection.id.desc())
            .limit(1)
        )
    ).one_or_none()
    return MoveInspection(*row) if row else None
