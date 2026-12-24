"""Spec 12, D88: an agency made for someone gets its terms acceptance from its own admin."""

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import login_with_role
from tests.factories import (
    audit_rows,
    create_agency,
    create_membership,
    create_self_managed_workspace,
    create_user,
    set_workspace_state,
)
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito

pytestmark = pytest.mark.integration
BACKEND = Path(__file__).resolve().parents[2]
URL = "/api/v1/workspaces/current"


async def _terms(engine: AsyncEngine, agency: UUID) -> tuple[Any, Any, Any]:
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT terms_version, terms_accepted_at, terms_accepted_by "
                    "FROM agencies WHERE id = :a"
                ),
                {"a": agency},
            )
        ).one()
    return row[0], row[1], row[2]


async def _accept(engine: AsyncEngine, agency: UUID | None, user: UUID | None) -> Any:
    """The function as the runtime role calls it, in a session scoped to `agency` and `user`."""
    async with engine.begin() as conn:
        for key, value in (("app.agency_id", agency), ("app.user_id", user)):
            await conn.execute(
                text("SELECT set_config(:k, :v, true)"), {"k": key, "v": str(value or "")}
            )
        return (await conn.execute(text("SELECT accept_agency_terms('v-test')"))).scalar_one()


async def test_an_admin_accepts_once_and_the_servers_version_is_recorded(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    app: FastAPI,
) -> None:
    app.state.settings.terms_version = "2026-12-test"
    who = await login_with_role(client, cognito, idp, migrator_engine, "agency_admin")
    h = {"X-CSRF-Token": who["csrf"]}
    assert (await client.get(URL)).json()["details"]["terms_accepted_at"] is None
    # A version in the request is not read: only the server's is recorded.
    r = await client.post(f"{URL}/terms", json={"terms_version": "mine"}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["details"]["terms_accepted_at"] is not None
    first = await _terms(migrator_engine, who["agency"])
    assert (first[0], first[2]) == ("2026-12-test", who["user"])
    assert abs(first[1] - datetime.now(UTC)) < timedelta(minutes=1)

    app.state.settings.terms_version = "2027-01-test"
    again = await client.post(f"{URL}/terms", headers=h)
    assert again.status_code == 200
    assert await _terms(migrator_engine, who["agency"]) == first
    rows = await audit_rows(migrator_engine, who["agency"])
    accepted = [a for a in rows if a["action"] == "agency.accept_terms"]
    assert [a["metadata"] for a in accepted] == [{"terms_version": "2026-12-test"}]


@pytest.mark.parametrize("role", ["agency_staff", "landlord", "tenant"])
async def test_other_roles_are_refused(
    role: str,
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    app_engine: AsyncEngine,
    migrator_engine: AsyncEngine,
) -> None:
    who = await login_with_role(client, cognito, idp, migrator_engine, role)
    r = await client.post(f"{URL}/terms", headers={"X-CSRF-Token": who["csrf"]})
    assert r.status_code == 403
    # The function refuses them too, whatever the app checks.
    with pytest.raises(DBAPIError, match="only be accepted by an admin"):
        await _accept(app_engine, who["agency"], who["user"])
    assert await _terms(migrator_engine, who["agency"]) == (None, None, None)


async def test_the_function_wants_an_active_admin_of_the_scoped_agency(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    mine, other = await create_agency(migrator_engine), await create_agency(migrator_engine)
    admin, invited, removed = [await create_user(migrator_engine) for _ in range(3)]
    await create_membership(migrator_engine, mine, admin, "agency_admin")
    await create_membership(migrator_engine, other, invited, "agency_admin", status="pending")
    await create_membership(migrator_engine, other, removed, "agency_admin", status="removed")
    for agency, user in (
        (other, admin),
        (other, invited),
        (other, removed),
        (None, admin),
        (other, None),
    ):
        with pytest.raises(DBAPIError, match="only be accepted by an admin"):
            await _accept(app_engine, agency, user)
    assert await _terms(migrator_engine, other) == (None, None, None)
    await set_workspace_state(migrator_engine, mine, status="suspended")
    with pytest.raises(DBAPIError, match="workspace_suspended"):
        await _accept(app_engine, mine, admin)
    await set_workspace_state(migrator_engine, mine, status="active")
    assert await _accept(app_engine, mine, admin) is True
    assert await _accept(app_engine, mine, admin) is False


async def test_the_runtime_role_still_cannot_write_the_terms_columns(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    agency, admin = await create_agency(migrator_engine), await create_user(migrator_engine)
    await create_membership(migrator_engine, agency, admin, "agency_admin")
    for change in ("terms_version = 'x'", "terms_accepted_at = now()", "terms_accepted_by = NULL"):
        with pytest.raises(DBAPIError, match="permission denied"):
            async with app_engine.begin() as conn:
                await conn.execute(
                    text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)}
                )
                await conn.execute(
                    text(f"UPDATE agencies SET {change} WHERE id = :a"),  # noqa: S608
                    {"a": agency},
                )


async def test_a_suspended_agency_and_an_owners_workspace_are_refused(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    app_engine: AsyncEngine,
    migrator_engine: AsyncEngine,
) -> None:
    who = await login_with_role(client, cognito, idp, migrator_engine, "agency_admin")
    await set_workspace_state(migrator_engine, who["agency"], status="suspended")
    r = await client.post(f"{URL}/terms", headers={"X-CSRF-Token": who["csrf"]})
    assert (r.status_code, r.json()["type"]) == (409, "workspace-suspended")
    assert await _terms(migrator_engine, who["agency"]) == (None, None, None)
    owner = await create_user(migrator_engine)
    own, _ = await create_self_managed_workspace(migrator_engine, owner)
    with pytest.raises(DBAPIError, match="only be accepted by an admin"):
        await _accept(app_engine, own, owner)


async def test_downgrade_to_0024_and_up_again(
    migrated_db: dict[str, str], app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    agency, admin = await create_agency(migrator_engine), await create_user(migrator_engine)
    await create_membership(migrator_engine, agency, admin, "agency_admin")
    assert await _accept(app_engine, agency, admin) is True
    before = await _terms(migrator_engine, agency)
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "migrations"))
    cfg.set_main_option("sqlalchemy.url", migrated_db["migrator"])
    count = (
        "SELECT count(*) FROM pg_proc "
        "WHERE proname IN ('accept_agency_terms', 'operator_workspace_states')"
    )
    await asyncio.to_thread(command.downgrade, cfg, "0024")
    try:
        async with migrator_engine.connect() as conn:
            assert (await conn.execute(text(count))).scalar_one() == 0
        assert await _terms(migrator_engine, agency) == before  # the record itself stays
    finally:
        await asyncio.to_thread(command.upgrade, cfg, "head")
    async with migrator_engine.connect() as conn:
        assert (await conn.execute(text(count))).scalar_one() == 2
    assert await _accept(app_engine, agency, admin) is False
