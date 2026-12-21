"""Creating charges, reversing them after a tenancy's last day and restoring them when a
scheduled end moves or is cancelled (spec 6a, 4.1). Callers hold the locks in the house order:
property (share), tenancy, then the rent account (update)."""

from datetime import date, timedelta
from uuid import UUID

from sqlalchemy import and_, func, literal_column, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.rent.models import CHARGE_HORIZON_DAYS, RentAccount, RentEntry
from app.rent.schedule import due_dates

TENANCY_ENDED = "The tenancy ended"


def charge_limit(today: date, ended_on: date | None) -> date:
    """The last due date to create a charge for: 35 days ahead, and never after a tenancy's
    last day, whether it has ended or its end is scheduled."""
    horizon = today + timedelta(days=CHARGE_HORIZON_DAYS)
    return horizon if ended_on is None else min(horizon, ended_on)


async def create_charges(
    db: AsyncSession,
    *,
    agency_id: UUID,
    tenancy_id: UUID,
    first_due_on: date,
    charged_through: date | None,
    frequency: str,
    amount_pence: int,
    through: date,
) -> int:
    """Charges for the due dates after `charged_through` up to `through`; moves
    `charged_through` on to `through` itself, due date or not, so an ended tenancy charged to
    its end date is not picked again. It never moves back, and stays empty until `through`
    reaches the first due date. A due date that already has a live charge is skipped by the
    unique index, so creating a charge twice is impossible. Returns how many were created."""
    dates = due_dates(first_due_on, frequency, after=charged_through, through=through)
    created = await _insert_charges(db, agency_id, tenancy_id, amount_pence, dates)
    moved = through if charged_through is None else max(charged_through, through)
    if through >= first_due_on and moved != charged_through:
        await db.execute(
            update(RentAccount)
            .where(RentAccount.tenancy_id == tenancy_id)
            .values(charged_through=moved, updated_at=func.now())
        )
    return created


async def _insert_charges(
    db: AsyncSession, agency_id: UUID, tenancy_id: UUID, amount_pence: int, dates: list[date]
) -> int:
    if not dates:
        return 0
    stmt = (
        pg_insert(RentEntry)
        .values(
            [
                {
                    "agency_id": agency_id,
                    "tenancy_id": tenancy_id,
                    "kind": "charge",
                    "amount_pence": amount_pence,
                    "effective_on": day,
                }
                for day in dates
            ]
        )
        .on_conflict_do_nothing(
            index_elements=["tenancy_id", "effective_on"],
            # Literal values: the partial index can only be inferred from a constant predicate.
            index_where=and_(
                RentEntry.kind == literal_column("'charge'"), RentEntry.reversed_at.is_(None)
            ),
        )
        .returning(RentEntry.id)
    )
    return len((await db.execute(stmt)).all())


async def reverse_after_end(
    db: AsyncSession, *, tenancy_id: UUID, ended_on: date, actor: UUID | None
) -> int:
    """Called when a tenancy ends or its end is scheduled, with the property and the tenancy
    already locked: lock the rent account (if the tenancy is tracked) and reverse the live
    charges due after the last day. Returns how many were reversed."""
    tracked = (
        await db.execute(
            select(RentAccount.tenancy_id)
            .where(RentAccount.tenancy_id == tenancy_id, RentAccount.purged_at.is_(None))
            .with_for_update()
        )
    ).scalar_one_or_none()
    if tracked is None:
        return 0
    reversed_ids = await db.execute(
        update(RentEntry)
        .where(
            RentEntry.tenancy_id == tenancy_id,
            RentEntry.kind == "charge",
            RentEntry.reversed_at.is_(None),
            RentEntry.effective_on > ended_on,
        )
        .values(
            reversed_at=func.now(),
            # The database requires a person: for the daily job, whoever set tracking up.
            reversed_by=actor
            if actor is not None
            else select(RentAccount.created_by)
            .where(RentAccount.tenancy_id == tenancy_id)
            .scalar_subquery(),
            reversal_reason=TENANCY_ENDED,
        )
        .returning(RentEntry.id)
    )
    return len(reversed_ids.all())


async def restore_after_end(
    db: AsyncSession,
    *,
    agency_id: UUID,
    tenancy_id: UUID,
    frequency: str,
    amount_pence: int,
    ended_on: date | None,
    today: date,
) -> int:
    """A scheduled end moved later or was cancelled: charge again every due date of the current
    schedule, up to the new limit, whose latest charge was reversed by the end. A charge someone
    reversed for another reason stays reversed. Dates never charged yet are created as usual.
    Returns how many charges were created."""
    account = (
        await db.execute(
            select(RentAccount.first_due_on, RentAccount.charged_through)
            .where(RentAccount.tenancy_id == tenancy_id, RentAccount.purged_at.is_(None))
            .with_for_update()
        )
    ).one_or_none()
    if account is None:
        return 0
    first_due_on, charged_through = account
    through = charge_limit(today, ended_on)
    latest = await db.execute(
        select(RentEntry.effective_on, RentEntry.reversed_at, RentEntry.reversal_reason)
        .where(RentEntry.tenancy_id == tenancy_id, RentEntry.kind == "charge")
        .order_by(RentEntry.effective_on, RentEntry.created_at)
    )
    last_of = {day: (reversed_at, reason) for day, reversed_at, reason in latest}
    taken_by_end = [
        day
        for day in due_dates(first_due_on, frequency, after=None, through=through)
        if day in last_of and last_of[day][0] is not None and last_of[day][1] == TENANCY_ENDED
    ]
    restored = await _insert_charges(db, agency_id, tenancy_id, amount_pence, taken_by_end)
    return restored + await create_charges(
        db,
        agency_id=agency_id,
        tenancy_id=tenancy_id,
        first_due_on=first_due_on,
        charged_through=charged_through,
        frequency=frequency,
        amount_pence=amount_pence,
        through=through,
    )
