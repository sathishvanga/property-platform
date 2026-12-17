# Inspections (Sub-project 8b-1) Part 02: Backend inspections, reports, follow-ups, notifications and retention

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Read `2026-12-17-inspections-00-overview.md` first: its Global Constraints, owner decisions, plan-writer notes and shared contracts apply to every task here.

**Spec:** `docs/superpowers/specs/2026-12-17-inspections-design.md` (binding).

### Task B-3: Plans, requests, scheduling, replies, lists, dashboard summary and timelines

Spec sections 6 and 7 (plans and scheduling). Plan endpoints with due dates (`max(starts_on, last completed routine or check-in + interval)`, recomputed after completion); create (schedule, record a past visit, landlord request), schedule and reschedule (snapshot entries), cancel, decline, did not go ahead (from the planned date), tenant reply (active tenancy, visit today or later, note required for another time; repeat replies allowed), the tenant comments switch; the list with filters and buckets (`upcoming`, `overdue`, `awaiting_report`, `requests`, `awaiting_acknowledgement`), the overdue properties list, the last message for the prefill, the dashboard summary per role, detail and timeline per audience (tenants never see `requested` inspections, request notes, decline or missed reasons, `landlords` entries or staff names). Lock order: property (share), tenancy, inspection (for update). Rate limits count only successes. Every action is audited without text. The isolation matrix gains the inspection world and every new route.

**Files:**

- Modify: `backend/app/cases/limits.py`
- Modify: `backend/app/inspections/models.py`
- Create: `backend/app/inspections/plans.py`
- Create: `backend/app/inspections/repository.py`
- Modify: `backend/app/inspections/resolver.py`
- Create: `backend/app/inspections/router.py`
- Create: `backend/app/inspections/schemas.py`
- Create: `backend/app/inspections/service.py`
- Modify: `backend/app/main.py`
- Create: `backend/tests/integration/test_inspections_api.py`
- Modify: `backend/tests/isolation/test_isolation_matrix.py`

**Interfaces:**

- `app.inspections.plans`: `add_months`, `last_completed_on`, `next_due`, `save_plan`, `recompute_due`, `overdue_plan(today)`, `upcoming_until(today)`.
- `app.inspections.repository`: `InspectionRow`, `UpdateRow`, `latest_version(shared_only)`, `last_proposed()`, `inspection_query(user_id, tenant_view)`, `get_inspection`, `list_inspections`, `insert_inspection`, `set_inspection`, `insert_update`, `list_updates`, `get_update`, `lock_property`, `lock_tenancy`, `lock_inspection`, `open_move`, `last_notice_message`.
- `app.inspections.service`: `get_plan`, `set_plan`, `due_properties`, `last_message`, `level_of`, `visible_row`, `list_inspections`, `summary`, `build_out`, `get_inspection`, `list_updates`, `update_out`, `create_inspection -> (id, past)`, `schedule -> (kind, notify)`, `cancel`, `decline`, `missed`, `respond -> update_id`, `patch`, `status_conflict(status)`.
- `app.inspections.schemas`: `PlanIn`, `PlanOut`, `InspectionIn`, `ScheduleIn`, `ReasonIn`, `ResponseIn`, `InspectionPatchIn`, `RequestOut`, `InspectionListItem`, `InspectionOut`, `InspectionUpdateOut`, `DuePropertyOut`, `InspectionSummaryOut`, `LastMessageOut`.
- `app.cases.limits.Kind` gains `inspection` and `inspection-update` (same settings as cases, own counters).

- [ ] **Step 1: Write the tests**

New file `backend/tests/integration/test_inspections_api.py`:

````python
from datetime import date, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from app.viewings.rules import london_today
from tests.factories import (
    add_tenancy_tenant,
    audit_rows,
    create_inspection,
    create_inspection_plan,
    create_inspection_report,
    create_inspection_update,
    create_landlord_link,
    create_membership,
    create_property,
    create_tenancy,
    create_user,
)
from tests.fakes import FakeIdentityProvider
from tests.integration.test_conversations_api import _exec, _h, _world
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
TODAY = london_today()


def visit(prop: UUID, **extra: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "property_id": str(prop),
        "purpose": "routine",
        "planned_on": (TODAY + timedelta(days=7)).isoformat(),
        "time_from": "10:00",
        "time_to": "12:00",
        "notice_message": "  Please leave the hall clear.  ",
    }
    return body | extra


async def _inspection(client: AsyncClient, w: dict[str, Any], **extra: Any) -> dict[str, Any]:
    r = await client.post(
        "/api/v1/inspections",
        headers=w["staff"],
        json=visit(w["property"], tenancy_id=str(w["tenancy"]), **extra),
    )
    assert r.status_code == 201, r.text
    out: dict[str, Any] = r.json()
    return out


async def _timeline(client: AsyncClient, inspection: str, headers: dict[str, str]) -> list[Any]:
    r = await client.get(f"/api/v1/inspections/{inspection}/updates?limit=100", headers=headers)
    assert r.status_code == 200, r.text
    items: list[Any] = r.json()["items"]
    return items


async def test_the_managing_side_proposes_a_visit_and_each_audience_sees_its_own_view(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    out = await _inspection(client, w)
    assert out["reference"].startswith("INS-") and out["status"] == "scheduled"
    assert out["notice_message"] == "Please leave the hall clear."
    assert (out["time_from"], out["time_to"]) == ("10:00:00", "12:00:00")
    assert out["level"] == "manage" and out["has_draft"] is False
    assert out["tenant_comments_enabled"] is False  # off by default for routine visits (D14)
    assert out["tenant_response"] == "none" and out["bucket_flags"] == ["upcoming"]
    assert (out["can_schedule"], out["can_cancel"], out["can_decline"]) == (True, True, False)
    assert out["can_mark_missed"] is False  # not before the planned date
    assert out["can_edit_report"] is True and out["can_share"] is False
    inspection = out["id"]

    tenant = (await client.get(f"/api/v1/inspections/{inspection}", headers=w["tenant_h"])).json()
    assert tenant["level"] == "tenant" and tenant["scheduled_by_label"] == "Agent"
    assert tenant["notice_message"] == "Please leave the hall clear."
    assert tenant["request"] is None and tenant["has_draft"] is None
    assert tenant["can_reply"] is True and tenant["can_schedule"] is False
    assert tenant["can_comment"] is False  # comments are off and nothing is shared yet
    landlord = await client.get(f"/api/v1/inspections/{inspection}", headers=w["landlord_h"])
    assert landlord.json()["level"] == "landlord"
    assert landlord.json()["scheduled_by_label"] not in ("Agent", "", None)  # staff name (D24)
    assert landlord.json()["can_comment"] is True and landlord.json()["can_reply"] is False
    other = await client.get(f"/api/v1/inspections/{inspection}", headers=w["other_tenant_h"])
    assert other.status_code == 404 and other.json()["detail"] == "inspection not found"

    entries = await _timeline(client, inspection, w["tenant_h"])
    assert [(e["kind"], e["visibility"], e["author"]["name"]) for e in entries] == [
        ("scheduled", None, "Agent")
    ]
    assert entries[0]["planned_on"] == visit(w["property"])["planned_on"]
    staff_entries = await _timeline(client, inspection, w["staff"])
    assert staff_entries[0]["visibility"] == "everyone" and staff_entries[0]["author"]["is_me"]
    audits = await audit_rows(migrator_engine, w["agency"], "inspection.schedule")
    assert [a["metadata"] for a in audits] == [
        {
            "property_id": str(w["property"]),
            "tenancy_id": str(w["tenancy"]),
            "purpose": "routine",
            "planned_on": visit(w["property"])["planned_on"],
            "past_visit": False,
        }
    ]
    assert "hall" not in str(audits)


async def test_a_past_visit_is_recorded_without_a_notice(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    yesterday = (TODAY - timedelta(days=1)).isoformat()
    out = await _inspection(client, w, planned_on=yesterday)
    assert out["notice_message"] == "" and out["bucket_flags"] == ["overdue"]
    assert out["can_mark_missed"] is True
    tenant = (await client.get(f"/api/v1/inspections/{out['id']}", headers=w["tenant_h"])).json()
    assert tenant["can_reply"] is False  # the date has passed
    audits = await audit_rows(migrator_engine, w["agency"], "inspection.schedule")
    assert audits[0]["metadata"]["past_visit"] is True


async def test_purpose_tenancy_and_form_rules(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    agency, prop = w["agency"], w["property"]

    async def post(**extra: Any) -> tuple[int, str]:
        r = await client.post("/api/v1/inspections", headers=w["staff"], json=visit(prop, **extra))
        body = r.json()
        detail = body["errors"][0]["msg"] if r.status_code == 422 else body.get("detail", "")
        return r.status_code, detail

    assert await post(purpose="survey") == (422, "Choose a purpose")
    assert await post(purpose="other") == (
        422,
        "Say what this inspection is for in up to 80 characters",
    )
    assert (await post(purpose="other", purpose_label="x" * 81))[0] == 422
    assert await post(planned_on=None) == (422, "Choose a date")
    window = (422, "Enter both times, with the end after the start")
    assert await post(time_to=None) == window
    assert await post(time_from="12:00", time_to="11:00") == window
    assert await post(notice_message="x" * 2001) == (422, "Enter up to 2,000 characters")
    assert await post(purpose="check_in") == (422, "Choose an active tenancy for this inspection")
    draft = await create_tenancy(migrator_engine, agency, prop)
    ended = await create_tenancy(migrator_engine, agency, prop, status="ended")
    for tenancy in (draft, ended):
        for purpose in ("check_in", "routine"):
            assert await post(purpose=purpose, tenancy_id=str(tenancy)) == (
                409,
                "Choose an active tenancy for this inspection",
            )
    assert await post(tenancy_id=str(w["other_tenancy"])) == (404, "tenancy not found")
    r = await client.post(
        "/api/v1/inspections",
        headers=w["staff"],
        json=visit(prop, purpose="check_in", tenancy_id=str(w["tenancy"])),
    )
    assert r.status_code == 201 and r.json()["tenant_comments_enabled"] is True
    assert await post(purpose="check_in", tenancy_id=str(w["tenancy"])) == (
        409,
        "This tenancy already has an open check-in inspection",
    )
    status, _ = await post(purpose="check_out", tenancy_id=str(w["tenancy"]))
    assert status == 201
    other = await post(purpose="other", purpose_label=" Gas safety access ")
    assert other[0] == 201
    vacant = await post()  # routine without a tenancy (vacant property)
    assert vacant[0] == 201
    await _exec(
        migrator_engine, agency, "UPDATE properties SET archived_at = now() WHERE id = :p", p=prop
    )
    assert await post() == (409, "This property is archived")
    unknown = await post(property_id=str(uuid4()))
    assert unknown == (404, "property not found")


async def test_a_landlord_requests_and_the_tenants_never_see_the_request(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    preferred = (TODAY + timedelta(days=20)).isoformat()
    r = await client.post(
        "/api/v1/inspections",
        headers=w["landlord_h"],
        json={
            "property_id": str(w["property"]),
            "tenancy_id": str(w["tenancy"]),
            "purpose": "routine",
            "preferred_on": preferred,
            "request_note": "  The tenant mentioned damp.  ",
            "planned_on": TODAY.isoformat(),  # ignored for a request
            "notice_message": "ignored",
        },
    )
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["status"] == "requested" and out["planned_on"] is None
    assert out["notice_message"] == "" and out["tenant_response"] is None
    assert out["request"]["note"] == "The tenant mentioned damp."
    assert out["request"]["requested_by_me"] is True and out["request"]["preferred_on"] == preferred
    assert out["bucket_flags"] == ["requests"]
    request = out["id"]
    assert (
        await client.get(f"/api/v1/inspections/{request}", headers=w["tenant_h"])
    ).status_code == 404
    listed = (await client.get("/api/v1/inspections", headers=w["tenant_h"])).json()["items"]
    assert listed == []
    staff = (await client.get(f"/api/v1/inspections/{request}", headers=w["staff"])).json()
    assert staff["request"]["requested_by_name"] == "Lorna Landlord"
    assert staff["can_schedule"] and staff["can_decline"] and not staff["can_cancel"]
    audits = await audit_rows(migrator_engine, w["agency"], "inspection.request")
    assert audits[0]["metadata"] == {
        "property_id": str(w["property"]),
        "tenancy_id": str(w["tenancy"]),
        "purpose": "routine",
        "planned_on": None,
        "past_visit": False,
    }
    assert "damp" not in str(audits)

    # A landlord of another property cannot see it there; a tenant may not request at all.
    stranger = await create_user(migrator_engine, sub=f"sub-{uuid4()}", full_name="Sid Stranger")
    await create_membership(migrator_engine, w["agency"], stranger, "landlord")
    own = await create_property(migrator_engine, w["agency"])
    await create_landlord_link(migrator_engine, w["agency"], own, stranger)
    stranger_h = await _h(issuer, idp, migrator_engine, "landlord", w["agency"], stranger)
    body = {"property_id": str(w["property"]), "purpose": "routine"}
    r = await client.post("/api/v1/inspections", headers=stranger_h, json=body)
    assert r.status_code == 404
    assert (
        await client.get(f"/api/v1/inspections/{request}", headers=stranger_h)
    ).status_code == 404
    r = await client.post("/api/v1/inspections", headers=w["tenant_h"], json=body)
    assert r.status_code == 403
    r = await client.post(
        "/api/v1/inspections",
        headers=w["landlord_h"],
        json=body | {"request_note": "x" * 1001},
    )
    assert r.status_code == 422 and r.json()["errors"][0]["msg"] == "Enter up to 1,000 characters"

    # The managing side schedules it: now the tenants see the visit, never the request.
    r = await client.post(
        f"/api/v1/inspections/{request}/schedule",
        headers=w["staff"],
        json={"planned_on": preferred, "notice_message": "Ten o'clock"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "scheduled" and r.json()["tenant_response"] == "none"
    tenant = (await client.get(f"/api/v1/inspections/{request}", headers=w["tenant_h"])).json()
    assert tenant["request"] is None and tenant["notice_message"] == "Ten o'clock"
    assert [e["kind"] for e in await _timeline(client, request, w["tenant_h"])] == ["scheduled"]
    assert [e["kind"] for e in await _timeline(client, request, w["landlord_h"])] == [
        "requested",
        "scheduled",
    ]

    # A declined request is never shown to the tenants, and its reason only to landlords.
    r = await client.post(
        "/api/v1/inspections",
        headers=w["landlord_h"],
        json={
            "property_id": str(w["property"]),
            "tenancy_id": str(w["tenancy"]),
            "purpose": "routine",
        },
    )
    second = r.json()["id"]
    r = await client.post(f"/api/v1/inspections/{second}/decline", headers=w["staff"], json={})
    assert r.status_code == 422 and r.json()["errors"][0]["msg"] == "Give a reason"
    r = await client.post(
        f"/api/v1/inspections/{second}/decline",
        headers=w["staff"],
        json={"reason": "Inspected last month"},
    )
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    assert r.json()["closed_reason"] == "Inspected last month"
    assert (
        await client.get(f"/api/v1/inspections/{second}", headers=w["tenant_h"])
    ).status_code == 404
    entries = await _timeline(client, second, w["landlord_h"])
    assert [(e["kind"], e["visibility"], e["body"]) for e in entries] == [
        ("requested", "landlords", ""),
        ("declined", "landlords", "Inspected last month"),
    ]
    audits = await audit_rows(migrator_engine, w["agency"], "inspection.decline")
    assert audits[0]["metadata"] == {"from_status": "requested"}


async def test_status_changes_follow_the_status_model(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    agency, prop = w["agency"], w["property"]
    out = await _inspection(client, w)
    inspection = out["id"]
    url = f"/api/v1/inspections/{inspection}"
    later = (TODAY + timedelta(days=9)).isoformat()
    r = await client.post(
        f"{url}/schedule",
        headers=w["staff"],
        json={"planned_on": later, "time_from": "14:00", "time_to": "15:00"},
    )
    assert r.status_code == 200 and r.json()["planned_on"] == later
    entries = await _timeline(client, inspection, w["tenant_h"])
    assert [(e["kind"], e["planned_on"], e["time_from"]) for e in entries] == [
        ("scheduled", visit(prop)["planned_on"], "10:00:00"),
        ("rescheduled", later, "14:00:00"),
    ]
    assert (await audit_rows(migrator_engine, agency, "inspection.reschedule"))[0]["metadata"][
        "planned_on"
    ] == later
    r = await client.post(f"{url}/decline", headers=w["staff"], json={"reason": "No"})
    assert r.status_code == 409
    assert r.json()["detail"] == "This inspection is scheduled, so this cannot be done"
    r = await client.post(f"{url}/missed", headers=w["staff"], json={"reason": "No access"})
    assert r.status_code == 409 and r.json()["detail"] == "The visit date has not been reached yet"
    r = await client.post(f"{url}/cancel", headers=w["staff"], json={"reason": "x" * 1001})
    assert r.status_code == 422 and r.json()["errors"][0]["msg"] == "Enter up to 1,000 characters"
    r = await client.post(
        f"{url}/cancel", headers=w["staff"], json={"reason": " Boiler replacement that day "}
    )
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    tenant = (await client.get(url, headers=w["tenant_h"])).json()
    assert tenant["closed_reason"] == "Boiler replacement that day"  # tenants see this one
    assert tenant["can_reply"] is False
    for action, body in (
        ("schedule", {"planned_on": later}),
        ("cancel", {}),
        ("missed", {"reason": "x"}),
    ):
        r = await client.post(f"{url}/{action}", headers=w["staff"], json=body)
        assert r.status_code == 409, action
        assert r.json()["detail"] == "This inspection is cancelled, so this cannot be done"
    r = await client.patch(url, headers=w["staff"], json={"tenant_comments_enabled": True})
    assert r.status_code == 409

    # Did not go ahead: from the planned date, with a reason the tenants never see.
    today = await create_inspection(
        migrator_engine, agency, prop, w["staff_user"], tenancy_id=w["tenancy"], planned_on=TODAY
    )
    r = await client.post(f"/api/v1/inspections/{today}/missed", headers=w["staff"], json={})
    assert r.status_code == 422 and r.json()["errors"][0]["msg"] == "Give a reason"
    r = await client.post(
        f"/api/v1/inspections/{today}/missed",
        headers=w["staff"],
        json={"reason": "Nobody answered the door"},
    )
    assert r.status_code == 200 and r.json()["status"] == "missed"
    tenant = (await client.get(f"/api/v1/inspections/{today}", headers=w["tenant_h"])).json()
    assert tenant["status"] == "missed" and tenant["closed_reason"] == ""
    assert [e["kind"] for e in await _timeline(client, str(today), w["tenant_h"])] == ["scheduled"]
    landlord = await client.get(f"/api/v1/inspections/{today}", headers=w["landlord_h"])
    assert landlord.json()["closed_reason"] == "Nobody answered the door"
    assert (await audit_rows(migrator_engine, agency, "inspection.missed"))[0]["metadata"] == {
        "from_status": "scheduled"
    }

    # Completed inspections keep their status; purged ones are frozen.
    done = await create_inspection(
        migrator_engine, agency, prop, w["staff_user"], tenancy_id=w["tenancy"], status="completed"
    )
    r = await client.post(
        f"/api/v1/inspections/{done}/schedule", headers=w["staff"], json={"planned_on": later}
    )
    assert r.json()["detail"] == "This inspection is completed, so this cannot be done"
    await _exec(
        migrator_engine,
        agency,
        "UPDATE inspections SET purged_at = now() WHERE id = :i",
        i=done,
    )
    out = (await client.get(f"/api/v1/inspections/{done}", headers=w["staff"])).json()
    assert out["purged"] is True and out["can_edit_report"] is False and out["bucket_flags"] == []
    r = await client.patch(
        f"/api/v1/inspections/{done}", headers=w["staff"], json={"tenant_comments_enabled": True}
    )
    assert r.status_code == 409
    assert r.json()["detail"] == "This inspection was removed under the retention policy"


async def test_only_the_managing_side_arranges_visits(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    inspection = (await _inspection(client, w))["id"]
    for headers in (w["landlord_h"], w["tenant_h"]):
        for method, path, body in (
            ("POST", "schedule", {"planned_on": TODAY.isoformat()}),
            ("POST", "cancel", {}),
            ("POST", "decline", {"reason": "x"}),
            ("POST", "missed", {"reason": "x"}),
            ("PATCH", "", {"tenant_comments_enabled": True}),
        ):
            url = f"/api/v1/inspections/{inspection}" + (f"/{path}" if path else "")
            r = await client.request(method, url, headers=headers, json=body)
            assert r.status_code == 403, (method, path)
    for headers in (w["landlord_h"], w["tenant_h"]):
        r = await client.put(
            f"/api/v1/properties/{w['property']}/inspection-plan",
            headers=headers,
            json={"interval_months": 3, "starts_on": TODAY.isoformat()},
        )
        assert r.status_code == 403


async def test_tenants_reply_to_a_proposed_visit(
    app: FastAPI,
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    agency = w["agency"]
    inspection = (await _inspection(client, w))["id"]
    url = f"/api/v1/inspections/{inspection}/response"
    r = await client.post(url, headers=w["tenant_h"], json={"response": "another_time"})
    assert r.status_code == 422
    assert r.json()["errors"][0]["msg"] == "Say which times would suit you better"
    r = await client.post(url, headers=w["tenant_h"], json={"response": "maybe"})
    assert r.status_code == 422
    r = await client.post(url, headers=w["tenant_h"], json={"response": "suits", "note": "dropped"})
    assert r.status_code == 201, r.text
    assert (r.json()["kind"], r.json()["response"], r.json()["body"]) == ("response", "suits", "")
    assert r.json()["author"] == {"name": "Tom Tenant", "role_label": "Tenant", "is_me": True}
    r = await client.post(
        url,
        headers=w["tenant_h"],
        json={"response": "another_time", "note": " After 3pm please "},
    )
    assert r.status_code == 201 and r.json()["body"] == "After 3pm please"
    staff = (await client.get(f"/api/v1/inspections/{inspection}", headers=w["staff"])).json()
    assert staff["tenant_response"] == "another_time"  # the latest reply counts
    assert staff["tenant_response_note"] == "After 3pm please"
    listed = (await client.get("/api/v1/inspections", headers=w["landlord_h"])).json()["items"]
    assert listed[0]["tenant_response"] == "another_time"
    assert [
        a["metadata"] for a in await audit_rows(migrator_engine, agency, "inspection.reply")
    ] == [
        {"response": "suits"},
        {"response": "another_time"},
    ]
    # Rescheduling asks again.
    r = await client.post(
        f"/api/v1/inspections/{inspection}/schedule",
        headers=w["staff"],
        json={"planned_on": (TODAY + timedelta(days=3)).isoformat()},
    )
    assert r.json()["tenant_response"] == "none"

    # Landlords may not reply; other tenants do not see the visit at all.
    r = await client.post(url, headers=w["landlord_h"], json={"response": "suits"})
    assert r.status_code == 403 and r.json()["detail"] == "You cannot respond to this inspection"
    denied = [
        a
        for a in await audit_rows(migrator_engine, agency, "inspection.reply")
        if a["outcome"] == "denied"
    ]
    assert len(denied) == 1
    r = await client.post(url, headers=w["other_tenant_h"], json={"response": "suits"})
    assert r.status_code == 404

    # A visit in the past, an ended tenancy and a closed visit refuse replies.
    past = await create_inspection(
        migrator_engine,
        agency,
        w["property"],
        w["staff_user"],
        tenancy_id=w["tenancy"],
        planned_on=TODAY - timedelta(days=1),
    )
    r = await client.post(
        f"/api/v1/inspections/{past}/response", headers=w["tenant_h"], json={"response": "suits"}
    )
    assert r.status_code == 409 and r.json()["detail"] == "This visit date has passed"

    # Rate limit: only successful replies count.
    await app.state.redis.flushdb()
    monkeypatch.setattr(app.state.settings, "case_update_rate_per_hour", 1)
    r = await client.post(url, headers=w["tenant_h"], json={"response": "another_time"})
    assert r.status_code == 422
    r = await client.post(url, headers=w["tenant_h"], json={"response": "suits"})
    assert r.status_code == 201
    r = await client.post(url, headers=w["tenant_h"], json={"response": "suits"})
    assert r.status_code == 429 and r.headers["Retry-After"] == "3600"
    await app.state.redis.flushdb()

    await _exec(
        migrator_engine,
        agency,
        "UPDATE tenancies SET status = 'ended', ended_on = start_date, end_reason = 'other' "
        "WHERE id = :t",
        t=w["tenancy"],
    )
    r = await client.post(url, headers=w["tenant_h"], json={"response": "suits"})
    assert r.status_code == 409
    assert r.json()["detail"] == "This tenancy is not active, so you cannot add to it"


async def test_the_tenant_comments_switch_writes_one_entry_per_change(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    inspection = (await _inspection(client, w))["id"]
    url = f"/api/v1/inspections/{inspection}"
    for value in (True, True, False):
        r = await client.patch(url, headers=w["staff"], json={"tenant_comments_enabled": value})
        assert r.status_code == 200 and r.json()["tenant_comments_enabled"] is value
    entries = await _timeline(client, inspection, w["tenant_h"])
    assert [(e["kind"], e["comments_enabled"]) for e in entries] == [
        ("scheduled", None),
        ("comments_setting", True),
        ("comments_setting", False),
    ]
    audits = await audit_rows(migrator_engine, w["agency"], "inspection.comments_setting")
    assert [a["metadata"] for a in audits] == [{"enabled": True}, {"enabled": False}]


async def test_tenants_timelines_hide_landlord_entries_before_pagination(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    agency = w["agency"]
    inspection = await create_inspection(
        migrator_engine, agency, w["property"], w["staff_user"], tenancy_id=w["tenancy"]
    )
    for i in range(3):
        await create_inspection_update(
            migrator_engine, agency, inspection, w["landlord"], visibility="landlords", body=f"L{i}"
        )
        await create_inspection_update(
            migrator_engine, agency, inspection, w["staff_user"], body=f"E{i}"
        )
    seen, cursor = [], None
    while True:
        url = f"/api/v1/inspections/{inspection}/updates?limit=1"
        r = await client.get(url + (f"&cursor={cursor}" if cursor else ""), headers=w["tenant_h"])
        page = r.json()
        assert len(page["items"]) == 1
        seen.append((page["items"][0]["kind"], page["items"][0]["body"]))
        assert page["items"][0]["author"]["name"] in ("Agent", "Tom Tenant")
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert seen == [("scheduled", ""), ("comment", "E0"), ("comment", "E1"), ("comment", "E2")]
    landlord = await _timeline(client, str(inspection), w["landlord_h"])
    assert len(landlord) == 7 and {e["visibility"] for e in landlord} == {"everyone", "landlords"}


async def test_plans_produce_due_dates_only(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    agency, prop = w["agency"], w["property"]
    url = f"/api/v1/properties/{prop}/inspection-plan"
    out = (await client.get(url, headers=w["staff"])).json()
    assert out == {
        "property_id": str(prop),
        "interval_months": None,
        "starts_on": None,
        "next_due_on": None,
        "overdue": False,
    }

    async def put(body: dict[str, Any]) -> Any:
        return await client.put(url, headers=w["staff"], json=body)

    r = await put({"interval_months": 5, "starts_on": TODAY.isoformat()})
    assert r.status_code == 422 and r.json()["errors"][0]["msg"] == "Choose how often to inspect"
    r = await put({"interval_months": 3})
    assert r.status_code == 422
    assert r.json()["errors"][0]["msg"] == "Choose when the first inspection is due"
    start = TODAY - timedelta(days=10)
    r = await put({"interval_months": 3, "starts_on": start.isoformat()})
    assert r.status_code == 200
    assert r.json()["next_due_on"] == start.isoformat() and r.json()["overdue"] is True
    assert (await audit_rows(migrator_engine, agency, "inspection.plan"))[0]["metadata"] == {
        "interval_months": 3,
        "starts_on": start.isoformat(),
    }
    landlord = await client.get(url, headers=w["landlord_h"])
    assert landlord.status_code == 200 and landlord.json()["interval_months"] == 3
    assert (await client.get(url, headers=w["tenant_h"])).status_code == 404
    due = (await client.get("/api/v1/inspections/due-properties", headers=w["staff"])).json()
    assert [(i["property_id"], i["next_due_on"]) for i in due["items"]] == [
        (str(prop), start.isoformat())
    ]
    landlord_due = await client.get("/api/v1/inspections/due-properties", headers=w["landlord_h"])
    assert [i["property_id"] for i in landlord_due.json()["items"]] == [str(prop)]
    assert (
        await client.get("/api/v1/inspections/due-properties", headers=w["tenant_h"])
    ).status_code == 403
    summary = (await client.get("/api/v1/inspections/summary", headers=w["staff"])).json()
    assert summary["overdue"] == 1

    # A visit scheduled on or after the due date takes the property off the overdue list.
    await _inspection(client, w, planned_on=TODAY.isoformat())
    assert (await client.get(url, headers=w["staff"])).json()["overdue"] is False
    due = (await client.get("/api/v1/inspections/due-properties", headers=w["staff"])).json()
    assert due["items"] == []

    # A completed routine inspection restarts the interval; a check-out does not.
    other = w["other_property"]
    other_url = f"/api/v1/properties/{other}/inspection-plan"
    carried_out = date(2026, 9, 30)
    move_out = await create_inspection(
        migrator_engine,
        agency,
        other,
        w["staff_user"],
        tenancy_id=w["other_tenancy"],
        purpose="check_out",
        status="completed",
    )
    await create_inspection_report(
        migrator_engine, agency, move_out, w["staff_user"], conducted_on=date(2026, 11, 30)
    )
    routine = await create_inspection(
        migrator_engine, agency, other, w["staff_user"], status="completed"
    )
    await create_inspection_report(
        migrator_engine, agency, routine, w["staff_user"], conducted_on=carried_out
    )
    r = await client.put(
        other_url, headers=w["staff"], json={"interval_months": 1, "starts_on": "2026-01-01"}
    )
    assert r.json()["next_due_on"] == "2026-10-30"  # 30 September plus one month
    r = await client.put(
        other_url, headers=w["staff"], json={"interval_months": 12, "starts_on": "2027-12-01"}
    )
    assert r.json()["next_due_on"] == "2027-12-01"  # never before the start date
    r = await client.put(other_url, headers=w["staff"], json={"interval_months": None})
    assert r.json() == {
        "property_id": str(other),
        "interval_months": None,
        "starts_on": None,
        "next_due_on": None,
        "overdue": False,
    }
    await _exec(
        migrator_engine, agency, "UPDATE properties SET archived_at = now() WHERE id = :p", p=other
    )
    r = await client.put(
        other_url, headers=w["staff"], json={"interval_months": 3, "starts_on": "2027-01-01"}
    )
    assert r.status_code == 409 and r.json()["detail"] == "This property is archived"


async def test_buckets_and_dashboard_counts_per_audience(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    agency, prop, staff = w["agency"], w["property"], w["staff_user"]

    async def make(**kw: Any) -> UUID:
        return await create_inspection(
            migrator_engine, agency, prop, staff, tenancy_id=w["tenancy"], **kw
        )

    upcoming = await make(planned_on=TODAY + timedelta(days=14))
    later = await make(planned_on=TODAY + timedelta(days=15))
    overdue = await make(planned_on=TODAY - timedelta(days=2))
    awaiting = await make(planned_on=TODAY - timedelta(days=3))
    await _exec(
        migrator_engine,
        agency,
        "INSERT INTO inspection_drafts (agency_id, inspection_id, updated_by) "
        "VALUES (:a, :i, :u)",
        a=agency,
        i=awaiting,
        u=staff,
    )
    requested = await make(status="requested", requested_by=w["landlord"])
    reported = await make(status="completed")
    await create_inspection_report(migrator_engine, agency, reported, staff, shared=True)
    unshared = await make(status="completed")
    await create_inspection_report(migrator_engine, agency, unshared, staff)

    async def bucket(name: str, headers: dict[str, str]) -> set[str]:
        r = await client.get(f"/api/v1/inspections?bucket={name}&limit=100", headers=headers)
        assert r.status_code == 200, r.text
        return {i["id"] for i in r.json()["items"]}

    assert await bucket("upcoming", w["staff"]) == {str(upcoming)}
    assert await bucket("overdue", w["staff"]) == {str(overdue)}
    assert await bucket("awaiting_report", w["staff"]) == {str(awaiting)}
    assert await bucket("requests", w["staff"]) == {str(requested)}
    assert await bucket("awaiting_acknowledgement", w["staff"]) == set()
    assert await bucket("awaiting_acknowledgement", w["landlord_h"]) == {
        str(reported),
        str(unshared),
    }
    assert await bucket("awaiting_acknowledgement", w["tenant_h"]) == {str(reported)}
    assert await bucket("requests", w["tenant_h"]) == set()
    staff_summary = (await client.get("/api/v1/inspections/summary", headers=w["staff"])).json()
    assert staff_summary == {
        "upcoming": 1,
        "overdue": 1,
        "awaiting_report": 1,
        "requests": 1,
        "awaiting_acknowledgement": None,
        "replies_outstanding": None,
    }
    landlord = (await client.get("/api/v1/inspections/summary", headers=w["landlord_h"])).json()
    assert landlord == {
        "upcoming": 1,
        "overdue": 1,
        "awaiting_report": None,
        "requests": 1,
        "awaiting_acknowledgement": 2,
        "replies_outstanding": None,
    }
    tenant = (await client.get("/api/v1/inspections/summary", headers=w["tenant_h"])).json()
    assert tenant == {
        "upcoming": 1,
        "overdue": None,
        "awaiting_report": None,
        "requests": None,
        "awaiting_acknowledgement": 1,
        "replies_outstanding": 2,  # the visit in 14 days and the one in 15
    }
    await create_inspection_update(
        migrator_engine, agency, later, w["tenant"], kind="response", response="suits", body=""
    )
    tenant = (await client.get("/api/v1/inspections/summary", headers=w["tenant_h"])).json()
    assert tenant["replies_outstanding"] == 1
    # The tenant's list counts shared versions only.
    rows = (await client.get("/api/v1/inspections?limit=100", headers=w["tenant_h"])).json()
    versions = {i["id"]: i["latest_version"] for i in rows["items"]}
    assert versions[str(reported)] == 1 and versions[str(unshared)] is None
    flags = {i["id"]: i["bucket_flags"] for i in rows["items"]}
    assert flags[str(reported)] == ["awaiting_acknowledgement"] and flags[str(unshared)] == []
    # Filters.
    r = await client.get(
        f"/api/v1/inspections?status=completed&property_id={prop}", headers=w["staff"]
    )
    assert {i["id"] for i in r.json()["items"]} == {str(reported), str(unshared)}
    r = await client.get("/api/v1/inspections?purpose=check_in", headers=w["staff"])
    assert r.json()["items"] == []


async def test_access_follows_current_relationships(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    agency = w["agency"]
    inspection = (await _inspection(client, w))["id"]
    co_tenant = await create_user(migrator_engine, sub=f"sub-{uuid4()}", full_name="Cara Co")
    await create_membership(migrator_engine, agency, co_tenant, "tenant")
    await add_tenancy_tenant(migrator_engine, agency, w["tenancy"], user_id=co_tenant)
    co_h = await _h(issuer, idp, migrator_engine, "tenant", agency, co_tenant)
    url = f"/api/v1/inspections/{inspection}"
    assert (await client.get(url, headers=co_h)).status_code == 200
    await _exec(
        migrator_engine,
        agency,
        "DELETE FROM tenancy_tenants WHERE tenancy_id = :t AND user_id = :u",
        t=w["tenancy"],
        u=co_tenant,
    )
    for path in ("", "/updates"):
        assert (await client.get(url + path, headers=co_h)).status_code == 404
    await _exec(
        migrator_engine,
        agency,
        "DELETE FROM property_landlords WHERE property_id = :p AND user_id = :u",
        p=w["property"],
        u=w["landlord"],
    )
    for path in ("", "/updates"):
        assert (await client.get(url + path, headers=w["landlord_h"])).status_code == 404


async def test_the_last_message_prefills_the_form(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    r = await client.get("/api/v1/inspections/last-message", headers=w["staff"])
    assert r.json() == {"notice_message": ""}
    await _inspection(client, w, notice_message="First wording")
    await _inspection(client, w, notice_message="Second wording")
    await _inspection(client, w, notice_message="")
    r = await client.get("/api/v1/inspections/last-message", headers=w["staff"])
    assert r.json() == {"notice_message": "Second wording"}
    r = await client.get("/api/v1/inspections/last-message", headers=w["landlord_h"])
    assert r.status_code == 403


async def test_a_plan_is_set_once_per_property_in_another_workspace_nothing_is_visible(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    other = await _world(issuer, idp, migrator_engine)
    await create_inspection_plan(
        migrator_engine,
        other["agency"],
        other["property"],
        other["staff_user"],
        starts_on=TODAY - timedelta(days=30),
        next_due_on=TODAY - timedelta(days=30),
    )
    due = (await client.get("/api/v1/inspections/due-properties", headers=w["staff"])).json()
    assert due["items"] == []
    r = await client.get(
        f"/api/v1/properties/{other['property']}/inspection-plan", headers=w["staff"]
    )
    assert r.status_code == 404
````

Diff for `backend/tests/isolation/test_isolation_matrix.py`:

````diff
diff --git a/backend/tests/isolation/test_isolation_matrix.py b/backend/tests/isolation/test_isolation_matrix.py
index 6cb9012..6fc00e1 100644
--- a/backend/tests/isolation/test_isolation_matrix.py
+++ b/backend/tests/isolation/test_isolation_matrix.py
@@ -20,6 +20,7 @@ from tests.factories import (
     create_complaint,
     create_conversation,
     create_evidence,
+    create_inspection,
     create_issue,
     create_landlord_link,
     create_listing,
@@ -351,8 +352,8 @@ async def _lettings_world(
     published listing with a photo, an application whose lead is an applicant member, that
     applicant's viewing request for the listing, the draft's agreement under review (its
     unsigned file and the tenant's received signed copy), the tenant's tenancy conversation
-    with one message and its attachment, the tenant's issue with a clean photo, and the
-    tenant's complaint.
+    with one message and its attachment, the tenant's issue with a clean photo, the
+    tenant's complaint, and a routine inspection proposed for today on the draft tenancy.
     In a self-managed workspace the authority is `landlord` and the owner is a co-landlord
     (as on every property they create)."""
     agency = agency or await create_agency(engine)
@@ -393,6 +394,8 @@ async def _lettings_world(
         engine, agency, prop, tenant, tenancy_id=tenancy, issue_id=issue
     )
     complaint = await create_complaint(engine, agency, prop, tenancy, tenant)
+    created_by = owner if owner is not None else landlord
+    inspection = await create_inspection(engine, agency, prop, created_by, tenancy_id=tenancy)
     return {
         "agency": agency,
         "property": prop,
@@ -414,6 +417,7 @@ async def _lettings_world(
         "issue": issue,
         "evidence": evidence,
         "complaint": complaint,
+        "inspection": inspection,
     }
 
 
@@ -656,6 +660,42 @@ RECORD_ENDPOINTS: list[tuple[str, str, Any, str]] = [
         {"outcome": "upheld", "final_response": "Hi"},
         "complaints.manage",
     ),
+    ("GET", "/api/v1/properties/{property}/inspection-plan", None, "inspections.view"),
+    (
+        "PUT",
+        "/api/v1/properties/{property}/inspection-plan",
+        {"interval_months": None},
+        "inspections.manage",
+    ),
+    (
+        "POST",
+        "/api/v1/inspections",
+        {"property_id": "{property}", "purpose": "routine", "planned_on": "2030-01-07"},
+        "inspections.manage",
+    ),
+    ("GET", "/api/v1/inspections/{inspection}", None, "inspections.view"),
+    ("GET", "/api/v1/inspections/{inspection}/updates", None, "inspections.view"),
+    (
+        "POST",
+        "/api/v1/inspections/{inspection}/schedule",
+        {"planned_on": "2030-01-08"},
+        "inspections.manage",
+    ),
+    ("POST", "/api/v1/inspections/{inspection}/cancel", {}, "inspections.manage"),
+    ("POST", "/api/v1/inspections/{inspection}/decline", {"reason": "Hi"}, "inspections.manage"),
+    ("POST", "/api/v1/inspections/{inspection}/missed", {"reason": "Hi"}, "inspections.manage"),
+    (
+        "POST",
+        "/api/v1/inspections/{inspection}/response",
+        {"response": "suits"},
+        "inspections.respond",
+    ),
+    (
+        "PATCH",
+        "/api/v1/inspections/{inspection}",
+        {"tenant_comments_enabled": True},
+        "inspections.manage",
+    ),
     ("POST", "/api/v1/evidence/{evidence}/confirm", None, "issues.view"),
     ("GET", "/api/v1/evidence/{evidence}/download", None, "issues.view"),
     ("GET", "/api/v1/evidence/{evidence}/thumbnail", None, "issues.view"),
@@ -682,8 +722,10 @@ OWN_ROUTES = {
 # viewing with viewings.request (spec 2026-12-16 viewings, 6.2); a signer uploads their own
 # signed copy with agreements.sign (spec 2026-12-13 agreements, section 5); a tenant reports
 # an issue with issues.report and raises a complaint with complaints.raise, and evidence
-# files of issues and complaints take either view permission (spec 8a, 6.2 and 7.3).
+# files of issues and complaints take either view permission (spec 8a, 6.2 and 7.3); a
+# landlord requests an inspection with inspections.request (spec 8b, D5).
 ALSO_ACCEPTS = {
+    ("POST", "/api/v1/inspections"): "inspections.request",
     ("POST", "/api/v1/issues"): "issues.report",
     ("POST", "/api/v1/issues/files/presign"): "issues.report",
     ("POST", "/api/v1/complaints"): "complaints.raise",
@@ -724,6 +766,7 @@ LIST_ENDPOINTS: list[tuple[str, str, str]] = [
     ("/api/v1/conversations", "messages.use", "property_id"),
     ("/api/v1/issues", "issues.view", "property_id"),
     ("/api/v1/complaints", "complaints.view", "property_id"),
+    ("/api/v1/inspections", "inspections.view", "property_id"),
 ]
 CREATE_ENDPOINTS: list[tuple[str, str, Any, str]] = [
     (
@@ -796,6 +839,12 @@ AGENCY_SCOPED_EXEMPT = {
     # Tested in test_cases_erasure_retention.py.
     ("GET", "/api/v1/issues/summary"),
     ("GET", "/api/v1/complaints/summary"),
+    # Counts, properties overdue by their plan and the last message to tenants, over what the
+    # caller can see in the active workspace (spec 8b, 7.6 and D7). Tested in
+    # test_inspections_api.py.
+    ("GET", "/api/v1/inspections/summary"),
+    ("GET", "/api/v1/inspections/due-properties"),
+    ("GET", "/api/v1/inspections/last-message"),
 }
 # Sign-in and session routes: no agency records (part A tests cover them).
 AUTH_EXEMPT = {
@@ -1034,6 +1083,17 @@ SNAPSHOT_SQL: list[tuple[str, str]] = [
         "complaint",
     ),
     ("SELECT count(*) FROM complaints WHERE property_id = :id", "property"),
+    (
+        "SELECT status, planned_on, tenant_comments_enabled, closed_reason, "
+        "(SELECT count(*) FROM inspection_updates u WHERE u.inspection_id = inspections.id) "
+        "FROM inspections WHERE id = :id",
+        "inspection",
+    ),
+    ("SELECT count(*) FROM inspections WHERE property_id = :id", "property"),
+    (
+        "SELECT count(*), max(interval_months) FROM inspection_plans WHERE property_id = :id",
+        "property",
+    ),
 ]
 
 
@@ -1248,6 +1308,7 @@ async def test_matrix_requests_work_in_the_callers_own_agency(
                     "applications.apply": "applicant",
                     "viewings.request": "applicant",
                     "agreements.approve": "landlord",
+                    "inspections.respond": "tenant",
                 }[permission]
             )
             h = await _as_user(
@@ -1419,6 +1480,7 @@ async def test_lettings_lists_never_show_other_agency(
         "/api/v1/conversations": "conversation",
         "/api/v1/issues": "issue",
         "/api/v1/complaints": "complaint",
+        "/api/v1/inspections": "inspection",
     }
     for path, permission, filter_name in LIST_ENDPOINTS:
         plain, filtered = path + "?limit=100", f"{path}?{filter_name}={world_b['property']}"
````

- [ ] **Step 2: Run them and see them fail**

```bash
cd backend && uv run pytest tests/integration/test_inspections_api.py tests/isolation/test_isolation_matrix.py -q
```

Expected: 62 failed, 62 passed in the verified run: every inspection route is missing (404), and the matrix fails on the inspection world and the uncovered routes while its other tests pass.

- [ ] **Step 3: Implement**

Diff for `backend/app/cases/limits.py`:

````diff
diff --git a/backend/app/cases/limits.py b/backend/app/cases/limits.py
index d0b2447..844351c 100644
--- a/backend/app/cases/limits.py
+++ b/backend/app/cases/limits.py
@@ -1,5 +1,7 @@
 """Per-person hourly limits on new issues and complaints and on updates (spec D23), counted in
-Redis after the commit like the message limit, so refusals use no quota."""
+Redis after the commit like the message limit, so refusals use no quota. Inspections (spec 8b,
+5.12) count new requests and inspections, and replies and comments, under their own kinds with
+the same settings."""
 
 import time
 from typing import Literal
@@ -10,10 +12,12 @@ from fastapi import Request
 from app.core.errors import RateLimited
 
 WINDOW_SECONDS = 3600
-Kind = Literal["case", "case-update"]
+Kind = Literal["case", "case-update", "inspection", "inspection-update"]
 _SETTINGS: dict[str, str] = {
     "case": "case_rate_per_hour",
     "case-update": "case_update_rate_per_hour",
+    "inspection": "case_rate_per_hour",
+    "inspection-update": "case_update_rate_per_hour",
 }
 
 
````

Diff for `backend/app/inspections/models.py`:

````diff
diff --git a/backend/app/inspections/models.py b/backend/app/inspections/models.py
index 3999355..643acc2 100644
--- a/backend/app/inspections/models.py
+++ b/backend/app/inspections/models.py
@@ -52,6 +52,14 @@ MAX_NOTE = 1000
 MAX_MESSAGE = 2000
 MAX_ATTENDEES = 500
 MAX_SUMMARY = 5000
+# "This inspection is {label}, so this cannot be done" (spec 7.8).
+STATUS_LABELS = {
+    "requested": "requested",
+    "scheduled": "scheduled",
+    "completed": "completed",
+    "cancelled": "cancelled",
+    "missed": "recorded as not gone ahead",
+}
 EMPTY_CONTENT: dict[str, Any] = {"rooms": [], "meters": []}
 
 
````

New file `backend/app/inspections/plans.py`:

````python
"""Inspection plans and due dates (spec D6, 5.1 and 7.6). A plan only produces a due date: it
never schedules a visit or sends a notice."""

import calendar
from datetime import date, timedelta
from uuid import UUID

from sqlalchemy import ColumnElement, and_, exists, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.inspections.models import Inspection, InspectionPlan, InspectionReport

# Completing one of these restarts the plan's interval (D6); a check-out does not.
PLAN_PURPOSES = ("routine", "check_in")


def add_months(day: date, months: int) -> date:
    """The same day `months` later, or the month's last day when it is shorter."""
    index = day.month - 1 + months
    year, month = day.year + index // 12, index % 12 + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


async def last_completed_on(db: AsyncSession, property_id: UUID) -> date | None:
    """The date the latest completed routine or check-in inspection of the property was
    carried out (its first published version)."""
    found: date | None = (
        await db.execute(
            select(func.max(InspectionReport.conducted_on))
            .join(Inspection, Inspection.id == InspectionReport.inspection_id)
            .where(
                Inspection.property_id == property_id,
                Inspection.status == "completed",
                Inspection.purpose.in_(PLAN_PURPOSES),
                InspectionReport.version_no == 1,
            )
        )
    ).scalar_one()
    return found


def next_due(interval: int | None, starts_on: date | None, last: date | None) -> date | None:
    """The start date until an inspection is completed, then that date plus the interval; never
    before the start date."""
    if interval is None or starts_on is None:
        return None
    if last is None:
        return starts_on
    return max(starts_on, add_months(last, interval))


async def save_plan(
    db: AsyncSession,
    agency_id: UUID,
    property_id: UUID,
    interval: int | None,
    starts_on: date | None,
    user_id: UUID,
) -> None:
    due = next_due(interval, starts_on, await last_completed_on(db, property_id))
    values = {
        "interval_months": interval,
        "starts_on": starts_on,
        "next_due_on": due,
        "updated_by": user_id,
        "updated_at": func.now(),
    }
    await db.execute(
        pg_insert(InspectionPlan)
        .values(agency_id=agency_id, property_id=property_id, **values)
        .on_conflict_do_update(index_elements=["agency_id", "property_id"], set_=values)
    )


async def recompute_due(db: AsyncSession, property_id: UUID) -> None:
    """After a first publication of a routine or check-in inspection (spec 7.4)."""
    plan = (
        await db.execute(
            select(InspectionPlan.interval_months, InspectionPlan.starts_on)
            .where(InspectionPlan.property_id == property_id)
            .with_for_update()
        )
    ).one_or_none()
    if plan is None or plan[0] is None:
        return
    due = next_due(plan[0], plan[1], await last_completed_on(db, property_id))
    await db.execute(
        update(InspectionPlan)
        .where(InspectionPlan.property_id == property_id)
        .values(next_due_on=due, updated_at=func.now())
    )


def overdue_plan(today: date) -> ColumnElement[bool]:
    """A plan whose due date is before today with no scheduled visit on or after it (spec 7.6
    (a)). A completed routine or check-in inspection moves the due date itself."""
    arranged = exists().where(
        Inspection.property_id == InspectionPlan.property_id,
        Inspection.status == "scheduled",
        Inspection.planned_on >= InspectionPlan.next_due_on,
    )
    return and_(InspectionPlan.next_due_on < today, ~arranged)


def upcoming_until(today: date) -> date:
    return today + timedelta(days=14)
````

New file `backend/app/inspections/repository.py`:

````python
"""Inspection rows (spec 8b, section 5). Every query runs under the agency scope (row-level
security); the resolver narrows further."""

from dataclasses import dataclass
from datetime import date, datetime, time
from typing import Any
from uuid import UUID

from sqlalchemy import Select, and_, exists, func, insert, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.inspections.models import (
    Inspection,
    InspectionAcknowledgement,
    InspectionDraft,
    InspectionReport,
    InspectionUpdate,
)
from app.issues.models import Issue
from app.properties.address import property_address_expr
from app.properties.models import Property, PropertyLandlord
from app.tenancies.models import Tenancy, TenancyTenant


@dataclass(frozen=True)
class InspectionRow:
    id: UUID
    reference_no: int
    property_id: UUID
    tenancy_id: UUID | None
    purpose: str
    purpose_label: str
    status: str
    requested_by: UUID | None
    preferred_on: date | None
    request_note: str
    planned_on: date | None
    time_from: time | None
    time_to: time | None
    notice_message: str
    scheduled_by: UUID | None
    tenant_comments_enabled: bool
    completed_at: datetime | None
    closed_reason: str
    last_activity_at: datetime
    purged_at: datetime | None
    created_by: UUID
    created_at: datetime
    address: str
    tenancy_status: str | None
    property_archived: bool
    has_draft: bool
    latest_version: int | None  # the latest version the caller can see
    latest_shared: int | None
    acknowledged_latest: bool  # by the caller
    response: str | None  # the household's latest reply since the visit was last proposed
    response_at: datetime | None
    response_note: str | None


@dataclass(frozen=True)
class UpdateRow:
    id: UUID
    inspection_id: UUID
    author_user_id: UUID
    kind: str
    visibility: str
    planned_on: date | None
    time_from: time | None
    time_to: time | None
    response: str | None
    report_version: int | None
    comments_enabled: bool | None
    follow_up_id: UUID | None
    issue_reference_no: int | None
    body: str
    blanked_at: datetime | None
    created_at: datetime


def latest_version(shared_only: bool) -> Any:
    """The latest version number of the outer inspection (shared versions only for tenants).
    Aliased, so it can sit inside other queries on the same tables."""
    report = aliased(InspectionReport)
    stmt = select(func.max(report.version_no)).where(report.inspection_id == Inspection.id)
    if shared_only:
        stmt = stmt.where(report.shared_with_tenants_at.is_not(None))
    return stmt.scalar_subquery()


def last_proposed() -> Any:
    """When the visit was last proposed (scheduled or rescheduled)."""
    proposal = aliased(InspectionUpdate)
    return (
        select(func.max(proposal.created_at))
        .where(
            proposal.inspection_id == Inspection.id,
            proposal.kind.in_(("scheduled", "rescheduled")),
        )
        .scalar_subquery()
    )


def _reply(column: Any) -> Any:
    return (
        select(column)
        .where(
            InspectionUpdate.inspection_id == Inspection.id,
            InspectionUpdate.kind == "response",
            InspectionUpdate.created_at > last_proposed(),
        )
        .order_by(InspectionUpdate.created_at.desc(), InspectionUpdate.id.desc())
        .limit(1)
        .scalar_subquery()
    )


def inspection_query(user_id: UUID, tenant_view: bool) -> Select[Any]:
    """Inspections with what the lists and the detail need. `tenant_view` counts shared
    versions only (spec 6.3)."""
    latest = latest_version(tenant_view)
    acknowledged = exists().where(
        InspectionReport.inspection_id == Inspection.id,
        InspectionReport.version_no == latest,
        InspectionAcknowledgement.report_id == InspectionReport.id,
        InspectionAcknowledgement.user_id == user_id,
    )
    return (
        select(
            Inspection.id,
            Inspection.reference_no,
            Inspection.property_id,
            Inspection.tenancy_id,
            Inspection.purpose,
            Inspection.purpose_label,
            Inspection.status,
            Inspection.requested_by,
            Inspection.preferred_on,
            Inspection.request_note,
            Inspection.planned_on,
            Inspection.time_from,
            Inspection.time_to,
            Inspection.notice_message,
            Inspection.scheduled_by,
            Inspection.tenant_comments_enabled,
            Inspection.completed_at,
            Inspection.closed_reason,
            Inspection.last_activity_at,
            Inspection.purged_at,
            Inspection.created_by,
            Inspection.created_at,
            property_address_expr(),
            Tenancy.status,
            Property.archived_at.is_not(None),
            exists().where(InspectionDraft.inspection_id == Inspection.id),
            latest,
            latest_version(True),
            acknowledged,
            _reply(InspectionUpdate.response),
            _reply(InspectionUpdate.created_at),
            _reply(InspectionUpdate.body),
        )
        .join(Property, Property.id == Inspection.property_id)
        .outerjoin(Tenancy, Tenancy.id == Inspection.tenancy_id)
    )


async def get_inspection(
    db: AsyncSession, inspection_id: UUID, user_id: UUID, tenant_view: bool
) -> InspectionRow | None:
    stmt = inspection_query(user_id, tenant_view).where(Inspection.id == inspection_id)
    r = (await db.execute(stmt)).one_or_none()
    return InspectionRow(*r) if r else None


async def list_inspections(db: AsyncSession, stmt: Select[Any]) -> list[InspectionRow]:
    return [InspectionRow(*r) for r in await db.execute(stmt)]


async def insert_inspection(db: AsyncSession, values: dict[str, Any]) -> UUID:
    inspection_id: UUID = (
        await db.execute(
            insert(Inspection)
            .values(**values, last_activity_at=func.now())
            .returning(Inspection.id)
        )
    ).scalar_one()
    return inspection_id


async def set_inspection(db: AsyncSession, inspection_id: UUID, values: dict[str, Any]) -> None:
    await db.execute(
        update(Inspection)
        .where(Inspection.id == inspection_id)
        .values(**values, last_activity_at=func.now(), updated_at=func.now())
    )


async def insert_update(db: AsyncSession, values: dict[str, Any]) -> UUID:
    """The wall-clock time, so two entries written by one request keep their order."""
    update_id: UUID = (
        await db.execute(
            insert(InspectionUpdate)
            .values(**values, created_at=func.clock_timestamp())
            .returning(InspectionUpdate.id)
        )
    ).scalar_one()
    return update_id


def _update_query() -> Select[Any]:
    return select(
        InspectionUpdate.id,
        InspectionUpdate.inspection_id,
        InspectionUpdate.author_user_id,
        InspectionUpdate.kind,
        InspectionUpdate.visibility,
        InspectionUpdate.planned_on,
        InspectionUpdate.time_from,
        InspectionUpdate.time_to,
        InspectionUpdate.response,
        InspectionUpdate.report_version,
        InspectionUpdate.comments_enabled,
        InspectionUpdate.follow_up_id,
        Issue.reference_no,
        InspectionUpdate.body,
        InspectionUpdate.blanked_at,
        InspectionUpdate.created_at,
    ).outerjoin(Issue, Issue.id == InspectionUpdate.issue_id)


async def list_updates(
    db: AsyncSession,
    inspection_id: UUID,
    *,
    everyone_only: bool,
    after: tuple[datetime, UUID] | None,
    limit: int,
) -> list[UpdateRow]:
    """Oldest first, `limit` + 1 rows. Tenants' entries are filtered before pagination, so
    counts and cursors never reveal the hidden ones (spec 6.3)."""
    stmt = _update_query().where(InspectionUpdate.inspection_id == inspection_id)
    if everyone_only:
        stmt = stmt.where(InspectionUpdate.visibility == "everyone")
    if after is not None:
        at, id_ = after
        stmt = stmt.where(
            or_(
                InspectionUpdate.created_at > at,
                and_(InspectionUpdate.created_at == at, InspectionUpdate.id > id_),
            )
        )
    stmt = stmt.order_by(InspectionUpdate.created_at, InspectionUpdate.id).limit(limit + 1)
    return [UpdateRow(*r) for r in await db.execute(stmt)]


async def get_update(db: AsyncSession, update_id: UUID) -> UpdateRow:
    r = (await db.execute(_update_query().where(InspectionUpdate.id == update_id))).one()
    return UpdateRow(*r)


async def is_landlord_of(db: AsyncSession, property_id: UUID, user_id: UUID) -> bool:
    found = await db.execute(
        select(PropertyLandlord.property_id).where(
            PropertyLandlord.property_id == property_id, PropertyLandlord.user_id == user_id
        )
    )
    return found.first() is not None


async def is_tenant_of(db: AsyncSession, tenancy_id: UUID, user_id: UUID) -> bool:
    found = await db.execute(
        select(TenancyTenant.id).where(
            TenancyTenant.tenancy_id == tenancy_id, TenancyTenant.user_id == user_id
        )
    )
    return found.first() is not None


async def tenancy_property(db: AsyncSession, tenancy_id: UUID) -> UUID | None:
    found: UUID | None = (
        await db.execute(select(Tenancy.property_id).where(Tenancy.id == tenancy_id))
    ).scalar_one_or_none()
    return found


async def lock_property(db: AsyncSession, property_id: UUID) -> bool:
    """The property's archived state under a share lock (lock order: property, tenancy,
    inspection)."""
    archived = (
        await db.execute(
            select(Property.archived_at.is_not(None))
            .where(Property.id == property_id)
            .with_for_update(read=True)
        )
    ).scalar_one()
    return bool(archived)


async def lock_tenancy(db: AsyncSession, tenancy_id: UUID, *, exclusive: bool = False) -> str:
    """The tenancy's status under a lock. Exclusive when a check-in or check-out is added, so
    two at once cannot both pass the one-open check (spec D2)."""
    status: str = (
        await db.execute(
            select(Tenancy.status)
            .where(Tenancy.id == tenancy_id)
            .with_for_update(read=not exclusive)
        )
    ).scalar_one()
    return status


async def lock_inspection(db: AsyncSession, inspection_id: UUID) -> tuple[str, bool, date | None]:
    """Status, whether purged, and the planned date, re-read with the row locked."""
    status, purged_at, planned_on = (
        await db.execute(
            select(Inspection.status, Inspection.purged_at, Inspection.planned_on)
            .where(Inspection.id == inspection_id)
            .with_for_update()
        )
    ).one()
    return status, purged_at is not None, planned_on


async def open_move(db: AsyncSession, tenancy_id: UUID, purpose: str) -> bool:
    found = await db.execute(
        select(Inspection.id).where(
            Inspection.tenancy_id == tenancy_id,
            Inspection.purpose == purpose,
            Inspection.status.in_(("requested", "scheduled")),
        )
    )
    return found.first() is not None


async def last_notice_message(db: AsyncSession) -> str:
    """The message the workspace used last (prefills the scheduling form, spec D7)."""
    found: str | None = (
        await db.execute(
            select(Inspection.notice_message)
            .where(Inspection.notice_message != "", Inspection.purged_at.is_(None))
            .order_by(Inspection.updated_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    return found or ""
````

Diff for `backend/app/inspections/resolver.py`:

````diff
diff --git a/backend/app/inspections/resolver.py b/backend/app/inspections/resolver.py
index a6303d6..3186a52 100644
--- a/backend/app/inspections/resolver.py
+++ b/backend/app/inspections/resolver.py
@@ -1,7 +1,7 @@
 from typing import Literal
 from uuid import UUID
 
-from sqlalchemy import Select, and_, or_, select
+from sqlalchemy import ColumnElement, Select, and_, or_, select
 
 from app.auth.deps import Ctx
 from app.inspections.models import Inspection
@@ -19,11 +19,17 @@ def tenant_of(ctx: Ctx) -> Select[tuple[UUID]]:
     return select(TenancyTenant.tenancy_id).where(TenancyTenant.user_id == ctx.user_id)
 
 
+def proposed() -> ColumnElement[bool]:
+    """A visit has been proposed to the tenants: only scheduling sets the planned date."""
+    return Inspection.planned_on.is_not(None)
+
+
 class InspectionResolver:
     """A level, not just yes or no (spec 6.1): `manage` for holders of `inspections.manage`,
     `landlord` for a landlord of the property, `tenant` for someone on the inspection's tenancy
-    once it is no longer a request, none (404) otherwise. Read on every request, so a removed
-    tenant or landlord loses access at once."""
+    once a visit has been proposed (`planned_on` is set: a request, and a request that was
+    declined, never reach the tenants), none (404) otherwise. Read on every request, so a
+    removed tenant or landlord loses access at once."""
 
     def visible_ids(self, ctx: Ctx) -> Select[tuple[UUID]] | None:
         if ctx.has("inspections.manage"):
@@ -31,10 +37,7 @@ class InspectionResolver:
         return select(Inspection.id).where(
             or_(
                 Inspection.property_id.in_(landlord_of(ctx)),
-                and_(
-                    Inspection.tenancy_id.in_(tenant_of(ctx)),
-                    Inspection.status != "requested",
-                ),
+                and_(Inspection.tenancy_id.in_(tenant_of(ctx)), proposed()),
             )
         )
 
@@ -48,7 +51,7 @@ class InspectionResolver:
         landlord = Inspection.property_id.in_(landlord_of(ctx))
         if (await ctx.db.execute(stmt.where(landlord))).first() is not None:
             return "landlord"
-        tenant = and_(Inspection.tenancy_id.in_(tenant_of(ctx)), Inspection.status != "requested")
+        tenant = and_(Inspection.tenancy_id.in_(tenant_of(ctx)), proposed())
         if (await ctx.db.execute(stmt.where(tenant))).first() is not None:
             return "tenant"
         return None
````

New file `backend/app/inspections/router.py`:

````python
from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.auth.deps import Ctx, require
from app.cases import limits
from app.core.pagination import DEFAULT_LIMIT, Page, clamp_limit
from app.core.ratelimit import rate_limit
from app.inspections import service
from app.inspections.schemas import (
    Bucket,
    DuePropertyOut,
    InspectionIn,
    InspectionListItem,
    InspectionOut,
    InspectionPatchIn,
    InspectionPurpose,
    InspectionStatus,
    InspectionSummaryOut,
    InspectionUpdateOut,
    LastMessageOut,
    PlanIn,
    PlanOut,
    ReasonIn,
    ResponseIn,
    ScheduleIn,
)

router = APIRouter(prefix="/api/v1", tags=["inspections"])
_view = require("inspections.view")
_manage = require("inspections.manage")
# The managing side schedules; a landlord of the property requests (spec D4, D5).
_arrange = require("inspections.manage", "inspections.request")
# Per-IP limit on top of the per-person hourly limits (spec 5.12).
WRITE_LIMIT = [Depends(rate_limit("case-write", "rate_limit_auth_per_minute"))]


async def _commit(request: Request, ctx: Ctx, limit: limits.Kind | None) -> None:
    """Commit, then count the hourly limit (never before the commit)."""
    await ctx.db.commit()
    if limit is not None:
        await limits.count(request, limit, ctx.user_id)


@router.get("/properties/{property_id}/inspection-plan", response_model=PlanOut)
async def get_plan(property_id: UUID, ctx: Ctx = Depends(_view)) -> PlanOut:
    return await service.get_plan(ctx, property_id)


@router.put("/properties/{property_id}/inspection-plan", response_model=PlanOut)
async def set_plan(
    property_id: UUID, body: PlanIn, request: Request, ctx: Ctx = Depends(_manage)
) -> PlanOut:
    out = await service.set_plan(ctx, property_id, body)
    await _commit(request, ctx, None)
    return out


@router.get("/inspections", response_model=Page[InspectionListItem])
async def list_inspections(
    status: InspectionStatus | None = None,
    purpose: InspectionPurpose | None = None,
    property_id: UUID | None = None,
    tenancy_id: UUID | None = None,
    bucket: Bucket | None = None,
    limit: int = DEFAULT_LIMIT,
    cursor: str | None = None,
    ctx: Ctx = Depends(_view),
) -> Page[InspectionListItem]:
    return await service.list_inspections(
        ctx,
        status=status,
        purpose=purpose,
        property_id=property_id,
        tenancy_id=tenancy_id,
        bucket=bucket,
        limit=clamp_limit(limit),
        cursor=cursor,
    )


@router.get("/inspections/summary", response_model=InspectionSummaryOut)
async def inspection_summary(ctx: Ctx = Depends(_view)) -> InspectionSummaryOut:
    return await service.summary(ctx)


@router.get("/inspections/due-properties", response_model=Page[DuePropertyOut])
async def due_properties(
    property_id: UUID | None = None,
    limit: int = DEFAULT_LIMIT,
    cursor: str | None = None,
    ctx: Ctx = Depends(require("inspections.manage", "inspections.request")),
) -> Page[DuePropertyOut]:
    return await service.due_properties(
        ctx, property_id=property_id, limit=clamp_limit(limit), cursor=cursor
    )


@router.get("/inspections/last-message", response_model=LastMessageOut)
async def last_message(ctx: Ctx = Depends(_manage)) -> LastMessageOut:
    return LastMessageOut(notice_message=await service.last_message(ctx))


@router.post(
    "/inspections", response_model=InspectionOut, status_code=201, dependencies=WRITE_LIMIT
)
async def create_inspection(
    body: InspectionIn, request: Request, ctx: Ctx = Depends(_arrange)
) -> InspectionOut:
    await limits.check(request, "inspection", ctx.user_id)
    inspection_id, _ = await service.create_inspection(ctx, body)
    out = await service.get_inspection(ctx, inspection_id)
    await _commit(request, ctx, "inspection")
    return out


@router.get("/inspections/{inspection_id}", response_model=InspectionOut)
async def get_inspection(inspection_id: UUID, ctx: Ctx = Depends(_view)) -> InspectionOut:
    return await service.get_inspection(ctx, inspection_id)


@router.get("/inspections/{inspection_id}/updates", response_model=Page[InspectionUpdateOut])
async def list_inspection_updates(
    inspection_id: UUID,
    cursor: str | None = None,
    limit: int = DEFAULT_LIMIT,
    ctx: Ctx = Depends(_view),
) -> Page[InspectionUpdateOut]:
    return await service.list_updates(ctx, inspection_id, cursor=cursor, limit=clamp_limit(limit))


@router.post("/inspections/{inspection_id}/schedule", response_model=InspectionOut)
async def schedule_inspection(
    inspection_id: UUID, body: ScheduleIn, request: Request, ctx: Ctx = Depends(_manage)
) -> InspectionOut:
    await service.schedule(ctx, inspection_id, body)
    out = await service.get_inspection(ctx, inspection_id)
    await _commit(request, ctx, None)
    return out


@router.post("/inspections/{inspection_id}/cancel", response_model=InspectionOut)
async def cancel_inspection(
    inspection_id: UUID, body: ReasonIn, request: Request, ctx: Ctx = Depends(_manage)
) -> InspectionOut:
    await service.cancel(ctx, inspection_id, body)
    out = await service.get_inspection(ctx, inspection_id)
    await _commit(request, ctx, None)
    return out


@router.post("/inspections/{inspection_id}/decline", response_model=InspectionOut)
async def decline_inspection(
    inspection_id: UUID, body: ReasonIn, request: Request, ctx: Ctx = Depends(_manage)
) -> InspectionOut:
    await service.decline(ctx, inspection_id, body)
    out = await service.get_inspection(ctx, inspection_id)
    await _commit(request, ctx, None)
    return out


@router.post("/inspections/{inspection_id}/missed", response_model=InspectionOut)
async def inspection_missed(
    inspection_id: UUID, body: ReasonIn, request: Request, ctx: Ctx = Depends(_manage)
) -> InspectionOut:
    await service.missed(ctx, inspection_id, body)
    out = await service.get_inspection(ctx, inspection_id)
    await _commit(request, ctx, None)
    return out


@router.post(
    "/inspections/{inspection_id}/response",
    response_model=InspectionUpdateOut,
    status_code=201,
    dependencies=WRITE_LIMIT,
)
async def respond_to_inspection(
    inspection_id: UUID,
    body: ResponseIn,
    request: Request,
    ctx: Ctx = Depends(require("inspections.respond")),
) -> InspectionUpdateOut:
    await limits.check(request, "inspection-update", ctx.user_id)
    update_id = await service.respond(ctx, inspection_id, body)
    out = await service.update_out(ctx, inspection_id, update_id)
    await _commit(request, ctx, "inspection-update")
    return out


@router.patch("/inspections/{inspection_id}", response_model=InspectionOut)
async def patch_inspection(
    inspection_id: UUID, body: InspectionPatchIn, request: Request, ctx: Ctx = Depends(_manage)
) -> InspectionOut:
    await service.patch(ctx, inspection_id, body)
    out = await service.get_inspection(ctx, inspection_id)
    await _commit(request, ctx, None)
    return out
````

New file `backend/app/inspections/schemas.py`:

````python
from datetime import date, datetime, time
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.cases.schemas import CasePersonOut

InspectionStatus = Literal["requested", "scheduled", "completed", "cancelled", "missed"]
InspectionPurpose = Literal["routine", "check_in", "check_out", "other"]
InspectionUpdateKind = Literal[
    "requested",
    "scheduled",
    "rescheduled",
    "response",
    "declined",
    "cancelled",
    "missed",
    "published",
    "shared",
    "comment",
    "comments_setting",
    "follow_up_done",
    "issue_created",
]
Bucket = Literal["upcoming", "overdue", "awaiting_report", "requests", "awaiting_acknowledgement"]
Level = Literal["manage", "landlord", "tenant"]
Response = Literal["suits", "another_time"]
TenantResponse = Literal["suits", "another_time", "none"]


class PlanIn(BaseModel):
    """Lengths and values are checked by the service so the messages match the spec (7.8)."""

    interval_months: int | None = None
    starts_on: date | None = None


class PlanOut(BaseModel):
    property_id: UUID
    interval_months: int | None
    starts_on: date | None
    next_due_on: date | None
    overdue: bool


class InspectionIn(BaseModel):
    """The managing side schedules (or records a past visit) with the date fields; a landlord
    requests with `preferred_on` and `request_note`. Fields for the other path are ignored."""

    property_id: UUID
    tenancy_id: UUID | None = None
    purpose: str = Field(max_length=40)
    purpose_label: str = Field(default="", max_length=1000)
    planned_on: date | None = None
    time_from: time | None = None
    time_to: time | None = None
    notice_message: str = Field(default="", max_length=20000)
    tenant_comments_enabled: bool | None = None  # None: on for check-in and check-out (D14)
    preferred_on: date | None = None
    request_note: str = Field(default="", max_length=20000)


class ScheduleIn(BaseModel):
    planned_on: date | None = None
    time_from: time | None = None
    time_to: time | None = None
    notice_message: str = Field(default="", max_length=20000)


class ReasonIn(BaseModel):
    reason: str = Field(default="", max_length=20000)


class ResponseIn(BaseModel):
    response: Response
    note: str = Field(default="", max_length=20000)


class InspectionPatchIn(BaseModel):
    tenant_comments_enabled: bool


class RequestOut(BaseModel):
    """A landlord's request (never shown to tenants)."""

    requested_by_name: str
    requested_by_me: bool
    preferred_on: date | None
    note: str


class InspectionListItem(BaseModel):
    id: UUID
    reference: str  # e.g. INS-00012
    purpose: InspectionPurpose
    purpose_label: str
    status: InspectionStatus
    property_id: UUID
    address: str
    tenancy_id: UUID | None
    planned_on: date | None
    time_from: time | None
    time_to: time | None
    latest_version: int | None  # the latest report version the caller can see
    # The household's reply since the visit was last proposed (spec 7.7).
    tenant_response: TenantResponse | None
    bucket_flags: list[Bucket]
    last_activity_at: datetime
    purged: bool


class InspectionOut(InspectionListItem):
    level: Level
    tenancy_status: str | None
    notice_message: str
    request: RequestOut | None  # not for tenants
    tenant_response_at: datetime | None
    tenant_response_note: str
    # The scheduler's name for the managing side and landlords, the role label for tenants.
    scheduled_by_label: str | None
    tenant_comments_enabled: bool
    completed_at: datetime | None
    closed_reason: str  # per spec 6.3: tenants see a cancellation reason only
    has_draft: bool | None  # the managing side only
    can_schedule: bool
    can_cancel: bool
    can_decline: bool
    can_mark_missed: bool
    can_reply: bool
    can_edit_report: bool
    can_comment: bool
    can_share: bool
    purged_at: datetime | None
    created_at: datetime


class InspectionUpdateOut(BaseModel):
    id: UUID
    kind: InspectionUpdateKind
    visibility: Literal["everyone", "landlords"] | None  # managing side and landlords only
    author: CasePersonOut
    planned_on: date | None
    time_from: time | None
    time_to: time | None
    response: Response | None
    report_version: int | None
    comments_enabled: bool | None
    follow_up_id: UUID | None
    issue_reference: str | None
    body: str
    blanked: bool
    created_at: datetime


class DuePropertyOut(BaseModel):
    """A property whose plan made it due before today with nothing arranged (spec 7.6 (a))."""

    property_id: UUID
    address: str
    next_due_on: date


class InspectionSummaryOut(BaseModel):
    """Dashboard counts for the caller (spec 7.6); None where a count does not apply to them."""

    upcoming: int
    overdue: int | None
    awaiting_report: int | None
    requests: int | None
    awaiting_acknowledgement: int | None
    replies_outstanding: int | None


class LastMessageOut(BaseModel):
    """The message to the tenants used last in the workspace (prefills the form, spec D7)."""

    notice_message: str
````

New file `backend/app/inspections/service.py`:

````python
"""Inspections: plans, requests, scheduling, replies, lists and timelines (spec 8b, sections 6
and 7.1 to 7.2 and 7.6).

The app records proposed visits, replies, findings and reports. It never states or checks that
anyone may enter a home: any notice wording is the managing side's own message. Access follows
current relationships on every request. Audit rows hold ids and codes only, never messages,
notes, reasons or addresses.
"""

from datetime import date, datetime, time
from typing import Any
from uuid import UUID

from sqlalchemy import Select, and_, exists, false, func, not_, select

from app.access.resources import require_resource, visible_ids
from app.access.service import audit
from app.auth.deps import Ctx
from app.cases.counters import format_reference, next_reference
from app.cases.people import People, load_people, managing_label
from app.cases.schemas import CasePersonOut
from app.core.errors import Conflict, NotFound
from app.core.pagination import Page, decode_id_cursor, encode_cursor
from app.inspections import plans
from app.inspections import repository as repo
from app.inspections.models import (
    INTERVALS,
    MAX_LABEL,
    MAX_MESSAGE,
    MAX_NOTE,
    MOVE_PURPOSES,
    PURPOSES,
    STATUS_LABELS,
    Inspection,
    InspectionAcknowledgement,
    InspectionDraft,
    InspectionPlan,
    InspectionReport,
    InspectionUpdate,
)
from app.inspections.resolver import InspectionResolver, Level, landlord_of, tenant_of
from app.inspections.schemas import (
    Bucket,
    DuePropertyOut,
    InspectionIn,
    InspectionListItem,
    InspectionOut,
    InspectionPatchIn,
    InspectionSummaryOut,
    InspectionUpdateOut,
    PlanIn,
    PlanOut,
    ReasonIn,
    RequestOut,
    ResponseIn,
    ScheduleIn,
)
from app.issues.service import refuse
from app.properties.address import property_address_expr
from app.properties.models import Property
from app.viewings.rules import invalid, london_today

KIND = "inspection"
NOT_FOUND = "inspection not found"
CANNOT_ARRANGE = "You cannot arrange an inspection here"
CANNOT_RESPOND = "You cannot respond to this inspection"
ARCHIVED = "This property is archived"
NEEDS_ACTIVE = "Choose an active tenancy for this inspection"
PASSED = "This visit date has passed"
NOT_REACHED = "The visit date has not been reached yet"
NOT_ACTIVE = "This tenancy is not active, so you cannot add to it"
GONE = "This inspection was removed under the retention policy"
CHOOSE_PURPOSE = "Choose a purpose"
LABEL_MESSAGE = "Say what this inspection is for in up to 80 characters"
CHOOSE_DATE = "Choose a date"
WINDOW_MESSAGE = "Enter both times, with the end after the start"
MESSAGE_TOO_LONG = "Enter up to 2,000 characters"
NOTE_TOO_LONG = "Enter up to 1,000 characters"
GIVE_REASON = "Give a reason"
ANOTHER_TIME_NOTE = "Say which times would suit you better"
CHOOSE_INTERVAL = "Choose how often to inspect"
CHOOSE_START = "Choose when the first inspection is due"
MOVE_LABELS = {"check_in": "check-in", "check_out": "check-out"}


def status_conflict(status: str) -> Conflict:
    return Conflict(f"This inspection is {STATUS_LABELS[status]}, so this cannot be done")


async def _audit(ctx: Ctx, action: str, target_id: UUID, **metadata: object) -> None:
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action=action,
        outcome="allowed",
        target_type=KIND,
        target_id=str(target_id),
        metadata=dict(metadata) or None,
    )


# ---- Plans (spec 7.1) ----


async def _plan_out(ctx: Ctx, property_id: UUID) -> PlanOut:
    today = london_today()
    row = (
        await ctx.db.execute(
            select(
                InspectionPlan.interval_months,
                InspectionPlan.starts_on,
                InspectionPlan.next_due_on,
                plans.overdue_plan(today),
            ).where(InspectionPlan.property_id == property_id)
        )
    ).one_or_none()
    if row is None:
        return PlanOut(
            property_id=property_id,
            interval_months=None,
            starts_on=None,
            next_due_on=None,
            overdue=False,
        )
    return PlanOut(
        property_id=property_id,
        interval_months=row[0],
        starts_on=row[1],
        next_due_on=row[2],
        overdue=bool(row[3]),
    )


async def get_plan(ctx: Ctx, property_id: UUID) -> PlanOut:
    """The managing side, or a landlord of the property; anyone else gets 404."""
    await require_resource(ctx, "property", property_id)
    if not ctx.has("inspections.manage") and not await repo.is_landlord_of(
        ctx.db, property_id, ctx.user_id
    ):
        raise NotFound("property not found")
    return await _plan_out(ctx, property_id)


async def set_plan(ctx: Ctx, property_id: UUID, body: PlanIn) -> PlanOut:
    await require_resource(ctx, "property", property_id)
    if body.interval_months is not None and body.interval_months not in INTERVALS:
        raise invalid("interval_months", CHOOSE_INTERVAL, body.interval_months)
    if body.interval_months is not None and body.starts_on is None:
        raise invalid("starts_on", CHOOSE_START, None)
    if await repo.lock_property(ctx.db, property_id):
        raise Conflict(ARCHIVED)
    starts_on = body.starts_on if body.interval_months is not None else None
    await plans.save_plan(
        ctx.db, ctx.agency_id, property_id, body.interval_months, starts_on, ctx.user_id
    )
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action="inspection.plan",
        outcome="allowed",
        target_type="property",
        target_id=str(property_id),
        metadata={
            "interval_months": body.interval_months,
            "starts_on": starts_on.isoformat() if starts_on else None,
        },
    )
    return await _plan_out(ctx, property_id)


async def due_properties(
    ctx: Ctx, *, property_id: UUID | None, limit: int, cursor: str | None
) -> Page[DuePropertyOut]:
    """Properties overdue by their plan (spec 7.6 (a)): the managing side sees the workspace,
    a landlord their own properties, earliest due first."""
    stmt = (
        select(InspectionPlan.property_id, property_address_expr(), InspectionPlan.next_due_on)
        .join(Property, Property.id == InspectionPlan.property_id)
        .where(plans.overdue_plan(london_today()), Property.archived_at.is_(None))
    )
    if not ctx.has("inspections.manage"):
        stmt = stmt.where(InspectionPlan.property_id.in_(landlord_of(ctx)))
    if property_id is not None:
        stmt = stmt.where(InspectionPlan.property_id == property_id)
    if cursor:
        at, last_id = decode_id_cursor(cursor)
        due = at.date()
        stmt = stmt.where(
            (InspectionPlan.next_due_on > due)
            | ((InspectionPlan.next_due_on == due) & (InspectionPlan.property_id > last_id))
        )
    stmt = stmt.order_by(InspectionPlan.next_due_on, InspectionPlan.property_id).limit(limit + 1)
    rows = (await ctx.db.execute(stmt)).all()
    more = len(rows) > limit
    rows = rows[:limit]
    items = [DuePropertyOut(property_id=r[0], address=r[1], next_due_on=r[2]) for r in rows]
    next_cursor = None
    if more:
        last = rows[-1]
        next_cursor = encode_cursor(datetime.combine(last[2], time()), str(last[0]))
    return Page[DuePropertyOut](items=items, next_cursor=next_cursor)


async def last_message(ctx: Ctx) -> str:
    return await repo.last_notice_message(ctx.db)


# ---- Reading ----


async def level_of(ctx: Ctx, inspection_id: UUID) -> Level:
    level = await InspectionResolver().level(ctx, inspection_id)
    if level is None:
        raise NotFound(NOT_FOUND)
    return level


async def visible_row(ctx: Ctx, inspection_id: UUID) -> tuple[repo.InspectionRow, Level]:
    level = await level_of(ctx, inspection_id)
    row = await repo.get_inspection(ctx.db, inspection_id, ctx.user_id, level == "tenant")
    if row is None:  # pragma: no cover - just checked by the resolver
        raise NotFound(NOT_FOUND)
    return row, level


def _flags(row: repo.InspectionRow, level: Level, today: date) -> list[Bucket]:
    flags: list[Bucket] = []
    if row.purged_at is not None:
        return flags
    if row.status == "scheduled" and row.planned_on is not None:
        if today <= row.planned_on <= plans.upcoming_until(today):
            flags.append("upcoming")
        elif row.planned_on < today:
            flags.append("awaiting_report" if row.has_draft else "overdue")
    if row.status == "requested":
        flags.append("requests")
    if level != "manage" and row.latest_version is not None and not row.acknowledged_latest:
        flags.append("awaiting_acknowledgement")
    return flags


def _response(row: repo.InspectionRow) -> Any:
    """The household's latest reply since the visit was last proposed; none for a request."""
    return None if row.status == "requested" else (row.response or "none")


def _item(row: repo.InspectionRow, level: Level, today: date) -> dict[str, Any]:
    return {
        "id": row.id,
        "reference": format_reference(KIND, row.reference_no),
        "purpose": row.purpose,
        "purpose_label": row.purpose_label,
        "status": row.status,
        "property_id": row.property_id,
        "address": row.address,
        "tenancy_id": row.tenancy_id,
        "planned_on": row.planned_on,
        "time_from": row.time_from,
        "time_to": row.time_to,
        "latest_version": row.latest_version,
        "tenant_response": _response(row),
        "bucket_flags": _flags(row, level, today),
        "last_activity_at": row.last_activity_at,
        "purged": row.purged_at is not None,
    }


def _row_level(ctx: Ctx, row: repo.InspectionRow, landlord_of_props: set[UUID]) -> Level:
    if ctx.has("inspections.manage"):
        return "manage"
    return "landlord" if row.property_id in landlord_of_props else "tenant"


async def _landlord_properties(ctx: Ctx) -> set[UUID]:
    if ctx.has("inspections.manage"):
        return set()
    return set((await ctx.db.execute(landlord_of(ctx))).scalars())


def _bucket_filter(ctx: Ctx, stmt: Select[Any], bucket: str, today: date) -> Select[Any]:
    has_draft = exists().where(InspectionDraft.inspection_id == Inspection.id)
    scheduled = and_(Inspection.status == "scheduled", Inspection.purged_at.is_(None))
    if bucket == "upcoming":
        return stmt.where(
            scheduled,
            Inspection.planned_on >= today,
            Inspection.planned_on <= plans.upcoming_until(today),
        )
    if bucket == "overdue":
        return stmt.where(scheduled, Inspection.planned_on < today, not_(has_draft))
    if bucket == "awaiting_report":
        return stmt.where(scheduled, Inspection.planned_on < today, has_draft)
    if bucket == "requests":
        return stmt.where(Inspection.status == "requested")
    # awaiting_acknowledgement: landlords and tenants only.
    if ctx.has("inspections.manage"):
        return stmt.where(false())
    landlord = Inspection.property_id.in_(landlord_of(ctx))
    latest_any = repo.latest_version(False)
    latest_shared = repo.latest_version(True)
    report = InspectionReport.inspection_id == Inspection.id

    def unacknowledged(version: Any) -> Any:
        acknowledged = exists().where(
            report,
            InspectionReport.version_no == version,
            InspectionAcknowledgement.report_id == InspectionReport.id,
            InspectionAcknowledgement.user_id == ctx.user_id,
        )
        return and_(version.is_not(None), not_(acknowledged))

    return stmt.where(
        Inspection.purged_at.is_(None),
        (landlord & unacknowledged(latest_any)) | (~landlord & unacknowledged(latest_shared)),
    )


async def list_inspections(
    ctx: Ctx,
    *,
    status: str | None,
    purpose: str | None,
    property_id: UUID | None,
    tenancy_id: UUID | None,
    bucket: str | None,
    limit: int,
    cursor: str | None,
) -> Page[InspectionListItem]:
    """Most recent activity first. A tenant's latest version counts shared versions only."""
    tenant_role = ctx.role_key == "tenant"
    stmt = repo.inspection_query(ctx.user_id, tenant_role)
    ids = visible_ids(ctx, KIND)
    if ids is not None:
        stmt = stmt.where(Inspection.id.in_(ids))
    if status is not None:
        stmt = stmt.where(Inspection.status == status)
    if purpose is not None:
        stmt = stmt.where(Inspection.purpose == purpose)
    if property_id is not None:
        stmt = stmt.where(Inspection.property_id == property_id)
    if tenancy_id is not None:
        stmt = stmt.where(Inspection.tenancy_id == tenancy_id)
    today = london_today()
    if bucket is not None:
        stmt = _bucket_filter(ctx, stmt, bucket, today)
    if cursor:
        at, last_id = decode_id_cursor(cursor)
        stmt = stmt.where(
            (Inspection.last_activity_at < at)
            | ((Inspection.last_activity_at == at) & (Inspection.id < last_id))
        )
    stmt = stmt.order_by(Inspection.last_activity_at.desc(), Inspection.id.desc()).limit(limit + 1)
    rows = await repo.list_inspections(ctx.db, stmt)
    more = len(rows) > limit
    rows = rows[:limit]
    landlord_props = await _landlord_properties(ctx)
    items = []
    for r in rows:
        level = _row_level(ctx, r, landlord_props)
        if level == "tenant" and not tenant_role:  # a landlord who is also a tenant elsewhere
            r = await repo.get_inspection(ctx.db, r.id, ctx.user_id, True) or r
        items.append(InspectionListItem(**_item(r, level, today)))
    next_cursor = encode_cursor(rows[-1].last_activity_at, str(rows[-1].id)) if more else None
    return Page[InspectionListItem](items=items, next_cursor=next_cursor)


async def _count(ctx: Ctx, bucket: str, today: date, scope: Any = None) -> int:
    stmt = select(func.count()).select_from(Inspection)
    ids = visible_ids(ctx, KIND)
    if ids is not None:
        stmt = stmt.where(Inspection.id.in_(ids))
    if scope is not None:
        stmt = stmt.where(scope)
    stmt = _bucket_filter(ctx, stmt, bucket, today)
    found: int = (await ctx.db.execute(stmt)).scalar_one()
    return found


async def _due_count(ctx: Ctx, today: date) -> int:
    stmt = (
        select(func.count())
        .select_from(InspectionPlan)
        .join(Property, Property.id == InspectionPlan.property_id)
        .where(plans.overdue_plan(today), Property.archived_at.is_(None))
    )
    if not ctx.has("inspections.manage"):
        stmt = stmt.where(InspectionPlan.property_id.in_(landlord_of(ctx)))
    found: int = (await ctx.db.execute(stmt)).scalar_one()
    return found


async def summary(ctx: Ctx) -> InspectionSummaryOut:
    """Counts per bucket for the caller (spec 7.6). Tenants get upcoming visits, reports to
    acknowledge and visits their household has not replied to."""
    today = london_today()
    upcoming = await _count(ctx, "upcoming", today)
    if ctx.has("inspections.manage"):
        return InspectionSummaryOut(
            upcoming=upcoming,
            overdue=await _count(ctx, "overdue", today) + await _due_count(ctx, today),
            awaiting_report=await _count(ctx, "awaiting_report", today),
            requests=await _count(ctx, "requests", today),
            awaiting_acknowledgement=None,
            replies_outstanding=None,
        )
    acknowledge = await _count(ctx, "awaiting_acknowledgement", today)
    if ctx.role_key == "tenant":
        replied = exists().where(
            InspectionUpdate.inspection_id == Inspection.id,
            InspectionUpdate.kind == "response",
            InspectionUpdate.created_at > repo.last_proposed(),
        )
        outstanding = (
            select(func.count())
            .select_from(Inspection)
            .where(
                Inspection.tenancy_id.in_(tenant_of(ctx)),
                Inspection.status == "scheduled",
                Inspection.planned_on >= today,
                not_(replied),
            )
        )
        return InspectionSummaryOut(
            upcoming=upcoming,
            overdue=None,
            awaiting_report=None,
            requests=None,
            awaiting_acknowledgement=acknowledge,
            replies_outstanding=(await ctx.db.execute(outstanding)).scalar_one(),
        )
    own = Inspection.property_id.in_(landlord_of(ctx))
    return InspectionSummaryOut(
        upcoming=upcoming,
        overdue=await _count(ctx, "overdue", today, own) + await _due_count(ctx, today),
        awaiting_report=None,
        requests=await _count(ctx, "requests", today, own),
        awaiting_acknowledgement=acknowledge,
        replies_outstanding=None,
    )


async def build_out(ctx: Ctx, row: repo.InspectionRow, level: Level) -> InspectionOut:
    today = london_today()
    people = await load_people(ctx, row.property_id, {row.requested_by, row.scheduled_by})
    live = row.purged_at is None
    manage = level == "manage"
    request = None
    if level != "tenant" and row.requested_by is not None:
        request = RequestOut(
            requested_by_name=people.name(row.requested_by),
            requested_by_me=row.requested_by == ctx.user_id,
            preferred_on=row.preferred_on,
            note=row.request_note,
        )
    scheduled_by = None
    if row.scheduled_by is not None:
        scheduled_by = managing_label(ctx) if level == "tenant" else people.name(row.scheduled_by)
    # Tenants see a cancellation reason; the reasons for a decline and for a visit that did
    # not go ahead are for the managing side and landlords (spec 6.3).
    closed_reason = row.closed_reason
    if level == "tenant" and row.status != "cancelled":
        closed_reason = ""
    tenant_ok = (
        level == "tenant" and ctx.has("inspections.respond") and row.tenancy_status == "active"
    )
    if manage or level == "landlord":
        can_comment = live and (manage or ctx.has("inspections.respond"))
    else:
        can_comment = (
            live and tenant_ok and row.tenant_comments_enabled and row.latest_version is not None
        )
    unshared = row.latest_version is not None and (row.latest_shared or 0) < row.latest_version
    return InspectionOut(
        **_item(row, level, today),
        level=level,
        tenancy_status=row.tenancy_status,
        notice_message=row.notice_message,
        request=request,
        tenant_response_at=row.response_at,
        tenant_response_note=row.response_note or "",
        scheduled_by_label=scheduled_by,
        tenant_comments_enabled=row.tenant_comments_enabled,
        completed_at=row.completed_at,
        closed_reason=closed_reason,
        has_draft=row.has_draft if manage else None,
        can_schedule=live and manage and row.status in ("requested", "scheduled"),
        can_cancel=live and manage and row.status == "scheduled",
        can_decline=live and manage and row.status == "requested",
        can_mark_missed=(
            live
            and manage
            and row.status == "scheduled"
            and row.planned_on is not None
            and row.planned_on <= today
        ),
        can_reply=(
            live
            and tenant_ok
            and row.status == "scheduled"
            and row.planned_on is not None
            and row.planned_on >= today
        ),
        can_edit_report=live and manage and row.status in ("scheduled", "completed"),
        can_comment=can_comment,
        can_share=live and manage and row.tenancy_id is not None and unshared,
        purged_at=row.purged_at,
        created_at=row.created_at,
    )


async def get_inspection(ctx: Ctx, inspection_id: UUID) -> InspectionOut:
    row, level = await visible_row(ctx, inspection_id)
    return await build_out(ctx, row, level)


def _update_out(ctx: Ctx, u: repo.UpdateRow, level: Level, people: People) -> InspectionUpdateOut:
    label = people.label(u.author_user_id)
    name = people.name(u.author_user_id)
    if level == "tenant" and label in ("Agent", "Owner"):
        name = label  # staff names are not shown to tenants (D24)
    return InspectionUpdateOut(
        id=u.id,
        kind=u.kind,
        visibility=None if level == "tenant" else u.visibility,
        author=CasePersonOut(name=name, role_label=label, is_me=u.author_user_id == ctx.user_id),
        planned_on=u.planned_on,
        time_from=u.time_from,
        time_to=u.time_to,
        response=u.response,
        report_version=u.report_version,
        comments_enabled=u.comments_enabled,
        follow_up_id=u.follow_up_id,
        issue_reference=(
            format_reference("issue", u.issue_reference_no) if u.issue_reference_no else None
        ),
        body="" if u.blanked_at else u.body,
        blanked=u.blanked_at is not None,
        created_at=u.created_at,
    )


async def update_outs(
    ctx: Ctx, property_id: UUID, level: Level, updates: list[repo.UpdateRow]
) -> list[InspectionUpdateOut]:
    people = await load_people(ctx, property_id, {u.author_user_id for u in updates})
    return [_update_out(ctx, u, level, people) for u in updates]


async def list_updates(
    ctx: Ctx, inspection_id: UUID, *, cursor: str | None, limit: int
) -> Page[InspectionUpdateOut]:
    """The timeline, oldest first; tenants get `everyone` entries only (spec 6.3)."""
    row, level = await visible_row(ctx, inspection_id)
    after = decode_id_cursor(cursor) if cursor else None
    updates = await repo.list_updates(
        ctx.db, inspection_id, everyone_only=level == "tenant", after=after, limit=limit
    )
    more = len(updates) > limit
    updates = updates[:limit]
    items = await update_outs(ctx, row.property_id, level, updates)
    next_cursor = encode_cursor(updates[-1].created_at, str(updates[-1].id)) if more else None
    return Page[InspectionUpdateOut](items=items, next_cursor=next_cursor)


async def update_out(ctx: Ctx, inspection_id: UUID, update_id: UUID) -> InspectionUpdateOut:
    row, level = await visible_row(ctx, inspection_id)
    update = await repo.get_update(ctx.db, update_id)
    return (await update_outs(ctx, row.property_id, level, [update]))[0]


# ---- Writing (spec 7.2) ----


def _check_purpose(purpose: str, label: str) -> str:
    if purpose not in PURPOSES:
        raise invalid("purpose", CHOOSE_PURPOSE, purpose)
    clean = label.strip()
    if purpose == "other":
        if not 1 <= len(clean) <= MAX_LABEL:
            raise invalid("purpose_label", LABEL_MESSAGE, None)
        return clean
    return ""


def _check_visit(
    planned_on: date | None, time_from: time | None, time_to: time | None, message: str
) -> tuple[date, str]:
    if planned_on is None:
        raise invalid("planned_on", CHOOSE_DATE, None)
    if (time_from is None) != (time_to is None) or (
        time_from is not None and time_to is not None and time_to <= time_from
    ):
        raise invalid("time_to", WINDOW_MESSAGE, None)
    clean = message.strip()
    if len(clean) > MAX_MESSAGE:
        raise invalid("notice_message", MESSAGE_TOO_LONG, None)
    return planned_on, clean


def _check_reason(reason: str, *, required: bool) -> str:
    clean = reason.strip()
    if len(clean) > MAX_NOTE:
        raise invalid("reason", NOTE_TOO_LONG, None)
    if required and not clean:
        raise invalid("reason", GIVE_REASON, None)
    return clean


async def _target(
    ctx: Ctx, property_id: UUID, tenancy_id: UUID | None, purpose: str, manage: bool
) -> None:
    """Spec 6.2 and D1: 404 for a property or tenancy the caller cannot see, 403 when they may
    not arrange an inspection there, 409 for an archived property, a tenancy that is not active
    or a second open check-in or check-out. Locks the property, then the tenancy."""
    await require_resource(ctx, "property", property_id)
    if not manage and not await repo.is_landlord_of(ctx.db, property_id, ctx.user_id):
        await refuse(ctx, "inspection.request", "property", property_id, CANNOT_ARRANGE)
    if tenancy_id is not None:
        await require_resource(ctx, "tenancy", tenancy_id)
        if await repo.tenancy_property(ctx.db, tenancy_id) != property_id:
            raise NotFound("tenancy not found")
    elif purpose in MOVE_PURPOSES:
        raise invalid("tenancy_id", NEEDS_ACTIVE, None)
    if await repo.lock_property(ctx.db, property_id):
        raise Conflict(ARCHIVED)
    if tenancy_id is None:
        return
    move = purpose in MOVE_PURPOSES
    if await repo.lock_tenancy(ctx.db, tenancy_id, exclusive=move) != "active":
        raise Conflict(NEEDS_ACTIVE)
    if move and await repo.open_move(ctx.db, tenancy_id, purpose):
        raise Conflict(f"This tenancy already has an open {MOVE_LABELS[purpose]} inspection")


async def create_inspection(ctx: Ctx, body: InspectionIn) -> tuple[UUID, bool]:
    """One transaction: reference number, insert, the first timeline entry, audit. Returns the
    id and whether a visit was proposed to the tenants (today or later). The caller notifies,
    commits and counts the rate limit."""
    label = _check_purpose(body.purpose, body.purpose_label)
    manage = ctx.has("inspections.manage")
    comments = body.tenant_comments_enabled
    if comments is None:
        comments = body.purpose in MOVE_PURPOSES
    today = london_today()
    if manage:
        planned_on, message = _check_visit(
            body.planned_on, body.time_from, body.time_to, body.notice_message
        )
    else:
        note = body.request_note.strip()
        if len(note) > MAX_NOTE:
            raise invalid("request_note", NOTE_TOO_LONG, None)
    await _target(ctx, body.property_id, body.tenancy_id, body.purpose, manage)
    number = await next_reference(ctx.db, ctx.agency_id, KIND)
    values: dict[str, Any] = {
        "agency_id": ctx.agency_id,
        "reference_no": number,
        "property_id": body.property_id,
        "tenancy_id": body.tenancy_id,
        "purpose": body.purpose,
        "purpose_label": label,
        "tenant_comments_enabled": comments,
        "created_by": ctx.user_id,
    }
    if manage:
        past = planned_on < today
        values |= {
            "status": "scheduled",
            "planned_on": planned_on,
            "time_from": body.time_from,
            "time_to": body.time_to,
            # A visit that already took place is recorded without a notice (spec 7.2).
            "notice_message": "" if past else message,
            "scheduled_by": ctx.user_id,
        }
    else:
        past = False
        values |= {
            "status": "requested",
            "requested_by": ctx.user_id,
            "preferred_on": body.preferred_on,
            "request_note": note,
        }
    inspection_id = await repo.insert_inspection(ctx.db, values)
    first: dict[str, Any] = {
        "agency_id": ctx.agency_id,
        "inspection_id": inspection_id,
        "author_user_id": ctx.user_id,
    }
    if manage:
        first |= {
            "kind": "scheduled",
            "visibility": "everyone",
            "planned_on": body.planned_on,
            "time_from": body.time_from,
            "time_to": body.time_to,
        }
    else:
        first |= {"kind": "requested", "visibility": "landlords"}
    await repo.insert_update(ctx.db, first)
    await _audit(
        ctx,
        "inspection.schedule" if manage else "inspection.request",
        inspection_id,
        property_id=str(body.property_id),
        tenancy_id=str(body.tenancy_id) if body.tenancy_id else None,
        purpose=body.purpose,
        planned_on=body.planned_on.isoformat() if manage and body.planned_on else None,
        past_visit=past,
    )
    return inspection_id, manage and not past


async def _lock(ctx: Ctx, row: repo.InspectionRow) -> tuple[str, str | None, date | None]:
    """Lock property, tenancy, inspection (in that order) and re-read the inspection's status,
    its tenancy's status and the planned date. Refuses a purged inspection."""
    await repo.lock_property(ctx.db, row.property_id)
    tenancy_status = (
        await repo.lock_tenancy(ctx.db, row.tenancy_id) if row.tenancy_id is not None else None
    )
    status, purged, planned_on = await repo.lock_inspection(ctx.db, row.id)
    if purged:  # a purged inspection is a frozen record
        raise Conflict(GONE)
    return status, tenancy_status, planned_on


async def schedule(ctx: Ctx, inspection_id: UUID, body: ScheduleIn) -> tuple[str, bool]:
    """Schedule a request, or reschedule a scheduled visit. Returns the timeline kind and
    whether the visit is today or later (notified)."""
    row, _ = await visible_row(ctx, inspection_id)
    planned_on, message = _check_visit(
        body.planned_on, body.time_from, body.time_to, body.notice_message
    )
    status, tenancy_status, _ = await _lock(ctx, row)
    if status not in ("requested", "scheduled"):
        raise status_conflict(status)
    if row.property_archived:
        raise Conflict(ARCHIVED)
    if row.tenancy_id is not None and tenancy_status != "active":
        raise Conflict(NEEDS_ACTIVE)
    kind = "scheduled" if status == "requested" else "rescheduled"
    await repo.set_inspection(
        ctx.db,
        row.id,
        {
            "status": "scheduled",
            "planned_on": planned_on,
            "time_from": body.time_from,
            "time_to": body.time_to,
            "notice_message": message,
            "scheduled_by": ctx.user_id,
        },
    )
    await repo.insert_update(
        ctx.db,
        {
            "agency_id": ctx.agency_id,
            "inspection_id": row.id,
            "author_user_id": ctx.user_id,
            "kind": kind,
            "visibility": "everyone",
            "planned_on": planned_on,
            "time_from": body.time_from,
            "time_to": body.time_to,
        },
    )
    past = planned_on < london_today()
    await _audit(
        ctx,
        "inspection.schedule" if kind == "scheduled" else "inspection.reschedule",
        row.id,
        property_id=str(row.property_id),
        tenancy_id=str(row.tenancy_id) if row.tenancy_id else None,
        purpose=row.purpose,
        planned_on=planned_on.isoformat(),
        past_visit=past,
    )
    return kind, not past


async def _close(
    ctx: Ctx,
    inspection_id: UUID,
    *,
    allowed_from: str,
    to_status: str,
    kind: str,
    visibility: str,
    reason: str,
    action: str,
    planned_check: bool = False,
) -> str:
    row, _ = await visible_row(ctx, inspection_id)
    status, _, planned_on = await _lock(ctx, row)
    if status != allowed_from:
        raise status_conflict(status)
    if planned_check and (planned_on is None or planned_on > london_today()):
        raise Conflict(NOT_REACHED)
    await repo.set_inspection(ctx.db, row.id, {"status": to_status, "closed_reason": reason})
    await repo.insert_update(
        ctx.db,
        {
            "agency_id": ctx.agency_id,
            "inspection_id": row.id,
            "author_user_id": ctx.user_id,
            "kind": kind,
            "visibility": visibility,
            "body": reason,
        },
    )
    await _audit(ctx, action, row.id, from_status=status)
    return status


async def cancel(ctx: Ctx, inspection_id: UUID, body: ReasonIn) -> None:
    """A scheduled visit is cancelled; the reason is shown to everyone who can see it."""
    await _close(
        ctx,
        inspection_id,
        allowed_from="scheduled",
        to_status="cancelled",
        kind="cancelled",
        visibility="everyone",
        reason=_check_reason(body.reason, required=False),
        action="inspection.cancel",
    )


async def decline(ctx: Ctx, inspection_id: UUID, body: ReasonIn) -> None:
    """A request is declined (status `cancelled`); tenants never see it."""
    await _close(
        ctx,
        inspection_id,
        allowed_from="requested",
        to_status="cancelled",
        kind="declined",
        visibility="landlords",
        reason=_check_reason(body.reason, required=True),
        action="inspection.decline",
    )


async def missed(ctx: Ctx, inspection_id: UUID, body: ReasonIn) -> None:
    """The visit did not go ahead (from its planned date); the reason is not for tenants."""
    await _close(
        ctx,
        inspection_id,
        allowed_from="scheduled",
        to_status="missed",
        kind="missed",
        visibility="landlords",
        reason=_check_reason(body.reason, required=True),
        action="inspection.missed",
        planned_check=True,
    )


async def respond(ctx: Ctx, inspection_id: UUID, body: ResponseIn) -> UUID:
    """A tenant of the tenancy replies to a proposed visit (D8). The reply changes nothing by
    itself. A note is kept only for "Ask for another time"."""
    row, level = await visible_row(ctx, inspection_id)
    if level != "tenant":
        await refuse(ctx, "inspection.reply", KIND, row.id, CANNOT_RESPOND)
    note = body.note.strip()
    if body.response == "another_time":
        if not note:
            raise invalid("note", ANOTHER_TIME_NOTE, None)
        if len(note) > MAX_MESSAGE:
            raise invalid("note", MESSAGE_TOO_LONG, None)
    else:
        note = ""
    status, tenancy_status, planned_on = await _lock(ctx, row)
    if tenancy_status != "active":
        raise Conflict(NOT_ACTIVE)
    if status != "scheduled":
        raise status_conflict(status)
    if planned_on is None or planned_on < london_today():
        raise Conflict(PASSED)
    await repo.set_inspection(ctx.db, row.id, {})
    update_id = await repo.insert_update(
        ctx.db,
        {
            "agency_id": ctx.agency_id,
            "inspection_id": row.id,
            "author_user_id": ctx.user_id,
            "kind": "response",
            "visibility": "everyone",
            "response": body.response,
            "body": note,
        },
    )
    await _audit(ctx, "inspection.reply", row.id, response=body.response)
    return update_id


async def patch(ctx: Ctx, inspection_id: UUID, body: InspectionPatchIn) -> None:
    """The tenant comments switch (D14). An unchanged value writes nothing."""
    row, _ = await visible_row(ctx, inspection_id)
    status, _, _ = await _lock(ctx, row)
    if status in ("cancelled", "missed"):
        raise status_conflict(status)
    current = (
        await ctx.db.execute(
            select(Inspection.tenant_comments_enabled).where(Inspection.id == row.id)
        )
    ).scalar_one()
    if current == body.tenant_comments_enabled:
        return
    await repo.set_inspection(
        ctx.db, row.id, {"tenant_comments_enabled": body.tenant_comments_enabled}
    )
    await repo.insert_update(
        ctx.db,
        {
            "agency_id": ctx.agency_id,
            "inspection_id": row.id,
            "author_user_id": ctx.user_id,
            "kind": "comments_setting",
            "visibility": "everyone",
            "comments_enabled": body.tenant_comments_enabled,
        },
    )
    await _audit(ctx, "inspection.comments_setting", row.id, enabled=body.tenant_comments_enabled)
````

Diff for `backend/app/main.py`:

````diff
diff --git a/backend/app/main.py b/backend/app/main.py
index 7f390ba..06b1fc7 100644
--- a/backend/app/main.py
+++ b/backend/app/main.py
@@ -34,6 +34,7 @@ from app.core.redis import build_redis
 from app.core.scanning import build_scanner
 from app.evidence.router import router as evidence_router
 from app.inspections.resolver import InspectionResolver
+from app.inspections.router import router as inspections_router
 from app.issues.resolver import IssueResolver
 from app.issues.router import router as issues_router
 from app.listings.public_router import router as public_listings_router
@@ -156,6 +157,7 @@ def create_app(
     register_resolver("issue", IssueResolver())
     register_resolver("complaint", ComplaintResolver())
     # Inspections (spec 8b): their evidence files use the same router.
+    app.include_router(inspections_router)
     register_resolver("inspection", InspectionResolver())
     app.include_router(evidence_router)
     app.include_router(people_router)
````

- [ ] **Step 4: Run the tests and the gate**

```bash
cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest -q --deselect tests/integration/test_deps.py::test_rotated_token_is_saved_even_if_the_request_is_cancelled
```

Expected: the full backend suite passes (1,480 tests in the verified build).

- [ ] **Step 5: Commit**

```bash
git add backend/app/cases/limits.py backend/app/inspections/models.py backend/app/inspections/plans.py backend/app/inspections/repository.py backend/app/inspections/resolver.py backend/app/inspections/router.py backend/app/inspections/schemas.py backend/app/inspections/service.py backend/app/main.py backend/tests/integration/test_inspections_api.py backend/tests/isolation/test_isolation_matrix.py
git commit -m "feat(inspections): plans, requests, scheduling, replies, lists and timelines" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```

### Task B-4: Drafts, photos, published versions, sharing, acknowledgements, comments and follow-ups

Spec section 7 (reports). One draft per inspection saved by revision (409 on a stale revision; starter rooms at revision 0), content validation and limits (40 rooms, 30 observations and 30 photos a room, 10 photos an observation, 10 meters; ids unique), start from the previous report (names, optionally conditions and notes, never photos), photo presign and attach, publication (rooms, conditions, date; sequential versions; change note from version 2; `observations_new`; follow-ups once per flagged observation; first publication completes the inspection and recomputes the plan), share once, acknowledge (repeat keeps the first time), comments per D14 (switch and audience) and follow-ups (list, done once). Draft saves and attaches lock the inspection row. The matrix gains a shared version, a flagged observation and a follow-up in the world.

**Files:**

- Create: `backend/app/inspections/content.py`
- Create: `backend/app/inspections/reports.py`
- Modify: `backend/app/inspections/router.py`
- Modify: `backend/app/inspections/schemas.py`
- Create: `backend/tests/integration/test_inspection_reports_api.py`
- Modify: `backend/tests/isolation/test_isolation_matrix.py`

**Interfaces:**

- `app.inspections.content`: `ObservationIn`, `RoomIn`, `MeterIn`, `ContentIn`, `clean(content)`, `check_text(attendees, summary)`, `file_ids(content)`, `check_publishable(content)`, `observation_ids(content)`, `find_observation`, `starter_content()`.
- `app.inspections.reports`: `get_draft`, `save_draft`, `start_from_previous`, `presign`, `attach`, `publish -> (version, shared)`, `list_reports`, `get_report`, `share`, `acknowledge -> (at, first)`, `comment -> (update_id, level, visibility)`, `list_follow_ups`, `inspection_follow_ups`, `follow_up_out`, `mark_done`.
- `app.inspections.schemas`: `DraftIn`, `StartFromPreviousIn`, `DraftOut`, `InspectionFilesIn`, `PublishIn`, `AcknowledgementOut`, `AcknowledgedOut`, `ReportListItem`, `ReportOut`, `CommentIn`, `FollowUpIssueOut`, `FollowUpOut`, `FollowUpDoneIn`.

- [ ] **Step 1: Write the tests**

New file `backend/tests/integration/test_inspection_reports_api.py`:

````python
import json
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.inspections.plans import add_months
from app.viewings.rules import london_today
from tests.factories import (
    audit_rows,
    create_evidence,
    create_inspection,
    create_inspection_plan,
    create_inspection_report,
    observation,
    room,
)
from tests.fakes import FakeIdentityProvider
from tests.integration.test_conversations_api import _exec, _world
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
TODAY = london_today()
CHANGED = "This draft was changed by someone else. Reload to see the latest version."
NOT_USABLE = "One of the photos cannot be used. Remove it and try again."


async def _setup(
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    engine: AsyncEngine,
    **kw: Any,
) -> dict[str, Any]:
    w = await _world(issuer, idp, engine)
    w["inspection"] = await create_inspection(
        engine,
        w["agency"],
        w["property"],
        w["staff_user"],
        tenancy_id=w["tenancy"],
        planned_on=TODAY - timedelta(days=1),
        **kw,
    )
    w["url"] = f"/api/v1/inspections/{w['inspection']}"
    return w


async def _photo(engine: AsyncEngine, w: dict[str, Any], **kw: Any) -> UUID:
    return await create_evidence(
        engine,
        w["agency"],
        w["property"],
        w["staff_user"],
        subject_type="inspection",
        inspection_id=kw.pop("inspection_id", w["inspection"]),
        **kw,
    )


def draft(revision: int, rooms: list[Any] | None = None, **extra: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "revision": revision,
        "conducted_on": (TODAY - timedelta(days=1)).isoformat(),
        "attendees": " Sam Staff, Tom Tenant ",
        "tenant_present": "yes",
        "summary": "Generally tidy.",
        "content": {"rooms": rooms if rooms is not None else [room()], "meters": []},
    }
    return body | extra


async def _save(client: AsyncClient, w: dict[str, Any], body: dict[str, Any]) -> Any:
    r = await client.put(f"{w['url']}/draft", headers=w["staff"], json=body)
    assert r.status_code == 200, r.text
    return r.json()


async def _publish(client: AsyncClient, w: dict[str, Any], **body: Any) -> Any:
    r = await client.post(f"{w['url']}/reports", headers=w["staff"], json=body)
    assert r.status_code == 201, r.text
    return r.json()


async def test_the_draft_starts_from_the_starter_rooms_and_saves_by_revision(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _setup(issuer, idp, migrator_engine)
    r = await client.get(f"{w['url']}/draft", headers=w["staff"])
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["revision"] == 0 and out["next_version"] == 1
    assert [room["name"] for room in out["content"]["rooms"]] == [
        "Entrance and hallway",
        "Living room",
        "Kitchen",
        "Bathroom",
        "Bedroom 1",
        "Outside areas",
    ]
    assert out["can_start_from_previous"] is False and out["files"] == []
    detail = (await client.get(w["url"], headers=w["staff"])).json()
    assert detail["has_draft"] is False  # opening the editor stores nothing
    assert detail["bucket_flags"] == ["overdue"]
    saved = await _save(client, w, draft(0))
    assert saved["revision"] == 1 and saved["attendees"] == "Sam Staff, Tom Tenant"
    assert saved["updated_by_name"]
    detail = (await client.get(w["url"], headers=w["staff"])).json()
    assert detail["has_draft"] is True and detail["bucket_flags"] == ["awaiting_report"]
    for stale in (0, 2):
        r = await client.put(f"{w['url']}/draft", headers=w["staff"], json=draft(stale))
        assert r.status_code == 409 and r.json()["detail"] == CHANGED
    assert (await _save(client, w, draft(1)))["revision"] == 2
    audits = await audit_rows(migrator_engine, w["agency"], "inspection.draft_save")
    assert [a["metadata"] for a in audits] == [
        {"revision": 1, "file_count": 0},
        {"revision": 2, "file_count": 0},
    ]
    for headers in (w["landlord_h"], w["tenant_h"]):
        assert (await client.get(f"{w['url']}/draft", headers=headers)).status_code == 403
        r = await client.put(f"{w['url']}/draft", headers=headers, json=draft(2))
        assert r.status_code == 403
    requested = await create_inspection(
        migrator_engine,
        w["agency"],
        w["property"],
        w["staff_user"],
        status="requested",
        requested_by=w["landlord"],
    )
    r = await client.put(
        f"/api/v1/inspections/{requested}/draft", headers=w["staff"], json=draft(0)
    )
    assert r.status_code == 409
    assert r.json()["detail"] == "This inspection is requested, so this cannot be done"


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (
            {"rooms": [room(f"Room {i}") for i in range(41)]},
            "This report has reached the limit of 40 rooms",
        ),
        (
            {"rooms": [room(observations=[observation() for _ in range(31)])]},
            "This report has reached the limit of 30 observations in a room",
        ),
        (
            {"rooms": [room(photo_ids=[uuid4() for _ in range(31)])]},
            "This report has reached the limit of 30 photos in a room",
        ),
        (
            {"rooms": [room(observations=[observation(photo_ids=[uuid4() for _ in range(11)])])]},
            "This report has reached the limit of 10 photos for an observation",
        ),
        ({"rooms": [room("  ")]}, "Enter a room name of up to 80 characters"),
        ({"rooms": [room("x" * 81)]}, "Enter a room name of up to 80 characters"),
        (
            {"rooms": [room(observations=[observation("x" * 1001)])]},
            "Describe the observation in up to 1,000 characters",
        ),
        (
            {"rooms": [room(observations=[observation(" ")])]},
            "Describe the observation in up to 1,000 characters",
        ),
        (
            {"rooms": [room(room_id=UUID(int=1)), room(room_id=UUID(int=1))]},
            "Each room, observation and meter needs its own id",
        ),
        ({"rooms": [room() | {"notes": "x" * 2001}]}, "Enter up to 2,000 characters"),
        (
            {"meters": [{"id": str(uuid4()), "type": "gas", "reading": "12a"}]},
            "Enter the reading as digits, for example 012345.6",
        ),
        (
            {"meters": [{"id": str(uuid4()), "type": "gas", "reading": "1"} for _ in range(11)]},
            "This report has reached the limit of 10 meter readings",
        ),
        ({"attendees": "x" * 501}, "Enter up to 500 characters"),
        ({"summary": "x" * 5001}, "Enter up to 5,000 characters"),
    ],
)
async def test_draft_content_is_checked_against_the_limits(
    change: dict[str, Any],
    message: str,
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    w = await _setup(issuer, idp, migrator_engine)
    body = draft(0)
    for key in ("rooms", "meters"):
        if key in change:
            body["content"][key] = change[key]
    body |= {k: v for k, v in change.items() if k not in ("rooms", "meters")}
    r = await client.put(f"{w['url']}/draft", headers=w["staff"], json=body)
    assert r.status_code == 422, r.text
    assert r.json()["errors"][0]["msg"] == message


async def test_photos_are_attached_to_the_inspection_and_referenced_by_the_draft(
    app: FastAPI,
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    w = await _setup(issuer, idp, migrator_engine)
    r = await client.post(
        f"{w['url']}/files/presign",
        headers=w["staff"],
        json={"filename": "hall.jpg", "size_bytes": 2000},
    )
    assert r.status_code == 200, r.text
    binding = json.loads(await app.state.redis.get(f"evidence-upload:{r.json()['file_id']}"))
    assert binding["subject_type"] == "inspection"
    assert binding["record_id"] == str(w["inspection"])
    captured = datetime(2026, 12, 1, 9, 30, tzinfo=UTC)
    staged = [
        await _photo(migrator_engine, w, inspection_id=None, captured_at=captured) for _ in range(3)
    ]
    r = await client.post(
        f"{w['url']}/files", headers=w["staff"], json={"file_ids": [str(f) for f in staged]}
    )
    assert r.status_code == 200, r.text
    assert [f["id"] for f in r.json()] == [str(f) for f in staged]
    assert r.json()[0]["captured_at"] == "2026-12-01T09:30:00Z"
    too_many = [str(uuid4()) for _ in range(11)]
    r = await client.post(f"{w['url']}/files", headers=w["staff"], json={"file_ids": too_many})
    assert r.status_code == 422
    assert r.json()["errors"][0]["msg"] == "You can add up to 10 files at a time"
    monkeypatch.setattr(app.state.settings, "inspection_max_files", 3)
    extra = await _photo(migrator_engine, w, inspection_id=None)
    r = await client.post(f"{w['url']}/files", headers=w["staff"], json={"file_ids": [str(extra)]})
    assert r.status_code == 422
    assert (
        r.json()["errors"][0]["msg"]
        == "This inspection already has the maximum of 3 photos and files"
    )
    monkeypatch.setattr(app.state.settings, "inspection_max_files", 200)

    pending = await _photo(migrator_engine, w, scan_status="pending")
    body = draft(
        0, [room(photo_ids=[staged[0], pending], observations=[observation(photo_ids=[staged[1]])])]
    )
    body["content"]["meters"] = [
        {
            "id": str(uuid4()),
            "type": "electricity",
            "reading": "012345.6",
            "photo_id": str(staged[2]),
        }
    ]
    saved = await _save(client, w, body)
    assert {f["id"] for f in saved["files"]} == {str(f) for f in [*staged, pending]}
    async with migrator_engine.connect() as conn:
        await conn.execute(
            text("SELECT set_config('app.agency_id', :a, false)"), {"a": str(w["agency"])}
        )
        stored = (
            await conn.execute(
                text("SELECT file_ids FROM inspection_drafts WHERE inspection_id = :i"),
                {"i": w["inspection"]},
            )
        ).scalar_one()
    assert stored == [staged[0], pending, staged[1], staged[2]]
    assert (await audit_rows(migrator_engine, w["agency"], "inspection.draft_save"))[0][
        "metadata"
    ] == {"revision": 1, "file_count": 4}

    other = await create_inspection(migrator_engine, w["agency"], w["property"], w["staff_user"])
    elsewhere = await _photo(migrator_engine, w, inspection_id=other)
    infected = await _photo(migrator_engine, w, scan_status="infected")
    unlinked = await _photo(migrator_engine, w, inspection_id=None)
    for bad in (elsewhere, infected, unlinked, uuid4()):
        r = await client.put(
            f"{w['url']}/draft", headers=w["staff"], json=draft(1, [room(photo_ids=[bad])])
        )
        assert r.status_code == 422 and r.json()["errors"][0]["msg"] == NOT_USABLE


async def test_publishing_stores_immutable_numbered_versions(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _setup(issuer, idp, migrator_engine)
    agency = w["agency"]
    await create_inspection_plan(
        migrator_engine,
        agency,
        w["property"],
        w["staff_user"],
        interval_months=3,
        starts_on=date(2026, 1, 1),
    )
    r = await client.post(f"{w['url']}/reports", headers=w["staff"], json={"revision": 0})
    assert r.status_code == 422
    assert r.json()["errors"][0]["msg"] == (
        "Enter the date the inspection was carried out (not in the future)"
    )
    leak = observation("Dripping tap", severity="attention", follow_up=True)
    note = observation("Fresh paint", severity="info")
    photo = await _photo(migrator_engine, w)
    checks = [
        (
            draft(0, [], conducted_on=None),
            "Enter the date the inspection was carried out (not in the future)",
        ),
        (
            draft(0, [], conducted_on=(TODAY + timedelta(days=1)).isoformat()),
            "Enter the date the inspection was carried out (not in the future)",
        ),
        (draft(0, []), "Add at least one room before publishing"),
        (draft(0, [room(condition=None)]), "Choose a condition for every room before publishing"),
    ]
    revision = 0
    for body, message in checks:
        body["revision"] = revision
        revision = (await _save(client, w, body))["revision"]
        r = await client.post(
            f"{w['url']}/reports", headers=w["staff"], json={"revision": revision}
        )
        assert r.status_code == 422 and r.json()["errors"][0]["msg"] == message
    meterless = draft(revision, [room(observations=[leak, note], photo_ids=[photo])])
    meterless["content"]["meters"] = [{"id": str(uuid4()), "type": "gas", "reading": ""}]
    revision = (await _save(client, w, meterless))["revision"]
    r = await client.post(f"{w['url']}/reports", headers=w["staff"], json={"revision": revision})
    assert r.json()["errors"][0]["msg"] == "Enter the reading as digits, for example 012345.6"
    revision = (
        await _save(
            client, w, draft(revision, [room(observations=[leak, note], photo_ids=[photo])])
        )
    )["revision"]
    r = await client.post(
        f"{w['url']}/reports", headers=w["staff"], json={"revision": revision - 1}
    )
    assert r.status_code == 409 and r.json()["detail"] == CHANGED

    v1 = await _publish(client, w, revision=revision, share_with_tenants=True)
    assert v1["version"] == 1 and v1["change_note"] == "" and v1["latest"] is True
    assert (v1["observations_total"], v1["observations_new"]) == (2, 2)
    assert v1["shared_with_tenants_at"] is not None and v1["can_share"] is False
    assert [f["id"] for f in v1["files"]] == [str(photo)]
    detail = (await client.get(w["url"], headers=w["staff"])).json()
    assert detail["status"] == "completed" and detail["completed_at"] is not None
    assert detail["latest_version"] == 1 and detail["has_draft"] is True  # the draft stays
    conducted = TODAY - timedelta(days=1)
    plan = (
        await client.get(f"/api/v1/properties/{w['property']}/inspection-plan", headers=w["staff"])
    ).json()
    assert plan["next_due_on"] == max(date(2026, 1, 1), add_months(conducted, 3)).isoformat()
    follow_ups = (await client.get(f"{w['url']}/follow-ups", headers=w["staff"])).json()
    assert [
        (f["observation_text"], f["severity"], f["raised_in_version"], f["in_latest_version"])
        for f in follow_ups
    ] == [("Dripping tap", "attention", 1, True)]
    audits = await audit_rows(migrator_engine, agency, "inspection.publish")
    assert audits[0]["metadata"] == {
        "version": 1,
        "shared": True,
        "observations_total": 2,
        "observations_new": 2,
        "follow_ups_created": 1,
    }
    assert "Dripping" not in str(audits)
    entries = (await client.get(f"{w['url']}/updates", headers=w["landlord_h"])).json()["items"]
    assert [(e["kind"], e["visibility"], e["report_version"]) for e in entries[-2:]] == [
        ("published", "landlords", 1),
        ("shared", "everyone", 1),
    ]

    # Version 2: needs "What changed"; counts only new observations; keeps old follow-ups.
    damp = observation("Damp patch", severity="urgent", follow_up=True)
    revision = (await _save(client, w, draft(revision, [room(observations=[note, damp])])))[
        "revision"
    ]
    r = await client.post(f"{w['url']}/reports", headers=w["staff"], json={"revision": revision})
    assert (
        r.status_code == 422 and r.json()["errors"][0]["msg"] == "Say what changed in this version"
    )
    r = await client.post(
        f"{w['url']}/reports",
        headers=w["staff"],
        json={"revision": revision, "change_note": "x" * 1001},
    )
    assert r.json()["errors"][0]["msg"] == "Enter up to 1,000 characters"
    v2 = await _publish(client, w, revision=revision, change_note=" Added the damp patch ")
    assert v2["version"] == 2 and v2["change_note"] == "Added the damp patch"
    assert (v2["observations_total"], v2["observations_new"]) == (2, 1)
    assert v2["shared_with_tenants_at"] is None  # not shared unless asked
    follow_ups = (await client.get(f"{w['url']}/follow-ups", headers=w["staff"])).json()
    assert [
        (f["observation_text"], f["raised_in_version"], f["in_latest_version"]) for f in follow_ups
    ] == [
        ("Dripping tap", 1, False),
        ("Damp patch", 2, True),
    ]
    v1_again = (await client.get(f"{w['url']}/reports/1", headers=w["staff"])).json()
    assert v1_again["latest"] is False and v1_again["observations_total"] == 2
    assert v1_again["content"]["rooms"][0]["observations"][0]["text"] == "Dripping tap"
    # A third publication of the same draft is another version (corrections never overwrite).
    v3 = await _publish(client, w, revision=revision, change_note="Same again")
    assert v3["version"] == 3 and v3["observations_new"] == 0
    assert len((await client.get(f"{w['url']}/follow-ups", headers=w["staff"])).json()) == 2


async def test_tenants_see_shared_versions_and_landlords_see_every_version(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _setup(issuer, idp, migrator_engine, status="completed")
    agency, staff = w["agency"], w["staff_user"]
    first, second = await _photo(migrator_engine, w), await _photo(migrator_engine, w)
    await create_inspection_report(
        migrator_engine, agency, w["inspection"], staff, file_ids=[first]
    )
    await create_inspection_report(
        migrator_engine, agency, w["inspection"], staff, version_no=2, file_ids=[second]
    )
    tenant = await client.get(f"{w['url']}/reports", headers=w["tenant_h"])
    assert tenant.status_code == 200 and tenant.json() == []
    r = await client.get(f"{w['url']}/reports/1", headers=w["tenant_h"])
    assert r.status_code == 404 and r.json()["detail"] == "report not found"
    landlord = (await client.get(f"{w['url']}/reports", headers=w["landlord_h"])).json()
    assert [v["version"] for v in landlord] == [2, 1]
    assert landlord[0]["published_by"] not in ("Agent", "")
    r = await client.post(f"{w['url']}/reports/1/share", headers=w["landlord_h"])
    assert r.status_code == 403
    r = await client.post(f"{w['url']}/reports/1/share", headers=w["staff"])
    assert r.status_code == 200 and r.json()["shared_with_tenants_at"] is not None
    r = await client.post(f"{w['url']}/reports/1/share", headers=w["staff"])
    assert r.status_code == 409
    assert r.json()["detail"] == "This report version is already shared with the tenants"
    assert (await client.post(f"{w['url']}/reports/9/share", headers=w["staff"])).status_code == 404
    tenant = (await client.get(f"{w['url']}/reports", headers=w["tenant_h"])).json()
    assert [(v["version"], v["published_by"]) for v in tenant] == [(1, "Agent")]
    out = (await client.get(f"{w['url']}/reports/1", headers=w["tenant_h"])).json()
    assert out["total_versions"] == 1 and out["latest"] is True and out["can_share"] is False
    assert [f["id"] for f in out["files"]] == [str(first)]
    entries = (await client.get(f"{w['url']}/updates", headers=w["tenant_h"])).json()["items"]
    assert [(e["kind"], e["report_version"]) for e in entries][-1] == ("shared", 1)
    assert (await audit_rows(migrator_engine, agency, "inspection.share"))[0]["metadata"] == {
        "version": 1
    }
    vacant = await create_inspection(
        migrator_engine, agency, w["property"], staff, status="completed"
    )
    await create_inspection_report(migrator_engine, agency, vacant, staff)
    r = await client.post(f"/api/v1/inspections/{vacant}/reports/1/share", headers=w["staff"])
    assert r.status_code == 409


async def test_acknowledgements_are_per_person_and_per_version(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _setup(issuer, idp, migrator_engine, status="completed")
    agency, staff = w["agency"], w["staff_user"]
    await create_inspection_report(migrator_engine, agency, w["inspection"], staff, shared=True)
    url = f"{w['url']}/reports/1/acknowledge"
    first = await client.post(url, headers=w["landlord_h"])
    assert first.status_code == 201, first.text
    again = await client.post(url, headers=w["landlord_h"])
    assert again.status_code == 200 and again.json() == first.json()
    r = await client.post(url, headers=w["tenant_h"])
    assert r.status_code == 201
    assert (await client.post(url, headers=w["staff"])).status_code == 403
    assert (await client.post(url, headers=w["other_tenant_h"])).status_code == 404
    staff_view = (await client.get(f"{w['url']}/reports/1", headers=w["staff"])).json()
    assert [(a["name"], a["role_label"]) for a in staff_view["acknowledgements"]] == [
        ("Lorna Landlord", "Landlord"),
        ("Tom Tenant", "Tenant"),
    ]
    tenant_view = (await client.get(f"{w['url']}/reports/1", headers=w["tenant_h"])).json()
    assert [a["name"] for a in tenant_view["acknowledgements"]] == ["Tom Tenant"]  # household
    assert tenant_view["my_acknowledgement"] is not None and tenant_view["can_acknowledge"] is False
    assert [
        a["metadata"] for a in await audit_rows(migrator_engine, agency, "inspection.acknowledge")
    ] == [
        {"version": 1},
        {"version": 1},
    ]
    # A new version needs a new acknowledgement; unshared versions are not the tenant's.
    await create_inspection_report(migrator_engine, agency, w["inspection"], staff, version_no=2)
    landlord = (await client.get(w["url"], headers=w["landlord_h"])).json()
    assert landlord["bucket_flags"] == ["awaiting_acknowledgement"]
    tenant = (await client.get(w["url"], headers=w["tenant_h"])).json()
    assert tenant["bucket_flags"] == [] and tenant["latest_version"] == 1
    r = await client.post(f"{w['url']}/reports/2/acknowledge", headers=w["tenant_h"])
    assert r.status_code == 404
    await _exec(
        migrator_engine,
        agency,
        "UPDATE inspection_reports SET shared_with_tenants_at = now(), shared_by = :u "
        "WHERE inspection_id = :i AND version_no = 2",
        u=staff,
        i=w["inspection"],
    )
    await _exec(
        migrator_engine,
        agency,
        "UPDATE tenancies SET status = 'ended', ended_on = start_date, end_reason = 'other' "
        "WHERE id = :t",
        t=w["tenancy"],
    )
    r = await client.post(f"{w['url']}/reports/2/acknowledge", headers=w["tenant_h"])
    assert r.status_code == 409
    assert r.json()["detail"] == "This tenancy is not active, so you cannot add to it"


async def test_comments_follow_the_audience_rules(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _setup(issuer, idp, migrator_engine, status="completed")
    agency, staff = w["agency"], w["staff_user"]
    url = f"{w['url']}/comments"
    r = await client.post(url, headers=w["staff"], json={"body": "For the landlord"})
    assert r.status_code == 201 and r.json()["visibility"] == "landlords"
    r = await client.post(url, headers=w["staff"], json={"body": "For all", "audience": "everyone"})
    assert r.json()["visibility"] == "everyone"
    r = await client.post(
        url, headers=w["landlord_h"], json={"body": "Cost?", "audience": "everyone"}
    )
    assert r.status_code == 201 and r.json()["visibility"] == "landlords"
    for body in ("  ", "x" * 2001):
        r = await client.post(url, headers=w["staff"], json={"body": body})
        assert r.status_code == 422
        assert r.json()["errors"][0]["msg"] == "Enter a comment of up to 2,000 characters"
    r = await client.post(url, headers=w["tenant_h"], json={"body": "Hello"})
    assert (
        r.status_code == 403 and r.json()["detail"] == "Comments are turned off for this inspection"
    )
    await client.patch(w["url"], headers=w["staff"], json={"tenant_comments_enabled": True})
    r = await client.post(url, headers=w["tenant_h"], json={"body": "Hello"})
    assert r.status_code == 403 and r.json()["detail"] == "You cannot respond to this inspection"
    await create_inspection_report(migrator_engine, agency, w["inspection"], staff)
    r = await client.post(url, headers=w["tenant_h"], json={"body": "Hello", "report_version": 1})
    assert r.status_code == 404  # not shared with them
    await create_inspection_report(
        migrator_engine, agency, w["inspection"], staff, version_no=2, shared=True
    )
    r = await client.post(
        url,
        headers=w["tenant_h"],
        json={"body": " The oven was already broken ", "report_version": 2},
    )
    assert r.status_code == 201, r.text
    assert (r.json()["visibility"], r.json()["body"], r.json()["report_version"]) == (
        None,
        "The oven was already broken",
        2,
    )
    tenant = (await client.get(f"{w['url']}/updates", headers=w["tenant_h"])).json()["items"]
    assert [e["body"] for e in tenant if e["kind"] == "comment"] == [
        "For all",
        "The oven was already broken",
    ]
    landlord = (await client.get(f"{w['url']}/updates", headers=w["landlord_h"])).json()["items"]
    assert len([e for e in landlord if e["kind"] == "comment"]) == 4
    audits = await audit_rows(migrator_engine, agency, "inspection.comment")
    assert len([a for a in audits if a["outcome"] == "denied"]) == 2  # comments off, no version
    audits = [a for a in audits if a["outcome"] == "allowed"]
    assert [a["metadata"]["visibility"] for a in audits] == [
        "landlords",
        "everyone",
        "landlords",
        "everyone",
    ]
    assert "oven" not in str(audits)
    await _exec(
        migrator_engine,
        agency,
        "UPDATE tenancies SET status = 'ended', ended_on = start_date, end_reason = 'other' "
        "WHERE id = :t",
        t=w["tenancy"],
    )
    r = await client.post(url, headers=w["tenant_h"], json={"body": "Hello"})
    assert r.status_code == 409


async def test_follow_ups_are_for_the_managing_side_and_landlords(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _setup(issuer, idp, migrator_engine)
    leak = observation("Dripping tap", severity="minor", follow_up=True)
    revision = (await _save(client, w, draft(0, [room("Bathroom", observations=[leak])])))[
        "revision"
    ]
    await _publish(client, w, revision=revision)
    listed = (await client.get("/api/v1/inspection-follow-ups", headers=w["staff"])).json()["items"]
    assert [(f["room_name"], f["observation_text"], f["status"]) for f in listed] == [
        ("Bathroom", "Dripping tap", "open")
    ]
    follow_up = listed[0]["id"]
    assert listed[0]["inspection_reference"].startswith("INS-") and listed[0]["issue"] is None
    landlord = (await client.get("/api/v1/inspection-follow-ups", headers=w["landlord_h"])).json()
    assert [f["id"] for f in landlord["items"]] == [follow_up]
    tenant = (await client.get("/api/v1/inspection-follow-ups", headers=w["tenant_h"])).json()
    assert tenant["items"] == []
    assert (await client.get(f"{w['url']}/follow-ups", headers=w["tenant_h"])).status_code == 404
    done_url = f"/api/v1/inspection-follow-ups/{follow_up}/done"
    assert (await client.post(done_url, headers=w["landlord_h"], json={})).status_code == 403
    r = await client.post(done_url, headers=w["staff"], json={"note": "x" * 1001})
    assert r.status_code == 422
    r = await client.post(done_url, headers=w["staff"], json={"note": " Washer replaced "})
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["done_note"]) == ("done", "Washer replaced")
    assert r.json()["done_by_name"] and r.json()["done_at"]
    r = await client.post(done_url, headers=w["staff"], json={})
    assert r.status_code == 409 and r.json()["detail"] == "This follow-up is already done"
    r = await client.post(
        f"/api/v1/inspection-follow-ups/{uuid4()}/done", headers=w["staff"], json={}
    )
    assert r.status_code == 404 and r.json()["detail"] == "follow-up not found"
    open_only = await client.get("/api/v1/inspection-follow-ups?status=open", headers=w["staff"])
    assert open_only.json()["items"] == []
    entries = (await client.get(f"{w['url']}/updates", headers=w["landlord_h"])).json()["items"]
    assert (entries[-1]["kind"], entries[-1]["visibility"], entries[-1]["follow_up_id"]) == (
        "follow_up_done",
        "landlords",
        follow_up,
    )
    tenant_entries = (await client.get(f"{w['url']}/updates", headers=w["tenant_h"])).json()
    assert "follow_up_done" not in [e["kind"] for e in tenant_entries["items"]]
    audits = await audit_rows(migrator_engine, w["agency"], "inspection.follow_up_done")
    assert audits[0]["metadata"] == {"follow_up_id": follow_up, "issue_id": None}


async def test_a_draft_can_start_from_the_last_report_without_photos(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _setup(issuer, idp, migrator_engine)
    url = f"{w['url']}/draft/start-from-previous"
    r = await client.post(url, headers=w["staff"], json={"revision": 0, "include": "rooms"})
    assert r.status_code == 409
    assert r.json()["detail"] == "There is no earlier report for this property to start from"
    earlier = await create_inspection(
        migrator_engine, w["agency"], w["property"], w["staff_user"], status="completed"
    )
    photo = await _photo(migrator_engine, w, inspection_id=earlier)
    kitchen = room("Kitchen", condition="fair", observations=[observation()], photo_ids=[photo])
    kitchen["notes"] = "Worn worktop"
    await create_inspection_report(
        migrator_engine, w["agency"], earlier, w["staff_user"], rooms=[kitchen, room("Loft")]
    )
    assert (await client.get(f"{w['url']}/draft", headers=w["staff"])).json()[
        "can_start_from_previous"
    ]
    names = await client.post(url, headers=w["staff"], json={"revision": 0, "include": "rooms"})
    assert names.status_code == 200, names.text
    rooms = names.json()["content"]["rooms"]
    assert [
        (r["name"], r["condition"], r["notes"], r["photo_ids"], r["observations"]) for r in rooms
    ] == [
        ("Kitchen", None, "", [], []),
        ("Loft", None, "", [], []),
    ]
    assert rooms[0]["id"] != kitchen["id"]
    r = await client.post(url, headers=w["staff"], json={"revision": 0, "include": "rooms"})
    assert r.status_code == 409 and r.json()["detail"] == CHANGED
    notes = await client.post(
        url, headers=w["staff"], json={"revision": 1, "include": "rooms_and_notes"}
    )
    assert [(r["condition"], r["notes"]) for r in notes.json()["content"]["rooms"]] == [
        ("fair", "Worn worktop"),
        ("good", ""),
    ]
    assert notes.json()["revision"] == 2


async def test_a_purged_inspection_has_no_draft_or_publication(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _setup(issuer, idp, migrator_engine, status="completed")
    await _exec(
        migrator_engine,
        w["agency"],
        "UPDATE inspections SET purged_at = now() WHERE id = :i",
        i=w["inspection"],
    )
    gone = "This inspection was removed under the retention policy"
    r = await client.get(f"{w['url']}/draft", headers=w["staff"])
    assert r.status_code == 409 and r.json()["detail"] == gone
    for method, path, body in (
        ("PUT", "/draft", draft(0)),
        ("POST", "/reports", {"revision": 0}),
        ("POST", "/comments", {"body": "Hi"}),
        ("POST", "/files/presign", {"filename": "a.jpg", "size_bytes": 10}),
    ):
        r = await client.request(method, w["url"] + path, headers=w["staff"], json=body)
        assert r.status_code == 409 and r.json()["detail"] == gone, path
````

Diff for `backend/tests/isolation/test_isolation_matrix.py`:

````diff
diff --git a/backend/tests/isolation/test_isolation_matrix.py b/backend/tests/isolation/test_isolation_matrix.py
index 6fc00e1..0baa435 100644
--- a/backend/tests/isolation/test_isolation_matrix.py
+++ b/backend/tests/isolation/test_isolation_matrix.py
@@ -20,7 +20,9 @@ from tests.factories import (
     create_complaint,
     create_conversation,
     create_evidence,
+    create_follow_up,
     create_inspection,
+    create_inspection_report,
     create_issue,
     create_landlord_link,
     create_listing,
@@ -34,6 +36,8 @@ from tests.factories import (
     create_user,
     create_viewing,
     make_operator,
+    observation,
+    room,
     set_agreement_state,
     sync_listing,
     workspace_owner,
@@ -353,7 +357,8 @@ async def _lettings_world(
     applicant's viewing request for the listing, the draft's agreement under review (its
     unsigned file and the tenant's received signed copy), the tenant's tenancy conversation
     with one message and its attachment, the tenant's issue with a clean photo, the
-    tenant's complaint, and a routine inspection proposed for today on the draft tenancy.
+    tenant's complaint, and a routine inspection proposed for today on the draft tenancy with
+    a shared report version whose flagged observation has a follow-up.
     In a self-managed workspace the authority is `landlord` and the owner is a co-landlord
     (as on every property they create)."""
     agency = agency or await create_agency(engine)
@@ -396,6 +401,16 @@ async def _lettings_world(
     complaint = await create_complaint(engine, agency, prop, tenancy, tenant)
     created_by = owner if owner is not None else landlord
     inspection = await create_inspection(engine, agency, prop, created_by, tenancy_id=tenancy)
+    flagged = uuid4()
+    report = await create_inspection_report(
+        engine,
+        agency,
+        inspection,
+        created_by,
+        shared=True,
+        rooms=[room(observations=[observation(follow_up=True, observation_id=flagged)])],
+    )
+    follow_up = await create_follow_up(engine, agency, inspection, report, flagged)
     return {
         "agency": agency,
         "property": prop,
@@ -418,6 +433,8 @@ async def _lettings_world(
         "evidence": evidence,
         "complaint": complaint,
         "inspection": inspection,
+        "follow_up": follow_up,
+        "version": 1,  # type: ignore[dict-item]  # the report version in paths
     }
 
 
@@ -696,6 +713,44 @@ RECORD_ENDPOINTS: list[tuple[str, str, Any, str]] = [
         {"tenant_comments_enabled": True},
         "inspections.manage",
     ),
+    ("GET", "/api/v1/inspections/{inspection}/draft", None, "inspections.manage"),
+    ("PUT", "/api/v1/inspections/{inspection}/draft", {"revision": 0}, "inspections.manage"),
+    (
+        "POST",
+        "/api/v1/inspections/{inspection}/draft/start-from-previous",
+        {"revision": 0, "include": "rooms"},
+        "inspections.manage",
+    ),
+    (
+        "POST",
+        "/api/v1/inspections/{inspection}/files/presign",
+        {"filename": "a.jpg", "size_bytes": 10},
+        "inspections.manage",
+    ),
+    (
+        "POST",
+        "/api/v1/inspections/{inspection}/files",
+        {"file_ids": ["{evidence}"]},
+        "inspections.manage",
+    ),
+    ("POST", "/api/v1/inspections/{inspection}/reports", {"revision": 0}, "inspections.manage"),
+    ("GET", "/api/v1/inspections/{inspection}/reports", None, "inspections.view"),
+    ("GET", "/api/v1/inspections/{inspection}/reports/{version}", None, "inspections.view"),
+    (
+        "POST",
+        "/api/v1/inspections/{inspection}/reports/{version}/share",
+        None,
+        "inspections.manage",
+    ),
+    (
+        "POST",
+        "/api/v1/inspections/{inspection}/reports/{version}/acknowledge",
+        None,
+        "inspections.respond",
+    ),
+    ("POST", "/api/v1/inspections/{inspection}/comments", {"body": "Hi"}, "inspections.view"),
+    ("GET", "/api/v1/inspections/{inspection}/follow-ups", None, "inspections.view"),
+    ("POST", "/api/v1/inspection-follow-ups/{follow_up}/done", {}, "inspections.manage"),
     ("POST", "/api/v1/evidence/{evidence}/confirm", None, "issues.view"),
     ("GET", "/api/v1/evidence/{evidence}/download", None, "issues.view"),
     ("GET", "/api/v1/evidence/{evidence}/thumbnail", None, "issues.view"),
@@ -767,6 +822,7 @@ LIST_ENDPOINTS: list[tuple[str, str, str]] = [
     ("/api/v1/issues", "issues.view", "property_id"),
     ("/api/v1/complaints", "complaints.view", "property_id"),
     ("/api/v1/inspections", "inspections.view", "property_id"),
+    ("/api/v1/inspection-follow-ups", "inspections.view", "property_id"),
 ]
 CREATE_ENDPOINTS: list[tuple[str, str, Any, str]] = [
     (
@@ -1094,6 +1150,15 @@ SNAPSHOT_SQL: list[tuple[str, str]] = [
         "SELECT count(*), max(interval_months) FROM inspection_plans WHERE property_id = :id",
         "property",
     ),
+    (
+        "SELECT (SELECT count(*) FROM inspection_drafts d WHERE d.inspection_id = :id), "
+        "(SELECT count(*) FROM inspection_reports r WHERE r.inspection_id = :id), "
+        "(SELECT count(*) FROM inspection_acknowledgements a JOIN inspection_reports r "
+        "ON r.id = a.report_id WHERE r.inspection_id = :id), "
+        "(SELECT count(*) FROM evidence_files e WHERE e.inspection_id = :id)",
+        "inspection",
+    ),
+    ("SELECT status, done_note, done_at FROM inspection_follow_ups WHERE id = :id", "follow_up"),
 ]
 
 
@@ -1481,6 +1546,7 @@ async def test_lettings_lists_never_show_other_agency(
         "/api/v1/issues": "issue",
         "/api/v1/complaints": "complaint",
         "/api/v1/inspections": "inspection",
+        "/api/v1/inspection-follow-ups": "follow_up",
     }
     for path, permission, filter_name in LIST_ENDPOINTS:
         plain, filtered = path + "?limit=100", f"{path}?{filter_name}={world_b['property']}"
````

- [ ] **Step 2: Run them and see them fail**

```bash
cd backend && uv run pytest tests/integration/test_inspection_reports_api.py tests/isolation/test_isolation_matrix.py -q
```

Expected: 71 failed, 62 passed in the verified run: the draft, file, report, share, acknowledgement, comment and follow-up routes are missing, and the matrix fails on them.

- [ ] **Step 3: Implement**

New file `backend/app/inspections/content.py`:

````python
"""Report content (spec 5.5): the shape, its limits, and the extra rules for publication. The
same checks run when a draft is saved and again, with the publication rules, when it is
published. Messages are the spec's (7.8)."""

import re
from typing import Any, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, Field

from app.inspections.models import MAX_ATTENDEES, MAX_SUMMARY
from app.viewings.rules import invalid

MAX_ROOMS = 40
MAX_OBSERVATIONS = 30
MAX_METERS = 10
MAX_ROOM_PHOTOS = 30
MAX_OBSERVATION_PHOTOS = 10
MAX_ROOM_NAME = 80
MAX_TEXT = 2000
MAX_OBSERVATION = 1000
READING = re.compile(r"^\d+(\.\d+)?$")
STARTER_ROOMS = (
    "Entrance and hallway",
    "Living room",
    "Kitchen",
    "Bathroom",
    "Bedroom 1",
    "Outside areas",
)
ROOM_NAME_MESSAGE = "Enter a room name of up to 80 characters"
OBSERVATION_MESSAGE = "Describe the observation in up to 1,000 characters"
READING_MESSAGE = "Enter the reading as digits, for example 012345.6"
NO_ROOMS = "Add at least one room before publishing"
NO_CONDITION = "Choose a condition for every room before publishing"
DATE_MESSAGE = "Enter the date the inspection was carried out (not in the future)"
DUPLICATE_ID = "Each room, observation and meter needs its own id"
TEXT_MESSAGE = "Enter up to 2,000 characters"


def _limit(limit: int, items: str) -> str:
    return f"This report has reached the limit of {limit} {items}"


class ObservationIn(BaseModel):
    id: UUID
    text: str = Field(max_length=20000)
    severity: Literal["info", "minor", "attention", "urgent"]
    follow_up: bool = False
    photo_ids: list[UUID] = Field(default_factory=list, max_length=1000)


class RoomIn(BaseModel):
    id: UUID
    name: str = Field(max_length=20000)
    condition: Literal["good", "fair", "poor", "not_inspected"] | None = None
    notes: str = Field(default="", max_length=20000)
    inventory_changes: str = Field(default="", max_length=20000)
    photo_ids: list[UUID] = Field(default_factory=list, max_length=1000)
    observations: list[ObservationIn] = Field(default_factory=list, max_length=1000)


class MeterIn(BaseModel):
    id: UUID
    type: Literal["electricity", "gas", "water", "heat", "other"]
    label: str = Field(default="", max_length=80)
    serial: str = Field(default="", max_length=40)
    reading: str = Field(default="", max_length=20)  # required to publish
    unit: str = Field(default="", max_length=10)
    photo_id: UUID | None = None


class ContentIn(BaseModel):
    rooms: list[RoomIn] = Field(default_factory=list, max_length=1000)
    meters: list[MeterIn] = Field(default_factory=list, max_length=1000)


def clean(content: ContentIn) -> dict[str, Any]:
    """Check the limits and lengths and return the stored JSON (trimmed text, string ids)."""
    if len(content.rooms) > MAX_ROOMS:
        raise invalid("content", _limit(MAX_ROOMS, "rooms"), None)
    if len(content.meters) > MAX_METERS:
        raise invalid("content", _limit(MAX_METERS, "meter readings"), None)
    seen: set[UUID] = set()

    def unique(item_id: UUID) -> str:
        if item_id in seen:
            raise invalid("content", DUPLICATE_ID, None)
        seen.add(item_id)
        return str(item_id)

    def text(value: str, limit: int, message: str) -> str:
        value = value.strip()
        if len(value) > limit:
            raise invalid("content", message, None)
        return value

    rooms = []
    for r in content.rooms:
        name = r.name.strip()
        if not 1 <= len(name) <= MAX_ROOM_NAME:
            raise invalid("content", ROOM_NAME_MESSAGE, None)
        if len(r.observations) > MAX_OBSERVATIONS:
            raise invalid("content", _limit(MAX_OBSERVATIONS, "observations in a room"), None)
        if len(r.photo_ids) > MAX_ROOM_PHOTOS:
            raise invalid("content", _limit(MAX_ROOM_PHOTOS, "photos in a room"), None)
        observations = []
        for o in r.observations:
            words = o.text.strip()
            if not 1 <= len(words) <= MAX_OBSERVATION:
                raise invalid("content", OBSERVATION_MESSAGE, None)
            if len(o.photo_ids) > MAX_OBSERVATION_PHOTOS:
                raise invalid(
                    "content", _limit(MAX_OBSERVATION_PHOTOS, "photos for an observation"), None
                )
            observations.append(
                {
                    "id": unique(o.id),
                    "text": words,
                    "severity": o.severity,
                    "follow_up": o.follow_up,
                    "photo_ids": [str(p) for p in dict.fromkeys(o.photo_ids)],
                }
            )
        rooms.append(
            {
                "id": unique(r.id),
                "name": name,
                "condition": r.condition,
                "notes": text(r.notes, MAX_TEXT, TEXT_MESSAGE),
                "inventory_changes": text(r.inventory_changes, MAX_TEXT, TEXT_MESSAGE),
                "photo_ids": [str(p) for p in dict.fromkeys(r.photo_ids)],
                "observations": observations,
            }
        )
    meters = []
    for m in content.meters:
        reading = m.reading.strip()
        if reading and not READING.match(reading):
            raise invalid("content", READING_MESSAGE, None)
        meters.append(
            {
                "id": unique(m.id),
                "type": m.type,
                "label": m.label.strip(),
                "serial": m.serial.strip(),
                "reading": reading,
                "unit": m.unit.strip(),
                "photo_id": str(m.photo_id) if m.photo_id else None,
            }
        )
    return {"rooms": rooms, "meters": meters}


def check_text(attendees: str, summary: str) -> tuple[str, str]:
    clean_attendees, clean_summary = attendees.strip(), summary.strip()
    if len(clean_attendees) > MAX_ATTENDEES:
        raise invalid("attendees", "Enter up to 500 characters", None)
    if len(clean_summary) > MAX_SUMMARY:
        raise invalid("summary", "Enter up to 5,000 characters", None)
    return clean_attendees, clean_summary


def file_ids(content: dict[str, Any]) -> list[UUID]:
    """Every file the content refers to, once, in order."""
    found: list[str] = []
    for r in content["rooms"]:
        found += r["photo_ids"]
        for o in r["observations"]:
            found += o["photo_ids"]
    found += [m["photo_id"] for m in content["meters"] if m["photo_id"]]
    return [UUID(f) for f in dict.fromkeys(found)]


def check_publishable(content: dict[str, Any]) -> None:
    if not content["rooms"]:
        raise invalid("content", NO_ROOMS, None)
    if any(r["condition"] is None for r in content["rooms"]):
        raise invalid("content", NO_CONDITION, None)
    if any(not m["reading"] for m in content["meters"]):
        raise invalid("content", READING_MESSAGE, None)


def observation_ids(content: dict[str, Any]) -> list[str]:
    return [o["id"] for r in content["rooms"] for o in r["observations"]]


def find_observation(
    content: dict[str, Any], observation_id: str
) -> tuple[str, dict[str, Any]] | None:
    """(room name, observation) for an observation id, or None."""
    for r in content["rooms"]:
        for o in r["observations"]:
            if o["id"] == observation_id:
                return r["name"], o
    return None


def starter_content() -> dict[str, Any]:
    return {
        "rooms": [
            {
                "id": str(uuid4()),
                "name": name,
                "condition": None,
                "notes": "",
                "inventory_changes": "",
                "photo_ids": [],
                "observations": [],
            }
            for name in STARTER_ROOMS
        ],
        "meters": [],
    }
````

New file `backend/app/inspections/reports.py`:

````python
"""Inspection reports: the draft, photos, published versions, sharing, acknowledgements,
comments and follow-up actions (spec 8b, sections 5.4 to 5.8 and 7.3 to 7.5).

A published version is never changed; corrections are published as a new version. Audit rows
hold ids and codes only, never attendees, summaries, observations, comments or notes.
"""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from fastapi import Request
from sqlalchemy import func, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.access.models import User
from app.auth.deps import Ctx
from app.cases.counters import format_reference
from app.cases.people import load_people, managing_label
from app.core.config import Settings
from app.core.display import display_name
from app.core.documents import DocumentStore
from app.core.errors import Conflict, NotFound
from app.core.pagination import Page, decode_id_cursor, encode_cursor
from app.core.scanning import Scanner
from app.evidence import files as evidence
from app.evidence.files import Staging
from app.evidence.models import EvidenceFile
from app.evidence.schemas import EvidencePresignIn, EvidencePresignOut, FileOut
from app.inspections import content as rules
from app.inspections import plans
from app.inspections import repository as repo
from app.inspections.models import (
    EMPTY_CONTENT,
    MAX_MESSAGE,
    MAX_NOTE,
    Inspection,
    InspectionAcknowledgement,
    InspectionDraft,
    InspectionFollowUp,
    InspectionReport,
)
from app.inspections.resolver import Level, landlord_of
from app.inspections.schemas import (
    AcknowledgementOut,
    CommentIn,
    DraftIn,
    DraftOut,
    FollowUpOut,
    PublishIn,
    ReportListItem,
    ReportOut,
    StartFromPreviousIn,
)
from app.inspections.service import (
    CANNOT_RESPOND,
    GONE,
    KIND,
    NOT_ACTIVE,
    NOTE_TOO_LONG,
    _audit,
    _lock,
    status_conflict,
    visible_row,
)
from app.issues.service import refuse
from app.properties.address import property_address_expr
from app.properties.models import Property
from app.tenancies.models import TenancyTenant
from app.viewings.rules import invalid, london_today

Files = tuple[DocumentStore, Scanner]
REPORT_NOT_FOUND = "report not found"
FOLLOW_UP_NOT_FOUND = "follow-up not found"
CHANGED = "This draft was changed by someone else. Reload to see the latest version."
ALREADY_SHARED = "This report version is already shared with the tenants"
ALREADY_DONE = "This follow-up is already done"
COMMENTS_OFF = "Comments are turned off for this inspection"
NO_PREVIOUS = "There is no earlier report for this property to start from"
FILE_NOT_USABLE = "One of the photos cannot be used. Remove it and try again."
CHANGE_NOTE = "Say what changed in this version"
COMMENT_MESSAGE = "Enter a comment of up to 2,000 characters"
EDITABLE = ("scheduled", "completed")


def _manage_only(level: Level) -> None:
    """Draft, photos, publishing and sharing are the managing side's; the route already checks
    the permission, so anyone else here cannot see the inspection at that level."""
    if level != "manage":  # pragma: no cover - the route requires inspections.manage
        raise NotFound("inspection not found")


# ---- Draft and photos (spec 7.3) ----


async def _draft(ctx: Ctx, inspection_id: UUID, *, lock: bool = False) -> Any:
    stmt = select(
        InspectionDraft.revision,
        InspectionDraft.conducted_on,
        InspectionDraft.attendees,
        InspectionDraft.tenant_present,
        InspectionDraft.summary,
        InspectionDraft.content,
        InspectionDraft.updated_at,
        InspectionDraft.updated_by,
        InspectionDraft.purged_at,
    ).where(InspectionDraft.inspection_id == inspection_id)
    if lock:
        stmt = stmt.with_for_update()
    return (await ctx.db.execute(stmt)).one_or_none()


async def _next_version(ctx: Ctx, inspection_id: UUID) -> int:
    found: int | None = (
        await ctx.db.execute(
            select(func.max(InspectionReport.version_no)).where(
                InspectionReport.inspection_id == inspection_id
            )
        )
    ).scalar_one()
    return (found or 0) + 1


async def _previous_report(ctx: Ctx, row: repo.InspectionRow) -> dict[str, Any] | None:
    """The content of the latest published version on another inspection of the property."""
    found: dict[str, Any] | None = (
        await ctx.db.execute(
            select(InspectionReport.content)
            .join(Inspection, Inspection.id == InspectionReport.inspection_id)
            .where(
                Inspection.property_id == row.property_id,
                Inspection.id != row.id,
                InspectionReport.purged_at.is_(None),
            )
            .order_by(InspectionReport.published_at.desc(), InspectionReport.version_no.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    return found


async def _inspection_files(
    ctx: Ctx, inspection_id: UUID, files: Files | None
) -> list[evidence.FileRow]:
    rows = await evidence.files_of(ctx.db, KIND, inspection_id)
    if files is not None:
        rows = await evidence.refresh(ctx.db, files[0], files[1], rows)
    return rows


async def get_draft(ctx: Ctx, inspection_id: UUID, files: Files | None = None) -> DraftOut:
    """Before the first save: the starter rooms with revision 0, nothing stored (spec 7.3)."""
    row, level = await visible_row(ctx, inspection_id)
    _manage_only(level)
    if row.purged_at is not None:
        raise Conflict(GONE)
    draft = await _draft(ctx, row.id)
    gallery = [evidence.to_out(f) for f in await _inspection_files(ctx, row.id, files)]
    previous = await _previous_report(ctx, row) is not None
    next_version = await _next_version(ctx, row.id)
    if draft is None:
        return DraftOut(
            revision=0,
            conducted_on=None,
            attendees="",
            tenant_present="not_recorded",
            summary="",
            content=rules.starter_content(),
            files=gallery,
            next_version=next_version,
            can_start_from_previous=previous,
            updated_at=None,
            updated_by_name=None,
        )
    people = await load_people(ctx, row.property_id, {draft[7]})
    return DraftOut(
        revision=draft[0],
        conducted_on=draft[1],
        attendees=draft[2],
        tenant_present=draft[3],
        summary=draft[4],
        content=draft[5],
        files=gallery,
        next_version=next_version,
        can_start_from_previous=previous,
        updated_at=draft[6],
        updated_by_name=people.name(draft[7]),
    )


async def _check_files(ctx: Ctx, inspection_id: UUID, ids: list[UUID], settings: Settings) -> None:
    """Every referenced file is linked to this inspection, not purged, and pending or clean;
    at most the per-inspection cap (spec 5.5)."""
    if len(ids) > settings.inspection_max_files:
        raise invalid(
            "content", evidence.INSPECTION_FULL.format(limit=settings.inspection_max_files), None
        )
    if not ids:
        return
    usable = (
        await ctx.db.execute(
            select(func.count()).where(
                EvidenceFile.id.in_(ids),
                EvidenceFile.inspection_id == inspection_id,
                EvidenceFile.purged_at.is_(None),
                EvidenceFile.scan_status.in_(("pending", "clean")),
            )
        )
    ).scalar_one()
    if usable != len(ids):
        raise invalid("content", FILE_NOT_USABLE, None)


async def _write_draft(
    ctx: Ctx,
    inspection_id: UUID,
    given: int,
    values: dict[str, Any],
    file_ids: list[UUID],
) -> int:
    """Insert the first draft (revision 0) or update the current revision (spec 5.4)."""
    current = await _draft(ctx, inspection_id, lock=True)
    if (current[0] if current is not None else 0) != given:
        raise Conflict(CHANGED)
    values = values | {"file_ids": file_ids, "updated_by": ctx.user_id, "updated_at": func.now()}
    if current is None:
        await ctx.db.execute(
            pg_insert(InspectionDraft)
            .values(agency_id=ctx.agency_id, inspection_id=inspection_id, revision=1, **values)
            .on_conflict_do_nothing()
        )
        return 1
    await ctx.db.execute(
        update(InspectionDraft)
        .where(InspectionDraft.inspection_id == inspection_id, InspectionDraft.revision == given)
        .values(revision=given + 1, **values)
    )
    return given + 1


async def _editable(ctx: Ctx, row: repo.InspectionRow) -> str:
    status, _, _ = await _lock(ctx, row)
    if status not in EDITABLE:
        raise status_conflict(status)
    return status


async def save_draft(ctx: Ctx, request: Request, inspection_id: UUID, body: DraftIn) -> DraftOut:
    row, level = await visible_row(ctx, inspection_id)
    _manage_only(level)
    stored = rules.clean(body.content)
    attendees, summary = rules.check_text(body.attendees, body.summary)
    await _editable(ctx, row)
    ids = rules.file_ids(stored)
    await _check_files(ctx, row.id, ids, request.app.state.settings)
    revision = await _write_draft(
        ctx,
        row.id,
        body.revision,
        {
            "conducted_on": body.conducted_on,
            "attendees": attendees,
            "tenant_present": body.tenant_present,
            "summary": summary,
            "content": stored,
        },
        ids,
    )
    await _audit(ctx, "inspection.draft_save", row.id, revision=revision, file_count=len(ids))
    return await get_draft(ctx, row.id)


async def start_from_previous(ctx: Ctx, inspection_id: UUID, body: StartFromPreviousIn) -> DraftOut:
    """Replace the draft's rooms with the rooms of the property's latest report (names, or
    names with their condition and notes); photos and observations are never copied (D10)."""
    row, level = await visible_row(ctx, inspection_id)
    _manage_only(level)
    await _editable(ctx, row)
    previous = await _previous_report(ctx, row)
    if previous is None:
        raise Conflict(NO_PREVIOUS)
    notes = body.include == "rooms_and_notes"
    rooms = [
        {
            "id": str(uuid4()),
            "name": r["name"],
            "condition": r["condition"] if notes else None,
            "notes": r["notes"] if notes else "",
            "inventory_changes": "",
            "photo_ids": [],
            "observations": [],
        }
        for r in previous["rooms"]
    ]
    draft = await _draft(ctx, row.id)
    values: dict[str, Any] = {}
    meters: list[Any] = []
    if draft is not None:
        values = {
            "conducted_on": draft[1],
            "attendees": draft[2],
            "tenant_present": draft[3],
            "summary": draft[4],
        }
        meters = draft[5]["meters"]
    stored = {"rooms": rooms, "meters": meters}
    ids = rules.file_ids(stored)
    revision = await _write_draft(ctx, row.id, body.revision, values | {"content": stored}, ids)
    await _audit(ctx, "inspection.draft_save", row.id, revision=revision, file_count=len(ids))
    return await get_draft(ctx, row.id)


async def presign(
    ctx: Ctx, request: Request, store: DocumentStore, inspection_id: UUID, body: EvidencePresignIn
) -> EvidencePresignOut:
    row, level = await visible_row(ctx, inspection_id)
    _manage_only(level)
    if row.purged_at is not None:
        raise Conflict(GONE)
    if row.status not in EDITABLE:
        raise status_conflict(row.status)
    staging = Staging(
        subject_type=KIND, property_id=row.property_id, tenancy_id=row.tenancy_id, record_id=row.id
    )
    return await evidence.presign(ctx, request, store, staging, body)


async def attach(
    ctx: Ctx, request: Request, inspection_id: UUID, file_ids: list[UUID]
) -> list[FileOut]:
    """Link confirmed files to the inspection (spec 7.3); the draft refers to them by id."""
    row, level = await visible_row(ctx, inspection_id)
    _manage_only(level)
    await _editable(ctx, row)
    await evidence.link(
        ctx,
        file_ids,
        subject_type=KIND,
        property_id=row.property_id,
        record_id=row.id,
        update_id=None,
        settings=request.app.state.settings,
    )
    linked = await evidence.files_by_id(ctx.db, list(dict.fromkeys(file_ids)))
    return [evidence.to_out(linked[f]) for f in dict.fromkeys(file_ids)]


# ---- Publishing (spec 7.4) ----


async def publish(ctx: Ctx, request: Request, inspection_id: UUID, body: PublishIn) -> int:
    """One transaction: lock the inspection and the draft, check the revision, validate for
    publication, check the files, insert the next version, create follow-ups, complete the
    inspection on the first version, recompute the plan, write the timeline and the audit.
    Returns the version number. The caller notifies and commits."""
    row, level = await visible_row(ctx, inspection_id)
    _manage_only(level)
    status = await _editable(ctx, row)
    draft = await _draft(ctx, row.id, lock=True)
    if (draft[0] if draft is not None else 0) != body.revision:
        raise Conflict(CHANGED)
    stored: dict[str, Any] = draft[5] if draft is not None else EMPTY_CONTENT
    if draft is None or draft[1] is None or draft[1] > london_today():
        raise invalid("conducted_on", rules.DATE_MESSAGE, None)
    rules.check_publishable(stored)
    version = await _next_version(ctx, row.id)
    note = body.change_note.strip()
    if version >= 2 and not note:
        raise invalid("change_note", CHANGE_NOTE, None)
    if len(note) > MAX_NOTE:
        raise invalid("change_note", NOTE_TOO_LONG, None)
    ids = rules.file_ids(stored)
    await _check_files(ctx, row.id, ids, request.app.state.settings)
    previous: dict[str, Any] = EMPTY_CONTENT
    if version > 1:
        previous = (
            await ctx.db.execute(
                select(InspectionReport.content).where(
                    InspectionReport.inspection_id == row.id,
                    InspectionReport.version_no == version - 1,
                )
            )
        ).scalar_one()
    observations = rules.observation_ids(stored)
    known = set(rules.observation_ids(previous))
    share = body.share_with_tenants and row.tenancy_id is not None
    report_id: UUID = (
        await ctx.db.execute(
            insert(InspectionReport)
            .values(
                agency_id=ctx.agency_id,
                inspection_id=row.id,
                version_no=version,
                conducted_on=draft[1],
                attendees=draft[2],
                tenant_present=draft[3],
                summary=draft[4],
                content=stored,
                file_ids=ids,
                observations_total=len(observations),
                observations_new=sum(1 for o in observations if o not in known),
                change_note=note if version >= 2 else "",
                published_by=ctx.user_id,
                shared_with_tenants_at=func.now() if share else None,
                shared_by=ctx.user_id if share else None,
            )
            .returning(InspectionReport.id)
        )
    ).scalar_one()
    flagged = [o["id"] for r in stored["rooms"] for o in r["observations"] if o["follow_up"]]
    created = 0
    if flagged:
        result = await ctx.db.execute(
            pg_insert(InspectionFollowUp)
            .values(
                [
                    {
                        "agency_id": ctx.agency_id,
                        "inspection_id": row.id,
                        "report_id": report_id,
                        "observation_id": UUID(o),
                    }
                    for o in flagged
                ]
            )
            .on_conflict_do_nothing(index_elements=["inspection_id", "observation_id"])
            .returning(InspectionFollowUp.id)
        )
        created = len(result.all())
    changes: dict[str, Any] = {}
    if status == "scheduled":
        changes = {"status": "completed", "completed_at": func.now()}
    await repo.set_inspection(ctx.db, row.id, changes)
    if status == "scheduled" and row.purpose in plans.PLAN_PURPOSES:
        await plans.recompute_due(ctx.db, row.property_id)
    base = {"agency_id": ctx.agency_id, "inspection_id": row.id, "author_user_id": ctx.user_id}
    await repo.insert_update(
        ctx.db, base | {"kind": "published", "visibility": "landlords", "report_version": version}
    )
    if share:
        await repo.insert_update(
            ctx.db, base | {"kind": "shared", "visibility": "everyone", "report_version": version}
        )
    await _audit(
        ctx,
        "inspection.publish",
        row.id,
        version=version,
        shared=share,
        observations_total=len(observations),
        observations_new=sum(1 for o in observations if o not in known),
        follow_ups_created=created,
    )
    return version


# ---- Reading versions ----


def _report_columns() -> Any:
    return select(
        InspectionReport.id,
        InspectionReport.version_no,
        InspectionReport.conducted_on,
        InspectionReport.published_at,
        InspectionReport.published_by,
        InspectionReport.shared_with_tenants_at,
        InspectionReport.change_note,
        InspectionReport.observations_total,
        InspectionReport.purged_at,
        InspectionReport.attendees,
        InspectionReport.tenant_present,
        InspectionReport.summary,
        InspectionReport.content,
        InspectionReport.file_ids,
        InspectionReport.observations_new,
    )


async def _reports(ctx: Ctx, inspection_id: UUID, level: Level) -> list[Any]:
    stmt = _report_columns().where(InspectionReport.inspection_id == inspection_id)
    if level == "tenant":
        stmt = stmt.where(InspectionReport.shared_with_tenants_at.is_not(None))
    return list((await ctx.db.execute(stmt.order_by(InspectionReport.version_no.desc()))).all())


async def _my_acknowledgements(ctx: Ctx, report_ids: list[UUID]) -> dict[UUID, datetime]:
    if not report_ids:
        return {}
    rows = await ctx.db.execute(
        select(
            InspectionAcknowledgement.report_id, InspectionAcknowledgement.acknowledged_at
        ).where(
            InspectionAcknowledgement.report_id.in_(report_ids),
            InspectionAcknowledgement.user_id == ctx.user_id,
        )
    )
    return {r[0]: r[1] for r in rows}


def _publisher(level: Level, ctx: Ctx, names: Any, user_id: UUID) -> str:
    return str(managing_label(ctx)) if level == "tenant" else names.name(user_id)


async def list_reports(ctx: Ctx, inspection_id: UUID) -> list[ReportListItem]:
    row, level = await visible_row(ctx, inspection_id)
    reports = await _reports(ctx, row.id, level)
    mine = await _my_acknowledgements(ctx, [r[0] for r in reports])
    people = await load_people(ctx, row.property_id, {r[4] for r in reports})
    return [
        ReportListItem(
            version=r[1],
            conducted_on=r[2],
            published_at=r[3],
            published_by=_publisher(level, ctx, people, r[4]),
            shared_with_tenants_at=r[5],
            change_note=r[6],
            observations_total=r[7],
            my_acknowledgement=mine.get(r[0]),
            purged=r[8] is not None,
        )
        for r in reports
    ]


async def _version(
    ctx: Ctx, inspection_id: UUID, version: int
) -> tuple[repo.InspectionRow, Level, Any, list[Any]]:
    row, level = await visible_row(ctx, inspection_id)
    reports = await _reports(ctx, row.id, level)
    found = next((r for r in reports if r[1] == version), None)
    if found is None:
        raise NotFound(REPORT_NOT_FOUND)
    return row, level, found, reports


async def get_report(
    ctx: Ctx, inspection_id: UUID, version: int, files: Files | None = None
) -> ReportOut:
    row, level, report, reports = await _version(ctx, inspection_id, version)
    return await _report_out(ctx, row, level, report, reports, files)


async def _report_out(
    ctx: Ctx,
    row: repo.InspectionRow,
    level: Level,
    r: Any,
    reports: list[Any],
    files: Files | None,
) -> ReportOut:
    acks = (
        await ctx.db.execute(
            select(InspectionAcknowledgement.user_id, InspectionAcknowledgement.acknowledged_at)
            .where(InspectionAcknowledgement.report_id == r[0])
            .order_by(InspectionAcknowledgement.acknowledged_at)
        )
    ).all()
    if level == "tenant" and row.tenancy_id is not None:  # their household's only (spec 6.3)
        household = set(
            (
                await ctx.db.execute(
                    select(TenancyTenant.user_id).where(TenancyTenant.tenancy_id == row.tenancy_id)
                )
            ).scalars()
        )
        acks = [a for a in acks if a[0] in household]
    people = await load_people(ctx, row.property_id, {r[4], *(a[0] for a in acks)})
    stored = await evidence.files_by_id(ctx.db, list(r[13]))
    found = [stored[f] for f in r[13] if f in stored]
    if files is not None:
        found = await evidence.refresh(ctx.db, files[0], files[1], found)
    mine = next((a[1] for a in acks if a[0] == ctx.user_id), None)
    live = row.purged_at is None and r[8] is None
    can_acknowledge = (
        live
        and mine is None
        and ctx.has("inspections.respond")
        and (level == "landlord" or (level == "tenant" and row.tenancy_status == "active"))
    )
    return ReportOut(
        version=r[1],
        conducted_on=r[2],
        published_at=r[3],
        published_by=_publisher(level, ctx, people, r[4]),
        shared_with_tenants_at=r[5],
        change_note=r[6],
        observations_total=r[7],
        my_acknowledgement=mine,
        purged=r[8] is not None,
        attendees=r[9],
        tenant_present=r[10],
        summary=r[11],
        content=r[12],
        files=[evidence.to_out(f) for f in found],
        observations_new=r[14],
        acknowledgements=[
            AcknowledgementOut(
                name=people.name(a[0]),
                role_label=people.label(a[0]),
                is_me=a[0] == ctx.user_id,
                acknowledged_at=a[1],
            )
            for a in acks
        ],
        total_versions=len(reports),
        latest=r[1] == reports[0][1],
        can_acknowledge=can_acknowledge,
        can_share=live and level == "manage" and row.tenancy_id is not None and r[5] is None,
    )


async def share(ctx: Ctx, inspection_id: UUID, version: int) -> None:
    """Share a version with the tenants of the tenancy: once, never undone (D12)."""
    row, level, report, _ = await _version(ctx, inspection_id, version)
    _manage_only(level)
    await _lock(ctx, row)
    if row.tenancy_id is None:
        raise Conflict("This inspection has no tenancy to share the report with")
    shared = (
        await ctx.db.execute(
            update(InspectionReport)
            .where(
                InspectionReport.id == report[0],
                InspectionReport.shared_with_tenants_at.is_(None),
            )
            .values(shared_with_tenants_at=func.now(), shared_by=ctx.user_id)
            .returning(InspectionReport.id)
        )
    ).first()
    if shared is None:
        raise Conflict(ALREADY_SHARED)
    await repo.set_inspection(ctx.db, row.id, {})
    await repo.insert_update(
        ctx.db,
        {
            "agency_id": ctx.agency_id,
            "inspection_id": row.id,
            "author_user_id": ctx.user_id,
            "kind": "shared",
            "visibility": "everyone",
            "report_version": version,
        },
    )
    await _audit(ctx, "inspection.share", row.id, version=version)


async def acknowledge(ctx: Ctx, inspection_id: UUID, version: int) -> tuple[datetime, bool]:
    """ "I have read this report" (D13): landlords, and tenants on a shared version while the
    tenancy is active. Returns the time and whether it is new (a repeat keeps the first)."""
    row, level, report, _ = await _version(ctx, inspection_id, version)
    if level == "manage":
        await refuse(ctx, "inspection.acknowledge", KIND, row.id, CANNOT_RESPOND)
    _, tenancy_status, _ = await _lock(ctx, row)
    if level == "tenant" and tenancy_status != "active":
        raise Conflict(NOT_ACTIVE)
    inserted = (
        await ctx.db.execute(
            pg_insert(InspectionAcknowledgement)
            .values(agency_id=ctx.agency_id, report_id=report[0], user_id=ctx.user_id)
            .on_conflict_do_nothing()
            .returning(InspectionAcknowledgement.acknowledged_at)
        )
    ).scalar_one_or_none()
    if inserted is not None:
        await _audit(ctx, "inspection.acknowledge", row.id, version=version)
        return inserted, True
    first: datetime = (
        await ctx.db.execute(
            select(InspectionAcknowledgement.acknowledged_at).where(
                InspectionAcknowledgement.report_id == report[0],
                InspectionAcknowledgement.user_id == ctx.user_id,
            )
        )
    ).scalar_one()
    return first, False


async def comment(ctx: Ctx, inspection_id: UUID, body: CommentIn) -> UUID:
    """D14: the managing side chooses the audience; landlords' comments are for the managing
    side and landlords; tenants comment when comments are on, on a shared version, while the
    tenancy is active, and everyone who can see the inspection reads them."""
    row, level = await visible_row(ctx, inspection_id)
    if level != "manage" and not ctx.has("inspections.respond"):
        await refuse(ctx, "inspection.comment", KIND, row.id, CANNOT_RESPOND)
    text = body.body.strip()
    if not 1 <= len(text) <= MAX_MESSAGE:
        raise invalid("body", COMMENT_MESSAGE, None)
    reports = await _reports(ctx, row.id, level)
    if body.report_version is not None and all(r[1] != body.report_version for r in reports):
        raise NotFound(REPORT_NOT_FOUND)
    if level == "tenant":
        if not row.tenant_comments_enabled:
            await refuse(ctx, "inspection.comment", KIND, row.id, COMMENTS_OFF)
        if not reports:
            await refuse(ctx, "inspection.comment", KIND, row.id, CANNOT_RESPOND)
    _, tenancy_status, _ = await _lock(ctx, row)
    if level == "tenant" and tenancy_status != "active":
        raise Conflict(NOT_ACTIVE)
    if level == "manage":
        visibility = body.audience
    else:
        visibility = "everyone" if level == "tenant" else "landlords"
    await repo.set_inspection(ctx.db, row.id, {})
    update_id = await repo.insert_update(
        ctx.db,
        {
            "agency_id": ctx.agency_id,
            "inspection_id": row.id,
            "author_user_id": ctx.user_id,
            "kind": "comment",
            "visibility": visibility,
            "report_version": body.report_version,
            "body": text,
        },
    )
    await _audit(
        ctx,
        "inspection.comment",
        row.id,
        update_id=str(update_id),
        visibility=visibility,
        report_version=body.report_version,
    )
    return update_id


# ---- Follow-ups (spec 7.5) ----


def _follow_up_query() -> Any:
    def raised(column: Any) -> Any:
        return select(column).where(InspectionReport.id == InspectionFollowUp.report_id)

    latest = (
        select(InspectionReport.content)
        .where(InspectionReport.inspection_id == InspectionFollowUp.inspection_id)
        .order_by(InspectionReport.version_no.desc())
        .limit(1)
        .scalar_subquery()
    )
    return (
        select(
            InspectionFollowUp.id,
            InspectionFollowUp.inspection_id,
            Inspection.reference_no,
            Inspection.property_id,
            property_address_expr(),
            InspectionFollowUp.observation_id,
            raised(InspectionReport.version_no).scalar_subquery(),
            raised(InspectionReport.content).scalar_subquery(),
            latest,
            InspectionFollowUp.status,
            InspectionFollowUp.done_note,
            InspectionFollowUp.done_by,
            InspectionFollowUp.done_at,
            InspectionFollowUp.created_at,
            User.full_name,
            User.erased_at.is_not(None),
        )
        .join(Inspection, Inspection.id == InspectionFollowUp.inspection_id)
        .join(Property, Property.id == Inspection.property_id)
        .outerjoin(User, User.id == InspectionFollowUp.done_by)
    )


def _follow_up_out(r: Any) -> FollowUpOut:
    observation_id = str(r[5])
    found = rules.find_observation(r[7], observation_id)
    room_name, observation = found if found else ("", {})
    return FollowUpOut(
        id=r[0],
        inspection_id=r[1],
        inspection_reference=format_reference(KIND, r[2]),
        property_id=r[3],
        address=r[4],
        room_name=room_name,
        observation_text=observation.get("text", ""),
        severity=observation.get("severity"),
        raised_in_version=r[6],
        in_latest_version=observation_id in rules.observation_ids(r[8]),
        status=r[9],
        done_note=r[10],
        done_by_name=display_name(r[14], erased=r[15]) if r[11] is not None else None,
        done_at=r[12],
        issue=None,
        created_at=r[13],
    )


async def list_follow_ups(
    ctx: Ctx,
    *,
    status: str | None,
    property_id: UUID | None,
    limit: int,
    cursor: str | None,
) -> Page[FollowUpOut]:
    """The managing side sees the workspace's follow-ups, landlords those of their properties;
    tenants never see follow-ups (D16). Newest first."""
    stmt = _follow_up_query()
    if not ctx.has("inspections.manage"):
        stmt = stmt.where(Inspection.property_id.in_(landlord_of(ctx)))
    if status is not None:
        stmt = stmt.where(InspectionFollowUp.status == status)
    if property_id is not None:
        stmt = stmt.where(Inspection.property_id == property_id)
    if cursor:
        at, last_id = decode_id_cursor(cursor)
        stmt = stmt.where(
            (InspectionFollowUp.created_at < at)
            | ((InspectionFollowUp.created_at == at) & (InspectionFollowUp.id < last_id))
        )
    stmt = stmt.order_by(InspectionFollowUp.created_at.desc(), InspectionFollowUp.id.desc()).limit(
        limit + 1
    )
    rows = (await ctx.db.execute(stmt)).all()
    more = len(rows) > limit
    rows = rows[:limit]
    next_cursor = encode_cursor(rows[-1][13], str(rows[-1][0])) if more else None
    return Page[FollowUpOut](items=[_follow_up_out(r) for r in rows], next_cursor=next_cursor)


async def inspection_follow_ups(ctx: Ctx, inspection_id: UUID) -> list[FollowUpOut]:
    row, level = await visible_row(ctx, inspection_id)
    if level == "tenant":
        raise NotFound("inspection not found")
    rows = (
        await ctx.db.execute(
            _follow_up_query()
            .where(InspectionFollowUp.inspection_id == row.id)
            .order_by(InspectionFollowUp.created_at, InspectionFollowUp.id)
        )
    ).all()
    return [_follow_up_out(r) for r in rows]


async def follow_up_out(ctx: Ctx, follow_up_id: UUID) -> FollowUpOut:
    r = (
        await ctx.db.execute(_follow_up_query().where(InspectionFollowUp.id == follow_up_id))
    ).one()
    return _follow_up_out(r)


async def mark_done(ctx: Ctx, follow_up_id: UUID, note: str) -> None:
    """The managing side marks a follow-up done, once, with an optional note."""
    found = (
        await ctx.db.execute(
            select(InspectionFollowUp.inspection_id).where(InspectionFollowUp.id == follow_up_id)
        )
    ).scalar_one_or_none()
    if found is None:
        raise NotFound(FOLLOW_UP_NOT_FOUND)
    clean = note.strip()
    if len(clean) > MAX_NOTE:
        raise invalid("note", NOTE_TOO_LONG, None)
    row, _ = await visible_row(ctx, found)
    await _lock(ctx, row)
    done = (
        await ctx.db.execute(
            update(InspectionFollowUp)
            .where(InspectionFollowUp.id == follow_up_id, InspectionFollowUp.status == "open")
            .values(status="done", done_note=clean, done_by=ctx.user_id, done_at=func.now())
            .returning(InspectionFollowUp.id)
        )
    ).first()
    if done is None:
        raise Conflict(ALREADY_DONE)
    await repo.set_inspection(ctx.db, row.id, {})
    await repo.insert_update(
        ctx.db,
        {
            "agency_id": ctx.agency_id,
            "inspection_id": row.id,
            "author_user_id": ctx.user_id,
            "kind": "follow_up_done",
            "visibility": "landlords",
            "follow_up_id": follow_up_id,
            "body": clean,
        },
    )
    await _audit(
        ctx, "inspection.follow_up_done", row.id, follow_up_id=str(follow_up_id), issue_id=None
    )
````

Diff for `backend/app/inspections/router.py`:

````diff
diff --git a/backend/app/inspections/router.py b/backend/app/inspections/router.py
index 290d10f..c92ebd0 100644
--- a/backend/app/inspections/router.py
+++ b/backend/app/inspections/router.py
@@ -1,15 +1,25 @@
+from typing import Literal
 from uuid import UUID
 
-from fastapi import APIRouter, Depends, Request
+from fastapi import APIRouter, Depends, Request, Response
 
 from app.auth.deps import Ctx, require
 from app.cases import limits
+from app.core.documents import DocumentStore, get_documents
 from app.core.pagination import DEFAULT_LIMIT, Page, clamp_limit
 from app.core.ratelimit import rate_limit
-from app.inspections import service
+from app.evidence.schemas import EvidencePresignIn, EvidencePresignOut, FileOut
+from app.inspections import reports, service
 from app.inspections.schemas import (
+    AcknowledgedOut,
     Bucket,
+    CommentIn,
+    DraftIn,
+    DraftOut,
     DuePropertyOut,
+    FollowUpDoneIn,
+    FollowUpOut,
+    InspectionFilesIn,
     InspectionIn,
     InspectionListItem,
     InspectionOut,
@@ -21,9 +31,13 @@ from app.inspections.schemas import (
     LastMessageOut,
     PlanIn,
     PlanOut,
+    PublishIn,
     ReasonIn,
+    ReportListItem,
+    ReportOut,
     ResponseIn,
     ScheduleIn,
+    StartFromPreviousIn,
 )
 
 router = APIRouter(prefix="/api/v1", tags=["inspections"])
@@ -196,3 +210,164 @@ async def patch_inspection(
     out = await service.get_inspection(ctx, inspection_id)
     await _commit(request, ctx, None)
     return out
+
+
+def _files(request: Request) -> reports.Files | None:
+    """Pending scan results are read again when the document store is configured."""
+    if request.app.state.settings.documents_bucket:
+        return request.app.state.documents, request.app.state.scanner
+    return None
+
+
+@router.get("/inspections/{inspection_id}/draft", response_model=DraftOut)
+async def get_draft(inspection_id: UUID, request: Request, ctx: Ctx = Depends(_manage)) -> DraftOut:
+    files = _files(request)
+    out = await reports.get_draft(ctx, inspection_id, files)
+    if files is not None:
+        await ctx.db.commit()  # scan results read meanwhile
+    return out
+
+
+@router.put("/inspections/{inspection_id}/draft", response_model=DraftOut)
+async def save_draft(
+    inspection_id: UUID, body: DraftIn, request: Request, ctx: Ctx = Depends(_manage)
+) -> DraftOut:
+    out = await reports.save_draft(ctx, request, inspection_id, body)
+    await _commit(request, ctx, None)
+    return out
+
+
+@router.post("/inspections/{inspection_id}/draft/start-from-previous", response_model=DraftOut)
+async def start_from_previous(
+    inspection_id: UUID,
+    body: StartFromPreviousIn,
+    request: Request,
+    ctx: Ctx = Depends(_manage),
+) -> DraftOut:
+    out = await reports.start_from_previous(ctx, inspection_id, body)
+    await _commit(request, ctx, None)
+    return out
+
+
+@router.post("/inspections/{inspection_id}/files/presign", response_model=EvidencePresignOut)
+async def presign_inspection_file(
+    inspection_id: UUID,
+    body: EvidencePresignIn,
+    request: Request,
+    store: DocumentStore = Depends(get_documents),
+    ctx: Ctx = Depends(_manage),
+) -> EvidencePresignOut:
+    return await reports.presign(ctx, request, store, inspection_id, body)
+
+
+@router.post("/inspections/{inspection_id}/files", response_model=list[FileOut])
+async def attach_inspection_files(
+    inspection_id: UUID,
+    body: InspectionFilesIn,
+    request: Request,
+    ctx: Ctx = Depends(_manage),
+) -> list[FileOut]:
+    out = await reports.attach(ctx, request, inspection_id, body.file_ids)
+    await _commit(request, ctx, None)
+    return out
+
+
+@router.post("/inspections/{inspection_id}/reports", response_model=ReportOut, status_code=201)
+async def publish_report(
+    inspection_id: UUID, body: PublishIn, request: Request, ctx: Ctx = Depends(_manage)
+) -> ReportOut:
+    version = await reports.publish(ctx, request, inspection_id, body)
+    out = await reports.get_report(ctx, inspection_id, version)
+    await _commit(request, ctx, None)
+    return out
+
+
+@router.get("/inspections/{inspection_id}/reports", response_model=list[ReportListItem])
+async def list_reports(inspection_id: UUID, ctx: Ctx = Depends(_view)) -> list[ReportListItem]:
+    return await reports.list_reports(ctx, inspection_id)
+
+
+@router.get("/inspections/{inspection_id}/reports/{version}", response_model=ReportOut)
+async def get_report(
+    inspection_id: UUID, version: int, request: Request, ctx: Ctx = Depends(_view)
+) -> ReportOut:
+    files = _files(request)
+    out = await reports.get_report(ctx, inspection_id, version, files)
+    if files is not None:
+        await ctx.db.commit()
+    return out
+
+
+@router.post("/inspections/{inspection_id}/reports/{version}/share", response_model=ReportOut)
+async def share_report(
+    inspection_id: UUID, version: int, request: Request, ctx: Ctx = Depends(_manage)
+) -> ReportOut:
+    await reports.share(ctx, inspection_id, version)
+    out = await reports.get_report(ctx, inspection_id, version)
+    await _commit(request, ctx, None)
+    return out
+
+
+@router.post(
+    "/inspections/{inspection_id}/reports/{version}/acknowledge",
+    response_model=AcknowledgedOut,
+    status_code=201,
+)
+async def acknowledge_report(
+    inspection_id: UUID,
+    version: int,
+    request: Request,
+    response: Response,
+    ctx: Ctx = Depends(require("inspections.respond")),
+) -> AcknowledgedOut:
+    at, new = await reports.acknowledge(ctx, inspection_id, version)
+    await _commit(request, ctx, None)
+    if not new:
+        response.status_code = 200  # a repeat keeps the first time (spec 7.4)
+    return AcknowledgedOut(acknowledged_at=at)
+
+
+@router.post(
+    "/inspections/{inspection_id}/comments",
+    response_model=InspectionUpdateOut,
+    status_code=201,
+    dependencies=WRITE_LIMIT,
+)
+async def comment_on_inspection(
+    inspection_id: UUID, body: CommentIn, request: Request, ctx: Ctx = Depends(_view)
+) -> InspectionUpdateOut:
+    await limits.check(request, "inspection-update", ctx.user_id)
+    update_id = await reports.comment(ctx, inspection_id, body)
+    out = await service.update_out(ctx, inspection_id, update_id)
+    await _commit(request, ctx, "inspection-update")
+    return out
+
+
+@router.get("/inspections/{inspection_id}/follow-ups", response_model=list[FollowUpOut])
+async def inspection_follow_ups(
+    inspection_id: UUID, ctx: Ctx = Depends(_view)
+) -> list[FollowUpOut]:
+    return await reports.inspection_follow_ups(ctx, inspection_id)
+
+
+@router.get("/inspection-follow-ups", response_model=Page[FollowUpOut])
+async def list_follow_ups(
+    status: Literal["open", "done"] | None = None,
+    property_id: UUID | None = None,
+    limit: int = DEFAULT_LIMIT,
+    cursor: str | None = None,
+    ctx: Ctx = Depends(_view),
+) -> Page[FollowUpOut]:
+    return await reports.list_follow_ups(
+        ctx, status=status, property_id=property_id, limit=clamp_limit(limit), cursor=cursor
+    )
+
+
+@router.post("/inspection-follow-ups/{follow_up_id}/done", response_model=FollowUpOut)
+async def follow_up_done(
+    follow_up_id: UUID, body: FollowUpDoneIn, request: Request, ctx: Ctx = Depends(_manage)
+) -> FollowUpOut:
+    await reports.mark_done(ctx, follow_up_id, body.note)
+    out = await reports.follow_up_out(ctx, follow_up_id)
+    await _commit(request, ctx, None)
+    return out
````

Diff for `backend/app/inspections/schemas.py`:

````diff
diff --git a/backend/app/inspections/schemas.py b/backend/app/inspections/schemas.py
index e0f069c..13cd585 100644
--- a/backend/app/inspections/schemas.py
+++ b/backend/app/inspections/schemas.py
@@ -1,10 +1,12 @@
 from datetime import date, datetime, time
-from typing import Literal
+from typing import Any, Literal
 from uuid import UUID
 
 from pydantic import BaseModel, Field
 
 from app.cases.schemas import CasePersonOut
+from app.evidence.schemas import FileOut
+from app.inspections.content import ContentIn
 
 InspectionStatus = Literal["requested", "scheduled", "completed", "cancelled", "missed"]
 InspectionPurpose = Literal["routine", "check_in", "check_out", "other"]
@@ -176,3 +178,121 @@ class LastMessageOut(BaseModel):
     """The message to the tenants used last in the workspace (prefills the form, spec D7)."""
 
     notice_message: str
+
+
+class DraftIn(BaseModel):
+    """`revision` is 0 for the first save, then the revision last read (spec 5.4)."""
+
+    revision: int = Field(ge=0)
+    conducted_on: date | None = None
+    attendees: str = Field(default="", max_length=20000)
+    tenant_present: Literal["yes", "no", "not_recorded"] = "not_recorded"
+    summary: str = Field(default="", max_length=50000)
+    content: ContentIn = Field(default_factory=ContentIn)
+
+
+class StartFromPreviousIn(BaseModel):
+    revision: int = Field(ge=0)
+    include: Literal["rooms", "rooms_and_notes"]
+
+
+class DraftOut(BaseModel):
+    """The draft (or, before the first save, the starter rooms with `revision` 0). `files` are
+    every photo and file linked to the inspection, for the editor's gallery."""
+
+    revision: int
+    conducted_on: date | None
+    attendees: str
+    tenant_present: Literal["yes", "no", "not_recorded"]
+    summary: str
+    content: dict[str, Any]
+    files: list[FileOut]
+    next_version: int
+    can_start_from_previous: bool
+    updated_at: datetime | None
+    updated_by_name: str | None
+
+
+class InspectionFilesIn(BaseModel):
+    file_ids: list[UUID] = Field(min_length=1, max_length=50)
+
+
+class PublishIn(BaseModel):
+    revision: int = Field(ge=0)
+    change_note: str = Field(default="", max_length=20000)
+    share_with_tenants: bool = False
+
+
+class AcknowledgementOut(BaseModel):
+    name: str
+    role_label: str
+    is_me: bool
+    acknowledged_at: datetime
+
+
+class AcknowledgedOut(BaseModel):
+    acknowledged_at: datetime
+
+
+class ReportListItem(BaseModel):
+    version: int
+    conducted_on: date
+    published_at: datetime
+    published_by: str  # the name, or the role label for tenants (D24)
+    shared_with_tenants_at: datetime | None
+    change_note: str
+    observations_total: int
+    my_acknowledgement: datetime | None
+    purged: bool
+
+
+class ReportOut(ReportListItem):
+    """A published version. Photos are listed once in `files` and referred to by id in
+    `content`."""
+
+    attendees: str
+    tenant_present: Literal["yes", "no", "not_recorded"]
+    summary: str
+    content: dict[str, Any]
+    files: list[FileOut]
+    observations_new: int
+    acknowledgements: list[AcknowledgementOut]
+    total_versions: int  # the versions the caller can see
+    latest: bool
+    can_acknowledge: bool
+    can_share: bool
+
+
+class CommentIn(BaseModel):
+    body: str = Field(max_length=20000)
+    report_version: int | None = None
+    audience: Literal["landlords", "everyone"] = "landlords"  # the managing side only
+
+
+class FollowUpIssueOut(BaseModel):
+    id: UUID
+    reference: str
+    status: str
+
+
+class FollowUpOut(BaseModel):
+    id: UUID
+    inspection_id: UUID
+    inspection_reference: str
+    property_id: UUID
+    address: str
+    room_name: str
+    observation_text: str
+    severity: str | None
+    raised_in_version: int
+    in_latest_version: bool
+    status: Literal["open", "done"]
+    done_note: str
+    done_by_name: str | None
+    done_at: datetime | None
+    issue: FollowUpIssueOut | None  # an issue created from it (8b-2)
+    created_at: datetime
+
+
+class FollowUpDoneIn(BaseModel):
+    note: str = Field(default="", max_length=20000)
````

- [ ] **Step 4: Run the tests and the gate**

```bash
cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest -q --deselect tests/integration/test_deps.py::test_rotated_token_is_saved_even_if_the_request_is_cancelled
```

Expected: the full backend suite passes (1,503 tests in the verified build).

- [ ] **Step 5: Commit**

```bash
git add backend/app/inspections/content.py backend/app/inspections/reports.py backend/app/inspections/router.py backend/app/inspections/schemas.py backend/tests/integration/test_inspection_reports_api.py backend/tests/isolation/test_isolation_matrix.py
git commit -m "feat(inspections): drafts, photos, published versions, sharing, acknowledgements, comments and follow-ups" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```

### Task B-5: Notifications, emails and the purged-target rule in the centre

Spec section 9 on the 7a service: the category `inspections`, the target type `inspection` (and `inspection_summary` in the schema literals, for 8b-2), ten types with their recipients (never the actor), the read-to-unread rule for `reply` and `comment` emails, in-app only for `missed` and `acknowledged`, and a composer whose subject is the title and whose body names only the reference and the address (tenant proposals add one line inviting a reply). The centre gains the titles and the `/inspections/{id}` link, and `_targets` skips purged inspections, issues and complaints so their entries show the "no longer available" title. The router sends every email after the commit.

**Files:**

- Create: `backend/app/inspections/notify.py`
- Modify: `backend/app/inspections/reports.py`
- Modify: `backend/app/inspections/router.py`
- Modify: `backend/app/notifications/centre.py`
- Modify: `backend/app/notifications/models.py`
- Modify: `backend/app/notifications/schemas.py`
- Create: `backend/tests/integration/test_inspection_notifications_api.py`
- Modify: `backend/tests/integration/test_notifications_api.py`

**Interfaces:**

- `app.inspections.notify`: `CATEGORY`, `TARGET`, the ten type constants, `responsible(ctx, row)`, `tenants(ctx, row)`, `landlords(ctx, row)`, `requested`, `proposed(ctx, row, type_)`, `cancelled(ctx, row, *, declined)`, `reply`, `missed`, `published(ctx, row, *, shared)`, `report_shared`, `comment(ctx, row, level, visibility)`, `acknowledged(ctx, row, version)`, `compose(db, job, app_url)` (registered).
- `app.notifications.models`: `CATEGORIES` and `TARGET_TYPES` widened; `app.notifications.centre.TITLES` and `CASE_LINKS` gain the inspection entries.

- [ ] **Step 1: Write the tests**

New file `backend/tests/integration/test_inspection_notifications_api.py`:

````python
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
````

Diff for `backend/tests/integration/test_notifications_api.py`:

````diff
diff --git a/backend/tests/integration/test_notifications_api.py b/backend/tests/integration/test_notifications_api.py
index c37e0dc..4765388 100644
--- a/backend/tests/integration/test_notifications_api.py
+++ b/backend/tests/integration/test_notifications_api.py
@@ -279,6 +279,7 @@ async def test_preferences_default_on_are_per_person_audited_and_validated(
             {"category": "messages", "email_enabled": True},
             {"category": "issues", "email_enabled": True},
             {"category": "complaints", "email_enabled": True},
+            {"category": "inspections", "email_enabled": True},
         ]
     }
     r = await client.put(
````

- [ ] **Step 2: Run them and see them fail**

```bash
cd backend && uv run pytest tests/integration/test_inspection_notifications_api.py tests/integration/test_notifications_api.py -q
```

Expected: 7 failed, 9 passed in the verified run: no inspection notifications are written, and the preference list has no `inspections` category.

- [ ] **Step 3: Implement**

New file `backend/app/inspections/notify.py`:

````python
"""Inspection notifications (spec 8b, section 9). Rows store no text; titles and emails name
the reference and the address only, never a date, time, message, note, reason, observation,
comment, file name, count or person. Words such as "proposed" are chosen so that nothing
suggests a visit is a right. The actor is never notified (the shared service drops them).

"Tenants of the tenancy" are people on it who hold an active `tenant` membership. The
"responsible manager" is the inspection's scheduler while they still hold
`inspections.manage`, otherwise every holder of `inspections.manage`.
"""

from collections.abc import Iterable
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.access.models import Membership, Role
from app.auth.deps import Ctx
from app.cases.counters import format_reference
from app.cases.notify import with_unread
from app.cases.people import active_holders, is_active_holder
from app.inspections import repository as repo
from app.inspections.models import Inspection, InspectionReport
from app.notifications.centre import CASE_LINKS, TITLES
from app.notifications.service import PendingEmail, notify, register_composer
from app.properties.address import property_address_expr
from app.properties.models import Property, PropertyLandlord
from app.tenancies.models import TenancyTenant

CATEGORY = "inspections"
TARGET = "inspection"
MANAGE = "inspections.manage"
REQUESTED = "inspection.requested"
PROPOSED = "inspection.proposed"
RESCHEDULED = "inspection.rescheduled"
CANCELLED = "inspection.cancelled"
REPLY = "inspection.reply"
MISSED = "inspection.missed"
REPORT_PUBLISHED = "inspection.report_published"
REPORT_SHARED = "inspection.report_shared"
COMMENT = "inspection.comment"
ACKNOWLEDGED = "inspection.acknowledged"
TYPES = (
    REQUESTED,
    PROPOSED,
    RESCHEDULED,
    CANCELLED,
    REPLY,
    MISSED,
    REPORT_PUBLISHED,
    REPORT_SHARED,
    COMMENT,
    ACKNOWLEDGED,
)
REPLY_LINE = "You can reply in the app to say whether this time suits you.\n\n"


async def _managers(ctx: Ctx) -> list[UUID]:
    return list((await ctx.db.execute(active_holders(MANAGE, ctx.agency_id))).scalars())


async def responsible(ctx: Ctx, row: repo.InspectionRow) -> list[UUID]:
    if row.scheduled_by is not None and await is_active_holder(
        ctx.db, ctx.agency_id, row.scheduled_by, MANAGE
    ):
        return [row.scheduled_by]
    return await _managers(ctx)


async def tenants(ctx: Ctx, row: repo.InspectionRow) -> list[UUID]:
    if row.tenancy_id is None:
        return []
    rows = await ctx.db.execute(
        select(TenancyTenant.user_id)
        .join(Membership, Membership.user_id == TenancyTenant.user_id)
        .join(Role, Role.id == Membership.role_id)
        .where(
            TenancyTenant.tenancy_id == row.tenancy_id,
            Membership.agency_id == ctx.agency_id,
            Membership.status == "active",
            Role.key == "tenant",
        )
        .distinct()
    )
    return [u for u in rows.scalars() if u is not None]


async def landlords(ctx: Ctx, row: repo.InspectionRow) -> list[UUID]:
    rows = await ctx.db.execute(
        select(PropertyLandlord.user_id).where(PropertyLandlord.property_id == row.property_id)
    )
    return list(rows.scalars())


def _requester(row: repo.InspectionRow) -> list[UUID]:
    return [row.requested_by] if row.requested_by is not None else []


async def _send(
    ctx: Ctx,
    recipients: Iterable[UUID],
    type_: str,
    row: repo.InspectionRow,
    *,
    email_to: set[UUID] | None = None,
    **extra: str | None,
) -> list[PendingEmail]:
    return await notify(
        ctx, recipients, type_, CATEGORY, TARGET, row.id, email_to=email_to, **extra
    )


async def requested(ctx: Ctx, row: repo.InspectionRow) -> list[PendingEmail]:
    return await _send(ctx, [*(await _managers(ctx)), *(await landlords(ctx, row))], REQUESTED, row)


async def proposed(ctx: Ctx, row: repo.InspectionRow, type_: str) -> list[PendingEmail]:
    """A visit proposed for today or later (`proposed`), or moved (`rescheduled`): tenants
    (whose email says they can reply), landlords and the requester."""
    household = await tenants(ctx, row)
    pending = await _send(ctx, household, type_, row, reply="yes")
    others = [u for u in [*(await landlords(ctx, row)), *_requester(row)] if u not in household]
    return pending + await _send(ctx, others, type_, row)


async def cancelled(ctx: Ctx, row: repo.InspectionRow, *, declined: bool) -> list[PendingEmail]:
    household = [] if declined else await tenants(ctx, row)
    recipients = [*household, *(await landlords(ctx, row)), *_requester(row)]
    return await _send(ctx, recipients, CANCELLED, row)


async def reply(ctx: Ctx, row: repo.InspectionRow) -> list[PendingEmail]:
    """Emailed to the responsible manager (read-to-unread rule), in-app for landlords."""
    managers = await responsible(ctx, row)
    recipients = [*managers, *(await landlords(ctx, row))]
    waiting = await with_unread(ctx.db, REPLY, row.id, recipients)
    return await _send(
        ctx, recipients, REPLY, row, email_to={u for u in managers if u not in waiting}
    )


async def missed(ctx: Ctx, row: repo.InspectionRow) -> list[PendingEmail]:
    return await _send(ctx, await landlords(ctx, row), MISSED, row, email_to=set())


async def published(ctx: Ctx, row: repo.InspectionRow, *, shared: bool) -> list[PendingEmail]:
    pending = await _send(ctx, await landlords(ctx, row), REPORT_PUBLISHED, row)
    return pending + (await report_shared(ctx, row) if shared else [])


async def report_shared(ctx: Ctx, row: repo.InspectionRow) -> list[PendingEmail]:
    return await _send(ctx, await tenants(ctx, row), REPORT_SHARED, row)


async def _latest_publisher(ctx: Ctx, row: repo.InspectionRow) -> list[UUID]:
    publisher = (
        await ctx.db.execute(
            select(InspectionReport.published_by)
            .where(InspectionReport.inspection_id == row.id)
            .order_by(InspectionReport.version_no.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if publisher is not None and await is_active_holder(ctx.db, ctx.agency_id, publisher, MANAGE):
        return [publisher]
    return await responsible(ctx, row)


async def comment(
    ctx: Ctx, row: repo.InspectionRow, level: str, visibility: str
) -> list[PendingEmail]:
    """Tenant comments reach the managing side and landlords; landlord comments the managing
    side; managing-side comments the landlords, and the tenants when written for everyone.
    Landlord comments never reach tenants. Emails follow the read-to-unread rule."""
    if level == "tenant":
        recipients = [*(await _latest_publisher(ctx, row)), *(await landlords(ctx, row))]
    elif level == "landlord":
        recipients = await _latest_publisher(ctx, row)
    else:
        recipients = await landlords(ctx, row)
        if visibility == "everyone":
            recipients += await tenants(ctx, row)
    waiting = await with_unread(ctx.db, COMMENT, row.id, recipients)
    return await _send(
        ctx, recipients, COMMENT, row, email_to={u for u in recipients if u not in waiting}
    )


async def acknowledged(ctx: Ctx, row: repo.InspectionRow, version: int) -> list[PendingEmail]:
    publisher = (
        await ctx.db.execute(
            select(InspectionReport.published_by).where(
                InspectionReport.inspection_id == row.id, InspectionReport.version_no == version
            )
        )
    ).scalar_one()
    return await _send(ctx, [publisher], ACKNOWLEDGED, row, email_to=set())


async def compose(db: AsyncSession, job: PendingEmail, app_url: str) -> tuple[str, str] | None:
    """Subject = the in-app title; body: the title, the reply line for a tenant's proposed or
    moved visit, and the link (spec 9.2). None when the inspection is gone or purged."""
    found = (
        await db.execute(
            select(property_address_expr(), Inspection.reference_no, Inspection.purged_at)
            .join(Property, Property.id == Inspection.property_id)
            .where(Inspection.id == job.target_id)
        )
    ).one_or_none()
    if found is None or found[2] is not None:
        return None
    address, number, _ = found
    title = TITLES[job.type].format(address=address, reference=format_reference(TARGET, number))
    line = REPLY_LINE if job.extra.get("reply") else ""
    link = CASE_LINKS[TARGET].format(id=job.target_id)
    return title, f"{title}.\n\n{line}Sign in to see it: {app_url}{link}\n"


for _type in TYPES:
    register_composer(_type, compose)
````

Diff for `backend/app/inspections/reports.py`:

````diff
diff --git a/backend/app/inspections/reports.py b/backend/app/inspections/reports.py
index 7c4ba61..4cdc677 100644
--- a/backend/app/inspections/reports.py
+++ b/backend/app/inspections/reports.py
@@ -348,11 +348,13 @@ async def attach(
 # ---- Publishing (spec 7.4) ----
 
 
-async def publish(ctx: Ctx, request: Request, inspection_id: UUID, body: PublishIn) -> int:
+async def publish(
+    ctx: Ctx, request: Request, inspection_id: UUID, body: PublishIn
+) -> tuple[int, bool]:
     """One transaction: lock the inspection and the draft, check the revision, validate for
     publication, check the files, insert the next version, create follow-ups, complete the
     inspection on the first version, recompute the plan, write the timeline and the audit.
-    Returns the version number. The caller notifies and commits."""
+    Returns the version number and whether it was shared. The caller notifies and commits."""
     row, level = await visible_row(ctx, inspection_id)
     _manage_only(level)
     status = await _editable(ctx, row)
@@ -451,7 +453,7 @@ async def publish(ctx: Ctx, request: Request, inspection_id: UUID, body: Publish
         observations_new=sum(1 for o in observations if o not in known),
         follow_ups_created=created,
     )
-    return version
+    return version, share
 
 
 # ---- Reading versions ----
@@ -676,7 +678,7 @@ async def acknowledge(ctx: Ctx, inspection_id: UUID, version: int) -> tuple[date
     return first, False
 
 
-async def comment(ctx: Ctx, inspection_id: UUID, body: CommentIn) -> UUID:
+async def comment(ctx: Ctx, inspection_id: UUID, body: CommentIn) -> tuple[UUID, Level, str]:
     """D14: the managing side chooses the audience; landlords' comments are for the managing
     side and landlords; tenants comment when comments are on, on a shared version, while the
     tenancy is active, and everyone who can see the inspection reads them."""
@@ -722,7 +724,7 @@ async def comment(ctx: Ctx, inspection_id: UUID, body: CommentIn) -> UUID:
         visibility=visibility,
         report_version=body.report_version,
     )
-    return update_id
+    return update_id, level, visibility
 
 
 # ---- Follow-ups (spec 7.5) ----
````

Diff for `backend/app/inspections/router.py`:

````diff
diff --git a/backend/app/inspections/router.py b/backend/app/inspections/router.py
index c92ebd0..f245b95 100644
--- a/backend/app/inspections/router.py
+++ b/backend/app/inspections/router.py
@@ -1,4 +1,4 @@
-from typing import Literal
+from typing import Any, Literal
 from uuid import UUID
 
 from fastapi import APIRouter, Depends, Request, Response
@@ -9,7 +9,7 @@ from app.core.documents import DocumentStore, get_documents
 from app.core.pagination import DEFAULT_LIMIT, Page, clamp_limit
 from app.core.ratelimit import rate_limit
 from app.evidence.schemas import EvidencePresignIn, EvidencePresignOut, FileOut
-from app.inspections import reports, service
+from app.inspections import notify, reports, service
 from app.inspections.schemas import (
     AcknowledgedOut,
     Bucket,
@@ -39,6 +39,7 @@ from app.inspections.schemas import (
     ScheduleIn,
     StartFromPreviousIn,
 )
+from app.notifications.service import PendingEmail, deliver
 
 router = APIRouter(prefix="/api/v1", tags=["inspections"])
 _view = require("inspections.view")
@@ -49,11 +50,24 @@ _arrange = require("inspections.manage", "inspections.request")
 WRITE_LIMIT = [Depends(rate_limit("case-write", "rate_limit_auth_per_minute"))]
 
 
-async def _commit(request: Request, ctx: Ctx, limit: limits.Kind | None) -> None:
-    """Commit, then count the hourly limit (never before the commit)."""
+async def _commit(
+    request: Request,
+    ctx: Ctx,
+    limit: limits.Kind | None,
+    pending: list[PendingEmail] | None = None,
+) -> None:
+    """Commit, count the hourly limit, then send the emails (never before the commit)."""
     await ctx.db.commit()
     if limit is not None:
         await limits.count(request, limit, ctx.user_id)
+    if pending:
+        settings = request.app.state.settings
+        await deliver(ctx, request.app.state.email, settings.app_base_url, pending)
+
+
+async def _row(ctx: Ctx, inspection_id: UUID) -> Any:
+    row, _ = await service.visible_row(ctx, inspection_id)
+    return row
 
 
 @router.get("/properties/{property_id}/inspection-plan", response_model=PlanOut)
@@ -122,9 +136,15 @@ async def create_inspection(
     body: InspectionIn, request: Request, ctx: Ctx = Depends(_arrange)
 ) -> InspectionOut:
     await limits.check(request, "inspection", ctx.user_id)
-    inspection_id, _ = await service.create_inspection(ctx, body)
+    inspection_id, proposed = await service.create_inspection(ctx, body)
+    row = await _row(ctx, inspection_id)
+    pending = []
+    if row.status == "requested":
+        pending = await notify.requested(ctx, row)
+    elif proposed:  # a visit that already took place notifies nobody (spec 7.2)
+        pending = await notify.proposed(ctx, row, notify.PROPOSED)
     out = await service.get_inspection(ctx, inspection_id)
-    await _commit(request, ctx, "inspection")
+    await _commit(request, ctx, "inspection", pending)
     return out
 
 
@@ -147,9 +167,13 @@ async def list_inspection_updates(
 async def schedule_inspection(
     inspection_id: UUID, body: ScheduleIn, request: Request, ctx: Ctx = Depends(_manage)
 ) -> InspectionOut:
-    await service.schedule(ctx, inspection_id, body)
+    kind, proposed = await service.schedule(ctx, inspection_id, body)
+    pending = []
+    if proposed:
+        type_ = notify.PROPOSED if kind == "scheduled" else notify.RESCHEDULED
+        pending = await notify.proposed(ctx, await _row(ctx, inspection_id), type_)
     out = await service.get_inspection(ctx, inspection_id)
-    await _commit(request, ctx, None)
+    await _commit(request, ctx, None, pending)
     return out
 
 
@@ -158,8 +182,9 @@ async def cancel_inspection(
     inspection_id: UUID, body: ReasonIn, request: Request, ctx: Ctx = Depends(_manage)
 ) -> InspectionOut:
     await service.cancel(ctx, inspection_id, body)
+    pending = await notify.cancelled(ctx, await _row(ctx, inspection_id), declined=False)
     out = await service.get_inspection(ctx, inspection_id)
-    await _commit(request, ctx, None)
+    await _commit(request, ctx, None, pending)
     return out
 
 
@@ -168,8 +193,9 @@ async def decline_inspection(
     inspection_id: UUID, body: ReasonIn, request: Request, ctx: Ctx = Depends(_manage)
 ) -> InspectionOut:
     await service.decline(ctx, inspection_id, body)
+    pending = await notify.cancelled(ctx, await _row(ctx, inspection_id), declined=True)
     out = await service.get_inspection(ctx, inspection_id)
-    await _commit(request, ctx, None)
+    await _commit(request, ctx, None, pending)
     return out
 
 
@@ -178,8 +204,9 @@ async def inspection_missed(
     inspection_id: UUID, body: ReasonIn, request: Request, ctx: Ctx = Depends(_manage)
 ) -> InspectionOut:
     await service.missed(ctx, inspection_id, body)
+    pending = await notify.missed(ctx, await _row(ctx, inspection_id))
     out = await service.get_inspection(ctx, inspection_id)
-    await _commit(request, ctx, None)
+    await _commit(request, ctx, None, pending)
     return out
 
 
@@ -197,8 +224,9 @@ async def respond_to_inspection(
 ) -> InspectionUpdateOut:
     await limits.check(request, "inspection-update", ctx.user_id)
     update_id = await service.respond(ctx, inspection_id, body)
+    pending = await notify.reply(ctx, await _row(ctx, inspection_id))
     out = await service.update_out(ctx, inspection_id, update_id)
-    await _commit(request, ctx, "inspection-update")
+    await _commit(request, ctx, "inspection-update", pending)
     return out
 
 
@@ -276,9 +304,10 @@ async def attach_inspection_files(
 async def publish_report(
     inspection_id: UUID, body: PublishIn, request: Request, ctx: Ctx = Depends(_manage)
 ) -> ReportOut:
-    version = await reports.publish(ctx, request, inspection_id, body)
+    version, shared = await reports.publish(ctx, request, inspection_id, body)
+    pending = await notify.published(ctx, await _row(ctx, inspection_id), shared=shared)
     out = await reports.get_report(ctx, inspection_id, version)
-    await _commit(request, ctx, None)
+    await _commit(request, ctx, None, pending)
     return out
 
 
@@ -303,8 +332,9 @@ async def share_report(
     inspection_id: UUID, version: int, request: Request, ctx: Ctx = Depends(_manage)
 ) -> ReportOut:
     await reports.share(ctx, inspection_id, version)
+    pending = await notify.report_shared(ctx, await _row(ctx, inspection_id))
     out = await reports.get_report(ctx, inspection_id, version)
-    await _commit(request, ctx, None)
+    await _commit(request, ctx, None, pending)
     return out
 
 
@@ -321,7 +351,10 @@ async def acknowledge_report(
     ctx: Ctx = Depends(require("inspections.respond")),
 ) -> AcknowledgedOut:
     at, new = await reports.acknowledge(ctx, inspection_id, version)
-    await _commit(request, ctx, None)
+    pending = []
+    if new:
+        pending = await notify.acknowledged(ctx, await _row(ctx, inspection_id), version)
+    await _commit(request, ctx, None, pending)
     if not new:
         response.status_code = 200  # a repeat keeps the first time (spec 7.4)
     return AcknowledgedOut(acknowledged_at=at)
@@ -337,9 +370,10 @@ async def comment_on_inspection(
     inspection_id: UUID, body: CommentIn, request: Request, ctx: Ctx = Depends(_view)
 ) -> InspectionUpdateOut:
     await limits.check(request, "inspection-update", ctx.user_id)
-    update_id = await reports.comment(ctx, inspection_id, body)
+    update_id, level, visibility = await reports.comment(ctx, inspection_id, body)
+    pending = await notify.comment(ctx, await _row(ctx, inspection_id), level, visibility)
     out = await service.update_out(ctx, inspection_id, update_id)
-    await _commit(request, ctx, "inspection-update")
+    await _commit(request, ctx, "inspection-update", pending)
     return out
 
 
````

Diff for `backend/app/notifications/centre.py`:

````diff
diff --git a/backend/app/notifications/centre.py b/backend/app/notifications/centre.py
index 209bfe0..c7f45fe 100644
--- a/backend/app/notifications/centre.py
+++ b/backend/app/notifications/centre.py
@@ -16,6 +16,7 @@ from app.cases.counters import format_reference
 from app.complaints.models import Complaint
 from app.core.errors import NotFound
 from app.core.pagination import Page, decode_id_cursor, encode_cursor
+from app.inspections.models import Inspection
 from app.issues.models import Issue
 from app.messages.models import Conversation
 from app.notifications.models import (
@@ -58,9 +59,30 @@ TITLES = {
     "complaint.assigned": "Complaint {reference} has been assigned to you",
     "complaint.internal_note": "New internal note on complaint {reference}",
     "complaint.closed": "Complaint {reference} has been closed",
+    # Spec 8b, 9.2: the reference and the address only; "proposed", never a right of entry.
+    "inspection.requested": "An inspection of {address} has been requested ({reference})",
+    "inspection.proposed": "An inspection visit to {address} has been proposed ({reference})",
+    "inspection.rescheduled": (
+        "The proposed inspection visit to {address} has changed ({reference})"
+    ),
+    "inspection.cancelled": "The inspection of {address} has been cancelled ({reference})",
+    "inspection.reply": "The tenant has replied about inspection {reference} at {address}",
+    "inspection.missed": "Inspection {reference} at {address} did not go ahead",
+    "inspection.report_published": "A new inspection report for {address} is ready ({reference})",
+    "inspection.report_shared": (
+        "An inspection report for {address} has been shared with you ({reference})"
+    ),
+    "inspection.comment": "New comment on inspection {reference} at {address}",
+    "inspection.acknowledged": (
+        "An inspection report for {address} has been acknowledged ({reference})"
+    ),
 }
 # Where each case target opens in the app.
-CASE_LINKS = {"issue": "/issues/{id}", "complaint": "/complaints/{id}"}
+CASE_LINKS = {
+    "issue": "/issues/{id}",
+    "complaint": "/complaints/{id}",
+    "inspection": "/inspections/{id}",
+}
 
 
 def _now() -> datetime:
@@ -89,12 +111,13 @@ async def _targets(ctx: Ctx, rows: list[Notification]) -> dict[UUID, tuple[str,
             .where(Conversation.id.in_(ids["conversation"]))
         )
         found.update({c_id: (address, subject) for c_id, address, subject in conversations})
-    for kind, model in (("issue", Issue), ("complaint", Complaint)):
+    # A purged case shows the "gone" title (spec 8b, 10.3; the 8a review follow-up).
+    for kind, model in (("issue", Issue), ("complaint", Complaint), ("inspection", Inspection)):
         if ids[kind]:
             cases = await ctx.db.execute(
                 select(model.id, property_address_expr(), model.reference_no)
                 .join(Property, Property.id == model.property_id)
-                .where(model.id.in_(ids[kind]))
+                .where(model.id.in_(ids[kind]), model.purged_at.is_(None))
             )
             found.update({c_id: (address, format_reference(kind, n)) for c_id, address, n in cases})
     return found
````

Diff for `backend/app/notifications/models.py`:

````diff
diff --git a/backend/app/notifications/models.py b/backend/app/notifications/models.py
index ac9a229..ddb87a4 100644
--- a/backend/app/notifications/models.py
+++ b/backend/app/notifications/models.py
@@ -8,8 +8,15 @@ from sqlalchemy.orm import Mapped, mapped_column
 from app.access.models import Base
 
 # Preference categories (spec D9); sub-projects 6, 8 and 9 add theirs with the check constraint.
-CATEGORIES = ("agreements", "messages", "issues", "complaints")
-TARGET_TYPES = ("agreement", "conversation", "issue", "complaint")
+CATEGORIES = ("agreements", "messages", "issues", "complaints", "inspections")
+TARGET_TYPES = (
+    "agreement",
+    "conversation",
+    "issue",
+    "complaint",
+    "inspection",
+    "inspection_summary",
+)
 CHANNELS = ("email",)
 # `skipped`: recipient erased or target gone; `suppressed`: the recipient's preference is off.
 DELIVERY_STATUSES = ("sent", "failed", "skipped", "suppressed")
````

Diff for `backend/app/notifications/schemas.py`:

````diff
diff --git a/backend/app/notifications/schemas.py b/backend/app/notifications/schemas.py
index 12d2109..468ecf5 100644
--- a/backend/app/notifications/schemas.py
+++ b/backend/app/notifications/schemas.py
@@ -4,7 +4,7 @@ from uuid import UUID
 
 from pydantic import BaseModel, Field
 
-NotificationCategory = Literal["agreements", "messages", "issues", "complaints"]
+NotificationCategory = Literal["agreements", "messages", "issues", "complaints", "inspections"]
 DeliveryStatus = Literal["sent", "failed", "skipped", "suppressed"]
 
 
@@ -15,7 +15,9 @@ class NotificationOut(BaseModel):
     id: UUID
     type: str
     category: NotificationCategory
-    target_type: Literal["agreement", "conversation", "issue", "complaint"]
+    target_type: Literal[
+        "agreement", "conversation", "issue", "complaint", "inspection", "inspection_summary"
+    ]
     target_id: UUID
     title: str
     link: str | None
````

- [ ] **Step 4: Run the tests and the gate**

```bash
cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest -q --deselect tests/integration/test_deps.py::test_rotated_token_is_saved_even_if_the_request_is_cancelled
```

Expected: the full backend suite passes (1,509 tests in the verified build).

- [ ] **Step 5: Commit**

```bash
git add backend/app/inspections/notify.py backend/app/inspections/reports.py backend/app/inspections/router.py backend/app/notifications/centre.py backend/app/notifications/models.py backend/app/notifications/schemas.py backend/tests/integration/test_inspection_notifications_api.py backend/tests/integration/test_notifications_api.py
git commit -m "feat(inspections): notifications, emails and the purged-target rule in the centre" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```

### Task B-6: Retention family, erase notice line and regenerated client types

Spec section 10. The family `inspections` joins the daily `purge-applications` job after `cases`, per agency with `each_agency`: expired inspections (closed, past `PP_INSPECTION_RETENTION_YEARS` after the later of the tenancy end and the last activity; never on an active tenancy, never `requested` or `scheduled`) are locked with `FOR UPDATE ... WHERE purged_at IS NULL`, their objects deleted and their draft, versions, updates, follow-up notes and text blanked, rows kept. Files linked but in neither the draft nor any version are deleted 7 days after upload (the row locked with `SKIP LOCKED`). Output gains `inspections_purged` and `unused_inspection_files_purged`; audit `inspection.purge` with counts. Erasure gains the notice "Inspection replies and comments they wrote are kept until {date}, then removed". Then the OpenAPI schema and both clients' types are regenerated for every schema change of B-2 to B-6, and the frontend evidence fixture gains the two new `FileOut` fields so the type-check passes.

**Files:**

- Modify: `backend/app/cli.py`
- Create: `backend/app/inspections/retention.py`
- Modify: `backend/app/people/erasure.py`
- Modify: `backend/app/people/repository.py`
- Create: `backend/tests/integration/test_inspections_retention.py`
- Modify: `backend/tests/integration/test_marketplace_reports.py`
- Modify: `backend/tests/integration/test_retention.py`
- Regenerate: `frontend/openapi.json`
- Regenerate: `frontend/src/api/schema.d.ts`
- Modify: `frontend/src/test/fixtures.ts`
- Regenerate: `public-site/src/api/schema.d.ts`

**Interfaces:**

- `app.inspections.retention`: `InspectionPurge(inspections, unused_files)`, `purge_agency_inspections(db, store, agency_id, *, now, years)`, `purge_inspections(engine, store, *, years, now=None) -> InspectionPurge`.
- `app.people.repository`: `KeptInspection`, `kept_inspections(db, user_id)`; `app.people.erasure.inspection_kept_until(kept, settings)`.
- `purge-applications` output gains `inspections_purged`, `unused_inspection_files_purged`.

- [ ] **Step 1: Write the tests**

New file `backend/tests/integration/test_inspections_retention.py`:

````python
import json
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.config import Settings
from app.inspections import retention
from app.inspections.retention import purge_inspections
from app.people.erasure import erase_notice, inspection_kept_until
from app.people.repository import KeptInspection
from tests.factories import (
    add_tenancy_tenant,
    audit_rows,
    create_agency,
    create_evidence,
    create_follow_up,
    create_inspection,
    create_inspection_report,
    create_inspection_update,
    create_membership,
    create_property,
    create_tenancy,
    create_user,
    observation,
    room,
)
from tests.fakes import FakeDocumentStore
from tests.integration.test_messages_erasure_retention import _one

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


async def _photo(
    engine: AsyncEngine, p: dict[str, Any], store: FakeDocumentStore, **kw: Any
) -> UUID:
    file_id = await create_evidence(
        engine, p["agency"], p["property"], p["staff"], subject_type="inspection", **kw
    )
    for suffix in ("", ".thumb"):
        store.objects[f"evidence/{p['agency']}/inspection/{file_id}{suffix}"] = b"x"
    return file_id


def _stored(store: FakeDocumentStore, p: dict[str, Any], file_id: UUID) -> bool:
    return f"evidence/{p['agency']}/inspection/{file_id}" in store.objects


async def _draft(engine: AsyncEngine, agency: UUID, inspection: UUID, file_ids: list[UUID]) -> None:
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        await conn.execute(
            text(
                "INSERT INTO inspection_drafts (agency_id, inspection_id, attendees, summary, "
                "tenant_present, content, file_ids, updated_by) SELECT :a, :i, 'Sam', 'Tidy', "
                "'yes', CAST(:c AS jsonb), CAST(:f AS uuid[]), created_by FROM inspections "
                "WHERE id = :i"
            ),
            {
                "a": agency,
                "i": inspection,
                "c": json.dumps({"rooms": [room(photo_ids=file_ids)], "meters": []}),
                "f": [str(f) for f in file_ids],
            },
        )


async def test_the_purge_blanks_expired_inspections_and_keeps_the_rest(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    p = await _people(migrator_engine)
    a, prop, staff = p["agency"], p["property"], p["staff"]
    store = FakeDocumentStore()
    ended = await create_tenancy(
        migrator_engine, a, prop, status="ended", start_date=date(2026, 1, 1)
    )
    other = await create_property(migrator_engine, a)
    running = await create_tenancy(
        migrator_engine, a, other, status="active", start_date=date(2026, 1, 1)
    )

    async def inspection(**kw: Any) -> UUID:
        values: dict[str, Any] = {"status": "completed", "last_activity_at": LONG_AGO}
        return await create_inspection(
            migrator_engine, a, kw.pop("prop", prop), staff, **(values | kw)
        )

    old = await inspection(tenancy_id=ended, notice_message="Key under the mat")
    flagged = uuid4()
    photo = await _photo(migrator_engine, p, store, inspection_id=old)
    report = await create_inspection_report(
        migrator_engine,
        a,
        old,
        staff,
        rooms=[room(observations=[observation("Damp", follow_up=True, observation_id=flagged)])],
        file_ids=[photo],
        shared=True,
    )
    await _draft(migrator_engine, a, old, [photo])
    await create_inspection_update(migrator_engine, a, old, p["tenant"], body="Fine by me")
    follow_up = await create_follow_up(migrator_engine, a, old, report, flagged, done_by=staff)
    await _exec_sql(
        migrator_engine,
        a,
        "INSERT INTO inspection_acknowledgements (agency_id, report_id, user_id) "
        "VALUES (:a, :r, :u)",
        r=report,
        u=p["tenant"],
    )
    on_running = await inspection(prop=other, tenancy_id=running)
    still_scheduled = await inspection(status="scheduled", planned_on=date(2026, 1, 9))
    property_level = await inspection(status="cancelled", closed_reason="Owner away")
    recent = await inspection(tenancy_id=ended, last_activity_at=NOW - timedelta(days=30))

    result = await purge_inspections(app_engine, store, years=6, now=NOW)
    assert result.inspections >= 2  # other agencies in the shared database may add more
    rows = await _one(
        migrator_engine,
        a,
        "SELECT id, purged_at IS NOT NULL, status, notice_message, closed_reason, reference_no "
        "FROM inspections WHERE agency_id = :a",
        a=a,
    )
    state = {r[0]: r[1:] for r in rows}
    assert {i: s[0] for i, s in state.items()} == {
        old: True,
        on_running: False,
        still_scheduled: False,
        property_level: True,
        recent: False,
    }
    assert state[old][1:4] == ("completed", "", "")  # status and reference kept, text blanked
    assert state[property_level][1:4] == ("cancelled", "", "")
    versions = await _one(
        migrator_engine,
        a,
        "SELECT version_no, observations_total, attendees, summary, content, file_ids, "
        "shared_with_tenants_at IS NOT NULL, purged_at IS NOT NULL FROM inspection_reports "
        "WHERE inspection_id = :i",
        i=old,
    )
    assert versions == [(1, 1, "", "", {"rooms": [], "meters": []}, [], True, True)]
    draft = await _one(
        migrator_engine,
        a,
        "SELECT attendees, summary, content, file_ids, purged_at IS NOT NULL "
        "FROM inspection_drafts WHERE inspection_id = :i",
        i=old,
    )
    assert draft == [("", "", {"rooms": [], "meters": []}, [], True)]
    bodies = await _one(
        migrator_engine,
        a,
        "SELECT body, blanked_at IS NOT NULL FROM inspection_updates WHERE inspection_id = :i",
        i=old,
    )
    assert bodies and all(b == ("", True) for b in bodies)
    done = await _one(
        migrator_engine,
        a,
        "SELECT status, done_note, done_at IS NOT NULL, purged_at IS NOT NULL "
        "FROM inspection_follow_ups WHERE id = :f",
        f=follow_up,
    )
    assert done == [("done", "", True, True)]
    acks = await _one(
        migrator_engine,
        a,
        "SELECT count(*) FROM inspection_acknowledgements WHERE report_id = :r",
        r=report,
    )
    assert acks == [(1,)]
    assert not _stored(store, p, photo)
    files = await _one(
        migrator_engine,
        a,
        "SELECT purged_at IS NOT NULL, display_filename FROM evidence_files WHERE id = :f",
        f=photo,
    )
    assert files == [(True, "")]
    audits = await audit_rows(migrator_engine, a, "inspection.purge")
    assert audits[0]["target_type"] is None
    assert audits[0]["metadata"] == {
        "inspections_purged": 2,
        "versions_blanked": 1,
        "updates_blanked": 3,
        "files_deleted": 1,
        "unused_files_deleted": 0,
    }
    # Idempotent: nothing more to do.
    await purge_inspections(app_engine, store, years=6, now=NOW)
    assert len(await audit_rows(migrator_engine, a, "inspection.purge")) == 1
    assert (
        await _one(
            migrator_engine,
            a,
            "SELECT count(*) FROM inspections WHERE purged_at IS NOT NULL AND agency_id = :a",
            a=a,
        )
    ) == [(2,)]


async def _exec_sql(engine: AsyncEngine, agency: UUID, sql: str, **params: Any) -> None:
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        await conn.execute(text(sql), {"a": agency} | params)


async def test_a_storage_failure_skips_the_inspection_until_the_next_run(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    p = await _people(migrator_engine)
    a = p["agency"]
    inspection = await create_inspection(
        migrator_engine,
        a,
        p["property"],
        p["staff"],
        status="cancelled",
        closed_reason="Away",
        last_activity_at=LONG_AGO,
    )
    await _photo(migrator_engine, p, FakeDocumentStore(), inspection_id=inspection)
    await purge_inspections(app_engine, None, years=6, now=NOW)
    rows = await _one(
        migrator_engine,
        a,
        "SELECT purged_at IS NULL, closed_reason FROM inspections WHERE id = :i",
        i=inspection,
    )
    assert rows == [(True, "Away")]


async def test_an_inspection_purged_meanwhile_is_skipped_under_the_lock(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The candidate list is read before the lock: the row is re-read locked, and a purged
    row (frozen by its guard) is left alone instead of failing the agency."""
    p = await _people(migrator_engine)
    a = p["agency"]
    inspection = await create_inspection(
        migrator_engine, a, p["property"], p["staff"], status="missed", last_activity_at=LONG_AGO
    )
    await _exec_sql(
        migrator_engine,
        a,
        "UPDATE inspections SET purged_at = now() WHERE id = :i",
        i=inspection,
    )

    async def stale(db: Any, cutoff: datetime) -> list[UUID]:
        return [inspection]

    monkeypatch.setattr(retention, "_expired", stale)
    # No exception: a guard violation would fail the agency and raise PurgeIncomplete.
    await purge_inspections(app_engine, FakeDocumentStore(), years=6, now=NOW)
    assert await audit_rows(migrator_engine, a, "inspection.purge") == []


async def test_unused_files_go_after_seven_days_and_used_ones_stay(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    p = await _people(migrator_engine)
    a = p["agency"]
    store = FakeDocumentStore()
    inspection = await create_inspection(migrator_engine, a, p["property"], p["staff"])
    week_ago = NOW - timedelta(days=8)
    in_draft = await _photo(
        migrator_engine, p, store, inspection_id=inspection, created_at=week_ago
    )
    in_report = await _photo(
        migrator_engine, p, store, inspection_id=inspection, created_at=week_ago
    )
    removed = await _photo(migrator_engine, p, store, inspection_id=inspection, created_at=week_ago)
    fresh = await _photo(
        migrator_engine, p, store, inspection_id=inspection, created_at=NOW - timedelta(days=2)
    )
    await _draft(migrator_engine, a, inspection, [in_draft])
    await create_inspection_report(migrator_engine, a, inspection, p["staff"], file_ids=[in_report])

    # While a draft save holds the inspection row the files are left for the next run.
    async with migrator_engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(a)})
        await conn.execute(
            text("SELECT id FROM inspections WHERE id = :i FOR UPDATE"), {"i": inspection}
        )
        await purge_inspections(app_engine, store, years=6, now=NOW)
    assert _stored(store, p, removed)

    assert (await purge_inspections(app_engine, store, years=6, now=NOW)).unused_files >= 1
    assert [_stored(store, p, f) for f in (in_draft, in_report, removed, fresh)] == [
        True,
        True,
        False,
        True,
    ]
    audits = await audit_rows(migrator_engine, a, "inspection.purge")
    assert audits[0]["metadata"]["unused_files_deleted"] == 1
    await purge_inspections(app_engine, store, years=6, now=NOW)
    assert len(await audit_rows(migrator_engine, a, "inspection.purge")) == 1  # nothing more


async def test_the_erase_notice_names_when_inspection_replies_go(
    migrator_engine: AsyncEngine, settings: Settings
) -> None:
    p = await _people(migrator_engine)
    a = p["agency"]
    tenancy = await create_tenancy(
        migrator_engine, a, p["property"], status="ended", start_date=date(2026, 3, 1)
    )
    await add_tenancy_tenant(migrator_engine, a, tenancy, user_id=p["tenant"], is_lead=True)
    inspection = await create_inspection(
        migrator_engine,
        a,
        p["property"],
        p["staff"],
        tenancy_id=tenancy,
        status="completed",
        last_activity_at=datetime(2026, 2, 1, tzinfo=UTC),
    )
    await create_inspection_update(
        migrator_engine, a, inspection, p["tenant"], kind="response", response="suits", body=""
    )
    async with migrator_engine.connect() as conn:
        async with AsyncSession(bind=conn) as db:
            await db.execute(text("SELECT set_config('app.agency_id', :a, false)"), {"a": str(a)})
            ended_on = (
                await db.execute(
                    text("SELECT ended_on FROM tenancies WHERE id = :t"), {"t": tenancy}
                )
            ).scalar_one()
            notice = await erase_notice(db, p["tenant"], settings)
    expected = max(ended_on, date(2026, 2, 1))
    day = date(expected.year + 6, expected.month, expected.day)
    assert notice is not None
    assert (
        f"Inspection replies and comments they wrote are kept until {day.day} {day:%B %Y}" in notice
    )


def test_inspection_retention_dates(settings: Settings) -> None:
    def until(**kw: Any) -> date | None:
        values: dict[str, Any] = {
            "tenancy_status": "ended",
            "ended_on": date(2027, 5, 1),
            "status": "completed",
            "last_activity_at": datetime(2027, 4, 1, tzinfo=UTC),
        }
        return inspection_kept_until(KeptInspection(**(values | kw)), settings)

    assert until() == date(2033, 5, 1)
    assert until(last_activity_at=datetime(2027, 9, 1, tzinfo=UTC)) == date(2033, 9, 1)
    assert until(tenancy_status="active", ended_on=None) is None
    assert until(status="scheduled") is None
    assert until(tenancy_status=None, ended_on=None) == date(2033, 4, 1)
````

Diff for `backend/tests/integration/test_marketplace_reports.py`:

````diff
diff --git a/backend/tests/integration/test_marketplace_reports.py b/backend/tests/integration/test_marketplace_reports.py
index 39df48f..e58781b 100644
--- a/backend/tests/integration/test_marketplace_reports.py
+++ b/backend/tests/integration/test_marketplace_reports.py
@@ -233,6 +233,8 @@ async def test_the_daily_purge_command_also_purges_reports(
         "cases_purged",
         "complaints_purged",
         "staged_evidence_purged",
+        "inspections_purged",
+        "unused_inspection_files_purged",
         "report_ip_hashes_cleared",
         "reports_deleted",
     }
````

Diff for `backend/tests/integration/test_retention.py`:

````diff
diff --git a/backend/tests/integration/test_retention.py b/backend/tests/integration/test_retention.py
index 081b87c..bcc13d1 100644
--- a/backend/tests/integration/test_retention.py
+++ b/backend/tests/integration/test_retention.py
@@ -240,6 +240,8 @@ async def test_cli_purge_applications_runs_as_app_user(
         "cases_purged": 0,
         "complaints_purged": 0,
         "staged_evidence_purged": 0,
+        "inspections_purged": 0,
+        "unused_inspection_files_purged": 0,
         "report_ip_hashes_cleared": 0,
         "reports_deleted": 0,
     }
````

Diff for `frontend/src/test/fixtures.ts`:

````diff
diff --git a/frontend/src/test/fixtures.ts b/frontend/src/test/fixtures.ts
index 9358ba3..d0a6bf8 100644
--- a/frontend/src/test/fixtures.ts
+++ b/frontend/src/test/fixtures.ts
@@ -667,6 +667,8 @@ export function evidenceFixture(overrides: Partial<Schemas["FileOut"]> = {}): Sc
     height: 1200,
     scan_status: "clean",
     has_thumbnail: true,
+    captured_at: null,
+    created_at: "2027-01-10T09:00:00Z",
     ...overrides,
   };
 }
````

- [ ] **Step 2: Run them and see them fail**

```bash
cd backend && uv run pytest tests/integration/test_inspections_retention.py tests/integration/test_retention.py tests/integration/test_marketplace_reports.py -q
```

Expected: collection stops with 1 error: there is no module `app.inspections.retention`.

- [ ] **Step 3: Implement**

Diff for `backend/app/cli.py`:

````diff
diff --git a/backend/app/cli.py b/backend/app/cli.py
index b280b34..95785a6 100644
--- a/backend/app/cli.py
+++ b/backend/app/cli.py
@@ -24,6 +24,7 @@ from app.core.config import Settings, get_settings
 from app.core.db import set_db_scope
 from app.core.documents import DocumentStore, S3DocumentStore
 from app.core.maintenance import PurgeIncomplete
+from app.inspections.retention import InspectionPurge, purge_inspections
 from app.marketplace.operators import (
     OperatorRefused,
     grant_operator,
@@ -197,6 +198,12 @@ async def _purge(settings: Settings, engine: AsyncEngine, documents: DocumentSto
                 complaint_years=settings.complaint_retention_years,
             ),
         )
+        inspections = await _family(
+            "inspections",
+            InspectionPurge(),
+            failed,
+            purge_inspections(engine, store, years=settings.inspection_retention_years),
+        )
     print(
         json.dumps(
             {
@@ -210,6 +217,8 @@ async def _purge(settings: Settings, engine: AsyncEngine, documents: DocumentSto
                 "cases_purged": cases.issues,
                 "complaints_purged": cases.complaints,
                 "staged_evidence_purged": cases.staged_evidence,
+                "inspections_purged": inspections.inspections,
+                "unused_inspection_files_purged": inspections.unused_files,
                 "report_ip_hashes_cleared": reports.ip_hashes_cleared,
                 "reports_deleted": reports.reports_deleted,
             }
````

New file `backend/app/inspections/retention.py`:

````python
"""Inspection retention (spec 8b, section 10.3): the `inspections` family of the daily
`purge-applications` job, one transaction per agency.

- Inspections on a tenancy that has ended are kept until `inspection_retention_years` after
  the later of the tenancy's end date and the inspection's last activity; those without a
  tenancy until that many years after their last activity. Only completed, cancelled and
  missed inspections are purged: never a requested or scheduled one, never one on a tenancy
  that has not ended.
- Each purge first locks the inspection row (`FOR UPDATE ... WHERE purged_at IS NULL`, the 8a
  follow-up N-1), then deletes every linked evidence object and thumbnail, and blanks the
  file names, the draft, every version's text and content, the timeline bodies, the
  follow-up notes and the inspection's own text. Rows stay, so references, purposes,
  statuses, dates, version numbers, observation counts and acknowledgement times remain. A
  storage failure skips that inspection until the next run.
- Files linked to an inspection but referenced by neither its draft nor any version are
  deleted 7 days after upload, with the inspection row locked (draft saves lock it too).
Idempotent: purged rows are skipped. Audit rows hold counts only.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, and_, exists, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.cases.retention import _audit_counts, _cutoff, _purge_files
from app.core.db import set_db_scope
from app.core.documents import DocumentStore
from app.core.maintenance import each_agency, raise_if_failed
from app.evidence.models import EvidenceFile
from app.inspections.models import (
    CLOSED_STATUSES,
    Inspection,
    InspectionDraft,
    InspectionFollowUp,
    InspectionReport,
    InspectionUpdate,
)
from app.tenancies.models import Tenancy

UNUSED_DAYS = 7
EMPTY_CONTENT: dict[str, Any] = {"rooms": [], "meters": []}


@dataclass
class InspectionPurge:
    inspections: int = 0
    unused_files: int = 0

    def add(self, other: "InspectionPurge") -> None:
        self.inspections += other.inspections
        self.unused_files += other.unused_files


@dataclass
class _Counts:
    inspections: int = 0
    versions: int = 0
    updates: int = 0
    files: int = 0
    unused_files: int = 0


async def _expired(db: AsyncSession, cutoff: datetime) -> list[UUID]:
    stmt = (
        select(Inspection.id)
        .outerjoin(Tenancy, Tenancy.id == Inspection.tenancy_id)
        .where(
            Inspection.purged_at.is_(None),
            Inspection.status.in_(CLOSED_STATUSES),
            Inspection.last_activity_at < cutoff,
            or_(
                Inspection.tenancy_id.is_(None),
                and_(Tenancy.status == "ended", Tenancy.ended_on < cutoff.date()),
            ),
        )
        .order_by(Inspection.id)
    )
    return list((await db.execute(stmt)).scalars())


async def _lock(db: AsyncSession, inspection_id: UUID, *, skip_locked: bool = False) -> bool:
    """Lock the inspection row; False when it is purged meanwhile (or held, when skipping)."""
    found = await db.execute(
        select(Inspection.id)
        .where(Inspection.id == inspection_id, Inspection.purged_at.is_(None))
        .with_for_update(skip_locked=skip_locked)
    )
    return found.scalar_one_or_none() is not None


async def _purge_inspection(
    db: AsyncSession, store: DocumentStore | None, inspection_id: UUID, counts: _Counts
) -> None:
    if not await _lock(db, inspection_id):
        return
    files = await _purge_files(
        db, store, EvidenceFile.inspection_id == inspection_id, "inspections"
    )
    if files is None:
        return
    blank = {"attendees": "", "summary": "", "content": EMPTY_CONTENT, "file_ids": []}
    await db.execute(
        update(InspectionDraft)
        .where(InspectionDraft.inspection_id == inspection_id, InspectionDraft.purged_at.is_(None))
        .values(**blank, purged_at=func.now())
    )
    versions = (
        await db.execute(
            update(InspectionReport)
            .where(
                InspectionReport.inspection_id == inspection_id,
                InspectionReport.purged_at.is_(None),
            )
            .values(**blank, change_note="", purged_at=func.now())
            .returning(InspectionReport.id)
        )
    ).all()
    blanked = (
        await db.execute(
            update(InspectionUpdate)
            .where(
                InspectionUpdate.inspection_id == inspection_id,
                InspectionUpdate.blanked_at.is_(None),
            )
            .values(body="", blanked_at=func.now())
            .returning(InspectionUpdate.id)
        )
    ).all()
    await db.execute(
        update(InspectionFollowUp)
        .where(
            InspectionFollowUp.inspection_id == inspection_id,
            InspectionFollowUp.purged_at.is_(None),
        )
        .values(done_note="", purged_at=func.now())
    )
    await db.execute(
        update(Inspection)
        .where(Inspection.id == inspection_id)
        .values(
            notice_message="",
            request_note="",
            closed_reason="",
            purpose_label="",
            purged_at=func.now(),
            updated_at=func.now(),
        )
    )
    counts.inspections += 1
    counts.versions += len(versions)
    counts.updates += len(blanked)
    counts.files += files


def _unused(inspection_id: UUID | None, before: datetime) -> Any:
    """Files of an inspection that neither its draft nor any version refers to."""
    target: ColumnElement[bool] = (
        EvidenceFile.inspection_id.is_not(None)
        if inspection_id is None
        else EvidenceFile.inspection_id == inspection_id
    )
    return and_(
        target,
        EvidenceFile.created_at < before,
        ~exists().where(
            InspectionDraft.inspection_id == EvidenceFile.inspection_id,
            EvidenceFile.id == func.any(InspectionDraft.file_ids),
        ),
        ~exists().where(
            InspectionReport.inspection_id == EvidenceFile.inspection_id,
            EvidenceFile.id == func.any(InspectionReport.file_ids),
        ),
    )


async def _purge_unused(
    db: AsyncSession, store: DocumentStore | None, before: datetime, counts: _Counts
) -> None:
    owners = (
        await db.execute(
            select(EvidenceFile.inspection_id)
            .where(_unused(None, before), EvidenceFile.purged_at.is_(None))
            .distinct()
        )
    ).scalars()
    for inspection_id in sorted(i for i in owners if i is not None):
        # A draft save holds the row: skip it until the next run rather than wait.
        if not await _lock(db, inspection_id, skip_locked=True):
            continue
        files = await _purge_files(db, store, _unused(inspection_id, before), "unused")
        counts.unused_files += files or 0


async def purge_agency_inspections(
    db: AsyncSession, store: DocumentStore | None, agency_id: UUID, *, now: datetime, years: int
) -> InspectionPurge:
    await set_db_scope(db, agency_id=agency_id)
    counts = _Counts()
    for inspection_id in await _expired(db, _cutoff(now, years)):
        await _purge_inspection(db, store, inspection_id, counts)
    await _purge_unused(db, store, now - timedelta(days=UNUSED_DAYS), counts)
    if counts.inspections or counts.unused_files:
        await _audit_counts(
            db,
            agency_id,
            "inspection.purge",
            inspections_purged=counts.inspections,
            versions_blanked=counts.versions,
            updates_blanked=counts.updates,
            files_deleted=counts.files,
            unused_files_deleted=counts.unused_files,
        )
    return InspectionPurge(counts.inspections, counts.unused_files)


async def purge_inspections(
    engine: AsyncEngine,
    store: DocumentStore | None,
    *,
    years: int,
    now: datetime | None = None,
) -> InspectionPurge:
    """One transaction per agency; returns the totals. Raises `PurgeIncomplete` (after the
    other agencies ran) if any agency failed."""
    moment = now or datetime.now(UTC)

    async def work(db: AsyncSession, agency_id: UUID) -> InspectionPurge:
        return await purge_agency_inspections(db, store, agency_id, now=moment, years=years)

    done, failed = await each_agency(engine, "inspections", work)
    total = InspectionPurge()
    for _agency_id, result in done:
        total.add(result)
    raise_if_failed("inspections", total, failed)
    return total
````

Diff for `backend/app/people/erasure.py`:

````diff
diff --git a/backend/app/people/erasure.py b/backend/app/people/erasure.py
index 5f9d337..26bef3f 100644
--- a/backend/app/people/erasure.py
+++ b/backend/app/people/erasure.py
@@ -44,6 +44,7 @@ from app.cases.retention import years_after
 from app.core.config import Settings
 from app.core.db import set_db_scope
 from app.core.errors import BadRequest, Conflict, NotFound
+from app.inspections.models import CLOSED_STATUSES
 from app.messages.models import ConversationRead
 from app.messages.retention import conversation_kept_until
 from app.notifications.models import Notification, NotificationPreference
@@ -168,13 +169,14 @@ async def erase_blockers(ctx: Ctx, user: repo.UserRecord) -> list[str]:
 
 async def erase_notice(db: AsyncSession, user_id: UUID, settings: Settings) -> str | None:
     """Why some of the person's data stays after erasure, in plain words (agreements spec
-    section 8, messages spec 10.2, issues and complaints spec 10.2)."""
+    section 8, messages spec 10.2, issues and complaints spec 10.2, inspections spec 10.2)."""
     parts = [
         p
         for p in (
             await _agreement_notice(db, user_id, settings),
             await _message_notice(db, user_id, settings),
             await _case_notice(db, user_id, settings),
+            await _inspection_notice(db, user_id, settings),
         )
         if p
     ]
@@ -251,6 +253,38 @@ async def _case_notice(db: AsyncSession, user_id: UUID, settings: Settings) -> s
     return f"Issues and complaints they reported are kept until {_day(max(dates))}, then removed"
 
 
+def inspection_kept_until(kept: repo.KeptInspection, settings: Settings) -> date | None:
+    """The last day an inspection is kept (spec 8b 10.3), or None while it can still change:
+    on a tenancy that has not ended, or requested or scheduled."""
+    years = settings.inspection_retention_years
+    if kept.status not in CLOSED_STATUSES:
+        return None
+    if kept.tenancy_status is None:
+        return years_after(kept.last_activity_at.date(), years)
+    if kept.tenancy_status != "ended" or kept.ended_on is None:
+        return None
+    return years_after(max(kept.ended_on, kept.last_activity_at.date()), years)
+
+
+async def _inspection_notice(db: AsyncSession, user_id: UUID, settings: Settings) -> str | None:
+    dates = []
+    for kept in await repo.kept_inspections(db, user_id):
+        until = inspection_kept_until(kept, settings)
+        if until is None:
+            event = "the tenancy ends" if kept.tenancy_status else "the inspection is closed"
+            return (
+                "Inspection replies and comments they wrote are kept until "
+                f"{settings.inspection_retention_years} years after {event}, then removed"
+            )
+        dates.append(until)
+    if not dates:
+        return None
+    return (
+        f"Inspection replies and comments they wrote are kept until {_day(max(dates))}, "
+        "then removed"
+    )
+
+
 async def _agreement_notice(db: AsyncSession, user_id: UUID, settings: Settings) -> str | None:
     dates = []
     for k in await repo.kept_agreements(db, user_id):
````

Diff for `backend/app/people/repository.py`:

````diff
diff --git a/backend/app/people/repository.py b/backend/app/people/repository.py
index 88c7302..4139993 100644
--- a/backend/app/people/repository.py
+++ b/backend/app/people/repository.py
@@ -13,6 +13,7 @@ from app.access.models import Agency, Membership, Permission, Role, User, role_p
 from app.agreements.models import CLOSED_STATUSES, Agreement, AgreementSigner
 from app.applications.models import OPEN_APPLICATION_STATUSES, Application, ApplicationPerson
 from app.complaints.models import Complaint
+from app.inspections.models import Inspection, InspectionUpdate
 from app.issues.models import Issue
 from app.messages.models import Conversation, Message
 from app.properties.address import property_address_expr
@@ -186,6 +187,33 @@ async def kept_cases(db: AsyncSession, user_id: UUID) -> list[KeptCase]:
     ]
 
 
+@dataclass(frozen=True)
+class KeptInspection:
+    """An inspection the person replied to or commented on, not yet purged (spec 8b 10.2)."""
+
+    tenancy_status: str | None
+    ended_on: date | None
+    status: str
+    last_activity_at: datetime
+
+
+async def kept_inspections(db: AsyncSession, user_id: UUID) -> list[KeptInspection]:
+    rows = await db.execute(
+        select(Tenancy.status, Tenancy.ended_on, Inspection.status, Inspection.last_activity_at)
+        .outerjoin(Tenancy, Tenancy.id == Inspection.tenancy_id)
+        .where(
+            Inspection.purged_at.is_(None),
+            Inspection.id.in_(
+                select(InspectionUpdate.inspection_id).where(
+                    InspectionUpdate.author_user_id == user_id,
+                    InspectionUpdate.kind.in_(("response", "comment")),
+                )
+            ),
+        )
+    )
+    return [KeptInspection(t, e, s, at) for t, e, s, at in rows]
+
+
 @dataclass(frozen=True)
 class KeptAgreement:
     status: str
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
export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"
(cd frontend && npm run typecheck) && (cd public-site && npm run typecheck)
```

Expected: the full backend suite passes (1,515 tests in the verified build); both type-checks pass on the regenerated types.

- [ ] **Step 6: Commit**

```bash
git add backend/app/cli.py backend/app/inspections/retention.py backend/app/people/erasure.py backend/app/people/repository.py backend/tests/integration/test_inspections_retention.py backend/tests/integration/test_marketplace_reports.py backend/tests/integration/test_retention.py frontend/openapi.json frontend/src/api/schema.d.ts frontend/src/test/fixtures.ts public-site/src/api/schema.d.ts
git commit -m "feat(inspections): retention family, erase notice line and regenerated client types" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```

