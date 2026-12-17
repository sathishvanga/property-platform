# Issues and Complaints (Sub-project 8a) Part 02: Backend Issues and Complaints

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Read `2026-12-17-issues-complaints-00-overview.md` first: its Global Constraints, owner decisions, plan-writer notes and shared contracts apply to every task here.

**Spec:** `docs/superpowers/specs/2026-12-17-issues-complaints-design.md` (binding).

### Task B-3: Issues: report, record, list, detail and timeline

Tenants report an issue on their own active tenancy and the managing side records one on any property it manages, optionally against a tenancy (spec 6 and 7). Each issue gets the next `ISS-` reference of its workspace, a `reported` timeline entry and its staged files. The list filters by status, priority, category, property, tenancy, open only and "assigned to me" with cursor pagination; the detail and the timeline (oldest to newest) show who did what with the role label of 7a. Creation carries the per-IP write limit and the per-person hourly limit (`case`). Shared helpers for people, reference numbers and limits live in `app/cases/`. Five routes join the isolation matrix.

**Files:**

- Create: `backend/app/cases/counters.py`
- Create: `backend/app/cases/limits.py`
- Create: `backend/app/cases/people.py`
- Create: `backend/app/cases/schemas.py`
- Create: `backend/app/issues/repository.py`
- Create: `backend/app/issues/router.py`
- Create: `backend/app/issues/schemas.py`
- Create: `backend/app/issues/service.py`
- Modify: `backend/app/main.py`
- Create: `backend/tests/integration/test_issues_api.py`
- Modify: `backend/tests/isolation/test_isolation_matrix.py`

**Interfaces:**

- `app.cases.counters`: `next_reference(db, agency_id, kind) -> int`, `format_reference(kind, number) -> str` (`ISS-00001`, `CMP-00001`).
- `app.cases.limits`: `check(request, kind, user_id)`, `count(request, kind, user_id)` for `Kind = "case" | "case-update"` (429 with `Retry-After: 3600`).
- `app.cases.people`: `RoleLabel`, `managing_label(ctx)`, `managing_side_name(ctx)`, `staff_ids`, `active_holders(permission, agency_id)`, `is_active_holder`, `landlord_ids`, `People`, `load_people(ctx, property_id, user_ids)`.
- `app.issues.schemas`: `IssueIn`, `NewIssueFileIn`, `IssueListItem`, `IssueOut` (adds `description`, `reported_by`, `files`, `resolved_at`, `handler_user_id`, `tenancy_status`, `can_comment`, `can_update`, `can_reopen`, `allowed_statuses`), `IssueUpdateOut`; `app.cases.schemas.PersonOut` (renamed `CasePersonOut` in B-8).
- `app.issues.service`: `refuse`, `check_category`, `check_text`, `presign_new`, `create_issue`, `visible_row`, `handler_name`, `list_issues`, `build_out`, `get_issue`, `update_outs`, `list_updates`.
- Routes: `GET /issues`, `POST /issues/files/presign`, `POST /issues` (201), `GET /issues/{issue_id}`, `GET /issues/{issue_id}/updates`.

- [ ] **Step 1: Write the tests**

New file `backend/tests/integration/test_issues_api.py`:

````python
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
````

Diff for `backend/tests/isolation/test_isolation_matrix.py`:

````diff
diff --git a/backend/tests/isolation/test_isolation_matrix.py b/backend/tests/isolation/test_isolation_matrix.py
index 0c27ebe..2b1cc63 100644
--- a/backend/tests/isolation/test_isolation_matrix.py
+++ b/backend/tests/isolation/test_isolation_matrix.py
@@ -590,6 +590,20 @@ RECORD_ENDPOINTS: list[tuple[str, str, Any, str]] = [
         None,
         "messages.manage",
     ),
+    (
+        "POST",
+        "/api/v1/issues",
+        {"tenancy_id": "{tenancy}", "category": "other", "title": "Hi", "description": "Hello"},
+        "issues.manage",
+    ),
+    (
+        "POST",
+        "/api/v1/issues/files/presign",
+        {"tenancy_id": "{tenancy}", "filename": "a.jpg", "size_bytes": 10},
+        "issues.manage",
+    ),
+    ("GET", "/api/v1/issues/{issue}", None, "issues.view"),
+    ("GET", "/api/v1/issues/{issue}/updates", None, "issues.view"),
     ("POST", "/api/v1/evidence/{evidence}/confirm", None, "issues.view"),
     ("GET", "/api/v1/evidence/{evidence}/download", None, "issues.view"),
     ("GET", "/api/v1/evidence/{evidence}/thumbnail", None, "issues.view"),
@@ -614,9 +628,12 @@ OWN_ROUTES = {
 
 # Routes that accept a second permission besides their own: the requester cancels their own
 # viewing with viewings.request (spec 2026-12-16 viewings, 6.2); a signer uploads their own
-# signed copy with agreements.sign (spec 2026-12-13 agreements, section 5); evidence files of
-# issues and complaints take either view permission (spec 8a, 7.3).
+# signed copy with agreements.sign (spec 2026-12-13 agreements, section 5); a tenant reports
+# an issue with issues.report and evidence files of issues and complaints take either view
+# permission (spec 8a, 6.2 and 7.3).
 ALSO_ACCEPTS = {
+    ("POST", "/api/v1/issues"): "issues.report",
+    ("POST", "/api/v1/issues/files/presign"): "issues.report",
     ("POST", "/api/v1/viewings/{viewing}/cancel"): "viewings.request",
     ("POST", "/api/v1/agreements/{agreement}/files/presign"): "agreements.sign",
     ("POST", "/api/v1/agreements/{agreement}/files"): "agreements.sign",
@@ -651,6 +668,7 @@ LIST_ENDPOINTS: list[tuple[str, str, str]] = [
     ("/api/v1/viewings", "viewings.view", "property_id"),
     ("/api/v1/agreements", "agreements.view", "property_id"),
     ("/api/v1/conversations", "messages.use", "property_id"),
+    ("/api/v1/issues", "issues.view", "property_id"),
 ]
 CREATE_ENDPOINTS: list[tuple[str, str, Any, str]] = [
     (
@@ -940,6 +958,13 @@ SNAPSHOT_SQL: list[tuple[str, str]] = [
         "FROM evidence_files WHERE id = :id",
         "evidence",
     ),
+    (
+        "SELECT status, priority, handler_user_id, title, last_activity_at, "
+        "(SELECT count(*) FROM issue_updates u WHERE u.issue_id = issues.id) "
+        "FROM issues WHERE id = :id",
+        "issue",
+    ),
+    ("SELECT count(*) FROM issues WHERE property_id = :id", "property"),
 ]
 
 
@@ -1323,6 +1348,7 @@ async def test_lettings_lists_never_show_other_agency(
         "/api/v1/viewings": "viewing",
         "/api/v1/agreements": "agreement",
         "/api/v1/conversations": "conversation",
+        "/api/v1/issues": "issue",
     }
     for path, permission, filter_name in LIST_ENDPOINTS:
         plain, filtered = path + "?limit=100", f"{path}?{filter_name}={world_b['property']}"
````

- [ ] **Step 2: Run them and see them fail**

```bash
cd backend && uv run pytest tests/integration/test_issues_api.py tests/isolation/test_isolation_matrix.py -q
```

Expected: `test_issues_api.py` fails at import (no `app.issues.service`); the matrix fails on the missing issue routes and world rows.

- [ ] **Step 3: Implement**

New file `backend/app/cases/counters.py`:

````python
"""Per-workspace reference numbers (spec D9 and 5.1), e.g. ISS-00042 and CMP-00007."""

from uuid import UUID

from sqlalchemy import literal_column
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.cases.models import REFERENCE_PREFIXES, RecordCounter


async def next_reference(db: AsyncSession, agency_id: UUID, kind: str) -> int:
    """The next number for `kind` in the workspace, taken inside the creating transaction: the
    counter row serialises concurrent reports. A rolled-back report leaves a gap, which is
    acceptable (spec section 12)."""
    stmt = (
        pg_insert(RecordCounter)
        .values(agency_id=agency_id, kind=kind, last_value=1)
        .on_conflict_do_update(
            index_elements=["agency_id", "kind"],
            set_={"last_value": literal_column("record_counters.last_value") + 1},
        )
        .returning(RecordCounter.last_value)
    )
    value: int = (await db.execute(stmt)).scalar_one()
    return value


def format_reference(kind: str, number: int) -> str:
    return f"{REFERENCE_PREFIXES[kind]}-{number:05d}"
````

New file `backend/app/cases/limits.py`:

````python
"""Per-person hourly limits on new issues and complaints and on updates (spec D23), counted in
Redis after the commit like the message limit, so refusals use no quota."""

import time
from typing import Literal
from uuid import UUID

from fastapi import Request

from app.core.errors import RateLimited

WINDOW_SECONDS = 3600
Kind = Literal["case", "case-update"]
_SETTINGS: dict[str, str] = {
    "case": "case_rate_per_hour",
    "case-update": "case_update_rate_per_hour",
}


def _key(kind: Kind, user_id: UUID) -> str:
    return f"rl:{kind}-user:{user_id}:{int(time.time() // WINDOW_SECONDS)}"


async def check(request: Request, kind: Kind, user_id: UUID) -> None:
    limit: int = getattr(request.app.state.settings, _SETTINGS[kind])
    used = await request.app.state.redis.get(_key(kind, user_id))
    if used is not None and int(used) >= limit:
        raise RateLimited(headers={"Retry-After": str(WINDOW_SECONDS)})


async def count(request: Request, kind: Kind, user_id: UUID) -> None:
    key = _key(kind, user_id)
    async with request.app.state.redis.pipeline(transaction=True) as pipe:
        pipe.incr(key)
        pipe.expire(key, WINDOW_SECONDS)
        await pipe.execute()
````

New file `backend/app/cases/people.py`:

````python
"""How people appear on issues and complaints (spec 6.3): names and role labels. "Agent" in an
agency, "Owner" in a self-managed workspace, for anyone who holds or held a managing role in
the workspace; otherwise "Landlord" for a landlord of the property and "Tenant" for everyone
else. Erased people show as "Erased person"."""

from typing import Literal
from uuid import UUID

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.access.models import Membership, Permission, User, role_permissions
from app.auth.deps import Ctx
from app.core.display import display_name
from app.properties.models import PropertyLandlord

RoleLabel = Literal["Agent", "Owner", "Landlord", "Tenant"]
# Every role holding this is the managing side (agency admins and staff, workspace owners).
MANAGING_PERMISSION = "issues.manage"


def managing_label(ctx: Ctx) -> RoleLabel:
    return "Owner" if ctx.agency_kind == "self_managed" else "Agent"


def managing_side_name(ctx: Ctx) -> str:
    """ "the agency" or "the owner", for sentences shown to tenants and landlords."""
    return "the owner" if ctx.agency_kind == "self_managed" else "the agency"


def _managing_roles(permission: str) -> Select[tuple[int]]:
    return (
        select(role_permissions.c.role_id)
        .join(Permission, Permission.id == role_permissions.c.permission_id)
        .where(Permission.key == permission)
    )


async def staff_ids(db: AsyncSession, agency_id: UUID, user_ids: set[UUID]) -> set[UUID]:
    """Of `user_ids`, those who hold or held a managing role in the workspace (any membership
    status, so a former staff member is still labelled as the agent)."""
    if not user_ids:
        return set()
    rows = await db.execute(
        select(Membership.user_id).where(
            Membership.agency_id == agency_id,
            Membership.user_id.in_(user_ids),
            Membership.role_id.in_(_managing_roles(MANAGING_PERMISSION)),
        )
    )
    return set(rows.scalars())


def active_holders(permission: str, agency_id: UUID) -> Select[tuple[UUID]]:
    """Users with an active membership in the workspace whose role holds `permission` and who
    are not erased."""
    return (
        select(Membership.user_id)
        .join(role_permissions, role_permissions.c.role_id == Membership.role_id)
        .join(Permission, Permission.id == role_permissions.c.permission_id)
        .join(User, User.id == Membership.user_id)
        .where(
            Membership.agency_id == agency_id,
            Membership.status == "active",
            Permission.key == permission,
            User.erased_at.is_(None),
        )
    )


async def is_active_holder(
    db: AsyncSession, agency_id: UUID, user_id: UUID, permission: str
) -> bool:
    found = await db.execute(
        active_holders(permission, agency_id).where(Membership.user_id == user_id).limit(1)
    )
    return found.first() is not None


async def landlord_ids(db: AsyncSession, property_id: UUID, user_ids: set[UUID]) -> set[UUID]:
    if not user_ids:
        return set()
    rows = await db.execute(
        select(PropertyLandlord.user_id).where(
            PropertyLandlord.property_id == property_id, PropertyLandlord.user_id.in_(user_ids)
        )
    )
    return set(rows.scalars())


class People:
    """Names and labels for a set of users on one record, loaded in two queries."""

    def __init__(
        self,
        ctx: Ctx,
        names: dict[UUID, tuple[str, bool]],
        staff: set[UUID],
        landlords: set[UUID],
    ) -> None:
        self._ctx = ctx
        self._names = names
        self._staff = staff
        self._landlords = landlords

    def name(self, user_id: UUID | None) -> str:
        if user_id is None or user_id not in self._names:
            return ""
        full_name, erased = self._names[user_id]
        return display_name(full_name, erased=erased)

    def label(self, user_id: UUID) -> RoleLabel:
        if user_id in self._staff:
            return managing_label(self._ctx)
        return "Landlord" if user_id in self._landlords else "Tenant"


async def load_people(ctx: Ctx, property_id: UUID, user_ids: set[UUID | None]) -> People:
    ids = {u for u in user_ids if u is not None}
    names: dict[UUID, tuple[str, bool]] = {}
    if ids:
        rows = await ctx.db.execute(
            select(User.id, User.full_name, User.erased_at.is_not(None)).where(User.id.in_(ids))
        )
        names = {r[0]: (r[1], r[2]) for r in rows}
    return People(
        ctx,
        names,
        await staff_ids(ctx.db, ctx.agency_id, ids),
        await landlord_ids(ctx.db, property_id, ids),
    )
````

New file `backend/app/cases/schemas.py`:

````python
from pydantic import BaseModel

from app.cases.people import RoleLabel


class PersonOut(BaseModel):
    """Who wrote or reported something (spec 6.3)."""

    name: str
    role_label: RoleLabel
    is_me: bool
````

New file `backend/app/issues/repository.py`:

````python
"""Issue rows (spec 8a, section 5). Every query runs under the agency scope (row-level
security); the resolver narrows further."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Select, and_, func, insert, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.issues.models import Issue, IssueUpdate
from app.properties.address import property_address_expr
from app.properties.models import Property
from app.tenancies.models import Tenancy, TenancyTenant


@dataclass(frozen=True)
class IssueRow:
    id: UUID
    reference_no: int
    property_id: UUID
    tenancy_id: UUID | None
    category: str
    title: str
    description: str
    status: str
    priority: str
    handler_user_id: UUID | None
    reported_by: UUID
    first_response_at: datetime | None
    resolved_at: datetime | None
    last_activity_at: datetime
    purged_at: datetime | None
    created_at: datetime
    address: str
    tenancy_status: str | None
    property_archived: bool


@dataclass(frozen=True)
class UpdateRow:
    id: UUID
    issue_id: UUID
    author_user_id: UUID
    kind: str
    from_status: str | None
    to_status: str | None
    priority: str | None
    handler_user_id: UUID | None
    body: str
    blanked_at: datetime | None
    created_at: datetime


def issue_query() -> Select[Any]:
    return (
        select(
            Issue.id,
            Issue.reference_no,
            Issue.property_id,
            Issue.tenancy_id,
            Issue.category,
            Issue.title,
            Issue.description,
            Issue.status,
            Issue.priority,
            Issue.handler_user_id,
            Issue.reported_by,
            Issue.first_response_at,
            Issue.resolved_at,
            Issue.last_activity_at,
            Issue.purged_at,
            Issue.created_at,
            property_address_expr(),
            Tenancy.status,
            Property.archived_at.is_not(None),
        )
        .join(Property, Property.id == Issue.property_id)
        .outerjoin(Tenancy, Tenancy.id == Issue.tenancy_id)
    )


async def get_issue(db: AsyncSession, issue_id: UUID) -> IssueRow | None:
    r = (await db.execute(issue_query().where(Issue.id == issue_id))).one_or_none()
    return IssueRow(*r) if r else None


async def list_issues(db: AsyncSession, stmt: Select[Any]) -> list[IssueRow]:
    return [IssueRow(*r) for r in await db.execute(stmt)]


async def insert_issue(db: AsyncSession, values: dict[str, Any]) -> UUID:
    issue_id: UUID = (
        await db.execute(
            insert(Issue).values(**values, last_activity_at=func.now()).returning(Issue.id)
        )
    ).scalar_one()
    return issue_id


async def insert_update(db: AsyncSession, values: dict[str, Any]) -> UUID:
    """The wall-clock time, not the transaction's, so two updates written by one request
    (a priority and a handler change) keep their order in the timeline."""
    update_id: UUID = (
        await db.execute(
            insert(IssueUpdate)
            .values(**values, created_at=func.clock_timestamp())
            .returning(IssueUpdate.id)
        )
    ).scalar_one()
    return update_id


async def set_issue(db: AsyncSession, issue_id: UUID, values: dict[str, Any]) -> None:
    await db.execute(
        update(Issue)
        .where(Issue.id == issue_id)
        .values(**values, last_activity_at=func.now(), updated_at=func.now())
    )


def _update_query() -> Select[Any]:
    return select(
        IssueUpdate.id,
        IssueUpdate.issue_id,
        IssueUpdate.author_user_id,
        IssueUpdate.kind,
        IssueUpdate.from_status,
        IssueUpdate.to_status,
        IssueUpdate.priority,
        IssueUpdate.handler_user_id,
        IssueUpdate.body,
        IssueUpdate.blanked_at,
        IssueUpdate.created_at,
    )


async def list_updates(
    db: AsyncSession, issue_id: UUID, *, after: tuple[datetime, UUID] | None, limit: int
) -> list[UpdateRow]:
    """Oldest first, `limit` + 1 rows (the extra one says there is more)."""
    stmt = _update_query().where(IssueUpdate.issue_id == issue_id)
    if after is not None:
        at, id_ = after
        stmt = stmt.where(
            or_(
                IssueUpdate.created_at > at,
                and_(IssueUpdate.created_at == at, IssueUpdate.id > id_),
            )
        )
    stmt = stmt.order_by(IssueUpdate.created_at, IssueUpdate.id).limit(limit + 1)
    return [UpdateRow(*r) for r in await db.execute(stmt)]


async def get_update(db: AsyncSession, issue_id: UUID, update_id: UUID) -> UpdateRow | None:
    r = (
        await db.execute(
            _update_query().where(IssueUpdate.issue_id == issue_id, IssueUpdate.id == update_id)
        )
    ).one_or_none()
    return UpdateRow(*r) if r else None


async def reported_update_id(db: AsyncSession, issue_id: UUID) -> UUID | None:
    found: UUID | None = (
        await db.execute(
            select(IssueUpdate.id).where(
                IssueUpdate.issue_id == issue_id, IssueUpdate.kind == "reported"
            )
        )
    ).scalar_one_or_none()
    return found


async def is_tenant_of(db: AsyncSession, tenancy_id: UUID, user_id: UUID) -> bool:
    found = (
        await db.execute(
            select(TenancyTenant.id).where(
                TenancyTenant.tenancy_id == tenancy_id, TenancyTenant.user_id == user_id
            )
        )
    ).first()
    return found is not None


async def tenancy_property(db: AsyncSession, tenancy_id: UUID) -> UUID | None:
    found: UUID | None = (
        await db.execute(select(Tenancy.property_id).where(Tenancy.id == tenancy_id))
    ).scalar_one_or_none()
    return found


async def lock_property(db: AsyncSession, property_id: UUID) -> bool:
    """The property's archived state, under a share lock (lock order: property, tenancy,
    issue)."""
    archived = (
        await db.execute(
            select(Property.archived_at.is_not(None))
            .where(Property.id == property_id)
            .with_for_update(read=True)
        )
    ).scalar_one()
    return bool(archived)


async def lock_tenancy(db: AsyncSession, tenancy_id: UUID) -> str:
    """The tenancy's status, under a share lock, so an ending seen meanwhile is respected."""
    status: str = (
        await db.execute(
            select(Tenancy.status).where(Tenancy.id == tenancy_id).with_for_update(read=True)
        )
    ).scalar_one()
    return status


async def lock_issue(db: AsyncSession, issue_id: UUID) -> str:
    """The issue's current status, with the row locked for the change."""
    status: str = (
        await db.execute(select(Issue.status).where(Issue.id == issue_id).with_for_update())
    ).scalar_one()
    return status
````

New file `backend/app/issues/router.py`:

````python
from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.auth.deps import Ctx, require
from app.cases import limits
from app.core.documents import DocumentStore, get_documents
from app.core.pagination import DEFAULT_LIMIT, Page, clamp_limit
from app.core.ratelimit import rate_limit
from app.evidence.schemas import EvidencePresignOut
from app.issues import service
from app.issues.schemas import (
    IssueCategory,
    IssueIn,
    IssueListItem,
    IssueOut,
    IssuePriority,
    IssueStatus,
    IssueUpdateOut,
    NewIssueFileIn,
)

router = APIRouter(prefix="/api/v1", tags=["issues"])
# A tenant reports on their own tenancy; the managing side records anywhere (spec 6.2).
_report = require("issues.manage", "issues.report")
# Per-IP limit on top of the per-person hourly limits (spec D23).
WRITE_LIMIT = [Depends(rate_limit("case-write", "rate_limit_auth_per_minute"))]


def _files(request: Request) -> service.Files | None:
    """Pending scan results are read again when the document store is configured."""
    if request.app.state.settings.documents_bucket:
        return request.app.state.documents, request.app.state.scanner
    return None


@router.get("/issues", response_model=Page[IssueListItem])
async def list_issues(
    status: IssueStatus | None = None,
    priority: IssuePriority | None = None,
    category: IssueCategory | None = None,
    property_id: UUID | None = None,
    tenancy_id: UUID | None = None,
    open: bool = False,
    handler: str | None = None,
    limit: int = DEFAULT_LIMIT,
    cursor: str | None = None,
    ctx: Ctx = Depends(require("issues.view")),
) -> Page[IssueListItem]:
    return await service.list_issues(
        ctx,
        status=status,
        priority=priority,
        category=category,
        property_id=property_id,
        tenancy_id=tenancy_id,
        open_only=open,
        mine=handler == "me",
        limit=clamp_limit(limit),
        cursor=cursor,
    )


@router.post("/issues/files/presign", response_model=EvidencePresignOut)
async def presign_new_issue_file(
    body: NewIssueFileIn,
    request: Request,
    store: DocumentStore = Depends(get_documents),
    ctx: Ctx = Depends(_report),
) -> EvidencePresignOut:
    return await service.presign_new(ctx, request, store, body)


@router.post("/issues", response_model=IssueOut, status_code=201, dependencies=WRITE_LIMIT)
async def report_issue(body: IssueIn, request: Request, ctx: Ctx = Depends(_report)) -> IssueOut:
    await limits.check(request, "case", ctx.user_id)
    issue_id = await service.create_issue(ctx, body)
    out = await service.get_issue(ctx, issue_id)
    await ctx.db.commit()
    await limits.count(request, "case", ctx.user_id)
    return out


@router.get("/issues/{issue_id}", response_model=IssueOut)
async def get_issue(
    issue_id: UUID, request: Request, ctx: Ctx = Depends(require("issues.view"))
) -> IssueOut:
    files = _files(request)
    out = await service.get_issue(ctx, issue_id, files)
    if files is not None:
        await ctx.db.commit()  # scan results read meanwhile
    return out


@router.get("/issues/{issue_id}/updates", response_model=Page[IssueUpdateOut])
async def list_issue_updates(
    issue_id: UUID,
    request: Request,
    cursor: str | None = None,
    limit: int = DEFAULT_LIMIT,
    ctx: Ctx = Depends(require("issues.view")),
) -> Page[IssueUpdateOut]:
    files = _files(request)
    out = await service.list_updates(
        ctx, issue_id, cursor=cursor, limit=clamp_limit(limit), files=files
    )
    if files is not None:
        await ctx.db.commit()
    return out
````

New file `backend/app/issues/schemas.py`:

````python
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.cases.schemas import PersonOut
from app.evidence.schemas import FileOut

IssueStatus = Literal[
    "submitted",
    "under_review",
    "action_being_arranged",
    "in_progress",
    "awaiting_completion",
    "resolved",
    "reopened",
]
IssuePriority = Literal["low", "normal", "high", "urgent"]
IssueCategory = Literal[
    "plumbing",
    "heating",
    "electrical",
    "gas",
    "appliances",
    "damp_mould",
    "doors_windows_locks",
    "roof_structure",
    "pests",
    "outside",
    "other",
]
IssueUpdateKind = Literal[
    "reported", "comment", "status_change", "priority_change", "handler_change"
]


class IssueIn(BaseModel):
    """A tenant gives their tenancy; the managing side gives a property, a tenancy, or both.
    Category and lengths are checked by the service so the messages match the spec."""

    tenancy_id: UUID | None = None
    property_id: UUID | None = None
    category: str = Field(max_length=60)
    title: str = Field(max_length=1000)
    description: str = Field(max_length=20000)
    # Confirmed files staged for a new issue on this property; the service allows up to 5.
    file_ids: list[UUID] = Field(default_factory=list, max_length=50)


class NewIssueFileIn(BaseModel):
    """A file for an issue that does not exist yet (spec 7.1)."""

    tenancy_id: UUID | None = None
    property_id: UUID | None = None
    filename: str = Field(min_length=1, max_length=255)
    size_bytes: int = Field(ge=1)


class IssueListItem(BaseModel):
    id: UUID
    reference: str  # e.g. ISS-00042
    title: str  # '' once purged
    category: IssueCategory
    status: IssueStatus
    priority: IssuePriority
    property_id: UUID
    address: str
    tenancy_id: UUID | None
    reported_at: datetime
    last_activity_at: datetime
    handler_name: str | None  # the managing side only; None when unassigned
    file_count: int


class IssueOut(IssueListItem):
    description: str
    reported_by: PersonOut
    # The files added with the report; later files belong to their timeline entries.
    files: list[FileOut]
    resolved_at: datetime | None
    # The managing side only: the current handler, for the "Change" control.
    handler_user_id: UUID | None
    # The issue's tenancy status (None for property-level issues), so a tenant whose tenancy
    # has ended can be told why they can only read.
    tenancy_status: str | None
    can_comment: bool
    can_update: bool
    can_reopen: bool
    allowed_statuses: list[IssueStatus]


class IssueUpdateOut(BaseModel):
    id: UUID
    kind: IssueUpdateKind
    author: PersonOut
    from_status: IssueStatus | None
    to_status: IssueStatus | None
    priority: IssuePriority | None
    handler_name: str | None
    body: str  # '' once blanked by retention
    blanked: bool
    files: list[FileOut]
    created_at: datetime
````

New file `backend/app/issues/service.py`:

````python
"""Issue reporting (spec 8a, sections 6 and 7.1).

A tenant reports an issue on their own active tenancy; the managing side records one on any
property in the workspace, with or without a tenancy. Each issue has a per-workspace reference,
a timeline of updates and evidence files. The platform records the report, updates, status and
evidence only: it never arranges any repair. Access follows current relationships on every
request. Audit rows hold ids and codes only, never titles, descriptions, bodies, file names or
addresses.
"""

from uuid import UUID

from fastapi import Request

from app.access.resources import require_resource, visible_ids
from app.access.service import audit
from app.auth.deps import Ctx
from app.cases.counters import format_reference, next_reference
from app.cases.people import People, is_active_holder, load_people
from app.cases.schemas import PersonOut
from app.core.documents import DocumentStore
from app.core.errors import Conflict, Forbidden, NotFound
from app.core.pagination import Page, decode_id_cursor, encode_cursor
from app.core.scanning import Scanner
from app.evidence import files as evidence
from app.evidence.files import Staging
from app.evidence.schemas import EvidencePresignIn, EvidencePresignOut
from app.issues import repository as repo
from app.issues.models import (
    ISSUE_CATEGORIES,
    MAX_TEXT,
    MAX_TITLE,
    OPEN_STATUSES,
    SETTABLE_STATUSES,
    Issue,
)
from app.issues.schemas import (
    IssueIn,
    IssueListItem,
    IssueOut,
    IssueUpdateOut,
    NewIssueFileIn,
)
from app.viewings.rules import invalid

KIND = "issue"
Files = tuple[DocumentStore, Scanner]
CANNOT_REPORT = "You cannot report an issue here"
NOT_ACTIVE = "This tenancy is not active, so you cannot add to it"
ARCHIVED = "This property is archived"
CHOOSE_CATEGORY = "Choose a category"
TITLE_MESSAGE = "Enter a short summary of up to 120 characters"
DESCRIPTION_MESSAGE = "Describe the problem in up to 5,000 characters"
STATUS_LABELS = {
    "submitted": "submitted",
    "under_review": "under review",
    "action_being_arranged": "action being arranged",
    "in_progress": "in progress",
    "awaiting_completion": "awaiting completion",
    "resolved": "resolved",
    "reopened": "reopened",
}


async def _audit(ctx: Ctx, action: str, issue_id: UUID, **metadata: object) -> None:
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action=action,
        outcome="allowed",
        target_type=KIND,
        target_id=str(issue_id),
        metadata=dict(metadata) or None,
    )


async def refuse(ctx: Ctx, action: str, target_type: str, target_id: UUID, message: str) -> None:
    """Audit a refused action (outcome=denied), commit it and raise the 403."""
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action=action,
        outcome="denied",
        target_type=target_type,
        target_id=str(target_id),
    )
    await ctx.db.commit()
    raise Forbidden(message)


def check_category(category: str) -> str:
    if category not in ISSUE_CATEGORIES:
        raise invalid("category", CHOOSE_CATEGORY, category)
    return category


def check_text(title: str, description: str) -> tuple[str, str]:
    clean_title, clean_description = title.strip(), description.strip()
    if not 1 <= len(clean_title) <= MAX_TITLE:
        raise invalid("title", TITLE_MESSAGE, None)
    if not 1 <= len(clean_description) <= MAX_TEXT:
        raise invalid("description", DESCRIPTION_MESSAGE, None)
    return clean_title, clean_description


async def _report_target(
    ctx: Ctx, tenancy_id: UUID | None, property_id: UUID | None
) -> tuple[UUID, UUID | None]:
    """(property id, tenancy id) for a new issue, after spec 6.2: 404 for a record the caller
    cannot see, 403 when they may not report there, 409 when the tenancy is not active or the
    property is archived. Locks the property, then the tenancy, for share."""
    manage = ctx.has("issues.manage")
    if tenancy_id is not None:
        await require_resource(ctx, "tenancy", tenancy_id)
        tenancy_property = await repo.tenancy_property(ctx.db, tenancy_id)
        if tenancy_property is None or (
            property_id is not None and property_id != tenancy_property
        ):
            raise NotFound("tenancy not found")
        if not manage and not await repo.is_tenant_of(ctx.db, tenancy_id, ctx.user_id):
            await refuse(ctx, "issue.report", "tenancy", tenancy_id, CANNOT_REPORT)
        archived = await repo.lock_property(ctx.db, tenancy_property)
        if await repo.lock_tenancy(ctx.db, tenancy_id) != "active":
            raise Conflict(NOT_ACTIVE)
        if archived:
            raise Conflict(ARCHIVED)
        return tenancy_property, tenancy_id
    if property_id is None:
        field = "property_id" if manage else "tenancy_id"
        raise invalid(field, "Choose a property" if manage else "Choose a tenancy", None)
    await require_resource(ctx, "property", property_id)
    if not manage:
        await refuse(ctx, "issue.report", "property", property_id, CANNOT_REPORT)
    if await repo.lock_property(ctx.db, property_id):
        raise Conflict(ARCHIVED)
    return property_id, None


async def presign_new(
    ctx: Ctx, request: Request, store: DocumentStore, body: NewIssueFileIn
) -> EvidencePresignOut:
    """A file for an issue that is about to be reported here (spec 7.1)."""
    property_id, tenancy_id = await _report_target(ctx, body.tenancy_id, body.property_id)
    staging = Staging(subject_type=KIND, property_id=property_id, tenancy_id=tenancy_id)
    return await evidence.presign(
        ctx,
        request,
        store,
        staging,
        EvidencePresignIn(filename=body.filename, size_bytes=body.size_bytes),
    )


async def create_issue(ctx: Ctx, body: IssueIn) -> UUID:
    """One transaction: the reference number, the issue, its `reported` update, the linked
    files and the audit row. The caller notifies, commits and counts the rate limit."""
    category = check_category(body.category)
    title, description = check_text(body.title, body.description)
    property_id, tenancy_id = await _report_target(ctx, body.tenancy_id, body.property_id)
    number = await next_reference(ctx.db, ctx.agency_id, KIND)
    issue_id = await repo.insert_issue(
        ctx.db,
        {
            "agency_id": ctx.agency_id,
            "reference_no": number,
            "property_id": property_id,
            "tenancy_id": tenancy_id,
            "category": category,
            "title": title,
            "description": description,
            "reported_by": ctx.user_id,
        },
    )
    update_id = await repo.insert_update(
        ctx.db,
        {
            "agency_id": ctx.agency_id,
            "issue_id": issue_id,
            "author_user_id": ctx.user_id,
            "kind": "reported",
            "to_status": "submitted",
        },
    )
    await evidence.link(
        ctx,
        body.file_ids,
        subject_type=KIND,
        property_id=property_id,
        record_id=issue_id,
        update_id=update_id,
    )
    await _audit(
        ctx,
        "issue.report",
        issue_id,
        property_id=str(property_id),
        tenancy_id=str(tenancy_id) if tenancy_id else None,
        category=category,
        on_behalf=ctx.has("issues.manage"),
    )
    return issue_id


async def visible_row(ctx: Ctx, issue_id: UUID) -> repo.IssueRow:
    await require_resource(ctx, KIND, issue_id)
    row = await repo.get_issue(ctx.db, issue_id)
    if row is None:  # pragma: no cover - just checked by the resolver
        raise NotFound("issue not found")
    return row


async def handler_name(ctx: Ctx, row: repo.IssueRow, people: People) -> str | None:
    """The handler's name for the managing side; a handler who is no longer a managing-side
    member shows as unassigned (spec 10.2). Never shown to tenants or landlords."""
    if not ctx.has("issues.manage") or row.handler_user_id is None:
        return None
    if not await is_active_holder(ctx.db, ctx.agency_id, row.handler_user_id, "issues.manage"):
        return None
    return people.name(row.handler_user_id)


def _item(row: repo.IssueRow, handler: str | None, file_count: int) -> dict[str, object]:
    return {
        "id": row.id,
        "reference": format_reference(KIND, row.reference_no),
        "title": row.title,
        "category": row.category,
        "status": row.status,
        "priority": row.priority,
        "property_id": row.property_id,
        "address": row.address,
        "tenancy_id": row.tenancy_id,
        "reported_at": row.created_at,
        "last_activity_at": row.last_activity_at,
        "handler_name": handler,
        "file_count": file_count,
    }


async def list_issues(
    ctx: Ctx,
    *,
    status: str | None,
    priority: str | None,
    category: str | None,
    property_id: UUID | None,
    tenancy_id: UUID | None,
    open_only: bool,
    mine: bool,
    limit: int,
    cursor: str | None,
) -> Page[IssueListItem]:
    """Most recent activity first (spec 7.1)."""
    stmt = repo.issue_query()
    ids = visible_ids(ctx, KIND)
    if ids is not None:
        stmt = stmt.where(Issue.id.in_(ids))
    if status is not None:
        stmt = stmt.where(Issue.status == status)
    if priority is not None:
        stmt = stmt.where(Issue.priority == priority)
    if category is not None:
        stmt = stmt.where(Issue.category == category)
    if property_id is not None:
        stmt = stmt.where(Issue.property_id == property_id)
    if tenancy_id is not None:
        stmt = stmt.where(Issue.tenancy_id == tenancy_id)
    if open_only:
        stmt = stmt.where(Issue.status.in_(OPEN_STATUSES))
    if mine and ctx.has("issues.manage"):
        stmt = stmt.where(Issue.handler_user_id == ctx.user_id)
    if cursor:
        at, last_id = decode_id_cursor(cursor)
        stmt = stmt.where(
            (Issue.last_activity_at < at) | ((Issue.last_activity_at == at) & (Issue.id < last_id))
        )
    stmt = stmt.order_by(Issue.last_activity_at.desc(), Issue.id.desc()).limit(limit + 1)
    rows = await repo.list_issues(ctx.db, stmt)
    more = len(rows) > limit
    rows = rows[:limit]
    counts = await evidence.counts_of(ctx.db, KIND, [r.id for r in rows])
    items = []
    for r in rows:
        people = await load_people(ctx, r.property_id, {r.handler_user_id})
        items.append(
            IssueListItem(**_item(r, await handler_name(ctx, r, people), counts.get(r.id, 0)))
        )
    next_cursor = encode_cursor(rows[-1].last_activity_at, str(rows[-1].id)) if more else None
    return Page[IssueListItem](items=items, next_cursor=next_cursor)


async def permissions_on(ctx: Ctx, row: repo.IssueRow) -> tuple[bool, bool, bool]:
    """(is an updater, is a tenant of the issue's tenancy, the tenancy is active)."""
    updater = ctx.has("issues.update")
    tenant = row.tenancy_id is not None and await repo.is_tenant_of(
        ctx.db, row.tenancy_id, ctx.user_id
    )
    return updater, tenant, row.tenancy_status == "active"


async def _files_by_update(
    ctx: Ctx, issue_id: UUID, files: Files | None
) -> dict[UUID | None, list[evidence.FileRow]]:
    rows = await evidence.files_of(ctx.db, KIND, issue_id)
    if files is not None:
        rows = await evidence.refresh(ctx.db, files[0], files[1], rows)
    grouped: dict[UUID | None, list[evidence.FileRow]] = {}
    for f in rows:
        grouped.setdefault(f.update_id, []).append(f)
    return grouped


async def build_out(ctx: Ctx, row: repo.IssueRow, files: Files | None = None) -> IssueOut:
    people = await load_people(ctx, row.property_id, {row.reported_by, row.handler_user_id})
    handler = await handler_name(ctx, row, people)
    grouped = await _files_by_update(ctx, row.id, files)
    reported = await repo.reported_update_id(ctx.db, row.id)
    updater, tenant, active = await permissions_on(ctx, row)
    return IssueOut(
        **_item(row, handler, sum(len(v) for v in grouped.values())),
        description=row.description,
        reported_by=PersonOut(
            name=people.name(row.reported_by),
            role_label=people.label(row.reported_by),
            is_me=row.reported_by == ctx.user_id,
        ),
        files=[evidence.to_out(f) for f in grouped.get(reported, [])],
        resolved_at=row.resolved_at,
        handler_user_id=row.handler_user_id if handler is not None else None,
        tenancy_status=row.tenancy_status,
        can_comment=updater or (tenant and active),
        can_update=updater,
        can_reopen=row.status == "resolved" and (updater or (tenant and active)),
        allowed_statuses=[s for s in SETTABLE_STATUSES if s != row.status] if updater else [],
    )


async def get_issue(ctx: Ctx, issue_id: UUID, files: Files | None = None) -> IssueOut:
    return await build_out(ctx, await visible_row(ctx, issue_id), files)


async def update_outs(
    ctx: Ctx, row: repo.IssueRow, updates: list[repo.UpdateRow], files: Files | None = None
) -> list[IssueUpdateOut]:
    involved: set[UUID | None] = {u.author_user_id for u in updates}
    involved |= {u.handler_user_id for u in updates}
    people = await load_people(ctx, row.property_id, involved)
    grouped = await _files_by_update(ctx, row.id, files)
    return [
        IssueUpdateOut(
            id=u.id,
            kind=u.kind,
            author=PersonOut(
                name=people.name(u.author_user_id),
                role_label=people.label(u.author_user_id),
                is_me=u.author_user_id == ctx.user_id,
            ),
            from_status=u.from_status,
            to_status=u.to_status,
            priority=u.priority,
            handler_name=people.name(u.handler_user_id) if u.handler_user_id else None,
            body="" if u.blanked_at else u.body,
            blanked=u.blanked_at is not None,
            files=[evidence.to_out(f) for f in grouped.get(u.id, [])],
            created_at=u.created_at,
        )
        for u in updates
    ]


async def list_updates(
    ctx: Ctx, issue_id: UUID, *, cursor: str | None, limit: int, files: Files | None = None
) -> Page[IssueUpdateOut]:
    """The timeline, oldest first (spec 7.1)."""
    row = await visible_row(ctx, issue_id)
    after = decode_id_cursor(cursor) if cursor else None
    updates = await repo.list_updates(ctx.db, issue_id, after=after, limit=limit)
    more = len(updates) > limit
    updates = updates[:limit]
    items = await update_outs(ctx, row, updates, files)
    next_cursor = encode_cursor(updates[-1].created_at, str(updates[-1].id)) if more else None
    return Page[IssueUpdateOut](items=items, next_cursor=next_cursor)
````

Diff for `backend/app/main.py`:

````diff
diff --git a/backend/app/main.py b/backend/app/main.py
index 7b92174..1b8a1a3 100644
--- a/backend/app/main.py
+++ b/backend/app/main.py
@@ -32,6 +32,7 @@ from app.core.redis import build_redis
 from app.core.scanning import build_scanner
 from app.evidence.router import router as evidence_router
 from app.issues.resolver import IssueResolver
+from app.issues.router import router as issues_router
 from app.listings.public_router import router as public_listings_router
 from app.listings.resolver import ListingResolver
 from app.listings.router import router as listings_router
@@ -146,6 +147,7 @@ def create_app(
     app.include_router(messages_router)
     register_resolver("conversation", ConversationResolver())
     # Issues and complaints (spec 8a): the resolvers are shared by the evidence files of both.
+    app.include_router(issues_router)
     register_resolver("issue", IssueResolver())
     register_resolver("complaint", ComplaintResolver())
     app.include_router(evidence_router)
````

- [ ] **Step 4: Run the tests and the gate**

```bash
cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest -q --deselect tests/integration/test_deps.py::test_rotated_token_is_saved_even_if_the_request_is_cancelled
```

Expected: the full backend suite passes.

- [ ] **Step 5: Commit**

```bash
git add backend/app/cases/counters.py backend/app/cases/limits.py backend/app/cases/people.py backend/app/cases/schemas.py backend/app/issues/repository.py backend/app/issues/router.py backend/app/issues/schemas.py backend/app/issues/service.py backend/app/main.py backend/tests/integration/test_issues_api.py backend/tests/isolation/test_isolation_matrix.py
git commit -m "feat(issues): report, record, list, detail and timeline" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```


### Task B-4: Issue updates: comments, status changes, resolve note, reopen, priority, handler and /handlers

Updaters (the managing side and agency landlords, `issues.update`) add updates with an optional status change and files; Resolved needs a note; tenants on an active tenancy add comments; tenants and updaters reopen a resolved issue with a reason. The managing side (`issues.manage`) sets the priority and the handler, chosen from `GET /handlers?for=issues|complaints`. The first update by someone other than the reporter sets `first_response_at`. Unchanged PATCH values write nothing. Updates carry the per-person `case-update` limit. Audit metadata follows spec 10.1.

**Files:**

- Create: `backend/app/cases/router.py`
- Modify: `backend/app/cases/schemas.py`
- Modify: `backend/app/issues/router.py`
- Modify: `backend/app/issues/schemas.py`
- Modify: `backend/app/issues/service.py`
- Modify: `backend/app/main.py`
- Create: `backend/tests/integration/test_issue_updates_api.py`
- Modify: `backend/tests/isolation/test_isolation_matrix.py`

**Interfaces:**

- `app.issues.schemas`: `IssueUpdateIn(body, status, file_ids)`, `IssueReopenIn(reason, file_ids)`, `IssuePatchIn(priority, handler_user_id)`, `IssueFileIn(filename, size_bytes)`; `app.cases.schemas.HandlerOut(user_id, name)`.
- `app.issues.service`: `presign_for`, `add_update`, `reopen`, `patch_issue`, `update_out`.
- Routes: `POST /issues/{issue_id}/files/presign`, `POST /issues/{issue_id}/updates` (201), `POST /issues/{issue_id}/reopen` (201), `PATCH /issues/{issue_id}` (`issues.update`; the handler needs `issues.manage`), `GET /handlers?for=` (`issues.manage` or `complaints.manage`, in `AGENCY_SCOPED_EXEMPT`).

- [ ] **Step 1: Write the tests**

New file `backend/tests/integration/test_issue_updates_api.py`:

````python
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient, Response
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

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
    assert r.status_code == 403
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
````

Diff for `backend/tests/isolation/test_isolation_matrix.py`:

````diff
diff --git a/backend/tests/isolation/test_isolation_matrix.py b/backend/tests/isolation/test_isolation_matrix.py
index 2b1cc63..b8c2832 100644
--- a/backend/tests/isolation/test_isolation_matrix.py
+++ b/backend/tests/isolation/test_isolation_matrix.py
@@ -604,6 +604,15 @@ RECORD_ENDPOINTS: list[tuple[str, str, Any, str]] = [
     ),
     ("GET", "/api/v1/issues/{issue}", None, "issues.view"),
     ("GET", "/api/v1/issues/{issue}/updates", None, "issues.view"),
+    ("POST", "/api/v1/issues/{issue}/updates", {"body": "Hi"}, "issues.view"),
+    ("POST", "/api/v1/issues/{issue}/reopen", {"reason": "Hi"}, "issues.view"),
+    ("PATCH", "/api/v1/issues/{issue}", {"priority": "high"}, "issues.update"),
+    (
+        "POST",
+        "/api/v1/issues/{issue}/files/presign",
+        {"filename": "a.jpg", "size_bytes": 10},
+        "issues.view",
+    ),
     ("POST", "/api/v1/evidence/{evidence}/confirm", None, "issues.view"),
     ("GET", "/api/v1/evidence/{evidence}/download", None, "issues.view"),
     ("GET", "/api/v1/evidence/{evidence}/thumbnail", None, "issues.view"),
@@ -734,6 +743,9 @@ AGENCY_SCOPED_EXEMPT = {
     ("GET", "/api/v1/me/notification-preferences"),
     ("PUT", "/api/v1/me/notification-preferences"),
     ("GET", "/api/v1/me/notification-deliveries"),
+    # Managing-side members of the active workspace (spec 8a, 7.1): no record id. Tested in
+    # test_issue_updates_api.py.
+    ("GET", "/api/v1/handlers"),
 }
 # Sign-in and session routes: no agency records (part A tests cover them).
 AUTH_EXEMPT = {
````

- [ ] **Step 2: Run them and see them fail**

```bash
cd backend && uv run pytest tests/integration/test_issue_updates_api.py tests/isolation/test_isolation_matrix.py -q
```

Expected: the update, reopen, PATCH and `/handlers` requests answer 404 or 405; the matrix fails on the unclassified routes.

- [ ] **Step 3: Implement**

New file `backend/app/cases/router.py`:

````python
from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select

from app.access.models import User
from app.auth.deps import Ctx, require
from app.cases.people import active_holders
from app.cases.schemas import HandlerOut
from app.core.errors import Forbidden

router = APIRouter(prefix="/api/v1", tags=["cases"])


@router.get("/handlers", response_model=list[HandlerOut])
async def list_handlers(
    for_: Literal["issues", "complaints"] = Query(alias="for"),
    ctx: Ctx = Depends(require("issues.manage", "complaints.manage")),
) -> list[HandlerOut]:
    """Managing-side members of the workspace who can handle issues or complaints, by name."""
    permission = f"{for_}.manage"
    if not ctx.has(permission):
        raise Forbidden("You cannot assign handlers here")
    rows = await ctx.db.execute(
        select(User.id, User.full_name)
        .where(User.id.in_(active_holders(permission, ctx.agency_id)))
        .order_by(User.full_name, User.id)
    )
    return [HandlerOut(user_id=r[0], name=r[1]) for r in rows]
````

Diff for `backend/app/cases/schemas.py`:

````diff
diff --git a/backend/app/cases/schemas.py b/backend/app/cases/schemas.py
index 4ea05aa..6e2b4b2 100644
--- a/backend/app/cases/schemas.py
+++ b/backend/app/cases/schemas.py
@@ -1,3 +1,5 @@
+from uuid import UUID
+
 from pydantic import BaseModel
 
 from app.cases.people import RoleLabel
@@ -9,3 +11,10 @@ class PersonOut(BaseModel):
     name: str
     role_label: RoleLabel
     is_me: bool
+
+
+class HandlerOut(BaseModel):
+    """A managing-side member who can be chosen as a handler."""
+
+    user_id: UUID
+    name: str
````

Diff for `backend/app/issues/router.py`:

````diff
diff --git a/backend/app/issues/router.py b/backend/app/issues/router.py
index a2250c4..1f52f78 100644
--- a/backend/app/issues/router.py
+++ b/backend/app/issues/router.py
@@ -11,11 +11,15 @@ from app.evidence.schemas import EvidencePresignOut
 from app.issues import service
 from app.issues.schemas import (
     IssueCategory,
+    IssueFileIn,
     IssueIn,
     IssueListItem,
     IssueOut,
+    IssuePatchIn,
     IssuePriority,
+    IssueReopenIn,
     IssueStatus,
+    IssueUpdateIn,
     IssueUpdateOut,
     NewIssueFileIn,
 )
@@ -107,3 +111,64 @@ async def list_issue_updates(
     if files is not None:
         await ctx.db.commit()
     return out
+
+
+@router.post("/issues/{issue_id}/files/presign", response_model=EvidencePresignOut)
+async def presign_issue_file(
+    issue_id: UUID,
+    body: IssueFileIn,
+    request: Request,
+    store: DocumentStore = Depends(get_documents),
+    ctx: Ctx = Depends(require("issues.view")),
+) -> EvidencePresignOut:
+    return await service.presign_for(ctx, request, store, issue_id, body)
+
+
+@router.post(
+    "/issues/{issue_id}/updates",
+    response_model=IssueUpdateOut,
+    status_code=201,
+    dependencies=WRITE_LIMIT,
+)
+async def add_issue_update(
+    issue_id: UUID,
+    body: IssueUpdateIn,
+    request: Request,
+    ctx: Ctx = Depends(require("issues.view")),
+) -> IssueUpdateOut:
+    await limits.check(request, "case-update", ctx.user_id)
+    row, created = await service.add_update(ctx, issue_id, body)
+    out = await service.update_out(ctx, row, created)
+    await ctx.db.commit()
+    await limits.count(request, "case-update", ctx.user_id)
+    return out
+
+
+@router.post(
+    "/issues/{issue_id}/reopen",
+    response_model=IssueUpdateOut,
+    status_code=201,
+    dependencies=WRITE_LIMIT,
+)
+async def reopen_issue(
+    issue_id: UUID,
+    body: IssueReopenIn,
+    request: Request,
+    ctx: Ctx = Depends(require("issues.view")),
+) -> IssueUpdateOut:
+    await limits.check(request, "case-update", ctx.user_id)
+    row, created = await service.reopen(ctx, issue_id, body)
+    out = await service.update_out(ctx, row, created)
+    await ctx.db.commit()
+    await limits.count(request, "case-update", ctx.user_id)
+    return out
+
+
+@router.patch("/issues/{issue_id}", response_model=IssueOut)
+async def patch_issue(
+    issue_id: UUID, body: IssuePatchIn, ctx: Ctx = Depends(require("issues.update"))
+) -> IssueOut:
+    await service.patch_issue(ctx, issue_id, body)
+    out = await service.get_issue(ctx, issue_id)
+    await ctx.db.commit()
+    return out
````

Diff for `backend/app/issues/schemas.py`:

````diff
diff --git a/backend/app/issues/schemas.py b/backend/app/issues/schemas.py
index 89a649a..34c943b 100644
--- a/backend/app/issues/schemas.py
+++ b/backend/app/issues/schemas.py
@@ -102,3 +102,29 @@ class IssueUpdateOut(BaseModel):
     blanked: bool
     files: list[FileOut]
     created_at: datetime
+
+
+class IssueUpdateIn(BaseModel):
+    """A comment, a status change, or both in one update (spec 7.1). The body is required for a
+    comment and for `resolved`; lengths are checked by the service."""
+
+    body: str = Field(default="", max_length=20000)
+    status: IssueStatus | None = None
+    file_ids: list[UUID] = Field(default_factory=list, max_length=50)
+
+
+class IssueReopenIn(BaseModel):
+    reason: str = Field(max_length=20000)
+    file_ids: list[UUID] = Field(default_factory=list, max_length=50)
+
+
+class IssuePatchIn(BaseModel):
+    """Either or both; `handler_user_id: null` unassigns. A field left out is not changed."""
+
+    priority: IssuePriority | None = None
+    handler_user_id: UUID | None = None
+
+
+class IssueFileIn(BaseModel):
+    filename: str = Field(min_length=1, max_length=255)
+    size_bytes: int = Field(ge=1)
````

Diff for `backend/app/issues/service.py`:

````diff
diff --git a/backend/app/issues/service.py b/backend/app/issues/service.py
index cb52063..cdc2133 100644
--- a/backend/app/issues/service.py
+++ b/backend/app/issues/service.py
@@ -11,6 +11,7 @@ addresses.
 from uuid import UUID
 
 from fastapi import Request
+from sqlalchemy import func
 
 from app.access.resources import require_resource, visible_ids
 from app.access.service import audit
@@ -35,9 +36,13 @@ from app.issues.models import (
     Issue,
 )
 from app.issues.schemas import (
+    IssueFileIn,
     IssueIn,
     IssueListItem,
     IssueOut,
+    IssuePatchIn,
+    IssueReopenIn,
+    IssueUpdateIn,
     IssueUpdateOut,
     NewIssueFileIn,
 )
@@ -51,6 +56,11 @@ ARCHIVED = "This property is archived"
 CHOOSE_CATEGORY = "Choose a category"
 TITLE_MESSAGE = "Enter a short summary of up to 120 characters"
 DESCRIPTION_MESSAGE = "Describe the problem in up to 5,000 characters"
+NOTE_REQUIRED = "Add a note to explain this change"
+BODY_TOO_LONG = "Enter up to 5,000 characters"
+CANNOT_UPDATE = "You cannot update this issue"
+ONLY_RESOLVED = "Only a resolved issue can be reopened"
+NOT_TEAM = "Choose someone from your team"
 STATUS_LABELS = {
     "submitted": "submitted",
     "under_review": "under review",
@@ -382,3 +392,236 @@ async def list_updates(
     items = await update_outs(ctx, row, updates, files)
     next_cursor = encode_cursor(updates[-1].created_at, str(updates[-1].id)) if more else None
     return Page[IssueUpdateOut](items=items, next_cursor=next_cursor)
+
+
+def _status_label(status: str) -> str:
+    return STATUS_LABELS[status]
+
+
+def _check_body(body: str, *, required: bool, field: str = "body") -> str:
+    clean = body.strip()
+    if len(clean) > MAX_TEXT:
+        raise invalid(field, BODY_TOO_LONG, None)
+    if required and not clean:
+        raise invalid(field, NOTE_REQUIRED, None)
+    return clean
+
+
+async def _lock(ctx: Ctx, row: repo.IssueRow) -> tuple[str, str | None]:
+    """Lock in the order property, tenancy, issue (sub-project 2) and return the issue's
+    current status and its tenancy's status, read inside the transaction."""
+    await repo.lock_property(ctx.db, row.property_id)
+    tenancy_status = (
+        await repo.lock_tenancy(ctx.db, row.tenancy_id) if row.tenancy_id is not None else None
+    )
+    return await repo.lock_issue(ctx.db, row.id), tenancy_status
+
+
+async def _may_add(ctx: Ctx, row: repo.IssueRow, action: str) -> bool:
+    """Whether the caller may add to the issue (spec 6.2): updaters at any time, a tenant of
+    the issue's tenancy while it is active. Returns True for an updater. Refuses others with a
+    403 (audited) and a tenant of an ended tenancy with a 409."""
+    if ctx.has("issues.update"):
+        return True
+    if row.tenancy_id is None or not await repo.is_tenant_of(ctx.db, row.tenancy_id, ctx.user_id):
+        await refuse(ctx, action, KIND, row.id, CANNOT_UPDATE)
+    if row.tenancy_status != "active":
+        raise Conflict(NOT_ACTIVE)
+    return False
+
+
+async def presign_for(
+    ctx: Ctx, request: Request, store: DocumentStore, issue_id: UUID, body: IssueFileIn
+) -> EvidencePresignOut:
+    """A file for a later update on this issue (spec 7.1): whoever may comment on it."""
+    row = await visible_row(ctx, issue_id)
+    await _may_add(ctx, row, "issue.update")
+    staging = Staging(
+        subject_type=KIND, property_id=row.property_id, tenancy_id=row.tenancy_id, record_id=row.id
+    )
+    return await evidence.presign(
+        ctx,
+        request,
+        store,
+        staging,
+        EvidencePresignIn(filename=body.filename, size_bytes=body.size_bytes),
+    )
+
+
+async def _write(
+    ctx: Ctx,
+    row: repo.IssueRow,
+    *,
+    kind: str,
+    updater: bool,
+    issue_values: dict[str, object],
+    file_ids: list[UUID] | None = None,
+    **update_values: object,
+) -> repo.UpdateRow:
+    """Insert one update, link its files, and move the issue's activity time (and its first
+    response time on an updater's first update)."""
+    update_id = await repo.insert_update(
+        ctx.db,
+        {
+            "agency_id": ctx.agency_id,
+            "issue_id": row.id,
+            "author_user_id": ctx.user_id,
+            "kind": kind,
+            **update_values,
+        },
+    )
+    if file_ids:
+        await evidence.link(
+            ctx,
+            file_ids,
+            subject_type=KIND,
+            property_id=row.property_id,
+            record_id=row.id,
+            update_id=update_id,
+        )
+    values = dict(issue_values)
+    if updater and row.first_response_at is None and row.reported_by != ctx.user_id:
+        values["first_response_at"] = func.now()
+    await repo.set_issue(ctx.db, row.id, values)
+    created = await repo.get_update(ctx.db, row.id, update_id)
+    if created is None:  # pragma: no cover - inserted above in this transaction
+        raise NotFound("issue not found")
+    return created
+
+
+async def add_update(
+    ctx: Ctx, issue_id: UUID, body: IssueUpdateIn
+) -> tuple[repo.IssueRow, repo.UpdateRow]:
+    """A comment, or a status change with an optional note (required for `resolved`), as one
+    update. The caller notifies, commits and counts the rate limit."""
+    row = await visible_row(ctx, issue_id)
+    updater = await _may_add(ctx, row, "issue.update")
+    if body.status is not None and not updater:
+        await refuse(ctx, "issue.update", KIND, row.id, CANNOT_UPDATE)
+    status, tenancy_status = await _lock(ctx, row)
+    if not updater and tenancy_status != "active":
+        raise Conflict(NOT_ACTIVE)
+    if body.status is None:
+        note = _check_body(body.body, required=True)
+        created = await _write(
+            ctx,
+            row,
+            kind="comment",
+            updater=updater,
+            issue_values={},
+            file_ids=body.file_ids,
+            body=note,
+        )
+        await _audit(
+            ctx,
+            "issue.update",
+            row.id,
+            update_id=str(created.id),
+            kind="comment",
+            from_status=None,
+            to_status=None,
+            file_count=len(body.file_ids),
+        )
+        return row, created
+    if body.status == status:
+        raise Conflict(f"This issue is already {_status_label(status)}")
+    if body.status not in SETTABLE_STATUSES:
+        raise Conflict(f"You cannot move this issue to {_status_label(body.status)}")
+    note = _check_body(body.body, required=body.status == "resolved")
+    created = await _write(
+        ctx,
+        row,
+        kind="status_change",
+        updater=updater,
+        issue_values={
+            "status": body.status,
+            "resolved_at": func.now() if body.status == "resolved" else None,
+        },
+        file_ids=body.file_ids,
+        from_status=status,
+        to_status=body.status,
+        body=note,
+    )
+    await _audit(
+        ctx,
+        "issue.update",
+        row.id,
+        update_id=str(created.id),
+        kind="status_change",
+        from_status=status,
+        to_status=body.status,
+        file_count=len(body.file_ids),
+    )
+    return row, created
+
+
+async def reopen(
+    ctx: Ctx, issue_id: UUID, body: IssueReopenIn
+) -> tuple[repo.IssueRow, repo.UpdateRow]:
+    """A tenant of the active tenancy or an updater says a resolved issue is not fixed."""
+    row = await visible_row(ctx, issue_id)
+    updater = await _may_add(ctx, row, "issue.reopen")
+    status, tenancy_status = await _lock(ctx, row)
+    if not updater and tenancy_status != "active":
+        raise Conflict(NOT_ACTIVE)
+    if status != "resolved":
+        raise Conflict(ONLY_RESOLVED)
+    reason = _check_body(body.reason, required=True, field="reason")
+    created = await _write(
+        ctx,
+        row,
+        kind="status_change",
+        updater=updater,
+        issue_values={"status": "reopened", "resolved_at": None},
+        file_ids=body.file_ids,
+        from_status="resolved",
+        to_status="reopened",
+        body=reason,
+    )
+    await _audit(ctx, "issue.reopen", row.id, update_id=str(created.id))
+    return row, created
+
+
+async def patch_issue(ctx: Ctx, issue_id: UUID, body: IssuePatchIn) -> UUID:
+    """Priority (updaters) and handler (the managing side); each change writes its own update
+    row. An unchanged value writes nothing."""
+    row = await visible_row(ctx, issue_id)
+    fields = body.model_fields_set
+    if "handler_user_id" in fields and not ctx.has("issues.manage"):
+        await refuse(ctx, "issue.assign", KIND, row.id, CANNOT_UPDATE)
+    if "priority" in fields and body.priority is None:
+        raise invalid("priority", "Choose a priority", None)
+    await _lock(ctx, row)
+    current = await repo.get_issue(ctx.db, row.id)  # read again under the lock
+    if current is None:  # pragma: no cover - checked by the resolver above
+        raise NotFound("issue not found")
+    if "priority" in fields and body.priority != current.priority:
+        await _write(
+            ctx,
+            current,
+            kind="priority_change",
+            updater=True,
+            issue_values={"priority": body.priority},
+            priority=body.priority,
+        )
+        await _audit(ctx, "issue.priority", row.id, priority=body.priority)
+    if "handler_user_id" in fields and body.handler_user_id != current.handler_user_id:
+        handler = body.handler_user_id
+        if handler is not None and not await is_active_holder(
+            ctx.db, ctx.agency_id, handler, "issues.manage"
+        ):
+            raise invalid("handler_user_id", NOT_TEAM, str(handler))
+        await _write(
+            ctx,
+            current,
+            kind="handler_change",
+            updater=True,
+            issue_values={"handler_user_id": handler},
+            handler_user_id=handler,
+        )
+        await _audit(ctx, "issue.assign", row.id, handler_user_id=str(handler) if handler else None)
+    return row.id
+
+
+async def update_out(ctx: Ctx, row: repo.IssueRow, update_row: repo.UpdateRow) -> IssueUpdateOut:
+    return (await update_outs(ctx, row, [update_row]))[0]
````

Diff for `backend/app/main.py`:

````diff
diff --git a/backend/app/main.py b/backend/app/main.py
index 1b8a1a3..6016639 100644
--- a/backend/app/main.py
+++ b/backend/app/main.py
@@ -18,6 +18,7 @@ from app.auth.idp import CognitoIdentityProvider, IdentityProvider
 from app.auth.oidc import OidcClient
 from app.auth.router import router as auth_router
 from app.auth.sessions import SessionStore
+from app.cases.router import router as cases_router
 from app.complaints.resolver import ComplaintResolver
 from app.core.config import Settings, get_settings
 from app.core.db import build_engine, build_sessionmaker
@@ -148,6 +149,7 @@ def create_app(
     register_resolver("conversation", ConversationResolver())
     # Issues and complaints (spec 8a): the resolvers are shared by the evidence files of both.
     app.include_router(issues_router)
+    app.include_router(cases_router)
     register_resolver("issue", IssueResolver())
     register_resolver("complaint", ComplaintResolver())
     app.include_router(evidence_router)
````

- [ ] **Step 4: Run the tests and the gate**

```bash
cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest -q --deselect tests/integration/test_deps.py::test_rotated_token_is_saved_even_if_the_request_is_cancelled
```

Expected: the full backend suite passes.

- [ ] **Step 5: Commit**

```bash
git add backend/app/cases/router.py backend/app/cases/schemas.py backend/app/issues/router.py backend/app/issues/schemas.py backend/app/issues/service.py backend/app/main.py backend/tests/integration/test_issue_updates_api.py backend/tests/isolation/test_isolation_matrix.py
git commit -m "feat(issues): updates, status changes, reopen, priority, handlers" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```


### Task B-5: Complaints: raise, record on behalf, list, detail per visibility level and timeline

Tenants raise a complaint on their own active tenancy; the managing side records one on behalf of a tenant of the tenancy with the date received (today when omitted; never in the future). Complaints get the next `CMP-` reference and their staged files; there is no default deadline (D16). The complaint resolver decides the level: the managing side and the complainant see the full complaint, landlords of the property a summary without text, others nothing. A landlord asking for the full record is answered with the summary shape; the timeline is refused to them (403 "You can see a summary of this complaint only"), and complainants see shared entries only.

**Files:**

- Create: `backend/app/complaints/repository.py`
- Create: `backend/app/complaints/router.py`
- Create: `backend/app/complaints/schemas.py`
- Create: `backend/app/complaints/service.py`
- Modify: `backend/app/main.py`
- Create: `backend/tests/integration/test_complaints_api.py`
- Modify: `backend/tests/isolation/test_isolation_matrix.py`

**Interfaces:**

- `app.complaints.schemas`: `ComplaintIn`, `NewComplaintFileIn`, `ComplaintSummaryOut` (`level = "summary"`), `ComplainantOut`, `ComplaintListItem` (`level`, `title` null at summary level), `ComplaintOut` (`level = "full"`), `ComplaintUpdateOut`.
- `app.complaints.service`: `presign_new`, `create_complaint`, `visible`, `full_row`, `summary_out`, `list_complaints`, `build_out`, `get_complaint`, `update_outs`, `list_updates`.
- Routes: `GET /complaints`, `POST /complaints/files/presign`, `POST /complaints` (201), `GET /complaints/{complaint_id}` (`ComplaintOut | ComplaintSummaryOut`), `GET /complaints/{complaint_id}/updates`.

- [ ] **Step 1: Write the tests**

New file `backend/tests/integration/test_complaints_api.py`:

````python
from datetime import date, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from app.evidence.files import incoming_key
from app.viewings.rules import london_today
from tests.factories import (
    add_tenancy_tenant,
    audit_rows,
    create_complaint,
    create_complaint_update,
    create_evidence,
    create_membership,
    create_user,
)
from tests.fakes import FakeDocumentStore, FakeIdentityProvider
from tests.integration.test_conversations_api import _exec, _h, _world
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
END_TENANCY = (
    "UPDATE tenancies SET status = 'ended', ended_on = start_date, end_reason = 'other' "
    "WHERE id = :t"
)


def complaint_body(tenancy: UUID, **extra: Any) -> dict[str, Any]:
    return {
        "tenancy_id": str(tenancy),
        "category": "communication",
        "title": "No reply for three weeks",
        "description": "I reported the boiler three weeks ago and nobody has replied.",
    } | extra


async def _co_tenant(
    issuer: FakeIssuer, idp: FakeIdentityProvider, engine: AsyncEngine, w: dict[str, Any]
) -> tuple[UUID, dict[str, str]]:
    user = await create_user(engine, sub=f"sub-{uuid4()}", full_name="Cleo Cotenant")
    await create_membership(engine, w["agency"], user, "tenant")
    await add_tenancy_tenant(engine, w["agency"], w["tenancy"], user_id=user)
    return user, await _h(issuer, idp, engine, "tenant", w["agency"], user)


async def test_a_tenant_raises_a_complaint_with_evidence(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    r = await client.post(
        "/api/v1/complaints/files/presign",
        headers=w["tenant_h"],
        json={"tenancy_id": str(w["tenancy"]), "filename": "letter.pdf", "size_bytes": 100},
    )
    assert r.status_code == 200, r.text
    file_id = r.json()["file_id"]
    documents.objects[incoming_key(w["agency"], UUID(file_id))] = b"%PDF-1.7\nletter"
    r = await client.post(f"/api/v1/evidence/{file_id}/confirm", headers=w["tenant_h"])
    assert r.status_code == 200, r.text
    r = await client.post(
        "/api/v1/complaints",
        headers=w["tenant_h"],
        json=complaint_body(
            w["tenancy"],
            file_ids=[file_id],
            # Tenants cannot choose these; they are ignored.
            complainant_user_id=str(w["other_tenant"]),
            received_on="2020-01-01",
        ),
    )
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["level"] == "full" and out["reference"] == "CMP-00001"
    assert (out["status"], out["category"]) == ("submitted", "communication")
    assert out["received_on"] == str(london_today())
    assert out["complainant"] == {"name": "Tom Tenant", "is_me": True}
    assert out["recorded_by_role"] == "Tenant"
    assert [f["id"] for f in out["files"]] == [file_id]
    assert (out["handler_name"], out["handler_user_id"]) == (None, None)
    assert (out["can_comment"], out["can_manage"], out["overdue"]) == (True, False, False)
    audits = await audit_rows(migrator_engine, w["agency"], "complaint.raise")
    assert audits[0]["metadata"] == {
        "property_id": str(w["property"]),
        "tenancy_id": str(w["tenancy"]),
        "category": "communication",
        "on_behalf": False,
    }
    assert "boiler" not in str(audits)
    # Complaint numbers are their own sequence.
    r = await client.post(
        "/api/v1/complaints", headers=w["tenant_h"], json=complaint_body(w["tenancy"])
    )
    assert r.json()["reference"] == "CMP-00002"


async def test_the_managing_side_records_a_complaint_on_a_tenants_behalf(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    received = london_today() - timedelta(days=3)
    body = complaint_body(
        w["tenancy"], complainant_user_id=str(w["tenant"]), received_on=str(received)
    )
    r = await client.post("/api/v1/complaints", headers=w["staff"], json=body)
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["received_on"] == str(received) and out["recorded_by_role"] == "Agent"
    assert out["complainant"]["is_me"] is False and out["can_manage"] is True
    # The complainant sees it as their own.
    r = await client.get(f"/api/v1/complaints/{out['id']}", headers=w["tenant_h"])
    assert r.json()["complainant"]["is_me"] is True and r.json()["can_comment"] is True
    tomorrow = london_today() + timedelta(days=1)
    for extra, field, message in (
        (
            {"received_on": str(tomorrow)},
            "received_on",
            "The date received cannot be in the future",
        ),
        (
            {"complainant_user_id": str(w["other_tenant"])},
            "complainant_user_id",
            "Choose a tenant of this tenancy",
        ),
        ({"complainant_user_id": None}, "complainant_user_id", "Choose a tenant of this tenancy"),
        ({"category": "noise"}, "category", "Choose a category"),
    ):
        r = await client.post("/api/v1/complaints", headers=w["staff"], json=body | extra)
        assert r.status_code == 422, extra
        assert r.json()["errors"][0]["msg"] == message
        assert r.json()["errors"][0]["loc"][-1] == field
    # Ended tenancies take recorded complaints, never raised ones.
    await _exec(migrator_engine, w["agency"], END_TENANCY, t=w["tenancy"])
    r = await client.post(
        "/api/v1/complaints", headers=w["tenant_h"], json=complaint_body(w["tenancy"])
    )
    assert r.status_code == 409
    assert r.json()["detail"] == "This tenancy is not active, so you cannot add to it"
    r = await client.post("/api/v1/complaints", headers=w["staff"], json=body)
    assert r.status_code == 201
    draft = await _world(issuer, idp, migrator_engine, tenancy_status="draft")
    r = await client.post(
        "/api/v1/complaints",
        headers=draft["staff"],
        json=complaint_body(draft["tenancy"], complainant_user_id=str(draft["tenant"])),
    )
    assert r.status_code == 409


async def test_raising_is_refused_where_the_spec_says(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    r = await client.post(
        "/api/v1/complaints", headers=w["tenant_h"], json=complaint_body(w["other_tenancy"])
    )
    assert r.status_code == 404 and r.json()["detail"] == "tenancy not found"
    r = await client.post(
        "/api/v1/complaints", headers=w["landlord_h"], json=complaint_body(w["tenancy"])
    )
    assert r.status_code == 403
    for field, value, message in (
        ("title", "", "Enter a short summary of up to 120 characters"),
        ("description", "x" * 5001, "Describe the problem in up to 5,000 characters"),
    ):
        r = await client.post(
            "/api/v1/complaints",
            headers=w["tenant_h"],
            json=complaint_body(w["tenancy"], **{field: value}),
        )
        assert r.status_code == 422 and r.json()["errors"][0]["msg"] == message


async def test_each_audience_sees_the_complaint_at_its_level(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    a = w["agency"]
    _, co_h = await _co_tenant(issuer, idp, migrator_engine, w)
    complaint = await create_complaint(
        migrator_engine,
        a,
        w["property"],
        w["tenancy"],
        w["tenant"],
        response_due_on=date(2020, 1, 1),
        handler_user_id=w["staff_user"],
    )
    await create_complaint_update(migrator_engine, a, complaint, w["staff_user"], body="Sorry")
    await create_complaint_update(
        migrator_engine, a, complaint, w["staff_user"], kind="internal_note", body="Landlord slow"
    )
    url = f"/api/v1/complaints/{complaint}"
    full = (await client.get(url, headers=w["tenant_h"])).json()
    assert full["level"] == "full" and full["title"] and full["overdue"] is True
    assert full["handler_name"] is None  # never shown to the complainant
    staff = (await client.get(url, headers=w["staff"])).json()
    assert staff["handler_name"] is not None and staff["handler_user_id"] == str(w["staff_user"])
    summary = (await client.get(url, headers=w["landlord_h"])).json()
    assert summary["level"] == "summary"
    assert set(summary) == {
        "level",
        "id",
        "reference",
        "category",
        "status",
        "property_id",
        "address",
        "received_on",
        "response_due_on",
        "overdue",
        "outcome",
        "closed_at",
    }
    # Co-tenants and other tenants see nothing (spec D13).
    for headers in (co_h, w["other_tenant_h"]):
        r = await client.get(url, headers=headers)
        assert r.status_code == 404 and r.json()["detail"] == "complaint not found"
    # The timeline: internal entries are filtered for the complainant before paging.
    r = await client.get(f"{url}/updates", headers=w["staff"])
    assert [i["kind"] for i in r.json()["items"]] == ["submitted", "response", "internal_note"]
    assert r.json()["items"][2]["visibility"] == "internal"
    r = await client.get(f"{url}/updates?limit=2", headers=w["tenant_h"])
    assert [i["kind"] for i in r.json()["items"]] == ["submitted", "response"]
    assert r.json()["next_cursor"] is None
    r = await client.get(f"{url}/updates", headers=w["landlord_h"])
    assert r.status_code == 403
    assert r.json()["detail"] == "You can see a summary of this complaint only"
    denied = await audit_rows(migrator_engine, a, "complaint.timeline")
    assert [(d["outcome"], d["target_id"]) for d in denied] == [("denied", str(complaint))]
    assert (await client.get(f"{url}/updates", headers=co_h)).status_code == 404
    # A complainant removed from the tenancy loses access at once.
    await _exec(migrator_engine, a, "DELETE FROM tenancy_tenants WHERE user_id = :u", u=w["tenant"])
    assert (await client.get(url, headers=w["tenant_h"])).status_code == 404


async def test_lists_show_each_row_at_the_callers_level(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    a = w["agency"]
    co_user, co_h = await _co_tenant(issuer, idp, migrator_engine, w)
    mine = await create_complaint(
        migrator_engine, a, w["property"], w["tenancy"], w["tenant"], title="Mine"
    )
    theirs = await create_complaint(
        migrator_engine,
        a,
        w["property"],
        w["tenancy"],
        co_user,
        title="Theirs",
        status="closed",
        outcome="upheld",
        response_due_on=date(2020, 1, 1),
    )
    elsewhere = await create_complaint(
        migrator_engine,
        a,
        w["other_property"],
        w["other_tenancy"],
        w["other_tenant"],
        response_due_on=date(2020, 1, 1),
        handler_user_id=w["staff_user"],
        category="deposit",
    )

    async def rows(headers: dict[str, str], query: str = "") -> dict[str, dict[str, Any]]:
        r = await client.get(f"/api/v1/complaints{query}", headers=headers)
        assert r.status_code == 200, r.text
        return {i["id"]: i for i in r.json()["items"]}

    staff = await rows(w["staff"])
    assert set(staff) == {str(mine), str(theirs), str(elsewhere)}
    assert all(i["level"] == "full" and i["title"] for i in staff.values())
    assert staff[str(elsewhere)]["handler_name"] is not None
    assert list(await rows(w["tenant_h"])) == [str(mine)]
    assert list(await rows(co_h)) == [str(theirs)]
    landlord = await rows(w["landlord_h"])
    assert set(landlord) == {str(mine), str(theirs)}
    assert all(i["level"] == "summary" and i["title"] is None for i in landlord.values())
    assert all(i["handler_name"] is None for i in landlord.values())
    assert list(await rows(w["staff"], "?overdue=true")) == [str(elsewhere)]  # closed is not
    assert list(await rows(w["staff"], "?status=closed")) == [str(theirs)]
    assert list(await rows(w["staff"], "?category=deposit")) == [str(elsewhere)]
    assert list(await rows(w["staff"], "?handler=me")) == [str(elsewhere)]
    assert set(await rows(w["staff"], "?open=true")) == {str(mine), str(elsewhere)}
    assert set(await rows(w["staff"], f"?property_id={w['property']}")) == {str(mine), str(theirs)}
    page = await client.get("/api/v1/complaints?limit=2", headers=w["staff"])
    rest = await client.get(
        f"/api/v1/complaints?limit=2&cursor={page.json()['next_cursor']}", headers=w["staff"]
    )
    assert len(rest.json()["items"]) == 1


async def test_complaint_files_on_shared_and_internal_entries(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    a = w["agency"]
    complaint = await create_complaint(migrator_engine, a, w["property"], w["tenancy"], w["tenant"])
    note = await create_complaint_update(
        migrator_engine, a, complaint, w["staff_user"], kind="internal_note"
    )
    hidden = await create_evidence(
        migrator_engine,
        a,
        w["property"],
        w["staff_user"],
        subject_type="complaint",
        complaint_id=complaint,
        complaint_update_id=note,
    )
    r = await client.get(f"/api/v1/complaints/{complaint}/updates", headers=w["staff"])
    assert [f["id"] for f in r.json()["items"][1]["files"]] == [str(hidden)]
    r = await client.get(f"/api/v1/complaints/{complaint}/updates", headers=w["tenant_h"])
    assert all(i["files"] == [] for i in r.json()["items"])


async def test_people_have_an_hourly_limit_on_new_complaints(
    app: FastAPI,
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Issues and complaints share the per-person limit on new records (spec D23)."""
    w = await _world(issuer, idp, migrator_engine)
    monkeypatch.setattr(app.state.settings, "case_rate_per_hour", 2)
    r = await client.post(
        "/api/v1/issues",
        headers=w["tenant_h"],
        json={
            "tenancy_id": str(w["tenancy"]),
            "category": "other",
            "title": "x",
            "description": "y",
        },
    )
    assert r.status_code == 201
    body = complaint_body(w["tenancy"])
    assert (
        await client.post("/api/v1/complaints", headers=w["tenant_h"], json=body)
    ).status_code == 201
    r = await client.post("/api/v1/complaints", headers=w["tenant_h"], json=body)
    assert r.status_code == 429 and r.headers["Retry-After"] == "3600"
````

Diff for `backend/tests/isolation/test_isolation_matrix.py`:

````diff
diff --git a/backend/tests/isolation/test_isolation_matrix.py b/backend/tests/isolation/test_isolation_matrix.py
index b8c2832..f072c2d 100644
--- a/backend/tests/isolation/test_isolation_matrix.py
+++ b/backend/tests/isolation/test_isolation_matrix.py
@@ -17,6 +17,7 @@ from tests.factories import (
     create_application,
     create_application_check,
     create_attachment,
+    create_complaint,
     create_conversation,
     create_evidence,
     create_issue,
@@ -350,7 +351,8 @@ async def _lettings_world(
     published listing with a photo, an application whose lead is an applicant member, that
     applicant's viewing request for the listing, the draft's agreement under review (its
     unsigned file and the tenant's received signed copy), the tenant's tenancy conversation
-    with one message and its attachment, and the tenant's issue with a clean photo.
+    with one message and its attachment, the tenant's issue with a clean photo, and the
+    tenant's complaint.
     In a self-managed workspace the authority is `landlord` and the owner is a co-landlord
     (as on every property they create)."""
     agency = agency or await create_agency(engine)
@@ -390,6 +392,7 @@ async def _lettings_world(
     evidence = await create_evidence(
         engine, agency, prop, tenant, tenancy_id=tenancy, issue_id=issue
     )
+    complaint = await create_complaint(engine, agency, prop, tenancy, tenant)
     return {
         "agency": agency,
         "property": prop,
@@ -410,6 +413,7 @@ async def _lettings_world(
         "attachment": attachment,
         "issue": issue,
         "evidence": evidence,
+        "complaint": complaint,
     }
 
 
@@ -613,6 +617,20 @@ RECORD_ENDPOINTS: list[tuple[str, str, Any, str]] = [
         {"filename": "a.jpg", "size_bytes": 10},
         "issues.view",
     ),
+    (
+        "POST",
+        "/api/v1/complaints",
+        {"tenancy_id": "{tenancy}", "category": "other", "title": "Hi", "description": "Hello"},
+        "complaints.manage",
+    ),
+    (
+        "POST",
+        "/api/v1/complaints/files/presign",
+        {"tenancy_id": "{tenancy}", "filename": "a.pdf", "size_bytes": 10},
+        "complaints.manage",
+    ),
+    ("GET", "/api/v1/complaints/{complaint}", None, "complaints.view"),
+    ("GET", "/api/v1/complaints/{complaint}/updates", None, "complaints.view"),
     ("POST", "/api/v1/evidence/{evidence}/confirm", None, "issues.view"),
     ("GET", "/api/v1/evidence/{evidence}/download", None, "issues.view"),
     ("GET", "/api/v1/evidence/{evidence}/thumbnail", None, "issues.view"),
@@ -638,11 +656,13 @@ OWN_ROUTES = {
 # Routes that accept a second permission besides their own: the requester cancels their own
 # viewing with viewings.request (spec 2026-12-16 viewings, 6.2); a signer uploads their own
 # signed copy with agreements.sign (spec 2026-12-13 agreements, section 5); a tenant reports
-# an issue with issues.report and evidence files of issues and complaints take either view
-# permission (spec 8a, 6.2 and 7.3).
+# an issue with issues.report and raises a complaint with complaints.raise, and evidence
+# files of issues and complaints take either view permission (spec 8a, 6.2 and 7.3).
 ALSO_ACCEPTS = {
     ("POST", "/api/v1/issues"): "issues.report",
     ("POST", "/api/v1/issues/files/presign"): "issues.report",
+    ("POST", "/api/v1/complaints"): "complaints.raise",
+    ("POST", "/api/v1/complaints/files/presign"): "complaints.raise",
     ("POST", "/api/v1/viewings/{viewing}/cancel"): "viewings.request",
     ("POST", "/api/v1/agreements/{agreement}/files/presign"): "agreements.sign",
     ("POST", "/api/v1/agreements/{agreement}/files"): "agreements.sign",
@@ -678,6 +698,7 @@ LIST_ENDPOINTS: list[tuple[str, str, str]] = [
     ("/api/v1/agreements", "agreements.view", "property_id"),
     ("/api/v1/conversations", "messages.use", "property_id"),
     ("/api/v1/issues", "issues.view", "property_id"),
+    ("/api/v1/complaints", "complaints.view", "property_id"),
 ]
 CREATE_ENDPOINTS: list[tuple[str, str, Any, str]] = [
     (
@@ -977,6 +998,13 @@ SNAPSHOT_SQL: list[tuple[str, str]] = [
         "issue",
     ),
     ("SELECT count(*) FROM issues WHERE property_id = :id", "property"),
+    (
+        "SELECT status, handler_user_id, response_due_on, outcome, title, "
+        "(SELECT count(*) FROM complaint_updates u WHERE u.complaint_id = complaints.id) "
+        "FROM complaints WHERE id = :id",
+        "complaint",
+    ),
+    ("SELECT count(*) FROM complaints WHERE property_id = :id", "property"),
 ]
 
 
@@ -1361,6 +1389,7 @@ async def test_lettings_lists_never_show_other_agency(
         "/api/v1/agreements": "agreement",
         "/api/v1/conversations": "conversation",
         "/api/v1/issues": "issue",
+        "/api/v1/complaints": "complaint",
     }
     for path, permission, filter_name in LIST_ENDPOINTS:
         plain, filtered = path + "?limit=100", f"{path}?{filter_name}={world_b['property']}"
````

- [ ] **Step 2: Run them and see them fail**

```bash
cd backend && uv run pytest tests/integration/test_complaints_api.py tests/isolation/test_isolation_matrix.py -q
```

Expected: `test_complaints_api.py` fails at import (no `app.complaints.service`); the matrix fails on the missing complaint routes.

- [ ] **Step 3: Implement**

New file `backend/app/complaints/repository.py`:

````python
"""Complaint rows (spec 8a, section 5). Every query runs under the agency scope (row-level
security); the resolver narrows further."""

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Select, and_, func, insert, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.complaints.models import Complaint, ComplaintUpdate
from app.properties.address import property_address_expr
from app.properties.models import Property
from app.tenancies.models import Tenancy


@dataclass(frozen=True)
class ComplaintRow:
    id: UUID
    reference_no: int
    property_id: UUID
    tenancy_id: UUID
    complainant_user_id: UUID
    recorded_by: UUID
    received_on: date
    category: str
    title: str
    description: str
    status: str
    handler_user_id: UUID | None
    response_due_on: date | None
    escalated_at: datetime | None
    outcome: str | None
    closed_at: datetime | None
    last_activity_at: datetime
    purged_at: datetime | None
    created_at: datetime
    address: str
    tenancy_status: str


@dataclass(frozen=True)
class UpdateRow:
    id: UUID
    complaint_id: UUID
    author_user_id: UUID
    kind: str
    visibility: str
    from_status: str | None
    to_status: str | None
    response_due_on: date | None
    outcome: str | None
    handler_user_id: UUID | None
    body: str
    blanked_at: datetime | None
    created_at: datetime


def complaint_query() -> Select[Any]:
    return (
        select(
            Complaint.id,
            Complaint.reference_no,
            Complaint.property_id,
            Complaint.tenancy_id,
            Complaint.complainant_user_id,
            Complaint.recorded_by,
            Complaint.received_on,
            Complaint.category,
            Complaint.title,
            Complaint.description,
            Complaint.status,
            Complaint.handler_user_id,
            Complaint.response_due_on,
            Complaint.escalated_at,
            Complaint.outcome,
            Complaint.closed_at,
            Complaint.last_activity_at,
            Complaint.purged_at,
            Complaint.created_at,
            property_address_expr(),
            Tenancy.status,
        )
        .join(Property, Property.id == Complaint.property_id)
        .join(Tenancy, Tenancy.id == Complaint.tenancy_id)
    )


async def get_complaint(db: AsyncSession, complaint_id: UUID) -> ComplaintRow | None:
    r = (await db.execute(complaint_query().where(Complaint.id == complaint_id))).one_or_none()
    return ComplaintRow(*r) if r else None


async def list_complaints(db: AsyncSession, stmt: Select[Any]) -> list[ComplaintRow]:
    return [ComplaintRow(*r) for r in await db.execute(stmt)]


async def insert_complaint(db: AsyncSession, values: dict[str, Any]) -> UUID:
    complaint_id: UUID = (
        await db.execute(
            insert(Complaint).values(**values, last_activity_at=func.now()).returning(Complaint.id)
        )
    ).scalar_one()
    return complaint_id


async def insert_update(db: AsyncSession, values: dict[str, Any]) -> UUID:
    """The wall-clock time, not the transaction's, so two updates written by one request
    (a priority and a handler change) keep their order in the timeline."""
    update_id: UUID = (
        await db.execute(
            insert(ComplaintUpdate)
            .values(**values, created_at=func.clock_timestamp())
            .returning(ComplaintUpdate.id)
        )
    ).scalar_one()
    return update_id


async def set_complaint(db: AsyncSession, complaint_id: UUID, values: dict[str, Any]) -> None:
    await db.execute(
        update(Complaint)
        .where(Complaint.id == complaint_id)
        .values(**values, last_activity_at=func.now(), updated_at=func.now())
    )


def _update_query() -> Select[Any]:
    return select(
        ComplaintUpdate.id,
        ComplaintUpdate.complaint_id,
        ComplaintUpdate.author_user_id,
        ComplaintUpdate.kind,
        ComplaintUpdate.visibility,
        ComplaintUpdate.from_status,
        ComplaintUpdate.to_status,
        ComplaintUpdate.response_due_on,
        ComplaintUpdate.outcome,
        ComplaintUpdate.handler_user_id,
        ComplaintUpdate.body,
        ComplaintUpdate.blanked_at,
        ComplaintUpdate.created_at,
    )


async def list_updates(
    db: AsyncSession,
    complaint_id: UUID,
    *,
    shared_only: bool,
    after: tuple[datetime, UUID] | None,
    limit: int,
) -> list[UpdateRow]:
    """Oldest first, `limit` + 1 rows. Internal rows are filtered out in the query for the
    complainant, so counts and cursors never reveal them (spec 7.2)."""
    stmt = _update_query().where(ComplaintUpdate.complaint_id == complaint_id)
    if shared_only:
        stmt = stmt.where(ComplaintUpdate.visibility == "shared")
    if after is not None:
        at, id_ = after
        stmt = stmt.where(
            or_(
                ComplaintUpdate.created_at > at,
                and_(ComplaintUpdate.created_at == at, ComplaintUpdate.id > id_),
            )
        )
    stmt = stmt.order_by(ComplaintUpdate.created_at, ComplaintUpdate.id).limit(limit + 1)
    return [UpdateRow(*r) for r in await db.execute(stmt)]


async def get_update(db: AsyncSession, complaint_id: UUID, update_id: UUID) -> UpdateRow | None:
    r = (
        await db.execute(
            _update_query().where(
                ComplaintUpdate.complaint_id == complaint_id, ComplaintUpdate.id == update_id
            )
        )
    ).one_or_none()
    return UpdateRow(*r) if r else None


async def submitted_update_id(db: AsyncSession, complaint_id: UUID) -> UUID | None:
    found: UUID | None = (
        await db.execute(
            select(ComplaintUpdate.id).where(
                ComplaintUpdate.complaint_id == complaint_id, ComplaintUpdate.kind == "submitted"
            )
        )
    ).scalar_one_or_none()
    return found


async def internal_update_ids(db: AsyncSession, complaint_id: UUID) -> set[UUID]:
    rows = await db.execute(
        select(ComplaintUpdate.id).where(
            ComplaintUpdate.complaint_id == complaint_id, ComplaintUpdate.visibility == "internal"
        )
    )
    return set(rows.scalars())


async def lock_complaint(db: AsyncSession, complaint_id: UUID) -> str:
    status: str = (
        await db.execute(
            select(Complaint.status).where(Complaint.id == complaint_id).with_for_update()
        )
    ).scalar_one()
    return status
````

New file `backend/app/complaints/router.py`:

````python
from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.auth.deps import Ctx, require
from app.cases import limits
from app.complaints import service
from app.complaints.schemas import (
    ComplaintCategory,
    ComplaintIn,
    ComplaintListItem,
    ComplaintOut,
    ComplaintStatus,
    ComplaintSummaryOut,
    ComplaintUpdateOut,
    NewComplaintFileIn,
)
from app.core.documents import DocumentStore, get_documents
from app.core.pagination import DEFAULT_LIMIT, Page, clamp_limit
from app.core.ratelimit import rate_limit
from app.evidence.schemas import EvidencePresignOut

router = APIRouter(prefix="/api/v1", tags=["complaints"])
# A tenant raises on their own tenancy; the managing side records on a tenant's behalf.
_raise = require("complaints.manage", "complaints.raise")
WRITE_LIMIT = [Depends(rate_limit("case-write", "rate_limit_auth_per_minute"))]


def _files(request: Request) -> service.Files | None:
    if request.app.state.settings.documents_bucket:
        return request.app.state.documents, request.app.state.scanner
    return None


@router.get("/complaints", response_model=Page[ComplaintListItem])
async def list_complaints(
    status: ComplaintStatus | None = None,
    category: ComplaintCategory | None = None,
    property_id: UUID | None = None,
    overdue: bool = False,
    open: bool = False,
    handler: str | None = None,
    limit: int = DEFAULT_LIMIT,
    cursor: str | None = None,
    ctx: Ctx = Depends(require("complaints.view")),
) -> Page[ComplaintListItem]:
    return await service.list_complaints(
        ctx,
        status=status,
        category=category,
        property_id=property_id,
        overdue=overdue,
        mine=handler == "me",
        open_only=open,
        limit=clamp_limit(limit),
        cursor=cursor,
    )


@router.post("/complaints/files/presign", response_model=EvidencePresignOut)
async def presign_new_complaint_file(
    body: NewComplaintFileIn,
    request: Request,
    store: DocumentStore = Depends(get_documents),
    ctx: Ctx = Depends(_raise),
) -> EvidencePresignOut:
    return await service.presign_new(ctx, request, store, body)


@router.post("/complaints", response_model=ComplaintOut, status_code=201, dependencies=WRITE_LIMIT)
async def raise_complaint(
    body: ComplaintIn, request: Request, ctx: Ctx = Depends(_raise)
) -> ComplaintOut:
    await limits.check(request, "case", ctx.user_id)
    complaint_id = await service.create_complaint(ctx, body)
    row, _ = await service.visible(ctx, complaint_id)
    out = await service.build_out(ctx, row)
    await ctx.db.commit()
    await limits.count(request, "case", ctx.user_id)
    return out


@router.get("/complaints/{complaint_id}", response_model=ComplaintOut | ComplaintSummaryOut)
async def get_complaint(
    complaint_id: UUID, request: Request, ctx: Ctx = Depends(require("complaints.view"))
) -> ComplaintOut | ComplaintSummaryOut:
    files = _files(request)
    out = await service.get_complaint(ctx, complaint_id, files)
    if files is not None:
        await ctx.db.commit()
    return out


@router.get("/complaints/{complaint_id}/updates", response_model=Page[ComplaintUpdateOut])
async def list_complaint_updates(
    complaint_id: UUID,
    request: Request,
    cursor: str | None = None,
    limit: int = DEFAULT_LIMIT,
    ctx: Ctx = Depends(require("complaints.view")),
) -> Page[ComplaintUpdateOut]:
    files = _files(request)
    out = await service.list_updates(
        ctx, complaint_id, cursor=cursor, limit=clamp_limit(limit), files=files
    )
    if files is not None:
        await ctx.db.commit()
    return out
````

New file `backend/app/complaints/schemas.py`:

````python
from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.cases.people import RoleLabel
from app.cases.schemas import PersonOut
from app.evidence.schemas import FileOut

ComplaintStatus = Literal["submitted", "acknowledged", "under_investigation", "escalated", "closed"]
ComplaintCategory = Literal[
    "service",
    "repairs_handling",
    "communication",
    "staff_conduct",
    "fees_charges",
    "deposit",
    "other",
]
ComplaintOutcome = Literal["upheld", "partly_upheld", "not_upheld", "withdrawn"]
ComplaintUpdateKind = Literal[
    "submitted",
    "response",
    "comment",
    "internal_note",
    "status_change",
    "handler_change",
    "deadline_change",
    "closed",
]


class ComplaintIn(BaseModel):
    """A tenant gives their tenancy; the managing side also names the complainant and the date
    the complaint was received (spec 7.2). Category and lengths are checked by the service."""

    tenancy_id: UUID
    category: str = Field(max_length=60)
    title: str = Field(max_length=1000)
    description: str = Field(max_length=20000)
    file_ids: list[UUID] = Field(default_factory=list, max_length=50)
    complainant_user_id: UUID | None = None
    received_on: date | None = None


class NewComplaintFileIn(BaseModel):
    tenancy_id: UUID
    filename: str = Field(min_length=1, max_length=255)
    size_bytes: int = Field(ge=1)


class ComplaintSummaryOut(BaseModel):
    """What a landlord of the property sees (spec D14)."""

    level: Literal["summary"] = "summary"
    id: UUID
    reference: str  # e.g. CMP-00007
    category: ComplaintCategory
    status: ComplaintStatus
    property_id: UUID
    address: str
    received_on: date
    response_due_on: date | None
    overdue: bool
    outcome: ComplaintOutcome | None
    closed_at: datetime | None


class ComplainantOut(BaseModel):
    name: str
    is_me: bool


class ComplaintListItem(BaseModel):
    """One row per complaint at the caller's level: `title` and `handler_name` are None at the
    summary level, and `handler_name` is shown to the managing side only."""

    level: Literal["full", "summary"]
    id: UUID
    reference: str
    category: ComplaintCategory
    status: ComplaintStatus
    property_id: UUID
    address: str
    received_on: date
    response_due_on: date | None
    overdue: bool
    outcome: ComplaintOutcome | None
    closed_at: datetime | None
    last_activity_at: datetime
    title: str | None
    handler_name: str | None


class ComplaintOut(BaseModel):
    level: Literal["full"] = "full"
    id: UUID
    reference: str
    category: ComplaintCategory
    status: ComplaintStatus
    property_id: UUID
    address: str
    tenancy_id: UUID
    received_on: date
    response_due_on: date | None
    overdue: bool
    outcome: ComplaintOutcome | None
    closed_at: datetime | None
    last_activity_at: datetime
    title: str  # '' once purged
    description: str
    complainant: ComplainantOut
    # Who recorded it: the complainant themselves ("Tenant"), or the managing side.
    recorded_by_role: RoleLabel
    files: list[FileOut]
    handler_name: str | None  # the managing side only
    handler_user_id: UUID | None  # the managing side only
    escalated_at: datetime | None
    tenancy_status: str
    can_comment: bool
    can_manage: bool


class ComplaintUpdateOut(BaseModel):
    id: UUID
    kind: ComplaintUpdateKind
    visibility: Literal["shared", "internal"]
    author: PersonOut
    from_status: ComplaintStatus | None
    to_status: ComplaintStatus | None
    response_due_on: date | None
    outcome: ComplaintOutcome | None
    handler_name: str | None
    body: str
    blanked: bool
    files: list[FileOut]
    created_at: datetime
````

New file `backend/app/complaints/service.py`:

````python
"""Complaints (spec 8a, sections 6 and 7.2).

A formal complaint is its own record type (D10). A tenant raises one on their own active
tenancy; the managing side records one on a tenant's behalf on an active or ended tenancy,
with the date it was received. The complainant and the managing side see it in full; landlords
of the property see a summary only (D14); co-tenants see nothing (D13). Internal notes and
handler changes never reach the complainant: the server filters them out before pagination.
Audit rows hold ids and codes only.
"""

from datetime import date
from uuid import UUID

from fastapi import Request
from sqlalchemy import select

from app.access.resources import require_resource
from app.access.service import audit
from app.auth.deps import Ctx
from app.cases.counters import format_reference, next_reference
from app.cases.people import is_active_holder, load_people, managing_label
from app.cases.schemas import PersonOut
from app.complaints import repository as repo
from app.complaints.models import COMPLAINT_CATEGORIES, OPEN_STATUSES, Complaint
from app.complaints.resolver import ComplaintResolver, Visibility
from app.complaints.schemas import (
    ComplainantOut,
    ComplaintIn,
    ComplaintListItem,
    ComplaintOut,
    ComplaintSummaryOut,
    ComplaintUpdateOut,
    NewComplaintFileIn,
)
from app.core.documents import DocumentStore
from app.core.errors import Conflict, NotFound
from app.core.pagination import Page, decode_id_cursor, encode_cursor
from app.core.scanning import Scanner
from app.evidence import files as evidence
from app.evidence.files import Staging
from app.evidence.schemas import EvidencePresignIn, EvidencePresignOut
from app.issues import repository as issues_repo
from app.issues.service import check_text, refuse
from app.tenancies.models import TenancyTenant
from app.viewings.rules import invalid, london_today

KIND = "complaint"
Files = tuple[DocumentStore, Scanner]
CANNOT_RAISE = "You cannot raise a complaint here"
SUMMARY_ONLY = "You can see a summary of this complaint only"
NOT_ACTIVE = "This tenancy is not active, so you cannot add to it"
CHOOSE_CATEGORY = "Choose a category"
CHOOSE_TENANT = "Choose a tenant of this tenancy"
FUTURE_RECEIVED = "The date received cannot be in the future"
RESOLVER = ComplaintResolver()


async def _audit(ctx: Ctx, action: str, complaint_id: UUID, **metadata: object) -> None:
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action=action,
        outcome="allowed",
        target_type=KIND,
        target_id=str(complaint_id),
        metadata=dict(metadata) or None,
    )


def is_overdue(row: repo.ComplaintRow, today: date | None = None) -> bool:
    """Past its response deadline and not closed (spec D16), on the UK calendar."""
    return (
        row.status != "closed"
        and row.response_due_on is not None
        and row.response_due_on < (today or london_today())
    )


async def _raise_target(ctx: Ctx, tenancy_id: UUID) -> tuple[UUID, str]:
    """(property id, tenancy status) after spec 6.2, with the property then the tenancy locked
    for share. 404 for a tenancy the caller cannot see; 403 for a tenant not on it; 409 when a
    tenant's tenancy is not active, or a recorded complaint's tenancy is still a draft."""
    await require_resource(ctx, "tenancy", tenancy_id)
    property_id = await issues_repo.tenancy_property(ctx.db, tenancy_id)
    if property_id is None:  # pragma: no cover - just checked by the resolver
        raise NotFound("tenancy not found")
    manage = ctx.has("complaints.manage")
    if not manage and not await issues_repo.is_tenant_of(ctx.db, tenancy_id, ctx.user_id):
        await refuse(ctx, "complaint.raise", "tenancy", tenancy_id, CANNOT_RAISE)
    await issues_repo.lock_property(ctx.db, property_id)
    status = await issues_repo.lock_tenancy(ctx.db, tenancy_id)
    allowed = ("active", "ended") if manage else ("active",)
    if status not in allowed:
        raise Conflict(NOT_ACTIVE)
    return property_id, status


async def presign_new(
    ctx: Ctx, request: Request, store: DocumentStore, body: NewComplaintFileIn
) -> EvidencePresignOut:
    """A file for a complaint about to be raised or recorded on this tenancy (spec 7.2)."""
    property_id, _ = await _raise_target(ctx, body.tenancy_id)
    staging = Staging(subject_type=KIND, property_id=property_id, tenancy_id=body.tenancy_id)
    return await evidence.presign(
        ctx,
        request,
        store,
        staging,
        EvidencePresignIn(filename=body.filename, size_bytes=body.size_bytes),
    )


async def create_complaint(ctx: Ctx, body: ComplaintIn) -> UUID:
    """One transaction: the reference number, the complaint, its `submitted` update, the linked
    files and the audit row. The caller notifies, commits and counts the rate limit."""
    if body.category not in COMPLAINT_CATEGORIES:
        raise invalid("category", CHOOSE_CATEGORY, body.category)
    title, description = check_text(body.title, body.description)
    manage = ctx.has("complaints.manage")
    today = london_today()
    if manage:
        complainant = body.complainant_user_id
        received_on = body.received_on or today
        if received_on > today:
            raise invalid("received_on", FUTURE_RECEIVED, str(received_on))
    else:
        complainant, received_on = ctx.user_id, today
    property_id, _ = await _raise_target(ctx, body.tenancy_id)
    if complainant is None or not await issues_repo.is_tenant_of(
        ctx.db, body.tenancy_id, complainant
    ):
        raise invalid("complainant_user_id", CHOOSE_TENANT, None)
    number = await next_reference(ctx.db, ctx.agency_id, KIND)
    complaint_id = await repo.insert_complaint(
        ctx.db,
        {
            "agency_id": ctx.agency_id,
            "reference_no": number,
            "property_id": property_id,
            "tenancy_id": body.tenancy_id,
            "complainant_user_id": complainant,
            "recorded_by": ctx.user_id,
            "received_on": received_on,
            "category": body.category,
            "title": title,
            "description": description,
        },
    )
    update_id = await repo.insert_update(
        ctx.db,
        {
            "agency_id": ctx.agency_id,
            "complaint_id": complaint_id,
            "author_user_id": ctx.user_id,
            "kind": "submitted",
            "visibility": "shared",
            "to_status": "submitted",
        },
    )
    await evidence.link(
        ctx,
        body.file_ids,
        subject_type=KIND,
        property_id=property_id,
        record_id=complaint_id,
        update_id=update_id,
    )
    await _audit(
        ctx,
        "complaint.raise",
        complaint_id,
        property_id=str(property_id),
        tenancy_id=str(body.tenancy_id),
        category=body.category,
        on_behalf=manage,
    )
    return complaint_id


async def visible(ctx: Ctx, complaint_id: UUID) -> tuple[repo.ComplaintRow, Visibility]:
    level = await RESOLVER.level(ctx, complaint_id)
    row = await repo.get_complaint(ctx.db, complaint_id) if level else None
    if level is None or row is None:
        raise NotFound("complaint not found")
    return row, level


async def full_row(ctx: Ctx, complaint_id: UUID, action: str) -> repo.ComplaintRow:
    """The complaint for an action that needs the full record; landlords get the 403 of spec
    7.4 (audited)."""
    row, level = await visible(ctx, complaint_id)
    if level != "full":
        await refuse(ctx, action, KIND, complaint_id, SUMMARY_ONLY)
    return row


def summary_out(row: repo.ComplaintRow) -> ComplaintSummaryOut:
    return ComplaintSummaryOut(
        id=row.id,
        reference=format_reference(KIND, row.reference_no),
        category=row.category,
        status=row.status,
        property_id=row.property_id,
        address=row.address,
        received_on=row.received_on,
        response_due_on=row.response_due_on,
        overdue=is_overdue(row),
        outcome=row.outcome,
        closed_at=row.closed_at,
    )


async def _handler_name(ctx: Ctx, row: repo.ComplaintRow, name: str) -> str | None:
    if not ctx.has("complaints.manage") or row.handler_user_id is None:
        return None
    if not await is_active_holder(ctx.db, ctx.agency_id, row.handler_user_id, "complaints.manage"):
        return None
    return name


def _row_level(ctx: Ctx, row: repo.ComplaintRow, on_tenancy: set[UUID]) -> Visibility:
    if ctx.has("complaints.manage"):
        return "full"
    if row.complainant_user_id == ctx.user_id and row.tenancy_id in on_tenancy:
        return "full"
    return "summary"


async def list_complaints(
    ctx: Ctx,
    *,
    status: str | None,
    category: str | None,
    property_id: UUID | None,
    overdue: bool,
    mine: bool,
    open_only: bool,
    limit: int,
    cursor: str | None,
) -> Page[ComplaintListItem]:
    """Most recent activity first, each row at the caller's level (spec 7.2)."""
    stmt = repo.complaint_query()
    ids = RESOLVER.visible_ids(ctx)
    if ids is not None:
        stmt = stmt.where(Complaint.id.in_(ids))
    if status is not None:
        stmt = stmt.where(Complaint.status == status)
    if category is not None:
        stmt = stmt.where(Complaint.category == category)
    if property_id is not None:
        stmt = stmt.where(Complaint.property_id == property_id)
    if open_only:
        stmt = stmt.where(Complaint.status.in_(OPEN_STATUSES))
    if overdue:
        stmt = stmt.where(Complaint.status != "closed", Complaint.response_due_on < london_today())
    if mine and ctx.has("complaints.manage"):
        stmt = stmt.where(Complaint.handler_user_id == ctx.user_id)
    if cursor:
        at, last_id = decode_id_cursor(cursor)
        stmt = stmt.where(
            (Complaint.last_activity_at < at)
            | ((Complaint.last_activity_at == at) & (Complaint.id < last_id))
        )
    stmt = stmt.order_by(Complaint.last_activity_at.desc(), Complaint.id.desc()).limit(limit + 1)
    rows = await repo.list_complaints(ctx.db, stmt)
    more = len(rows) > limit
    rows = rows[:limit]
    on_tenancy = set(
        (
            await ctx.db.execute(
                select(TenancyTenant.tenancy_id).where(TenancyTenant.user_id == ctx.user_id)
            )
        ).scalars()
    )
    items = []
    for r in rows:
        level = _row_level(ctx, r, on_tenancy)
        people = await load_people(ctx, r.property_id, {r.handler_user_id})
        items.append(
            ComplaintListItem(
                **summary_out(r).model_dump(exclude={"level"}),
                level=level,
                last_activity_at=r.last_activity_at,
                title=r.title if level == "full" else None,
                handler_name=await _handler_name(ctx, r, people.name(r.handler_user_id)),
            )
        )
    next_cursor = encode_cursor(rows[-1].last_activity_at, str(rows[-1].id)) if more else None
    return Page[ComplaintListItem](items=items, next_cursor=next_cursor)


async def _files_by_update(
    ctx: Ctx, row: repo.ComplaintRow, files: Files | None
) -> dict[UUID | None, list[evidence.FileRow]]:
    found = await evidence.files_of(ctx.db, KIND, row.id)
    if files is not None:
        found = await evidence.refresh(ctx.db, files[0], files[1], found)
    grouped: dict[UUID | None, list[evidence.FileRow]] = {}
    for f in found:
        grouped.setdefault(f.update_id, []).append(f)
    return grouped


def can_comment(ctx: Ctx, row: repo.ComplaintRow) -> bool:
    return (
        row.complainant_user_id == ctx.user_id
        and row.status != "closed"
        and row.tenancy_status in ("active", "ended")
    )


async def build_out(ctx: Ctx, row: repo.ComplaintRow, files: Files | None = None) -> ComplaintOut:
    people = await load_people(
        ctx, row.property_id, {row.complainant_user_id, row.recorded_by, row.handler_user_id}
    )
    grouped = await _files_by_update(ctx, row, files)
    submitted = await repo.submitted_update_id(ctx.db, row.id)
    manage = ctx.has("complaints.manage")
    handler = await _handler_name(ctx, row, people.name(row.handler_user_id))
    recorded_by_role = (
        managing_label(ctx)
        if row.recorded_by != row.complainant_user_id
        else people.label(row.recorded_by)
    )
    return ComplaintOut(
        **summary_out(row).model_dump(exclude={"level"}),
        tenancy_id=row.tenancy_id,
        last_activity_at=row.last_activity_at,
        title=row.title,
        description=row.description,
        complainant=ComplainantOut(
            name=people.name(row.complainant_user_id),
            is_me=row.complainant_user_id == ctx.user_id,
        ),
        recorded_by_role=recorded_by_role,
        files=[evidence.to_out(f) for f in grouped.get(submitted, [])],
        handler_name=handler,
        handler_user_id=row.handler_user_id if handler is not None else None,
        escalated_at=row.escalated_at,
        tenancy_status=row.tenancy_status,
        can_comment=can_comment(ctx, row),
        can_manage=manage and row.status != "closed",
    )


async def get_complaint(
    ctx: Ctx, complaint_id: UUID, files: Files | None = None
) -> ComplaintOut | ComplaintSummaryOut:
    row, level = await visible(ctx, complaint_id)
    if level == "summary":
        return summary_out(row)
    return await build_out(ctx, row, files)


async def update_outs(
    ctx: Ctx, row: repo.ComplaintRow, updates: list[repo.UpdateRow], files: Files | None = None
) -> list[ComplaintUpdateOut]:
    involved: set[UUID | None] = {u.author_user_id for u in updates}
    involved |= {u.handler_user_id for u in updates}
    people = await load_people(ctx, row.property_id, involved)
    grouped = await _files_by_update(ctx, row, files)
    return [
        ComplaintUpdateOut(
            id=u.id,
            kind=u.kind,
            visibility=u.visibility,
            author=PersonOut(
                name=people.name(u.author_user_id),
                role_label=people.label(u.author_user_id),
                is_me=u.author_user_id == ctx.user_id,
            ),
            from_status=u.from_status,
            to_status=u.to_status,
            response_due_on=u.response_due_on,
            outcome=u.outcome,
            handler_name=people.name(u.handler_user_id) if u.handler_user_id else None,
            body="" if u.blanked_at else u.body,
            blanked=u.blanked_at is not None,
            files=[evidence.to_out(f) for f in grouped.get(u.id, [])],
            created_at=u.created_at,
        )
        for u in updates
    ]


async def list_updates(
    ctx: Ctx, complaint_id: UUID, *, cursor: str | None, limit: int, files: Files | None = None
) -> Page[ComplaintUpdateOut]:
    """The timeline, oldest first: every entry for the managing side, shared entries only for
    the complainant, and a 403 for the summary level (spec 6.2)."""
    row = await full_row(ctx, complaint_id, "complaint.timeline")
    after = decode_id_cursor(cursor) if cursor else None
    updates = await repo.list_updates(
        ctx.db,
        complaint_id,
        shared_only=not ctx.has("complaints.manage"),
        after=after,
        limit=limit,
    )
    more = len(updates) > limit
    updates = updates[:limit]
    items = await update_outs(ctx, row, updates, files)
    next_cursor = encode_cursor(updates[-1].created_at, str(updates[-1].id)) if more else None
    return Page[ComplaintUpdateOut](items=items, next_cursor=next_cursor)
````

Diff for `backend/app/main.py`:

````diff
diff --git a/backend/app/main.py b/backend/app/main.py
index 6016639..9088bb7 100644
--- a/backend/app/main.py
+++ b/backend/app/main.py
@@ -20,6 +20,7 @@ from app.auth.router import router as auth_router
 from app.auth.sessions import SessionStore
 from app.cases.router import router as cases_router
 from app.complaints.resolver import ComplaintResolver
+from app.complaints.router import router as complaints_router
 from app.core.config import Settings, get_settings
 from app.core.db import build_engine, build_sessionmaker
 from app.core.documents import DocumentStore, S3DocumentStore
@@ -150,6 +151,7 @@ def create_app(
     # Issues and complaints (spec 8a): the resolvers are shared by the evidence files of both.
     app.include_router(issues_router)
     app.include_router(cases_router)
+    app.include_router(complaints_router)
     register_resolver("issue", IssueResolver())
     register_resolver("complaint", ComplaintResolver())
     app.include_router(evidence_router)
````

- [ ] **Step 4: Run the tests and the gate**

```bash
cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest -q --deselect tests/integration/test_deps.py::test_rotated_token_is_saved_even_if_the_request_is_cancelled
```

Expected: the full backend suite passes.

- [ ] **Step 5: Commit**

```bash
git add backend/app/complaints/repository.py backend/app/complaints/router.py backend/app/complaints/schemas.py backend/app/complaints/service.py backend/app/main.py backend/tests/integration/test_complaints_api.py backend/tests/isolation/test_isolation_matrix.py
git commit -m "feat(complaints): raise, record, list, detail and timeline by visibility level" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```


### Task B-6: Complaint handling: responses, internal notes, status, handler, deadline, escalation and closing

The managing side adds responses (shared) and internal notes (never shown to the tenant), moves a complaint to Acknowledged, Under investigation or Escalated (escalation needs a note), sets the handler and the response deadline, and closes it with an outcome and a final response. The complainant adds comments while it is open. A closed complaint takes nothing more (409 "This complaint is closed"). Overdue is computed from the deadline in London time.

**Files:**

- Modify: `backend/app/complaints/router.py`
- Modify: `backend/app/complaints/schemas.py`
- Modify: `backend/app/complaints/service.py`
- Create: `backend/tests/integration/test_complaint_handling_api.py`
- Modify: `backend/tests/isolation/test_isolation_matrix.py`

**Interfaces:**

- `app.complaints.schemas`: `ComplaintUpdateIn(kind, body, file_ids)` with `kind` `response`, `internal_note` or `comment`, `ComplaintStatusIn(status, note)`, `ComplaintPatchIn(handler_user_id, response_due_on)`, `ComplaintCloseIn(outcome, final_response, file_ids)`, `ComplaintFileIn`.
- `app.complaints.service`: `NEXT_STATUSES`, `presign_for`, `add_update`, `change_status`, `patch_complaint`, `close`, `update_out`.
- Routes: `POST /complaints/{complaint_id}/files/presign`, `POST /complaints/{complaint_id}/updates` (201), `POST /complaints/{complaint_id}/status`, `PATCH /complaints/{complaint_id}`, `POST /complaints/{complaint_id}/close` (all `complaints.manage` except comments by the complainant).

- [ ] **Step 1: Write the tests**

New file `backend/tests/integration/test_complaint_handling_api.py`:

````python
from datetime import date, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient, Response
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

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
````

Diff for `backend/tests/isolation/test_isolation_matrix.py`:

````diff
diff --git a/backend/tests/isolation/test_isolation_matrix.py b/backend/tests/isolation/test_isolation_matrix.py
index f072c2d..f1875b7 100644
--- a/backend/tests/isolation/test_isolation_matrix.py
+++ b/backend/tests/isolation/test_isolation_matrix.py
@@ -631,6 +631,31 @@ RECORD_ENDPOINTS: list[tuple[str, str, Any, str]] = [
     ),
     ("GET", "/api/v1/complaints/{complaint}", None, "complaints.view"),
     ("GET", "/api/v1/complaints/{complaint}/updates", None, "complaints.view"),
+    (
+        "POST",
+        "/api/v1/complaints/{complaint}/updates",
+        {"kind": "response", "body": "Hi"},
+        "complaints.view",
+    ),
+    (
+        "POST",
+        "/api/v1/complaints/{complaint}/files/presign",
+        {"filename": "a.pdf", "size_bytes": 10},
+        "complaints.view",
+    ),
+    (
+        "POST",
+        "/api/v1/complaints/{complaint}/status",
+        {"status": "acknowledged"},
+        "complaints.manage",
+    ),
+    ("PATCH", "/api/v1/complaints/{complaint}", {"response_due_on": None}, "complaints.manage"),
+    (
+        "POST",
+        "/api/v1/complaints/{complaint}/close",
+        {"outcome": "upheld", "final_response": "Hi"},
+        "complaints.manage",
+    ),
     ("POST", "/api/v1/evidence/{evidence}/confirm", None, "issues.view"),
     ("GET", "/api/v1/evidence/{evidence}/download", None, "issues.view"),
     ("GET", "/api/v1/evidence/{evidence}/thumbnail", None, "issues.view"),
````

- [ ] **Step 2: Run them and see them fail**

```bash
cd backend && uv run pytest tests/integration/test_complaint_handling_api.py tests/isolation/test_isolation_matrix.py -q
```

Expected: the handling requests answer 404, 405 or 422 (an unknown update kind); the matrix fails on the unclassified routes.

- [ ] **Step 3: Implement**

Diff for `backend/app/complaints/router.py`:

````diff
diff --git a/backend/app/complaints/router.py b/backend/app/complaints/router.py
index 095a9a9..3192324 100644
--- a/backend/app/complaints/router.py
+++ b/backend/app/complaints/router.py
@@ -7,11 +7,16 @@ from app.cases import limits
 from app.complaints import service
 from app.complaints.schemas import (
     ComplaintCategory,
+    ComplaintCloseIn,
+    ComplaintFileIn,
     ComplaintIn,
     ComplaintListItem,
     ComplaintOut,
+    ComplaintPatchIn,
     ComplaintStatus,
+    ComplaintStatusIn,
     ComplaintSummaryOut,
+    ComplaintUpdateIn,
     ComplaintUpdateOut,
     NewComplaintFileIn,
 )
@@ -106,3 +111,74 @@ async def list_complaint_updates(
     if files is not None:
         await ctx.db.commit()
     return out
+
+
+@router.post("/complaints/{complaint_id}/files/presign", response_model=EvidencePresignOut)
+async def presign_complaint_file(
+    complaint_id: UUID,
+    body: ComplaintFileIn,
+    request: Request,
+    store: DocumentStore = Depends(get_documents),
+    ctx: Ctx = Depends(require("complaints.view")),
+) -> EvidencePresignOut:
+    return await service.presign_for(ctx, request, store, complaint_id, body)
+
+
+@router.post(
+    "/complaints/{complaint_id}/updates",
+    response_model=ComplaintUpdateOut,
+    status_code=201,
+    dependencies=WRITE_LIMIT,
+)
+async def add_complaint_update(
+    complaint_id: UUID,
+    body: ComplaintUpdateIn,
+    request: Request,
+    ctx: Ctx = Depends(require("complaints.view")),
+) -> ComplaintUpdateOut:
+    await limits.check(request, "case-update", ctx.user_id)
+    row, created = await service.add_update(ctx, complaint_id, body)
+    out = await service.update_out(ctx, row, created)
+    await ctx.db.commit()
+    await limits.count(request, "case-update", ctx.user_id)
+    return out
+
+
+@router.post(
+    "/complaints/{complaint_id}/status", response_model=ComplaintUpdateOut, status_code=201
+)
+async def change_complaint_status(
+    complaint_id: UUID,
+    body: ComplaintStatusIn,
+    ctx: Ctx = Depends(require("complaints.manage")),
+) -> ComplaintUpdateOut:
+    row, created = await service.change_status(ctx, complaint_id, body)
+    out = await service.update_out(ctx, row, created)
+    await ctx.db.commit()
+    return out
+
+
+@router.patch("/complaints/{complaint_id}", response_model=ComplaintOut)
+async def patch_complaint(
+    complaint_id: UUID,
+    body: ComplaintPatchIn,
+    ctx: Ctx = Depends(require("complaints.manage")),
+) -> ComplaintOut:
+    await service.patch_complaint(ctx, complaint_id, body)
+    row, _ = await service.visible(ctx, complaint_id)
+    out = await service.build_out(ctx, row)
+    await ctx.db.commit()
+    return out
+
+
+@router.post("/complaints/{complaint_id}/close", response_model=ComplaintOut)
+async def close_complaint(
+    complaint_id: UUID,
+    body: ComplaintCloseIn,
+    ctx: Ctx = Depends(require("complaints.manage")),
+) -> ComplaintOut:
+    await service.close(ctx, complaint_id, body)
+    row, _ = await service.visible(ctx, complaint_id)
+    out = await service.build_out(ctx, row)
+    await ctx.db.commit()
+    return out
````

Diff for `backend/app/complaints/schemas.py`:

````diff
diff --git a/backend/app/complaints/schemas.py b/backend/app/complaints/schemas.py
index 085185c..90e3ab3 100644
--- a/backend/app/complaints/schemas.py
+++ b/backend/app/complaints/schemas.py
@@ -136,3 +136,34 @@ class ComplaintUpdateOut(BaseModel):
     blanked: bool
     files: list[FileOut]
     created_at: datetime
+
+
+class ComplaintUpdateIn(BaseModel):
+    """`response` or `internal_note` from the managing side, `comment` from the complainant."""
+
+    kind: Literal["response", "internal_note", "comment"]
+    body: str = Field(max_length=20000)
+    file_ids: list[UUID] = Field(default_factory=list, max_length=50)
+
+
+class ComplaintStatusIn(BaseModel):
+    status: Literal["acknowledged", "under_investigation", "escalated"]
+    note: str = Field(default="", max_length=20000)  # required for `escalated`
+
+
+class ComplaintPatchIn(BaseModel):
+    """Either or both; null clears. A field left out is not changed."""
+
+    handler_user_id: UUID | None = None
+    response_due_on: date | None = None
+
+
+class ComplaintCloseIn(BaseModel):
+    outcome: str | None = Field(default=None, max_length=60)
+    final_response: str = Field(max_length=20000)
+    file_ids: list[UUID] = Field(default_factory=list, max_length=50)
+
+
+class ComplaintFileIn(BaseModel):
+    filename: str = Field(min_length=1, max_length=255)
+    size_bytes: int = Field(ge=1)
````

Diff for `backend/app/complaints/service.py`:

````diff
diff --git a/backend/app/complaints/service.py b/backend/app/complaints/service.py
index e017cb8..12c1c1f 100644
--- a/backend/app/complaints/service.py
+++ b/backend/app/complaints/service.py
@@ -12,7 +12,7 @@ from datetime import date
 from uuid import UUID
 
 from fastapi import Request
-from sqlalchemy import select
+from sqlalchemy import func, select
 
 from app.access.resources import require_resource
 from app.access.service import audit
@@ -21,14 +21,25 @@ from app.cases.counters import format_reference, next_reference
 from app.cases.people import is_active_holder, load_people, managing_label
 from app.cases.schemas import PersonOut
 from app.complaints import repository as repo
-from app.complaints.models import COMPLAINT_CATEGORIES, OPEN_STATUSES, Complaint
+from app.complaints.models import (
+    COMPLAINT_CATEGORIES,
+    INTERNAL_KINDS,
+    OPEN_STATUSES,
+    OUTCOMES,
+    Complaint,
+)
 from app.complaints.resolver import ComplaintResolver, Visibility
 from app.complaints.schemas import (
     ComplainantOut,
+    ComplaintCloseIn,
+    ComplaintFileIn,
     ComplaintIn,
     ComplaintListItem,
     ComplaintOut,
+    ComplaintPatchIn,
+    ComplaintStatusIn,
     ComplaintSummaryOut,
+    ComplaintUpdateIn,
     ComplaintUpdateOut,
     NewComplaintFileIn,
 )
@@ -52,6 +63,27 @@ NOT_ACTIVE = "This tenancy is not active, so you cannot add to it"
 CHOOSE_CATEGORY = "Choose a category"
 CHOOSE_TENANT = "Choose a tenant of this tenancy"
 FUTURE_RECEIVED = "The date received cannot be in the future"
+CLOSED = "This complaint is closed"
+CANNOT_ADD = "You cannot add to this complaint"
+NOTE_REQUIRED = "Add a note to explain this change"
+BODY_TOO_LONG = "Enter up to 5,000 characters"
+NOT_TEAM = "Choose someone from your team"
+DEADLINE_BEFORE = "The response deadline must be on or after the date received"
+CHOOSE_OUTCOME = "Choose an outcome"
+STATUS_LABELS = {
+    "submitted": "submitted",
+    "acknowledged": "acknowledged",
+    "under_investigation": "under investigation",
+    "escalated": "escalated",
+    "closed": "closed",
+}
+# Spec 7.2: nothing goes backwards and `escalated` is set once; closing has its own route.
+NEXT_STATUSES = {
+    "submitted": ("acknowledged", "under_investigation", "escalated"),
+    "acknowledged": ("under_investigation", "escalated"),
+    "under_investigation": ("escalated",),
+    "escalated": (),
+}
 RESOLVER = ComplaintResolver()
 
 
@@ -403,3 +435,216 @@ async def list_updates(
     items = await update_outs(ctx, row, updates, files)
     next_cursor = encode_cursor(updates[-1].created_at, str(updates[-1].id)) if more else None
     return Page[ComplaintUpdateOut](items=items, next_cursor=next_cursor)
+
+
+def _check_body(body: str, *, required: bool, field: str) -> str:
+    clean = body.strip()
+    if len(clean) > 5000:
+        raise invalid(field, BODY_TOO_LONG, None)
+    if required and not clean:
+        raise invalid(field, NOTE_REQUIRED, None)
+    return clean
+
+
+async def _lock(ctx: Ctx, row: repo.ComplaintRow) -> tuple[str, str]:
+    """Lock in the order property, tenancy, complaint and return the complaint's status and
+    its tenancy's status, read inside the transaction. A closed complaint is refused."""
+    await issues_repo.lock_property(ctx.db, row.property_id)
+    tenancy_status = await issues_repo.lock_tenancy(ctx.db, row.tenancy_id)
+    status = await repo.lock_complaint(ctx.db, row.id)
+    if status == "closed":
+        raise Conflict(CLOSED)
+    return status, tenancy_status
+
+
+async def _managing_row(ctx: Ctx, complaint_id: UUID, action: str) -> repo.ComplaintRow:
+    row = await full_row(ctx, complaint_id, action)
+    if not ctx.has("complaints.manage"):
+        await refuse(ctx, action, KIND, complaint_id, CANNOT_ADD)
+    return row
+
+
+async def _may_add(ctx: Ctx, row: repo.ComplaintRow, kind: str, action: str) -> None:
+    """Spec 6.2: the complainant comments; the managing side responds and adds notes."""
+    allowed = (
+        row.complainant_user_id == ctx.user_id
+        if kind == "comment"
+        else ctx.has("complaints.manage")
+    )
+    if not allowed:
+        await refuse(ctx, action, KIND, row.id, CANNOT_ADD)
+    if row.status == "closed":
+        raise Conflict(CLOSED)
+
+
+async def presign_for(
+    ctx: Ctx, request: Request, store: DocumentStore, complaint_id: UUID, body: ComplaintFileIn
+) -> EvidencePresignOut:
+    """A file for a later entry: the complainant's comment, or the managing side's response,
+    note or final response."""
+    row = await full_row(ctx, complaint_id, "complaint.update")
+    kind = "response" if ctx.has("complaints.manage") else "comment"
+    await _may_add(ctx, row, kind, "complaint.update")
+    staging = Staging(
+        subject_type=KIND, property_id=row.property_id, tenancy_id=row.tenancy_id, record_id=row.id
+    )
+    return await evidence.presign(
+        ctx,
+        request,
+        store,
+        staging,
+        EvidencePresignIn(filename=body.filename, size_bytes=body.size_bytes),
+    )
+
+
+async def _write(
+    ctx: Ctx,
+    row: repo.ComplaintRow,
+    *,
+    kind: str,
+    complaint_values: dict[str, object],
+    file_ids: list[UUID] | None = None,
+    **update_values: object,
+) -> repo.UpdateRow:
+    visibility = "internal" if kind in INTERNAL_KINDS else "shared"
+    update_id = await repo.insert_update(
+        ctx.db,
+        {
+            "agency_id": ctx.agency_id,
+            "complaint_id": row.id,
+            "author_user_id": ctx.user_id,
+            "kind": kind,
+            "visibility": visibility,
+            **update_values,
+        },
+    )
+    if file_ids:
+        await evidence.link(
+            ctx,
+            file_ids,
+            subject_type=KIND,
+            property_id=row.property_id,
+            record_id=row.id,
+            update_id=update_id,
+        )
+    await repo.set_complaint(ctx.db, row.id, complaint_values)
+    created = await repo.get_update(ctx.db, row.id, update_id)
+    if created is None:  # pragma: no cover - inserted above in this transaction
+        raise NotFound("complaint not found")
+    return created
+
+
+async def add_update(
+    ctx: Ctx, complaint_id: UUID, body: ComplaintUpdateIn
+) -> tuple[repo.ComplaintRow, repo.UpdateRow]:
+    """A response, an internal note or the complainant's comment. The caller notifies,
+    commits and counts the rate limit."""
+    row = await full_row(ctx, complaint_id, "complaint.update")
+    await _may_add(ctx, row, body.kind, "complaint.update")
+    _, tenancy_status = await _lock(ctx, row)
+    if body.kind == "comment" and tenancy_status not in ("active", "ended"):
+        raise Conflict(NOT_ACTIVE)  # pragma: no cover - a tenancy never returns to draft
+    text = _check_body(body.body, required=True, field="body")
+    created = await _write(
+        ctx, row, kind=body.kind, complaint_values={}, file_ids=body.file_ids, body=text
+    )
+    await _audit(
+        ctx,
+        "complaint.update",
+        row.id,
+        update_id=str(created.id),
+        kind=body.kind,
+        visibility=created.visibility,
+        file_count=len(body.file_ids),
+    )
+    return row, created
+
+
+async def change_status(
+    ctx: Ctx, complaint_id: UUID, body: ComplaintStatusIn
+) -> tuple[repo.ComplaintRow, repo.UpdateRow]:
+    row = await _managing_row(ctx, complaint_id, "complaint.status")
+    status, _ = await _lock(ctx, row)
+    if body.status not in NEXT_STATUSES[status]:
+        raise Conflict(f"You cannot move this complaint to {STATUS_LABELS[body.status]}")
+    note = _check_body(body.note, required=body.status == "escalated", field="note")
+    values: dict[str, object] = {"status": body.status}
+    if body.status == "escalated":
+        values["escalated_at"] = func.now()
+    created = await _write(
+        ctx,
+        row,
+        kind="status_change",
+        complaint_values=values,
+        from_status=status,
+        to_status=body.status,
+        body=note,
+    )
+    await _audit(ctx, "complaint.status", row.id, from_status=status, to_status=body.status)
+    return row, created
+
+
+async def patch_complaint(ctx: Ctx, complaint_id: UUID, body: ComplaintPatchIn) -> None:
+    """Handler (an internal entry) and response deadline (a shared entry); an unchanged value
+    writes nothing."""
+    row = await _managing_row(ctx, complaint_id, "complaint.assign")
+    fields = body.model_fields_set
+    await _lock(ctx, row)
+    if "response_due_on" in fields and body.response_due_on != row.response_due_on:
+        due = body.response_due_on
+        if due is not None and due < row.received_on:
+            raise invalid("response_due_on", DEADLINE_BEFORE, str(due))
+        await _write(
+            ctx,
+            row,
+            kind="deadline_change",
+            complaint_values={"response_due_on": due},
+            response_due_on=due,
+        )
+        await _audit(ctx, "complaint.deadline", row.id, response_due_on=str(due) if due else None)
+    if "handler_user_id" in fields and body.handler_user_id != row.handler_user_id:
+        handler = body.handler_user_id
+        if handler is not None and not await is_active_holder(
+            ctx.db, ctx.agency_id, handler, "complaints.manage"
+        ):
+            raise invalid("handler_user_id", NOT_TEAM, str(handler))
+        await _write(
+            ctx,
+            row,
+            kind="handler_change",
+            complaint_values={"handler_user_id": handler},
+            handler_user_id=handler,
+        )
+        await _audit(
+            ctx, "complaint.assign", row.id, handler_user_id=str(handler) if handler else None
+        )
+
+
+async def close(
+    ctx: Ctx, complaint_id: UUID, body: ComplaintCloseIn
+) -> tuple[repo.ComplaintRow, repo.UpdateRow]:
+    """The outcome and the final response to the complainant; a closed complaint is final."""
+    row = await _managing_row(ctx, complaint_id, "complaint.close")
+    status, _ = await _lock(ctx, row)
+    if body.outcome not in OUTCOMES:
+        raise invalid("outcome", CHOOSE_OUTCOME, body.outcome)
+    text = _check_body(body.final_response, required=True, field="final_response")
+    created = await _write(
+        ctx,
+        row,
+        kind="closed",
+        complaint_values={"status": "closed", "outcome": body.outcome, "closed_at": func.now()},
+        file_ids=body.file_ids,
+        from_status=status,
+        to_status="closed",
+        outcome=body.outcome,
+        body=text,
+    )
+    await _audit(ctx, "complaint.close", row.id, outcome=body.outcome)
+    return row, created
+
+
+async def update_out(
+    ctx: Ctx, row: repo.ComplaintRow, update_row: repo.UpdateRow
+) -> ComplaintUpdateOut:
+    return (await update_outs(ctx, row, [update_row]))[0]
````

- [ ] **Step 4: Run the tests and the gate**

```bash
cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest -q --deselect tests/integration/test_deps.py::test_rotated_token_is_saved_even_if_the_request_is_cancelled
```

Expected: the full backend suite passes.

- [ ] **Step 5: Commit**

```bash
git add backend/app/complaints/router.py backend/app/complaints/schemas.py backend/app/complaints/service.py backend/tests/integration/test_complaint_handling_api.py backend/tests/isolation/test_isolation_matrix.py
git commit -m "feat(complaints): responses, internal notes, status, handler, deadline and closing" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```


### Task B-7: Issue and complaint notifications on the shared service

The ten notification types of spec 9 go through the 7a service (`notify` in the action's transaction, `deliver` after the commit): categories `issues` and `complaints`, target types `issue` and `complaint`, titles composed at read time with the reference and the address, and email composers registered per type that never include descriptions, update text or file names. Followers of an issue are the tenants of its tenancy, the landlords of its property, its handler and every managing-side member who has written on it; with no handler and no managing-side writer, every holder of `issues.manage`. A status change emails every follower; a comment emails only followers without an unread entry for the issue. On complaints, landlords hear only of submission and closing, the complainant is notified only while they are on the tenancy, and internal notes reach the handler (or every holder of `complaints.manage`) only. Priority changes do not notify. Routers commit and then deliver.

**Files:**

- Create: `backend/app/cases/notify.py`
- Create: `backend/app/complaints/notify.py`
- Modify: `backend/app/complaints/router.py`
- Modify: `backend/app/complaints/service.py`
- Create: `backend/app/issues/notify.py`
- Modify: `backend/app/issues/router.py`
- Modify: `backend/app/issues/service.py`
- Modify: `backend/app/notifications/centre.py`
- Modify: `backend/app/notifications/models.py`
- Modify: `backend/app/notifications/schemas.py`
- Create: `backend/tests/integration/test_case_notifications_api.py`
- Modify: `backend/tests/integration/test_notifications_api.py`

**Interfaces:**

- `app.cases.notify`: `with_unread`, `case_composer(kind, model)`, `register_case_composers(kind, model, types)`.
- `app.issues.notify`: `followers(ctx, row)`, `reported(ctx, row)`, `updated(ctx, row, update)`, `assigned(ctx, issue_id, handler)`; `app.complaints.notify`: `submitted`, `updated`, `assigned`, `closed` (each returns `list[PendingEmail]`).
- `patch_issue` returns the newly assigned handler (or `None`); `patch_complaint` returns the row, the deadline update and the new handler.
- Notification types: `issue.reported`, `issue.status_changed`, `issue.updated`, `issue.assigned`, `complaint.submitted`, `complaint.updated`, `complaint.comment`, `complaint.assigned`, `complaint.internal_note`, `complaint.closed`.

- [ ] **Step 1: Write the tests**

New file `backend/tests/integration/test_case_notifications_api.py`:

````python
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
````

Diff for `backend/tests/integration/test_notifications_api.py`:

````diff
diff --git a/backend/tests/integration/test_notifications_api.py b/backend/tests/integration/test_notifications_api.py
index e420c53..c37e0dc 100644
--- a/backend/tests/integration/test_notifications_api.py
+++ b/backend/tests/integration/test_notifications_api.py
@@ -277,6 +277,8 @@ async def test_preferences_default_on_are_per_person_audited_and_validated(
         "categories": [
             {"category": "agreements", "email_enabled": True},
             {"category": "messages", "email_enabled": True},
+            {"category": "issues", "email_enabled": True},
+            {"category": "complaints", "email_enabled": True},
         ]
     }
     r = await client.put(
````

- [ ] **Step 2: Run them and see them fail**

```bash
cd backend && uv run pytest tests/integration/test_case_notifications_api.py tests/integration/test_notifications_api.py -q
```

Expected: no notification rows are written for issues and complaints, and the preferences list has two categories, not four.

- [ ] **Step 3: Implement**

New file `backend/app/cases/notify.py`:

````python
"""What issue and complaint notifications share (spec 8a, section 9): the read-to-unread email
rule and the emails, which name the reference and the address only (D17)."""

from collections.abc import Collection
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.cases.counters import format_reference
from app.notifications.centre import CASE_LINKS, TITLES
from app.notifications.models import Notification
from app.notifications.service import Composer, PendingEmail, register_composer
from app.properties.address import property_address_expr
from app.properties.models import Property


async def with_unread(
    db: AsyncSession, type_: str, target_id: UUID, users: Collection[UUID]
) -> set[UUID]:
    """Of `users`, those who already have an unread entry of this type for this target: they
    are told in-app again but not emailed again (the 7a D13 read-to-unread rule). Read before
    the new entries are written."""
    if not users:
        return set()
    rows = await db.execute(
        select(Notification.recipient_user_id).where(
            Notification.type == type_,
            Notification.target_id == target_id,
            Notification.read_at.is_(None),
            Notification.recipient_user_id.in_(list(users)),
        )
    )
    return set(rows.scalars())


def case_composer(kind: str, model: Any) -> Composer:
    """Subject = the in-app title; body: the title, the new status for a status change (it is
    the update itself), and the link (spec 9.2). None when the record is gone or purged."""

    async def compose(db: AsyncSession, job: PendingEmail, app_url: str) -> tuple[str, str] | None:
        found = (
            await db.execute(
                select(property_address_expr(), model.reference_no, model.purged_at)
                .join(Property, Property.id == model.property_id)
                .where(model.id == job.target_id)
            )
        ).one_or_none()
        if found is None or found[2] is not None:
            return None
        address, number, _ = found
        title = TITLES[job.type].format(address=address, reference=format_reference(kind, number))
        status = job.extra.get("status")
        now = f"It is now: {status}.\n\n" if status else ""
        link = CASE_LINKS[kind].format(id=job.target_id)
        return title, f"{title}.\n\n{now}Sign in to see it: {app_url}{link}\n"

    return compose


def register_case_composers(kind: str, model: Any, types: Collection[str]) -> None:
    composer = case_composer(kind, model)
    for type_ in types:
        register_composer(type_, composer)
````

New file `backend/app/complaints/notify.py`:

````python
"""Complaint notifications (spec 8a, section 9.1). Internal entries never notify the
complainant or landlords; landlords hear of a complaint only when it is submitted and closed,
matching their summary view (D14). The actor is never notified."""

from uuid import UUID

from sqlalchemy import select

from app.auth.deps import Ctx
from app.cases.notify import register_case_composers, with_unread
from app.cases.people import active_holders
from app.complaints import repository as repo
from app.complaints.models import Complaint
from app.issues import repository as issues_repo
from app.notifications.service import PendingEmail, notify
from app.properties.models import PropertyLandlord

CATEGORY = "complaints"
TARGET = "complaint"
SUBMITTED = "complaint.submitted"
UPDATED = "complaint.updated"
COMMENT = "complaint.comment"
ASSIGNED = "complaint.assigned"
INTERNAL_NOTE = "complaint.internal_note"
CLOSED = "complaint.closed"


async def _managers(ctx: Ctx) -> list[UUID]:
    holders = active_holders("complaints.manage", ctx.agency_id)
    return list((await ctx.db.execute(holders)).scalars())


async def _landlords(ctx: Ctx, row: repo.ComplaintRow) -> list[UUID]:
    rows = await ctx.db.execute(
        select(PropertyLandlord.user_id).where(PropertyLandlord.property_id == row.property_id)
    )
    return list(rows.scalars())


async def _complainant(ctx: Ctx, row: repo.ComplaintRow) -> list[UUID]:
    """The complainant while they can still see it (on the tenancy, spec 6.1)."""
    on = await issues_repo.is_tenant_of(ctx.db, row.tenancy_id, row.complainant_user_id)
    return [row.complainant_user_id] if on else []


async def _handler(ctx: Ctx, complaint_id: UUID) -> UUID | None:
    found = await ctx.db.execute(
        select(Complaint.handler_user_id).where(Complaint.id == complaint_id)
    )
    handler: UUID | None = found.scalar_one()
    return handler


async def _with_read_rule(
    ctx: Ctx, type_: str, row: repo.ComplaintRow, recipients: list[UUID]
) -> list[PendingEmail]:
    waiting = await with_unread(ctx.db, type_, row.id, recipients)
    email_to = {u for u in recipients if u not in waiting}
    return await notify(ctx, recipients, type_, CATEGORY, TARGET, row.id, email_to=email_to)


async def submitted(ctx: Ctx, row: repo.ComplaintRow) -> list[PendingEmail]:
    recipients = [*(await _managers(ctx)), *(await _landlords(ctx, row))]
    return await notify(ctx, recipients, SUBMITTED, CATEGORY, TARGET, row.id)


async def updated(ctx: Ctx, row: repo.ComplaintRow, update: repo.UpdateRow) -> list[PendingEmail]:
    """After a response, an internal note, a comment, a status change or a deadline change."""
    if update.kind == "internal_note":
        handler = await _handler(ctx, row.id)
        recipients = [handler] if handler is not None else []
        return await notify(
            ctx, recipients, INTERNAL_NOTE, CATEGORY, TARGET, row.id, email_to=set()
        )
    if update.kind == "comment":
        handler = await _handler(ctx, row.id)
        managers = await _managers(ctx)
        recipients = [handler] if handler is not None and handler in managers else managers
        return await _with_read_rule(ctx, COMMENT, row, recipients)
    if update.visibility == "shared":
        return await _with_read_rule(ctx, UPDATED, row, await _complainant(ctx, row))
    return []  # pragma: no cover - handler changes notify through `assigned`


async def assigned(ctx: Ctx, complaint_id: UUID, handler: UUID) -> list[PendingEmail]:
    return await notify(ctx, [handler], ASSIGNED, CATEGORY, TARGET, complaint_id)


async def closed(ctx: Ctx, row: repo.ComplaintRow) -> list[PendingEmail]:
    recipients = [*(await _complainant(ctx, row)), *(await _landlords(ctx, row))]
    return await notify(ctx, recipients, CLOSED, CATEGORY, TARGET, row.id)


register_case_composers(
    TARGET, Complaint, (SUBMITTED, UPDATED, COMMENT, ASSIGNED, INTERNAL_NOTE, CLOSED)
)
````

Diff for `backend/app/complaints/router.py`:

````diff
diff --git a/backend/app/complaints/router.py b/backend/app/complaints/router.py
index 3192324..e1d6481 100644
--- a/backend/app/complaints/router.py
+++ b/backend/app/complaints/router.py
@@ -4,7 +4,7 @@ from fastapi import APIRouter, Depends, Request
 
 from app.auth.deps import Ctx, require
 from app.cases import limits
-from app.complaints import service
+from app.complaints import notify, service
 from app.complaints.schemas import (
     ComplaintCategory,
     ComplaintCloseIn,
@@ -24,6 +24,7 @@ from app.core.documents import DocumentStore, get_documents
 from app.core.pagination import DEFAULT_LIMIT, Page, clamp_limit
 from app.core.ratelimit import rate_limit
 from app.evidence.schemas import EvidencePresignOut
+from app.notifications.service import PendingEmail, deliver
 
 router = APIRouter(prefix="/api/v1", tags=["complaints"])
 # A tenant raises on their own tenancy; the managing side records on a tenant's behalf.
@@ -31,6 +32,17 @@ _raise = require("complaints.manage", "complaints.raise")
 WRITE_LIMIT = [Depends(rate_limit("case-write", "rate_limit_auth_per_minute"))]
 
 
+async def _commit_and_deliver(
+    request: Request, ctx: Ctx, pending: list[PendingEmail], limit: limits.Kind | None
+) -> None:
+    """Commit, count the hourly limit, then send the emails (never before the commit)."""
+    await ctx.db.commit()
+    if limit is not None:
+        await limits.count(request, limit, ctx.user_id)
+    settings = request.app.state.settings
+    await deliver(ctx, request.app.state.email, settings.app_base_url, pending)
+
+
 def _files(request: Request) -> service.Files | None:
     if request.app.state.settings.documents_bucket:
         return request.app.state.documents, request.app.state.scanner
@@ -79,9 +91,9 @@ async def raise_complaint(
     await limits.check(request, "case", ctx.user_id)
     complaint_id = await service.create_complaint(ctx, body)
     row, _ = await service.visible(ctx, complaint_id)
+    pending = await notify.submitted(ctx, row)
     out = await service.build_out(ctx, row)
-    await ctx.db.commit()
-    await limits.count(request, "case", ctx.user_id)
+    await _commit_and_deliver(request, ctx, pending, "case")
     return out
 
 
@@ -138,9 +150,9 @@ async def add_complaint_update(
 ) -> ComplaintUpdateOut:
     await limits.check(request, "case-update", ctx.user_id)
     row, created = await service.add_update(ctx, complaint_id, body)
+    pending = await notify.updated(ctx, row, created)
     out = await service.update_out(ctx, row, created)
-    await ctx.db.commit()
-    await limits.count(request, "case-update", ctx.user_id)
+    await _commit_and_deliver(request, ctx, pending, "case-update")
     return out
 
 
@@ -150,11 +162,13 @@ async def add_complaint_update(
 async def change_complaint_status(
     complaint_id: UUID,
     body: ComplaintStatusIn,
+    request: Request,
     ctx: Ctx = Depends(require("complaints.manage")),
 ) -> ComplaintUpdateOut:
     row, created = await service.change_status(ctx, complaint_id, body)
+    pending = await notify.updated(ctx, row, created)
     out = await service.update_out(ctx, row, created)
-    await ctx.db.commit()
+    await _commit_and_deliver(request, ctx, pending, None)
     return out
 
 
@@ -162,12 +176,16 @@ async def change_complaint_status(
 async def patch_complaint(
     complaint_id: UUID,
     body: ComplaintPatchIn,
+    request: Request,
     ctx: Ctx = Depends(require("complaints.manage")),
 ) -> ComplaintOut:
-    await service.patch_complaint(ctx, complaint_id, body)
+    row, deadline, handler = await service.patch_complaint(ctx, complaint_id, body)
+    pending = await notify.updated(ctx, row, deadline) if deadline else []
+    if handler is not None:
+        pending += await notify.assigned(ctx, complaint_id, handler)
     row, _ = await service.visible(ctx, complaint_id)
     out = await service.build_out(ctx, row)
-    await ctx.db.commit()
+    await _commit_and_deliver(request, ctx, pending, None)
     return out
 
 
@@ -175,10 +193,12 @@ async def patch_complaint(
 async def close_complaint(
     complaint_id: UUID,
     body: ComplaintCloseIn,
+    request: Request,
     ctx: Ctx = Depends(require("complaints.manage")),
 ) -> ComplaintOut:
-    await service.close(ctx, complaint_id, body)
+    row, _ = await service.close(ctx, complaint_id, body)
+    pending = await notify.closed(ctx, row)
     row, _ = await service.visible(ctx, complaint_id)
     out = await service.build_out(ctx, row)
-    await ctx.db.commit()
+    await _commit_and_deliver(request, ctx, pending, None)
     return out
````

Diff for `backend/app/complaints/service.py`:

````diff
diff --git a/backend/app/complaints/service.py b/backend/app/complaints/service.py
index 12c1c1f..a548192 100644
--- a/backend/app/complaints/service.py
+++ b/backend/app/complaints/service.py
@@ -584,17 +584,21 @@ async def change_status(
     return row, created
 
 
-async def patch_complaint(ctx: Ctx, complaint_id: UUID, body: ComplaintPatchIn) -> None:
+async def patch_complaint(
+    ctx: Ctx, complaint_id: UUID, body: ComplaintPatchIn
+) -> tuple[repo.ComplaintRow, repo.UpdateRow | None, UUID | None]:
     """Handler (an internal entry) and response deadline (a shared entry); an unchanged value
-    writes nothing."""
+    writes nothing. Returns the row, the deadline entry and the newly assigned handler."""
     row = await _managing_row(ctx, complaint_id, "complaint.assign")
     fields = body.model_fields_set
     await _lock(ctx, row)
+    deadline: repo.UpdateRow | None = None
+    assigned: UUID | None = None
     if "response_due_on" in fields and body.response_due_on != row.response_due_on:
         due = body.response_due_on
         if due is not None and due < row.received_on:
             raise invalid("response_due_on", DEADLINE_BEFORE, str(due))
-        await _write(
+        deadline = await _write(
             ctx,
             row,
             kind="deadline_change",
@@ -618,6 +622,8 @@ async def patch_complaint(ctx: Ctx, complaint_id: UUID, body: ComplaintPatchIn)
         await _audit(
             ctx, "complaint.assign", row.id, handler_user_id=str(handler) if handler else None
         )
+        assigned = handler
+    return row, deadline, assigned
 
 
 async def close(
````

New file `backend/app/issues/notify.py`:

````python
"""Issue notifications (spec 8a, section 9.1). Followers of an issue: the tenants of its
tenancy, the landlords of its property, its handler, and every managing-side member who has
written on it; with no handler and no managing-side writer, every holder of `issues.manage`.
The actor is never notified (the shared service drops them)."""

from uuid import UUID

from sqlalchemy import select

from app.auth.deps import Ctx
from app.cases.notify import register_case_composers, with_unread
from app.cases.people import active_holders
from app.issues import repository as repo
from app.issues.models import Issue, IssueUpdate
from app.issues.service import STATUS_LABELS
from app.notifications.service import PendingEmail, notify
from app.properties.models import PropertyLandlord
from app.tenancies.models import TenancyTenant

CATEGORY = "issues"
TARGET = "issue"
REPORTED = "issue.reported"
STATUS_CHANGED = "issue.status_changed"
UPDATED = "issue.updated"
ASSIGNED = "issue.assigned"


async def _managers(ctx: Ctx) -> list[UUID]:
    return list((await ctx.db.execute(active_holders("issues.manage", ctx.agency_id))).scalars())


async def _tenants(ctx: Ctx, row: repo.IssueRow) -> list[UUID]:
    if row.tenancy_id is None:
        return []
    rows = await ctx.db.execute(
        select(TenancyTenant.user_id).where(
            TenancyTenant.tenancy_id == row.tenancy_id, TenancyTenant.user_id.is_not(None)
        )
    )
    return [u for u in rows.scalars() if u is not None]


async def _landlords(ctx: Ctx, row: repo.IssueRow) -> list[UUID]:
    rows = await ctx.db.execute(
        select(PropertyLandlord.user_id).where(PropertyLandlord.property_id == row.property_id)
    )
    return list(rows.scalars())


async def followers(ctx: Ctx, row: repo.IssueRow) -> list[UUID]:
    managers = set(await _managers(ctx))
    writers = await ctx.db.execute(
        select(IssueUpdate.author_user_id).where(IssueUpdate.issue_id == row.id).distinct()
    )
    managing = {u for u in writers.scalars() if u in managers}
    handler = await ctx.db.execute(select(Issue.handler_user_id).where(Issue.id == row.id))
    handler_id = handler.scalar_one()
    if handler_id is not None and handler_id in managers:
        managing.add(handler_id)
    if not managing:
        managing = managers
    return [*(await _tenants(ctx, row)), *(await _landlords(ctx, row)), *sorted(managing)]


async def reported(ctx: Ctx, row: repo.IssueRow) -> list[PendingEmail]:
    """Every holder of `issues.manage` and the landlords; the tenants too when the managing
    side recorded it."""
    recipients = [*(await _managers(ctx)), *(await _landlords(ctx, row))]
    if ctx.has("issues.manage"):
        recipients += await _tenants(ctx, row)
    return await notify(ctx, recipients, REPORTED, CATEGORY, TARGET, row.id)


async def updated(ctx: Ctx, row: repo.IssueRow, update: repo.UpdateRow) -> list[PendingEmail]:
    """A status change (reopening included) emails every follower with the new status; a
    comment emails only followers without an unread `issue.updated` entry for the issue."""
    recipients = await followers(ctx, row)
    if update.kind == "status_change" and update.to_status is not None:
        status = STATUS_LABELS[update.to_status]
        return await notify(
            ctx, recipients, STATUS_CHANGED, CATEGORY, TARGET, row.id, status=status
        )
    waiting = await with_unread(ctx.db, UPDATED, row.id, recipients)
    email_to = {u for u in recipients if u not in waiting}
    return await notify(ctx, recipients, UPDATED, CATEGORY, TARGET, row.id, email_to=email_to)


async def assigned(ctx: Ctx, issue_id: UUID, handler: UUID) -> list[PendingEmail]:
    return await notify(ctx, [handler], ASSIGNED, CATEGORY, TARGET, issue_id)


register_case_composers(TARGET, Issue, (REPORTED, STATUS_CHANGED, UPDATED, ASSIGNED))
````

Diff for `backend/app/issues/router.py`:

````diff
diff --git a/backend/app/issues/router.py b/backend/app/issues/router.py
index 1f52f78..93b92f3 100644
--- a/backend/app/issues/router.py
+++ b/backend/app/issues/router.py
@@ -8,7 +8,7 @@ from app.core.documents import DocumentStore, get_documents
 from app.core.pagination import DEFAULT_LIMIT, Page, clamp_limit
 from app.core.ratelimit import rate_limit
 from app.evidence.schemas import EvidencePresignOut
-from app.issues import service
+from app.issues import notify, service
 from app.issues.schemas import (
     IssueCategory,
     IssueFileIn,
@@ -23,6 +23,7 @@ from app.issues.schemas import (
     IssueUpdateOut,
     NewIssueFileIn,
 )
+from app.notifications.service import PendingEmail, deliver
 
 router = APIRouter(prefix="/api/v1", tags=["issues"])
 # A tenant reports on their own tenancy; the managing side records anywhere (spec 6.2).
@@ -31,6 +32,17 @@ _report = require("issues.manage", "issues.report")
 WRITE_LIMIT = [Depends(rate_limit("case-write", "rate_limit_auth_per_minute"))]
 
 
+async def _commit_and_deliver(
+    request: Request, ctx: Ctx, pending: list[PendingEmail], limit: limits.Kind | None
+) -> None:
+    """Commit, count the hourly limit, then send the emails (never before the commit)."""
+    await ctx.db.commit()
+    if limit is not None:
+        await limits.count(request, limit, ctx.user_id)
+    settings = request.app.state.settings
+    await deliver(ctx, request.app.state.email, settings.app_base_url, pending)
+
+
 def _files(request: Request) -> service.Files | None:
     """Pending scan results are read again when the document store is configured."""
     if request.app.state.settings.documents_bucket:
@@ -79,9 +91,9 @@ async def presign_new_issue_file(
 async def report_issue(body: IssueIn, request: Request, ctx: Ctx = Depends(_report)) -> IssueOut:
     await limits.check(request, "case", ctx.user_id)
     issue_id = await service.create_issue(ctx, body)
+    pending = await notify.reported(ctx, await service.visible_row(ctx, issue_id))
     out = await service.get_issue(ctx, issue_id)
-    await ctx.db.commit()
-    await limits.count(request, "case", ctx.user_id)
+    await _commit_and_deliver(request, ctx, pending, "case")
     return out
 
 
@@ -138,9 +150,9 @@ async def add_issue_update(
 ) -> IssueUpdateOut:
     await limits.check(request, "case-update", ctx.user_id)
     row, created = await service.add_update(ctx, issue_id, body)
+    pending = await notify.updated(ctx, row, created)
     out = await service.update_out(ctx, row, created)
-    await ctx.db.commit()
-    await limits.count(request, "case-update", ctx.user_id)
+    await _commit_and_deliver(request, ctx, pending, "case-update")
     return out
 
 
@@ -158,17 +170,21 @@ async def reopen_issue(
 ) -> IssueUpdateOut:
     await limits.check(request, "case-update", ctx.user_id)
     row, created = await service.reopen(ctx, issue_id, body)
+    pending = await notify.updated(ctx, row, created)
     out = await service.update_out(ctx, row, created)
-    await ctx.db.commit()
-    await limits.count(request, "case-update", ctx.user_id)
+    await _commit_and_deliver(request, ctx, pending, "case-update")
     return out
 
 
 @router.patch("/issues/{issue_id}", response_model=IssueOut)
 async def patch_issue(
-    issue_id: UUID, body: IssuePatchIn, ctx: Ctx = Depends(require("issues.update"))
+    issue_id: UUID,
+    body: IssuePatchIn,
+    request: Request,
+    ctx: Ctx = Depends(require("issues.update")),
 ) -> IssueOut:
-    await service.patch_issue(ctx, issue_id, body)
+    handler = await service.patch_issue(ctx, issue_id, body)
+    pending = await notify.assigned(ctx, issue_id, handler) if handler else []
     out = await service.get_issue(ctx, issue_id)
-    await ctx.db.commit()
+    await _commit_and_deliver(request, ctx, pending, None)
     return out
````

Diff for `backend/app/issues/service.py`:

````diff
diff --git a/backend/app/issues/service.py b/backend/app/issues/service.py
index cdc2133..9043bf7 100644
--- a/backend/app/issues/service.py
+++ b/backend/app/issues/service.py
@@ -582,9 +582,9 @@ async def reopen(
     return row, created
 
 
-async def patch_issue(ctx: Ctx, issue_id: UUID, body: IssuePatchIn) -> UUID:
+async def patch_issue(ctx: Ctx, issue_id: UUID, body: IssuePatchIn) -> UUID | None:
     """Priority (updaters) and handler (the managing side); each change writes its own update
-    row. An unchanged value writes nothing."""
+    row. An unchanged value writes nothing. Returns the newly assigned handler, if any."""
     row = await visible_row(ctx, issue_id)
     fields = body.model_fields_set
     if "handler_user_id" in fields and not ctx.has("issues.manage"):
@@ -595,6 +595,7 @@ async def patch_issue(ctx: Ctx, issue_id: UUID, body: IssuePatchIn) -> UUID:
     current = await repo.get_issue(ctx.db, row.id)  # read again under the lock
     if current is None:  # pragma: no cover - checked by the resolver above
         raise NotFound("issue not found")
+    assigned: UUID | None = None
     if "priority" in fields and body.priority != current.priority:
         await _write(
             ctx,
@@ -620,7 +621,8 @@ async def patch_issue(ctx: Ctx, issue_id: UUID, body: IssuePatchIn) -> UUID:
             handler_user_id=handler,
         )
         await _audit(ctx, "issue.assign", row.id, handler_user_id=str(handler) if handler else None)
-    return row.id
+        assigned = handler
+    return assigned
 
 
 async def update_out(ctx: Ctx, row: repo.IssueRow, update_row: repo.UpdateRow) -> IssueUpdateOut:
````

Diff for `backend/app/notifications/centre.py`:

````diff
diff --git a/backend/app/notifications/centre.py b/backend/app/notifications/centre.py
index e631474..209bfe0 100644
--- a/backend/app/notifications/centre.py
+++ b/backend/app/notifications/centre.py
@@ -12,8 +12,11 @@ from sqlalchemy.dialects.postgresql import insert as pg_insert
 from app.access.service import audit
 from app.agreements.models import Agreement
 from app.auth.deps import Ctx
+from app.cases.counters import format_reference
+from app.complaints.models import Complaint
 from app.core.errors import NotFound
 from app.core.pagination import Page, decode_id_cursor, encode_cursor
+from app.issues.models import Issue
 from app.messages.models import Conversation
 from app.notifications.models import (
     CATEGORIES,
@@ -44,7 +47,20 @@ TITLES = {
     "agreement.correction_requested": "Your signed copy for {address} needs a correction",
     "agreement.completed": "The agreement for {address} is complete",
     "message.received": "New message about {address}",
+    # Spec 8a, 9.2: the reference and the address only, never a title or a person.
+    "issue.reported": "New issue {reference} at {address}",
+    "issue.status_changed": "The status of issue {reference} at {address} has changed",
+    "issue.updated": "New update on issue {reference} at {address}",
+    "issue.assigned": "Issue {reference} at {address} has been assigned to you",
+    "complaint.submitted": "New complaint {reference} about {address}",
+    "complaint.updated": "There is an update on your complaint {reference}",
+    "complaint.comment": "The tenant has added to complaint {reference}",
+    "complaint.assigned": "Complaint {reference} has been assigned to you",
+    "complaint.internal_note": "New internal note on complaint {reference}",
+    "complaint.closed": "Complaint {reference} has been closed",
 }
+# Where each case target opens in the app.
+CASE_LINKS = {"issue": "/issues/{id}", "complaint": "/complaints/{id}"}
 
 
 def _now() -> datetime:
@@ -52,7 +68,8 @@ def _now() -> datetime:
 
 
 async def _targets(ctx: Ctx, rows: list[Notification]) -> dict[UUID, tuple[str, str | None]]:
-    """For each target: (property address, conversation subject or None)."""
+    """For each target: (property address, conversation subject or case reference or None).
+    Rows go through row-level security, so a target outside the workspace is never named."""
     ids: dict[str, set[UUID]] = defaultdict(set)
     for r in rows:
         ids[r.target_type].add(r.target_id)
@@ -72,6 +89,14 @@ async def _targets(ctx: Ctx, rows: list[Notification]) -> dict[UUID, tuple[str,
             .where(Conversation.id.in_(ids["conversation"]))
         )
         found.update({c_id: (address, subject) for c_id, address, subject in conversations})
+    for kind, model in (("issue", Issue), ("complaint", Complaint)):
+        if ids[kind]:
+            cases = await ctx.db.execute(
+                select(model.id, property_address_expr(), model.reference_no)
+                .join(Property, Property.id == model.property_id)
+                .where(model.id.in_(ids[kind]))
+            )
+            found.update({c_id: (address, format_reference(kind, n)) for c_id, address, n in cases})
     return found
 
 
@@ -81,6 +106,11 @@ def _title_and_link(
     if target is None:
         return GONE_TITLE, None
     address, subject = target
+    if row.target_type in CASE_LINKS:
+        title = TITLES.get(row.type, "You have a new notification").format(
+            address=address, reference=subject or ""
+        )
+        return title, CASE_LINKS[row.target_type].format(id=row.target_id)
     title = TITLES.get(row.type, "You have a new notification").format(address=address)
     if row.target_type == "conversation":
         return (f"{title}: {subject}" if subject else title), f"/messages/{row.target_id}"
````

Diff for `backend/app/notifications/models.py`:

````diff
diff --git a/backend/app/notifications/models.py b/backend/app/notifications/models.py
index 54f9791..ac9a229 100644
--- a/backend/app/notifications/models.py
+++ b/backend/app/notifications/models.py
@@ -8,8 +8,8 @@ from sqlalchemy.orm import Mapped, mapped_column
 from app.access.models import Base
 
 # Preference categories (spec D9); sub-projects 6, 8 and 9 add theirs with the check constraint.
-CATEGORIES = ("agreements", "messages")
-TARGET_TYPES = ("agreement", "conversation")
+CATEGORIES = ("agreements", "messages", "issues", "complaints")
+TARGET_TYPES = ("agreement", "conversation", "issue", "complaint")
 CHANNELS = ("email",)
 # `skipped`: recipient erased or target gone; `suppressed`: the recipient's preference is off.
 DELIVERY_STATUSES = ("sent", "failed", "skipped", "suppressed")
````

Diff for `backend/app/notifications/schemas.py`:

````diff
diff --git a/backend/app/notifications/schemas.py b/backend/app/notifications/schemas.py
index 96c28bc..12d2109 100644
--- a/backend/app/notifications/schemas.py
+++ b/backend/app/notifications/schemas.py
@@ -4,7 +4,7 @@ from uuid import UUID
 
 from pydantic import BaseModel, Field
 
-NotificationCategory = Literal["agreements", "messages"]
+NotificationCategory = Literal["agreements", "messages", "issues", "complaints"]
 DeliveryStatus = Literal["sent", "failed", "skipped", "suppressed"]
 
 
@@ -15,7 +15,7 @@ class NotificationOut(BaseModel):
     id: UUID
     type: str
     category: NotificationCategory
-    target_type: Literal["agreement", "conversation"]
+    target_type: Literal["agreement", "conversation", "issue", "complaint"]
     target_id: UUID
     title: str
     link: str | None
````

- [ ] **Step 4: Run the tests and the gate**

```bash
cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest -q --deselect tests/integration/test_deps.py::test_rotated_token_is_saved_even_if_the_request_is_cancelled
```

Expected: the full backend suite passes.

- [ ] **Step 5: Commit**

```bash
git add backend/app/cases/notify.py backend/app/complaints/notify.py backend/app/complaints/router.py backend/app/complaints/service.py backend/app/issues/notify.py backend/app/issues/router.py backend/app/issues/service.py backend/app/notifications/centre.py backend/app/notifications/models.py backend/app/notifications/schemas.py backend/tests/integration/test_case_notifications_api.py backend/tests/integration/test_notifications_api.py
git commit -m "feat(cases): issue and complaint notifications on the shared service" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```


### Task B-8: Erasure blocker and notice, the cases retention family, dashboard summaries; regenerate the client types

Retention joins the daily `purge-applications` job as the family `cases` (spec 10.3): expired issues and complaints are purged (evidence objects and thumbnails deleted, text and file names blanked, rows kept), evidence staged more than 24 hours ago and never linked is removed, and the output gains three counters. Erasure (10.2) gains the blocker `open_complaint` and the notice "Issues and complaints they reported are kept until {date}, then removed". `GET /issues/summary` and `GET /complaints/summary` feed the Home cards. The case person schema is renamed `CasePersonOut` because its name clashed with the people module's `PersonOut` in the OpenAPI schema. Then the OpenAPI schema and both clients' types are regenerated for every schema change of B-2 to B-8.

**Files:**

- Create: `backend/app/cases/retention.py`
- Modify: `backend/app/cases/schemas.py`
- Modify: `backend/app/cli.py`
- Modify: `backend/app/complaints/router.py`
- Modify: `backend/app/complaints/schemas.py`
- Modify: `backend/app/complaints/service.py`
- Modify: `backend/app/issues/router.py`
- Modify: `backend/app/issues/schemas.py`
- Modify: `backend/app/issues/service.py`
- Modify: `backend/app/people/erasure.py`
- Modify: `backend/app/people/repository.py`
- Modify: `backend/app/people/schemas.py`
- Create: `backend/tests/integration/test_cases_erasure_retention.py`
- Modify: `backend/tests/integration/test_marketplace_reports.py`
- Modify: `backend/tests/integration/test_purge_isolation.py`
- Modify: `backend/tests/integration/test_retention.py`
- Modify: `backend/tests/isolation/test_isolation_matrix.py`
- Regenerate: `frontend/openapi.json`
- Regenerate: `frontend/src/api/schema.d.ts`
- Regenerate: `public-site/src/api/schema.d.ts`

**Interfaces:**

- `app.cases.retention`: `CasePurge(issues, complaints, staged_evidence)`, `years_after(day, years) -> date`, `purge_agency_cases(db, store, agency_id, *, now, issue_years, complaint_years)`, `purge_cases(engine, store, *, issue_years, complaint_years, now=None) -> CasePurge`.
- `app.people.repository`: `has_open_complaint(db, user_id)`, `KeptCase`, `kept_cases(db, user_id)`; `app.people.erasure.case_kept_until(kept, settings) -> date | None`; `EraseBlocker` gains `open_complaint`.
- `app.issues.schemas.IssueSummaryOut(open_by_status, open_by_priority, unassigned)` (`unassigned` for the managing side only); `app.complaints.schemas.ComplaintSummaryCountsOut(open, overdue, escalated)`; routes `GET /issues/summary` and `GET /complaints/summary` (in `AGENCY_SCOPED_EXEMPT`: counts over what the caller can see).
- `purge-applications` output gains `cases_purged`, `complaints_purged`, `staged_evidence_purged`.

- [ ] **Step 1: Write the tests**

New file `backend/tests/integration/test_cases_erasure_retention.py`:

````python
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from app.cases.retention import purge_cases
from app.core.config import Settings
from app.people.erasure import case_kept_until
from app.people.repository import KeptCase
from tests.auth_helpers import bearer_for_role
from tests.factories import (
    add_tenancy_tenant,
    audit_rows,
    create_agency,
    create_complaint,
    create_complaint_update,
    create_evidence,
    create_issue,
    create_issue_update,
    create_membership,
    create_property,
    create_tenancy,
    create_user,
)
from tests.fakes import FakeDocumentStore, FakeIdentityProvider
from tests.integration.test_conversations_api import _exec, _h
from tests.integration.test_messages_erasure_retention import _one
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
NOW = datetime(2033, 6, 1, 12, tzinfo=UTC)
LONG_AGO = datetime(2026, 1, 10, 9, tzinfo=UTC)


async def _people(engine: AsyncEngine) -> dict[str, Any]:
    agency = await create_agency(engine)
    prop = await create_property(engine, agency)
    tenant = await create_user(engine, sub=f"sub-{uuid4()}", full_name="Tess Tenant")
    await create_membership(engine, agency, tenant, "tenant")
    staff = await create_user(engine, sub=f"sub-{uuid4()}")
    await create_membership(engine, agency, staff, "agency_staff")
    return {"agency": agency, "property": prop, "tenant": tenant, "staff": staff}


async def test_an_open_complaint_blocks_erasure_and_the_notice_names_the_date(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    p = await _people(migrator_engine)
    a = p["agency"]
    tenancy = await create_tenancy(
        migrator_engine, a, p["property"], status="ended", start_date=date(2026, 3, 1)
    )
    await add_tenancy_tenant(migrator_engine, a, tenancy, user_id=p["tenant"], is_lead=True)
    issue = await create_issue(
        migrator_engine,
        a,
        p["property"],
        p["tenant"],
        tenancy_id=tenancy,
        description="Flat 4 boiler",
        last_activity_at=datetime(2026, 2, 1, tzinfo=UTC),
    )
    complaint = await create_complaint(migrator_engine, a, p["property"], tenancy, p["tenant"])
    admin = await bearer_for_role(issuer, idp, migrator_engine, "agency_admin", a)
    person = (await client.get(f"/api/v1/people/{p['tenant']}", headers=admin["headers"])).json()
    assert person["can_erase"] is False
    assert "open_complaint" in person["erase_blockers"]
    r = await client.post(
        f"/api/v1/people/{p['tenant']}/erase",
        headers=admin["headers"],
        json={"confirm_name": "Tess Tenant"},
    )
    assert r.status_code == 409 and "they have an open complaint" in r.json()["detail"]
    await _exec(
        migrator_engine,
        a,
        "UPDATE complaints SET status = 'closed', outcome = 'upheld', "
        "closed_at = '2026-04-01T10:00:00Z' WHERE id = :c",
        c=complaint,
    )
    person = (await client.get(f"/api/v1/people/{p['tenant']}", headers=admin["headers"])).json()
    assert person["can_erase"] is True
    # The issue: six years after the tenancy ended; the complaint: six after closing.
    assert person["erase_notice"] == (
        "Issues and complaints they reported are kept until 1 April 2032, then removed"
    )
    r = await client.post(
        f"/api/v1/people/{p['tenant']}/erase",
        headers=admin["headers"],
        json={"confirm_name": "Tess Tenant"},
    )
    assert r.status_code == 200, r.text
    # Text stays inside retention; the reporter shows as "Erased person".
    r = await client.get(f"/api/v1/issues/{issue}", headers=admin["headers"])
    assert r.json()["description"] == "Flat 4 boiler"
    assert r.json()["reported_by"]["name"] == "Erased person"


def test_kept_until_per_case(settings: Settings) -> None:
    at = datetime(2026, 5, 4, 10, tzinfo=UTC)

    def case(**kw: Any) -> KeptCase:
        values: dict[str, Any] = {
            "kind": "issue",
            "tenancy_status": "ended",
            "ended_on": date(2026, 3, 1),
            "status": "submitted",
            "last_activity_at": at,
            "closed_at": None,
        }
        return KeptCase(**(values | kw))

    assert case_kept_until(case(), settings) == date(2032, 5, 4)  # the later of the two
    assert case_kept_until(case(ended_on=date(2026, 9, 1)), settings) == date(2032, 9, 1)
    assert case_kept_until(case(tenancy_status="active", ended_on=None), settings) is None
    assert case_kept_until(case(tenancy_status=None, ended_on=None), settings) is None
    resolved = case(tenancy_status=None, ended_on=None, status="resolved")
    assert case_kept_until(resolved, settings) == date(2032, 5, 4)
    assert case_kept_until(case(kind="complaint", closed_at=at), settings) == date(2032, 5, 4)
    assert case_kept_until(case(kind="complaint"), settings) is None


async def test_the_purge_blanks_expired_records_and_keeps_the_rest(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    p = await _people(migrator_engine)
    a, prop = p["agency"], p["property"]
    store = FakeDocumentStore()
    ended = await create_tenancy(
        migrator_engine, a, prop, status="ended", start_date=date(2026, 1, 1)
    )
    other_prop = await create_property(migrator_engine, a)
    running = await create_tenancy(
        migrator_engine, a, other_prop, status="active", start_date=date(2026, 1, 1)
    )
    old = await create_issue(
        migrator_engine,
        a,
        prop,
        p["tenant"],
        tenancy_id=ended,
        last_activity_at=LONG_AGO,
    )
    await create_issue_update(migrator_engine, a, old, p["staff"], body="Plumber Tuesday")
    photo = await create_evidence(migrator_engine, a, prop, p["tenant"], issue_id=old)
    keys = [f"evidence/{a}/issue/{photo}", f"evidence/{a}/issue/{photo}.thumb"]
    for key in keys:
        store.objects[key] = b"x"
    on_running = await create_issue(
        migrator_engine, a, other_prop, p["tenant"], tenancy_id=running, last_activity_at=LONG_AGO
    )
    open_property_issue = await create_issue(
        migrator_engine, a, prop, p["staff"], last_activity_at=LONG_AGO
    )
    resolved_property_issue = await create_issue(
        migrator_engine, a, prop, p["staff"], status="resolved", last_activity_at=LONG_AGO
    )
    closed = await create_complaint(
        migrator_engine,
        a,
        prop,
        ended,
        p["tenant"],
        status="closed",
        outcome="upheld",
        closed_at=LONG_AGO,
    )
    await create_complaint_update(migrator_engine, a, closed, p["staff"], body="Sorry")
    open_complaint = await create_complaint(migrator_engine, a, prop, ended, p["tenant"])
    staged = await create_evidence(
        migrator_engine, a, prop, p["tenant"], created_at=NOW - timedelta(hours=25)
    )
    fresh = await create_evidence(
        migrator_engine, a, prop, p["tenant"], created_at=NOW - timedelta(hours=2)
    )

    result = await purge_cases(app_engine, store, issue_years=6, complaint_years=6, now=NOW)
    assert (result.issues, result.complaints, result.staged_evidence) >= (2, 1, 1)
    issues = await _one(
        migrator_engine,
        a,
        "SELECT id, purged_at IS NOT NULL, title, description FROM issues WHERE agency_id = :a",
        a=a,
    )
    purged = {r[0]: r[1] for r in issues}
    assert purged == {
        old: True,
        on_running: False,
        open_property_issue: False,
        resolved_property_issue: True,
    }
    assert all(r[2] == "" and r[3] == "" for r in issues if r[1])
    bodies = await _one(
        migrator_engine,
        a,
        "SELECT body, blanked_at IS NOT NULL FROM issue_updates WHERE issue_id = :i",
        i=old,
    )
    assert bodies and all(b == ("", True) for b in bodies)
    assert all(k not in store.objects for k in keys)
    files = await _one(
        migrator_engine,
        a,
        "SELECT id, purged_at IS NOT NULL, display_filename FROM evidence_files "
        "WHERE agency_id = :a",
        a=a,
    )
    state = {r[0]: (r[1], r[2]) for r in files}
    assert state[photo] == (True, "") and state[staged] == (True, "")
    assert state[fresh] == (False, "leak.jpg")
    complaints = await _one(
        migrator_engine,
        a,
        "SELECT id, purged_at IS NOT NULL, status, outcome FROM complaints WHERE agency_id = :a",
        a=a,
    )
    assert {r[0]: r[1:] for r in complaints} == {
        closed: (True, "closed", "upheld"),  # references, statuses and outcomes remain
        open_complaint: (False, "submitted", None),
    }
    audits = {r["action"]: r for r in await audit_rows(migrator_engine, a)}
    assert audits["issue.purge"]["metadata"] == {
        "issues_purged": 2,
        "updates_blanked": 3,
        "files_deleted": 1,
    }
    assert audits["issue.purge"]["target_type"] is None
    assert audits["complaint.purge"]["metadata"]["complaints_purged"] == 1
    assert audits["evidence.purge"]["metadata"] == {"staged_files_deleted": 1}
    # Idempotent: nothing more to do.
    again = await purge_cases(app_engine, store, issue_years=6, complaint_years=6, now=NOW)
    assert (again.issues, again.complaints, again.staged_evidence) == (0, 0, 0)


async def test_a_storage_failure_skips_the_record_until_the_next_run(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    p = await _people(migrator_engine)
    a = p["agency"]
    issue = await create_issue(
        migrator_engine, a, p["property"], p["staff"], status="resolved", last_activity_at=LONG_AGO
    )
    await create_evidence(migrator_engine, a, p["property"], p["staff"], issue_id=issue)
    result = await purge_cases(app_engine, None, issue_years=6, complaint_years=6, now=NOW)
    assert result.issues == 0
    rows = await _one(
        migrator_engine, a, "SELECT purged_at IS NULL, title FROM issues WHERE id = :i", i=issue
    )
    assert rows[0][0] is True and rows[0][1] != ""


async def test_issue_and_complaint_summaries_count_what_the_caller_sees(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    p = await _people(migrator_engine)
    a, prop = p["agency"], p["property"]
    tenancy = await create_tenancy(migrator_engine, a, prop, status="active")
    await add_tenancy_tenant(migrator_engine, a, tenancy, user_id=p["tenant"], is_lead=True)
    staff = await bearer_for_role(issuer, idp, migrator_engine, "agency_staff", a)
    tenant_h = await _h(issuer, idp, migrator_engine, "tenant", a, p["tenant"])
    await create_issue(migrator_engine, a, prop, p["tenant"], tenancy_id=tenancy, priority="urgent")
    await create_issue(
        migrator_engine, a, prop, p["staff"], status="in_progress", handler_user_id=staff["user"]
    )
    await create_issue(migrator_engine, a, prop, p["staff"], status="resolved")
    await create_complaint(
        migrator_engine, a, prop, tenancy, p["tenant"], response_due_on=date(2020, 1, 1)
    )
    await create_complaint(migrator_engine, a, prop, tenancy, p["tenant"], status="escalated")
    await create_complaint(
        migrator_engine, a, prop, tenancy, p["tenant"], status="closed", outcome="upheld"
    )
    r = await client.get("/api/v1/issues/summary", headers=staff["headers"])
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["open_by_status"]["submitted"] == 1 and out["open_by_status"]["in_progress"] == 1
    assert "resolved" not in out["open_by_status"]
    assert out["open_by_priority"] == {"low": 0, "normal": 1, "high": 0, "urgent": 1}
    assert out["unassigned"] == 1
    r = await client.get("/api/v1/issues/summary", headers=tenant_h)
    assert r.json()["open_by_status"]["submitted"] == 1
    assert sum(r.json()["open_by_status"].values()) == 1 and r.json()["unassigned"] is None
    r = await client.get("/api/v1/complaints/summary", headers=staff["headers"])
    assert r.json() == {"open": 2, "overdue": 1, "escalated": 1}
    r = await client.get("/api/v1/complaints/summary", headers=tenant_h)
    assert r.json() == {"open": 2, "overdue": 1, "escalated": 1}
````

Diff for `backend/tests/integration/test_marketplace_reports.py`:

````diff
diff --git a/backend/tests/integration/test_marketplace_reports.py b/backend/tests/integration/test_marketplace_reports.py
index 13bd491..39df48f 100644
--- a/backend/tests/integration/test_marketplace_reports.py
+++ b/backend/tests/integration/test_marketplace_reports.py
@@ -230,6 +230,9 @@ async def test_the_daily_purge_command_also_purges_reports(
         "unsent_attachments_purged",
         "notifications_deleted",
         "deliveries_deleted",
+        "cases_purged",
+        "complaints_purged",
+        "staged_evidence_purged",
         "report_ip_hashes_cleared",
         "reports_deleted",
     }
````

Diff for `backend/tests/integration/test_purge_isolation.py`:

````diff
diff --git a/backend/tests/integration/test_purge_isolation.py b/backend/tests/integration/test_purge_isolation.py
index 0be827c..4567f92 100644
--- a/backend/tests/integration/test_purge_isolation.py
+++ b/backend/tests/integration/test_purge_isolation.py
@@ -13,6 +13,8 @@ from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession
 
 from app import cli
 from app.agreements import retention as agreement_retention
+from app.cases import retention as case_retention
+from app.cases.retention import CasePurge
 from app.core.config import Settings
 from app.messages import retention as message_retention
 from app.messages.retention import MessagePurge, purge_messages
@@ -51,6 +53,7 @@ async def test_cli_purge_keeps_going_after_one_agency_fails_in_every_loop(
         "viewings": [],
         "agreements": [],
         "messages": [],
+        "cases": [],
     }
 
     def visit(job: str, agency_id: UUID) -> int:
@@ -71,10 +74,14 @@ async def test_cli_purge_keeps_going_after_one_agency_fails_in_every_loop(
     async def messages(_db: AsyncSession, _store: Any, agency_id: UUID, **_k: Any) -> MessagePurge:
         return MessagePurge(conversations=visit("messages", agency_id))
 
+    async def cases(_db: AsyncSession, _store: Any, agency_id: UUID, **_k: Any) -> CasePurge:
+        return CasePurge(issues=visit("cases", agency_id))
+
     monkeypatch.setattr(people_retention, "purge_agency", applications)
     monkeypatch.setattr(people_retention, "purge_agency_viewings", viewings)
     monkeypatch.setattr(agreement_retention, "purge_agency_agreements", agreements)
     monkeypatch.setattr(message_retention, "purge_agency_messages", messages)
+    monkeypatch.setattr(case_retention, "purge_agency_cases", cases)
     monkeypatch.setattr(cli, "S3DocumentStore", lambda _s: FakeDocumentStore())
     monkeypatch.setattr(cli, "get_settings", lambda: settings)
     monkeypatch.setattr(sys, "argv", ["app.cli", "purge-applications"])
@@ -90,6 +97,7 @@ async def test_cli_purge_keeps_going_after_one_agency_fails_in_every_loop(
     counters = json.loads(out.out)
     assert counters["purged"] >= 1 and counters["viewings_purged"] >= 1
     assert counters["agreements_purged"] >= 1 and counters["conversations_purged"] >= 1
+    assert counters["cases_purged"] >= 1
     assert exc.value.code == 1
     assert "purge incomplete" in out.err
     failures = [r for r in caplog.records if getattr(r, "fields", {}).get("agency_id")]
````

Diff for `backend/tests/integration/test_retention.py`:

````diff
diff --git a/backend/tests/integration/test_retention.py b/backend/tests/integration/test_retention.py
index f03085f..081b87c 100644
--- a/backend/tests/integration/test_retention.py
+++ b/backend/tests/integration/test_retention.py
@@ -237,6 +237,9 @@ async def test_cli_purge_applications_runs_as_app_user(
         "unsent_attachments_purged": 0,
         "notifications_deleted": 0,
         "deliveries_deleted": 0,
+        "cases_purged": 0,
+        "complaints_purged": 0,
+        "staged_evidence_purged": 0,
         "report_ip_hashes_cleared": 0,
         "reports_deleted": 0,
     }
````

Diff for `backend/tests/isolation/test_isolation_matrix.py`:

````diff
diff --git a/backend/tests/isolation/test_isolation_matrix.py b/backend/tests/isolation/test_isolation_matrix.py
index f1875b7..6cb9012 100644
--- a/backend/tests/isolation/test_isolation_matrix.py
+++ b/backend/tests/isolation/test_isolation_matrix.py
@@ -792,6 +792,10 @@ AGENCY_SCOPED_EXEMPT = {
     # Managing-side members of the active workspace (spec 8a, 7.1): no record id. Tested in
     # test_issue_updates_api.py.
     ("GET", "/api/v1/handlers"),
+    # Counts over what the caller can see in the active workspace (spec 8a, 7.1 and 7.2).
+    # Tested in test_cases_erasure_retention.py.
+    ("GET", "/api/v1/issues/summary"),
+    ("GET", "/api/v1/complaints/summary"),
 }
 # Sign-in and session routes: no agency records (part A tests cover them).
 AUTH_EXEMPT = {
````

- [ ] **Step 2: Run them and see them fail**

```bash
cd backend && uv run pytest tests/integration/test_cases_erasure_retention.py tests/integration/test_retention.py tests/integration/test_purge_isolation.py tests/integration/test_marketplace_reports.py tests/isolation/test_isolation_matrix.py -q
```

Expected: `test_cases_erasure_retention.py` fails at import (no `app.cases.retention`); the purge output and family tests fail on the missing `cases` counters; the matrix fails on the two summary routes.

- [ ] **Step 3: Implement**

New file `backend/app/cases/retention.py`:

````python
"""Issue, complaint and evidence retention (spec 8a, section 10.3): the `cases` family of the
daily `purge-applications` job, one transaction per agency.

- Issues with a tenancy are kept until `issue_retention_years` after the later of the
  tenancy's end date and the issue's last activity; issues on a tenancy that has not ended are
  never purged. Issues without a tenancy are kept until that many years after their last
  activity, once resolved.
- Complaints are kept until `complaint_retention_years` after they were closed; open
  complaints are never purged.
- A purge deletes the evidence objects and thumbnails (only the job's role may delete),
  blanks the title, the description, every update body and the file names, and sets
  `purged_at`. Rows stay, so references, statuses, dates and counts remain. A storage failure
  skips that record until the next run.
- Evidence staged more than 24 hours ago and never linked is deleted and marked purged.
Idempotent: purged rows are skipped. Audit rows hold counts only.
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.access.service import audit
from app.complaints.models import Complaint, ComplaintUpdate
from app.core.db import set_db_scope
from app.core.documents import DocumentStore
from app.core.maintenance import each_agency, raise_if_failed
from app.evidence.models import EvidenceFile
from app.issues.models import Issue, IssueUpdate
from app.tenancies.models import Tenancy

log = logging.getLogger(__name__)
STAGED_HOURS = 24


@dataclass
class CasePurge:
    issues: int = 0
    complaints: int = 0
    staged_evidence: int = 0

    def add(self, other: "CasePurge") -> None:
        self.issues += other.issues
        self.complaints += other.complaints
        self.staged_evidence += other.staged_evidence


@dataclass
class _Counts:
    records: int = 0
    updates: int = 0
    files: int = 0


def years_after(day: date, years: int) -> date:
    try:
        return day.replace(year=day.year + years)
    except ValueError:  # 29 February
        return day.replace(year=day.year + years, day=28)


def _cutoff(now: datetime, years: int) -> datetime:
    day = years_after(now.date(), -years)
    return now.replace(year=day.year, month=day.month, day=day.day)


async def _expired_issues(db: AsyncSession, cutoff: datetime) -> list[UUID]:
    stmt = (
        select(Issue.id)
        .outerjoin(Tenancy, Tenancy.id == Issue.tenancy_id)
        .where(
            Issue.purged_at.is_(None),
            Issue.last_activity_at < cutoff,
            or_(
                and_(Issue.tenancy_id.is_(None), Issue.status == "resolved"),
                and_(Tenancy.status == "ended", Tenancy.ended_on < cutoff.date()),
            ),
        )
        .order_by(Issue.id)
    )
    return list((await db.execute(stmt)).scalars())


async def _expired_complaints(db: AsyncSession, cutoff: datetime) -> list[UUID]:
    stmt = (
        select(Complaint.id)
        .where(
            Complaint.purged_at.is_(None),
            Complaint.status == "closed",
            Complaint.closed_at < cutoff,
        )
        .order_by(Complaint.id)
    )
    return list((await db.execute(stmt)).scalars())


async def _delete_objects(store: DocumentStore | None, keys: list[str], what: str) -> bool:
    """Delete the objects; False (retry on the next run) when storage fails or is not set up."""
    if not keys:
        return True
    if store is None:
        log.error("case retention needs document storage", extra={"fields": {"what": what}})
        return False
    try:
        for key in keys:
            await store.delete(key)
    except Exception as exc:  # noqa: BLE001 - retried on the next daily run
        log.error(
            "evidence delete failed",
            extra={"fields": {"what": what, "error_type": type(exc).__name__}},
        )
        return False
    return True


def _keys(rows: Sequence[Any]) -> list[str]:
    return [k for r in rows for k in (r.object_key, r.thumb_key) if k]


async def _purge_files(
    db: AsyncSession, store: DocumentStore | None, where: Any, what: str
) -> int | None:
    """Delete and mark the files matched by `where`; None when storage failed."""
    rows = (
        await db.execute(
            select(EvidenceFile.id, EvidenceFile.object_key, EvidenceFile.thumb_key).where(
                where, EvidenceFile.purged_at.is_(None)
            )
        )
    ).all()
    if not await _delete_objects(store, _keys(rows), what):
        return None
    if rows:
        await db.execute(
            update(EvidenceFile)
            .where(EvidenceFile.id.in_([r.id for r in rows]))
            .values(purged_at=func.now(), display_filename="")
        )
    return len(rows)


async def _purge_record(
    db: AsyncSession,
    store: DocumentStore | None,
    record: Any,
    updates: Any,
    file_column: Any,
    update_column: Any,
    record_id: UUID,
    counts: _Counts,
) -> None:
    files = await _purge_files(db, store, file_column == record_id, record.__tablename__)
    if files is None:
        return
    blanked = (
        await db.execute(
            update(updates)
            .where(update_column == record_id, updates.blanked_at.is_(None))
            .values(body="", blanked_at=func.now())
            .returning(updates.id)
        )
    ).all()
    await db.execute(
        update(record)
        .where(record.id == record_id)
        .values(title="", description="", purged_at=func.now(), updated_at=func.now())
    )
    counts.records += 1
    counts.updates += len(blanked)
    counts.files += files


async def _audit_counts(db: AsyncSession, agency_id: UUID, action: str, **counts: int) -> None:
    await audit(
        db,
        agency_id=agency_id,
        actor_user_id=None,
        action=action,
        outcome="allowed",
        metadata=counts,
    )


async def purge_agency_cases(
    db: AsyncSession,
    store: DocumentStore | None,
    agency_id: UUID,
    *,
    now: datetime,
    issue_years: int,
    complaint_years: int,
) -> CasePurge:
    await set_db_scope(db, agency_id=agency_id)
    issues, complaints = _Counts(), _Counts()
    for issue_id in await _expired_issues(db, _cutoff(now, issue_years)):
        await _purge_record(
            db,
            store,
            Issue,
            IssueUpdate,
            EvidenceFile.issue_id,
            IssueUpdate.issue_id,
            issue_id,
            issues,
        )
    for complaint_id in await _expired_complaints(db, _cutoff(now, complaint_years)):
        await _purge_record(
            db,
            store,
            Complaint,
            ComplaintUpdate,
            EvidenceFile.complaint_id,
            ComplaintUpdate.complaint_id,
            complaint_id,
            complaints,
        )
    staged = await _purge_files(
        db,
        store,
        and_(
            EvidenceFile.issue_id.is_(None),
            EvidenceFile.complaint_id.is_(None),
            EvidenceFile.created_at < now - timedelta(hours=STAGED_HOURS),
        ),
        "staged",
    )
    if issues.records:
        await _audit_counts(
            db,
            agency_id,
            "issue.purge",
            issues_purged=issues.records,
            updates_blanked=issues.updates,
            files_deleted=issues.files,
        )
    if complaints.records:
        await _audit_counts(
            db,
            agency_id,
            "complaint.purge",
            complaints_purged=complaints.records,
            updates_blanked=complaints.updates,
            files_deleted=complaints.files,
        )
    if staged:
        await _audit_counts(db, agency_id, "evidence.purge", staged_files_deleted=staged)
    return CasePurge(issues.records, complaints.records, staged or 0)


async def purge_cases(
    engine: AsyncEngine,
    store: DocumentStore | None,
    *,
    issue_years: int,
    complaint_years: int,
    now: datetime | None = None,
) -> CasePurge:
    """One transaction per agency; returns the totals. Raises `PurgeIncomplete` (after the
    other agencies ran) if any agency failed."""
    moment = now or datetime.now(UTC)

    async def work(db: AsyncSession, agency_id: UUID) -> CasePurge:
        return await purge_agency_cases(
            db,
            store,
            agency_id,
            now=moment,
            issue_years=issue_years,
            complaint_years=complaint_years,
        )

    done, failed = await each_agency(engine, "cases", work)
    total = CasePurge()
    for _agency_id, result in done:
        total.add(result)
    raise_if_failed("cases", total, failed)
    return total
````

Diff for `backend/app/cases/schemas.py`:

````diff
diff --git a/backend/app/cases/schemas.py b/backend/app/cases/schemas.py
index 6e2b4b2..f7a85f0 100644
--- a/backend/app/cases/schemas.py
+++ b/backend/app/cases/schemas.py
@@ -5,7 +5,7 @@ from pydantic import BaseModel
 from app.cases.people import RoleLabel
 
 
-class PersonOut(BaseModel):
+class CasePersonOut(BaseModel):
     """Who wrote or reported something (spec 6.3)."""
 
     name: str
````

Diff for `backend/app/cli.py`:

````diff
diff --git a/backend/app/cli.py b/backend/app/cli.py
index 42caf0b..b280b34 100644
--- a/backend/app/cli.py
+++ b/backend/app/cli.py
@@ -19,6 +19,7 @@ from app.access.service import identity_matches_email
 from app.access.slugs import unique_agency_slug
 from app.agreements.retention import purge_agreements
 from app.auth.idp import CognitoIdentityProvider, IdentityProvider
+from app.cases.retention import CasePurge, purge_cases
 from app.core.config import Settings, get_settings
 from app.core.db import set_db_scope
 from app.core.documents import DocumentStore, S3DocumentStore
@@ -185,6 +186,17 @@ async def _purge(settings: Settings, engine: AsyncEngine, documents: DocumentSto
                 notification_days=settings.notification_retention_days,
             ),
         )
+        cases = await _family(
+            "cases",
+            CasePurge(),
+            failed,
+            purge_cases(
+                engine,
+                store,
+                issue_years=settings.issue_retention_years,
+                complaint_years=settings.complaint_retention_years,
+            ),
+        )
     print(
         json.dumps(
             {
@@ -195,6 +207,9 @@ async def _purge(settings: Settings, engine: AsyncEngine, documents: DocumentSto
                 "unsent_attachments_purged": messages.unsent_attachments,
                 "notifications_deleted": messages.notifications,
                 "deliveries_deleted": messages.deliveries,
+                "cases_purged": cases.issues,
+                "complaints_purged": cases.complaints,
+                "staged_evidence_purged": cases.staged_evidence,
                 "report_ip_hashes_cleared": reports.ip_hashes_cleared,
                 "reports_deleted": reports.reports_deleted,
             }
````

Diff for `backend/app/complaints/router.py`:

````diff
diff --git a/backend/app/complaints/router.py b/backend/app/complaints/router.py
index e1d6481..507f0fb 100644
--- a/backend/app/complaints/router.py
+++ b/backend/app/complaints/router.py
@@ -15,6 +15,7 @@ from app.complaints.schemas import (
     ComplaintPatchIn,
     ComplaintStatus,
     ComplaintStatusIn,
+    ComplaintSummaryCountsOut,
     ComplaintSummaryOut,
     ComplaintUpdateIn,
     ComplaintUpdateOut,
@@ -74,6 +75,13 @@ async def list_complaints(
     )
 
 
+@router.get("/complaints/summary", response_model=ComplaintSummaryCountsOut)
+async def complaint_summary(
+    ctx: Ctx = Depends(require("complaints.view")),
+) -> ComplaintSummaryCountsOut:
+    return await service.summary(ctx)
+
+
 @router.post("/complaints/files/presign", response_model=EvidencePresignOut)
 async def presign_new_complaint_file(
     body: NewComplaintFileIn,
````

Diff for `backend/app/complaints/schemas.py`:

````diff
diff --git a/backend/app/complaints/schemas.py b/backend/app/complaints/schemas.py
index 90e3ab3..18bfed5 100644
--- a/backend/app/complaints/schemas.py
+++ b/backend/app/complaints/schemas.py
@@ -5,7 +5,7 @@ from uuid import UUID
 from pydantic import BaseModel, Field
 
 from app.cases.people import RoleLabel
-from app.cases.schemas import PersonOut
+from app.cases.schemas import CasePersonOut
 from app.evidence.schemas import FileOut
 
 ComplaintStatus = Literal["submitted", "acknowledged", "under_investigation", "escalated", "closed"]
@@ -126,7 +126,7 @@ class ComplaintUpdateOut(BaseModel):
     id: UUID
     kind: ComplaintUpdateKind
     visibility: Literal["shared", "internal"]
-    author: PersonOut
+    author: CasePersonOut
     from_status: ComplaintStatus | None
     to_status: ComplaintStatus | None
     response_due_on: date | None
@@ -167,3 +167,11 @@ class ComplaintCloseIn(BaseModel):
 class ComplaintFileIn(BaseModel):
     filename: str = Field(min_length=1, max_length=255)
     size_bytes: int = Field(ge=1)
+
+
+class ComplaintSummaryCountsOut(BaseModel):
+    """Counts over the complaints the caller can see (spec 7.2)."""
+
+    open: int
+    overdue: int
+    escalated: int
````

Diff for `backend/app/complaints/service.py`:

````diff
diff --git a/backend/app/complaints/service.py b/backend/app/complaints/service.py
index a548192..4f1ada7 100644
--- a/backend/app/complaints/service.py
+++ b/backend/app/complaints/service.py
@@ -19,7 +19,7 @@ from app.access.service import audit
 from app.auth.deps import Ctx
 from app.cases.counters import format_reference, next_reference
 from app.cases.people import is_active_holder, load_people, managing_label
-from app.cases.schemas import PersonOut
+from app.cases.schemas import CasePersonOut
 from app.complaints import repository as repo
 from app.complaints.models import (
     COMPLAINT_CATEGORIES,
@@ -38,6 +38,7 @@ from app.complaints.schemas import (
     ComplaintOut,
     ComplaintPatchIn,
     ComplaintStatusIn,
+    ComplaintSummaryCountsOut,
     ComplaintSummaryOut,
     ComplaintUpdateIn,
     ComplaintUpdateOut,
@@ -397,7 +398,7 @@ async def update_outs(
             id=u.id,
             kind=u.kind,
             visibility=u.visibility,
-            author=PersonOut(
+            author=CasePersonOut(
                 name=people.name(u.author_user_id),
                 role_label=people.label(u.author_user_id),
                 is_me=u.author_user_id == ctx.user_id,
@@ -654,3 +655,19 @@ async def update_out(
     ctx: Ctx, row: repo.ComplaintRow, update_row: repo.UpdateRow
 ) -> ComplaintUpdateOut:
     return (await update_outs(ctx, row, [update_row]))[0]
+
+
+async def summary(ctx: Ctx) -> ComplaintSummaryCountsOut:
+    """Open, overdue and escalated complaints over what the caller can see."""
+    stmt = select(
+        func.count().filter(Complaint.status != "closed"),
+        func.count().filter(
+            Complaint.status != "closed", Complaint.response_due_on < london_today()
+        ),
+        func.count().filter(Complaint.status == "escalated"),
+    )
+    ids = RESOLVER.visible_ids(ctx)
+    if ids is not None:
+        stmt = stmt.where(Complaint.id.in_(ids))
+    open_, overdue, escalated = (await ctx.db.execute(stmt)).one()
+    return ComplaintSummaryCountsOut(open=open_, overdue=overdue, escalated=escalated)
````

Diff for `backend/app/issues/router.py`:

````diff
diff --git a/backend/app/issues/router.py b/backend/app/issues/router.py
index 93b92f3..b25867a 100644
--- a/backend/app/issues/router.py
+++ b/backend/app/issues/router.py
@@ -19,6 +19,7 @@ from app.issues.schemas import (
     IssuePriority,
     IssueReopenIn,
     IssueStatus,
+    IssueSummaryOut,
     IssueUpdateIn,
     IssueUpdateOut,
     NewIssueFileIn,
@@ -77,6 +78,11 @@ async def list_issues(
     )
 
 
+@router.get("/issues/summary", response_model=IssueSummaryOut)
+async def issue_summary(ctx: Ctx = Depends(require("issues.view"))) -> IssueSummaryOut:
+    return await service.summary(ctx)
+
+
 @router.post("/issues/files/presign", response_model=EvidencePresignOut)
 async def presign_new_issue_file(
     body: NewIssueFileIn,
````

Diff for `backend/app/issues/schemas.py`:

````diff
diff --git a/backend/app/issues/schemas.py b/backend/app/issues/schemas.py
index 34c943b..db5a39c 100644
--- a/backend/app/issues/schemas.py
+++ b/backend/app/issues/schemas.py
@@ -4,7 +4,7 @@ from uuid import UUID
 
 from pydantic import BaseModel, Field
 
-from app.cases.schemas import PersonOut
+from app.cases.schemas import CasePersonOut
 from app.evidence.schemas import FileOut
 
 IssueStatus = Literal[
@@ -75,7 +75,7 @@ class IssueListItem(BaseModel):
 
 class IssueOut(IssueListItem):
     description: str
-    reported_by: PersonOut
+    reported_by: CasePersonOut
     # The files added with the report; later files belong to their timeline entries.
     files: list[FileOut]
     resolved_at: datetime | None
@@ -93,7 +93,7 @@ class IssueOut(IssueListItem):
 class IssueUpdateOut(BaseModel):
     id: UUID
     kind: IssueUpdateKind
-    author: PersonOut
+    author: CasePersonOut
     from_status: IssueStatus | None
     to_status: IssueStatus | None
     priority: IssuePriority | None
@@ -128,3 +128,11 @@ class IssuePatchIn(BaseModel):
 class IssueFileIn(BaseModel):
     filename: str = Field(min_length=1, max_length=255)
     size_bytes: int = Field(ge=1)
+
+
+class IssueSummaryOut(BaseModel):
+    """Open issues the caller can see (spec 7.1). `unassigned` is for the managing side only."""
+
+    open_by_status: dict[IssueStatus, int]
+    open_by_priority: dict[IssuePriority, int]
+    unassigned: int | None
````

Diff for `backend/app/issues/service.py`:

````diff
diff --git a/backend/app/issues/service.py b/backend/app/issues/service.py
index 9043bf7..b688d1f 100644
--- a/backend/app/issues/service.py
+++ b/backend/app/issues/service.py
@@ -11,14 +11,14 @@ addresses.
 from uuid import UUID
 
 from fastapi import Request
-from sqlalchemy import func
+from sqlalchemy import func, or_, select
 
 from app.access.resources import require_resource, visible_ids
 from app.access.service import audit
 from app.auth.deps import Ctx
 from app.cases.counters import format_reference, next_reference
-from app.cases.people import People, is_active_holder, load_people
-from app.cases.schemas import PersonOut
+from app.cases.people import People, active_holders, is_active_holder, load_people
+from app.cases.schemas import CasePersonOut
 from app.core.documents import DocumentStore
 from app.core.errors import Conflict, Forbidden, NotFound
 from app.core.pagination import Page, decode_id_cursor, encode_cursor
@@ -42,6 +42,7 @@ from app.issues.schemas import (
     IssueOut,
     IssuePatchIn,
     IssueReopenIn,
+    IssueSummaryOut,
     IssueUpdateIn,
     IssueUpdateOut,
     NewIssueFileIn,
@@ -331,7 +332,7 @@ async def build_out(ctx: Ctx, row: repo.IssueRow, files: Files | None = None) ->
     return IssueOut(
         **_item(row, handler, sum(len(v) for v in grouped.values())),
         description=row.description,
-        reported_by=PersonOut(
+        reported_by=CasePersonOut(
             name=people.name(row.reported_by),
             role_label=people.label(row.reported_by),
             is_me=row.reported_by == ctx.user_id,
@@ -362,7 +363,7 @@ async def update_outs(
         IssueUpdateOut(
             id=u.id,
             kind=u.kind,
-            author=PersonOut(
+            author=CasePersonOut(
                 name=people.name(u.author_user_id),
                 role_label=people.label(u.author_user_id),
                 is_me=u.author_user_id == ctx.user_id,
@@ -627,3 +628,40 @@ async def patch_issue(ctx: Ctx, issue_id: UUID, body: IssuePatchIn) -> UUID | No
 
 async def update_out(ctx: Ctx, row: repo.IssueRow, update_row: repo.UpdateRow) -> IssueUpdateOut:
     return (await update_outs(ctx, row, [update_row]))[0]
+
+
+async def summary(ctx: Ctx) -> IssueSummaryOut:
+    """Counts of open issues by status and priority over what the caller can see; for the
+    managing side also how many have no handler (or one who has left the team)."""
+    base = select(Issue.status, Issue.priority, Issue.handler_user_id).where(
+        Issue.status.in_(OPEN_STATUSES)
+    )
+    ids = visible_ids(ctx, KIND)
+    if ids is not None:
+        base = base.where(Issue.id.in_(ids))
+    sub = base.subquery()
+    by_status = dict.fromkeys(OPEN_STATUSES, 0)
+    for status, count in await ctx.db.execute(
+        select(sub.c.status, func.count()).group_by(sub.c.status)
+    ):
+        by_status[status] = count
+    by_priority = {"low": 0, "normal": 0, "high": 0, "urgent": 0}
+    for priority, count in await ctx.db.execute(
+        select(sub.c.priority, func.count()).group_by(sub.c.priority)
+    ):
+        by_priority[priority] = count
+    unassigned = None
+    if ctx.has("issues.manage"):
+        team = active_holders("issues.manage", ctx.agency_id)
+        unassigned = (
+            await ctx.db.execute(
+                select(func.count()).where(
+                    or_(sub.c.handler_user_id.is_(None), sub.c.handler_user_id.not_in(team))
+                )
+            )
+        ).scalar_one()
+    return IssueSummaryOut(
+        open_by_status=by_status,
+        open_by_priority=by_priority,
+        unassigned=unassigned,
+    )
````

Diff for `backend/app/people/erasure.py`:

````diff
diff --git a/backend/app/people/erasure.py b/backend/app/people/erasure.py
index 6c21bf9..90335b4 100644
--- a/backend/app/people/erasure.py
+++ b/backend/app/people/erasure.py
@@ -40,6 +40,7 @@ from app.agreements.retention import kept_until
 from app.applications.models import Application, ApplicationCheck, ApplicationPerson
 from app.auth.deps import Ctx
 from app.auth.idp import IdentityProvider
+from app.cases.retention import years_after
 from app.core.config import Settings
 from app.core.db import set_db_scope
 from app.core.errors import BadRequest, Conflict, NotFound
@@ -68,6 +69,7 @@ BLOCKER_TEXT = {
         "they own this workspace and it has properties (archive or hand over the properties "
         "first)"
     ),
+    "open_complaint": "they have an open complaint",
 }
 
 
@@ -159,17 +161,20 @@ async def erase_blockers(ctx: Ctx, user: repo.UserRecord) -> list[str]:
         blockers.append("staff_member")
     if await repo.owns_workspace_with_properties(ctx.db, ctx.agency_id, user_id=user.id):
         blockers.append("owns_workspace_properties")
+    if await repo.has_open_complaint(ctx.db, user.id):
+        blockers.append("open_complaint")
     return blockers
 
 
 async def erase_notice(db: AsyncSession, user_id: UUID, settings: Settings) -> str | None:
     """Why some of the person's data stays after erasure, in plain words (agreements spec
-    section 8, messages spec 10.2)."""
+    section 8, messages spec 10.2, issues and complaints spec 10.2)."""
     parts = [
         p
         for p in (
             await _agreement_notice(db, user_id, settings),
             await _message_notice(db, user_id, settings),
+            await _case_notice(db, user_id, settings),
         )
         if p
     ]
@@ -203,6 +208,38 @@ async def _message_notice(db: AsyncSession, user_id: UUID, settings: Settings) -
     return f"Messages they sent are kept until {_day(max(dates))}, then removed"
 
 
+def case_kept_until(kept: repo.KeptCase, settings: Settings) -> date | None:
+    """The last day an issue or complaint is kept (spec 8a 10.3), or None while it can still
+    change: an issue on a tenancy that has not ended or an unresolved property-level issue."""
+    if kept.kind == "complaint":
+        if kept.closed_at is None:
+            return None
+        return years_after(kept.closed_at.date(), settings.complaint_retention_years)
+    years = settings.issue_retention_years
+    if kept.tenancy_status is None:
+        if kept.status != "resolved":
+            return None
+        return years_after(kept.last_activity_at.date(), years)
+    if kept.tenancy_status != "ended" or kept.ended_on is None:
+        return None
+    return years_after(max(kept.ended_on, kept.last_activity_at.date()), years)
+
+
+async def _case_notice(db: AsyncSession, user_id: UUID, settings: Settings) -> str | None:
+    dates = []
+    for kept in await repo.kept_cases(db, user_id):
+        until = case_kept_until(kept, settings)
+        if until is None:
+            return (
+                "Issues and complaints they reported are kept until "
+                f"{settings.issue_retention_years} years after the tenancy ends, then removed"
+            )
+        dates.append(until)
+    if not dates:
+        return None
+    return f"Issues and complaints they reported are kept until {_day(max(dates))}, then removed"
+
+
 async def _agreement_notice(db: AsyncSession, user_id: UUID, settings: Settings) -> str | None:
     dates = []
     for k in await repo.kept_agreements(db, user_id):
````

Diff for `backend/app/people/repository.py`:

````diff
diff --git a/backend/app/people/repository.py b/backend/app/people/repository.py
index 009355b..88c7302 100644
--- a/backend/app/people/repository.py
+++ b/backend/app/people/repository.py
@@ -12,6 +12,8 @@ from sqlalchemy.ext.asyncio import AsyncSession
 from app.access.models import Agency, Membership, Permission, Role, User, role_permissions
 from app.agreements.models import CLOSED_STATUSES, Agreement, AgreementSigner
 from app.applications.models import OPEN_APPLICATION_STATUSES, Application, ApplicationPerson
+from app.complaints.models import Complaint
+from app.issues.models import Issue
 from app.messages.models import Conversation, Message
 from app.properties.address import property_address_expr
 from app.properties.models import Property, PropertyLandlord
@@ -148,6 +150,42 @@ async def has_open_agreement(db: AsyncSession, user_id: UUID) -> bool:
     return bool((await db.execute(stmt)).scalar_one())
 
 
+async def has_open_complaint(db: AsyncSession, user_id: UUID) -> bool:
+    """A complaint they made that has not reached an outcome (scoped agency, spec 8a 10.2)."""
+    stmt = select(
+        exists().where(Complaint.complainant_user_id == user_id, Complaint.status != "closed")
+    )
+    return bool((await db.execute(stmt)).scalar_one())
+
+
+@dataclass(frozen=True)
+class KeptCase:
+    """An issue they reported or a complaint they made, not yet purged (spec 8a 10.2)."""
+
+    kind: str
+    tenancy_status: str | None
+    ended_on: date | None
+    status: str
+    last_activity_at: datetime
+    closed_at: datetime | None
+
+
+async def kept_cases(db: AsyncSession, user_id: UUID) -> list[KeptCase]:
+    issues = await db.execute(
+        select(Tenancy.status, Tenancy.ended_on, Issue.status, Issue.last_activity_at)
+        .outerjoin(Tenancy, Tenancy.id == Issue.tenancy_id)
+        .where(Issue.reported_by == user_id, Issue.purged_at.is_(None))
+    )
+    complaints = await db.execute(
+        select(Complaint.status, Complaint.last_activity_at, Complaint.closed_at).where(
+            Complaint.complainant_user_id == user_id, Complaint.purged_at.is_(None)
+        )
+    )
+    return [KeptCase("issue", t, e, s, at, None) for t, e, s, at in issues] + [
+        KeptCase("complaint", None, None, s, at, closed) for s, at, closed in complaints
+    ]
+
+
 @dataclass(frozen=True)
 class KeptAgreement:
     status: str
````

Diff for `backend/app/people/schemas.py`:

````diff
diff --git a/backend/app/people/schemas.py b/backend/app/people/schemas.py
index 773a70f..2565c23 100644
--- a/backend/app/people/schemas.py
+++ b/backend/app/people/schemas.py
@@ -15,6 +15,7 @@ EraseBlocker = Literal[
     "staff_member",
     "already_erased",
     "owns_workspace_properties",
+    "open_complaint",
 ]
 
 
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

Expected: the full backend suite passes. The regenerated files are part of this commit, and the frontend and public-site type-checks still pass on them.

- [ ] **Step 6: Commit**

```bash
git add backend/app/cases/retention.py backend/app/cases/schemas.py backend/app/cli.py backend/app/complaints/router.py backend/app/complaints/schemas.py backend/app/complaints/service.py backend/app/issues/router.py backend/app/issues/schemas.py backend/app/issues/service.py backend/app/people/erasure.py backend/app/people/repository.py backend/app/people/schemas.py backend/tests/integration/test_cases_erasure_retention.py backend/tests/integration/test_marketplace_reports.py backend/tests/integration/test_purge_isolation.py backend/tests/integration/test_retention.py backend/tests/isolation/test_isolation_matrix.py frontend/openapi.json frontend/src/api/schema.d.ts public-site/src/api/schema.d.ts
git commit -m "feat(cases): erasure blocker and notice, retention family, summaries; regenerate the OpenAPI schema" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```

