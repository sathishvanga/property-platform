from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import bearer_for_role
from tests.factories import (
    add_tenancy_tenant,
    complete_agreement,
    create_landlord_link,
    create_membership,
    create_tenancy,
    create_user,
)
from tests.fakes import FakeEmailSender, FakeIdentityProvider
from tests.integration.test_apply_api import _form
from tests.integration.test_conversations_api import _exec
from tests.integration.test_viewings_api import (
    ADDRESS,
    _as_member,
    _body,
    _person,
    _published,
    _starts,
)
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
AREA = "Canary Wharf"


async def _told(client: AsyncClient, h: dict[str, str]) -> list[tuple[str, str, str]]:
    r = await client.get("/api/v1/notifications", headers=h)
    assert r.status_code == 200, r.text
    return [(n["type"], n["title"], n["link"]) for n in r.json()["items"]]


async def _world(
    issuer: FakeIssuer, idp: FakeIdentityProvider, engine: AsyncEngine, authority: str = "landlord"
) -> dict[str, Any]:
    """A published listing with a staff member, the property's landlord, and a landlord of
    nothing here; a viewer; and a staff member of another workspace."""
    w = await _published(engine)
    agency = w["agency"]
    if authority == "agency":
        await _exec(
            engine,
            agency,
            "UPDATE properties SET approval_authority = 'agency' WHERE id = :p",
            p=w["property"],
        )
    w["staff"] = (await bearer_for_role(issuer, idp, engine, "agency_staff", agency))["headers"]
    landlord = await bearer_for_role(issuer, idp, engine, "landlord", agency)
    await create_landlord_link(engine, agency, w["property"], landlord["user"])
    w["landlord"] = landlord["headers"]
    w["stranger"] = (await bearer_for_role(issuer, idp, engine, "landlord", agency))["headers"]
    w["elsewhere"] = (await bearer_for_role(issuer, idp, engine, "agency_staff"))["headers"]
    return w


async def _apply(
    client: AsyncClient, issuer: FakeIssuer, engine: AsyncEngine, w: dict[str, Any]
) -> dict[str, Any]:
    who = await _person(issuer, engine)
    r = await client.post(f"/api/v1/apply/{w['slug']}", headers=who["h"], json=_form())
    assert r.status_code == 201, r.text
    who["application"] = r.json()["id"]
    who["m"] = await _as_member(engine, who, w["agency"])
    return who


async def _record_checks(
    client: AsyncClient, w: dict[str, Any], application: str
) -> list[dict[str, Any]]:
    url = f"/api/v1/applications/{application}"
    people: list[dict[str, Any]] = (await client.get(url, headers=w["staff"])).json()["people"]
    for person in people:
        r = await client.put(
            f"{url}/people/{person['id']}/checks/right_to_rent",
            headers=w["staff"],
            json={"status": "passed"},
        )
        assert r.status_code == 200, r.text
    return people


async def test_an_application_from_received_to_approved(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    outbox: FakeEmailSender,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    who = await _apply(client, issuer, migrator_engine, w)
    link = f"/applications/{who['application']}"
    received = ("application.received", f"New application for {ADDRESS}", link)
    assert await _told(client, w["staff"]) == [received]
    assert await _told(client, w["landlord"]) == [received]
    assert len(outbox.of_type("application.received")) == 2
    for h in (w["stranger"], w["elsewhere"], who["m"]):
        assert await _told(client, h) == []

    # Only the last required check tells the landlord, and recording it again tells nobody.
    people = await _record_checks(client, w, who["application"])
    assert len(people) == 3
    await _record_checks(client, w, who["application"])
    ready = (
        "application.ready",
        f"An application for {ADDRESS} is ready for your decision",
        link,
    )
    assert await _told(client, w["landlord"]) == [ready, received]
    assert await _told(client, w["staff"]) == [received]

    # A viewing still open is cancelled by the approval, and its requester hears of it.
    viewer = await _person(issuer, migrator_engine)
    r = await client.post(
        f"/api/v1/viewings/request/{w['slug']}", headers=viewer["h"], json=_body()
    )
    assert r.status_code == 201, r.text
    viewer["m"] = await _as_member(migrator_engine, viewer, w["agency"])
    r = await client.post(f"/api/v1{link}/approve", headers=w["landlord"])
    assert r.status_code == 200, r.text
    assert await _told(client, viewer["m"]) == [
        ("viewing.cancelled", f"Your viewing of {AREA} has been cancelled", "/my-viewings")
    ]
    title = f"Your application for {AREA} has been approved"
    assert await _told(client, who["m"]) == [
        ("application.approved", title, f"/my-applications/{who['application']}")
    ]
    [email] = outbox.of_type("application.approved")
    assert email.subject == title and "River Street" not in email.text
    everything = str([(e.subject, e.text) for e in outbox.sent])
    assert "Amelia" not in everything and "Grant" not in everything


async def test_when_the_agency_decides_the_landlord_is_not_told(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    outbox: FakeEmailSender,
) -> None:
    w = await _world(issuer, idp, migrator_engine, "agency")
    who = await _apply(client, issuer, migrator_engine, w)
    await _record_checks(client, w, who["application"])
    assert await _told(client, w["landlord"]) == []
    assert [t for t, _, _ in await _told(client, w["staff"])] == ["application.received"]

    reason = "The income is too low"
    url = f"/api/v1/applications/{who['application']}"
    r = await client.post(f"{url}/reject", headers=w["staff"], json={"reason": reason})
    assert r.status_code == 200, r.text
    # The applicant hears the result, never the reason, the checks or the address.
    assert await _told(client, who["m"]) == [
        (
            "application.unsuccessful",
            f"Your application for {AREA} was not successful",
            f"/my-applications/{who['application']}",
        )
    ]
    [email] = outbox.of_type("application.unsuccessful")
    seen = await client.get(url, headers=who["m"])
    assert seen.status_code == 200, seen.text
    for told in (seen.text, email.text):
        assert reason not in told and "River Street" not in told
    body = seen.json()
    assert body["listing_slug"] == w["slug"]
    assert body["message"] == _form()["message"] and body["pets_detail"] == "One cat"
    assert [p["annual_income_pence"] for p in body["people"][:2]] == [4200000, 3100000]
    assert body["missing_checks"] == [] and (body["decision"] or {}).get("reason") is None
    assert all(p["checks"] == [] for p in body["people"])
    # Nobody else's applicant reads it.
    other = await _apply(
        client, issuer, migrator_engine, await _world(issuer, idp, migrator_engine)
    )
    assert (await client.get(url, headers=other["m"])).status_code == 404


async def test_a_viewing_from_requested_to_cancelled(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    outbox: FakeEmailSender,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    who = await _person(issuer, migrator_engine)
    r = await client.post(f"/api/v1/viewings/request/{w['slug']}", headers=who["h"], json=_body())
    assert r.status_code == 201, r.text
    viewing = r.json()["id"]
    who["m"] = await _as_member(migrator_engine, who, w["agency"])
    assert await _told(client, w["staff"]) == [
        ("viewing.requested", f"New viewing request for {ADDRESS}", f"/viewings/{viewing}")
    ]
    for h in (w["landlord"], w["elsewhere"], who["m"]):
        assert await _told(client, h) == []

    url = f"/api/v1/viewings/{viewing}"
    r = await client.post(f"{url}/schedule", headers=w["staff"], json={"starts_at": _starts()})
    assert r.status_code == 200, r.text
    scheduled = (
        "viewing.scheduled",
        f"A time has been set for your viewing of {AREA}",
        "/my-viewings",
    )
    assert await _told(client, who["m"]) == [scheduled]
    r = await client.post(f"{url}/cancel", headers=w["staff"], json={"reason": "other"})
    assert r.status_code == 200, r.text
    cancelled = ("viewing.cancelled", f"Your viewing of {AREA} has been cancelled", "/my-viewings")
    assert await _told(client, who["m"]) == [cancelled, scheduled]
    assert len(outbox.of_type("viewing.cancelled")) == 1


async def test_closing_a_listing_tells_viewers_and_cancelling_yourself_tells_nobody(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    people = []
    for _ in range(2):
        who = await _person(issuer, migrator_engine)
        r = await client.post(
            f"/api/v1/viewings/request/{w['slug']}", headers=who["h"], json=_body()
        )
        who["viewing"] = r.json()["id"]
        who["m"] = await _as_member(migrator_engine, who, w["agency"])
        people.append(who)
    first, second = people
    r = await client.post(
        f"/api/v1/viewings/{first['viewing']}/cancel",
        headers=first["m"],
        json={"reason": "applicant_cancelled"},
    )
    assert r.status_code == 200, r.text
    assert await _told(client, first["m"]) == []
    r = await client.post(f"/api/v1/listings/{w['listing']}/close", headers=w["staff"])
    assert r.status_code == 200, r.text
    assert await _told(client, first["m"]) == []
    assert [t for t, _, _ in await _told(client, second["m"])] == ["viewing.cancelled"]


async def test_the_start_of_a_tenancy_reaches_its_tenant_in_either_role(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    outbox: FakeEmailSender,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    applicant = await bearer_for_role(issuer, idp, migrator_engine, "applicant", w["agency"])
    tenancy = await create_tenancy(migrator_engine, w["agency"], w["property"])
    await add_tenancy_tenant(
        migrator_engine, w["agency"], tenancy, user_id=applicant["user"], is_lead=True
    )
    await add_tenancy_tenant(
        migrator_engine,
        w["agency"],
        tenancy,
        invite_full_name="Ben Grant",
        invite_email=f"ben-{tenancy}@example.com",
    )
    await complete_agreement(migrator_engine, w["agency"], tenancy)
    r = await client.post(f"/api/v1/tenancies/{tenancy}/activate", headers=w["staff"])
    assert r.status_code == 200, r.text
    started = ("tenancy.started", f"Your tenancy at {ADDRESS} is active", "/tenancy")
    tenant = await bearer_for_role(
        issuer, idp, migrator_engine, "tenant", w["agency"], applicant["user"]
    )
    for h in (applicant["headers"], tenant["headers"]):
        assert await _told(client, h) == [started]
    [email] = outbox.of_type("tenancy.started")  # the invited one gets the invite instead
    assert email.text.rstrip().endswith("/tenancy")
    assert await _told(client, w["landlord"]) == []


async def test_a_landlord_who_has_not_accepted_yet_is_not_told(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    pending = await create_user(migrator_engine)
    await create_membership(migrator_engine, w["agency"], pending, "landlord", status="pending")
    await create_landlord_link(
        migrator_engine, w["agency"], w["property"], pending, is_primary=False
    )
    await _apply(client, issuer, migrator_engine, w)
    async with migrator_engine.connect() as conn:
        rows = await conn.execute(
            text("SELECT count(*) FROM notifications WHERE recipient_user_id = :u"), {"u": pending}
        )
        assert rows.scalar_one() == 0
