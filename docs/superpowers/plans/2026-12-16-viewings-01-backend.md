# Viewings Part 01: Backend Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The `viewings` table with row-level security and its three permissions; the viewings API (request from a listing slug, list, summary, detail, book or move, confirm, cancel, record the outcome) with rate limits, per-record access and audit rows; the isolation matrix for every new route; closing a listing (by hand or by activating a tenancy) and approving an application cancel open viewings; the application shows its viewing; erasure and the daily retention job cover viewings; regenerated client types.

**Architecture:** New module `app/viewings/` (models, rules, schemas, repository, resolver, service, router, cascade), following `app/applications/`. The request route uses `require_user` and the same listing gate and lock order as `POST /apply/{slug}` (`published_listing_agency`, then property, then listing). Every action reads the row and changes it with one conditional `UPDATE` on the status and `updated_at` it read, so of two concurrent actions exactly one wins and the loser gets 409. `cancel_open_viewings` in `app/viewings/cascade.py` is called inside the caller's transaction by the listing close route, tenancy activation and application approval. The application's viewing is derived at read time by `latest_for_application`. Erasure and retention reuse `blank_viewing_personal_data`.

**Tech Stack:** As the marketplace plans (Python 3.12, uv, FastAPI, SQLAlchemy 2 async, asyncpg, Alembic, Pydantic v2, Redis; pytest, testcontainers). No new dependencies.

**Spec:** `docs/superpowers/specs/2026-12-16-viewings-design.md`, sections 2, 3 (items 1 to 5), 4, 5, 6, 7, 10, 11 (backend items). Overview, contracts and plan-writer notes: `docs/superpowers/plans/2026-12-16-viewings-00-overview.md`.

## Global Constraints

Everything in the overview's "Global Constraints" applies. In addition, for this part:

- Viewing audit metadata holds ids and codes only (`listing_id`, `reason`, `outcome`), never names, phone numbers, messages, notes, instructions or times.
- Every verbatim message is in the overview's "Messages, verbatim" table; the field rules raise `RequestValidationError` with `loc ["body", field]` so the message is exactly the spec's.
- Integration tests make their own agencies, listings and users and assert on their own rows only (the session database is shared and never truncated).

## Plan-writer notes

The overview's notes 1 to 12 apply to this part. Specific to it:

1. **Why the field rules are in `rules.py`.** A Pydantic validator would prefix the message with "Value error, ". The request and booking rules are plain functions that raise `RequestValidationError` with the exact text, called by the service before any database work.
2. **Positive controls in the matrix.** The matrix world gains one viewing requested by the world's applicant. `viewings.request` routes are exercised as that applicant (as `applications.apply` routes already are); `cancel` accepts `viewings.manage` or `viewings.request`, recorded in a new `ALSO_ACCEPTS` map next to `OWN_ROUTES`.
3. **`/viewings/summary`** has no record id, so it joins `AGENCY_SCOPED_EXEMPT` (an operator without a membership must still get 403 there, which the existing operator test checks). `POST /viewings/request/{slug}` joins `OPEN_EXEMPT` next to `POST /apply/{slug}`.
4. **Existing tests that pin seeds or outputs** change in the task that changes them: the role matrix and the landlord's `/auth/me` permissions (B-1); the purge output and the erasure audit metadata (B-4).

## File Structure

| File | Responsibility | Task |
|---|---|---|
| `backend/migrations/versions/0014_viewings.py` (create) | Table, indexes, row-level security, grants, permissions 24 to 26 and role grants | B-1 |
| `backend/app/viewings/__init__.py`, `models.py` (create) | ORM model and status constants | B-1 |
| `backend/app/models_registry.py` (modify) | Registers the model | B-1 |
| `backend/tests/factories.py` (modify) | `create_viewing` | B-1 |
| `backend/tests/integration/test_viewings_schema.py` (create) | Row-level security, keys, every check, one open viewing, downgrade | B-1 |
| `backend/tests/integration/test_reference_data.py`, `test_auth_routes.py` (modify) | New role grants | B-1 |
| `backend/app/viewings/rules.py`, `schemas.py`, `repository.py`, `resolver.py`, `service.py`, `router.py` (create) | The API | B-2 |
| `backend/app/core/config.py`, `backend/app/main.py`, `backend/app/auth/deps.py` (modify) | Rate setting; router and resolver; the user-only route list | B-2 |
| `backend/tests/unit/test_viewing_rules.py`, `backend/tests/integration/test_viewings_api.py` (create) | Rules; every route, refusal, race, list order, audiences, audit | B-2 |
| `backend/tests/isolation/test_isolation_matrix.py` (modify) | Every new route classified and in the matrix | B-2 |
| `backend/app/viewings/cascade.py` (create) | Cancel open viewings of a listing | B-3 |
| `backend/app/listings/service.py`, `backend/app/tenancies/service.py`, `backend/app/applications/decisions.py` (modify) | Call the cascade | B-3 |
| `backend/app/applications/schemas.py`, `service.py` (modify); `backend/app/viewings/repository.py` (modify) | `ApplicationOut.viewing` | B-3 |
| `backend/tests/integration/test_viewings_lifecycle.py` (create) | Close, activation, approval, take-down, the application's viewing | B-3 |
| `backend/app/people/erasure.py`, `repository.py`, `schemas.py`, `retention.py` (modify); `backend/app/cli.py` (modify) | Blocker, blanking, purge, membership rule, purge output | B-4 |
| `backend/tests/integration/test_viewings_erasure_retention.py` (create); `test_retention.py`, `test_people_api.py`, `test_marketplace_reports.py` (modify) | Erasure and retention | B-4 |
| `frontend/openapi.json`, `frontend/src/api/schema.d.ts`, `public-site/src/api/schema.d.ts` (regenerate); `frontend/src/test/fixtures.ts` (modify) | Client types; `viewing: null` in two fixtures | B-4 |

## Task graph

| ID | Task | Depends on |
|---|---|---|
| B-1 | Migration 0014, model, permissions and role grants | - |
| B-2 | Viewings API, rate limit, audit and the isolation matrix | B-1 |
| B-3 | Listing close and approval cancel open viewings; the application's viewing | B-2 |
| B-4 | Erasure, retention, purge output; regenerated client types | B-3 |

---

### Task B-1: Migration 0014, model, permissions and role grants

**Depends on:** nothing (first task of the plan).

**Files:**
- Create: `backend/app/viewings/__init__.py`, `backend/app/viewings/models.py`, `backend/migrations/versions/0014_viewings.py`, `backend/tests/integration/test_viewings_schema.py`
- Modify: `backend/app/models_registry.py`, `backend/tests/factories.py`, `backend/tests/integration/test_auth_routes.py`, `backend/tests/integration/test_reference_data.py`

**Interfaces:**
- Consumes: `listings (agency_id, id, property_id)` unique key (migration 0006), `roles`, `permissions`, `role_permissions`; `app.access.models.Base`; test helpers `assert_agency_isolated`, `assert_write_rejected`, `forced_rls_tables` (`tests/rls_helpers.py`).
- Produces:
  - Table `viewings` exactly as the overview's database contract, policy `agency_isolation`, grants `SELECT, INSERT, UPDATE` to `app_user`.
  - Permissions `viewings.view` (24), `viewings.manage` (25), `viewings.request` (26) and their role grants.
  - `app.viewings.models`: `Viewing`, `VIEWING_STATUSES`, `OPEN_VIEWING_STATUSES`, `ENDED_VIEWING_STATUSES`, `OUTCOMES`, `DAY_PARTS`, `DURATIONS`, `CANCEL_REASONS`.
  - Factory `create_viewing(engine, agency_id, listing_id, requester_user_id, *, status="requested", starts_at=None, ended_at=None, message="Could I see it on a Saturday?", staff_note=None, cancel_reason="other", confirmed=False) -> UUID`.

What this task proves: the table is agency-isolated (no scope and another agency's scope see nothing; a row with another agency's id is refused; the runtime role cannot delete); the composite key refuses another agency's listing; every check constraint holds; one open viewing per listing and person, while ended ones do not count; downgrade removes the table and permissions and upgrade restores ids 24 to 26; the role grants match spec 5.2 exactly.

- [ ] **Step 1: Write the failing tests**

The factory writes a viewing directly with the fields its status needs, so later tests can start from any state.

`backend/tests/factories.py` (change):
```diff
diff --git a/backend/tests/factories.py b/backend/tests/factories.py
index 2d57e54..97fa181 100644
--- a/backend/tests/factories.py
+++ b/backend/tests/factories.py
@@ -1,6 +1,7 @@
+import json
 import secrets
 import uuid
-from datetime import date, timedelta
+from datetime import UTC, date, datetime, timedelta
 from typing import Any
 from uuid import UUID
 
@@ -567,3 +568,65 @@ async def take_down_row(
             {"l": listing_id, "o": operator, "r": reason},
         )
     await sync_listing(engine, agency_id, listing_id)
+
+
+async def create_viewing(
+    engine: AsyncEngine,
+    agency_id: UUID,
+    listing_id: UUID,
+    requester_user_id: UUID,
+    *,
+    status: str = "requested",
+    starts_at: datetime | None = None,
+    ended_at: datetime | None = None,
+    message: str | None = "Could I see it on a Saturday?",
+    staff_note: str | None = None,
+    cancel_reason: str = "other",
+    confirmed: bool = False,
+) -> UUID:
+    """A viewing written directly (test shortcut), with the fields its status needs: booked
+    statuses get a time (3 days ahead when scheduled, a day ago once ended) booked by the
+    requester; `ended_at` is the outcome or cancellation time (default now)."""
+    booked = status in ("scheduled", "attended", "no_show")
+    if booked and starts_at is None:
+        starts_at = datetime.now(UTC) + timedelta(days=3 if status == "scheduled" else -1)
+    ended = ended_at or datetime.now(UTC)
+    preferred = [{"date": (date.today() + timedelta(days=2)).isoformat(), "part": "morning"}]
+    async with engine.begin() as conn:
+        await _scoped(conn, agency_id)
+        viewing_id: UUID = (
+            await conn.execute(
+                text(
+                    "INSERT INTO viewings (agency_id, listing_id, property_id, requester_user_id, "
+                    "status, preferred_times, message, starts_at, duration_minutes, scheduled_by, "
+                    "scheduled_at, applicant_confirmed_at, outcome_by, outcome_at, staff_note, "
+                    "cancelled_by, cancelled_at, cancel_reason) "
+                    "SELECT :a, l.id, l.property_id, :u, :s, CAST(:pt AS jsonb), :msg, :starts, "
+                    "CASE WHEN :booked THEN 30 END, CASE WHEN :booked THEN CAST(:u AS uuid) END, "
+                    "CASE WHEN :booked THEN now() END, CASE WHEN :confirmed THEN now() END, "
+                    "CASE WHEN :outcome THEN CAST(:u AS uuid) END, "
+                    "CASE WHEN :outcome THEN CAST(:ended AS timestamptz) END, :note, "
+                    "CASE WHEN :cancelled THEN CAST(:u AS uuid) END, "
+                    "CASE WHEN :cancelled THEN CAST(:ended AS timestamptz) END, "
+                    "CASE WHEN :cancelled THEN CAST(:reason AS text) END "
+                    "FROM listings l WHERE l.id = :l RETURNING id"
+                ),
+                {
+                    "a": agency_id,
+                    "l": listing_id,
+                    "u": requester_user_id,
+                    "s": status,
+                    "pt": json.dumps(preferred),
+                    "msg": message,
+                    "starts": starts_at,
+                    "booked": booked,
+                    "confirmed": confirmed,
+                    "outcome": status in ("attended", "no_show"),
+                    "ended": ended,
+                    "note": staff_note,
+                    "cancelled": status == "cancelled",
+                    "reason": cancel_reason,
+                },
+            )
+        ).scalar_one()
+    return viewing_id
```

`backend/tests/integration/test_auth_routes.py` (change):
```diff
diff --git a/backend/tests/integration/test_auth_routes.py b/backend/tests/integration/test_auth_routes.py
index 6c2d8c7..0eff1a8 100644
--- a/backend/tests/integration/test_auth_routes.py
+++ b/backend/tests/integration/test_auth_routes.py
@@ -54,6 +54,7 @@ async def test_invited_landlord_logs_in_and_membership_activates(
         "properties.set_approval",
         "properties.view",
         "tenancies.view",
+        "viewings.view",
     ]
     assert body["csrf_token"] and "mfa_setup_required" not in body
 
```

`backend/tests/integration/test_reference_data.py` (change):
```diff
diff --git a/backend/tests/integration/test_reference_data.py b/backend/tests/integration/test_reference_data.py
index 6318ae3..3d39357 100644
--- a/backend/tests/integration/test_reference_data.py
+++ b/backend/tests/integration/test_reference_data.py
@@ -27,6 +27,8 @@ EXPECTED = {
         "applications.decide",
         "people.view",
         "personal_data.erase",
+        "viewings.view",
+        "viewings.manage",
     },
     "agency_staff": {
         "staff.view",
@@ -40,6 +42,8 @@ EXPECTED = {
         "applications.review",
         "applications.decide",
         "people.view",
+        "viewings.view",
+        "viewings.manage",
     },
     # properties.manage_own and listings.manage_own: migration 0012.
     "landlord": {
@@ -51,9 +55,17 @@ EXPECTED = {
         "listings.manage_own",
         "applications.view",
         "applications.decide",
+        "viewings.view",
     },
     "tenant": {"profile.view", "tenancies.view"},
-    "applicant": {"profile.view", "applications.view", "applications.apply"},
+    # viewings.*: migration 0014.
+    "applicant": {
+        "profile.view",
+        "applications.view",
+        "applications.apply",
+        "viewings.view",
+        "viewings.request",
+    },
     # agency_admin's grants without staff management, plus workspace.manage (migration 0011).
     "owner_landlord": {
         "audit.view",
@@ -69,6 +81,8 @@ EXPECTED = {
         "people.view",
         "personal_data.erase",
         "workspace.manage",
+        "viewings.view",
+        "viewings.manage",
     },
     # Migration 0013: the platform operator (never a membership role).
     "platform_operator": {
```

`backend/tests/integration/test_viewings_schema.py` (create):
```python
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
```

- [ ] **Step 2: Run the tests to verify they fail**

Run (from `backend/`): `uv run pytest -q tests/integration/test_viewings_schema.py tests/integration/test_reference_data.py tests/integration/test_auth_routes.py`
Expected: FAIL: the schema tests error with `relation "viewings" does not exist` (the factory is in this step, the table is not), and the role matrix and the landlord's `/auth/me` permissions miss the `viewings.*` keys.

- [ ] **Step 3: Add migration 0014, the model and its registration**

`backend/app/models_registry.py` (change):
```diff
diff --git a/backend/app/models_registry.py b/backend/app/models_registry.py
index c2c44e7..0314fb9 100644
--- a/backend/app/models_registry.py
+++ b/backend/app/models_registry.py
@@ -10,6 +10,7 @@ from app.listings import models as listings_models
 from app.marketplace import models as marketplace_models
 from app.properties import models as properties_models
 from app.tenancies import models as tenancies_models
+from app.viewings import models as viewings_models
 
 __all__ = [
     "Base",
@@ -19,4 +20,5 @@ __all__ = [
     "marketplace_models",
     "properties_models",
     "tenancies_models",
+    "viewings_models",
 ]
```

`backend/app/viewings/__init__.py` (create): an empty file (`touch backend/app/viewings/__init__.py`).

`backend/app/viewings/models.py` (create):
```python
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, ForeignKeyConstraint, SmallInteger, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.access.models import Base

VIEWING_STATUSES = ("requested", "scheduled", "attended", "no_show", "cancelled")
OPEN_VIEWING_STATUSES = ("requested", "scheduled")
ENDED_VIEWING_STATUSES = ("attended", "no_show", "cancelled")
OUTCOMES = ("attended", "no_show")
DAY_PARTS = ("morning", "afternoon", "evening")
DURATIONS = (15, 30, 45, 60)
CANCEL_REASONS = (
    "applicant_cancelled",
    "no_longer_available",
    "no_suitable_time",
    "listing_closed",
    "other",
)


class Viewing(Base):
    __tablename__ = "viewings"
    __table_args__ = (
        ForeignKeyConstraint(
            ["agency_id", "listing_id", "property_id"],
            ["listings.agency_id", "listings.id", "listings.property_id"],
        ),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("agencies.id"))
    listing_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    property_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    requester_user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(Text, server_default="requested")
    preferred_times: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    message: Mapped[str | None] = mapped_column(Text)
    starts_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_minutes: Mapped[int | None] = mapped_column(SmallInteger)
    arrival_instructions: Mapped[str | None] = mapped_column(Text)
    scheduled_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    applicant_confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    outcome_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    outcome_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    staff_note: Mapped[str | None] = mapped_column(Text)
    cancelled_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_reason: Mapped[str | None] = mapped_column(Text)
    erased_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
```

`backend/migrations/versions/0014_viewings.py` (create):
```python
"""viewings: viewing requests, bookings and outcomes, with their three permissions

Revision ID: 0014
Revises: 0013
"""

from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None

AGENCY = "nullif(current_setting('app.agency_id', true), '')::uuid"
VIEWING_PERMISSIONS = ("viewings.view", "viewings.manage", "viewings.request")
# Spec 5.2. owner_landlord is listed explicitly: migration 0011 copied the agency admin's
# permissions once and does not follow later additions.
ROLE_GRANTS = {
    "viewings.view": ("agency_admin", "agency_staff", "owner_landlord", "landlord", "applicant"),
    "viewings.manage": ("agency_admin", "agency_staff", "owner_landlord"),
    "viewings.request": ("applicant",),
}

UPGRADE = [
    """
    CREATE TABLE viewings (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL REFERENCES agencies (id),
      listing_id uuid NOT NULL,
      property_id uuid NOT NULL,
      requester_user_id uuid NOT NULL REFERENCES users (id),
      status text NOT NULL DEFAULT 'requested'
        CHECK (status IN ('requested', 'scheduled', 'attended', 'no_show', 'cancelled')),
      preferred_times jsonb NOT NULL,
      message text CHECK (message IS NULL OR char_length(message) <= 1000),
      starts_at timestamptz,
      duration_minutes smallint CHECK (duration_minutes IN (15, 30, 45, 60)),
      arrival_instructions text
        CHECK (arrival_instructions IS NULL OR char_length(arrival_instructions) <= 500),
      scheduled_by uuid REFERENCES users (id),
      scheduled_at timestamptz,
      applicant_confirmed_at timestamptz,
      outcome_by uuid REFERENCES users (id),
      outcome_at timestamptz,
      staff_note text CHECK (staff_note IS NULL OR char_length(staff_note) <= 1000),
      cancelled_by uuid REFERENCES users (id),
      cancelled_at timestamptz,
      cancel_reason text CHECK (cancel_reason IN
        ('applicant_cancelled', 'no_longer_available', 'no_suitable_time', 'listing_closed',
         'other')),
      erased_at timestamptz,
      created_at timestamptz NOT NULL DEFAULT now(),
      updated_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (agency_id, id),
      FOREIGN KEY (agency_id, listing_id, property_id)
        REFERENCES listings (agency_id, id, property_id),
      CONSTRAINT viewings_booked_fields CHECK (
        status NOT IN ('scheduled', 'attended', 'no_show')
        OR (starts_at IS NOT NULL AND duration_minutes IS NOT NULL
            AND scheduled_by IS NOT NULL AND scheduled_at IS NOT NULL)
      ),
      CONSTRAINT viewings_outcome_fields CHECK (
        (status IN ('attended', 'no_show')) = (outcome_at IS NOT NULL)
        AND (outcome_at IS NULL OR outcome_by IS NOT NULL)
      ),
      CONSTRAINT viewings_cancel_fields CHECK (
        (status = 'cancelled') = (cancelled_at IS NOT NULL)
        AND (cancelled_at IS NULL) = (cancel_reason IS NULL)
      ),
      CONSTRAINT viewings_confirm_fields
        CHECK (applicant_confirmed_at IS NULL OR status <> 'requested'),
      CONSTRAINT viewings_preferred_count CHECK (
        CASE WHEN jsonb_typeof(preferred_times) = 'array'
          THEN jsonb_array_length(preferred_times) BETWEEN 1 AND 3
          ELSE false END
      )
    )
    """,
    """
    CREATE UNIQUE INDEX viewings_one_open ON viewings (listing_id, requester_user_id)
      WHERE status IN ('requested', 'scheduled')
    """,
    "CREATE INDEX viewings_agency_status_idx ON viewings (agency_id, status, starts_at)",
    "CREATE INDEX viewings_listing_idx ON viewings (agency_id, listing_id)",
    "CREATE INDEX viewings_requester_idx ON viewings (requester_user_id, listing_id)",
    "ALTER TABLE viewings ENABLE ROW LEVEL SECURITY",
    "ALTER TABLE viewings FORCE ROW LEVEL SECURITY",
    f"""
    CREATE POLICY agency_isolation ON viewings
      USING (agency_id = {AGENCY}) WITH CHECK (agency_id = {AGENCY})
    """,
    # No DELETE: rows are kept and blanked, as applications are.
    "GRANT SELECT, INSERT, UPDATE ON viewings TO app_user",
    "INSERT INTO permissions (id, key, description) VALUES (24, 'viewings.view', 'View viewings')",
    """
    INSERT INTO permissions (id, key, description)
      VALUES (25, 'viewings.manage', 'Book, move, cancel and record the outcome of viewings')
    """,
    """
    INSERT INTO permissions (id, key, description)
      VALUES (26, 'viewings.request', 'Request and cancel own viewings')
    """,
    *(
        f"""
        INSERT INTO role_permissions (role_id, permission_id)
          SELECT r.id, p.id FROM roles r, permissions p
          WHERE p.key = '{permission}' AND r.key IN ('{"', '".join(roles)}')
        """  # noqa: S608 - constants only, no user input
        for permission, roles in ROLE_GRANTS.items()
    ),
]

DOWNGRADE = [
    f"""
    DELETE FROM role_permissions
      WHERE permission_id IN (SELECT id FROM permissions WHERE key IN {VIEWING_PERMISSIONS!r})
    """,  # noqa: S608 - constants only, no user input
    f"DELETE FROM permissions WHERE key IN {VIEWING_PERMISSIONS!r}",  # noqa: S608 - constants only
    "REVOKE ALL ON viewings FROM app_user",
    "DROP TABLE viewings",
]


def upgrade() -> None:
    # One statement per call: asyncpg cannot run multiple commands in one execute.
    for stmt in UPGRADE:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in DOWNGRADE:
        op.execute(stmt)
```

- [ ] **Step 4: Run the tests and the gate**

Run (from `backend/`): `uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest -q tests/integration/test_viewings_schema.py tests/integration/test_reference_data.py tests/integration/test_auth_routes.py tests/integration/test_models_match_schema.py tests/integration/test_migrations_nonsuperuser.py tests/integration/test_migrations_roundtrip.py tests/integration/test_access_schema.py`
Expected: PASS (68 tests).

- [ ] **Step 5: Commit**

```bash
git add backend/app/models_registry.py backend/app/viewings/__init__.py backend/app/viewings/models.py backend/migrations/versions/0014_viewings.py backend/tests/factories.py backend/tests/integration/test_auth_routes.py backend/tests/integration/test_reference_data.py backend/tests/integration/test_viewings_schema.py
git commit -m "feat(viewings): migration 0014 with the viewings table, row-level security and permissions" \
  --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```

---

### Task B-2: Viewings API, rate limit, audit and the isolation matrix

**Depends on:** B-1.

**Files:**
- Create: `backend/app/viewings/repository.py`, `backend/app/viewings/resolver.py`, `backend/app/viewings/router.py`, `backend/app/viewings/rules.py`, `backend/app/viewings/schemas.py`, `backend/app/viewings/service.py`, `backend/tests/integration/test_viewings_api.py`, `backend/tests/unit/test_viewing_rules.py`
- Modify: `backend/app/auth/deps.py`, `backend/app/core/config.py`, `backend/app/main.py`, `backend/tests/isolation/test_isolation_matrix.py`

**Interfaces:**
- Consumes: `Viewing` and constants (B-1); `published_listing_agency` (`app/listings/repository.py`); `get_listing_for_apply`, `get_user_for_apply`, `set_user_name`, `applicant_removed_by_staff` (`app/applications/repository.py`); `lock_property`, `is_landlord_of` (`app/properties/repository.py`); `grant_membership`, `audit`; `require`, `require_user`, `Ctx`, `UserCtx`; `rate_limit("viewing-request", "rate_limit_auth_per_minute")`; `register_resolver`, `require_resource`, `visible_ids`; `TRY_AGAIN` (`app/core/errors.py`).
- Produces:
  - Setting `viewing_request_rate_per_hour = 5` (`PP_VIEWING_REQUEST_RATE_PER_HOUR`).
  - `app.viewings.rules`: `london_today`, `invalid`, `check_preferred_times`, `check_phone`, `check_booking` and the message constants.
  - `app.viewings.schemas`: `ViewingStatus`, `DayPart`, `CancelReason`, `Outcome`, `Duration`, `PreferredTime`, `ViewingRequestIn`, `ScheduleIn`, `CancelIn`, `OutcomeIn`, `ViewingRequesterOut`, `ViewingOut`, `ViewingListItem`, `ViewingSummaryOut`.
  - `app.viewings.repository`: `ViewingRow`, `ViewingListRow`, `SORT_GROUP`, `SORT_AT`, `get_viewing`, `has_open_viewing`, `set_user_phone`, `insert_viewing`, `list_viewings`, `summary`, `book`, `confirm`, `cancel`, `record_outcome`.
  - `app.viewings.resolver.ViewingResolver`, registered as kind `viewing`.
  - `app.viewings.service`: `KIND`, `View`, `view_for`, `build_out`, `request_viewing`, `count_request`, `get_visible`, `get_viewing_detail`, `schedule`, `confirm`, `cancel`, `record_outcome`, `list_viewings`, `get_summary`.
  - The eight routes of the overview's API contract.

What this task proves: a signed-in person with or without a membership (cookie with CSRF, or bearer) requests a viewing of a published listing that accepts applications, becomes its agency's applicant, and has their name and phone saved; closed, draft, taken-down, unknown and malformed slugs are 404, a listing not accepting applications and a second open request are 409, a person removed by staff is 403 with a denied audit row; the preferred-time and phone rules are 422 with the exact messages; only successful requests count against the hourly limit, and the per-IP limit is shared; staff book and move a time (a move clears the confirmation and is audited as a reschedule) within the booking window; the requester confirms; both cancel paths and their reason rules; the outcome only after the start time, and its correction; of two concurrent actions exactly one wins; the list orders requests, then bookings by time, then ended viewings newest first, with filters, paging and the summary counts; each audience sees exactly the fields of spec 6.3; erased requesters show as "Erased person"; audit metadata never holds personal text or times; and every new route is in the isolation matrix and the route coverage test.

- [ ] **Step 1: Write the failing tests**

`backend/tests/integration/test_viewings_api.py` (create):
```python
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.viewings import repository as viewings_repo
from tests.auth_helpers import bearer_for_role, login_as, me
from tests.factories import (
    audit_rows,
    create_agency,
    create_landlord_link,
    create_listing,
    create_membership,
    create_property,
    create_self_managed_workspace,
    create_user,
    create_viewing,
    make_operator,
    random_slug,
    set_user_erased,
    take_down_row,
)
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito, FakeIssuer

pytestmark = pytest.mark.integration
ADDRESS = "1 River Street, London E14 5AB"


def _day(offset: int) -> str:
    return (date.today() + timedelta(days=offset)).isoformat()


def _body(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "full_name": "Amelia Grant",
        "preferred_times": [
            {"date": _day(3), "part": "morning"},
            {"date": _day(4), "part": "evening"},
        ],
        "phone": "+44 7700 900123",
        "message": "Could I see it before work?",
    }
    body.update(overrides)
    return body


def _starts(days: float = 7) -> str:
    return (datetime.now(UTC) + timedelta(days=days)).replace(microsecond=0).isoformat()


async def _published(engine: AsyncEngine, agency: UUID | None = None, **kw: Any) -> dict[str, Any]:
    agency = agency or await create_agency(engine)
    prop = await create_property(engine, agency, address_line1="1 River Street")
    slug = random_slug()
    status = kw.pop("status", "published")
    listing = await create_listing(
        engine, agency, prop, slug=slug, status=status, area_label="Canary Wharf", **kw
    )
    return {"agency": agency, "property": prop, "listing": listing, "slug": slug}


async def _person(issuer: FakeIssuer, engine: AsyncEngine, name: str = "") -> dict[str, Any]:
    """A signed-up user with no membership (bearer token, so no CSRF)."""
    sub = f"sub-{uuid.uuid4()}"
    email = f"amelia-{uuid.uuid4().hex[:8]}@example.com"
    user = await create_user(engine, sub=sub, email=email, full_name=name)
    return {
        "user": user,
        "sub": sub,
        "email": email,
        "h": {"Authorization": f"Bearer {issuer.access_token(sub)}"},
    }


async def _membership(engine: AsyncEngine, agency: UUID, user: UUID, role: str) -> UUID:
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        membership: UUID = (
            await conn.execute(
                text(
                    "SELECT m.id FROM memberships m JOIN roles r ON r.id = m.role_id "
                    "WHERE m.agency_id = :a AND m.user_id = :u AND r.key = :r"
                ),
                {"a": agency, "u": user, "r": role},
            )
        ).scalar_one()
    return membership


async def _as_member(engine: AsyncEngine, who: dict[str, Any], agency: UUID) -> dict[str, str]:
    """The person's headers once they act inside the agency as its applicant."""
    membership = await _membership(engine, agency, who["user"], "applicant")
    return {**who["h"], "X-Membership-Id": str(membership)}


async def _staff(
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    engine: AsyncEngine,
    agency: UUID,
    role: str = "agency_staff",
) -> dict[str, str]:
    caller = await bearer_for_role(issuer, idp, engine, role, agency)
    headers: dict[str, str] = caller["headers"]
    return headers


async def _requested(
    client: AsyncClient, issuer: FakeIssuer, engine: AsyncEngine, world: dict[str, Any]
) -> dict[str, Any]:
    """A person who asked to view the world's listing through the API."""
    who = await _person(issuer, engine)
    r = await client.post(
        f"/api/v1/viewings/request/{world['slug']}", headers=who["h"], json=_body()
    )
    assert r.status_code == 201, r.text
    who["viewing"] = r.json()["id"]
    who["m"] = await _as_member(engine, who, world["agency"])
    return who


async def _account(engine: AsyncEngine, user: UUID) -> tuple[str, str | None]:
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text("SELECT full_name, phone FROM users WHERE id = :u"), {"u": user}
            )
        ).one()
    return row[0], row[1]


async def _viewing_row(engine: AsyncEngine, agency: UUID, viewing: UUID) -> dict[str, Any]:
    async with engine.connect() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        row = (
            await conn.execute(text("SELECT * FROM viewings WHERE id = :v"), {"v": viewing})
        ).one()
    return dict(row._mapping)


# ---- Requesting -----------------------------------------------------------------------------


async def test_a_user_without_membership_requests_a_viewing(
    client: AsyncClient, issuer: FakeIssuer, migrator_engine: AsyncEngine
) -> None:
    world = await _published(migrator_engine)
    who = await _person(issuer, migrator_engine)
    r = await client.post(
        f"/api/v1/viewings/request/{world['slug']}", headers=who["h"], json=_body()
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == "requested"
    assert body["address"] == "Canary Wharf"  # the area label until a time is booked
    assert body["requester"] == {
        "name": "Amelia Grant",
        "email": who["email"],
        "phone": "+44 7700 900123",
    }
    assert body["preferred_times"] == [
        {"date": _day(3), "part": "morning"},
        {"date": _day(4), "part": "evening"},
    ]
    assert body["message"] == "Could I see it before work?" and body["staff_note"] is None
    flags = [body[k] for k in ("can_schedule", "can_confirm", "can_cancel", "can_record_outcome")]
    assert flags == [False, False, True, False]
    assert await _account(migrator_engine, who["user"]) == ("Amelia Grant", "+44 7700 900123")
    assert await _membership(migrator_engine, world["agency"], who["user"], "applicant")
    row = (await audit_rows(migrator_engine, world["agency"], "viewing.request"))[-1]
    assert (row["outcome"], row["target_type"], row["target_id"]) == (
        "allowed",
        "viewing",
        body["id"],
    )
    assert row["metadata"] == {"listing_id": str(world["listing"])}


async def test_a_cookie_session_needs_csrf_and_no_session_is_refused(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    world = await _published(migrator_engine)
    url = f"/api/v1/viewings/request/{world['slug']}"
    assert (await client.post(url, json=_body())).status_code == 401
    sub, email = f"sub-{uuid.uuid4()}", f"c-{uuid.uuid4().hex[:8]}@example.com"
    assert (await login_as(client, cognito, sub=sub, email=email)).status_code == 302
    refused = await client.post(url, json=_body())
    assert refused.status_code == 403 and refused.json()["type"] == "csrf-failed"
    csrf = (await me(client))["csrf_token"]
    assert (await client.post(url, json=_body(), headers={"X-CSRF-Token": csrf})).status_code == 201


@pytest.mark.parametrize(
    ("case", "status", "detail"),
    [
        ("unknown_slug", 404, "listing not found"),
        ("bad_slug", 404, "listing not found"),
        ("draft_listing", 404, "listing not found"),
        ("closed_listing", 404, "listing not found"),
        ("taken_down", 404, "listing not found"),
        ("not_accepting", 409, "This listing is not accepting viewing requests"),
        ("second_request", 409, "You already have a viewing request for this listing"),
    ],
)
async def test_request_refusals(
    client: AsyncClient,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
    case: str,
    status: int,
    detail: str,
) -> None:
    listing_status = {"draft_listing": "draft", "closed_listing": "closed"}.get(case, "published")
    world = await _published(
        migrator_engine, status=listing_status, accepting_applications=case != "not_accepting"
    )
    who = await _person(issuer, migrator_engine)
    slug = {"unknown_slug": random_slug(), "bad_slug": "not-a-slug"}.get(case, world["slug"])
    if case == "taken_down":
        operator = await create_user(migrator_engine)
        await make_operator(migrator_engine, operator)
        await take_down_row(migrator_engine, world["agency"], world["listing"], operator)
    if case == "second_request":
        first = await client.post(
            f"/api/v1/viewings/request/{slug}", headers=who["h"], json=_body()
        )
        assert first.status_code == 201
    r = await client.post(f"/api/v1/viewings/request/{slug}", headers=who["h"], json=_body())
    assert (r.status_code, r.json()["detail"]) == (status, detail)


@pytest.mark.parametrize(
    ("change", "field", "message"),
    [
        (
            {"preferred_times": []},
            "preferred_times",
            "Choose between one and three preferred times",
        ),
        (
            {"preferred_times": [{"date": _day(i), "part": "morning"} for i in range(1, 5)]},
            "preferred_times",
            "Choose between one and three preferred times",
        ),
        (
            {"preferred_times": [{"date": _day(-1), "part": "morning"}]},
            "preferred_times",
            "Preferred dates must be from today and within the next 60 days",
        ),
        (
            {"preferred_times": [{"date": _day(61), "part": "morning"}]},
            "preferred_times",
            "Preferred dates must be from today and within the next 60 days",
        ),
        (
            {"preferred_times": [{"date": _day(2), "part": "evening"}] * 2},
            "preferred_times",
            "Each preferred time must be different",
        ),
        (
            {"phone": "07700-900123"},
            "phone",
            "Enter a phone number using digits, spaces and an optional + at the start",
        ),
        (
            {"phone": "12345"},
            "phone",
            "Enter a phone number using digits, spaces and an optional + at the start",
        ),
    ],
)
async def test_request_field_rules(
    client: AsyncClient,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
    change: dict[str, Any],
    field: str,
    message: str,
) -> None:
    world = await _published(migrator_engine)
    who = await _person(issuer, migrator_engine)
    r = await client.post(
        f"/api/v1/viewings/request/{world['slug']}", headers=who["h"], json=_body(**change)
    )
    assert r.status_code == 422, r.text
    assert r.json()["errors"] == [{"loc": ["body", field], "msg": message}]


async def test_blank_phone_and_message_are_optional(
    client: AsyncClient, issuer: FakeIssuer, migrator_engine: AsyncEngine
) -> None:
    world = await _published(migrator_engine)
    who = await _person(issuer, migrator_engine)
    r = await client.post(
        f"/api/v1/viewings/request/{world['slug']}",
        headers=who["h"],
        json=_body(
            phone="  ", message="", preferred_times=[{"date": _day(0), "part": "afternoon"}]
        ),
    )
    assert r.status_code == 201, r.text
    assert r.json()["message"] is None and r.json()["requester"]["phone"] is None
    assert await _account(migrator_engine, who["user"]) == ("Amelia Grant", None)


async def test_a_person_may_ask_again_after_cancelling_and_may_apply_without_a_viewing(
    client: AsyncClient, issuer: FakeIssuer, migrator_engine: AsyncEngine
) -> None:
    world = await _published(migrator_engine)
    who = await _requested(client, issuer, migrator_engine, world)
    r = await client.post(
        f"/api/v1/viewings/{who['viewing']}/cancel",
        headers=who["m"],
        json={"reason": "applicant_cancelled"},
    )
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    again = await client.post(
        f"/api/v1/viewings/request/{world['slug']}", headers=who["h"], json=_body()
    )
    assert again.status_code == 201, again.text
    applied = await client.post(
        f"/api/v1/apply/{world['slug']}",
        headers=who["h"],
        json={
            "move_in_date": _day(30),
            "lead": {"full_name": "Amelia Grant", "employment_status": "employed"},
        },
    )
    assert applied.status_code == 201, applied.text


async def test_a_person_removed_by_staff_is_refused_and_the_refusal_is_audited(
    client: AsyncClient, issuer: FakeIssuer, migrator_engine: AsyncEngine
) -> None:
    world = await _published(migrator_engine)
    who = await _person(issuer, migrator_engine)
    await create_membership(migrator_engine, world["agency"], who["user"], "applicant", "removed")
    r = await client.post(
        f"/api/v1/viewings/request/{world['slug']}", headers=who["h"], json=_body()
    )
    assert (r.status_code, r.json()["detail"]) == (
        403,
        "You cannot request a viewing with this agency",
    )
    denied = (await audit_rows(migrator_engine, world["agency"], "viewing.request"))[-1]
    assert (denied["outcome"], denied["target_type"], denied["target_id"]) == (
        "denied",
        "listing",
        str(world["listing"]),
    )
    assert denied["metadata"] == {"reason": "membership_removed"}
    assert await _account(migrator_engine, who["user"]) == ("", None)  # nothing was saved


async def test_requests_are_limited_per_user_and_refusals_do_not_count(
    app: FastAPI, client: AsyncClient, issuer: FakeIssuer, migrator_engine: AsyncEngine
) -> None:
    app.state.settings.viewing_request_rate_per_hour = 2
    who = await _person(issuer, migrator_engine)
    closed = await _published(migrator_engine, accepting_applications=False)
    refused = await client.post(
        f"/api/v1/viewings/request/{closed['slug']}", headers=who["h"], json=_body()
    )
    assert refused.status_code == 409
    codes = []
    for _ in range(3):
        world = await _published(migrator_engine)
        r = await client.post(
            f"/api/v1/viewings/request/{world['slug']}", headers=who["h"], json=_body()
        )
        codes.append(r.status_code)
    assert codes == [201, 201, 429]
    assert r.headers["Retry-After"] == "3600"


async def test_requests_share_the_per_ip_limit(
    app: FastAPI, client: AsyncClient, issuer: FakeIssuer, migrator_engine: AsyncEngine
) -> None:
    app.state.settings.rate_limit_auth_per_minute = 1
    app.state.settings.trusted_proxy_hops = 1
    who = await _person(issuer, migrator_engine)
    h = {**who["h"], "X-Forwarded-For": f"10.{uuid.uuid4().int % 250}.{uuid.uuid4().int % 250}.9"}
    codes = []
    for _ in range(2):
        world = await _published(migrator_engine)
        r = await client.post(f"/api/v1/viewings/request/{world['slug']}", headers=h, json=_body())
        codes.append(r.status_code)
    assert codes == [201, 429]


# ---- Booking, confirming, cancelling, outcomes ----------------------------------------------


async def test_book_confirm_and_move(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    world = await _published(migrator_engine)
    who = await _requested(client, issuer, migrator_engine, world)
    staff = await _staff(issuer, idp, migrator_engine, world["agency"])
    url = f"/api/v1/viewings/{who['viewing']}"
    starts = _starts(7)
    r = await client.post(
        f"{url}/schedule",
        headers=staff,
        json={"starts_at": starts, "arrival_instructions": "Ring flat 2"},
    )
    assert r.status_code == 200, r.text
    booked = r.json()
    assert booked["status"] == "scheduled" and booked["duration_minutes"] == 30
    assert datetime.fromisoformat(booked["starts_at"]) == datetime.fromisoformat(starts)
    assert (booked["can_schedule"], booked["can_record_outcome"]) == (True, False)

    mine = (await client.get(url, headers=who["m"])).json()
    assert mine["address"] == ADDRESS  # the full address while booked (spec D8)
    assert mine["arrival_instructions"] == "Ring flat 2" and mine["can_confirm"] is True
    confirmed = await client.post(f"{url}/confirm", headers=who["m"])
    assert confirmed.status_code == 200 and confirmed.json()["applicant_confirmed_at"]
    assert confirmed.json()["can_confirm"] is False

    moved = await client.post(
        f"{url}/schedule", headers=staff, json={"starts_at": _starts(9), "duration_minutes": 45}
    )
    assert moved.status_code == 200
    assert moved.json()["applicant_confirmed_at"] is None  # a move clears the confirmation
    assert moved.json()["duration_minutes"] == 45 and moved.json()["arrival_instructions"] is None
    actions = [
        (a["action"], a["metadata"])
        for a in await audit_rows(migrator_engine, world["agency"])
        if a["target_id"] == who["viewing"]
    ]
    assert actions == [
        ("viewing.request", {"listing_id": str(world["listing"])}),
        ("viewing.schedule", {}),
        ("viewing.confirm", {}),
        ("viewing.reschedule", {}),
    ]


@pytest.mark.parametrize(
    ("starts_at", "message"),
    [
        ("past", "The viewing time must be in the future"),
        ("far", "The viewing must be within the next 90 days"),
    ],
)
async def test_booking_time_rules(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    starts_at: str,
    message: str,
) -> None:
    world = await _published(migrator_engine)
    who = await _requested(client, issuer, migrator_engine, world)
    staff = await _staff(issuer, idp, migrator_engine, world["agency"])
    when = _starts(-0.01) if starts_at == "past" else _starts(90.1)
    r = await client.post(
        f"/api/v1/viewings/{who['viewing']}/schedule", headers=staff, json={"starts_at": when}
    )
    assert r.status_code == 422
    assert r.json()["errors"] == [{"loc": ["body", "starts_at"], "msg": message}]


async def test_booking_needs_an_offset_a_known_length_and_an_open_viewing(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    world = await _published(migrator_engine)
    staff = await _staff(issuer, idp, migrator_engine, world["agency"])
    viewing = await create_viewing(
        migrator_engine, world["agency"], world["listing"], await create_user(migrator_engine)
    )
    url = f"/api/v1/viewings/{viewing}/schedule"
    naive = (datetime.now(UTC) + timedelta(days=3)).replace(tzinfo=None).isoformat()
    assert (await client.post(url, headers=staff, json={"starts_at": naive})).status_code == 422
    r = await client.post(url, headers=staff, json={"starts_at": _starts(), "duration_minutes": 20})
    assert r.status_code == 422
    for status in ("cancelled", "attended"):
        ended = await create_viewing(
            migrator_engine,
            world["agency"],
            world["listing"],
            await create_user(migrator_engine),
            status=status,
        )
        r = await client.post(
            f"/api/v1/viewings/{ended}/schedule", headers=staff, json={"starts_at": _starts()}
        )
        assert (r.status_code, r.json()["detail"]) == (409, "This viewing can no longer be booked")


async def test_confirm_rules(
    client: AsyncClient, issuer: FakeIssuer, migrator_engine: AsyncEngine
) -> None:
    world = await _published(migrator_engine)
    who = await _requested(client, issuer, migrator_engine, world)
    r = await client.post(f"/api/v1/viewings/{who['viewing']}/confirm", headers=who["m"])
    assert (r.status_code, r.json()["detail"]) == (409, "Only a booked viewing can be confirmed")
    other = await _requested(client, issuer, migrator_engine, world)
    r = await client.post(f"/api/v1/viewings/{who['viewing']}/confirm", headers=other["m"])
    assert r.status_code == 404  # another applicant's viewing is not found


async def test_cancel_reasons_and_notes(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    world = await _published(migrator_engine)
    staff = await _staff(issuer, idp, migrator_engine, world["agency"])
    who = await _requested(client, issuer, migrator_engine, world)
    url = f"/api/v1/viewings/{who['viewing']}/cancel"
    not_available = [
        {"loc": ["body", "reason"], "msg": "That cancellation reason is not available"}
    ]
    for headers, reason in [
        (who["m"], "no_suitable_time"),
        (who["m"], "listing_closed"),
        (staff, "applicant_cancelled"),
        (staff, "listing_closed"),
    ]:
        r = await client.post(url, headers=headers, json={"reason": reason})
        assert (r.status_code, r.json()["errors"]) == (422, not_available), reason
    r = await client.post(
        url, headers=staff, json={"reason": "no_longer_available", "note": "Let to someone else"}
    )
    assert r.status_code == 200
    assert (r.json()["status"], r.json()["cancel_reason"]) == ("cancelled", "no_longer_available")
    assert r.json()["staff_note"] == "Let to someone else" and r.json()["can_cancel"] is False
    mine = (await client.get(f"/api/v1/viewings/{who['viewing']}", headers=who["m"])).json()
    assert mine["staff_note"] is None and mine["cancel_reason"] == "no_longer_available"
    again = await client.post(url, headers=staff, json={"reason": "other"})
    assert (again.status_code, again.json()["detail"]) == (
        409,
        "This viewing is already finished or cancelled",
    )

    # The requester's own cancellation keeps no note.
    second = await _requested(client, issuer, migrator_engine, world)
    r = await client.post(
        f"/api/v1/viewings/{second['viewing']}/cancel",
        headers=second["m"],
        json={"reason": "applicant_cancelled", "note": "Found a flat"},
    )
    assert r.status_code == 200 and r.json()["cancel_reason"] == "applicant_cancelled"
    row = await _viewing_row(migrator_engine, world["agency"], second["viewing"])
    assert row["staff_note"] is None and row["cancelled_by"] == second["user"]
    cancels = await audit_rows(migrator_engine, world["agency"], "viewing.cancel")
    assert [c["metadata"] for c in cancels[-2:]] == [
        {"reason": "no_longer_available"},
        {"reason": "applicant_cancelled"},
    ]


async def test_outcome_rules_and_correction(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    world = await _published(migrator_engine)
    staff = await _staff(issuer, idp, migrator_engine, world["agency"])

    async def make(status: str, **kw: Any) -> UUID:
        user = await create_user(migrator_engine)
        return await create_viewing(
            migrator_engine, world["agency"], world["listing"], user, status=status, **kw
        )

    def outcome(viewing: UUID, value: str, note: str | None = None) -> Any:
        return client.post(
            f"/api/v1/viewings/{viewing}/outcome",
            headers=staff,
            json={"outcome": value, "note": note},
        )

    for status in ("requested", "cancelled"):
        r = await outcome(await make(status), "attended")
        assert (r.status_code, r.json()["detail"]) == (
            409,
            "Only a booked viewing can have an outcome recorded",
        )
    future = await make("scheduled")
    r = await outcome(future, "attended")
    assert (r.status_code, r.json()["detail"]) == (
        409,
        "You can record the outcome once the viewing time has passed",
    )
    past = await make("scheduled", starts_at=datetime.now(UTC) - timedelta(hours=1))
    detail = (await client.get(f"/api/v1/viewings/{past}", headers=staff)).json()
    assert detail["can_record_outcome"] is True
    r = await outcome(past, "attended", "Liked the garden")
    assert r.status_code == 200
    assert (r.json()["status"], r.json()["staff_note"]) == ("attended", "Liked the garden")
    assert r.json()["outcome_at"] and r.json()["can_record_outcome"] is True
    corrected = await outcome(past, "no_show")
    assert (corrected.json()["status"], corrected.json()["staff_note"]) == (
        "no_show",
        "Liked the garden",  # no new note keeps the old one
    )
    rows = await audit_rows(migrator_engine, world["agency"], "viewing.outcome")
    assert [r["metadata"] for r in rows[-2:]] == [{"outcome": "attended"}, {"outcome": "no_show"}]


async def test_conditional_updates_let_exactly_one_of_two_concurrent_actions_win(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    world = await _published(migrator_engine)
    staff = await create_user(migrator_engine)
    requested = await create_viewing(
        migrator_engine, world["agency"], world["listing"], await create_user(migrator_engine)
    )
    past = await create_viewing(
        migrator_engine,
        world["agency"],
        world["listing"],
        await create_user(migrator_engine),
        status="scheduled",
        starts_at=datetime.now(UTC) - timedelta(hours=2),
    )
    starts = datetime.now(UTC) + timedelta(days=5)

    async def session() -> AsyncSession:
        db = AsyncSession(app_engine)
        await db.begin()
        await db.execute(
            text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(world["agency"])}
        )
        return db

    for viewing, first, second in [
        (requested, "book", "book"),
        (past, "outcome", "cancel"),
    ]:
        s1, s2 = await session(), await session()
        try:
            seen1 = await viewings_repo.get_viewing(s1, viewing)
            seen2 = await viewings_repo.get_viewing(s2, viewing)
            assert seen1 is not None and seen2 is not None
            results = []
            for db, seen, action in [(s1, seen1, first), (s2, seen2, second)]:
                if action == "book":
                    ok = await viewings_repo.book(
                        db,
                        seen,
                        starts_at=starts,
                        duration_minutes=30,
                        arrival_instructions=None,
                        by=staff,
                    )
                elif action == "outcome":
                    ok = await viewings_repo.record_outcome(
                        db, seen, outcome="attended", by=staff, note=None
                    )
                else:
                    ok = await viewings_repo.cancel(db, seen, reason="other", by=staff, note=None)
                results.append(ok)
                await db.commit()
            assert results == [True, False], (first, second)
        finally:
            await s1.close()
            await s2.close()


# ---- Lists, summary and who sees what ---------------------------------------------------------


async def test_list_order_filters_paging_and_summary(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    world = await _published(migrator_engine)
    staff = await _staff(issuer, idp, migrator_engine, world["agency"])
    now = datetime.now(UTC)

    async def make(status: str, **kw: Any) -> str:
        user = await create_user(migrator_engine, full_name=f"Person {status}")
        return str(
            await create_viewing(
                migrator_engine, world["agency"], world["listing"], user, status=status, **kw
            )
        )

    old_request = await make("requested")
    new_request = await make("requested")
    later = await make("scheduled", starts_at=now + timedelta(days=6))
    sooner = await make("scheduled", starts_at=now + timedelta(days=2))
    overdue = await make("scheduled", starts_at=now - timedelta(hours=3))
    attended = await make("attended")
    cancelled = await make("cancelled")  # created last, so the newest of the ended ones
    expected = [old_request, new_request, overdue, sooner, later, cancelled, attended]

    base = f"/api/v1/viewings?listing_id={world['listing']}"
    first = (await client.get(f"{base}&limit=3", headers=staff)).json()
    seen = [i["id"] for i in first["items"]]
    cursor = first["next_cursor"]
    while cursor:
        page = (await client.get(f"{base}&limit=3&cursor={cursor}", headers=staff)).json()
        seen += [i["id"] for i in page["items"]]
        cursor = page["next_cursor"]
    assert seen == expected
    items = {i["id"]: i for i in first["items"]}
    assert items[old_request]["address"] == ADDRESS
    assert items[old_request]["requester_name"] == "Person requested"

    def ids(query: str) -> Any:
        return client.get(f"{base}&{query}", headers=staff)

    assert [i["id"] for i in (await ids("status=requested")).json()["items"]] == expected[:2]
    assert [i["id"] for i in (await ids("status=cancelled")).json()["items"]] == [cancelled]
    needed = (await ids("outcome_needed=true")).json()["items"]
    assert [(i["id"], i["outcome_needed"]) for i in needed] == [(overdue, True)]
    assert (await client.get("/api/v1/viewings?cursor=nonsense", headers=staff)).status_code == 400

    summary = await client.get("/api/v1/viewings/summary", headers=staff)
    assert summary.json() == {"awaiting_time": 2, "outcome_needed": 1}


async def test_who_sees_what_and_who_may_act(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    world = await _published(migrator_engine)
    agency = world["agency"]
    who = await _requested(client, issuer, migrator_engine, world)
    staff = await _staff(issuer, idp, migrator_engine, agency)
    url = f"/api/v1/viewings/{who['viewing']}"
    await client.post(
        f"{url}/cancel", headers=staff, json={"reason": "other", "note": "Internal only"}
    )

    landlord = await create_user(migrator_engine, full_name="Lorna Landlord")
    await create_membership(migrator_engine, agency, landlord, "landlord")
    await create_landlord_link(migrator_engine, agency, world["property"], landlord)
    lh = (await bearer_for_role(issuer, idp, migrator_engine, "landlord", agency, landlord))[
        "headers"
    ]
    seen = (await client.get(url, headers=lh)).json()
    assert seen["requester"] == {"name": "Amelia Grant", "email": None, "phone": None}
    assert seen["address"] == ADDRESS and seen["staff_note"] == "Internal only"
    assert [
        i["id"] for i in (await client.get("/api/v1/viewings", headers=lh)).json()["items"]
    ] == [who["viewing"]]
    for path, body in [("/schedule", {"starts_at": _starts()}), ("/cancel", {"reason": "other"})]:
        r = await client.post(f"{url}{path}", headers=lh, json=body)
        assert (r.status_code, r.json()["type"]) == (403, "forbidden"), path
    assert (await client.get("/api/v1/viewings/summary", headers=lh)).status_code == 403

    other_world = await _published(migrator_engine, agency)
    other_landlord = await bearer_for_role(issuer, idp, migrator_engine, "landlord", agency)
    await create_landlord_link(
        migrator_engine, agency, other_world["property"], other_landlord["user"]
    )
    assert (await client.get(url, headers=other_landlord["headers"])).status_code == 404

    mine = (await client.get(url, headers=who["m"])).json()
    assert mine["staff_note"] is None and mine["address"] == "Canary Wharf"
    assert mine["requester"]["email"] == who["email"]

    tenant = await bearer_for_role(issuer, idp, migrator_engine, "tenant", agency)
    r = await client.get(url, headers=tenant["headers"])
    assert (r.status_code, r.json()["type"]) == (403, "forbidden")


async def test_the_owner_of_a_workspace_coordinates_its_viewings(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    workspace, _ = await create_self_managed_workspace(
        migrator_engine, await create_user(migrator_engine)
    )
    world = await _published(migrator_engine, workspace)
    who = await _requested(client, issuer, migrator_engine, world)
    owner = await _staff(issuer, idp, migrator_engine, workspace, "owner_landlord")
    r = await client.post(
        f"/api/v1/viewings/{who['viewing']}/schedule", headers=owner, json={"starts_at": _starts()}
    )
    assert r.status_code == 200 and r.json()["requester"]["email"] == who["email"]
    assert (await client.get("/api/v1/viewings/summary", headers=owner)).json() == {
        "awaiting_time": 0,
        "outcome_needed": 0,
    }


async def test_an_erased_requester_shows_as_erased(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    world = await _published(migrator_engine)
    user = await create_user(migrator_engine, full_name="Gone Person")
    viewing = await create_viewing(
        migrator_engine, world["agency"], world["listing"], user, status="attended"
    )
    await set_user_erased(migrator_engine, user)
    staff = await _staff(issuer, idp, migrator_engine, world["agency"])
    body = (await client.get(f"/api/v1/viewings/{viewing}", headers=staff)).json()
    assert body["requester"] == {"name": "Erased person", "email": None, "phone": None}
    listed = await client.get(f"/api/v1/viewings?listing_id={world['listing']}", headers=staff)
    assert listed.json()["items"][0]["requester_name"] == "Erased person"


async def test_audit_metadata_never_holds_personal_text_or_times(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    world = await _published(migrator_engine)
    who = await _requested(client, issuer, migrator_engine, world)
    staff = await _staff(issuer, idp, migrator_engine, world["agency"])
    url = f"/api/v1/viewings/{who['viewing']}"
    starts = _starts(4)
    await client.post(
        f"{url}/schedule", headers=staff, json={"starts_at": starts, "arrival_instructions": "Gate"}
    )
    await client.post(f"{url}/confirm", headers=who["m"])
    await client.post(f"{url}/cancel", headers=staff, json={"reason": "other", "note": "Secret"})
    rows = [
        a
        for a in await audit_rows(migrator_engine, world["agency"])
        if a["action"].startswith("viewing.")
    ]
    assert len(rows) == 4
    text_seen = str([r["metadata"] for r in rows])
    for personal in ("Amelia", "7700", "before work", "Gate", "Secret", starts[:10], who["email"]):
        assert personal not in text_seen
```

`backend/tests/isolation/test_isolation_matrix.py` (change):
```diff
diff --git a/backend/tests/isolation/test_isolation_matrix.py b/backend/tests/isolation/test_isolation_matrix.py
index 4fe0ba5..d313074 100644
--- a/backend/tests/isolation/test_isolation_matrix.py
+++ b/backend/tests/isolation/test_isolation_matrix.py
@@ -1,5 +1,5 @@
 import re
-from datetime import date, timedelta
+from datetime import UTC, date, datetime, timedelta
 from typing import Any
 from uuid import UUID, uuid4
 
@@ -24,6 +24,7 @@ from tests.factories import (
     create_self_managed_workspace,
     create_tenancy,
     create_user,
+    create_viewing,
     make_operator,
     sync_listing,
     workspace_owner,
@@ -312,6 +313,7 @@ LETTINGS_ROLES = [
 AGENCY_WIDE_ROLES = ("agency_admin", "agency_staff", "owner_landlord")
 AUTH_MODES = ["cookie", "bearer"]
 FUTURE = (date.today() + timedelta(days=60)).isoformat()
+BOOK_AT = (datetime.now(UTC) + timedelta(days=7)).isoformat()
 
 
 async def _workspace_owner_of(engine: AsyncEngine, agency: UUID) -> UUID | None:
@@ -338,7 +340,8 @@ async def _lettings_world(
     engine: AsyncEngine, agency: UUID | None = None, approval_authority: str | None = None
 ) -> dict[str, UUID]:
     """One agency's records: a property with a landlord, a draft tenancy with a tenant, a
-    published listing with a photo, and an application whose lead is an applicant member.
+    published listing with a photo, an application whose lead is an applicant member, and that
+    applicant's viewing request for the listing.
     In a self-managed workspace the authority is `landlord` and the owner is a co-landlord
     (as on every property they create)."""
     agency = agency or await create_agency(engine)
@@ -369,6 +372,7 @@ async def _lettings_world(
             )
         ).scalar_one()
     await create_application_check(engine, agency, person, "affordability")  # apply makes these
+    viewing = await create_viewing(engine, agency, listing, applicant)
     return {
         "agency": agency,
         "property": prop,
@@ -380,6 +384,7 @@ async def _lettings_world(
         "applicant": applicant,
         "application": application,
         "person": person,
+        "viewing": viewing,
     }
 
 
@@ -483,6 +488,11 @@ RECORD_ENDPOINTS: list[tuple[str, str, Any, str]] = [
         {"confirm_name": "Amelia Grant"},
         "personal_data.erase",
     ),
+    ("GET", "/api/v1/viewings/{viewing}", None, "viewings.view"),
+    ("POST", "/api/v1/viewings/{viewing}/schedule", {"starts_at": BOOK_AT}, "viewings.manage"),
+    ("POST", "/api/v1/viewings/{viewing}/confirm", None, "viewings.request"),
+    ("POST", "/api/v1/viewings/{viewing}/cancel", {"reason": "other"}, "viewings.manage"),
+    ("POST", "/api/v1/viewings/{viewing}/outcome", {"outcome": "attended"}, "viewings.manage"),
 ]
 
 # Record routes answered only for a landlord of the property (agency roles get 404 too).
@@ -502,11 +512,20 @@ OWN_ROUTES = {
 }
 
 
+# Routes that accept a second permission besides their own: the requester cancels their own
+# viewing with viewings.request (spec 2026-12-16 viewings, 6.2).
+ALSO_ACCEPTS = {("POST", "/api/v1/viewings/{viewing}/cancel"): "viewings.request"}
+
+
 def _accepted(method: str, path: str, permission: str) -> set[str]:
-    """The permissions a route accepts: its own, plus the `_own` variant on OWN_ROUTES."""
+    """The permissions a route accepts: its own, plus the `_own` variant on OWN_ROUTES and the
+    second permission on ALSO_ACCEPTS."""
+    accepted = {permission}
     if (method, path) in OWN_ROUTES:
-        return {permission, OWN_VARIANT[permission]}
-    return {permission}
+        accepted.add(OWN_VARIANT[permission])
+    if (method, path) in ALSO_ACCEPTS:
+        accepted.add(ALSO_ACCEPTS[(method, path)])
+    return accepted
 
 
 # Collection routes: lists are checked by the list tests, creation by the creation test.
@@ -515,6 +534,7 @@ LIST_ENDPOINTS: list[tuple[str, str, str]] = [
     ("/api/v1/tenancies", "tenancies.view", "property_id"),
     ("/api/v1/listings", "listings.manage", "property_id"),
     ("/api/v1/applications", "applications.view", "property_id"),
+    ("/api/v1/viewings", "viewings.view", "property_id"),
 ]
 CREATE_ENDPOINTS: list[tuple[str, str, Any, str]] = [
     (
@@ -564,6 +584,9 @@ AGENCY_SCOPED_EXEMPT = {
     # test_workspaces_api.py and by test_workspace_routes_reach_only_the_active_workspace.
     ("GET", "/api/v1/workspaces/current"),
     ("PATCH", "/api/v1/workspaces/current"),
+    # Counts for the active agency only (viewings.manage, which sees the whole agency anyway).
+    # Tested in test_viewings_api.py.
+    ("GET", "/api/v1/viewings/summary"),
 }
 # Sign-in and session routes: no agency records (part A tests cover them).
 AUTH_EXEMPT = {
@@ -579,6 +602,7 @@ OPEN_EXEMPT = {
     ("GET", "/api/v1/check-types"),
     ("GET", "/api/v1/public/listings/{}"),
     ("POST", "/api/v1/apply/{}"),
+    ("POST", "/api/v1/viewings/request/{}"),
     ("POST", "/api/v1/workspaces"),
 }
 # Public marketplace (sub-project 5a): no session and no agency scope; it reads only the
@@ -614,6 +638,8 @@ EXPECTED_LETTINGS_PERMISSIONS = {
         "applications.decide",
         "people.view",
         "personal_data.erase",
+        "viewings.view",
+        "viewings.manage",
     },
     "agency_staff": {
         "properties.view",
@@ -625,6 +651,8 @@ EXPECTED_LETTINGS_PERMISSIONS = {
         "applications.review",
         "applications.decide",
         "people.view",
+        "viewings.view",
+        "viewings.manage",
     },
     # The two `_own` permissions: migration 0012. Owners never hold them.
     "landlord": {
@@ -635,9 +663,10 @@ EXPECTED_LETTINGS_PERMISSIONS = {
         "listings.manage_own",
         "applications.view",
         "applications.decide",
+        "viewings.view",  # read only (viewings spec D7)
     },
     "tenant": {"tenancies.view"},
-    "applicant": {"applications.view", "applications.apply"},
+    "applicant": {"applications.view", "applications.apply", "viewings.view", "viewings.request"},
     # agency_admin's lettings permissions; never properties.set_approval (migration 0011).
     "owner_landlord": {
         "properties.view",
@@ -650,6 +679,8 @@ EXPECTED_LETTINGS_PERMISSIONS = {
         "applications.decide",
         "people.view",
         "personal_data.erase",
+        "viewings.view",
+        "viewings.manage",
     },
 }
 LETTINGS_PERMISSIONS = {p for perms in EXPECTED_LETTINGS_PERMISSIONS.values() for p in perms}
@@ -725,6 +756,11 @@ SNAPSHOT_SQL: list[tuple[str, str]] = [
     ("SELECT full_name, erased_at FROM users WHERE id = :id", "applicant"),
     ("SELECT count(*) FROM tenancies WHERE property_id = :id", "property"),
     ("SELECT count(*) FROM listings WHERE property_id = :id", "property"),
+    (
+        "SELECT status, starts_at, applicant_confirmed_at, staff_note, cancel_reason "
+        "FROM viewings WHERE id = :id",
+        "viewing",
+    ),
 ]
 
 
@@ -933,9 +969,11 @@ async def test_matrix_requests_work_in_the_callers_own_agency(
             role = (
                 "landlord"
                 if path in LANDLORD_ONLY_ROUTES
-                else {"properties.set_approval": "landlord", "applications.apply": "applicant"}[
-                    permission
-                ]
+                else {
+                    "properties.set_approval": "landlord",
+                    "applications.apply": "applicant",
+                    "viewings.request": "applicant",
+                }[permission]
             )
             h = await _as_user(
                 mode, client, cognito, idp, issuer, migrator_engine, role, agency, world[role]
@@ -1101,6 +1139,7 @@ async def test_lettings_lists_never_show_other_agency(
         "/api/v1/tenancies": "tenancy",
         "/api/v1/listings": "listing",
         "/api/v1/applications": "application",
+        "/api/v1/viewings": "viewing",
     }
     for path, permission, filter_name in LIST_ENDPOINTS:
         plain, filtered = path + "?limit=100", f"{path}?{filter_name}={world_b['property']}"
@@ -1136,14 +1175,23 @@ async def test_resolvers_keep_people_to_their_own_records(
             f"/api/v1/properties/{world_a['property']}",
             f"/api/v1/tenancies/{world_a['tenancy']}",
             f"/api/v1/applications/{world_a['application']}",
+            f"/api/v1/viewings/{world_a['viewing']}",
         ],
         "tenant": [f"/api/v1/tenancies/{world_a['tenancy']}"],
-        "applicant": [f"/api/v1/applications/{world_a['application']}"],
+        "applicant": [
+            f"/api/v1/applications/{world_a['application']}",
+            f"/api/v1/viewings/{world_a['viewing']}",
+        ],
     }
     lists = {
-        "landlord": ["/api/v1/properties", "/api/v1/tenancies", "/api/v1/applications"],
+        "landlord": [
+            "/api/v1/properties",
+            "/api/v1/tenancies",
+            "/api/v1/applications",
+            "/api/v1/viewings",
+        ],
         "tenant": ["/api/v1/tenancies"],
-        "applicant": ["/api/v1/applications"],
+        "applicant": ["/api/v1/applications", "/api/v1/viewings"],
     }
     for role, paths in own.items():
         h = await _as_user(
@@ -1218,12 +1266,29 @@ async def test_resolvers_refuse_writes_on_other_peoples_records(
     )
     assert own.status_code == 200, own.text
 
-    # Applicant C on applicant B's application.
+    # Applicant C on applicant B's application and viewing.
     h = await login("applicant", world_c)
     r = await client.post(f"/api/v1/applications/{b_app}/withdraw", headers=h)
     assert _problem(r) == NOT_FOUND, r.text
     own = await client.post(f"/api/v1/applications/{world_c['application']}/withdraw", headers=h)
     assert own.status_code == 200, own.text
+    b_viewing = world_b["viewing"]
+    for suffix, body in [("/confirm", None), ("/cancel", {"reason": "applicant_cancelled"})]:
+        r = await client.post(f"/api/v1/viewings/{b_viewing}{suffix}", headers=h, json=body)
+        assert _problem(r) == NOT_FOUND, (suffix, r.text)
+    own = await client.post(
+        f"/api/v1/viewings/{world_c['viewing']}/cancel",
+        headers=h,
+        json={"reason": "applicant_cancelled"},
+    )
+    assert own.status_code == 200, own.text
+
+    # Landlord A reads viewings of their own property but cannot act on them.
+    h = await login("landlord", world_a)
+    r = await client.post(
+        f"/api/v1/viewings/{world_a['viewing']}/cancel", headers=h, json={"reason": "other"}
+    )
+    assert _problem(r) == FORBIDDEN, r.text
 
     # Tenant A holds no tenancy write permission, on B's tenancy or its own.
     h = await login("tenant", world_a)
@@ -1251,6 +1316,7 @@ def _kind(path: str) -> str:
         "properties": "property",
         "tenancies": "tenancy",
         "applications": "application",
+        "viewings": "viewing",
     }[path.split("/")[3]]
 
 
```

`backend/tests/unit/test_viewing_rules.py` (create):
```python
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.exceptions import RequestValidationError

from app.viewings.rules import (
    BOOKING_PAST,
    BOOKING_TOO_FAR,
    PHONE_FORMAT,
    TIMES_COUNT,
    TIMES_DUPLICATE,
    TIMES_RANGE,
    check_booking,
    check_phone,
    check_preferred_times,
    london_today,
)

TODAY = date(2027, 3, 1)


def _message(exc: pytest.ExceptionInfo[RequestValidationError]) -> tuple[tuple[str, str], str]:
    error = exc.value.errors()[0]
    return error["loc"], error["msg"]


def test_london_today_follows_the_uk_calendar() -> None:
    # 23:30 UTC on 30 June is already 1 July in London (BST).
    assert london_today(datetime(2027, 6, 30, 23, 30, tzinfo=UTC)) == date(2027, 7, 1)
    assert london_today(datetime(2027, 1, 31, 23, 30, tzinfo=UTC)) == date(2027, 1, 31)


@pytest.mark.parametrize(
    ("times", "message"),
    [
        ([], TIMES_COUNT),
        ([(TODAY + timedelta(days=i), "morning") for i in range(4)], TIMES_COUNT),
        ([(TODAY - timedelta(days=1), "morning")], TIMES_RANGE),
        ([(TODAY + timedelta(days=61), "evening")], TIMES_RANGE),
        ([(TODAY, "evening"), (TODAY, "evening")], TIMES_DUPLICATE),
    ],
)
def test_preferred_time_refusals(times: list[tuple[date, str]], message: str) -> None:
    with pytest.raises(RequestValidationError) as exc:
        check_preferred_times(times, TODAY)
    assert _message(exc) == (("body", "preferred_times"), message)


def test_preferred_times_at_the_edges_are_accepted() -> None:
    check_preferred_times(
        [(TODAY, "morning"), (TODAY, "evening"), (TODAY + timedelta(days=60), "afternoon")], TODAY
    )


@pytest.mark.parametrize("phone", [None, "07700 900123", "+44 7700 900123", "1234567", "1" * 20])
def test_phones_accepted(phone: str | None) -> None:
    check_phone(phone)


@pytest.mark.parametrize(
    "phone", ["123456", "1" * 21, "07700-900123", "+ 7700900123", "44+7700900"]
)
def test_phones_refused(phone: str) -> None:
    with pytest.raises(RequestValidationError) as exc:
        check_phone(phone)
    assert _message(exc) == (("body", "phone"), PHONE_FORMAT)


def test_booking_window() -> None:
    now = datetime(2027, 3, 1, 9, 0, tzinfo=UTC)
    check_booking(now + timedelta(minutes=1), now)
    check_booking(now + timedelta(days=90), now)
    for when, message in [
        (now, BOOKING_PAST),
        (now - timedelta(days=1), BOOKING_PAST),
        (now + timedelta(days=90, seconds=1), BOOKING_TOO_FAR),
    ]:
        with pytest.raises(RequestValidationError) as exc:
            check_booking(when, now)
        assert _message(exc) == (("body", "starts_at"), message)
```

- [ ] **Step 2: Run the tests to verify they fail**

Run (from `backend/`): `uv run pytest -q tests/unit/test_viewing_rules.py tests/integration/test_viewings_api.py tests/isolation/test_isolation_matrix.py`
Expected: FAIL: `ModuleNotFoundError: No module named 'app.viewings.rules'` (and `app.viewings.repository`), so both new files fail to collect; the isolation matrix fails on the viewing routes (404 from routes that do not exist yet).

- [ ] **Step 3: Add the setting, the rules, schemas, repository, resolver, service and router**

`backend/app/auth/deps.py` (change):
```diff
diff --git a/backend/app/auth/deps.py b/backend/app/auth/deps.py
index b08939a..f034650 100644
--- a/backend/app/auth/deps.py
+++ b/backend/app/auth/deps.py
@@ -305,9 +305,10 @@ async def require_user(
     """Any valid session or bearer token, with or without a membership.
 
     A user-only session can reach exactly: `/auth/me`, `/auth/logout`, `/auth/switch-membership`,
-    `/auth/me/notices/dismiss`, `POST /workspaces` (creates the caller's own workspace), and
-    `/apply/{slug}` and `GET /check-types` (global data, no personal data); every agency route
-    uses `require(...)`. The DB scope carries the user only, so row-level security hides all
+    `/auth/me/notices/dismiss`, `POST /workspaces` (creates the caller's own workspace),
+    `/apply/{slug}` and `/viewings/request/{slug}` (both make the caller an applicant of the
+    listing's agency), and `GET /check-types` (global data, no personal data); every agency
+    route uses `require(...)`. The DB scope carries the user only, so row-level security hides all
     agency-owned rows until the route sets an agency.
     """
     await set_db_scope(db, user_id=auth.user_id)
```

`backend/app/core/config.py` (change):
```diff
diff --git a/backend/app/core/config.py b/backend/app/core/config.py
index fee4253..9602306 100644
--- a/backend/app/core/config.py
+++ b/backend/app/core/config.py
@@ -56,6 +56,8 @@ class Settings(BaseSettings):
     application_retention_days: int = Field(180, ge=1, le=3650)
     purge_timeout_seconds: float = Field(900, gt=0)
     apply_rate_per_hour: int = Field(5, ge=1)
+    # Successful viewing requests per user per hour (spec 5.3), counted like apply_rate_per_hour.
+    viewing_request_rate_per_hour: int = Field(5, ge=1)
 
     db_pool_size: int = Field(5, ge=1, le=50)
     db_max_overflow: int = Field(5, ge=0, le=50)
```

`backend/app/main.py` (change):
```diff
diff --git a/backend/app/main.py b/backend/app/main.py
index 8563339..5224b06 100644
--- a/backend/app/main.py
+++ b/backend/app/main.py
@@ -34,6 +34,8 @@ from app.properties.resolver import PropertyResolver
 from app.properties.router import router as properties_router
 from app.tenancies.resolver import TenancyResolver
 from app.tenancies.router import router as tenancies_router
+from app.viewings.resolver import ViewingResolver
+from app.viewings.router import router as viewings_router
 from app.workspaces.router import router as workspaces_router
 
 AUTH_PATH_PREFIX = "/api/v1/auth"
@@ -115,6 +117,8 @@ def create_app(
     register_resolver("listing", ListingResolver())
     app.include_router(applications_router)
     register_resolver("application", ApplicationResolver())
+    app.include_router(viewings_router)
+    register_resolver("viewing", ViewingResolver())
     app.include_router(people_router)
     # Public marketplace and platform operators: no agency scope, no resolver.
     app.include_router(marketplace_router)
```

`backend/app/viewings/repository.py` (create):
```python
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    DateTime,
    Integer,
    Select,
    and_,
    case,
    exists,
    func,
    insert,
    literal,
    literal_column,
    select,
    tuple_,
    update,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.access.models import User
from app.core.display import ERASED_PERSON
from app.listings.models import Listing
from app.properties.address import property_address_expr
from app.properties.models import Property, PropertyLandlord
from app.viewings.models import OPEN_VIEWING_STATUSES, Viewing

# List order (spec 4.2): requests awaiting a time, oldest first; then booked viewings by start
# time; then ended viewings, newest first. Ended rows sort on a mirrored timestamp so that one
# ascending (group, timestamp, id) key covers all three and pages with a single cursor.
SORT_GROUP = case((Viewing.status == "requested", 0), (Viewing.status == "scheduled", 1), else_=2)
_MIRROR = literal_column("timestamptz '2400-01-01 00:00:00+00'", DateTime(timezone=True))
_EPOCH = literal_column("timestamptz '2000-01-01 00:00:00+00'", DateTime(timezone=True))
SORT_AT = case(
    (Viewing.status == "requested", Viewing.created_at),
    (Viewing.status == "scheduled", Viewing.starts_at),
    else_=_MIRROR - (Viewing.created_at - _EPOCH),
)


@dataclass(frozen=True)
class ViewingRow:
    id: UUID
    agency_id: UUID
    listing_id: UUID
    property_id: UUID
    requester_user_id: UUID
    status: str
    preferred_times: list[dict[str, Any]]
    message: str | None
    starts_at: datetime | None
    duration_minutes: int | None
    arrival_instructions: str | None
    applicant_confirmed_at: datetime | None
    outcome_at: datetime | None
    staff_note: str | None
    cancel_reason: str | None
    cancelled_at: datetime | None
    erased_at: datetime | None
    created_at: datetime
    updated_at: datetime
    headline: str
    area_label: str
    property_address: str
    requester_name: str
    requester_email: str
    requester_phone: str | None
    requester_erased: bool


@dataclass(frozen=True)
class ViewingListRow:
    id: UUID
    listing_id: UUID
    property_id: UUID
    requester_user_id: UUID
    headline: str
    area_label: str
    property_address: str
    requester_name: str
    status: str
    starts_at: datetime | None
    duration_minutes: int | None
    arrival_instructions: str | None
    applicant_confirmed_at: datetime | None
    cancel_reason: str | None
    created_at: datetime
    viewer_is_landlord: bool
    sort_group: int
    sort_at: datetime


def _requester_name() -> Any:
    return case((User.erased_at.is_not(None), literal(ERASED_PERSON)), else_=User.full_name)


async def get_viewing(db: AsyncSession, viewing_id: UUID) -> ViewingRow | None:
    """One viewing with its listing, address and requester (needs the agency scope)."""
    stmt = (
        select(
            Viewing.id,
            Viewing.agency_id,
            Viewing.listing_id,
            Viewing.property_id,
            Viewing.requester_user_id,
            Viewing.status,
            Viewing.preferred_times,
            Viewing.message,
            Viewing.starts_at,
            Viewing.duration_minutes,
            Viewing.arrival_instructions,
            Viewing.applicant_confirmed_at,
            Viewing.outcome_at,
            Viewing.staff_note,
            Viewing.cancel_reason,
            Viewing.cancelled_at,
            Viewing.erased_at,
            Viewing.created_at,
            Viewing.updated_at,
            Listing.headline,
            Listing.area_label,
            property_address_expr(),
            User.full_name,
            User.email,
            User.phone,
            User.erased_at.is_not(None),
        )
        .join(Listing, Listing.id == Viewing.listing_id)
        .join(Property, Property.id == Viewing.property_id)
        .join(User, User.id == Viewing.requester_user_id)
        .where(Viewing.id == viewing_id)
    )
    row = (await db.execute(stmt)).one_or_none()
    return ViewingRow(*row) if row else None


async def has_open_viewing(db: AsyncSession, listing_id: UUID, user_id: UUID) -> bool:
    stmt = select(
        exists().where(
            Viewing.listing_id == listing_id,
            Viewing.requester_user_id == user_id,
            Viewing.status.in_(OPEN_VIEWING_STATUSES),
        )
    )
    return bool((await db.execute(stmt)).scalar_one())


async def set_user_phone(db: AsyncSession, user_id: UUID, phone: str) -> None:
    """The phone given with a request is saved to the account (spec D10); erasure blanks it."""
    stmt = update(User).where(User.id == user_id, User.phone.is_distinct_from(phone))
    await db.execute(stmt.values(phone=phone))


async def insert_viewing(db: AsyncSession, values: dict[str, Any]) -> UUID:
    viewing_id: UUID = (
        await db.execute(insert(Viewing).values(**values).returning(Viewing.id))
    ).scalar_one()
    return viewing_id


async def list_viewings(
    db: AsyncSession,
    *,
    visible: Select[tuple[UUID]] | None,
    viewer_id: UUID,
    listing_id: UUID | None,
    property_id: UUID | None,
    status: str | None,
    outcome_needed: bool,
    limit: int,
    after: tuple[int, datetime, UUID] | None,
) -> list[ViewingListRow]:
    viewer_is_landlord = exists().where(
        PropertyLandlord.property_id == Viewing.property_id,
        PropertyLandlord.user_id == viewer_id,
    )
    stmt = (
        select(
            Viewing.id,
            Viewing.listing_id,
            Viewing.property_id,
            Viewing.requester_user_id,
            Listing.headline,
            Listing.area_label,
            property_address_expr(),
            _requester_name(),
            Viewing.status,
            Viewing.starts_at,
            Viewing.duration_minutes,
            Viewing.arrival_instructions,
            Viewing.applicant_confirmed_at,
            Viewing.cancel_reason,
            Viewing.created_at,
            viewer_is_landlord,
            SORT_GROUP,
            SORT_AT,
        )
        .join(Listing, Listing.id == Viewing.listing_id)
        .join(Property, Property.id == Viewing.property_id)
        .join(User, User.id == Viewing.requester_user_id)
        .order_by(SORT_GROUP, SORT_AT, Viewing.id)
        .limit(limit)
    )
    if visible is not None:
        stmt = stmt.where(Viewing.id.in_(visible))
    if listing_id is not None:
        stmt = stmt.where(Viewing.listing_id == listing_id)
    if property_id is not None:
        stmt = stmt.where(Viewing.property_id == property_id)
    if status is not None:
        stmt = stmt.where(Viewing.status == status)
    if outcome_needed:
        stmt = stmt.where(Viewing.status == "scheduled", Viewing.starts_at <= func.now())
    if after:
        stmt = stmt.where(
            tuple_(SORT_GROUP, SORT_AT, Viewing.id)
            > tuple_(
                literal(after[0], Integer),
                literal(after[1], DateTime(timezone=True)),
                literal(after[2]),
            )
        )
    return [ViewingListRow(*r) for r in await db.execute(stmt)]


async def summary(db: AsyncSession) -> tuple[int, int]:
    """(requests awaiting a time, booked viewings whose time has passed) in the scoped agency."""
    stmt = select(
        func.count().filter(Viewing.status == "requested"),
        func.count().filter(and_(Viewing.status == "scheduled", Viewing.starts_at <= func.now())),
    )
    awaiting, outcome_needed = (await db.execute(stmt)).one()
    return int(awaiting), int(outcome_needed)


def _unchanged(seen: ViewingRow) -> Any:
    """The row is still as the caller read it: same status and no write since. Every write sets
    updated_at, so of two concurrent actions on one viewing exactly one matches."""
    return and_(
        Viewing.id == seen.id,
        Viewing.status == seen.status,
        Viewing.updated_at == seen.updated_at,
    )


async def _apply(db: AsyncSession, seen: ViewingRow, values: dict[str, Any]) -> bool:
    stmt = (
        update(Viewing)
        .where(_unchanged(seen))
        .values(**values, updated_at=func.now())
        .returning(Viewing.id)
    )
    return (await db.execute(stmt)).first() is not None


async def book(
    db: AsyncSession,
    seen: ViewingRow,
    *,
    starts_at: datetime,
    duration_minutes: int,
    arrival_instructions: str | None,
    by: UUID,
) -> bool:
    """Book or move the time; clears the requester's confirmation (spec D3)."""
    return await _apply(
        db,
        seen,
        {
            "status": "scheduled",
            "starts_at": starts_at,
            "duration_minutes": duration_minutes,
            "arrival_instructions": arrival_instructions,
            "scheduled_by": by,
            "scheduled_at": func.now(),
            "applicant_confirmed_at": None,
        },
    )


async def confirm(db: AsyncSession, seen: ViewingRow) -> bool:
    return await _apply(db, seen, {"applicant_confirmed_at": func.now()})


async def cancel(
    db: AsyncSession, seen: ViewingRow, *, reason: str, by: UUID, note: str | None
) -> bool:
    values: dict[str, Any] = {
        "status": "cancelled",
        "cancelled_by": by,
        "cancelled_at": func.now(),
        "cancel_reason": reason,
    }
    if note is not None:
        values["staff_note"] = note
    return await _apply(db, seen, values)


async def record_outcome(
    db: AsyncSession, seen: ViewingRow, *, outcome: str, by: UUID, note: str | None
) -> bool:
    values: dict[str, Any] = {"status": outcome, "outcome_by": by, "outcome_at": func.now()}
    if note is not None:
        values["staff_note"] = note
    return await _apply(db, seen, values)
```

`backend/app/viewings/resolver.py` (create):
```python
from uuid import UUID

from sqlalchemy import Select, or_, select

from app.auth.deps import Ctx
from app.properties.models import PropertyLandlord
from app.viewings.models import Viewing


class ViewingResolver:
    """Agency-wide for `viewings.manage`; otherwise the viewings the caller requested, plus the
    viewings of properties the caller is a landlord of (spec 6.1)."""

    def visible_ids(self, ctx: Ctx) -> Select[tuple[UUID]] | None:
        if ctx.has("viewings.manage"):
            return None
        as_landlord = select(PropertyLandlord.property_id).where(
            PropertyLandlord.user_id == ctx.user_id
        )
        return select(Viewing.id).where(
            or_(Viewing.requester_user_id == ctx.user_id, Viewing.property_id.in_(as_landlord))
        )

    async def can_see(self, ctx: Ctx, resource_id: UUID) -> bool:
        stmt = select(Viewing.id).where(Viewing.id == resource_id)
        ids = self.visible_ids(ctx)
        if ids is not None:
            stmt = stmt.where(Viewing.id.in_(ids))
        return (await ctx.db.execute(stmt)).first() is not None
```

`backend/app/viewings/router.py` (create):
```python
import re
from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.auth.deps import Ctx, UserCtx, require, require_user
from app.core.errors import NotFound
from app.core.pagination import DEFAULT_LIMIT, Page, clamp_limit
from app.core.ratelimit import rate_limit
from app.viewings import service
from app.viewings.schemas import (
    CancelIn,
    OutcomeIn,
    ScheduleIn,
    ViewingListItem,
    ViewingOut,
    ViewingRequestIn,
    ViewingStatus,
    ViewingSummaryOut,
)

router = APIRouter(prefix="/api/v1", tags=["viewings"])
SLUG = re.compile(r"[A-Za-z0-9]{12}")


@router.post(
    "/viewings/request/{slug}",
    response_model=ViewingOut,
    status_code=201,
    dependencies=[Depends(rate_limit("viewing-request", "rate_limit_auth_per_minute"))],
)
async def request_viewing(
    slug: str, body: ViewingRequestIn, request: Request, user: UserCtx = Depends(require_user)
) -> ViewingOut:
    """Works for a user-only session (no membership yet): the applicant membership is created
    here, in the listing's agency, as applying does."""
    if not SLUG.fullmatch(slug):
        raise NotFound("listing not found")
    out = await service.request_viewing(request, user, slug, body)
    await user.db.commit()
    await service.count_request(request, user.user_id)
    return out


@router.get("/viewings", response_model=Page[ViewingListItem])
async def list_viewings(
    listing_id: UUID | None = None,
    property_id: UUID | None = None,
    status: ViewingStatus | None = None,
    outcome_needed: bool = False,
    limit: int = DEFAULT_LIMIT,
    cursor: str | None = None,
    ctx: Ctx = Depends(require("viewings.view")),
) -> Page[ViewingListItem]:
    return await service.list_viewings(
        ctx,
        listing_id=listing_id,
        property_id=property_id,
        status=status,
        outcome_needed=outcome_needed,
        limit=clamp_limit(limit),
        cursor=cursor,
    )


# Declared before /viewings/{viewing_id} so "summary" is never read as an id.
@router.get("/viewings/summary", response_model=ViewingSummaryOut)
async def viewings_summary(ctx: Ctx = Depends(require("viewings.manage"))) -> ViewingSummaryOut:
    return await service.get_summary(ctx)


@router.get("/viewings/{viewing_id}", response_model=ViewingOut)
async def get_viewing(viewing_id: UUID, ctx: Ctx = Depends(require("viewings.view"))) -> ViewingOut:
    return await service.get_viewing_detail(ctx, viewing_id)


@router.post("/viewings/{viewing_id}/schedule", response_model=ViewingOut)
async def schedule_viewing(
    viewing_id: UUID, body: ScheduleIn, ctx: Ctx = Depends(require("viewings.manage"))
) -> ViewingOut:
    await service.schedule(ctx, viewing_id, body)
    out = await service.get_viewing_detail(ctx, viewing_id)
    await ctx.db.commit()
    return out


@router.post("/viewings/{viewing_id}/confirm", response_model=ViewingOut)
async def confirm_viewing(
    viewing_id: UUID, ctx: Ctx = Depends(require("viewings.request"))
) -> ViewingOut:
    await service.confirm(ctx, viewing_id)
    out = await service.get_viewing_detail(ctx, viewing_id)
    await ctx.db.commit()
    return out


@router.post("/viewings/{viewing_id}/cancel", response_model=ViewingOut)
async def cancel_viewing(
    viewing_id: UUID,
    body: CancelIn,
    ctx: Ctx = Depends(require("viewings.manage", "viewings.request")),
) -> ViewingOut:
    await service.cancel(ctx, viewing_id, body)
    out = await service.get_viewing_detail(ctx, viewing_id)
    await ctx.db.commit()
    return out


@router.post("/viewings/{viewing_id}/outcome", response_model=ViewingOut)
async def record_viewing_outcome(
    viewing_id: UUID, body: OutcomeIn, ctx: Ctx = Depends(require("viewings.manage"))
) -> ViewingOut:
    await service.record_outcome(ctx, viewing_id, body)
    out = await service.get_viewing_detail(ctx, viewing_id)
    await ctx.db.commit()
    return out
```

`backend/app/viewings/rules.py` (create):
```python
"""Viewing rules whose messages are part of the contract (spec section 7). Each refusal is a
422 in the same shape as a request-body validation error, so forms can show it on the field."""

import re
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi.exceptions import RequestValidationError

LONDON = ZoneInfo("Europe/London")
MAX_PREFERRED_TIMES = 3
PREFERRED_DAYS_AHEAD = 60
BOOKING_DAYS_AHEAD = 90
PHONE_MIN, PHONE_MAX = 7, 20
PHONE = re.compile(r"\+?[0-9][0-9 ]*")

TIMES_COUNT = "Choose between one and three preferred times"
TIMES_RANGE = "Preferred dates must be from today and within the next 60 days"
TIMES_DUPLICATE = "Each preferred time must be different"
PHONE_FORMAT = "Enter a phone number using digits, spaces and an optional + at the start"
BOOKING_PAST = "The viewing time must be in the future"
BOOKING_TOO_FAR = "The viewing must be within the next 90 days"


def london_today(now: datetime | None = None) -> date:
    """Today's date in Europe/London (preferred dates are UK calendar days)."""
    return (now or datetime.now(UTC)).astimezone(LONDON).date()


def invalid(field: str, message: str, value: object) -> RequestValidationError:
    return RequestValidationError(
        [{"type": "value_error", "loc": ("body", field), "msg": message, "input": value}]
    )


def check_preferred_times(times: list[tuple[date, str]], today: date) -> None:
    """One to three (date, part of day) pairs, each different, from today to 60 days ahead."""
    if not 1 <= len(times) <= MAX_PREFERRED_TIMES:
        raise invalid("preferred_times", TIMES_COUNT, len(times))
    last = today + timedelta(days=PREFERRED_DAYS_AHEAD)
    if any(not today <= day <= last for day, _ in times):
        raise invalid("preferred_times", TIMES_RANGE, [d.isoformat() for d, _ in times])
    if len(set(times)) != len(times):
        raise invalid("preferred_times", TIMES_DUPLICATE, len(times))


def check_phone(phone: str | None) -> None:
    """Digits and spaces with an optional leading +, 7 to 20 characters. None means no phone."""
    if phone is None:
        return
    if not PHONE_MIN <= len(phone) <= PHONE_MAX or not PHONE.fullmatch(phone):
        raise invalid("phone", PHONE_FORMAT, phone)


def check_booking(starts_at: datetime, now: datetime) -> None:
    """The booked start must be in the future and no more than 90 days ahead."""
    if starts_at <= now:
        raise invalid("starts_at", BOOKING_PAST, starts_at.isoformat())
    if starts_at > now + timedelta(days=BOOKING_DAYS_AHEAD):
        raise invalid("starts_at", BOOKING_TOO_FAR, starts_at.isoformat())
```

`backend/app/viewings/schemas.py` (create):
```python
import datetime as dt
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

ViewingStatus = Literal["requested", "scheduled", "attended", "no_show", "cancelled"]
DayPart = Literal["morning", "afternoon", "evening"]
CancelReason = Literal[
    "applicant_cancelled", "no_longer_available", "no_suitable_time", "listing_closed", "other"
]
Outcome = Literal["attended", "no_show"]
Duration = Literal[15, 30, 45, 60]


def _blank_to_none(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


class PreferredTime(BaseModel):
    """A date and a part of the day. Count, range and duplicates are checked by the service
    (app/viewings/rules.py) so the messages match the spec word for word."""

    date: dt.date
    part: DayPart


class ViewingRequestIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    full_name: str = Field(min_length=1, max_length=200)
    preferred_times: list[PreferredTime]
    phone: str | None = None  # saved to the account (users.phone); format checked by the rules
    message: str | None = Field(None, max_length=1000)

    @field_validator("phone", "message", mode="before")
    @classmethod
    def _optional_text(cls, value: str | None) -> str | None:
        return _blank_to_none(value)


class ScheduleIn(BaseModel):
    """Book (or move) a time. The start carries its offset; the UI sends Europe/London."""

    model_config = ConfigDict(str_strip_whitespace=True)
    starts_at: AwareDatetime
    duration_minutes: Duration = 30
    arrival_instructions: str | None = Field(None, max_length=500)

    @field_validator("arrival_instructions", mode="before")
    @classmethod
    def _optional_text(cls, value: str | None) -> str | None:
        return _blank_to_none(value)


class CancelIn(BaseModel):
    """`note` is internal and kept only when staff cancel; the requester's is ignored."""

    model_config = ConfigDict(str_strip_whitespace=True)
    reason: CancelReason
    note: str | None = Field(None, max_length=1000)

    @field_validator("note", mode="before")
    @classmethod
    def _optional_text(cls, value: str | None) -> str | None:
        return _blank_to_none(value)


class OutcomeIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    outcome: Outcome
    note: str | None = Field(None, max_length=1000)

    @field_validator("note", mode="before")
    @classmethod
    def _optional_text(cls, value: str | None) -> str | None:
        return _blank_to_none(value)


class ViewingRequesterOut(BaseModel):
    """Email and phone: agency and owner, and the requester themselves; null for others."""

    name: str
    email: str | None
    phone: str | None


class ViewingOut(BaseModel):
    id: UUID
    listing_id: UUID
    property_id: UUID
    headline: str
    address: str  # the requester gets the full address only while the viewing is booked
    status: ViewingStatus
    requester: ViewingRequesterOut
    preferred_times: list[PreferredTime]
    message: str | None
    starts_at: dt.datetime | None
    duration_minutes: int | None
    arrival_instructions: str | None
    applicant_confirmed_at: dt.datetime | None
    outcome_at: dt.datetime | None
    staff_note: str | None  # internal: null for the requester
    cancel_reason: CancelReason | None
    cancelled_at: dt.datetime | None
    created_at: dt.datetime
    can_schedule: bool
    can_confirm: bool
    can_cancel: bool
    can_record_outcome: bool


class ViewingListItem(BaseModel):
    id: UUID
    listing_id: UUID
    property_id: UUID
    headline: str
    address: str
    requester_name: str
    status: ViewingStatus
    starts_at: dt.datetime | None
    duration_minutes: int | None
    arrival_instructions: str | None
    applicant_confirmed: bool
    outcome_needed: bool
    cancel_reason: CancelReason | None
    created_at: dt.datetime
    can_confirm: bool
    can_cancel: bool


class ViewingSummaryOut(BaseModel):
    awaiting_time: int
    outcome_needed: int
```

`backend/app/viewings/service.py` (create):
```python
import base64
import json
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from fastapi import Request

from app.access.resources import require_resource, visible_ids
from app.access.service import audit, grant_membership
from app.applications import repository as applications_repo
from app.auth.deps import Ctx, UserCtx
from app.core.db import set_db_scope
from app.core.display import display_name
from app.core.errors import (
    TRY_AGAIN,
    BadRequest,
    Conflict,
    Forbidden,
    NotFound,
    RateLimited,
    Unauthorized,
)
from app.core.pagination import Page
from app.listings import repository as listings_repo
from app.properties import repository as property_repo
from app.viewings import repository as repo
from app.viewings.models import OPEN_VIEWING_STATUSES, OUTCOMES
from app.viewings.rules import (
    check_booking,
    check_phone,
    check_preferred_times,
    invalid,
    london_today,
)
from app.viewings.schemas import (
    CancelIn,
    OutcomeIn,
    PreferredTime,
    ScheduleIn,
    ViewingListItem,
    ViewingOut,
    ViewingRequesterOut,
    ViewingRequestIn,
    ViewingSummaryOut,
)

KIND = "viewing"
REQUEST_WINDOW_SECONDS = 3600
STAFF_CANCEL_REASONS = frozenset({"no_longer_available", "no_suitable_time", "other"})
REASON_NOT_AVAILABLE = "That cancellation reason is not available"


@dataclass(frozen=True)
class View:
    """What the caller may see and do on one viewing (spec 6.3)."""

    full: bool  # agency, owner or landlord of the property: address and internal notes
    manage: bool  # viewings.manage: contact details and the agency's actions
    own: bool  # the caller asked for this viewing
    can_request: bool  # holds viewings.request: confirms and cancels their own


def _now() -> datetime:
    return datetime.now(UTC)


async def view_for(ctx: Ctx, row: repo.ViewingRow) -> View:
    manage = ctx.has("viewings.manage")
    is_landlord = await property_repo.is_landlord_of(ctx.db, row.property_id, ctx.user_id)
    return View(
        full=manage or is_landlord,
        manage=manage,
        own=row.requester_user_id == ctx.user_id,
        can_request=ctx.has("viewings.request"),
    )


def build_out(row: repo.ViewingRow, view: View, now: datetime) -> ViewingOut:
    is_open = row.status in OPEN_VIEWING_STATUSES
    contact = (view.manage or view.own) and not row.requester_erased
    mine = view.own and view.can_request
    started = row.starts_at is not None and row.starts_at <= now
    return ViewingOut(
        id=row.id,
        listing_id=row.listing_id,
        property_id=row.property_id,
        headline=row.headline,
        address=row.property_address if view.full or row.status == "scheduled" else row.area_label,
        status=row.status,
        requester=ViewingRequesterOut(
            name=display_name(row.requester_name, erased=row.requester_erased),
            email=row.requester_email if contact else None,
            phone=row.requester_phone if contact else None,
        ),
        preferred_times=[PreferredTime.model_validate(p) for p in row.preferred_times],
        message=row.message,
        starts_at=row.starts_at,
        duration_minutes=row.duration_minutes,
        arrival_instructions=row.arrival_instructions,
        applicant_confirmed_at=row.applicant_confirmed_at,
        outcome_at=row.outcome_at,
        staff_note=row.staff_note if view.full else None,
        cancel_reason=row.cancel_reason,
        cancelled_at=row.cancelled_at,
        created_at=row.created_at,
        can_schedule=view.manage and is_open,
        can_confirm=mine and row.status == "scheduled" and row.applicant_confirmed_at is None,
        can_cancel=is_open and (view.manage or mine),
        can_record_outcome=view.manage
        and ((row.status == "scheduled" and started) or row.status in OUTCOMES),
    )


async def _audit(
    ctx: Ctx | UserCtx, agency_id: UUID, action: str, viewing_id: UUID, **metadata: object
) -> None:
    """Ids and codes only: never names, phone numbers, messages, notes or times (spec 10.1)."""
    await audit(
        ctx.db,
        agency_id=agency_id,
        actor_user_id=ctx.user_id,
        action=action,
        outcome="allowed",
        target_type=KIND,
        target_id=str(viewing_id),
        metadata=dict(metadata) or None,
    )


def _request_key(user_id: UUID) -> str:
    return f"rl:viewing-user:{user_id}:{int(time.time() // REQUEST_WINDOW_SECONDS)}"


async def _check_request_limit(request: Request, user_id: UUID) -> None:
    """Refuse once the user has `viewing_request_rate_per_hour` successful requests this hour."""
    limit: int = request.app.state.settings.viewing_request_rate_per_hour
    used = await request.app.state.redis.get(_request_key(user_id))
    if used is not None and int(used) >= limit:
        raise RateLimited(headers={"Retry-After": str(REQUEST_WINDOW_SECONDS)})


async def count_request(request: Request, user_id: UUID) -> None:
    """Count one successful request (call after the commit; refusals do not use quota)."""
    key = _request_key(user_id)
    async with request.app.state.redis.pipeline(transaction=True) as pipe:
        pipe.incr(key)
        pipe.expire(key, REQUEST_WINDOW_SECONDS)
        await pipe.execute()


async def request_viewing(
    request: Request, user: UserCtx, slug: str, body: ViewingRequestIn
) -> ViewingOut:
    """One transaction, in the listing's agency: the same listing gate and locks as applying
    (property, then listing), the applicant membership, the name and phone on the account, the
    viewing and its audit row. The caller commits."""
    await _check_request_limit(request, user.user_id)
    check_preferred_times([(t.date, t.part) for t in body.preferred_times], london_today())
    check_phone(body.phone)
    db = user.db
    agency_id = await listings_repo.published_listing_agency(db, slug)
    if agency_id is None:
        raise NotFound("listing not found")
    await set_db_scope(db, agency_id=agency_id)
    unlocked = await applications_repo.get_listing_for_apply(db, slug, for_update=False)
    if unlocked is None:  # pragma: no cover - just checked
        raise NotFound("listing not found")
    await property_repo.lock_property(db, unlocked.property_id)
    listing = await applications_repo.get_listing_for_apply(db, slug, for_update=True)
    if listing is None or listing.status != "published":  # pragma: no cover - closed meanwhile
        raise NotFound("listing not found")
    if not listing.accepting_applications:
        raise Conflict("This listing is not accepting viewing requests")
    account = await applications_repo.get_user_for_apply(db, user.user_id)
    if account is None:  # pragma: no cover - the session's user always exists
        raise NotFound("user not found")
    if account.erased:
        raise Unauthorized()
    if await repo.has_open_viewing(db, listing.id, user.user_id):
        raise Conflict("You already have a viewing request for this listing")
    if await applications_repo.applicant_removed_by_staff(db, agency_id, user.user_id):
        await audit(
            db,
            agency_id=agency_id,
            actor_user_id=user.user_id,
            action="viewing.request",
            outcome="denied",
            target_type="listing",
            target_id=str(listing.id),
            metadata={"reason": "membership_removed"},
        )
        await db.commit()
        raise Forbidden("You cannot request a viewing with this agency")
    await grant_membership(
        db, agency_id=agency_id, user_id=user.user_id, role_key="applicant", invited_by=None
    )
    await applications_repo.set_user_name(db, user.user_id, body.full_name)
    if body.phone is not None:
        await repo.set_user_phone(db, user.user_id, body.phone)
    viewing_id = await repo.insert_viewing(
        db,
        {
            "agency_id": agency_id,
            "listing_id": listing.id,
            "property_id": listing.property_id,
            "requester_user_id": user.user_id,
            "preferred_times": [
                {"date": t.date.isoformat(), "part": t.part} for t in body.preferred_times
            ],
            "message": body.message,
        },
    )
    await _audit(user, agency_id, "viewing.request", viewing_id, listing_id=str(listing.id))
    row = await repo.get_viewing(db, viewing_id)
    if row is None:  # pragma: no cover - written in this transaction
        raise NotFound(f"{KIND} not found")
    view = View(full=False, manage=False, own=True, can_request=True)
    return build_out(row, view, _now())


async def get_visible(ctx: Ctx, viewing_id: UUID) -> repo.ViewingRow:
    await require_resource(ctx, KIND, viewing_id)
    row = await repo.get_viewing(ctx.db, viewing_id)
    if row is None:  # pragma: no cover - the resolver just saw it in this transaction
        raise NotFound(f"{KIND} not found")
    return row


async def get_viewing_detail(ctx: Ctx, viewing_id: UUID) -> ViewingOut:
    row = await get_visible(ctx, viewing_id)
    return build_out(row, await view_for(ctx, row), _now())


async def schedule(ctx: Ctx, viewing_id: UUID, body: ScheduleIn) -> None:
    row = await get_visible(ctx, viewing_id)
    if row.status not in OPEN_VIEWING_STATUSES:
        raise Conflict("This viewing can no longer be booked")
    check_booking(body.starts_at, _now())
    booked = await repo.book(
        ctx.db,
        row,
        starts_at=body.starts_at,
        duration_minutes=body.duration_minutes,
        arrival_instructions=body.arrival_instructions,
        by=ctx.user_id,
    )
    if not booked:
        raise Conflict(TRY_AGAIN)
    action = "viewing.reschedule" if row.status == "scheduled" else "viewing.schedule"
    await _audit(ctx, ctx.agency_id, action, viewing_id)


async def confirm(ctx: Ctx, viewing_id: UUID) -> None:
    row = await get_visible(ctx, viewing_id)
    if row.requester_user_id != ctx.user_id:
        raise NotFound(f"{KIND} not found")
    if row.status != "scheduled":
        raise Conflict("Only a booked viewing can be confirmed")
    if not await repo.confirm(ctx.db, row):
        raise Conflict(TRY_AGAIN)
    await _audit(ctx, ctx.agency_id, "viewing.confirm", viewing_id)


async def cancel(ctx: Ctx, viewing_id: UUID, body: CancelIn) -> None:
    """The requester cancels with `applicant_cancelled`; viewings.manage with an agency reason.
    `listing_closed` is set only by closing the listing (app/viewings/cascade.py)."""
    row = await get_visible(ctx, viewing_id)
    mine = row.requester_user_id == ctx.user_id and ctx.has("viewings.request")
    if body.reason == "applicant_cancelled":
        allowed, note = mine, None
    else:
        staff = ctx.has("viewings.manage")
        allowed, note = staff and body.reason in STAFF_CANCEL_REASONS, body.note
    if not allowed:
        raise invalid("reason", REASON_NOT_AVAILABLE, body.reason)
    if row.status not in OPEN_VIEWING_STATUSES:
        raise Conflict("This viewing is already finished or cancelled")
    if not await repo.cancel(ctx.db, row, reason=body.reason, by=ctx.user_id, note=note):
        raise Conflict(TRY_AGAIN)
    await _audit(ctx, ctx.agency_id, "viewing.cancel", viewing_id, reason=body.reason)


async def record_outcome(ctx: Ctx, viewing_id: UUID, body: OutcomeIn) -> None:
    """Once the start time has passed; may be corrected later, never back to booked."""
    row = await get_visible(ctx, viewing_id)
    if row.status not in ("scheduled", *OUTCOMES):
        raise Conflict("Only a booked viewing can have an outcome recorded")
    if row.starts_at is None or row.starts_at > _now():
        raise Conflict("You can record the outcome once the viewing time has passed")
    recorded = await repo.record_outcome(
        ctx.db, row, outcome=body.outcome, by=ctx.user_id, note=body.note
    )
    if not recorded:
        raise Conflict(TRY_AGAIN)
    await _audit(ctx, ctx.agency_id, "viewing.outcome", viewing_id, outcome=body.outcome)


def _encode_cursor(group: int, at: datetime, id_: UUID) -> str:
    raw = json.dumps([group, at.isoformat(), str(id_)]).encode()
    return base64.urlsafe_b64encode(raw).decode()


def _decode_cursor(cursor: str | None) -> tuple[int, datetime, UUID] | None:
    if not cursor:
        return None
    try:
        group, at, id_ = json.loads(base64.urlsafe_b64decode(cursor.encode()))
        return int(group), datetime.fromisoformat(at), UUID(id_)
    except (ValueError, TypeError) as exc:
        raise BadRequest("invalid cursor") from exc


async def list_viewings(
    ctx: Ctx,
    *,
    listing_id: UUID | None,
    property_id: UUID | None,
    status: str | None,
    outcome_needed: bool,
    limit: int,
    cursor: str | None,
) -> Page[ViewingListItem]:
    rows = await repo.list_viewings(
        ctx.db,
        visible=visible_ids(ctx, KIND),
        viewer_id=ctx.user_id,
        listing_id=listing_id,
        property_id=property_id,
        status=status,
        outcome_needed=outcome_needed,
        limit=limit + 1,
        after=_decode_cursor(cursor),
    )
    more = len(rows) > limit
    rows = rows[:limit]
    last = rows[-1] if rows else None
    next_cursor = _encode_cursor(last.sort_group, last.sort_at, last.id) if more and last else None
    manage, can_request, now = ctx.has("viewings.manage"), ctx.has("viewings.request"), _now()
    items = []
    for r in rows:
        mine = r.requester_user_id == ctx.user_id and can_request
        is_open = r.status in OPEN_VIEWING_STATUSES
        full = manage or r.viewer_is_landlord or r.status == "scheduled"
        items.append(
            ViewingListItem(
                id=r.id,
                listing_id=r.listing_id,
                property_id=r.property_id,
                headline=r.headline,
                address=r.property_address if full else r.area_label,
                requester_name=r.requester_name,
                status=r.status,
                starts_at=r.starts_at,
                duration_minutes=r.duration_minutes,
                arrival_instructions=r.arrival_instructions,
                applicant_confirmed=r.applicant_confirmed_at is not None,
                outcome_needed=r.status == "scheduled"
                and r.starts_at is not None
                and r.starts_at <= now,
                cancel_reason=r.cancel_reason,
                created_at=r.created_at,
                can_confirm=mine and r.status == "scheduled" and r.applicant_confirmed_at is None,
                can_cancel=is_open and (manage or mine),
            )
        )
    return Page[ViewingListItem](items=items, next_cursor=next_cursor)


async def get_summary(ctx: Ctx) -> ViewingSummaryOut:
    awaiting, outcome_needed = await repo.summary(ctx.db)
    return ViewingSummaryOut(awaiting_time=awaiting, outcome_needed=outcome_needed)
```

- [ ] **Step 4: Run the tests and the gate**

Run (from `backend/`): `uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest -q tests/unit/test_viewing_rules.py tests/integration/test_viewings_api.py tests/isolation/test_isolation_matrix.py`
Expected: PASS (148 tests).

- [ ] **Step 5: Commit**

```bash
git add backend/app/auth/deps.py backend/app/core/config.py backend/app/main.py backend/app/viewings/repository.py backend/app/viewings/resolver.py backend/app/viewings/router.py backend/app/viewings/rules.py backend/app/viewings/schemas.py backend/app/viewings/service.py backend/tests/integration/test_viewings_api.py backend/tests/isolation/test_isolation_matrix.py backend/tests/unit/test_viewing_rules.py
git commit -m "feat(viewings): request, list, book, confirm, cancel and outcome API with the isolation matrix" \
  --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```

---

### Task B-3: Listing close and approval cancel open viewings; the application's viewing

**Depends on:** B-2.

**Files:**
- Create: `backend/app/viewings/cascade.py`, `backend/tests/integration/test_viewings_lifecycle.py`
- Modify: `backend/app/applications/decisions.py`, `backend/app/applications/schemas.py`, `backend/app/applications/service.py`, `backend/app/listings/service.py`, `backend/app/tenancies/service.py`, `backend/app/viewings/repository.py`

**Interfaces:**
- Consumes: `Viewing`, `OPEN_VIEWING_STATUSES` (B-1); `audit`; the close paths `listings.service.close`, `tenancies.service.activate` (its loop over `repo.close_open_listings`) and `applications.decisions.approve`; `ApplicationOut` and `build_out` (`app/applications/`).
- Produces:
  - `app.viewings.cascade.cancel_open_viewings(db, *, agency_id, listing_id, actor_user_id, reason="listing_closed", keep_requester=None) -> list[UUID]`.
  - `app.viewings.repository.LatestViewing`, `latest_for_application(db, *, listing_id, user_id) -> LatestViewing | None`.
  - `app.applications.schemas.ApplicationViewingStatus`, `ApplicationViewingOut`; `ApplicationOut.viewing: ApplicationViewingOut | None`.

What this task proves: closing a listing cancels its requested and booked viewings with `listing_closed`, the closer as `cancelled_by`, one `viewing.cancel` audit row each, and leaves ended viewings alone; activating a tenancy cancels the viewings of the listing it closes; approving an application cancels everyone else's open viewings with `no_longer_available` and keeps the approved lead's; an operator take-down cancels nothing; stopping applications by hand keeps open viewings; the application shows the lead's latest viewing of that listing that was not cancelled (none, requested, attended, latest wins, other listings ignored), with the internal note for staff and never for the applicant.

- [ ] **Step 1: Write the failing tests**

`backend/tests/integration/test_viewings_lifecycle.py` (create):
```python
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import bearer_for_role
from tests.factories import (
    add_tenancy_tenant,
    audit_rows,
    create_agency,
    create_application,
    create_landlord_link,
    create_listing,
    create_membership,
    create_property,
    create_tenancy,
    create_user,
    create_viewing,
    make_operator,
    sync_listing,
)
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration


async def _statuses(
    engine: AsyncEngine, agency: UUID, ids: list[UUID]
) -> dict[UUID, tuple[Any, ...]]:
    async with engine.connect() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        rows = await conn.execute(
            text(
                "SELECT id, status, cancel_reason, cancelled_by FROM viewings WHERE id = ANY(:ids)"
            ),
            {"ids": ids},
        )
        return {r[0]: (r[1], r[2], r[3]) for r in rows}


async def _world(engine: AsyncEngine, **property_kw: Any) -> dict[str, Any]:
    """A published listing with one viewing in each state."""
    agency = await create_agency(engine)
    prop = await create_property(engine, agency, **property_kw)
    listing = await create_listing(engine, agency, prop, status="published")
    viewings = {}
    for status in ("requested", "scheduled", "attended", "cancelled"):
        viewings[status] = await create_viewing(
            engine, agency, listing, await create_user(engine), status=status
        )
    return {"agency": agency, "property": prop, "listing": listing, "viewings": viewings}


async def _cancel_audits(engine: AsyncEngine, agency: UUID) -> list[tuple[str, Any, UUID]]:
    return [
        (a["target_id"], a["metadata"], a["actor_user_id"])
        for a in await audit_rows(engine, agency, "viewing.cancel")
    ]


async def test_closing_a_listing_cancels_its_open_viewings(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    world = await _world(migrator_engine)
    v = world["viewings"]
    staff = await bearer_for_role(issuer, idp, migrator_engine, "agency_staff", world["agency"])
    r = await client.post(f"/api/v1/listings/{world['listing']}/close", headers=staff["headers"])
    assert r.status_code == 200, r.text
    rows = await _statuses(migrator_engine, world["agency"], list(v.values()))
    closed = ("cancelled", "listing_closed", staff["user"])
    assert rows[v["requested"]] == closed and rows[v["scheduled"]] == closed
    assert rows[v["attended"]][0] == "attended"
    assert rows[v["cancelled"]][1] == "other"  # an earlier cancellation is untouched
    assert sorted(await _cancel_audits(migrator_engine, world["agency"])) == sorted(
        (str(v[s]), {"reason": "listing_closed"}, staff["user"]) for s in ("requested", "scheduled")
    )


async def test_activating_a_tenancy_cancels_the_viewings_of_the_listing_it_closes(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    world = await _world(migrator_engine)
    agency, v = world["agency"], world["viewings"]
    tenant = await create_user(migrator_engine)
    await create_membership(migrator_engine, agency, tenant, "applicant")
    tenancy = await create_tenancy(
        migrator_engine, agency, world["property"], start_date=date.today() + timedelta(days=20)
    )
    await add_tenancy_tenant(migrator_engine, agency, tenancy, user_id=tenant, is_lead=True)
    staff = await bearer_for_role(issuer, idp, migrator_engine, "agency_staff", agency)
    r = await client.post(f"/api/v1/tenancies/{tenancy}/activate", headers=staff["headers"])
    assert r.status_code == 200, r.text
    rows = await _statuses(migrator_engine, agency, [v["requested"], v["scheduled"]])
    assert set(rows.values()) == {("cancelled", "listing_closed", staff["user"])}


async def test_approving_an_application_cancels_other_open_viewings_but_keeps_the_leads(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    # Outside England no check is required, so the landlord can approve at once.
    world = await _world(migrator_engine, jurisdiction="wales", approval_authority="landlord")
    agency, v = world["agency"], world["viewings"]
    landlord = await create_user(migrator_engine)
    await create_membership(migrator_engine, agency, landlord, "landlord")
    await create_landlord_link(migrator_engine, agency, world["property"], landlord)
    lead = await create_user(migrator_engine, full_name="Amelia Grant")
    await create_membership(migrator_engine, agency, lead, "applicant")
    leads_viewing = await create_viewing(
        migrator_engine, agency, world["listing"], lead, status="scheduled"
    )
    application = await create_application(migrator_engine, agency, world["listing"], lead)
    h = (await bearer_for_role(issuer, idp, migrator_engine, "landlord", agency, landlord))[
        "headers"
    ]
    r = await client.post(f"/api/v1/applications/{application}/approve", headers=h)
    assert r.status_code == 200, r.text
    rows = await _statuses(migrator_engine, agency, [leads_viewing, v["requested"], v["scheduled"]])
    assert rows[leads_viewing][0] == "scheduled"
    assert (
        rows[v["requested"]]
        == rows[v["scheduled"]]
        == (
            "cancelled",
            "no_longer_available",
            landlord,
        )
    )
    reasons = {m["reason"] for _, m, _ in await _cancel_audits(migrator_engine, agency)}
    assert reasons == {"no_longer_available"}


async def test_an_operator_take_down_leaves_viewings_alone(
    client: AsyncClient, issuer: FakeIssuer, migrator_engine: AsyncEngine
) -> None:
    world = await _world(migrator_engine)
    v = world["viewings"]
    await sync_listing(migrator_engine, world["agency"], world["listing"])
    sub = f"sub-{uuid.uuid4()}"
    operator = await create_user(migrator_engine, sub=sub)
    await make_operator(migrator_engine, operator)
    async with migrator_engine.connect() as conn:
        slug = (
            await conn.execute(
                text("SELECT slug FROM listings WHERE id = :l"), {"l": world["listing"]}
            )
        ).scalar_one()
    r = await client.post(
        f"/api/v1/operator/listings/{slug}/take-down",
        headers={"Authorization": f"Bearer {issuer.access_token(sub)}"},
        json={"reason": "scam", "note": "Fake"},
    )
    assert r.status_code == 200, r.text
    rows = await _statuses(migrator_engine, world["agency"], [v["requested"], v["scheduled"]])
    assert sorted(s for s, _, _ in rows.values()) == ["requested", "scheduled"]
    assert await _cancel_audits(migrator_engine, world["agency"]) == []


async def test_stopping_applications_by_hand_refuses_new_requests_but_keeps_open_viewings(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    world = await _world(migrator_engine)
    staff = await bearer_for_role(issuer, idp, migrator_engine, "agency_staff", world["agency"])
    r = await client.patch(
        f"/api/v1/listings/{world['listing']}",
        headers=staff["headers"],
        json={"accepting_applications": False},
    )
    assert r.status_code == 200, r.text
    rows = await _statuses(migrator_engine, world["agency"], [world["viewings"]["requested"]])
    assert [s for s, _, _ in rows.values()] == ["requested"]


async def test_the_application_shows_the_leads_latest_viewing_that_was_not_cancelled(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    agency = await create_agency(migrator_engine)
    prop = await create_property(migrator_engine, agency)
    listing = await create_listing(migrator_engine, agency, prop, status="published")
    other_listing_prop = await create_property(migrator_engine, agency)
    other_listing = await create_listing(
        migrator_engine, agency, other_listing_prop, status="published"
    )
    lead = await bearer_for_role(issuer, idp, migrator_engine, "applicant", agency)
    application = await create_application(migrator_engine, agency, listing, lead["user"])
    staff = (await bearer_for_role(issuer, idp, migrator_engine, "agency_staff", agency))["headers"]
    url = f"/api/v1/applications/{application}"

    async def shown(headers: dict[str, str]) -> Any:
        return (await client.get(url, headers=headers)).json()["viewing"]

    assert await shown(staff) is None
    await create_viewing(migrator_engine, agency, other_listing, lead["user"])  # another listing
    await create_viewing(migrator_engine, agency, listing, lead["user"], status="cancelled")
    assert await shown(staff) is None  # cancelled viewings are ignored

    attended_at = datetime(2027, 1, 14, 10, 30, tzinfo=UTC)
    await create_viewing(
        migrator_engine,
        agency,
        listing,
        lead["user"],
        status="attended",
        starts_at=attended_at,
        staff_note="Keen, asked about parking",
    )
    full = await shown(staff)
    assert datetime.fromisoformat(full["starts_at"]) == attended_at
    assert (full["status"], full["note"]) == ("attended", "Keen, asked about parking")
    own = await shown(lead["headers"])
    assert (own["status"], own["note"]) == ("attended", None)  # applicants never see the note

    await create_viewing(migrator_engine, agency, listing, lead["user"])  # asked again since
    latest = await shown(staff)
    assert (latest["status"], latest["starts_at"], latest["note"]) == ("requested", None, None)
```

- [ ] **Step 2: Run the tests to verify they fail**

Run (from `backend/`): `uv run pytest -q tests/integration/test_viewings_lifecycle.py`
Expected: FAIL: the close, activation and approval tests find the viewings still open, and the application tests fail with `KeyError: 'viewing'`. (The take-down and stop-by-hand tests already pass: they pin behaviour that must not change.)

- [ ] **Step 3: Add the cascade, call it from the three paths, and add the application's viewing**

`backend/app/applications/decisions.py` (change):
```diff
diff --git a/backend/app/applications/decisions.py b/backend/app/applications/decisions.py
index 4cb69dc..05ff30d 100644
--- a/backend/app/applications/decisions.py
+++ b/backend/app/applications/decisions.py
@@ -16,6 +16,7 @@ from app.marketplace.sync import sync_marketplace_listing
 from app.properties import repository as property_repo
 from app.properties.service import get_property_for_update
 from app.tenancies.service import TenantSpec, create_draft_tenancy
+from app.viewings.cascade import cancel_open_viewings
 
 DEFAULT_NOTICE_PERIOD_DAYS = 30
 
@@ -66,7 +67,8 @@ async def _set_decision(ctx: Ctx, application_id: UUID, status: str, reason: str
 
 async def approve(ctx: Ctx, application_id: UUID) -> UUID:
     """Approve: required checks done, draft tenancy for the lead and every joint applicant,
-    listing stops accepting applications. Returns the new tenancy id."""
+    listing stops accepting applications and other people's open viewings of it are cancelled.
+    Returns the new tenancy id."""
     row = await _decide_guard(ctx, application_id, "application.approve")
     checks = await repo.list_checks(ctx.db, application_id)
     outstanding = [
@@ -104,6 +106,14 @@ async def approve(ctx: Ctx, application_id: UUID) -> UUID:
         .values(accepting_applications=False, updated_at=func.now())
     )
     await sync_marketplace_listing(ctx.db, row.listing_id)
+    await cancel_open_viewings(
+        ctx.db,
+        agency_id=ctx.agency_id,
+        listing_id=row.listing_id,
+        actor_user_id=ctx.user_id,
+        reason="no_longer_available",
+        keep_requester=row.lead_user_id,
+    )
     await audit(
         ctx.db,
         agency_id=ctx.agency_id,
```

`backend/app/applications/schemas.py` (change):
```diff
diff --git a/backend/app/applications/schemas.py b/backend/app/applications/schemas.py
index 51b4876..3296fc6 100644
--- a/backend/app/applications/schemas.py
+++ b/backend/app/applications/schemas.py
@@ -11,6 +11,8 @@ PersonKind = Literal["lead", "joint_applicant", "occupier"]
 EmploymentStatus = Literal["employed", "self_employed", "student", "retired", "unemployed", "other"]
 CheckStatus = Literal["pending", "passed", "failed", "not_required"]
 RecordedCheckStatus = Literal["passed", "failed", "not_required"]
+# A cancelled viewing is never shown on an application (viewings spec D6).
+ApplicationViewingStatus = Literal["requested", "scheduled", "attended", "no_show"]
 AppliesTo = Literal["every_adult", "applicants"]
 MAX_INCOME_PENCE = 100_000_000_00  # £100m a year: a typing-error guard
 
@@ -126,6 +128,14 @@ class DecisionOut(BaseModel):
     reason: str | None  # internal: null for applicants
 
 
+class ApplicationViewingOut(BaseModel):
+    """The lead applicant's latest viewing of the listing that was not cancelled."""
+
+    starts_at: datetime | None
+    status: ApplicationViewingStatus
+    note: str | None  # the internal staff note: null for applicants
+
+
 class ApplicationOut(BaseModel):
     id: UUID
     listing_id: UUID
@@ -141,6 +151,7 @@ class ApplicationOut(BaseModel):
     created_at: datetime
     people: list[ApplicationPersonOut]
     decision: DecisionOut | None
+    viewing: ApplicationViewingOut | None
     can_review: bool
     can_decide: bool
     can_withdraw: bool
```

`backend/app/applications/service.py` (change):
```diff
diff --git a/backend/app/applications/service.py b/backend/app/applications/service.py
index cb4ed9d..20f7182 100644
--- a/backend/app/applications/service.py
+++ b/backend/app/applications/service.py
@@ -14,6 +14,7 @@ from app.applications.schemas import (
     ApplicationListItem,
     ApplicationOut,
     ApplicationPersonOut,
+    ApplicationViewingOut,
     ApplyIn,
     CheckIn,
     CheckOut,
@@ -34,6 +35,7 @@ from app.core.errors import (
 from app.core.pagination import Page, decode_cursor, encode_cursor
 from app.listings import repository as listings_repo
 from app.properties import repository as property_repo
+from app.viewings import repository as viewings_repo
 
 KIND = "application"
 APPLY_WINDOW_SECONDS = 3600
@@ -266,6 +268,16 @@ async def build_out(db: AsyncSession, row: repo.ApplicationRow, viewer: Viewer)
             decided_by_name=None if viewer.applicant_view else row.decided_by_name,
             reason=None if viewer.applicant_view else row.decision_reason,
         )
+    latest = await viewings_repo.latest_for_application(
+        db, listing_id=row.listing_id, user_id=row.lead_user_id
+    )
+    viewing = None
+    if latest is not None:
+        viewing = ApplicationViewingOut(
+            starts_at=latest.starts_at,
+            status=latest.status,
+            note=None if viewer.applicant_view else latest.staff_note,
+        )
     return ApplicationOut(
         id=row.id,
         listing_id=row.listing_id,
@@ -281,6 +293,7 @@ async def build_out(db: AsyncSession, row: repo.ApplicationRow, viewer: Viewer)
         created_at=row.created_at,
         people=people,
         decision=decision,
+        viewing=viewing,
         can_review=viewer.can_review,
         can_decide=viewer.can_decide,
         can_withdraw=viewer.can_withdraw,
```

`backend/app/listings/service.py` (change):
```diff
diff --git a/backend/app/listings/service.py b/backend/app/listings/service.py
index 4d5e439..5ef4359 100644
--- a/backend/app/listings/service.py
+++ b/backend/app/listings/service.py
@@ -36,6 +36,7 @@ from app.marketplace.rules import deposit_cap_message, england_deposit_cap
 from app.marketplace.sync import sync_marketplace_listing
 from app.properties import repository as property_repo
 from app.properties.service import get_property_for_update
+from app.viewings.cascade import cancel_open_viewings
 
 log = logging.getLogger(__name__)
 
@@ -223,6 +224,9 @@ async def close(ctx: Ctx, listing_id: UUID) -> list[str]:
         {"status": "closed", "closed_at": func.now(), "accepting_applications": False},
     )
     await sync_marketplace_listing(ctx.db, listing_id)
+    await cancel_open_viewings(
+        ctx.db, agency_id=ctx.agency_id, listing_id=listing_id, actor_user_id=ctx.user_id
+    )
     await _audit(ctx, "listing.close", listing_id, previous_status=row.status)
     if row.status != "published":
         return []
```

`backend/app/tenancies/service.py` (change):
```diff
diff --git a/backend/app/tenancies/service.py b/backend/app/tenancies/service.py
index 90498e3..8bf1bfd 100644
--- a/backend/app/tenancies/service.py
+++ b/backend/app/tenancies/service.py
@@ -27,6 +27,7 @@ from app.tenancies.schemas import (
     TenancyUpdate,
     TenantIn,
 )
+from app.viewings.cascade import cancel_open_viewings
 
 log = logging.getLogger(__name__)
 
@@ -283,8 +284,12 @@ async def activate(ctx: Ctx, idp: IdentityProvider, tenancy_id: UUID) -> Activat
         raise
     closed = await repo.close_open_listings(ctx.db, row.property_id)
     for c in closed:
-        # Same transaction and agency scope: a let property leaves the marketplace at once.
+        # Same transaction and agency scope: a let property leaves the marketplace at once,
+        # and its open viewings are cancelled.
         await sync_marketplace_listing(ctx.db, c.id)
+        await cancel_open_viewings(
+            ctx.db, agency_id=ctx.agency_id, listing_id=c.id, actor_user_id=ctx.user_id
+        )
         await audit(
             ctx.db,
             agency_id=ctx.agency_id,
```

`backend/app/viewings/cascade.py` (create):
```python
"""Cancelling the open viewings of a listing that is no longer offered (viewings spec D11).

Called inside the caller's transaction and agency scope by every path that closes a listing
(the listing close route and tenancy activation, reason `listing_closed`) and by application
approval, which stops the listing accepting applications (reason `no_longer_available`; the
approved lead keeps their own viewing). An operator take-down never calls it: that is the
platform's action and does not touch agency records.
"""

from uuid import UUID

from sqlalchemy import func, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.access.service import audit
from app.viewings.models import OPEN_VIEWING_STATUSES, Viewing


async def cancel_open_viewings(
    db: AsyncSession,
    *,
    agency_id: UUID,
    listing_id: UUID,
    actor_user_id: UUID,
    reason: str = "listing_closed",
    keep_requester: UUID | None = None,
) -> list[UUID]:
    """Cancel every requested or booked viewing of the listing, each audited once with the
    caller as actor. Returns the ids cancelled."""
    stmt = (
        update(Viewing)
        .where(Viewing.listing_id == listing_id, Viewing.status.in_(OPEN_VIEWING_STATUSES))
        .values(
            status="cancelled",
            cancelled_by=actor_user_id,
            cancelled_at=func.now(),
            cancel_reason=reason,
            updated_at=func.now(),
        )
        .returning(Viewing.id)
    )
    if keep_requester is not None:
        stmt = stmt.where(Viewing.requester_user_id != keep_requester)
    cancelled = sorted(r[0] for r in await db.execute(stmt))
    for viewing_id in cancelled:
        await audit(
            db,
            agency_id=agency_id,
            actor_user_id=actor_user_id,
            action="viewing.cancel",
            outcome="allowed",
            target_type="viewing",
            target_id=str(viewing_id),
            metadata={"reason": reason},
        )
    return cancelled
```

`backend/app/viewings/repository.py` (change):
```diff
diff --git a/backend/app/viewings/repository.py b/backend/app/viewings/repository.py
index 49c00ed..6cacd47 100644
--- a/backend/app/viewings/repository.py
+++ b/backend/app/viewings/repository.py
@@ -235,6 +235,32 @@ async def summary(db: AsyncSession) -> tuple[int, int]:
     return int(awaiting), int(outcome_needed)
 
 
+@dataclass(frozen=True)
+class LatestViewing:
+    starts_at: datetime | None
+    status: str
+    staff_note: str | None
+
+
+async def latest_for_application(
+    db: AsyncSession, *, listing_id: UUID, user_id: UUID
+) -> LatestViewing | None:
+    """The person's latest viewing of the listing that was not cancelled (viewings spec D6:
+    derived at read time, so it works whether they applied before or after viewing)."""
+    stmt = (
+        select(Viewing.starts_at, Viewing.status, Viewing.staff_note)
+        .where(
+            Viewing.listing_id == listing_id,
+            Viewing.requester_user_id == user_id,
+            Viewing.status != "cancelled",
+        )
+        .order_by(Viewing.created_at.desc(), Viewing.id.desc())
+        .limit(1)
+    )
+    row = (await db.execute(stmt)).one_or_none()
+    return LatestViewing(*row) if row else None
+
+
 def _unchanged(seen: ViewingRow) -> Any:
     """The row is still as the caller read it: same status and no write since. Every write sets
     updated_at, so of two concurrent actions on one viewing exactly one matches."""
```

- [ ] **Step 4: Run the tests and the gate**

Run (from `backend/`): `uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest -q tests/integration/test_viewings_lifecycle.py tests/integration/test_listings_api.py tests/integration/test_tenancies_api.py tests/integration/test_decisions_api.py tests/integration/test_applications_api.py tests/integration/test_apply_api.py tests/integration/test_moderation_api.py`
Expected: PASS (149 tests).

- [ ] **Step 5: Commit**

```bash
git add backend/app/applications/decisions.py backend/app/applications/schemas.py backend/app/applications/service.py backend/app/listings/service.py backend/app/tenancies/service.py backend/app/viewings/cascade.py backend/app/viewings/repository.py backend/tests/integration/test_viewings_lifecycle.py
git commit -m "feat(viewings): closing a listing or approving an application cancels open viewings; the application shows its viewing" \
  --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```

---

### Task B-4: Erasure, retention, purge output; regenerated client types

**Depends on:** B-3.

**Files:**
- Create: `backend/tests/integration/test_viewings_erasure_retention.py`
- Modify: `backend/app/cli.py`, `backend/app/people/erasure.py`, `backend/app/people/repository.py`, `backend/app/people/retention.py`, `backend/app/people/schemas.py`, `backend/tests/integration/test_marketplace_reports.py`, `backend/tests/integration/test_people_api.py`, `backend/tests/integration/test_retention.py`, `frontend/src/test/fixtures.ts`
- Regenerate (commands in the steps, never edited by hand): `frontend/openapi.json`, `frontend/src/api/schema.d.ts`, `public-site/src/api/schema.d.ts`

**Interfaces:**
- Consumes: `Viewing`, `OPEN_VIEWING_STATUSES`, `ENDED_VIEWING_STATUSES` (B-1); `erase_blockers`, `erase_person`, `BLOCKER_TEXT` (`app/people/erasure.py`); `purge_applications`, `_remove_applicant_unless_live` (`app/people/retention.py`); the `purge-applications` command.
- Produces:
  - Blocker code `open_viewing` (`EraseBlocker`, `BLOCKER_TEXT`: "they have an open viewing"); `people.repository.has_open_viewing(db, user_id)`.
  - `app.people.erasure.blank_viewing_personal_data(db, *where) -> list[UUID]`; erasure audit metadata gains `viewings_erased`.
  - `app.people.retention.purge_agency_viewings(db, agency_id, *, retention_days, now) -> int` and `purge_viewings(engine, *, retention_days, now=None) -> int`; the applicant membership also stays while an unerased viewing exists.
  - `purge-applications` output `{"purged", "viewings_purged", "report_ip_hashes_cleared", "reports_deleted"}`.
  - Regenerated `frontend/openapi.json`, `frontend/src/api/schema.d.ts`, `public-site/src/api/schema.d.ts`; `viewing: null` in `myApplicationOut` and `applicationFixture`.

What this task proves: a requested or booked viewing blocks erasure (shown on the person and as the 409 text); erasure blanks the message and internal note of the person's ended viewings, keeps their status and time, and leaves other people's alone; retention blanks only viewings that ended (from `outcome_at` or `cancelled_at`) before the period, exactly at the boundary, audits `viewing.purge` with no metadata and no actor, and is idempotent; a person whose only link was a viewing loses the applicant membership once it is purged (flagged as removed by retention, so they may ask again), while an open or recently ended viewing keeps it; the CLI prints `viewings_purged`; the client types build.

- [ ] **Step 1: Write the failing tests**

`frontend/src/test/fixtures.ts` changes here because the regenerated `ApplicationOut` requires `viewing`; it is applied with the other test changes and checked by the type-check in step 4.

`backend/tests/integration/test_marketplace_reports.py` (change):
```diff
diff --git a/backend/tests/integration/test_marketplace_reports.py b/backend/tests/integration/test_marketplace_reports.py
index 1360308..8bb3d09 100644
--- a/backend/tests/integration/test_marketplace_reports.py
+++ b/backend/tests/integration/test_marketplace_reports.py
@@ -222,4 +222,4 @@ async def test_the_daily_purge_command_also_purges_reports(
 ) -> None:
     await cli._run(argparse.Namespace(command="purge-applications"), settings)
     out = json.loads(capsys.readouterr().out)
-    assert set(out) == {"purged", "report_ip_hashes_cleared", "reports_deleted"}
+    assert set(out) == {"purged", "viewings_purged", "report_ip_hashes_cleared", "reports_deleted"}
```

`backend/tests/integration/test_people_api.py` (change):
```diff
diff --git a/backend/tests/integration/test_people_api.py b/backend/tests/integration/test_people_api.py
index 1e6831f..32e702d 100644
--- a/backend/tests/integration/test_people_api.py
+++ b/backend/tests/integration/test_people_api.py
@@ -307,6 +307,7 @@ async def test_erase_blanks_every_listed_field(
     assert erase["target_id"] == str(p["user"]) and erase["target_type"] == "person"
     assert erase["metadata"] == {
         "applications_erased": 2,
+        "viewings_erased": 0,
         "invites_erased": 1,
         "memberships_removed": 1,
     }
```

`backend/tests/integration/test_retention.py` (change):
```diff
diff --git a/backend/tests/integration/test_retention.py b/backend/tests/integration/test_retention.py
index c0e4abc..b4578e5 100644
--- a/backend/tests/integration/test_retention.py
+++ b/backend/tests/integration/test_retention.py
@@ -231,6 +231,7 @@ async def test_cli_purge_applications_runs_as_app_user(
     await cli._run(argparse.Namespace(command="purge-applications"), settings)
     assert json.loads(capsys.readouterr().out) == {
         "purged": 0,
+        "viewings_purged": 0,
         "report_ip_hashes_cleared": 0,
         "reports_deleted": 0,
     }
```

`backend/tests/integration/test_viewings_erasure_retention.py` (create):
```python
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.people import erasure
from app.people.retention import purge_applications, purge_viewings
from tests.auth_helpers import bearer_for_role
from tests.factories import (
    audit_rows,
    create_agency,
    create_application,
    create_listing,
    create_membership,
    create_property,
    create_user,
    create_viewing,
)
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
NOW = datetime(2027, 6, 1, 3, 0, tzinfo=UTC)
DAYS = 180
NAME = "Amelia Grant"


@pytest.fixture(autouse=True)
def _no_retry_delay(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(erasure, "RETRY_DELAYS_SECONDS", (0.0, 0.0, 0.0))


async def _listing(engine: AsyncEngine) -> tuple[UUID, UUID]:
    agency = await create_agency(engine)
    listing = await create_listing(
        engine, agency, await create_property(engine, agency), status="published"
    )
    return agency, listing


async def _viewings(engine: AsyncEngine, agency: UUID, ids: list[UUID]) -> dict[UUID, Any]:
    async with engine.connect() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        rows = await conn.execute(
            text(
                "SELECT id, status, starts_at IS NOT NULL, message, staff_note, "
                "erased_at IS NOT NULL FROM viewings WHERE id = ANY(:ids)"
            ),
            {"ids": ids},
        )
        return {r[0]: tuple(r[1:]) for r in rows}


async def _applicant_status(engine: AsyncEngine, agency: UUID, user: UUID) -> str:
    async with engine.connect() as conn:
        status: str = (
            await conn.execute(
                text(
                    "SELECT m.status FROM memberships m JOIN roles r ON r.id = m.role_id "
                    "WHERE m.agency_id = :a AND m.user_id = :u AND r.key = 'applicant'"
                ),
                {"a": agency, "u": user},
            )
        ).scalar_one()
    return status


# ---- Erasure --------------------------------------------------------------------------------


@pytest.mark.parametrize("status", ["requested", "scheduled"])
async def test_an_open_viewing_blocks_erasure(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    status: str,
) -> None:
    agency, listing = await _listing(migrator_engine)
    person = await create_user(migrator_engine, full_name=NAME)
    await create_membership(migrator_engine, agency, person, "applicant")
    await create_viewing(migrator_engine, agency, listing, person, status=status)
    admin = (await bearer_for_role(issuer, idp, migrator_engine, "agency_admin", agency))["headers"]
    body = (await client.get(f"/api/v1/people/{person}", headers=admin)).json()
    assert (body["can_erase"], body["erase_blockers"]) == (False, ["open_viewing"])
    r = await client.post(
        f"/api/v1/people/{person}/erase", headers=admin, json={"confirm_name": NAME}
    )
    assert r.status_code == 409
    assert r.json()["detail"] == "This person's data can't be erased: they have an open viewing"


async def test_erasure_blanks_ended_viewings_and_keeps_their_dates_and_outcomes(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    agency, listing = await _listing(migrator_engine)
    person = await create_user(migrator_engine, full_name=NAME)
    await create_membership(migrator_engine, agency, person, "applicant")
    attended = await create_viewing(
        migrator_engine, agency, listing, person, status="attended", staff_note="Keen"
    )
    cancelled = await create_viewing(
        migrator_engine, agency, listing, person, status="cancelled", staff_note="Moved away"
    )
    someone_else = await create_viewing(
        migrator_engine, agency, listing, await create_user(migrator_engine), staff_note="Other"
    )
    admin = (await bearer_for_role(issuer, idp, migrator_engine, "agency_admin", agency))["headers"]
    r = await client.post(
        f"/api/v1/people/{person}/erase", headers=admin, json={"confirm_name": NAME}
    )
    assert r.status_code == 200, r.text
    rows = await _viewings(migrator_engine, agency, [attended, cancelled, someone_else])
    assert rows[attended] == ("attended", True, None, None, True)
    assert rows[cancelled] == ("cancelled", False, None, None, True)
    assert rows[someone_else] == (
        "requested",
        False,
        "Could I see it on a Saturday?",
        "Other",
        False,
    )
    erase = (await audit_rows(migrator_engine, agency, "person.erase"))[-1]
    assert erase["metadata"]["viewings_erased"] == 2


# ---- Retention ------------------------------------------------------------------------------


async def _ended(
    engine: AsyncEngine, agency: UUID, listing: UUID, user: UUID, status: str, age_days: float
) -> UUID:
    return await create_viewing(
        engine,
        agency,
        listing,
        user,
        status=status,
        ended_at=NOW - timedelta(days=age_days),
        staff_note="Internal",
    )


async def test_retention_blanks_only_viewings_that_ended_before_the_period(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    agency, listing = await _listing(migrator_engine)

    async def person() -> UUID:
        return await create_user(migrator_engine)

    purged = {
        await _ended(migrator_engine, agency, listing, await person(), "attended", DAYS + 1),
        await _ended(migrator_engine, agency, listing, await person(), "no_show", DAYS + 30),
        await _ended(migrator_engine, agency, listing, await person(), "cancelled", DAYS + 0.01),
    }
    kept = {
        await _ended(migrator_engine, agency, listing, await person(), "attended", DAYS),
        await _ended(migrator_engine, agency, listing, await person(), "cancelled", DAYS - 1),
        await create_viewing(migrator_engine, agency, listing, await person()),
        await create_viewing(
            migrator_engine,
            agency,
            listing,
            await person(),
            status="scheduled",
            starts_at=NOW - timedelta(days=400),  # never given an outcome: still open
        ),
    }
    assert await purge_viewings(app_engine, retention_days=DAYS, now=NOW) == len(purged)
    rows = await _viewings(migrator_engine, agency, [*purged, *kept])
    for viewing in purged:
        assert rows[viewing][2:] == (None, None, True), viewing
    for viewing in kept:
        assert rows[viewing][4] is False, viewing
    audited = await audit_rows(migrator_engine, agency, "viewing.purge")
    assert {UUID(a["target_id"]) for a in audited} == purged
    assert all(a["metadata"] == {} and a["actor_user_id"] is None for a in audited)
    assert await purge_viewings(app_engine, retention_days=DAYS, now=NOW) == 0  # idempotent


async def test_a_viewing_keeps_the_applicant_membership_until_it_is_purged(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    agency, listing = await _listing(migrator_engine)
    # Only ever asked for a viewing: removed once that viewing is purged.
    viewer = await create_user(migrator_engine)
    await create_membership(migrator_engine, agency, viewer, "applicant")
    await _ended(migrator_engine, agency, listing, viewer, "attended", DAYS + 1)
    # An old rejected application, and a viewing that ended recently: kept for now.
    recent = await create_user(migrator_engine)
    await create_membership(migrator_engine, agency, recent, "applicant")
    application = await create_application(
        migrator_engine, agency, listing, recent, status="rejected"
    )
    async with migrator_engine.begin() as conn:
        await conn.execute(
            text("UPDATE applications SET decided_at = :t WHERE id = :a"),
            {"t": NOW - timedelta(days=DAYS + 5), "a": application},
        )
    await _ended(migrator_engine, agency, listing, recent, "no_show", 3)
    # An open viewing keeps the membership, however old.
    waiting = await create_user(migrator_engine)
    await create_membership(migrator_engine, agency, waiting, "applicant")
    await create_viewing(migrator_engine, agency, listing, waiting)

    await purge_applications(app_engine, retention_days=DAYS, now=NOW)
    await purge_viewings(app_engine, retention_days=DAYS, now=NOW)
    assert await _applicant_status(migrator_engine, agency, viewer) == "removed"
    assert await _applicant_status(migrator_engine, agency, recent) == "active"
    assert await _applicant_status(migrator_engine, agency, waiting) == "active"
    async with migrator_engine.connect() as conn:
        flag = (
            await conn.execute(
                text(
                    "SELECT removed_by_retention FROM memberships WHERE agency_id = :a "
                    "AND user_id = :u"
                ),
                {"a": agency, "u": viewer},
            )
        ).scalar_one()
    assert flag is True  # so the person may ask again later
```

`frontend/src/test/fixtures.ts` (change):
```diff
diff --git a/frontend/src/test/fixtures.ts b/frontend/src/test/fixtures.ts
index 36fcb40..c230eb5 100644
--- a/frontend/src/test/fixtures.ts
+++ b/frontend/src/test/fixtures.ts
@@ -313,6 +313,7 @@ export function myApplicationOut(overrides: Partial<Schemas["ApplicationOut"]> =
     message: null,
     people: [],
     decision: null,
+    viewing: null,
     tenancy_id: null,
     can_review: false,
     can_decide: false,
@@ -399,6 +400,7 @@ export function applicationFixture(overrides: Partial<Schemas["ApplicationOut"]>
       },
     ],
     decision: null,
+    viewing: null,
     can_review: true,
     can_decide: true,
     can_withdraw: false,
```

- [ ] **Step 2: Run the tests to verify they fail**

Run (from `backend/`): `uv run pytest -q tests/integration/test_viewings_erasure_retention.py tests/integration/test_retention.py tests/integration/test_people_api.py tests/integration/test_marketplace_reports.py`
Expected: FAIL: `ImportError: cannot import name 'purge_viewings'`; the CLI output and erasure metadata assertions miss `viewings_purged` and `viewings_erased`.

- [ ] **Step 3: Add the blocker, the blanking, the viewing purge and the purge output**

`backend/app/cli.py` (change):
```diff
diff --git a/backend/app/cli.py b/backend/app/cli.py
index 0406986..c7b72e9 100644
--- a/backend/app/cli.py
+++ b/backend/app/cli.py
@@ -27,7 +27,7 @@ from app.marketplace.postcodes import PostcodeFileError, import_postcodes
 from app.marketplace.reports import purge_reports
 from app.marketplace.sync import rebuild_marketplace
 from app.people.erasure import RetryRefused, retry_erasure_disable
-from app.people.retention import purge_applications
+from app.people.retention import purge_applications, purge_viewings
 
 
 class SeedRefused(Exception):
@@ -155,11 +155,15 @@ async def _run(
                 purged = await purge_applications(
                     engine, retention_days=settings.application_retention_days
                 )
+                viewings = await purge_viewings(
+                    engine, retention_days=settings.application_retention_days
+                )
                 reports = await purge_reports(engine)
             print(
                 json.dumps(
                     {
                         "purged": purged,
+                        "viewings_purged": viewings,
                         "report_ip_hashes_cleared": reports.ip_hashes_cleared,
                         "reports_deleted": reports.reports_deleted,
                     }
```

`backend/app/people/erasure.py` (change):
```diff
diff --git a/backend/app/people/erasure.py b/backend/app/people/erasure.py
index c36decf..0ca7e94 100644
--- a/backend/app/people/erasure.py
+++ b/backend/app/people/erasure.py
@@ -8,6 +8,8 @@ Confirmation: the exact current name, or the email (case-insensitive) when the n
 - applications they lead, via `blank_application_personal_data` (all statuses, including
   withdrawn): every person row as above, message and pets_detail -> NULL, decision_reason ->
   '' (rejected) or NULL, check notes -> NULL, erased_at set.
+- viewings they requested (all ended: an open one blocks erasure): message and staff_note ->
+  NULL, erased_at set. Status, times and outcome stay, so applications still show the viewing.
 - tenancy invite rows with their email (only drafts have invite rows): invite_full_name and
   invite_email -> ''. The draft then shows "Erased person" and cannot be activated until the
   row is replaced.
@@ -18,7 +20,7 @@ as `person.erase.idp_disable` (denied) for `python -m app.cli retry-erasure-disa
 
 import asyncio
 import logging
-from typing import Literal
+from typing import Any, Literal
 from uuid import UUID
 
 from sqlalchemy import case, func, select, update
@@ -33,6 +35,7 @@ from app.core.db import set_db_scope
 from app.core.errors import BadRequest, Conflict, NotFound
 from app.people import repository as repo
 from app.tenancies.models import TenancyTenant
+from app.viewings.models import Viewing
 
 log = logging.getLogger(__name__)
 
@@ -43,6 +46,7 @@ RETRY_DELAYS_SECONDS: tuple[float, ...] = (0.5, 1.0, 2.0)
 BLOCKER_TEXT = {
     "active_tenancy": "they have an active tenancy",
     "open_application": "they have an open application",
+    "open_viewing": "they have an open viewing",
     "other_agency": "they have access to another agency",
     "staff_member": "they are a member of agency staff",
     "already_erased": "their personal data has already been erased",
@@ -91,6 +95,18 @@ async def blank_application_personal_data(db: AsyncSession, *, application_ids:
     )
 
 
+async def blank_viewing_personal_data(db: AsyncSession, *where: Any) -> list[UUID]:
+    """Blank the requester's message and the internal note of the matching viewings, keeping
+    the date of an earlier blanking. Needs the agency scope. Returns the ids blanked now."""
+    rows = await db.execute(
+        update(Viewing)
+        .where(*where, Viewing.erased_at.is_(None))
+        .values(message=None, staff_note=None, erased_at=func.now(), updated_at=func.now())
+        .returning(Viewing.id)
+    )
+    return [r[0] for r in rows]
+
+
 ConfirmWith = Literal["full_name", "email"]
 
 
@@ -119,6 +135,8 @@ async def erase_blockers(ctx: Ctx, user: repo.UserRecord) -> list[str]:
         blockers.append("active_tenancy")
     if await repo.has_open_application(ctx.db, user.id, user.email):
         blockers.append("open_application")
+    if await repo.has_open_viewing(ctx.db, user.id):
+        blockers.append("open_viewing")
     if await repo.has_other_agency_membership(ctx.db, user.id):
         blockers.append("other_agency")
     if await repo.is_staff_member(ctx.db, ctx.agency_id, user.id):
@@ -188,6 +206,7 @@ async def erase_person(
         .where(ApplicationCheck.application_person_id.in_([r[0] for r in own_rows]))
         .values(note=None)
     )
+    viewings = await blank_viewing_personal_data(ctx.db, Viewing.requester_user_id == user_id)
     invites = (
         await ctx.db.execute(
             update(TenancyTenant)
@@ -229,6 +248,7 @@ async def erase_person(
         target_id=str(user_id),
         metadata={
             "applications_erased": len(led),
+            "viewings_erased": len(viewings),
             "invites_erased": len(invites),
             "memberships_removed": len(removed),
         },
```

`backend/app/people/repository.py` (change):
```diff
diff --git a/backend/app/people/repository.py b/backend/app/people/repository.py
index 3a48107..7633035 100644
--- a/backend/app/people/repository.py
+++ b/backend/app/people/repository.py
@@ -14,6 +14,7 @@ from app.applications.models import OPEN_APPLICATION_STATUSES, Application, Appl
 from app.properties.address import property_address_expr
 from app.properties.models import Property, PropertyLandlord
 from app.tenancies.models import Tenancy, TenancyTenant
+from app.viewings.models import OPEN_VIEWING_STATUSES, Viewing
 
 STAFF_PERMISSION = "people.view"  # held only by agency staff roles
 
@@ -122,6 +123,16 @@ async def has_open_application(db: AsyncSession, user_id: UUID, email: str) -> b
     return bool((await db.execute(stmt)).scalar_one())
 
 
+async def has_open_viewing(db: AsyncSession, user_id: UUID) -> bool:
+    """A requested or booked viewing in the scoped agency (row-level security)."""
+    stmt = select(
+        exists().where(
+            Viewing.requester_user_id == user_id, Viewing.status.in_(OPEN_VIEWING_STATUSES)
+        )
+    )
+    return bool((await db.execute(stmt)).scalar_one())
+
+
 async def has_other_agency_membership(db: AsyncSession, user_id: UUID) -> bool:
     stmt = text("SELECT person_other_agency_membership(:u)")
     return bool((await db.execute(stmt, {"u": user_id})).scalar_one())
```

`backend/app/people/retention.py` (change):
```diff
diff --git a/backend/app/people/retention.py b/backend/app/people/retention.py
index daa8142..f8a7935 100644
--- a/backend/app/people/retention.py
+++ b/backend/app/people/retention.py
@@ -4,6 +4,11 @@ Applications that ended `rejected` or `withdrawn` more than `application_retenti
 (from `decided_at` or `withdrawn_at`) get the same blanking as erasure, application rows only.
 A lead with no remaining (unerased) application in the agency loses their `applicant`
 membership there; users are never deleted. Idempotent: erased applications are skipped.
+
+Viewings (viewings spec 10.3): the same job blanks the message and internal note of viewings
+that ended (`attended`, `no_show`, `cancelled`) more than the same number of days ago (from
+`outcome_at` or `cancelled_at`). An unerased viewing, open or ended, also keeps the requester's
+applicant membership, so a person who only asked for a viewing loses it once that is purged.
 """
 
 import logging
@@ -16,7 +21,8 @@ from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession
 from app.access.service import audit
 from app.applications.models import Application
 from app.core.db import set_db_scope
-from app.people.erasure import blank_application_personal_data
+from app.people.erasure import blank_application_personal_data, blank_viewing_personal_data
+from app.viewings.models import ENDED_VIEWING_STATUSES, Viewing
 
 log = logging.getLogger(__name__)
 
@@ -36,9 +42,11 @@ async def _expired(db: AsyncSession, agency_id: UUID, cutoff: datetime) -> list[
 
 
 async def _remove_applicant_unless_live(db: AsyncSession, agency_id: UUID, user_id: UUID) -> None:
-    """Remove the lead's applicant membership unless they still have an unerased application.
+    """Remove the person's applicant membership unless they still have an unerased application
+    or an unerased viewing (open, or ended and not yet purged).
 
-    Apply upserts this membership row before inserting its application, in one transaction.
+    Apply and a viewing request upsert this membership row before inserting their application
+    or viewing, in one transaction.
     Lock the row first: if an apply holds it we wait for its commit, and the UPDATE (a new
     statement, so a new READ COMMITTED snapshot) then sees its application. The removal and
     the NOT EXISTS check are one statement, so nothing slips in between them. (A lone UPDATE
@@ -60,7 +68,9 @@ async def _remove_applicant_unless_live(db: AsyncSession, agency_id: UUID, user_
             "AND role_id = (SELECT id FROM roles WHERE key = 'applicant') "
             "AND status <> 'removed' "
             "AND NOT EXISTS (SELECT 1 FROM applications WHERE agency_id = :a "
-            "AND lead_user_id = :u AND erased_at IS NULL)"
+            "AND lead_user_id = :u AND erased_at IS NULL) "
+            "AND NOT EXISTS (SELECT 1 FROM viewings WHERE agency_id = :a "
+            "AND requester_user_id = :u AND erased_at IS NULL)"
         ),
         params,
     )
@@ -90,16 +100,73 @@ async def purge_agency(
     return len(expired)
 
 
+async def _expired_viewings(
+    db: AsyncSession, agency_id: UUID, cutoff: datetime
+) -> list[tuple[UUID, UUID]]:
+    ended_at = case((Viewing.status == "cancelled", Viewing.cancelled_at), else_=Viewing.outcome_at)
+    stmt = select(Viewing.id, Viewing.requester_user_id).where(
+        Viewing.agency_id == agency_id,
+        Viewing.status.in_(ENDED_VIEWING_STATUSES),
+        Viewing.erased_at.is_(None),
+        ended_at < cutoff,
+    )
+    return [(r[0], r[1]) for r in await db.execute(stmt)]
+
+
+async def purge_agency_viewings(
+    db: AsyncSession, agency_id: UUID, *, retention_days: int, now: datetime
+) -> int:
+    await set_db_scope(db, agency_id=agency_id)
+    expired = await _expired_viewings(db, agency_id, now - timedelta(days=retention_days))
+    if not expired:
+        return 0
+    await blank_viewing_personal_data(db, Viewing.id.in_([v for v, _ in expired]))
+    for viewing_id, _ in expired:
+        await audit(
+            db,
+            agency_id=agency_id,
+            actor_user_id=None,
+            action="viewing.purge",
+            outcome="allowed",
+            target_type="viewing",
+            target_id=str(viewing_id),
+        )
+    for requester in sorted({r for _, r in expired}):
+        await _remove_applicant_unless_live(db, agency_id, requester)
+    return len(expired)
+
+
+async def _agencies(engine: AsyncEngine) -> list[UUID]:
+    async with AsyncSession(engine) as db:
+        async with db.begin():
+            return list((await db.execute(text("SELECT agencies_for_maintenance()"))).scalars())
+
+
+async def purge_viewings(
+    engine: AsyncEngine, *, retention_days: int, now: datetime | None = None
+) -> int:
+    """One transaction per agency; returns the number of viewings purged."""
+    moment = now or datetime.now(UTC)
+    total = 0
+    for agency_id in await _agencies(engine):
+        async with AsyncSession(engine) as db:
+            async with db.begin():
+                purged = await purge_agency_viewings(
+                    db, agency_id, retention_days=retention_days, now=moment
+                )
+        total += purged
+        if purged:
+            log.info("retention purged %d viewings for agency %s", purged, agency_id)
+    return total
+
+
 async def purge_applications(
     engine: AsyncEngine, *, retention_days: int, now: datetime | None = None
 ) -> int:
     """One transaction per agency; returns the number of applications purged."""
     moment = now or datetime.now(UTC)
-    async with AsyncSession(engine) as db:
-        async with db.begin():
-            agencies = list((await db.execute(text("SELECT agencies_for_maintenance()"))).scalars())
     total = 0
-    for agency_id in agencies:
+    for agency_id in await _agencies(engine):
         async with AsyncSession(engine) as db:
             async with db.begin():
                 purged = await purge_agency(
```

`backend/app/people/schemas.py` (change):
```diff
diff --git a/backend/app/people/schemas.py b/backend/app/people/schemas.py
index 4ecb050..30686ec 100644
--- a/backend/app/people/schemas.py
+++ b/backend/app/people/schemas.py
@@ -9,6 +9,7 @@ from app.properties.schemas import MembershipStatusOut, TenancyStatus
 EraseBlocker = Literal[
     "active_tenancy",
     "open_application",
+    "open_viewing",
     "other_agency",
     "staff_member",
     "already_erased",
```

- [ ] **Step 4: Regenerate the client types (the schema changed)**

Run (from the repository root): `export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH" && (cd backend && uv run python -m app.cli export-openapi --out ../frontend/openapi.json) && (cd frontend && npm run gen:api) && (cd public-site && npm run gen:api) && (cd frontend && npm run typecheck && npm test) && (cd public-site && npm run typecheck)`
Expected: the three generated files change; both type-checks pass; the frontend suite passes (305 tests).

- [ ] **Step 5: Run the tests and the gate**

Run (from `backend/`): `uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest -q tests/integration/test_viewings_erasure_retention.py tests/integration/test_retention.py tests/integration/test_people_api.py tests/integration/test_marketplace_reports.py`
Expected: PASS (49 tests).

Then the whole part (from `backend/`): `uv run pytest --cov=app --cov-report=term-missing --cov-fail-under=85 -q`
Expected: PASS (991 tests), total coverage about 98%. If `tests/integration/test_deps.py::test_rotated_token_is_saved_even_if_the_request_is_cancelled` fails, run it alone once (marketplace overview note 32: timing-based, fails intermittently on the base commit too).

- [ ] **Step 6: Commit**

```bash
git add backend/app/cli.py backend/app/people/erasure.py backend/app/people/repository.py backend/app/people/retention.py backend/app/people/schemas.py backend/tests/integration/test_marketplace_reports.py backend/tests/integration/test_people_api.py backend/tests/integration/test_retention.py backend/tests/integration/test_viewings_erasure_retention.py frontend/openapi.json frontend/src/api/schema.d.ts frontend/src/test/fixtures.ts public-site/src/api/schema.d.ts
git commit -m "feat(viewings): erasure blocker and blanking, retention purge, regenerated API types" \
  --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```

---
