"""Issue rows (spec 8a, section 5). Every query runs under the agency scope (row-level
security); the resolver narrows further."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Select, and_, func, insert, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.issues.models import Issue, IssueUpdate
from app.properties.address import property_address_expr
from app.properties.models import Property
from app.tenancies.models import Tenancy, TenancyTenant


@dataclass(frozen=True)
class IssueRow:
    id: UUID
    reference_no: int
    property_id: UUID
    tenancy_id: UUID | None
    category: str
    title: str
    description: str
    status: str
    priority: str
    handler_user_id: UUID | None
    reported_by: UUID
    first_response_at: datetime | None
    resolved_at: datetime | None
    last_activity_at: datetime
    purged_at: datetime | None
    created_at: datetime
    address: str
    tenancy_status: str | None
    property_archived: bool


@dataclass(frozen=True)
class UpdateRow:
    id: UUID
    issue_id: UUID
    author_user_id: UUID
    kind: str
    from_status: str | None
    to_status: str | None
    priority: str | None
    handler_user_id: UUID | None
    body: str
    blanked_at: datetime | None
    created_at: datetime


def issue_query() -> Select[Any]:
    return (
        select(
            Issue.id,
            Issue.reference_no,
            Issue.property_id,
            Issue.tenancy_id,
            Issue.category,
            Issue.title,
            Issue.description,
            Issue.status,
            Issue.priority,
            Issue.handler_user_id,
            Issue.reported_by,
            Issue.first_response_at,
            Issue.resolved_at,
            Issue.last_activity_at,
            Issue.purged_at,
            Issue.created_at,
            property_address_expr(),
            Tenancy.status,
            Property.archived_at.is_not(None),
        )
        .join(Property, Property.id == Issue.property_id)
        .outerjoin(Tenancy, Tenancy.id == Issue.tenancy_id)
    )


async def get_issue(db: AsyncSession, issue_id: UUID) -> IssueRow | None:
    r = (await db.execute(issue_query().where(Issue.id == issue_id))).one_or_none()
    return IssueRow(*r) if r else None


async def list_issues(db: AsyncSession, stmt: Select[Any]) -> list[IssueRow]:
    return [IssueRow(*r) for r in await db.execute(stmt)]


async def insert_issue(db: AsyncSession, values: dict[str, Any]) -> UUID:
    issue_id: UUID = (
        await db.execute(
            insert(Issue).values(**values, last_activity_at=func.now()).returning(Issue.id)
        )
    ).scalar_one()
    return issue_id


async def insert_update(db: AsyncSession, values: dict[str, Any]) -> UUID:
    """The wall-clock time, not the transaction's, so two updates written by one request
    (a priority and a handler change) keep their order in the timeline."""
    update_id: UUID = (
        await db.execute(
            insert(IssueUpdate)
            .values(**values, created_at=func.clock_timestamp())
            .returning(IssueUpdate.id)
        )
    ).scalar_one()
    return update_id


async def set_issue(db: AsyncSession, issue_id: UUID, values: dict[str, Any]) -> None:
    await db.execute(
        update(Issue)
        .where(Issue.id == issue_id)
        .values(**values, last_activity_at=func.now(), updated_at=func.now())
    )


def _update_query() -> Select[Any]:
    return select(
        IssueUpdate.id,
        IssueUpdate.issue_id,
        IssueUpdate.author_user_id,
        IssueUpdate.kind,
        IssueUpdate.from_status,
        IssueUpdate.to_status,
        IssueUpdate.priority,
        IssueUpdate.handler_user_id,
        IssueUpdate.body,
        IssueUpdate.blanked_at,
        IssueUpdate.created_at,
    )


async def list_updates(
    db: AsyncSession, issue_id: UUID, *, after: tuple[datetime, UUID] | None, limit: int
) -> list[UpdateRow]:
    """Oldest first, `limit` + 1 rows (the extra one says there is more)."""
    stmt = _update_query().where(IssueUpdate.issue_id == issue_id)
    if after is not None:
        at, id_ = after
        stmt = stmt.where(
            or_(
                IssueUpdate.created_at > at,
                and_(IssueUpdate.created_at == at, IssueUpdate.id > id_),
            )
        )
    stmt = stmt.order_by(IssueUpdate.created_at, IssueUpdate.id).limit(limit + 1)
    return [UpdateRow(*r) for r in await db.execute(stmt)]


async def get_update(db: AsyncSession, issue_id: UUID, update_id: UUID) -> UpdateRow | None:
    r = (
        await db.execute(
            _update_query().where(IssueUpdate.issue_id == issue_id, IssueUpdate.id == update_id)
        )
    ).one_or_none()
    return UpdateRow(*r) if r else None


async def reported_update_id(db: AsyncSession, issue_id: UUID) -> UUID | None:
    found: UUID | None = (
        await db.execute(
            select(IssueUpdate.id).where(
                IssueUpdate.issue_id == issue_id, IssueUpdate.kind == "reported"
            )
        )
    ).scalar_one_or_none()
    return found


async def is_tenant_of(db: AsyncSession, tenancy_id: UUID, user_id: UUID) -> bool:
    found = (
        await db.execute(
            select(TenancyTenant.id).where(
                TenancyTenant.tenancy_id == tenancy_id, TenancyTenant.user_id == user_id
            )
        )
    ).first()
    return found is not None


async def tenancy_property(db: AsyncSession, tenancy_id: UUID) -> UUID | None:
    found: UUID | None = (
        await db.execute(select(Tenancy.property_id).where(Tenancy.id == tenancy_id))
    ).scalar_one_or_none()
    return found


async def lock_property(db: AsyncSession, property_id: UUID) -> bool:
    """The property's archived state, under a share lock (lock order: property, tenancy,
    issue)."""
    archived = (
        await db.execute(
            select(Property.archived_at.is_not(None))
            .where(Property.id == property_id)
            .with_for_update(read=True)
        )
    ).scalar_one()
    return bool(archived)


async def lock_tenancy(db: AsyncSession, tenancy_id: UUID) -> str:
    """The tenancy's status, under a share lock, so an ending seen meanwhile is respected."""
    status: str = (
        await db.execute(
            select(Tenancy.status).where(Tenancy.id == tenancy_id).with_for_update(read=True)
        )
    ).scalar_one()
    return status


async def lock_issue(db: AsyncSession, issue_id: UUID) -> tuple[str, bool]:
    """The issue's current status and whether it has been purged, with the row locked for the
    change."""
    status, purged_at = (
        await db.execute(
            select(Issue.status, Issue.purged_at).where(Issue.id == issue_id).with_for_update()
        )
    ).one()
    return status, purged_at is not None
