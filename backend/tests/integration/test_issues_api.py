from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from app.evidence.files import incoming_key
from tests.factories import (
    audit_rows,
    create_evidence,
    create_issue,
    create_issue_update,
    set_user_erased,
)
from tests.fakes import FakeDocumentStore, FakeIdentityProvider
from tests.image_factory import image_bytes
from tests.integration.test_conversations_api import _exec, _world
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration


def report_body(tenancy: UUID | None = None, **extra: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "category": "plumbing",
        "title": "Kitchen tap leaking",
        "description": "Water drips from the base of the kitchen tap all day.",
    }
    if tenancy is not None:
        body["tenancy_id"] = str(tenancy)
    return body | extra


async def test_a_tenant_reports_an_issue_on_their_tenancy_with_a_photo(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    r = await client.post(
        "/api/v1/issues/files/presign",
        headers=w["tenant_h"],
        json={"tenancy_id": str(w["tenancy"]), "filename": "tap.jpg", "size_bytes": 2000},
    )
    assert r.status_code == 200, r.text
    file_id = r.json()["file_id"]
    assert r.json()["max_bytes"] == 10_485_760
    documents.objects[incoming_key(w["agency"], UUID(file_id))] = image_bytes(80, 60)
    r = await client.post(f"/api/v1/evidence/{file_id}/confirm", headers=w["tenant_h"])
    assert r.status_code == 200, r.text
    r = await client.post(
        "/api/v1/issues",
        headers=w["tenant_h"],
        json=report_body(w["tenancy"], title="  Kitchen tap leaking  ", file_ids=[file_id]),
    )
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["reference"] == "ISS-00001"
    assert out["title"] == "Kitchen tap leaking"
    assert (out["status"], out["priority"], out["category"]) == ("submitted", "normal", "plumbing")
    assert out["property_id"] == str(w["property"]) and out["tenancy_id"] == str(w["tenancy"])
    assert out["reported_by"] == {"name": "Tom Tenant", "role_label": "Tenant", "is_me": True}
    assert [f["id"] for f in out["files"]] == [file_id] and out["file_count"] == 1
    assert out["handler_name"] is None and out["handler_user_id"] is None
    assert out["tenancy_status"] == "active"
    assert (out["can_comment"], out["can_update"], out["can_reopen"]) == (True, False, False)
    assert out["allowed_statuses"] == []
    second = await client.post("/api/v1/issues", headers=w["staff"], json=report_body(w["tenancy"]))
    assert second.json()["reference"] == "ISS-00002"
    staff_view = second.json()
    assert staff_view["can_update"] is True
    assert "submitted" not in staff_view["allowed_statuses"]
    assert "reopened" not in staff_view["allowed_statuses"]
    assert staff_view["reported_by"]["role_label"] == "Agent"
    # The audit row holds ids and codes only.
    audits = await audit_rows(migrator_engine, w["agency"], "issue.report")
    assert audits[0]["target_type"] == "issue" and audits[0]["target_id"] == out["id"]
    assert audits[0]["metadata"] == {
        "property_id": str(w["property"]),
        "tenancy_id": str(w["tenancy"]),
        "category": "plumbing",
        "on_behalf": False,
    }
    assert audits[1]["metadata"]["on_behalf"] is True
    assert "tap" not in str(audits).lower()


async def test_the_managing_side_records_property_issues_and_references_are_per_workspace(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    other = await _world(issuer, idp, migrator_engine)
    r = await client.post(
        "/api/v1/issues",
        headers=w["staff"],
        json=report_body(property_id=str(w["property"]), category="roof_structure"),
    )
    assert r.status_code == 201, r.text
    assert r.json()["tenancy_id"] is None and r.json()["tenancy_status"] is None
    r = await client.post(
        "/api/v1/issues", headers=other["staff"], json=report_body(other["tenancy"])
    )
    assert r.json()["reference"] == "ISS-00001"
    # Tenancy and property must agree.
    r = await client.post(
        "/api/v1/issues",
        headers=w["staff"],
        json=report_body(w["tenancy"], property_id=str(w["other_property"])),
    )
    assert r.status_code == 404 and r.json()["detail"] == "tenancy not found"
    r = await client.post("/api/v1/issues", headers=w["staff"], json=report_body())
    assert r.status_code == 422 and r.json()["errors"][0]["msg"] == "Choose a property"


async def test_reports_are_refused_where_the_spec_says(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    r = await client.post(
        "/api/v1/issues", headers=w["tenant_h"], json=report_body(w["other_tenancy"])
    )
    assert r.status_code == 404 and r.json()["detail"] == "tenancy not found"
    r = await client.post(
        "/api/v1/issues", headers=w["tenant_h"], json=report_body(property_id=str(w["property"]))
    )
    assert r.status_code == 404 and r.json()["detail"] == "property not found"
    r = await client.post("/api/v1/issues", headers=w["tenant_h"], json=report_body())
    assert r.status_code == 422 and r.json()["errors"][0]["msg"] == "Choose a tenancy"
    # Landlords follow issues but do not report them.
    r = await client.post("/api/v1/issues", headers=w["landlord_h"], json=report_body(w["tenancy"]))
    assert r.status_code == 403
    for field, value, message in (
        ("category", "garden_gnome", "Choose a category"),
        ("title", "   ", "Enter a short summary of up to 120 characters"),
        ("title", "x" * 121, "Enter a short summary of up to 120 characters"),
        ("description", "", "Describe the problem in up to 5,000 characters"),
        ("description", "x" * 5001, "Describe the problem in up to 5,000 characters"),
    ):
        r = await client.post(
            "/api/v1/issues",
            headers=w["tenant_h"],
            json=report_body(w["tenancy"], **{field: value}),
        )
        assert r.status_code == 422, field
        assert r.json()["errors"][0]["msg"] == message
    await _exec(
        migrator_engine,
        w["agency"],
        "UPDATE tenancies SET status = 'ended', ended_on = start_date, end_reason = 'other' "
        "WHERE id = :t",
        t=w["tenancy"],
    )
    r = await client.post("/api/v1/issues", headers=w["tenant_h"], json=report_body(w["tenancy"]))
    assert r.status_code == 409
    assert r.json()["detail"] == "This tenancy is not active, so you cannot add to it"
    r = await client.post(
        "/api/v1/issues/files/presign",
        headers=w["tenant_h"],
        json={"tenancy_id": str(w["tenancy"]), "filename": "a.jpg", "size_bytes": 10},
    )
    assert r.status_code == 409
    await _exec(
        migrator_engine,
        w["agency"],
        "UPDATE properties SET archived_at = now() WHERE id = :p",
        p=w["other_property"],
    )
    r = await client.post(
        "/api/v1/issues", headers=w["staff"], json=report_body(property_id=str(w["other_property"]))
    )
    assert r.status_code == 409 and r.json()["detail"] == "This property is archived"
    assert await audit_rows(migrator_engine, w["agency"], "issue.report") == []


async def test_only_good_staged_files_can_be_attached_to_a_report(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    a, p, t = w["agency"], w["property"], w["tenancy"]
    staff_file = await create_evidence(migrator_engine, a, p, w["staff_user"])
    other_place = await create_evidence(migrator_engine, a, w["other_property"], w["tenant"])
    complaint_file = await create_evidence(
        migrator_engine, a, p, w["tenant"], subject_type="complaint"
    )
    infected = await create_evidence(migrator_engine, a, p, w["tenant"], scan_status="infected")
    for file_id in (staff_file, other_place, complaint_file, infected, uuid4()):
        r = await client.post(
            "/api/v1/issues",
            headers=w["tenant_h"],
            json=report_body(t, file_ids=[str(file_id)]),
        )
        assert r.status_code == 422, file_id
        assert r.json()["errors"][0]["msg"] == "One of the attached files cannot be used"
    six = [str(await create_evidence(migrator_engine, a, p, w["tenant"])) for _ in range(6)]
    r = await client.post(
        "/api/v1/issues", headers=w["tenant_h"], json=report_body(t, file_ids=six)
    )
    assert r.status_code == 422
    assert r.json()["errors"][0]["msg"] == "You can attach up to 5 files at a time"
    r = await client.post(
        "/api/v1/issues", headers=w["tenant_h"], json=report_body(t, file_ids=six[:5] + six[:1])
    )
    assert r.status_code == 201 and r.json()["file_count"] == 5
    # Linked files are not staged any more; the refused reports left nothing behind.
    r = await client.post(
        "/api/v1/issues", headers=w["tenant_h"], json=report_body(t, file_ids=six[:1])
    )
    assert r.status_code == 422
    r = await client.get("/api/v1/issues", headers=w["staff"])
    assert len(r.json()["items"]) == 1


async def test_each_person_lists_only_the_issues_they_can_see(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    a = w["agency"]
    mine = await create_issue(
        migrator_engine, a, w["property"], w["tenant"], tenancy_id=w["tenancy"], title="Mine"
    )
    building = await create_issue(
        migrator_engine,
        a,
        w["property"],
        w["staff_user"],
        title="Roof",
        status="resolved",
        priority="urgent",
        handler_user_id=w["staff_user"],
    )
    elsewhere = await create_issue(
        migrator_engine,
        a,
        w["other_property"],
        w["other_tenant"],
        tenancy_id=w["other_tenancy"],
        title="Elsewhere",
        category="heating",
    )
    await create_evidence(migrator_engine, a, w["property"], w["tenant"], issue_id=mine)
    stranger = await _world(issuer, idp, migrator_engine)

    async def ids(headers: dict[str, str], query: str = "") -> list[str]:
        r = await client.get(f"/api/v1/issues{query}", headers=headers)
        assert r.status_code == 200, r.text
        return [i["id"] for i in r.json()["items"]]

    everything = {str(mine), str(building), str(elsewhere)}
    assert set(await ids(w["staff"])) == everything
    assert await ids(w["tenant_h"]) == [str(mine)]
    assert set(await ids(w["landlord_h"])) == {str(mine), str(building)}
    assert await ids(w["other_tenant_h"]) == [str(elsewhere)]
    assert await ids(stranger["staff"]) == []
    assert set(await ids(w["staff"], "?open=true")) == {str(mine), str(elsewhere)}
    assert await ids(w["staff"], "?priority=urgent") == [str(building)]
    assert await ids(w["staff"], "?category=heating") == [str(elsewhere)]
    assert await ids(w["staff"], f"?tenancy_id={w['tenancy']}") == [str(mine)]
    assert await ids(w["staff"], "?handler=me") == [str(building)]
    assert await ids(w["staff"], "?status=resolved") == [str(building)]
    assert set(await ids(w["staff"], f"?property_id={w['property']}")) == {
        str(mine),
        str(building),
    }
    r = await client.get("/api/v1/issues", headers=w["staff"])
    rows = {i["id"]: i for i in r.json()["items"]}
    assert rows[str(mine)]["file_count"] == 1 and rows[str(mine)]["reference"].startswith("ISS-")
    assert rows[str(building)]["handler_name"] is not None
    assert rows[str(mine)]["handler_name"] is None
    r = await client.get("/api/v1/issues", headers=w["landlord_h"])
    assert all(i["handler_name"] is None for i in r.json()["items"])
    # Most recent activity first, paged.
    page = await client.get("/api/v1/issues?limit=2", headers=w["staff"])
    assert len(page.json()["items"]) == 2 and page.json()["next_cursor"]
    rest = await client.get(
        f"/api/v1/issues?limit=2&cursor={page.json()['next_cursor']}", headers=w["staff"]
    )
    assert len(rest.json()["items"]) == 1
    assert (
        await client.get("/api/v1/issues?cursor=nonsense", headers=w["staff"])
    ).status_code == 400


async def test_reading_an_issue_and_its_timeline(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    a = w["agency"]
    issue = await create_issue(
        migrator_engine, a, w["property"], w["tenant"], tenancy_id=w["tenancy"]
    )
    note = await create_issue_update(migrator_engine, a, issue, w["staff_user"], body="On it")
    photo = await create_evidence(
        migrator_engine, a, w["property"], w["staff_user"], issue_id=issue, issue_update_id=note
    )
    for headers in (w["tenant_h"], w["landlord_h"], w["staff"]):
        r = await client.get(f"/api/v1/issues/{issue}", headers=headers)
        assert r.status_code == 200, r.text
        assert r.json()["files"] == []  # the photo belongs to the comment
        assert r.json()["file_count"] == 1
    for headers in (w["other_tenant_h"],):
        r = await client.get(f"/api/v1/issues/{issue}", headers=headers)
        assert r.status_code == 404 and r.json()["detail"] == "issue not found"
        r = await client.get(f"/api/v1/issues/{issue}/updates", headers=headers)
        assert r.status_code == 404
    r = await client.get(f"/api/v1/issues/{uuid4()}", headers=w["staff"])
    assert r.status_code == 404
    r = await client.get(f"/api/v1/issues/{issue}/updates", headers=w["landlord_h"])
    items = r.json()["items"]
    assert [i["kind"] for i in items] == ["reported", "comment"]
    assert items[0]["to_status"] == "submitted" and items[0]["author"]["role_label"] == "Tenant"
    assert items[1]["body"] == "On it" and items[1]["author"] == {
        "name": items[1]["author"]["name"],
        "role_label": "Agent",
        "is_me": False,
    }
    assert [f["id"] for f in items[1]["files"]] == [str(photo)]
    page = await client.get(f"/api/v1/issues/{issue}/updates?limit=1", headers=w["staff"])
    assert [i["kind"] for i in page.json()["items"]] == ["reported"]
    rest = await client.get(
        f"/api/v1/issues/{issue}/updates?cursor={page.json()['next_cursor']}", headers=w["staff"]
    )
    assert [i["kind"] for i in rest.json()["items"]] == ["comment"]
    # A tenant whose tenancy ended still reads the issue (spec D22), but cannot add to it.
    await _exec(
        migrator_engine,
        a,
        "UPDATE tenancies SET status = 'ended', ended_on = start_date, end_reason = 'other' "
        "WHERE id = :t",
        t=w["tenancy"],
    )
    r = await client.get(f"/api/v1/issues/{issue}", headers=w["tenant_h"])
    assert r.status_code == 200
    assert (r.json()["tenancy_status"], r.json()["can_comment"]) == ("ended", False)
    # Erased reporters show as "Erased person".
    await set_user_erased(migrator_engine, w["tenant"])
    r = await client.get(f"/api/v1/issues/{issue}", headers=w["staff"])
    assert r.json()["reported_by"]["name"] == "Erased person"


async def test_people_have_an_hourly_limit_on_new_reports(
    app: FastAPI,
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    monkeypatch.setattr(app.state.settings, "case_rate_per_hour", 2)
    # Refused reports use no quota.
    bad = await client.post(
        "/api/v1/issues", headers=w["tenant_h"], json=report_body(w["tenancy"], category="x")
    )
    assert bad.status_code == 422
    for _ in range(2):
        r = await client.post(
            "/api/v1/issues", headers=w["tenant_h"], json=report_body(w["tenancy"])
        )
        assert r.status_code == 201
    r = await client.post("/api/v1/issues", headers=w["tenant_h"], json=report_body(w["tenancy"]))
    assert r.status_code == 429 and r.headers["Retry-After"] == "3600"
    # Per person: the agent is not affected.
    r = await client.post("/api/v1/issues", headers=w["staff"], json=report_body(w["tenancy"]))
    assert r.status_code == 201


@pytest.mark.parametrize("who", ["tenant", "landlord"])
async def test_a_removed_tenant_or_landlord_loses_the_issue_at_once(
    who: str,
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    """Spec 14, Revocation: the issue, its timeline and its files go with the link."""
    w = await _world(issuer, idp, migrator_engine)
    issue = await create_issue(
        migrator_engine, w["agency"], w["property"], w["tenant"], tenancy_id=w["tenancy"]
    )
    photo = await create_evidence(
        migrator_engine,
        w["agency"],
        w["property"],
        w["tenant"],
        tenancy_id=w["tenancy"],
        issue_id=issue,
    )
    urls = [
        f"/api/v1/issues/{issue}",
        f"/api/v1/issues/{issue}/updates",
        f"/api/v1/evidence/{photo}/download",
    ]
    headers = w[f"{who}_h"]
    for url in urls:
        assert (await client.get(url, headers=headers)).status_code == 200, url
    if who == "tenant":
        sql = "DELETE FROM tenancy_tenants WHERE tenancy_id = :x"
        key = w["tenancy"]
    else:
        sql = "DELETE FROM property_landlords WHERE property_id = :x"
        key = w["property"]
    await _exec(migrator_engine, w["agency"], sql, x=key)
    for url in urls:
        assert (await client.get(url, headers=headers)).status_code == 404, url
    assert (await client.get(urls[0], headers=w["staff"])).status_code == 200


async def test_an_issue_cannot_be_reported_on_a_draft_tenancy(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    w = await _world(issuer, idp, migrator_engine, tenancy_status="draft")
    r = await client.post(
        "/api/v1/issues",
        headers=w["staff"],
        json={
            "tenancy_id": str(w["tenancy"]),
            "category": "plumbing",
            "title": "Leak",
            "description": "Dripping tap",
        },
    )
    assert r.status_code == 409, r.text
    assert r.json()["detail"] == "This tenancy is not active, so you cannot add to it"
