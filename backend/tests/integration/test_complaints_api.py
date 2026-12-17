from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.complaints import repository as complaints_repo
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
    # D14: a summary row carries the closed field list only, with no activity time.
    assert all(i["last_activity_at"] is None for i in landlord.values())
    assert set(landlord[str(mine)]) == {
        "level", "id", "reference", "category", "status", "property_id", "address",
        "received_on", "response_due_on", "overdue", "outcome", "closed_at",
        "last_activity_at", "title", "handler_name",
    }  # fmt: skip
    assert all(i["last_activity_at"] for i in staff.values())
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


async def test_internal_only_writes_do_not_move_last_activity(
    migrator_engine: AsyncEngine,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
) -> None:
    """Internal notes and handler changes must not leak activity times (spec D14)."""
    w = await _world(issuer, idp, migrator_engine)
    complaint = await create_complaint(
        migrator_engine, w["agency"], w["property"], w["tenancy"], w["tenant"]
    )

    async def stamp() -> object:
        async with migrator_engine.connect() as c:
            return (
                await c.execute(
                    text("SELECT last_activity_at FROM complaints WHERE id = :i"), {"i": complaint}
                )
            ).scalar_one()

    before = await stamp()
    async with AsyncSession(migrator_engine) as db:
        await complaints_repo.set_complaint(
            db, complaint, {"handler_user_id": w["staff_user"]}, bump=False
        )
        await db.commit()
    assert await stamp() == before
    async with AsyncSession(migrator_engine) as db:
        await complaints_repo.set_complaint(db, complaint, {"status": "acknowledged"})
        await db.commit()
    assert await stamp() != before  # type: ignore[operator]


async def test_callers_without_manage_get_complaints_in_the_order_received(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    """Activity time is hidden from them, so it must not order or page their list (D14)."""
    w = await _world(issuer, idp, migrator_engine)
    a = w["agency"]
    older = await create_complaint(
        migrator_engine,
        a,
        w["property"],
        w["tenancy"],
        w["tenant"],
        last_activity_at=datetime(2030, 1, 1, tzinfo=UTC),
    )
    newer = await create_complaint(
        migrator_engine,
        a,
        w["property"],
        w["tenancy"],
        w["tenant"],
        last_activity_at=datetime(2029, 1, 1, tzinfo=UTC),
    )

    async def ids(headers: dict[str, str], query: str = "") -> tuple[list[str], str | None]:
        r = await client.get(f"/api/v1/complaints{query}", headers=headers)
        assert r.status_code == 200, r.text
        return [i["id"] for i in r.json()["items"]], r.json()["next_cursor"]

    assert (await ids(w["staff"]))[0][:2] == [str(older), str(newer)]
    for headers in (w["landlord_h"], w["tenant_h"]):
        assert (await ids(headers))[0][:2] == [str(newer), str(older)]
        first, cursor = await ids(headers, "?limit=1")
        assert first == [str(newer)] and cursor
        second, _ = await ids(headers, f"?limit=1&cursor={cursor}")
        assert second == [str(older)]
