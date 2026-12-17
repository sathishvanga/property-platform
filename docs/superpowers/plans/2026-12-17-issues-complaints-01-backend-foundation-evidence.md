# Issues and Complaints (Sub-project 8a) Part 01: Backend Foundation and Evidence

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Read `2026-12-17-issues-complaints-00-overview.md` first: its Global Constraints, owner decisions, plan-writer notes and shared contracts apply to every task here.

**Spec:** `docs/superpowers/specs/2026-12-17-issues-complaints-design.md` (binding).

### Task B-1: Migration 0017, models, resolvers, case permissions and settings

The whole schema of 8a in one migration (shared contracts, "Database"): the per-workspace `record_counters`, `issues`, `issue_updates`, `complaints`, `complaint_updates` and `evidence_files`, with row-level security, composite foreign keys, column grants and no `DELETE` for the runtime role, four guard triggers (`issues_guard`, `complaints_guard`, `case_updates_guard`, `evidence_files_guard`), the widened notification category, target-type and type checks, and the permissions 33 to 39 with their role grants. Models, the `issue` and `complaint` resolvers (the complaint resolver also answers which level a person sees: full, summary or none) and six settings are added. The test factories every later task uses are appended, and the permission literals in three existing tests change with the seed.

**Files:**

- Create: `backend/app/cases/__init__.py`
- Create: `backend/app/cases/models.py`
- Create: `backend/app/complaints/__init__.py`
- Create: `backend/app/complaints/models.py`
- Create: `backend/app/complaints/resolver.py`
- Modify: `backend/app/core/config.py`
- Create: `backend/app/evidence/__init__.py`
- Create: `backend/app/evidence/models.py`
- Create: `backend/app/issues/__init__.py`
- Create: `backend/app/issues/models.py`
- Create: `backend/app/issues/resolver.py`
- Modify: `backend/app/main.py`
- Modify: `backend/app/models_registry.py`
- Create: `backend/migrations/versions/0017_issues_complaints.py`
- Modify: `backend/tests/factories.py`
- Modify: `backend/tests/integration/test_access_schema.py`
- Modify: `backend/tests/integration/test_auth_routes.py`
- Create: `backend/tests/integration/test_cases_schema.py`
- Modify: `backend/tests/integration/test_reference_data.py`

**Interfaces:**

- `app.cases.models`: `RecordCounter`.
- `app.issues.models`: `Issue`, `IssueUpdate`; `ISSUE_CATEGORIES`, `ISSUE_STATUSES`, `OPEN_STATUSES`, `SETTABLE_STATUSES`, `PRIORITIES`, `UPDATE_KINDS`, `MAX_TITLE = 120`, `MAX_TEXT = 5000`.
- `app.complaints.models`: `Complaint`, `ComplaintUpdate`; `COMPLAINT_STATUSES`, `OPEN_STATUSES`, `COMPLAINT_CATEGORIES`, `OUTCOMES`, `UPDATE_KINDS`, `INTERNAL_KINDS`.
- `app.evidence.models`: `EvidenceFile`; `SUBJECT_TYPES`, `STORED_TYPES`, `SCAN_STATUSES`, `MAX_PER_ENTRY = 5`, `MAX_PER_RECORD = 50`.
- `app.issues.resolver.IssueResolver` and `app.complaints.resolver.ComplaintResolver` (registered as `issue` and `complaint`; `ComplaintResolver.level(ctx, complaint_id) -> "full" | "summary" | None`).
- `app.core.config.Settings`: `case_rate_per_hour` (10), `case_update_rate_per_hour` (60), `evidence_max_bytes` (10485760), `evidence_max_edge` (4096), `issue_retention_years` (6), `complaint_retention_years` (6).
- `tests.factories`: `create_issue(engine, agency_id, property_id, reported_by, *, tenancy_id=None, category="plumbing", title=..., description=..., status="submitted", priority="normal", handler_user_id=None, last_activity_at=None) -> UUID`; `create_issue_update(engine, agency_id, issue_id, author, *, body=..., created_at=None) -> UUID`; `create_complaint(engine, agency_id, property_id, tenancy_id, complainant, *, recorded_by=None, category="communication", title=..., description=..., status="submitted", outcome=None, response_due_on=None, received_on=None, ...) -> UUID`; `create_complaint_update(engine, agency_id, complaint_id, author, *, kind="response", body=..., created_at=None) -> UUID`; `create_evidence(engine, agency_id, property_id, uploaded_by, *, subject_type="issue", tenancy_id=None, issue_id=None, complaint_id=None, issue_update_id=None, complaint_update_id=None, scan_status="clean", content_type="image/jpeg", ...) -> UUID`.

- [ ] **Step 1: Write the tests**

Diff for `backend/tests/factories.py`:

````diff
diff --git a/backend/tests/factories.py b/backend/tests/factories.py
index 1f7164c..8281fb5 100644
--- a/backend/tests/factories.py
+++ b/backend/tests/factories.py
@@ -975,3 +975,256 @@ async def create_notification(
             )
         ).scalar_one()
     return notification_id
+
+
+# ---- Issues and complaints (sub-project 8a) ----
+
+
+async def _next_reference(conn: AsyncConnection, agency_id: UUID, kind: str) -> int:
+    """The next reference number, taken from the workspace counter as the app does."""
+    value: int = (
+        await conn.execute(
+            text(
+                "INSERT INTO record_counters (agency_id, kind, last_value) VALUES (:a, :k, 1) "
+                "ON CONFLICT (agency_id, kind) DO UPDATE "
+                "SET last_value = record_counters.last_value + 1 RETURNING last_value"
+            ),
+            {"a": agency_id, "k": kind},
+        )
+    ).scalar_one()
+    return value
+
+
+async def create_issue(
+    engine: AsyncEngine,
+    agency_id: UUID,
+    property_id: UUID,
+    reported_by: UUID,
+    *,
+    tenancy_id: UUID | None = None,
+    category: str = "plumbing",
+    title: str = "Leaking tap",
+    description: str = "The kitchen tap drips all night.",
+    status: str = "submitted",
+    priority: str = "normal",
+    handler_user_id: UUID | None = None,
+    last_activity_at: datetime | None = None,
+) -> UUID:
+    """An issue with its `reported` update, at `status` (a resolved one has resolved_at)."""
+    async with engine.begin() as conn:
+        await _scoped(conn, agency_id)
+        number = await _next_reference(conn, agency_id, "issue")
+        issue_id: UUID = (
+            await conn.execute(
+                text(
+                    "INSERT INTO issues (agency_id, reference_no, property_id, tenancy_id, "
+                    "category, title, description, status, priority, handler_user_id, "
+                    "reported_by, resolved_at, last_activity_at) VALUES (:a, :n, :p, :t, :c, "
+                    ":ti, :d, :s, :pr, :h, :by, CASE WHEN :s = 'resolved' THEN now() END, "
+                    "coalesce(CAST(:at AS timestamptz), now())) RETURNING id"
+                ),
+                {
+                    "a": agency_id,
+                    "n": number,
+                    "p": property_id,
+                    "t": tenancy_id,
+                    "c": category,
+                    "ti": title,
+                    "d": description,
+                    "s": status,
+                    "pr": priority,
+                    "h": handler_user_id,
+                    "by": reported_by,
+                    "at": last_activity_at,
+                },
+            )
+        ).scalar_one()
+        await conn.execute(
+            text(
+                "INSERT INTO issue_updates (agency_id, issue_id, author_user_id, kind, to_status) "
+                "VALUES (:a, :i, :by, 'reported', 'submitted')"
+            ),
+            {"a": agency_id, "i": issue_id, "by": reported_by},
+        )
+    return issue_id
+
+
+async def create_issue_update(
+    engine: AsyncEngine,
+    agency_id: UUID,
+    issue_id: UUID,
+    author: UUID,
+    *,
+    body: str = "We have booked a plumber for Tuesday.",
+    created_at: datetime | None = None,
+) -> UUID:
+    """A comment on an issue."""
+    async with engine.begin() as conn:
+        await _scoped(conn, agency_id)
+        update_id: UUID = (
+            await conn.execute(
+                text(
+                    "INSERT INTO issue_updates (agency_id, issue_id, author_user_id, kind, body, "
+                    "created_at) VALUES (:a, :i, :by, 'comment', :b, "
+                    "coalesce(CAST(:at AS timestamptz), now())) RETURNING id"
+                ),
+                {"a": agency_id, "i": issue_id, "by": author, "b": body, "at": created_at},
+            )
+        ).scalar_one()
+    return update_id
+
+
+async def create_complaint(
+    engine: AsyncEngine,
+    agency_id: UUID,
+    property_id: UUID,
+    tenancy_id: UUID,
+    complainant: UUID,
+    *,
+    recorded_by: UUID | None = None,
+    category: str = "communication",
+    title: str = "No reply to my emails",
+    description: str = "I have emailed three times about the deposit.",
+    status: str = "submitted",
+    outcome: str | None = None,
+    response_due_on: date | None = None,
+    received_on: date | None = None,
+    handler_user_id: UUID | None = None,
+    closed_at: datetime | None = None,
+    last_activity_at: datetime | None = None,
+) -> UUID:
+    """A complaint with its `submitted` update. A closed one needs `outcome`."""
+    async with engine.begin() as conn:
+        await _scoped(conn, agency_id)
+        number = await _next_reference(conn, agency_id, "complaint")
+        complaint_id: UUID = (
+            await conn.execute(
+                text(
+                    "INSERT INTO complaints (agency_id, reference_no, property_id, tenancy_id, "
+                    "complainant_user_id, recorded_by, received_on, category, title, "
+                    "description, status, handler_user_id, response_due_on, escalated_at, "
+                    "outcome, closed_at, last_activity_at) VALUES (:a, :n, :p, :t, :c, :rb, "
+                    "coalesce(CAST(:ro AS date), current_date), :cat, :ti, :d, :s, :h, :due, "
+                    "CASE WHEN :s = 'escalated' THEN now() END, :o, "
+                    "CASE WHEN :s = 'closed' THEN coalesce(CAST(:ca AS timestamptz), now()) END, "
+                    "coalesce(CAST(:at AS timestamptz), now())) RETURNING id"
+                ),
+                {
+                    "a": agency_id,
+                    "n": number,
+                    "p": property_id,
+                    "t": tenancy_id,
+                    "c": complainant,
+                    "rb": recorded_by or complainant,
+                    "ro": received_on,
+                    "cat": category,
+                    "ti": title,
+                    "d": description,
+                    "s": status,
+                    "h": handler_user_id,
+                    "due": response_due_on,
+                    "o": outcome,
+                    "ca": closed_at,
+                    "at": last_activity_at,
+                },
+            )
+        ).scalar_one()
+        await conn.execute(
+            text(
+                "INSERT INTO complaint_updates (agency_id, complaint_id, author_user_id, kind, "
+                "visibility, to_status) VALUES (:a, :c, :by, 'submitted', 'shared', 'submitted')"
+            ),
+            {"a": agency_id, "c": complaint_id, "by": recorded_by or complainant},
+        )
+    return complaint_id
+
+
+async def create_complaint_update(
+    engine: AsyncEngine,
+    agency_id: UUID,
+    complaint_id: UUID,
+    author: UUID,
+    *,
+    kind: str = "response",
+    body: str = "We are looking into this.",
+    created_at: datetime | None = None,
+) -> UUID:
+    """A response, comment or internal note (visibility follows the kind)."""
+    visibility = "internal" if kind == "internal_note" else "shared"
+    async with engine.begin() as conn:
+        await _scoped(conn, agency_id)
+        update_id: UUID = (
+            await conn.execute(
+                text(
+                    "INSERT INTO complaint_updates (agency_id, complaint_id, author_user_id, kind, "
+                    "visibility, body, created_at) VALUES (:a, :c, :by, :k, :v, :b, "
+                    "coalesce(CAST(:at AS timestamptz), now())) RETURNING id"
+                ),
+                {
+                    "a": agency_id,
+                    "c": complaint_id,
+                    "by": author,
+                    "k": kind,
+                    "v": visibility,
+                    "b": body,
+                    "at": created_at,
+                },
+            )
+        ).scalar_one()
+    return update_id
+
+
+async def create_evidence(
+    engine: AsyncEngine,
+    agency_id: UUID,
+    property_id: UUID,
+    uploaded_by: UUID,
+    *,
+    subject_type: str = "issue",
+    tenancy_id: UUID | None = None,
+    issue_id: UUID | None = None,
+    complaint_id: UUID | None = None,
+    issue_update_id: UUID | None = None,
+    complaint_update_id: UUID | None = None,
+    scan_status: str = "clean",
+    content_type: str = "image/jpeg",
+    display_filename: str = "leak.jpg",
+    created_at: datetime | None = None,
+) -> UUID:
+    """An evidence file row (no object is stored). Images get a thumbnail key."""
+    file_id = uuid.uuid4()
+    key = f"evidence/{agency_id}/{subject_type}/{file_id}"
+    async with engine.begin() as conn:
+        await _scoped(conn, agency_id)
+        await conn.execute(
+            text(
+                "INSERT INTO evidence_files (id, agency_id, subject_type, property_id, "
+                "tenancy_id, issue_id, complaint_id, issue_update_id, complaint_update_id, "
+                "uploaded_by, object_key, thumb_key, display_filename, content_type, size_bytes, "
+                "width, height, sha256, scan_status, created_at) VALUES (:id, :a, :st, :p, :t, "
+                ":i, :c, :iu, :cu, :by, :key, :thumb, :name, :ct, 26, :w, :h, :sha, :scan, "
+                "coalesce(CAST(:at AS timestamptz), now()))"
+            ),
+            {
+                "id": file_id,
+                "a": agency_id,
+                "st": subject_type,
+                "p": property_id,
+                "t": tenancy_id,
+                "i": issue_id,
+                "c": complaint_id,
+                "iu": issue_update_id,
+                "cu": complaint_update_id,
+                "by": uploaded_by,
+                "key": key,
+                "thumb": f"{key}.thumb" if content_type.startswith("image/") else None,
+                "name": display_filename,
+                "ct": content_type,
+                "w": 40 if content_type.startswith("image/") else None,
+                "h": 30 if content_type.startswith("image/") else None,
+                "sha": "a" * 64,
+                "scan": scan_status,
+                "at": created_at,
+            },
+        )
+    return file_id
````

Diff for `backend/tests/integration/test_access_schema.py`:

````diff
diff --git a/backend/tests/integration/test_access_schema.py b/backend/tests/integration/test_access_schema.py
index d69f376..3cbffaf 100644
--- a/backend/tests/integration/test_access_schema.py
+++ b/backend/tests/integration/test_access_schema.py
@@ -53,13 +53,18 @@ async def test_roles_and_permissions_seeded(migrator_engine: AsyncEngine) -> Non
         "staff.remove",
         "staff.view",
     }
-    # agreements.view and agreements.sign: migration 0015; messages.use: migration 0016.
+    # agreements.view and agreements.sign: migration 0015; messages.use: migration 0016;
+    # issues and complaints: migration 0017.
     assert set(tenant_perms) == {
         "profile.view",
         "tenancies.view",
         "agreements.view",
         "agreements.sign",
         "messages.use",
+        "issues.view",
+        "issues.report",
+        "complaints.view",
+        "complaints.raise",
     }
 
 
````

Diff for `backend/tests/integration/test_auth_routes.py`:

````diff
diff --git a/backend/tests/integration/test_auth_routes.py b/backend/tests/integration/test_auth_routes.py
index 1959c77..8519d8b 100644
--- a/backend/tests/integration/test_auth_routes.py
+++ b/backend/tests/integration/test_auth_routes.py
@@ -51,6 +51,9 @@ async def test_invited_landlord_logs_in_and_membership_activates(
         "agreements.view",
         "applications.decide",
         "applications.view",
+        "complaints.view",
+        "issues.update",
+        "issues.view",
         "listings.manage_own",
         "messages.use",
         "profile.view",
````

New file `backend/tests/integration/test_cases_schema.py`:

````python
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
````

Diff for `backend/tests/integration/test_reference_data.py`:

````diff
diff --git a/backend/tests/integration/test_reference_data.py b/backend/tests/integration/test_reference_data.py
index 9c9e8ff..149dad8 100644
--- a/backend/tests/integration/test_reference_data.py
+++ b/backend/tests/integration/test_reference_data.py
@@ -33,6 +33,11 @@ EXPECTED = {
         "agreements.manage",
         "messages.use",
         "messages.manage",
+        "issues.view",
+        "issues.update",
+        "issues.manage",
+        "complaints.view",
+        "complaints.manage",
     },
     "agency_staff": {
         "staff.view",
@@ -52,6 +57,11 @@ EXPECTED = {
         "agreements.manage",
         "messages.use",
         "messages.manage",
+        "issues.view",
+        "issues.update",
+        "issues.manage",
+        "complaints.view",
+        "complaints.manage",
     },
     # properties.manage_own and listings.manage_own: migration 0012.
     "landlord": {
@@ -68,14 +78,21 @@ EXPECTED = {
         "agreements.approve",
         "agreements.sign",
         "messages.use",
+        "issues.view",
+        "issues.update",
+        "complaints.view",
     },
-    # agreements.*: migration 0015; messages.use: migration 0016.
+    # agreements.*: migration 0015; messages.use: migration 0016; issues and complaints: 0017.
     "tenant": {
         "profile.view",
         "tenancies.view",
         "agreements.view",
         "agreements.sign",
         "messages.use",
+        "issues.view",
+        "issues.report",
+        "complaints.view",
+        "complaints.raise",
     },
     # viewings.*: migration 0014.
     "applicant": {
@@ -110,6 +127,11 @@ EXPECTED = {
         "agreements.sign",
         "messages.use",
         "messages.manage",
+        "issues.view",
+        "issues.update",
+        "issues.manage",
+        "complaints.view",
+        "complaints.manage",
     },
     # Migration 0013: the platform operator (never a membership role).
     "platform_operator": {
````

- [ ] **Step 2: Run them and see them fail**

```bash
cd backend && uv run pytest tests/integration/test_cases_schema.py tests/integration/test_access_schema.py tests/integration/test_auth_routes.py tests/integration/test_reference_data.py -q
```

Expected: `test_cases_schema.py` fails at import of `app.issues.models` (and the migration has no revision `0017`); the seeded-permission tests fail on the missing `issues.*` and `complaints.*` keys.

- [ ] **Step 3: Implement**

New file `backend/app/cases/__init__.py` (empty file):

````python
````

New file `backend/app/cases/models.py`:

````python
import uuid

from sqlalchemy import ForeignKey, Integer, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.access.models import Base

# Reference kinds and their prefixes (spec D9); 8b adds inspections with the check constraint.
REFERENCE_PREFIXES = {"issue": "ISS", "complaint": "CMP"}


class RecordCounter(Base):
    """The last reference number given per workspace and kind (spec 5.1)."""

    __tablename__ = "record_counters"
    agency_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agencies.id"), primary_key=True
    )
    kind: Mapped[str] = mapped_column(Text, primary_key=True)
    last_value: Mapped[int] = mapped_column(Integer)
````

New file `backend/app/complaints/__init__.py` (empty file):

````python
````

New file `backend/app/complaints/models.py`:

````python
import uuid
from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, ForeignKeyConstraint, Integer, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.access.models import Base

# Spec D11 and section 5.4.
COMPLAINT_STATUSES = ("submitted", "acknowledged", "under_investigation", "escalated", "closed")
OPEN_STATUSES = tuple(s for s in COMPLAINT_STATUSES if s != "closed")
COMPLAINT_CATEGORIES = (
    "service",
    "repairs_handling",
    "communication",
    "staff_conduct",
    "fees_charges",
    "deposit",
    "other",
)
OUTCOMES = ("upheld", "partly_upheld", "not_upheld", "withdrawn")
UPDATE_KINDS = (
    "submitted",
    "response",
    "comment",
    "internal_note",
    "status_change",
    "handler_change",
    "deadline_change",
    "closed",
)
INTERNAL_KINDS = ("internal_note", "handler_change")


class Complaint(Base):
    __tablename__ = "complaints"
    __table_args__ = (
        ForeignKeyConstraint(
            ["agency_id", "property_id"], ["properties.agency_id", "properties.id"]
        ),
        ForeignKeyConstraint(["agency_id", "tenancy_id"], ["tenancies.agency_id", "tenancies.id"]),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("agencies.id"))
    reference_no: Mapped[int] = mapped_column(Integer)
    property_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    tenancy_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    complainant_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    recorded_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    received_on: Mapped[date] = mapped_column(Date)
    category: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="submitted")
    handler_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    response_due_on: Mapped[date | None] = mapped_column(Date)
    escalated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    outcome: Mapped[str | None] = mapped_column(Text)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_activity_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ComplaintUpdate(Base):
    __tablename__ = "complaint_updates"
    __table_args__ = (
        ForeignKeyConstraint(
            ["agency_id", "complaint_id"], ["complaints.agency_id", "complaints.id"]
        ),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    complaint_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    author_user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    kind: Mapped[str] = mapped_column(Text)
    visibility: Mapped[str] = mapped_column(Text)
    from_status: Mapped[str | None] = mapped_column(Text)
    to_status: Mapped[str | None] = mapped_column(Text)
    response_due_on: Mapped[date | None] = mapped_column(Date)
    outcome: Mapped[str | None] = mapped_column(Text)
    handler_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    body: Mapped[str] = mapped_column(Text, server_default="")
    blanked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
````

New file `backend/app/complaints/resolver.py`:

````python
from typing import Literal
from uuid import UUID

from sqlalchemy import Select, and_, or_, select

from app.auth.deps import Ctx
from app.complaints.models import Complaint
from app.properties.models import PropertyLandlord
from app.tenancies.models import TenancyTenant

Visibility = Literal["full", "summary"]


def _on_tenancy(ctx: Ctx) -> Select[tuple[UUID]]:
    return select(TenancyTenant.tenancy_id).where(TenancyTenant.user_id == ctx.user_id)


def _landlord_of(ctx: Ctx) -> Select[tuple[UUID]]:
    return select(PropertyLandlord.property_id).where(PropertyLandlord.user_id == ctx.user_id)


class ComplaintResolver:
    """A visibility level, not just yes or no (spec 6.1): `full` for `complaints.manage` and
    for the complainant while they are still on the tenancy, `summary` for landlords of the
    property, none (404) for everyone else, co-tenants included (spec D13)."""

    def visible_ids(self, ctx: Ctx) -> Select[tuple[UUID]] | None:
        if ctx.has("complaints.manage"):
            return None
        return select(Complaint.id).where(
            or_(
                and_(
                    Complaint.complainant_user_id == ctx.user_id,
                    Complaint.tenancy_id.in_(_on_tenancy(ctx)),
                ),
                Complaint.property_id.in_(_landlord_of(ctx)),
            )
        )

    async def can_see(self, ctx: Ctx, resource_id: UUID) -> bool:
        return await self.level(ctx, resource_id) is not None

    async def level(self, ctx: Ctx, resource_id: UUID) -> Visibility | None:
        stmt = select(Complaint.id).where(Complaint.id == resource_id)
        if ctx.has("complaints.manage"):
            return "full" if (await ctx.db.execute(stmt)).first() is not None else None
        complainant = and_(
            Complaint.complainant_user_id == ctx.user_id,
            Complaint.tenancy_id.in_(_on_tenancy(ctx)),
        )
        if (await ctx.db.execute(stmt.where(complainant))).first() is not None:
            return "full"
        landlord = Complaint.property_id.in_(_landlord_of(ctx))
        if (await ctx.db.execute(stmt.where(landlord))).first() is not None:
            return "summary"
        return None
````

Diff for `backend/app/core/config.py`:

````diff
diff --git a/backend/app/core/config.py b/backend/app/core/config.py
index 66c1b2e..c6d5fa9 100644
--- a/backend/app/core/config.py
+++ b/backend/app/core/config.py
@@ -80,6 +80,15 @@ class Settings(BaseSettings):
     message_attachment_max_bytes: int = Field(10_485_760, ge=1, le=10_485_760)
     notification_retention_days: int = Field(365, ge=1, le=3650)
     message_retention_years: int = Field(6, ge=1, le=50)
+    # Issues and complaints (spec 8a, section 5.9). New issues and complaints, and updates, per
+    # user per hour, counted like message_rate_per_hour; the evidence size limit and the long
+    # edge cleaned photos are capped at; how long issues and complaints are kept (section 10.3).
+    case_rate_per_hour: int = Field(10, ge=1)
+    case_update_rate_per_hour: int = Field(60, ge=1)
+    evidence_max_bytes: int = Field(10_485_760, ge=1, le=10_485_760)
+    evidence_max_edge: int = Field(4096, ge=400, le=8192)
+    issue_retention_years: int = Field(6, ge=1, le=50)
+    complaint_retention_years: int = Field(6, ge=1, le=50)
 
     db_pool_size: int = Field(5, ge=1, le=50)
     db_max_overflow: int = Field(5, ge=0, le=50)
````

New file `backend/app/evidence/__init__.py` (empty file):

````python
````

New file `backend/app/evidence/models.py`:

````python
import uuid
from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, ForeignKeyConstraint, Integer, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.access.models import Base

# Record types evidence can belong to (spec D18); 8b widens to `inspection`.
SUBJECT_TYPES = ("issue", "complaint")
STORED_TYPES = ("application/pdf", "image/jpeg", "image/png")
SCAN_STATUSES = ("pending", "clean", "infected", "failed")
MAX_PER_ENTRY = 5
MAX_PER_RECORD = 50


class EvidenceFile(Base):
    """A confirmed, cleaned and stored evidence file (spec 5.6). Staged until linked to a
    record (and, for files added with an update, to that update)."""

    __tablename__ = "evidence_files"
    __table_args__ = (
        ForeignKeyConstraint(
            ["agency_id", "property_id"], ["properties.agency_id", "properties.id"]
        ),
        ForeignKeyConstraint(["agency_id", "tenancy_id"], ["tenancies.agency_id", "tenancies.id"]),
        ForeignKeyConstraint(["agency_id", "issue_id"], ["issues.agency_id", "issues.id"]),
        ForeignKeyConstraint(
            ["agency_id", "complaint_id"], ["complaints.agency_id", "complaints.id"]
        ),
        ForeignKeyConstraint(
            ["agency_id", "issue_update_id"], ["issue_updates.agency_id", "issue_updates.id"]
        ),
        ForeignKeyConstraint(
            ["agency_id", "complaint_update_id"],
            ["complaint_updates.agency_id", "complaint_updates.id"],
        ),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    subject_type: Mapped[str] = mapped_column(Text)
    property_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    tenancy_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    issue_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    complaint_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    issue_update_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    complaint_update_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    uploaded_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    object_key: Mapped[str] = mapped_column(Text, unique=True)
    thumb_key: Mapped[str | None] = mapped_column(Text, unique=True)
    display_filename: Mapped[str] = mapped_column(Text)
    content_type: Mapped[str] = mapped_column(Text)
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(Text)
    scan_status: Mapped[str] = mapped_column(Text, server_default="pending")
    purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
````

New file `backend/app/issues/__init__.py` (empty file):

````python
````

New file `backend/app/issues/models.py`:

````python
import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, ForeignKeyConstraint, Integer, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.access.models import Base

# Spec D3, D6 and D8.
ISSUE_STATUSES = (
    "submitted",
    "under_review",
    "action_being_arranged",
    "in_progress",
    "awaiting_completion",
    "resolved",
    "reopened",
)
# Statuses an updater may choose (spec D3); `reopened` has its own route.
SETTABLE_STATUSES = (
    "under_review",
    "action_being_arranged",
    "in_progress",
    "awaiting_completion",
    "resolved",
)
OPEN_STATUSES = tuple(s for s in ISSUE_STATUSES if s != "resolved")
PRIORITIES = ("low", "normal", "high", "urgent")
ISSUE_CATEGORIES = (
    "plumbing",
    "heating",
    "electrical",
    "gas",
    "appliances",
    "damp_mould",
    "doors_windows_locks",
    "roof_structure",
    "pests",
    "outside",
    "other",
)
UPDATE_KINDS = ("reported", "comment", "status_change", "priority_change", "handler_change")
MAX_TITLE = 120
MAX_TEXT = 5000


class Issue(Base):
    __tablename__ = "issues"
    __table_args__ = (
        ForeignKeyConstraint(
            ["agency_id", "property_id"], ["properties.agency_id", "properties.id"]
        ),
        ForeignKeyConstraint(["agency_id", "tenancy_id"], ["tenancies.agency_id", "tenancies.id"]),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("agencies.id"))
    reference_no: Mapped[int] = mapped_column(Integer)
    property_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    tenancy_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    category: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="submitted")
    priority: Mapped[str] = mapped_column(Text, server_default="normal")
    handler_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    reported_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    first_response_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_activity_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class IssueUpdate(Base):
    __tablename__ = "issue_updates"
    __table_args__ = (
        ForeignKeyConstraint(["agency_id", "issue_id"], ["issues.agency_id", "issues.id"]),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    issue_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    author_user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    kind: Mapped[str] = mapped_column(Text)
    from_status: Mapped[str | None] = mapped_column(Text)
    to_status: Mapped[str | None] = mapped_column(Text)
    priority: Mapped[str | None] = mapped_column(Text)
    handler_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    body: Mapped[str] = mapped_column(Text, server_default="")
    blanked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
````

New file `backend/app/issues/resolver.py`:

````python
from uuid import UUID

from sqlalchemy import Select, or_, select

from app.auth.deps import Ctx
from app.issues.models import Issue
from app.properties.models import PropertyLandlord
from app.tenancies.models import TenancyTenant


class IssueResolver:
    """Agency-wide for `issues.manage` (the managing side); otherwise the issues of tenancies
    the caller is on, ended ones included (spec D22), and the issues of properties the caller is
    a landlord of (spec 6.1). Checked on every request, so a removed tenant or landlord loses
    access at once."""

    def visible_ids(self, ctx: Ctx) -> Select[tuple[UUID]] | None:
        if ctx.has("issues.manage"):
            return None
        as_tenant = select(TenancyTenant.tenancy_id).where(TenancyTenant.user_id == ctx.user_id)
        as_landlord = select(PropertyLandlord.property_id).where(
            PropertyLandlord.user_id == ctx.user_id
        )
        return select(Issue.id).where(
            or_(Issue.tenancy_id.in_(as_tenant), Issue.property_id.in_(as_landlord))
        )

    async def can_see(self, ctx: Ctx, resource_id: UUID) -> bool:
        stmt = select(Issue.id).where(Issue.id == resource_id)
        ids = self.visible_ids(ctx)
        if ids is not None:
            stmt = stmt.where(Issue.id.in_(ids))
        return (await ctx.db.execute(stmt)).first() is not None
````

Diff for `backend/app/main.py`:

````diff
diff --git a/backend/app/main.py b/backend/app/main.py
index e69191f..6f9a1b7 100644
--- a/backend/app/main.py
+++ b/backend/app/main.py
@@ -18,6 +18,7 @@ from app.auth.idp import CognitoIdentityProvider, IdentityProvider
 from app.auth.oidc import OidcClient
 from app.auth.router import router as auth_router
 from app.auth.sessions import SessionStore
+from app.complaints.resolver import ComplaintResolver
 from app.core.config import Settings, get_settings
 from app.core.db import build_engine, build_sessionmaker
 from app.core.documents import DocumentStore, S3DocumentStore
@@ -29,6 +30,7 @@ from app.core.media import MediaStore, S3MediaStore
 from app.core.middleware import RequestContextMiddleware
 from app.core.redis import build_redis
 from app.core.scanning import build_scanner
+from app.issues.resolver import IssueResolver
 from app.listings.public_router import router as public_listings_router
 from app.listings.resolver import ListingResolver
 from app.listings.router import router as listings_router
@@ -142,6 +144,10 @@ def create_app(
     register_resolver("agreement", AgreementResolver())
     app.include_router(messages_router)
     register_resolver("conversation", ConversationResolver())
+    # Issues and complaints (spec 8a): routers come with their tasks; resolvers are shared by
+    # the evidence files of both.
+    register_resolver("issue", IssueResolver())
+    register_resolver("complaint", ComplaintResolver())
     app.include_router(people_router)
     # The notification centre and preferences: own rows only, no resolver.
     app.include_router(notifications_router)
````

Diff for `backend/app/models_registry.py`:

````diff
diff --git a/backend/app/models_registry.py b/backend/app/models_registry.py
index 1c02712..623d47c 100644
--- a/backend/app/models_registry.py
+++ b/backend/app/models_registry.py
@@ -7,6 +7,10 @@ from app.access import models as access_models
 from app.access.models import Base
 from app.agreements import models as agreements_models
 from app.applications import models as applications_models
+from app.cases import models as cases_models
+from app.complaints import models as complaints_models
+from app.evidence import models as evidence_models
+from app.issues import models as issues_models
 from app.listings import models as listings_models
 from app.marketplace import models as marketplace_models
 from app.messages import models as messages_models
@@ -20,6 +24,10 @@ __all__ = [
     "access_models",
     "agreements_models",
     "applications_models",
+    "cases_models",
+    "complaints_models",
+    "evidence_models",
+    "issues_models",
     "listings_models",
     "marketplace_models",
     "messages_models",
````

New file `backend/migrations/versions/0017_issues_complaints.py`:

````python
"""issues and complaints: per-workspace reference counters, issues and their updates,
complaints and their updates, evidence files, the widened notification categories and targets,
and the seven issue and complaint permissions

Revision ID: 0017
Revises: 0016
"""

from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None

AGENCY = "nullif(current_setting('app.agency_id', true), '')::uuid"
# Agency-owned tables (Foundation rules): row-level security enabled and forced.
AGENCY_TABLES = (
    "record_counters",
    "issues",
    "issue_updates",
    "complaints",
    "complaint_updates",
    "evidence_files",
)
CASE_PERMISSIONS = (
    "issues.view",
    "issues.report",
    "issues.update",
    "issues.manage",
    "complaints.view",
    "complaints.raise",
    "complaints.manage",
)
# Spec section 5.8. owner_landlord is listed explicitly: migration 0011 copied the agency admin's
# permissions once and does not follow later additions. Applicants get none (spec D1).
ROLE_GRANTS = {
    "issues.view": ("agency_admin", "agency_staff", "owner_landlord", "landlord", "tenant"),
    "issues.report": ("tenant",),
    "issues.update": ("agency_admin", "agency_staff", "owner_landlord", "landlord"),
    "issues.manage": ("agency_admin", "agency_staff", "owner_landlord"),
    "complaints.view": ("agency_admin", "agency_staff", "owner_landlord", "landlord", "tenant"),
    "complaints.raise": ("tenant",),
    "complaints.manage": ("agency_admin", "agency_staff", "owner_landlord"),
}
PERMISSION_ROWS = (
    (33, "issues.view", "See issues on your tenancy or your properties"),
    (34, "issues.report", "Report an issue on your own active tenancy"),
    (35, "issues.update", "Add updates, change status and priority on issues you can see"),
    (
        36,
        "issues.manage",
        "Act as the managing side for every issue in the workspace: record issues, "
        "assign handlers",
    ),
    (
        37,
        "complaints.view",
        "See complaints you raised, or summaries of complaints about your properties",
    ),
    (38, "complaints.raise", "Raise a complaint on your own active tenancy"),
    (
        39,
        "complaints.manage",
        "Handle every complaint in the workspace: record, respond, internal notes, assign, "
        "escalate, close",
    ),
)
ISSUE_STATUSES = (
    "'submitted', 'under_review', 'action_being_arranged', 'in_progress', "
    "'awaiting_completion', 'resolved', 'reopened'"
)
ISSUE_CATEGORIES = (
    "'plumbing', 'heating', 'electrical', 'gas', 'appliances', 'damp_mould', "
    "'doors_windows_locks', 'roof_structure', 'pests', 'outside', 'other'"
)
PRIORITIES = "'low', 'normal', 'high', 'urgent'"
COMPLAINT_STATUSES = "'submitted', 'acknowledged', 'under_investigation', 'escalated', 'closed'"
COMPLAINT_CATEGORIES = (
    "'service', 'repairs_handling', 'communication', 'staff_conduct', 'fees_charges', "
    "'deposit', 'other'"
)
OUTCOMES = "'upheld', 'partly_upheld', 'not_upheld', 'withdrawn'"
# Spec 5.7: the 0016 checks widened.
OLD_CATEGORIES = "'agreements', 'messages'"
NEW_CATEGORIES = "'agreements', 'messages', 'issues', 'complaints'"
OLD_TARGETS = "'agreement', 'conversation'"
NEW_TARGETS = "'agreement', 'conversation', 'issue', 'complaint'"


def _text_purge(table: str) -> str:
    return f"""
      CONSTRAINT {table}_text_purge CHECK (
        (purged_at IS NULL AND char_length(title) BETWEEN 1 AND 120
          AND char_length(description) BETWEEN 1 AND 5000)
        OR (purged_at IS NOT NULL AND title = '' AND description = '')
      )"""


def _body_rules(table: str, required: str) -> str:
    """Body length, blanking, and the kinds whose body is required (when not blanked)."""
    return f"""
      CONSTRAINT {table}_body_length CHECK (char_length(body) <= 5000),
      CONSTRAINT {table}_blanked CHECK (blanked_at IS NULL OR body = ''),
      CONSTRAINT {table}_body_required CHECK (
        blanked_at IS NOT NULL OR NOT ({required}) OR char_length(body) >= 1
      )"""


# A comment, a resolution and a reopening need a note (spec 5.3).
ISSUE_UPDATE_BODY = _body_rules(
    "issue_updates",
    "kind = 'comment' OR (kind = 'status_change' AND to_status IN ('resolved', 'reopened'))",
)
# Responses, comments, internal notes, the final response and an escalation reason (spec 5.5).
COMPLAINT_UPDATE_BODY = _body_rules(
    "complaint_updates",
    "kind IN ('response', 'comment', 'internal_note', 'closed') "
    "OR (kind = 'status_change' AND to_status = 'escalated')",
)

UPGRADE = [
    # --- Reference counters (spec 5.1) -----------------------------------------------------------
    """
    CREATE TABLE record_counters (
      agency_id uuid NOT NULL REFERENCES agencies (id),
      kind text NOT NULL CHECK (kind IN ('issue', 'complaint')),
      last_value integer NOT NULL CHECK (last_value >= 1),
      PRIMARY KEY (agency_id, kind)
    )
    """,
    # --- Issues (spec 5.2) ---------------------------------------------------------------------
    f"""
    CREATE TABLE issues (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL REFERENCES agencies (id),
      reference_no integer NOT NULL CHECK (reference_no >= 1),
      property_id uuid NOT NULL,
      tenancy_id uuid,
      category text NOT NULL CHECK (category IN ({ISSUE_CATEGORIES})),
      title text NOT NULL,
      description text NOT NULL,
      status text NOT NULL DEFAULT 'submitted' CHECK (status IN ({ISSUE_STATUSES})),
      priority text NOT NULL DEFAULT 'normal' CHECK (priority IN ({PRIORITIES})),
      handler_user_id uuid REFERENCES users (id),
      reported_by uuid NOT NULL REFERENCES users (id),
      first_response_at timestamptz,
      resolved_at timestamptz,
      last_activity_at timestamptz NOT NULL,
      purged_at timestamptz,
      created_at timestamptz NOT NULL DEFAULT now(),
      updated_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (agency_id, id),
      UNIQUE (agency_id, reference_no),
      FOREIGN KEY (agency_id, property_id) REFERENCES properties (agency_id, id),
      FOREIGN KEY (agency_id, tenancy_id) REFERENCES tenancies (agency_id, id),
      {_text_purge("issues")},
      CONSTRAINT issues_resolved_at CHECK ((status = 'resolved') = (resolved_at IS NOT NULL))
    )
    """,
    "CREATE INDEX issues_agency_status_idx ON issues (agency_id, status, priority)",
    "CREATE INDEX issues_property_idx ON issues (property_id, created_at DESC)",
    "CREATE INDEX issues_tenancy_idx ON issues (tenancy_id)",
    """
    CREATE INDEX issues_open_handler_idx ON issues (handler_user_id)
      WHERE status <> 'resolved'
    """,
    f"""
    CREATE TABLE issue_updates (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL,
      issue_id uuid NOT NULL,
      author_user_id uuid NOT NULL REFERENCES users (id),
      kind text NOT NULL CHECK (
        kind IN ('reported', 'comment', 'status_change', 'priority_change', 'handler_change')
      ),
      from_status text CHECK (from_status IN ({ISSUE_STATUSES})),
      to_status text CHECK (to_status IN ({ISSUE_STATUSES})),
      priority text CHECK (priority IN ({PRIORITIES})),
      handler_user_id uuid REFERENCES users (id),
      body text NOT NULL DEFAULT '',
      blanked_at timestamptz,
      created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (agency_id, id),
      FOREIGN KEY (agency_id, issue_id) REFERENCES issues (agency_id, id),
      CONSTRAINT issue_updates_status_fields CHECK (
        CASE kind
          WHEN 'reported' THEN from_status IS NULL AND to_status = 'submitted'
          WHEN 'status_change' THEN from_status IS NOT NULL AND to_status IS NOT NULL
          ELSE from_status IS NULL AND to_status IS NULL
        END
      ),
      CONSTRAINT issue_updates_priority_fields CHECK (
        (kind = 'priority_change') = (priority IS NOT NULL)
      ),
      CONSTRAINT issue_updates_handler_fields CHECK (
        kind = 'handler_change' OR handler_user_id IS NULL
      ),
      CONSTRAINT issue_updates_reported_body CHECK (kind <> 'reported' OR body = ''),
      {ISSUE_UPDATE_BODY}
    )
    """,
    "CREATE INDEX issue_updates_issue_idx ON issue_updates (issue_id, created_at)",
    # --- Complaints (spec 5.4) -----------------------------------------------------------------
    f"""
    CREATE TABLE complaints (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL REFERENCES agencies (id),
      reference_no integer NOT NULL CHECK (reference_no >= 1),
      property_id uuid NOT NULL,
      tenancy_id uuid NOT NULL,
      complainant_user_id uuid NOT NULL REFERENCES users (id),
      recorded_by uuid NOT NULL REFERENCES users (id),
      received_on date NOT NULL,
      category text NOT NULL CHECK (category IN ({COMPLAINT_CATEGORIES})),
      title text NOT NULL,
      description text NOT NULL,
      status text NOT NULL DEFAULT 'submitted' CHECK (status IN ({COMPLAINT_STATUSES})),
      handler_user_id uuid REFERENCES users (id),
      response_due_on date,
      escalated_at timestamptz,
      outcome text CHECK (outcome IN ({OUTCOMES})),
      closed_at timestamptz,
      last_activity_at timestamptz NOT NULL,
      purged_at timestamptz,
      created_at timestamptz NOT NULL DEFAULT now(),
      updated_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (agency_id, id),
      UNIQUE (agency_id, reference_no),
      FOREIGN KEY (agency_id, property_id) REFERENCES properties (agency_id, id),
      FOREIGN KEY (agency_id, tenancy_id) REFERENCES tenancies (agency_id, id),
      {_text_purge("complaints")},
      CONSTRAINT complaints_closed CHECK (
        (status = 'closed') = (closed_at IS NOT NULL)
        AND (status = 'closed') = (outcome IS NOT NULL)
      ),
      CONSTRAINT complaints_escalated CHECK (status <> 'escalated' OR escalated_at IS NOT NULL)
    )
    """,
    "CREATE INDEX complaints_agency_status_idx ON complaints (agency_id, status)",
    "CREATE INDEX complaints_property_idx ON complaints (property_id)",
    "CREATE INDEX complaints_complainant_idx ON complaints (complainant_user_id)",
    """
    CREATE INDEX complaints_open_due_idx ON complaints (response_due_on)
      WHERE status <> 'closed'
    """,
    f"""
    CREATE TABLE complaint_updates (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL,
      complaint_id uuid NOT NULL,
      author_user_id uuid NOT NULL REFERENCES users (id),
      kind text NOT NULL CHECK (
        kind IN ('submitted', 'response', 'comment', 'internal_note', 'status_change',
                 'handler_change', 'deadline_change', 'closed')
      ),
      visibility text NOT NULL CHECK (visibility IN ('shared', 'internal')),
      from_status text CHECK (from_status IN ({COMPLAINT_STATUSES})),
      to_status text CHECK (to_status IN ({COMPLAINT_STATUSES})),
      response_due_on date,
      outcome text CHECK (outcome IN ({OUTCOMES})),
      handler_user_id uuid REFERENCES users (id),
      body text NOT NULL DEFAULT '',
      blanked_at timestamptz,
      created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (agency_id, id),
      FOREIGN KEY (agency_id, complaint_id) REFERENCES complaints (agency_id, id),
      CONSTRAINT complaint_updates_visibility_by_kind CHECK (
        (visibility = 'internal') = (kind IN ('internal_note', 'handler_change'))
      ),
      CONSTRAINT complaint_updates_status_fields CHECK (
        CASE kind
          WHEN 'submitted' THEN from_status IS NULL AND to_status = 'submitted'
          WHEN 'status_change' THEN from_status IS NOT NULL AND to_status IS NOT NULL
          WHEN 'closed' THEN from_status IS NOT NULL AND to_status = 'closed'
          ELSE from_status IS NULL AND to_status IS NULL
        END
      ),
      CONSTRAINT complaint_updates_outcome_fields CHECK ((kind = 'closed') = (outcome IS NOT NULL)),
      CONSTRAINT complaint_updates_deadline_fields CHECK (
        kind = 'deadline_change' OR response_due_on IS NULL
      ),
      CONSTRAINT complaint_updates_handler_fields CHECK (
        kind = 'handler_change' OR handler_user_id IS NULL
      ),
      CONSTRAINT complaint_updates_submitted_body CHECK (kind <> 'submitted' OR body = ''),
      {COMPLAINT_UPDATE_BODY}
    )
    """,
    "CREATE INDEX complaint_updates_complaint_idx ON complaint_updates (complaint_id, created_at)",
    # --- Evidence files (spec 5.6) -------------------------------------------------------------
    """
    CREATE TABLE evidence_files (
      id uuid PRIMARY KEY,
      agency_id uuid NOT NULL,
      subject_type text NOT NULL CHECK (subject_type IN ('issue', 'complaint')),
      property_id uuid NOT NULL,
      tenancy_id uuid,
      issue_id uuid,
      complaint_id uuid,
      issue_update_id uuid,
      complaint_update_id uuid,
      uploaded_by uuid NOT NULL REFERENCES users (id),
      object_key text NOT NULL UNIQUE,
      thumb_key text UNIQUE,
      display_filename text NOT NULL CHECK (char_length(display_filename) <= 200),
      content_type text NOT NULL
        CHECK (content_type IN ('application/pdf', 'image/jpeg', 'image/png')),
      size_bytes bigint NOT NULL CHECK (size_bytes BETWEEN 1 AND 10485760),
      width integer CHECK (width >= 1),
      height integer CHECK (height >= 1),
      sha256 text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
      scan_status text NOT NULL DEFAULT 'pending'
        CHECK (scan_status IN ('pending', 'clean', 'infected', 'failed')),
      purged_at timestamptz,
      created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (agency_id, id),
      FOREIGN KEY (agency_id, property_id) REFERENCES properties (agency_id, id),
      FOREIGN KEY (agency_id, tenancy_id) REFERENCES tenancies (agency_id, id),
      FOREIGN KEY (agency_id, issue_id) REFERENCES issues (agency_id, id),
      FOREIGN KEY (agency_id, complaint_id) REFERENCES complaints (agency_id, id),
      FOREIGN KEY (agency_id, issue_update_id) REFERENCES issue_updates (agency_id, id),
      FOREIGN KEY (agency_id, complaint_update_id) REFERENCES complaint_updates (agency_id, id),
      CONSTRAINT evidence_subject CHECK (
        (subject_type = 'issue' OR (issue_id IS NULL AND issue_update_id IS NULL))
        AND (subject_type = 'complaint' OR (complaint_id IS NULL AND complaint_update_id IS NULL))
        AND (issue_update_id IS NULL OR issue_id IS NOT NULL)
        AND (complaint_update_id IS NULL OR complaint_id IS NOT NULL)
      )
    )
    """,
    "CREATE INDEX evidence_files_issue_idx ON evidence_files (issue_id)",
    "CREATE INDEX evidence_files_complaint_idx ON evidence_files (complaint_id)",
    """
    CREATE INDEX evidence_files_staged_idx ON evidence_files (created_at)
      WHERE issue_id IS NULL AND complaint_id IS NULL
    """,
    # --- Guards --------------------------------------------------------------------------------
    # Issues (spec 5.2): text only blanked at purge, the purge final, never back to submitted,
    # reopened only from resolved, and the identity columns never change.
    """
    CREATE FUNCTION issues_guard() RETURNS trigger LANGUAGE plpgsql AS $fn$
    BEGIN
      IF OLD.purged_at IS NOT NULL AND NEW.purged_at IS DISTINCT FROM OLD.purged_at THEN
        RAISE EXCEPTION 'issue purge is final' USING ERRCODE = 'check_violation';
      END IF;
      IF (NEW.title IS DISTINCT FROM OLD.title OR NEW.description IS DISTINCT FROM OLD.description)
         AND (NEW.title <> '' OR NEW.description <> '' OR NEW.purged_at IS NULL) THEN
        RAISE EXCEPTION 'issue text changes only to blank at purge'
          USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.status IS DISTINCT FROM OLD.status AND NEW.status = 'submitted' THEN
        RAISE EXCEPTION 'an issue never returns to submitted' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.status IS DISTINCT FROM OLD.status AND NEW.status = 'reopened'
         AND OLD.status <> 'resolved' THEN
        RAISE EXCEPTION 'only a resolved issue can be reopened' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.reference_no IS DISTINCT FROM OLD.reference_no
         OR NEW.property_id IS DISTINCT FROM OLD.property_id
         OR NEW.tenancy_id IS DISTINCT FROM OLD.tenancy_id
         OR NEW.reported_by IS DISTINCT FROM OLD.reported_by
         OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'issue identity is fixed' USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER issues_guard BEFORE UPDATE ON issues
      FOR EACH ROW EXECUTE FUNCTION issues_guard()
    """,
    # Complaints (spec 5.4): text only blanked at purge, the purge final, a closed complaint
    # frozen, and the escalation time set once.
    """
    CREATE FUNCTION complaints_guard() RETURNS trigger LANGUAGE plpgsql AS $fn$
    BEGIN
      IF OLD.purged_at IS NOT NULL AND NEW.purged_at IS DISTINCT FROM OLD.purged_at THEN
        RAISE EXCEPTION 'complaint purge is final' USING ERRCODE = 'check_violation';
      END IF;
      IF (NEW.title IS DISTINCT FROM OLD.title OR NEW.description IS DISTINCT FROM OLD.description)
         AND (NEW.title <> '' OR NEW.description <> '' OR NEW.purged_at IS NULL) THEN
        RAISE EXCEPTION 'complaint text changes only to blank at purge'
          USING ERRCODE = 'check_violation';
      END IF;
      IF OLD.status = 'closed' AND (
           NEW.status IS DISTINCT FROM OLD.status
           OR NEW.outcome IS DISTINCT FROM OLD.outcome
           OR NEW.closed_at IS DISTINCT FROM OLD.closed_at
           OR NEW.handler_user_id IS DISTINCT FROM OLD.handler_user_id
           OR NEW.response_due_on IS DISTINCT FROM OLD.response_due_on) THEN
        RAISE EXCEPTION 'a closed complaint cannot change' USING ERRCODE = 'check_violation';
      END IF;
      IF OLD.escalated_at IS NOT NULL AND NEW.escalated_at IS DISTINCT FROM OLD.escalated_at THEN
        RAISE EXCEPTION 'complaint escalation is set once' USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER complaints_guard BEFORE UPDATE ON complaints
      FOR EACH ROW EXECUTE FUNCTION complaints_guard()
    """,
    # Updates are a record (spec D21): the only change is blanking by retention.
    """
    CREATE FUNCTION case_updates_guard() RETURNS trigger LANGUAGE plpgsql AS $fn$
    BEGIN
      IF NEW.blanked_at IS NULL OR NEW.body <> ''
         OR (OLD.blanked_at IS NOT NULL AND NEW.blanked_at IS DISTINCT FROM OLD.blanked_at) THEN
        RAISE EXCEPTION 'updates can only be blanked' USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER issue_updates_guard BEFORE UPDATE ON issue_updates
      FOR EACH ROW EXECUTE FUNCTION case_updates_guard()
    """,
    """
    CREATE TRIGGER complaint_updates_guard BEFORE UPDATE ON complaint_updates
      FOR EACH ROW EXECUTE FUNCTION case_updates_guard()
    """,
    # Evidence (spec 5.6): the scan result final once it leaves pending, each link set once, and
    # the display name changes only to '' with the purge, which is final.
    """
    CREATE FUNCTION evidence_files_guard() RETURNS trigger LANGUAGE plpgsql AS $fn$
    BEGIN
      IF NEW.scan_status IS DISTINCT FROM OLD.scan_status AND OLD.scan_status <> 'pending' THEN
        RAISE EXCEPTION 'evidence scan result is final' USING ERRCODE = 'check_violation';
      END IF;
      IF (NEW.issue_id IS DISTINCT FROM OLD.issue_id AND OLD.issue_id IS NOT NULL)
         OR (NEW.complaint_id IS DISTINCT FROM OLD.complaint_id AND OLD.complaint_id IS NOT NULL)
         OR (NEW.issue_update_id IS DISTINCT FROM OLD.issue_update_id
             AND OLD.issue_update_id IS NOT NULL)
         OR (NEW.complaint_update_id IS DISTINCT FROM OLD.complaint_update_id
             AND OLD.complaint_update_id IS NOT NULL) THEN
        RAISE EXCEPTION 'evidence links are set once' USING ERRCODE = 'check_violation';
      END IF;
      IF OLD.purged_at IS NOT NULL AND NEW.purged_at IS DISTINCT FROM OLD.purged_at THEN
        RAISE EXCEPTION 'evidence purge is final' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.display_filename IS DISTINCT FROM OLD.display_filename
         AND (NEW.display_filename <> '' OR NEW.purged_at IS NULL) THEN
        RAISE EXCEPTION 'evidence names change only to blank at purge'
          USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER evidence_files_guard BEFORE UPDATE ON evidence_files
      FOR EACH ROW EXECUTE FUNCTION evidence_files_guard()
    """,
    # --- Notifications (spec 5.7): the new categories and target types ---------------------------
    "ALTER TABLE notifications DROP CONSTRAINT notifications_category_check",
    f"""
    ALTER TABLE notifications ADD CONSTRAINT notifications_category_check
      CHECK (category IN ({NEW_CATEGORIES}))
    """,
    "ALTER TABLE notifications DROP CONSTRAINT notifications_target_type_check",
    f"""
    ALTER TABLE notifications ADD CONSTRAINT notifications_target_type_check
      CHECK (target_type IN ({NEW_TARGETS}))
    """,
    "ALTER TABLE notification_preferences DROP CONSTRAINT notification_preferences_category_check",
    f"""
    ALTER TABLE notification_preferences ADD CONSTRAINT notification_preferences_category_check
      CHECK (category IN ({NEW_CATEGORIES}))
    """,
    # --- Security ------------------------------------------------------------------------------
    *(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY" for t in AGENCY_TABLES),
    *(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY" for t in AGENCY_TABLES),
    *(
        f"""
        CREATE POLICY agency_isolation ON {t}
          USING (agency_id = {AGENCY}) WITH CHECK (agency_id = {AGENCY})
        """
        for t in AGENCY_TABLES
    ),
    "GRANT SELECT, INSERT ON record_counters TO app_user",
    "GRANT UPDATE (last_value) ON record_counters TO app_user",
    "GRANT SELECT, INSERT ON issues TO app_user",
    """
    GRANT UPDATE (status, priority, handler_user_id, first_response_at, resolved_at,
                  last_activity_at, title, description, purged_at, updated_at)
      ON issues TO app_user
    """,
    "GRANT SELECT, INSERT ON issue_updates TO app_user",
    "GRANT UPDATE (body, blanked_at) ON issue_updates TO app_user",
    "GRANT SELECT, INSERT ON complaints TO app_user",
    """
    GRANT UPDATE (status, handler_user_id, response_due_on, escalated_at, outcome, closed_at,
                  last_activity_at, title, description, purged_at, updated_at)
      ON complaints TO app_user
    """,
    "GRANT SELECT, INSERT ON complaint_updates TO app_user",
    "GRANT UPDATE (body, blanked_at) ON complaint_updates TO app_user",
    "GRANT SELECT, INSERT ON evidence_files TO app_user",
    """
    GRANT UPDATE (issue_id, complaint_id, issue_update_id, complaint_update_id, scan_status,
                  display_filename, purged_at)
      ON evidence_files TO app_user
    """,
    # --- Permissions ---------------------------------------------------------------------------
    *(
        f"INSERT INTO permissions (id, key, description) VALUES ({pid}, '{key}', '{desc}')"  # noqa: S608 - constants only
        for pid, key, desc in PERMISSION_ROWS
    ),
    *(
        f"""
        INSERT INTO role_permissions (role_id, permission_id)
          SELECT r.id, p.id FROM roles r, permissions p
          WHERE p.key = '{permission}' AND r.key IN ('{"', '".join(roles)}')
        """  # noqa: S608 - constants only, no user input
        for permission, roles in ROLE_GRANTS.items()
    ),
]

# Rows using the new categories or targets cannot satisfy the 0016 checks, so they are deleted
# first (row-level security is lifted for that step, as 0016 did: the owner is not a superuser).
DOWNGRADE = [
    f"""
    DELETE FROM role_permissions
      WHERE permission_id IN (SELECT id FROM permissions WHERE key IN {CASE_PERMISSIONS!r})
    """,  # noqa: S608 - constants only, no user input
    f"DELETE FROM permissions WHERE key IN {CASE_PERMISSIONS!r}",  # noqa: S608 - constants
    "ALTER TABLE notifications NO FORCE ROW LEVEL SECURITY",
    f"""
    DELETE FROM notifications
      WHERE category NOT IN ({OLD_CATEGORIES}) OR target_type NOT IN ({OLD_TARGETS})
    """,  # noqa: S608 - constants only, no user input
    "ALTER TABLE notifications FORCE ROW LEVEL SECURITY",
    f"DELETE FROM notification_preferences WHERE category NOT IN ({OLD_CATEGORIES})",  # noqa: S608
    "ALTER TABLE notification_preferences DROP CONSTRAINT notification_preferences_category_check",
    f"""
    ALTER TABLE notification_preferences ADD CONSTRAINT notification_preferences_category_check
      CHECK (category IN ({OLD_CATEGORIES}))
    """,
    "ALTER TABLE notifications DROP CONSTRAINT notifications_target_type_check",
    f"""
    ALTER TABLE notifications ADD CONSTRAINT notifications_target_type_check
      CHECK (target_type IN ({OLD_TARGETS}))
    """,
    "ALTER TABLE notifications DROP CONSTRAINT notifications_category_check",
    f"""
    ALTER TABLE notifications ADD CONSTRAINT notifications_category_check
      CHECK (category IN ({OLD_CATEGORIES}))
    """,
    *(f"REVOKE ALL ON {t} FROM app_user" for t in AGENCY_TABLES),
    "DROP TABLE evidence_files",
    "DROP TABLE complaint_updates",
    "DROP TABLE complaints",
    "DROP TABLE issue_updates",
    "DROP TABLE issues",
    "DROP TABLE record_counters",
    "DROP FUNCTION evidence_files_guard()",
    "DROP FUNCTION case_updates_guard()",
    "DROP FUNCTION complaints_guard()",
    "DROP FUNCTION issues_guard()",
]


def upgrade() -> None:
    # One statement per call: asyncpg cannot run multiple commands in one execute.
    for stmt in UPGRADE:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in DOWNGRADE:
        op.execute(stmt)
````

- [ ] **Step 4: Run the tests and the gate**

```bash
cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest -q --deselect tests/integration/test_deps.py::test_rotated_token_is_saved_even_if_the_request_is_cancelled
```

Expected: the full backend suite passes.

- [ ] **Step 5: Commit**

```bash
git add backend/app/cases/__init__.py backend/app/cases/models.py backend/app/complaints/__init__.py backend/app/complaints/models.py backend/app/complaints/resolver.py backend/app/core/config.py backend/app/evidence/__init__.py backend/app/evidence/models.py backend/app/issues/__init__.py backend/app/issues/models.py backend/app/issues/resolver.py backend/app/main.py backend/app/models_registry.py backend/migrations/versions/0017_issues_complaints.py backend/tests/factories.py backend/tests/integration/test_access_schema.py backend/tests/integration/test_auth_routes.py backend/tests/integration/test_cases_schema.py backend/tests/integration/test_reference_data.py
git commit -m "feat(issues): migration 0017, models, resolvers, permissions and settings" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```


### Task B-2: Evidence pipeline: photo cleaning, presign, confirm, scanning, downloads and thumbnails

The shared evidence handling (spec section 8), built so sub-project 8b can reuse it for inspections: `app/core/evidence_images.py` cleans photos with the helpers of `app/core/images.py` (long edge 4,096 pixels, JPEG or PNG with no metadata, a 400 pixel WebP thumbnail); `app/evidence/files.py` presigns an upload into `incoming/` bound in Redis to the uploader and a staging target, confirms it once (size bound, sniff, clean, hash, store the cleaned bytes under `evidence/`), links staged files to an entry, refreshes pending scan results and serves 5-minute download (audited) and inline thumbnail links once a file is clean. The agreements `sniff` helper learns WebP, and `presign_get` can serve inline. Three routes under `/api/v1/evidence` are classified in the isolation matrix; the per-record presign routes come with issues and complaints (B-3 to B-6).

**Files:**

- Modify: `backend/app/agreements/files.py`
- Modify: `backend/app/core/documents.py`
- Create: `backend/app/core/evidence_images.py`
- Create: `backend/app/evidence/files.py`
- Create: `backend/app/evidence/router.py`
- Create: `backend/app/evidence/schemas.py`
- Modify: `backend/app/main.py`
- Modify: `backend/tests/fakes.py`
- Create: `backend/tests/integration/test_evidence_api.py`
- Modify: `backend/tests/isolation/test_isolation_matrix.py`
- Modify: `backend/tests/unit/test_agreement_files.py`
- Modify: `backend/tests/unit/test_documents_s3.py`
- Create: `backend/tests/unit/test_evidence_images.py`

**Interfaces:**

- `app.core.evidence_images`: `CleanedImage(data, content_type, width, height, thumb)`, `clean_evidence_image(data, source_type, *, max_edge=4096) -> CleanedImage` (raises `InvalidImage`).
- `app.evidence.files`: `Staging(subject_type, property_id, tenancy_id, record_id)`, `FileRow`, `FileGone` (410), `incoming_key(agency_id, file_id)`, `stored_key(agency_id, subject_type, file_id)`, `to_out(row) -> FileOut`, `files_of(db, subject_type, record_id)`, `counts_of(db, subject_type, record_ids)`, `refresh(db, store, scanner, rows) -> list[FileRow]`, `presign(ctx, request, store, staging, body) -> EvidencePresignOut`, `confirm(ctx, request, store, scanner, file_id) -> FileRow`, `link(ctx, file_ids, *, subject_type, property_id, record_id, update_id) -> int`, `download(...)`, `thumbnail(...) -> FileLinkOut`.
- `app.evidence.schemas`: `EvidencePresignIn(filename, size_bytes)`, `EvidencePresignOut(file_id, upload, max_bytes)`, `FileOut(id, display_filename, content_type, size_bytes, width, height, scan_status, has_thumbnail)`, `FileLinkOut(url, expires_in)`.
- Routes: `POST /evidence/{file_id}/confirm`, `GET /evidence/{file_id}/download`, `GET /evidence/{file_id}/thumbnail` (all `issues.view` or `complaints.view`, then the file's record decides).
- `app.core.documents.DocumentStore.presign_get(key, *, filename, expires_in, inline=False)`; `tests.fakes.FakeDocumentStore.inline_gets`.

- [ ] **Step 1: Write the tests**

Diff for `backend/tests/fakes.py`:

````diff
diff --git a/backend/tests/fakes.py b/backend/tests/fakes.py
index 153df88..5cb2f0d 100644
--- a/backend/tests/fakes.py
+++ b/backend/tests/fakes.py
@@ -88,6 +88,7 @@ class FakeDocumentStore:
         self.object_tags: dict[str, dict[str, str]] = {}
         self.posts: list[tuple[str, int, int]] = []
         self.gets: list[tuple[str, str, str, int]] = []
+        self.inline_gets: list[str] = []  # keys presigned for inline display (thumbnails)
         self.deleted: list[str] = []
         self.put_types: dict[str, str] = {}
         self.delete_failures = 0  # the next N deletes raise
@@ -96,8 +97,18 @@ class FakeDocumentStore:
         self.posts.append((key, max_bytes, expires))
         return PresignedPost(url="https://documents.test/upload", fields={"key": key})
 
-    def presign_get(self, key: str, *, filename: str, content_type: str, expires: int = 300) -> str:
+    def presign_get(
+        self,
+        key: str,
+        *,
+        filename: str,
+        content_type: str,
+        expires: int = 300,
+        inline: bool = False,
+    ) -> str:
         self.gets.append((key, filename, content_type, expires))
+        if inline:
+            self.inline_gets.append(key)
         return f"https://documents.test/get/{key}?expires={expires}"
 
     async def get(self, key: str, *, max_bytes: int) -> bytes:
````

New file `backend/tests/integration/test_evidence_api.py`:

````python
import hashlib
import json
from io import BytesIO
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient, Response
from PIL import Image
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.scanning import EICAR, GuardDutyTagScanner
from app.evidence.files import incoming_key, stored_key
from tests.factories import (
    audit_rows,
    create_complaint,
    create_complaint_update,
    create_evidence,
    create_issue,
)
from tests.fakes import FakeDocumentStore, FakeIdentityProvider
from tests.image_factory import has_gps, image_bytes, jpeg_with_gps_and_orientation
from tests.integration.test_conversations_api import _exec, _world
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
PDF = b"%PDF-1.7\n% a plumber's invoice\n"
UNREADABLE = "This photo could not be read. Try a different photo."
MISSING = "We could not find the uploaded file. Upload it again."


async def stage(
    app: FastAPI,
    documents: FakeDocumentStore,
    w: dict[str, Any],
    user: UUID,
    data: bytes,
    *,
    subject_type: str = "issue",
    filename: str = "../Leak under sink.jpg",
) -> UUID:
    """What a presign leaves behind (the record routes add presign in later tasks): the Redis
    binding and the browser's upload in `incoming/`."""
    file_id = uuid4()
    await app.state.redis.set(
        f"evidence-upload:{file_id}",
        json.dumps(
            {
                "agency_id": str(w["agency"]),
                "user_id": str(user),
                "subject_type": subject_type,
                "property_id": str(w["property"]),
                "tenancy_id": str(w["tenancy"]),
                "record_id": None,
                "filename": filename,
            }
        ),
        ex=3600,
    )
    documents.objects[incoming_key(w["agency"], file_id)] = data
    return file_id


async def confirm(client: AsyncClient, file_id: UUID, headers: dict[str, str]) -> Response:
    return await client.post(f"/api/v1/evidence/{file_id}/confirm", headers=headers)


async def _file_row(engine: AsyncEngine, agency: UUID, file_id: UUID) -> dict[str, Any]:
    async with engine.connect() as conn:
        await conn.execute(
            text("SELECT set_config('app.agency_id', :a, false)"), {"a": str(agency)}
        )
        row = (
            await conn.execute(
                text(
                    "SELECT object_key, thumb_key, sha256, size_bytes, content_type, width, "
                    "height, display_filename, issue_id, tenancy_id FROM evidence_files "
                    "WHERE id = :i"
                ),
                {"i": file_id},
            )
        ).one()
    return dict(row._mapping)


async def test_a_phone_photo_is_cleaned_hashed_and_stored_without_location(
    app: FastAPI,
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    src = jpeg_with_gps_and_orientation(200, 100)
    file_id = await stage(app, documents, w, w["tenant"], src)
    r = await confirm(client, file_id, w["tenant_h"])
    assert r.status_code == 200, r.text
    out = r.json()
    assert out == {
        "id": str(file_id),
        "display_filename": "Leak under sink.jpg",
        "content_type": "image/jpeg",
        "size_bytes": out["size_bytes"],
        "width": 100,  # rotated by the orientation tag
        "height": 200,
        "scan_status": "clean",
        "has_thumbnail": True,
    }
    row = await _file_row(migrator_engine, w["agency"], file_id)
    key = stored_key(w["agency"], "issue", file_id)
    assert row["object_key"] == key and row["thumb_key"] == f"{key}.thumb"
    stored = documents.objects[key]
    assert stored != src and not has_gps(stored) and b"TestCam" not in stored
    assert row["sha256"] == hashlib.sha256(stored).hexdigest()
    assert row["size_bytes"] == len(stored) == out["size_bytes"]
    assert row["tenancy_id"] == w["tenancy"] and row["issue_id"] is None  # staged
    assert documents.put_types[key] == "image/jpeg"
    assert documents.put_types[f"{key}.thumb"] == "image/webp"
    with Image.open(BytesIO(documents.objects[f"{key}.thumb"])) as thumb:
        assert thumb.format == "WEBP" and max(thumb.size) <= 400
    audits = await audit_rows(migrator_engine, w["agency"], "evidence.upload")
    assert [(a["target_type"], a["metadata"]) for a in audits] == [
        ("issue", {"file_id": str(file_id), "content_type": "image/jpeg"})
    ]
    assert "Leak" not in str(audits)


async def test_webp_becomes_jpeg_png_stays_png_and_pdfs_are_kept_as_uploaded(
    app: FastAPI,
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    for data, name, content_type, thumb in (
        (image_bytes(60, 40, "WEBP"), "photo.webp", "image/jpeg", True),
        (image_bytes(60, 40, "PNG"), "plan.png", "image/png", True),
        (PDF, "invoice.pdf", "application/pdf", False),
    ):
        file_id = await stage(app, documents, w, w["staff_user"], data, filename=name)
        r = await confirm(client, file_id, w["staff"])
        assert r.status_code == 200, r.text
        assert r.json()["content_type"] == content_type
        assert r.json()["has_thumbnail"] is thumb
        stored = documents.objects[stored_key(w["agency"], "issue", file_id)]
        if content_type == "application/pdf":
            assert stored == PDF and r.json()["width"] is None
    big = await stage(app, documents, w, w["staff_user"], image_bytes(5000, 1000))
    r = await confirm(client, big, w["staff"])
    assert (r.json()["width"], r.json()["height"]) == (4096, 819)


async def test_confirm_refuses_spoofed_unreadable_oversized_and_other_peoples_uploads(
    app: FastAPI,
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    spoofed = await stage(app, documents, w, w["tenant"], b"<html>not a photo</html>")
    r = await confirm(client, spoofed, w["tenant_h"])
    assert r.status_code == 422
    assert r.json()["errors"][0]["msg"] == "Attach a photo (JPEG, PNG or WebP) or a PDF"
    # An unreadable photo stores nothing and keeps the upload, so a retry can still confirm.
    broken = await stage(app, documents, w, w["tenant"], image_bytes(400, 300)[:200])
    r = await confirm(client, broken, w["tenant_h"])
    assert r.status_code == 422 and r.json()["errors"][0]["msg"] == UNREADABLE
    assert stored_key(w["agency"], "issue", broken) not in documents.objects
    documents.objects[incoming_key(w["agency"], broken)] = image_bytes(40, 30)
    assert (await confirm(client, broken, w["tenant_h"])).status_code == 200
    monkeypatch.setattr(app.state.settings, "evidence_max_bytes", 10)
    large = await stage(app, documents, w, w["tenant"], PDF)
    r = await confirm(client, large, w["tenant_h"])
    assert r.status_code == 422
    assert r.json()["errors"][0]["msg"] == "Each file must be 10 MB or smaller"
    monkeypatch.setattr(app.state.settings, "evidence_max_bytes", 10_485_760)
    # Bound to its uploader; once confirmed it cannot be confirmed again.
    mine = await stage(app, documents, w, w["tenant"], PDF)
    for headers in (w["staff"], w["other_tenant_h"]):
        r = await confirm(client, mine, headers)
        assert r.status_code == 422 and r.json()["errors"][0]["msg"] == MISSING
    assert (await confirm(client, mine, w["tenant_h"])).status_code == 200
    r = await confirm(client, mine, w["tenant_h"])
    assert r.status_code == 422 and r.json()["errors"][0]["msg"] == MISSING
    r = await confirm(client, uuid4(), w["tenant_h"])
    assert r.status_code == 422 and r.json()["errors"][0]["msg"] == MISSING


async def test_the_stored_file_is_the_file_that_was_checked(
    app: FastAPI,
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A second POST to the incoming key while the confirm runs, or after it, must not change
    what is stored: the bytes read, sniffed and hashed are the bytes written."""
    w = await _world(issuer, idp, migrator_engine)
    read = documents.get

    async def get_then_replace(key: str, *, max_bytes: int) -> bytes:
        data = await read(key, max_bytes=max_bytes)
        if key.startswith("incoming/"):
            documents.objects[key] = b"MZ\x90\x00 a different file"
        return data

    monkeypatch.setattr(documents, "get", get_then_replace)
    file_id = await stage(app, documents, w, w["tenant"], PDF)
    assert (await confirm(client, file_id, w["tenant_h"])).status_code == 200
    key = stored_key(w["agency"], "issue", file_id)
    assert documents.objects[key] == PDF
    monkeypatch.setattr(documents, "get", read)
    documents.objects[incoming_key(w["agency"], file_id)] = image_bytes(10, 10, "PNG")
    assert (await confirm(client, file_id, w["tenant_h"])).status_code == 422
    assert documents.objects[key] == PDF
    row = await _file_row(migrator_engine, w["agency"], file_id)
    assert (row["sha256"], row["content_type"]) == (
        hashlib.sha256(PDF).hexdigest(),
        "application/pdf",
    )


async def test_issue_files_open_for_whoever_sees_the_issue_once_clean(
    app: FastAPI,
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    issue = await create_issue(
        migrator_engine, w["agency"], w["property"], w["tenant"], tenancy_id=w["tenancy"]
    )
    photo = await create_evidence(
        migrator_engine,
        w["agency"],
        w["property"],
        w["tenant"],
        tenancy_id=w["tenancy"],
        issue_id=issue,
    )
    key = stored_key(w["agency"], "issue", photo)
    for headers in (w["tenant_h"], w["landlord_h"], w["staff"]):
        r = await client.get(f"/api/v1/evidence/{photo}/download", headers=headers)
        assert r.status_code == 200, r.text
        assert r.json() == {
            "url": f"https://documents.test/get/{key}?expires=300",
            "expires_in": 300,
        }
    assert documents.gets[-1] == (key, "leak.jpg", "image/jpeg", 300)
    r = await client.get(f"/api/v1/evidence/{photo}/thumbnail", headers=w["tenant_h"])
    assert r.status_code == 200
    assert documents.gets[-1] == (f"{key}.thumb", "leak.webp", "image/webp", 300)
    assert documents.inline_gets == [f"{key}.thumb"]
    r = await client.get(f"/api/v1/evidence/{photo}/download", headers=w["other_tenant_h"])
    assert r.status_code == 404 and r.json()["detail"] == "file not found"
    # Each original download is audited; thumbnails are not.
    audits = await audit_rows(migrator_engine, w["agency"], "evidence.download")
    assert [(a["target_type"], a["target_id"], a["metadata"]) for a in audits] == [
        ("issue", str(issue), {"file_id": str(photo), "content_type": "image/jpeg"})
    ] * 3
    pdf = await create_evidence(
        migrator_engine,
        w["agency"],
        w["property"],
        w["tenant"],
        issue_id=issue,
        content_type="application/pdf",
        display_filename="quote.pdf",
    )
    assert (
        await client.get(f"/api/v1/evidence/{pdf}/thumbnail", headers=w["staff"])
    ).status_code == 404
    # Staged files exist only for their uploader.
    staged = await create_evidence(migrator_engine, w["agency"], w["property"], w["tenant"])
    assert (
        await client.get(f"/api/v1/evidence/{staged}/download", headers=w["staff"])
    ).status_code == 404
    assert (
        await client.get(f"/api/v1/evidence/{staged}/download", headers=w["tenant_h"])
    ).status_code == 200


async def test_pending_infected_and_purged_files_are_never_served(
    app: FastAPI,
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    infected = await stage(app, documents, w, w["tenant"], PDF + EICAR)
    r = await confirm(client, infected, w["tenant_h"])
    assert r.json()["scan_status"] == "infected"
    for path in ("download", "thumbnail"):
        r = await client.get(f"/api/v1/evidence/{infected}/{path}", headers=w["tenant_h"])
        assert r.status_code == 410 and r.json()["detail"] == "This file could not be accepted"
    app.state.scanner = GuardDutyTagScanner()
    pending = await stage(app, documents, w, w["tenant"], image_bytes(30, 30))
    assert (await confirm(client, pending, w["tenant_h"])).json()["scan_status"] == "pending"
    for path in ("download", "thumbnail"):
        r = await client.get(f"/api/v1/evidence/{pending}/{path}", headers=w["tenant_h"])
        assert r.status_code == 409
        assert r.json()["detail"] == "This file is still being checked. Try again in a minute."
    documents.object_tags[stored_key(w["agency"], "issue", pending)] = {
        "GuardDutyMalwareScanStatus": "NO_THREATS_FOUND"
    }
    r = await client.get(f"/api/v1/evidence/{pending}/thumbnail", headers=w["tenant_h"])
    assert r.status_code == 200
    await _exec(
        migrator_engine,
        w["agency"],
        "UPDATE evidence_files SET purged_at = now(), display_filename = '' WHERE id = :i",
        i=pending,
    )
    r = await client.get(f"/api/v1/evidence/{pending}/download", headers=w["tenant_h"])
    assert r.status_code == 410
    assert r.json()["detail"] == "This file was removed under the retention policy"


async def test_complaint_files_follow_the_visibility_level(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    """The complainant opens shared files, never internal ones; landlords see a summary only,
    so no complaint file at all (spec D14, D15)."""
    w = await _world(issuer, idp, migrator_engine)
    complaint = await create_complaint(
        migrator_engine, w["agency"], w["property"], w["tenancy"], w["tenant"]
    )
    note = await create_complaint_update(
        migrator_engine, w["agency"], complaint, w["staff_user"], kind="internal_note"
    )
    response = await create_complaint_update(
        migrator_engine, w["agency"], complaint, w["staff_user"]
    )
    files = {}
    for name, update in (("internal", note), ("shared", response)):
        files[name] = await create_evidence(
            migrator_engine,
            w["agency"],
            w["property"],
            w["staff_user"],
            subject_type="complaint",
            complaint_id=complaint,
            complaint_update_id=update,
        )

    async def status(file_id: UUID, headers: dict[str, str]) -> int:
        return (
            await client.get(f"/api/v1/evidence/{file_id}/download", headers=headers)
        ).status_code

    assert await status(files["shared"], w["tenant_h"]) == 200
    assert await status(files["internal"], w["tenant_h"]) == 404
    assert await status(files["shared"], w["landlord_h"]) == 404
    assert await status(files["internal"], w["staff"]) == 200
    # A complainant removed from the tenancy loses access at once.
    await _exec(
        migrator_engine,
        w["agency"],
        "DELETE FROM tenancy_tenants WHERE tenancy_id = :t",
        t=w["tenancy"],
    )
    assert await status(files["shared"], w["tenant_h"]) == 404
````

Diff for `backend/tests/isolation/test_isolation_matrix.py`:

````diff
diff --git a/backend/tests/isolation/test_isolation_matrix.py b/backend/tests/isolation/test_isolation_matrix.py
index 532e757..0c27ebe 100644
--- a/backend/tests/isolation/test_isolation_matrix.py
+++ b/backend/tests/isolation/test_isolation_matrix.py
@@ -18,6 +18,8 @@ from tests.factories import (
     create_application_check,
     create_attachment,
     create_conversation,
+    create_evidence,
+    create_issue,
     create_landlord_link,
     create_listing,
     create_listing_photo,
@@ -347,8 +349,8 @@ async def _lettings_world(
     """One agency's records: a property with a landlord, a draft tenancy with a tenant, a
     published listing with a photo, an application whose lead is an applicant member, that
     applicant's viewing request for the listing, the draft's agreement under review (its
-    unsigned file and the tenant's received signed copy), and the tenant's tenancy conversation
-    with one message and its attachment.
+    unsigned file and the tenant's received signed copy), the tenant's tenancy conversation
+    with one message and its attachment, and the tenant's issue with a clean photo.
     In a self-managed workspace the authority is `landlord` and the owner is a co-landlord
     (as on every property they create)."""
     agency = agency or await create_agency(engine)
@@ -384,6 +386,10 @@ async def _lettings_world(
     conversation = await create_conversation(engine, agency, prop, tenant, tenancy_id=tenancy)
     message = await create_message(engine, agency, conversation, tenant)
     attachment = await create_attachment(engine, agency, conversation, tenant, message_id=message)
+    issue = await create_issue(engine, agency, prop, tenant, tenancy_id=tenancy)
+    evidence = await create_evidence(
+        engine, agency, prop, tenant, tenancy_id=tenancy, issue_id=issue
+    )
     return {
         "agency": agency,
         "property": prop,
@@ -402,6 +408,8 @@ async def _lettings_world(
         "conversation": conversation,
         "message": message,
         "attachment": attachment,
+        "issue": issue,
+        "evidence": evidence,
     }
 
 
@@ -582,6 +590,9 @@ RECORD_ENDPOINTS: list[tuple[str, str, Any, str]] = [
         None,
         "messages.manage",
     ),
+    ("POST", "/api/v1/evidence/{evidence}/confirm", None, "issues.view"),
+    ("GET", "/api/v1/evidence/{evidence}/download", None, "issues.view"),
+    ("GET", "/api/v1/evidence/{evidence}/thumbnail", None, "issues.view"),
 ]
 
 # Record routes answered only for a landlord of the property (agency roles get 404 too).
@@ -603,12 +614,21 @@ OWN_ROUTES = {
 
 # Routes that accept a second permission besides their own: the requester cancels their own
 # viewing with viewings.request (spec 2026-12-16 viewings, 6.2); a signer uploads their own
-# signed copy with agreements.sign (spec 2026-12-13 agreements, section 5).
+# signed copy with agreements.sign (spec 2026-12-13 agreements, section 5); evidence files of
+# issues and complaints take either view permission (spec 8a, 7.3).
 ALSO_ACCEPTS = {
     ("POST", "/api/v1/viewings/{viewing}/cancel"): "viewings.request",
     ("POST", "/api/v1/agreements/{agreement}/files/presign"): "agreements.sign",
     ("POST", "/api/v1/agreements/{agreement}/files"): "agreements.sign",
+    ("POST", "/api/v1/evidence/{evidence}/confirm"): "complaints.view",
+    ("GET", "/api/v1/evidence/{evidence}/download"): "complaints.view",
+    ("GET", "/api/v1/evidence/{evidence}/thumbnail"): "complaints.view",
 }
+# Confirm answers only the caller's own live upload binding (spec 8a, 7.3): any other file id,
+# another workspace's included, is the spec's 422 "We could not find the uploaded file", which
+# says nothing about the file. Holders of the permission get that instead of 404.
+UPLOAD_BOUND_ROUTES = {("POST", "/api/v1/evidence/{evidence}/confirm")}
+UPLOAD_NOT_FOUND = (422, "validation-error")
 
 
 def _accepted(method: str, path: str, permission: str) -> set[str]:
@@ -915,6 +935,11 @@ SNAPSHOT_SQL: list[tuple[str, str]] = [
         "WHERE id = :id",
         "attachment",
     ),
+    (
+        "SELECT issue_id, issue_update_id, scan_status, display_filename, purged_at "
+        "FROM evidence_files WHERE id = :id",
+        "evidence",
+    ),
 ]
 
 
@@ -1051,7 +1076,8 @@ async def _assert_records_unreachable(
         r = await client.request(method, _fill(path, world_b), headers=h, json=_fill(body, world_b))
         got[(method, path)] = _problem(r)
         allowed = _accepted(method, path, permission) & permissions
-        expected[(method, path)] = NOT_FOUND if allowed else FORBIDDEN
+        found = UPLOAD_NOT_FOUND if (method, path) in UPLOAD_BOUND_ROUTES else NOT_FOUND
+        expected[(method, path)] = found if allowed else FORBIDDEN
     assert got == expected
     assert await _snapshot(engine, world_b) == before
     assert idp.users == invited_before and idp.disabled == []  # no invite, no disable
````

Diff for `backend/tests/unit/test_agreement_files.py`:

````diff
diff --git a/backend/tests/unit/test_agreement_files.py b/backend/tests/unit/test_agreement_files.py
index 37f3def..d7b48d6 100644
--- a/backend/tests/unit/test_agreement_files.py
+++ b/backend/tests/unit/test_agreement_files.py
@@ -9,6 +9,7 @@ from app.agreements.files import (
     JPEG,
     PDF,
     PNG,
+    WEBP,
     display_filename,
     incoming_key,
     sniff,
@@ -33,6 +34,8 @@ DOCX_BYTES = _zip(["[Content_Types].xml", "word/document.xml"])
         (b"%PDF-1.7\n...", PDF),
         (b"\xff\xd8\xff\xe0JFIF", JPEG),
         (b"\x89PNG\r\n\x1a\n....", PNG),
+        (b"RIFF\x10\x00\x00\x00WEBPVP8 ", WEBP),  # evidence photos only (spec 8a, D19)
+        (b"RIFF\x10\x00\x00\x00WAVEfmt ", None),
         (DOCX_BYTES, DOCX),
         (_zip(["[Content_Types].xml", "xl/workbook.xml"]), None),  # a spreadsheet
         (b"PK\x03\x04 not really a zip", None),
````

Diff for `backend/tests/unit/test_documents_s3.py`:

````diff
diff --git a/backend/tests/unit/test_documents_s3.py b/backend/tests/unit/test_documents_s3.py
index 734212f..73e06aa 100644
--- a/backend/tests/unit/test_documents_s3.py
+++ b/backend/tests/unit/test_documents_s3.py
@@ -72,6 +72,17 @@ def test_presigned_get_is_an_attachment_with_the_safe_name(store: S3DocumentStor
     assert query["X-Amz-Expires"] == ["300"]
 
 
+def test_presigned_get_can_be_inline_for_thumbnails(store: S3DocumentStore) -> None:
+    url = store.presign_get(
+        "evidence/a/issue/f.thumb", filename="leak.webp", content_type="image/webp", inline=True
+    )
+    query = parse_qs(urlparse(url).query)
+    assert query["response-content-type"] == ["image/webp"]
+    assert query["response-content-disposition"] == [
+        "inline; filename=\"leak.webp\"; filename*=UTF-8''leak.webp"
+    ]
+
+
 def test_attachment_header_replaces_quotes_and_non_ascii() -> None:
     assert attachment_header('a"b\\c\u00e9.pdf') == (
         "attachment; filename=\"a_b_c_.pdf\"; filename*=UTF-8''a%22b%5Cc%C3%A9.pdf"
````

New file `backend/tests/unit/test_evidence_images.py`:

````python
from io import BytesIO

import pytest
from PIL import Image

from app.core import images
from app.core.evidence_images import InvalidImage, clean_evidence_image
from tests.image_factory import (
    PNG_TEXT_MARKER,
    XMP_MARKER,
    has_gps,
    image_bytes,
    jpeg_with_gps_and_orientation,
    jpeg_with_icc_and_xmp,
    png_with_text,
)

TYPES = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}


def _open(data: bytes) -> Image.Image:
    im = Image.open(BytesIO(data))
    im.load()
    return im


@pytest.mark.parametrize(
    ("fmt", "stored_format", "stored_type"),
    [
        ("JPEG", "JPEG", "image/jpeg"),
        ("WEBP", "JPEG", "image/jpeg"),
        ("PNG", "PNG", "image/png"),
    ],
)
def test_jpeg_and_webp_are_stored_as_jpeg_and_png_stays_png(
    fmt: str, stored_format: str, stored_type: str
) -> None:
    result = clean_evidence_image(image_bytes(800, 600, fmt), TYPES[fmt])
    assert result.content_type == stored_type
    assert _open(result.data).format == stored_format
    assert (result.width, result.height) == (800, 600)  # full detail: no listing-size cap
    thumb = _open(result.thumb)
    assert thumb.format == "WEBP" and thumb.size == (400, 300)


def test_the_long_edge_is_capped() -> None:
    result = clean_evidence_image(image_bytes(5000, 2500), "image/jpeg", max_edge=4096)
    assert (result.width, result.height) == (4096, 2048)
    assert _open(result.data).size == (4096, 2048)


def test_location_device_and_orientation_metadata_are_removed() -> None:
    src = jpeg_with_gps_and_orientation(200, 100)
    assert has_gps(src) and b"TestCam" in src  # the fixture really carries them
    result = clean_evidence_image(src, "image/jpeg")
    assert (result.width, result.height) == (100, 200)  # rotated by the orientation tag
    for out in (result.data, result.thumb):
        im = _open(out)
        assert dict(im.getexif()) == {} and not has_gps(out)
        assert "exif" not in im.info and "xmp" not in im.info and "icc_profile" not in im.info
        assert b"Exif" not in out and b"TestCam" not in out


def test_xmp_icc_and_png_text_never_reach_the_stored_bytes() -> None:
    for src, source_type, marker in (
        (jpeg_with_icc_and_xmp(), "image/jpeg", XMP_MARKER),
        (jpeg_with_icc_and_xmp(), "image/jpeg", b"acsp"),  # ICC profile signature
        (png_with_text(), "image/png", PNG_TEXT_MARKER.encode()),
    ):
        assert marker in src
        result = clean_evidence_image(src, source_type)
        for out in (result.data, result.thumb):
            assert marker not in out


def test_transparent_webp_is_laid_on_white_and_png_keeps_transparency() -> None:
    clear = image_bytes(20, 20, "WEBP", mode="RGBA")
    assert _open(clean_evidence_image(clear, "image/webp").data).mode == "RGB"
    png = image_bytes(20, 20, "PNG", mode="RGBA")
    assert _open(clean_evidence_image(png, "image/png").data).mode == "RGBA"


def test_unreadable_animated_and_oversized_photos_are_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(InvalidImage):
        clean_evidence_image(image_bytes(400, 300)[:200], "image/jpeg")
    out = BytesIO()
    frames = [Image.new("RGB", (20, 20), c) for c in ((255, 0, 0), (0, 255, 0))]
    frames[0].save(out, format="WEBP", save_all=True, append_images=frames[1:])
    with pytest.raises(InvalidImage, match="Animated"):
        clean_evidence_image(out.getvalue(), "image/webp")
    monkeypatch.setattr(images, "MAX_PIXELS", 10_000)
    with pytest.raises(InvalidImage, match="megapixels"):
        clean_evidence_image(image_bytes(200, 100), "image/jpeg")
````

- [ ] **Step 2: Run them and see them fail**

```bash
cd backend && uv run pytest tests/unit/test_evidence_images.py tests/unit/test_agreement_files.py tests/unit/test_documents_s3.py tests/integration/test_evidence_api.py tests/isolation/test_isolation_matrix.py -q
```

Expected: the evidence tests fail at import (no `app.core.evidence_images`, no `app.evidence.files`); the WebP sniff and inline presign tests fail; the matrix's route-coverage test fails on the three unclassified evidence routes once they exist.

- [ ] **Step 3: Implement**

Diff for `backend/app/agreements/files.py`:

````diff
diff --git a/backend/app/agreements/files.py b/backend/app/agreements/files.py
index b821413..e1ddec0 100644
--- a/backend/app/agreements/files.py
+++ b/backend/app/agreements/files.py
@@ -11,6 +11,7 @@ MAX_FILE_BYTES = 20 * 1024 * 1024
 PDF = "application/pdf"
 JPEG = "image/jpeg"
 PNG = "image/png"
+WEBP = "image/webp"  # evidence photos only (spec 8a, D19): agreements never accept it
 DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
 # Unsigned and executed copies: PDF or DOCX. Signed copies: PDF, JPEG or PNG (spec 12).
 ALLOWED_TYPES: dict[str, tuple[str, ...]] = {
@@ -50,6 +51,8 @@ def sniff(data: bytes) -> str | None:
         return JPEG
     if data.startswith(b"\x89PNG\r\n\x1a\n"):
         return PNG
+    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
+        return WEBP
     if data.startswith(b"PK\x03\x04") and _is_docx(data):
         return DOCX
     return None
````

Diff for `backend/app/core/documents.py`:

````diff
diff --git a/backend/app/core/documents.py b/backend/app/core/documents.py
index fef6bee..e13daec 100644
--- a/backend/app/core/documents.py
+++ b/backend/app/core/documents.py
@@ -24,7 +24,13 @@ _MISSING_CODES = frozenset({"NoSuchKey", "404", "AccessDenied", "403"})
 class DocumentStore(Protocol):
     def presign_post(self, key: str, *, max_bytes: int, expires: int = 300) -> PresignedPost: ...
     def presign_get(
-        self, key: str, *, filename: str, content_type: str, expires: int = 300
+        self,
+        key: str,
+        *,
+        filename: str,
+        content_type: str,
+        expires: int = 300,
+        inline: bool = False,
     ) -> str: ...
     async def get(self, key: str, *, max_bytes: int) -> bytes: ...
     async def put(self, key: str, data: bytes, *, content_type: str) -> None: ...
@@ -32,13 +38,15 @@ class DocumentStore(Protocol):
     async def delete(self, key: str) -> None: ...
 
 
-def attachment_header(filename: str) -> str:
-    """Content-Disposition for a download: always an attachment, with an ASCII fallback name
-    and the UTF-8 name (RFC 6266). The name is already sanitised for display."""
+def attachment_header(filename: str, *, inline: bool = False) -> str:
+    """Content-Disposition for a download: an attachment (or, for evidence thumbnails, inline),
+    with an ASCII fallback name and the UTF-8 name (RFC 6266). The name is already sanitised
+    for display."""
     fallback = "".join(
         c if c.isascii() and c.isprintable() and c not in '"\\' else "_" for c in filename
     )
-    return f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{quote(filename, safe='')}"
+    kind = "inline" if inline else "attachment"
+    return f"{kind}; filename=\"{fallback}\"; filename*=UTF-8''{quote(filename, safe='')}"
 
 
 class S3DocumentStore:
@@ -60,7 +68,15 @@ class S3DocumentStore:
         )
         return PresignedPost(url=str(result["url"]), fields=dict(result["fields"]))
 
-    def presign_get(self, key: str, *, filename: str, content_type: str, expires: int = 300) -> str:
+    def presign_get(
+        self,
+        key: str,
+        *,
+        filename: str,
+        content_type: str,
+        expires: int = 300,
+        inline: bool = False,
+    ) -> str:
         return str(
             self._client.generate_presigned_url(
                 "get_object",
@@ -68,7 +84,7 @@ class S3DocumentStore:
                     "Bucket": self._bucket,
                     "Key": key,
                     "ResponseContentType": content_type,
-                    "ResponseContentDisposition": attachment_header(filename),
+                    "ResponseContentDisposition": attachment_header(filename, inline=inline),
                 },
                 ExpiresIn=expires,
             )
````

New file `backend/app/core/evidence_images.py`:

````python
"""Evidence photo cleaning (spec 8a, D19): decode with the listing-photo safeguards, orient,
convert to sRGB and re-encode without any metadata (no GPS position, device make or model,
capture time, embedded thumbnail, ICC profile, XMP or comments). Full detail is kept for
evidence: only the long edge is capped. JPEG and WebP inputs are stored as JPEG, PNG stays PNG;
a small WebP thumbnail is made from the cleaned image."""

from dataclasses import dataclass
from io import BytesIO

from PIL import Image

from app.core.images import THUMB_EDGE, InvalidImage, _clean, _decode, _encode

JPEG = "image/jpeg"
PNG = "image/png"
JPEG_QUALITY = 90
DEFAULT_MAX_EDGE = 4096

__all__ = ["CleanedImage", "InvalidImage", "clean_evidence_image"]


@dataclass(frozen=True)
class CleanedImage:
    data: bytes
    content_type: str  # the stored type: image/jpeg or image/png
    width: int
    height: int
    thumb: bytes  # WebP, at most THUMB_EDGE on the long edge


def _flatten(im: Image.Image) -> Image.Image:
    """JPEG has no transparency: lay a transparent image on white."""
    if im.mode != "RGBA":
        return im
    background = Image.new("RGB", im.size, (255, 255, 255))
    background.paste(im, mask=im.getchannel("A"))
    return background


def clean_evidence_image(
    data: bytes, source_type: str, *, max_edge: int = DEFAULT_MAX_EDGE
) -> CleanedImage:
    """`source_type` is the sniffed type (image/jpeg, image/png or image/webp). Raises
    InvalidImage when the photo cannot be read, is animated or exceeds 40 megapixels."""
    im = _clean(_decode(data))
    im.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)  # never upscales
    out = BytesIO()
    if source_type == PNG:
        im.save(out, format="PNG", optimize=True)
        content_type = PNG
    else:
        _flatten(im).save(out, format="JPEG", quality=JPEG_QUALITY, optimize=True)
        content_type = JPEG
    thumb_im = im.copy()
    thumb_im.thumbnail((THUMB_EDGE, THUMB_EDGE), Image.Resampling.LANCZOS)
    return CleanedImage(
        data=out.getvalue(),
        content_type=content_type,
        width=im.width,
        height=im.height,
        thumb=_encode(thumb_im),
    )
````

New file `backend/app/evidence/files.py`:

````python
"""Evidence files for issues and complaints (spec 8a, section 8), shared with 8b inspections.

A file is uploaded by presigned POST into `incoming/`, bound in Redis to its uploader, the
workspace, the record type and the property (and tenancy) for one hour. Confirm reads at most
10 MB, sniffs the real format, cleans photos (orientation, sRGB, no metadata, long edge capped,
a WebP thumbnail), hashes the cleaned bytes and stores exactly those bytes under `evidence/`,
the prefix the malware scan protects; the original upload is never kept. A confirmed file is
staged until a report or update links it to its record. Downloads are 5-minute links after the
permission check, clean files only. Audit rows hold ids and codes only.
"""

import asyncio
import dataclasses
import hashlib
import json
import uuid
from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import Request
from sqlalchemy import func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.access.resources import require_resource
from app.access.service import audit
from app.agreements.files import JPEG, PDF, PNG, WEBP, display_filename, sniff
from app.agreements.uploads import _scan_result
from app.auth.deps import Ctx
from app.complaints.models import ComplaintUpdate
from app.complaints.resolver import ComplaintResolver
from app.core.documents import DocumentStore
from app.core.errors import Conflict, NotFound, ProblemError
from app.core.evidence_images import InvalidImage, clean_evidence_image
from app.core.media import MediaNotFound, MediaTooLarge
from app.core.scanning import Scanner
from app.evidence.models import MAX_PER_ENTRY, MAX_PER_RECORD, EvidenceFile
from app.evidence.schemas import EvidencePresignIn, EvidencePresignOut, FileLinkOut, FileOut
from app.listings.schemas import PresignedPostOut
from app.viewings.rules import invalid

SOURCE_TYPES = (PDF, JPEG, PNG, WEBP)
IMAGE_TYPES = (JPEG, PNG, WEBP)
THUMB_TYPE = "image/webp"
MAX_DISPLAY_NAME = 200
UPLOAD_TTL_SECONDS = 3600
LINK_SECONDS = 300
TOO_MANY = "You can attach up to 5 files at a time"
RECORD_FULL = "This record already has the maximum of 50 files"
NOT_USABLE = "One of the attached files cannot be used"
WRONG_TYPE = "Attach a photo (JPEG, PNG or WebP) or a PDF"
UNREADABLE = "This photo could not be read. Try a different photo."
TOO_LARGE = "Each file must be 10 MB or smaller"
NOT_FOUND_UPLOAD = "We could not find the uploaded file. Upload it again."
STILL_CHECKING = "This file is still being checked. Try again in a minute."
NOT_ACCEPTED = "This file could not be accepted"
REMOVED = "This file was removed under the retention policy"
FILE_NOT_FOUND = "file not found"


class FileGone(ProblemError):
    """A file that will never be served: infected, failed or purged (spec 7.4: 410)."""

    status, type_, title = 410, "gone", "This file is not available"


@dataclasses.dataclass(frozen=True)
class Staging:
    """What an upload is bound to at presign: the record type, its property and tenancy, and
    the record itself when the file is for an existing issue or complaint."""

    subject_type: str
    property_id: UUID
    tenancy_id: UUID | None = None
    record_id: UUID | None = None


@dataclasses.dataclass(frozen=True)
class FileRow:
    id: UUID
    subject_type: str
    property_id: UUID
    issue_id: UUID | None
    complaint_id: UUID | None
    issue_update_id: UUID | None
    complaint_update_id: UUID | None
    uploaded_by: UUID
    object_key: str
    thumb_key: str | None
    display_filename: str
    content_type: str
    size_bytes: int
    width: int | None
    height: int | None
    scan_status: str
    purged_at: datetime | None

    @property
    def record_id(self) -> UUID | None:
        return self.issue_id if self.subject_type == "issue" else self.complaint_id

    @property
    def update_id(self) -> UUID | None:
        return self.issue_update_id if self.subject_type == "issue" else self.complaint_update_id


_COLUMNS = (
    EvidenceFile.id,
    EvidenceFile.subject_type,
    EvidenceFile.property_id,
    EvidenceFile.issue_id,
    EvidenceFile.complaint_id,
    EvidenceFile.issue_update_id,
    EvidenceFile.complaint_update_id,
    EvidenceFile.uploaded_by,
    EvidenceFile.object_key,
    EvidenceFile.thumb_key,
    EvidenceFile.display_filename,
    EvidenceFile.content_type,
    EvidenceFile.size_bytes,
    EvidenceFile.width,
    EvidenceFile.height,
    EvidenceFile.scan_status,
    EvidenceFile.purged_at,
)


def incoming_key(agency_id: UUID, file_id: UUID) -> str:
    """Where the browser uploads; expired by the bucket's `incoming/` lifecycle rule."""
    return f"incoming/{agency_id}/evidence/{file_id}"


def stored_key(agency_id: UUID, subject_type: str, file_id: UUID) -> str:
    """Server ids only (spec 5.6); the record id is not part of the key, so a staged file
    needs no rename when it is linked."""
    return f"evidence/{agency_id}/{subject_type}/{file_id}"


def _binding_key(file_id: UUID) -> str:
    return f"evidence-upload:{file_id}"


def to_out(f: FileRow) -> FileOut:
    return FileOut(
        id=f.id,
        display_filename=f.display_filename,
        content_type=f.content_type,
        size_bytes=f.size_bytes,
        width=f.width,
        height=f.height,
        scan_status=f.scan_status,
        has_thumbnail=f.thumb_key is not None,
    )


def _record_column(subject_type: str) -> Any:
    return EvidenceFile.issue_id if subject_type == "issue" else EvidenceFile.complaint_id


def _update_column(subject_type: str) -> Any:
    return (
        EvidenceFile.issue_update_id
        if subject_type == "issue"
        else EvidenceFile.complaint_update_id
    )


async def files_of(db: AsyncSession, subject_type: str, record_id: UUID) -> list[FileRow]:
    """Every file linked to one record, oldest first."""
    rows = await db.execute(
        select(*_COLUMNS)
        .where(_record_column(subject_type) == record_id)
        .order_by(EvidenceFile.created_at, EvidenceFile.id)
    )
    return [FileRow(*r) for r in rows]


async def counts_of(db: AsyncSession, subject_type: str, record_ids: list[UUID]) -> dict[UUID, int]:
    """How many files each record has (for list rows)."""
    if not record_ids:
        return {}
    column = _record_column(subject_type)
    rows = await db.execute(
        select(column, func.count()).where(column.in_(record_ids)).group_by(column)
    )
    return {record_id: count for record_id, count in rows}


async def refresh(
    db: AsyncSession, store: DocumentStore, scanner: Scanner, rows: list[FileRow]
) -> list[FileRow]:
    """Read the scan result of pending files once more; the result is recorded once."""
    out = []
    for f in rows:
        if f.scan_status == "pending" and f.purged_at is None:
            result = await _scan_result(scanner, store, f.object_key, label="evidence file")
            if result != "pending":
                await db.execute(
                    update(EvidenceFile)
                    .where(EvidenceFile.id == f.id, EvidenceFile.scan_status == "pending")
                    .values(scan_status=result)
                )
                f = dataclasses.replace(f, scan_status=result)
        out.append(f)
    return out


async def presign(
    ctx: Ctx,
    request: Request,
    store: DocumentStore,
    staging: Staging,
    body: EvidencePresignIn,
) -> EvidencePresignOut:
    """The caller has checked that the person may add files here. The upload is bound to the
    caller and the staging for the confirm call."""
    max_bytes: int = request.app.state.settings.evidence_max_bytes
    if body.size_bytes > max_bytes:
        raise invalid("size_bytes", TOO_LARGE, body.size_bytes)
    file_id = uuid.uuid4()
    post = store.presign_post(incoming_key(ctx.agency_id, file_id), max_bytes=max_bytes)
    await request.app.state.redis.set(
        _binding_key(file_id),
        json.dumps(
            {
                "agency_id": str(ctx.agency_id),
                "user_id": str(ctx.user_id),
                "subject_type": staging.subject_type,
                "property_id": str(staging.property_id),
                "tenancy_id": str(staging.tenancy_id) if staging.tenancy_id else None,
                "record_id": str(staging.record_id) if staging.record_id else None,
                "filename": body.filename,
            }
        ),
        ex=UPLOAD_TTL_SECONDS,
    )
    return EvidencePresignOut(
        file_id=file_id,
        upload=PresignedPostOut(url=post.url, fields=post.fields),
        max_bytes=max_bytes,
    )


async def _clean(request: Request, data: bytes, source_type: str) -> tuple[bytes, str, Any]:
    """(stored bytes, stored type, cleaned image or None). PDFs are stored as uploaded."""
    if source_type == PDF:
        return data, PDF, None
    slots: asyncio.Semaphore = request.app.state.photo_slots
    max_edge: int = request.app.state.settings.evidence_max_edge
    try:
        async with slots:
            cleaned = await asyncio.to_thread(
                clean_evidence_image, data, source_type, max_edge=max_edge
            )
    except InvalidImage as exc:
        raise invalid("file_id", UNREADABLE, None) from exc
    return cleaned.data, cleaned.content_type, cleaned


async def confirm(
    ctx: Ctx, request: Request, store: DocumentStore, scanner: Scanner, file_id: UUID
) -> FileRow:
    """Read the upload once with a size bound, check its real format, clean photos, store the
    cleaned bytes (and the thumbnail) under server keys and record them with their hash and
    scan state. Only the uploader can confirm, once. The caller commits."""
    redis = request.app.state.redis
    raw = await redis.get(_binding_key(file_id))
    bound: dict[str, Any] | None = json.loads(raw) if raw is not None else None
    if (
        bound is None
        or bound["user_id"] != str(ctx.user_id)
        or bound["agency_id"] != str(ctx.agency_id)
    ):
        # Unknown, expired, already confirmed, or asked for by someone else.
        raise invalid("file_id", NOT_FOUND_UPLOAD, None)
    max_bytes: int = request.app.state.settings.evidence_max_bytes
    try:
        data = await store.get(incoming_key(ctx.agency_id, file_id), max_bytes=max_bytes)
    except MediaTooLarge as exc:
        raise invalid("file_id", TOO_LARGE, None) from exc
    except MediaNotFound as exc:
        raise invalid("file_id", NOT_FOUND_UPLOAD, None) from exc
    source_type = sniff(data)
    if source_type not in SOURCE_TYPES:
        raise invalid("file_id", WRONG_TYPE, None)
    stored, content_type, image = await _clean(request, data, source_type)
    # Consume the binding atomically before anything is stored: of two simultaneous or repeated
    # confirms only one gets it, so the stored object cannot be overwritten afterwards.
    if await redis.getdel(_binding_key(file_id)) is None:
        raise invalid("file_id", NOT_FOUND_UPLOAD, None)
    subject_type = str(bound["subject_type"])
    key = stored_key(ctx.agency_id, subject_type, file_id)
    thumb_key = f"{key}.thumb" if image is not None else None
    await store.put(key, stored, content_type=content_type)
    if image is not None and thumb_key is not None:
        await store.put(thumb_key, image.thumb, content_type=THUMB_TYPE)
    name = display_filename(bound["filename"], content_type)[:MAX_DISPLAY_NAME]
    tenancy_id = UUID(bound["tenancy_id"]) if bound["tenancy_id"] else None
    await ctx.db.execute(
        insert(EvidenceFile).values(
            id=file_id,
            agency_id=ctx.agency_id,
            subject_type=subject_type,
            property_id=UUID(bound["property_id"]),
            tenancy_id=tenancy_id,
            uploaded_by=ctx.user_id,
            object_key=key,
            thumb_key=thumb_key,
            display_filename=name,
            content_type=content_type,
            size_bytes=len(stored),
            width=image.width if image is not None else None,
            height=image.height if image is not None else None,
            sha256=hashlib.sha256(stored).hexdigest(),
        )
    )
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action="evidence.upload",
        outcome="allowed",
        target_type=subject_type,
        target_id=bound["record_id"],
        metadata={"file_id": str(file_id), "content_type": content_type},
    )
    row = FileRow(
        id=file_id,
        subject_type=subject_type,
        property_id=UUID(bound["property_id"]),
        issue_id=None,
        complaint_id=None,
        issue_update_id=None,
        complaint_update_id=None,
        uploaded_by=ctx.user_id,
        object_key=key,
        thumb_key=thumb_key,
        display_filename=name,
        content_type=content_type,
        size_bytes=len(stored),
        width=image.width if image is not None else None,
        height=image.height if image is not None else None,
        scan_status="pending",
        purged_at=None,
    )
    return (await refresh(ctx.db, store, scanner, [row]))[0]


async def link(
    ctx: Ctx,
    file_ids: list[UUID],
    *,
    subject_type: str,
    property_id: UUID,
    record_id: UUID,
    update_id: UUID,
) -> int:
    """Link staged files to a record and the update that adds them (spec 7.1): each must be
    the caller's own, staged for the same record type and property, unlinked, not purged, and
    `clean` or `pending`; at most 5 per entry and 50 per record. Returns the number linked."""
    ids = list(dict.fromkeys(file_ids))
    if len(ids) > MAX_PER_ENTRY:
        raise invalid("file_ids", TOO_MANY, None)
    if not ids:
        return 0
    rows = [
        FileRow(*r)
        for r in await ctx.db.execute(
            select(*_COLUMNS).where(EvidenceFile.id.in_(ids)).with_for_update()
        )
    ]
    usable = [
        f
        for f in rows
        if f.uploaded_by == ctx.user_id
        and f.subject_type == subject_type
        and f.property_id == property_id
        and f.issue_id is None
        and f.complaint_id is None
        and f.purged_at is None
        and f.scan_status in ("pending", "clean")
    ]
    if len(usable) != len(ids):
        raise invalid("file_ids", NOT_USABLE, None)
    existing = (
        await ctx.db.execute(select(func.count()).where(_record_column(subject_type) == record_id))
    ).scalar_one()
    if existing + len(ids) > MAX_PER_RECORD:
        raise invalid("file_ids", RECORD_FULL, None)
    await ctx.db.execute(
        update(EvidenceFile)
        .where(EvidenceFile.id.in_(ids))
        .values({_record_column(subject_type): record_id, _update_column(subject_type): update_id})
    )
    return len(ids)


async def _visible_file(ctx: Ctx, file_id: UUID) -> FileRow:
    """The file, if the caller may open it (spec 6.2): staged files only for their uploader;
    linked ones for whoever can see the record, complaint files only at the `full` level, and
    files of internal complaint entries only for the managing side. Anything else is 404."""
    r = (await ctx.db.execute(select(*_COLUMNS).where(EvidenceFile.id == file_id))).one_or_none()
    if r is None:
        raise NotFound(FILE_NOT_FOUND)
    f = FileRow(*r)
    if f.record_id is None:
        if f.uploaded_by != ctx.user_id:
            raise NotFound(FILE_NOT_FOUND)
        return f
    if f.subject_type == "issue":
        try:
            await require_resource(ctx, "issue", f.record_id)
        except NotFound as exc:
            raise NotFound(FILE_NOT_FOUND) from exc
        return f
    if await ComplaintResolver().level(ctx, f.record_id) != "full":
        raise NotFound(FILE_NOT_FOUND)
    if f.complaint_update_id is not None and not ctx.has("complaints.manage"):
        visibility = (
            await ctx.db.execute(
                select(ComplaintUpdate.visibility).where(
                    ComplaintUpdate.id == f.complaint_update_id
                )
            )
        ).scalar_one()
        if visibility != "shared":
            raise NotFound(FILE_NOT_FOUND)
    return f


async def _servable(ctx: Ctx, store: DocumentStore, scanner: Scanner, file_id: UUID) -> FileRow:
    f = await _visible_file(ctx, file_id)
    if f.purged_at is not None:
        raise FileGone(REMOVED)
    f = (await refresh(ctx.db, store, scanner, [f]))[0]
    if f.scan_status == "pending":
        raise Conflict(STILL_CHECKING)
    if f.scan_status != "clean":
        raise FileGone(NOT_ACCEPTED)
    return f


async def download(ctx: Ctx, store: DocumentStore, scanner: Scanner, file_id: UUID) -> FileLinkOut:
    """A 5-minute attachment link to a clean file; every issued link is audited (spec 10.1)."""
    f = await _servable(ctx, store, scanner, file_id)
    url = store.presign_get(
        f.object_key,
        filename=f.display_filename,
        content_type=f.content_type,
        expires=LINK_SECONDS,
    )
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action="evidence.download",
        outcome="allowed",
        target_type=f.subject_type,
        target_id=str(f.record_id) if f.record_id else None,
        metadata={"file_id": str(f.id), "content_type": f.content_type},
    )
    return FileLinkOut(url=url, expires_in=LINK_SECONDS)


async def thumbnail(ctx: Ctx, store: DocumentStore, scanner: Scanner, file_id: UUID) -> FileLinkOut:
    """A 5-minute inline link to a photo's WebP thumbnail once the original is clean. Not
    audited: high volume, and the same content is already shown in the timeline."""
    f = await _servable(ctx, store, scanner, file_id)
    if f.thumb_key is None:
        raise NotFound(FILE_NOT_FOUND)
    stem = f.display_filename.rsplit(".", 1)[0] or "photo"
    url = store.presign_get(
        f.thumb_key,
        filename=f"{stem}.webp",
        content_type=THUMB_TYPE,
        expires=LINK_SECONDS,
        inline=True,
    )
    return FileLinkOut(url=url, expires_in=LINK_SECONDS)
````

New file `backend/app/evidence/router.py`:

````python
from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.auth.deps import Ctx, require
from app.core.documents import DocumentStore, get_documents
from app.evidence import files
from app.evidence.schemas import FileLinkOut, FileOut

router = APIRouter(prefix="/api/v1", tags=["evidence"])
# Everyone who can add to or read an issue or a complaint holds one of these; the file's own
# record decides the rest (spec 6.2).
_evidence = require("issues.view", "complaints.view")


@router.post("/evidence/{file_id}/confirm", response_model=FileOut)
async def confirm_file(
    file_id: UUID,
    request: Request,
    store: DocumentStore = Depends(get_documents),
    ctx: Ctx = Depends(_evidence),
) -> FileOut:
    row = await files.confirm(ctx, request, store, request.app.state.scanner, file_id)
    await ctx.db.commit()
    return files.to_out(row)


@router.get("/evidence/{file_id}/download", response_model=FileLinkOut)
async def download_file(
    file_id: UUID,
    request: Request,
    store: DocumentStore = Depends(get_documents),
    ctx: Ctx = Depends(_evidence),
) -> FileLinkOut:
    out = await files.download(ctx, store, request.app.state.scanner, file_id)
    await ctx.db.commit()
    return out


@router.get("/evidence/{file_id}/thumbnail", response_model=FileLinkOut)
async def file_thumbnail(
    file_id: UUID,
    request: Request,
    store: DocumentStore = Depends(get_documents),
    ctx: Ctx = Depends(_evidence),
) -> FileLinkOut:
    out = await files.thumbnail(ctx, store, request.app.state.scanner, file_id)
    await ctx.db.commit()
    return out
````

New file `backend/app/evidence/schemas.py`:

````python
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.listings.schemas import PresignedPostOut

ScanStatus = Literal["pending", "clean", "infected", "failed"]


class EvidencePresignIn(BaseModel):
    """For a file on an existing issue or complaint (the record is in the path)."""

    filename: str = Field(min_length=1, max_length=255)
    size_bytes: int = Field(ge=1)


class EvidencePresignOut(BaseModel):
    file_id: UUID
    upload: PresignedPostOut
    max_bytes: int


class FileOut(BaseModel):
    """An evidence file as every audience sees it (spec 7.1). `content_type` is the stored,
    cleaned type: WebP photos are stored as JPEG."""

    id: UUID
    display_filename: str
    content_type: str
    size_bytes: int
    width: int | None
    height: int | None
    scan_status: ScanStatus
    has_thumbnail: bool


class FileLinkOut(BaseModel):
    """A 5-minute link (spec 7.3)."""

    url: str
    expires_in: int
````

Diff for `backend/app/main.py`:

````diff
diff --git a/backend/app/main.py b/backend/app/main.py
index 6f9a1b7..7b92174 100644
--- a/backend/app/main.py
+++ b/backend/app/main.py
@@ -30,6 +30,7 @@ from app.core.media import MediaStore, S3MediaStore
 from app.core.middleware import RequestContextMiddleware
 from app.core.redis import build_redis
 from app.core.scanning import build_scanner
+from app.evidence.router import router as evidence_router
 from app.issues.resolver import IssueResolver
 from app.listings.public_router import router as public_listings_router
 from app.listings.resolver import ListingResolver
@@ -144,10 +145,10 @@ def create_app(
     register_resolver("agreement", AgreementResolver())
     app.include_router(messages_router)
     register_resolver("conversation", ConversationResolver())
-    # Issues and complaints (spec 8a): routers come with their tasks; resolvers are shared by
-    # the evidence files of both.
+    # Issues and complaints (spec 8a): the resolvers are shared by the evidence files of both.
     register_resolver("issue", IssueResolver())
     register_resolver("complaint", ComplaintResolver())
+    app.include_router(evidence_router)
     app.include_router(people_router)
     # The notification centre and preferences: own rows only, no resolver.
     app.include_router(notifications_router)
````

- [ ] **Step 4: Run the tests and the gate**

```bash
cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest -q --deselect tests/integration/test_deps.py::test_rotated_token_is_saved_even_if_the_request_is_cancelled
```

Expected: the full backend suite passes.

- [ ] **Step 5: Commit**

```bash
git add backend/app/agreements/files.py backend/app/core/documents.py backend/app/core/evidence_images.py backend/app/evidence/files.py backend/app/evidence/router.py backend/app/evidence/schemas.py backend/app/main.py backend/tests/fakes.py backend/tests/integration/test_evidence_api.py backend/tests/isolation/test_isolation_matrix.py backend/tests/unit/test_agreement_files.py backend/tests/unit/test_documents_s3.py backend/tests/unit/test_evidence_images.py
git commit -m "feat(evidence): photo cleaning, confirm, scanning, downloads and thumbnails" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```

