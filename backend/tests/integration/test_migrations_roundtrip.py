import asyncio
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.factories import create_agency, create_membership, create_user

pytestmark = pytest.mark.integration
BACKEND = Path(__file__).resolve().parents[2]


def test_downgrade_to_base_and_upgrade_again(migrated_db: dict[str, str]) -> None:
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "migrations"))
    cfg.set_main_option("sqlalchemy.url", migrated_db["migrator"])
    command.downgrade(cfg, "0001")
    command.upgrade(cfg, "head")


async def test_downgrade_0004_removes_applicant_memberships(
    migrated_db: dict[str, str], migrator_engine: AsyncEngine
) -> None:
    agency = await create_agency(migrator_engine)
    user = await create_user(migrator_engine)
    await create_membership(migrator_engine, agency, user, "applicant")
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "migrations"))
    cfg.set_main_option("sqlalchemy.url", migrated_db["migrator"])
    await asyncio.to_thread(command.downgrade, cfg, "0003")
    async with migrator_engine.connect() as conn:
        left = (
            await conn.execute(
                text("SELECT count(*) FROM memberships WHERE user_id = :u"), {"u": user}
            )
        ).scalar_one()
    assert left == 0
    await asyncio.to_thread(command.upgrade, cfg, "head")
    async with migrator_engine.connect() as conn:
        forced = (
            await conn.execute(
                text("SELECT relforcerowsecurity FROM pg_class WHERE relname = 'memberships'")
            )
        ).scalar_one()
    assert forced is True
