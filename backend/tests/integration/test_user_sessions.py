import uuid
from collections.abc import AsyncIterator
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from asgi_lifespan import LifespanManager
from fastapi import APIRouter, Depends, FastAPI
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.auth.deps import Ctx, UserCtx, require, require_user
from tests.auth_helpers import make_session, me
from tests.factories import create_agency, create_membership, create_user
from tests.oidc_fakes import FakeCognito, FakeIssuer

pytestmark = pytest.mark.integration
APPLY_PATH = "/apply/k3J9xQ2mP0aZ"

probe = APIRouter()


@probe.get("/probe/user")
async def user_probe(u: UserCtx = Depends(require_user)) -> dict[str, str]:
    return {"user_id": str(u.user_id)}


@probe.post("/probe/user")
async def user_probe_write(u: UserCtx = Depends(require_user)) -> dict[str, str]:
    rows = (await u.db.execute(text("SELECT count(*) FROM audit_log"))).scalar_one()
    return {"user_id": str(u.user_id), "visible_audit_rows": str(rows)}


@probe.get("/probe/profile")
async def profile_probe(ctx: Ctx = Depends(require("profile.view"))) -> dict[str, str]:
    return {"membership_id": str(ctx.membership_id), "agency_id": str(ctx.agency_id)}


@pytest.fixture
async def c(app: FastAPI) -> AsyncIterator[AsyncClient]:
    app.include_router(probe)
    async with LifespanManager(app) as m:
        async with AsyncClient(
            transport=ASGITransport(app=m.app), base_url="http://test"
        ) as client:
            yield client


def _with_session(client: AsyncClient, sid: str) -> AsyncClient:
    client.cookies.clear()
    client.cookies.set("session", sid)
    return client


def _ids() -> tuple[str, str]:
    return f"sub-{uuid.uuid4()}", f"u-{uuid.uuid4().hex[:10]}@example.test"


async def _login(
    client: AsyncClient,
    cognito: FakeCognito,
    *,
    sub: str,
    email: str,
    return_to: str | None = None,
    email_verified: bool = True,
) -> Response:
    params = {"return_to": return_to} if return_to is not None else {}
    r = await client.get("/api/v1/auth/login", params=params)
    assert r.status_code == 302
    q = parse_qs(urlparse(r.headers["location"]).query)
    code = cognito.authorize(
        nonce=q["nonce"][0], sub=sub, email=email, email_verified=email_verified
    )
    return await client.get("/api/v1/auth/callback", params={"code": code, "state": q["state"][0]})


async def test_new_user_returns_to_apply_page(c: AsyncClient, cognito: FakeCognito) -> None:
    sub, email = _ids()
    r = await _login(c, cognito, sub=sub, email=email, return_to=APPLY_PATH)
    assert r.headers["location"] == f"http://test{APPLY_PATH}"
    assert (await me(c))["memberships"] == []


async def test_someone_asking_for_a_viewing_returns_to_the_viewing_form(
    c: AsyncClient, cognito: FakeCognito
) -> None:
    sub, email = _ids()
    r = await _login(c, cognito, sub=sub, email=email, return_to=f"{APPLY_PATH}#viewing")
    assert r.headers["location"] == f"http://test{APPLY_PATH}#viewing"


@pytest.mark.parametrize(
    "return_to",
    [
        "https://evil.example/apply/k3J9xQ2mP0aZ",
        "//evil.example/apply/k3J9xQ2mP0aZ",
        "/apply/k3J9xQ2mP0aZ\n",
        "/properties",
        "/apply/short",
    ],
)
async def test_unsafe_return_to_is_ignored(
    c: AsyncClient, cognito: FakeCognito, return_to: str
) -> None:
    sub, email = _ids()
    r = await _login(c, cognito, sub=sub, email=email, return_to=return_to)
    assert r.headers["location"] == "http://test/"


async def test_return_to_is_never_put_on_the_provider_url(c: AsyncClient) -> None:
    r = await c.get("/api/v1/auth/login", params={"return_to": APPLY_PATH})
    assert "apply" not in r.headers["location"]


async def test_member_also_returns_to_apply_page(
    c: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    sub, email = _ids()
    agency = await create_agency(migrator_engine)
    user = await create_user(migrator_engine, sub=sub, email=email)
    await create_membership(migrator_engine, agency, user, "tenant")
    r = await _login(c, cognito, sub=sub, email=email, return_to=APPLY_PATH)
    assert r.headers["location"] == f"http://test{APPLY_PATH}"


async def test_staff_also_returns_to_apply_page(
    c: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    sub, email = _ids()
    agency = await create_agency(migrator_engine)
    user = await create_user(migrator_engine, sub=sub, email=email)
    await create_membership(migrator_engine, agency, user, "agency_staff")
    r = await _login(c, cognito, sub=sub, email=email, return_to=APPLY_PATH)
    assert r.headers["location"] == f"http://test{APPLY_PATH}"


async def test_unverified_new_identity_is_refused_without_a_user_row(
    c: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    sub, email = _ids()
    r = await _login(c, cognito, sub=sub, email=email, email_verified=False)
    assert r.headers["location"] == "http://test/?login_error=failed"
    assert not any(x.startswith("session=") for x in r.headers.get_list("set-cookie"))
    async with migrator_engine.connect() as conn:
        users = (
            await conn.execute(text("SELECT count(*) FROM users WHERE email = :e"), {"e": email})
        ).scalar_one()
    assert users == 0


async def test_user_only_session_cannot_reach_agency_routes(
    c: AsyncClient, cognito: FakeCognito
) -> None:
    sub, email = _ids()
    await _login(c, cognito, sub=sub, email=email)
    csrf = (await me(c))["csrf_token"]
    assert (await c.get("/api/v1/members")).status_code == 403
    assert (await c.get("/api/v1/audit")).status_code == 403
    r = await c.post(
        "/api/v1/members/invite",
        headers={"X-CSRF-Token": csrf},
        json={"email": "x@example.test", "full_name": "X", "role": "tenant"},
    )
    assert r.status_code == 403
    r = await c.post(
        "/api/v1/auth/switch-membership",
        headers={"X-CSRF-Token": csrf},
        json={"membership_id": str(uuid.uuid4())},
    )
    assert r.status_code == 403
    assert (await c.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf})).status_code == 200
    assert (await c.get("/api/v1/auth/me")).status_code == 401


async def test_require_user_accepts_user_only_and_member_sessions(
    c: AsyncClient, app: FastAPI, migrator_engine: AsyncEngine
) -> None:
    lone = await create_user(migrator_engine)
    sid, _ = await make_session(app, user_id=lone, sub="s1")
    r = await _with_session(c, sid).get("/probe/user")
    assert r.status_code == 200 and r.json() == {"user_id": str(lone)}

    agency = await create_agency(migrator_engine)
    member = await create_user(migrator_engine)
    membership = await create_membership(migrator_engine, agency, member, "tenant")
    sid2, _ = await make_session(app, user_id=member, sub="s2", membership_id=membership)
    assert (await _with_session(c, sid2).get("/probe/user")).status_code == 200


async def test_require_user_rules(
    c: AsyncClient, app: FastAPI, migrator_engine: AsyncEngine
) -> None:
    assert (await c.get("/probe/user")).status_code == 401
    user = await create_user(migrator_engine)
    sid, csrf = await make_session(app, user_id=user, sub="s3")
    no_csrf = await _with_session(c, sid).post("/probe/user")
    assert no_csrf.status_code == 403 and no_csrf.json()["type"] == "csrf-failed"
    ok = await _with_session(c, sid).post("/probe/user", headers={"X-CSRF-Token": csrf})
    # The user scope alone shows no agency-owned rows.
    assert ok.status_code == 200 and ok.json()["visible_audit_rows"] == "0"


async def test_require_user_with_bearer(
    c: AsyncClient, issuer: FakeIssuer, migrator_engine: AsyncEngine
) -> None:
    sub = f"sub-{uuid.uuid4()}"
    user = await create_user(migrator_engine, sub=sub)
    r = await c.get("/probe/user", headers={"Authorization": f"Bearer {issuer.access_token(sub)}"})
    assert r.status_code == 200 and r.json() == {"user_id": str(user)}


async def test_require_user_bearer_for_staff(
    c: AsyncClient, issuer: FakeIssuer, migrator_engine: AsyncEngine
) -> None:
    sub = f"sub-{uuid.uuid4()}"
    user = await create_user(migrator_engine, sub=sub)
    await create_membership(
        migrator_engine, await create_agency(migrator_engine), user, "agency_staff"
    )
    headers = {"Authorization": f"Bearer {issuer.access_token(sub)}"}
    r = await c.get("/probe/user", headers=headers)
    assert r.status_code == 200 and r.json() == {"user_id": str(user)}


async def _user_id(engine: AsyncEngine, sub: str) -> uuid.UUID:
    async with engine.connect() as conn:
        found: uuid.UUID = (
            await conn.execute(text("SELECT id FROM users WHERE cognito_sub = :s"), {"s": sub})
        ).scalar_one()
    return found


async def _switch(client: AsyncClient, csrf: str, membership_id: uuid.UUID) -> Response:
    return await client.post(
        "/api/v1/auth/switch-membership",
        headers={"X-CSRF-Token": csrf},
        json={"membership_id": str(membership_id)},
    )


async def test_user_only_session_can_switch_to_a_new_membership(
    c: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    # The apply flow: a user-only session gains a membership after login (the applicant
    # membership in B10), the frontend refetches /me and switches to it without signing in again.
    sub, email = _ids()
    await _login(c, cognito, sub=sub, email=email)
    before = await me(c)
    assert before["active_membership_id"] is None
    assert before["memberships"] == []
    assert (await c.get("/probe/profile")).status_code == 403  # require(...) needs a membership

    agency = await create_agency(migrator_engine)
    membership = await create_membership(
        migrator_engine, agency, await _user_id(migrator_engine, sub), "tenant"
    )
    after = await me(c)  # /me reads memberships from the database, not from the session
    assert [m["id"] for m in after["memberships"]] == [str(membership)]
    assert after["active_membership_id"] is None

    assert (await _switch(c, after["csrf_token"], membership)).status_code == 204
    switched = await me(c)
    assert switched["active_membership_id"] == str(membership)
    assert "profile.view" in switched["permissions"]
    r = await c.get("/probe/profile")  # require(...) routes now run with this membership
    assert r.status_code == 200
    assert r.json() == {"membership_id": str(membership), "agency_id": str(agency)}


async def test_user_only_session_cannot_switch_to_a_membership_it_does_not_hold(
    c: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    sub, email = _ids()
    await _login(c, cognito, sub=sub, email=email)
    agency = await create_agency(migrator_engine)
    someone_else = await create_user(migrator_engine)
    foreign = await create_membership(migrator_engine, agency, someone_else, "tenant")
    removed = await create_membership(
        migrator_engine, agency, await _user_id(migrator_engine, sub), "tenant", status="removed"
    )
    body = await me(c)
    for membership in (foreign, removed, uuid.uuid4()):
        r = await _switch(c, body["csrf_token"], membership)
        assert r.status_code == 403
    assert (await me(c))["active_membership_id"] is None
    assert (await c.get("/probe/profile")).status_code == 403


async def _denied_reasons(engine: AsyncEngine, user: uuid.UUID) -> list[tuple[str, str | None]]:
    async with engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT action, metadata->>'reason' FROM audit_log "
                "WHERE actor_user_id = :u AND outcome = 'denied' AND agency_id IS NULL "
                "ORDER BY created_at"
            ),
            {"u": user},
        )
        return [(a, r) for a, r in rows]


async def test_user_only_denials_are_audited(
    c: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    sub, email = _ids()
    await _login(c, cognito, sub=sub, email=email)
    user = await _user_id(migrator_engine, sub)
    csrf = (await me(c))["csrf_token"]
    assert (await c.get("/probe/profile")).status_code == 403
    assert (await _switch(c, csrf, uuid.uuid4())).status_code == 403
    rows = await _denied_reasons(migrator_engine, user)
    assert ("auth.no_active_membership", "no_active_membership") in rows
    assert ("auth.switch_membership", "membership_not_available") in rows


@pytest.mark.parametrize(
    ("return_to", "page"),
    [("/start-agency", "/signup"), ("/join", "/oauth2/authorize"), (None, "/oauth2/authorize")],
)
async def test_starting_an_agency_opens_the_create_an_account_form(
    client: AsyncClient, return_to: str | None, page: str
) -> None:
    params = {"return_to": return_to} if return_to else {}
    r = await client.get("/api/v1/auth/login", params=params)
    assert r.status_code == 302
    assert httpx.URL(r.headers["location"]).path == page
