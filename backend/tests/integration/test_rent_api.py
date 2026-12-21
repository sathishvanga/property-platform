from datetime import date, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from app.rent.schedule import due_dates
from app.viewings.rules import london_today
from tests.factories import audit_rows, create_tenancy
from tests.fakes import FakeIdentityProvider
from tests.integration.test_conversations_api import _exec, _world
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
TODAY = london_today()


async def _rent(client: AsyncClient, tenancy: UUID, headers: dict[str, str]) -> dict[str, Any]:
    r = await client.get(f"/api/v1/tenancies/{tenancy}/rent", headers=headers)
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()
    return out


async def _entries(client: AsyncClient, tenancy: UUID, headers: dict[str, str]) -> list[Any]:
    r = await client.get(f"/api/v1/tenancies/{tenancy}/rent/entries?limit=100", headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["next_cursor"] is None
    items: list[Any] = r.json()["items"]
    return items


async def set_up(
    client: AsyncClient, tenancy: UUID, headers: dict[str, str], **body: Any
) -> dict[str, Any]:
    r = await client.put(
        f"/api/v1/tenancies/{tenancy}/rent",
        headers=headers,
        json={"first_due_on": TODAY.isoformat(), "opening": "none"} | body,
    )
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()
    return out


async def test_an_untracked_tenancy_shows_no_figures_and_setup_creates_the_charges(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    before = await _rent(client, w["tenancy"], w["staff"])
    assert before["tracked"] is False and before["can_set_up"] is True
    assert (before["balance_pence"], before["arrears_pence"], before["next_due_on"]) == (
        None,
        None,
        None,
    )
    assert before["today"] == TODAY.isoformat()
    tenant_view = await _rent(client, w["tenancy"], w["tenant_h"])
    assert tenant_view["tracked"] is False and tenant_view["can_set_up"] is False

    first = TODAY - timedelta(days=40)
    await _exec(
        migrator_engine,
        w["agency"],
        "UPDATE tenancies SET start_date = :d WHERE id = :t",
        d=first,
        t=w["tenancy"],
    )
    out = await set_up(
        client,
        w["tenancy"],
        w["staff"],
        first_due_on=first.isoformat(),
        opening="owed",
        opening_pence=250_00,
    )
    expected = due_dates(first, "monthly", after=None, through=TODAY + timedelta(days=35))
    assert out["tracked"] is True and out["first_due_on"] == first.isoformat()
    assert out["opening"] == {"kind": "owed", "amount_pence": 250_00}
    assert out["can_change_setup"] is True and out["can_record"] is True
    due_before_today = [d for d in expected if d < TODAY]
    assert out["arrears_pence"] == 250_00 + 1850_00 * len(due_before_today)
    assert out["balance_pence"] == 250_00 + 1850_00 * len(expected)
    upcoming = [d for d in expected if d >= TODAY]
    assert out["next_due_on"] == upcoming[0].isoformat() and out["next_due_pence"] == 1850_00

    items = await _entries(client, w["tenancy"], w["staff"])
    charges = [i for i in items if i["kind"] == "charge"]
    assert sorted(c["effective_on"] for c in charges) == [d.isoformat() for d in expected]
    assert {c["recorded_by"] for c in charges} == {"System"}
    opening = next(i for i in items if i["kind"] == "opening_owed")
    assert opening["effective_on"] == (first - timedelta(days=1)).isoformat()
    assert opening["status"] == "overdue" and opening["outstanding_pence"] == 250_00
    # Newest first: by effective date, then recording time.
    assert [i["effective_on"] for i in items] == sorted(
        (i["effective_on"] for i in items), reverse=True
    )

    [row] = await audit_rows(migrator_engine, w["agency"], "rent.setup")
    assert row["metadata"]["charges_created"] == len(expected)
    assert row["metadata"]["opening_pence"] == 250_00


async def test_setup_rules(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    url = f"/api/v1/tenancies/{w['tenancy']}/rent"
    start = date.today()  # the factory's start date
    cases: list[tuple[dict[str, Any], str, str]] = [
        ({}, "first_due_on", "Choose the first due date"),
        (
            {"first_due_on": (start - timedelta(days=1)).isoformat()},
            "first_due_on",
            "The first due date cannot be before the tenancy started",
        ),
        (
            {"first_due_on": (TODAY + timedelta(days=367)).isoformat()},
            "first_due_on",
            "Choose a first due date within the next 12 months",
        ),
        (
            {"first_due_on": TODAY.isoformat(), "opening": "maybe"},
            "opening",
            "Choose nothing owed, an amount owed or an amount paid ahead",
        ),
        (
            {"first_due_on": TODAY.isoformat(), "opening": "credit"},
            "opening_pence",
            "Enter an amount between £0.01 and £1,000,000",
        ),
        (
            {"first_due_on": TODAY.isoformat(), "opening": "owed", "opening_pence": 100_000_001},
            "opening_pence",
            "Enter an amount between £0.01 and £1,000,000",
        ),
    ]
    for body, field, message in cases:
        r = await client.put(url, headers=w["staff"], json=body)
        assert r.status_code == 422, (body, r.text)
        [error] = r.json()["errors"]
        assert (error["loc"][-1], error["msg"]) == (field, message)

    draft = await create_tenancy(migrator_engine, w["agency"], w["property"], status="draft")
    r = await client.put(
        f"/api/v1/tenancies/{draft}/rent",
        headers=w["staff"],
        json={"first_due_on": TODAY.isoformat()},
    )
    assert (r.status_code, r.json()["detail"]) == (
        409,
        "Rent can only be tracked on an active or ended tenancy",
    )
    # Tenants and landlords read; only the managing side writes.
    for headers in (w["tenant_h"], w["landlord_h"]):
        r = await client.put(url, headers=headers, json={"first_due_on": TODAY.isoformat()})
        assert r.status_code == 403
    r = await client.put(
        f"/api/v1/tenancies/{w['other_tenancy']}/rent",
        headers=w["tenant_h"],
        json={"first_due_on": TODAY.isoformat()},
    )
    assert r.status_code == 403
    r = await client.get(f"/api/v1/tenancies/{w['other_tenancy']}/rent", headers=w["tenant_h"])
    assert (r.status_code, r.json()["detail"]) == (404, "tenancy not found")
    r = await client.get(f"/api/v1/tenancies/{uuid4()}/rent", headers=w["staff"])
    assert r.status_code == 404
    landlord = await _rent(client, w["tenancy"], w["landlord_h"])
    assert landlord["can_set_up"] is False


async def test_changing_the_setup_replaces_charges_until_a_payment_is_recorded(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    await set_up(client, w["tenancy"], w["staff"], opening="credit", opening_pence=100_00)
    later = TODAY + timedelta(days=3)
    out = await set_up(client, w["tenancy"], w["staff"], first_due_on=later.isoformat())
    assert out["first_due_on"] == later.isoformat() and out["opening"] is None
    items = await _entries(client, w["tenancy"], w["staff"])
    live = [(i["kind"], i["effective_on"]) for i in items if not i["reversed"]]
    again = due_dates(later, "monthly", after=None, through=TODAY + timedelta(days=35))
    assert live == [("charge", d.isoformat()) for d in reversed(again)]
    gone = [i for i in items if i["reversed"]]
    assert {(i["kind"], i["reversal_reason"]) for i in gone} == {
        ("charge", "Tracking setup changed"),
        ("opening_credit", "Tracking setup changed"),
    }
    [row] = await audit_rows(migrator_engine, w["agency"], "rent.setup_change")
    assert row["metadata"]["entries_reversed"] == 3  # two charges and the opening credit

    r = await client.post(
        f"/api/v1/tenancies/{w['tenancy']}/rent/payments",
        headers=w["staff"],
        json={
            "request_key": str(uuid4()),
            "amount_pence": 1850_00,
            "received_on": TODAY.isoformat(),
            "method": "bank_transfer",
        },
    )
    assert r.status_code == 201, r.text
    # Reversing the payment does not unlock the setup: receipts were issued against it.
    r = await client.post(
        f"/api/v1/rent/entries/{r.json()['id']}/reverse",
        headers=w["staff"],
        json={"reason": "Bounced"},
    )
    assert r.status_code == 200, r.text
    assert (await _rent(client, w["tenancy"], w["staff"]))["can_change_setup"] is False
    r = await client.put(
        f"/api/v1/tenancies/{w['tenancy']}/rent",
        headers=w["staff"],
        json={"first_due_on": TODAY.isoformat()},
    )
    assert (r.status_code, r.json()["detail"]) == (
        409,
        "Tracking cannot be changed after a payment is recorded",
    )


async def test_ending_a_tenancy_reverses_charges_after_the_end_date(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    await set_up(client, w["tenancy"], w["staff"])  # due today and in a month's time
    items = await _entries(client, w["tenancy"], w["staff"])
    charges = sorted(i["effective_on"] for i in items if i["kind"] == "charge")
    assert len(charges) == 2
    ended_on = TODAY  # the charge due today stays; the later ones go
    r = await client.post(
        f"/api/v1/tenancies/{w['tenancy']}/end",
        headers=w["staff"],
        json={"ended_on": ended_on.isoformat(), "end_reason": "other"},
    )
    assert r.status_code == 200, r.text
    items = await _entries(client, w["tenancy"], w["staff"])
    live = [i["effective_on"] for i in items if i["kind"] == "charge" and not i["reversed"]]
    gone = [i for i in items if i["kind"] == "charge" and i["reversed"]]
    assert live == [TODAY.isoformat()]
    assert {i["reversal_reason"] for i in gone} == {"The tenancy ended"}
    assert len(gone) == len(charges) - 1
    [row] = await audit_rows(migrator_engine, w["agency"], "rent.end_reversal")
    assert row["metadata"] == {"charges_reversed": len(charges) - 1}
    out = await _rent(client, w["tenancy"], w["staff"])
    assert out["tenancy_status"] == "ended" and out["can_record"] is True
    assert out["next_due_on"] == TODAY.isoformat()


@pytest.mark.parametrize(
    "opening",
    [
        {"opening": "none"},
        {"opening": "owed", "opening_pence": 250_00},
        {"opening": "credit", "opening_pence": 100_00},
    ],
)
async def test_saving_an_unchanged_setup_does_nothing(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    opening: dict[str, Any],
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    first = await set_up(client, w["tenancy"], w["staff"], **opening)
    before = await _entries(client, w["tenancy"], w["staff"])
    assert await set_up(client, w["tenancy"], w["staff"], **opening) == first
    assert await _entries(client, w["tenancy"], w["staff"]) == before
    assert await audit_rows(migrator_engine, w["agency"], "rent.setup_change") == []
    assert len(await audit_rows(migrator_engine, w["agency"], "rent.setup")) == 1
    # A different amount or kind is still a change.
    other = {"opening": "owed", "opening_pence": 300_00}
    out = await set_up(client, w["tenancy"], w["staff"], **other)
    assert out["opening"] == {"kind": "owed", "amount_pence": 300_00}
    out = await set_up(client, w["tenancy"], w["staff"], opening="credit", opening_pence=300_00)
    assert out["opening"] == {"kind": "credit", "amount_pence": 300_00}
    assert len(await audit_rows(migrator_engine, w["agency"], "rent.setup_change")) == 2
