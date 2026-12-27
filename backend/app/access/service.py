import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from uuid import UUID

from botocore.exceptions import BotoCoreError, ClientError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.access import invites
from app.access import repository as repo
from app.access.models import MembershipStatus
from app.access.repository import ADMIN_FLOOR_PERMISSION
from app.auth.idp import CreatedUser, IdentityProvider
from app.core.db import set_db_scope
from app.core.errors import Conflict, NotFound, ServiceUnavailable
from app.core.request_context import get_request_info

if TYPE_CHECKING:
    from app.auth.deps import Ctx

log = logging.getLogger(__name__)

# Roles that are granted deliberately (through an invite or the workspace function), never as a
# side effect: `grant_membership` refuses them. Not an authorization gate.
ELEVATED_ROLES = frozenset({"agency_admin", "agency_staff", "owner_landlord"})
# Migration 0012: a landlord in an agency may add properties and run listings, but only for the
# properties they are a landlord of. Each agency-wide permission maps to its `_own` variant.
OWN_PERMISSIONS = {
    "properties.manage": "properties.manage_own",
    "listings.manage": "listings.manage_own",
}
# Held only in an agency: in a self-managed workspace the owner already manages every property
# and co-owners keep the rights they had (spec 2026-12-15: private-landlord workspaces unchanged).
AGENCY_ONLY_PERMISSIONS = frozenset(OWN_PERMISSIONS.values())


@dataclass(frozen=True)
class LoginResult:
    user: repo.UserRow
    memberships: list[repo.MembershipRow]
    activated: list[UUID]


@dataclass(frozen=True)
class ActiveMembership:
    membership_id: UUID
    agency_id: UUID
    agency_name: str
    agency_kind: str
    role_key: str
    permissions: frozenset[str]
    agency_status: str = "active"  # "active" | "suspended"


async def complete_login(
    session: AsyncSession,
    *,
    sub: str,
    email: str,
    full_name: str,
    email_verified: bool = False,
    invite_valid_days: int = 7,
) -> LoginResult:
    """The only path that refreshes profile fields from identity-provider claims.

    An invite becomes access here only at the person's first ever sign-in, and only when it
    is the one invite waiting for them (spec 12, D51): the usual arrival of someone who was
    just invited. In every other case nothing is activated: the person is shown their
    invites and presses Accept. So nobody can put a workspace into another person's account
    by inviting them."""
    user = await repo.find_or_create_user(
        session, sub=sub, email=email, full_name=full_name, email_verified=email_verified
    )
    before = await repo.invitee_by_id(session, user.id)
    first_sign_in = before is not None and not before.signed_in_before
    user = await repo.refresh_profile(
        session, user.id, email=email, full_name=full_name, email_verified=email_verified
    )
    await repo.touch_last_login(session, user.id)
    await set_db_scope(session, user_id=user.id)
    activated: list[tuple[UUID, UUID]] = []
    if first_sign_in:
        waiting = invites.open_invites(
            await repo.list_user_memberships(session, user.id), invite_valid_days
        )
        if len(waiting) == 1:
            activated = await activate_invites(
                session, user.id, valid_days=invite_valid_days, only=waiting[0].id
            )
    memberships = [
        m
        for m in await repo.list_user_memberships(session, user.id)
        if m.status == MembershipStatus.active
    ]
    return LoginResult(
        user=user, memberships=memberships, activated=[m_id for m_id, _ in activated]
    )


async def activate_invites(
    session: AsyncSession, user_id: UUID, *, valid_days: int, only: UUID | None = None
) -> list[tuple[UUID, UUID]]:
    """Turn the person's unexpired invites into access, all of them or just `only`: for the
    Accept button, and at a first sign-in with one invite waiting (spec 12, D21 and D51).
    Returns (membership_id, agency_id) pairs. Leaves the session scoped to the last agency
    written to."""
    await set_db_scope(session, user_id=user_id)
    activated = await repo.activate_pending(session, user_id, valid_days, only=only)
    for membership_id, agency_id in activated:
        await set_db_scope(session, agency_id=agency_id)
        await audit(
            session,
            agency_id=agency_id,
            actor_user_id=user_id,
            action="membership.activate",
            outcome="allowed",
            target_type="membership",
            target_id=str(membership_id),
        )
    return activated


async def load_active_membership(
    session: AsyncSession, *, user_id: UUID, membership_id: UUID
) -> ActiveMembership | None:
    await set_db_scope(session, user_id=user_id)
    m = await repo.get_membership(session, membership_id)
    if m is None or m.user_id != user_id or m.status != MembershipStatus.active:
        return None
    perms = await repo.permissions_for_role(session, m.role_key)
    if m.agency_kind != "agency":
        perms = perms - AGENCY_ONLY_PERMISSIONS
    return ActiveMembership(
        m.id,
        m.agency_id,
        m.agency_name,
        m.agency_kind,
        m.role_key,
        perms,
        agency_status=m.agency_status,
    )


async def audit(
    session: AsyncSession,
    *,
    agency_id: UUID | None,
    actor_user_id: UUID | None,
    action: str,
    outcome: str,
    target_type: str | None = None,
    target_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> None:
    info = get_request_info()
    await repo.insert_audit(
        session,
        agency_id=agency_id,
        actor_user_id=actor_user_id,
        action=action,
        outcome=outcome,
        target_type=target_type,
        target_id=target_id,
        request_id=info.request_id if info else None,
        metadata=metadata,
    )


# Permanent provider rejections: retrying will not help, so they are 409, not 503.
_PERMANENT_IDP_ERRORS = {
    "UnsupportedUserStateException": "this person already has an account and can sign in",
    "UserNotFoundException": "the invited account no longer exists",
}


# Every provider call here is part of sending an invite, and comes before the commit: the refusal
# rolls back whatever the request had written.
INVITE_NOT_SENT = (
    "We could not send the invite just now. Nothing was saved. Please try again in a few minutes."
)


@asynccontextmanager
async def _idp_errors() -> AsyncIterator[None]:
    try:
        yield
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code")
        if code in _PERMANENT_IDP_ERRORS:
            log.warning(
                "identity provider rejected request", extra={"fields": {"error_code": code}}
            )
            raise Conflict(_PERMANENT_IDP_ERRORS[code]) from exc
        log.error(
            "identity provider call failed", extra={"fields": {"error_type": type(exc).__name__}}
        )
        raise ServiceUnavailable(INVITE_NOT_SENT) from exc
    except BotoCoreError as exc:
        # Provider text can contain addresses; log the type only.
        log.error(
            "identity provider call failed", extra={"fields": {"error_type": type(exc).__name__}}
        )
        raise ServiceUnavailable(INVITE_NOT_SENT) from exc


async def _membership_in_agency(
    ctx: "Ctx", membership_id: UUID, *, for_update: bool = False
) -> repo.MembershipRow:
    m = await repo.get_membership(ctx.db, membership_id, for_update=for_update)
    # RLS also shows the caller's own memberships in other agencies; never act on those here.
    if m is None or m.agency_id != ctx.agency_id or m.status == MembershipStatus.removed:
        raise NotFound(invites.GONE_MESSAGE)
    return m


def identity_matches_email(created: CreatedUser, email: str) -> bool:
    """A pre-existing provider identity may be attached only if its email is verified and is
    the address being invited. New identities always match."""
    return not created.existed or (
        created.email_verified and created.email.strip().lower() == email.strip().lower()
    )


async def provider_resend(idp: IdentityProvider, email: str) -> bool:
    """True when the provider sent a new temporary password. False when the identity has
    already chosen its own password: the provider cannot invite it again, so the caller sends
    the platform's email instead."""
    async with _idp_errors():
        try:
            await idp.resend_invite(email)
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") == "UnsupportedUserStateException":
                return False
            raise
    return True


@dataclass(frozen=True)
class ResolvedInvitee:
    user_id: UUID
    existing_identity: bool
    by_platform: bool  # the platform's invite email is owed: send it after the commit


class IdentityMismatch(Exception):
    """The provider holds this email for an identity that must not be attached: its email is
    unverified or differs from the invited address."""


async def resolve_invitee(
    db: AsyncSession, idp: IdentityProvider, *, email: str, full_name: str, send: bool
) -> ResolvedInvitee:
    """Find or create the person behind an invited email and start the right delivery
    (spec 12, D19). Used by every invite, the workspace's and the operator's.

    - Signed in before: no provider call; the platform's email is owed.
    - Added without an invite (`send` is false): no provider call either. An email the
      platform has never seen gets a row with no sign-in identity (D49); the identity is
      made when an invite is first really sent (`deliver_invite`, or this function with
      `send`).
    - Never seen: the provider creates the identity and emails a temporary password.
    - Known to the provider but never signed in here: the provider is asked for a new
      temporary password; if it cannot (the identity chose its own password), the platform's
      email is owed."""
    known = await repo.invitee_by_email(db, email)
    if known is not None and known.signed_in_before:
        return ResolvedInvitee(known.id, existing_identity=True, by_platform=send)
    if not send:
        user_id = known.id if known is not None else await repo.create_unlinked_user(db, email)
        return ResolvedInvitee(user_id, existing_identity=known is not None, by_platform=False)
    async with _idp_errors():
        created = await idp.create_user(email, full_name, send_invite=True)
    if not identity_matches_email(created, email):
        raise IdentityMismatch
    user = await repo.find_or_create_user(
        db, sub=created.sub, email=email, full_name=full_name, email_verified=True
    )
    by_platform = created.existed and not await provider_resend(idp, email)
    return ResolvedInvitee(user.id, existing_identity=created.existed, by_platform=by_platform)


@dataclass(frozen=True)
class Invited:
    member: repo.MemberRow
    # An invite email was started in this call: sent by the provider, or queued for the
    # platform's sender until the commit. False when the person was only added, already has
    # the access, or was sent this invite inside the resend gap.
    sent: bool


async def invite_member(
    ctx: "Ctx",
    idp: IdentityProvider,
    *,
    email: str,
    full_name: str,
    role_key: str,
    send_invite: bool = True,
) -> repo.MemberRow:
    """`invite_and_report` for the callers that only need the row."""
    invited = await invite_and_report(
        ctx, idp, email=email, full_name=full_name, role_key=role_key, send_invite=send_invite
    )
    return invited.member


async def invite_and_report(
    ctx: "Ctx",
    idp: IdentityProvider,
    *,
    email: str,
    full_name: str,
    role_key: str,
    send_invite: bool = True,
) -> Invited:
    """The one function every workspace invite passes through: the members route, the
    landlord on the property form and tenancy activation (spec 12, D19 to D24). The platform's
    email, when owed, is queued until the commit (`invites.send_queued_invite_emails`).
    `send_invite=False` adds the person with no email.

    Nothing is sent to someone who already has this access, or who was sent this invite
    inside the resend gap (D22): the form cannot be used to send one person email after
    email.

    The answer carries only what the caller typed until the person accepts (D47): it is the
    same for an email the platform knows and for one it has never seen. It also says whether
    an invite email was started (D63), which is the caller's own doing and says nothing
    about the person."""
    email = email.strip().lower()
    # The lock every membership change of the workspace takes, for every role (spec 12, D50).
    # Two invites of one person to the two team roles at the same moment must not both pass
    # the check below, and two requests at once must not both pass the resend gap or the
    # daily cap. Held across the provider call, so a workspace's invites go one at a time.
    await lock_agency_members(ctx)
    known = await repo.invitee_by_email(ctx.db, email)
    return await _invite(
        ctx,
        idp,
        known=known,
        email=email,
        typed_name=full_name,
        typed_email=email,
        role_key=role_key,
        send_invite=send_invite,
    )


async def invite_listed_person(
    ctx: "Ctx", idp: IdentityProvider, *, user_id: UUID, role_key: str
) -> repo.MemberRow:
    """Invite, in another role, someone the workspace already lists but who has not accepted
    here (a landlord added without an invite who is now a tenant of a tenancy being
    activated). Access is never given to such a person directly: they get an invite like
    anyone else, and the workspace goes on reading only what it typed (spec 12, D47)."""
    await lock_agency_members(ctx)
    known = await repo.invitee_by_id(ctx.db, user_id)
    if known is None or known.erased:
        raise NotFound(invites.GONE_MESSAGE)
    typed_name, typed_email = await repo.shown_person(ctx.db, ctx.agency_id, user_id)
    invited = await _invite(
        ctx,
        idp,
        known=known,
        email=known.email.strip().lower(),
        typed_name=typed_name,
        typed_email=typed_email,
        role_key=role_key,
        send_invite=True,
    )
    return invited.member


async def _invite(
    ctx: "Ctx",
    idp: IdentityProvider,
    *,
    known: repo.Invitee | None,
    email: str,
    typed_name: str,
    typed_email: str,
    role_key: str,
    send_invite: bool,
) -> Invited:
    """`email` is where the invite goes (the account's address for a person found by id);
    `typed_name` and `typed_email` are what the workspace typed and may read back."""
    held = (
        await repo.membership_invite(ctx.db, ctx.agency_id, known.id, role_key) if known else None
    )
    if known and role_key in invites.TEAM_ROLES:
        team_role = await repo.team_role_of(ctx.db, ctx.agency_id, known.id)
        if team_role is not None and team_role != role_key:
            raise Conflict(invites.ON_TEAM_MESSAGE)
    rules = ctx.invite_rules
    recent = held is not None and invites.sent_recently(held[1], rules.resend_gap_minutes)
    if send_invite and recent and held is not None and held[0] == MembershipStatus.removed:
        # An invite that was cancelled a moment ago: the same brake as on Restore.
        raise Conflict(invites.too_soon_message(rules.resend_gap_minutes))
    settled = held is not None and (
        held[0] == MembershipStatus.active or (held[0] == MembershipStatus.pending and recent)
    )
    send = send_invite and not settled
    # A new row, or a removed one brought back: it counts toward the daily cap whether or
    # not an email goes (spec 12, D49), so adding people cannot be done without limit.
    added = held is None or held[0] == MembershipStatus.removed
    if send or added:
        await invites.check_daily_cap(ctx.db, ctx.agency_id, rules.daily_cap)
    try:
        person = await resolve_invitee(ctx.db, idp, email=email, full_name=typed_name, send=send)
    except IdentityMismatch:
        # Never attach an agency invite to an identity whose provider email is unverified or
        # differs from the invited address.
        await audit(
            ctx.db,
            agency_id=ctx.agency_id,
            actor_user_id=ctx.user_id,
            action="member.invite",
            outcome="denied",
            metadata={"reason": "existing_identity_email_mismatch"},
        )
        await ctx.db.commit()
        raise Conflict("This email can't be invited right now") from None
    if person.by_platform:
        invites.queue_invite_email(ctx.db, email)
    m = await repo.upsert_membership(
        ctx.db,
        agency_id=ctx.agency_id,
        user_id=person.user_id,
        role_key=role_key,
        invited_by=ctx.user_id,
        sent=send,
        typed_name=typed_name,
        typed_email=typed_email,
    )
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action="member.invite",
        outcome="allowed",
        target_type="membership",
        target_id=str(m.id),
        metadata={
            "role": role_key,
            "existing_identity": person.existing_identity,
            "sent": send,
            "added": added,
        },
    )
    member = await repo.get_member(ctx.db, m.id)
    if member is None:  # pragma: no cover - row was just written in this transaction
        raise RuntimeError("member not visible after invite")
    return Invited(member, sent=send)


async def deliver_invite(ctx: "Ctx", idp: IdentityProvider, m: repo.MembershipRow) -> None:
    """Send the invite of a membership by the right path and start its days again. No gap or
    cap check: the callers do those."""
    person = await repo.invitee_by_id(ctx.db, m.user_id)
    if person is None or person.erased:
        raise NotFound(invites.GONE_MESSAGE)
    if person.signed_in_before:
        invites.queue_invite_email(ctx.db, person.email)
    elif not person.has_identity:
        await _first_identity(ctx, idp, person)
    elif not await provider_resend(idp, person.email):
        invites.queue_invite_email(ctx.db, person.email)
    await repo.mark_invite_sent(ctx.db, m.id)


async def _first_identity(ctx: "Ctx", idp: IdentityProvider, person: repo.Invitee) -> None:
    """The first real invite to a person who was added without one (spec 12, D49): only now
    does the provider make their sign-in identity and email the temporary password. The name
    it is given is the one this workspace typed."""
    typed_name, _ = await repo.shown_person(ctx.db, ctx.agency_id, person.id)
    async with _idp_errors():
        created = await idp.create_user(person.email, typed_name, send_invite=True)
    if not identity_matches_email(created, person.email) or not await repo.link_identity(
        ctx.db, person.id, created.sub
    ):
        raise Conflict("This email can't be invited right now")
    if created.existed and not await provider_resend(idp, person.email):
        # The email already had an identity that chose its own password.
        invites.queue_invite_email(ctx.db, person.email)


async def send_invite_again(ctx: "Ctx", idp: IdentityProvider, m: repo.MembershipRow) -> None:
    """Send (or send for the first time) one invite and start its days again (spec 12, D22).
    The caller holds the row's lock and audits."""
    rules = ctx.invite_rules
    if invites.sent_recently(m.invite_sent_at, rules.resend_gap_minutes):
        raise Conflict(invites.too_soon_message(rules.resend_gap_minutes))
    await invites.check_daily_cap(ctx.db, ctx.agency_id, rules.daily_cap)
    await deliver_invite(ctx, idp, m)


async def resend_invite(ctx: "Ctx", idp: IdentityProvider, membership_id: UUID) -> None:
    # The workspace lock first, then the row: the same order as every other membership
    # change, and what makes the daily cap exact under requests at the same moment.
    await lock_agency_members(ctx)
    m = await _membership_in_agency(ctx, membership_id, for_update=True)
    invites.require_row_permission(ctx, m.role_key, "staff.invite")
    if m.status != MembershipStatus.pending:
        raise Conflict("only pending invitations can be resent")
    await send_invite_again(ctx, idp, m)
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


async def grant_membership(
    db: AsyncSession, *, agency_id: UUID, user_id: UUID, role_key: str, invited_by: UUID | None
) -> repo.MembershipRow:
    """Give the user an active membership with this role in the agency (idempotent: an existing
    pending or removed one becomes active; reactivating a removed membership is deliberate, so
    callers must decide that). Elevated roles are refused: they are granted deliberately
    (an invite or the workspace function), not as a side effect of this call. So is any role
    but applicant for a person who has never accepted an invite here: use
    `invite_listed_person`. Sets the agency scope; the caller audits."""
    if role_key in ELEVATED_ROLES:
        raise ValueError(f"role {role_key} cannot be granted directly")
    await set_db_scope(db, agency_id=agency_id)
    if role_key != "applicant" and not await repo.person_accepted(db, agency_id, user_id):
        # Applying (or asking for a viewing) is the person's own act. Any other access given
        # here would hand the workspace a person who never accepted it (spec 12, D47).
        raise ValueError("access can only be given directly to a person who has accepted here")
    membership_id = await repo.grant_active_membership(
        db, agency_id=agency_id, user_id=user_id, role_key=role_key, invited_by=invited_by
    )
    m = await repo.get_membership(db, membership_id)
    if m is None:  # pragma: no cover - row was just written in this transaction
        raise RuntimeError("membership not visible after grant")
    return m


async def remove_role_membership(
    db: AsyncSession, *, agency_id: UUID, user_id: UUID, role_key: str, by_retention: bool = False
) -> bool:
    """Remove the user's membership with this role in the agency. True if one was removed.
    Sets the agency scope; the caller audits. Their next request sees the access-changed
    screen because the membership is no longer active."""
    await set_db_scope(db, agency_id=agency_id)
    removed = await repo.remove_role_membership(
        db, agency_id=agency_id, user_id=user_id, role_key=role_key, by_retention=by_retention
    )
    return removed is not None


async def lock_agency_members(ctx: "Ctx") -> None:
    """The per-agency lock every change to who has access takes first, so two requests at
    once cannot each see "another admin remains" (or "no other team role", or "one invite
    left under the cap") and together break the rule. Always taken before a membership row
    is locked or written; `operator_add_admin` (migration 0024) takes it in the same order.
    Released at commit or rollback."""
    await ctx.db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:a, 0))"), {"a": str(ctx.agency_id)}
    )


# The one wording of this refusal: removing access, changing a role and leaving (spec 8.4).
LAST_ADMIN_MESSAGE = "An agency must keep at least one active admin."
ALREADY_ACCEPTED_MESSAGE = "This person has already accepted. Use Remove access."


async def remove_member(ctx: "Ctx", membership_id: UUID, *, expect_pending: bool = False) -> None:
    """Remove access, or cancel an invite (the same action on a pending row). Who may: by the
    row's role (spec 12, D27).

    `expect_pending` is what "Cancel invite" sends: the person pressing it was shown an
    invite that is still waiting, so a row that has become active meanwhile is refused and
    nobody loses access they were just given (D62). The row is locked, so an Accept at the
    same moment either lands first (and this is refused) or finds the invite cancelled."""
    await lock_agency_members(ctx)
    m = await _membership_in_agency(ctx, membership_id, for_update=True)
    invites.require_row_permission(ctx, m.role_key, "staff.remove")
    if expect_pending and m.status == MembershipStatus.active:
        raise Conflict(ALREADY_ACCEPTED_MESSAGE)
    if (
        m.status == MembershipStatus.active
        and ADMIN_FLOOR_PERMISSION in await repo.permissions_for_role(ctx.db, m.role_key)
        and await repo.count_active_admins(ctx.db, ctx.agency_id) <= 1
    ):
        raise Conflict(LAST_ADMIN_MESSAGE)
    await repo.set_membership_status(ctx.db, m.id, MembershipStatus.removed)
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action="member.remove",
        outcome="allowed",
        target_type="membership",
        target_id=str(m.id),
    )
