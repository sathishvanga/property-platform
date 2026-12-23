"""Member actions added with People (spec 12, D22, D25, D26): restore, change role, leave and
resend all pending. Removal and the single resend stay in `access.service`."""

from uuid import UUID

from sqlalchemy import text

from app.access import invites
from app.access import repository as repo
from app.access.models import MembershipStatus
from app.access.schemas import ResendPendingOut
from app.access.service import audit, deliver_invite, lock_agency_members, send_invite_again
from app.auth.deps import Ctx
from app.auth.idp import IdentityProvider
from app.core.errors import Conflict, Forbidden, NotFound, ProblemError

LAST_ADMIN_MESSAGE = "An agency must keep at least one active admin."
NOT_REMOVED_MESSAGE = "Only access that was removed can be restored."
ERASED_MESSAGE = "This person's data has been erased, so their access cannot be restored."
ROLE_NOT_ACTIVE_MESSAGE = "Only an active team member's role can be changed."
SAME_ROLE_MESSAGE = "This person already has that role."
NOT_TEAM_MESSAGE = "Only team members can leave. Ask the agency to remove your access."
OTHER_WORKSPACE_MESSAGE = "You are now in a different workspace. Reload the page and try again."
RESEND_BATCH = 50


async def _require_another_admin(ctx: Ctx) -> None:
    """Call it under the agency lock: the count is only true while nobody else can change it."""
    if await repo.count_active_admins(ctx.db, ctx.agency_id) <= 1:
        raise Conflict(LAST_ADMIN_MESSAGE)


async def _member(ctx: Ctx, membership_id: UUID) -> repo.MemberRow:
    member = await repo.get_member(ctx.db, membership_id)
    if member is None:  # pragma: no cover - the row was just written in this transaction
        raise RuntimeError("member not visible")
    return member


async def restore_member(ctx: Ctx, idp: IdentityProvider, membership_id: UUID) -> repo.MemberRow:
    """Removed access becomes a new invite; nobody gets access back silently (spec 12, D25).
    The workspace lock is taken first, so the person cannot end up with both team roles and
    the daily cap holds under requests at the same moment (D50)."""
    probe = await repo.get_membership(ctx.db, membership_id)
    # RLS also shows the caller's own memberships in other agencies; never act on those here.
    if probe is None or probe.agency_id != ctx.agency_id:
        raise NotFound("member not found")
    invites.require_row_permission(ctx, probe.role_key, "staff.invite")
    await lock_agency_members(ctx)
    m = await repo.get_membership(ctx.db, membership_id, for_update=True)
    if m is None:  # pragma: no cover - memberships are never deleted
        raise NotFound("member not found")
    if m.status != MembershipStatus.removed:
        raise Conflict(NOT_REMOVED_MESSAGE)
    person = await repo.invitee_by_id(ctx.db, m.user_id)
    if person is None or person.erased:
        raise Conflict(ERASED_MESSAGE)
    if m.role_key in invites.TEAM_ROLES and await repo.team_role_of(
        ctx.db, ctx.agency_id, m.user_id
    ):
        raise Conflict(invites.ON_TEAM_MESSAGE)
    await send_invite_again(ctx, idp, m)
    await repo.set_membership_status(ctx.db, m.id, MembershipStatus.pending)
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action="member.restore",
        outcome="allowed",
        target_type="membership",
        target_id=str(m.id),
        metadata={"sent": True},
    )
    return await _member(ctx, m.id)


async def change_role(ctx: Ctx, membership_id: UUID, role_key: str) -> repo.MemberRow:
    """Admin to staff or staff to admin. A membership's role never changes, so this ends one
    membership and grants the other, in one transaction under the agency lock (spec 12, D26)."""
    if not (ctx.has("staff.invite") and ctx.has("staff.remove")):
        raise Forbidden("you cannot change team roles")
    await lock_agency_members(ctx)
    m = await repo.get_membership(ctx.db, membership_id, for_update=True)
    if m is None or m.agency_id != ctx.agency_id or m.status == MembershipStatus.removed:
        raise NotFound("member not found")
    if m.role_key not in invites.TEAM_ROLES or m.status != MembershipStatus.active:
        raise Conflict(ROLE_NOT_ACTIVE_MESSAGE)
    if m.role_key == role_key:
        raise Conflict(SAME_ROLE_MESSAGE)
    if m.role_key == "agency_admin":
        await _require_another_admin(ctx)
    await repo.set_membership_status(ctx.db, m.id, MembershipStatus.removed)
    new_id = await repo.grant_active_membership(
        ctx.db,
        agency_id=ctx.agency_id,
        user_id=m.user_id,
        role_key=role_key,
        invited_by=ctx.user_id,
    )
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action="member.role_change",
        outcome="allowed",
        target_type="membership",
        target_id=str(m.id),
        metadata={"from": m.role_key, "to": role_key, "membership_id": str(new_id)},
    )
    return await _member(ctx, new_id)


async def leave(ctx: Ctx, workspace_id: UUID) -> None:
    """A team member ends their own access. Landlords and tenants are on records the agency
    keeps, so they ask the agency instead.

    `workspace_id` is the workspace the page showed when Leave was pressed. It never chooses
    what is left (that is always the session's open workspace): it only stops the request
    when the person has since switched workspace in another tab (spec 12, D61)."""
    if workspace_id != ctx.agency_id:
        raise Conflict(OTHER_WORKSPACE_MESSAGE)
    if ctx.role_key not in invites.TEAM_ROLES:
        raise Conflict(NOT_TEAM_MESSAGE)
    await lock_agency_members(ctx)
    if ctx.role_key == "agency_admin":
        await _require_another_admin(ctx)
    await repo.set_membership_status(ctx.db, ctx.membership_id, MembershipStatus.removed)
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action="member.leave",
        outcome="allowed",
        target_type="membership",
        target_id=str(ctx.membership_id),
    )


async def resend_pending(ctx: Ctx, idp: IdentityProvider, group: str) -> ResendPendingOut:
    """Send a new invite to everyone in the group who is Invited or Invite expired: at most 50
    a call, oldest first, skipping anyone sent to inside the gap (spec 12, D22). People added
    without an invite are never included. The rows are locked, so two presses at once cannot
    both send to the same person."""
    roles = invites.GROUP_ROLES[group]
    invites.require_row_permission(ctx, roles[0], "staff.invite")
    rules = ctx.invite_rules
    await lock_agency_members(ctx)  # before any row lock, as everywhere (spec 12, D50)
    rows = await ctx.db.execute(
        text(
            "SELECT m.id FROM memberships m JOIN roles r ON r.id = m.role_id "
            "WHERE m.agency_id = :a AND r.key = ANY(:roles) AND m.status = 'pending' "
            "AND m.invite_sent_at IS NOT NULL ORDER BY m.invite_sent_at, m.id LIMIT :lim "
            "FOR UPDATE OF m"
        ),
        {"a": ctx.agency_id, "roles": roles, "lim": RESEND_BATCH},
    )
    membership_ids = [r[0] for r in rows]
    left = rules.daily_cap - await invites.invites_sent_today(ctx.db, ctx.agency_id)
    sent = skipped = failed = 0
    for membership_id in membership_ids:
        m = await repo.get_membership(ctx.db, membership_id)
        if m is None or m.status != MembershipStatus.pending:
            continue  # changed while this request waited for the lock
        if invites.sent_recently(m.invite_sent_at, rules.resend_gap_minutes):
            skipped += 1
            continue
        if left <= 0:
            failed += 1
            continue
        try:
            await deliver_invite(ctx, idp, m)
        except ProblemError:  # the provider refused or was unavailable for this person
            failed += 1
            continue
        sent += 1
        left -= 1
        await audit(
            ctx.db,
            agency_id=ctx.agency_id,
            actor_user_id=ctx.user_id,
            action="member.resend_invite",
            outcome="allowed",
            target_type="membership",
            target_id=str(m.id),
            metadata={"sent": True},
        )
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action="member.resend_pending",
        outcome="allowed",
        metadata={"group": group, "sent_count": sent, "skipped": skipped, "failed": failed},
    )
    return ResendPendingOut(sent=sent, skipped=skipped, failed=failed)
