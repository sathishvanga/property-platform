"""Rent reminder notifications (spec 6b, section 5).

Tenants get the reminders in the app and by email; the managing side gets one in-app alert per
charge, never an email. Rows store no text, and titles and emails name the address only: never
an amount, a date, a reference or a person. Emails go only to people who still get them when
the email is written: the composer checks again that reminders are on and the tenancy is not
paused, that the tenancy is active and its rent record kept, that the recipient is still a
current tenant and that at least one of the charges it is about (`entry_ids`, kept in memory
only) is still not fully covered. Otherwise the email is `skipped` (the in-app entry stays: it
was true when made).

"Current tenants" are people on the tenancy who hold an active `tenant` membership in the
workspace and are not erased. The alert goes to the person who set up tracking while they
still hold `rent.manage`, otherwise to every holder of `rent.manage`."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.access.models import Membership, Role, User
from app.cases.people import active_holders, is_active_holder
from app.notifications.centre import RENT_LINK, TITLES
from app.notifications.service import PendingEmail, register_composer
from app.properties.address import property_address_expr
from app.properties.models import Property
from app.rent import repository as repo
from app.rent.ledger import LedgerEntry
from app.rent.models import RentAccount, RentReminderSettings
from app.rent.reminders import still_owed
from app.tenancies.models import Tenancy, TenancyTenant
from app.viewings.rules import london_today

CATEGORY = "rent"
TARGET = "rent"
MANAGE = "rent.manage"
DUE_SOON = "rent.due_soon"  # the reminder before the due date
UNPAID = "rent.unpaid"  # the reminders after it
ARREARS = "rent.arrears"  # the managing side's alert, in the app only
CONTACT_LINE = "If you have already paid, please contact {contact}."


def contact_for(agency_kind: str) -> str:
    """Who a tenant should contact: "the owner" of a self-managed workspace, else "the agency"."""
    return "the owner" if agency_kind == "self_managed" else "the agency"


async def current_tenants(db: AsyncSession, agency_id: UUID, tenancy_id: UUID) -> list[UUID]:
    rows = await db.execute(
        select(TenancyTenant.user_id)
        .join(Membership, Membership.user_id == TenancyTenant.user_id)
        .join(Role, Role.id == Membership.role_id)
        .join(User, User.id == TenancyTenant.user_id)
        .where(
            TenancyTenant.tenancy_id == tenancy_id,
            Membership.agency_id == agency_id,
            Membership.status == "active",
            Role.key == "tenant",
            User.erased_at.is_(None),
        )
        .distinct()
    )
    return [u for u in rows.scalars() if u is not None]


async def alert_recipients(db: AsyncSession, agency_id: UUID, set_up_by: UUID) -> list[UUID]:
    if await is_active_holder(db, agency_id, set_up_by, MANAGE):
        return [set_up_by]
    return list((await db.execute(active_holders(MANAGE, agency_id))).scalars())


async def _still_reminded(db: AsyncSession, job: PendingEmail) -> bool:
    """Everything the job checked, checked again when the email is written."""
    tenancy_id = job.target_id
    found = (
        await db.execute(
            select(
                Tenancy.agency_id,
                Tenancy.status,
                RentAccount.purged_at.is_(None),
                RentAccount.reminders_paused_at.is_(None),
                RentReminderSettings.enabled,
            )
            .join(RentAccount, RentAccount.tenancy_id == Tenancy.id)
            .join(RentReminderSettings, RentReminderSettings.agency_id == Tenancy.agency_id)
            .where(Tenancy.id == tenancy_id)
        )
    ).one_or_none()
    if found is None:
        return False
    agency_id, status, kept, not_paused, enabled = found
    if not (status == "active" and kept and not_paused and enabled):
        return False
    if job.user_id not in await current_tenants(db, agency_id, tenancy_id):
        return False
    entry_ids = [UUID(e) for e in (job.extra.get("entry_ids") or "").split(",") if e]
    if not entry_ids:
        return False
    rows = await repo.entries(db, tenancy_id)
    ledger = [
        LedgerEntry(
            r.id, r.kind, r.amount_pence, r.effective_on, r.created_at, r.reversed_at is not None
        )
        for r in rows
    ]
    today = london_today()
    return any(still_owed(ledger, entry_id, today) for entry_id in entry_ids)


async def compose(db: AsyncSession, job: PendingEmail, app_url: str) -> tuple[str, str] | None:
    """Subject = the in-app title; body: the fixed sentence(s) and the link (spec 5). None
    when the reminder no longer applies (the email is then `skipped`)."""
    if not await _still_reminded(db, job):
        return None
    address = (
        await db.execute(
            select(property_address_expr())
            .join(Tenancy, Tenancy.property_id == Property.id)
            .where(Tenancy.id == job.target_id)
        )
    ).scalar_one()
    title = TITLES[job.type].format(address=address)
    text = f"{title}."
    if job.type == UNPAID:
        text += " " + CONTACT_LINE.format(contact=job.extra.get("contact") or "the agency")
    link = RENT_LINK.format(id=job.target_id)
    return title, f"{text}\n\nSign in to see it: {app_url}{link}\n"


for _type in (DUE_SOON, UNPAID):
    register_composer(_type, compose)
