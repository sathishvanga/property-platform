import asyncio
import base64
import json
from datetime import date, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.rent.schedule import nth_due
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


async def test_a_crafted_ledger_cursor_is_refused(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _tracked(client, issuer, idp, migrator_engine)
    url = f"/api/v1/tenancies/{w['tenancy']}/rent/entries"
    day, aware, entry = TODAY.isoformat(), f"{TODAY.isoformat()}T00:00:00+00:00", str(uuid4())
    for parts in (
        [day, aware, 5],
        [day, aware, None],
        [day, aware, {}],
        [day, f"{TODAY.isoformat()}T00:00:00", entry],  # no offset
    ):
        cursor = base64.urlsafe_b64encode(json.dumps(parts).encode()).decode()
        r = await client.get(url, headers=w["staff"], params={"cursor": cursor})
        assert (r.status_code, r.json()["detail"]) == (400, "invalid cursor"), parts
    nested = base64.urlsafe_b64encode(b"[" * 12_000).decode()
    r = await client.get(url, headers=w["staff"], params={"cursor": nested})
    assert (r.status_code, r.json()["detail"]) == (400, "invalid cursor")


async def test_control_characters_are_refused_on_the_field(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _tracked(client, issuer, idp, migrator_engine)
    _, paid = await _post(client, w["payments"], w["staff"], payment())
    reverse = f"/api/v1/rent/entries/{paid['id']}/reverse"
    cases: list[tuple[str, str, dict[str, Any]]] = []
    for bad in ("\x00", "\x07", "\x1b", "\x7f"):
        cases += [
            (w["payments"], "reference", payment(reference=f"BACS{bad}42")),
            (w["adjustments"], "note", adjustment(note=f"Boiler{bad}fix")),
            (reverse, "reason", {"reason": f"Bounced{bad}twice"}),
        ]
    # A reference is one line.
    cases += [(w["payments"], "reference", payment(reference=f"A{c}B")) for c in "\n\r\t"]
    for url, field, body in cases:
        r = await client.post(url, headers=w["staff"], json=body)
        assert r.status_code == 422, (body, r.text)
        [error] = r.json()["errors"]
        assert (error["loc"][-1], error["msg"]) == (field, "Remove any control characters")

    text = "Line one\r\nLine two\n\tindented"
    status, out = await _post(client, w["adjustments"], w["staff"], adjustment(note=text))
    assert (status, out["note"]) == (201, text)
    status, out = await _post(client, reverse, w["staff"], {"reason": text})
    assert (status, out["reversal_reason"]) == (200, text)


async def test_payment_and_adjustment_dates_are_bounded(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    """Payments and adjustments: from a year before the tenancy started; adjustments to a year
    ahead (payments can never be in the future)."""
    w = await _tracked(client, issuer, idp, migrator_engine)
    account = (
        await client.get(f"/api/v1/tenancies/{w['tenancy']}/rent", headers=w["staff"])
    ).json()
    earliest = date.fromisoformat(account["earliest_entry_on"])
    latest = date.fromisoformat(account["latest_adjustment_on"])
    async with migrator_engine.connect() as conn:
        start = (
            await conn.execute(
                text("SELECT start_date FROM tenancies WHERE id = :t"), {"t": w["tenancy"]}
            )
        ).scalar_one()
    assert earliest == nth_due(start, "monthly", -12)
    assert latest == nth_due(max(start, TODAY), "monthly", 12)

    too_early = f"Enter a date on or after {earliest.day} {earliest:%b %Y}"
    too_late = f"Enter a date on or before {latest.day} {latest:%b %Y}"
    for bad in ("0001-01-01", "1900-01-01", (earliest - timedelta(days=1)).isoformat()):
        for url, body in (
            (w["payments"], payment(received_on=bad)),
            (w["adjustments"], adjustment(effective_on=bad)),
        ):
            assert await _post(client, url, w["staff"], body) == (422, too_early), bad
    for bad in ("9999-12-31", (latest + timedelta(days=1)).isoformat()):
        body = adjustment(effective_on=bad)
        assert await _post(client, w["adjustments"], w["staff"], body) == (422, too_late), bad
    for url, body in (
        (w["payments"], payment(received_on=earliest.isoformat())),
        (w["adjustments"], adjustment(effective_on=earliest.isoformat())),
        (w["adjustments"], adjustment(effective_on=latest.isoformat())),
    ):
        status, out = await _post(client, url, w["staff"], body)
        assert status == 201, out
