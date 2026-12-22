from datetime import date, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.factories import (
    create_agency,
    create_deposit,
    create_evidence,
    create_property,
    create_rent_deduction,
    create_tenancy,
    create_user,
)
from tests.rls_helpers import assert_agency_isolated, forced_rls_tables

pytestmark = pytest.mark.integration
TABLES = ["tenancy_deposits", "rent_deductions"]
START = date(2027, 1, 1)


async def _exec(engine: AsyncEngine, agency: UUID, sql: str, **params: Any) -> None:
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        await conn.execute(text(sql), params)


async def _world(engine: AsyncEngine) -> dict[str, UUID]:
    agency = await create_agency(engine)
    staff = await create_user(engine)
    prop = await create_property(engine, agency)
    tenancy = await create_tenancy(engine, agency, prop, status="active", start_date=START)
    deposit = await create_deposit(engine, agency, tenancy, staff, received_on=START)
    deduction = await create_rent_deduction(engine, agency, prop, staff, dated_on=START)
    return {
        "agency": agency,
        "staff": staff,
        "property": prop,
        "tenancy": tenancy,
        "deposit": deposit,
        "deduction": deduction,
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


async def test_one_deposit_per_tenancy_on_an_active_or_ended_tenancy_only(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    with pytest.raises(IntegrityError, match="tenancy_deposits_tenancy_id_key"):
        await create_deposit(migrator_engine, a["agency"], a["tenancy"], a["staff"])
    draft = await create_tenancy(migrator_engine, a["agency"], a["property"])
    with pytest.raises(DBAPIError, match="a deposit is recorded only on an active or ended"):
        await create_deposit(migrator_engine, a["agency"], draft, a["staff"])


async def test_deposit_checks(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    update = "UPDATE tenancy_deposits SET {} WHERE id = :d"
    for change, constraint in (
        ("held_by = 'scheme', scheme_name = ''", "tenancy_deposits_scheme"),
        ("protected_on = received_on - 1", "tenancy_deposits_protected"),
        ("information_given_on = received_on - 1", "tenancy_deposits_information"),
        ("note = '   '", "tenancy_deposits_text"),
        ("held_by = 'bank'", "tenancy_deposits_held_by_check"),
        ("amount_pence = 0", "tenancy_deposits_amount_pence_check"),
        ("purged_at = now()", "tenancy_deposits_text_purge"),
    ):
        if change == "purged_at = now()":
            await _exec(
                migrator_engine, a["agency"], update.format("note = 'Kept'"), d=a["deposit"]
            )
        with pytest.raises(IntegrityError, match=constraint):
            await _exec(migrator_engine, a["agency"], update.format(change), d=a["deposit"])


async def test_a_deposit_keeps_its_tenancy_and_a_purged_one_never_changes(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a, b = two["a"], two["b"]
    other = await create_tenancy(
        migrator_engine,
        a["agency"],
        await create_property(migrator_engine, a["agency"]),
        status="active",
        start_date=START,
    )
    with pytest.raises(DBAPIError, match="a deposit record keeps its tenancy and creator"):
        await _exec(
            migrator_engine,
            a["agency"],
            "UPDATE tenancy_deposits SET tenancy_id = :t WHERE id = :d",
            t=other,
            d=a["deposit"],
        )
    await _exec(
        migrator_engine,
        a["agency"],
        "UPDATE tenancy_deposits SET amount_pence = 99, updated_at = now() WHERE id = :d",
        d=a["deposit"],
    )
    await _exec(
        migrator_engine,
        a["agency"],
        "UPDATE tenancy_deposits SET reference = '', note = '', purged_at = now() WHERE id = :d",
        d=a["deposit"],
    )
    with pytest.raises(DBAPIError, match="a purged deposit record never changes"):
        await _exec(
            migrator_engine,
            a["agency"],
            "UPDATE tenancy_deposits SET amount_pence = 100 WHERE id = :d",
            d=a["deposit"],
        )
    assert b["deposit"] != a["deposit"]


async def test_a_deduction_is_reversed_once_never_edited_and_frozen_once_purged(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    upd = "UPDATE rent_deductions SET {} WHERE id = :d"
    with pytest.raises(DBAPIError, match="a deduction is never edited"):
        await _exec(migrator_engine, a["agency"], upd.format("amount_pence = 1"), d=a["deduction"])
    with pytest.raises(DBAPIError, match="a deduction is never edited"):
        await _exec(
            migrator_engine, a["agency"], upd.format("description = 'Other'"), d=a["deduction"]
        )
    with pytest.raises(IntegrityError, match="rent_deductions_reversal"):
        await _exec(
            migrator_engine, a["agency"], upd.format("reversed_at = now()"), d=a["deduction"]
        )
    reverse = "reversed_at = now(), reversed_by = :u, reversal_reason = 'Duplicate'"
    await _exec(migrator_engine, a["agency"], upd.format(reverse), d=a["deduction"], u=a["staff"])
    with pytest.raises(DBAPIError, match="a deduction is reversed once"):
        await _exec(
            migrator_engine, a["agency"], upd.format(reverse), d=a["deduction"], u=a["staff"]
        )
    with pytest.raises(DBAPIError, match="a reversal reason is written once"):
        await _exec(
            migrator_engine, a["agency"], upd.format("reversal_reason = 'X'"), d=a["deduction"]
        )
    await _exec(
        migrator_engine,
        a["agency"],
        upd.format("description = '', reversal_reason = '', purged_at = now()"),
        d=a["deduction"],
    )
    with pytest.raises(DBAPIError, match="a purged deduction never changes"):
        await _exec(migrator_engine, a["agency"], upd.format("purged_at = now()"), d=a["deduction"])
    fresh = await create_rent_deduction(migrator_engine, a["agency"], a["property"], a["staff"])
    with pytest.raises(DBAPIError, match="a deduction is not reversed and purged at once"):
        await _exec(
            migrator_engine,
            a["agency"],
            upd.format(
                "reversed_at = now(), reversed_by = :u, description = '', purged_at = now()"
            ),
            d=fresh,
            u=a["staff"],
        )


async def test_a_request_key_records_one_deduction_per_property(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    key = uuid4()
    insert = (
        "INSERT INTO rent_deductions (agency_id, property_id, dated_on, category, description, "
        "amount_pence, request_key, created_by) VALUES (:a, :p, :on, :cat, 'Fee', 100, :k, :u)"
    )
    params = {"a": a["agency"], "p": a["property"], "on": START, "k": key, "u": a["staff"]}
    await _exec(migrator_engine, a["agency"], insert, cat="repair", **params)
    with pytest.raises(IntegrityError, match="rent_deductions_property_id_request_key_key"):
        await _exec(migrator_engine, a["agency"], insert, cat="repair", **params)
    with pytest.raises(IntegrityError, match="rent_deductions_category_check"):
        await _exec(migrator_engine, a["agency"], insert, cat="tax", **(params | {"k": uuid4()}))


async def test_deposit_files_name_their_deposit_and_tenancy(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    linked = await create_evidence(
        migrator_engine,
        a["agency"],
        a["property"],
        a["staff"],
        subject_type="deposit",
        tenancy_id=a["tenancy"],
        deposit_id=a["deposit"],
        content_type="application/pdf",
        display_filename="certificate.pdf",
    )
    with pytest.raises(IntegrityError, match="evidence_subject"):
        await create_evidence(
            migrator_engine,
            a["agency"],
            a["property"],
            a["staff"],
            subject_type="deposit",
            deposit_id=a["deposit"],
        )
    with pytest.raises(IntegrityError, match="evidence_subject"):
        await create_evidence(
            migrator_engine,
            a["agency"],
            a["property"],
            a["staff"],
            subject_type="issue",
            tenancy_id=a["tenancy"],
            deposit_id=a["deposit"],
        )
    earlier = await create_tenancy(
        migrator_engine,
        a["agency"],
        a["property"],
        status="ended",
        start_date=START - timedelta(days=800),
    )
    other = await create_deposit(
        migrator_engine, a["agency"], earlier, a["staff"], received_on=START - timedelta(days=800)
    )
    with pytest.raises(DBAPIError, match="evidence links are set once"):
        await _exec(
            migrator_engine,
            a["agency"],
            "UPDATE evidence_files SET deposit_id = :d WHERE id = :f",
            d=other,
            f=linked,
        )


async def test_rent_statements_is_granted_to_the_four_roles(
    migrator_engine: AsyncEngine,
) -> None:
    async with migrator_engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT r.key FROM role_permissions rp JOIN roles r ON r.id = rp.role_id "
                "JOIN permissions p ON p.id = rp.permission_id WHERE p.key = 'rent.statements'"
            )
        )
        assert {r[0] for r in rows} == {
            "agency_admin",
            "agency_staff",
            "owner_landlord",
            "landlord",
        }
        pid = (
            await conn.execute(text("SELECT id FROM permissions WHERE key = 'rent.statements'"))
        ).scalar_one()
    assert pid == 46
