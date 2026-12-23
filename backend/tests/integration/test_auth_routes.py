import uuid
from urllib.parse import parse_qs, urlparse

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import Settings
from tests.auth_helpers import login_as, me
from tests.factories import create_agency, create_membership, create_user
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito, FakeIssuer

pytestmark = pytest.mark.integration


def _ids() -> tuple[str, str]:
    return f"sub-{uuid.uuid4()}", f"u-{uuid.uuid4().hex[:10]}@example.test"


async def test_login_redirects_to_cognito_with_pkce(client: AsyncClient) -> None:
    r = await client.get("/api/v1/auth/login")
    assert r.status_code == 302
    loc = urlparse(r.headers["location"])
    q = parse_qs(loc.query)
    assert f"{loc.scheme}://{loc.netloc}{loc.path}" == "https://auth.test/oauth2/authorize"
    assert q["code_challenge_method"] == ["S256"] and q["state"] and q["nonce"]


async def test_invited_landlord_logs_in_and_membership_activates(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    sub, email = _ids()
    agency = await create_agency(migrator_engine, "Prime Test")
    user = await create_user(migrator_engine, sub=sub, email=email, full_name="")
    await create_membership(migrator_engine, agency, user, "landlord", status="pending")

    r = await login_as(client, cognito, sub=sub, email=email, name="James Anderson")
    assert r.status_code == 302 and r.headers["location"] == "http://test/"
    cookie = r.headers["set-cookie"]
    assert "session=" in cookie and "HttpOnly" in cookie
    assert "samesite=lax" in cookie.lower() and "Path=/" in cookie

    body = await me(client)
    assert body["user"]["full_name"] == "James Anderson"
    assert [m["role"] for m in body["memberships"]] == ["landlord"]
    assert body["permissions"] == [
        "agreements.approve",
        "agreements.sign",
        "agreements.view",
        "applications.decide",
        "applications.view",
        "complaints.view",
        "inspections.request",
        "inspections.respond",
        "inspections.view",
        "issues.update",
        "issues.view",
        "listings.manage_own",
        "messages.use",
        "move_out.view",
        "profile.view",
        "properties.manage_own",
        "properties.set_approval",
        "properties.view",
        "rent.statements",
        "rent.view",
        "tenancies.view",
        "viewings.view",
    ]
    assert body["csrf_token"] and "mfa_setup_required" not in body


async def test_state_cannot_be_reused(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    sub, email = _ids()
    agency = await create_agency(migrator_engine)
    await create_membership(
        migrator_engine, agency, await create_user(migrator_engine, sub=sub, email=email), "tenant"
    )
    r = await client.get("/api/v1/auth/login")
    q = parse_qs(urlparse(r.headers["location"]).query)
    code = cognito.authorize(nonce=q["nonce"][0], sub=sub, email=email)
    await client.get("/api/v1/auth/callback", params={"code": code, "state": q["state"][0]})
    code2 = cognito.authorize(nonce=q["nonce"][0], sub=sub, email=email)
    r2 = await client.get("/api/v1/auth/callback", params={"code": code2, "state": q["state"][0]})
    assert r2.headers["location"] == "http://test/?login_error=expired"


async def test_callback_cancelled_and_failed_exchange(
    client: AsyncClient, cognito: FakeCognito
) -> None:
    r = await client.get("/api/v1/auth/callback", params={"error": "access_denied"})
    assert r.headers["location"] == "http://test/?login_error=cancelled"

    login = await client.get("/api/v1/auth/login")
    q = parse_qs(urlparse(login.headers["location"]).query)
    r = await client.get("/api/v1/auth/callback", params={"code": "bogus", "state": q["state"][0]})
    assert r.headers["location"] == "http://test/?login_error=failed"
    assert not any(c.startswith("session=") for c in r.headers.get_list("set-cookie"))


async def test_user_without_membership_gets_user_only_session(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    sub, email = _ids()
    r = await login_as(client, cognito, sub=sub, email=email)
    assert r.headers["location"] == "http://test/"
    assert any(c.startswith("session=") for c in r.headers.get_list("set-cookie"))
    body = await me(client)
    assert body["memberships"] == [] and body["active_membership_id"] is None
    assert body["permissions"] == []
    async with migrator_engine.connect() as conn:
        outcome, user_only = (
            await conn.execute(
                text(
                    "SELECT a.outcome, a.metadata->>'user_only' FROM audit_log a "
                    "JOIN users u ON u.id = a.actor_user_id "
                    "WHERE u.cognito_sub = :s AND a.action = 'auth.login'"
                ),
                {"s": sub},
            )
        ).one()
    assert (outcome, user_only) == ("allowed", "true")


@pytest.mark.parametrize(
    ("role", "permission"),
    [("agency_admin", "staff.invite"), ("agency_staff", "properties.view")],
)
async def test_elevated_login_gets_a_full_session_at_once(
    client: AsyncClient,
    cognito: FakeCognito,
    migrator_engine: AsyncEngine,
    role: str,
    permission: str,
) -> None:
    sub, email = _ids()
    agency = await create_agency(migrator_engine)
    membership = await create_membership(
        migrator_engine,
        agency,
        await create_user(migrator_engine, sub=sub, email=email),
        role,
    )
    r = await login_as(client, cognito, sub=sub, email=email)
    assert r.headers["location"] == "http://test/"
    body = await me(client)
    assert "mfa_setup_required" not in body
    assert body["active_membership_id"] == str(membership)
    assert permission in body["permissions"]
    async with migrator_engine.connect() as conn:
        metadata = (
            await conn.execute(
                text(
                    "SELECT a.metadata FROM audit_log a "
                    "JOIN users u ON u.id = a.actor_user_id "
                    "WHERE u.cognito_sub = :s AND a.action = 'auth.login'"
                ),
                {"s": sub},
            )
        ).scalar_one()
    assert "mfa_setup_only" not in (metadata or {})


async def test_two_factor_endpoints_are_gone(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    sub, email = _ids()
    agency = await create_agency(migrator_engine)
    await create_membership(
        migrator_engine,
        agency,
        await create_user(migrator_engine, sub=sub, email=email),
        "agency_admin",
    )
    await login_as(client, cognito, sub=sub, email=email)
    csrf = (await me(client))["csrf_token"]
    headers = {"X-CSRF-Token": csrf}
    assert (await client.post("/api/v1/auth/mfa/setup", headers=headers)).status_code == 404
    verify = await client.post("/api/v1/auth/mfa/verify", headers=headers, json={"code": "123456"})
    assert verify.status_code == 404


async def test_switch_membership(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    sub, email = _ids()
    a1, a2 = (
        await create_agency(migrator_engine, "A One"),
        await create_agency(migrator_engine, "B Two"),
    )
    user = await create_user(migrator_engine, sub=sub, email=email)
    await create_membership(migrator_engine, a1, user, "landlord")
    tenant_m = await create_membership(migrator_engine, a2, user, "tenant")
    other = await create_membership(
        migrator_engine, a2, await create_user(migrator_engine), "tenant"
    )
    await login_as(client, cognito, sub=sub, email=email)
    body = await me(client)
    csrf = {"X-CSRF-Token": body["csrf_token"]}
    assert len(body["memberships"]) == 2

    r = await client.post(
        "/api/v1/auth/switch-membership", json={"membership_id": str(tenant_m)}, headers=csrf
    )
    assert r.status_code == 204
    assert (await me(client))["active_membership_id"] == str(tenant_m)

    r = await client.post(
        "/api/v1/auth/switch-membership", json={"membership_id": str(other)}, headers=csrf
    )
    assert r.status_code == 403


async def test_logout_ends_session(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    sub, email = _ids()
    agency = await create_agency(migrator_engine)
    await create_membership(
        migrator_engine, agency, await create_user(migrator_engine, sub=sub, email=email), "tenant"
    )
    await login_as(client, cognito, sub=sub, email=email)
    csrf = (await me(client))["csrf_token"]
    r = await client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf})
    assert r.status_code == 200
    assert r.json()["logout_url"].startswith("https://auth.test/logout?")
    assert (await client.get("/api/v1/auth/me")).status_code == 401


async def test_login_rotates_existing_session(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    sub, email = _ids()
    agency = await create_agency(migrator_engine)
    await create_membership(
        migrator_engine, agency, await create_user(migrator_engine, sub=sub, email=email), "tenant"
    )
    await login_as(client, cognito, sub=sub, email=email)
    first = client.cookies.get("session")
    await login_as(client, cognito, sub=sub, email=email)
    second = client.cookies.get("session")
    assert first and second and first != second
    client.cookies.set("session", first)
    assert (await client.get("/api/v1/auth/me")).status_code == 401


async def _prepared_login(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> tuple[str, str]:
    sub, email = _ids()
    agency = await create_agency(migrator_engine)
    await create_membership(
        migrator_engine, agency, await create_user(migrator_engine, sub=sub, email=email), "tenant"
    )
    r = await client.get("/api/v1/auth/login")
    q = parse_qs(urlparse(r.headers["location"]).query)
    return cognito.authorize(nonce=q["nonce"][0], sub=sub, email=email), q["state"][0]


async def test_login_sets_short_lived_binding_cookie(client: AsyncClient) -> None:
    r = await client.get("/api/v1/auth/login")
    cookie = r.headers["set-cookie"]
    assert cookie.startswith("oauth=")
    assert "HttpOnly" in cookie and "Max-Age=600" in cookie and "Path=/" in cookie
    assert "samesite=lax" in cookie.lower()


async def test_callback_without_binding_cookie_is_refused(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    code, state = await _prepared_login(client, cognito, migrator_engine)
    client.cookies.clear()  # the victim's browser never started this login
    r = await client.get("/api/v1/auth/callback", params={"code": code, "state": state})
    assert r.headers["location"] == "http://test/?login_error=failed"
    assert not any(c.startswith("session=") for c in r.headers.get_list("set-cookie"))
    assert (await client.get("/api/v1/auth/me")).status_code == 401


async def test_callback_with_wrong_binding_cookie_is_refused(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    code, state = await _prepared_login(client, cognito, migrator_engine)
    client.cookies.set("oauth", "attacker-chosen-value")
    r = await client.get("/api/v1/auth/callback", params={"code": code, "state": state})
    assert r.headers["location"] == "http://test/?login_error=failed"
    assert (await client.get("/api/v1/auth/me")).status_code == 401
    assert any(
        c.startswith("oauth=") and "Max-Age=0" in c for c in r.headers.get_list("set-cookie")
    )


async def test_binding_cookie_cleared_after_successful_callback(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    code, state = await _prepared_login(client, cognito, migrator_engine)
    r = await client.get("/api/v1/auth/callback", params={"code": code, "state": state})
    assert r.headers["location"] == "http://test/"
    cookies = r.headers.get_list("set-cookie")
    assert any(c.startswith("session=") for c in cookies)
    assert any(c.startswith("oauth=") and "Max-Age=0" in c for c in cookies)
    assert (await client.get("/api/v1/auth/me")).status_code == 200


async def test_login_with_unverified_email_of_existing_user_is_refused_and_audited(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    victim_sub, email = _ids()
    agency = await create_agency(migrator_engine)
    victim = await create_user(migrator_engine, sub=victim_sub, email=email, full_name="Victim")
    await create_membership(migrator_engine, agency, victim, "agency_admin")
    async with migrator_engine.connect() as conn:
        started = (await conn.execute(text("SELECT clock_timestamp()"))).scalar_one()
    r = await client.get("/api/v1/auth/login")
    q = parse_qs(urlparse(r.headers["location"]).query)
    attacker_sub = f"sub-{uuid.uuid4()}"
    code = cognito.authorize(
        nonce=q["nonce"][0], sub=attacker_sub, email=email, email_verified=False
    )
    r = await client.get("/api/v1/auth/callback", params={"code": code, "state": q["state"][0]})
    assert r.headers["location"] == "http://test/?login_error=failed"
    assert not any(c.startswith("session=") for c in r.headers.get_list("set-cookie"))
    async with migrator_engine.connect() as conn:
        sub_now = (
            await conn.execute(text("SELECT cognito_sub FROM users WHERE id = :i"), {"i": victim})
        ).scalar_one()
        denied = (
            await conn.execute(
                text(
                    "SELECT count(*) FROM audit_log WHERE action = 'auth.login' AND outcome = "
                    "'denied' AND metadata->>'reason' = 'email_unverified_conflict' "
                    "AND created_at >= :t"
                ),
                {"t": started},
            )
        ).scalar_one()
    assert sub_now == victim_sub and denied == 1


async def test_binding_cookie_cleared_even_when_callback_crashes(
    client: AsyncClient,
    cognito: FakeCognito,
    migrator_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    code, state = await _prepared_login(client, cognito, migrator_engine)

    async def crash(*_: object, **__: object) -> None:
        raise RuntimeError("unexpected")

    monkeypatch.setattr("app.auth.router.finish_login", crash)
    r = await client.get("/api/v1/auth/callback", params={"code": code, "state": state})
    assert r.headers["location"] == "http://test/?login_error=failed"
    cookies = r.headers.get_list("set-cookie")
    assert any(c.startswith("oauth=") and "Max-Age=0" in c for c in cookies)
    assert not any(c.startswith("session=") for c in cookies)


async def test_cookie_cleared_even_when_rollback_also_fails(
    client: AsyncClient,
    cognito: FakeCognito,
    migrator_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sqlalchemy.ext.asyncio import AsyncSession

    code, state = await _prepared_login(client, cognito, migrator_engine)

    async def crash(*_: object, **__: object) -> None:
        raise RuntimeError("unexpected")

    original = AsyncSession.rollback
    calls = [0]

    async def bad_rollback(self: AsyncSession) -> None:
        calls[0] += 1
        if calls[0] == 1:  # the handler's call; later teardown calls must still work
            raise RuntimeError("rollback broke")
        await original(self)

    monkeypatch.setattr("app.auth.router.finish_login", crash)
    monkeypatch.setattr(AsyncSession, "rollback", bad_rollback)
    r = await client.get("/api/v1/auth/callback", params={"code": code, "state": state})
    assert r.headers["location"] == "http://test/?login_error=failed"
    assert any(
        c.startswith("oauth=") and "Max-Age=0" in c for c in r.headers.get_list("set-cookie")
    )


async def test_secure_binding_cookie_uses_host_prefix(
    settings: Settings, idp: FakeIdentityProvider, cognito: FakeCognito
) -> None:
    from asgi_lifespan import LifespanManager
    from httpx import ASGITransport

    from app.main import create_app

    app = create_app(
        settings.model_copy(update={"cookie_secure": True}),
        idp=idp,
        http_transport=cognito.transport(),
    )
    async with LifespanManager(app) as m:
        async with AsyncClient(transport=ASGITransport(app=m.app), base_url="https://test") as c:
            r = await c.get("/api/v1/auth/login")
    cookie = r.headers["set-cookie"]
    assert cookie.startswith("__Host-oauth=")
    assert "Secure" in cookie and "Path=/" in cookie and "Domain" not in cookie
    assert "HttpOnly" in cookie


async def test_second_invite_sets_new_membership_notice_and_dismiss_clears(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    sub, email = _ids()
    a1, a2 = (
        await create_agency(migrator_engine, "First Agency"),
        await create_agency(migrator_engine, "Second Agency"),
    )
    user = await create_user(migrator_engine, sub=sub, email=email)
    await create_membership(migrator_engine, a1, user, "landlord")
    new_m = await create_membership(migrator_engine, a2, user, "tenant", status="pending")

    await login_as(client, cognito, sub=sub, email=email)
    body = await me(client)
    assert body["new_memberships"] == [
        {
            "id": str(new_m),
            "agency_name": "Second Agency",
            "agency_kind": "agency",
            "role": "tenant",
        }
    ]

    r = await client.post("/api/v1/auth/me/notices/dismiss")
    assert r.status_code == 403  # CSRF required
    assert (await me(client))["new_memberships"] != []

    r = await client.post(
        "/api/v1/auth/me/notices/dismiss", headers={"X-CSRF-Token": body["csrf_token"]}
    )
    assert r.status_code == 204
    assert (await me(client))["new_memberships"] == []


async def test_first_ever_login_has_no_new_membership_notice(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    sub, email = _ids()
    agency = await create_agency(migrator_engine)
    user = await create_user(migrator_engine, sub=sub, email=email)
    await create_membership(migrator_engine, agency, user, "landlord", status="pending")
    await login_as(client, cognito, sub=sub, email=email)
    assert (await me(client))["new_memberships"] == []


async def test_removed_active_membership_is_not_returned_or_auto_replaced(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    sub, email = _ids()
    a1, a2 = (
        await create_agency(migrator_engine, "A One"),
        await create_agency(migrator_engine, "B Two"),
    )
    user = await create_user(migrator_engine, sub=sub, email=email)
    first = await create_membership(migrator_engine, a1, user, "landlord")
    second = await create_membership(migrator_engine, a2, user, "tenant")
    await login_as(client, cognito, sub=sub, email=email)
    body = await me(client)
    assert body["active_membership_id"] == str(first)

    async with migrator_engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(a1)})
        await conn.execute(
            text("UPDATE memberships SET status = 'removed' WHERE id = :i"), {"i": first}
        )
    body = await me(client)
    assert body["active_membership_id"] is None
    assert body["role_lost"] is True
    assert body["permissions"] == []
    assert [m["id"] for m in body["memberships"]] == [str(second)]

    r = await client.post(
        "/api/v1/auth/switch-membership",
        json={"membership_id": str(second)},
        headers={"X-CSRF-Token": body["csrf_token"]},
    )
    assert r.status_code == 204
    assert (await me(client))["active_membership_id"] == str(second)


async def test_login_never_opens_a_workspace_it_has_just_activated(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    """Spec 12, D51: the invite's workspace sorts first by name, and is still not the one the
    person lands in when they already had another. It is announced instead."""
    sub, email = _ids()
    a1, a2 = (
        await create_agency(migrator_engine, "Alpha"),
        await create_agency(migrator_engine, "Zulu"),
    )
    user = await create_user(migrator_engine, sub=sub, email=email)
    existing = await create_membership(migrator_engine, a2, user, "landlord")
    invited = await create_membership(migrator_engine, a1, user, "tenant", status="pending")
    await login_as(client, cognito, sub=sub, email=email)
    body = await me(client)
    assert body["active_membership_id"] == str(existing)
    assert [n["id"] for n in body["new_memberships"]] == [str(invited)]


async def test_notice_dropped_once_its_membership_is_no_longer_active(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    sub, email = _ids()
    a1, a2 = (
        await create_agency(migrator_engine, "Alpha"),
        await create_agency(migrator_engine, "Zulu"),
    )
    user = await create_user(migrator_engine, sub=sub, email=email)
    await create_membership(migrator_engine, a1, user, "landlord")
    new_m = await create_membership(migrator_engine, a2, user, "tenant", status="pending")
    await login_as(client, cognito, sub=sub, email=email)
    assert len((await me(client))["new_memberships"]) == 1
    async with migrator_engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(a2)})
        await conn.execute(
            text("UPDATE memberships SET status = 'removed' WHERE id = :i"), {"i": new_m}
        )
    assert (await me(client))["new_memberships"] == []


async def test_bearer_me_has_no_notices_and_dismiss_is_noop(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    sub, email = _ids()
    agency = await create_agency(migrator_engine)
    user = await create_user(migrator_engine, sub=sub, email=email)
    m = await create_membership(migrator_engine, agency, user, "landlord")
    headers = {"Authorization": f"Bearer {issuer.access_token(sub)}", "X-Membership-Id": str(m)}
    r = await client.get("/api/v1/auth/me", headers=headers)
    assert r.status_code == 200 and r.json()["new_memberships"] == []
    r = await client.post("/api/v1/auth/me/notices/dismiss", headers=headers)
    assert r.status_code == 204


async def test_login_prefers_any_other_role_over_applicant(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    """Applicant sorts first by name and role id; it is chosen only when it is all there is."""
    sub, email = _ids()
    a1, a2 = (
        await create_agency(migrator_engine, "Alpha"),
        await create_agency(migrator_engine, "Zulu"),
    )
    user = await create_user(migrator_engine, sub=sub, email=email)
    await create_membership(migrator_engine, a1, user, "applicant")
    tenant = await create_membership(migrator_engine, a2, user, "tenant")
    await login_as(client, cognito, sub=sub, email=email)
    assert (await me(client))["active_membership_id"] == str(tenant)


async def test_me_does_not_report_a_lost_role_for_a_session_that_never_had_one(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    sub, email = _ids()
    await create_user(migrator_engine, sub=sub, email=email)
    await login_as(client, cognito, sub=sub, email=email)
    agency = await create_agency(migrator_engine)
    async with migrator_engine.connect() as conn:
        user = (
            await conn.execute(text("SELECT id FROM users WHERE cognito_sub = :s"), {"s": sub})
        ).scalar_one()
    await create_membership(migrator_engine, agency, user, "applicant")
    body = await me(client)
    assert (body["active_membership_id"], body["role_lost"]) == (None, False)
