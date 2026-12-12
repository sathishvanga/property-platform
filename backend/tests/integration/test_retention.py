import argparse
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
            text(f"UPDATE applications SET {column} = :t, message = 'Hello' WHERE id = :a"),  # noqa: S608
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
    return {
        "agency": agency,
        "old_lead": old_lead,
        "keeps_lead": keeps_lead,
        "purged": {old_rejected, old_withdrawn, keeps_old},
        "kept": {keeps_recent, approved_old, submitted},
        "old_rejected": old_rejected,
    }


async def _applications(engine: AsyncEngine, ids: set[UUID]) -> dict[UUID, tuple[Any, ...]]:
    async with engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT a.id, a.erased_at IS NOT NULL, a.message, a.decision_reason, "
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
    assert purged >= 3  # other tests' agencies may hold expired rows too
    rows = await _applications(migrator_engine, world["purged"] | world["kept"])
    for application in world["purged"]:
        erased, message, reason, names = rows[application]
        assert (erased, message) == (True, None) and set(names) == {""}
        assert reason in ("", None)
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
        users = (
            await conn.execute(
                text("SELECT count(*) FROM users WHERE id = ANY(:u)"),
                {"u": [world["old_lead"], world["keeps_lead"]]},
            )
        ).scalar_one()
    assert users == 2  # users are never deleted

    again = await purge_applications(app_engine, retention_days=DAYS, now=NOW)
    assert again == 0
    assert len(await audit_rows(migrator_engine, world["agency"], "application.purge")) == 3


async def test_cli_purge_applications_runs_as_app_user(
    migrator_engine: AsyncEngine, settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    agency = await create_agency(migrator_engine)
    listing = await create_listing(
        migrator_engine, agency, await create_property(migrator_engine, agency), status="published"
    )
    application = await _ended(
        migrator_engine, agency, listing, await create_user(migrator_engine), "rejected", 10_000
    )
    await cli._run(argparse.Namespace(command="purge-applications"), settings)
    assert json.loads(capsys.readouterr().out)["purged"] >= 1
    rows = await _applications(migrator_engine, {application})
    assert rows[application][0] is True
    await cli._run(argparse.Namespace(command="purge-applications"), settings)
    assert json.loads(capsys.readouterr().out) == {"purged": 0}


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
