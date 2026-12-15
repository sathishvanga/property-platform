"""Listing deposit (spec 5.4): optional, not negative, England cap of 5 or 6 weeks' rent."""

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import login_with_role
from tests.factories import create_listing, create_listing_photo, create_property, random_slug
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito

pytestmark = pytest.mark.integration
FIVE_WEEKS = "The deposit cannot be more than 5 weeks' rent (£1,673.07) for a property in England."


@pytest.fixture
async def staff(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> dict[str, Any]:
    me = await login_with_role(client, cognito, idp, migrator_engine, "agency_staff")
    me["h"] = {"X-CSRF-Token": me["csrf"]}
    return me


def _body(**overrides: Any) -> dict[str, Any]:
    return {
        "headline": "Flat",
        "description": "A flat.",
        "area_label": "Bow",
        "rent_pence": 145000,
        "rent_frequency": "monthly",
        "available_from": "2027-01-15",
        **overrides,
    }


def _errors(r: Any) -> list[dict[str, Any]]:
    assert r.status_code == 422, r.text
    errors: list[dict[str, Any]] = r.json()["errors"]
    return errors


async def test_deposit_is_optional_and_shown_on_the_listing(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    prop = await create_property(migrator_engine, staff["agency"])
    r = await client.post(f"/api/v1/properties/{prop}/listing", headers=staff["h"], json=_body())
    assert r.status_code == 201, r.text
    assert r.json()["deposit_pence"] is None
    listing = r.json()["id"]
    r = await client.patch(
        f"/api/v1/listings/{listing}", headers=staff["h"], json={"deposit_pence": 167307}
    )
    assert r.status_code == 200 and r.json()["deposit_pence"] == 167307
    r = await client.patch(
        f"/api/v1/listings/{listing}", headers=staff["h"], json={"deposit_pence": None}
    )
    assert r.status_code == 200 and r.json()["deposit_pence"] is None  # null removes it
    r = await client.patch(
        f"/api/v1/listings/{listing}", headers=staff["h"], json={"headline": None}
    )
    assert r.status_code == 422  # every other field still refuses null


async def test_england_cap_on_create_and_update(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    prop = await create_property(migrator_engine, staff["agency"], jurisdiction="england")
    over = await client.post(
        f"/api/v1/properties/{prop}/listing", headers=staff["h"], json=_body(deposit_pence=167308)
    )
    assert _errors(over) == [{"loc": ["body", "deposit_pence"], "msg": FIVE_WEEKS}]
    negative = await client.post(
        f"/api/v1/properties/{prop}/listing", headers=staff["h"], json=_body(deposit_pence=-1)
    )
    assert _errors(negative)[0]["loc"] == ["body", "deposit_pence"]
    ok = await client.post(
        f"/api/v1/properties/{prop}/listing", headers=staff["h"], json=_body(deposit_pence=167307)
    )
    assert ok.status_code == 201, ok.text
    listing = ok.json()["id"]
    # Lowering the rent below what the deposit allows is refused on the deposit field.
    lower = await client.patch(
        f"/api/v1/listings/{listing}", headers=staff["h"], json={"rent_pence": 100000}
    )
    assert _errors(lower) == [
        {
            "loc": ["body", "deposit_pence"],
            "msg": "The deposit cannot be more than 5 weeks' rent (£1,153.84) "
            "for a property in England.",
        }
    ]
    # Weekly rent at £52,000 a year: six weeks.
    weekly = await client.patch(
        f"/api/v1/listings/{listing}",
        headers=staff["h"],
        json={"rent_pence": 100000, "rent_frequency": "weekly", "deposit_pence": 600001},
    )
    assert _errors(weekly)[0]["msg"] == (
        "The deposit cannot be more than 6 weeks' rent (£6,000) for a property in England."
    )
    six = await client.patch(
        f"/api/v1/listings/{listing}",
        headers=staff["h"],
        json={"rent_pence": 100000, "rent_frequency": "weekly", "deposit_pence": 600000},
    )
    assert six.status_code == 200, six.text


@pytest.mark.parametrize("jurisdiction", ["wales", "scotland", "northern_ireland"])
async def test_outside_england_only_not_negative_is_checked(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine, jurisdiction: str
) -> None:
    prop = await create_property(migrator_engine, staff["agency"], jurisdiction=jurisdiction)
    r = await client.post(
        f"/api/v1/properties/{prop}/listing", headers=staff["h"], json=_body(deposit_pence=900000)
    )
    assert r.status_code == 201, r.text


async def test_public_listing_payload_shows_the_deposit(
    client: AsyncClient, migrator_engine: AsyncEngine, staff: dict[str, Any]
) -> None:
    agency = staff["agency"]
    slug = random_slug()
    listing = await create_listing(
        migrator_engine,
        agency,
        await create_property(migrator_engine, agency),
        status="published",
        slug=slug,
    )
    await create_listing_photo(migrator_engine, agency, listing)
    r = await client.get(f"/api/v1/public/listings/{slug}")
    assert r.status_code == 200 and r.json()["deposit_pence"] is None
    r = await client.patch(
        f"/api/v1/listings/{listing}", headers=staff["h"], json={"deposit_pence": 100000}
    )
    assert r.status_code == 200, r.text
    assert (await client.get(f"/api/v1/public/listings/{slug}")).json()["deposit_pence"] == 100000
