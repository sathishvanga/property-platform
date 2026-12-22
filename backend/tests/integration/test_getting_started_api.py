"""Spec 12, D15: every step is ticked from real data."""

from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import login_with_role
from tests.factories import (
    create_listing,
    create_membership,
    create_property,
    create_tenancy,
    create_user,
)
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito

pytestmark = pytest.mark.integration
URL = "/api/v1/workspaces/current/getting-started"


async def _steps(client: AsyncClient) -> dict[str, bool]:
    body = (await client.get(URL)).json()
    return {s["key"]: s["done"] for s in body["steps"]}


async def test_an_agency_ticks_each_step_from_its_records(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    who = await login_with_role(client, cognito, idp, migrator_engine, "agency_admin")
    agency: UUID = who["agency"]
    h = {"X-CSRF-Token": who["csrf"]}
    assert await _steps(client) == dict.fromkeys(
        ["details", "team", "landlord", "property", "tenancy", "listing"], False
    )
    await create_membership(
        migrator_engine,
        agency,
        await create_user(migrator_engine),
        "agency_staff",
        status="pending",
    )
    await create_membership(migrator_engine, agency, await create_user(migrator_engine), "landlord")
    prop = await create_property(migrator_engine, agency)
    assert await _steps(client) == {
        "details": False,
        "team": True,
        "landlord": True,
        "property": True,
        "tenancy": False,
        "listing": False,
    }
    await create_tenancy(migrator_engine, agency, prop, status="active")
    await create_listing(migrator_engine, agency, prop, status="published")
    async with migrator_engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE agencies SET contact_email = 'o@example.test', "
                "contact_phone = '01134960000', office_postcode = 'LS1 5HD', "
                "redress_scheme = 'tpo', cmp_state = 'no_client_money', "
                "fees_url = 'https://example.test/fees' WHERE id = :a"
            ),
            {"a": agency},
        )
    assert all((await _steps(client)).values())
    assert (await client.get(URL)).json()["dismissed"] is False
    assert (await client.post(f"{URL}/dismiss", headers=h)).status_code == 204
    after = (await client.get(URL)).json()
    assert after["dismissed"] is True and len(after["steps"]) == 6


async def test_an_owner_gets_the_three_steps_that_apply(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    await login_with_role(client, cognito, idp, migrator_engine, "owner_landlord")
    assert list(await _steps(client)) == ["property", "tenancy", "listing"]
