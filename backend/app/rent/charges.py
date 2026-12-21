"""Creating charges and reversing them when a tenancy ends (spec 6a, 4.1). Callers hold the
locks in the house order: property (share), tenancy, then the rent account (update)."""

from datetime import date, timedelta
from uuid import UUID

from sqlalchemy import and_, func, literal_column, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.rent.models import CHARGE_HORIZON_DAYS, RentAccount, RentEntry
from app.rent.schedule import due_dates

TENANCY_ENDED = "The tenancy ended"


def charge_limit(today: date, status: str, ended_on: date | None) -> date:
    """The last due date to create a charge for: 35 days ahead, and never after the day an
    ended tenancy ended."""
    horizon = today + timedelta(days=CHARGE_HORIZON_DAYS)
    if status == "ended" and ended_on is not None:
        return min(horizon, ended_on)
    return horizon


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
    db: AsyncSession, *, tenancy_id: UUID, ended_on: date, actor: UUID
) -> int:
    """Called when a tenancy ends, with the property and the tenancy already locked: lock the
    rent account (if the tenancy is tracked) and reverse the live charges due after the end
    date. Returns how many were reversed."""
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
        .values(reversed_at=func.now(), reversed_by=actor, reversal_reason=TENANCY_ENDED)
        .returning(RentEntry.id)
    )
    return len(reversed_ids.all())
