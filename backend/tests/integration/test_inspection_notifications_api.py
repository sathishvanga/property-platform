from datetime import timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from app.viewings.rules import london_today
from tests.factories import (
    create_inspection,
    create_issue,
    observation,
    room,
)
from tests.fakes import FakeEmailSender, FakeIdentityProvider
from tests.integration.test_case_notifications_api import _emailed, _entries, _world_with_admin
from tests.integration.test_conversations_api import _exec
from tests.integration.test_inspections_api import _inspection, visit
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
TODAY = london_today()
REPLY_LINE = "You can reply in the app to say whether this time suits you."


def _types(entries: dict[str, set[UUID]], *types: str) -> dict[str, set[UUID]]:
    return {t: entries.get(t, set()) for t in types}


async def test_visit_notifications_reach_the_right_people_and_say_nothing_private(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    outbox: FakeEmailSender,
) -> None:
    w = await _world_with_admin(issuer, idp, migrator_engine)
    out = await _inspection(client, w, notice_message="Secret: key under the mat")
    inspection = UUID(out["id"])
    reference = out["reference"]
    entries = await _entries(migrator_engine, inspection)
    assert entries == {"inspection.proposed": {w["tenant"], w["landlord"]}}  # never the actor
    mails = {m.to: m for m in outbox.of_type("inspection.proposed")}
    assert len(mails) == 2
    tenant_mail = next(m for m in mails.values() if REPLY_LINE in m.text)
    address = tenant_mail.subject.split(" to ", 1)[1].rsplit(" has been", 1)[0]
    assert tenant_mail.subject == (
        f"An inspection visit to {address} has been proposed ({reference})"
    )
    assert tenant_mail.text == (
        f"{tenant_mail.subject}.\n\n{REPLY_LINE}\n\n"
        f"Sign in to see it: http://test/inspections/{inspection}\n"
    )
    assert sum(REPLY_LINE in m.text for m in mails.values()) == 1  # the landlord cannot reply
    later = (TODAY + timedelta(days=9)).isoformat()
    sent = str(outbox.sent)
    assert (
        "Secret" not in sent
        and "10:00" not in sent
        and (TODAY + timedelta(days=7)).isoformat() not in sent
    )

    r = await client.post(
        f"/api/v1/inspections/{inspection}/schedule", headers=w["staff"], json={"planned_on": later}
    )
    assert r.status_code == 200, r.text
    entries = await _entries(migrator_engine, inspection)
    assert entries["inspection.rescheduled"] == {w["tenant"], w["landlord"]}
    assert later not in str(outbox.sent)

    # Replies email the scheduler only, once while unread; landlords see them in-app.
    url = f"/api/v1/inspections/{inspection}/response"
    for body in (
        {"response": "suits"},
        {"response": "another_time", "note": "Private: I work nights"},
    ):
        r = await client.post(url, headers=w["tenant_h"], json=body)
        assert r.status_code == 201, r.text
    entries = await _entries(migrator_engine, inspection)
    assert entries["inspection.reply"] == {w["staff_user"], w["landlord"]}  # not the admin
    assert await _emailed(migrator_engine, inspection, "inspection.reply") == [w["staff_user"]]
    assert "nights" not in str(outbox.sent)
    reply_mail = outbox.of_type("inspection.reply")[0]
    assert reply_mail.subject == f"The tenant has replied about inspection {reference} at {address}"

    r = await client.post(
        f"/api/v1/inspections/{inspection}/cancel", headers=w["staff"], json={"reason": "Ill"}
    )
    assert r.status_code == 200
    assert (await _entries(migrator_engine, inspection))["inspection.cancelled"] == {
        w["tenant"],
        w["landlord"],
    }
    assert " Ill" not in str(outbox.sent)

    # A visit that already took place notifies nobody.
    before = len(outbox.sent)
    past = await client.post(
        "/api/v1/inspections",
        headers=w["staff"],
        json=visit(w["property"], planned_on=(TODAY - timedelta(days=2)).isoformat()),
    )
    assert past.status_code == 201, past.text
    assert await _entries(migrator_engine, UUID(past.json()["id"])) == {}
    assert len(outbox.sent) == before


async def test_requests_tell_the_managing_side_and_a_decline_tells_only_the_requester(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    outbox: FakeEmailSender,
) -> None:
    w = await _world_with_admin(issuer, idp, migrator_engine)
    r = await client.post(
        "/api/v1/inspections",
        headers=w["landlord_h"],
        json={
            "property_id": str(w["property"]),
            "tenancy_id": str(w["tenancy"]),
            "purpose": "routine",
            "request_note": "Worried about damp",
        },
    )
    assert r.status_code == 201, r.text
    request = UUID(r.json()["id"])
    entries = await _entries(migrator_engine, request)
    assert entries == {"inspection.requested": {w["staff_user"], w["admin"]}}  # never tenants
    assert len(outbox.of_type("inspection.requested")) == 2
    assert "damp" not in str(outbox.sent)
    r = await client.post(
        f"/api/v1/inspections/{request}/decline", headers=w["staff"], json={"reason": "Recent"}
    )
    assert r.status_code == 200, r.text
    assert (await _entries(migrator_engine, request))["inspection.cancelled"] == {w["landlord"]}

    # The responsible manager falls back to every manager once the scheduler has no access.
    scheduled = await create_inspection(
        migrator_engine,
        w["agency"],
        w["property"],
        w["admin"],
        tenancy_id=w["tenancy"],
        planned_on=TODAY + timedelta(days=3),
    )
    await _exec(
        migrator_engine,
        w["agency"],
        "UPDATE memberships SET status = 'removed' WHERE user_id = :u AND agency_id = :a",
        u=w["admin"],
        a=w["agency"],
    )
    r = await client.post(
        f"/api/v1/inspections/{scheduled}/response",
        headers=w["tenant_h"],
        json={"response": "suits"},
    )
    assert r.status_code == 201
    entries = await _entries(migrator_engine, scheduled)
    assert entries["inspection.reply"] == {w["staff_user"], w["landlord"]}


async def test_missed_visits_tell_landlords_in_app_only(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    outbox: FakeEmailSender,
) -> None:
    w = await _world_with_admin(issuer, idp, migrator_engine)
    inspection = await create_inspection(
        migrator_engine,
        w["agency"],
        w["property"],
        w["staff_user"],
        tenancy_id=w["tenancy"],
        planned_on=TODAY - timedelta(days=1),
    )
    r = await client.post(
        f"/api/v1/inspections/{inspection}/missed", headers=w["staff"], json={"reason": "No key"}
    )
    assert r.status_code == 200, r.text
    assert await _entries(migrator_engine, inspection) == {"inspection.missed": {w["landlord"]}}
    assert outbox.of_type("inspection.missed") == []


async def test_report_notifications_follow_the_audiences(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    outbox: FakeEmailSender,
) -> None:
    w = await _world_with_admin(issuer, idp, migrator_engine)
    agency = w["agency"]
    inspection = await create_inspection(
        migrator_engine,
        agency,
        w["property"],
        w["admin"],
        tenancy_id=w["tenancy"],
        planned_on=TODAY - timedelta(days=1),
    )
    url = f"/api/v1/inspections/{inspection}"
    body = {
        "revision": 0,
        "conducted_on": (TODAY - timedelta(days=1)).isoformat(),
        "content": {"rooms": [room(observations=[observation("Mould in the corner")])]},
    }
    r = await client.put(f"{url}/draft", headers=w["staff"], json=body)
    assert r.status_code == 200, r.text
    r = await client.post(
        f"{url}/reports", headers=w["staff"], json={"revision": 1, "share_with_tenants": True}
    )
    assert r.status_code == 201, r.text
    entries = await _entries(migrator_engine, inspection)
    assert _types(entries, "inspection.report_published", "inspection.report_shared") == {
        "inspection.report_published": {w["landlord"]},
        "inspection.report_shared": {w["tenant"]},
    }
    assert "Mould" not in str(outbox.sent)
    # Version 2 is not shared until asked; sharing tells the tenants again.
    r = await client.post(
        f"{url}/reports", headers=w["staff"], json={"revision": 1, "change_note": "Typo"}
    )
    assert r.status_code == 201
    r = await client.post(f"{url}/reports/2/share", headers=w["staff"])
    assert r.status_code == 200
    assert len(outbox.of_type("inspection.report_shared")) == 2
    assert len(outbox.of_type("inspection.report_published")) == 2

    # An acknowledgement tells the publisher in-app only, and only the first time.
    for _ in range(2):
        r = await client.post(f"{url}/reports/2/acknowledge", headers=w["landlord_h"])
        assert r.status_code in (200, 201)
    entries = await _entries(migrator_engine, inspection)
    assert entries["inspection.acknowledged"] == {w["staff_user"]}
    assert outbox.of_type("inspection.acknowledged") == []

    # Comments: tenants reach the publisher and landlords; landlords never reach tenants.
    await client.patch(url, headers=w["staff"], json={"tenant_comments_enabled": True})

    async def recipients(headers: dict[str, str], **extra: Any) -> set[UUID]:
        await _exec(
            migrator_engine,
            agency,
            "DELETE FROM notifications WHERE type = 'inspection.comment' AND target_id = :i",
            i=inspection,
        )
        r = await client.post(f"{url}/comments", headers=headers, json={"body": "Hi"} | extra)
        assert r.status_code == 201, r.text
        return (await _entries(migrator_engine, inspection)).get("inspection.comment", set())

    assert await recipients(w["tenant_h"]) == {w["staff_user"], w["landlord"]}
    assert await recipients(w["landlord_h"], audience="everyone") == {w["staff_user"]}
    assert await recipients(w["staff"]) == {w["landlord"]}
    assert await recipients(w["staff"], audience="everyone") == {w["landlord"], w["tenant"]}


async def test_comments_on_an_unplanned_inspection_never_reach_tenants(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    outbox: FakeEmailSender,
) -> None:
    w = await _world_with_admin(issuer, idp, migrator_engine)
    for decline in (False, True):
        r = await client.post(
            "/api/v1/inspections",
            headers=w["landlord_h"],
            json={
                "property_id": str(w["property"]),
                "tenancy_id": str(w["tenancy"]),
                "purpose": "routine",
            },
        )
        assert r.status_code == 201, r.text
        inspection = UUID(r.json()["id"])
        url = f"/api/v1/inspections/{inspection}"
        if decline:
            r = await client.post(f"{url}/decline", headers=w["staff"], json={"reason": "Recent"})
            assert r.status_code == 200, r.text
        before = len(outbox.of_type("inspection.comment"))
        r = await client.post(
            f"{url}/comments", headers=w["staff"], json={"body": "Hi", "audience": "everyone"}
        )
        assert r.status_code == 201, r.text
        entries = await _entries(migrator_engine, inspection)
        assert entries["inspection.comment"] == {w["landlord"]}
        assert await _emailed(migrator_engine, inspection, "inspection.comment") == [w["landlord"]]
        assert len(outbox.of_type("inspection.comment")) == before + 1


async def test_comment_emails_follow_the_read_to_unread_rule(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    outbox: FakeEmailSender,
) -> None:
    w = await _world_with_admin(issuer, idp, migrator_engine)
    inspection = await create_inspection(
        migrator_engine, w["agency"], w["property"], w["staff_user"], status="completed"
    )
    for body in ("First", "Second"):
        r = await client.post(
            f"/api/v1/inspections/{inspection}/comments", headers=w["staff"], json={"body": body}
        )
        assert r.status_code == 201
    assert await _emailed(migrator_engine, inspection, "inspection.comment") == [w["landlord"]]


async def test_inspection_preferences_and_purged_targets(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    outbox: FakeEmailSender,
) -> None:
    w = await _world_with_admin(issuer, idp, migrator_engine)
    prefs = await client.get("/api/v1/me/notification-preferences", headers=w["tenant_h"])
    assert prefs.status_code == 200, prefs.text
    assert prefs.json()["categories"][-1] == {"category": "inspections", "email_enabled": True}
    r = await client.put(
        "/api/v1/me/notification-preferences",
        headers=w["tenant_h"],
        json={"categories": [{"category": "inspections", "email_enabled": False}]},
    )
    assert r.status_code == 200
    out = await _inspection(client, w)
    assert len(outbox.of_type("inspection.proposed")) == 1  # the landlord only
    titles = (await client.get("/api/v1/notifications", headers=w["tenant_h"])).json()["items"]
    assert titles[0]["title"].startswith("An inspection visit to ")
    assert titles[0]["link"] == f"/inspections/{out['id']}"
    assert titles[0]["category"] == "inspections"

    # A purged inspection or issue shows the "gone" title and has no link.
    issue = await create_issue(
        migrator_engine, w["agency"], w["property"], w["tenant"], tenancy_id=w["tenancy"]
    )
    await _exec(
        migrator_engine,
        w["agency"],
        "INSERT INTO notifications (agency_id, recipient_user_id, type, category, target_type,"
        " target_id) VALUES (:a, :u, 'issue.updated', 'issues', 'issue', :i)",
        a=w["agency"],
        u=w["tenant"],
        i=issue,
    )
    for purge, target in (
        ("inspections SET notice_message = ''", out["id"]),
        ("issues SET title = '', description = ''", issue),
    ):
        await _exec(
            migrator_engine,
            w["agency"],
            f"UPDATE {purge}, purged_at = now() WHERE id = :i",  # noqa: S608
            i=target,
        )
    items = (await client.get("/api/v1/notifications", headers=w["tenant_h"])).json()["items"]
    assert {(i["title"], i["link"]) for i in items} == {("This item is no longer available", None)}
