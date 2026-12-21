# Rent tracking (Sub-project 6a) Part 01: Backend foundation

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Read `2026-12-21-rent-00-overview.md` first: its Global Constraints, decisions and shared contracts apply to every task here.

**Spec:** `docs/superpowers/specs/2026-12-21-rent-and-money-design.md` (binding; part 6a only).

### Task B-1: Migration 0019, models, permissions and factories

Migration `0019_rent` (revision `"0019"`, down revision `"0018"`) creates `rent_accounts` (one per tenancy, primary key
`(agency_id, tenancy_id)`, `first_due_on`, `charged_through`, `created_by`, `created_at`, `updated_at`, `purged_at`) and
`rent_entries` (the ledger), both with row-level security enabled and forced, composite foreign keys to the tenancy, column
grants and no `DELETE` for the runtime role. Checks keep each kind's columns consistent (only payments have a method and a
receipt number; payments, debits and credits need a `request_key` and `created_by`; debits and credits need a note). Partial
unique indexes allow one live charge per due date and one live opening entry per tenancy (a reversed charge frees its date, so
a changed setup can create it again) and unique receipt numbers per workspace. Guard triggers make an entry immutable except
the one-time reversal and the retention blanking, freeze purged rows, and stop `first_due_on` changing once any payment exists.
The record counters gain the kind `receipt` (`RCT-00012`) and permissions 44 `rent.view` and 45 `rent.manage` are granted as
in spec section 3. The ORM models, the factories every later backend task uses, and the database tests complete the task.

**Files:**

- Modify: `backend/app/cases/models.py`
- Modify: `backend/app/models_registry.py`
- Create: `backend/app/rent/__init__.py`
- Create: `backend/app/rent/models.py`
- Create: `backend/migrations/versions/0019_rent.py`
- Modify: `backend/tests/factories.py`
- Modify: `backend/tests/integration/test_access_schema.py`
- Modify: `backend/tests/integration/test_auth_routes.py`
- Modify: `backend/tests/integration/test_reference_data.py`
- Create: `backend/tests/integration/test_rent_schema.py`

**Interfaces:**

- Consumes: `app.cases.counters.next_reference(db, agency_id, kind) -> int` and `format_reference(kind, number) -> str`;
  `tests.factories._scoped`, `_next_reference`; `tests.rls_helpers.assert_agency_isolated`, `assert_write_rejected`,
  `forced_rls_tables`.
- Produces: `app.rent.models`: `RentAccount`, `RentEntry`; constants `ENTRY_KINDS`, `DEBIT_KINDS`, `CREDIT_KINDS`,
  `OPENING_KINDS`, `ADJUSTMENT_KINDS = ("debit", "credit")`, `METHODS`, `TRACKABLE_STATUSES = ("active", "ended")`,
  `MAX_AMOUNT_PENCE = 100_000_000`, `MAX_REFERENCE = 100`, `MAX_NOTE = 500`, `CHARGE_HORIZON_DAYS = 35`, `SETUP_AHEAD_DAYS = 366`.
- Produces: `app.cases.models.REFERENCE_PREFIXES["receipt"] == "RCT"`.
- Produces: `tests.factories.create_rent_account(engine, agency_id, tenancy_id, created_by, *, first_due_on=None, charged_through=None) -> None`
  and `create_rent_entry(engine, agency_id, tenancy_id, created_by, *, kind="payment", amount_pence=185000, effective_on=None, method=None, reference="", note="", created_at=None, reversed_at=None, reversal_reason="") -> UUID`.

- [ ] **Step 1: Write the tests**

Diff for `backend/tests/factories.py`:

````diff
diff --git a/backend/tests/factories.py b/backend/tests/factories.py
index a367451..b0bdeb5 100644
--- a/backend/tests/factories.py
+++ b/backend/tests/factories.py
@@ -1523,3 +1523,89 @@ async def create_inspection_plan(
                 "by": updated_by,
             },
         )
+
+
+# ---- Rent (sub-project 6a) ----
+
+
+async def create_rent_account(
+    engine: AsyncEngine,
+    agency_id: UUID,
+    tenancy_id: UUID,
+    created_by: UUID,
+    *,
+    first_due_on: date | None = None,
+    charged_through: date | None = None,
+) -> None:
+    """A rent account with no entries (the setup and the job create charges; tests add the
+    entries they need with `create_rent_entry`)."""
+    async with engine.begin() as conn:
+        await _scoped(conn, agency_id)
+        await conn.execute(
+            text(
+                "INSERT INTO rent_accounts (agency_id, tenancy_id, first_due_on, charged_through, "
+                "created_by) VALUES (:a, :t, :f, :c, :by)"
+            ),
+            {
+                "a": agency_id,
+                "t": tenancy_id,
+                "f": first_due_on or date.today(),
+                "c": charged_through,
+                "by": created_by,
+            },
+        )
+
+
+async def create_rent_entry(
+    engine: AsyncEngine,
+    agency_id: UUID,
+    tenancy_id: UUID,
+    created_by: UUID | None,
+    *,
+    kind: str = "payment",
+    amount_pence: int = 185000,
+    effective_on: date | None = None,
+    method: str | None = None,
+    reference: str = "",
+    note: str = "",
+    created_at: datetime | None = None,
+    reversed_at: datetime | None = None,
+    reversal_reason: str = "",
+) -> UUID:
+    """One ledger entry as the app writes it: payments get a method and the next receipt
+    number, manual kinds a request key, debits and credits a note."""
+    manual = kind in ("payment", "debit", "credit")
+    async with engine.begin() as conn:
+        await _scoped(conn, agency_id)
+        number = await _next_reference(conn, agency_id, "receipt") if kind == "payment" else None
+        entry_id: UUID = (
+            await conn.execute(
+                text(
+                    "INSERT INTO rent_entries (agency_id, tenancy_id, kind, amount_pence, "
+                    "effective_on, method, reference, note, receipt_number, request_key, "
+                    "created_by, created_at, reversed_at, reversed_by, reversal_reason) "
+                    "VALUES (:a, :t, :k, :amt, :on, :m, :ref, :note, :num, :key, :by, "
+                    "coalesce(CAST(:at AS timestamptz), now()), :rat, "
+                    "CASE WHEN CAST(:rat AS timestamptz) IS NOT NULL THEN CAST(:rby AS uuid) END, "
+                    ":reason) RETURNING id"
+                ),
+                {
+                    "a": agency_id,
+                    "t": tenancy_id,
+                    "k": kind,
+                    "amt": amount_pence,
+                    "on": effective_on or date.today(),
+                    "m": (method or "bank_transfer") if kind == "payment" else None,
+                    "ref": reference,
+                    "note": note or ("Adjustment" if kind in ("debit", "credit") else ""),
+                    "num": number,
+                    "key": uuid.uuid4() if manual else None,
+                    "by": created_by,
+                    "at": created_at,
+                    "rat": reversed_at,
+                    "rby": created_by,
+                    "reason": reversal_reason or ("Recorded in error" if reversed_at else ""),
+                },
+            )
+        ).scalar_one()
+    return entry_id
````

Diff for `backend/tests/integration/test_access_schema.py`:

````diff
diff --git a/backend/tests/integration/test_access_schema.py b/backend/tests/integration/test_access_schema.py
index 1b064b0..4c807e0 100644
--- a/backend/tests/integration/test_access_schema.py
+++ b/backend/tests/integration/test_access_schema.py
@@ -54,7 +54,7 @@ async def test_roles_and_permissions_seeded(migrator_engine: AsyncEngine) -> Non
         "staff.view",
     }
     # agreements.view and agreements.sign: migration 0015; messages.use: migration 0016;
-    # issues and complaints: migration 0017; inspections: migration 0018.
+    # issues and complaints: migration 0017; inspections: migration 0018; rent: migration 0019.
     assert set(tenant_perms) == {
         "profile.view",
         "tenancies.view",
@@ -67,6 +67,7 @@ async def test_roles_and_permissions_seeded(migrator_engine: AsyncEngine) -> Non
         "complaints.raise",
         "inspections.view",
         "inspections.respond",
+        "rent.view",
     }
 
 
````

Diff for `backend/tests/integration/test_auth_routes.py`:

````diff
diff --git a/backend/tests/integration/test_auth_routes.py b/backend/tests/integration/test_auth_routes.py
index 80cb96d..84caf24 100644
--- a/backend/tests/integration/test_auth_routes.py
+++ b/backend/tests/integration/test_auth_routes.py
@@ -63,6 +63,7 @@ async def test_invited_landlord_logs_in_and_membership_activates(
         "properties.manage_own",
         "properties.set_approval",
         "properties.view",
+        "rent.view",
         "tenancies.view",
         "viewings.view",
     ]
````

Diff for `backend/tests/integration/test_reference_data.py`:

````diff
diff --git a/backend/tests/integration/test_reference_data.py b/backend/tests/integration/test_reference_data.py
index e5b898b..aea72cf 100644
--- a/backend/tests/integration/test_reference_data.py
+++ b/backend/tests/integration/test_reference_data.py
@@ -40,6 +40,8 @@ EXPECTED = {
         "complaints.manage",
         "inspections.view",
         "inspections.manage",
+        "rent.view",
+        "rent.manage",
     },
     "agency_staff": {
         "staff.view",
@@ -66,6 +68,8 @@ EXPECTED = {
         "complaints.manage",
         "inspections.view",
         "inspections.manage",
+        "rent.view",
+        "rent.manage",
     },
     # properties.manage_own and listings.manage_own: migration 0012.
     "landlord": {
@@ -88,9 +92,10 @@ EXPECTED = {
         "inspections.view",
         "inspections.request",
         "inspections.respond",
+        "rent.view",
     },
     # agreements.*: migration 0015; messages.use: migration 0016; issues and complaints: 0017;
-    # inspections: 0018.
+    # inspections: 0018; rent: 0019.
     "tenant": {
         "profile.view",
         "tenancies.view",
@@ -103,6 +108,7 @@ EXPECTED = {
         "complaints.raise",
         "inspections.view",
         "inspections.respond",
+        "rent.view",
     },
     # viewings.*: migration 0014.
     "applicant": {
@@ -144,6 +150,8 @@ EXPECTED = {
         "complaints.manage",
         "inspections.view",
         "inspections.manage",
+        "rent.view",
+        "rent.manage",
     },
     # Migration 0013: the platform operator (never a membership role).
     "platform_operator": {
````

New file `backend/tests/integration/test_rent_schema.py`:

````python
from datetime import date, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.factories import (
    add_tenancy_tenant,
    create_agency,
    create_property,
    create_rent_account,
    create_rent_entry,
    create_tenancy,
    create_user,
)
from tests.rls_helpers import assert_agency_isolated, assert_write_rejected, forced_rls_tables

pytestmark = pytest.mark.integration
TABLES = ["rent_accounts", "rent_entries"]
START = date(2027, 1, 1)


async def _exec(engine: AsyncEngine, agency: UUID, sql: str, **params: object) -> None:
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        await conn.execute(text(sql), params)


async def _world(engine: AsyncEngine) -> dict[str, UUID]:
    """An agency with an active tracked tenancy: one charge, one payment and one credit."""
    agency = await create_agency(engine)
    prop = await create_property(engine, agency)
    staff = await create_user(engine)
    tenancy = await create_tenancy(engine, agency, prop, status="active", start_date=START)
    tenant = await create_user(engine)
    await add_tenancy_tenant(engine, agency, tenancy, user_id=tenant, is_lead=True)
    await create_rent_account(engine, agency, tenancy, staff, first_due_on=START)
    charge = await create_rent_entry(
        engine, agency, tenancy, None, kind="charge", effective_on=START
    )
    payment = await create_rent_entry(engine, agency, tenancy, staff, reference="BACS 1")
    credit = await create_rent_entry(engine, agency, tenancy, staff, kind="credit", note="Boiler")
    return {
        "agency": agency,
        "property": prop,
        "staff": staff,
        "tenancy": tenancy,
        "charge": charge,
        "payment": payment,
        "credit": credit,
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


async def test_an_entry_of_another_agencys_tenancy_is_rejected(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a, b = two["a"], two["b"]
    await assert_write_rejected(
        app_engine,
        scope=a["agency"],
        sql="INSERT INTO rent_entries (agency_id, tenancy_id, kind, amount_pence, effective_on) "
        "VALUES (:ba, :bt, 'charge', 100, DATE '2027-02-01')",
        params={"ba": b["agency"], "bt": b["tenancy"]},
    )
    with pytest.raises(IntegrityError):  # own agency id, other agency's tenancy: composite key
        await _exec(
            app_engine,
            a["agency"],
            "INSERT INTO rent_entries (agency_id, tenancy_id, kind, amount_pence, effective_on) "
            "VALUES (:a, :bt, 'charge', 100, DATE '2027-02-01')",
            a=a["agency"],
            bt=b["tenancy"],
        )


async def test_the_runtime_role_cannot_delete_rent_rows(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    for sql in (
        "DELETE FROM rent_entries WHERE id = :p",
        "DELETE FROM rent_accounts WHERE tenancy_id = :t",
    ):
        await assert_write_rejected(
            app_engine,
            scope=a["agency"],
            sql=sql,
            params={"p": a["payment"], "t": a["tenancy"]},
            expect="permission denied",
        )


async def test_an_entry_is_never_edited(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    await assert_write_rejected(
        app_engine,
        scope=a["agency"],
        sql="UPDATE rent_entries SET amount_pence = 1 WHERE id = :p",
        params={"p": a["payment"]},
        expect="permission denied",
    )
    for sql in (
        "UPDATE rent_entries SET reference = 'changed' WHERE id = :p",
        "UPDATE rent_entries SET note = 'changed' WHERE id = :c",
    ):
        await assert_write_rejected(
            app_engine,
            scope=a["agency"],
            sql=sql,
            params={"p": a["payment"], "c": a["credit"]},
            expect="a rent entry is never edited",
        )


async def test_a_reversal_is_set_once_with_a_reason(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    with pytest.raises(DBAPIError, match="rent_entries_reversal"):
        await _exec(
            app_engine,
            a["agency"],
            "UPDATE rent_entries SET reversed_at = now(), reversed_by = :s WHERE id = :p",
            s=a["staff"],
            p=a["payment"],
        )
    reverse = (
        "UPDATE rent_entries SET reversed_at = now(), reversed_by = :s, "
        "reversal_reason = :r WHERE id = :p"
    )
    await _exec(app_engine, a["agency"], reverse, s=a["staff"], r="Bounced", p=a["payment"])
    for sql, expect in (
        (reverse, "a rent entry is reversed once"),
        (
            "UPDATE rent_entries SET reversal_reason = :r WHERE id = :p",
            "a reversal reason is written once",
        ),
        (
            "UPDATE rent_entries SET reversed_at = NULL, reversed_by = NULL, reversal_reason = '' "
            "WHERE id = :p",
            "a rent entry is reversed once",
        ),
    ):
        await assert_write_rejected(
            app_engine,
            scope=a["agency"],
            sql=sql,
            params={"s": a["staff"], "r": "Again", "p": a["payment"]},
            expect=expect,
        )


async def test_one_live_charge_per_due_date_and_one_live_opening(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    with pytest.raises(IntegrityError, match="rent_entries_one_charge"):
        await create_rent_entry(
            migrator_engine, a["agency"], a["tenancy"], None, kind="charge", effective_on=START
        )
    # A reversed charge frees its due date (a changed setup creates it again).
    await _exec(
        migrator_engine,
        a["agency"],
        "UPDATE rent_entries SET reversed_at = now(), reversed_by = :s, "
        "reversal_reason = 'Tracking setup changed' WHERE id = :c",
        s=a["staff"],
        c=a["charge"],
    )
    await create_rent_entry(
        migrator_engine, a["agency"], a["tenancy"], None, kind="charge", effective_on=START
    )
    await create_rent_entry(
        migrator_engine, a["agency"], a["tenancy"], a["staff"], kind="opening_owed"
    )
    with pytest.raises(IntegrityError, match="rent_entries_one_opening"):
        await create_rent_entry(
            migrator_engine, a["agency"], a["tenancy"], a["staff"], kind="opening_credit"
        )


@pytest.mark.parametrize(
    ("values", "constraint"),
    [
        ("'payment', 100, NULL, 7, gen_random_uuid(), :s", "rent_entries_payment"),
        ("'charge', 100, 'cash', NULL, NULL, NULL", "rent_entries_payment"),
        ("'payment', 0, 'cash', 7, gen_random_uuid(), :s", "rent_entries_amount_pence_check"),
        ("'credit', 100, NULL, NULL, gen_random_uuid(), :s", "rent_entries_note"),
        ("'debit', 100, NULL, NULL, NULL, :s", "rent_entries_manual"),
    ],
)
async def test_entry_rules(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]], values: str, constraint: str
) -> None:
    a = two["a"]
    with pytest.raises(IntegrityError, match=constraint):
        await _exec(
            migrator_engine,
            a["agency"],
            "INSERT INTO rent_entries (agency_id, tenancy_id, kind, amount_pence, method, "  # noqa: S608
            f"receipt_number, request_key, created_by, effective_on) VALUES (:a, :t, {values}, "
            "DATE '2027-02-01')",
            a=a["agency"],
            t=a["tenancy"],
            s=a["staff"],
        )


async def test_the_setup_is_fixed_once_a_payment_exists_and_receipt_numbers_are_unique(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    await assert_write_rejected(
        app_engine,
        scope=a["agency"],
        sql="UPDATE rent_accounts SET first_due_on = first_due_on + 1 WHERE tenancy_id = :t",
        params={"t": a["tenancy"]},
        expect="tracking cannot change after a payment is recorded",
    )
    with pytest.raises(IntegrityError, match="rent_entries_receipt"):
        await _exec(
            migrator_engine,
            a["agency"],
            "INSERT INTO rent_entries (agency_id, tenancy_id, kind, amount_pence, method, "
            "receipt_number, request_key, created_by, effective_on) SELECT agency_id, "
            "tenancy_id, 'payment', 100, 'cash', receipt_number, gen_random_uuid(), created_by, "
            "effective_on FROM rent_entries WHERE id = :p",
            p=a["payment"],
        )
    async with migrator_engine.connect() as conn:
        await conn.execute(
            text("SELECT set_config('app.agency_id', :a, false)"), {"a": str(a["agency"])}
        )
        kind = (
            await conn.execute(
                text("SELECT kind FROM record_counters WHERE agency_id = :a AND kind = 'receipt'"),
                {"a": a["agency"]},
            )
        ).scalar_one()
    assert kind == "receipt"


async def test_the_purge_blanks_text_and_then_nothing_changes(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    await _exec(
        migrator_engine,
        a["agency"],
        "UPDATE rent_entries SET reference = '', note = '', purged_at = now() "
        "WHERE tenancy_id = :t",
        t=a["tenancy"],
    )
    await _exec(
        migrator_engine,
        a["agency"],
        "UPDATE rent_accounts SET purged_at = now() WHERE tenancy_id = :t",
        t=a["tenancy"],
    )
    with pytest.raises(DBAPIError, match="a purged rent entry never changes"):
        await _exec(
            migrator_engine,
            a["agency"],
            "UPDATE rent_entries SET reversed_at = now(), reversed_by = :s, "
            "reversal_reason = 'Late' WHERE id = :p",
            s=a["staff"],
            p=a["payment"],
        )
    with pytest.raises(DBAPIError, match="a purged rent account never changes"):
        await _exec(
            migrator_engine,
            a["agency"],
            "UPDATE rent_accounts SET charged_through = :d WHERE tenancy_id = :t",
            d=START + timedelta(days=60),
            t=a["tenancy"],
        )


async def test_an_account_needs_a_tenancy_of_the_same_agency(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a, b = two["a"], two["b"]
    with pytest.raises(IntegrityError):
        await create_rent_account(migrator_engine, a["agency"], b["tenancy"], a["staff"])
    with pytest.raises(IntegrityError):  # one account per tenancy
        await create_rent_account(migrator_engine, a["agency"], a["tenancy"], a["staff"])
    assert uuid4() != a["tenancy"]
````

- [ ] **Step 2: Run them and see them fail**

````bash
cd backend
uv run pytest -q tests/integration/test_rent_schema.py tests/integration/test_reference_data.py tests/integration/test_access_schema.py tests/integration/test_auth_routes.py
````

Expected: `4 failed, 36 passed, 15 errors`: every test in `test_rent_schema.py` errors in its fixture because `rent_accounts` does not exist, and the role matrix, tenant permission and landlord `/auth/me` tests fail because `rent.view` and `rent.manage` are not granted yet.

- [ ] **Step 3: Implement**

Diff for `backend/app/cases/models.py`:

````diff
diff --git a/backend/app/cases/models.py b/backend/app/cases/models.py
index 21cdb6a..038007f 100644
--- a/backend/app/cases/models.py
+++ b/backend/app/cases/models.py
@@ -6,8 +6,8 @@ from sqlalchemy.orm import Mapped, mapped_column
 
 from app.access.models import Base
 
-# Reference kinds and their prefixes (spec 8a D9, 8b D21), with the check constraint.
-REFERENCE_PREFIXES = {"issue": "ISS", "complaint": "CMP", "inspection": "INS"}
+# Reference kinds and their prefixes (spec 8a D9, 8b D21, 6a 4.2), with the check constraint.
+REFERENCE_PREFIXES = {"issue": "ISS", "complaint": "CMP", "inspection": "INS", "receipt": "RCT"}
 
 
 class RecordCounter(Base):
````

Diff for `backend/app/models_registry.py`:

````diff
diff --git a/backend/app/models_registry.py b/backend/app/models_registry.py
index a434f51..ae55b54 100644
--- a/backend/app/models_registry.py
+++ b/backend/app/models_registry.py
@@ -17,6 +17,7 @@ from app.marketplace import models as marketplace_models
 from app.messages import models as messages_models
 from app.notifications import models as notifications_models
 from app.properties import models as properties_models
+from app.rent import models as rent_models
 from app.tenancies import models as tenancies_models
 from app.viewings import models as viewings_models
 
@@ -35,6 +36,7 @@ __all__ = [
     "messages_models",
     "notifications_models",
     "properties_models",
+    "rent_models",
     "tenancies_models",
     "viewings_models",
 ]
````

New file `backend/app/rent/__init__.py` (empty):

````python
````

New file `backend/app/rent/models.py`:

````python
import uuid
from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.access.models import Base

# Spec 6a, sections 4.1 and 4.2.
ENTRY_KINDS = ("charge", "opening_owed", "opening_credit", "payment", "debit", "credit")
# What is owed, and what pays it off: payments and credits clear the oldest charge first.
DEBIT_KINDS = ("charge", "opening_owed", "debit")
CREDIT_KINDS = ("payment", "opening_credit", "credit")
OPENING_KINDS = ("opening_owed", "opening_credit")
ADJUSTMENT_KINDS = ("debit", "credit")
METHODS = ("bank_transfer", "standing_order", "cash", "cheque", "card", "other")
TRACKABLE_STATUSES = ("active", "ended")
MAX_AMOUNT_PENCE = 100_000_000  # the tenancy rent ceiling: a typing-error guard
MAX_REFERENCE = 100
MAX_NOTE = 500
CHARGE_HORIZON_DAYS = 35  # charges are created this many days ahead
SETUP_AHEAD_DAYS = 366  # the first due date may be at most this far ahead


class RentAccount(Base):
    """Rent tracking of one tenancy (spec 4.2): created by the setup."""

    __tablename__ = "rent_accounts"
    __table_args__ = (
        ForeignKeyConstraint(["agency_id", "tenancy_id"], ["tenancies.agency_id", "tenancies.id"]),
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agencies.id"), primary_key=True
    )
    tenancy_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    first_due_on: Mapped[date] = mapped_column(Date)
    # The last due date a charge was created for; the job carries on after it.
    charged_through: Mapped[date | None] = mapped_column(Date)
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RentEntry(Base):
    """One ledger line (spec 4.2). Never edited: reversed once, blanked by retention."""

    __tablename__ = "rent_entries"
    __table_args__ = (
        ForeignKeyConstraint(
            ["agency_id", "tenancy_id"], ["rent_accounts.agency_id", "rent_accounts.tenancy_id"]
        ),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    tenancy_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    kind: Mapped[str] = mapped_column(Text)
    amount_pence: Mapped[int] = mapped_column(BigInteger)
    effective_on: Mapped[date] = mapped_column(Date)
    method: Mapped[str | None] = mapped_column(Text)
    reference: Mapped[str] = mapped_column(Text, server_default="")
    note: Mapped[str] = mapped_column(Text, server_default="")
    receipt_number: Mapped[int | None] = mapped_column(Integer)
    request_key: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    reversed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reversed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    reversal_reason: Mapped[str] = mapped_column(Text, server_default="")
    purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
````

New file `backend/migrations/versions/0019_rent.py`:

````python
"""rent tracking (sub-project 6a): one rent account per tenancy and its ledger of entries
(charges, opening balances, payments, debits and credits), reversed but never edited; receipt
numbers from the record counters; the two rent permissions

The downgrade is for development only: it deletes every rent account and entry.

Revision ID: 0019
Revises: 0018
"""

from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None

AGENCY = "nullif(current_setting('app.agency_id', true), '')::uuid"
# Agency-owned tables (Foundation rules): row-level security enabled and forced.
AGENCY_TABLES = ("rent_accounts", "rent_entries")
RENT_PERMISSIONS = ("rent.view", "rent.manage")
# Spec section 3. owner_landlord is listed explicitly: migration 0011 copied the agency
# admin's permissions once and does not follow later additions. Applicants get none.
ROLE_GRANTS = {
    "rent.view": ("agency_admin", "agency_staff", "owner_landlord", "landlord", "tenant"),
    "rent.manage": ("agency_admin", "agency_staff", "owner_landlord"),
}
PERMISSION_ROWS = (
    (44, "rent.view", "See the rent ledger and receipts of your properties or your tenancy"),
    (45, "rent.manage", "Set up rent tracking and record or reverse rent entries"),
)
KINDS = "'charge', 'opening_owed', 'opening_credit', 'payment', 'debit', 'credit'"
METHODS = "'bank_transfer', 'standing_order', 'cash', 'cheque', 'card', 'other'"
OLD_COUNTER_KINDS = "'issue', 'complaint', 'inspection'"
NEW_COUNTER_KINDS = "'issue', 'complaint', 'inspection', 'receipt'"


def _check(table: str, column: str, values: str) -> list[str]:
    return [
        f"ALTER TABLE {table} DROP CONSTRAINT {table}_{column}_check",
        f"ALTER TABLE {table} ADD CONSTRAINT {table}_{column}_check CHECK ({column} IN ({values}))",
    ]


UPGRADE = [
    # --- Rent accounts (spec 4.2): one per tenancy, created by the setup ----------------------
    """
    CREATE TABLE rent_accounts (
      agency_id uuid NOT NULL REFERENCES agencies (id),
      tenancy_id uuid NOT NULL,
      first_due_on date NOT NULL,
      charged_through date,
      created_by uuid NOT NULL REFERENCES users (id),
      created_at timestamptz NOT NULL DEFAULT now(),
      updated_at timestamptz NOT NULL DEFAULT now(),
      purged_at timestamptz,
      PRIMARY KEY (agency_id, tenancy_id),
      UNIQUE (tenancy_id),
      FOREIGN KEY (agency_id, tenancy_id) REFERENCES tenancies (agency_id, id),
      CONSTRAINT rent_accounts_charged CHECK (
        charged_through IS NULL OR charged_through >= first_due_on
      )
    )
    """,
    # --- Entries (spec 4.2): never edited; reversed once; blanked by the retention purge -------
    f"""
    CREATE TABLE rent_entries (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL,
      tenancy_id uuid NOT NULL,
      kind text NOT NULL CHECK (kind IN ({KINDS})),
      amount_pence bigint NOT NULL CHECK (amount_pence > 0 AND amount_pence <= 100000000),
      effective_on date NOT NULL,
      method text CHECK (method IN ({METHODS})),
      reference text NOT NULL DEFAULT '' CHECK (char_length(reference) <= 100),
      note text NOT NULL DEFAULT '' CHECK (char_length(note) <= 500),
      receipt_number integer CHECK (receipt_number >= 1),
      request_key uuid,
      created_by uuid REFERENCES users (id),
      created_at timestamptz NOT NULL DEFAULT now(),
      reversed_at timestamptz,
      reversed_by uuid REFERENCES users (id),
      reversal_reason text NOT NULL DEFAULT '' CHECK (char_length(reversal_reason) <= 500),
      purged_at timestamptz,
      UNIQUE (agency_id, id),
      UNIQUE (tenancy_id, request_key),
      FOREIGN KEY (agency_id, tenancy_id) REFERENCES rent_accounts (agency_id, tenancy_id),
      CONSTRAINT rent_entries_payment CHECK (
        (kind = 'payment') = (method IS NOT NULL)
        AND (kind = 'payment') = (receipt_number IS NOT NULL)
      ),
      CONSTRAINT rent_entries_manual CHECK (
        kind IN ('charge', 'opening_owed', 'opening_credit')
        OR (request_key IS NOT NULL AND created_by IS NOT NULL)
      ),
      CONSTRAINT rent_entries_note CHECK (
        kind NOT IN ('debit', 'credit') OR char_length(note) >= 1 OR purged_at IS NOT NULL
      ),
      CONSTRAINT rent_entries_reversal CHECK (
        (reversed_at IS NULL AND reversed_by IS NULL AND reversal_reason = '')
        OR (reversed_at IS NOT NULL AND reversed_by IS NOT NULL
            AND (char_length(reversal_reason) >= 1 OR purged_at IS NOT NULL))
      ),
      CONSTRAINT rent_entries_text_purge CHECK (
        purged_at IS NULL OR (reference = '' AND note = '' AND reversal_reason = '')
      )
    )
    """,
    # Creating a charge twice is impossible: one live charge per tenancy and due date.
    """
    CREATE UNIQUE INDEX rent_entries_one_charge ON rent_entries (tenancy_id, effective_on)
      WHERE kind = 'charge' AND reversed_at IS NULL
    """,
    """
    CREATE UNIQUE INDEX rent_entries_one_opening ON rent_entries (tenancy_id)
      WHERE kind IN ('opening_owed', 'opening_credit') AND reversed_at IS NULL
    """,
    """
    CREATE UNIQUE INDEX rent_entries_receipt ON rent_entries (agency_id, receipt_number)
      WHERE receipt_number IS NOT NULL
    """,
    "CREATE INDEX rent_entries_ledger_idx ON rent_entries (tenancy_id, effective_on, created_at)",
    """
    CREATE INDEX rent_entries_month_idx ON rent_entries (agency_id, kind, effective_on)
      WHERE reversed_at IS NULL
    """,
    # --- Guards ---------------------------------------------------------------------------------
    # An entry is never edited (spec 4.2): only the reversal fields are set, once, and the
    # retention purge blanks the reference, note and reason. A purged entry never changes.
    """
    CREATE FUNCTION rent_entries_guard() RETURNS trigger LANGUAGE plpgsql AS $fn$
    BEGIN
      IF OLD.purged_at IS NOT NULL THEN
        RAISE EXCEPTION 'a purged rent entry never changes' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.id IS DISTINCT FROM OLD.id
         OR NEW.agency_id IS DISTINCT FROM OLD.agency_id
         OR NEW.tenancy_id IS DISTINCT FROM OLD.tenancy_id
         OR NEW.kind IS DISTINCT FROM OLD.kind
         OR NEW.amount_pence IS DISTINCT FROM OLD.amount_pence
         OR NEW.effective_on IS DISTINCT FROM OLD.effective_on
         OR NEW.method IS DISTINCT FROM OLD.method
         OR NEW.receipt_number IS DISTINCT FROM OLD.receipt_number
         OR NEW.request_key IS DISTINCT FROM OLD.request_key
         OR NEW.created_by IS DISTINCT FROM OLD.created_by
         OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'a rent entry is never edited' USING ERRCODE = 'check_violation';
      END IF;
      IF OLD.reversed_at IS NOT NULL
         AND (NEW.reversed_at IS DISTINCT FROM OLD.reversed_at
              OR NEW.reversed_by IS DISTINCT FROM OLD.reversed_by) THEN
        RAISE EXCEPTION 'a rent entry is reversed once' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.reversal_reason IS DISTINCT FROM OLD.reversal_reason
         AND NOT (OLD.reversed_at IS NULL AND NEW.reversed_at IS NOT NULL)
         AND NOT (NEW.purged_at IS NOT NULL AND NEW.reversal_reason = '') THEN
        RAISE EXCEPTION 'a reversal reason is written once' USING ERRCODE = 'check_violation';
      END IF;
      IF (NEW.reference IS DISTINCT FROM OLD.reference OR NEW.note IS DISTINCT FROM OLD.note)
         AND NOT (NEW.purged_at IS NOT NULL AND NEW.reference = '' AND NEW.note = '') THEN
        RAISE EXCEPTION 'a rent entry is never edited' USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER rent_entries_guard BEFORE UPDATE ON rent_entries
      FOR EACH ROW EXECUTE FUNCTION rent_entries_guard()
    """,
    # The setup changes only while no payment was ever recorded (spec 4.1); a purged account
    # never changes.
    """
    CREATE FUNCTION rent_accounts_guard() RETURNS trigger LANGUAGE plpgsql AS $fn$
    BEGIN
      IF OLD.purged_at IS NOT NULL THEN
        RAISE EXCEPTION 'a purged rent account never changes' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.first_due_on IS DISTINCT FROM OLD.first_due_on AND EXISTS (
           SELECT 1 FROM rent_entries e
           WHERE e.tenancy_id = OLD.tenancy_id AND e.kind = 'payment') THEN
        RAISE EXCEPTION 'tracking cannot change after a payment is recorded'
          USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER rent_accounts_guard BEFORE UPDATE ON rent_accounts
      FOR EACH ROW EXECUTE FUNCTION rent_accounts_guard()
    """,
    # --- Receipt numbers (spec 4.2): RCT-00012, per workspace -----------------------------------
    *_check("record_counters", "kind", NEW_COUNTER_KINDS),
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
    "GRANT SELECT, INSERT ON rent_accounts TO app_user",
    """
    GRANT UPDATE (first_due_on, charged_through, updated_at, purged_at)
      ON rent_accounts TO app_user
    """,
    "GRANT SELECT, INSERT ON rent_entries TO app_user",
    """
    GRANT UPDATE (reversed_at, reversed_by, reversal_reason, reference, note, purged_at)
      ON rent_entries TO app_user
    """,
    # --- Permissions ----------------------------------------------------------------------------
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

DOWNGRADE = [
    f"""
    DELETE FROM role_permissions
      WHERE permission_id IN (SELECT id FROM permissions WHERE key IN {RENT_PERMISSIONS!r})
    """,  # noqa: S608 - constants only, no user input
    f"DELETE FROM permissions WHERE key IN {RENT_PERMISSIONS!r}",  # noqa: S608 - constants
    "ALTER TABLE record_counters NO FORCE ROW LEVEL SECURITY",
    "DELETE FROM record_counters WHERE kind = 'receipt'",
    "ALTER TABLE record_counters FORCE ROW LEVEL SECURITY",
    *_check("record_counters", "kind", OLD_COUNTER_KINDS),
    *(f"REVOKE ALL ON {t} FROM app_user" for t in AGENCY_TABLES),
    "DROP TABLE rent_entries",
    "DROP TABLE rent_accounts",
    "DROP FUNCTION rent_entries_guard()",
    "DROP FUNCTION rent_accounts_guard()",
]


def upgrade() -> None:
    # One statement per call: asyncpg cannot run multiple commands in one execute.
    for stmt in UPGRADE:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in DOWNGRADE:
        op.execute(stmt)
````

- [ ] **Step 4: Run the gate**

````bash
cd backend
uv run ruff check . && uv run ruff format --check . && uv run mypy app
uv run pytest -q --deselect tests/integration/test_deps.py::test_rotated_token_is_saved_even_if_the_request_is_cancelled
````

Expected: ruff and mypy clean; the full suite passes (the migration round trip and `test_models_match_schema` cover the new tables).

- [ ] **Step 5: Commit**

````bash
git add backend
git commit -m "feat(rent): migration 0019, models, permissions and factories" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
````

### Task B-2: Due dates and the ledger arithmetic

Two pure modules with no database access. `app.rent.schedule` works out due dates: weekly every 7 days from the first due
date; monthly on the first due date's day, or the last day of a shorter month, with the 31st staying the anchor (31 January,
28 February, 31 March). `app.rent.ledger` works out the balance (debits minus credits, reversed entries ignored), the arrears
(debits due before today minus all credits, if above zero) and each debit's state, applying the credits to the oldest debit
first by `(effective_on, created_at, id)`: **Paid** when covered, **Overdue** when due before today and not covered (part
paid included), **Part paid** when partly covered and not yet due, **Due** otherwise, with the amount still outstanding.
Allocation is never stored. "Today" is always `app.viewings.rules.london_today()`; the tests pin both clock changes.

**Files:**

- Create: `backend/app/rent/ledger.py`
- Create: `backend/app/rent/schedule.py`
- Create: `backend/tests/unit/test_rent_ledger.py`
- Create: `backend/tests/unit/test_rent_schedule.py`

**Interfaces:**

- Consumes: `app.viewings.rules.london_today(now: datetime | None = None) -> date` (tests only).
- Produces: `app.rent.schedule.nth_due(first: date, frequency: str, n: int) -> date` and
  `due_dates(first: date, frequency: str, *, after: date | None, through: date) -> list[date]` (dates `d` with `after < d <= through`).
- Produces: `app.rent.ledger`: `LedgerEntry(id, kind, amount_pence, effective_on, created_at, reversed)`,
  `Totals(balance_pence, arrears_pence)`, `ChargeState(status, outstanding_pence)`,
  `totals(entries: Iterable[LedgerEntry], today: date) -> Totals` and
  `allocate(entries: Iterable[LedgerEntry], today: date) -> dict[UUID, ChargeState]` (one state per live debit).

- [ ] **Step 1: Write the tests**

New file `backend/tests/unit/test_rent_ledger.py`:

````python
from datetime import UTC, date, datetime, timedelta
from uuid import UUID, uuid4

from app.rent.ledger import ChargeState, LedgerEntry, Totals, allocate, totals

TODAY = date(2027, 3, 10)
T0 = datetime(2027, 1, 1, 9, tzinfo=UTC)


def entry(
    kind: str, pence: int, on: date, *, reversed_: bool = False, minutes: int = 0
) -> LedgerEntry:
    return LedgerEntry(uuid4(), kind, pence, on, T0 + timedelta(minutes=minutes), reversed_)


def states(entries: list[LedgerEntry]) -> list[ChargeState]:
    found = allocate(entries, TODAY)
    return [found[e.id] for e in entries if e.id in found]


def test_part_payments_clear_the_oldest_charge_first() -> None:
    jan = entry("charge", 100_00, date(2027, 1, 10))
    feb = entry("charge", 100_00, date(2027, 2, 10))
    mar = entry("charge", 100_00, date(2027, 3, 10))
    apr = entry("charge", 100_00, date(2027, 4, 10))
    paid = entry("payment", 150_00, date(2027, 3, 1), minutes=5)
    assert states([jan, feb, mar, apr, paid]) == [
        ChargeState("paid", 0),
        ChargeState("overdue", 50_00),  # part paid and due before today
        ChargeState("due", 100_00),  # due today is not overdue yet
        ChargeState("due", 100_00),
    ]
    # Balance counts everything; arrears only what was due before today.
    assert totals([jan, feb, mar, apr, paid], TODAY) == Totals(250_00, 50_00)


def test_a_part_paid_charge_not_yet_due_is_part_paid() -> None:
    mar = entry("charge", 100_00, date(2027, 3, 20))
    paid = entry("payment", 40_00, date(2027, 3, 1))
    assert states([mar, paid]) == [ChargeState("part_paid", 60_00)]
    assert totals([mar, paid], TODAY) == Totals(60_00, 0)


def test_overpayment_leaves_a_credit_and_no_arrears() -> None:
    jan = entry("charge", 100_00, date(2027, 1, 10))
    paid = entry("payment", 130_00, date(2027, 1, 9))
    assert states([jan, paid]) == [ChargeState("paid", 0)]
    assert totals([jan, paid], TODAY) == Totals(-30_00, 0)


def test_credits_and_debits_count_like_payments_and_charges() -> None:
    jan = entry("charge", 100_00, date(2027, 1, 10))
    extra = entry("debit", 20_00, date(2027, 2, 1))
    credit = entry("credit", 110_00, date(2027, 2, 5))
    assert states([jan, extra, credit]) == [ChargeState("paid", 0), ChargeState("overdue", 10_00)]
    assert totals([jan, extra, credit], TODAY) == Totals(10_00, 10_00)


def test_reversed_entries_are_ignored() -> None:
    jan = entry("charge", 100_00, date(2027, 1, 10))
    bounced = entry("payment", 100_00, date(2027, 1, 10), reversed_=True)
    wrong = entry("charge", 100_00, date(2027, 2, 10), reversed_=True)
    found = allocate([jan, bounced, wrong], TODAY)
    assert found == {jan.id: ChargeState("overdue", 100_00)}
    assert totals([jan, bounced, wrong], TODAY) == Totals(100_00, 100_00)


def test_opening_balances_come_before_the_first_charge() -> None:
    owed = entry("opening_owed", 50_00, date(2027, 1, 9))
    jan = entry("charge", 100_00, date(2027, 1, 10))
    paid = entry("payment", 60_00, date(2027, 1, 20))
    assert states([jan, owed, paid]) == [ChargeState("overdue", 90_00), ChargeState("paid", 0)]
    ahead = entry("opening_credit", 100_00, date(2027, 1, 9))
    assert states([jan, ahead]) == [ChargeState("paid", 0)]
    assert totals([jan, ahead], TODAY) == Totals(0, 0)


def test_same_day_charges_are_cleared_in_the_order_they_were_recorded() -> None:
    first = entry("charge", 100_00, date(2027, 1, 10), minutes=1)
    second = entry("debit", 100_00, date(2027, 1, 10), minutes=2)
    paid = entry("payment", 100_00, date(2027, 1, 10), minutes=3)
    found = allocate([second, paid, first], TODAY)
    assert (found[first.id].status, found[second.id].status) == ("paid", "overdue")
    assert isinstance(next(iter(found)), UUID)
````

New file `backend/tests/unit/test_rent_schedule.py`:

````python
from datetime import UTC, date, datetime

from app.rent.schedule import due_dates, nth_due
from app.viewings.rules import london_today


def test_monthly_keeps_the_31st_as_the_anchor_through_short_months() -> None:
    first = date(2027, 1, 31)
    assert [nth_due(first, "monthly", n) for n in range(4)] == [
        date(2027, 1, 31),
        date(2027, 2, 28),
        date(2027, 3, 31),
        date(2027, 4, 30),
    ]


def test_monthly_uses_29_february_in_a_leap_year_and_crosses_the_year() -> None:
    first = date(2027, 11, 30)
    assert due_dates(first, "monthly", after=None, through=date(2028, 3, 31)) == [
        date(2027, 11, 30),
        date(2027, 12, 30),
        date(2028, 1, 30),
        date(2028, 2, 29),
        date(2028, 3, 30),
    ]
    assert nth_due(date(2028, 2, 29), "monthly", 12) == date(2029, 2, 28)


def test_weekly_is_every_seven_days_across_both_clock_changes() -> None:
    # 2027: summer time starts on 28 March and ends on 31 October. Due dates are calendar days.
    assert due_dates(date(2027, 3, 21), "weekly", after=None, through=date(2027, 4, 4)) == [
        date(2027, 3, 21),
        date(2027, 3, 28),
        date(2027, 4, 4),
    ]
    assert due_dates(date(2027, 10, 24), "weekly", after=None, through=date(2027, 11, 7)) == [
        date(2027, 10, 24),
        date(2027, 10, 31),
        date(2027, 11, 7),
    ]


def test_due_dates_continue_after_the_last_one_created() -> None:
    first = date(2027, 1, 31)
    assert due_dates(first, "monthly", after=date(2027, 3, 31), through=date(2027, 6, 30)) == [
        date(2027, 4, 30),
        date(2027, 5, 31),
        date(2027, 6, 30),
    ]
    assert due_dates(first, "monthly", after=date(2027, 6, 30), through=date(2027, 6, 30)) == []
    weekly = due_dates(
        date(2027, 1, 4), "weekly", after=date(2027, 2, 1), through=date(2027, 2, 15)
    )
    assert weekly == [date(2027, 2, 8), date(2027, 2, 15)]
    assert due_dates(date(2027, 5, 1), "monthly", after=None, through=date(2027, 4, 30)) == []


def test_today_is_the_london_date_on_both_sides_of_the_clock_changes() -> None:
    assert london_today(datetime(2027, 6, 30, 23, 30, tzinfo=UTC)) == date(2027, 7, 1)  # BST
    assert london_today(datetime(2027, 12, 31, 23, 30, tzinfo=UTC)) == date(2027, 12, 31)  # GMT
    assert london_today(datetime(2027, 3, 28, 0, 30, tzinfo=UTC)) == date(2027, 3, 28)
    assert london_today(datetime(2027, 10, 30, 23, 30, tzinfo=UTC)) == date(2027, 10, 31)
````

- [ ] **Step 2: Run them and see them fail**

````bash
cd backend
uv run pytest -q tests/unit/test_rent_schedule.py tests/unit/test_rent_ledger.py
````

Expected: collection stops with `ModuleNotFoundError: No module named 'app.rent.schedule'` and `No module named 'app.rent.ledger'` (2 errors).

- [ ] **Step 3: Implement**

New file `backend/app/rent/ledger.py`:

````python
"""Balance, arrears and the state of each charge (spec 6a, 4.1), worked out from the entries
and never stored. Reversed entries are ignored. Payments and credits clear the oldest charge
first: by due date, then by when the charge was recorded."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal
from uuid import UUID

from app.rent.models import CREDIT_KINDS, DEBIT_KINDS

ChargeStatus = Literal["paid", "part_paid", "due", "overdue"]


@dataclass(frozen=True)
class LedgerEntry:
    id: UUID
    kind: str
    amount_pence: int
    effective_on: date
    created_at: datetime
    reversed: bool


@dataclass(frozen=True)
class Totals:
    # Positive: owed. Negative: paid ahead.
    balance_pence: int
    # Owed for what was due before today, never below zero.
    arrears_pence: int


@dataclass(frozen=True)
class ChargeState:
    status: ChargeStatus
    outstanding_pence: int


def _live(entries: Iterable[LedgerEntry]) -> list[LedgerEntry]:
    return [e for e in entries if not e.reversed]


def totals(entries: Iterable[LedgerEntry], today: date) -> Totals:
    live = _live(entries)
    credits = sum(e.amount_pence for e in live if e.kind in CREDIT_KINDS)
    debits = sum(e.amount_pence for e in live if e.kind in DEBIT_KINDS)
    due = sum(e.amount_pence for e in live if e.kind in DEBIT_KINDS and e.effective_on < today)
    return Totals(balance_pence=debits - credits, arrears_pence=max(0, due - credits))


def allocate(entries: Iterable[LedgerEntry], today: date) -> dict[UUID, ChargeState]:
    """The state of every live charge, opening amount owed and debit. Overdue: due before
    today and not fully covered (part payments included); Part paid: partly covered and not
    yet due; Due: nothing covered and not yet due."""
    live = _live(entries)
    pool = sum(e.amount_pence for e in live if e.kind in CREDIT_KINDS)
    owed = sorted(
        (e for e in live if e.kind in DEBIT_KINDS),
        key=lambda e: (e.effective_on, e.created_at, e.id),
    )
    states: dict[UUID, ChargeState] = {}
    for e in owed:
        covered = min(pool, e.amount_pence)
        pool -= covered
        outstanding = e.amount_pence - covered
        status: ChargeStatus
        if outstanding == 0:
            status = "paid"
        elif e.effective_on < today:
            status = "overdue"
        elif covered > 0:
            status = "part_paid"
        else:
            status = "due"
        states[e.id] = ChargeState(status, outstanding)
    return states
````

New file `backend/app/rent/schedule.py`:

````python
"""Due dates (spec 6a, 4.1). Weekly: every 7 days from the first due date. Monthly: the same
day of the month, or the last day of a shorter month, always counted from the first due date,
so a 31st stays the anchor (31 January, 28 February, 31 March). Dates are calendar days: clock
changes never move them."""

import calendar
from datetime import date, timedelta


def nth_due(first: date, frequency: str, n: int) -> date:
    """The due date `n` periods after `first` (n = 0 is `first`)."""
    if frequency == "weekly":
        return first + timedelta(days=7 * n)
    index = first.month - 1 + n
    year, month = first.year + index // 12, index % 12 + 1
    return date(year, month, min(first.day, calendar.monthrange(year, month)[1]))


def _start_index(first: date, frequency: str, after: date) -> int:
    """A period index whose due date is on or before `after` (never past the first one after
    it), so the scan below starts close instead of at the first due date."""
    if after < first:
        return 0
    if frequency == "weekly":
        return (after - first).days // 7
    return max(0, (after.year - first.year) * 12 + after.month - first.month - 1)


def due_dates(first: date, frequency: str, *, after: date | None, through: date) -> list[date]:
    """Due dates d with `after` < d <= `through`, oldest first (all from `first` when `after`
    is None)."""
    n = 0 if after is None else _start_index(first, frequency, after)
    found: list[date] = []
    while (day := nth_due(first, frequency, n)) <= through:
        if after is None or day > after:
            found.append(day)
        n += 1
    return found
````

- [ ] **Step 4: Run the gate**

````bash
cd backend
uv run ruff check . && uv run ruff format --check . && uv run mypy app
uv run pytest -q --deselect tests/integration/test_deps.py::test_rotated_token_is_saved_even_if_the_request_is_cancelled
````

Expected: ruff and mypy clean; the full suite passes (13 new unit tests).

- [ ] **Step 5: Commit**

````bash
git add backend
git commit -m "feat(rent): due dates and ledger arithmetic" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
````
