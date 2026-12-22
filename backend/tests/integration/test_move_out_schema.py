from datetime import date, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.factories import (
    archive_tenancy,
    create_agency,
    create_deposit,
    create_deposit_deduction,
    create_move_out,
    create_notice,
    create_property,
    create_rent_account,
    create_rent_entry,
    create_tenancy,
    create_user,
)
from tests.rls_helpers import assert_agency_isolated, forced_rls_tables

pytestmark = pytest.mark.integration
TABLES = [
    "renewal_settings",
    "renewal_reminders",
    "tenancy_notices",
    "move_outs",
    "deposit_deductions",
]
ROW_TABLES = ["tenancy_notices", "move_outs", "deposit_deductions"]
START = date(2026, 1, 1)


async def _exec(engine: AsyncEngine, agency: UUID, sql: str, **params: Any) -> None:
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        await conn.execute(text(sql), params)


async def _world(engine: AsyncEngine) -> dict[str, UUID]:
    agency = await create_agency(engine)
    staff = await create_user(engine)
    prop = await create_property(engine, agency)
    tenancy = await create_tenancy(engine, agency, prop, status="ended", start_date=START)
    deposit = await create_deposit(engine, agency, tenancy, staff, received_on=START)
    return {
        "agency": agency,
        "staff": staff,
        "property": prop,
        "tenancy": tenancy,
        "deposit": deposit,
        "notice": await create_notice(engine, agency, tenancy, staff, given_on=START),
        "move_out": await create_move_out(engine, agency, tenancy, staff, note="Keys in office"),
        "deduction": await create_deposit_deduction(engine, agency, tenancy, deposit, staff),
    }


@pytest.fixture
async def two(migrator_engine: AsyncEngine) -> dict[str, dict[str, UUID]]:
    return {"a": await _world(migrator_engine), "b": await _world(migrator_engine)}


async def test_rls_enabled_and_forced_on_every_new_table(app_engine: AsyncEngine) -> None:
    assert await forced_rls_tables(app_engine, TABLES) == set(TABLES)


@pytest.mark.parametrize("table", ROW_TABLES)
async def test_rows_visible_only_in_own_agency(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]], table: str
) -> None:
    await assert_agency_isolated(
        app_engine, table, owner=two["a"]["agency"], other=two["b"]["agency"]
    )


async def test_no_delete_grant_on_the_new_tables(app_engine: AsyncEngine) -> None:
    async with app_engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT table_name FROM information_schema.role_table_grants "
                "WHERE grantee = 'app_user' AND privilege_type = 'DELETE' "
                "AND table_name = ANY(:t)"
            ),
            {"t": TABLES},
        )
        assert list(rows) == []


async def test_archive_only_an_ended_tenancy_and_it_stays_archived(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    active = await create_tenancy(
        migrator_engine,
        a["agency"],
        await create_property(migrator_engine, a["agency"]),
        status="active",
    )
    with pytest.raises(IntegrityError, match="tenancies_archived"):
        await archive_tenancy(migrator_engine, a["agency"], active)
    await archive_tenancy(migrator_engine, a["agency"], a["tenancy"])
    with pytest.raises(DBAPIError, match="an archived tenancy stays archived"):
        await _exec(
            migrator_engine,
            a["agency"],
            "UPDATE tenancies SET archived_at = NULL WHERE id = :t",
            t=a["tenancy"],
        )


async def test_an_archived_tenancy_refuses_new_rows(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    await create_rent_account(
        migrator_engine, a["agency"], a["tenancy"], a["staff"], first_due_on=START
    )
    await archive_tenancy(migrator_engine, a["agency"], a["tenancy"])
    with pytest.raises(DBAPIError, match="this tenancy is archived"):
        await create_rent_entry(
            migrator_engine, a["agency"], a["tenancy"], a["staff"], effective_on=START
        )
    with pytest.raises(DBAPIError, match="this tenancy is archived"):
        await create_notice(migrator_engine, a["agency"], a["tenancy"], a["staff"], given_on=START)
    with pytest.raises(DBAPIError, match="this tenancy is archived"):
        await create_deposit_deduction(
            migrator_engine, a["agency"], a["tenancy"], a["deposit"], a["staff"]
        )
    # The retention purge still updates an archived tenancy's rows.
    await _exec(
        migrator_engine,
        a["agency"],
        "UPDATE move_outs SET note = '', keys_note = '', meter_readings = '', "
        "purged_at = now() WHERE id = :m",
        m=a["move_out"],
    )


async def test_one_live_notice_and_notices_are_never_edited(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    with pytest.raises(IntegrityError, match="tenancy_notices_one_live"):
        await create_notice(migrator_engine, a["agency"], a["tenancy"], a["staff"], given_on=START)
    with pytest.raises(DBAPIError, match="a notice is never edited"):
        await _exec(
            migrator_engine,
            a["agency"],
            "UPDATE tenancy_notices SET last_day = last_day + 1 WHERE id = :n",
            n=a["notice"],
        )
    with pytest.raises(IntegrityError, match="tenancy_notices_last_day"):
        await create_notice(
            migrator_engine,
            a["agency"],
            a["tenancy"],
            a["staff"],
            given_on=START,
            last_day=START - timedelta(days=1),
            withdrawn_reason="x",
        )
    await _exec(
        migrator_engine,
        a["agency"],
        "UPDATE tenancy_notices SET withdrawn_at = now(), withdrawn_by = :s, "
        "withdrawal_reason = 'Tenant changed their mind' WHERE id = :n",
        n=a["notice"],
        s=a["staff"],
    )
    with pytest.raises(DBAPIError, match="a notice is withdrawn once"):
        await _exec(
            migrator_engine,
            a["agency"],
            "UPDATE tenancy_notices SET withdrawn_at = now() + interval '1 day' WHERE id = :n",
            n=a["notice"],
        )
    # A new notice can be recorded once the old one is withdrawn.
    await create_notice(migrator_engine, a["agency"], a["tenancy"], a["staff"], given_on=START)


async def test_move_out_forwarding_fields_go_together(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    with pytest.raises(IntegrityError, match="move_outs_forwarding"):
        await _exec(
            migrator_engine,
            a["agency"],
            "UPDATE move_outs SET forwarding_address = '1 New Road' WHERE id = :m",
            m=a["move_out"],
        )
    with pytest.raises(IntegrityError, match="move_outs_tenancy_id_key"):
        await create_move_out(migrator_engine, a["agency"], a["tenancy"], a["staff"])


async def test_deposit_deductions_are_never_edited_and_reversed_once(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    with pytest.raises(DBAPIError, match="a deduction is never edited"):
        await _exec(
            migrator_engine,
            a["agency"],
            "UPDATE deposit_deductions SET amount_pence = 1 WHERE id = :d",
            d=a["deduction"],
        )
    await _exec(
        migrator_engine,
        a["agency"],
        "UPDATE deposit_deductions SET reversed_at = now(), reversed_by = :s, "
        "reversal_reason = 'Typed twice' WHERE id = :d",
        d=a["deduction"],
        s=a["staff"],
    )
    with pytest.raises(DBAPIError, match="a deduction is reversed once"):
        await _exec(
            migrator_engine,
            a["agency"],
            "UPDATE deposit_deductions SET reversed_at = now() + interval '1 day' WHERE id = :d",
            d=a["deduction"],
        )
    other_deposit = two["b"]["deposit"]
    with pytest.raises(IntegrityError):  # a deposit of another agency (composite key)
        await create_deposit_deduction(
            migrator_engine, a["agency"], a["tenancy"], other_deposit, a["staff"]
        )


async def test_renewal_link_rules_and_the_renewed_end_reason(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    prop = await create_property(migrator_engine, a["agency"])
    old = await create_tenancy(
        migrator_engine, a["agency"], prop, status="active", start_date=START
    )
    first = await create_tenancy(
        migrator_engine,
        a["agency"],
        prop,
        start_date=START + timedelta(days=400),
        renews_tenancy_id=old,
    )
    with pytest.raises(IntegrityError, match="tenancies_one_renewal"):
        await create_tenancy(
            migrator_engine,
            a["agency"],
            prop,
            start_date=START + timedelta(days=400),
            renews_tenancy_id=old,
        )
    second = await create_tenancy(
        migrator_engine, a["agency"], prop, start_date=START + timedelta(days=400)
    )
    third = await create_tenancy(
        migrator_engine, a["agency"], prop, start_date=START + timedelta(days=400)
    )
    link = "UPDATE tenancies SET renews_tenancy_id = :r WHERE id = :t"
    # The link is set when the tenancy is created and never changes: not from empty to a
    # value, not to another value, not back to empty.
    for tenancy, renews in ((second, third), (first, second), (first, None)):
        with pytest.raises(DBAPIError, match="a renewal link is set when the tenancy is created"):
            await _exec(migrator_engine, a["agency"], link, t=tenancy, r=renews)
    with pytest.raises(IntegrityError, match="tenancies_renews_other"):
        own = uuid4()
        await _exec(
            migrator_engine,
            a["agency"],
            "INSERT INTO tenancies (id, agency_id, property_id, status, start_date, rent_pence, "
            "rent_frequency, notice_period_days, renews_tenancy_id) "
            "VALUES (:i, :a, :p, 'draft', :s, 1, 'monthly', 30, :i)",
            i=own,
            a=a["agency"],
            p=prop,
            s=START + timedelta(days=400),
        )
    await _exec(
        migrator_engine,
        a["agency"],
        "UPDATE tenancies SET status = 'ended', ended_on = :d, end_reason = 'renewed' "
        "WHERE id = :t",
        t=old,
        d=START + timedelta(days=399),
    )


async def test_settings_lead_days_bounds(migrator_engine: AsyncEngine) -> None:
    agency = await create_agency(migrator_engine)
    staff = await create_user(migrator_engine)
    for days in (13, 181):
        with pytest.raises(IntegrityError, match="renewal_settings_lead_days_check"):
            await _exec(
                migrator_engine,
                agency,
                "INSERT INTO renewal_settings (agency_id, lead_days, updated_by) "
                "VALUES (:a, :d, :s)",
                a=agency,
                d=days,
                s=staff,
            )


async def test_permissions_and_categories(migrator_engine: AsyncEngine) -> None:
    async with migrator_engine.connect() as conn:
        rows = await conn.execute(
            text("SELECT id, key FROM permissions WHERE id BETWEEN 47 AND 49 ORDER BY id")
        )
        assert list(rows) == [
            (47, "move_out.view"),
            (48, "move_out.manage"),
            (49, "move_out.give_address"),
        ]
    agency = await create_agency(migrator_engine)
    user = await create_user(migrator_engine)
    await _exec(
        migrator_engine,
        agency,
        "INSERT INTO notifications (agency_id, recipient_user_id, type, category, target_type, "
        "target_id) VALUES (:a, :u, 'tenancy.renewal_due', 'tenancy', 'tenancy', :t)",
        a=agency,
        u=user,
        t=uuid4(),
    )
