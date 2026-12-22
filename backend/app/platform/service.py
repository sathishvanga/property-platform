"""The operator console's workspace actions (spec 12, D30 to D35). Each write: the function
(which writes the `operator_actions` history row), one audit row with ids only, the commit,
then the account emails. A failed email never undoes the action."""

from datetime import UTC, datetime
from math import ceil
from typing import Any, cast
from uuid import UUID

from sqlalchemy.exc import DBAPIError

from app.access.invites import invite_state
from app.access.schemas import InviteState
from app.access.service import audit
from app.core.account_email import send_account_emails
from app.core.config import Settings
from app.core.db_errors import raised_word
from app.core.email import EmailSender
from app.core.errors import Conflict, NotFound, ProblemError
from app.marketplace import moderation
from app.marketplace.operators import OperatorCtx
from app.platform import repository as repo
from app.platform.schemas import (
    OperatorActionOut,
    OperatorListingRefOut,
    OperatorPersonOut,
    OperatorWorkspaceOut,
    OperatorWorkspacesOut,
    OverviewOut,
    StatusCounts,
)

PAGE_SIZE = 25
PRIVATE_LANDLORD_MESSAGE = (
    "This workspace advertises as Private landlord, which needs no review, so there is "
    "nothing to refuse. Suspend the workspace if it must stop advertising."
)


class NoChange(Conflict):
    type_ = "no-change"
    title = "Nothing to change"


class OutOfDate(Conflict):
    type_ = "out-of-date"
    title = "This page is out of date"


# The refusal words the operator functions raise (SQLSTATE P0001) and their answers.
REFUSALS: dict[str, tuple[type[ProblemError], str]] = {
    "not_found": (NotFound, "not found"),
    "no_change": (NoChange, "Nothing to change: the workspace is already in that state."),
    "stale_state": (
        OutOfDate,
        "The name shown on listings changed while you were reading. Reload and look again.",
    ),
    "private_landlord": (Conflict, PRIVATE_LANDLORD_MESSAGE),
    "not_agency": (Conflict, "Only an agency can be given an admin."),
    "already_admin": (Conflict, "This person is already an admin of this agency."),
    "not_pending": (Conflict, "This membership is not waiting for an invite."),
    "too_soon": (Conflict, "An invite was sent to this person in the last 10 minutes."),
    "no_account": (Conflict, "No account uses this email. The person must sign in once first."),
    "already_operator": (Conflict, "This person is already an operator."),
    "not_operator": (NotFound, "not found"),
    "self": (Conflict, "You cannot remove yourself."),
    "last_operator": (Conflict, "The last operator cannot be removed."),
}


def refusal(word: str) -> ProblemError:
    """A new answer for a refusal word."""
    kind, message = REFUSALS[word]
    return kind(message)


async def run(ctx: OperatorCtx, sql: str, **params: Any) -> Any:
    """`repo.call` for a function that can refuse: the refusal word becomes its answer."""
    try:
        return await repo.call(ctx.db, sql, **params)
    except DBAPIError as exc:
        word = raised_word(exc)
        if word not in REFUSALS:
            raise
        raise refusal(word) from exc


async def audit_action(
    ctx: OperatorCtx, action: str, target_type: str, target_id: object, action_id: object = None
) -> None:
    """One audit row with no agency and ids only (spec 12, D32): the reason stays in
    `operator_actions`, which only operators read."""
    await audit(
        ctx.db,
        agency_id=None,
        actor_user_id=ctx.user_id,
        action=action,
        outcome="allowed",
        target_type=target_type,
        target_id=str(target_id),
        metadata={"action_id": str(action_id)} if action_id else None,
    )


async def overview(ctx: OperatorCtx) -> OverviewOut:
    counts = await repo.call(ctx.db, "SELECT operator_overview()")
    reports = await moderation.report_groups(ctx.db, 1)
    return OverviewOut(
        agencies=StatusCounts(
            active=counts["agencies_active"], suspended=counts["agencies_suspended"]
        ),
        landlords=StatusCounts(
            active=counts["landlords_active"], suspended=counts["landlords_suspended"]
        ),
        waiting_to_advertise=counts["waiting_to_advertise"],
        open_report_listings=reports.total,
        new_7_days=counts["new_7_days"],
        new_30_days=counts["new_30_days"],
    )


async def workspaces(
    ctx: OperatorCtx,
    *,
    q: str | None,
    kind: str | None,
    status: str | None,
    advertising: str | None,
    created_days: int | None,
    page: int,
) -> OperatorWorkspacesOut:
    data = await repo.call(
        ctx.db,
        "SELECT operator_workspaces(:q, :kind, :status, :advertising, :days, :lim, :off)",
        q=q,
        kind=kind,
        status=status,
        advertising=advertising,
        days=created_days,
        lim=PAGE_SIZE,
        off=(page - 1) * PAGE_SIZE,
    )
    return OperatorWorkspacesOut(
        items=data["items"],
        page=page,
        total=data["total"],
        total_pages=max(1, ceil(data["total"] / PAGE_SIZE)),
    )


def _when(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


async def workspace(ctx: OperatorCtx, workspace_id: UUID, valid_days: int) -> OperatorWorkspaceOut:
    data = await repo.call(ctx.db, "SELECT operator_workspace(:id)", id=workspace_id)
    if data is None:
        raise NotFound("not found")
    now = datetime.now(UTC)
    people = [
        OperatorPersonOut(
            user_id=p["user_id"],
            full_name=p["full_name"],
            email=p["email"],
            role=p["role"],
            state=cast(
                InviteState,
                invite_state(
                    p["status"], _when(p["invite_sent_at"]), now=now, valid_days=valid_days
                ),
            ),
        )
        for p in data.pop("people")
    ]
    listings = [
        OperatorListingRefOut(
            slug=row.slug, headline=row.headline, town=row.town, hidden=row.hidden_at is not None
        )
        for row in await repo.workspace_listings(ctx.db, workspace_id)
    ]
    return OperatorWorkspaceOut(**data, people=people, listings=listings)


# decision or action -> (audit action, email type)
_ACTIONS = {
    "approve": ("operator.advertising_approve", "advertising.approved"),
    "refuse": ("operator.advertising_refuse", "advertising.refused"),
    "suspend": ("operator.workspace_suspend", "workspace.suspended"),
    "reinstate": ("operator.workspace_reinstate", "workspace.reinstated"),
}


async def workspace_action(
    ctx: OperatorCtx,
    sender: EmailSender,
    settings: Settings,
    workspace_id: UUID,
    *,
    action: str,
    reason: str,
    label: str | None = None,
) -> OperatorActionOut:
    """Approve, refuse, suspend or reinstate. Commits, then emails the people who run the
    workspace. The reason of a refusal or suspension is stored on the workspace for them to
    read in the app; it is never put in an email."""
    audit_as, email_type = _ACTIONS[action]
    action_id = await run(
        ctx,
        "SELECT operator_workspace_action(:id, :action, :reason, :label)",
        id=workspace_id,
        action=action,
        reason=reason,
        label=label,
    )
    await audit_action(ctx, audit_as, "agency", workspace_id, action_id)
    detail = await workspace(ctx, workspace_id, settings.invite_valid_days)
    recipients = [p.email for p in detail.people if p.state == "active"]
    await ctx.db.commit()
    sent, failed = await send_account_emails(sender, email_type, recipients, settings.app_base_url)
    return OperatorActionOut(workspace=detail, emails_sent=sent, emails_failed=failed)
