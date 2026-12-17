import asyncio
from pathlib import Path
from uuid import UUID

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.factories import (
    add_tenancy_tenant,
    create_agency,
    create_complaint,
    create_complaint_update,
    create_evidence,
    create_issue,
    create_issue_update,
    create_property,
    create_tenancy,
    create_user,
)
from tests.rls_helpers import assert_agency_isolated, assert_write_rejected, forced_rls_tables

pytestmark = pytest.mark.integration
BACKEND = Path(__file__).resolve().parents[2]
TABLES = [
    "record_counters",
    "issues",
    "issue_updates",
    "complaints",
    "complaint_updates",
    "evidence_files",
]


async def _exec(engine: AsyncEngine, agency: UUID, sql: str, **params: object) -> None:
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        await conn.execute(text(sql), params)


async def _world(engine: AsyncEngine) -> dict[str, UUID]:
    agency = await create_agency(engine)
    prop = await create_property(engine, agency)
    tenancy = await create_tenancy(engine, agency, prop, status="active")
    tenant = await create_user(engine)
    await add_tenancy_tenant(engine, agency, tenancy, user_id=tenant, is_lead=True)
    issue = await create_issue(
        engine, agency, prop, tenant, tenancy_id=tenancy, status="under_review"
    )
    update = await create_issue_update(engine, agency, issue, tenant)
    complaint = await create_complaint(engine, agency, prop, tenancy, tenant)
    response = await create_complaint_update(engine, agency, complaint, tenant)
    issue_file = await create_evidence(
        engine, agency, prop, tenant, tenancy_id=tenancy, scan_status="pending"
    )
    complaint_file = await create_evidence(
        engine,
        agency,
        prop,
        tenant,
        subject_type="complaint",
        tenancy_id=tenancy,
        complaint_id=complaint,
        complaint_update_id=response,
        content_type="application/pdf",
        display_filename="letter.pdf",
    )
    return {
        "agency": agency,
        "property": prop,
        "tenancy": tenancy,
        "tenant": tenant,
        "issue": issue,
        "update": update,
        "complaint": complaint,
        "response": response,
        "issue_file": issue_file,
        "complaint_file": complaint_file,
    }


@pytest.fixture
async def two(migrator_engine: AsyncEngine) -> dict[str, dict[str, UUID]]:
    return {"a": await _world(migrator_engine), "b": await _world(migrator_engine)}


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
        "INSERT INTO record_counters (agency_id, kind, last_value) VALUES (:b, 'issue', 99)",
        "INSERT INTO issue_updates (agency_id, issue_id, author_user_id, kind, body) "
        "VALUES (:b, :bi, :u, 'comment', 'Hi')",
        "INSERT INTO complaint_updates (agency_id, complaint_id, author_user_id, kind, "
        "visibility, body) VALUES (:b, :bc, :u, 'comment', 'shared', 'Hi')",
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
        params={"b": b["agency"], "bi": b["issue"], "bc": b["complaint"], "u": a["tenant"]},
    )


@pytest.mark.parametrize(
    ("sql", "constraint"),
    [
        (
            "INSERT INTO issues (agency_id, reference_no, property_id, category, title, "
            "description, reported_by, last_activity_at) VALUES (:a, 900, :bp, 'gas', 'T', "
            "'D', :u, now())",
            "issues_agency_id_property_id_fkey",
        ),
        (
            "INSERT INTO issues (agency_id, reference_no, property_id, tenancy_id, category, "
            "title, description, reported_by, last_activity_at) VALUES (:a, 901, :p, :bt, "
            "'gas', 'T', 'D', :u, now())",
            "issues_agency_id_tenancy_id_fkey",
        ),
        (
            "INSERT INTO issue_updates (agency_id, issue_id, author_user_id, kind, body) "
            "VALUES (:a, :bi, :u, 'comment', 'Hi')",
            "issue_updates_agency_id_issue_id_fkey",
        ),
        (
            "INSERT INTO complaints (agency_id, reference_no, property_id, tenancy_id, "
            "complainant_user_id, recorded_by, received_on, category, title, description, "
            "last_activity_at) VALUES (:a, 900, :p, :bt, :u, :u, current_date, 'other', 'T', "
            "'D', now())",
            "complaints_agency_id_tenancy_id_fkey",
        ),
        (
            "INSERT INTO complaint_updates (agency_id, complaint_id, author_user_id, kind, "
            "visibility, body) VALUES (:a, :bc, :u, 'comment', 'shared', 'Hi')",
            "complaint_updates_agency_id_complaint_id_fkey",
        ),
        (
            "UPDATE evidence_files SET issue_id = :bi WHERE id = :f",
            "evidence_files_agency_id_issue_id_fkey",
        ),
        (
            "UPDATE evidence_files SET subject_type = 'complaint', complaint_id = :bc "
            "WHERE id = :f",
            "evidence_files_agency_id_complaint_id_fkey",
        ),
    ],
)
async def test_composite_foreign_keys_refuse_other_agency_records(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]], sql: str, constraint: str
) -> None:
    a, b = two["a"], two["b"]
    with pytest.raises(IntegrityError, match=constraint):
        await _exec(
            migrator_engine,
            a["agency"],
            sql,
            a=a["agency"],
            p=a["property"],
            bp=b["property"],
            bt=b["tenancy"],
            bi=b["issue"],
            bc=b["complaint"],
            u=a["tenant"],
            f=a["issue_file"],
        )


@pytest.mark.parametrize(
    ("sql", "constraint"),
    [
        ("UPDATE issues SET status = 'closed' WHERE id = :i", "issues_status_check"),
        ("UPDATE issues SET priority = 'critical' WHERE id = :i", "issues_priority_check"),
        ("UPDATE issues SET category = 'garden' WHERE id = :i", "issues_category_check"),
        ("UPDATE issues SET status = 'resolved' WHERE id = :i", "issues_resolved_at"),
        ("UPDATE issues SET resolved_at = now() WHERE id = :i", "issues_resolved_at"),
        (
            "UPDATE issues SET purged_at = now() WHERE id = :i",
            "issues_text_purge",
        ),
        (
            "INSERT INTO issues (agency_id, reference_no, property_id, category, title, "
            "description, reported_by, last_activity_at) VALUES (:a, 902, :p, 'gas', "
            "repeat('a', 121), 'D', :u, now())",
            "issues_text_purge",
        ),
        (
            "INSERT INTO issues (agency_id, reference_no, property_id, category, title, "
            "description, reported_by, last_activity_at) VALUES (:a, 1, :p, 'gas', 'T', 'D', "
            ":u, now())",
            "issues_agency_id_reference_no_key",
        ),
        (
            "INSERT INTO issue_updates (agency_id, issue_id, author_user_id, kind) "
            "VALUES (:a, :i, :u, 'comment')",
            "issue_updates_body_required",
        ),
        (
            "INSERT INTO issue_updates (agency_id, issue_id, author_user_id, kind, from_status, "
            "to_status) VALUES (:a, :i, :u, 'status_change', 'submitted', 'resolved')",
            "issue_updates_body_required",
        ),
        (
            "INSERT INTO issue_updates (agency_id, issue_id, author_user_id, kind, to_status) "
            "VALUES (:a, :i, :u, 'status_change', 'in_progress')",
            "issue_updates_status_fields",
        ),
        (
            "INSERT INTO issue_updates (agency_id, issue_id, author_user_id, kind, body) "
            "VALUES (:a, :i, :u, 'priority_change', '')",
            "issue_updates_priority_fields",
        ),
        (
            "INSERT INTO issue_updates (agency_id, issue_id, author_user_id, kind, body, "
            "handler_user_id) VALUES (:a, :i, :u, 'comment', 'Hi', :u)",
            "issue_updates_handler_fields",
        ),
        (
            "INSERT INTO issue_updates (agency_id, issue_id, author_user_id, kind, to_status, "
            "body) VALUES (:a, :i, :u, 'reported', 'submitted', 'Hi')",
            "issue_updates_reported_body",
        ),
        (
            "INSERT INTO issue_updates (agency_id, issue_id, author_user_id, kind, body) "
            "VALUES (:a, :i, :u, 'comment', repeat('a', 5001))",
            "issue_updates_body_length",
        ),
        (
            "UPDATE complaints SET status = 'closed' WHERE id = :c",
            "complaints_closed",
        ),
        (
            "UPDATE complaints SET outcome = 'upheld' WHERE id = :c",
            "complaints_closed",
        ),
        (
            "UPDATE complaints SET status = 'escalated' WHERE id = :c",
            "complaints_escalated",
        ),
        (
            "UPDATE complaints SET category = 'noise' WHERE id = :c",
            "complaints_category_check",
        ),
        (
            "INSERT INTO complaint_updates (agency_id, complaint_id, author_user_id, kind, "
            "visibility, body) VALUES (:a, :c, :u, 'internal_note', 'shared', 'Hi')",
            "complaint_updates_visibility_by_kind",
        ),
        (
            "INSERT INTO complaint_updates (agency_id, complaint_id, author_user_id, kind, "
            "visibility, body) VALUES (:a, :c, :u, 'response', 'internal', 'Hi')",
            "complaint_updates_visibility_by_kind",
        ),
        (
            "INSERT INTO complaint_updates (agency_id, complaint_id, author_user_id, kind, "
            "visibility) VALUES (:a, :c, :u, 'handler_change', 'shared')",
            "complaint_updates_visibility_by_kind",
        ),
        (
            "INSERT INTO complaint_updates (agency_id, complaint_id, author_user_id, kind, "
            "visibility, from_status, to_status) VALUES (:a, :c, :u, 'status_change', 'shared', "
            "'submitted', 'escalated')",
            "complaint_updates_body_required",
        ),
        (
            "INSERT INTO complaint_updates (agency_id, complaint_id, author_user_id, kind, "
            "visibility, from_status, to_status, body) VALUES (:a, :c, :u, 'closed', 'shared', "
            "'submitted', 'closed', 'Final')",
            "complaint_updates_outcome_fields",
        ),
        (
            "INSERT INTO complaint_updates (agency_id, complaint_id, author_user_id, kind, "
            "visibility, response_due_on, body) VALUES (:a, :c, :u, 'comment', 'shared', "
            "current_date, 'Hi')",
            "complaint_updates_deadline_fields",
        ),
        (
            "UPDATE evidence_files SET content_type = 'image/webp' WHERE id = :f",
            "evidence_files_content_type_check",
        ),
        (
            "UPDATE evidence_files SET size_bytes = 10485761 WHERE id = :f",
            "evidence_files_size_bytes_check",
        ),
        (
            "UPDATE evidence_files SET complaint_id = :c WHERE id = :f",
            "evidence_subject",
        ),
        (
            "UPDATE evidence_files SET issue_update_id = :up WHERE id = :f",
            "evidence_subject",
        ),
        (
            "UPDATE notifications SET category = 'rent' WHERE recipient_user_id = :u",
            "notifications_category_check",
        ),
        (
            "INSERT INTO record_counters (agency_id, kind, last_value) "
            "VALUES (:a, 'inspection', 1)",
            "record_counters_kind_check",
        ),
    ],
)
async def test_check_constraints(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]], sql: str, constraint: str
) -> None:
    a = two["a"]
    await _exec(
        migrator_engine,
        a["agency"],
        "INSERT INTO notifications (agency_id, recipient_user_id, type, category, target_type, "
        "target_id) VALUES (:a, :u, 'issue.reported', 'issues', 'issue', :i)",
        a=a["agency"],
        u=a["tenant"],
        i=a["issue"],
    )
    with pytest.raises(IntegrityError, match=constraint):
        await _exec(
            migrator_engine,
            a["agency"],
            sql,
            a=a["agency"],
            p=a["property"],
            i=a["issue"],
            up=a["update"],
            c=a["complaint"],
            u=a["tenant"],
            f=a["issue_file"],
        )


async def test_widened_notification_checks_accept_issues_and_complaints(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    for category, target, target_id in (
        ("issues", "issue", a["issue"]),
        ("complaints", "complaint", a["complaint"]),
    ):
        await _exec(
            app_engine,
            a["agency"],
            "INSERT INTO notifications (agency_id, recipient_user_id, type, category, "
            "target_type, target_id) VALUES (:a, :u, 'x.y', :c, :t, :id)",
            a=a["agency"],
            u=a["tenant"],
            c=category,
            t=target,
            id=target_id,
        )
    async with app_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO notification_preferences (user_id, category, email_enabled) "
                "VALUES (:u, 'issues', false), (:u, 'complaints', true)"
            ),
            {"u": a["tenant"]},
        )


@pytest.mark.parametrize(
    ("sql", "expect"),
    [
        ("DELETE FROM issues WHERE id = :i", "permission denied"),
        ("DELETE FROM issue_updates WHERE id = :up", "permission denied"),
        ("DELETE FROM complaints WHERE id = :c", "permission denied"),
        ("DELETE FROM complaint_updates WHERE id = :r", "permission denied"),
        ("DELETE FROM evidence_files WHERE id = :f", "permission denied"),
        ("DELETE FROM record_counters WHERE agency_id = :a", "permission denied"),
        ("UPDATE issues SET reference_no = 7 WHERE id = :i", "permission denied"),
        ("UPDATE issues SET reported_by = :u WHERE id = :i", "permission denied"),
        ("UPDATE issue_updates SET kind = 'comment' WHERE id = :up", "permission denied"),
        ("UPDATE complaints SET complainant_user_id = :u WHERE id = :c", "permission denied"),
        ("UPDATE complaint_updates SET visibility = 'shared' WHERE id = :r", "permission denied"),
        ("UPDATE evidence_files SET object_key = 'x' WHERE id = :f", "permission denied"),
        ("UPDATE evidence_files SET sha256 = repeat('b', 64) WHERE id = :f", "permission denied"),
        ("UPDATE record_counters SET kind = 'complaint' WHERE agency_id = :a", "permission denied"),
        ("UPDATE issues SET title = 'Changed' WHERE id = :i", "only to blank at purge"),
        ("UPDATE issues SET status = 'submitted' WHERE id = :i", "never returns to submitted"),
        ("UPDATE issues SET status = 'reopened' WHERE id = :i", "only a resolved issue"),
        ("UPDATE issue_updates SET body = 'Edited' WHERE id = :up", "can only be blanked"),
        ("UPDATE complaint_updates SET body = 'Edited' WHERE id = :r", "can only be blanked"),
        (
            "UPDATE complaints SET description = 'Changed' WHERE id = :c",
            "only to blank at purge",
        ),
        (
            "UPDATE evidence_files SET display_filename = 'other.pdf' WHERE id = :cf",
            "only to blank at purge",
        ),
        ("UPDATE evidence_files SET complaint_id = NULL WHERE id = :cf", "links are set once"),
    ],
)
async def test_runtime_role_cannot_change_the_record(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]], sql: str, expect: str
) -> None:
    a = two["a"]
    await assert_write_rejected(
        app_engine,
        scope=a["agency"],
        sql=sql,
        params={
            "a": a["agency"],
            "i": a["issue"],
            "up": a["update"],
            "c": a["complaint"],
            "r": a["response"],
            "f": a["issue_file"],
            "cf": a["complaint_file"],
            "u": a["tenant"],
        },
        expect=expect,
    )


async def test_the_allowed_changes_happen_once(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]

    async def run(sql: str, **params: object) -> None:
        await _exec(app_engine, a["agency"], sql, **params)

    # Issue status moves freely except to submitted, and reopened only from resolved.
    await run("UPDATE issues SET status = 'in_progress' WHERE id = :i", i=a["issue"])
    await run(
        "UPDATE issues SET status = 'resolved', resolved_at = now() WHERE id = :i", i=a["issue"]
    )
    await run(
        "UPDATE issues SET status = 'reopened', resolved_at = NULL WHERE id = :i", i=a["issue"]
    )
    # Updates are blanked once.
    await run("UPDATE issue_updates SET body = '', blanked_at = now() WHERE id = :u", u=a["update"])
    with pytest.raises(IntegrityError, match="can only be blanked"):
        await run(
            "UPDATE issue_updates SET body = '', blanked_at = now() + interval '1 day' "
            "WHERE id = :u",
            u=a["update"],
        )
    # Evidence: scan result final, links set once, names blanked only at purge.
    await run(
        "UPDATE evidence_files SET scan_status = 'clean', issue_id = :i WHERE id = :f",
        i=a["issue"],
        f=a["issue_file"],
    )
    with pytest.raises(IntegrityError, match="scan result is final"):
        await run(
            "UPDATE evidence_files SET scan_status = 'infected' WHERE id = :f", f=a["issue_file"]
        )
    with pytest.raises(IntegrityError, match="links are set once"):
        await run("UPDATE evidence_files SET issue_id = NULL WHERE id = :f", f=a["issue_file"])
    await run(
        "UPDATE evidence_files SET display_filename = '', purged_at = now() WHERE id = :f",
        f=a["issue_file"],
    )
    with pytest.raises(IntegrityError, match="purge is final"):
        await run("UPDATE evidence_files SET purged_at = NULL WHERE id = :f", f=a["issue_file"])
    # Issue text is blanked once, at purge.
    await run(
        "UPDATE issues SET title = '', description = '', purged_at = now() WHERE id = :i",
        i=a["issue"],
    )
    with pytest.raises(IntegrityError, match="purge is final"):
        await run("UPDATE issues SET purged_at = NULL WHERE id = :i", i=a["issue"])
    # Complaints: escalated once, then closed and frozen.
    await run(
        "UPDATE complaints SET status = 'escalated', escalated_at = now() WHERE id = :c",
        c=a["complaint"],
    )
    with pytest.raises(IntegrityError, match="escalation is set once"):
        await run(
            "UPDATE complaints SET escalated_at = now() + interval '1 day' WHERE id = :c",
            c=a["complaint"],
        )
    await run(
        "UPDATE complaints SET status = 'closed', outcome = 'upheld', closed_at = now() "
        "WHERE id = :c",
        c=a["complaint"],
    )
    for change in (
        "status = 'escalated'",
        "outcome = 'not_upheld'",
        "handler_user_id = :u",
        "response_due_on = current_date",
    ):
        with pytest.raises(IntegrityError, match="closed complaint cannot change"):
            await run(
                f"UPDATE complaints SET {change} WHERE id = :c",  # noqa: S608 - constants
                c=a["complaint"],
                u=a["tenant"],
            )
    await run(
        "UPDATE complaints SET title = '', description = '', purged_at = now() WHERE id = :c",
        c=a["complaint"],
    )


async def test_counter_gives_distinct_numbers_to_simultaneous_reports(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    """The counter row serialises concurrent reports in one workspace (spec 5.1)."""
    agency = await create_agency(migrator_engine)

    async def take() -> int:
        async with app_engine.begin() as conn:
            await conn.execute(
                text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)}
            )
            value: int = (
                await conn.execute(
                    text(
                        "INSERT INTO record_counters (agency_id, kind, last_value) "
                        "VALUES (:a, 'issue', 1) ON CONFLICT (agency_id, kind) DO UPDATE "
                        "SET last_value = record_counters.last_value + 1 RETURNING last_value"
                    ),
                    {"a": agency},
                )
            ).scalar_one()
            await asyncio.sleep(0.2)  # hold the row lock while the other transaction waits
            return value

    assert sorted(await asyncio.gather(take(), take(), take())) == [1, 2, 3]


async def test_permissions_and_grants_are_seeded(migrator_engine: AsyncEngine) -> None:
    async with migrator_engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT p.id, p.key, array_agg(r.key ORDER BY r.key) FROM permissions p "
                "JOIN role_permissions rp ON rp.permission_id = p.id "
                "JOIN roles r ON r.id = rp.role_id "
                "WHERE p.key LIKE 'issues.%' OR p.key LIKE 'complaints.%' "
                "GROUP BY p.id, p.key ORDER BY p.id"
            )
        )
        seeded = [(r[0], r[1], r[2]) for r in rows]
    managers = ["agency_admin", "agency_staff", "owner_landlord"]
    viewers = ["agency_admin", "agency_staff", "landlord", "owner_landlord", "tenant"]
    assert seeded == [
        (33, "issues.view", viewers),
        (34, "issues.report", ["tenant"]),
        (35, "issues.update", ["agency_admin", "agency_staff", "landlord", "owner_landlord"]),
        (36, "issues.manage", managers),
        (37, "complaints.view", viewers),
        (38, "complaints.raise", ["tenant"]),
        (39, "complaints.manage", managers),
    ]


async def test_downgrade_drops_cases_and_new_notifications_then_upgrade_restores(
    migrated_db: dict[str, str], migrator_engine: AsyncEngine
) -> None:
    w = await _world(migrator_engine)
    for category, target, target_id in (
        ("issues", "issue", w["issue"]),
        ("messages", "conversation", w["issue"]),
    ):
        await _exec(
            migrator_engine,
            w["agency"],
            "INSERT INTO notifications (agency_id, recipient_user_id, type, category, "
            "target_type, target_id) VALUES (:a, :u, 'x.y', :c, :t, :id)",
            a=w["agency"],
            u=w["tenant"],
            c=category,
            t=target,
            id=target_id,
        )
    async with migrator_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO notification_preferences (user_id, category, email_enabled) "
                "VALUES (:u, 'complaints', false), (:u, 'messages', false)"
            ),
            {"u": w["tenant"]},
        )
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "migrations"))
    cfg.set_main_option("sqlalchemy.url", migrated_db["migrator"])
    await asyncio.to_thread(command.downgrade, cfg, "0016")
    try:
        async with migrator_engine.connect() as conn:
            await conn.execute(
                text("SELECT set_config('app.agency_id', :a, false)"), {"a": str(w["agency"])}
            )
            tables = (
                await conn.execute(
                    text(
                        "SELECT to_regclass('issues'), to_regclass('complaints'), "
                        "to_regclass('evidence_files'), to_regclass('record_counters')"
                    )
                )
            ).one()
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
            permissions = (
                await conn.execute(
                    text(
                        "SELECT count(*) FROM permissions "
                        "WHERE key LIKE 'issues.%' OR key LIKE 'complaints.%'"
                    )
                )
            ).scalar_one()
        assert tuple(tables) == (None, None, None, None)
        assert categories == ["messages"]
        assert preferences == ["messages"]
        assert permissions == 0
    finally:
        await asyncio.to_thread(command.upgrade, cfg, "head")
    async with migrator_engine.connect() as conn:
        assert (await conn.execute(text("SELECT to_regclass('issues')"))).scalar_one() is not None
