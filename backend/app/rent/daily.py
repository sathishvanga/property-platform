"""The `rent` family of the daily `purge-applications` job (spec 6a, 4.1 and 7), one
transaction per agency:

1. Charges: for every tracked tenancy that is active, or has a last day (ended, or ending)
   with charges still to create up to it, create the charges due up to 35 days ahead. Each
   tenancy is locked in the house order (property share, tenancy share, rent account update)
   and its state re-read under the locks, so the job and a payment or a tenancy ending at the
   same moment never clash and a charge is never created twice.
2. Retention: rent records are kept until `rent_retention_years` after the later of the
   tenancy's end and the last entry (recorded or reversed). A purge locks the rent account,
   re-checks the rule, blanks every entry's reference, note and reversal reason and the note
   of a reminder pause (6b), and keeps the rows, amounts and dates. Purged accounts are
   read-only.

Idempotent. Audit rows hold counts only."""

from dataclasses import dataclass
from datetime import UTC, date, datetime
from uuid import UUID

from sqlalchemy import ColumnElement, and_, exists, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.cases.retention import _audit_counts, _cutoff
from app.core.db import set_db_scope
from app.core.maintenance import each_agency, raise_if_failed
from app.rent import repository as repo
from app.rent.charges import charge_limit, create_charges
from app.rent.models import TRACKABLE_STATUSES, RentAccount, RentEntry
from app.tenancies.models import Tenancy
from app.viewings.rules import london_today


@dataclass
class RentJob:
    charges_created: int = 0
    accounts_purged: int = 0

    def add(self, other: "RentJob") -> None:
        self.charges_created += other.charges_created
        self.accounts_purged += other.accounts_purged


async def charge_tenancy(
    db: AsyncSession, agency_id: UUID, tenancy_id: UUID, *, today: date
) -> int:
    """Create the tenancy's due charges with its locks held; 0 when nothing is due or the
    tenancy can no longer be charged."""
    found = await repo.tenancy_facts(db, tenancy_id)
    if found is None:
        return 0
    await repo.lock_property(db, found.property_id)
    tenancy = await repo.tenancy_facts(db, tenancy_id, lock="share")
    account = await repo.get_account(db, tenancy_id, for_update=True)
    if (
        tenancy is None
        or account is None
        or account.purged
        or tenancy.status not in TRACKABLE_STATUSES
    ):
        return 0
    return await create_charges(
        db,
        agency_id=agency_id,
        tenancy_id=tenancy_id,
        first_due_on=account.first_due_on,
        charged_through=account.charged_through,
        frequency=tenancy.rent_frequency,
        amount_pence=tenancy.rent_pence,
        through=charge_limit(today, tenancy.ended_on),
    )


async def _chargeable(db: AsyncSession, today: date) -> list[UUID]:
    """Tracked tenancies that may have charges to create (re-checked under the locks)."""
    behind = or_(
        RentAccount.charged_through.is_(None),
        RentAccount.charged_through < charge_limit(today, None),
    )
    # Only active and ended tenancies have accounts; a last day caps both.
    open_end = or_(
        and_(Tenancy.status == "active", Tenancy.ended_on.is_(None)),
        and_(
            Tenancy.ended_on >= RentAccount.first_due_on,
            or_(
                RentAccount.charged_through.is_(None),
                RentAccount.charged_through < Tenancy.ended_on,
            ),
        ),
    )
    stmt = (
        select(RentAccount.tenancy_id)
        .join(Tenancy, Tenancy.id == RentAccount.tenancy_id)
        .where(RentAccount.purged_at.is_(None), behind, open_end)
        .order_by(RentAccount.tenancy_id)
    )
    return list((await db.execute(stmt)).scalars())


def _is_expired(cutoff: datetime) -> ColumnElement[bool]:
    """The retention rule for one rent account (no join)."""
    ended = exists().where(
        Tenancy.id == RentAccount.tenancy_id,
        Tenancy.status == "ended",
        Tenancy.ended_on < cutoff.date(),
    )
    recent = exists().where(
        RentEntry.tenancy_id == RentAccount.tenancy_id,
        func.greatest(
            RentEntry.created_at, func.coalesce(RentEntry.reversed_at, RentEntry.created_at)
        )
        >= cutoff,
    )
    return and_(RentAccount.purged_at.is_(None), ended, ~recent)


async def _expired(db: AsyncSession, cutoff: datetime) -> list[UUID]:
    """Candidates, read before any lock; each is checked again under its lock."""
    stmt = (
        select(RentAccount.tenancy_id).where(_is_expired(cutoff)).order_by(RentAccount.tenancy_id)
    )
    return list((await db.execute(stmt)).scalars())


async def _purge_account(db: AsyncSession, tenancy_id: UUID, cutoff: datetime) -> int | None:
    """Blank one account's entries; None when it no longer meets the rule under the lock.

    Lock first, then check in a second statement: under READ COMMITTED a locking query's
    subqueries keep the snapshot taken before it waited, so an entry committed by the write
    that held the lock would be missed (rent writes lock the account but do not update it)."""
    await db.execute(
        select(RentAccount.tenancy_id).where(RentAccount.tenancy_id == tenancy_id).with_for_update()
    )
    still = await db.execute(
        select(RentAccount.tenancy_id).where(
            RentAccount.tenancy_id == tenancy_id, _is_expired(cutoff)
        )
    )
    if still.scalar_one_or_none() is None:
        return None
    blanked = await db.execute(
        update(RentEntry)
        .where(RentEntry.tenancy_id == tenancy_id, RentEntry.purged_at.is_(None))
        .values(reference="", note="", reversal_reason="", purged_at=func.now())
        .returning(RentEntry.id)
    )
    await db.execute(
        update(RentAccount)
        .where(RentAccount.tenancy_id == tenancy_id)
        .values(purged_at=func.now(), updated_at=func.now(), reminders_pause_note="")
    )
    return len(blanked.all())


async def rent_agency(db: AsyncSession, agency_id: UUID, *, now: datetime, years: int) -> RentJob:
    await set_db_scope(db, agency_id=agency_id)
    today = london_today(now)
    created = 0
    tenancies = 0
    for tenancy_id in await _chargeable(db, today):
        made = await charge_tenancy(db, agency_id, tenancy_id, today=today)
        created += made
        tenancies += 1 if made else 0
    if created:
        await _audit_counts(
            db, agency_id, "rent.charges", charges_created=created, tenancies=tenancies
        )
    cutoff = _cutoff(now, years)
    purged = blanked = 0
    for tenancy_id in await _expired(db, cutoff):
        done = await _purge_account(db, tenancy_id, cutoff)
        if done is not None:
            purged += 1
            blanked += done
    if purged:
        await _audit_counts(
            db, agency_id, "rent.purge", accounts_purged=purged, entries_blanked=blanked
        )
    return RentJob(created, purged)


async def run_rent(engine: AsyncEngine, *, years: int, now: datetime | None = None) -> RentJob:
    """One transaction per agency; returns the totals. Raises `PurgeIncomplete` (after the
    other agencies ran) if any agency failed."""
    moment = now or datetime.now(UTC)

    async def work(db: AsyncSession, agency_id: UUID) -> RentJob:
        return await rent_agency(db, agency_id, now=moment, years=years)

    done, failed = await each_agency(engine, "rent", work)
    total = RentJob()
    for _agency_id, result in done:
        total.add(result)
    raise_if_failed("rent", total, failed)
    return total
