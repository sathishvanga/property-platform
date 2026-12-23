"""The platform operator role (spec 7.2): commands, sign-in, idle timeout, refusals."""

import argparse
import hashlib
import json
import uuid
from dataclasses import asdict
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app import cli
from app.auth.sessions import SessionStore
from app.core.config import Settings
from app.marketplace import operators
from app.marketplace.operators import (
    OperatorRefused,
    grant_operator,
    list_operators,
    revoke_operator,
)
from tests.auth_helpers import bearer_for_role, login_as, login_with_role, me
from tests.factories import create_user, make_operator, set_user_erased
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito, FakeIssuer

pytestmark = pytest.mark.integration
OPERATOR_PERMISSIONS = [
    "marketplace.listings.moderate",
    "marketplace.listings.view",
    "marketplace.reports.view",
    # Migration 0024: the operator console.
    "platform.accounts.lookup",
    "platform.activity.view",
    "platform.operators.manage",
    "platform.workspaces.manage",
    "platform.workspaces.view",
]


async def _operator_rows(engine: AsyncEngine, action: str, user: uuid.UUID) -> list[str]:
    async with engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT outcome FROM audit_log WHERE agency_id IS NULL AND action = :a "
                "AND target_id = :t ORDER BY id"
            ),
            {"a": action, "t": str(user)},
        )
        return [r[0] for r in rows]


async def test_grant_list_and_revoke_by_command(migrator_engine: AsyncEngine) -> None:
    # Another operator stays, so the one made here is never the last (it could not go).
    await make_operator(migrator_engine, await create_user(migrator_engine))
    email = f"ops-{uuid.uuid4().hex[:8]}@example.com"
    user = await create_user(migrator_engine, email=email)
    assert await grant_operator(migrator_engine, email=email.upper(), granted_by="Owner") == user
    listed = {o["email"]: o for o in await list_operators(migrator_engine)}
    assert listed[email]["granted_by"] == "Owner" and listed[email]["granted_at"]
    with pytest.raises(OperatorRefused, match="already a platform operator"):
        await grant_operator(migrator_engine, email=email, granted_by="Owner")
    assert await revoke_operator(migrator_engine, email=email) == user
    assert email not in {o["email"] for o in await list_operators(migrator_engine)}
    with pytest.raises(OperatorRefused, match="not a platform operator"):
        await revoke_operator(migrator_engine, email=email)
    assert await _operator_rows(migrator_engine, "operator.grant", user) == ["allowed"]
    assert await _operator_rows(migrator_engine, "operator.revoke", user) == ["allowed"]


async def test_the_command_refuses_to_remove_the_last_operator(
    migrator_engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Security review L11. The shared test database holds other operators, so the count is
    patched here; the migration chain test removes the real last operator of a new
    database."""
    email = f"last-{uuid.uuid4().hex[:8]}@example.com"
    user = await create_user(migrator_engine, email=email)
    await grant_operator(migrator_engine, email=email, granted_by="Owner")

    async def nobody_else(db: object, user_id: uuid.UUID) -> int:
        assert user_id == user
        return 0

    monkeypatch.setattr(operators, "other_operators", nobody_else)
    with pytest.raises(OperatorRefused, match="the last platform operator"):
        await revoke_operator(migrator_engine, email=email)
    assert email in {o["email"] for o in await list_operators(migrator_engine)}
    assert await _operator_rows(migrator_engine, "operator.revoke", user) == []
    monkeypatch.undo()
    assert await revoke_operator(migrator_engine, email=email) == user


async def test_grant_refuses_unknown_and_erased_people(migrator_engine: AsyncEngine) -> None:
    with pytest.raises(OperatorRefused, match="must sign in once"):
        await grant_operator(migrator_engine, email="nobody@example.com", granted_by="Owner")
    email = f"gone-{uuid.uuid4().hex[:8]}@example.com"
    user = await create_user(migrator_engine, email=email)
    await set_user_erased(migrator_engine, user)
    with pytest.raises(OperatorRefused):
        await grant_operator(migrator_engine, email=f"erased+{user}@invalid", granted_by="Owner")


@pytest.mark.parametrize("granted_by", ["", "   ", "x" * 201])
async def test_grant_refuses_a_blank_or_overlong_granted_by(
    migrator_engine: AsyncEngine, granted_by: str
) -> None:
    email = f"ops-{uuid.uuid4().hex[:8]}@example.com"
    await create_user(migrator_engine, email=email)
    with pytest.raises(OperatorRefused, match="between 1 and 200 characters"):
        await grant_operator(migrator_engine, email=email, granted_by=granted_by)
    assert email not in {o["email"] for o in await list_operators(migrator_engine)}
    # The limits themselves are accepted (surrounding spaces do not count).
    await grant_operator(migrator_engine, email=email, granted_by=" " + "x" * 200 + " ")


async def test_operator_commands_run_as_the_owner_and_print_json(
    settings: Settings,
    migrator_engine: AsyncEngine,
    capsys: pytest.CaptureFixture[str],
) -> None:
    await make_operator(migrator_engine, await create_user(migrator_engine))  # one stays
    email = f"ops-{uuid.uuid4().hex[:8]}@example.com"
    user = await create_user(migrator_engine, email=email)
    assert not {"grant-operator", "revoke-operator", "list-operators"} & cli.APP_USER_COMMANDS
    await cli._run(argparse.Namespace(command="grant-operator", email=email, by="Owner"), settings)
    assert json.loads(capsys.readouterr().out) == {"user_id": str(user), "operator": True}
    await cli._run(argparse.Namespace(command="list-operators"), settings)
    assert email in {o["email"] for o in json.loads(capsys.readouterr().out)}
    await cli._run(argparse.Namespace(command="revoke-operator", email=email), settings)
    assert json.loads(capsys.readouterr().out) == {"user_id": str(user), "operator": False}


async def _sign_in_operator(
    client: AsyncClient, cognito: FakeCognito, engine: AsyncEngine
) -> dict[str, Any]:
    sub, email = f"sub-{uuid.uuid4()}", f"ops-{uuid.uuid4().hex[:8]}@example.com"
    user = await create_user(engine, sub=sub, email=email)
    await make_operator(engine, user)
    r = await login_as(client, cognito, sub=sub, email=email)
    assert r.status_code == 302, r.text
    return {"user": user, "sub": sub, "email": email}


async def test_operator_without_membership_signs_in_with_operator_permissions(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine, app: FastAPI
) -> None:
    await _sign_in_operator(client, cognito, migrator_engine)
    body = await me(client)
    assert body["memberships"] == [] and body["active_membership_id"] is None
    assert body["permissions"] == []
    assert body["operator_permissions"] == OPERATOR_PERMISSIONS
    # The session carries the 30-minute idle timeout from sign-in.
    store: SessionStore = app.state.session_store
    sid = client.cookies.get("session")
    assert sid is not None
    data = await store.get(sid)
    assert data is not None and data.idle_seconds == 1800
    assert (await client.get("/api/v1/operator/reports")).status_code == 200


async def test_other_people_have_no_operator_permissions_and_keep_the_default_timeout(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    app: FastAPI,
) -> None:
    await login_with_role(client, cognito, idp, migrator_engine, "agency_admin")
    assert (await me(client))["operator_permissions"] == []
    data = await app.state.session_store.get(client.cookies.get("session"))
    assert data is not None and data.idle_seconds is None


async def _idle_for(store: SessionStore, sid: str, seconds: int) -> None:
    """Pretend the session's last request was `seconds` ago."""
    data = await store.get(sid)
    assert data is not None
    data.last_seen -= seconds
    key = "sess:" + hashlib.sha256(sid.encode()).hexdigest()
    await store._redis.set(key, json.dumps(asdict(data)))  # noqa: SLF001


async def test_an_operator_session_ends_after_thirty_idle_minutes(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine, app: FastAPI
) -> None:
    await _sign_in_operator(client, cognito, migrator_engine)
    store: SessionStore = app.state.session_store
    sid = client.cookies.get("session")
    assert sid is not None
    await _idle_for(store, sid, 29 * 60)
    assert (await client.get("/api/v1/operator/reports")).status_code == 200  # slides on
    await _idle_for(store, sid, 31 * 60)
    assert (await client.get("/api/v1/operator/reports")).status_code == 401


async def test_a_member_made_operator_mid_session_gets_the_cap_on_first_operator_request(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    app: FastAPI,
) -> None:
    admin = await login_with_role(client, cognito, idp, migrator_engine, "agency_admin")
    await make_operator(migrator_engine, admin["user"])
    sid = client.cookies.get("session")
    assert (await app.state.session_store.get(sid)).idle_seconds is None
    assert (await client.get("/api/v1/operator/reports")).status_code == 200
    assert (await app.state.session_store.get(sid)).idle_seconds == 1800
    # Still a member: agency routes keep working in the same session.
    assert (await client.get("/api/v1/properties")).status_code == 200


@pytest.mark.parametrize("mode", ["cookie", "bearer"])
async def test_operator_routes_refuse_non_operators_and_audit_it(
    mode: str,
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    if mode == "cookie":
        caller = await login_with_role(client, cognito, idp, migrator_engine, "agency_admin")
        h = {"X-CSRF-Token": caller["csrf"]}
    else:
        caller = await bearer_for_role(issuer, idp, migrator_engine, "agency_admin")
        h = caller["headers"]
    r = await client.get("/api/v1/operator/reports", headers=h)
    assert (r.status_code, r.json()["type"]) == (403, "forbidden")
    async with migrator_engine.connect() as conn:
        denied = (
            await conn.execute(
                text(
                    "SELECT count(*) FROM audit_log WHERE agency_id IS NULL AND actor_user_id = :u "
                    "AND action = 'permission.marketplace.reports.view' AND outcome = 'denied'"
                ),
                {"u": caller["user"]},
            )
        ).scalar_one()
    assert denied == 1


async def test_operator_writes_need_the_csrf_token(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    await _sign_in_operator(client, cognito, migrator_engine)
    r = await client.post("/api/v1/operator/listings/abcdefABCDEF/dismiss")
    assert (r.status_code, r.json()["type"]) == (403, "csrf-failed")


async def test_a_bearer_operator_is_accepted_with_no_session_or_idle_cap(
    client: AsyncClient,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
    app: FastAPI,
) -> None:
    caller = await bearer_for_role(issuer, idp, migrator_engine, "agency_admin")
    await make_operator(migrator_engine, caller["user"])
    client.cookies.clear()
    r = await client.get("/api/v1/operator/reports", headers=caller["headers"])
    assert r.status_code == 200, r.text
    assert client.cookies.get("session") is None  # no session, so no idle window to cap
    write = await client.post(
        "/api/v1/operator/listings/abcdefABCDEF/dismiss", headers=caller["headers"]
    )
    assert write.status_code == 409  # authorised and past CSRF (bearer needs none)
