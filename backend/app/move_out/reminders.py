"""The `renewal-reminders` family of the daily job (spec 9, D5 to D7), after the rent
families. For each workspace with reminders on: every active, not archived tenancy with a fixed
end date inside the window [today, today + lead days], no scheduled end and no open renewal,
gets one reminder per end date (`renewal_reminders`, unique on tenancy and end date): the
managing side and the landlords (agency workspace) `tenancy.renewal_due`, the current tenants
`tenancy.renewal_due_tenant`, in the app and by email. Emails go after the workspace's
transaction commits, as 6b."""

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import exists, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession
from sqlalchemy.orm import aliased

from app.access.models import Agency
from app.cases.retention import _audit_counts
from app.core.db import set_db_scope
from app.core.email import EmailSender
from app.core.maintenance import each_agency, raise_if_failed
from app.move_out import notify
from app.move_out.models import RenewalReminder
from app.move_out.settings import lead_days_for
from app.notifications.service import PendingEmail, deliver_in, notify_in
from app.rent.notify import current_tenants
from app.tenancies.models import Tenancy
from app.viewings.rules import london_today


@dataclass
class RenewalJob:
    sent: int = 0
    emails_failed: int = 0

    def add(self, other: "RenewalJob") -> None:
        self.sent += other.sent
        self.emails_failed += other.emails_failed


@dataclass
class AgencyRenewals:
    sent: int = 0
    pending: list[PendingEmail] = field(default_factory=list)


async def remind_agency(db: AsyncSession, agency_id: UUID, *, now: datetime) -> AgencyRenewals:
    await set_db_scope(db, agency_id=agency_id)
    out = AgencyRenewals()
    lead = await lead_days_for(db, agency_id)
    if lead is None:
        return out
    today = london_today(now)
    renewal = aliased(Tenancy)
    open_renewal = exists().where(
        renewal.renews_tenancy_id == Tenancy.id, renewal.status != "cancelled"
    )
    already = exists().where(
        RenewalReminder.tenancy_id == Tenancy.id, RenewalReminder.end_date == Tenancy.end_date
    )
    due = await db.execute(
        select(Tenancy.id, Tenancy.end_date)
        .where(
            Tenancy.agency_id == agency_id,
            Tenancy.status == "active",
            Tenancy.archived_at.is_(None),
            Tenancy.ended_on.is_(None),
            Tenancy.end_date.is_not(None),
            Tenancy.end_date >= today,
            Tenancy.end_date <= today + timedelta(days=lead),
            ~open_renewal,
            ~already,
        )
        .order_by(Tenancy.id)
    )
    kind = (await db.execute(select(Agency.kind).where(Agency.id == agency_id))).scalar_one()
    for tenancy_id, end_date in due.all():
        tenants = await current_tenants(db, agency_id, tenancy_id)
        others = await notify.managers(db, agency_id)
        if kind == "agency":
            others += await notify.landlords(db, tenancy_id)
        recipients = len(set(tenants) | set(others))
        recorded = await db.execute(
            pg_insert(RenewalReminder)
            .values(
                agency_id=agency_id,
                tenancy_id=tenancy_id,
                end_date=end_date,
                recipients=min(recipients, 32767),
            )
            .on_conflict_do_nothing(index_elements=["tenancy_id", "end_date"])
            .returning(RenewalReminder.id)
        )
        if recorded.first() is None:  # another run got there
            continue
        out.sent += 1
        out.pending += await notify_in(
            db, agency_id, others, notify.RENEWAL_DUE, notify.CATEGORY, notify.TARGET, tenancy_id
        )
        out.pending += await notify_in(
            db,
            agency_id,
            tenants,
            notify.RENEWAL_DUE_TENANT,
            notify.CATEGORY,
            notify.TARGET,
            tenancy_id,
        )
    if out.sent:
        await _audit_counts(db, agency_id, "renewal.reminders", reminders_sent=out.sent)
    return out


async def run_renewal_reminders(
    engine: AsyncEngine, sender: EmailSender, app_url: str, *, now: datetime | None = None
) -> RenewalJob:
    moment = now or datetime.now(UTC)
    total = RenewalJob()

    async def work(db: AsyncSession, agency_id: UUID) -> AgencyRenewals:
        return await remind_agency(db, agency_id, now=moment)

    async def deliver(agency_id: UUID, result: AgencyRenewals) -> None:
        if result.pending:
            async with AsyncSession(engine) as db:
                total.emails_failed += await deliver_in(
                    db, agency_id, sender, app_url, result.pending
                )

    # A suspended workspace sends no reminders (spec 12, D14).
    done, failed = await each_agency(
        engine, "renewal-reminders", work, after_commit=deliver, active_only=True
    )
    for _, result in done:
        total.sent += result.sent
    raise_if_failed("renewal-reminders", total, failed)
    return total
