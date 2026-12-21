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
            "UPDATE notifications SET category = 'chores' WHERE id = :n",
            "notifications_category_check",
        ),
        (
            "UPDATE notifications SET target_type = 'listing' WHERE id = :n",
            "notifications_target_type_check",
        ),
        (
            "INSERT INTO notification_preferences (user_id, category, email_enabled) "
            "VALUES (:u, 'chores', false)",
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
