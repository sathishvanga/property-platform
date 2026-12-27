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
from tests.integration.test_agreements_api import _released, _upload, _world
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
    assert f"/tenancies/{w['tenancy']}?section=documents" in email.text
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
            f"/tenancies/{w['tenancy']}?section=documents",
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
            {"category": "issues", "email_enabled": True},
            {"category": "complaints", "email_enabled": True},
            {"category": "inspections", "email_enabled": True},
            {"category": "rent", "email_enabled": True},
            {"category": "tenancy", "email_enabled": True},
            {"category": "lettings", "email_enabled": True},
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
        json={"categories": [{"category": "deposits", "email_enabled": False}]},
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


async def test_crafted_cursors_on_the_notification_routes_are_400(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    from app.core.pagination import encode_cursor

    caller = await bearer_for_role(issuer, idp, migrator_engine, "tenant")
    cursor = encode_cursor(datetime.now(UTC), "not-an-id")
    for url in ("/api/v1/notifications", "/api/v1/me/notification-deliveries"):
        r = await client.get(url, headers=caller["headers"], params={"cursor": cursor})
        assert (r.status_code, r.json()["detail"]) == (400, "invalid cursor"), url


async def test_a_tenant_recipient_sees_the_full_agreement_title_and_link(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
) -> None:
    """Agreement titles are composed without a resolver: a tenant on the tenancy (no landlord
    link, no manage permission) still sees the address and the agreements link."""
    w = await _world(issuer, idp, migrator_engine)
    await _released(client, documents, w)
    listed = (await client.get("/api/v1/notifications", headers=w["tenant_h"][0])).json()
    address = await _address(migrator_engine, w["agency"], w["property"])
    released = [n for n in listed["items"] if n["type"] == "agreement.released"]
    assert [(n["title"], n["link"], n["target_id"]) for n in released] == [
        (f"Your agreement for {address} is ready to sign", "/agreements", str(w["agreement"]))
    ]
