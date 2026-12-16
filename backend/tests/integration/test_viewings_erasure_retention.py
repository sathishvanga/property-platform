from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.people import erasure
from app.people.retention import purge_applications, purge_viewings
from tests.auth_helpers import bearer_for_role
from tests.factories import (
    audit_rows,
    create_agency,
    create_application,
    create_listing,
    create_membership,
    create_property,
    create_user,
    create_viewing,
)
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
NOW = datetime(2027, 6, 1, 3, 0, tzinfo=UTC)
DAYS = 180
NAME = "Amelia Grant"


@pytest.fixture(autouse=True)
def _no_retry_delay(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(erasure, "RETRY_DELAYS_SECONDS", (0.0, 0.0, 0.0))


async def _listing(engine: AsyncEngine) -> tuple[UUID, UUID]:
    agency = await create_agency(engine)
    listing = await create_listing(
        engine, agency, await create_property(engine, agency), status="published"
    )
    return agency, listing


async def _viewings(engine: AsyncEngine, agency: UUID, ids: list[UUID]) -> dict[UUID, Any]:
    async with engine.connect() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        rows = await conn.execute(
            text(
                "SELECT id, status, starts_at IS NOT NULL, message, staff_note, "
                "erased_at IS NOT NULL FROM viewings WHERE id = ANY(:ids)"
            ),
            {"ids": ids},
        )
        return {r[0]: tuple(r[1:]) for r in rows}


async def _applicant_status(engine: AsyncEngine, agency: UUID, user: UUID) -> str:
    async with engine.connect() as conn:
        status: str = (
            await conn.execute(
                text(
                    "SELECT m.status FROM memberships m JOIN roles r ON r.id = m.role_id "
                    "WHERE m.agency_id = :a AND m.user_id = :u AND r.key = 'applicant'"
                ),
                {"a": agency, "u": user},
            )
        ).scalar_one()
    return status


# ---- Erasure --------------------------------------------------------------------------------


@pytest.mark.parametrize("status", ["requested", "scheduled"])
async def test_an_open_viewing_blocks_erasure(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    status: str,
) -> None:
    agency, listing = await _listing(migrator_engine)
    person = await create_user(migrator_engine, full_name=NAME)
    await create_membership(migrator_engine, agency, person, "applicant")
    await create_viewing(migrator_engine, agency, listing, person, status=status)
    admin = (await bearer_for_role(issuer, idp, migrator_engine, "agency_admin", agency))["headers"]
    body = (await client.get(f"/api/v1/people/{person}", headers=admin)).json()
    assert (body["can_erase"], body["erase_blockers"]) == (False, ["open_viewing"])
    r = await client.post(
        f"/api/v1/people/{person}/erase", headers=admin, json={"confirm_name": NAME}
    )
    assert r.status_code == 409
    assert r.json()["detail"] == "This person's data can't be erased: they have an open viewing"


async def test_erasure_blanks_ended_viewings_and_keeps_their_dates_and_outcomes(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    agency, listing = await _listing(migrator_engine)
    person = await create_user(migrator_engine, full_name=NAME)
    await create_membership(migrator_engine, agency, person, "applicant")
    attended = await create_viewing(
        migrator_engine, agency, listing, person, status="attended", staff_note="Keen"
    )
    cancelled = await create_viewing(
        migrator_engine, agency, listing, person, status="cancelled", staff_note="Moved away"
    )
    someone_else = await create_viewing(
        migrator_engine, agency, listing, await create_user(migrator_engine), staff_note="Other"
    )
    admin = (await bearer_for_role(issuer, idp, migrator_engine, "agency_admin", agency))["headers"]
    r = await client.post(
        f"/api/v1/people/{person}/erase", headers=admin, json={"confirm_name": NAME}
    )
    assert r.status_code == 200, r.text
    rows = await _viewings(migrator_engine, agency, [attended, cancelled, someone_else])
    assert rows[attended] == ("attended", True, None, None, True)
    assert rows[cancelled] == ("cancelled", False, None, None, True)
    assert rows[someone_else] == (
        "requested",
        False,
        "Could I see it on a Saturday?",
        "Other",
        False,
    )
    erase = (await audit_rows(migrator_engine, agency, "person.erase"))[-1]
    assert erase["metadata"]["viewings_erased"] == 2


# ---- Retention ------------------------------------------------------------------------------


async def _ended(
    engine: AsyncEngine, agency: UUID, listing: UUID, user: UUID, status: str, age_days: float
) -> UUID:
    return await create_viewing(
        engine,
        agency,
        listing,
        user,
        status=status,
        ended_at=NOW - timedelta(days=age_days),
        staff_note="Internal",
    )


async def test_retention_blanks_only_viewings_that_ended_before_the_period(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    agency, listing = await _listing(migrator_engine)

    async def person() -> UUID:
        return await create_user(migrator_engine)

    purged = {
        await _ended(migrator_engine, agency, listing, await person(), "attended", DAYS + 1),
        await _ended(migrator_engine, agency, listing, await person(), "no_show", DAYS + 30),
        await _ended(migrator_engine, agency, listing, await person(), "cancelled", DAYS + 0.01),
    }
    kept = {
        await _ended(migrator_engine, agency, listing, await person(), "attended", DAYS),
        await _ended(migrator_engine, agency, listing, await person(), "cancelled", DAYS - 1),
        await create_viewing(migrator_engine, agency, listing, await person()),
        await create_viewing(
            migrator_engine,
            agency,
            listing,
            await person(),
            status="scheduled",
            starts_at=NOW - timedelta(days=400),  # never given an outcome: still open
        ),
    }
    assert await purge_viewings(app_engine, retention_days=DAYS, now=NOW) == len(purged)
    rows = await _viewings(migrator_engine, agency, [*purged, *kept])
    for viewing in purged:
        assert rows[viewing][2:] == (None, None, True), viewing
    for viewing in kept:
        assert rows[viewing][4] is False, viewing
    audited = await audit_rows(migrator_engine, agency, "viewing.purge")
    assert {UUID(a["target_id"]) for a in audited} == purged
    assert all(a["metadata"] == {} and a["actor_user_id"] is None for a in audited)
    assert await purge_viewings(app_engine, retention_days=DAYS, now=NOW) == 0  # idempotent


async def test_a_viewing_keeps_the_applicant_membership_until_it_is_purged(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    agency, listing = await _listing(migrator_engine)
    # Only ever asked for a viewing: removed once that viewing is purged.
    viewer = await create_user(migrator_engine)
    await create_membership(migrator_engine, agency, viewer, "applicant")
    await _ended(migrator_engine, agency, listing, viewer, "attended", DAYS + 1)
    # An old rejected application, and a viewing that ended recently: kept for now.
    recent = await create_user(migrator_engine)
    await create_membership(migrator_engine, agency, recent, "applicant")
    application = await create_application(
        migrator_engine, agency, listing, recent, status="rejected"
    )
    async with migrator_engine.begin() as conn:
        await conn.execute(
            text("UPDATE applications SET decided_at = :t WHERE id = :a"),
            {"t": NOW - timedelta(days=DAYS + 5), "a": application},
        )
    await _ended(migrator_engine, agency, listing, recent, "no_show", 3)
    # An open viewing keeps the membership, however old.
    waiting = await create_user(migrator_engine)
    await create_membership(migrator_engine, agency, waiting, "applicant")
    await create_viewing(migrator_engine, agency, listing, waiting)

    await purge_applications(app_engine, retention_days=DAYS, now=NOW)
    await purge_viewings(app_engine, retention_days=DAYS, now=NOW)
    assert await _applicant_status(migrator_engine, agency, viewer) == "removed"
    assert await _applicant_status(migrator_engine, agency, recent) == "active"
    assert await _applicant_status(migrator_engine, agency, waiting) == "active"
    async with migrator_engine.connect() as conn:
        flag = (
            await conn.execute(
                text(
                    "SELECT removed_by_retention FROM memberships WHERE agency_id = :a "
                    "AND user_id = :u"
                ),
                {"a": agency, "u": viewer},
            )
        ).scalar_one()
    assert flag is True  # so the person may ask again later


# ---- Blanked viewings stay blank ------------------------------------------------------------


async def _note_and_outcome_at(engine: AsyncEngine, agency: UUID, viewing: UUID) -> Any:
    async with engine.connect() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        return (
            await conn.execute(
                text("SELECT status, staff_note, outcome_at FROM viewings WHERE id = :v"),
                {"v": viewing},
            )
        ).one()


async def test_correcting_a_blanked_viewing_keeps_it_blank_and_keeps_its_end_time(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    app_engine: AsyncEngine,
    migrator_engine: AsyncEngine,
) -> None:
    agency, listing = await _listing(migrator_engine)
    viewing = await _ended(
        migrator_engine, agency, listing, await create_user(migrator_engine), "attended", DAYS + 1
    )
    assert await purge_viewings(app_engine, retention_days=DAYS, now=NOW) == 1
    before = await _note_and_outcome_at(migrator_engine, agency, viewing)
    admin = (await bearer_for_role(issuer, idp, migrator_engine, "agency_admin", agency))["headers"]
    r = await client.post(
        f"/api/v1/viewings/{viewing}/outcome",
        headers=admin,
        json={"outcome": "no_show", "note": "About the erased person"},
    )
    assert r.status_code == 200, r.text
    after = await _note_and_outcome_at(migrator_engine, agency, viewing)
    assert (after[0], after[1]) == ("no_show", None)
    assert after[2] == before[2]  # the retention clock is not restarted


async def test_correcting_an_outcome_does_not_restart_the_retention_clock(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    agency, listing = await _listing(migrator_engine)
    viewing = await _ended(
        migrator_engine, agency, listing, await create_user(migrator_engine), "attended", 10
    )
    before = await _note_and_outcome_at(migrator_engine, agency, viewing)
    admin = (await bearer_for_role(issuer, idp, migrator_engine, "agency_admin", agency))["headers"]
    r = await client.post(
        f"/api/v1/viewings/{viewing}/outcome",
        headers=admin,
        json={"outcome": "no_show", "note": "Corrected"},
    )
    assert r.status_code == 200, r.text
    after = await _note_and_outcome_at(migrator_engine, agency, viewing)
    assert tuple(after) == ("no_show", "Corrected", before[2])
