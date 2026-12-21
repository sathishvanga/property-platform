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


async def test_a_comment_for_everyone_on_a_version_not_shared_is_refused(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _setup(issuer, idp, migrator_engine, status="completed")
    await create_inspection_report(migrator_engine, w["agency"], w["inspection"], w["staff_user"])
    url = f"{w['url']}/comments"
    r = await client.post(
        url, headers=w["staff"], json={"body": "Hi", "audience": "everyone", "report_version": 1}
    )
    assert r.status_code == 422, r.text
    assert r.json()["errors"][0]["msg"] == (
        "This report version is not shared with the tenants, so choose landlords only"
    )
    tenant = (await client.get(f"{w['url']}/updates", headers=w["tenant_h"])).json()["items"]
    assert [e for e in tenant if e["kind"] == "comment"] == []
    r = await client.post(
        url, headers=w["staff"], json={"body": "Hi", "audience": "landlords", "report_version": 1}
    )
    assert r.status_code == 201, r.text
    r = await client.post(url, headers=w["staff"], json={"body": "Hi all", "audience": "everyone"})
    assert r.status_code == 201, r.text


async def test_the_comments_switch_is_read_again_under_the_lock(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from dataclasses import replace

    from app.inspections import reports

    w = await _setup(issuer, idp, migrator_engine, status="completed")
    await create_inspection_report(
        migrator_engine, w["agency"], w["inspection"], w["staff_user"], shared=True
    )
    original = reports.visible_row

    async def stale(*args: Any, **kwargs: Any) -> Any:  # read before the switch went off
        row, level = await original(*args, **kwargs)
        return replace(row, tenant_comments_enabled=True), level

    monkeypatch.setattr(reports, "visible_row", stale)
    r = await client.post(
        f"{w['url']}/comments", headers=w["tenant_h"], json={"body": "Hi", "report_version": 1}
    )
    assert r.status_code == 403, r.text
    assert r.json()["detail"] == "Comments are turned off for this inspection"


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
