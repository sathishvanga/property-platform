# Renewals and move-out (Sub-project 9) Implementation Plan - Part 01: Backend

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Migration 0023, archive, renewals, notices, move-out records with the forwarding address and the check-out link, deposit deductions with the deposit return summary, notifications and renewal settings, the two job families, erasure, and the regenerated client types.

**Architecture:** Seven tasks in order B-1 to B-7. Each starts from the state the previous one left. New files are given in full; changes to existing files are **Edits** (a `Find` block that occurs exactly once, and a `Replace with` block), as the overview's Global Constraints describe.

**Tech Stack:** See `2026-12-22-renewals-move-out-00-overview.md`.

**Spec:** `docs/superpowers/specs/2026-12-22-renewals-move-out-design.md` (D1 to D24). The overview's Global Constraints and Shared contracts apply to every task here.

---

### Task B-1: Migration 0023, models, config, factories, schema tests

Migration `0023` changes `tenancies` (renewal link, archive flag and guard, the `renewed` end reason) and `tenancy_deposits` (carried over), adds five agency-owned tables, an insert guard that refuses rows for an archived tenancy on five tables, permissions 47 to 49, and the notification category and target `tenancy`.

**Files:**

- Create: `backend/migrations/versions/0023_renewals_move_out.py`
- Create: `backend/app/move_out/__init__.py` (empty)
- Create: `backend/app/move_out/models.py`
- Modify: `backend/app/tenancies/models.py`
- Modify: `backend/app/rent/models.py`
- Modify: `backend/app/notifications/models.py`
- Modify: `backend/app/models_registry.py`
- Modify: `backend/app/core/config.py`
- Modify: `backend/tests/factories.py`
- Modify: `backend/tests/integration/test_reference_data.py`
- Create: `backend/tests/integration/test_move_out_schema.py`

**Interfaces:**

- Consumes: `tenancies`, `tenancy_deposits`, `rent_entries`, `notifications`, `notification_preferences` as migration 0022 left them; `tests.rls_helpers`.
- Produces: `app.move_out.models.RenewalSettings`, `RenewalReminder`, `TenancyNotice`, `MoveOut`, `DepositDeduction`; constants `GIVEN_BY`, `DEPOSIT_RESPONSES`, `DEDUCTION_CATEGORIES`, `MAX_NOTE = 500`, `MAX_KEYS_NOTE = 200`, `MAX_METER_READINGS = 500`, `MAX_ADDRESS = 500`, `MAX_DESCRIPTION = 200`, `LEAD_DAYS = (14, 180)`, `DEFAULT_LEAD_DAYS = 60`; `Tenancy.renews_tenancy_id`, `Tenancy.archived_at`, `Tenancy.archived_by`; `END_REASONS` with `renewed`; `TenancyDeposit.carried_from_tenancy_id`; `CATEGORIES` and `TARGET_TYPES` with `tenancy`; settings `move_out_archive_days`, `move_out_forwarding_days`, `move_out_retention_years`.
- Produces (tests): `tests.factories.archive_tenancy(engine, agency_id, tenancy_id, *, by=None)`, `link_renewal(engine, agency_id, tenancy_id, renews_tenancy_id)`, `create_notice(engine, agency_id, tenancy_id, recorded_by, *, given_by="tenant", given_on=None, last_day=None, note="", withdrawn_reason="")`, `create_move_out(engine, agency_id, tenancy_id, created_by, *, forwarding_address="", note="", keys_note="", meter_readings="", updated_at=None)`, `create_deposit_deduction(engine, agency_id, tenancy_id, deposit_id, created_by, *, category="cleaning", description="End of tenancy clean", amount_pence=15000, created_at=None, reversed_at=None, reversal_reason="")`.

- [ ] **Step 1: Write the failing tests**

Append to the end of `backend/tests/factories.py`:

```python


# ---- Renewals and move-out (sub-project 9) ----


async def archive_tenancy(
    engine: AsyncEngine, agency_id: UUID, tenancy_id: UUID, *, by: UUID | None = None
) -> None:
    """Mark an ended tenancy archived, as the app or the job does (memberships untouched)."""
    async with engine.begin() as conn:
        await _scoped(conn, agency_id)
        await conn.execute(
            text("UPDATE tenancies SET archived_at = now(), archived_by = :by WHERE id = :t"),
            {"t": tenancy_id, "by": by},
        )


async def link_renewal(
    engine: AsyncEngine, agency_id: UUID, tenancy_id: UUID, renews_tenancy_id: UUID
) -> None:
    """Make `tenancy_id` the renewal of `renews_tenancy_id` (the link is set once)."""
    async with engine.begin() as conn:
        await _scoped(conn, agency_id)
        await conn.execute(
            text("UPDATE tenancies SET renews_tenancy_id = :r WHERE id = :t"),
            {"t": tenancy_id, "r": renews_tenancy_id},
        )


async def create_notice(
    engine: AsyncEngine,
    agency_id: UUID,
    tenancy_id: UUID,
    recorded_by: UUID,
    *,
    given_by: str = "tenant",
    given_on: date | None = None,
    last_day: date | None = None,
    note: str = "",
    withdrawn_reason: str = "",
) -> UUID:
    """A notice row only: it does not touch the tenancy's scheduled end."""
    given = given_on or date.today()
    async with engine.begin() as conn:
        await _scoped(conn, agency_id)
        notice_id: UUID = (
            await conn.execute(
                text(
                    "INSERT INTO tenancy_notices (agency_id, tenancy_id, given_by, given_on, "
                    "last_day, note, recorded_by) VALUES (:a, :t, :g, :on, :last, :note, :by) "
                    "RETURNING id"
                ),
                {
                    "a": agency_id,
                    "t": tenancy_id,
                    "g": given_by,
                    "on": given,
                    "last": last_day or given + timedelta(days=30),
                    "note": note,
                    "by": recorded_by,
                },
            )
        ).scalar_one()
        if withdrawn_reason:
            await conn.execute(
                text(
                    "UPDATE tenancy_notices SET withdrawn_at = now(), withdrawn_by = :by, "
                    "withdrawal_reason = :r WHERE id = :n"
                ),
                {"n": notice_id, "by": recorded_by, "r": withdrawn_reason},
            )
    return notice_id


async def create_move_out(
    engine: AsyncEngine,
    agency_id: UUID,
    tenancy_id: UUID,
    created_by: UUID,
    *,
    forwarding_address: str = "",
    note: str = "",
    keys_note: str = "",
    meter_readings: str = "",
    updated_at: datetime | None = None,
) -> UUID:
    async with engine.begin() as conn:
        await _scoped(conn, agency_id)
        move_out_id: UUID = (
            await conn.execute(
                text(
                    "INSERT INTO move_outs (agency_id, tenancy_id, forwarding_address, "
                    "forwarding_given_on, forwarding_given_by, note, keys_note, meter_readings, "
                    "created_by, updated_by, created_at, updated_at) VALUES (:a, :t, :addr, "
                    "CASE WHEN :addr <> '' THEN CURRENT_DATE END, "
                    "CASE WHEN :addr <> '' THEN CAST(:by AS uuid) END, :note, :keys, :meters, "
                    ":by, :by, coalesce(CAST(:at AS timestamptz), now()), "
                    "coalesce(CAST(:at AS timestamptz), now())) RETURNING id"
                ),
                {
                    "a": agency_id,
                    "t": tenancy_id,
                    "addr": forwarding_address,
                    "note": note,
                    "keys": keys_note,
                    "meters": meter_readings,
                    "by": created_by,
                    "at": updated_at,
                },
            )
        ).scalar_one()
    return move_out_id


async def create_deposit_deduction(
    engine: AsyncEngine,
    agency_id: UUID,
    tenancy_id: UUID,
    deposit_id: UUID,
    created_by: UUID,
    *,
    category: str = "cleaning",
    description: str = "End of tenancy clean",
    amount_pence: int = 15000,
    created_at: datetime | None = None,
    reversed_at: datetime | None = None,
    reversal_reason: str = "",
) -> UUID:
    async with engine.begin() as conn:
        await _scoped(conn, agency_id)
        deduction_id: UUID = (
            await conn.execute(
                text(
                    "INSERT INTO deposit_deductions (agency_id, tenancy_id, deposit_id, category, "
                    "description, amount_pence, request_key, created_by, created_at) VALUES "
                    "(:a, :t, :d, :c, :desc, :amt, :key, :by, "
                    "coalesce(CAST(:at AS timestamptz), now())) RETURNING id"
                ),
                {
                    "a": agency_id,
                    "t": tenancy_id,
                    "d": deposit_id,
                    "c": category,
                    "desc": description,
                    "amt": amount_pence,
                    "key": uuid.uuid4(),
                    "by": created_by,
                    "at": created_at,
                },
            )
        ).scalar_one()
        if reversed_at is not None:
            await conn.execute(
                text(
                    "UPDATE deposit_deductions SET reversed_at = :at, reversed_by = :by, "
                    "reversal_reason = :r WHERE id = :d"
                ),
                {"d": deduction_id, "at": reversed_at, "by": created_by, "r": reversal_reason},
            )
    return deduction_id
```

Edit `backend/tests/integration/test_reference_data.py`: in `EXPECTED`, add `"move_out.view"` and `"move_out.manage"` after `"rent.statements",` in the `agency_admin`, `agency_staff` and `owner_landlord` sets; add `"move_out.view"` after `"rent.statements",` in the `landlord` set; add `"move_out.view"` and `"move_out.give_address"` after `"rent.view",` in the `tenant` set. (Four `"rent.statements",` lines exist, at the four role sets that hold it; edit each in place. The `tenant` set's `"rent.view",` is the only one not followed by `"rent.manage",` or `"rent.statements",`.)

Create `backend/tests/integration/test_move_out_schema.py`:

```python
from datetime import date, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.factories import (
    archive_tenancy,
    create_agency,
    create_deposit,
    create_deposit_deduction,
    create_move_out,
    create_notice,
    create_property,
    create_rent_account,
    create_rent_entry,
    create_tenancy,
    create_user,
    link_renewal,
)
from tests.rls_helpers import assert_agency_isolated, forced_rls_tables

pytestmark = pytest.mark.integration
TABLES = [
    "renewal_settings",
    "renewal_reminders",
    "tenancy_notices",
    "move_outs",
    "deposit_deductions",
]
ROW_TABLES = ["tenancy_notices", "move_outs", "deposit_deductions"]
START = date(2026, 1, 1)


async def _exec(engine: AsyncEngine, agency: UUID, sql: str, **params: Any) -> None:
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        await conn.execute(text(sql), params)


async def _world(engine: AsyncEngine) -> dict[str, UUID]:
    agency = await create_agency(engine)
    staff = await create_user(engine)
    prop = await create_property(engine, agency)
    tenancy = await create_tenancy(engine, agency, prop, status="ended", start_date=START)
    deposit = await create_deposit(engine, agency, tenancy, staff, received_on=START)
    return {
        "agency": agency,
        "staff": staff,
        "property": prop,
        "tenancy": tenancy,
        "deposit": deposit,
        "notice": await create_notice(engine, agency, tenancy, staff, given_on=START),
        "move_out": await create_move_out(engine, agency, tenancy, staff, note="Keys in office"),
        "deduction": await create_deposit_deduction(engine, agency, tenancy, deposit, staff),
    }


@pytest.fixture
async def two(migrator_engine: AsyncEngine) -> dict[str, dict[str, UUID]]:
    return {"a": await _world(migrator_engine), "b": await _world(migrator_engine)}


async def test_rls_enabled_and_forced_on_every_new_table(app_engine: AsyncEngine) -> None:
    assert await forced_rls_tables(app_engine, TABLES) == set(TABLES)


@pytest.mark.parametrize("table", ROW_TABLES)
async def test_rows_visible_only_in_own_agency(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]], table: str
) -> None:
    await assert_agency_isolated(
        app_engine, table, owner=two["a"]["agency"], other=two["b"]["agency"]
    )


async def test_no_delete_grant_on_the_new_tables(app_engine: AsyncEngine) -> None:
    async with app_engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT table_name FROM information_schema.role_table_grants "
                "WHERE grantee = 'app_user' AND privilege_type = 'DELETE' "
                "AND table_name = ANY(:t)"
            ),
            {"t": TABLES},
        )
        assert list(rows) == []


async def test_archive_only_an_ended_tenancy_and_it_stays_archived(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    active = await create_tenancy(
        migrator_engine, a["agency"], await create_property(migrator_engine, a["agency"]),
        status="active",
    )
    with pytest.raises(IntegrityError, match="tenancies_archived"):
        await archive_tenancy(migrator_engine, a["agency"], active)
    await archive_tenancy(migrator_engine, a["agency"], a["tenancy"])
    with pytest.raises(DBAPIError, match="an archived tenancy stays archived"):
        await _exec(
            migrator_engine,
            a["agency"],
            "UPDATE tenancies SET archived_at = NULL WHERE id = :t",
            t=a["tenancy"],
        )


async def test_an_archived_tenancy_refuses_new_rows(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    await create_rent_account(migrator_engine, a["agency"], a["tenancy"], a["staff"], first_due_on=START)
    await archive_tenancy(migrator_engine, a["agency"], a["tenancy"])
    with pytest.raises(DBAPIError, match="this tenancy is archived"):
        await create_rent_entry(migrator_engine, a["agency"], a["tenancy"], a["staff"], effective_on=START)
    with pytest.raises(DBAPIError, match="this tenancy is archived"):
        await create_notice(migrator_engine, a["agency"], a["tenancy"], a["staff"], given_on=START)
    with pytest.raises(DBAPIError, match="this tenancy is archived"):
        await create_deposit_deduction(
            migrator_engine, a["agency"], a["tenancy"], a["deposit"], a["staff"]
        )
    # The retention purge still updates an archived tenancy's rows.
    await _exec(
        migrator_engine,
        a["agency"],
        "UPDATE move_outs SET note = '', keys_note = '', meter_readings = '', "
        "purged_at = now() WHERE id = :m",
        m=a["move_out"],
    )


async def test_one_live_notice_and_notices_are_never_edited(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    with pytest.raises(IntegrityError, match="tenancy_notices_one_live"):
        await create_notice(migrator_engine, a["agency"], a["tenancy"], a["staff"], given_on=START)
    with pytest.raises(DBAPIError, match="a notice is never edited"):
        await _exec(
            migrator_engine,
            a["agency"],
            "UPDATE tenancy_notices SET last_day = last_day + 1 WHERE id = :n",
            n=a["notice"],
        )
    with pytest.raises(IntegrityError, match="tenancy_notices_last_day"):
        await create_notice(
            migrator_engine,
            a["agency"],
            a["tenancy"],
            a["staff"],
            given_on=START,
            last_day=START - timedelta(days=1),
            withdrawn_reason="x",
        )
    await _exec(
        migrator_engine,
        a["agency"],
        "UPDATE tenancy_notices SET withdrawn_at = now(), withdrawn_by = :s, "
        "withdrawal_reason = 'Tenant changed their mind' WHERE id = :n",
        n=a["notice"],
        s=a["staff"],
    )
    with pytest.raises(DBAPIError, match="a notice is withdrawn once"):
        await _exec(
            migrator_engine,
            a["agency"],
            "UPDATE tenancy_notices SET withdrawn_at = now() + interval '1 day' WHERE id = :n",
            n=a["notice"],
        )
    # A new notice can be recorded once the old one is withdrawn.
    await create_notice(migrator_engine, a["agency"], a["tenancy"], a["staff"], given_on=START)


async def test_move_out_forwarding_fields_go_together(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    with pytest.raises(IntegrityError, match="move_outs_forwarding"):
        await _exec(
            migrator_engine,
            a["agency"],
            "UPDATE move_outs SET forwarding_address = '1 New Road' WHERE id = :m",
            m=a["move_out"],
        )
    with pytest.raises(IntegrityError, match="move_outs_tenancy_id_key"):
        await create_move_out(migrator_engine, a["agency"], a["tenancy"], a["staff"])


async def test_deposit_deductions_are_never_edited_and_reversed_once(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    with pytest.raises(DBAPIError, match="a deduction is never edited"):
        await _exec(
            migrator_engine,
            a["agency"],
            "UPDATE deposit_deductions SET amount_pence = 1 WHERE id = :d",
            d=a["deduction"],
        )
    await _exec(
        migrator_engine,
        a["agency"],
        "UPDATE deposit_deductions SET reversed_at = now(), reversed_by = :s, "
        "reversal_reason = 'Typed twice' WHERE id = :d",
        d=a["deduction"],
        s=a["staff"],
    )
    with pytest.raises(DBAPIError, match="a deduction is reversed once"):
        await _exec(
            migrator_engine,
            a["agency"],
            "UPDATE deposit_deductions SET reversed_at = now() + interval '1 day' WHERE id = :d",
            d=a["deduction"],
        )
    other_deposit = two["b"]["deposit"]
    with pytest.raises(IntegrityError):  # a deposit of another agency (composite key)
        await create_deposit_deduction(
            migrator_engine, a["agency"], a["tenancy"], other_deposit, a["staff"]
        )


async def test_renewal_link_rules_and_the_renewed_end_reason(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    prop = await create_property(migrator_engine, a["agency"])
    old = await create_tenancy(migrator_engine, a["agency"], prop, status="active", start_date=START)
    first = await create_tenancy(migrator_engine, a["agency"], prop, start_date=START + timedelta(days=400))
    second = await create_tenancy(migrator_engine, a["agency"], prop, start_date=START + timedelta(days=400))
    await link_renewal(migrator_engine, a["agency"], first, old)
    with pytest.raises(IntegrityError, match="tenancies_one_renewal"):
        await link_renewal(migrator_engine, a["agency"], second, old)
    with pytest.raises(DBAPIError, match="a renewal link is set once"):
        await link_renewal(migrator_engine, a["agency"], first, second)
    with pytest.raises(IntegrityError, match="tenancies_renews_other"):
        await link_renewal(migrator_engine, a["agency"], second, second)
    await _exec(
        migrator_engine,
        a["agency"],
        "UPDATE tenancies SET status = 'ended', ended_on = :d, end_reason = 'renewed' WHERE id = :t",
        t=old,
        d=START + timedelta(days=399),
    )


async def test_settings_lead_days_bounds(migrator_engine: AsyncEngine) -> None:
    agency = await create_agency(migrator_engine)
    staff = await create_user(migrator_engine)
    for days in (13, 181):
        with pytest.raises(IntegrityError, match="renewal_settings_lead_days_check"):
            await _exec(
                migrator_engine,
                agency,
                "INSERT INTO renewal_settings (agency_id, lead_days, updated_by) "
                "VALUES (:a, :d, :s)",
                a=agency,
                d=days,
                s=staff,
            )


async def test_permissions_and_categories(migrator_engine: AsyncEngine) -> None:
    async with migrator_engine.connect() as conn:
        rows = await conn.execute(
            text("SELECT id, key FROM permissions WHERE id BETWEEN 47 AND 49 ORDER BY id")
        )
        assert list(rows) == [
            (47, "move_out.view"),
            (48, "move_out.manage"),
            (49, "move_out.give_address"),
        ]
    agency = await create_agency(migrator_engine)
    user = await create_user(migrator_engine)
    await _exec(
        migrator_engine,
        agency,
        "INSERT INTO notifications (agency_id, recipient_user_id, type, category, target_type, "
        "target_id) VALUES (:a, :u, 'tenancy.renewal_due', 'tenancy', 'tenancy', :t)",
        a=agency,
        u=user,
        t=uuid4(),
    )
```

- [ ] **Step 2: Run them and see them fail**

Run: `cd backend && uv run pytest -q tests/integration/test_move_out_schema.py tests/integration/test_reference_data.py`
Expected: FAIL (the tables, columns and permissions do not exist yet).

- [ ] **Step 3: Write the migration**

Create `backend/migrations/versions/0023_renewals_move_out.py`:

```python
"""renewals and move-out (sub-project 9): a renewal is a new tenancy linked to the one it
renews; an ended tenancy can be archived (read-only, a flag beside the status); notices,
move-out records with a forwarding address, deductions from a deposit, renewal reminder
settings and the record of reminders sent; the `renewed` end reason; permissions 47 to 49;
the notification category and target `tenancy`

The downgrade is for development only: it deletes every notice, move-out record, deposit
deduction, renewal setting and reminder, every tenancy notification, clears archive flags and
renewal links, and turns `renewed` end reasons into `other`.

Revision ID: 0023
Revises: 0022
"""

from alembic import op

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None

AGENCY = "nullif(current_setting('app.agency_id', true), '')::uuid"
# Agency-owned tables (Foundation rules): row-level security enabled and forced.
AGENCY_TABLES = (
    "renewal_settings",
    "renewal_reminders",
    "tenancy_notices",
    "move_outs",
    "deposit_deductions",
)
# Inserts refused for an archived tenancy (spec 4.4). Updates are checked by the services,
# because the retention purges update archived rows years later.
GUARDED_TABLES = (
    "rent_entries",
    "tenancy_deposits",
    "tenancy_notices",
    "move_outs",
    "deposit_deductions",
)
MOVE_OUT_PERMISSIONS = ("move_out.view", "move_out.manage", "move_out.give_address")
# Spec D17. owner_landlord is listed explicitly (migration 0011 copied the admin's grants once).
ROLE_GRANTS = {
    "move_out.view": ("agency_admin", "agency_staff", "owner_landlord", "landlord", "tenant"),
    "move_out.manage": ("agency_admin", "agency_staff", "owner_landlord"),
    "move_out.give_address": ("tenant",),
}
PERMISSION_ROWS = (
    (47, "move_out.view", "See renewals, notices, move-out records and deposit returns"),
    (48, "move_out.manage", "Record notices, move-out details and deposit deductions, archive"),
    (49, "move_out.give_address", "Give a forwarding address for own tenancy"),
)
OLD_REASONS = (
    "'notice_given', 'fixed_term_ended', 'surrender', 'eviction', 'created_in_error', 'other'"
)
NEW_REASONS = OLD_REASONS[:-1] + ", 'renewed'"
OLD_CATEGORIES = "'agreements', 'messages', 'issues', 'complaints', 'inspections', 'rent'"
NEW_CATEGORIES = OLD_CATEGORIES + ", 'tenancy'"
OLD_TARGETS = (
    "'agreement', 'conversation', 'issue', 'complaint', 'inspection', 'inspection_summary', "
    "'rent'"
)
NEW_TARGETS = OLD_TARGETS + ", 'tenancy'"
NOT_BLANK = "~ '[^[:space:]]'"


def _check(table: str, column: str, values: str) -> list[str]:
    return [
        f"ALTER TABLE {table} DROP CONSTRAINT {table}_{column}_check",
        f"ALTER TABLE {table} ADD CONSTRAINT {table}_{column}_check CHECK ({column} IN ({values}))",
    ]


def _end_reason(values: str) -> list[str]:
    return [
        "ALTER TABLE tenancies DROP CONSTRAINT tenancies_end_reason_check",
        "ALTER TABLE tenancies ADD CONSTRAINT tenancies_end_reason_check "
        f"CHECK (end_reason IS NULL OR end_reason IN ({values}))",
    ]


UPGRADE = [
    # --- Tenancies: renewal link (D1), archive flag (D16), the renewed end reason (D3) ---------
    "ALTER TABLE tenancies ADD COLUMN renews_tenancy_id uuid",
    """
    ALTER TABLE tenancies ADD CONSTRAINT tenancies_renews_fkey
      FOREIGN KEY (agency_id, renews_tenancy_id) REFERENCES tenancies (agency_id, id)
    """,
    """
    ALTER TABLE tenancies ADD CONSTRAINT tenancies_renews_other
      CHECK (renews_tenancy_id IS NULL OR renews_tenancy_id <> id)
    """,
    """
    CREATE UNIQUE INDEX tenancies_one_renewal ON tenancies (renews_tenancy_id)
      WHERE renews_tenancy_id IS NOT NULL AND status <> 'cancelled'
    """,
    "ALTER TABLE tenancies ADD COLUMN archived_at timestamptz",
    "ALTER TABLE tenancies ADD COLUMN archived_by uuid REFERENCES users (id)",
    """
    ALTER TABLE tenancies ADD CONSTRAINT tenancies_archived
      CHECK (archived_at IS NULL OR status = 'ended')
    """,
    *_end_reason(NEW_REASONS),
    """
    CREATE FUNCTION tenancies_archive_guard() RETURNS trigger LANGUAGE plpgsql AS $fn$
    BEGIN
      IF OLD.archived_at IS NOT NULL AND (
           NEW.archived_at IS DISTINCT FROM OLD.archived_at
           OR NEW.archived_by IS DISTINCT FROM OLD.archived_by
           OR NEW.status IS DISTINCT FROM OLD.status
           OR NEW.ended_on IS DISTINCT FROM OLD.ended_on
           OR NEW.end_reason IS DISTINCT FROM OLD.end_reason) THEN
        RAISE EXCEPTION 'an archived tenancy stays archived' USING ERRCODE = 'check_violation';
      END IF;
      IF OLD.renews_tenancy_id IS NOT NULL
         AND NEW.renews_tenancy_id IS DISTINCT FROM OLD.renews_tenancy_id THEN
        RAISE EXCEPTION 'a renewal link is set once' USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER tenancies_archive_guard BEFORE UPDATE ON tenancies
      FOR EACH ROW EXECUTE FUNCTION tenancies_archive_guard()
    """,
    # --- Deposits carried over to a renewal (D4) ------------------------------------------------
    "ALTER TABLE tenancy_deposits ADD COLUMN carried_from_tenancy_id uuid",
    """
    ALTER TABLE tenancy_deposits ADD CONSTRAINT tenancy_deposits_carried_fkey
      FOREIGN KEY (agency_id, carried_from_tenancy_id) REFERENCES tenancies (agency_id, id)
    """,
    # --- Renewal settings and reminders (D5, D6) -------------------------------------------------
    """
    CREATE TABLE renewal_settings (
      agency_id uuid PRIMARY KEY REFERENCES agencies (id),
      enabled boolean NOT NULL DEFAULT true,
      lead_days smallint NOT NULL DEFAULT 60 CHECK (lead_days BETWEEN 14 AND 180),
      updated_by uuid NOT NULL REFERENCES users (id),
      updated_at timestamptz NOT NULL DEFAULT now()
    )
    """,
    """
    CREATE TABLE renewal_reminders (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL REFERENCES agencies (id),
      tenancy_id uuid NOT NULL,
      end_date date NOT NULL,
      recipients smallint NOT NULL CHECK (recipients >= 0),
      created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (agency_id, id),
      UNIQUE (tenancy_id, end_date),
      FOREIGN KEY (agency_id, tenancy_id) REFERENCES tenancies (agency_id, id)
    )
    """,
    # --- Notices (D9): never edited; withdrawn once; blanked by retention -----------------------
    f"""
    CREATE TABLE tenancy_notices (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL REFERENCES agencies (id),
      tenancy_id uuid NOT NULL,
      given_by text NOT NULL CHECK (given_by IN ('tenant', 'landlord', 'agency')),
      given_on date NOT NULL,
      last_day date NOT NULL,
      note text NOT NULL DEFAULT '' CHECK (char_length(note) <= 500),
      recorded_by uuid NOT NULL REFERENCES users (id),
      recorded_at timestamptz NOT NULL DEFAULT now(),
      withdrawn_at timestamptz,
      withdrawn_by uuid REFERENCES users (id),
      withdrawal_reason text NOT NULL DEFAULT '' CHECK (char_length(withdrawal_reason) <= 500),
      purged_at timestamptz,
      UNIQUE (agency_id, id),
      FOREIGN KEY (agency_id, tenancy_id) REFERENCES tenancies (agency_id, id),
      CONSTRAINT tenancy_notices_last_day CHECK (last_day >= given_on),
      CONSTRAINT tenancy_notices_note CHECK (note = '' OR note {NOT_BLANK}),
      CONSTRAINT tenancy_notices_withdrawal CHECK (
        (withdrawn_at IS NULL AND withdrawn_by IS NULL AND withdrawal_reason = '')
        OR (withdrawn_at IS NOT NULL AND withdrawn_by IS NOT NULL
            AND (withdrawal_reason {NOT_BLANK}
                 OR (withdrawal_reason = '' AND purged_at IS NOT NULL)))
      ),
      CONSTRAINT tenancy_notices_text_purge CHECK (
        purged_at IS NULL OR (note = '' AND withdrawal_reason = '')
      )
    )
    """,
    """
    CREATE UNIQUE INDEX tenancy_notices_one_live ON tenancy_notices (tenancy_id)
      WHERE withdrawn_at IS NULL
    """,
    """
    CREATE FUNCTION tenancy_notices_guard() RETURNS trigger LANGUAGE plpgsql AS $fn$
    BEGIN
      IF OLD.purged_at IS NOT NULL THEN
        RAISE EXCEPTION 'a purged notice never changes' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.id IS DISTINCT FROM OLD.id
         OR NEW.agency_id IS DISTINCT FROM OLD.agency_id
         OR NEW.tenancy_id IS DISTINCT FROM OLD.tenancy_id
         OR NEW.given_by IS DISTINCT FROM OLD.given_by
         OR NEW.given_on IS DISTINCT FROM OLD.given_on
         OR NEW.last_day IS DISTINCT FROM OLD.last_day
         OR NEW.recorded_by IS DISTINCT FROM OLD.recorded_by
         OR NEW.recorded_at IS DISTINCT FROM OLD.recorded_at THEN
        RAISE EXCEPTION 'a notice is never edited' USING ERRCODE = 'check_violation';
      END IF;
      IF OLD.withdrawn_at IS NOT NULL
         AND (NEW.withdrawn_at IS DISTINCT FROM OLD.withdrawn_at
              OR NEW.withdrawn_by IS DISTINCT FROM OLD.withdrawn_by) THEN
        RAISE EXCEPTION 'a notice is withdrawn once' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.note IS DISTINCT FROM OLD.note
         AND NOT (NEW.purged_at IS NOT NULL AND NEW.note = '') THEN
        RAISE EXCEPTION 'a notice is never edited' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.withdrawal_reason IS DISTINCT FROM OLD.withdrawal_reason
         AND NOT (OLD.withdrawn_at IS NULL AND NEW.withdrawn_at IS NOT NULL)
         AND NOT (NEW.purged_at IS NOT NULL AND NEW.withdrawal_reason = '') THEN
        RAISE EXCEPTION 'a withdrawal reason is written once' USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER tenancy_notices_guard BEFORE UPDATE ON tenancy_notices
      FOR EACH ROW EXECUTE FUNCTION tenancy_notices_guard()
    """,
    # --- Move-out records (D10, D13, D14): one per tenancy, last save wins ---------------------
    f"""
    CREATE TABLE move_outs (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL REFERENCES agencies (id),
      tenancy_id uuid NOT NULL UNIQUE,
      move_out_on date,
      keys_returned_on date,
      keys_note text NOT NULL DEFAULT '' CHECK (char_length(keys_note) <= 200),
      meters_read_on date,
      meter_readings text NOT NULL DEFAULT '' CHECK (char_length(meter_readings) <= 500),
      forwarding_address text NOT NULL DEFAULT ''
        CHECK (char_length(forwarding_address) <= 500),
      forwarding_given_on date,
      forwarding_given_by uuid REFERENCES users (id),
      deposit_response text NOT NULL DEFAULT 'not_recorded'
        CHECK (deposit_response IN ('not_recorded', 'agreed', 'disputed')),
      deposit_returned_on date,
      note text NOT NULL DEFAULT '' CHECK (char_length(note) <= 500),
      created_by uuid NOT NULL REFERENCES users (id),
      created_at timestamptz NOT NULL DEFAULT now(),
      updated_by uuid NOT NULL REFERENCES users (id),
      updated_at timestamptz NOT NULL DEFAULT now(),
      forwarding_blanked_at timestamptz,
      purged_at timestamptz,
      UNIQUE (agency_id, id),
      FOREIGN KEY (agency_id, tenancy_id) REFERENCES tenancies (agency_id, id),
      CONSTRAINT move_outs_forwarding CHECK (
        (forwarding_address = '') = (forwarding_given_on IS NULL)
        AND (forwarding_given_on IS NULL) = (forwarding_given_by IS NULL)
      ),
      CONSTRAINT move_outs_text CHECK (
        (keys_note = '' OR keys_note {NOT_BLANK})
        AND (meter_readings = '' OR meter_readings {NOT_BLANK})
        AND (forwarding_address = '' OR forwarding_address {NOT_BLANK})
        AND (note = '' OR note {NOT_BLANK})
      ),
      CONSTRAINT move_outs_text_purge CHECK (
        purged_at IS NULL
        OR (keys_note = '' AND meter_readings = '' AND note = '' AND forwarding_address = '')
      )
    )
    """,
    """
    CREATE FUNCTION move_outs_guard() RETURNS trigger LANGUAGE plpgsql AS $fn$
    BEGIN
      IF OLD.purged_at IS NOT NULL THEN
        RAISE EXCEPTION 'a purged move-out record never changes'
          USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.id IS DISTINCT FROM OLD.id
         OR NEW.agency_id IS DISTINCT FROM OLD.agency_id
         OR NEW.tenancy_id IS DISTINCT FROM OLD.tenancy_id
         OR NEW.created_by IS DISTINCT FROM OLD.created_by
         OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'a move-out record keeps its tenancy and creator'
          USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER move_outs_guard BEFORE UPDATE ON move_outs
      FOR EACH ROW EXECUTE FUNCTION move_outs_guard()
    """,
    # --- Deductions from a deposit (D14, D15): the 6c deduction rules -------------------------
    f"""
    CREATE TABLE deposit_deductions (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL REFERENCES agencies (id),
      tenancy_id uuid NOT NULL,
      deposit_id uuid NOT NULL,
      category text NOT NULL
        CHECK (category IN ('cleaning', 'damage', 'rent', 'missing_items', 'other')),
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
      UNIQUE (deposit_id, request_key),
      FOREIGN KEY (agency_id, tenancy_id) REFERENCES tenancies (agency_id, id),
      FOREIGN KEY (agency_id, deposit_id) REFERENCES tenancy_deposits (agency_id, id),
      CONSTRAINT deposit_deductions_description CHECK (
        description {NOT_BLANK} OR (description = '' AND purged_at IS NOT NULL)
      ),
      CONSTRAINT deposit_deductions_reversal CHECK (
        (reversed_at IS NULL AND reversed_by IS NULL AND reversal_reason = '')
        OR (reversed_at IS NOT NULL AND reversed_by IS NOT NULL
            AND (reversal_reason {NOT_BLANK}
                 OR (reversal_reason = '' AND purged_at IS NOT NULL)))
      ),
      CONSTRAINT deposit_deductions_text_purge CHECK (
        purged_at IS NULL OR (description = '' AND reversal_reason = '')
      )
    )
    """,
    "CREATE INDEX deposit_deductions_deposit_idx ON deposit_deductions (deposit_id, created_at)",
    """
    CREATE FUNCTION deposit_deductions_guard() RETURNS trigger LANGUAGE plpgsql AS $fn$
    BEGIN
      IF OLD.purged_at IS NOT NULL THEN
        RAISE EXCEPTION 'a purged deduction never changes' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.id IS DISTINCT FROM OLD.id
         OR NEW.agency_id IS DISTINCT FROM OLD.agency_id
         OR NEW.tenancy_id IS DISTINCT FROM OLD.tenancy_id
         OR NEW.deposit_id IS DISTINCT FROM OLD.deposit_id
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
    CREATE TRIGGER deposit_deductions_guard BEFORE UPDATE ON deposit_deductions
      FOR EACH ROW EXECUTE FUNCTION deposit_deductions_guard()
    """,
    # --- No new rows for an archived tenancy (spec 4.4) -----------------------------------------
    """
    CREATE FUNCTION refuse_archived_tenancy() RETURNS trigger LANGUAGE plpgsql AS $fn$
    BEGIN
      IF EXISTS (
           SELECT 1 FROM tenancies t
           WHERE t.id = NEW.tenancy_id AND t.archived_at IS NOT NULL) THEN
        RAISE EXCEPTION 'this tenancy is archived' USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    *(
        f"""
        CREATE TRIGGER {t}_archived_guard BEFORE INSERT ON {t}
          FOR EACH ROW EXECUTE FUNCTION refuse_archived_tenancy()
        """
        for t in GUARDED_TABLES
    ),
    # --- Notifications (D18) --------------------------------------------------------------------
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
    *(f"GRANT SELECT, INSERT ON {t} TO app_user" for t in AGENCY_TABLES),
    "GRANT UPDATE (enabled, lead_days, updated_by, updated_at) ON renewal_settings TO app_user",
    """
    GRANT UPDATE (withdrawn_at, withdrawn_by, withdrawal_reason, note, purged_at)
      ON tenancy_notices TO app_user
    """,
    """
    GRANT UPDATE (move_out_on, keys_returned_on, keys_note, meters_read_on, meter_readings,
                  forwarding_address, forwarding_given_on, forwarding_given_by,
                  deposit_response, deposit_returned_on, note, updated_by, updated_at,
                  forwarding_blanked_at, purged_at)
      ON move_outs TO app_user
    """,
    """
    GRANT UPDATE (reversed_at, reversed_by, reversal_reason, description, purged_at)
      ON deposit_deductions TO app_user
    """,
    # --- Permissions (D17) ----------------------------------------------------------------------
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

# Rows using the new values cannot satisfy the 0022 checks, so they are changed or deleted first
# (row-level security is lifted for that step: the owner is not a superuser).
DOWNGRADE = [
    f"""
    DELETE FROM role_permissions
      WHERE permission_id IN (SELECT id FROM permissions WHERE key IN {MOVE_OUT_PERMISSIONS!r})
    """,  # noqa: S608 - constants only, no user input
    f"DELETE FROM permissions WHERE key IN {MOVE_OUT_PERMISSIONS!r}",  # noqa: S608 - constants
    *(f"REVOKE ALL ON {t} FROM app_user" for t in AGENCY_TABLES),
    *(f"DROP TRIGGER {t}_archived_guard ON {t}" for t in GUARDED_TABLES),
    "DROP FUNCTION refuse_archived_tenancy()",
    "DROP TABLE deposit_deductions",
    "DROP TABLE move_outs",
    "DROP TABLE tenancy_notices",
    "DROP TABLE renewal_reminders",
    "DROP TABLE renewal_settings",
    "DROP FUNCTION deposit_deductions_guard()",
    "DROP FUNCTION move_outs_guard()",
    "DROP FUNCTION tenancy_notices_guard()",
    "ALTER TABLE notifications NO FORCE ROW LEVEL SECURITY",
    "DELETE FROM notifications WHERE category = 'tenancy' OR target_type = 'tenancy'",
    "ALTER TABLE notifications FORCE ROW LEVEL SECURITY",
    "DELETE FROM notification_preferences WHERE category = 'tenancy'",
    *_check("notification_preferences", "category", OLD_CATEGORIES),
    *_check("notifications", "target_type", OLD_TARGETS),
    *_check("notifications", "category", OLD_CATEGORIES),
    "ALTER TABLE tenancy_deposits DROP CONSTRAINT tenancy_deposits_carried_fkey",
    "ALTER TABLE tenancy_deposits DROP COLUMN carried_from_tenancy_id",
    "DROP TRIGGER tenancies_archive_guard ON tenancies",
    "DROP FUNCTION tenancies_archive_guard()",
    "ALTER TABLE tenancies NO FORCE ROW LEVEL SECURITY",
    "UPDATE tenancies SET end_reason = 'other' WHERE end_reason = 'renewed'",
    "ALTER TABLE tenancies FORCE ROW LEVEL SECURITY",
    *_end_reason(OLD_REASONS),
    "ALTER TABLE tenancies DROP CONSTRAINT tenancies_archived",
    "ALTER TABLE tenancies DROP COLUMN archived_by",
    "ALTER TABLE tenancies DROP COLUMN archived_at",
    "DROP INDEX tenancies_one_renewal",
    "ALTER TABLE tenancies DROP CONSTRAINT tenancies_renews_other",
    "ALTER TABLE tenancies DROP CONSTRAINT tenancies_renews_fkey",
    "ALTER TABLE tenancies DROP COLUMN renews_tenancy_id",
]


def upgrade() -> None:
    # One statement per call: asyncpg cannot run multiple commands in one execute.
    for stmt in UPGRADE:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in DOWNGRADE:
        op.execute(stmt)
```

If `test_migrations_roundtrip.py` reports that `tenancies_end_reason_check` does not exist, read the real name with `\d tenancies` on the test database and use it in `_end_reason` (Postgres names an inline column check `<table>_<column>_check`).

- [ ] **Step 4: Write the models and settings**

Create `backend/app/move_out/__init__.py` empty.

Create `backend/app/move_out/models.py`:

```python
"""Renewals and move-out (sub-project 9): renewal settings and reminders, notices, move-out
records and deductions from a deposit. Agency-owned, row-level security forced (migration
0023)."""

import uuid
from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    SmallInteger,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.access.models import Base

GIVEN_BY = ("tenant", "landlord", "agency")
DEPOSIT_RESPONSES = ("not_recorded", "agreed", "disputed")
DEDUCTION_CATEGORIES = ("cleaning", "damage", "rent", "missing_items", "other")
MAX_NOTE = 500
MAX_KEYS_NOTE = 200
MAX_METER_READINGS = 500
MAX_ADDRESS = 500
MAX_DESCRIPTION = 200
LEAD_DAYS = (14, 180)
DEFAULT_LEAD_DAYS = 60


class RenewalSettings(Base):
    __tablename__ = "renewal_settings"
    agency_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agencies.id"), primary_key=True
    )
    enabled: Mapped[bool] = mapped_column(Boolean, server_default="true")
    lead_days: Mapped[int] = mapped_column(SmallInteger, server_default="60")
    updated_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class RenewalReminder(Base):
    __tablename__ = "renewal_reminders"
    __table_args__ = (
        ForeignKeyConstraint(["agency_id", "tenancy_id"], ["tenancies.agency_id", "tenancies.id"]),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("agencies.id"))
    tenancy_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    end_date: Mapped[date] = mapped_column(Date)
    recipients: Mapped[int] = mapped_column(SmallInteger)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TenancyNotice(Base):
    __tablename__ = "tenancy_notices"
    __table_args__ = (
        ForeignKeyConstraint(["agency_id", "tenancy_id"], ["tenancies.agency_id", "tenancies.id"]),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("agencies.id"))
    tenancy_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    given_by: Mapped[str] = mapped_column(Text)
    given_on: Mapped[date] = mapped_column(Date)
    last_day: Mapped[date] = mapped_column(Date)
    note: Mapped[str] = mapped_column(Text, server_default="")
    recorded_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    withdrawn_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    withdrawal_reason: Mapped[str] = mapped_column(Text, server_default="")
    purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class MoveOut(Base):
    __tablename__ = "move_outs"
    __table_args__ = (
        ForeignKeyConstraint(["agency_id", "tenancy_id"], ["tenancies.agency_id", "tenancies.id"]),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("agencies.id"))
    tenancy_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), unique=True)
    move_out_on: Mapped[date | None] = mapped_column(Date)
    keys_returned_on: Mapped[date | None] = mapped_column(Date)
    keys_note: Mapped[str] = mapped_column(Text, server_default="")
    meters_read_on: Mapped[date | None] = mapped_column(Date)
    meter_readings: Mapped[str] = mapped_column(Text, server_default="")
    forwarding_address: Mapped[str] = mapped_column(Text, server_default="")
    forwarding_given_on: Mapped[date | None] = mapped_column(Date)
    forwarding_given_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    deposit_response: Mapped[str] = mapped_column(Text, server_default="not_recorded")
    deposit_returned_on: Mapped[date | None] = mapped_column(Date)
    note: Mapped[str] = mapped_column(Text, server_default="")
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    forwarding_blanked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DepositDeduction(Base):
    __tablename__ = "deposit_deductions"
    __table_args__ = (
        ForeignKeyConstraint(["agency_id", "tenancy_id"], ["tenancies.agency_id", "tenancies.id"]),
        ForeignKeyConstraint(
            ["agency_id", "deposit_id"], ["tenancy_deposits.agency_id", "tenancy_deposits.id"]
        ),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("agencies.id"))
    tenancy_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    deposit_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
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

Edit `backend/app/tenancies/models.py`:

Find:

```python
    "created_in_error",
    "other",
)
```

Replace with:

```python
    "created_in_error",
    "other",
    "renewed",  # set only by activating a renewal (spec D3), never offered in the end form
)
```

Find:

```python
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


def last_day() -> ColumnElement[date]:
```

Replace with:

```python
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # Sub-project 9: the tenancy this one renews (D1), and the archive flag (D16).
    renews_tenancy_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    archived_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )


def last_day() -> ColumnElement[date]:
```

Edit `backend/app/rent/models.py`: in `class TenancyDeposit`, after the line `    purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))` that belongs to that class (the class's last column), add:

```python
    # Sub-project 9 (D4): copied from the tenancy this one renews when the renewal started.
    carried_from_tenancy_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
```

(If the `purged_at` line is not unique in the file, insert the two lines after the `TenancyDeposit` class's `purged_at` by hand and say so in the commit message.)

Edit `backend/app/notifications/models.py`:

Find:

```python
CATEGORIES = ("agreements", "messages", "issues", "complaints", "inspections", "rent")
```

Replace with:

```python
CATEGORIES = ("agreements", "messages", "issues", "complaints", "inspections", "rent", "tenancy")
```

Find:

```python
    "rent",  # a tenancy's rent: the target id is the tenancy (spec 6b)
)
```

Replace with:

```python
    "rent",  # a tenancy's rent: the target id is the tenancy (spec 6b)
    "tenancy",  # renewals and move-out: the target id is the tenancy (spec 9, D18)
)
```

Edit `backend/app/models_registry.py`:

Find:

```python
from app.messages import models as messages_models
```

Replace with:

```python
from app.messages import models as messages_models
from app.move_out import models as move_out_models
```

Find:

```python
    "messages_models",
```

Replace with:

```python
    "messages_models",
    "move_out_models",
```

Edit `backend/app/core/config.py`:

Find:

```python
    rent_retention_years: int = Field(6, ge=1, le=50)
```

Replace with:

```python
    rent_retention_years: int = Field(6, ge=1, le=50)
    # Renewals and move-out (spec 9, D13, D16, D19): an ended tenancy is archived this many days
    # after its last day; a forwarding address is blanked this many days after it; move-out
    # notes, notice notes and deposit deduction text are blanked this many years after the end.
    move_out_archive_days: int = Field(180, ge=30, le=3650)
    move_out_forwarding_days: int = Field(365, ge=30, le=3650)
    move_out_retention_years: int = Field(6, ge=1, le=50)
```

- [ ] **Step 5: Run the tests and the gate**

Run: `cd backend && uv run pytest -q tests/integration/test_move_out_schema.py tests/integration/test_reference_data.py tests/integration/test_migrations_roundtrip.py tests/integration/test_models_match_schema.py`
Expected: PASS. Then the backend gate (overview). `test_isolation_matrix.py::test_role_permissions_match_the_spec` still passes: `LETTINGS_PERMISSIONS` holds only the keys it lists, and B-2 adds the new ones.

- [ ] **Step 6: Commit**

```bash
git add backend/migrations/versions/0023_renewals_move_out.py backend/app/move_out backend/app/tenancies/models.py backend/app/rent/models.py backend/app/notifications/models.py backend/app/models_registry.py backend/app/core/config.py backend/tests/factories.py backend/tests/integration/test_reference_data.py backend/tests/integration/test_move_out_schema.py
git commit -m "feat(db): migration 0023 for renewals, notices, move-out, deposit deductions and archive" --trailer "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task B-2: Archive - tenants keep access until archive, manual archive, read-only guards, list filter

Ending a tenancy no longer removes tenant memberships (D12); archiving does. `POST /tenancies/{id}/archive` archives an ended tenancy (D16). Rent writes and deposit writes refuse an archived tenancy. The list filters by `archived`; `TenancyOut` and `TenancyListItem` gain the archive and renewal fields.

**Files:**

- Create: `backend/app/move_out/archive.py`
- Create: `backend/app/move_out/router.py`
- Modify: `backend/app/tenancies/repository.py`
- Modify: `backend/app/tenancies/schemas.py`
- Modify: `backend/app/tenancies/service.py`
- Modify: `backend/app/tenancies/router.py`
- Modify: `backend/app/rent/repository.py`
- Modify: `backend/app/rent/service.py`
- Modify: `backend/app/rent/deposits.py`
- Modify: `backend/app/main.py`
- Modify: `backend/tests/integration/test_tenancies_api.py`
- Modify: `backend/tests/integration/test_scheduled_end.py`
- Modify: `backend/tests/isolation/test_isolation_matrix.py`
- Create: `backend/tests/integration/test_archive_api.py`

**Interfaces:**

- Consumes: B-1 columns; `app.access.service.remove_role_membership`, `audit`; `app.tenancies.service._locked`.
- Produces: `app.move_out.archive.ARCHIVED = "This tenancy is archived and cannot be changed"`, `NOT_ENDED`, `archive(ctx, tenancy_id) -> None`, `archive_row(db, row, *, actor) -> list[str]`; `app.tenancies.repository.TenancyRow.renews_tenancy_id`, `.archived_at`, `mark_archived(db, tenancy_id, actor)`, `has_other_current_tenancy(db, *, user_id, exclude_tenancy_id) -> bool`, `renewal_of(db, tenancy_id) -> tuple[UUID, str] | None`; `TenancyOut.renews_tenancy_id`, `renewal_tenancy_id`, `renewal_state`, `archived_at`, `can_archive`, `can_renew`; `TenancyListItem.archived`; `GET /tenancies?archived=`; `app.rent.repository.TenancyFacts.archived`; `app.move_out.router.router` (included in `create_app`).

- [ ] **Step 1: Write the failing tests**

Edit `backend/tests/integration/test_tenancies_api.py` (memberships now stay until archive, D12):

Find:

```python
    assert await _membership_status(migrator_engine, agency, only, "tenant") == "removed"
    assert await _membership_status(migrator_engine, agency, both, "tenant") == "active"
    end = (await audit_rows(migrator_engine, agency, "tenancy.end"))[-1]
    assert end["metadata"] == {
        "end_reason": "notice_given",
        "removed_tenant_memberships": [str(only)],
    }
```

Replace with:

```python
    # Spec 9, D12: tenants keep their access after the end, until the tenancy is archived.
    assert await _membership_status(migrator_engine, agency, only, "tenant") == "active"
    assert await _membership_status(migrator_engine, agency, both, "tenant") == "active"
    end = (await audit_rows(migrator_engine, agency, "tenancy.end"))[-1]
    assert end["metadata"] == {"end_reason": "notice_given"}
```

Edit `backend/tests/integration/test_scheduled_end.py`:

Find:

```python
    assert await _live(client, w) == DATES[:1]
    agency = w["agency"]
    assert await _membership_status(migrator_engine, agency, w["tenant"], "tenant") == "removed"
```

Replace with:

```python
    assert await _live(client, w) == DATES[:1]
    agency = w["agency"]
    assert await _membership_status(migrator_engine, agency, w["tenant"], "tenant") == "active"
```

Find:

```python
    assert await _membership_status(migrator_engine, agency, w["tenant"], "tenant") == "removed"
    await run_scheduled_ends(app_engine, now=NOW)
    [row] = await audit_rows(migrator_engine, agency, "tenancy.end")
    assert row["metadata"] == {
        "end_reason": "other",
        "removed_tenant_memberships": [str(w["tenant"])],
    }
```

Replace with:

```python
    assert await _membership_status(migrator_engine, agency, w["tenant"], "tenant") == "active"
    await run_scheduled_ends(app_engine, now=NOW)
    [row] = await audit_rows(migrator_engine, agency, "tenancy.end")
    assert row["metadata"] == {"end_reason": "other"}
```

(The test `test_the_job_keeps_the_membership_of_a_tenant_with_another_tenancy` still passes unchanged: the membership stays.)

Create `backend/tests/integration/test_archive_api.py`:

```python
from datetime import date
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.factories import (
    add_tenancy_tenant,
    archive_tenancy,
    audit_rows,
    create_deposit,
    create_property,
    create_rent_account,
    create_tenancy,
)
from tests.fakes import FakeIdentityProvider
from tests.integration.test_conversations_api import _world
from tests.integration.test_tenancies_api import _membership_status
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
START = date(2026, 1, 1)


async def test_the_managing_side_archives_an_ended_tenancy_and_tenants_lose_access(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine, tenancy_status="ended")
    # The other tenant also holds an ended tenancy here, still not archived: kept.
    second = await create_tenancy(
        migrator_engine, w["agency"], await create_property(migrator_engine, w["agency"]),
        status="ended",
    )
    await add_tenancy_tenant(migrator_engine, w["agency"], second, user_id=w["tenant"], is_lead=True)

    before = (await client.get(f"/api/v1/tenancies/{w['tenancy']}", headers=w["staff"])).json()
    assert before["archived_at"] is None and before["can_archive"] is True

    r = await client.post(f"/api/v1/tenancies/{w['tenancy']}/archive", headers=w["staff"])
    assert r.status_code == 200, r.text
    assert r.json()["archived_at"] is not None and r.json()["can_archive"] is False
    assert await _membership_status(migrator_engine, w["agency"], w["tenant"], "tenant") == "active"

    r = await client.post(f"/api/v1/tenancies/{second}/archive", headers=w["staff"])
    assert r.status_code == 200, r.text
    assert await _membership_status(migrator_engine, w["agency"], w["tenant"], "tenant") == "removed"

    rows = await audit_rows(migrator_engine, w["agency"], "tenancy.archive")
    assert [row["metadata"] for row in rows] == [
        {"removed_tenant_memberships": [], "by_job": False},
        {"removed_tenant_memberships": [str(w["tenant"])], "by_job": False},
    ]

    again = await client.post(f"/api/v1/tenancies/{second}/archive", headers=w["staff"])
    assert (again.status_code, again.json()["detail"]) == (
        409,
        "This tenancy is archived and cannot be changed",
    )


async def test_only_an_ended_tenancy_is_archived_and_only_by_the_managing_side(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    r = await client.post(f"/api/v1/tenancies/{w['tenancy']}/archive", headers=w["staff"])
    assert (r.status_code, r.json()["detail"]) == (409, "Only an ended tenancy can be archived")
    for h in (w["tenant_h"], w["landlord_h"]):
        r = await client.post(f"/api/v1/tenancies/{w['tenancy']}/archive", headers=h)
        assert r.status_code == 403
    r = await client.post(f"/api/v1/tenancies/{uuid4()}/archive", headers=w["staff"])
    assert r.status_code == 404


async def test_an_archived_tenancy_refuses_rent_and_deposit_writes(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine, tenancy_status="ended")
    await create_rent_account(
        migrator_engine, w["agency"], w["tenancy"], w["staff_user"], first_due_on=date.today()
    )
    await create_deposit(migrator_engine, w["agency"], w["tenancy"], w["staff_user"])
    await archive_tenancy(migrator_engine, w["agency"], w["tenancy"])
    payment = await client.post(
        f"/api/v1/tenancies/{w['tenancy']}/rent/payments",
        headers=w["staff"],
        json={
            "request_key": str(uuid4()),
            "received_on": date.today().isoformat(),
            "amount_pence": 1000,
            "method": "cash",
            "reference": "",
        },
    )
    deposit = await client.put(
        f"/api/v1/tenancies/{w['tenancy']}/deposit",
        headers=w["staff"],
        json={
            "amount_pence": 100,
            "received_on": date.today().isoformat(),
            "held_by": "landlord",
            "scheme_name": "",
            "reference": "",
            "protected_on": None,
            "information_given_on": None,
            "note": "",
        },
    )
    for r in (payment, deposit):
        assert (r.status_code, r.json()["detail"]) == (
            409,
            "This tenancy is archived and cannot be changed",
        )
    # Reading still works.
    assert (await client.get(f"/api/v1/tenancies/{w['tenancy']}/rent", headers=w["staff"])).status_code == 200


async def test_the_list_filters_archived_tenancies(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine, tenancy_status="ended")
    await archive_tenancy(migrator_engine, w["agency"], w["tenancy"])

    async def ids(**query: Any) -> set[str]:
        r = await client.get("/api/v1/tenancies", headers=w["staff"], params=query)
        assert r.status_code == 200, r.text
        return {i["id"] for i in r.json()["items"]}

    assert str(w["tenancy"]) in await ids(archived="true")
    assert str(w["tenancy"]) not in await ids(archived="false")
    assert {str(w["tenancy"]), str(w["other_tenancy"])} <= await ids()
    item = next(
        i
        for i in (await client.get("/api/v1/tenancies", headers=w["staff"])).json()["items"]
        if i["id"] == str(w["tenancy"])
    )
    assert item["archived"] is True
```

The payment body above must match `PaymentIn` as built in 6a; if a field name differs, use the built names (read `backend/app/rent/schemas.py`), keeping the assertion.

Add to `backend/tests/isolation/test_isolation_matrix.py`, in `RECORD_ENDPOINTS` directly after the row `("PATCH", "/api/v1/tenancies/{tenancy}", {"rent_pence": 120000}, "tenancies.manage"),`:

```python
    ("POST", "/api/v1/tenancies/{tenancy}/archive", None, "move_out.manage"),
```

and in `EXPECTED_LETTINGS_PERMISSIONS` add `"move_out.view"` and `"move_out.manage"` to `agency_admin`, `agency_staff` and `owner_landlord`, `"move_out.view"` to `landlord`, and `"move_out.view"` and `"move_out.give_address"` to `tenant` (as test_reference_data in B-1).

- [ ] **Step 2: Run them and see them fail**

Run: `cd backend && uv run pytest -q tests/integration/test_archive_api.py tests/integration/test_tenancies_api.py tests/integration/test_scheduled_end.py`
Expected: FAIL (no archive route, memberships still removed, no `archived` filter).

- [ ] **Step 3: Repository and schemas**

Edit `backend/app/tenancies/repository.py`:

Find:

```python
    created_at: datetime
    cancelled_at: datetime | None


_TENANCY_COLUMNS = (
```

Replace with:

```python
    created_at: datetime
    cancelled_at: datetime | None
    renews_tenancy_id: UUID | None
    archived_at: datetime | None


_TENANCY_COLUMNS = (
```

Find:

```python
    Tenancy.created_at,
    Tenancy.cancelled_at,
)
```

Replace with:

```python
    Tenancy.created_at,
    Tenancy.cancelled_at,
    Tenancy.renews_tenancy_id,
    Tenancy.archived_at,
)
```

Find:

```python
    lead_tenant_name: str | None
    created_at: datetime
    ended_on: date | None
```

Replace with:

```python
    lead_tenant_name: str | None
    created_at: datetime
    ended_on: date | None
    archived: bool
```

Find:

```python
            Tenancy.created_at,
            Tenancy.ended_on,
        )
        .join(Property, Property.id == Tenancy.property_id)
```

Replace with:

```python
            Tenancy.created_at,
            Tenancy.ended_on,
            Tenancy.archived_at.is_not(None),
        )
        .join(Property, Property.id == Tenancy.property_id)
```

Find:

```python
    status: str | None,
    limit: int,
    after: tuple[datetime, UUID] | None,
) -> list[TenancyListRow]:
```

Replace with:

```python
    status: str | None,
    limit: int,
    after: tuple[datetime, UUID] | None,
    archived: bool | None = None,
) -> list[TenancyListRow]:
```

Find:

```python
    if status is not None:
        stmt = stmt.where(Tenancy.status == status)
    if after:
```

Replace with:

```python
    if status is not None:
        stmt = stmt.where(Tenancy.status == status)
    if archived is not None:
        stmt = stmt.where(
            Tenancy.archived_at.is_not(None) if archived else Tenancy.archived_at.is_(None)
        )
    if after:
```

Find:

```python
async def has_other_active_tenancy(
```

Replace with:

```python
async def mark_archived(db: AsyncSession, tenancy_id: UUID, actor: UUID | None) -> None:
    await update_tenancy(db, tenancy_id, {"archived_at": func.now(), "archived_by": actor})


async def has_other_current_tenancy(
    db: AsyncSession, *, user_id: UUID, exclude_tenancy_id: UUID
) -> bool:
    """Another tenancy of the person that keeps their access (spec 9, D12): active, or ended
    and not archived."""
    stmt = select(
        exists().where(
            TenancyTenant.user_id == user_id,
            TenancyTenant.tenancy_id == Tenancy.id,
            Tenancy.id != exclude_tenancy_id,
            or_(
                Tenancy.status == "active",
                and_(Tenancy.status == "ended", Tenancy.archived_at.is_(None)),
            ),
        )
    )
    return bool((await db.execute(stmt)).scalar_one())


async def renewal_of(db: AsyncSession, tenancy_id: UUID) -> tuple[UUID, str] | None:
    """The tenancy renewing this one (not cancelled) and its status, if any."""
    row = (
        await db.execute(
            select(Tenancy.id, Tenancy.status).where(
                Tenancy.renews_tenancy_id == tenancy_id, Tenancy.status != "cancelled"
            )
        )
    ).one_or_none()
    return (row[0], row[1]) if row else None


async def has_other_active_tenancy(
```

Make sure `and_` and `or_` are imported from `sqlalchemy` at the top of the file (add `and_` to the existing `from sqlalchemy import ...` line if it is missing).

Edit `backend/app/tenancies/schemas.py`:

Find:

```python
EndReason = Literal[
    "notice_given", "fixed_term_ended", "surrender", "eviction", "created_in_error", "other"
]
```

Replace with:

```python
EndReason = Literal[
    "notice_given", "fixed_term_ended", "surrender", "eviction", "created_in_error", "other"
]
# Answers also show `renewed`, set only by activating a renewal (spec 9, D3).
EndReasonOut = Literal[
    "notice_given",
    "fixed_term_ended",
    "surrender",
    "eviction",
    "created_in_error",
    "other",
    "renewed",
]
# Spec 9, D8: what is happening at the end of the term, read from the records.
RenewalState = Literal[
    "not_fixed_term", "none", "continuing", "in_progress", "ending", "renewed", "ended"
]
```

Find:

```python
    ended_on: date | None
    end_reason: EndReason | None
    tenants: list[TenancyTenantOut]
```

Replace with:

```python
    ended_on: date | None
    end_reason: EndReasonOut | None
    tenants: list[TenancyTenantOut]
```

Find:

```python
    # A draft only: deleting it cancels it instead (it keeps its agreement history or a
    # completed agreement), so the screen says "Cancel draft". False for every other status.
    delete_cancels: bool
```

Replace with:

```python
    # A draft only: deleting it cancels it instead (it keeps its agreement history or a
    # completed agreement), so the screen says "Cancel draft". False for every other status.
    delete_cancels: bool
    # Sub-project 9: the tenancy this one renews, the one renewing it (not cancelled), the
    # renewal state (D8), the archive flag (D16) and what the caller may do.
    renews_tenancy_id: UUID | None
    renewal_tenancy_id: UUID | None
    renewal_state: RenewalState
    archived_at: datetime | None
    can_archive: bool
    can_renew: bool
```

Find:

```python
    lead_tenant_name: str | None
    agreement_status: AgreementStatus | None
    ended_on: date | None
```

Replace with:

```python
    lead_tenant_name: str | None
    agreement_status: AgreementStatus | None
    ended_on: date | None
    archived: bool
```

- [ ] **Step 4: Service, archive module and routes**

Edit `backend/app/tenancies/service.py` (D12: no membership removal at the end):

Find:

```python
    await repo.mark_ended(db, row.id, ended_on, end_reason)
    await _apply_last_day(db, row, ended_on, actor)
    removed: list[str] = []
    for t in await repo.list_tenants(db, row.id):
        if t.user_id is None:  # pragma: no cover - activation links every invite row
            continue
        if await repo.has_other_active_tenancy(db, user_id=t.user_id, exclude_tenancy_id=row.id):
            continue
        if await remove_role_membership(
            db, agency_id=row.agency_id, user_id=t.user_id, role_key="tenant"
        ):
            removed.append(str(t.user_id))
    await audit(
        db,
        agency_id=row.agency_id,
        actor_user_id=actor,
        action="tenancy.end",
        outcome="allowed",
        target_type=KIND,
        target_id=str(row.id),
        metadata={"end_reason": end_reason, "removed_tenant_memberships": removed},
    )
```

Replace with:

```python
    await repo.mark_ended(db, row.id, ended_on, end_reason)
    await _apply_last_day(db, row, ended_on, actor)
    # Spec 9, D12: tenants keep their access until the tenancy is archived
    # (app.move_out.archive removes the memberships then).
    await audit(
        db,
        agency_id=row.agency_id,
        actor_user_id=actor,
        action="tenancy.end",
        outcome="allowed",
        target_type=KIND,
        target_id=str(row.id),
        metadata={"end_reason": end_reason},
    )
```

Change the import line `from app.access.service import audit, grant_membership, invite_member, remove_role_membership` to `from app.access.service import audit, grant_membership, invite_member` (ruff reports it unused otherwise).

Add the archived refusal to `update_tenancy`, `set_tenants`, `end` and `cancel_end`. Find:

```python
async def _locked(ctx: Ctx, tenancy_id: UUID) -> repo.TenancyRow:
    """Resolver check, then lock the property and the tenancy (always in that order)."""
```

Replace with:

```python
ARCHIVED = "This tenancy is archived and cannot be changed"


def refuse_archived(row: repo.TenancyRow) -> None:
    """Spec 9, D16: an archived tenancy is read-only."""
    if row.archived_at is not None:
        raise Conflict(ARCHIVED)


async def _locked(ctx: Ctx, tenancy_id: UUID) -> repo.TenancyRow:
    """Resolver check, then lock the property and the tenancy (always in that order)."""
```

(`update_tenancy`, `set_tenants` and `end` already refuse ended tenancies, and an archived tenancy is always ended, so no further change there.)

Add the renewal and archive fields to `get_tenancy_detail`. Find:

```python
        cancelled_at=row.cancelled_at,
        delete_cancels=row.status == "draft"
        and await _delete_cancels(ctx, tenancy_id, agreement.status if agreement else None),
    )
```

Replace with:

```python
        cancelled_at=row.cancelled_at,
        delete_cancels=row.status == "draft"
        and await _delete_cancels(ctx, tenancy_id, agreement.status if agreement else None),
        **await _renewal_fields(ctx, row),
    )


def renewal_state(
    row: repo.TenancyRow, renewal: tuple[UUID, str] | None, today: date
) -> str:
    """Spec 9, D8: read from the records, never stored."""
    if row.end_reason == "renewed":
        return "renewed"
    if row.status == "ended":
        return "ended"
    if renewal is not None:
        return "in_progress" if renewal[1] == "draft" else "renewed"
    if row.ended_on is not None:
        return "ending"
    if row.end_date is None:
        return "not_fixed_term"
    return "continuing" if row.end_date < today else "none"


async def _renewal_fields(ctx: Ctx, row: repo.TenancyRow) -> dict[str, object]:
    renewal = await repo.renewal_of(ctx.db, row.id)
    return {
        "renews_tenancy_id": row.renews_tenancy_id,
        "renewal_tenancy_id": renewal[0] if renewal else None,
        "renewal_state": renewal_state(row, renewal, london_today()),
        "archived_at": row.archived_at,
        "can_archive": ctx.has("move_out.manage")
        and row.status == "ended"
        and row.archived_at is None,
        "can_renew": ctx.has("tenancies.manage")
        and row.status == "active"
        and row.archived_at is None
        and renewal is None
        and row.end_reason != "renewed",
    }
```

Add the list filter. Find:

```python
    status: str | None,
    limit: int,
    cursor: str | None,
) -> Page[TenancyListItem]:
    rows = await repo.list_tenancies(
        ctx.db,
        visible=visible_ids(ctx, KIND),
        property_id=property_id,
        status=status,
        limit=limit + 1,
        after=_cursor(cursor),
    )
```

Replace with:

```python
    status: str | None,
    limit: int,
    cursor: str | None,
    archived: bool | None = None,
) -> Page[TenancyListItem]:
    rows = await repo.list_tenancies(
        ctx.db,
        visible=visible_ids(ctx, KIND),
        property_id=property_id,
        status=status,
        limit=limit + 1,
        after=_cursor(cursor),
        archived=archived,
    )
```

Find:

```python
            agreement_status=agreement_statuses.get(r.id),
            ended_on=r.ended_on,
        )
        for r in rows
```

Replace with:

```python
            agreement_status=agreement_statuses.get(r.id),
            ended_on=r.ended_on,
            archived=r.archived,
        )
        for r in rows
```

Edit `backend/app/tenancies/router.py`:

Find:

```python
    status: TenancyStatus | None = None,
    limit: int = DEFAULT_LIMIT,
    cursor: str | None = None,
    ctx: Ctx = Depends(require("tenancies.view")),
) -> Page[TenancyListItem]:
    return await service.list_tenancies(
        ctx, property_id=property_id, status=status, limit=clamp_limit(limit), cursor=cursor
    )
```

Replace with:

```python
    status: TenancyStatus | None = None,
    archived: bool | None = None,
    limit: int = DEFAULT_LIMIT,
    cursor: str | None = None,
    ctx: Ctx = Depends(require("tenancies.view")),
) -> Page[TenancyListItem]:
    return await service.list_tenancies(
        ctx,
        property_id=property_id,
        status=status,
        limit=clamp_limit(limit),
        cursor=cursor,
        archived=archived,
    )
```

Create `backend/app/move_out/archive.py`:

```python
"""Archive (spec 9, D12 and D16): an ended tenancy becomes read-only history. By the managing
side at any time after the end, or by the daily job `move_out_archive_days` after the last day.
Never undone. Archiving removes the `tenant` membership of each tenant who has no other active,
or ended and not archived, tenancy in the workspace. Retention is not changed."""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.access.service import audit, remove_role_membership
from app.auth.deps import Ctx
from app.core.errors import Conflict
from app.tenancies import repository as repo
from app.tenancies.service import ARCHIVED, _locked

NOT_ENDED = "Only an ended tenancy can be archived"


async def archive_row(db: AsyncSession, row: repo.TenancyRow, *, actor: UUID | None) -> list[str]:
    """Archive a locked, ended tenancy; returns the user ids whose membership was removed."""
    await repo.mark_archived(db, row.id, actor)
    removed: list[str] = []
    for t in await repo.list_tenants(db, row.id):
        if t.user_id is None:  # pragma: no cover - activation links every invite row
            continue
        if await repo.has_other_current_tenancy(db, user_id=t.user_id, exclude_tenancy_id=row.id):
            continue
        if await remove_role_membership(
            db, agency_id=row.agency_id, user_id=t.user_id, role_key="tenant"
        ):
            removed.append(str(t.user_id))
    await audit(
        db,
        agency_id=row.agency_id,
        actor_user_id=actor,
        action="tenancy.archive",
        outcome="allowed",
        target_type="tenancy",
        target_id=str(row.id),
        metadata={"removed_tenant_memberships": removed, "by_job": actor is None},
    )
    return removed


async def archive(ctx: Ctx, tenancy_id: UUID) -> None:
    row = await _locked(ctx, tenancy_id)
    if row.archived_at is not None:
        raise Conflict(ARCHIVED)
    if row.status != "ended":
        raise Conflict(NOT_ENDED)
    await archive_row(ctx.db, row, actor=ctx.user_id)
```

Create `backend/app/move_out/router.py`:

```python
"""Routes of sub-project 9 (spec section 5). Later tasks add to this router."""

from uuid import UUID

from fastapi import APIRouter, Depends

from app.auth.deps import Ctx, require
from app.core.ratelimit import rate_limit
from app.move_out import archive
from app.tenancies import service as tenancies
from app.tenancies.schemas import TenancyOut

router = APIRouter(prefix="/api/v1", tags=["move-out"])
_view = require("move_out.view")
_manage = require("move_out.manage")
WRITE_LIMIT = [Depends(rate_limit("move-out-write", "rate_limit_auth_per_minute"))]


@router.post(
    "/tenancies/{tenancy_id}/archive", response_model=TenancyOut, dependencies=WRITE_LIMIT
)
async def archive_tenancy(tenancy_id: UUID, ctx: Ctx = Depends(_manage)) -> TenancyOut:
    await archive.archive(ctx, tenancy_id)
    out = await tenancies.get_tenancy_detail(ctx, tenancy_id)
    await ctx.db.commit()
    return out
```

Edit `backend/app/main.py`: import `from app.move_out.router import router as move_out_router` beside the other router imports, and add `app.include_router(move_out_router)` directly after `app.include_router(rent_router)`.

- [ ] **Step 5: Rent and deposits refuse an archived tenancy**

Edit `backend/app/rent/repository.py`:

Find:

```python
    ended_on: date | None
    rent_pence: int
    rent_frequency: str


async def tenancy_facts(
```

Replace with:

```python
    ended_on: date | None
    rent_pence: int
    rent_frequency: str
    archived: bool  # spec 9, D16: read-only


async def tenancy_facts(
```

Find:

```python
        Tenancy.rent_pence,
        Tenancy.rent_frequency,
    ).where(Tenancy.id == tenancy_id)
```

Replace with:

```python
        Tenancy.rent_pence,
        Tenancy.rent_frequency,
        Tenancy.archived_at.is_not(None),
    ).where(Tenancy.id == tenancy_id)
```

Edit `backend/app/rent/service.py`:

Find:

```python
    account = await repo.get_account(ctx.db, tenancy_id, for_update=True)
    return _Locked(tenancy, account)
```

Replace with:

```python
    if tenancy.archived:
        raise Conflict(ARCHIVED)  # spec 9, D16
    account = await repo.get_account(ctx.db, tenancy_id, for_update=True)
    return _Locked(tenancy, account)
```

Find:

```python
SETUP_CHANGED = "Tracking setup changed"
```

Replace with:

```python
SETUP_CHANGED = "Tracking setup changed"
ARCHIVED = "This tenancy is archived and cannot be changed"
```

Edit `backend/app/rent/deposits.py`:

Find:

```python
    tenancy = await repo.tenancy_facts(ctx.db, tenancy_id, lock="update")
    if tenancy is None:  # pragma: no cover - tenancies are never deleted once active
        raise NotFound(f"{TENANCY} not found")
    return Locked(tenancy, await get_row(ctx.db, tenancy_id, for_update=True))
```

Replace with:

```python
    tenancy = await repo.tenancy_facts(ctx.db, tenancy_id, lock="update")
    if tenancy is None:  # pragma: no cover - tenancies are never deleted once active
        raise NotFound(f"{TENANCY} not found")
    if tenancy.archived:
        raise Conflict(ARCHIVED)  # spec 9, D16
    return Locked(tenancy, await get_row(ctx.db, tenancy_id, for_update=True))
```

Find:

```python
    deposit = writable(await get_row(ctx.db, tenancy_id))
    staging = evidence.Staging(
```

Replace with:

```python
    if tenancy.archived:
        raise Conflict(ARCHIVED)  # spec 9, D16
    deposit = writable(await get_row(ctx.db, tenancy_id))
    staging = evidence.Staging(
```

Add `ARCHIVED,` to the `from app.rent.service import (...)` list in `deposits.py`. In `deposits.get`, change `editable = manage and row is not None and row.purged_at is None` to `editable = manage and row is not None and row.purged_at is None and not tenancy.archived` and `can_record=manage and recordable and row is None,` to `can_record=manage and recordable and row is None and not tenancy.archived,`. The reminder pause (`app/rent/reminder_settings.set_pause`) goes through `service._lock`; check it does by reading the function, and if it locks on its own, add the same `if tenancy.archived` refusal there.

- [ ] **Step 6: Run the tests and the gate**

Run: `cd backend && uv run pytest -q tests/integration/test_archive_api.py tests/integration/test_tenancies_api.py tests/integration/test_scheduled_end.py tests/integration/test_rent_api.py tests/integration/test_rent_deposits_api.py tests/isolation/test_isolation_matrix.py`
Expected: PASS. Then the backend gate.

- [ ] **Step 7: Commit**

```bash
git add backend/app/move_out backend/app/tenancies backend/app/rent backend/app/main.py backend/tests
git commit -m "feat(api): archive ended tenancies; tenants keep access until archive" --trailer "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task B-3: Renewals - start a renewal, activation ends the old tenancy and carries the deposit

`POST /tenancies/{id}/renewal` creates a linked draft (D2). Activating that draft ends the old tenancy the day before the new start with reason `renewed` (D3) and carries the deposit record over (D4).

**Files:**

- Create: `backend/app/move_out/renewals.py`
- Modify: `backend/app/move_out/schemas.py` (create)
- Modify: `backend/app/move_out/router.py`
- Modify: `backend/app/tenancies/repository.py`
- Modify: `backend/app/tenancies/service.py`
- Modify: `backend/tests/isolation/test_isolation_matrix.py`
- Create: `backend/tests/integration/test_renewals_api.py`

**Interfaces:**

- Consumes: `app.tenancies.service.create_draft_tenancy`, `finish`, `_apply_last_day`, `_locked`, `refuse_archived`, `TenantSpec`; `app.rent.deposits.get_row`; `app.rent.models.TenancyDeposit`.
- Produces: `app.move_out.schemas.RenewalIn` (`start_date`, `end_date`, `rent_pence`, `rent_frequency`); `app.move_out.renewals.start(ctx, tenancy_id, body) -> UUID`, `previous_for_activation(ctx, row) -> TenancyRow | None`, `end_previous(ctx, new, old) -> None`, `carry_deposit(ctx, old_id, new_id) -> bool`; `app.tenancies.service.end_for_renewal(db, old, last, actor)`; `repo.active_overlap_exists(..., renewed_id=None)`; `repo.insert_tenancy` accepts `renews_tenancy_id` in `values`.

- [ ] **Step 1: Write the failing tests**

Create `backend/tests/integration/test_renewals_api.py`:

```python
from datetime import date, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.viewings.rules import london_today
from tests.factories import (
    audit_rows,
    complete_agreement,
    create_deposit,
    create_rent_account,
)
from tests.fakes import FakeIdentityProvider
from tests.integration.test_conversations_api import _world
from tests.integration.test_tenancies_api import _membership_status
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
TODAY = london_today()


async def _fixed_term(engine: AsyncEngine, w: dict[str, Any], start: date, end: date) -> None:
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(w["agency"])})
        await conn.execute(
            text("UPDATE tenancies SET start_date = :s, end_date = :e WHERE id = :t"),
            {"s": start, "e": end, "t": w["tenancy"]},
        )


async def _start(client: AsyncClient, w: dict[str, Any], start: date, **changes: Any) -> Any:
    body = {
        "start_date": start.isoformat(),
        "end_date": (start + timedelta(days=364)).isoformat(),
        "rent_pence": 195000,
        "rent_frequency": "monthly",
    } | changes
    return await client.post(f"/api/v1/tenancies/{w['tenancy']}/renewal", headers=w["staff"], json=body)


async def test_a_renewal_is_a_linked_draft_with_the_same_tenants(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    end = TODAY + timedelta(days=40)
    await _fixed_term(migrator_engine, w, TODAY - timedelta(days=325), end)
    before = (await client.get(f"/api/v1/tenancies/{w['tenancy']}", headers=w["staff"])).json()
    assert before["renewal_state"] == "none" and before["can_renew"] is True

    r = await _start(client, w, end + timedelta(days=1))
    assert r.status_code == 201, r.text
    draft = r.json()
    assert draft["status"] == "draft" and draft["renews_tenancy_id"] == str(w["tenancy"])
    assert [t["user_id"] for t in draft["tenants"]] == [str(w["tenant"])]
    assert draft["rent_pence"] == 195000 and draft["agreement_status"] is not None

    old = (await client.get(f"/api/v1/tenancies/{w['tenancy']}", headers=w["staff"])).json()
    assert old["renewal_state"] == "in_progress" and old["renewal_tenancy_id"] == draft["id"]
    assert old["can_renew"] is False

    twice = await _start(client, w, end + timedelta(days=1))
    assert (twice.status_code, twice.json()["detail"]) == (409, "This tenancy already has a renewal")
    early = await client.post(
        f"/api/v1/tenancies/{w['other_tenancy']}/renewal",
        headers=w["staff"],
        json={"start_date": "2000-01-01", "end_date": None, "rent_pence": 1, "rent_frequency": "monthly"},
    )
    assert (early.status_code, early.json()["detail"]) == (
        400,
        "The renewal must start after the current tenancy started",
    )
    for h in (w["tenant_h"], w["landlord_h"]):
        assert (await _start(client, w | {"staff": h}, end)).status_code == 403
    [row] = await audit_rows(migrator_engine, w["agency"], "tenancy.renewal_start")
    assert row["metadata"] == {"renewal_id": draft["id"]}


async def test_activating_the_renewal_ends_the_old_tenancy_and_carries_the_deposit(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    end = TODAY + timedelta(days=10)
    await _fixed_term(migrator_engine, w, TODAY - timedelta(days=355), end)
    await create_rent_account(
        migrator_engine, w["agency"], w["tenancy"], w["staff_user"], first_due_on=TODAY - timedelta(days=355)
    )
    await create_deposit(
        migrator_engine, w["agency"], w["tenancy"], w["staff_user"],
        received_on=TODAY - timedelta(days=355), note="Held with the scheme",
    )
    draft = (await _start(client, w, end + timedelta(days=1))).json()
    await complete_agreement(migrator_engine, w["agency"], UUID(draft["id"]))

    r = await client.post(f"/api/v1/tenancies/{draft['id']}/activate", headers=w["staff"])
    assert r.status_code == 200, r.text
    old = (await client.get(f"/api/v1/tenancies/{w['tenancy']}", headers=w["staff"])).json()
    # The last day is in the future: scheduled, still active (spec 9, D3).
    assert (old["status"], old["ended_on"], old["end_reason"]) == ("active", end.isoformat(), "renewed")
    assert old["renewal_state"] == "renewed"
    assert await _membership_status(migrator_engine, w["agency"], w["tenant"], "tenant") == "active"

    carried = (await client.get(f"/api/v1/tenancies/{draft['id']}/deposit", headers=w["staff"])).json()
    assert carried["recorded"] is True and carried["note"] == "Held with the scheme"
    rows = await audit_rows(migrator_engine, w["agency"], "tenancy.renewed")
    assert rows[-1]["metadata"] == {
        "renewed_tenancy_id": str(w["tenancy"]),
        "renewal_id": draft["id"],
        "deposit_carried": True,
    }


async def test_a_renewal_starting_today_ends_the_old_tenancy_now(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    await _fixed_term(migrator_engine, w, TODAY - timedelta(days=400), TODAY - timedelta(days=30))
    draft = (await _start(client, w, TODAY)).json()
    await complete_agreement(migrator_engine, w["agency"], UUID(draft["id"]))
    r = await client.post(f"/api/v1/tenancies/{draft['id']}/activate", headers=w["staff"])
    assert r.status_code == 200, r.text
    old = (await client.get(f"/api/v1/tenancies/{w['tenancy']}", headers=w["staff"])).json()
    assert (old["status"], old["ended_on"], old["end_reason"]) == (
        "ended",
        (TODAY - timedelta(days=1)).isoformat(),
        "renewed",
    )
```

`complete_agreement` is the existing factory from the agreements tests; if its signature differs, use the built one.

Add to `RECORD_ENDPOINTS` in `backend/tests/isolation/test_isolation_matrix.py`, after the archive row added in B-2:

```python
    (
        "POST",
        "/api/v1/tenancies/{tenancy}/renewal",
        {"start_date": "2030-01-01", "end_date": None, "rent_pence": 100000, "rent_frequency": "monthly"},
        "tenancies.manage",
    ),
```

- [ ] **Step 2: Run them and see them fail**

Run: `cd backend && uv run pytest -q tests/integration/test_renewals_api.py`
Expected: FAIL (404, no renewal route).

- [ ] **Step 3: Write the code**

Create `backend/app/move_out/schemas.py`:

```python
"""Request and answer bodies of sub-project 9 (spec section 5). Later tasks add to this file."""

from datetime import date

from pydantic import BaseModel, Field

from app.properties.schemas import RentFrequency
from app.tenancies.schemas import MAX_RENT_PENCE


class RenewalIn(BaseModel):
    """The terms of the renewal draft (spec D2); tenants and notice period are copied."""

    start_date: date
    end_date: date | None = None
    rent_pence: int = Field(gt=0, le=MAX_RENT_PENCE)
    rent_frequency: RentFrequency
```

Create `backend/app/move_out/renewals.py`:

```python
"""Renewals (spec 9, D1 to D4). A renewal is a new draft tenancy linked to the one it renews;
it follows the existing agreement and activation rules. Activating it ends the old tenancy the
day before the new start with the reason `renewed` (scheduled when that day is after today),
and copies the old deposit record when the new tenancy has none."""

from datetime import timedelta
from uuid import UUID

from sqlalchemy import insert

from app.access.resources import require_resource
from app.access.service import audit
from app.auth.deps import Ctx
from app.core.errors import BadRequest, Conflict, NotFound
from app.move_out.schemas import RenewalIn
from app.rent.deposits import get_row as deposit_row
from app.rent.models import TenancyDeposit
from app.tenancies import repository as repo
from app.tenancies import service as tenancies
from app.tenancies.service import ARCHIVED, TenantSpec

NOT_ACTIVE = "Only an active tenancy can be renewed"
ALREADY = "This tenancy already has a renewal"
TOO_EARLY = "The renewal must start after the current tenancy started"
KIND = "tenancy"


async def _audit(ctx: Ctx, action: str, tenancy_id: UUID, **metadata: object) -> None:
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action=action,
        outcome="allowed",
        target_type=KIND,
        target_id=str(tenancy_id),
        metadata=dict(metadata),
    )


async def start(ctx: Ctx, tenancy_id: UUID, body: RenewalIn) -> UUID:
    """Create the renewal draft (D2); the caller commits."""
    old = await tenancies._locked(ctx, tenancy_id)
    if old.archived_at is not None:
        raise Conflict(ARCHIVED)
    if old.status != "active" or old.end_reason == "renewed":
        raise Conflict(NOT_ACTIVE)
    if await repo.renewal_of(ctx.db, tenancy_id) is not None:
        raise Conflict(ALREADY)
    if body.start_date <= old.start_date:
        raise BadRequest(TOO_EARLY)
    tenants = [
        TenantSpec(t.user_id, None, None, t.is_lead)
        for t in await repo.list_tenants(ctx.db, tenancy_id)
        if t.user_id is not None and not t.erased
    ]
    if tenants and not any(t.is_lead for t in tenants):
        tenants[0] = TenantSpec(tenants[0].user_id, None, None, True)
    new_id = await tenancies.create_draft_tenancy(
        ctx,
        property_id=old.property_id,
        start_date=body.start_date,
        end_date=body.end_date,
        rent_pence=body.rent_pence,
        rent_frequency=body.rent_frequency,
        notice_period_days=old.notice_period_days,
        tenants=tenants,
        renews_tenancy_id=tenancy_id,
    )
    await _audit(ctx, "tenancy.renewal_start", tenancy_id, renewal_id=str(new_id))
    return new_id


async def previous_for_activation(ctx: Ctx, new: repo.TenancyRow) -> repo.TenancyRow | None:
    """Before any invite is sent: lock and check the tenancy a draft renews (None when it
    renews nothing or the old one already ended). Lock order: property and the new tenancy
    (held by `activate`), then the old one."""
    if new.renews_tenancy_id is None:
        return None
    old = await repo.get_tenancy(ctx.db, new.renews_tenancy_id, for_update=True)
    if old is None:  # pragma: no cover - tenancies with a renewal are never deleted
        raise NotFound("tenancy not found")
    if old.archived_at is not None or old.status != "active":
        return None
    if new.start_date <= old.start_date:
        raise Conflict(TOO_EARLY)
    return old


async def end_previous(ctx: Ctx, new: repo.TenancyRow, old: repo.TenancyRow) -> None:
    """D3: the old tenancy's last day becomes the day before the new start, unless it already
    ends earlier."""
    last = new.start_date - timedelta(days=1)
    if old.ended_on is not None and old.ended_on <= last:
        return
    await tenancies.end_for_renewal(ctx.db, old, last, ctx.user_id)


async def carry_deposit(ctx: Ctx, old_id: UUID, new_id: UUID) -> bool:
    """D4: copy the old deposit record (not its files) once the new tenancy is active."""
    old = await deposit_row(ctx.db, old_id, for_update=True)
    if old is None or old.purged_at is not None:
        return False
    if await deposit_row(ctx.db, new_id) is not None:
        return False
    await ctx.db.execute(
        insert(TenancyDeposit).values(
            agency_id=ctx.agency_id,
            tenancy_id=new_id,
            amount_pence=old.amount_pence,
            received_on=old.received_on,
            held_by=old.held_by,
            scheme_name=old.scheme_name,
            reference=old.reference,
            protected_on=old.protected_on,
            information_given_on=old.information_given_on,
            note=old.note,
            created_by=ctx.user_id,
            updated_by=ctx.user_id,
            carried_from_tenancy_id=old_id,
        )
    )
    return True


async def after_activation(ctx: Ctx, new_id: UUID, old_id: UUID) -> None:
    carried = await carry_deposit(ctx, old_id, new_id)
    await _audit(
        ctx,
        "tenancy.renewed",
        old_id,
        renewed_tenancy_id=str(old_id),
        renewal_id=str(new_id),
        deposit_carried=carried,
    )


async def check_visible(ctx: Ctx, tenancy_id: UUID) -> None:
    await require_resource(ctx, KIND, tenancy_id)
```

(`check_visible` is unused by B-3 itself; remove it if ruff or mypy object, it is not part of any interface.)

Edit `backend/app/tenancies/service.py`:

Find:

```python
    tenants: list[TenantSpec],
    application_id: UUID | None = None,
) -> UUID:
    """Create a draft tenancy with its tenants. Locks the property row; refuses archived ones."""
```

Replace with:

```python
    tenants: list[TenantSpec],
    application_id: UUID | None = None,
    renews_tenancy_id: UUID | None = None,
) -> UUID:
    """Create a draft tenancy with its tenants. Locks the property row; refuses archived ones.
    `renews_tenancy_id` links a renewal (spec 9, D1)."""
```

Find:

```python
            "rent_frequency": rent_frequency,
            "notice_period_days": notice_period_days,
        },
    )
    await _insert_tenants(ctx, tenancy_id, tenants)
```

Replace with:

```python
            "rent_frequency": rent_frequency,
            "notice_period_days": notice_period_days,
            "renews_tenancy_id": renews_tenancy_id,
        },
    )
    await _insert_tenants(ctx, tenancy_id, tenants)
```

In `activate`, find:

```python
    if await repo.active_overlap_exists(
        ctx.db,
        property_id=row.property_id,
        start=row.start_date,
        end=row.end_date,
        exclude_id=tenancy_id,
    ):
        raise Conflict(OVERLAP_MESSAGE)
```

Replace with:

```python
    # Spec 9, D3: the tenancy this one renews ends the day before it starts (below, after the
    # invites), so it is left out of this pre-check; the database constraint still holds.
    previous = await renewals.previous_for_activation(ctx, row)
    if await repo.active_overlap_exists(
        ctx.db,
        property_id=row.property_id,
        start=row.start_date,
        end=row.end_date,
        exclude_id=tenancy_id,
        renewed_id=previous.id if previous else None,
    ):
        raise Conflict(OVERLAP_MESSAGE)
```

Find:

```python
    try:
        async with ctx.db.begin_nested():
            await repo.mark_active(ctx.db, tenancy_id, ctx.user_id)
```

Replace with:

```python
    if previous is not None:
        await renewals.end_previous(ctx, row, previous)
    try:
        async with ctx.db.begin_nested():
            await repo.mark_active(ctx.db, tenancy_id, ctx.user_id)
```

Find:

```python
    await _audit(
        ctx,
        "tenancy.activate",
        tenancy_id,
```

Replace with:

```python
    if row.renews_tenancy_id is not None:
        await renewals.after_activation(ctx, tenancy_id, row.renews_tenancy_id)
    await _audit(
        ctx,
        "tenancy.activate",
        tenancy_id,
```

Import the module lazily to avoid a cycle (`app.move_out.renewals` imports this module): at the top of `activate` add `from app.move_out import renewals  # noqa: PLC0415 - import cycle` as its first line (after the docstring).

Add after `finish`:

Find:

```python
async def _runs_into_another(ctx: Ctx, row: repo.TenancyRow, last: date | None) -> bool:
```

Replace with:

```python
async def end_for_renewal(
    db: AsyncSession, old: repo.TenancyRow, last: date, actor: UUID | None
) -> None:
    """Spec 9, D3: end the renewed tenancy on `last` with the reason `renewed`, as `end()`
    does: scheduled when `last` is after today (UK), at once otherwise. The caller holds the
    property and both tenancies."""
    if last <= london_today():
        await finish(db, old, ended_on=last, end_reason="renewed", actor=actor)
        return
    await repo.set_scheduled_end(db, old.id, last, "renewed")
    await _apply_last_day(db, old, last, actor)
    await audit(
        db,
        agency_id=old.agency_id,
        actor_user_id=actor,
        action="tenancy.schedule_end",
        outcome="allowed",
        target_type=KIND,
        target_id=str(old.id),
        metadata={"end_reason": "renewed", "ended_on": last.isoformat()},
    )


async def _runs_into_another(ctx: Ctx, row: repo.TenancyRow, last: date | None) -> bool:
```

Edit `backend/app/tenancies/repository.py`:

Find:

```python
async def active_overlap_exists(
    db: AsyncSession, *, property_id: UUID, start: date, end: date | None, exclude_id: UUID
) -> bool:
    """Same rule as the `tenancies_no_overlap` constraint (inclusive ranges, NULL end = open).
    `end` is the last day of the tenancy being checked."""
    conditions = [
        Tenancy.property_id == property_id,
        Tenancy.status == "active",
        Tenancy.id != exclude_id,
```

Replace with:

```python
async def active_overlap_exists(
    db: AsyncSession,
    *,
    property_id: UUID,
    start: date,
    end: date | None,
    exclude_id: UUID,
    renewed_id: UUID | None = None,
) -> bool:
    """Same rule as the `tenancies_no_overlap` constraint (inclusive ranges, NULL end = open).
    `end` is the last day of the tenancy being checked; `renewed_id` (spec 9, D3) is the
    tenancy a renewal ends, left out here."""
    conditions = [
        Tenancy.property_id == property_id,
        Tenancy.status == "active",
        Tenancy.id.not_in([i for i in (exclude_id, renewed_id) if i is not None]),
```

Edit `backend/app/move_out/router.py`:

Find:

```python
from app.move_out import archive
```

Replace with:

```python
from app.move_out import archive, renewals
from app.move_out.schemas import RenewalIn
```

Append:

```python


@router.post(
    "/tenancies/{tenancy_id}/renewal",
    response_model=TenancyOut,
    status_code=201,
    dependencies=WRITE_LIMIT,
)
async def start_renewal(
    tenancy_id: UUID, body: RenewalIn, ctx: Ctx = Depends(require("tenancies.manage"))
) -> TenancyOut:
    new_id = await renewals.start(ctx, tenancy_id, body)
    out = await tenancies.get_tenancy_detail(ctx, new_id)
    await ctx.db.commit()
    return out
```

- [ ] **Step 4: Run the tests and the gate**

Run: `cd backend && uv run pytest -q tests/integration/test_renewals_api.py tests/integration/test_tenancies_api.py tests/integration/test_agreements_tenancy.py tests/isolation/test_isolation_matrix.py`
Expected: PASS. Then the backend gate.

- [ ] **Step 5: Commit**

```bash
git add backend/app/move_out backend/app/tenancies backend/tests
git commit -m "feat(api): renewals as linked draft tenancies; activation ends the old one and carries the deposit" --trailer "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---
### Task B-4: Notices, the move-out record, the forwarding address and the check-out link

A notice sets the scheduled end through `end()` and is withdrawn through `cancel_end()` (D9). The move-out record holds the dated items (D10); the forwarding address is given by the managing side or a tenant of the tenancy and is hidden from everyone else (D13). The answer carries the latest check-out inspection (D11). The deposit part of the answer is `null` until B-5.

**Files:**

- Create: `backend/app/move_out/service.py`
- Modify: `backend/app/move_out/schemas.py`
- Modify: `backend/app/move_out/router.py`
- Modify: `backend/app/inspections/repository.py`
- Modify: `backend/tests/isolation/test_isolation_matrix.py`
- Create: `backend/tests/integration/test_notices_api.py`
- Create: `backend/tests/integration/test_move_out_api.py`

**Interfaces:**

- Consumes: `app.tenancies.service._locked`, `end`, `cancel_end`, `refuse_archived`, `ARCHIVED`; `app.tenancies.schemas.TenancyEndIn`; `app.cases.people.managing_label`; `app.cases.counters.format_reference`; `app.rent.service._no_control_characters`.
- Produces: `app.inspections.repository.MoveInspection`, `latest_move_inspection(db, tenancy_id, purpose) -> MoveInspection | None`; `app.move_out.schemas.NoticeIn`, `ReasonIn`, `MoveOutIn`, `ForwardingIn`, `NoticeOut`, `ForwardingOut`, `CheckOutOut`, `DepositDeductionOut`, `DepositReturnOut`, `MoveOutOut`; `app.move_out.service.get(ctx, tenancy_id) -> MoveOutOut`, `record_notice(ctx, tenancy_id, body) -> UUID`, `withdraw_notice(ctx, tenancy_id, body) -> UUID`, `save(ctx, tenancy_id, body) -> bool` (True when a return date was newly recorded), `give_address(ctx, tenancy_id, body)`, `blank_forwarding_for_person(db, user_id) -> int`, `open_for_move_out(row) -> bool`, `writable(row)`, `get_row(db, tenancy_id, *, for_update=False) -> MoveOut | None`, `deposit_summary` hook `DEPOSIT_SUMMARY` (a module-level async callable B-5 replaces; `None` returns `deposit=None`).

- [ ] **Step 1: Write the failing tests**

Create `backend/tests/integration/test_notices_api.py`:

```python
from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from app.viewings.rules import london_today
from tests.factories import audit_rows, create_self_managed_workspace, create_user
from tests.fakes import FakeIdentityProvider
from tests.integration.test_conversations_api import _world
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
TODAY = london_today()
NOTE = "Handed in at the office"


def _notice(**changes: Any) -> dict[str, Any]:
    return {
        "given_by": "tenant",
        "given_on": TODAY.isoformat(),
        "last_day": (TODAY + timedelta(days=30)).isoformat(),
        "note": NOTE,
    } | changes


async def test_recording_a_notice_schedules_the_end_and_withdrawing_cancels_it(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    url = f"/api/v1/tenancies/{w['tenancy']}"
    r = await client.post(f"{url}/notice", headers=w["staff"], json=_notice())
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["notice"]["given_by"] == "tenant" and out["notice"]["note"] == NOTE
    assert out["last_day"] == (TODAY + timedelta(days=30)).isoformat()
    tenancy = (await client.get(url, headers=w["staff"])).json()
    assert (tenancy["status"], tenancy["end_reason"]) == ("active", "notice_given")
    assert tenancy["renewal_state"] == "ending"

    # Tenants and landlords read the notice.
    for h in (w["tenant_h"], w["landlord_h"]):
        seen = (await client.get(f"{url}/move-out", headers=h)).json()
        assert seen["notice"]["last_day"] == out["notice"]["last_day"]
        assert seen["can_record_notice"] is False

    twice = await client.post(f"{url}/notice", headers=w["staff"], json=_notice())
    assert (twice.status_code, twice.json()["detail"]) == (
        409,
        "This tenancy already has a notice. Withdraw it first.",
    )
    r = await client.post(f"{url}/notice/withdraw", headers=w["staff"], json={"reason": "Tenant stays"})
    assert r.status_code == 200, r.text
    assert r.json()["notice"] is None
    tenancy = (await client.get(url, headers=w["staff"])).json()
    assert (tenancy["ended_on"], tenancy["end_reason"]) == (None, None)

    rows = await audit_rows(migrator_engine, w["agency"], "move_out.notice")
    assert rows[0]["metadata"]["given_by"] == "tenant"
    assert NOTE not in str(rows[0]["metadata"])
    [withdrawn] = await audit_rows(migrator_engine, w["agency"], "move_out.notice_withdraw")
    assert "Tenant stays" not in str(withdrawn["metadata"])


async def test_a_notice_whose_last_day_has_passed_ends_the_tenancy_now(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    url = f"/api/v1/tenancies/{w['tenancy']}"
    r = await client.post(
        f"{url}/notice", headers=w["staff"], json=_notice(last_day=TODAY.isoformat())
    )
    assert r.status_code == 201, r.text
    assert (await client.get(url, headers=w["staff"])).json()["status"] == "ended"
    r = await client.post(f"{url}/notice/withdraw", headers=w["staff"], json={"reason": "Late"})
    assert (r.status_code, r.json()["detail"]) == (
        409,
        "A notice cannot be withdrawn after the tenancy has ended",
    )


async def test_notice_rules(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    url = f"/api/v1/tenancies/{w['tenancy']}/notice"
    cases: list[tuple[dict[str, Any], str, str]] = [
        ({"given_by": "neighbour"}, "given_by", "Choose who gave notice"),
        ({"given_on": None}, "given_on", "Enter the date the notice was given"),
        (
            {"given_on": (TODAY + timedelta(days=1)).isoformat()},
            "given_on",
            "A notice cannot be dated in the future",
        ),
        ({"last_day": None}, "last_day", "Enter the last day the notice gives"),
        (
            {"last_day": (TODAY - timedelta(days=1)).isoformat()},
            "last_day",
            "The last day cannot be before the notice was given",
        ),
        ({"note": "N" * 501}, "note", "Enter up to 500 characters"),
        ({"note": "a\x00b"}, "note", "Remove any control characters"),
    ]
    for changes, field, message in cases:
        r = await client.post(url, headers=w["staff"], json=_notice(**changes))
        assert r.status_code == 422, (changes, r.text)
        [error] = r.json()["errors"]
        assert (error["loc"][-1], error["msg"]) == (field, message)
    for h in (w["tenant_h"], w["landlord_h"]):
        assert (await client.post(url, headers=h, json=_notice())).status_code == 403
    r = await client.post(
        f"/api/v1/tenancies/{w['tenancy']}/notice/withdraw", headers=w["staff"], json={"reason": "x"}
    )
    assert (r.status_code, r.json()["detail"]) == (409, "This tenancy has no notice to withdraw")


async def test_a_self_managed_workspace_has_no_agency_to_give_notice(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    from tests.auth_helpers import bearer_for_role
    from tests.factories import create_property, create_tenancy

    owner = await create_user(migrator_engine)
    workspace, _ = await create_self_managed_workspace(migrator_engine, owner)
    tenancy = await create_tenancy(
        migrator_engine, workspace, await create_property(migrator_engine, workspace), status="active"
    )
    h = (await bearer_for_role(issuer, idp, migrator_engine, "owner_landlord", workspace, owner))[
        "headers"
    ]
    r = await client.post(
        f"/api/v1/tenancies/{tenancy}/notice", headers=h, json=_notice(given_by="agency")
    )
    assert r.status_code == 422 and r.json()["errors"][0]["msg"] == "Choose who gave notice"
```

Create `backend/tests/integration/test_move_out_api.py`:

```python
from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from app.viewings.rules import london_today
from tests.factories import (
    archive_tenancy,
    audit_rows,
    create_inspection,
)
from tests.fakes import FakeIdentityProvider
from tests.integration.test_conversations_api import _world
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
TODAY = london_today()
ADDRESS = "Flat 2, 9 Harbour Road, Bristol BS1 4XX"


def _details(**changes: Any) -> dict[str, Any]:
    return {
        "move_out_on": TODAY.isoformat(),
        "keys_returned_on": TODAY.isoformat(),
        "keys_note": "Two sets",
        "meters_read_on": TODAY.isoformat(),
        "meter_readings": "Electric 012345",
        "deposit_response": "not_recorded",
        "deposit_returned_on": None,
        "note": "",
    } | changes


async def _ending(client: AsyncClient, w: dict[str, Any]) -> None:
    r = await client.post(
        f"/api/v1/tenancies/{w['tenancy']}/end",
        headers=w["staff"],
        json={"ended_on": (TODAY + timedelta(days=20)).isoformat(), "end_reason": "notice_given"},
    )
    assert r.status_code == 200, r.text


async def test_the_move_out_record_and_who_sees_the_forwarding_address(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    url = f"/api/v1/tenancies/{w['tenancy']}/move-out"
    # No last day yet: readable, not editable.
    empty = (await client.get(url, headers=w["staff"])).json()
    assert empty["open"] is False and empty["can_edit"] is False and empty["notice"] is None
    r = await client.put(url, headers=w["staff"], json=_details())
    assert (r.status_code, r.json()["detail"]) == (
        409,
        "Move-out details can be recorded once the tenancy has a last day",
    )

    await _ending(client, w)
    r = await client.put(url, headers=w["staff"], json=_details())
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["keys_returned_on"] == TODAY.isoformat() and out["meter_readings"] == "Electric 012345"
    assert out["check_out"] is None

    # The tenant gives a forwarding address; the landlord never sees it.
    r = await client.put(f"{url}/forwarding-address", headers=w["tenant_h"], json={"address": ADDRESS})
    assert r.status_code == 200, r.text
    assert r.json()["forwarding"]["address"] == ADDRESS
    assert r.json()["forwarding"]["kept_until"] == (TODAY + timedelta(days=20 + 365)).isoformat()
    assert (await client.get(url, headers=w["staff"])).json()["forwarding"]["address"] == ADDRESS
    landlord = (await client.get(url, headers=w["landlord_h"])).json()
    assert landlord["forwarding"] is None and landlord["keys_note"] == "Two sets"
    other = await client.put(
        f"/api/v1/tenancies/{w['tenancy']}/move-out/forwarding-address",
        headers=w["other_tenant_h"],
        json={"address": ADDRESS},
    )
    assert other.status_code == 404
    assert (await client.put(f"{url}/forwarding-address", headers=w["landlord_h"], json={"address": ADDRESS})).status_code == 403

    rows = await audit_rows(migrator_engine, w["agency"], "move_out.save")
    assert rows[0]["metadata"]["change"] == "recorded"
    assert "Two sets" not in str(rows[0]["metadata"])
    [fwd] = await audit_rows(migrator_engine, w["agency"], "move_out.forwarding")
    assert fwd["metadata"] == {"change": "given"}


async def test_move_out_rules_and_read_only_after_archive(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine, tenancy_status="ended")
    url = f"/api/v1/tenancies/{w['tenancy']}/move-out"
    cases: list[tuple[dict[str, Any], str, str]] = [
        ({"keys_returned_on": (TODAY + timedelta(days=1)).isoformat()}, "keys_returned_on", "A date cannot be in the future"),
        ({"keys_note": "K" * 201}, "keys_note", "Enter up to 200 characters"),
        ({"meter_readings": "M" * 501}, "meter_readings", "Enter up to 500 characters"),
        ({"deposit_returned_on": TODAY.isoformat()}, "deposit_returned_on", "Record the deposit first"),
    ]
    for changes, field, message in cases:
        r = await client.put(url, headers=w["staff"], json=_details(**changes))
        assert r.status_code == 422, (changes, r.text)
        [error] = r.json()["errors"]
        assert (error["loc"][-1], error["msg"]) == (field, message)
    for h in (w["tenant_h"], w["landlord_h"]):
        assert (await client.put(url, headers=h, json=_details())).status_code == 403

    await archive_tenancy(migrator_engine, w["agency"], w["tenancy"])
    r = await client.put(url, headers=w["staff"], json=_details())
    assert (r.status_code, r.json()["detail"]) == (409, "This tenancy is archived and cannot be changed")
    out = (await client.get(url, headers=w["staff"])).json()
    assert out["archived"] is True and out["can_edit"] is False and out["can_archive"] is False


async def test_the_check_out_inspection_is_linked(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    await _ending(client, w)
    inspection = await create_inspection(
        migrator_engine,
        w["agency"],
        w["property"],
        w["staff_user"],
        tenancy_id=w["tenancy"],
        purpose="check_out",
        status="scheduled",
        planned_on=TODAY + timedelta(days=19),
    )
    out = (await client.get(f"/api/v1/tenancies/{w['tenancy']}/move-out", headers=w["tenant_h"])).json()
    assert out["check_out"]["inspection_id"] == str(inspection)
    assert out["check_out"]["status"] == "scheduled"
    assert out["check_out"]["shared_with_tenants"] is False
```

`create_inspection` is the 8b factory; if its keyword names differ (`created_by`, `planned_on`), use the built ones.

Add to `RECORD_ENDPOINTS` in `backend/tests/isolation/test_isolation_matrix.py`, after the renewal row of B-3:

```python
    ("GET", "/api/v1/tenancies/{tenancy}/move-out", None, "move_out.view"),
    (
        "PUT",
        "/api/v1/tenancies/{tenancy}/move-out",
        {
            "move_out_on": None,
            "keys_returned_on": None,
            "keys_note": "",
            "meters_read_on": None,
            "meter_readings": "",
            "deposit_response": "not_recorded",
            "deposit_returned_on": None,
            "note": "",
        },
        "move_out.manage",
    ),
    (
        "PUT",
        "/api/v1/tenancies/{tenancy}/move-out/forwarding-address",
        {"address": "1 Road"},
        "move_out.give_address",
    ),
    (
        "POST",
        "/api/v1/tenancies/{tenancy}/notice",
        {"given_by": "tenant", "given_on": "2026-01-01", "last_day": "2026-02-01", "note": ""},
        "move_out.manage",
    ),
    ("POST", "/api/v1/tenancies/{tenancy}/notice/withdraw", {"reason": "Hi"}, "move_out.manage"),
```

and to `ALSO_ACCEPTS`:

```python
    ("PUT", "/api/v1/tenancies/{tenancy}/move-out/forwarding-address"): "move_out.manage",
```

- [ ] **Step 2: Run them and see them fail**

Run: `cd backend && uv run pytest -q tests/integration/test_notices_api.py tests/integration/test_move_out_api.py`
Expected: FAIL (404 on the new routes).

- [ ] **Step 3: The check-out read function**

Edit `backend/app/inspections/repository.py`: append to the end of the file:

```python


@dataclass(frozen=True)
class MoveInspection:
    """The latest check-in or check-out inspection of a tenancy, for sub-project 9 (spec 8b,
    D2; spec 9, D11). Read-only."""

    id: UUID
    reference_no: int
    status: str
    planned_on: date | None
    completed_at: datetime | None
    shared_with_tenants: bool


async def latest_move_inspection(
    db: AsyncSession, tenancy_id: UUID, purpose: str
) -> MoveInspection | None:
    shared = (
        select(InspectionReport.id)
        .where(
            InspectionReport.inspection_id == Inspection.id,
            InspectionReport.shared_with_tenants_at.is_not(None),
        )
        .exists()
    )
    row = (
        await db.execute(
            select(
                Inspection.id,
                Inspection.reference_no,
                Inspection.status,
                Inspection.planned_on,
                Inspection.completed_at,
                shared,
            )
            .where(
                Inspection.tenancy_id == tenancy_id,
                Inspection.purpose == purpose,
                Inspection.purged_at.is_(None),
            )
            .order_by(Inspection.created_at.desc(), Inspection.id.desc())
            .limit(1)
        )
    ).one_or_none()
    return MoveInspection(*row) if row else None
```

Check that `dataclass`, `date`, `datetime`, `UUID`, `select`, `AsyncSession`, `Inspection` and `InspectionReport` are imported at the top of that file; add the missing ones to the existing import lines.

- [ ] **Step 4: Schemas**

Append to `backend/app/move_out/schemas.py`:

```python


from datetime import datetime  # noqa: E402 - grouped with the B-4 additions
from typing import Literal  # noqa: E402
from uuid import UUID  # noqa: E402

from app.tenancies.schemas import EndReasonOut  # noqa: E402

GivenBy = Literal["tenant", "landlord", "agency"]
DepositResponse = Literal["not_recorded", "agreed", "disputed"]
DeductionCategory = Literal["cleaning", "damage", "rent", "missing_items", "other"]


class NoticeIn(BaseModel):
    """Plain strings and optional dates, so the service gives the plan's messages in order."""

    given_by: str = ""
    given_on: date | None = None
    last_day: date | None = None
    note: str = ""


class ReasonIn(BaseModel):
    reason: str = ""


class MoveOutIn(BaseModel):
    move_out_on: date | None = None
    keys_returned_on: date | None = None
    keys_note: str = ""
    meters_read_on: date | None = None
    meter_readings: str = ""
    deposit_response: DepositResponse = "not_recorded"
    deposit_returned_on: date | None = None
    note: str = ""


class ForwardingIn(BaseModel):
    address: str = ""


class NoticeOut(BaseModel):
    id: UUID
    given_by: GivenBy
    given_on: date
    last_day: date
    note: str
    recorded_by: str
    recorded_at: datetime


class ForwardingOut(BaseModel):
    address: str
    given_on: date | None
    kept_until: date | None  # None while the tenancy has no last day
    blanked: bool


class CheckOutOut(BaseModel):
    inspection_id: UUID
    reference: str
    status: str
    planned_on: date | None
    completed_at: datetime | None
    shared_with_tenants: bool


class DepositDeductionOut(BaseModel):
    id: UUID
    category: DeductionCategory
    description: str
    amount_pence: int
    recorded_by: str
    recorded_at: datetime
    reversed: bool
    reversed_at: datetime | None
    reversal_reason: str
    can_reverse: bool


class DepositReturnOut(BaseModel):
    recorded: bool
    carried_over_to_renewal: bool
    carried_from_tenancy_id: UUID | None
    amount_pence: int | None
    held_by: str | None
    scheme_name: str
    deductions: list[DepositDeductionOut]
    deductions_pence: int
    balance_pence: int | None
    response: DepositResponse
    returned_on: date | None
    rent_unpaid_pence: int | None  # None when rent is not tracked
    can_add_deduction: bool


class MoveOutOut(BaseModel):
    tenancy_id: UUID
    tenancy_status: str
    archived: bool
    last_day: date | None
    end_reason: EndReasonOut | None
    open: bool
    renewed: bool
    notice: NoticeOut | None
    notice_period_days: int
    move_out_on: date | None
    keys_returned_on: date | None
    keys_note: str
    meters_read_on: date | None
    meter_readings: str
    note: str
    forwarding: ForwardingOut | None
    check_out: CheckOutOut | None
    deposit: DepositReturnOut | None
    updated_by: str | None
    updated_at: datetime | None
    today: date
    can_edit: bool
    can_give_address: bool
    can_record_notice: bool
    can_withdraw_notice: bool
    can_archive: bool
```

Then move the four `import` lines with `noqa: E402` to the top of the file with the other imports and drop the `noqa` comments (they are written here only so the block can be appended; ruff's import sorting fixes the order with `uv run ruff check --fix app/move_out/schemas.py`).

- [ ] **Step 5: The service**

Create `backend/app/move_out/service.py`:

```python
"""Notices, the move-out record and the forwarding address (spec 9, D9 to D13).

A notice is recorded on an active tenancy and sets its scheduled end through
`app.tenancies.service.end` (reason `notice_given`); withdrawing it cancels that end while
the tenancy is still active. One live notice per tenancy; a notice is never edited. The app
never says whether a notice meets any requirement.

The move-out record (one per tenancy) is open while the tenancy is active with a last day, or
ended and not archived, and never for a tenancy ended by a renewal. Last save wins; every save
that changes something is audited with the changed field names only. The forwarding address
is seen by the managing side and the tenants of the tenancy only, and blanked
`move_out_forwarding_days` after the last day (the daily job) or when a tenant of the tenancy
is erased. Lock order: property, tenancy (both by `_locked`), then the notice or the move-out
record."""

from collections.abc import Awaitable, Callable
from datetime import date, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import exists, func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.access.resources import require_resource
from app.access.service import audit
from app.auth.deps import Ctx
from app.cases.counters import format_reference
from app.cases.people import managing_label
from app.core.config import get_settings
from app.core.errors import Conflict, NotFound
from app.inspections.repository import latest_move_inspection
from app.move_out.models import (
    GIVEN_BY,
    MAX_ADDRESS,
    MAX_KEYS_NOTE,
    MAX_METER_READINGS,
    MAX_NOTE,
    MoveOut,
    TenancyNotice,
)
from app.move_out.schemas import (
    CheckOutOut,
    DepositReturnOut,
    ForwardingIn,
    ForwardingOut,
    MoveOutIn,
    MoveOutOut,
    NoticeIn,
    NoticeOut,
    ReasonIn,
)
from app.rent import repository as rent_repo
from app.rent.deposits import get_row as deposit_row
from app.rent.service import _no_control_characters
from app.tenancies import repository as repo
from app.tenancies import service as tenancies
from app.tenancies.models import TenancyTenant
from app.tenancies.schemas import TenancyEndIn
from app.tenancies.service import ARCHIVED
from app.viewings.rules import invalid, london_today

KIND = "tenancy"
NOTICE_NOT_ACTIVE = "A notice can only be recorded on an active tenancy"
NOTICE_EXISTS = "This tenancy already has a notice. Withdraw it first."
NO_NOTICE = "This tenancy has no notice to withdraw"
WITHDRAW_ENDED = "A notice cannot be withdrawn after the tenancy has ended"
NOT_OPEN = "Move-out details can be recorded once the tenancy has a last day"
RENEWED = "This tenancy was renewed: nobody is moving out"
PURGED = "This move-out record was removed under the retention policy"
RECORD_DEPOSIT_FIRST = "Record the deposit first"
CHOOSE_GIVEN_BY = "Choose who gave notice"
GIVE_GIVEN_ON = "Enter the date the notice was given"
FUTURE_NOTICE = "A notice cannot be dated in the future"
NOTICE_BEFORE_START = "The notice cannot be dated before the tenancy started"
GIVE_LAST_DAY = "Enter the last day the notice gives"
LAST_BEFORE_GIVEN = "The last day cannot be before the notice was given"
LAST_BEFORE_START = "The last day cannot be before the tenancy started"
MOVE_OUT_BEFORE_START = "The move-out date cannot be before the tenancy started"
FUTURE_DATE = "A date cannot be in the future"
LENGTH_500 = "Enter up to 500 characters"
LENGTH_200 = "Enter up to 200 characters"
GIVE_ADDRESS = "Enter the forwarding address"
GIVE_REASON = "Give a reason"
FIELDS = (
    "move_out_on",
    "keys_returned_on",
    "keys_note",
    "meters_read_on",
    "meter_readings",
    "deposit_response",
    "deposit_returned_on",
    "note",
)

# B-5 sets this to the deposit return summary builder; None answers `deposit: null`.
DepositSummary = Callable[[Ctx, repo.TenancyRow, "MoveOut | None", bool], Awaitable[DepositReturnOut | None]]
DEPOSIT_SUMMARY: DepositSummary | None = None


async def _audit(ctx: Ctx, action: str, tenancy_id: UUID, **metadata: object) -> None:
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action=action,
        outcome="allowed",
        target_type=KIND,
        target_id=str(tenancy_id),
        metadata=dict(metadata),
    )


def _text(field: str, value: str, limit: int, message: str) -> str:
    value = value.strip()
    if len(value) > limit:
        raise invalid(field, message, None)
    _no_control_characters(field, value, allowed="\n\r\t")
    return value


def _past(field: str, value: date | None, today: date) -> date | None:
    if value is not None and value > today:
        raise invalid(field, FUTURE_DATE, value.isoformat())
    return value


def open_for_move_out(row: repo.TenancyRow) -> bool:
    if row.archived_at is not None or row.end_reason == "renewed":
        return False
    return (row.status == "active" and row.ended_on is not None) or row.status == "ended"


def writable(row: repo.TenancyRow) -> None:
    tenancies.refuse_archived(row)
    if row.end_reason == "renewed":
        raise Conflict(RENEWED)
    if not open_for_move_out(row):
        raise Conflict(NOT_OPEN)


async def get_row(db: AsyncSession, tenancy_id: UUID, *, for_update: bool = False) -> MoveOut | None:
    stmt = select(MoveOut).where(MoveOut.tenancy_id == tenancy_id)
    if for_update:
        stmt = stmt.with_for_update()
    return (await db.execute(stmt)).scalar_one_or_none()


async def live_notice(
    db: AsyncSession, tenancy_id: UUID, *, for_update: bool = False
) -> TenancyNotice | None:
    stmt = select(TenancyNotice).where(
        TenancyNotice.tenancy_id == tenancy_id, TenancyNotice.withdrawn_at.is_(None)
    )
    if for_update:
        stmt = stmt.with_for_update()
    return (await db.execute(stmt)).scalar_one_or_none()


async def is_tenant_of(db: AsyncSession, tenancy_id: UUID, user_id: UUID) -> bool:
    stmt = select(
        exists().where(TenancyTenant.tenancy_id == tenancy_id, TenancyTenant.user_id == user_id)
    )
    return bool((await db.execute(stmt)).scalar_one())


# ---- Notices (D9) ---------------------------------------------------------------------------


def _check_notice(ctx: Ctx, body: NoticeIn, row: repo.TenancyRow, today: date) -> dict[str, Any]:
    allowed = GIVEN_BY if ctx.agency_kind == "agency" else ("tenant", "landlord")
    if body.given_by not in allowed:
        raise invalid("given_by", CHOOSE_GIVEN_BY, body.given_by or None)
    if body.given_on is None:
        raise invalid("given_on", GIVE_GIVEN_ON, None)
    if body.given_on > today:
        raise invalid("given_on", FUTURE_NOTICE, body.given_on.isoformat())
    if body.given_on < row.start_date:
        raise invalid("given_on", NOTICE_BEFORE_START, body.given_on.isoformat())
    if body.last_day is None:
        raise invalid("last_day", GIVE_LAST_DAY, None)
    if body.last_day < body.given_on:
        raise invalid("last_day", LAST_BEFORE_GIVEN, body.last_day.isoformat())
    if body.last_day < row.start_date:
        raise invalid("last_day", LAST_BEFORE_START, body.last_day.isoformat())
    return {
        "given_by": body.given_by,
        "given_on": body.given_on,
        "last_day": body.last_day,
        "note": _text("note", body.note, MAX_NOTE, LENGTH_500),
    }


async def record_notice(ctx: Ctx, tenancy_id: UUID, body: NoticeIn) -> UUID:
    row = await tenancies._locked(ctx, tenancy_id)
    tenancies.refuse_archived(row)
    values = _check_notice(ctx, body, row, london_today())
    if row.status != "active":
        raise Conflict(NOTICE_NOT_ACTIVE)
    if await live_notice(ctx.db, tenancy_id, for_update=True) is not None:
        raise Conflict(NOTICE_EXISTS)
    notice_id: UUID = (
        await ctx.db.execute(
            insert(TenancyNotice)
            .values(agency_id=ctx.agency_id, tenancy_id=tenancy_id, recorded_by=ctx.user_id, **values)
            .returning(TenancyNotice.id)
        )
    ).scalar_one()
    # The existing scheduled end (spec 9, D9): a later day is scheduled, today or earlier ends
    # the tenancy now; overlap and rent rules are end()'s own.
    await tenancies.end(
        ctx, tenancy_id, TenancyEndIn(ended_on=values["last_day"], end_reason="notice_given")
    )
    await _audit(
        ctx,
        "move_out.notice",
        tenancy_id,
        notice_id=str(notice_id),
        given_by=values["given_by"],
        given_on=values["given_on"].isoformat(),
        last_day=values["last_day"].isoformat(),
    )
    return notice_id


async def withdraw_notice(ctx: Ctx, tenancy_id: UUID, body: ReasonIn) -> UUID:
    reason = body.reason.strip()
    if not reason:
        raise invalid("reason", GIVE_REASON, None)
    reason = _text("reason", reason, MAX_NOTE, LENGTH_500)
    row = await tenancies._locked(ctx, tenancy_id)
    tenancies.refuse_archived(row)
    notice = await live_notice(ctx.db, tenancy_id, for_update=True)
    if notice is None:
        raise Conflict(NO_NOTICE)
    if row.status != "active":
        raise Conflict(WITHDRAW_ENDED)
    await ctx.db.execute(
        update(TenancyNotice)
        .where(TenancyNotice.id == notice.id)
        .values(withdrawn_at=func.now(), withdrawn_by=ctx.user_id, withdrawal_reason=reason)
    )
    # Only the end this notice set is cancelled; an end changed since stays.
    if row.ended_on == notice.last_day and row.end_reason == "notice_given":
        await tenancies.cancel_end(ctx, tenancy_id)
    await _audit(ctx, "move_out.notice_withdraw", tenancy_id, notice_id=str(notice.id))
    return notice.id


# ---- The move-out record (D10, D14) ---------------------------------------------------------


async def _check(
    ctx: Ctx, body: MoveOutIn, row: repo.TenancyRow, today: date
) -> dict[str, Any]:
    if body.move_out_on is not None and body.move_out_on < row.start_date:
        raise invalid("move_out_on", MOVE_OUT_BEFORE_START, body.move_out_on.isoformat())
    values: dict[str, Any] = {
        "move_out_on": body.move_out_on,
        "keys_returned_on": _past("keys_returned_on", body.keys_returned_on, today),
        "keys_note": _text("keys_note", body.keys_note, MAX_KEYS_NOTE, LENGTH_200),
        "meters_read_on": _past("meters_read_on", body.meters_read_on, today),
        "meter_readings": _text("meter_readings", body.meter_readings, MAX_METER_READINGS, LENGTH_500),
        "deposit_response": body.deposit_response,
        "deposit_returned_on": _past("deposit_returned_on", body.deposit_returned_on, today),
        "note": _text("note", body.note, MAX_NOTE, LENGTH_500),
    }
    if values["deposit_returned_on"] is not None:
        deposit = await deposit_row(ctx.db, row.id)
        if deposit is None or deposit.purged_at is not None:
            raise invalid("deposit_returned_on", RECORD_DEPOSIT_FIRST, None)
    return values


async def save(ctx: Ctx, tenancy_id: UUID, body: MoveOutIn) -> bool:
    """Record or change the move-out details. Returns True when a deposit return date was
    newly recorded (B-6 notifies the tenants then)."""
    row = await tenancies._locked(ctx, tenancy_id)
    writable(row)
    values = await _check(ctx, body, row, london_today())
    current = await get_row(ctx.db, tenancy_id, for_update=True)
    if current is None:
        changed = [f for f in FIELDS if values[f] not in (None, "", "not_recorded")]
        if not changed:
            return False
        await ctx.db.execute(
            insert(MoveOut).values(
                agency_id=ctx.agency_id,
                tenancy_id=tenancy_id,
                created_by=ctx.user_id,
                updated_by=ctx.user_id,
                **values,
            )
        )
        await _audit(ctx, "move_out.save", tenancy_id, change="recorded", fields=changed)
        return values["deposit_returned_on"] is not None
    if current.purged_at is not None:
        raise Conflict(PURGED)
    changed = [f for f in FIELDS if getattr(current, f) != values[f]]
    if not changed:
        return False
    await ctx.db.execute(
        update(MoveOut)
        .where(MoveOut.id == current.id)
        .values(updated_by=ctx.user_id, updated_at=func.now(), **values)
    )
    await _audit(ctx, "move_out.save", tenancy_id, change="changed", fields=changed)
    return current.deposit_returned_on is None and values["deposit_returned_on"] is not None


# ---- The forwarding address (D13) -----------------------------------------------------------


async def give_address(ctx: Ctx, tenancy_id: UUID, body: ForwardingIn) -> None:
    address = _text("address", body.address, MAX_ADDRESS, LENGTH_500)
    if not address:
        raise invalid("address", GIVE_ADDRESS, None)
    await require_resource(ctx, KIND, tenancy_id)
    if not ctx.has("move_out.manage") and not await is_tenant_of(ctx.db, tenancy_id, ctx.user_id):
        raise NotFound("tenancy not found")  # a landlord with a tenant role elsewhere, say
    row = await tenancies._locked(ctx, tenancy_id)
    writable(row)
    current = await get_row(ctx.db, tenancy_id, for_update=True)
    forwarding = {
        "forwarding_address": address,
        "forwarding_given_on": london_today(),
        "forwarding_given_by": ctx.user_id,
        "forwarding_blanked_at": None,
    }
    if current is None:
        await ctx.db.execute(
            insert(MoveOut).values(
                agency_id=ctx.agency_id,
                tenancy_id=tenancy_id,
                created_by=ctx.user_id,
                updated_by=ctx.user_id,
                **forwarding,
            )
        )
    else:
        if current.purged_at is not None:
            raise Conflict(PURGED)
        if current.forwarding_address == address:
            return
        await ctx.db.execute(
            update(MoveOut)
            .where(MoveOut.id == current.id)
            .values(updated_by=ctx.user_id, updated_at=func.now(), **forwarding)
        )
    await _audit(ctx, "move_out.forwarding", tenancy_id, change="given")


async def blank_forwarding_for_person(db: AsyncSession, user_id: UUID) -> int:
    """At erasure (D21): blank the forwarding address of every move-out of a tenancy the person
    is a tenant of, in the caller's transaction and workspace scope."""
    of_person = select(TenancyTenant.tenancy_id).where(TenancyTenant.user_id == user_id)
    done = await db.execute(
        update(MoveOut)
        .where(MoveOut.tenancy_id.in_(of_person), MoveOut.forwarding_address != "")
        .values(
            forwarding_address="",
            forwarding_given_on=None,
            forwarding_given_by=None,
            forwarding_blanked_at=func.now(),
        )
        .returning(MoveOut.id)
    )
    return len(done.all())


def kept_until(last_day: date | None) -> date | None:
    if last_day is None:
        return None
    return last_day + timedelta(days=get_settings().move_out_forwarding_days)


# ---- Reading ---------------------------------------------------------------------------------


async def _name(ctx: Ctx, user_id: UUID | None) -> str | None:
    if user_id is None:
        return None
    if ctx.role_key == "tenant":
        return managing_label(ctx)
    return (await rent_repo.user_names(ctx.db, {user_id})).get(user_id, "")


async def get(ctx: Ctx, tenancy_id: UUID) -> MoveOutOut:
    await require_resource(ctx, KIND, tenancy_id)
    row = await repo.get_tenancy(ctx.db, tenancy_id)
    if row is None:  # pragma: no cover - the resolver just saw it
        raise NotFound("tenancy not found")
    manage = ctx.has("move_out.manage")
    tenant = await is_tenant_of(ctx.db, tenancy_id, ctx.user_id)
    record = await get_row(ctx.db, tenancy_id)
    notice = await live_notice(ctx.db, tenancy_id)
    opened = open_for_move_out(row)
    check_out = await latest_move_inspection(ctx.db, tenancy_id, "check_out")
    forwarding = None
    if manage or tenant:
        forwarding = ForwardingOut(
            address=record.forwarding_address if record else "",
            given_on=record.forwarding_given_on if record else None,
            kept_until=kept_until(row.ended_on),
            blanked=record is not None and record.forwarding_blanked_at is not None,
        )
    deposit = (
        await DEPOSIT_SUMMARY(ctx, row, record, manage) if DEPOSIT_SUMMARY is not None else None
    )
    return MoveOutOut(
        tenancy_id=tenancy_id,
        tenancy_status=row.status,
        archived=row.archived_at is not None,
        last_day=row.ended_on,
        end_reason=row.end_reason,
        open=opened,
        renewed=row.end_reason == "renewed",
        notice=NoticeOut(
            id=notice.id,
            given_by=notice.given_by,
            given_on=notice.given_on,
            last_day=notice.last_day,
            note=notice.note,
            recorded_by=await _name(ctx, notice.recorded_by) or "",
            recorded_at=notice.recorded_at,
        )
        if notice
        else None,
        notice_period_days=row.notice_period_days,
        move_out_on=record.move_out_on if record else None,
        keys_returned_on=record.keys_returned_on if record else None,
        keys_note=record.keys_note if record else "",
        meters_read_on=record.meters_read_on if record else None,
        meter_readings=record.meter_readings if record else "",
        note=record.note if record else "",
        forwarding=forwarding,
        check_out=CheckOutOut(
            inspection_id=check_out.id,
            reference=format_reference("inspection", check_out.reference_no),
            status=check_out.status,
            planned_on=check_out.planned_on,
            completed_at=check_out.completed_at,
            shared_with_tenants=check_out.shared_with_tenants,
        )
        if check_out
        else None,
        deposit=deposit,
        updated_by=await _name(ctx, record.updated_by) if record else None,
        updated_at=record.updated_at if record else None,
        today=london_today(),
        can_edit=manage and opened and (record is None or record.purged_at is None),
        can_give_address=(manage or (tenant and ctx.has("move_out.give_address"))) and opened,
        can_record_notice=manage
        and row.status == "active"
        and row.archived_at is None
        and notice is None
        and row.end_reason != "renewed",
        can_withdraw_notice=manage and row.status == "active" and notice is not None,
        can_archive=manage and row.status == "ended" and row.archived_at is None,
    )
```

- [ ] **Step 6: Routes**

Edit `backend/app/move_out/router.py`:

Find:

```python
from app.move_out import archive, renewals
from app.move_out.schemas import RenewalIn
```

Replace with:

```python
from app.move_out import archive, renewals, service
from app.move_out.schemas import ForwardingIn, MoveOutIn, MoveOutOut, NoticeIn, ReasonIn, RenewalIn
```

Append:

```python


@router.get("/tenancies/{tenancy_id}/move-out", response_model=MoveOutOut)
async def get_move_out(tenancy_id: UUID, ctx: Ctx = Depends(_view)) -> MoveOutOut:
    return await service.get(ctx, tenancy_id)


@router.put(
    "/tenancies/{tenancy_id}/move-out", response_model=MoveOutOut, dependencies=WRITE_LIMIT
)
async def save_move_out(
    tenancy_id: UUID, body: MoveOutIn, ctx: Ctx = Depends(_manage)
) -> MoveOutOut:
    await service.save(ctx, tenancy_id, body)
    out = await service.get(ctx, tenancy_id)
    await ctx.db.commit()
    return out


@router.put(
    "/tenancies/{tenancy_id}/move-out/forwarding-address",
    response_model=MoveOutOut,
    dependencies=WRITE_LIMIT,
)
async def give_forwarding_address(
    tenancy_id: UUID,
    body: ForwardingIn,
    ctx: Ctx = Depends(require("move_out.give_address", "move_out.manage")),
) -> MoveOutOut:
    await service.give_address(ctx, tenancy_id, body)
    out = await service.get(ctx, tenancy_id)
    await ctx.db.commit()
    return out


@router.post(
    "/tenancies/{tenancy_id}/notice",
    response_model=MoveOutOut,
    status_code=201,
    dependencies=WRITE_LIMIT,
)
async def record_notice(
    tenancy_id: UUID, body: NoticeIn, ctx: Ctx = Depends(_manage)
) -> MoveOutOut:
    await service.record_notice(ctx, tenancy_id, body)
    out = await service.get(ctx, tenancy_id)
    await ctx.db.commit()
    return out


@router.post(
    "/tenancies/{tenancy_id}/notice/withdraw",
    response_model=MoveOutOut,
    dependencies=WRITE_LIMIT,
)
async def withdraw_notice(
    tenancy_id: UUID, body: ReasonIn, ctx: Ctx = Depends(_manage)
) -> MoveOutOut:
    await service.withdraw_notice(ctx, tenancy_id, body)
    out = await service.get(ctx, tenancy_id)
    await ctx.db.commit()
    return out
```

- [ ] **Step 7: Run the tests and the gate**

Run: `cd backend && uv run pytest -q tests/integration/test_notices_api.py tests/integration/test_move_out_api.py tests/integration/test_scheduled_end.py tests/isolation/test_isolation_matrix.py`
Expected: PASS. Then the backend gate.

- [ ] **Step 8: Commit**

```bash
git add backend/app/move_out backend/app/inspections/repository.py backend/tests
git commit -m "feat(api): notices tied to the scheduled end, move-out records and forwarding addresses" --trailer "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task B-5: Deposit deductions and the deposit return summary

Deductions from a deposit are recorded and reversed (D14, D15); the move-out answer gains the summary: deposit, deductions, balance, the tenant's response, the return date and, for information, the rent due and not recorded as received.

**Files:**

- Create: `backend/app/move_out/deductions.py`
- Modify: `backend/app/move_out/schemas.py`
- Modify: `backend/app/move_out/router.py`
- Modify: `backend/tests/isolation/test_isolation_matrix.py`
- Modify: `backend/tests/isolation/test_isolation_matrix.py` (world: a deposit deduction)
- Create: `backend/tests/integration/test_deposit_deductions_api.py`

**Interfaces:**

- Consumes: `app.move_out.service.writable`, `get_row`, `DEPOSIT_SUMMARY`; `app.rent.deposits.get_row`; `app.rent.repository.figures`, `arrears_of`, `get_account`; `app.rent.service._amount`, `_request_key`.
- Produces: `app.move_out.schemas.DeductionIn` (`request_key`, `category`, `description`, `amount_pence`); `app.move_out.deductions.record(ctx, tenancy_id, body) -> UUID`, `reverse(ctx, deduction_id, body) -> UUID` (returns the tenancy id), `summary(ctx, row, record, manage) -> DepositReturnOut | None` (installed as `service.DEPOSIT_SUMMARY`); routes `POST /tenancies/{id}/deposit/deductions`, `POST /deposit-deductions/{id}/reverse`; resolver kind `deposit_deduction` is not needed (the reverse route resolves through the deduction's tenancy).

- [ ] **Step 1: Write the failing tests**

Create `backend/tests/integration/test_deposit_deductions_api.py`:

```python
from datetime import timedelta
from typing import Any
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.viewings.rules import london_today
from tests.factories import audit_rows, create_deposit
from tests.fakes import FakeIdentityProvider
from tests.integration.test_conversations_api import _world
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
TODAY = london_today()
DESC = "Oven clean"


def _deduction(**changes: Any) -> dict[str, Any]:
    return {
        "request_key": str(uuid4()),
        "category": "cleaning",
        "description": DESC,
        "amount_pence": 15000,
    } | changes


async def _rent_entries(engine: AsyncEngine, agency: Any, tenancy: Any) -> int:
    async with engine.connect() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, false)"), {"a": str(agency)})
        count: int = (
            await conn.execute(
                text("SELECT count(*) FROM rent_entries WHERE tenancy_id = :t"), {"t": tenancy}
            )
        ).scalar_one()
    return count


async def test_deductions_and_the_summary(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine, tenancy_status="ended")
    await create_deposit(migrator_engine, w["agency"], w["tenancy"], w["staff_user"], amount_pence=120000)
    url = f"/api/v1/tenancies/{w['tenancy']}"

    body = _deduction()
    r = await client.post(f"{url}/deposit/deductions", headers=w["staff"], json=body)
    assert r.status_code == 201, r.text
    deposit = r.json()["deposit"]
    assert deposit["amount_pence"] == 120000 and deposit["deductions_pence"] == 15000
    assert deposit["balance_pence"] == 105000 and deposit["rent_unpaid_pence"] is None
    [line] = deposit["deductions"]
    assert line["description"] == DESC and line["can_reverse"] is True

    again = await client.post(f"{url}/deposit/deductions", headers=w["staff"], json=body)
    assert (again.status_code, again.json()["detail"]) == (409, "This deduction has already been recorded")
    over = await client.post(
        f"{url}/deposit/deductions", headers=w["staff"], json=_deduction(amount_pence=105001)
    )
    assert (over.status_code, over.json()["detail"]) == (409, "Deductions cannot be more than the deposit recorded")
    rent = await client.post(
        f"{url}/deposit/deductions", headers=w["staff"], json=_deduction(category="rent", amount_pence=5000)
    )
    assert rent.status_code == 201
    assert await _rent_entries(migrator_engine, w["agency"], w["tenancy"]) == 0  # never the ledger

    # Tenants and landlords see the summary and the lines; they cannot change them.
    for h in (w["tenant_h"], w["landlord_h"]):
        seen = (await client.get(f"{url}/move-out", headers=h)).json()["deposit"]
        assert seen["deductions_pence"] == 20000 and seen["can_add_deduction"] is False
        assert all(d["can_reverse"] is False for d in seen["deductions"])
        assert (await client.post(f"{url}/deposit/deductions", headers=h, json=_deduction())).status_code == 403

    r = await client.post(
        f"/api/v1/deposit-deductions/{line['id']}/reverse", headers=w["staff"], json={"reason": "Not needed"}
    )
    assert r.status_code == 200, r.text
    assert r.json()["deposit"]["deductions_pence"] == 5000
    r = await client.post(
        f"/api/v1/deposit-deductions/{line['id']}/reverse", headers=w["staff"], json={"reason": "Again"}
    )
    assert (r.status_code, r.json()["detail"]) == (409, "This deduction is already reversed")

    # A return date locks the deductions until it is cleared.
    details = {
        "move_out_on": None, "keys_returned_on": None, "keys_note": "", "meters_read_on": None,
        "meter_readings": "", "deposit_response": "agreed", "deposit_returned_on": TODAY.isoformat(), "note": "",
    }
    assert (await client.put(f"{url}/move-out", headers=w["staff"], json=details)).status_code == 200
    locked = await client.post(f"{url}/deposit/deductions", headers=w["staff"], json=_deduction())
    assert (locked.status_code, locked.json()["detail"]) == (409, "Clear the return date to change deductions")

    for row in await audit_rows(migrator_engine, w["agency"], "move_out.deduction"):
        assert DESC not in str(row["metadata"]) and row["metadata"]["category"] in ("cleaning", "rent")
    [rev] = await audit_rows(migrator_engine, w["agency"], "move_out.deduction_reverse")
    assert rev["target_type"] == "deposit_deduction" and "Not needed" not in str(rev["metadata"])


async def test_deduction_rules(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine, tenancy_status="ended")
    url = f"/api/v1/tenancies/{w['tenancy']}/deposit/deductions"
    first = await client.post(url, headers=w["staff"], json=_deduction())
    assert (first.status_code, first.json()["detail"]) == (409, "Record the deposit first")
    await create_deposit(migrator_engine, w["agency"], w["tenancy"], w["staff_user"])
    cases: list[tuple[dict[str, Any], str, str]] = [
        ({"category": "fees"}, "category", "Choose what the deduction is for"),
        ({"description": "  "}, "description", "Describe the deduction"),
        ({"description": "D" * 201}, "description", "Enter up to 200 characters"),
        ({"amount_pence": 0}, "amount_pence", "Enter an amount between £0.01 and £1,000,000"),
    ]
    for changes, field, message in cases:
        r = await client.post(url, headers=w["staff"], json=_deduction(**changes))
        assert r.status_code == 422, (changes, r.text)
        [error] = r.json()["errors"]
        assert (error["loc"][-1], error["msg"]) == (field, message)
    r = await client.post(f"/api/v1/deposit-deductions/{uuid4()}/reverse", headers=w["staff"], json={"reason": "x"})
    assert r.status_code == 404
```

Add to `_lettings_world` in `backend/tests/isolation/test_isolation_matrix.py`, directly after the line `    rent_deduction = await create_rent_deduction(engine, agency, prop, created_by)`:

```python
    deposit_deduction = await create_deposit_deduction(
        engine, agency, rent_tenancy, deposit, created_by
    )
```

add `"deposit_deduction": deposit_deduction,` after `"rent_deduction": rent_deduction,` in its returned dict, and `create_deposit_deduction,` to the factories import list. Add to `RECORD_ENDPOINTS` after the notice rows of B-4:

```python
    (
        "POST",
        "/api/v1/tenancies/{rent_tenancy}/deposit/deductions",
        {
            "request_key": "7d0e3b9a-1c2f-4a5b-9c8d-6e7f8a9b0c1d",
            "category": "cleaning",
            "description": "Hi",
            "amount_pence": 100,
        },
        "move_out.manage",
    ),
    (
        "POST",
        "/api/v1/deposit-deductions/{deposit_deduction}/reverse",
        {"reason": "Hi"},
        "move_out.manage",
    ),
```

- [ ] **Step 2: Run them and see them fail**

Run: `cd backend && uv run pytest -q tests/integration/test_deposit_deductions_api.py`
Expected: FAIL (404 on the deduction routes; `deposit` is null in the answer).

- [ ] **Step 3: Write the code**

Append to `backend/app/move_out/schemas.py` (move the `UUID` import to the top as in B-4 if it is not there yet):

```python


class DeductionIn(BaseModel):
    request_key: UUID | None = None
    category: str = ""
    description: str = ""
    amount_pence: int | None = None
```

Create `backend/app/move_out/deductions.py`:

```python
"""Deductions from a deposit and the deposit return summary (spec 9, D14 and D15).

A deduction records what the managing side proposes to keep from the deposit: never edited,
reversed once with a reason, and a request key makes a double submit harmless (the 6c rules).
The live total may not exceed the deposit amount. Once a return date is recorded on the
move-out, deductions are locked until it is cleared. A `rent` deduction never changes the rent
ledger. Lock order: property, tenancy (by `_locked`), deposit, move-out record. The summary is
worked out when read; no money moves."""

from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.access.service import audit
from app.auth.deps import Ctx
from app.core.errors import Conflict, NotFound
from app.move_out import service
from app.move_out.models import DEDUCTION_CATEGORIES, MAX_DESCRIPTION, MoveOut, DepositDeduction
from app.move_out.schemas import DeductionIn, DepositDeductionOut, DepositReturnOut, ReasonIn
from app.rent import repository as rent_repo
from app.rent.deposits import get_row as deposit_row
from app.rent.service import _amount, _request_key
from app.tenancies import repository as repo
from app.tenancies import service as tenancies
from app.viewings.rules import invalid, london_today

RECORD_FIRST = "Record the deposit first"
CARRIED = "The deposit was carried over to the renewal"
PURGED = "This deposit record was removed under the retention policy"
ABOVE = "Deductions cannot be more than the deposit recorded"
RETURNED = "Clear the return date to change deductions"
TWICE = "This deduction has already been recorded"
REVERSED = "This deduction is already reversed"
CHOOSE_CATEGORY = "Choose what the deduction is for"
DESCRIBE = "Describe the deduction"
LENGTH_200 = "Enter up to 200 characters"


async def _live_total(ctx: Ctx, deposit_id: UUID) -> int:
    total = await ctx.db.execute(
        select(func.coalesce(func.sum(DepositDeduction.amount_pence), 0)).where(
            DepositDeduction.deposit_id == deposit_id, DepositDeduction.reversed_at.is_(None)
        )
    )
    return int(total.scalar_one())


async def _carried_over(ctx: Ctx, tenancy_id: UUID) -> bool:
    """D4: the deposit of a renewed tenancy moved to the renewal."""
    renewal = await repo.renewal_of(ctx.db, tenancy_id)
    if renewal is None:
        return False
    moved = await deposit_row(ctx.db, renewal[0])
    return moved is not None


async def _locked_deposit(ctx: Ctx, tenancy_id: UUID):  # type: ignore[no-untyped-def]
    row = await tenancies._locked(ctx, tenancy_id)
    service.writable(row)
    deposit = await deposit_row(ctx.db, tenancy_id, for_update=True)
    if deposit is None:
        raise Conflict(RECORD_FIRST)
    if deposit.purged_at is not None:
        raise Conflict(PURGED)
    if await _carried_over(ctx, tenancy_id):
        raise Conflict(CARRIED)
    record = await service.get_row(ctx.db, tenancy_id, for_update=True)
    if record is not None and record.deposit_returned_on is not None:
        raise Conflict(RETURNED)
    return row, deposit


async def _audit(ctx: Ctx, action: str, target_type: str, target_id: UUID, **metadata: object) -> None:
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action=action,
        outcome="allowed",
        target_type=target_type,
        target_id=str(target_id),
        metadata=dict(metadata),
    )


async def record(ctx: Ctx, tenancy_id: UUID, body: DeductionIn) -> UUID:
    if body.category not in DEDUCTION_CATEGORIES:
        raise invalid("category", CHOOSE_CATEGORY, body.category or None)
    description = service._text("description", body.description, MAX_DESCRIPTION, LENGTH_200)
    if not description:
        raise invalid("description", DESCRIBE, None)
    amount = _amount("amount_pence", body.amount_pence)
    key = _request_key(body.request_key)
    _row, deposit = await _locked_deposit(ctx, tenancy_id)
    if await _live_total(ctx, deposit.id) + amount > deposit.amount_pence:
        raise Conflict(ABOVE)
    done = await ctx.db.execute(
        pg_insert(DepositDeduction)
        .values(
            agency_id=ctx.agency_id,
            tenancy_id=tenancy_id,
            deposit_id=deposit.id,
            category=body.category,
            description=description,
            amount_pence=amount,
            request_key=key,
            created_by=ctx.user_id,
        )
        .on_conflict_do_nothing(index_elements=["deposit_id", "request_key"])
        .returning(DepositDeduction.id)
    )
    deduction_id = done.scalar_one_or_none()
    if deduction_id is None:
        raise Conflict(TWICE)
    await _audit(
        ctx,
        "move_out.deduction",
        "tenancy",
        tenancy_id,
        deduction_id=str(deduction_id),
        category=body.category,
        amount_pence=amount,
    )
    return deduction_id


async def reverse(ctx: Ctx, deduction_id: UUID, body: ReasonIn) -> UUID:
    reason = service._text("reason", body.reason, 500, "Enter up to 500 characters")
    if not reason:
        raise invalid("reason", service.GIVE_REASON, None)
    found = (
        await ctx.db.execute(
            select(DepositDeduction.tenancy_id).where(DepositDeduction.id == deduction_id)
        )
    ).scalar_one_or_none()
    if found is None:
        raise NotFound("deduction not found")
    try:
        await _locked_deposit(ctx, found)
    except NotFound:
        raise NotFound("deduction not found") from None
    current = (
        await ctx.db.execute(
            select(DepositDeduction).where(DepositDeduction.id == deduction_id).with_for_update()
        )
    ).scalar_one()
    if current.reversed_at is not None:
        raise Conflict(REVERSED)
    if current.purged_at is not None:
        raise Conflict(PURGED)
    await ctx.db.execute(
        update(DepositDeduction)
        .where(DepositDeduction.id == deduction_id)
        .values(reversed_at=func.now(), reversed_by=ctx.user_id, reversal_reason=reason)
    )
    await _audit(
        ctx,
        "move_out.deduction_reverse",
        "deposit_deduction",
        deduction_id,
        tenancy_id=str(found),
        category=current.category,
        amount_pence=current.amount_pence,
    )
    return found


async def _rent_unpaid(ctx: Ctx, tenancy_id: UUID) -> int | None:
    """For information only (D14): the 6a arrears figure today, None when not tracked."""
    if await rent_repo.get_account(ctx.db, tenancy_id) is None:
        return None
    f = rent_repo.figures(london_today())
    value = (
        await ctx.db.execute(select(rent_repo.arrears_of(f)).where(f.c.tenancy_id == tenancy_id))
    ).scalar_one_or_none()
    return int(value or 0)


async def summary(
    ctx: Ctx, row: repo.TenancyRow, record: MoveOut | None, manage: bool
) -> DepositReturnOut | None:
    """The deposit return summary; None when no move-out applies to this tenancy."""
    if not (service.open_for_move_out(row) or row.archived_at is not None):
        return None
    deposit = await deposit_row(ctx.db, row.id)
    carried = await _carried_over(ctx, row.id)
    lines = []
    if deposit is not None:
        rows = (
            await ctx.db.execute(
                select(DepositDeduction)
                .where(DepositDeduction.deposit_id == deposit.id)
                .order_by(DepositDeduction.created_at, DepositDeduction.id)
            )
        ).scalars()
        lines = list(rows)
    names = await rent_repo.user_names(ctx.db, {d.created_by for d in lines})
    returned = record.deposit_returned_on if record else None
    editable = (
        manage
        and deposit is not None
        and deposit.purged_at is None
        and not carried
        and service.open_for_move_out(row)
        and returned is None
    )
    total = sum(d.amount_pence for d in lines if d.reversed_at is None)
    return DepositReturnOut(
        recorded=deposit is not None,
        carried_over_to_renewal=carried,
        carried_from_tenancy_id=None,
        amount_pence=deposit.amount_pence if deposit else None,
        held_by=deposit.held_by if deposit else None,
        scheme_name=deposit.scheme_name if deposit else "",
        deductions=[
            DepositDeductionOut(
                id=d.id,
                category=d.category,
                description=d.description,
                amount_pence=d.amount_pence,
                recorded_by="Agent" if ctx.role_key == "tenant" else names.get(d.created_by, ""),
                recorded_at=d.created_at,
                reversed=d.reversed_at is not None,
                reversed_at=d.reversed_at,
                reversal_reason=d.reversal_reason,
                can_reverse=editable and d.reversed_at is None,
            )
            for d in lines
        ],
        deductions_pence=total,
        balance_pence=deposit.amount_pence - total if deposit else None,
        response=record.deposit_response if record else "not_recorded",
        returned_on=returned,
        rent_unpaid_pence=await _rent_unpaid(ctx, row.id),
        can_add_deduction=editable,
    )


service.DEPOSIT_SUMMARY = summary
```

For tenants, `recorded_by` uses the managing label as `deposits._updated_by` does: replace the literal `"Agent"` with `managing_label(ctx)` (import from `app.cases.people`) so a self-managed workspace reads "Owner".

Check `app.rent.repository.figures` and `arrears_of` against the built 6a code: `figures(today)` returns a subquery with a `tenancy_id` column; if it does not, use the rent page's own function (`app.rent.service.get_account(ctx, tenancy_id).arrears_pence` or its built name) and say so in the commit message.

Edit `backend/app/move_out/router.py`:

Find:

```python
from app.move_out import archive, renewals, service
from app.move_out.schemas import ForwardingIn, MoveOutIn, MoveOutOut, NoticeIn, ReasonIn, RenewalIn
```

Replace with:

```python
from app.move_out import archive, deductions, renewals, service
from app.move_out.schemas import (
    DeductionIn,
    ForwardingIn,
    MoveOutIn,
    MoveOutOut,
    NoticeIn,
    ReasonIn,
    RenewalIn,
)
```

Append:

```python


@router.post(
    "/tenancies/{tenancy_id}/deposit/deductions",
    response_model=MoveOutOut,
    status_code=201,
    dependencies=WRITE_LIMIT,
)
async def add_deduction(
    tenancy_id: UUID, body: DeductionIn, ctx: Ctx = Depends(_manage)
) -> MoveOutOut:
    await deductions.record(ctx, tenancy_id, body)
    out = await service.get(ctx, tenancy_id)
    await ctx.db.commit()
    return out


@router.post(
    "/deposit-deductions/{deduction_id}/reverse",
    response_model=MoveOutOut,
    dependencies=WRITE_LIMIT,
)
async def reverse_deduction(
    deduction_id: UUID, body: ReasonIn, ctx: Ctx = Depends(_manage)
) -> MoveOutOut:
    tenancy_id = await deductions.reverse(ctx, deduction_id, body)
    out = await service.get(ctx, tenancy_id)
    await ctx.db.commit()
    return out
```

The deduction row is read through row-level security, so another workspace's id is "deduction not found"; inside the workspace, `_locked` runs the tenancy resolver, which a caller without visibility fails with 404 (re-raised as "deduction not found").

- [ ] **Step 4: Run the tests and the gate**

Run: `cd backend && uv run pytest -q tests/integration/test_deposit_deductions_api.py tests/integration/test_move_out_api.py tests/isolation/test_isolation_matrix.py`
Expected: PASS. Then the backend gate (replace the `# type: ignore[no-untyped-def]` on `_locked_deposit` with a real return type `tuple[repo.TenancyRow, DepositRow]` importing `DepositRow` from `app.rent.deposits` if mypy prefers).

- [ ] **Step 5: Commit**

```bash
git add backend/app/move_out backend/tests
git commit -m "feat(api): deposit deductions and the deposit return summary at move-out" --trailer "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task B-6: Notifications and renewal settings

The category and target `tenancy` reach the notification centre and preferences (D18); notices and a recorded deposit return notify the tenants (and landlords for notices). `GET`/`PUT /renewal-settings` read and save the reminder switch and lead time (D5).

**Files:**

- Create: `backend/app/move_out/notify.py`
- Create: `backend/app/move_out/settings.py`
- Modify: `backend/app/move_out/schemas.py`
- Modify: `backend/app/move_out/router.py`
- Modify: `backend/app/notifications/centre.py`
- Modify: `backend/app/notifications/schemas.py`
- Modify: `backend/tests/isolation/test_isolation_matrix.py`
- Create: `backend/tests/integration/test_move_out_notifications.py`
- Create: `backend/tests/integration/test_renewal_settings_api.py`

**Interfaces:**

- Consumes: `app.notifications.service.notify`, `deliver`, `register_composer`, `PendingEmail`; `app.rent.notify.current_tenants`; `app.cases.people.active_holders`, `is_active_holder`; `app.properties.models.PropertyLandlord`.
- Produces: `app.move_out.notify.CATEGORY = "tenancy"`, `TARGET = "tenancy"`, type constants `RENEWAL_DUE`, `RENEWAL_DUE_TENANT`, `NOTICE_RECORDED`, `NOTICE_WITHDRAWN`, `DEPOSIT_RETURNED`, `landlords(db, tenancy_id) -> list[UUID]`, `managers(db, agency_id) -> list[UUID]`, `notice_changed(ctx, tenancy_id, type_) -> list[PendingEmail]`, `deposit_returned(ctx, tenancy_id) -> list[PendingEmail]`; `app.move_out.settings.get_settings(ctx)`, `save_settings(ctx, body)`, `lead_days_for(db, agency_id) -> int | None` (None when off); schemas `RenewalSettingsIn`, `RenewalSettingsOut`.

- [ ] **Step 1: Write the failing tests**

Create `backend/tests/integration/test_move_out_notifications.py`:

```python
from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from app.viewings.rules import london_today
from tests.factories import create_deposit
from tests.fakes import FakeIdentityProvider
from tests.integration.test_conversations_api import _world
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
TODAY = london_today()


async def _titles(client: AsyncClient, h: dict[str, str]) -> list[tuple[str, str | None]]:
    r = await client.get("/api/v1/notifications", headers=h)
    assert r.status_code == 200, r.text
    return [(n["title"], n["link"]) for n in r.json()["items"] if n["category"] == "tenancy"]


async def test_a_notice_notifies_tenants_and_landlords_and_a_return_notifies_tenants(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w: dict[str, Any] = await _world(issuer, idp, migrator_engine)
    url = f"/api/v1/tenancies/{w['tenancy']}"
    r = await client.post(
        f"{url}/notice",
        headers=w["staff"],
        json={
            "given_by": "tenant",
            "given_on": TODAY.isoformat(),
            "last_day": (TODAY + timedelta(days=30)).isoformat(),
            "note": "Private note",
        },
    )
    assert r.status_code == 201, r.text
    for h in (w["tenant_h"], w["landlord_h"]):
        [(title, link)] = await _titles(client, h)
        assert title.startswith("A notice to end the tenancy at ") and title.endswith("has been recorded")
        assert link == f"/tenancies/{w['tenancy']}" and "Private note" not in title
    assert await _titles(client, w["staff"]) == []  # the actor is never notified

    await create_deposit(migrator_engine, w["agency"], w["tenancy"], w["staff_user"])
    details = {
        "move_out_on": None, "keys_returned_on": None, "keys_note": "", "meters_read_on": None,
        "meter_readings": "", "deposit_response": "agreed", "deposit_returned_on": TODAY.isoformat(), "note": "",
    }
    assert (await client.put(f"{url}/move-out", headers=w["staff"], json=details)).status_code == 200
    titles = [t for t, _ in await _titles(client, w["tenant_h"])]
    assert any(t.startswith("The deposit for ") and t.endswith("is recorded as returned") for t in titles)
    assert len(await _titles(client, w["landlord_h"])) == 1  # landlords are not told about returns


async def test_the_tenancy_category_has_an_email_switch(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    prefs = (await client.get("/api/v1/notifications/preferences", headers=w["tenant_h"])).json()
    assert {"category": "tenancy", "email_enabled": True} in prefs["items"]
```

If the preferences answer is shaped differently (built in 7a), assert the `tenancy` entry in its built shape.

Create `backend/tests/integration/test_renewal_settings_api.py`:

```python
import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.factories import audit_rows
from tests.fakes import FakeIdentityProvider
from tests.integration.test_conversations_api import _world
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration


async def test_settings_default_on_with_60_days_and_save(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    r = await client.get("/api/v1/renewal-settings", headers=w["staff"])
    assert r.status_code == 200 and r.json() == {"enabled": True, "lead_days": 60, "updated_at": None}
    for days in (13, 181):
        r = await client.put("/api/v1/renewal-settings", headers=w["staff"], json={"enabled": True, "lead_days": days})
        assert r.status_code == 422 and r.json()["errors"][0]["msg"] == "Choose between 14 and 180 days"
    r = await client.put("/api/v1/renewal-settings", headers=w["staff"], json={"enabled": False, "lead_days": 90})
    assert r.status_code == 200 and (r.json()["enabled"], r.json()["lead_days"]) == (False, 90)
    [row] = await audit_rows(migrator_engine, w["agency"], "renewal.settings")
    assert row["metadata"] == {"enabled": False, "lead_days": 90}
    for h in (w["tenant_h"], w["landlord_h"]):
        assert (await client.get("/api/v1/renewal-settings", headers=h)).status_code == 403
```

Add to `AGENCY_SCOPED_EXEMPT` in `backend/tests/isolation/test_isolation_matrix.py` (routes without a record id):

```python
    ("GET", "/api/v1/renewal-settings"),
    ("PUT", "/api/v1/renewal-settings"),
```

(Use the element shape the set already uses; if it holds paths only, add the two paths.)

- [ ] **Step 2: Run them and see them fail**

Run: `cd backend && uv run pytest -q tests/integration/test_move_out_notifications.py tests/integration/test_renewal_settings_api.py`
Expected: FAIL.

- [ ] **Step 3: Notification plumbing**

Edit `backend/app/notifications/schemas.py`:

Find:

```python
NotificationCategory = Literal[
    "agreements", "messages", "issues", "complaints", "inspections", "rent"
]
```

Replace with:

```python
NotificationCategory = Literal[
    "agreements", "messages", "issues", "complaints", "inspections", "rent", "tenancy"
]
```

Find:

```python
        "inspection_summary",
        "rent",
    ]
    target_id: UUID
```

Replace with:

```python
        "inspection_summary",
        "rent",
        "tenancy",
    ]
    target_id: UUID
```

Edit `backend/app/notifications/centre.py`:

Find:

```python
    "rent.arrears": "Rent for {address} is due and not recorded as received",
}
```

Replace with:

```python
    "rent.arrears": "Rent for {address} is due and not recorded as received",
    # Spec 9, section 7: the address only, never a date, an amount or a person.
    "tenancy.renewal_due": "The fixed term of the tenancy at {address} ends soon",
    "tenancy.renewal_due_tenant": "Your fixed term at {address} ends soon",
    "tenancy.notice_recorded": "A notice to end the tenancy at {address} has been recorded",
    "tenancy.notice_withdrawn": "A notice to end the tenancy at {address} has been withdrawn",
    "tenancy.deposit_returned": "The deposit for {address} is recorded as returned",
}
TENANCY_LINK = "/tenancies/{id}"
```

Find:

```python
        found.update({t_id: (address, None) for t_id, address in rents})
    return found
```

Replace with:

```python
        found.update({t_id: (address, None) for t_id, address in rents})
    if ids["tenancy"]:  # renewals and move-out (spec 9): the tenancy itself
        tenancies = await ctx.db.execute(
            select(Tenancy.id, property_address_expr())
            .join(Property, Property.id == Tenancy.property_id)
            .where(Tenancy.id.in_(ids["tenancy"]))
        )
        found.update({t_id: (address, None) for t_id, address in tenancies})
    return found
```

Find:

```python
    if row.target_type == "rent":
        return title, RENT_LINK.format(id=row.target_id)
```

Replace with:

```python
    if row.target_type == "rent":
        return title, RENT_LINK.format(id=row.target_id)
    if row.target_type == "tenancy":
        return title, TENANCY_LINK.format(id=row.target_id)
```

- [ ] **Step 4: Senders, composer and settings**

Create `backend/app/move_out/notify.py`:

```python
"""Notifications of sub-project 9 (spec section 7). Rows store no text; titles name the
address only. Emails go only to people who still have access when the email is written, and
never about an archived tenancy (then `skipped`)."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import Ctx
from app.cases.people import active_holders, is_active_holder
from app.notifications.centre import TENANCY_LINK, TITLES
from app.notifications.service import PendingEmail, notify, register_composer
from app.properties.address import property_address_expr
from app.properties.models import Property, PropertyLandlord
from app.rent.notify import current_tenants
from app.tenancies.models import Tenancy

CATEGORY = "tenancy"
TARGET = "tenancy"
MANAGE = "move_out.manage"
RENEWAL_DUE = "tenancy.renewal_due"
RENEWAL_DUE_TENANT = "tenancy.renewal_due_tenant"
NOTICE_RECORDED = "tenancy.notice_recorded"
NOTICE_WITHDRAWN = "tenancy.notice_withdrawn"
DEPOSIT_RETURNED = "tenancy.deposit_returned"
TYPES = (RENEWAL_DUE, RENEWAL_DUE_TENANT, NOTICE_RECORDED, NOTICE_WITHDRAWN, DEPOSIT_RETURNED)


async def landlords(db: AsyncSession, tenancy_id: UUID) -> list[UUID]:
    rows = await db.execute(
        select(PropertyLandlord.user_id)
        .join(Tenancy, Tenancy.property_id == PropertyLandlord.property_id)
        .where(Tenancy.id == tenancy_id)
    )
    return [u for u in rows.scalars() if u is not None]


async def managers(db: AsyncSession, agency_id: UUID) -> list[UUID]:
    return list((await db.execute(active_holders(MANAGE, agency_id))).scalars())


async def notice_changed(ctx: Ctx, tenancy_id: UUID, type_: str) -> list[PendingEmail]:
    """Tenants and, in an agency workspace, landlords (D18)."""
    recipients = await current_tenants(ctx.db, ctx.agency_id, tenancy_id)
    if ctx.agency_kind == "agency":
        recipients += await landlords(ctx.db, tenancy_id)
    return await notify(ctx, recipients, type_, CATEGORY, TARGET, tenancy_id)


async def deposit_returned(ctx: Ctx, tenancy_id: UUID) -> list[PendingEmail]:
    tenants = await current_tenants(ctx.db, ctx.agency_id, tenancy_id)
    return await notify(ctx, tenants, DEPOSIT_RETURNED, CATEGORY, TARGET, tenancy_id)


async def _still_relevant(db: AsyncSession, job: PendingEmail) -> bool:
    found = (
        await db.execute(
            select(Tenancy.agency_id, Tenancy.archived_at).where(Tenancy.id == job.target_id)
        )
    ).one_or_none()
    if found is None or found[1] is not None:
        return False
    agency_id = found[0]
    if job.user_id in await current_tenants(db, agency_id, job.target_id):
        return True
    if job.type in (RENEWAL_DUE, NOTICE_RECORDED, NOTICE_WITHDRAWN):
        if job.user_id in await landlords(db, job.target_id):
            return True
        return await is_active_holder(db, agency_id, job.user_id, MANAGE)
    return False


async def compose(db: AsyncSession, job: PendingEmail, app_url: str) -> tuple[str, str] | None:
    if not await _still_relevant(db, job):
        return None
    address = (
        await db.execute(
            select(property_address_expr())
            .join(Tenancy, Tenancy.property_id == Property.id)
            .where(Tenancy.id == job.target_id)
        )
    ).scalar_one()
    title = TITLES[job.type].format(address=address)
    link = TENANCY_LINK.format(id=job.target_id)
    return title, f"{title}.\n\nSign in to see it: {app_url}{link}\n"


for _type in TYPES:
    register_composer(_type, compose)
```

Edit `backend/app/move_out/service.py` so notices and returns notify. Find:

```python
async def record_notice(ctx: Ctx, tenancy_id: UUID, body: NoticeIn) -> UUID:
```

Replace with:

```python
async def record_notice(ctx: Ctx, tenancy_id: UUID, body: NoticeIn) -> UUID:
    """Record the notice and set the scheduled end; the caller sends the notifications
    (`notify.notice_changed`) and commits."""
```

(The notification calls live in the router, after the service call and before the commit, so the service stays free of the email plumbing; the router delivers the emails after the commit, as the other modules do.)

Edit `backend/app/move_out/router.py`. Find:

```python
from fastapi import APIRouter, Depends
```

Replace with:

```python
from fastapi import APIRouter, Depends, Request
```

Find:

```python
from app.move_out import archive, deductions, renewals, service
```

Replace with:

```python
from app.move_out import archive, deductions, notify, renewals, service
from app.move_out import settings as renewal_settings
from app.notifications.service import deliver
```

Replace the three route functions `save_move_out`, `record_notice` and `withdraw_notice` with:

```python
@router.put(
    "/tenancies/{tenancy_id}/move-out", response_model=MoveOutOut, dependencies=WRITE_LIMIT
)
async def save_move_out(
    tenancy_id: UUID, body: MoveOutIn, request: Request, ctx: Ctx = Depends(_manage)
) -> MoveOutOut:
    returned = await service.save(ctx, tenancy_id, body)
    pending = await notify.deposit_returned(ctx, tenancy_id) if returned else []
    out = await service.get(ctx, tenancy_id)
    await ctx.db.commit()
    await deliver(ctx, request.app.state.email, request.app.state.settings.app_base_url, pending)
    return out


@router.post(
    "/tenancies/{tenancy_id}/notice",
    response_model=MoveOutOut,
    status_code=201,
    dependencies=WRITE_LIMIT,
)
async def record_notice(
    tenancy_id: UUID, body: NoticeIn, request: Request, ctx: Ctx = Depends(_manage)
) -> MoveOutOut:
    await service.record_notice(ctx, tenancy_id, body)
    pending = await notify.notice_changed(ctx, tenancy_id, notify.NOTICE_RECORDED)
    out = await service.get(ctx, tenancy_id)
    await ctx.db.commit()
    await deliver(ctx, request.app.state.email, request.app.state.settings.app_base_url, pending)
    return out


@router.post(
    "/tenancies/{tenancy_id}/notice/withdraw",
    response_model=MoveOutOut,
    dependencies=WRITE_LIMIT,
)
async def withdraw_notice(
    tenancy_id: UUID, body: ReasonIn, request: Request, ctx: Ctx = Depends(_manage)
) -> MoveOutOut:
    await service.withdraw_notice(ctx, tenancy_id, body)
    pending = await notify.notice_changed(ctx, tenancy_id, notify.NOTICE_WITHDRAWN)
    out = await service.get(ctx, tenancy_id)
    await ctx.db.commit()
    await deliver(ctx, request.app.state.email, request.app.state.settings.app_base_url, pending)
    return out
```

Use the same `request.app.state` names the existing routes use for the email sender and base URL (read one call of `deliver(` in `app/agreements/router.py` or `app/inspections/router.py` and copy it exactly).

Append to `backend/app/move_out/schemas.py`:

```python


class RenewalSettingsIn(BaseModel):
    enabled: bool
    lead_days: int | None = None


class RenewalSettingsOut(BaseModel):
    enabled: bool
    lead_days: int
    updated_at: datetime | None
```

Create `backend/app/move_out/settings.py`:

```python
"""Renewal reminder settings of a workspace (spec 9, D5): on by default, 60 days before a
fixed term ends; no row means the defaults."""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.access.service import audit
from app.auth.deps import Ctx
from app.move_out.models import DEFAULT_LEAD_DAYS, LEAD_DAYS, RenewalSettings
from app.move_out.schemas import RenewalSettingsIn, RenewalSettingsOut
from app.viewings.rules import invalid

LEAD_DAYS_MESSAGE = "Choose between 14 and 180 days"


async def _row(db: AsyncSession, agency_id: UUID) -> RenewalSettings | None:
    return (
        await db.execute(select(RenewalSettings).where(RenewalSettings.agency_id == agency_id))
    ).scalar_one_or_none()


async def lead_days_for(db: AsyncSession, agency_id: UUID) -> int | None:
    """The lead time for the daily job; None when reminders are off."""
    row = await _row(db, agency_id)
    if row is None:
        return DEFAULT_LEAD_DAYS
    return row.lead_days if row.enabled else None


async def get_settings(ctx: Ctx) -> RenewalSettingsOut:
    row = await _row(ctx.db, ctx.agency_id)
    if row is None:
        return RenewalSettingsOut(enabled=True, lead_days=DEFAULT_LEAD_DAYS, updated_at=None)
    return RenewalSettingsOut(enabled=row.enabled, lead_days=row.lead_days, updated_at=row.updated_at)


async def save_settings(ctx: Ctx, body: RenewalSettingsIn) -> RenewalSettingsOut:
    days = body.lead_days
    if days is None or not LEAD_DAYS[0] <= days <= LEAD_DAYS[1]:
        raise invalid("lead_days", LEAD_DAYS_MESSAGE, days)
    current = await get_settings(ctx)
    if (current.enabled, current.lead_days) != (body.enabled, days) or current.updated_at is None:
        await ctx.db.execute(
            pg_insert(RenewalSettings)
            .values(agency_id=ctx.agency_id, enabled=body.enabled, lead_days=days, updated_by=ctx.user_id)
            .on_conflict_do_update(
                index_elements=["agency_id"],
                set_={
                    "enabled": body.enabled,
                    "lead_days": days,
                    "updated_by": ctx.user_id,
                    "updated_at": func.now(),
                },
            )
        )
        await audit(
            ctx.db,
            agency_id=ctx.agency_id,
            actor_user_id=ctx.user_id,
            action="renewal.settings",
            outcome="allowed",
            target_type="agency",
            target_id=str(ctx.agency_id),
            metadata={"enabled": body.enabled, "lead_days": days},
        )
    return await get_settings(ctx)
```

Append to `backend/app/move_out/router.py`:

```python


@router.get("/renewal-settings", response_model=RenewalSettingsOut)
async def get_renewal_settings(ctx: Ctx = Depends(_manage)) -> RenewalSettingsOut:
    return await renewal_settings.get_settings(ctx)


@router.put("/renewal-settings", response_model=RenewalSettingsOut, dependencies=WRITE_LIMIT)
async def save_renewal_settings(
    body: RenewalSettingsIn, ctx: Ctx = Depends(_manage)
) -> RenewalSettingsOut:
    out = await renewal_settings.save_settings(ctx, body)
    await ctx.db.commit()
    return out
```

and add `RenewalSettingsIn, RenewalSettingsOut,` to the router's schema import list. Import `app.move_out.notify` in `app/main.py` beside the other notification composer imports (search `import app.rent.notify` or `from app.rent import notify`; add the same line for `app.move_out`) so the composers are registered at start-up.

- [ ] **Step 5: Run the tests and the gate**

Run: `cd backend && uv run pytest -q tests/integration/test_move_out_notifications.py tests/integration/test_renewal_settings_api.py tests/integration/test_notifications_api.py tests/isolation/test_isolation_matrix.py`
Expected: PASS. Then the backend gate.

- [ ] **Step 6: Commit**

```bash
git add backend/app/move_out backend/app/notifications backend/app/main.py backend/tests
git commit -m "feat(api): tenancy notifications for notices and deposit returns; renewal reminder settings" --trailer "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task B-7: Daily jobs, erasure, CLI output, regenerated client types

The `move-out` family archives tenancies 180 days after their last day, blanks forwarding addresses 365 days after it and blanks move-out, notice and deduction text 6 years after the end (D16, D13, D19). The `renewal-reminders` family sends the reminders of D6 and D7 with the emails after each workspace commits (as 6b). Erasure blanks forwarding addresses (D21). The client types are regenerated.

**Files:**

- Create: `backend/app/move_out/daily.py`
- Create: `backend/app/move_out/reminders.py`
- Modify: `backend/app/cli.py`
- Modify: `backend/app/people/erasure.py`
- Modify: `backend/tests/integration/test_cli.py` (if it pins the output keys)
- Create: `backend/tests/integration/test_move_out_job.py`
- Create: `backend/tests/integration/test_renewal_reminders_job.py`
- Generated: `frontend/openapi.json`, `frontend/src/api/schema.d.ts`, `public-site/src/api/schema.d.ts`

**Interfaces:**

- Consumes: `app.core.maintenance.each_agency`, `raise_if_failed`; `app.cases.retention._audit_counts`, `_cutoff`; `app.move_out.archive.archive_row`; `app.move_out.settings.lead_days_for`; `app.move_out.notify`; `app.notifications.service.notify_in`, `deliver_in`.
- Produces: `app.move_out.daily.MoveOutJob` (`archived`, `forwarding_blanked`, `purged`), `move_out_agency(db, agency_id, *, now, archive_days, forwarding_days, years) -> MoveOutJob`, `run_move_out(engine, *, archive_days, forwarding_days, years, now=None) -> MoveOutJob`; `app.move_out.reminders.RenewalJob` (`sent`, `emails_failed`), `remind_agency(db, agency_id, *, now) -> AgencyRenewals`, `run_renewal_reminders(engine, sender, app_url, *, now=None) -> RenewalJob`; CLI keys of the overview.

- [ ] **Step 1: Write the failing tests**

Create `backend/tests/integration/test_move_out_job.py`:

```python
from datetime import UTC, date, datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.move_out.daily import move_out_agency
from tests.factories import (
    add_tenancy_tenant,
    create_agency,
    create_deposit,
    create_deposit_deduction,
    create_membership,
    create_move_out,
    create_notice,
    create_property,
    create_tenancy,
    create_user,
)

pytestmark = pytest.mark.integration


async def _set_end(engine: AsyncEngine, agency: UUID, tenancy: UUID, ended_on: date) -> None:
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        await conn.execute(
            text("UPDATE tenancies SET start_date = :s, ended_on = :e WHERE id = :t"),
            {"s": ended_on - timedelta(days=365), "e": ended_on, "t": tenancy},
        )


async def _row(engine: AsyncEngine, agency: UUID, sql: str, **params: object) -> tuple:  # type: ignore[type-arg]
    async with engine.connect() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, false)"), {"a": str(agency)})
        return tuple((await conn.execute(text(sql), params)).one())


async def _run(app_engine: AsyncEngine, agency: UUID, now: datetime):  # type: ignore[no-untyped-def]
    async with AsyncSession(app_engine) as db, db.begin():
        return await move_out_agency(
            db, agency, now=now, archive_days=180, forwarding_days=365, years=6
        )


async def test_archive_forwarding_and_retention_run_once(
    migrator_engine: AsyncEngine, app_engine: AsyncEngine
) -> None:
    agency = await create_agency(migrator_engine)
    staff = await create_user(migrator_engine)
    tenant = await create_user(migrator_engine)
    await create_membership(migrator_engine, agency, tenant, "tenant")
    tenancy = await create_tenancy(
        migrator_engine, agency, await create_property(migrator_engine, agency), status="ended"
    )
    await add_tenancy_tenant(migrator_engine, agency, tenancy, user_id=tenant, is_lead=True)
    ended_on = date(2020, 1, 31)
    await _set_end(migrator_engine, agency, tenancy, ended_on)
    deposit = await create_deposit(migrator_engine, agency, tenancy, staff, received_on=ended_on - timedelta(days=365))
    await create_deposit_deduction(migrator_engine, agency, tenancy, deposit, staff)
    await create_notice(migrator_engine, agency, tenancy, staff, given_on=ended_on - timedelta(days=30), last_day=ended_on, note="Given at the office")
    await create_move_out(migrator_engine, agency, tenancy, staff, forwarding_address="1 New Road", note="Keys late")

    # 200 days after the end: archived and the address kept.
    first = await _run(app_engine, agency, datetime(2020, 8, 18, 12, tzinfo=UTC))
    assert (first.archived, first.forwarding_blanked, first.purged) == (1, 0, 0)
    # 400 days after: the address is blanked.
    second = await _run(app_engine, agency, datetime(2021, 3, 6, 12, tzinfo=UTC))
    assert (second.archived, second.forwarding_blanked) == (0, 1)
    # Over 6 years after: notes, notice notes and deduction text are blanked.
    third = await _run(app_engine, agency, datetime(2026, 3, 1, 12, tzinfo=UTC))
    assert third.purged == 1
    assert await _row(migrator_engine, agency, "SELECT note, forwarding_address FROM move_outs WHERE tenancy_id = :t", t=tenancy) == ("", "")
    assert await _row(migrator_engine, agency, "SELECT note FROM tenancy_notices WHERE tenancy_id = :t", t=tenancy) == ("",)
    assert await _row(migrator_engine, agency, "SELECT description FROM deposit_deductions WHERE tenancy_id = :t", t=tenancy) == ("",)
    again = await _run(app_engine, agency, datetime(2026, 3, 1, 12, tzinfo=UTC))
    assert (again.archived, again.forwarding_blanked, again.purged) == (0, 0, 0)
```

Create `backend/tests/integration/test_renewal_reminders_job.py`:

```python
from datetime import UTC, date, datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.move_out.reminders import remind_agency
from tests.factories import (
    add_tenancy_tenant,
    create_agency,
    create_landlord_link,
    create_membership,
    create_property,
    create_tenancy,
    create_user,
)

pytestmark = pytest.mark.integration
NOW = datetime(2027, 3, 1, 12, tzinfo=UTC)
TODAY = date(2027, 3, 1)


async def _count(engine: AsyncEngine, agency: UUID, sql: str) -> int:
    async with engine.connect() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, false)"), {"a": str(agency)})
        return int((await conn.execute(text(sql))).scalar_one())


async def _world(engine: AsyncEngine, end_date: date) -> dict[str, UUID]:
    agency = await create_agency(engine)
    admin = await create_user(engine)
    await create_membership(engine, agency, admin, "agency_admin")
    landlord = await create_user(engine)
    await create_membership(engine, agency, landlord, "landlord")
    tenant = await create_user(engine)
    await create_membership(engine, agency, tenant, "tenant")
    prop = await create_property(engine, agency)
    await create_landlord_link(engine, agency, prop, landlord)
    tenancy = await create_tenancy(
        engine, agency, prop, status="active", start_date=end_date - timedelta(days=364), end_date=end_date
    )
    await add_tenancy_tenant(engine, agency, tenancy, user_id=tenant, is_lead=True)
    return {"agency": agency, "tenancy": tenancy, "tenant": tenant, "landlord": landlord, "admin": admin}


async def _remind(app_engine: AsyncEngine, agency: UUID, now: datetime = NOW):  # type: ignore[no-untyped-def]
    async with AsyncSession(app_engine) as db, db.begin():
        return await remind_agency(db, agency, now=now)


async def test_a_reminder_inside_the_window_reaches_everyone_once(
    migrator_engine: AsyncEngine, app_engine: AsyncEngine
) -> None:
    w = await _world(migrator_engine, TODAY + timedelta(days=60))
    first = await _remind(app_engine, w["agency"])
    assert first.sent == 1 and len(first.pending) == 3  # admin, landlord, tenant
    assert await _count(migrator_engine, w["agency"], "SELECT count(*) FROM notifications WHERE type = 'tenancy.renewal_due_tenant'") == 1
    assert await _count(migrator_engine, w["agency"], "SELECT count(*) FROM notifications WHERE type = 'tenancy.renewal_due'") == 2
    again = await _remind(app_engine, w["agency"])
    assert again.sent == 0 and again.pending == []


@pytest.mark.parametrize("days", [61, -1])
async def test_no_reminder_outside_the_window(
    migrator_engine: AsyncEngine, app_engine: AsyncEngine, days: int
) -> None:
    w = await _world(migrator_engine, TODAY + timedelta(days=days))
    assert (await _remind(app_engine, w["agency"])).sent == 0


async def test_a_decision_or_the_off_switch_stops_the_reminder(
    migrator_engine: AsyncEngine, app_engine: AsyncEngine
) -> None:
    w = await _world(migrator_engine, TODAY + timedelta(days=30))
    async with migrator_engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(w["agency"])})
        await conn.execute(
            text("UPDATE tenancies SET ended_on = end_date, end_reason = 'notice_given' WHERE id = :t"),
            {"t": w["tenancy"]},
        )
    assert (await _remind(app_engine, w["agency"])).sent == 0

    other = await _world(migrator_engine, TODAY + timedelta(days=30))
    async with migrator_engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(other["agency"])})
        await conn.execute(
            text("INSERT INTO renewal_settings (agency_id, enabled, lead_days, updated_by) VALUES (:a, false, 60, :u)"),
            {"a": other["agency"], "u": other["admin"]},
        )
    assert (await _remind(app_engine, other["agency"])).sent == 0
```

- [ ] **Step 2: Run them and see them fail**

Run: `cd backend && uv run pytest -q tests/integration/test_move_out_job.py tests/integration/test_renewal_reminders_job.py`
Expected: FAIL (`ModuleNotFoundError: app.move_out.daily`).

- [ ] **Step 3: The move-out family**

Create `backend/app/move_out/daily.py`:

```python
"""The `move-out` family of the daily `purge-applications` job (spec 9, D13, D16, D19), one
transaction per workspace, after the rent families:

1. Archive: an ended tenancy whose last day is more than `archive_days` ago is archived as a
   person would (tenant memberships without another current tenancy are removed).
2. Forwarding addresses: blanked once the tenancy's last day is more than `forwarding_days`
   ago (ended tenancies only).
3. Retention: once the tenancy ended more than `years` ago, the move-out record's notes, keys
   note and meter readings, the notices' notes and withdrawal reasons and the deposit
   deductions' descriptions and reasons are blanked; dates, amounts and rows stay.

Each tenancy is locked in the house order (property, tenancy) and re-read first, so running
twice changes nothing. Audit rows hold counts only."""

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.cases.retention import _audit_counts, _cutoff
from app.core.db import set_db_scope
from app.core.maintenance import each_agency, raise_if_failed
from app.move_out.archive import archive_row
from app.move_out.models import DepositDeduction, MoveOut, TenancyNotice
from app.properties.repository import lock_property
from app.tenancies import repository as repo
from app.tenancies.models import Tenancy
from app.viewings.rules import london_today


@dataclass
class MoveOutJob:
    archived: int = 0
    forwarding_blanked: int = 0
    purged: int = 0

    def add(self, other: "MoveOutJob") -> None:
        self.archived += other.archived
        self.forwarding_blanked += other.forwarding_blanked
        self.purged += other.purged


async def _archive(db: AsyncSession, agency_id: UUID, before: date) -> int:
    due = await db.execute(
        select(Tenancy.id, Tenancy.property_id)
        .where(
            Tenancy.agency_id == agency_id,
            Tenancy.status == "ended",
            Tenancy.archived_at.is_(None),
            Tenancy.ended_on < before,
        )
        .order_by(Tenancy.property_id, Tenancy.id)
    )
    done = 0
    for tenancy_id, property_id in due.all():
        await lock_property(db, property_id)
        row = await repo.get_tenancy(db, tenancy_id, for_update=True)
        if row is None or row.status != "ended" or row.archived_at is not None:
            continue
        if row.ended_on is None or row.ended_on >= before:  # pragma: no cover - re-read
            continue
        await archive_row(db, row, actor=None)
        done += 1
    return done


async def _blank_forwarding(db: AsyncSession, agency_id: UUID, before: date) -> int:
    ended = select(Tenancy.id).where(
        Tenancy.agency_id == agency_id, Tenancy.status == "ended", Tenancy.ended_on < before
    )
    rows = await db.execute(
        update(MoveOut)
        .where(
            MoveOut.agency_id == agency_id,
            MoveOut.tenancy_id.in_(ended),
            MoveOut.forwarding_address != "",
            MoveOut.purged_at.is_(None),
        )
        .values(
            forwarding_address="",
            forwarding_given_on=None,
            forwarding_given_by=None,
            forwarding_blanked_at=func.now(),
        )
        .returning(MoveOut.id)
    )
    return len(rows.all())


async def _purge(db: AsyncSession, agency_id: UUID, before: date) -> int:
    ended = select(Tenancy.id).where(
        Tenancy.agency_id == agency_id, Tenancy.status == "ended", Tenancy.ended_on < before
    )
    moved = await db.execute(
        update(MoveOut)
        .where(MoveOut.tenancy_id.in_(ended), MoveOut.purged_at.is_(None))
        .values(
            keys_note="",
            meter_readings="",
            note="",
            forwarding_address="",
            forwarding_given_on=None,
            forwarding_given_by=None,
            purged_at=func.now(),
        )
        .returning(MoveOut.id)
    )
    await db.execute(
        update(TenancyNotice)
        .where(TenancyNotice.tenancy_id.in_(ended), TenancyNotice.purged_at.is_(None))
        .values(note="", withdrawal_reason="", purged_at=func.now())
    )
    await db.execute(
        update(DepositDeduction)
        .where(DepositDeduction.tenancy_id.in_(ended), DepositDeduction.purged_at.is_(None))
        .values(description="", reversal_reason="", purged_at=func.now())
    )
    return len(moved.all())


async def move_out_agency(
    db: AsyncSession,
    agency_id: UUID,
    *,
    now: datetime,
    archive_days: int,
    forwarding_days: int,
    years: int,
) -> MoveOutJob:
    await set_db_scope(db, agency_id=agency_id)
    today = london_today(now)
    out = MoveOutJob(
        archived=await _archive(db, agency_id, today - timedelta(days=archive_days)),
        forwarding_blanked=await _blank_forwarding(
            db, agency_id, today - timedelta(days=forwarding_days)
        ),
        purged=await _purge(db, agency_id, _cutoff(now, years)),
    )
    if out.archived or out.forwarding_blanked or out.purged:
        await _audit_counts(
            db,
            agency_id,
            "move_out.purge",
            tenancies_archived=out.archived,
            forwarding_addresses_blanked=out.forwarding_blanked,
            move_outs_purged=out.purged,
        )
    return out


async def run_move_out(
    engine: AsyncEngine,
    *,
    archive_days: int,
    forwarding_days: int,
    years: int,
    now: datetime | None = None,
) -> MoveOutJob:
    moment = now or datetime.now(UTC)

    async def work(db: AsyncSession, agency_id: UUID) -> MoveOutJob:
        return await move_out_agency(
            db,
            agency_id,
            now=moment,
            archive_days=archive_days,
            forwarding_days=forwarding_days,
            years=years,
        )

    done, failed = await each_agency(engine, "move-out", work)
    total = MoveOutJob()
    for _, result in done:
        total.add(result)
    raise_if_failed("move-out", total, failed)
    return total
```

Check `_cutoff(now, years)`'s built signature in `app/cases/retention.py` (it may take `today` or return a `datetime`); the comparison `Tenancy.ended_on < before` needs a `date`, so convert with `.date()` or `london_today(...)` if it returns a `datetime`. A purged notice with a withdrawal (reason blank) satisfies `tenancy_notices_withdrawal` because `purged_at` is set in the same statement.

- [ ] **Step 4: The renewal-reminders family**

Create `backend/app/move_out/reminders.py`:

```python
"""The `renewal-reminders` family of the daily job (spec 9, D5 to D7), after the rent
families. For each workspace with reminders on: every active, not archived tenancy with a fixed
end date inside the window [today, today + lead days], no scheduled end and no open renewal,
gets one reminder per end date (`renewal_reminders`, unique on tenancy and end date): the
managing side and the landlords (agency workspace) `tenancy.renewal_due`, the current tenants
`tenancy.renewal_due_tenant`, in the app and by email. Emails go after the workspace's
transaction commits, as 6b."""

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import exists, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession
from sqlalchemy.orm import aliased

from app.access.models import Agency
from app.cases.retention import _audit_counts
from app.core.db import set_db_scope
from app.core.email import EmailSender
from app.core.maintenance import each_agency, raise_if_failed
from app.move_out import notify
from app.move_out.models import RenewalReminder
from app.move_out.settings import lead_days_for
from app.notifications.service import PendingEmail, deliver_in, notify_in
from app.rent.notify import current_tenants
from app.tenancies.models import Tenancy
from app.viewings.rules import london_today


@dataclass
class RenewalJob:
    sent: int = 0
    emails_failed: int = 0

    def add(self, other: "RenewalJob") -> None:
        self.sent += other.sent
        self.emails_failed += other.emails_failed


@dataclass
class AgencyRenewals:
    sent: int = 0
    pending: list[PendingEmail] = field(default_factory=list)


async def remind_agency(db: AsyncSession, agency_id: UUID, *, now: datetime) -> AgencyRenewals:
    await set_db_scope(db, agency_id=agency_id)
    out = AgencyRenewals()
    lead = await lead_days_for(db, agency_id)
    if lead is None:
        return out
    today = london_today(now)
    renewal = aliased(Tenancy)
    open_renewal = exists().where(
        renewal.renews_tenancy_id == Tenancy.id, renewal.status != "cancelled"
    )
    already = exists().where(
        RenewalReminder.tenancy_id == Tenancy.id, RenewalReminder.end_date == Tenancy.end_date
    )
    due = await db.execute(
        select(Tenancy.id, Tenancy.end_date)
        .where(
            Tenancy.agency_id == agency_id,
            Tenancy.status == "active",
            Tenancy.archived_at.is_(None),
            Tenancy.ended_on.is_(None),
            Tenancy.end_date.is_not(None),
            Tenancy.end_date >= today,
            Tenancy.end_date <= today + timedelta(days=lead),
            ~open_renewal,
            ~already,
        )
        .order_by(Tenancy.id)
    )
    kind = (await db.execute(select(Agency.kind).where(Agency.id == agency_id))).scalar_one()
    for tenancy_id, end_date in due.all():
        tenants = await current_tenants(db, agency_id, tenancy_id)
        others = await notify.managers(db, agency_id)
        if kind == "agency":
            others += await notify.landlords(db, tenancy_id)
        recipients = len(set(tenants) | set(others))
        recorded = await db.execute(
            pg_insert(RenewalReminder)
            .values(
                agency_id=agency_id,
                tenancy_id=tenancy_id,
                end_date=end_date,
                recipients=min(recipients, 32767),
            )
            .on_conflict_do_nothing(index_elements=["tenancy_id", "end_date"])
            .returning(RenewalReminder.id)
        )
        if recorded.first() is None:  # another run got there
            continue
        out.sent += 1
        out.pending += await notify_in(
            db, agency_id, others, notify.RENEWAL_DUE, notify.CATEGORY, notify.TARGET, tenancy_id
        )
        out.pending += await notify_in(
            db,
            agency_id,
            tenants,
            notify.RENEWAL_DUE_TENANT,
            notify.CATEGORY,
            notify.TARGET,
            tenancy_id,
        )
    if out.sent:
        await _audit_counts(db, agency_id, "renewal.reminders", reminders_sent=out.sent)
    return out


async def run_renewal_reminders(
    engine: AsyncEngine, sender: EmailSender, app_url: str, *, now: datetime | None = None
) -> RenewalJob:
    moment = now or datetime.now(UTC)
    total = RenewalJob()

    async def work(db: AsyncSession, agency_id: UUID) -> AgencyRenewals:
        return await remind_agency(db, agency_id, now=moment)

    async def deliver(agency_id: UUID, result: AgencyRenewals) -> None:
        if result.pending:
            async with AsyncSession(engine) as db:
                total.emails_failed += await deliver_in(db, agency_id, sender, app_url, result.pending)

    done, failed = await each_agency(engine, "renewal-reminders", work, after_commit=deliver)
    for _, result in done:
        total.sent += result.sent
    raise_if_failed("renewal-reminders", total, failed)
    return total
```

The tenancy count in the test (`len(first.pending) == 3`) holds when the agency admin, the landlord and the tenant each get one email job; `notify_in` returns a job for every recipient when `email_to` is None.

- [ ] **Step 5: CLI and erasure**

Edit `backend/app/cli.py`:

Find:

```python
from app.messages.retention import MessagePurge, purge_messages
```

Replace with:

```python
from app.messages.retention import MessagePurge, purge_messages
from app.move_out.daily import MoveOutJob, run_move_out
from app.move_out.reminders import RenewalJob, run_renewal_reminders
```

Find:

```python
        reminders = await _family("rent-reminders", ReminderJob(), failed, reminders_run())
    print(
```

Replace with:

```python
        reminders = await _family("rent-reminders", ReminderJob(), failed, reminders_run())
        # Renewals and move-out (spec 9): after the rent families, so a tenancy is archived
        # only after its last charges exist.
        move_out = await _family(
            "move-out",
            MoveOutJob(),
            failed,
            run_move_out(
                engine,
                archive_days=settings.move_out_archive_days,
                forwarding_days=settings.move_out_forwarding_days,
                years=settings.move_out_retention_years,
            ),
        )

        async def renewals_run() -> RenewalJob:
            sender = email or build_email_sender(settings)
            return await run_renewal_reminders(engine, sender, settings.app_base_url)

        renewals = await _family("renewal-reminders", RenewalJob(), failed, renewals_run())
    print(
```

Find:

```python
                "rent_reminder_emails_failed": reminders.emails_failed,
```

Replace with:

```python
                "rent_reminder_emails_failed": reminders.emails_failed,
                "tenancies_archived": move_out.archived,
                "forwarding_addresses_blanked": move_out.forwarding_blanked,
                "move_outs_purged": move_out.purged,
                "renewal_reminders_sent": renewals.sent,
                "renewal_reminder_emails_failed": renewals.emails_failed,
```

If `tests/integration/test_cli.py` compares the printed keys with a fixed list, add the five keys in the same place.

Edit `backend/app/people/erasure.py`:

Find:

```python
    viewings = await blank_viewing_personal_data(ctx.db, Viewing.requester_user_id == user_id)
```

Replace with:

```python
    viewings = await blank_viewing_personal_data(ctx.db, Viewing.requester_user_id == user_id)
    # Spec 9, D21: a forwarding address given for a tenancy of the person goes now.
    await blank_forwarding_for_person(ctx.db, user_id)
```

and add `from app.move_out.service import blank_forwarding_for_person` to its imports; add a line to the module docstring's field list: `- move-out records of their tenancies: forwarding address -> '' (spec 9, D21).`. Add a test to `backend/tests/integration/test_move_out_api.py`:

```python
async def test_erasing_a_tenant_blanks_the_forwarding_address(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    from tests.factories import create_move_out

    w = await _world(issuer, idp, migrator_engine, tenancy_status="ended")
    await create_move_out(migrator_engine, w["agency"], w["tenancy"], w["staff_user"], forwarding_address=ADDRESS)
    admin = (await client.get("/api/v1/auth/me", headers=w["staff"])).json()  # staff cannot erase
    assert admin  # the erase route needs personal_data.erase: use an agency_admin bearer
```

and complete it with the erase call exactly as `tests/integration/test_people_api.py` erases a person (copy its admin bearer, confirmation body and route), then assert `GET .../move-out` as the admin shows `forwarding.address == ""`.

- [ ] **Step 6: Run the tests, regenerate the client types, run the gate**

Run: `cd backend && uv run pytest -q tests/integration/test_move_out_job.py tests/integration/test_renewal_reminders_job.py tests/integration/test_cli.py tests/integration/test_move_out_api.py`
Expected: PASS.

Run: `(cd backend && uv run python -m app.cli export-openapi --out ../frontend/openapi.json) && (cd frontend && export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH" && npm run gen:api) && (cd public-site && export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH" && npm run gen:api)`
Expected: the three generated files change; `git diff --stat` shows only them besides the code.

Then the backend gate and `cd frontend && npm run typecheck` (the frontend still compiles: new fields are additions; if a fixture of type `TenancyOut` or `TenancyListItem` now misses required fields, add them in `frontend/src/test/fixtures.ts` with `renews_tenancy_id: null, renewal_tenancy_id: null, renewal_state: "none", archived_at: null, can_archive: false, can_renew: true` and `archived: false`).

- [ ] **Step 7: Commit**

```bash
git add backend frontend/openapi.json frontend/src/api/schema.d.ts frontend/src/test/fixtures.ts public-site/src/api/schema.d.ts
git commit -m "feat(jobs): archive, forwarding and retention purge, renewal reminders; erasure; client types" --trailer "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```
