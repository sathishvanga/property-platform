import base64
import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.viewings import repository as viewings_repo
from app.viewings.rules import london_today
from tests.auth_helpers import bearer_for_role, login_as, me
from tests.factories import (
    audit_rows,
    create_agency,
    create_landlord_link,
    create_listing,
    create_membership,
    create_property,
    create_self_managed_workspace,
    create_user,
    create_viewing,
    make_operator,
    random_slug,
    set_user_erased,
    take_down_row,
)
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito, FakeIssuer

pytestmark = pytest.mark.integration
ADDRESS = "1 River Street, London E14 5AB"


def _day(offset: int) -> str:
    return (london_today() + timedelta(days=offset)).isoformat()


def _body(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "full_name": "Amelia Grant",
        "preferred_times": [
            {"date": _day(3), "part": "morning"},
            {"date": _day(4), "part": "evening"},
        ],
        "phone": "+44 7700 900123",
        "message": "Could I see it before work?",
    }
    body.update(overrides)
    return body


def _starts(days: float = 7) -> str:
    return (datetime.now(UTC) + timedelta(days=days)).replace(microsecond=0).isoformat()


async def _published(engine: AsyncEngine, agency: UUID | None = None, **kw: Any) -> dict[str, Any]:
    agency = agency or await create_agency(engine)
    prop = await create_property(engine, agency, address_line1="1 River Street")
    slug = random_slug()
    status = kw.pop("status", "published")
    listing = await create_listing(
        engine, agency, prop, slug=slug, status=status, area_label="Canary Wharf", **kw
    )
    return {"agency": agency, "property": prop, "listing": listing, "slug": slug}


async def _person(issuer: FakeIssuer, engine: AsyncEngine, name: str = "") -> dict[str, Any]:
    """A signed-up user with no membership (bearer token, so no CSRF)."""
    sub = f"sub-{uuid.uuid4()}"
    email = f"amelia-{uuid.uuid4().hex[:8]}@example.com"
    user = await create_user(engine, sub=sub, email=email, full_name=name)
    return {
        "user": user,
        "sub": sub,
        "email": email,
        "h": {"Authorization": f"Bearer {issuer.access_token(sub)}"},
    }


async def _membership(engine: AsyncEngine, agency: UUID, user: UUID, role: str) -> UUID:
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        membership: UUID = (
            await conn.execute(
                text(
                    "SELECT m.id FROM memberships m JOIN roles r ON r.id = m.role_id "
                    "WHERE m.agency_id = :a AND m.user_id = :u AND r.key = :r"
                ),
                {"a": agency, "u": user, "r": role},
            )
        ).scalar_one()
    return membership


async def _as_member(engine: AsyncEngine, who: dict[str, Any], agency: UUID) -> dict[str, str]:
    """The person's headers once they act inside the agency as its applicant."""
    membership = await _membership(engine, agency, who["user"], "applicant")
    return {**who["h"], "X-Membership-Id": str(membership)}


async def _staff(
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    engine: AsyncEngine,
    agency: UUID,
    role: str = "agency_staff",
) -> dict[str, str]:
    caller = await bearer_for_role(issuer, idp, engine, role, agency)
    headers: dict[str, str] = caller["headers"]
    return headers


async def _requested(
    client: AsyncClient, issuer: FakeIssuer, engine: AsyncEngine, world: dict[str, Any]
) -> dict[str, Any]:
    """A person who asked to view the world's listing through the API."""
    who = await _person(issuer, engine)
    r = await client.post(
        f"/api/v1/viewings/request/{world['slug']}", headers=who["h"], json=_body()
    )
    assert r.status_code == 201, r.text
    who["viewing"] = r.json()["id"]
    who["m"] = await _as_member(engine, who, world["agency"])
    return who


async def _account(engine: AsyncEngine, user: UUID) -> tuple[str, str | None]:
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text("SELECT full_name, phone FROM users WHERE id = :u"), {"u": user}
            )
        ).one()
    return row[0], row[1]


async def _viewing_row(engine: AsyncEngine, agency: UUID, viewing: UUID) -> dict[str, Any]:
    async with engine.connect() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        row = (
            await conn.execute(text("SELECT * FROM viewings WHERE id = :v"), {"v": viewing})
        ).one()
    return dict(row._mapping)


# ---- Requesting -----------------------------------------------------------------------------


async def test_a_user_without_membership_requests_a_viewing(
    client: AsyncClient, issuer: FakeIssuer, migrator_engine: AsyncEngine
) -> None:
    world = await _published(migrator_engine)
    who = await _person(issuer, migrator_engine)
    r = await client.post(
        f"/api/v1/viewings/request/{world['slug']}", headers=who["h"], json=_body()
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == "requested"
    assert body["address"] == "Canary Wharf"  # the area label until a time is booked
    assert body["requester"] == {
        "name": "Amelia Grant",
        "email": who["email"],
        "phone": "+44 7700 900123",
    }
    assert body["preferred_times"] == [
        {"date": _day(3), "part": "morning"},
        {"date": _day(4), "part": "evening"},
    ]
    assert body["message"] == "Could I see it before work?" and body["staff_note"] is None
    flags = [body[k] for k in ("can_schedule", "can_confirm", "can_cancel", "can_record_outcome")]
    assert flags == [False, False, True, False]
    assert await _account(migrator_engine, who["user"]) == ("Amelia Grant", "+44 7700 900123")
    assert await _membership(migrator_engine, world["agency"], who["user"], "applicant")
    row = (await audit_rows(migrator_engine, world["agency"], "viewing.request"))[-1]
    assert (row["outcome"], row["target_type"], row["target_id"]) == (
        "allowed",
        "viewing",
        body["id"],
    )
    assert row["metadata"] == {"listing_id": str(world["listing"])}


async def test_a_cookie_session_needs_csrf_and_no_session_is_refused(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    world = await _published(migrator_engine)
    url = f"/api/v1/viewings/request/{world['slug']}"
    assert (await client.post(url, json=_body())).status_code == 401
    sub, email = f"sub-{uuid.uuid4()}", f"c-{uuid.uuid4().hex[:8]}@example.com"
    assert (await login_as(client, cognito, sub=sub, email=email)).status_code == 302
    refused = await client.post(url, json=_body())
    assert refused.status_code == 403 and refused.json()["type"] == "csrf-failed"
    csrf = (await me(client))["csrf_token"]
    assert (await client.post(url, json=_body(), headers={"X-CSRF-Token": csrf})).status_code == 201


@pytest.mark.parametrize(
    ("case", "status", "detail"),
    [
        ("unknown_slug", 404, "listing not found"),
        ("bad_slug", 404, "listing not found"),
        ("draft_listing", 404, "listing not found"),
        ("closed_listing", 404, "listing not found"),
        ("taken_down", 404, "listing not found"),
        ("not_accepting", 409, "This listing is not accepting viewing requests"),
        ("second_request", 409, "You already have a viewing request for this listing"),
    ],
)
async def test_request_refusals(
    client: AsyncClient,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
    case: str,
    status: int,
    detail: str,
) -> None:
    listing_status = {"draft_listing": "draft", "closed_listing": "closed"}.get(case, "published")
    world = await _published(
        migrator_engine, status=listing_status, accepting_applications=case != "not_accepting"
    )
    who = await _person(issuer, migrator_engine)
    slug = {"unknown_slug": random_slug(), "bad_slug": "not-a-slug"}.get(case, world["slug"])
    if case == "taken_down":
        operator = await create_user(migrator_engine)
        await make_operator(migrator_engine, operator)
        await take_down_row(migrator_engine, world["agency"], world["listing"], operator)
    if case == "second_request":
        first = await client.post(
            f"/api/v1/viewings/request/{slug}", headers=who["h"], json=_body()
        )
        assert first.status_code == 201
    r = await client.post(f"/api/v1/viewings/request/{slug}", headers=who["h"], json=_body())
    assert (r.status_code, r.json()["detail"]) == (status, detail)


@pytest.mark.parametrize(
    ("change", "field", "message"),
    [
        (
            {"preferred_times": []},
            "preferred_times",
            "Choose between one and three preferred times",
        ),
        (
            {"preferred_times": [{"date": _day(i), "part": "morning"} for i in range(1, 5)]},
            "preferred_times",
            "Choose between one and three preferred times",
        ),
        (
            {"preferred_times": [{"date": _day(-1), "part": "morning"}]},
            "preferred_times",
            "Preferred dates must be from today and within the next 60 days",
        ),
        (
            {"preferred_times": [{"date": _day(61), "part": "morning"}]},
            "preferred_times",
            "Preferred dates must be from today and within the next 60 days",
        ),
        (
            {"preferred_times": [{"date": _day(2), "part": "evening"}] * 2},
            "preferred_times",
            "Each preferred time must be different",
        ),
        (
            {"phone": "07700-900123"},
            "phone",
            "Enter a phone number using digits, spaces and an optional + at the start",
        ),
        (
            {"phone": "12345"},
            "phone",
            "Enter a phone number using digits, spaces and an optional + at the start",
        ),
    ],
)
async def test_request_field_rules(
    client: AsyncClient,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
    change: dict[str, Any],
    field: str,
    message: str,
) -> None:
    world = await _published(migrator_engine)
    who = await _person(issuer, migrator_engine)
    r = await client.post(
        f"/api/v1/viewings/request/{world['slug']}", headers=who["h"], json=_body(**change)
    )
    assert r.status_code == 422, r.text
    assert r.json()["errors"] == [{"loc": ["body", field], "msg": message}]


async def test_blank_phone_and_message_are_optional(
    client: AsyncClient, issuer: FakeIssuer, migrator_engine: AsyncEngine
) -> None:
    world = await _published(migrator_engine)
    who = await _person(issuer, migrator_engine)
    r = await client.post(
        f"/api/v1/viewings/request/{world['slug']}",
        headers=who["h"],
        json=_body(
            phone="  ", message="", preferred_times=[{"date": _day(0), "part": "afternoon"}]
        ),
    )
    assert r.status_code == 201, r.text
    assert r.json()["message"] is None and r.json()["requester"]["phone"] is None
    assert await _account(migrator_engine, who["user"]) == ("Amelia Grant", None)


async def test_a_person_may_ask_again_after_cancelling_and_may_apply_without_a_viewing(
    client: AsyncClient, issuer: FakeIssuer, migrator_engine: AsyncEngine
) -> None:
    world = await _published(migrator_engine)
    who = await _requested(client, issuer, migrator_engine, world)
    r = await client.post(
        f"/api/v1/viewings/{who['viewing']}/cancel",
        headers=who["m"],
        json={"reason": "applicant_cancelled"},
    )
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    again = await client.post(
        f"/api/v1/viewings/request/{world['slug']}", headers=who["h"], json=_body()
    )
    assert again.status_code == 201, again.text
    applied = await client.post(
        f"/api/v1/apply/{world['slug']}",
        headers=who["h"],
        json={
            "move_in_date": _day(30),
            "lead": {"full_name": "Amelia Grant", "employment_status": "employed"},
        },
    )
    assert applied.status_code == 201, applied.text


async def test_a_person_removed_by_staff_is_refused_and_the_refusal_is_audited(
    client: AsyncClient, issuer: FakeIssuer, migrator_engine: AsyncEngine
) -> None:
    world = await _published(migrator_engine)
    who = await _person(issuer, migrator_engine)
    await create_membership(migrator_engine, world["agency"], who["user"], "applicant", "removed")
    r = await client.post(
        f"/api/v1/viewings/request/{world['slug']}", headers=who["h"], json=_body()
    )
    assert (r.status_code, r.json()["detail"]) == (
        403,
        "You cannot request a viewing with this agency",
    )
    denied = (await audit_rows(migrator_engine, world["agency"], "viewing.request"))[-1]
    assert (denied["outcome"], denied["target_type"], denied["target_id"]) == (
        "denied",
        "listing",
        str(world["listing"]),
    )
    assert denied["metadata"] == {"reason": "membership_removed"}
    assert await _account(migrator_engine, who["user"]) == ("", None)  # nothing was saved


async def test_requests_are_limited_per_user_and_refusals_do_not_count(
    app: FastAPI, client: AsyncClient, issuer: FakeIssuer, migrator_engine: AsyncEngine
) -> None:
    app.state.settings.viewing_request_rate_per_hour = 2
    who = await _person(issuer, migrator_engine)
    closed = await _published(migrator_engine, accepting_applications=False)
    refused = await client.post(
        f"/api/v1/viewings/request/{closed['slug']}", headers=who["h"], json=_body()
    )
    assert refused.status_code == 409
    codes = []
    for _ in range(3):
        world = await _published(migrator_engine)
        r = await client.post(
            f"/api/v1/viewings/request/{world['slug']}", headers=who["h"], json=_body()
        )
        codes.append(r.status_code)
    assert codes == [201, 201, 429]
    assert r.headers["Retry-After"] == "3600"


async def test_requests_share_the_per_ip_limit(
    app: FastAPI, client: AsyncClient, issuer: FakeIssuer, migrator_engine: AsyncEngine
) -> None:
    app.state.settings.rate_limit_auth_per_minute = 1
    app.state.settings.trusted_proxy_hops = 1
    who = await _person(issuer, migrator_engine)
    h = {**who["h"], "X-Forwarded-For": f"10.{uuid.uuid4().int % 250}.{uuid.uuid4().int % 250}.9"}
    codes = []
    for _ in range(2):
        world = await _published(migrator_engine)
        r = await client.post(f"/api/v1/viewings/request/{world['slug']}", headers=h, json=_body())
        codes.append(r.status_code)
    assert codes == [201, 429]


# ---- Booking, confirming, cancelling, outcomes ----------------------------------------------


async def test_book_confirm_and_move(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    world = await _published(migrator_engine)
    who = await _requested(client, issuer, migrator_engine, world)
    staff = await _staff(issuer, idp, migrator_engine, world["agency"])
    url = f"/api/v1/viewings/{who['viewing']}"
    starts = _starts(7)
    r = await client.post(
        f"{url}/schedule",
        headers=staff,
        json={"starts_at": starts, "arrival_instructions": "Ring flat 2"},
    )
    assert r.status_code == 200, r.text
    booked = r.json()
    assert booked["status"] == "scheduled" and booked["duration_minutes"] == 30
    assert datetime.fromisoformat(booked["starts_at"]) == datetime.fromisoformat(starts)
    assert (booked["can_schedule"], booked["can_record_outcome"]) == (True, False)

    mine = (await client.get(url, headers=who["m"])).json()
    assert mine["address"] == ADDRESS  # the full address while booked (spec D8)
    assert mine["arrival_instructions"] == "Ring flat 2" and mine["can_confirm"] is True
    confirmed = await client.post(f"{url}/confirm", headers=who["m"])
    assert confirmed.status_code == 200 and confirmed.json()["applicant_confirmed_at"]
    assert confirmed.json()["can_confirm"] is False

    moved = await client.post(
        f"{url}/schedule", headers=staff, json={"starts_at": _starts(9), "duration_minutes": 45}
    )
    assert moved.status_code == 200
    assert moved.json()["applicant_confirmed_at"] is None  # a move clears the confirmation
    assert moved.json()["duration_minutes"] == 45 and moved.json()["arrival_instructions"] is None
    actions = [
        (a["action"], a["metadata"])
        for a in await audit_rows(migrator_engine, world["agency"])
        if a["target_id"] == who["viewing"]
    ]
    assert actions == [
        ("viewing.request", {"listing_id": str(world["listing"])}),
        ("viewing.schedule", {}),
        ("viewing.confirm", {}),
        ("viewing.reschedule", {}),
    ]


@pytest.mark.parametrize(
    ("starts_at", "message"),
    [
        ("past", "The viewing time must be in the future"),
        ("far", "The viewing must be within the next 90 days"),
    ],
)
async def test_booking_time_rules(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    starts_at: str,
    message: str,
) -> None:
    world = await _published(migrator_engine)
    who = await _requested(client, issuer, migrator_engine, world)
    staff = await _staff(issuer, idp, migrator_engine, world["agency"])
    when = _starts(-0.01) if starts_at == "past" else _starts(90.1)
    r = await client.post(
        f"/api/v1/viewings/{who['viewing']}/schedule", headers=staff, json={"starts_at": when}
    )
    assert r.status_code == 422
    assert r.json()["errors"] == [{"loc": ["body", "starts_at"], "msg": message}]


async def test_booking_needs_an_offset_a_known_length_and_an_open_viewing(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    world = await _published(migrator_engine)
    staff = await _staff(issuer, idp, migrator_engine, world["agency"])
    viewing = await create_viewing(
        migrator_engine, world["agency"], world["listing"], await create_user(migrator_engine)
    )
    url = f"/api/v1/viewings/{viewing}/schedule"
    naive = (datetime.now(UTC) + timedelta(days=3)).replace(tzinfo=None).isoformat()
    assert (await client.post(url, headers=staff, json={"starts_at": naive})).status_code == 422
    r = await client.post(url, headers=staff, json={"starts_at": _starts(), "duration_minutes": 20})
    assert r.status_code == 422
    for status in ("cancelled", "attended"):
        ended = await create_viewing(
            migrator_engine,
            world["agency"],
            world["listing"],
            await create_user(migrator_engine),
            status=status,
        )
        r = await client.post(
            f"/api/v1/viewings/{ended}/schedule", headers=staff, json={"starts_at": _starts()}
        )
        assert (r.status_code, r.json()["detail"]) == (409, "This viewing can no longer be booked")


async def test_confirm_rules(
    client: AsyncClient, issuer: FakeIssuer, migrator_engine: AsyncEngine
) -> None:
    world = await _published(migrator_engine)
    who = await _requested(client, issuer, migrator_engine, world)
    r = await client.post(f"/api/v1/viewings/{who['viewing']}/confirm", headers=who["m"])
    assert (r.status_code, r.json()["detail"]) == (409, "Only a booked viewing can be confirmed")
    other = await _requested(client, issuer, migrator_engine, world)
    r = await client.post(f"/api/v1/viewings/{who['viewing']}/confirm", headers=other["m"])
    assert r.status_code == 404  # another applicant's viewing is not found


async def test_cancel_reasons_and_notes(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    world = await _published(migrator_engine)
    staff = await _staff(issuer, idp, migrator_engine, world["agency"])
    who = await _requested(client, issuer, migrator_engine, world)
    url = f"/api/v1/viewings/{who['viewing']}/cancel"
    not_available = [
        {"loc": ["body", "reason"], "msg": "That cancellation reason is not available"}
    ]
    for headers, reason in [
        (who["m"], "no_suitable_time"),
        (who["m"], "listing_closed"),
        (staff, "applicant_cancelled"),
        (staff, "listing_closed"),
    ]:
        r = await client.post(url, headers=headers, json={"reason": reason})
        assert (r.status_code, r.json()["errors"]) == (422, not_available), reason
    r = await client.post(
        url, headers=staff, json={"reason": "no_longer_available", "note": "Let to someone else"}
    )
    assert r.status_code == 200
    assert (r.json()["status"], r.json()["cancel_reason"]) == ("cancelled", "no_longer_available")
    assert r.json()["staff_note"] == "Let to someone else" and r.json()["can_cancel"] is False
    mine = (await client.get(f"/api/v1/viewings/{who['viewing']}", headers=who["m"])).json()
    assert mine["staff_note"] is None and mine["cancel_reason"] == "no_longer_available"
    again = await client.post(url, headers=staff, json={"reason": "other"})
    assert (again.status_code, again.json()["detail"]) == (
        409,
        "This viewing is already finished or cancelled",
    )

    # The requester's own cancellation keeps no note.
    second = await _requested(client, issuer, migrator_engine, world)
    r = await client.post(
        f"/api/v1/viewings/{second['viewing']}/cancel",
        headers=second["m"],
        json={"reason": "applicant_cancelled", "note": "Found a flat"},
    )
    assert r.status_code == 200 and r.json()["cancel_reason"] == "applicant_cancelled"
    row = await _viewing_row(migrator_engine, world["agency"], second["viewing"])
    assert row["staff_note"] is None and row["cancelled_by"] == second["user"]
    cancels = await audit_rows(migrator_engine, world["agency"], "viewing.cancel")
    assert [c["metadata"] for c in cancels[-2:]] == [
        {"reason": "no_longer_available"},
        {"reason": "applicant_cancelled"},
    ]


async def test_outcome_rules_and_correction(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    world = await _published(migrator_engine)
    staff = await _staff(issuer, idp, migrator_engine, world["agency"])

    async def make(status: str, **kw: Any) -> UUID:
        user = await create_user(migrator_engine)
        return await create_viewing(
            migrator_engine, world["agency"], world["listing"], user, status=status, **kw
        )

    def outcome(viewing: UUID, value: str, note: str | None = None) -> Any:
        return client.post(
            f"/api/v1/viewings/{viewing}/outcome",
            headers=staff,
            json={"outcome": value, "note": note},
        )

    for status in ("requested", "cancelled"):
        r = await outcome(await make(status), "attended")
        assert (r.status_code, r.json()["detail"]) == (
            409,
            "Only a booked viewing can have an outcome recorded",
        )
    future = await make("scheduled")
    r = await outcome(future, "attended")
    assert (r.status_code, r.json()["detail"]) == (
        409,
        "You can record the outcome once the viewing time has passed",
    )
    past = await make("scheduled", starts_at=datetime.now(UTC) - timedelta(hours=1))
    detail = (await client.get(f"/api/v1/viewings/{past}", headers=staff)).json()
    assert detail["can_record_outcome"] is True
    r = await outcome(past, "attended", "Liked the garden")
    assert r.status_code == 200
    assert (r.json()["status"], r.json()["staff_note"]) == ("attended", "Liked the garden")
    assert r.json()["outcome_at"] and r.json()["can_record_outcome"] is True
    corrected = await outcome(past, "no_show")
    assert (corrected.json()["status"], corrected.json()["staff_note"]) == (
        "no_show",
        "Liked the garden",  # no new note keeps the old one
    )
    rows = await audit_rows(migrator_engine, world["agency"], "viewing.outcome")
    assert [r["metadata"] for r in rows[-2:]] == [{"outcome": "attended"}, {"outcome": "no_show"}]


async def test_conditional_updates_let_exactly_one_of_two_concurrent_actions_win(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    world = await _published(migrator_engine)
    staff = await create_user(migrator_engine)
    requested = await create_viewing(
        migrator_engine, world["agency"], world["listing"], await create_user(migrator_engine)
    )
    past = await create_viewing(
        migrator_engine,
        world["agency"],
        world["listing"],
        await create_user(migrator_engine),
        status="scheduled",
        starts_at=datetime.now(UTC) - timedelta(hours=2),
    )
    starts = datetime.now(UTC) + timedelta(days=5)

    async def session() -> AsyncSession:
        db = AsyncSession(app_engine)
        await db.begin()
        await db.execute(
            text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(world["agency"])}
        )
        return db

    for viewing, first, second in [
        (requested, "book", "book"),
        (past, "outcome", "cancel"),
    ]:
        s1, s2 = await session(), await session()
        try:
            seen1 = await viewings_repo.get_viewing(s1, viewing)
            seen2 = await viewings_repo.get_viewing(s2, viewing)
            assert seen1 is not None and seen2 is not None
            results = []
            for db, seen, action in [(s1, seen1, first), (s2, seen2, second)]:
                if action == "book":
                    ok = await viewings_repo.book(
                        db,
                        seen,
                        starts_at=starts,
                        duration_minutes=30,
                        arrival_instructions=None,
                        by=staff,
                    )
                elif action == "outcome":
                    ok = await viewings_repo.record_outcome(
                        db, seen, outcome="attended", by=staff, note=None
                    )
                else:
                    ok = await viewings_repo.cancel(db, seen, reason="other", by=staff, note=None)
                results.append(ok)
                await db.commit()
            assert results == [True, False], (first, second)
        finally:
            await s1.close()
            await s2.close()


# ---- Lists, summary and who sees what ---------------------------------------------------------


async def test_list_order_filters_paging_and_summary(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    world = await _published(migrator_engine)
    staff = await _staff(issuer, idp, migrator_engine, world["agency"])
    now = datetime.now(UTC)

    async def make(status: str, **kw: Any) -> str:
        user = await create_user(migrator_engine, full_name=f"Person {status}")
        return str(
            await create_viewing(
                migrator_engine, world["agency"], world["listing"], user, status=status, **kw
            )
        )

    old_request = await make("requested")
    new_request = await make("requested")
    later = await make("scheduled", starts_at=now + timedelta(days=6))
    sooner = await make("scheduled", starts_at=now + timedelta(days=2))
    overdue = await make("scheduled", starts_at=now - timedelta(hours=3))
    attended = await make("attended")
    cancelled = await make("cancelled")  # created last, so the newest of the ended ones
    expected = [old_request, new_request, overdue, sooner, later, cancelled, attended]

    base = f"/api/v1/viewings?listing_id={world['listing']}"
    first = (await client.get(f"{base}&limit=3", headers=staff)).json()
    seen = [i["id"] for i in first["items"]]
    cursor = first["next_cursor"]
    while cursor:
        page = (await client.get(f"{base}&limit=3&cursor={cursor}", headers=staff)).json()
        seen += [i["id"] for i in page["items"]]
        cursor = page["next_cursor"]
    assert seen == expected
    items = {i["id"]: i for i in first["items"]}
    assert items[old_request]["address"] == ADDRESS
    assert items[old_request]["requester_name"] == "Person requested"

    def ids(query: str) -> Any:
        return client.get(f"{base}&{query}", headers=staff)

    assert [i["id"] for i in (await ids("status=requested")).json()["items"]] == expected[:2]
    assert [i["id"] for i in (await ids("status=cancelled")).json()["items"]] == [cancelled]
    needed = (await ids("outcome_needed=true")).json()["items"]
    assert [(i["id"], i["outcome_needed"]) for i in needed] == [(overdue, True)]
    assert (await client.get("/api/v1/viewings?cursor=nonsense", headers=staff)).status_code == 400
    crafted = [
        [2**40, "2027-01-01T00:00:00+00:00", str(uuid.uuid4())],  # outside int4
        [-1, "2027-01-01T00:00:00+00:00", str(uuid.uuid4())],  # no such group
        [0, "2027-01-01T00:00:00", str(uuid.uuid4())],  # no time zone
        [0, 20270101, str(uuid.uuid4())],
        [0, "0001-01-01T00:00:00+14:00", str(uuid.uuid4())],  # before year 1 in UTC
        [0, "9999-12-31T23:59:59-14:00", str(uuid.uuid4())],  # after year 9999 in UTC
        [0, "2027-01-01T00:00:00+00:00", 123],
        {"a": 1, "b": 2, "c": 3},
        7,
    ]
    for raw in crafted:
        token = base64.urlsafe_b64encode(json.dumps(raw).encode()).decode()
        r = await client.get(f"/api/v1/viewings?cursor={token}", headers=staff)
        assert (r.status_code, r.json()["detail"]) == (400, "invalid cursor"), raw

    summary = await client.get("/api/v1/viewings/summary", headers=staff)
    assert summary.json() == {"awaiting_time": 2, "outcome_needed": 1}


async def test_who_sees_what_and_who_may_act(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    world = await _published(migrator_engine)
    agency = world["agency"]
    who = await _requested(client, issuer, migrator_engine, world)
    staff = await _staff(issuer, idp, migrator_engine, agency)
    url = f"/api/v1/viewings/{who['viewing']}"
    await client.post(
        f"{url}/cancel", headers=staff, json={"reason": "other", "note": "Internal only"}
    )

    landlord = await create_user(migrator_engine, full_name="Lorna Landlord")
    await create_membership(migrator_engine, agency, landlord, "landlord")
    await create_landlord_link(migrator_engine, agency, world["property"], landlord)
    lh = (await bearer_for_role(issuer, idp, migrator_engine, "landlord", agency, landlord))[
        "headers"
    ]
    seen = (await client.get(url, headers=lh)).json()
    assert seen["requester"] == {"name": "Amelia Grant", "email": None, "phone": None}
    assert seen["address"] == ADDRESS and seen["staff_note"] == "Internal only"
    assert [
        i["id"] for i in (await client.get("/api/v1/viewings", headers=lh)).json()["items"]
    ] == [who["viewing"]]
    for path, body in [("/schedule", {"starts_at": _starts()}), ("/cancel", {"reason": "other"})]:
        r = await client.post(f"{url}{path}", headers=lh, json=body)
        assert (r.status_code, r.json()["type"]) == (403, "forbidden"), path
    assert (await client.get("/api/v1/viewings/summary", headers=lh)).status_code == 403

    other_world = await _published(migrator_engine, agency)
    other_landlord = await bearer_for_role(issuer, idp, migrator_engine, "landlord", agency)
    await create_landlord_link(
        migrator_engine, agency, other_world["property"], other_landlord["user"]
    )
    assert (await client.get(url, headers=other_landlord["headers"])).status_code == 404

    mine = (await client.get(url, headers=who["m"])).json()
    assert mine["staff_note"] is None and mine["address"] == "Canary Wharf"
    assert mine["requester"]["email"] == who["email"]

    tenant = await bearer_for_role(issuer, idp, migrator_engine, "tenant", agency)
    r = await client.get(url, headers=tenant["headers"])
    assert (r.status_code, r.json()["type"]) == (403, "forbidden")


async def test_the_owner_of_a_workspace_coordinates_its_viewings(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    workspace, _ = await create_self_managed_workspace(
        migrator_engine, await create_user(migrator_engine)
    )
    world = await _published(migrator_engine, workspace)
    who = await _requested(client, issuer, migrator_engine, world)
    owner = await _staff(issuer, idp, migrator_engine, workspace, "owner_landlord")
    r = await client.post(
        f"/api/v1/viewings/{who['viewing']}/schedule", headers=owner, json={"starts_at": _starts()}
    )
    assert r.status_code == 200 and r.json()["requester"]["email"] == who["email"]
    assert (await client.get("/api/v1/viewings/summary", headers=owner)).json() == {
        "awaiting_time": 0,
        "outcome_needed": 0,
    }


async def test_an_erased_requester_shows_as_erased(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    world = await _published(migrator_engine)
    user = await create_user(migrator_engine, full_name="Gone Person")
    viewing = await create_viewing(
        migrator_engine, world["agency"], world["listing"], user, status="attended"
    )
    await set_user_erased(migrator_engine, user)
    staff = await _staff(issuer, idp, migrator_engine, world["agency"])
    body = (await client.get(f"/api/v1/viewings/{viewing}", headers=staff)).json()
    assert body["requester"] == {"name": "Erased person", "email": None, "phone": None}
    listed = await client.get(f"/api/v1/viewings?listing_id={world['listing']}", headers=staff)
    assert listed.json()["items"][0]["requester_name"] == "Erased person"


async def test_audit_metadata_never_holds_personal_text_or_times(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    world = await _published(migrator_engine)
    who = await _requested(client, issuer, migrator_engine, world)
    staff = await _staff(issuer, idp, migrator_engine, world["agency"])
    url = f"/api/v1/viewings/{who['viewing']}"
    starts = _starts(4)
    await client.post(
        f"{url}/schedule", headers=staff, json={"starts_at": starts, "arrival_instructions": "Gate"}
    )
    await client.post(f"{url}/confirm", headers=who["m"])
    await client.post(f"{url}/cancel", headers=staff, json={"reason": "other", "note": "Secret"})
    rows = [
        a
        for a in await audit_rows(migrator_engine, world["agency"])
        if a["action"].startswith("viewing.")
    ]
    assert len(rows) == 4
    text_seen = str([r["metadata"] for r in rows])
    for personal in ("Amelia", "7700", "before work", "Gate", "Secret", starts[:10], who["email"]):
        assert personal not in text_seen
