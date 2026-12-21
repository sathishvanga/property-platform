"""Inspection notifications (spec 8b, section 9). Rows store no text; titles and emails name
the reference and the address only, never a date, time, message, note, reason, observation,
comment, file name, count or person. Words such as "proposed" are chosen so that nothing
suggests a visit is a right. The actor is never notified (the shared service drops them).

"Tenants of the tenancy" are people on it who hold an active `tenant` membership. The
"responsible manager" is the inspection's scheduler while they still hold
`inspections.manage`, otherwise every holder of `inspections.manage`.
"""

from collections.abc import Iterable
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.access.models import Membership, Role
from app.auth.deps import Ctx
from app.cases.counters import format_reference
from app.cases.notify import with_unread
from app.cases.people import active_holders, is_active_holder
from app.inspections import repository as repo
from app.inspections.models import Inspection, InspectionReport
from app.notifications.centre import CASE_LINKS, TITLES
from app.notifications.service import PendingEmail, notify, register_composer
from app.properties.address import property_address_expr
from app.properties.models import Property, PropertyLandlord
from app.tenancies.models import TenancyTenant

CATEGORY = "inspections"
TARGET = "inspection"
MANAGE = "inspections.manage"
REQUESTED = "inspection.requested"
PROPOSED = "inspection.proposed"
RESCHEDULED = "inspection.rescheduled"
CANCELLED = "inspection.cancelled"
REPLY = "inspection.reply"
MISSED = "inspection.missed"
REPORT_PUBLISHED = "inspection.report_published"
REPORT_SHARED = "inspection.report_shared"
COMMENT = "inspection.comment"
ACKNOWLEDGED = "inspection.acknowledged"
TYPES = (
    REQUESTED,
    PROPOSED,
    RESCHEDULED,
    CANCELLED,
    REPLY,
    MISSED,
    REPORT_PUBLISHED,
    REPORT_SHARED,
    COMMENT,
    ACKNOWLEDGED,
)
REPLY_LINE = "You can reply in the app to say whether this time suits you.\n\n"


async def _managers(ctx: Ctx) -> list[UUID]:
    return list((await ctx.db.execute(active_holders(MANAGE, ctx.agency_id))).scalars())


async def responsible(ctx: Ctx, row: repo.InspectionRow) -> list[UUID]:
    if row.scheduled_by is not None and await is_active_holder(
        ctx.db, ctx.agency_id, row.scheduled_by, MANAGE
    ):
        return [row.scheduled_by]
    return await _managers(ctx)


async def tenants(ctx: Ctx, row: repo.InspectionRow) -> list[UUID]:
    """None until a visit has a planned date: the tenants cannot see the inspection before
    then, including a request that was declined."""
    if row.tenancy_id is None or row.planned_on is None:
        return []
    rows = await ctx.db.execute(
        select(TenancyTenant.user_id)
        .join(Membership, Membership.user_id == TenancyTenant.user_id)
        .join(Role, Role.id == Membership.role_id)
        .where(
            TenancyTenant.tenancy_id == row.tenancy_id,
            Membership.agency_id == ctx.agency_id,
            Membership.status == "active",
            Role.key == "tenant",
        )
        .distinct()
    )
    return [u for u in rows.scalars() if u is not None]


async def landlords(ctx: Ctx, row: repo.InspectionRow) -> list[UUID]:
    rows = await ctx.db.execute(
        select(PropertyLandlord.user_id).where(PropertyLandlord.property_id == row.property_id)
    )
    return list(rows.scalars())


def _requester(row: repo.InspectionRow) -> list[UUID]:
    return [row.requested_by] if row.requested_by is not None else []


async def _send(
    ctx: Ctx,
    recipients: Iterable[UUID],
    type_: str,
    row: repo.InspectionRow,
    *,
    email_to: set[UUID] | None = None,
    **extra: str | None,
) -> list[PendingEmail]:
    return await notify(
        ctx, recipients, type_, CATEGORY, TARGET, row.id, email_to=email_to, **extra
    )


async def requested(ctx: Ctx, row: repo.InspectionRow) -> list[PendingEmail]:
    return await _send(ctx, [*(await _managers(ctx)), *(await landlords(ctx, row))], REQUESTED, row)


async def proposed(ctx: Ctx, row: repo.InspectionRow, type_: str) -> list[PendingEmail]:
    """A visit proposed for today or later (`proposed`), or moved (`rescheduled`): tenants
    (whose email says they can reply), landlords and the requester."""
    household = await tenants(ctx, row)
    pending = await _send(ctx, household, type_, row, reply="yes")
    others = [u for u in [*(await landlords(ctx, row)), *_requester(row)] if u not in household]
    return pending + await _send(ctx, others, type_, row)


async def cancelled(ctx: Ctx, row: repo.InspectionRow, *, declined: bool) -> list[PendingEmail]:
    household = [] if declined else await tenants(ctx, row)
    recipients = [*household, *(await landlords(ctx, row)), *_requester(row)]
    return await _send(ctx, recipients, CANCELLED, row)


async def reply(ctx: Ctx, row: repo.InspectionRow) -> list[PendingEmail]:
    """Emailed to the responsible manager (read-to-unread rule), in-app for landlords."""
    managers = await responsible(ctx, row)
    recipients = [*managers, *(await landlords(ctx, row))]
    waiting = await with_unread(ctx.db, REPLY, row.id, recipients)
    return await _send(
        ctx, recipients, REPLY, row, email_to={u for u in managers if u not in waiting}
    )


async def missed(ctx: Ctx, row: repo.InspectionRow) -> list[PendingEmail]:
    return await _send(ctx, await landlords(ctx, row), MISSED, row, email_to=set())


async def published(ctx: Ctx, row: repo.InspectionRow, *, shared: bool) -> list[PendingEmail]:
    pending = await _send(ctx, await landlords(ctx, row), REPORT_PUBLISHED, row)
    return pending + (await report_shared(ctx, row) if shared else [])


async def report_shared(ctx: Ctx, row: repo.InspectionRow) -> list[PendingEmail]:
    return await _send(ctx, await tenants(ctx, row), REPORT_SHARED, row)


async def _latest_publisher(ctx: Ctx, row: repo.InspectionRow) -> list[UUID]:
    publisher = (
        await ctx.db.execute(
            select(InspectionReport.published_by)
            .where(InspectionReport.inspection_id == row.id)
            .order_by(InspectionReport.version_no.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if publisher is not None and await is_active_holder(ctx.db, ctx.agency_id, publisher, MANAGE):
        return [publisher]
    return await responsible(ctx, row)


async def comment(
    ctx: Ctx, row: repo.InspectionRow, level: str, visibility: str
) -> list[PendingEmail]:
    """Tenant comments reach the managing side and landlords; landlord comments the managing
    side; managing-side comments the landlords, and the tenants when written for everyone.
    Landlord comments never reach tenants. Emails follow the read-to-unread rule."""
    if level == "tenant":
        recipients = [*(await _latest_publisher(ctx, row)), *(await landlords(ctx, row))]
    elif level == "landlord":
        recipients = await _latest_publisher(ctx, row)
    else:
        recipients = await landlords(ctx, row)
        if visibility == "everyone":
            recipients += await tenants(ctx, row)
    waiting = await with_unread(ctx.db, COMMENT, row.id, recipients)
    return await _send(
        ctx, recipients, COMMENT, row, email_to={u for u in recipients if u not in waiting}
    )


async def acknowledged(ctx: Ctx, row: repo.InspectionRow, version: int) -> list[PendingEmail]:
    publisher = (
        await ctx.db.execute(
            select(InspectionReport.published_by).where(
                InspectionReport.inspection_id == row.id, InspectionReport.version_no == version
            )
        )
    ).scalar_one()
    return await _send(ctx, [publisher], ACKNOWLEDGED, row, email_to=set())


async def compose(db: AsyncSession, job: PendingEmail, app_url: str) -> tuple[str, str] | None:
    """Subject = the in-app title; body: the title, the reply line for a tenant's proposed or
    moved visit, and the link (spec 9.2). None when the inspection is gone or purged."""
    found = (
        await db.execute(
            select(property_address_expr(), Inspection.reference_no, Inspection.purged_at)
            .join(Property, Property.id == Inspection.property_id)
            .where(Inspection.id == job.target_id)
        )
    ).one_or_none()
    if found is None or found[2] is not None:
        return None
    address, number, _ = found
    title = TITLES[job.type].format(address=address, reference=format_reference(TARGET, number))
    line = REPLY_LINE if job.extra.get("reply") else ""
    link = CASE_LINKS[TARGET].format(id=job.target_id)
    return title, f"{title}.\n\n{line}Sign in to see it: {app_url}{link}\n"


for _type in TYPES:
    register_composer(_type, compose)
