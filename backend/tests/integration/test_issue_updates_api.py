from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient, Response
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.auth.deps import Ctx
from app.evidence.files import incoming_key
from tests.auth_helpers import bearer_for_role
from tests.factories import (
    audit_rows,
    create_evidence,
    create_issue,
    create_membership,
    create_user,
    set_user_erased,
)
from tests.fakes import FakeDocumentStore, FakeIdentityProvider
from tests.image_factory import image_bytes
from tests.integration.test_conversations_api import _exec, _world
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
END_TENANCY = (
    "UPDATE tenancies SET status = 'ended', ended_on = start_date, end_reason = 'other' "
    "WHERE id = :t"
)


async def _issue(engine: AsyncEngine, w: dict[str, Any], **kw: Any) -> UUID:
    return await create_issue(
        engine, w["agency"], w["property"], w["tenant"], tenancy_id=w["tenancy"], **kw
    )


async def post_update(
    client: AsyncClient, issue: UUID, headers: dict[str, str], **body: Any
) -> Response:
    return await client.post(f"/api/v1/issues/{issue}/updates", headers=headers, json=body)


async def _issue_row(engine: AsyncEngine, agency: UUID, issue: UUID) -> dict[str, Any]:
    async with engine.connect() as conn:
        await conn.execute(
            text("SELECT set_config('app.agency_id', :a, false)"), {"a": str(agency)}
        )
        row = (
            await conn.execute(
                text(
                    "SELECT status, priority, handler_user_id, resolved_at, first_response_at, "
                    "last_activity_at FROM issues WHERE id = :i"
                ),
                {"i": issue},
            )
        ).one()
    return dict(row._mapping)


async def test_tenants_comment_and_updaters_move_the_status_with_a_note(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    issue = await _issue(migrator_engine, w)
    before = await _issue_row(migrator_engine, w["agency"], issue)
    r = await post_update(client, issue, w["tenant_h"], body="  Still dripping  ")
    assert r.status_code == 201, r.text
    out = r.json()
    assert (out["kind"], out["body"], out["from_status"], out["to_status"]) == (
        "comment",
        "Still dripping",
        None,
        None,
    )
    assert out["author"] == {"name": "Tom Tenant", "role_label": "Tenant", "is_me": True}
    row = await _issue_row(migrator_engine, w["agency"], issue)
    assert row["first_response_at"] is None  # the reporter's own comment is not a response
    assert row["last_activity_at"] > before["last_activity_at"]
    r = await post_update(client, issue, w["landlord_h"], status="action_being_arranged")
    assert r.status_code == 201, r.text
    out = r.json()
    assert (out["kind"], out["from_status"], out["to_status"], out["body"]) == (
        "status_change",
        "submitted",
        "action_being_arranged",
        "",
    )
    assert out["author"]["role_label"] == "Landlord"
    row = await _issue_row(migrator_engine, w["agency"], issue)
    assert row["status"] == "action_being_arranged" and row["first_response_at"] is not None
    # Steps can be skipped; resolving needs a completion note.
    r = await post_update(client, issue, w["staff"], status="resolved")
    assert r.status_code == 422
    assert r.json()["errors"][0]["msg"] == "Add a note to explain this change"
    r = await post_update(client, issue, w["staff"], status="resolved", body="Washer replaced")
    assert r.status_code == 201
    assert (await _issue_row(migrator_engine, w["agency"], issue))["resolved_at"] is not None
    r = await post_update(client, issue, w["staff"], status="resolved", body="Again")
    assert r.status_code == 409 and r.json()["detail"] == "This issue is already resolved"
    for status in ("submitted", "reopened"):
        r = await post_update(client, issue, w["staff"], status=status, body="x")
        assert r.status_code == 409
        label = {"submitted": "submitted", "reopened": "reopened"}[status]
        assert r.json()["detail"] == f"You cannot move this issue to {label}"
    r = await post_update(client, issue, w["staff"], status="in_progress")
    assert r.status_code == 201
    row = await _issue_row(migrator_engine, w["agency"], issue)
    assert (row["status"], row["resolved_at"]) == ("in_progress", None)
    timeline = await client.get(f"/api/v1/issues/{issue}/updates", headers=w["tenant_h"])
    assert [i["kind"] for i in timeline.json()["items"]] == [
        "reported",
        "comment",
        "status_change",
        "status_change",
        "status_change",
    ]
    audits = await audit_rows(migrator_engine, w["agency"])
    changes = [a for a in audits if a["action"] == "issue.update"]
    assert [(a["metadata"]["kind"], a["metadata"]["to_status"]) for a in changes] == [
        ("comment", None),
        ("status_change", "action_being_arranged"),
        ("status_change", "resolved"),
        ("status_change", "in_progress"),
    ]
    assert set(changes[0]["metadata"]) == {
        "update_id",
        "kind",
        "from_status",
        "to_status",
        "file_count",
    }
    assert "dripping" not in str(audits) and "Washer" not in str(audits)


async def test_who_may_add_to_an_issue(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    issue = await _issue(migrator_engine, w)
    for body, message in (
        ("", "Add a note to explain this change"),
        ("   ", "Add a note to explain this change"),
        ("x" * 5001, "Enter up to 5,000 characters"),
    ):
        r = await post_update(client, issue, w["tenant_h"], body=body)
        assert r.status_code == 422 and r.json()["errors"][0]["msg"] == message
    # Tenants do not change the status.
    r = await post_update(client, issue, w["tenant_h"], status="resolved", body="Fixed it")
    assert r.status_code == 403 and r.json()["detail"] == "You cannot update this issue"
    denied = await audit_rows(migrator_engine, w["agency"], "issue.update")
    assert [(a["outcome"], a["target_id"]) for a in denied] == [("denied", str(issue))]
    r = await post_update(client, issue, w["other_tenant_h"], body="Hi")
    assert r.status_code == 404 and r.json()["detail"] == "issue not found"
    # Property-level issues take updates from updaters only.
    building = await create_issue(migrator_engine, w["agency"], w["property"], w["staff_user"])
    r = await post_update(client, building, w["landlord_h"], body="Roofer booked")
    assert r.status_code == 201
    # An ended tenancy: the tenant reads but cannot add; updaters carry on (spec D22).
    await _exec(migrator_engine, w["agency"], END_TENANCY, t=w["tenancy"])
    r = await post_update(client, issue, w["tenant_h"], body="Hello?")
    assert r.status_code == 409
    assert r.json()["detail"] == "This tenancy is not active, so you cannot add to it"
    r = await client.post(
        f"/api/v1/issues/{issue}/files/presign",
        headers=w["tenant_h"],
        json={"filename": "a.jpg", "size_bytes": 10},
    )
    assert r.status_code == 409
    r = await post_update(client, issue, w["staff"], status="resolved", body="Done at move-out")
    assert r.status_code == 201
    await _exec(
        migrator_engine,
        w["agency"],
        "UPDATE properties SET archived_at = now() WHERE id = :p",
        p=w["property"],
    )
    r = await post_update(client, building, w["staff"], body="Still recorded when archived")
    assert r.status_code == 201


async def test_reopening_a_resolved_issue(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    issue = await _issue(migrator_engine, w, status="resolved")
    open_issue = await _issue(migrator_engine, w)
    url = f"/api/v1/issues/{issue}/reopen"
    r = await client.post(
        f"/api/v1/issues/{open_issue}/reopen", headers=w["tenant_h"], json={"reason": "x"}
    )
    assert r.status_code == 409 and r.json()["detail"] == "Only a resolved issue can be reopened"
    r = await client.post(url, headers=w["tenant_h"], json={"reason": " "})
    assert r.status_code == 422
    assert r.json()["errors"][0]["msg"] == "Add a note to explain this change"
    assert r.json()["errors"][0]["loc"][-1] == "reason"
    r = await client.post(url, headers=w["other_tenant_h"], json={"reason": "Mine too"})
    assert r.status_code == 404
    r = await client.post(url, headers=w["tenant_h"], json={"reason": "It leaks again"})
    assert r.status_code == 201, r.text
    out = r.json()
    assert (out["kind"], out["from_status"], out["to_status"], out["body"]) == (
        "status_change",
        "resolved",
        "reopened",
        "It leaks again",
    )
    row = await _issue_row(migrator_engine, w["agency"], issue)
    assert (row["status"], row["resolved_at"]) == ("reopened", None)
    detail = await client.get(f"/api/v1/issues/{issue}", headers=w["tenant_h"])
    assert detail.json()["can_reopen"] is False
    reopened = await audit_rows(migrator_engine, w["agency"], "issue.reopen")
    assert [(a["outcome"], a["target_id"]) for a in reopened] == [("allowed", str(issue))]
    # Only while the tenancy is active, for tenants.
    resolved_again = await _issue(migrator_engine, w, status="resolved")
    await _exec(migrator_engine, w["agency"], END_TENANCY, t=w["tenancy"])
    r = await client.post(
        f"/api/v1/issues/{resolved_again}/reopen", headers=w["tenant_h"], json={"reason": "x"}
    )
    assert r.status_code == 409
    r = await client.post(
        f"/api/v1/issues/{resolved_again}/reopen", headers=w["staff"], json={"reason": "Not done"}
    )
    assert r.status_code == 201


async def test_priority_and_handler_changes_write_their_own_updates(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    issue = await _issue(migrator_engine, w)
    colleague = await create_user(migrator_engine, sub=f"sub-{uuid4()}", full_name="Cara Colleague")
    await create_membership(migrator_engine, w["agency"], colleague, "agency_staff")
    url = f"/api/v1/issues/{issue}"
    r = await client.patch(url, headers=w["landlord_h"], json={"priority": "urgent"})
    assert r.status_code == 200, r.text
    assert r.json()["priority"] == "urgent" and r.json()["handler_name"] is None
    # Landlords may not assign handlers.
    r = await client.patch(url, headers=w["landlord_h"], json={"handler_user_id": str(colleague)})
    assert r.status_code == 403 and r.json()["detail"] == "You cannot assign handlers here"
    assert (await audit_rows(migrator_engine, w["agency"], "issue.assign"))[0][
        "outcome"
    ] == "denied"
    r = await client.patch(url, headers=w["tenant_h"], json={"priority": "low"})
    assert r.status_code == 403
    for someone in (w["tenant"], w["landlord"], uuid4()):
        r = await client.patch(url, headers=w["staff"], json={"handler_user_id": str(someone)})
        assert r.status_code == 422
        assert r.json()["errors"][0]["msg"] == "Choose someone from your team"
    r = await client.patch(
        url, headers=w["staff"], json={"handler_user_id": str(colleague), "priority": "urgent"}
    )
    assert r.status_code == 200
    assert r.json()["handler_name"] == "Cara Colleague"
    assert r.json()["handler_user_id"] == str(colleague)
    mine = await client.get("/api/v1/issues?handler=me", headers=w["staff"])
    assert mine.json()["items"] == []
    r = await client.patch(url, headers=w["staff"], json={"handler_user_id": None})
    assert r.status_code == 200 and r.json()["handler_name"] is None
    timeline = await client.get(f"{url}/updates", headers=w["tenant_h"])
    kinds = [(i["kind"], i["priority"], i["handler_name"]) for i in timeline.json()["items"]]
    assert kinds == [
        ("reported", None, None),
        ("priority_change", "urgent", None),
        ("handler_change", None, "Cara Colleague"),
        ("handler_change", None, None),
    ]
    # A handler who leaves the team shows as unassigned to the managing side.
    await client.patch(url, headers=w["staff"], json={"handler_user_id": str(colleague)})
    await set_user_erased(migrator_engine, colleague)
    r = await client.get(url, headers=w["staff"])
    assert r.json()["handler_name"] is None


async def test_handlers_lists_the_managing_side(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    admin = await bearer_for_role(issuer, idp, migrator_engine, "agency_admin", w["agency"])
    r = await client.get("/api/v1/handlers?for=issues", headers=w["staff"])
    assert r.status_code == 200
    ids = {h["user_id"] for h in r.json()}
    assert ids == {str(w["staff_user"]), str(admin["user"])}
    r = await client.get("/api/v1/handlers?for=complaints", headers=w["staff"])
    assert {h["user_id"] for h in r.json()} == ids
    for headers in (w["tenant_h"], w["landlord_h"]):
        assert (await client.get("/api/v1/handlers?for=issues", headers=headers)).status_code == 403
    assert (await client.get("/api/v1/handlers?for=tasks", headers=w["staff"])).status_code == 422


async def test_updates_carry_files_and_have_an_hourly_limit(
    app: FastAPI,
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    issue = await _issue(migrator_engine, w)
    r = await client.post(
        f"/api/v1/issues/{issue}/files/presign",
        headers=w["tenant_h"],
        json={"filename": "after.png", "size_bytes": 500},
    )
    assert r.status_code == 200, r.text
    file_id = r.json()["file_id"]
    documents.objects[incoming_key(w["agency"], UUID(file_id))] = image_bytes(20, 20, "PNG")
    assert (
        await client.post(f"/api/v1/evidence/{file_id}/confirm", headers=w["tenant_h"])
    ).status_code == 200
    r = await post_update(client, issue, w["tenant_h"], body="Photo", file_ids=[file_id])
    assert r.status_code == 201 and [f["id"] for f in r.json()["files"]] == [file_id]
    r = await client.post(
        f"/api/v1/issues/{issue}/files/presign",
        headers=w["other_tenant_h"],
        json={"filename": "x.png", "size_bytes": 5},
    )
    assert r.status_code == 404
    # At most 50 files per issue.
    for _ in range(49):
        await create_evidence(
            migrator_engine, w["agency"], w["property"], w["tenant"], issue_id=issue
        )
    extra = await create_evidence(migrator_engine, w["agency"], w["property"], w["tenant"])
    r = await post_update(client, issue, w["tenant_h"], body="One more", file_ids=[str(extra)])
    assert r.status_code == 422
    assert r.json()["errors"][0]["msg"] == "This record already has the maximum of 50 files"
    monkeypatch.setattr(app.state.settings, "case_update_rate_per_hour", 2)
    assert (await post_update(client, issue, w["tenant_h"], body="")).status_code == 422
    assert (await post_update(client, issue, w["tenant_h"], body="a")).status_code == 201
    r = await post_update(client, issue, w["tenant_h"], body="b")
    assert r.status_code == 429 and r.headers["Retry-After"] == "3600"
    assert (await post_update(client, issue, w["staff"], body="c")).status_code == 201


async def test_a_purged_issue_is_frozen_and_left_out_of_the_open_views(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    issue = await _issue(migrator_engine, w, status="resolved")
    other = await _issue(migrator_engine, w)
    stale = await _issue(migrator_engine, w)  # still open when purged
    for i in (issue, stale):
        await _exec(
            migrator_engine,
            w["agency"],
            "UPDATE issues SET purged_at = now(), title = '', description = '' WHERE id = :i",
            i=i,
        )
    gone = "This issue is no longer available"
    for r in (
        await post_update(client, issue, w["staff"], body="Tidy up"),
        await post_update(client, issue, w["staff"], status="in_progress"),
        await client.post(
            f"/api/v1/issues/{issue}/reopen", headers=w["tenant_h"], json={"reason": "Again"}
        ),
        await client.patch(
            f"/api/v1/issues/{issue}", headers=w["staff"], json={"priority": "high"}
        ),
        await client.post(
            f"/api/v1/issues/{issue}/files/presign",
            headers=w["staff"],
            json={"filename": "a.png", "size_bytes": 100},
        ),
    ):
        assert r.status_code == 409, r.text
        assert r.json()["detail"] == gone
    detail = (await client.get(f"/api/v1/issues/{issue}", headers=w["staff"])).json()
    assert detail["can_comment"] is False and detail["can_update"] is False
    assert detail["can_reopen"] is False and detail["allowed_statuses"] == []
    # Purged issues stay listed, but are not open work.
    listed = (await client.get("/api/v1/issues", headers=w["staff"])).json()["items"]
    assert issue in {UUID(i["id"]) for i in listed}
    open_ids = {
        UUID(i["id"])
        for i in (await client.get("/api/v1/issues?open=true", headers=w["staff"])).json()["items"]
    }
    assert other in open_ids and stale not in open_ids
    listed_ids = {UUID(i["id"]) for i in listed}
    assert stale in listed_ids
    summary = (await client.get("/api/v1/issues/summary", headers=w["staff"])).json()
    all_open = (await client.get("/api/v1/issues?open=true&limit=100", headers=w["staff"])).json()
    assert sum(summary["open_by_status"].values()) == len(all_open["items"])


async def test_asking_for_handlers_you_cannot_assign_is_audited(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    original = Ctx.has
    monkeypatch.setattr(Ctx, "has", lambda self, p: p != "complaints.manage" and original(self, p))
    r = await client.get("/api/v1/handlers?for=complaints", headers=w["staff"])
    assert r.status_code == 403 and r.json()["detail"] == "You cannot assign handlers here"
    rows = [
        a
        for a in await audit_rows(migrator_engine, w["agency"], "handlers.list")
        if a["actor_user_id"] == w["staff_user"]
    ]
    assert [(a["outcome"], a["target_type"], a["target_id"]) for a in rows] == [
        ("denied", "handlers", None)
    ]
