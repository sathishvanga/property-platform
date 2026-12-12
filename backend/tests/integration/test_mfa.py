import uuid

import pytest
from botocore.exceptions import ClientError
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import login_as, me
from tests.factories import create_agency, create_membership, create_user
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito

pytestmark = pytest.mark.integration


async def _user(engine: AsyncEngine, role: str) -> tuple[str, str]:
    sub, email = f"sub-{uuid.uuid4()}", f"m-{uuid.uuid4().hex[:8]}@example.test"
    agency = await create_agency(engine)
    await create_membership(engine, agency, await create_user(engine, sub=sub, email=email), role)
    return sub, email


async def test_staff_enrols_totp_then_relogs_with_full_session(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    sub, email = await _user(migrator_engine, "agency_staff")
    await login_as(client, cognito, sub=sub, email=email)
    csrf = {"X-CSRF-Token": (await me(client))["csrf_token"]}

    r = await client.post("/api/v1/auth/mfa/setup", headers=csrf)
    assert r.status_code == 200
    body = r.json()
    assert body["secret"] == "JBSWY3DPEHPK3PXP"
    assert body["otpauth_uri"].startswith("otpauth://totp/Property%20Platform:")
    assert "secret=JBSWY3DPEHPK3PXP" in body["otpauth_uri"]

    bad = await client.post("/api/v1/auth/mfa/verify", json={"code": "000000"}, headers=csrf)
    assert bad.status_code == 400

    ok = await client.post("/api/v1/auth/mfa/verify", json={"code": "123456"}, headers=csrf)
    assert ok.status_code == 200 and ok.json() == {"relogin_required": True}
    assert (await client.get("/api/v1/auth/me")).status_code == 401

    r = await login_as(client, cognito, sub=sub, email=email)
    assert r.headers["location"] == "http://test/"
    assert (await me(client))["mfa_setup_required"] is False


async def test_landlord_can_opt_in_without_relogin(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    sub, email = await _user(migrator_engine, "landlord")
    await login_as(client, cognito, sub=sub, email=email)
    csrf = {"X-CSRF-Token": (await me(client))["csrf_token"]}
    await client.post("/api/v1/auth/mfa/setup", headers=csrf)
    ok = await client.post("/api/v1/auth/mfa/verify", json={"code": "123456"}, headers=csrf)
    assert ok.json() == {"relogin_required": False}
    assert (await client.get("/api/v1/auth/me")).status_code == 200


async def test_code_must_be_six_digits(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    sub, email = await _user(migrator_engine, "tenant")
    await login_as(client, cognito, sub=sub, email=email)
    csrf = {"X-CSRF-Token": (await me(client))["csrf_token"]}
    r = await client.post("/api/v1/auth/mfa/verify", json={"code": "12ab"}, headers=csrf)
    assert r.status_code == 422


async def test_idp_failure_becomes_problem_without_aws_text(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sub, email = await _user(migrator_engine, "landlord")
    await login_as(client, cognito, sub=sub, email=email)
    csrf = {"X-CSRF-Token": (await me(client))["csrf_token"]}

    async def boom(*_a: object, **_k: object) -> object:
        raise ClientError(
            {"Error": {"Code": "InternalErrorException", "Message": "AWS-LEAK"}}, "op"
        )

    monkeypatch.setattr(idp, "start_totp", boom)
    monkeypatch.setattr(idp, "verify_totp", boom)
    for path, payload in (("setup", None), ("verify", {"code": "123456"})):
        r = await client.post(f"/api/v1/auth/mfa/{path}", json=payload, headers=csrf)
        assert r.status_code == 503
        assert r.json()["type"].endswith("service-unavailable")
        assert "AWS-LEAK" not in r.text
