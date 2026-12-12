import secrets
import time
from typing import Any
from urllib.parse import parse_qs, urlparse
from uuid import UUID

from fastapi import FastAPI
from httpx import AsyncClient, Response

from app.auth.sessions import SessionData, SessionStore
from tests.oidc_fakes import FakeCognito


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


async def login_as(
    client: AsyncClient, cognito: FakeCognito, *, sub: str, email: str, name: str = "Test User"
) -> Response:
    r = await client.get("/api/v1/auth/login")
    assert r.status_code == 302, r.text
    q = parse_qs(urlparse(r.headers["location"]).query)
    code = cognito.authorize(nonce=q["nonce"][0], sub=sub, email=email, name=name)
    return await client.get("/api/v1/auth/callback", params={"code": code, "state": q["state"][0]})


async def me(client: AsyncClient) -> dict[str, Any]:
    r = await client.get("/api/v1/auth/me")
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body
