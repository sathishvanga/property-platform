import argparse
import asyncio
import json
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app import cli
from app.core.config import Settings
from app.people.retention import purge_applications
from tests.factories import (
    add_application_person,
    audit_rows,
    create_agency,
    create_application,
    create_application_check,
    create_listing,
    create_membership,
    create_property,
    create_user,
)

pytestmark = pytest.mark.integration
NOW = datetime(2027, 6, 1, 3, 0, tzinfo=UTC)
DAYS = 180


async def _ended(
    engine: AsyncEngine, agency: UUID, listing: UUID, lead: UUID, status: str, age_days: int
) -> UUID:
    application = await create_application(
        engine, agency, listing, lead, status=status, lead_full_name="Amelia Grant"
    )
    column = "decided_at" if status in ("rejected", "approved") else "withdrawn_at"
    async with engine.begin() as conn:
        await conn.execute(
            text(
                f"UPDATE applications SET {column} = :t, message = 'Hello', "  # noqa: S608
                "decision_reason = 'Poor references', pets_detail = 'A dog' WHERE id = :a"
            ),
            {"t": NOW - timedelta(days=age_days), "a": application},
        )
    return application


async def _world(engine: AsyncEngine) -> dict[str, Any]:
    agency = await create_agency(engine)
    listing = await create_listing(
        engine, agency, await create_property(engine, agency), status="published"
    )
    old_lead = await create_user(engine)
    await create_membership(engine, agency, old_lead, "applicant")
    keeps_lead = await create_user(engine)
    await create_membership(engine, agency, keeps_lead, "applicant")
    old_rejected = await _ended(engine, agency, listing, old_lead, "rejected", DAYS + 1)
    old_withdrawn = await _ended(engine, agency, listing, old_lead, "withdrawn", DAYS + 30)
    joint = await add_application_person(
        engine,
        agency,
        old_rejected,
        kind="joint_applicant",
        full_name="Sam Grant",
        email="sam@example.com",
        employment_status="employed",
        annual_income_pence=100,
    )
    await create_application_check(
        engine, agency, joint, "right_to_rent", status="failed", checked_by=old_lead
    )
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE application_checks SET note = 'Visa expired' "
                "WHERE application_person_id = :p"
            ),
            {"p": joint},
        )
    keeps_old = await _ended(engine, agency, listing, keeps_lead, "rejected", DAYS + 5)
    keeps_recent = await _ended(engine, agency, listing, keeps_lead, "withdrawn", DAYS - 1)
    approved_old = await _ended(engine, agency, listing, await create_user(engine), "approved", 900)
    submitted = await create_application(engine, agency, listing, await create_user(engine))
    # Exact boundary: NOW - 180d is kept, one second older is purged. A recent rejection is kept.
    edge_kept = await _ended(engine, agency, listing, await create_user(engine), "rejected", DAYS)
    edge_purged = await _ended(
        engine, agency, listing, await create_user(engine), "withdrawn", DAYS
    )
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE applications SET withdrawn_at = withdrawn_at - interval '1 second' "
                "WHERE id = :a"
            ),
            {"a": edge_purged},
        )
    recent_rejected = await _ended(
        engine, agency, listing, await create_user(engine), "rejected", 3
    )
    return {
        "agency": agency,
        "old_lead": old_lead,
        "keeps_lead": keeps_lead,
        "purged": {old_rejected, old_withdrawn, keeps_old, edge_purged},
        "kept": {keeps_recent, approved_old, submitted, edge_kept, recent_rejected},
        "old_rejected": old_rejected,
    }


async def _applications(engine: AsyncEngine, ids: set[UUID]) -> dict[UUID, tuple[Any, ...]]:
    async with engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT a.id, a.erased_at IS NOT NULL, a.message, a.decision_reason, "
                "a.pets_detail, "
                "array_agg(p.full_name ORDER BY p.kind) "
                "FROM applications a JOIN application_people p ON p.application_id = a.id "
                "WHERE a.id = ANY(:ids) GROUP BY a.id"
            ),
            {"ids": list(ids)},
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


async def test_purge_blanks_only_expired_ended_applications(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    world = await _world(migrator_engine)
    purged = await purge_applications(app_engine, retention_days=DAYS, now=NOW)
    assert purged >= 4  # other tests' agencies may hold expired rows too
    rows = await _applications(migrator_engine, world["purged"] | world["kept"])
    for application in world["purged"]:
        erased, message, reason, pets, names = rows[application]
        assert (erased, message) == (True, None) and pets in ("", None) and set(names) == {""}
        assert reason in ("", None)  # seeded as "Poor references"
    for application in world["kept"]:
        assert rows[application][0] is False and rows[application][1] in ("Hello", None)
    async with migrator_engine.connect() as conn:
        joint = (
            await conn.execute(
                text(
                    "SELECT p.email, p.employment_status, p.annual_income_pence, c.note "
                    "FROM application_people p JOIN application_checks c "
                    "ON c.application_person_id = p.id WHERE p.application_id = :a"
                ),
                {"a": world["old_rejected"]},
            )
        ).one()
    assert tuple(joint) == (None, None, None, None)
    audits = await audit_rows(migrator_engine, world["agency"], "application.purge")
    assert {a["target_id"] for a in audits} == {str(i) for i in world["purged"]}
    assert all(a["actor_user_id"] is None for a in audits)
    assert all(a["metadata"] == {"retention_days": DAYS} for a in audits)
    # Lead with nothing left loses the applicant membership; the other lead keeps it.
    assert await _applicant_status(migrator_engine, world["agency"], world["old_lead"]) == "removed"
    assert (
        await _applicant_status(migrator_engine, world["agency"], world["keeps_lead"]) == "active"
    )
    async with migrator_engine.connect() as conn:
        flags = dict(
            (
                await conn.execute(
                    text(
                        "SELECT user_id, removed_by_retention FROM memberships "
                        "WHERE agency_id = :a AND user_id = ANY(:u)"
                    ),
                    {"a": world["agency"], "u": [world["old_lead"], world["keeps_lead"]]},
                )
            ).all()
        )
    assert flags == {world["old_lead"]: True, world["keeps_lead"]: False}
    async with migrator_engine.connect() as conn:
        users = (
            await conn.execute(
                text("SELECT count(*) FROM users WHERE id = ANY(:u)"),
                {"u": [world["old_lead"], world["keeps_lead"]]},
            )
        ).scalar_one()
    assert users == 2  # users are never deleted

    again = await purge_applications(app_engine, retention_days=DAYS, now=NOW)
    assert again == 0
    assert len(await audit_rows(migrator_engine, world["agency"], "application.purge")) == 4


async def test_cli_purge_applications_runs_as_app_user(
    migrator_engine: AsyncEngine,
    settings: Settings,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    agency = await create_agency(migrator_engine)
    listing = await create_listing(
        migrator_engine, agency, await create_property(migrator_engine, agency), status="published"
    )
    application = await _ended(
        migrator_engine, agency, listing, await create_user(migrator_engine), "rejected", 10_000
    )
    # The job must run as the runtime role, so row-level security applies to it.
    assert "purge-applications" in cli.APP_USER_COMMANDS
    assert "purge-applications" not in {"seed-agency", "set-app-user-password"}
    seen: list[str] = []
    real = cli.create_async_engine

    def spy(url: Any, **kw: Any) -> Any:
        seen.append(str(url))
        return real(url, **kw)

    monkeypatch.setattr(cli, "create_async_engine", spy)
    await cli._run(argparse.Namespace(command="purge-applications"), settings)
    assert seen == [settings.database_url]
    assert json.loads(capsys.readouterr().out)["purged"] >= 1
    rows = await _applications(migrator_engine, {application})
    assert rows[application][0] is True
    await cli._run(argparse.Namespace(command="purge-applications"), settings)
    assert json.loads(capsys.readouterr().out) == {
        "purged": 0,
        "viewings_purged": 0,
        "agreements_purged": 0,
        "conversations_purged": 0,
        "unsent_attachments_purged": 0,
        "notifications_deleted": 0,
        "deliveries_deleted": 0,
        "cases_purged": 0,
        "complaints_purged": 0,
        "staged_evidence_purged": 0,
        "inspections_purged": 0,
        "unused_inspection_files_purged": 0,
        "tenancies_ended": 0,
        "rent_charges_created": 0,
        "rent_accounts_purged": 0,
        "rent_deposits_purged": 0,
        "rent_deductions_purged": 0,
        "rent_reminders_sent": 0,
        "rent_alerts": 0,
        "rent_reminder_emails_failed": 0,
        "tenancies_archived": 0,
        "forwarding_addresses_blanked": 0,
        "move_outs_purged": 0,
        "renewal_reminders_sent": 0,
        "renewal_reminder_emails_failed": 0,
        "report_ip_hashes_cleared": 0,
        "reports_deleted": 0,
    }


async def test_maintenance_function_returns_ids_only_to_app_user(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    agency = await create_agency(migrator_engine)
    async with app_engine.connect() as conn:
        ids = set((await conn.execute(text("SELECT agencies_for_maintenance()"))).scalars())
        visible = (await conn.execute(text("SELECT count(*) FROM agencies"))).scalar_one()
    assert agency in ids and visible == 0


async def test_maintenance_function_works_for_a_non_superuser_owner(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    """The test migrator is a superuser; RDS's is not. The agencies_owner_select policy is what
    lets a non-superuser owner (subject to row-level security) read every agency."""
    agency = await create_agency(migrator_engine)
    call = text("SELECT agencies_for_maintenance()")
    async with migrator_engine.connect() as conn:
        trans = await conn.begin()
        try:
            await conn.execute(text("CREATE ROLE b13_fn_owner NOSUPERUSER NOBYPASSRLS NOLOGIN"))
            await conn.execute(text("GRANT app_migrator TO b13_fn_owner"))
            await conn.execute(text("GRANT SELECT ON agencies TO b13_fn_owner"))
            await conn.execute(text("GRANT USAGE ON SCHEMA public TO b13_fn_owner"))
            await conn.execute(
                text("ALTER FUNCTION agencies_for_maintenance() OWNER TO b13_fn_owner")
            )
            await conn.execute(text("SET LOCAL ROLE app_user"))
            assert agency in set((await conn.execute(call)).scalars())

            # RED: without the owner policy the non-superuser owner sees no agencies
            await conn.execute(text("RESET ROLE"))
            await conn.execute(text("DROP POLICY agencies_owner_select ON agencies"))
            await conn.execute(text("SET LOCAL ROLE app_user"))
            assert set((await conn.execute(call)).scalars()) == set()
        finally:
            await trans.rollback()


async def test_cli_purge_times_out_and_fails(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio

    async def slow(*_a: Any, **_k: Any) -> int:
        await asyncio.sleep(10)
        return 0

    monkeypatch.setattr(cli, "purge_applications", slow)
    tiny = settings.model_copy(update={"purge_timeout_seconds": 0.05})
    with pytest.raises(TimeoutError):
        await cli._run(argparse.Namespace(command="purge-applications"), tiny)


async def test_main_exits_non_zero_on_timeout_and_keeps_committed_agencies(
    migrator_engine: AsyncEngine,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    import asyncio
    import sys

    async def slow_after_first(engine: AsyncEngine, *, retention_days: int, **_k: Any) -> int:
        done = await purge_applications_real(engine, retention_days=retention_days, now=NOW)
        await asyncio.sleep(10)
        return done

    purge_applications_real = purge_applications
    agency = await create_agency(migrator_engine)
    listing = await create_listing(
        migrator_engine, agency, await create_property(migrator_engine, agency), status="published"
    )
    application = await _ended(
        migrator_engine, agency, listing, await create_user(migrator_engine), "rejected", 10_000
    )
    monkeypatch.setattr(cli, "purge_applications", slow_after_first)
    monkeypatch.setattr(
        cli, "get_settings", lambda: settings.model_copy(update={"purge_timeout_seconds": 3})
    )
    monkeypatch.setattr(sys, "argv", ["app.cli", "purge-applications"])
    with pytest.raises(SystemExit) as exc:
        await asyncio.to_thread(cli.main)
    assert exc.value.code == 1
    assert "timed out" in capsys.readouterr().err
    assert (await _applications(migrator_engine, {application}))[application][0] is True


async def test_purge_agency_touches_only_its_own_agency_even_without_rls(
    migrator_engine: AsyncEngine,
) -> None:
    """The migrator bypasses RLS here, so only the explicit agency predicate keeps one agency's
    purge (and its audit rows) from reaching another agency's applications."""
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.people.retention import purge_agency

    mine, other = await create_agency(migrator_engine), await create_agency(migrator_engine)
    listing_o = await create_listing(
        migrator_engine, other, await create_property(migrator_engine, other), status="published"
    )
    theirs = await _ended(
        migrator_engine, other, listing_o, await create_user(migrator_engine), "rejected", 10_000
    )
    async with AsyncSession(migrator_engine) as db, db.begin():
        assert await purge_agency(db, mine, retention_days=DAYS, now=NOW) == 0
    assert (await _applications(migrator_engine, {theirs}))[theirs][0] is False
    assert await audit_rows(migrator_engine, other, "application.purge") == []


async def test_purge_keeps_the_membership_of_a_lead_who_reapplies_meanwhile(
    migrator_engine: AsyncEngine, app_engine: AsyncEngine
) -> None:
    """Final review M1: the lead re-applies (membership touched, new application) while the
    purge runs. The purge must see the new application and keep the applicant membership."""
    agency = await create_agency(migrator_engine)
    listing = await create_listing(
        migrator_engine, agency, await create_property(migrator_engine, agency), status="published"
    )
    lead = await create_user(migrator_engine)
    await create_membership(migrator_engine, agency, lead, "applicant")
    await _ended(migrator_engine, agency, listing, lead, "rejected", DAYS + 1)

    async with migrator_engine.connect() as applying:
        await applying.begin()
        # What apply does: grant_membership upserts the row, then the application is inserted.
        await applying.execute(
            text("UPDATE memberships SET updated_at = now() WHERE agency_id = :a AND user_id = :u"),
            {"a": agency, "u": lead},
        )
        await applying.execute(
            text(
                "INSERT INTO applications (agency_id, listing_id, property_id, lead_user_id, "
                "status, move_in_date) SELECT :a, l.id, l.property_id, :u, 'submitted', "
                "current_date + 30 FROM listings l WHERE l.id = :l"
            ),
            {"a": agency, "u": lead, "l": listing},
        )
        purge = asyncio.create_task(purge_applications(app_engine, retention_days=DAYS, now=NOW))
        try:
            for _ in range(200):
                async with migrator_engine.connect() as conn:
                    waiting = (
                        await conn.execute(
                            text(
                                "SELECT count(*) FROM pg_stat_activity "
                                "WHERE usename = 'app_user' AND wait_event_type = 'Lock'"
                            )
                        )
                    ).scalar_one()
                if waiting:
                    break
                await asyncio.sleep(0.02)
            else:
                raise AssertionError("purge never waited for the membership row")
        finally:
            await applying.commit()
            await purge
    async with migrator_engine.connect() as conn:
        status = (
            await conn.execute(
                text(
                    "SELECT m.status FROM memberships m JOIN roles r ON r.id = m.role_id "
                    "WHERE m.agency_id = :a AND m.user_id = :u AND r.key = 'applicant'"
                ),
                {"a": agency, "u": lead},
            )
        ).scalar_one()
    assert status == "active"
