import json
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.config import Settings
from app.inspections import retention
from app.inspections.retention import purge_inspections
from app.people.erasure import erase_notice, inspection_kept_until
from app.people.repository import KeptInspection
from tests.factories import (
    add_tenancy_tenant,
    audit_rows,
    create_agency,
    create_evidence,
    create_follow_up,
    create_inspection,
    create_inspection_report,
    create_inspection_update,
    create_membership,
    create_property,
    create_tenancy,
    create_user,
    observation,
    room,
)
from tests.fakes import FakeDocumentStore
from tests.integration.test_messages_erasure_retention import _one

pytestmark = pytest.mark.integration
NOW = datetime(2033, 6, 1, 12, tzinfo=UTC)
LONG_AGO = datetime(2026, 1, 10, 9, tzinfo=UTC)


async def _people(engine: AsyncEngine) -> dict[str, Any]:
    agency = await create_agency(engine)
    prop = await create_property(engine, agency)
    tenant = await create_user(engine, sub=f"sub-{uuid4()}", full_name="Tess Tenant")
    await create_membership(engine, agency, tenant, "tenant")
    staff = await create_user(engine, sub=f"sub-{uuid4()}")
    await create_membership(engine, agency, staff, "agency_staff")
    return {"agency": agency, "property": prop, "tenant": tenant, "staff": staff}


async def _photo(
    engine: AsyncEngine, p: dict[str, Any], store: FakeDocumentStore, **kw: Any
) -> UUID:
    file_id = await create_evidence(
        engine, p["agency"], p["property"], p["staff"], subject_type="inspection", **kw
    )
    for suffix in ("", ".thumb"):
        store.objects[f"evidence/{p['agency']}/inspection/{file_id}{suffix}"] = b"x"
    return file_id


def _stored(store: FakeDocumentStore, p: dict[str, Any], file_id: UUID) -> bool:
    return f"evidence/{p['agency']}/inspection/{file_id}" in store.objects


async def _draft(engine: AsyncEngine, agency: UUID, inspection: UUID, file_ids: list[UUID]) -> None:
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        await conn.execute(
            text(
                "INSERT INTO inspection_drafts (agency_id, inspection_id, attendees, summary, "
                "tenant_present, content, file_ids, updated_by) SELECT :a, :i, 'Sam', 'Tidy', "
                "'yes', CAST(:c AS jsonb), CAST(:f AS uuid[]), created_by FROM inspections "
                "WHERE id = :i"
            ),
            {
                "a": agency,
                "i": inspection,
                "c": json.dumps({"rooms": [room(photo_ids=file_ids)], "meters": []}),
                "f": [str(f) for f in file_ids],
            },
        )


async def test_the_purge_blanks_expired_inspections_and_keeps_the_rest(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    p = await _people(migrator_engine)
    a, prop, staff = p["agency"], p["property"], p["staff"]
    store = FakeDocumentStore()
    ended = await create_tenancy(
        migrator_engine, a, prop, status="ended", start_date=date(2026, 1, 1)
    )
    other = await create_property(migrator_engine, a)
    running = await create_tenancy(
        migrator_engine, a, other, status="active", start_date=date(2026, 1, 1)
    )

    async def inspection(**kw: Any) -> UUID:
        values: dict[str, Any] = {"status": "completed", "last_activity_at": LONG_AGO}
        return await create_inspection(
            migrator_engine, a, kw.pop("prop", prop), staff, **(values | kw)
        )

    old = await inspection(tenancy_id=ended, notice_message="Key under the mat")
    flagged = uuid4()
    photo = await _photo(migrator_engine, p, store, inspection_id=old)
    report = await create_inspection_report(
        migrator_engine,
        a,
        old,
        staff,
        rooms=[room(observations=[observation("Damp", follow_up=True, observation_id=flagged)])],
        file_ids=[photo],
        shared=True,
    )
    await _draft(migrator_engine, a, old, [photo])
    await create_inspection_update(migrator_engine, a, old, p["tenant"], body="Fine by me")
    follow_up = await create_follow_up(migrator_engine, a, old, report, flagged, done_by=staff)
    await _exec_sql(
        migrator_engine,
        a,
        "INSERT INTO inspection_acknowledgements (agency_id, report_id, user_id) "
        "VALUES (:a, :r, :u)",
        r=report,
        u=p["tenant"],
    )
    on_running = await inspection(prop=other, tenancy_id=running)
    still_scheduled = await inspection(status="scheduled", planned_on=date(2026, 1, 9))
    property_level = await inspection(status="cancelled", closed_reason="Owner away")
    recent = await inspection(tenancy_id=ended, last_activity_at=NOW - timedelta(days=30))

    result = await purge_inspections(app_engine, store, years=6, now=NOW)
    assert result.inspections >= 2  # other agencies in the shared database may add more
    rows = await _one(
        migrator_engine,
        a,
        "SELECT id, purged_at IS NOT NULL, status, notice_message, closed_reason, reference_no "
        "FROM inspections WHERE agency_id = :a",
        a=a,
    )
    state = {r[0]: r[1:] for r in rows}
    assert {i: s[0] for i, s in state.items()} == {
        old: True,
        on_running: False,
        still_scheduled: False,
        property_level: True,
        recent: False,
    }
    assert state[old][1:4] == ("completed", "", "")  # status and reference kept, text blanked
    assert state[property_level][1:4] == ("cancelled", "", "")
    versions = await _one(
        migrator_engine,
        a,
        "SELECT version_no, observations_total, attendees, summary, content, file_ids, "
        "shared_with_tenants_at IS NOT NULL, purged_at IS NOT NULL FROM inspection_reports "
        "WHERE inspection_id = :i",
        i=old,
    )
    assert versions == [(1, 1, "", "", {"rooms": [], "meters": []}, [], True, True)]
    draft = await _one(
        migrator_engine,
        a,
        "SELECT attendees, summary, content, file_ids, purged_at IS NOT NULL "
        "FROM inspection_drafts WHERE inspection_id = :i",
        i=old,
    )
    assert draft == [("", "", {"rooms": [], "meters": []}, [], True)]
    bodies = await _one(
        migrator_engine,
        a,
        "SELECT body, blanked_at IS NOT NULL FROM inspection_updates WHERE inspection_id = :i",
        i=old,
    )
    assert bodies and all(b == ("", True) for b in bodies)
    done = await _one(
        migrator_engine,
        a,
        "SELECT status, done_note, done_at IS NOT NULL, purged_at IS NOT NULL "
        "FROM inspection_follow_ups WHERE id = :f",
        f=follow_up,
    )
    assert done == [("done", "", True, True)]
    acks = await _one(
        migrator_engine,
        a,
        "SELECT count(*) FROM inspection_acknowledgements WHERE report_id = :r",
        r=report,
    )
    assert acks == [(1,)]
    assert not _stored(store, p, photo)
    files = await _one(
        migrator_engine,
        a,
        "SELECT purged_at IS NOT NULL, display_filename FROM evidence_files WHERE id = :f",
        f=photo,
    )
    assert files == [(True, "")]
    audits = await audit_rows(migrator_engine, a, "inspection.purge")
    assert audits[0]["target_type"] is None
    assert audits[0]["metadata"] == {
        "inspections_purged": 2,
        "versions_blanked": 1,
        "updates_blanked": 3,
        "files_deleted": 1,
        "unused_files_deleted": 0,
    }
    # Idempotent: nothing more to do.
    await purge_inspections(app_engine, store, years=6, now=NOW)
    assert len(await audit_rows(migrator_engine, a, "inspection.purge")) == 1
    assert (
        await _one(
            migrator_engine,
            a,
            "SELECT count(*) FROM inspections WHERE purged_at IS NOT NULL AND agency_id = :a",
            a=a,
        )
    ) == [(2,)]


async def _exec_sql(engine: AsyncEngine, agency: UUID, sql: str, **params: Any) -> None:
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        await conn.execute(text(sql), {"a": agency} | params)


async def test_a_storage_failure_skips_the_inspection_until_the_next_run(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    p = await _people(migrator_engine)
    a = p["agency"]
    inspection = await create_inspection(
        migrator_engine,
        a,
        p["property"],
        p["staff"],
        status="cancelled",
        closed_reason="Away",
        last_activity_at=LONG_AGO,
    )
    await _photo(migrator_engine, p, FakeDocumentStore(), inspection_id=inspection)
    await purge_inspections(app_engine, None, years=6, now=NOW)
    rows = await _one(
        migrator_engine,
        a,
        "SELECT purged_at IS NULL, closed_reason FROM inspections WHERE id = :i",
        i=inspection,
    )
    assert rows == [(True, "Away")]


async def test_an_inspection_purged_meanwhile_is_skipped_under_the_lock(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The candidate list is read before the lock: the row is re-read locked, and a purged
    row (frozen by its guard) is left alone instead of failing the agency."""
    p = await _people(migrator_engine)
    a = p["agency"]
    inspection = await create_inspection(
        migrator_engine, a, p["property"], p["staff"], status="missed", last_activity_at=LONG_AGO
    )
    await _exec_sql(
        migrator_engine,
        a,
        "UPDATE inspections SET purged_at = now() WHERE id = :i",
        i=inspection,
    )

    async def stale(db: Any, cutoff: datetime) -> list[UUID]:
        return [inspection]

    monkeypatch.setattr(retention, "_expired", stale)
    # No exception: a guard violation would fail the agency and raise PurgeIncomplete.
    await purge_inspections(app_engine, FakeDocumentStore(), years=6, now=NOW)
    assert await audit_rows(migrator_engine, a, "inspection.purge") == []


async def test_an_inspection_no_longer_expired_is_skipped_under_the_lock(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Between the candidate list and the lock a visit can be reopened or touched: the lock
    query checks the expiry rule again."""
    p = await _people(migrator_engine)
    a = p["agency"]
    reopened = await create_inspection(
        migrator_engine, a, p["property"], p["staff"], status="scheduled", last_activity_at=LONG_AGO
    )
    touched = await create_inspection(
        migrator_engine,
        a,
        p["property"],
        p["staff"],
        status="completed",
        last_activity_at=NOW - timedelta(days=1),
    )

    async def stale(db: Any, cutoff: datetime) -> list[UUID]:
        return sorted([reopened, touched])

    monkeypatch.setattr(retention, "_expired", stale)
    await purge_inspections(app_engine, FakeDocumentStore(), years=6, now=NOW)
    rows = await _one(
        migrator_engine,
        a,
        "SELECT purged_at IS NULL FROM inspections WHERE id IN (:r, :t)",
        r=reopened,
        t=touched,
    )
    assert rows == [(True,), (True,)]
    assert await audit_rows(migrator_engine, a, "inspection.purge") == []


async def test_unused_files_go_after_seven_days_and_used_ones_stay(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    p = await _people(migrator_engine)
    a = p["agency"]
    store = FakeDocumentStore()
    inspection = await create_inspection(migrator_engine, a, p["property"], p["staff"])
    week_ago = NOW - timedelta(days=8)
    in_draft = await _photo(
        migrator_engine, p, store, inspection_id=inspection, created_at=week_ago
    )
    in_report = await _photo(
        migrator_engine, p, store, inspection_id=inspection, created_at=week_ago
    )
    removed = await _photo(migrator_engine, p, store, inspection_id=inspection, created_at=week_ago)
    fresh = await _photo(
        migrator_engine, p, store, inspection_id=inspection, created_at=NOW - timedelta(days=2)
    )
    await _draft(migrator_engine, a, inspection, [in_draft])
    await create_inspection_report(migrator_engine, a, inspection, p["staff"], file_ids=[in_report])

    # While a draft save holds the inspection row the files are left for the next run.
    async with migrator_engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(a)})
        await conn.execute(
            text("SELECT id FROM inspections WHERE id = :i FOR UPDATE"), {"i": inspection}
        )
        await purge_inspections(app_engine, store, years=6, now=NOW)
    assert _stored(store, p, removed)

    assert (await purge_inspections(app_engine, store, years=6, now=NOW)).unused_files >= 1
    assert [_stored(store, p, f) for f in (in_draft, in_report, removed, fresh)] == [
        True,
        True,
        False,
        True,
    ]
    audits = await audit_rows(migrator_engine, a, "inspection.purge")
    assert audits[0]["metadata"]["unused_files_deleted"] == 1
    await purge_inspections(app_engine, store, years=6, now=NOW)
    assert len(await audit_rows(migrator_engine, a, "inspection.purge")) == 1  # nothing more


async def test_the_erase_notice_names_when_inspection_replies_go(
    migrator_engine: AsyncEngine, settings: Settings
) -> None:
    p = await _people(migrator_engine)
    a = p["agency"]
    tenancy = await create_tenancy(
        migrator_engine, a, p["property"], status="ended", start_date=date(2026, 3, 1)
    )
    await add_tenancy_tenant(migrator_engine, a, tenancy, user_id=p["tenant"], is_lead=True)
    inspection = await create_inspection(
        migrator_engine,
        a,
        p["property"],
        p["staff"],
        tenancy_id=tenancy,
        status="completed",
        last_activity_at=datetime(2026, 2, 1, tzinfo=UTC),
    )
    await create_inspection_update(
        migrator_engine, a, inspection, p["tenant"], kind="response", response="suits", body=""
    )
    async with migrator_engine.connect() as conn:
        async with AsyncSession(bind=conn) as db:
            await db.execute(text("SELECT set_config('app.agency_id', :a, false)"), {"a": str(a)})
            ended_on = (
                await db.execute(
                    text("SELECT ended_on FROM tenancies WHERE id = :t"), {"t": tenancy}
                )
            ).scalar_one()
            notice = await erase_notice(db, p["tenant"], settings)
    expected = max(ended_on, date(2026, 2, 1))
    day = date(expected.year + 6, expected.month, expected.day)
    assert notice is not None
    assert (
        f"Inspection replies and comments they wrote are kept until {day.day} {day:%B %Y}" in notice
    )


def test_inspection_retention_dates(settings: Settings) -> None:
    def until(**kw: Any) -> date | None:
        values: dict[str, Any] = {
            "tenancy_status": "ended",
            "ended_on": date(2027, 5, 1),
            "status": "completed",
            "last_activity_at": datetime(2027, 4, 1, tzinfo=UTC),
        }
        return inspection_kept_until(KeptInspection(**(values | kw)), settings)

    assert until() == date(2033, 5, 1)
    assert until(last_activity_at=datetime(2027, 9, 1, tzinfo=UTC)) == date(2033, 9, 1)
    assert until(tenancy_status="active", ended_on=None) is None
    assert until(status="scheduled") is None
    assert until(tenancy_status=None, ended_on=None) == date(2033, 4, 1)
