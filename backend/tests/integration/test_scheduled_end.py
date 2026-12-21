"""Ending a tenancy with a last day after today (rent spec 4.1, properties spec 5.3): it stays
active until that day has passed, rent runs up to it, and the daily job then ends it."""

from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient, Response
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.rent.daily import run_rent
from app.rent.schedule import due_dates
from app.tenancies.scheduled import run_scheduled_ends
from app.viewings.rules import london_today
from tests.factories import (
    add_tenancy_tenant,
    audit_rows,
    complete_agreement,
    create_property,
    create_tenancy,
)
from tests.fakes import FakeIdentityProvider
from tests.integration.test_conversations_api import _exec, _world
from tests.integration.test_messages_erasure_retention import _one
from tests.integration.test_rent_api import _entries, _rent, set_up
from tests.integration.test_tenancies_api import _membership_status
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
NOW = datetime.now(UTC)
TODAY = london_today(NOW)
HORIZON = TODAY + timedelta(days=35)
# Weekly rent from today: due dates today, +7, +14, +21, +28, +35.
DATES = due_dates(TODAY, "weekly", after=None, through=HORIZON)


@pytest.fixture
async def w(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> dict[str, Any]:
    world = await _world(issuer, idp, migrator_engine)
    await _exec(
        migrator_engine,
        world["agency"],
        # The factory starts it on the machine's date, which can be a day ahead of the UK's.
        "UPDATE tenancies SET rent_frequency = 'weekly', start_date = :d WHERE id = :t",
        d=TODAY,
        t=world["tenancy"],
    )
    await set_up(client, world["tenancy"], world["staff"])
    return world


async def _end(client: AsyncClient, w: dict[str, Any], day: date) -> Response:
    return await client.post(
        f"/api/v1/tenancies/{w['tenancy']}/end",
        headers=w["staff"],
        json={"ended_on": day.isoformat(), "end_reason": "notice_given"},
    )


async def _cancel(client: AsyncClient, w: dict[str, Any]) -> Response:
    return await client.delete(f"/api/v1/tenancies/{w['tenancy']}/end", headers=w["staff"])


async def _live(client: AsyncClient, w: dict[str, Any]) -> list[date]:
    items = await _entries(client, w["tenancy"], w["staff"])
    return sorted(
        date.fromisoformat(i["effective_on"])
        for i in items
        if i["kind"] == "charge" and not i["reversed"]
    )


async def _set_last_day(engine: AsyncEngine, w: dict[str, Any], day: date) -> None:
    """A scheduled end as it looks once time has moved on."""
    await _exec(
        engine,
        w["agency"],
        "UPDATE tenancies SET start_date = :s, ended_on = :e, end_reason = 'other' WHERE id = :t",
        s=min(day, TODAY) - timedelta(days=30),
        e=day,
        t=w["tenancy"],
    )


async def _status(engine: AsyncEngine, w: dict[str, Any]) -> str:
    rows = await _one(
        engine, w["agency"], "SELECT status FROM tenancies WHERE id = :t", t=w["tenancy"]
    )
    return str(rows[0][0])


async def test_a_future_last_day_keeps_the_tenancy_active_and_charges_up_to_it(
    client: AsyncClient,
    w: dict[str, Any],
    migrator_engine: AsyncEngine,
    app_engine: AsyncEngine,
) -> None:
    assert await _live(client, w) == DATES
    last = DATES[2]  # a due date: it is still charged
    r = await _end(client, w, last)
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["ended_on"], r.json()["end_reason"]) == (
        "active",
        last.isoformat(),
        "notice_given",
    )
    assert await _live(client, w) == DATES[:3]
    agency = w["agency"]
    assert await _membership_status(migrator_engine, agency, w["tenant"], "tenant") == "active"
    for headers in (w["tenant_h"], w["landlord_h"]):
        seen = await client.get(f"/api/v1/tenancies/{w['tenancy']}", headers=headers)
        assert seen.status_code == 200, seen.text
    # The daily job, weeks later but before the last day has passed, creates nothing after it.
    await run_rent(app_engine, years=6, now=NOW + timedelta(days=14))
    assert await _live(client, w) == DATES[:3]
    [row] = await audit_rows(migrator_engine, agency, "tenancy.schedule_end")
    assert row["metadata"] == {"end_reason": "notice_given", "ended_on": last.isoformat()}
    assert await audit_rows(migrator_engine, agency, "tenancy.end") == []
    out = await _rent(client, w["tenancy"], w["staff"])
    assert out["tenancy_status"] == "active" and out["next_due_on"] == TODAY.isoformat()


async def test_the_job_creates_charges_up_to_a_last_day_beyond_the_horizon(
    client: AsyncClient, w: dict[str, Any], app_engine: AsyncEngine
) -> None:
    last = TODAY + timedelta(days=45)
    assert (await _end(client, w, last)).status_code == 200
    await run_rent(app_engine, years=6, now=NOW + timedelta(days=30))
    expected = due_dates(TODAY, "weekly", after=None, through=last)
    assert await _live(client, w) == expected
    await run_rent(app_engine, years=6, now=NOW + timedelta(days=44))
    assert await _live(client, w) == expected


async def test_cancelling_the_scheduled_end_restores_the_charges(
    client: AsyncClient, w: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    # One future charge reversed by hand beforehand: it must stay reversed.
    items = await _entries(client, w["tenancy"], w["staff"])
    waived = next(i for i in items if i["effective_on"] == DATES[4].isoformat())
    r = await client.post(
        f"/api/v1/rent/entries/{waived['id']}/reverse",
        headers=w["staff"],
        json={"reason": "Free week"},
    )
    assert r.status_code == 200, r.text
    kept = [d for d in DATES if d != DATES[4]]
    assert (await _end(client, w, DATES[1])).status_code == 200
    assert await _live(client, w) == DATES[:2]
    r = await _cancel(client, w)
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["ended_on"], r.json()["end_reason"]) == (
        "active",
        None,
        None,
    )
    assert await _live(client, w) == kept
    assert len(await audit_rows(migrator_engine, w["agency"], "tenancy.cancel_end")) == 1
    [row] = await audit_rows(migrator_engine, w["agency"], "rent.end_restore")
    assert row["metadata"] == {"charges_restored": 3}
    again = await _cancel(client, w)
    assert (again.status_code, again.json()["detail"]) == (409, "This tenancy has no scheduled end")
    # Scheduling and cancelling a second time comes out the same.
    assert (await _end(client, w, DATES[1])).status_code == 200
    assert (await _cancel(client, w)).status_code == 200
    assert await _live(client, w) == kept


async def test_moving_the_last_day_reverses_and_restores_charges(
    client: AsyncClient, w: dict[str, Any]
) -> None:
    assert (await _end(client, w, DATES[2])).status_code == 200
    assert (await _end(client, w, DATES[0] + timedelta(days=1))).status_code == 200
    assert await _live(client, w) == DATES[:1]
    r = await _end(client, w, DATES[3] + timedelta(days=2))
    assert r.status_code == 200, r.text
    assert await _live(client, w) == DATES[:4]


async def test_a_setup_change_in_the_window_is_not_undone_by_cancelling(
    client: AsyncClient, w: dict[str, Any]
) -> None:
    assert (await _end(client, w, DATES[1] + timedelta(days=3))).status_code == 200
    first = TODAY + timedelta(days=2)
    out = await set_up(client, w["tenancy"], w["staff"], first_due_on=first.isoformat())
    assert out["first_due_on"] == first.isoformat()
    moved = due_dates(first, "weekly", after=None, through=HORIZON)
    assert await _live(client, w) == moved[:2]
    assert (await _cancel(client, w)).status_code == 200
    assert await _live(client, w) == moved  # none of the old dates come back


async def test_today_or_a_past_day_ends_a_scheduled_tenancy_at_once(
    client: AsyncClient, w: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    assert (await _end(client, w, DATES[2])).status_code == 200
    r = await _end(client, w, TODAY)
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["ended_on"]) == ("ended", TODAY.isoformat())
    assert await _live(client, w) == DATES[:1]
    agency = w["agency"]
    assert await _membership_status(migrator_engine, agency, w["tenant"], "tenant") == "removed"
    assert (await _cancel(client, w)).status_code == 409


async def test_the_daily_job_ends_the_tenancy_after_the_last_day_once(
    client: AsyncClient,
    w: dict[str, Any],
    migrator_engine: AsyncEngine,
    app_engine: AsyncEngine,
) -> None:
    agency = w["agency"]
    await _set_last_day(migrator_engine, w, TODAY)
    await run_scheduled_ends(app_engine, now=NOW)  # the last day itself is still theirs
    assert await _status(migrator_engine, w) == "active"
    await _set_last_day(migrator_engine, w, TODAY - timedelta(days=1))
    assert await run_scheduled_ends(app_engine, now=NOW) >= 1
    assert await _status(migrator_engine, w) == "ended"
    assert await _live(client, w) == []  # anything charged after the last day is reversed
    assert await _membership_status(migrator_engine, agency, w["tenant"], "tenant") == "removed"
    await run_scheduled_ends(app_engine, now=NOW)
    [row] = await audit_rows(migrator_engine, agency, "tenancy.end")
    assert row["metadata"] == {
        "end_reason": "other",
        "removed_tenant_memberships": [str(w["tenant"])],
    }
    assert row["actor_user_id"] is None


async def test_the_job_keeps_the_membership_of_a_tenant_with_another_tenancy(
    w: dict[str, Any], migrator_engine: AsyncEngine, app_engine: AsyncEngine
) -> None:
    agency = w["agency"]
    await add_tenancy_tenant(migrator_engine, agency, w["other_tenancy"], user_id=w["tenant"])
    await _set_last_day(migrator_engine, w, TODAY - timedelta(days=1))
    await run_scheduled_ends(app_engine, now=NOW)
    assert await _status(migrator_engine, w) == "ended"
    assert await _membership_status(migrator_engine, agency, w["tenant"], "tenant") == "active"


async def _next(engine: AsyncEngine, w: dict[str, Any], start: date) -> UUID:
    """A draft on the same property, signed and ready to activate."""
    draft = await create_tenancy(engine, w["agency"], w["property"], start_date=start)
    await add_tenancy_tenant(engine, w["agency"], draft, user_id=w["other_tenant"], is_lead=True)
    await complete_agreement(engine, w["agency"], draft)
    return draft


async def test_a_new_tenancy_may_start_the_day_after_the_last_day(
    client: AsyncClient, w: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    last = TODAY + timedelta(days=60)
    assert (await _end(client, w, last)).status_code == 200
    early = await _next(migrator_engine, w, last)
    r = await client.post(f"/api/v1/tenancies/{early}/activate", headers=w["staff"])
    assert r.status_code == 409 and "overlaps" in r.json()["detail"], r.text
    after = await _next(migrator_engine, w, last + timedelta(days=1))
    r = await client.post(f"/api/v1/tenancies/{after}/activate", headers=w["staff"])
    assert r.status_code == 200, r.text

    # With the next tenancy active, the last day cannot move onto it or be cancelled.
    before = await _live(client, w)
    r = await _end(client, w, last + timedelta(days=1))
    assert (r.status_code, r.json()["detail"]) == (
        409,
        "Another tenancy on this property starts by then. Choose an earlier last day.",
    )
    r = await _cancel(client, w)
    assert (r.status_code, r.json()["detail"]) == (
        409,
        "The end cannot be cancelled: another tenancy on this property starts after it",
    )
    assert await _live(client, w) == before


async def test_a_late_end_cannot_run_into_the_next_tenancy(
    client: AsyncClient, w: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    """The last day has passed, the job has not run and the next tenancy is active."""
    await _set_last_day(migrator_engine, w, TODAY - timedelta(days=10))
    await create_tenancy(
        migrator_engine,
        w["agency"],
        w["property"],
        status="active",
        start_date=TODAY - timedelta(days=9),
    )
    r = await _end(client, w, TODAY)
    assert r.status_code == 409, r.text
    r = await _end(client, w, TODAY - timedelta(days=10))
    assert r.status_code == 200 and r.json()["status"] == "ended", r.text


async def test_the_database_refuses_an_overlap_with_the_last_day(
    w: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    agency = w["agency"]
    prop = await create_property(migrator_engine, agency)
    first = await create_tenancy(
        migrator_engine,
        agency,
        prop,
        status="active",
        start_date=TODAY,
        end_date=TODAY + timedelta(days=30),
    )
    last = TODAY + timedelta(days=90)  # beyond the fixed term
    await _exec(
        migrator_engine,
        agency,
        "UPDATE tenancies SET ended_on = :e, end_reason = 'other' WHERE id = :t",
        e=last,
        t=first,
    )
    with pytest.raises(IntegrityError, match="tenancies_no_overlap"):
        await create_tenancy(migrator_engine, agency, prop, status="active", start_date=last)
    await create_tenancy(
        migrator_engine, agency, prop, status="active", start_date=last + timedelta(days=1)
    )
    with pytest.raises(IntegrityError, match="tenancies_ended_fields"):
        await _exec(
            migrator_engine,
            agency,
            "UPDATE tenancies SET ended_on = :e WHERE id = :t",
            e=last,
            t=w["other_tenancy"],
        )


async def test_occupancy_follows_the_last_day(
    client: AsyncClient, w: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    async def occupancy() -> str:
        r = await client.get(f"/api/v1/properties/{w['property']}", headers=w["staff"])
        assert r.status_code == 200, r.text
        return str(r.json()["occupancy"])

    assert (await _end(client, w, DATES[2])).status_code == 200
    assert await occupancy() == "occupied"
    r = await client.get(f"/api/v1/properties/{w['property']}", headers=w["staff"])
    assert r.json()["current_tenancy"]["ended_on"] == DATES[2].isoformat()
    await _set_last_day(migrator_engine, w, TODAY - timedelta(days=2))
    assert await occupancy() == "vacant"  # before the job has run
    r = await client.get("/api/v1/tenancies", headers=w["staff"])
    row = next(i for i in r.json()["items"] if i["id"] == str(w["tenancy"]))
    assert row["ended_on"] == (TODAY - timedelta(days=2)).isoformat()
