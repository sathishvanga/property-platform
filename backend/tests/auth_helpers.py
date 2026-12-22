import secrets
import time
import uuid
from typing import Any
from urllib.parse import parse_qs, urlparse
from uuid import UUID

from fastapi import FastAPI
from httpx import AsyncClient, Response
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.auth.sessions import SessionData, SessionStore
from tests.factories import (
    create_agency,
    create_membership,
    create_self_managed_workspace,
    create_user,
    make_operator,
    workspace_owner,
)
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito, FakeIssuer


async def make_session(
    app: FastAPI,
    *,
    user_id: UUID,
    sub: str,
    membership_id: UUID | None = None,
    access_token: str = "at",
    refresh_token: str = "rt",
    expires_in: int = 3600,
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


async def login_with_role(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    engine: AsyncEngine,
    role: str,
    agency_id: UUID | None = None,
) -> dict[str, Any]:
    """Sign in (cookie session) as a new member with `role`.

    For `owner_landlord`: with no `agency_id` a new user opens a new self-managed workspace;
    with the id of an existing workspace, its owner signs in."""
    sub, email = f"sub-{uuid.uuid4()}", f"{role}-{uuid.uuid4().hex[:8]}@example.test"
    if role == "owner_landlord" and agency_id is not None:
        agency = agency_id
        user, membership, sub = await workspace_owner(engine, agency)
    elif role == "owner_landlord":
        user = await create_user(engine, sub=sub, email=email)
        agency, membership = await create_self_managed_workspace(engine, user)
    else:
        agency = agency_id or await create_agency(engine)
        user = await create_user(engine, sub=sub, email=email)
        membership = await create_membership(engine, agency, user, role)
    r = await login_as(client, cognito, sub=sub, email=email)
    assert r.status_code == 302, r.text
    csrf = (await me(client))["csrf_token"]
    return {
        "agency": agency,
        "user": user,
        "membership": membership,
        "sub": sub,
        "email": email,
        "csrf": csrf,
    }


async def bearer_for_role(
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    engine: AsyncEngine,
    role: str,
    agency_id: UUID | None = None,
    user_id: UUID | None = None,
) -> dict[str, Any]:
    """A bearer-token caller with an active membership.

    Pass `user_id` to give an existing user (e.g. a property's landlord) a token; that user
    must have been created with a known sub, so a new user is created when it is omitted.
    For `owner_landlord` the token is the workspace owner's (a new workspace and owner when
    `agency_id` is omitted)."""
    sub = f"sub-{uuid.uuid4()}"
    membership: UUID | None = None
    if role == "owner_landlord" and agency_id is not None:
        agency = agency_id
        user, membership, sub = await workspace_owner(engine, agency)
    elif role == "owner_landlord":
        user = await create_user(engine, sub=sub)
        agency, membership = await create_self_managed_workspace(engine, user)
    elif user_id is None:
        agency = agency_id or await create_agency(engine)
        user = await create_user(engine, sub=sub)
    else:
        agency = agency_id or await create_agency(engine)
        user = user_id
        async with engine.begin() as conn:
            await conn.execute(
                text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)}
            )
            sub = (
                await conn.execute(text("SELECT cognito_sub FROM users WHERE id = :u"), {"u": user})
            ).scalar_one()
            membership = (
                await conn.execute(
                    text(
                        "SELECT m.id FROM memberships m JOIN roles r ON r.id = m.role_id "
                        "WHERE m.agency_id = :a AND m.user_id = :u AND r.key = :r "
                        "AND m.status = 'active'"
                    ),
                    {"a": agency, "u": user, "r": role},
                )
            ).scalar_one_or_none()
    if membership is None:
        membership = await create_membership(engine, agency, user, role)
    return {
        "agency": agency,
        "user": user,
        "membership": membership,
        "sub": sub,
        "headers": {
            "Authorization": f"Bearer {issuer.access_token(sub)}",
            "X-Membership-Id": str(membership),
        },
    }


async def login_as_operator(
    client: AsyncClient, cognito: FakeCognito, engine: AsyncEngine, name: str = "Olive Operator"
) -> dict[str, Any]:
    """Sign in (cookie session) as a new platform operator with no membership anywhere."""
    sub, email = f"sub-{uuid.uuid4()}", f"operator-{uuid.uuid4().hex[:8]}@example.test"
    user = await create_user(engine, sub=sub, email=email, full_name=name)
    await make_operator(engine, user)
    r = await login_as(client, cognito, sub=sub, email=email, name=name)
    assert r.status_code == 302, r.text
    return {"user": user, "email": email, "csrf": (await me(client))["csrf_token"]}
