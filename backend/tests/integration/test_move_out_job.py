from datetime import UTC, date, datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.move_out.daily import move_out_agency
from tests.factories import (
    add_tenancy_tenant,
    audit_rows,
    create_agency,
    create_deposit,
    create_deposit_deduction,
    create_membership,
    create_move_out,
    create_notice,
    create_property,
    create_tenancy,
    create_user,
)

pytestmark = pytest.mark.integration


async def _set_end(engine: AsyncEngine, agency: UUID, tenancy: UUID, ended_on: date) -> None:
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        await conn.execute(
            text("UPDATE tenancies SET start_date = :s, ended_on = :e WHERE id = :t"),
            {"s": ended_on - timedelta(days=365), "e": ended_on, "t": tenancy},
        )


async def _row(engine: AsyncEngine, agency: UUID, sql: str, **params: object) -> tuple:  # type: ignore[type-arg]
    async with engine.connect() as conn:
        await conn.execute(
            text("SELECT set_config('app.agency_id', :a, false)"), {"a": str(agency)}
        )
        return tuple((await conn.execute(text(sql), params)).one())


async def _run(app_engine: AsyncEngine, agency: UUID, now: datetime):  # type: ignore[no-untyped-def]
    async with AsyncSession(app_engine) as db, db.begin():
        return await move_out_agency(
            db, agency, now=now, archive_days=180, forwarding_days=365, years=6
        )


async def test_archive_forwarding_and_retention_run_once(
    migrator_engine: AsyncEngine, app_engine: AsyncEngine
) -> None:
    agency = await create_agency(migrator_engine)
    staff = await create_user(migrator_engine)
    tenant = await create_user(migrator_engine)
    await create_membership(migrator_engine, agency, tenant, "tenant")
    tenancy = await create_tenancy(
        migrator_engine, agency, await create_property(migrator_engine, agency), status="ended"
    )
    await add_tenancy_tenant(migrator_engine, agency, tenancy, user_id=tenant, is_lead=True)
    ended_on = date(2020, 1, 31)
    await _set_end(migrator_engine, agency, tenancy, ended_on)
    deposit = await create_deposit(
        migrator_engine, agency, tenancy, staff, received_on=ended_on - timedelta(days=365)
    )
    await create_deposit_deduction(migrator_engine, agency, tenancy, deposit, staff)
    await create_notice(
        migrator_engine,
        agency,
        tenancy,
        staff,
        given_on=ended_on - timedelta(days=30),
        last_day=ended_on,
        note="Given at the office",
    )
    await create_move_out(
        migrator_engine, agency, tenancy, staff, forwarding_address="1 New Road", note="Keys late"
    )

    # 200 days after the end: archived and the address kept.
    first = await _run(app_engine, agency, datetime(2020, 8, 18, 12, tzinfo=UTC))
    assert (first.archived, first.forwarding_blanked, first.purged) == (1, 0, 0)
    # 400 days after: the address is blanked.
    second = await _run(app_engine, agency, datetime(2021, 3, 6, 12, tzinfo=UTC))
    assert (second.archived, second.forwarding_blanked) == (0, 1)
    # Over 6 years after: notes, notice notes and deduction text are blanked.
    third = await _run(app_engine, agency, datetime(2026, 3, 1, 12, tzinfo=UTC))
    assert third.purged == 1
    assert await _row(
        migrator_engine,
        agency,
        "SELECT note, forwarding_address FROM move_outs WHERE tenancy_id = :t",
        t=tenancy,
    ) == ("", "")
    assert await _row(
        migrator_engine, agency, "SELECT note FROM tenancy_notices WHERE tenancy_id = :t", t=tenancy
    ) == ("",)
    assert await _row(
        migrator_engine,
        agency,
        "SELECT description FROM deposit_deductions WHERE tenancy_id = :t",
        t=tenancy,
    ) == ("",)
    again = await _run(app_engine, agency, datetime(2026, 3, 1, 12, tzinfo=UTC))
    assert (again.archived, again.forwarding_blanked, again.purged) == (0, 0, 0)


async def test_the_job_archive_removes_the_tenant_membership_only_without_another_tenancy(
    migrator_engine: AsyncEngine, app_engine: AsyncEngine
) -> None:
    agency = await create_agency(migrator_engine)
    tenant = await create_user(migrator_engine)
    await create_membership(migrator_engine, agency, tenant, "tenant")
    old = await create_tenancy(
        migrator_engine, agency, await create_property(migrator_engine, agency), status="ended"
    )
    await add_tenancy_tenant(migrator_engine, agency, old, user_id=tenant, is_lead=True)
    await _set_end(migrator_engine, agency, old, date(2020, 1, 31))
    current = await create_tenancy(
        migrator_engine, agency, await create_property(migrator_engine, agency), status="active"
    )
    await add_tenancy_tenant(migrator_engine, agency, current, user_id=tenant, is_lead=True)
    done = await _run(app_engine, agency, datetime(2020, 9, 1, 12, tzinfo=UTC))
    assert done.archived == 1
    assert await _row(
        migrator_engine,
        agency,
        "SELECT m.status FROM memberships m JOIN roles r ON r.id = m.role_id "
        "WHERE m.agency_id = :a AND m.user_id = :u AND r.key = 'tenant'",
        a=agency,
        u=tenant,
    ) == ("active",)
    rows = await audit_rows(migrator_engine, agency, "tenancy.archive")
    assert rows[-1]["metadata"] == {"removed_tenant_memberships": [], "by_job": True}
