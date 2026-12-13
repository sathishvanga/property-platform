import hmac
import logging
import re
import secrets
import time
from urllib.parse import quote
from uuid import UUID

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.access import repository as repo
from app.access.models import MembershipStatus
from app.access.service import ELEVATED_ROLES, audit, load_active_membership
from app.auth.deps import AuthState, current_auth, get_store
from app.auth.oidc import InvalidToken, OidcClient, OidcError, new_pkce
from app.auth.schemas import (
    LogoutOut,
    MembershipOut,
    MeOut,
    MfaSetupOut,
    MfaVerifyIn,
    MfaVerifyOut,
    NewMembershipOut,
    SwitchMembershipIn,
    UserOut,
)
from app.auth.service import finish_login
from app.auth.sessions import OAUTH_STATE_TTL, SessionData, SessionStore, hash_binding
from app.core.config import Settings
from app.core.db import get_db, set_db_scope
from app.core.errors import BadRequest, Forbidden, ServiceUnavailable, Unauthorized
from app.core.ratelimit import rate_limit

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
OTP_ISSUER = "Property Platform"
# The only place a login may return to: the apply page of a listing. Anything else is ignored,
# so the login endpoint can never be used as an open redirect.
RETURN_TO_PATTERN = re.compile(r"/apply/[A-Za-z0-9]{12}")


def safe_return_to(value: str | None) -> str | None:
    return value if value and RETURN_TO_PATTERN.fullmatch(value) else None


def _settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def _oidc(request: Request) -> OidcClient:
    oidc: OidcClient = request.app.state.oidc
    return oidc


def _app_redirect(settings: Settings, path: str = "/") -> RedirectResponse:
    return RedirectResponse(f"{settings.app_base_url}{path}", status_code=302)


@router.get(
    "/login",
    response_class=RedirectResponse,
    status_code=302,
    dependencies=[Depends(rate_limit("auth", "rate_limit_auth_per_minute"))],
)
async def login(
    request: Request,
    return_to: str | None = None,
    store: SessionStore = Depends(get_store),
) -> RedirectResponse:
    pkce = new_pkce()
    state, nonce = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
    binding = secrets.token_urlsafe(32)
    await store.put_oauth_state(
        state, pkce.verifier, nonce, binding, return_to=safe_return_to(return_to)
    )
    settings = _settings(request)
    response = RedirectResponse(_oidc(request).authorize_url(state, pkce.challenge, nonce), 302)
    # Binds the OAuth state to this browser so a victim cannot be logged in with an
    # attacker-initiated authorization code (login CSRF).
    response.set_cookie(
        settings.oauth_cookie_name,
        binding,
        max_age=OAUTH_STATE_TTL,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )
    return response


@router.get(
    "/callback",
    response_class=RedirectResponse,
    status_code=302,
    dependencies=[Depends(rate_limit("auth", "rate_limit_auth_per_minute"))],
)
async def callback(
    request: Request,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    store: SessionStore = Depends(get_store),
    db: AsyncSession = Depends(get_db),
) -> RedirectResponse:
    settings = _settings(request)
    try:
        response = await _finish_callback(request, code, state, error, store, db)
    except Exception as exc:  # the binding cookie must go on every outcome, including crashes
        log.error("login crashed", exc_info=exc)  # the formatter scrubs exception text
        try:
            await db.rollback()
        except Exception:
            log.error("rollback failed after login crash", exc_info=True)
        response = _app_redirect(settings, "/?login_error=failed")
    response.delete_cookie(
        settings.oauth_cookie_name,
        path="/",
        secure=settings.cookie_secure,
        httponly=True,
        samesite="lax",
    )
    return response


async def _finish_callback(
    request: Request,
    code: str | None,
    state: str | None,
    error: str | None,
    store: SessionStore,
    db: AsyncSession,
) -> RedirectResponse:
    settings, oidc = _settings(request), _oidc(request)
    if error or not code or not state:
        return _app_redirect(settings, "/?login_error=cancelled")
    popped = await store.pop_oauth_state(state)
    if popped is None:
        return _app_redirect(settings, "/?login_error=expired")
    verifier, nonce, binding_hash, return_to = popped
    presented = request.cookies.get(settings.oauth_cookie_name, "")
    if not presented or not hmac.compare_digest(hash_binding(presented), binding_hash):
        log.warning("login failed", extra={"fields": {"reason": "state_not_bound"}})
        return _app_redirect(settings, "/?login_error=failed")
    try:
        tokens = await oidc.exchange_code(code, verifier)
        id_claims = await oidc.validate_id_token(tokens.id_token or "", nonce)
        await oidc.validate_access_token(tokens.access_token)
    except (OidcError, InvalidToken) as exc:
        log.warning("login failed", extra={"fields": {"reason": type(exc).__name__}})
        return _app_redirect(settings, "/?login_error=failed")

    try:
        outcome = await finish_login(
            db, request.app.state.idp, id_claims=id_claims, access_token=tokens.access_token
        )
    except (ClientError, BotoCoreError) as exc:
        await db.rollback()
        log.warning("login failed", extra={"fields": {"reason": type(exc).__name__}})
        return _app_redirect(settings, "/?login_error=failed")
    await db.commit()
    if outcome.refused or outcome.user_id is None:
        return _app_redirect(settings, "/?login_error=failed")

    old = request.cookies.get(settings.cookie_name)
    if old:
        await store.delete(old)  # rotate: never reuse a pre-login session id
    now = time.time()
    session_id = await store.create(
        SessionData(
            user_id=str(outcome.user_id),
            cognito_sub=str(id_claims["sub"]),
            access_token=tokens.access_token,
            refresh_token=tokens.refresh_token or "",
            access_expires_at=now + tokens.expires_in,
            csrf_token=secrets.token_urlsafe(32),
            created_at=now,
            last_seen=now,
            # None for a user-only session (no memberships yet, e.g. a new applicant).
            active_membership_id=str(outcome.membership.id) if outcome.membership else None,
            mfa_setup_only=outcome.mfa_setup_only,
            new_membership_ids=[str(i) for i in outcome.new_membership_ids],
        )
    )
    if outcome.mfa_setup_only:
        target = "/mfa-setup"
    else:
        # Re-checked here even though only validated values are ever stored.
        target = safe_return_to(return_to) or "/"
    response = _app_redirect(settings, target)
    response.set_cookie(
        settings.cookie_name,
        session_id,
        max_age=settings.session_absolute_seconds,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )
    return response


@router.get("/me", response_model=MeOut)
async def me(auth: AuthState = Depends(current_auth), db: AsyncSession = Depends(get_db)) -> MeOut:
    await set_db_scope(db, user_id=auth.user_id)
    user = await repo.get_user(db, auth.user_id)
    if user is None:
        raise Unauthorized()
    memberships = [
        m
        for m in await repo.list_user_memberships(db, auth.user_id)
        if m.status == MembershipStatus.active
    ]
    permissions: list[str] = []
    active_membership_id: UUID | None = None
    if auth.membership_id and not auth.mfa_setup_only:
        active = await load_active_membership(
            db, user_id=auth.user_id, membership_id=auth.membership_id
        )
        if active:
            permissions = sorted(active.permissions)
            active_membership_id = auth.membership_id
    elif auth.membership_id:
        active_membership_id = auth.membership_id
    pending_notice = set(auth.session.new_membership_ids) if auth.session else set()
    return MeOut(
        user=UserOut(id=user.id, email=user.email, full_name=user.full_name),
        memberships=[
            MembershipOut(
                id=m.id,
                agency_id=m.agency_id,
                agency_name=m.agency_name,
                agency_kind=m.agency_kind,
                role=m.role_key,
            )
            for m in memberships
        ],
        active_membership_id=active_membership_id,
        permissions=permissions,
        csrf_token=auth.session.csrf_token if auth.session else None,
        mfa_setup_required=auth.mfa_setup_only,
        new_memberships=[
            NewMembershipOut(
                id=m.id, agency_name=m.agency_name, agency_kind=m.agency_kind, role=m.role_key
            )
            for m in memberships
            if str(m.id) in pending_notice
        ],
    )


@router.post("/me/notices/dismiss", status_code=204, response_class=Response)
async def dismiss_notices(
    auth: AuthState = Depends(current_auth), store: SessionStore = Depends(get_store)
) -> Response:
    # Bearer clients have no session, so there is nothing to clear.
    if auth.session is not None and auth.session_id is not None:
        auth.session.new_membership_ids = []
        if not await store.save(auth.session_id, auth.session):
            raise Unauthorized()
    return Response(status_code=204)


async def _totp_enabled(request: Request, access_token: str) -> bool:
    try:
        enabled: bool = await request.app.state.idp.totp_enabled(access_token)
    except Exception as exc:  # fail closed; never surface provider text
        log.warning(
            "totp status lookup failed", extra={"fields": {"error_type": type(exc).__name__}}
        )
        raise ServiceUnavailable("could not verify two-factor status; try again") from exc
    return enabled


@router.post("/switch-membership", status_code=204, response_class=Response)
async def switch_membership(
    body: SwitchMembershipIn,
    request: Request,
    auth: AuthState = Depends(current_auth),
    store: SessionStore = Depends(get_store),
    db: AsyncSession = Depends(get_db),
) -> Response:
    if auth.session is None or auth.session_id is None:
        raise BadRequest("bearer clients select a membership with the X-Membership-Id header")
    active = await load_active_membership(
        db, user_id=auth.user_id, membership_id=body.membership_id
    )
    if active is None:
        await set_db_scope(db, user_id=auth.user_id)
        await audit(
            db,
            agency_id=None,
            actor_user_id=auth.user_id,
            action="auth.switch_membership",
            outcome="denied",
            metadata={"reason": "membership_not_available"},
        )
        await db.commit()
        raise Forbidden("membership is not available")
    # A membership gained after sign-in (e.g. a new workspace) is held to the login MFA rule:
    # an elevated role without TOTP gets the restricted "set up MFA" session.
    if active.role_key in ELEVATED_ROLES and not auth.session.mfa_setup_only:
        auth.session.mfa_setup_only = not await _totp_enabled(request, auth.access_token)
    auth.session.active_membership_id = str(active.membership_id)
    if not await store.save(auth.session_id, auth.session):
        raise Unauthorized()
    await set_db_scope(db, agency_id=active.agency_id)
    await audit(
        db,
        agency_id=active.agency_id,
        actor_user_id=auth.user_id,
        action="auth.switch_membership",
        outcome="allowed",
        target_type="membership",
        target_id=str(active.membership_id),
    )
    await db.commit()
    return Response(status_code=204)


@router.post("/logout", response_model=LogoutOut)
async def logout(
    request: Request,
    response: Response,
    auth: AuthState = Depends(current_auth),
    store: SessionStore = Depends(get_store),
    db: AsyncSession = Depends(get_db),
) -> LogoutOut:
    agency_id = None
    if auth.membership_id:
        active = await load_active_membership(
            db, user_id=auth.user_id, membership_id=auth.membership_id
        )
        agency_id = active.agency_id if active else None
    if agency_id:
        await set_db_scope(db, agency_id=agency_id)
    await audit(
        db, agency_id=agency_id, actor_user_id=auth.user_id, action="auth.logout", outcome="allowed"
    )
    await db.commit()
    if auth.session_id:
        await store.delete(auth.session_id)
    settings = _settings(request)
    response.delete_cookie(
        settings.cookie_name,
        path="/",
        secure=settings.cookie_secure,
        httponly=True,
        samesite="lax",
    )
    return LogoutOut(logout_url=_oidc(request).logout_url())


@router.post(
    "/mfa/setup",
    response_model=MfaSetupOut,
    dependencies=[Depends(rate_limit("auth", "rate_limit_auth_per_minute"))],
)
async def mfa_setup(
    request: Request, auth: AuthState = Depends(current_auth), db: AsyncSession = Depends(get_db)
) -> MfaSetupOut:
    await set_db_scope(db, user_id=auth.user_id)
    user = await repo.get_user(db, auth.user_id)
    if user is None:
        raise Unauthorized()
    try:
        secret = await request.app.state.idp.start_totp(auth.access_token)
    except Exception as exc:  # never surface provider text
        log.warning("totp setup failed", extra={"fields": {"reason": type(exc).__name__}})
        raise ServiceUnavailable("could not start two-factor setup; try again") from exc
    label = quote(f"{OTP_ISSUER}:{user.email}", safe=":@")
    uri = f"otpauth://totp/{label}?secret={secret}&issuer={quote(OTP_ISSUER)}"
    return MfaSetupOut(secret=secret, otpauth_uri=uri)


@router.post(
    "/mfa/verify",
    response_model=MfaVerifyOut,
    dependencies=[Depends(rate_limit("auth", "rate_limit_auth_per_minute"))],
)
async def mfa_verify(
    request: Request,
    response: Response,
    body: MfaVerifyIn,
    auth: AuthState = Depends(current_auth),
    store: SessionStore = Depends(get_store),
    db: AsyncSession = Depends(get_db),
) -> MfaVerifyOut:
    try:
        verified = await request.app.state.idp.verify_totp(auth.access_token, body.code)
    except Exception as exc:  # never surface provider text
        log.warning("totp verify failed", extra={"fields": {"reason": type(exc).__name__}})
        raise ServiceUnavailable("could not verify the code; try again") from exc
    if not verified:
        raise BadRequest("that code did not match; try the next one")
    await set_db_scope(db, user_id=auth.user_id)
    agency_id = None
    if auth.membership_id:
        active = await load_active_membership(
            db, user_id=auth.user_id, membership_id=auth.membership_id
        )
        agency_id = active.agency_id if active else None
    if agency_id:
        await set_db_scope(db, agency_id=agency_id)
    await audit(
        db,
        agency_id=agency_id,
        actor_user_id=auth.user_id,
        action="auth.mfa_enabled",
        outcome="allowed",
    )
    await db.commit()
    if auth.mfa_setup_only and auth.session_id:
        await store.delete(auth.session_id)
        settings = _settings(request)
        response.delete_cookie(
            settings.cookie_name,
            path="/",
            secure=settings.cookie_secure,
            httponly=True,
            samesite="lax",
        )
        return MfaVerifyOut(relogin_required=True)
    return MfaVerifyOut(relogin_required=False)
