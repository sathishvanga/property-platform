"""The `move-out` family of the daily `purge-applications` job (spec 9, D13, D16, D19), one
transaction per workspace, after the rent families:

1. Archive: an ended tenancy whose last day is more than `archive_days` ago is archived as a
   person would (tenant memberships without another current tenancy are removed).
2. Forwarding addresses: blanked once the tenancy's last day is more than `forwarding_days`
   ago (ended tenancies only).
3. Retention: once the tenancy ended more than `years` ago, the move-out record's notes, keys
   note and meter readings, the notices' notes and withdrawal reasons and the deposit
   deductions' descriptions and reasons are blanked; dates, amounts and rows stay.

Each tenancy is locked in the house order (property, tenancy) and re-read first, so running
twice changes nothing. Audit rows hold counts only."""

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.cases.retention import _audit_counts, _cutoff
from app.core.db import set_db_scope
from app.core.maintenance import each_agency, raise_if_failed
from app.move_out.archive import archive_row
from app.move_out.models import DepositDeduction, MoveOut, TenancyNotice
from app.properties.repository import lock_property
from app.tenancies import repository as repo
from app.tenancies.models import Tenancy
from app.viewings.rules import london_today


@dataclass
class MoveOutJob:
    archived: int = 0
    forwarding_blanked: int = 0
    purged: int = 0

    def add(self, other: "MoveOutJob") -> None:
        self.archived += other.archived
        self.forwarding_blanked += other.forwarding_blanked
        self.purged += other.purged


async def _archive(db: AsyncSession, agency_id: UUID, before: date) -> int:
    due = await db.execute(
        select(Tenancy.id, Tenancy.property_id)
        .where(
            Tenancy.agency_id == agency_id,
            Tenancy.status == "ended",
            Tenancy.archived_at.is_(None),
            Tenancy.ended_on < before,
        )
        .order_by(Tenancy.property_id, Tenancy.id)
    )
    done = 0
    for tenancy_id, property_id in due.all():
        await lock_property(db, property_id)
        row = await repo.get_tenancy(db, tenancy_id, for_update=True)
        if row is None or row.status != "ended" or row.archived_at is not None:
            continue
        if row.ended_on is None or row.ended_on >= before:  # pragma: no cover - re-read
            continue
        await archive_row(db, row, actor=None)
        done += 1
    return done


async def _blank_forwarding(db: AsyncSession, agency_id: UUID, before: date) -> int:
    ended = select(Tenancy.id).where(
        Tenancy.agency_id == agency_id, Tenancy.status == "ended", Tenancy.ended_on < before
    )
    rows = await db.execute(
        update(MoveOut)
        .where(
            MoveOut.agency_id == agency_id,
            MoveOut.tenancy_id.in_(ended),
            MoveOut.forwarding_address != "",
            MoveOut.purged_at.is_(None),
        )
        .values(
            forwarding_address="",
            forwarding_given_on=None,
            forwarding_given_by=None,
            forwarding_blanked_at=func.now(),
        )
        .returning(MoveOut.id)
    )
    return len(rows.all())


async def _purge(db: AsyncSession, agency_id: UUID, before: date) -> int:
    ended = select(Tenancy.id).where(
        Tenancy.agency_id == agency_id, Tenancy.status == "ended", Tenancy.ended_on < before
    )
    moved = await db.execute(
        update(MoveOut)
        .where(MoveOut.tenancy_id.in_(ended), MoveOut.purged_at.is_(None))
        .values(
            keys_note="",
            meter_readings="",
            note="",
            forwarding_address="",
            forwarding_given_on=None,
            forwarding_given_by=None,
            purged_at=func.now(),
        )
        .returning(MoveOut.id)
    )
    await db.execute(
        update(TenancyNotice)
        .where(TenancyNotice.tenancy_id.in_(ended), TenancyNotice.purged_at.is_(None))
        .values(note="", withdrawal_reason="", purged_at=func.now())
    )
    await db.execute(
        update(DepositDeduction)
        .where(DepositDeduction.tenancy_id.in_(ended), DepositDeduction.purged_at.is_(None))
        .values(description="", reversal_reason="", purged_at=func.now())
    )
    return len(moved.all())


async def move_out_agency(
    db: AsyncSession,
    agency_id: UUID,
    *,
    now: datetime,
    archive_days: int,
    forwarding_days: int,
    years: int,
) -> MoveOutJob:
    await set_db_scope(db, agency_id=agency_id)
    today = london_today(now)
    out = MoveOutJob(
        archived=await _archive(db, agency_id, today - timedelta(days=archive_days)),
        forwarding_blanked=await _blank_forwarding(
            db, agency_id, today - timedelta(days=forwarding_days)
        ),
        purged=await _purge(db, agency_id, _cutoff(now, years).date()),
    )
    if out.archived or out.forwarding_blanked or out.purged:
        await _audit_counts(
            db,
            agency_id,
            "move_out.purge",
            tenancies_archived=out.archived,
            forwarding_addresses_blanked=out.forwarding_blanked,
            move_outs_purged=out.purged,
        )
    return out


async def run_move_out(
    engine: AsyncEngine,
    *,
    archive_days: int,
    forwarding_days: int,
    years: int,
    now: datetime | None = None,
) -> MoveOutJob:
    moment = now or datetime.now(UTC)

    async def work(db: AsyncSession, agency_id: UUID) -> MoveOutJob:
        return await move_out_agency(
            db,
            agency_id,
            now=moment,
            archive_days=archive_days,
            forwarding_days=forwarding_days,
            years=years,
        )

    done, failed = await each_agency(engine, "move-out", work)
    total = MoveOutJob()
    for _, result in done:
        total.add(result)
    raise_if_failed("move-out", total, failed)
    return total
