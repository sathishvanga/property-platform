import dataclasses
from datetime import date, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient, Response
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.complaints import service
from app.evidence.files import incoming_key
from tests.factories import (
    audit_rows,
    create_complaint,
    create_evidence,
    create_membership,
    create_user,
)
from tests.fakes import FakeDocumentStore, FakeIdentityProvider
from tests.integration.test_complaints_api import END_TENANCY, _co_tenant
from tests.integration.test_conversations_api import _exec, _world
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration


async def _complaint(engine: AsyncEngine, w: dict[str, Any], **kw: Any) -> UUID:
    return await create_complaint(
        engine, w["agency"], w["property"], w["tenancy"], w["tenant"], **kw
    )


async def post_update(
    client: AsyncClient, complaint: UUID, headers: dict[str, str], kind: str, **body: Any
) -> Response:
    return await client.post(
        f"/api/v1/complaints/{complaint}/updates",
        headers=headers,
        json={"kind": kind, "body": "Text", **body},
    )


async def _row(engine: AsyncEngine, agency: UUID, complaint: UUID) -> dict[str, Any]:
    async with engine.connect() as conn:
        await conn.execute(
            text("SELECT set_config('app.agency_id', :a, false)"), {"a": str(agency)}
        )
        row = (
            await conn.execute(
                text(
                    "SELECT status, escalated_at, outcome, closed_at, handler_user_id, "
                    "response_due_on FROM complaints WHERE id = :c"
                ),
                {"c": complaint},
            )
        ).one()
    return dict(row._mapping)


async def test_responses_notes_and_comments(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    complaint = await _complaint(migrator_engine, w)
    _, co_h = await _co_tenant(issuer, idp, migrator_engine, w)
    r = await post_update(client, complaint, w["staff"], "response", body=" We are sorry ")
    assert r.status_code == 201, r.text
    assert (r.json()["kind"], r.json()["visibility"], r.json()["body"]) == (
        "response",
        "shared",
        "We are sorry",
    )
    r = await post_update(client, complaint, w["staff"], "internal_note", body="Call landlord")
    assert r.status_code == 201 and r.json()["visibility"] == "internal"
    r = await post_update(client, complaint, w["tenant_h"], "comment", body="Thank you")
    assert r.status_code == 201 and r.json()["author"]["is_me"] is True
    # Each side writes only its own kinds.
    for kind in ("response", "internal_note"):
        r = await post_update(client, complaint, w["tenant_h"], kind)
        assert r.status_code == 403 and r.json()["detail"] == "You cannot add to this complaint"
    r = await post_update(client, complaint, w["staff"], "comment")
    assert r.status_code == 403
    r = await post_update(client, complaint, w["landlord_h"], "comment")
    assert r.status_code == 403
    assert r.json()["detail"] == "You can see a summary of this complaint only"
    assert (await post_update(client, complaint, co_h, "comment")).status_code == 404
    for body, message in (
        ("", "Add a note to explain this change"),
        ("x" * 5001, "Enter up to 5,000 characters"),
    ):
        r = await post_update(client, complaint, w["tenant_h"], "comment", body=body)
        assert r.status_code == 422 and r.json()["errors"][0]["msg"] == message
    timeline = await client.get(f"/api/v1/complaints/{complaint}/updates", headers=w["tenant_h"])
    assert [i["kind"] for i in timeline.json()["items"]] == ["submitted", "response", "comment"]
    audits = await audit_rows(migrator_engine, w["agency"], "complaint.update")
    allowed = [a["metadata"] for a in audits if a["outcome"] == "allowed"]
    assert [(m["kind"], m["visibility"], m["file_count"]) for m in allowed] == [
        ("response", "shared", 0),
        ("internal_note", "internal", 0),
        ("comment", "shared", 0),
    ]
    assert "sorry" not in str(audits) and "landlord" not in str(audits).lower()
    # After the tenancy ends the complainant can still comment (spec 6.2).
    await _exec(migrator_engine, w["agency"], END_TENANCY, t=w["tenancy"])
    r = await post_update(client, complaint, w["tenant_h"], "comment", body="Still waiting")
    assert r.status_code == 201


async def test_the_status_moves_forward_only_and_escalation_needs_a_reason(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    complaint = await _complaint(migrator_engine, w)
    url = f"/api/v1/complaints/{complaint}/status"
    r = await client.post(url, headers=w["staff"], json={"status": "acknowledged"})
    assert r.status_code == 201, r.text
    assert (r.json()["from_status"], r.json()["to_status"], r.json()["visibility"]) == (
        "submitted",
        "acknowledged",
        "shared",
    )
    r = await client.post(url, headers=w["staff"], json={"status": "acknowledged"})
    assert r.status_code == 409
    assert r.json()["detail"] == "You cannot move this complaint to acknowledged"
    r = await client.post(url, headers=w["staff"], json={"status": "under_investigation"})
    assert r.status_code == 201
    r = await client.post(url, headers=w["staff"], json={"status": "acknowledged"})
    assert r.status_code == 409
    r = await client.post(url, headers=w["staff"], json={"status": "escalated"})
    assert r.status_code == 422
    assert r.json()["errors"][0]["msg"] == "Add a note to explain this change"
    r = await client.post(
        url, headers=w["staff"], json={"status": "escalated", "note": "Sent to redress scheme"}
    )
    assert r.status_code == 201 and r.json()["body"] == "Sent to redress scheme"
    row = await _row(migrator_engine, w["agency"], complaint)
    assert row["status"] == "escalated" and row["escalated_at"] is not None
    r = await client.post(url, headers=w["staff"], json={"status": "escalated", "note": "x"})
    assert r.status_code == 409
    assert r.json()["detail"] == "You cannot move this complaint to escalated"
    for headers in (w["tenant_h"], w["landlord_h"]):
        r = await client.post(url, headers=headers, json={"status": "acknowledged"})
        assert r.status_code == 403
    r = await client.post(url, headers=w["staff"], json={"status": "closed"})
    assert r.status_code == 422  # closing has its own route


async def test_handler_and_deadline(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    received = date(2026, 12, 1)
    complaint = await _complaint(migrator_engine, w, received_on=received)
    colleague = await create_user(migrator_engine, sub=f"sub-{uuid4()}", full_name="Cara Colleague")
    await create_membership(migrator_engine, w["agency"], colleague, "agency_staff")
    url = f"/api/v1/complaints/{complaint}"
    r = await client.patch(
        url,
        headers=w["staff"],
        json={"handler_user_id": str(colleague), "response_due_on": "2026-12-29"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["handler_name"] == "Cara Colleague"
    assert r.json()["response_due_on"] == "2026-12-29"
    r = await client.patch(
        url, headers=w["staff"], json={"response_due_on": str(received - timedelta(days=1))}
    )
    assert r.status_code == 422
    assert (
        r.json()["errors"][0]["msg"]
        == "The response deadline must be on or after the date received"
    )
    r = await client.patch(url, headers=w["staff"], json={"handler_user_id": str(w["landlord"])})
    assert r.status_code == 422
    assert r.json()["errors"][0]["msg"] == "Choose someone from your team"
    r = await client.patch(url, headers=w["staff"], json={"response_due_on": None})
    assert r.status_code == 200 and r.json()["response_due_on"] is None
    assert (
        await client.patch(url, headers=w["tenant_h"], json={"response_due_on": None})
    ).status_code == 403
    # The complainant sees deadline changes, never handler changes.
    staff = await client.get(f"{url}/updates", headers=w["staff"])
    assert [(i["kind"], i["visibility"]) for i in staff.json()["items"]] == [
        ("submitted", "shared"),
        ("deadline_change", "shared"),
        ("handler_change", "internal"),
        ("deadline_change", "shared"),
    ]
    tenant = await client.get(f"{url}/updates", headers=w["tenant_h"])
    assert [i["kind"] for i in tenant.json()["items"]] == [
        "submitted",
        "deadline_change",
        "deadline_change",
    ]
    assert "Cara" not in tenant.text
    detail = await client.get(url, headers=w["tenant_h"])
    assert detail.json()["handler_name"] is None and "Cara" not in detail.text


async def test_closing_records_the_outcome_and_freezes_the_complaint(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    complaint = await _complaint(migrator_engine, w, status="acknowledged")
    url = f"/api/v1/complaints/{complaint}"
    final = {"outcome": "partly_upheld", "final_response": "We have changed our process."}
    for body, field, message in (
        ({"final_response": "x"}, "outcome", "Choose an outcome"),
        ({"outcome": "maybe", "final_response": "x"}, "outcome", "Choose an outcome"),
        (
            {"outcome": "upheld", "final_response": " "},
            "final_response",
            "Add a note to explain this change",
        ),
    ):
        r = await client.post(f"{url}/close", headers=w["staff"], json=body)
        assert r.status_code == 422 and r.json()["errors"][0]["msg"] == message
        assert r.json()["errors"][0]["loc"][-1] == field
    assert (await client.post(f"{url}/close", headers=w["tenant_h"], json=final)).status_code == 403
    r = await client.post(f"{url}/close", headers=w["staff"], json=final)
    assert r.status_code == 200, r.text
    out = r.json()
    assert (out["status"], out["outcome"], out["can_manage"]) == ("closed", "partly_upheld", False)
    assert out["closed_at"] is not None
    timeline = await client.get(f"{url}/updates", headers=w["tenant_h"])
    last = timeline.json()["items"][-1]
    assert (last["kind"], last["from_status"], last["to_status"], last["outcome"]) == (
        "closed",
        "acknowledged",
        "closed",
        "partly_upheld",
    )
    assert last["body"] == "We have changed our process."
    # Nothing changes once closed.
    attempts = [
        ("post", f"{url}/close", final),
        ("post", f"{url}/status", {"status": "escalated", "note": "x"}),
        ("patch", url, {"response_due_on": None}),
        ("post", f"{url}/updates", {"kind": "response", "body": "x"}),
        ("post", f"{url}/files/presign", {"filename": "a.pdf", "size_bytes": 1}),
    ]
    for method, path, body in attempts:
        r = await client.request(method.upper(), path, headers=w["staff"], json=body)
        assert r.status_code == 409 and r.json()["detail"] == "This complaint is closed", path
    r = await post_update(client, complaint, w["tenant_h"], "comment")
    assert r.status_code == 409
    detail = await client.get(url, headers=w["tenant_h"])
    assert detail.json()["can_comment"] is False
    closes = await audit_rows(migrator_engine, w["agency"], "complaint.close")
    assert [c["metadata"] for c in closes] == [{"outcome": "partly_upheld"}]


async def test_the_complainant_sees_the_managing_role_not_the_staff_name(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    complaint = await _complaint(migrator_engine, w)
    assert (await post_update(client, complaint, w["staff"], "response")).status_code == 201
    assert (await post_update(client, complaint, w["tenant_h"], "comment")).status_code == 201
    url = f"/api/v1/complaints/{complaint}/updates"
    staff_items = (await client.get(url, headers=w["staff"])).json()["items"]
    staff_author = next(i["author"] for i in staff_items if i["kind"] == "response")
    assert staff_author["name"] not in ("", "Agent", "Owner")
    items = (await client.get(url, headers=w["tenant_h"])).json()["items"]
    response = next(i["author"] for i in items if i["kind"] == "response")
    assert response["name"] == response["role_label"] == "Agent"
    assert staff_author["name"] not in str(items)
    comment = next(i["author"] for i in items if i["kind"] == "comment")
    assert comment["name"] == "Tom Tenant" and comment["is_me"] is True


async def test_internal_files_stay_internal(
    app: FastAPI,
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    complaint = await _complaint(migrator_engine, w)
    r = await client.post(
        f"/api/v1/complaints/{complaint}/files/presign",
        headers=w["staff"],
        json={"filename": "call-notes.pdf", "size_bytes": 20},
    )
    assert r.status_code == 200, r.text
    file_id = r.json()["file_id"]
    documents.objects[incoming_key(w["agency"], UUID(file_id))] = b"%PDF-1.7\nnotes"
    assert (
        await client.post(f"/api/v1/evidence/{file_id}/confirm", headers=w["staff"])
    ).status_code == 200
    r = await post_update(
        client, complaint, w["staff"], "internal_note", body="Notes", file_ids=[file_id]
    )
    assert r.status_code == 201 and len(r.json()["files"]) == 1
    r = await client.get(f"/api/v1/evidence/{file_id}/download", headers=w["tenant_h"])
    assert r.status_code == 404
    assert (
        await client.get(f"/api/v1/evidence/{file_id}/download", headers=w["staff"])
    ).status_code == 200
    # Landlords cannot add files to complaints.
    r = await client.post(
        f"/api/v1/complaints/{complaint}/files/presign",
        headers=w["landlord_h"],
        json={"filename": "a.pdf", "size_bytes": 20},
    )
    assert r.status_code == 403
    # A file staged for an issue cannot go on a complaint.
    issue_file = await create_evidence(migrator_engine, w["agency"], w["property"], w["tenant"])
    r = await post_update(client, complaint, w["tenant_h"], "comment", file_ids=[str(issue_file)])
    assert r.status_code == 422
    assert r.json()["errors"][0]["msg"] == "One of the attached files cannot be used"
    monkeypatch.setattr(app.state.settings, "case_update_rate_per_hour", 1)
    assert (await post_update(client, complaint, w["tenant_h"], "comment")).status_code == 201
    r = await post_update(client, complaint, w["tenant_h"], "comment")
    assert r.status_code == 429


async def test_internal_writes_do_not_move_last_activity(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    complaint = await _complaint(migrator_engine, w)
    colleague = await create_user(migrator_engine, sub=f"sub-{uuid4()}", full_name="Cara Colleague")
    await create_membership(migrator_engine, w["agency"], colleague, "agency_staff")
    url = f"/api/v1/complaints/{complaint}"

    async def activity() -> str:
        r = await client.get(url, headers=w["staff"])
        assert r.status_code == 200, r.text
        value: str = r.json()["last_activity_at"]
        return value

    before = await activity()
    r = await post_update(client, complaint, w["staff"], "internal_note", body="Private")
    assert r.status_code == 201
    r = await client.patch(url, headers=w["staff"], json={"handler_user_id": str(colleague)})
    assert r.status_code == 200, r.text
    assert await activity() == before
    r = await post_update(client, complaint, w["staff"], "response", body="Shared")
    assert r.status_code == 201
    assert await activity() > before


async def test_an_unchanged_patch_is_judged_on_the_row_read_under_the_lock(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A concurrent identical PATCH must not write a second entry: the first read is stale."""
    w = await _world(issuer, idp, migrator_engine)
    complaint = await _complaint(
        migrator_engine,
        w,
        received_on=date(2026, 12, 1),
        response_due_on=date(2026, 12, 29),
        handler_user_id=w["staff_user"],
    )
    real = service._managing_row

    async def stale(ctx: Any, complaint_id: UUID, action: str) -> Any:
        row = await real(ctx, complaint_id, action)
        return dataclasses.replace(row, response_due_on=date(2027, 1, 5), handler_user_id=uuid4())

    monkeypatch.setattr(service, "_managing_row", stale)
    r = await client.patch(
        f"/api/v1/complaints/{complaint}",
        headers=w["staff"],
        json={"response_due_on": "2026-12-29", "handler_user_id": str(w["staff_user"])},
    )
    assert r.status_code == 200, r.text
    async with migrator_engine.connect() as conn:
        kinds = (
            (
                await conn.execute(
                    text("SELECT kind FROM complaint_updates WHERE complaint_id = :c"),
                    {"c": complaint},
                )
            )
            .scalars()
            .all()
        )
    assert list(kinds) == ["submitted"]
    assert await audit_rows(migrator_engine, w["agency"], "complaint.deadline") == []
