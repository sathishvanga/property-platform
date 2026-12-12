from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.access.repository import (
    EmailOwnedByAnotherIdentity,
    MembershipRow,
    UnverifiedNewIdentity,
)
from app.access.service import ELEVATED_ROLES, audit, complete_login
from app.auth.idp import IdentityProvider
from app.core.db import set_db_scope


@dataclass(frozen=True)
class LoginOutcome:
    user_id: UUID | None
    membership: MembershipRow | None
    mfa_setup_only: bool
    refused: bool = False
    new_membership_ids: list[UUID] = field(default_factory=list)


async def finish_login(
    db: AsyncSession, idp: IdentityProvider, *, id_claims: dict[str, Any], access_token: str
) -> LoginOutcome:
    try:
        result = await complete_login(
            db,
            sub=str(id_claims["sub"]),
            email=str(id_claims["email"]),
            full_name=str(id_claims.get("name", "")),
            email_verified=id_claims.get("email_verified") in (True, "true"),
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
        return LoginOutcome(None, None, False, refused=True)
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
        return LoginOutcome(result.user.id, None, False)
    chosen = result.memberships[0]
    needs_mfa = any(m.role_key in ELEVATED_ROLES for m in result.memberships)
    mfa_setup_only = needs_mfa and not await idp.totp_enabled(access_token)
    await set_db_scope(db, agency_id=chosen.agency_id)
    await audit(
        db,
        agency_id=chosen.agency_id,
        actor_user_id=result.user.id,
        action="auth.login",
        outcome="allowed",
        metadata={"mfa_setup_only": mfa_setup_only},
    )
    # A brand-new user (nothing active before this login) needs no "new role" notice.
    had_active_before = len(result.memberships) > len(result.activated)
    # The membership chosen for this login is already announced by the login itself.
    new_ids = [i for i in result.activated if i != chosen.id] if had_active_before else []
    return LoginOutcome(result.user.id, chosen, mfa_setup_only, new_membership_ids=new_ids)
