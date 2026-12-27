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
    later = await make(planned_on=TODAY + timedelta(days=200))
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

    assert await bucket("upcoming", w["staff"]) == {str(upcoming), str(later)}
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
        "upcoming": 2,
        "overdue": 1,
        "awaiting_report": 1,
        "requests": 1,
        "awaiting_acknowledgement": None,
        "replies_outstanding": None,
    }
    landlord = (await client.get("/api/v1/inspections/summary", headers=w["landlord_h"])).json()
    assert landlord == {
        "upcoming": 2,
        "overdue": 1,
        "awaiting_report": None,
        "requests": 1,
        "awaiting_acknowledgement": 2,
        "replies_outstanding": None,
    }
    tenant = (await client.get("/api/v1/inspections/summary", headers=w["tenant_h"])).json()
    assert tenant == {
        "upcoming": 2,
        "overdue": None,
        "awaiting_report": None,
        "requests": None,
        "awaiting_acknowledgement": 1,
        "replies_outstanding": 2,  # the visit in 14 days and the one in 200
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


async def test_the_last_message_follows_the_latest_proposal_not_other_changes(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    first = await _inspection(client, w, notice_message="First wording")
    await _inspection(client, w, notice_message="Second wording")
    url = f"/api/v1/inspections/{first['id']}"
    r = await client.patch(url, headers=w["staff"], json={"tenant_comments_enabled": True})
    assert r.status_code == 200, r.text
    r = await client.post(
        f"{url}/comments", headers=w["staff"], json={"body": "A note", "audience": "landlords"}
    )
    assert r.status_code == 201, r.text
    r = await client.get("/api/v1/inspections/last-message", headers=w["staff"])
    assert r.json() == {"notice_message": "Second wording"}
    r = await client.post(
        f"{url}/schedule",
        headers=w["staff"],
        json={
            "planned_on": (TODAY + timedelta(days=9)).isoformat(),
            "notice_message": "Third wording",
        },
    )
    assert r.status_code == 200, r.text
    r = await client.get("/api/v1/inspections/last-message", headers=w["staff"])
    assert r.json() == {"notice_message": "Third wording"}


async def test_rescheduling_reads_the_archived_state_under_the_lock(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from dataclasses import replace

    from app.inspections import service

    w = await _world(issuer, idp, migrator_engine)
    created = await _inspection(client, w)
    await _exec(
        migrator_engine,
        w["agency"],
        "UPDATE properties SET archived_at = now() WHERE id = :p",
        p=w["property"],
    )
    original = service.visible_row

    async def stale(*args: Any, **kwargs: Any) -> Any:  # read before the property was archived
        row, level = await original(*args, **kwargs)
        return replace(row, property_archived=False), level

    monkeypatch.setattr(service, "visible_row", stale)
    r = await client.post(
        f"/api/v1/inspections/{created['id']}/schedule",
        headers=w["staff"],
        json={"planned_on": (TODAY + timedelta(days=9)).isoformat()},
    )
    assert r.status_code == 409 and r.json()["detail"] == "This property is archived"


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


async def test_a_preferred_date_cannot_be_in_the_past(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)

    async def request(preferred: date) -> Any:
        return await client.post(
            "/api/v1/inspections",
            headers=w["landlord_h"],
            json={
                "property_id": str(w["property"]),
                "purpose": "routine",
                "preferred_on": preferred.isoformat(),
            },
        )

    refused = await request(TODAY - timedelta(days=1))
    assert refused.status_code == 422, refused.text
    assert refused.json()["errors"] == [
        {"loc": ["body", "preferred_on"], "msg": "Choose today or a later date"}
    ]
    assert (await request(TODAY)).status_code == 201
