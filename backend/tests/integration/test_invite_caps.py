"""The daily cap counts every person a workspace adds, invited or not, and nothing is made at
the identity provider for a person who was only added (spec 12, D49). Under requests at the
same moment the cap and the resend gap still hold (D50)."""

import asyncio
import uuid
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.access.invites import DAILY_CAP_MESSAGE
from tests.auth_helpers import login_as, login_with_role, me
from tests.factories import audit_rows
from tests.fakes import FakeEmailSender, FakeIdentityProvider
from tests.oidc_fakes import FakeCognito

pytestmark = pytest.mark.integration
INVITE = "/api/v1/members/invite"


def _email() -> str:
    return f"person-{uuid.uuid4().hex[:10]}@example.com"


def _add(email: str, **extra: Any) -> dict[str, Any]:
    return {
        "email": email,
        "full_name": "Pat Example",
        "role": "landlord",
        "send_invite": False,
    } | extra


async def _admin(
    client: AsyncClient, cognito: FakeCognito, idp: FakeIdentityProvider, engine: AsyncEngine
) -> tuple[dict[str, Any], dict[str, str]]:
    who = await login_with_role(client, cognito, idp, engine, "agency_admin")
    return who, {"X-CSRF-Token": who["csrf"]}


async def _sub_of(engine: AsyncEngine, email: str) -> str:
    async with engine.connect() as conn:
        sub: str = (
            await conn.execute(text("SELECT cognito_sub FROM users WHERE email = :e"), {"e": email})
        ).scalar_one()
    return sub


async def test_adds_without_an_invite_count_toward_the_daily_cap(
    app: FastAPI,
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    outbox: FakeEmailSender,
    migrator_engine: AsyncEngine,
) -> None:
    """The review's finding: with a cap of 2, six adds all succeeded and made six sign-in
    identities for strangers."""
    who, h = await _admin(client, cognito, idp, migrator_engine)
    app.state.settings.invite_daily_cap = 2
    provider_before = dict(idp.users)
    answers = [await client.post(INVITE, json=_add(_email()), headers=h) for _ in range(6)]
    assert [r.status_code for r in answers] == [201, 201, 409, 409, 409, 409]
    assert {r.json()["detail"] for r in answers[2:]} == {DAILY_CAP_MESSAGE}
    assert idp.users == provider_before and idp.invites_suppressed == [] and outbox.sent == []
    rows = await audit_rows(migrator_engine, who["agency"], "member.invite")
    assert [(r["metadata"]["sent"], r["metadata"]["added"]) for r in rows] == [(False, True)] * 2
    # An invite that is sent shares the same cap.
    sent = await client.post(INVITE, json=_add(_email(), send_invite=True), headers=h)
    assert (sent.status_code, sent.json()["detail"]) == (409, DAILY_CAP_MESSAGE)


async def test_adding_the_same_person_again_is_not_counted_twice(
    app: FastAPI,
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    _, h = await _admin(client, cognito, idp, migrator_engine)
    app.state.settings.invite_daily_cap = 2
    email = _email()
    first = await client.post(INVITE, json=_add(email), headers=h)
    again = await client.post(INVITE, json=_add(email), headers=h)
    assert (first.status_code, again.status_code) == (201, 201)
    assert first.json()["membership_id"] == again.json()["membership_id"]
    other = await client.post(INVITE, json=_add(_email()), headers=h)
    assert other.status_code == 201
    over = await client.post(INVITE, json=_add(_email()), headers=h)
    assert over.status_code == 409


async def test_an_added_person_gets_a_sign_in_identity_with_their_first_real_invite(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    outbox: FakeEmailSender,
    migrator_engine: AsyncEngine,
) -> None:
    _, h = await _admin(client, cognito, idp, migrator_engine)
    email = _email()
    added = await client.post(INVITE, json=_add(email), headers=h)
    assert (added.status_code, added.json()["state"]) == (201, "not_invited")
    assert email not in idp.users
    assert (await _sub_of(migrator_engine, email)).startswith("unlinked:")
    # "Send invite": the provider makes the identity now and emails the temporary password.
    sent = await client.post(
        f"/api/v1/members/{added.json()['membership_id']}/resend-invite", headers=h
    )
    assert (sent.status_code, sent.json()) == (200, {"email_sent": True}), sent.text
    assert email in idp.users and idp.invites_resent == [] and outbox.sent == []
    assert await _sub_of(migrator_engine, email) == idp.users[email]
    # They sign in with it: the same person, and their one invite becomes access.
    client.cookies.clear()
    r = await login_as(client, cognito, sub=idp.users[email], email=email, name="Pat Example")
    assert r.status_code == 302, r.text
    body = await me(client)
    assert body["user"]["id"] == added.json()["user_id"]
    assert [m["role"] for m in body["memberships"]] == ["landlord"]


async def test_inviting_an_added_person_in_the_form_makes_their_identity(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    _, h = await _admin(client, cognito, idp, migrator_engine)
    email = _email()
    added = await client.post(INVITE, json=_add(email), headers=h)
    invited = await client.post(INVITE, json=_add(email, send_invite=True), headers=h)
    assert (invited.status_code, invited.json()["state"]) == (201, "invited")
    assert invited.json()["user_id"] == added.json()["user_id"]
    assert email in idp.users and idp.invites_resent == []
    assert await _sub_of(migrator_engine, email) == idp.users[email]


async def test_an_added_person_who_signs_up_themselves_is_the_same_person_with_no_access(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    """They were never invited, so signing in gives nothing (D24); the row made for them is
    linked to the identity they made themselves, and holds no name from the workspace."""
    _, h = await _admin(client, cognito, idp, migrator_engine)
    email = _email()
    added = await client.post(INVITE, json=_add(email), headers=h)
    assert added.status_code == 201
    client.cookies.clear()
    own_sub = f"sub-{uuid.uuid4()}"
    r = await login_as(client, cognito, sub=own_sub, email=email, name="")
    assert r.status_code == 302, r.text
    body = await me(client)
    assert body["user"]["id"] == added.json()["user_id"]
    assert body["user"]["full_name"] == ""
    assert body["memberships"] == [] and body["pending_invites"] == []
    assert await _sub_of(migrator_engine, email) == own_sub


async def test_two_first_invites_of_one_person_at_the_same_moment_send_one_email(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    outbox: FakeEmailSender,
    migrator_engine: AsyncEngine,
) -> None:
    """The review's finding: for a landlord or a tenant the two requests ran side by side,
    so the person was sent a temporary password and at once a second one."""
    who, h = await _admin(client, cognito, idp, migrator_engine)
    target = _email()
    real_create = idp.create_user

    async def slow_create(email: str, full_name: str, *, send_invite: bool = True) -> Any:
        await asyncio.sleep(0.3)  # a provider call takes time: both requests are under way
        return await real_create(email, full_name, send_invite=send_invite)

    idp.create_user = slow_create  # type: ignore[method-assign]
    body = _add(target, send_invite=True)
    a, b = await asyncio.gather(
        client.post(INVITE, json=body, headers=h), client.post(INVITE, json=body, headers=h)
    )
    assert (a.status_code, b.status_code) == (201, 201)
    assert a.json()["membership_id"] == b.json()["membership_id"]
    assert target in idp.users and idp.invites_resent == [] and outbox.sent == []
    rows = await audit_rows(migrator_engine, who["agency"], "member.invite")
    assert sorted(r["metadata"]["sent"] for r in rows) == [False, True]


async def test_the_daily_cap_holds_for_requests_at_the_same_moment(
    app: FastAPI,
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    who, h = await _admin(client, cognito, idp, migrator_engine)
    app.state.settings.invite_daily_cap = 3
    answers = await asyncio.gather(
        *(client.post(INVITE, json=_add(_email()), headers=h) for _ in range(4)),
        *(
            client.post(INVITE, json=_add(_email(), role="tenant", send_invite=True), headers=h)
            for _ in range(4)
        ),
    )
    assert sorted(r.status_code for r in answers) == [201] * 3 + [409] * 5
    rows = await audit_rows(migrator_engine, who["agency"], "member.invite")
    assert len([r for r in rows if r["outcome"] == "allowed"]) == 3
