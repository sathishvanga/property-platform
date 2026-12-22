"""The `rent-reminders` family of the daily `purge-applications` job (spec 6b, section 5). It
runs after the `rent` family has created the day's charges.

For each workspace with reminders on, in one transaction: every active, tracked, unpaused
tenancy with a live charge in reach is locked in the house order (property share, tenancy
share, rent account update) and read again under the locks, so a payment recorded at the same
moment is either seen or waits. Each charge gets the latest reminder that applies today (see
`app.rent.reminders`) while it is not fully covered, recorded in `rent_reminders` (unique per
charge and kind, so two runs never send one twice). What was sent counts per due date across
the tenancy's charges, reversed ones included, so a changed setup (which charges the same
dates again under new ids) does not remind about a due date twice. The tenancy's current
tenants get one in-app entry and one email per kind per run, however many charges it covers;
the managing side gets one in-app alert per due date the first time it is reminded after it.

The emails go right after the workspace's transaction commits (before the next workspace
runs, so a run cut short later loses none of them), each logged in `notification_log`
(`sent`, `failed`, `suppressed` or `skipped`). A failed email is not tried again: the
reminder is recorded and the in-app entry stays, so nobody gets the same email twice. The run
counts the failed emails (`emails_failed`).
"Today" is the date in Europe/London. Audit rows hold counts only."""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from uuid import UUID

from sqlalchemy import exists, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.access.models import Agency
from app.cases.retention import _audit_counts
from app.core.db import set_db_scope
from app.core.email import EmailSender
from app.core.maintenance import each_agency, raise_if_failed
from app.notifications.service import PendingEmail, deliver_in, notify_in
from app.rent import notify
from app.rent import repository as repo
from app.rent.ledger import LedgerEntry
from app.rent.models import (
    ALERT,
    MAX_REMINDER_AGE_DAYS,
    RentAccount,
    RentEntry,
    RentReminder,
    RentReminderSettings,
)
from app.rent.reminders import Timings, eligible, reminder_to_send, still_owed
from app.tenancies.models import Tenancy
from app.viewings.rules import london_today


@dataclass
class ReminderJob:
    reminders_sent: int = 0  # charge reminders recorded (each to every current tenant)
    alerts: int = 0  # managing-side alerts recorded
    emails_failed: int = 0  # reminder emails that failed (not retried)

    def add(self, other: "ReminderJob") -> None:
        self.reminders_sent += other.reminders_sent
        self.alerts += other.alerts
        self.emails_failed += other.emails_failed


@dataclass
class AgencyReminders:
    job: ReminderJob = field(default_factory=ReminderJob)
    pending: list[PendingEmail] = field(default_factory=list)


@dataclass(frozen=True)
class JobSettings:
    timings: Timings
    enabled_on: date
    contact: str


async def _settings(db: AsyncSession, agency_id: UUID) -> JobSettings | None:
    """The workspace's settings, held (share) for the run so a change waits for it."""
    row = (
        await db.execute(
            select(RentReminderSettings, Agency.kind)
            .join(Agency, Agency.id == RentReminderSettings.agency_id)
            .where(RentReminderSettings.agency_id == agency_id)
            .with_for_update(read=True, of=RentReminderSettings)
        )
    ).one_or_none()
    if row is None or not row[0].enabled or row[0].enabled_on is None:
        return None
    s = row[0]
    return JobSettings(
        Timings(s.before_days, s.after_days, s.final_days),
        s.enabled_on,
        notify.contact_for(row[1]),
    )


async def _candidates(
    db: AsyncSession, agency_id: UUID, today: date, settings: JobSettings
) -> list[UUID]:
    """The workspace's tenancies that may have a charge to remind about (checked again under
    the locks). Filtered by workspace here too, not by row-level security alone."""
    earliest = max(today - timedelta(days=MAX_REMINDER_AGE_DAYS), settings.enabled_on)
    latest = today + timedelta(days=settings.timings.before_days)
    in_reach = exists().where(
        RentEntry.tenancy_id == RentAccount.tenancy_id,
        RentEntry.kind == "charge",
        RentEntry.reversed_at.is_(None),
        RentEntry.effective_on >= earliest,
        RentEntry.effective_on <= latest,
    )
    stmt = (
        select(RentAccount.tenancy_id)
        .join(Tenancy, Tenancy.id == RentAccount.tenancy_id)
        .where(
            RentAccount.agency_id == agency_id,
            RentAccount.purged_at.is_(None),
            RentAccount.reminders_paused_at.is_(None),
            Tenancy.status == "active",
            in_reach,
        )
        .order_by(RentAccount.tenancy_id)
    )
    return list((await db.execute(stmt)).scalars())


async def _record(db: AsyncSession, agency_id: UUID, entry_id: UUID, kind: str, n: int) -> bool:
    """Record one reminder; False when it was already recorded (another run got there)."""
    done = await db.execute(
        pg_insert(RentReminder)
        .values(agency_id=agency_id, entry_id=entry_id, kind=kind, recipients=n)
        .on_conflict_do_nothing(index_elements=["entry_id", "kind"])
        .returning(RentReminder.id)
    )
    return done.first() is not None


async def remind_tenancy(
    db: AsyncSession, agency_id: UUID, tenancy_id: UUID, *, today: date, settings: JobSettings
) -> AgencyReminders:
    """One tenancy's reminders, with its locks held."""
    out = AgencyReminders()
    found = await repo.tenancy_facts(db, tenancy_id)
    if found is None:
        return out
    await repo.lock_property(db, found.property_id)
    tenancy = await repo.tenancy_facts(db, tenancy_id, lock="share")
    account = await repo.get_account(db, tenancy_id, for_update=True)
    if (
        tenancy is None
        or account is None
        or account.purged
        or account.reminders_paused
        or tenancy.status != "active"
    ):
        return out
    created_at, set_up_by = (
        await db.execute(
            select(RentAccount.created_at, RentAccount.created_by).where(
                RentAccount.tenancy_id == tenancy_id
            )
        )
    ).one()
    tracked_from = london_today(created_at)
    rows = await repo.entries(db, tenancy_id)
    ledger = [
        LedgerEntry(
            r.id, r.kind, r.amount_pence, r.effective_on, r.created_at, r.reversed_at is not None
        )
        for r in rows
    ]
    charges = [r for r in rows if r.kind == "charge" and r.reversed_at is None]
    # What was sent is counted per due date, over every charge of the tenancy (reversed ones
    # too): a changed setup reverses the charges and creates new ones for the same dates.
    due_on = {r.id: r.effective_on for r in rows if r.kind == "charge"}
    sent: dict[date, set[str]] = defaultdict(set)
    if charges:
        recorded = await db.execute(
            select(RentReminder.entry_id, RentReminder.kind).where(
                RentReminder.entry_id.in_(list(due_on))
            )
        )
        for entry_id, kind in recorded:
            sent[due_on[entry_id]].add(kind)
    due: dict[str, list[UUID]] = defaultdict(list)
    alert_due: set[UUID] = set()
    for charge in charges:
        if not eligible(
            charge.effective_on, tracked_from=tracked_from, reminders_from=settings.enabled_on
        ):
            continue
        done_for_date = sent[charge.effective_on]
        stage = reminder_to_send(charge.effective_on, today, settings.timings, sent=done_for_date)
        if stage is not None and still_owed(ledger, charge.id, today):
            due[stage].append(charge.id)
            if ALERT not in done_for_date:
                alert_due.add(charge.id)
    if not due:
        return out
    tenants = await notify.current_tenants(db, agency_id, tenancy_id)
    soon = [
        c for c in due.get("before", []) if await _record(db, agency_id, c, "before", len(tenants))
    ]
    late: list[UUID] = []
    for after in ("after", "final"):
        late += [
            c for c in due.get(after, []) if await _record(db, agency_id, c, after, len(tenants))
        ]
    out.job.reminders_sent = len(soon) + len(late)
    for type_, covered in ((notify.DUE_SOON, soon), (notify.UNPAID, late)):
        if covered:
            out.pending += await notify_in(
                db,
                agency_id,
                tenants,
                type_,
                notify.CATEGORY,
                notify.TARGET,
                tenancy_id,
                entry_ids=",".join(str(c) for c in covered),
                contact=settings.contact,
            )
    to_alert = [c for c in late if c in alert_due]
    if to_alert:
        managers = await notify.alert_recipients(db, agency_id, set_up_by)
        alerted = [c for c in to_alert if await _record(db, agency_id, c, ALERT, len(managers))]
        out.job.alerts = len(alerted)
        if alerted:
            await notify_in(
                db,
                agency_id,
                managers,
                notify.ARREARS,
                notify.CATEGORY,
                notify.TARGET,
                tenancy_id,
                email_to=set(),  # in the app only (spec 5)
            )
    return out


async def remind_agency(db: AsyncSession, agency_id: UUID, *, now: datetime) -> AgencyReminders:
    """One workspace's reminders, in the caller's transaction; the emails are returned to be
    sent after it commits."""
    await set_db_scope(db, agency_id=agency_id)
    out = AgencyReminders()
    settings = await _settings(db, agency_id)
    if settings is None:
        return out
    today = london_today(now)
    tenancies = 0
    for tenancy_id in await _candidates(db, agency_id, today, settings):
        done = await remind_tenancy(db, agency_id, tenancy_id, today=today, settings=settings)
        out.job.add(done.job)
        out.pending += done.pending
        tenancies += 1 if done.job.reminders_sent or done.job.alerts else 0
    if out.job.reminders_sent or out.job.alerts:
        await _audit_counts(
            db,
            agency_id,
            "rent.reminders",
            reminders_sent=out.job.reminders_sent,
            alerts=out.job.alerts,
            tenancies=tenancies,
        )
    return out


async def run_reminders(
    engine: AsyncEngine, sender: EmailSender, app_url: str, *, now: datetime | None = None
) -> ReminderJob:
    """One transaction per workspace, then its emails; returns the totals. Raises
    `PurgeIncomplete` (after the other workspaces ran) if any workspace failed."""
    moment = now or datetime.now(UTC)

    async def work(db: AsyncSession, agency_id: UUID) -> AgencyReminders:
        return await remind_agency(db, agency_id, now=moment)

    async def deliver(agency_id: UUID, result: AgencyReminders) -> None:
        # Right after this workspace's commit, before the next one runs: a run cut short later
        # (a timeout) must not lose emails whose reminders are already recorded.
        if result.pending:
            async with AsyncSession(engine) as db:
                lost = await deliver_in(db, agency_id, sender, app_url, result.pending)
            result.job.emails_failed += lost

    # A suspended workspace sends no reminders (spec 12, D14).
    done, failed = await each_agency(
        engine, "rent-reminders", work, after_commit=deliver, active_only=True
    )
    total = ReminderJob()
    for _, result in done:
        total.add(result.job)
    raise_if_failed("rent-reminders", total, failed)
    return total
