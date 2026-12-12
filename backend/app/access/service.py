from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.access import repository as repo
from app.access.models import MembershipStatus
from app.core.db import set_db_scope
from app.core.request_context import get_request_info

# Roles that must have TOTP enrolled (spec MFA rule); not an authorization gate.
ELEVATED_ROLES = frozenset({"agency_admin", "agency_staff"})


@dataclass(frozen=True)
class LoginResult:
    user: repo.UserRow
    memberships: list[repo.MembershipRow]


@dataclass(frozen=True)
class ActiveMembership:
    membership_id: UUID
    agency_id: UUID
    agency_name: str
    role_key: str
    permissions: frozenset[str]


async def complete_login(
    session: AsyncSession, *, sub: str, email: str, full_name: str
) -> LoginResult:
    user = await repo.upsert_user(session, sub=sub, email=email, full_name=full_name)
    await set_db_scope(session, user_id=user.id)
    await repo.activate_pending(session, user.id)
    memberships = [
        m
        for m in await repo.list_user_memberships(session, user.id)
        if m.status == MembershipStatus.active
    ]
    return LoginResult(user=user, memberships=memberships)


async def load_active_membership(
    session: AsyncSession, *, user_id: UUID, membership_id: UUID
) -> ActiveMembership | None:
    await set_db_scope(session, user_id=user_id)
    m = await repo.get_membership(session, membership_id)
    if m is None or m.user_id != user_id or m.status != MembershipStatus.active:
        return None
    perms = await repo.permissions_for_role(session, m.role_key)
    return ActiveMembership(m.id, m.agency_id, m.agency_name, m.role_key, perms)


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
