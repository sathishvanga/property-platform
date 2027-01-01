"""Spec 12, D8 to D13: a workspace's listings are public only while it is active and can
advertise, and publishing is refused until then."""

import uuid
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.workspaces.advertising import REFUSED, WAITING_AGENCY, WAITING_LANDLORD
from tests.auth_helpers import login_as, me
from tests.factories import (
    create_listing,
    create_postcode_sector,
    create_property,
    create_self_managed_workspace,
    create_signed_up_agency,
    create_user,
    new_sector,
    set_workspace_state,
)
from tests.integration.test_marketplace_public_api import _live
from tests.oidc_fakes import FakeCognito

pytestmark = pytest.mark.integration
BASE = "/api/v1/public/marketplace"


async def _seen(client: AsyncClient, slug: str, town: str) -> dict[str, bool]:
    detail = await client.get(f"{BASE}/listings/{slug}")
    return {
        "detail": detail.status_code == 200,
        "search": slug in (await client.get(f"{BASE}/search", params={"town": town})).text,
        "sitemap": slug in (await client.get(f"{BASE}/sitemap")).text,
        "locations": town in (await client.get(f"{BASE}/locations", params={"q": town})).text,
        "areas": town in (await client.get(f"{BASE}/areas")).text,
    }


async def test_listings_follow_the_workspace_in_every_public_read(
    client: AsyncClient, migrator_engine: AsyncEngine
) -> None:
    sector, town = new_sector(), f"Zq{uuid.uuid4().hex[:8]}"
    await create_postcode_sector(migrator_engine, sector, town=town)
    agency, _, slug = await _live(migrator_engine, sector=sector, town=town)
    everywhere = dict.fromkeys(["detail", "search", "sitemap", "locations", "areas"], True)
    nowhere = dict.fromkeys(everywhere, False)
    assert await _seen(client, slug, town) == everywhere
    for change in (
        {"advertising_status": "waiting"},
        {"advertising_status": "refused"},
        {"advertising_status": "approved", "status": "suspended"},
    ):
        await set_workspace_state(migrator_engine, agency, **change)
        assert await _seen(client, slug, town) == nowhere, change
        assert (await client.get(f"{BASE}/listings/{slug}")).status_code == 410
        report = await client.post(f"{BASE}/reports", json={"slug": slug, "reason": "scam"})
        assert report.status_code == 410
        assert (await client.get(f"/api/v1/public/listings/{slug}")).status_code in (404, 410)
    await set_workspace_state(migrator_engine, agency, status="active")
    assert await _seen(client, slug, town) == everywhere


async def test_the_public_listing_carries_what_the_agent_states(
    client: AsyncClient, migrator_engine: AsyncEngine
) -> None:
    sector = new_sector()
    await create_postcode_sector(migrator_engine, sector, town="London")
    agency, _, slug = await _live(migrator_engine, sector=sector)
    body: dict[str, Any] = (await client.get(f"{BASE}/listings/{slug}")).json()
    assert body["advertiser"] == {
        "is_agent": True,
        "redress_scheme": None,
        "redress_number": "",
        "cmp_state": "not_recorded",
        "cmp_scheme": None,
        "cmp_number": "",
        "fees_url": "",
    }
    async with migrator_engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE agencies SET redress_scheme = 'tpo', redress_number = 'T01234', "
                "cmp_state = 'no_client_money', fees_url = 'https://example.test/fees' "
                "WHERE id = :a"
            ),
            {"a": agency},
        )
    advertiser = (await client.get(f"{BASE}/listings/{slug}")).json()["advertiser"]
    assert (advertiser["redress_scheme"], advertiser["redress_number"]) == ("tpo", "T01234")
    assert advertiser["cmp_state"] == "no_client_money"
    assert advertiser["fees_url"] == "https://example.test/fees"


async def _founder(
    client: AsyncClient, cognito: FakeCognito, engine: AsyncEngine
) -> tuple[UUID, dict[str, str]]:
    sub, email = f"sub-{uuid.uuid4()}", f"founder-{uuid.uuid4().hex[:8]}@example.test"
    user = await create_user(engine, sub=sub, email=email)
    agency, _ = await create_signed_up_agency(engine, user)
    assert (await login_as(client, cognito, sub=sub, email=email)).status_code == 302
    return agency, {"X-CSRF-Token": (await me(client))["csrf_token"]}


async def test_publish_is_refused_until_the_workspace_can_advertise(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    agency, h = await _founder(client, cognito, migrator_engine)
    listing = await create_listing(
        migrator_engine, agency, await create_property(migrator_engine, agency)
    )
    r = await client.post(f"/api/v1/listings/{listing}/publish", headers=h)
    assert (r.status_code, r.json()["type"]) == (409, "advertising-not-switched-on")
    assert r.json()["detail"] == WAITING_AGENCY
    await set_workspace_state(migrator_engine, agency, advertising_status="refused")
    r = await client.post(f"/api/v1/listings/{listing}/publish", headers=h)
    assert (r.status_code, r.json()["detail"]) == (409, REFUSED)
    async with migrator_engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        status = (
            await conn.execute(text("SELECT status FROM listings WHERE id = :l"), {"l": listing})
        ).scalar_one()
    assert status == "draft"
    # Once the workspace can advertise the gate is passed: the next refusal is the ordinary
    # one for a listing with no photo.
    await set_workspace_state(migrator_engine, agency, advertising_status="approved")
    r = await client.post(f"/api/v1/listings/{listing}/publish", headers=h)
    assert (r.status_code, r.json()["detail"]) == (409, "Add at least one photo before publishing")


async def test_a_landlord_publishes_only_after_one_approval(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    """One approval covers every later listing; before it a listing stays a draft."""
    sub, email = f"sub-{uuid.uuid4()}", f"owner-{uuid.uuid4().hex[:8]}@example.test"
    owner = await create_user(migrator_engine, sub=sub, email=email)
    workspace, _ = await create_self_managed_workspace(migrator_engine, owner, approved=False)
    assert (await login_as(client, cognito, sub=sub, email=email)).status_code == 302
    h = {"X-CSRF-Token": (await me(client))["csrf_token"]}
    listings = [
        await create_listing(
            migrator_engine, workspace, await create_property(migrator_engine, workspace)
        )
        for _ in range(2)
    ]
    for listing in listings:
        r = await client.post(f"/api/v1/listings/{listing}/publish", headers=h)
        assert (r.status_code, r.json()["detail"]) == (409, WAITING_LANDLORD)
        assert (await client.get(f"/api/v1/listings/{listing}")).json()["status"] == "draft"
    await set_workspace_state(migrator_engine, workspace, advertising_status="approved")
    for listing in listings:  # past the gate: what is left is the ordinary check for a photo
        r = await client.post(f"/api/v1/listings/{listing}/publish", headers=h)
        assert r.json()["detail"] == "Add at least one photo before publishing"
