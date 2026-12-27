from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import login_as, login_with_role, me
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito

pytestmark = pytest.mark.integration
URL = "/api/v1/auth/me"


async def _names(engine: AsyncEngine, *users: UUID) -> list[str]:
    async with engine.connect() as conn:
        return [
            (
                await conn.execute(text("SELECT full_name FROM users WHERE id = :u"), {"u": u})
            ).scalar_one()
            for u in users
        ]


async def test_a_person_changes_only_their_own_name(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    other = await login_with_role(client, cognito, idp, migrator_engine, "agency_staff")
    who = await login_with_role(
        client, cognito, idp, migrator_engine, "agency_staff", other["agency"]
    )
    [before] = await _names(migrator_engine, other["user"])
    h = {"X-CSRF-Token": who["csrf"]}
    r = await client.patch(URL, headers=h, json={"full_name": "  Amelia Grant  "})
    assert r.status_code == 204, r.text
    assert (await me(client))["user"]["full_name"] == "Amelia Grant"
    assert await _names(migrator_engine, who["user"], other["user"]) == ["Amelia Grant", before]
    async with migrator_engine.connect() as conn:
        [metadata] = (
            await conn.execute(
                text(
                    "SELECT metadata::text FROM audit_log "
                    "WHERE action = 'user.update_name' AND actor_user_id = :u"
                ),
                {"u": who["user"]},
            )
        ).scalars()
    assert "Amelia" not in metadata

    # The provider's old name does not come back at the next sign-in.
    await login_as(client, cognito, sub=who["sub"], email=who["email"], name="Old Name")
    assert (await me(client))["user"]["full_name"] == "Amelia Grant"


async def test_someone_without_a_workspace_can_too(
    client: AsyncClient, cognito: FakeCognito
) -> None:
    sub = f"sub-{uuid4()}"
    await login_as(client, cognito, sub=sub, email=f"{sub}@example.com")
    body = await me(client)
    assert body["memberships"] == []
    r = await client.patch(
        URL, headers={"X-CSRF-Token": body["csrf_token"]}, json={"full_name": "Sam Grant"}
    )
    assert r.status_code == 204, r.text
    assert (await me(client))["user"]["full_name"] == "Sam Grant"


async def test_refusals(client: AsyncClient, cognito: FakeCognito) -> None:
    assert (await client.patch(URL, json={"full_name": "Sam"})).status_code == 401
    sub = f"sub-{uuid4()}"
    await login_as(client, cognito, sub=sub, email=f"{sub}@example.com", name="Sam Grant")
    csrf = (await me(client))["csrf_token"]
    assert (await client.patch(URL, json={"full_name": "Sam"})).status_code == 403  # no CSRF
    for bad in ("", "   ", "x" * 121):
        r = await client.patch(URL, headers={"X-CSRF-Token": csrf}, json={"full_name": bad})
        assert r.status_code == 422, bad
    assert (await me(client))["user"]["full_name"] == "Sam Grant"
