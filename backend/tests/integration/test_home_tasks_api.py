from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.scanning import EICAR
from app.viewings.rules import london_today
from tests.auth_helpers import bearer_for_role
from tests.factories import (
    create_complaint,
    create_inspection,
    create_inspection_report,
    create_issue,
    create_listing,
    create_rent_account,
    create_rent_entry,
    create_user,
    create_viewing,
    set_agreement_state,
)
from tests.fakes import FakeDocumentStore, FakeIdentityProvider
from tests.integration.test_agreements_api import PDF, _post, _released, _signer, _upload
from tests.integration.test_agreements_api import _world as agreement_world
from tests.integration.test_conversations_api import _h, _world
from tests.integration.test_decisions_api import _caller
from tests.integration.test_decisions_api import _world as application_world
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
TODAY = london_today()


async def _tasks(client: AsyncClient, h: dict[str, str]) -> dict[str, Any]:
    r = await client.get("/api/v1/home/tasks", headers=h)
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


async def _items(client: AsyncClient, h: dict[str, str]) -> list[tuple[str, str]]:
    return [(t["title"], t["link"]) for t in (await _tasks(client, h))["items"]]


async def test_sign_in_is_needed_and_a_new_workspace_has_nothing(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    assert (await client.get("/api/v1/home/tasks")).status_code == 401
    for role in ("agency_admin", "owner_landlord", "landlord", "tenant", "applicant"):
        h = (await bearer_for_role(issuer, idp, migrator_engine, role))["headers"]
        assert await _tasks(client, h) == {"items": [], "more": 0}, role


@pytest.mark.parametrize("authority", ["agency", "landlord"])
async def test_applications_go_to_whoever_can_act_now(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    authority: str,
) -> None:
    w = await application_world(migrator_engine, authority=authority)
    staff = await _caller(issuer, idp, migrator_engine, w, "agency_staff")
    landlord = await _caller(issuer, idp, migrator_engine, w, "landlord")
    applicant = (
        await bearer_for_role(issuer, idp, migrator_engine, "applicant", w["agency"], w["lead"])
    )["headers"]
    link = f"/applications/{w['application']}"
    assert await _items(client, staff) == [("Record Right to Rent", link)]
    assert await _items(client, landlord) == []

    for person in w["people"].values():
        r = await client.put(
            f"/api/v1{link}/people/{person}/checks/right_to_rent",
            headers=staff,
            json={"status": "passed"},
        )
        assert r.status_code == 200, r.text
    decide = [("Decide on an application", link)]
    assert await _items(client, staff) == (decide if authority == "agency" else [])
    assert await _items(client, landlord) == (decide if authority == "landlord" else [])
    assert await _items(client, applicant) == []


async def test_the_managing_side_sees_its_cases_rent_and_visits_in_order(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    e, agency, prop, staff, tenancy = (
        migrator_engine,
        w["agency"],
        w["property"],
        w["staff_user"],
        w["tenancy"],
    )
    issue = await create_issue(e, agency, prop, w["tenant"], tenancy_id=tenancy)
    await create_issue(e, agency, prop, w["tenant"], tenancy_id=tenancy, handler_user_id=staff)
    await create_issue(e, agency, prop, w["tenant"], tenancy_id=tenancy, status="resolved")
    late = TODAY - timedelta(days=1)
    complaint = await create_complaint(e, agency, prop, tenancy, w["tenant"], response_due_on=late)
    today = await create_inspection(e, agency, prop, staff, tenancy_id=tenancy, planned_on=TODAY)
    missed = await create_inspection(
        e, agency, prop, staff, tenancy_id=tenancy, planned_on=TODAY - timedelta(days=3)
    )
    await create_inspection(
        e, agency, prop, staff, tenancy_id=tenancy, planned_on=TODAY + timedelta(days=1)
    )
    listing = await create_listing(e, agency, prop, status="published")
    viewer = await create_user(e)
    viewing = await create_viewing(e, agency, listing, viewer)
    await create_viewing(e, agency, listing, await create_user(e), status="scheduled")
    await create_rent_account(e, agency, tenancy, staff)
    for days, amount in ((-40, 100000), (-10, 100000), (20, 100000)):
        await create_rent_entry(
            e,
            agency,
            tenancy,
            None,
            kind="charge",
            amount_pence=amount,
            effective_on=TODAY + timedelta(days=days),
        )
    await create_rent_entry(e, agency, tenancy, staff, amount_pence=150000)

    body = await _tasks(client, w["staff"])
    seen = [(t["title"], t["link"], t["due_on"], t["overdue"]) for t in body["items"]]
    day = {n: (TODAY + timedelta(days=n)).isoformat() for n in (-10, -3, -1, 0)}
    assert seen == [
        # The older charge is paid, so the debt dates from the second; one row for the tenancy.
        ("Rent overdue: £500.00", f"/tenancies/{tenancy}/rent", day[-10], True),
        ("Record what happened at INS-00002", f"/inspections/{missed}", day[-3], True),
        ("Assign complaint CMP-00001", f"/complaints/{complaint}", day[-1], True),
        ("Inspection INS-00001 is today", f"/inspections/{today}", day[0], False),
        ("Assign issue ISS-00001", f"/issues/{issue}", None, False),
        ("Set a time for a viewing", f"/viewings/{viewing}", None, False),
    ]
    assert body["more"] == 0
    assert "Tom" not in str(body) and "Lorna" not in str(body)
    # A landlord manages none of this, and another workspace sees none of it.
    assert await _items(client, w["landlord_h"]) == []
    elsewhere = await bearer_for_role(issuer, idp, e, "agency_admin")
    assert await _items(client, elsewhere["headers"]) == []


async def test_a_tenant_sees_only_their_own_rent_visits_and_reports(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    e, agency, prop, staff, tenancy = (
        migrator_engine,
        w["agency"],
        w["property"],
        w["staff_user"],
        w["tenancy"],
    )
    visit = await create_inspection(
        e, agency, prop, staff, tenancy_id=tenancy, planned_on=TODAY + timedelta(days=9)
    )
    done = await create_inspection(e, agency, prop, staff, tenancy_id=tenancy, status="completed")
    await create_inspection_report(e, agency, done, staff, shared=True)
    hidden = await create_inspection(e, agency, prop, staff, tenancy_id=tenancy, status="completed")
    await create_inspection_report(e, agency, hidden, staff)
    await create_rent_account(e, agency, tenancy, staff)
    for days in (5, 35):
        await create_rent_entry(
            e,
            agency,
            tenancy,
            None,
            kind="charge",
            amount_pence=100000,
            effective_on=TODAY + timedelta(days=days),
        )
    reply = ("Reply to a proposed visit", f"/inspections/{visit}")
    report = ("Read and acknowledge a report", f"/inspections/{done}")
    rent = f"/tenancies/{tenancy}/rent"
    assert await _items(client, w["tenant_h"]) == [
        report,
        ("Next rent due: £1,000.00", rent),
        reply,
    ]
    assert await _items(client, w["other_tenant_h"]) == []

    # Paid ahead: the next one not covered is the later one.
    await create_rent_entry(e, agency, tenancy, staff, amount_pence=100000)
    r = await client.post(
        f"/api/v1/inspections/{visit}/response", headers=w["tenant_h"], json={"response": "suits"}
    )
    assert r.status_code == 201, r.text
    r = await client.post(
        f"/api/v1/inspections/{done}/reports/1/acknowledge", headers=w["tenant_h"]
    )
    assert r.is_success, r.text
    [task] = (await _tasks(client, w["tenant_h"]))["items"]
    assert (task["title"], task["due_on"]) == (
        "Next rent due: £1,000.00",
        (TODAY + timedelta(days=35)).isoformat(),
    )


STATES = (
    "awaiting_agency_upload",
    "agency_draft_uploaded",
    "awaiting_tenant_signature",
    "signed_document_received",
    "under_agency_review",
    "awaiting_other_signature",
    "completed",
)


@pytest.mark.parametrize("authority", ["agency", "landlord"])
@pytest.mark.parametrize("status", [*STATES, "rejected_file"])
async def test_agreement_tasks_cover_what_the_list_marks(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
    status: str,
    authority: str,
) -> None:
    w = await agreement_world(issuer, idp, migrator_engine, authority=authority)
    if status == "rejected_file":
        r = await _upload(client, documents, w, w["staff"], "unsigned", PDF + EICAR)
        assert r.status_code == 201, r.text
    elif status != STATES[0]:
        await set_agreement_state(migrator_engine, w["agency"], w["tenancy"], status)
    documents_page = f"/tenancies/{w['tenancy']}?section=documents"
    for h, link in (
        (w["staff"], documents_page),
        (w["landlord_h"], documents_page),
        (w["tenant_h"][0], "/agreements"),
    ):
        r = await client.get("/api/v1/agreements?action_needed=true", headers=h)
        assert r.status_code == 200, r.text
        tasks = await _items(client, h)
        assert len(tasks) == len(r.json()["items"]), tasks
        assert all(found == link for _, found in tasks)


async def test_agreement_titles(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
) -> None:
    w = await agreement_world(issuer, idp, migrator_engine)

    async def titles() -> list[list[str]]:
        """What staff, the landlord and the tenant see."""
        everyone = (w["staff"], w["landlord_h"], w["tenant_h"][0])
        return [[title for title, _ in await _items(client, h)] for h in everyone]

    assert await titles() == [["Upload the agreement"], [], []]
    await _upload(client, documents, w, w["staff"], "unsigned")
    assert await titles() == [[], ["Approve the agreement"], []]
    assert (await _post(client, w, w["landlord_h"], "/approve")).status_code == 200
    assert await titles() == [["Send the agreement for signing"], [], []]

    w = await agreement_world(issuer, idp, migrator_engine)
    signer = _signer(await _released(client, documents, w))["id"]
    assert await titles() == [[], [], ["Sign your agreement"]]
    r = await _upload(client, documents, w, w["tenant_h"][0], "signed", signer=signer)
    assert r.status_code == 201, r.text
    assert await titles() == [["Review the signed agreement"], [], []]
    assert (await _post(client, w, w["staff"], "/review")).status_code == 200
    assert await titles() == [["Review the signed agreement"], [], []]
    r = await _post(
        client, w, w["staff"], f"/signers/{signer}/correction", {"reason": "Page 3 is not signed"}
    )
    assert r.status_code == 200, r.text
    assert await titles() == [[], [], ["Your signed agreement needs a correction"]]


async def test_at_most_twelve_with_the_rest_counted(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    for _ in range(14):
        await create_issue(migrator_engine, w["agency"], w["property"], w["tenant"])
    late = TODAY - timedelta(days=2)
    await create_inspection(
        migrator_engine, w["agency"], w["property"], w["staff_user"], planned_on=late
    )
    body = await _tasks(client, w["staff"])
    assert (len(body["items"]), body["more"]) == (12, 3)
    assert body["items"][0]["kind"] == "inspection_visit"
    admin = await _h(issuer, idp, migrator_engine, "agency_admin", w["agency"])
    assert (await _tasks(client, admin))["more"] == 3
