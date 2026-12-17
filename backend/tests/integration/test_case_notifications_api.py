from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import bearer_for_role
from tests.factories import create_complaint, create_issue, create_membership, create_user
from tests.fakes import FakeEmailSender, FakeIdentityProvider
from tests.integration.test_complaints_api import _co_tenant
from tests.integration.test_conversations_api import _world
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration


async def _entries(engine: AsyncEngine, target: UUID) -> dict[str, set[UUID]]:
    """Recipients per notification type for one target."""
    async with engine.connect() as conn:
        rows = (
            await conn.execute(
                text("SELECT type, recipient_user_id FROM notifications WHERE target_id = :t"),
                {"t": target},
            )
        ).all()
    out: dict[str, set[UUID]] = {}
    for type_, user in rows:
        out.setdefault(type_, set()).add(user)
    return out


async def _emailed(engine: AsyncEngine, target: UUID, type_: str) -> list[UUID]:
    async with engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT n.recipient_user_id FROM notifications n JOIN notification_log l "
                "ON l.notification_id = n.id WHERE n.target_id = :t AND n.type = :y "
                "AND l.status = 'sent' ORDER BY l.created_at"
            ),
            {"t": target, "y": type_},
        )
        return list(rows.scalars())


async def _world_with_admin(
    issuer: FakeIssuer, idp: FakeIdentityProvider, engine: AsyncEngine
) -> dict[str, Any]:
    w = await _world(issuer, idp, engine)
    admin = await bearer_for_role(issuer, idp, engine, "agency_admin", w["agency"])
    return w | {"admin": admin["user"], "admin_h": admin["headers"]}


async def test_issue_notifications_reach_the_right_people(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    outbox: FakeEmailSender,
) -> None:
    w = await _world_with_admin(issuer, idp, migrator_engine)
    r = await client.post(
        "/api/v1/issues",
        headers=w["tenant_h"],
        json={
            "tenancy_id": str(w["tenancy"]),
            "category": "heating",
            "title": "No hot water",
            "description": "Secret details about the flat",
        },
    )
    assert r.status_code == 201, r.text
    issue = UUID(r.json()["id"])
    managers = {w["staff_user"], w["admin"]}
    entries = await _entries(migrator_engine, issue)
    assert entries == {"issue.reported": managers | {w["landlord"]}}  # never the reporter
    emails = outbox.of_type("issue.reported")
    assert len(emails) == 3
    address = emails[0].subject.split(" at ", 1)[1]
    assert emails[0].subject == f"New issue ISS-00001 at {address}"
    assert emails[0].text == (
        f"New issue ISS-00001 at {address}.\n\n" f"Sign in to see it: http://test/issues/{issue}\n"
    )
    assert "hot water" not in str(outbox.sent) and "Secret" not in str(outbox.sent)
    # With no handler and no managing-side writer, every manager follows the issue.
    r = await client.post(
        f"/api/v1/issues/{issue}/updates", headers=w["tenant_h"], json={"body": "Any news?"}
    )
    assert r.status_code == 201
    entries = await _entries(migrator_engine, issue)
    assert entries["issue.updated"] == managers | {w["landlord"]}
    # Once the staff member writes, only they follow on the managing side.
    r = await client.post(
        f"/api/v1/issues/{issue}/updates",
        headers=w["staff"],
        json={"status": "action_being_arranged", "body": "Engineer booked"},
    )
    assert r.status_code == 201
    entries = await _entries(migrator_engine, issue)
    assert entries["issue.status_changed"] == {w["tenant"], w["landlord"]}
    status_mail = outbox.of_type("issue.status_changed")[0]
    assert "It is now: action being arranged.\n\n" in status_mail.text
    assert "Engineer" not in status_mail.text
    # Comments email only people with nothing unread for the issue (the read-to-unread rule).
    for body in ("First", "Second"):
        r = await client.post(
            f"/api/v1/issues/{issue}/updates", headers=w["tenant_h"], json={"body": body}
        )
        assert r.status_code == 201
    assert (await _emailed(migrator_engine, issue, "issue.updated")).count(w["staff_user"]) == 1
    # Assignment tells the new handler.
    r = await client.patch(
        f"/api/v1/issues/{issue}", headers=w["staff"], json={"handler_user_id": str(w["admin"])}
    )
    assert r.status_code == 200
    assert (await _entries(migrator_engine, issue))["issue.assigned"] == {w["admin"]}
    assert len(outbox.of_type("issue.assigned")) == 1
    # Priority changes notify nobody.
    before = len(outbox.sent)
    r = await client.patch(f"/api/v1/issues/{issue}", headers=w["staff"], json={"priority": "high"})
    assert r.status_code == 200 and len(outbox.sent) == before


async def test_issues_recorded_by_the_managing_side_tell_the_tenants(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    w = await _world_with_admin(issuer, idp, migrator_engine)
    r = await client.post(
        "/api/v1/issues",
        headers=w["staff"],
        json={
            "tenancy_id": str(w["tenancy"]),
            "category": "pests",
            "title": "Mice",
            "description": "Reported by phone",
        },
    )
    issue = UUID(r.json()["id"])
    assert (await _entries(migrator_engine, issue))["issue.reported"] == {
        w["admin"],
        w["landlord"],
        w["tenant"],
    }
    # The centre shows the reference and the address, and links to the issue.
    r = await client.get("/api/v1/notifications", headers=w["tenant_h"])
    item = r.json()["items"][0]
    assert item["category"] == "issues" and item["target_type"] == "issue"
    assert item["title"].startswith("New issue ISS-00001 at ")
    assert item["link"] == f"/issues/{issue}"


async def test_complaint_notifications_respect_confidentiality(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    outbox: FakeEmailSender,
) -> None:
    w = await _world_with_admin(issuer, idp, migrator_engine)
    co_user, _ = await _co_tenant(issuer, idp, migrator_engine, w)
    r = await client.post(
        "/api/v1/complaints",
        headers=w["tenant_h"],
        json={
            "tenancy_id": str(w["tenancy"]),
            "category": "staff_conduct",
            "title": "Rude visit",
            "description": "Private account of the visit",
        },
    )
    assert r.status_code == 201, r.text
    complaint = UUID(r.json()["id"])
    managers = {w["staff_user"], w["admin"]}
    assert await _entries(migrator_engine, complaint) == {
        "complaint.submitted": managers | {w["landlord"]}
    }
    mail = outbox.of_type("complaint.submitted")[0]
    assert mail.subject.startswith("New complaint CMP-00001 about ")
    assert f"/complaints/{complaint}" in mail.text and "Rude" not in mail.text
    url = f"/api/v1/complaints/{complaint}"
    # Internal notes reach only the handler, in-app.
    await client.patch(url, headers=w["admin_h"], json={"handler_user_id": str(w["staff_user"])})
    assert (await _entries(migrator_engine, complaint))["complaint.assigned"] == {w["staff_user"]}
    sent = len(outbox.sent)
    await client.post(
        f"{url}/updates", headers=w["admin_h"], json={"kind": "internal_note", "body": "Hmm"}
    )
    assert (await _entries(migrator_engine, complaint))["complaint.internal_note"] == {
        w["staff_user"]
    }
    assert len(outbox.sent) == sent
    # Shared responses, status and deadline changes tell the complainant only.
    await client.post(f"{url}/updates", headers=w["staff"], json={"kind": "response", "body": "x"})
    await client.post(f"{url}/status", headers=w["staff"], json={"status": "acknowledged"})
    await client.patch(url, headers=w["staff"], json={"response_due_on": "2027-01-31"})
    entries = await _entries(migrator_engine, complaint)
    assert entries["complaint.updated"] == {w["tenant"]}
    # Read-to-unread: one email for three unread updates.
    assert await _emailed(migrator_engine, complaint, "complaint.updated") == [w["tenant"]]
    # The complainant's comment goes to the handler.
    await client.post(
        f"{url}/updates", headers=w["tenant_h"], json={"kind": "comment", "body": "y"}
    )
    assert (await _entries(migrator_engine, complaint))["complaint.comment"] == {w["staff_user"]}
    # Closing tells the complainant and the landlords; co-tenants never hear anything.
    await client.post(
        f"{url}/close",
        headers=w["staff"],
        json={"outcome": "not_upheld", "final_response": "We found no fault"},
    )
    entries = await _entries(migrator_engine, complaint)
    assert entries["complaint.closed"] == {w["tenant"], w["landlord"]}
    assert all(co_user not in users for users in entries.values())
    assert all(w["landlord"] not in entries[t] for t in ("complaint.updated", "complaint.comment"))
    assert "found no fault" not in str(outbox.sent) and "not_upheld" not in str(outbox.sent)


async def test_unassigned_complaint_comments_reach_every_manager(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    w = await _world_with_admin(issuer, idp, migrator_engine)
    complaint = await create_complaint(
        migrator_engine, w["agency"], w["property"], w["tenancy"], w["tenant"]
    )
    r = await client.post(
        f"/api/v1/complaints/{complaint}/updates",
        headers=w["tenant_h"],
        json={"kind": "comment", "body": "Hello"},
    )
    assert r.status_code == 201
    entries = await _entries(migrator_engine, complaint)
    assert entries == {"complaint.comment": {w["staff_user"], w["admin"]}}
    r = await client.get("/api/v1/notifications", headers=w["staff"])
    assert r.json()["items"][0]["title"] == "The tenant has added to complaint CMP-00001"


async def test_issue_handlers_who_left_do_not_follow(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    w = await _world_with_admin(issuer, idp, migrator_engine)
    former = await create_user(migrator_engine, sub=f"sub-{uuid4()}")
    await create_membership(migrator_engine, w["agency"], former, "agency_staff", "removed")
    issue = await create_issue(
        migrator_engine,
        w["agency"],
        w["property"],
        w["tenant"],
        tenancy_id=w["tenancy"],
        handler_user_id=former,
    )
    r = await client.post(
        f"/api/v1/issues/{issue}/updates", headers=w["tenant_h"], json={"body": "Hello"}
    )
    assert r.status_code == 201
    assert (await _entries(migrator_engine, issue))["issue.updated"] == {
        w["staff_user"],
        w["admin"],
        w["landlord"],
    }


async def test_internal_notes_do_not_follow_a_handler_who_left(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    w = await _world_with_admin(issuer, idp, migrator_engine)
    former = await create_user(migrator_engine, sub=f"sub-{uuid4()}")
    await create_membership(migrator_engine, w["agency"], former, "agency_staff", "removed")
    complaint = await create_complaint(
        migrator_engine,
        w["agency"],
        w["property"],
        w["tenancy"],
        w["tenant"],
        handler_user_id=former,
    )
    r = await client.post(
        f"/api/v1/complaints/{complaint}/updates",
        headers=w["admin_h"],
        json={"kind": "internal_note", "body": "Hmm"},
    )
    assert r.status_code == 201, r.text
    assert "complaint.internal_note" not in await _entries(migrator_engine, complaint)
