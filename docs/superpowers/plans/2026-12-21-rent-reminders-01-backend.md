# Rent reminders (Sub-project 6b) Implementation Plan - Part 01: Backend

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The schema, the reminder rules, the settings and pause API, rent notifications and the daily reminders, with the client types regenerated at the end.

**Architecture:** Five tasks in order B-1 to B-5. Each starts from the state the previous one left; the blocks are exact diffs against it.

**Tech Stack:** See `2026-12-21-rent-reminders-00-overview.md`.

**Spec:** `docs/superpowers/specs/2026-12-21-rent-and-money-design.md`, part 6b. The overview's Global Constraints, Decisions (D1 to D19) and Shared contracts apply to every task here.

---

### Task B-1: Migration 0020, models and factories

Migration `0020` adds the reminder settings (one row per workspace, made on first save; no row means off with the
default timings), the pause of one tenancy on `rent_accounts` (when, by whom, an optional note of up to 200
characters), and `rent_reminders`, the record of what was sent: one row per charge and kind (`before`, `after`,
`final`, and `alert` for the managing side's in-app alert), unique on `(entry_id, kind)`, insert and select only
for the runtime role, and a guard so only a `charge` can have one. Both new tables are agency-owned with forced
row-level security and composite foreign keys. The notification checks gain the category and target `rent`. The
6a retention purge now also blanks the pause note, so no free text survives a purge.

**Files:**

- Modify: `backend/app/rent/daily.py`
- Modify: `backend/app/rent/models.py`
- Create: `backend/migrations/versions/0020_rent_reminders.py`
- Modify: `backend/tests/factories.py`
- Modify: `backend/tests/integration/test_cases_schema.py`
- Modify: `backend/tests/integration/test_inspections_schema.py`
- Modify: `backend/tests/integration/test_messages_schema.py`
- Modify: `backend/tests/integration/test_rent_job.py`
- Create: `backend/tests/integration/test_rent_reminders_schema.py`

**Interfaces:**

- Consumes: 6a's `rent_accounts`, `rent_entries` (`UNIQUE (agency_id, id)`), `rent_accounts_guard` (a purged account
  never changes, so a purged account cannot be paused), `app.rent.daily._purge_account`.
- Produces: `app.rent.models.RentReminderSettings` (`agency_id`, `enabled`, `before_days`, `after_days`,
  `final_days`, `enabled_on: date | None`, `updated_by`, `updated_at`), `RentReminder` (`id`, `agency_id`,
  `entry_id`, `kind`, `recipients`, `created_at`), `RentAccount.reminders_paused_at`, `.reminders_paused_by`,
  `.reminders_pause_note`; constants `REMINDER_KINDS = ("before", "after", "final")`, `ALERT = "alert"`,
  `DEFAULT_BEFORE_DAYS = 3`, `DEFAULT_AFTER_DAYS = 3`, `DEFAULT_FINAL_DAYS = 14`, `MAX_BEFORE_DAYS = 14`,
  `MAX_REMINDER_AGE_DAYS = 30`, `MAX_PAUSE_NOTE = 200`.
- Produces: `tests.factories.create_reminder_settings(engine, agency_id, updated_by, *, enabled=True, before_days=3,
  after_days=3, final_days=14, enabled_on=None)` (`enabled_on` defaults to 2000-01-01 when enabled, so every charge
  of a test is eligible).

- [ ] **Step 1: Write the failing tests**

Apply in this order.

Diff for `backend/tests/factories.py`:

```diff
diff --git a/backend/tests/factories.py b/backend/tests/factories.py
index b0bdeb5..04bfccc 100644
--- a/backend/tests/factories.py
+++ b/backend/tests/factories.py
@@ -1609,3 +1609,38 @@ async def create_rent_entry(
             )
         ).scalar_one()
     return entry_id
+
+
+# ---- Rent reminders (sub-project 6b) ----
+
+
+async def create_reminder_settings(
+    engine: AsyncEngine,
+    agency_id: UUID,
+    updated_by: UUID,
+    *,
+    enabled: bool = True,
+    before_days: int = 3,
+    after_days: int = 3,
+    final_days: int = 14,
+    enabled_on: date | None = None,
+) -> None:
+    """The workspace's reminder settings; `enabled_on` defaults to long ago so every charge of
+    a test is eligible."""
+    async with engine.begin() as conn:
+        await _scoped(conn, agency_id)
+        await conn.execute(
+            text(
+                "INSERT INTO rent_reminder_settings (agency_id, enabled, before_days, after_days, "
+                "final_days, enabled_on, updated_by) VALUES (:a, :e, :b, :af, :f, :on, :by)"
+            ),
+            {
+                "a": agency_id,
+                "e": enabled,
+                "b": before_days,
+                "af": after_days,
+                "f": final_days,
+                "on": enabled_on or (date(2000, 1, 1) if enabled else None),
+                "by": updated_by,
+            },
+        )
```

New file `backend/tests/integration/test_rent_reminders_schema.py`:

```python
from datetime import date
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.factories import (
    create_agency,
    create_property,
    create_reminder_settings,
    create_rent_account,
    create_rent_entry,
    create_tenancy,
    create_user,
)
from tests.rls_helpers import assert_agency_isolated, assert_write_rejected, forced_rls_tables

pytestmark = pytest.mark.integration
TABLES = ["rent_reminder_settings", "rent_reminders"]
START = date(2027, 1, 1)


async def _exec(engine: AsyncEngine, agency: UUID, sql: str, **params: object) -> None:
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        await conn.execute(text(sql), params)


async def _world(engine: AsyncEngine) -> dict[str, UUID]:
    """An agency with reminders on and a tracked tenancy: one charge with a reminder sent, and
    a payment."""
    agency = await create_agency(engine)
    staff = await create_user(engine)
    tenancy = await create_tenancy(
        engine, agency, await create_property(engine, agency), status="active", start_date=START
    )
    await create_rent_account(engine, agency, tenancy, staff, first_due_on=START)
    charge = await create_rent_entry(
        engine, agency, tenancy, None, kind="charge", effective_on=START
    )
    payment = await create_rent_entry(engine, agency, tenancy, staff)
    await create_reminder_settings(engine, agency, staff)
    await _exec(
        engine,
        agency,
        "INSERT INTO rent_reminders (agency_id, entry_id, kind, recipients) "
        "VALUES (:a, :c, 'before', 1)",
        a=agency,
        c=charge,
    )
    return {
        "agency": agency,
        "staff": staff,
        "tenancy": tenancy,
        "charge": charge,
        "payment": payment,
    }


@pytest.fixture
async def two(migrator_engine: AsyncEngine) -> dict[str, dict[str, UUID]]:
    return {"a": await _world(migrator_engine), "b": await _world(migrator_engine)}


async def test_rls_enabled_and_forced_on_both_tables(app_engine: AsyncEngine) -> None:
    assert await forced_rls_tables(app_engine, TABLES) == set(TABLES)


@pytest.mark.parametrize("table", TABLES)
async def test_rows_visible_only_in_own_agency(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]], table: str
) -> None:
    await assert_agency_isolated(
        app_engine, table, owner=two["a"]["agency"], other=two["b"]["agency"]
    )


async def test_a_reminder_is_recorded_once_per_charge_and_kind(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    insert = (
        "INSERT INTO rent_reminders (agency_id, entry_id, kind, recipients) "
        "VALUES (:a, :e, :k, 1)"
    )
    with pytest.raises(IntegrityError, match="rent_reminders_entry_id_kind_key"):
        await _exec(migrator_engine, a["agency"], insert, a=a["agency"], e=a["charge"], k="before")
    await _exec(migrator_engine, a["agency"], insert, a=a["agency"], e=a["charge"], k="alert")
    with pytest.raises(DBAPIError, match="only a charge gets a rent reminder"):
        await _exec(migrator_engine, a["agency"], insert, a=a["agency"], e=a["payment"], k="after")
    with pytest.raises(IntegrityError, match="rent_reminders_kind_check"):
        await _exec(migrator_engine, a["agency"], insert, a=a["agency"], e=a["charge"], k="later")


async def test_a_reminder_for_another_agencys_charge_is_rejected(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a, b = two["a"], two["b"]
    await assert_write_rejected(  # another agency's id: row-level security
        app_engine,
        scope=a["agency"],
        sql="INSERT INTO rent_reminders (agency_id, entry_id, kind, recipients) "
        "VALUES (:ba, :c, 'after', 1)",
        params={"ba": b["agency"], "c": a["charge"]},
    )
    # Own agency id, other agency's charge: invisible to the guard, and the composite key.
    await assert_write_rejected(
        app_engine,
        scope=a["agency"],
        sql="INSERT INTO rent_reminders (agency_id, entry_id, kind, recipients) "
        "VALUES (:a, :bc, 'after', 1)",
        params={"a": a["agency"], "bc": b["charge"]},
        expect="only a charge gets a rent reminder",
    )


async def test_the_runtime_role_never_changes_or_deletes_a_reminder(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    for sql in (
        "UPDATE rent_reminders SET recipients = 0 WHERE entry_id = :c",
        "DELETE FROM rent_reminders WHERE entry_id = :c",
        "DELETE FROM rent_reminder_settings WHERE agency_id = :a",
    ):
        await assert_write_rejected(
            app_engine,
            scope=a["agency"],
            sql=sql,
            params={"c": a["charge"], "a": a["agency"]},
            expect="permission denied",
        )


@pytest.mark.parametrize(
    ("values", "constraint"),
    [
        ("true, 3, 3, 14, NULL", "rent_reminder_settings_enabled"),
        ("false, 3, 14, 14, NULL", "rent_reminder_settings_order"),
        ("false, 0, 3, 14, NULL", "rent_reminder_settings_before_days_check"),
        ("false, 15, 3, 14, NULL", "rent_reminder_settings_before_days_check"),
        ("false, 3, 3, 31, NULL", "rent_reminder_settings_final_days_check"),
    ],
)
async def test_settings_rules(migrator_engine: AsyncEngine, values: str, constraint: str) -> None:
    agency = await create_agency(migrator_engine)
    staff = await create_user(migrator_engine)
    with pytest.raises(IntegrityError, match=constraint):
        await _exec(
            migrator_engine,
            agency,
            "INSERT INTO rent_reminder_settings (agency_id, enabled, before_days, after_days, "  # noqa: S608
            f"final_days, enabled_on, updated_by) VALUES (:a, {values}, :s)",
            a=agency,
            s=staff,
        )


async def test_a_pause_names_who_paused_and_a_note_needs_a_pause(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    for sql in (
        "UPDATE rent_accounts SET reminders_paused_at = now() WHERE tenancy_id = :t",
        "UPDATE rent_accounts SET reminders_pause_note = 'Plan agreed' WHERE tenancy_id = :t",
        "UPDATE rent_accounts SET reminders_paused_at = now(), reminders_paused_by = :s, "
        "reminders_pause_note = '  ' WHERE tenancy_id = :t",
    ):
        with pytest.raises(IntegrityError, match="rent_accounts_pause"):
            await _exec(app_engine, a["agency"], sql, t=a["tenancy"], s=a["staff"])
    await _exec(
        app_engine,
        a["agency"],
        "UPDATE rent_accounts SET reminders_paused_at = now(), reminders_paused_by = :s, "
        "reminders_pause_note = 'Plan agreed' WHERE tenancy_id = :t",
        t=a["tenancy"],
        s=a["staff"],
    )


async def test_a_purged_account_cannot_be_paused(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    await _exec(
        migrator_engine,
        a["agency"],
        "UPDATE rent_accounts SET purged_at = now() WHERE tenancy_id = :t",
        t=a["tenancy"],
    )
    await assert_write_rejected(
        app_engine,
        scope=a["agency"],
        sql="UPDATE rent_accounts SET reminders_paused_at = now(), reminders_paused_by = :s "
        "WHERE tenancy_id = :t",
        params={"t": a["tenancy"], "s": a["staff"]},
        expect="a purged rent account never changes",
    )


async def test_notifications_take_the_rent_category_and_target(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    await _exec(
        app_engine,
        a["agency"],
        "INSERT INTO notifications (agency_id, recipient_user_id, type, category, target_type, "
        "target_id) VALUES (:a, :u, 'rent.due_soon', 'rent', 'rent', :t)",
        a=a["agency"],
        u=a["staff"],
        t=a["tenancy"],
    )
    async with app_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO notification_preferences (user_id, category, email_enabled) "
                "VALUES (:u, 'rent', false)"
            ),
            {"u": a["staff"]},
        )
```

Diff for `backend/tests/integration/test_rent_job.py`:

```diff
diff --git a/backend/tests/integration/test_rent_job.py b/backend/tests/integration/test_rent_job.py
index cd2d8ff..9c3ae61 100644
--- a/backend/tests/integration/test_rent_job.py
+++ b/backend/tests/integration/test_rent_job.py
@@ -258,6 +258,16 @@ async def test_the_purge_blanks_text_of_expired_accounts_and_keeps_amounts(
         created_at=LONG_AGO,
         reversed_at=LONG_AGO,
     )
+    # Reminders were paused with a note (spec 6b): the purge blanks the note too.
+    await _one(
+        migrator_engine,
+        a,
+        "UPDATE rent_accounts SET reminders_paused_at = :at, reminders_paused_by = :s, "
+        "reminders_pause_note = 'Payment plan agreed' WHERE tenancy_id = :t RETURNING tenancy_id",
+        at=LONG_AGO,
+        s=p["staff"],
+        t=expired,
+    )
     # Same age, but a payment was reversed recently: kept.
     touched = await _tracked(
         migrator_engine, p, status="ended", start=old, first=old, charged_through=old
@@ -297,6 +307,13 @@ async def test_the_purge_blanks_text_of_expired_accounts_and_keeps_amounts(
         a=active,
     )
     assert purged == [(expired,)]
+    assert await _one(
+        migrator_engine,
+        a,
+        "SELECT reminders_pause_note, reminders_paused_at IS NOT NULL FROM rent_accounts "
+        "WHERE tenancy_id = :t",
+        t=expired,
+    ) == [("", True)]
     [audit] = await audit_rows(migrator_engine, a, "rent.purge")
     assert audit["metadata"] == {"accounts_purged": 1, "entries_blanked": 3}
     await run_rent(app_engine, years=2, now=NOW)
```

Diff for `backend/tests/integration/test_cases_schema.py`:

```diff
diff --git a/backend/tests/integration/test_cases_schema.py b/backend/tests/integration/test_cases_schema.py
index b0b4a84..904673f 100644
--- a/backend/tests/integration/test_cases_schema.py
+++ b/backend/tests/integration/test_cases_schema.py
@@ -310,7 +310,7 @@ async def test_composite_foreign_keys_refuse_other_agency_records(
             "evidence_subject",
         ),
         (
-            "UPDATE notifications SET category = 'rent' WHERE recipient_user_id = :u",
+            "UPDATE notifications SET category = 'chores' WHERE recipient_user_id = :u",
             "notifications_category_check",
         ),
         (
```

Diff for `backend/tests/integration/test_inspections_schema.py`:

```diff
diff --git a/backend/tests/integration/test_inspections_schema.py b/backend/tests/integration/test_inspections_schema.py
index 2fa14fc..1ca430b 100644
--- a/backend/tests/integration/test_inspections_schema.py
+++ b/backend/tests/integration/test_inspections_schema.py
@@ -498,7 +498,7 @@ def _insert_update(columns: str, values: str) -> str:
         ),
         (
             "INSERT INTO notifications (agency_id, recipient_user_id, type, category, "
-            "target_type, target_id) VALUES (:a, :u, 'x.y', 'rent', 'inspection', :i)",
+            "target_type, target_id) VALUES (:a, :u, 'x.y', 'chores', 'inspection', :i)",
             "notifications_category_check",
         ),
     ],
```

Diff for `backend/tests/integration/test_messages_schema.py`:

```diff
diff --git a/backend/tests/integration/test_messages_schema.py b/backend/tests/integration/test_messages_schema.py
index 429b62b..1b71e2a 100644
--- a/backend/tests/integration/test_messages_schema.py
+++ b/backend/tests/integration/test_messages_schema.py
@@ -178,7 +178,7 @@ async def test_composite_foreign_keys_refuse_other_agency_records(
             "message_attachments_size_bytes_check",
         ),
         (
-            "UPDATE notifications SET category = 'rent' WHERE id = :n",
+            "UPDATE notifications SET category = 'chores' WHERE id = :n",
             "notifications_category_check",
         ),
         (
@@ -187,7 +187,7 @@ async def test_composite_foreign_keys_refuse_other_agency_records(
         ),
         (
             "INSERT INTO notification_preferences (user_id, category, email_enabled) "
-            "VALUES (:u, 'rent', false)",
+            "VALUES (:u, 'chores', false)",
             "notification_preferences_category_check",
         ),
     ],
```

- [ ] **Step 2: Run them and see them fail**

```bash
cd backend
uv run pytest -q tests/integration/test_rent_reminders_schema.py tests/integration/test_rent_job.py tests/integration/test_cases_schema.py tests/integration/test_inspections_schema.py tests/integration/test_messages_schema.py
```

Expected: `7 failed, 230 passed, 8 errors` (the schema tests fail with `column "reminders_paused_at" of relation "rent_accounts" does not exist` or `relation "rent_reminders" does not exist`; the purge test fails on the pause columns). The three older schema tests only change their example of an unknown category from `rent` (which becomes valid) to `chores`, so they pass before and after.

- [ ] **Step 3: Implement**

Apply in this order.

New file `backend/migrations/versions/0020_rent_reminders.py`:

```python
"""rent reminders (sub-project 6b): the reminder settings of each workspace, the pause of one
tenancy on its rent account, the record of every reminder sent (one per charge and kind), and
the notification category and target `rent`

The downgrade is for development only: it deletes the reminder settings and records and every
rent notification.

Revision ID: 0020
Revises: 0019
"""

from alembic import op

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None

AGENCY = "nullif(current_setting('app.agency_id', true), '')::uuid"
# Agency-owned tables (Foundation rules): row-level security enabled and forced.
AGENCY_TABLES = ("rent_reminder_settings", "rent_reminders")
OLD_CATEGORIES = "'agreements', 'messages', 'issues', 'complaints', 'inspections'"
NEW_CATEGORIES = "'agreements', 'messages', 'issues', 'complaints', 'inspections', 'rent'"
OLD_TARGETS = (
    "'agreement', 'conversation', 'issue', 'complaint', 'inspection', 'inspection_summary'"
)
NEW_TARGETS = (
    "'agreement', 'conversation', 'issue', 'complaint', 'inspection', 'inspection_summary', "
    "'rent'"
)


def _check(table: str, column: str, values: str) -> list[str]:
    return [
        f"ALTER TABLE {table} DROP CONSTRAINT {table}_{column}_check",
        f"ALTER TABLE {table} ADD CONSTRAINT {table}_{column}_check CHECK ({column} IN ({values}))",
    ]


UPGRADE = [
    # --- Settings (spec 5): one row per workspace, made the first time they are saved; no row
    # means reminders are off with the default timings. `enabled_on` is the London date they
    # were last turned on: charges due before it never get a reminder (no flood on first run).
    """
    CREATE TABLE rent_reminder_settings (
      agency_id uuid PRIMARY KEY REFERENCES agencies (id),
      enabled boolean NOT NULL DEFAULT false,
      before_days smallint NOT NULL DEFAULT 3 CHECK (before_days BETWEEN 1 AND 14),
      after_days smallint NOT NULL DEFAULT 3 CHECK (after_days BETWEEN 1 AND 29),
      final_days smallint NOT NULL DEFAULT 14 CHECK (final_days BETWEEN 2 AND 30),
      enabled_on date,
      updated_by uuid NOT NULL REFERENCES users (id),
      updated_at timestamptz NOT NULL DEFAULT now(),
      CONSTRAINT rent_reminder_settings_order CHECK (final_days > after_days),
      CONSTRAINT rent_reminder_settings_enabled CHECK (NOT enabled OR enabled_on IS NOT NULL)
    )
    """,
    # --- The pause of one tenancy (spec 5), with an optional note the purge blanks ------------
    "ALTER TABLE rent_accounts ADD COLUMN reminders_paused_at timestamptz",
    "ALTER TABLE rent_accounts ADD COLUMN reminders_paused_by uuid REFERENCES users (id)",
    """
    ALTER TABLE rent_accounts ADD COLUMN reminders_pause_note text NOT NULL DEFAULT ''
      CHECK (char_length(reminders_pause_note) <= 200)
    """,
    """
    ALTER TABLE rent_accounts ADD CONSTRAINT rent_accounts_pause CHECK (
      (reminders_paused_at IS NULL) = (reminders_paused_by IS NULL)
      AND (reminders_paused_at IS NOT NULL OR reminders_pause_note = '')
      AND (reminders_pause_note = '' OR reminders_pause_note ~ '[^[:space:]]')
    )
    """,
    # --- What was sent (spec 5): each charge gets each reminder at most once. `alert` is the
    # managing side's one in-app arrears alert per charge. Never updated, never deleted.
    """
    CREATE TABLE rent_reminders (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL REFERENCES agencies (id),
      entry_id uuid NOT NULL,
      kind text NOT NULL CHECK (kind IN ('before', 'after', 'final', 'alert')),
      recipients smallint NOT NULL CHECK (recipients >= 0),
      created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (entry_id, kind),
      FOREIGN KEY (agency_id, entry_id) REFERENCES rent_entries (agency_id, id)
    )
    """,
    # Only charges get reminders (never an opening balance or an extra charge).
    """
    CREATE FUNCTION rent_reminders_guard() RETURNS trigger LANGUAGE plpgsql AS $fn$
    BEGIN
      IF NOT EXISTS (
           SELECT 1 FROM rent_entries e WHERE e.id = NEW.entry_id AND e.kind = 'charge') THEN
        RAISE EXCEPTION 'only a charge gets a rent reminder' USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER rent_reminders_guard BEFORE INSERT ON rent_reminders
      FOR EACH ROW EXECUTE FUNCTION rent_reminders_guard()
    """,
    *_check("notifications", "category", NEW_CATEGORIES),
    *_check("notifications", "target_type", NEW_TARGETS),
    *_check("notification_preferences", "category", NEW_CATEGORIES),
    # --- Security -------------------------------------------------------------------------------
    *(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY" for t in AGENCY_TABLES),
    *(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY" for t in AGENCY_TABLES),
    *(
        f"""
        CREATE POLICY agency_isolation ON {t}
          USING (agency_id = {AGENCY}) WITH CHECK (agency_id = {AGENCY})
        """
        for t in AGENCY_TABLES
    ),
    "GRANT SELECT, INSERT ON rent_reminder_settings TO app_user",
    """
    GRANT UPDATE (enabled, before_days, after_days, final_days, enabled_on, updated_by,
                  updated_at)
      ON rent_reminder_settings TO app_user
    """,
    """
    GRANT UPDATE (reminders_paused_at, reminders_paused_by, reminders_pause_note)
      ON rent_accounts TO app_user
    """,
    "GRANT SELECT, INSERT ON rent_reminders TO app_user",
]

# Rows using the new values cannot satisfy the 0019 checks, so they are deleted first (row-level
# security is lifted for that step, as 0018 did: the owner is not a superuser).
DOWNGRADE = [
    "ALTER TABLE notifications NO FORCE ROW LEVEL SECURITY",
    "DELETE FROM notifications WHERE category = 'rent' OR target_type = 'rent'",
    "ALTER TABLE notifications FORCE ROW LEVEL SECURITY",
    "DELETE FROM notification_preferences WHERE category = 'rent'",
    *_check("notification_preferences", "category", OLD_CATEGORIES),
    *_check("notifications", "target_type", OLD_TARGETS),
    *_check("notifications", "category", OLD_CATEGORIES),
    "REVOKE UPDATE (reminders_paused_at, reminders_paused_by, reminders_pause_note) "
    "ON rent_accounts FROM app_user",
    *(f"REVOKE ALL ON {t} FROM app_user" for t in AGENCY_TABLES),
    "DROP TABLE rent_reminders",
    "DROP FUNCTION rent_reminders_guard()",
    "ALTER TABLE rent_accounts DROP CONSTRAINT rent_accounts_pause",
    "ALTER TABLE rent_accounts DROP COLUMN reminders_pause_note",
    "ALTER TABLE rent_accounts DROP COLUMN reminders_paused_by",
    "ALTER TABLE rent_accounts DROP COLUMN reminders_paused_at",
    "DROP TABLE rent_reminder_settings",
]


def upgrade() -> None:
    # One statement per call: asyncpg cannot run multiple commands in one execute.
    for stmt in UPGRADE:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in DOWNGRADE:
        op.execute(stmt)
```

Diff for `backend/app/rent/models.py`:

```diff
diff --git a/backend/app/rent/models.py b/backend/app/rent/models.py
index 71b10a0..130fbf6 100644
--- a/backend/app/rent/models.py
+++ b/backend/app/rent/models.py
@@ -3,11 +3,13 @@ from datetime import date, datetime
 
 from sqlalchemy import (
     BigInteger,
+    Boolean,
     Date,
     DateTime,
     ForeignKey,
     ForeignKeyConstraint,
     Integer,
+    SmallInteger,
     Text,
     func,
 )
@@ -30,6 +32,15 @@ MAX_REFERENCE = 100
 MAX_NOTE = 500
 CHARGE_HORIZON_DAYS = 35  # charges are created this many days ahead
 SETUP_AHEAD_DAYS = 366  # the first due date may be at most this far ahead
+# Spec 6b, section 5: reminder kinds, the default timings and their limits.
+REMINDER_KINDS = ("before", "after", "final")
+ALERT = "alert"  # the managing side's one in-app arrears alert per charge
+DEFAULT_BEFORE_DAYS = 3
+DEFAULT_AFTER_DAYS = 3
+DEFAULT_FINAL_DAYS = 14
+MAX_BEFORE_DAYS = 14
+MAX_REMINDER_AGE_DAYS = 30  # nothing for a charge more than 30 days old
+MAX_PAUSE_NOTE = 200
 
 
 class RentAccount(Base):
@@ -50,6 +61,12 @@ class RentAccount(Base):
     created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
     updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
     purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
+    # Spec 6b: reminders for this tenancy are paused, with an optional note (managing side only).
+    reminders_paused_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
+    reminders_paused_by: Mapped[uuid.UUID | None] = mapped_column(
+        UUID(as_uuid=True), ForeignKey("users.id")
+    )
+    reminders_pause_note: Mapped[str] = mapped_column(Text, server_default="")
 
 
 class RentEntry(Base):
@@ -82,3 +99,39 @@ class RentEntry(Base):
     )
     reversal_reason: Mapped[str] = mapped_column(Text, server_default="")
     purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
+
+
+class RentReminderSettings(Base):
+    """Reminder settings of one workspace (spec 6b). No row: off, with the default timings."""
+
+    __tablename__ = "rent_reminder_settings"
+    agency_id: Mapped[uuid.UUID] = mapped_column(
+        UUID(as_uuid=True), ForeignKey("agencies.id"), primary_key=True
+    )
+    enabled: Mapped[bool] = mapped_column(Boolean, server_default="false")
+    before_days: Mapped[int] = mapped_column(SmallInteger, server_default=str(DEFAULT_BEFORE_DAYS))
+    after_days: Mapped[int] = mapped_column(SmallInteger, server_default=str(DEFAULT_AFTER_DAYS))
+    final_days: Mapped[int] = mapped_column(SmallInteger, server_default=str(DEFAULT_FINAL_DAYS))
+    # The London date reminders were last turned on: charges due before it get none.
+    enabled_on: Mapped[date | None] = mapped_column(Date)
+    updated_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
+    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
+
+
+class RentReminder(Base):
+    """One reminder (or the managing side's alert) for one charge: at most one per kind."""
+
+    __tablename__ = "rent_reminders"
+    __table_args__ = (
+        ForeignKeyConstraint(
+            ["agency_id", "entry_id"], ["rent_entries.agency_id", "rent_entries.id"]
+        ),
+    )
+    id: Mapped[uuid.UUID] = mapped_column(
+        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
+    )
+    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("agencies.id"))
+    entry_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
+    kind: Mapped[str] = mapped_column(Text)
+    recipients: Mapped[int] = mapped_column(SmallInteger)
+    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
```

Diff for `backend/app/rent/daily.py`:

```diff
diff --git a/backend/app/rent/daily.py b/backend/app/rent/daily.py
index d0ea9a1..222e26a 100644
--- a/backend/app/rent/daily.py
+++ b/backend/app/rent/daily.py
@@ -9,7 +9,8 @@ transaction per agency:
 2. Retention: rent records are kept until `rent_retention_years` after the later of the
    tenancy's end and the last entry (recorded or reversed). A purge locks the rent account,
    re-checks the rule, blanks every entry's reference, note and reversal reason, and keeps
-   the rows, amounts and dates. Purged accounts are read-only.
+   the rows, amounts and dates, and the note of a reminder pause (6b). Purged accounts are
+   read-only.
 
 Idempotent. Audit rows hold counts only."""
 
@@ -146,7 +147,7 @@ async def _purge_account(db: AsyncSession, tenancy_id: UUID, cutoff: datetime) -
     await db.execute(
         update(RentAccount)
         .where(RentAccount.tenancy_id == tenancy_id)
-        .values(purged_at=func.now(), updated_at=func.now())
+        .values(purged_at=func.now(), updated_at=func.now(), reminders_pause_note="")
     )
     return len(blanked.all())
 
```

- [ ] **Step 4: Run the gate**

```bash
cd backend
uv run ruff check . && uv run ruff format --check . && uv run mypy app
uv run pytest -q --deselect tests/integration/test_deps.py::test_rotated_token_is_saved_even_if_the_request_is_cancelled
```

Expected: all checks pass; the whole suite passes.

- [ ] **Step 5: Commit**

```bash
git add backend/app/rent/daily.py backend/app/rent/models.py backend/migrations/versions/0020_rent_reminders.py backend/tests/factories.py backend/tests/integration/test_cases_schema.py backend/tests/integration/test_inspections_schema.py backend/tests/integration/test_messages_schema.py backend/tests/integration/test_rent_job.py backend/tests/integration/test_rent_reminders_schema.py
git commit -m "feat(rent): migration 0020 for reminder settings, pauses and sent reminders" \
  --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

### Task B-2: Reminder timing and coverage rules

Pure rules, no database. A charge's stage on a London date: `before` from `before_days` before the due date up to
the day before it, `after` from `after_days` after it, `final` from `final_days` after it, and nothing once it is
more than 30 days old or on the due date itself. Only the latest stage that applies is sent, never a stage at or
before one already sent (so missed runs and lengthened timings never send an earlier reminder late). Charges due
before tracking was set up or before reminders were turned on are not eligible. A charge is still owed while the
6a allocation (oldest first, credits and an opening credit included, reversed entries ignored) leaves part of it
outstanding.

**Files:**

- Create: `backend/app/rent/reminders.py`
- Create: `backend/tests/unit/test_rent_reminders.py`

**Interfaces:**

- Consumes: `app.rent.ledger.LedgerEntry`, `allocate(entries, today)`; B-1's constants.
- Produces: `app.rent.reminders.Stage = Literal["before", "after", "final"]`, `Timings(before_days: int,
  after_days: int, final_days: int)`, `DEFAULT_TIMINGS`, `stage_for(due_on: date, today: date, timings: Timings) ->
  Stage | None`, `reminder_to_send(due_on, today, timings, *, sent: Collection[str]) -> Stage | None`,
  `eligible(due_on: date, *, tracked_from: date, reminders_from: date) -> bool`,
  `still_owed(entries: Iterable[LedgerEntry], entry_id: UUID, today: date) -> bool`.

- [ ] **Step 1: Write the failing tests**

Apply in this order.

New file `backend/tests/unit/test_rent_reminders.py`:

```python
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest

from app.rent.ledger import LedgerEntry
from app.rent.reminders import (
    DEFAULT_TIMINGS,
    Timings,
    eligible,
    reminder_to_send,
    stage_for,
    still_owed,
)

DUE = date(2027, 3, 10)
T0 = datetime(2027, 1, 1, 9, tzinfo=UTC)


def day(offset: int) -> date:
    """`offset` days after the due date (negative: before it)."""
    return DUE + timedelta(days=offset)


@pytest.mark.parametrize(
    ("offset", "stage"),
    [
        (-4, None),  # too early
        (-3, "before"),  # 3 days before
        (-1, "before"),  # a missed run: still inside the window
        (0, None),  # due today: nothing
        (2, None),
        (3, "after"),  # 3 days after
        (13, "after"),
        (14, "final"),  # 14 days after
        (30, "final"),
        (31, None),  # more than 30 days old: nothing ever again
    ],
)
def test_the_stage_follows_the_default_timings(offset: int, stage: str | None) -> None:
    assert DEFAULT_TIMINGS == Timings(before_days=3, after_days=3, final_days=14)
    assert stage_for(DUE, day(offset), DEFAULT_TIMINGS) == stage


def test_the_stage_follows_a_workspaces_own_timings() -> None:
    timings = Timings(before_days=7, after_days=1, final_days=30)
    assert stage_for(DUE, day(-7), timings) == "before"
    assert stage_for(DUE, day(1), timings) == "after"
    assert stage_for(DUE, day(29), timings) == "after"
    assert stage_for(DUE, day(30), timings) == "final"


def test_only_the_latest_applicable_reminder_goes_and_never_an_earlier_one_later() -> None:
    # The job missed every run between 3 and 14 days after: only the final reminder goes.
    assert reminder_to_send(DUE, day(20), DEFAULT_TIMINGS, sent=set()) == "final"
    assert reminder_to_send(DUE, day(5), DEFAULT_TIMINGS, sent={"before"}) == "after"
    # Each kind at most once.
    assert reminder_to_send(DUE, day(5), DEFAULT_TIMINGS, sent={"after"}) is None
    assert reminder_to_send(DUE, day(-2), DEFAULT_TIMINGS, sent={"before"}) is None
    # A later stage already went (for example the timings were made longer since): never an
    # earlier one after it.
    assert reminder_to_send(DUE, day(5), DEFAULT_TIMINGS, sent={"final"}) is None
    # The managing side's alert does not count as a reminder to the tenants.
    assert reminder_to_send(DUE, day(5), DEFAULT_TIMINGS, sent={"alert"}) == "after"


def test_charges_due_before_tracking_or_before_reminders_were_turned_on_get_none() -> None:
    assert eligible(DUE, tracked_from=DUE, reminders_from=DUE) is True
    assert eligible(DUE, tracked_from=day(1), reminders_from=DUE) is False
    assert eligible(DUE, tracked_from=DUE, reminders_from=day(1)) is False


def _entry(kind: str, pence: int, on: date, *, reversed_: bool = False) -> LedgerEntry:
    return LedgerEntry(uuid4(), kind, pence, on, T0, reversed_)


def test_a_charge_is_still_owed_only_while_it_is_not_fully_covered() -> None:
    feb = _entry("charge", 100_00, day(-28))
    mar = _entry("charge", 100_00, DUE)
    part = _entry("payment", 150_00, day(-20))
    assert still_owed([feb, mar, part], feb.id, day(5)) is False  # oldest first
    assert still_owed([feb, mar, part], mar.id, day(5)) is True  # 50 left
    rest = _entry("payment", 50_00, day(4))
    assert still_owed([feb, mar, part, rest], mar.id, day(5)) is False
    # Covered by a credit or an opening amount paid ahead too.
    ahead = _entry("opening_credit", 100_00, day(-40))
    assert still_owed([ahead, mar], mar.id, day(-3)) is False


def test_a_reversed_or_unknown_charge_is_not_owed() -> None:
    mar = _entry("charge", 100_00, DUE, reversed_=True)
    assert still_owed([mar], mar.id, day(5)) is False
    assert still_owed([], uuid4(), day(5)) is False
    # A reversed payment no longer covers the charge.
    live = _entry("charge", 100_00, DUE)
    bounced = _entry("payment", 100_00, day(-1), reversed_=True)
    assert still_owed([live, bounced], live.id, day(5)) is True
```

- [ ] **Step 2: Run them and see them fail**

```bash
cd backend
uv run pytest -q tests/unit/test_rent_reminders.py
```

Expected: collection error `ModuleNotFoundError: No module named 'app.rent.reminders'`.

- [ ] **Step 3: Implement**

Apply in this order.

New file `backend/app/rent/reminders.py`:

```python
"""Which rent reminder a charge gets today (spec 6b, section 5), as pure rules.

Before the due date, after it, and a final one: by default 3 days before, 3 days after and
14 days after. After a missed run only the latest applicable reminder goes, never an earlier
one after a later one, and nothing for a charge more than 30 days old. Charges due before
tracking was set up, or before reminders were turned on, never get one. A reminder goes only
while the charge is not fully covered, worked out oldest first as the ledger does."""

from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import date
from typing import Literal
from uuid import UUID

from app.rent.ledger import LedgerEntry, allocate
from app.rent.models import (
    DEFAULT_AFTER_DAYS,
    DEFAULT_BEFORE_DAYS,
    DEFAULT_FINAL_DAYS,
    MAX_REMINDER_AGE_DAYS,
    REMINDER_KINDS,
)

Stage = Literal["before", "after", "final"]


@dataclass(frozen=True)
class Timings:
    before_days: int
    after_days: int
    final_days: int


DEFAULT_TIMINGS = Timings(DEFAULT_BEFORE_DAYS, DEFAULT_AFTER_DAYS, DEFAULT_FINAL_DAYS)


def stage_for(due_on: date, today: date, timings: Timings) -> Stage | None:
    """The latest reminder that applies today to a charge due on `due_on`, if any."""
    age = (today - due_on).days
    if age > MAX_REMINDER_AGE_DAYS:
        return None
    if age >= timings.final_days:
        return "final"
    if age >= timings.after_days:
        return "after"
    if -timings.before_days <= age < 0:
        return "before"
    return None


def reminder_to_send(
    due_on: date, today: date, timings: Timings, *, sent: Collection[str]
) -> Stage | None:
    """The stage to send now: None when nothing applies, or when that stage or a later one was
    already sent (each at most once, never an earlier one after a later one)."""
    stage = stage_for(due_on, today, timings)
    if stage is None:
        return None
    rank = REMINDER_KINDS.index(stage)
    if any(REMINDER_KINDS.index(s) >= rank for s in sent if s in REMINDER_KINDS):
        return None
    return stage


def eligible(due_on: date, *, tracked_from: date, reminders_from: date) -> bool:
    """Charges due before tracking was set up, or before reminders were turned on, get none."""
    return due_on >= tracked_from and due_on >= reminders_from


def still_owed(entries: Iterable[LedgerEntry], entry_id: UUID, today: date) -> bool:
    """Whether the charge is live and not fully covered by payments and credits."""
    state = allocate(entries, today).get(entry_id)
    return state is not None and state.outstanding_pence > 0
```

- [ ] **Step 4: Run the gate**

```bash
cd backend
uv run ruff check . && uv run ruff format --check . && uv run mypy app
uv run pytest -q --deselect tests/integration/test_deps.py::test_rotated_token_is_saved_even_if_the_request_is_cancelled
```

Expected: all checks pass; the whole suite passes.

- [ ] **Step 5: Commit**

```bash
git add backend/app/rent/reminders.py backend/tests/unit/test_rent_reminders.py
git commit -m "feat(rent): reminder timing and coverage rules" \
  --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

### Task B-3: Reminder settings and a pause per tenancy (API, with the isolation matrix)

`GET` and `PUT /api/v1/rent/reminder-settings` (`rent.manage`) read and save the active workspace's settings:
the row is made once and locked, so two saves queue; saving the same values changes nothing and is not audited;
turning reminders on from off sets `enabled_on` to today in London (turning them off keeps it). `PUT
/api/v1/tenancies/{tenancy_id}/rent/reminders` (`rent.manage`) pauses (with an optional note) or resumes one
tracked tenancy, under the 6a locks (property share, tenancy share, account update); refused with 409 "Set up rent
tracking first" or the purge message. `RentAccountOut` gains `reminders_paused`, `reminders_pause_note` (both
`null` for anyone without `rent.manage`) and `can_pause`. Audit: `rent.reminder_settings` with the four values,
`rent.reminders_pause` and `rent.reminders_resume` with no metadata (the note never goes into audit). The settings
routes have no record id and join `AGENCY_SCOPED_EXEMPT`; the pause route joins `RECORD_ENDPOINTS`, and the
snapshot covers the pause columns.

**Files:**

- Create: `backend/app/rent/reminder_settings.py`
- Modify: `backend/app/rent/repository.py`
- Modify: `backend/app/rent/router.py`
- Modify: `backend/app/rent/schemas.py`
- Modify: `backend/app/rent/service.py`
- Create: `backend/tests/integration/test_rent_reminders_api.py`
- Modify: `backend/tests/isolation/test_isolation_matrix.py`

**Interfaces:**

- Consumes: B-1; `app.rent.service._lock`, `_tracked`, `_no_control_characters`, `PURGED`, `TENANCY`;
  `app.access.resources.require_resource`; `app.access.service.audit`; `app.viewings.rules.invalid`, `london_today`.
- Produces: `app.rent.repository.AccountRow` gains `reminders_paused: bool` and `reminders_pause_note: str` (last
  two fields; `get_account` selects them); `app.rent.reminder_settings.get_settings(ctx) -> ReminderSettingsOut`,
  `save_settings(ctx, body) -> ReminderSettingsOut`, `set_pause(ctx, tenancy_id, body) -> None`; schemas
  `ReminderSettingsIn`, `ReminderSettingsOut` (`enabled`, `before_days`, `after_days`, `final_days`, `enabled_on`),
  `ReminderPauseIn` (`paused`, `note`); the three routes (F-1 and F-2 read them from the types regenerated in B-5).

- [ ] **Step 1: Write the failing tests**

Apply in this order.

New file `backend/tests/integration/test_rent_reminders_api.py`:

```python
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from app.viewings.rules import london_today
from tests.auth_helpers import bearer_for_role
from tests.factories import audit_rows
from tests.fakes import FakeIdentityProvider
from tests.integration.test_conversations_api import _exec, _world
from tests.integration.test_rent_api import _rent, set_up
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
SETTINGS = "/api/v1/rent/reminder-settings"
DEFAULTS = {"enabled": False, "before_days": 3, "after_days": 3, "final_days": 14}


async def _settings(client: AsyncClient, headers: dict[str, str]) -> dict[str, Any]:
    r = await client.get(SETTINGS, headers=headers)
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()
    return out


async def _save(client: AsyncClient, headers: dict[str, str], **body: Any) -> dict[str, Any]:
    r = await client.put(SETTINGS, headers=headers, json=DEFAULTS | body)
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()
    return out


async def test_reminders_are_off_until_the_managing_side_turns_them_on(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    assert await _settings(client, w["staff"]) == DEFAULTS | {"enabled_on": None}

    on = await _save(client, w["staff"], enabled=True, before_days=5, final_days=21)
    today = london_today().isoformat()
    assert on == {
        "enabled": True,
        "before_days": 5,
        "after_days": 3,
        "final_days": 21,
        "enabled_on": today,
    }
    assert await _settings(client, w["staff"]) == on
    # Saving the same values changes nothing and is not audited again.
    assert await _save(client, w["staff"], enabled=True, before_days=5, final_days=21) == on
    [row] = await audit_rows(migrator_engine, w["agency"], "rent.reminder_settings")
    assert row["target_type"] == "agency" and row["target_id"] == str(w["agency"])
    assert row["metadata"] == {"enabled": True, "before_days": 5, "after_days": 3, "final_days": 21}

    # Turned off: the date they were last turned on stays (turned on again, it moves).
    off = await _save(client, w["staff"], enabled=False, before_days=5, final_days=21)
    assert off["enabled"] is False and off["enabled_on"] == today
    assert len(await audit_rows(migrator_engine, w["agency"], "rent.reminder_settings")) == 2

    # Another workspace keeps its own settings.
    other = await bearer_for_role(issuer, idp, migrator_engine, "agency_staff")
    assert await _settings(client, other["headers"]) == DEFAULTS | {"enabled_on": None}


async def test_turning_reminders_on_again_moves_the_date_they_count_from(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    await _save(client, w["staff"], enabled=True)
    await _exec(
        migrator_engine,
        w["agency"],
        "UPDATE rent_reminder_settings SET enabled = false, enabled_on = DATE '2026-01-05' "
        "WHERE agency_id = :a",
        a=w["agency"],
    )
    again = await _save(client, w["staff"], enabled=True)
    assert again["enabled_on"] == london_today().isoformat()


@pytest.mark.parametrize(
    ("body", "field", "message"),
    [
        ({"before_days": 0}, "before_days", "Choose between 1 and 14 days"),
        ({"before_days": 15}, "before_days", "Choose between 1 and 14 days"),
        ({"before_days": None}, "before_days", "Choose between 1 and 14 days"),
        ({"after_days": 0}, "after_days", "Choose between 1 and 29 days"),
        ({"after_days": 30, "final_days": 30}, "after_days", "Choose between 1 and 29 days"),
        ({"final_days": 31}, "final_days", "Choose between 2 and 30 days"),
        (
            {"after_days": 10, "final_days": 10},
            "final_days",
            "The last reminder must come later than the first one after the due date",
        ),
    ],
)
async def test_settings_are_checked(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    body: dict[str, Any],
    field: str,
    message: str,
) -> None:
    staff = await bearer_for_role(issuer, idp, migrator_engine, "agency_staff")
    r = await client.put(SETTINGS, headers=staff["headers"], json=DEFAULTS | body)
    assert r.status_code == 422, r.text
    [error] = r.json()["errors"]
    assert (error["loc"][-1], error["msg"]) == (field, message)
    assert await _settings(client, staff["headers"]) == DEFAULTS | {"enabled_on": None}


async def test_only_the_managing_side_reads_or_changes_the_settings(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    for headers in (w["tenant_h"], w["landlord_h"]):
        assert (await client.get(SETTINGS, headers=headers)).status_code == 403
        r = await client.put(SETTINGS, headers=headers, json=DEFAULTS | {"enabled": True})
        assert r.status_code == 403
    owner = await bearer_for_role(issuer, idp, migrator_engine, "owner_landlord")
    assert (await _save(client, owner["headers"], enabled=True))["enabled"] is True


async def test_the_managing_side_pauses_and_resumes_one_tenancy(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    url = f"/api/v1/tenancies/{w['tenancy']}/rent/reminders"
    r = await client.put(url, headers=w["staff"], json={"paused": True})
    assert r.status_code == 409 and r.json()["detail"] == "Set up rent tracking first"

    tracked = await set_up(client, w["tenancy"], w["staff"])
    assert (tracked["reminders_paused"], tracked["reminders_pause_note"]) == (False, "")
    assert tracked["can_pause"] is True

    r = await client.put(
        url, headers=w["staff"], json={"paused": True, "note": "  Payment plan agreed  "}
    )
    assert r.status_code == 200, r.text
    out = r.json()
    assert (out["reminders_paused"], out["reminders_pause_note"]) == (True, "Payment plan agreed")
    # Tenants and landlords see neither the pause nor its note.
    for headers in (w["tenant_h"], w["landlord_h"]):
        seen = await _rent(client, w["tenancy"], headers)
        assert (seen["reminders_paused"], seen["reminders_pause_note"]) == (None, None)
        assert seen["can_pause"] is False
        assert (await client.put(url, headers=headers, json={"paused": False})).status_code == 403

    # Pausing again with the same note changes nothing.
    again = await client.put(
        url, headers=w["staff"], json={"paused": True, "note": "Payment plan agreed"}
    )
    assert again.json() == out
    resumed = (await client.put(url, headers=w["staff"], json={"paused": False})).json()
    assert (resumed["reminders_paused"], resumed["reminders_pause_note"]) == (False, "")

    audits = await audit_rows(migrator_engine, w["agency"])
    pauses = [a for a in audits if a["action"].startswith("rent.reminders_")]
    assert [(a["action"], a["target_id"], a["metadata"]) for a in pauses] == [
        ("rent.reminders_pause", str(w["tenancy"]), {}),
        ("rent.reminders_resume", str(w["tenancy"]), {}),
    ]


@pytest.mark.parametrize(
    ("note", "message"),
    [("x" * 201, "Enter up to 200 characters"), ("Plan\x00", "Remove any control characters")],
)
async def test_a_pause_note_is_checked(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    note: str,
    message: str,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    await set_up(client, w["tenancy"], w["staff"])
    r = await client.put(
        f"/api/v1/tenancies/{w['tenancy']}/rent/reminders",
        headers=w["staff"],
        json={"paused": True, "note": note},
    )
    assert r.status_code == 422, r.text
    [error] = r.json()["errors"]
    assert (error["loc"][-1], error["msg"]) == ("note", message)


async def test_a_purged_rent_record_cannot_be_paused(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    await set_up(client, w["tenancy"], w["staff"])
    await _exec(
        migrator_engine,
        w["agency"],
        "UPDATE rent_accounts SET purged_at = now() WHERE tenancy_id = :t",
        t=w["tenancy"],
    )
    r = await client.put(
        f"/api/v1/tenancies/{w['tenancy']}/rent/reminders",
        headers=w["staff"],
        json={"paused": True},
    )
    assert r.status_code == 409
    assert r.json()["detail"] == "This rent record was removed under the retention policy"
    assert (await _rent(client, w["tenancy"], w["staff"]))["can_pause"] is False
```

Diff for `backend/tests/isolation/test_isolation_matrix.py`:

```diff
diff --git a/backend/tests/isolation/test_isolation_matrix.py b/backend/tests/isolation/test_isolation_matrix.py
index bb32c8c..0d08bcb 100644
--- a/backend/tests/isolation/test_isolation_matrix.py
+++ b/backend/tests/isolation/test_isolation_matrix.py
@@ -797,6 +797,12 @@ RECORD_ENDPOINTS: list[tuple[str, str, Any, str]] = [
     ),
     ("POST", "/api/v1/rent/entries/{rent_entry}/reverse", {"reason": "Hi"}, "rent.manage"),
     ("GET", "/api/v1/rent/receipts/{rent_entry}", None, "rent.view"),
+    (
+        "PUT",
+        "/api/v1/tenancies/{rent_tenancy}/rent/reminders",
+        {"paused": True, "note": "Hi"},
+        "rent.manage",
+    ),
     ("POST", "/api/v1/evidence/{evidence}/confirm", None, "issues.view"),
     ("GET", "/api/v1/evidence/{evidence}/download", None, "issues.view"),
     ("GET", "/api/v1/evidence/{evidence}/thumbnail", None, "issues.view"),
@@ -951,6 +957,10 @@ AGENCY_SCOPED_EXEMPT = {
     # Rent totals over what the caller can see in the active workspace (spec 6a, 4.3). Tested
     # in test_rent_list_api.py.
     ("GET", "/api/v1/rent/summary"),
+    # The active workspace's own reminder settings (spec 6b): one row per workspace, no record
+    # id. Tested in test_rent_reminders_api.py.
+    ("GET", "/api/v1/rent/reminder-settings"),
+    ("PUT", "/api/v1/rent/reminder-settings"),
 }
 # Sign-in and session routes: no agency records (part A tests cover them).
 AUTH_EXEMPT = {
@@ -1210,7 +1220,8 @@ SNAPSHOT_SQL: list[tuple[str, str]] = [
     ),
     ("SELECT status, done_note, done_at FROM inspection_follow_ups WHERE id = :id", "follow_up"),
     (
-        "SELECT a.first_due_on, a.charged_through, a.purged_at, "
+        "SELECT a.first_due_on, a.charged_through, a.purged_at, a.reminders_paused_at, "
+        "a.reminders_pause_note, "
         "(SELECT count(*) FROM rent_entries e WHERE e.tenancy_id = a.tenancy_id), "
         "(SELECT count(*) FROM rent_entries e WHERE e.tenancy_id = a.tenancy_id "
         "AND e.reversed_at IS NOT NULL) FROM rent_accounts a WHERE a.tenancy_id = :id",
```

- [ ] **Step 2: Run them and see them fail**

```bash
cd backend
uv run pytest -q tests/integration/test_rent_reminders_api.py "tests/isolation/test_isolation_matrix.py::test_matrix_covers_every_route"
```

Expected: `15 failed`: the new routes answer 404 or 405, `RentAccountOut` has no pause fields, and `test_matrix_covers_every_route` fails because the pause route is listed but does not exist.

- [ ] **Step 3: Implement**

Apply in this order.

Diff for `backend/app/rent/schemas.py`:

```diff
diff --git a/backend/app/rent/schemas.py b/backend/app/rent/schemas.py
index 3369de2..e9c5bfd 100644
--- a/backend/app/rent/schemas.py
+++ b/backend/app/rent/schemas.py
@@ -39,6 +39,29 @@ class ReverseIn(BaseModel):
     reason: str = Field(default="", max_length=10_000)
 
 
+class ReminderSettingsIn(BaseModel):
+    enabled: bool = False
+    before_days: int | None = None
+    after_days: int | None = None
+    final_days: int | None = None
+
+
+class ReminderSettingsOut(BaseModel):
+    """The workspace's reminder settings (spec 6b): off with the default timings until saved."""
+
+    enabled: bool
+    before_days: int
+    after_days: int
+    final_days: int
+    # The date reminders were last turned on: charges due before it get no reminder.
+    enabled_on: date | None
+
+
+class ReminderPauseIn(BaseModel):
+    paused: bool = False
+    note: str = Field(default="", max_length=10_000)
+
+
 class OpeningOut(BaseModel):
     kind: Literal["owed", "credit"]
     amount_pence: int
@@ -64,6 +87,10 @@ class RentAccountOut(BaseModel):
     can_set_up: bool
     can_change_setup: bool
     can_record: bool
+    # Spec 6b, for the managing side only (None for everyone else and until tracked).
+    reminders_paused: bool | None
+    reminders_pause_note: str | None
+    can_pause: bool
 
 
 class RentEntryOut(BaseModel):
```

Diff for `backend/app/rent/repository.py`:

```diff
diff --git a/backend/app/rent/repository.py b/backend/app/rent/repository.py
index c3aa6e2..6e086d7 100644
--- a/backend/app/rent/repository.py
+++ b/backend/app/rent/repository.py
@@ -72,6 +72,8 @@ class AccountRow:
     first_due_on: date
     charged_through: date | None
     purged: bool
+    reminders_paused: bool
+    reminders_pause_note: str
 
 
 async def get_account(
@@ -82,6 +84,8 @@ async def get_account(
         RentAccount.first_due_on,
         RentAccount.charged_through,
         RentAccount.purged_at.is_not(None),
+        RentAccount.reminders_paused_at.is_not(None),
+        RentAccount.reminders_pause_note,
     ).where(RentAccount.tenancy_id == tenancy_id)
     if for_update:
         stmt = stmt.with_for_update()
```

New file `backend/app/rent/reminder_settings.py`:

```python
"""Reminder settings of a workspace and the pause of one tenancy (spec 6b, section 5).

Reminders are off until the managing side turns them on. The date they were last turned on
is kept: charges due before it never get a reminder, so turning reminders on does not send a
flood for old arrears. A pause note is for the managing side only and never goes into audit
metadata or notifications."""

from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.access.resources import require_resource
from app.access.service import audit
from app.auth.deps import Ctx
from app.core.errors import Conflict
from app.rent.models import (
    DEFAULT_AFTER_DAYS,
    DEFAULT_BEFORE_DAYS,
    DEFAULT_FINAL_DAYS,
    MAX_BEFORE_DAYS,
    MAX_PAUSE_NOTE,
    MAX_REMINDER_AGE_DAYS,
    RentAccount,
    RentReminderSettings,
)
from app.rent.schemas import ReminderPauseIn, ReminderSettingsIn, ReminderSettingsOut
from app.rent.service import PURGED, TENANCY, _lock, _no_control_characters, _tracked
from app.viewings.rules import invalid, london_today

BEFORE_RANGE = f"Choose between 1 and {MAX_BEFORE_DAYS} days"
AFTER_RANGE = f"Choose between 1 and {MAX_REMINDER_AGE_DAYS - 1} days"
FINAL_RANGE = f"Choose between 2 and {MAX_REMINDER_AGE_DAYS} days"
FINAL_ORDER = "The last reminder must come later than the first one after the due date"
PAUSE_NOTE_LENGTH = f"Enter up to {MAX_PAUSE_NOTE} characters"


def _out(row: RentReminderSettings | None) -> ReminderSettingsOut:
    if row is None:
        return ReminderSettingsOut(
            enabled=False,
            before_days=DEFAULT_BEFORE_DAYS,
            after_days=DEFAULT_AFTER_DAYS,
            final_days=DEFAULT_FINAL_DAYS,
            enabled_on=None,
        )
    return ReminderSettingsOut(
        enabled=row.enabled,
        before_days=row.before_days,
        after_days=row.after_days,
        final_days=row.final_days,
        enabled_on=row.enabled_on,
    )


async def _row(ctx: Ctx) -> RentReminderSettings | None:
    stmt = select(RentReminderSettings).where(RentReminderSettings.agency_id == ctx.agency_id)
    return (await ctx.db.execute(stmt)).scalar_one_or_none()


async def get_settings(ctx: Ctx) -> ReminderSettingsOut:
    return _out(await _row(ctx))


def _days(field: str, value: int | None, low: int, high: int, message: str) -> int:
    if value is None or not low <= value <= high:
        raise invalid(field, message, value)
    return value


async def save_settings(ctx: Ctx, body: ReminderSettingsIn) -> ReminderSettingsOut:
    before = _days("before_days", body.before_days, 1, MAX_BEFORE_DAYS, BEFORE_RANGE)
    after = _days("after_days", body.after_days, 1, MAX_REMINDER_AGE_DAYS - 1, AFTER_RANGE)
    final = _days("final_days", body.final_days, 2, MAX_REMINDER_AGE_DAYS, FINAL_RANGE)
    if final <= after:
        raise invalid("final_days", FINAL_ORDER, final)
    # Make the row once, then lock it, so two saves at once run one after the other.
    await ctx.db.execute(
        pg_insert(RentReminderSettings)
        .values(agency_id=ctx.agency_id, updated_by=ctx.user_id)
        .on_conflict_do_nothing(index_elements=["agency_id"])
    )
    current = (
        await ctx.db.execute(
            select(RentReminderSettings)
            .where(RentReminderSettings.agency_id == ctx.agency_id)
            .with_for_update()
        )
    ).scalar_one()
    wanted = (body.enabled, before, after, final)
    if (current.enabled, current.before_days, current.after_days, current.final_days) == wanted:
        return _out(current)
    turned_on = body.enabled and not current.enabled
    await ctx.db.execute(
        update(RentReminderSettings)
        .where(RentReminderSettings.agency_id == ctx.agency_id)
        .values(
            enabled=body.enabled,
            before_days=before,
            after_days=after,
            final_days=final,
            enabled_on=london_today() if turned_on else current.enabled_on,
            updated_by=ctx.user_id,
            updated_at=func.now(),
        )
    )
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action="rent.reminder_settings",
        outcome="allowed",
        target_type="agency",
        target_id=str(ctx.agency_id),
        metadata={
            "enabled": body.enabled,
            "before_days": before,
            "after_days": after,
            "final_days": final,
        },
    )
    await ctx.db.refresh(current)
    return _out(current)


async def set_pause(ctx: Ctx, tenancy_id: UUID, body: ReminderPauseIn) -> None:
    """Pause (with an optional note) or resume reminders for one tracked tenancy. Saving the
    state it already has changes nothing."""
    await require_resource(ctx, TENANCY, tenancy_id)
    note = body.note.strip() if body.paused else ""
    if len(note) > MAX_PAUSE_NOTE:
        raise invalid("note", PAUSE_NOTE_LENGTH, None)
    _no_control_characters("note", note)
    account = _tracked(await _lock(ctx, tenancy_id))
    if account.purged:  # pragma: no cover - _tracked refuses a purged account
        raise Conflict(PURGED)
    if (account.reminders_paused, account.reminders_pause_note) == (body.paused, note):
        return
    values: dict[str, object] = {"reminders_pause_note": note}
    if body.paused and not account.reminders_paused:
        values |= {"reminders_paused_at": func.now(), "reminders_paused_by": ctx.user_id}
    elif not body.paused:
        values |= {"reminders_paused_at": None, "reminders_paused_by": None}
    await ctx.db.execute(
        update(RentAccount).where(RentAccount.tenancy_id == tenancy_id).values(**values)
    )
    if body.paused != account.reminders_paused:
        await audit(
            ctx.db,
            agency_id=ctx.agency_id,
            actor_user_id=ctx.user_id,
            action="rent.reminders_pause" if body.paused else "rent.reminders_resume",
            outcome="allowed",
            target_type=TENANCY,
            target_id=str(tenancy_id),
        )
```

Diff for `backend/app/rent/service.py`:

```diff
diff --git a/backend/app/rent/service.py b/backend/app/rent/service.py
index 5eada57..f32dbbc 100644
--- a/backend/app/rent/service.py
+++ b/backend/app/rent/service.py
@@ -401,6 +401,9 @@ async def get_account(ctx: Ctx, tenancy_id: UUID) -> RentAccountOut:
             can_set_up=manage and trackable,
             can_change_setup=False,
             can_record=False,
+            reminders_paused=None,
+            reminders_pause_note=None,
+            can_pause=False,
         )
     rows = await repo.entries(ctx.db, tenancy_id)
     figures = totals(_ledger(rows), today)
@@ -425,6 +428,10 @@ async def get_account(ctx: Ctx, tenancy_id: UUID) -> RentAccountOut:
         can_set_up=False,
         can_change_setup=writable and trackable and not await repo.ever_paid(ctx.db, tenancy_id),
         can_record=writable,
+        # The pause and its note are the managing side's (spec 6b).
+        reminders_paused=account.reminders_paused if manage else None,
+        reminders_pause_note=account.reminders_pause_note if manage else None,
+        can_pause=writable,
     )
 
 
```

Diff for `backend/app/rent/router.py`:

```diff
diff --git a/backend/app/rent/router.py b/backend/app/rent/router.py
index 7dc5dd5..149d28b 100644
--- a/backend/app/rent/router.py
+++ b/backend/app/rent/router.py
@@ -5,11 +5,14 @@ from fastapi import APIRouter, Depends
 from app.auth.deps import Ctx, require
 from app.core.pagination import DEFAULT_LIMIT, Page, clamp_limit
 from app.core.ratelimit import rate_limit
-from app.rent import service
+from app.rent import reminder_settings, service
 from app.rent.schemas import (
     AdjustmentIn,
     PaymentIn,
     ReceiptOut,
+    ReminderPauseIn,
+    ReminderSettingsIn,
+    ReminderSettingsOut,
     RentAccountOut,
     RentEntryOut,
     RentFilter,
@@ -114,3 +117,34 @@ async def reverse_entry(
 @router.get("/rent/receipts/{entry_id}", response_model=ReceiptOut)
 async def get_receipt(entry_id: UUID, ctx: Ctx = Depends(_view)) -> ReceiptOut:
     return await service.receipt(ctx, entry_id)
+
+
+# ---- Reminders (spec 6b) ------------------------------------------------------------------
+
+
+@router.get("/rent/reminder-settings", response_model=ReminderSettingsOut)
+async def get_reminder_settings(ctx: Ctx = Depends(_manage)) -> ReminderSettingsOut:
+    return await reminder_settings.get_settings(ctx)
+
+
+@router.put("/rent/reminder-settings", response_model=ReminderSettingsOut, dependencies=WRITE_LIMIT)
+async def save_reminder_settings(
+    body: ReminderSettingsIn, ctx: Ctx = Depends(_manage)
+) -> ReminderSettingsOut:
+    out = await reminder_settings.save_settings(ctx, body)
+    await ctx.db.commit()
+    return out
+
+
+@router.put(
+    "/tenancies/{tenancy_id}/rent/reminders",
+    response_model=RentAccountOut,
+    dependencies=WRITE_LIMIT,
+)
+async def pause_reminders(
+    tenancy_id: UUID, body: ReminderPauseIn, ctx: Ctx = Depends(_manage)
+) -> RentAccountOut:
+    await reminder_settings.set_pause(ctx, tenancy_id, body)
+    out = await service.get_account(ctx, tenancy_id)
+    await ctx.db.commit()
+    return out
```

- [ ] **Step 4: Run the gate**

```bash
cd backend
uv run ruff check . && uv run ruff format --check . && uv run mypy app
uv run pytest -q --deselect tests/integration/test_deps.py::test_rotated_token_is_saved_even_if_the_request_is_cancelled
```

Expected: all checks pass; the whole suite passes.

- [ ] **Step 5: Commit**

```bash
git add backend/app/rent/reminder_settings.py backend/app/rent/repository.py backend/app/rent/router.py backend/app/rent/schemas.py backend/app/rent/service.py backend/tests/integration/test_rent_reminders_api.py backend/tests/isolation/test_isolation_matrix.py
git commit -m "feat(rent): reminder settings and a pause per tenancy" \
  --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

### Task B-4: Rent notifications, their email switch and delivery outside a request

The notification service gains `notify_in` and `deliver_in`, which do what `notify` and `deliver` do for a
session that is not a request (the daily job: no actor, scope the workspace only); `notify` and `deliver` now call
them, unchanged in behaviour. Category and target `rent` join the models and schemas (the preference list gains
"rent", last). The centre names rent notifications by the property address and links them to
`/tenancies/{id}/rent`; a purged rent record shows the "gone" title. `app/rent/notify.py` holds the types
(`rent.due_soon`, `rent.unpaid`, `rent.arrears`), who the current tenants are, who gets the managing side's alert,
and the email composer. The composer checks everything again when the email is written (reminders still on, not
paused, tenancy active, record not purged, recipient still a current tenant, at least one of the charges still
owed) and otherwise returns None, so the email is logged `skipped`. Emails carry the fixed sentences and a link:
never an amount, a date or a reference.

**Files:**

- Modify: `backend/app/notifications/centre.py`
- Modify: `backend/app/notifications/models.py`
- Modify: `backend/app/notifications/schemas.py`
- Modify: `backend/app/notifications/service.py`
- Create: `backend/app/rent/notify.py`
- Modify: `backend/tests/integration/test_inspection_notifications_api.py`
- Modify: `backend/tests/integration/test_notifications_api.py`
- Create: `backend/tests/integration/test_rent_notifications.py`

**Interfaces:**

- Consumes: B-1 to B-3; `app.cases.people.active_holders`, `is_active_holder`; `app.rent.repository.entries`.
- Produces: `app.notifications.service.notify_in(db, agency_id, recipients, type_, category, target_type,
  target_id, *, actor=None, email_to=None, **extra) -> list[PendingEmail]` and `deliver_in(db, agency_id, sender,
  app_url, pending, *, user_id=None) -> None`; `app.notifications.centre.RENT_LINK`.
- Produces: `app.rent.notify.CATEGORY = TARGET = "rent"`, `DUE_SOON`, `UNPAID`, `ARREARS`,
  `contact_for(agency_kind: str) -> str`, `current_tenants(db, agency_id, tenancy_id) -> list[UUID]`,
  `alert_recipients(db, agency_id, set_up_by) -> list[UUID]`, `compose(db, job, app_url)`; the composer reads
  `job.extra["entry_ids"]` (comma-separated charge ids) and `job.extra["contact"]`, kept in memory only.

- [ ] **Step 1: Write the failing tests**

Apply in this order.

New file `backend/tests/integration/test_rent_notifications.py`:

```python
from datetime import timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.db import set_db_scope
from app.notifications.service import PendingEmail, deliver_in, notify_in
from app.rent import notify
from app.viewings.rules import london_today
from tests.factories import create_reminder_settings, create_rent_entry, set_user_erased
from tests.fakes import FakeEmailSender, FakeIdentityProvider
from tests.integration.test_conversations_api import _exec, _world
from tests.integration.test_messages_erasure_retention import _one
from tests.integration.test_rent_api import set_up
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
TODAY = london_today()


async def _tracked(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, engine: AsyncEngine
) -> dict[str, Any]:
    """The conversations world with rent tracked from 40 days ago, reminders on, and the
    charge due 20 days ago (unpaid)."""
    w = await _world(issuer, idp, engine)
    first = TODAY - timedelta(days=40)
    await _exec(
        engine,
        w["agency"],
        "UPDATE tenancies SET start_date = :d WHERE id = :t",
        d=first,
        t=w["tenancy"],
    )
    await set_up(client, w["tenancy"], w["staff"], first_due_on=first.isoformat())
    await create_reminder_settings(engine, w["agency"], w["staff_user"])
    [(charge,)] = await _one(
        engine,
        w["agency"],
        "SELECT id FROM rent_entries WHERE tenancy_id = :t AND kind = 'charge' "
        "AND effective_on = :d",
        t=w["tenancy"],
        d=first,
    )
    return w | {"charge": charge}


async def _notify(
    engine: AsyncEngine, w: dict[str, Any], type_: str, recipients: list[UUID], **extra: str
) -> list[PendingEmail]:
    async with AsyncSession(engine) as db, db.begin():
        await set_db_scope(db, agency_id=w["agency"])
        return await notify_in(
            db, w["agency"], recipients, type_, "rent", "rent", w["tenancy"], **extra
        )


async def _compose(engine: AsyncEngine, agency: UUID, job: PendingEmail) -> Any:
    async with AsyncSession(engine) as db, db.begin():
        await set_db_scope(db, agency_id=agency)
        return await notify.compose(db, job, "http://test")


async def test_rent_notifications_show_the_address_and_open_the_rent_page(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    app_engine: AsyncEngine,
    migrator_engine: AsyncEngine,
) -> None:
    w = await _tracked(client, issuer, idp, migrator_engine)
    await _notify(app_engine, w, notify.DUE_SOON, [w["tenant"]])
    await _notify(app_engine, w, notify.UNPAID, [w["tenant"]])
    await _notify(app_engine, w, notify.ARREARS, [w["staff_user"]])
    tenant = (await client.get("/api/v1/notifications", headers=w["tenant_h"])).json()["items"]
    link = f"/tenancies/{w['tenancy']}/rent"
    assert [(n["type"], n["category"], n["target_type"], n["link"]) for n in tenant] == [
        ("rent.unpaid", "rent", "rent", link),
        ("rent.due_soon", "rent", "rent", link),
    ]
    assert tenant[1]["title"].startswith("Rent is due soon for ")
    assert tenant[0]["title"].startswith("We have not recorded a rent payment for ")
    [alert] = (await client.get("/api/v1/notifications", headers=w["staff"])).json()["items"]
    assert alert["title"].endswith(" is due and not recorded as received")

    # A purged rent record shows the "gone" title and no link.
    await _exec(
        migrator_engine,
        w["agency"],
        "UPDATE rent_accounts SET purged_at = now() WHERE tenancy_id = :t",
        t=w["tenancy"],
    )
    gone = (await client.get("/api/v1/notifications", headers=w["tenant_h"])).json()["items"]
    assert {(n["title"], n["link"]) for n in gone} == {("This item is no longer available", None)}


async def test_rent_has_its_own_email_switch(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    prefs = (await client.get("/api/v1/me/notification-preferences", headers=w["tenant_h"])).json()
    assert prefs["categories"][-1] == {"category": "rent", "email_enabled": True}
    r = await client.put(
        "/api/v1/me/notification-preferences",
        headers=w["tenant_h"],
        json={"categories": [{"category": "rent", "email_enabled": False}]},
    )
    assert r.status_code == 200
    assert r.json()["categories"][-1] == {"category": "rent", "email_enabled": False}


async def test_the_email_names_the_address_and_who_to_contact_never_an_amount_or_a_date(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    app_engine: AsyncEngine,
    migrator_engine: AsyncEngine,
) -> None:
    w = await _tracked(client, issuer, idp, migrator_engine)
    [job] = await _notify(
        app_engine,
        w,
        notify.UNPAID,
        [w["tenant"]],
        entry_ids=str(w["charge"]),
        contact="the agency",
    )
    subject, body = await _compose(app_engine, w["agency"], job)
    assert subject.startswith("We have not recorded a rent payment for ")
    assert body == (
        f"{subject}. If you have already paid, please contact the agency.\n\n"
        f"Sign in to see it: http://test/tenancies/{w['tenancy']}/rent\n"
    )
    assert "£" not in body and "1850" not in body and str(TODAY.year) not in subject
    [soon] = await _notify(
        app_engine, w, notify.DUE_SOON, [w["tenant"]], entry_ids=str(w["charge"])
    )
    subject, body = await _compose(app_engine, w["agency"], soon)
    assert subject.startswith("Rent is due soon for ")
    assert body.startswith(f"{subject}.\n\nSign in to see it: ")


async def test_the_email_is_not_written_once_the_reminder_no_longer_applies(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    app_engine: AsyncEngine,
    migrator_engine: AsyncEngine,
) -> None:
    async def fresh() -> tuple[dict[str, Any], PendingEmail]:
        w = await _tracked(client, issuer, idp, migrator_engine)
        [job] = await _notify(
            app_engine, w, notify.UNPAID, [w["tenant"]], entry_ids=str(w["charge"])
        )
        assert await _compose(app_engine, w["agency"], job) is not None
        return w, job

    changes = [
        "UPDATE rent_reminder_settings SET enabled = false WHERE agency_id = :a",
        "UPDATE rent_accounts SET reminders_paused_at = now(), reminders_paused_by = :s "
        "WHERE tenancy_id = :t",
        "UPDATE tenancies SET status = 'ended', ended_on = current_date, end_reason = 'other' "
        "WHERE id = :t",
        "UPDATE memberships SET status = 'removed' WHERE user_id = :u AND agency_id = :a",
        "DELETE FROM tenancy_tenants WHERE tenancy_id = :t",
        "UPDATE rent_entries SET reversed_at = now(), reversed_by = :s, "
        "reversal_reason = 'Wrong date' WHERE id = :c",
        "UPDATE rent_accounts SET purged_at = now() WHERE tenancy_id = :t",
    ]
    for sql in changes:
        w, job = await fresh()
        await _exec(
            migrator_engine,
            w["agency"],
            sql,
            a=w["agency"],
            t=w["tenancy"],
            u=w["tenant"],
            s=w["staff_user"],
            c=w["charge"],
        )
        assert await _compose(app_engine, w["agency"], job) is None, sql

    # Paid in full meanwhile (oldest charge first): nothing to remind.
    w, job = await fresh()
    await create_rent_entry(migrator_engine, w["agency"], w["tenancy"], w["staff_user"])
    assert await _compose(app_engine, w["agency"], job) is None


async def test_delivery_outside_a_request_logs_failed_sent_suppressed_and_skipped(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    app_engine: AsyncEngine,
    migrator_engine: AsyncEngine,
) -> None:
    w = await _tracked(client, issuer, idp, migrator_engine)
    jobs = await _notify(app_engine, w, notify.UNPAID, [w["tenant"]], entry_ids=str(w["charge"]))
    outbox = FakeEmailSender()
    outbox.fail_next = 1
    async with AsyncSession(app_engine) as db:
        await deliver_in(db, w["agency"], outbox, "http://test", jobs)  # the send fails
        await deliver_in(db, w["agency"], outbox, "http://test", jobs)  # sent
    assert [e.type for e in outbox.sent] == ["rent.unpaid"]
    r = await client.put(
        "/api/v1/me/notification-preferences",
        headers=w["tenant_h"],
        json={"categories": [{"category": "rent", "email_enabled": False}]},
    )
    assert r.status_code == 200
    async with AsyncSession(app_engine) as db:
        await deliver_in(db, w["agency"], outbox, "http://test", jobs)  # switched off
    await set_user_erased(migrator_engine, w["tenant"])
    async with AsyncSession(app_engine) as db:
        await deliver_in(db, w["agency"], outbox, "http://test", jobs)  # erased
    assert len(outbox.sent) == 1
    statuses = await _one(
        migrator_engine,
        w["agency"],
        "SELECT status FROM notification_log WHERE recipient_user_id = :u ORDER BY created_at",
        u=w["tenant"],
    )
    assert [s for (s,) in statuses] == ["failed", "sent", "suppressed", "skipped"]
```

Diff for `backend/tests/integration/test_notifications_api.py`:

```diff
diff --git a/backend/tests/integration/test_notifications_api.py b/backend/tests/integration/test_notifications_api.py
index 4765388..1d47b43 100644
--- a/backend/tests/integration/test_notifications_api.py
+++ b/backend/tests/integration/test_notifications_api.py
@@ -280,6 +280,7 @@ async def test_preferences_default_on_are_per_person_audited_and_validated(
             {"category": "issues", "email_enabled": True},
             {"category": "complaints", "email_enabled": True},
             {"category": "inspections", "email_enabled": True},
+            {"category": "rent", "email_enabled": True},
         ]
     }
     r = await client.put(
@@ -311,7 +312,7 @@ async def test_preferences_default_on_are_per_person_audited_and_validated(
     r = await client.put(
         "/api/v1/me/notification-preferences",
         headers=h,
-        json={"categories": [{"category": "rent", "email_enabled": False}]},
+        json={"categories": [{"category": "deposits", "email_enabled": False}]},
     )
     assert r.status_code == 422
     assert r.json()["errors"][0]["msg"] == "Unknown notification category"
```

Diff for `backend/tests/integration/test_inspection_notifications_api.py`:

```diff
diff --git a/backend/tests/integration/test_inspection_notifications_api.py b/backend/tests/integration/test_inspection_notifications_api.py
index 7ac4c3b..d69ed74 100644
--- a/backend/tests/integration/test_inspection_notifications_api.py
+++ b/backend/tests/integration/test_inspection_notifications_api.py
@@ -323,7 +323,7 @@ async def test_inspection_preferences_and_purged_targets(
     w = await _world_with_admin(issuer, idp, migrator_engine)
     prefs = await client.get("/api/v1/me/notification-preferences", headers=w["tenant_h"])
     assert prefs.status_code == 200, prefs.text
-    assert prefs.json()["categories"][-1] == {"category": "inspections", "email_enabled": True}
+    assert {"category": "inspections", "email_enabled": True} in prefs.json()["categories"]
     r = await client.put(
         "/api/v1/me/notification-preferences",
         headers=w["tenant_h"],
```

- [ ] **Step 2: Run them and see them fail**

```bash
cd backend
uv run pytest -q tests/integration/test_rent_notifications.py tests/integration/test_notifications_api.py tests/integration/test_inspection_notifications_api.py
```

Expected: collection error `ImportError: cannot import name 'deliver_in' from 'app.notifications.service'`; with that file left out, the two changed tests fail on the missing `rent` category.

- [ ] **Step 3: Implement**

Apply in this order.

Diff for `backend/app/notifications/models.py`:

```diff
diff --git a/backend/app/notifications/models.py b/backend/app/notifications/models.py
index ddb87a4..b9d9ee8 100644
--- a/backend/app/notifications/models.py
+++ b/backend/app/notifications/models.py
@@ -8,7 +8,7 @@ from sqlalchemy.orm import Mapped, mapped_column
 from app.access.models import Base
 
 # Preference categories (spec D9); sub-projects 6, 8 and 9 add theirs with the check constraint.
-CATEGORIES = ("agreements", "messages", "issues", "complaints", "inspections")
+CATEGORIES = ("agreements", "messages", "issues", "complaints", "inspections", "rent")
 TARGET_TYPES = (
     "agreement",
     "conversation",
@@ -16,6 +16,7 @@ TARGET_TYPES = (
     "complaint",
     "inspection",
     "inspection_summary",
+    "rent",  # a tenancy's rent: the target id is the tenancy (spec 6b)
 )
 CHANNELS = ("email",)
 # `skipped`: recipient erased or target gone; `suppressed`: the recipient's preference is off.
```

Diff for `backend/app/notifications/schemas.py`:

```diff
diff --git a/backend/app/notifications/schemas.py b/backend/app/notifications/schemas.py
index 468ecf5..00ca122 100644
--- a/backend/app/notifications/schemas.py
+++ b/backend/app/notifications/schemas.py
@@ -4,7 +4,9 @@ from uuid import UUID
 
 from pydantic import BaseModel, Field
 
-NotificationCategory = Literal["agreements", "messages", "issues", "complaints", "inspections"]
+NotificationCategory = Literal[
+    "agreements", "messages", "issues", "complaints", "inspections", "rent"
+]
 DeliveryStatus = Literal["sent", "failed", "skipped", "suppressed"]
 
 
@@ -16,7 +18,13 @@ class NotificationOut(BaseModel):
     type: str
     category: NotificationCategory
     target_type: Literal[
-        "agreement", "conversation", "issue", "complaint", "inspection", "inspection_summary"
+        "agreement",
+        "conversation",
+        "issue",
+        "complaint",
+        "inspection",
+        "inspection_summary",
+        "rent",
     ]
     target_id: UUID
     title: str
```

Diff for `backend/app/notifications/service.py`:

```diff
diff --git a/backend/app/notifications/service.py b/backend/app/notifications/service.py
index 5034d2b..b3dc806 100644
--- a/backend/app/notifications/service.py
+++ b/backend/app/notifications/service.py
@@ -9,6 +9,9 @@ address, subject or body). Delivery never raises: the action has already happene
 
 Modules register a compose function per notification type (`register_composer`); it returns
 the subject and plain-text body, or None when the target no longer exists.
+
+`notify_in` and `deliver_in` do the same outside a request (the daily job): there is no actor,
+and the transaction is scoped to the workspace only.
 """
 
 import logging
@@ -68,15 +71,43 @@ async def notify(
 ) -> list[PendingEmail]:
     """Inside the action's transaction: an in-app entry for every distinct recipient except the
     actor. Returns the email jobs, for every recipient or only those in `email_to`."""
-    users = list(dict.fromkeys(u for u in recipients if u != ctx.user_id))
+    return await notify_in(
+        ctx.db,
+        ctx.agency_id,
+        recipients,
+        type_,
+        category,
+        target_type,
+        target_id,
+        actor=ctx.user_id,
+        email_to=email_to,
+        **extra,
+    )
+
+
+async def notify_in(
+    db: AsyncSession,
+    agency_id: UUID,
+    recipients: Iterable[UUID],
+    type_: str,
+    category: str,
+    target_type: str,
+    target_id: UUID,
+    *,
+    actor: UUID | None = None,
+    email_to: Collection[UUID] | None = None,
+    **extra: str | None,
+) -> list[PendingEmail]:
+    """`notify` for a session already scoped to `agency_id`; `actor` (if any) is left out."""
+    users = list(dict.fromkeys(u for u in recipients if u != actor))
     if not users:
         return []
-    rows = await ctx.db.execute(
+    rows = await db.execute(
         insert(Notification)
         .values(
             [
                 {
-                    "agency_id": ctx.agency_id,
+                    "agency_id": agency_id,
                     "recipient_user_id": u,
                     "type": type_,
                     "category": category,
@@ -120,26 +151,40 @@ async def deliver(ctx: Ctx, sender: EmailSender, app_url: str, pending: list[Pen
     """After the action's commit: send each email and log it straight away, each in a short
     transaction of its own, so one failure never loses the records of emails already sent.
     Never raises: the action has already happened."""
+    await deliver_in(ctx.db, ctx.agency_id, sender, app_url, pending, user_id=ctx.user_id)
+
+
+async def deliver_in(
+    db: AsyncSession,
+    agency_id: UUID,
+    sender: EmailSender,
+    app_url: str,
+    pending: list[PendingEmail],
+    *,
+    user_id: UUID | None = None,
+) -> None:
+    """`deliver` for a session outside a request: each email in a transaction of its own,
+    scoped to `agency_id` (and to `user_id` when there is one). Never raises."""
     for job in pending:
         try:
             # The scope is transaction-local: set it again for every row's transaction.
-            await set_db_scope(ctx.db, agency_id=ctx.agency_id, user_id=ctx.user_id)
-            row = await _deliver_one(ctx, sender, app_url, job)
-            await ctx.db.execute(insert(NotificationLog).values(row))
-            await ctx.db.commit()
+            await set_db_scope(db, agency_id=agency_id, user_id=user_id)
+            row = await _deliver_one(db, agency_id, sender, app_url, job)
+            await db.execute(insert(NotificationLog).values(row))
+            await db.commit()
         except Exception as exc:  # noqa: BLE001 - delivery is best effort after the commit
             log.error(
                 "notification delivery failed",
                 extra={"fields": {"type": job.type, "error_type": type(exc).__name__}},
             )
-            await ctx.db.rollback()
+            await db.rollback()
 
 
 async def _deliver_one(
-    ctx: Ctx, sender: EmailSender, app_url: str, job: PendingEmail
+    db: AsyncSession, agency_id: UUID, sender: EmailSender, app_url: str, job: PendingEmail
 ) -> dict[str, object]:
     base: dict[str, object] = {
-        "agency_id": ctx.agency_id,
+        "agency_id": agency_id,
         "recipient_user_id": job.user_id,
         "type": job.type,
         "notification_id": job.notification_id,
@@ -147,17 +192,17 @@ async def _deliver_one(
         "provider_message_id": None,
     }
     user = (
-        await ctx.db.execute(
+        await db.execute(
             select(User.email, User.erased_at.is_not(None)).where(User.id == job.user_id)
         )
     ).one_or_none()
     composer = _COMPOSERS.get(job.type)
     if user is None or user[1] or composer is None:
         return {**base, "status": "skipped"}
-    composed = await composer(ctx.db, job, app_url)
+    composed = await composer(db, job, app_url)
     if composed is None:
         return {**base, "status": "skipped"}
-    if not await email_enabled(ctx.db, job.user_id, job.category):
+    if not await email_enabled(db, job.user_id, job.category):
         return {**base, "status": "suppressed"}
     subject, text = composed
     try:
```

Diff for `backend/app/notifications/centre.py`:

```diff
diff --git a/backend/app/notifications/centre.py b/backend/app/notifications/centre.py
index c7f45fe..a6de293 100644
--- a/backend/app/notifications/centre.py
+++ b/backend/app/notifications/centre.py
@@ -35,6 +35,7 @@ from app.notifications.schemas import (
 )
 from app.properties.address import property_address_expr
 from app.properties.models import Property
+from app.rent.models import RentAccount
 from app.tenancies.models import Tenancy
 from app.viewings.rules import invalid
 
@@ -76,7 +77,12 @@ TITLES = {
     "inspection.acknowledged": (
         "An inspection report for {address} has been acknowledged ({reference})"
     ),
+    # Spec 6b, section 5: fixed wording, the address only, never an amount or a date.
+    "rent.due_soon": "Rent is due soon for {address}",
+    "rent.unpaid": "We have not recorded a rent payment for {address}",
+    "rent.arrears": "Rent for {address} is due and not recorded as received",
 }
+RENT_LINK = "/tenancies/{id}/rent"
 # Where each case target opens in the app.
 CASE_LINKS = {
     "issue": "/issues/{id}",
@@ -120,6 +126,14 @@ async def _targets(ctx: Ctx, rows: list[Notification]) -> dict[UUID, tuple[str,
                 .where(model.id.in_(ids[kind]), model.purged_at.is_(None))
             )
             found.update({c_id: (address, format_reference(kind, n)) for c_id, address, n in cases})
+    if ids["rent"]:  # the tenancy's rent; a purged rent record shows the "gone" title
+        rents = await ctx.db.execute(
+            select(Tenancy.id, property_address_expr())
+            .join(Property, Property.id == Tenancy.property_id)
+            .join(RentAccount, RentAccount.tenancy_id == Tenancy.id)
+            .where(Tenancy.id.in_(ids["rent"]), RentAccount.purged_at.is_(None))
+        )
+        found.update({t_id: (address, None) for t_id, address in rents})
     return found
 
 
@@ -137,6 +151,8 @@ def _title_and_link(
     title = TITLES.get(row.type, "You have a new notification").format(address=address)
     if row.target_type == "conversation":
         return (f"{title}: {subject}" if subject else title), f"/messages/{row.target_id}"
+    if row.target_type == "rent":
+        return title, RENT_LINK.format(id=row.target_id)
     return title, "/agreements"
 
 
```

New file `backend/app/rent/notify.py`:

```python
"""Rent reminder notifications (spec 6b, section 5).

Tenants get the reminders in the app and by email; the managing side gets one in-app alert per
charge, never an email. Rows store no text, and titles and emails name the address only: never
an amount, a date, a reference or a person. Emails go only to people who still get them when
the email is written: the composer checks again that reminders are on and the tenancy is not
paused, that the tenancy is active and its rent record kept, that the recipient is still a
current tenant and that at least one of the charges it is about (`entry_ids`, kept in memory
only) is still not fully covered. Otherwise the email is `skipped` (the in-app entry stays: it
was true when made).

"Current tenants" are people on the tenancy who hold an active `tenant` membership in the
workspace and are not erased. The alert goes to the person who set up tracking while they
still hold `rent.manage`, otherwise to every holder of `rent.manage`."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.access.models import Membership, Role, User
from app.cases.people import active_holders, is_active_holder
from app.notifications.centre import RENT_LINK, TITLES
from app.notifications.service import PendingEmail, register_composer
from app.properties.address import property_address_expr
from app.properties.models import Property
from app.rent import repository as repo
from app.rent.ledger import LedgerEntry
from app.rent.models import RentAccount, RentReminderSettings
from app.rent.reminders import still_owed
from app.tenancies.models import Tenancy, TenancyTenant
from app.viewings.rules import london_today

CATEGORY = "rent"
TARGET = "rent"
MANAGE = "rent.manage"
DUE_SOON = "rent.due_soon"  # the reminder before the due date
UNPAID = "rent.unpaid"  # the reminders after it
ARREARS = "rent.arrears"  # the managing side's alert, in the app only
CONTACT_LINE = "If you have already paid, please contact {contact}."


def contact_for(agency_kind: str) -> str:
    """Who a tenant should contact: "the owner" of a self-managed workspace, else "the agency"."""
    return "the owner" if agency_kind == "self_managed" else "the agency"


async def current_tenants(db: AsyncSession, agency_id: UUID, tenancy_id: UUID) -> list[UUID]:
    rows = await db.execute(
        select(TenancyTenant.user_id)
        .join(Membership, Membership.user_id == TenancyTenant.user_id)
        .join(Role, Role.id == Membership.role_id)
        .join(User, User.id == TenancyTenant.user_id)
        .where(
            TenancyTenant.tenancy_id == tenancy_id,
            Membership.agency_id == agency_id,
            Membership.status == "active",
            Role.key == "tenant",
            User.erased_at.is_(None),
        )
        .distinct()
    )
    return [u for u in rows.scalars() if u is not None]


async def alert_recipients(db: AsyncSession, agency_id: UUID, set_up_by: UUID) -> list[UUID]:
    if await is_active_holder(db, agency_id, set_up_by, MANAGE):
        return [set_up_by]
    return list((await db.execute(active_holders(MANAGE, agency_id))).scalars())


async def _still_reminded(db: AsyncSession, job: PendingEmail) -> bool:
    """Everything the job checked, checked again when the email is written."""
    tenancy_id = job.target_id
    found = (
        await db.execute(
            select(
                Tenancy.agency_id,
                Tenancy.status,
                RentAccount.purged_at.is_(None),
                RentAccount.reminders_paused_at.is_(None),
                RentReminderSettings.enabled,
            )
            .join(RentAccount, RentAccount.tenancy_id == Tenancy.id)
            .join(RentReminderSettings, RentReminderSettings.agency_id == Tenancy.agency_id)
            .where(Tenancy.id == tenancy_id)
        )
    ).one_or_none()
    if found is None:
        return False
    agency_id, status, kept, not_paused, enabled = found
    if not (status == "active" and kept and not_paused and enabled):
        return False
    if job.user_id not in await current_tenants(db, agency_id, tenancy_id):
        return False
    entry_ids = [UUID(e) for e in (job.extra.get("entry_ids") or "").split(",") if e]
    if not entry_ids:
        return False
    rows = await repo.entries(db, tenancy_id)
    ledger = [
        LedgerEntry(
            r.id, r.kind, r.amount_pence, r.effective_on, r.created_at, r.reversed_at is not None
        )
        for r in rows
    ]
    today = london_today()
    return any(still_owed(ledger, entry_id, today) for entry_id in entry_ids)


async def compose(db: AsyncSession, job: PendingEmail, app_url: str) -> tuple[str, str] | None:
    """Subject = the in-app title; body: the fixed sentence(s) and the link (spec 5). None
    when the reminder no longer applies (the email is then `skipped`)."""
    if not await _still_reminded(db, job):
        return None
    address = (
        await db.execute(
            select(property_address_expr())
            .join(Tenancy, Tenancy.property_id == Property.id)
            .where(Tenancy.id == job.target_id)
        )
    ).scalar_one()
    title = TITLES[job.type].format(address=address)
    text = f"{title}."
    if job.type == UNPAID:
        text += " " + CONTACT_LINE.format(contact=job.extra.get("contact") or "the agency")
    link = RENT_LINK.format(id=job.target_id)
    return title, f"{text}\n\nSign in to see it: {app_url}{link}\n"


for _type in (DUE_SOON, UNPAID):
    register_composer(_type, compose)
```

- [ ] **Step 4: Run the gate**

```bash
cd backend
uv run ruff check . && uv run ruff format --check . && uv run mypy app
uv run pytest -q --deselect tests/integration/test_deps.py::test_rotated_token_is_saved_even_if_the_request_is_cancelled
```

Expected: all checks pass; the whole suite passes.

- [ ] **Step 5: Commit**

```bash
git add backend/app/notifications/centre.py backend/app/notifications/models.py backend/app/notifications/schemas.py backend/app/notifications/service.py backend/app/rent/notify.py backend/tests/integration/test_inspection_notifications_api.py backend/tests/integration/test_notifications_api.py backend/tests/integration/test_rent_notifications.py
git commit -m "feat(rent): rent notifications, their email switch and delivery outside a request" \
  --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

### Task B-5: The daily reminders and the regenerated client types

The family `rent-reminders` of `purge-applications`, after `rent` (so the day's charges exist), one transaction
per workspace. With reminders on (settings row held `FOR SHARE` for the run): candidate tenancies (active, tracked,
not purged, not paused, a live charge between `max(today - 30, enabled_on)` and `today + before_days`) are each
locked in the house order and read again under the locks. Each live, eligible charge gets the stage from B-2 while
it is still owed; the row in `rent_reminders` is inserted with `ON CONFLICT DO NOTHING` and only an inserted row
counts, so a second run, at the same time or later, sends nothing again. The current tenants get one in-app entry
and one email per kind per run (`rent.due_soon` for `before`, `rent.unpaid` for `after` and `final`), however many
charges it covers; each late charge's first `after` or `final` also records an `alert` and gives the managing side
one in-app `rent.arrears` entry (never emailed). The emails are sent after the workspace's commit through
`deliver_in` and logged; a failed one is not retried. "Today" is `london_today(now)`. Audit `rent.reminders`
with counts. The CLI prints `rent_reminders_sent` and `rent_alerts`, and `_run` takes an optional `email` sender
for tests. The client types are regenerated here for every schema change of B-3 to B-5.

**Files:**

- Modify: `backend/app/cli.py`
- Create: `backend/app/rent/reminder_job.py`
- Modify: `backend/tests/integration/test_marketplace_reports.py`
- Create: `backend/tests/integration/test_rent_reminders_job.py`
- Modify: `backend/tests/integration/test_retention.py`
- Modify: `frontend/openapi.json` (generated)
- Modify: `frontend/src/api/schema.d.ts` (generated)
- Modify: `frontend/src/test/fixtures.ts`
- Modify: `public-site/src/api/schema.d.ts` (generated)

**Interfaces:**

- Consumes: B-1 to B-4; `app.core.maintenance.each_agency`, `raise_if_failed`; `app.cases.retention._audit_counts`;
  `app.core.email.EmailSender`, `build_email_sender`.
- Produces: `app.rent.reminder_job.ReminderJob(reminders_sent: int, alerts: int)`, `AgencyReminders(job,
  pending)`, `JobSettings`, `remind_tenancy(db, agency_id, tenancy_id, *, today, settings) -> AgencyReminders`,
  `remind_agency(db, agency_id, *, now: datetime) -> AgencyReminders` (in the caller's transaction),
  `run_reminders(engine, sender, app_url, *, now=None) -> ReminderJob`; `app.cli._purge(settings, engine,
  documents, email=None)`, `_run(args, settings, idp=None, documents=None, email=None)`.
- Produces: regenerated `frontend/openapi.json`, `frontend/src/api/schema.d.ts`, `public-site/src/api/schema.d.ts`
  (`ReminderSettingsOut`, `ReminderSettingsIn`, `ReminderPauseIn`, the new `RentAccountOut` fields, the `rent`
  category and target), and `rentAccountFixture` with the three new fields.

- [ ] **Step 1: Write the failing tests**

Apply in this order.

New file `backend/tests/integration/test_rent_reminders_job.py`:

```python
import argparse
import asyncio
import json
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app import cli
from app.core.config import Settings
from app.notifications.service import deliver_in
from app.rent.reminder_job import ReminderJob, remind_agency
from app.viewings.rules import LONDON, london_today
from tests.factories import (
    add_tenancy_tenant,
    audit_rows,
    create_agency,
    create_membership,
    create_property,
    create_reminder_settings,
    create_rent_account,
    create_rent_entry,
    create_tenancy,
    create_user,
    set_user_erased,
)
from tests.fakes import FakeEmailSender
from tests.integration.test_messages_erasure_retention import _one

pytestmark = pytest.mark.integration
TODAY = london_today()


async def _world(engine: AsyncEngine, **settings: Any) -> dict[str, Any]:
    """A workspace with reminders on (counted from long ago unless `enabled_on` is given)
    and the staff member who sets up tracking."""
    agency = await create_agency(engine)
    staff = await create_user(engine, sub=f"sub-{uuid4()}")
    await create_membership(engine, agency, staff, "agency_staff")
    if settings.pop("reminders", True):
        await create_reminder_settings(engine, agency, staff, **settings)
    return {"agency": agency, "staff": staff, "outbox": FakeEmailSender()}


async def _tenant(
    engine: AsyncEngine, w: dict[str, Any], tenancy: UUID, *, lead: bool = False
) -> UUID:
    user = await create_user(
        engine, sub=f"sub-{uuid4()}", email=f"t-{uuid4().hex[:8]}@example.test"
    )
    await create_membership(engine, w["agency"], user, "tenant")
    await add_tenancy_tenant(engine, w["agency"], tenancy, user_id=user, is_lead=lead)
    return user


async def _tenancy(
    engine: AsyncEngine,
    w: dict[str, Any],
    dues: list[date],
    *,
    tracked_since: datetime | None = None,
    tenant: bool = True,
) -> dict[str, Any]:
    """An active tenancy tracked since `tracked_since` (90 days ago by default) with one live
    charge per due date and, by default, one current tenant."""
    tenancy = await create_tenancy(
        engine,
        w["agency"],
        await create_property(engine, w["agency"]),
        status="active",
        start_date=TODAY - timedelta(days=400),
    )
    await create_rent_account(
        engine, w["agency"], tenancy, w["staff"], first_due_on=TODAY - timedelta(days=400)
    )
    since = tracked_since or datetime.now(UTC) - timedelta(days=90)
    await _one(
        engine,
        w["agency"],
        "UPDATE rent_accounts SET created_at = :c WHERE tenancy_id = :t RETURNING tenancy_id",
        c=since,
        t=tenancy,
    )
    charges = {
        due: await create_rent_entry(
            engine, w["agency"], tenancy, None, kind="charge", effective_on=due
        )
        for due in dues
    }
    out: dict[str, Any] = {"tenancy": tenancy, "charges": charges}
    if tenant:
        out["tenant"] = await _tenant(engine, w, tenancy, lead=True)
    return out


def _noon(day: date) -> datetime:
    return datetime.combine(day, time(12), tzinfo=LONDON)


async def _run(engine: AsyncEngine, w: dict[str, Any], now: datetime) -> ReminderJob:
    """The job for this workspace only (the test database is shared), then its emails."""
    async with AsyncSession(engine) as db:
        async with db.begin():
            done = await remind_agency(db, w["agency"], now=now)
        await deliver_in(db, w["agency"], w["outbox"], "http://test", done.pending)
    return done.job


async def _types(engine: AsyncEngine, w: dict[str, Any], user: UUID) -> list[str]:
    rows = await _one(
        engine,
        w["agency"],
        "SELECT type FROM notifications WHERE recipient_user_id = :u ORDER BY created_at, type",
        u=user,
    )
    return [r[0] for r in rows]


async def _kinds(engine: AsyncEngine, w: dict[str, Any], charge: UUID) -> set[str]:
    rows = await _one(
        engine, w["agency"], "SELECT kind FROM rent_reminders WHERE entry_id = :e", e=charge
    )
    return {r[0] for r in rows}


async def _log(engine: AsyncEngine, w: dict[str, Any], user: UUID) -> list[str]:
    rows = await _one(
        engine,
        w["agency"],
        "SELECT status FROM notification_log WHERE recipient_user_id = :u ORDER BY created_at",
        u=user,
    )
    return [r[0] for r in rows]


async def test_each_reminder_goes_once_at_its_time_and_the_managing_side_is_alerted_once(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    w = await _world(migrator_engine)
    due = TODAY + timedelta(days=10)
    t = await _tenancy(migrator_engine, w, [due])
    sent = []
    for offset in (-4, -3, -3, 2, 3, 3, 13, 14, 15, 31, 40):
        job = await _run(app_engine, w, _noon(due + timedelta(days=offset)))
        sent.append((offset, job.reminders_sent, job.alerts))
    assert [s for s in sent if s[1] or s[2]] == [(-3, 1, 0), (3, 1, 1), (14, 1, 0)]
    assert await _types(migrator_engine, w, t["tenant"]) == [
        "rent.due_soon",
        "rent.unpaid",
        "rent.unpaid",
    ]
    assert await _types(migrator_engine, w, w["staff"]) == ["rent.arrears"]
    assert await _kinds(migrator_engine, w, t["charges"][due]) == {
        "before",
        "after",
        "final",
        "alert",
    }
    emails = w["outbox"].sent
    assert [e.type for e in emails] == ["rent.due_soon", "rent.unpaid", "rent.unpaid"]
    assert all("£" not in e.text and str(due.day) not in e.subject for e in emails)
    assert await _log(migrator_engine, w, t["tenant"]) == ["sent", "sent", "sent"]
    audits = await audit_rows(migrator_engine, w["agency"], "rent.reminders")
    assert [a["metadata"] for a in audits] == [
        {"reminders_sent": 1, "alerts": 0, "tenancies": 1},
        {"reminders_sent": 1, "alerts": 1, "tenancies": 1},
        {"reminders_sent": 1, "alerts": 0, "tenancies": 1},
    ]


async def test_nothing_for_a_charge_covered_reversed_or_due_before_tracking_or_reminders(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    w = await _world(migrator_engine, after_days=1, enabled_on=TODAY - timedelta(days=1))
    soon, yesterday, old = (
        TODAY + timedelta(days=3),
        TODAY - timedelta(days=1),
        TODAY - timedelta(days=5),
    )
    paid = await _tenancy(migrator_engine, w, [soon])
    await create_rent_entry(migrator_engine, w["agency"], paid["tenancy"], w["staff"])
    ahead = await _tenancy(migrator_engine, w, [soon])
    await create_rent_entry(
        migrator_engine, w["agency"], ahead["tenancy"], w["staff"], kind="opening_credit"
    )
    part = await _tenancy(migrator_engine, w, [soon])
    await create_rent_entry(
        migrator_engine, w["agency"], part["tenancy"], w["staff"], amount_pence=1000_00
    )
    reversed_ = await _tenancy(migrator_engine, w, [soon])
    await _one(
        migrator_engine,
        w["agency"],
        "UPDATE rent_entries SET reversed_at = now(), reversed_by = :s, "
        "reversal_reason = 'Wrong date' WHERE id = :c RETURNING id",
        s=w["staff"],
        c=reversed_["charges"][soon],
    )
    # Old arrears from before reminders were turned on: no flood on the first run.
    arrears = await _tenancy(migrator_engine, w, [old])
    # Tracking set up today with a charge dated yesterday: due before tracking was set up.
    backdated = await _tenancy(migrator_engine, w, [yesterday], tracked_since=datetime.now(UTC))
    control = await _tenancy(migrator_engine, w, [yesterday])

    job = await _run(app_engine, w, datetime.now(UTC))
    assert (job.reminders_sent, job.alerts) == (2, 1)
    assert await _types(migrator_engine, w, part["tenant"]) == ["rent.due_soon"]
    assert await _types(migrator_engine, w, control["tenant"]) == ["rent.unpaid"]
    for quiet in (paid, ahead, reversed_, arrears, backdated):
        assert await _types(migrator_engine, w, quiet["tenant"]) == []


async def test_paused_ended_off_and_people_who_are_not_current_tenants_get_nothing(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    w = await _world(migrator_engine)
    late = TODAY - timedelta(days=4)
    paused = await _tenancy(migrator_engine, w, [late])
    await _one(
        migrator_engine,
        w["agency"],
        "UPDATE rent_accounts SET reminders_paused_at = now(), reminders_paused_by = :s "
        "WHERE tenancy_id = :t RETURNING tenancy_id",
        s=w["staff"],
        t=paused["tenancy"],
    )
    ended = await _tenancy(migrator_engine, w, [late])
    await _one(
        migrator_engine,
        w["agency"],
        "UPDATE tenancies SET status = 'ended', ended_on = :e, end_reason = 'other' "
        "WHERE id = :t RETURNING id",
        e=TODAY,
        t=ended["tenancy"],
    )
    household = await _tenancy(migrator_engine, w, [late])
    erased = await _tenant(migrator_engine, w, household["tenancy"])
    await set_user_erased(migrator_engine, erased)
    removed = await _tenant(migrator_engine, w, household["tenancy"])
    await _one(
        migrator_engine,
        w["agency"],
        "UPDATE memberships SET status = 'removed' WHERE user_id = :u RETURNING id",
        u=removed,
    )
    await add_tenancy_tenant(
        migrator_engine,
        w["agency"],
        household["tenancy"],
        invite_full_name="Ivy Invited",
        invite_email="ivy@example.test",
    )
    # On the tenancy, but a tenant of another workspace only.
    elsewhere = await create_user(migrator_engine, sub=f"sub-{uuid4()}")
    await create_membership(
        migrator_engine, await create_agency(migrator_engine), elsewhere, "tenant"
    )
    await add_tenancy_tenant(migrator_engine, w["agency"], household["tenancy"], user_id=elsewhere)
    # A landlord of the workspace gets nothing either.
    landlord = await create_user(migrator_engine, sub=f"sub-{uuid4()}")
    await create_membership(migrator_engine, w["agency"], landlord, "landlord")

    job = await _run(app_engine, w, datetime.now(UTC))
    assert job.reminders_sent == 1
    assert await _types(migrator_engine, w, household["tenant"]) == ["rent.unpaid"]
    for user in (paused["tenant"], ended["tenant"], erased, removed, elsewhere, landlord):
        assert await _types(migrator_engine, w, user) == []
    assert [e.to for e in w["outbox"].sent] == [
        (
            await _one(
                migrator_engine,
                w["agency"],
                "SELECT email FROM users WHERE id = :u",
                u=household["tenant"],
            )
        )[0][0]
    ]
    [(recipients,)] = await _one(
        migrator_engine,
        w["agency"],
        "SELECT recipients FROM rent_reminders WHERE entry_id = :e AND kind = 'after'",
        e=household["charges"][late],
    )
    assert recipients == 1

    # Reminders off for the workspace, or never set up: nothing at all.
    for settings in ({"enabled": False}, {"reminders": False}):
        quiet = await _world(migrator_engine, **settings)
        t = await _tenancy(migrator_engine, quiet, [late])
        assert await _run(app_engine, quiet, datetime.now(UTC)) == ReminderJob()
        assert await _types(migrator_engine, quiet, t["tenant"]) == []


async def test_an_opted_out_tenant_keeps_the_in_app_entry_and_a_failed_email_is_not_retried(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    w = await _world(migrator_engine)
    late = TODAY - timedelta(days=3)
    opted_out = await _tenancy(migrator_engine, w, [late])
    await _one(
        migrator_engine,
        w["agency"],
        "INSERT INTO notification_preferences (user_id, category, email_enabled) "
        "VALUES (:u, 'rent', false) RETURNING user_id",
        u=opted_out["tenant"],
    )
    await _run(app_engine, w, datetime.now(UTC))
    assert await _types(migrator_engine, w, opted_out["tenant"]) == ["rent.unpaid"]
    assert await _log(migrator_engine, w, opted_out["tenant"]) == ["suppressed"]
    assert w["outbox"].sent == []

    failing = await _tenancy(migrator_engine, w, [late])
    w["outbox"].fail_next = 1
    await _run(app_engine, w, datetime.now(UTC))
    assert await _log(migrator_engine, w, failing["tenant"]) == ["failed"]
    # The next run (the same day or later) sends nothing again: at most once.
    for days in (0, 1, 2):
        await _run(app_engine, w, datetime.now(UTC) + timedelta(days=days))
    assert await _types(migrator_engine, w, failing["tenant"]) == ["rent.unpaid"]
    assert await _log(migrator_engine, w, failing["tenant"]) == ["failed"]
    assert w["outbox"].sent == []


async def test_after_missed_runs_only_the_latest_reminder_goes_and_one_message_per_run(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    w = await _world(migrator_engine)
    missed = TODAY - timedelta(days=20)
    too_old = TODAY - timedelta(days=31)
    t = await _tenancy(migrator_engine, w, [missed])
    old = await _tenancy(migrator_engine, w, [too_old])
    weekly = await _tenancy(
        migrator_engine,
        w,
        [TODAY - timedelta(days=17), TODAY - timedelta(days=10), TODAY - timedelta(days=4)],
    )
    job = await _run(app_engine, w, datetime.now(UTC))
    assert await _kinds(migrator_engine, w, t["charges"][missed]) == {"final", "alert"}
    assert await _kinds(migrator_engine, w, old["charges"][too_old]) == set()
    assert [await _kinds(migrator_engine, w, c) for c in weekly["charges"].values()] == [
        {"final", "alert"},
        {"after", "alert"},
        {"after", "alert"},
    ]
    # One message per kind per run, however many charges it covers.
    assert await _types(migrator_engine, w, weekly["tenant"]) == ["rent.unpaid"]
    assert await _types(migrator_engine, w, w["staff"]) == ["rent.arrears", "rent.arrears"]
    assert await _types(migrator_engine, w, old["tenant"]) == []
    assert (job.reminders_sent, job.alerts) == (4, 4)


async def test_the_alert_goes_to_every_manager_once_the_person_who_set_up_has_left(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    w = await _world(migrator_engine)
    t = await _tenancy(migrator_engine, w, [TODAY - timedelta(days=3)])
    admin = await create_user(migrator_engine, sub=f"sub-{uuid4()}")
    await create_membership(migrator_engine, w["agency"], admin, "agency_admin")
    other_staff = await create_user(migrator_engine, sub=f"sub-{uuid4()}")
    await create_membership(migrator_engine, w["agency"], other_staff, "agency_staff")
    await _one(
        migrator_engine,
        w["agency"],
        "UPDATE memberships SET status = 'removed' WHERE user_id = :u RETURNING id",
        u=w["staff"],
    )
    await _run(app_engine, w, datetime.now(UTC))
    assert await _types(migrator_engine, w, w["staff"]) == []
    for manager in (admin, other_staff):
        assert await _types(migrator_engine, w, manager) == ["rent.arrears"]
    assert await _types(migrator_engine, w, t["tenant"]) == ["rent.unpaid"]
    assert w["outbox"].sent[0].type == "rent.unpaid" and len(w["outbox"].sent) == 1


@pytest.mark.parametrize(
    ("due", "now", "stage"),
    [
        # Summer (BST): 23:30 UTC is already the next day in London.
        (date(2027, 7, 10), datetime(2027, 7, 6, 23, 30, tzinfo=UTC), "before"),
        (date(2027, 7, 10), datetime(2027, 7, 6, 22, 30, tzinfo=UTC), None),
        # Winter (GMT): London and UTC agree.
        (date(2027, 1, 10), datetime(2027, 1, 6, 23, 30, tzinfo=UTC), None),
        (date(2027, 1, 10), datetime(2027, 1, 7, 0, 30, tzinfo=UTC), "before"),
    ],
)
async def test_days_are_counted_in_london(
    app_engine: AsyncEngine,
    migrator_engine: AsyncEngine,
    due: date,
    now: datetime,
    stage: str | None,
) -> None:
    w = await _world(migrator_engine)
    t = await _tenancy(migrator_engine, w, [due])
    await _run(app_engine, w, now)
    assert await _kinds(migrator_engine, w, t["charges"][due]) == ({stage} if stage else set())


async def test_two_runs_at_once_send_each_reminder_once(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    w = await _world(migrator_engine)
    t = await _tenancy(migrator_engine, w, [TODAY - timedelta(days=3)])
    first, second = await asyncio.gather(
        _run(app_engine, w, datetime.now(UTC)), _run(app_engine, w, datetime.now(UTC))
    )
    assert first.reminders_sent + second.reminders_sent == 1
    assert first.alerts + second.alerts == 1
    assert await _types(migrator_engine, w, t["tenant"]) == ["rent.unpaid"]
    assert len(w["outbox"].sent) == 1


async def test_the_daily_command_sends_reminders_after_creating_the_charges(
    migrator_engine: AsyncEngine, settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    """Through `purge-applications`: the `rent` family creates today's charge + 3 days (the
    tenancy is tracked from long ago and charged up to yesterday), then `rent-reminders`
    reminds about it."""
    w = await _world(migrator_engine)
    due = TODAY + timedelta(days=3)
    tenancy = await create_tenancy(
        migrator_engine,
        w["agency"],
        await create_property(migrator_engine, w["agency"]),
        status="active",
        start_date=due - timedelta(days=7 * 20),
        rent_frequency="weekly",
    )
    await create_rent_account(
        migrator_engine,
        w["agency"],
        tenancy,
        w["staff"],
        first_due_on=due,
        charged_through=None,
    )
    await _one(
        migrator_engine,
        w["agency"],
        "UPDATE rent_accounts SET created_at = now() - interval '30 days' "
        "WHERE tenancy_id = :t RETURNING tenancy_id",
        t=tenancy,
    )
    tenant = await _tenant(migrator_engine, w, tenancy, lead=True)
    await cli._run(argparse.Namespace(command="purge-applications"), settings, email=w["outbox"])
    out = json.loads(capsys.readouterr().out)
    assert out["rent_reminders_sent"] >= 1
    assert await _types(migrator_engine, w, tenant) == ["rent.due_soon"]
    [(email,)] = await _one(
        migrator_engine, w["agency"], "SELECT email FROM users WHERE id = :u", u=tenant
    )
    assert [e.type for e in w["outbox"].sent if e.to == email] == ["rent.due_soon"]
```

Diff for `backend/tests/integration/test_retention.py`:

```diff
diff --git a/backend/tests/integration/test_retention.py b/backend/tests/integration/test_retention.py
index 5dab2d8..762a1c9 100644
--- a/backend/tests/integration/test_retention.py
+++ b/backend/tests/integration/test_retention.py
@@ -244,6 +244,8 @@ async def test_cli_purge_applications_runs_as_app_user(
         "unused_inspection_files_purged": 0,
         "rent_charges_created": 0,
         "rent_accounts_purged": 0,
+        "rent_reminders_sent": 0,
+        "rent_alerts": 0,
         "report_ip_hashes_cleared": 0,
         "reports_deleted": 0,
     }
```

Diff for `backend/tests/integration/test_marketplace_reports.py`:

```diff
diff --git a/backend/tests/integration/test_marketplace_reports.py b/backend/tests/integration/test_marketplace_reports.py
index b412997..2ab78c6 100644
--- a/backend/tests/integration/test_marketplace_reports.py
+++ b/backend/tests/integration/test_marketplace_reports.py
@@ -237,6 +237,8 @@ async def test_the_daily_purge_command_also_purges_reports(
         "unused_inspection_files_purged",
         "rent_charges_created",
         "rent_accounts_purged",
+        "rent_reminders_sent",
+        "rent_alerts",
         "report_ip_hashes_cleared",
         "reports_deleted",
     }
```

- [ ] **Step 2: Run them and see them fail**

```bash
cd backend
uv run pytest -q tests/integration/test_rent_reminders_job.py tests/integration/test_retention.py tests/integration/test_marketplace_reports.py
```

Expected: collection error `ModuleNotFoundError: No module named 'app.rent.reminder_job'`; with that file left out, the retention and report tests fail on the two missing output keys.

- [ ] **Step 3: Implement**

Apply in this order.

New file `backend/app/rent/reminder_job.py`:

```python
"""The `rent-reminders` family of the daily `purge-applications` job (spec 6b, section 5). It
runs after the `rent` family has created the day's charges.

For each workspace with reminders on, in one transaction: every active, tracked, unpaused
tenancy with a live charge in reach is locked in the house order (property share, tenancy
share, rent account update) and read again under the locks, so a payment recorded at the same
moment is either seen or waits. Each charge gets the latest reminder that applies today (see
`app.rent.reminders`) while it is not fully covered, recorded in `rent_reminders` (unique per
charge and kind, so two runs never send one twice). The tenancy's current tenants get one
in-app entry and one email per kind per run, however many charges it covers; the managing
side gets one in-app alert per charge the first time it is reminded after its due date.

The emails go after the workspace's transaction commits, each logged in `notification_log`
(`sent`, `failed`, `suppressed` or `skipped`). A failed email is not tried again: the
reminder is recorded and the in-app entry stays, so nobody gets the same email twice.
"Today" is the date in Europe/London. Audit rows hold counts only."""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from uuid import UUID

from sqlalchemy import exists, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.access.models import Agency
from app.cases.retention import _audit_counts
from app.core.db import set_db_scope
from app.core.email import EmailSender
from app.core.maintenance import each_agency, raise_if_failed
from app.notifications.service import PendingEmail, deliver_in, notify_in
from app.rent import notify
from app.rent import repository as repo
from app.rent.ledger import LedgerEntry
from app.rent.models import (
    ALERT,
    MAX_REMINDER_AGE_DAYS,
    RentAccount,
    RentEntry,
    RentReminder,
    RentReminderSettings,
)
from app.rent.reminders import Timings, eligible, reminder_to_send, still_owed
from app.tenancies.models import Tenancy
from app.viewings.rules import london_today


@dataclass
class ReminderJob:
    reminders_sent: int = 0  # charge reminders recorded (each to every current tenant)
    alerts: int = 0  # managing-side alerts recorded

    def add(self, other: "ReminderJob") -> None:
        self.reminders_sent += other.reminders_sent
        self.alerts += other.alerts


@dataclass
class AgencyReminders:
    job: ReminderJob = field(default_factory=ReminderJob)
    pending: list[PendingEmail] = field(default_factory=list)


@dataclass(frozen=True)
class JobSettings:
    timings: Timings
    enabled_on: date
    contact: str


async def _settings(db: AsyncSession, agency_id: UUID) -> JobSettings | None:
    """The workspace's settings, held (share) for the run so a change waits for it."""
    row = (
        await db.execute(
            select(RentReminderSettings, Agency.kind)
            .join(Agency, Agency.id == RentReminderSettings.agency_id)
            .where(RentReminderSettings.agency_id == agency_id)
            .with_for_update(read=True, of=RentReminderSettings)
        )
    ).one_or_none()
    if row is None or not row[0].enabled or row[0].enabled_on is None:
        return None
    s = row[0]
    return JobSettings(
        Timings(s.before_days, s.after_days, s.final_days),
        s.enabled_on,
        notify.contact_for(row[1]),
    )


async def _candidates(db: AsyncSession, today: date, settings: JobSettings) -> list[UUID]:
    """Tenancies that may have a charge to remind about (checked again under the locks)."""
    earliest = max(today - timedelta(days=MAX_REMINDER_AGE_DAYS), settings.enabled_on)
    latest = today + timedelta(days=settings.timings.before_days)
    in_reach = exists().where(
        RentEntry.tenancy_id == RentAccount.tenancy_id,
        RentEntry.kind == "charge",
        RentEntry.reversed_at.is_(None),
        RentEntry.effective_on >= earliest,
        RentEntry.effective_on <= latest,
    )
    stmt = (
        select(RentAccount.tenancy_id)
        .join(Tenancy, Tenancy.id == RentAccount.tenancy_id)
        .where(
            RentAccount.purged_at.is_(None),
            RentAccount.reminders_paused_at.is_(None),
            Tenancy.status == "active",
            in_reach,
        )
        .order_by(RentAccount.tenancy_id)
    )
    return list((await db.execute(stmt)).scalars())


async def _record(db: AsyncSession, agency_id: UUID, entry_id: UUID, kind: str, n: int) -> bool:
    """Record one reminder; False when it was already recorded (another run got there)."""
    done = await db.execute(
        pg_insert(RentReminder)
        .values(agency_id=agency_id, entry_id=entry_id, kind=kind, recipients=n)
        .on_conflict_do_nothing(index_elements=["entry_id", "kind"])
        .returning(RentReminder.id)
    )
    return done.first() is not None


async def remind_tenancy(
    db: AsyncSession, agency_id: UUID, tenancy_id: UUID, *, today: date, settings: JobSettings
) -> AgencyReminders:
    """One tenancy's reminders, with its locks held."""
    out = AgencyReminders()
    found = await repo.tenancy_facts(db, tenancy_id)
    if found is None:
        return out
    await repo.lock_property(db, found.property_id)
    tenancy = await repo.tenancy_facts(db, tenancy_id, lock="share")
    account = await repo.get_account(db, tenancy_id, for_update=True)
    if (
        tenancy is None
        or account is None
        or account.purged
        or account.reminders_paused
        or tenancy.status != "active"
    ):
        return out
    created_at, set_up_by = (
        await db.execute(
            select(RentAccount.created_at, RentAccount.created_by).where(
                RentAccount.tenancy_id == tenancy_id
            )
        )
    ).one()
    tracked_from = london_today(created_at)
    rows = await repo.entries(db, tenancy_id)
    ledger = [
        LedgerEntry(
            r.id, r.kind, r.amount_pence, r.effective_on, r.created_at, r.reversed_at is not None
        )
        for r in rows
    ]
    charges = [r for r in rows if r.kind == "charge" and r.reversed_at is None]
    sent: dict[UUID, set[str]] = defaultdict(set)
    if charges:
        recorded = await db.execute(
            select(RentReminder.entry_id, RentReminder.kind).where(
                RentReminder.entry_id.in_([c.id for c in charges])
            )
        )
        for entry_id, kind in recorded:
            sent[entry_id].add(kind)
    due: dict[str, list[UUID]] = defaultdict(list)
    for charge in charges:
        if not eligible(
            charge.effective_on, tracked_from=tracked_from, reminders_from=settings.enabled_on
        ):
            continue
        stage = reminder_to_send(charge.effective_on, today, settings.timings, sent=sent[charge.id])
        if stage is not None and still_owed(ledger, charge.id, today):
            due[stage].append(charge.id)
    if not due:
        return out
    tenants = await notify.current_tenants(db, agency_id, tenancy_id)
    soon = [
        c for c in due.get("before", []) if await _record(db, agency_id, c, "before", len(tenants))
    ]
    late: list[UUID] = []
    for after in ("after", "final"):
        late += [
            c for c in due.get(after, []) if await _record(db, agency_id, c, after, len(tenants))
        ]
    out.job.reminders_sent = len(soon) + len(late)
    for type_, covered in ((notify.DUE_SOON, soon), (notify.UNPAID, late)):
        if covered:
            out.pending += await notify_in(
                db,
                agency_id,
                tenants,
                type_,
                notify.CATEGORY,
                notify.TARGET,
                tenancy_id,
                entry_ids=",".join(str(c) for c in covered),
                contact=settings.contact,
            )
    if late:
        managers = await notify.alert_recipients(db, agency_id, set_up_by)
        alerted = [c for c in late if await _record(db, agency_id, c, ALERT, len(managers))]
        out.job.alerts = len(alerted)
        if alerted:
            await notify_in(
                db,
                agency_id,
                managers,
                notify.ARREARS,
                notify.CATEGORY,
                notify.TARGET,
                tenancy_id,
                email_to=set(),  # in the app only (spec 5)
            )
    return out


async def remind_agency(db: AsyncSession, agency_id: UUID, *, now: datetime) -> AgencyReminders:
    """One workspace's reminders, in the caller's transaction; the emails are returned to be
    sent after it commits."""
    await set_db_scope(db, agency_id=agency_id)
    out = AgencyReminders()
    settings = await _settings(db, agency_id)
    if settings is None:
        return out
    today = london_today(now)
    tenancies = 0
    for tenancy_id in await _candidates(db, today, settings):
        done = await remind_tenancy(db, agency_id, tenancy_id, today=today, settings=settings)
        out.job.add(done.job)
        out.pending += done.pending
        tenancies += 1 if done.job.reminders_sent or done.job.alerts else 0
    if out.job.reminders_sent or out.job.alerts:
        await _audit_counts(
            db,
            agency_id,
            "rent.reminders",
            reminders_sent=out.job.reminders_sent,
            alerts=out.job.alerts,
            tenancies=tenancies,
        )
    return out


async def run_reminders(
    engine: AsyncEngine, sender: EmailSender, app_url: str, *, now: datetime | None = None
) -> ReminderJob:
    """One transaction per workspace, then its emails; returns the totals. Raises
    `PurgeIncomplete` (after the other workspaces ran) if any workspace failed."""
    moment = now or datetime.now(UTC)

    async def work(db: AsyncSession, agency_id: UUID) -> AgencyReminders:
        return await remind_agency(db, agency_id, now=moment)

    done, failed = await each_agency(engine, "rent-reminders", work)
    total = ReminderJob()
    for agency_id, result in done:
        total.add(result.job)
        if result.pending:
            async with AsyncSession(engine) as db:
                await deliver_in(db, agency_id, sender, app_url, result.pending)
    raise_if_failed("rent-reminders", total, failed)
    return total
```

Diff for `backend/app/cli.py`:

```diff
diff --git a/backend/app/cli.py b/backend/app/cli.py
index a41b1fc..3ce1fb1 100644
--- a/backend/app/cli.py
+++ b/backend/app/cli.py
@@ -23,6 +23,7 @@ from app.cases.retention import CasePurge, purge_cases
 from app.core.config import Settings, get_settings
 from app.core.db import set_db_scope
 from app.core.documents import DocumentStore, S3DocumentStore
+from app.core.email import EmailSender, build_email_sender
 from app.core.maintenance import PurgeIncomplete
 from app.inspections.retention import InspectionPurge, purge_inspections
 from app.marketplace.operators import (
@@ -38,6 +39,7 @@ from app.messages.retention import MessagePurge, purge_messages
 from app.people.erasure import RetryRefused, retry_erasure_disable
 from app.people.retention import purge_applications, purge_viewings
 from app.rent.daily import RentJob, run_rent
+from app.rent.reminder_job import ReminderJob, run_reminders
 
 log = logging.getLogger(__name__)
 T = TypeVar("T")
@@ -151,7 +153,12 @@ async def _family(job: str, empty: T, failed: list[str], run: Awaitable[T]) -> T
         return empty
 
 
-async def _purge(settings: Settings, engine: AsyncEngine, documents: DocumentStore | None) -> None:
+async def _purge(
+    settings: Settings,
+    engine: AsyncEngine,
+    documents: DocumentStore | None,
+    email: EmailSender | None = None,
+) -> None:
     failed: list[str] = []
     days = settings.application_retention_days
     # A hung purge must exit non-zero: the scheduler only alarms on stopped tasks.
@@ -209,6 +216,13 @@ async def _purge(settings: Settings, engine: AsyncEngine, documents: DocumentSto
         rent = await _family(
             "rent", RentJob(), failed, run_rent(engine, years=settings.rent_retention_years)
         )
+        # Rent reminders (spec 6b): after the day's charges exist.
+        reminders = await _family(
+            "rent-reminders",
+            ReminderJob(),
+            failed,
+            run_reminders(engine, email or build_email_sender(settings), settings.app_base_url),
+        )
     print(
         json.dumps(
             {
@@ -226,6 +240,8 @@ async def _purge(settings: Settings, engine: AsyncEngine, documents: DocumentSto
                 "unused_inspection_files_purged": inspections.unused_files,
                 "rent_charges_created": rent.charges_created,
                 "rent_accounts_purged": rent.accounts_purged,
+                "rent_reminders_sent": reminders.reminders_sent,
+                "rent_alerts": reminders.alerts,
                 "report_ip_hashes_cleared": reports.ip_hashes_cleared,
                 "reports_deleted": reports.reports_deleted,
             }
@@ -240,6 +256,7 @@ async def _run(
     settings: Settings,
     idp: IdentityProvider | None = None,
     documents: DocumentStore | None = None,
+    email: EmailSender | None = None,
 ) -> None:
     url = (
         settings.database_url
@@ -270,7 +287,7 @@ async def _run(
                 )
             print(json.dumps({"user_id": str(args.user_id), "disabled": True}))
         elif args.command == "purge-applications":
-            await _purge(settings, engine, documents)
+            await _purge(settings, engine, documents, email)
         elif args.command == "rebuild-marketplace":
             print(json.dumps((await rebuild_marketplace(engine)).as_dict()))
         elif args.command == "import-postcodes":
```

- [ ] **Step 4: Regenerate the client types and update the frontend fixture**

Never edit the generated files by hand. Then add the three new fields to the rent fixture, or the frontend typecheck fails.

```bash
export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"
(cd backend && uv run python -m app.cli export-openapi --out ../frontend/openapi.json) && (cd frontend && npm run gen:api) && (cd public-site && npm run gen:api)
```

Diff for `frontend/src/test/fixtures.ts`:

```diff
diff --git a/frontend/src/test/fixtures.ts b/frontend/src/test/fixtures.ts
index 00a571e..ba11eab 100644
--- a/frontend/src/test/fixtures.ts
+++ b/frontend/src/test/fixtures.ts
@@ -1002,6 +1002,9 @@ export function rentAccountFixture(overrides: Partial<Schemas["RentAccountOut"]>
     can_set_up: false,
     can_change_setup: false,
     can_record: true,
+    reminders_paused: false,
+    reminders_pause_note: "",
+    can_pause: true,
     ...overrides,
   };
 }
```

- [ ] **Step 5: Run the gate**

```bash
cd backend
uv run ruff check . && uv run ruff format --check . && uv run mypy app
uv run pytest -q --deselect tests/integration/test_deps.py::test_rotated_token_is_saved_even_if_the_request_is_cancelled
cd ../frontend && npm run lint && npm run typecheck && npm test
cd ../public-site && npm run lint && npm run typecheck && npm test
```

Expected: all checks pass; the backend suite passes (1,665 passed, 1 deselected at the end of this task in the verification run), the frontend 537 tests and the site's tests pass.

- [ ] **Step 6: Commit**

```bash
git add backend/app/cli.py backend/app/rent/reminder_job.py backend/tests/integration/test_marketplace_reports.py backend/tests/integration/test_rent_reminders_job.py backend/tests/integration/test_retention.py frontend/openapi.json frontend/src/api/schema.d.ts frontend/src/test/fixtures.ts public-site/src/api/schema.d.ts
git commit -m "feat(rent): daily rent reminders and regenerated client types" \
  --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```
