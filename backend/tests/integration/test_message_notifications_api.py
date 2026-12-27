from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import bearer_for_role
from tests.factories import (
    add_tenancy_tenant,
    create_landlord_link,
    create_membership,
    create_property,
    create_self_managed_workspace,
    create_tenancy,
    create_user,
)
from tests.fakes import FakeEmailSender, FakeIdentityProvider
from tests.integration.test_conversations_api import _h, _tenancy_body, _world
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
TYPE = "message.received"


async def _log(engine: AsyncEngine, conversation: str) -> dict[UUID, list[str]]:
    """Email statuses per recipient for the conversation's entries, oldest first."""
    async with engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT n.recipient_user_id, l.status FROM notifications n "
                    "JOIN notification_log l ON l.notification_id = n.id "
                    "WHERE n.target_id = :c ORDER BY l.created_at, l.id"
                ),
                {"c": conversation},
            )
        ).all()
    out: dict[UUID, list[str]] = {}
    for user, status in rows:
        out.setdefault(user, []).append(status)
    return out


async def _entries(engine: AsyncEngine, conversation: str) -> dict[UUID, int]:
    async with engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT recipient_user_id, count(*) FROM notifications "
                    "WHERE target_id = :c AND type = :t GROUP BY recipient_user_id"
                ),
                {"c": conversation, "t": TYPE},
            )
        ).all()
    return {user: count for user, count in rows}


async def _send(client: AsyncClient, conversation: str, headers: dict[str, str]) -> Any:
    r = await client.post(
        f"/api/v1/conversations/{conversation}/messages",
        headers=headers,
        json={"body": f"Hi {uuid4()}"},  # never a repeat of the one before
    )
    assert r.status_code == 201, r.text
    return r.json()


async def test_message_entries_and_emails_follow_the_throttle_and_the_staff_rule(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    outbox: FakeEmailSender,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    other_staff = await bearer_for_role(issuer, idp, migrator_engine, "agency_staff", w["agency"])
    r = await client.post(
        "/api/v1/conversations",
        headers=w["tenant_h"],
        json=_tenancy_body(w["tenancy"], subject="Boiler access", body="Secret details"),
    )
    conversation = r.json()["id"]
    # Every managing-side member gets an entry; no staff member is involved yet, so no email.
    entries = await _entries(migrator_engine, conversation)
    assert entries == {w["staff_user"]: 1, other_staff["user"]: 1}
    assert w["landlord"] not in entries and w["tenant"] not in entries
    assert outbox.of_type(TYPE) == []

    await _send(client, conversation, w["staff"])  # staff replies: the tenant is emailed
    email = outbox.of_type(TYPE)[-1]
    async with migrator_engine.connect() as conn:
        address = (
            await conn.execute(
                text(
                    "SELECT concat_ws(', ', address_line1, town || ' ' || postcode) "
                    "FROM properties WHERE id = :p"
                ),
                {"p": w["property"]},
            )
        ).scalar_one()
    assert email.subject == f"New message about {address}"
    assert email.text == (
        f"You have a new message from the agent about {address}.\n\n"
        "Subject: Boiler access\n\n"
        f"Sign in to read it: http://test/messages/{conversation}\n"
    )
    assert "Secret" not in email.text and "Test User" not in email.text

    await _send(client, conversation, w["staff"])  # still unread: in-app only
    assert len(outbox.of_type(TYPE)) == 1
    await client.post(f"/api/v1/conversations/{conversation}/read", headers=w["tenant_h"])
    await _send(client, conversation, w["staff"])  # read again: emailed again
    assert len(outbox.of_type(TYPE)) == 2

    # The tenant writes: the involved staff member is emailed, the other staff member is not.
    await _send(client, conversation, w["tenant_h"])
    log = await _log(migrator_engine, conversation)
    assert log == {w["tenant"]: ["sent", "sent"], w["staff_user"]: ["sent"]}
    # Every message by anyone else is an entry for them, colleagues' replies included.
    assert (await _entries(migrator_engine, conversation))[other_staff["user"]] == 5
    assert "from the tenant" in outbox.of_type(TYPE)[-1].text


async def test_delivery_lines_for_the_managing_side_only(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    outbox: FakeEmailSender,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    second = await create_user(migrator_engine, sub=f"sub-{uuid4()}", full_name="Sam Second")
    await create_membership(migrator_engine, w["agency"], second, "tenant")
    await add_tenancy_tenant(migrator_engine, w["agency"], w["tenancy"], user_id=second)
    second_h = await _h(issuer, idp, migrator_engine, "tenant", w["agency"], second)
    r = await client.put(
        "/api/v1/me/notification-preferences",
        headers=second_h,
        json={"categories": [{"category": "messages", "email_enabled": False}]},
    )
    assert r.status_code == 200, r.text
    r = await client.post(
        "/api/v1/conversations", headers=w["staff"], json=_tenancy_body(w["tenancy"])
    )
    conversation = r.json()["id"]
    first = (
        await client.get(f"/api/v1/conversations/{conversation}/messages", headers=w["staff"])
    ).json()["items"][0]["id"]
    url = f"/api/v1/conversations/{conversation}/messages/{first}/deliveries"
    lines = (await client.get(url, headers=w["staff"])).json()
    assert [
        (x["recipient_role"], x["recipient_name"], x["channel"], x["status"]) for x in lines
    ] == [
        ("Tenant", "Sam Second", "email", "suppressed"),
        ("Tenant", "Tom Tenant", "email", "sent"),
    ]
    assert "@" not in str(lines)
    second_msg = await _send(client, conversation, w["staff"])
    lines = (
        await client.get(
            f"/api/v1/conversations/{conversation}/messages/{second_msg['id']}/deliveries",
            headers=w["staff"],
        )
    ).json()
    assert {(x["recipient_name"], x["channel"], x["status"]) for x in lines} == {
        ("Sam Second", "in_app", "in_app_only"),
        ("Tom Tenant", "in_app", "in_app_only"),
    }
    reply = await _send(client, conversation, w["tenant_h"])
    lines = (
        await client.get(
            f"/api/v1/conversations/{conversation}/messages/{reply['id']}/deliveries",
            headers=w["staff"],
        )
    ).json()
    assert [(x["recipient_role"], x["status"]) for x in lines] == [
        ("Tenant", "in_app_only"),  # Sam: already unread
        ("Agent", "sent"),
    ]
    for h in (w["tenant_h"], w["landlord_h"]):
        assert (await client.get(url, headers=h)).status_code == 403
    r = await client.get(
        f"/api/v1/conversations/{conversation}/messages/{uuid4()}/deliveries",
        headers=w["staff"],
    )
    assert r.status_code == 404 and r.json()["detail"] == "message not found"


async def test_owners_are_always_emailed_and_the_centre_links_to_the_thread(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    outbox: FakeEmailSender,
) -> None:
    owner = await create_user(migrator_engine, sub=f"sub-{uuid4()}", full_name="Olga Owner")
    workspace, _ = await create_self_managed_workspace(migrator_engine, owner)
    prop = await create_property(migrator_engine, workspace, address_line1="4 Elm Row")
    await create_landlord_link(migrator_engine, workspace, prop, owner)
    tenancy = await create_tenancy(migrator_engine, workspace, prop, status="active")
    tenant = await create_user(migrator_engine, sub=f"sub-{uuid4()}", full_name="Tina Tenant")
    await create_membership(migrator_engine, workspace, tenant, "tenant")
    await add_tenancy_tenant(migrator_engine, workspace, tenancy, user_id=tenant, is_lead=True)
    tenant_h = await _h(issuer, idp, migrator_engine, "tenant", workspace, tenant)
    owner_h = await _h(issuer, idp, migrator_engine, "owner_landlord", workspace, owner)
    r = await client.post(
        "/api/v1/conversations", headers=tenant_h, json=_tenancy_body(tenancy, subject="Keys")
    )
    conversation = r.json()["id"]
    assert len(outbox.of_type(TYPE)) == 1
    assert "from the tenant about 4 Elm Row, London E14 5AB" in outbox.of_type(TYPE)[0].text
    items = (await client.get("/api/v1/notifications", headers=owner_h)).json()["items"]
    assert [(i["title"], i["link"]) for i in items] == [
        ("New message about 4 Elm Row, London E14 5AB: Keys", f"/messages/{conversation}")
    ]
    reply = await _send(client, conversation, owner_h)
    assert "from the owner" in outbox.of_type(TYPE)[-1].text
    lines = (
        await client.get(
            f"/api/v1/conversations/{conversation}/messages/{reply['id']}/deliveries",
            headers=owner_h,
        )
    ).json()
    assert [(x["recipient_role"], x["status"]) for x in lines] == [("Tenant", "sent")]
    summary = (await client.get("/api/v1/notifications/summary", headers=owner_h)).json()
    assert summary == {"unread": 1, "unread_messages": 1}
    await client.post(f"/api/v1/conversations/{conversation}/read", headers=owner_h)
    summary = (await client.get("/api/v1/notifications/summary", headers=owner_h)).json()
    assert summary == {"unread": 0, "unread_messages": 0}
