from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.rent.daily import rent_agency
from tests.factories import (
    add_tenancy_tenant,
    archive_tenancy,
    audit_rows,
    create_deposit,
    create_property,
    create_rent_account,
    create_rent_entry,
    create_tenancy,
)
from tests.fakes import FakeIdentityProvider
from tests.integration.test_conversations_api import _world
from tests.integration.test_tenancies_api import _membership_status
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
START = date(2026, 1, 1)


async def test_the_managing_side_archives_an_ended_tenancy_and_tenants_lose_access(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine, tenancy_status="ended")
    # The other tenant also holds an ended tenancy here, still not archived: kept.
    second = await create_tenancy(
        migrator_engine,
        w["agency"],
        await create_property(migrator_engine, w["agency"]),
        status="ended",
    )
    await add_tenancy_tenant(
        migrator_engine, w["agency"], second, user_id=w["tenant"], is_lead=True
    )

    before = (await client.get(f"/api/v1/tenancies/{w['tenancy']}", headers=w["staff"])).json()
    assert before["archived_at"] is None and before["can_archive"] is True

    r = await client.post(f"/api/v1/tenancies/{w['tenancy']}/archive", headers=w["staff"])
    assert r.status_code == 200, r.text
    assert r.json()["archived_at"] is not None and r.json()["can_archive"] is False
    assert await _membership_status(migrator_engine, w["agency"], w["tenant"], "tenant") == "active"

    r = await client.post(f"/api/v1/tenancies/{second}/archive", headers=w["staff"])
    assert r.status_code == 200, r.text
    assert (
        await _membership_status(migrator_engine, w["agency"], w["tenant"], "tenant") == "removed"
    )

    rows = await audit_rows(migrator_engine, w["agency"], "tenancy.archive")
    assert [row["metadata"] for row in rows] == [
        {"removed_tenant_memberships": [], "by_job": False},
        {"removed_tenant_memberships": [str(w["tenant"])], "by_job": False},
    ]

    again = await client.post(f"/api/v1/tenancies/{second}/archive", headers=w["staff"])
    assert (again.status_code, again.json()["detail"]) == (
        409,
        "This tenancy is archived and cannot be changed",
    )


async def test_only_an_ended_tenancy_is_archived_and_only_by_the_managing_side(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    r = await client.post(f"/api/v1/tenancies/{w['tenancy']}/archive", headers=w["staff"])
    assert (r.status_code, r.json()["detail"]) == (409, "Only an ended tenancy can be archived")
    for h in (w["tenant_h"], w["landlord_h"]):
        r = await client.post(f"/api/v1/tenancies/{w['tenancy']}/archive", headers=h)
        assert r.status_code == 403
    r = await client.post(f"/api/v1/tenancies/{uuid4()}/archive", headers=w["staff"])
    assert r.status_code == 404


async def test_an_archived_tenancy_refuses_rent_and_deposit_writes(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine, tenancy_status="ended")
    await create_rent_account(
        migrator_engine, w["agency"], w["tenancy"], w["staff_user"], first_due_on=date.today()
    )
    await create_deposit(migrator_engine, w["agency"], w["tenancy"], w["staff_user"])
    await archive_tenancy(migrator_engine, w["agency"], w["tenancy"])
    payment = await client.post(
        f"/api/v1/tenancies/{w['tenancy']}/rent/payments",
        headers=w["staff"],
        json={
            "request_key": str(uuid4()),
            "received_on": date.today().isoformat(),
            "amount_pence": 1000,
            "method": "cash",
            "reference": "",
        },
    )
    deposit = await client.put(
        f"/api/v1/tenancies/{w['tenancy']}/deposit",
        headers=w["staff"],
        json={
            "amount_pence": 100,
            "received_on": date.today().isoformat(),
            "held_by": "landlord",
            "scheme_name": "",
            "reference": "",
            "protected_on": None,
            "information_given_on": None,
            "note": "",
        },
    )
    for r in (payment, deposit):
        assert (r.status_code, r.json()["detail"]) == (
            409,
            "This tenancy is archived and cannot be changed",
        )
    # Reading still works.
    assert (
        await client.get(f"/api/v1/tenancies/{w['tenancy']}/rent", headers=w["staff"])
    ).status_code == 200


async def test_an_archived_tenancy_offers_no_rent_actions(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    """Spec 9, D16: the flags match the 409s, so the rent page shows no write."""
    w = await _world(issuer, idp, migrator_engine, tenancy_status="ended")
    await create_rent_account(
        migrator_engine, w["agency"], w["tenancy"], w["staff_user"], first_due_on=START
    )
    entry = await create_rent_entry(
        migrator_engine,
        w["agency"],
        w["tenancy"],
        w["staff_user"],
        kind="charge",
        effective_on=START,
    )
    base = f"/api/v1/tenancies/{w['tenancy']}/rent"
    before = (await client.get(base, headers=w["staff"])).json()
    assert before["can_record"] is True and before["can_pause"] is True
    assert (await client.get(f"{base}/entries", headers=w["staff"])).json()["items"][0][
        "can_reverse"
    ] is True

    await archive_tenancy(migrator_engine, w["agency"], w["tenancy"])
    after = (await client.get(base, headers=w["staff"])).json()
    assert {k: after[k] for k in ("can_set_up", "can_change_setup", "can_record", "can_pause")} == {
        "can_set_up": False,
        "can_change_setup": False,
        "can_record": False,
        "can_pause": False,
    }
    items = (await client.get(f"{base}/entries", headers=w["staff"])).json()["items"]
    assert [(i["id"], i["can_reverse"]) for i in items] == [(str(entry), False)]


async def test_an_archived_untracked_tenancy_cannot_be_set_up(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine, tenancy_status="ended")
    await archive_tenancy(migrator_engine, w["agency"], w["tenancy"])
    r = await client.get(f"/api/v1/tenancies/{w['tenancy']}/rent", headers=w["staff"])
    assert r.json()["can_set_up"] is False


async def test_the_list_filters_archived_tenancies(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine, tenancy_status="ended")
    await archive_tenancy(migrator_engine, w["agency"], w["tenancy"])

    async def ids(**query: Any) -> set[str]:
        r = await client.get("/api/v1/tenancies", headers=w["staff"], params=query)
        assert r.status_code == 200, r.text
        return {i["id"] for i in r.json()["items"]}

    assert str(w["tenancy"]) in await ids(archived="true")
    assert str(w["tenancy"]) not in await ids(archived="false")
    assert {str(w["tenancy"]), str(w["other_tenancy"])} <= await ids()
    item = next(
        i
        for i in (await client.get("/api/v1/tenancies", headers=w["staff"])).json()["items"]
        if i["id"] == str(w["tenancy"])
    )
    assert item["archived"] is True


async def test_the_rent_job_skips_an_archived_tenancy_with_charges_still_due(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    app_engine: AsyncEngine,
) -> None:
    """Ended today and archived at once, before the job created the last charge: the job must
    not try to insert it (the insert guard would fail the whole workspace every day)."""
    w = await _world(issuer, idp, migrator_engine, tenancy_status="ended")
    await create_rent_account(
        migrator_engine, w["agency"], w["tenancy"], w["staff_user"], first_due_on=date.today()
    )
    await archive_tenancy(migrator_engine, w["agency"], w["tenancy"])
    async with app_engine.begin() as conn, AsyncSession(bind=conn) as db:
        done = await rent_agency(
            db, w["agency"], now=datetime.now(UTC) + timedelta(days=3), years=6
        )
    assert done.charges_created == 0
    async with migrator_engine.connect() as conn:
        count = (
            await conn.execute(
                text("SELECT count(*) FROM rent_entries WHERE tenancy_id = :t"),
                {"t": w["tenancy"]},
            )
        ).scalar_one()
    assert count == 0


async def test_archiving_keeps_the_access_a_pending_draft_tenancy_needs(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    """A renewal draft (or any draft) the tenant is on still needs their account and access."""
    w = await _world(issuer, idp, migrator_engine, tenancy_status="ended")
    draft = await create_tenancy(migrator_engine, w["agency"], w["property"], status="draft")
    await add_tenancy_tenant(migrator_engine, w["agency"], draft, user_id=w["tenant"], is_lead=True)
    r = await client.post(f"/api/v1/tenancies/{w['tenancy']}/archive", headers=w["staff"])
    assert r.status_code == 200, r.text
    assert await _membership_status(migrator_engine, w["agency"], w["tenant"], "tenant") == "active"
