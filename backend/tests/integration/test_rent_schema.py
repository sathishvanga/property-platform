from datetime import date, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.factories import (
    add_tenancy_tenant,
    create_agency,
    create_property,
    create_rent_account,
    create_rent_entry,
    create_tenancy,
    create_user,
)
from tests.rls_helpers import assert_agency_isolated, assert_write_rejected, forced_rls_tables

pytestmark = pytest.mark.integration
TABLES = ["rent_accounts", "rent_entries"]
START = date(2027, 1, 1)


async def _exec(engine: AsyncEngine, agency: UUID, sql: str, **params: object) -> None:
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        await conn.execute(text(sql), params)


async def _world(engine: AsyncEngine) -> dict[str, UUID]:
    """An agency with an active tracked tenancy: one charge, one payment and one credit."""
    agency = await create_agency(engine)
    prop = await create_property(engine, agency)
    staff = await create_user(engine)
    tenancy = await create_tenancy(engine, agency, prop, status="active", start_date=START)
    tenant = await create_user(engine)
    await add_tenancy_tenant(engine, agency, tenancy, user_id=tenant, is_lead=True)
    await create_rent_account(engine, agency, tenancy, staff, first_due_on=START)
    charge = await create_rent_entry(
        engine, agency, tenancy, None, kind="charge", effective_on=START
    )
    payment = await create_rent_entry(engine, agency, tenancy, staff, reference="BACS 1")
    credit = await create_rent_entry(engine, agency, tenancy, staff, kind="credit", note="Boiler")
    return {
        "agency": agency,
        "property": prop,
        "staff": staff,
        "tenancy": tenancy,
        "charge": charge,
        "payment": payment,
        "credit": credit,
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


async def test_an_entry_of_another_agencys_tenancy_is_rejected(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a, b = two["a"], two["b"]
    await assert_write_rejected(
        app_engine,
        scope=a["agency"],
        sql="INSERT INTO rent_entries (agency_id, tenancy_id, kind, amount_pence, effective_on) "
        "VALUES (:ba, :bt, 'charge', 100, DATE '2027-02-01')",
        params={"ba": b["agency"], "bt": b["tenancy"]},
    )
    with pytest.raises(IntegrityError):  # own agency id, other agency's tenancy: composite key
        await _exec(
            app_engine,
            a["agency"],
            "INSERT INTO rent_entries (agency_id, tenancy_id, kind, amount_pence, effective_on) "
            "VALUES (:a, :bt, 'charge', 100, DATE '2027-02-01')",
            a=a["agency"],
            bt=b["tenancy"],
        )


async def test_the_runtime_role_cannot_delete_rent_rows(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    for sql in (
        "DELETE FROM rent_entries WHERE id = :p",
        "DELETE FROM rent_accounts WHERE tenancy_id = :t",
    ):
        await assert_write_rejected(
            app_engine,
            scope=a["agency"],
            sql=sql,
            params={"p": a["payment"], "t": a["tenancy"]},
            expect="permission denied",
        )


async def test_an_entry_is_never_edited(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    await assert_write_rejected(
        app_engine,
        scope=a["agency"],
        sql="UPDATE rent_entries SET amount_pence = 1 WHERE id = :p",
        params={"p": a["payment"]},
        expect="permission denied",
    )
    for sql in (
        "UPDATE rent_entries SET reference = 'changed' WHERE id = :p",
        "UPDATE rent_entries SET note = 'changed' WHERE id = :c",
    ):
        await assert_write_rejected(
            app_engine,
            scope=a["agency"],
            sql=sql,
            params={"p": a["payment"], "c": a["credit"]},
            expect="a rent entry is never edited",
        )


async def test_a_reversal_is_set_once_with_a_reason(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    with pytest.raises(DBAPIError, match="rent_entries_reversal"):
        await _exec(
            app_engine,
            a["agency"],
            "UPDATE rent_entries SET reversed_at = now(), reversed_by = :s WHERE id = :p",
            s=a["staff"],
            p=a["payment"],
        )
    reverse = (
        "UPDATE rent_entries SET reversed_at = now(), reversed_by = :s, "
        "reversal_reason = :r WHERE id = :p"
    )
    await _exec(app_engine, a["agency"], reverse, s=a["staff"], r="Bounced", p=a["payment"])
    for sql, expect in (
        (reverse, "a rent entry is reversed once"),
        (
            "UPDATE rent_entries SET reversal_reason = :r WHERE id = :p",
            "a reversal reason is written once",
        ),
        (
            "UPDATE rent_entries SET reversed_at = NULL, reversed_by = NULL, reversal_reason = '' "
            "WHERE id = :p",
            "a rent entry is reversed once",
        ),
    ):
        await assert_write_rejected(
            app_engine,
            scope=a["agency"],
            sql=sql,
            params={"s": a["staff"], "r": "Again", "p": a["payment"]},
            expect=expect,
        )


async def test_one_live_charge_per_due_date_and_one_live_opening(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    with pytest.raises(IntegrityError, match="rent_entries_one_charge"):
        await create_rent_entry(
            migrator_engine, a["agency"], a["tenancy"], None, kind="charge", effective_on=START
        )
    # A reversed charge frees its due date (a changed setup creates it again).
    await _exec(
        migrator_engine,
        a["agency"],
        "UPDATE rent_entries SET reversed_at = now(), reversed_by = :s, "
        "reversal_reason = 'Tracking setup changed' WHERE id = :c",
        s=a["staff"],
        c=a["charge"],
    )
    await create_rent_entry(
        migrator_engine, a["agency"], a["tenancy"], None, kind="charge", effective_on=START
    )
    await create_rent_entry(
        migrator_engine, a["agency"], a["tenancy"], a["staff"], kind="opening_owed"
    )
    with pytest.raises(IntegrityError, match="rent_entries_one_opening"):
        await create_rent_entry(
            migrator_engine, a["agency"], a["tenancy"], a["staff"], kind="opening_credit"
        )


@pytest.mark.parametrize(
    ("values", "constraint"),
    [
        ("'payment', 100, NULL, 7, gen_random_uuid(), :s", "rent_entries_payment"),
        ("'charge', 100, 'cash', NULL, NULL, NULL", "rent_entries_payment"),
        ("'payment', 0, 'cash', 7, gen_random_uuid(), :s", "rent_entries_amount_pence_check"),
        ("'credit', 100, NULL, NULL, gen_random_uuid(), :s", "rent_entries_note"),
        ("'debit', 100, NULL, NULL, NULL, :s", "rent_entries_manual"),
    ],
)
async def test_entry_rules(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]], values: str, constraint: str
) -> None:
    a = two["a"]
    with pytest.raises(IntegrityError, match=constraint):
        await _exec(
            migrator_engine,
            a["agency"],
            "INSERT INTO rent_entries (agency_id, tenancy_id, kind, amount_pence, method, "  # noqa: S608
            f"receipt_number, request_key, created_by, effective_on) VALUES (:a, :t, {values}, "
            "DATE '2027-02-01')",
            a=a["agency"],
            t=a["tenancy"],
            s=a["staff"],
        )


async def test_the_setup_is_fixed_once_a_payment_exists_and_receipt_numbers_are_unique(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    await assert_write_rejected(
        app_engine,
        scope=a["agency"],
        sql="UPDATE rent_accounts SET first_due_on = first_due_on + 1 WHERE tenancy_id = :t",
        params={"t": a["tenancy"]},
        expect="tracking cannot change after a payment is recorded",
    )
    with pytest.raises(IntegrityError, match="rent_entries_receipt"):
        await _exec(
            migrator_engine,
            a["agency"],
            "INSERT INTO rent_entries (agency_id, tenancy_id, kind, amount_pence, method, "
            "receipt_number, request_key, created_by, effective_on) SELECT agency_id, "
            "tenancy_id, 'payment', 100, 'cash', receipt_number, gen_random_uuid(), created_by, "
            "effective_on FROM rent_entries WHERE id = :p",
            p=a["payment"],
        )
    async with migrator_engine.connect() as conn:
        await conn.execute(
            text("SELECT set_config('app.agency_id', :a, false)"), {"a": str(a["agency"])}
        )
        kind = (
            await conn.execute(
                text("SELECT kind FROM record_counters WHERE agency_id = :a AND kind = 'receipt'"),
                {"a": a["agency"]},
            )
        ).scalar_one()
    assert kind == "receipt"


async def test_the_purge_blanks_text_and_then_nothing_changes(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    await _exec(
        migrator_engine,
        a["agency"],
        "UPDATE rent_entries SET reference = '', note = '', purged_at = now() "
        "WHERE tenancy_id = :t",
        t=a["tenancy"],
    )
    await _exec(
        migrator_engine,
        a["agency"],
        "UPDATE rent_accounts SET purged_at = now() WHERE tenancy_id = :t",
        t=a["tenancy"],
    )
    with pytest.raises(DBAPIError, match="a purged rent entry never changes"):
        await _exec(
            migrator_engine,
            a["agency"],
            "UPDATE rent_entries SET reversed_at = now(), reversed_by = :s, "
            "reversal_reason = 'Late' WHERE id = :p",
            s=a["staff"],
            p=a["payment"],
        )
    with pytest.raises(DBAPIError, match="a purged rent account never changes"):
        await _exec(
            migrator_engine,
            a["agency"],
            "UPDATE rent_accounts SET charged_through = :d WHERE tenancy_id = :t",
            d=START + timedelta(days=60),
            t=a["tenancy"],
        )


async def test_a_reversal_and_the_purge_never_happen_in_one_update(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    """Otherwise the purge's blank reason would let a reversal through without one."""
    a = two["a"]
    with pytest.raises(DBAPIError, match="a rent entry is not reversed and purged at once"):
        await _exec(
            migrator_engine,
            a["agency"],
            "UPDATE rent_entries SET reversed_at = now(), reversed_by = :s, reference = '', "
            "note = '', purged_at = now() WHERE id = :p",
            s=a["staff"],
            p=a["payment"],
        )


async def test_a_purged_account_takes_no_new_entries(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    await _exec(
        migrator_engine,
        a["agency"],
        "UPDATE rent_accounts SET purged_at = now() WHERE tenancy_id = :t",
        t=a["tenancy"],
    )
    with pytest.raises(DBAPIError, match="a purged rent account takes no new entries"):
        await create_rent_entry(
            migrator_engine,
            a["agency"],
            a["tenancy"],
            None,
            kind="charge",
            effective_on=START + timedelta(days=31),
        )
    await assert_write_rejected(
        app_engine,
        scope=a["agency"],
        sql="INSERT INTO rent_entries (agency_id, tenancy_id, kind, amount_pence, effective_on) "
        "VALUES (:a, :t, 'charge', 100, DATE '2027-03-01')",
        params={"a": a["agency"], "t": a["tenancy"]},
        expect="a purged rent account takes no new entries",
    )


@pytest.mark.parametrize("blank", [" ", "  \t\n "])
async def test_a_note_or_reversal_reason_of_only_whitespace_is_rejected(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]], blank: str
) -> None:
    a = two["a"]
    for kind in ("credit", "payment"):
        with pytest.raises(IntegrityError, match="rent_entries_note"):
            await create_rent_entry(
                migrator_engine, a["agency"], a["tenancy"], a["staff"], kind=kind, note=blank
            )
    with pytest.raises(IntegrityError, match="rent_entries_reversal"):
        await _exec(
            migrator_engine,
            a["agency"],
            "UPDATE rent_entries SET reversed_at = now(), reversed_by = :s, "
            "reversal_reason = :r WHERE id = :p",
            s=a["staff"],
            r=blank,
            p=a["payment"],
        )


async def test_an_account_needs_a_tenancy_of_the_same_agency(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a, b = two["a"], two["b"]
    with pytest.raises(IntegrityError):
        await create_rent_account(migrator_engine, a["agency"], b["tenancy"], a["staff"])
    with pytest.raises(IntegrityError):  # one account per tenancy
        await create_rent_account(migrator_engine, a["agency"], a["tenancy"], a["staff"])
    assert uuid4() != a["tenancy"]
