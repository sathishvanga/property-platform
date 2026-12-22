import asyncio
from datetime import timedelta
from typing import Any
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.viewings.rules import london_today
from tests.factories import (
    audit_rows,
    create_deposit,
    create_deposit_deduction,
    create_tenancy,
)
from tests.fakes import FakeIdentityProvider
from tests.integration.test_conversations_api import _world
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
TODAY = london_today()
DESC = "Oven clean"


def _deduction(**changes: Any) -> dict[str, Any]:
    return {
        "request_key": str(uuid4()),
        "category": "cleaning",
        "description": DESC,
        "amount_pence": 15000,
    } | changes


async def _rent_entries(engine: AsyncEngine, agency: Any, tenancy: Any) -> int:
    async with engine.connect() as conn:
        await conn.execute(
            text("SELECT set_config('app.agency_id', :a, false)"), {"a": str(agency)}
        )
        count: int = (
            await conn.execute(
                text("SELECT count(*) FROM rent_entries WHERE tenancy_id = :t"), {"t": tenancy}
            )
        ).scalar_one()
    return count


async def test_deductions_and_the_summary(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine, tenancy_status="ended")
    await create_deposit(
        migrator_engine, w["agency"], w["tenancy"], w["staff_user"], amount_pence=120000
    )
    url = f"/api/v1/tenancies/{w['tenancy']}"

    body = _deduction()
    r = await client.post(f"{url}/deposit/deductions", headers=w["staff"], json=body)
    assert r.status_code == 201, r.text
    deposit = r.json()["deposit"]
    assert deposit["amount_pence"] == 120000 and deposit["deductions_pence"] == 15000
    assert deposit["balance_pence"] == 105000 and deposit["rent_unpaid_pence"] is None
    [line] = deposit["deductions"]
    assert line["description"] == DESC and line["can_reverse"] is True

    again = await client.post(f"{url}/deposit/deductions", headers=w["staff"], json=body)
    assert (again.status_code, again.json()["detail"]) == (
        409,
        "This deduction has already been recorded",
    )
    over = await client.post(
        f"{url}/deposit/deductions", headers=w["staff"], json=_deduction(amount_pence=105001)
    )
    assert (over.status_code, over.json()["detail"]) == (
        409,
        "Deductions cannot be more than the deposit recorded",
    )
    rent = await client.post(
        f"{url}/deposit/deductions",
        headers=w["staff"],
        json=_deduction(category="rent", amount_pence=5000),
    )
    assert rent.status_code == 201
    assert await _rent_entries(migrator_engine, w["agency"], w["tenancy"]) == 0  # never the ledger

    # Tenants and landlords see the summary and the lines; they cannot change them.
    for h in (w["tenant_h"], w["landlord_h"]):
        seen = (await client.get(f"{url}/move-out", headers=h)).json()["deposit"]
        assert seen["deductions_pence"] == 20000 and seen["can_add_deduction"] is False
        assert all(d["can_reverse"] is False for d in seen["deductions"])
        assert (
            await client.post(f"{url}/deposit/deductions", headers=h, json=_deduction())
        ).status_code == 403

    r = await client.post(
        f"/api/v1/deposit-deductions/{line['id']}/reverse",
        headers=w["staff"],
        json={"reason": "Not needed"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["deposit"]["deductions_pence"] == 5000
    r = await client.post(
        f"/api/v1/deposit-deductions/{line['id']}/reverse",
        headers=w["staff"],
        json={"reason": "Again"},
    )
    assert (r.status_code, r.json()["detail"]) == (409, "This deduction is already reversed")

    # A return date locks the deductions until it is cleared.
    details = {
        "move_out_on": None,
        "keys_returned_on": None,
        "keys_note": "",
        "meters_read_on": None,
        "meter_readings": "",
        "deposit_response": "agreed",
        "deposit_returned_on": TODAY.isoformat(),
        "note": "",
    }
    assert (
        await client.put(f"{url}/move-out", headers=w["staff"], json=details)
    ).status_code == 200
    locked = await client.post(f"{url}/deposit/deductions", headers=w["staff"], json=_deduction())
    assert (locked.status_code, locked.json()["detail"]) == (
        409,
        "Clear the return date to change deductions",
    )

    for row in await audit_rows(migrator_engine, w["agency"], "move_out.deduction"):
        assert DESC not in str(row["metadata"]) and row["metadata"]["category"] in (
            "cleaning",
            "rent",
        )
    [rev] = await audit_rows(migrator_engine, w["agency"], "move_out.deduction_reverse")
    assert rev["target_type"] == "deposit_deduction" and "Not needed" not in str(rev["metadata"])


async def test_deduction_rules(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine, tenancy_status="ended")
    url = f"/api/v1/tenancies/{w['tenancy']}/deposit/deductions"
    first = await client.post(url, headers=w["staff"], json=_deduction())
    assert (first.status_code, first.json()["detail"]) == (409, "Record the deposit first")
    await create_deposit(migrator_engine, w["agency"], w["tenancy"], w["staff_user"])
    cases: list[tuple[dict[str, Any], str, str]] = [
        ({"category": "fees"}, "category", "Choose what the deduction is for"),
        ({"description": "  "}, "description", "Describe the deduction"),
        ({"description": "D" * 201}, "description", "Enter up to 200 characters"),
        ({"amount_pence": 0}, "amount_pence", "Enter an amount between £0.01 and £1,000,000"),
    ]
    for changes, field, message in cases:
        r = await client.post(url, headers=w["staff"], json=_deduction(**changes))
        assert r.status_code == 422, (changes, r.text)
        [error] = r.json()["errors"]
        assert (error["loc"][-1], error["msg"]) == (field, message)
    r = await client.post(
        f"/api/v1/deposit-deductions/{uuid4()}/reverse", headers=w["staff"], json={"reason": "x"}
    )
    assert r.status_code == 404


async def test_a_double_submit_records_one_deduction(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine, tenancy_status="ended")
    await create_deposit(migrator_engine, w["agency"], w["tenancy"], w["staff_user"])
    url = f"/api/v1/tenancies/{w['tenancy']}/deposit/deductions"
    body = _deduction()
    done = await asyncio.gather(
        client.post(url, headers=w["staff"], json=body),
        client.post(url, headers=w["staff"], json=body),
    )
    assert sorted(r.status_code for r in done) == [201, 409]
    out = (
        await client.get(f"/api/v1/tenancies/{w['tenancy']}/move-out", headers=w["staff"])
    ).json()
    assert len(out["deposit"]["deductions"]) == 1


async def test_a_carried_over_deposit_refuses_deductions_and_a_return_date_locks_reversal(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine, tenancy_status="ended")
    deposit = await create_deposit(migrator_engine, w["agency"], w["tenancy"], w["staff_user"])
    deduction = await create_deposit_deduction(
        migrator_engine, w["agency"], w["tenancy"], deposit, w["staff_user"]
    )
    url = f"/api/v1/tenancies/{w['tenancy']}"
    details = {
        "move_out_on": None,
        "keys_returned_on": None,
        "keys_note": "",
        "meters_read_on": None,
        "meter_readings": "",
        "deposit_response": "disputed",
        "deposit_returned_on": TODAY.isoformat(),
        "note": "",
    }
    assert (
        await client.put(f"{url}/move-out", headers=w["staff"], json=details)
    ).status_code == 200
    r = await client.post(
        f"/api/v1/deposit-deductions/{deduction}/reverse", headers=w["staff"], json={"reason": "x"}
    )
    assert (r.status_code, r.json()["detail"]) == (
        409,
        "Clear the return date to change deductions",
    )
    tenant_view = (await client.get(f"{url}/move-out", headers=w["tenant_h"])).json()["deposit"]
    assert tenant_view["response"] == "disputed" and tenant_view["returned_on"] == TODAY.isoformat()
    assert tenant_view["deductions"][0]["recorded_by"] == "Agent"

    # A renewal that copied this deposit: the old tenancy's summary says so and refuses changes.
    other = await _world(issuer, idp, migrator_engine, tenancy_status="ended")
    await create_deposit(migrator_engine, other["agency"], other["tenancy"], other["staff_user"])
    renewal = await create_tenancy(
        migrator_engine,
        other["agency"],
        other["property"],
        status="active",
        start_date=TODAY + timedelta(days=1),
    )
    async with migrator_engine.begin() as conn:
        await conn.execute(
            text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(other["agency"])}
        )
        await conn.execute(
            text(
                "INSERT INTO tenancy_deposits (agency_id, tenancy_id, amount_pence, received_on, "
                "held_by, scheme_name, created_by, updated_by, carried_from_tenancy_id) "
                "VALUES (:a, :n, 100, :d, 'landlord', '', :u, :u, :o)"
            ),
            {
                "a": other["agency"],
                "n": renewal,
                "d": TODAY,
                "u": other["staff_user"],
                "o": other["tenancy"],
            },
        )
    url = f"/api/v1/tenancies/{other['tenancy']}"
    seen = (await client.get(f"{url}/move-out", headers=other["staff"])).json()["deposit"]
    assert seen["carried_over_to_renewal"] is True and seen["can_add_deduction"] is False
    r = await client.post(f"{url}/deposit/deductions", headers=other["staff"], json=_deduction())
    assert (r.status_code, r.json()["detail"]) == (
        409,
        "The deposit was carried over to the renewal",
    )
    new = (await client.get(f"/api/v1/tenancies/{renewal}/move-out", headers=other["staff"])).json()
    assert new["deposit"] is None  # no move-out applies to the active renewal yet


def _deposit_body(**changes: Any) -> dict[str, Any]:
    return {
        "amount_pence": 120000,
        "received_on": TODAY.isoformat(),
        "held_by": "scheme",
        "scheme_name": "Deposit Protection",
        "reference": "",
        "protected_on": None,
        "information_given_on": None,
        "note": "",
    } | changes


async def test_the_deposit_cannot_drop_below_its_deductions_or_change_once_settled(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine, tenancy_status="ended")
    url = f"/api/v1/tenancies/{w['tenancy']}"
    r = await client.put(f"{url}/deposit", headers=w["staff"], json=_deposit_body())
    assert r.status_code == 200, r.text
    r = await client.post(
        f"{url}/deposit/deductions", headers=w["staff"], json=_deduction(amount_pence=15000)
    )
    assert r.status_code == 201, r.text

    below = await client.put(
        f"{url}/deposit", headers=w["staff"], json=_deposit_body(amount_pence=14999)
    )
    assert (below.status_code, below.json()["detail"]) == (
        409,
        "Deductions cannot be more than the deposit recorded",
    )
    equal = await client.put(
        f"{url}/deposit", headers=w["staff"], json=_deposit_body(amount_pence=15000)
    )
    assert equal.status_code == 200, equal.text

    details = {
        "move_out_on": None,
        "keys_returned_on": None,
        "keys_note": "",
        "meters_read_on": None,
        "meter_readings": "",
        "deposit_response": "agreed",
        "deposit_returned_on": TODAY.isoformat(),
        "note": "",
    }
    assert (
        await client.put(f"{url}/move-out", headers=w["staff"], json=details)
    ).status_code == 200
    returned = await client.put(
        f"{url}/deposit", headers=w["staff"], json=_deposit_body(amount_pence=15000, note="x")
    )
    assert (returned.status_code, returned.json()["detail"]) == (
        409,
        "Clear the return date to change the deposit",
    )
    seen = (await client.get(f"{url}/deposit", headers=w["staff"])).json()
    assert seen["can_edit"] is False and seen["note"] == ""
    # Saving it unchanged still does nothing.
    same = await client.put(
        f"{url}/deposit", headers=w["staff"], json=_deposit_body(amount_pence=15000)
    )
    assert same.status_code == 200, same.text


async def test_a_carried_over_deposit_cannot_be_edited_on_the_old_tenancy(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine, tenancy_status="ended")
    await create_deposit(migrator_engine, w["agency"], w["tenancy"], w["staff_user"])
    renewal = await create_tenancy(
        migrator_engine,
        w["agency"],
        w["property"],
        status="active",
        start_date=TODAY + timedelta(days=1),
    )
    async with migrator_engine.begin() as conn:
        await conn.execute(
            text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(w["agency"])}
        )
        await conn.execute(
            text(
                "INSERT INTO tenancy_deposits (agency_id, tenancy_id, amount_pence, received_on, "
                "held_by, scheme_name, created_by, updated_by, carried_from_tenancy_id) "
                "VALUES (:a, :n, 120000, :d, 'landlord', '', :u, :u, :o)"
            ),
            {"a": w["agency"], "n": renewal, "d": TODAY, "u": w["staff_user"], "o": w["tenancy"]},
        )
    url = f"/api/v1/tenancies/{w['tenancy']}/deposit"
    r = await client.put(url, headers=w["staff"], json=_deposit_body(note="changed"))
    assert (r.status_code, r.json()["detail"]) == (
        409,
        "The deposit was carried over to the renewal",
    )
    assert (await client.get(url, headers=w["staff"])).json()["can_edit"] is False
