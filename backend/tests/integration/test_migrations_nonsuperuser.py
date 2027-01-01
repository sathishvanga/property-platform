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
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from testcontainers.postgres import PostgresContainer

from app.marketplace.operators import OperatorRefused, revoke_operator
from tests.factories import (
    add_tenancy_tenant,
    call_as,
    create_landlord_link,
    create_membership,
    create_property,
    create_self_managed_workspace,
    create_signed_up_agency,
    create_tenancy,
    create_user,
    make_operator,
    set_invite_sent,
    set_last_login,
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

        # Migration 0024: its SECURITY DEFINER functions run as this owner role, which is bound
        # by forced row-level security, so the owner policies must cover everything they touch.
        assert await _scalar(
            engine, "SELECT live FROM marketplace_advertisers WHERE agency_id = :i", i=agency
        )
        founder = await create_user(engine, full_name="Fay Founder")
        signed_up, _ = await create_signed_up_agency(engine, founder, label="Owner Role Lets")
        await set_last_login(engine, founder)
        operator = await create_user(engine, full_name="Olive Operator")
        await make_operator(engine, operator)
        reason = "Looked at the agency's details"

        # Migration 0027: a landlord nobody looked at goes back to waiting and off the public
        # site. An operator's approval and an operator's refusal both stand.
        landlords = {}
        decide = "SELECT operator_workspace_action(:a, :d, :r, :l)"
        for label, decision in (
            ("Private landlord", None),
            ("private landlord", "approve"),
            ("Rose Homes", "refuse"),
        ):
            landlord, _ = await create_self_managed_workspace(
                engine, await create_user(engine), public_label=label, approved=False
            )
            if decision:
                await call_as(engine, operator, decide, a=landlord, d=decision, r=reason, l=label)
            landlords[decision] = landlord

        async def decisions() -> dict[str | None, tuple[str, bool]]:
            async with engine.connect() as conn:
                rows = await conn.execute(
                    text(
                        "SELECT a.id, a.advertising_status, m.live FROM agencies a "
                        "JOIN marketplace_advertisers m ON m.agency_id = a.id"
                    )
                )
                found = {row[0]: (row[1], row[2]) for row in rows}
            return {decision: found[landlord] for decision, landlord in landlords.items()}

        kept = {"approve": ("approved", True), "refuse": ("refused", False)}
        await asyncio.to_thread(command.downgrade, cfg, "0026")
        assert await decisions() == {None: ("approved", True), **kept}
        await asyncio.to_thread(command.upgrade, cfg, "head")
        assert await decisions() == {None: ("waiting", False), **kept}
        assert await _scalar(
            engine, "SELECT live FROM marketplace_advertisers WHERE agency_id = :i", i=agency
        )

        listed = await call_as(
            engine,
            operator,
            "SELECT operator_workspaces('Owner Role Lets', NULL, NULL, NULL, NULL, 25, 0)",
        )
        assert listed["total"] == 1
        assert (listed["items"][0]["admins"], listed["items"][0]["properties"]) == (1, 0)
        assert listed["items"][0]["last_team_sign_in"] is not None
        # The earlier downgrade to 0003 dropped the portfolio tables, so make the rows to count.
        counted_property = await create_property(engine, agency)
        await create_tenancy(engine, agency, counted_property, status="active")
        counted = await call_as(engine, operator, "SELECT operator_workspace(:a)", a=agency)
        assert (counted["admins"], counted["properties"], counted["active_tenancies"]) == (1, 1, 1)
        await call_as(
            engine,
            operator,
            "SELECT operator_workspace_action(:a, 'approve', :r, 'Owner Role Lets')",
            a=signed_up,
            r=reason,
        )
        await call_as(
            engine,
            operator,
            "SELECT operator_workspace_action(:a, 'suspend', :r, NULL)",
            a=signed_up,
            r=reason,
        )
        detail = await call_as(engine, operator, "SELECT operator_workspace(:a)", a=signed_up)
        assert (detail["status"], detail["advertising_status"]) == ("suspended", "approved")
        assert [h["action"] for h in detail["history"]] == [
            "workspace.suspend",
            "advertising.approve",
        ]
        assert (
            await _scalar(
                engine, "SELECT live FROM marketplace_advertisers WHERE agency_id = :i", i=signed_up
            )
            is False
        )
        new_admin = await create_user(engine)
        add_admin = "SELECT operator_add_admin(:a, :u, :r, 'Nia New', 'nia@example.test')"
        # Nobody is invited into a suspended workspace (D54), and an operator is never the
        # target (D52): the workspace is reinstated for the invite and suspended again below.
        with pytest.raises(DBAPIError, match="workspace_suspended"):
            await call_as(engine, operator, add_admin, a=signed_up, u=new_admin, r=reason)
        await call_as(
            engine,
            operator,
            "SELECT operator_workspace_action(:a, 'reinstate', :r, NULL)",
            a=signed_up,
            r=reason,
        )
        with pytest.raises(DBAPIError, match="operator_target"):
            await call_as(engine, operator, add_admin, a=signed_up, u=operator, r=reason)
        added = await call_as(engine, operator, add_admin, a=signed_up, u=new_admin, r=reason)
        assert added["active"] is False
        with pytest.raises(DBAPIError, match="too_soon"):
            await call_as(engine, operator, add_admin, a=signed_up, u=new_admin, r=reason)
        account = await call_as(engine, operator, "SELECT operator_account(:u)", u=new_admin)
        assert [(m["role"], m["status"]) for m in account] == [("agency_admin", "pending")]
        await set_invite_sent(engine, signed_up, UUID(added["membership_id"]), None)
        async with engine.begin() as conn:
            await conn.execute(
                text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(signed_up)}
            )
            await conn.execute(
                text(
                    "UPDATE memberships SET invite_sent_at = now() - interval '1 day' "
                    "WHERE id = :m"
                ),
                {"m": UUID(added["membership_id"])},
            )
        assert (
            await call_as(
                engine,
                operator,
                "SELECT operator_resend_invite(:m)",
                m=UUID(added["membership_id"]),
            )
            == new_admin
        )
        await call_as(
            engine,
            operator,
            "SELECT operator_workspace_action(:a, 'suspend', :r, NULL)",
            a=signed_up,
            r=reason,
        )
        async with engine.begin() as conn:
            await conn.execute(
                text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(signed_up)}
            )
            await conn.execute(
                text(
                    "UPDATE memberships SET invite_sent_at = now() - interval '1 day' "
                    "WHERE id = :m"
                ),
                {"m": UUID(added["membership_id"])},
            )
        with pytest.raises(DBAPIError, match="workspace_suspended"):
            await call_as(
                engine,
                operator,
                "SELECT operator_resend_invite(:m)",
                m=UUID(added["membership_id"]),
            )
        second = await create_user(engine)
        await set_last_login(engine, second)
        await call_as(engine, operator, "SELECT operator_grant(:u, :r)", u=second, r=reason)
        await call_as(engine, second, "SELECT operator_revoke(:u, :r)", u=operator, r=reason)
        overview = await call_as(engine, second, "SELECT operator_overview()")
        assert overview["agencies_suspended"] == 1
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO audit_log (actor_user_id, action, target_type, target_id, "
                    "outcome, metadata) VALUES (:o, 'operator.workspace_suspend', 'agency', :t, "
                    "'allowed', CAST(:m AS jsonb))"
                ),
                {
                    "o": operator,
                    "t": str(signed_up),
                    "m": '{"action_id": "' + detail["history"][0]["id"] + '"}',
                },
            )
        activity = await call_as(engine, second, "SELECT operator_activity(NULL, NULL, 50, 0)")
        assert activity["total"] == 1
        assert (activity["items"][0]["reason"], activity["items"][0]["operator_name"]) == (
            reason,
            "Olive Operator",
        )
        await call_as(
            engine,
            second,
            "SELECT operator_workspace_action(:a, 'refuse', :r, NULL)",
            a=signed_up,
            r=reason,
        )
        async with engine.begin() as conn:
            await conn.execute(
                text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(signed_up)}
            )
            await conn.execute(text("SELECT request_advertising_review(:a)"), {"a": signed_up})
        assert (
            await _scalar(
                engine, "SELECT advertising_status FROM agencies WHERE id = :i", i=signed_up
            )
            == "waiting"
        )
        # Migration 0025: the same owner role records an acceptance and reads the two states.
        terms_admin = await create_user(engine)
        await create_membership(engine, agency, terms_admin, "agency_admin")
        async with engine.begin() as conn:
            for key, value in (("app.agency_id", agency), ("app.user_id", terms_admin)):
                await conn.execute(
                    text("SELECT set_config(:k, :v, true)"), {"k": key, "v": str(value)}
                )
            accepted = await conn.execute(text("SELECT accept_agency_terms('v-test')"))
            assert accepted.scalar_one() is True
        states = await call_as(
            engine, second, "SELECT operator_workspace_states(ARRAY[CAST(:a AS uuid)])", a=agency
        )
        assert states == {str(agency): {"status": "active", "advertising_status": "approved"}}
        # Security review L11: the command line has the console's guard. `second` is the
        # only operator of this database, so the command refuses; with another one it works.
        second_email = str(
            await _scalar(engine, "SELECT email::text FROM users WHERE id = :u", u=second)
        )
        with pytest.raises(OperatorRefused, match="the last platform operator"):
            await revoke_operator(engine, email=second_email)
        assert await _scalar(engine, "SELECT count(*) FROM platform_operators") == 1
        third = await create_user(engine)
        await make_operator(engine, third)
        assert await revoke_operator(engine, email=second_email) == second
        assert (await _scalar(engine, "SELECT array_agg(user_id) FROM platform_operators")) == [
            third
        ]
    finally:
        await engine.dispose()
