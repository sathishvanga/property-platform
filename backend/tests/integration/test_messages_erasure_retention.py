from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.messages.retention import conversation_kept_until, purge_messages
from tests.auth_helpers import bearer_for_role
from tests.factories import (
    add_tenancy_tenant,
    audit_rows,
    create_agency,
    create_attachment,
    create_conversation,
    create_membership,
    create_message,
    create_notification,
    create_property,
    create_tenancy,
    create_user,
)
from tests.fakes import FakeDocumentStore, FakeIdentityProvider
from tests.integration.test_conversations_api import _exec
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration


async def _one(engine: AsyncEngine, agency: UUID, sql: str, **params: Any) -> list[Any]:
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        return list((await conn.execute(text(sql), params)).all())


async def test_erasure_removes_entries_reads_and_preferences_and_keeps_messages(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    agency = await create_agency(migrator_engine)
    prop = await create_property(migrator_engine, agency)
    ended_on = date(2026, 3, 1)
    tenancy = await create_tenancy(
        migrator_engine, agency, prop, status="ended", start_date=ended_on
    )
    tenant = await create_user(migrator_engine, sub=f"sub-{uuid4()}", full_name="Tess Tenant")
    await create_membership(migrator_engine, agency, tenant, "tenant")
    await add_tenancy_tenant(migrator_engine, agency, tenancy, user_id=tenant, is_lead=True)
    admin = await bearer_for_role(issuer, idp, migrator_engine, "agency_admin", agency)
    conversation = await create_conversation(
        migrator_engine, agency, prop, tenant, tenancy_id=tenancy
    )
    await create_message(migrator_engine, agency, conversation, tenant, body="My flat number")
    await create_notification(migrator_engine, agency, tenant, conversation)
    await _exec(
        migrator_engine,
        agency,
        "INSERT INTO conversation_reads (agency_id, conversation_id, user_id, last_read_at) "
        "VALUES (:a, :c, :u, now())",
        a=agency,
        c=conversation,
        u=tenant,
    )
    async with migrator_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO notification_preferences (user_id, category, email_enabled) "
                "VALUES (:u, 'messages', false)"
            ),
            {"u": tenant},
        )
    person = (await client.get(f"/api/v1/people/{tenant}", headers=admin["headers"])).json()
    assert person["can_erase"] is True
    assert person["erase_notice"] == "Messages they sent are kept until 1 March 2032, then removed"
    r = await client.post(
        f"/api/v1/people/{tenant}/erase",
        headers=admin["headers"],
        json={"confirm_name": "Tess Tenant"},
    )
    assert r.status_code == 200, r.text
    counts = await _one(
        migrator_engine,
        agency,
        "SELECT (SELECT count(*) FROM notifications WHERE recipient_user_id = :u), "
        "(SELECT count(*) FROM conversation_reads WHERE user_id = :u), "
        "(SELECT count(*) FROM notification_preferences WHERE user_id = :u), "
        "(SELECT count(*) FROM messages WHERE sender_user_id = :u AND body <> '')",
        u=tenant,
    )
    assert counts == [(0, 0, 0, 1)]
    page = await client.get(
        f"/api/v1/conversations/{conversation}/messages", headers=admin["headers"]
    )
    assert page.json()["items"][0]["sender"]["name"] == "Erased person"
    assert page.json()["items"][0]["body"] == "My flat number"
    erase = (await audit_rows(migrator_engine, agency, "person.erase"))[0]
    assert erase["metadata"]["notifications_deleted"] == 1
    assert erase["metadata"]["messages_kept"] == 1


async def test_the_notice_while_the_tenancy_runs_and_with_an_agreement(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    agency = await create_agency(migrator_engine)
    prop = await create_property(migrator_engine, agency)
    draft = await create_tenancy(migrator_engine, agency, prop)
    person = await create_user(migrator_engine, sub=f"sub-{uuid4()}", full_name="Ada Applicant")
    await create_membership(migrator_engine, agency, person, "applicant")
    await add_tenancy_tenant(migrator_engine, agency, draft, user_id=person, is_lead=True)
    conversation = await create_conversation(
        migrator_engine, agency, prop, person, tenancy_id=draft
    )
    await create_message(migrator_engine, agency, conversation, person)
    admin = await bearer_for_role(issuer, idp, migrator_engine, "agency_admin", agency)
    out = (await client.get(f"/api/v1/people/{person}", headers=admin["headers"])).json()
    assert out["erase_notice"] == (
        "Messages they sent are kept until 6 years after the tenancy ends, then removed"
    )


def test_kept_until_per_kind() -> None:
    args: dict[str, Any] = {"years": 6, "cancelled_days": 180}
    last = datetime(2026, 5, 4, 10, tzinfo=UTC)
    assert conversation_kept_until(
        kind="property",
        tenancy_status=None,
        ended_on=None,
        cancelled_at=None,
        last_message_at=last,
        **args,
    ) == date(2032, 5, 4)
    assert conversation_kept_until(
        kind="tenancy",
        tenancy_status="ended",
        ended_on=date(2028, 2, 29),
        cancelled_at=None,
        last_message_at=last,
        **args,
    ) == date(2034, 2, 28)
    assert conversation_kept_until(
        kind="tenancy",
        tenancy_status="cancelled",
        ended_on=None,
        cancelled_at=last,
        last_message_at=last,
        **args,
    ) == date(2026, 10, 31)
    assert (
        conversation_kept_until(
            kind="tenancy",
            tenancy_status="active",
            ended_on=None,
            cancelled_at=None,
            last_message_at=last,
            **args,
        )
        is None
    )


async def _tenancy_conversation(
    engine: AsyncEngine, agency: UUID, prop: UUID, author: UUID, *, state: str, days_ago: int
) -> UUID:
    if state == "ended":
        start = date.today() - timedelta(days=days_ago)
        tenancy = await create_tenancy(engine, agency, prop, status="ended", start_date=start)
    else:
        tenancy = await create_tenancy(engine, agency, prop)
        await _exec(
            engine,
            agency,
            "UPDATE tenancies SET status = 'cancelled', "
            "cancelled_at = now() - make_interval(days => :d) WHERE id = :t",
            d=days_ago,
            t=tenancy,
        )
    conversation = await create_conversation(engine, agency, prop, author, tenancy_id=tenancy)
    await create_message(engine, agency, conversation, author, body="Kept or not")
    return conversation


async def test_the_daily_purge_blanks_expired_conversations_and_old_entries(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    agency = await create_agency(migrator_engine)
    prop = await create_property(migrator_engine, agency)
    author = await create_user(migrator_engine, sub=f"sub-{uuid4()}")
    await create_membership(migrator_engine, agency, author, "agency_staff")
    old_ended = await _tenancy_conversation(
        migrator_engine, agency, prop, author, state="ended", days_ago=7 * 366
    )
    recent_ended = await _tenancy_conversation(
        migrator_engine, agency, prop, author, state="ended", days_ago=5 * 365
    )
    stale_cancelled = await _tenancy_conversation(
        migrator_engine, agency, prop, author, state="cancelled", days_ago=200
    )
    fresh_cancelled = await _tenancy_conversation(
        migrator_engine, agency, prop, author, state="cancelled", days_ago=10
    )
    long_ago = datetime.now(UTC) - timedelta(days=7 * 366)
    old_property = await create_conversation(
        migrator_engine, agency, prop, author, last_message_at=long_ago
    )
    old_message = await create_message(
        migrator_engine, agency, old_property, author, body="Old", created_at=long_ago
    )
    await _exec(
        migrator_engine,
        agency,
        "UPDATE conversations SET last_message_at = :t WHERE id = :c",
        t=long_ago,
        c=old_property,
    )
    live_property = await create_conversation(migrator_engine, agency, prop, author)
    await create_message(migrator_engine, agency, live_property, author)
    sent = await create_attachment(
        migrator_engine, agency, old_property, author, message_id=old_message
    )
    old_unsent = await create_attachment(
        migrator_engine,
        agency,
        live_property,
        author,
        created_at=datetime.now(UTC) - timedelta(hours=25),
    )
    new_unsent = await create_attachment(migrator_engine, agency, live_property, author)
    old_entry = await create_notification(
        migrator_engine,
        agency,
        author,
        live_property,
        created_at=datetime.now(UTC) - timedelta(days=400),
    )
    new_entry = await create_notification(migrator_engine, agency, author, live_property)
    await _exec(
        migrator_engine,
        agency,
        "INSERT INTO notification_log (agency_id, recipient_user_id, type, status, created_at, "
        "notification_id) VALUES (:a, :u, 'message.received', 'sent', "
        "now() - interval '400 days', :n), (:a, :u, 'message.received', 'sent', now(), :m)",
        a=agency,
        u=author,
        n=old_entry,
        m=new_entry,
    )
    store = FakeDocumentStore()
    key = f"messages/{agency}/{old_property}/{sent}"
    store.objects[key] = b"%PDF-1.7"
    store.delete_failures = 1  # the first delete fails: that conversation waits for the next run
    runs = [
        await purge_messages(app_engine, store, years=6, cancelled_days=180, notification_days=365)
        for _ in range(3)
    ]
    assert sum(r.conversations for r in runs) == 3 and runs[2].conversations == 0
    rows = dict(
        (r[0], r[1:])
        for r in await _one(
            migrator_engine,
            agency,
            "SELECT c.id, c.purged_at IS NOT NULL, c.subject, "
            "(SELECT string_agg(body, '|') FROM messages m WHERE m.conversation_id = c.id) "
            "FROM conversations c WHERE c.agency_id = :a",
            a=agency,
        )
    )
    for c in (old_ended, stale_cancelled, old_property):
        assert rows[c] == (True, "", ""), c
    for c in (recent_ended, fresh_cancelled, live_property):
        assert rows[c][0] is False and rows[c][1] == "Boiler access", c
    assert key in store.deleted
    attachments = dict(
        (r[0], r[1:])
        for r in await _one(
            migrator_engine,
            agency,
            "SELECT id, purged_at IS NOT NULL, display_filename FROM message_attachments "
            "WHERE agency_id = :a",
            a=agency,
        )
    )
    assert attachments == {
        sent: (True, ""),
        old_unsent: (True, ""),
        new_unsent: (False, "photo.pdf"),
    }
    left = await _one(
        migrator_engine,
        agency,
        "SELECT (SELECT array_agg(id) FROM notifications WHERE agency_id = :a), "
        "(SELECT count(*) FROM notification_log WHERE agency_id = :a)",
        a=agency,
    )
    assert left == [([new_entry], 1)]
    actions = [a["action"] for a in await audit_rows(migrator_engine, agency)]
    assert actions.count("conversation.purge") == 3
    assert actions.count("notifications.purge") == 1
