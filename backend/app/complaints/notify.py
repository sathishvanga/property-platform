"""Complaint notifications (spec 8a, section 9.1). Internal entries never notify the
complainant or landlords; landlords hear of a complaint only when it is submitted and closed,
matching their summary view (D14). The actor is never notified."""

from uuid import UUID

from sqlalchemy import select

from app.auth.deps import Ctx
from app.cases.notify import register_case_composers, with_unread
from app.cases.people import active_holders
from app.complaints import repository as repo
from app.complaints.models import Complaint
from app.issues import repository as issues_repo
from app.notifications.service import PendingEmail, notify
from app.properties.models import PropertyLandlord

CATEGORY = "complaints"
TARGET = "complaint"
SUBMITTED = "complaint.submitted"
UPDATED = "complaint.updated"
COMMENT = "complaint.comment"
ASSIGNED = "complaint.assigned"
INTERNAL_NOTE = "complaint.internal_note"
CLOSED = "complaint.closed"


async def _managers(ctx: Ctx) -> list[UUID]:
    holders = active_holders("complaints.manage", ctx.agency_id)
    return list((await ctx.db.execute(holders)).scalars())


async def _landlords(ctx: Ctx, row: repo.ComplaintRow) -> list[UUID]:
    rows = await ctx.db.execute(
        select(PropertyLandlord.user_id).where(PropertyLandlord.property_id == row.property_id)
    )
    return list(rows.scalars())


async def _complainant(ctx: Ctx, row: repo.ComplaintRow) -> list[UUID]:
    """The complainant while they can still see it (on the tenancy, spec 6.1)."""
    on = await issues_repo.is_tenant_of(ctx.db, row.tenancy_id, row.complainant_user_id)
    return [row.complainant_user_id] if on else []


async def _handler(ctx: Ctx, complaint_id: UUID) -> UUID | None:
    found = await ctx.db.execute(
        select(Complaint.handler_user_id).where(Complaint.id == complaint_id)
    )
    handler: UUID | None = found.scalar_one()
    return handler


async def _with_read_rule(
    ctx: Ctx, type_: str, row: repo.ComplaintRow, recipients: list[UUID]
) -> list[PendingEmail]:
    waiting = await with_unread(ctx.db, type_, row.id, recipients)
    email_to = {u for u in recipients if u not in waiting}
    return await notify(ctx, recipients, type_, CATEGORY, TARGET, row.id, email_to=email_to)


async def submitted(ctx: Ctx, row: repo.ComplaintRow) -> list[PendingEmail]:
    recipients = [*(await _managers(ctx)), *(await _landlords(ctx, row))]
    return await notify(ctx, recipients, SUBMITTED, CATEGORY, TARGET, row.id)


async def updated(ctx: Ctx, row: repo.ComplaintRow, update: repo.UpdateRow) -> list[PendingEmail]:
    """After a response, an internal note, a comment, a status change or a deadline change."""
    if update.kind == "internal_note":
        handler = await _handler(ctx, row.id)
        recipients = [handler] if handler is not None and handler in await _managers(ctx) else []
        return await notify(
            ctx, recipients, INTERNAL_NOTE, CATEGORY, TARGET, row.id, email_to=set()
        )
    if update.kind == "comment":
        handler = await _handler(ctx, row.id)
        managers = await _managers(ctx)
        recipients = [handler] if handler is not None and handler in managers else managers
        return await _with_read_rule(ctx, COMMENT, row, recipients)
    if update.visibility == "shared":
        return await _with_read_rule(ctx, UPDATED, row, await _complainant(ctx, row))
    return []  # pragma: no cover - handler changes notify through `assigned`


async def assigned(ctx: Ctx, complaint_id: UUID, handler: UUID) -> list[PendingEmail]:
    return await notify(ctx, [handler], ASSIGNED, CATEGORY, TARGET, complaint_id)


async def closed(ctx: Ctx, row: repo.ComplaintRow) -> list[PendingEmail]:
    recipients = [*(await _complainant(ctx, row)), *(await _landlords(ctx, row))]
    return await notify(ctx, recipients, CLOSED, CATEGORY, TARGET, row.id)


register_case_composers(
    TARGET, Complaint, (SUBMITTED, UPDATED, COMMENT, ASSIGNED, INTERNAL_NOTE, CLOSED)
)
