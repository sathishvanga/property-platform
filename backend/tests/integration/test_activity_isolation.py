"""Who sees which activity (spec D2, D4, D6, D9): other workspaces, other tenants, landlords,
tenants and signed-out callers; content never leaks; purged rows drop out."""

from datetime import date, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import bearer_for_role
from tests.factories import (
    _scoped,
    create_agency,
    create_inspection,
    create_inspection_update,
    create_issue,
    create_notice,
    create_property,
    create_rent_account,
    create_rent_entry,
    create_tenancy,
)
from tests.fakes import FakeIdentityProvider
from tests.integration.test_activity_api import (
    SECRETS,
    TODAY,
    add_agreement_event,
    all_items,
    full_world,
)
from tests.integration.test_conversations_api import _world
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration


async def test_another_workspace_sees_nothing(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await full_world(issuer, idp, migrator_engine)
    other = await create_agency(migrator_engine)
    other_prop = await create_property(migrator_engine, other)
    await create_tenancy(migrator_engine, other, other_prop, status="active")
    outsider = (await bearer_for_role(issuer, idp, migrator_engine, "agency_admin", other))[
        "headers"
    ]
    items = await all_items(client, outsider)
    assert items and {i["property_id"] for i in items} == {str(other_prop)}
    for params in ({"tenancy_id": str(w["tenancy"])}, {"property_id": str(w["property"])}):
        r = await client.get("/api/v1/activity", headers=outsider, params=params)
        assert r.status_code == 404, params
    # And the first workspace never sees the outsider's property.
    mine = await all_items(client, w["staff"])
    assert str(other_prop) not in {i["property_id"] for i in mine}


async def test_another_tenant_sees_nothing_of_this_tenancy(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await full_world(issuer, idp, migrator_engine)
    items = await all_items(client, w["other_tenant_h"])
    assert {i["tenancy_id"] for i in items} == {str(w["other_tenancy"])}
    r = await client.get(
        "/api/v1/activity", headers=w["other_tenant_h"], params={"tenancy_id": str(w["tenancy"])}
    )
    assert r.status_code == 404


async def test_the_tenant_sees_their_tenancy_without_landlord_only_rows(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await full_world(issuer, idp, migrator_engine)
    # A property-level issue (no tenancy) is the landlord's and the agency's, not the tenant's.
    await create_issue(migrator_engine, w["agency"], w["property"], w["landlord"])
    r = await client.get("/api/v1/activity", headers=w["tenant_h"], params={"limit": 50})
    assert r.status_code == 200
    for secret in SECRETS:
        assert secret not in r.text
    items = r.json()["items"]
    texts = {i["text"] for i in items}
    assert {i["tenancy_id"] for i in items} == {str(w["tenancy"])}
    assert "Inspection INS-00002 requested" not in texts  # landlords and the agency only
    assert any(t.startswith("Inspection INS-00001 booked for") for t in texts)
    assert "Issue ISS-00002 reported" not in texts
    assert "Payment of £850.00 recorded" in texts
    r = await client.get(
        "/api/v1/activity", headers=w["tenant_h"], params={"property_id": str(w["property"])}
    )
    assert r.status_code == 404


async def test_the_landlord_sees_only_their_properties(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await full_world(issuer, idp, migrator_engine)
    r = await client.get("/api/v1/activity", headers=w["landlord_h"], params={"limit": 50})
    assert r.status_code == 200
    for secret in SECRETS:
        assert secret not in r.text
    items = r.json()["items"]
    assert items and {i["property_id"] for i in items} == {str(w["property"])}
    assert "Inspection INS-00002 requested" in {i["text"] for i in items}
    r = await client.get(
        "/api/v1/activity",
        headers=w["landlord_h"],
        params={"tenancy_id": str(w["other_tenancy"])},
    )
    assert r.status_code == 404
    r = await client.get(
        "/api/v1/activity",
        headers=w["landlord_h"],
        params={"property_id": str(w["other_property"])},
    )
    assert r.status_code == 404


async def test_signed_out_is_401(client: AsyncClient) -> None:
    assert (await client.get("/api/v1/activity")).status_code == 401


async def test_purged_rows_drop_out(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await full_world(issuer, idp, migrator_engine)
    a = w["agency"]
    async with migrator_engine.begin() as conn:
        await _scoped(conn, a)
        await conn.execute(
            text(
                "UPDATE rent_entries SET purged_at = now(), note = '', reference = '', "
                "reversal_reason = '' WHERE tenancy_id = :t AND amount_pence = 85000"
            ),
            {"t": w["tenancy"]},
        )
        await conn.execute(
            text("UPDATE issues SET purged_at = now(), title = '', description = '' WHERE id = :i"),
            {"i": w["issue"]},
        )
    texts = {i["text"] for i in await all_items(client, w["staff"])}
    assert "Payment of £850.00 recorded" not in texts
    assert "Payment of £400.00 recorded" in texts
    assert not any(t.startswith("Issue ISS-00001") for t in texts)


async def test_a_new_rent_payment_in_another_workspace_stays_there(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    """Row-level security under the union: same amounts, two workspaces, no crossing."""
    first: dict[str, Any] = await full_world(issuer, idp, migrator_engine)
    second = await create_agency(migrator_engine)
    prop = await create_property(migrator_engine, second)
    tenancy = await create_tenancy(migrator_engine, second, prop, status="active")
    staff = await bearer_for_role(issuer, idp, migrator_engine, "agency_staff", second)
    await create_rent_account(migrator_engine, second, tenancy, staff["user"])
    await create_rent_entry(migrator_engine, second, tenancy, staff["user"], amount_pence=85000)
    await create_inspection(
        migrator_engine,
        second,
        prop,
        staff["user"],
        tenancy_id=tenancy,
        planned_on=TODAY + timedelta(days=3),
    )
    second_items = await all_items(client, staff["headers"])
    assert {i["tenancy_id"] for i in second_items if i["tenancy_id"]} == {str(tenancy)}
    first_items = await all_items(client, first["staff"])
    assert str(tenancy) not in {i["tenancy_id"] for i in first_items}


async def _busy_tenancy(engine: AsyncEngine, w: dict[str, Any], tenancy: Any) -> None:
    """An issue, an inspection, a payment and a notice on `tenancy`."""
    a, staff = w["agency"], w["staff_user"]
    await create_issue(engine, a, w["property"], w["landlord"], tenancy_id=tenancy)
    await create_inspection(
        engine, a, w["property"], staff, tenancy_id=tenancy, planned_on=TODAY + timedelta(days=5)
    )
    await create_rent_account(engine, a, tenancy, staff)
    await create_rent_entry(engine, a, tenancy, staff, amount_pence=77700)
    await create_notice(engine, a, tenancy, staff, last_day=TODAY + timedelta(days=30))


async def test_a_tenant_sees_nothing_of_earlier_or_later_tenancies_on_the_same_property(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    a, prop = w["agency"], w["property"]
    earlier = await create_tenancy(
        migrator_engine, a, prop, status="ended", start_date=date(2024, 1, 1)
    )
    later = await create_tenancy(
        migrator_engine, a, prop, status="draft", start_date=TODAY + timedelta(days=400)
    )
    for other in (earlier, later):
        await _busy_tenancy(migrator_engine, w, other)
    staff_items = await all_items(client, w["staff"], property_id=str(prop))
    for other in (earlier, later):
        kinds = {i["category"] for i in staff_items if i["tenancy_id"] == str(other)}
        assert {"issues", "inspections", "rent", "move_out"} <= kinds, other
    items = await all_items(client, w["tenant_h"])
    assert items
    assert {i["tenancy_id"] for i in items} == {str(w["tenancy"])}
    for other in (earlier, later):
        r = await client.get(
            "/api/v1/activity", headers=w["tenant_h"], params={"tenancy_id": str(other)}
        )
        assert r.status_code == 404, other


async def test_a_tenant_never_sees_missed_or_published_inspections(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await full_world(issuer, idp, migrator_engine)
    a, staff = w["agency"], w["staff_user"]
    visit = await create_inspection(
        migrator_engine,
        a,
        w["property"],
        staff,
        tenancy_id=w["tenancy"],
        planned_on=TODAY + timedelta(days=2),
    )
    await create_inspection_update(
        migrator_engine, a, visit, staff, kind="missed", visibility="landlords"
    )
    await create_inspection_update(
        migrator_engine,
        a,
        visit,
        staff,
        kind="published",
        visibility="landlords",
        body="",
        report_version=1,
    )
    landlord = {i["text"] for i in await all_items(client, w["landlord_h"])}
    assert "Inspection INS-00003 marked as missed" in landlord
    assert "Inspection INS-00003 report published" in landlord
    tenant = await all_items(client, w["tenant_h"])
    texts = {i["text"] for i in tenant}
    assert any(t.startswith("Inspection INS-00003 booked for") for t in texts)
    assert not any("marked as missed" in t or "report published" in t for t in texts)


async def test_an_applicant_sees_only_their_own_agreement(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine, tenancy_status="draft", tenant_role="applicant")
    a = w["agency"]
    await add_agreement_event(migrator_engine, a, w["tenancy"], "release")
    await add_agreement_event(migrator_engine, a, w["other_tenancy"], "release")
    await add_agreement_event(migrator_engine, a, w["other_tenancy"], "complete")
    items = await all_items(client, w["tenant_h"])
    agreements = [i for i in items if i["category"] == "agreements"]
    assert [i["text"] for i in agreements] == ["Agreement sent for signing"]
    assert {i["tenancy_id"] for i in items} == {str(w["tenancy"])}
    assert str(w["other_tenancy"]) not in {i["link_id"] for i in items}
