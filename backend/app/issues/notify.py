"""Issue notifications (spec 8a, section 9.1). Followers of an issue: the tenants of its
tenancy, the landlords of its property, its handler, and every managing-side member who has
written on it; with no handler and no managing-side writer, every holder of `issues.manage`.
The actor is never notified (the shared service drops them)."""

from uuid import UUID

from sqlalchemy import select

from app.auth.deps import Ctx
from app.cases.notify import register_case_composers, with_unread
from app.cases.people import active_holders
from app.issues import repository as repo
from app.issues.models import Issue, IssueUpdate
from app.issues.service import STATUS_LABELS
from app.notifications.service import PendingEmail, notify
from app.properties.models import PropertyLandlord
from app.tenancies.models import TenancyTenant

CATEGORY = "issues"
TARGET = "issue"
REPORTED = "issue.reported"
STATUS_CHANGED = "issue.status_changed"
UPDATED = "issue.updated"
ASSIGNED = "issue.assigned"


async def _managers(ctx: Ctx) -> list[UUID]:
    return list((await ctx.db.execute(active_holders("issues.manage", ctx.agency_id))).scalars())


async def _tenants(ctx: Ctx, row: repo.IssueRow) -> list[UUID]:
    if row.tenancy_id is None:
        return []
    rows = await ctx.db.execute(
        select(TenancyTenant.user_id).where(
            TenancyTenant.tenancy_id == row.tenancy_id, TenancyTenant.user_id.is_not(None)
        )
    )
    return [u for u in rows.scalars() if u is not None]


async def _landlords(ctx: Ctx, row: repo.IssueRow) -> list[UUID]:
    rows = await ctx.db.execute(
        select(PropertyLandlord.user_id).where(PropertyLandlord.property_id == row.property_id)
    )
    return list(rows.scalars())


async def followers(ctx: Ctx, row: repo.IssueRow) -> list[UUID]:
    managers = set(await _managers(ctx))
    writers = await ctx.db.execute(
        select(IssueUpdate.author_user_id).where(IssueUpdate.issue_id == row.id).distinct()
    )
    managing = {u for u in writers.scalars() if u in managers}
    handler = await ctx.db.execute(select(Issue.handler_user_id).where(Issue.id == row.id))
    handler_id = handler.scalar_one()
    if handler_id is not None and handler_id in managers:
        managing.add(handler_id)
    if not managing:
        managing = managers
    return [*(await _tenants(ctx, row)), *(await _landlords(ctx, row)), *sorted(managing)]


async def reported(ctx: Ctx, row: repo.IssueRow) -> list[PendingEmail]:
    """Every holder of `issues.manage` and the landlords; the tenants too when the managing
    side recorded it."""
    recipients = [*(await _managers(ctx)), *(await _landlords(ctx, row))]
    if ctx.has("issues.manage"):
        recipients += await _tenants(ctx, row)
    return await notify(ctx, recipients, REPORTED, CATEGORY, TARGET, row.id)


async def updated(ctx: Ctx, row: repo.IssueRow, update: repo.UpdateRow) -> list[PendingEmail]:
    """A status change (reopening included) emails every follower with the new status; a
    comment emails only followers without an unread `issue.updated` entry for the issue."""
    recipients = await followers(ctx, row)
    if update.kind == "status_change" and update.to_status is not None:
        status = STATUS_LABELS[update.to_status]
        return await notify(
            ctx, recipients, STATUS_CHANGED, CATEGORY, TARGET, row.id, status=status
        )
    waiting = await with_unread(ctx.db, UPDATED, row.id, recipients)
    email_to = {u for u in recipients if u not in waiting}
    return await notify(ctx, recipients, UPDATED, CATEGORY, TARGET, row.id, email_to=email_to)


async def assigned(ctx: Ctx, issue_id: UUID, handler: UUID) -> list[PendingEmail]:
    return await notify(ctx, [handler], ASSIGNED, CATEGORY, TARGET, issue_id)


register_case_composers(TARGET, Issue, (REPORTED, STATUS_CHANGED, UPDATED, ASSIGNED))
