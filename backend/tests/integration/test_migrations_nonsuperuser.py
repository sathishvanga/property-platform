"""The migration chain run as a NOSUPERUSER NOBYPASSRLS owner, the same as the RDS master.

The session container's app_migrator is the container superuser, which ignores row-level
security. Roles are cluster-wide and the migrations name app_migrator in policies, so this
test runs its own throwaway container where app_migrator is an ordinary owner role.
"""

import asyncio
from collections.abc import Iterator
from pathlib import Path
from uuid import UUID

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from psycopg import sql
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from testcontainers.postgres import PostgresContainer

from tests.factories import (
    add_tenancy_tenant,
    create_landlord_link,
    create_membership,
    create_property,
    create_self_managed_workspace,
    create_tenancy,
    create_user,
)

pytestmark = pytest.mark.integration
BACKEND = Path(__file__).resolve().parents[2]
OWNER_PASSWORD = "owner_test"


@pytest.fixture(scope="module")
def owner_url() -> Iterator[str]:
    with PostgresContainer(
        "postgres:16-alpine", username="postgres", password="super_test", dbname="postgres"
    ) as pg:
        host, port = pg.get_container_host_ip(), pg.get_exposed_port(5432)
        with psycopg.connect(
            f"postgresql://postgres:super_test@{host}:{port}/postgres", autocommit=True
        ) as conn:
            conn.execute(
                sql.SQL(
                    "CREATE ROLE app_migrator LOGIN PASSWORD {} "
                    "NOSUPERUSER NOBYPASSRLS CREATEROLE NOCREATEDB"
                ).format(sql.Literal(OWNER_PASSWORD))
            )
            conn.execute("CREATE DATABASE pp OWNER app_migrator")
        yield f"postgresql+asyncpg://app_migrator:{OWNER_PASSWORD}@{host}:{port}/pp"


def _cfg(url: str) -> Config:
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


async def _scalar(engine: AsyncEngine, query: str, **params: object) -> object:
    async with engine.connect() as conn:
        return (await conn.execute(text(query), params)).scalar_one()


async def _scoped_scalar(engine: AsyncEngine, agency: UUID, query: str, **params: object) -> object:
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        return (await conn.execute(text(query), params)).scalar_one()


async def test_chain_with_data_as_non_superuser_owner(owner_url: str) -> None:
    cfg = _cfg(owner_url)
    engine = create_async_engine(owner_url)
    try:
        assert (
            await _scalar(
                engine,
                "SELECT rolsuper OR rolbypassrls FROM pg_roles " "WHERE rolname = current_user",
            )
            is False
        )

        await asyncio.to_thread(command.upgrade, cfg, "0003")
        async with engine.begin() as conn:
            agency = (
                await conn.execute(
                    text("INSERT INTO agencies (name) VALUES ('Example Lettings') RETURNING id")
                )
            ).scalar_one()
        assert isinstance(agency, UUID)
        staff = await create_user(engine, full_name="Staff Member")
        await create_membership(engine, agency, staff, "agency_admin")

        await asyncio.to_thread(command.upgrade, cfg, "head")
        assert (
            await _scalar(engine, "SELECT slug FROM agencies WHERE id = :i", i=agency)
            == "example-lettings"
        )

        # A self-managed workspace (0011), created through the SECURITY DEFINER function
        # owned by this non-superuser owner, with a property and its owner as landlord.
        owner = await create_user(engine, full_name="Olivia Owner")
        workspace, _ = await create_self_managed_workspace(engine, owner)
        ws_property = await create_property(engine, workspace)
        await create_landlord_link(engine, workspace, ws_property, owner)
        assert (
            await _scalar(
                engine,
                "SELECT kind || ':' || public_label FROM agencies WHERE id = :i",
                i=workspace,
            )
            == "self_managed:Private landlord"
        )
        owner_memberships = (
            "SELECT count(*) FROM memberships m JOIN roles r ON r.id = m.role_id "
            "WHERE m.agency_id = :a AND r.key = 'owner_landlord'"
        )
        assert await _scoped_scalar(engine, workspace, owner_memberships, a=workspace) == 1

        # 0011 downgrade and upgrade: the workspace stays (as an agency) with its property.
        await asyncio.to_thread(command.downgrade, cfg, "0010")
        assert (
            await _scoped_scalar(
                engine,
                workspace,
                "SELECT count(*) FROM memberships WHERE agency_id = :a AND user_id = :u",
                a=workspace,
                u=owner,
            )
            == 0
        )
        await asyncio.to_thread(command.upgrade, cfg, "head")
        assert (
            await _scalar(
                engine,
                "SELECT kind || ':' || public_label || ':' || (owner_user_id IS NULL)::text "
                "FROM agencies WHERE id = :i",
                i=workspace,
            )
            == "agency:My properties:true"
        )
        assert (
            await _scoped_scalar(
                engine, workspace, "SELECT count(*) FROM properties WHERE id = :p", p=ws_property
            )
            == 1
        )
        # The owner can start a new workspace after the round trip.
        await create_self_managed_workspace(engine, owner)

        # Data for every downgrade that touches rows: an applicant membership (0004) and a
        # draft tenancy with two erased invite rows (0010).
        applicant = await create_user(engine, full_name="Applicant Person")
        await create_membership(engine, agency, applicant, "applicant")
        prop = await create_property(engine, agency)
        tenancy = await create_tenancy(engine, agency, prop)
        for _ in range(2):
            await add_tenancy_tenant(engine, agency, tenancy, invite_full_name="", invite_email="")

        async def invites() -> list[str]:
            async with engine.begin() as conn:
                await conn.execute(
                    text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)}
                )
                rows = await conn.execute(
                    text(
                        "SELECT invite_email FROM tenancy_tenants WHERE tenancy_id = :t "
                        "ORDER BY created_at, id"
                    ),
                    {"t": tenancy},
                )
                return [r[0] for r in rows]

        await asyncio.to_thread(command.downgrade, cfg, "0009")
        first, second = await invites()
        assert first == "" and second.startswith("erased+") and second.endswith("@invalid")
        await asyncio.to_thread(command.upgrade, cfg, "head")
        assert await invites() == ["", ""]

        await asyncio.to_thread(command.downgrade, cfg, "0003")
        async with engine.begin() as conn:
            await conn.execute(
                text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)}
            )
            left = (
                await conn.execute(
                    text("SELECT array_agg(user_id) FROM memberships WHERE agency_id = :a"),
                    {"a": agency},
                )
            ).scalar_one()
        assert left == [staff]

        await asyncio.to_thread(command.upgrade, cfg, "head")
        assert (
            await _scalar(
                engine, "SELECT relforcerowsecurity FROM pg_class " "WHERE relname = 'agencies'"
            )
            is True
        )
        assert (
            await _scalar(engine, "SELECT slug FROM agencies WHERE id = :i", i=agency)
            == "example-lettings"
        )
    finally:
        await engine.dispose()
