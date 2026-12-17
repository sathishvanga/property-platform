from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.cases.retention import purge_cases
from app.core.config import Settings
from app.people.erasure import case_kept_until, case_pending_notice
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


async def test_the_staged_purge_skips_a_file_that_link_has_locked(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    p = await _people(migrator_engine)
    a = p["agency"]
    staged = await create_evidence(
        migrator_engine, a, p["property"], p["tenant"], created_at=NOW - timedelta(hours=25)
    )
    store = FakeDocumentStore()
    key = (
        await _one(
            migrator_engine, a, "SELECT object_key FROM evidence_files WHERE id = :f", f=staged
        )
    )[0][0]
    store.objects[key] = b"x"
    async with migrator_engine.begin() as conn:  # what link() holds while it claims the file
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(a)})
        await conn.execute(
            text("SELECT id FROM evidence_files WHERE id = :f FOR UPDATE"), {"f": staged}
        )
        await purge_cases(app_engine, store, issue_years=6, complaint_years=6, now=NOW)
    assert key in store.objects
    row = await _one(
        migrator_engine, a, "SELECT purged_at IS NULL FROM evidence_files WHERE id = :f", f=staged
    )
    assert row[0][0] is True
    await purge_cases(app_engine, store, issue_years=6, complaint_years=6, now=NOW)
    assert key not in store.objects


def test_the_notice_for_an_unfinished_case_names_what_it_waits_for(settings: Settings) -> None:
    def notice(**kw: Any) -> str:
        values: dict[str, Any] = {
            "kind": "issue",
            "tenancy_status": "active",
            "ended_on": None,
            "status": "submitted",
            "last_activity_at": datetime(2026, 5, 4, 10, tzinfo=UTC),
            "closed_at": None,
        }
        return case_pending_notice(KeptCase(**(values | kw)), settings)

    start = "Issues and complaints they reported are kept until 6 years after "
    assert notice() == start + "the tenancy ends, then removed"
    assert notice(tenancy_status=None) == start + "the issue is resolved, then removed"
    assert notice(kind="complaint") == start + "the complaint is closed, then removed"
