# Messages and Notifications (Sub-project 7a) Part 02: Conversations, Attachments, Message Notifications, Erasure and Retention

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Read `2026-12-17-messages-00-overview.md` first: its Global Constraints, owner decisions, plan-writer notes and shared contracts apply to every task here.

**Spec:** `docs/superpowers/specs/2026-12-17-messages-notifications-design.md` (binding).

### Task B-3: Conversations API with access rules, closed states, rate limit and the isolation matrix

Six routes under `/api/v1/conversations` (spec section 7): list (most recent first, unread counts, filters), create with the first message, read, messages (newest first, `before` cursor), send, mark read. The `conversation` resolver gives the managing side the whole workspace and everyone else only the conversations of their tenancies (tenancy kind) or properties (property kind), checked on every request (D1, D4). Creating checks the record through its own resolver (404), the starter's right to that kind (audited 403) and the closed state (409); sending re-reads the tenancy status and the archive state under a share lock. The per-user hourly limit is counted after the commit (D17) on top of the per-IP limit. Role labels, participants summary and closed reasons follow plan-writer notes 7 and 8. Every new route joins the isolation matrix, with a same-agency test that tenants and landlords never see each other's kinds.

**Files:**

- Modify: `backend/app/main.py`
- Create: `backend/app/messages/repository.py`
- Create: `backend/app/messages/resolver.py`
- Create: `backend/app/messages/router.py`
- Create: `backend/app/messages/schemas.py`
- Create: `backend/app/messages/service.py`
- Create: `backend/tests/integration/test_conversations_api.py`
- Modify: `backend/tests/isolation/test_isolation_matrix.py`

**Interfaces:**

- `app.messages.resolver.ConversationResolver` registered as `"conversation"` in `app.main`.
- `app.messages.service`: `closed_reason(kind, tenancy_status, archived) -> str | None`; `managing_label(ctx)`; `role_label(ctx, kind, user_id, staff) -> RoleLabel`; `participants_summary(ctx, kind)`; `visible_row(ctx, id)`; `build_out(ctx, row)`; `get_conversation`; `list_conversations(ctx, *, property_id, tenancy_id, unread, limit, cursor)`; `create_conversation(ctx, body) -> (conversation_id, message_id)`; `send_message(ctx, id, body) -> message_id`; `mark_read(ctx, id)`; `list_messages(ctx, id, *, before, limit)`; `get_message_out(ctx, id, message_id)`; `check_rate(request, user_id)`; `count_message(request, user_id)`.
- `app.messages.repository`: `ConversationRow`, `MessageRow`, `NEVER`, `unread_count_expr(user_id)`, `conversation_query(user_id)`, `get_conversation`, `lock_status`, `insert_conversation`, `insert_message`, `mark_read`, `list_messages`, `get_message`, `staff_ids`, `manager_ids`, `member_ids`, `is_tenant_of`, `tenancy_for_conversation`, `property_archived`.
- `app.messages.schemas`: `ConversationIn`, `MessageIn`, `ConversationListItem`, `ConversationOut`, `MessageOut`, `SenderOut`, `AttachmentOut`; `RoleLabel = Literal["Agent", "Owner", "Landlord", "Tenant"]`.

- [ ] **Step 1: Write the tests**

New file `backend/tests/integration/test_conversations_api.py`:

````python
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import bearer_for_role
from tests.factories import (
    add_tenancy_tenant,
    audit_rows,
    create_agency,
    create_conversation,
    create_landlord_link,
    create_membership,
    create_message,
    create_notification,
    create_property,
    create_self_managed_workspace,
    create_tenancy,
    create_user,
    set_user_erased,
    workspace_owner,
)
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
CLOSED_TENANCY = "This conversation is closed because the tenancy has ended"
CLOSED_PROPERTY = "This conversation is closed because the property is archived"


async def _exec(engine: AsyncEngine, agency: UUID, sql: str, **params: Any) -> None:
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        await conn.execute(text(sql), params)


async def _h(
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    engine: AsyncEngine,
    role: str,
    agency: UUID,
    user: UUID | None = None,
) -> dict[str, str]:
    caller = await bearer_for_role(issuer, idp, engine, role, agency, user)
    headers: dict[str, str] = caller["headers"]
    return headers


async def _world(
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    engine: AsyncEngine,
    *,
    tenancy_status: str = "active",
    tenant_role: str = "tenant",
) -> dict[str, Any]:
    """An agency property with a landlord and a tenancy with one tenant, plus a second
    tenancy (another property) with its own tenant, and bearer headers for everyone."""
    agency = await create_agency(engine)
    prop = await create_property(engine, agency)
    landlord = await create_user(engine, sub=f"sub-{uuid4()}", full_name="Lorna Landlord")
    await create_membership(engine, agency, landlord, "landlord")
    await create_landlord_link(engine, agency, prop, landlord)
    tenancy = await create_tenancy(engine, agency, prop, status=tenancy_status)
    tenant = await create_user(engine, sub=f"sub-{uuid4()}", full_name="Tom Tenant")
    await create_membership(engine, agency, tenant, tenant_role)
    await add_tenancy_tenant(engine, agency, tenancy, user_id=tenant, is_lead=True)
    other_prop = await create_property(engine, agency)
    other_tenancy = await create_tenancy(engine, agency, other_prop, status="active")
    other_tenant = await create_user(engine, sub=f"sub-{uuid4()}", full_name="Olive Other")
    await create_membership(engine, agency, other_tenant, "tenant")
    await add_tenancy_tenant(engine, agency, other_tenancy, user_id=other_tenant, is_lead=True)
    staff = await bearer_for_role(issuer, idp, engine, "agency_staff", agency)
    return {
        "agency": agency,
        "property": prop,
        "landlord": landlord,
        "tenancy": tenancy,
        "tenant": tenant,
        "other_property": other_prop,
        "other_tenancy": other_tenancy,
        "other_tenant": other_tenant,
        "staff_user": staff["user"],
        "staff": staff["headers"],
        "landlord_h": await _h(issuer, idp, engine, "landlord", agency, landlord),
        "tenant_h": await _h(issuer, idp, engine, tenant_role, agency, tenant),
        "other_tenant_h": await _h(issuer, idp, engine, "tenant", agency, other_tenant),
    }


def _tenancy_body(tenancy: UUID, subject: str = "Boiler access", body: str = "Hello") -> Any:
    return {"kind": "tenancy", "tenancy_id": str(tenancy), "subject": subject, "body": body}


def _property_body(prop: UUID, subject: str = "Roof repair", body: str = "Hello") -> Any:
    return {"kind": "property", "property_id": str(prop), "subject": subject, "body": body}


async def test_the_managing_side_and_the_tenant_talk_and_the_landlord_never_sees_it(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    r = await client.post(
        "/api/v1/conversations", headers=w["staff"], json=_tenancy_body(w["tenancy"])
    )
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["kind"] == "tenancy" and out["subject"] == "Boiler access"
    assert out["participants_summary"] == "Tenants of this tenancy and the agency"
    assert out["writable"] is True and out["can_send"] is True and out["closed_reason"] is None
    assert out["last_sender_role"] == "Agent" and out["unread_count"] == 0
    conversation = out["id"]

    listed = (await client.get("/api/v1/conversations", headers=w["tenant_h"])).json()["items"]
    assert [(c["id"], c["unread_count"], c["last_sender_role"]) for c in listed] == [
        (conversation, 1, "Agent")
    ]
    reply = await client.post(
        f"/api/v1/conversations/{conversation}/messages",
        headers=w["tenant_h"],
        json={"body": "  Tuesday works  "},
    )
    assert reply.status_code == 201, reply.text
    assert reply.json()["body"] == "Tuesday works"
    assert reply.json()["sender"] == {"name": "Tom Tenant", "role_label": "Tenant", "is_me": True}
    page = (
        await client.get(f"/api/v1/conversations/{conversation}/messages", headers=w["staff"])
    ).json()
    assert [
        (m["body"], m["sender"]["role_label"], m["sender"]["is_me"]) for m in page["items"]
    ] == [
        ("Tuesday works", "Tenant", False),
        ("Hello", "Agent", True),
    ]
    # Landlords never see tenancy conversations (spec D1); other tenants neither.
    for h in (w["landlord_h"], w["other_tenant_h"]):
        r = await client.get(f"/api/v1/conversations/{conversation}", headers=h)
        assert r.status_code == 404 and r.json()["detail"] == "conversation not found"
        assert (await client.get("/api/v1/conversations", headers=h)).json()["items"] == []
    audits = await audit_rows(migrator_engine, w["agency"])
    actions = [(a["action"], a["metadata"]) for a in audits if a["target_id"] == conversation]
    assert actions[0] == (
        "conversation.create",
        {"kind": "tenancy", "property_id": str(w["property"]), "tenancy_id": str(w["tenancy"])},
    )
    assert [a[0] for a in actions[1:]] == ["message.send", "message.send"]
    assert all(set(a[1]) == {"message_id", "attachment_count"} for a in actions[1:])
    assert "Boiler" not in str(audits) and "Tuesday" not in str(audits)


async def test_who_may_start_which_kind(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    r = await client.post(
        "/api/v1/conversations", headers=w["tenant_h"], json=_tenancy_body(w["tenancy"])
    )
    assert r.status_code == 201, r.text
    r = await client.post(
        "/api/v1/conversations", headers=w["tenant_h"], json=_tenancy_body(w["other_tenancy"])
    )
    assert r.status_code == 404 and r.json()["detail"] == "tenancy not found"
    r = await client.post(
        "/api/v1/conversations", headers=w["tenant_h"], json=_property_body(w["property"])
    )
    assert r.status_code == 404 and r.json()["detail"] == "property not found"
    r = await client.post(
        "/api/v1/conversations", headers=w["landlord_h"], json=_property_body(w["property"])
    )
    assert r.status_code == 201, r.text
    assert r.json()["participants_summary"] == "Landlords of this property and the agency"
    assert r.json()["last_sender_role"] == "Landlord"
    # The landlord can see the tenancy, but tenancy conversations are not theirs to start.
    r = await client.post(
        "/api/v1/conversations", headers=w["landlord_h"], json=_tenancy_body(w["tenancy"])
    )
    assert r.status_code == 403
    assert r.json()["detail"] == "You cannot start this kind of conversation"
    denied = await audit_rows(migrator_engine, w["agency"], "conversation.create")
    assert [(d["outcome"], d["target_type"], d["target_id"]) for d in denied][-1] == (
        "denied",
        "tenancy",
        str(w["tenancy"]),
    )
    r = await client.post(
        "/api/v1/conversations", headers=w["staff"], json=_property_body(w["other_property"])
    )
    assert r.status_code == 201, r.text
    r = await client.post("/api/v1/conversations", headers=w["staff"], json=_tenancy_body(uuid4()))
    assert r.status_code == 404
    r = await client.post(
        "/api/v1/conversations",
        headers=w["staff"],
        json={**_tenancy_body(w["tenancy"]), "tenancy_id": None},
    )
    assert r.status_code == 422 and r.json()["errors"][0]["msg"] == "Choose a tenancy"
    r = await client.post(
        "/api/v1/conversations",
        headers=w["staff"],
        json={**_property_body(w["property"]), "property_id": None},
    )
    assert r.status_code == 422 and r.json()["errors"][0]["msg"] == "Choose a property"


async def test_applicants_on_a_draft_tenancy_take_part_as_tenants(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine, tenancy_status="draft", tenant_role="applicant")
    r = await client.post(
        "/api/v1/conversations", headers=w["tenant_h"], json=_tenancy_body(w["tenancy"])
    )
    assert r.status_code == 201, r.text
    assert r.json()["last_sender_role"] == "Tenant"
    listed = (await client.get("/api/v1/conversations", headers=w["staff"])).json()["items"]
    assert [c["id"] for c in listed] == [r.json()["id"]]


async def test_in_a_self_managed_workspace_the_owner_is_the_managing_side(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    owner_user = await create_user(migrator_engine, sub=f"sub-{uuid4()}", full_name="Olga Owner")
    workspace, _ = await create_self_managed_workspace(migrator_engine, owner_user)
    prop = await create_property(migrator_engine, workspace)
    await create_landlord_link(migrator_engine, workspace, prop, owner_user)
    co_owner = await create_user(migrator_engine, sub=f"sub-{uuid4()}", full_name="Colin Co")
    await create_membership(migrator_engine, workspace, co_owner, "landlord")
    await create_landlord_link(migrator_engine, workspace, prop, co_owner, is_primary=False)
    tenancy = await create_tenancy(migrator_engine, workspace, prop, status="active")
    tenant = await create_user(migrator_engine, sub=f"sub-{uuid4()}", full_name="Tina Tenant")
    await create_membership(migrator_engine, workspace, tenant, "tenant")
    await add_tenancy_tenant(migrator_engine, workspace, tenancy, user_id=tenant, is_lead=True)
    owner_h = await _h(issuer, idp, migrator_engine, "owner_landlord", workspace)
    tenant_h = await _h(issuer, idp, migrator_engine, "tenant", workspace, tenant)
    co_h = await _h(issuer, idp, migrator_engine, "landlord", workspace, co_owner)

    r = await client.post("/api/v1/conversations", headers=tenant_h, json=_tenancy_body(tenancy))
    assert r.json()["participants_summary"] == "Tenants of this tenancy and the owner"
    conversation = r.json()["id"]
    r = await client.post(
        f"/api/v1/conversations/{conversation}/messages", headers=owner_h, json={"body": "Hi"}
    )
    assert r.json()["sender"]["role_label"] == "Owner"
    r = await client.post("/api/v1/conversations", headers=co_h, json=_property_body(prop))
    assert r.status_code == 201
    assert r.json()["participants_summary"] == "Landlords of this property and the owner"
    owner_list = (await client.get("/api/v1/conversations", headers=owner_h)).json()["items"]
    assert len(owner_list) == 2
    co_list = (await client.get("/api/v1/conversations", headers=co_h)).json()["items"]
    assert [c["kind"] for c in co_list] == ["property"]
    owner_id, _, _ = await workspace_owner(migrator_engine, workspace)
    assert owner_id == owner_user


@pytest.mark.parametrize("change", ["ended", "cancelled", "archived"])
async def test_closed_records_refuse_new_conversations_and_messages(
    change: str,
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    w = await _world(issuer, idp, migrator_engine, tenancy_status="draft")
    tenancy_c = await create_conversation(
        migrator_engine, w["agency"], w["property"], w["staff_user"], tenancy_id=w["tenancy"]
    )
    property_c = await create_conversation(
        migrator_engine, w["agency"], w["property"], w["staff_user"]
    )
    if change == "ended":
        await _exec(
            migrator_engine,
            w["agency"],
            "UPDATE tenancies SET status = 'active', activated_at = now() WHERE id = :t",
            t=w["tenancy"],
        )
        await _exec(
            migrator_engine,
            w["agency"],
            "UPDATE tenancies SET status = 'ended', ended_on = start_date, "
            "end_reason = 'other' WHERE id = :t",
            t=w["tenancy"],
        )
    elif change == "cancelled":
        await _exec(
            migrator_engine,
            w["agency"],
            "UPDATE tenancies SET status = 'cancelled', cancelled_at = now() WHERE id = :t",
            t=w["tenancy"],
        )
    else:
        await _exec(
            migrator_engine,
            w["agency"],
            "UPDATE properties SET archived_at = now() WHERE id = :p",
            p=w["property"],
        )
    closed_c, message, body = (
        (property_c, CLOSED_PROPERTY, _property_body(w["property"]))
        if change == "archived"
        else (tenancy_c, CLOSED_TENANCY, _tenancy_body(w["tenancy"]))
    )
    r = await client.post("/api/v1/conversations", headers=w["staff"], json=body)
    assert r.status_code == 409 and r.json()["detail"] == message
    r = await client.post(
        f"/api/v1/conversations/{closed_c}/messages", headers=w["staff"], json={"body": "Hi"}
    )
    assert r.status_code == 409 and r.json()["detail"] == message
    got = (await client.get(f"/api/v1/conversations/{closed_c}", headers=w["staff"])).json()
    assert (got["writable"], got["can_send"], got["closed_reason"]) == (False, False, message)
    # History stays readable.
    assert (
        await client.get(f"/api/v1/conversations/{closed_c}/messages", headers=w["staff"])
    ).status_code == 200


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("subject", "   ", "Enter a subject of up to 120 characters"),
        ("subject", "a" * 121, "Enter a subject of up to 120 characters"),
        ("body", " ", "Enter a message of up to 5,000 characters"),
        ("body", "a" * 5001, "Enter a message of up to 5,000 characters"),
    ],
)
async def test_subject_and_body_limits(
    field: str,
    value: str,
    message: str,
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    body = {**_tenancy_body(w["tenancy"]), field: value}
    r = await client.post("/api/v1/conversations", headers=w["staff"], json=body)
    assert r.status_code == 422
    assert r.json()["errors"] == [{"loc": ["body", field], "msg": message}]
    if field == "body":
        conversation = await create_conversation(
            migrator_engine, w["agency"], w["property"], w["staff_user"], tenancy_id=w["tenancy"]
        )
        r = await client.post(
            f"/api/v1/conversations/{conversation}/messages",
            headers=w["staff"],
            json={"body": value},
        )
        assert r.status_code == 422 and r.json()["errors"][0]["msg"] == message


async def test_the_message_rate_limit_counts_only_sent_messages(
    app: FastAPI,
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    app.state.settings.message_rate_per_hour = 2
    w = await _world(issuer, idp, migrator_engine)
    conversation = await create_conversation(
        migrator_engine, w["agency"], w["property"], w["staff_user"], tenancy_id=w["tenancy"]
    )
    url = f"/api/v1/conversations/{conversation}/messages"
    assert (await client.post(url, headers=w["tenant_h"], json={"body": ""})).status_code == 422
    for _ in range(2):
        assert (
            await client.post(url, headers=w["tenant_h"], json={"body": "Hi"})
        ).status_code == 201
    r = await client.post(url, headers=w["tenant_h"], json={"body": "Hi"})
    assert r.status_code == 429 and r.headers["Retry-After"] == "3600"
    r = await client.post(
        "/api/v1/conversations", headers=w["tenant_h"], json=_tenancy_body(w["tenancy"])
    )
    assert r.status_code == 429
    # Another person has their own quota.
    assert (await client.post(url, headers=w["staff"], json={"body": "Hi"})).status_code == 201


async def test_unread_counts_filter_and_marking_read(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    quiet = await create_conversation(
        migrator_engine,
        w["agency"],
        w["property"],
        w["tenant"],
        tenancy_id=w["tenancy"],
        subject="Quiet",
        last_message_at=datetime.now(UTC) - timedelta(days=1),
    )
    r = await client.post(
        "/api/v1/conversations", headers=w["staff"], json=_tenancy_body(w["tenancy"])
    )
    conversation = r.json()["id"]
    await create_message(
        migrator_engine, w["agency"], UUID(conversation), w["staff_user"], body="More"
    )
    entry = await create_notification(migrator_engine, w["agency"], w["tenant"], UUID(conversation))
    other_entry = await create_notification(migrator_engine, w["agency"], w["tenant"], quiet)

    listed = (await client.get("/api/v1/conversations", headers=w["tenant_h"])).json()["items"]
    assert [(c["id"], c["unread_count"]) for c in listed] == [(conversation, 2), (str(quiet), 0)]
    unread = await client.get("/api/v1/conversations?unread=true", headers=w["tenant_h"])
    assert [c["id"] for c in unread.json()["items"]] == [conversation]
    # Opening does not mark read; /read does, with its message notifications.
    got = await client.get(f"/api/v1/conversations/{conversation}", headers=w["tenant_h"])
    assert got.json()["unread_count"] == 2
    r = await client.post(f"/api/v1/conversations/{conversation}/read", headers=w["tenant_h"])
    assert r.status_code == 204
    got = await client.get(f"/api/v1/conversations/{conversation}", headers=w["tenant_h"])
    assert got.json()["unread_count"] == 0
    async with migrator_engine.connect() as conn:
        read = dict(
            (
                await conn.execute(
                    text("SELECT id, read_at IS NOT NULL FROM notifications WHERE id IN (:a, :b)"),
                    {"a": entry, "b": other_entry},
                )
            ).all()
        )
    assert read == {entry: True, other_entry: False}
    by_property = await client.get(
        f"/api/v1/conversations?property_id={w['property']}&limit=1", headers=w["staff"]
    )
    assert [c["id"] for c in by_property.json()["items"]] == [conversation]
    rest = await client.get(
        f"/api/v1/conversations?property_id={w['property']}&limit=1"
        f"&cursor={by_property.json()['next_cursor']}",
        headers=w["staff"],
    )
    assert [c["id"] for c in rest.json()["items"]] == [str(quiet)]
    by_tenancy = await client.get(
        f"/api/v1/conversations?tenancy_id={w['other_tenancy']}", headers=w["staff"]
    )
    assert by_tenancy.json()["items"] == []


async def test_messages_page_newest_first_and_show_erased_senders(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    conversation = await create_conversation(
        migrator_engine, w["agency"], w["property"], w["tenant"], tenancy_id=w["tenancy"]
    )
    start = datetime.now(UTC) - timedelta(hours=3)
    ids = []
    for i, sender in enumerate((w["tenant"], w["staff_user"], w["tenant"])):
        ids.append(
            await create_message(
                migrator_engine,
                w["agency"],
                conversation,
                sender,
                body=f"Message {i}",
                created_at=start + timedelta(minutes=i),
            )
        )
    await set_user_erased(migrator_engine, w["tenant"])
    first = (
        await client.get(
            f"/api/v1/conversations/{conversation}/messages?limit=2", headers=w["staff"]
        )
    ).json()
    assert [
        (m["body"], m["sender"]["name"], m["sender"]["role_label"]) for m in first["items"]
    ] == [
        ("Message 2", "Erased person", "Tenant"),
        ("Message 1", "Test User", "Agent"),
    ]
    rest = (
        await client.get(
            f"/api/v1/conversations/{conversation}/messages?limit=2&before={first['next_cursor']}",
            headers=w["staff"],
        )
    ).json()
    assert [m["id"] for m in rest["items"]] == [str(ids[0])] and rest["next_cursor"] is None


async def test_access_follows_current_relationships(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    tenancy_c = await create_conversation(
        migrator_engine, w["agency"], w["property"], w["tenant"], tenancy_id=w["tenancy"]
    )
    property_c = await create_conversation(
        migrator_engine, w["agency"], w["property"], w["landlord"]
    )
    assert (
        await client.get(f"/api/v1/conversations/{tenancy_c}", headers=w["tenant_h"])
    ).status_code == 200
    assert (
        await client.get(f"/api/v1/conversations/{property_c}", headers=w["landlord_h"])
    ).status_code == 200
    await _exec(
        migrator_engine,
        w["agency"],
        "DELETE FROM tenancy_tenants WHERE tenancy_id = :t AND user_id = :u",
        t=w["tenancy"],
        u=w["tenant"],
    )
    await _exec(
        migrator_engine,
        w["agency"],
        "DELETE FROM property_landlords WHERE property_id = :p AND user_id = :u",
        p=w["property"],
        u=w["landlord"],
    )
    for h, c in ((w["tenant_h"], tenancy_c), (w["landlord_h"], property_c)):
        assert (await client.get(f"/api/v1/conversations/{c}", headers=h)).status_code == 404
        r = await client.post(f"/api/v1/conversations/{c}/messages", headers=h, json={"body": "Hi"})
        assert r.status_code == 404
    await _exec(
        migrator_engine,
        w["agency"],
        "UPDATE memberships SET status = 'removed' WHERE agency_id = :a AND user_id = :u",
        a=w["agency"],
        u=w["staff_user"],
    )
    r = await client.get(f"/api/v1/conversations/{tenancy_c}", headers=w["staff"])
    assert r.status_code == 403  # no active membership any more
````

Diff for `backend/tests/isolation/test_isolation_matrix.py`:

````diff
diff --git a/backend/tests/isolation/test_isolation_matrix.py b/backend/tests/isolation/test_isolation_matrix.py
index de30b9c..b63ac54 100644
--- a/backend/tests/isolation/test_isolation_matrix.py
+++ b/backend/tests/isolation/test_isolation_matrix.py
@@ -16,10 +16,12 @@ from tests.factories import (
     create_agency,
     create_application,
     create_application_check,
+    create_conversation,
     create_landlord_link,
     create_listing,
     create_listing_photo,
     create_membership,
+    create_message,
     create_notification,
     create_property,
     create_self_managed_workspace,
@@ -343,8 +345,9 @@ async def _lettings_world(
 ) -> dict[str, UUID]:
     """One agency's records: a property with a landlord, a draft tenancy with a tenant, a
     published listing with a photo, an application whose lead is an applicant member, that
-    applicant's viewing request for the listing, and the draft's agreement under review (its
-    unsigned file and the tenant's received signed copy).
+    applicant's viewing request for the listing, the draft's agreement under review (its
+    unsigned file and the tenant's received signed copy), and the tenant's tenancy conversation
+    with one message.
     In a self-managed workspace the authority is `landlord` and the owner is a co-landlord
     (as on every property they create)."""
     agency = agency or await create_agency(engine)
@@ -377,6 +380,8 @@ async def _lettings_world(
     await create_application_check(engine, agency, person, "affordability")  # apply makes these
     viewing = await create_viewing(engine, agency, listing, applicant)
     agreement = await set_agreement_state(engine, agency, tenancy, "under_agency_review")
+    conversation = await create_conversation(engine, agency, prop, tenant, tenancy_id=tenancy)
+    message = await create_message(engine, agency, conversation, tenant)
     return {
         "agency": agency,
         "property": prop,
@@ -392,6 +397,8 @@ async def _lettings_world(
         "agreement": agreement["agreement"],
         "agreement_file": agreement["unsigned"],
         "signer": agreement["signers"][0],
+        "conversation": conversation,
+        "message": message,
     }
 
 
@@ -538,6 +545,16 @@ RECORD_ENDPOINTS: list[tuple[str, str, Any, str]] = [
         "agreements.manage",
     ),
     ("POST", "/api/v1/agreements/{agreement}/cancel", {"reason": "Wrong"}, "agreements.manage"),
+    (
+        "POST",
+        "/api/v1/conversations",
+        {"kind": "tenancy", "tenancy_id": "{tenancy}", "subject": "Hi", "body": "Hello"},
+        "messages.use",
+    ),
+    ("GET", "/api/v1/conversations/{conversation}", None, "messages.use"),
+    ("GET", "/api/v1/conversations/{conversation}/messages", None, "messages.use"),
+    ("POST", "/api/v1/conversations/{conversation}/messages", {"body": "Hi"}, "messages.use"),
+    ("POST", "/api/v1/conversations/{conversation}/read", None, "messages.use"),
 ]
 
 # Record routes answered only for a landlord of the property (agency roles get 404 too).
@@ -586,6 +603,7 @@ LIST_ENDPOINTS: list[tuple[str, str, str]] = [
     ("/api/v1/applications", "applications.view", "property_id"),
     ("/api/v1/viewings", "viewings.view", "property_id"),
     ("/api/v1/agreements", "agreements.view", "property_id"),
+    ("/api/v1/conversations", "messages.use", "property_id"),
 ]
 CREATE_ENDPOINTS: list[tuple[str, str, Any, str]] = [
     (
@@ -706,6 +724,8 @@ EXPECTED_LETTINGS_PERMISSIONS = {
         "viewings.manage",
         "agreements.view",
         "agreements.manage",
+        "messages.use",
+        "messages.manage",
     },
     "agency_staff": {
         "properties.view",
@@ -721,6 +741,8 @@ EXPECTED_LETTINGS_PERMISSIONS = {
         "viewings.manage",
         "agreements.view",
         "agreements.manage",
+        "messages.use",
+        "messages.manage",
     },
     # The two `_own` permissions: migration 0012. Owners never hold them.
     "landlord": {
@@ -735,8 +757,9 @@ EXPECTED_LETTINGS_PERMISSIONS = {
         "agreements.view",
         "agreements.approve",
         "agreements.sign",
+        "messages.use",
     },
-    "tenant": {"tenancies.view", "agreements.view", "agreements.sign"},
+    "tenant": {"tenancies.view", "agreements.view", "agreements.sign", "messages.use"},
     "applicant": {
         "applications.view",
         "applications.apply",
@@ -744,6 +767,7 @@ EXPECTED_LETTINGS_PERMISSIONS = {
         "viewings.request",
         "agreements.view",
         "agreements.sign",
+        "messages.use",
     },
     # agency_admin's lettings permissions; never properties.set_approval (migration 0011).
     "owner_landlord": {
@@ -762,6 +786,8 @@ EXPECTED_LETTINGS_PERMISSIONS = {
         "agreements.view",
         "agreements.manage",
         "agreements.sign",
+        "messages.use",
+        "messages.manage",
     },
 }
 LETTINGS_PERMISSIONS = {p for perms in EXPECTED_LETTINGS_PERMISSIONS.values() for p in perms}
@@ -850,6 +876,13 @@ SNAPSHOT_SQL: list[tuple[str, str]] = [
     ("SELECT count(*) FROM agreement_events WHERE agreement_id = :id", "agreement"),
     ("SELECT status, correction_reason FROM agreement_signers WHERE id = :id", "signer"),
     ("SELECT count(*) FROM agreements WHERE tenancy_id = :id", "tenancy"),
+    (
+        "SELECT subject, last_message_at, purged_at FROM conversations WHERE id = :id",
+        "conversation",
+    ),
+    ("SELECT count(*) FROM messages WHERE conversation_id = :id", "conversation"),
+    ("SELECT count(*) FROM conversation_reads WHERE conversation_id = :id", "conversation"),
+    ("SELECT count(*) FROM conversations WHERE property_id = :id", "property"),
 ]
 
 
@@ -1231,6 +1264,7 @@ async def test_lettings_lists_never_show_other_agency(
         "/api/v1/applications": "application",
         "/api/v1/viewings": "viewing",
         "/api/v1/agreements": "agreement",
+        "/api/v1/conversations": "conversation",
     }
     for path, permission, filter_name in LIST_ENDPOINTS:
         plain, filtered = path + "?limit=100", f"{path}?{filter_name}={world_b['property']}"
@@ -1419,6 +1453,61 @@ async def test_resolvers_refuse_writes_on_other_peoples_records(
     assert await _denied_count(migrator_engine, agency) - denied_before >= refusals
 
 
+@pytest.mark.parametrize("mode", AUTH_MODES)
+async def test_conversations_keep_tenants_and_landlords_to_their_own(
+    mode: str,
+    client: AsyncClient,
+    cognito: FakeCognito,
+    idp: FakeIdentityProvider,
+    issuer: FakeIssuer,
+    migrator_engine: AsyncEngine,
+) -> None:
+    """Same agency (spec 6.1 and D1): a tenant reads and writes only their tenancy's
+    conversations, a landlord only their property's; landlords never see tenancy conversations
+    on their own property, tenants never see property conversations, and nothing in B's
+    conversations changes."""
+    world_a = await _lettings_world(migrator_engine)
+    agency = world_a["agency"]
+    world_b = await _lettings_world(migrator_engine, agency)
+    a_property_c = await create_conversation(
+        migrator_engine, agency, world_a["property"], world_a["landlord"]
+    )
+    b_property_c = await create_conversation(
+        migrator_engine, agency, world_b["property"], world_b["landlord"]
+    )
+    before = await _snapshot(migrator_engine, world_b)
+    for role, own, refused in [
+        (
+            "tenant",
+            world_a["conversation"],
+            [world_b["conversation"], a_property_c, b_property_c],
+        ),
+        (
+            "landlord",
+            a_property_c,
+            [world_a["conversation"], world_b["conversation"], b_property_c],
+        ),
+    ]:
+        h = await _as_user(
+            mode, client, cognito, idp, issuer, migrator_engine, role, agency, world_a[role]
+        )
+        assert (await client.get(f"/api/v1/conversations/{own}", headers=h)).status_code == 200
+        for other in refused:
+            for method, suffix, body in [
+                ("GET", "", None),
+                ("GET", "/messages", None),
+                ("POST", "/messages", {"body": "Hi"}),
+                ("POST", "/read", None),
+            ]:
+                r = await client.request(
+                    method, f"/api/v1/conversations/{other}{suffix}", headers=h, json=body
+                )
+                assert _problem(r) == NOT_FOUND, (role, method, suffix, r.text)
+        listed = {c["id"] for c in await _all_items(client, "/api/v1/conversations", h)}
+        assert listed == {str(own)}, role
+    assert await _snapshot(migrator_engine, world_b) == before
+
+
 def _kind(path: str) -> str:
     return {
         "properties": "property",
@@ -1426,6 +1515,7 @@ def _kind(path: str) -> str:
         "applications": "application",
         "viewings": "viewing",
         "agreements": "agreement",
+        "conversations": "conversation",
     }[path.split("/")[3]]
 
 
````

- [ ] **Step 2: Run them and see them fail**

```bash
cd backend && uv run pytest tests/integration/test_conversations_api.py tests/isolation/test_isolation_matrix.py -q
```

Expected: `test_conversations_api.py` fails with 404 on every `/api/v1/conversations` call (no router); the matrix fails on the missing `conversation` world rows and routes.

- [ ] **Step 3: Implement**

Diff for `backend/app/main.py`:

````diff
diff --git a/backend/app/main.py b/backend/app/main.py
index 2576ee0..e69191f 100644
--- a/backend/app/main.py
+++ b/backend/app/main.py
@@ -34,6 +34,8 @@ from app.listings.resolver import ListingResolver
 from app.listings.router import router as listings_router
 from app.marketplace.operator_router import router as operator_router
 from app.marketplace.public_router import router as marketplace_router
+from app.messages.resolver import ConversationResolver
+from app.messages.router import router as messages_router
 from app.notifications.router import router as notifications_router
 from app.people.router import router as people_router
 from app.properties.resolver import PropertyResolver
@@ -138,6 +140,8 @@ def create_app(
     register_resolver("viewing", ViewingResolver())
     app.include_router(agreements_router)
     register_resolver("agreement", AgreementResolver())
+    app.include_router(messages_router)
+    register_resolver("conversation", ConversationResolver())
     app.include_router(people_router)
     # The notification centre and preferences: own rows only, no resolver.
     app.include_router(notifications_router)
````

New file `backend/app/messages/repository.py`:

````python
"""Conversation and message rows (spec 7a, section 5). Every query runs under the agency scope
(row-level security); resolvers narrow further."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    ColumnElement,
    Select,
    and_,
    func,
    insert,
    literal_column,
    or_,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.access.models import Membership, Permission, User, role_permissions
from app.messages.models import Conversation, ConversationRead, Message
from app.properties.address import property_address_expr
from app.properties.models import Property, PropertyLandlord
from app.tenancies.models import Tenancy, TenancyTenant

NEVER: ColumnElement[datetime] = literal_column("'-infinity'::timestamptz")


@dataclass(frozen=True)
class ConversationRow:
    id: UUID
    agency_id: UUID
    kind: str
    property_id: UUID
    tenancy_id: UUID | None
    subject: str
    created_by: UUID
    last_message_at: datetime
    purged_at: datetime | None
    created_at: datetime
    address: str
    tenancy_status: str | None
    property_archived: bool
    unread_count: int
    last_sender_id: UUID | None


@dataclass(frozen=True)
class MessageRow:
    id: UUID
    conversation_id: UUID
    sender_user_id: UUID
    sender_name: str
    sender_erased: bool
    body: str
    blanked_at: datetime | None
    created_at: datetime


def read_at_for(user_id: UUID) -> Any:
    return (
        select(ConversationRead.last_read_at)
        .where(
            ConversationRead.conversation_id == Conversation.id,
            ConversationRead.user_id == user_id,
        )
        .correlate_except(ConversationRead)
        .scalar_subquery()
    )


def unread_count_expr(user_id: UUID) -> Any:
    """Messages from other people after the user's last read (all of them if never read)."""
    return (
        select(func.count(Message.id))
        .where(
            Message.conversation_id == Conversation.id,
            Message.sender_user_id != user_id,
            Message.created_at > func.coalesce(read_at_for(user_id), NEVER),
        )
        .correlate_except(Message)
        .scalar_subquery()
    )


def _last_sender_expr() -> Any:
    return (
        select(Message.sender_user_id)
        .where(Message.conversation_id == Conversation.id)
        .order_by(Message.created_at.desc(), Message.id.desc())
        .limit(1)
        .correlate_except(Message)
        .scalar_subquery()
    )


def conversation_query(user_id: UUID) -> Select[Any]:
    return (
        select(
            Conversation.id,
            Conversation.agency_id,
            Conversation.kind,
            Conversation.property_id,
            Conversation.tenancy_id,
            Conversation.subject,
            Conversation.created_by,
            Conversation.last_message_at,
            Conversation.purged_at,
            Conversation.created_at,
            property_address_expr(),
            Tenancy.status,
            Property.archived_at.is_not(None),
            unread_count_expr(user_id),
            _last_sender_expr(),
        )
        .join(Property, Property.id == Conversation.property_id)
        .outerjoin(Tenancy, Tenancy.id == Conversation.tenancy_id)
    )


def to_row(r: Any) -> ConversationRow:
    return ConversationRow(*r)


async def get_conversation(
    db: AsyncSession, conversation_id: UUID, user_id: UUID
) -> ConversationRow | None:
    r = (
        await db.execute(conversation_query(user_id).where(Conversation.id == conversation_id))
    ).one_or_none()
    return to_row(r) if r else None


async def lock_status(db: AsyncSession, row: ConversationRow) -> tuple[str | None, bool]:
    """Re-read the tenancy status and the property's archive state under a share lock, so a
    tenancy ended or a property archived in the meantime is seen (spec section 11)."""
    archived = (
        await db.execute(
            select(Property.archived_at.is_not(None))
            .where(Property.id == row.property_id)
            .with_for_update(read=True)
        )
    ).scalar_one()
    status = None
    if row.tenancy_id is not None:
        status = (
            await db.execute(
                select(Tenancy.status)
                .where(Tenancy.id == row.tenancy_id)
                .with_for_update(read=True)
            )
        ).scalar_one()
    return status, bool(archived)


async def insert_conversation(db: AsyncSession, values: dict[str, Any]) -> UUID:
    conversation_id: UUID = (
        await db.execute(
            insert(Conversation)
            .values(**values, last_message_at=func.now())
            .returning(Conversation.id)
        )
    ).scalar_one()
    return conversation_id


async def insert_message(
    db: AsyncSession, *, agency_id: UUID, conversation_id: UUID, sender: UUID, body: str
) -> UUID:
    message_id: UUID = (
        await db.execute(
            insert(Message)
            .values(
                agency_id=agency_id,
                conversation_id=conversation_id,
                sender_user_id=sender,
                body=body,
            )
            .returning(Message.id)
        )
    ).scalar_one()
    await db.execute(
        update(Conversation)
        .where(Conversation.id == conversation_id)
        .values(last_message_at=func.now(), updated_at=func.now())
    )
    return message_id


async def mark_read(
    db: AsyncSession, *, agency_id: UUID, conversation_id: UUID, user_id: UUID
) -> None:
    await db.execute(
        pg_insert(ConversationRead)
        .values(
            agency_id=agency_id,
            conversation_id=conversation_id,
            user_id=user_id,
            last_read_at=func.now(),
        )
        .on_conflict_do_update(
            index_elements=["conversation_id", "user_id"],
            set_={"last_read_at": func.now()},
        )
    )


def _message_query() -> Select[Any]:
    return select(
        Message.id,
        Message.conversation_id,
        Message.sender_user_id,
        User.full_name,
        User.erased_at.is_not(None),
        Message.body,
        Message.blanked_at,
        Message.created_at,
    ).join(User, User.id == Message.sender_user_id)


async def list_messages(
    db: AsyncSession,
    conversation_id: UUID,
    *,
    before: tuple[datetime, UUID] | None,
    limit: int,
) -> list[MessageRow]:
    """Newest first, `limit` + 1 rows (the extra one says there is more)."""
    stmt = _message_query().where(Message.conversation_id == conversation_id)
    if before is not None:
        at, id_ = before
        stmt = stmt.where(
            or_(Message.created_at < at, and_(Message.created_at == at, Message.id < id_))
        )
    stmt = stmt.order_by(Message.created_at.desc(), Message.id.desc()).limit(limit + 1)
    return [MessageRow(*r) for r in await db.execute(stmt)]


async def get_message(
    db: AsyncSession, conversation_id: UUID, message_id: UUID
) -> MessageRow | None:
    r = (
        await db.execute(
            _message_query().where(
                Message.conversation_id == conversation_id, Message.id == message_id
            )
        )
    ).one_or_none()
    return MessageRow(*r) if r else None


def _managing_roles() -> Select[tuple[int]]:
    return (
        select(role_permissions.c.role_id)
        .join(Permission, Permission.id == role_permissions.c.permission_id)
        .where(Permission.key == "messages.manage")
    )


async def staff_ids(db: AsyncSession, agency_id: UUID, user_ids: set[UUID]) -> set[UUID]:
    """Of `user_ids`, those who hold or held a managing-side role in the workspace (any
    membership status, so a former staff member is still labelled as the agent)."""
    if not user_ids:
        return set()
    rows = await db.execute(
        select(Membership.user_id).where(
            Membership.agency_id == agency_id,
            Membership.user_id.in_(user_ids),
            Membership.role_id.in_(_managing_roles()),
        )
    )
    return set(rows.scalars())


def _active_with(permission: str, agency_id: UUID) -> Select[tuple[UUID]]:
    """Users with an active membership in the agency whose role holds `permission`."""
    return (
        select(Membership.user_id)
        .join(role_permissions, role_permissions.c.role_id == Membership.role_id)
        .join(Permission, Permission.id == role_permissions.c.permission_id)
        .where(
            Membership.agency_id == agency_id,
            Membership.status == "active",
            Permission.key == permission,
        )
    )


async def manager_ids(db: AsyncSession, agency_id: UUID) -> list[UUID]:
    """The managing side: every active holder of `messages.manage` in the workspace."""
    rows = await db.execute(
        _active_with("messages.manage", agency_id)
        .where(Membership.user_id.in_(select(User.id).where(User.erased_at.is_(None))))
        .distinct()
    )
    return list(rows.scalars())


async def member_ids(db: AsyncSession, row: ConversationRow) -> list[UUID]:
    """The other audience (spec D1): the tenants of the tenancy, or the landlords of the
    property, who can use messages in this workspace."""
    people: Select[tuple[UUID | None]] | Select[tuple[UUID]]
    if row.kind == "tenancy":
        people = select(TenancyTenant.user_id).where(
            TenancyTenant.tenancy_id == row.tenancy_id, TenancyTenant.user_id.is_not(None)
        )
    else:
        people = select(PropertyLandlord.user_id).where(
            PropertyLandlord.property_id == row.property_id
        )
    rows = await db.execute(
        select(User.id).where(
            User.id.in_(people),
            User.id.in_(_active_with("messages.use", row.agency_id)),
            User.erased_at.is_(None),
        )
    )
    return list(rows.scalars())


async def is_tenant_of(db: AsyncSession, tenancy_id: UUID, user_id: UUID) -> bool:
    found = (
        await db.execute(
            select(TenancyTenant.id).where(
                TenancyTenant.tenancy_id == tenancy_id, TenancyTenant.user_id == user_id
            )
        )
    ).first()
    return found is not None


async def tenancy_for_conversation(db: AsyncSession, tenancy_id: UUID) -> tuple[UUID, str] | None:
    """(property id, status) of a tenancy, locked for share."""
    r = (
        await db.execute(
            select(Tenancy.property_id, Tenancy.status)
            .where(Tenancy.id == tenancy_id)
            .with_for_update(read=True)
        )
    ).one_or_none()
    return (r[0], r[1]) if r else None


async def property_archived(db: AsyncSession, property_id: UUID) -> bool | None:
    r = (
        await db.execute(
            select(Property.archived_at.is_not(None))
            .where(Property.id == property_id)
            .with_for_update(read=True)
        )
    ).scalar_one_or_none()
    return None if r is None else bool(r)
````

New file `backend/app/messages/resolver.py`:

````python
from uuid import UUID

from sqlalchemy import Select, and_, or_, select

from app.auth.deps import Ctx
from app.messages.models import Conversation
from app.properties.models import PropertyLandlord
from app.tenancies.models import TenancyTenant


class ConversationResolver:
    """Agency-wide for `messages.manage` (the managing side, spec D1); otherwise tenancy
    conversations of tenancies the caller is on, and property conversations of properties the
    caller is a landlord of (spec 6.1). Checked on every request, so a removed tenant or
    landlord loses access at once (spec D4). Landlords never see tenancy conversations and
    tenants never see property conversations."""

    def visible_ids(self, ctx: Ctx) -> Select[tuple[UUID]] | None:
        if ctx.has("messages.manage"):
            return None
        as_tenant = select(TenancyTenant.tenancy_id).where(TenancyTenant.user_id == ctx.user_id)
        as_landlord = select(PropertyLandlord.property_id).where(
            PropertyLandlord.user_id == ctx.user_id
        )
        return select(Conversation.id).where(
            or_(
                and_(Conversation.kind == "tenancy", Conversation.tenancy_id.in_(as_tenant)),
                and_(Conversation.kind == "property", Conversation.property_id.in_(as_landlord)),
            )
        )

    async def can_see(self, ctx: Ctx, resource_id: UUID) -> bool:
        stmt = select(Conversation.id).where(Conversation.id == resource_id)
        ids = self.visible_ids(ctx)
        if ids is not None:
            stmt = stmt.where(Conversation.id.in_(ids))
        return (await ctx.db.execute(stmt)).first() is not None
````

New file `backend/app/messages/router.py`:

````python
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response

from app.auth.deps import Ctx, require
from app.core.pagination import DEFAULT_LIMIT, Page, clamp_limit
from app.core.ratelimit import rate_limit
from app.messages import service
from app.messages.schemas import (
    ConversationIn,
    ConversationListItem,
    ConversationOut,
    MessageIn,
    MessageOut,
)

router = APIRouter(prefix="/api/v1", tags=["messages"])
# Per-IP limit on top of the per-user message limit (spec D17).
SEND_LIMIT = [Depends(rate_limit("message-send", "rate_limit_auth_per_minute"))]


@router.get("/conversations", response_model=Page[ConversationListItem])
async def list_conversations(
    property_id: UUID | None = None,
    tenancy_id: UUID | None = None,
    unread: bool = False,
    limit: int = DEFAULT_LIMIT,
    cursor: str | None = None,
    ctx: Ctx = Depends(require("messages.use")),
) -> Page[ConversationListItem]:
    return await service.list_conversations(
        ctx,
        property_id=property_id,
        tenancy_id=tenancy_id,
        unread=unread,
        limit=clamp_limit(limit),
        cursor=cursor,
    )


@router.post(
    "/conversations", response_model=ConversationOut, status_code=201, dependencies=SEND_LIMIT
)
async def create_conversation(
    body: ConversationIn, request: Request, ctx: Ctx = Depends(require("messages.use"))
) -> ConversationOut:
    await service.check_rate(request, ctx.user_id)
    conversation_id, _ = await service.create_conversation(ctx, body)
    out = await service.get_conversation(ctx, conversation_id)
    await ctx.db.commit()
    await service.count_message(request, ctx.user_id)
    return out


@router.get("/conversations/{conversation_id}", response_model=ConversationOut)
async def get_conversation(
    conversation_id: UUID, ctx: Ctx = Depends(require("messages.use"))
) -> ConversationOut:
    """Opening a conversation does not mark it read: the client calls /read when the thread
    is shown (spec section 7)."""
    return await service.get_conversation(ctx, conversation_id)


@router.get("/conversations/{conversation_id}/messages", response_model=Page[MessageOut])
async def list_messages(
    conversation_id: UUID,
    before: str | None = None,
    limit: int = DEFAULT_LIMIT,
    ctx: Ctx = Depends(require("messages.use")),
) -> Page[MessageOut]:
    return await service.list_messages(
        ctx, conversation_id, before=before, limit=clamp_limit(limit)
    )


@router.post(
    "/conversations/{conversation_id}/messages",
    response_model=MessageOut,
    status_code=201,
    dependencies=SEND_LIMIT,
)
async def send_message(
    conversation_id: UUID,
    body: MessageIn,
    request: Request,
    ctx: Ctx = Depends(require("messages.use")),
) -> MessageOut:
    await service.check_rate(request, ctx.user_id)
    message_id = await service.send_message(ctx, conversation_id, body)
    out = await service.get_message_out(ctx, conversation_id, message_id)
    await ctx.db.commit()
    await service.count_message(request, ctx.user_id)
    return out


@router.post("/conversations/{conversation_id}/read", status_code=204)
async def mark_conversation_read(
    conversation_id: UUID, ctx: Ctx = Depends(require("messages.use"))
) -> Response:
    await service.mark_read(ctx, conversation_id)
    await ctx.db.commit()
    return Response(status_code=204)
````

New file `backend/app/messages/schemas.py`:

````python
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

ConversationKind = Literal["tenancy", "property"]
RoleLabel = Literal["Agent", "Owner", "Landlord", "Tenant"]
ScanStatus = Literal["pending", "clean", "infected", "failed"]


class ConversationIn(BaseModel):
    """Lengths are checked by the service so the messages match the spec word for word."""

    kind: ConversationKind
    tenancy_id: UUID | None = None
    property_id: UUID | None = None
    subject: str = Field(max_length=1000)
    body: str = Field(max_length=20000)


class MessageIn(BaseModel):
    body: str = Field(max_length=20000)


class AttachmentOut(BaseModel):
    id: UUID
    display_filename: str
    content_type: str
    size_bytes: int
    scan_status: ScanStatus


class SenderOut(BaseModel):
    name: str
    role_label: RoleLabel
    is_me: bool


class MessageOut(BaseModel):
    id: UUID
    sender: SenderOut
    body: str  # '' once blanked by retention
    blanked: bool
    attachments: list[AttachmentOut]
    created_at: datetime


class ConversationListItem(BaseModel):
    id: UUID
    kind: ConversationKind
    subject: str
    property_id: UUID
    tenancy_id: UUID | None
    address: str
    last_message_at: datetime
    last_sender_role: RoleLabel | None
    unread_count: int
    writable: bool


class ConversationOut(ConversationListItem):
    # Who can read it, e.g. "Tenants of this tenancy and the agency" (spec section 7).
    participants_summary: str
    can_send: bool
    # Why it is read-only, e.g. "This conversation is closed because the tenancy has ended".
    closed_reason: str | None
    created_at: datetime
````

New file `backend/app/messages/service.py`:

````python
"""Property and tenancy conversations (spec 7a, sections 6 and 7).

A conversation belongs to one tenancy (its tenants and the managing side) or one property (its
landlords and the managing side). Access follows current relationships on every request; a
conversation is read-only once its tenancy has ended or been cancelled, or its property is
archived. Messages are never edited or deleted. Audit rows hold ids and codes only.
"""

import time
from uuid import UUID

from fastapi import Request

from app.access.resources import require_resource, visible_ids
from app.access.service import audit
from app.auth.deps import Ctx
from app.core.display import display_name
from app.core.errors import Conflict, Forbidden, NotFound, RateLimited
from app.core.pagination import Page, decode_cursor, encode_cursor
from app.messages import repository as repo
from app.messages.models import MAX_BODY, MAX_SUBJECT, WRITABLE_TENANCY_STATUSES, Conversation
from app.messages.schemas import (
    AttachmentOut,
    ConversationIn,
    ConversationListItem,
    ConversationOut,
    MessageIn,
    MessageOut,
    RoleLabel,
    SenderOut,
)
from app.notifications import centre
from app.properties import repository as property_repo
from app.viewings.rules import invalid

KIND = "conversation"
RATE_WINDOW_SECONDS = 3600
SUBJECT_MESSAGE = "Enter a subject of up to 120 characters"
BODY_MESSAGE = "Enter a message of up to 5,000 characters"
CANNOT_START = "You cannot start this kind of conversation"
CLOSED_TENANCY = "This conversation is closed because the tenancy has ended"
CLOSED_PROPERTY = "This conversation is closed because the property is archived"


def closed_reason(kind: str, tenancy_status: str | None, archived: bool) -> str | None:
    """Why no one can write (spec D3), or None while the conversation is open."""
    if kind == "tenancy":
        return None if tenancy_status in WRITABLE_TENANCY_STATUSES else CLOSED_TENANCY
    return CLOSED_PROPERTY if archived else None


def _row_closed(row: repo.ConversationRow) -> str | None:
    if row.purged_at is not None:
        return CLOSED_TENANCY if row.kind == "tenancy" else CLOSED_PROPERTY
    return closed_reason(row.kind, row.tenancy_status, row.property_archived)


def managing_label(ctx: Ctx) -> RoleLabel:
    """ "Agent" in an agency, "Owner" in a self-managed workspace (spec section 8)."""
    return "Owner" if ctx.agency_kind == "self_managed" else "Agent"


def role_label(ctx: Ctx, kind: str, user_id: UUID, staff: set[UUID]) -> RoleLabel:
    """Writers are the managing side or the conversation's own audience, so anyone who is not
    (or was not) staff is a tenant in a tenancy conversation and a landlord in a property one."""
    if user_id in staff:
        return managing_label(ctx)
    return "Tenant" if kind == "tenancy" else "Landlord"


def participants_summary(ctx: Ctx, kind: str) -> str:
    side = "the owner" if ctx.agency_kind == "self_managed" else "the agency"
    if kind == "tenancy":
        return f"Tenants of this tenancy and {side}"
    return f"Landlords of this property and {side}"


async def _audit(ctx: Ctx, action: str, conversation_id: UUID, **metadata: object) -> None:
    """Ids and codes only: never subjects, bodies, file names or addresses (spec 10.1)."""
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action=action,
        outcome="allowed",
        target_type=KIND,
        target_id=str(conversation_id),
        metadata=dict(metadata) or None,
    )


def _item_fields(ctx: Ctx, row: repo.ConversationRow, staff: set[UUID]) -> dict[str, object]:
    return {
        "id": row.id,
        "kind": row.kind,
        "subject": row.subject,
        "property_id": row.property_id,
        "tenancy_id": row.tenancy_id,
        "address": row.address,
        "last_message_at": row.last_message_at,
        "last_sender_role": (
            role_label(ctx, row.kind, row.last_sender_id, staff) if row.last_sender_id else None
        ),
        "unread_count": row.unread_count,
        "writable": _row_closed(row) is None,
    }


async def visible_row(ctx: Ctx, conversation_id: UUID) -> repo.ConversationRow:
    await require_resource(ctx, KIND, conversation_id)
    row = await repo.get_conversation(ctx.db, conversation_id, ctx.user_id)
    if row is None:  # pragma: no cover - just checked by the resolver
        raise NotFound("conversation not found")
    return row


async def build_out(ctx: Ctx, row: repo.ConversationRow) -> ConversationOut:
    staff = await repo.staff_ids(
        ctx.db, ctx.agency_id, {row.last_sender_id} if row.last_sender_id else set()
    )
    closed = _row_closed(row)
    return ConversationOut(
        **_item_fields(ctx, row, staff),
        participants_summary=participants_summary(ctx, row.kind),
        can_send=closed is None,
        closed_reason=closed,
        created_at=row.created_at,
    )


async def get_conversation(ctx: Ctx, conversation_id: UUID) -> ConversationOut:
    return await build_out(ctx, await visible_row(ctx, conversation_id))


async def list_conversations(
    ctx: Ctx,
    *,
    property_id: UUID | None,
    tenancy_id: UUID | None,
    unread: bool,
    limit: int,
    cursor: str | None,
) -> Page[ConversationListItem]:
    """Most recent first (spec section 8)."""
    stmt = repo.conversation_query(ctx.user_id)
    ids = visible_ids(ctx, KIND)
    if ids is not None:
        stmt = stmt.where(Conversation.id.in_(ids))
    if property_id is not None:
        stmt = stmt.where(Conversation.property_id == property_id)
    if tenancy_id is not None:
        stmt = stmt.where(Conversation.tenancy_id == tenancy_id)
    if unread:
        stmt = stmt.where(repo.unread_count_expr(ctx.user_id) > 0)
    if cursor:
        at, id_ = decode_cursor(cursor)
        stmt = stmt.where(
            (Conversation.last_message_at < at)
            | ((Conversation.last_message_at == at) & (Conversation.id < UUID(id_)))
        )
    stmt = stmt.order_by(Conversation.last_message_at.desc(), Conversation.id.desc()).limit(
        limit + 1
    )
    rows = [repo.to_row(r) for r in await ctx.db.execute(stmt)]
    more = len(rows) > limit
    rows = rows[:limit]
    staff = await repo.staff_ids(
        ctx.db, ctx.agency_id, {r.last_sender_id for r in rows if r.last_sender_id}
    )
    items = [ConversationListItem(**_item_fields(ctx, r, staff)) for r in rows]
    next_cursor = encode_cursor(rows[-1].last_message_at, str(rows[-1].id)) if more else None
    return Page[ConversationListItem](items=items, next_cursor=next_cursor)


def _check_text(subject: str | None, body: str) -> tuple[str | None, str]:
    clean_subject = None
    if subject is not None:
        clean_subject = subject.strip()
        if not 1 <= len(clean_subject) <= MAX_SUBJECT:
            raise invalid("subject", SUBJECT_MESSAGE, subject)
    clean_body = body.strip()
    if not 1 <= len(clean_body) <= MAX_BODY:
        raise invalid("body", BODY_MESSAGE, None)
    return clean_subject, clean_body


async def _refuse_start(ctx: Ctx, body: ConversationIn) -> Forbidden:
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action="conversation.create",
        outcome="denied",
        target_type="tenancy" if body.kind == "tenancy" else "property",
        target_id=str(body.tenancy_id or body.property_id),
        metadata={"kind": body.kind},
    )
    await ctx.db.commit()
    return Forbidden(CANNOT_START)


async def _record_for_create(ctx: Ctx, body: ConversationIn) -> tuple[UUID, UUID | None]:
    """(property id, tenancy id) for a new conversation, after the access and closed rules of
    spec 6.2: 404 for a record the caller cannot see, 403 when they may not start this kind,
    409 when it is closed."""
    manage = ctx.has("messages.manage")
    if body.kind == "tenancy":
        if body.tenancy_id is None:
            raise invalid("tenancy_id", "Choose a tenancy", None)
        await require_resource(ctx, "tenancy", body.tenancy_id)
        if not manage and not await repo.is_tenant_of(ctx.db, body.tenancy_id, ctx.user_id):
            raise await _refuse_start(ctx, body)
        found = await repo.tenancy_for_conversation(ctx.db, body.tenancy_id)
        if found is None:  # pragma: no cover - just checked by the resolver
            raise NotFound("tenancy not found")
        property_id, status = found
        if closed_reason("tenancy", status, False):
            raise Conflict(CLOSED_TENANCY)
        return property_id, body.tenancy_id
    if body.property_id is None:
        raise invalid("property_id", "Choose a property", None)
    await require_resource(ctx, "property", body.property_id)
    if not manage and not await property_repo.is_landlord_of(ctx.db, body.property_id, ctx.user_id):
        raise await _refuse_start(ctx, body)
    if await repo.property_archived(ctx.db, body.property_id):
        raise Conflict(CLOSED_PROPERTY)
    return body.property_id, None


async def create_conversation(ctx: Ctx, body: ConversationIn) -> tuple[UUID, UUID]:
    """One transaction: the conversation, its first message, the sender's read state and the
    audit rows. Returns (conversation id, message id). The caller commits."""
    subject, text = _check_text(body.subject, body.body)
    property_id, tenancy_id = await _record_for_create(ctx, body)
    conversation_id = await repo.insert_conversation(
        ctx.db,
        {
            "agency_id": ctx.agency_id,
            "kind": body.kind,
            "property_id": property_id,
            "tenancy_id": tenancy_id,
            "subject": subject,
            "created_by": ctx.user_id,
        },
    )
    await _audit(
        ctx,
        "conversation.create",
        conversation_id,
        kind=body.kind,
        property_id=str(property_id),
        tenancy_id=str(tenancy_id) if tenancy_id else None,
    )
    message_id = await _add_message(ctx, conversation_id, text)
    return conversation_id, message_id


async def _add_message(ctx: Ctx, conversation_id: UUID, text: str) -> UUID:
    message_id = await repo.insert_message(
        ctx.db,
        agency_id=ctx.agency_id,
        conversation_id=conversation_id,
        sender=ctx.user_id,
        body=text,
    )
    await repo.mark_read(
        ctx.db, agency_id=ctx.agency_id, conversation_id=conversation_id, user_id=ctx.user_id
    )
    await _audit(
        ctx, "message.send", conversation_id, message_id=str(message_id), attachment_count=0
    )
    return message_id


def _rate_key(user_id: UUID) -> str:
    return f"rl:message-user:{user_id}:{int(time.time() // RATE_WINDOW_SECONDS)}"


async def check_rate(request: Request, user_id: UUID) -> None:
    """Refuse once the user has sent `message_rate_per_hour` messages this hour (spec D17)."""
    limit: int = request.app.state.settings.message_rate_per_hour
    used = await request.app.state.redis.get(_rate_key(user_id))
    if used is not None and int(used) >= limit:
        raise RateLimited(headers={"Retry-After": str(RATE_WINDOW_SECONDS)})


async def count_message(request: Request, user_id: UUID) -> None:
    """Count one sent message (after the commit: refusals do not use quota)."""
    key = _rate_key(user_id)
    async with request.app.state.redis.pipeline(transaction=True) as pipe:
        pipe.incr(key)
        pipe.expire(key, RATE_WINDOW_SECONDS)
        await pipe.execute()


async def send_message(ctx: Ctx, conversation_id: UUID, body: MessageIn) -> UUID:
    """A new message in an open conversation; the tenancy status and the archive state are
    re-read under a share lock. Returns the message id. The caller commits."""
    _, text = _check_text(None, body.body)
    row = await visible_row(ctx, conversation_id)
    status, archived = await repo.lock_status(ctx.db, row)
    closed = (
        _row_closed(row) if row.purged_at is not None else closed_reason(row.kind, status, archived)
    )
    if closed:
        raise Conflict(closed)
    return await _add_message(ctx, conversation_id, text)


async def mark_read(ctx: Ctx, conversation_id: UUID) -> None:
    """Read up to now; the caller's message notifications for it are read too (spec 7)."""
    await visible_row(ctx, conversation_id)
    await repo.mark_read(
        ctx.db, agency_id=ctx.agency_id, conversation_id=conversation_id, user_id=ctx.user_id
    )
    await centre.mark_target_read(ctx, "message.received", conversation_id)


async def message_outs(
    ctx: Ctx, row: repo.ConversationRow, messages: list[repo.MessageRow]
) -> list[MessageOut]:
    staff = await repo.staff_ids(ctx.db, ctx.agency_id, {m.sender_user_id for m in messages})
    attachments: dict[UUID, list[AttachmentOut]] = {}
    return [
        MessageOut(
            id=m.id,
            sender=SenderOut(
                name=display_name(m.sender_name, erased=m.sender_erased),
                role_label=role_label(ctx, row.kind, m.sender_user_id, staff),
                is_me=m.sender_user_id == ctx.user_id,
            ),
            body="" if m.blanked_at else m.body,
            blanked=m.blanked_at is not None,
            attachments=attachments.get(m.id, []),
            created_at=m.created_at,
        )
        for m in messages
    ]


async def list_messages(
    ctx: Ctx, conversation_id: UUID, *, before: str | None, limit: int
) -> Page[MessageOut]:
    """Newest first; `before` is the previous page's `next_cursor` ("Load earlier messages")."""
    row = await visible_row(ctx, conversation_id)
    position = None
    if before:
        at, id_ = decode_cursor(before)
        position = (at, UUID(id_))
    rows = await repo.list_messages(ctx.db, conversation_id, before=position, limit=limit)
    more = len(rows) > limit
    rows = rows[:limit]
    items = await message_outs(ctx, row, rows)
    next_cursor = encode_cursor(rows[-1].created_at, str(rows[-1].id)) if more else None
    return Page[MessageOut](items=items, next_cursor=next_cursor)


async def get_message_out(ctx: Ctx, conversation_id: UUID, message_id: UUID) -> MessageOut:
    row = await visible_row(ctx, conversation_id)
    message = await repo.get_message(ctx.db, conversation_id, message_id)
    if message is None:
        raise NotFound("message not found")
    return (await message_outs(ctx, row, [message]))[0]
````

- [ ] **Step 4: Run the tests and the gate**

```bash
cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest -q --deselect tests/integration/test_deps.py::test_rotated_token_is_saved_even_if_the_request_is_cancelled
```

Expected: the full backend suite passes. The committed client types lag the API until B-6 regenerates them.

- [ ] **Step 5: Commit**

```bash
git add backend/app/main.py backend/app/messages/repository.py backend/app/messages/resolver.py backend/app/messages/router.py backend/app/messages/schemas.py backend/app/messages/service.py backend/tests/integration/test_conversations_api.py backend/tests/isolation/test_isolation_matrix.py
git commit -m "feat(messages): conversations API with access rules, closed states, rate limit and the isolation matrix" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```


### Task B-4: Attachments: presigned upload, sniffing, scanning, linking on send and downloads

Three routes (spec section 7, D6): presign (writable conversation, size checked, upload bound in Redis to the caller and conversation), confirm (reads the upload, sniffs PDF, JPEG or PNG from the bytes, writes those same bytes with `DocumentStore.put` to `messages/<agency>/<conversation>/<attachment>` (never a copy of the incoming object, which a reused presigned POST could have replaced) and records size, hash and scan state; the row is created here, plan-writer note 5), and download (a 5-minute link for clean files only; pending 409, infected, failed or purged 410; audited). Sending links up to five of the caller's own confirmed, unsent files of the same conversation; threads read pending scan results again when the document store is set up. The scan-result helper of sub-project 4 is reused. The three routes join the isolation matrix.

**Files:**

- Create: `backend/app/messages/attachments.py`
- Modify: `backend/app/messages/router.py`
- Modify: `backend/app/messages/schemas.py`
- Modify: `backend/app/messages/service.py`
- Create: `backend/tests/integration/test_message_attachments_api.py`
- Modify: `backend/tests/isolation/test_isolation_matrix.py`

**Interfaces:**

- `app.messages.attachments`: `AttachmentRow`, `incoming_key(agency_id, conversation_id, attachment_id)`, `stored_key(...)`, `to_out(row)`, `for_messages(db, message_ids)`, `refresh(db, store, scanner, rows)`, `presign(ctx, request, store, conversation_id, body)`, `confirm(ctx, request, store, scanner, conversation_id, attachment_id)`, `link(ctx, conversation_id, message_id, attachment_ids) -> int`, `download(ctx, store, scanner, conversation_id, attachment_id)`.
- `app.messages.service`: `writable_row(ctx, id)`, `presign_attachment`, `confirm_attachment`, `download_attachment`; `list_messages(..., files=None)` and `message_outs(..., files=None)` take `(store, scanner)`.
- `app.messages.schemas`: `MessageIn.attachment_ids`, `AttachmentPresignIn(filename, size_bytes)`, `AttachmentPresignOut(attachment_id, upload, max_bytes)`, `AttachmentDownloadOut(url, expires_in)`.

- [ ] **Step 1: Write the tests**

New file `backend/tests/integration/test_message_attachments_api.py`:

````python
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient, Response
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.scanning import EICAR, GuardDutyTagScanner
from app.messages.attachments import incoming_key, stored_key
from tests.factories import audit_rows, create_attachment, create_conversation
from tests.fakes import FakeDocumentStore, FakeIdentityProvider
from tests.integration.test_conversations_api import _exec, _world
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
PDF = b"%PDF-1.7\n% a boiler invoice\n"
PNG = b"\x89PNG\r\n\x1a\n a photo of the leak"
DOCX = b"PK\x03\x04 not allowed here"


async def _upload(
    client: AsyncClient,
    documents: FakeDocumentStore,
    w: dict[str, Any],
    conversation: UUID,
    headers: dict[str, str],
    data: bytes = PDF,
    filename: str = "../Invoice #12.pdf",
    declared: int | None = None,
) -> Response:
    r = await client.post(
        f"/api/v1/conversations/{conversation}/attachments/presign",
        headers=headers,
        json={"filename": filename, "size_bytes": declared or len(data)},
    )
    assert r.status_code == 200, r.text
    attachment = UUID(r.json()["attachment_id"])
    documents.objects[incoming_key(w["agency"], conversation, attachment)] = data
    return await client.post(
        f"/api/v1/conversations/{conversation}/attachments/{attachment}/confirm", headers=headers
    )


async def _send(
    client: AsyncClient, conversation: UUID, headers: dict[str, str], ids: list[str]
) -> Response:
    return await client.post(
        f"/api/v1/conversations/{conversation}/messages",
        headers=headers,
        json={"body": "See attached", "attachment_ids": ids},
    )


def _download_url(conversation: UUID, attachment: str) -> str:
    return f"/api/v1/conversations/{conversation}/attachments/{attachment}/download"


async def test_upload_send_and_download_an_attachment(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    conversation = await create_conversation(
        migrator_engine, w["agency"], w["property"], w["tenant"], tenancy_id=w["tenancy"]
    )
    r = await _upload(client, documents, w, conversation, w["tenant_h"])
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["display_filename"] == "Invoice _12.pdf"
    assert out["content_type"] == "application/pdf" and out["size_bytes"] == len(PDF)
    assert out["scan_status"] == "clean"
    key = stored_key(w["agency"], conversation, UUID(out["id"]))
    assert documents.objects[key] == PDF
    assert documents.posts[-1][0] == incoming_key(w["agency"], conversation, UUID(out["id"]))
    assert documents.posts[-1][1] == 10_485_760
    # Unsent files exist only for their uploader.
    r = await client.get(_download_url(conversation, out["id"]), headers=w["staff"])
    assert r.status_code == 404

    sent = await _send(client, conversation, w["tenant_h"], [out["id"]])
    assert sent.status_code == 201, sent.text
    assert [a["id"] for a in sent.json()["attachments"]] == [out["id"]]
    page = await client.get(f"/api/v1/conversations/{conversation}/messages", headers=w["staff"])
    assert page.json()["items"][0]["attachments"] == [out]
    r = await client.get(_download_url(conversation, out["id"]), headers=w["staff"])
    assert r.status_code == 200, r.text
    assert r.json() == {"url": f"https://documents.test/get/{key}?expires=300", "expires_in": 300}
    assert documents.gets[-1] == (key, "Invoice _12.pdf", "application/pdf", 300)
    # Others cannot reach it, even with the ids.
    r = await client.get(_download_url(conversation, out["id"]), headers=w["landlord_h"])
    assert r.status_code == 404 and r.json()["detail"] == "conversation not found"
    audits = await audit_rows(migrator_engine, w["agency"])
    mine = [(a["action"], a["metadata"]) for a in audits if a["target_id"] == str(conversation)]
    assert mine == [
        (
            "message.attachment_upload",
            {"attachment_id": out["id"], "content_type": "application/pdf"},
        ),
        ("message.send", {"message_id": sent.json()["id"], "attachment_count": 1}),
        ("message.attachment_download", {"attachment_id": out["id"]}),
    ]
    assert "Invoice" not in str(audits)


async def test_the_stored_attachment_is_the_file_that_was_checked(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A second POST to the incoming key while the confirm runs must not change what is
    stored: the bytes read, sniffed and hashed are the bytes written."""
    w = await _world(issuer, idp, migrator_engine)
    conversation = await create_conversation(
        migrator_engine, w["agency"], w["property"], w["tenant"], tenancy_id=w["tenancy"]
    )
    read = documents.get

    async def get_then_replace(key: str, *, max_bytes: int) -> bytes:
        data = await read(key, max_bytes=max_bytes)
        if key.startswith("incoming/"):
            documents.objects[key] = b"MZ\x90\x00 a different file"
        return data

    monkeypatch.setattr(documents, "get", get_then_replace)
    r = await _upload(client, documents, w, conversation, w["tenant_h"])
    assert r.status_code == 200, r.text
    key = stored_key(w["agency"], conversation, UUID(r.json()["id"]))
    assert documents.objects[key] == PDF
    assert documents.put_types[key] == "application/pdf"


async def test_confirm_checks_the_real_format_the_size_and_the_uploader(
    app: FastAPI,
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    conversation = await create_conversation(
        migrator_engine, w["agency"], w["property"], w["tenant"], tenancy_id=w["tenancy"]
    )
    r = await _upload(client, documents, w, conversation, w["tenant_h"], DOCX, "letter.pdf")
    assert r.status_code == 422
    assert r.json()["errors"][0]["msg"] == "Attach a PDF, JPEG or PNG file"
    r = await _upload(client, documents, w, conversation, w["tenant_h"], PNG, "leak.pdf")
    assert r.json()["content_type"] == "image/png" and r.json()["display_filename"] == "leak.png"
    r = await client.post(
        f"/api/v1/conversations/{conversation}/attachments/presign",
        headers=w["tenant_h"],
        json={"filename": "big.pdf", "size_bytes": 10_485_761},
    )
    assert r.status_code == 422
    assert r.json()["errors"][0]["msg"] == "Each file must be 10 MB or smaller"
    app.state.settings.message_attachment_max_bytes = 10
    # The upload is larger than the size declared at presign.
    r = await _upload(
        client, documents, w, conversation, w["tenant_h"], PDF[:5] + b"x" * 20, declared=5
    )
    assert r.status_code == 422
    assert r.json()["errors"][0]["msg"] == "Each file must be 10 MB or smaller"
    app.state.settings.message_attachment_max_bytes = 10_485_760
    # Bound to its uploader and conversation; a confirm without an upload is refused.
    r = await client.post(
        f"/api/v1/conversations/{conversation}/attachments/presign",
        headers=w["tenant_h"],
        json={"filename": "a.pdf", "size_bytes": 10},
    )
    attachment = r.json()["attachment_id"]
    confirm = f"/api/v1/conversations/{conversation}/attachments/{attachment}/confirm"
    missing = "We could not find the uploaded file. Upload it again."
    for h in (w["staff"], w["tenant_h"]):  # someone else's upload; no upload yet
        r = await client.post(confirm, headers=h)
        assert r.status_code == 422 and r.json()["errors"][0]["msg"] == missing
    documents.objects[incoming_key(w["agency"], conversation, UUID(attachment))] = PDF
    assert (await client.post(confirm, headers=w["staff"])).status_code == 422
    assert (await client.post(confirm, headers=w["tenant_h"])).status_code == 200
    r = await client.post(confirm, headers=w["tenant_h"])  # already confirmed
    assert r.status_code == 422 and r.json()["errors"][0]["msg"] == missing


async def test_infected_and_pending_files_are_never_served(
    app: FastAPI,
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    conversation = await create_conversation(
        migrator_engine, w["agency"], w["property"], w["tenant"], tenancy_id=w["tenancy"]
    )
    infected = (
        await _upload(client, documents, w, conversation, w["tenant_h"], PDF + EICAR)
    ).json()
    assert infected["scan_status"] == "infected"
    r = await _send(client, conversation, w["tenant_h"], [infected["id"]])
    assert r.status_code == 422
    assert r.json()["errors"][0]["msg"] == "One of the attached files cannot be used"
    r = await client.get(_download_url(conversation, infected["id"]), headers=w["tenant_h"])
    assert r.status_code == 410 and r.json()["detail"] == "This file could not be accepted"

    app.state.scanner = GuardDutyTagScanner()
    pending = (await _upload(client, documents, w, conversation, w["tenant_h"])).json()
    assert pending["scan_status"] == "pending"
    sent = await _send(client, conversation, w["tenant_h"], [pending["id"]])
    assert sent.status_code == 201, sent.text
    r = await client.get(_download_url(conversation, pending["id"]), headers=w["staff"])
    assert r.status_code == 409
    assert r.json()["detail"] == "This file is still being checked. Try again in a minute."
    key = stored_key(w["agency"], conversation, UUID(pending["id"]))
    documents.object_tags[key] = {"GuardDutyMalwareScanStatus": "NO_THREATS_FOUND"}
    page = await client.get(f"/api/v1/conversations/{conversation}/messages", headers=w["staff"])
    assert page.json()["items"][0]["attachments"][0]["scan_status"] == "clean"
    r = await client.get(_download_url(conversation, pending["id"]), headers=w["staff"])
    assert r.status_code == 200


async def test_only_own_unsent_files_of_this_conversation_can_be_attached(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    conversation = await create_conversation(
        migrator_engine, w["agency"], w["property"], w["tenant"], tenancy_id=w["tenancy"]
    )
    other = await create_conversation(migrator_engine, w["agency"], w["property"], w["staff_user"])
    staff_file = await create_attachment(
        migrator_engine, w["agency"], conversation, w["staff_user"]
    )
    elsewhere = await create_attachment(migrator_engine, w["agency"], other, w["tenant"])
    failed = await create_attachment(
        migrator_engine, w["agency"], conversation, w["tenant"], scan_status="failed"
    )
    for ids in ([str(staff_file)], [str(elsewhere)], [str(failed)], [str(UUID(int=1))]):
        r = await _send(client, conversation, w["tenant_h"], ids)
        assert r.status_code == 422, ids
        assert r.json()["errors"][0]["msg"] == "One of the attached files cannot be used"
    six = [
        str(await create_attachment(migrator_engine, w["agency"], conversation, w["tenant"]))
        for _ in range(6)
    ]
    r = await _send(client, conversation, w["tenant_h"], six)
    assert r.status_code == 422
    assert r.json()["errors"][0]["msg"] == "You can attach up to 5 files to a message"
    r = await _send(client, conversation, w["tenant_h"], six[:5] + six[:1])  # duplicates once
    assert r.status_code == 201 and len(r.json()["attachments"]) == 5
    # Already sent.
    r = await _send(client, conversation, w["tenant_h"], six[:1])
    assert r.status_code == 422
    async with migrator_engine.connect() as conn:
        count = (
            await conn.execute(
                text("SELECT count(*) FROM messages WHERE conversation_id = :c"),
                {"c": conversation},
            )
        ).scalar_one()
    assert count == 1  # refused sends left nothing behind


async def test_closed_conversations_take_no_uploads_but_keep_downloads(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    conversation = await create_conversation(
        migrator_engine, w["agency"], w["property"], w["staff_user"]
    )
    out = (await _upload(client, documents, w, conversation, w["staff"])).json()
    assert (await _send(client, conversation, w["staff"], [out["id"]])).status_code == 201
    await _exec(
        migrator_engine,
        w["agency"],
        "UPDATE properties SET archived_at = now() WHERE id = :p",
        p=w["property"],
    )
    r = await client.post(
        f"/api/v1/conversations/{conversation}/attachments/presign",
        headers=w["staff"],
        json={"filename": "a.pdf", "size_bytes": 10},
    )
    assert r.status_code == 409
    assert r.json()["detail"] == "This conversation is closed because the property is archived"
    r = await client.get(_download_url(conversation, out["id"]), headers=w["landlord_h"])
    assert r.status_code == 200
    await _exec(
        migrator_engine,
        w["agency"],
        "UPDATE message_attachments SET purged_at = now(), display_filename = '' WHERE id = :i",
        i=UUID(out["id"]),
    )
    r = await client.get(_download_url(conversation, out["id"]), headers=w["staff"])
    assert r.status_code == 410
    assert r.json()["detail"] == "This file was removed under the retention policy"


async def test_attachments_need_document_storage(
    app: FastAPI,
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    conversation = await create_conversation(
        migrator_engine, w["agency"], w["property"], w["staff_user"]
    )
    app.state.settings.documents_bucket = ""
    r = await client.post(
        f"/api/v1/conversations/{conversation}/attachments/presign",
        headers=w["staff"],
        json={"filename": "a.pdf", "size_bytes": 10},
    )
    assert r.status_code == 503
    # Threads still load without the store.
    r = await client.get(f"/api/v1/conversations/{conversation}/messages", headers=w["staff"])
    assert r.status_code == 200
````

Diff for `backend/tests/isolation/test_isolation_matrix.py`:

````diff
diff --git a/backend/tests/isolation/test_isolation_matrix.py b/backend/tests/isolation/test_isolation_matrix.py
index b63ac54..5fc36cc 100644
--- a/backend/tests/isolation/test_isolation_matrix.py
+++ b/backend/tests/isolation/test_isolation_matrix.py
@@ -16,6 +16,7 @@ from tests.factories import (
     create_agency,
     create_application,
     create_application_check,
+    create_attachment,
     create_conversation,
     create_landlord_link,
     create_listing,
@@ -347,7 +348,7 @@ async def _lettings_world(
     published listing with a photo, an application whose lead is an applicant member, that
     applicant's viewing request for the listing, the draft's agreement under review (its
     unsigned file and the tenant's received signed copy), and the tenant's tenancy conversation
-    with one message.
+    with one message and its attachment.
     In a self-managed workspace the authority is `landlord` and the owner is a co-landlord
     (as on every property they create)."""
     agency = agency or await create_agency(engine)
@@ -382,6 +383,7 @@ async def _lettings_world(
     agreement = await set_agreement_state(engine, agency, tenancy, "under_agency_review")
     conversation = await create_conversation(engine, agency, prop, tenant, tenancy_id=tenancy)
     message = await create_message(engine, agency, conversation, tenant)
+    attachment = await create_attachment(engine, agency, conversation, tenant, message_id=message)
     return {
         "agency": agency,
         "property": prop,
@@ -399,6 +401,7 @@ async def _lettings_world(
         "signer": agreement["signers"][0],
         "conversation": conversation,
         "message": message,
+        "attachment": attachment,
     }
 
 
@@ -555,6 +558,24 @@ RECORD_ENDPOINTS: list[tuple[str, str, Any, str]] = [
     ("GET", "/api/v1/conversations/{conversation}/messages", None, "messages.use"),
     ("POST", "/api/v1/conversations/{conversation}/messages", {"body": "Hi"}, "messages.use"),
     ("POST", "/api/v1/conversations/{conversation}/read", None, "messages.use"),
+    (
+        "POST",
+        "/api/v1/conversations/{conversation}/attachments/presign",
+        {"filename": "a.pdf", "size_bytes": 10},
+        "messages.use",
+    ),
+    (
+        "POST",
+        "/api/v1/conversations/{conversation}/attachments/{attachment}/confirm",
+        None,
+        "messages.use",
+    ),
+    (
+        "GET",
+        "/api/v1/conversations/{conversation}/attachments/{attachment}/download",
+        None,
+        "messages.use",
+    ),
 ]
 
 # Record routes answered only for a landlord of the property (agency roles get 404 too).
@@ -883,6 +904,11 @@ SNAPSHOT_SQL: list[tuple[str, str]] = [
     ("SELECT count(*) FROM messages WHERE conversation_id = :id", "conversation"),
     ("SELECT count(*) FROM conversation_reads WHERE conversation_id = :id", "conversation"),
     ("SELECT count(*) FROM conversations WHERE property_id = :id", "property"),
+    (
+        "SELECT message_id, scan_status, display_filename FROM message_attachments "
+        "WHERE id = :id",
+        "attachment",
+    ),
 ]
 
 
@@ -1498,6 +1524,7 @@ async def test_conversations_keep_tenants_and_landlords_to_their_own(
                 ("GET", "/messages", None),
                 ("POST", "/messages", {"body": "Hi"}),
                 ("POST", "/read", None),
+                ("GET", f"/attachments/{world_a['attachment']}/download", None),
             ]:
                 r = await client.request(
                     method, f"/api/v1/conversations/{other}{suffix}", headers=h, json=body
````

- [ ] **Step 2: Run them and see them fail**

```bash
cd backend && uv run pytest tests/integration/test_message_attachments_api.py tests/isolation/test_isolation_matrix.py -q
```

Expected: `test_message_attachments_api.py` fails at import of `app.messages.attachments`.

- [ ] **Step 3: Implement**

New file `backend/app/messages/attachments.py`:

````python
"""Message attachments (spec 7a, D6 and section 7): a presigned upload into `incoming/`, a
confirm call that sniffs, hashes and stores the file under `messages/` (the prefix the malware
scan protects), linking on send, and 5-minute downloads of clean files only."""

import dataclasses
import hashlib
import json
import uuid
from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import Request
from sqlalchemy import insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.agreements.files import JPEG, PDF, PNG, display_filename, sniff
from app.agreements.uploads import _scan_result as scan_result
from app.auth.deps import Ctx
from app.core.documents import DocumentStore
from app.core.errors import Conflict, NotFound, ProblemError
from app.core.media import MediaNotFound, MediaTooLarge
from app.core.scanning import Scanner
from app.listings.schemas import PresignedPostOut
from app.messages.models import MAX_ATTACHMENTS, MessageAttachment
from app.messages.schemas import (
    AttachmentDownloadOut,
    AttachmentOut,
    AttachmentPresignIn,
    AttachmentPresignOut,
)
from app.viewings.rules import invalid

TYPES = (PDF, JPEG, PNG)
MAX_DISPLAY_NAME = 200
UPLOAD_TTL_SECONDS = 3600
DOWNLOAD_SECONDS = 300
TOO_MANY = "You can attach up to 5 files to a message"
NOT_USABLE = "One of the attached files cannot be used"
WRONG_TYPE = "Attach a PDF, JPEG or PNG file"
TOO_LARGE = "Each file must be 10 MB or smaller"
NOT_FOUND_UPLOAD = "We could not find the uploaded file. Upload it again."
NOT_ACCEPTED = "This file could not be accepted"
STILL_CHECKING = "This file is still being checked. Try again in a minute."
REMOVED = "This file was removed under the retention policy"


class FileGone(ProblemError):
    """An attachment that will never be served: infected, failed or purged (spec section 7: 410)."""

    status, type_, title = 410, "gone", "This file is not available"


@dataclasses.dataclass(frozen=True)
class AttachmentRow:
    id: UUID
    conversation_id: UUID
    message_id: UUID | None
    uploaded_by: UUID
    object_key: str
    display_filename: str
    content_type: str
    size_bytes: int
    scan_status: str
    purged_at: datetime | None


_COLUMNS = (
    MessageAttachment.id,
    MessageAttachment.conversation_id,
    MessageAttachment.message_id,
    MessageAttachment.uploaded_by,
    MessageAttachment.object_key,
    MessageAttachment.display_filename,
    MessageAttachment.content_type,
    MessageAttachment.size_bytes,
    MessageAttachment.scan_status,
    MessageAttachment.purged_at,
)


def incoming_key(agency_id: UUID, conversation_id: UUID, attachment_id: UUID) -> str:
    """Where the browser uploads; expired by the bucket's `incoming/` lifecycle rule."""
    return f"incoming/{agency_id}/{conversation_id}/{attachment_id}"


def stored_key(agency_id: UUID, conversation_id: UUID, attachment_id: UUID) -> str:
    """Server ids only (spec 5.3); the prefix the malware scan protects."""
    return f"messages/{agency_id}/{conversation_id}/{attachment_id}"


def _binding_key(attachment_id: UUID) -> str:
    return f"message-upload:{attachment_id}"


def to_out(a: AttachmentRow) -> AttachmentOut:
    return AttachmentOut(
        id=a.id,
        display_filename=a.display_filename,
        content_type=a.content_type,
        size_bytes=a.size_bytes,
        scan_status=a.scan_status,
    )


async def for_messages(
    db: AsyncSession, message_ids: list[UUID]
) -> dict[UUID, list[AttachmentRow]]:
    """Attachments of the given messages, oldest first, grouped by message."""
    grouped: dict[UUID, list[AttachmentRow]] = {}
    if not message_ids:
        return grouped
    rows = await db.execute(
        select(*_COLUMNS)
        .where(MessageAttachment.message_id.in_(message_ids))
        .order_by(MessageAttachment.created_at, MessageAttachment.id)
    )
    for r in rows:
        a = AttachmentRow(*r)
        if a.message_id is not None:
            grouped.setdefault(a.message_id, []).append(a)
    return grouped


async def refresh(
    db: AsyncSession, store: DocumentStore, scanner: Scanner, rows: list[AttachmentRow]
) -> list[AttachmentRow]:
    """Read the scan result of pending files once more; the result is recorded once."""
    out = []
    for a in rows:
        if a.scan_status == "pending" and a.purged_at is None:
            result = await scan_result(scanner, store, a.object_key)
            if result != "pending":
                await db.execute(
                    update(MessageAttachment)
                    .where(MessageAttachment.id == a.id, MessageAttachment.scan_status == "pending")
                    .values(scan_status=result)
                )
                a = dataclasses.replace(a, scan_status=result)
        out.append(a)
    return out


async def presign(
    ctx: Ctx,
    request: Request,
    store: DocumentStore,
    conversation_id: UUID,
    body: AttachmentPresignIn,
) -> AttachmentPresignOut:
    """The caller must be able to write to the conversation (checked by the caller). The upload
    is bound to this caller and conversation for the confirm call."""
    max_bytes: int = request.app.state.settings.message_attachment_max_bytes
    if body.size_bytes > max_bytes:
        raise invalid("size_bytes", TOO_LARGE, body.size_bytes)
    attachment_id = uuid.uuid4()
    post = store.presign_post(
        incoming_key(ctx.agency_id, conversation_id, attachment_id), max_bytes=max_bytes
    )
    await request.app.state.redis.set(
        _binding_key(attachment_id),
        json.dumps(
            {
                "conversation_id": str(conversation_id),
                "user_id": str(ctx.user_id),
                "filename": body.filename,
            }
        ),
        ex=UPLOAD_TTL_SECONDS,
    )
    return AttachmentPresignOut(
        attachment_id=attachment_id,
        upload=PresignedPostOut(url=post.url, fields=post.fields),
        max_bytes=max_bytes,
    )


async def confirm(
    ctx: Ctx,
    request: Request,
    store: DocumentStore,
    scanner: Scanner,
    conversation_id: UUID,
    attachment_id: UUID,
) -> AttachmentRow:
    """Read the upload, check its real format and size, store it under a server key and record
    it with its hash and scan state. Only the uploader can confirm. The caller commits."""
    raw = await request.app.state.redis.get(_binding_key(attachment_id))
    bound: dict[str, Any] | None = json.loads(raw) if raw is not None else None
    if (
        bound is None
        or bound["conversation_id"] != str(conversation_id)
        or bound["user_id"] != str(ctx.user_id)
    ):
        # Unknown, expired, already confirmed, or asked for by someone else.
        raise invalid("attachment_id", NOT_FOUND_UPLOAD, None)
    max_bytes: int = request.app.state.settings.message_attachment_max_bytes
    source = incoming_key(ctx.agency_id, conversation_id, attachment_id)
    try:
        data = await store.get(source, max_bytes=max_bytes)
    except MediaTooLarge as exc:
        raise invalid("attachment_id", TOO_LARGE, None) from exc
    except MediaNotFound as exc:
        raise invalid("attachment_id", NOT_FOUND_UPLOAD, None) from exc
    content_type = sniff(data)
    if content_type not in TYPES:
        raise invalid("attachment_id", WRONG_TYPE, None)
    key = stored_key(ctx.agency_id, conversation_id, attachment_id)
    # Write the bytes that were read, sniffed and hashed: the incoming object may have been
    # replaced since (the presigned POST can be reused until it expires).
    await store.put(key, data, content_type=content_type)
    name = display_filename(bound["filename"], content_type)[:MAX_DISPLAY_NAME]
    await ctx.db.execute(
        insert(MessageAttachment).values(
            id=attachment_id,
            agency_id=ctx.agency_id,
            conversation_id=conversation_id,
            uploaded_by=ctx.user_id,
            object_key=key,
            display_filename=name,
            content_type=content_type,
            size_bytes=len(data),
            sha256=hashlib.sha256(data).hexdigest(),
        )
    )
    # Consume the binding atomically: of two simultaneous confirms only one gets it.
    if await request.app.state.redis.getdel(_binding_key(attachment_id)) is None:
        raise invalid("attachment_id", NOT_FOUND_UPLOAD, None)
    row = AttachmentRow(
        attachment_id,
        conversation_id,
        None,
        ctx.user_id,
        key,
        name,
        content_type,
        len(data),
        "pending",
        None,
    )
    return (await refresh(ctx.db, store, scanner, [row]))[0]


async def link(
    ctx: Ctx, conversation_id: UUID, message_id: UUID, attachment_ids: list[UUID]
) -> int:
    """Attach confirmed files to a new message (spec section 7): each must be the caller's own,
    in this conversation, not yet sent, not purged, and `clean` or `pending`."""
    ids = list(dict.fromkeys(attachment_ids))
    if len(ids) > MAX_ATTACHMENTS:
        raise invalid("attachment_ids", TOO_MANY, None)
    if not ids:
        return 0
    rows = [
        AttachmentRow(*r)
        for r in await ctx.db.execute(
            select(*_COLUMNS).where(MessageAttachment.id.in_(ids)).with_for_update()
        )
    ]
    usable = [
        a
        for a in rows
        if a.uploaded_by == ctx.user_id
        and a.conversation_id == conversation_id
        and a.message_id is None
        and a.purged_at is None
        and a.scan_status in ("pending", "clean")
    ]
    if len(usable) != len(ids):
        raise invalid("attachment_ids", NOT_USABLE, None)
    await ctx.db.execute(
        update(MessageAttachment).where(MessageAttachment.id.in_(ids)).values(message_id=message_id)
    )
    return len(ids)


async def download(
    ctx: Ctx, store: DocumentStore, scanner: Scanner, conversation_id: UUID, attachment_id: UUID
) -> AttachmentDownloadOut:
    """A 5-minute link after the permission check (the caller checked the conversation). Only
    sent files and the caller's own unsent ones exist for them; pending ones are 409, infected,
    failed and purged ones 410."""
    r = (
        await ctx.db.execute(
            select(*_COLUMNS).where(
                MessageAttachment.id == attachment_id,
                MessageAttachment.conversation_id == conversation_id,
            )
        )
    ).one_or_none()
    if r is None:
        raise NotFound("attachment not found")
    a = AttachmentRow(*r)
    if a.message_id is None and a.uploaded_by != ctx.user_id:
        raise NotFound("attachment not found")
    if a.purged_at is not None:
        raise FileGone(REMOVED)
    a = (await refresh(ctx.db, store, scanner, [a]))[0]
    if a.scan_status == "pending":
        raise Conflict(STILL_CHECKING)
    if a.scan_status != "clean":
        raise FileGone(NOT_ACCEPTED)
    url = store.presign_get(
        a.object_key,
        filename=a.display_filename,
        content_type=a.content_type,
        expires=DOWNLOAD_SECONDS,
    )
    return AttachmentDownloadOut(url=url, expires_in=DOWNLOAD_SECONDS)
````

Diff for `backend/app/messages/router.py`:

````diff
diff --git a/backend/app/messages/router.py b/backend/app/messages/router.py
index 0379748..1132001 100644
--- a/backend/app/messages/router.py
+++ b/backend/app/messages/router.py
@@ -3,10 +3,15 @@ from uuid import UUID
 from fastapi import APIRouter, Depends, Request, Response
 
 from app.auth.deps import Ctx, require
+from app.core.documents import DocumentStore, get_documents
 from app.core.pagination import DEFAULT_LIMIT, Page, clamp_limit
 from app.core.ratelimit import rate_limit
 from app.messages import service
 from app.messages.schemas import (
+    AttachmentDownloadOut,
+    AttachmentOut,
+    AttachmentPresignIn,
+    AttachmentPresignOut,
     ConversationIn,
     ConversationListItem,
     ConversationOut,
@@ -64,13 +69,20 @@ async def get_conversation(
 @router.get("/conversations/{conversation_id}/messages", response_model=Page[MessageOut])
 async def list_messages(
     conversation_id: UUID,
+    request: Request,
     before: str | None = None,
     limit: int = DEFAULT_LIMIT,
     ctx: Ctx = Depends(require("messages.use")),
 ) -> Page[MessageOut]:
-    return await service.list_messages(
-        ctx, conversation_id, before=before, limit=clamp_limit(limit)
+    files = None
+    if request.app.state.settings.documents_bucket:
+        files = (request.app.state.documents, request.app.state.scanner)
+    out = await service.list_messages(
+        ctx, conversation_id, before=before, limit=clamp_limit(limit), files=files
     )
+    if files is not None:
+        await ctx.db.commit()  # scan results read meanwhile
+    return out
 
 
 @router.post(
@@ -100,3 +112,52 @@ async def mark_conversation_read(
     await service.mark_read(ctx, conversation_id)
     await ctx.db.commit()
     return Response(status_code=204)
+
+
+@router.post(
+    "/conversations/{conversation_id}/attachments/presign", response_model=AttachmentPresignOut
+)
+async def presign_attachment(
+    conversation_id: UUID,
+    body: AttachmentPresignIn,
+    request: Request,
+    store: DocumentStore = Depends(get_documents),
+    ctx: Ctx = Depends(require("messages.use")),
+) -> AttachmentPresignOut:
+    return await service.presign_attachment(ctx, request, store, conversation_id, body)
+
+
+@router.post(
+    "/conversations/{conversation_id}/attachments/{attachment_id}/confirm",
+    response_model=AttachmentOut,
+)
+async def confirm_attachment(
+    conversation_id: UUID,
+    attachment_id: UUID,
+    request: Request,
+    store: DocumentStore = Depends(get_documents),
+    ctx: Ctx = Depends(require("messages.use")),
+) -> AttachmentOut:
+    out = await service.confirm_attachment(
+        ctx, request, store, request.app.state.scanner, conversation_id, attachment_id
+    )
+    await ctx.db.commit()
+    return out
+
+
+@router.get(
+    "/conversations/{conversation_id}/attachments/{attachment_id}/download",
+    response_model=AttachmentDownloadOut,
+)
+async def download_attachment(
+    conversation_id: UUID,
+    attachment_id: UUID,
+    request: Request,
+    store: DocumentStore = Depends(get_documents),
+    ctx: Ctx = Depends(require("messages.use")),
+) -> AttachmentDownloadOut:
+    out = await service.download_attachment(
+        ctx, store, request.app.state.scanner, conversation_id, attachment_id
+    )
+    await ctx.db.commit()
+    return out
````

Diff for `backend/app/messages/schemas.py`:

````diff
diff --git a/backend/app/messages/schemas.py b/backend/app/messages/schemas.py
index b2c2cd2..71e1e99 100644
--- a/backend/app/messages/schemas.py
+++ b/backend/app/messages/schemas.py
@@ -4,13 +4,16 @@ from uuid import UUID
 
 from pydantic import BaseModel, Field
 
+from app.listings.schemas import PresignedPostOut
+
 ConversationKind = Literal["tenancy", "property"]
 RoleLabel = Literal["Agent", "Owner", "Landlord", "Tenant"]
 ScanStatus = Literal["pending", "clean", "infected", "failed"]
 
 
 class ConversationIn(BaseModel):
-    """Lengths are checked by the service so the messages match the spec word for word."""
+    """Lengths are checked by the service so the messages match the spec word for word. No
+    attachments here: an upload needs the conversation's id, so files are added in the thread."""
 
     kind: ConversationKind
     tenancy_id: UUID | None = None
@@ -21,6 +24,24 @@ class ConversationIn(BaseModel):
 
 class MessageIn(BaseModel):
     body: str = Field(max_length=20000)
+    # Confirmed attachments of this conversation; the service allows up to 5.
+    attachment_ids: list[UUID] = Field(default_factory=list, max_length=50)
+
+
+class AttachmentPresignIn(BaseModel):
+    filename: str = Field(min_length=1, max_length=255)
+    size_bytes: int = Field(ge=1)
+
+
+class AttachmentPresignOut(BaseModel):
+    attachment_id: UUID
+    upload: PresignedPostOut
+    max_bytes: int
+
+
+class AttachmentDownloadOut(BaseModel):
+    url: str
+    expires_in: int
 
 
 class AttachmentOut(BaseModel):
````

Diff for `backend/app/messages/service.py`:

````diff
diff --git a/backend/app/messages/service.py b/backend/app/messages/service.py
index 229a19b..632e624 100644
--- a/backend/app/messages/service.py
+++ b/backend/app/messages/service.py
@@ -15,12 +15,18 @@ from app.access.resources import require_resource, visible_ids
 from app.access.service import audit
 from app.auth.deps import Ctx
 from app.core.display import display_name
+from app.core.documents import DocumentStore
 from app.core.errors import Conflict, Forbidden, NotFound, RateLimited
 from app.core.pagination import Page, decode_cursor, encode_cursor
+from app.core.scanning import Scanner
+from app.messages import attachments
 from app.messages import repository as repo
 from app.messages.models import MAX_BODY, MAX_SUBJECT, WRITABLE_TENANCY_STATUSES, Conversation
 from app.messages.schemas import (
+    AttachmentDownloadOut,
     AttachmentOut,
+    AttachmentPresignIn,
+    AttachmentPresignOut,
     ConversationIn,
     ConversationListItem,
     ConversationOut,
@@ -34,6 +40,7 @@ from app.properties import repository as property_repo
 from app.viewings.rules import invalid
 
 KIND = "conversation"
+Files = tuple[DocumentStore, Scanner]
 RATE_WINDOW_SECONDS = 3600
 SUBJECT_MESSAGE = "Enter a subject of up to 120 characters"
 BODY_MESSAGE = "Enter a message of up to 5,000 characters"
@@ -251,11 +258,13 @@ async def create_conversation(ctx: Ctx, body: ConversationIn) -> tuple[UUID, UUI
         property_id=str(property_id),
         tenancy_id=str(tenancy_id) if tenancy_id else None,
     )
-    message_id = await _add_message(ctx, conversation_id, text)
+    message_id = await _add_message(ctx, conversation_id, text, [])
     return conversation_id, message_id
 
 
-async def _add_message(ctx: Ctx, conversation_id: UUID, text: str) -> UUID:
+async def _add_message(
+    ctx: Ctx, conversation_id: UUID, text: str, attachment_ids: list[UUID]
+) -> UUID:
     message_id = await repo.insert_message(
         ctx.db,
         agency_id=ctx.agency_id,
@@ -263,11 +272,12 @@ async def _add_message(ctx: Ctx, conversation_id: UUID, text: str) -> UUID:
         sender=ctx.user_id,
         body=text,
     )
+    count = await attachments.link(ctx, conversation_id, message_id, attachment_ids)
     await repo.mark_read(
         ctx.db, agency_id=ctx.agency_id, conversation_id=conversation_id, user_id=ctx.user_id
     )
     await _audit(
-        ctx, "message.send", conversation_id, message_id=str(message_id), attachment_count=0
+        ctx, "message.send", conversation_id, message_id=str(message_id), attachment_count=count
     )
     return message_id
 
@@ -293,10 +303,9 @@ async def count_message(request: Request, user_id: UUID) -> None:
         await pipe.execute()
 
 
-async def send_message(ctx: Ctx, conversation_id: UUID, body: MessageIn) -> UUID:
-    """A new message in an open conversation; the tenancy status and the archive state are
-    re-read under a share lock. Returns the message id. The caller commits."""
-    _, text = _check_text(None, body.body)
+async def writable_row(ctx: Ctx, conversation_id: UUID) -> repo.ConversationRow:
+    """A visible conversation that is still open; the tenancy status and the archive state are
+    re-read under a share lock so a change made meanwhile is seen (spec section 11)."""
     row = await visible_row(ctx, conversation_id)
     status, archived = await repo.lock_status(ctx.db, row)
     closed = (
@@ -304,7 +313,15 @@ async def send_message(ctx: Ctx, conversation_id: UUID, body: MessageIn) -> UUID
     )
     if closed:
         raise Conflict(closed)
-    return await _add_message(ctx, conversation_id, text)
+    return row
+
+
+async def send_message(ctx: Ctx, conversation_id: UUID, body: MessageIn) -> UUID:
+    """A new message, with its attachments, in an open conversation. Returns the message id.
+    The caller commits."""
+    _, text = _check_text(None, body.body)
+    await writable_row(ctx, conversation_id)
+    return await _add_message(ctx, conversation_id, text, body.attachment_ids)
 
 
 async def mark_read(ctx: Ctx, conversation_id: UUID) -> None:
@@ -317,10 +334,18 @@ async def mark_read(ctx: Ctx, conversation_id: UUID) -> None:
 
 
 async def message_outs(
-    ctx: Ctx, row: repo.ConversationRow, messages: list[repo.MessageRow]
+    ctx: Ctx,
+    row: repo.ConversationRow,
+    messages: list[repo.MessageRow],
+    files: Files | None = None,
 ) -> list[MessageOut]:
+    """Messages with their attachments; pending scans are read again when the document store
+    is configured (`files`)."""
     staff = await repo.staff_ids(ctx.db, ctx.agency_id, {m.sender_user_id for m in messages})
-    attachments: dict[UUID, list[AttachmentOut]] = {}
+    grouped = await attachments.for_messages(ctx.db, [m.id for m in messages])
+    if files is not None:
+        for message_id, rows in grouped.items():
+            grouped[message_id] = await attachments.refresh(ctx.db, files[0], files[1], rows)
     return [
         MessageOut(
             id=m.id,
@@ -331,7 +356,7 @@ async def message_outs(
             ),
             body="" if m.blanked_at else m.body,
             blanked=m.blanked_at is not None,
-            attachments=attachments.get(m.id, []),
+            attachments=[attachments.to_out(a) for a in grouped.get(m.id, [])],
             created_at=m.created_at,
         )
         for m in messages
@@ -339,7 +364,12 @@ async def message_outs(
 
 
 async def list_messages(
-    ctx: Ctx, conversation_id: UUID, *, before: str | None, limit: int
+    ctx: Ctx,
+    conversation_id: UUID,
+    *,
+    before: str | None,
+    limit: int,
+    files: Files | None = None,
 ) -> Page[MessageOut]:
     """Newest first; `before` is the previous page's `next_cursor` ("Load earlier messages")."""
     row = await visible_row(ctx, conversation_id)
@@ -350,7 +380,7 @@ async def list_messages(
     rows = await repo.list_messages(ctx.db, conversation_id, before=position, limit=limit)
     more = len(rows) > limit
     rows = rows[:limit]
-    items = await message_outs(ctx, row, rows)
+    items = await message_outs(ctx, row, rows, files)
     next_cursor = encode_cursor(rows[-1].created_at, str(rows[-1].id)) if more else None
     return Page[MessageOut](items=items, next_cursor=next_cursor)
 
@@ -361,3 +391,46 @@ async def get_message_out(ctx: Ctx, conversation_id: UUID, message_id: UUID) ->
     if message is None:
         raise NotFound("message not found")
     return (await message_outs(ctx, row, [message]))[0]
+
+
+async def presign_attachment(
+    ctx: Ctx,
+    request: Request,
+    store: DocumentStore,
+    conversation_id: UUID,
+    body: AttachmentPresignIn,
+) -> AttachmentPresignOut:
+    await writable_row(ctx, conversation_id)
+    return await attachments.presign(ctx, request, store, conversation_id, body)
+
+
+async def confirm_attachment(
+    ctx: Ctx,
+    request: Request,
+    store: DocumentStore,
+    scanner: Scanner,
+    conversation_id: UUID,
+    attachment_id: UUID,
+) -> AttachmentOut:
+    await writable_row(ctx, conversation_id)
+    row = await attachments.confirm(ctx, request, store, scanner, conversation_id, attachment_id)
+    await _audit(
+        ctx,
+        "message.attachment_upload",
+        conversation_id,
+        attachment_id=str(attachment_id),
+        content_type=row.content_type,
+    )
+    return attachments.to_out(row)
+
+
+async def download_attachment(
+    ctx: Ctx, store: DocumentStore, scanner: Scanner, conversation_id: UUID, attachment_id: UUID
+) -> AttachmentDownloadOut:
+    """Readable on closed conversations too; every issued link is audited (spec 10.1)."""
+    await visible_row(ctx, conversation_id)
+    out = await attachments.download(ctx, store, scanner, conversation_id, attachment_id)
+    await _audit(
+        ctx, "message.attachment_download", conversation_id, attachment_id=str(attachment_id)
+    )
+    return out
````

- [ ] **Step 4: Run the tests and the gate**

```bash
cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest -q --deselect tests/integration/test_deps.py::test_rotated_token_is_saved_even_if_the_request_is_cancelled
```

Expected: the full backend suite passes. The committed client types lag the API until B-6 regenerates them.

- [ ] **Step 5: Commit**

```bash
git add backend/app/messages/attachments.py backend/app/messages/router.py backend/app/messages/schemas.py backend/app/messages/service.py backend/tests/integration/test_message_attachments_api.py backend/tests/isolation/test_isolation_matrix.py
git commit -m "feat(messages): attachments with presigned upload, sniffing, scanning, linking on send and downloads" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```


### Task B-5: Message notifications, the email throttle, the staff email rule and per-message delivery lines

Every other participant gets an in-app `message.received` entry (spec 9.2). Email goes only when the conversation turns from read to unread for that recipient (D13), and on an agency's managing side only to staff who created the conversation or wrote in it; owners of a self-managed workspace are always eligible (plan-writer note 6). The email names the sender's role and the address, never the text (D12). A new route gives the managing side the per-recipient lines of one message (D11): role, name, channel and status, never an address.

**Files:**

- Create: `backend/app/messages/notify.py`
- Modify: `backend/app/messages/router.py`
- Modify: `backend/app/messages/schemas.py`
- Create: `backend/tests/integration/test_message_notifications_api.py`
- Modify: `backend/tests/isolation/test_isolation_matrix.py`

**Interfaces:**

- `app.messages.notify`: `TYPE = "message.received"`, `notify_message(ctx, row, message_id) -> list[PendingEmail]`, `compose_message_email(db, job, app_url)` (registered), `deliveries(ctx, row, message_id) -> list[DeliveryLineOut]`.
- `app.messages.schemas`: `DeliveryLineOut(recipient_role, recipient_name, channel, status, at)`, `DeliveryLineStatus = Literal["in_app_only", "sent", "failed", "skipped", "suppressed"]`.
- Route: `GET /api/v1/conversations/{conversation_id}/messages/{message_id}/deliveries` (`messages.manage`).

- [ ] **Step 1: Write the tests**

New file `backend/tests/integration/test_message_notifications_api.py`:

````python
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
        f"/api/v1/conversations/{conversation}/messages", headers=headers, json={"body": "Hi"}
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
````

Diff for `backend/tests/isolation/test_isolation_matrix.py`:

````diff
diff --git a/backend/tests/isolation/test_isolation_matrix.py b/backend/tests/isolation/test_isolation_matrix.py
index 5fc36cc..532e757 100644
--- a/backend/tests/isolation/test_isolation_matrix.py
+++ b/backend/tests/isolation/test_isolation_matrix.py
@@ -576,6 +576,12 @@ RECORD_ENDPOINTS: list[tuple[str, str, Any, str]] = [
         None,
         "messages.use",
     ),
+    (
+        "GET",
+        "/api/v1/conversations/{conversation}/messages/{message}/deliveries",
+        None,
+        "messages.manage",
+    ),
 ]
 
 # Record routes answered only for a landlord of the property (agency roles get 404 too).
````

- [ ] **Step 2: Run them and see them fail**

```bash
cd backend && uv run pytest tests/integration/test_message_notifications_api.py tests/isolation/test_isolation_matrix.py -q
```

Expected: `test_message_notifications_api.py` finds no `message.received` entries or emails, and the deliveries route is 404.

- [ ] **Step 3: Implement**

New file `backend/app/messages/notify.py`:

````python
"""Message notifications (spec 7a, sections 9.2 and D11 to D13).

Every participant who can see the conversation, except the sender, gets an in-app
`message.received` entry. Email goes only when the conversation turns from read to unread for
that recipient (D13), and on the managing side of an agency only to staff who created the
conversation or wrote in it before (section 9.2); in a self-managed workspace the owners are
the only managing side and are always emailed. Emails name the sender's role, never a person,
and never contain the message text (D12).
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.access.models import User
from app.auth.deps import Ctx
from app.core.display import display_name
from app.core.errors import NotFound
from app.messages import repository as repo
from app.messages.models import Conversation, ConversationRead, Message
from app.messages.schemas import DeliveryLineOut
from app.messages.service import role_label
from app.notifications.models import Notification, NotificationLog
from app.notifications.service import PendingEmail, notify, register_composer
from app.properties.address import property_address_expr
from app.properties.models import Property

TYPE = "message.received"
CATEGORY = "messages"
TARGET = "conversation"


async def _quiet_recipients(
    db: AsyncSession, conversation_id: UUID, message_id: UUID, users: list[UUID]
) -> set[UUID]:
    """Recipients with no earlier unread message from someone else: for them the new message
    turns the conversation from read to unread (D13). Read inside the sending transaction."""
    if not users:
        return set()
    read_at = (
        select(ConversationRead.last_read_at)
        .where(
            ConversationRead.conversation_id == conversation_id,
            ConversationRead.user_id == User.id,
        )
        .correlate(User)
        .scalar_subquery()
    )
    earlier_unread = (
        select(Message.id)
        .where(
            Message.conversation_id == conversation_id,
            Message.id != message_id,
            Message.sender_user_id != User.id,
            Message.created_at > func.coalesce(read_at, repo.NEVER),
        )
        .correlate(User)
        .exists()
    )
    rows = await db.execute(select(User.id).where(User.id.in_(users), ~earlier_unread))
    return set(rows.scalars())


async def _staff_in_conversation(
    db: AsyncSession, conversation_id: UUID, created_by: UUID, staff: list[UUID]
) -> set[UUID]:
    """Staff who created the conversation or have written in it."""
    writers = await db.execute(
        select(Message.sender_user_id)
        .where(Message.conversation_id == conversation_id, Message.sender_user_id.in_(staff))
        .distinct()
    )
    involved = set(writers.scalars())
    if created_by in staff:
        involved.add(created_by)
    return involved


async def notify_message(
    ctx: Ctx, row: repo.ConversationRow, message_id: UUID
) -> list[PendingEmail]:
    """Inside the sending transaction: in-app entries for every other participant, and the
    email jobs allowed by D13 and the managing-side rule. The caller commits, then delivers."""
    managers = await repo.manager_ids(ctx.db, ctx.agency_id)
    members = await repo.member_ids(ctx.db, row)
    recipients = [u for u in dict.fromkeys([*managers, *members]) if u != ctx.user_id]
    if ctx.agency_kind == "self_managed":
        eligible = set(recipients)
    else:
        involved = await _staff_in_conversation(ctx.db, row.id, row.created_by, managers)
        eligible = {u for u in recipients if u not in managers or u in involved}
    quiet = await _quiet_recipients(ctx.db, row.id, message_id, list(eligible))
    staff = await repo.staff_ids(ctx.db, ctx.agency_id, {ctx.user_id})
    role = role_label(ctx, row.kind, ctx.user_id, staff).lower()
    return await notify(ctx, recipients, TYPE, CATEGORY, TARGET, row.id, email_to=quiet, role=role)


async def compose_message_email(
    db: AsyncSession, job: PendingEmail, app_url: str
) -> tuple[str, str] | None:
    """Subject and plain text (spec 9.2), or None when the conversation is gone or purged."""
    found = (
        await db.execute(
            select(property_address_expr(), Conversation.subject, Conversation.purged_at)
            .join(Property, Property.id == Conversation.property_id)
            .where(Conversation.id == job.target_id)
        )
    ).one_or_none()
    if found is None or found[2] is not None:
        return None
    address, subject, _ = found
    role = job.extra.get("role") or "agent"
    text = (
        f"You have a new message from the {role} about {address}.\n\n"
        f"Subject: {subject}\n\n"
        f"Sign in to read it: {app_url}/messages/{job.target_id}\n"
    )
    return f"New message about {address}", text


register_composer(TYPE, compose_message_email)


async def deliveries(
    ctx: Ctx, row: repo.ConversationRow, message_id: UUID
) -> list[DeliveryLineOut]:
    """Per-recipient lines for one message (D11), for the managing side: who was told in-app,
    and what happened to the email. Never an address. The entries of a message are those
    written in its transaction (same `created_at`)."""
    sent_at: datetime | None = (
        await ctx.db.execute(
            select(Message.created_at).where(
                Message.id == message_id, Message.conversation_id == row.id
            )
        )
    ).scalar_one_or_none()
    if sent_at is None:
        raise NotFound("message not found")
    rows = (
        await ctx.db.execute(
            select(
                Notification.recipient_user_id,
                User.full_name,
                User.erased_at.is_not(None),
                NotificationLog.status,
                func.coalesce(NotificationLog.created_at, Notification.created_at),
            )
            .join(User, User.id == Notification.recipient_user_id)
            .outerjoin(NotificationLog, NotificationLog.notification_id == Notification.id)
            .where(
                Notification.type == TYPE,
                Notification.target_type == TARGET,
                Notification.target_id == row.id,
                Notification.created_at == sent_at,
            )
            .order_by(User.full_name, Notification.recipient_user_id)
        )
    ).all()
    staff = await repo.staff_ids(ctx.db, ctx.agency_id, {r[0] for r in rows})
    return [
        DeliveryLineOut(
            recipient_role=role_label(ctx, row.kind, r[0], staff),
            recipient_name=display_name(r[1], erased=r[2]),
            channel="email" if r[3] is not None else "in_app",
            status=r[3] or "in_app_only",
            at=r[4],
        )
        for r in rows
    ]
````

Diff for `backend/app/messages/router.py`:

````diff
diff --git a/backend/app/messages/router.py b/backend/app/messages/router.py
index 1132001..6238c9f 100644
--- a/backend/app/messages/router.py
+++ b/backend/app/messages/router.py
@@ -7,6 +7,7 @@ from app.core.documents import DocumentStore, get_documents
 from app.core.pagination import DEFAULT_LIMIT, Page, clamp_limit
 from app.core.ratelimit import rate_limit
 from app.messages import service
+from app.messages.notify import deliveries, notify_message
 from app.messages.schemas import (
     AttachmentDownloadOut,
     AttachmentOut,
@@ -15,15 +16,26 @@ from app.messages.schemas import (
     ConversationIn,
     ConversationListItem,
     ConversationOut,
+    DeliveryLineOut,
     MessageIn,
     MessageOut,
 )
+from app.notifications.service import PendingEmail, deliver
 
 router = APIRouter(prefix="/api/v1", tags=["messages"])
 # Per-IP limit on top of the per-user message limit (spec D17).
 SEND_LIMIT = [Depends(rate_limit("message-send", "rate_limit_auth_per_minute"))]
 
 
+async def _commit_and_deliver(request: Request, ctx: Ctx, pending: list[PendingEmail]) -> None:
+    """Commit the message, count it against the sender's hourly limit, then send the emails
+    (never before the commit)."""
+    await ctx.db.commit()
+    await service.count_message(request, ctx.user_id)
+    settings = request.app.state.settings
+    await deliver(ctx, request.app.state.email, settings.app_base_url, pending)
+
+
 @router.get("/conversations", response_model=Page[ConversationListItem])
 async def list_conversations(
     property_id: UUID | None = None,
@@ -50,10 +62,11 @@ async def create_conversation(
     body: ConversationIn, request: Request, ctx: Ctx = Depends(require("messages.use"))
 ) -> ConversationOut:
     await service.check_rate(request, ctx.user_id)
-    conversation_id, _ = await service.create_conversation(ctx, body)
-    out = await service.get_conversation(ctx, conversation_id)
-    await ctx.db.commit()
-    await service.count_message(request, ctx.user_id)
+    conversation_id, message_id = await service.create_conversation(ctx, body)
+    row = await service.visible_row(ctx, conversation_id)
+    out = await service.build_out(ctx, row)
+    pending = await notify_message(ctx, row, message_id)
+    await _commit_and_deliver(request, ctx, pending)
     return out
 
 
@@ -100,8 +113,9 @@ async def send_message(
     await service.check_rate(request, ctx.user_id)
     message_id = await service.send_message(ctx, conversation_id, body)
     out = await service.get_message_out(ctx, conversation_id, message_id)
-    await ctx.db.commit()
-    await service.count_message(request, ctx.user_id)
+    row = await service.visible_row(ctx, conversation_id)
+    pending = await notify_message(ctx, row, message_id)
+    await _commit_and_deliver(request, ctx, pending)
     return out
 
 
@@ -161,3 +175,17 @@ async def download_attachment(
     )
     await ctx.db.commit()
     return out
+
+
+@router.get(
+    "/conversations/{conversation_id}/messages/{message_id}/deliveries",
+    response_model=list[DeliveryLineOut],
+)
+async def message_deliveries(
+    conversation_id: UUID,
+    message_id: UUID,
+    ctx: Ctx = Depends(require("messages.manage")),
+) -> list[DeliveryLineOut]:
+    """Who was told about one message, and how (D11); the managing side only."""
+    row = await service.visible_row(ctx, conversation_id)
+    return await deliveries(ctx, row, message_id)
````

Diff for `backend/app/messages/schemas.py`:

````diff
diff --git a/backend/app/messages/schemas.py b/backend/app/messages/schemas.py
index 71e1e99..c935994 100644
--- a/backend/app/messages/schemas.py
+++ b/backend/app/messages/schemas.py
@@ -9,6 +9,9 @@ from app.listings.schemas import PresignedPostOut
 ConversationKind = Literal["tenancy", "property"]
 RoleLabel = Literal["Agent", "Owner", "Landlord", "Tenant"]
 ScanStatus = Literal["pending", "clean", "infected", "failed"]
+# `in_app_only`: an in-app entry and no email (the conversation was already unread for them,
+# or they are agency staff not involved in it); the other values are email outcomes (D11).
+DeliveryLineStatus = Literal["in_app_only", "sent", "failed", "skipped", "suppressed"]
 
 
 class ConversationIn(BaseModel):
@@ -87,3 +90,13 @@ class ConversationOut(ConversationListItem):
     # Why it is read-only, e.g. "This conversation is closed because the tenancy has ended".
     closed_reason: str | None
     created_at: datetime
+
+
+class DeliveryLineOut(BaseModel):
+    """One recipient of one message, for the managing side (D11): never an address."""
+
+    recipient_role: RoleLabel
+    recipient_name: str
+    channel: Literal["in_app", "email"]
+    status: DeliveryLineStatus
+    at: datetime
````

- [ ] **Step 4: Run the tests and the gate**

```bash
cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest -q --deselect tests/integration/test_deps.py::test_rotated_token_is_saved_even_if_the_request_is_cancelled
```

Expected: the full backend suite passes. The committed client types lag the API until B-6 regenerates them.

- [ ] **Step 5: Commit**

```bash
git add backend/app/messages/notify.py backend/app/messages/router.py backend/app/messages/schemas.py backend/tests/integration/test_message_notifications_api.py backend/tests/isolation/test_isolation_matrix.py
git commit -m "feat(messages): message notifications with the email throttle, the staff email rule and per-message delivery lines" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```


### Task B-6: Erasure and retention for messages, attachments and notifications; regenerate the client types

Retention joins the daily `purge-applications` job (spec 10.3): expired conversations are purged (objects deleted, bodies, subject and file names blanked, rows kept), unsent attachments go after 24 hours, and in-app entries and delivery rows older than `notification_retention_days` are deleted; the job output gains four counters. Erasure (10.2) deletes the person's in-app entries, read states and preferences, keeps their messages until retention ends, and the person page's erase notice says until when. Then the OpenAPI schema and both clients' types are regenerated for every schema change of B-2 to B-6.

**Files:**

- Modify: `backend/app/cli.py`
- Create: `backend/app/messages/retention.py`
- Modify: `backend/app/people/erasure.py`
- Modify: `backend/app/people/repository.py`
- Modify: `backend/tests/integration/test_marketplace_reports.py`
- Create: `backend/tests/integration/test_messages_erasure_retention.py`
- Modify: `backend/tests/integration/test_people_api.py`
- Modify: `backend/tests/integration/test_retention.py`
- Regenerate: `frontend/openapi.json`
- Regenerate: `frontend/src/api/schema.d.ts`
- Regenerate: `public-site/src/api/schema.d.ts`

**Interfaces:**

- `app.messages.retention`: `MessagePurge(conversations, unsent_attachments, notifications, deliveries)`, `conversation_kept_until(*, kind, tenancy_status, ended_on, cancelled_at, last_message_at, years, cancelled_days) -> date | None`, `purge_agency_messages(db, store, agency_id, *, now, years, cancelled_days, notification_days)`, `purge_messages(engine, store, *, years, cancelled_days, notification_days, now=None) -> MessagePurge`.
- `app.people.repository`: `KeptConversation`, `kept_conversations(db, user_id)`.
- `app.people.erasure.erase_notice` joins the agreement and message notices with ". "; `person.erase` audit metadata gains `notifications_deleted` and `messages_kept`.
- `purge-applications` output gains `conversations_purged`, `unsent_attachments_purged`, `notifications_deleted`, `deliveries_deleted`.

- [ ] **Step 1: Write the tests**

Diff for `backend/tests/integration/test_marketplace_reports.py`:

````diff
diff --git a/backend/tests/integration/test_marketplace_reports.py b/backend/tests/integration/test_marketplace_reports.py
index ab239f5..13bd491 100644
--- a/backend/tests/integration/test_marketplace_reports.py
+++ b/backend/tests/integration/test_marketplace_reports.py
@@ -226,6 +226,10 @@ async def test_the_daily_purge_command_also_purges_reports(
         "purged",
         "viewings_purged",
         "agreements_purged",
+        "conversations_purged",
+        "unsent_attachments_purged",
+        "notifications_deleted",
+        "deliveries_deleted",
         "report_ip_hashes_cleared",
         "reports_deleted",
     }
````

New file `backend/tests/integration/test_messages_erasure_retention.py`:

````python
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
````

Diff for `backend/tests/integration/test_people_api.py`:

````diff
diff --git a/backend/tests/integration/test_people_api.py b/backend/tests/integration/test_people_api.py
index b593d9b..3a9f626 100644
--- a/backend/tests/integration/test_people_api.py
+++ b/backend/tests/integration/test_people_api.py
@@ -311,6 +311,8 @@ async def test_erase_blanks_every_listed_field(
         "agreements_kept": 0,
         "invites_erased": 1,
         "memberships_removed": 1,
+        "notifications_deleted": 0,
+        "messages_kept": 0,
     }
     assert await audit_rows(migrator_engine, agency, "person.erase.idp_disable") == []
     # Erased people render as "Erased person" in lists.
````

Diff for `backend/tests/integration/test_retention.py`:

````diff
diff --git a/backend/tests/integration/test_retention.py b/backend/tests/integration/test_retention.py
index b3e8c41..f03085f 100644
--- a/backend/tests/integration/test_retention.py
+++ b/backend/tests/integration/test_retention.py
@@ -233,6 +233,10 @@ async def test_cli_purge_applications_runs_as_app_user(
         "purged": 0,
         "viewings_purged": 0,
         "agreements_purged": 0,
+        "conversations_purged": 0,
+        "unsent_attachments_purged": 0,
+        "notifications_deleted": 0,
+        "deliveries_deleted": 0,
         "report_ip_hashes_cleared": 0,
         "reports_deleted": 0,
     }
````

- [ ] **Step 2: Run them and see them fail**

```bash
cd backend && uv run pytest tests/integration/test_messages_erasure_retention.py tests/integration/test_retention.py tests/integration/test_people_api.py tests/integration/test_marketplace_reports.py -q
```

Expected: `test_messages_erasure_retention.py` fails at import of `app.messages.retention`; the job-output and erase-metadata tests fail on the new keys.

- [ ] **Step 3: Implement**

Diff for `backend/app/cli.py`:

````diff
diff --git a/backend/app/cli.py b/backend/app/cli.py
index 501be5b..47c9b49 100644
--- a/backend/app/cli.py
+++ b/backend/app/cli.py
@@ -28,6 +28,7 @@ from app.marketplace.operators import (
 from app.marketplace.postcodes import PostcodeFileError, import_postcodes
 from app.marketplace.reports import purge_reports
 from app.marketplace.sync import rebuild_marketplace
+from app.messages.retention import purge_messages
 from app.people.erasure import RetryRefused, retry_erasure_disable
 from app.people.retention import purge_applications, purge_viewings
 
@@ -165,19 +166,32 @@ async def _run(
                 )
                 reports = await purge_reports(engine)
                 agreements = 0
+                store: DocumentStore | None = None
                 if settings.documents_bucket:
+                    store = documents or S3DocumentStore(settings)
                     agreements = await purge_agreements(
                         engine,
-                        documents or S3DocumentStore(settings),
+                        store,
                         years=settings.agreement_retention_years,
                         cancelled_days=settings.cancelled_agreement_retention_days,
                     )
+                messages = await purge_messages(
+                    engine,
+                    store,
+                    years=settings.message_retention_years,
+                    cancelled_days=settings.cancelled_agreement_retention_days,
+                    notification_days=settings.notification_retention_days,
+                )
             print(
                 json.dumps(
                     {
                         "purged": purged,
                         "viewings_purged": viewings,
                         "agreements_purged": agreements,
+                        "conversations_purged": messages.conversations,
+                        "unsent_attachments_purged": messages.unsent_attachments,
+                        "notifications_deleted": messages.notifications,
+                        "deliveries_deleted": messages.deliveries,
                         "report_ip_hashes_cleared": reports.ip_hashes_cleared,
                         "reports_deleted": reports.reports_deleted,
                     }
````

New file `backend/app/messages/retention.py`:

````python
"""Message and notification retention (spec 7a, section 10.3), run by the daily
`purge-applications` job.

- Tenancy conversations are kept until `message_retention_years` after the tenancy ended, or
  `cancelled_agreement_retention_days` after it was cancelled (matching agreements). Property
  conversations are kept until `message_retention_years` after their last message. A purge
  deletes the attachment objects (only the job's role may delete), blanks every message body,
  the subject and the attachment names, and sets `purged_at`; rows stay so counts and dates
  remain. A storage failure skips that conversation until the next run.
- Attachments never sent (`message_id IS NULL`) are removed after 24 hours.
- In-app entries and email delivery rows older than `notification_retention_days` are deleted.
Idempotent: purged rows are skipped. Audit rows hold ids and counts only.
"""

import logging
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from uuid import UUID

from sqlalchemy import and_, delete, func, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.access.service import audit
from app.core.db import set_db_scope
from app.core.documents import DocumentStore
from app.messages.models import Conversation, Message, MessageAttachment
from app.notifications.models import Notification, NotificationLog
from app.tenancies.models import Tenancy

log = logging.getLogger(__name__)
UNSENT_HOURS = 24


@dataclass
class MessagePurge:
    conversations: int = 0
    unsent_attachments: int = 0
    notifications: int = 0
    deliveries: int = 0

    def add(self, other: "MessagePurge") -> None:
        self.conversations += other.conversations
        self.unsent_attachments += other.unsent_attachments
        self.notifications += other.notifications
        self.deliveries += other.deliveries


def _years_after(day: date, years: int) -> date:
    try:
        return day.replace(year=day.year + years)
    except ValueError:  # 29 February
        return day.replace(year=day.year + years, day=28)


def conversation_kept_until(
    *,
    kind: str,
    tenancy_status: str | None,
    ended_on: date | None,
    cancelled_at: datetime | None,
    last_message_at: datetime,
    years: int,
    cancelled_days: int,
) -> date | None:
    """The last day a conversation is kept, or None while its tenancy runs."""
    if kind == "property":
        return _years_after(last_message_at.date(), years)
    if tenancy_status == "cancelled" and cancelled_at is not None:
        return (cancelled_at + timedelta(days=cancelled_days)).date()
    if tenancy_status == "ended" and ended_on is not None:
        return _years_after(ended_on, years)
    return None


async def _expired(
    db: AsyncSession, *, now: datetime, years: int, cancelled_days: int
) -> list[UUID]:
    today = now.date()
    ended_before = _years_after(today, -years)
    last_before = now.replace(
        year=ended_before.year, month=ended_before.month, day=ended_before.day
    )
    stmt = (
        select(Conversation.id)
        .outerjoin(Tenancy, Tenancy.id == Conversation.tenancy_id)
        .where(
            Conversation.purged_at.is_(None),
            or_(
                and_(Conversation.kind == "property", Conversation.last_message_at < last_before),
                and_(
                    Conversation.kind == "tenancy",
                    Tenancy.status == "ended",
                    Tenancy.ended_on < ended_before,
                ),
                and_(
                    Conversation.kind == "tenancy",
                    Tenancy.status == "cancelled",
                    Tenancy.cancelled_at < now - timedelta(days=cancelled_days),
                ),
            ),
        )
        .order_by(Conversation.id)
    )
    return list((await db.execute(stmt)).scalars())


async def _delete_objects(store: DocumentStore | None, keys: list[str], what: str) -> bool:
    """Delete the objects; False (retry on the next run) when storage fails or is not set up."""
    if not keys:
        return True
    if store is None:
        log.error("message retention needs document storage", extra={"fields": {"what": what}})
        return False
    try:
        for key in keys:
            await store.delete(key)
    except Exception as exc:  # noqa: BLE001 - retried on the next daily run
        log.error(
            "message attachment delete failed",
            extra={"fields": {"what": what, "error_type": type(exc).__name__}},
        )
        return False
    return True


async def _purge_conversation(
    db: AsyncSession, store: DocumentStore | None, agency_id: UUID, conversation_id: UUID
) -> bool:
    keys = list(
        (
            await db.execute(
                select(MessageAttachment.object_key).where(
                    MessageAttachment.conversation_id == conversation_id,
                    MessageAttachment.purged_at.is_(None),
                )
            )
        ).scalars()
    )
    if not await _delete_objects(store, keys, "conversation"):
        return False
    await db.execute(
        update(MessageAttachment)
        .where(
            MessageAttachment.conversation_id == conversation_id,
            MessageAttachment.purged_at.is_(None),
        )
        .values(purged_at=func.now(), display_filename="")
    )
    blanked = (
        await db.execute(
            update(Message)
            .where(Message.conversation_id == conversation_id, Message.blanked_at.is_(None))
            .values(body="", blanked_at=func.now())
            .returning(Message.id)
        )
    ).all()
    await db.execute(
        update(Conversation)
        .where(Conversation.id == conversation_id)
        .values(subject="", purged_at=func.now(), updated_at=func.now())
    )
    await audit(
        db,
        agency_id=agency_id,
        actor_user_id=None,
        action="conversation.purge",
        outcome="allowed",
        target_type="conversation",
        target_id=str(conversation_id),
        metadata={"messages_blanked": len(blanked), "attachments_deleted": len(keys)},
    )
    return True


async def _purge_unsent(db: AsyncSession, store: DocumentStore | None, now: datetime) -> int:
    rows = (
        await db.execute(
            select(MessageAttachment.id, MessageAttachment.object_key).where(
                MessageAttachment.message_id.is_(None),
                MessageAttachment.purged_at.is_(None),
                MessageAttachment.created_at < now - timedelta(hours=UNSENT_HOURS),
            )
        )
    ).all()
    if not rows or not await _delete_objects(store, [r[1] for r in rows], "unsent"):
        return 0
    await db.execute(
        update(MessageAttachment)
        .where(MessageAttachment.id.in_([r[0] for r in rows]))
        .values(purged_at=func.now(), display_filename="")
    )
    return len(rows)


async def purge_agency_messages(
    db: AsyncSession,
    store: DocumentStore | None,
    agency_id: UUID,
    *,
    now: datetime,
    years: int,
    cancelled_days: int,
    notification_days: int,
) -> MessagePurge:
    await set_db_scope(db, agency_id=agency_id)
    result = MessagePurge()
    for conversation_id in await _expired(db, now=now, years=years, cancelled_days=cancelled_days):
        if await _purge_conversation(db, store, agency_id, conversation_id):
            result.conversations += 1
    result.unsent_attachments = await _purge_unsent(db, store, now)
    cutoff = now - timedelta(days=notification_days)
    # Entries and delivery rows age out separately; a delivery row whose entry went first
    # keeps its type and status (the link is set to NULL).
    result.deliveries = len(
        (
            await db.execute(
                delete(NotificationLog)
                .where(NotificationLog.created_at < cutoff)
                .returning(NotificationLog.id)
            )
        ).all()
    )
    result.notifications = len(
        (
            await db.execute(
                delete(Notification)
                .where(Notification.created_at < cutoff)
                .returning(Notification.id)
            )
        ).all()
    )
    if result.unsent_attachments or result.notifications or result.deliveries:
        await audit(
            db,
            agency_id=agency_id,
            actor_user_id=None,
            action="notifications.purge",
            outcome="allowed",
            target_type="agency",
            target_id=str(agency_id),
            metadata={
                "unsent_attachments_deleted": result.unsent_attachments,
                "notifications_deleted": result.notifications,
                "deliveries_deleted": result.deliveries,
            },
        )
    return result


async def purge_messages(
    engine: AsyncEngine,
    store: DocumentStore | None,
    *,
    years: int,
    cancelled_days: int,
    notification_days: int,
    now: datetime | None = None,
) -> MessagePurge:
    """One transaction per agency; returns the totals."""
    moment = now or datetime.now(UTC)
    async with AsyncSession(engine) as db:
        async with db.begin():
            agencies = list((await db.execute(text("SELECT agencies_for_maintenance()"))).scalars())
    total = MessagePurge()
    for agency_id in agencies:
        async with AsyncSession(engine) as db:
            async with db.begin():
                result = await purge_agency_messages(
                    db,
                    store,
                    agency_id,
                    now=moment,
                    years=years,
                    cancelled_days=cancelled_days,
                    notification_days=notification_days,
                )
        total.add(result)
        if result.conversations:
            log.info(
                "retention purged %d conversations for agency %s", result.conversations, agency_id
            )
    return total
````

Diff for `backend/app/people/erasure.py`:

````diff
diff --git a/backend/app/people/erasure.py b/backend/app/people/erasure.py
index aefc5ff..6c21bf9 100644
--- a/backend/app/people/erasure.py
+++ b/backend/app/people/erasure.py
@@ -17,16 +17,21 @@ Confirmation: the exact current name, or the email (case-insensitive) when the n
 Agreements are not touched (agreements spec section 8): signer records and every stored file
 stay until the agreement's retention ends, and the person page says until when. A person who is
 signing an agreement still in progress cannot be erased.
+Messages (messages spec 10.2): their in-app entries, read states and notification preferences
+are deleted; messages they sent and subjects they wrote stay until the conversation's retention
+ends (shown as "Erased person"), and the person page says until when. Delivery rows keep only
+the user id, type and status and are not changed.
 After the commit the identity-provider user is disabled (retried); a final failure is audited
 as `person.erase.idp_disable` (denied) for `python -m app.cli retry-erasure-disable <user_id>`.
 """
 
 import asyncio
 import logging
+from datetime import date
 from typing import Any, Literal
 from uuid import UUID
 
-from sqlalchemy import case, func, select, update
+from sqlalchemy import case, delete, func, select, update
 from sqlalchemy.ext.asyncio import AsyncSession
 
 from app.access.models import Membership, User
@@ -38,6 +43,9 @@ from app.auth.idp import IdentityProvider
 from app.core.config import Settings
 from app.core.db import set_db_scope
 from app.core.errors import BadRequest, Conflict, NotFound
+from app.messages.models import ConversationRead
+from app.messages.retention import conversation_kept_until
+from app.notifications.models import Notification, NotificationPreference
 from app.people import repository as repo
 from app.tenancies.models import TenancyTenant
 from app.viewings.models import Viewing
@@ -155,7 +163,47 @@ async def erase_blockers(ctx: Ctx, user: repo.UserRecord) -> list[str]:
 
 
 async def erase_notice(db: AsyncSession, user_id: UUID, settings: Settings) -> str | None:
-    """Why some of the person's data stays after erasure, in plain words (spec section 8)."""
+    """Why some of the person's data stays after erasure, in plain words (agreements spec
+    section 8, messages spec 10.2)."""
+    parts = [
+        p
+        for p in (
+            await _agreement_notice(db, user_id, settings),
+            await _message_notice(db, user_id, settings),
+        )
+        if p
+    ]
+    return ". ".join(parts) or None
+
+
+def _day(d: date) -> str:
+    return f"{d.day} {d:%B %Y}"
+
+
+async def _message_notice(db: AsyncSession, user_id: UUID, settings: Settings) -> str | None:
+    dates = []
+    for k in await repo.kept_conversations(db, user_id):
+        until = conversation_kept_until(
+            kind=k.kind,
+            tenancy_status=k.tenancy_status,
+            ended_on=k.ended_on,
+            cancelled_at=k.cancelled_at,
+            last_message_at=k.last_message_at,
+            years=settings.message_retention_years,
+            cancelled_days=settings.cancelled_agreement_retention_days,
+        )
+        if until is None:
+            return (
+                "Messages they sent are kept until "
+                f"{settings.message_retention_years} years after the tenancy ends, then removed"
+            )
+        dates.append(until)
+    if not dates:
+        return None
+    return f"Messages they sent are kept until {_day(max(dates))}, then removed"
+
+
+async def _agreement_notice(db: AsyncSession, user_id: UUID, settings: Settings) -> str | None:
     dates = []
     for k in await repo.kept_agreements(db, user_id):
         until = kept_until(
@@ -175,8 +223,7 @@ async def erase_notice(db: AsyncSession, user_id: UUID, settings: Settings) -> s
         dates.append(until)
     if not dates:
         return None
-    last = max(dates)
-    return f"A signed agreement must be kept until {last.day} {last:%B %Y}"
+    return f"A signed agreement must be kept until {_day(max(dates))}"
 
 
 async def disable_identity(idp: IdentityProvider, sub: str) -> bool:
@@ -248,6 +295,17 @@ async def erase_person(
             .returning(TenancyTenant.id)
         )
     ).all()
+    entries = (
+        await ctx.db.execute(
+            delete(Notification)
+            .where(Notification.recipient_user_id == user_id)
+            .returning(Notification.id)
+        )
+    ).all()
+    await ctx.db.execute(delete(ConversationRead).where(ConversationRead.user_id == user_id))
+    await ctx.db.execute(
+        delete(NotificationPreference).where(NotificationPreference.user_id == user_id)
+    )
     removed = (
         await ctx.db.execute(
             update(Membership)
@@ -285,6 +343,10 @@ async def erase_person(
             "invites_erased": len(invites),
             "memberships_removed": len(removed),
             "agreements_kept": len(await repo.kept_agreements(ctx.db, user_id)),
+            "notifications_deleted": len(entries),
+            "messages_kept": sum(
+                k.messages for k in await repo.kept_conversations(ctx.db, user_id)
+            ),
         },
     )
     await ctx.db.commit()
````

Diff for `backend/app/people/repository.py`:

````diff
diff --git a/backend/app/people/repository.py b/backend/app/people/repository.py
index b0f7acc..009355b 100644
--- a/backend/app/people/repository.py
+++ b/backend/app/people/repository.py
@@ -12,6 +12,7 @@ from sqlalchemy.ext.asyncio import AsyncSession
 from app.access.models import Agency, Membership, Permission, Role, User, role_permissions
 from app.agreements.models import CLOSED_STATUSES, Agreement, AgreementSigner
 from app.applications.models import OPEN_APPLICATION_STATUSES, Application, ApplicationPerson
+from app.messages.models import Conversation, Message
 from app.properties.address import property_address_expr
 from app.properties.models import Property, PropertyLandlord
 from app.tenancies.models import Tenancy, TenancyTenant
@@ -178,6 +179,36 @@ async def kept_agreements(db: AsyncSession, user_id: UUID) -> list[KeptAgreement
     return [KeptAgreement(*r) for r in await db.execute(stmt)]
 
 
+@dataclass(frozen=True)
+class KeptConversation:
+    kind: str
+    tenancy_status: str | None
+    ended_on: date | None
+    cancelled_at: datetime | None
+    last_message_at: datetime
+    messages: int
+
+
+async def kept_conversations(db: AsyncSession, user_id: UUID) -> list[KeptConversation]:
+    """Conversations (scoped agency) not yet purged in which the person sent messages, with how
+    many of theirs are kept (messages spec 10.2)."""
+    stmt = (
+        select(
+            Conversation.kind,
+            Tenancy.status,
+            Tenancy.ended_on,
+            Tenancy.cancelled_at,
+            Conversation.last_message_at,
+            func.count(Message.id),
+        )
+        .join(Message, Message.conversation_id == Conversation.id)
+        .outerjoin(Tenancy, Tenancy.id == Conversation.tenancy_id)
+        .where(Conversation.purged_at.is_(None), Message.sender_user_id == user_id)
+        .group_by(Conversation.id, Tenancy.id)
+    )
+    return [KeptConversation(*r) for r in await db.execute(stmt)]
+
+
 async def has_other_agency_membership(db: AsyncSession, user_id: UUID) -> bool:
     stmt = text("SELECT person_other_agency_membership(:u)")
     return bool((await db.execute(stmt, {"u": user_id})).scalar_one())
````

- [ ] **Step 4: Regenerate the client types**

```bash
export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"
(cd backend && uv run python -m app.cli export-openapi --out ../frontend/openapi.json) && (cd frontend && npm run gen:api) && (cd public-site && npm run gen:api)
```

Expected: `frontend/openapi.json`, `frontend/src/api/schema.d.ts` and `public-site/src/api/schema.d.ts` change (never edit them by hand).

- [ ] **Step 5: Run the tests and the gate**

```bash
cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest -q --deselect tests/integration/test_deps.py::test_rotated_token_is_saved_even_if_the_request_is_cancelled
```

Expected: the full backend suite passes with the coverage gate (85%). The regenerated files are part of this commit, and the frontend type-check and tests still pass on them.

- [ ] **Step 6: Commit**

```bash
git add backend/app/cli.py backend/app/messages/retention.py backend/app/people/erasure.py backend/app/people/repository.py backend/tests/integration/test_marketplace_reports.py backend/tests/integration/test_messages_erasure_retention.py backend/tests/integration/test_people_api.py backend/tests/integration/test_retention.py frontend/openapi.json frontend/src/api/schema.d.ts public-site/src/api/schema.d.ts
git commit -m "feat(messages): erasure and retention for messages, attachments and notifications; regenerate the OpenAPI schema" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```
