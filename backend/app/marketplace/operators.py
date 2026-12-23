"""The platform operator (spec 7.2): a platform-level role held through `platform_operators`,
never through an agency membership. Granted and revoked only by command.

An operator route uses `require_operator(permission)`: any signed-in user (with or without a
membership) who is an operator and whose role holds the permission. Operators get no agency
scope, so every agency route still answers 403 for an operator without a membership.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from fastapi import Depends, Request
from sqlalchemy import delete, func, insert, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.access import repository as access_repo
from app.access.models import User
from app.access.service import audit
from app.auth.deps import AuthState, current_auth, get_store
from app.auth.sessions import SessionStore
from app.core.db import get_db, set_db_scope
from app.core.errors import Forbidden, Unauthorized
from app.marketplace.models import PlatformOperator

OPERATOR_ROLE = "platform_operator"


@dataclass
class OperatorCtx:
    user_id: UUID
    permissions: frozenset[str]
    db: AsyncSession
    auth: AuthState


async def is_operator(db: AsyncSession, user_id: UUID) -> bool:
    found = await db.execute(
        select(PlatformOperator.user_id).where(PlatformOperator.user_id == user_id)
    )
    return found.first() is not None


async def operator_permissions(db: AsyncSession, user_id: UUID) -> frozenset[str]:
    """The operator role's permissions, or nothing for anyone who is not an operator."""
    if not await is_operator(db, user_id):
        return frozenset()
    return await access_repo.permissions_for_role(db, OPERATOR_ROLE)


async def cap_session_idle(request: Request, auth: AuthState, store: SessionStore) -> None:
    """Operator sessions end after `operator_session_idle_seconds` of inactivity. Sign-in sets
    it; this also covers a session that started before the person became an operator."""
    idle: int = request.app.state.settings.operator_session_idle_seconds
    if auth.session is None or auth.session_id is None or auth.session.idle_seconds == idle:
        return
    auth.session.idle_seconds = idle
    if not await store.save(auth.session_id, auth.session):
        raise Unauthorized()


def require_operator(permission: str) -> Callable[..., Awaitable[OperatorCtx]]:
    async def dependency(
        request: Request,
        auth: AuthState = Depends(current_auth),
        db: AsyncSession = Depends(get_db),
        store: SessionStore = Depends(get_store),
    ) -> OperatorCtx:
        await set_db_scope(db, user_id=auth.user_id)
        permissions = await operator_permissions(db, auth.user_id)
        if permission not in permissions:
            await audit(
                db,
                agency_id=None,
                actor_user_id=auth.user_id,
                action=f"permission.{permission}",
                outcome="denied",
                target_type="permission",
                target_id=permission,
            )
            await db.commit()
            raise Forbidden()
        await cap_session_idle(request, auth, store)
        return OperatorCtx(user_id=auth.user_id, permissions=permissions, db=db, auth=auth)

    return dependency


# ---- Commands: grant-operator, revoke-operator, list-operators (owner role) ----


class OperatorRefused(Exception):
    """The command cannot do what was asked; nothing was changed."""


async def _user_by_email(db: AsyncSession, email: str) -> tuple[UUID, datetime | None]:
    row = (
        await db.execute(
            select(User.id, User.erased_at).where(func.lower(User.email) == email.strip().lower())
        )
    ).one_or_none()
    if row is None:
        raise OperatorRefused(
            "no account with this email: the person must sign in once (or sign up) first"
        )
    return row[0], row[1]


GRANTED_BY_MAX = 200  # the platform_operators.created_by check


async def grant_operator(engine: AsyncEngine, *, email: str, granted_by: str) -> UUID:
    by = granted_by.strip()
    if not 1 <= len(by) <= GRANTED_BY_MAX:
        raise OperatorRefused(f"--by must be between 1 and {GRANTED_BY_MAX} characters")
    async with AsyncSession(engine) as db:
        async with db.begin():
            user_id, erased_at = await _user_by_email(db, email)
            if erased_at is not None:
                raise OperatorRefused("this person's data has been erased")
            if await is_operator(db, user_id):
                raise OperatorRefused("this person is already a platform operator")
            await db.execute(insert(PlatformOperator).values(user_id=user_id, created_by=by))
            await audit(
                db,
                agency_id=None,
                actor_user_id=None,
                action="operator.grant",
                outcome="allowed",
                target_type="user",
                target_id=str(user_id),
            )
    return user_id


LAST_OPERATOR = (
    "this is the last platform operator: give the role to another person first "
    "(grant-operator), so that the console is never left with nobody"
)


async def other_operators(db: AsyncSession, user_id: UUID) -> int:
    count: int = (
        await db.execute(
            select(func.count())
            .select_from(PlatformOperator)
            .where(PlatformOperator.user_id != user_id)
        )
    ).scalar_one()
    return count


async def revoke_operator(engine: AsyncEngine, *, email: str) -> UUID:
    """The same guard as the console's `operator_revoke` (migration 0024): under the lock
    every change of the operators takes, the last operator is never removed."""
    async with AsyncSession(engine) as db:
        async with db.begin():
            user_id, _ = await _user_by_email(db, email)
            await db.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended('platform-operators', 0))")
            )
            if not await is_operator(db, user_id):
                raise OperatorRefused("this person is not a platform operator")
            if await other_operators(db, user_id) == 0:
                raise OperatorRefused(LAST_OPERATOR)
            removed = await db.execute(
                delete(PlatformOperator)
                .where(PlatformOperator.user_id == user_id)
                .returning(PlatformOperator.user_id)
            )
            if removed.first() is None:
                raise OperatorRefused("this person is not a platform operator")
            await audit(
                db,
                agency_id=None,
                actor_user_id=None,
                action="operator.revoke",
                outcome="allowed",
                target_type="user",
                target_id=str(user_id),
            )
    return user_id


async def list_operators(engine: AsyncEngine) -> list[dict[str, str]]:
    """For the periodic review of operator accounts (spec 7.6)."""
    async with AsyncSession(engine) as db:
        rows = await db.execute(
            select(User.email, PlatformOperator.created_at, PlatformOperator.created_by)
            .join(User, User.id == PlatformOperator.user_id)
            .order_by(PlatformOperator.created_at)
        )
        return [
            {"email": r.email, "granted_at": r.created_at.isoformat(), "granted_by": r.created_by}
            for r in rows
        ]
