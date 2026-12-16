# Messages and Notifications (Sub-project 7a) Part 01: Schema and the Shared Notification Service

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Read `2026-12-17-messages-00-overview.md` first: its Global Constraints, owner decisions, plan-writer notes and shared contracts apply to every task here.

**Spec:** `docs/superpowers/specs/2026-12-17-messages-notifications-design.md` (binding).

### Task B-1: Migration 0016, models, message permissions and settings

The whole schema of 7a in one migration (shared contracts, "Database"): five agency-owned tables with row-level security and least-privilege grants, the per-person `notification_preferences` table, the new `notification_log` columns and status, two guard triggers, and the permissions `messages.use` (31) and `messages.manage` (32) with their role grants. `NotificationLog` moves from `app/agreements/models.py` to `app/notifications/models.py` (plan-writer note 3). Four settings are added. The test factories every later task uses are appended, and the permission literals in four existing tests change with the seed.

**Files:**

- Modify: `backend/app/agreements/models.py`
- Modify: `backend/app/agreements/notifications.py`
- Modify: `backend/app/core/config.py`
- Create: `backend/app/messages/__init__.py`
- Create: `backend/app/messages/models.py`
- Modify: `backend/app/models_registry.py`
- Create: `backend/app/notifications/__init__.py`
- Create: `backend/app/notifications/models.py`
- Create: `backend/migrations/versions/0016_messages_notifications.py`
- Modify: `backend/tests/factories.py`
- Modify: `backend/tests/integration/test_access_schema.py`
- Modify: `backend/tests/integration/test_agreements_schema.py`
- Modify: `backend/tests/integration/test_auth_routes.py`
- Create: `backend/tests/integration/test_messages_schema.py`
- Modify: `backend/tests/integration/test_reference_data.py`

**Interfaces:**

- `app.messages.models`: `Conversation`, `Message`, `MessageAttachment`, `ConversationRead`; `CONVERSATION_KINDS`, `WRITABLE_TENANCY_STATUSES = ("draft", "active")`, `ATTACHMENT_TYPES`, `SCAN_STATUSES`, `MAX_SUBJECT = 120`, `MAX_BODY = 5000`, `MAX_ATTACHMENTS = 5`.
- `app.notifications.models`: `Notification`, `NotificationPreference`, `NotificationLog` (gains `notification_id`, `channel`); `CATEGORIES`, `TARGET_TYPES`, `CHANNELS`, `DELIVERY_STATUSES`.
- `app.core.config.Settings`: `message_rate_per_hour` (60), `message_attachment_max_bytes` (10485760), `notification_retention_days` (365), `message_retention_years` (6).
- `tests.factories`: `create_conversation(engine, agency_id, property_id, created_by, *, tenancy_id=None, subject="Boiler access", last_message_at=None) -> UUID`; `create_message(engine, agency_id, conversation_id, sender, *, body=..., created_at=None) -> UUID`; `create_attachment(engine, agency_id, conversation_id, uploaded_by, *, message_id=None, scan_status="clean", created_at=None, display_filename="photo.pdf") -> UUID`; `create_notification(engine, agency_id, recipient, target_id, *, type_="message.received", category="messages", target_type="conversation", created_at=None, read=False) -> UUID`.

- [ ] **Step 1: Write the tests**

Diff for `backend/tests/factories.py`:

````diff
diff --git a/backend/tests/factories.py b/backend/tests/factories.py
index 3d800e7..1f7164c 100644
--- a/backend/tests/factories.py
+++ b/backend/tests/factories.py
@@ -833,3 +833,145 @@ async def complete_agreement(engine: AsyncEngine, agency_id: UUID, tenancy_id: U
         ).scalar_one()
     if open_one:
         await set_agreement_state(engine, agency_id, tenancy_id, "completed")
+
+
+async def create_conversation(
+    engine: AsyncEngine,
+    agency_id: UUID,
+    property_id: UUID,
+    created_by: UUID,
+    *,
+    tenancy_id: UUID | None = None,
+    subject: str = "Boiler access",
+    last_message_at: datetime | None = None,
+) -> UUID:
+    """A conversation without messages: a tenancy conversation when `tenancy_id` is given,
+    otherwise a property conversation."""
+    async with engine.begin() as conn:
+        await _scoped(conn, agency_id)
+        conversation_id: UUID = (
+            await conn.execute(
+                text(
+                    "INSERT INTO conversations (agency_id, kind, property_id, tenancy_id, "
+                    "subject, created_by, last_message_at) VALUES (:a, :k, :p, :t, :s, :by, "
+                    "coalesce(CAST(:at AS timestamptz), now())) RETURNING id"
+                ),
+                {
+                    "a": agency_id,
+                    "k": "tenancy" if tenancy_id else "property",
+                    "p": property_id,
+                    "t": tenancy_id,
+                    "s": subject,
+                    "by": created_by,
+                    "at": last_message_at,
+                },
+            )
+        ).scalar_one()
+    return conversation_id
+
+
+async def create_message(
+    engine: AsyncEngine,
+    agency_id: UUID,
+    conversation_id: UUID,
+    sender: UUID,
+    *,
+    body: str = "Can you come on Tuesday?",
+    created_at: datetime | None = None,
+) -> UUID:
+    """A message, moving the conversation's last_message_at to its time."""
+    async with engine.begin() as conn:
+        await _scoped(conn, agency_id)
+        row = (
+            await conn.execute(
+                text(
+                    "INSERT INTO messages (agency_id, conversation_id, sender_user_id, body, "
+                    "created_at) VALUES (:a, :c, :s, :b, coalesce(CAST(:at AS timestamptz), "
+                    "now())) RETURNING id, created_at"
+                ),
+                {"a": agency_id, "c": conversation_id, "s": sender, "b": body, "at": created_at},
+            )
+        ).one()
+        await conn.execute(
+            text(
+                "UPDATE conversations SET last_message_at = greatest(last_message_at, :at) "
+                "WHERE id = :c"
+            ),
+            {"c": conversation_id, "at": row[1]},
+        )
+    message_id: UUID = row[0]
+    return message_id
+
+
+async def create_attachment(
+    engine: AsyncEngine,
+    agency_id: UUID,
+    conversation_id: UUID,
+    uploaded_by: UUID,
+    *,
+    message_id: UUID | None = None,
+    scan_status: str = "clean",
+    created_at: datetime | None = None,
+    display_filename: str = "photo.pdf",
+) -> UUID:
+    attachment_id = uuid.uuid4()
+    async with engine.begin() as conn:
+        await _scoped(conn, agency_id)
+        await conn.execute(
+            text(
+                "INSERT INTO message_attachments (id, agency_id, conversation_id, message_id, "
+                "uploaded_by, object_key, display_filename, content_type, size_bytes, sha256, "
+                "scan_status, created_at) VALUES (:id, :a, :c, :m, :by, :key, :name, "
+                "'application/pdf', 26, :sha, :scan, coalesce(CAST(:at AS timestamptz), now()))"
+            ),
+            {
+                "id": attachment_id,
+                "a": agency_id,
+                "c": conversation_id,
+                "m": message_id,
+                "by": uploaded_by,
+                "key": f"messages/{agency_id}/{conversation_id}/{attachment_id}",
+                "name": display_filename,
+                "sha": "0" * 64,
+                "scan": scan_status,
+                "at": created_at,
+            },
+        )
+    return attachment_id
+
+
+async def create_notification(
+    engine: AsyncEngine,
+    agency_id: UUID,
+    recipient: UUID,
+    target_id: UUID,
+    *,
+    type_: str = "message.received",
+    category: str = "messages",
+    target_type: str = "conversation",
+    created_at: datetime | None = None,
+    read: bool = False,
+) -> UUID:
+    async with engine.begin() as conn:
+        await _scoped(conn, agency_id)
+        notification_id: UUID = (
+            await conn.execute(
+                text(
+                    "INSERT INTO notifications (agency_id, recipient_user_id, type, category, "
+                    "target_type, target_id, read_at, created_at) VALUES (:a, :u, :t, :c, :tt, "
+                    ":tid, CASE WHEN :read THEN now() END, "
+                    "coalesce(CAST(:at AS timestamptz), now())) RETURNING id"
+                ),
+                {
+                    "a": agency_id,
+                    "u": recipient,
+                    "t": type_,
+                    "c": category,
+                    "tt": target_type,
+                    "tid": target_id,
+                    "read": read,
+                    "at": created_at,
+                },
+            )
+        ).scalar_one()
+    return notification_id
````

Diff for `backend/tests/integration/test_access_schema.py`:

````diff
diff --git a/backend/tests/integration/test_access_schema.py b/backend/tests/integration/test_access_schema.py
index 799daf8..d69f376 100644
--- a/backend/tests/integration/test_access_schema.py
+++ b/backend/tests/integration/test_access_schema.py
@@ -53,12 +53,13 @@ async def test_roles_and_permissions_seeded(migrator_engine: AsyncEngine) -> Non
         "staff.remove",
         "staff.view",
     }
-    # agreements.view and agreements.sign: migration 0015.
+    # agreements.view and agreements.sign: migration 0015; messages.use: migration 0016.
     assert set(tenant_perms) == {
         "profile.view",
         "tenancies.view",
         "agreements.view",
         "agreements.sign",
+        "messages.use",
     }
 
 
````

Diff for `backend/tests/integration/test_agreements_schema.py`:

````diff
diff --git a/backend/tests/integration/test_agreements_schema.py b/backend/tests/integration/test_agreements_schema.py
index 692264a..8e985e6 100644
--- a/backend/tests/integration/test_agreements_schema.py
+++ b/backend/tests/integration/test_agreements_schema.py
@@ -106,7 +106,6 @@ async def test_insert_with_other_agency_id_rejected(
         "UPDATE agreement_files SET object_key = 'x' WHERE agreement_id = :ag",
         "UPDATE agreement_files SET sha256 = repeat('a', 64) WHERE agreement_id = :ag",
         "UPDATE agreement_events SET action = 'complete' WHERE agreement_id = :ag",
-        "DELETE FROM notification_log WHERE agency_id IS NOT NULL",
     ],
 )
 async def test_files_and_events_are_immutable_for_the_runtime_role(
````

Diff for `backend/tests/integration/test_auth_routes.py`:

````diff
diff --git a/backend/tests/integration/test_auth_routes.py b/backend/tests/integration/test_auth_routes.py
index 7eec1f2..1959c77 100644
--- a/backend/tests/integration/test_auth_routes.py
+++ b/backend/tests/integration/test_auth_routes.py
@@ -52,6 +52,7 @@ async def test_invited_landlord_logs_in_and_membership_activates(
         "applications.decide",
         "applications.view",
         "listings.manage_own",
+        "messages.use",
         "profile.view",
         "properties.manage_own",
         "properties.set_approval",
````

New file `backend/tests/integration/test_messages_schema.py`:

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
    create_attachment,
    create_conversation,
    create_message,
    create_notification,
    create_property,
    create_tenancy,
    create_user,
)
from tests.rls_helpers import assert_agency_isolated, assert_write_rejected, forced_rls_tables

pytestmark = pytest.mark.integration
BACKEND = Path(__file__).resolve().parents[2]
TABLES = ["conversations", "messages", "message_attachments", "conversation_reads", "notifications"]


async def _scoped_exec(engine: AsyncEngine, agency: UUID, sql: str, **params: object) -> None:
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        await conn.execute(text(sql), params)


async def _world(engine: AsyncEngine) -> dict[str, UUID]:
    agency = await create_agency(engine)
    prop = await create_property(engine, agency)
    tenancy = await create_tenancy(engine, agency, prop, status="active")
    tenant = await create_user(engine)
    await add_tenancy_tenant(engine, agency, tenancy, user_id=tenant, is_lead=True)
    conversation = await create_conversation(engine, agency, prop, tenant, tenancy_id=tenancy)
    message = await create_message(engine, agency, conversation, tenant)
    attachment = await create_attachment(
        engine, agency, conversation, tenant, message_id=message, scan_status="pending"
    )
    unsent = await create_attachment(engine, agency, conversation, tenant)
    notification = await create_notification(engine, agency, tenant, conversation)
    await _scoped_exec(
        engine,
        agency,
        "INSERT INTO conversation_reads (agency_id, conversation_id, user_id, last_read_at) "
        "VALUES (:a, :c, :u, now())",
        a=agency,
        c=conversation,
        u=tenant,
    )
    return {
        "agency": agency,
        "property": prop,
        "tenancy": tenancy,
        "tenant": tenant,
        "conversation": conversation,
        "message": message,
        "attachment": attachment,
        "unsent": unsent,
        "notification": notification,
    }


@pytest.fixture
async def two(migrator_engine: AsyncEngine) -> dict[str, dict[str, UUID]]:
    return {"a": await _world(migrator_engine), "b": await _world(migrator_engine)}


async def test_rls_enabled_and_forced_on_agency_tables(app_engine: AsyncEngine) -> None:
    assert await forced_rls_tables(app_engine, TABLES) == set(TABLES)
    # Preferences are per person across workspaces, like users (spec 5.7).
    assert await forced_rls_tables(app_engine, ["notification_preferences"]) == set()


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
        "INSERT INTO messages (agency_id, conversation_id, sender_user_id, body) "
        "VALUES (:b, :bc, :u, 'Hi')",
        "INSERT INTO notifications (agency_id, recipient_user_id, type, category, target_type, "
        "target_id) VALUES (:b, :u, 'message.received', 'messages', 'conversation', :bc)",
        "INSERT INTO conversation_reads (agency_id, conversation_id, user_id, last_read_at) "
        "VALUES (:b, :bc, :u, now())",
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
        params={"b": b["agency"], "bc": b["conversation"], "u": a["tenant"]},
    )


@pytest.mark.parametrize(
    ("sql", "constraint"),
    [
        (
            "INSERT INTO conversations (agency_id, kind, property_id, subject, created_by, "
            "last_message_at) VALUES (:a, 'property', :bp, 'Hi', :u, now())",
            "conversations_agency_id_property_id_fkey",
        ),
        (
            "INSERT INTO conversations (agency_id, kind, property_id, tenancy_id, subject, "
            "created_by, last_message_at) VALUES (:a, 'tenancy', :p, :bt, 'Hi', :u, now())",
            "conversations_agency_id_tenancy_id_fkey",
        ),
        (
            "INSERT INTO messages (agency_id, conversation_id, sender_user_id, body) "
            "VALUES (:a, :bc, :u, 'Hi')",
            "messages_agency_id_conversation_id_fkey",
        ),
    ],
)
async def test_composite_foreign_keys_refuse_other_agency_records(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]], sql: str, constraint: str
) -> None:
    a, b = two["a"], two["b"]
    with pytest.raises(IntegrityError, match=constraint):
        await _scoped_exec(
            migrator_engine,
            a["agency"],
            sql,
            a=a["agency"],
            p=a["property"],
            bp=b["property"],
            bt=b["tenancy"],
            bc=b["conversation"],
            u=a["tenant"],
        )


@pytest.mark.parametrize(
    ("sql", "constraint"),
    [
        ("UPDATE conversations SET kind = 'property' WHERE id = :c", "conversations_kind_fields"),
        ("UPDATE conversations SET kind = 'other' WHERE id = :c", "conversations_kind_check"),
        ("UPDATE conversations SET subject = '' WHERE id = :c", "conversations_subject_length"),
        (
            "UPDATE conversations SET subject = repeat('a', 121) WHERE id = :c",
            "conversations_subject_length",
        ),
        (
            "INSERT INTO messages (agency_id, conversation_id, sender_user_id, body) "
            "VALUES (:a, :c, :u, repeat('a', 5001))",
            "messages_body_length",
        ),
        (
            "INSERT INTO messages (agency_id, conversation_id, sender_user_id, body) "
            "VALUES (:a, :c, :u, '')",
            "messages_body_length",
        ),
        (
            "UPDATE message_attachments SET content_type = 'text/html' WHERE id = :f",
            "message_attachments_content_type_check",
        ),
        (
            "UPDATE message_attachments SET size_bytes = 10485761 WHERE id = :f",
            "message_attachments_size_bytes_check",
        ),
        (
            "UPDATE notifications SET category = 'rent' WHERE id = :n",
            "notifications_category_check",
        ),
        (
            "UPDATE notifications SET target_type = 'listing' WHERE id = :n",
            "notifications_target_type_check",
        ),
        (
            "INSERT INTO notification_preferences (user_id, category, email_enabled) "
            "VALUES (:u, 'rent', false)",
            "notification_preferences_category_check",
        ),
    ],
)
async def test_check_constraints(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]], sql: str, constraint: str
) -> None:
    a = two["a"]
    with pytest.raises(IntegrityError, match=constraint):
        await _scoped_exec(
            migrator_engine,
            a["agency"],
            sql,
            a=a["agency"],
            c=a["conversation"],
            u=a["tenant"],
            f=a["attachment"],
            n=a["notification"],
        )


@pytest.mark.parametrize(
    ("sql", "expect"),
    [
        ("DELETE FROM messages WHERE id = :m", "permission denied"),
        ("DELETE FROM conversations WHERE id = :c", "permission denied"),
        ("DELETE FROM message_attachments WHERE id = :f", "permission denied"),
        ("UPDATE messages SET sender_user_id = :u WHERE id = :m", "permission denied"),
        ("UPDATE conversations SET kind = 'property' WHERE id = :c", "permission denied"),
        ("UPDATE notifications SET type = 'x' WHERE id = :n", "permission denied"),
        ("UPDATE messages SET body = 'Edited' WHERE id = :m", "can only be blanked"),
        ("UPDATE messages SET blanked_at = now() WHERE id = :m", "can only be blanked"),
        (
            "UPDATE message_attachments SET display_filename = 'other.pdf' WHERE id = :f",
            "change only to blank at purge",
        ),
        (
            "UPDATE message_attachments SET message_id = NULL WHERE id = :f",
            "set once",
        ),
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
            "m": a["message"],
            "c": a["conversation"],
            "f": a["attachment"],
            "n": a["notification"],
            "u": a["tenant"],
        },
        expect=expect,
    )


async def test_blanking_scan_results_and_purge_are_allowed_once(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    await _scoped_exec(
        app_engine,
        a["agency"],
        "UPDATE messages SET body = '', blanked_at = now() WHERE id = :m",
        m=a["message"],
    )
    with pytest.raises(IntegrityError, match="can only be blanked"):
        await _scoped_exec(
            app_engine,
            a["agency"],
            "UPDATE messages SET body = '', blanked_at = now() + interval '1 day' WHERE id = :m",
            m=a["message"],
        )
    await _scoped_exec(
        app_engine,
        a["agency"],
        "UPDATE message_attachments SET scan_status = 'clean' WHERE id = :f",
        f=a["attachment"],
    )
    with pytest.raises(IntegrityError, match="scan result is final"):
        await _scoped_exec(
            app_engine,
            a["agency"],
            "UPDATE message_attachments SET scan_status = 'infected' WHERE id = :f",
            f=a["attachment"],
        )
    await _scoped_exec(
        app_engine,
        a["agency"],
        "UPDATE message_attachments SET message_id = :m WHERE id = :f",
        m=a["message"],
        f=a["unsent"],
    )
    await _scoped_exec(
        app_engine,
        a["agency"],
        "UPDATE message_attachments SET display_filename = '', purged_at = now() WHERE id = :f",
        f=a["attachment"],
    )
    with pytest.raises(IntegrityError, match="purge is final"):
        await _scoped_exec(
            app_engine,
            a["agency"],
            "UPDATE message_attachments SET purged_at = NULL WHERE id = :f",
            f=a["attachment"],
        )
    await _scoped_exec(
        app_engine,
        a["agency"],
        "UPDATE conversations SET subject = '', purged_at = now() WHERE id = :c",
        c=a["conversation"],
    )


async def test_notification_log_links_entries_and_records_suppressed(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a = two["a"]
    await _scoped_exec(
        app_engine,
        a["agency"],
        "INSERT INTO notification_log (agency_id, recipient_user_id, type, status, "
        "notification_id) VALUES (:a, :u, 'message.received', 'suppressed', :n)",
        a=a["agency"],
        u=a["tenant"],
        n=a["notification"],
    )
    await _scoped_exec(
        app_engine, a["agency"], "DELETE FROM notifications WHERE id = :n", n=a["notification"]
    )
    async with app_engine.begin() as conn:
        await conn.execute(
            text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(a["agency"])}
        )
        row = (
            await conn.execute(
                text(
                    "SELECT channel, status, notification_id FROM notification_log "
                    "WHERE recipient_user_id = :u"
                ),
                {"u": a["tenant"]},
            )
        ).one()
        assert tuple(row) == ("email", "suppressed", None)  # ON DELETE SET NULL
        await conn.execute(
            text("DELETE FROM notification_log WHERE recipient_user_id = :u"), {"u": a["tenant"]}
        )
    with pytest.raises(IntegrityError, match="notification_log_channel_check"):
        await _scoped_exec(
            app_engine,
            a["agency"],
            "INSERT INTO notification_log (agency_id, recipient_user_id, type, status, channel) "
            "VALUES (:a, :u, 'message.received', 'sent', 'sms')",
            a=a["agency"],
            u=a["tenant"],
        )


async def test_preferences_are_writable_by_the_runtime_role(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    user = two["a"]["tenant"]
    async with app_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO notification_preferences (user_id, category, email_enabled) "
                "VALUES (:u, 'messages', false)"
            ),
            {"u": user},
        )
        await conn.execute(
            text("UPDATE notification_preferences SET email_enabled = true WHERE user_id = :u"),
            {"u": user},
        )
        await conn.execute(
            text("DELETE FROM notification_preferences WHERE user_id = :u"), {"u": user}
        )


async def test_permissions_and_grants_are_seeded(migrator_engine: AsyncEngine) -> None:
    async with migrator_engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT p.id, p.key, array_agg(r.key ORDER BY r.key) FROM permissions p "
                "JOIN role_permissions rp ON rp.permission_id = p.id "
                "JOIN roles r ON r.id = rp.role_id WHERE p.key LIKE 'messages.%' "
                "GROUP BY p.id, p.key ORDER BY p.id"
            )
        )
        seeded = [(r[0], r[1], r[2]) for r in rows]
    assert seeded == [
        (
            31,
            "messages.use",
            ["agency_admin", "agency_staff", "applicant", "landlord", "owner_landlord", "tenant"],
        ),
        (32, "messages.manage", ["agency_admin", "agency_staff", "owner_landlord"]),
    ]


async def test_downgrade_drops_messaging_and_suppressed_logs_then_upgrade_restores(
    migrated_db: dict[str, str], migrator_engine: AsyncEngine
) -> None:
    agency = await create_agency(migrator_engine)
    user = await create_user(migrator_engine)
    for status in ("sent", "suppressed"):
        await _scoped_exec(
            migrator_engine,
            agency,
            "INSERT INTO notification_log (agency_id, recipient_user_id, type, status) "
            "VALUES (:a, :u, 'agreement.released', :s)",
            a=agency,
            u=user,
            s=status,
        )
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "migrations"))
    cfg.set_main_option("sqlalchemy.url", migrated_db["migrator"])
    await asyncio.to_thread(command.downgrade, cfg, "0015")
    try:
        async with migrator_engine.connect() as conn:
            tables = (
                await conn.execute(
                    text(
                        "SELECT to_regclass('conversations'), to_regclass('notifications'), "
                        "to_regclass('notification_preferences')"
                    )
                )
            ).one()
            statuses = (
                (
                    await conn.execute(
                        text("SELECT status FROM notification_log WHERE recipient_user_id = :u"),
                        {"u": user},
                    )
                )
                .scalars()
                .all()
            )
            permissions = (
                await conn.execute(
                    text("SELECT count(*) FROM permissions WHERE key LIKE 'messages.%'")
                )
            ).scalar_one()
        assert tuple(tables) == (None, None, None)
        assert statuses == ["sent"]
        assert permissions == 0
    finally:
        await asyncio.to_thread(command.upgrade, cfg, "head")
    async with migrator_engine.connect() as conn:
        channel = (
            await conn.execute(
                text("SELECT channel FROM notification_log WHERE recipient_user_id = :u"),
                {"u": user},
            )
        ).scalar_one()
    assert channel == "email"
````

Diff for `backend/tests/integration/test_reference_data.py`:

````diff
diff --git a/backend/tests/integration/test_reference_data.py b/backend/tests/integration/test_reference_data.py
index 7b2a8dd..9c9e8ff 100644
--- a/backend/tests/integration/test_reference_data.py
+++ b/backend/tests/integration/test_reference_data.py
@@ -31,6 +31,8 @@ EXPECTED = {
         "viewings.manage",
         "agreements.view",
         "agreements.manage",
+        "messages.use",
+        "messages.manage",
     },
     "agency_staff": {
         "staff.view",
@@ -48,6 +50,8 @@ EXPECTED = {
         "viewings.manage",
         "agreements.view",
         "agreements.manage",
+        "messages.use",
+        "messages.manage",
     },
     # properties.manage_own and listings.manage_own: migration 0012.
     "landlord": {
@@ -63,9 +67,16 @@ EXPECTED = {
         "agreements.view",
         "agreements.approve",
         "agreements.sign",
+        "messages.use",
+    },
+    # agreements.*: migration 0015; messages.use: migration 0016.
+    "tenant": {
+        "profile.view",
+        "tenancies.view",
+        "agreements.view",
+        "agreements.sign",
+        "messages.use",
     },
-    # agreements.*: migration 0015.
-    "tenant": {"profile.view", "tenancies.view", "agreements.view", "agreements.sign"},
     # viewings.*: migration 0014.
     "applicant": {
         "profile.view",
@@ -75,6 +86,7 @@ EXPECTED = {
         "viewings.request",
         "agreements.view",
         "agreements.sign",
+        "messages.use",
     },
     # agency_admin's grants without staff management, plus workspace.manage (migration 0011).
     "owner_landlord": {
@@ -96,6 +108,8 @@ EXPECTED = {
         "agreements.view",
         "agreements.manage",
         "agreements.sign",
+        "messages.use",
+        "messages.manage",
     },
     # Migration 0013: the platform operator (never a membership role).
     "platform_operator": {
````

- [ ] **Step 2: Run them and see them fail**

```bash
cd backend && uv run pytest tests/integration/test_messages_schema.py tests/integration/test_access_schema.py tests/integration/test_agreements_schema.py tests/integration/test_auth_routes.py tests/integration/test_reference_data.py -q
```

Expected: `test_messages_schema.py` fails at import of `app.messages.models` (and the migration has no revision `0016`); the seeded-permission tests fail on the missing `messages.*` keys.

- [ ] **Step 3: Implement**

Diff for `backend/app/agreements/models.py`:

````diff
diff --git a/backend/app/agreements/models.py b/backend/app/agreements/models.py
index 6017668..7a0f2e6 100644
--- a/backend/app/agreements/models.py
+++ b/backend/app/agreements/models.py
@@ -151,18 +151,3 @@ class AgreementEvent(Base):
     signer_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
     reason: Mapped[str | None] = mapped_column(Text)
     created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
-
-
-class NotificationLog(Base):
-    __tablename__ = "notification_log"
-    id: Mapped[uuid.UUID] = mapped_column(
-        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
-    )
-    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("agencies.id"))
-    recipient_user_id: Mapped[uuid.UUID | None] = mapped_column(
-        UUID(as_uuid=True), ForeignKey("users.id")
-    )
-    type: Mapped[str] = mapped_column(Text)
-    status: Mapped[str] = mapped_column(Text)
-    provider_message_id: Mapped[str | None] = mapped_column(Text)
-    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
````

Diff for `backend/app/agreements/notifications.py`:

````diff
diff --git a/backend/app/agreements/notifications.py b/backend/app/agreements/notifications.py
index f6bf4ea..7d96ec0 100644
--- a/backend/app/agreements/notifications.py
+++ b/backend/app/agreements/notifications.py
@@ -12,11 +12,11 @@ from sqlalchemy import insert, select
 
 from app.access.models import User
 from app.agreements import repository as repo
-from app.agreements.models import NotificationLog
 from app.agreements.service import current_unsigned
 from app.auth.deps import Ctx
 from app.core.db import set_db_scope
 from app.core.email import Email, EmailSender
+from app.notifications.models import NotificationLog
 from app.properties import repository as property_repo
 
 log = logging.getLogger(__name__)
````

Diff for `backend/app/core/config.py`:

````diff
diff --git a/backend/app/core/config.py b/backend/app/core/config.py
index 249f38e..66c1b2e 100644
--- a/backend/app/core/config.py
+++ b/backend/app/core/config.py
@@ -72,6 +72,14 @@ class Settings(BaseSettings):
     # without email), "ses" sends through Amazon SES from `email_from`.
     email_sender: Literal["log", "ses"] = "log"
     email_from: str = ""
+    # Messages and notifications (spec 7a, section 5.9). Successful messages per user per hour,
+    # counted like viewing_request_rate_per_hour; the attachment size limit; how long in-app
+    # notifications and delivery logs are kept; how long conversations are kept after their
+    # tenancy ends (cancelled tenancies use cancelled_agreement_retention_days).
+    message_rate_per_hour: int = Field(60, ge=1)
+    message_attachment_max_bytes: int = Field(10_485_760, ge=1, le=10_485_760)
+    notification_retention_days: int = Field(365, ge=1, le=3650)
+    message_retention_years: int = Field(6, ge=1, le=50)
 
     db_pool_size: int = Field(5, ge=1, le=50)
     db_max_overflow: int = Field(5, ge=0, le=50)
````

New file `backend/app/messages/__init__.py` (empty file):

````python
````

New file `backend/app/messages/models.py`:

````python
import uuid
from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, ForeignKeyConstraint, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.access.models import Base

CONVERSATION_KINDS = ("tenancy", "property")
# Tenancy conversations stay writable while the tenancy is one of these (spec D3).
WRITABLE_TENANCY_STATUSES = ("draft", "active")
ATTACHMENT_TYPES = ("application/pdf", "image/jpeg", "image/png")
SCAN_STATUSES = ("pending", "clean", "infected", "failed")
MAX_SUBJECT = 120
MAX_BODY = 5000
MAX_ATTACHMENTS = 5


class Conversation(Base):
    __tablename__ = "conversations"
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
    kind: Mapped[str] = mapped_column(Text)
    property_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    tenancy_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    subject: Mapped[str] = mapped_column(Text)
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    last_message_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (
        ForeignKeyConstraint(
            ["agency_id", "conversation_id"], ["conversations.agency_id", "conversations.id"]
        ),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    conversation_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    sender_user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    body: Mapped[str] = mapped_column(Text)
    blanked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class MessageAttachment(Base):
    __tablename__ = "message_attachments"
    __table_args__ = (
        ForeignKeyConstraint(
            ["agency_id", "conversation_id"], ["conversations.agency_id", "conversations.id"]
        ),
        ForeignKeyConstraint(["agency_id", "message_id"], ["messages.agency_id", "messages.id"]),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    conversation_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    message_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    uploaded_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    object_key: Mapped[str] = mapped_column(Text, unique=True)
    display_filename: Mapped[str] = mapped_column(Text)
    content_type: Mapped[str] = mapped_column(Text)
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(Text)
    scan_status: Mapped[str] = mapped_column(Text, server_default="pending")
    purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ConversationRead(Base):
    __tablename__ = "conversation_reads"
    __table_args__ = (
        ForeignKeyConstraint(
            ["agency_id", "conversation_id"], ["conversations.agency_id", "conversations.id"]
        ),
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    conversation_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), primary_key=True
    )
    last_read_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
````

Diff for `backend/app/models_registry.py`:

````diff
diff --git a/backend/app/models_registry.py b/backend/app/models_registry.py
index c989680..1c02712 100644
--- a/backend/app/models_registry.py
+++ b/backend/app/models_registry.py
@@ -9,6 +9,8 @@ from app.agreements import models as agreements_models
 from app.applications import models as applications_models
 from app.listings import models as listings_models
 from app.marketplace import models as marketplace_models
+from app.messages import models as messages_models
+from app.notifications import models as notifications_models
 from app.properties import models as properties_models
 from app.tenancies import models as tenancies_models
 from app.viewings import models as viewings_models
@@ -20,6 +22,8 @@ __all__ = [
     "applications_models",
     "listings_models",
     "marketplace_models",
+    "messages_models",
+    "notifications_models",
     "properties_models",
     "tenancies_models",
     "viewings_models",
````

New file `backend/app/notifications/__init__.py` (empty file):

````python
````

New file `backend/app/notifications/models.py`:

````python
import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.access.models import Base

# Preference categories (spec D9); sub-projects 6, 8 and 9 add theirs with the check constraint.
CATEGORIES = ("agreements", "messages")
TARGET_TYPES = ("agreement", "conversation")
CHANNELS = ("email",)
# `skipped`: recipient erased or target gone; `suppressed`: the recipient's preference is off.
DELIVERY_STATUSES = ("sent", "failed", "skipped", "suppressed")


class Notification(Base):
    """An in-app entry (spec 5.5). No text: titles are composed when read (spec D14)."""

    __tablename__ = "notifications"
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("agencies.id"))
    recipient_user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    type: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(Text)
    target_type: Mapped[str] = mapped_column(Text)
    target_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class NotificationPreference(Base):
    """Per person, not per workspace (spec D10); a missing row means email on."""

    __tablename__ = "notification_preferences"
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), primary_key=True
    )
    category: Mapped[str] = mapped_column(Text, primary_key=True)
    email_enabled: Mapped[bool] = mapped_column(Boolean)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class NotificationLog(Base):
    """One row per delivery attempt (migration 0015, extended by 0016). Never an address,
    subject or body."""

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
    notification_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("notifications.id", ondelete="SET NULL")
    )
    channel: Mapped[str] = mapped_column(Text, server_default="email")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
````

New file `backend/migrations/versions/0016_messages_notifications.py`:

````python
"""messages and notifications: conversations, messages, attachments, read state, in-app
notifications, notification preferences, the extended notification log and the two message
permissions

Revision ID: 0016
Revises: 0015
"""

from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None

AGENCY = "nullif(current_setting('app.agency_id', true), '')::uuid"
# Agency-owned tables (Foundation rules): row-level security enabled and forced.
AGENCY_TABLES = (
    "conversations",
    "messages",
    "message_attachments",
    "conversation_reads",
    "notifications",
)
NEW_TABLES = (*AGENCY_TABLES, "notification_preferences")
MESSAGE_PERMISSIONS = ("messages.use", "messages.manage")
# Spec section 5.8. owner_landlord is listed explicitly: migration 0011 copied the agency admin's
# permissions once and does not follow later additions.
ROLE_GRANTS = {
    "messages.use": (
        "agency_admin",
        "agency_staff",
        "owner_landlord",
        "landlord",
        "tenant",
        "applicant",
    ),
    "messages.manage": ("agency_admin", "agency_staff", "owner_landlord"),
}
# Widened by later sub-projects (rent, inspections, issues, tenancy).
CATEGORIES = "'agreements', 'messages'"

UPGRADE = [
    """
    CREATE TABLE conversations (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL REFERENCES agencies (id),
      kind text NOT NULL CHECK (kind IN ('tenancy', 'property')),
      property_id uuid NOT NULL,
      tenancy_id uuid,
      subject text NOT NULL,
      created_by uuid NOT NULL REFERENCES users (id),
      last_message_at timestamptz NOT NULL,
      purged_at timestamptz,
      created_at timestamptz NOT NULL DEFAULT now(),
      updated_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (agency_id, id),
      FOREIGN KEY (agency_id, property_id) REFERENCES properties (agency_id, id),
      FOREIGN KEY (agency_id, tenancy_id) REFERENCES tenancies (agency_id, id),
      CONSTRAINT conversations_kind_fields CHECK ((kind = 'tenancy') = (tenancy_id IS NOT NULL)),
      CONSTRAINT conversations_subject_length CHECK (
        char_length(subject) BETWEEN 1 AND 120 OR (subject = '' AND purged_at IS NOT NULL)
      )
    )
    """,
    """
    CREATE INDEX conversations_agency_recent_idx
      ON conversations (agency_id, last_message_at DESC)
    """,
    "CREATE INDEX conversations_tenancy_idx ON conversations (tenancy_id)",
    "CREATE INDEX conversations_property_idx ON conversations (property_id, kind)",
    """
    CREATE TABLE messages (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL,
      conversation_id uuid NOT NULL,
      sender_user_id uuid NOT NULL REFERENCES users (id),
      body text NOT NULL,
      blanked_at timestamptz,
      created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (agency_id, id),
      FOREIGN KEY (agency_id, conversation_id) REFERENCES conversations (agency_id, id),
      CONSTRAINT messages_body_length CHECK (
        (blanked_at IS NULL AND char_length(body) BETWEEN 1 AND 5000)
        OR (blanked_at IS NOT NULL AND body = '')
      )
    )
    """,
    "CREATE INDEX messages_conversation_idx ON messages (conversation_id, created_at)",
    """
    CREATE TABLE message_attachments (
      id uuid PRIMARY KEY,
      agency_id uuid NOT NULL,
      conversation_id uuid NOT NULL,
      message_id uuid,
      uploaded_by uuid NOT NULL REFERENCES users (id),
      object_key text NOT NULL UNIQUE,
      display_filename text NOT NULL CHECK (char_length(display_filename) <= 200),
      content_type text NOT NULL
        CHECK (content_type IN ('application/pdf', 'image/jpeg', 'image/png')),
      size_bytes bigint NOT NULL CHECK (size_bytes BETWEEN 1 AND 10485760),
      sha256 text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
      scan_status text NOT NULL DEFAULT 'pending'
        CHECK (scan_status IN ('pending', 'clean', 'infected', 'failed')),
      purged_at timestamptz,
      created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (agency_id, id),
      FOREIGN KEY (agency_id, conversation_id) REFERENCES conversations (agency_id, id),
      FOREIGN KEY (agency_id, message_id) REFERENCES messages (agency_id, id)
    )
    """,
    "CREATE INDEX message_attachments_message_idx ON message_attachments (message_id)",
    """
    CREATE INDEX message_attachments_unsent_idx ON message_attachments (created_at)
      WHERE message_id IS NULL
    """,
    """
    CREATE TABLE conversation_reads (
      agency_id uuid NOT NULL,
      conversation_id uuid NOT NULL,
      user_id uuid NOT NULL REFERENCES users (id),
      last_read_at timestamptz NOT NULL,
      PRIMARY KEY (conversation_id, user_id),
      FOREIGN KEY (agency_id, conversation_id) REFERENCES conversations (agency_id, id)
    )
    """,
    "CREATE INDEX conversation_reads_user_idx ON conversation_reads (user_id)",
    f"""
    CREATE TABLE notifications (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL REFERENCES agencies (id),
      recipient_user_id uuid NOT NULL REFERENCES users (id),
      type text NOT NULL CHECK (char_length(type) BETWEEN 1 AND 60),
      category text NOT NULL CHECK (category IN ({CATEGORIES})),
      target_type text NOT NULL CHECK (target_type IN ('agreement', 'conversation')),
      target_id uuid NOT NULL,
      read_at timestamptz,
      created_at timestamptz NOT NULL DEFAULT now()
    )
    """,
    """
    CREATE INDEX notifications_recipient_idx
      ON notifications (recipient_user_id, agency_id, created_at DESC)
    """,
    """
    CREATE INDEX notifications_unread_idx ON notifications (recipient_user_id, agency_id)
      WHERE read_at IS NULL
    """,
    "CREATE INDEX notifications_target_idx ON notifications (target_id)",
    "CREATE INDEX notifications_created_idx ON notifications (created_at)",
    # Not agency-owned: preferences are per person across every workspace (spec D10), like users.
    f"""
    CREATE TABLE notification_preferences (
      user_id uuid NOT NULL REFERENCES users (id),
      category text NOT NULL CHECK (category IN ({CATEGORIES})),
      email_enabled boolean NOT NULL,
      updated_at timestamptz NOT NULL DEFAULT now(),
      PRIMARY KEY (user_id, category)
    )
    """,
    # --- notification_log (0015): link to the in-app entry, channel, the suppressed status -----
    """
    ALTER TABLE notification_log ADD COLUMN notification_id uuid
      REFERENCES notifications (id) ON DELETE SET NULL
    """,
    """
    ALTER TABLE notification_log ADD COLUMN channel text NOT NULL DEFAULT 'email'
      CHECK (channel IN ('email'))
    """,
    "ALTER TABLE notification_log DROP CONSTRAINT notification_log_status_check",
    """
    ALTER TABLE notification_log ADD CONSTRAINT notification_log_status_check
      CHECK (status IN ('sent', 'failed', 'skipped', 'suppressed'))
    """,
    """
    CREATE INDEX notification_log_recipient_idx ON notification_log (recipient_user_id, created_at)
    """,
    "CREATE INDEX notification_log_notification_idx ON notification_log (notification_id)",
    "CREATE INDEX notification_log_created_idx ON notification_log (created_at)",
    # --- Guards ---------------------------------------------------------------------------------
    # Messages are a record (spec D5): the only change is blanking by erasure or retention.
    """
    CREATE FUNCTION messages_guard() RETURNS trigger LANGUAGE plpgsql AS $fn$
    BEGIN
      IF NEW.blanked_at IS NULL OR NEW.body <> ''
         OR (OLD.blanked_at IS NOT NULL AND NEW.blanked_at IS DISTINCT FROM OLD.blanked_at) THEN
        RAISE EXCEPTION 'messages can only be blanked' USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER messages_guard BEFORE UPDATE ON messages
      FOR EACH ROW EXECUTE FUNCTION messages_guard()
    """,
    # Attachments: the scan result is final once it leaves pending, the message is set once, and
    # the display name changes only to '' with the purge, which is final.
    """
    CREATE FUNCTION message_attachments_guard() RETURNS trigger LANGUAGE plpgsql AS $fn$
    BEGIN
      IF NEW.scan_status IS DISTINCT FROM OLD.scan_status AND OLD.scan_status <> 'pending' THEN
        RAISE EXCEPTION 'attachment scan result is final' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.message_id IS DISTINCT FROM OLD.message_id AND OLD.message_id IS NOT NULL THEN
        RAISE EXCEPTION 'attachment message is set once' USING ERRCODE = 'check_violation';
      END IF;
      IF OLD.purged_at IS NOT NULL AND NEW.purged_at IS DISTINCT FROM OLD.purged_at THEN
        RAISE EXCEPTION 'attachment purge is final' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.display_filename IS DISTINCT FROM OLD.display_filename
         AND (NEW.display_filename <> '' OR NEW.purged_at IS NULL) THEN
        RAISE EXCEPTION 'attachment names change only to blank at purge'
          USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER message_attachments_guard BEFORE UPDATE ON message_attachments
      FOR EACH ROW EXECUTE FUNCTION message_attachments_guard()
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
    "GRANT SELECT, INSERT ON conversations TO app_user",
    """
    GRANT UPDATE (last_message_at, updated_at, subject, purged_at) ON conversations TO app_user
    """,
    "GRANT SELECT, INSERT ON messages TO app_user",
    "GRANT UPDATE (body, blanked_at) ON messages TO app_user",
    "GRANT SELECT, INSERT ON message_attachments TO app_user",
    """
    GRANT UPDATE (message_id, scan_status, display_filename, purged_at)
      ON message_attachments TO app_user
    """,
    "GRANT SELECT, INSERT, UPDATE, DELETE ON conversation_reads TO app_user",
    "GRANT SELECT, INSERT, DELETE ON notifications TO app_user",
    "GRANT UPDATE (read_at) ON notifications TO app_user",
    "GRANT SELECT, INSERT, UPDATE, DELETE ON notification_preferences TO app_user",
    "GRANT DELETE ON notification_log TO app_user",
    # --- Permissions ---------------------------------------------------------------------------
    """
    INSERT INTO permissions (id, key, description)
      VALUES (31, 'messages.use', 'Read and write in conversations you take part in')
    """,
    """
    INSERT INTO permissions (id, key, description)
      VALUES (32, 'messages.manage',
              'Act as the managing side in every conversation in the workspace')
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

# `suppressed` cannot be expressed before 0016, so those log rows are deleted first (row-level
# security is lifted for that step, as 0015 did for its backfill: the owner is not a superuser).
DOWNGRADE = [
    f"""
    DELETE FROM role_permissions
      WHERE permission_id IN (SELECT id FROM permissions WHERE key IN {MESSAGE_PERMISSIONS!r})
    """,  # noqa: S608 - constants only, no user input
    f"DELETE FROM permissions WHERE key IN {MESSAGE_PERMISSIONS!r}",  # noqa: S608 - constants
    "REVOKE DELETE ON notification_log FROM app_user",
    "ALTER TABLE notification_log NO FORCE ROW LEVEL SECURITY",
    "DELETE FROM notification_log WHERE status = 'suppressed'",
    "ALTER TABLE notification_log FORCE ROW LEVEL SECURITY",
    "DROP INDEX notification_log_created_idx",
    "DROP INDEX notification_log_notification_idx",
    "DROP INDEX notification_log_recipient_idx",
    "ALTER TABLE notification_log DROP CONSTRAINT notification_log_status_check",
    """
    ALTER TABLE notification_log ADD CONSTRAINT notification_log_status_check
      CHECK (status IN ('sent', 'failed', 'skipped'))
    """,
    "ALTER TABLE notification_log DROP COLUMN channel",
    "ALTER TABLE notification_log DROP COLUMN notification_id",
    *(f"REVOKE ALL ON {t} FROM app_user" for t in NEW_TABLES),
    "DROP TABLE notification_preferences",
    "DROP TABLE notifications",
    "DROP TABLE conversation_reads",
    "DROP TABLE message_attachments",
    "DROP TABLE messages",
    "DROP TABLE conversations",
    "DROP FUNCTION message_attachments_guard()",
    "DROP FUNCTION messages_guard()",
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
git add backend/app/agreements/models.py backend/app/agreements/notifications.py backend/app/core/config.py backend/app/messages/__init__.py backend/app/messages/models.py backend/app/models_registry.py backend/app/notifications/__init__.py backend/app/notifications/models.py backend/migrations/versions/0016_messages_notifications.py backend/tests/factories.py backend/tests/integration/test_access_schema.py backend/tests/integration/test_agreements_schema.py backend/tests/integration/test_auth_routes.py backend/tests/integration/test_messages_schema.py backend/tests/integration/test_reference_data.py
git commit -m "feat(messages): migration 0016, models, message permissions and settings" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```


### Task B-2: Shared notification service, notification centre, preferences and delivery status

`app/notifications/` takes over the pattern of `app/agreements/notifications.py` (spec 9.1, D15): `notify` writes one in-app entry per recipient inside the action's transaction (never the actor) and returns the email jobs; `deliver` sends them after the commit through the existing `EmailSender` and writes and commits each attempt's `notification_log` row straight after its send, each in its own short transaction with its own rollback (as agreements `deliver` does since the fix wave), with its in-app entry, `channel` and status (`skipped`, `suppressed`, `failed`, `sent`); a registry maps each type to its compose function. The agreement notices move onto it with unchanged email wording, and now also create in-app entries; the existing `test_one_failed_log_insert_keeps_the_records_of_emails_already_sent` now exercises the shared `deliver`. The centre composes titles and links at read time (D14), and seven routes serve the centre, preferences and the person's recent deliveries. All of them are own-rows routes in the current workspace: they join `AGENCY_SCOPED_EXEMPT` with a dedicated own-rows test (plan-writer note 4).

**Files:**

- Modify: `backend/app/agreements/notifications.py`
- Modify: `backend/app/agreements/router.py`
- Modify: `backend/app/main.py`
- Create: `backend/app/notifications/centre.py`
- Create: `backend/app/notifications/router.py`
- Create: `backend/app/notifications/schemas.py`
- Create: `backend/app/notifications/service.py`
- Create: `backend/tests/integration/test_notifications_api.py`
- Modify: `backend/tests/isolation/test_isolation_matrix.py`

**Interfaces:**

- `app.notifications.service`: `PendingEmail(notification_id, user_id, type, category, target_type, target_id, extra)`; `register_composer(type_, composer)` where `Composer = Callable[[AsyncSession, PendingEmail, str], Awaitable[tuple[str, str] | None]]`; `async notify(ctx, recipients, type_, category, target_type, target_id, *, email_to=None, **extra) -> list[PendingEmail]`; `async email_enabled(db, user_id, category) -> bool`; `async deliver(ctx, sender, app_url, pending) -> None` (never raises).
- `app.notifications.centre`: `list_notifications(ctx, *, unread, limit, cursor)`, `summary(ctx) -> NotificationSummaryOut`, `mark_read(ctx, id)`, `mark_all_read(ctx)`, `mark_target_read(ctx, type_, target_id)`, `get_preferences(ctx)`, `set_preferences(ctx, body)`, `list_deliveries(ctx, *, limit, cursor)`.
- `app.notifications.schemas`: `NotificationOut`, `NotificationSummaryOut(unread, unread_messages)`, `PreferenceIn`, `PreferencesIn`, `PreferenceOut`, `PreferencesOut`, `DeliveryOut`.
- `app.agreements.notifications`: `notify_notices(ctx, notices) -> list[PendingEmail]`, `compose_email(db, job, app_url)` registered for the five agreement types; `Notice`, `landlord_notices`, `signer_notices`, `compose` unchanged.

- [ ] **Step 1: Write the tests**

New file `backend/tests/integration/test_notifications_api.py`:

````python
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.auth.deps import AuthState, Ctx
from app.core.db import set_db_scope
from app.notifications.service import deliver, notify
from tests.auth_helpers import bearer_for_role
from tests.factories import (
    audit_rows,
    create_agency,
    create_conversation,
    create_membership,
    create_notification,
    create_property,
    create_user,
    set_user_erased,
)
from tests.fakes import FakeDocumentStore, FakeEmailSender, FakeIdentityProvider
from tests.integration.test_agreements_api import _upload, _world
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration


async def _rows(
    engine: AsyncEngine, agency: UUID, sql: str, **params: Any
) -> list[tuple[Any, ...]]:
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        return [tuple(r) for r in await conn.execute(text(sql), params)]


async def _address(engine: AsyncEngine, agency: UUID, prop: UUID) -> str:
    rows = await _rows(
        engine,
        agency,
        "SELECT address_line1 || ', ' || town || ' ' || postcode FROM properties WHERE id = :p",
        p=prop,
    )
    return str(rows[0][0])


async def test_agreement_notices_create_entries_and_keep_their_email_wording(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
    outbox: FakeEmailSender,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    assert (await _upload(client, documents, w, w["staff"], "unsigned")).status_code == 201
    email = outbox.of_type("agreement.approval_needed")[0]
    assert email.subject == "A tenancy agreement is waiting for your approval"
    assert email.text.startswith("An agreement for the tenancy at ")
    entries = await _rows(
        migrator_engine,
        w["agency"],
        "SELECT id, recipient_user_id, category, target_type, target_id FROM notifications "
        "WHERE target_id = :ag",
        ag=w["agreement"],
    )
    assert [e[1:] for e in entries] == [(w["landlord"], "agreements", "agreement", w["agreement"])]
    logged = await _rows(
        migrator_engine,
        w["agency"],
        "SELECT notification_id, channel, status FROM notification_log WHERE agency_id = :a",
        a=w["agency"],
    )
    assert logged == [(entries[0][0], "email", "sent")]

    listed = (await client.get("/api/v1/notifications", headers=w["landlord_h"])).json()
    address = await _address(migrator_engine, w["agency"], w["property"])
    assert [(n["type"], n["title"], n["link"], n["read_at"]) for n in listed["items"]] == [
        (
            "agreement.approval_needed",
            f"An agreement for {address} needs your approval",
            "/agreements",
            None,
        )
    ]
    summary = await client.get("/api/v1/notifications/summary", headers=w["landlord_h"])
    assert summary.json() == {"unread": 1, "unread_messages": 0}
    # The actor (staff) is never notified of their own action.
    mine = await client.get("/api/v1/notifications", headers=w["staff"])
    assert mine.json()["items"] == []


async def test_agreement_emails_respect_the_preference(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
    outbox: FakeEmailSender,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    r = await client.put(
        "/api/v1/me/notification-preferences",
        headers=w["landlord_h"],
        json={"categories": [{"category": "agreements", "email_enabled": False}]},
    )
    assert r.status_code == 200
    assert (await _upload(client, documents, w, w["staff"], "unsigned")).status_code == 201
    assert outbox.of_type("agreement.approval_needed") == []
    logged = await _rows(
        migrator_engine,
        w["agency"],
        "SELECT recipient_user_id, status FROM notification_log WHERE agency_id = :a",
        a=w["agency"],
    )
    assert logged == [(w["landlord"], "suppressed")]
    # In-app entries are never switched off (spec D8).
    listed = (await client.get("/api/v1/notifications", headers=w["landlord_h"])).json()
    assert len(listed["items"]) == 1


async def test_a_failed_send_is_logged_and_the_action_and_entry_are_kept(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
    outbox: FakeEmailSender,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    outbox.fail_next = 1
    assert (await _upload(client, documents, w, w["staff"], "unsigned")).status_code == 201
    logged = await _rows(
        migrator_engine,
        w["agency"],
        "SELECT status FROM notification_log WHERE agency_id = :a",
        a=w["agency"],
    )
    assert logged == [("failed",)]
    summary = await client.get("/api/v1/notifications/summary", headers=w["landlord_h"])
    assert summary.json()["unread"] == 1


async def test_notify_skips_the_actor_and_delivery_skips_erased_people_and_gone_targets(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    agency = await create_agency(migrator_engine)
    actor, other, third = [await create_user(migrator_engine) for _ in range(3)]
    gone = uuid4()  # an agreement that does not exist
    async with AsyncSession(app_engine) as db:
        await set_db_scope(db, agency_id=agency, user_id=actor)
        ctx = Ctx(
            user_id=actor,
            agency_id=agency,
            agency_name="A",
            agency_kind="agency",
            membership_id=uuid4(),
            role_key="agency_staff",
            permissions=frozenset(),
            db=db,
            auth=AuthState(actor, "sub", "token", None, None, None),
        )
        chosen = await notify(
            ctx,
            [actor, other, third],
            "agreement.released",
            "agreements",
            "agreement",
            uuid4(),
            email_to={other},
        )
        assert [p.user_id for p in chosen] == [other]
        pending = await notify(
            ctx,
            [actor, other, other, third],
            "agreement.released",
            "agreements",
            "agreement",
            gone,
        )
        assert [p.user_id for p in pending] == [other, third]
        await db.commit()
        await set_user_erased(migrator_engine, third)
        sender = FakeEmailSender()
        await deliver(ctx, sender, "http://test", pending)
    assert sender.sent == []
    statuses = await _rows(
        migrator_engine,
        agency,
        "SELECT recipient_user_id, status FROM notification_log WHERE agency_id = :a",
        a=agency,
    )
    assert sorted(statuses) == sorted([(other, "skipped"), (third, "skipped")])
    entries = await _rows(
        migrator_engine,
        agency,
        "SELECT count(*) FROM notifications WHERE agency_id = :a AND recipient_user_id = :u",
        a=agency,
        u=actor,
    )
    assert entries == [(0,)]


async def test_the_centre_lists_newest_first_with_titles_filters_and_pages(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    caller = await bearer_for_role(issuer, idp, migrator_engine, "tenant")
    agency, user, h = caller["agency"], caller["user"], caller["headers"]
    prop = await create_property(migrator_engine, agency)
    conversation = await create_conversation(
        migrator_engine, agency, prop, user, subject="Parking permit"
    )
    now = datetime.now(UTC)
    old = await create_notification(
        migrator_engine, agency, user, conversation, created_at=now - timedelta(hours=2), read=True
    )
    gone = await create_notification(
        migrator_engine,
        agency,
        user,
        uuid4(),
        type_="agreement.released",
        category="agreements",
        target_type="agreement",
        created_at=now - timedelta(hours=1),
    )
    newest = await create_notification(migrator_engine, agency, user, conversation)
    other_user = await create_user(migrator_engine)
    await create_notification(migrator_engine, agency, other_user, conversation)

    first = (await client.get("/api/v1/notifications?limit=2", headers=h)).json()
    address = await _address(migrator_engine, agency, prop)
    assert [(n["id"], n["title"], n["link"]) for n in first["items"]] == [
        (
            str(newest),
            f"New message about {address}: Parking permit",
            f"/messages/{conversation}",
        ),
        (str(gone), "This item is no longer available", None),
    ]
    rest = await client.get(
        f"/api/v1/notifications?limit=2&cursor={first['next_cursor']}", headers=h
    )
    assert [n["id"] for n in rest.json()["items"]] == [str(old)]
    assert rest.json()["next_cursor"] is None
    unread = (await client.get("/api/v1/notifications?unread=true", headers=h)).json()
    assert [n["id"] for n in unread["items"]] == [str(newest), str(gone)]
    summary = await client.get("/api/v1/notifications/summary", headers=h)
    assert summary.json() == {"unread": 2, "unread_messages": 1}


async def test_marking_read_one_and_all(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    caller = await bearer_for_role(issuer, idp, migrator_engine, "landlord")
    agency, user, h = caller["agency"], caller["user"], caller["headers"]
    first = await create_notification(migrator_engine, agency, user, uuid4())
    await create_notification(migrator_engine, agency, user, uuid4())
    assert (await client.post(f"/api/v1/notifications/{first}/read", headers=h)).status_code == 204
    assert (await client.post(f"/api/v1/notifications/{first}/read", headers=h)).status_code == 204
    r = await client.post(f"/api/v1/notifications/{uuid4()}/read", headers=h)
    assert r.status_code == 404 and r.json()["detail"] == "notification not found"
    assert (await client.get("/api/v1/notifications/summary", headers=h)).json()["unread"] == 1
    assert (await client.post("/api/v1/notifications/read-all", headers=h)).status_code == 204
    assert (await client.get("/api/v1/notifications/summary", headers=h)).json()["unread"] == 0


async def test_preferences_default_on_are_per_person_audited_and_validated(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    caller = await bearer_for_role(issuer, idp, migrator_engine, "tenant")
    h = caller["headers"]
    r = await client.get("/api/v1/me/notification-preferences", headers=h)
    assert r.json() == {
        "categories": [
            {"category": "agreements", "email_enabled": True},
            {"category": "messages", "email_enabled": True},
        ]
    }
    r = await client.put(
        "/api/v1/me/notification-preferences",
        headers=h,
        json={
            "categories": [
                {"category": "messages", "email_enabled": False},
                {"category": "agreements", "email_enabled": True},
            ]
        },
    )
    assert r.status_code == 200
    assert r.json()["categories"][1] == {"category": "messages", "email_enabled": False}
    audits = await audit_rows(migrator_engine, caller["agency"], "notification_preferences.update")
    assert [(a["target_type"], a["target_id"], a["metadata"]) for a in audits] == [
        ("user", str(caller["user"]), {"category": "messages", "email_enabled": False})
    ]
    # One setting for every workspace the person belongs to (spec D10).
    elsewhere = await bearer_for_role(
        issuer, idp, migrator_engine, "landlord", await create_agency(migrator_engine)
    )
    other_membership = await create_membership(
        migrator_engine, elsewhere["agency"], caller["user"], "tenant"
    )
    h2 = {"Authorization": h["Authorization"], "X-Membership-Id": str(other_membership)}
    r = await client.get("/api/v1/me/notification-preferences", headers=h2)
    assert r.json()["categories"][1] == {"category": "messages", "email_enabled": False}
    r = await client.put(
        "/api/v1/me/notification-preferences",
        headers=h,
        json={"categories": [{"category": "rent", "email_enabled": False}]},
    )
    assert r.status_code == 422
    assert r.json()["errors"][0]["msg"] == "Unknown notification category"


async def test_own_deliveries_cover_ninety_days_and_never_other_people(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    caller = await bearer_for_role(issuer, idp, migrator_engine, "tenant")
    agency, user = caller["agency"], caller["user"]
    other = await create_user(migrator_engine)
    now = datetime.now(UTC)
    for who, status, age in (
        (user, "sent", timedelta(days=2)),
        (user, "suppressed", timedelta(days=1)),
        (user, "sent", timedelta(days=91)),
        (other, "failed", timedelta(days=1)),
    ):
        await _rows(
            migrator_engine,
            agency,
            "INSERT INTO notification_log (agency_id, recipient_user_id, type, status, "
            "created_at) VALUES (:a, :u, 'message.received', :s, :at) RETURNING id",
            a=agency,
            u=who,
            s=status,
            at=now - age,
        )
    r = await client.get("/api/v1/me/notification-deliveries?limit=1", headers=caller["headers"])
    body = r.json()
    assert [(d["type"], d["channel"], d["status"]) for d in body["items"]] == [
        ("message.received", "email", "suppressed")
    ]
    more = await client.get(
        f"/api/v1/me/notification-deliveries?limit=1&cursor={body['next_cursor']}",
        headers=caller["headers"],
    )
    assert [d["status"] for d in more.json()["items"]] == ["sent"]
    assert more.json()["next_cursor"] is None
````

Diff for `backend/tests/isolation/test_isolation_matrix.py`:

````diff
diff --git a/backend/tests/isolation/test_isolation_matrix.py b/backend/tests/isolation/test_isolation_matrix.py
index f186458..de30b9c 100644
--- a/backend/tests/isolation/test_isolation_matrix.py
+++ b/backend/tests/isolation/test_isolation_matrix.py
@@ -20,6 +20,7 @@ from tests.factories import (
     create_listing,
     create_listing_photo,
     create_membership,
+    create_notification,
     create_property,
     create_self_managed_workspace,
     create_tenancy,
@@ -640,6 +641,16 @@ AGENCY_SCOPED_EXEMPT = {
     # Counts for the active agency only (agreements.manage sees the whole agency anyway).
     # Tested in test_agreements_api.py.
     ("GET", "/api/v1/agreements/summary"),
+    # The notification centre, preferences and own delivery status (spec 7a, 6.2): no
+    # permission, the caller's own rows in the active workspace only. Tested in
+    # test_notifications_api.py and by test_notification_routes_reach_only_own_rows.
+    ("GET", "/api/v1/notifications"),
+    ("GET", "/api/v1/notifications/summary"),
+    ("POST", "/api/v1/notifications/{}/read"),
+    ("POST", "/api/v1/notifications/read-all"),
+    ("GET", "/api/v1/me/notification-preferences"),
+    ("PUT", "/api/v1/me/notification-preferences"),
+    ("GET", "/api/v1/me/notification-deliveries"),
 }
 # Sign-in and session routes: no agency records (part A tests cover them).
 AUTH_EXEMPT = {
@@ -1510,6 +1521,69 @@ async def test_workspace_routes_reach_only_the_active_workspace(
     assert (await _names(migrator_engine, own))[own] == ("Changed", "Changed label")
 
 
+@pytest.mark.parametrize("mode", AUTH_MODES)
+@pytest.mark.parametrize("role", LETTINGS_ROLES)
+async def test_notification_routes_reach_only_own_rows(
+    mode: str,
+    role: str,
+    client: AsyncClient,
+    cognito: FakeCognito,
+    idp: FakeIdentityProvider,
+    issuer: FakeIssuer,
+    migrator_engine: AsyncEngine,
+) -> None:
+    """Another agency's notification, and another member's in the caller's own agency, are 404
+    to mark read and never listed, counted or marked by "read all"; delivery rows likewise."""
+    world_b = await _lettings_world(migrator_engine)
+    other_b = await create_notification(
+        migrator_engine,
+        world_b["agency"],
+        world_b["tenant"],
+        world_b["agreement"],
+        type_="agreement.released",
+        category="agreements",
+        target_type="agreement",
+    )
+    agency = await _caller_agency(role, migrator_engine)
+    world_a = await _lettings_world(migrator_engine, agency)
+    other_a = await create_notification(
+        migrator_engine,
+        agency,
+        world_a["landlord"],
+        world_a["agreement"],
+        type_="agreement.approval_needed",
+        category="agreements",
+        target_type="agreement",
+    )
+    for a, u in ((world_b["agency"], world_b["tenant"]), (agency, world_a["landlord"])):
+        async with migrator_engine.begin() as conn:
+            await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(a)})
+            await conn.execute(
+                text(
+                    "INSERT INTO notification_log (agency_id, recipient_user_id, type, status) "
+                    "VALUES (:a, :u, 'agreement.released', 'sent')"
+                ),
+                {"a": a, "u": u},
+            )
+    h = await _caller(mode, role, client, cognito, idp, issuer, migrator_engine, agency)
+    for target in (other_b, other_a):
+        r = await client.post(f"/api/v1/notifications/{target}/read", headers=h)
+        assert _problem(r) == NOT_FOUND, (role, r.text)
+    assert (await client.post("/api/v1/notifications/read-all", headers=h)).status_code == 204
+    listed = await _all_items(client, "/api/v1/notifications?limit=100", h)
+    assert {n["id"] for n in listed}.isdisjoint({str(other_a), str(other_b)})
+    assert (await client.get("/api/v1/notifications/summary", headers=h)).json()["unread"] == 0
+    assert await _all_items(client, "/api/v1/me/notification-deliveries?limit=100", h) == []
+    async with migrator_engine.connect() as conn:
+        unread = (
+            await conn.execute(
+                text("SELECT count(*) FROM notifications WHERE id IN (:a, :b) AND read_at IS NULL"),
+                {"a": other_a, "b": other_b},
+            )
+        ).scalar_one()
+    assert unread == 2
+
+
 async def _operator_headers(
     mode: str,
     client: AsyncClient,
````

- [ ] **Step 2: Run them and see them fail**

```bash
cd backend && uv run pytest tests/integration/test_notifications_api.py tests/integration/test_agreements_api.py tests/isolation/test_isolation_matrix.py -q
```

Expected: `test_notifications_api.py` fails at import (no `app.notifications.service`); the matrix's route-coverage test fails on the seven unclassified routes once they exist.

- [ ] **Step 3: Implement**

Diff for `backend/app/agreements/notifications.py`:

````diff
diff --git a/backend/app/agreements/notifications.py b/backend/app/agreements/notifications.py
index 7d96ec0..26d1da4 100644
--- a/backend/app/agreements/notifications.py
+++ b/backend/app/agreements/notifications.py
@@ -1,25 +1,28 @@
-"""Agreement emails (spec section 6) and the notification log (section 4).
+"""Agreement notices (spec section 6) on the shared notification service (spec 7a, D15).
 
-Actions collect `Notice`s inside their transaction; the route delivers them after its commit,
-so an email never goes out for a change that was rolled back, and a failed send never undoes
-one. Each attempt is logged with its type and status only: no address, subject or body."""
+Actions collect `Notice`s inside their transaction; the route turns them into in-app entries
+before its commit (`notify_notices`) and the shared service sends the emails after it, so an
+email never goes out for a change that was rolled back, and a failed send never undoes one. The
+email wording is unchanged; delivery now respects the `agreements` preference."""
 
-import logging
 from dataclasses import dataclass
 from uuid import UUID
 
-from sqlalchemy import insert, select
+from sqlalchemy.ext.asyncio import AsyncSession
 
-from app.access.models import User
 from app.agreements import repository as repo
 from app.agreements.service import current_unsigned
 from app.auth.deps import Ctx
-from app.core.db import set_db_scope
-from app.core.email import Email, EmailSender
-from app.notifications.models import NotificationLog
+from app.notifications.service import PendingEmail, notify, register_composer
 from app.properties import repository as property_repo
 
-log = logging.getLogger(__name__)
+EMAIL_TYPES = (
+    "agreement.approval_needed",
+    "agreement.released",
+    "agreement.signed_received",
+    "agreement.correction_requested",
+    "agreement.completed",
+)
 
 
 @dataclass(frozen=True)
@@ -45,17 +48,6 @@ def signer_notices(
     ]
 
 
-def _dedupe(notices: list[Notice]) -> list[Notice]:
-    seen: set[tuple[UUID, str, UUID]] = set()
-    out = []
-    for n in notices:
-        key = (n.user_id, n.type, n.agreement_id)
-        if key not in seen:
-            seen.add(key)
-            out.append(n)
-    return out
-
-
 def compose(
     notice: Notice, row: repo.AgreementRow, version: int | None, app_url: str
 ) -> tuple[str, str]:
@@ -100,51 +92,32 @@ def compose(
     )
 
 
-async def deliver(ctx: Ctx, sender: EmailSender, app_url: str, notices: list[Notice]) -> None:
-    """After the action's commit: send each email and log it straight away, each in a short
-    transaction of its own, so one failure never loses the records of emails already sent.
-    Never raises: the action has already happened."""
-    for notice in _dedupe(notices):
-        try:
-            # The scope is transaction-local: set it again for every row's transaction.
-            await set_db_scope(ctx.db, agency_id=ctx.agency_id, user_id=ctx.user_id)
-            row = await _send_one(ctx, sender, app_url, notice)
-            await ctx.db.execute(insert(NotificationLog).values(row))
-            await ctx.db.commit()
-        except Exception as exc:  # noqa: BLE001 - delivery is best effort after the commit
-            log.error(
-                "agreement notification delivery failed",
-                extra={"fields": {"type": notice.type, "error_type": type(exc).__name__}},
-            )
-            await ctx.db.rollback()
-
-
-async def _send_one(
-    ctx: Ctx, sender: EmailSender, app_url: str, notice: Notice
-) -> dict[str, object]:
-    base: dict[str, object] = {
-        "agency_id": ctx.agency_id,
-        "recipient_user_id": notice.user_id,
-        "type": notice.type,
-    }
-    user = (
-        await ctx.db.execute(
-            select(User.email, User.erased_at.is_not(None)).where(User.id == notice.user_id)
-        )
-    ).one_or_none()
-    row = await repo.get_agreement(ctx.db, notice.agreement_id)
-    if user is None or user[1] or row is None:
-        return {**base, "status": "skipped", "provider_message_id": None}
-    current = current_unsigned(await repo.list_files(ctx.db, row.id))
-    subject, text = compose(notice, row, current.version_no if current else None, app_url)
-    try:
-        message_id = await sender.send(
-            Email(to=str(user[0]), subject=subject, text=text, type=notice.type)
-        )
-    except Exception as exc:  # noqa: BLE001 - one failed send must not stop the others
-        log.warning(
-            "agreement email failed",
-            extra={"fields": {"type": notice.type, "error_type": type(exc).__name__}},
+async def notify_notices(ctx: Ctx, notices: list[Notice]) -> list[PendingEmail]:
+    """Inside the action's transaction: one in-app entry per notice (never for the actor, spec
+    7a D15) and the email jobs for the shared service to send after the commit."""
+    groups: dict[tuple[str, UUID, str | None], list[UUID]] = {}
+    for n in notices:
+        groups.setdefault((n.type, n.agreement_id, n.reason), []).append(n.user_id)
+    pending: list[PendingEmail] = []
+    for (type_, agreement_id, reason), users in groups.items():
+        pending += await notify(
+            ctx, users, type_, "agreements", "agreement", agreement_id, reason=reason
         )
-        return {**base, "status": "failed", "provider_message_id": None}
-    return {**base, "status": "sent", "provider_message_id": message_id}
+    return pending
+
+
+async def compose_email(
+    db: AsyncSession, job: PendingEmail, app_url: str
+) -> tuple[str, str] | None:
+    """The agreement email for one job (wording unchanged from sub-project 4), or None when the
+    agreement no longer exists."""
+    row = await repo.get_agreement(db, job.target_id)
+    if row is None:
+        return None
+    current = current_unsigned(await repo.list_files(db, row.id))
+    notice = Notice(job.user_id, job.type, row.id, job.extra.get("reason"))
+    return compose(notice, row, current.version_no if current else None, app_url)
+
+
+for _type in EMAIL_TYPES:
+    register_composer(_type, compose_email)
````

Diff for `backend/app/agreements/router.py`:

````diff
diff --git a/backend/app/agreements/router.py b/backend/app/agreements/router.py
index f8480d7..3d7eac2 100644
--- a/backend/app/agreements/router.py
+++ b/backend/app/agreements/router.py
@@ -3,7 +3,7 @@ from uuid import UUID
 from fastapi import APIRouter, Depends, Request
 
 from app.agreements import service, uploads, workflow
-from app.agreements.notifications import Notice, deliver
+from app.agreements.notifications import Notice, notify_notices
 from app.agreements.schemas import (
     AgreementEventOut,
     AgreementListItem,
@@ -22,6 +22,7 @@ from app.agreements.schemas import (
 from app.auth.deps import Ctx, require
 from app.core.documents import DocumentStore, get_documents
 from app.core.pagination import DEFAULT_LIMIT, Page, clamp_limit
+from app.notifications.service import deliver
 
 router = APIRouter(prefix="/api/v1", tags=["agreements"])
 
@@ -29,11 +30,13 @@ router = APIRouter(prefix="/api/v1", tags=["agreements"])
 async def _finish(
     request: Request, ctx: Ctx, agreement_id: UUID, notices: list[Notice]
 ) -> AgreementOut:
-    """Read the result, commit, then send the emails (never before the commit)."""
+    """Read the result, write the in-app entries, commit, then send the emails (never before
+    the commit)."""
     out = await service.get_detail(ctx, agreement_id)
+    pending = await notify_notices(ctx, notices)
     await ctx.db.commit()
     settings = request.app.state.settings
-    await deliver(ctx, request.app.state.email, settings.app_base_url, notices)
+    await deliver(ctx, request.app.state.email, settings.app_base_url, pending)
     return out
 
 
````

Diff for `backend/app/main.py`:

````diff
diff --git a/backend/app/main.py b/backend/app/main.py
index cfccd13..2576ee0 100644
--- a/backend/app/main.py
+++ b/backend/app/main.py
@@ -34,6 +34,7 @@ from app.listings.resolver import ListingResolver
 from app.listings.router import router as listings_router
 from app.marketplace.operator_router import router as operator_router
 from app.marketplace.public_router import router as marketplace_router
+from app.notifications.router import router as notifications_router
 from app.people.router import router as people_router
 from app.properties.resolver import PropertyResolver
 from app.properties.router import router as properties_router
@@ -138,6 +139,8 @@ def create_app(
     app.include_router(agreements_router)
     register_resolver("agreement", AgreementResolver())
     app.include_router(people_router)
+    # The notification centre and preferences: own rows only, no resolver.
+    app.include_router(notifications_router)
     # Public marketplace and platform operators: no agency scope, no resolver.
     app.include_router(marketplace_router)
     app.include_router(operator_router)
````

New file `backend/app/notifications/centre.py`:

````python
"""The notification centre, preferences and the caller's own delivery status (spec 7a,
sections 7 and 8). Every read and write is the caller's own rows in the active workspace,
except preferences, which are per person (spec D10)."""

from collections import defaultdict
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import ColumnElement, and_, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.access.service import audit
from app.agreements.models import Agreement
from app.auth.deps import Ctx
from app.core.errors import NotFound
from app.core.pagination import Page, decode_cursor, encode_cursor
from app.messages.models import Conversation
from app.notifications.models import (
    CATEGORIES,
    Notification,
    NotificationLog,
    NotificationPreference,
)
from app.notifications.schemas import (
    DeliveryOut,
    NotificationOut,
    NotificationSummaryOut,
    PreferenceOut,
    PreferencesIn,
    PreferencesOut,
)
from app.properties.address import property_address_expr
from app.properties.models import Property
from app.tenancies.models import Tenancy
from app.viewings.rules import invalid

DELIVERY_DAYS = 90
UNKNOWN_CATEGORY = "Unknown notification category"
GONE_TITLE = "This item is no longer available"
TITLES = {
    "agreement.approval_needed": "An agreement for {address} needs your approval",
    "agreement.released": "Your agreement for {address} is ready to sign",
    "agreement.signed_received": "Signed copies for {address} are ready to review",
    "agreement.correction_requested": "Your signed copy for {address} needs a correction",
    "agreement.completed": "The agreement for {address} is complete",
    "message.received": "New message about {address}",
}


def _now() -> datetime:
    return datetime.now(UTC)


async def _targets(ctx: Ctx, rows: list[Notification]) -> dict[UUID, tuple[str, str | None]]:
    """For each target: (property address, conversation subject or None)."""
    ids: dict[str, set[UUID]] = defaultdict(set)
    for r in rows:
        ids[r.target_type].add(r.target_id)
    found: dict[UUID, tuple[str, str | None]] = {}
    if ids["agreement"]:
        agreements = await ctx.db.execute(
            select(Agreement.id, property_address_expr())
            .join(Tenancy, Tenancy.id == Agreement.tenancy_id)
            .join(Property, Property.id == Tenancy.property_id)
            .where(Agreement.id.in_(ids["agreement"]))
        )
        found.update({a_id: (address, None) for a_id, address in agreements})
    if ids["conversation"]:
        conversations = await ctx.db.execute(
            select(Conversation.id, property_address_expr(), Conversation.subject)
            .join(Property, Property.id == Conversation.property_id)
            .where(Conversation.id.in_(ids["conversation"]))
        )
        found.update({c_id: (address, subject) for c_id, address, subject in conversations})
    return found


def _title_and_link(
    row: Notification, target: tuple[str, str | None] | None
) -> tuple[str, str | None]:
    if target is None:
        return GONE_TITLE, None
    address, subject = target
    title = TITLES.get(row.type, "You have a new notification").format(address=address)
    if row.target_type == "conversation":
        return (f"{title}: {subject}" if subject else title), f"/messages/{row.target_id}"
    return title, "/agreements"


def _mine(ctx: Ctx) -> list[ColumnElement[bool]]:
    return [Notification.recipient_user_id == ctx.user_id, Notification.agency_id == ctx.agency_id]


async def list_notifications(
    ctx: Ctx, *, unread: bool, limit: int, cursor: str | None
) -> Page[NotificationOut]:
    stmt = select(Notification).where(*_mine(ctx))
    if unread:
        stmt = stmt.where(Notification.read_at.is_(None))
    if cursor:
        at, id_ = decode_cursor(cursor)
        stmt = stmt.where(
            or_(
                Notification.created_at < at,
                and_(Notification.created_at == at, Notification.id < UUID(id_)),
            )
        )
    stmt = stmt.order_by(Notification.created_at.desc(), Notification.id.desc()).limit(limit + 1)
    rows = list((await ctx.db.execute(stmt)).scalars())
    more = len(rows) > limit
    rows = rows[:limit]
    targets = await _targets(ctx, rows)
    items = []
    for r in rows:
        title, link = _title_and_link(r, targets.get(r.target_id))
        items.append(
            NotificationOut(
                id=r.id,
                type=r.type,
                category=r.category,
                target_type=r.target_type,
                target_id=r.target_id,
                title=title,
                link=link,
                read_at=r.read_at,
                created_at=r.created_at,
            )
        )
    next_cursor = encode_cursor(rows[-1].created_at, str(rows[-1].id)) if more else None
    return Page[NotificationOut](items=items, next_cursor=next_cursor)


async def summary(ctx: Ctx) -> NotificationSummaryOut:
    row = (
        await ctx.db.execute(
            select(
                func.count(),
                func.count().filter(Notification.category == "messages"),
            ).where(*_mine(ctx), Notification.read_at.is_(None))
        )
    ).one()
    return NotificationSummaryOut(unread=row[0], unread_messages=row[1])


async def mark_read(ctx: Ctx, notification_id: UUID) -> None:
    """Own entries only: anyone else's id is 404, like an unknown one."""
    found = (
        await ctx.db.execute(
            select(Notification.id).where(
                Notification.id == notification_id,
                *_mine(ctx),
            )
        )
    ).scalar_one_or_none()
    if found is None:
        raise NotFound("notification not found")
    await ctx.db.execute(
        update(Notification)
        .where(Notification.id == notification_id, Notification.read_at.is_(None))
        .values(read_at=func.now())
    )


async def mark_all_read(ctx: Ctx) -> None:
    await ctx.db.execute(
        update(Notification)
        .where(*_mine(ctx), Notification.read_at.is_(None))
        .values(read_at=func.now())
    )


async def mark_target_read(ctx: Ctx, type_: str, target_id: UUID) -> None:
    """Mark the caller's unread entries of one type for one target as read (opening a
    conversation clears its message notifications, spec section 7)."""
    await ctx.db.execute(
        update(Notification)
        .where(
            *_mine(ctx),
            Notification.type == type_,
            Notification.target_id == target_id,
            Notification.read_at.is_(None),
        )
        .values(read_at=func.now())
    )


async def get_preferences(ctx: Ctx) -> PreferencesOut:
    rows = await ctx.db.execute(
        select(NotificationPreference.category, NotificationPreference.email_enabled).where(
            NotificationPreference.user_id == ctx.user_id
        )
    )
    chosen = {category: enabled for category, enabled in rows}
    return PreferencesOut(
        categories=[
            PreferenceOut(category=c, email_enabled=chosen.get(c, True)) for c in CATEGORIES
        ]
    )


async def set_preferences(ctx: Ctx, body: PreferencesIn) -> PreferencesOut:
    """Save each category's choice; each change is audited with ids and codes only."""
    for i, item in enumerate(body.categories):
        if item.category not in CATEGORIES:
            raise invalid(f"categories.{i}.category", UNKNOWN_CATEGORY, item.category)
    current: dict[str, bool] = {
        p.category: p.email_enabled for p in (await get_preferences(ctx)).categories
    }
    for item in body.categories:
        await ctx.db.execute(
            pg_insert(NotificationPreference)
            .values(user_id=ctx.user_id, category=item.category, email_enabled=item.email_enabled)
            .on_conflict_do_update(
                index_elements=["user_id", "category"],
                set_={"email_enabled": item.email_enabled, "updated_at": func.now()},
            )
        )
        if current.get(item.category) != item.email_enabled:
            current[item.category] = item.email_enabled
            await audit(
                ctx.db,
                agency_id=ctx.agency_id,
                actor_user_id=ctx.user_id,
                action="notification_preferences.update",
                outcome="allowed",
                target_type="user",
                target_id=str(ctx.user_id),
                metadata={"category": item.category, "email_enabled": item.email_enabled},
            )
    return await get_preferences(ctx)


async def list_deliveries(ctx: Ctx, *, limit: int, cursor: str | None) -> Page[DeliveryOut]:
    """The caller's own email attempts in the active workspace, last 90 days, newest first."""
    stmt = select(NotificationLog).where(
        NotificationLog.recipient_user_id == ctx.user_id,
        NotificationLog.agency_id == ctx.agency_id,
        NotificationLog.created_at >= _now() - timedelta(days=DELIVERY_DAYS),
    )
    if cursor:
        at, id_ = decode_cursor(cursor)
        stmt = stmt.where(
            or_(
                NotificationLog.created_at < at,
                and_(NotificationLog.created_at == at, NotificationLog.id < UUID(id_)),
            )
        )
    stmt = stmt.order_by(NotificationLog.created_at.desc(), NotificationLog.id.desc()).limit(
        limit + 1
    )
    rows = list((await ctx.db.execute(stmt)).scalars())
    more = len(rows) > limit
    rows = rows[:limit]
    items = [
        DeliveryOut(
            id=r.id,
            type=r.type,
            channel=r.channel,
            status=r.status,
            created_at=r.created_at,
        )
        for r in rows
    ]
    next_cursor = encode_cursor(rows[-1].created_at, str(rows[-1].id)) if more else None
    return Page[DeliveryOut](items=items, next_cursor=next_cursor)
````

New file `backend/app/notifications/router.py`:

````python
from uuid import UUID

from fastapi import APIRouter, Depends, Response

from app.auth.deps import Ctx, get_ctx
from app.core.pagination import DEFAULT_LIMIT, Page, clamp_limit
from app.notifications import centre
from app.notifications.schemas import (
    DeliveryOut,
    NotificationOut,
    NotificationSummaryOut,
    PreferencesIn,
    PreferencesOut,
)

# No permission: any member, own rows only (spec section 6.2).
router = APIRouter(prefix="/api/v1", tags=["notifications"])


@router.get("/notifications", response_model=Page[NotificationOut])
async def list_notifications(
    unread: bool = False,
    limit: int = DEFAULT_LIMIT,
    cursor: str | None = None,
    ctx: Ctx = Depends(get_ctx),
) -> Page[NotificationOut]:
    return await centre.list_notifications(
        ctx, unread=unread, limit=clamp_limit(limit), cursor=cursor
    )


# Declared before /notifications/{notification_id}/read so "summary" is never read as an id.
@router.get("/notifications/summary", response_model=NotificationSummaryOut)
async def notifications_summary(ctx: Ctx = Depends(get_ctx)) -> NotificationSummaryOut:
    return await centre.summary(ctx)


@router.post("/notifications/read-all", status_code=204)
async def read_all_notifications(ctx: Ctx = Depends(get_ctx)) -> Response:
    await centre.mark_all_read(ctx)
    await ctx.db.commit()
    return Response(status_code=204)


@router.post("/notifications/{notification_id}/read", status_code=204)
async def read_notification(notification_id: UUID, ctx: Ctx = Depends(get_ctx)) -> Response:
    await centre.mark_read(ctx, notification_id)
    await ctx.db.commit()
    return Response(status_code=204)


@router.get("/me/notification-preferences", response_model=PreferencesOut)
async def get_notification_preferences(ctx: Ctx = Depends(get_ctx)) -> PreferencesOut:
    return await centre.get_preferences(ctx)


@router.put("/me/notification-preferences", response_model=PreferencesOut)
async def put_notification_preferences(
    body: PreferencesIn, ctx: Ctx = Depends(get_ctx)
) -> PreferencesOut:
    out = await centre.set_preferences(ctx, body)
    await ctx.db.commit()
    return out


@router.get("/me/notification-deliveries", response_model=Page[DeliveryOut])
async def list_notification_deliveries(
    limit: int = DEFAULT_LIMIT, cursor: str | None = None, ctx: Ctx = Depends(get_ctx)
) -> Page[DeliveryOut]:
    return await centre.list_deliveries(ctx, limit=clamp_limit(limit), cursor=cursor)
````

New file `backend/app/notifications/schemas.py`:

````python
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

NotificationCategory = Literal["agreements", "messages"]
DeliveryStatus = Literal["sent", "failed", "skipped", "suppressed"]


class NotificationOut(BaseModel):
    """An in-app entry. `title` and `link` are composed when read (spec D14); `link` is None
    when the target no longer exists."""

    id: UUID
    type: str
    category: NotificationCategory
    target_type: Literal["agreement", "conversation"]
    target_id: UUID
    title: str
    link: str | None
    read_at: datetime | None
    created_at: datetime


class NotificationSummaryOut(BaseModel):
    unread: int
    unread_messages: int


class PreferenceIn(BaseModel):
    # A plain string so an unknown category gets the spec's own message (section 7).
    category: str = Field(max_length=40)
    email_enabled: bool


class PreferencesIn(BaseModel):
    categories: list[PreferenceIn] = Field(max_length=20)


class PreferenceOut(BaseModel):
    category: NotificationCategory
    email_enabled: bool


class PreferencesOut(BaseModel):
    categories: list[PreferenceOut]


class DeliveryOut(BaseModel):
    """One email attempt for the caller (spec D11): never an address, subject or body."""

    id: UUID
    type: str
    channel: Literal["email"]
    status: DeliveryStatus
    created_at: datetime
````

New file `backend/app/notifications/service.py`:

````python
"""The shared notification service (spec 7a, section 9.1).

Inside an action's transaction `notify` writes one in-app entry per recipient (never the actor)
and returns the email jobs. After the route's commit `deliver` sends each job through the
`EmailSender`, in a transaction of its own: a recipient who was erased or whose target is gone
is `skipped`, one whose preference for the category is off is `suppressed`, a send that raises
is `failed`. Every attempt is one `notification_log` row with the type and status only (no
address, subject or body). Delivery never raises: the action has already happened.

Modules register a compose function per notification type (`register_composer`); it returns
the subject and plain-text body, or None when the target no longer exists.
"""

import logging
from collections.abc import Awaitable, Callable, Collection, Iterable, Mapping
from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.access.models import User
from app.auth.deps import Ctx
from app.core.db import set_db_scope
from app.core.email import Email, EmailSender
from app.notifications.models import Notification, NotificationLog, NotificationPreference

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class PendingEmail:
    """One email to try after the commit. `extra` stays in memory (for example a correction
    reason that only that email shows); it is never stored or logged."""

    notification_id: UUID
    user_id: UUID
    type: str
    category: str
    target_type: str
    target_id: UUID
    extra: Mapping[str, str | None] = field(default_factory=dict)


Composer = Callable[[AsyncSession, PendingEmail, str], Awaitable[tuple[str, str] | None]]
_COMPOSERS: dict[str, Composer] = {}


def register_composer(type_: str, composer: Composer) -> None:
    """Register how emails of `type_` are written. Registering the same function again (a
    module imported twice in tests) is harmless; a different one is a programming error."""
    existing = _COMPOSERS.get(type_)
    if existing is not None and existing is not composer:
        raise ValueError(f"a different composer is already registered for {type_!r}")
    _COMPOSERS[type_] = composer


async def notify(
    ctx: Ctx,
    recipients: Iterable[UUID],
    type_: str,
    category: str,
    target_type: str,
    target_id: UUID,
    *,
    email_to: Collection[UUID] | None = None,
    **extra: str | None,
) -> list[PendingEmail]:
    """Inside the action's transaction: an in-app entry for every distinct recipient except the
    actor. Returns the email jobs, for every recipient or only those in `email_to`."""
    users = list(dict.fromkeys(u for u in recipients if u != ctx.user_id))
    if not users:
        return []
    rows = await ctx.db.execute(
        insert(Notification)
        .values(
            [
                {
                    "agency_id": ctx.agency_id,
                    "recipient_user_id": u,
                    "type": type_,
                    "category": category,
                    "target_type": target_type,
                    "target_id": target_id,
                }
                for u in users
            ]
        )
        .returning(Notification.id, Notification.recipient_user_id)
    )
    return [
        PendingEmail(
            notification_id=notification_id,
            user_id=user_id,
            type=type_,
            category=category,
            target_type=target_type,
            target_id=target_id,
            extra=dict(extra),
        )
        for notification_id, user_id in rows
        if email_to is None or user_id in email_to
    ]


async def email_enabled(db: AsyncSession, user_id: UUID, category: str) -> bool:
    """The recipient's choice for the category; no row means the default (on)."""
    enabled = (
        await db.execute(
            select(NotificationPreference.email_enabled).where(
                NotificationPreference.user_id == user_id,
                NotificationPreference.category == category,
            )
        )
    ).scalar_one_or_none()
    return True if enabled is None else bool(enabled)


async def deliver(ctx: Ctx, sender: EmailSender, app_url: str, pending: list[PendingEmail]) -> None:
    """After the action's commit: send each email and log it straight away, each in a short
    transaction of its own, so one failure never loses the records of emails already sent.
    Never raises: the action has already happened."""
    for job in pending:
        try:
            # The scope is transaction-local: set it again for every row's transaction.
            await set_db_scope(ctx.db, agency_id=ctx.agency_id, user_id=ctx.user_id)
            row = await _deliver_one(ctx, sender, app_url, job)
            await ctx.db.execute(insert(NotificationLog).values(row))
            await ctx.db.commit()
        except Exception as exc:  # noqa: BLE001 - delivery is best effort after the commit
            log.error(
                "notification delivery failed",
                extra={"fields": {"type": job.type, "error_type": type(exc).__name__}},
            )
            await ctx.db.rollback()


async def _deliver_one(
    ctx: Ctx, sender: EmailSender, app_url: str, job: PendingEmail
) -> dict[str, object]:
    base: dict[str, object] = {
        "agency_id": ctx.agency_id,
        "recipient_user_id": job.user_id,
        "type": job.type,
        "notification_id": job.notification_id,
        "channel": "email",
        "provider_message_id": None,
    }
    user = (
        await ctx.db.execute(
            select(User.email, User.erased_at.is_not(None)).where(User.id == job.user_id)
        )
    ).one_or_none()
    composer = _COMPOSERS.get(job.type)
    if user is None or user[1] or composer is None:
        return {**base, "status": "skipped"}
    composed = await composer(ctx.db, job, app_url)
    if composed is None:
        return {**base, "status": "skipped"}
    if not await email_enabled(ctx.db, job.user_id, job.category):
        return {**base, "status": "suppressed"}
    subject, text = composed
    try:
        message_id = await sender.send(
            Email(to=str(user[0]), subject=subject, text=text, type=job.type)
        )
    except Exception as exc:  # noqa: BLE001 - one failed send must not stop the others
        log.warning(
            "notification email failed",
            extra={"fields": {"type": job.type, "error_type": type(exc).__name__}},
        )
        return {**base, "status": "failed"}
    return {**base, "status": "sent", "provider_message_id": message_id}
````

- [ ] **Step 4: Run the tests and the gate**

```bash
cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest -q --deselect tests/integration/test_deps.py::test_rotated_token_is_saved_even_if_the_request_is_cancelled
```

Expected: the full backend suite passes. The committed client types lag the API until B-6 regenerates them.

- [ ] **Step 5: Commit**

```bash
git add backend/app/agreements/notifications.py backend/app/agreements/router.py backend/app/main.py backend/app/notifications/centre.py backend/app/notifications/router.py backend/app/notifications/schemas.py backend/app/notifications/service.py backend/tests/integration/test_notifications_api.py backend/tests/isolation/test_isolation_matrix.py
git commit -m "feat(notifications): shared notification service, notification centre, preferences and delivery status; agreement notices move onto it" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```
