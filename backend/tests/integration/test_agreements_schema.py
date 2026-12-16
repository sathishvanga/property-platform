import asyncio
from pathlib import Path
from uuid import UUID

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.factories import (
    add_tenancy_tenant,
    create_agency,
    create_property,
    create_tenancy,
    create_user,
    set_agreement_state,
)
from tests.rls_helpers import assert_agency_isolated, assert_write_rejected, forced_rls_tables

pytestmark = pytest.mark.integration
BACKEND = Path(__file__).resolve().parents[2]
TABLES = ["agreements", "agreement_signers", "agreement_files", "agreement_events"]


async def _world(engine: AsyncEngine) -> dict[str, UUID]:
    agency = await create_agency(engine)
    prop = await create_property(engine, agency)
    tenancy = await create_tenancy(engine, agency, prop)
    tenant = await create_user(engine)
    await add_tenancy_tenant(engine, agency, tenancy, user_id=tenant, is_lead=True)
    ids = await set_agreement_state(engine, agency, tenancy, "under_agency_review")
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        await conn.execute(
            text(
                "INSERT INTO agreement_events (agency_id, agreement_id, action, reason) "
                "VALUES (:a, :ag, 'request_correction', 'Page 3 is unsigned')"
            ),
            {"a": agency, "ag": ids["agreement"]},
        )
        await conn.execute(
            text(
                "INSERT INTO notification_log (agency_id, recipient_user_id, type, status) "
                "VALUES (:a, :u, 'agreement.released', 'sent')"
            ),
            {"a": agency, "u": tenant},
        )
    return {
        "agency": agency,
        "tenancy": tenancy,
        "tenant": tenant,
        "agreement": ids["agreement"],
        "unsigned": ids["unsigned"],
        "signer": ids["signers"][0],
    }


@pytest.fixture
async def two(migrator_engine: AsyncEngine) -> dict[str, dict[str, UUID]]:
    return {"a": await _world(migrator_engine), "b": await _world(migrator_engine)}


async def _scoped_exec(engine: AsyncEngine, agency: UUID, sql: str, **params: object) -> None:
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        await conn.execute(text(sql), params)


async def test_rls_enabled_and_forced(app_engine: AsyncEngine) -> None:
    tables = [*TABLES, "notification_log"]
    assert await forced_rls_tables(app_engine, tables) == set(tables)


@pytest.mark.parametrize("table", [*TABLES, "notification_log"])
async def test_rows_visible_only_in_own_agency(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]], table: str
) -> None:
    await assert_agency_isolated(
        app_engine, table, owner=two["a"]["agency"], other=two["b"]["agency"]
    )


async def test_insert_with_other_agency_id_rejected(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a, b = two["a"], two["b"]
    await assert_write_rejected(
        app_engine,
        scope=a["agency"],
        sql=(
            "INSERT INTO agreement_events (agency_id, agreement_id, action) "
            "VALUES (:b, :ag, 'release')"
        ),
        params={"b": b["agency"], "ag": b["agreement"]},
    )


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM agreement_files WHERE agreement_id = :ag",
        "DELETE FROM agreement_events WHERE agreement_id = :ag",
        "DELETE FROM agreement_signers WHERE agreement_id = :ag",
        "UPDATE agreement_files SET object_key = 'x' WHERE agreement_id = :ag",
        "UPDATE agreement_files SET sha256 = repeat('a', 64) WHERE agreement_id = :ag",
        "UPDATE agreement_events SET action = 'complete' WHERE agreement_id = :ag",
        "DELETE FROM notification_log WHERE agency_id IS NOT NULL",
    ],
)
async def test_files_and_events_are_immutable_for_the_runtime_role(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]], sql: str
) -> None:
    a = two["a"]
    await assert_write_rejected(
        app_engine,
        scope=a["agency"],
        sql=sql,
        params={"ag": a["agreement"]},
        expect="permission denied",
    )


@pytest.mark.parametrize(
    ("sql", "message"),
    [
        (
            "UPDATE agreement_files SET scan_status = 'infected' WHERE id = :f",
            "scan result is final",
        ),
        (
            "UPDATE agreement_files SET display_filename = 'renamed.pdf' WHERE id = :f",
            "change only at purge",
        ),
        (
            "UPDATE agreement_files SET purged_at = now(), display_filename = 'x.pdf' "
            "WHERE id = :f",
            "only clears",
        ),
        (
            "UPDATE agreement_events SET reason = 'changed' WHERE agreement_id = :ag",
            "append-only",
        ),
    ],
)
async def test_guards_allow_only_the_scan_result_and_the_purge(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]], sql: str, message: str
) -> None:
    a = two["a"]
    await assert_write_rejected(
        app_engine,
        scope=a["agency"],
        sql=sql,
        params={"f": a["unsigned"], "ag": a["agreement"]},
        expect=message,
    )


async def test_the_purge_clears_file_names_and_event_reasons(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    await _scoped_exec(
        app_engine,
        a["agency"],
        "UPDATE agreement_files SET purged_at = now(), display_filename = '', "
        "on_behalf_reason = NULL WHERE agreement_id = :ag",
        ag=a["agreement"],
    )
    await _scoped_exec(
        app_engine,
        a["agency"],
        "UPDATE agreement_events SET reason = NULL WHERE agreement_id = :ag",
        ag=a["agreement"],
    )
    with pytest.raises(IntegrityError, match="purge is final"):
        await _scoped_exec(
            app_engine,
            a["agency"],
            "UPDATE agreement_files SET purged_at = NULL WHERE agreement_id = :ag",
            ag=a["agreement"],
        )


async def test_an_agreement_with_files_cannot_be_deleted(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    await assert_write_rejected(
        app_engine,
        scope=a["agency"],
        sql="DELETE FROM agreements WHERE id = :ag",
        params={"ag": a["agreement"]},
        expect="cannot be deleted",
    )


async def test_one_open_agreement_per_tenancy(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    insert = (
        "INSERT INTO agreements (agency_id, tenancy_id, jurisdiction, "
        "landlord_approval_required) VALUES (:a, :t, 'england', false)"
    )
    with pytest.raises(IntegrityError, match="agreements_one_open_per_tenancy"):
        await _scoped_exec(migrator_engine, a["agency"], insert, a=a["agency"], t=a["tenancy"])
    await _scoped_exec(
        migrator_engine,
        a["agency"],
        "UPDATE agreements SET status = 'cancelled', cancelled_at = now(), "
        "cancel_reason = 'Wrong document' WHERE id = :ag",
        ag=a["agreement"],
    )
    await _scoped_exec(migrator_engine, a["agency"], insert, a=a["agency"], t=a["tenancy"])


@pytest.mark.parametrize(
    ("change", "constraint"),
    [
        ("status = 'unknown'", "agreements_status_check"),
        ("status = 'completed'", "agreements_completed_fields"),
        ("status = 'cancelled'", "agreements_cancel_fields"),
        ("landlord_approved_at = now()", "agreements_approval_fields"),
        ("title = NULL", "agreements_uploaded_fields"),
        ("released_at = NULL", "agreements_released_fields"),
        ("document_type = 'lease'", "agreements_document_type_check"),
    ],
)
async def test_agreement_check_constraints(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]], change: str, constraint: str
) -> None:
    a = two["a"]
    with pytest.raises(IntegrityError, match=constraint):
        await _scoped_exec(
            migrator_engine,
            a["agency"],
            f"UPDATE agreements SET {change} WHERE id = :ag",  # noqa: S608 - test constants
            ag=a["agreement"],
        )


@pytest.mark.parametrize(
    ("change", "constraint"),
    [
        ("status = 'accepted'", "agreement_signers_status_fields"),
        ("status = 'correction_requested'", "agreement_signers_status_fields"),
        ("tenancy_tenant_id = NULL", "agreement_signers_party_fields"),
        ("party = 'other'", "agreement_signers_party_fields"),
    ],
)
async def test_signer_check_constraints(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]], change: str, constraint: str
) -> None:
    a = two["a"]
    with pytest.raises(IntegrityError, match=constraint):
        await _scoped_exec(
            migrator_engine,
            a["agency"],
            f"UPDATE agreement_signers SET {change} WHERE id = :s",  # noqa: S608 - test constants
            s=a["signer"],
        )


async def test_a_draft_tenancy_can_be_cancelled_but_not_reopened(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    agency = await create_agency(migrator_engine)
    tenancy = await create_tenancy(
        migrator_engine, agency, await create_property(migrator_engine, agency)
    )
    with pytest.raises(IntegrityError, match="tenancies_cancelled_fields"):
        await _scoped_exec(
            app_engine, agency, "UPDATE tenancies SET status = 'cancelled' WHERE id = :t", t=tenancy
        )
    await _scoped_exec(
        app_engine,
        agency,
        "UPDATE tenancies SET status = 'cancelled', cancelled_at = now() WHERE id = :t",
        t=tenancy,
    )
    for target in ("draft", "active"):
        await assert_write_rejected(
            app_engine,
            scope=agency,
            sql=f"UPDATE tenancies SET status = '{target}' WHERE id = :t",  # noqa: S608
            params={"t": tenancy},
            expect="Invalid tenancy status change",
        )
    await assert_write_rejected(
        app_engine,
        scope=agency,
        sql="DELETE FROM tenancies WHERE id = :t",
        params={"t": tenancy},
        expect="Only a draft tenancy can be deleted",
    )


async def test_permissions_and_grants_are_seeded(migrator_engine: AsyncEngine) -> None:
    async with migrator_engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT p.id, p.key, array_agg(r.key ORDER BY r.key) FROM permissions p "
                "JOIN role_permissions rp ON rp.permission_id = p.id "
                "JOIN roles r ON r.id = rp.role_id WHERE p.key LIKE 'agreements.%' "
                "GROUP BY p.id, p.key ORDER BY p.id"
            )
        )
        seeded = [(r[0], r[1], r[2]) for r in rows]
    assert seeded == [
        (
            27,
            "agreements.view",
            ["agency_admin", "agency_staff", "applicant", "landlord", "owner_landlord", "tenant"],
        ),
        (28, "agreements.manage", ["agency_admin", "agency_staff", "owner_landlord"]),
        (29, "agreements.approve", ["landlord"]),
        (30, "agreements.sign", ["applicant", "landlord", "owner_landlord", "tenant"]),
    ]


async def test_downgrade_drops_agreements_and_cancelled_drafts_and_upgrade_backfills(
    migrated_db: dict[str, str], migrator_engine: AsyncEngine
) -> None:
    agency = await create_agency(migrator_engine)
    prop = await create_property(migrator_engine, agency)
    cancelled = await create_tenancy(migrator_engine, agency, prop)
    await add_tenancy_tenant(
        migrator_engine, agency, cancelled, invite_full_name="Ivy", invite_email="ivy@example.com"
    )
    await _scoped_exec(
        migrator_engine,
        agency,
        "UPDATE tenancies SET status = 'cancelled', cancelled_at = now() WHERE id = :t",
        t=cancelled,
    )
    draft = await create_tenancy(migrator_engine, agency, prop)
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "migrations"))
    cfg.set_main_option("sqlalchemy.url", migrated_db["migrator"])
    await asyncio.to_thread(command.downgrade, cfg, "0014")
    try:
        async with migrator_engine.connect() as conn:
            table = (await conn.execute(text("SELECT to_regclass('agreements')"))).scalar_one()
            left = (
                (
                    await conn.execute(
                        text("SELECT id FROM tenancies WHERE id IN (:c, :d)"),
                        {"c": cancelled, "d": draft},
                    )
                )
                .scalars()
                .all()
            )
        assert table is None and left == [draft]
    finally:
        await asyncio.to_thread(command.upgrade, cfg, "head")
    async with migrator_engine.connect() as conn:
        backfilled = (
            (
                await conn.execute(
                    text("SELECT status FROM agreements WHERE tenancy_id = :d"), {"d": draft}
                )
            )
            .scalars()
            .all()
        )
    assert backfilled == ["awaiting_agency_upload"]
