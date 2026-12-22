from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.rent.daily import rent_agency
from tests.factories import (
    audit_rows,
    create_agency,
    create_deposit,
    create_evidence,
    create_property,
    create_rent_deduction,
    create_tenancy,
    create_user,
)
from tests.fakes import FakeDocumentStore

pytestmark = pytest.mark.integration
NOW = datetime(2040, 6, 1, 12, tzinfo=UTC)
LONG_AGO = datetime(2030, 1, 1, tzinfo=UTC)
ENDED = date(2030, 1, 1)


async def _one(engine: AsyncEngine, agency: UUID, sql: str, **params: Any) -> Any:
    async with engine.connect() as conn:
        await conn.execute(
            text("SELECT set_config('app.agency_id', :a, false)"), {"a": str(agency)}
        )
        return (await conn.execute(text(sql), params)).one()


async def _run(app_engine: AsyncEngine, agency: UUID, store: FakeDocumentStore | None) -> Any:
    """The rent family for this workspace only, at the moved clock."""
    async with app_engine.begin() as conn, AsyncSession(bind=conn) as db:
        return await rent_agency(db, agency, now=NOW, years=6, store=store)


async def _world(engine: AsyncEngine) -> dict[str, UUID]:
    agency = await create_agency(engine)
    staff = await create_user(engine)
    prop = await create_property(engine, agency)
    old = await create_tenancy(engine, agency, prop, status="ended", start_date=ENDED)
    other_prop = await create_property(engine, agency)
    live = await create_tenancy(engine, agency, other_prop, status="active")
    old_deposit = await create_deposit(
        engine,
        agency,
        old,
        staff,
        received_on=ENDED,
        reference="SCHEME-REF",
        note="Kept in the scheme",
        updated_at=LONG_AGO,
    )
    live_deposit = await create_deposit(engine, agency, live, staff, reference="KEEP")
    certificate = await create_evidence(
        engine,
        agency,
        prop,
        staff,
        subject_type="deposit",
        tenancy_id=old,
        deposit_id=old_deposit,
        content_type="application/pdf",
        created_at=LONG_AGO,
    )
    old_fee = await create_rent_deduction(engine, agency, prop, staff, created_at=LONG_AGO)
    recent_reversal = await create_rent_deduction(
        engine, agency, prop, staff, created_at=LONG_AGO, reversed_at=NOW - timedelta(days=30)
    )
    return {
        "agency": agency,
        "old_deposit": old_deposit,
        "live_deposit": live_deposit,
        "certificate": certificate,
        "old_fee": old_fee,
        "recent_reversal": recent_reversal,
    }


async def test_the_purge_blanks_old_deposits_deletes_their_files_and_blanks_deductions(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    w = await _world(migrator_engine)
    a = w["agency"]
    store = FakeDocumentStore()
    job = await _run(app_engine, a, store)
    assert (job.deposits_purged, job.deductions_purged) == (1, 1)
    assert f"evidence/{a}/deposit/{w['certificate']}" in store.deleted

    old = await _one(
        migrator_engine,
        a,
        "SELECT reference, note, purged_at IS NOT NULL, amount_pence, scheme_name "
        "FROM tenancy_deposits WHERE id = :d",
        d=w["old_deposit"],
    )
    assert tuple(old) == ("", "", True, 120000, "Deposit Protection")
    live = await _one(
        migrator_engine,
        a,
        "SELECT reference, purged_at IS NULL FROM tenancy_deposits WHERE id = :d",
        d=w["live_deposit"],
    )
    assert tuple(live) == ("KEEP", True)
    f = await _one(
        migrator_engine,
        a,
        "SELECT purged_at IS NOT NULL, display_filename FROM evidence_files WHERE id = :f",
        f=w["certificate"],
    )
    assert tuple(f) == (True, "")
    fee = await _one(
        migrator_engine,
        a,
        "SELECT description, purged_at IS NOT NULL, amount_pence FROM rent_deductions "
        "WHERE id = :d",
        d=w["old_fee"],
    )
    assert tuple(fee) == ("", True, 18500)
    kept = await _one(
        migrator_engine,
        a,
        "SELECT description <> '', purged_at IS NULL FROM rent_deductions WHERE id = :d",
        d=w["recent_reversal"],
    )
    assert tuple(kept) == (True, True)

    [deposit_row] = await audit_rows(migrator_engine, a, "rent.deposit_purge")
    assert deposit_row["metadata"] == {"deposits_purged": 1, "files_deleted": 1}
    [deduction_row] = await audit_rows(migrator_engine, a, "rent.deduction_purge")
    assert deduction_row["metadata"] == {"deductions_purged": 1}

    again = await _run(app_engine, a, store)  # idempotent
    assert (again.deposits_purged, again.deductions_purged) == (0, 0)


async def test_a_storage_failure_or_no_store_leaves_the_deposit_for_the_next_run(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    w = await _world(migrator_engine)
    a = w["agency"]
    assert (await _run(app_engine, a, None)).deposits_purged == 0
    failing = FakeDocumentStore()
    failing.delete_failures = 1
    assert (await _run(app_engine, a, failing)).deposits_purged == 0
    row = await _one(
        migrator_engine,
        a,
        "SELECT reference, purged_at IS NULL FROM tenancy_deposits WHERE id = :d",
        d=w["old_deposit"],
    )
    assert tuple(row) == ("SCHEME-REF", True)
    assert (await _run(app_engine, a, FakeDocumentStore())).deposits_purged == 1


async def test_a_recent_change_or_file_keeps_the_deposit(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    w = await _world(migrator_engine)
    a = w["agency"]
    async with migrator_engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(a)})
        await conn.execute(
            text("UPDATE tenancy_deposits SET updated_at = :t WHERE id = :d"),
            {"t": NOW - timedelta(days=10), "d": w["old_deposit"]},
        )
    assert (await _run(app_engine, a, FakeDocumentStore())).deposits_purged == 0
