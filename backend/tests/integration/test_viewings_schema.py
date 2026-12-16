import asyncio
from pathlib import Path
from uuid import UUID

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.factories import (
    create_agency,
    create_listing,
    create_property,
    create_user,
    create_viewing,
)
from tests.rls_helpers import assert_agency_isolated, assert_write_rejected, forced_rls_tables

pytestmark = pytest.mark.integration
BACKEND = Path(__file__).resolve().parents[2]
PREFERRED = '[{"date": "2027-01-10", "part": "morning"}]'


async def _world(engine: AsyncEngine) -> dict[str, UUID]:
    agency = await create_agency(engine)
    prop = await create_property(engine, agency)
    listing = await create_listing(engine, agency, prop, status="published")
    requester = await create_user(engine)
    viewing = await create_viewing(engine, agency, listing, requester)
    return {
        "agency": agency,
        "property": prop,
        "listing": listing,
        "requester": requester,
        "viewing": viewing,
    }


@pytest.fixture
async def two(migrator_engine: AsyncEngine) -> dict[str, dict[str, UUID]]:
    return {"a": await _world(migrator_engine), "b": await _world(migrator_engine)}


async def _scoped_exec(engine: AsyncEngine, agency: UUID, sql: str, **params: object) -> None:
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        await conn.execute(text(sql), params)


async def test_rls_enabled_and_forced(app_engine: AsyncEngine) -> None:
    assert await forced_rls_tables(app_engine, ["viewings"]) == {"viewings"}


async def test_rows_visible_only_in_own_agency(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    await assert_agency_isolated(
        app_engine, "viewings", owner=two["a"]["agency"], other=two["b"]["agency"]
    )


async def test_insert_with_other_agency_id_rejected(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a, b = two["a"], two["b"]
    await assert_write_rejected(
        app_engine,
        scope=a["agency"],
        sql=(
            "INSERT INTO viewings (agency_id, listing_id, property_id, requester_user_id, "
            "preferred_times) VALUES (:b, :l, :p, :u, CAST(:pt AS jsonb))"
        ),
        params={
            "b": b["agency"],
            "l": b["listing"],
            "p": b["property"],
            "u": a["requester"],
            "pt": PREFERRED,
        },
    )


async def test_runtime_role_cannot_delete(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    await assert_write_rejected(
        app_engine,
        scope=two["a"]["agency"],
        sql="DELETE FROM viewings WHERE id = :v",
        params={"v": two["a"]["viewing"]},
        expect="permission denied",
    )


async def test_composite_key_refuses_a_listing_of_another_agency(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a, b = two["a"], two["b"]
    with pytest.raises(IntegrityError, match="foreign key"):
        await _scoped_exec(
            migrator_engine,
            a["agency"],
            "INSERT INTO viewings (agency_id, listing_id, property_id, requester_user_id, "
            "preferred_times) VALUES (:a, :l, :p, :u, CAST(:pt AS jsonb))",
            a=a["agency"],
            l=b["listing"],
            p=b["property"],
            u=a["requester"],
            pt=PREFERRED,
        )


@pytest.mark.parametrize(
    ("change", "constraint"),
    [
        ("status = 'maybe'", "viewings_status_check"),
        ("status = 'scheduled'", "viewings_booked_fields"),
        (
            "status = 'attended', starts_at = now(), duration_minutes = 30, scheduled_by = "
            "requester_user_id, scheduled_at = now()",
            "viewings_outcome_fields",
        ),
        ("outcome_at = now()", "viewings_outcome_fields"),
        ("status = 'cancelled'", "viewings_cancel_fields"),
        ("cancel_reason = 'other'", "viewings_cancel_fields"),
        (
            "status = 'cancelled', cancelled_at = now(), cancel_reason = 'bored'",
            "viewings_cancel_reason_check",
        ),
        ("applicant_confirmed_at = now()", "viewings_confirm_fields"),
        ("duration_minutes = 20", "viewings_duration_minutes_check"),
        ("preferred_times = '[]'::jsonb", "viewings_preferred_count"),
        (
            "preferred_times = '[{}, {}, {}, {}]'::jsonb",
            "viewings_preferred_count",
        ),
        ("preferred_times = '{}'::jsonb", "viewings_preferred_count"),
        ("message = repeat('x', 1001)", "viewings_message_check"),
        ("staff_note = repeat('x', 1001)", "viewings_staff_note_check"),
        ("arrival_instructions = repeat('x', 501)", "viewings_arrival_instructions_check"),
    ],
)
async def test_check_constraints(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]], change: str, constraint: str
) -> None:
    a = two["a"]
    with pytest.raises(IntegrityError, match=constraint):
        await _scoped_exec(
            migrator_engine,
            a["agency"],
            f"UPDATE viewings SET {change} WHERE id = :v",  # noqa: S608 - test constants
            v=a["viewing"],
        )


async def test_a_complete_booking_outcome_and_cancellation_are_accepted(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    for status in ("scheduled", "attended", "no_show", "cancelled"):
        await create_viewing(
            migrator_engine,
            a["agency"],
            a["listing"],
            await create_user(migrator_engine),
            status=status,
        )
    await create_viewing(
        migrator_engine,
        a["agency"],
        a["listing"],
        await create_user(migrator_engine),
        status="scheduled",
        confirmed=True,
    )


async def test_one_open_viewing_per_listing_and_person(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    with pytest.raises(IntegrityError, match="viewings_one_open"):
        await create_viewing(
            migrator_engine, a["agency"], a["listing"], a["requester"], status="scheduled"
        )
    # Ended viewings do not count: the person may ask again.
    await _scoped_exec(
        migrator_engine,
        a["agency"],
        "UPDATE viewings SET status = 'cancelled', cancelled_at = now(), "
        "cancel_reason = 'applicant_cancelled' WHERE id = :v",
        v=a["viewing"],
    )
    await create_viewing(migrator_engine, a["agency"], a["listing"], a["requester"])
    await create_viewing(
        migrator_engine, a["agency"], a["listing"], a["requester"], status="attended"
    )


async def test_downgrade_removes_the_table_and_permissions_and_upgrade_restores_them(
    migrated_db: dict[str, str], migrator_engine: AsyncEngine
) -> None:
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "migrations"))
    cfg.set_main_option("sqlalchemy.url", migrated_db["migrator"])
    await asyncio.to_thread(command.downgrade, cfg, "0013")
    try:
        async with migrator_engine.connect() as conn:
            table = (await conn.execute(text("SELECT to_regclass('viewings')"))).scalar_one()
            perms = (
                await conn.execute(
                    text("SELECT count(*) FROM permissions WHERE key LIKE 'viewings.%'")
                )
            ).scalar_one()
        assert table is None and perms == 0
    finally:
        await asyncio.to_thread(command.upgrade, cfg, "head")
    async with migrator_engine.connect() as conn:
        ids = (
            await conn.execute(
                text("SELECT id, key FROM permissions WHERE key LIKE 'viewings.%' ORDER BY id")
            )
        ).all()
    assert [tuple(r) for r in ids] == [
        (24, "viewings.view"),
        (25, "viewings.manage"),
        (26, "viewings.request"),
    ]


async def test_wrong_scope_cannot_update(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    async with app_engine.begin() as conn:
        await conn.execute(
            text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(two["b"]["agency"])}
        )
        changed = (
            await conn.execute(
                text("UPDATE viewings SET message = NULL WHERE id = :v RETURNING id"),
                {"v": two["a"]["viewing"]},
            )
        ).all()
    assert changed == []
    with pytest.raises(DBAPIError):
        async with app_engine.begin() as conn:
            await conn.execute(
                text("SELECT set_config('app.agency_id', :a, true)"),
                {"a": str(two["a"]["agency"])},
            )
            await conn.execute(
                text("UPDATE viewings SET agency_id = :b WHERE id = :v"),
                {"b": two["b"]["agency"], "v": two["a"]["viewing"]},
            )
