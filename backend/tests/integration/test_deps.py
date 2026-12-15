import asyncio
import time
import uuid
from collections.abc import AsyncIterator, Callable

import httpx
import pytest
from asgi_lifespan import LifespanManager
from fastapi import APIRouter, Depends, FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.auth import deps
from app.auth.deps import Ctx, require
from app.auth.oidc import RefreshRejected
from tests.auth_helpers import make_session
from tests.factories import (
    create_agency,
    create_membership,
    create_self_managed_workspace,
    create_user,
)
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito, FakeIssuer

pytestmark = pytest.mark.integration

probe = APIRouter()


@probe.get("/probe/view")
async def view(ctx: Ctx = Depends(require("staff.view"))) -> dict[str, str]:
    return {"agency_id": str(ctx.agency_id), "role": ctx.role_key}


@probe.post("/probe/invite")
async def invite(ctx: Ctx = Depends(require("staff.invite"))) -> dict[str, str]:
    return {"ok": "yes"}


@probe.get("/probe/manage")
async def manage(
    ctx: Ctx = Depends(require("properties.manage", "properties.manage_own")),
) -> dict[str, str]:
    return {"role": ctx.role_key}


@pytest.fixture
async def c(app: FastAPI) -> AsyncIterator[AsyncClient]:
    app.include_router(probe)
    async with LifespanManager(app) as m:
        async with AsyncClient(
            transport=ASGITransport(app=m.app), base_url="http://test"
        ) as client:
            yield client


@pytest.fixture
async def admin(migrator_engine: AsyncEngine) -> dict[str, object]:
    agency = await create_agency(migrator_engine)
    sub = f"sub-{uuid.uuid4()}"
    user = await create_user(migrator_engine, sub=sub)
    m = await create_membership(migrator_engine, agency, user, "agency_admin")
    return {"agency": agency, "user": user, "sub": sub, "membership": m}


async def test_no_cookie_is_401(c: AsyncClient) -> None:
    r = await c.get("/probe/view")
    assert r.status_code == 401 and r.json()["type"] == "session-expired"


async def test_unknown_cookie_is_401(c: AsyncClient) -> None:
    c.cookies.set("session", "nope")
    assert (await c.get("/probe/view")).status_code == 401


async def test_valid_session_reaches_endpoint(
    c: AsyncClient, app: FastAPI, admin: dict[str, object]
) -> None:
    sid, _ = await make_session(
        app, user_id=admin["user"], sub=admin["sub"], membership_id=admin["membership"]
    )  # type: ignore[arg-type]
    c.cookies.set("session", sid)
    r = await c.get("/probe/view")
    assert r.status_code == 200
    assert r.json() == {"agency_id": str(admin["agency"]), "role": "agency_admin"}


async def test_unsafe_method_needs_csrf(
    c: AsyncClient, app: FastAPI, admin: dict[str, object]
) -> None:
    sid, csrf = await make_session(
        app, user_id=admin["user"], sub=admin["sub"], membership_id=admin["membership"]
    )  # type: ignore[arg-type]
    c.cookies.set("session", sid)
    r = await c.post("/probe/invite")
    assert r.status_code == 403 and r.json()["type"] == "csrf-failed"
    r = await c.post("/probe/invite", headers={"X-CSRF-Token": csrf})
    assert r.status_code == 200


async def test_missing_permission_is_403_and_audited(
    c: AsyncClient, app: FastAPI, migrator_engine: AsyncEngine
) -> None:
    agency = await create_agency(migrator_engine)
    sub = f"sub-{uuid.uuid4()}"
    user = await create_user(migrator_engine, sub=sub)
    m = await create_membership(migrator_engine, agency, user, "tenant")
    sid, _ = await make_session(app, user_id=user, sub=sub, membership_id=m)
    c.cookies.set("session", sid)
    r = await c.get("/probe/view")
    assert r.status_code == 403 and r.json()["type"] == "forbidden"
    async with migrator_engine.connect() as conn:
        outcome = (
            await conn.execute(
                text(
                    "SELECT outcome FROM audit_log WHERE actor_user_id = :u AND action = 'permission.staff.view'"
                ),
                {"u": user},
            )
        ).scalar_one()
    assert outcome == "denied"


async def test_removed_membership_is_403_on_next_request(
    c: AsyncClient, app: FastAPI, admin: dict[str, object], migrator_engine: AsyncEngine
) -> None:
    sid, _ = await make_session(
        app, user_id=admin["user"], sub=admin["sub"], membership_id=admin["membership"]
    )  # type: ignore[arg-type]
    c.cookies.set("session", sid)
    assert (await c.get("/probe/view")).status_code == 200
    async with migrator_engine.begin() as conn:
        await conn.execute(
            text("UPDATE memberships SET status = 'removed' WHERE id = :m"),
            {"m": admin["membership"]},
        )
    assert (await c.get("/probe/view")).status_code == 403


async def test_mfa_setup_only_session_is_blocked(
    c: AsyncClient, app: FastAPI, admin: dict[str, object]
) -> None:
    sid, _ = await make_session(
        app,
        user_id=admin["user"],
        sub=admin["sub"],
        membership_id=admin["membership"],
        mfa_setup_only=True,
    )  # type: ignore[arg-type]
    c.cookies.set("session", sid)
    r = await c.get("/probe/view")
    assert r.status_code == 403 and r.json()["type"] == "mfa-setup-required"


async def test_expiring_access_token_is_refreshed(
    c: AsyncClient, app: FastAPI, admin: dict[str, object], cognito: FakeCognito
) -> None:
    cognito.register_refresh("rt-1", str(admin["sub"]))
    sid, _ = await make_session(
        app,
        user_id=admin["user"],
        sub=admin["sub"],
        membership_id=admin["membership"],
        refresh_token="rt-1",
        expires_in=30,
    )  # type: ignore[arg-type]
    c.cookies.set("session", sid)
    assert (await c.get("/probe/view")).status_code == 200
    assert cognito.token_calls == 1
    data = await app.state.session_store.get(sid)
    assert data.access_token != "at"


async def test_failed_refresh_ends_session(
    c: AsyncClient, app: FastAPI, admin: dict[str, object], cognito: FakeCognito
) -> None:
    cognito.fail_refresh = True
    sid, _ = await make_session(
        app,
        user_id=admin["user"],
        sub=admin["sub"],
        membership_id=admin["membership"],
        expires_in=0,
    )  # type: ignore[arg-type]
    c.cookies.set("session", sid)
    assert (await c.get("/probe/view")).status_code == 401
    assert await app.state.session_store.get(sid) is None


async def test_bearer_token_with_membership_header(
    c: AsyncClient, admin: dict[str, object], issuer: FakeIssuer, idp: FakeIdentityProvider
) -> None:
    idp.totp_subs.add(str(admin["sub"]))
    token = issuer.access_token(str(admin["sub"]))
    headers = {"Authorization": f"Bearer {token}", "X-Membership-Id": str(admin["membership"])}
    assert (await c.get("/probe/view", headers=headers)).status_code == 200
    # Bearer requests do not need CSRF.
    assert (await c.post("/probe/invite", headers=headers)).status_code == 200


async def test_bearer_token_rejected_when_invalid(c: AsyncClient, issuer: FakeIssuer) -> None:
    token = issuer.access_token("s", token_use="id")
    r = await c.get("/probe/view", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401


async def test_non_ascii_csrf_header_is_403_not_500(
    c: AsyncClient, app: FastAPI, admin: dict[str, object]
) -> None:
    sid, _ = await make_session(
        app, user_id=admin["user"], sub=admin["sub"], membership_id=admin["membership"]
    )  # type: ignore[arg-type]
    c.cookies.set("session", sid)
    r = await c.post("/probe/invite", headers={"X-CSRF-Token": "tökén".encode()})
    assert r.status_code == 403 and r.json()["type"] == "csrf-failed"


def _bearer(issuer: FakeIssuer, sub: object, membership: object) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {issuer.access_token(str(sub))}",
        "X-Membership-Id": str(membership),
    }


def _count_totp_calls(idp: FakeIdentityProvider) -> list[int]:
    calls = [0]
    original = idp.totp_enabled

    async def counted(access_token: str) -> bool:
        calls[0] += 1
        return await original(access_token)

    idp.totp_enabled = counted  # type: ignore[method-assign]
    return calls


async def test_bearer_elevated_role_without_totp_is_blocked(
    c: AsyncClient, admin: dict[str, object], issuer: FakeIssuer
) -> None:
    r = await c.get("/probe/view", headers=_bearer(issuer, admin["sub"], admin["membership"]))
    assert r.status_code == 403 and r.json()["type"] == "mfa-setup-required"


async def test_bearer_elevated_role_with_totp_is_cached(
    c: AsyncClient, admin: dict[str, object], issuer: FakeIssuer, idp: FakeIdentityProvider
) -> None:
    idp.totp_subs.add(str(admin["sub"]))
    calls = _count_totp_calls(idp)
    headers = _bearer(issuer, admin["sub"], admin["membership"])
    assert (await c.get("/probe/view", headers=headers)).status_code == 200
    assert (await c.get("/probe/view", headers=headers)).status_code == 200
    assert calls[0] == 1


async def test_bearer_negative_result_is_not_cached(
    c: AsyncClient, admin: dict[str, object], issuer: FakeIssuer, idp: FakeIdentityProvider
) -> None:
    headers = _bearer(issuer, admin["sub"], admin["membership"])
    assert (await c.get("/probe/view", headers=headers)).status_code == 403
    idp.totp_subs.add(str(admin["sub"]))
    assert (await c.get("/probe/view", headers=headers)).status_code == 200


async def test_bearer_idp_error_fails_closed_without_aws_text(
    c: AsyncClient,
    admin: dict[str, object],
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    caplog: pytest.LogCaptureFixture,
) -> None:
    from botocore.exceptions import ClientError

    async def boom(access_token: str) -> bool:
        raise ClientError({"Error": {"Code": "X", "Message": "secret-aws-text"}}, "GetUser")

    idp.totp_enabled = boom  # type: ignore[method-assign]
    r = await c.get("/probe/view", headers=_bearer(issuer, admin["sub"], admin["membership"]))
    assert r.status_code in (401, 403)
    assert "secret-aws-text" not in r.text
    assert any(
        getattr(rec, "fields", {}).get("error_type") == "ClientError" for rec in caplog.records
    )


async def test_bearer_non_elevated_role_does_not_call_idp(
    c: AsyncClient, migrator_engine: AsyncEngine, issuer: FakeIssuer, idp: FakeIdentityProvider
) -> None:
    agency = await create_agency(migrator_engine)
    sub = f"sub-{uuid.uuid4()}"
    user = await create_user(migrator_engine, sub=sub)
    m = await create_membership(migrator_engine, agency, user, "tenant")
    calls = _count_totp_calls(idp)
    r = await c.get("/probe/view", headers=_bearer(issuer, sub, m))
    assert r.status_code == 403 and r.json()["type"] == "forbidden"
    assert calls[0] == 0


async def test_bearer_requires_totp_when_any_active_membership_is_elevated(
    c: AsyncClient, migrator_engine: AsyncEngine, issuer: FakeIssuer, idp: FakeIdentityProvider
) -> None:
    sub = f"sub-{uuid.uuid4()}"
    user = await create_user(migrator_engine, sub=sub)
    await create_membership(
        migrator_engine, await create_agency(migrator_engine), user, "agency_staff"
    )
    landlord = await create_membership(
        migrator_engine, await create_agency(migrator_engine), user, "landlord"
    )
    headers = _bearer(issuer, sub, landlord)
    r = await c.get("/probe/view", headers=headers)
    assert r.status_code == 403 and r.json()["type"] == "mfa-setup-required"
    idp.totp_subs.add(sub)
    r = await c.get("/probe/view", headers=headers)
    assert r.status_code == 403 and r.json()["type"] == "forbidden"  # MFA ok, landlord lacks perm


async def test_bearer_removed_elevated_membership_does_not_force_totp(
    c: AsyncClient, migrator_engine: AsyncEngine, issuer: FakeIssuer, idp: FakeIdentityProvider
) -> None:
    sub = f"sub-{uuid.uuid4()}"
    user = await create_user(migrator_engine, sub=sub)
    await create_membership(
        migrator_engine, await create_agency(migrator_engine), user, "agency_staff", "removed"
    )
    tenant = await create_membership(
        migrator_engine, await create_agency(migrator_engine), user, "tenant"
    )
    calls = _count_totp_calls(idp)
    r = await c.get("/probe/view", headers=_bearer(issuer, sub, tenant))
    assert r.status_code == 403 and r.json()["type"] == "forbidden" and calls[0] == 0


async def _expiring_session(
    app: FastAPI, admin: dict[str, object], cognito: FakeCognito, expires_in: int = 30
) -> str:
    cognito.register_refresh("rt-1", str(admin["sub"]))
    sid, _ = await make_session(
        app,
        user_id=admin["user"],
        sub=admin["sub"],
        membership_id=admin["membership"],
        refresh_token="rt-1",
        expires_in=expires_in,
    )  # type: ignore[arg-type]
    return sid


async def test_refresh_stores_the_rotated_refresh_token(
    c: AsyncClient, app: FastAPI, admin: dict[str, object], cognito: FakeCognito
) -> None:
    cognito.rotate_refresh = True
    sid = await _expiring_session(app, admin, cognito)
    c.cookies.set("session", sid)
    assert (await c.get("/probe/view")).status_code == 200
    data = await app.state.session_store.get(sid)
    assert cognito.last_refresh_token is not None
    assert data.refresh_token == cognito.last_refresh_token
    assert data.refresh_token != "rt-1"
    # The stored token works for the next refresh.
    data.access_expires_at = 0
    await app.state.session_store.save(sid, data)
    assert (await c.get("/probe/view")).status_code == 200
    assert cognito.token_calls == 2


async def test_refresh_without_a_new_token_keeps_the_old_one(
    c: AsyncClient, app: FastAPI, admin: dict[str, object], cognito: FakeCognito
) -> None:
    sid = await _expiring_session(app, admin, cognito)
    c.cookies.set("session", sid)
    assert (await c.get("/probe/view")).status_code == 200
    data = await app.state.session_store.get(sid)
    assert data.refresh_token == "rt-1"


async def test_concurrent_requests_refresh_once(
    c: AsyncClient, app: FastAPI, admin: dict[str, object], cognito: FakeCognito
) -> None:
    cognito.rotate_refresh = True
    cognito.refresh_delay = 0.2
    sid = await _expiring_session(app, admin, cognito)
    c.cookies.set("session", sid)
    responses = await asyncio.gather(*(c.get("/probe/view") for _ in range(4)))
    assert [r.status_code for r in responses] == [200] * 4
    assert cognito.token_calls == 1
    data = await app.state.session_store.get(sid)
    assert data.refresh_token == cognito.last_refresh_token


async def test_stuck_refresh_lock_gives_a_retryable_error_and_keeps_the_session(
    c: AsyncClient,
    app: FastAPI,
    admin: dict[str, object],
    cognito: FakeCognito,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sid = await _expiring_session(app, admin, cognito, expires_in=0)
    store = app.state.session_store
    monkeypatch.setattr(deps, "REFRESH_LOCK_WAIT_SECONDS", 0.2)
    assert await store._redis.set(store.refresh_lock_key(sid), "other", nx=True, ex=30)
    c.cookies.set("session", sid)
    r = await c.get("/probe/view")
    assert r.status_code == 503 and r.headers["Retry-After"]
    assert cognito.token_calls == 0
    assert await store.get(sid) is not None


async def test_invalid_grant_on_a_rotated_token_ends_session(
    c: AsyncClient, app: FastAPI, admin: dict[str, object], cognito: FakeCognito
) -> None:
    cognito.rotate_refresh = True
    sid = await _expiring_session(app, admin, cognito)
    c.cookies.set("session", sid)
    assert (await c.get("/probe/view")).status_code == 200
    data = await app.state.session_store.get(sid)
    data.refresh_token = "rt-1"  # the retired token
    data.access_expires_at = 0
    await app.state.session_store.save(sid, data)
    assert (await c.get("/probe/view")).status_code == 401
    assert await app.state.session_store.get(sid) is None


async def test_lock_wait_timeout_never_calls_cognito_or_ends_session(
    c: AsyncClient,
    app: FastAPI,
    admin: dict[str, object],
    cognito: FakeCognito,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cognito.rotate_refresh = True
    cognito.refresh_delay = 0.8  # the holder is slow, longer than the waiter is willing to wait
    monkeypatch.setattr(deps, "REFRESH_LOCK_WAIT_SECONDS", 0.2)
    sid = await _expiring_session(app, admin, cognito, expires_in=0)
    c.cookies.set("session", sid)
    first, second = await asyncio.gather(c.get("/probe/view"), c.get("/probe/view"))
    codes = sorted([first.status_code, second.status_code])
    assert codes == [200, 503]
    waiter = first if first.status_code == 503 else second
    assert waiter.headers["Retry-After"]
    assert cognito.token_calls == 1
    data = await app.state.session_store.get(sid)
    assert data is not None and data.refresh_token == cognito.last_refresh_token
    # Once the holder has finished, a retry just works.
    assert (await c.get("/probe/view")).status_code == 200


async def test_refresh_call_is_bounded_and_keeps_the_session(
    c: AsyncClient,
    app: FastAPI,
    admin: dict[str, object],
    cognito: FakeCognito,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cognito.refresh_delay = 1.0
    monkeypatch.setattr(deps, "REFRESH_CALL_BUDGET_SECONDS", 0.2)
    sid = await _expiring_session(app, admin, cognito)
    c.cookies.set("session", sid)
    r = await c.get("/probe/view")
    assert r.status_code == 503 and r.headers["Retry-After"]
    assert await app.state.session_store.get(sid) is not None


async def test_invalid_grant_after_another_request_rotated_keeps_newer_tokens(
    c: AsyncClient,
    app: FastAPI,
    admin: dict[str, object],
    cognito: FakeCognito,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sid = await _expiring_session(app, admin, cognito)
    store = app.state.session_store

    async def lose_the_race(refresh_token: str) -> None:
        # Another request stored rotated tokens while this call was in flight, then this one
        # was refused because its token had been retired.
        newer = await store.get(sid)
        newer.refresh_token = "rt-2"
        newer.access_token = "at-2"
        newer.access_expires_at = time.time() + 3000
        newer.token_version += 1
        await store.save(sid, newer)
        raise RefreshRejected("token endpoint returned invalid_grant")

    monkeypatch.setattr(app.state.oidc, "refresh", lose_the_race)
    c.cookies.set("session", sid)
    assert (await c.get("/probe/view")).status_code == 200
    data = await store.get(sid)
    assert data is not None and data.refresh_token == "rt-2"


async def test_rotated_token_is_saved_even_if_the_request_is_cancelled(
    c: AsyncClient, app: FastAPI, admin: dict[str, object], cognito: FakeCognito
) -> None:
    cognito.rotate_refresh = True
    cognito.refresh_delay = 0.3
    sid = await _expiring_session(app, admin, cognito)
    c.cookies.set("session", sid)
    task = asyncio.ensure_future(c.get("/probe/view"))
    await asyncio.sleep(0.1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.sleep(0.6)
    data = await app.state.session_store.get(sid)
    assert data is not None and data.refresh_token == cognito.last_refresh_token


def _fault(kind: str) -> "Callable[[], httpx.Response]":
    def raise_(exc: Exception) -> "Callable[[], httpx.Response]":
        def f() -> httpx.Response:
            raise exc

        return f

    return {
        "read-timeout": raise_(httpx.ReadTimeout("slow")),
        "connect-error": raise_(httpx.ConnectError("down")),
        "500": lambda: httpx.Response(500),
        "503": lambda: httpx.Response(503, json={"message": "busy"}),
        "429": lambda: httpx.Response(429, json={"message": "slow down"}),
        "non-json-200": lambda: httpx.Response(200, text="<html>gateway</html>"),
        "400-other": lambda: httpx.Response(400, json={"error": "invalid_client"}),
        "400-no-body": lambda: httpx.Response(400, text="bad"),
    }[kind]


@pytest.mark.parametrize(
    "kind",
    [
        "read-timeout",
        "connect-error",
        "500",
        "503",
        "429",
        "non-json-200",
        "400-other",
        "400-no-body",
    ],
)
async def test_transient_token_endpoint_failures_keep_the_session(
    c: AsyncClient, app: FastAPI, admin: dict[str, object], cognito: FakeCognito, kind: str
) -> None:
    cognito.refresh_fault = _fault(kind)
    sid = await _expiring_session(app, admin, cognito)
    c.cookies.set("session", sid)
    r = await c.get("/probe/view")
    assert r.status_code == 503 and r.headers["Retry-After"]
    data = await app.state.session_store.get(sid)
    assert data is not None and data.refresh_token == "rt-1"
    # Cognito recovers: the very next request refreshes normally.
    cognito.refresh_fault = None
    assert (await c.get("/probe/view")).status_code == 200


async def test_invalid_grant_response_ends_the_session(
    c: AsyncClient, app: FastAPI, admin: dict[str, object], cognito: FakeCognito
) -> None:
    cognito.refresh_fault = lambda: httpx.Response(400, json={"error": "invalid_grant"})
    sid = await _expiring_session(app, admin, cognito)
    c.cookies.set("session", sid)
    assert (await c.get("/probe/view")).status_code == 401
    assert await app.state.session_store.get(sid) is None


async def test_waiter_with_a_still_valid_access_token_is_not_failed(
    c: AsyncClient,
    app: FastAPI,
    admin: dict[str, object],
    cognito: FakeCognito,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cognito.refresh_delay = 0.8
    monkeypatch.setattr(deps, "REFRESH_LOCK_WAIT_SECONDS", 0.2)
    sid = await _expiring_session(app, admin, cognito)  # expires in 30 s: inside the 60 s margin
    c.cookies.set("session", sid)
    first, second = await asyncio.gather(c.get("/probe/view"), c.get("/probe/view"))
    assert first.status_code == second.status_code == 200


async def _session_for(app: FastAPI, engine: AsyncEngine, agency: uuid.UUID, role: str) -> str:
    sub = f"sub-{uuid.uuid4()}"
    user = await create_user(engine, sub=sub)
    membership = await create_membership(engine, agency, user, role)
    sid, _ = await make_session(app, user_id=user, sub=sub, membership_id=membership)
    return sid


@pytest.mark.parametrize("role", ["agency_staff", "landlord"])
async def test_require_accepts_any_of_the_given_permissions(
    c: AsyncClient, app: FastAPI, migrator_engine: AsyncEngine, role: str
) -> None:
    agency = await create_agency(migrator_engine)
    c.cookies.set("session", await _session_for(app, migrator_engine, agency, role))
    r = await c.get("/probe/manage")
    assert r.status_code == 200 and r.json() == {"role": role}


async def test_require_with_alternatives_audits_the_refusal_under_the_first(
    c: AsyncClient, app: FastAPI, migrator_engine: AsyncEngine
) -> None:
    agency = await create_agency(migrator_engine)
    c.cookies.set("session", await _session_for(app, migrator_engine, agency, "tenant"))
    r = await c.get("/probe/manage")
    assert r.status_code == 403 and r.json()["type"] == "forbidden"
    async with migrator_engine.connect() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT outcome, target_id, metadata FROM audit_log "
                    "WHERE agency_id = :a AND action = 'permission.properties.manage'"
                ),
                {"a": agency},
            )
        ).one()
    assert tuple(row) == (
        "denied",
        "properties.manage",
        {"alternatives": ["properties.manage_own"]},
    )


async def test_own_permissions_do_not_apply_in_a_self_managed_workspace(
    c: AsyncClient, app: FastAPI, migrator_engine: AsyncEngine
) -> None:
    """A co-owner holds the `landlord` role in someone's workspace: no `_own` permissions."""
    workspace, _ = await create_self_managed_workspace(
        migrator_engine, await create_user(migrator_engine)
    )
    c.cookies.set("session", await _session_for(app, migrator_engine, workspace, "landlord"))
    assert (await c.get("/probe/manage")).status_code == 403
