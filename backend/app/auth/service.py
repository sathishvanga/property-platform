from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.access.repository import (
    EmailOwnedByAnotherIdentity,
    MembershipRow,
    UnverifiedNewIdentity,
)
from app.access.service import audit, complete_login
from app.core.db import set_db_scope


@dataclass(frozen=True)
class LoginOutcome:
    user_id: UUID | None
    membership: MembershipRow | None
    refused: bool = False
    new_membership_ids: list[UUID] = field(default_factory=list)


async def finish_login(
    db: AsyncSession, *, id_claims: dict[str, Any], invite_valid_days: int = 7
) -> LoginOutcome:
    try:
        result = await complete_login(
            db,
            sub=str(id_claims["sub"]),
            email=str(id_claims["email"]),
            full_name=str(id_claims.get("name", "")),
            email_verified=id_claims.get("email_verified") in (True, "true"),
            invite_valid_days=invite_valid_days,
        )
    except (EmailOwnedByAnotherIdentity, UnverifiedNewIdentity) as exc:
        reason = (
            "email_unverified_conflict"
            if isinstance(exc, EmailOwnedByAnotherIdentity)
            else "email_unverified_new"
        )
        await audit(
            db,
            agency_id=None,
            actor_user_id=None,
            action="auth.login",
            outcome="denied",
            metadata={"reason": reason},
        )
        return LoginOutcome(None, None, refused=True)
    if not result.memberships:
        # A user-only session: it can reach only /auth/me, /auth/logout and /apply/{slug}.
        await audit(
            db,
            agency_id=None,
            actor_user_id=result.user.id,
            action="auth.login",
            outcome="allowed",
            metadata={"user_only": True},
        )
        return LoginOutcome(result.user.id, None)
    # The workspace opened is never one that only became theirs in this sign-in when they
    # already had another (spec 12, D51): an invite must not choose where a person lands.
    fresh = set(result.activated)
    pool = [m for m in result.memberships if m.id not in fresh] or result.memberships
    # "Applicant" is something a person is on the side: any other role they hold comes first.
    chosen = next((m for m in pool if m.role_key != "applicant"), pool[0])
    await set_db_scope(db, agency_id=chosen.agency_id)
    await audit(
        db,
        agency_id=chosen.agency_id,
        actor_user_id=result.user.id,
        action="auth.login",
        outcome="allowed",
    )
    # A brand-new user (nothing active before this login) needs no "new role" notice.
    had_active_before = len(result.memberships) > len(result.activated)
    # The membership chosen for this login is already announced by the login itself.
    new_ids = [i for i in result.activated if i != chosen.id] if had_active_before else []
    return LoginOutcome(result.user.id, chosen, new_membership_ids=new_ids)
