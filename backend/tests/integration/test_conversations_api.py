import base64
import json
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


async def test_applicants_on_a_draft_tenancy_can_reply_but_not_start(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine, tenancy_status="draft", tenant_role="applicant")
    r = await client.post(
        "/api/v1/conversations", headers=w["tenant_h"], json=_tenancy_body(w["tenancy"])
    )
    assert r.status_code == 403
    assert r.json()["detail"] == "You cannot start this kind of conversation"
    started = await client.post(
        "/api/v1/conversations", headers=w["staff"], json=_tenancy_body(w["tenancy"])
    )
    assert started.status_code == 201, started.text
    conversation = started.json()["id"]
    got = await client.get(f"/api/v1/conversations/{conversation}", headers=w["tenant_h"])
    assert got.status_code == 200 and got.json()["unread_count"] == 1
    reply = await client.post(
        f"/api/v1/conversations/{conversation}/messages",
        headers=w["tenant_h"],
        json={"body": "Thanks"},
    )
    assert reply.status_code == 201, reply.text
    assert reply.json()["sender"]["role_label"] == "Tenant"


def _bad_cursors() -> list[str]:
    def enc(value: Any) -> str:
        return base64.urlsafe_b64encode(json.dumps(value).encode()).decode()

    return [
        enc([datetime.now(UTC).isoformat(), "not-a-uuid"]),
        enc(["not-a-timestamp", str(uuid4())]),
        "%%%garbage%%%",
    ]


@pytest.mark.parametrize("cursor", _bad_cursors())
async def test_a_crafted_cursor_is_a_400_not_a_500(
    cursor: str,
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    conversation = await create_conversation(
        migrator_engine, w["agency"], w["property"], w["staff_user"], tenancy_id=w["tenancy"]
    )
    for url, param in (
        ("/api/v1/conversations", "cursor"),
        (f"/api/v1/conversations/{conversation}/messages", "before"),
    ):
        r = await client.get(url, headers=w["staff"], params={param: cursor})
        assert r.status_code == 400, (url, r.text)
        assert r.json()["detail"] == "invalid cursor"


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
    for i in range(2):
        assert (
            await client.post(url, headers=w["tenant_h"], json={"body": f"Hi {i}"})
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
