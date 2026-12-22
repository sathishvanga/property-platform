from datetime import UTC, date, datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.move_out.reminders import remind_agency
from tests.factories import (
    add_tenancy_tenant,
    create_agency,
    create_landlord_link,
    create_membership,
    create_property,
    create_self_managed_workspace,
    create_tenancy,
    create_user,
    link_renewal,
)

pytestmark = pytest.mark.integration
NOW = datetime(2027, 3, 1, 12, tzinfo=UTC)
TODAY = date(2027, 3, 1)


async def _count(engine: AsyncEngine, agency: UUID, sql: str, **params: object) -> int:
    async with engine.connect() as conn:
        await conn.execute(
            text("SELECT set_config('app.agency_id', :a, false)"), {"a": str(agency)}
        )
        return int((await conn.execute(text(sql), params)).scalar_one())


async def _world(engine: AsyncEngine, end_date: date) -> dict[str, UUID]:
    agency = await create_agency(engine)
    admin = await create_user(engine)
    await create_membership(engine, agency, admin, "agency_admin")
    landlord = await create_user(engine)
    await create_membership(engine, agency, landlord, "landlord")
    tenant = await create_user(engine)
    await create_membership(engine, agency, tenant, "tenant")
    prop = await create_property(engine, agency)
    await create_landlord_link(engine, agency, prop, landlord)
    tenancy = await create_tenancy(
        engine,
        agency,
        prop,
        status="active",
        start_date=end_date - timedelta(days=364),
        end_date=end_date,
    )
    await add_tenancy_tenant(engine, agency, tenancy, user_id=tenant, is_lead=True)
    return {
        "agency": agency,
        "tenancy": tenancy,
        "tenant": tenant,
        "landlord": landlord,
        "admin": admin,
    }


async def _remind(app_engine: AsyncEngine, agency: UUID, now: datetime = NOW):  # type: ignore[no-untyped-def]
    async with AsyncSession(app_engine) as db, db.begin():
        return await remind_agency(db, agency, now=now)


async def test_a_reminder_inside_the_window_reaches_everyone_once(
    migrator_engine: AsyncEngine, app_engine: AsyncEngine
) -> None:
    w = await _world(migrator_engine, TODAY + timedelta(days=60))
    first = await _remind(app_engine, w["agency"])
    assert first.sent == 1 and len(first.pending) == 3  # admin, landlord, tenant
    assert (
        await _count(
            migrator_engine,
            w["agency"],
            "SELECT count(*) FROM notifications WHERE type = 'tenancy.renewal_due_tenant' "
            "AND target_id = :t",
            t=w["tenancy"],
        )
        == 1
    )
    assert (
        await _count(
            migrator_engine,
            w["agency"],
            "SELECT count(*) FROM notifications WHERE type = 'tenancy.renewal_due' "
            "AND target_id = :t",
            t=w["tenancy"],
        )
        == 2
    )
    again = await _remind(app_engine, w["agency"])
    assert again.sent == 0 and again.pending == []


@pytest.mark.parametrize("days", [61, -1])
async def test_no_reminder_outside_the_window(
    migrator_engine: AsyncEngine, app_engine: AsyncEngine, days: int
) -> None:
    w = await _world(migrator_engine, TODAY + timedelta(days=days))
    assert (await _remind(app_engine, w["agency"])).sent == 0


async def test_a_decision_or_the_off_switch_stops_the_reminder(
    migrator_engine: AsyncEngine, app_engine: AsyncEngine
) -> None:
    w = await _world(migrator_engine, TODAY + timedelta(days=30))
    async with migrator_engine.begin() as conn:
        await conn.execute(
            text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(w["agency"])}
        )
        await conn.execute(
            text(
                "UPDATE tenancies SET ended_on = end_date, end_reason = 'notice_given' "
                "WHERE id = :t"
            ),
            {"t": w["tenancy"]},
        )
    assert (await _remind(app_engine, w["agency"])).sent == 0

    other = await _world(migrator_engine, TODAY + timedelta(days=30))
    async with migrator_engine.begin() as conn:
        await conn.execute(
            text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(other["agency"])}
        )
        await conn.execute(
            text(
                "INSERT INTO renewal_settings (agency_id, enabled, lead_days, updated_by) "
                "VALUES (:a, false, 60, :u)"
            ),
            {"a": other["agency"], "u": other["admin"]},
        )
    assert (await _remind(app_engine, other["agency"])).sent == 0


async def _settings(engine: AsyncEngine, w: dict[str, UUID], lead_days: int) -> None:
    async with engine.begin() as conn:
        await conn.execute(
            text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(w["agency"])}
        )
        await conn.execute(
            text(
                "INSERT INTO renewal_settings (agency_id, enabled, lead_days, updated_by) "
                "VALUES (:a, true, :d, :u)"
            ),
            {"a": w["agency"], "d": lead_days, "u": w["admin"]},
        )


@pytest.mark.parametrize(("lead", "days", "sent"), [(14, 14, 1), (14, 15, 0), (60, 0, 1)])
async def test_the_window_edges_follow_the_lead_time(
    migrator_engine: AsyncEngine, app_engine: AsyncEngine, lead: int, days: int, sent: int
) -> None:
    w = await _world(migrator_engine, TODAY + timedelta(days=days))
    if lead != 60:
        await _settings(migrator_engine, w, lead)
    assert (await _remind(app_engine, w["agency"])).sent == sent


async def test_a_missed_run_still_sends_before_the_end_date(
    migrator_engine: AsyncEngine, app_engine: AsyncEngine
) -> None:
    """The job did not run on the first day of the window: a later run still reminds."""
    w = await _world(migrator_engine, TODAY + timedelta(days=5))
    assert (await _remind(app_engine, w["agency"])).sent == 1
    # The day after the end date: never.
    late = await _world(migrator_engine, TODAY - timedelta(days=1))
    assert (await _remind(app_engine, late["agency"])).sent == 0


async def test_an_open_renewal_stops_the_reminder_and_a_cancelled_one_does_not(
    migrator_engine: AsyncEngine, app_engine: AsyncEngine
) -> None:
    w = await _world(migrator_engine, TODAY + timedelta(days=30))
    async with migrator_engine.connect() as conn:
        await conn.execute(
            text("SELECT set_config('app.agency_id', :a, false)"), {"a": str(w["agency"])}
        )
        prop = (
            await conn.execute(
                text("SELECT property_id FROM tenancies WHERE id = :t"), {"t": w["tenancy"]}
            )
        ).scalar_one()
    draft = await create_tenancy(
        migrator_engine, w["agency"], prop, start_date=TODAY + timedelta(days=31)
    )
    await link_renewal(migrator_engine, w["agency"], draft, w["tenancy"])
    assert (await _remind(app_engine, w["agency"])).sent == 0
    async with migrator_engine.begin() as conn:
        await conn.execute(
            text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(w["agency"])}
        )
        await conn.execute(
            text(
                "UPDATE tenancies SET status = 'cancelled', cancelled_at = now(), "
                "cancelled_by = :u WHERE id = :t"
            ),
            {"t": draft, "u": w["admin"]},
        )
    assert (await _remind(app_engine, w["agency"])).sent == 1


async def test_a_self_managed_workspace_reminds_the_owner_and_the_tenants(
    migrator_engine: AsyncEngine, app_engine: AsyncEngine
) -> None:
    owner = await create_user(migrator_engine)
    workspace, _ = await create_self_managed_workspace(migrator_engine, owner)
    tenant = await create_user(migrator_engine)
    await create_membership(migrator_engine, workspace, tenant, "tenant")
    prop = await create_property(migrator_engine, workspace)
    tenancy = await create_tenancy(
        migrator_engine,
        workspace,
        prop,
        status="active",
        start_date=TODAY - timedelta(days=300),
        end_date=TODAY + timedelta(days=20),
    )
    await add_tenancy_tenant(migrator_engine, workspace, tenancy, user_id=tenant, is_lead=True)
    done = await _remind(app_engine, workspace)
    assert done.sent == 1
    assert sorted((p.user_id, p.type) for p in done.pending) == sorted(
        [(owner, "tenancy.renewal_due"), (tenant, "tenancy.renewal_due_tenant")]
    )
