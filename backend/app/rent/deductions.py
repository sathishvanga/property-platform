"""Deductions (spec 6c, 6.2): management fees, repairs and other amounts set against a
property's rent on landlord statements. Recorded and reversed by the managing side; never
edited; reversed once with a reason. A request key makes a double submit harmless. Audit rows
hold the property id, the category and the amount, never the description or the reason."""

from dataclasses import dataclass
from datetime import date, datetime
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.access.resources import require_resource
from app.access.service import audit
from app.auth.deps import Ctx
from app.cases.retention import years_after
from app.core.errors import Conflict, NotFound
from app.rent import repository as repo
from app.rent.models import (
    DEDUCTION_CATEGORIES,
    MAX_DEDUCTION_AGE_YEARS,
    MAX_DESCRIPTION,
    MAX_NOTE,
    RentDeduction,
)
from app.rent.schemas import DeductionIn, DeductionOut, ReverseIn
from app.rent.service import (
    CHOOSE_DATE,
    DATE_TOO_EARLY,
    GIVE_REASON,
    NOTE_LENGTH,
    _amount,
    _no_control_characters,
    _request_key,
)
from app.viewings.rules import invalid, london_today

TARGET = "rent_deduction"
CHOOSE_CATEGORY = "Choose what the deduction is for"
FUTURE = "A deduction cannot be dated in the future"
DESCRIBE = "Describe the deduction"
DESCRIPTION_LENGTH = "Enter up to 200 characters"
TWICE = "This deduction has already been recorded"
ALREADY_REVERSED = "This deduction is already reversed"
PURGED = "This deduction was removed under the retention policy"
NOT_FOUND = "deduction not found"
CATEGORY_LABELS = {"management_fee": "Management fee", "repair": "Repair", "other": "Other"}


@dataclass(frozen=True)
class DeductionRow:
    id: UUID
    property_id: UUID
    dated_on: date
    category: str
    description: str
    amount_pence: int
    created_by: UUID
    created_at: datetime
    reversed_at: datetime | None
    reversed_by: UUID | None
    reversal_reason: str
    purged_at: datetime | None


_COLUMNS = (
    RentDeduction.id,
    RentDeduction.property_id,
    RentDeduction.dated_on,
    RentDeduction.category,
    RentDeduction.description,
    RentDeduction.amount_pence,
    RentDeduction.created_by,
    RentDeduction.created_at,
    RentDeduction.reversed_at,
    RentDeduction.reversed_by,
    RentDeduction.reversal_reason,
    RentDeduction.purged_at,
)


async def get_row(
    db: AsyncSession, deduction_id: UUID, *, for_update: bool = False
) -> DeductionRow | None:
    stmt = select(*_COLUMNS).where(RentDeduction.id == deduction_id)
    if for_update:
        stmt = stmt.with_for_update()
    row = (await db.execute(stmt)).one_or_none()
    return DeductionRow(*row) if row else None


async def rows_for(
    db: AsyncSession, property_ids: list[UUID], start: date, end: date, *, limit: int | None = None
) -> list[DeductionRow]:
    """The deductions of these properties dated in the period, reversed ones included, oldest
    first (at most `limit` of them when given)."""
    if not property_ids:
        return []
    stmt = (
        select(*_COLUMNS)
        .where(
            RentDeduction.property_id.in_(property_ids),
            RentDeduction.dated_on >= start,
            RentDeduction.dated_on <= end,
        )
        .order_by(RentDeduction.dated_on, RentDeduction.created_at, RentDeduction.id)
    )
    if limit is not None:
        stmt = stmt.limit(limit)
    return [DeductionRow(*r) for r in await db.execute(stmt)]


async def _audit(ctx: Ctx, action: str, row_id: UUID, **metadata: object) -> None:
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action=action,
        outcome="allowed",
        target_type=TARGET,
        target_id=str(row_id),
        metadata=dict(metadata),
    )


def _check(body: DeductionIn, today: date) -> tuple[date, int, str]:
    if body.category not in DEDUCTION_CATEGORIES:
        raise invalid("category", CHOOSE_CATEGORY, body.category)
    amount = _amount("amount_pence", body.amount_pence)
    dated = body.dated_on
    if dated is None:
        raise invalid("dated_on", CHOOSE_DATE, None)
    if dated > today:
        raise invalid("dated_on", FUTURE, dated.isoformat())
    earliest = years_after(today, -MAX_DEDUCTION_AGE_YEARS)
    if dated < earliest:
        raise invalid(
            "dated_on", DATE_TOO_EARLY.format(f"{earliest.day} {earliest:%b %Y}"), dated.isoformat()
        )
    description = body.description.strip()
    if not description:
        raise invalid("description", DESCRIBE, None)
    if len(description) > MAX_DESCRIPTION:
        raise invalid("description", DESCRIPTION_LENGTH, None)
    _no_control_characters("description", description)
    return dated, amount, description


async def record(ctx: Ctx, property_id: UUID, body: DeductionIn) -> UUID:
    await require_resource(ctx, "property", property_id)
    key = _request_key(body.request_key)
    dated, amount, description = _check(body, london_today())
    await repo.lock_property(ctx.db, property_id)
    # A second insert with the same key (a double click or a retry) inserts nothing.
    inserted = await ctx.db.execute(
        pg_insert(RentDeduction)
        .values(
            agency_id=ctx.agency_id,
            property_id=property_id,
            dated_on=dated,
            category=body.category,
            description=description,
            amount_pence=amount,
            request_key=key,
            created_by=ctx.user_id,
        )
        .on_conflict_do_nothing(index_elements=["property_id", "request_key"])
        .returning(RentDeduction.id)
    )
    deduction_id = inserted.scalar_one_or_none()
    if deduction_id is None:
        raise Conflict(TWICE)
    await _audit(
        ctx,
        "rent.deduction",
        deduction_id,
        property_id=str(property_id),
        category=body.category,
        amount_pence=amount,
    )
    return deduction_id


async def _visible(ctx: Ctx, deduction_id: UUID) -> DeductionRow:
    """The deduction when the caller can see its property; 404 otherwise."""
    row = await get_row(ctx.db, deduction_id)
    if row is None:
        raise NotFound(NOT_FOUND)
    try:
        await require_resource(ctx, "property", row.property_id)
    except NotFound:
        raise NotFound(NOT_FOUND) from None
    return row


async def reverse(ctx: Ctx, deduction_id: UUID, body: ReverseIn) -> None:
    found = await _visible(ctx, deduction_id)
    reason = body.reason.strip()
    if not reason:
        raise invalid("reason", GIVE_REASON, None)
    if len(reason) > MAX_NOTE:
        raise invalid("reason", NOTE_LENGTH, None)
    _no_control_characters("reason", reason, allowed="\n\r\t")
    await repo.lock_property(ctx.db, found.property_id)
    row = await get_row(ctx.db, deduction_id, for_update=True)  # re-read under the lock
    if row is None:  # pragma: no cover - deductions are never deleted
        raise NotFound(NOT_FOUND)
    if row.purged_at is not None:
        raise Conflict(PURGED)
    if row.reversed_at is not None:
        raise Conflict(ALREADY_REVERSED)
    await ctx.db.execute(
        update(RentDeduction)
        .where(RentDeduction.id == deduction_id)
        .values(reversed_at=func.now(), reversed_by=ctx.user_id, reversal_reason=reason)
    )
    await _audit(
        ctx,
        "rent.deduction_reverse",
        deduction_id,
        property_id=str(row.property_id),
        category=row.category,
        amount_pence=row.amount_pence,
    )


def to_out(ctx: Ctx, row: DeductionRow, names: dict[UUID, str]) -> DeductionOut:
    return DeductionOut(
        id=row.id,
        property_id=row.property_id,
        dated_on=row.dated_on,
        category=row.category,
        description=row.description,
        amount_pence=row.amount_pence,
        recorded_by=names.get(row.created_by, ""),
        recorded_at=row.created_at,
        reversed=row.reversed_at is not None,
        reversed_at=row.reversed_at,
        reversed_by=names.get(row.reversed_by, "") if row.reversed_by else None,
        reversal_reason=row.reversal_reason,
        can_reverse=(ctx.has("rent.manage") and row.reversed_at is None and row.purged_at is None),
    )


def people(rows: list[DeductionRow]) -> set[UUID]:
    return {u for r in rows for u in (r.created_by, r.reversed_by) if u is not None}


async def deduction_out(ctx: Ctx, deduction_id: UUID) -> DeductionOut:
    row = await _visible(ctx, deduction_id)
    return to_out(ctx, row, await repo.user_names(ctx.db, people([row])))
