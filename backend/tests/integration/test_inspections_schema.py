import asyncio
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.factories import (
    add_tenancy_tenant,
    create_agency,
    create_evidence,
    create_follow_up,
    create_inspection,
    create_inspection_plan,
    create_inspection_report,
    create_inspection_update,
    create_issue,
    create_property,
    create_tenancy,
    create_user,
    observation,
    room,
)
from tests.rls_helpers import assert_agency_isolated, assert_write_rejected, forced_rls_tables

pytestmark = pytest.mark.integration
BACKEND = Path(__file__).resolve().parents[2]
TABLES = [
    "inspection_plans",
    "inspections",
    "inspection_drafts",
    "inspection_reports",
    "inspection_acknowledgements",
    "inspection_follow_ups",
    "inspection_updates",
    "inspection_summary_runs",
]


async def _exec(engine: AsyncEngine, agency: UUID, sql: str, **params: object) -> None:
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        await conn.execute(text(sql), params)


async def _world(engine: AsyncEngine) -> dict[str, UUID]:
    """An agency with a property on a plan, an active tenancy with a tenant, a completed
    routine inspection with a shared report (one flagged observation), its follow-up, an
    acknowledgement, a draft, a comment, a summary run, a scheduled check-in, an issue, and an
    inspection photo."""
    agency = await create_agency(engine)
    prop = await create_property(engine, agency)
    staff = await create_user(engine)
    await create_inspection_plan(engine, agency, prop, staff)
    tenancy = await create_tenancy(engine, agency, prop, status="active")
    tenant = await create_user(engine)
    await add_tenancy_tenant(engine, agency, tenancy, user_id=tenant, is_lead=True)
    done = await create_inspection(
        engine, agency, prop, staff, tenancy_id=tenancy, status="completed"
    )
    obs = uuid4()
    report = await create_inspection_report(
        engine,
        agency,
        done,
        staff,
        rooms=[room(observations=[observation(follow_up=True, observation_id=obs)])],
        shared=True,
    )
    follow_up = await create_follow_up(engine, agency, done, report, obs)
    comment = await create_inspection_update(engine, agency, done, tenant)
    check_in = await create_inspection(
        engine,
        agency,
        prop,
        staff,
        tenancy_id=tenancy,
        purpose="check_in",
        notice_message="Please leave the keys out",
    )
    issue = await create_issue(engine, agency, prop, staff)
    photo = await create_evidence(
        engine, agency, prop, staff, subject_type="inspection", inspection_id=done
    )
    staged = await create_evidence(engine, agency, prop, staff, subject_type="inspection")
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        await conn.execute(
            text(
                "INSERT INTO inspection_acknowledgements (agency_id, report_id, user_id) "
                "VALUES (:a, :r, :u)"
            ),
            {"a": agency, "r": report, "u": tenant},
        )
        await conn.execute(
            text(
                "INSERT INTO inspection_drafts (agency_id, inspection_id, updated_by) "
                "VALUES (:a, :i, :u)"
            ),
            {"a": agency, "i": done, "u": staff},
        )
        await conn.execute(
            text(
                "INSERT INTO inspection_summary_runs (agency_id, period, recipients) "
                "VALUES (:a, date_trunc('month', now())::date, 2)"
            ),
            {"a": agency},
        )
    return {
        "agency": agency,
        "property": prop,
        "staff": staff,
        "tenancy": tenancy,
        "tenant": tenant,
        "done": done,
        "report": report,
        "follow_up": follow_up,
        "comment": comment,
        "check_in": check_in,
        "issue": issue,
        "photo": photo,
        "staged": staged,
    }


@pytest.fixture
async def two(migrator_engine: AsyncEngine) -> dict[str, dict[str, UUID]]:
    return {"a": await _world(migrator_engine), "b": await _world(migrator_engine)}


def _params(w: dict[str, UUID], b: dict[str, UUID] | None = None) -> dict[str, object]:
    params: dict[str, object] = {
        "a": w["agency"],
        "p": w["property"],
        "t": w["tenancy"],
        "u": w["tenant"],
        "s": w["staff"],
        "i": w["done"],
        "ci": w["check_in"],
        "r": w["report"],
        "fu": w["follow_up"],
        "c": w["comment"],
        "iss": w["issue"],
        "f": w["photo"],
        "sf": w["staged"],
    }
    if b is not None:
        params.update(
            bp=b["property"],
            bt=b["tenancy"],
            bi=b["done"],
            br=b["report"],
            bfu=b["follow_up"],
            biss=b["issue"],
        )
    return params


async def test_rls_enabled_and_forced_on_every_new_table(app_engine: AsyncEngine) -> None:
    assert await forced_rls_tables(app_engine, TABLES) == set(TABLES)


@pytest.mark.parametrize("table", TABLES)
async def test_rows_visible_only_in_own_agency(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]], table: str
) -> None:
    await assert_agency_isolated(
        app_engine, table, owner=two["a"]["agency"], other=two["b"]["agency"]
    )


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO inspection_updates (agency_id, inspection_id, author_user_id, kind, "
        "visibility, body) VALUES (:ba, :bi, :u, 'comment', 'everyone', 'Hi')",
        "INSERT INTO inspection_summary_runs (agency_id, period, recipients) "
        "VALUES (:ba, DATE '2027-01-01', 1)",
        "INSERT INTO inspection_acknowledgements (agency_id, report_id, user_id) "
        "VALUES (:ba, :br, :u)",
    ],
)
async def test_insert_with_other_agency_id_rejected(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]], sql: str
) -> None:
    a, b = two["a"], two["b"]
    await assert_write_rejected(
        app_engine,
        scope=a["agency"],
        sql=sql,
        params={"ba": b["agency"], "bi": b["done"], "br": b["report"], "u": a["tenant"]},
    )


@pytest.mark.parametrize(
    ("sql", "constraint"),
    [
        (
            "INSERT INTO inspection_plans (agency_id, property_id, updated_by) "
            "VALUES (:a, :bp, :s)",
            "inspection_plans_agency_id_property_id_fkey",
        ),
        (
            "INSERT INTO inspections (agency_id, reference_no, property_id, purpose, status, "
            "planned_on, last_activity_at, created_by) VALUES (:a, 900, :bp, 'routine', "
            "'scheduled', current_date, now(), :s)",
            "inspections_agency_id_property_id_fkey",
        ),
        (
            "INSERT INTO inspections (agency_id, reference_no, property_id, tenancy_id, purpose, "
            "status, planned_on, last_activity_at, created_by) VALUES (:a, 901, :p, :bt, "
            "'routine', 'scheduled', current_date, now(), :s)",
            "inspections_agency_id_tenancy_id_fkey",
        ),
        (
            "INSERT INTO inspection_drafts (agency_id, inspection_id, updated_by) "
            "VALUES (:a, :bi, :s)",
            "inspection_drafts_agency_id_inspection_id_fkey",
        ),
        (
            "INSERT INTO inspection_reports (agency_id, inspection_id, version_no, conducted_on, "
            "tenant_present, content, observations_total, observations_new, published_by, "
            "change_note) VALUES (:a, :bi, 7, current_date, 'yes', '{}', 0, 0, :s, 'Why')",
            "inspection_reports_agency_id_inspection_id_fkey",
        ),
        (
            "INSERT INTO inspection_acknowledgements (agency_id, report_id, user_id) "
            "VALUES (:a, :br, :s)",
            "inspection_acknowledgements_agency_id_report_id_fkey",
        ),
        (
            "INSERT INTO inspection_follow_ups (agency_id, inspection_id, report_id, "
            "observation_id) VALUES (:a, :i, :br, gen_random_uuid())",
            "inspection_follow_ups_agency_id_report_id_fkey",
        ),
        (
            "UPDATE inspection_follow_ups SET issue_id = :biss WHERE id = :fu",
            "inspection_follow_ups_agency_id_issue_id_fkey",
        ),
        (
            "INSERT INTO inspection_updates (agency_id, inspection_id, author_user_id, kind, "
            "visibility, follow_up_id) VALUES (:a, :i, :s, 'follow_up_done', 'landlords', :bfu)",
            "inspection_updates_agency_id_follow_up_id_fkey",
        ),
        (
            "INSERT INTO inspection_updates (agency_id, inspection_id, author_user_id, kind, "
            "visibility, follow_up_id, issue_id) VALUES (:a, :i, :s, 'issue_created', "
            "'landlords', :fu, :biss)",
            "inspection_updates_agency_id_issue_id_fkey",
        ),
        (
            "UPDATE evidence_files SET inspection_id = :bi WHERE id = :sf",
            "evidence_files_agency_id_inspection_id_fkey",
        ),
    ],
)
async def test_composite_foreign_keys_refuse_other_agency_records(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]], sql: str, constraint: str
) -> None:
    a, b = two["a"], two["b"]
    with pytest.raises(IntegrityError, match=constraint):
        await _exec(migrator_engine, a["agency"], sql, **_params(a, b))


def _insert_inspection(columns: str, values: str) -> str:
    head = "INSERT INTO inspections (agency_id, reference_no, property_id, last_activity_at, "
    number = "(SELECT coalesce(max(reference_no), 0) + 1 FROM inspections WHERE agency_id = :a)"
    return f"{head}created_by, {columns}) VALUES (:a, {number}, :p, now(), :s, {values})"


def _insert_update(columns: str, values: str) -> str:
    head = "INSERT INTO inspection_updates (agency_id, inspection_id, author_user_id, "
    return f"{head}{columns}) VALUES (:a, :i, :s, {values})"


@pytest.mark.parametrize(
    ("sql", "constraint"),
    [
        (
            "UPDATE inspection_plans SET interval_months = 5 WHERE property_id = :p",
            "inspection_plans_interval_months_check",
        ),
        (
            "UPDATE inspection_plans SET starts_on = NULL WHERE property_id = :p",
            "inspection_plans_start",
        ),
        (
            _insert_inspection("purpose, status, planned_on", "'annual', 'scheduled', now()"),
            "inspections_purpose_check",
        ),
        (
            _insert_inspection("purpose, status, planned_on", "'routine', 'overdue', now()"),
            "inspections_status_check",
        ),
        (
            _insert_inspection("purpose, status, planned_on", "'check_in', 'scheduled', now()"),
            "inspections_tenancy_purpose",
        ),
        (
            _insert_inspection("purpose, status, planned_on", "'routine', 'completed', now()"),
            "inspections_completed",
        ),
        (
            _insert_inspection("purpose, status", "'routine', 'scheduled'"),
            "inspections_planned",
        ),
        (
            _insert_inspection(
                "purpose, status, planned_on, time_from", "'routine', 'scheduled', now(), '10:00'"
            ),
            "inspections_window",
        ),
        (
            _insert_inspection(
                "purpose, status, planned_on, time_from, time_to",
                "'routine', 'scheduled', now(), '10:00', '09:00'",
            ),
            "inspections_window",
        ),
        (
            _insert_inspection("purpose, status, planned_on", "'other', 'scheduled', now()"),
            "inspections_purpose_label",
        ),
        (
            _insert_inspection(
                "purpose, purpose_label, status, planned_on",
                "'routine', 'Gas', 'scheduled', now()",
            ),
            "inspections_purpose_label",
        ),
        (
            _insert_inspection(
                "purpose, status, planned_on, notice_message",
                "'routine', 'scheduled', now(), repeat('a', 2001)",
            ),
            "inspections_notice_message_check",
        ),
        (
            _insert_inspection(
                "tenancy_id, purpose, status, planned_on", ":t, 'check_in', 'requested', NULL"
            ),
            "inspections_one_open_move",
        ),
        (
            "UPDATE inspections SET purged_at = now() WHERE id = :ci",
            "inspections_text_purge",
        ),
        (
            "INSERT INTO inspection_drafts (agency_id, inspection_id, updated_by, "
            "tenant_present) VALUES (:a, :ci, :s, 'maybe')",
            "inspection_drafts_tenant_present_check",
        ),
        (
            "INSERT INTO inspection_drafts (agency_id, inspection_id, updated_by, revision) "
            "VALUES (:a, :ci, :s, 0)",
            "inspection_drafts_revision_check",
        ),
        (
            "UPDATE inspection_drafts SET purged_at = now(), summary = 'x' "
            "WHERE inspection_id = :i",
            "inspection_drafts_text_purge",
        ),
        (
            "INSERT INTO inspection_reports (agency_id, inspection_id, version_no, conducted_on, "
            "tenant_present, content, observations_total, observations_new, published_by) "
            "VALUES (:a, :i, 2, current_date, 'yes', '{}', 0, 0, :s)",
            "inspection_reports_change_note",
        ),
        (
            "INSERT INTO inspection_reports (agency_id, inspection_id, version_no, conducted_on, "
            "tenant_present, content, observations_total, observations_new, published_by, "
            "change_note) VALUES (:a, :i, 1, current_date, 'yes', '{}', 0, 0, :s, 'Why')",
            "inspection_reports_change_note",
        ),
        (
            "INSERT INTO inspection_reports (agency_id, inspection_id, version_no, conducted_on, "
            "tenant_present, content, observations_total, observations_new, published_by) "
            "VALUES (:a, :i, 1, current_date, 'yes', '{}', 0, 0, :s)",
            "inspection_reports_inspection_id_version_no_key",
        ),
        (
            "INSERT INTO inspection_reports (agency_id, inspection_id, version_no, conducted_on, "
            "tenant_present, content, observations_total, observations_new, published_by) "
            "VALUES (:a, :ci, 1, current_date, 'yes', '{}', 1, 2, :s)",
            "inspection_reports_observations",
        ),
        (
            "INSERT INTO inspection_follow_ups (agency_id, inspection_id, report_id, "
            "observation_id, status) VALUES (:a, :i, :r, gen_random_uuid(), 'done')",
            "inspection_follow_ups_done",
        ),
        (
            "INSERT INTO inspection_follow_ups (agency_id, inspection_id, report_id, "
            "observation_id, done_note) VALUES (:a, :i, :r, gen_random_uuid(), 'Fixed')",
            "inspection_follow_ups_note",
        ),
        (
            "INSERT INTO inspection_follow_ups (agency_id, inspection_id, report_id, "
            "observation_id) SELECT :a, :i, :r, observation_id FROM inspection_follow_ups "
            "WHERE id = :fu",
            "inspection_follow_ups_inspection_id_observation_id_key",
        ),
        (
            _insert_update("kind, visibility, body", "'requested', 'everyone', ''"),
            "inspection_updates_visibility_by_kind",
        ),
        (
            _insert_update(
                "kind, visibility, planned_on", "'scheduled', 'landlords', current_date"
            ),
            "inspection_updates_visibility_by_kind",
        ),
        (
            _insert_update("kind, visibility", "'scheduled', 'everyone'"),
            "inspection_updates_visit_fields",
        ),
        (
            _insert_update(
                "kind, visibility, planned_on, time_from, time_to",
                "'rescheduled', 'everyone', current_date, '11:00', '10:00'",
            ),
            "inspection_updates_visit_fields",
        ),
        (
            _insert_update("kind, visibility", "'response', 'everyone'"),
            "inspection_updates_response_fields",
        ),
        (
            _insert_update("kind, visibility, response", "'response', 'everyone', 'another_time'"),
            "inspection_updates_body_required",
        ),
        (
            _insert_update(
                "kind, visibility, response, body", "'response', 'everyone', 'suits', 'Fine'"
            ),
            "inspection_updates_body_allowed",
        ),
        (
            _insert_update("kind, visibility", "'published', 'landlords'"),
            "inspection_updates_version_fields",
        ),
        (
            _insert_update(
                "kind, visibility, report_version, body", "'cancelled', 'everyone', 1, ''"
            ),
            "inspection_updates_version_fields",
        ),
        (
            _insert_update("kind, visibility", "'comments_setting', 'everyone'"),
            "inspection_updates_setting_fields",
        ),
        (
            _insert_update("kind, visibility", "'follow_up_done', 'landlords'"),
            "inspection_updates_follow_up_fields",
        ),
        (
            _insert_update("kind, visibility", "'comment', 'everyone'"),
            "inspection_updates_body_required",
        ),
        (
            _insert_update("kind, visibility", "'declined', 'landlords'"),
            "inspection_updates_body_required",
        ),
        (
            _insert_update("kind, visibility", "'missed', 'landlords'"),
            "inspection_updates_body_required",
        ),
        (
            _insert_update("kind, visibility, body", "'shared', 'everyone', 'Hi'"),
            "inspection_updates_body_allowed",
        ),
        (
            _insert_update("kind, visibility, body", "'comment', 'everyone', repeat('a', 2001)"),
            "inspection_updates_body_length",
        ),
        (
            "INSERT INTO inspection_summary_runs (agency_id, period, recipients) "
            "VALUES (:a, DATE '2027-01-15', 1)",
            "inspection_summary_runs_period_check",
        ),
        (
            "INSERT INTO inspection_summary_runs (agency_id, period, recipients) "
            "VALUES (:a, date_trunc('month', now())::date, 1)",
            "inspection_summary_runs_agency_id_period_key",
        ),
        (
            "UPDATE evidence_files SET subject_type = 'viewing' WHERE id = :f",
            "evidence_files_subject_type_check",
        ),
        (
            "UPDATE evidence_files SET subject_type = 'issue', issue_id = :iss WHERE id = :f",
            "evidence_subject",
        ),
        (
            "INSERT INTO notifications (agency_id, recipient_user_id, type, category, "
            "target_type, target_id) VALUES (:a, :u, 'x.y', 'chores', 'inspection', :i)",
            "notifications_category_check",
        ),
    ],
)
async def test_check_constraints(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]], sql: str, constraint: str
) -> None:
    with pytest.raises(IntegrityError, match=constraint):
        await _exec(migrator_engine, two["a"]["agency"], sql, **_params(two["a"]))


async def test_evidence_capture_time_only_for_inspection_files(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    issue_file = await create_evidence(migrator_engine, a["agency"], a["property"], a["staff"])
    with pytest.raises(IntegrityError, match="evidence_subject"):
        await _exec(
            migrator_engine,
            a["agency"],
            "UPDATE evidence_files SET inspection_id = :i WHERE id = :f",
            i=a["done"],
            f=issue_file,
        )
    with pytest.raises(IntegrityError, match="evidence_subject"):
        await create_evidence(
            migrator_engine,
            a["agency"],
            a["property"],
            a["staff"],
            captured_at=datetime(2026, 1, 1, tzinfo=UTC),
        )


async def test_widened_checks_accept_inspections(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    for target in ("inspection", "inspection_summary"):
        await _exec(
            app_engine,
            a["agency"],
            "INSERT INTO notifications (agency_id, recipient_user_id, type, category, "
            "target_type, target_id) VALUES (:a, :u, 'x.y', 'inspections', :t, :i)",
            a=a["agency"],
            u=a["tenant"],
            t=target,
            i=a["done"],
        )
    async with app_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO notification_preferences (user_id, category, email_enabled) "
                "VALUES (:u, 'inspections', false)"
            ),
            {"u": a["tenant"]},
        )
    await _exec(
        app_engine,
        a["agency"],
        "INSERT INTO record_counters (agency_id, kind, last_value) VALUES (:a, 'inspection', 7) "
        "ON CONFLICT (agency_id, kind) DO UPDATE SET last_value = record_counters.last_value + 1",
        a=a["agency"],
    )


async def test_staged_index_leaves_out_inspection_files(migrator_engine: AsyncEngine) -> None:
    async with migrator_engine.connect() as conn:
        definition = (
            await conn.execute(
                text(
                    "SELECT indexdef FROM pg_indexes WHERE indexname = 'evidence_files_staged_idx'"
                )
            )
        ).scalar_one()
    assert "inspection_id IS NULL" in definition and "complaint_id IS NULL" in definition


async def test_the_lists_and_links_have_indexes(migrator_engine: AsyncEngine) -> None:
    async with migrator_engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT tablename, indexdef FROM pg_indexes WHERE tablename IN "
                    "('inspections', 'inspection_follow_ups', 'inspection_updates')"
                )
            )
        ).all()
    columns = {(t, d.split(" USING btree ")[-1]) for t, d in rows if " USING btree " in d}
    assert {
        ("inspections", "(agency_id, last_activity_at DESC, id DESC)"),
        ("inspection_follow_ups", "(report_id)"),
        ("inspection_follow_ups", "(issue_id)"),
        ("inspection_updates", "(follow_up_id)"),
    } <= columns


@pytest.mark.parametrize(
    ("sql", "expect"),
    [
        *(
            (f"DELETE FROM {table} WHERE agency_id = :a", "permission denied")  # noqa: S608
            for table in TABLES
        ),
        ("UPDATE inspections SET reference_no = 7 WHERE id = :i", "permission denied"),
        ("UPDATE inspections SET property_id = :p WHERE id = :i", "permission denied"),
        ("UPDATE inspection_updates SET kind = 'comment' WHERE id = :c", "permission denied"),
        ("UPDATE inspection_reports SET version_no = 3 WHERE id = :r", "permission denied"),
        ("UPDATE inspection_reports SET conducted_on = NULL WHERE id = :r", "permission denied"),
        (
            "UPDATE inspection_acknowledgements SET acknowledged_at = now() WHERE report_id = :r",
            "permission denied",
        ),
        ("UPDATE inspection_summary_runs SET recipients = 0 WHERE agency_id = :a", "permission"),
        ("UPDATE inspection_follow_ups SET report_id = :r WHERE id = :fu", "permission denied"),
        ("UPDATE evidence_files SET captured_at = now() WHERE id = :f", "permission denied"),
        # The guards.
        ("UPDATE inspections SET status = 'scheduled' WHERE id = :i", "cannot move from"),
        ("UPDATE inspections SET status = 'requested' WHERE id = :ci", "cannot move from"),
        ("UPDATE inspections SET planned_on = current_date + 1 WHERE id = :i", "visit date"),
        (
            "UPDATE inspections SET planned_on = current_date + 3, notice_message = '', "
            "purged_at = now() WHERE id = :ci",
            "visit date",
        ),
        (
            "UPDATE inspections SET time_from = '09:00', notice_message = '', "
            "purged_at = now() WHERE id = :ci",
            "visit date",
        ),
        ("UPDATE inspections SET notice_message = 'Edited' WHERE id = :i", "the message"),
        ("UPDATE inspections SET request_note = 'Edited' WHERE id = :ci", "only to blank"),
        ("UPDATE inspections SET closed_reason = 'Why' WHERE id = :ci", "written once"),
        ("UPDATE inspections SET completed_at = now() + interval '1 day' WHERE id = :i", "once"),
        ("UPDATE inspection_updates SET body = 'Edited' WHERE id = :c", "can only be blanked"),
        ("UPDATE inspection_reports SET summary = 'Edited' WHERE id = :r", "never changes"),
        (
            "UPDATE inspection_reports SET content = '{\"rooms\": []}' WHERE id = :r",
            "never changes",
        ),
        ("UPDATE inspection_reports SET shared_by = :u WHERE id = :r", "shared once"),
        ("UPDATE evidence_files SET inspection_id = NULL WHERE id = :f", "links are set once"),
    ],
)
async def test_runtime_role_cannot_change_the_record(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]], sql: str, expect: str
) -> None:
    await assert_write_rejected(
        app_engine, scope=two["a"]["agency"], sql=sql, params=_params(two["a"]), expect=expect
    )


async def test_the_allowed_changes_happen_once(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]

    async def run(sql: str, **params: object) -> None:
        await _exec(app_engine, a["agency"], sql, **params)

    # A request is scheduled (its date, window and message set), rescheduled, then missed.
    request = await create_inspection(
        migrator_engine,
        a["agency"],
        a["property"],
        a["staff"],
        status="requested",
        requested_by=a["tenant"],
        request_note="Please check the boiler",
    )
    await run(
        "UPDATE inspections SET status = 'scheduled', planned_on = current_date, "
        "time_from = '10:00', time_to = '11:00', notice_message = 'Hello' WHERE id = :i",
        i=request,
    )
    await run(
        "UPDATE inspections SET planned_on = current_date + 1, notice_message = 'Moved' "
        "WHERE id = :i",
        i=request,
    )
    await run(
        "UPDATE inspections SET status = 'missed', closed_reason = 'No access' WHERE id = :i",
        i=request,
    )
    with pytest.raises(IntegrityError, match="cannot move from"):
        await run("UPDATE inspections SET status = 'completed' WHERE id = :i", i=request)
    with pytest.raises(IntegrityError, match="written once"):
        await run("UPDATE inspections SET closed_reason = 'Other' WHERE id = :i", i=request)
    # The tenant comment switch may change at any time before the purge.
    await run("UPDATE inspections SET tenant_comments_enabled = true WHERE id = :i", i=a["done"])
    # Sharing a version is set once.
    other = await create_inspection_report(
        migrator_engine, a["agency"], a["done"], a["staff"], version_no=2
    )
    await run(
        "UPDATE inspection_reports SET shared_with_tenants_at = now(), shared_by = :s "
        "WHERE id = :r",
        r=other,
        s=a["staff"],
    )
    # A follow-up is done once, its issue set once, its note blanked at purge.
    await run(
        "UPDATE inspection_follow_ups SET status = 'done', done_at = now(), done_by = :s, "
        "done_note = 'Fixed', issue_id = :iss WHERE id = :fu",
        fu=a["follow_up"],
        s=a["staff"],
        iss=a["issue"],
    )
    for change in ("status = 'open', done_at = NULL, done_by = NULL", "issue_id = NULL"):
        with pytest.raises(IntegrityError):
            await run(
                f"UPDATE inspection_follow_ups SET {change} WHERE id = :fu",  # noqa: S608
                fu=a["follow_up"],
            )
    with pytest.raises(IntegrityError, match="written once"):
        await run(
            "UPDATE inspection_follow_ups SET done_note = 'More' WHERE id = :fu", fu=a["follow_up"]
        )
    await run(
        "UPDATE inspection_follow_ups SET done_note = '', purged_at = now() WHERE id = :fu",
        fu=a["follow_up"],
    )
    # The purge blanks the text together with setting purged_at; purged rows are frozen.
    await run(
        "UPDATE inspection_reports SET attendees = '', summary = '', change_note = '', "
        "content = '{\"rooms\": [], \"meters\": []}', file_ids = '{}', purged_at = now() "
        "WHERE inspection_id = :i",
        i=a["done"],
    )
    await run(
        "UPDATE inspection_drafts SET attendees = '', summary = '', "
        "content = '{\"rooms\": [], \"meters\": []}', file_ids = '{}', purged_at = now() "
        "WHERE inspection_id = :i",
        i=a["done"],
    )
    await run(
        "UPDATE inspections SET notice_message = '', request_note = '', closed_reason = '', "
        "purged_at = now() WHERE id = :i",
        i=a["done"],
    )
    for sql, match in (
        ("UPDATE inspections SET tenant_comments_enabled = false WHERE id = :i", "purged"),
        ("UPDATE inspections SET purged_at = NULL WHERE id = :i", "purged"),
        ("UPDATE inspection_reports SET purged_at = NULL WHERE inspection_id = :i", "purged"),
        ("UPDATE inspection_drafts SET revision = 9 WHERE inspection_id = :i", "purged"),
        ("UPDATE inspection_follow_ups SET purged_at = NULL WHERE inspection_id = :i", "purged"),
    ):
        with pytest.raises(IntegrityError, match=match):
            await run(sql, i=a["done"])
    # The purge of a live inspection may not change its status at the same time.
    with pytest.raises(IntegrityError, match="only the text"):
        await run(
            "UPDATE inspections SET status = 'cancelled', purged_at = now() WHERE id = :i",
            i=a["check_in"],
        )


async def test_permissions_and_grants_are_seeded(migrator_engine: AsyncEngine) -> None:
    async with migrator_engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT p.id, p.key, array_agg(r.key ORDER BY r.key) FROM permissions p "
                "JOIN role_permissions rp ON rp.permission_id = p.id "
                "JOIN roles r ON r.id = rp.role_id "
                "WHERE p.key LIKE 'inspections.%' GROUP BY p.id, p.key ORDER BY p.id"
            )
        )
        seeded = [(r[0], r[1], r[2]) for r in rows]
    assert seeded == [
        (
            40,
            "inspections.view",
            ["agency_admin", "agency_staff", "landlord", "owner_landlord", "tenant"],
        ),
        (41, "inspections.manage", ["agency_admin", "agency_staff", "owner_landlord"]),
        (42, "inspections.request", ["landlord"]),
        (43, "inspections.respond", ["landlord", "tenant"]),
    ]


async def test_downgrade_drops_inspections_and_new_values_then_upgrade_restores(
    migrated_db: dict[str, str], migrator_engine: AsyncEngine
) -> None:
    w = await _world(migrator_engine)
    for category, target in (("inspections", "inspection"), ("issues", "issue")):
        await _exec(
            migrator_engine,
            w["agency"],
            "INSERT INTO notifications (agency_id, recipient_user_id, type, category, "
            "target_type, target_id) VALUES (:a, :u, 'x.y', :c, :t, :id)",
            a=w["agency"],
            u=w["tenant"],
            c=category,
            t=target,
            id=w["done"] if target == "inspection" else w["issue"],
        )
    async with migrator_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO notification_preferences (user_id, category, email_enabled) "
                "VALUES (:u, 'inspections', false), (:u, 'issues', false)"
            ),
            {"u": w["tenant"]},
        )
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "migrations"))
    cfg.set_main_option("sqlalchemy.url", migrated_db["migrator"])
    await asyncio.to_thread(command.downgrade, cfg, "0017")
    try:
        async with migrator_engine.connect() as conn:
            await conn.execute(
                text("SELECT set_config('app.agency_id', :a, false)"), {"a": str(w["agency"])}
            )
            tables = (
                await conn.execute(
                    text(
                        "SELECT to_regclass('inspections'), to_regclass('inspection_reports'), "
                        "to_regclass('inspection_summary_runs')"
                    )
                )
            ).one()
            assert tuple(tables) == (None, None, None)
            categories = (
                (
                    await conn.execute(
                        text("SELECT category FROM notifications WHERE recipient_user_id = :u"),
                        {"u": w["tenant"]},
                    )
                )
                .scalars()
                .all()
            )
            assert categories == ["issues"]
            preferences = (
                (
                    await conn.execute(
                        text("SELECT category FROM notification_preferences WHERE user_id = :u"),
                        {"u": w["tenant"]},
                    )
                )
                .scalars()
                .all()
            )
            assert preferences == ["issues"]
            columns = (
                await conn.execute(
                    text(
                        "SELECT count(*) FROM information_schema.columns WHERE "
                        "table_name = 'evidence_files' AND column_name IN "
                        "('inspection_id', 'captured_at')"
                    )
                )
            ).scalar_one()
            assert columns == 0
            assert (
                await conn.execute(
                    text("SELECT count(*) FROM evidence_files WHERE id = :f"), {"f": w["photo"]}
                )
            ).scalar_one() == 0
            assert (
                await conn.execute(
                    text("SELECT count(*) FROM permissions WHERE key LIKE 'inspections.%'")
                )
            ).scalar_one() == 0
            # The 0017 checks are back.
            with pytest.raises(IntegrityError, match="record_counters_kind_check"):
                async with migrator_engine.begin() as write:
                    await write.execute(
                        text("SELECT set_config('app.agency_id', :a, true)"),
                        {"a": str(w["agency"])},
                    )
                    await write.execute(
                        text(
                            "INSERT INTO record_counters (agency_id, kind, last_value) "
                            "VALUES (:a, 'inspection', 1)"
                        ),
                        {"a": w["agency"]},
                    )
    finally:
        await asyncio.to_thread(command.upgrade, cfg, "head")
    async with migrator_engine.connect() as conn:
        assert (await conn.execute(text("SELECT to_regclass('inspections')"))).scalar_one()
