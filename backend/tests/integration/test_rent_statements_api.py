from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from app.rent import statements
from app.rent.schedule import nth_due
from app.viewings.rules import london_today
from tests.factories import (
    create_landlord_link,
    create_membership,
    create_rent_account,
    create_rent_deduction,
    create_rent_entry,
    create_user,
)
from tests.fakes import FakeIdentityProvider
from tests.integration.test_conversations_api import _world
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
TODAY = london_today()
START = TODAY.replace(day=1)
REF = "BANK-REF-SECRET"


async def statement_world(
    issuer: FakeIssuer, idp: FakeIdentityProvider, engine: AsyncEngine
) -> dict[str, Any]:
    """Lorna owns the main property (shared with Sam) and the second property alone. The main
    tenancy has a payment, a reversed payment and one outside the period; each property has a
    deduction, and the main one a reversed deduction too."""
    w = await _world(issuer, idp, engine)
    a, staff = w["agency"], w["staff_user"]
    sam = await create_user(engine, full_name="Sam Second")
    await create_membership(engine, a, sam, "landlord")
    await create_landlord_link(engine, a, w["property"], sam, is_primary=False)
    await create_landlord_link(engine, a, w["other_property"], w["landlord"])
    await create_rent_account(engine, a, w["tenancy"], staff, first_due_on=START)
    await create_rent_account(engine, a, w["other_tenancy"], staff, first_due_on=START)
    paid = await create_rent_entry(
        engine, a, w["tenancy"], staff, amount_pence=100000, effective_on=TODAY, reference=REF
    )
    reversed_payment = await create_rent_entry(
        engine,
        a,
        w["tenancy"],
        staff,
        amount_pence=5000,
        effective_on=START,
        reversed_at=datetime.now(UTC),
    )
    await create_rent_entry(
        engine, a, w["tenancy"], staff, amount_pence=7000, effective_on=START - timedelta(days=1)
    )
    other_paid = await create_rent_entry(
        engine, a, w["other_tenancy"], staff, amount_pence=80000, effective_on=TODAY
    )
    fee = await create_rent_deduction(engine, a, w["property"], staff, amount_pence=12000)
    reversed_fee = await create_rent_deduction(
        engine, a, w["property"], staff, amount_pence=999, reversed_at=datetime.now(UTC)
    )
    repair = await create_rent_deduction(
        engine,
        a,
        w["other_property"],
        staff,
        category="repair",
        description="New tap",
        amount_pence=90000,
    )
    return w | {
        "sam": sam,
        "paid": paid,
        "reversed_payment": reversed_payment,
        "other_paid": other_paid,
        "fee": fee,
        "reversed_fee": reversed_fee,
        "repair": repair,
    }


async def _statement(client: AsyncClient, landlord: UUID, h: dict[str, str], **query: str) -> Any:
    return await client.get(f"/api/v1/rent/statements/{landlord}", headers=h, params=query)


async def test_a_statement_lists_each_property_with_received_deductions_and_net(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await statement_world(issuer, idp, migrator_engine)
    r = await _statement(client, w["landlord"], w["staff"])
    assert r.status_code == 200, r.text
    s = r.json()
    assert s["landlord_name"] == "Lorna Landlord"
    assert (s["period_from"], s["period_to"]) == (START.isoformat(), TODAY.isoformat())
    assert s["produced_at"] and s["can_add_deduction"] is True
    by_id = {p["property_id"]: p for p in s["properties"]}
    main, second = by_id[str(w["property"])], by_id[str(w["other_property"])]
    assert main["shared"] is True and second["shared"] is False

    # The payment dated before the period is not listed; the reversed one is, marked.
    assert {(p["id"], p["reversed"]) for p in main["payments"]} == {
        (str(w["reversed_payment"]), True),
        (str(w["paid"]), False),
    }
    assert main["received_pence"] == 100000  # the reversed payment is listed, not counted
    assert {d["id"] for d in main["deductions"]} == {str(w["fee"]), str(w["reversed_fee"])}
    assert main["deductions_pence"] == 12000 and main["net_pence"] == 88000
    assert second["received_pence"] == 80000 and second["deductions_pence"] == 90000
    assert second["net_pence"] == -10000  # a net may be negative
    assert (s["received_pence"], s["deductions_pence"], s["net_pence"]) == (180000, 102000, 78000)
    payment = next(p for p in main["payments"] if p["id"] == str(w["paid"]))
    assert payment["receipt_number"].startswith("RCT-")
    assert payment["lead_tenant_name"] == "Tom Tenant"
    assert REF not in r.text  # never a payment reference (D14)


async def test_a_statement_with_too_many_lines_is_refused_before_it_is_built(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    w = await statement_world(issuer, idp, migrator_engine)
    s = (await _statement(client, w["landlord"], w["staff"])).json()
    lines = sum(len(p["payments"]) + len(p["deductions"]) for p in s["properties"])
    assert lines > 2
    asked: list[int | None] = []
    real = statements.deductions.rows_for

    async def spy(*args: Any, **kwargs: Any) -> Any:
        asked.append(kwargs.get("limit"))
        return await real(*args, **kwargs)

    monkeypatch.setattr(statements.deductions, "rows_for", spy)
    monkeypatch.setattr(statements, "MAX_LINES", lines)
    assert (await _statement(client, w["landlord"], w["staff"])).status_code == 200
    assert asked and asked[-1] is not None and asked[-1] >= 1  # reads are capped
    monkeypatch.setattr(statements, "MAX_LINES", lines - 1)
    r = await _statement(client, w["landlord"], w["staff"])
    assert r.status_code == 422
    assert r.json()["errors"][0]["msg"] == (
        "This statement has more than 50,000 lines. Choose a shorter period."
    )
    monkeypatch.setattr(statements, "MAX_LINES", 1)  # already over with the payments alone
    assert (await _statement(client, w["landlord"], w["staff"])).status_code == 422


async def test_who_may_open_which_statement(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await statement_world(issuer, idp, migrator_engine)
    own = await _statement(client, w["landlord"], w["landlord_h"])
    assert own.status_code == 200 and own.json()["can_add_deduction"] is False
    other = await _statement(client, w["sam"], w["landlord_h"])
    assert (other.status_code, other.json()["detail"]) == (404, "landlord not found")
    assert (await _statement(client, w["landlord"], w["tenant_h"])).status_code == 403
    nobody = await _statement(client, uuid4(), w["staff"])
    assert (nobody.status_code, nobody.json()["detail"]) == (404, "landlord not found")
    tenant_is_no_landlord = await _statement(client, w["tenant"], w["staff"])
    assert tenant_is_no_landlord.status_code == 404

    listed = await client.get("/api/v1/rent/landlords", headers=w["staff"])
    assert listed.status_code == 200
    names = {(x["name"], x["properties"]) for x in listed.json()}
    assert ("Lorna Landlord", 2) in names and ("Sam Second", 1) in names
    mine = (await client.get("/api/v1/rent/landlords", headers=w["landlord_h"])).json()
    assert [(x["user_id"], x["properties"]) for x in mine] == [(str(w["landlord"]), 2)]
    assert (await client.get("/api/v1/rent/landlords", headers=w["tenant_h"])).status_code == 403


async def test_the_period_rules(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await statement_world(issuer, idp, migrator_engine)
    start = TODAY - timedelta(days=800)
    too_long_to = nth_due(start, "monthly", 24)
    cases = [
        (
            {"to": (TODAY + timedelta(days=1)).isoformat()},
            "to",
            "Choose an end date on or before today",
        ),
        (
            {"from": TODAY.isoformat(), "to": (TODAY - timedelta(days=1)).isoformat()},
            "from",
            "The start date must be on or before the end date",
        ),
        (
            {"from": start.isoformat(), "to": too_long_to.isoformat()},
            "to",
            "Choose a period of up to 24 months",
        ),
    ]
    for query, field, message in cases:
        r = await _statement(client, w["landlord"], w["staff"], **query)
        assert r.status_code == 422, (query, r.text)
        [error] = r.json()["errors"]
        assert (error["loc"], error["msg"]) == (["query", field], message)
    longest = nth_due(start, "monthly", 24) - timedelta(days=1)
    if longest <= TODAY:
        query = {"from": start.isoformat(), "to": longest.isoformat()}
        ok = await _statement(client, w["landlord"], w["staff"], **query)
        assert ok.status_code == 200, ok.text
