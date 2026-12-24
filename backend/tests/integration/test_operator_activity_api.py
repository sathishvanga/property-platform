"""Spec 12, D37: operators can see what operators did."""

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import login_as_operator
from tests.factories import create_agency, create_postcode_sector, new_sector
from tests.integration.test_marketplace_public_api import _live
from tests.oidc_fakes import FakeCognito

pytestmark = pytest.mark.integration
BASE = "/api/v1/operator"


async def test_the_log_shows_action_operator_target_and_reason(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    operator = await login_as_operator(client, cognito, migrator_engine)
    h = {"X-CSRF-Token": operator["csrf"]}
    mine = {"operator": str(operator["user"])}
    agency = await create_agency(migrator_engine, "Logged Lettings")
    suspended = await client.post(
        f"{BASE}/workspaces/{agency}/suspend", json={"reason": "Many reports of a scam"}, headers=h
    )
    assert suspended.status_code == 200
    looked = await client.post(
        f"{BASE}/accounts/lookup", json={"email": "nobody.here@example.com"}, headers=h
    )
    assert looked.status_code == 200
    log = (await client.get(f"{BASE}/activity", params=mine)).json()
    assert [
        (i["action"], i["target_type"], i["target_id"], i["target_label"], i["reason"])
        for i in log["items"]
    ] == [
        ("operator.account_lookup", None, None, None, None),
        (
            "operator.workspace_suspend",
            "workspace",
            str(agency),
            "Logged Lettings",
            "Many reports of a scam",
        ),
    ]
    assert log["items"][1]["operator_name"] == "Olive Operator"
    assert (log["page"], log["total"], log["total_pages"]) == (1, 2, 1)
    only = (
        await client.get(f"{BASE}/activity", params=mine | {"action": "operator.workspace_suspend"})
    ).json()
    assert [i["action"] for i in only["items"]] == ["operator.workspace_suspend"]
    for bad in ({"action": "auth.login"}, {"operator": "someone"}, {"page": 0}):
        assert (await client.get(f"{BASE}/activity", params=bad)).status_code == 422, bad
    # Reading the log is not itself logged, and sign-ins are not in it.
    again = (await client.get(f"{BASE}/activity", params=mine)).json()
    assert again["total"] == 2
    # Everyone's actions, newest first: this operator's two are at the head of the whole log.
    everyone = (await client.get(f"{BASE}/activity")).json()
    assert everyone["total"] >= 2
    assert [i["id"] for i in everyone["items"][:2]] == [i["id"] for i in log["items"]]
    nobody = (await client.get(f"{BASE}/activity", params={"operator": str(uuid.uuid4())})).json()
    assert (nobody["items"], nobody["total"], nobody["total_pages"]) == ([], 0, 1)


async def test_a_listing_is_named_by_its_headline_and_opened_by_its_slug(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    operator = await login_as_operator(client, cognito, migrator_engine)
    h = {"X-CSRF-Token": operator["csrf"]}
    sector = new_sector()
    await create_postcode_sector(migrator_engine, sector, town="London")
    _, _, slug = await _live(migrator_engine, sector=sector)
    taken = await client.post(
        f"{BASE}/listings/{slug}/take-down", json={"reason": "scam", "note": "x"}, headers=h
    )
    assert taken.status_code == 200, taken.text
    headline = taken.json()["listing"]["headline"]
    assert headline and headline != slug
    log = (await client.get(f"{BASE}/activity", params={"operator": str(operator["user"])})).json()
    [row] = log["items"]
    assert (row["action"], row["target_type"], row["target_id"], row["target_label"]) == (
        "marketplace.take_down",
        "listing",
        slug,
        headline,
    )
    assert (await client.get(f"{BASE}/listings/{row['target_id']}")).status_code == 200
    # Once it has left the marketplace its words are the agency's own again: the code is shown.
    async with migrator_engine.begin() as conn:
        await conn.execute(text("DELETE FROM marketplace_listings WHERE slug = :s"), {"s": slug})
    log = (await client.get(f"{BASE}/activity", params={"operator": str(operator["user"])})).json()
    assert (log["items"][0]["target_id"], log["items"][0]["target_label"]) == (slug, slug)
