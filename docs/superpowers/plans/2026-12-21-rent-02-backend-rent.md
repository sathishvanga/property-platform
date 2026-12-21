# Rent tracking (Sub-project 6a) Part 02: Rent API and the daily job

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Read `2026-12-21-rent-00-overview.md` first: its Global Constraints, decisions and shared contracts apply to every task here.

**Spec:** `docs/superpowers/specs/2026-12-21-rent-and-money-design.md` (binding; part 6a only).

### Task B-3: Rent API: setup, payments, adjustments, reversals, ledger, receipts, list and summary

The whole of spec 4.3's API, behind the tenancy resolver: `rent.view` reads (the managing side, landlords of the property,
tenants of the tenancy), `rent.manage` writes. Every write validates its input first (422 with the field), then takes the
locks in the house order (property `FOR SHARE`, tenancy `FOR SHARE`, or `FOR UPDATE` for the setup so two setups of one
tenancy queue, then the rent account `FOR UPDATE`) and re-reads under them everything it checks: the tenancy's status, the
account, whether a payment was ever recorded, whether the request key was used, whether the entry is already reversed.
Setup creates the opening entry (dated the day before the earlier of the first due date and today) and the charges up to 35
days ahead (stopping at `ended_on` for an ended tenancy); a changed setup reverses the old charges and opening entry
("Tracking setup changed") and starts again. Payments get the next receipt number. The ledger route loads every entry of the
tenancy, works out the states over all of them, then pages newest first by `(effective_on, created_at, id)` with its own
cursor, so a page never shows a state worked out from that page alone. `/rent` lists active tenancies and tracked ended ones,
ordered by the tenancy's creation (never by activity), with the balance, arrears and next due date worked out in SQL per row;
`/rent/summary` gives this month's totals and the tracked and untracked counts as SQL aggregates over everything the caller
can see. Ending a tenancy reverses its charges due after `ended_on` ("The tenancy ended"), audited separately as
`rent.end_reversal` so the `tenancy.end` audit row is unchanged. The isolation matrix gains every route.

**Files:**

- Modify: `backend/app/main.py`
- Create: `backend/app/rent/charges.py`
- Create: `backend/app/rent/repository.py`
- Create: `backend/app/rent/router.py`
- Create: `backend/app/rent/schemas.py`
- Create: `backend/app/rent/service.py`
- Modify: `backend/app/tenancies/service.py`
- Create: `backend/tests/integration/test_rent_api.py`
- Create: `backend/tests/integration/test_rent_entries_api.py`
- Create: `backend/tests/integration/test_rent_list_api.py`
- Modify: `backend/tests/isolation/test_isolation_matrix.py`
- Create: `backend/tests/unit/test_rent_charges.py`

**Interfaces:**

- Consumes: B-1 and B-2; `app.access.resources.require_resource(ctx, kind, id)`, `visible_ids(ctx, kind)`;
  `app.auth.deps.Ctx`, `require(permission)`; `app.access.service.audit(...)`; `app.cases.counters.next_reference`,
  `format_reference`; `app.cases.people.managing_label(ctx)`; `app.core.pagination.Page`, `clamp_limit`, `encode_cursor`,
  `decode_id_cursor`, `DEFAULT_LIMIT`; `app.core.ratelimit.rate_limit`; `app.viewings.rules.invalid`, `london_today`;
  `app.properties.repository.get_property`, `lead_tenant_name_expr`; `app.properties.address.property_address_expr`,
  `one_line_address`; `app.tenancies.repository.list_tenants`.
- Produces: `app.rent.charges.charge_limit(today: date, status: str, ended_on: date | None) -> date`,
  `async create_charges(db, *, agency_id: UUID, tenancy_id: UUID, first_due_on: date, charged_through: date | None, frequency: str, amount_pence: int, through: date) -> int`,
  `async reverse_after_end(db, *, tenancy_id: UUID, ended_on: date, actor: UUID) -> int`, `TENANCY_ENDED`.
- Produces: `app.rent.repository`: `TenancyFacts`, `tenancy_facts(db, tenancy_id, *, lock=None | "share" | "update")`,
  `lock_property(db, property_id)`, `AccountRow`, `get_account(db, tenancy_id, *, for_update=False)`, `EntryRow`,
  `entries(db, tenancy_id) -> list[EntryRow]` (used by B-4's tests through the API only).
- Produces: `app.rent.service`: `set_up(ctx, tenancy_id, body) -> None`, `record_payment(ctx, tenancy_id, body) -> UUID`,
  `record_adjustment(ctx, tenancy_id, body) -> UUID`, `reverse(ctx, entry_id, body) -> None`,
  `get_account(ctx, tenancy_id) -> RentAccountOut`, `list_entries(ctx, tenancy_id, *, limit, cursor) -> Page[RentEntryOut]`,
  `entry_out(ctx, entry_id) -> RentEntryOut`, `receipt(ctx, entry_id) -> ReceiptOut`,
  `list_rent(ctx, *, filter_, property_id, limit, cursor) -> Page[RentRowOut]`, `summary(ctx) -> RentSummaryOut`.
- Produces: the routes of the overview's API table, and the schemas `RentSetupIn`, `PaymentIn`, `AdjustmentIn`, `ReverseIn`,
  `RentAccountOut`, `RentEntryOut`, `ReceiptOut`, `RentRowOut`, `RentSummaryOut` (F-1 and F-2 read them from the regenerated types).

- [ ] **Step 1: Write the tests**

New file `backend/tests/integration/test_rent_api.py`:

````python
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
````

New file `backend/tests/integration/test_rent_entries_api.py`:

````python
import asyncio
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from app.viewings.rules import london_today
from tests.factories import audit_rows
from tests.fakes import FakeIdentityProvider
from tests.integration.test_conversations_api import _world
from tests.integration.test_rent_api import set_up
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
TODAY = london_today()


def payment(**extra: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "request_key": str(uuid4()),
        "amount_pence": 1000_00,
        "received_on": TODAY.isoformat(),
        "method": "bank_transfer",
        "reference": "  BACS 0042  ",
    }
    return body | extra


def adjustment(**extra: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "request_key": str(uuid4()),
        "kind": "credit",
        "amount_pence": 50_00,
        "effective_on": TODAY.isoformat(),
        "note": "  Goodwill for the boiler  ",
    }
    return body | extra


async def _post(
    client: AsyncClient, url: str, headers: dict[str, str], body: dict[str, Any]
) -> tuple[int, Any]:
    r = await client.post(url, headers=headers, json=body)
    out = r.json()
    if r.status_code == 422:
        return 422, out["errors"][0]["msg"]
    return r.status_code, out if r.status_code < 300 else out["detail"]


async def _tracked(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, engine: AsyncEngine
) -> dict[str, Any]:
    w = await _world(issuer, idp, engine)
    await set_up(client, w["tenancy"], w["staff"])  # charges today and in a month, £1,850 each
    w["payments"] = f"/api/v1/tenancies/{w['tenancy']}/rent/payments"
    w["adjustments"] = f"/api/v1/tenancies/{w['tenancy']}/rent/adjustments"
    return w


async def test_a_payment_gets_a_receipt_and_part_pays_the_oldest_charge(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _tracked(client, issuer, idp, migrator_engine)
    status, out = await _post(client, w["payments"], w["staff"], payment())
    assert status == 201, out
    assert out["kind"] == "payment" and out["reference"] == "BACS 0042"
    assert out["receipt_number"].startswith("RCT-") and out["can_reverse"] is True
    assert out["status"] is None and out["outstanding_pence"] is None

    account = (
        await client.get(f"/api/v1/tenancies/{w['tenancy']}/rent", headers=w["staff"])
    ).json()
    assert account["balance_pence"] == 2 * 1850_00 - 1000_00
    assert account["arrears_pence"] == 0  # the charge due today is not overdue yet
    items = (
        await client.get(f"/api/v1/tenancies/{w['tenancy']}/rent/entries", headers=w["staff"])
    ).json()["items"]
    today_charge = next(
        i for i in items if i["kind"] == "charge" and i["effective_on"] == TODAY.isoformat()
    )
    assert (today_charge["status"], today_charge["outstanding_pence"]) == ("part_paid", 850_00)

    receipt = await client.get(f"/api/v1/rent/receipts/{out['id']}", headers=w["tenant_h"])
    assert receipt.status_code == 200, receipt.text
    r = receipt.json()
    assert r["number"] == out["receipt_number"] and r["amount_pence"] == 1000_00
    assert r["tenant_names"] == ["Tom Tenant"] and r["recorded_by"] == "Agent"
    assert r["cancelled"] is False and r["property_address"]
    staff_receipt = (
        await client.get(f"/api/v1/rent/receipts/{out['id']}", headers=w["staff"])
    ).json()
    assert staff_receipt["recorded_by"] not in ("Agent", "Owner", "")
    other = await client.get(f"/api/v1/rent/receipts/{out['id']}", headers=w["other_tenant_h"])
    assert (other.status_code, other.json()["detail"]) == (404, "receipt not found")
    charge_receipt = await client.get(
        f"/api/v1/rent/receipts/{today_charge['id']}", headers=w["staff"]
    )
    assert charge_receipt.status_code == 404

    [row] = await audit_rows(migrator_engine, w["agency"], "rent.entry")
    assert row["metadata"] == {
        "tenancy_id": str(w["tenancy"]),
        "kind": "payment",
        "amount_pence": 1000_00,
    }


async def test_payment_and_adjustment_rules(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _tracked(client, issuer, idp, migrator_engine)
    tomorrow = (TODAY + timedelta(days=1)).isoformat()
    amount = "Enter an amount between £0.01 and £1,000,000"
    for body, message in (
        (payment(amount_pence=0), amount),
        (payment(amount_pence=100_000_001), amount),
        (payment(amount_pence=None), amount),
        (payment(received_on=None), "Enter the date the payment was received"),
        (payment(received_on=tomorrow), "A payment cannot be dated in the future"),
        (payment(method="bitcoin"), "Choose how it was paid"),
        (payment(reference="x" * 101), "Enter up to 100 characters"),
        (payment(request_key=None), "Reload the page and try again"),
    ):
        assert await _post(client, w["payments"], w["staff"], body) == (422, message)
    old = (TODAY - timedelta(days=4000)).isoformat()  # no lower bound on payment dates
    assert (await _post(client, w["payments"], w["staff"], payment(received_on=old)))[0] == 201

    for body, message in (
        (adjustment(kind="refund"), "Choose a credit or an extra charge"),
        (adjustment(amount_pence=-1), amount),
        (adjustment(effective_on=None), "Choose a date"),
        (adjustment(note="   "), "Give a reason for the adjustment"),
        (adjustment(note="x" * 501), "Enter up to 500 characters"),
    ):
        assert await _post(client, w["adjustments"], w["staff"], body) == (422, message)
    status, out = await _post(
        client, w["adjustments"], w["staff"], adjustment(kind="debit", effective_on=tomorrow)
    )
    assert status == 201 and out["note"] == "Goodwill for the boiler"
    assert out["status"] == "due" and out["receipt_number"] is None

    for headers in (w["tenant_h"], w["landlord_h"]):
        assert (await _post(client, w["payments"], headers, payment()))[0] == 403
        assert (await _post(client, w["adjustments"], headers, adjustment()))[0] == 403


async def test_writes_need_tracking_and_a_retry_is_refused(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    url = f"/api/v1/tenancies/{w['tenancy']}/rent"
    assert await _post(client, f"{url}/payments", w["staff"], payment()) == (
        409,
        "Set up rent tracking first",
    )
    await set_up(client, w["tenancy"], w["staff"])
    body = payment()
    assert (await _post(client, f"{url}/payments", w["staff"], body))[0] == 201
    assert await _post(client, f"{url}/payments", w["staff"], body) == (
        409,
        "This payment has already been recorded",
    )
    adj = adjustment()
    assert (await _post(client, f"{url}/adjustments", w["staff"], adj))[0] == 201
    assert await _post(client, f"{url}/adjustments", w["staff"], adj) == (
        409,
        "This adjustment has already been recorded",
    )


async def test_a_double_click_records_one_payment(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _tracked(client, issuer, idp, migrator_engine)
    body = payment()
    results = await asyncio.gather(
        client.post(w["payments"], headers=w["staff"], json=body),
        client.post(w["payments"], headers=w["staff"], json=body),
    )
    assert sorted(r.status_code for r in results) == [201, 409]
    rows = await audit_rows(migrator_engine, w["agency"], "rent.entry")
    assert len(rows) == 1


async def test_a_reversal_keeps_the_entry_and_its_receipt(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _tracked(client, issuer, idp, migrator_engine)
    _, paid = await _post(client, w["payments"], w["staff"], payment(amount_pence=1850_00))
    reverse = f"/api/v1/rent/entries/{paid['id']}/reverse"
    assert await _post(client, reverse, w["staff"], {"reason": "  "}) == (422, "Give a reason")
    assert (await _post(client, reverse, w["tenant_h"], {"reason": "No"}))[0] == 403
    status, out = await _post(client, reverse, w["staff"], {"reason": "  Bounced  "})
    assert status == 200, out
    assert out["reversed"] is True and out["reversal_reason"] == "Bounced"
    assert out["can_reverse"] is False and out["reversed_by"]
    assert await _post(client, reverse, w["staff"], {"reason": "Again"}) == (
        409,
        "This entry is already reversed",
    )
    receipt = (
        await client.get(f"/api/v1/rent/receipts/{paid['id']}", headers=w["tenant_h"])
    ).json()
    assert receipt["cancelled"] is True and receipt["cancelled_at"]
    tenant_items = (
        await client.get(f"/api/v1/tenancies/{w['tenancy']}/rent/entries", headers=w["tenant_h"])
    ).json()["items"]
    mine = next(i for i in tenant_items if i["id"] == paid["id"])
    assert (mine["recorded_by"], mine["reversed_by"], mine["can_reverse"]) == (
        "Agent",
        "Agent",
        False,
    )
    account = (
        await client.get(f"/api/v1/tenancies/{w['tenancy']}/rent", headers=w["staff"])
    ).json()
    assert account["balance_pence"] == 2 * 1850_00  # the reversed payment counts for nothing
    [row] = await audit_rows(migrator_engine, w["agency"], "rent.reverse")
    assert row["metadata"]["amount_pence"] == 1850_00 and "reason" not in row["metadata"]
    missing = await client.post(
        f"/api/v1/rent/entries/{uuid4()}/reverse", headers=w["staff"], json={"reason": "x"}
    )
    assert (missing.status_code, missing.json()["detail"]) == (404, "entry not found")


async def test_the_ledger_pages_newest_first_with_states_from_every_entry(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _tracked(client, issuer, idp, migrator_engine)
    # 30 small payments dated in the past, so the newest page holds only payments while the
    # charges they pay sit on later pages: states must still come from all entries.
    for n in range(30):
        day = (TODAY - timedelta(days=30 - n)).isoformat()
        body = payment(amount_pence=100_00, received_on=day)
        assert (await _post(client, w["payments"], w["staff"], body))[0] == 201
    url = f"/api/v1/tenancies/{w['tenancy']}/rent/entries?limit=7"
    seen: list[Any] = []
    cursor: str | None = None
    while True:
        r = await client.get(url + (f"&cursor={cursor}" if cursor else ""), headers=w["staff"])
        assert r.status_code == 200, r.text
        seen += r.json()["items"]
        cursor = r.json()["next_cursor"]
        if cursor is None:
            break
    assert len(seen) == 32 and len({i["id"] for i in seen}) == 32
    keys = [(i["effective_on"], i["recorded_at"], i["id"]) for i in seen]
    assert keys == sorted(keys, reverse=True)
    charges = {i["effective_on"]: i for i in seen if i["kind"] == "charge"}
    assert charges[TODAY.isoformat()]["status"] == "paid"  # £3,000 paid covers the first £1,850
    later = [c for d, c in charges.items() if d != TODAY.isoformat()]
    assert [(c["status"], c["outstanding_pence"]) for c in later] == [("part_paid", 700_00)]
    bad = await client.get(url + "&cursor=nonsense", headers=w["staff"])
    assert bad.status_code == 400


async def test_the_ledger_and_receipts_are_hidden_from_people_outside_the_tenancy(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _tracked(client, issuer, idp, migrator_engine)
    for headers in (w["other_tenant_h"],):
        r = await client.get(f"/api/v1/tenancies/{w['tenancy']}/rent/entries", headers=headers)
        assert r.status_code == 404
    r = await client.get(f"/api/v1/tenancies/{w['tenancy']}/rent/entries", headers=w["landlord_h"])
    assert r.status_code == 200 and all(i["can_reverse"] is False for i in r.json()["items"])
    ids: set[UUID] = {UUID(i["id"]) for i in r.json()["items"]}
    assert ids


async def test_two_reversals_at_once_reverse_once(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _tracked(client, issuer, idp, migrator_engine)
    _, paid = await _post(client, w["payments"], w["staff"], payment())
    url = f"/api/v1/rent/entries/{paid['id']}/reverse"
    results = await asyncio.gather(
        client.post(url, headers=w["staff"], json={"reason": "Bounced"}),
        client.post(url, headers=w["staff"], json={"reason": "Wrong tenancy"}),
    )
    assert sorted(r.status_code for r in results) == [200, 409]
    assert len(await audit_rows(migrator_engine, w["agency"], "rent.reverse")) == 1


async def test_ending_the_tenancy_while_a_payment_is_recorded(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    """Both take the property and tenancy locks in the same order: neither deadlocks, the
    payment is kept and the charges after the end date are reversed."""
    w = await _tracked(client, issuer, idp, migrator_engine)
    paid, ended = await asyncio.gather(
        client.post(w["payments"], headers=w["staff"], json=payment()),
        client.post(
            f"/api/v1/tenancies/{w['tenancy']}/end",
            headers=w["staff"],
            json={"ended_on": TODAY.isoformat(), "end_reason": "other"},
        ),
    )
    assert (paid.status_code, ended.status_code) == (201, 200), (paid.text, ended.text)
    items = (
        await client.get(f"/api/v1/tenancies/{w['tenancy']}/rent/entries", headers=w["staff"])
    ).json()["items"]
    live = [(i["kind"], i["effective_on"]) for i in items if not i["reversed"]]
    assert sorted(live) == [("charge", TODAY.isoformat()), ("payment", TODAY.isoformat())]
````

New file `backend/tests/integration/test_rent_list_api.py`:

````python
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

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
````

Diff for `backend/tests/isolation/test_isolation_matrix.py`:

````diff
diff --git a/backend/tests/isolation/test_isolation_matrix.py b/backend/tests/isolation/test_isolation_matrix.py
index 0baa435..bb32c8c 100644
--- a/backend/tests/isolation/test_isolation_matrix.py
+++ b/backend/tests/isolation/test_isolation_matrix.py
@@ -31,6 +31,8 @@ from tests.factories import (
     create_message,
     create_notification,
     create_property,
+    create_rent_account,
+    create_rent_entry,
     create_self_managed_workspace,
     create_tenancy,
     create_user,
@@ -357,8 +359,9 @@ async def _lettings_world(
     applicant's viewing request for the listing, the draft's agreement under review (its
     unsigned file and the tenant's received signed copy), the tenant's tenancy conversation
     with one message and its attachment, the tenant's issue with a clean photo, the
-    tenant's complaint, and a routine inspection proposed for today on the draft tenancy with
-    a shared report version whose flagged observation has a follow-up.
+    tenant's complaint, a routine inspection proposed for today on the draft tenancy with
+    a shared report version whose flagged observation has a follow-up, and the tenant's earlier
+    tenancy of the property (ended) with rent tracked and one payment.
     In a self-managed workspace the authority is `landlord` and the owner is a co-landlord
     (as on every property they create)."""
     agency = agency or await create_agency(engine)
@@ -411,6 +414,13 @@ async def _lettings_world(
         rooms=[room(observations=[observation(follow_up=True, observation_id=flagged)])],
     )
     follow_up = await create_follow_up(engine, agency, inspection, report, flagged)
+    started = date.today() - timedelta(days=400)
+    rent_tenancy = await create_tenancy(engine, agency, prop, status="ended", start_date=started)
+    await add_tenancy_tenant(engine, agency, rent_tenancy, user_id=tenant, is_lead=True)
+    await create_rent_account(engine, agency, rent_tenancy, created_by, first_due_on=started)
+    rent_entry = await create_rent_entry(
+        engine, agency, rent_tenancy, created_by, effective_on=started
+    )
     return {
         "agency": agency,
         "property": prop,
@@ -434,6 +444,8 @@ async def _lettings_world(
         "complaint": complaint,
         "inspection": inspection,
         "follow_up": follow_up,
+        "rent_tenancy": rent_tenancy,
+        "rent_entry": rent_entry,
         "version": 1,  # type: ignore[dict-item]  # the report version in paths
     }
 
@@ -751,6 +763,40 @@ RECORD_ENDPOINTS: list[tuple[str, str, Any, str]] = [
     ("POST", "/api/v1/inspections/{inspection}/comments", {"body": "Hi"}, "inspections.view"),
     ("GET", "/api/v1/inspections/{inspection}/follow-ups", None, "inspections.view"),
     ("POST", "/api/v1/inspection-follow-ups/{follow_up}/done", {}, "inspections.manage"),
+    # Rent (spec 6a): access is the tenancy's.
+    ("GET", "/api/v1/tenancies/{rent_tenancy}/rent", None, "rent.view"),
+    (
+        "PUT",
+        "/api/v1/tenancies/{rent_tenancy}/rent",
+        {"first_due_on": "2026-01-01", "opening": "none"},
+        "rent.manage",
+    ),
+    ("GET", "/api/v1/tenancies/{rent_tenancy}/rent/entries", None, "rent.view"),
+    (
+        "POST",
+        "/api/v1/tenancies/{rent_tenancy}/rent/payments",
+        {
+            "request_key": "6f1d3c1e-5a43-4d7e-9a43-6b1f0c2d9e11",
+            "amount_pence": 100,
+            "received_on": "2026-01-01",
+            "method": "cash",
+        },
+        "rent.manage",
+    ),
+    (
+        "POST",
+        "/api/v1/tenancies/{rent_tenancy}/rent/adjustments",
+        {
+            "request_key": "0b7e2f4a-1c9d-4e83-8f6a-3d2c1b0a9f87",
+            "kind": "credit",
+            "amount_pence": 100,
+            "effective_on": "2026-01-01",
+            "note": "Hi",
+        },
+        "rent.manage",
+    ),
+    ("POST", "/api/v1/rent/entries/{rent_entry}/reverse", {"reason": "Hi"}, "rent.manage"),
+    ("GET", "/api/v1/rent/receipts/{rent_entry}", None, "rent.view"),
     ("POST", "/api/v1/evidence/{evidence}/confirm", None, "issues.view"),
     ("GET", "/api/v1/evidence/{evidence}/download", None, "issues.view"),
     ("GET", "/api/v1/evidence/{evidence}/thumbnail", None, "issues.view"),
@@ -823,6 +869,7 @@ LIST_ENDPOINTS: list[tuple[str, str, str]] = [
     ("/api/v1/complaints", "complaints.view", "property_id"),
     ("/api/v1/inspections", "inspections.view", "property_id"),
     ("/api/v1/inspection-follow-ups", "inspections.view", "property_id"),
+    ("/api/v1/rent", "rent.manage", "property_id"),
 ]
 CREATE_ENDPOINTS: list[tuple[str, str, Any, str]] = [
     (
@@ -901,6 +948,9 @@ AGENCY_SCOPED_EXEMPT = {
     ("GET", "/api/v1/inspections/summary"),
     ("GET", "/api/v1/inspections/due-properties"),
     ("GET", "/api/v1/inspections/last-message"),
+    # Rent totals over what the caller can see in the active workspace (spec 6a, 4.3). Tested
+    # in test_rent_list_api.py.
+    ("GET", "/api/v1/rent/summary"),
 }
 # Sign-in and session routes: no agency records (part A tests cover them).
 AUTH_EXEMPT = {
@@ -1159,6 +1209,13 @@ SNAPSHOT_SQL: list[tuple[str, str]] = [
         "inspection",
     ),
     ("SELECT status, done_note, done_at FROM inspection_follow_ups WHERE id = :id", "follow_up"),
+    (
+        "SELECT a.first_due_on, a.charged_through, a.purged_at, "
+        "(SELECT count(*) FROM rent_entries e WHERE e.tenancy_id = a.tenancy_id), "
+        "(SELECT count(*) FROM rent_entries e WHERE e.tenancy_id = a.tenancy_id "
+        "AND e.reversed_at IS NOT NULL) FROM rent_accounts a WHERE a.tenancy_id = :id",
+        "rent_tenancy",
+    ),
 ]
 
 
@@ -1547,6 +1604,7 @@ async def test_lettings_lists_never_show_other_agency(
         "/api/v1/complaints": "complaint",
         "/api/v1/inspections": "inspection",
         "/api/v1/inspection-follow-ups": "follow_up",
+        "/api/v1/rent": "rent_tenancy",
     }
     for path, permission, filter_name in LIST_ENDPOINTS:
         plain, filtered = path + "?limit=100", f"{path}?{filter_name}={world_b['property']}"
````

New file `backend/tests/unit/test_rent_charges.py`:

````python
from datetime import date

from app.rent.charges import charge_limit


def test_charges_go_35_days_ahead_and_stop_at_the_end_of_an_ended_tenancy() -> None:
    today = date(2027, 1, 10)
    assert charge_limit(today, "active", None) == date(2027, 2, 14)
    assert charge_limit(today, "ended", date(2027, 1, 31)) == date(2027, 1, 31)
    assert charge_limit(today, "ended", date(2027, 6, 1)) == date(2027, 2, 14)
````

- [ ] **Step 2: Run them and see them fail**

````bash
cd backend
uv run pytest -q tests/unit/test_rent_charges.py tests/integration/test_rent_api.py tests/integration/test_rent_entries_api.py tests/integration/test_rent_list_api.py tests/isolation/test_isolation_matrix.py
````

Expected: collection stops with `ModuleNotFoundError: No module named 'app.rent.charges'`. Without `test_rent_charges.py` the API tests fail with 404 on every rent route and the matrix's route coverage and positive controls fail (23 failed).

- [ ] **Step 3: Implement**

Diff for `backend/app/main.py`:

````diff
diff --git a/backend/app/main.py b/backend/app/main.py
index 06b1fc7..cedd90d 100644
--- a/backend/app/main.py
+++ b/backend/app/main.py
@@ -48,6 +48,7 @@ from app.notifications.router import router as notifications_router
 from app.people.router import router as people_router
 from app.properties.resolver import PropertyResolver
 from app.properties.router import router as properties_router
+from app.rent.router import router as rent_router
 from app.tenancies.resolver import TenancyResolver
 from app.tenancies.router import router as tenancies_router
 from app.viewings.resolver import ViewingResolver
@@ -160,6 +161,8 @@ def create_app(
     app.include_router(inspections_router)
     register_resolver("inspection", InspectionResolver())
     app.include_router(evidence_router)
+    # Rent (spec 6a): access is the tenancy's, so no resolver of its own.
+    app.include_router(rent_router)
     app.include_router(people_router)
     # The notification centre and preferences: own rows only, no resolver.
     app.include_router(notifications_router)
````

New file `backend/app/rent/charges.py`:

````python
"""Creating charges and reversing them when a tenancy ends (spec 6a, 4.1). Callers hold the
locks in the house order: property (share), tenancy, then the rent account (update)."""

from datetime import date, timedelta
from uuid import UUID

from sqlalchemy import and_, func, literal_column, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.rent.models import CHARGE_HORIZON_DAYS, RentAccount, RentEntry
from app.rent.schedule import due_dates

TENANCY_ENDED = "The tenancy ended"


def charge_limit(today: date, status: str, ended_on: date | None) -> date:
    """The last due date to create a charge for: 35 days ahead, and never after the day an
    ended tenancy ended."""
    horizon = today + timedelta(days=CHARGE_HORIZON_DAYS)
    if status == "ended" and ended_on is not None:
        return min(horizon, ended_on)
    return horizon


async def create_charges(
    db: AsyncSession,
    *,
    agency_id: UUID,
    tenancy_id: UUID,
    first_due_on: date,
    charged_through: date | None,
    frequency: str,
    amount_pence: int,
    through: date,
) -> int:
    """Charges for the due dates after `charged_through` up to `through`; moves
    `charged_through` on. A due date that already has a live charge is skipped by the unique
    index, so creating a charge twice is impossible. Returns how many were created."""
    dates = due_dates(first_due_on, frequency, after=charged_through, through=through)
    if not dates:
        return 0
    stmt = (
        pg_insert(RentEntry)
        .values(
            [
                {
                    "agency_id": agency_id,
                    "tenancy_id": tenancy_id,
                    "kind": "charge",
                    "amount_pence": amount_pence,
                    "effective_on": day,
                }
                for day in dates
            ]
        )
        .on_conflict_do_nothing(
            index_elements=["tenancy_id", "effective_on"],
            # Literal values: the partial index can only be inferred from a constant predicate.
            index_where=and_(
                RentEntry.kind == literal_column("'charge'"), RentEntry.reversed_at.is_(None)
            ),
        )
        .returning(RentEntry.id)
    )
    created = len((await db.execute(stmt)).all())
    await db.execute(
        update(RentAccount)
        .where(RentAccount.tenancy_id == tenancy_id)
        .values(charged_through=dates[-1], updated_at=func.now())
    )
    return created


async def reverse_after_end(
    db: AsyncSession, *, tenancy_id: UUID, ended_on: date, actor: UUID
) -> int:
    """Called when a tenancy ends, with the property and the tenancy already locked: lock the
    rent account (if the tenancy is tracked) and reverse the live charges due after the end
    date. Returns how many were reversed."""
    tracked = (
        await db.execute(
            select(RentAccount.tenancy_id)
            .where(RentAccount.tenancy_id == tenancy_id, RentAccount.purged_at.is_(None))
            .with_for_update()
        )
    ).scalar_one_or_none()
    if tracked is None:
        return 0
    reversed_ids = await db.execute(
        update(RentEntry)
        .where(
            RentEntry.tenancy_id == tenancy_id,
            RentEntry.kind == "charge",
            RentEntry.reversed_at.is_(None),
            RentEntry.effective_on > ended_on,
        )
        .values(reversed_at=func.now(), reversed_by=actor, reversal_reason=TENANCY_ENDED)
        .returning(RentEntry.id)
    )
    return len(reversed_ids.all())
````

New file `backend/app/rent/repository.py`:

````python
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    ColumnElement,
    Select,
    Subquery,
    and_,
    case,
    cast,
    func,
    insert,
    literal,
    or_,
    select,
    tuple_,
    update,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.access.models import User
from app.core.display import display_name
from app.properties.address import property_address_expr
from app.properties.models import Property
from app.properties.repository import lead_tenant_name_expr
from app.rent.models import CREDIT_KINDS, DEBIT_KINDS, OPENING_KINDS, RentAccount, RentEntry
from app.tenancies.models import Tenancy


@dataclass(frozen=True)
class TenancyFacts:
    id: UUID
    property_id: UUID
    status: str
    start_date: date
    ended_on: date | None
    rent_pence: int
    rent_frequency: str


async def tenancy_facts(
    db: AsyncSession, tenancy_id: UUID, *, lock: Literal["share", "update"] | None = None
) -> TenancyFacts | None:
    stmt = select(
        Tenancy.id,
        Tenancy.property_id,
        Tenancy.status,
        Tenancy.start_date,
        Tenancy.ended_on,
        Tenancy.rent_pence,
        Tenancy.rent_frequency,
    ).where(Tenancy.id == tenancy_id)
    if lock is not None:
        stmt = stmt.with_for_update(read=lock == "share")
    row = (await db.execute(stmt)).one_or_none()
    return TenancyFacts(*row) if row else None


async def lock_property(db: AsyncSession, property_id: UUID) -> None:
    """The first lock of every rent write (lock order: property, tenancy, rent account)."""
    await db.execute(
        select(Property.id).where(Property.id == property_id).with_for_update(read=True)
    )


@dataclass(frozen=True)
class AccountRow:
    tenancy_id: UUID
    first_due_on: date
    charged_through: date | None
    purged: bool


async def get_account(
    db: AsyncSession, tenancy_id: UUID, *, for_update: bool = False
) -> AccountRow | None:
    stmt = select(
        RentAccount.tenancy_id,
        RentAccount.first_due_on,
        RentAccount.charged_through,
        RentAccount.purged_at.is_not(None),
    ).where(RentAccount.tenancy_id == tenancy_id)
    if for_update:
        stmt = stmt.with_for_update()
    row = (await db.execute(stmt)).one_or_none()
    return AccountRow(*row) if row else None


async def insert_account(
    db: AsyncSession, *, agency_id: UUID, tenancy_id: UUID, first_due_on: date, actor: UUID
) -> None:
    await db.execute(
        insert(RentAccount).values(
            agency_id=agency_id, tenancy_id=tenancy_id, first_due_on=first_due_on, created_by=actor
        )
    )


async def restart_account(db: AsyncSession, tenancy_id: UUID, first_due_on: date) -> None:
    """A changed setup: charges start again from the new first due date."""
    await db.execute(
        update(RentAccount)
        .where(RentAccount.tenancy_id == tenancy_id)
        .values(first_due_on=first_due_on, charged_through=None, updated_at=func.now())
    )


async def ever_paid(db: AsyncSession, tenancy_id: UUID) -> bool:
    """Whether a payment was ever recorded, reversed ones included (the setup is then fixed)."""
    found = await db.execute(
        select(RentEntry.id)
        .where(RentEntry.tenancy_id == tenancy_id, RentEntry.kind == "payment")
        .limit(1)
    )
    return found.first() is not None


async def key_used(db: AsyncSession, tenancy_id: UUID, request_key: UUID) -> bool:
    found = await db.execute(
        select(RentEntry.id).where(
            RentEntry.tenancy_id == tenancy_id, RentEntry.request_key == request_key
        )
    )
    return found.first() is not None


@dataclass(frozen=True)
class EntryRow:
    id: UUID
    tenancy_id: UUID
    kind: str
    amount_pence: int
    effective_on: date
    method: str | None
    reference: str
    note: str
    receipt_number: int | None
    created_by: UUID | None
    created_at: datetime
    reversed_at: datetime | None
    reversed_by: UUID | None
    reversal_reason: str
    purged_at: datetime | None


_ENTRY_COLUMNS = (
    RentEntry.id,
    RentEntry.tenancy_id,
    RentEntry.kind,
    RentEntry.amount_pence,
    RentEntry.effective_on,
    RentEntry.method,
    RentEntry.reference,
    RentEntry.note,
    RentEntry.receipt_number,
    RentEntry.created_by,
    RentEntry.created_at,
    RentEntry.reversed_at,
    RentEntry.reversed_by,
    RentEntry.reversal_reason,
    RentEntry.purged_at,
)


async def entries(db: AsyncSession, tenancy_id: UUID) -> list[EntryRow]:
    """Every entry of the tenancy, reversed ones included, oldest first."""
    rows = await db.execute(
        select(*_ENTRY_COLUMNS)
        .where(RentEntry.tenancy_id == tenancy_id)
        .order_by(RentEntry.effective_on, RentEntry.created_at, RentEntry.id)
    )
    return [EntryRow(*r) for r in rows]


async def get_entry(db: AsyncSession, entry_id: UUID) -> EntryRow | None:
    row = (await db.execute(select(*_ENTRY_COLUMNS).where(RentEntry.id == entry_id))).one_or_none()
    return EntryRow(*row) if row else None


async def insert_entry(db: AsyncSession, values: dict[str, Any]) -> UUID:
    entry_id: UUID = (
        await db.execute(insert(RentEntry).values(**values).returning(RentEntry.id))
    ).scalar_one()
    return entry_id


async def reverse_entry(db: AsyncSession, entry_id: UUID, *, actor: UUID, reason: str) -> None:
    await db.execute(
        update(RentEntry)
        .where(RentEntry.id == entry_id)
        .values(reversed_at=func.now(), reversed_by=actor, reversal_reason=reason)
    )


async def reverse_setup(db: AsyncSession, tenancy_id: UUID, *, actor: UUID, reason: str) -> int:
    """A changed setup: the live charges and opening balance go (adjustments stay)."""
    done = await db.execute(
        update(RentEntry)
        .where(
            RentEntry.tenancy_id == tenancy_id,
            RentEntry.kind.in_(("charge", *OPENING_KINDS)),
            RentEntry.reversed_at.is_(None),
        )
        .values(reversed_at=func.now(), reversed_by=actor, reversal_reason=reason)
        .returning(RentEntry.id)
    )
    return len(done.all())


async def user_names(db: AsyncSession, user_ids: set[UUID]) -> dict[UUID, str]:
    if not user_ids:
        return {}
    rows = await db.execute(
        select(User.id, User.full_name, User.erased_at.is_not(None)).where(User.id.in_(user_ids))
    )
    return {r[0]: display_name(r[1], erased=r[2]) for r in rows}


# ---- Lists and totals: the same arithmetic as app.rent.ledger, in SQL ----


def _amount_sum(condition: ColumnElement[bool]) -> ColumnElement[int]:
    return cast(func.sum(case((condition, RentEntry.amount_pence), else_=0)), BigInteger)


def figures(today: date) -> Subquery:
    """Per tracked tenancy: live debits, credits, debits due before today and the next due
    date of a live charge today or later."""
    next_due = case(
        (and_(RentEntry.kind == "charge", RentEntry.effective_on >= today), RentEntry.effective_on)
    )
    return (
        select(
            RentEntry.tenancy_id,
            _amount_sum(RentEntry.kind.in_(DEBIT_KINDS)).label("debits"),
            _amount_sum(RentEntry.kind.in_(CREDIT_KINDS)).label("credits"),
            _amount_sum(
                and_(RentEntry.kind.in_(DEBIT_KINDS), RentEntry.effective_on < today)
            ).label("due"),
            func.min(next_due).label("next_due"),
        )
        .where(RentEntry.reversed_at.is_(None))
        .group_by(RentEntry.tenancy_id)
        .subquery("figures")
    )


def balance_of(f: Subquery) -> ColumnElement[int]:
    return func.coalesce(f.c.debits, 0) - func.coalesce(f.c.credits, 0)


def arrears_of(f: Subquery) -> ColumnElement[int]:
    return func.greatest(func.coalesce(f.c.due, 0) - func.coalesce(f.c.credits, 0), 0)


@dataclass(frozen=True)
class RentRow:
    id: UUID
    property_id: UUID
    address: str
    lead_tenant_name: str | None
    status: str
    rent_pence: int
    rent_frequency: str
    tracked: bool
    next_due_on: date | None
    balance_pence: int
    arrears_pence: int
    created_at: datetime


async def list_rows(
    db: AsyncSession,
    *,
    visible: Select[tuple[UUID]] | None,
    today: date,
    filter_: str,
    property_id: UUID | None,
    limit: int,
    after: tuple[datetime, UUID] | None,
) -> list[RentRow]:
    """Active tenancies, and ended ones that are tracked, newest tenancy first."""
    f = figures(today)
    tracked = RentAccount.tenancy_id.is_not(None)
    arrears = arrears_of(f)
    stmt = (
        select(
            Tenancy.id,
            Tenancy.property_id,
            property_address_expr(),
            lead_tenant_name_expr(Tenancy.id),
            Tenancy.status,
            Tenancy.rent_pence,
            Tenancy.rent_frequency,
            tracked,
            f.c.next_due,
            balance_of(f),
            arrears,
            Tenancy.created_at,
        )
        .join(Property, Property.id == Tenancy.property_id)
        .outerjoin(RentAccount, RentAccount.tenancy_id == Tenancy.id)
        .outerjoin(f, f.c.tenancy_id == Tenancy.id)
        .where(or_(Tenancy.status == "active", and_(Tenancy.status == "ended", tracked)))
        .order_by(Tenancy.created_at.desc(), Tenancy.id.desc())
        .limit(limit)
    )
    if visible is not None:
        stmt = stmt.where(Tenancy.id.in_(visible))
    if property_id is not None:
        stmt = stmt.where(Tenancy.property_id == property_id)
    if filter_ == "arrears":
        stmt = stmt.where(tracked, arrears > 0)
    elif filter_ == "untracked":
        stmt = stmt.where(~tracked, Tenancy.status == "active")
    if after:
        stmt = stmt.where(
            tuple_(Tenancy.created_at, Tenancy.id) < tuple_(literal(after[0]), literal(after[1]))
        )
    return [RentRow(*r) for r in await db.execute(stmt)]


@dataclass(frozen=True)
class MonthFigures:
    expected_pence: int
    received_pence: int
    outstanding_pence: int
    tracked: int
    untracked: int


def next_month(day: date) -> date:
    return (day.replace(day=1) + timedelta(days=32)).replace(day=1)


async def month_figures(
    db: AsyncSession, *, visible: Select[tuple[UUID]] | None, today: date
) -> MonthFigures:
    """Charges due this month, payments dated this month, arrears today over every tracked
    tenancy, and how many active tenancies are tracked or not: totals in SQL, never summed
    from a page."""
    start, end = today.replace(day=1), next_month(today)

    def scoped(column: Any) -> ColumnElement[bool]:
        return literal(True) if visible is None else column.in_(visible)

    in_month = and_(
        RentEntry.reversed_at.is_(None),
        RentEntry.effective_on >= start,
        RentEntry.effective_on < end,
        scoped(RentEntry.tenancy_id),
    )
    expected = func.coalesce(_amount_sum(RentEntry.kind == "charge"), 0)
    received = func.coalesce(_amount_sum(RentEntry.kind == "payment"), 0)
    month = (await db.execute(select(expected, received).where(in_month))).one()
    f = figures(today)
    outstanding = (
        await db.execute(
            select(func.coalesce(cast(func.sum(arrears_of(f)), BigInteger), 0)).where(
                scoped(f.c.tenancy_id)
            )
        )
    ).scalar_one()
    has_account = RentAccount.tenancy_id.is_not(None)
    counts = (
        await db.execute(
            select(
                func.count().filter(has_account),
                func.count().filter(~has_account),
            )
            .select_from(Tenancy)
            .outerjoin(RentAccount, RentAccount.tenancy_id == Tenancy.id)
            .where(Tenancy.status == "active", scoped(Tenancy.id))
        )
    ).one()
    return MonthFigures(int(month[0]), int(month[1]), int(outstanding), counts[0], counts[1])
````

New file `backend/app/rent/router.py`:

````python
from uuid import UUID

from fastapi import APIRouter, Depends

from app.auth.deps import Ctx, require
from app.core.pagination import DEFAULT_LIMIT, Page, clamp_limit
from app.core.ratelimit import rate_limit
from app.rent import service
from app.rent.schemas import (
    AdjustmentIn,
    PaymentIn,
    ReceiptOut,
    RentAccountOut,
    RentEntryOut,
    RentFilter,
    RentRowOut,
    RentSetupIn,
    RentSummaryOut,
    ReverseIn,
)

router = APIRouter(prefix="/api/v1", tags=["rent"])
_view = require("rent.view")
_manage = require("rent.manage")
# Per-IP limit on writes, as for the other record writes.
WRITE_LIMIT = [Depends(rate_limit("rent-write", "rate_limit_auth_per_minute"))]


@router.get("/rent", response_model=Page[RentRowOut])
async def list_rent(
    filter: RentFilter = "all",
    property_id: UUID | None = None,
    limit: int = DEFAULT_LIMIT,
    cursor: str | None = None,
    ctx: Ctx = Depends(_manage),
) -> Page[RentRowOut]:
    return await service.list_rent(
        ctx, filter_=filter, property_id=property_id, limit=clamp_limit(limit), cursor=cursor
    )


@router.get("/rent/summary", response_model=RentSummaryOut)
async def rent_summary(ctx: Ctx = Depends(_manage)) -> RentSummaryOut:
    return await service.summary(ctx)


@router.get("/tenancies/{tenancy_id}/rent", response_model=RentAccountOut)
async def get_rent(tenancy_id: UUID, ctx: Ctx = Depends(_view)) -> RentAccountOut:
    return await service.get_account(ctx, tenancy_id)


@router.put("/tenancies/{tenancy_id}/rent", response_model=RentAccountOut, dependencies=WRITE_LIMIT)
async def set_up_rent(
    tenancy_id: UUID, body: RentSetupIn, ctx: Ctx = Depends(_manage)
) -> RentAccountOut:
    await service.set_up(ctx, tenancy_id, body)
    out = await service.get_account(ctx, tenancy_id)
    await ctx.db.commit()
    return out


@router.get("/tenancies/{tenancy_id}/rent/entries", response_model=Page[RentEntryOut])
async def list_entries(
    tenancy_id: UUID,
    limit: int = DEFAULT_LIMIT,
    cursor: str | None = None,
    ctx: Ctx = Depends(_view),
) -> Page[RentEntryOut]:
    return await service.list_entries(ctx, tenancy_id, limit=clamp_limit(limit), cursor=cursor)


@router.post(
    "/tenancies/{tenancy_id}/rent/payments",
    response_model=RentEntryOut,
    status_code=201,
    dependencies=WRITE_LIMIT,
)
async def record_payment(
    tenancy_id: UUID, body: PaymentIn, ctx: Ctx = Depends(_manage)
) -> RentEntryOut:
    entry_id = await service.record_payment(ctx, tenancy_id, body)
    out = await service.entry_out(ctx, entry_id)
    await ctx.db.commit()
    return out


@router.post(
    "/tenancies/{tenancy_id}/rent/adjustments",
    response_model=RentEntryOut,
    status_code=201,
    dependencies=WRITE_LIMIT,
)
async def record_adjustment(
    tenancy_id: UUID, body: AdjustmentIn, ctx: Ctx = Depends(_manage)
) -> RentEntryOut:
    entry_id = await service.record_adjustment(ctx, tenancy_id, body)
    out = await service.entry_out(ctx, entry_id)
    await ctx.db.commit()
    return out


@router.post(
    "/rent/entries/{entry_id}/reverse", response_model=RentEntryOut, dependencies=WRITE_LIMIT
)
async def reverse_entry(
    entry_id: UUID, body: ReverseIn, ctx: Ctx = Depends(_manage)
) -> RentEntryOut:
    await service.reverse(ctx, entry_id, body)
    out = await service.entry_out(ctx, entry_id)
    await ctx.db.commit()
    return out


@router.get("/rent/receipts/{entry_id}", response_model=ReceiptOut)
async def get_receipt(entry_id: UUID, ctx: Ctx = Depends(_view)) -> ReceiptOut:
    return await service.receipt(ctx, entry_id)
````

New file `backend/app/rent/schemas.py`:

````python
from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.properties.schemas import RentFrequency, TenancyStatus

EntryKind = Literal["charge", "opening_owed", "opening_credit", "payment", "debit", "credit"]
PaymentMethod = Literal["bank_transfer", "standing_order", "cash", "cheque", "card", "other"]
ChargeStatus = Literal["paid", "part_paid", "due", "overdue"]
RentFilter = Literal["all", "arrears", "untracked"]


# Inputs are loose on purpose: the service checks them so the messages match the spec.
class RentSetupIn(BaseModel):
    first_due_on: date | None = None
    opening: str = Field(default="none", max_length=40)  # none, owed or credit
    opening_pence: int | None = None


class PaymentIn(BaseModel):
    request_key: UUID | None = None  # made by the form; a retry sends the same key
    amount_pence: int | None = None
    received_on: date | None = None
    method: str = Field(default="", max_length=40)
    reference: str = Field(default="", max_length=10_000)


class AdjustmentIn(BaseModel):
    request_key: UUID | None = None
    kind: str = Field(default="", max_length=40)  # credit, or debit (an extra charge)
    amount_pence: int | None = None
    effective_on: date | None = None
    note: str = Field(default="", max_length=10_000)


class ReverseIn(BaseModel):
    reason: str = Field(default="", max_length=10_000)


class OpeningOut(BaseModel):
    kind: Literal["owed", "credit"]
    amount_pence: int


class RentAccountOut(BaseModel):
    """A tenancy's rent. Every figure is None until tracking is set up ("Rent not tracked",
    never zero or arrears)."""

    tenancy_id: UUID
    tenancy_status: TenancyStatus
    tracked: bool
    purged: bool
    rent_pence: int
    rent_frequency: RentFrequency
    first_due_on: date | None
    opening: OpeningOut | None
    balance_pence: int | None  # positive: owed; negative: paid ahead
    arrears_pence: int | None
    next_due_on: date | None
    next_due_pence: int | None
    today: date  # today in Europe/London, the latest date a payment may have
    can_set_up: bool
    can_change_setup: bool
    can_record: bool


class RentEntryOut(BaseModel):
    id: UUID
    tenancy_id: UUID
    kind: EntryKind
    amount_pence: int
    effective_on: date  # due date, or the date received
    method: PaymentMethod | None
    reference: str
    note: str
    receipt_number: str | None  # e.g. RCT-00012
    recorded_by: str  # a name; "Agent" or "Owner" for tenants; "System" for charges
    recorded_at: datetime
    reversed: bool
    reversed_at: datetime | None
    reversed_by: str | None
    reversal_reason: str
    # Charges, opening amounts owed and extra charges only, worked out oldest first.
    status: ChargeStatus | None
    outstanding_pence: int | None
    can_reverse: bool


class ReceiptOut(BaseModel):
    id: UUID
    tenancy_id: UUID
    number: str
    received_on: date
    amount_pence: int
    method: PaymentMethod
    reference: str
    property_address: str
    tenant_names: list[str]
    workspace_name: str
    recorded_by: str
    recorded_at: datetime
    cancelled: bool  # the payment was reversed; the receipt stays
    cancelled_at: datetime | None


class RentRowOut(BaseModel):
    id: UUID  # the tenancy
    property_id: UUID
    address: str
    lead_tenant_name: str | None
    tenancy_status: TenancyStatus
    tracked: bool
    rent_pence: int
    rent_frequency: RentFrequency
    next_due_on: date | None
    balance_pence: int | None
    arrears_pence: int | None


class RentSummaryOut(BaseModel):
    """Home figures (spec 4.3): this month in Europe/London, with the tracked and untracked
    counts so the totals are not read as complete."""

    month_start: date
    expected_pence: int
    received_pence: int
    outstanding_pence: int
    tracked: int
    untracked: int
````

New file `backend/app/rent/service.py`:

````python
"""Rent tracking (spec 6a, section 4): setup, payments, adjustments, reversals, the ledger,
receipts, the managing-side list and the Home figures.

The app keeps records: it never takes, holds or sends money, and "arrears" only means "due and
not recorded as received". Access is the tenancy's: `rent.view` with the tenancy resolver
(the managing side, landlords of the property, tenants of the tenancy), `rent.manage` for
writes. Every write takes the locks in the house order (property share, tenancy, rent
account) and re-reads what it checks under them. References, notes and reasons never go into
audit metadata (ids, kinds and amounts only)."""

import base64
import json
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from uuid import UUID

from app.access.resources import require_resource, visible_ids
from app.access.service import audit
from app.auth.deps import Ctx
from app.cases.counters import format_reference, next_reference
from app.cases.people import managing_label
from app.core.display import display_name
from app.core.errors import BadRequest, Conflict, NotFound
from app.core.pagination import Page, decode_id_cursor, encode_cursor
from app.properties import repository as property_repo
from app.properties.address import one_line_address
from app.rent import repository as repo
from app.rent.charges import charge_limit, create_charges
from app.rent.ledger import ChargeState, LedgerEntry, allocate, totals
from app.rent.models import (
    ADJUSTMENT_KINDS,
    MAX_AMOUNT_PENCE,
    MAX_NOTE,
    MAX_REFERENCE,
    METHODS,
    OPENING_KINDS,
    SETUP_AHEAD_DAYS,
    TRACKABLE_STATUSES,
)
from app.rent.schemas import (
    AdjustmentIn,
    OpeningOut,
    PaymentIn,
    ReceiptOut,
    RentAccountOut,
    RentEntryOut,
    RentRowOut,
    RentSetupIn,
    RentSummaryOut,
    ReverseIn,
)
from app.tenancies import repository as tenancy_repo
from app.viewings.rules import invalid, london_today

TENANCY = "tenancy"
# Spec section 8 and the plan's messages table.
NOT_TRACKABLE = "Rent can only be tracked on an active or ended tenancy"
SET_UP_FIRST = "Set up rent tracking first"
SETUP_LOCKED = "Tracking cannot be changed after a payment is recorded"
PAYMENT_TWICE = "This payment has already been recorded"
ADJUSTMENT_TWICE = "This adjustment has already been recorded"
ALREADY_REVERSED = "This entry is already reversed"
PURGED = "This rent record was removed under the retention policy"
FUTURE_PAYMENT = "A payment cannot be dated in the future"
CHOOSE_FIRST_DUE = "Choose the first due date"
FIRST_DUE_BEFORE_START = "The first due date cannot be before the tenancy started"
FIRST_DUE_AFTER_END = "The first due date cannot be after the tenancy ended"
FIRST_DUE_TOO_FAR = "Choose a first due date within the next 12 months"
CHOOSE_OPENING = "Choose nothing owed, an amount owed or an amount paid ahead"
AMOUNT = "Enter an amount between £0.01 and £1,000,000"
CHOOSE_RECEIVED = "Enter the date the payment was received"
CHOOSE_METHOD = "Choose how it was paid"
REFERENCE_LENGTH = "Enter up to 100 characters"
CHOOSE_ADJUSTMENT = "Choose a credit or an extra charge"
CHOOSE_DATE = "Choose a date"
GIVE_NOTE = "Give a reason for the adjustment"
NOTE_LENGTH = "Enter up to 500 characters"
GIVE_REASON = "Give a reason"
RELOAD = "Reload the page and try again"
SETUP_CHANGED = "Tracking setup changed"
SYSTEM = "System"


async def _audit(ctx: Ctx, action: str, target_id: UUID, **metadata: object) -> None:
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action=action,
        outcome="allowed",
        target_type=TENANCY if action.startswith("rent.setup") else "rent_entry",
        target_id=str(target_id),
        metadata=dict(metadata) or None,
    )


@dataclass(frozen=True)
class _Locked:
    tenancy: repo.TenancyFacts
    account: repo.AccountRow | None


async def _lock(ctx: Ctx, tenancy_id: UUID, *, exclusive: bool = False) -> _Locked:
    """Property (share), tenancy (share; update for the setup, so two setups of one tenancy
    run one after the other), rent account (update); everything re-read under the locks."""
    found = await repo.tenancy_facts(ctx.db, tenancy_id)
    if found is None:
        raise NotFound(f"{TENANCY} not found")
    await repo.lock_property(ctx.db, found.property_id)
    tenancy = await repo.tenancy_facts(ctx.db, tenancy_id, lock="update" if exclusive else "share")
    if tenancy is None:  # pragma: no cover - tenancies are never deleted once active
        raise NotFound(f"{TENANCY} not found")
    account = await repo.get_account(ctx.db, tenancy_id, for_update=True)
    return _Locked(tenancy, account)


def _tracked(locked: _Locked) -> repo.AccountRow:
    if locked.account is None:
        raise Conflict(SET_UP_FIRST)
    if locked.account.purged:
        raise Conflict(PURGED)
    return locked.account


def _amount(field: str, value: int | None) -> int:
    if value is None or not 1 <= value <= MAX_AMOUNT_PENCE:
        raise invalid(field, AMOUNT, value)
    return value


def _request_key(value: UUID | None) -> UUID:
    if value is None:
        raise invalid("request_key", RELOAD, None)
    return value


# ---- Setup -------------------------------------------------------------------------------


def _check_setup(body: RentSetupIn, tenancy: repo.TenancyFacts, today: date) -> tuple[date, int]:
    """The first due date and the opening amount in pence (0 for nothing owed); raises the
    spec's 422s."""
    first = body.first_due_on
    if first is None:
        raise invalid("first_due_on", CHOOSE_FIRST_DUE, None)
    if first < tenancy.start_date:
        raise invalid("first_due_on", FIRST_DUE_BEFORE_START, first.isoformat())
    if tenancy.ended_on is not None and first > tenancy.ended_on:
        raise invalid("first_due_on", FIRST_DUE_AFTER_END, first.isoformat())
    if first > today + timedelta(days=SETUP_AHEAD_DAYS):
        raise invalid("first_due_on", FIRST_DUE_TOO_FAR, first.isoformat())
    if body.opening not in ("none", "owed", "credit"):
        raise invalid("opening", CHOOSE_OPENING, body.opening)
    if body.opening == "none":
        return first, 0
    return first, _amount("opening_pence", body.opening_pence)


async def set_up(ctx: Ctx, tenancy_id: UUID, body: RentSetupIn) -> None:
    """Start tracking, or change the setup while no payment has ever been recorded: the old
    charges and opening balance are reversed and charges start again from the new date."""
    await require_resource(ctx, TENANCY, tenancy_id)
    locked = await _lock(ctx, tenancy_id, exclusive=True)
    tenancy, account = locked.tenancy, locked.account
    if tenancy.status not in TRACKABLE_STATUSES:
        raise Conflict(NOT_TRACKABLE)
    today = london_today()
    first, opening_pence = _check_setup(body, tenancy, today)
    if account is None:
        await repo.insert_account(
            ctx.db,
            agency_id=ctx.agency_id,
            tenancy_id=tenancy_id,
            first_due_on=first,
            actor=ctx.user_id,
        )
        action, reversed_count = "rent.setup", 0
    else:
        if account.purged:
            raise Conflict(PURGED)
        if await repo.ever_paid(ctx.db, tenancy_id):
            raise Conflict(SETUP_LOCKED)
        reversed_count = await repo.reverse_setup(
            ctx.db, tenancy_id, actor=ctx.user_id, reason=SETUP_CHANGED
        )
        await repo.restart_account(ctx.db, tenancy_id, first)
        action = "rent.setup_change"
    if opening_pence:
        # Owed (or paid ahead) before the first tracked due date, so it is due already.
        await repo.insert_entry(
            ctx.db,
            {
                "agency_id": ctx.agency_id,
                "tenancy_id": tenancy_id,
                "kind": "opening_owed" if body.opening == "owed" else "opening_credit",
                "amount_pence": opening_pence,
                "effective_on": min(first, today) - timedelta(days=1),
                "created_by": ctx.user_id,
            },
        )
    created = await create_charges(
        ctx.db,
        agency_id=ctx.agency_id,
        tenancy_id=tenancy_id,
        first_due_on=first,
        charged_through=None,
        frequency=tenancy.rent_frequency,
        amount_pence=tenancy.rent_pence,
        through=charge_limit(today, tenancy.status, tenancy.ended_on),
    )
    await _audit(
        ctx,
        action,
        tenancy_id,
        first_due_on=first.isoformat(),
        opening=body.opening,
        opening_pence=opening_pence,
        charges_created=created,
        entries_reversed=reversed_count,
    )


# ---- Payments, adjustments and reversals --------------------------------------------------


async def record_payment(ctx: Ctx, tenancy_id: UUID, body: PaymentIn) -> UUID:
    await require_resource(ctx, TENANCY, tenancy_id)
    key = _request_key(body.request_key)
    amount = _amount("amount_pence", body.amount_pence)
    if body.received_on is None:
        raise invalid("received_on", CHOOSE_RECEIVED, None)
    if body.received_on > london_today():
        raise invalid("received_on", FUTURE_PAYMENT, body.received_on.isoformat())
    if body.method not in METHODS:
        raise invalid("method", CHOOSE_METHOD, body.method)
    reference = body.reference.strip()
    if len(reference) > MAX_REFERENCE:
        raise invalid("reference", REFERENCE_LENGTH, None)
    locked = await _lock(ctx, tenancy_id)
    _tracked(locked)
    # Checked under the account lock: a double click or a retry waits here, then is refused.
    if await repo.key_used(ctx.db, tenancy_id, key):
        raise Conflict(PAYMENT_TWICE)
    number = await next_reference(ctx.db, ctx.agency_id, "receipt")
    entry_id = await repo.insert_entry(
        ctx.db,
        {
            "agency_id": ctx.agency_id,
            "tenancy_id": tenancy_id,
            "kind": "payment",
            "amount_pence": amount,
            "effective_on": body.received_on,
            "method": body.method,
            "reference": reference,
            "receipt_number": number,
            "request_key": key,
            "created_by": ctx.user_id,
        },
    )
    await _audit(
        ctx, "rent.entry", entry_id, tenancy_id=str(tenancy_id), kind="payment", amount_pence=amount
    )
    return entry_id


async def record_adjustment(ctx: Ctx, tenancy_id: UUID, body: AdjustmentIn) -> UUID:
    """A credit, or an extra charge (`debit`), always with a reason (spec 4.1: no automatic
    part-period rent)."""
    await require_resource(ctx, TENANCY, tenancy_id)
    key = _request_key(body.request_key)
    if body.kind not in ADJUSTMENT_KINDS:
        raise invalid("kind", CHOOSE_ADJUSTMENT, body.kind)
    amount = _amount("amount_pence", body.amount_pence)
    if body.effective_on is None:
        raise invalid("effective_on", CHOOSE_DATE, None)
    note = body.note.strip()
    if not note:
        raise invalid("note", GIVE_NOTE, None)
    if len(note) > MAX_NOTE:
        raise invalid("note", NOTE_LENGTH, None)
    locked = await _lock(ctx, tenancy_id)
    _tracked(locked)
    if await repo.key_used(ctx.db, tenancy_id, key):
        raise Conflict(ADJUSTMENT_TWICE)
    entry_id = await repo.insert_entry(
        ctx.db,
        {
            "agency_id": ctx.agency_id,
            "tenancy_id": tenancy_id,
            "kind": body.kind,
            "amount_pence": amount,
            "effective_on": body.effective_on,
            "note": note,
            "request_key": key,
            "created_by": ctx.user_id,
        },
    )
    await _audit(
        ctx, "rent.entry", entry_id, tenancy_id=str(tenancy_id), kind=body.kind, amount_pence=amount
    )
    return entry_id


async def _visible_entry(ctx: Ctx, entry_id: UUID, thing: str) -> repo.EntryRow:
    """The entry when the caller can see its tenancy; 404 naming `thing` otherwise."""
    row = await repo.get_entry(ctx.db, entry_id)
    if row is None:
        raise NotFound(f"{thing} not found")
    try:
        await require_resource(ctx, TENANCY, row.tenancy_id)
    except NotFound:
        raise NotFound(f"{thing} not found") from None
    return row


async def reverse(ctx: Ctx, entry_id: UUID, body: ReverseIn) -> None:
    reason = body.reason.strip()
    found = await _visible_entry(ctx, entry_id, "entry")
    if not reason:
        raise invalid("reason", GIVE_REASON, None)
    if len(reason) > MAX_NOTE:
        raise invalid("reason", NOTE_LENGTH, None)
    _tracked(await _lock(ctx, found.tenancy_id))
    entry = await repo.get_entry(ctx.db, entry_id)  # re-read under the account lock
    if entry is None:  # pragma: no cover - entries are never deleted
        raise NotFound("entry not found")
    if entry.reversed_at is not None:
        raise Conflict(ALREADY_REVERSED)
    await repo.reverse_entry(ctx.db, entry_id, actor=ctx.user_id, reason=reason)
    await _audit(
        ctx,
        "rent.reverse",
        entry_id,
        tenancy_id=str(entry.tenancy_id),
        kind=entry.kind,
        amount_pence=entry.amount_pence,
    )


# ---- Reading -------------------------------------------------------------------------------


def _ledger(rows: list[repo.EntryRow]) -> list[LedgerEntry]:
    return [
        LedgerEntry(
            r.id, r.kind, r.amount_pence, r.effective_on, r.created_at, r.reversed_at is not None
        )
        for r in rows
    ]


async def get_account(ctx: Ctx, tenancy_id: UUID) -> RentAccountOut:
    await require_resource(ctx, TENANCY, tenancy_id)
    tenancy = await repo.tenancy_facts(ctx.db, tenancy_id)
    if tenancy is None:  # pragma: no cover - the resolver just saw it
        raise NotFound(f"{TENANCY} not found")
    account = await repo.get_account(ctx.db, tenancy_id)
    today = london_today()
    manage = ctx.has("rent.manage")
    trackable = tenancy.status in TRACKABLE_STATUSES
    if account is None:
        return RentAccountOut(
            tenancy_id=tenancy_id,
            tenancy_status=tenancy.status,
            tracked=False,
            purged=False,
            rent_pence=tenancy.rent_pence,
            rent_frequency=tenancy.rent_frequency,
            first_due_on=None,
            opening=None,
            balance_pence=None,
            arrears_pence=None,
            next_due_on=None,
            next_due_pence=None,
            today=today,
            can_set_up=manage and trackable,
            can_change_setup=False,
            can_record=False,
        )
    rows = await repo.entries(ctx.db, tenancy_id)
    figures = totals(_ledger(rows), today)
    live = [r for r in rows if r.reversed_at is None]
    opening = next((r for r in live if r.kind in OPENING_KINDS), None)
    upcoming = [r for r in live if r.kind == "charge" and r.effective_on >= today]
    next_charge = min(upcoming, key=lambda r: r.effective_on) if upcoming else None
    writable = manage and not account.purged
    return RentAccountOut(
        tenancy_id=tenancy_id,
        tenancy_status=tenancy.status,
        tracked=True,
        purged=account.purged,
        rent_pence=tenancy.rent_pence,
        rent_frequency=tenancy.rent_frequency,
        first_due_on=account.first_due_on,
        opening=(
            OpeningOut(
                kind="owed" if opening.kind == "opening_owed" else "credit",
                amount_pence=opening.amount_pence,
            )
            if opening
            else None
        ),
        balance_pence=figures.balance_pence,
        arrears_pence=figures.arrears_pence,
        next_due_on=next_charge.effective_on if next_charge else None,
        next_due_pence=next_charge.amount_pence if next_charge else None,
        today=today,
        can_set_up=False,
        can_change_setup=writable and trackable and not await repo.ever_paid(ctx.db, tenancy_id),
        can_record=writable,
    )


class _Names:
    """Who recorded and reversed entries: names, except for tenants, who see the managing
    side's label (as on issues and inspections); "System" for charges."""

    def __init__(self, ctx: Ctx, names: dict[UUID, str]) -> None:
        self._ctx = ctx
        self._names = names
        self._labels = ctx.role_key == "tenant"

    def of(self, user_id: UUID | None) -> str:
        if user_id is None:
            return SYSTEM
        return managing_label(self._ctx) if self._labels else self._names.get(user_id, "")


async def _names(ctx: Ctx, rows: list[repo.EntryRow]) -> _Names:
    ids = {u for r in rows for u in (r.created_by, r.reversed_by) if u is not None}
    return _Names(ctx, await repo.user_names(ctx.db, ids))


def _entry_out(
    ctx: Ctx, row: repo.EntryRow, states: dict[UUID, ChargeState], names: _Names
) -> RentEntryOut:
    state = states.get(row.id)
    return RentEntryOut(
        id=row.id,
        tenancy_id=row.tenancy_id,
        kind=row.kind,
        amount_pence=row.amount_pence,
        effective_on=row.effective_on,
        method=row.method,
        reference=row.reference,
        note=row.note,
        receipt_number=(
            format_reference("receipt", row.receipt_number) if row.receipt_number else None
        ),
        recorded_by=names.of(row.created_by),
        recorded_at=row.created_at,
        reversed=row.reversed_at is not None,
        reversed_at=row.reversed_at,
        reversed_by=names.of(row.reversed_by) if row.reversed_by else None,
        reversal_reason=row.reversal_reason,
        status=state.status if state else None,
        outstanding_pence=state.outstanding_pence if state else None,
        can_reverse=(ctx.has("rent.manage") and row.reversed_at is None and row.purged_at is None),
    )


def _sort_key(row: repo.EntryRow) -> tuple[date, datetime, UUID]:
    return (row.effective_on, row.created_at, row.id)


def _encode(row: repo.EntryRow) -> str:
    raw = json.dumps([row.effective_on.isoformat(), row.created_at.isoformat(), str(row.id)])
    return base64.urlsafe_b64encode(raw.encode()).decode()


def _decode(cursor: str) -> tuple[date, datetime, UUID]:
    try:
        day, at, id_ = json.loads(base64.urlsafe_b64decode(cursor.encode()))
        return date.fromisoformat(day), datetime.fromisoformat(at), UUID(id_)
    except (ValueError, TypeError) as exc:
        raise BadRequest("invalid cursor") from exc


async def list_entries(
    ctx: Ctx, tenancy_id: UUID, *, limit: int, cursor: str | None
) -> Page[RentEntryOut]:
    """The ledger, newest first. States are worked out over every entry of the tenancy, never
    over one page."""
    await require_resource(ctx, TENANCY, tenancy_id)
    after = _decode(cursor) if cursor else None
    rows = await repo.entries(ctx.db, tenancy_id)
    states = allocate(_ledger(rows), london_today())
    newest = sorted(rows, key=_sort_key, reverse=True)
    if after is not None:
        newest = [r for r in newest if _sort_key(r) < after]
    page, more = newest[:limit], len(newest) > limit
    names = await _names(ctx, page)
    return Page[RentEntryOut](
        items=[_entry_out(ctx, r, states, names) for r in page],
        next_cursor=_encode(page[-1]) if more else None,
    )


async def entry_out(ctx: Ctx, entry_id: UUID) -> RentEntryOut:
    row = await _visible_entry(ctx, entry_id, "entry")
    rows = await repo.entries(ctx.db, row.tenancy_id)
    states = allocate(_ledger(rows), london_today())
    return _entry_out(ctx, row, states, await _names(ctx, [row]))


async def receipt(ctx: Ctx, entry_id: UUID) -> ReceiptOut:
    row = await _visible_entry(ctx, entry_id, "receipt")
    if row.kind != "payment" or row.receipt_number is None or row.method is None:
        raise NotFound("receipt not found")
    tenancy = await repo.tenancy_facts(ctx.db, row.tenancy_id)
    prop = await property_repo.get_property(ctx.db, tenancy.property_id) if tenancy else None
    if prop is None:  # pragma: no cover - properties are archived, never deleted
        raise NotFound("receipt not found")
    tenants = await tenancy_repo.list_tenants(ctx.db, row.tenancy_id)
    names = await _names(ctx, [row])
    return ReceiptOut(
        id=row.id,
        tenancy_id=row.tenancy_id,
        number=format_reference("receipt", row.receipt_number),
        received_on=row.effective_on,
        amount_pence=row.amount_pence,
        method=row.method,
        reference=row.reference,
        property_address=one_line_address(
            prop.address_line1, prop.address_line2, prop.town, prop.postcode
        ),
        tenant_names=[
            display_name(t.user_full_name or t.invite_full_name, erased=t.erased) for t in tenants
        ],
        workspace_name=ctx.agency_name,
        recorded_by=names.of(row.created_by),
        recorded_at=row.created_at,
        cancelled=row.reversed_at is not None,
        cancelled_at=row.reversed_at,
    )


async def list_rent(
    ctx: Ctx, *, filter_: str, property_id: UUID | None, limit: int, cursor: str | None
) -> Page[RentRowOut]:
    rows = await repo.list_rows(
        ctx.db,
        visible=visible_ids(ctx, TENANCY),
        today=london_today(),
        filter_=filter_,
        property_id=property_id,
        limit=limit + 1,
        after=decode_id_cursor(cursor) if cursor else None,
    )
    more = len(rows) > limit
    rows = rows[:limit]
    return Page[RentRowOut](
        items=[
            RentRowOut(
                id=r.id,
                property_id=r.property_id,
                address=r.address,
                lead_tenant_name=r.lead_tenant_name,
                tenancy_status=r.status,
                tracked=r.tracked,
                rent_pence=r.rent_pence,
                rent_frequency=r.rent_frequency,
                next_due_on=r.next_due_on if r.tracked else None,
                balance_pence=int(r.balance_pence) if r.tracked else None,
                arrears_pence=int(r.arrears_pence) if r.tracked else None,
            )
            for r in rows
        ],
        next_cursor=encode_cursor(rows[-1].created_at, str(rows[-1].id)) if more else None,
    )


async def summary(ctx: Ctx) -> RentSummaryOut:
    today = london_today()
    f = await repo.month_figures(ctx.db, visible=visible_ids(ctx, TENANCY), today=today)
    return RentSummaryOut(
        month_start=today.replace(day=1),
        expected_pence=f.expected_pence,
        received_pence=f.received_pence,
        outstanding_pence=f.outstanding_pence,
        tracked=f.tracked,
        untracked=f.untracked,
    )
````

Diff for `backend/app/tenancies/service.py`:

````diff
diff --git a/backend/app/tenancies/service.py b/backend/app/tenancies/service.py
index f80fd11..fad223a 100644
--- a/backend/app/tenancies/service.py
+++ b/backend/app/tenancies/service.py
@@ -22,6 +22,7 @@ from app.marketplace.sync import sync_marketplace_listing
 from app.properties import repository as property_repo
 from app.properties.address import one_line_address
 from app.properties.service import get_property_for_update
+from app.rent.charges import reverse_after_end
 from app.tenancies import repository as repo
 from app.tenancies.schemas import (
     TenancyEndIn,
@@ -370,6 +371,22 @@ async def end(ctx: Ctx, tenancy_id: UUID, body: TenancyEndIn) -> None:
     if body.ended_on < row.start_date:
         raise BadRequest("The end date cannot be before the tenancy started")
     await repo.mark_ended(ctx.db, tenancy_id, body.ended_on, body.end_reason)
+    # Rent (spec 6a, 4.1): charges due after the end date are reversed, with the property and
+    # the tenancy still locked (lock order: property, tenancy, rent account).
+    reversed_charges = await reverse_after_end(
+        ctx.db, tenancy_id=tenancy_id, ended_on=body.ended_on, actor=ctx.user_id
+    )
+    if reversed_charges:
+        await audit(
+            ctx.db,
+            agency_id=ctx.agency_id,
+            actor_user_id=ctx.user_id,
+            action="rent.end_reversal",
+            outcome="allowed",
+            target_type=KIND,
+            target_id=str(tenancy_id),
+            metadata={"charges_reversed": reversed_charges},
+        )
     removed: list[str] = []
     for t in await repo.list_tenants(ctx.db, tenancy_id):
         if t.user_id is None:  # pragma: no cover - activation links every invite row
````

- [ ] **Step 4: Run the gate**

````bash
cd backend
uv run ruff check . && uv run ruff format --check . && uv run mypy app
uv run pytest -q --deselect tests/integration/test_deps.py::test_rotated_token_is_saved_even_if_the_request_is_cancelled
````

Expected: ruff and mypy clean; the full suite passes, including `test_tenancies_api.py` (the `tenancy.end` metadata is unchanged) and the whole isolation matrix.

- [ ] **Step 5: Commit**

````bash
git add backend
git commit -m "feat(rent): rent tracking API with setup, payments, adjustments, reversals and receipts" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
````

### Task B-4: Daily charges, retention, erase notice and regenerated client types

The family `rent` joins the daily `purge-applications` job after `inspections` (no infrastructure change), one transaction
per workspace. It first creates the charges due up to 35 days ahead for tracked tenancies that are active, or ended with
charges still to create up to their end date; each tenancy is locked in the house order and re-read under the locks, and
`charged_through` keeps a charge reversed by hand from being created again. It then blanks the references, notes and
reversal reasons of rent records whose tenancy ended before the cutoff and that have no entry recorded or reversed since,
locking the account and checking the rule again in the locking query, and keeps rows, amounts and dates. Counts only go
into the audit (`rent.charges`, `rent.purge`) and the job output (`rent_charges_created`, `rent_accounts_purged`). The erase
notice gains the rent line, and the client types are regenerated for every schema change of B-3 and B-4.

**Files:**

- Modify: `backend/app/cli.py`
- Modify: `backend/app/core/config.py`
- Modify: `backend/app/people/erasure.py`
- Modify: `backend/app/people/repository.py`
- Create: `backend/app/rent/daily.py`
- Modify: `backend/tests/integration/test_marketplace_reports.py`
- Create: `backend/tests/integration/test_rent_job.py`
- Modify: `backend/tests/integration/test_retention.py`
- Regenerate: `frontend/openapi.json` (Step 4 command, never by hand)
- Regenerate: `frontend/src/api/schema.d.ts` (Step 4 command, never by hand)
- Regenerate: `public-site/src/api/schema.d.ts` (Step 4 command, never by hand)

**Interfaces:**

- Consumes: B-3's `charge_limit`, `create_charges` and repository; `app.core.maintenance.each_agency`, `raise_if_failed`;
  `app.cases.retention._cutoff`, `_audit_counts`, `years_after`; `app.core.db.set_db_scope`.
- Produces: `app.rent.daily`: `RentJob(charges_created, accounts_purged)`,
  `async charge_tenancy(db, agency_id: UUID, tenancy_id: UUID, *, today: date) -> int`,
  `async rent_agency(db, agency_id: UUID, *, now: datetime, years: int) -> RentJob`,
  `async run_rent(engine, *, years: int, now: datetime | None = None) -> RentJob`.
- Produces: `Settings.rent_retention_years: int = 6` (`PP_RENT_RETENTION_YEARS`, 1 to 50).
- Produces: `app.people.repository.KeptRent(tenancy_status, ended_on, last_entry_at)`, `kept_rent(db, user_id) -> list[KeptRent]`;
  `app.people.erasure.rent_kept_until(kept: KeptRent, settings: Settings) -> date | None`.
- Produces: the job output keys `rent_charges_created` and `rent_accounts_purged`.

- [ ] **Step 1: Write the tests**

Diff for `backend/tests/integration/test_marketplace_reports.py`:

````diff
diff --git a/backend/tests/integration/test_marketplace_reports.py b/backend/tests/integration/test_marketplace_reports.py
index e58781b..b412997 100644
--- a/backend/tests/integration/test_marketplace_reports.py
+++ b/backend/tests/integration/test_marketplace_reports.py
@@ -235,6 +235,8 @@ async def test_the_daily_purge_command_also_purges_reports(
         "staged_evidence_purged",
         "inspections_purged",
         "unused_inspection_files_purged",
+        "rent_charges_created",
+        "rent_accounts_purged",
         "report_ip_hashes_cleared",
         "reports_deleted",
     }
````

New file `backend/tests/integration/test_rent_job.py`:

````python
import asyncio
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.config import Settings
from app.people.erasure import erase_notice, rent_kept_until
from app.people.repository import KeptRent
from app.rent import daily
from app.rent.daily import run_rent
from app.rent.schedule import due_dates
from app.viewings.rules import london_today
from tests.factories import (
    add_tenancy_tenant,
    audit_rows,
    create_agency,
    create_membership,
    create_property,
    create_rent_account,
    create_rent_entry,
    create_tenancy,
    create_user,
)
from tests.integration.test_messages_erasure_retention import _one

pytestmark = pytest.mark.integration
NOW = datetime.now(UTC)
TODAY = london_today(NOW)
HORIZON = TODAY + timedelta(days=35)
LONG_AGO = NOW - timedelta(days=3 * 366)  # with years=2, anything older has expired


async def _people(engine: AsyncEngine) -> dict[str, Any]:
    agency = await create_agency(engine)
    tenant = await create_user(engine, sub=f"sub-{uuid4()}", full_name="Tess Tenant")
    await create_membership(engine, agency, tenant, "tenant")
    staff = await create_user(engine, sub=f"sub-{uuid4()}")
    await create_membership(engine, agency, staff, "agency_staff")
    return {"agency": agency, "tenant": tenant, "staff": staff}


async def _tracked(
    engine: AsyncEngine, p: dict[str, Any], *, status: str, start: date, first: date, **kw: Any
) -> UUID:
    prop = await create_property(engine, p["agency"])
    tenancy = await create_tenancy(engine, p["agency"], prop, status=status, start_date=start)
    await add_tenancy_tenant(engine, p["agency"], tenancy, user_id=p["tenant"], is_lead=True)
    await create_rent_account(engine, p["agency"], tenancy, p["staff"], first_due_on=first, **kw)
    return tenancy


async def _charges(engine: AsyncEngine, agency: UUID, tenancy: UUID) -> list[date]:
    rows = await _one(
        engine,
        agency,
        "SELECT effective_on FROM rent_entries WHERE tenancy_id = :t AND kind = 'charge' "
        "AND reversed_at IS NULL ORDER BY effective_on",
        t=tenancy,
    )
    return [r[0] for r in rows]


async def test_the_job_creates_due_charges_once_and_stops_at_the_end_date(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    p = await _people(migrator_engine)
    a = p["agency"]
    first = TODAY - timedelta(days=60)
    active = await _tracked(migrator_engine, p, status="active", start=first, first=first)
    # Ended in ten days' time (notice given): charges run up to the end date only.
    ending = await _tracked(migrator_engine, p, status="active", start=first, first=first)
    await _one(
        migrator_engine,
        a,
        "UPDATE tenancies SET status = 'ended', ended_on = :e, end_reason = 'other' "
        "WHERE id = :t RETURNING id",
        e=TODAY + timedelta(days=10),
        t=ending,
    )
    await run_rent(app_engine, years=6, now=NOW)
    expected = due_dates(first, "monthly", after=None, through=HORIZON)
    assert await _charges(migrator_engine, a, active) == expected
    assert await _charges(migrator_engine, a, ending) == [
        d for d in expected if d <= TODAY + timedelta(days=10)
    ]
    [row] = await audit_rows(migrator_engine, a, "rent.charges")
    assert row["metadata"]["tenancies"] == 2

    await run_rent(app_engine, years=6, now=NOW)  # idempotent
    assert await _charges(migrator_engine, a, active) == expected
    assert len(await audit_rows(migrator_engine, a, "rent.charges")) == 1


async def test_a_charge_reversed_by_hand_is_not_created_again(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    p = await _people(migrator_engine)
    a = p["agency"]
    tenancy = await _tracked(migrator_engine, p, status="active", start=TODAY, first=TODAY)
    await run_rent(app_engine, years=6, now=NOW)
    await _one(
        migrator_engine,
        a,
        "UPDATE rent_entries SET reversed_at = now(), reversed_by = :s, "
        "reversal_reason = 'Rent holiday' WHERE tenancy_id = :t AND effective_on = :d "
        "RETURNING id",
        s=p["staff"],
        t=tenancy,
        d=TODAY,
    )
    await run_rent(app_engine, years=6, now=NOW)
    assert TODAY not in await _charges(migrator_engine, a, tenancy)


async def test_an_account_purged_meanwhile_gets_no_charges(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The candidate list is read before the locks: an account purged by then (frozen by its
    guard) is left alone instead of failing the agency."""
    p = await _people(migrator_engine)
    a = p["agency"]
    tenancy = await _tracked(migrator_engine, p, status="active", start=TODAY, first=TODAY)
    await _one(
        migrator_engine,
        a,
        "UPDATE rent_accounts SET purged_at = now() WHERE tenancy_id = :t RETURNING tenancy_id",
        t=tenancy,
    )

    async def stale(db: Any, today: date) -> list[UUID]:
        return [tenancy]

    monkeypatch.setattr(daily, "_chargeable", stale)
    # No exception: a guard violation would fail the agency and raise PurgeIncomplete.
    await run_rent(app_engine, years=6, now=NOW)
    assert await _charges(migrator_engine, a, tenancy) == []


async def test_the_purge_blanks_text_of_expired_accounts_and_keeps_amounts(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    p = await _people(migrator_engine)
    a = p["agency"]
    old = LONG_AGO.date()
    expired = await _tracked(
        migrator_engine, p, status="ended", start=old, first=old, charged_through=old
    )
    await create_rent_entry(
        migrator_engine, a, expired, None, kind="charge", effective_on=old, created_at=LONG_AGO
    )
    await create_rent_entry(
        migrator_engine,
        a,
        expired,
        p["staff"],
        reference="BACS 77",
        effective_on=old,
        created_at=LONG_AGO,
    )
    await create_rent_entry(
        migrator_engine,
        a,
        expired,
        p["staff"],
        kind="credit",
        note="Goodwill",
        effective_on=old,
        created_at=LONG_AGO,
        reversed_at=LONG_AGO,
    )
    # Same age, but a payment was reversed recently: kept.
    touched = await _tracked(
        migrator_engine, p, status="ended", start=old, first=old, charged_through=old
    )
    await create_rent_entry(
        migrator_engine,
        a,
        touched,
        p["staff"],
        effective_on=old,
        created_at=LONG_AGO,
        reversed_at=NOW - timedelta(days=5),
    )
    active = await _tracked(migrator_engine, p, status="active", start=old, first=old)

    result = await run_rent(app_engine, years=2, now=NOW)
    assert result.accounts_purged >= 1
    rows = await _one(
        migrator_engine,
        a,
        "SELECT kind, amount_pence, reference, note, reversal_reason, purged_at IS NOT NULL "
        "FROM rent_entries WHERE tenancy_id = :t ORDER BY kind",
        t=expired,
    )
    assert rows == [
        ("charge", 185000, "", "", "", True),
        ("credit", 185000, "", "", "", True),
        ("payment", 185000, "", "", "", True),
    ]
    purged = await _one(
        migrator_engine,
        a,
        "SELECT tenancy_id FROM rent_accounts WHERE purged_at IS NOT NULL AND tenancy_id IN "
        "(:e, :t, :a)",
        e=expired,
        t=touched,
        a=active,
    )
    assert purged == [(expired,)]
    [audit] = await audit_rows(migrator_engine, a, "rent.purge")
    assert audit["metadata"] == {"accounts_purged": 1, "entries_blanked": 3}
    await run_rent(app_engine, years=2, now=NOW)
    assert len(await audit_rows(migrator_engine, a, "rent.purge")) == 1


async def test_an_account_no_longer_expired_is_skipped_under_the_lock(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    p = await _people(migrator_engine)
    a = p["agency"]
    old = LONG_AGO.date()
    tenancy = await _tracked(
        migrator_engine, p, status="ended", start=old, first=old, charged_through=old
    )
    await create_rent_entry(migrator_engine, a, tenancy, p["staff"], effective_on=old)  # today

    async def stale(db: Any, cutoff: datetime) -> list[UUID]:
        return [tenancy]

    monkeypatch.setattr(daily, "_expired", stale)
    await run_rent(app_engine, years=2, now=NOW)
    assert await audit_rows(migrator_engine, a, "rent.purge") == []


async def test_the_erase_notice_names_when_rent_references_go(
    migrator_engine: AsyncEngine, settings: Settings
) -> None:
    p = await _people(migrator_engine)
    a = p["agency"]
    tenancy = await _tracked(
        migrator_engine,
        p,
        status="ended",
        start=date(2026, 3, 1),
        first=date(2026, 3, 1),
        charged_through=date(2026, 3, 1),
    )
    await create_rent_entry(
        migrator_engine,
        a,
        tenancy,
        p["staff"],
        effective_on=date(2026, 3, 1),
        created_at=datetime(2026, 3, 2, 9, tzinfo=UTC),
    )
    async with migrator_engine.connect() as conn:
        async with AsyncSession(bind=conn) as db:
            await db.execute(text("SELECT set_config('app.agency_id', :a, false)"), {"a": str(a)})
            notice = await erase_notice(db, p["tenant"], settings)
    assert notice is not None
    assert (
        "Rent records of their tenancy are kept until 2 March 2032, then their references "
        "and notes are removed" in notice
    )


def test_rent_retention_dates(settings: Settings) -> None:
    def until(**kw: Any) -> date | None:
        values: dict[str, Any] = {
            "tenancy_status": "ended",
            "ended_on": date(2027, 5, 1),
            "last_entry_at": datetime(2027, 4, 1, tzinfo=UTC),
        }
        return rent_kept_until(KeptRent(**(values | kw)), settings)

    assert until() == date(2033, 5, 1)  # the end comes after the last entry
    assert until(last_entry_at=datetime(2027, 8, 1, tzinfo=UTC)) == date(2033, 8, 1)
    assert until(last_entry_at=None) == date(2033, 5, 1)
    assert until(tenancy_status="active", ended_on=None) is None
    assert until(ended_on=date(2028, 2, 29), last_entry_at=None) == date(2034, 2, 28)


async def test_the_job_and_a_manual_reversal_at_once_create_no_duplicate(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    """The job waits on the rent account lock a write holds, then re-reads the account."""
    p = await _people(migrator_engine)
    a = p["agency"]
    tenancy = await _tracked(migrator_engine, p, status="active", start=TODAY, first=TODAY)
    async with app_engine.connect() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, false)"), {"a": str(a)})
        await conn.execute(
            text("SELECT tenancy_id FROM rent_accounts WHERE tenancy_id = :t FOR UPDATE"),
            {"t": tenancy},
        )
        job = asyncio.create_task(run_rent(app_engine, years=6, now=NOW))
        await asyncio.sleep(0.3)
        assert not job.done()  # waiting for the account
        await conn.execute(
            text("UPDATE rent_accounts SET charged_through = :d WHERE tenancy_id = :t"),
            {"d": HORIZON, "t": tenancy},
        )
        await conn.commit()
    await job
    assert await _charges(migrator_engine, a, tenancy) == []  # re-read: nothing was due
````

Diff for `backend/tests/integration/test_retention.py`:

````diff
diff --git a/backend/tests/integration/test_retention.py b/backend/tests/integration/test_retention.py
index bcc13d1..5dab2d8 100644
--- a/backend/tests/integration/test_retention.py
+++ b/backend/tests/integration/test_retention.py
@@ -242,6 +242,8 @@ async def test_cli_purge_applications_runs_as_app_user(
         "staged_evidence_purged": 0,
         "inspections_purged": 0,
         "unused_inspection_files_purged": 0,
+        "rent_charges_created": 0,
+        "rent_accounts_purged": 0,
         "report_ip_hashes_cleared": 0,
         "reports_deleted": 0,
     }
````

- [ ] **Step 2: Run them and see them fail**

````bash
cd backend
uv run pytest -q tests/integration/test_rent_job.py tests/integration/test_retention.py tests/integration/test_marketplace_reports.py
````

Expected: collection stops with `ImportError: cannot import name 'rent_kept_until' from 'app.people.erasure'`. Without `test_rent_job.py`, the two job-output tests fail on the missing `rent_charges_created` and `rent_accounts_purged` keys.

- [ ] **Step 3: Implement**

Diff for `backend/app/cli.py`:

````diff
diff --git a/backend/app/cli.py b/backend/app/cli.py
index 95785a6..a41b1fc 100644
--- a/backend/app/cli.py
+++ b/backend/app/cli.py
@@ -37,6 +37,7 @@ from app.marketplace.sync import rebuild_marketplace
 from app.messages.retention import MessagePurge, purge_messages
 from app.people.erasure import RetryRefused, retry_erasure_disable
 from app.people.retention import purge_applications, purge_viewings
+from app.rent.daily import RentJob, run_rent
 
 log = logging.getLogger(__name__)
 T = TypeVar("T")
@@ -204,6 +205,10 @@ async def _purge(settings: Settings, engine: AsyncEngine, documents: DocumentSto
             failed,
             purge_inspections(engine, store, years=settings.inspection_retention_years),
         )
+        # Rent (spec 6a): the day's charges, then the retention blanking.
+        rent = await _family(
+            "rent", RentJob(), failed, run_rent(engine, years=settings.rent_retention_years)
+        )
     print(
         json.dumps(
             {
@@ -219,6 +224,8 @@ async def _purge(settings: Settings, engine: AsyncEngine, documents: DocumentSto
                 "staged_evidence_purged": cases.staged_evidence,
                 "inspections_purged": inspections.inspections,
                 "unused_inspection_files_purged": inspections.unused_files,
+                "rent_charges_created": rent.charges_created,
+                "rent_accounts_purged": rent.accounts_purged,
                 "report_ip_hashes_cleared": reports.ip_hashes_cleared,
                 "reports_deleted": reports.reports_deleted,
             }
````

Diff for `backend/app/core/config.py`:

````diff
diff --git a/backend/app/core/config.py b/backend/app/core/config.py
index 6a7894b..248829e 100644
--- a/backend/app/core/config.py
+++ b/backend/app/core/config.py
@@ -95,6 +95,9 @@ class Settings(BaseSettings):
     inspection_retention_years: int = Field(6, ge=1, le=50)
     inspection_max_files: int = Field(200, ge=1, le=1000)
     inspection_files_per_batch: int = Field(10, ge=1, le=50)
+    # Rent (spec 6a, section 7): references, notes and reasons are blanked this many years after
+    # the later of the tenancy's end and the last entry. Subject to legal advice.
+    rent_retention_years: int = Field(6, ge=1, le=50)
 
     db_pool_size: int = Field(5, ge=1, le=50)
     db_max_overflow: int = Field(5, ge=0, le=50)
````

Diff for `backend/app/people/erasure.py`:

````diff
diff --git a/backend/app/people/erasure.py b/backend/app/people/erasure.py
index 26bef3f..2a5fa00 100644
--- a/backend/app/people/erasure.py
+++ b/backend/app/people/erasure.py
@@ -169,7 +169,8 @@ async def erase_blockers(ctx: Ctx, user: repo.UserRecord) -> list[str]:
 
 async def erase_notice(db: AsyncSession, user_id: UUID, settings: Settings) -> str | None:
     """Why some of the person's data stays after erasure, in plain words (agreements spec
-    section 8, messages spec 10.2, issues and complaints spec 10.2, inspections spec 10.2)."""
+    section 8, messages spec 10.2, issues and complaints spec 10.2, inspections spec 10.2,
+    rent spec section 7)."""
     parts = [
         p
         for p in (
@@ -177,6 +178,7 @@ async def erase_notice(db: AsyncSession, user_id: UUID, settings: Settings) -> s
             await _message_notice(db, user_id, settings),
             await _case_notice(db, user_id, settings),
             await _inspection_notice(db, user_id, settings),
+            await _rent_notice(db, user_id, settings),
         )
         if p
     ]
@@ -285,6 +287,34 @@ async def _inspection_notice(db: AsyncSession, user_id: UUID, settings: Settings
     )
 
 
+def rent_kept_until(kept: repo.KeptRent, settings: Settings) -> date | None:
+    """The last day a tenancy's rent records keep their references and notes (spec 6a,
+    section 7), or None while the tenancy has not ended."""
+    if kept.tenancy_status != "ended" or kept.ended_on is None:
+        return None
+    last = kept.last_entry_at.date() if kept.last_entry_at else kept.ended_on
+    return years_after(max(kept.ended_on, last), settings.rent_retention_years)
+
+
+async def _rent_notice(db: AsyncSession, user_id: UUID, settings: Settings) -> str | None:
+    dates = []
+    for kept in await repo.kept_rent(db, user_id):
+        until = rent_kept_until(kept, settings)
+        if until is None:
+            return (
+                "Rent records of their tenancy are kept until "
+                f"{settings.rent_retention_years} years after the tenancy ends, then their "
+                "references and notes are removed"
+            )
+        dates.append(until)
+    if not dates:
+        return None
+    return (
+        f"Rent records of their tenancy are kept until {_day(max(dates))}, then their "
+        "references and notes are removed"
+    )
+
+
 async def _agreement_notice(db: AsyncSession, user_id: UUID, settings: Settings) -> str | None:
     dates = []
     for k in await repo.kept_agreements(db, user_id):
````

Diff for `backend/app/people/repository.py`:

````diff
diff --git a/backend/app/people/repository.py b/backend/app/people/repository.py
index 4139993..4dbcebe 100644
--- a/backend/app/people/repository.py
+++ b/backend/app/people/repository.py
@@ -18,6 +18,7 @@ from app.issues.models import Issue
 from app.messages.models import Conversation, Message
 from app.properties.address import property_address_expr
 from app.properties.models import Property, PropertyLandlord
+from app.rent.models import RentAccount, RentEntry
 from app.tenancies.models import Tenancy, TenancyTenant
 from app.viewings.models import OPEN_VIEWING_STATUSES, Viewing
 
@@ -214,6 +215,41 @@ async def kept_inspections(db: AsyncSession, user_id: UUID) -> list[KeptInspecti
     return [KeptInspection(t, e, s, at) for t, e, s, at in rows]
 
 
+@dataclass(frozen=True)
+class KeptRent:
+    """A tracked tenancy the person is a tenant of, not yet purged (spec 6a, section 7)."""
+
+    tenancy_status: str
+    ended_on: date | None
+    last_entry_at: datetime | None
+
+
+async def kept_rent(db: AsyncSession, user_id: UUID) -> list[KeptRent]:
+    last_entry = (
+        select(
+            func.max(
+                func.greatest(
+                    RentEntry.created_at,
+                    func.coalesce(RentEntry.reversed_at, RentEntry.created_at),
+                )
+            )
+        )
+        .where(RentEntry.tenancy_id == Tenancy.id)
+        .scalar_subquery()
+    )
+    rows = await db.execute(
+        select(Tenancy.status, Tenancy.ended_on, last_entry)
+        .join(RentAccount, RentAccount.tenancy_id == Tenancy.id)
+        .where(
+            RentAccount.purged_at.is_(None),
+            Tenancy.id.in_(
+                select(TenancyTenant.tenancy_id).where(TenancyTenant.user_id == user_id)
+            ),
+        )
+    )
+    return [KeptRent(s, e, at) for s, e, at in rows]
+
+
 @dataclass(frozen=True)
 class KeptAgreement:
     status: str
````

New file `backend/app/rent/daily.py`:

````python
"""The `rent` family of the daily `purge-applications` job (spec 6a, 4.1 and 7), one
transaction per agency:

1. Charges: for every tracked tenancy that is active, or ended with charges still to create up
   to its end date, create the charges due up to 35 days ahead. Each tenancy is locked in the
   house order (property share, tenancy share, rent account update) and its state re-read
   under the locks, so the job and a payment or a tenancy ending at the same moment never
   clash and a charge is never created twice.
2. Retention: rent records are kept until `rent_retention_years` after the later of the
   tenancy's end and the last entry (recorded or reversed). A purge locks the rent account,
   re-checks the rule, blanks every entry's reference, note and reversal reason, and keeps
   the rows, amounts and dates. Purged accounts are read-only.

Idempotent. Audit rows hold counts only."""

from dataclasses import dataclass
from datetime import UTC, date, datetime
from uuid import UUID

from sqlalchemy import ColumnElement, and_, exists, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.cases.retention import _audit_counts, _cutoff
from app.core.db import set_db_scope
from app.core.maintenance import each_agency, raise_if_failed
from app.rent import repository as repo
from app.rent.charges import charge_limit, create_charges
from app.rent.models import TRACKABLE_STATUSES, RentAccount, RentEntry
from app.tenancies.models import Tenancy
from app.viewings.rules import london_today


@dataclass
class RentJob:
    charges_created: int = 0
    accounts_purged: int = 0

    def add(self, other: "RentJob") -> None:
        self.charges_created += other.charges_created
        self.accounts_purged += other.accounts_purged


async def charge_tenancy(
    db: AsyncSession, agency_id: UUID, tenancy_id: UUID, *, today: date
) -> int:
    """Create the tenancy's due charges with its locks held; 0 when nothing is due or the
    tenancy can no longer be charged."""
    found = await repo.tenancy_facts(db, tenancy_id)
    if found is None:
        return 0
    await repo.lock_property(db, found.property_id)
    tenancy = await repo.tenancy_facts(db, tenancy_id, lock="share")
    account = await repo.get_account(db, tenancy_id, for_update=True)
    if (
        tenancy is None
        or account is None
        or account.purged
        or tenancy.status not in TRACKABLE_STATUSES
    ):
        return 0
    return await create_charges(
        db,
        agency_id=agency_id,
        tenancy_id=tenancy_id,
        first_due_on=account.first_due_on,
        charged_through=account.charged_through,
        frequency=tenancy.rent_frequency,
        amount_pence=tenancy.rent_pence,
        through=charge_limit(today, tenancy.status, tenancy.ended_on),
    )


async def _chargeable(db: AsyncSession, today: date) -> list[UUID]:
    """Tracked tenancies that may have charges to create (re-checked under the locks)."""
    behind = or_(
        RentAccount.charged_through.is_(None),
        RentAccount.charged_through < charge_limit(today, "active", None),
    )
    open_end = or_(
        Tenancy.status == "active",
        and_(
            Tenancy.status == "ended",
            Tenancy.ended_on >= RentAccount.first_due_on,
            or_(
                RentAccount.charged_through.is_(None),
                RentAccount.charged_through < Tenancy.ended_on,
            ),
        ),
    )
    stmt = (
        select(RentAccount.tenancy_id)
        .join(Tenancy, Tenancy.id == RentAccount.tenancy_id)
        .where(RentAccount.purged_at.is_(None), behind, open_end)
        .order_by(RentAccount.tenancy_id)
    )
    return list((await db.execute(stmt)).scalars())


def _is_expired(cutoff: datetime) -> ColumnElement[bool]:
    """The retention rule for one rent account (no join, so it can sit in a locking query)."""
    ended = exists().where(
        Tenancy.id == RentAccount.tenancy_id,
        Tenancy.status == "ended",
        Tenancy.ended_on < cutoff.date(),
    )
    recent = exists().where(
        RentEntry.tenancy_id == RentAccount.tenancy_id,
        func.greatest(
            RentEntry.created_at, func.coalesce(RentEntry.reversed_at, RentEntry.created_at)
        )
        >= cutoff,
    )
    return and_(RentAccount.purged_at.is_(None), ended, ~recent)


async def _expired(db: AsyncSession, cutoff: datetime) -> list[UUID]:
    """Candidates, read before any lock; each is checked again under its lock."""
    stmt = (
        select(RentAccount.tenancy_id).where(_is_expired(cutoff)).order_by(RentAccount.tenancy_id)
    )
    return list((await db.execute(stmt)).scalars())


async def _purge_account(db: AsyncSession, tenancy_id: UUID, cutoff: datetime) -> int | None:
    """Blank one account's entries; None when it no longer meets the rule under the lock."""
    locked = await db.execute(
        select(RentAccount.tenancy_id)
        .where(RentAccount.tenancy_id == tenancy_id, _is_expired(cutoff))
        .with_for_update(of=RentAccount)
    )
    if locked.scalar_one_or_none() is None:
        return None
    blanked = await db.execute(
        update(RentEntry)
        .where(RentEntry.tenancy_id == tenancy_id, RentEntry.purged_at.is_(None))
        .values(reference="", note="", reversal_reason="", purged_at=func.now())
        .returning(RentEntry.id)
    )
    await db.execute(
        update(RentAccount)
        .where(RentAccount.tenancy_id == tenancy_id)
        .values(purged_at=func.now(), updated_at=func.now())
    )
    return len(blanked.all())


async def rent_agency(db: AsyncSession, agency_id: UUID, *, now: datetime, years: int) -> RentJob:
    await set_db_scope(db, agency_id=agency_id)
    today = london_today(now)
    created = 0
    tenancies = 0
    for tenancy_id in await _chargeable(db, today):
        made = await charge_tenancy(db, agency_id, tenancy_id, today=today)
        created += made
        tenancies += 1 if made else 0
    if created:
        await _audit_counts(
            db, agency_id, "rent.charges", charges_created=created, tenancies=tenancies
        )
    cutoff = _cutoff(now, years)
    purged = blanked = 0
    for tenancy_id in await _expired(db, cutoff):
        done = await _purge_account(db, tenancy_id, cutoff)
        if done is not None:
            purged += 1
            blanked += done
    if purged:
        await _audit_counts(
            db, agency_id, "rent.purge", accounts_purged=purged, entries_blanked=blanked
        )
    return RentJob(created, purged)


async def run_rent(engine: AsyncEngine, *, years: int, now: datetime | None = None) -> RentJob:
    """One transaction per agency; returns the totals. Raises `PurgeIncomplete` (after the
    other agencies ran) if any agency failed."""
    moment = now or datetime.now(UTC)

    async def work(db: AsyncSession, agency_id: UUID) -> RentJob:
        return await rent_agency(db, agency_id, now=moment, years=years)

    done, failed = await each_agency(engine, "rent", work)
    total = RentJob()
    for _agency_id, result in done:
        total.add(result)
    raise_if_failed("rent", total, failed)
    return total
````

- [ ] **Step 4: Regenerate the client types**

````bash
export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"
(cd backend && uv run python -m app.cli export-openapi --out ../frontend/openapi.json) && (cd frontend && npm run gen:api) && (cd public-site && npm run gen:api)
````

Expected: `frontend/openapi.json`, `frontend/src/api/schema.d.ts` and `public-site/src/api/schema.d.ts` change; the frontend
schema gains `RentAccountOut`, `RentEntryOut`, `ReceiptOut`, `RentRowOut`, `RentSummaryOut` and the rent paths.

- [ ] **Step 5: Run the gate**

````bash
cd backend
uv run ruff check . && uv run ruff format --check . && uv run mypy app
uv run pytest -q --deselect tests/integration/test_deps.py::test_rotated_token_is_saved_even_if_the_request_is_cancelled
````

Expected: ruff and mypy clean; the full suite passes; `git status` shows the three regenerated files changed and nothing else beyond the files listed.

- [ ] **Step 6: Commit**

````bash
git add backend frontend/openapi.json frontend/src/api/schema.d.ts public-site/src/api/schema.d.ts
git commit -m "feat(rent): daily charges, retention, erase notice and client types" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
````
