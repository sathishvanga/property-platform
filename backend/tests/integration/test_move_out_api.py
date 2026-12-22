from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from app.viewings.rules import london_today
from tests.factories import (
    add_tenancy_tenant,
    archive_tenancy,
    audit_rows,
    create_deposit,
    create_inspection,
    create_membership,
    create_user,
)
from tests.fakes import FakeIdentityProvider
from tests.integration.test_conversations_api import _h, _world
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
TODAY = london_today()
ADDRESS = "Flat 2, 9 Harbour Road, Bristol BS1 4XX"


def _details(**changes: Any) -> dict[str, Any]:
    return {
        "move_out_on": TODAY.isoformat(),
        "keys_returned_on": TODAY.isoformat(),
        "keys_note": "Two sets",
        "meters_read_on": TODAY.isoformat(),
        "meter_readings": "Electric 012345",
        "deposit_response": "not_recorded",
        "deposit_returned_on": None,
        "note": "",
    } | changes


async def _ending(client: AsyncClient, w: dict[str, Any]) -> None:
    r = await client.post(
        f"/api/v1/tenancies/{w['tenancy']}/end",
        headers=w["staff"],
        json={"ended_on": (TODAY + timedelta(days=20)).isoformat(), "end_reason": "notice_given"},
    )
    assert r.status_code == 200, r.text


async def test_the_move_out_record_and_who_sees_the_forwarding_address(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    url = f"/api/v1/tenancies/{w['tenancy']}/move-out"
    # No last day yet: readable, not editable.
    empty = (await client.get(url, headers=w["staff"])).json()
    assert empty["open"] is False and empty["can_edit"] is False and empty["notice"] is None
    r = await client.put(url, headers=w["staff"], json=_details())
    assert (r.status_code, r.json()["detail"]) == (
        409,
        "Move-out details can be recorded once the tenancy has a last day",
    )

    await _ending(client, w)
    r = await client.put(url, headers=w["staff"], json=_details())
    assert r.status_code == 200, r.text
    out = r.json()
    assert (
        out["keys_returned_on"] == TODAY.isoformat() and out["meter_readings"] == "Electric 012345"
    )
    assert out["check_out"] is None

    # The tenant gives a forwarding address; the landlord never sees it.
    r = await client.put(
        f"{url}/forwarding-address", headers=w["tenant_h"], json={"address": ADDRESS}
    )
    assert r.status_code == 200, r.text
    assert r.json()["forwarding"]["address"] == ADDRESS
    assert r.json()["forwarding"]["kept_until"] == (TODAY + timedelta(days=20 + 365)).isoformat()
    assert (await client.get(url, headers=w["staff"])).json()["forwarding"]["address"] == ADDRESS
    landlord = (await client.get(url, headers=w["landlord_h"])).json()
    assert landlord["forwarding"] is None and landlord["keys_note"] == "Two sets"
    # D28: the last change was the tenant's; landlords see only the date of it.
    staff_view = (await client.get(url, headers=w["staff"])).json()
    assert staff_view["updated_by"] and staff_view["updated_at"] is not None
    assert (landlord["updated_by"], landlord["updated_at"]) == (None, None)
    assert landlord["updated_on"] == TODAY.isoformat()
    other = await client.put(
        f"/api/v1/tenancies/{w['tenancy']}/move-out/forwarding-address",
        headers=w["other_tenant_h"],
        json={"address": ADDRESS},
    )
    assert other.status_code == 404
    assert (
        await client.put(
            f"{url}/forwarding-address", headers=w["landlord_h"], json={"address": ADDRESS}
        )
    ).status_code == 403

    rows = await audit_rows(migrator_engine, w["agency"], "move_out.save")
    assert rows[0]["metadata"]["change"] == "recorded"
    assert "Two sets" not in str(rows[0]["metadata"])
    [fwd] = await audit_rows(migrator_engine, w["agency"], "move_out.forwarding")
    assert fwd["metadata"] == {"change": "given"}


async def test_the_last_change_names_who_really_made_it(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    """Activity browser test F8 (spec 9, D31): a tenant read "Agent" for a change a tenant
    made. Tenants get labels, never names: "you", "Tenant" (another tenant of the tenancy) or
    the managing side's label; the managing side gets the name; landlords get neither (D28)."""
    w = await _world(issuer, idp, migrator_engine)
    engine, agency = migrator_engine, w["agency"]
    joint = await create_user(engine, sub="sub-joint-tenant", full_name="Jo Joint")
    await create_membership(engine, agency, joint, "tenant")
    await add_tenancy_tenant(engine, agency, w["tenancy"], user_id=joint)
    joint_h = await _h(issuer, idp, engine, "tenant", agency, joint)
    url = f"/api/v1/tenancies/{w['tenancy']}/move-out"

    async def seen(headers: dict[str, str]) -> Any:
        r = await client.get(url, headers=headers)
        assert r.status_code == 200, r.text
        return r

    await _ending(client, w)
    # A change by the agency.
    assert (await client.put(url, headers=w["staff"], json=_details())).status_code == 200
    staff_name = (await seen(w["staff"])).json()["updated_by"]
    assert staff_name and staff_name not in ("Agent", "Tenant", "you")
    for headers in (w["tenant_h"], joint_h):
        r = await seen(headers)
        assert r.json()["updated_by"] == "Agent" and staff_name not in r.text

    # The tenant's own change.
    saved = await client.put(
        f"{url}/forwarding-address", headers=w["tenant_h"], json={"address": ADDRESS}
    )
    assert saved.status_code == 200 and saved.json()["updated_by"] == "you"
    assert (await seen(w["tenant_h"])).json()["updated_by"] == "you"
    other = await seen(joint_h)
    assert other.json()["updated_by"] == "Tenant" and "Tom Tenant" not in other.text
    assert (await seen(w["staff"])).json()["updated_by"] == "Tom Tenant"
    landlord = await seen(w["landlord_h"])
    assert landlord.json()["updated_by"] is None and "Tom Tenant" not in landlord.text

    # The agency changes it again.
    r = await client.put(url, headers=w["staff"], json=_details(keys_note="Three sets"))
    assert r.status_code == 200, r.text
    for headers in (w["tenant_h"], joint_h):
        assert (await seen(headers)).json()["updated_by"] == "Agent"
    assert (await seen(w["staff"])).json()["updated_by"] == staff_name


async def test_move_out_rules_and_read_only_after_archive(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine, tenancy_status="ended")
    url = f"/api/v1/tenancies/{w['tenancy']}/move-out"
    cases: list[tuple[dict[str, Any], str, str]] = [
        (
            {"keys_returned_on": (TODAY + timedelta(days=1)).isoformat()},
            "keys_returned_on",
            "A date cannot be in the future",
        ),
        ({"keys_note": "K" * 201}, "keys_note", "Enter up to 200 characters"),
        ({"meter_readings": "M" * 501}, "meter_readings", "Enter up to 500 characters"),
        (
            {"deposit_returned_on": TODAY.isoformat()},
            "deposit_returned_on",
            "Record the deposit first",
        ),
    ]
    for changes, field, message in cases:
        r = await client.put(url, headers=w["staff"], json=_details(**changes))
        assert r.status_code == 422, (changes, r.text)
        [error] = r.json()["errors"]
        assert (error["loc"][-1], error["msg"]) == (field, message)
    for h in (w["tenant_h"], w["landlord_h"]):
        assert (await client.put(url, headers=h, json=_details())).status_code == 403

    await archive_tenancy(migrator_engine, w["agency"], w["tenancy"])
    r = await client.put(url, headers=w["staff"], json=_details())
    assert (r.status_code, r.json()["detail"]) == (
        409,
        "This tenancy is archived and cannot be changed",
    )
    out = (await client.get(url, headers=w["staff"])).json()
    assert out["archived"] is True and out["can_edit"] is False and out["can_archive"] is False


async def test_the_deposit_return_date_follows_the_last_day(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    """Spec 9, D26: never before the last day (so never before the start, nor while the
    tenancy still runs), never in the future."""
    w = await _world(issuer, idp, migrator_engine)
    await create_deposit(migrator_engine, w["agency"], w["tenancy"], w["staff_user"])
    url = f"/api/v1/tenancies/{w['tenancy']}/move-out"
    await _ending(client, w)  # active, last day in 20 days
    r = await client.put(
        url, headers=w["staff"], json=_details(deposit_returned_on=TODAY.isoformat())
    )
    assert r.status_code == 422, r.text
    assert r.json()["errors"][0]["msg"] == "The return date cannot be before the tenancy's last day"

    r = await client.post(
        f"/api/v1/tenancies/{w['tenancy']}/end",
        headers=w["staff"],
        json={"ended_on": TODAY.isoformat(), "end_reason": "notice_given"},
    )
    assert r.status_code == 200 and r.json()["status"] == "ended"
    cases = [
        (TODAY - timedelta(days=1), "The return date cannot be before the tenancy's last day"),
        (TODAY.replace(year=2020), "The return date cannot be before the tenancy's last day"),
        (TODAY + timedelta(days=1), "A date cannot be in the future"),
    ]
    for day, message in cases:
        r = await client.put(
            url, headers=w["staff"], json=_details(deposit_returned_on=day.isoformat())
        )
        assert r.status_code == 422, (day, r.text)
        [error] = r.json()["errors"]
        assert (error["loc"][-1], error["msg"]) == ("deposit_returned_on", message)
    r = await client.put(
        url, headers=w["staff"], json=_details(deposit_returned_on=TODAY.isoformat())
    )
    assert r.status_code == 200, r.text
    assert r.json()["deposit"]["returned_on"] == TODAY.isoformat()


async def test_the_check_out_inspection_is_linked(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    await _ending(client, w)
    inspection = await create_inspection(
        migrator_engine,
        w["agency"],
        w["property"],
        w["staff_user"],
        tenancy_id=w["tenancy"],
        purpose="check_out",
        status="scheduled",
        planned_on=TODAY + timedelta(days=19),
    )
    out = (
        await client.get(f"/api/v1/tenancies/{w['tenancy']}/move-out", headers=w["tenant_h"])
    ).json()
    assert out["check_out"]["inspection_id"] == str(inspection)
    assert out["check_out"]["status"] == "scheduled"
    assert out["check_out"]["shared_with_tenants"] is False


async def test_erasing_a_tenant_blanks_the_forwarding_address(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    from tests.auth_helpers import bearer_for_role
    from tests.factories import create_move_out

    w = await _world(issuer, idp, migrator_engine, tenancy_status="ended")
    await create_move_out(
        migrator_engine, w["agency"], w["tenancy"], w["staff_user"], forwarding_address=ADDRESS
    )
    admin = (await bearer_for_role(issuer, idp, migrator_engine, "agency_admin", w["agency"]))[
        "headers"
    ]
    url = f"/api/v1/tenancies/{w['tenancy']}/move-out"
    assert (await client.get(url, headers=admin)).json()["forwarding"]["address"] == ADDRESS
    r = await client.post(
        f"/api/v1/people/{w['tenant']}/erase", headers=admin, json={"confirm_name": "Tom Tenant"}
    )
    assert r.status_code == 200, r.text
    forwarding = (await client.get(url, headers=admin)).json()["forwarding"]
    assert forwarding["address"] == "" and forwarding["blanked"] is True
    # D20: one audit row per tenancy blanked, ids only.
    [row] = await audit_rows(migrator_engine, w["agency"], "move_out.forwarding")
    assert (row["target_type"], row["target_id"]) == ("tenancy", str(w["tenancy"]))
    assert row["metadata"] == {"change": "blanked"} and ADDRESS not in str(row)
