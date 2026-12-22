import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from uuid import UUID

from botocore.exceptions import BotoCoreError, ClientError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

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
    session: AsyncSession, *, sub: str, email: str, full_name: str, email_verified: bool = False
) -> LoginResult:
    """The only path that refreshes profile fields from identity-provider claims."""
    user = await repo.find_or_create_user(
        session, sub=sub, email=email, full_name=full_name, email_verified=email_verified
    )
    user = await repo.refresh_profile(
        session, user.id, email=email, full_name=full_name, email_verified=email_verified
    )
    await set_db_scope(session, user_id=user.id)
    activated = await repo.activate_pending(session, user.id)
    for membership_id, agency_id in activated:
        await set_db_scope(session, agency_id=agency_id)
        await audit(
            session,
            agency_id=agency_id,
            actor_user_id=user.id,
            action="membership.activate",
            outcome="allowed",
            target_type="membership",
            target_id=str(membership_id),
        )
    memberships = [
        m
        for m in await repo.list_user_memberships(session, user.id)
        if m.status == MembershipStatus.active
    ]
    return LoginResult(
        user=user, memberships=memberships, activated=[m_id for m_id, _ in activated]
    )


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
        log.warning(
            "identity provider call failed", extra={"fields": {"error_type": type(exc).__name__}}
        )
        raise ServiceUnavailable("identity provider unavailable, try again shortly") from exc
    except BotoCoreError as exc:
        # Provider text can contain addresses; log the type only.
        log.warning(
            "identity provider call failed", extra={"fields": {"error_type": type(exc).__name__}}
        )
        raise ServiceUnavailable("identity provider unavailable, try again shortly") from exc


async def _membership_in_agency(ctx: "Ctx", membership_id: UUID) -> repo.MembershipRow:
    m = await repo.get_membership(ctx.db, membership_id)
    # RLS also shows the caller's own memberships in other agencies; never act on those here.
    if m is None or m.agency_id != ctx.agency_id or m.status == MembershipStatus.removed:
        raise NotFound("member not found")
    return m


def identity_matches_email(created: CreatedUser, email: str) -> bool:
    """A pre-existing provider identity may be attached only if its email is verified and is
    the address being invited. New identities always match."""
    return not created.existed or (
        created.email_verified and created.email.strip().lower() == email.strip().lower()
    )


async def invite_member(
    ctx: "Ctx", idp: IdentityProvider, *, email: str, full_name: str, role_key: str
) -> repo.MemberRow:
    email = email.strip().lower()
    async with _idp_errors():
        created = await idp.create_user(email, full_name)
    if not identity_matches_email(created, email):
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
        raise Conflict("This email can't be invited right now")
    user = await repo.find_or_create_user(
        ctx.db, sub=created.sub, email=email, full_name=full_name, email_verified=True
    )
    m = await repo.upsert_membership(
        ctx.db,
        agency_id=ctx.agency_id,
        user_id=user.id,
        role_key=role_key,
        invited_by=ctx.user_id,
    )
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action="member.invite",
        outcome="allowed",
        target_type="membership",
        target_id=str(m.id),
        metadata={"role": role_key, "existing_identity": created.existed},
    )
    member = await repo.get_member(ctx.db, m.id)
    if member is None:  # pragma: no cover - row was just written in this transaction
        raise RuntimeError("member not visible after invite")
    return member


async def resend_invite(ctx: "Ctx", idp: IdentityProvider, membership_id: UUID) -> None:
    m = await _membership_in_agency(ctx, membership_id)
    if m.status != MembershipStatus.pending:
        raise Conflict("only pending invitations can be resent")
    user = await repo.get_user(ctx.db, m.user_id)
    if user is None:  # pragma: no cover - FK guarantees the user exists
        raise NotFound("member not found")
    async with _idp_errors():
        await idp.resend_invite(user.email)
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action="member.resend_invite",
        outcome="allowed",
        target_type="membership",
        target_id=str(m.id),
    )


async def grant_membership(
    db: AsyncSession, *, agency_id: UUID, user_id: UUID, role_key: str, invited_by: UUID | None
) -> repo.MembershipRow:
    """Give the user an active membership with this role in the agency (idempotent: an existing
    pending or removed one becomes active; reactivating a removed membership is deliberate, so
    callers must decide that). Elevated roles are refused: they are granted deliberately
    (an invite or the workspace function), not as a side effect of this call. Sets the agency
    scope; the caller audits."""
    if role_key in ELEVATED_ROLES:
        raise ValueError(f"role {role_key} cannot be granted directly")
    await set_db_scope(db, agency_id=agency_id)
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


async def remove_member(ctx: "Ctx", membership_id: UUID) -> None:
    # Serialize removals per agency so two concurrent removals cannot each see "another admin
    # remains" and together leave the agency with none. Released at commit/rollback.
    await ctx.db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:a, 0))"), {"a": str(ctx.agency_id)}
    )
    m = await _membership_in_agency(ctx, membership_id)
    if (
        m.status == MembershipStatus.active
        and ADMIN_FLOOR_PERMISSION in await repo.permissions_for_role(ctx.db, m.role_key)
        and await repo.count_active_admins(ctx.db, ctx.agency_id) <= 1
    ):
        raise Conflict("an agency must keep at least one active admin")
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
