"""Spec 12, D1 to D7: a signed-in person creates an agency and is its admin at once."""

import uuid
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from app.workspaces.names import CHARACTERS, PLATFORM, WEB_ADDRESS
from app.workspaces.schemas import MEMBERSHIP_NUMBER
from tests.auth_helpers import login_as, me
from tests.factories import audit_rows, create_user
from tests.fakes import FakeEmailSender, FakeIdentityProvider
from tests.oidc_fakes import FakeCognito

pytestmark = pytest.mark.integration
BODY: dict[str, Any] = {
    "name": "Hartley Lettings Ltd",
    "public_label": "Hartley Lettings",
    "contact_email": "office@hartley.example",
    "contact_phone": "0113 496 0000",
    "office_postcode": "ls1 5hd",
    "accept_terms": True,
}


async def _signed_in(
    client: AsyncClient, cognito: FakeCognito, engine: AsyncEngine
) -> tuple[UUID, str, dict[str, str]]:
    sub, email = f"sub-{uuid.uuid4()}", f"founder-{uuid.uuid4().hex[:8]}@example.test"
    user = await create_user(engine, sub=sub, email=email)
    assert (await login_as(client, cognito, sub=sub, email=email)).status_code == 302
    return user, email, {"X-CSRF-Token": (await me(client))["csrf_token"]}


async def test_sign_up_makes_the_caller_the_admin_of_a_waiting_agency(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    outbox: FakeEmailSender,
    migrator_engine: AsyncEngine,
) -> None:
    user, email, h = await _signed_in(client, cognito, migrator_engine)
    assert (await me(client))["memberships"] == []
    r = await client.post("/api/v1/agencies", json=BODY, headers=h)
    assert r.status_code == 201, r.text
    created = r.json()
    assert created["workspace"]["name"] == "Hartley Lettings Ltd"
    assert created["workspace"]["kind"] == "agency"
    assert idp.users == {}  # no identity-provider call at all
    mine = (await me(client))["memberships"]
    assert [(m["id"], m["role"], m["agency_status"], m["advertising_status"]) for m in mine] == [
        (created["membership_id"], "agency_admin", "active", "waiting")
    ]
    switched = await client.post(
        "/api/v1/auth/switch-membership",
        json={"membership_id": created["membership_id"]},
        headers=h,
    )
    assert switched.status_code == 204
    assert "staff.invite" in (await me(client))["permissions"]
    [welcome] = outbox.of_type("agency.welcome")
    assert welcome.to == email
    assert "Hartley" not in welcome.subject + welcome.text  # no names in emails
    rows = await audit_rows(migrator_engine, UUID(created["workspace"]["id"]))
    assert [(a["action"], a["target_id"]) for a in rows if a["action"] == "agency.create"] == [
        ("agency.create", created["workspace"]["id"])
    ]
    assert "Hartley" not in str(rows)


async def test_optional_details_are_stored_and_normalised(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    _, _, h = await _signed_in(client, cognito, migrator_engine)
    body = BODY | {
        "office_address": "12 Park Row, Leeds",
        "redress_scheme": "tpo",
        "redress_number": "T01234",
        "cmp_state": "member",
        "cmp_scheme": "propertymark",
        "cmp_number": " C/0012-345 A ",
        "fees_url": "https://hartley.example/fees",
    }
    created = (await client.post("/api/v1/agencies", json=body, headers=h)).json()
    await client.post(
        "/api/v1/auth/switch-membership",
        json={"membership_id": created["membership_id"]},
        headers=h,
    )
    details = (await client.get("/api/v1/workspaces/current")).json()["details"]
    assert details["office_postcode"] == "LS1 5HD"
    assert (details["redress_number"], details["cmp_number"]) == ("T01234", "C/0012-345 A")
    assert (details["cmp_state"], details["cmp_scheme"]) == ("member", "propertymark")
    assert details["fees_url"] == "https://hartley.example/fees"
    assert details["terms_accepted_at"] is not None


@pytest.mark.parametrize(
    ("change", "field"),
    [
        ({"name": "H"}, "name"),
        ({"public_label": "Property Platform"}, "public_label"),
        ({"contact_email": "not-an-email"}, "contact_email"),
        ({"contact_phone": "12"}, "contact_phone"),
        ({"office_postcode": "nowhere"}, "office_postcode"),
        ({"accept_terms": False}, "accept_terms"),
        ({"fees_url": "http://hartley.example/fees"}, "fees_url"),
        ({"fees_url": "https://user:pw@hartley.example"}, "fees_url"),
        ({"cmp_state": "member"}, "cmp_scheme"),
        ({"redress_scheme": "made-up"}, "redress_scheme"),
        ({"redress_number": "x" * 41}, "redress_number"),
        # A membership number is a number: no link, no message, no other alphabet (L1).
        ({"redress_number": "see https://pay.example"}, MEMBERSHIP_NUMBER),
        ({"redress_number": "T01234 <b>"}, MEMBERSHIP_NUMBER),
        ({"cmp_number": "C0012345, call 0113 496 0000"}, MEMBERSHIP_NUMBER),
        ({"cmp_number": "\u0421 0012345"}, MEMBERSHIP_NUMBER),
    ],
)
async def test_validation(
    change: dict[str, Any],
    field: str,
    client: AsyncClient,
    cognito: FakeCognito,
    migrator_engine: AsyncEngine,
) -> None:
    _, _, h = await _signed_in(client, cognito, migrator_engine)
    r = await client.post("/api/v1/agencies", json=BODY | change, headers=h)
    assert r.status_code == 422, r.text
    assert field in str(r.json())
    assert (await me(client))["memberships"] == []


@pytest.mark.parametrize(
    ("change", "message"),
    [
        # A Cyrillic "a": the name reads as "Hartley Lettings" and is not that name.
        ({"public_label": "H\u0430rtley Lettings"}, CHARACTERS),
        ({"name": "\uff28artley Lettings Ltd"}, CHARACTERS),
        ({"public_label": "PropertyPlatform Lettings"}, PLATFORM),
        ({"name": "Property-Platform Support Ltd"}, PLATFORM),
        ({"public_label": "www.hartley-lets"}, WEB_ADDRESS),
        ({"public_label": "Pay at hartley.co.uk"}, WEB_ADDRESS),
        ({"name": "Hartley Lettings.com"}, WEB_ADDRESS),
    ],
)
async def test_names_that_could_pass_for_something_else_are_refused(
    change: dict[str, Any],
    message: str,
    client: AsyncClient,
    cognito: FakeCognito,
    migrator_engine: AsyncEngine,
) -> None:
    """Security review M4 (spec 12, D55), at sign-up and in the settings."""
    _, _, h = await _signed_in(client, cognito, migrator_engine)
    r = await client.post("/api/v1/agencies", json=BODY | change, headers=h)
    assert r.status_code == 422, r.text
    [error] = r.json()["errors"]
    assert (error["loc"][-1], error["msg"]) == (next(iter(change)), f"Value error, {message}")
    assert (await me(client))["memberships"] == []
    created = (await client.post("/api/v1/agencies", json=BODY, headers=h)).json()
    await client.post(
        "/api/v1/auth/switch-membership",
        json={"membership_id": created["membership_id"]},
        headers=h,
    )
    changed = await client.patch("/api/v1/workspaces/current", json=change, headers=h)
    assert changed.status_code == 422, changed.text
    assert message in changed.text


async def test_ordinary_names_with_full_stops_and_slashes_are_accepted(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    _, _, h = await _signed_in(client, cognito, migrator_engine)
    body = BODY | {"name": "A. Smith & Co.", "public_label": "Lettings 24/7"}
    r = await client.post("/api/v1/agencies", json=body, headers=h)
    assert r.status_code == 201, r.text
    assert r.json()["workspace"]["name"] == "A. Smith & Co."


async def test_the_fourth_agency_is_refused(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    _, _, h = await _signed_in(client, cognito, migrator_engine)
    for n in range(3):
        ok = await client.post("/api/v1/agencies", json=BODY | {"name": f"Agency {n}0"}, headers=h)
        assert ok.status_code == 201
    r = await client.post("/api/v1/agencies", json=BODY, headers=h)
    assert (r.status_code, r.json()["type"]) == (409, "agency-limit")
    assert r.json()["detail"] == (
        "You have already set up 3 agencies with this account. "
        "Contact support if you need another."
    )
    assert len((await me(client))["memberships"]) == 3


async def test_creation_is_rate_limited_and_needs_a_session(
    app: FastAPI, client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    assert (await client.post("/api/v1/agencies", json=BODY)).status_code == 401
    _, _, h = await _signed_in(client, cognito, migrator_engine)
    app.state.settings.rate_limit_agency_create_per_minute = 1
    app.state.settings.trusted_proxy_hops = 1
    h = h | {"X-Forwarded-For": f"203.0.113.{uuid.uuid4().int % 250}"}  # a fresh client address
    assert (await client.post("/api/v1/agencies", json=BODY, headers=h)).status_code == 201
    assert (await client.post("/api/v1/agencies", json=BODY, headers=h)).status_code == 429
    assert len((await me(client))["memberships"]) == 1
