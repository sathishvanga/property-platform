import asyncio
from datetime import timedelta
from typing import Any
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from app.cases.retention import years_after
from app.viewings.rules import london_today
from tests.factories import audit_rows
from tests.fakes import FakeIdentityProvider
from tests.integration.test_conversations_api import _world
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
TODAY = london_today()
SECRET = "Boiler service at flat 2"


def _body(**changes: Any) -> dict[str, Any]:
    return {
        "request_key": str(uuid4()),
        "dated_on": TODAY.isoformat(),
        "category": "repair",
        "description": SECRET,
        "amount_pence": 9500,
    } | changes


async def test_record_and_reverse_a_deduction(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    url = f"/api/v1/properties/{w['property']}/rent-deductions"
    r = await client.post(url, headers=w["staff"], json=_body(description="  " + SECRET + " "))
    assert r.status_code == 201, r.text
    out = r.json()
    assert (out["category"], out["description"], out["amount_pence"]) == ("repair", SECRET, 9500)
    assert out["reversed"] is False and out["can_reverse"] is True
    assert out["property_id"] == str(w["property"])

    reverse = f"/api/v1/rent-deductions/{out['id']}/reverse"
    r = await client.post(reverse, headers=w["staff"], json={"reason": "  "})
    assert r.json()["errors"][0]["msg"] == "Give a reason"
    r = await client.post(reverse, headers=w["staff"], json={"reason": "Charged to the wrong flat"})
    assert r.status_code == 200, r.text
    assert (
        r.json()["reversed"] is True and r.json()["reversal_reason"] == "Charged to the wrong flat"
    )
    assert r.json()["can_reverse"] is False
    r = await client.post(reverse, headers=w["staff"], json={"reason": "Again"})
    assert (r.status_code, r.json()["detail"]) == (409, "This deduction is already reversed")

    rows = await audit_rows(migrator_engine, w["agency"])
    mine = [x for x in rows if x["action"] in ("rent.deduction", "rent.deduction_reverse")]
    assert [x["action"] for x in mine] == ["rent.deduction", "rent.deduction_reverse"]
    for row in mine:
        assert row["target_type"] == "rent_deduction" and row["target_id"] == out["id"]
        assert row["metadata"] == {
            "property_id": str(w["property"]),
            "category": "repair",
            "amount_pence": 9500,
        }
        assert SECRET not in str(row["metadata"]) and "wrong flat" not in str(row["metadata"])


async def test_a_double_submit_records_one_deduction(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    url = f"/api/v1/properties/{w['property']}/rent-deductions"
    body = _body()
    first, second = await asyncio.gather(
        client.post(url, headers=w["staff"], json=body),
        client.post(url, headers=w["staff"], json=body),
    )
    assert sorted([first.status_code, second.status_code]) == [201, 409]
    refused = first if first.status_code == 409 else second
    assert refused.json()["detail"] == "This deduction has already been recorded"
    assert len(await audit_rows(migrator_engine, w["agency"], "rent.deduction")) == 1


async def test_deduction_rules_and_who_may_record(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    url = f"/api/v1/properties/{w['property']}/rent-deductions"
    earliest = years_after(TODAY, -6)
    cases: list[tuple[dict[str, Any], str, str]] = [
        ({"request_key": None}, "request_key", "Reload the page and try again"),
        ({"category": "tax"}, "category", "Choose what the deduction is for"),
        ({"amount_pence": 0}, "amount_pence", "Enter an amount between £0.01 and £1,000,000"),
        ({"dated_on": None}, "dated_on", "Choose a date"),
        (
            {"dated_on": (TODAY + timedelta(days=1)).isoformat()},
            "dated_on",
            "A deduction cannot be dated in the future",
        ),
        (
            {"dated_on": (earliest - timedelta(days=1)).isoformat()},
            "dated_on",
            f"Enter a date on or after {earliest.day} {earliest:%b %Y}",
        ),
        ({"description": " "}, "description", "Describe the deduction"),
        ({"description": "D" * 201}, "description", "Enter up to 200 characters"),
        ({"description": "a\x07b"}, "description", "Remove any control characters"),
    ]
    for changes, field, message in cases:
        r = await client.post(url, headers=w["staff"], json=_body(**changes))
        assert r.status_code == 422, (changes, r.text)
        [error] = r.json()["errors"]
        assert (error["loc"][-1], error["msg"]) == (field, message)
    for h in (w["landlord_h"], w["tenant_h"]):
        assert (await client.post(url, headers=h, json=_body())).status_code == 403
    r = await client.post(
        f"/api/v1/properties/{uuid4()}/rent-deductions", headers=w["staff"], json=_body()
    )
    assert (r.status_code, r.json()["detail"]) == (404, "property not found")
    r = await client.post(
        f"/api/v1/rent-deductions/{uuid4()}/reverse", headers=w["staff"], json={"reason": "X"}
    )
    assert (r.status_code, r.json()["detail"]) == (404, "deduction not found")
