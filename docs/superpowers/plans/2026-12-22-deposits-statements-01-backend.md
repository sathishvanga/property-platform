# Deposits, landlord statements and exports (Sub-project 6c) Implementation Plan - Part 01: Backend

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Migration 0022, deposit records and their certificate files, deductions, landlord statements, CSV exports and the retention purge, with the client types regenerated at the end.

**Architecture:** Seven tasks in order B-1 to B-7. Each starts from the state the previous one left. New files are given in full; changes to existing files are **Edits** (a `Find` block that occurs exactly once, and a `Replace with` block), as the overview's Global Constraints describe.

**Tech Stack:** See `2026-12-22-deposits-statements-00-overview.md`.

**Spec:** `docs/superpowers/specs/2026-12-21-rent-and-money-design.md`, part 6c (section 6, the 6c rows of section 3, sections 7, 9 and 11). The overview's Global Constraints, Decisions (D1 to D25) and Shared contracts apply to every task here.

---

### Task B-1: Migration 0022, models, the `deposit` evidence column, factories

Migration `0022` adds `tenancy_deposits` (one per tenancy, editable, frozen once purged) and `rent_deductions`
(inserted, reversed once, blanked at purge), both agency-owned with forced row-level security, composite foreign
keys, guards and no `DELETE` grant. `evidence_files` gains the subject `deposit` and the column `deposit_id`; the
staged-file index leaves deposit files out. Permission 46 `rent.statements` goes to the agency roles, owners and
landlords (D7).

**Files:**

- Create: `backend/migrations/versions/0022_deposits_statements.py`
- Modify: `backend/app/rent/models.py`
- Modify: `backend/app/evidence/models.py`
- Modify: `backend/tests/factories.py`
- Modify: `backend/tests/integration/test_reference_data.py`
- Create: `backend/tests/integration/test_rent_deposits_schema.py`

**Interfaces:**

- Consumes: `tenancies (agency_id, id)`, `properties (agency_id, id)`, `evidence_files` as left by migration 0018
  (guard `evidence_files_guard`, check `evidence_subject`, index `evidence_files_staged_idx`), `tests.rls_helpers`.
- Produces: `app.rent.models.TenancyDeposit`, `RentDeduction`; constants `HELD_BY`, `MAX_SCHEME_NAME = 100`,
  `DEDUCTION_CATEGORIES`, `MAX_DESCRIPTION = 200`, `DEPOSIT_FILES_PER_BATCH = 5`, `MAX_DEPOSIT_FILES = 10`,
  `MAX_STATEMENT_MONTHS = 24`, `MAX_EXPORT_ROWS = 50_000`, `MAX_DEDUCTION_AGE_YEARS = 6`;
  `app.evidence.models.EvidenceFile.deposit_id`, `SUBJECT_TYPES` with `deposit`.
- Produces: `tests.factories.create_deposit(engine, agency_id, tenancy_id, created_by, *, amount_pence=120000,
  received_on=None, held_by="scheme", scheme_name="Deposit Protection", reference="", protected_on=None, note="",
  updated_at=None) -> UUID`, `create_rent_deduction(engine, agency_id, property_id, created_by, *, dated_on=None,
  category="management_fee", description="Management fee", amount_pence=18500, created_at=None, reversed_at=None,
  reversal_reason="") -> UUID`; `create_evidence(..., deposit_id=None)`.

- [ ] **Step 1: Write the failing tests**

Edit `backend/tests/factories.py` (the evidence factory takes a deposit):

Find:

```python
    inspection_id: UUID | None = None,
    scan_status: str = "clean",
```

Replace with:

```python
    inspection_id: UUID | None = None,
    deposit_id: UUID | None = None,
    scan_status: str = "clean",
```

Find:

```python
                "inspection_id, uploaded_by, object_key, thumb_key, display_filename, "
                "content_type, size_bytes, width, height, sha256, scan_status, created_at, "
                "captured_at) VALUES (:id, :a, :st, :p, :t, :i, :c, :iu, :cu, :ins, :by, :key, "
                ":thumb, :name, :ct, 26, :w, :h, :sha, :scan, "
                "coalesce(CAST(:at AS timestamptz), now()), :cap)"
```

Replace with:

```python
                "inspection_id, deposit_id, uploaded_by, object_key, thumb_key, display_filename, "
                "content_type, size_bytes, width, height, sha256, scan_status, created_at, "
                "captured_at) VALUES (:id, :a, :st, :p, :t, :i, :c, :iu, :cu, :ins, :dep, :by, "
                ":key, :thumb, :name, :ct, 26, :w, :h, :sha, :scan, "
                "coalesce(CAST(:at AS timestamptz), now()), :cap)"
```

Find:

```python
                "ins": inspection_id,
                "by": uploaded_by,
```

Replace with:

```python
                "ins": inspection_id,
                "dep": deposit_id,
                "by": uploaded_by,
```

Append to the end of `backend/tests/factories.py`:

```python


# ---- Deposits and deductions (sub-project 6c) ----


async def create_deposit(
    engine: AsyncEngine,
    agency_id: UUID,
    tenancy_id: UUID,
    created_by: UUID,
    *,
    amount_pence: int = 120000,
    received_on: date | None = None,
    held_by: str = "scheme",
    scheme_name: str = "Deposit Protection",
    reference: str = "",
    protected_on: date | None = None,
    note: str = "",
    updated_at: datetime | None = None,
) -> UUID:
    """A deposit record as the app writes it (the tenancy must be active or ended)."""
    async with engine.begin() as conn:
        await _scoped(conn, agency_id)
        deposit_id: UUID = (
            await conn.execute(
                text(
                    "INSERT INTO tenancy_deposits (agency_id, tenancy_id, amount_pence, "
                    "received_on, held_by, scheme_name, reference, protected_on, note, "
                    "created_by, updated_by, created_at, updated_at) VALUES (:a, :t, :amt, :rec, "
                    ":held, :scheme, :ref, :prot, :note, :by, :by, "
                    "coalesce(CAST(:at AS timestamptz), now()), "
                    "coalesce(CAST(:at AS timestamptz), now())) RETURNING id"
                ),
                {
                    "a": agency_id,
                    "t": tenancy_id,
                    "amt": amount_pence,
                    "rec": received_on or date.today(),
                    "held": held_by,
                    "scheme": scheme_name if held_by == "scheme" or scheme_name else "",
                    "ref": reference,
                    "prot": protected_on,
                    "note": note,
                    "by": created_by,
                    "at": updated_at,
                },
            )
        ).scalar_one()
    return deposit_id


async def create_rent_deduction(
    engine: AsyncEngine,
    agency_id: UUID,
    property_id: UUID,
    created_by: UUID,
    *,
    dated_on: date | None = None,
    category: str = "management_fee",
    description: str = "Management fee",
    amount_pence: int = 18500,
    created_at: datetime | None = None,
    reversed_at: datetime | None = None,
    reversal_reason: str = "",
) -> UUID:
    """A deduction as the app writes it: a request key, reversed with a reason when asked."""
    async with engine.begin() as conn:
        await _scoped(conn, agency_id)
        deduction_id: UUID = (
            await conn.execute(
                text(
                    "INSERT INTO rent_deductions (agency_id, property_id, dated_on, category, "
                    "description, amount_pence, request_key, created_by, created_at, "
                    "reversed_at, reversed_by, reversal_reason) VALUES (:a, :p, :on, :cat, "
                    ":desc, :amt, :key, :by, coalesce(CAST(:at AS timestamptz), now()), :rat, "
                    "CASE WHEN CAST(:rat AS timestamptz) IS NOT NULL THEN CAST(:by AS uuid) END, "
                    ":reason) RETURNING id"
                ),
                {
                    "a": agency_id,
                    "p": property_id,
                    "on": dated_on or date.today(),
                    "cat": category,
                    "desc": description,
                    "amt": amount_pence,
                    "key": uuid.uuid4(),
                    "by": created_by,
                    "at": created_at,
                    "rat": reversed_at,
                    "reason": reversal_reason or ("Recorded in error" if reversed_at else ""),
                },
            )
        ).scalar_one()
    return deduction_id
```

Edit `backend/tests/integration/test_reference_data.py` (four roles gain `rent.statements`, D7):

Find:

```python
        "rent.manage",
    },
    "agency_staff": {
```

Replace with:

```python
        "rent.manage",
        "rent.statements",
    },
    "agency_staff": {
```

Find:

```python
        "rent.manage",
    },
    # properties.manage_own and listings.manage_own: migration 0012.
```

Replace with:

```python
        "rent.manage",
        "rent.statements",
    },
    # properties.manage_own and listings.manage_own: migration 0012.
```

Find:

```python
        "rent.view",
    },
    # agreements.*: migration 0015; messages.use: migration 0016; issues and complaints: 0017;
```

Replace with:

```python
        "rent.view",
        "rent.statements",
    },
    # agreements.*: migration 0015; messages.use: migration 0016; issues and complaints: 0017;
```

Find:

```python
        "rent.manage",
    },
    # Migration 0013: the platform operator (never a membership role).
```

Replace with:

```python
        "rent.manage",
        "rent.statements",
    },
    # Migration 0013: the platform operator (never a membership role).
```

New file `backend/tests/integration/test_rent_deposits_schema.py`:

```python
from datetime import date, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.factories import (
    create_agency,
    create_deposit,
    create_evidence,
    create_property,
    create_rent_deduction,
    create_tenancy,
    create_user,
)
from tests.rls_helpers import assert_agency_isolated, forced_rls_tables

pytestmark = pytest.mark.integration
TABLES = ["tenancy_deposits", "rent_deductions"]
START = date(2027, 1, 1)


async def _exec(engine: AsyncEngine, agency: UUID, sql: str, **params: Any) -> None:
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        await conn.execute(text(sql), params)


async def _world(engine: AsyncEngine) -> dict[str, UUID]:
    agency = await create_agency(engine)
    staff = await create_user(engine)
    prop = await create_property(engine, agency)
    tenancy = await create_tenancy(engine, agency, prop, status="active", start_date=START)
    deposit = await create_deposit(engine, agency, tenancy, staff, received_on=START)
    deduction = await create_rent_deduction(engine, agency, prop, staff, dated_on=START)
    return {
        "agency": agency,
        "staff": staff,
        "property": prop,
        "tenancy": tenancy,
        "deposit": deposit,
        "deduction": deduction,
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


async def test_one_deposit_per_tenancy_on_an_active_or_ended_tenancy_only(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    with pytest.raises(IntegrityError, match="tenancy_deposits_tenancy_id_key"):
        await create_deposit(migrator_engine, a["agency"], a["tenancy"], a["staff"])
    draft = await create_tenancy(migrator_engine, a["agency"], a["property"])
    with pytest.raises(DBAPIError, match="a deposit is recorded only on an active or ended"):
        await create_deposit(migrator_engine, a["agency"], draft, a["staff"])


async def test_deposit_checks(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    update = "UPDATE tenancy_deposits SET {} WHERE id = :d"
    for change, constraint in (
        ("held_by = 'scheme', scheme_name = ''", "tenancy_deposits_scheme"),
        ("protected_on = received_on - 1", "tenancy_deposits_protected"),
        ("note = '   '", "tenancy_deposits_text"),
        ("held_by = 'bank'", "tenancy_deposits_held_by_check"),
        ("amount_pence = 0", "tenancy_deposits_amount_pence_check"),
        ("purged_at = now()", "tenancy_deposits_text_purge"),
    ):
        if change == "purged_at = now()":
            await _exec(
                migrator_engine, a["agency"], update.format("note = 'Kept'"), d=a["deposit"]
            )
        with pytest.raises(IntegrityError, match=constraint):
            await _exec(migrator_engine, a["agency"], update.format(change), d=a["deposit"])


async def test_a_deposit_keeps_its_tenancy_and_a_purged_one_never_changes(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a, b = two["a"], two["b"]
    other = await create_tenancy(
        migrator_engine, a["agency"], await create_property(migrator_engine, a["agency"]),
        status="active", start_date=START,
    )
    with pytest.raises(DBAPIError, match="a deposit record keeps its tenancy and creator"):
        await _exec(
            migrator_engine,
            a["agency"],
            "UPDATE tenancy_deposits SET tenancy_id = :t WHERE id = :d",
            t=other,
            d=a["deposit"],
        )
    await _exec(
        migrator_engine,
        a["agency"],
        "UPDATE tenancy_deposits SET amount_pence = 99, updated_at = now() WHERE id = :d",
        d=a["deposit"],
    )
    await _exec(
        migrator_engine,
        a["agency"],
        "UPDATE tenancy_deposits SET reference = '', note = '', purged_at = now() WHERE id = :d",
        d=a["deposit"],
    )
    with pytest.raises(DBAPIError, match="a purged deposit record never changes"):
        await _exec(
            migrator_engine,
            a["agency"],
            "UPDATE tenancy_deposits SET amount_pence = 100 WHERE id = :d",
            d=a["deposit"],
        )
    assert b["deposit"] != a["deposit"]


async def test_a_deduction_is_reversed_once_never_edited_and_frozen_once_purged(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    upd = "UPDATE rent_deductions SET {} WHERE id = :d"
    with pytest.raises(DBAPIError, match="a deduction is never edited"):
        await _exec(migrator_engine, a["agency"], upd.format("amount_pence = 1"), d=a["deduction"])
    with pytest.raises(DBAPIError, match="a deduction is never edited"):
        await _exec(
            migrator_engine, a["agency"], upd.format("description = 'Other'"), d=a["deduction"]
        )
    with pytest.raises(IntegrityError, match="rent_deductions_reversal"):
        await _exec(
            migrator_engine, a["agency"], upd.format("reversed_at = now()"), d=a["deduction"]
        )
    reverse = "reversed_at = now(), reversed_by = :u, reversal_reason = 'Duplicate'"
    await _exec(
        migrator_engine, a["agency"], upd.format(reverse), d=a["deduction"], u=a["staff"]
    )
    with pytest.raises(DBAPIError, match="a deduction is reversed once"):
        await _exec(
            migrator_engine, a["agency"], upd.format(reverse), d=a["deduction"], u=a["staff"]
        )
    with pytest.raises(DBAPIError, match="a reversal reason is written once"):
        await _exec(
            migrator_engine, a["agency"], upd.format("reversal_reason = 'X'"), d=a["deduction"]
        )
    await _exec(
        migrator_engine,
        a["agency"],
        upd.format("description = '', reversal_reason = '', purged_at = now()"),
        d=a["deduction"],
    )
    with pytest.raises(DBAPIError, match="a purged deduction never changes"):
        await _exec(
            migrator_engine, a["agency"], upd.format("purged_at = now()"), d=a["deduction"]
        )
    fresh = await create_rent_deduction(migrator_engine, a["agency"], a["property"], a["staff"])
    with pytest.raises(DBAPIError, match="a deduction is not reversed and purged at once"):
        await _exec(
            migrator_engine,
            a["agency"],
            upd.format(
                "reversed_at = now(), reversed_by = :u, description = '', purged_at = now()"
            ),
            d=fresh,
            u=a["staff"],
        )


async def test_a_request_key_records_one_deduction_per_property(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    key = uuid4()
    insert = (
        "INSERT INTO rent_deductions (agency_id, property_id, dated_on, category, description, "
        "amount_pence, request_key, created_by) VALUES (:a, :p, :on, :cat, 'Fee', 100, :k, :u)"
    )
    params = {"a": a["agency"], "p": a["property"], "on": START, "k": key, "u": a["staff"]}
    await _exec(migrator_engine, a["agency"], insert, cat="repair", **params)
    with pytest.raises(IntegrityError, match="rent_deductions_property_id_request_key_key"):
        await _exec(migrator_engine, a["agency"], insert, cat="repair", **params)
    with pytest.raises(IntegrityError, match="rent_deductions_category_check"):
        await _exec(
            migrator_engine, a["agency"], insert, cat="tax", **(params | {"k": uuid4()})
        )


async def test_deposit_files_name_their_deposit_and_tenancy(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    linked = await create_evidence(
        migrator_engine,
        a["agency"],
        a["property"],
        a["staff"],
        subject_type="deposit",
        tenancy_id=a["tenancy"],
        deposit_id=a["deposit"],
        content_type="application/pdf",
        display_filename="certificate.pdf",
    )
    with pytest.raises(IntegrityError, match="evidence_subject"):
        await create_evidence(
            migrator_engine,
            a["agency"],
            a["property"],
            a["staff"],
            subject_type="deposit",
            deposit_id=a["deposit"],
        )
    with pytest.raises(IntegrityError, match="evidence_subject"):
        await create_evidence(
            migrator_engine,
            a["agency"],
            a["property"],
            a["staff"],
            subject_type="issue",
            tenancy_id=a["tenancy"],
            deposit_id=a["deposit"],
        )
    earlier = await create_tenancy(
        migrator_engine,
        a["agency"],
        a["property"],
        status="ended",
        start_date=START - timedelta(days=800),
    )
    other = await create_deposit(
        migrator_engine, a["agency"], earlier, a["staff"], received_on=START - timedelta(days=800)
    )
    with pytest.raises(DBAPIError, match="evidence links are set once"):
        await _exec(
            migrator_engine,
            a["agency"],
            "UPDATE evidence_files SET deposit_id = :d WHERE id = :f",
            d=other,
            f=linked,
        )


async def test_rent_statements_is_granted_to_the_four_roles(
    migrator_engine: AsyncEngine,
) -> None:
    async with migrator_engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT r.key FROM role_permissions rp JOIN roles r ON r.id = rp.role_id "
                "JOIN permissions p ON p.id = rp.permission_id WHERE p.key = 'rent.statements'"
            )
        )
        assert {r[0] for r in rows} == {"agency_admin", "agency_staff", "owner_landlord", "landlord"}
        pid = (
            await conn.execute(text("SELECT id FROM permissions WHERE key = 'rent.statements'"))
        ).scalar_one()
    assert pid == 46
```

The ended tenancy in the last test starts 800 days before `START`, so it does not overlap the active one.

- [ ] **Step 2: Run them and see them fail**

Run: `cd backend && uv run pytest -q tests/integration/test_rent_deposits_schema.py tests/integration/test_reference_data.py`
Expected: FAIL (the tables, the column and the permission do not exist).

- [ ] **Step 3: Write the migration and the models**

New file `backend/migrations/versions/0022_deposits_statements.py`:

```python
"""deposits, landlord statements and exports (sub-project 6c): one deposit record per tenancy
with certificate files as a fourth evidence subject, deductions per property (reversed, never
edited), and the permission to see statements and export rent records

The downgrade is for development only: it deletes every deposit, deduction and deposit file
row (stored objects stay).

Revision ID: 0022
Revises: 0021
"""

from alembic import op

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None

AGENCY = "nullif(current_setting('app.agency_id', true), '')::uuid"
# Agency-owned tables (Foundation rules): row-level security enabled and forced.
AGENCY_TABLES = ("tenancy_deposits", "rent_deductions")
PERMISSION = "rent.statements"
# Spec section 3: statements and exports for the managing side and landlords; never tenants.
# owner_landlord is listed explicitly (migration 0011 copied the admin's grants once).
STATEMENT_ROLES = ("agency_admin", "agency_staff", "owner_landlord", "landlord")
OLD_SUBJECTS = "'issue', 'complaint', 'inspection'"
NEW_SUBJECTS = "'issue', 'complaint', 'inspection', 'deposit'"

# The evidence guard as migration 0018 left it, restored by the downgrade.
EVIDENCE_GUARD_0018 = """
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
             AND OLD.complaint_update_id IS NOT NULL)
         OR (NEW.inspection_id IS DISTINCT FROM OLD.inspection_id
             AND OLD.inspection_id IS NOT NULL) THEN
        RAISE EXCEPTION 'evidence links are set once' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.captured_at IS DISTINCT FROM OLD.captured_at THEN
        RAISE EXCEPTION 'evidence capture time never changes' USING ERRCODE = 'check_violation';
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
# 0022 adds: the deposit link is set once.
EVIDENCE_GUARD_0022 = EVIDENCE_GUARD_0018.replace(
    """         OR (NEW.inspection_id IS DISTINCT FROM OLD.inspection_id
             AND OLD.inspection_id IS NOT NULL) THEN""",
    """         OR (NEW.inspection_id IS DISTINCT FROM OLD.inspection_id
             AND OLD.inspection_id IS NOT NULL)
         OR (NEW.deposit_id IS DISTINCT FROM OLD.deposit_id
             AND OLD.deposit_id IS NOT NULL) THEN""",
)
EVIDENCE_SUBJECT_0018 = """
    ALTER TABLE evidence_files ADD CONSTRAINT evidence_subject CHECK (
      (subject_type = 'issue' OR (issue_id IS NULL AND issue_update_id IS NULL))
      AND (subject_type = 'complaint' OR (complaint_id IS NULL AND complaint_update_id IS NULL))
      AND (subject_type = 'inspection' OR (inspection_id IS NULL AND captured_at IS NULL))
      AND (issue_update_id IS NULL OR issue_id IS NOT NULL)
      AND (complaint_update_id IS NULL OR complaint_id IS NOT NULL)
    )
"""
# Only a deposit file has a deposit id, and a deposit file names its tenancy.
EVIDENCE_SUBJECT_0022 = EVIDENCE_SUBJECT_0018.replace(
    "      AND (issue_update_id IS NULL OR issue_id IS NOT NULL)",
    "      AND (subject_type = 'deposit' OR deposit_id IS NULL)\n"
    "      AND (subject_type <> 'deposit' OR tenancy_id IS NOT NULL)\n"
    "      AND (issue_update_id IS NULL OR issue_id IS NOT NULL)",
)
STAGED_0018 = """
    CREATE INDEX evidence_files_staged_idx ON evidence_files (created_at)
      WHERE issue_id IS NULL AND complaint_id IS NULL AND inspection_id IS NULL
"""
STAGED_0022 = """
    CREATE INDEX evidence_files_staged_idx ON evidence_files (created_at)
      WHERE issue_id IS NULL AND complaint_id IS NULL AND inspection_id IS NULL
        AND deposit_id IS NULL
"""


def _check(table: str, column: str, values: str) -> list[str]:
    return [
        f"ALTER TABLE {table} DROP CONSTRAINT {table}_{column}_check",
        f"ALTER TABLE {table} ADD CONSTRAINT {table}_{column}_check CHECK ({column} IN ({values}))",
    ]


UPGRADE = [
    # --- Deposits (spec 6.1): one record per tenancy, edited by the managing side ----------------
    """
    CREATE TABLE tenancy_deposits (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL REFERENCES agencies (id),
      tenancy_id uuid NOT NULL UNIQUE,
      amount_pence bigint NOT NULL CHECK (amount_pence > 0 AND amount_pence <= 100000000),
      received_on date NOT NULL,
      held_by text NOT NULL CHECK (held_by IN ('scheme', 'landlord', 'agency')),
      scheme_name text NOT NULL DEFAULT '' CHECK (char_length(scheme_name) <= 100),
      reference text NOT NULL DEFAULT '' CHECK (char_length(reference) <= 100),
      protected_on date,
      note text NOT NULL DEFAULT '' CHECK (char_length(note) <= 500),
      created_by uuid NOT NULL REFERENCES users (id),
      created_at timestamptz NOT NULL DEFAULT now(),
      updated_by uuid NOT NULL REFERENCES users (id),
      updated_at timestamptz NOT NULL DEFAULT now(),
      purged_at timestamptz,
      UNIQUE (agency_id, id),
      FOREIGN KEY (agency_id, tenancy_id) REFERENCES tenancies (agency_id, id),
      CONSTRAINT tenancy_deposits_scheme CHECK (held_by <> 'scheme' OR scheme_name <> ''),
      CONSTRAINT tenancy_deposits_protected CHECK (
        protected_on IS NULL OR protected_on >= received_on
      ),
      CONSTRAINT tenancy_deposits_text CHECK (
        (scheme_name = '' OR scheme_name ~ '[^[:space:]]')
        AND (reference = '' OR reference ~ '[^[:space:]]')
        AND (note = '' OR note ~ '[^[:space:]]')
      ),
      CONSTRAINT tenancy_deposits_text_purge CHECK (
        purged_at IS NULL OR (reference = '' AND note = '')
      )
    )
    """,
    """
    CREATE FUNCTION tenancy_deposits_insert_guard() RETURNS trigger LANGUAGE plpgsql AS $fn$
    BEGIN
      IF NOT EXISTS (
           SELECT 1 FROM tenancies t
           WHERE t.id = NEW.tenancy_id AND t.status IN ('active', 'ended')) THEN
        RAISE EXCEPTION 'a deposit is recorded only on an active or ended tenancy'
          USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER tenancy_deposits_insert_guard BEFORE INSERT ON tenancy_deposits
      FOR EACH ROW EXECUTE FUNCTION tenancy_deposits_insert_guard()
    """,
    """
    CREATE FUNCTION tenancy_deposits_guard() RETURNS trigger LANGUAGE plpgsql AS $fn$
    BEGIN
      IF OLD.purged_at IS NOT NULL THEN
        RAISE EXCEPTION 'a purged deposit record never changes' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.id IS DISTINCT FROM OLD.id
         OR NEW.agency_id IS DISTINCT FROM OLD.agency_id
         OR NEW.tenancy_id IS DISTINCT FROM OLD.tenancy_id
         OR NEW.created_by IS DISTINCT FROM OLD.created_by
         OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'a deposit record keeps its tenancy and creator'
          USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER tenancy_deposits_guard BEFORE UPDATE ON tenancy_deposits
      FOR EACH ROW EXECUTE FUNCTION tenancy_deposits_guard()
    """,
    # --- Deductions (spec 6.2): per property; reversed, never edited; blanked by retention -------
    """
    CREATE TABLE rent_deductions (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL REFERENCES agencies (id),
      property_id uuid NOT NULL,
      dated_on date NOT NULL,
      category text NOT NULL CHECK (category IN ('management_fee', 'repair', 'other')),
      description text NOT NULL DEFAULT '' CHECK (char_length(description) <= 200),
      amount_pence bigint NOT NULL CHECK (amount_pence > 0 AND amount_pence <= 100000000),
      request_key uuid NOT NULL,
      created_by uuid NOT NULL REFERENCES users (id),
      created_at timestamptz NOT NULL DEFAULT now(),
      reversed_at timestamptz,
      reversed_by uuid REFERENCES users (id),
      reversal_reason text NOT NULL DEFAULT '' CHECK (char_length(reversal_reason) <= 500),
      purged_at timestamptz,
      UNIQUE (agency_id, id),
      UNIQUE (property_id, request_key),
      FOREIGN KEY (agency_id, property_id) REFERENCES properties (agency_id, id),
      CONSTRAINT rent_deductions_description CHECK (
        description ~ '[^[:space:]]' OR (description = '' AND purged_at IS NOT NULL)
      ),
      CONSTRAINT rent_deductions_reversal CHECK (
        (reversed_at IS NULL AND reversed_by IS NULL AND reversal_reason = '')
        OR (reversed_at IS NOT NULL AND reversed_by IS NOT NULL
            AND (reversal_reason ~ '[^[:space:]]'
                 OR (reversal_reason = '' AND purged_at IS NOT NULL)))
      ),
      CONSTRAINT rent_deductions_text_purge CHECK (
        purged_at IS NULL OR (description = '' AND reversal_reason = '')
      )
    )
    """,
    "CREATE INDEX rent_deductions_property_idx ON rent_deductions (property_id, dated_on)",
    """
    CREATE FUNCTION rent_deductions_guard() RETURNS trigger LANGUAGE plpgsql AS $fn$
    BEGIN
      IF OLD.purged_at IS NOT NULL THEN
        RAISE EXCEPTION 'a purged deduction never changes' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.id IS DISTINCT FROM OLD.id
         OR NEW.agency_id IS DISTINCT FROM OLD.agency_id
         OR NEW.property_id IS DISTINCT FROM OLD.property_id
         OR NEW.dated_on IS DISTINCT FROM OLD.dated_on
         OR NEW.category IS DISTINCT FROM OLD.category
         OR NEW.amount_pence IS DISTINCT FROM OLD.amount_pence
         OR NEW.request_key IS DISTINCT FROM OLD.request_key
         OR NEW.created_by IS DISTINCT FROM OLD.created_by
         OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'a deduction is never edited' USING ERRCODE = 'check_violation';
      END IF;
      IF OLD.reversed_at IS NULL AND NEW.reversed_at IS NOT NULL AND NEW.purged_at IS NOT NULL THEN
        RAISE EXCEPTION 'a deduction is not reversed and purged at once'
          USING ERRCODE = 'check_violation';
      END IF;
      IF OLD.reversed_at IS NOT NULL
         AND (NEW.reversed_at IS DISTINCT FROM OLD.reversed_at
              OR NEW.reversed_by IS DISTINCT FROM OLD.reversed_by) THEN
        RAISE EXCEPTION 'a deduction is reversed once' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.reversal_reason IS DISTINCT FROM OLD.reversal_reason
         AND NOT (OLD.reversed_at IS NULL AND NEW.reversed_at IS NOT NULL)
         AND NOT (NEW.purged_at IS NOT NULL AND NEW.reversal_reason = '') THEN
        RAISE EXCEPTION 'a reversal reason is written once' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.description IS DISTINCT FROM OLD.description
         AND NOT (NEW.purged_at IS NOT NULL AND NEW.description = '') THEN
        RAISE EXCEPTION 'a deduction is never edited' USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER rent_deductions_guard BEFORE UPDATE ON rent_deductions
      FOR EACH ROW EXECUTE FUNCTION rent_deductions_guard()
    """,
    # --- Deposit certificates: a fourth evidence subject (spec 6.1) ------------------------------
    *_check("evidence_files", "subject_type", NEW_SUBJECTS),
    "ALTER TABLE evidence_files ADD COLUMN deposit_id uuid",
    """
    ALTER TABLE evidence_files ADD CONSTRAINT evidence_files_agency_id_deposit_id_fkey
      FOREIGN KEY (agency_id, deposit_id) REFERENCES tenancy_deposits (agency_id, id)
    """,
    "ALTER TABLE evidence_files DROP CONSTRAINT evidence_subject",
    EVIDENCE_SUBJECT_0022,
    EVIDENCE_GUARD_0022,
    "CREATE INDEX evidence_files_deposit_idx ON evidence_files (deposit_id)",
    "DROP INDEX evidence_files_staged_idx",
    STAGED_0022,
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
    "GRANT SELECT, INSERT ON tenancy_deposits TO app_user",
    """
    GRANT UPDATE (amount_pence, received_on, held_by, scheme_name, reference, protected_on, note,
                  updated_by, updated_at, purged_at)
      ON tenancy_deposits TO app_user
    """,
    "GRANT SELECT, INSERT ON rent_deductions TO app_user",
    """
    GRANT UPDATE (reversed_at, reversed_by, reversal_reason, description, purged_at)
      ON rent_deductions TO app_user
    """,
    "GRANT UPDATE (deposit_id) ON evidence_files TO app_user",
    # --- Permission -----------------------------------------------------------------------------
    f"""
    INSERT INTO permissions (id, key, description)
      VALUES (46, '{PERMISSION}', 'See landlord statements and export rent records')
    """,  # noqa: S608 - constants only
    f"""
    INSERT INTO role_permissions (role_id, permission_id)
      SELECT r.id, p.id FROM roles r, permissions p
      WHERE p.key = '{PERMISSION}' AND r.key IN ('{"', '".join(STATEMENT_ROLES)}')
    """,  # noqa: S608 - constants only, no user input
]

DOWNGRADE = [
    f"""
    DELETE FROM role_permissions
      WHERE permission_id IN (SELECT id FROM permissions WHERE key = '{PERMISSION}')
    """,  # noqa: S608 - constants only
    f"DELETE FROM permissions WHERE key = '{PERMISSION}'",  # noqa: S608 - constants only
    "ALTER TABLE evidence_files NO FORCE ROW LEVEL SECURITY",
    "DELETE FROM evidence_files WHERE subject_type = 'deposit'",
    "ALTER TABLE evidence_files FORCE ROW LEVEL SECURITY",
    "REVOKE UPDATE (deposit_id) ON evidence_files FROM app_user",
    "DROP INDEX evidence_files_staged_idx",
    STAGED_0018,
    "DROP INDEX evidence_files_deposit_idx",
    "ALTER TABLE evidence_files DROP CONSTRAINT evidence_subject",
    EVIDENCE_SUBJECT_0018,
    EVIDENCE_GUARD_0018,
    "ALTER TABLE evidence_files DROP CONSTRAINT evidence_files_agency_id_deposit_id_fkey",
    "ALTER TABLE evidence_files DROP COLUMN deposit_id",
    *_check("evidence_files", "subject_type", OLD_SUBJECTS),
    *(f"REVOKE ALL ON {t} FROM app_user" for t in AGENCY_TABLES),
    "DROP TABLE rent_deductions",
    "DROP TABLE tenancy_deposits",
    "DROP FUNCTION rent_deductions_guard()",
    "DROP FUNCTION tenancy_deposits_guard()",
    "DROP FUNCTION tenancy_deposits_insert_guard()",
]


def upgrade() -> None:
    # One statement per call: asyncpg cannot run multiple commands in one execute.
    for stmt in UPGRADE:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in DOWNGRADE:
        op.execute(stmt)
```

Before relying on `EVIDENCE_GUARD_0018`, check that no migration after 0018 replaced the guard:
`grep -l evidence_files_guard backend/migrations/versions/` must list only `0017_issues_complaints.py` and
`0018_inspections.py` (it did at `78e62dc`). If another file is listed, copy that file's guard text instead.

Edit `backend/app/rent/models.py`:

Find:

```python
MAX_PAUSE_NOTE = 200
```

Replace with:

```python
MAX_PAUSE_NOTE = 200
# Spec 6c, section 6.
HELD_BY = ("scheme", "landlord", "agency")
MAX_SCHEME_NAME = 100
DEDUCTION_CATEGORIES = ("management_fee", "repair", "other")
MAX_DESCRIPTION = 200
DEPOSIT_FILES_PER_BATCH = 5
MAX_DEPOSIT_FILES = 10
MAX_STATEMENT_MONTHS = 24
MAX_EXPORT_ROWS = 50_000
MAX_DEDUCTION_AGE_YEARS = 6
```

Append to the end of `backend/app/rent/models.py`:

```python


class TenancyDeposit(Base):
    """The deposit record of one tenancy (spec 6.1). A record only: it never changes the rent
    ledger. Edited by the managing side; frozen once the retention purge blanks it."""

    __tablename__ = "tenancy_deposits"
    __table_args__ = (
        ForeignKeyConstraint(["agency_id", "tenancy_id"], ["tenancies.agency_id", "tenancies.id"]),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("agencies.id"))
    tenancy_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), unique=True)
    amount_pence: Mapped[int] = mapped_column(BigInteger)
    received_on: Mapped[date] = mapped_column(Date)
    held_by: Mapped[str] = mapped_column(Text)
    scheme_name: Mapped[str] = mapped_column(Text, server_default="")
    reference: Mapped[str] = mapped_column(Text, server_default="")
    protected_on: Mapped[date | None] = mapped_column(Date)
    note: Mapped[str] = mapped_column(Text, server_default="")
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RentDeduction(Base):
    """A deduction against a property's rent on landlord statements (spec 6.2): management
    fee, repair or other. Reversed, never edited; blanked by retention."""

    __tablename__ = "rent_deductions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["agency_id", "property_id"], ["properties.agency_id", "properties.id"]
        ),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("agencies.id"))
    property_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    dated_on: Mapped[date] = mapped_column(Date)
    category: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text, server_default="")
    amount_pence: Mapped[int] = mapped_column(BigInteger)
    request_key: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    reversed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reversed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    reversal_reason: Mapped[str] = mapped_column(Text, server_default="")
    purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
```

Edit `backend/app/evidence/models.py`:

Find:

```python
SUBJECT_TYPES = ("issue", "complaint", "inspection")
```

Replace with:

```python
SUBJECT_TYPES = ("issue", "complaint", "inspection", "deposit")  # deposit: spec 6c, 6.1
```

Find:

```python
        ForeignKeyConstraint(
            ["agency_id", "inspection_id"], ["inspections.agency_id", "inspections.id"]
        ),
    )
```

Replace with:

```python
        ForeignKeyConstraint(
            ["agency_id", "inspection_id"], ["inspections.agency_id", "inspections.id"]
        ),
        ForeignKeyConstraint(
            ["agency_id", "deposit_id"], ["tenancy_deposits.agency_id", "tenancy_deposits.id"]
        ),
    )
```

Find:

```python
    inspection_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
```

Replace with:

```python
    inspection_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    deposit_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
```

- [ ] **Step 4: Run the tests and the gate**

Run: `cd backend && uv run pytest -q tests/integration/test_rent_deposits_schema.py tests/integration/test_reference_data.py tests/integration/test_models_match_schema.py tests/integration/test_migrations_roundtrip.py tests/integration/test_migrations_nonsuperuser.py`
Expected: PASS. Then the backend gate from the overview.

- [ ] **Step 5: Commit**

```bash
git add backend/migrations/versions/0022_deposits_statements.py backend/app/rent/models.py backend/app/evidence/models.py backend/tests/factories.py backend/tests/integration/test_reference_data.py backend/tests/integration/test_rent_deposits_schema.py
git commit -m "feat(rent): deposit and deduction tables, deposit evidence column, statements permission" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---
### Task B-2: Deposit records - read and save

`GET /tenancies/{id}/deposit` answers everyone who can see the tenancy's rent (`rent.view` and the tenancy
resolver); `PUT` records or edits it (`rent.manage`), on an active or ended tenancy only (D1). Saves of one
tenancy run one at a time (property share, tenancy update, deposit update) and every save that changes a field is
audited as `rent.deposit` with the changed field names (D4, D17). "Not recorded as protected" is a flag for the
managing side only (D3). The rent ledger is never touched.

**Files:**

- Create: `backend/app/rent/deposits.py`
- Modify: `backend/app/rent/schemas.py`
- Modify: `backend/app/rent/router.py`
- Modify: `backend/tests/isolation/test_isolation_matrix.py`
- Create: `backend/tests/integration/test_rent_deposits_api.py`

**Interfaces:**

- Consumes: `app.rent.repository.tenancy_facts`, `lock_property`, `user_names`; `app.rent.service._amount`,
  `_no_control_characters`, `AMOUNT`, `REFERENCE_LENGTH`, `NOTE_LENGTH`, `DATE_TOO_EARLY`, `TENANCY`;
  `app.cases.people.managing_label`; `app.evidence.files.files_of`, `refresh`, `to_out` (files are empty until B-3).
- Produces: `app.rent.deposits.get(ctx, tenancy_id, files=None) -> DepositOut`, `save(ctx, tenancy_id, body) -> None`,
  `get_row(db, tenancy_id, *, for_update=False) -> DepositRow | None`, `DepositRow`, `KIND = "deposit"`, the
  messages; schemas `HeldBy`, `DepositIn`, `DepositOut`; routes `GET`/`PUT /api/v1/tenancies/{tenancy_id}/deposit`.

- [ ] **Step 1: Write the failing tests**

New file `backend/tests/integration/test_rent_deposits_api.py`:

```python
from datetime import date, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.rent.schedule import nth_due
from app.viewings.rules import london_today
from tests.auth_helpers import bearer_for_role
from tests.factories import (
    audit_rows,
    create_property,
    create_self_managed_workspace,
    create_tenancy,
    create_user,
)
from tests.fakes import FakeIdentityProvider
from tests.integration.test_conversations_api import _world
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
TODAY = london_today()
SECRET = "REF-SECRET-77"


def _body(**changes: Any) -> dict[str, Any]:
    return {
        "amount_pence": 120000,
        "received_on": TODAY.isoformat(),
        "held_by": "scheme",
        "scheme_name": "Deposit Protection",
        "reference": SECRET,
        "protected_on": None,
        "note": "Paid with the first month",
    } | changes


async def _get(client: AsyncClient, tenancy: UUID, h: dict[str, str]) -> dict[str, Any]:
    r = await client.get(f"/api/v1/tenancies/{tenancy}/deposit", headers=h)
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()
    return out


async def _put(client: AsyncClient, tenancy: UUID, h: dict[str, str], **changes: Any) -> Any:
    return await client.put(f"/api/v1/tenancies/{tenancy}/deposit", headers=h, json=_body(**changes))


async def _entries(engine: AsyncEngine, agency: UUID, tenancy: UUID) -> int:
    async with engine.connect() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, false)"), {"a": str(agency)})
        count: int = (
            await conn.execute(
                text("SELECT count(*) FROM rent_entries WHERE tenancy_id = :t"), {"t": tenancy}
            )
        ).scalar_one()
    return count


async def test_the_managing_side_records_and_edits_a_deposit_and_others_read_it(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    empty = await _get(client, w["tenancy"], w["staff"])
    assert empty["recorded"] is False and empty["can_record"] is True
    assert empty["amount_pence"] is None and empty["files"] == []
    assert empty["unprotected_notice"] is False and empty["today"] == TODAY.isoformat()

    r = await _put(client, w["tenancy"], w["staff"])
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["recorded"] is True and out["amount_pence"] == 120000
    assert out["held_by"] == "scheme" and out["reference"] == SECRET
    assert out["unprotected_notice"] is True  # "Not recorded as protected" (spec 6.1)
    assert out["can_edit"] is True and out["can_record"] is False

    # Tenants and landlords read the record and its note; no notice and no edit for them.
    for h, who in ((w["tenant_h"], "Agent"), (w["landlord_h"], None)):
        seen = await _get(client, w["tenancy"], h)
        assert seen["recorded"] is True and seen["note"] == "Paid with the first month"
        assert seen["unprotected_notice"] is False and seen["can_edit"] is False
        if who is not None:
            assert seen["updated_by"] == who

    protected = (TODAY - timedelta(days=1)) if TODAY.day > 1 else TODAY
    r = await _put(
        client,
        w["tenancy"],
        w["staff"],
        received_on=protected.isoformat(),
        protected_on=TODAY.isoformat(),
        held_by="agency",
        scheme_name="",
    )
    assert r.status_code == 200, r.text
    assert r.json()["unprotected_notice"] is False and r.json()["protected_on"] == TODAY.isoformat()

    # Saving the same values again changes nothing and is not audited.
    again = await client.put(
        f"/api/v1/tenancies/{w['tenancy']}/deposit",
        headers=w["staff"],
        json=_body(
            received_on=protected.isoformat(),
            protected_on=TODAY.isoformat(),
            held_by="agency",
            scheme_name="",
        ),
    )
    assert again.status_code == 200

    rows = await audit_rows(migrator_engine, w["agency"], "rent.deposit")
    assert [r["metadata"]["change"] for r in rows] == ["recorded", "changed"]
    assert rows[0]["target_type"] == "tenancy" and rows[0]["target_id"] == str(w["tenancy"])
    assert set(rows[1]["metadata"]["fields"]) >= {"held_by", "scheme_name", "protected_on"}
    assert rows[1]["metadata"]["protected"] is True and rows[1]["metadata"]["held_by"] == "agency"
    for row in rows:  # never the reference, scheme name or note (spec 7)
        flat = str(row["metadata"])
        assert SECRET not in flat and "Deposit Protection" not in flat and "first month" not in flat

    # A deposit never changes the rent ledger (spec 6.1).
    assert await _entries(migrator_engine, w["agency"], w["tenancy"]) == 0


async def test_deposit_rules(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    earliest = nth_due(date.today(), "monthly", -12)  # a year before the factory's start date
    cases: list[tuple[dict[str, Any], str, str]] = [
        ({"amount_pence": 0}, "amount_pence", "Enter an amount between £0.01 and £1,000,000"),
        ({"amount_pence": None}, "amount_pence", "Enter an amount between £0.01 and £1,000,000"),
        ({"received_on": None}, "received_on", "Enter the date the deposit was received"),
        (
            {"received_on": (TODAY + timedelta(days=1)).isoformat()},
            "received_on",
            "A deposit cannot be dated in the future",
        ),
        ({"held_by": "bank"}, "held_by", "Choose who holds the deposit"),
        ({"scheme_name": "  "}, "scheme_name", "Enter the scheme name"),
        ({"scheme_name": "S" * 101}, "scheme_name", "Enter up to 100 characters"),
        ({"reference": "R" * 101}, "reference", "Enter up to 100 characters"),
        ({"reference": "a\x00b"}, "reference", "Remove any control characters"),
        (
            {"protected_on": (TODAY + timedelta(days=1)).isoformat()},
            "protected_on",
            "A protection date cannot be in the future",
        ),
        (
            {
                "received_on": TODAY.isoformat(),
                "protected_on": (TODAY - timedelta(days=1)).isoformat(),
            },
            "protected_on",
            "The protection date cannot be before the deposit was received",
        ),
        ({"note": "N" * 501}, "note", "Enter up to 500 characters"),
    ]
    cases.append(
        (
            {"received_on": (earliest - timedelta(days=1)).isoformat()},
            "received_on",
            f"Enter a date on or after {earliest.day} {earliest:%b %Y}",
        )
    )
    for changes, field, message in cases:
        r = await _put(client, w["tenancy"], w["staff"], **changes)
        assert r.status_code == 422, (changes, r.text)
        [error] = r.json()["errors"]
        assert (error["loc"][-1], error["msg"]) == (field, message)

    draft = await create_tenancy(migrator_engine, w["agency"], w["property"])
    r = await _put(client, draft, w["staff"])
    assert (r.status_code, r.json()["detail"]) == (
        409,
        "A deposit can only be recorded on an active or ended tenancy",
    )
    for h in (w["tenant_h"], w["landlord_h"]):
        assert (await _put(client, w["tenancy"], h)).status_code == 403
    r = await client.get(f"/api/v1/tenancies/{w['other_tenancy']}/deposit", headers=w["tenant_h"])
    assert (r.status_code, r.json()["detail"]) == (404, "tenancy not found")
    r = await client.get(f"/api/v1/tenancies/{uuid4()}/deposit", headers=w["staff"])
    assert r.status_code == 404


async def test_a_self_managed_workspace_cannot_say_the_agency_holds_it(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    owner = await create_user(migrator_engine)
    workspace, _ = await create_self_managed_workspace(migrator_engine, owner)
    prop = await create_property(migrator_engine, workspace)
    tenancy = await create_tenancy(migrator_engine, workspace, prop, status="active")
    h = (await bearer_for_role(issuer, idp, migrator_engine, "owner_landlord", workspace, owner))[
        "headers"
    ]
    r = await _put(client, tenancy, h, held_by="agency", scheme_name="")
    assert r.status_code == 422 and r.json()["errors"][0]["msg"] == "Choose who holds the deposit"
    assert (await _put(client, tenancy, h, held_by="landlord", scheme_name="")).status_code == 200


async def test_an_ended_tenancy_keeps_an_editable_deposit(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine, tenancy_status="ended")
    assert (await _put(client, w["tenancy"], w["staff"])).status_code == 200
    out = await _get(client, w["tenancy"], w["staff"])
    assert out["tenancy_status"] == "ended" and out["can_edit"] is True
```

Edits to `backend/tests/isolation/test_isolation_matrix.py`:

Find:

```python
    create_conversation,
    create_evidence,
```

Replace with:

```python
    create_conversation,
    create_deposit,
    create_evidence,
```

Find:

```python
    rent_entry = await create_rent_entry(
        engine, agency, rent_tenancy, created_by, effective_on=started
    )
    return {
```

Replace with:

```python
    rent_entry = await create_rent_entry(
        engine, agency, rent_tenancy, created_by, effective_on=started
    )
    deposit = await create_deposit(engine, agency, rent_tenancy, created_by, received_on=started)
    return {
```

Find:

```python
        "rent_entry": rent_entry,
        "version": 1,
```

Replace with:

```python
        "rent_entry": rent_entry,
        "deposit": deposit,
        "version": 1,
```

Find:

```python
        {"paused": True, "note": "Hi"},
        "rent.manage",
    ),
```

Replace with:

```python
        {"paused": True, "note": "Hi"},
        "rent.manage",
    ),
    # Deposits (spec 6c, 6.1): access is the tenancy's.
    ("GET", "/api/v1/tenancies/{rent_tenancy}/deposit", None, "rent.view"),
    (
        "PUT",
        "/api/v1/tenancies/{rent_tenancy}/deposit",
        {"amount_pence": 100, "received_on": "2026-01-01", "held_by": "landlord"},
        "rent.manage",
    ),
```

Find:

```python
        "AND e.reversed_at IS NOT NULL) FROM rent_accounts a WHERE a.tenancy_id = :id",
        "rent_tenancy",
    ),
]
```

Replace with:

```python
        "AND e.reversed_at IS NOT NULL) FROM rent_accounts a WHERE a.tenancy_id = :id",
        "rent_tenancy",
    ),
    (
        "SELECT d.amount_pence, d.held_by, d.reference, d.note, d.updated_at, d.purged_at, "
        "(SELECT count(*) FROM evidence_files e WHERE e.deposit_id = d.id) "
        "FROM tenancy_deposits d WHERE d.tenancy_id = :id",
        "rent_tenancy",
    ),
]
```

(The `received_on` of the matrix body may fall outside the allowed dates as the years pass; the positive controls
then get a 422, which still proves the route is neither 403 nor 404.)

- [ ] **Step 2: Run them and see them fail**

Run: `cd backend && uv run pytest -q tests/integration/test_rent_deposits_api.py tests/isolation/test_isolation_matrix.py -k "deposit or covers_every_route or unreachable or own"`
Expected: FAIL (404 for the new routes; the coverage test lists them as stale).

- [ ] **Step 3: Write the schemas, the module and the routes**

Edit `backend/app/rent/schemas.py`:

Find:

```python
RentFilter = Literal["all", "arrears", "untracked"]
```

Replace with:

```python
RentFilter = Literal["all", "arrears", "untracked"]
HeldBy = Literal["scheme", "landlord", "agency"]
```

Find:

```python
class ReminderPauseIn(BaseModel):
```

Replace with:

```python
class DepositIn(BaseModel):
    """Spec 6c, 6.1. Loose on purpose: the service checks it so the messages match the plan."""

    amount_pence: int | None = None
    received_on: date | None = None
    held_by: str = Field(default="", max_length=40)
    scheme_name: str = Field(default="", max_length=10_000)
    reference: str = Field(default="", max_length=10_000)
    protected_on: date | None = None
    note: str = Field(default="", max_length=10_000)


class ReminderPauseIn(BaseModel):
```

Append to the end of `backend/app/rent/schemas.py` (the `FileOut` import goes with the others at the top):

Find:

```python
from app.properties.schemas import RentFrequency, TenancyStatus
```

Replace with:

```python
from app.evidence.schemas import FileOut
from app.properties.schemas import RentFrequency, TenancyStatus
```

Then append:

```python


class DepositOut(BaseModel):
    """A tenancy's deposit record (spec 6.1). Every field is None (text empty) until recorded.
    `unprotected_notice` ("Not recorded as protected") is for the managing side only; no
    deadline or compliance statement exists anywhere."""

    tenancy_id: UUID
    tenancy_status: TenancyStatus
    recorded: bool
    purged: bool
    amount_pence: int | None
    received_on: date | None
    held_by: HeldBy | None
    scheme_name: str
    reference: str
    protected_on: date | None
    note: str
    unprotected_notice: bool
    updated_by: str | None  # a name; "Agent" or "Owner" for tenants
    updated_at: datetime | None
    today: date  # Europe/London: the latest date received or protected
    earliest_received_on: date
    files: list[FileOut]
    can_record: bool
    can_edit: bool
    can_add_files: bool
```

New file `backend/app/rent/deposits.py`:

```python
"""Deposit records (spec 6c, 6.1): one per tenancy, recorded and edited by the managing side,
read by everyone who can see the tenancy's rent, with certificate files through the evidence
pipeline (B-3).

A deposit is a record only: it never changes the rent ledger, and the only wording about
protection is "Not recorded as protected", for the managing side, while no protection date is
recorded. No deadline and no compliance statement. Saves of one tenancy run one at a time
(property share, tenancy update, deposit update). Every save that changes something is audited
with the changed field names, the amount, who holds it and whether a protection date is
recorded; never the reference, the scheme name or the note."""

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.access.resources import require_resource
from app.access.service import audit
from app.auth.deps import Ctx
from app.cases.people import managing_label
from app.core.documents import DocumentStore
from app.core.errors import Conflict, NotFound
from app.core.scanning import Scanner
from app.evidence import files as evidence
from app.rent import repository as repo
from app.rent.models import (
    HELD_BY,
    MAX_DEPOSIT_FILES,
    MAX_NOTE,
    MAX_REFERENCE,
    MAX_SCHEME_NAME,
    TRACKABLE_STATUSES,
    TenancyDeposit,
)
from app.rent.schedule import nth_due
from app.rent.schemas import DepositIn, DepositOut
from app.rent.service import (
    DATE_TOO_EARLY,
    NOTE_LENGTH,
    REFERENCE_LENGTH,
    TENANCY,
    _amount,
    _no_control_characters,
)
from app.viewings.rules import invalid, london_today

KIND = "deposit"  # the evidence subject of certificate files
NOT_RECORDABLE = "A deposit can only be recorded on an active or ended tenancy"
RECORD_FIRST = "Record the deposit first"
PURGED = "This deposit record was removed under the retention policy"
CHOOSE_RECEIVED = "Enter the date the deposit was received"
FUTURE_RECEIVED = "A deposit cannot be dated in the future"
CHOOSE_HELD_BY = "Choose who holds the deposit"
GIVE_SCHEME = "Enter the scheme name"
FUTURE_PROTECTED = "A protection date cannot be in the future"
PROTECTED_BEFORE_RECEIVED = "The protection date cannot be before the deposit was received"
FIELDS = (
    "amount_pence",
    "received_on",
    "held_by",
    "scheme_name",
    "reference",
    "protected_on",
    "note",
)


@dataclass(frozen=True)
class DepositRow:
    id: UUID
    tenancy_id: UUID
    amount_pence: int
    received_on: date
    held_by: str
    scheme_name: str
    reference: str
    protected_on: date | None
    note: str
    updated_by: UUID
    updated_at: datetime
    purged_at: datetime | None


_COLUMNS = (
    TenancyDeposit.id,
    TenancyDeposit.tenancy_id,
    TenancyDeposit.amount_pence,
    TenancyDeposit.received_on,
    TenancyDeposit.held_by,
    TenancyDeposit.scheme_name,
    TenancyDeposit.reference,
    TenancyDeposit.protected_on,
    TenancyDeposit.note,
    TenancyDeposit.updated_by,
    TenancyDeposit.updated_at,
    TenancyDeposit.purged_at,
)


async def get_row(
    db: AsyncSession, tenancy_id: UUID, *, for_update: bool = False
) -> DepositRow | None:
    stmt = select(*_COLUMNS).where(TenancyDeposit.tenancy_id == tenancy_id)
    if for_update:
        stmt = stmt.with_for_update()
    row = (await db.execute(stmt)).one_or_none()
    return DepositRow(*row) if row else None


def earliest_received(tenancy: repo.TenancyFacts) -> date:
    """A deposit may be taken up to a year before the tenancy starts (D2)."""
    return nth_due(tenancy.start_date, "monthly", -12)


def _held_by_options(ctx: Ctx) -> tuple[str, ...]:
    """A self-managed workspace has no agency to hold the money (D2)."""
    return HELD_BY if ctx.agency_kind == "agency" else tuple(h for h in HELD_BY if h != "agency")


def _text(field: str, value: str, limit: int, message: str, *, multiline: bool = False) -> str:
    value = value.strip()
    if len(value) > limit:
        raise invalid(field, message, None)
    _no_control_characters(field, value, allowed="\n\r\t" if multiline else "")
    return value


def check(ctx: Ctx, body: DepositIn, tenancy: repo.TenancyFacts, today: date) -> dict[str, Any]:
    """The stored values of a save; raises the plan's 422s, in form order."""
    amount = _amount("amount_pence", body.amount_pence)
    received = body.received_on
    if received is None:
        raise invalid("received_on", CHOOSE_RECEIVED, None)
    if received > today:
        raise invalid("received_on", FUTURE_RECEIVED, received.isoformat())
    earliest = earliest_received(tenancy)
    if received < earliest:
        raise invalid(
            "received_on",
            DATE_TOO_EARLY.format(f"{earliest.day} {earliest:%b %Y}"),
            received.isoformat(),
        )
    if body.held_by not in _held_by_options(ctx):
        raise invalid("held_by", CHOOSE_HELD_BY, body.held_by)
    scheme = _text("scheme_name", body.scheme_name, MAX_SCHEME_NAME, REFERENCE_LENGTH)
    if body.held_by == "scheme" and not scheme:
        raise invalid("scheme_name", GIVE_SCHEME, None)
    reference = _text("reference", body.reference, MAX_REFERENCE, REFERENCE_LENGTH)
    protected = body.protected_on
    if protected is not None and protected > today:
        raise invalid("protected_on", FUTURE_PROTECTED, protected.isoformat())
    if protected is not None and protected < received:
        raise invalid("protected_on", PROTECTED_BEFORE_RECEIVED, protected.isoformat())
    note = _text("note", body.note, MAX_NOTE, NOTE_LENGTH, multiline=True)
    return {
        "amount_pence": amount,
        "received_on": received,
        "held_by": body.held_by,
        "scheme_name": scheme,
        "reference": reference,
        "protected_on": protected,
        "note": note,
    }


async def _audit(ctx: Ctx, action: str, tenancy_id: UUID, **metadata: object) -> None:
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action=action,
        outcome="allowed",
        target_type=TENANCY,
        target_id=str(tenancy_id),
        metadata=dict(metadata),
    )


@dataclass(frozen=True)
class Locked:
    tenancy: repo.TenancyFacts
    deposit: DepositRow | None


async def lock(ctx: Ctx, tenancy_id: UUID) -> Locked:
    """Property (share), tenancy (update: one save of a tenancy at a time), deposit (update);
    everything re-read under the locks."""
    found = await repo.tenancy_facts(ctx.db, tenancy_id)
    if found is None:
        raise NotFound(f"{TENANCY} not found")
    await repo.lock_property(ctx.db, found.property_id)
    tenancy = await repo.tenancy_facts(ctx.db, tenancy_id, lock="update")
    if tenancy is None:  # pragma: no cover - tenancies are never deleted once active
        raise NotFound(f"{TENANCY} not found")
    return Locked(tenancy, await get_row(ctx.db, tenancy_id, for_update=True))


def writable(deposit: DepositRow | None) -> DepositRow:
    if deposit is None:
        raise Conflict(RECORD_FIRST)
    if deposit.purged_at is not None:
        raise Conflict(PURGED)
    return deposit


def _summary(values: dict[str, Any]) -> dict[str, object]:
    """What the audit may hold: the amount, who holds it, whether it is protected."""
    return {
        "amount_pence": values["amount_pence"],
        "held_by": values["held_by"],
        "protected": values["protected_on"] is not None,
    }


async def save(ctx: Ctx, tenancy_id: UUID, body: DepositIn) -> None:
    """Record the deposit, or change it (last save wins, D4). Saving it unchanged does nothing."""
    await require_resource(ctx, TENANCY, tenancy_id)
    found = await repo.tenancy_facts(ctx.db, tenancy_id)
    if found is None:  # pragma: no cover - the resolver just saw it
        raise NotFound(f"{TENANCY} not found")
    values = check(ctx, body, found, london_today())
    locked = await lock(ctx, tenancy_id)
    if locked.tenancy.status not in TRACKABLE_STATUSES:
        raise Conflict(NOT_RECORDABLE)
    current = locked.deposit
    if current is None:
        deposit_id: UUID = (
            await ctx.db.execute(
                insert(TenancyDeposit)
                .values(
                    agency_id=ctx.agency_id,
                    tenancy_id=tenancy_id,
                    created_by=ctx.user_id,
                    updated_by=ctx.user_id,
                    **values,
                )
                .returning(TenancyDeposit.id)
            )
        ).scalar_one()
        changed = [f for f in FIELDS if values[f] not in (None, "")]
        await _audit(
            ctx,
            "rent.deposit",
            tenancy_id,
            deposit_id=str(deposit_id),
            change="recorded",
            fields=changed,
            **_summary(values),
        )
        return
    if current.purged_at is not None:
        raise Conflict(PURGED)
    changed = [f for f in FIELDS if getattr(current, f) != values[f]]
    if not changed:
        return
    await ctx.db.execute(
        update(TenancyDeposit)
        .where(TenancyDeposit.id == current.id)
        .values(updated_by=ctx.user_id, updated_at=func.now(), **values)
    )
    await _audit(
        ctx,
        "rent.deposit",
        tenancy_id,
        deposit_id=str(current.id),
        change="changed",
        fields=changed,
        **_summary(values),
    )


async def _updated_by(ctx: Ctx, user_id: UUID) -> str:
    """A name, except for tenants, who see the managing side's label."""
    if ctx.role_key == "tenant":
        return managing_label(ctx)
    return (await repo.user_names(ctx.db, {user_id})).get(user_id, "")


async def get(
    ctx: Ctx, tenancy_id: UUID, files: tuple[DocumentStore, Scanner] | None = None
) -> DepositOut:
    """The record as the caller sees it. With `files` the scan results of pending certificate
    files are read again (the caller commits)."""
    await require_resource(ctx, TENANCY, tenancy_id)
    tenancy = await repo.tenancy_facts(ctx.db, tenancy_id)
    if tenancy is None:  # pragma: no cover - the resolver just saw it
        raise NotFound(f"{TENANCY} not found")
    row = await get_row(ctx.db, tenancy_id)
    manage = ctx.has("rent.manage")
    recordable = tenancy.status in TRACKABLE_STATUSES
    stored: list[evidence.FileRow] = []
    if row is not None:
        stored = [f for f in await evidence.files_of(ctx.db, KIND, row.id) if f.purged_at is None]
    if files is not None and stored:
        stored = await evidence.refresh(ctx.db, files[0], files[1], stored)
    editable = manage and row is not None and row.purged_at is None
    return DepositOut(
        tenancy_id=tenancy_id,
        tenancy_status=tenancy.status,
        recorded=row is not None,
        purged=row is not None and row.purged_at is not None,
        amount_pence=row.amount_pence if row else None,
        received_on=row.received_on if row else None,
        held_by=row.held_by if row else None,
        scheme_name=row.scheme_name if row else "",
        reference=row.reference if row else "",
        protected_on=row.protected_on if row else None,
        note=row.note if row else "",
        unprotected_notice=manage and row is not None and row.protected_on is None,
        updated_by=await _updated_by(ctx, row.updated_by) if row else None,
        updated_at=row.updated_at if row else None,
        today=london_today(),
        earliest_received_on=earliest_received(tenancy),
        files=[evidence.to_out(f) for f in stored],
        can_record=manage and recordable and row is None,
        can_edit=editable,
        can_add_files=editable and len(stored) < MAX_DEPOSIT_FILES,
    )
```

Edit `backend/app/rent/router.py`:

Find:

```python
from fastapi import APIRouter, Depends
```

Replace with:

```python
from fastapi import APIRouter, Depends, Request
```

Find:

```python
from app.rent import reminder_settings, service
from app.rent.schemas import (
    AdjustmentIn,
```

Replace with:

```python
from app.core.documents import DocumentStore
from app.core.scanning import Scanner
from app.rent import deposits, reminder_settings, service
from app.rent.schemas import (
    AdjustmentIn,
    DepositIn,
    DepositOut,
```

Append to the end of `backend/app/rent/router.py`:

```python


# ---- Deposits (spec 6c, 6.1) ----------------------------------------------------------------


def _files(request: Request) -> tuple[DocumentStore, Scanner] | None:
    """Pending scan results are read again when the document store is configured."""
    if request.app.state.settings.documents_bucket:
        return request.app.state.documents, request.app.state.scanner
    return None


@router.get("/tenancies/{tenancy_id}/deposit", response_model=DepositOut)
async def get_deposit(tenancy_id: UUID, request: Request, ctx: Ctx = Depends(_view)) -> DepositOut:
    files = _files(request)
    out = await deposits.get(ctx, tenancy_id, files)
    if files is not None:
        await ctx.db.commit()  # scan results read meanwhile
    return out


@router.put(
    "/tenancies/{tenancy_id}/deposit", response_model=DepositOut, dependencies=WRITE_LIMIT
)
async def save_deposit(
    tenancy_id: UUID, body: DepositIn, request: Request, ctx: Ctx = Depends(_manage)
) -> DepositOut:
    await deposits.save(ctx, tenancy_id, body)
    out = await deposits.get(ctx, tenancy_id, _files(request))
    await ctx.db.commit()
    return out
```

- [ ] **Step 4: Run the tests and the gate**

Run: `cd backend && uv run pytest -q tests/integration/test_rent_deposits_api.py tests/isolation/test_isolation_matrix.py`
Expected: PASS. Then the backend gate.

- [ ] **Step 5: Commit**

```bash
git add backend/app/rent/deposits.py backend/app/rent/schemas.py backend/app/rent/router.py backend/tests/isolation/test_isolation_matrix.py backend/tests/integration/test_rent_deposits_api.py
git commit -m "feat(rent): record, edit and read a tenancy's deposit" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---
### Task B-3: Deposit certificate files through the evidence pipeline

Certificates are evidence files of a fourth subject, `deposit` (D6): presigned upload, confirm (cleaned,
hashed, scanned), then linked to the deposit, up to 5 per call and 10 per deposit, by `rent.manage` once the
deposit is recorded. Whoever can see the deposit's tenancy opens them through the existing evidence download and
thumbnail routes, which now also accept `rent.view`. `evidence.link` checks "linked to no record" with the file's
own subject column instead of naming each subject (D23). The 24-hour staged-file purge never touches a deposit
file.

**Files:**

- Modify: `backend/app/evidence/files.py`
- Modify: `backend/app/evidence/router.py`
- Modify: `backend/app/cases/retention.py`
- Modify: `backend/app/rent/deposits.py`
- Modify: `backend/app/rent/schemas.py`
- Modify: `backend/app/rent/router.py`
- Modify: `backend/tests/isolation/test_isolation_matrix.py`
- Create: `backend/tests/integration/test_rent_deposits_files_api.py`

**Interfaces:**

- Consumes: B-2's `deposits.lock`, `writable`, `get_row`, `KIND`; `app.evidence.files.presign`, `link`, `Staging`,
  `register_subject`, `Subject`, `Limits`; the test helpers `stage` and `confirm` of
  `tests/integration/test_evidence_api.py`.
- Produces: `FileRow.deposit_id`; the registered subject `deposit` (view permission `rent.view`, limits 5 and
  10, messages "You can add up to {limit} files at a time" and "This deposit already has the maximum of {limit}
  files"); `deposits.presign(ctx, request, store, tenancy_id, body)`, `deposits.attach(ctx, request, tenancy_id,
  file_ids) -> int`; schema `DepositFilesIn`; routes `POST /api/v1/tenancies/{tenancy_id}/deposit/files/presign`
  and `POST /api/v1/tenancies/{tenancy_id}/deposit/files`; audit `rent.deposit_files`.

- [ ] **Step 1: Write the failing tests**

New file `backend/tests/integration/test_rent_deposits_files_api.py`:

```python
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from app.cases.retention import purge_cases
from tests.factories import audit_rows, create_deposit, create_evidence
from tests.fakes import FakeDocumentStore, FakeIdentityProvider
from tests.integration.test_conversations_api import _exec, _world
from tests.integration.test_evidence_api import PDF, confirm, stage
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration


async def _attach(client: AsyncClient, w: dict[str, Any], ids: list[UUID]) -> Any:
    return await client.post(
        f"/api/v1/tenancies/{w['tenancy']}/deposit/files",
        headers=w["staff"],
        json={"file_ids": [str(i) for i in ids]},
    )


async def test_certificates_are_uploaded_linked_and_opened_by_whoever_sees_the_deposit(
    app: FastAPI,
    client: AsyncClient,
    documents: FakeDocumentStore,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    url = f"/api/v1/tenancies/{w['tenancy']}/deposit/files/presign"
    body = {"filename": "certificate.pdf", "size_bytes": 1000}
    r = await client.post(url, headers=w["staff"], json=body)
    assert (r.status_code, r.json()["detail"]) == (409, "Record the deposit first")

    deposit = await create_deposit(migrator_engine, w["agency"], w["tenancy"], w["staff_user"])
    r = await client.post(url, headers=w["staff"], json=body)
    assert r.status_code == 200, r.text
    assert r.json()["max_bytes"] > 0
    for h in (w["tenant_h"], w["landlord_h"]):
        assert (await client.post(url, headers=h, json=body)).status_code == 403

    file_id = await stage(app, documents, w, w["staff_user"], PDF, subject_type="deposit")
    confirmed = await confirm(client, file_id, w["staff"])
    assert confirmed.status_code == 200, confirmed.text
    r = await _attach(client, w, [file_id])
    assert r.status_code == 200, r.text
    [f] = r.json()["files"]
    assert f["id"] == str(file_id) and f["content_type"] == "application/pdf"
    [row] = await audit_rows(migrator_engine, w["agency"], "rent.deposit_files")
    assert row["metadata"] == {"deposit_id": str(deposit), "files": 1}

    await _exec(
        migrator_engine,
        w["agency"],
        "UPDATE evidence_files SET scan_status = 'clean' WHERE id = :f",
        f=file_id,
    )
    for h in (w["staff"], w["tenant_h"], w["landlord_h"]):
        seen = (await client.get(f"/api/v1/tenancies/{w['tenancy']}/deposit", headers=h)).json()
        assert [x["id"] for x in seen["files"]] == [str(file_id)]
        r = await client.get(f"/api/v1/evidence/{file_id}/download", headers=h)
        assert r.status_code == 200, r.text
    r = await client.get(f"/api/v1/evidence/{file_id}/download", headers=w["other_tenant_h"])
    assert (r.status_code, r.json()["detail"]) == (404, "file not found")


async def test_file_limits_and_unusable_files(
    app: FastAPI,
    client: AsyncClient,
    documents: FakeDocumentStore,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    deposit = await create_deposit(migrator_engine, w["agency"], w["tenancy"], w["staff_user"])
    six = [
        await create_evidence(
            migrator_engine,
            w["agency"],
            w["property"],
            w["staff_user"],
            subject_type="deposit",
            tenancy_id=w["tenancy"],
            content_type="application/pdf",
        )
        for _ in range(6)
    ]
    r = await _attach(client, w, six)
    assert r.json()["errors"][0]["msg"] == "You can add up to 5 files at a time"
    issue_file = await create_evidence(
        migrator_engine, w["agency"], w["property"], w["staff_user"], tenancy_id=w["tenancy"]
    )
    r = await _attach(client, w, [issue_file])
    assert r.json()["errors"][0]["msg"] == "One of the attached files cannot be used"
    assert (await _attach(client, w, six[:5])).status_code == 200
    for _ in range(5):
        await create_evidence(
            migrator_engine,
            w["agency"],
            w["property"],
            w["staff_user"],
            subject_type="deposit",
            tenancy_id=w["tenancy"],
            deposit_id=deposit,
            content_type="application/pdf",
        )
    r = await _attach(client, w, [six[5]])
    assert r.json()["errors"][0]["msg"] == "This deposit already has the maximum of 10 files"
    out = (await client.get(f"/api/v1/tenancies/{w['tenancy']}/deposit", headers=w["staff"])).json()
    assert len(out["files"]) == 10 and out["can_add_files"] is False


async def test_the_staged_purge_never_deletes_a_linked_deposit_file(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    app_engine: AsyncEngine,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    deposit = await create_deposit(migrator_engine, w["agency"], w["tenancy"], w["staff_user"])
    old = datetime.now(UTC) - timedelta(days=2)
    linked = await create_evidence(
        migrator_engine,
        w["agency"],
        w["property"],
        w["staff_user"],
        subject_type="deposit",
        tenancy_id=w["tenancy"],
        deposit_id=deposit,
        created_at=old,
    )
    staged = await create_evidence(
        migrator_engine,
        w["agency"],
        w["property"],
        w["staff_user"],
        subject_type="deposit",
        tenancy_id=w["tenancy"],
        created_at=old,
    )
    store = FakeDocumentStore()
    await purge_cases(app_engine, store, issue_years=6, complaint_years=6)
    assert f"evidence/{w['agency']}/deposit/{staged}" in store.deleted
    assert f"evidence/{w['agency']}/deposit/{linked}" not in store.deleted
```

Edits to `backend/tests/isolation/test_isolation_matrix.py`:

Find:

```python
        {"amount_pence": 100, "received_on": "2026-01-01", "held_by": "landlord"},
        "rent.manage",
    ),
```

Replace with:

```python
        {"amount_pence": 100, "received_on": "2026-01-01", "held_by": "landlord"},
        "rent.manage",
    ),
    (
        "POST",
        "/api/v1/tenancies/{rent_tenancy}/deposit/files/presign",
        {"filename": "a.pdf", "size_bytes": 10},
        "rent.manage",
    ),
    (
        "POST",
        "/api/v1/tenancies/{rent_tenancy}/deposit/files",
        {"file_ids": ["{evidence}"]},
        "rent.manage",
    ),
```

- [ ] **Step 2: Run them and see them fail**

Run: `cd backend && uv run pytest -q tests/integration/test_rent_deposits_files_api.py`
Expected: FAIL (the routes do not exist; `deposit` is not a registered subject).

- [ ] **Step 3: Register the subject and add the routes**

Edits to `backend/app/evidence/files.py`:

Find:

```python
from app.listings.schemas import PresignedPostOut
from app.viewings.rules import invalid
```

Replace with:

```python
from app.listings.schemas import PresignedPostOut
from app.rent.models import DEPOSIT_FILES_PER_BATCH, MAX_DEPOSIT_FILES, TenancyDeposit
from app.viewings.rules import invalid
```

Find:

```python
INSPECTION_FULL = "This inspection already has the maximum of {limit} photos and files"
```

Replace with:

```python
INSPECTION_FULL = "This inspection already has the maximum of {limit} photos and files"
DEPOSIT_TOO_MANY = "You can add up to {limit} files at a time"
DEPOSIT_FULL = "This deposit already has the maximum of {limit} files"
```

Find:

```python
    inspection_id: UUID | None
    uploaded_by: UUID
    object_key: str
```

Replace with:

```python
    inspection_id: UUID | None
    deposit_id: UUID | None
    uploaded_by: UUID
    object_key: str
```

Find:

```python
    EvidenceFile.inspection_id,
    EvidenceFile.uploaded_by,
```

Replace with:

```python
    EvidenceFile.inspection_id,
    EvidenceFile.deposit_id,
    EvidenceFile.uploaded_by,
```

Find:

```python
        inspection_id=None,
        uploaded_by=ctx.user_id,
```

Replace with:

```python
        inspection_id=None,
        deposit_id=None,
        uploaded_by=ctx.user_id,
```

Find:

```python
        and f.property_id == property_id
        and f.issue_id is None
        and f.complaint_id is None
        and f.inspection_id is None
        and f.purged_at is None
```

Replace with:

```python
        and f.property_id == property_id
        and f.record_id is None  # linked to no record of its own subject (D23)
        and f.purged_at is None
```

Find:

```python
def _case_limits(settings: Settings | None) -> Limits:
```

Replace with:

```python
async def _deposit_visible(ctx: Ctx, f: FileRow) -> bool:
    """Spec 6c, 6.1: whoever can see the deposit's tenancy (the managing side, landlords of the
    property, tenants of the tenancy)."""
    if f.deposit_id is None:
        return False
    tenancy_id = (
        await ctx.db.execute(
            select(TenancyDeposit.tenancy_id).where(TenancyDeposit.id == f.deposit_id)
        )
    ).scalar_one_or_none()
    if tenancy_id is None:
        return False
    try:
        await require_resource(ctx, "tenancy", tenancy_id)
    except NotFound:
        return False
    return True


def _deposit_limits(settings: Settings | None) -> Limits:
    return Limits(DEPOSIT_FILES_PER_BATCH, MAX_DEPOSIT_FILES)


def _case_limits(settings: Settings | None) -> Limits:
```

Find:

```python
        visible=_inspection_visible,
        keep_capture_time=True,
    )
)
```

Replace with:

```python
        visible=_inspection_visible,
        keep_capture_time=True,
    )
)
register_subject(
    Subject(
        kind="deposit",
        record_attr="deposit_id",
        update_attr=None,
        view_permission="rent.view",
        limits=_deposit_limits,
        too_many=DEPOSIT_TOO_MANY,
        record_full=DEPOSIT_FULL,
        visible=_deposit_visible,
    )
)
```

Edit `backend/app/evidence/router.py`:

Find:

```python
# Everyone who can add to or read an issue, a complaint or an inspection holds one of these; the
# file's own subject decides the rest (spec 8a 6.2, 8b 8).
_evidence = require("issues.view", "complaints.view", "inspections.view")
```

Replace with:

```python
# Everyone who can add to or read an issue, a complaint, an inspection or a deposit record holds
# one of these; the file's own subject decides the rest (spec 8a 6.2, 8b 8, 6c 6.1).
_evidence = require("issues.view", "complaints.view", "inspections.view", "rent.view")
```

Edit `backend/app/cases/retention.py`:

Find:

```python
            EvidenceFile.inspection_id.is_(None),  # never an inspection's photo (spec 8b, 8)
```

Replace with:

```python
            EvidenceFile.inspection_id.is_(None),  # never an inspection's photo (spec 8b, 8)
            EvidenceFile.deposit_id.is_(None),  # never a deposit certificate (spec 6c, 6.1)
```

Edit `backend/app/rent/schemas.py`:

Find:

```python
class ReminderPauseIn(BaseModel):
```

Replace with:

```python
class DepositFilesIn(BaseModel):
    file_ids: list[UUID] = Field(min_length=1, max_length=50)


class ReminderPauseIn(BaseModel):
```

Edit `backend/app/rent/deposits.py`:

Find:

```python
from sqlalchemy import func, insert, select, update
```

Replace with:

```python
from fastapi import Request
from sqlalchemy import func, insert, select, update
```

Find:

```python
from app.evidence import files as evidence
```

Replace with:

```python
from app.evidence import files as evidence
from app.evidence.schemas import EvidencePresignIn, EvidencePresignOut
```

Append to the end of `backend/app/rent/deposits.py`:

```python


# ---- Certificate files (D6) -----------------------------------------------------------------


async def presign(
    ctx: Ctx,
    request: Request,
    store: DocumentStore,
    tenancy_id: UUID,
    body: EvidencePresignIn,
) -> EvidencePresignOut:
    """An upload for the deposit's certificate, bound to the caller, the tenancy and the
    deposit for one hour."""
    await require_resource(ctx, TENANCY, tenancy_id)
    tenancy = await repo.tenancy_facts(ctx.db, tenancy_id)
    if tenancy is None:  # pragma: no cover - the resolver just saw it
        raise NotFound(f"{TENANCY} not found")
    deposit = writable(await get_row(ctx.db, tenancy_id))
    staging = evidence.Staging(
        subject_type=KIND,
        property_id=tenancy.property_id,
        tenancy_id=tenancy_id,
        record_id=deposit.id,
    )
    return await evidence.presign(ctx, request, store, staging, body)


async def attach(ctx: Ctx, request: Request, tenancy_id: UUID, file_ids: list[UUID]) -> int:
    """Link confirmed files to the deposit under the deposit's locks; returns how many."""
    await require_resource(ctx, TENANCY, tenancy_id)
    locked = await lock(ctx, tenancy_id)
    deposit = writable(locked.deposit)
    count = await evidence.link(
        ctx,
        file_ids,
        subject_type=KIND,
        property_id=locked.tenancy.property_id,
        record_id=deposit.id,
        update_id=None,
        settings=request.app.state.settings,
    )
    if count:
        await _audit(ctx, "rent.deposit_files", tenancy_id, deposit_id=str(deposit.id), files=count)
    return count
```

Edits to `backend/app/rent/router.py`:

Find:

```python
from app.core.documents import DocumentStore
```

Replace with:

```python
from app.core.documents import DocumentStore, get_documents
from app.evidence.schemas import EvidencePresignIn, EvidencePresignOut
```

Find:

```python
    DepositIn,
    DepositOut,
```

Replace with:

```python
    DepositFilesIn,
    DepositIn,
    DepositOut,
```

Append to the end of `backend/app/rent/router.py`:

```python


@router.post(
    "/tenancies/{tenancy_id}/deposit/files/presign",
    response_model=EvidencePresignOut,
    dependencies=WRITE_LIMIT,
)
async def presign_deposit_file(
    tenancy_id: UUID,
    body: EvidencePresignIn,
    request: Request,
    store: DocumentStore = Depends(get_documents),
    ctx: Ctx = Depends(_manage),
) -> EvidencePresignOut:
    return await deposits.presign(ctx, request, store, tenancy_id, body)


@router.post(
    "/tenancies/{tenancy_id}/deposit/files", response_model=DepositOut, dependencies=WRITE_LIMIT
)
async def attach_deposit_files(
    tenancy_id: UUID, body: DepositFilesIn, request: Request, ctx: Ctx = Depends(_manage)
) -> DepositOut:
    await deposits.attach(ctx, request, tenancy_id, body.file_ids)
    out = await deposits.get(ctx, tenancy_id, _files(request))
    await ctx.db.commit()
    return out
```

- [ ] **Step 4: Run the tests and the gate**

Run: `cd backend && uv run pytest -q tests/integration/test_rent_deposits_files_api.py tests/integration/test_evidence_api.py tests/integration/test_cases_erasure_retention.py tests/integration/test_inspection_reports_api.py tests/isolation/test_isolation_matrix.py`
Expected: PASS (the evidence and inspection suites prove the generalised `link` check changed nothing for the
other subjects). Then the backend gate.

- [ ] **Step 5: Commit**

```bash
git add backend/app/evidence/files.py backend/app/evidence/router.py backend/app/cases/retention.py backend/app/rent/deposits.py backend/app/rent/schemas.py backend/app/rent/router.py backend/tests/isolation/test_isolation_matrix.py backend/tests/integration/test_rent_deposits_files_api.py
git commit -m "feat(rent): deposit certificate files through the evidence pipeline" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---
### Task B-4: Deductions per property - record and reverse

The managing side records a deduction against a property (management fee, repair or other), dated today or
earlier and at most 6 years ago, with a description; a request key makes a double submit harmless (D8). A
deduction is never edited: it is reversed once with a reason. Audit `rent.deduction` and
`rent.deduction_reverse` hold the property id, the category and the amount only (D17).

**Files:**

- Create: `backend/app/rent/deductions.py`
- Modify: `backend/app/rent/schemas.py`
- Modify: `backend/app/rent/router.py`
- Modify: `backend/tests/isolation/test_isolation_matrix.py`
- Create: `backend/tests/integration/test_rent_deductions_api.py`

**Interfaces:**

- Consumes: `app.rent.service._amount`, `_no_control_characters`, `_request_key`, `CHOOSE_DATE`,
  `DATE_TOO_EARLY`, `GIVE_REASON`, `NOTE_LENGTH`; `app.rent.repository.lock_property`, `user_names`;
  `app.cases.retention.years_after`; the property resolver.
- Produces: `app.rent.deductions.record(ctx, property_id, body) -> UUID`, `reverse(ctx, deduction_id, body) -> None`,
  `deduction_out(ctx, deduction_id) -> DeductionOut`, `rows_for(db, property_ids, start, end) -> list[DeductionRow]`,
  `to_out(ctx, row, names) -> DeductionOut`, `DeductionRow`, `CATEGORY_LABELS`; schemas `DeductionCategory`,
  `DeductionIn`, `DeductionOut`; routes `POST /api/v1/properties/{property_id}/rent-deductions` (201) and
  `POST /api/v1/rent-deductions/{deduction_id}/reverse`.

- [ ] **Step 1: Write the failing tests**

New file `backend/tests/integration/test_rent_deductions_api.py`:

```python
import asyncio
from datetime import timedelta
from typing import Any
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from app.cases.retention import years_after
from app.viewings.rules import london_today
from tests.factories import audit_rows
from tests.fakes import FakeIdentityProvider
from tests.integration.test_conversations_api import _world
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
TODAY = london_today()
SECRET = "Boiler service at flat 2"


def _body(**changes: Any) -> dict[str, Any]:
    return {
        "request_key": str(uuid4()),
        "dated_on": TODAY.isoformat(),
        "category": "repair",
        "description": SECRET,
        "amount_pence": 9500,
    } | changes


async def test_record_and_reverse_a_deduction(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    url = f"/api/v1/properties/{w['property']}/rent-deductions"
    r = await client.post(url, headers=w["staff"], json=_body(description="  " + SECRET + " "))
    assert r.status_code == 201, r.text
    out = r.json()
    assert (out["category"], out["description"], out["amount_pence"]) == ("repair", SECRET, 9500)
    assert out["reversed"] is False and out["can_reverse"] is True
    assert out["property_id"] == str(w["property"])

    reverse = f"/api/v1/rent-deductions/{out['id']}/reverse"
    r = await client.post(reverse, headers=w["staff"], json={"reason": "  "})
    assert r.json()["errors"][0]["msg"] == "Give a reason"
    r = await client.post(reverse, headers=w["staff"], json={"reason": "Charged to the wrong flat"})
    assert r.status_code == 200, r.text
    assert r.json()["reversed"] is True and r.json()["reversal_reason"] == "Charged to the wrong flat"
    assert r.json()["can_reverse"] is False
    r = await client.post(reverse, headers=w["staff"], json={"reason": "Again"})
    assert (r.status_code, r.json()["detail"]) == (409, "This deduction is already reversed")

    rows = await audit_rows(migrator_engine, w["agency"])
    mine = [x for x in rows if x["action"] in ("rent.deduction", "rent.deduction_reverse")]
    assert [x["action"] for x in mine] == ["rent.deduction", "rent.deduction_reverse"]
    for row in mine:
        assert row["target_type"] == "rent_deduction" and row["target_id"] == out["id"]
        assert row["metadata"] == {
            "property_id": str(w["property"]),
            "category": "repair",
            "amount_pence": 9500,
        }
        assert SECRET not in str(row["metadata"]) and "wrong flat" not in str(row["metadata"])


async def test_a_double_submit_records_one_deduction(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    url = f"/api/v1/properties/{w['property']}/rent-deductions"
    body = _body()
    first, second = await asyncio.gather(
        client.post(url, headers=w["staff"], json=body),
        client.post(url, headers=w["staff"], json=body),
    )
    assert sorted([first.status_code, second.status_code]) == [201, 409]
    refused = first if first.status_code == 409 else second
    assert refused.json()["detail"] == "This deduction has already been recorded"
    assert len(await audit_rows(migrator_engine, w["agency"], "rent.deduction")) == 1


async def test_deduction_rules_and_who_may_record(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    url = f"/api/v1/properties/{w['property']}/rent-deductions"
    earliest = years_after(TODAY, -6)
    cases: list[tuple[dict[str, Any], str, str]] = [
        ({"request_key": None}, "request_key", "Reload the page and try again"),
        ({"category": "tax"}, "category", "Choose what the deduction is for"),
        ({"amount_pence": 0}, "amount_pence", "Enter an amount between £0.01 and £1,000,000"),
        ({"dated_on": None}, "dated_on", "Choose a date"),
        (
            {"dated_on": (TODAY + timedelta(days=1)).isoformat()},
            "dated_on",
            "A deduction cannot be dated in the future",
        ),
        (
            {"dated_on": (earliest - timedelta(days=1)).isoformat()},
            "dated_on",
            f"Enter a date on or after {earliest.day} {earliest:%b %Y}",
        ),
        ({"description": " "}, "description", "Describe the deduction"),
        ({"description": "D" * 201}, "description", "Enter up to 200 characters"),
        ({"description": "a\x07b"}, "description", "Remove any control characters"),
    ]
    for changes, field, message in cases:
        r = await client.post(url, headers=w["staff"], json=_body(**changes))
        assert r.status_code == 422, (changes, r.text)
        [error] = r.json()["errors"]
        assert (error["loc"][-1], error["msg"]) == (field, message)
    for h in (w["landlord_h"], w["tenant_h"]):
        assert (await client.post(url, headers=h, json=_body())).status_code == 403
    r = await client.post(
        f"/api/v1/properties/{uuid4()}/rent-deductions", headers=w["staff"], json=_body()
    )
    assert (r.status_code, r.json()["detail"]) == (404, "property not found")
    r = await client.post(
        f"/api/v1/rent-deductions/{uuid4()}/reverse", headers=w["staff"], json={"reason": "X"}
    )
    assert (r.status_code, r.json()["detail"]) == (404, "deduction not found")
```

Edits to `backend/tests/isolation/test_isolation_matrix.py`:

Find:

```python
    create_rent_account,
    create_rent_entry,
```

Replace with:

```python
    create_rent_account,
    create_rent_deduction,
    create_rent_entry,
```

Find:

```python
    deposit = await create_deposit(engine, agency, rent_tenancy, created_by, received_on=started)
    return {
```

Replace with:

```python
    deposit = await create_deposit(engine, agency, rent_tenancy, created_by, received_on=started)
    rent_deduction = await create_rent_deduction(engine, agency, prop, created_by)
    return {
```

Find:

```python
        "deposit": deposit,
        "version": 1,
```

Replace with:

```python
        "deposit": deposit,
        "rent_deduction": rent_deduction,
        "version": 1,
```

Find:

```python
        "/api/v1/tenancies/{rent_tenancy}/deposit/files",
        {"file_ids": ["{evidence}"]},
        "rent.manage",
    ),
```

Replace with:

```python
        "/api/v1/tenancies/{rent_tenancy}/deposit/files",
        {"file_ids": ["{evidence}"]},
        "rent.manage",
    ),
    # Deductions (spec 6c, 6.2): access is the property's.
    (
        "POST",
        "/api/v1/properties/{property}/rent-deductions",
        {
            "request_key": "3c9a7e52-0b1d-4f6e-a8c2-5d4e3f2a1b09",
            "dated_on": "2026-01-01",
            "category": "repair",
            "description": "Hi",
            "amount_pence": 100,
        },
        "rent.manage",
    ),
    ("POST", "/api/v1/rent-deductions/{rent_deduction}/reverse", {"reason": "Hi"}, "rent.manage"),
```

Find:

```python
        "FROM tenancy_deposits d WHERE d.tenancy_id = :id",
        "rent_tenancy",
    ),
]
```

Replace with:

```python
        "FROM tenancy_deposits d WHERE d.tenancy_id = :id",
        "rent_tenancy",
    ),
    (
        "SELECT count(*), count(reversed_at) FROM rent_deductions WHERE property_id = :id",
        "property",
    ),
]
```

- [ ] **Step 2: Run them and see them fail**

Run: `cd backend && uv run pytest -q tests/integration/test_rent_deductions_api.py`
Expected: FAIL (404: the routes do not exist).

- [ ] **Step 3: Write the module, the schemas and the routes**

Edit `backend/app/rent/schemas.py`:

Find:

```python
HeldBy = Literal["scheme", "landlord", "agency"]
```

Replace with:

```python
HeldBy = Literal["scheme", "landlord", "agency"]
DeductionCategory = Literal["management_fee", "repair", "other"]
```

Find:

```python
class DepositFilesIn(BaseModel):
```

Replace with:

```python
class DeductionIn(BaseModel):
    request_key: UUID | None = None  # made by the form; a retry sends the same key
    dated_on: date | None = None
    category: str = Field(default="", max_length=40)
    description: str = Field(default="", max_length=10_000)
    amount_pence: int | None = None


class DepositFilesIn(BaseModel):
```

Append to the end of `backend/app/rent/schemas.py`:

```python


class DeductionOut(BaseModel):
    """A deduction on landlord statements (spec 6.2). Reversed ones stay, marked."""

    id: UUID
    property_id: UUID
    dated_on: date
    category: DeductionCategory
    description: str
    amount_pence: int
    recorded_by: str
    recorded_at: datetime
    reversed: bool
    reversed_at: datetime | None
    reversed_by: str | None
    reversal_reason: str
    can_reverse: bool
```

New file `backend/app/rent/deductions.py`:

```python
"""Deductions (spec 6c, 6.2): management fees, repairs and other amounts set against a
property's rent on landlord statements. Recorded and reversed by the managing side; never
edited; reversed once with a reason. A request key makes a double submit harmless. Audit rows
hold the property id, the category and the amount, never the description or the reason."""

from dataclasses import dataclass
from datetime import date, datetime
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.access.resources import require_resource
from app.access.service import audit
from app.auth.deps import Ctx
from app.cases.retention import years_after
from app.core.errors import Conflict, NotFound
from app.rent import repository as repo
from app.rent.models import (
    DEDUCTION_CATEGORIES,
    MAX_DEDUCTION_AGE_YEARS,
    MAX_DESCRIPTION,
    MAX_NOTE,
    RentDeduction,
)
from app.rent.schemas import DeductionIn, DeductionOut, ReverseIn
from app.rent.service import (
    CHOOSE_DATE,
    DATE_TOO_EARLY,
    GIVE_REASON,
    NOTE_LENGTH,
    _amount,
    _no_control_characters,
    _request_key,
)
from app.viewings.rules import invalid, london_today

TARGET = "rent_deduction"
CHOOSE_CATEGORY = "Choose what the deduction is for"
FUTURE = "A deduction cannot be dated in the future"
DESCRIBE = "Describe the deduction"
DESCRIPTION_LENGTH = "Enter up to 200 characters"
TWICE = "This deduction has already been recorded"
ALREADY_REVERSED = "This deduction is already reversed"
PURGED = "This deduction was removed under the retention policy"
NOT_FOUND = "deduction not found"
CATEGORY_LABELS = {"management_fee": "Management fee", "repair": "Repair", "other": "Other"}


@dataclass(frozen=True)
class DeductionRow:
    id: UUID
    property_id: UUID
    dated_on: date
    category: str
    description: str
    amount_pence: int
    created_by: UUID
    created_at: datetime
    reversed_at: datetime | None
    reversed_by: UUID | None
    reversal_reason: str
    purged_at: datetime | None


_COLUMNS = (
    RentDeduction.id,
    RentDeduction.property_id,
    RentDeduction.dated_on,
    RentDeduction.category,
    RentDeduction.description,
    RentDeduction.amount_pence,
    RentDeduction.created_by,
    RentDeduction.created_at,
    RentDeduction.reversed_at,
    RentDeduction.reversed_by,
    RentDeduction.reversal_reason,
    RentDeduction.purged_at,
)


async def get_row(
    db: AsyncSession, deduction_id: UUID, *, for_update: bool = False
) -> DeductionRow | None:
    stmt = select(*_COLUMNS).where(RentDeduction.id == deduction_id)
    if for_update:
        stmt = stmt.with_for_update()
    row = (await db.execute(stmt)).one_or_none()
    return DeductionRow(*row) if row else None


async def rows_for(
    db: AsyncSession, property_ids: list[UUID], start: date, end: date
) -> list[DeductionRow]:
    """The deductions of these properties dated in the period, reversed ones included, oldest
    first."""
    if not property_ids:
        return []
    rows = await db.execute(
        select(*_COLUMNS)
        .where(
            RentDeduction.property_id.in_(property_ids),
            RentDeduction.dated_on >= start,
            RentDeduction.dated_on <= end,
        )
        .order_by(RentDeduction.dated_on, RentDeduction.created_at, RentDeduction.id)
    )
    return [DeductionRow(*r) for r in rows]


async def _audit(ctx: Ctx, action: str, row_id: UUID, **metadata: object) -> None:
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action=action,
        outcome="allowed",
        target_type=TARGET,
        target_id=str(row_id),
        metadata=dict(metadata),
    )


def _check(body: DeductionIn, today: date) -> tuple[date, int, str]:
    if body.category not in DEDUCTION_CATEGORIES:
        raise invalid("category", CHOOSE_CATEGORY, body.category)
    amount = _amount("amount_pence", body.amount_pence)
    dated = body.dated_on
    if dated is None:
        raise invalid("dated_on", CHOOSE_DATE, None)
    if dated > today:
        raise invalid("dated_on", FUTURE, dated.isoformat())
    earliest = years_after(today, -MAX_DEDUCTION_AGE_YEARS)
    if dated < earliest:
        raise invalid(
            "dated_on", DATE_TOO_EARLY.format(f"{earliest.day} {earliest:%b %Y}"), dated.isoformat()
        )
    description = body.description.strip()
    if not description:
        raise invalid("description", DESCRIBE, None)
    if len(description) > MAX_DESCRIPTION:
        raise invalid("description", DESCRIPTION_LENGTH, None)
    _no_control_characters("description", description)
    return dated, amount, description


async def record(ctx: Ctx, property_id: UUID, body: DeductionIn) -> UUID:
    await require_resource(ctx, "property", property_id)
    key = _request_key(body.request_key)
    dated, amount, description = _check(body, london_today())
    await repo.lock_property(ctx.db, property_id)
    # A second insert with the same key (a double click or a retry) inserts nothing.
    inserted = await ctx.db.execute(
        pg_insert(RentDeduction)
        .values(
            agency_id=ctx.agency_id,
            property_id=property_id,
            dated_on=dated,
            category=body.category,
            description=description,
            amount_pence=amount,
            request_key=key,
            created_by=ctx.user_id,
        )
        .on_conflict_do_nothing(index_elements=["property_id", "request_key"])
        .returning(RentDeduction.id)
    )
    deduction_id = inserted.scalar_one_or_none()
    if deduction_id is None:
        raise Conflict(TWICE)
    await _audit(
        ctx,
        "rent.deduction",
        deduction_id,
        property_id=str(property_id),
        category=body.category,
        amount_pence=amount,
    )
    return deduction_id


async def _visible(ctx: Ctx, deduction_id: UUID) -> DeductionRow:
    """The deduction when the caller can see its property; 404 otherwise."""
    row = await get_row(ctx.db, deduction_id)
    if row is None:
        raise NotFound(NOT_FOUND)
    try:
        await require_resource(ctx, "property", row.property_id)
    except NotFound:
        raise NotFound(NOT_FOUND) from None
    return row


async def reverse(ctx: Ctx, deduction_id: UUID, body: ReverseIn) -> None:
    found = await _visible(ctx, deduction_id)
    reason = body.reason.strip()
    if not reason:
        raise invalid("reason", GIVE_REASON, None)
    if len(reason) > MAX_NOTE:
        raise invalid("reason", NOTE_LENGTH, None)
    _no_control_characters("reason", reason, allowed="\n\r\t")
    await repo.lock_property(ctx.db, found.property_id)
    row = await get_row(ctx.db, deduction_id, for_update=True)  # re-read under the lock
    if row is None:  # pragma: no cover - deductions are never deleted
        raise NotFound(NOT_FOUND)
    if row.purged_at is not None:
        raise Conflict(PURGED)
    if row.reversed_at is not None:
        raise Conflict(ALREADY_REVERSED)
    await ctx.db.execute(
        update(RentDeduction)
        .where(RentDeduction.id == deduction_id)
        .values(reversed_at=func.now(), reversed_by=ctx.user_id, reversal_reason=reason)
    )
    await _audit(
        ctx,
        "rent.deduction_reverse",
        deduction_id,
        property_id=str(row.property_id),
        category=row.category,
        amount_pence=row.amount_pence,
    )


def to_out(ctx: Ctx, row: DeductionRow, names: dict[UUID, str]) -> DeductionOut:
    return DeductionOut(
        id=row.id,
        property_id=row.property_id,
        dated_on=row.dated_on,
        category=row.category,
        description=row.description,
        amount_pence=row.amount_pence,
        recorded_by=names.get(row.created_by, ""),
        recorded_at=row.created_at,
        reversed=row.reversed_at is not None,
        reversed_at=row.reversed_at,
        reversed_by=names.get(row.reversed_by, "") if row.reversed_by else None,
        reversal_reason=row.reversal_reason,
        can_reverse=(
            ctx.has("rent.manage") and row.reversed_at is None and row.purged_at is None
        ),
    )


def people(rows: list[DeductionRow]) -> set[UUID]:
    return {u for r in rows for u in (r.created_by, r.reversed_by) if u is not None}


async def deduction_out(ctx: Ctx, deduction_id: UUID) -> DeductionOut:
    row = await _visible(ctx, deduction_id)
    return to_out(ctx, row, await repo.user_names(ctx.db, people([row])))
```

Edits to `backend/app/rent/router.py`:

Find:

```python
from app.rent import deposits, reminder_settings, service
```

Replace with:

```python
from app.rent import deductions, deposits, reminder_settings, service
```

Find:

```python
    AdjustmentIn,
    DepositFilesIn,
```

Replace with:

```python
    AdjustmentIn,
    DeductionIn,
    DeductionOut,
    DepositFilesIn,
```

Append to the end of `backend/app/rent/router.py`:

```python


# ---- Deductions (spec 6c, 6.2) ---------------------------------------------------------------


@router.post(
    "/properties/{property_id}/rent-deductions",
    response_model=DeductionOut,
    status_code=201,
    dependencies=WRITE_LIMIT,
)
async def record_deduction(
    property_id: UUID, body: DeductionIn, ctx: Ctx = Depends(_manage)
) -> DeductionOut:
    deduction_id = await deductions.record(ctx, property_id, body)
    out = await deductions.deduction_out(ctx, deduction_id)
    await ctx.db.commit()
    return out


@router.post(
    "/rent-deductions/{deduction_id}/reverse",
    response_model=DeductionOut,
    dependencies=WRITE_LIMIT,
)
async def reverse_deduction(
    deduction_id: UUID, body: ReverseIn, ctx: Ctx = Depends(_manage)
) -> DeductionOut:
    await deductions.reverse(ctx, deduction_id, body)
    out = await deductions.deduction_out(ctx, deduction_id)
    await ctx.db.commit()
    return out
```

- [ ] **Step 4: Run the tests and the gate**

Run: `cd backend && uv run pytest -q tests/integration/test_rent_deductions_api.py tests/isolation/test_isolation_matrix.py`
Expected: PASS. Then the backend gate.

- [ ] **Step 5: Commit**

```bash
git add backend/app/rent/deductions.py backend/app/rent/schemas.py backend/app/rent/router.py backend/tests/isolation/test_isolation_matrix.py backend/tests/integration/test_rent_deductions_api.py
git commit -m "feat(rent): record and reverse deductions per property" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---
### Task B-5: Landlord statements and the landlord list

A statement is worked out when opened, never saved (spec 6.2, 11 row 3): for one landlord and a period of up
to 24 months, each property they are linked to now (D9) with the rent received (payments by date received, on any
tenancy of the property), the deductions and the net; reversed payments and deductions are listed, marked, and
left out of every total (D10). A property with more than one landlord is shown in full and marked "Shared with
other landlords" (D12). The managing side may open any landlord's statement; a landlord only their own, and
anything else is 404 `landlord not found` (D14). Statement lines never carry a payment reference or a note.

**Files:**

- Create: `backend/app/rent/statements.py`
- Modify: `backend/app/rent/schemas.py`
- Modify: `backend/app/rent/router.py`
- Modify: `backend/tests/isolation/test_isolation_matrix.py`
- Create: `backend/tests/integration/test_rent_statements_api.py`

**Interfaces:**

- Consumes: B-4's `deductions.rows_for`, `to_out`, `people`; `app.rent.schedule.nth_due`;
  `app.properties.address.property_address_expr`; `app.properties.repository.lead_tenant_name_expr`;
  `app.cases.counters.format_reference`; `app.rent.repository.user_names`.
- Produces: `app.rent.statements.query_invalid(field, message, value)`, `period(from_, to, today) -> tuple[date,
  date]`, `landlords(ctx) -> list[LandlordOut]`, `build(ctx, landlord_id, start, end) -> StatementOut`, the
  messages; schemas `LandlordOut`, `StatementPaymentOut`, `StatementPropertyOut`, `StatementOut`; routes
  `GET /api/v1/rent/landlords` and `GET /api/v1/rent/statements/{landlord_id}?from&to`, both `rent.statements`.

- [ ] **Step 1: Write the failing tests**

New file `backend/tests/integration/test_rent_statements_api.py`:

```python
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from app.rent.schedule import nth_due
from app.viewings.rules import london_today
from tests.factories import (
    create_landlord_link,
    create_membership,
    create_rent_account,
    create_rent_deduction,
    create_rent_entry,
    create_user,
)
from tests.fakes import FakeIdentityProvider
from tests.integration.test_conversations_api import _world
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
TODAY = london_today()
START = TODAY.replace(day=1)
REF = "BANK-REF-SECRET"


async def statement_world(
    issuer: FakeIssuer, idp: FakeIdentityProvider, engine: AsyncEngine
) -> dict[str, Any]:
    """Lorna owns the main property (shared with Sam) and the second property alone. The main
    tenancy has a payment, a reversed payment and one outside the period; each property has a
    deduction, and the main one a reversed deduction too."""
    w = await _world(issuer, idp, engine)
    a, staff = w["agency"], w["staff_user"]
    sam = await create_user(engine, full_name="Sam Second")
    await create_membership(engine, a, sam, "landlord")
    await create_landlord_link(engine, a, w["property"], sam, is_primary=False)
    await create_landlord_link(engine, a, w["other_property"], w["landlord"])
    await create_rent_account(engine, a, w["tenancy"], staff, first_due_on=START)
    await create_rent_account(engine, a, w["other_tenancy"], staff, first_due_on=START)
    paid = await create_rent_entry(
        engine, a, w["tenancy"], staff, amount_pence=100000, effective_on=TODAY, reference=REF
    )
    reversed_payment = await create_rent_entry(
        engine,
        a,
        w["tenancy"],
        staff,
        amount_pence=5000,
        effective_on=START,
        reversed_at=datetime.now(UTC),
    )
    await create_rent_entry(
        engine, a, w["tenancy"], staff, amount_pence=7000, effective_on=START - timedelta(days=1)
    )
    other_paid = await create_rent_entry(
        engine, a, w["other_tenancy"], staff, amount_pence=80000, effective_on=TODAY
    )
    fee = await create_rent_deduction(engine, a, w["property"], staff, amount_pence=12000)
    reversed_fee = await create_rent_deduction(
        engine, a, w["property"], staff, amount_pence=999, reversed_at=datetime.now(UTC)
    )
    repair = await create_rent_deduction(
        engine,
        a,
        w["other_property"],
        staff,
        category="repair",
        description="New tap",
        amount_pence=90000,
    )
    return w | {
        "sam": sam,
        "paid": paid,
        "reversed_payment": reversed_payment,
        "other_paid": other_paid,
        "fee": fee,
        "reversed_fee": reversed_fee,
        "repair": repair,
    }


async def _statement(
    client: AsyncClient, landlord: UUID, h: dict[str, str], **query: str
) -> Any:
    return await client.get(f"/api/v1/rent/statements/{landlord}", headers=h, params=query)


async def test_a_statement_lists_each_property_with_received_deductions_and_net(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await statement_world(issuer, idp, migrator_engine)
    r = await _statement(client, w["landlord"], w["staff"])
    assert r.status_code == 200, r.text
    s = r.json()
    assert s["landlord_name"] == "Lorna Landlord"
    assert (s["period_from"], s["period_to"]) == (START.isoformat(), TODAY.isoformat())
    assert s["produced_at"] and s["can_add_deduction"] is True
    by_id = {p["property_id"]: p for p in s["properties"]}
    main, second = by_id[str(w["property"])], by_id[str(w["other_property"])]
    assert main["shared"] is True and second["shared"] is False

    # The payment dated before the period is not listed; the reversed one is, marked.
    assert {(p["id"], p["reversed"]) for p in main["payments"]} == {
        (str(w["reversed_payment"]), True),
        (str(w["paid"]), False),
    }
    assert main["received_pence"] == 100000  # the reversed payment is listed, not counted
    assert {d["id"] for d in main["deductions"]} == {str(w["fee"]), str(w["reversed_fee"])}
    assert main["deductions_pence"] == 12000 and main["net_pence"] == 88000
    assert second["received_pence"] == 80000 and second["deductions_pence"] == 90000
    assert second["net_pence"] == -10000  # a net may be negative
    assert (s["received_pence"], s["deductions_pence"], s["net_pence"]) == (180000, 102000, 78000)
    payment = next(p for p in main["payments"] if p["id"] == str(w["paid"]))
    assert payment["receipt_number"].startswith("RCT-")
    assert payment["lead_tenant_name"] == "Tom Tenant"
    assert REF not in r.text  # never a payment reference (D14)


async def test_who_may_open_which_statement(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await statement_world(issuer, idp, migrator_engine)
    own = await _statement(client, w["landlord"], w["landlord_h"])
    assert own.status_code == 200 and own.json()["can_add_deduction"] is False
    other = await _statement(client, w["sam"], w["landlord_h"])
    assert (other.status_code, other.json()["detail"]) == (404, "landlord not found")
    assert (await _statement(client, w["landlord"], w["tenant_h"])).status_code == 403
    nobody = await _statement(client, uuid4(), w["staff"])
    assert (nobody.status_code, nobody.json()["detail"]) == (404, "landlord not found")
    tenant_is_no_landlord = await _statement(client, w["tenant"], w["staff"])
    assert tenant_is_no_landlord.status_code == 404

    listed = await client.get("/api/v1/rent/landlords", headers=w["staff"])
    assert listed.status_code == 200
    names = {(x["name"], x["properties"]) for x in listed.json()}
    assert ("Lorna Landlord", 2) in names and ("Sam Second", 1) in names
    mine = (await client.get("/api/v1/rent/landlords", headers=w["landlord_h"])).json()
    assert [(x["user_id"], x["properties"]) for x in mine] == [(str(w["landlord"]), 2)]
    assert (await client.get("/api/v1/rent/landlords", headers=w["tenant_h"])).status_code == 403


async def test_the_period_rules(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await statement_world(issuer, idp, migrator_engine)
    start = TODAY - timedelta(days=800)
    too_long_to = nth_due(start, "monthly", 24)
    cases = [
        (
            {"to": (TODAY + timedelta(days=1)).isoformat()},
            "to",
            "Choose an end date on or before today",
        ),
        (
            {"from": TODAY.isoformat(), "to": (TODAY - timedelta(days=1)).isoformat()},
            "from",
            "The start date must be on or before the end date",
        ),
        (
            {"from": start.isoformat(), "to": too_long_to.isoformat()},
            "to",
            "Choose a period of up to 24 months",
        ),
    ]
    for query, field, message in cases:
        r = await _statement(client, w["landlord"], w["staff"], **query)
        assert r.status_code == 422, (query, r.text)
        [error] = r.json()["errors"]
        assert (error["loc"], error["msg"]) == (["query", field], message)
    longest = nth_due(start, "monthly", 24) - timedelta(days=1)
    if longest <= TODAY:
        query = {"from": start.isoformat(), "to": longest.isoformat()}
        ok = await _statement(client, w["landlord"], w["staff"], **query)
        assert ok.status_code == 200, ok.text
```

Edits to `backend/tests/isolation/test_isolation_matrix.py`:

Find:

```python
    ("POST", "/api/v1/rent-deductions/{rent_deduction}/reverse", {"reason": "Hi"}, "rent.manage"),
```

Replace with:

```python
    ("POST", "/api/v1/rent-deductions/{rent_deduction}/reverse", {"reason": "Hi"}, "rent.manage"),
    # Statements (spec 6c, 6.2): the landlord must be linked to a property of the workspace; a
    # landlord may name only themselves.
    ("GET", "/api/v1/rent/statements/{landlord}", None, "rent.statements"),
```

Find:

```python
    ("GET", "/api/v1/rent/reminder-settings"),
    ("PUT", "/api/v1/rent/reminder-settings"),
}
```

Replace with:

```python
    ("GET", "/api/v1/rent/reminder-settings"),
    ("PUT", "/api/v1/rent/reminder-settings"),
    # The landlords of the active workspace's properties (spec 6c, 6.2): no record id; a
    # landlord gets only themselves. Tested in test_rent_statements_api.py.
    ("GET", "/api/v1/rent/landlords"),
}
```

- [ ] **Step 2: Run them and see them fail**

Run: `cd backend && uv run pytest -q tests/integration/test_rent_statements_api.py`
Expected: FAIL (404: the routes do not exist).

- [ ] **Step 3: Write the module, the schemas and the routes**

Append to the end of `backend/app/rent/schemas.py`:

```python


class LandlordOut(BaseModel):
    user_id: UUID
    name: str  # "Erased person" once erased
    properties: int  # properties of this workspace the person is linked to now


class StatementPaymentOut(BaseModel):
    """Rent received on a statement: never the payment's reference or a note (D14)."""

    id: UUID
    tenancy_id: UUID
    received_on: date
    receipt_number: str
    method: PaymentMethod
    lead_tenant_name: str | None
    amount_pence: int
    reversed: bool  # listed, marked, and left out of the totals


class StatementPropertyOut(BaseModel):
    property_id: UUID
    address: str
    shared: bool  # "Shared with other landlords": shown in full on each one's statement
    payments: list[StatementPaymentOut]
    deductions: list[DeductionOut]
    received_pence: int
    deductions_pence: int
    net_pence: int  # may be negative


class StatementOut(BaseModel):
    """A landlord statement (spec 6.2), worked out when opened and never saved. It is a record:
    it does not mean money has been sent."""

    landlord_id: UUID
    landlord_name: str
    workspace_name: str
    period_from: date
    period_to: date
    produced_at: datetime
    properties: list[StatementPropertyOut]
    received_pence: int
    deductions_pence: int
    net_pence: int
    can_add_deduction: bool
```

New file `backend/app/rent/statements.py`:

```python
"""Landlord statements (spec 6c, 6.2), worked out when opened and never saved: for one
landlord and a period of up to 24 months, each property they are linked to now with the rent
received, the deductions and the net. Reversed payments and deductions are listed, marked and
left out of every total. A property with several landlords appears in full on each one's
statement, marked as shared; no ownership shares are recorded.

The managing side may open any landlord's statement; a landlord only their own (anything else
is 404, as for another workspace's record). Lines carry the receipt number, the method and the
lead tenant's name, never a payment reference or a note."""

from dataclasses import dataclass
from datetime import UTC, date, datetime
from uuid import UUID

from fastapi.exceptions import RequestValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import aliased

from app.access.models import User
from app.auth.deps import Ctx
from app.cases.counters import format_reference
from app.core.display import display_name
from app.core.errors import NotFound
from app.properties.address import property_address_expr
from app.properties.models import Property, PropertyLandlord
from app.properties.repository import lead_tenant_name_expr
from app.rent import deductions
from app.rent import repository as repo
from app.rent.models import MAX_STATEMENT_MONTHS, RentEntry
from app.rent.schedule import nth_due
from app.rent.schemas import LandlordOut, StatementOut, StatementPaymentOut, StatementPropertyOut
from app.tenancies.models import Tenancy

LANDLORD_NOT_FOUND = "landlord not found"
END_AFTER_TODAY = "Choose an end date on or before today"
START_AFTER_END = "The start date must be on or before the end date"
TOO_LONG = "Choose a period of up to 24 months"


def query_invalid(field: str, message: str, value: object) -> RequestValidationError:
    """A 422 pointing at a query parameter (statements and exports take their period there)."""
    return RequestValidationError(
        [{"type": "value_error", "loc": ("query", field), "msg": message, "input": value}]
    )


def period(from_: date | None, to: date | None, today: date) -> tuple[date, date]:
    """D11: by default the first of the end date's month to today; the end not after today, the
    start not after the end, and the end before the same day 24 months after the start (month
    ends as in the rent schedule)."""
    end = to or today
    start = from_ or end.replace(day=1)
    if end > today:
        raise query_invalid("to", END_AFTER_TODAY, end.isoformat())
    if start > end:
        raise query_invalid("from", START_AFTER_END, start.isoformat())
    if end >= nth_due(start, "monthly", MAX_STATEMENT_MONTHS):
        raise query_invalid("to", TOO_LONG, end.isoformat())
    return start, end


async def landlords(ctx: Ctx) -> list[LandlordOut]:
    """Everyone linked to a property of the workspace (row-level security) for the managing
    side; only the caller for a landlord."""
    stmt = (
        select(
            PropertyLandlord.user_id,
            User.full_name,
            User.erased_at.is_not(None),
            func.count(PropertyLandlord.property_id),
        )
        .join(User, User.id == PropertyLandlord.user_id)
        .group_by(PropertyLandlord.user_id, User.full_name, User.erased_at)
        .order_by(User.full_name, PropertyLandlord.user_id)
    )
    if not ctx.has("rent.manage"):
        stmt = stmt.where(PropertyLandlord.user_id == ctx.user_id)
    return [
        LandlordOut(user_id=r[0], name=display_name(r[1], erased=r[2]), properties=r[3])
        for r in await ctx.db.execute(stmt)
    ]


@dataclass(frozen=True)
class _Property:
    id: UUID
    address: str
    shared: bool


async def landlord_properties(ctx: Ctx, landlord_id: UUID) -> list[_Property]:
    """The landlord's properties in this workspace, by address; 404 when the caller may not
    name this landlord or the person is linked to none."""
    if not ctx.has("rent.manage") and landlord_id != ctx.user_id:
        raise NotFound(LANDLORD_NOT_FOUND)
    others = aliased(PropertyLandlord)
    landlords_of = (
        select(func.count()).select_from(others).where(others.property_id == Property.id)
    ).scalar_subquery()
    address = property_address_expr()
    rows = await ctx.db.execute(
        select(Property.id, address, landlords_of > 1)
        .join(PropertyLandlord, PropertyLandlord.property_id == Property.id)
        .where(PropertyLandlord.user_id == landlord_id)
        .order_by(address, Property.id)
    )
    found = [_Property(*r) for r in rows]
    if not found:
        raise NotFound(LANDLORD_NOT_FOUND)
    return found


async def _payments(
    ctx: Ctx, property_ids: list[UUID], start: date, end: date
) -> dict[UUID, list[StatementPaymentOut]]:
    rows = await ctx.db.execute(
        select(
            Tenancy.property_id,
            RentEntry.id,
            RentEntry.tenancy_id,
            RentEntry.effective_on,
            RentEntry.receipt_number,
            RentEntry.method,
            lead_tenant_name_expr(Tenancy.id),
            RentEntry.amount_pence,
            RentEntry.reversed_at.is_not(None),
        )
        .join(Tenancy, Tenancy.id == RentEntry.tenancy_id)
        .where(
            RentEntry.kind == "payment",
            Tenancy.property_id.in_(property_ids),
            RentEntry.effective_on >= start,
            RentEntry.effective_on <= end,
        )
        .order_by(RentEntry.effective_on, RentEntry.created_at, RentEntry.id)
    )
    out: dict[UUID, list[StatementPaymentOut]] = {}
    for r in rows:
        out.setdefault(r[0], []).append(
            StatementPaymentOut(
                id=r[1],
                tenancy_id=r[2],
                received_on=r[3],
                receipt_number=format_reference("receipt", r[4]),
                method=r[5],
                lead_tenant_name=r[6],
                amount_pence=r[7],
                reversed=r[8],
            )
        )
    return out


async def build(ctx: Ctx, landlord_id: UUID, start: date, end: date) -> StatementOut:
    props = await landlord_properties(ctx, landlord_id)
    ids = [p.id for p in props]
    payments = await _payments(ctx, ids, start, end)
    taken = await deductions.rows_for(ctx.db, ids, start, end)
    names = await repo.user_names(ctx.db, deductions.people(taken) | {landlord_id})
    out_props = []
    for p in props:
        paid = payments.get(p.id, [])
        mine = [deductions.to_out(ctx, d, names) for d in taken if d.property_id == p.id]
        received = sum(x.amount_pence for x in paid if not x.reversed)
        deducted = sum(x.amount_pence for x in mine if not x.reversed)
        out_props.append(
            StatementPropertyOut(
                property_id=p.id,
                address=p.address,
                shared=p.shared,
                payments=paid,
                deductions=mine,
                received_pence=received,
                deductions_pence=deducted,
                net_pence=received - deducted,
            )
        )
    received_all = sum(p.received_pence for p in out_props)
    deducted_all = sum(p.deductions_pence for p in out_props)
    return StatementOut(
        landlord_id=landlord_id,
        landlord_name=names.get(landlord_id, ""),
        workspace_name=ctx.agency_name,
        period_from=start,
        period_to=end,
        produced_at=datetime.now(UTC),
        properties=out_props,
        received_pence=received_all,
        deductions_pence=deducted_all,
        net_pence=received_all - deducted_all,
        can_add_deduction=ctx.has("rent.manage"),
    )
```

Edits to `backend/app/rent/router.py`:

Find:

```python
from uuid import UUID

from fastapi import APIRouter, Depends, Request
```

Replace with:

```python
from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
```

Find:

```python
from app.rent import deductions, deposits, reminder_settings, service
```

Replace with:

```python
from app.rent import deductions, deposits, reminder_settings, service, statements
from app.viewings.rules import london_today
```

Find:

```python
    DepositOut,
```

Replace with:

```python
    DepositOut,
    LandlordOut,
```

Find:

```python
    RentSummaryOut,
    ReverseIn,
)
```

Replace with:

```python
    RentSummaryOut,
    ReverseIn,
    StatementOut,
)
```

Find:

```python
_manage = require("rent.manage")
```

Replace with:

```python
_manage = require("rent.manage")
_statements = require("rent.statements")  # D7: statements, the landlord list and exports
```

Append to the end of `backend/app/rent/router.py`:

```python


# ---- Landlord statements (spec 6c, 6.2) ------------------------------------------------------


@router.get("/rent/landlords", response_model=list[LandlordOut])
async def list_landlords(ctx: Ctx = Depends(_statements)) -> list[LandlordOut]:
    return await statements.landlords(ctx)


@router.get("/rent/statements/{landlord_id}", response_model=StatementOut)
async def get_statement(
    landlord_id: UUID,
    from_: date | None = Query(default=None, alias="from"),
    to: date | None = None,
    ctx: Ctx = Depends(_statements),
) -> StatementOut:
    start, end = statements.period(from_, to, london_today())
    return await statements.build(ctx, landlord_id, start, end)
```

- [ ] **Step 4: Run the tests and the gate**

Run: `cd backend && uv run pytest -q tests/integration/test_rent_statements_api.py tests/isolation/test_isolation_matrix.py`
Expected: PASS. Then the backend gate.

- [ ] **Step 5: Commit**

```bash
git add backend/app/rent/statements.py backend/app/rent/schemas.py backend/app/rent/router.py backend/tests/isolation/test_isolation_matrix.py backend/tests/integration/test_rent_statements_api.py
git commit -m "feat(rent): landlord statements worked out when opened, and the landlord list" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---
### Task B-6: CSV exports - charges, payments, arrears and statement lines

Four CSV files (D15), limited to what the caller can already see: the whole workspace for the managing side,
their own properties for a landlord, optionally one property (through the property resolver, 404 otherwise).
Periods follow D11; at most 50,000 rows (422 beyond). Format per D16: UTF-8 with a byte order mark, CRLF, ISO
dates, pounds with two decimals, and every text cell that a spreadsheet would read as a formula prefixed with an
apostrophe. Each export is audited as `rent.export` with its kind, row count, period and filter (D17), never a
cell's content. Downloads use a new `rent-export` rate-limit bucket and `Cache-Control: no-store`.

**Files:**

- Create: `backend/app/rent/exports.py`
- Modify: `backend/app/rent/router.py`
- Modify: `backend/tests/isolation/test_isolation_matrix.py`
- Create: `backend/tests/unit/test_rent_exports.py`
- Create: `backend/tests/integration/test_rent_exports_api.py`

**Interfaces:**

- Consumes: B-5's `statements.period`, `query_invalid`, `build`; `app.rent.models.DEBIT_KINDS`, `CREDIT_KINDS`,
  `MAX_EXPORT_ROWS`; `app.core.documents.attachment_header`; `app.access.resources.visible_ids`,
  `require_resource`; B-4's `deductions.CATEGORY_LABELS`; `tests/integration/test_rent_statements_api.statement_world`.
- Produces: `app.rent.exports.cell(value) -> str`, `pounds(pence) -> str`, `to_csv(header, rows) -> bytes`,
  `charges(ctx, *, from_, to, property_id) -> tuple[bytes, str]`, `payments(...)`, `arrears(ctx, *, on,
  property_id)`, `statement(ctx, landlord_id, *, from_, to)`, `MAX_ROWS`; routes `GET /api/v1/rent/exports/charges`,
  `/payments`, `/arrears` and `GET /api/v1/rent/statements/{landlord_id}/export`, all `text/csv`,
  `rent.statements`.

- [ ] **Step 1: Write the failing tests**

New file `backend/tests/unit/test_rent_exports.py`:

```python
import pytest

from app.rent.exports import cell, pounds, to_csv


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("=SUM(A1:A9)", "'=SUM(A1:A9)"),
        ("+44 20 7946 0000", "'+44 20 7946 0000"),
        ("-1", "'-1"),
        ("@cmd", "'@cmd"),
        ("\tlead", "'\tlead"),
        ("\rlead", "'\rlead"),
        ("Bank transfer", "Bank transfer"),
        ("", ""),
        ("a=b", "a=b"),
    ],
)
def test_text_that_a_spreadsheet_would_run_is_escaped(value: str, expected: str) -> None:
    assert cell(value) == expected


@pytest.mark.parametrize(
    ("pence", "expected"),
    [(0, "0.00"), (5, "0.05"), (123450, "1234.50"), (-10000, "-100.00"), (-5, "-0.05")],
)
def test_pounds_have_two_decimals_and_no_symbol(pence: int, expected: str) -> None:
    assert pounds(pence) == expected


def test_a_file_has_a_byte_order_mark_crlf_and_quotes_where_needed() -> None:
    data = to_csv(["Date", "Details"], [["2027-03-31", 'Says "hi", twice']])
    assert data.startswith("\ufeff".encode())
    assert data.decode("utf-8") == '\ufeffDate,Details\r\n2027-03-31,"Says ""hi"", twice"\r\n'
```

New file `backend/tests/integration/test_rent_exports_api.py`:

```python
import csv
import io
from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from app.rent import exports
from app.viewings.rules import london_today
from tests.auth_helpers import bearer_for_role
from tests.factories import audit_rows, create_rent_entry
from tests.fakes import FakeIdentityProvider
from tests.integration.test_rent_statements_api import START, statement_world
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
TODAY = london_today()
INJECTION = "=HYPERLINK(\"http://x\")"


def _rows(r: Any) -> list[list[str]]:
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/csv")
    assert r.headers["cache-control"] == "no-store"
    assert r.content.startswith("\ufeff".encode())
    return list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))


async def test_payments_export_escapes_formulas_and_marks_reversals(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await statement_world(issuer, idp, migrator_engine)
    await create_rent_entry(
        migrator_engine,
        w["agency"],
        w["tenancy"],
        w["staff_user"],
        amount_pence=123450,
        effective_on=TODAY,
        reference=INJECTION,
    )
    r = await client.get("/api/v1/rent/exports/payments", headers=w["staff"])
    rows = _rows(r)
    assert "attachment" in r.headers["content-disposition"]
    assert f"rent-payments-{START.isoformat()}-to-{TODAY.isoformat()}.csv" in r.headers[
        "content-disposition"
    ]
    assert rows[0] == [
        "Date received",
        "Receipt",
        "Property",
        "Lead tenant",
        "Method",
        "Reference",
        "Amount (GBP)",
        "Reversed",
    ]
    body = rows[1:]
    assert len(body) == 4  # the world's three in the period (one reversed) and this one
    injected = next(x for x in body if x[6] == "1234.50")
    assert injected[5] == "'" + INJECTION and injected[4] == "Bank transfer"
    assert sorted(x[7] for x in body) == ["No", "No", "No", "Yes"]

    [row] = await audit_rows(migrator_engine, w["agency"], "rent.export")
    assert row["target_type"] == "agency" and row["target_id"] == str(w["agency"])
    assert row["metadata"] == {
        "kind": "payments",
        "rows": 4,
        "from": START.isoformat(),
        "to": TODAY.isoformat(),
    }
    assert INJECTION not in str(row["metadata"])


async def test_a_landlord_exports_only_their_own_properties(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await statement_world(issuer, idp, migrator_engine)
    # Sam is linked to the main property only.
    sam_h = (
        await bearer_for_role(issuer, idp, migrator_engine, "landlord", w["agency"], w["sam"])
    )["headers"]
    sam_rows = _rows(await client.get("/api/v1/rent/exports/payments", headers=sam_h))[1:]
    assert {x[2] for x in sam_rows} == {sam_rows[0][2]} and len(sam_rows) == 2
    r = await client.get(
        "/api/v1/rent/exports/payments",
        headers=sam_h,
        params={"property_id": str(w["other_property"])},
    )
    assert (r.status_code, r.json()["detail"]) == (404, "property not found")
    assert (
        await client.get("/api/v1/rent/exports/payments", headers=w["tenant_h"])
    ).status_code == 403


async def test_charges_and_arrears_exports(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await statement_world(issuer, idp, migrator_engine)
    a, staff = w["agency"], w["staff_user"]
    due = TODAY - timedelta(days=3)
    await create_rent_entry(
        migrator_engine, a, w["tenancy"], None, kind="charge", amount_pence=150000, effective_on=due
    )
    await create_rent_entry(
        migrator_engine, a, w["tenancy"], staff, kind="debit", amount_pence=2000, effective_on=due
    )
    params = {"from": (TODAY - timedelta(days=40)).isoformat(), "to": TODAY.isoformat()}
    r = await client.get("/api/v1/rent/exports/charges", headers=w["staff"], params=params)
    rows = _rows(r)
    assert rows[0] == ["Due date", "Property", "Lead tenant", "Type", "Amount (GBP)", "Reversed"]
    assert {(x[3], x[4]) for x in rows[1:]} >= {("Rent due", "1500.00"), ("Extra charge", "20.00")}

    arrears = _rows(
        await client.get(
            "/api/v1/rent/exports/arrears", headers=w["staff"], params={"on": TODAY.isoformat()}
        )
    )
    assert arrears[0] == [
        "Property",
        "Lead tenant",
        "Tenancy status",
        f"Arrears on {TODAY.isoformat()} (GBP)",
    ]
    # 1500 + 20 due before today, minus the live payments dated on or before today (1000 + 70;
    # the reversed 50 does not count). The other tenancy is paid ahead, so it is not listed.
    assert [x[1:] for x in arrears[1:]] == [["Tom Tenant", "Active", exports.pounds(45000)]]
    r = await client.get(
        "/api/v1/rent/exports/arrears",
        headers=w["staff"],
        params={"on": (TODAY + timedelta(days=1)).isoformat()},
    )
    assert r.status_code == 422
    assert (r.json()["errors"][0]["loc"], r.json()["errors"][0]["msg"]) == (
        ["query", "on"],
        "Choose a date on or before today",
    )


async def test_statement_export_and_the_row_limit(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    w = await statement_world(issuer, idp, migrator_engine)
    url = f"/api/v1/rent/statements/{w['landlord']}/export"
    rows = _rows(await client.get(url, headers=w["staff"]))
    assert rows[0] == [
        "Property",
        "Shared with other landlords",
        "Line",
        "Date",
        "Details",
        "Amount (GBP)",
        "Reversed",
        "In totals",
    ]
    lines = {x[2] for x in rows[1:]}
    assert {"Rent received", "Deduction", "Net", "Net, all properties"} <= lines
    assert rows[-1] == ["", "", "Net, all properties", "", "", "780.00", "", ""]
    reversed_lines = [x for x in rows[1:] if x[6] == "Yes"]
    assert reversed_lines and all(x[7] == "No" for x in reversed_lines)
    [row] = await audit_rows(migrator_engine, w["agency"], "rent.export")
    assert row["metadata"]["kind"] == "statement"
    assert row["metadata"]["landlord_id"] == str(w["landlord"])

    other = await client.get(f"/api/v1/rent/statements/{w['sam']}/export", headers=w["landlord_h"])
    assert other.status_code == 404

    monkeypatch.setattr(exports, "MAX_ROWS", 2)
    r = await client.get("/api/v1/rent/exports/payments", headers=w["staff"])
    assert r.status_code == 422
    assert r.json()["errors"][0]["msg"] == (
        "This export has more than 50,000 rows. Choose a shorter period."
    )
```

Edits to `backend/tests/isolation/test_isolation_matrix.py`:

Find:

```python
    ("GET", "/api/v1/rent/statements/{landlord}", None, "rent.statements"),
```

Replace with:

```python
    ("GET", "/api/v1/rent/statements/{landlord}", None, "rent.statements"),
    ("GET", "/api/v1/rent/statements/{landlord}/export", None, "rent.statements"),
```

Find:

```python
    ("GET", "/api/v1/rent/landlords"),
}
```

Replace with:

```python
    ("GET", "/api/v1/rent/landlords"),
    # CSV exports over what the caller can see in the active workspace (spec 6c, 6.3); the
    # optional property filter goes through the property resolver. Tested in
    # test_rent_exports_api.py.
    ("GET", "/api/v1/rent/exports/charges"),
    ("GET", "/api/v1/rent/exports/payments"),
    ("GET", "/api/v1/rent/exports/arrears"),
}
```

- [ ] **Step 2: Run them and see them fail**

Run: `cd backend && uv run pytest -q tests/unit/test_rent_exports.py tests/integration/test_rent_exports_api.py`
Expected: FAIL (`app.rent.exports` does not exist).

- [ ] **Step 3: Write the module and the routes**

New file `backend/app/rent/exports.py`:

```python
"""CSV exports (spec 6c, 6.3): charges, payments, arrears on a date and the lines of a landlord
statement, limited to what the caller can already see (the whole workspace for the managing
side, their own properties for a landlord). UTF-8 with a byte order mark, CRLF line ends, ISO
dates, pounds with two decimals and no symbol. A text cell that a spreadsheet would treat as a
formula is prefixed with an apostrophe; numbers and dates the server writes are not text cells.
Each export is audited with its kind, row count, period and filter, never a cell's content."""

import csv
import io
from datetime import date
from typing import Any
from uuid import UUID

from sqlalchemy import BigInteger, ColumnElement, Select, and_, case, cast, func, select

from app.access.resources import require_resource, visible_ids
from app.access.service import audit
from app.auth.deps import Ctx
from app.cases.counters import format_reference
from app.core.errors import NotFound
from app.properties.address import property_address_expr
from app.properties.models import Property
from app.properties.repository import lead_tenant_name_expr
from app.rent import statements
from app.rent.deductions import CATEGORY_LABELS
from app.rent.models import CREDIT_KINDS, DEBIT_KINDS, MAX_EXPORT_ROWS, RentEntry
from app.tenancies.models import Tenancy
from app.viewings.rules import london_today

MAX_ROWS = MAX_EXPORT_ROWS  # read at call time, so a test can lower it
TOO_MANY_ROWS = "This export has more than 50,000 rows. Choose a shorter period."
ON_AFTER_TODAY = "Choose a date on or before today"
PROPERTY_NOT_FOUND = "property not found"
FORMULA_START = ("=", "+", "-", "@", "\t", "\r")
TYPE_LABELS = {"charge": "Rent due", "opening_owed": "Owed before tracking", "debit": "Extra charge"}
METHOD_LABELS = {
    "bank_transfer": "Bank transfer",
    "standing_order": "Standing order",
    "cash": "Cash",
    "cheque": "Cheque",
    "card": "Card",
    "other": "Other",
}
STATUS_LABELS = {"active": "Active", "ended": "Ended"}


def cell(value: str) -> str:
    """A text cell: prefixed with an apostrophe when a spreadsheet would run it as a formula."""
    return "'" + value if value.startswith(FORMULA_START) else value


def pounds(pence: int) -> str:
    sign = "-" if pence < 0 else ""
    whole, part = divmod(abs(pence), 100)
    return f"{sign}{whole}.{part:02d}"


def yes_no(value: bool) -> str:
    return "Yes" if value else "No"


def to_csv(header: list[str], rows: list[list[str]]) -> bytes:
    """Rows are already formatted (text cells through `cell`)."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(header)
    writer.writerows(rows)
    return ("\ufeff" + buffer.getvalue()).encode("utf-8")


def _check_rows(count: int, field: str) -> None:
    if count > MAX_ROWS:
        raise statements.query_invalid(field, TOO_MANY_ROWS, count)


async def _audit(ctx: Ctx, **metadata: object) -> None:
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action="rent.export",
        outcome="allowed",
        target_type="agency",
        target_id=str(ctx.agency_id),
        metadata={k: v for k, v in metadata.items() if v is not None},
    )


async def _scoped(ctx: Ctx, stmt: Select[Any], property_id: UUID | None) -> Select[Any]:
    """Restrict to the caller's visible properties, and to one when asked (404 otherwise)."""
    if property_id is not None:
        try:
            await require_resource(ctx, "property", property_id)
        except NotFound:
            raise NotFound(PROPERTY_NOT_FOUND) from None
        stmt = stmt.where(Tenancy.property_id == property_id)
    visible = visible_ids(ctx, "property")
    return stmt if visible is None else stmt.where(Tenancy.property_id.in_(visible))


def _base(*columns: Any) -> Select[Any]:
    return (
        select(*columns)
        .select_from(RentEntry)
        .join(Tenancy, Tenancy.id == RentEntry.tenancy_id)
        .join(Property, Property.id == Tenancy.property_id)
    )


async def charges(
    ctx: Ctx, *, from_: date | None, to: date | None, property_id: UUID | None
) -> tuple[bytes, str]:
    start, end = statements.period(from_, to, london_today())
    stmt = _base(
        RentEntry.effective_on,
        property_address_expr(),
        lead_tenant_name_expr(Tenancy.id),
        RentEntry.kind,
        RentEntry.amount_pence,
        RentEntry.reversed_at.is_not(None),
    ).where(
        RentEntry.kind.in_(DEBIT_KINDS),
        RentEntry.effective_on >= start,
        RentEntry.effective_on <= end,
    )
    stmt = (await _scoped(ctx, stmt, property_id)).order_by(
        RentEntry.effective_on, property_address_expr(), RentEntry.created_at, RentEntry.id
    )
    found = (await ctx.db.execute(stmt.limit(MAX_ROWS + 1))).all()
    _check_rows(len(found), "to")
    rows = [
        [
            d.isoformat(),
            cell(address),
            cell(lead or ""),
            TYPE_LABELS[kind],
            pounds(amount),
            yes_no(rev),
        ]
        for d, address, lead, kind, amount, rev in found
    ]
    await _audit(
        ctx,
        kind="charges",
        rows=len(rows),
        **{"from": start.isoformat(), "to": end.isoformat()},
        property_id=str(property_id) if property_id else None,
    )
    header = ["Due date", "Property", "Lead tenant", "Type", "Amount (GBP)", "Reversed"]
    return to_csv(header, rows), f"rent-charges-{start.isoformat()}-to-{end.isoformat()}.csv"


async def payments(
    ctx: Ctx, *, from_: date | None, to: date | None, property_id: UUID | None
) -> tuple[bytes, str]:
    start, end = statements.period(from_, to, london_today())
    stmt = _base(
        RentEntry.effective_on,
        RentEntry.receipt_number,
        property_address_expr(),
        lead_tenant_name_expr(Tenancy.id),
        RentEntry.method,
        RentEntry.reference,
        RentEntry.amount_pence,
        RentEntry.reversed_at.is_not(None),
    ).where(
        RentEntry.kind == "payment",
        RentEntry.effective_on >= start,
        RentEntry.effective_on <= end,
    )
    stmt = (await _scoped(ctx, stmt, property_id)).order_by(
        RentEntry.effective_on, RentEntry.receipt_number
    )
    found = (await ctx.db.execute(stmt.limit(MAX_ROWS + 1))).all()
    _check_rows(len(found), "to")
    rows = [
        [
            d.isoformat(),
            format_reference("receipt", number),
            cell(address),
            cell(lead or ""),
            METHOD_LABELS.get(method or "", ""),
            cell(reference),
            pounds(amount),
            yes_no(rev),
        ]
        for d, number, address, lead, method, reference, amount, rev in found
    ]
    await _audit(
        ctx,
        kind="payments",
        rows=len(rows),
        **{"from": start.isoformat(), "to": end.isoformat()},
        property_id=str(property_id) if property_id else None,
    )
    header = [
        "Date received",
        "Receipt",
        "Property",
        "Lead tenant",
        "Method",
        "Reference",
        "Amount (GBP)",
        "Reversed",
    ]
    return to_csv(header, rows), f"rent-payments-{start.isoformat()}-to-{end.isoformat()}.csv"


async def arrears(ctx: Ctx, *, on: date | None, property_id: UUID | None) -> tuple[bytes, str]:
    """Per tracked tenancy with arrears on `on`: live charges and extra charges due before that
    date, minus live payments and credits dated on or before it (D15)."""
    today = london_today()
    day = on or today
    if day > today:
        raise statements.query_invalid("on", ON_AFTER_TODAY, day.isoformat())

    def amount_sum(condition: ColumnElement[bool]) -> ColumnElement[int]:
        return cast(func.sum(case((condition, RentEntry.amount_pence), else_=0)), BigInteger)

    due = amount_sum(and_(RentEntry.kind.in_(DEBIT_KINDS), RentEntry.effective_on < day))
    paid = amount_sum(and_(RentEntry.kind.in_(CREDIT_KINDS), RentEntry.effective_on <= day))
    owed = due - paid
    stmt = (
        _base(property_address_expr(), lead_tenant_name_expr(Tenancy.id), Tenancy.status, owed)
        .where(RentEntry.reversed_at.is_(None))
        .group_by(Tenancy.id, Property.id)
        .having(owed > 0)
    )
    stmt = (await _scoped(ctx, stmt, property_id)).order_by(property_address_expr(), Tenancy.id)
    found = (await ctx.db.execute(stmt.limit(MAX_ROWS + 1))).all()
    _check_rows(len(found), "on")
    rows = [
        [cell(address), cell(lead or ""), STATUS_LABELS.get(status, status), pounds(int(amount))]
        for address, lead, status, amount in found
    ]
    await _audit(
        ctx,
        kind="arrears",
        rows=len(rows),
        on=day.isoformat(),
        property_id=str(property_id) if property_id else None,
    )
    header = ["Property", "Lead tenant", "Tenancy status", f"Arrears on {day.isoformat()} (GBP)"]
    return to_csv(header, rows), f"rent-arrears-{day.isoformat()}.csv"


async def statement(
    ctx: Ctx, landlord_id: UUID, *, from_: date | None, to: date | None
) -> tuple[bytes, str]:
    """The statement's lines, then per property and overall the totals (reversed lines are
    listed with "In totals: No")."""
    start, end = statements.period(from_, to, london_today())
    s = await statements.build(ctx, landlord_id, start, end)
    lines = sum(len(p.payments) + len(p.deductions) for p in s.properties)
    _check_rows(lines, "to")
    rows: list[list[str]] = []
    for p in s.properties:
        address, shared = cell(p.address), yes_no(p.shared)
        for pay in p.payments:
            details = ", ".join(
                x
                for x in (pay.receipt_number, METHOD_LABELS[pay.method], pay.lead_tenant_name or "")
                if x
            )
            rows.append(
                [
                    address,
                    shared,
                    "Rent received",
                    pay.received_on.isoformat(),
                    cell(details),
                    pounds(pay.amount_pence),
                    yes_no(pay.reversed),
                    yes_no(not pay.reversed),
                ]
            )
        for d in p.deductions:
            label = CATEGORY_LABELS[d.category]
            details = f"{label}: {d.description}" if d.description else label
            rows.append(
                [
                    address,
                    shared,
                    "Deduction",
                    d.dated_on.isoformat(),
                    cell(details),
                    pounds(d.amount_pence),
                    yes_no(d.reversed),
                    yes_no(not d.reversed),
                ]
            )
        for label, amount in (
            ("Total received", p.received_pence),
            ("Total deductions", p.deductions_pence),
            ("Net", p.net_pence),
        ):
            rows.append([address, shared, label, "", "", pounds(amount), "", ""])
    for label, amount in (
        ("Total received, all properties", s.received_pence),
        ("Total deductions, all properties", s.deductions_pence),
        ("Net, all properties", s.net_pence),
    ):
        rows.append(["", "", label, "", "", pounds(amount), "", ""])
    await _audit(
        ctx,
        kind="statement",
        rows=lines,
        **{"from": start.isoformat(), "to": end.isoformat()},
        landlord_id=str(landlord_id),
    )
    header = [
        "Property",
        "Shared with other landlords",
        "Line",
        "Date",
        "Details",
        "Amount (GBP)",
        "Reversed",
        "In totals",
    ]
    return to_csv(header, rows), f"landlord-statement-{start.isoformat()}-to-{end.isoformat()}.csv"
```

Edits to `backend/app/rent/router.py`:

Find:

```python
from fastapi import APIRouter, Depends, Query, Request
```

Replace with:

```python
from fastapi import APIRouter, Depends, Query, Request, Response
```

Find:

```python
from app.core.documents import DocumentStore, get_documents
```

Replace with:

```python
from app.core.documents import DocumentStore, attachment_header, get_documents
```

Find:

```python
from app.rent import deductions, deposits, reminder_settings, service, statements
```

Replace with:

```python
from app.rent import deductions, deposits, exports, reminder_settings, service, statements
```

Find:

```python
WRITE_LIMIT = [Depends(rate_limit("rent-write", "rate_limit_auth_per_minute"))]
```

Replace with:

```python
WRITE_LIMIT = [Depends(rate_limit("rent-write", "rate_limit_auth_per_minute"))]
# Exports have a bucket of their own, so downloading does not use up the write limit (D19).
EXPORT_LIMIT = [Depends(rate_limit("rent-export", "rate_limit_auth_per_minute"))]
CSV_RESPONSE: dict[int | str, dict[str, object]] = {
    200: {"description": "A CSV file", "content": {"text/csv": {"schema": {"type": "string"}}}}
}


def _csv(content: bytes, filename: str) -> Response:
    return Response(
        content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": attachment_header(filename), "Cache-Control": "no-store"},
    )
```

Append to the end of `backend/app/rent/router.py`:

```python


# ---- Exports (spec 6c, 6.3) ------------------------------------------------------------------


@router.get(
    "/rent/statements/{landlord_id}/export",
    response_class=Response,
    responses=CSV_RESPONSE,
    dependencies=EXPORT_LIMIT,
)
async def export_statement(
    landlord_id: UUID,
    from_: date | None = Query(default=None, alias="from"),
    to: date | None = None,
    ctx: Ctx = Depends(_statements),
) -> Response:
    content, name = await exports.statement(ctx, landlord_id, from_=from_, to=to)
    await ctx.db.commit()
    return _csv(content, name)


@router.get(
    "/rent/exports/charges",
    response_class=Response,
    responses=CSV_RESPONSE,
    dependencies=EXPORT_LIMIT,
)
async def export_charges(
    from_: date | None = Query(default=None, alias="from"),
    to: date | None = None,
    property_id: UUID | None = None,
    ctx: Ctx = Depends(_statements),
) -> Response:
    content, name = await exports.charges(ctx, from_=from_, to=to, property_id=property_id)
    await ctx.db.commit()
    return _csv(content, name)


@router.get(
    "/rent/exports/payments",
    response_class=Response,
    responses=CSV_RESPONSE,
    dependencies=EXPORT_LIMIT,
)
async def export_payments(
    from_: date | None = Query(default=None, alias="from"),
    to: date | None = None,
    property_id: UUID | None = None,
    ctx: Ctx = Depends(_statements),
) -> Response:
    content, name = await exports.payments(ctx, from_=from_, to=to, property_id=property_id)
    await ctx.db.commit()
    return _csv(content, name)


@router.get(
    "/rent/exports/arrears",
    response_class=Response,
    responses=CSV_RESPONSE,
    dependencies=EXPORT_LIMIT,
)
async def export_arrears(
    on: date | None = None,
    property_id: UUID | None = None,
    ctx: Ctx = Depends(_statements),
) -> Response:
    content, name = await exports.arrears(ctx, on=on, property_id=property_id)
    await ctx.db.commit()
    return _csv(content, name)
```

- [ ] **Step 4: Run the tests and the gate**

Run: `cd backend && uv run pytest -q tests/unit/test_rent_exports.py tests/integration/test_rent_exports_api.py tests/isolation/test_isolation_matrix.py`
Expected: PASS. Then the backend gate.

- [ ] **Step 5: Commit**

```bash
git add backend/app/rent/exports.py backend/app/rent/router.py backend/tests/isolation/test_isolation_matrix.py backend/tests/unit/test_rent_exports.py backend/tests/integration/test_rent_exports_api.py
git commit -m "feat(rent): CSV exports of charges, payments, arrears and statement lines" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---
### Task B-7: Retention of deposits, their files and deductions; the regenerated client types

The `rent` family of `purge-applications` (D18, D24) now also purges deposit records and deductions past
`rent_retention_years`:

- A deposit is purged once its tenancy ended before the cut-off and neither the record nor any of its files
  changed since. Its files are deleted first (a storage failure, or no store, leaves the deposit for the next
  run); then the reference and the note are blanked. Amount, dates, `held_by` and the scheme name stay.
- A deduction is purged once it was recorded, and reversed if it was, before the cut-off: the description and the
  reversal reason are blanked.

`run_rent` and `rent_agency` take an optional `store`; the CLI passes the one it already builds. Audit rows
`rent.deposit_purge` and `rent.deduction_purge` hold counts only. The command prints two new keys. Last, the
client types are regenerated for every schema change of B-2 to B-7.

**Files:**

- Modify: `backend/app/rent/daily.py`
- Modify: `backend/app/cli.py`
- Modify: `backend/tests/integration/test_retention.py`
- Modify: `backend/tests/integration/test_marketplace_reports.py`
- Create: `backend/tests/integration/test_rent_deposits_retention.py`
- Generated: `frontend/openapi.json`, `frontend/src/api/schema.d.ts`, `public-site/src/api/schema.d.ts`

**Interfaces:**

- Consumes: `app.cases.retention._purge_files`, `_cutoff`, `_audit_counts`; B-1's tables; `TenancyDeposit`,
  `RentDeduction`, `EvidenceFile.deposit_id`.
- Produces: `RentJob.deposits_purged`, `RentJob.deductions_purged`; `rent_agency(db, agency_id, *, now, years,
  store=None)`, `run_rent(engine, *, years, now=None, store=None)`; output keys `rent_deposits_purged`,
  `rent_deductions_purged` (after `rent_accounts_purged`).

- [ ] **Step 1: Write the failing tests**

New file `backend/tests/integration/test_rent_deposits_retention.py` (it calls `rent_agency` for its own workspace
only, as the overview requires for a moved clock):

```python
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
        await conn.execute(text("SELECT set_config('app.agency_id', :a, false)"), {"a": str(agency)})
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
```

Edit `backend/tests/integration/test_retention.py`:

Find:

```python
        "rent_accounts_purged": 0,
```

Replace with:

```python
        "rent_accounts_purged": 0,
        "rent_deposits_purged": 0,
        "rent_deductions_purged": 0,
```

Edit `backend/tests/integration/test_marketplace_reports.py`:

Find:

```python
        "rent_accounts_purged",
```

Replace with:

```python
        "rent_accounts_purged",
        "rent_deposits_purged",
        "rent_deductions_purged",
```

- [ ] **Step 2: Run them and see them fail**

Run: `cd backend && uv run pytest -q tests/integration/test_rent_deposits_retention.py tests/integration/test_retention.py`
Expected: FAIL (`rent_agency` takes no `store`; the output lacks the new keys).

- [ ] **Step 3: Write the purge**

Edits to `backend/app/rent/daily.py`:

Find:

```python
   read-only.

Idempotent. Audit rows hold counts only."""
```

Replace with:

```python
   read-only.
3. Deposits and deductions (spec 6c, section 7): a deposit is purged once its tenancy ended
   before the cut-off and neither the record nor any of its files changed since; its files are
   deleted first (a storage failure, or no store, leaves it for the next run), then the
   reference and the note are blanked. A deduction is purged once it was recorded, and reversed
   if it was, before the cut-off: the description and the reason are blanked. Amounts, dates
   and rows stay.

Idempotent. Audit rows hold counts only."""
```

Find:

```python
from app.cases.retention import _audit_counts, _cutoff
from app.core.db import set_db_scope
```

Replace with:

```python
from app.cases.retention import _audit_counts, _cutoff, _purge_files
from app.core.db import set_db_scope
from app.core.documents import DocumentStore
from app.evidence.models import EvidenceFile
```

Find:

```python
from app.rent.models import TRACKABLE_STATUSES, RentAccount, RentEntry
```

Replace with:

```python
from app.rent.models import (
    TRACKABLE_STATUSES,
    RentAccount,
    RentDeduction,
    RentEntry,
    TenancyDeposit,
)
```

Find:

```python
@dataclass
class RentJob:
    charges_created: int = 0
    accounts_purged: int = 0

    def add(self, other: "RentJob") -> None:
        self.charges_created += other.charges_created
        self.accounts_purged += other.accounts_purged
```

Replace with:

```python
@dataclass
class RentJob:
    charges_created: int = 0
    accounts_purged: int = 0
    deposits_purged: int = 0
    deductions_purged: int = 0

    def add(self, other: "RentJob") -> None:
        self.charges_created += other.charges_created
        self.accounts_purged += other.accounts_purged
        self.deposits_purged += other.deposits_purged
        self.deductions_purged += other.deductions_purged
```

Find:

```python
async def rent_agency(db: AsyncSession, agency_id: UUID, *, now: datetime, years: int) -> RentJob:
```

Replace with:

```python
def _deposit_expired(cutoff: datetime) -> ColumnElement[bool]:
    """The retention rule for one deposit (no join)."""
    ended = exists().where(
        Tenancy.id == TenancyDeposit.tenancy_id,
        Tenancy.status == "ended",
        Tenancy.ended_on < cutoff.date(),
    )
    recent_file = exists().where(
        EvidenceFile.deposit_id == TenancyDeposit.id, EvidenceFile.created_at >= cutoff
    )
    return and_(
        TenancyDeposit.purged_at.is_(None),
        TenancyDeposit.updated_at < cutoff,
        ended,
        ~recent_file,
    )


async def _purge_deposits(
    db: AsyncSession, store: DocumentStore | None, cutoff: datetime
) -> tuple[int, int]:
    """(deposits purged, files deleted). Each deposit is locked, then checked again in a second
    statement (see `_purge_account`)."""
    candidates = (
        await db.execute(
            select(TenancyDeposit.id).where(_deposit_expired(cutoff)).order_by(TenancyDeposit.id)
        )
    ).scalars()
    purged = files = 0
    for deposit_id in list(candidates):
        await db.execute(
            select(TenancyDeposit.id).where(TenancyDeposit.id == deposit_id).with_for_update()
        )
        still = await db.execute(
            select(TenancyDeposit.id).where(
                TenancyDeposit.id == deposit_id, _deposit_expired(cutoff)
            )
        )
        if still.scalar_one_or_none() is None:
            continue
        deleted = await _purge_files(
            db, store, EvidenceFile.deposit_id == deposit_id, "deposits"
        )
        if deleted is None:  # storage failed or is not set up: retried on the next run
            continue
        await db.execute(
            update(TenancyDeposit)
            .where(TenancyDeposit.id == deposit_id)
            .values(reference="", note="", purged_at=func.now())
        )
        purged += 1
        files += deleted
    return purged, files


async def _purge_deductions(db: AsyncSession, cutoff: datetime) -> int:
    """One statement: a reversal committed meanwhile is seen when the row is re-checked."""
    done = await db.execute(
        update(RentDeduction)
        .where(
            RentDeduction.purged_at.is_(None),
            RentDeduction.created_at < cutoff,
            or_(RentDeduction.reversed_at.is_(None), RentDeduction.reversed_at < cutoff),
        )
        .values(description="", reversal_reason="", purged_at=func.now())
        .returning(RentDeduction.id)
    )
    return len(done.all())


async def rent_agency(
    db: AsyncSession,
    agency_id: UUID,
    *,
    now: datetime,
    years: int,
    store: DocumentStore | None = None,
) -> RentJob:
```

Find:

```python
    if purged:
        await _audit_counts(
            db, agency_id, "rent.purge", accounts_purged=purged, entries_blanked=blanked
        )
    return RentJob(created, purged)
```

Replace with:

```python
    if purged:
        await _audit_counts(
            db, agency_id, "rent.purge", accounts_purged=purged, entries_blanked=blanked
        )
    deposits, files = await _purge_deposits(db, store, cutoff)
    if deposits:
        await _audit_counts(
            db, agency_id, "rent.deposit_purge", deposits_purged=deposits, files_deleted=files
        )
    deducted = await _purge_deductions(db, cutoff)
    if deducted:
        await _audit_counts(db, agency_id, "rent.deduction_purge", deductions_purged=deducted)
    return RentJob(created, purged, deposits, deducted)
```

Find:

```python
async def run_rent(engine: AsyncEngine, *, years: int, now: datetime | None = None) -> RentJob:
    """One transaction per agency; returns the totals. Raises `PurgeIncomplete` (after the
    other agencies ran) if any agency failed."""
    moment = now or datetime.now(UTC)

    async def work(db: AsyncSession, agency_id: UUID) -> RentJob:
        return await rent_agency(db, agency_id, now=moment, years=years)
```

Replace with:

```python
async def run_rent(
    engine: AsyncEngine,
    *,
    years: int,
    now: datetime | None = None,
    store: DocumentStore | None = None,
) -> RentJob:
    """One transaction per agency; returns the totals. Raises `PurgeIncomplete` (after the
    other agencies ran) if any agency failed. Without a store, deposits with files wait."""
    moment = now or datetime.now(UTC)

    async def work(db: AsyncSession, agency_id: UUID) -> RentJob:
        return await rent_agency(db, agency_id, now=moment, years=years, store=store)
```

Edits to `backend/app/cli.py`:

Find:

```python
        rent = await _family(
            "rent", RentJob(), failed, run_rent(engine, years=settings.rent_retention_years)
        )
```

Replace with:

```python
        rent = await _family(
            "rent",
            RentJob(),
            failed,
            run_rent(engine, years=settings.rent_retention_years, store=store),
        )
```

Find:

```python
                "rent_accounts_purged": rent.accounts_purged,
```

Replace with:

```python
                "rent_accounts_purged": rent.accounts_purged,
                "rent_deposits_purged": rent.deposits_purged,
                "rent_deductions_purged": rent.deductions_purged,
```

- [ ] **Step 4: Regenerate the client types**

Run (Node on the path first, as the Global Constraints say):

```bash
export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"
(cd backend && uv run python -m app.cli export-openapi --out ../frontend/openapi.json) && (cd frontend && npm run gen:api) && (cd public-site && npm run gen:api)
```

Expected: `frontend/src/api/schema.d.ts` now has `DepositOut`, `DepositIn`, `DeductionOut`, `StatementOut`,
`LandlordOut` and the export paths; `public-site/src/api/schema.d.ts` changes only where it shares the OpenAPI
document. Check with `grep -c "StatementOut" frontend/src/api/schema.d.ts` (at least 1).

- [ ] **Step 5: Run the tests and the gates**

Run: `cd backend && uv run pytest -q tests/integration/test_rent_deposits_retention.py tests/integration/test_retention.py tests/integration/test_marketplace_reports.py tests/integration/test_rent_job.py tests/integration/test_cli.py`
Expected: PASS. Then the backend gate, and `cd frontend && npm run typecheck` (the frontend still builds against the
new types; nothing uses them yet).

- [ ] **Step 6: Commit**

```bash
git add backend/app/rent/daily.py backend/app/cli.py backend/tests/integration/test_retention.py backend/tests/integration/test_marketplace_reports.py backend/tests/integration/test_rent_deposits_retention.py frontend/openapi.json frontend/src/api/schema.d.ts public-site/src/api/schema.d.ts
git commit -m "feat(rent): retention of deposits, their files and deductions; regenerate client types" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```
