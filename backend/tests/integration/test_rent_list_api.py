from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from app.rent.schedule import due_dates
from app.viewings.rules import london_today
from tests.factories import (
    create_property,
    create_rent_account,
    create_rent_entry,
    create_tenancy,
)
from tests.fakes import FakeIdentityProvider
from tests.integration.test_conversations_api import _world
from tests.integration.test_rent_api import set_up
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
TODAY = london_today()
MONTH_START = TODAY.replace(day=1)


async def _pages(client: AsyncClient, url: str, headers: dict[str, str]) -> list[Any]:
    items: list[Any] = []
    cursor: str | None = None
    while True:
        sep = "&" if "?" in url else "?"
        r = await client.get(
            url + (f"{sep}limit=2&cursor={cursor}" if cursor else f"{sep}limit=2"), headers=headers
        )
        assert r.status_code == 200, r.text
        items += r.json()["items"]
        cursor = r.json()["next_cursor"]
        if cursor is None:
            return items


async def test_the_list_shows_active_and_tracked_ended_tenancies_with_their_figures(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    await set_up(client, w["tenancy"], w["staff"])  # tracked, nothing overdue yet
    # An ended tenancy with arrears: a charge due 10 days ago, half paid.
    old_prop = await create_property(migrator_engine, w["agency"])
    ended = await create_tenancy(
        migrator_engine,
        w["agency"],
        old_prop,
        status="ended",
        start_date=TODAY - timedelta(days=100),
    )
    await create_rent_account(
        migrator_engine,
        w["agency"],
        ended,
        w["staff_user"],
        first_due_on=TODAY - timedelta(days=10),
    )
    await create_rent_entry(
        migrator_engine,
        w["agency"],
        ended,
        None,
        kind="charge",
        amount_pence=1000_00,
        effective_on=TODAY - timedelta(days=10),
    )
    await create_rent_entry(
        migrator_engine,
        w["agency"],
        ended,
        w["staff_user"],
        amount_pence=400_00,
        effective_on=TODAY - timedelta(days=9),
    )
    # An ended tenancy never tracked does not appear; a draft never appears.
    await create_tenancy(migrator_engine, w["agency"], old_prop, status="ended")
    await create_tenancy(migrator_engine, w["agency"], old_prop, status="draft")

    rows = await _pages(client, "/api/v1/rent", w["staff"])
    by_id = {r["id"]: r for r in rows}
    assert set(by_id) == {str(w["tenancy"]), str(w["other_tenancy"]), str(ended)}
    assert by_id[str(w["other_tenancy"])]["tracked"] is False
    assert by_id[str(w["other_tenancy"])]["arrears_pence"] is None  # not tracked, not zero
    assert by_id[str(ended)]["arrears_pence"] == 600_00
    assert by_id[str(ended)]["balance_pence"] == 600_00
    mine = by_id[str(w["tenancy"])]
    assert mine["tracked"] is True and mine["next_due_on"] == TODAY.isoformat()
    assert mine["lead_tenant_name"] == "Tom Tenant"

    arrears = await _pages(client, "/api/v1/rent?filter=arrears", w["staff"])
    assert [r["id"] for r in arrears] == [str(ended)]
    untracked = await _pages(client, "/api/v1/rent?filter=untracked", w["staff"])
    assert [r["id"] for r in untracked] == [str(w["other_tenancy"])]
    by_property = await _pages(client, f"/api/v1/rent?property_id={w['property']}", w["staff"])
    assert [r["id"] for r in by_property] == [str(w["tenancy"])]
    assert (await client.get("/api/v1/rent?filter=late", headers=w["staff"])).status_code == 422
    for headers in (w["tenant_h"], w["landlord_h"]):
        assert (await client.get("/api/v1/rent", headers=headers)).status_code == 403
        assert (await client.get("/api/v1/rent/summary", headers=headers)).status_code == 403


async def test_the_list_pages_by_tenancy_creation_not_by_activity(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    for _ in range(4):
        prop = await create_property(migrator_engine, w["agency"])
        await create_tenancy(migrator_engine, w["agency"], prop, status="active")
    first = await _pages(client, "/api/v1/rent", w["staff"])
    # Recording a payment on the oldest tenancy must not move it in the list.
    await set_up(client, w["tenancy"], w["staff"])
    r = await client.post(
        f"/api/v1/tenancies/{w['tenancy']}/rent/payments",
        headers=w["staff"],
        json={
            "request_key": str(uuid4()),
            "amount_pence": 100,
            "received_on": TODAY.isoformat(),
            "method": "cash",
        },
    )
    assert r.status_code == 201
    second = await _pages(client, "/api/v1/rent", w["staff"])
    assert [r["id"] for r in first] == [r["id"] for r in second]
    assert len(second) == 6 and len({r["id"] for r in second}) == 6


async def test_the_summary_adds_up_every_tracked_tenancy_not_one_page(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    empty = (await client.get("/api/v1/rent/summary", headers=w["staff"])).json()
    assert empty == {
        "month_start": MONTH_START.isoformat(),
        "expected_pence": 0,
        "received_pence": 0,
        "outstanding_pence": 0,
        "tracked": 0,
        "untracked": 2,
    }
    tenancies = [w["tenancy"]]
    for _ in range(29):  # more tracked tenancies than one page of the list
        prop = await create_property(migrator_engine, w["agency"])
        tenancy = await create_tenancy(
            migrator_engine, w["agency"], prop, status="active", start_date=MONTH_START
        )
        tenancies.append(tenancy)
    for tenancy in tenancies:
        await create_rent_account(
            migrator_engine, w["agency"], tenancy, w["staff_user"], first_due_on=MONTH_START
        )
        await create_rent_entry(
            migrator_engine,
            w["agency"],
            tenancy,
            None,
            kind="charge",
            amount_pence=1000_00,
            effective_on=MONTH_START,
        )
        await create_rent_entry(
            migrator_engine,
            w["agency"],
            tenancy,
            w["staff_user"],
            amount_pence=250_00,
            effective_on=MONTH_START,
        )
    # Reversed entries and last month's payments do not count this month.
    await create_rent_entry(
        migrator_engine,
        w["agency"],
        w["tenancy"],
        w["staff_user"],
        amount_pence=999_00,
        effective_on=MONTH_START,
        reversed_at=datetime.now(UTC),
    )
    await create_rent_entry(
        migrator_engine,
        w["agency"],
        w["tenancy"],
        w["staff_user"],
        amount_pence=500_00,
        effective_on=MONTH_START - timedelta(days=1),
    )
    out = (await client.get("/api/v1/rent/summary", headers=w["staff"])).json()
    assert out["expected_pence"] == 30 * 1000_00
    assert out["received_pence"] == 30 * 250_00
    # Arrears: due before today and not covered by all credits so far (the 500 included).
    overdue = 0 if TODAY == MONTH_START else 29 * 750_00 + 250_00
    assert out["outstanding_pence"] == overdue
    assert (out["tracked"], out["untracked"]) == (30, 1)


async def test_next_due_is_the_next_charge_still_owed_with_the_unpaid_amount(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    await set_up(client, w["tenancy"], w["staff"])  # charges today and a month from today
    second = due_dates(TODAY, "monthly", after=TODAY, through=TODAY + timedelta(days=35))[0]

    async def pay(pence: int) -> None:
        r = await client.post(
            f"/api/v1/tenancies/{w['tenancy']}/rent/payments",
            headers=w["staff"],
            json={
                "request_key": str(uuid4()),
                "amount_pence": pence,
                "received_on": TODAY.isoformat(),
                "method": "cash",
            },
        )
        assert r.status_code == 201, r.text

    async def shown() -> list[tuple[str | None, int | None]]:
        account = (
            await client.get(f"/api/v1/tenancies/{w['tenancy']}/rent", headers=w["staff"])
        ).json()
        rows = await _pages(client, "/api/v1/rent", w["staff"])
        row = next(r for r in rows if r["id"] == str(w["tenancy"]))
        return [(x["next_due_on"], x["next_due_pence"]) for x in (account, row)]

    assert await shown() == [(TODAY.isoformat(), 1850_00)] * 2
    await pay(450_00)
    assert await shown() == [(TODAY.isoformat(), 1400_00)] * 2
    await pay(1800_00)  # covers today's charge and £400 of the next one
    assert await shown() == [(second.isoformat(), 1450_00)] * 2
    await pay(2000_00)  # every charge covered, £550 paid ahead
    assert await shown() == [(None, None)] * 2
