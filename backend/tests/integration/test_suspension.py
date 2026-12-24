"""Spec 12, D14: in a suspended workspace reads work and every write is refused, in the one
place every agency request passes."""

import re
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient, Response
from sqlalchemy.ext.asyncio import AsyncEngine

from app.auth.deps import SUSPENDED_ALLOWED, SUSPENDED_MESSAGE
from app.core import maintenance
from app.core.maintenance import maintenance_agencies
from app.move_out.reminders import run_renewal_reminders
from app.rent.reminder_job import run_reminders
from tests.auth_helpers import bearer_for_role, login_with_role, me
from tests.factories import create_agency, create_membership, set_workspace_state
from tests.fakes import FakeEmailSender, FakeIdentityProvider
from tests.oidc_fakes import FakeCognito, FakeIssuer

pytestmark = pytest.mark.integration
INVITE = {"email": "new.person@example.test", "full_name": "New Person", "role": "landlord"}


def _refused(r: Response) -> bool:
    if r.status_code != 409:
        return False
    body = r.json()
    return (body["type"], body["detail"]) == ("workspace-suspended", SUSPENDED_MESSAGE)


@pytest.mark.parametrize("role", ["agency_admin", "agency_staff", "landlord", "tenant"])
async def test_reads_work_and_writes_are_refused_for_every_role(
    role: str,
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    who = await login_with_role(client, cognito, idp, migrator_engine, role)
    h = {"X-CSRF-Token": who["csrf"]}
    await set_workspace_state(migrator_engine, who["agency"], status="suspended")
    assert (await client.get("/api/v1/workspaces/current")).status_code == 200
    assert (await client.get("/api/v1/notifications/summary")).status_code == 200
    # Refused before the permission check, so the answer is the same for every role.
    assert _refused(await client.post("/api/v1/members/invite", json=INVITE, headers=h))
    assert _refused(
        await client.patch("/api/v1/workspaces/current", json={"name": "X Y"}, headers=h)
    )
    assert _refused(await client.put("/api/v1/me/notification-preferences", json={}, headers=h))
    assert idp.users == {}
    membership = next(
        m for m in (await me(client))["memberships"] if m["id"] == str(who["membership"])
    )
    assert membership["agency_status"] == "suspended"
    # Marking notifications read is still allowed.
    assert (await client.post("/api/v1/notifications/read-all", headers=h)).status_code < 300
    await set_workspace_state(migrator_engine, who["agency"], status="active")
    assert not _refused(await client.post("/api/v1/members/invite", json=INVITE, headers=h))


async def test_bearer_callers_are_refused_too(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    who = await bearer_for_role(issuer, idp, migrator_engine, "agency_admin")
    await set_workspace_state(migrator_engine, who["agency"], status="suspended")
    assert (await client.get("/api/v1/members", headers=who["headers"])).status_code == 200
    assert _refused(
        await client.post("/api/v1/members/invite", json=INVITE, headers=who["headers"])
    )


async def test_a_member_can_switch_away_and_work_elsewhere(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    who = await login_with_role(client, cognito, idp, migrator_engine, "agency_admin")
    h = {"X-CSRF-Token": who["csrf"]}
    elsewhere: UUID = await create_agency(migrator_engine)
    other = await create_membership(migrator_engine, elsewhere, who["user"], "agency_admin")
    await set_workspace_state(migrator_engine, who["agency"], status="suspended")
    switched = await client.post(
        "/api/v1/auth/switch-membership", json={"membership_id": str(other)}, headers=h
    )
    assert switched.status_code == 204
    assert not _refused(await client.post("/api/v1/members/invite", json=INVITE, headers=h))
    # Switching back into the suspended workspace is allowed; it is read-only there.
    back = await client.post(
        "/api/v1/auth/switch-membership", json={"membership_id": str(who["membership"])}, headers=h
    )
    assert back.status_code == 204
    assert _refused(await client.post("/api/v1/members/invite", json=INVITE, headers=h))


async def test_me_carries_the_support_address(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    app: FastAPI,
) -> None:
    await login_with_role(client, cognito, idp, migrator_engine, "tenant")
    assert (await me(client))["support_email"] is None
    app.state.settings.support_email = "help@example.test"
    assert (await me(client))["support_email"] == "help@example.test"
    app.state.settings.public_site_url = ""  # as in AWS: the app's own host
    assert (await me(client))["public_site_url"] is None
    app.state.settings.public_site_url = "http://localhost:3100"
    assert (await me(client))["public_site_url"] == "http://localhost:3100"


async def test_reminder_jobs_leave_out_suspended_workspaces(migrator_engine: AsyncEngine) -> None:
    active, suspended = await create_agency(migrator_engine), await create_agency(migrator_engine)
    await set_workspace_state(migrator_engine, suspended, status="suspended")
    for_reminders = await maintenance_agencies(migrator_engine, active_only=True)
    everyone = await maintenance_agencies(migrator_engine)
    assert active in for_reminders and suspended not in for_reminders
    assert {active, suspended} <= set(everyone)


@pytest.mark.parametrize("job", ["rent", "renewal"])
async def test_both_reminder_jobs_ask_for_active_workspaces_only(
    job: str, app_engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[bool] = []

    async def agencies_for_run(engine: AsyncEngine, *, active_only: bool = False) -> list[UUID]:
        asked.append(active_only)
        return []

    monkeypatch.setattr(maintenance, "maintenance_agencies", agencies_for_run)
    run = run_reminders if job == "rent" else run_renewal_reminders
    await run(app_engine, FakeEmailSender(), "http://test")
    assert asked == [True]


def test_the_writes_allowed_while_suspended_are_real_routes(app: FastAPI) -> None:
    """The allow-list is compared with route templates, so a renamed route must not leave a
    stale entry behind (which would refuse the write it was meant to allow)."""
    routes = {
        (method.upper(), re.sub(r"\{[a-z_]+\}", "{}", path))
        for path, operations in app.openapi()["paths"].items()
        for method in operations
    }
    assert SUSPENDED_ALLOWED <= routes
    assert all(method == "POST" and "/notifications/" in path for method, path in SUSPENDED_ALLOWED)
