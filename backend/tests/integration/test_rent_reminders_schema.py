from datetime import date
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.factories import (
    create_agency,
    create_property,
    create_reminder_settings,
    create_rent_account,
    create_rent_entry,
    create_tenancy,
    create_user,
)
from tests.rls_helpers import assert_agency_isolated, assert_write_rejected, forced_rls_tables

pytestmark = pytest.mark.integration
TABLES = ["rent_reminder_settings", "rent_reminders"]
START = date(2027, 1, 1)


async def _exec(engine: AsyncEngine, agency: UUID, sql: str, **params: object) -> None:
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        await conn.execute(text(sql), params)


async def _world(engine: AsyncEngine) -> dict[str, UUID]:
    """An agency with reminders on and a tracked tenancy: one charge with a reminder sent, and
    a payment."""
    agency = await create_agency(engine)
    staff = await create_user(engine)
    tenancy = await create_tenancy(
        engine, agency, await create_property(engine, agency), status="active", start_date=START
    )
    await create_rent_account(engine, agency, tenancy, staff, first_due_on=START)
    charge = await create_rent_entry(
        engine, agency, tenancy, None, kind="charge", effective_on=START
    )
    payment = await create_rent_entry(engine, agency, tenancy, staff)
    await create_reminder_settings(engine, agency, staff)
    await _exec(
        engine,
        agency,
        "INSERT INTO rent_reminders (agency_id, entry_id, kind, recipients) "
        "VALUES (:a, :c, 'before', 1)",
        a=agency,
        c=charge,
    )
    return {
        "agency": agency,
        "staff": staff,
        "tenancy": tenancy,
        "charge": charge,
        "payment": payment,
    }


@pytest.fixture
async def two(migrator_engine: AsyncEngine) -> dict[str, dict[str, UUID]]:
    return {"a": await _world(migrator_engine), "b": await _world(migrator_engine)}


async def test_rls_enabled_and_forced_on_both_tables(app_engine: AsyncEngine) -> None:
    assert await forced_rls_tables(app_engine, TABLES) == set(TABLES)


@pytest.mark.parametrize("table", TABLES)
async def test_rows_visible_only_in_own_agency(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]], table: str
) -> None:
    await assert_agency_isolated(
        app_engine, table, owner=two["a"]["agency"], other=two["b"]["agency"]
    )


async def test_a_reminder_is_recorded_once_per_charge_and_kind(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    insert = (
        "INSERT INTO rent_reminders (agency_id, entry_id, kind, recipients) "
        "VALUES (:a, :e, :k, 1)"
    )
    with pytest.raises(IntegrityError, match="rent_reminders_entry_id_kind_key"):
        await _exec(migrator_engine, a["agency"], insert, a=a["agency"], e=a["charge"], k="before")
    await _exec(migrator_engine, a["agency"], insert, a=a["agency"], e=a["charge"], k="alert")
    with pytest.raises(DBAPIError, match="only a charge gets a rent reminder"):
        await _exec(migrator_engine, a["agency"], insert, a=a["agency"], e=a["payment"], k="after")
    with pytest.raises(IntegrityError, match="rent_reminders_kind_check"):
        await _exec(migrator_engine, a["agency"], insert, a=a["agency"], e=a["charge"], k="later")


async def test_a_reminder_for_another_agencys_charge_is_rejected(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a, b = two["a"], two["b"]
    await assert_write_rejected(  # another agency's id: row-level security
        app_engine,
        scope=a["agency"],
        sql="INSERT INTO rent_reminders (agency_id, entry_id, kind, recipients) "
        "VALUES (:ba, :c, 'after', 1)",
        params={"ba": b["agency"], "c": a["charge"]},
    )
    # Own agency id, other agency's charge: invisible to the guard, and the composite key.
    await assert_write_rejected(
        app_engine,
        scope=a["agency"],
        sql="INSERT INTO rent_reminders (agency_id, entry_id, kind, recipients) "
        "VALUES (:a, :bc, 'after', 1)",
        params={"a": a["agency"], "bc": b["charge"]},
        expect="only a charge gets a rent reminder",
    )


async def test_the_runtime_role_never_changes_or_deletes_a_reminder(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    for sql in (
        "UPDATE rent_reminders SET recipients = 0 WHERE entry_id = :c",
        "DELETE FROM rent_reminders WHERE entry_id = :c",
        "DELETE FROM rent_reminder_settings WHERE agency_id = :a",
    ):
        await assert_write_rejected(
            app_engine,
            scope=a["agency"],
            sql=sql,
            params={"c": a["charge"], "a": a["agency"]},
            expect="permission denied",
        )


@pytest.mark.parametrize(
    ("values", "constraint"),
    [
        ("true, 3, 3, 14, NULL", "rent_reminder_settings_enabled"),
        ("false, 3, 14, 14, NULL", "rent_reminder_settings_order"),
        ("false, 0, 3, 14, NULL", "rent_reminder_settings_before_days_check"),
        ("false, 15, 3, 14, NULL", "rent_reminder_settings_before_days_check"),
        ("false, 3, 3, 31, NULL", "rent_reminder_settings_final_days_check"),
    ],
)
async def test_settings_rules(migrator_engine: AsyncEngine, values: str, constraint: str) -> None:
    agency = await create_agency(migrator_engine)
    staff = await create_user(migrator_engine)
    with pytest.raises(IntegrityError, match=constraint):
        await _exec(
            migrator_engine,
            agency,
            "INSERT INTO rent_reminder_settings (agency_id, enabled, before_days, after_days, "  # noqa: S608
            f"final_days, enabled_on, updated_by) VALUES (:a, {values}, :s)",
            a=agency,
            s=staff,
        )


async def test_a_pause_names_who_paused_and_a_note_needs_a_pause(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    for sql in (
        "UPDATE rent_accounts SET reminders_paused_at = now() WHERE tenancy_id = :t",
        "UPDATE rent_accounts SET reminders_pause_note = 'Plan agreed' WHERE tenancy_id = :t",
        "UPDATE rent_accounts SET reminders_paused_at = now(), reminders_paused_by = :s, "
        "reminders_pause_note = '  ' WHERE tenancy_id = :t",
    ):
        with pytest.raises(IntegrityError, match="rent_accounts_pause"):
            await _exec(app_engine, a["agency"], sql, t=a["tenancy"], s=a["staff"])
    await _exec(
        app_engine,
        a["agency"],
        "UPDATE rent_accounts SET reminders_paused_at = now(), reminders_paused_by = :s, "
        "reminders_pause_note = 'Plan agreed' WHERE tenancy_id = :t",
        t=a["tenancy"],
        s=a["staff"],
    )


async def test_a_purged_account_cannot_be_paused(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    await _exec(
        migrator_engine,
        a["agency"],
        "UPDATE rent_accounts SET purged_at = now() WHERE tenancy_id = :t",
        t=a["tenancy"],
    )
    await assert_write_rejected(
        app_engine,
        scope=a["agency"],
        sql="UPDATE rent_accounts SET reminders_paused_at = now(), reminders_paused_by = :s "
        "WHERE tenancy_id = :t",
        params={"t": a["tenancy"], "s": a["staff"]},
        expect="a purged rent account never changes",
    )


async def test_notifications_take_the_rent_category_and_target(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    await _exec(
        app_engine,
        a["agency"],
        "INSERT INTO notifications (agency_id, recipient_user_id, type, category, target_type, "
        "target_id) VALUES (:a, :u, 'rent.due_soon', 'rent', 'rent', :t)",
        a=a["agency"],
        u=a["staff"],
        t=a["tenancy"],
    )
    async with app_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO notification_preferences (user_id, category, email_enabled) "
                "VALUES (:u, 'rent', false)"
            ),
            {"u": a["staff"]},
        )
