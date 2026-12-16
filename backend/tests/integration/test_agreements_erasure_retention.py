from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.agreements.retention import kept_until, purge_agreements
from tests.auth_helpers import bearer_for_role
from tests.factories import (
    add_tenancy_tenant,
    audit_rows,
    create_agency,
    create_membership,
    create_property,
    create_tenancy,
    create_user,
    set_agreement_state,
)
from tests.fakes import FakeDocumentStore, FakeIdentityProvider
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration


async def _scoped(engine: AsyncEngine, agency: UUID, sql: str, **params: object) -> Any:
    """Run one statement in the agency's scope; the rows for a SELECT, else None."""
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        result = await conn.execute(text(sql), params)
        return [tuple(r) for r in result] if result.returns_rows else None


async def _agreement(
    engine: AsyncEngine,
    status: str,
    *,
    ended_on: date | None = None,
    cancelled_days_ago: int = 0,
    tenancy_cancelled_at: datetime | None = None,
) -> dict[str, Any]:
    """A tenant (applicant member) and their agreement in `status`; a completed one's tenancy
    is activated and, with `ended_on`, ended, or, with `tenancy_cancelled_at`, left a draft
    and cancelled then; a cancelled one was cancelled that long ago."""
    agency = await create_agency(engine)
    prop = await create_property(engine, agency)
    start = (ended_on or date.today()) - timedelta(days=400)
    tenancy = await create_tenancy(engine, agency, prop, start_date=start)
    tenant = await create_user(engine, full_name="Tess Tenant")
    await create_membership(engine, agency, tenant, "applicant")
    await add_tenancy_tenant(engine, agency, tenancy, user_id=tenant, is_lead=True)
    target = "completed" if status == "completed" else "awaiting_tenant_signature"
    ids = await set_agreement_state(engine, agency, tenancy, target)
    await _scoped(
        engine,
        agency,
        "INSERT INTO agreement_events (agency_id, agreement_id, action, reason) "
        "VALUES (:a, :ag, 'request_correction', 'Unsigned page')",
        a=agency,
        ag=ids["agreement"],
    )
    await _scoped(
        engine,
        agency,
        "INSERT INTO agreement_signers (agency_id, agreement_id, party, label, status) "
        "VALUES (:a, :ag, 'other', 'Guarantor Gail', 'awaiting')",
        a=agency,
        ag=ids["agreement"],
    )
    if status == "completed" and tenancy_cancelled_at is not None:
        await _scoped(
            engine,
            agency,
            "UPDATE tenancies SET status = 'cancelled', cancelled_at = :c WHERE id = :t",
            c=tenancy_cancelled_at,
            t=tenancy,
        )
    elif status == "completed":
        await _scoped(
            engine,
            agency,
            "UPDATE tenancies SET status = 'active', activated_at = now() WHERE id = :t",
            t=tenancy,
        )
        if ended_on is not None:
            await _scoped(
                engine,
                agency,
                "UPDATE tenancies SET status = 'ended', ended_on = :e, end_reason = 'other' "
                "WHERE id = :t",
                e=ended_on,
                t=tenancy,
            )
    if status == "cancelled":
        await _scoped(
            engine,
            agency,
            "UPDATE agreements SET status = 'cancelled', cancelled_at = :c, "
            "cancel_reason = 'Tenant withdrew' WHERE id = :ag",
            c=datetime.now(UTC) - timedelta(days=cancelled_days_ago),
            ag=ids["agreement"],
        )
    return {"agency": agency, "tenancy": tenancy, "tenant": tenant, **ids}


async def _admin(
    issuer: FakeIssuer, idp: FakeIdentityProvider, engine: AsyncEngine, agency: UUID
) -> dict[str, str]:
    headers: dict[str, str] = (await bearer_for_role(issuer, idp, engine, "agency_admin", agency))[
        "headers"
    ]
    return headers


async def test_a_signer_of_an_agreement_in_progress_cannot_be_erased(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _agreement(migrator_engine, "open")
    h = await _admin(issuer, idp, migrator_engine, w["agency"])
    person = (await client.get(f"/api/v1/people/{w['tenant']}", headers=h)).json()
    assert person["erase_blockers"] == ["open_agreement"] and person["can_erase"] is False
    r = await client.post(
        f"/api/v1/people/{w['tenant']}/erase", headers=h, json={"confirm_name": "Tess Tenant"}
    )
    assert r.status_code == 409
    assert "signing a tenancy agreement that is still in progress" in r.json()["detail"]


async def test_erasure_keeps_a_signed_agreement_and_says_until_when(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    ended = date(2026, 3, 1)
    w = await _agreement(migrator_engine, "completed", ended_on=ended)
    h = await _admin(issuer, idp, migrator_engine, w["agency"])
    person = (await client.get(f"/api/v1/people/{w['tenant']}", headers=h)).json()
    assert person["erase_blockers"] == [] and person["can_erase"] is True
    assert person["erase_notice"] == "A signed agreement must be kept until 1 March 2032"
    before = await _scoped(
        migrator_engine,
        w["agency"],
        "SELECT id, display_filename, object_key, signer_id FROM agreement_files "
        "WHERE agreement_id = :ag ORDER BY id",
        ag=w["agreement"],
    )
    r = await client.post(
        f"/api/v1/people/{w['tenant']}/erase", headers=h, json={"confirm_name": "Tess Tenant"}
    )
    assert r.status_code == 200, r.text
    assert r.json()["erased"] is True
    after = await _scoped(
        migrator_engine,
        w["agency"],
        "SELECT id, display_filename, object_key, signer_id FROM agreement_files "
        "WHERE agreement_id = :ag ORDER BY id",
        ag=w["agreement"],
    )
    assert after == before
    erase = (await audit_rows(migrator_engine, w["agency"], "person.erase"))[0]
    assert erase["metadata"]["agreements_kept"] == 1


async def test_the_notice_for_a_cancelled_agreement_and_a_running_tenancy(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _agreement(migrator_engine, "cancelled", cancelled_days_ago=10)
    h = await _admin(issuer, idp, migrator_engine, w["agency"])
    until = (datetime.now(UTC) - timedelta(days=10) + timedelta(days=180)).date()
    person = (await client.get(f"/api/v1/people/{w['tenant']}", headers=h)).json()
    assert person["erase_notice"] == (
        f"A signed agreement must be kept until {until.day} {until:%B %Y}"
    )
    running = await _agreement(migrator_engine, "completed")
    h = await _admin(issuer, idp, migrator_engine, running["agency"])
    person = (await client.get(f"/api/v1/people/{running['tenant']}", headers=h)).json()
    assert person["erase_notice"] == (
        "A signed agreement must be kept until 6 years after the tenancy ends"
    )


def test_kept_until_handles_leap_days() -> None:
    args = {"cancelled_at": None, "years": 6, "cancelled_days": 180}
    assert kept_until(
        status="completed", tenancy_status="ended", ended_on=date(2028, 2, 29), **args
    ) == date(2034, 2, 28)
    assert kept_until(status="completed", tenancy_status="active", ended_on=None, **args) is None


def test_a_completed_agreement_on_a_cancelled_tenancy_is_kept_6_years_from_the_cancellation() -> (
    None
):
    args = {"cancelled_at": None, "ended_on": None, "years": 6, "cancelled_days": 180}
    assert kept_until(
        status="completed",
        tenancy_status="cancelled",
        tenancy_cancelled_at=datetime(2028, 2, 29, 15, 0, tzinfo=UTC),
        **args,
    ) == date(2034, 2, 28)
    assert kept_until(
        status="completed",
        tenancy_status="cancelled",
        tenancy_cancelled_at=datetime(2026, 5, 4, 9, 0, tzinfo=UTC),
        **args,
    ) == date(2032, 5, 4)


async def test_the_notice_for_a_completed_agreement_on_a_cancelled_tenancy(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _agreement(
        migrator_engine, "completed", tenancy_cancelled_at=datetime(2026, 5, 4, 9, 0, tzinfo=UTC)
    )
    h = await _admin(issuer, idp, migrator_engine, w["agency"])
    person = (await client.get(f"/api/v1/people/{w['tenant']}", headers=h)).json()
    assert person["erase_blockers"] == [] and person["can_erase"] is True
    assert person["erase_notice"] == "A signed agreement must be kept until 4 May 2032"


async def test_the_daily_purge_deletes_expired_agreement_files_only(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    app_engine: AsyncEngine,
    migrator_engine: AsyncEngine,
) -> None:
    today = date.today()
    old = await _agreement(migrator_engine, "completed", ended_on=today - timedelta(days=7 * 366))
    recent = await _agreement(
        migrator_engine, "completed", ended_on=today - timedelta(days=5 * 365)
    )
    stale = await _agreement(migrator_engine, "cancelled", cancelled_days_ago=200)
    fresh = await _agreement(migrator_engine, "cancelled", cancelled_days_ago=10)
    now = datetime.now(UTC)
    old_cancelled_draft = await _agreement(
        migrator_engine, "completed", tenancy_cancelled_at=now - timedelta(days=7 * 366)
    )
    recent_cancelled_draft = await _agreement(
        migrator_engine, "completed", tenancy_cancelled_at=now - timedelta(days=5 * 365)
    )
    store = FakeDocumentStore()
    store.delete_failures = 1  # the first agreement's first delete fails: retried next run
    first = await purge_agreements(app_engine, store, years=6, cancelled_days=180)
    second = await purge_agreements(app_engine, store, years=6, cancelled_days=180)
    third = await purge_agreements(app_engine, store, years=6, cancelled_days=180)
    assert (first, second, third) == (2, 1, 0)
    for w, purged in (
        (old, True),
        (stale, True),
        (old_cancelled_draft, True),
        (recent, False),
        (fresh, False),
        (recent_cancelled_draft, False),
    ):
        rows = await _scoped(
            migrator_engine,
            w["agency"],
            "SELECT purged_at IS NOT NULL, display_filename, object_key FROM agreement_files "
            "WHERE agreement_id = :ag",
            ag=w["agreement"],
        )
        assert all(r[0] is purged for r in rows), w
        if purged:
            assert {r[1] for r in rows} == {""}
            assert {r[2] for r in rows} <= set(store.deleted)
            signers = await _scoped(
                migrator_engine,
                w["agency"],
                "SELECT label FROM agreement_signers WHERE agreement_id = :ag AND party = 'other'",
                ag=w["agreement"],
            )
            assert signers == [("",)]
            reasons = await _scoped(
                migrator_engine,
                w["agency"],
                "SELECT count(*) FROM agreement_events WHERE agreement_id = :ag "
                "AND reason IS NOT NULL",
                ag=w["agreement"],
            )
            assert reasons == [(0,)]
            assert [a["action"] for a in await audit_rows(migrator_engine, w["agency"])].count(
                "agreement.purge"
            ) == 1
    h = await _admin(issuer, idp, migrator_engine, old["agency"])
    body = (await client.get(f"/api/v1/agreements/{old['agreement']}", headers=h)).json()
    assert body["files_purged"] is True
    assert all(f["purged"] and f["display_filename"] == "" for f in body["files"])
    r = await client.get(
        f"/api/v1/agreements/{old['agreement']}/files/{old['executed']}/download", headers=h
    )
    assert r.status_code == 409 and "retention" in r.json()["detail"]
