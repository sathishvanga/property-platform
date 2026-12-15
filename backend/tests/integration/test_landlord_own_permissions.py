"""Migration 0012: landlords in an agency hold properties.manage_own and listings.manage_own."""

import asyncio
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import login_with_role, me
from tests.factories import create_self_managed_workspace, create_user
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito

pytestmark = pytest.mark.integration
BACKEND = Path(__file__).resolve().parents[2]
OWN = {"properties.manage_own", "listings.manage_own"}


async def _holders(engine: AsyncEngine) -> dict[str, set[str]]:
    """Permission key -> roles holding it, for the two `_own` permissions."""
    async with engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT p.key, r.key FROM permissions p "
                "LEFT JOIN role_permissions rp ON rp.permission_id = p.id "
                "LEFT JOIN roles r ON r.id = rp.role_id "
                "WHERE p.key IN ('properties.manage_own', 'listings.manage_own')"
            )
        )
        held: dict[str, set[str]] = {}
        for permission, role in rows:
            held.setdefault(permission, set()).update({role} if role else set())
        return held


async def test_only_landlords_hold_the_own_permissions(migrator_engine: AsyncEngine) -> None:
    assert await _holders(migrator_engine) == {
        "properties.manage_own": {"landlord"},
        "listings.manage_own": {"landlord"},
    }
    async with migrator_engine.connect() as conn:
        ids = dict(
            (
                await conn.execute(
                    text("SELECT key, id FROM permissions WHERE key LIKE '%.manage_own'")
                )
            ).all()
        )
    assert ids == {"properties.manage_own": 19, "listings.manage_own": 20}


async def test_downgrade_removes_the_own_permissions_and_upgrade_restores_them(
    migrated_db: dict[str, str], migrator_engine: AsyncEngine
) -> None:
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "migrations"))
    cfg.set_main_option("sqlalchemy.url", migrated_db["migrator"])
    await asyncio.to_thread(command.downgrade, cfg, "0011")
    assert await _holders(migrator_engine) == {}
    await asyncio.to_thread(command.upgrade, cfg, "head")
    assert await _holders(migrator_engine) == {
        "properties.manage_own": {"landlord"},
        "listings.manage_own": {"landlord"},
    }


async def test_agency_landlord_sees_the_own_permissions_in_me(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    await login_with_role(client, cognito, idp, migrator_engine, "landlord")
    assert OWN <= set((await me(client))["permissions"])


async def test_co_owner_in_a_self_managed_workspace_has_no_own_permissions(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    workspace, _ = await create_self_managed_workspace(
        migrator_engine, await create_user(migrator_engine)
    )
    await login_with_role(client, cognito, idp, migrator_engine, "landlord", workspace)
    permissions = set((await me(client))["permissions"])
    assert "properties.view" in permissions and permissions.isdisjoint(OWN)
