"""When an invite becomes access (spec 12, D51). Sign-in activates an invite only at a
person's first ever sign-in and only when it is the one invite waiting; everyone else is
shown their invites and accepts them. The review's finding: any workspace could invite a
person, and that person's next sign-in accepted it and could open that workspace."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from app.access.invites import SUSPENDED_INVITE_MESSAGE
from tests.auth_helpers import login_as, login_with_role, me
from tests.factories import (
    audit_rows,
    create_agency,
    create_membership,
    create_user,
    set_invite_sent,
    set_last_login,
    set_workspace_state,
)
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito

pytestmark = pytest.mark.integration
ACCEPT = "/api/v1/auth/me/invites/accept"


def _ids() -> tuple[str, str]:
    return f"sub-{uuid.uuid4()}", f"person-{uuid.uuid4().hex[:10]}@example.com"


def _ids_of(items: list[dict[str, Any]], key: str = "id") -> set[str]:
    return {i[key] for i in items}


async def test_a_returning_person_is_not_put_into_a_workspace_that_invited_them(
    app: FastAPI,
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    """A tenant of a real agency; a stranger's agency with a look-alike name that sorts first
    invites them through the API."""
    real = await create_agency(migrator_engine, name="Zed Real Lettings")
    sub, email = _ids()
    victim = await create_user(migrator_engine, sub=sub, email=email, full_name="Tina Tenant")
    at_real = await create_membership(migrator_engine, real, victim, "tenant")
    await set_last_login(migrator_engine, victim)
    lookalike = await create_agency(migrator_engine, name="1 Zed Real Lettings")
    admin = await login_with_role(client, cognito, idp, migrator_engine, "agency_admin", lookalike)
    r = await client.post(
        "/api/v1/members/invite",
        json={"email": email, "full_name": "x", "role": "tenant"},
        headers={"X-CSRF-Token": admin["csrf"]},
    )
    assert r.status_code == 201, r.text
    invite = r.json()["membership_id"]
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as theirs:
        r = await login_as(theirs, cognito, sub=sub, email=email, name="Tina Tenant")
        assert r.status_code == 302, r.text
        body = await me(theirs)
        assert _ids_of(body["memberships"]) == {str(at_real)}
        assert body["active_membership_id"] == str(at_real)
        assert body["new_memberships"] == []
        assert [
            (i["membership_id"], i["agency_name"], i["role"]) for i in body["pending_invites"]
        ] == [(invite, "1 Zed Real Lettings", "tenant")]
        assert await audit_rows(migrator_engine, lookalike, "membership.activate") == []
        # It becomes access only when they say so, and they stay where they were working.
        r = await theirs.post(
            ACCEPT, json={"membership_id": invite}, headers={"X-CSRF-Token": body["csrf_token"]}
        )
        assert r.status_code == 204, r.text
        after = await me(theirs)
        assert _ids_of(after["memberships"]) == {str(at_real), invite}
        assert after["active_membership_id"] == str(at_real)


async def test_a_first_sign_in_with_one_invite_activates_it(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    sub, email = _ids()
    agency = await create_agency(migrator_engine)
    user = await create_user(migrator_engine, sub=sub, email=email)
    invited = await create_membership(migrator_engine, agency, user, "landlord", "pending")
    assert (await login_as(client, cognito, sub=sub, email=email)).status_code == 302
    body = await me(client)
    assert (_ids_of(body["memberships"]), body["active_membership_id"]) == (
        {str(invited)},
        str(invited),
    )
    assert body["pending_invites"] == []


async def test_a_first_sign_in_with_two_invites_activates_neither(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    sub, email = _ids()
    user = await create_user(migrator_engine, sub=sub, email=email)
    first, second = [
        await create_membership(
            migrator_engine, await create_agency(migrator_engine), user, "landlord", "pending"
        )
        for _ in range(2)
    ]
    assert (await login_as(client, cognito, sub=sub, email=email)).status_code == 302
    body = await me(client)
    assert body["memberships"] == [] and body["active_membership_id"] is None
    assert _ids_of(body["pending_invites"], "membership_id") == {str(first), str(second)}
    # One at a time: accepting the first leaves the second waiting.
    h = {"X-CSRF-Token": body["csrf_token"]}
    assert (
        await client.post(ACCEPT, json={"membership_id": str(first)}, headers=h)
    ).status_code == 204
    after = await me(client)
    assert _ids_of(after["memberships"]) == {str(first)}
    assert after["active_membership_id"] == str(first)
    assert _ids_of(after["pending_invites"], "membership_id") == {str(second)}
    # With no body, every invite still waiting is accepted.
    assert (await client.post(ACCEPT, headers=h)).status_code == 204
    assert _ids_of((await me(client))["memberships"]) == {str(first), str(second)}


async def test_a_later_sign_in_never_activates_an_invite(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    sub, email = _ids()
    user = await create_user(migrator_engine, sub=sub, email=email)
    assert (await login_as(client, cognito, sub=sub, email=email)).status_code == 302
    agency = await create_agency(migrator_engine)
    invited = await create_membership(migrator_engine, agency, user, "tenant", "pending")
    client.cookies.clear()
    assert (await login_as(client, cognito, sub=sub, email=email)).status_code == 302
    body = await me(client)
    assert body["memberships"] == []
    assert _ids_of(body["pending_invites"], "membership_id") == {str(invited)}
    assert await audit_rows(migrator_engine, agency, "membership.activate") == []


async def test_accepting_one_invite_by_id_refuses_what_is_not_waiting(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    sub, email = _ids()
    user = await create_user(migrator_engine, sub=sub, email=email)
    await set_last_login(migrator_engine, user)
    expired_in, suspended, added_in = [await create_agency(migrator_engine) for _ in range(3)]
    expired = await create_membership(migrator_engine, expired_in, user, "tenant", "pending")
    await set_invite_sent(
        migrator_engine, expired_in, expired, datetime.now(UTC) - timedelta(days=8)
    )
    held = await create_membership(migrator_engine, suspended, user, "tenant", "pending")
    await set_workspace_state(migrator_engine, suspended, status="suspended")
    added = await create_membership(migrator_engine, added_in, user, "landlord", "pending")
    await set_invite_sent(migrator_engine, added_in, added, None)
    someone_else = await create_membership(
        migrator_engine,
        await create_agency(migrator_engine),
        await create_user(migrator_engine),
        "tenant",
        "pending",
    )
    assert (await login_as(client, cognito, sub=sub, email=email)).status_code == 302
    h = {"X-CSRF-Token": (await me(client))["csrf_token"]}
    for not_waiting in (expired, added, someone_else, uuid.uuid4()):
        r = await client.post(ACCEPT, json={"membership_id": str(not_waiting)}, headers=h)
        assert (r.status_code, r.json()["detail"]) == (404, "invite not found")
    r = await client.post(ACCEPT, json={"membership_id": str(held)}, headers=h)
    assert (r.status_code, r.json()["detail"]) == (409, SUSPENDED_INVITE_MESSAGE)
    assert (await me(client))["memberships"] == []
