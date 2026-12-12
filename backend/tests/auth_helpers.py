import secrets
import time
from uuid import UUID

from fastapi import FastAPI

from app.auth.sessions import SessionData, SessionStore


async def make_session(
    app: FastAPI,
    *,
    user_id: UUID,
    sub: str,
    membership_id: UUID | None = None,
    access_token: str = "at",
    refresh_token: str = "rt",
    expires_in: int = 3600,
    mfa_setup_only: bool = False,
) -> tuple[str, str]:
    store: SessionStore = app.state.session_store
    now = time.time()
    csrf = secrets.token_urlsafe(16)
    sid = await store.create(
        SessionData(
            user_id=str(user_id),
            cognito_sub=sub,
            access_token=access_token,
            refresh_token=refresh_token,
            access_expires_at=now + expires_in,
            csrf_token=csrf,
            created_at=now,
            last_seen=now,
            active_membership_id=str(membership_id) if membership_id else None,
            mfa_setup_only=mfa_setup_only,
        )
    )
    return sid, csrf
