import csv
import io
from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from app.rent import exports
from app.viewings.rules import london_today
from tests.auth_helpers import bearer_for_role
from tests.factories import audit_rows, create_rent_entry
from tests.fakes import FakeIdentityProvider
from tests.integration.test_rent_statements_api import START, statement_world
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
TODAY = london_today()
INJECTION = '=HYPERLINK("http://x")'


def _rows(r: Any) -> list[list[str]]:
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/csv")
    assert r.headers["cache-control"] == "no-store"
    assert r.content.startswith("\ufeff".encode())
    return list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))


async def test_payments_export_escapes_formulas_and_marks_reversals(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await statement_world(issuer, idp, migrator_engine)
    await create_rent_entry(
        migrator_engine,
        w["agency"],
        w["tenancy"],
        w["staff_user"],
        amount_pence=123450,
        effective_on=TODAY,
        reference=INJECTION,
    )
    r = await client.get("/api/v1/rent/exports/payments", headers=w["staff"])
    rows = _rows(r)
    assert "attachment" in r.headers["content-disposition"]
    assert (
        f"rent-payments-{START.isoformat()}-to-{TODAY.isoformat()}.csv"
        in r.headers["content-disposition"]
    )
    assert rows[0] == [
        "Date received",
        "Receipt",
        "Property",
        "Lead tenant",
        "Method",
        "Reference",
        "Amount (GBP)",
        "Reversed",
    ]
    body = rows[1:]
    assert len(body) == 4  # the world's three in the period (one reversed) and this one
    injected = next(x for x in body if x[6] == "1234.50")
    assert injected[5] == "'" + INJECTION and injected[4] == "Bank transfer"
    assert sorted(x[7] for x in body) == ["No", "No", "No", "Yes"]

    [row] = await audit_rows(migrator_engine, w["agency"], "rent.export")
    assert row["target_type"] == "agency" and row["target_id"] == str(w["agency"])
    assert row["metadata"] == {
        "kind": "payments",
        "rows": 4,
        "from": START.isoformat(),
        "to": TODAY.isoformat(),
    }
    assert INJECTION not in str(row["metadata"])


async def test_a_landlord_exports_only_their_own_properties(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await statement_world(issuer, idp, migrator_engine)
    # Sam is linked to the main property only.
    sam_h = (
        await bearer_for_role(issuer, idp, migrator_engine, "landlord", w["agency"], w["sam"])
    )["headers"]
    sam_rows = _rows(await client.get("/api/v1/rent/exports/payments", headers=sam_h))[1:]
    assert {x[2] for x in sam_rows} == {sam_rows[0][2]} and len(sam_rows) == 2
    r = await client.get(
        "/api/v1/rent/exports/payments",
        headers=sam_h,
        params={"property_id": str(w["other_property"])},
    )
    assert (r.status_code, r.json()["detail"]) == (404, "property not found")
    assert (
        await client.get("/api/v1/rent/exports/payments", headers=w["tenant_h"])
    ).status_code == 403


async def test_charges_and_arrears_exports(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await statement_world(issuer, idp, migrator_engine)
    a, staff = w["agency"], w["staff_user"]
    due = TODAY - timedelta(days=3)
    await create_rent_entry(
        migrator_engine, a, w["tenancy"], None, kind="charge", amount_pence=150000, effective_on=due
    )
    await create_rent_entry(
        migrator_engine, a, w["tenancy"], staff, kind="debit", amount_pence=2000, effective_on=due
    )
    params = {"from": (TODAY - timedelta(days=40)).isoformat(), "to": TODAY.isoformat()}
    r = await client.get("/api/v1/rent/exports/charges", headers=w["staff"], params=params)
    rows = _rows(r)
    assert rows[0] == ["Due date", "Property", "Lead tenant", "Type", "Amount (GBP)", "Reversed"]
    assert {(x[3], x[4]) for x in rows[1:]} >= {("Rent due", "1500.00"), ("Extra charge", "20.00")}

    arrears = _rows(
        await client.get(
            "/api/v1/rent/exports/arrears", headers=w["staff"], params={"on": TODAY.isoformat()}
        )
    )
    assert arrears[0] == [
        "Property",
        "Lead tenant",
        "Tenancy status",
        f"Arrears on {TODAY.isoformat()} (GBP)",
    ]
    # 1500 + 20 due before today, minus the live payments dated on or before today (1000 + 70;
    # the reversed 50 does not count). The other tenancy is paid ahead, so it is not listed.
    assert [x[1:] for x in arrears[1:]] == [["Tom Tenant", "Active", exports.pounds(45000)]]
    r = await client.get(
        "/api/v1/rent/exports/arrears",
        headers=w["staff"],
        params={"on": (TODAY + timedelta(days=1)).isoformat()},
    )
    assert r.status_code == 422
    assert (r.json()["errors"][0]["loc"], r.json()["errors"][0]["msg"]) == (
        ["query", "on"],
        "Choose a date on or before today",
    )


async def test_statement_export_and_the_row_limit(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    w = await statement_world(issuer, idp, migrator_engine)
    url = f"/api/v1/rent/statements/{w['landlord']}/export"
    rows = _rows(await client.get(url, headers=w["staff"]))
    assert rows[0] == [
        "Property",
        "Shared with other landlords",
        "Line",
        "Date",
        "Details",
        "Amount (GBP)",
        "Reversed",
        "In totals",
    ]
    lines = {x[2] for x in rows[1:]}
    assert {"Rent received", "Deduction", "Net", "Net, all properties"} <= lines
    assert rows[-1] == ["", "", "Net, all properties", "", "", "780.00", "", ""]
    reversed_lines = [x for x in rows[1:] if x[6] == "Yes"]
    assert reversed_lines and all(x[7] == "No" for x in reversed_lines)
    [row] = await audit_rows(migrator_engine, w["agency"], "rent.export")
    assert row["metadata"]["kind"] == "statement"
    assert row["metadata"]["landlord_id"] == str(w["landlord"])

    other = await client.get(f"/api/v1/rent/statements/{w['sam']}/export", headers=w["landlord_h"])
    assert other.status_code == 404

    monkeypatch.setattr(exports, "MAX_ROWS", 2)
    r = await client.get("/api/v1/rent/exports/payments", headers=w["staff"])
    assert r.status_code == 422
    assert r.json()["errors"][0]["msg"] == (
        "This export has more than 50,000 rows. Choose a shorter period."
    )


async def test_the_statement_export_is_refused_at_the_cap_before_building(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    w = await statement_world(issuer, idp, migrator_engine)
    url = f"/api/v1/rent/statements/{w['landlord']}/export"
    lines = len(_rows(await client.get(url, headers=w["staff"]))) - 1
    monkeypatch.setattr(exports, "MAX_ROWS", 2)
    r = await client.get(url, headers=w["staff"])
    assert r.status_code == 422
    assert r.json()["errors"][0]["msg"] == exports.TOO_MANY_ROWS
    assert lines > 2
    assert len(await audit_rows(migrator_engine, w["agency"], "rent.export")) == 1  # only the first


async def test_a_malformed_date_names_the_field_in_plain_words(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await statement_world(issuer, idp, migrator_engine)
    base = "/api/v1/rent"
    cases = [
        (f"{base}/statements/{w['landlord']}", "from", "20"),
        (f"{base}/statements/{w['landlord']}", "to", "not-a-date"),
        (f"{base}/statements/{w['landlord']}/export", "from", "2027-13-45"),
        (f"{base}/exports/charges", "to", "x"),
        (f"{base}/exports/payments", "from", "01/02/2027"),
        (f"{base}/exports/arrears", "on", "tomorrow"),
    ]
    for url, field, value in cases:
        r = await client.get(url, headers=w["staff"], params={field: value})
        assert r.status_code == 422, (url, field, r.text)
        error = r.json()["errors"][0]
        assert error["loc"] == ["query", field]
        assert error["msg"] == f"Enter '{field}' as a date like 2027-03-31 (year-month-day)", error
