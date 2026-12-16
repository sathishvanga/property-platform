# Agreements (Sub-project 4) Part 01: Schema, Storage, Scanning and Email

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Read `2026-12-16-agreements-00-overview.md` first: its Global Constraints, owner decisions, plan-writer notes and shared contracts apply to every task here.

**Spec:** `docs/superpowers/specs/2026-12-13-agreements-design.md` (binding).

### Task B-1: Migration 0015, models, permissions and the cancelled tenancy status

The whole schema of sub-project 4 in one migration (shared contracts, "Database"), the ORM models, the four permissions (ids 27 to 30) and their role grants, and the test factories every later task uses. Existing draft tenancies get an agreement in the migration (plan-writer note 9). The test factory `create_tenancy` now also writes the draft's agreement, as the app will from B-4; `delete_draft` therefore deletes that untouched agreement with the draft (replaced in B-3). The permission literals in four existing tests change with the seed.

**Files:**

- Create: `backend/app/agreements/__init__.py`
- Create: `backend/app/agreements/models.py`
- Modify: `backend/app/models_registry.py`
- Modify: `backend/app/tenancies/models.py`
- Modify: `backend/app/tenancies/service.py`
- Create: `backend/migrations/versions/0015_agreements.py`
- Modify: `backend/tests/factories.py`
- Modify: `backend/tests/integration/test_access_schema.py`
- Create: `backend/tests/integration/test_agreements_schema.py`
- Modify: `backend/tests/integration/test_auth_routes.py`
- Modify: `backend/tests/integration/test_reference_data.py`
- Modify: `backend/tests/integration/test_tenancies_api.py`
- Modify: `backend/tests/isolation/test_isolation_matrix.py`

**Interfaces:**

- `app.agreements.models`: `Agreement`, `AgreementSigner`, `AgreementFile`, `AgreementEvent`, `NotificationLog`; `AGREEMENT_STATUSES`, `CLOSED_STATUSES`, `RELEASED_STATUSES`, `DOCUMENT_TYPES`, `FILE_KINDS`, `SCAN_STATUSES`, `PARTIES`, `SIGNER_STATUSES`.
- `app.tenancies.models`: `TENANCY_STATUSES` gains `cancelled`; `Tenancy.cancelled_at`, `Tenancy.cancelled_by`.
- `tests.factories`: `create_tenancy(..., approval_required=False)` writes the draft's agreement; `set_agreement_state(engine, agency_id, tenancy_id, status, *, actor=None, landlord_signers=()) -> dict` (keys `agreement`, `unsigned`, `signers`, `signed`, `executed`); `complete_agreement(engine, agency_id, tenancy_id)`.

- [ ] **Step 1: Write the tests**

Diff for `backend/tests/factories.py`:

````diff
diff --git a/backend/tests/factories.py b/backend/tests/factories.py
index 97fa181..3d800e7 100644
--- a/backend/tests/factories.py
+++ b/backend/tests/factories.py
@@ -191,11 +191,12 @@ async def create_tenancy(
     rent_frequency: str = "monthly",
     notice_period_days: int = 30,
     application_id: UUID | None = None,
+    approval_required: bool = False,
 ) -> UUID:
     start = start_date or date.today()
     async with engine.begin() as conn:
         await _scoped(conn, agency_id)
-        return (
+        tenancy_id: UUID = (
             await conn.execute(
                 text(
                     "INSERT INTO tenancies (agency_id, property_id, application_id, status, "
@@ -218,6 +219,16 @@ async def create_tenancy(
                 },
             )
         ).scalar_one()
+        if status == "draft":  # as the app does: every draft has its agreement
+            await conn.execute(
+                text(
+                    "INSERT INTO agreements (agency_id, tenancy_id, jurisdiction, "
+                    "landlord_approval_required) SELECT :a, :t, p.jurisdiction, :req "
+                    "FROM properties p WHERE p.id = :p"
+                ),
+                {"a": agency_id, "t": tenancy_id, "p": property_id, "req": approval_required},
+            )
+        return tenancy_id
 
 
 async def add_tenancy_tenant(
@@ -630,3 +641,195 @@ async def create_viewing(
             )
         ).scalar_one()
     return viewing_id
+
+
+AGREEMENT_ORDER = (
+    "awaiting_agency_upload",
+    "agency_draft_uploaded",
+    "awaiting_tenant_signature",
+    "signed_document_received",
+    "under_agency_review",
+    "awaiting_other_signature",
+    "completed",
+)
+PDF_BYTES = b"%PDF-1.7\n% test agreement\n"
+
+
+async def _insert_agreement_file(
+    conn: AsyncConnection,
+    agency_id: UUID,
+    agreement_id: UUID,
+    actor: UUID,
+    kind: str,
+    *,
+    version: int = 1,
+    signer_id: UUID | None = None,
+    against: UUID | None = None,
+    scan_status: str = "clean",
+) -> UUID:
+    file_id = uuid.uuid4()
+    await conn.execute(
+        text(
+            "INSERT INTO agreement_files (id, agency_id, agreement_id, kind, version_no, "
+            "signed_against_file_id, signer_id, uploaded_by, object_key, display_filename, "
+            "content_type, size_bytes, sha256, scan_status) VALUES (:id, :a, :ag, :k, :v, "
+            ":against, :signer, :by, :key, :name, 'application/pdf', :size, :sha, :scan)"
+        ),
+        {
+            "id": file_id,
+            "a": agency_id,
+            "ag": agreement_id,
+            "k": kind,
+            "v": version,
+            "against": against,
+            "signer": signer_id,
+            "by": actor,
+            "key": f"agreements/{agency_id}/{agreement_id}/{file_id}",
+            "name": f"{kind}.pdf",
+            "size": len(PDF_BYTES),
+            "sha": "0" * 64,
+            "scan": scan_status,
+        },
+    )
+    return file_id
+
+
+async def set_agreement_state(
+    engine: AsyncEngine,
+    agency_id: UUID,
+    tenancy_id: UUID,
+    status: str,
+    *,
+    actor: UUID | None = None,
+    landlord_signers: tuple[UUID, ...] = (),
+) -> dict[str, Any]:
+    """Bring the tenancy's open agreement (from awaiting_agency_upload) to `status` by writing
+    its rows directly (test shortcut): an unsigned file once uploaded; one signer per tenancy
+    tenant (plus `landlord_signers`) once released; signed copies once received (accepted from
+    awaiting_other_signature on, where the landlords' copies stay received); the executed copy
+    when completed. Returns the ids written."""
+    actor = actor or await create_user(engine)
+    step = AGREEMENT_ORDER.index(status)
+    out: dict[str, Any] = {"signers": [], "signed": []}
+    async with engine.begin() as conn:
+        await _scoped(conn, agency_id)
+        agreement_id = (
+            await conn.execute(
+                text("SELECT id FROM agreements WHERE tenancy_id = :t AND status <> 'cancelled'"),
+                {"t": tenancy_id},
+            )
+        ).scalar_one()
+        out["agreement"] = agreement_id
+        if step >= 1:
+            out["unsigned"] = await _insert_agreement_file(
+                conn, agency_id, agreement_id, actor, "unsigned"
+            )
+            await conn.execute(
+                text(
+                    "UPDATE agreements SET title = 'Assured shorthold tenancy', "
+                    "document_type = 'tenancy_agreement', responsibility_confirmed_at = now(), "
+                    "responsibility_confirmed_by = :u, status = 'agency_draft_uploaded', "
+                    "landlord_approved_at = CASE WHEN landlord_approval_required AND :rel "
+                    "THEN now() END, landlord_approved_by = CASE WHEN "
+                    "landlord_approval_required AND :rel THEN CAST(:u AS uuid) END "
+                    "WHERE id = :ag"
+                ),
+                {"u": actor, "ag": agreement_id, "rel": step >= 2},
+            )
+        if step >= 2:
+            tenants = (
+                await conn.execute(
+                    text(
+                        "SELECT id, user_id FROM tenancy_tenants WHERE tenancy_id = :t "
+                        "ORDER BY created_at, id"
+                    ),
+                    {"t": tenancy_id},
+                )
+            ).all()
+            parties = [("tenant", tid, uid) for tid, uid in tenants]
+            parties += [("landlord", None, uid) for uid in landlord_signers]
+            for party, tenant_id, user_id in parties:
+                signer = (
+                    await conn.execute(
+                        text(
+                            "INSERT INTO agreement_signers (agency_id, agreement_id, party, "
+                            "tenancy_tenant_id, user_id) VALUES (:a, :ag, :p, :tt, :u) "
+                            "RETURNING id"
+                        ),
+                        {
+                            "a": agency_id,
+                            "ag": agreement_id,
+                            "p": party,
+                            "tt": tenant_id,
+                            "u": user_id,
+                        },
+                    )
+                ).scalar_one()
+                out["signers"].append(signer)
+                if step >= 3:
+                    signed = await _insert_agreement_file(
+                        conn,
+                        agency_id,
+                        agreement_id,
+                        actor,
+                        "signed",
+                        version=len(out["signed"]) + 1,
+                        signer_id=signer,
+                        against=out["unsigned"],
+                    )
+                    out["signed"].append(signed)
+                    accepted = step >= 5 and party == "tenant" or step >= 6
+                    await conn.execute(
+                        text(
+                            "UPDATE agreement_signers SET current_file_id = :f, status = :s, "
+                            "accepted_at = CASE WHEN :acc THEN now() END, accepted_by = CASE "
+                            "WHEN :acc THEN CAST(:u AS uuid) END WHERE id = :id"
+                        ),
+                        {
+                            "f": signed,
+                            "s": "accepted" if accepted else "received",
+                            "acc": accepted,
+                            "u": actor,
+                            "id": signer,
+                        },
+                    )
+            await conn.execute(
+                text(
+                    "UPDATE agreements SET status = :s, released_at = now(), released_by = :u "
+                    "WHERE id = :ag"
+                ),
+                {
+                    "s": status if step < 6 else "awaiting_other_signature",
+                    "u": actor,
+                    "ag": agreement_id,
+                },
+            )
+        if step >= 6:
+            out["executed"] = await _insert_agreement_file(
+                conn, agency_id, agreement_id, actor, "executed"
+            )
+            await conn.execute(
+                text(
+                    "UPDATE agreements SET status = 'completed', completed_at = now(), "
+                    "executed_file_id = :f WHERE id = :ag"
+                ),
+                {"f": out["executed"], "ag": agreement_id},
+            )
+    return out
+
+
+async def complete_agreement(engine: AsyncEngine, agency_id: UUID, tenancy_id: UUID) -> None:
+    """Make the draft's agreement completed so the tenancy can be activated (test shortcut).
+    Does nothing for a tenancy without an open agreement (one that is not a draft)."""
+    async with engine.connect() as conn:
+        open_one = (
+            await conn.execute(
+                text(
+                    "SELECT count(*) FROM agreements WHERE tenancy_id = :t "
+                    "AND status = 'awaiting_agency_upload'"
+                ),
+                {"t": tenancy_id},
+            )
+        ).scalar_one()
+    if open_one:
+        await set_agreement_state(engine, agency_id, tenancy_id, "completed")
````

Diff for `backend/tests/integration/test_access_schema.py`:

````diff
diff --git a/backend/tests/integration/test_access_schema.py b/backend/tests/integration/test_access_schema.py
index 4e9f1b2..799daf8 100644
--- a/backend/tests/integration/test_access_schema.py
+++ b/backend/tests/integration/test_access_schema.py
@@ -53,7 +53,13 @@ async def test_roles_and_permissions_seeded(migrator_engine: AsyncEngine) -> Non
         "staff.remove",
         "staff.view",
     }
-    assert set(tenant_perms) == {"profile.view", "tenancies.view"}
+    # agreements.view and agreements.sign: migration 0015.
+    assert set(tenant_perms) == {
+        "profile.view",
+        "tenancies.view",
+        "agreements.view",
+        "agreements.sign",
+    }
 
 
 async def test_membership_unique_per_agency_user_role(migrator_engine: AsyncEngine) -> None:
````

New file `backend/tests/integration/test_agreements_schema.py`:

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
    create_property,
    create_tenancy,
    create_user,
    set_agreement_state,
)
from tests.rls_helpers import assert_agency_isolated, assert_write_rejected, forced_rls_tables

pytestmark = pytest.mark.integration
BACKEND = Path(__file__).resolve().parents[2]
TABLES = ["agreements", "agreement_signers", "agreement_files", "agreement_events"]


async def _world(engine: AsyncEngine) -> dict[str, UUID]:
    agency = await create_agency(engine)
    prop = await create_property(engine, agency)
    tenancy = await create_tenancy(engine, agency, prop)
    tenant = await create_user(engine)
    await add_tenancy_tenant(engine, agency, tenancy, user_id=tenant, is_lead=True)
    ids = await set_agreement_state(engine, agency, tenancy, "under_agency_review")
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        await conn.execute(
            text(
                "INSERT INTO agreement_events (agency_id, agreement_id, action, reason) "
                "VALUES (:a, :ag, 'request_correction', 'Page 3 is unsigned')"
            ),
            {"a": agency, "ag": ids["agreement"]},
        )
        await conn.execute(
            text(
                "INSERT INTO notification_log (agency_id, recipient_user_id, type, status) "
                "VALUES (:a, :u, 'agreement.released', 'sent')"
            ),
            {"a": agency, "u": tenant},
        )
    return {
        "agency": agency,
        "tenancy": tenancy,
        "tenant": tenant,
        "agreement": ids["agreement"],
        "unsigned": ids["unsigned"],
        "signer": ids["signers"][0],
    }


@pytest.fixture
async def two(migrator_engine: AsyncEngine) -> dict[str, dict[str, UUID]]:
    return {"a": await _world(migrator_engine), "b": await _world(migrator_engine)}


async def _scoped_exec(engine: AsyncEngine, agency: UUID, sql: str, **params: object) -> None:
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        await conn.execute(text(sql), params)


async def test_rls_enabled_and_forced(app_engine: AsyncEngine) -> None:
    tables = [*TABLES, "notification_log"]
    assert await forced_rls_tables(app_engine, tables) == set(tables)


@pytest.mark.parametrize("table", [*TABLES, "notification_log"])
async def test_rows_visible_only_in_own_agency(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]], table: str
) -> None:
    await assert_agency_isolated(
        app_engine, table, owner=two["a"]["agency"], other=two["b"]["agency"]
    )


async def test_insert_with_other_agency_id_rejected(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a, b = two["a"], two["b"]
    await assert_write_rejected(
        app_engine,
        scope=a["agency"],
        sql=(
            "INSERT INTO agreement_events (agency_id, agreement_id, action) "
            "VALUES (:b, :ag, 'release')"
        ),
        params={"b": b["agency"], "ag": b["agreement"]},
    )


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM agreement_files WHERE agreement_id = :ag",
        "DELETE FROM agreement_events WHERE agreement_id = :ag",
        "DELETE FROM agreement_signers WHERE agreement_id = :ag",
        "UPDATE agreement_files SET object_key = 'x' WHERE agreement_id = :ag",
        "UPDATE agreement_files SET sha256 = repeat('a', 64) WHERE agreement_id = :ag",
        "UPDATE agreement_events SET action = 'complete' WHERE agreement_id = :ag",
        "DELETE FROM notification_log WHERE agency_id IS NOT NULL",
    ],
)
async def test_files_and_events_are_immutable_for_the_runtime_role(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]], sql: str
) -> None:
    a = two["a"]
    await assert_write_rejected(
        app_engine,
        scope=a["agency"],
        sql=sql,
        params={"ag": a["agreement"]},
        expect="permission denied",
    )


@pytest.mark.parametrize(
    ("sql", "message"),
    [
        (
            "UPDATE agreement_files SET scan_status = 'infected' WHERE id = :f",
            "scan result is final",
        ),
        (
            "UPDATE agreement_files SET display_filename = 'renamed.pdf' WHERE id = :f",
            "change only at purge",
        ),
        (
            "UPDATE agreement_files SET purged_at = now(), display_filename = 'x.pdf' "
            "WHERE id = :f",
            "only clears",
        ),
        (
            "UPDATE agreement_events SET reason = 'changed' WHERE agreement_id = :ag",
            "append-only",
        ),
    ],
)
async def test_guards_allow_only_the_scan_result_and_the_purge(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]], sql: str, message: str
) -> None:
    a = two["a"]
    await assert_write_rejected(
        app_engine,
        scope=a["agency"],
        sql=sql,
        params={"f": a["unsigned"], "ag": a["agreement"]},
        expect=message,
    )


async def test_the_purge_clears_file_names_and_event_reasons(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    await _scoped_exec(
        app_engine,
        a["agency"],
        "UPDATE agreement_files SET purged_at = now(), display_filename = '', "
        "on_behalf_reason = NULL WHERE agreement_id = :ag",
        ag=a["agreement"],
    )
    await _scoped_exec(
        app_engine,
        a["agency"],
        "UPDATE agreement_events SET reason = NULL WHERE agreement_id = :ag",
        ag=a["agreement"],
    )
    with pytest.raises(IntegrityError, match="purge is final"):
        await _scoped_exec(
            app_engine,
            a["agency"],
            "UPDATE agreement_files SET purged_at = NULL WHERE agreement_id = :ag",
            ag=a["agreement"],
        )


async def test_an_agreement_with_files_cannot_be_deleted(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    await assert_write_rejected(
        app_engine,
        scope=a["agency"],
        sql="DELETE FROM agreements WHERE id = :ag",
        params={"ag": a["agreement"]},
        expect="cannot be deleted",
    )


async def test_one_open_agreement_per_tenancy(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    insert = (
        "INSERT INTO agreements (agency_id, tenancy_id, jurisdiction, "
        "landlord_approval_required) VALUES (:a, :t, 'england', false)"
    )
    with pytest.raises(IntegrityError, match="agreements_one_open_per_tenancy"):
        await _scoped_exec(migrator_engine, a["agency"], insert, a=a["agency"], t=a["tenancy"])
    await _scoped_exec(
        migrator_engine,
        a["agency"],
        "UPDATE agreements SET status = 'cancelled', cancelled_at = now(), "
        "cancel_reason = 'Wrong document' WHERE id = :ag",
        ag=a["agreement"],
    )
    await _scoped_exec(migrator_engine, a["agency"], insert, a=a["agency"], t=a["tenancy"])


@pytest.mark.parametrize(
    ("change", "constraint"),
    [
        ("status = 'unknown'", "agreements_status_check"),
        ("status = 'completed'", "agreements_completed_fields"),
        ("status = 'cancelled'", "agreements_cancel_fields"),
        ("landlord_approved_at = now()", "agreements_approval_fields"),
        ("title = NULL", "agreements_uploaded_fields"),
        ("released_at = NULL", "agreements_released_fields"),
        ("document_type = 'lease'", "agreements_document_type_check"),
    ],
)
async def test_agreement_check_constraints(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]], change: str, constraint: str
) -> None:
    a = two["a"]
    with pytest.raises(IntegrityError, match=constraint):
        await _scoped_exec(
            migrator_engine,
            a["agency"],
            f"UPDATE agreements SET {change} WHERE id = :ag",  # noqa: S608 - test constants
            ag=a["agreement"],
        )


@pytest.mark.parametrize(
    ("change", "constraint"),
    [
        ("status = 'accepted'", "agreement_signers_status_fields"),
        ("status = 'correction_requested'", "agreement_signers_status_fields"),
        ("tenancy_tenant_id = NULL", "agreement_signers_party_fields"),
        ("party = 'other'", "agreement_signers_party_fields"),
    ],
)
async def test_signer_check_constraints(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]], change: str, constraint: str
) -> None:
    a = two["a"]
    with pytest.raises(IntegrityError, match=constraint):
        await _scoped_exec(
            migrator_engine,
            a["agency"],
            f"UPDATE agreement_signers SET {change} WHERE id = :s",  # noqa: S608 - test constants
            s=a["signer"],
        )


async def test_a_draft_tenancy_can_be_cancelled_but_not_reopened(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    agency = await create_agency(migrator_engine)
    tenancy = await create_tenancy(
        migrator_engine, agency, await create_property(migrator_engine, agency)
    )
    with pytest.raises(IntegrityError, match="tenancies_cancelled_fields"):
        await _scoped_exec(
            app_engine, agency, "UPDATE tenancies SET status = 'cancelled' WHERE id = :t", t=tenancy
        )
    await _scoped_exec(
        app_engine,
        agency,
        "UPDATE tenancies SET status = 'cancelled', cancelled_at = now() WHERE id = :t",
        t=tenancy,
    )
    for target in ("draft", "active"):
        await assert_write_rejected(
            app_engine,
            scope=agency,
            sql=f"UPDATE tenancies SET status = '{target}' WHERE id = :t",  # noqa: S608
            params={"t": tenancy},
            expect="Invalid tenancy status change",
        )
    await assert_write_rejected(
        app_engine,
        scope=agency,
        sql="DELETE FROM tenancies WHERE id = :t",
        params={"t": tenancy},
        expect="Only a draft tenancy can be deleted",
    )


async def test_permissions_and_grants_are_seeded(migrator_engine: AsyncEngine) -> None:
    async with migrator_engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT p.id, p.key, array_agg(r.key ORDER BY r.key) FROM permissions p "
                "JOIN role_permissions rp ON rp.permission_id = p.id "
                "JOIN roles r ON r.id = rp.role_id WHERE p.key LIKE 'agreements.%' "
                "GROUP BY p.id, p.key ORDER BY p.id"
            )
        )
        seeded = [(r[0], r[1], r[2]) for r in rows]
    assert seeded == [
        (
            27,
            "agreements.view",
            ["agency_admin", "agency_staff", "applicant", "landlord", "owner_landlord", "tenant"],
        ),
        (28, "agreements.manage", ["agency_admin", "agency_staff", "owner_landlord"]),
        (29, "agreements.approve", ["landlord"]),
        (30, "agreements.sign", ["applicant", "landlord", "owner_landlord", "tenant"]),
    ]


async def test_downgrade_drops_agreements_and_cancelled_drafts_and_upgrade_backfills(
    migrated_db: dict[str, str], migrator_engine: AsyncEngine
) -> None:
    agency = await create_agency(migrator_engine)
    prop = await create_property(migrator_engine, agency)
    cancelled = await create_tenancy(migrator_engine, agency, prop)
    await add_tenancy_tenant(
        migrator_engine, agency, cancelled, invite_full_name="Ivy", invite_email="ivy@example.com"
    )
    await _scoped_exec(
        migrator_engine,
        agency,
        "UPDATE tenancies SET status = 'cancelled', cancelled_at = now() WHERE id = :t",
        t=cancelled,
    )
    draft = await create_tenancy(migrator_engine, agency, prop)
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "migrations"))
    cfg.set_main_option("sqlalchemy.url", migrated_db["migrator"])
    await asyncio.to_thread(command.downgrade, cfg, "0014")
    try:
        async with migrator_engine.connect() as conn:
            table = (await conn.execute(text("SELECT to_regclass('agreements')"))).scalar_one()
            left = (
                (
                    await conn.execute(
                        text("SELECT id FROM tenancies WHERE id IN (:c, :d)"),
                        {"c": cancelled, "d": draft},
                    )
                )
                .scalars()
                .all()
            )
        assert table is None and left == [draft]
    finally:
        await asyncio.to_thread(command.upgrade, cfg, "head")
    async with migrator_engine.connect() as conn:
        backfilled = (
            (
                await conn.execute(
                    text("SELECT status FROM agreements WHERE tenancy_id = :d"), {"d": draft}
                )
            )
            .scalars()
            .all()
        )
    assert backfilled == ["awaiting_agency_upload"]
````

Diff for `backend/tests/integration/test_auth_routes.py`:

````diff
diff --git a/backend/tests/integration/test_auth_routes.py b/backend/tests/integration/test_auth_routes.py
index 0eff1a8..7eec1f2 100644
--- a/backend/tests/integration/test_auth_routes.py
+++ b/backend/tests/integration/test_auth_routes.py
@@ -46,6 +46,9 @@ async def test_invited_landlord_logs_in_and_membership_activates(
     assert body["user"]["full_name"] == "James Anderson"
     assert [m["role"] for m in body["memberships"]] == ["landlord"]
     assert body["permissions"] == [
+        "agreements.approve",
+        "agreements.sign",
+        "agreements.view",
         "applications.decide",
         "applications.view",
         "listings.manage_own",
````

Diff for `backend/tests/integration/test_reference_data.py`:

````diff
diff --git a/backend/tests/integration/test_reference_data.py b/backend/tests/integration/test_reference_data.py
index 3d39357..7b2a8dd 100644
--- a/backend/tests/integration/test_reference_data.py
+++ b/backend/tests/integration/test_reference_data.py
@@ -29,6 +29,8 @@ EXPECTED = {
         "personal_data.erase",
         "viewings.view",
         "viewings.manage",
+        "agreements.view",
+        "agreements.manage",
     },
     "agency_staff": {
         "staff.view",
@@ -44,6 +46,8 @@ EXPECTED = {
         "people.view",
         "viewings.view",
         "viewings.manage",
+        "agreements.view",
+        "agreements.manage",
     },
     # properties.manage_own and listings.manage_own: migration 0012.
     "landlord": {
@@ -56,8 +60,12 @@ EXPECTED = {
         "applications.view",
         "applications.decide",
         "viewings.view",
+        "agreements.view",
+        "agreements.approve",
+        "agreements.sign",
     },
-    "tenant": {"profile.view", "tenancies.view"},
+    # agreements.*: migration 0015.
+    "tenant": {"profile.view", "tenancies.view", "agreements.view", "agreements.sign"},
     # viewings.*: migration 0014.
     "applicant": {
         "profile.view",
@@ -65,6 +73,8 @@ EXPECTED = {
         "applications.apply",
         "viewings.view",
         "viewings.request",
+        "agreements.view",
+        "agreements.sign",
     },
     # agency_admin's grants without staff management, plus workspace.manage (migration 0011).
     "owner_landlord": {
@@ -83,6 +93,9 @@ EXPECTED = {
         "workspace.manage",
         "viewings.view",
         "viewings.manage",
+        "agreements.view",
+        "agreements.manage",
+        "agreements.sign",
     },
     # Migration 0013: the platform operator (never a membership role).
     "platform_operator": {
````

Diff for `backend/tests/integration/test_tenancies_api.py`:

````diff
diff --git a/backend/tests/integration/test_tenancies_api.py b/backend/tests/integration/test_tenancies_api.py
index 2a68cf4..61acdbc 100644
--- a/backend/tests/integration/test_tenancies_api.py
+++ b/backend/tests/integration/test_tenancies_api.py
@@ -715,6 +715,8 @@ async def test_db_trigger_refuses_deleting_non_draft_as_app_user(
     )
     async with app_engine.begin() as conn:
         await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
+        # The draft's untouched agreement goes first (as delete_draft does).
+        await conn.execute(text("DELETE FROM agreements WHERE tenancy_id = :t"), {"t": draft})
         deleted = await conn.execute(text("DELETE FROM tenancies WHERE id = :t"), {"t": draft})
     assert deleted.rowcount == 1
 
````

Diff for `backend/tests/isolation/test_isolation_matrix.py`:

````diff
diff --git a/backend/tests/isolation/test_isolation_matrix.py b/backend/tests/isolation/test_isolation_matrix.py
index d313074..0d62f49 100644
--- a/backend/tests/isolation/test_isolation_matrix.py
+++ b/backend/tests/isolation/test_isolation_matrix.py
@@ -640,6 +640,8 @@ EXPECTED_LETTINGS_PERMISSIONS = {
         "personal_data.erase",
         "viewings.view",
         "viewings.manage",
+        "agreements.view",
+        "agreements.manage",
     },
     "agency_staff": {
         "properties.view",
@@ -653,6 +655,8 @@ EXPECTED_LETTINGS_PERMISSIONS = {
         "people.view",
         "viewings.view",
         "viewings.manage",
+        "agreements.view",
+        "agreements.manage",
     },
     # The two `_own` permissions: migration 0012. Owners never hold them.
     "landlord": {
@@ -664,9 +668,19 @@ EXPECTED_LETTINGS_PERMISSIONS = {
         "applications.view",
         "applications.decide",
         "viewings.view",  # read only (viewings spec D7)
+        "agreements.view",
+        "agreements.approve",
+        "agreements.sign",
+    },
+    "tenant": {"tenancies.view", "agreements.view", "agreements.sign"},
+    "applicant": {
+        "applications.view",
+        "applications.apply",
+        "viewings.view",
+        "viewings.request",
+        "agreements.view",
+        "agreements.sign",
     },
-    "tenant": {"tenancies.view"},
-    "applicant": {"applications.view", "applications.apply", "viewings.view", "viewings.request"},
     # agency_admin's lettings permissions; never properties.set_approval (migration 0011).
     "owner_landlord": {
         "properties.view",
@@ -681,6 +695,9 @@ EXPECTED_LETTINGS_PERMISSIONS = {
         "personal_data.erase",
         "viewings.view",
         "viewings.manage",
+        "agreements.view",
+        "agreements.manage",
+        "agreements.sign",
     },
 }
 LETTINGS_PERMISSIONS = {p for perms in EXPECTED_LETTINGS_PERMISSIONS.values() for p in perms}
````

- [ ] **Step 2: Run them and see them fail**

```bash
cd backend && uv run pytest tests/integration/test_agreements_schema.py tests/integration/test_reference_data.py -q
```

Expected: errors importing `set_agreement_state` (not in the factories yet) and `relation "agreements" does not exist`; the permission literal tests fail on the missing `agreements.*` keys.

- [ ] **Step 3: Implement**

New file `backend/app/agreements/__init__.py`:

````python

````

New file `backend/app/agreements/models.py`:

````python
import uuid
from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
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

AGREEMENT_STATUSES = (
    "awaiting_agency_upload",
    "agency_draft_uploaded",
    "awaiting_tenant_signature",
    "signed_document_received",
    "under_agency_review",
    "correction_requested",
    "awaiting_other_signature",
    "completed",
    "cancelled",
)
CLOSED_STATUSES = ("completed", "cancelled")
# Statuses after release and before the end: signers exist and can upload.
RELEASED_STATUSES = (
    "awaiting_tenant_signature",
    "signed_document_received",
    "under_agency_review",
    "correction_requested",
    "awaiting_other_signature",
)
DOCUMENT_TYPES = ("tenancy_agreement", "addendum", "other")
FILE_KINDS = ("unsigned", "signed", "executed")
SCAN_STATUSES = ("pending", "clean", "infected", "failed")
PARTIES = ("tenant", "landlord", "other")
SIGNER_STATUSES = ("awaiting", "received", "accepted", "correction_requested")


class Agreement(Base):
    __tablename__ = "agreements"
    __table_args__ = (
        ForeignKeyConstraint(["agency_id", "tenancy_id"], ["tenancies.agency_id", "tenancies.id"]),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("agencies.id"))
    tenancy_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    status: Mapped[str] = mapped_column(Text, server_default="awaiting_agency_upload")
    title: Mapped[str | None] = mapped_column(Text)
    document_type: Mapped[str | None] = mapped_column(Text)
    jurisdiction: Mapped[str] = mapped_column(Text)
    signing_deadline: Mapped[date | None] = mapped_column(Date)
    landlord_approval_required: Mapped[bool] = mapped_column(Boolean)
    landlord_approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    landlord_approved_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    responsibility_confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    responsibility_confirmed_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    released_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    executed_file_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    cancel_reason: Mapped[str | None] = mapped_column(Text)
    files_purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AgreementSigner(Base):
    __tablename__ = "agreement_signers"
    __table_args__ = (
        ForeignKeyConstraint(
            ["agency_id", "agreement_id"], ["agreements.agency_id", "agreements.id"]
        ),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    agreement_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    party: Mapped[str] = mapped_column(Text)
    tenancy_tenant_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    label: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="awaiting")
    current_file_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    correction_reason: Mapped[str | None] = mapped_column(Text)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    accepted_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AgreementFile(Base):
    __tablename__ = "agreement_files"
    __table_args__ = (
        ForeignKeyConstraint(
            ["agency_id", "agreement_id"], ["agreements.agency_id", "agreements.id"]
        ),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    agreement_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    kind: Mapped[str] = mapped_column(Text)
    version_no: Mapped[int] = mapped_column(Integer)
    version_label: Mapped[str | None] = mapped_column(Text)
    supersedes_file_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    signed_against_file_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    signer_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    uploaded_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    uploaded_on_behalf_of_signer_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    on_behalf_reason: Mapped[str | None] = mapped_column(Text)
    object_key: Mapped[str] = mapped_column(Text)
    display_filename: Mapped[str] = mapped_column(Text)
    content_type: Mapped[str] = mapped_column(Text)
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(Text)
    scan_status: Mapped[str] = mapped_column(Text, server_default="pending")
    purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AgreementEvent(Base):
    __tablename__ = "agreement_events"
    __table_args__ = (
        ForeignKeyConstraint(
            ["agency_id", "agreement_id"], ["agreements.agency_id", "agreements.id"]
        ),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    agreement_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    action: Mapped[str] = mapped_column(Text)
    file_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    signer_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class NotificationLog(Base):
    __tablename__ = "notification_log"
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("agencies.id"))
    recipient_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    type: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    provider_message_id: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
````

Diff for `backend/app/models_registry.py`:

````diff
diff --git a/backend/app/models_registry.py b/backend/app/models_registry.py
index 0314fb9..c989680 100644
--- a/backend/app/models_registry.py
+++ b/backend/app/models_registry.py
@@ -5,6 +5,7 @@ Add one import line per module that defines models.
 
 from app.access import models as access_models
 from app.access.models import Base
+from app.agreements import models as agreements_models
 from app.applications import models as applications_models
 from app.listings import models as listings_models
 from app.marketplace import models as marketplace_models
@@ -15,6 +16,7 @@ from app.viewings import models as viewings_models
 __all__ = [
     "Base",
     "access_models",
+    "agreements_models",
     "applications_models",
     "listings_models",
     "marketplace_models",
````

Diff for `backend/app/tenancies/models.py`:

````diff
diff --git a/backend/app/tenancies/models.py b/backend/app/tenancies/models.py
index c9219c1..cf90de3 100644
--- a/backend/app/tenancies/models.py
+++ b/backend/app/tenancies/models.py
@@ -17,7 +17,7 @@ from sqlalchemy.orm import Mapped, mapped_column
 
 from app.access.models import Base
 
-TENANCY_STATUSES = ("draft", "active", "ended")
+TENANCY_STATUSES = ("draft", "active", "ended", "cancelled")
 RENT_FREQUENCIES = ("monthly", "weekly")
 END_REASONS = (
     "notice_given",
@@ -54,6 +54,10 @@ class Tenancy(Base):
     activated_by: Mapped[uuid.UUID | None] = mapped_column(
         UUID(as_uuid=True), ForeignKey("users.id")
     )
+    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
+    cancelled_by: Mapped[uuid.UUID | None] = mapped_column(
+        UUID(as_uuid=True), ForeignKey("users.id")
+    )
     created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
     updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
 
````

Diff for `backend/app/tenancies/service.py`:

````diff
diff --git a/backend/app/tenancies/service.py b/backend/app/tenancies/service.py
index 8bf1bfd..73bd38b 100644
--- a/backend/app/tenancies/service.py
+++ b/backend/app/tenancies/service.py
@@ -3,10 +3,12 @@ from dataclasses import dataclass, field
 from datetime import date, datetime
 from uuid import UUID
 
+from sqlalchemy import delete
 from sqlalchemy.exc import IntegrityError
 
 from app.access.resources import require_resource, visible_ids
 from app.access.service import audit, grant_membership, invite_member, remove_role_membership
+from app.agreements.models import Agreement
 from app.auth.deps import Ctx
 from app.auth.idp import IdentityProvider
 from app.core.display import display_email, display_name
@@ -356,6 +358,8 @@ async def delete_draft(ctx: Ctx, tenancy_id: UUID) -> None:
     row = await _locked(ctx, tenancy_id)
     if row.status != "draft":
         raise Conflict("Only a draft tenancy can be deleted")
+    # Its agreement (migration 0015) has no uploads before the agreements API exists: it goes too.
+    await ctx.db.execute(delete(Agreement).where(Agreement.tenancy_id == tenancy_id))
     await repo.delete_tenants(ctx.db, tenancy_id)
     await repo.delete_tenancy(ctx.db, tenancy_id)
     await _audit(
````

New file `backend/migrations/versions/0015_agreements.py`:

````python
"""agreements: per-tenancy agreement workflow, files, signers, events, notification log,
the cancelled tenancy status and the four agreement permissions

Revision ID: 0015
Revises: 0014
"""

from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None

AGENCY = "nullif(current_setting('app.agency_id', true), '')::uuid"
AGREEMENT_TABLES = (
    "agreements",
    "agreement_signers",
    "agreement_files",
    "agreement_events",
    "notification_log",
)
AGREEMENT_PERMISSIONS = (
    "agreements.view",
    "agreements.manage",
    "agreements.approve",
    "agreements.sign",
)
# Spec section 5. owner_landlord is listed explicitly: migration 0011 copied the agency admin's
# permissions once and does not follow later additions. Applicants hold view and sign because the
# people on a draft tenancy are usually still applicants: the tenant role comes with activation,
# which needs the completed agreement.
ROLE_GRANTS = {
    "agreements.view": (
        "agency_admin",
        "agency_staff",
        "owner_landlord",
        "landlord",
        "tenant",
        "applicant",
    ),
    "agreements.manage": ("agency_admin", "agency_staff", "owner_landlord"),
    "agreements.approve": ("landlord",),
    "agreements.sign": ("landlord", "owner_landlord", "tenant", "applicant"),
}
STATUSES = (
    "'awaiting_agency_upload', 'agency_draft_uploaded', 'awaiting_tenant_signature', "
    "'signed_document_received', 'under_agency_review', 'correction_requested', "
    "'awaiting_other_signature', 'completed', 'cancelled'"
)
OPEN_STATUSES = "status NOT IN ('completed', 'cancelled')"

UPGRADE = [
    # --- Tenancies: the cancelled status (spec section 2) ---------------------------------------
    "ALTER TABLE tenancies DROP CONSTRAINT tenancies_status_check",
    """
    ALTER TABLE tenancies ADD CONSTRAINT tenancies_status_check
      CHECK (status IN ('draft', 'active', 'ended', 'cancelled'))
    """,
    "ALTER TABLE tenancies ADD COLUMN cancelled_at timestamptz",
    "ALTER TABLE tenancies ADD COLUMN cancelled_by uuid REFERENCES users (id)",
    """
    ALTER TABLE tenancies ADD CONSTRAINT tenancies_cancelled_fields
      CHECK ((status = 'cancelled') = (cancelled_at IS NOT NULL))
    """,
    "ALTER TABLE tenancies DROP CONSTRAINT tenancies_activation_fields",
    """
    ALTER TABLE tenancies ADD CONSTRAINT tenancies_activation_fields
      CHECK (status IN ('draft', 'cancelled') OR activated_at IS NOT NULL)
    """,
    """
    CREATE OR REPLACE FUNCTION tenancies_status_change() RETURNS trigger
      LANGUAGE plpgsql AS $fn$
    BEGIN
      IF (OLD.status, NEW.status) NOT IN
          (('draft', 'active'), ('active', 'ended'), ('draft', 'cancelled')) THEN
        RAISE EXCEPTION 'Invalid tenancy status change' USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    # --- Agreements -----------------------------------------------------------------------------
    f"""
    CREATE TABLE agreements (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL REFERENCES agencies (id),
      tenancy_id uuid NOT NULL,
      status text NOT NULL DEFAULT 'awaiting_agency_upload' CHECK (status IN ({STATUSES})),
      title text CHECK (title IS NULL OR char_length(title) BETWEEN 1 AND 200),
      document_type text
        CHECK (document_type IN ('tenancy_agreement', 'addendum', 'other')),
      jurisdiction text NOT NULL
        CHECK (jurisdiction IN ('england', 'wales', 'scotland', 'northern_ireland')),
      signing_deadline date,
      landlord_approval_required boolean NOT NULL,
      landlord_approved_at timestamptz,
      landlord_approved_by uuid REFERENCES users (id),
      responsibility_confirmed_at timestamptz,
      responsibility_confirmed_by uuid REFERENCES users (id),
      released_at timestamptz,
      released_by uuid REFERENCES users (id),
      completed_at timestamptz,
      executed_file_id uuid,
      cancelled_at timestamptz,
      cancelled_by uuid REFERENCES users (id),
      cancel_reason text CHECK (cancel_reason IS NULL OR char_length(cancel_reason) <= 500),
      files_purged_at timestamptz,
      created_at timestamptz NOT NULL DEFAULT now(),
      updated_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (agency_id, id),
      FOREIGN KEY (agency_id, tenancy_id) REFERENCES tenancies (agency_id, id),
      CONSTRAINT agreements_approval_fields CHECK (
        (landlord_approved_at IS NULL) = (landlord_approved_by IS NULL)
        AND (landlord_approved_at IS NULL OR landlord_approval_required)
      ),
      CONSTRAINT agreements_completed_fields CHECK (
        (status = 'completed') = (completed_at IS NOT NULL)
        AND (completed_at IS NULL OR executed_file_id IS NOT NULL)
      ),
      CONSTRAINT agreements_cancel_fields CHECK (
        (status = 'cancelled') = (cancelled_at IS NOT NULL)
        AND (cancelled_at IS NULL) = (cancel_reason IS NULL)
      ),
      CONSTRAINT agreements_uploaded_fields CHECK (
        status IN ('awaiting_agency_upload', 'cancelled')
        OR (title IS NOT NULL AND document_type IS NOT NULL
            AND responsibility_confirmed_at IS NOT NULL)
      ),
      CONSTRAINT agreements_released_fields CHECK (
        status IN ('awaiting_agency_upload', 'agency_draft_uploaded', 'cancelled')
        OR (released_at IS NOT NULL AND released_by IS NOT NULL)
      )
    )
    """,
    """
    CREATE UNIQUE INDEX agreements_one_open_per_tenancy ON agreements (tenancy_id)
      WHERE status <> 'cancelled'
    """,
    "CREATE INDEX agreements_agency_status_idx ON agreements (agency_id, status, created_at)",
    f"CREATE INDEX agreements_open_idx ON agreements (agency_id) WHERE {OPEN_STATUSES}",
    """
    CREATE TABLE agreement_signers (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL,
      agreement_id uuid NOT NULL,
      party text NOT NULL CHECK (party IN ('tenant', 'landlord', 'other')),
      tenancy_tenant_id uuid,
      user_id uuid REFERENCES users (id),
      label text CHECK (label IS NULL OR char_length(label) <= 120),
      status text NOT NULL DEFAULT 'awaiting'
        CHECK (status IN ('awaiting', 'received', 'accepted', 'correction_requested')),
      current_file_id uuid,
      correction_reason text
        CHECK (correction_reason IS NULL OR char_length(correction_reason) <= 500),
      accepted_at timestamptz,
      accepted_by uuid REFERENCES users (id),
      removed_at timestamptz,
      created_at timestamptz NOT NULL DEFAULT now(),
      updated_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (agency_id, id),
      FOREIGN KEY (agency_id, agreement_id) REFERENCES agreements (agency_id, id),
      CONSTRAINT agreement_signers_party_fields CHECK (
        (party = 'tenant') = (tenancy_tenant_id IS NOT NULL)
        AND (party <> 'landlord' OR user_id IS NOT NULL)
        AND (party <> 'other' OR (label IS NOT NULL AND user_id IS NULL))
      ),
      CONSTRAINT agreement_signers_status_fields CHECK (
        (status = 'awaiting' OR current_file_id IS NOT NULL)
        AND ((status = 'accepted') = (accepted_at IS NOT NULL))
        AND ((accepted_at IS NULL) = (accepted_by IS NULL))
        AND ((status = 'correction_requested') = (correction_reason IS NOT NULL))
      )
    )
    """,
    "CREATE INDEX agreement_signers_agreement_idx ON agreement_signers (agreement_id)",
    "CREATE INDEX agreement_signers_user_idx ON agreement_signers (user_id)",
    """
    CREATE TABLE agreement_files (
      id uuid PRIMARY KEY,
      agency_id uuid NOT NULL,
      agreement_id uuid NOT NULL,
      kind text NOT NULL CHECK (kind IN ('unsigned', 'signed', 'executed')),
      version_no integer NOT NULL CHECK (version_no >= 1),
      version_label text CHECK (version_label IS NULL OR char_length(version_label) <= 50),
      supersedes_file_id uuid,
      signed_against_file_id uuid,
      signer_id uuid,
      uploaded_by uuid NOT NULL REFERENCES users (id),
      uploaded_on_behalf_of_signer_id uuid,
      on_behalf_reason text
        CHECK (on_behalf_reason IS NULL OR char_length(on_behalf_reason) <= 500),
      object_key text NOT NULL UNIQUE,
      display_filename text NOT NULL CHECK (char_length(display_filename) <= 200),
      content_type text NOT NULL CHECK (content_type IN (
        'application/pdf', 'image/jpeg', 'image/png',
        'application/vnd.openxmlformats-officedocument.wordprocessingml.document')),
      size_bytes bigint NOT NULL CHECK (size_bytes BETWEEN 1 AND 20971520),
      sha256 text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
      scan_status text NOT NULL DEFAULT 'pending'
        CHECK (scan_status IN ('pending', 'clean', 'infected', 'failed')),
      purged_at timestamptz,
      created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (agency_id, id),
      UNIQUE (agreement_id, kind, version_no),
      FOREIGN KEY (agency_id, agreement_id) REFERENCES agreements (agency_id, id),
      FOREIGN KEY (agency_id, supersedes_file_id) REFERENCES agreement_files (agency_id, id),
      FOREIGN KEY (agency_id, signed_against_file_id) REFERENCES agreement_files (agency_id, id),
      FOREIGN KEY (agency_id, signer_id) REFERENCES agreement_signers (agency_id, id),
      FOREIGN KEY (agency_id, uploaded_on_behalf_of_signer_id)
        REFERENCES agreement_signers (agency_id, id),
      CONSTRAINT agreement_files_signed_fields CHECK (
        (kind = 'signed') = (signer_id IS NOT NULL)
        AND (kind <> 'signed' OR signed_against_file_id IS NOT NULL)
        AND (uploaded_on_behalf_of_signer_id IS NULL
             OR (uploaded_on_behalf_of_signer_id = signer_id AND on_behalf_reason IS NOT NULL))
      )
    )
    """,
    "CREATE INDEX agreement_files_agreement_idx ON agreement_files (agreement_id, created_at)",
    """
    ALTER TABLE agreements ADD CONSTRAINT agreements_executed_file_fk
      FOREIGN KEY (agency_id, executed_file_id) REFERENCES agreement_files (agency_id, id)
    """,
    """
    ALTER TABLE agreement_signers ADD CONSTRAINT agreement_signers_current_file_fk
      FOREIGN KEY (agency_id, current_file_id) REFERENCES agreement_files (agency_id, id)
    """,
    """
    CREATE TABLE agreement_events (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL,
      agreement_id uuid NOT NULL,
      actor_user_id uuid REFERENCES users (id),
      action text NOT NULL CHECK (action IN (
        'upload_unsigned', 'landlord_approve', 'release', 'download', 'upload_signed',
        'start_review', 'accept', 'request_correction', 'upload_other_signature', 'complete',
        'cancel', 'upload_executed')),
      file_id uuid,
      signer_id uuid,
      reason text CHECK (reason IS NULL OR char_length(reason) <= 500),
      created_at timestamptz NOT NULL DEFAULT now(),
      FOREIGN KEY (agency_id, agreement_id) REFERENCES agreements (agency_id, id),
      FOREIGN KEY (agency_id, file_id) REFERENCES agreement_files (agency_id, id),
      FOREIGN KEY (agency_id, signer_id) REFERENCES agreement_signers (agency_id, id)
    )
    """,
    "CREATE INDEX agreement_events_agreement_idx ON agreement_events (agreement_id, created_at)",
    """
    CREATE TABLE notification_log (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL REFERENCES agencies (id),
      recipient_user_id uuid REFERENCES users (id),
      type text NOT NULL CHECK (char_length(type) BETWEEN 1 AND 60),
      status text NOT NULL CHECK (status IN ('sent', 'failed', 'skipped')),
      provider_message_id text
        CHECK (provider_message_id IS NULL OR char_length(provider_message_id) <= 200),
      created_at timestamptz NOT NULL DEFAULT now()
    )
    """,
    "CREATE INDEX notification_log_agency_idx ON notification_log (agency_id, created_at)",
    # Files keep their content fields for ever: the runtime role may change only the scan result
    # (once, from pending) and, at purge, clear the display name and on-behalf reason.
    """
    CREATE FUNCTION agreement_files_guard() RETURNS trigger LANGUAGE plpgsql AS $fn$
    BEGIN
      IF NEW.scan_status IS DISTINCT FROM OLD.scan_status AND OLD.scan_status <> 'pending' THEN
        RAISE EXCEPTION 'agreement file scan result is final' USING ERRCODE = 'check_violation';
      END IF;
      IF OLD.purged_at IS NOT NULL AND NEW.purged_at IS DISTINCT FROM OLD.purged_at THEN
        RAISE EXCEPTION 'agreement file purge is final' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.purged_at IS NULL AND (
          NEW.display_filename IS DISTINCT FROM OLD.display_filename
          OR NEW.on_behalf_reason IS DISTINCT FROM OLD.on_behalf_reason) THEN
        RAISE EXCEPTION 'agreement file fields change only at purge'
          USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.purged_at IS NOT NULL AND (
          (NEW.display_filename IS DISTINCT FROM OLD.display_filename
           AND NEW.display_filename <> '')
          OR (NEW.on_behalf_reason IS DISTINCT FROM OLD.on_behalf_reason
              AND NEW.on_behalf_reason IS NOT NULL)) THEN
        RAISE EXCEPTION 'a purge only clears agreement file fields'
          USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER agreement_files_guard BEFORE UPDATE ON agreement_files
      FOR EACH ROW EXECUTE FUNCTION agreement_files_guard()
    """,
    # Events are append-only; the retention purge may only clear the free-text reason.
    """
    CREATE FUNCTION agreement_events_guard() RETURNS trigger LANGUAGE plpgsql AS $fn$
    BEGIN
      IF NEW.reason IS NOT NULL THEN
        RAISE EXCEPTION 'agreement events are append-only' USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER agreement_events_guard BEFORE UPDATE ON agreement_events
      FOR EACH ROW EXECUTE FUNCTION agreement_events_guard()
    """,
    # An agreement can be deleted (with its draft tenancy) only while it has no file and no event.
    """
    CREATE FUNCTION agreements_delete_guard() RETURNS trigger LANGUAGE plpgsql AS $fn$
    BEGIN
      IF EXISTS (SELECT 1 FROM agreement_files WHERE agreement_id = OLD.id)
         OR EXISTS (SELECT 1 FROM agreement_events WHERE agreement_id = OLD.id) THEN
        RAISE EXCEPTION 'an agreement with files or history cannot be deleted'
          USING ERRCODE = 'check_violation';
      END IF;
      RETURN OLD;
    END
    $fn$
    """,
    """
    CREATE TRIGGER agreements_delete_guard BEFORE DELETE ON agreements
      FOR EACH ROW EXECUTE FUNCTION agreements_delete_guard()
    """,
    *(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY" for t in AGREEMENT_TABLES),
    *(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY" for t in AGREEMENT_TABLES),
    *(
        f"""
        CREATE POLICY agency_isolation ON {t}
          USING (agency_id = {AGENCY}) WITH CHECK (agency_id = {AGENCY})
        """
        for t in AGREEMENT_TABLES
    ),
    "GRANT SELECT, INSERT, UPDATE, DELETE ON agreements TO app_user",
    "GRANT SELECT, INSERT, UPDATE ON agreement_signers TO app_user",
    "GRANT SELECT, INSERT ON agreement_files TO app_user",
    """
    GRANT UPDATE (scan_status, purged_at, display_filename, on_behalf_reason)
      ON agreement_files TO app_user
    """,
    "GRANT SELECT, INSERT ON agreement_events TO app_user",
    "GRANT UPDATE (reason) ON agreement_events TO app_user",
    "GRANT SELECT, INSERT ON notification_log TO app_user",
    # Every draft tenancy gets its agreement (spec section 2). Drafts that exist now get one here.
    # Row-level security is lifted for the copy: on RDS the owner is neither superuser nor
    # BYPASSRLS, so with FORCE on, the SELECT would see no tenancies.
    *(
        f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY"
        for t in ("tenancies", "properties", "agencies", "agreements")
    ),
    """
    INSERT INTO agreements (agency_id, tenancy_id, jurisdiction, landlord_approval_required)
      SELECT t.agency_id, t.id, p.jurisdiction,
             a.kind = 'agency' AND p.approval_authority = 'landlord'
      FROM tenancies t
      JOIN properties p ON p.id = t.property_id
      JOIN agencies a ON a.id = t.agency_id
      WHERE t.status = 'draft'
    """,
    *(
        f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY"
        for t in ("tenancies", "properties", "agencies", "agreements")
    ),
    """
    INSERT INTO permissions (id, key, description)
      VALUES (27, 'agreements.view', 'View tenancy agreements and their history')
    """,
    """
    INSERT INTO permissions (id, key, description)
      VALUES (28, 'agreements.manage',
              'Upload, release, review, complete and cancel tenancy agreements')
    """,
    """
    INSERT INTO permissions (id, key, description)
      VALUES (29, 'agreements.approve', 'Approve a tenancy agreement before it is released')
    """,
    """
    INSERT INTO permissions (id, key, description)
      VALUES (30, 'agreements.sign', 'Upload a signed copy of own tenancy agreement')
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

# A cancelled tenancy cannot be expressed before 0015, so the downgrade deletes cancelled
# tenancies with their tenant rows (history only, like the agreement tables it drops). Row-level
# security and the draft-only delete trigger are lifted for that step, as for the backfill.
DOWNGRADE = [
    f"""
    DELETE FROM role_permissions
      WHERE permission_id IN (SELECT id FROM permissions WHERE key IN {AGREEMENT_PERMISSIONS!r})
    """,  # noqa: S608 - constants only, no user input
    f"DELETE FROM permissions WHERE key IN {AGREEMENT_PERMISSIONS!r}",  # noqa: S608 - constants
    *(f"REVOKE ALL ON {t} FROM app_user" for t in AGREEMENT_TABLES),
    "DROP TABLE notification_log",
    "DROP TABLE agreement_events",
    "ALTER TABLE agreements DROP CONSTRAINT agreements_executed_file_fk",
    "ALTER TABLE agreement_signers DROP CONSTRAINT agreement_signers_current_file_fk",
    "DROP TABLE agreement_files",
    "DROP TABLE agreement_signers",
    "DROP TABLE agreements",
    "DROP FUNCTION agreements_delete_guard()",
    "DROP FUNCTION agreement_events_guard()",
    "DROP FUNCTION agreement_files_guard()",
    "ALTER TABLE tenancies NO FORCE ROW LEVEL SECURITY",
    "ALTER TABLE tenancy_tenants NO FORCE ROW LEVEL SECURITY",
    """
    DELETE FROM tenancy_tenants
      WHERE tenancy_id IN (SELECT id FROM tenancies WHERE status = 'cancelled')
    """,
    "ALTER TABLE tenancies DISABLE TRIGGER tenancies_only_draft_delete",
    "DELETE FROM tenancies WHERE status = 'cancelled'",
    "ALTER TABLE tenancies ENABLE TRIGGER tenancies_only_draft_delete",
    "ALTER TABLE tenancy_tenants FORCE ROW LEVEL SECURITY",
    "ALTER TABLE tenancies FORCE ROW LEVEL SECURITY",
    """
    CREATE OR REPLACE FUNCTION tenancies_status_change() RETURNS trigger
      LANGUAGE plpgsql AS $fn$
    BEGIN
      IF (OLD.status, NEW.status) NOT IN (('draft', 'active'), ('active', 'ended')) THEN
        RAISE EXCEPTION 'Invalid tenancy status change' USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    "ALTER TABLE tenancies DROP CONSTRAINT tenancies_activation_fields",
    """
    ALTER TABLE tenancies ADD CONSTRAINT tenancies_activation_fields
      CHECK (status = 'draft' OR activated_at IS NOT NULL)
    """,
    "ALTER TABLE tenancies DROP CONSTRAINT tenancies_cancelled_fields",
    "ALTER TABLE tenancies DROP COLUMN cancelled_by",
    "ALTER TABLE tenancies DROP COLUMN cancelled_at",
    "ALTER TABLE tenancies DROP CONSTRAINT tenancies_status_check",
    """
    ALTER TABLE tenancies ADD CONSTRAINT tenancies_status_check
      CHECK (status IN ('draft', 'active', 'ended'))
    """,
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
cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest tests/integration/test_agreements_schema.py tests/integration/test_reference_data.py tests/integration/test_access_schema.py tests/integration/test_auth_routes.py tests/integration/test_tenancies_api.py tests/integration/test_migrations_roundtrip.py tests/integration/test_migrations_nonsuperuser.py tests/integration/test_models_match_schema.py tests/isolation -q
```

Expected: all pass (the full suite also passes at this commit).

- [ ] **Step 5: Commit**

```bash
git add backend/app/agreements/__init__.py backend/app/agreements/models.py backend/app/models_registry.py backend/app/tenancies/models.py backend/app/tenancies/service.py backend/migrations/versions/0015_agreements.py backend/tests/factories.py backend/tests/integration/test_access_schema.py backend/tests/integration/test_agreements_schema.py backend/tests/integration/test_auth_routes.py backend/tests/integration/test_reference_data.py backend/tests/integration/test_tenancies_api.py backend/tests/isolation/test_isolation_matrix.py
git commit -m "feat(agreements): migration 0015, models, permissions and the cancelled tenancy status" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```


### Task B-2: Document storage, malware scan results and transactional email

Three small core modules with fakes for tests, and their wiring at start-up: `DocumentStore` (a private S3 bucket of its own, presigned POST without a content-type condition, attachment-only presigned GET, copy, tags; no delete for the API role in AWS), `Scanner` (GuardDuty's result tag, or the fake that flags EICAR) and `EmailSender` (log or SES). Settings and the local compose files gain the matching values (plan-writer notes 14 and 15).

**Files:**

- Modify: `backend/.env.dev-aws.example`
- Modify: `backend/.env.example`
- Modify: `backend/app/core/config.py`
- Create: `backend/app/core/documents.py`
- Create: `backend/app/core/email.py`
- Create: `backend/app/core/scanning.py`
- Modify: `backend/app/main.py`
- Modify: `backend/tests/conftest.py`
- Modify: `backend/tests/fakes.py`
- Create: `backend/tests/unit/test_documents_s3.py`
- Create: `backend/tests/unit/test_scanning_email.py`
- Modify: `docker-compose.dev-aws.yml`
- Modify: `docker-compose.yml`

**Interfaces:**

- `app.core.documents`: `DocumentStore` (protocol: `presign_post(key, *, max_bytes, expires=300)`, `presign_get(key, *, filename, content_type, expires=300)`, `get(key, *, max_bytes)`, `copy(src, dst)`, `tags(key)`, `delete(key)`), `S3DocumentStore`, `attachment_header(filename)`, `get_documents(request)`.
- `app.core.scanning`: `ScanResult`, `SCAN_TAG = "GuardDutyMalwareScanStatus"`, `EICAR`, `Scanner`, `GuardDutyTagScanner`, `FakeScanner`, `build_scanner(kind)`.
- `app.core.email`: `Email(to, subject, text, type)`, `EmailSender`, `LoggingEmailSender`, `SesEmailSender`, `build_email_sender(settings)`.
- `create_app(..., documents=None, email=None)`; `app.state.documents`, `app.state.scanner`, `app.state.email`.
- Settings: `documents_bucket`, `document_scanner` (`guardduty` default, `fake` local only), `agreement_retention_years` (6), `cancelled_agreement_retention_days` (180), `email_sender` (`log`), `email_from`.
- Test fixtures: `documents` (`FakeDocumentStore`), `outbox` (`FakeEmailSender`).

- [ ] **Step 1: Write the tests**

Diff for `backend/tests/conftest.py`:

````diff
diff --git a/backend/tests/conftest.py b/backend/tests/conftest.py
index 4bb04b6..7f8d1c6 100644
--- a/backend/tests/conftest.py
+++ b/backend/tests/conftest.py
@@ -15,7 +15,12 @@ from testcontainers.redis import RedisContainer
 
 from app.core.config import Settings
 from app.main import create_app
-from tests.fakes import FakeIdentityProvider, FakeMediaStore
+from tests.fakes import (
+    FakeDocumentStore,
+    FakeEmailSender,
+    FakeIdentityProvider,
+    FakeMediaStore,
+)
 from tests.oidc_fakes import FakeCognito, FakeIssuer
 
 # Tests must not read a developer's git-ignored backend/.env (it holds real local or dev values).
@@ -85,6 +90,8 @@ def settings(migrated_db: dict[str, str], redis_url: str) -> Settings:
         rate_limit_reports_per_hour=10_000,
         media_bucket="test-media",
         media_public_base_url="https://media.test/media",
+        documents_bucket="test-documents",
+        document_scanner="fake",
     )
 
 
@@ -108,11 +115,33 @@ def media() -> FakeMediaStore:
     return FakeMediaStore()
 
 
+@pytest.fixture
+def documents() -> FakeDocumentStore:
+    return FakeDocumentStore()
+
+
+@pytest.fixture
+def outbox() -> FakeEmailSender:
+    return FakeEmailSender()
+
+
 @pytest.fixture
 def app(
-    settings: Settings, idp: FakeIdentityProvider, cognito: FakeCognito, media: FakeMediaStore
+    settings: Settings,
+    idp: FakeIdentityProvider,
+    cognito: FakeCognito,
+    media: FakeMediaStore,
+    documents: FakeDocumentStore,
+    outbox: FakeEmailSender,
 ) -> FastAPI:
-    return create_app(settings, idp=idp, http_transport=cognito.transport(), media=media)
+    return create_app(
+        settings,
+        idp=idp,
+        http_transport=cognito.transport(),
+        media=media,
+        documents=documents,
+        email=outbox,
+    )
 
 
 @pytest.fixture
````

Diff for `backend/tests/fakes.py`:

````diff
diff --git a/backend/tests/fakes.py b/backend/tests/fakes.py
index 3882304..c2a4e0c 100644
--- a/backend/tests/fakes.py
+++ b/backend/tests/fakes.py
@@ -3,7 +3,8 @@ import uuid
 from botocore.exceptions import ClientError
 
 from app.auth.idp import CreatedUser
-from app.core.media import MediaNotFound, PresignedPost
+from app.core.email import Email
+from app.core.media import MediaNotFound, MediaTooLarge, PresignedPost
 
 
 class FakeIdentityProvider:
@@ -77,3 +78,65 @@ class FakeMediaStore:
 
     def keys(self, prefix: str = "") -> set[str]:
         return {k for k in self.objects if k.startswith(prefix)}
+
+
+class FakeDocumentStore:
+    """In-memory DocumentStore: objects and their tags by key; deletes are recorded."""
+
+    def __init__(self) -> None:
+        self.objects: dict[str, bytes] = {}
+        self.object_tags: dict[str, dict[str, str]] = {}
+        self.posts: list[tuple[str, int, int]] = []
+        self.gets: list[tuple[str, str, str, int]] = []
+        self.deleted: list[str] = []
+        self.delete_failures = 0  # the next N deletes raise
+
+    def presign_post(self, key: str, *, max_bytes: int, expires: int = 300) -> PresignedPost:
+        self.posts.append((key, max_bytes, expires))
+        return PresignedPost(url="https://documents.test/upload", fields={"key": key})
+
+    def presign_get(self, key: str, *, filename: str, content_type: str, expires: int = 300) -> str:
+        self.gets.append((key, filename, content_type, expires))
+        return f"https://documents.test/get/{key}?expires={expires}"
+
+    async def get(self, key: str, *, max_bytes: int) -> bytes:
+        if key not in self.objects:
+            raise MediaNotFound(key)
+        if len(self.objects[key]) > max_bytes:
+            raise MediaTooLarge(key)
+        return self.objects[key]
+
+    async def copy(self, src: str, dst: str) -> None:
+        if src not in self.objects:
+            raise MediaNotFound(src)
+        self.objects[dst] = self.objects[src]
+
+    async def tags(self, key: str) -> dict[str, str]:
+        return dict(self.object_tags.get(key, {}))
+
+    async def delete(self, key: str) -> None:
+        if self.delete_failures > 0:
+            self.delete_failures -= 1
+            raise ClientError(
+                {"Error": {"Code": "InternalError", "Message": "fake"}}, "DeleteObject"
+            )
+        self.deleted.append(key)
+        self.objects.pop(key, None)
+
+
+class FakeEmailSender:
+    """Records every message; `fail_next` makes the next N sends raise."""
+
+    def __init__(self) -> None:
+        self.sent: list[Email] = []
+        self.fail_next = 0
+
+    async def send(self, email: Email) -> str | None:
+        if self.fail_next > 0:
+            self.fail_next -= 1
+            raise ClientError({"Error": {"Code": "Throttling", "Message": "fake"}}, "SendEmail")
+        self.sent.append(email)
+        return f"msg-{len(self.sent)}"
+
+    def of_type(self, type_: str) -> list[Email]:
+        return [e for e in self.sent if e.type == type_]
````

New file `backend/tests/unit/test_documents_s3.py`:

````python
import base64
import json
from collections.abc import Iterator
from typing import Any
from urllib.parse import parse_qs, urlparse

import boto3
import pytest
from moto import mock_aws

from app.core.config import Settings
from app.core.documents import S3DocumentStore, attachment_header
from app.core.media import MediaNotFound, MediaTooLarge

BUCKET = "unit-documents"


@pytest.fixture
def store() -> Iterator[S3DocumentStore]:
    with mock_aws():
        client = boto3.client("s3", region_name="eu-west-2")
        client.create_bucket(
            Bucket=BUCKET, CreateBucketConfiguration={"LocationConstraint": "eu-west-2"}
        )
        yield S3DocumentStore(Settings(documents_bucket=BUCKET), client=client)


def _client(store: S3DocumentStore) -> Any:
    return store._client  # noqa: SLF001 - test access to the moto client


async def test_get_copy_tags_and_delete(store: S3DocumentStore) -> None:
    _client(store).put_object(Bucket=BUCKET, Key="incoming/a/b/c", Body=b"%PDF-1.7")
    assert await store.get("incoming/a/b/c", max_bytes=100) == b"%PDF-1.7"
    with pytest.raises(MediaTooLarge):
        await store.get("incoming/a/b/c", max_bytes=3)
    await store.copy("incoming/a/b/c", "agreements/a/b/f")
    assert await store.tags("agreements/a/b/f") == {}
    _client(store).put_object_tagging(
        Bucket=BUCKET,
        Key="agreements/a/b/f",
        Tagging={"TagSet": [{"Key": "GuardDutyMalwareScanStatus", "Value": "NO_THREATS_FOUND"}]},
    )
    assert await store.tags("agreements/a/b/f") == {
        "GuardDutyMalwareScanStatus": "NO_THREATS_FOUND"
    }
    await store.delete("agreements/a/b/f")
    with pytest.raises(MediaNotFound):
        await store.get("agreements/a/b/f", max_bytes=100)
    with pytest.raises(MediaNotFound):
        await store.copy("incoming/missing", "agreements/x")


def test_presigned_post_limits_size_and_key_only(store: S3DocumentStore) -> None:
    post = store.presign_post("incoming/a/b/u", max_bytes=20_971_520)
    assert post.fields["key"] == "incoming/a/b/u"
    policy: dict[str, Any] = json.loads(base64.b64decode(post.fields["policy"]))
    assert ["content-length-range", 1, 20_971_520] in policy["conditions"]
    assert not any("Content-Type" in str(c) for c in policy["conditions"])


def test_presigned_get_is_an_attachment_with_the_safe_name(store: S3DocumentStore) -> None:
    url = store.presign_get(
        "agreements/a/b/f", filename="Tenancy agreement.pdf", content_type="application/pdf"
    )
    query = parse_qs(urlparse(url).query)
    assert query["response-content-type"] == ["application/pdf"]
    assert query["response-content-disposition"] == [
        'attachment; filename="Tenancy agreement.pdf"; ' "filename*=UTF-8''Tenancy%20agreement.pdf"
    ]
    assert query["X-Amz-Expires"] == ["300"]


def test_attachment_header_replaces_quotes_and_non_ascii() -> None:
    assert attachment_header('a"b\\c\u00e9.pdf') == (
        "attachment; filename=\"a_b_c_.pdf\"; filename*=UTF-8''a%22b%5Cc%C3%A9.pdf"
    )


async def test_ensure_bucket_creates_a_private_bucket_with_cors() -> None:
    with mock_aws():
        client = boto3.client("s3", region_name="eu-west-2")
        store = S3DocumentStore(
            Settings(documents_bucket="new-docs", app_base_url="http://localhost:5173"),
            client=client,
        )
        await store.ensure_bucket()
        await store.ensure_bucket()  # idempotent
        rules = client.get_bucket_cors(Bucket="new-docs")["CORSRules"]
        assert rules[0]["AllowedOrigins"] == ["http://localhost:5173"]
        with pytest.raises(client.exceptions.ClientError):
            client.get_bucket_policy(Bucket="new-docs")
````

New file `backend/tests/unit/test_scanning_email.py`:

````python
from typing import Any

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.core.email import Email, LoggingEmailSender, SesEmailSender, build_email_sender
from app.core.scanning import (
    EICAR,
    FakeScanner,
    GuardDutyTagScanner,
    build_scanner,
)
from tests.fakes import FakeDocumentStore


@pytest.mark.parametrize(
    ("tag", "expected"),
    [
        (None, "pending"),
        ("NO_THREATS_FOUND", "clean"),
        ("THREATS_FOUND", "infected"),
        ("UNSUPPORTED", "failed"),
        ("ACCESS_DENIED", "failed"),
        ("FAILED", "failed"),
        ("SOMETHING_NEW", "failed"),
    ],
)
async def test_guardduty_scanner_reads_the_result_tag(tag: str | None, expected: str) -> None:
    store = FakeDocumentStore()
    if tag is not None:
        store.object_tags["k"] = {"GuardDutyMalwareScanStatus": tag}
    assert await GuardDutyTagScanner().result(store, "k") == expected


async def test_fake_scanner_flags_eicar_only() -> None:
    store = FakeDocumentStore()
    store.objects["clean"] = b"%PDF-1.7 hello"
    store.objects["bad"] = b"%PDF-1.7 " + EICAR
    assert await FakeScanner().result(store, "clean") == "clean"
    assert await FakeScanner().result(store, "bad") == "infected"
    assert isinstance(build_scanner("fake"), FakeScanner)
    assert isinstance(build_scanner("guardduty"), GuardDutyTagScanner)


def test_fake_scanner_and_email_settings_are_checked() -> None:
    cognito = {
        "cognito_user_pool_id": "p",
        "cognito_client_id": "c",
        "cognito_domain": "https://auth.test",
        "report_ip_salt": "s" * 32,
    }
    assert Settings().document_scanner == "guardduty"
    with pytest.raises(ValidationError, match="document_scanner=fake"):
        Settings(env="dev", document_scanner="fake", **cognito)
    with pytest.raises(ValidationError, match="email_from"):
        Settings(email_sender="ses")
    assert Settings(email_sender="ses", email_from="no-reply@example.com").email_from


class _Ses:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def send_email(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        return {"MessageId": "ses-1"}


async def test_ses_sender_sends_plain_text_from_the_configured_address() -> None:
    client = _Ses()
    sender = SesEmailSender(
        Settings(email_sender="ses", email_from="no-reply@example.com"), client=client
    )
    message_id = await sender.send(
        Email(to="t@example.com", subject="Hello", text="Body", type="agreement.released")
    )
    assert message_id == "ses-1"
    assert client.calls == [
        {
            "FromEmailAddress": "no-reply@example.com",
            "Destination": {"ToAddresses": ["t@example.com"]},
            "Content": {
                "Simple": {
                    "Subject": {"Data": "Hello", "Charset": "UTF-8"},
                    "Body": {"Text": {"Data": "Body", "Charset": "UTF-8"}},
                }
            },
        }
    ]


async def test_log_sender_logs_the_type_only(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level("INFO")
    assert isinstance(build_email_sender(Settings()), LoggingEmailSender)
    sent = await LoggingEmailSender().send(
        Email(to="secret@example.com", subject="Private", text="Body", type="agreement.completed")
    )
    assert sent is None
    assert "secret@example.com" not in caplog.text and "Private" not in caplog.text
    assert isinstance(
        build_email_sender(Settings(email_sender="ses", email_from="a@example.com")),
        SesEmailSender,
    )
````

- [ ] **Step 2: Run them and see them fail**

```bash
cd backend && uv run pytest tests/unit/test_documents_s3.py tests/unit/test_scanning_email.py -q
```

Expected: `ModuleNotFoundError: No module named 'app.core.documents'` (and `app.core.scanning`, `app.core.email`).

- [ ] **Step 3: Implement**

Diff for `backend/.env.dev-aws.example`:

````diff
diff --git a/backend/.env.dev-aws.example b/backend/.env.dev-aws.example
index 48a7481..a5ca173 100644
--- a/backend/.env.dev-aws.example
+++ b/backend/.env.dev-aws.example
@@ -8,3 +8,5 @@
 PP_S3_ENDPOINT_URL=
 PP_MEDIA_BUCKET=<MEDIA_BUCKET_NAME>
 PP_MEDIA_PUBLIC_BASE_URL=https://dev.<YOUR_DOMAIN>/media
+# Dev agreement documents bucket (PpData-dev output DocumentsBucketName). GuardDuty scans it.
+PP_DOCUMENTS_BUCKET=<DOCUMENTS_BUCKET_NAME>
````

Diff for `backend/.env.example`:

````diff
diff --git a/backend/.env.example b/backend/.env.example
index 1d503c6..c593464 100644
--- a/backend/.env.example
+++ b/backend/.env.example
@@ -17,5 +17,10 @@ PP_COGNITO_DOMAIN=
 PP_S3_ENDPOINT_URL=http://localhost:5050
 PP_MEDIA_BUCKET=pp-local-media
 PP_MEDIA_PUBLIC_BASE_URL=http://localhost:5050/pp-local-media/public
+# Agreement documents (moto locally). "fake" marks every file clean except the EICAR test
+# string; it is refused outside PP_ENV=local. Emails are only logged with "log".
+PP_DOCUMENTS_BUCKET=pp-local-documents
+PP_DOCUMENT_SCANNER=fake
+PP_EMAIL_SENDER=log
 PP_APPLICATION_RETENTION_DAYS=180
 PP_APPLY_RATE_PER_HOUR=5
````

Diff for `backend/app/core/config.py`:

````diff
diff --git a/backend/app/core/config.py b/backend/app/core/config.py
index 9602306..249f38e 100644
--- a/backend/app/core/config.py
+++ b/backend/app/core/config.py
@@ -1,6 +1,6 @@
 import json
 from functools import lru_cache
-from typing import Self
+from typing import Literal, Self
 from urllib.parse import quote
 
 from pydantic import Field, model_validator
@@ -59,6 +59,20 @@ class Settings(BaseSettings):
     # Successful viewing requests per user per hour (spec 5.3), counted like apply_rate_per_hour.
     viewing_request_rate_per_hour: int = Field(5, ge=1)
 
+    # Agreement documents (spec 4, section 7): a private bucket, never behind CloudFront. The
+    # scanner reads GuardDuty's result tag; "fake" (local and tests only) marks every file clean
+    # except one holding the EICAR test string.
+    documents_bucket: str = ""
+    document_scanner: Literal["guardduty", "fake"] = "guardduty"
+    # Retention (spec 4, section 8): completed agreements are kept this many years after the
+    # tenancy ends, cancelled ones this many days after cancellation.
+    agreement_retention_years: int = Field(6, ge=1, le=50)
+    cancelled_agreement_retention_days: int = Field(180, ge=1, le=3650)
+    # Transactional email: "log" writes the type and recipient id to the log (local and dev
+    # without email), "ses" sends through Amazon SES from `email_from`.
+    email_sender: Literal["log", "ses"] = "log"
+    email_from: str = ""
+
     db_pool_size: int = Field(5, ge=1, le=50)
     db_max_overflow: int = Field(5, ge=0, le=50)
     log_level: str = "INFO"
@@ -107,6 +121,14 @@ class Settings(BaseSettings):
         self.media_public_base_url = self.media_public_base_url.rstrip("/")
         return self
 
+    @model_validator(mode="after")
+    def _real_scanner_and_email_outside_local(self) -> Self:
+        if self.env != "local" and self.document_scanner == "fake":
+            raise ValueError("document_scanner=fake is only allowed when env=local")
+        if self.email_sender == "ses" and "@" not in self.email_from:
+            raise ValueError("email_from must be set when email_sender=ses")
+        return self
+
     @property
     def cookie_name(self) -> str:
         return "__Host-session" if self.cookie_secure else "session"
````

New file `backend/app/core/documents.py`:

````python
"""Object storage for agreement documents (spec 4, section 7): a private S3 bucket of its own,
never behind CloudFront. Moto locally and in tests.

Keys are built only by `app.agreements.files` from server-generated ids. The app role can put
and get objects but not delete them; only the retention job deletes. boto3 is synchronous, so
every call runs in a worker thread.
"""

import asyncio
from typing import Any, Protocol
from urllib.parse import quote

import boto3
from botocore.exceptions import ClientError
from fastapi import Request

from app.core.config import Settings
from app.core.errors import ServiceUnavailable
from app.core.media import MediaNotFound, MediaTooLarge, PresignedPost, s3_client_kwargs

_MISSING_CODES = frozenset({"NoSuchKey", "404", "AccessDenied", "403"})


class DocumentStore(Protocol):
    def presign_post(self, key: str, *, max_bytes: int, expires: int = 300) -> PresignedPost: ...
    def presign_get(
        self, key: str, *, filename: str, content_type: str, expires: int = 300
    ) -> str: ...
    async def get(self, key: str, *, max_bytes: int) -> bytes: ...
    async def copy(self, src: str, dst: str) -> None: ...
    async def tags(self, key: str) -> dict[str, str]: ...
    async def delete(self, key: str) -> None: ...


def attachment_header(filename: str) -> str:
    """Content-Disposition for a download: always an attachment, with an ASCII fallback name
    and the UTF-8 name (RFC 6266). The name is already sanitised for display."""
    fallback = "".join(
        c if c.isascii() and c.isprintable() and c not in '"\\' else "_" for c in filename
    )
    return f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{quote(filename, safe='')}"


class S3DocumentStore:
    def __init__(self, settings: Settings, client: Any | None = None) -> None:
        self._bucket = settings.documents_bucket
        self._cors_origin = settings.app_base_url
        if client is None:
            client = boto3.client("s3", **s3_client_kwargs(settings))
        self._client: Any = client

    def presign_post(self, key: str, *, max_bytes: int, expires: int = 300) -> PresignedPost:
        # Any content type may be sent: the real format is sniffed from the bytes on confirm.
        result = self._client.generate_presigned_post(
            Bucket=self._bucket,
            Key=key,
            Fields=None,
            Conditions=[["content-length-range", 1, max_bytes]],
            ExpiresIn=expires,
        )
        return PresignedPost(url=str(result["url"]), fields=dict(result["fields"]))

    def presign_get(self, key: str, *, filename: str, content_type: str, expires: int = 300) -> str:
        return str(
            self._client.generate_presigned_url(
                "get_object",
                Params={
                    "Bucket": self._bucket,
                    "Key": key,
                    "ResponseContentType": content_type,
                    "ResponseContentDisposition": attachment_header(filename),
                },
                ExpiresIn=expires,
            )
        )

    async def get(self, key: str, *, max_bytes: int) -> bytes:
        def _read() -> bytes:
            try:
                obj = self._client.get_object(Bucket=self._bucket, Key=key)
            except ClientError as exc:
                if exc.response.get("Error", {}).get("Code") in _MISSING_CODES:
                    raise MediaNotFound(key) from exc
                raise
            if int(obj.get("ContentLength", 0)) > max_bytes:
                obj["Body"].close()
                raise MediaTooLarge(key)
            data: bytes = obj["Body"].read()
            return data

        return await asyncio.to_thread(_read)

    async def copy(self, src: str, dst: str) -> None:
        def _copy() -> None:
            try:
                self._client.copy_object(
                    Bucket=self._bucket, Key=dst, CopySource={"Bucket": self._bucket, "Key": src}
                )
            except ClientError as exc:
                if exc.response.get("Error", {}).get("Code") in _MISSING_CODES:
                    raise MediaNotFound(src) from exc
                raise

        await asyncio.to_thread(_copy)

    async def tags(self, key: str) -> dict[str, str]:
        def _tags() -> dict[str, str]:
            result = self._client.get_object_tagging(Bucket=self._bucket, Key=key)
            return {str(t["Key"]): str(t["Value"]) for t in result.get("TagSet", [])}

        return await asyncio.to_thread(_tags)

    async def delete(self, key: str) -> None:
        await asyncio.to_thread(self._client.delete_object, Bucket=self._bucket, Key=key)

    async def ensure_bucket(self) -> None:
        """Local development only: create the bucket in moto if it is missing and allow browser
        uploads from the web origin. Nothing in it is ever public."""

        def _create() -> None:
            try:
                self._client.head_bucket(Bucket=self._bucket)
            except ClientError:
                self._client.create_bucket(
                    Bucket=self._bucket,
                    CreateBucketConfiguration={"LocationConstraint": self._client.meta.region_name},
                )
            self._client.put_bucket_cors(
                Bucket=self._bucket,
                CORSConfiguration={
                    "CORSRules": [
                        {
                            "AllowedOrigins": [self._cors_origin],
                            "AllowedMethods": ["POST", "GET"],
                            "AllowedHeaders": ["*"],
                            "MaxAgeSeconds": 3000,
                        }
                    ]
                },
            )

        await asyncio.to_thread(_create)


def get_documents(request: Request) -> DocumentStore:
    """FastAPI dependency: the document store created at start-up."""
    if not request.app.state.settings.documents_bucket:
        raise ServiceUnavailable("document storage is not configured")
    store: DocumentStore = request.app.state.documents
    return store
````

New file `backend/app/core/email.py`:

````python
"""Transactional email (spec 4, section 6): plain text, one recipient per message.

The sender never logs or stores an address, subject or body. `LoggingEmailSender` (local and
dev without email) logs the message type only; `SesEmailSender` sends through Amazon SES v2.
"""

import asyncio
import logging
from dataclasses import dataclass
from typing import Any, Protocol

import boto3

from app.core.config import Settings

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Email:
    to: str
    subject: str
    text: str
    type: str  # e.g. "agreement.released"; logged and stored, the rest never is


class EmailSender(Protocol):
    async def send(self, email: Email) -> str | None:
        """Send one message; returns the provider's message id. Raises on failure."""
        ...


class LoggingEmailSender:
    async def send(self, email: Email) -> str | None:
        log.info("email not sent (log sender)", extra={"fields": {"type": email.type}})
        return None


class SesEmailSender:
    def __init__(self, settings: Settings, client: Any | None = None) -> None:
        self._from = settings.email_from
        self._client: Any = client or boto3.client("sesv2", region_name=settings.cognito_region)

    async def send(self, email: Email) -> str | None:
        result = await asyncio.to_thread(
            self._client.send_email,
            FromEmailAddress=self._from,
            Destination={"ToAddresses": [email.to]},
            Content={
                "Simple": {
                    "Subject": {"Data": email.subject, "Charset": "UTF-8"},
                    "Body": {"Text": {"Data": email.text, "Charset": "UTF-8"}},
                }
            },
        )
        message_id = result.get("MessageId")
        return str(message_id) if message_id else None


def build_email_sender(settings: Settings) -> EmailSender:
    return SesEmailSender(settings) if settings.email_sender == "ses" else LoggingEmailSender()
````

New file `backend/app/core/scanning.py`:

````python
"""Malware scan results for agreement documents (spec 4, section 7).

In AWS, Amazon GuardDuty Malware Protection for S3 scans every new object under the protected
prefix and writes its result to the object tag `GuardDutyMalwareScanStatus`. The app reads that
tag; until it appears the file stays `pending` and cannot be downloaded. Locally and in tests
the fake scanner reads the bytes: the EICAR test string is infected, anything else is clean.
"""

from typing import Literal, Protocol

from app.core.documents import DocumentStore

ScanResult = Literal["pending", "clean", "infected", "failed"]
SCAN_TAG = "GuardDutyMalwareScanStatus"
# GuardDuty's tag values. UNSUPPORTED (for example a password-protected archive) and
# ACCESS_DENIED are treated as failed: such a file is never served.
_TAG_RESULTS: dict[str, ScanResult] = {
    "NO_THREATS_FOUND": "clean",
    "THREATS_FOUND": "infected",
    "UNSUPPORTED": "failed",
    "ACCESS_DENIED": "failed",
    "FAILED": "failed",
}
EICAR = b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"
MAX_FAKE_SCAN_BYTES = 20 * 1024 * 1024


class Scanner(Protocol):
    async def result(self, store: DocumentStore, key: str) -> ScanResult: ...


class GuardDutyTagScanner:
    async def result(self, store: DocumentStore, key: str) -> ScanResult:
        value = (await store.tags(key)).get(SCAN_TAG)
        if value is None:
            return "pending"
        return _TAG_RESULTS.get(value, "failed")


class FakeScanner:
    async def result(self, store: DocumentStore, key: str) -> ScanResult:
        data = await store.get(key, max_bytes=MAX_FAKE_SCAN_BYTES)
        return "infected" if EICAR in data else "clean"


def build_scanner(kind: str) -> Scanner:
    return FakeScanner() if kind == "fake" else GuardDutyTagScanner()
````

Diff for `backend/app/main.py`:

````diff
diff --git a/backend/app/main.py b/backend/app/main.py
index 5224b06..38717ba 100644
--- a/backend/app/main.py
+++ b/backend/app/main.py
@@ -18,12 +18,15 @@ from app.auth.router import router as auth_router
 from app.auth.sessions import SessionStore
 from app.core.config import Settings, get_settings
 from app.core.db import build_engine, build_sessionmaker
+from app.core.documents import DocumentStore, S3DocumentStore
+from app.core.email import EmailSender, build_email_sender
 from app.core.errors import register_error_handlers
 from app.core.health import health_router
 from app.core.logging import configure_logging
 from app.core.media import MediaStore, S3MediaStore
 from app.core.middleware import RequestContextMiddleware
 from app.core.redis import build_redis
+from app.core.scanning import build_scanner
 from app.listings.public_router import router as public_listings_router
 from app.listings.resolver import ListingResolver
 from app.listings.router import router as listings_router
@@ -58,6 +61,8 @@ def create_app(
     idp: IdentityProvider | None = None,
     http_transport: httpx.AsyncBaseTransport | None = None,
     media: MediaStore | None = None,
+    documents: DocumentStore | None = None,
+    email: EmailSender | None = None,
 ) -> FastAPI:
     settings = settings or get_settings()
     configure_logging(settings.log_level)
@@ -82,6 +87,15 @@ def create_app(
             if settings.env == "local" and settings.s3_endpoint_url and settings.media_bucket:
                 await store.ensure_bucket()
             app.state.media = store
+        if documents is not None:
+            app.state.documents = documents
+        else:
+            doc_store = S3DocumentStore(settings)
+            if settings.env == "local" and settings.s3_endpoint_url and settings.documents_bucket:
+                await doc_store.ensure_bucket()
+            app.state.documents = doc_store
+        app.state.scanner = build_scanner(settings.document_scanner)
+        app.state.email = email or build_email_sender(settings)
         try:
             yield
         finally:
````

Diff for `docker-compose.dev-aws.yml`:

````diff
diff --git a/docker-compose.dev-aws.yml b/docker-compose.dev-aws.yml
index 8530f7d..60655a6 100644
--- a/docker-compose.dev-aws.yml
+++ b/docker-compose.dev-aws.yml
@@ -16,6 +16,9 @@ services:
       PP_S3_ENDPOINT_URL: !reset null
       PP_MEDIA_BUCKET: !reset null
       PP_MEDIA_PUBLIC_BASE_URL: !reset null
+      PP_DOCUMENTS_BUCKET: !reset null
+      # The dev documents bucket is scanned by GuardDuty: read its result tag.
+      PP_DOCUMENT_SCANNER: guardduty
       # Temporary credentials from your shell:
       #   eval "$(aws configure export-credentials --profile pp-personal --format env)"; export AWS_REGION=eu-west-2
       AWS_ACCESS_KEY_ID:
````

Diff for `docker-compose.yml`:

````diff
diff --git a/docker-compose.yml b/docker-compose.yml
index b4cc209..fdac65b 100644
--- a/docker-compose.yml
+++ b/docker-compose.yml
@@ -42,6 +42,11 @@ services:
       PP_S3_ENDPOINT_URL: http://moto:5050
       PP_MEDIA_BUCKET: pp-local-media
       PP_MEDIA_PUBLIC_BASE_URL: http://moto:5050/pp-local-media/public
+      # Agreement documents: a second moto bucket; the fake scanner marks files clean (EICAR
+      # infected) and emails are only logged.
+      PP_DOCUMENTS_BUCKET: pp-local-documents
+      PP_DOCUMENT_SCANNER: fake
+      PP_EMAIL_SENDER: log
       # The dev Cognito pool is real AWS: the API's admin calls (invites, disabling
       # users) need the operator's exported credentials, as migrate does.
       AWS_ACCESS_KEY_ID:
````

- [ ] **Step 4: Run the tests and the gate**

```bash
cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest tests/unit tests/integration/test_ready.py tests/integration/test_listing_photos_api.py tests/integration/test_media_wiring.py tests/integration/test_public_listings_api.py -q
```

Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add backend/.env.dev-aws.example backend/.env.example backend/app/core/config.py backend/app/core/documents.py backend/app/core/email.py backend/app/core/scanning.py backend/app/main.py backend/tests/conftest.py backend/tests/fakes.py backend/tests/unit/test_documents_s3.py backend/tests/unit/test_scanning_email.py docker-compose.dev-aws.yml docker-compose.yml
git commit -m "feat(core): agreement document storage, malware scan results and transactional email" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```
