"""Spec 12, D16: one read model for Team, Landlords and Tenants."""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from app.people import listing
from tests.auth_helpers import login_with_role
from tests.factories import (
    add_tenancy_tenant,
    create_agency,
    create_landlord_link,
    create_membership,
    create_property,
    create_tenancy,
    create_user,
    set_invite_sent,
    set_user_erased,
)
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito

pytestmark = pytest.mark.integration
URL = "/api/v1/people"


async def _person(
    engine: AsyncEngine, agency: UUID, role: str, name: str, status: str = "active"
) -> tuple[UUID, UUID]:
    user = await create_user(engine, full_name=name)
    return user, await create_membership(engine, agency, user, role, status=status)


async def _names(client: AsyncClient, **params: Any) -> list[str]:
    r = await client.get(URL, params=params)
    assert r.status_code == 200, r.text
    return [row["full_name"] for row in r.json()["items"]]


async def test_each_group_lists_its_roles_by_name_with_states_and_counts(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    who = await login_with_role(client, cognito, idp, migrator_engine, "agency_admin")
    agency: UUID = who["agency"]
    await _person(migrator_engine, agency, "agency_staff", "Zed Staff")
    lara, _ = await _person(migrator_engine, agency, "landlord", "Lara Landlord")
    _, expired = await _person(migrator_engine, agency, "landlord", "Eve Expired", "pending")
    _, never = await _person(migrator_engine, agency, "landlord", "Ned Notinvited", "pending")
    await _person(migrator_engine, agency, "landlord", "Ian Invited", "pending")
    await _person(migrator_engine, agency, "landlord", "Rex Removed", "removed")
    tess, _ = await _person(migrator_engine, agency, "tenant", "Tess Tenant")
    # An applicant and the same person in two roles: one row per role, in its own group.
    await _person(migrator_engine, agency, "applicant", "Abe Applicant")
    await create_membership(migrator_engine, agency, tess, "applicant")
    await set_invite_sent(migrator_engine, agency, expired, datetime.now(UTC) - timedelta(days=8))
    await set_invite_sent(migrator_engine, agency, never, None)
    prop = await create_property(migrator_engine, agency)
    await create_landlord_link(migrator_engine, agency, prop, lara)
    tenancy = await create_tenancy(migrator_engine, agency, prop, status="active")
    await add_tenancy_tenant(migrator_engine, agency, tenancy, user_id=tess, is_lead=True)
    # Another agency's people never appear.
    await _person(migrator_engine, await create_agency(migrator_engine), "landlord", "Olga Other")

    team = (await client.get(URL, params={"group": "team"})).json()
    assert [(r["full_name"], r["role"], r["is_you"]) for r in team["items"]] == [
        ("Test User", "agency_admin", True),
        ("Zed Staff", "agency_staff", False),
    ]
    assert team["pending"] == 0
    landlords = (await client.get(URL, params={"group": "landlords"})).json()
    assert {r["full_name"]: r["state"] for r in landlords["items"]} == {
        "Eve Expired": "invite_expired",
        "Ian Invited": "invited",
        "Lara Landlord": "active",
        "Ned Notinvited": "not_invited",
    }
    assert [r["full_name"] for r in landlords["items"]] == sorted(
        r["full_name"] for r in landlords["items"]
    )
    assert (landlords["total"], landlords["page"], landlords["total_pages"]) == (4, 1, 1)
    assert landlords["pending"] == 2  # invited and expired; not the one never invited
    lara_row = next(r for r in landlords["items"] if r["full_name"] == "Lara Landlord")
    assert (lara_row["properties"], lara_row["invite_expires_at"]) == (1, None)
    assert (lara_row["user_id"], lara_row["invited_at"]) == (str(lara), None)
    ian = next(r for r in landlords["items"] if r["full_name"] == "Ian Invited")
    assert ian["invited_at"] is not None and ian["invite_expires_at"] is not None
    assert ian["since"] == ian["invited_at"]
    assert await _names(client, group="landlords", state="removed") == ["Rex Removed"]
    assert await _names(client, group="landlords", state="invite_expired") == ["Eve Expired"]
    assert await _names(client, group="landlords", state="invited") == ["Ian Invited"]
    assert await _names(client, group="landlords", state="not_invited") == ["Ned Notinvited"]
    assert await _names(client, group="landlords", state="active") == ["Lara Landlord"]
    tenants = (await client.get(URL, params={"group": "tenants"})).json()
    assert [(r["full_name"], r["tenancies"]) for r in tenants["items"]] == [("Tess Tenant", 1)]
    # The filter does not change the group's count of people waiting on an invite.
    removed = (await client.get(URL, params={"group": "landlords", "state": "removed"})).json()
    assert (removed["total"], removed["pending"]) == (1, 2)


async def test_search_matches_name_or_email_and_escapes_wildcards(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    who = await login_with_role(client, cognito, idp, migrator_engine, "agency_staff")
    agency: UUID = who["agency"]
    email = f"lara.x9-{agency.hex[:8]}@example.test"
    user = await create_user(migrator_engine, full_name="Lara Landlord", email=email)
    await create_membership(migrator_engine, agency, user, "landlord")
    await _person(migrator_engine, agency, "landlord", "Milo Other")
    assert await _names(client, group="landlords", q="lara") == ["Lara Landlord"]
    assert await _names(client, group="landlords", q="  LARA.X9-  ") == ["Lara Landlord"]
    assert await _names(client, group="landlords", q="%%") == []
    assert await _names(client, group="landlords", q="__") == []
    assert await _names(client, group="landlords", q="lara", state="removed") == []
    assert await _names(client, group="tenants", q="lara") == []
    for q in ("l", " l "):
        short = await client.get(URL, params={"group": "landlords", "q": q})
        assert short.status_code == 422
        assert short.json()["errors"] == [
            {"loc": ["query", "q"], "msg": "Type at least 2 characters to search"}
        ]


async def test_an_erased_person_is_listed_without_their_details(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    who = await login_with_role(client, cognito, idp, migrator_engine, "agency_admin")
    user, _ = await _person(migrator_engine, who["agency"], "tenant", "Gone Person", "removed")
    await set_user_erased(migrator_engine, user)
    params = {"group": "tenants", "state": "removed"}
    [row] = (await client.get(URL, params=params)).json()["items"]
    assert (row["full_name"], row["email"]) == ("", "")
    # The placeholder address erasure leaves behind is not searchable.
    assert await _names(client, q="erased", **params) == []
    assert await _names(client, q="invalid", **params) == []


async def test_the_list_is_paged_fifty_at_a_time(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert listing.PAGE_SIZE == 50
    monkeypatch.setattr(listing, "PAGE_SIZE", 2)
    who = await login_with_role(client, cognito, idp, migrator_engine, "agency_admin")
    for name in ("Ann One", "Bob Two", "Cat Three"):
        await _person(migrator_engine, who["agency"], "tenant", name)
    first = (await client.get(URL, params={"group": "tenants"})).json()
    assert [r["full_name"] for r in first["items"]] == ["Ann One", "Bob Two"]
    assert (first["total"], first["page"], first["total_pages"]) == (3, 1, 2)
    second = (await client.get(URL, params={"group": "tenants", "page": 2})).json()
    assert [r["full_name"] for r in second["items"]] == ["Cat Three"]
    beyond = (await client.get(URL, params={"group": "tenants", "page": 9})).json()
    assert (beyond["items"], beyond["total"]) == ([], 3)


@pytest.mark.parametrize(
    ("role", "group", "status"),
    [
        ("agency_staff", "team", 200),
        ("agency_staff", "landlords", 200),
        ("owner_landlord", "team", 403),
        ("owner_landlord", "landlords", 200),
        ("owner_landlord", "tenants", 200),
        ("landlord", "landlords", 403),
        ("tenant", "tenants", 403),
    ],
)
async def test_who_may_read_which_group(
    role: str,
    group: str,
    status: int,
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    await login_with_role(client, cognito, idp, migrator_engine, role)
    assert (await client.get(URL, params={"group": group})).status_code == status


async def test_bad_parameters_are_422(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    await login_with_role(client, cognito, idp, migrator_engine, "agency_admin")
    cases: list[dict[str, Any]] = [
        {},
        {"group": "everyone"},
        {"group": "team", "state": "gone"},
        {"group": "team", "page": 0},
        {"group": "team", "q": "x" * 101},
    ]
    for params in cases:
        assert (await client.get(URL, params=params)).status_code == 422, params
