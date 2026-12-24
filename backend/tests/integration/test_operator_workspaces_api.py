"""Spec 12, D30 to D35, D39 and D46: what an operator sees of a workspace and what they can
do to it."""

import uuid
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from app.platform.service import PRIVATE_LANDLORD_MESSAGE
from tests.auth_helpers import login_as_operator
from tests.factories import (
    create_membership,
    create_postcode_sector,
    create_self_managed_workspace,
    create_signed_up_agency,
    create_user,
    new_sector,
    operator_audit_rows,
    set_invite_sent,
    set_last_login,
    set_public_label,
    set_user_erased,
    set_workspace_state,
)
from tests.fakes import FakeEmailSender
from tests.integration.test_marketplace_public_api import _live
from tests.oidc_fakes import FakeCognito

pytestmark = pytest.mark.integration
BASE = "/api/v1/operator"
REASON = "Checked the redress and client money details"


async def _waiting_agency(engine: AsyncEngine, label: str | None = None) -> tuple[UUID, str, str]:
    """(agency, founder's email, name on listings) of an agency made by sign-up."""
    email = f"founder-{uuid.uuid4().hex[:8]}@example.test"
    founder = await create_user(engine, email=email, full_name="Fay Founder")
    await set_last_login(engine, founder)
    label = label or f"Lets {uuid.uuid4().hex[:8]}"
    agency, _ = await create_signed_up_agency(engine, founder, name=f"{label} Ltd", label=label)
    return agency, email, label


async def _live_agency(engine: AsyncEngine) -> tuple[UUID, str]:
    """(agency, slug) of an agency that advertises one listing."""
    sector = new_sector()
    await create_postcode_sector(engine, sector, town="London")
    agency, _, slug = await _live(engine, sector=sector)
    return agency, slug


async def _owner_workspace(engine: AsyncEngine, label: str) -> tuple[UUID, str]:
    """(workspace, owner's email) of a self-managed workspace with this name on listings."""
    email = f"owner-{uuid.uuid4().hex[:8]}@example.test"
    owner = await create_user(engine, email=email, full_name="Olga Owner")
    workspace, _ = await create_self_managed_workspace(engine, owner, public_label=label)
    return workspace, email


async def _actions(engine: AsyncEngine, operator: UUID) -> list[str]:
    """What the operator did, from the audit log, oldest first (their sign-in left out)."""
    rows = await operator_audit_rows(engine, operator)
    return [r["action"] for r in rows if r["action"].startswith("operator.")]


async def test_overview_counts_move_with_the_platform(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    await login_as_operator(client, cognito, migrator_engine)
    before = (await client.get(f"{BASE}/overview")).json()
    agency, _, _ = await _waiting_agency(migrator_engine)
    after = (await client.get(f"{BASE}/overview")).json()
    assert after["agencies"]["active"] == before["agencies"]["active"] + 1
    assert after["waiting_to_advertise"] == before["waiting_to_advertise"] + 1
    assert after["new_7_days"] == before["new_7_days"] + 1
    assert after["new_30_days"] == before["new_30_days"] + 1
    assert after["open_report_listings"] == before["open_report_listings"]
    assert after["landlords"] == before["landlords"]
    await set_workspace_state(migrator_engine, agency, status="suspended")
    suspended = (await client.get(f"{BASE}/overview")).json()
    assert suspended["agencies"]["suspended"] == before["agencies"]["suspended"] + 1
    assert suspended["agencies"]["active"] == before["agencies"]["active"]
    await _owner_workspace(migrator_engine, "Private landlord")
    landlords = (await client.get(f"{BASE}/overview")).json()["landlords"]
    assert landlords["active"] == before["landlords"]["active"] + 1


async def test_the_list_filters_searches_and_orders_the_queue(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    await login_as_operator(client, cognito, migrator_engine)
    tag = uuid.uuid4().hex[:8]
    first, first_email, _ = await _waiting_agency(migrator_engine, f"Queue {tag} A")
    second, _, _ = await _waiting_agency(migrator_engine, f"Queue {tag} B")
    url, q = f"{BASE}/workspaces", f"queue {tag}"
    listed = (await client.get(url, params={"q": f"  {q.upper()} "})).json()
    assert [w["id"] for w in listed["items"]] == [str(second), str(first)]  # newest first
    assert (listed["total"], listed["page"], listed["total_pages"]) == (2, 1, 1)
    row = listed["items"][1]
    assert (row["kind"], row["status"], row["advertising_status"]) == (
        "agency",
        "active",
        "waiting",
    )
    assert (row["admins"], row["staff"], row["properties"], row["live_listings"]) == (1, 0, 0, 0)
    assert (row["name"], row["public_label"]) == (f"Queue {tag} A Ltd", f"Queue {tag} A")
    assert row["owner_name"] is None and row["last_team_sign_in"] is not None
    queue = (await client.get(url, params={"q": q, "advertising": "waiting"})).json()
    assert [w["id"] for w in queue["items"]] == [str(first), str(second)]  # oldest first
    by_email = (await client.get(url, params={"q": first_email.upper()})).json()
    assert [w["id"] for w in by_email["items"]] == [str(first)]
    # Part of an email finds nobody: only the exact address of an admin or owner matches.
    part = (await client.get(url, params={"q": first_email.split("@")[0]})).json()
    assert part["items"] == []
    for miss in ({"kind": "self_managed"}, {"status": "suspended"}, {"advertising": "approved"}):
        none = (await client.get(url, params={"q": q} | miss)).json()
        assert none["items"] == [] and none["total"] == 0, miss
    recent = (await client.get(url, params={"q": q, "created_days": 7, "kind": "agency"})).json()
    assert recent["total"] == 2
    await set_workspace_state(migrator_engine, first, status="suspended")
    held = (await client.get(url, params={"q": q, "status": "suspended"})).json()
    assert [w["id"] for w in held["items"]] == [str(first)]
    beyond = (await client.get(url, params={"q": q, "page": 3})).json()
    assert (beyond["items"], beyond["total"]) == ([], 2)
    bad: list[dict[str, Any]] = [
        {"kind": "company"},
        {"status": "gone"},
        {"advertising": "yes"},
        {"created_days": 5},
        {"page": 0},
        {"q": " a "},
    ]
    for params in bad:
        assert (await client.get(url, params=params)).status_code == 422, params


async def test_the_workspace_page_shows_who_runs_it_and_no_records(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    await login_as_operator(client, cognito, migrator_engine)
    agency, slug = await _live_agency(migrator_engine)
    admin = await create_user(
        migrator_engine, full_name="Ada Admin", email=f"ada-{uuid.uuid4().hex[:6]}@example.test"
    )
    await create_membership(migrator_engine, agency, admin, "agency_admin")
    invited = await create_user(migrator_engine, full_name="Ian Invited")
    waiting = await create_membership(migrator_engine, agency, invited, "agency_admin", "pending")
    gone = await create_user(migrator_engine, full_name="Rex Removed")
    await create_membership(migrator_engine, agency, gone, "agency_admin", "removed")
    for role, name in (
        ("agency_staff", "Sam Staff-Marker"),
        ("landlord", "Lara Landlord-Marker"),
        ("tenant", "Tess Tenant-Marker"),
        ("applicant", "Abe Applicant-Marker"),
    ):
        person = await create_user(migrator_engine, full_name=name)
        await create_membership(migrator_engine, agency, person, role)
    body: dict[str, Any] = (await client.get(f"{BASE}/workspaces/{agency}")).json()
    assert [(p["full_name"], p["role"], p["state"]) for p in body["people"]] == [
        ("Ada Admin", "agency_admin", "active"),
        ("Ian Invited", "agency_admin", "invited"),
    ]
    assert [(li["slug"], li["hidden"], li["not_public"]) for li in body["listings"]] == [
        (slug, False, None)
    ]
    assert body["history"] == [] and body["cmp_state"] == "not_recorded"
    assert (body["admins"], body["staff"], body["live_listings"]) == (1, 1, 1)
    assert body["same_name_workspaces"] == 0
    # Only the people responsible for the workspace: nobody else's name is in the answer.
    for marker in ("Marker", "Rex Removed"):
        assert marker not in str(body)
    # The street address of a property is never part of the answer either.
    assert "address" not in {key for key in body if key != "office_address"}
    await set_invite_sent(migrator_engine, agency, waiting, None)
    await set_user_erased(migrator_engine, admin)
    after = (await client.get(f"{BASE}/workspaces/{agency}")).json()
    assert [(p["full_name"], p["email"], p["state"]) for p in after["people"]] == [
        ("", "", "active"),
        ("Ian Invited", after["people"][1]["email"], "not_invited"),
    ]
    assert (await client.get(f"{BASE}/workspaces/{uuid.uuid4()}")).status_code == 404
    assert (await client.get(f"{BASE}/workspaces/not-an-id")).status_code == 422


async def test_approving_carries_the_name_the_operator_saw(
    client: AsyncClient, cognito: FakeCognito, outbox: FakeEmailSender, migrator_engine: AsyncEngine
) -> None:
    operator = await login_as_operator(client, cognito, migrator_engine)
    h = {"X-CSRF-Token": operator["csrf"]}
    agency, founder_email, label = await _waiting_agency(migrator_engine)
    url = f"{BASE}/workspaces/{agency}/advertising"
    approve = {"decision": "approve", "reason": REASON, "public_label": label}
    assert (await client.post(url, json=approve)).status_code == 403  # no CSRF token
    stale = await client.post(url, json=approve | {"public_label": "Old Name"}, headers=h)
    assert (stale.status_code, stale.json()["type"]) == (409, "out-of-date")
    short = await client.post(url, json=approve | {"reason": "   ok   "}, headers=h)
    assert short.status_code == 422 and "Give a reason of at least 10 characters" in short.text
    long = await client.post(url, json=approve | {"reason": "x" * 501}, headers=h)
    assert long.status_code == 422 and "Enter up to 500 characters" in long.text
    unnamed = await client.post(url, json={"decision": "approve", "reason": REASON}, headers=h)
    assert unnamed.status_code == 422 and "Send the name you were shown" in unnamed.text
    for bad in (approve | {"decision": "maybe"}, approve | {"note": "extra"}):
        assert (await client.post(url, json=bad, headers=h)).status_code == 422, bad
    assert outbox.sent == [] and await _actions(migrator_engine, operator["user"]) == []
    done = await client.post(url, json=approve, headers=h)
    assert done.status_code == 200, done.text
    body = done.json()
    assert body["workspace"]["advertising_status"] == "approved"
    assert (body["emails_sent"], body["emails_failed"]) == (1, 0)
    assert [row["action"] for row in body["workspace"]["history"]] == ["advertising.approve"]
    assert body["workspace"]["history"][0]["operator_name"] == "Olive Operator"
    assert body["workspace"]["history"][0]["reason"] == REASON
    assert [e.to for e in outbox.of_type("advertising.approved")] == [founder_email]
    [audited] = await operator_audit_rows(
        migrator_engine, operator["user"], "operator.advertising_approve"
    )
    assert (audited["target_type"], audited["target_id"]) == ("agency", str(agency))
    assert list(audited["metadata"]) == ["action_id"]  # ids only: no reason, no name
    assert audited["metadata"]["action_id"] == body["workspace"]["history"][0]["id"]
    again = await client.post(url, json=approve, headers=h)
    assert (again.status_code, again.json()["type"]) == (409, "no-change")
    # A new name sends the workspace back to the queue; the approval of the old name is gone.
    await set_public_label(migrator_engine, agency, f"{label} Homes")
    renamed = (await client.get(f"{BASE}/workspaces/{agency}")).json()
    assert renamed["advertising_status"] == "waiting"
    old_name = await client.post(url, json=approve, headers=h)
    assert (old_name.status_code, old_name.json()["type"]) == (409, "out-of-date")


async def test_refusing_shows_the_reason_to_the_workspace(
    client: AsyncClient, cognito: FakeCognito, outbox: FakeEmailSender, migrator_engine: AsyncEngine
) -> None:
    operator = await login_as_operator(client, cognito, migrator_engine)
    h = {"X-CSRF-Token": operator["csrf"]}
    agency, founder_email, label = await _waiting_agency(migrator_engine)
    url = f"{BASE}/workspaces/{agency}/advertising"
    refuse = {"decision": "refuse", "reason": "  Add your redress scheme and try again  "}
    r = await client.post(url, json=refuse, headers=h)
    assert r.status_code == 200, r.text
    workspace = r.json()["workspace"]
    assert (workspace["advertising_status"], workspace["advertising_note"]) == (
        "refused",
        "Add your redress scheme and try again",
    )
    [email] = outbox.of_type("advertising.refused")
    assert email.to == founder_email and "redress" not in email.text  # the reason is not emailed
    twice = await client.post(url, json=refuse, headers=h)
    assert (twice.status_code, twice.json()["type"]) == (409, "no-change")
    # A refused workspace can be approved later; the note it was shown is cleared.
    approved = await client.post(
        url, json={"decision": "approve", "reason": REASON, "public_label": label}, headers=h
    )
    after = approved.json()["workspace"]
    assert (after["advertising_status"], after["advertising_note"]) == ("approved", "")
    assert [row["action"] for row in after["history"]] == [
        "advertising.approve",
        "advertising.refuse",
    ]
    missing = await client.post(
        f"{BASE}/workspaces/{uuid.uuid4()}/advertising", json=refuse, headers=h
    )
    assert missing.status_code == 404


async def test_a_private_landlord_cannot_be_refused(
    client: AsyncClient, cognito: FakeCognito, outbox: FakeEmailSender, migrator_engine: AsyncEngine
) -> None:
    """D46: "Private landlord" needs no look, so there is nothing to refuse. Any other name on
    a self-managed workspace is reviewed like an agency's."""
    operator = await login_as_operator(client, cognito, migrator_engine)
    h = {"X-CSRF-Token": operator["csrf"]}
    refuse = {"decision": "refuse", "reason": "This name is not allowed here"}
    private, _ = await _owner_workspace(migrator_engine, "Private landlord")
    url = f"{BASE}/workspaces/{private}/advertising"
    r = await client.post(url, json=refuse, headers=h)
    assert (r.status_code, r.json()["detail"]) == (409, PRIVATE_LANDLORD_MESSAGE)
    page = (await client.get(f"{BASE}/workspaces/{private}")).json()
    assert (page["advertising_status"], page["advertising_note"]) == ("approved", "")
    assert (page["history"], page["owner_name"]) == ([], "Olga Owner")
    assert outbox.sent == [] and await _actions(migrator_engine, operator["user"]) == []
    approve = await client.post(
        url,
        json={"decision": "approve", "reason": REASON, "public_label": "Private landlord"},
        headers=h,
    )
    assert (approve.status_code, approve.json()["type"]) == (409, "no-change")
    # Suspension is the tool, and it works.
    held = await client.post(
        f"{BASE}/workspaces/{private}/suspend", json={"reason": REASON}, headers=h
    )
    assert held.status_code == 200 and held.json()["workspace"]["status"] == "suspended"

    branded, owner_email = await _owner_workspace(migrator_engine, "Rose Lettings")
    url = f"{BASE}/workspaces/{branded}/advertising"
    assert (await client.get(f"{BASE}/workspaces/{branded}")).json()[
        "advertising_status"
    ] == "waiting"
    refused = await client.post(url, json=refuse, headers=h)
    assert refused.status_code == 200, refused.text
    assert refused.json()["workspace"]["advertising_status"] == "refused"
    assert [e.to for e in outbox.of_type("advertising.refused")] == [owner_email]
    # Back to the plain name: approved at once, and from then on it cannot be refused,
    # however the name is typed.
    await set_public_label(migrator_engine, branded, "  private LANDLORD ")
    page = (await client.get(f"{BASE}/workspaces/{branded}")).json()
    assert (page["advertising_status"], page["advertising_note"]) == ("approved", "")
    again = await client.post(url, json=refuse, headers=h)
    assert (again.status_code, again.json()["detail"]) == (409, PRIVATE_LANDLORD_MESSAGE)


async def test_an_agency_named_private_landlord_is_reviewed_like_any_other(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    """D46 is about self-managed workspaces only (D9): an agency never skips the review."""
    operator = await login_as_operator(client, cognito, migrator_engine)
    agency, _, _ = await _waiting_agency(migrator_engine)
    await set_public_label(migrator_engine, agency, "Private landlord")
    r = await client.post(
        f"{BASE}/workspaces/{agency}/advertising",
        json={"decision": "refuse", "reason": "An agency must use its own name"},
        headers={"X-CSRF-Token": operator["csrf"]},
    )
    assert r.status_code == 200, r.text
    assert r.json()["workspace"]["advertising_status"] == "refused"


async def test_suspending_hides_the_listings_and_reinstating_returns_them(
    client: AsyncClient, cognito: FakeCognito, outbox: FakeEmailSender, migrator_engine: AsyncEngine
) -> None:
    operator = await login_as_operator(client, cognito, migrator_engine)
    h = {"X-CSRF-Token": operator["csrf"]}
    agency, slug = await _live_agency(migrator_engine)
    admin_email = f"admin-{uuid.uuid4().hex[:8]}@example.test"
    admin = await create_user(migrator_engine, email=admin_email)
    await create_membership(migrator_engine, agency, admin, "agency_admin")
    invited = await create_user(migrator_engine)
    await create_membership(migrator_engine, agency, invited, "agency_admin", "pending")
    public = f"/api/v1/public/marketplace/listings/{slug}"
    assert (await client.get(public)).status_code == 200
    url = f"{BASE}/workspaces/{agency}"
    r = await client.post(
        f"{url}/suspend", json={"reason": "Reported as a scam many times"}, headers=h
    )
    assert r.status_code == 200, r.text
    workspace = r.json()["workspace"]
    assert (workspace["status"], workspace["suspension_note"], workspace["live_listings"]) == (
        "suspended",
        "Reported as a scam many times",
        0,
    )
    # Only the active admin is told, and the reason is read in the app, not in the email.
    assert (r.json()["emails_sent"], r.json()["emails_failed"]) == (1, 0)
    [email] = outbox.of_type("workspace.suspended")
    assert email.to == admin_email and "scam" not in email.text
    assert (await client.get(public)).status_code == 410
    twice = await client.post(f"{url}/suspend", json={"reason": REASON}, headers=h)
    assert (twice.status_code, twice.json()["type"]) == (409, "no-change")
    outbox.fail_next = 1
    back = await client.post(f"{url}/reinstate", json={"reason": REASON}, headers=h)
    assert back.status_code == 200, back.text
    assert (back.json()["workspace"]["status"], back.json()["workspace"]["suspension_note"]) == (
        "active",
        "",
    )
    # The email failed; the action stands and the answer says so.
    assert (back.json()["emails_sent"], back.json()["emails_failed"]) == (0, 1)
    assert (await client.get(public)).status_code == 200
    early = await client.post(f"{url}/reinstate", json={"reason": REASON}, headers=h)
    assert (early.status_code, early.json()["type"]) == (409, "no-change")
    assert await _actions(migrator_engine, operator["user"]) == [
        "operator.workspace_suspend",
        "operator.workspace_reinstate",
    ]
    for action in ("suspend", "reinstate"):
        missing = await client.post(
            f"{BASE}/workspaces/{uuid.uuid4()}/{action}", json={"reason": REASON}, headers=h
        )
        assert missing.status_code == 404, action
        assert (await client.post(f"{url}/{action}", json={}, headers=h)).status_code == 422


async def test_the_same_name_hint_reads_names_as_a_person_does(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    """Security review M4 (spec 12, D55): the hint compared the exact text, so a name with a
    hyphen or a full stop was not seen as the copy of another agency it is."""
    await login_as_operator(client, cognito, migrator_engine)
    stem = f"Hint{uuid.uuid4().hex[:8]}"
    original, _, _ = await _waiting_agency(migrator_engine, f"{stem} Lettings")
    copies = [
        (await _waiting_agency(migrator_engine, label))[0]
        for label in (f"{stem}-Lettings", f"{stem.upper()} LETTINGS.", f"{stem} & Lettings")
    ]
    other, _, _ = await _waiting_agency(migrator_engine, f"{stem} Lettings Leeds")

    async def hint(workspace: UUID) -> int:
        body: dict[str, Any] = (await client.get(f"{BASE}/workspaces/{workspace}")).json()
        return int(body["same_name_workspaces"])

    assert [await hint(w) for w in (original, *copies)] == [3, 3, 3, 3]
    assert await hint(other) == 0
    # "Private landlord" is everybody's name: never a hint, however it is typed.
    for label in ("Private landlord", "private-landlord"):
        owner = await create_user(migrator_engine)
        workspace, _ = await create_self_managed_workspace(migrator_engine, owner)
        await set_public_label(migrator_engine, workspace, label)
        assert await hint(workspace) == 0
