from datetime import date, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import bearer_for_role
from tests.factories import (
    add_tenancy_tenant,
    audit_rows,
    create_agency,
    create_landlord_link,
    create_membership,
    create_property,
    create_self_managed_workspace,
    create_tenancy,
    create_user,
    set_agreement_state,
)
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
START = (date.today() + timedelta(days=30)).isoformat()


async def _staff(
    issuer: FakeIssuer, idp: FakeIdentityProvider, engine: AsyncEngine, agency: UUID
) -> dict[str, str]:
    headers: dict[str, str] = (await bearer_for_role(issuer, idp, engine, "agency_staff", agency))[
        "headers"
    ]
    return headers


async def _agreements(engine: AsyncEngine, tenancy: UUID) -> list[tuple[Any, ...]]:
    async with engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT status, landlord_approval_required, jurisdiction, cancel_reason "
                "FROM agreements WHERE tenancy_id = :t ORDER BY created_at"
            ),
            {"t": tenancy},
        )
        return [tuple(r) for r in rows]


@pytest.mark.parametrize(("authority", "required"), [("landlord", True), ("agency", False)])
async def test_creating_a_draft_creates_its_agreement(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    authority: str,
    required: bool,
) -> None:
    agency = await create_agency(migrator_engine)
    prop = await create_property(
        migrator_engine, agency, approval_authority=authority, jurisdiction="wales"
    )
    h = await _staff(issuer, idp, migrator_engine, agency)
    r = await client.post(
        "/api/v1/tenancies",
        headers=h,
        json={
            "property_id": str(prop),
            "start_date": START,
            "rent_pence": 100000,
            "rent_frequency": "monthly",
        },
    )
    assert r.status_code == 201, r.text
    assert r.json()["agreement_status"] == "awaiting_agency_upload"
    tenancy = UUID(r.json()["id"])
    assert await _agreements(migrator_engine, tenancy) == [
        ("awaiting_agency_upload", required, "wales", None)
    ]
    assert "agreement.create" in [a["action"] for a in await audit_rows(migrator_engine, agency)]
    listed = (await client.get(f"/api/v1/tenancies?property_id={prop}", headers=h)).json()
    assert [i["agreement_status"] for i in listed["items"]] == ["awaiting_agency_upload"]


async def test_a_self_managed_draft_never_needs_landlord_approval(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    owner = await create_user(migrator_engine)
    workspace, _ = await create_self_managed_workspace(migrator_engine, owner)
    prop = await create_property(migrator_engine, workspace)
    await create_landlord_link(migrator_engine, workspace, prop, owner)
    h = (await bearer_for_role(issuer, idp, migrator_engine, "owner_landlord", workspace))[
        "headers"
    ]
    r = await client.post(
        "/api/v1/tenancies",
        headers=h,
        json={
            "property_id": str(prop),
            "start_date": START,
            "rent_pence": 90000,
            "rent_frequency": "monthly",
        },
    )
    assert r.status_code == 201, r.text
    assert (await _agreements(migrator_engine, UUID(r.json()["id"])))[0][1] is False


async def test_activation_waits_for_the_completed_agreement(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    agency = await create_agency(migrator_engine)
    prop = await create_property(migrator_engine, agency)
    tenancy = await create_tenancy(migrator_engine, agency, prop)
    tenant = await create_user(migrator_engine)
    await create_membership(migrator_engine, agency, tenant, "applicant")
    await add_tenancy_tenant(migrator_engine, agency, tenancy, user_id=tenant, is_lead=True)
    h = await _staff(issuer, idp, migrator_engine, agency)
    for status in ("awaiting_agency_upload", "awaiting_other_signature"):
        if status != "awaiting_agency_upload":
            await set_agreement_state(migrator_engine, agency, tenancy, status)
        r = await client.post(f"/api/v1/tenancies/{tenancy}/activate", headers=h)
        assert r.status_code == 409
        assert r.json()["detail"] == (
            "The tenancy agreement must be completed before the tenancy can start"
        )
    async with migrator_engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        executed = (
            await conn.execute(
                text(
                    "SELECT current_file_id FROM agreement_signers s JOIN agreements a "
                    "ON a.id = s.agreement_id WHERE a.tenancy_id = :t"
                ),
                {"t": tenancy},
            )
        ).scalar_one()
        await conn.execute(
            text(
                "UPDATE agreements SET status = 'completed', completed_at = now(), "
                "executed_file_id = :f WHERE tenancy_id = :t"
            ),
            {"f": executed, "t": tenancy},
        )
    r = await client.post(f"/api/v1/tenancies/{tenancy}/activate", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["agreement_status"] == "completed"


async def test_an_untouched_draft_is_deleted_with_its_agreement(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    agency = await create_agency(migrator_engine)
    tenancy = await create_tenancy(
        migrator_engine, agency, await create_property(migrator_engine, agency)
    )
    h = await _staff(issuer, idp, migrator_engine, agency)
    assert (await client.get(f"/api/v1/tenancies/{tenancy}", headers=h)).json()[
        "delete_cancels"
    ] is False
    r = await client.delete(f"/api/v1/tenancies/{tenancy}", headers=h)
    assert r.status_code == 204
    assert await _agreements(migrator_engine, tenancy) == []
    assert (await client.get(f"/api/v1/tenancies/{tenancy}", headers=h)).status_code == 404


async def test_a_draft_whose_agreement_has_files_is_cancelled_instead(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    agency = await create_agency(migrator_engine)
    prop = await create_property(migrator_engine, agency)
    tenancy = await create_tenancy(migrator_engine, agency, prop)
    tenant = await create_user(migrator_engine)
    await add_tenancy_tenant(migrator_engine, agency, tenancy, user_id=tenant, is_lead=True)
    await set_agreement_state(migrator_engine, agency, tenancy, "awaiting_tenant_signature")
    h = await _staff(issuer, idp, migrator_engine, agency)
    assert (await client.get(f"/api/v1/tenancies/{tenancy}", headers=h)).json()[
        "delete_cancels"
    ] is True
    r = await client.delete(f"/api/v1/tenancies/{tenancy}", headers=h)
    assert r.status_code == 204
    body = (await client.get(f"/api/v1/tenancies/{tenancy}", headers=h)).json()
    assert body["delete_cancels"] is False  # no longer a draft
    assert body["status"] == "cancelled" and body["cancelled_at"] is not None
    assert body["agreement_status"] == "cancelled" and len(body["tenants"]) == 1
    assert await _agreements(migrator_engine, tenancy) == [
        ("cancelled", False, "england", "The draft tenancy was cancelled")
    ]
    actions = [a["action"] for a in await audit_rows(migrator_engine, agency)]
    assert "tenancy.cancel" in actions and "agreement.cancel" in actions
    for method, suffix, json in (
        ("PATCH", "", {"rent_pence": 5}),
        ("PUT", "/tenants", {"tenants": []}),
        ("POST", "/activate", None),
        ("DELETE", "", None),
    ):
        refused = await client.request(
            method, f"/api/v1/tenancies/{tenancy}{suffix}", headers=h, json=json
        )
        assert refused.status_code == 409, (method, suffix)
    # The property can take a new draft (a cancelled tenancy blocks nothing).
    listed = (await client.get("/api/v1/tenancies?status=cancelled", headers=h)).json()
    assert [i["id"] for i in listed["items"]] == [str(tenancy)]


async def test_the_tenants_are_locked_once_the_agreement_is_out_for_signing(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    agency = await create_agency(migrator_engine)
    tenancy = await create_tenancy(
        migrator_engine, agency, await create_property(migrator_engine, agency)
    )
    tenant = await create_user(migrator_engine)
    await create_membership(migrator_engine, agency, tenant, "applicant")
    await add_tenancy_tenant(migrator_engine, agency, tenancy, user_id=tenant, is_lead=True)
    h = await _staff(issuer, idp, migrator_engine, agency)
    body = {"tenants": [{"user_id": str(tenant), "is_lead": True}]}
    assert (
        await client.put(f"/api/v1/tenancies/{tenancy}/tenants", headers=h, json=body)
    ).status_code == 200
    await set_agreement_state(migrator_engine, agency, tenancy, "awaiting_tenant_signature")
    r = await client.put(f"/api/v1/tenancies/{tenancy}/tenants", headers=h, json=body)
    assert r.status_code == 409 and "sent for signing" in r.json()["detail"]


async def test_a_draft_whose_agreement_is_completed_is_cancelled_and_the_agreement_kept(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    agency = await create_agency(migrator_engine)
    tenancy = await create_tenancy(
        migrator_engine, agency, await create_property(migrator_engine, agency)
    )
    tenant = await create_user(migrator_engine)
    await create_membership(migrator_engine, agency, tenant, "applicant")
    await add_tenancy_tenant(migrator_engine, agency, tenancy, user_id=tenant, is_lead=True)
    await set_agreement_state(migrator_engine, agency, tenancy, "completed")
    h = await _staff(issuer, idp, migrator_engine, agency)
    assert (await client.get(f"/api/v1/tenancies/{tenancy}", headers=h)).json()[
        "delete_cancels"
    ] is True
    body = {"tenants": [{"user_id": str(tenant), "is_lead": True}]}
    locked = await client.put(f"/api/v1/tenancies/{tenancy}/tenants", headers=h, json=body)
    assert locked.status_code == 409
    assert "cancel a completed one" not in locked.json()["detail"]
    assert "cancel this draft tenancy" in locked.json()["detail"]
    r = await client.delete(f"/api/v1/tenancies/{tenancy}", headers=h)
    assert r.status_code == 204, r.text
    out = (await client.get(f"/api/v1/tenancies/{tenancy}", headers=h)).json()
    assert out["status"] == "cancelled" and out["cancelled_at"] is not None
    assert out["agreement_status"] == "completed"
    assert await _agreements(migrator_engine, tenancy) == [("completed", False, "england", None)]
    actions = [a["action"] for a in await audit_rows(migrator_engine, agency)]
    assert "tenancy.cancel" in actions and "agreement.cancel" not in actions


async def test_a_draft_with_only_an_earlier_cancelled_agreement_says_delete_cancels(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    agency = await create_agency(migrator_engine)
    tenancy = await create_tenancy(
        migrator_engine, agency, await create_property(migrator_engine, agency)
    )
    tenant = await create_user(migrator_engine)
    await add_tenancy_tenant(migrator_engine, agency, tenancy, user_id=tenant, is_lead=True)
    ids = await set_agreement_state(migrator_engine, agency, tenancy, "agency_draft_uploaded")
    h = await _staff(issuer, idp, migrator_engine, agency)
    r = await client.post(
        f"/api/v1/agreements/{ids['agreement']}/cancel", headers=h, json={"reason": "Wrong form"}
    )
    assert r.status_code == 200, r.text
    body = (await client.get(f"/api/v1/tenancies/{tenancy}", headers=h)).json()
    assert body["agreement_status"] == "awaiting_agency_upload"
    assert body["delete_cancels"] is True
    assert (await client.delete(f"/api/v1/tenancies/{tenancy}", headers=h)).status_code == 204
    after = (await client.get(f"/api/v1/tenancies/{tenancy}", headers=h)).json()
    assert after["status"] == "cancelled"
