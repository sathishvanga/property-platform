import hmac
import logging
import re
import secrets
import time
from datetime import timedelta
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.access import repository as repo
from app.access.invites import SUSPENDED_INVITE_MESSAGE, open_invites
from app.access.models import MembershipStatus
from app.access.service import activate_invites, audit, load_active_membership
from app.auth.deps import AuthState, current_auth, get_store
from app.auth.oidc import InvalidToken, OidcClient, OidcError, new_pkce
from app.auth.schemas import (
    AcceptInvitesIn,
    LogoutOut,
    MembershipOut,
    MeOut,
    NewMembershipOut,
    PendingInviteOut,
    ProfileIn,
    SwitchMembershipIn,
    UserOut,
)
from app.auth.service import finish_login
from app.auth.sessions import OAUTH_STATE_TTL, SessionData, SessionStore, hash_binding
from app.core.config import Settings
from app.core.db import get_db, set_db_scope
from app.core.errors import BadRequest, Forbidden, NotFound, Unauthorized, WorkspaceSuspended
from app.core.ratelimit import rate_limit
from app.marketplace.operators import is_operator, operator_permissions

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
# The only places a login may return to: the apply page of a listing (or its viewing form, by
# that one fixed anchor), agency and workspace sign-up and the invite link (spec 12, D6).
# Anything else is ignored, so the login endpoint can never be used as an open redirect. The app's
# loginRedirect.ts holds the same list.
RETURN_TO_PATTERN = re.compile(
    r"/apply/[A-Za-z0-9]{12}(?:#viewing)?|/start-agency|/start-workspace|/join"
)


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
    target = safe_return_to(return_to)
    await store.put_oauth_state(state, pkce.verifier, nonce, binding, return_to=target)
    settings = _settings(request)
    # Someone starting an agency is new here: open the form that creates an account.
    url = _oidc(request).authorize_url(
        state, pkce.challenge, nonce, sign_up=target == "/start-agency"
    )
    response = RedirectResponse(url, 302)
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

    outcome = await finish_login(
        db, id_claims=id_claims, invite_valid_days=settings.invite_valid_days
    )
    await db.commit()
    if outcome.refused or outcome.user_id is None:
        return _app_redirect(settings, "/?login_error=failed")

    # Operators get the shorter idle timeout from the start (spec 7.2).
    operator = await is_operator(db, outcome.user_id)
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
            new_membership_ids=[str(i) for i in outcome.new_membership_ids],
            idle_seconds=settings.operator_session_idle_seconds if operator else None,
        )
    )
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
async def me(
    request: Request,
    auth: AuthState = Depends(current_auth),
    db: AsyncSession = Depends(get_db),
) -> MeOut:
    await set_db_scope(db, user_id=auth.user_id)
    user = await repo.get_user(db, auth.user_id)
    if user is None:
        raise Unauthorized()
    every = await repo.list_user_memberships(db, auth.user_id)
    memberships = [m for m in every if m.status == MembershipStatus.active]
    valid_days = _settings(request).invite_valid_days
    permissions: list[str] = []
    active_membership_id: UUID | None = None
    if auth.membership_id:
        active = await load_active_membership(
            db, user_id=auth.user_id, membership_id=auth.membership_id
        )
        if active:
            permissions = sorted(active.permissions)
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
                agency_status=m.agency_status,
                advertising_status=m.advertising_status,
            )
            for m in memberships
        ],
        active_membership_id=active_membership_id,
        role_lost=auth.membership_id is not None and active_membership_id is None,
        permissions=permissions,
        csrf_token=auth.session.csrf_token if auth.session else None,
        new_memberships=[
            NewMembershipOut(
                id=m.id, agency_name=m.agency_name, agency_kind=m.agency_kind, role=m.role_key
            )
            for m in memberships
            if str(m.id) in pending_notice
        ],
        operator_permissions=sorted(await operator_permissions(db, auth.user_id)),
        support_email=_settings(request).support_email or None,
        public_site_url=_settings(request).public_site_url or None,
        pending_invites=[
            PendingInviteOut(
                membership_id=m.id,
                agency_name=m.agency_name,
                agency_kind=m.agency_kind,
                role=m.role_key,
                invited_at=m.invite_sent_at,
                expires_at=m.invite_sent_at + timedelta(days=valid_days),
                agency_status=m.agency_status,
            )
            for m in open_invites(every, valid_days)
            if m.invite_sent_at is not None
        ],
    )


@router.patch(
    "/me",
    status_code=204,
    response_class=Response,
    dependencies=[Depends(rate_limit("auth", "rate_limit_auth_per_minute"))],
)
async def update_me(
    body: ProfileIn,
    auth: AuthState = Depends(current_auth),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """The caller's own name, with or without a workspace (self sign-up collects none)."""
    await set_db_scope(db, user_id=auth.user_id)
    await repo.set_full_name(db, auth.user_id, body.full_name)
    await audit(
        db,
        agency_id=None,
        actor_user_id=auth.user_id,
        action="user.update_name",
        outcome="allowed",
        target_type="user",
        target_id=str(auth.user_id),
    )
    await db.commit()
    return Response(status_code=204)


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


@router.post(
    "/me/invites/accept",
    status_code=204,
    response_class=Response,
    dependencies=[Depends(rate_limit("auth", "rate_limit_auth_per_minute"))],
)
async def accept_invites(
    request: Request,
    body: AcceptInvitesIn | None = None,
    auth: AuthState = Depends(current_auth),
    store: SessionStore = Depends(get_store),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Accept the invites waiting for the signed-in person (spec 12, D21 and D51): the one
    named in the body, or every one when there is no body. This is the only way an invite
    becomes access for a person who has signed in before. There is no decline; an unwanted
    invite expires. An invite into a suspended workspace is not accepted (D45): when it is
    the one asked for, or the only thing waiting, the answer says so."""
    valid_days = _settings(request).invite_valid_days
    only = body.membership_id if body else None
    await set_db_scope(db, user_id=auth.user_id)
    waiting = open_invites(await repo.list_user_memberships(db, auth.user_id), valid_days)
    if only is not None and only not in {m.id for m in waiting}:
        raise NotFound("invite not found")
    activated = [
        m_id
        for m_id, _ in await activate_invites(db, auth.user_id, valid_days=valid_days, only=only)
    ]
    every = await repo.list_user_memberships(db, auth.user_id)
    if not activated:
        if any(m.agency_status == "suspended" for m in waiting if only in (None, m.id)):
            raise WorkspaceSuspended(SUSPENDED_INVITE_MESSAGE)
        return Response(status_code=204)
    await db.commit()
    if auth.session is not None and auth.session_id is not None:
        # The "You now have access" notice names each one (spec 12, 9.9).
        auth.session.new_membership_ids = [
            *auth.session.new_membership_ids,
            *(str(m_id) for m_id in activated),
        ]
        working = {m.id for m in every if m.status == MembershipStatus.active} - set(activated)
        if auth.membership_id not in working:
            # Nothing was open (the no-access screen, or a role that has ended): open the
            # accepted workspace, as the next sign-in would.
            accepted = [m for m in every if m.id in activated]
            chosen = next((m for m in accepted if m.role_key != "applicant"), accepted[0])
            auth.session.active_membership_id = str(chosen.id)
        if not await store.save(auth.session_id, auth.session):
            raise Unauthorized()
    return Response(status_code=204)


@router.post("/switch-membership", status_code=204, response_class=Response)
async def switch_membership(
    body: SwitchMembershipIn,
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
