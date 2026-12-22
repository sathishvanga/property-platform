"""Spec 12, D11 and D29: the workspace's own details and the review request."""

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import login_with_role
from tests.factories import audit_rows, set_workspace_state
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito

pytestmark = pytest.mark.integration
URL = "/api/v1/workspaces/current"
DETAILS: dict[str, Any] = {
    "contact_email": "Office@Hartley.example",
    "contact_phone": "0113 496 0000",
    "office_address": "12 Park Row, Leeds",
    "office_postcode": "ls1 5hd",
    "redress_scheme": "property_redress",
    "redress_number": "PRS012345",
    "cmp_state": "member",
    "cmp_scheme": "safeagent",
    "cmp_number": "A1234",
    "fees_url": "https://hartley.example/fees",
}


async def _as(
    role: str,
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    engine: AsyncEngine,
) -> tuple[dict[str, Any], dict[str, str]]:
    who = await login_with_role(client, cognito, idp, engine, role)
    return who, {"X-CSRF-Token": who["csrf"]}


async def test_an_admin_reads_and_edits_the_agency_details(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    who, h = await _as("agency_admin", client, cognito, idp, migrator_engine)
    before = (await client.get(URL)).json()
    assert (before["status"], before["advertising_status"]) == ("active", "approved")
    assert before["details"]["cmp_state"] == "not_recorded"
    r = await client.patch(URL, json=DETAILS, headers=h)
    assert r.status_code == 200, r.text
    details = r.json()["details"]
    assert details["contact_email"] == "office@hartley.example"
    assert details["office_postcode"] == "LS1 5HD"
    assert (details["cmp_state"], details["cmp_scheme"]) == ("member", "safeagent")
    assert r.json()["advertising_status"] == "approved"  # details never need a new look
    # "We do not hold client money" clears the scheme with it.
    r = await client.patch(URL, json={"cmp_state": "no_client_money"}, headers=h)
    assert (r.json()["details"]["cmp_state"], r.json()["details"]["cmp_scheme"]) == (
        "no_client_money",
        None,
    )
    changed = [
        a
        for a in await audit_rows(migrator_engine, who["agency"])
        if a["action"] == "workspace.update"
    ]
    assert sorted(changed[0]["metadata"]["fields"]) == sorted(DETAILS)
    assert "hartley" not in str(changed).lower()  # field names only


@pytest.mark.parametrize("role", ["agency_staff", "landlord", "tenant"])
async def test_other_roles_see_no_details_and_cannot_edit(
    role: str,
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    _, h = await _as(role, client, cognito, idp, migrator_engine)
    current = (await client.get(URL)).json()
    assert current["details"] is None and current["status"] == "active"
    assert (
        await client.patch(URL, json={"contact_phone": "0113 496 0000"}, headers=h)
    ).status_code == 403
    assert (await client.post(f"{URL}/advertising-review", headers=h)).status_code == 403
    assert (await client.get(f"{URL}/getting-started")).status_code == 403


async def test_a_new_name_on_listings_waits_for_review(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    _, h = await _as("agency_admin", client, cognito, idp, migrator_engine)
    label = (await client.get(URL)).json()["public_label"]
    same = await client.patch(URL, json={"public_label": label}, headers=h)
    assert same.json()["advertising_status"] == "approved"
    renamed = await client.patch(URL, json={"public_label": "Hartley Homes"}, headers=h)
    assert renamed.json()["advertising_status"] == "waiting"


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"name": "Property Platform Help"}, "name"),
        ({"public_label": "<b>Lets</b>"}, "public_label"),
        ({"cmp_state": "member"}, "cmp_scheme"),
        ({"cmp_scheme": "rics"}, "cmp_scheme"),
        ({"fees_url": "javascript:alert(1)"}, "fees_url"),
        ({"contact_email": None}, "contact_email"),
        ({}, "body"),
        ({"status": "active"}, "status"),
        ({"advertising_status": "approved"}, "advertising_status"),
    ],
)
async def test_validation(
    body: dict[str, Any],
    field: str,
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    _, h = await _as("agency_admin", client, cognito, idp, migrator_engine)
    r = await client.patch(URL, json=body, headers=h)
    assert r.status_code == 422, r.text
    assert field in str(r.json()["errors"])


async def test_an_owner_edits_names_only(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    _, h = await _as("owner_landlord", client, cognito, idp, migrator_engine)
    r = await client.patch(URL, json={"contact_phone": "0113 496 0000"}, headers=h)
    assert (r.status_code, r.json()["detail"]) == (
        400,
        "Only an agency has contact and scheme details",
    )
    custom = await client.patch(URL, json={"public_label": "Rivergate Homes"}, headers=h)
    assert custom.json()["advertising_status"] == "waiting"
    back = await client.patch(URL, json={"public_label": "Private landlord"}, headers=h)
    assert back.json()["advertising_status"] == "approved"


async def test_asking_for_another_review(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    who, h = await _as("agency_admin", client, cognito, idp, migrator_engine)
    r = await client.post(f"{URL}/advertising-review", headers=h)
    assert (r.status_code, r.json()["detail"]) == (
        409,
        "Your agency is not waiting on a decision you can ask about.",
    )
    await set_workspace_state(migrator_engine, who["agency"], advertising_status="refused")
    r = await client.post(f"{URL}/advertising-review", headers=h)
    assert r.status_code == 200, r.text
    assert (r.json()["advertising_status"], r.json()["details"]["advertising_note"]) == (
        "waiting",
        "",
    )
    actions = [a["action"] for a in await audit_rows(migrator_engine, who["agency"])]
    assert "workspace.review_request" in actions
