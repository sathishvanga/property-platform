from datetime import date, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.rent.schedule import nth_due
from app.viewings.rules import london_today
from tests.auth_helpers import bearer_for_role
from tests.factories import (
    audit_rows,
    create_property,
    create_self_managed_workspace,
    create_tenancy,
    create_user,
)
from tests.fakes import FakeIdentityProvider
from tests.integration.test_conversations_api import _world
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
TODAY = london_today()
SECRET = "REF-SECRET-77"


def _body(**changes: Any) -> dict[str, Any]:
    return {
        "amount_pence": 120000,
        "received_on": TODAY.isoformat(),
        "held_by": "scheme",
        "scheme_name": "Deposit Protection",
        "reference": SECRET,
        "protected_on": None,
        "information_given_on": None,
        "note": "Paid with the first month",
    } | changes


async def _get(client: AsyncClient, tenancy: UUID, h: dict[str, str]) -> dict[str, Any]:
    r = await client.get(f"/api/v1/tenancies/{tenancy}/deposit", headers=h)
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()
    return out


async def _put(client: AsyncClient, tenancy: UUID, h: dict[str, str], **changes: Any) -> Any:
    return await client.put(
        f"/api/v1/tenancies/{tenancy}/deposit", headers=h, json=_body(**changes)
    )


async def _entries(engine: AsyncEngine, agency: UUID, tenancy: UUID) -> int:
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


async def test_the_managing_side_records_and_edits_a_deposit_and_others_read_it(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    empty = await _get(client, w["tenancy"], w["staff"])
    assert empty["recorded"] is False and empty["can_record"] is True
    assert empty["amount_pence"] is None and empty["files"] == []
    assert empty["unprotected_notice"] is False and empty["today"] == TODAY.isoformat()

    r = await _put(client, w["tenancy"], w["staff"])
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["recorded"] is True and out["amount_pence"] == 120000
    assert out["held_by"] == "scheme" and out["reference"] == SECRET
    assert out["unprotected_notice"] is True  # "Not recorded as protected" (spec 6.1)
    assert out["can_edit"] is True and out["can_record"] is False

    # Tenants and landlords read the record and its note; no notice and no edit for them.
    for h, who in ((w["tenant_h"], "Agent"), (w["landlord_h"], None)):
        seen = await _get(client, w["tenancy"], h)
        assert seen["recorded"] is True and seen["note"] == "Paid with the first month"
        assert seen["unprotected_notice"] is False and seen["can_edit"] is False
        if who is not None:
            assert seen["updated_by"] == who

    protected = (TODAY - timedelta(days=1)) if TODAY.day > 1 else TODAY
    r = await _put(
        client,
        w["tenancy"],
        w["staff"],
        received_on=protected.isoformat(),
        protected_on=TODAY.isoformat(),
        information_given_on=TODAY.isoformat(),
        held_by="agency",
        scheme_name="",
    )
    assert r.status_code == 200, r.text
    assert r.json()["information_given_on"] == TODAY.isoformat()
    assert r.json()["unprotected_notice"] is False and r.json()["protected_on"] == TODAY.isoformat()

    # Saving the same values again changes nothing and is not audited.
    again = await client.put(
        f"/api/v1/tenancies/{w['tenancy']}/deposit",
        headers=w["staff"],
        json=_body(
            received_on=protected.isoformat(),
            protected_on=TODAY.isoformat(),
            information_given_on=TODAY.isoformat(),
            held_by="agency",
            scheme_name="",
        ),
    )
    assert again.status_code == 200

    rows = await audit_rows(migrator_engine, w["agency"], "rent.deposit")
    assert [r["metadata"]["change"] for r in rows] == ["recorded", "changed"]
    assert rows[0]["target_type"] == "tenancy" and rows[0]["target_id"] == str(w["tenancy"])
    assert set(rows[1]["metadata"]["fields"]) >= {
        "held_by",
        "scheme_name",
        "protected_on",
        "information_given_on",
    }
    assert rows[1]["metadata"]["protected"] is True and rows[1]["metadata"]["held_by"] == "agency"
    for row in rows:  # never the reference, scheme name or note (spec 7)
        flat = str(row["metadata"])
        assert SECRET not in flat and "Deposit Protection" not in flat and "first month" not in flat

    # A deposit never changes the rent ledger (spec 6.1).
    assert await _entries(migrator_engine, w["agency"], w["tenancy"]) == 0


async def test_deposit_rules(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    earliest = nth_due(date.today(), "monthly", -12)  # a year before the factory's start date
    cases: list[tuple[dict[str, Any], str, str]] = [
        ({"amount_pence": 0}, "amount_pence", "Enter an amount between £0.01 and £1,000,000"),
        ({"amount_pence": None}, "amount_pence", "Enter an amount between £0.01 and £1,000,000"),
        ({"received_on": None}, "received_on", "Enter the date the deposit was received"),
        (
            {"received_on": (TODAY + timedelta(days=1)).isoformat()},
            "received_on",
            "A deposit cannot be dated in the future",
        ),
        ({"held_by": "bank"}, "held_by", "Choose who holds the deposit"),
        ({"scheme_name": "  "}, "scheme_name", "Enter the scheme name"),
        ({"scheme_name": "S" * 101}, "scheme_name", "Enter up to 100 characters"),
        ({"reference": "R" * 101}, "reference", "Enter up to 100 characters"),
        ({"reference": "a\x00b"}, "reference", "Remove any control characters"),
        (
            {"protected_on": (TODAY + timedelta(days=1)).isoformat()},
            "protected_on",
            "A protection date cannot be in the future",
        ),
        (
            {
                "received_on": TODAY.isoformat(),
                "protected_on": (TODAY - timedelta(days=1)).isoformat(),
            },
            "protected_on",
            "The protection date cannot be before the deposit was received",
        ),
        (
            {"information_given_on": (TODAY + timedelta(days=1)).isoformat()},
            "information_given_on",
            "The date the information was given cannot be in the future",
        ),
        (
            {
                "received_on": TODAY.isoformat(),
                "information_given_on": (TODAY - timedelta(days=1)).isoformat(),
            },
            "information_given_on",
            "The date the information was given cannot be before the deposit was received",
        ),
        ({"note": "N" * 501}, "note", "Enter up to 500 characters"),
    ]
    cases.append(
        (
            {"received_on": (earliest - timedelta(days=1)).isoformat()},
            "received_on",
            f"Enter a date on or after {earliest.day} {earliest:%b %Y}",
        )
    )
    for changes, field, message in cases:
        r = await _put(client, w["tenancy"], w["staff"], **changes)
        assert r.status_code == 422, (changes, r.text)
        [error] = r.json()["errors"]
        assert (error["loc"][-1], error["msg"]) == (field, message)

    draft = await create_tenancy(migrator_engine, w["agency"], w["property"])
    r = await _put(client, draft, w["staff"])
    assert (r.status_code, r.json()["detail"]) == (
        409,
        "A deposit can only be recorded on an active or ended tenancy",
    )
    for h in (w["tenant_h"], w["landlord_h"]):
        assert (await _put(client, w["tenancy"], h)).status_code == 403
    r = await client.get(f"/api/v1/tenancies/{w['other_tenancy']}/deposit", headers=w["tenant_h"])
    assert (r.status_code, r.json()["detail"]) == (404, "tenancy not found")
    r = await client.get(f"/api/v1/tenancies/{uuid4()}/deposit", headers=w["staff"])
    assert r.status_code == 404


async def test_a_self_managed_workspace_cannot_say_the_agency_holds_it(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    owner = await create_user(migrator_engine)
    workspace, _ = await create_self_managed_workspace(migrator_engine, owner)
    prop = await create_property(migrator_engine, workspace)
    tenancy = await create_tenancy(migrator_engine, workspace, prop, status="active")
    h = (await bearer_for_role(issuer, idp, migrator_engine, "owner_landlord", workspace, owner))[
        "headers"
    ]
    r = await _put(client, tenancy, h, held_by="agency", scheme_name="")
    assert r.status_code == 422 and r.json()["errors"][0]["msg"] == "Choose who holds the deposit"
    assert (await _put(client, tenancy, h, held_by="landlord", scheme_name="")).status_code == 200


async def test_an_ended_tenancy_keeps_an_editable_deposit(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine, tenancy_status="ended")
    assert (await _put(client, w["tenancy"], w["staff"])).status_code == 200
    out = await _get(client, w["tenancy"], w["staff"])
    assert out["tenancy_status"] == "ended" and out["can_edit"] is True
