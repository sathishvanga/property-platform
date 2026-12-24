"""The operator console's workspace actions (spec 12, D30 to D35). Each write: the function
(which writes the `operator_actions` history row), one audit row with ids only, the commit,
then the account emails. A failed email never undoes the action."""

from datetime import UTC, datetime, timedelta
from math import ceil
from typing import Any, cast
from uuid import UUID

from sqlalchemy.exc import DBAPIError

from app.access.invites import invite_expires_at, invite_state
from app.access.schemas import InviteState
from app.access.service import IdentityMismatch, audit, provider_resend, resolve_invitee
from app.auth.idp import IdentityProvider
from app.core.account_email import send_account_emails
from app.core.config import Settings
from app.core.db_errors import raised_word
from app.core.email import EmailSender
from app.core.errors import Conflict, NotFound, ProblemError
from app.marketplace import moderation
from app.marketplace.operators import OperatorCtx
from app.platform import repository as repo
from app.platform.schemas import (
    AccountMembershipOut,
    AccountOut,
    OperatorActionOut,
    OperatorActivityItemOut,
    OperatorActivityOut,
    OperatorListingRefOut,
    OperatorOut,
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


CANNOT_INVITE = "This email can't be invited right now"
ADMIN_INVITE_GAP_MINUTES = 10  # the same wait as operator_resend_invite and every resend
ACTIVITY_PAGE = 50
# The audit actions the activity log shows. The same list as in migration 0024.
ACTIVITY_ACTIONS = (
    "operator.workspace_create",
    "operator.advertising_approve",
    "operator.advertising_refuse",
    "operator.workspace_suspend",
    "operator.workspace_reinstate",
    "operator.admin_invite",
    "operator.grant",
    "operator.revoke",
    "operator.account_lookup",
    "operator.invite_resend",
    "marketplace.take_down",
    "marketplace.restore",
    "marketplace.dismiss",
)


class NoChange(Conflict):
    type_ = "no-change"
    title = "Nothing to change"


class OutOfDate(Conflict):
    type_ = "out-of-date"
    title = "This page is out of date"


OPERATOR_TARGET_MESSAGE = (
    "A platform operator cannot be made an admin of an agency from the console. "
    "The agency's own admin can invite them."
)
SUSPENDED_WORKSPACE_MESSAGE = (
    "This workspace is suspended, so nobody can be invited into it. Reinstate it first."
)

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
    "operator_target": (Conflict, OPERATOR_TARGET_MESSAGE),
    "workspace_suspended": (Conflict, SUSPENDED_WORKSPACE_MESSAGE),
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
    rows = await repo.workspace_listings(ctx.db, workspace_id)
    why = await moderation.not_public(ctx.db, [row.slug for row in rows])
    listings = [
        OperatorListingRefOut(
            slug=row.slug,
            headline=row.headline,
            town=row.town,
            hidden=row.hidden_at is not None,
            not_public=why[row.slug],
        )
        for row in rows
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


async def _add_admin(
    ctx: OperatorCtx,
    idp: IdentityProvider,
    workspace_id: UUID,
    *,
    email: str,
    full_name: str,
    reason: str,
) -> tuple[str, str | None]:
    """Invite (or promote) the admin. Returns (their email, the account email owed to them:
    "workspace.made_admin", "access.invite", or None when the provider sent its own)."""
    email = email.strip().lower()
    try:
        person = await resolve_invitee(ctx.db, idp, email=email, full_name=full_name, send=True)
    except IdentityMismatch:
        raise Conflict(CANNOT_INVITE) from None
    result = await run(
        ctx,
        "SELECT operator_add_admin(:a, :u, :r, :n, :e)",
        a=workspace_id,
        u=person.user_id,
        r=reason,
        n=full_name,
        e=email,
    )
    await audit_action(ctx, "operator.admin_invite", "agency", workspace_id, result["action_id"])
    if result["active"]:
        return email, "workspace.made_admin"
    return email, "access.invite" if person.by_platform else None


async def _check_admin_target(ctx: OperatorCtx, email: str, people: list[dict[str, Any]]) -> None:
    """Refuse, before the identity provider is called, a person who is a platform operator
    (spec 12, D52) or whose admin invite here was sent in the last ten minutes (D53).
    `people` is the workspace's admins as `operator_workspace` gives them."""
    person = await repo.account(ctx.db, email.strip().lower())
    if person is None or person.erased:
        return
    if await repo.is_operator(ctx.db, person.id):
        raise refusal("operator_target")
    gap = datetime.now(UTC) - timedelta(minutes=ADMIN_INVITE_GAP_MINUTES)
    for row in people:
        sent = _when(row["invite_sent_at"])
        if (
            row["user_id"] == str(person.id)
            and (row["role"], row["status"]) == ("agency_admin", "pending")
            and sent is not None
            and sent > gap
        ):
            raise refusal("too_soon")


async def _finish_admin(
    ctx: OperatorCtx,
    sender: EmailSender,
    settings: Settings,
    workspace_id: UUID,
    email: str,
    owed: str | None,
) -> OperatorActionOut:
    detail = await workspace(ctx, workspace_id, settings.invite_valid_days)
    others = [p.email for p in detail.people if p.state == "active" and p.email != email]
    await ctx.db.commit()
    sent = failed = 0
    # The provider sent its own invite (nothing is owed), or the platform's is sent below.
    invite_sent: bool | None = None if owed == "workspace.made_admin" else True
    for type_, to in ((owed, [email]), ("workspace.admin_invited", others)):
        if type_ is not None:
            s, f = await send_account_emails(
                sender,
                type_,
                to,
                settings.app_base_url,
                invite_valid_days=settings.invite_valid_days,
            )
            sent, failed = sent + s, failed + f
            if type_ == "access.invite":
                invite_sent = s == 1
    return OperatorActionOut(
        workspace=detail, emails_sent=sent, emails_failed=failed, invite_email_sent=invite_sent
    )


async def add_admin(
    ctx: OperatorCtx,
    idp: IdentityProvider,
    sender: EmailSender,
    settings: Settings,
    workspace_id: UUID,
    *,
    email: str,
    full_name: str,
    reason: str,
) -> OperatorActionOut:
    """The recovery path for an agency without a working admin (spec 12, D33): an ordinary
    invite. Checked before any identity is created or any email is sent: the workspace exists,
    is an agency and is not suspended (D54); the person is not a platform operator (D52); and
    they were not sent this invite in the last ten minutes (D53). `operator_add_admin`
    checks all of it again under its locks."""
    data = await repo.call(ctx.db, "SELECT operator_workspace(:id)", id=workspace_id)
    if data is None:
        raise NotFound("not found")
    if data["kind"] != "agency":
        raise refusal("not_agency")
    if data["status"] != "active":
        raise refusal("workspace_suspended")
    await _check_admin_target(ctx, email, data["people"])
    address, owed = await _add_admin(
        ctx, idp, workspace_id, email=email, full_name=full_name, reason=reason
    )
    return await _finish_admin(ctx, sender, settings, workspace_id, address, owed)


async def create_agency(
    ctx: OperatorCtx,
    idp: IdentityProvider,
    sender: EmailSender,
    settings: Settings,
    *,
    name: str,
    public_label: str,
    admin_email: str,
    admin_full_name: str,
    reason: str,
) -> OperatorActionOut:
    """An agency made for someone (spec 12, D34): it waits for review like any other, and its
    first admin is invited the ordinary way. A platform operator cannot be that admin (D52):
    refused before anything is made."""
    await _check_admin_target(ctx, admin_email, [])
    created = await run(
        ctx, "SELECT operator_create_agency(:n, :l, :r)", n=name, l=public_label, r=reason
    )
    workspace_id = UUID(created["agency_id"])
    await audit_action(
        ctx, "operator.workspace_create", "agency", workspace_id, created["action_id"]
    )
    address, owed = await _add_admin(
        ctx, idp, workspace_id, email=admin_email, full_name=admin_full_name, reason=reason
    )
    return await _finish_admin(ctx, sender, settings, workspace_id, address, owed)


async def list_operators(ctx: OperatorCtx) -> list[OperatorOut]:
    return [
        OperatorOut(
            user_id=row.user_id,
            full_name=row.full_name,
            email=row.email,
            granted_at=row.created_at,
            granted_by=row.granted_by or "Command line",
            is_you=row.user_id == ctx.user_id,
        )
        for row in await repo.operators(ctx.db)
    ]


async def add_operator(
    ctx: OperatorCtx, sender: EmailSender, settings: Settings, *, email: str, reason: str
) -> list[OperatorOut]:
    """By the exact email of a person who has signed in (spec 12, D36)."""
    email = email.strip().lower()
    person = await repo.account(ctx.db, email)
    if person is None:
        raise refusal("no_account")
    action_id = await run(ctx, "SELECT operator_grant(:u, :r)", u=person.id, r=reason)
    await audit_action(ctx, "operator.grant", "user", person.id, action_id)
    out = await list_operators(ctx)
    await ctx.db.commit()
    await send_account_emails(sender, "operator.granted", [email], settings.app_base_url)
    return out


async def remove_operator(
    ctx: OperatorCtx, sender: EmailSender, settings: Settings, user_id: UUID, *, reason: str
) -> list[OperatorOut]:
    action_id = await run(ctx, "SELECT operator_revoke(:u, :r)", u=user_id, r=reason)
    await audit_action(ctx, "operator.revoke", "user", user_id, action_id)
    person = await repo.contact(ctx.db, user_id)
    out = await list_operators(ctx)
    await ctx.db.commit()
    await send_account_emails(
        sender, "operator.revoked", [person.email] if person else [], settings.app_base_url
    )
    return out


def _activity_item(row: dict[str, Any], headlines: dict[str, str]) -> OperatorActivityItemOut:
    """The audit log says `agency`; the console says workspace. A listing is known to the
    operator API by its slug, which the function gives as the label; it is shown by its
    headline while it is on the marketplace (spec 12, D94)."""
    target_type, target_id = row["target_type"], row["target_id"]
    if target_type == "agency":
        target_type = "workspace"
    elif target_type == "listing" and row["target_label"]:
        target_id = row["target_label"]
        row = row | {"target_label": headlines.get(target_id) or target_id}
    return OperatorActivityItemOut(**(row | {"target_type": target_type, "target_id": target_id}))


async def activity(
    ctx: OperatorCtx, *, action: str | None, operator: UUID | None, page: int
) -> OperatorActivityOut:
    data = await repo.call(
        ctx.db,
        "SELECT operator_activity(:action, :operator, :lim, :off)",
        action=action,
        operator=operator,
        lim=ACTIVITY_PAGE,
        off=(page - 1) * ACTIVITY_PAGE,
    )
    slugs = {r["target_label"] for r in data["items"] if r["target_type"] == "listing"} - {None}
    headlines = await repo.headlines(ctx.db, slugs)
    return OperatorActivityOut(
        items=[_activity_item(row, headlines) for row in data["items"]],
        page=page,
        total=data["total"],
        total_pages=max(1, ceil(data["total"] / ACTIVITY_PAGE)),
    )


async def lookup_account(ctx: OperatorCtx, email: str, valid_days: int) -> AccountOut:
    """Exact email only. Every lookup is audited with the user's id, never the email; a
    lookup that finds nothing is audited too (spec 12, D38)."""
    person = await repo.account(ctx.db, email.strip().lower())
    if person is None:
        await audit(
            ctx.db,
            agency_id=None,
            actor_user_id=ctx.user_id,
            action="operator.account_lookup",
            outcome="allowed",
            metadata={"found": False},
        )
        await ctx.db.commit()
        return AccountOut(found=False)
    rows = await repo.call(ctx.db, "SELECT operator_account(:u)", u=person.id)
    await audit_action(ctx, "operator.account_lookup", "user", person.id)
    await ctx.db.commit()
    now, memberships = datetime.now(UTC), []
    for m in rows:
        sent = _when(m["invite_sent_at"])
        changed = _when(m["status_changed_at"]) or now
        invited = m["status"] == "pending" and sent is not None
        state = cast(InviteState, invite_state(m["status"], sent, now=now, valid_days=valid_days))
        memberships.append(
            AccountMembershipOut(
                membership_id=m["membership_id"],
                workspace_id=m["workspace_id"],
                workspace_name=m["workspace_name"],
                workspace_kind=m["workspace_kind"],
                workspace_status=m["workspace_status"],
                role=m["role"],
                state=state,
                invited_at=sent if m["status"] == "pending" else None,
                invite_expires_at=invite_expires_at(m["status"], sent, valid_days),
                since=sent if invited and sent is not None else changed,
                # Nobody is invited into a suspended workspace (spec 12, D54).
                can_resend=state in ("invited", "invite_expired")
                and not person.erased
                and m["workspace_status"] == "active",
            )
        )
    return AccountOut(
        found=True,
        user_id=person.id,
        full_name=None if person.erased else person.full_name,
        last_sign_in_at=person.last_login_at,
        erased=person.erased,
        memberships=memberships,
    )


async def resend_invite(
    ctx: OperatorCtx,
    idp: IdentityProvider,
    sender: EmailSender,
    settings: Settings,
    membership_id: UUID,
) -> bool:
    """The one thing an operator can do from the account lookup: send again an invite that is
    Invited or Invite expired. Same two delivery paths as the workspace's own resend. True
    when the email really went (the provider's, or the platform's handed to the sender)."""
    user_id = await run(ctx, "SELECT operator_resend_invite(:m)", m=membership_id)
    person = await repo.contact(ctx.db, user_id)
    if person is None:  # erased: there is nobody to send it to
        raise refusal("not_pending")
    await audit_action(ctx, "operator.invite_resend", "membership", membership_id)
    by_platform = person.signed_in_before or not await provider_resend(idp, person.email)
    await ctx.db.commit()
    if not by_platform:
        return True
    sent, _ = await send_account_emails(
        sender,
        "access.invite",
        [person.email],
        settings.app_base_url,
        invite_valid_days=settings.invite_valid_days,
    )
    return sent == 1
