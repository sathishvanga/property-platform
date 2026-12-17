# Inspections (Sub-project 8b-1) Part 01: Backend foundation and the evidence registry

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Read `2026-12-17-inspections-00-overview.md` first: its Global Constraints, owner decisions, plan-writer notes and shared contracts apply to every task here.

**Spec:** `docs/superpowers/specs/2026-12-17-inspections-design.md` (binding).

### Task B-1: Migration 0018, models, resolver, inspection permissions and settings

Migration `0018_inspections` (revision `"0018"`, down revision `"0017"`) creates `inspection_plans`, `inspections`, `inspection_updates`, `inspection_drafts`, `inspection_reports`, `inspection_acknowledgements`, `inspection_follow_ups` and `inspection_summary_runs` (the last one is used by 8b-2; creating it now keeps 8b-2 free of schema changes), with row-level security (`agency_isolation`, enabled and forced), composite foreign keys, column grants and no `DELETE` for the runtime role. Guard triggers enforce the status transitions, freeze purged rows, freeze published versions except the one-time share and the purge, make acknowledgements insert-only and follow-up completion final; `inspections_text_purge` requires every text column to be blank once purged. `evidence_files` gains `inspection_id` and `captured_at` (the guard widened, the staged index recreated), the counters gain the kind `inspection` (`INS-00001`), the notification checks gain the category, target types and types, and permissions 40 to 43 are granted to their roles (applicants none). The ORM models, the resolver registration and the three settings complete the task. Database tests cover every rule of spec section 15 (Database).

**Files:**

- Modify: `backend/app/cases/models.py`
- Modify: `backend/app/core/config.py`
- Modify: `backend/app/evidence/models.py`
- Create: `backend/app/inspections/__init__.py`
- Create: `backend/app/inspections/models.py`
- Create: `backend/app/inspections/resolver.py`
- Modify: `backend/app/main.py`
- Modify: `backend/app/models_registry.py`
- Create: `backend/migrations/versions/0018_inspections.py`
- Modify: `backend/tests/factories.py`
- Modify: `backend/tests/integration/test_access_schema.py`
- Modify: `backend/tests/integration/test_auth_routes.py`
- Modify: `backend/tests/integration/test_cases_schema.py`
- Create: `backend/tests/integration/test_inspections_schema.py`
- Modify: `backend/tests/integration/test_reference_data.py`

**Interfaces:**

- `app.inspections.models`: `InspectionPlan`, `Inspection`, `InspectionDraft`, `InspectionReport`, `InspectionAcknowledgement`, `InspectionFollowUp`, `InspectionUpdate`, `InspectionSummaryRun`; constants `PURPOSES`, `MOVE_PURPOSES`, `STATUSES`, `OPEN_STATUSES`, `CLOSED_STATUSES`, `INTERVALS = (1, 2, 3, 4, 6, 12)`, `UPDATE_KINDS`, `LANDLORD_KINDS`, `RESPONSES`, `TENANT_PRESENT`, `CONDITIONS`, `SEVERITIES`, `METER_TYPES`, the length limits, `STATUS_LABELS`, `EMPTY_CONTENT`.
- `app.inspections.resolver`: `landlord_of(ctx)`, `tenant_of(ctx)`, `proposed()`, `InspectionResolver` registered under `inspection` (levels `manage`, `landlord`, `tenant`).
- `app.core.config.Settings`: `inspection_retention_years` (6), `inspection_max_files` (200), `inspection_files_per_batch` (10).
- `tests.factories`: `room`, `observation`, `create_inspection`, `create_inspection_update`, `create_inspection_report`, `create_follow_up`, `create_inspection_plan` (used by every later backend task).

- [ ] **Step 1: Write the tests**

Diff for `backend/tests/factories.py`:

````diff
diff --git a/backend/tests/factories.py b/backend/tests/factories.py
index 8281fb5..a367451 100644
--- a/backend/tests/factories.py
+++ b/backend/tests/factories.py
@@ -1186,10 +1186,12 @@ async def create_evidence(
     complaint_id: UUID | None = None,
     issue_update_id: UUID | None = None,
     complaint_update_id: UUID | None = None,
+    inspection_id: UUID | None = None,
     scan_status: str = "clean",
     content_type: str = "image/jpeg",
     display_filename: str = "leak.jpg",
     created_at: datetime | None = None,
+    captured_at: datetime | None = None,
 ) -> UUID:
     """An evidence file row (no object is stored). Images get a thumbnail key."""
     file_id = uuid.uuid4()
@@ -1200,10 +1202,11 @@ async def create_evidence(
             text(
                 "INSERT INTO evidence_files (id, agency_id, subject_type, property_id, "
                 "tenancy_id, issue_id, complaint_id, issue_update_id, complaint_update_id, "
-                "uploaded_by, object_key, thumb_key, display_filename, content_type, size_bytes, "
-                "width, height, sha256, scan_status, created_at) VALUES (:id, :a, :st, :p, :t, "
-                ":i, :c, :iu, :cu, :by, :key, :thumb, :name, :ct, 26, :w, :h, :sha, :scan, "
-                "coalesce(CAST(:at AS timestamptz), now()))"
+                "inspection_id, uploaded_by, object_key, thumb_key, display_filename, "
+                "content_type, size_bytes, width, height, sha256, scan_status, created_at, "
+                "captured_at) VALUES (:id, :a, :st, :p, :t, :i, :c, :iu, :cu, :ins, :by, :key, "
+                ":thumb, :name, :ct, 26, :w, :h, :sha, :scan, "
+                "coalesce(CAST(:at AS timestamptz), now()), :cap)"
             ),
             {
                 "id": file_id,
@@ -1215,6 +1218,7 @@ async def create_evidence(
                 "c": complaint_id,
                 "iu": issue_update_id,
                 "cu": complaint_update_id,
+                "ins": inspection_id,
                 "by": uploaded_by,
                 "key": key,
                 "thumb": f"{key}.thumb" if content_type.startswith("image/") else None,
@@ -1225,6 +1229,297 @@ async def create_evidence(
                 "sha": "a" * 64,
                 "scan": scan_status,
                 "at": created_at,
+                "cap": captured_at,
             },
         )
     return file_id
+
+
+# ---- Inspections (sub-project 8b) ----
+
+
+def room(
+    name: str = "Kitchen",
+    *,
+    condition: str | None = "good",
+    observations: list[dict[str, Any]] | None = None,
+    photo_ids: list[UUID] | None = None,
+    room_id: UUID | None = None,
+) -> dict[str, Any]:
+    """One room of report content (spec 5.5), JSON-ready."""
+    return {
+        "id": str(room_id or uuid.uuid4()),
+        "name": name,
+        "condition": condition,
+        "notes": "",
+        "inventory_changes": "",
+        "photo_ids": [str(p) for p in photo_ids or []],
+        "observations": observations or [],
+    }
+
+
+def observation(
+    text_: str = "Dripping tap",
+    *,
+    severity: str = "minor",
+    follow_up: bool = False,
+    observation_id: UUID | None = None,
+    photo_ids: list[UUID] | None = None,
+) -> dict[str, Any]:
+    return {
+        "id": str(observation_id or uuid.uuid4()),
+        "text": text_,
+        "severity": severity,
+        "follow_up": follow_up,
+        "photo_ids": [str(p) for p in photo_ids or []],
+    }
+
+
+async def create_inspection(
+    engine: AsyncEngine,
+    agency_id: UUID,
+    property_id: UUID,
+    created_by: UUID,
+    *,
+    tenancy_id: UUID | None = None,
+    purpose: str = "routine",
+    purpose_label: str = "",
+    status: str = "scheduled",
+    planned_on: date | None = None,
+    time_from: str | None = None,
+    time_to: str | None = None,
+    notice_message: str = "",
+    requested_by: UUID | None = None,
+    request_note: str = "",
+    preferred_on: date | None = None,
+    tenant_comments_enabled: bool = False,
+    closed_reason: str = "",
+    last_activity_at: datetime | None = None,
+    with_update: bool = True,
+) -> UUID:
+    """An inspection at `status` with its first timeline entry (`requested` or `scheduled`).
+    A scheduled one is planned for today unless `planned_on` is given; a completed one has
+    `completed_at` (its report versions are made with `create_inspection_report`)."""
+    planned = planned_on or (None if status == "requested" else date.today())
+    async with engine.begin() as conn:
+        await _scoped(conn, agency_id)
+        number = await _next_reference(conn, agency_id, "inspection")
+        inspection_id: UUID = (
+            await conn.execute(
+                text(
+                    "INSERT INTO inspections (agency_id, reference_no, property_id, tenancy_id, "
+                    "purpose, purpose_label, status, requested_by, preferred_on, request_note, "
+                    "planned_on, time_from, time_to, notice_message, scheduled_by, "
+                    "tenant_comments_enabled, completed_at, closed_reason, last_activity_at, "
+                    "created_by) VALUES (:a, :n, :p, :t, :pu, :pl, :s, :rb, :pref, :rn, :po, "
+                    "CAST(:tf AS time), CAST(:tt AS time), :msg, "
+                    "CASE WHEN :s <> 'requested' THEN CAST(:by AS uuid) END, :tce, "
+                    "CASE WHEN :s = 'completed' THEN now() END, :cr, "
+                    "coalesce(CAST(:at AS timestamptz), now()), :by) RETURNING id"
+                ),
+                {
+                    "a": agency_id,
+                    "n": number,
+                    "p": property_id,
+                    "t": tenancy_id,
+                    "pu": purpose,
+                    "pl": purpose_label,
+                    "s": status,
+                    "rb": requested_by,
+                    "pref": preferred_on,
+                    "rn": request_note,
+                    "po": planned,
+                    "tf": time_from,
+                    "tt": time_to,
+                    "msg": notice_message,
+                    "tce": tenant_comments_enabled,
+                    "cr": closed_reason,
+                    "at": last_activity_at,
+                    "by": created_by,
+                },
+            )
+        ).scalar_one()
+        if with_update:
+            first = "requested" if requested_by is not None else "scheduled"
+            await conn.execute(
+                text(
+                    "INSERT INTO inspection_updates (agency_id, inspection_id, author_user_id, "
+                    "kind, visibility, planned_on, time_from, time_to) VALUES (:a, :i, :by, :k, "
+                    ":v, :po, CAST(:tf AS time), CAST(:tt AS time))"
+                ),
+                {
+                    "a": agency_id,
+                    "i": inspection_id,
+                    "by": requested_by or created_by,
+                    "k": first,
+                    "v": "landlords" if first == "requested" else "everyone",
+                    "po": planned if first == "scheduled" else None,
+                    "tf": time_from if first == "scheduled" else None,
+                    "tt": time_to if first == "scheduled" else None,
+                },
+            )
+    return inspection_id
+
+
+async def create_inspection_update(
+    engine: AsyncEngine,
+    agency_id: UUID,
+    inspection_id: UUID,
+    author: UUID,
+    *,
+    kind: str = "comment",
+    visibility: str = "everyone",
+    body: str = "Please use the side gate.",
+    response: str | None = None,
+    report_version: int | None = None,
+    created_at: datetime | None = None,
+) -> UUID:
+    """A timeline entry of a kind that needs no visit snapshot (a comment by default)."""
+    async with engine.begin() as conn:
+        await _scoped(conn, agency_id)
+        update_id: UUID = (
+            await conn.execute(
+                text(
+                    "INSERT INTO inspection_updates (agency_id, inspection_id, author_user_id, "
+                    "kind, visibility, response, report_version, body, created_at) VALUES (:a, "
+                    ":i, :by, :k, :v, :r, :rv, :b, coalesce(CAST(:at AS timestamptz), now())) "
+                    "RETURNING id"
+                ),
+                {
+                    "a": agency_id,
+                    "i": inspection_id,
+                    "by": author,
+                    "k": kind,
+                    "v": visibility,
+                    "r": response,
+                    "rv": report_version,
+                    "b": body,
+                    "at": created_at,
+                },
+            )
+        ).scalar_one()
+    return update_id
+
+
+async def create_inspection_report(
+    engine: AsyncEngine,
+    agency_id: UUID,
+    inspection_id: UUID,
+    published_by: UUID,
+    *,
+    version_no: int = 1,
+    rooms: list[dict[str, Any]] | None = None,
+    file_ids: list[UUID] | None = None,
+    shared: bool = False,
+    change_note: str | None = None,
+    conducted_on: date | None = None,
+    attendees: str = "Sam Staff",
+    summary: str = "In good order.",
+    observations_new: int | None = None,
+    published_at: datetime | None = None,
+) -> UUID:
+    """A published report version (the inspection is not changed: make it `completed`)."""
+    content = {"rooms": rooms if rooms is not None else [room()], "meters": []}
+    total = sum(len(r["observations"]) for r in content["rooms"])
+    async with engine.begin() as conn:
+        await _scoped(conn, agency_id)
+        report_id: UUID = (
+            await conn.execute(
+                text(
+                    "INSERT INTO inspection_reports (agency_id, inspection_id, version_no, "
+                    "conducted_on, attendees, tenant_present, summary, content, file_ids, "
+                    "observations_total, observations_new, change_note, published_by, "
+                    "published_at, shared_with_tenants_at, shared_by) VALUES (:a, :i, :v, :c, "
+                    ":att, 'yes', :sum, CAST(:content AS jsonb), CAST(:files AS uuid[]), :tot, "
+                    ":new, :note, :by, coalesce(CAST(:at AS timestamptz), now()), "
+                    "CASE WHEN :sh THEN now() END, CASE WHEN :sh THEN CAST(:by AS uuid) END) "
+                    "RETURNING id"
+                ),
+                {
+                    "a": agency_id,
+                    "i": inspection_id,
+                    "v": version_no,
+                    "c": conducted_on or date.today(),
+                    "att": attendees,
+                    "sum": summary,
+                    "content": json.dumps(content),
+                    "files": [str(f) for f in file_ids or []],
+                    "tot": total,
+                    "new": total if observations_new is None else observations_new,
+                    "note": change_note
+                    if change_note is not None
+                    else ("" if version_no == 1 else "Corrected the kitchen."),
+                    "by": published_by,
+                    "at": published_at,
+                    "sh": shared,
+                },
+            )
+        ).scalar_one()
+    return report_id
+
+
+async def create_follow_up(
+    engine: AsyncEngine,
+    agency_id: UUID,
+    inspection_id: UUID,
+    report_id: UUID,
+    observation_id: UUID,
+    *,
+    done_by: UUID | None = None,
+    created_at: datetime | None = None,
+    done_at: datetime | None = None,
+) -> UUID:
+    """A follow-up, open, or done by `done_by`."""
+    async with engine.begin() as conn:
+        await _scoped(conn, agency_id)
+        follow_up_id: UUID = (
+            await conn.execute(
+                text(
+                    "INSERT INTO inspection_follow_ups (agency_id, inspection_id, report_id, "
+                    "observation_id, status, done_by, done_at, created_at) VALUES (:a, :i, :r, "
+                    ":o, CASE WHEN CAST(:by AS uuid) IS NULL THEN 'open' ELSE 'done' END, :by, "
+                    "CASE WHEN CAST(:by AS uuid) IS NOT NULL "
+                    "THEN coalesce(CAST(:dat AS timestamptz), now()) END, "
+                    "coalesce(CAST(:at AS timestamptz), now())) RETURNING id"
+                ),
+                {
+                    "a": agency_id,
+                    "i": inspection_id,
+                    "r": report_id,
+                    "o": observation_id,
+                    "by": done_by,
+                    "dat": done_at,
+                    "at": created_at,
+                },
+            )
+        ).scalar_one()
+    return follow_up_id
+
+
+async def create_inspection_plan(
+    engine: AsyncEngine,
+    agency_id: UUID,
+    property_id: UUID,
+    updated_by: UUID,
+    *,
+    interval_months: int | None = 3,
+    starts_on: date | None = None,
+    next_due_on: date | None = None,
+) -> None:
+    start = starts_on or (date.today() if interval_months else None)
+    async with engine.begin() as conn:
+        await _scoped(conn, agency_id)
+        await conn.execute(
+            text(
+                "INSERT INTO inspection_plans (agency_id, property_id, interval_months, "
+                "starts_on, next_due_on, updated_by) VALUES (:a, :p, :m, :s, :n, :by)"
+            ),
+            {
+                "a": agency_id,
+                "p": property_id,
+                "m": interval_months,
+                "s": start,
+                "n": next_due_on if next_due_on is not None else start,
+                "by": updated_by,
+            },
+        )
````

Diff for `backend/tests/integration/test_access_schema.py`:

````diff
diff --git a/backend/tests/integration/test_access_schema.py b/backend/tests/integration/test_access_schema.py
index 3cbffaf..1b064b0 100644
--- a/backend/tests/integration/test_access_schema.py
+++ b/backend/tests/integration/test_access_schema.py
@@ -54,7 +54,7 @@ async def test_roles_and_permissions_seeded(migrator_engine: AsyncEngine) -> Non
         "staff.view",
     }
     # agreements.view and agreements.sign: migration 0015; messages.use: migration 0016;
-    # issues and complaints: migration 0017.
+    # issues and complaints: migration 0017; inspections: migration 0018.
     assert set(tenant_perms) == {
         "profile.view",
         "tenancies.view",
@@ -65,6 +65,8 @@ async def test_roles_and_permissions_seeded(migrator_engine: AsyncEngine) -> Non
         "issues.report",
         "complaints.view",
         "complaints.raise",
+        "inspections.view",
+        "inspections.respond",
     }
 
 
````

Diff for `backend/tests/integration/test_auth_routes.py`:

````diff
diff --git a/backend/tests/integration/test_auth_routes.py b/backend/tests/integration/test_auth_routes.py
index 8519d8b..80cb96d 100644
--- a/backend/tests/integration/test_auth_routes.py
+++ b/backend/tests/integration/test_auth_routes.py
@@ -52,6 +52,9 @@ async def test_invited_landlord_logs_in_and_membership_activates(
         "applications.decide",
         "applications.view",
         "complaints.view",
+        "inspections.request",
+        "inspections.respond",
+        "inspections.view",
         "issues.update",
         "issues.view",
         "listings.manage_own",
````

Diff for `backend/tests/integration/test_cases_schema.py`:

````diff
diff --git a/backend/tests/integration/test_cases_schema.py b/backend/tests/integration/test_cases_schema.py
index 24fe29c..b0b4a84 100644
--- a/backend/tests/integration/test_cases_schema.py
+++ b/backend/tests/integration/test_cases_schema.py
@@ -315,7 +315,7 @@ async def test_composite_foreign_keys_refuse_other_agency_records(
         ),
         (
             "INSERT INTO record_counters (agency_id, kind, last_value) "
-            "VALUES (:a, 'inspection', 1)",
+            "VALUES (:a, 'viewing', 1)",
             "record_counters_kind_check",
         ),
     ],
````

New file `backend/tests/integration/test_inspections_schema.py`:

````python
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
            "target_type, target_id) VALUES (:a, :u, 'x.y', 'rent', 'inspection', :i)",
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
````

Diff for `backend/tests/integration/test_reference_data.py`:

````diff
diff --git a/backend/tests/integration/test_reference_data.py b/backend/tests/integration/test_reference_data.py
index 149dad8..e5b898b 100644
--- a/backend/tests/integration/test_reference_data.py
+++ b/backend/tests/integration/test_reference_data.py
@@ -38,6 +38,8 @@ EXPECTED = {
         "issues.manage",
         "complaints.view",
         "complaints.manage",
+        "inspections.view",
+        "inspections.manage",
     },
     "agency_staff": {
         "staff.view",
@@ -62,6 +64,8 @@ EXPECTED = {
         "issues.manage",
         "complaints.view",
         "complaints.manage",
+        "inspections.view",
+        "inspections.manage",
     },
     # properties.manage_own and listings.manage_own: migration 0012.
     "landlord": {
@@ -81,8 +85,12 @@ EXPECTED = {
         "issues.view",
         "issues.update",
         "complaints.view",
+        "inspections.view",
+        "inspections.request",
+        "inspections.respond",
     },
-    # agreements.*: migration 0015; messages.use: migration 0016; issues and complaints: 0017.
+    # agreements.*: migration 0015; messages.use: migration 0016; issues and complaints: 0017;
+    # inspections: 0018.
     "tenant": {
         "profile.view",
         "tenancies.view",
@@ -93,6 +101,8 @@ EXPECTED = {
         "issues.report",
         "complaints.view",
         "complaints.raise",
+        "inspections.view",
+        "inspections.respond",
     },
     # viewings.*: migration 0014.
     "applicant": {
@@ -132,6 +142,8 @@ EXPECTED = {
         "issues.manage",
         "complaints.view",
         "complaints.manage",
+        "inspections.view",
+        "inspections.manage",
     },
     # Migration 0013: the platform operator (never a membership role).
     "platform_operator": {
````

- [ ] **Step 2: Run them and see them fail**

```bash
cd backend && uv run pytest tests/integration/test_inspections_schema.py tests/integration/test_access_schema.py tests/integration/test_cases_schema.py tests/integration/test_reference_data.py tests/integration/test_auth_routes.py -q
```

Expected: 8 failed, 39 passed and 170 errors in the verified run: the new schema tests and the inspection factories reach tables, columns, checks and permissions that migration 0018 has not created yet (the errors are fixtures failing on the missing tables).

- [ ] **Step 3: Implement**

Diff for `backend/app/cases/models.py`:

````diff
diff --git a/backend/app/cases/models.py b/backend/app/cases/models.py
index d1ef8f4..21cdb6a 100644
--- a/backend/app/cases/models.py
+++ b/backend/app/cases/models.py
@@ -6,8 +6,8 @@ from sqlalchemy.orm import Mapped, mapped_column
 
 from app.access.models import Base
 
-# Reference kinds and their prefixes (spec D9); 8b adds inspections with the check constraint.
-REFERENCE_PREFIXES = {"issue": "ISS", "complaint": "CMP"}
+# Reference kinds and their prefixes (spec 8a D9, 8b D21), with the check constraint.
+REFERENCE_PREFIXES = {"issue": "ISS", "complaint": "CMP", "inspection": "INS"}
 
 
 class RecordCounter(Base):
````

Diff for `backend/app/core/config.py`:

````diff
diff --git a/backend/app/core/config.py b/backend/app/core/config.py
index c6d5fa9..6a7894b 100644
--- a/backend/app/core/config.py
+++ b/backend/app/core/config.py
@@ -89,6 +89,12 @@ class Settings(BaseSettings):
     evidence_max_edge: int = Field(4096, ge=400, le=8192)
     issue_retention_years: int = Field(6, ge=1, le=50)
     complaint_retention_years: int = Field(6, ge=1, le=50)
+    # Inspections (spec 8b, section 5.12): how long inspections are kept after the tenancy ends
+    # (or after the last activity without a tenancy), and the photo and file limits per
+    # inspection and per attach call. Rate limits reuse the two case settings above.
+    inspection_retention_years: int = Field(6, ge=1, le=50)
+    inspection_max_files: int = Field(200, ge=1, le=1000)
+    inspection_files_per_batch: int = Field(10, ge=1, le=50)
 
     db_pool_size: int = Field(5, ge=1, le=50)
     db_max_overflow: int = Field(5, ge=0, le=50)
````

Diff for `backend/app/evidence/models.py`:

````diff
diff --git a/backend/app/evidence/models.py b/backend/app/evidence/models.py
index ed2fb83..d74f37a 100644
--- a/backend/app/evidence/models.py
+++ b/backend/app/evidence/models.py
@@ -7,8 +7,8 @@ from sqlalchemy.orm import Mapped, mapped_column
 
 from app.access.models import Base
 
-# Record types evidence can belong to (spec D18); 8b widens to `inspection`.
-SUBJECT_TYPES = ("issue", "complaint")
+# Record types evidence can belong to (spec 8a D18, 8b D15).
+SUBJECT_TYPES = ("issue", "complaint", "inspection")
 STORED_TYPES = ("application/pdf", "image/jpeg", "image/png")
 SCAN_STATUSES = ("pending", "clean", "infected", "failed")
 MAX_PER_ENTRY = 5
@@ -36,6 +36,9 @@ class EvidenceFile(Base):
             ["agency_id", "complaint_update_id"],
             ["complaint_updates.agency_id", "complaint_updates.id"],
         ),
+        ForeignKeyConstraint(
+            ["agency_id", "inspection_id"], ["inspections.agency_id", "inspections.id"]
+        ),
     )
     id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
     agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
@@ -46,6 +49,7 @@ class EvidenceFile(Base):
     complaint_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
     issue_update_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
     complaint_update_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
+    inspection_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
     uploaded_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
     object_key: Mapped[str] = mapped_column(Text, unique=True)
     thumb_key: Mapped[str | None] = mapped_column(Text, unique=True)
@@ -57,4 +61,6 @@ class EvidenceFile(Base):
     sha256: Mapped[str] = mapped_column(Text)
     scan_status: Mapped[str] = mapped_column(Text, server_default="pending")
     purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
+    # The device capture time of an inspection photo, read before cleaning (spec 8b, D15).
+    captured_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
     created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
````

New file `backend/app/inspections/__init__.py` (empty file):

````python
````

New file `backend/app/inspections/models.py`:

````python
import uuid
from datetime import date, datetime, time
from typing import Any

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    Text,
    Time,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.access.models import Base

# Spec D2, D3, D6, D9 and sections 5.2 to 5.8.
PURPOSES = ("routine", "check_in", "check_out", "other")
MOVE_PURPOSES = ("check_in", "check_out")
STATUSES = ("requested", "scheduled", "completed", "cancelled", "missed")
OPEN_STATUSES = ("requested", "scheduled")
CLOSED_STATUSES = ("completed", "cancelled", "missed")
INTERVALS = (1, 2, 3, 4, 6, 12)
UPDATE_KINDS = (
    "requested",
    "scheduled",
    "rescheduled",
    "response",
    "declined",
    "cancelled",
    "missed",
    "published",
    "shared",
    "comment",
    "comments_setting",
    "follow_up_done",
    "issue_created",
)
# Spec 5.3: entries the tenants of the tenancy never see.
LANDLORD_KINDS = ("requested", "declined", "missed", "published", "follow_up_done", "issue_created")
RESPONSES = ("suits", "another_time")
TENANT_PRESENT = ("yes", "no", "not_recorded")
CONDITIONS = ("good", "fair", "poor", "not_inspected")
SEVERITIES = ("info", "minor", "attention", "urgent")
METER_TYPES = ("electricity", "gas", "water", "heat", "other")
MAX_LABEL = 80
MAX_NOTE = 1000
MAX_MESSAGE = 2000
MAX_ATTENDEES = 500
MAX_SUMMARY = 5000
EMPTY_CONTENT: dict[str, Any] = {"rooms": [], "meters": []}


def _fk(columns: list[str], table: str) -> ForeignKeyConstraint:
    return ForeignKeyConstraint(["agency_id", *columns], [f"{table}.agency_id", f"{table}.id"])


class InspectionPlan(Base):
    """How often a property should be inspected (spec 5.1): produces a due date only."""

    __tablename__ = "inspection_plans"
    __table_args__ = (_fk(["property_id"], "properties"),)
    agency_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agencies.id"), primary_key=True
    )
    property_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    interval_months: Mapped[int | None] = mapped_column(Integer)
    starts_on: Mapped[date | None] = mapped_column(Date)
    next_due_on: Mapped[date | None] = mapped_column(Date)
    updated_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Inspection(Base):
    __tablename__ = "inspections"
    __table_args__ = (_fk(["property_id"], "properties"), _fk(["tenancy_id"], "tenancies"))
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("agencies.id"))
    reference_no: Mapped[int] = mapped_column(Integer)
    property_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    tenancy_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    purpose: Mapped[str] = mapped_column(Text)
    purpose_label: Mapped[str] = mapped_column(Text, server_default="")
    status: Mapped[str] = mapped_column(Text)
    requested_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    preferred_on: Mapped[date | None] = mapped_column(Date)
    request_note: Mapped[str] = mapped_column(Text, server_default="")
    planned_on: Mapped[date | None] = mapped_column(Date)
    time_from: Mapped[time | None] = mapped_column(Time)
    time_to: Mapped[time | None] = mapped_column(Time)
    notice_message: Mapped[str] = mapped_column(Text, server_default="")
    scheduled_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    tenant_comments_enabled: Mapped[bool] = mapped_column(Boolean, server_default="false")
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_reason: Mapped[str] = mapped_column(Text, server_default="")
    last_activity_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class InspectionDraft(Base):
    """The managing side's working copy of the next report version (spec 5.4)."""

    __tablename__ = "inspection_drafts"
    __table_args__ = (_fk(["inspection_id"], "inspections"),)
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    inspection_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    revision: Mapped[int] = mapped_column(Integer, server_default="1")
    conducted_on: Mapped[date | None] = mapped_column(Date)
    attendees: Mapped[str] = mapped_column(Text, server_default="")
    tenant_present: Mapped[str] = mapped_column(Text, server_default="not_recorded")
    summary: Mapped[str] = mapped_column(Text, server_default="")
    content: Mapped[dict[str, Any]] = mapped_column(JSONB)
    file_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(UUID(as_uuid=True)))
    updated_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class InspectionReport(Base):
    """A published report version (spec 5.6): never changed, only blanked by retention."""

    __tablename__ = "inspection_reports"
    __table_args__ = (_fk(["inspection_id"], "inspections"),)
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    inspection_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    version_no: Mapped[int] = mapped_column(Integer)
    conducted_on: Mapped[date] = mapped_column(Date)
    attendees: Mapped[str] = mapped_column(Text, server_default="")
    tenant_present: Mapped[str] = mapped_column(Text)
    summary: Mapped[str] = mapped_column(Text, server_default="")
    content: Mapped[dict[str, Any]] = mapped_column(JSONB)
    file_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(UUID(as_uuid=True)))
    observations_total: Mapped[int] = mapped_column(Integer)
    observations_new: Mapped[int] = mapped_column(Integer)
    change_note: Mapped[str] = mapped_column(Text, server_default="")
    published_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    published_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    shared_with_tenants_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    shared_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class InspectionAcknowledgement(Base):
    """ "I have read this report version" (spec 5.7, D13): insert only."""

    __tablename__ = "inspection_acknowledgements"
    __table_args__ = (_fk(["report_id"], "inspection_reports"),)
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    report_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), primary_key=True
    )
    acknowledged_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class InspectionFollowUp(Base):
    """An action for an observation flagged "Needs follow-up" (spec 5.8, D16). The observation
    itself is read from the report version that raised it."""

    __tablename__ = "inspection_follow_ups"
    __table_args__ = (
        _fk(["inspection_id"], "inspections"),
        _fk(["report_id"], "inspection_reports"),
        _fk(["issue_id"], "issues"),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    inspection_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    report_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    observation_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    status: Mapped[str] = mapped_column(Text, server_default="open")
    done_note: Mapped[str] = mapped_column(Text, server_default="")
    done_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    issue_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class InspectionUpdate(Base):
    """One timeline entry (spec 5.3)."""

    __tablename__ = "inspection_updates"
    __table_args__ = (
        _fk(["inspection_id"], "inspections"),
        _fk(["follow_up_id"], "inspection_follow_ups"),
        _fk(["issue_id"], "issues"),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    inspection_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    author_user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    kind: Mapped[str] = mapped_column(Text)
    visibility: Mapped[str] = mapped_column(Text)
    planned_on: Mapped[date | None] = mapped_column(Date)
    time_from: Mapped[time | None] = mapped_column(Time)
    time_to: Mapped[time | None] = mapped_column(Time)
    response: Mapped[str | None] = mapped_column(Text)
    report_version: Mapped[int | None] = mapped_column(Integer)
    comments_enabled: Mapped[bool | None] = mapped_column(Boolean)
    follow_up_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    issue_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    body: Mapped[str] = mapped_column(Text, server_default="")
    blanked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class InspectionSummaryRun(Base):
    """One monthly summary sent per workspace and month (spec 5.9; sent by 8b-2)."""

    __tablename__ = "inspection_summary_runs"
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("agencies.id"))
    period: Mapped[date] = mapped_column(Date)
    recipients: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
````

New file `backend/app/inspections/resolver.py`:

````python
from typing import Literal
from uuid import UUID

from sqlalchemy import Select, and_, or_, select

from app.auth.deps import Ctx
from app.inspections.models import Inspection
from app.properties.models import PropertyLandlord
from app.tenancies.models import TenancyTenant

Level = Literal["manage", "landlord", "tenant"]


def landlord_of(ctx: Ctx) -> Select[tuple[UUID]]:
    return select(PropertyLandlord.property_id).where(PropertyLandlord.user_id == ctx.user_id)


def tenant_of(ctx: Ctx) -> Select[tuple[UUID]]:
    return select(TenancyTenant.tenancy_id).where(TenancyTenant.user_id == ctx.user_id)


class InspectionResolver:
    """A level, not just yes or no (spec 6.1): `manage` for holders of `inspections.manage`,
    `landlord` for a landlord of the property, `tenant` for someone on the inspection's tenancy
    once it is no longer a request, none (404) otherwise. Read on every request, so a removed
    tenant or landlord loses access at once."""

    def visible_ids(self, ctx: Ctx) -> Select[tuple[UUID]] | None:
        if ctx.has("inspections.manage"):
            return None
        return select(Inspection.id).where(
            or_(
                Inspection.property_id.in_(landlord_of(ctx)),
                and_(
                    Inspection.tenancy_id.in_(tenant_of(ctx)),
                    Inspection.status != "requested",
                ),
            )
        )

    async def can_see(self, ctx: Ctx, resource_id: UUID) -> bool:
        return await self.level(ctx, resource_id) is not None

    async def level(self, ctx: Ctx, resource_id: UUID) -> Level | None:
        stmt = select(Inspection.id).where(Inspection.id == resource_id)
        if ctx.has("inspections.manage"):
            return "manage" if (await ctx.db.execute(stmt)).first() is not None else None
        landlord = Inspection.property_id.in_(landlord_of(ctx))
        if (await ctx.db.execute(stmt.where(landlord))).first() is not None:
            return "landlord"
        tenant = and_(Inspection.tenancy_id.in_(tenant_of(ctx)), Inspection.status != "requested")
        if (await ctx.db.execute(stmt.where(tenant))).first() is not None:
            return "tenant"
        return None
````

Diff for `backend/app/main.py`:

````diff
diff --git a/backend/app/main.py b/backend/app/main.py
index 9088bb7..7f390ba 100644
--- a/backend/app/main.py
+++ b/backend/app/main.py
@@ -33,6 +33,7 @@ from app.core.middleware import RequestContextMiddleware
 from app.core.redis import build_redis
 from app.core.scanning import build_scanner
 from app.evidence.router import router as evidence_router
+from app.inspections.resolver import InspectionResolver
 from app.issues.resolver import IssueResolver
 from app.issues.router import router as issues_router
 from app.listings.public_router import router as public_listings_router
@@ -154,6 +155,8 @@ def create_app(
     app.include_router(complaints_router)
     register_resolver("issue", IssueResolver())
     register_resolver("complaint", ComplaintResolver())
+    # Inspections (spec 8b): their evidence files use the same router.
+    register_resolver("inspection", InspectionResolver())
     app.include_router(evidence_router)
     app.include_router(people_router)
     # The notification centre and preferences: own rows only, no resolver.
````

Diff for `backend/app/models_registry.py`:

````diff
diff --git a/backend/app/models_registry.py b/backend/app/models_registry.py
index 623d47c..a434f51 100644
--- a/backend/app/models_registry.py
+++ b/backend/app/models_registry.py
@@ -10,6 +10,7 @@ from app.applications import models as applications_models
 from app.cases import models as cases_models
 from app.complaints import models as complaints_models
 from app.evidence import models as evidence_models
+from app.inspections import models as inspections_models
 from app.issues import models as issues_models
 from app.listings import models as listings_models
 from app.marketplace import models as marketplace_models
@@ -27,6 +28,7 @@ __all__ = [
     "cases_models",
     "complaints_models",
     "evidence_models",
+    "inspections_models",
     "issues_models",
     "listings_models",
     "marketplace_models",
````

New file `backend/migrations/versions/0018_inspections.py`:

````python
"""inspections: per-property plans, inspections and their timeline, report drafts, immutable
report versions, acknowledgements, follow-up actions and monthly summary runs; inspection
evidence (the subject type, its record column and the photo capture time); the widened counter
and notification checks; the four inspection permissions

The downgrade is for development only: it deletes inspection evidence rows, whose objects stay
in storage until the bucket lifecycle or a manual clean.

Revision ID: 0018
Revises: 0017
"""

from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None

AGENCY = "nullif(current_setting('app.agency_id', true), '')::uuid"
# Agency-owned tables (Foundation rules): row-level security enabled and forced.
AGENCY_TABLES = (
    "inspection_plans",
    "inspections",
    "inspection_drafts",
    "inspection_reports",
    "inspection_acknowledgements",
    "inspection_follow_ups",
    "inspection_updates",
    "inspection_summary_runs",
)
INSPECTION_PERMISSIONS = (
    "inspections.view",
    "inspections.manage",
    "inspections.request",
    "inspections.respond",
)
# Spec section 5.11. owner_landlord is listed explicitly: migration 0011 copied the agency
# admin's permissions once and does not follow later additions. Applicants get none.
ROLE_GRANTS = {
    "inspections.view": ("agency_admin", "agency_staff", "owner_landlord", "landlord", "tenant"),
    "inspections.manage": ("agency_admin", "agency_staff", "owner_landlord"),
    "inspections.request": ("landlord",),
    "inspections.respond": ("landlord", "tenant"),
}
PERMISSION_ROWS = (
    (
        40,
        "inspections.view",
        "See inspections of your properties, or of your tenancy and the reports shared with you",
    ),
    (
        41,
        "inspections.manage",
        "Act as the managing side for inspections: plans, scheduling, reports, sharing, "
        "follow-ups",
    ),
    (42, "inspections.request", "Request an inspection of a property you are a landlord of"),
    (
        43,
        "inspections.respond",
        "Reply to proposed visits, acknowledge and comment on reports shared with you",
    ),
)
PURPOSES = "'routine', 'check_in', 'check_out', 'other'"
STATUSES = "'requested', 'scheduled', 'completed', 'cancelled', 'missed'"
UPDATE_KINDS = (
    "'requested', 'scheduled', 'rescheduled', 'response', 'declined', 'cancelled', 'missed', "
    "'published', 'shared', 'comment', 'comments_setting', 'follow_up_done', 'issue_created'"
)
EMPTY_CONTENT = """'{"rooms": [], "meters": []}'::jsonb"""
# Spec 5.10: the 0016 and 0017 checks widened.
OLD_KINDS = "'issue', 'complaint'"
NEW_KINDS = "'issue', 'complaint', 'inspection'"
OLD_SUBJECTS = "'issue', 'complaint'"
NEW_SUBJECTS = "'issue', 'complaint', 'inspection'"
OLD_CATEGORIES = "'agreements', 'messages', 'issues', 'complaints'"
NEW_CATEGORIES = "'agreements', 'messages', 'issues', 'complaints', 'inspections'"
OLD_TARGETS = "'agreement', 'conversation', 'issue', 'complaint'"
NEW_TARGETS = (
    "'agreement', 'conversation', 'issue', 'complaint', 'inspection', 'inspection_summary'"
)

# The 0017 evidence guard, restored by the downgrade.
EVIDENCE_GUARD_0017 = """
    CREATE OR REPLACE FUNCTION evidence_files_guard() RETURNS trigger LANGUAGE plpgsql AS $fn$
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
"""
# 0018 adds: the inspection link is set once and the capture time never changes.
EVIDENCE_GUARD_0018 = EVIDENCE_GUARD_0017.replace(
    """         OR (NEW.complaint_update_id IS DISTINCT FROM OLD.complaint_update_id
             AND OLD.complaint_update_id IS NOT NULL) THEN""",
    """         OR (NEW.complaint_update_id IS DISTINCT FROM OLD.complaint_update_id
             AND OLD.complaint_update_id IS NOT NULL)
         OR (NEW.inspection_id IS DISTINCT FROM OLD.inspection_id
             AND OLD.inspection_id IS NOT NULL) THEN""",
).replace(
    """      IF OLD.purged_at IS NOT NULL AND NEW.purged_at""",
    """      IF NEW.captured_at IS DISTINCT FROM OLD.captured_at THEN
        RAISE EXCEPTION 'evidence capture time never changes' USING ERRCODE = 'check_violation';
      END IF;
      IF OLD.purged_at IS NOT NULL AND NEW.purged_at""",
)
EVIDENCE_SUBJECT_0017 = """
    ALTER TABLE evidence_files ADD CONSTRAINT evidence_subject CHECK (
      (subject_type = 'issue' OR (issue_id IS NULL AND issue_update_id IS NULL))
      AND (subject_type = 'complaint' OR (complaint_id IS NULL AND complaint_update_id IS NULL))
      AND (issue_update_id IS NULL OR issue_id IS NOT NULL)
      AND (complaint_update_id IS NULL OR complaint_id IS NOT NULL)
    )
"""
EVIDENCE_SUBJECT_0018 = """
    ALTER TABLE evidence_files ADD CONSTRAINT evidence_subject CHECK (
      (subject_type = 'issue' OR (issue_id IS NULL AND issue_update_id IS NULL))
      AND (subject_type = 'complaint' OR (complaint_id IS NULL AND complaint_update_id IS NULL))
      AND (subject_type = 'inspection' OR (inspection_id IS NULL AND captured_at IS NULL))
      AND (issue_update_id IS NULL OR issue_id IS NOT NULL)
      AND (complaint_update_id IS NULL OR complaint_id IS NOT NULL)
    )
"""


def _check(table: str, column: str, values: str) -> list[str]:
    return [
        f"ALTER TABLE {table} DROP CONSTRAINT {table}_{column}_check",
        f"ALTER TABLE {table} ADD CONSTRAINT {table}_{column}_check CHECK ({column} IN ({values}))",
    ]


UPGRADE = [
    # --- Plans (spec 5.1): a setting, not a record, so no guard; every change is audited -------
    """
    CREATE TABLE inspection_plans (
      agency_id uuid NOT NULL REFERENCES agencies (id),
      property_id uuid NOT NULL,
      interval_months integer CHECK (interval_months IN (1, 2, 3, 4, 6, 12)),
      starts_on date,
      next_due_on date,
      updated_by uuid NOT NULL REFERENCES users (id),
      updated_at timestamptz NOT NULL DEFAULT now(),
      PRIMARY KEY (agency_id, property_id),
      FOREIGN KEY (agency_id, property_id) REFERENCES properties (agency_id, id),
      CONSTRAINT inspection_plans_start CHECK ((interval_months IS NULL) = (starts_on IS NULL)),
      CONSTRAINT inspection_plans_due CHECK (interval_months IS NOT NULL OR next_due_on IS NULL)
    )
    """,
    """
    CREATE INDEX inspection_plans_due_idx ON inspection_plans (agency_id, next_due_on)
      WHERE next_due_on IS NOT NULL
    """,
    # --- Inspections (spec 5.2) --------------------------------------------------------------
    f"""
    CREATE TABLE inspections (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL REFERENCES agencies (id),
      reference_no integer NOT NULL CHECK (reference_no >= 1),
      property_id uuid NOT NULL,
      tenancy_id uuid,
      purpose text NOT NULL CHECK (purpose IN ({PURPOSES})),
      purpose_label text NOT NULL DEFAULT '',
      status text NOT NULL CHECK (status IN ({STATUSES})),
      requested_by uuid REFERENCES users (id),
      preferred_on date,
      request_note text NOT NULL DEFAULT '' CHECK (char_length(request_note) <= 1000),
      planned_on date,
      time_from time,
      time_to time,
      notice_message text NOT NULL DEFAULT '' CHECK (char_length(notice_message) <= 2000),
      scheduled_by uuid REFERENCES users (id),
      tenant_comments_enabled boolean NOT NULL DEFAULT false,
      completed_at timestamptz,
      closed_reason text NOT NULL DEFAULT '' CHECK (char_length(closed_reason) <= 1000),
      last_activity_at timestamptz NOT NULL,
      purged_at timestamptz,
      created_by uuid NOT NULL REFERENCES users (id),
      created_at timestamptz NOT NULL DEFAULT now(),
      updated_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (agency_id, id),
      UNIQUE (agency_id, reference_no),
      FOREIGN KEY (agency_id, property_id) REFERENCES properties (agency_id, id),
      FOREIGN KEY (agency_id, tenancy_id) REFERENCES tenancies (agency_id, id),
      CONSTRAINT inspections_tenancy_purpose CHECK (
        purpose NOT IN ('check_in', 'check_out') OR tenancy_id IS NOT NULL
      ),
      CONSTRAINT inspections_completed CHECK ((status = 'completed') = (completed_at IS NOT NULL)),
      CONSTRAINT inspections_planned CHECK (
        status IN ('requested', 'cancelled') OR planned_on IS NOT NULL
      ),
      CONSTRAINT inspections_window CHECK (
        (time_from IS NULL) = (time_to IS NULL) AND (time_from IS NULL OR time_to > time_from)
      ),
      CONSTRAINT inspections_purpose_label CHECK (
        (purged_at IS NULL AND purpose = 'other' AND char_length(purpose_label) BETWEEN 1 AND 80)
        OR ((purged_at IS NOT NULL OR purpose <> 'other') AND purpose_label = '')
      ),
      CONSTRAINT inspections_text_purge CHECK (
        purged_at IS NULL
        OR (notice_message = '' AND request_note = '' AND closed_reason = ''
            AND purpose_label = '')
      )
    )
    """,
    """
    CREATE UNIQUE INDEX inspections_one_open_move ON inspections (tenancy_id, purpose)
      WHERE purpose IN ('check_in', 'check_out') AND status IN ('requested', 'scheduled')
    """,
    "CREATE INDEX inspections_agency_status_idx ON inspections (agency_id, status, planned_on)",
    "CREATE INDEX inspections_property_idx ON inspections (property_id, planned_on DESC)",
    "CREATE INDEX inspections_tenancy_idx ON inspections (tenancy_id)",
    """
    CREATE INDEX inspections_completed_idx ON inspections (completed_at)
      WHERE completed_at IS NOT NULL
    """,
    # --- Drafts (spec 5.4): the managing side's working copy ---------------------------------
    f"""
    CREATE TABLE inspection_drafts (
      agency_id uuid NOT NULL,
      inspection_id uuid NOT NULL,
      revision integer NOT NULL DEFAULT 1 CHECK (revision >= 1),
      conducted_on date,
      attendees text NOT NULL DEFAULT '' CHECK (char_length(attendees) <= 500),
      tenant_present text NOT NULL DEFAULT 'not_recorded'
        CHECK (tenant_present IN ('yes', 'no', 'not_recorded')),
      summary text NOT NULL DEFAULT '' CHECK (char_length(summary) <= 5000),
      content jsonb NOT NULL DEFAULT {EMPTY_CONTENT},
      file_ids uuid[] NOT NULL DEFAULT '{{}}',
      updated_by uuid NOT NULL REFERENCES users (id),
      updated_at timestamptz NOT NULL DEFAULT now(),
      purged_at timestamptz,
      PRIMARY KEY (agency_id, inspection_id),
      FOREIGN KEY (agency_id, inspection_id) REFERENCES inspections (agency_id, id),
      CONSTRAINT inspection_drafts_text_purge CHECK (
        purged_at IS NULL
        OR (attendees = '' AND summary = '' AND content = {EMPTY_CONTENT}
            AND file_ids = '{{}}')
      )
    )
    """,
    "CREATE INDEX inspection_drafts_files_idx ON inspection_drafts USING gin (file_ids)",
    # --- Report versions (spec 5.6): immutable once published --------------------------------
    f"""
    CREATE TABLE inspection_reports (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL,
      inspection_id uuid NOT NULL,
      version_no integer NOT NULL CHECK (version_no >= 1),
      conducted_on date NOT NULL,
      attendees text NOT NULL DEFAULT '' CHECK (char_length(attendees) <= 500),
      tenant_present text NOT NULL CHECK (tenant_present IN ('yes', 'no', 'not_recorded')),
      summary text NOT NULL DEFAULT '' CHECK (char_length(summary) <= 5000),
      content jsonb NOT NULL,
      file_ids uuid[] NOT NULL DEFAULT '{{}}',
      observations_total integer NOT NULL CHECK (observations_total >= 0),
      observations_new integer NOT NULL,
      change_note text NOT NULL DEFAULT '' CHECK (char_length(change_note) <= 1000),
      published_by uuid NOT NULL REFERENCES users (id),
      published_at timestamptz NOT NULL DEFAULT now(),
      shared_with_tenants_at timestamptz,
      shared_by uuid REFERENCES users (id),
      purged_at timestamptz,
      UNIQUE (agency_id, id),
      UNIQUE (inspection_id, version_no),
      UNIQUE (agency_id, inspection_id, version_no),
      FOREIGN KEY (agency_id, inspection_id) REFERENCES inspections (agency_id, id),
      CONSTRAINT inspection_reports_observations CHECK (
        observations_new BETWEEN 0 AND observations_total
      ),
      CONSTRAINT inspection_reports_shared CHECK (
        (shared_with_tenants_at IS NULL) = (shared_by IS NULL)
      ),
      CONSTRAINT inspection_reports_change_note CHECK (
        purged_at IS NOT NULL
        OR (version_no = 1 AND change_note = '')
        OR (version_no >= 2 AND char_length(change_note) >= 1)
      ),
      CONSTRAINT inspection_reports_text_purge CHECK (
        purged_at IS NULL
        OR (attendees = '' AND summary = '' AND change_note = '' AND content = {EMPTY_CONTENT}
            AND file_ids = '{{}}')
      )
    )
    """,
    "CREATE INDEX inspection_reports_files_idx ON inspection_reports USING gin (file_ids)",
    "CREATE INDEX inspection_reports_published_idx ON inspection_reports (published_at)",
    # --- Acknowledgements (spec 5.7): insert only ---------------------------------------------
    """
    CREATE TABLE inspection_acknowledgements (
      agency_id uuid NOT NULL,
      report_id uuid NOT NULL,
      user_id uuid NOT NULL REFERENCES users (id),
      acknowledged_at timestamptz NOT NULL DEFAULT now(),
      PRIMARY KEY (agency_id, report_id, user_id),
      FOREIGN KEY (agency_id, report_id) REFERENCES inspection_reports (agency_id, id)
    )
    """,
    # --- Follow-up actions (spec 5.8) ---------------------------------------------------------
    """
    CREATE TABLE inspection_follow_ups (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL,
      inspection_id uuid NOT NULL,
      report_id uuid NOT NULL,
      observation_id uuid NOT NULL,
      status text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'done')),
      done_note text NOT NULL DEFAULT '' CHECK (char_length(done_note) <= 1000),
      done_by uuid REFERENCES users (id),
      done_at timestamptz,
      issue_id uuid,
      created_at timestamptz NOT NULL DEFAULT now(),
      purged_at timestamptz,
      UNIQUE (agency_id, id),
      UNIQUE (inspection_id, observation_id),
      FOREIGN KEY (agency_id, inspection_id) REFERENCES inspections (agency_id, id),
      FOREIGN KEY (agency_id, report_id) REFERENCES inspection_reports (agency_id, id),
      FOREIGN KEY (agency_id, issue_id) REFERENCES issues (agency_id, id),
      CONSTRAINT inspection_follow_ups_done CHECK (
        (status = 'done') = (done_at IS NOT NULL) AND (status = 'done') = (done_by IS NOT NULL)
      ),
      CONSTRAINT inspection_follow_ups_note CHECK (status = 'done' OR done_note = ''),
      CONSTRAINT inspection_follow_ups_purge CHECK (purged_at IS NULL OR done_note = '')
    )
    """,
    "CREATE INDEX inspection_follow_ups_status_idx ON inspection_follow_ups (agency_id, status)",
    # --- The timeline (spec 5.3) --------------------------------------------------------------
    f"""
    CREATE TABLE inspection_updates (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL,
      inspection_id uuid NOT NULL,
      author_user_id uuid NOT NULL REFERENCES users (id),
      kind text NOT NULL CHECK (kind IN ({UPDATE_KINDS})),
      visibility text NOT NULL CHECK (visibility IN ('everyone', 'landlords')),
      planned_on date,
      time_from time,
      time_to time,
      response text CHECK (response IN ('suits', 'another_time')),
      report_version integer CHECK (report_version >= 1),
      comments_enabled boolean,
      follow_up_id uuid,
      issue_id uuid,
      body text NOT NULL DEFAULT '',
      blanked_at timestamptz,
      created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (agency_id, id),
      FOREIGN KEY (agency_id, inspection_id) REFERENCES inspections (agency_id, id),
      FOREIGN KEY (agency_id, follow_up_id) REFERENCES inspection_follow_ups (agency_id, id),
      FOREIGN KEY (agency_id, issue_id) REFERENCES issues (agency_id, id),
      CONSTRAINT inspection_updates_visibility_by_kind CHECK (
        CASE
          WHEN kind IN ('requested', 'declined', 'missed', 'published', 'follow_up_done',
                        'issue_created') THEN visibility = 'landlords'
          WHEN kind IN ('scheduled', 'rescheduled', 'response', 'cancelled', 'shared',
                        'comments_setting') THEN visibility = 'everyone'
          ELSE true
        END
      ),
      CONSTRAINT inspection_updates_visit_fields CHECK (
        (kind IN ('scheduled', 'rescheduled')) = (planned_on IS NOT NULL)
        AND (time_from IS NULL) = (time_to IS NULL)
        AND (time_from IS NULL OR (planned_on IS NOT NULL AND time_to > time_from))
      ),
      CONSTRAINT inspection_updates_response_fields CHECK (
        (kind = 'response') = (response IS NOT NULL)
      ),
      CONSTRAINT inspection_updates_version_fields CHECK (
        CASE
          WHEN kind IN ('published', 'shared') THEN report_version IS NOT NULL
          WHEN kind = 'comment' THEN true
          ELSE report_version IS NULL
        END
      ),
      CONSTRAINT inspection_updates_setting_fields CHECK (
        (kind = 'comments_setting') = (comments_enabled IS NOT NULL)
      ),
      CONSTRAINT inspection_updates_follow_up_fields CHECK (
        (kind IN ('follow_up_done', 'issue_created')) = (follow_up_id IS NOT NULL)
        AND (kind = 'issue_created') = (issue_id IS NOT NULL)
      ),
      CONSTRAINT inspection_updates_body_length CHECK (char_length(body) <= 2000),
      CONSTRAINT inspection_updates_blanked CHECK (blanked_at IS NULL OR body = ''),
      CONSTRAINT inspection_updates_body_required CHECK (
        blanked_at IS NOT NULL
        OR NOT (kind IN ('comment', 'declined', 'missed')
                OR (kind = 'response' AND response = 'another_time'))
        OR char_length(body) >= 1
      ),
      CONSTRAINT inspection_updates_body_allowed CHECK (
        body = ''
        OR kind IN ('comment', 'declined', 'missed', 'cancelled', 'follow_up_done')
        OR (kind = 'response' AND response = 'another_time')
      )
    )
    """,
    """
    CREATE INDEX inspection_updates_inspection_idx
      ON inspection_updates (inspection_id, created_at)
    """,
    # --- Monthly summary runs (spec 5.9; sent by sub-project 8b-2) -----------------------------
    """
    CREATE TABLE inspection_summary_runs (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL REFERENCES agencies (id),
      period date NOT NULL CHECK (extract(day FROM period) = 1),
      recipients integer NOT NULL CHECK (recipients >= 0),
      created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (agency_id, period),
      UNIQUE (agency_id, id)
    )
    """,
    # --- Guards -------------------------------------------------------------------------------
    # Inspections (spec 5.2): purged rows frozen; the status moves only as D3; the visit date,
    # window and message change only while scheduled (or when a request is scheduled); the
    # cancel or missed reason is written once with that move; the identity never changes.
    """
    CREATE FUNCTION inspections_guard() RETURNS trigger LANGUAGE plpgsql AS $fn$
    DECLARE
      visit_change boolean := (OLD.status = 'scheduled' AND NEW.status = 'scheduled')
        OR (OLD.status = 'requested' AND NEW.status = 'scheduled');
    BEGIN
      IF OLD.purged_at IS NOT NULL THEN
        RAISE EXCEPTION 'a purged inspection never changes' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.status IS DISTINCT FROM OLD.status AND NOT (
           (OLD.status = 'requested' AND NEW.status IN ('scheduled', 'cancelled'))
           OR (OLD.status = 'scheduled' AND NEW.status IN ('completed', 'cancelled', 'missed'))
         ) THEN
        RAISE EXCEPTION 'inspection status cannot move from % to %', OLD.status, NEW.status
          USING ERRCODE = 'check_violation';
      END IF;
      IF (NEW.planned_on IS DISTINCT FROM OLD.planned_on
          OR NEW.time_from IS DISTINCT FROM OLD.time_from
          OR NEW.time_to IS DISTINCT FROM OLD.time_to) AND NOT visit_change THEN
        RAISE EXCEPTION 'the visit date changes only while scheduled'
          USING ERRCODE = 'check_violation';
      END IF;
      IF OLD.completed_at IS NOT NULL AND NEW.completed_at IS DISTINCT FROM OLD.completed_at THEN
        RAISE EXCEPTION 'inspection completion is set once' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.reference_no IS DISTINCT FROM OLD.reference_no
         OR NEW.property_id IS DISTINCT FROM OLD.property_id
         OR NEW.tenancy_id IS DISTINCT FROM OLD.tenancy_id
         OR NEW.purpose IS DISTINCT FROM OLD.purpose
         OR NEW.requested_by IS DISTINCT FROM OLD.requested_by
         OR NEW.preferred_on IS DISTINCT FROM OLD.preferred_on
         OR NEW.created_by IS DISTINCT FROM OLD.created_by
         OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'inspection identity is fixed' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.purged_at IS NULL THEN
        IF NEW.request_note IS DISTINCT FROM OLD.request_note
           OR NEW.purpose_label IS DISTINCT FROM OLD.purpose_label THEN
          RAISE EXCEPTION 'inspection text changes only to blank at purge'
            USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.notice_message IS DISTINCT FROM OLD.notice_message AND NOT visit_change THEN
          RAISE EXCEPTION 'the message changes only while scheduled'
            USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.closed_reason IS DISTINCT FROM OLD.closed_reason AND NOT (
             NEW.status IN ('cancelled', 'missed') AND OLD.status IN ('requested', 'scheduled')
           ) THEN
          RAISE EXCEPTION 'the reason is written once, with the cancellation'
            USING ERRCODE = 'check_violation';
        END IF;
      ELSIF NEW.status IS DISTINCT FROM OLD.status
            OR NEW.tenant_comments_enabled IS DISTINCT FROM OLD.tenant_comments_enabled
            OR NEW.scheduled_by IS DISTINCT FROM OLD.scheduled_by THEN
        RAISE EXCEPTION 'a purge changes only the text' USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER inspections_guard BEFORE UPDATE ON inspections
      FOR EACH ROW EXECUTE FUNCTION inspections_guard()
    """,
    # Drafts (spec 5.4): frozen once purged.
    """
    CREATE FUNCTION inspection_drafts_guard() RETURNS trigger LANGUAGE plpgsql AS $fn$
    BEGIN
      IF OLD.purged_at IS NOT NULL THEN
        RAISE EXCEPTION 'a purged draft never changes' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.agency_id IS DISTINCT FROM OLD.agency_id
         OR NEW.inspection_id IS DISTINCT FROM OLD.inspection_id THEN
        RAISE EXCEPTION 'draft identity is fixed' USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER inspection_drafts_guard BEFORE UPDATE ON inspection_drafts
      FOR EACH ROW EXECUTE FUNCTION inspection_drafts_guard()
    """,
    # Report versions (spec 5.6): frozen after insert, except sharing with the tenants (once)
    # and the purge, which blanks the text and content together and is final.
    """
    CREATE FUNCTION inspection_reports_guard() RETURNS trigger LANGUAGE plpgsql AS $fn$
    BEGIN
      IF OLD.purged_at IS NOT NULL THEN
        RAISE EXCEPTION 'a purged report never changes' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.id IS DISTINCT FROM OLD.id
         OR NEW.agency_id IS DISTINCT FROM OLD.agency_id
         OR NEW.inspection_id IS DISTINCT FROM OLD.inspection_id
         OR NEW.version_no IS DISTINCT FROM OLD.version_no
         OR NEW.conducted_on IS DISTINCT FROM OLD.conducted_on
         OR NEW.tenant_present IS DISTINCT FROM OLD.tenant_present
         OR NEW.observations_total IS DISTINCT FROM OLD.observations_total
         OR NEW.observations_new IS DISTINCT FROM OLD.observations_new
         OR NEW.published_by IS DISTINCT FROM OLD.published_by
         OR NEW.published_at IS DISTINCT FROM OLD.published_at THEN
        RAISE EXCEPTION 'a published report version never changes'
          USING ERRCODE = 'check_violation';
      END IF;
      IF (NEW.shared_with_tenants_at IS DISTINCT FROM OLD.shared_with_tenants_at
          OR NEW.shared_by IS DISTINCT FROM OLD.shared_by)
         AND OLD.shared_with_tenants_at IS NOT NULL THEN
        RAISE EXCEPTION 'a report version is shared once' USING ERRCODE = 'check_violation';
      END IF;
      IF (NEW.attendees IS DISTINCT FROM OLD.attendees
          OR NEW.summary IS DISTINCT FROM OLD.summary
          OR NEW.content IS DISTINCT FROM OLD.content
          OR NEW.file_ids IS DISTINCT FROM OLD.file_ids
          OR NEW.change_note IS DISTINCT FROM OLD.change_note) AND NEW.purged_at IS NULL THEN
        RAISE EXCEPTION 'a published report version never changes'
          USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER inspection_reports_guard BEFORE UPDATE ON inspection_reports
      FOR EACH ROW EXECUTE FUNCTION inspection_reports_guard()
    """,
    # Follow-ups (spec 5.8): done is final; who and when, and the issue, are set once; the
    # note is written with the move to done and only blanked by the purge; frozen once purged.
    """
    CREATE FUNCTION inspection_follow_ups_guard() RETURNS trigger LANGUAGE plpgsql AS $fn$
    BEGIN
      IF OLD.purged_at IS NOT NULL THEN
        RAISE EXCEPTION 'a purged follow-up never changes' USING ERRCODE = 'check_violation';
      END IF;
      IF OLD.status = 'done' AND (NEW.status IS DISTINCT FROM OLD.status
           OR NEW.done_at IS DISTINCT FROM OLD.done_at
           OR NEW.done_by IS DISTINCT FROM OLD.done_by) THEN
        RAISE EXCEPTION 'a done follow-up stays done' USING ERRCODE = 'check_violation';
      END IF;
      IF OLD.issue_id IS NOT NULL AND NEW.issue_id IS DISTINCT FROM OLD.issue_id THEN
        RAISE EXCEPTION 'the follow-up issue is set once' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.done_note IS DISTINCT FROM OLD.done_note
         AND NOT (OLD.status = 'open' AND NEW.status = 'done')
         AND NOT (NEW.purged_at IS NOT NULL AND NEW.done_note = '') THEN
        RAISE EXCEPTION 'the follow-up note is written once' USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER inspection_follow_ups_guard BEFORE UPDATE ON inspection_follow_ups
      FOR EACH ROW EXECUTE FUNCTION inspection_follow_ups_guard()
    """,
    # The timeline is a record: the shared 0017 guard (only blanking by retention).
    """
    CREATE TRIGGER inspection_updates_guard BEFORE UPDATE ON inspection_updates
      FOR EACH ROW EXECUTE FUNCTION case_updates_guard()
    """,
    # --- The 0017 tables widened (spec 5.10) ---------------------------------------------------
    *_check("record_counters", "kind", NEW_KINDS),
    *_check("evidence_files", "subject_type", NEW_SUBJECTS),
    "ALTER TABLE evidence_files ADD COLUMN inspection_id uuid",
    "ALTER TABLE evidence_files ADD COLUMN captured_at timestamptz",
    """
    ALTER TABLE evidence_files ADD CONSTRAINT evidence_files_agency_id_inspection_id_fkey
      FOREIGN KEY (agency_id, inspection_id) REFERENCES inspections (agency_id, id)
    """,
    "ALTER TABLE evidence_files DROP CONSTRAINT evidence_subject",
    EVIDENCE_SUBJECT_0018,
    EVIDENCE_GUARD_0018,
    "CREATE INDEX evidence_files_inspection_idx ON evidence_files (inspection_id)",
    "DROP INDEX evidence_files_staged_idx",
    """
    CREATE INDEX evidence_files_staged_idx ON evidence_files (created_at)
      WHERE issue_id IS NULL AND complaint_id IS NULL AND inspection_id IS NULL
    """,
    *_check("notifications", "category", NEW_CATEGORIES),
    *_check("notifications", "target_type", NEW_TARGETS),
    *_check("notification_preferences", "category", NEW_CATEGORIES),
    # --- Security -----------------------------------------------------------------------------
    *(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY" for t in AGENCY_TABLES),
    *(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY" for t in AGENCY_TABLES),
    *(
        f"""
        CREATE POLICY agency_isolation ON {t}
          USING (agency_id = {AGENCY}) WITH CHECK (agency_id = {AGENCY})
        """
        for t in AGENCY_TABLES
    ),
    "GRANT SELECT, INSERT ON inspection_plans TO app_user",
    """
    GRANT UPDATE (interval_months, starts_on, next_due_on, updated_by, updated_at)
      ON inspection_plans TO app_user
    """,
    "GRANT SELECT, INSERT ON inspections TO app_user",
    """
    GRANT UPDATE (status, planned_on, time_from, time_to, notice_message, scheduled_by,
                  tenant_comments_enabled, completed_at, closed_reason, last_activity_at,
                  purpose_label, request_note, purged_at, updated_at)
      ON inspections TO app_user
    """,
    "GRANT SELECT, INSERT ON inspection_drafts TO app_user",
    """
    GRANT UPDATE (revision, conducted_on, attendees, tenant_present, summary, content, file_ids,
                  updated_by, updated_at, purged_at)
      ON inspection_drafts TO app_user
    """,
    "GRANT SELECT, INSERT ON inspection_reports TO app_user",
    """
    GRANT UPDATE (shared_with_tenants_at, shared_by, attendees, summary, content, file_ids,
                  change_note, purged_at)
      ON inspection_reports TO app_user
    """,
    "GRANT SELECT, INSERT ON inspection_acknowledgements TO app_user",
    "GRANT SELECT, INSERT ON inspection_follow_ups TO app_user",
    """
    GRANT UPDATE (status, done_note, done_by, done_at, issue_id, purged_at)
      ON inspection_follow_ups TO app_user
    """,
    "GRANT SELECT, INSERT ON inspection_updates TO app_user",
    "GRANT UPDATE (body, blanked_at) ON inspection_updates TO app_user",
    "GRANT SELECT, INSERT ON inspection_summary_runs TO app_user",
    "GRANT UPDATE (inspection_id) ON evidence_files TO app_user",
    # --- Permissions --------------------------------------------------------------------------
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

# Rows using the new values cannot satisfy the 0017 checks, so they are deleted first
# (row-level security is lifted for that step, as 0017 did: the owner is not a superuser).
DOWNGRADE = [
    f"""
    DELETE FROM role_permissions
      WHERE permission_id IN (SELECT id FROM permissions WHERE key IN {INSPECTION_PERMISSIONS!r})
    """,  # noqa: S608 - constants only, no user input
    f"DELETE FROM permissions WHERE key IN {INSPECTION_PERMISSIONS!r}",  # noqa: S608 - constants
    "ALTER TABLE notifications NO FORCE ROW LEVEL SECURITY",
    f"""
    DELETE FROM notifications
      WHERE category NOT IN ({OLD_CATEGORIES}) OR target_type NOT IN ({OLD_TARGETS})
    """,  # noqa: S608 - constants only, no user input
    "ALTER TABLE notifications FORCE ROW LEVEL SECURITY",
    f"DELETE FROM notification_preferences WHERE category NOT IN ({OLD_CATEGORIES})",  # noqa: S608
    *_check("notification_preferences", "category", OLD_CATEGORIES),
    *_check("notifications", "target_type", OLD_TARGETS),
    *_check("notifications", "category", OLD_CATEGORIES),
    "ALTER TABLE evidence_files NO FORCE ROW LEVEL SECURITY",
    "DELETE FROM evidence_files WHERE subject_type = 'inspection'",
    "ALTER TABLE evidence_files FORCE ROW LEVEL SECURITY",
    "ALTER TABLE record_counters NO FORCE ROW LEVEL SECURITY",
    "DELETE FROM record_counters WHERE kind = 'inspection'",
    "ALTER TABLE record_counters FORCE ROW LEVEL SECURITY",
    "REVOKE UPDATE (inspection_id) ON evidence_files FROM app_user",
    "DROP INDEX evidence_files_staged_idx",
    """
    CREATE INDEX evidence_files_staged_idx ON evidence_files (created_at)
      WHERE issue_id IS NULL AND complaint_id IS NULL
    """,
    "DROP INDEX evidence_files_inspection_idx",
    EVIDENCE_GUARD_0017,
    "ALTER TABLE evidence_files DROP CONSTRAINT evidence_subject",
    EVIDENCE_SUBJECT_0017,
    "ALTER TABLE evidence_files DROP CONSTRAINT evidence_files_agency_id_inspection_id_fkey",
    "ALTER TABLE evidence_files DROP COLUMN captured_at",
    "ALTER TABLE evidence_files DROP COLUMN inspection_id",
    *_check("evidence_files", "subject_type", OLD_SUBJECTS),
    *_check("record_counters", "kind", OLD_KINDS),
    *(f"REVOKE ALL ON {t} FROM app_user" for t in AGENCY_TABLES),
    "DROP TABLE inspection_summary_runs",
    "DROP TABLE inspection_updates",
    "DROP TABLE inspection_follow_ups",
    "DROP TABLE inspection_acknowledgements",
    "DROP TABLE inspection_reports",
    "DROP TABLE inspection_drafts",
    "DROP TABLE inspections",
    "DROP TABLE inspection_plans",
    "DROP FUNCTION inspection_follow_ups_guard()",
    "DROP FUNCTION inspection_reports_guard()",
    "DROP FUNCTION inspection_drafts_guard()",
    "DROP FUNCTION inspections_guard()",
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

Expected: ruff, format and mypy clean; the full backend suite passes (1,452 tests in the verified build).

- [ ] **Step 5: Commit**

```bash
git add backend/app/cases/models.py backend/app/core/config.py backend/app/evidence/models.py backend/app/inspections/__init__.py backend/app/inspections/models.py backend/app/inspections/resolver.py backend/app/main.py backend/app/models_registry.py backend/migrations/versions/0018_inspections.py backend/tests/factories.py backend/tests/integration/test_access_schema.py backend/tests/integration/test_auth_routes.py backend/tests/integration/test_cases_schema.py backend/tests/integration/test_inspections_schema.py backend/tests/integration/test_reference_data.py
git commit -m "feat(inspections): migration 0018, models, resolver, permissions and settings" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```

### Task B-2: Evidence subject registry, inspection files and photo capture time

Spec section 8. `app/evidence/files.py` replaces `_pick` with a registry: each subject type registers its record column, its update column (none for inspections), its view permission, its per-batch and per-record limits with their messages and a visibility function; an unregistered type raises `ValueError`. Issues and complaints register exactly their 8a behaviour (the 8a evidence suite passes unchanged). The `inspection` subject allows 10 files per batch and 200 per inspection and is visible at level `manage` always, to landlords when the file is in a published version and to tenants when it is in a version shared with them. `clean_evidence_image` can return the EXIF `DateTimeOriginal` (with `OffsetTimeOriginal`, otherwise read as Europe/London; values before 2000 or more than a day after the upload are ignored) before the metadata is dropped; only inspection confirms store it as `captured_at`. `FileOut` gains `captured_at` and `created_at`. The 8a `cases` staged clean-up gains `inspection_id IS NULL`.

**Files:**

- Modify: `backend/app/cases/retention.py`
- Modify: `backend/app/core/evidence_images.py`
- Modify: `backend/app/evidence/files.py`
- Modify: `backend/app/evidence/router.py`
- Modify: `backend/app/evidence/schemas.py`
- Modify: `backend/tests/image_factory.py`
- Modify: `backend/tests/integration/test_evidence_api.py`
- Modify: `backend/tests/unit/test_evidence_images.py`
- Modify: `backend/tests/unit/test_evidence_subjects.py`

**Interfaces:**

- `app.evidence.files`: `Limits(per_batch, per_record)`, `Subject(kind, record_attr, update_attr, view_permission, limits, too_many, record_full, visible, keep_capture_time=False)`, `register_subject(entry)`, `subject(kind) -> Subject`, `unlinked()`, `files_by_id(db, file_ids)`; `link()` takes its limits from the registry.
- `app.core.evidence_images`: `capture_time(data, *, uploaded_at) -> datetime | None`; `clean_evidence_image(data, source_type, *, max_edge, uploaded_at=None)` sets `CleanedImage.captured_at` when `uploaded_at` is given.
- `app.evidence.schemas.FileOut`: adds `captured_at: datetime | None`, `created_at: datetime`.

- [ ] **Step 1: Write the tests**

Diff for `backend/tests/image_factory.py`:

````diff
diff --git a/backend/tests/image_factory.py b/backend/tests/image_factory.py
index f83192b..9721018 100644
--- a/backend/tests/image_factory.py
+++ b/backend/tests/image_factory.py
@@ -69,3 +69,23 @@ def mpo_bytes(width: int = 80, height: int = 60) -> bytes:
     second = Image.new("RGB", (width, height), (0, 200, 0))
     first.save(out, format="MPO", save_all=True, append_images=[second])
     return out.getvalue()
+
+
+def jpeg_with_capture_time(
+    taken: str = "2026:12:01 09:30:00", offset: str | None = None, *, gps: bool = True
+) -> bytes:
+    """A JPEG whose EXIF carries a device capture time (and, optionally, its UTC offset and a
+    GPS position)."""
+    exif = Image.Exif()
+    exif[ExifTags.Base.Make] = "TestCam"
+    details = exif.get_ifd(ExifTags.IFD.Exif)
+    details[ExifTags.Base.DateTimeOriginal] = taken
+    if offset is not None:
+        details[ExifTags.Base.OffsetTimeOriginal] = offset
+    if gps:
+        location = exif.get_ifd(ExifTags.IFD.GPSInfo)
+        location[ExifTags.GPS.GPSLatitudeRef] = "N"
+        location[ExifTags.GPS.GPSLatitude] = (51.0, 30.0, 0.0)
+    out = BytesIO()
+    Image.new("RGB", (120, 90), color=(10, 20, 200)).save(out, format="JPEG", exif=exif)
+    return out.getvalue()
````

Diff for `backend/tests/integration/test_evidence_api.py`:

````diff
diff --git a/backend/tests/integration/test_evidence_api.py b/backend/tests/integration/test_evidence_api.py
index 6e79729..b06bd46 100644
--- a/backend/tests/integration/test_evidence_api.py
+++ b/backend/tests/integration/test_evidence_api.py
@@ -1,6 +1,7 @@
 import dataclasses
 import hashlib
 import json
+from datetime import UTC, datetime, timedelta
 from io import BytesIO
 from typing import Any
 from uuid import UUID, uuid4
@@ -13,6 +14,7 @@ from sqlalchemy import text
 from sqlalchemy.ext.asyncio import AsyncEngine
 
 from app.auth.deps import Ctx
+from app.cases.retention import purge_cases
 from app.core.evidence_images import CleanedImage
 from app.core.scanning import EICAR, GuardDutyTagScanner
 from app.evidence import files
@@ -22,10 +24,17 @@ from tests.factories import (
     create_complaint,
     create_complaint_update,
     create_evidence,
+    create_inspection,
+    create_inspection_report,
     create_issue,
 )
 from tests.fakes import FakeDocumentStore, FakeIdentityProvider
-from tests.image_factory import has_gps, image_bytes, jpeg_with_gps_and_orientation
+from tests.image_factory import (
+    has_gps,
+    image_bytes,
+    jpeg_with_capture_time,
+    jpeg_with_gps_and_orientation,
+)
 from tests.integration.test_conversations_api import _exec, _world
 from tests.oidc_fakes import FakeIssuer
 
@@ -112,6 +121,8 @@ async def test_a_phone_photo_is_cleaned_hashed_and_stored_without_location(
         "height": 200,
         "scan_status": "clean",
         "has_thumbnail": True,
+        "captured_at": None,  # kept for inspection photos only (spec 8b, D15)
+        "created_at": out["created_at"],
     }
     row = await _file_row(migrator_engine, w["agency"], file_id)
     key = stored_key(w["agency"], "issue", file_id)
@@ -473,3 +484,184 @@ async def test_a_file_needs_the_view_permission_of_its_own_subject(
     monkeypatch.setattr(Ctx, "has", lambda self, p: p != "complaints.view" and original(self, p))
     assert await status(issue_file, "download") == 200
     assert await status(complaint_file, "download") == 404
+
+
+# ---- Inspections (spec 8b, section 8) ----
+
+
+async def test_an_inspection_photo_keeps_its_device_time_and_an_issue_photo_does_not(
+    app: FastAPI,
+    client: AsyncClient,
+    issuer: FakeIssuer,
+    idp: FakeIdentityProvider,
+    migrator_engine: AsyncEngine,
+    documents: FakeDocumentStore,
+) -> None:
+    w = await _world(issuer, idp, migrator_engine)
+    src = jpeg_with_capture_time("2026:12:01 09:30:00", "+01:00")
+    photo = await stage(
+        app, documents, w, w["staff_user"], src, subject_type="inspection", filename="hall.jpg"
+    )
+    r = await confirm(client, photo, w["staff"])
+    assert r.status_code == 200, r.text
+    out = r.json()
+    assert out["captured_at"] == "2026-12-01T08:30:00Z"
+    assert datetime.fromisoformat(out["created_at"]) > datetime.now(UTC) - timedelta(minutes=5)
+    stored = documents.objects[stored_key(w["agency"], "inspection", photo)]
+    assert not has_gps(stored) and b"TestCam" not in stored and b"2026:12:01" not in stored
+    async with migrator_engine.connect() as conn:
+        await conn.execute(
+            text("SELECT set_config('app.agency_id', :a, false)"), {"a": str(w["agency"])}
+        )
+        captured = (
+            await conn.execute(
+                text("SELECT captured_at FROM evidence_files WHERE id = :f"), {"f": photo}
+            )
+        ).scalar_one()
+    assert captured == datetime(2026, 12, 1, 8, 30, tzinfo=UTC)
+    issue_photo = await stage(app, documents, w, w["tenant"], src)
+    r = await confirm(client, issue_photo, w["tenant_h"])
+    assert r.status_code == 200 and r.json()["captured_at"] is None
+
+
+async def test_inspection_files_follow_the_report_visibility(
+    client: AsyncClient,
+    issuer: FakeIssuer,
+    idp: FakeIdentityProvider,
+    migrator_engine: AsyncEngine,
+) -> None:
+    """The managing side opens every file (the draft included); landlords the files of
+    published versions; tenants the files of versions shared with them (spec 8b, 8)."""
+    w = await _world(issuer, idp, migrator_engine)
+    agency, prop = w["agency"], w["property"]
+    inspection = await create_inspection(
+        migrator_engine, agency, prop, w["staff_user"], tenancy_id=w["tenancy"], status="completed"
+    )
+
+    async def photo() -> UUID:
+        return await create_evidence(
+            migrator_engine,
+            agency,
+            prop,
+            w["staff_user"],
+            subject_type="inspection",
+            inspection_id=inspection,
+        )
+
+    draft_only, published, shared = await photo(), await photo(), await photo()
+    await create_inspection_report(
+        migrator_engine, agency, inspection, w["staff_user"], file_ids=[published]
+    )
+    await create_inspection_report(
+        migrator_engine,
+        agency,
+        inspection,
+        w["staff_user"],
+        version_no=2,
+        file_ids=[published, shared],
+        shared=True,
+    )
+
+    async def status(file_id: UUID, headers: dict[str, str], kind: str = "download") -> int:
+        return (await client.get(f"/api/v1/evidence/{file_id}/{kind}", headers=headers)).status_code
+
+    expected = {
+        "staff": {draft_only: 200, published: 200, shared: 200},
+        "landlord_h": {draft_only: 404, published: 200, shared: 200},
+        "tenant_h": {draft_only: 404, published: 200, shared: 200},
+        "other_tenant_h": {draft_only: 404, published: 404, shared: 404},
+    }
+    # v2 is shared and holds `published` as well, so the tenant sees both of its files.
+    for who, files_ in expected.items():
+        for file_id, code in files_.items():
+            for kind in ("download", "thumbnail"):
+                assert await status(file_id, w[who], kind) == code, (who, kind)
+    # A file only in an unshared version stays closed to the tenant.
+    unshared = await photo()
+    await create_inspection_report(
+        migrator_engine,
+        agency,
+        inspection,
+        w["staff_user"],
+        version_no=3,
+        file_ids=[unshared],
+    )
+    assert await status(unshared, w["landlord_h"]) == 200
+    assert await status(unshared, w["tenant_h"]) == 404
+    audits = await audit_rows(migrator_engine, agency, "evidence.download")
+    assert {(a["target_type"], a["target_id"]) for a in audits} == {("inspection", str(inspection))}
+
+
+async def test_inspection_files_need_the_inspection_view_permission(
+    client: AsyncClient,
+    issuer: FakeIssuer,
+    idp: FakeIdentityProvider,
+    migrator_engine: AsyncEngine,
+    monkeypatch: pytest.MonkeyPatch,
+) -> None:
+    w = await _world(issuer, idp, migrator_engine)
+    inspection = await create_inspection(
+        migrator_engine, w["agency"], w["property"], w["staff_user"]
+    )
+    photo = await create_evidence(
+        migrator_engine,
+        w["agency"],
+        w["property"],
+        w["staff_user"],
+        subject_type="inspection",
+        inspection_id=inspection,
+    )
+    url = f"/api/v1/evidence/{photo}/download"
+    assert (await client.get(url, headers=w["staff"])).status_code == 200
+    original = Ctx.has
+    monkeypatch.setattr(Ctx, "has", lambda self, p: p != "inspections.view" and original(self, p))
+    r = await client.get(url, headers=w["staff"])
+    assert r.status_code == 404 and r.json()["detail"] == "file not found"
+
+
+async def test_the_staged_purge_never_touches_a_linked_inspection_photo(
+    issuer: FakeIssuer,
+    idp: FakeIdentityProvider,
+    app_engine: AsyncEngine,
+    migrator_engine: AsyncEngine,
+) -> None:
+    w = await _world(issuer, idp, migrator_engine)
+    inspection = await create_inspection(
+        migrator_engine, w["agency"], w["property"], w["staff_user"]
+    )
+    old = datetime.now(UTC) - timedelta(days=3)
+    linked = await create_evidence(
+        migrator_engine,
+        w["agency"],
+        w["property"],
+        w["staff_user"],
+        subject_type="inspection",
+        inspection_id=inspection,
+        created_at=old,
+    )
+    staged = await create_evidence(
+        migrator_engine,
+        w["agency"],
+        w["property"],
+        w["staff_user"],
+        subject_type="inspection",
+        created_at=old,
+    )
+    store = FakeDocumentStore()
+    await purge_cases(app_engine, store, issue_years=6, complaint_years=6)
+    async with migrator_engine.connect() as conn:
+        await conn.execute(
+            text("SELECT set_config('app.agency_id', :a, false)"), {"a": str(w["agency"])}
+        )
+        purged = dict(
+            (
+                await conn.execute(
+                    text(
+                        "SELECT id, purged_at IS NOT NULL FROM evidence_files "
+                        "WHERE id IN (:l, :s)"
+                    ),
+                    {"l": linked, "s": staged},
+                )
+            ).all()
+        )
+    assert purged == {linked: False, staged: True}
````

Diff for `backend/tests/unit/test_evidence_images.py`:

````diff
diff --git a/backend/tests/unit/test_evidence_images.py b/backend/tests/unit/test_evidence_images.py
index 01bfe80..e22e169 100644
--- a/backend/tests/unit/test_evidence_images.py
+++ b/backend/tests/unit/test_evidence_images.py
@@ -1,3 +1,4 @@
+from datetime import UTC, datetime
 from io import BytesIO
 
 import pytest
@@ -10,6 +11,7 @@ from tests.image_factory import (
     XMP_MARKER,
     has_gps,
     image_bytes,
+    jpeg_with_capture_time,
     jpeg_with_gps_and_orientation,
     jpeg_with_icc_and_xmp,
     png_with_text,
@@ -93,3 +95,46 @@ def test_unreadable_animated_and_oversized_photos_are_refused(
     monkeypatch.setattr(images, "MAX_PIXELS", 10_000)
     with pytest.raises(InvalidImage, match="megapixels"):
         clean_evidence_image(image_bytes(200, 100), "image/jpeg")
+
+
+UPLOADED = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)
+
+
+def test_the_capture_time_is_read_only_when_asked_and_never_kept_in_the_bytes() -> None:
+    src = jpeg_with_capture_time("2026:12:01 09:30:00", "+01:00")
+    assert clean_evidence_image(src, "image/jpeg").captured_at is None  # issues and complaints
+    result = clean_evidence_image(src, "image/jpeg", uploaded_at=UPLOADED)
+    assert result.captured_at == datetime(2026, 12, 1, 8, 30, tzinfo=UTC)
+    for out in (result.data, result.thumb):
+        im = _open(out)
+        assert dict(im.getexif()) == {} and not has_gps(out) and b"2026:12:01" not in out
+
+
+def test_a_capture_time_without_an_offset_is_read_as_uk_time() -> None:
+    winter = clean_evidence_image(
+        jpeg_with_capture_time("2026:12:01 09:30:00"), "image/jpeg", uploaded_at=UPLOADED
+    )
+    assert winter.captured_at == datetime(2026, 12, 1, 9, 30, tzinfo=UTC)
+    summer = clean_evidence_image(
+        jpeg_with_capture_time("2026:07:01 09:30:00"), "image/jpeg", uploaded_at=UPLOADED
+    )
+    assert summer.captured_at == datetime(2026, 7, 1, 8, 30, tzinfo=UTC)  # BST
+
+
+@pytest.mark.parametrize(
+    "taken",
+    [
+        "1999:12:31 23:59:59",  # before 2000
+        "2026:12:18 12:00:01",  # more than a day after the upload
+        "0000:00:00 00:00:00",  # an unset camera clock
+        "not a date",
+    ],
+)
+def test_implausible_or_unreadable_capture_times_are_ignored(taken: str) -> None:
+    result = clean_evidence_image(jpeg_with_capture_time(taken), "image/jpeg", uploaded_at=UPLOADED)
+    assert result.captured_at is None
+
+
+def test_a_photo_without_exif_has_no_capture_time() -> None:
+    result = clean_evidence_image(image_bytes(80, 60), "image/jpeg", uploaded_at=UPLOADED)
+    assert result.captured_at is None
````

Diff for `backend/tests/unit/test_evidence_subjects.py`:

````diff
diff --git a/backend/tests/unit/test_evidence_subjects.py b/backend/tests/unit/test_evidence_subjects.py
index 0c7ca92..a7b1ea1 100644
--- a/backend/tests/unit/test_evidence_subjects.py
+++ b/backend/tests/unit/test_evidence_subjects.py
@@ -1,20 +1,82 @@
+from datetime import UTC, datetime
 from uuid import uuid4
 
 import pytest
 
-from app.evidence.files import FileRow, _record_column, _update_column
+from app.evidence.files import FileRow, Limits, Subject, register_subject, subject
+from app.evidence.models import EvidenceFile
+from app.inspections.models import InspectionReport  # noqa: F401 - the subject's model
 
 
-def test_an_unknown_record_type_raises_rather_than_falling_back_to_complaints() -> None:
-    for column in (_record_column, _update_column):
-        assert column("issue") is not column("complaint")
-        with pytest.raises(ValueError, match="inspection"):
-            column("inspection")
-    row = FileRow(
-        uuid4(), "inspection", uuid4(), None, None, None, None, uuid4(), "k", None, "n",
-        "application/pdf", 1, None, None, "clean", None,
+def _row(subject_type: str, **ids: object) -> FileRow:
+    values: dict[str, object] = {
+        "issue_id": None,
+        "complaint_id": None,
+        "issue_update_id": None,
+        "complaint_update_id": None,
+        "inspection_id": None,
+        **ids,
+    }
+    return FileRow(
+        id=uuid4(), subject_type=subject_type, property_id=uuid4(), uploaded_by=uuid4(),
+        object_key="k", thumb_key=None, display_filename="n", content_type="application/pdf",
+        size_bytes=1, width=None, height=None, scan_status="clean", purged_at=None,
+        captured_at=None, created_at=datetime.now(UTC), **values,  # type: ignore[arg-type]
     )  # fmt: skip
-    with pytest.raises(ValueError, match="inspection"):
+
+
+def test_each_record_type_dispatches_to_its_own_columns_and_limits() -> None:
+    assert subject("issue").record_column is EvidenceFile.issue_id
+    assert subject("issue").update_column is EvidenceFile.issue_update_id
+    assert subject("complaint").record_column is EvidenceFile.complaint_id
+    assert subject("complaint").update_column is EvidenceFile.complaint_update_id
+    assert subject("inspection").record_column is EvidenceFile.inspection_id
+    assert subject("inspection").update_column is None  # files join the inspection itself
+    assert subject("issue").limits(None) == Limits(5, 50)
+    assert subject("complaint").limits(None) == Limits(5, 50)
+    assert subject("inspection").limits(None) == Limits(10, 200)
+    assert subject("issue").view_permission == "issues.view"
+    assert subject("inspection").view_permission == "inspections.view"
+    assert [subject(k).keep_capture_time for k in ("issue", "complaint", "inspection")] == [
+        False,
+        False,
+        True,
+    ]
+    # The 8a messages are unchanged for issues and complaints.
+    assert subject("issue").too_many.format(limit=5) == "You can attach up to 5 files at a time"
+    assert (
+        subject("complaint").record_full.format(limit=50)
+        == "This record already has the maximum of 50 files"
+    )
+    assert subject("inspection").too_many.format(limit=10) == "You can add up to 10 files at a time"
+    assert (
+        subject("inspection").record_full.format(limit=200)
+        == "This inspection already has the maximum of 200 photos and files"
+    )
+
+
+def test_file_rows_read_the_record_of_their_own_type() -> None:
+    issue, update, complaint, inspection = uuid4(), uuid4(), uuid4(), uuid4()
+    row = _row("issue", issue_id=issue, issue_update_id=update, complaint_id=complaint)
+    assert (row.record_id, row.update_id) == (issue, update)
+    row = _row("complaint", complaint_id=complaint, issue_id=issue)
+    assert (row.record_id, row.update_id) == (complaint, None)
+    row = _row("inspection", inspection_id=inspection, issue_id=issue)
+    assert (row.record_id, row.update_id) == (inspection, None)
+
+
+def test_an_unknown_record_type_raises_rather_than_falling_back() -> None:
+    with pytest.raises(ValueError, match="viewing"):
+        subject("viewing")
+    row = _row("viewing", issue_id=uuid4())
+    with pytest.raises(ValueError, match="viewing"):
         row.record_id  # noqa: B018
-    with pytest.raises(ValueError, match="inspection"):
+    with pytest.raises(ValueError, match="viewing"):
         row.update_id  # noqa: B018
+
+
+def test_a_type_cannot_be_registered_twice_with_different_rules() -> None:
+    register_subject(subject("issue"))  # the same entry again is harmless
+    changed = Subject(**{**subject("issue").__dict__, "view_permission": "complaints.view"})
+    with pytest.raises(ValueError, match="already registered"):
+        register_subject(changed)
````

- [ ] **Step 2: Run them and see them fail**

```bash
cd backend && uv run pytest tests/unit/test_evidence_images.py tests/unit/test_evidence_subjects.py tests/integration/test_evidence_api.py -q
```

Expected: collection stops with 1 error: `app.evidence.files` has no `Limits`, `Subject`, `register_subject` or `subject` yet.

- [ ] **Step 3: Implement**

Diff for `backend/app/cases/retention.py`:

````diff
diff --git a/backend/app/cases/retention.py b/backend/app/cases/retention.py
index 0240e39..7358fb3 100644
--- a/backend/app/cases/retention.py
+++ b/backend/app/cases/retention.py
@@ -11,7 +11,8 @@ daily `purge-applications` job, one transaction per agency.
   blanks the title, the description, every update body and the file names, and sets
   `purged_at`. Rows stay, so references, statuses, dates and counts remain. A storage failure
   skips that record until the next run.
-- Evidence staged more than 24 hours ago and never linked is deleted and marked purged.
+- Evidence staged more than 24 hours ago and never linked to any record (an inspection
+  included) is deleted and marked purged.
 Idempotent: purged rows are skipped. Audit rows hold counts only.
 """
 
@@ -232,6 +233,7 @@ async def purge_agency_cases(
         and_(
             EvidenceFile.issue_id.is_(None),
             EvidenceFile.complaint_id.is_(None),
+            EvidenceFile.inspection_id.is_(None),  # never an inspection's photo (spec 8b, 8)
             EvidenceFile.created_at < now - timedelta(hours=STAGED_HOURS),
         ),
         "staged",
````

Diff for `backend/app/core/evidence_images.py`:

````diff
diff --git a/backend/app/core/evidence_images.py b/backend/app/core/evidence_images.py
index c049ebd..741bffd 100644
--- a/backend/app/core/evidence_images.py
+++ b/backend/app/core/evidence_images.py
@@ -2,12 +2,18 @@
 convert to sRGB and re-encode without any metadata (no GPS position, device make or model,
 capture time, embedded thumbnail, ICC profile, XMP or comments). Full detail is kept for
 evidence: only the long edge is capped. JPEG and WebP inputs are stored as JPEG, PNG stays PNG;
-a small WebP thumbnail is made from the cleaned image."""
+a small WebP thumbnail is made from the cleaned image.
+
+For inspection photos (spec 8b, D15) the device capture time (EXIF `DateTimeOriginal`, with
+`OffsetTimeOriginal` when present, otherwise read as UK time) is read first and returned; it is
+not verified, and nothing else from EXIF is kept."""
 
 from dataclasses import dataclass
+from datetime import UTC, datetime, timedelta
 from io import BytesIO
+from zoneinfo import ZoneInfo
 
-from PIL import Image
+from PIL import ExifTags, Image
 
 from app.core.images import THUMB_EDGE, InvalidImage, _clean, _decode, _encode
 
@@ -15,6 +21,8 @@ JPEG = "image/jpeg"
 PNG = "image/png"
 JPEG_QUALITY = 90
 DEFAULT_MAX_EDGE = 4096
+UK = ZoneInfo("Europe/London")
+EARLIEST_CAPTURE = datetime(2000, 1, 1, tzinfo=UTC)
 
 __all__ = ["CleanedImage", "InvalidImage", "clean_evidence_image"]
 
@@ -26,6 +34,7 @@ class CleanedImage:
     width: int
     height: int
     thumb: bytes  # WebP, at most THUMB_EDGE on the long edge
+    captured_at: datetime | None = None  # only when asked for (inspection photos)
 
 
 def _flatten(im: Image.Image) -> Image.Image:
@@ -37,12 +46,39 @@ def _flatten(im: Image.Image) -> Image.Image:
     return background
 
 
+def capture_time(data: bytes, *, uploaded_at: datetime) -> datetime | None:
+    """The device capture time from EXIF, or None when it is missing, unreadable, before 2000
+    or more than a day after the upload (a wrong device clock)."""
+    try:
+        with Image.open(BytesIO(data)) as im:
+            exif = im.getexif().get_ifd(ExifTags.IFD.Exif)
+        raw = exif.get(ExifTags.Base.DateTimeOriginal)
+        local = datetime.strptime(str(raw).strip("\x00 "), "%Y:%m:%d %H:%M:%S")
+        offset = exif.get(ExifTags.Base.OffsetTimeOriginal)
+        if offset:
+            moment = datetime.fromisoformat(f"{local.isoformat()}{str(offset).strip()}")
+        else:
+            moment = local.replace(tzinfo=UK)
+    except (OSError, ValueError, TypeError, SyntaxError):
+        return None
+    if moment < EARLIEST_CAPTURE or moment > uploaded_at + timedelta(days=1):
+        return None
+    return moment.astimezone(UTC)
+
+
 def clean_evidence_image(
-    data: bytes, source_type: str, *, max_edge: int = DEFAULT_MAX_EDGE
+    data: bytes,
+    source_type: str,
+    *,
+    max_edge: int = DEFAULT_MAX_EDGE,
+    uploaded_at: datetime | None = None,
 ) -> CleanedImage:
     """`source_type` is the sniffed type (image/jpeg, image/png or image/webp). Raises
-    InvalidImage when the photo cannot be read, is animated or exceeds 40 megapixels."""
-    im = _clean(_decode(data))
+    InvalidImage when the photo cannot be read, is animated or exceeds 40 megapixels. With
+    `uploaded_at`, the device capture time is read before the metadata is dropped."""
+    decoded = _decode(data)
+    captured_at = capture_time(data, uploaded_at=uploaded_at) if uploaded_at else None
+    im = _clean(decoded)
     im.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)  # never upscales
     out = BytesIO()
     if source_type == PNG:
@@ -59,4 +95,5 @@ def clean_evidence_image(
         width=im.width,
         height=im.height,
         thumb=_encode(thumb_im),
+        captured_at=captured_at,
     )
````

Diff for `backend/app/evidence/files.py`:

````diff
diff --git a/backend/app/evidence/files.py b/backend/app/evidence/files.py
index 3774eb6..84a1fc5 100644
--- a/backend/app/evidence/files.py
+++ b/backend/app/evidence/files.py
@@ -1,4 +1,5 @@
-"""Evidence files for issues and complaints (spec 8a, section 8), shared with 8b inspections.
+"""Evidence files for issues and complaints (spec 8a, section 8) and inspections (spec 8b,
+section 8).
 
 A file is uploaded by presigned POST into `incoming/`, bound in Redis to its uploader, the
 workspace, the record type and the property (and tenancy) for one hour. Confirm reads at most
@@ -7,6 +8,10 @@ a WebP thumbnail), hashes the cleaned bytes and stores exactly those bytes under
 the prefix the malware scan protects; the original upload is never kept. A confirmed file is
 staged until a report or update links it to its record. Downloads are 5-minute links after the
 permission check, clean files only. Audit rows hold ids and codes only.
+
+Each record type registers a `Subject` (spec 8b, section 8): its record and update columns,
+its view permission, its limits and messages, and who may open its linked files. A type that
+is not registered is a programming error, never a fall-back to another type.
 """
 
 import asyncio
@@ -14,12 +19,13 @@ import dataclasses
 import hashlib
 import json
 import uuid
-from datetime import datetime
+from collections.abc import Awaitable, Callable
+from datetime import UTC, datetime
 from typing import Any
 from uuid import UUID
 
 from fastapi import Request
-from sqlalchemy import func, insert, select, update
+from sqlalchemy import ColumnElement, func, insert, select, update
 from sqlalchemy.ext.asyncio import AsyncSession
 
 from app.access.resources import require_resource
@@ -29,6 +35,7 @@ from app.agreements.uploads import _scan_result
 from app.auth.deps import Ctx
 from app.complaints.models import ComplaintUpdate
 from app.complaints.resolver import ComplaintResolver
+from app.core.config import Settings
 from app.core.documents import DocumentStore
 from app.core.errors import Conflict, NotFound, ProblemError
 from app.core.evidence_images import InvalidImage, clean_evidence_image
@@ -36,6 +43,8 @@ from app.core.media import MediaNotFound, MediaTooLarge
 from app.core.scanning import Scanner
 from app.evidence.models import MAX_PER_ENTRY, MAX_PER_RECORD, EvidenceFile
 from app.evidence.schemas import EvidencePresignIn, EvidencePresignOut, FileLinkOut, FileOut
+from app.inspections.models import InspectionReport
+from app.inspections.resolver import InspectionResolver
 from app.listings.schemas import PresignedPostOut
 from app.viewings.rules import invalid
 
@@ -45,8 +54,10 @@ THUMB_TYPE = "image/webp"
 MAX_DISPLAY_NAME = 200
 UPLOAD_TTL_SECONDS = 3600
 LINK_SECONDS = 300
-TOO_MANY = "You can attach up to 5 files at a time"
-RECORD_FULL = "This record already has the maximum of 50 files"
+TOO_MANY = "You can attach up to {limit} files at a time"
+RECORD_FULL = "This record already has the maximum of {limit} files"
+INSPECTION_TOO_MANY = "You can add up to {limit} files at a time"
+INSPECTION_FULL = "This inspection already has the maximum of {limit} photos and files"
 NOT_USABLE = "One of the attached files cannot be used"
 WRONG_TYPE = "Attach a photo (JPEG, PNG or WebP) or a PDF"
 UNREADABLE = "This photo could not be read. Try a different photo."
@@ -84,6 +95,7 @@ class FileRow:
     complaint_id: UUID | None
     issue_update_id: UUID | None
     complaint_update_id: UUID | None
+    inspection_id: UUID | None
     uploaded_by: UUID
     object_key: str
     thumb_key: str | None
@@ -94,14 +106,73 @@ class FileRow:
     height: int | None
     scan_status: str
     purged_at: datetime | None
+    captured_at: datetime | None
+    created_at: datetime
 
     @property
     def record_id(self) -> UUID | None:
-        return _pick(self.subject_type, self.issue_id, self.complaint_id)
+        value: UUID | None = getattr(self, subject(self.subject_type).record_attr)
+        return value
 
     @property
     def update_id(self) -> UUID | None:
-        return _pick(self.subject_type, self.issue_update_id, self.complaint_update_id)
+        attr = subject(self.subject_type).update_attr
+        value: UUID | None = getattr(self, attr) if attr is not None else None
+        return value
+
+
+@dataclasses.dataclass(frozen=True)
+class Limits:
+    per_batch: int
+    per_record: int
+
+
+@dataclasses.dataclass(frozen=True)
+class Subject:
+    """How one record type uses evidence files (spec 8b, section 8)."""
+
+    kind: str
+    record_attr: str  # the EvidenceFile column holding the record id
+    update_attr: str | None  # the column holding the update id; None when files join the record
+    view_permission: str
+    limits: Callable[[Settings | None], Limits]
+    too_many: str  # with {limit}
+    record_full: str  # with {limit}
+    # Whether the caller may open a file linked to a record (after the view permission check).
+    visible: Callable[[Ctx, "FileRow"], Awaitable[bool]]
+    keep_capture_time: bool = False
+
+    @property
+    def record_column(self) -> Any:
+        return getattr(EvidenceFile, self.record_attr)
+
+    @property
+    def update_column(self) -> Any:
+        return getattr(EvidenceFile, self.update_attr) if self.update_attr else None
+
+
+_SUBJECTS: dict[str, Subject] = {}
+
+
+def register_subject(entry: Subject) -> None:
+    """Register a record type. The same entry again is harmless; a different one for the same
+    type is a programming error."""
+    existing = _SUBJECTS.get(entry.kind)
+    if existing is not None and existing != entry:
+        raise ValueError(f"a different evidence subject is already registered for {entry.kind!r}")
+    _SUBJECTS[entry.kind] = entry
+
+
+def subject(kind: str) -> Subject:
+    try:
+        return _SUBJECTS[kind]
+    except KeyError:
+        raise ValueError(f"unsupported evidence subject type: {kind!r}") from None
+
+
+def unlinked() -> ColumnElement[bool]:
+    """A file that belongs to no record yet: every record column is empty."""
+    return func.coalesce(*(s.record_column for s in _SUBJECTS.values())).is_(None)
 
 
 _COLUMNS = (
@@ -112,6 +183,7 @@ _COLUMNS = (
     EvidenceFile.complaint_id,
     EvidenceFile.issue_update_id,
     EvidenceFile.complaint_update_id,
+    EvidenceFile.inspection_id,
     EvidenceFile.uploaded_by,
     EvidenceFile.object_key,
     EvidenceFile.thumb_key,
@@ -122,6 +194,8 @@ _COLUMNS = (
     EvidenceFile.height,
     EvidenceFile.scan_status,
     EvidenceFile.purged_at,
+    EvidenceFile.captured_at,
+    EvidenceFile.created_at,
 )
 
 
@@ -150,42 +224,34 @@ def to_out(f: FileRow) -> FileOut:
         height=f.height,
         scan_status=f.scan_status,
         has_thumbnail=f.thumb_key is not None,
+        captured_at=f.captured_at,
+        created_at=f.created_at,
     )
 
 
-def _pick[T](subject_type: str, issue: T, complaint: T) -> T:
-    """Explicit dispatch on the record type: a type this module does not know (8b inspections
-    will add theirs) is a programming error, never a silent fallback to complaints."""
-    if subject_type == "issue":
-        return issue
-    if subject_type == "complaint":
-        return complaint
-    raise ValueError(f"unsupported evidence subject type: {subject_type!r}")
-
-
-def _record_column(subject_type: str) -> Any:
-    return _pick(subject_type, EvidenceFile.issue_id, EvidenceFile.complaint_id)
-
-
-def _update_column(subject_type: str) -> Any:
-    return _pick(subject_type, EvidenceFile.issue_update_id, EvidenceFile.complaint_update_id)
-
-
 async def files_of(db: AsyncSession, subject_type: str, record_id: UUID) -> list[FileRow]:
     """Every file linked to one record, oldest first."""
     rows = await db.execute(
         select(*_COLUMNS)
-        .where(_record_column(subject_type) == record_id)
+        .where(subject(subject_type).record_column == record_id)
         .order_by(EvidenceFile.created_at, EvidenceFile.id)
     )
     return [FileRow(*r) for r in rows]
 
 
+async def files_by_id(db: AsyncSession, file_ids: list[UUID]) -> dict[UUID, FileRow]:
+    """The files with these ids (any state), by id."""
+    if not file_ids:
+        return {}
+    rows = await db.execute(select(*_COLUMNS).where(EvidenceFile.id.in_(file_ids)))
+    return {r[0]: FileRow(*r) for r in rows}
+
+
 async def counts_of(db: AsyncSession, subject_type: str, record_ids: list[UUID]) -> dict[UUID, int]:
     """How many files each record has (for list rows)."""
     if not record_ids:
         return {}
-    column = _record_column(subject_type)
+    column = subject(subject_type).record_column
     rows = await db.execute(
         select(column, func.count()).where(column.in_(record_ids)).group_by(column)
     )
@@ -220,7 +286,7 @@ async def presign(
 ) -> EvidencePresignOut:
     """The caller has checked that the person may add files here. The upload is bound to the
     caller and the staging for the confirm call."""
-    _pick(staging.subject_type, None, None)  # refuses a record type this module cannot serve
+    subject(staging.subject_type)  # refuses a record type this module cannot serve
     max_bytes: int = request.app.state.settings.evidence_max_bytes
     if body.size_bytes > max_bytes:
         raise invalid("size_bytes", TOO_LARGE, body.size_bytes)
@@ -248,16 +314,20 @@ async def presign(
     )
 
 
-async def _clean(request: Request, data: bytes, source_type: str) -> tuple[bytes, str, Any]:
-    """(stored bytes, stored type, cleaned image or None). PDFs are stored as uploaded."""
+async def _clean(
+    request: Request, data: bytes, source_type: str, *, capture_time: bool
+) -> tuple[bytes, str, Any]:
+    """(stored bytes, stored type, cleaned image or None). PDFs are stored as uploaded. With
+    `capture_time` the photo's device capture time is read before its metadata is dropped."""
     if source_type == PDF:
         return data, PDF, None
     slots: asyncio.Semaphore = request.app.state.photo_slots
     max_edge: int = request.app.state.settings.evidence_max_edge
+    extra = {"uploaded_at": datetime.now(UTC)} if capture_time else {}
     try:
         async with slots:
             cleaned = await asyncio.to_thread(
-                clean_evidence_image, data, source_type, max_edge=max_edge
+                clean_evidence_image, data, source_type, max_edge=max_edge, **extra
             )
     except InvalidImage as exc:
         raise invalid("file_id", UNREADABLE, None) from exc
@@ -294,7 +364,10 @@ async def confirm(
     source_type = sniff(data)
     if source_type not in SOURCE_TYPES:
         raise invalid("file_id", WRONG_TYPE, None)
-    stored, content_type, image = await _clean(request, data, source_type)
+    entry = subject(str(bound["subject_type"]))
+    stored, content_type, image = await _clean(
+        request, data, source_type, capture_time=entry.keep_capture_time
+    )
     # Consume the binding atomically before anything is stored: of two simultaneous or repeated
     # confirms only one gets it, so the stored object cannot be overwritten afterwards.
     if await redis.getdel(_binding_key(file_id)) is None:
@@ -307,24 +380,30 @@ async def confirm(
         await store.put(thumb_key, image.thumb, content_type=THUMB_TYPE)
     name = display_filename(bound["filename"], content_type)[:MAX_DISPLAY_NAME]
     tenancy_id = UUID(bound["tenancy_id"]) if bound["tenancy_id"] else None
-    await ctx.db.execute(
-        insert(EvidenceFile).values(
-            id=file_id,
-            agency_id=ctx.agency_id,
-            subject_type=subject_type,
-            property_id=UUID(bound["property_id"]),
-            tenancy_id=tenancy_id,
-            uploaded_by=ctx.user_id,
-            object_key=key,
-            thumb_key=thumb_key,
-            display_filename=name,
-            content_type=content_type,
-            size_bytes=len(stored),
-            width=image.width if image is not None else None,
-            height=image.height if image is not None else None,
-            sha256=hashlib.sha256(stored).hexdigest(),
+    captured_at = image.captured_at if image is not None and entry.keep_capture_time else None
+    created_at: datetime = (
+        await ctx.db.execute(
+            insert(EvidenceFile)
+            .values(
+                id=file_id,
+                agency_id=ctx.agency_id,
+                subject_type=subject_type,
+                property_id=UUID(bound["property_id"]),
+                tenancy_id=tenancy_id,
+                uploaded_by=ctx.user_id,
+                object_key=key,
+                thumb_key=thumb_key,
+                display_filename=name,
+                content_type=content_type,
+                size_bytes=len(stored),
+                width=image.width if image is not None else None,
+                height=image.height if image is not None else None,
+                sha256=hashlib.sha256(stored).hexdigest(),
+                captured_at=captured_at,
+            )
+            .returning(EvidenceFile.created_at)
         )
-    )
+    ).scalar_one()
     await audit(
         ctx.db,
         agency_id=ctx.agency_id,
@@ -343,6 +422,7 @@ async def confirm(
         complaint_id=None,
         issue_update_id=None,
         complaint_update_id=None,
+        inspection_id=None,
         uploaded_by=ctx.user_id,
         object_key=key,
         thumb_key=thumb_key,
@@ -353,6 +433,8 @@ async def confirm(
         height=image.height if image is not None else None,
         scan_status="pending",
         purged_at=None,
+        captured_at=captured_at,
+        created_at=created_at,
     )
     return (await refresh(ctx.db, store, scanner, [row]))[0]
 
@@ -364,14 +446,18 @@ async def link(
     subject_type: str,
     property_id: UUID,
     record_id: UUID,
-    update_id: UUID,
+    update_id: UUID | None,
+    settings: Settings | None = None,
 ) -> int:
-    """Link staged files to a record and the update that adds them (spec 7.1): each must be
-    the caller's own, staged for the same record type and property, unlinked, not purged, and
-    `clean` or `pending`; at most 5 per entry and 50 per record. Returns the number linked."""
+    """Link staged files to a record (and, for record types with updates, the update that adds
+    them; spec 8a 7.1, 8b 7.3): each must be the caller's own, staged for the same record type
+    and property, linked to no record, not purged, and `clean` or `pending`; the per-call and
+    per-record limits come from the subject. Returns the number linked."""
+    entry = subject(subject_type)
+    limits = entry.limits(settings)
     ids = list(dict.fromkeys(file_ids))
-    if len(ids) > MAX_PER_ENTRY:
-        raise invalid("file_ids", TOO_MANY, None)
+    if len(ids) > limits.per_batch:
+        raise invalid("file_ids", entry.too_many.format(limit=limits.per_batch), None)
     if not ids:
         return 0
     rows = [
@@ -388,28 +474,121 @@ async def link(
         and f.property_id == property_id
         and f.issue_id is None
         and f.complaint_id is None
+        and f.inspection_id is None
         and f.purged_at is None
         and f.scan_status in ("pending", "clean")
     ]
     if len(usable) != len(ids):
         raise invalid("file_ids", NOT_USABLE, None)
     existing = (
-        await ctx.db.execute(select(func.count()).where(_record_column(subject_type) == record_id))
+        await ctx.db.execute(select(func.count()).where(entry.record_column == record_id))
     ).scalar_one()
-    if existing + len(ids) > MAX_PER_RECORD:
-        raise invalid("file_ids", RECORD_FULL, None)
-    await ctx.db.execute(
-        update(EvidenceFile)
-        .where(EvidenceFile.id.in_(ids))
-        .values({_record_column(subject_type): record_id, _update_column(subject_type): update_id})
-    )
+    if existing + len(ids) > limits.per_record:
+        raise invalid("file_ids", entry.record_full.format(limit=limits.per_record), None)
+    values: dict[Any, UUID | None] = {entry.record_column: record_id}
+    if entry.update_column is not None:
+        values[entry.update_column] = update_id
+    await ctx.db.execute(update(EvidenceFile).where(EvidenceFile.id.in_(ids)).values(values))
     return len(ids)
 
 
+async def _issue_visible(ctx: Ctx, f: FileRow) -> bool:
+    """Whoever can see the issue (spec 8a, 6.2)."""
+    try:
+        await require_resource(ctx, "issue", f.issue_id)  # type: ignore[arg-type]
+    except NotFound:
+        return False
+    return True
+
+
+async def _complaint_visible(ctx: Ctx, f: FileRow) -> bool:
+    """The `full` level only, and files of internal entries only for the managing side."""
+    if f.complaint_id is None or await ComplaintResolver().level(ctx, f.complaint_id) != "full":
+        return False
+    if f.complaint_update_id is not None and not ctx.has("complaints.manage"):
+        visibility = (
+            await ctx.db.execute(
+                select(ComplaintUpdate.visibility).where(
+                    ComplaintUpdate.id == f.complaint_update_id
+                )
+            )
+        ).scalar_one()
+        return bool(visibility == "shared")
+    return True
+
+
+async def _inspection_visible(ctx: Ctx, f: FileRow) -> bool:
+    """Spec 8b, section 8: the managing side always (the draft included); landlords when the
+    file is in a published version; tenants when it is in a version shared with them."""
+    if f.inspection_id is None:
+        return False
+    level = await InspectionResolver().level(ctx, f.inspection_id)
+    if level == "manage":
+        return True
+    if level is None:
+        return False
+    stmt = select(InspectionReport.id).where(
+        InspectionReport.inspection_id == f.inspection_id,
+        InspectionReport.file_ids.contains([f.id]),
+    )
+    if level == "tenant":
+        stmt = stmt.where(InspectionReport.shared_with_tenants_at.is_not(None))
+    return (await ctx.db.execute(stmt.limit(1))).first() is not None
+
+
+def _case_limits(settings: Settings | None) -> Limits:
+    return Limits(MAX_PER_ENTRY, MAX_PER_RECORD)
+
+
+def _inspection_limits(settings: Settings | None) -> Limits:
+    if settings is None:
+        return Limits(10, 200)  # the settings' defaults (spec 5.12)
+    return Limits(settings.inspection_files_per_batch, settings.inspection_max_files)
+
+
+register_subject(
+    Subject(
+        kind="issue",
+        record_attr="issue_id",
+        update_attr="issue_update_id",
+        view_permission="issues.view",
+        limits=_case_limits,
+        too_many=TOO_MANY,
+        record_full=RECORD_FULL,
+        visible=_issue_visible,
+    )
+)
+register_subject(
+    Subject(
+        kind="complaint",
+        record_attr="complaint_id",
+        update_attr="complaint_update_id",
+        view_permission="complaints.view",
+        limits=_case_limits,
+        too_many=TOO_MANY,
+        record_full=RECORD_FULL,
+        visible=_complaint_visible,
+    )
+)
+register_subject(
+    Subject(
+        kind="inspection",
+        record_attr="inspection_id",
+        update_attr=None,
+        view_permission="inspections.view",
+        limits=_inspection_limits,
+        too_many=INSPECTION_TOO_MANY,
+        record_full=INSPECTION_FULL,
+        visible=_inspection_visible,
+        keep_capture_time=True,
+    )
+)
+
+
 async def _visible_file(ctx: Ctx, file_id: UUID) -> FileRow:
-    """The file, if the caller may open it (spec 6.2): staged files only for their uploader;
-    linked ones for whoever can see the record, complaint files only at the `full` level, and
-    files of internal complaint entries only for the managing side. Anything else is 404."""
+    """The file, if the caller may open it (spec 8a 6.2, 8b 8): staged files only for their
+    uploader; linked ones for holders of the subject's view permission whom the subject lets
+    see it. Anything else is 404."""
     r = (await ctx.db.execute(select(*_COLUMNS).where(EvidenceFile.id == file_id))).one_or_none()
     if r is None:
         raise NotFound(FILE_NOT_FOUND)
@@ -418,28 +597,10 @@ async def _visible_file(ctx: Ctx, file_id: UUID) -> FileRow:
         if f.uploaded_by != ctx.user_id:
             raise NotFound(FILE_NOT_FOUND)
         return f
-    if not ctx.has(f"{f.subject_type}s.view"):  # the route accepts either view permission
-        raise NotFound(FILE_NOT_FOUND)
-    if f.subject_type == "issue":
-        try:
-            await require_resource(ctx, "issue", f.record_id)
-        except NotFound as exc:
-            raise NotFound(FILE_NOT_FOUND) from exc
-        return f
-    if f.subject_type != "complaint":
-        raise ValueError(f"unsupported evidence subject type: {f.subject_type!r}")
-    if await ComplaintResolver().level(ctx, f.record_id) != "full":
+    entry = subject(f.subject_type)
+    # The route accepts any view permission: the file's own subject decides.
+    if not ctx.has(entry.view_permission) or not await entry.visible(ctx, f):
         raise NotFound(FILE_NOT_FOUND)
-    if f.complaint_update_id is not None and not ctx.has("complaints.manage"):
-        visibility = (
-            await ctx.db.execute(
-                select(ComplaintUpdate.visibility).where(
-                    ComplaintUpdate.id == f.complaint_update_id
-                )
-            )
-        ).scalar_one()
-        if visibility != "shared":
-            raise NotFound(FILE_NOT_FOUND)
     return f
 
 
````

Diff for `backend/app/evidence/router.py`:

````diff
diff --git a/backend/app/evidence/router.py b/backend/app/evidence/router.py
index 9a8f79e..9c4fdf2 100644
--- a/backend/app/evidence/router.py
+++ b/backend/app/evidence/router.py
@@ -8,9 +8,9 @@ from app.evidence import files
 from app.evidence.schemas import FileLinkOut, FileOut
 
 router = APIRouter(prefix="/api/v1", tags=["evidence"])
-# Everyone who can add to or read an issue or a complaint holds one of these; the file's own
-# record decides the rest (spec 6.2).
-_evidence = require("issues.view", "complaints.view")
+# Everyone who can add to or read an issue, a complaint or an inspection holds one of these; the
+# file's own subject decides the rest (spec 8a 6.2, 8b 8).
+_evidence = require("issues.view", "complaints.view", "inspections.view")
 
 
 @router.post("/evidence/{file_id}/confirm", response_model=FileOut)
````

Diff for `backend/app/evidence/schemas.py`:

````diff
diff --git a/backend/app/evidence/schemas.py b/backend/app/evidence/schemas.py
index 8e0e9ae..394fec1 100644
--- a/backend/app/evidence/schemas.py
+++ b/backend/app/evidence/schemas.py
@@ -1,3 +1,4 @@
+from datetime import datetime
 from typing import Literal
 from uuid import UUID
 
@@ -22,8 +23,10 @@ class EvidencePresignOut(BaseModel):
 
 
 class FileOut(BaseModel):
-    """An evidence file as every audience sees it (spec 7.1). `content_type` is the stored,
-    cleaned type: WebP photos are stored as JPEG."""
+    """An evidence file as every audience sees it (spec 8a 7.1, 8b 7.3). `content_type` is the
+    stored, cleaned type: WebP photos are stored as JPEG. `captured_at` is the device time an
+    inspection photo was taken (not verified), null for other files; `created_at` is when the
+    server received it."""
 
     id: UUID
     display_filename: str
@@ -33,6 +36,8 @@ class FileOut(BaseModel):
     height: int | None
     scan_status: ScanStatus
     has_thumbnail: bool
+    captured_at: datetime | None
+    created_at: datetime
 
 
 class FileLinkOut(BaseModel):
````

- [ ] **Step 4: Run the tests and the gate**

```bash
cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest -q --deselect tests/integration/test_deps.py::test_rotated_token_is_saved_even_if_the_request_is_cancelled
```

Expected: the full backend suite passes (1,466 tests in the verified build); the 8a evidence tests pass unchanged.

- [ ] **Step 5: Commit**

```bash
git add backend/app/cases/retention.py backend/app/core/evidence_images.py backend/app/evidence/files.py backend/app/evidence/router.py backend/app/evidence/schemas.py backend/tests/image_factory.py backend/tests/integration/test_evidence_api.py backend/tests/unit/test_evidence_images.py backend/tests/unit/test_evidence_subjects.py
git commit -m "feat(evidence): subject registry, inspection files and photo capture time" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```

