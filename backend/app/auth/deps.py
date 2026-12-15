import asyncio
import hashlib
import logging
import secrets
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from uuid import UUID

from fastapi import Depends, Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.access import repository as repo
from app.access.models import MembershipStatus
from app.access.service import ELEVATED_ROLES, audit, load_active_membership
from app.auth.oidc import InvalidToken, OidcClient, OidcError, OidcTransientError, RefreshRejected
from app.auth.sessions import SessionData, SessionStore
from app.core.db import get_db, set_db_scope
from app.core.errors import (
    CsrfFailed,
    Forbidden,
    MfaSetupRequired,
    ServiceUnavailable,
    Unauthorized,
)
from app.core.request_context import get_request_info

UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
MEMBERSHIP_HEADER = "X-Membership-Id"
CSRF_HEADER = "X-CSRF-Token"
REFRESH_MARGIN_SECONDS = 60
MFA_CACHE_TTL_SECONDS = 300
# Timing invariant: REFRESH_CALL_BUDGET_SECONDS (6) < REFRESH_LOCK_WAIT_SECONDS (8) < Cognito's
# 10 s rotation grace period < the lock TTL (sessions.REFRESH_LOCK_TTL, 20 s). The httpx timeout
# (oidc.TOKEN_TIMEOUT) is longer than the budget on purpose, so the budget is what fires. The
# holder's Cognito call is cut off at the budget, so it ends before its lock expires. A client
# retry after "Retry-After: 1" lands at about budget + 1 s = 7 s, inside the grace period, so a
# retry after a timed-out-but-successful rotation can still use the old token. A waiter never
# calls Cognito itself.
REFRESH_CALL_BUDGET_SECONDS = 6.0
REFRESH_LOCK_WAIT_SECONDS = 8.0
REFRESH_RETRY_AFTER_SECONDS = "1"

log = logging.getLogger(__name__)


@dataclass
class AuthState:
    user_id: UUID
    cognito_sub: str
    access_token: str
    session_id: str | None
    session: SessionData | None
    membership_id: UUID | None
    mfa_setup_only: bool


@dataclass
class Ctx:
    user_id: UUID
    agency_id: UUID
    agency_name: str
    agency_kind: str  # "agency" | "self_managed"
    membership_id: UUID
    role_key: str
    permissions: frozenset[str]
    db: AsyncSession
    auth: AuthState

    def has(self, permission: str) -> bool:
        return permission in self.permissions


@dataclass
class UserCtx:
    """A signed-in user without agency scope (membership optional)."""

    user_id: UUID
    db: AsyncSession
    auth: AuthState


def get_store(request: Request) -> SessionStore:
    store: SessionStore = request.app.state.session_store
    return store


def _parse_uuid(value: str | None) -> UUID | None:
    if not value:
        return None
    try:
        return uuid.UUID(value)
    except ValueError:
        return None


async def _bearer_auth(request: Request, token: str, db: AsyncSession) -> AuthState:
    oidc: OidcClient = request.app.state.oidc
    try:
        claims = await oidc.validate_access_token(token)
    except InvalidToken as exc:
        raise Unauthorized() from exc
    user = await repo.get_user_by_sub(db, str(claims["sub"]))
    if user is None:
        raise Forbidden("no account for this identity")
    return AuthState(
        user_id=user.id,
        cognito_sub=user.cognito_sub,
        access_token=token,
        session_id=None,
        session=None,
        membership_id=_parse_uuid(request.headers.get(MEMBERSHIP_HEADER)),
        mfa_setup_only=False,
    )


def _needs_refresh(data: SessionData) -> bool:
    return data.access_expires_at - REFRESH_MARGIN_SECONDS <= time.time()


# Refresh work runs as its own task, shielded from the request: if the client disconnects after
# Cognito has rotated the refresh token, the new token is still stored.
_refresh_tasks: set["asyncio.Task[SessionData]"] = set()


def _retry_later() -> ServiceUnavailable:
    return ServiceUnavailable(
        "could not refresh the session just now",
        headers={"Retry-After": REFRESH_RETRY_AFTER_SECONDS},
    )


def _log_orphan(task: "asyncio.Task[SessionData]") -> None:
    # Reading the exception marks it retrieved. When the request is still waiting it re-raises
    # the error to the client; this line is for the case where the request has gone. Log the
    # type only: exception text could carry token endpoint detail.
    if not task.cancelled() and (exc := task.exception()) is not None:
        log.warning(
            "session refresh task failed", extra={"fields": {"error_type": type(exc).__name__}}
        )


async def _refresh_session(request: Request, store: SessionStore, session_id: str) -> SessionData:
    task = asyncio.ensure_future(_refresh_locked(request.app.state.oidc, store, session_id))
    _refresh_tasks.add(task)
    task.add_done_callback(_refresh_tasks.discard)
    task.add_done_callback(_log_orphan)
    return await asyncio.shield(task)


async def drain_refresh_tasks() -> None:
    """Let in-flight refreshes finish (bounded) before shutdown closes the HTTP/Redis clients."""
    if _refresh_tasks:
        await asyncio.wait(set(_refresh_tasks), timeout=REFRESH_CALL_BUDGET_SECONDS + 2)


async def _refresh_locked(oidc: OidcClient, store: SessionStore, session_id: str) -> SessionData:
    """Refresh the session's tokens once, even when several requests find them expiring together.

    With refresh token rotation each refresh retires the refresh token it used, so two parallel
    refreshes with the same token would make the loser fail. A per-session Redis lock serialises
    them: the holder refreshes, the rest re-read the stored session and find fresh tokens. A
    request that cannot get the lock never calls Cognito: it uses fresh stored tokens if there
    are any, otherwise it gets a retryable 503 and the session is left alone."""
    async with store.refresh_lock(session_id, REFRESH_LOCK_WAIT_SECONDS) as held:
        current = await store.get(session_id)
        if current is None:
            raise Unauthorized()
        if not _needs_refresh(current):
            return current
        if not held:
            # Never call Cognito without the lock. A token that is only inside the refresh margin
            # still works, so serve it rather than failing the request.
            if current.access_expires_at > time.time():
                return current
            raise _retry_later()
        version = current.token_version
        try:
            async with asyncio.timeout(REFRESH_CALL_BUDGET_SECONDS):
                tokens = await oidc.refresh(current.refresh_token)
        except TimeoutError as exc:
            raise _retry_later() from exc  # transient: the session and its tokens are untouched
        except RefreshRejected as exc:
            # invalid_grant. End the session only if nobody stored newer tokens meanwhile (then
            # this token was retired by a rotation that succeeded).
            latest = await store.get(session_id)
            if latest is None:
                raise Unauthorized() from exc
            if latest.token_version != version:
                if _needs_refresh(latest):
                    raise _retry_later() from exc
                return latest
            await store.delete(session_id)
            raise Unauthorized() from exc
        except OidcError as exc:
            # Timeouts, 5xx, 429, unreadable replies (transient) and other 4xx such as
            # invalid_client (our configuration): none of them says the session is over.
            if not isinstance(exc, OidcTransientError):
                log.error(
                    "token endpoint refused a refresh for a reason other than invalid_grant; "
                    "check the app client configuration",
                    extra={"fields": {"error": str(exc)}},
                )
            raise _retry_later() from exc
        current.access_token = tokens.access_token
        current.access_expires_at = time.time() + tokens.expires_in
        # Rotation on: a new refresh token replaces the old one in the same write as the access
        # token. Rotation off: the response has none and the old one stays valid.
        if tokens.refresh_token:
            current.refresh_token = tokens.refresh_token
        current.token_version += 1
        if not await store.save(session_id, current):
            raise Unauthorized()
        return current


async def _cookie_auth(request: Request, store: SessionStore) -> AuthState:
    settings = request.app.state.settings
    session_id = request.cookies.get(settings.cookie_name)
    if not session_id:
        raise Unauthorized()
    data = await store.get(session_id)
    if data is None:
        raise Unauthorized()
    if request.method in UNSAFE_METHODS and not secrets.compare_digest(
        request.headers.get(CSRF_HEADER, "").encode(), data.csrf_token.encode()
    ):
        raise CsrfFailed()
    if _needs_refresh(data):
        data = await _refresh_session(request, store, session_id)
    if not await store.touch(session_id):
        raise Unauthorized()
    return AuthState(
        user_id=UUID(data.user_id),
        cognito_sub=data.cognito_sub,
        access_token=data.access_token,
        session_id=session_id,
        session=data,
        membership_id=_parse_uuid(data.active_membership_id),
        mfa_setup_only=data.mfa_setup_only,
    )


async def current_auth(
    request: Request,
    store: SessionStore = Depends(get_store),
    db: AsyncSession = Depends(get_db),
) -> AuthState:
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        auth = await _bearer_auth(request, header[7:].strip(), db)
    else:
        auth = await _cookie_auth(request, store)
    # An erased person must not keep using a session or token issued before the erasure.
    erased = (
        await db.execute(
            text("SELECT erased_at IS NOT NULL FROM users WHERE id = :u"), {"u": auth.user_id}
        )
    ).scalar_one_or_none()
    if erased:
        if auth.session_id is not None:
            await store.delete(auth.session_id)
        raise Unauthorized()
    return auth


async def _require_totp_for_bearer(request: Request, access_token: str) -> None:
    """Bearer tokens carry no MFA claim, so ask the IdP; cache only a positive answer."""
    redis = request.app.state.redis
    key = "mfa:" + hashlib.sha256(access_token.encode()).hexdigest()
    if await redis.get(key):
        return
    try:
        enabled = await request.app.state.idp.totp_enabled(access_token)
    except Exception as exc:  # fail closed; never surface provider text
        log.warning(
            "totp status lookup failed", extra={"fields": {"error_type": type(exc).__name__}}
        )
        raise Forbidden("could not verify two-factor status") from exc
    if not enabled:
        raise MfaSetupRequired()
    await redis.set(key, "1", ex=MFA_CACHE_TTL_SECONDS)


async def _has_elevated_membership(db: AsyncSession, user_id: UUID) -> bool:
    return any(
        m.status == MembershipStatus.active and m.role_key in ELEVATED_ROLES
        for m in await repo.list_user_memberships(db, user_id)
    )


async def get_ctx(
    request: Request,
    auth: AuthState = Depends(current_auth),
    db: AsyncSession = Depends(get_db),
) -> Ctx:
    if auth.mfa_setup_only:
        raise MfaSetupRequired()
    if auth.membership_id is None:
        await set_db_scope(db, user_id=auth.user_id)
        await audit(
            db,
            agency_id=None,
            actor_user_id=auth.user_id,
            action="auth.no_active_membership",
            outcome="denied",
            metadata={"reason": "no_active_membership"},
        )
        await db.commit()
        raise Forbidden("no active membership selected")
    active = await load_active_membership(
        db, user_id=auth.user_id, membership_id=auth.membership_id
    )
    if active is None:
        raise Forbidden("membership is not active")
    if auth.session is None and await _has_elevated_membership(db, auth.user_id):
        # Same rule as the cookie login path: any active elevated membership requires TOTP,
        # whichever membership this request selected.
        await _require_totp_for_bearer(request, auth.access_token)
    await set_db_scope(db, agency_id=active.agency_id, user_id=auth.user_id)
    info = get_request_info()
    if info is not None:
        info.user_id = str(auth.user_id)
        info.agency_id = str(active.agency_id)
    return Ctx(
        user_id=auth.user_id,
        agency_id=active.agency_id,
        agency_name=active.agency_name,
        agency_kind=active.agency_kind,
        membership_id=active.membership_id,
        role_key=active.role_key,
        permissions=active.permissions,
        db=db,
        auth=auth,
    )


async def require_user(
    request: Request,
    auth: AuthState = Depends(current_auth),
    db: AsyncSession = Depends(get_db),
) -> UserCtx:
    """Any valid session or bearer token, with or without a membership.

    A user-only session can reach exactly: `/auth/me`, `/auth/logout`, `/auth/switch-membership`,
    `/auth/me/notices/dismiss`, `/auth/mfa/setup` and `/auth/mfa/verify` (own account only),
    `POST /workspaces` (creates the caller's own workspace), and `/apply/{slug}` and
    `GET /check-types` (global data, no personal data); every agency route
    uses `require(...)`. The DB scope carries the user
    only, so row-level security hides all agency-owned rows until the route sets an agency.
    """
    if auth.mfa_setup_only:
        raise MfaSetupRequired()
    await set_db_scope(db, user_id=auth.user_id)
    if auth.session is None and await _has_elevated_membership(db, auth.user_id):
        await _require_totp_for_bearer(request, auth.access_token)
    info = get_request_info()
    if info is not None:
        info.user_id = str(auth.user_id)
    return UserCtx(user_id=auth.user_id, db=db, auth=auth)


def require(permission: str, *alternatives: str) -> Callable[..., Awaitable[Ctx]]:
    """The caller must hold `permission` or one of `alternatives` (for example an `_own`
    variant). A refusal is audited under the first permission, naming the alternatives."""
    accepted = frozenset((permission, *alternatives))

    async def dependency(ctx: Ctx = Depends(get_ctx)) -> Ctx:
        if accepted.isdisjoint(ctx.permissions):
            await audit(
                ctx.db,
                agency_id=ctx.agency_id,
                actor_user_id=ctx.user_id,
                action=f"permission.{permission}",
                outcome="denied",
                target_type="permission",
                target_id=permission,
                metadata={"alternatives": list(alternatives)} if alternatives else None,
            )
            await ctx.db.commit()
            raise Forbidden()
        return ctx

    return dependency
