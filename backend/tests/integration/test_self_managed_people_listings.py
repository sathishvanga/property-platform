"""Self-managed workspaces in erasure, public listings and retention (spec 4.2, 4.5)."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.people import erasure
from app.people.retention import purge_applications
from tests.auth_helpers import bearer_for_role
from tests.factories import (
    add_tenancy_tenant,
    create_agency,
    create_application,
    create_landlord_link,
    create_listing,
    create_membership,
    create_property,
    create_tenancy,
    create_user,
    set_workspace_state,
)
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
OWNER_NAME = "Olivia Owner"


@pytest.fixture(autouse=True)
def _no_retry_delay(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(erasure, "RETRY_DELAYS_SECONDS", (0.0, 0.0, 0.0))


@pytest.fixture
async def owner(
    issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> dict[str, Any]:
    caller = await bearer_for_role(issuer, idp, migrator_engine, "owner_landlord")
    async with migrator_engine.begin() as conn:
        await conn.execute(
            text("UPDATE users SET full_name = :n, email = :e WHERE id = :u"),
            {
                "n": OWNER_NAME,
                "e": f"olivia-{uuid.uuid4().hex[:8]}@example.com",
                "u": caller["user"],
            },
        )
    return caller


async def test_owner_with_properties_cannot_be_erased(
    client: AsyncClient, owner: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    url = f"/api/v1/people/{owner['user']}"
    before = (await client.get(url, headers=owner["headers"])).json()
    assert before["erase_blockers"] == []
    assert before["can_erase"] is True

    # Any property counts, archived or not.
    await create_property(migrator_engine, owner["agency"], archived=True)
    body = (await client.get(url, headers=owner["headers"])).json()
    assert body["erase_blockers"] == ["owns_workspace_properties"]
    assert body["can_erase"] is False
    r = await client.post(
        f"{url}/erase", headers=owner["headers"], json={"confirm_name": OWNER_NAME}
    )
    assert r.status_code == 409
    assert "archive or hand over the properties first" in r.json()["detail"]
    async with migrator_engine.connect() as conn:
        erased = (
            await conn.execute(
                text("SELECT erased_at FROM users WHERE id = :u"), {"u": owner["user"]}
            )
        ).scalar_one()
    assert erased is None


async def test_owner_with_no_properties_can_be_erased(
    client: AsyncClient, owner: dict[str, Any]
) -> None:
    """Spec 4.5: refused only while the workspace has any property."""
    r = await client.post(
        f"/api/v1/people/{owner['user']}/erase",
        headers=owner["headers"],
        json={"confirm_name": OWNER_NAME},
    )
    assert r.status_code == 200, r.text
    assert r.json()["erased"] is True


async def test_other_agency_sees_no_workspace_details(
    client: AsyncClient,
    owner: dict[str, Any],
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    """An agency where the owner is also a landlord learns only "other_agency", never that the
    person owns a workspace with properties."""
    await create_property(migrator_engine, owner["agency"])
    agency = await create_agency(migrator_engine)
    await create_membership(migrator_engine, agency, owner["user"], "landlord")
    admin = await bearer_for_role(issuer, idp, migrator_engine, "agency_admin", agency)
    body = (await client.get(f"/api/v1/people/{owner['user']}", headers=admin["headers"])).json()
    assert body["erase_blockers"] == ["other_agency"]


async def test_owner_erases_a_former_applicant(
    client: AsyncClient, owner: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    prop = await create_property(migrator_engine, owner["agency"])
    await create_landlord_link(migrator_engine, owner["agency"], prop, owner["user"])
    listing = await create_listing(migrator_engine, owner["agency"], prop, status="published")
    applicant = await create_user(migrator_engine, full_name="Amelia Grant")
    await create_membership(migrator_engine, owner["agency"], applicant, "applicant")
    await create_application(
        migrator_engine, owner["agency"], listing, applicant, status="rejected"
    )
    r = await client.post(
        f"/api/v1/people/{applicant}/erase",
        headers=owner["headers"],
        json={"confirm_name": "Amelia Grant"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["erased"] is True


async def test_public_listing_shows_the_public_label(
    client: AsyncClient, owner: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    prop = await create_property(migrator_engine, owner["agency"])
    listing_slug = "PubLabel0001"
    await create_listing(
        migrator_engine, owner["agency"], prop, status="published", slug=listing_slug
    )
    r = await client.get(f"/api/v1/public/listings/{listing_slug}")
    assert r.status_code == 200, r.text
    agency = r.json()["agency"]
    assert agency["name"] == "Private landlord"
    assert agency["slug"].startswith("landlord-")
    assert "Olivia" not in r.text and "@" not in r.text and "My properties" not in r.text


async def test_public_listing_of_an_agency_uses_its_label(
    client: AsyncClient, migrator_engine: AsyncEngine
) -> None:
    agency = await create_agency(migrator_engine, "Riverside Lettings Limited")
    async with migrator_engine.begin() as conn:
        await conn.execute(
            text("UPDATE agencies SET public_label = 'Riverside Lettings' WHERE id = :a"),
            {"a": agency},
        )
    prop = await create_property(migrator_engine, agency)
    await create_listing(migrator_engine, agency, prop, status="published", slug="PubLabel0002")
    # A changed public name waits for an operator's look before it advertises (spec 12, D11).
    assert (await client.get("/api/v1/public/listings/PubLabel0002")).status_code == 404
    await set_workspace_state(migrator_engine, agency, advertising_status="approved")
    r = await client.get("/api/v1/public/listings/PubLabel0002")
    assert r.json()["agency"]["name"] == "Riverside Lettings"


async def test_retention_purges_self_managed_workspaces(
    owner: dict[str, Any], app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    now = datetime(2027, 6, 1, 3, 0, tzinfo=UTC)
    prop = await create_property(migrator_engine, owner["agency"])
    listing = await create_listing(migrator_engine, owner["agency"], prop, status="published")
    lead = await create_user(migrator_engine)
    await create_membership(migrator_engine, owner["agency"], lead, "applicant")
    application = await create_application(
        migrator_engine, owner["agency"], listing, lead, status="rejected"
    )
    async with migrator_engine.begin() as conn:
        await conn.execute(
            text("UPDATE applications SET decided_at = :t WHERE id = :a"),
            {"t": now - timedelta(days=181), "a": application},
        )
    await purge_applications(app_engine, retention_days=180, now=now)
    async with migrator_engine.connect() as conn:
        erased = (
            await conn.execute(
                text("SELECT erased_at IS NOT NULL FROM applications WHERE id = :a"),
                {"a": application},
            )
        ).scalar_one()
    assert erased is True


async def test_non_owners_see_the_public_label_not_the_workspace_name(
    client: AsyncClient,
    owner: dict[str, Any],
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    """The workspace name is private to the owner and co-owners: applicants and tenants get
    the public label (it is what listings show), also on the tenancy they read."""
    async with migrator_engine.begin() as conn:
        await conn.execute(
            text("UPDATE agencies SET name = 'Olivia Owner flats' WHERE id = :a"),
            {"a": owner["agency"]},
        )
    prop = await create_property(migrator_engine, owner["agency"])
    tenancy = await create_tenancy(migrator_engine, owner["agency"], prop, status="active")
    tenant = await bearer_for_role(issuer, idp, migrator_engine, "tenant", owner["agency"])
    await add_tenancy_tenant(
        migrator_engine, owner["agency"], tenancy, user_id=tenant["user"], is_lead=True
    )
    applicant = await bearer_for_role(issuer, idp, migrator_engine, "applicant", owner["agency"])
    co_owner = await bearer_for_role(issuer, idp, migrator_engine, "landlord", owner["agency"])

    async def names(caller: dict[str, Any]) -> tuple[str, str]:
        body = (await client.get("/api/v1/auth/me", headers=caller["headers"])).json()
        return body["memberships"][0]["agency_name"], body["memberships"][0]["role"]

    assert await names(tenant) == ("Private landlord", "tenant")
    assert await names(applicant) == ("Private landlord", "applicant")
    assert await names(owner) == ("Olivia Owner flats", "owner_landlord")
    assert await names(co_owner) == ("Olivia Owner flats", "landlord")

    for caller in (tenant, applicant):
        current = await client.get("/api/v1/workspaces/current", headers=caller["headers"])
        assert current.status_code == 200, current.text
        assert current.json()["name"] == "Private landlord"
        assert "Olivia" not in current.text
    for caller in (owner, co_owner):
        current = await client.get("/api/v1/workspaces/current", headers=caller["headers"])
        assert current.json()["name"] == "Olivia Owner flats"

    seen = await client.get(f"/api/v1/tenancies/{tenancy}", headers=tenant["headers"])
    assert seen.status_code == 200, seen.text
    assert seen.json()["agency_name"] == "Private landlord"
    assert "Olivia" not in seen.text
    owned = await client.get(f"/api/v1/tenancies/{tenancy}", headers=owner["headers"])
    assert owned.json()["agency_name"] == "Olivia Owner flats"
