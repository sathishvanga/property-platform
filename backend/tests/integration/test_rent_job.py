import asyncio
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.config import Settings
from app.core.db import set_db_scope
from app.people.erasure import erase_notice, rent_kept_until
from app.people.repository import KeptRent
from app.rent import daily
from app.rent.daily import run_rent
from app.rent.schedule import due_dates
from app.viewings.rules import london_today
from tests.factories import (
    add_tenancy_tenant,
    audit_rows,
    create_agency,
    create_membership,
    create_property,
    create_rent_account,
    create_rent_entry,
    create_tenancy,
    create_user,
)
from tests.integration.test_messages_erasure_retention import _one

pytestmark = pytest.mark.integration
NOW = datetime.now(UTC)
TODAY = london_today(NOW)
HORIZON = TODAY + timedelta(days=35)
LONG_AGO = NOW - timedelta(days=3 * 366)  # with years=2, anything older has expired


async def _people(engine: AsyncEngine) -> dict[str, Any]:
    agency = await create_agency(engine)
    tenant = await create_user(engine, sub=f"sub-{uuid4()}", full_name="Tess Tenant")
    await create_membership(engine, agency, tenant, "tenant")
    staff = await create_user(engine, sub=f"sub-{uuid4()}")
    await create_membership(engine, agency, staff, "agency_staff")
    return {"agency": agency, "tenant": tenant, "staff": staff}


async def _tracked(
    engine: AsyncEngine, p: dict[str, Any], *, status: str, start: date, first: date, **kw: Any
) -> UUID:
    prop = await create_property(engine, p["agency"])
    tenancy = await create_tenancy(engine, p["agency"], prop, status=status, start_date=start)
    await add_tenancy_tenant(engine, p["agency"], tenancy, user_id=p["tenant"], is_lead=True)
    await create_rent_account(engine, p["agency"], tenancy, p["staff"], first_due_on=first, **kw)
    return tenancy


async def _charges(engine: AsyncEngine, agency: UUID, tenancy: UUID) -> list[date]:
    rows = await _one(
        engine,
        agency,
        "SELECT effective_on FROM rent_entries WHERE tenancy_id = :t AND kind = 'charge' "
        "AND reversed_at IS NULL ORDER BY effective_on",
        t=tenancy,
    )
    return [r[0] for r in rows]


async def test_the_job_creates_due_charges_once_and_stops_at_the_end_date(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    p = await _people(migrator_engine)
    a = p["agency"]
    first = TODAY - timedelta(days=60)
    active = await _tracked(migrator_engine, p, status="active", start=first, first=first)
    # Ended in ten days' time (notice given): charges run up to the end date only.
    ending = await _tracked(migrator_engine, p, status="active", start=first, first=first)
    await _one(
        migrator_engine,
        a,
        "UPDATE tenancies SET status = 'ended', ended_on = :e, end_reason = 'other' "
        "WHERE id = :t RETURNING id",
        e=TODAY + timedelta(days=10),
        t=ending,
    )
    await run_rent(app_engine, years=6, now=NOW)
    expected = due_dates(first, "monthly", after=None, through=HORIZON)
    assert await _charges(migrator_engine, a, active) == expected
    assert await _charges(migrator_engine, a, ending) == [
        d for d in expected if d <= TODAY + timedelta(days=10)
    ]
    [row] = await audit_rows(migrator_engine, a, "rent.charges")
    assert row["metadata"]["tenancies"] == 2

    await run_rent(app_engine, years=6, now=NOW)  # idempotent
    assert await _charges(migrator_engine, a, active) == expected
    assert len(await audit_rows(migrator_engine, a, "rent.charges")) == 1


async def _chargeable(engine: AsyncEngine, agency: UUID, today: date) -> list[UUID]:
    async with AsyncSession(engine) as db, db.begin():
        await set_db_scope(db, agency_id=agency)
        return await daily._chargeable(db, today)


async def _charged_through(engine: AsyncEngine, agency: UUID, tenancy: UUID) -> date | None:
    [(through,)] = await _one(
        engine,
        agency,
        "SELECT charged_through FROM rent_accounts WHERE tenancy_id = :t",
        t=tenancy,
    )
    value: date | None = through
    return value


async def test_an_ended_tenancy_drops_out_once_charged_to_its_end(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    """The end date is rarely a due date: the account is charged through the end date itself,
    so the job stops picking (and locking) it every day."""
    p = await _people(migrator_engine)
    a = p["agency"]
    first = TODAY - timedelta(days=60)
    ended_on = first + timedelta(days=40)  # between two monthly due dates
    tenancy = await _tracked(migrator_engine, p, status="active", start=first, first=first)
    await _one(
        migrator_engine,
        a,
        "UPDATE tenancies SET status = 'ended', ended_on = :e, end_reason = 'other' "
        "WHERE id = :t RETURNING id",
        e=ended_on,
        t=tenancy,
    )
    assert tenancy in await _chargeable(app_engine, a, TODAY)
    await run_rent(app_engine, years=6, now=NOW)
    assert await _charges(migrator_engine, a, tenancy) == due_dates(
        first, "monthly", after=None, through=ended_on
    )
    assert await _charged_through(migrator_engine, a, tenancy) == ended_on
    assert tenancy not in await _chargeable(app_engine, a, TODAY)


async def test_an_end_after_the_horizon_is_charged_up_to_it_then_drops_out(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    p = await _people(migrator_engine)
    a = p["agency"]
    tenancy = await _tracked(migrator_engine, p, status="active", start=TODAY, first=TODAY)
    await run_rent(app_engine, years=6, now=NOW)
    assert await _charged_through(migrator_engine, a, tenancy) == HORIZON
    ended_on = TODAY + timedelta(days=75)  # notice given, ends after today's horizon
    await _one(
        migrator_engine,
        a,
        "UPDATE tenancies SET status = 'ended', ended_on = :e, end_reason = 'other' "
        "WHERE id = :t RETURNING id",
        e=ended_on,
        t=tenancy,
    )
    later = NOW + timedelta(days=50)
    assert tenancy in await _chargeable(app_engine, a, london_today(later))
    await run_rent(app_engine, years=6, now=later)
    assert await _charges(migrator_engine, a, tenancy) == due_dates(
        TODAY, "monthly", after=None, through=ended_on
    )
    assert await _charged_through(migrator_engine, a, tenancy) == ended_on
    assert tenancy not in await _chargeable(app_engine, a, london_today(later))


async def test_a_first_due_date_after_the_horizon_leaves_the_account_uncharged(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    """Nothing due yet: charged_through stays empty (it can never be before the first due
    date), and the agency does not fail."""
    p = await _people(migrator_engine)
    a = p["agency"]
    first = TODAY + timedelta(days=60)
    tenancy = await _tracked(migrator_engine, p, status="active", start=TODAY, first=first)
    await run_rent(app_engine, years=6, now=NOW)
    assert await _charges(migrator_engine, a, tenancy) == []
    assert await _charged_through(migrator_engine, a, tenancy) is None


async def test_a_charge_reversed_by_hand_is_not_created_again(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    p = await _people(migrator_engine)
    a = p["agency"]
    tenancy = await _tracked(migrator_engine, p, status="active", start=TODAY, first=TODAY)
    await run_rent(app_engine, years=6, now=NOW)
    await _one(
        migrator_engine,
        a,
        "UPDATE rent_entries SET reversed_at = now(), reversed_by = :s, "
        "reversal_reason = 'Rent holiday' WHERE tenancy_id = :t AND effective_on = :d "
        "RETURNING id",
        s=p["staff"],
        t=tenancy,
        d=TODAY,
    )
    await run_rent(app_engine, years=6, now=NOW)
    assert TODAY not in await _charges(migrator_engine, a, tenancy)


async def test_an_account_purged_meanwhile_gets_no_charges(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The candidate list is read before the locks: an account purged by then (frozen by its
    guard) is left alone instead of failing the agency."""
    p = await _people(migrator_engine)
    a = p["agency"]
    tenancy = await _tracked(migrator_engine, p, status="active", start=TODAY, first=TODAY)
    await _one(
        migrator_engine,
        a,
        "UPDATE rent_accounts SET purged_at = now() WHERE tenancy_id = :t RETURNING tenancy_id",
        t=tenancy,
    )

    async def stale(db: Any, today: date) -> list[UUID]:
        return [tenancy]

    monkeypatch.setattr(daily, "_chargeable", stale)
    # No exception: a guard violation would fail the agency and raise PurgeIncomplete.
    await run_rent(app_engine, years=6, now=NOW)
    assert await _charges(migrator_engine, a, tenancy) == []


async def test_the_purge_blanks_text_of_expired_accounts_and_keeps_amounts(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    p = await _people(migrator_engine)
    a = p["agency"]
    old = LONG_AGO.date()
    expired = await _tracked(
        migrator_engine, p, status="ended", start=old, first=old, charged_through=old
    )
    await create_rent_entry(
        migrator_engine, a, expired, None, kind="charge", effective_on=old, created_at=LONG_AGO
    )
    await create_rent_entry(
        migrator_engine,
        a,
        expired,
        p["staff"],
        reference="BACS 77",
        effective_on=old,
        created_at=LONG_AGO,
    )
    await create_rent_entry(
        migrator_engine,
        a,
        expired,
        p["staff"],
        kind="credit",
        note="Goodwill",
        effective_on=old,
        created_at=LONG_AGO,
        reversed_at=LONG_AGO,
    )
    # Reminders were paused with a note (spec 6b): the purge blanks the note too.
    await _one(
        migrator_engine,
        a,
        "UPDATE rent_accounts SET reminders_paused_at = :at, reminders_paused_by = :s, "
        "reminders_pause_note = 'Payment plan agreed' WHERE tenancy_id = :t RETURNING tenancy_id",
        at=LONG_AGO,
        s=p["staff"],
        t=expired,
    )
    # Same age, but a payment was reversed recently: kept.
    touched = await _tracked(
        migrator_engine, p, status="ended", start=old, first=old, charged_through=old
    )
    await create_rent_entry(
        migrator_engine,
        a,
        touched,
        p["staff"],
        effective_on=old,
        created_at=LONG_AGO,
        reversed_at=NOW - timedelta(days=5),
    )
    active = await _tracked(migrator_engine, p, status="active", start=old, first=old)

    result = await run_rent(app_engine, years=2, now=NOW)
    assert result.accounts_purged >= 1
    rows = await _one(
        migrator_engine,
        a,
        "SELECT kind, amount_pence, reference, note, reversal_reason, purged_at IS NOT NULL "
        "FROM rent_entries WHERE tenancy_id = :t ORDER BY kind",
        t=expired,
    )
    assert rows == [
        ("charge", 185000, "", "", "", True),
        ("credit", 185000, "", "", "", True),
        ("payment", 185000, "", "", "", True),
    ]
    purged = await _one(
        migrator_engine,
        a,
        "SELECT tenancy_id FROM rent_accounts WHERE purged_at IS NOT NULL AND tenancy_id IN "
        "(:e, :t, :a)",
        e=expired,
        t=touched,
        a=active,
    )
    assert purged == [(expired,)]
    assert await _one(
        migrator_engine,
        a,
        "SELECT reminders_pause_note, reminders_paused_at IS NOT NULL FROM rent_accounts "
        "WHERE tenancy_id = :t",
        t=expired,
    ) == [("", True)]
    [audit] = await audit_rows(migrator_engine, a, "rent.purge")
    assert audit["metadata"] == {"accounts_purged": 1, "entries_blanked": 3}
    await run_rent(app_engine, years=2, now=NOW)
    assert len(await audit_rows(migrator_engine, a, "rent.purge")) == 1


async def test_an_account_no_longer_expired_is_skipped_under_the_lock(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    p = await _people(migrator_engine)
    a = p["agency"]
    old = LONG_AGO.date()
    tenancy = await _tracked(
        migrator_engine, p, status="ended", start=old, first=old, charged_through=old
    )
    await create_rent_entry(migrator_engine, a, tenancy, p["staff"], effective_on=old)  # today

    async def stale(db: Any, cutoff: datetime) -> list[UUID]:
        return [tenancy]

    monkeypatch.setattr(daily, "_expired", stale)
    await run_rent(app_engine, years=2, now=NOW)
    assert await audit_rows(migrator_engine, a, "rent.purge") == []


async def test_an_entry_committed_while_the_purge_waits_keeps_the_account(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    """The purge waits on the rent account lock a write holds; the entry that write commits
    makes the account recent again, so nothing is blanked. Under READ COMMITTED (the app's
    level) only a statement started after the wait sees that entry."""
    p = await _people(migrator_engine)
    a = p["agency"]
    old = LONG_AGO.date()
    tenancy = await _tracked(
        migrator_engine, p, status="ended", start=old, first=old, charged_through=old
    )
    await create_rent_entry(
        migrator_engine, a, tenancy, p["staff"], effective_on=old, created_at=LONG_AGO
    )
    async with app_engine.connect() as conn:
        level = (await conn.execute(text("SHOW transaction_isolation"))).scalar_one()
        assert level == "read committed"
        await conn.execute(text("SELECT set_config('app.agency_id', :a, false)"), {"a": str(a)})
        await conn.execute(
            text("SELECT tenancy_id FROM rent_accounts WHERE tenancy_id = :t FOR UPDATE"),
            {"t": tenancy},
        )
        job = asyncio.create_task(run_rent(app_engine, years=2, now=NOW))
        await asyncio.sleep(0.5)
        assert not job.done()  # waiting for the account
        # The write holding the lock records an entry (created now: the account is recent).
        await conn.execute(
            text(
                "INSERT INTO rent_entries (agency_id, tenancy_id, kind, amount_pence, "
                "effective_on, note, request_key, created_by) "
                "VALUES (:a, :t, 'credit', 1000, :on, 'NEW NOTE', :key, :by)"
            ),
            {"a": a, "t": tenancy, "on": TODAY, "key": uuid4(), "by": p["staff"]},
        )
        await conn.commit()
    await job
    rows = await _one(
        migrator_engine,
        a,
        "SELECT kind, reference, note, purged_at IS NOT NULL FROM rent_entries "
        "WHERE tenancy_id = :t ORDER BY kind",
        t=tenancy,
    )
    assert rows == [("credit", "", "NEW NOTE", False), ("payment", "", "", False)]
    account = await _one(
        migrator_engine,
        a,
        "SELECT purged_at IS NULL FROM rent_accounts WHERE tenancy_id = :t",
        t=tenancy,
    )
    assert account == [(True,)]
    assert await audit_rows(migrator_engine, a, "rent.purge") == []


async def test_the_erase_notice_names_when_rent_references_go(
    migrator_engine: AsyncEngine, settings: Settings
) -> None:
    p = await _people(migrator_engine)
    a = p["agency"]
    tenancy = await _tracked(
        migrator_engine,
        p,
        status="ended",
        start=date(2026, 3, 1),
        first=date(2026, 3, 1),
        charged_through=date(2026, 3, 1),
    )
    await create_rent_entry(
        migrator_engine,
        a,
        tenancy,
        p["staff"],
        effective_on=date(2026, 3, 1),
        created_at=datetime(2026, 3, 2, 9, tzinfo=UTC),
    )
    async with migrator_engine.connect() as conn:
        async with AsyncSession(bind=conn) as db:
            await db.execute(text("SELECT set_config('app.agency_id', :a, false)"), {"a": str(a)})
            notice = await erase_notice(db, p["tenant"], settings)
    assert notice is not None
    assert (
        "Rent records of their tenancy are kept until 2 March 2032, then their references "
        "and notes are removed" in notice
    )


def test_rent_retention_dates(settings: Settings) -> None:
    def until(**kw: Any) -> date | None:
        values: dict[str, Any] = {
            "tenancy_status": "ended",
            "ended_on": date(2027, 5, 1),
            "last_entry_at": datetime(2027, 4, 1, tzinfo=UTC),
        }
        return rent_kept_until(KeptRent(**(values | kw)), settings)

    assert until() == date(2033, 5, 1)  # the end comes after the last entry
    assert until(last_entry_at=datetime(2027, 8, 1, tzinfo=UTC)) == date(2033, 8, 1)
    assert until(last_entry_at=None) == date(2033, 5, 1)
    assert until(tenancy_status="active", ended_on=None) is None
    assert until(ended_on=date(2028, 2, 29), last_entry_at=None) == date(2034, 2, 28)


async def test_the_job_and_a_manual_reversal_at_once_create_no_duplicate(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    """The job waits on the rent account lock a write holds, then re-reads the account."""
    p = await _people(migrator_engine)
    a = p["agency"]
    tenancy = await _tracked(migrator_engine, p, status="active", start=TODAY, first=TODAY)
    async with app_engine.connect() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, false)"), {"a": str(a)})
        await conn.execute(
            text("SELECT tenancy_id FROM rent_accounts WHERE tenancy_id = :t FOR UPDATE"),
            {"t": tenancy},
        )
        job = asyncio.create_task(run_rent(app_engine, years=6, now=NOW))
        await asyncio.sleep(0.3)
        assert not job.done()  # waiting for the account
        await conn.execute(
            text("UPDATE rent_accounts SET charged_through = :d WHERE tenancy_id = :t"),
            {"d": HORIZON, "t": tenancy},
        )
        await conn.commit()
    await job
    assert await _charges(migrator_engine, a, tenancy) == []  # re-read: nothing was due
