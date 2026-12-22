import argparse
import asyncio
import json
import subprocess
import sys
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app import cli
from app.access import resources
from app.auth.deps import AuthState, Ctx
from app.core import maintenance
from app.core.config import Settings
from app.core.db import set_db_scope
from app.core.maintenance import PurgeIncomplete
from app.notifications.service import deliver_in
from app.rent import reminder_job
from app.rent import service as rent_service
from app.rent.reminder_job import ReminderJob, remind_agency, run_reminders
from app.rent.reminders import Timings
from app.rent.schemas import RentSetupIn
from app.tenancies.resolver import TenancyResolver
from app.viewings.rules import LONDON, london_today
from tests.factories import (
    add_tenancy_tenant,
    audit_rows,
    create_agency,
    create_membership,
    create_property,
    create_reminder_settings,
    create_rent_account,
    create_rent_entry,
    create_self_managed_workspace,
    create_tenancy,
    create_user,
    set_user_erased,
)
from tests.fakes import FakeEmailSender
from tests.integration.test_messages_erasure_retention import _one

pytestmark = pytest.mark.integration
TODAY = london_today()


async def _world(engine: AsyncEngine, **settings: Any) -> dict[str, Any]:
    """A workspace with reminders on (counted from long ago unless `enabled_on` is given)
    and the staff member who sets up tracking."""
    agency = await create_agency(engine)
    staff = await create_user(engine, sub=f"sub-{uuid4()}")
    await create_membership(engine, agency, staff, "agency_staff")
    if settings.pop("reminders", True):
        await create_reminder_settings(engine, agency, staff, **settings)
    return {"agency": agency, "staff": staff, "outbox": FakeEmailSender()}


async def _tenant(
    engine: AsyncEngine, w: dict[str, Any], tenancy: UUID, *, lead: bool = False
) -> UUID:
    user = await create_user(
        engine, sub=f"sub-{uuid4()}", email=f"t-{uuid4().hex[:8]}@example.test"
    )
    await create_membership(engine, w["agency"], user, "tenant")
    await add_tenancy_tenant(engine, w["agency"], tenancy, user_id=user, is_lead=lead)
    return user


async def _tenancy(
    engine: AsyncEngine,
    w: dict[str, Any],
    dues: list[date],
    *,
    tracked_since: datetime | None = None,
    tenant: bool = True,
    frequency: str = "monthly",
    first_due_on: date | None = None,
) -> dict[str, Any]:
    """An active tenancy tracked since `tracked_since` (90 days ago by default) with one live
    charge per due date and, by default, one current tenant."""
    tenancy = await create_tenancy(
        engine,
        w["agency"],
        await create_property(engine, w["agency"]),
        status="active",
        start_date=TODAY - timedelta(days=400),
        rent_frequency=frequency,
    )
    await create_rent_account(
        engine,
        w["agency"],
        tenancy,
        w["staff"],
        first_due_on=first_due_on or TODAY - timedelta(days=400),
    )
    since = tracked_since or datetime.now(UTC) - timedelta(days=90)
    await _one(
        engine,
        w["agency"],
        "UPDATE rent_accounts SET created_at = :c WHERE tenancy_id = :t RETURNING tenancy_id",
        c=since,
        t=tenancy,
    )
    charges = {
        due: await create_rent_entry(
            engine, w["agency"], tenancy, None, kind="charge", effective_on=due
        )
        for due in dues
    }
    out: dict[str, Any] = {"tenancy": tenancy, "charges": charges}
    if tenant:
        out["tenant"] = await _tenant(engine, w, tenancy, lead=True)
    return out


def _noon(day: date) -> datetime:
    return datetime.combine(day, time(12), tzinfo=LONDON)


async def _run(engine: AsyncEngine, w: dict[str, Any], now: datetime) -> ReminderJob:
    """The job for this workspace only (the test database is shared), then its emails."""
    async with AsyncSession(engine) as db:
        async with db.begin():
            done = await remind_agency(db, w["agency"], now=now)
        await deliver_in(db, w["agency"], w["outbox"], "http://test", done.pending)
    return done.job


async def _types(engine: AsyncEngine, w: dict[str, Any], user: UUID) -> list[str]:
    rows = await _one(
        engine,
        w["agency"],
        "SELECT type FROM notifications WHERE recipient_user_id = :u ORDER BY created_at, type",
        u=user,
    )
    return [r[0] for r in rows]


async def _kinds(engine: AsyncEngine, w: dict[str, Any], charge: UUID) -> set[str]:
    rows = await _one(
        engine, w["agency"], "SELECT kind FROM rent_reminders WHERE entry_id = :e", e=charge
    )
    return {r[0] for r in rows}


async def _log(engine: AsyncEngine, w: dict[str, Any], user: UUID) -> list[str]:
    rows = await _one(
        engine,
        w["agency"],
        "SELECT status FROM notification_log WHERE recipient_user_id = :u ORDER BY created_at",
        u=user,
    )
    return [r[0] for r in rows]


async def test_each_reminder_goes_once_at_its_time_and_the_managing_side_is_alerted_once(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    w = await _world(migrator_engine)
    due = TODAY + timedelta(days=10)
    t = await _tenancy(migrator_engine, w, [due])
    sent = []
    for offset in (-4, -3, -3, 2, 3, 3, 13, 14, 15, 31, 40):
        job = await _run(app_engine, w, _noon(due + timedelta(days=offset)))
        sent.append((offset, job.reminders_sent, job.alerts))
    assert [s for s in sent if s[1] or s[2]] == [(-3, 1, 0), (3, 1, 1), (14, 1, 0)]
    assert await _types(migrator_engine, w, t["tenant"]) == [
        "rent.due_soon",
        "rent.unpaid",
        "rent.unpaid",
    ]
    assert await _types(migrator_engine, w, w["staff"]) == ["rent.arrears"]
    assert await _kinds(migrator_engine, w, t["charges"][due]) == {
        "before",
        "after",
        "final",
        "alert",
    }
    emails = w["outbox"].sent
    assert [e.type for e in emails] == ["rent.due_soon", "rent.unpaid", "rent.unpaid"]
    # No amount in the text, and the due date is not spelled out in any subject (a bare day
    # number would clash with other digits, e.g. day 1 and "1 day").
    due_forms = (f"{due.day} {due:%B}", f"{due.day} {due:%b}", f"{due:%d/%m}", due.isoformat())
    assert all("£" not in e.text and not any(f in e.subject for f in due_forms) for e in emails)
    assert await _log(migrator_engine, w, t["tenant"]) == ["sent", "sent", "sent"]
    audits = await audit_rows(migrator_engine, w["agency"], "rent.reminders")
    assert [a["metadata"] for a in audits] == [
        {"reminders_sent": 1, "alerts": 0, "tenancies": 1},
        {"reminders_sent": 1, "alerts": 1, "tenancies": 1},
        {"reminders_sent": 1, "alerts": 0, "tenancies": 1},
    ]


async def test_nothing_for_a_charge_covered_reversed_or_due_before_tracking_or_reminders(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    w = await _world(migrator_engine, after_days=1, enabled_on=TODAY - timedelta(days=1))
    soon, yesterday, old = (
        TODAY + timedelta(days=3),
        TODAY - timedelta(days=1),
        TODAY - timedelta(days=5),
    )
    paid = await _tenancy(migrator_engine, w, [soon])
    await create_rent_entry(migrator_engine, w["agency"], paid["tenancy"], w["staff"])
    ahead = await _tenancy(migrator_engine, w, [soon])
    await create_rent_entry(
        migrator_engine, w["agency"], ahead["tenancy"], w["staff"], kind="opening_credit"
    )
    part = await _tenancy(migrator_engine, w, [soon])
    await create_rent_entry(
        migrator_engine, w["agency"], part["tenancy"], w["staff"], amount_pence=1000_00
    )
    reversed_ = await _tenancy(migrator_engine, w, [soon])
    await _one(
        migrator_engine,
        w["agency"],
        "UPDATE rent_entries SET reversed_at = now(), reversed_by = :s, "
        "reversal_reason = 'Wrong date' WHERE id = :c RETURNING id",
        s=w["staff"],
        c=reversed_["charges"][soon],
    )
    # Old arrears from before reminders were turned on: no flood on the first run.
    arrears = await _tenancy(migrator_engine, w, [old])
    # Tracking set up today with a charge dated yesterday: due before tracking was set up.
    backdated = await _tenancy(migrator_engine, w, [yesterday], tracked_since=datetime.now(UTC))
    control = await _tenancy(migrator_engine, w, [yesterday])

    job = await _run(app_engine, w, datetime.now(UTC))
    assert (job.reminders_sent, job.alerts) == (2, 1)
    assert await _types(migrator_engine, w, part["tenant"]) == ["rent.due_soon"]
    assert await _types(migrator_engine, w, control["tenant"]) == ["rent.unpaid"]
    for quiet in (paid, ahead, reversed_, arrears, backdated):
        assert await _types(migrator_engine, w, quiet["tenant"]) == []


async def test_paused_ended_off_and_people_who_are_not_current_tenants_get_nothing(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    w = await _world(migrator_engine)
    late = TODAY - timedelta(days=4)
    paused = await _tenancy(migrator_engine, w, [late])
    await _one(
        migrator_engine,
        w["agency"],
        "UPDATE rent_accounts SET reminders_paused_at = now(), reminders_paused_by = :s "
        "WHERE tenancy_id = :t RETURNING tenancy_id",
        s=w["staff"],
        t=paused["tenancy"],
    )
    ended = await _tenancy(migrator_engine, w, [late])
    await _one(
        migrator_engine,
        w["agency"],
        "UPDATE tenancies SET status = 'ended', ended_on = :e, end_reason = 'other' "
        "WHERE id = :t RETURNING id",
        e=TODAY,
        t=ended["tenancy"],
    )
    household = await _tenancy(migrator_engine, w, [late])
    erased = await _tenant(migrator_engine, w, household["tenancy"])
    await set_user_erased(migrator_engine, erased)
    removed = await _tenant(migrator_engine, w, household["tenancy"])
    await _one(
        migrator_engine,
        w["agency"],
        "UPDATE memberships SET status = 'removed' WHERE user_id = :u RETURNING id",
        u=removed,
    )
    await add_tenancy_tenant(
        migrator_engine,
        w["agency"],
        household["tenancy"],
        invite_full_name="Ivy Invited",
        invite_email="ivy@example.test",
    )
    # On the tenancy, but a tenant of another workspace only.
    elsewhere = await create_user(migrator_engine, sub=f"sub-{uuid4()}")
    await create_membership(
        migrator_engine, await create_agency(migrator_engine), elsewhere, "tenant"
    )
    await add_tenancy_tenant(migrator_engine, w["agency"], household["tenancy"], user_id=elsewhere)
    # A landlord of the workspace gets nothing either.
    landlord = await create_user(migrator_engine, sub=f"sub-{uuid4()}")
    await create_membership(migrator_engine, w["agency"], landlord, "landlord")

    job = await _run(app_engine, w, datetime.now(UTC))
    assert job.reminders_sent == 1
    assert await _types(migrator_engine, w, household["tenant"]) == ["rent.unpaid"]
    for user in (paused["tenant"], ended["tenant"], erased, removed, elsewhere, landlord):
        assert await _types(migrator_engine, w, user) == []
    assert [e.to for e in w["outbox"].sent] == [
        (
            await _one(
                migrator_engine,
                w["agency"],
                "SELECT email FROM users WHERE id = :u",
                u=household["tenant"],
            )
        )[0][0]
    ]
    [(recipients,)] = await _one(
        migrator_engine,
        w["agency"],
        "SELECT recipients FROM rent_reminders WHERE entry_id = :e AND kind = 'after'",
        e=household["charges"][late],
    )
    assert recipients == 1

    # Reminders off for the workspace, or never set up: nothing at all.
    for settings in ({"enabled": False}, {"reminders": False}):
        quiet = await _world(migrator_engine, **settings)
        t = await _tenancy(migrator_engine, quiet, [late])
        assert await _run(app_engine, quiet, datetime.now(UTC)) == ReminderJob()
        assert await _types(migrator_engine, quiet, t["tenant"]) == []


async def test_an_opted_out_tenant_keeps_the_in_app_entry_and_a_failed_email_is_not_retried(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    w = await _world(migrator_engine)
    late = TODAY - timedelta(days=3)
    opted_out = await _tenancy(migrator_engine, w, [late])
    await _one(
        migrator_engine,
        w["agency"],
        "INSERT INTO notification_preferences (user_id, category, email_enabled) "
        "VALUES (:u, 'rent', false) RETURNING user_id",
        u=opted_out["tenant"],
    )
    await _run(app_engine, w, datetime.now(UTC))
    assert await _types(migrator_engine, w, opted_out["tenant"]) == ["rent.unpaid"]
    assert await _log(migrator_engine, w, opted_out["tenant"]) == ["suppressed"]
    assert w["outbox"].sent == []

    failing = await _tenancy(migrator_engine, w, [late])
    w["outbox"].fail_next = 1
    await _run(app_engine, w, datetime.now(UTC))
    assert await _log(migrator_engine, w, failing["tenant"]) == ["failed"]
    # The next run (the same day or later) sends nothing again: at most once.
    for days in (0, 1, 2):
        await _run(app_engine, w, datetime.now(UTC) + timedelta(days=days))
    assert await _types(migrator_engine, w, failing["tenant"]) == ["rent.unpaid"]
    assert await _log(migrator_engine, w, failing["tenant"]) == ["failed"]
    assert w["outbox"].sent == []


async def test_after_missed_runs_only_the_latest_reminder_goes_and_one_message_per_run(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    w = await _world(migrator_engine)
    missed = TODAY - timedelta(days=20)
    too_old = TODAY - timedelta(days=31)
    t = await _tenancy(migrator_engine, w, [missed])
    old = await _tenancy(migrator_engine, w, [too_old])
    weekly = await _tenancy(
        migrator_engine,
        w,
        [TODAY - timedelta(days=17), TODAY - timedelta(days=10), TODAY - timedelta(days=4)],
    )
    job = await _run(app_engine, w, datetime.now(UTC))
    assert await _kinds(migrator_engine, w, t["charges"][missed]) == {"final", "alert"}
    assert await _kinds(migrator_engine, w, old["charges"][too_old]) == set()
    assert [await _kinds(migrator_engine, w, c) for c in weekly["charges"].values()] == [
        {"final", "alert"},
        {"after", "alert"},
        {"after", "alert"},
    ]
    # One message per kind per run, however many charges it covers.
    assert await _types(migrator_engine, w, weekly["tenant"]) == ["rent.unpaid"]
    assert await _types(migrator_engine, w, w["staff"]) == ["rent.arrears", "rent.arrears"]
    assert await _types(migrator_engine, w, old["tenant"]) == []
    assert (job.reminders_sent, job.alerts) == (4, 4)


async def test_the_alert_goes_to_every_manager_once_the_person_who_set_up_has_left(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    w = await _world(migrator_engine)
    t = await _tenancy(migrator_engine, w, [TODAY - timedelta(days=3)])
    admin = await create_user(migrator_engine, sub=f"sub-{uuid4()}")
    await create_membership(migrator_engine, w["agency"], admin, "agency_admin")
    other_staff = await create_user(migrator_engine, sub=f"sub-{uuid4()}")
    await create_membership(migrator_engine, w["agency"], other_staff, "agency_staff")
    await _one(
        migrator_engine,
        w["agency"],
        "UPDATE memberships SET status = 'removed' WHERE user_id = :u RETURNING id",
        u=w["staff"],
    )
    await _run(app_engine, w, datetime.now(UTC))
    assert await _types(migrator_engine, w, w["staff"]) == []
    for manager in (admin, other_staff):
        assert await _types(migrator_engine, w, manager) == ["rent.arrears"]
    assert await _types(migrator_engine, w, t["tenant"]) == ["rent.unpaid"]
    assert w["outbox"].sent[0].type == "rent.unpaid" and len(w["outbox"].sent) == 1


@pytest.mark.parametrize(
    ("due", "now", "stage"),
    [
        # Summer (BST): 23:30 UTC is already the next day in London.
        (date(2027, 7, 10), datetime(2027, 7, 6, 23, 30, tzinfo=UTC), "before"),
        (date(2027, 7, 10), datetime(2027, 7, 6, 22, 30, tzinfo=UTC), None),
        # Winter (GMT): London and UTC agree.
        (date(2027, 1, 10), datetime(2027, 1, 6, 23, 30, tzinfo=UTC), None),
        (date(2027, 1, 10), datetime(2027, 1, 7, 0, 30, tzinfo=UTC), "before"),
    ],
)
async def test_days_are_counted_in_london(
    app_engine: AsyncEngine,
    migrator_engine: AsyncEngine,
    due: date,
    now: datetime,
    stage: str | None,
) -> None:
    w = await _world(migrator_engine)
    t = await _tenancy(migrator_engine, w, [due])
    await _run(app_engine, w, now)
    assert await _kinds(migrator_engine, w, t["charges"][due]) == ({stage} if stage else set())


async def test_two_runs_at_once_send_each_reminder_once(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    w = await _world(migrator_engine)
    t = await _tenancy(migrator_engine, w, [TODAY - timedelta(days=3)])
    first, second = await asyncio.gather(
        _run(app_engine, w, datetime.now(UTC)), _run(app_engine, w, datetime.now(UTC))
    )
    assert first.reminders_sent + second.reminders_sent == 1
    assert first.alerts + second.alerts == 1
    assert await _types(migrator_engine, w, t["tenant"]) == ["rent.unpaid"]
    assert len(w["outbox"].sent) == 1


async def test_the_daily_command_sends_reminders_after_creating_the_charges(
    migrator_engine: AsyncEngine, settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    """Through `purge-applications`: the `rent` family creates today's charge + 3 days (the
    tenancy is tracked from long ago and charged up to yesterday), then `rent-reminders`
    reminds about it."""
    w = await _world(migrator_engine)
    due = TODAY + timedelta(days=3)
    tenancy = await create_tenancy(
        migrator_engine,
        w["agency"],
        await create_property(migrator_engine, w["agency"]),
        status="active",
        start_date=due - timedelta(days=7 * 20),
        rent_frequency="weekly",
    )
    await create_rent_account(
        migrator_engine,
        w["agency"],
        tenancy,
        w["staff"],
        first_due_on=due,
        charged_through=None,
    )
    await _one(
        migrator_engine,
        w["agency"],
        "UPDATE rent_accounts SET created_at = now() - interval '30 days' "
        "WHERE tenancy_id = :t RETURNING tenancy_id",
        t=tenancy,
    )
    tenant = await _tenant(migrator_engine, w, tenancy, lead=True)
    await cli._run(argparse.Namespace(command="purge-applications"), settings, email=w["outbox"])
    out = json.loads(capsys.readouterr().out)
    assert out["rent_reminders_sent"] >= 1
    assert out["rent_reminder_emails_failed"] >= 0
    assert await _types(migrator_engine, w, tenant) == ["rent.due_soon"]
    [(email,)] = await _one(
        migrator_engine, w["agency"], "SELECT email FROM users WHERE id = :u", u=tenant
    )
    assert [e.type for e in w["outbox"].sent if e.to == email] == ["rent.due_soon"]


async def test_a_changed_setup_does_not_remind_the_same_due_date_again(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A setup change (before any payment) reverses the charges and creates new ones for the
    same due dates, with new ids: what was already sent for a due date still counts."""
    w = await _world(migrator_engine)
    late = TODAY - timedelta(days=4)
    soon = late + timedelta(days=7)  # a weekly tenancy: the setup charges both dates again
    t = await _tenancy(migrator_engine, w, [soon, late], frequency="weekly", first_due_on=late)
    first = await _run(app_engine, w, datetime.now(UTC))
    assert (first.reminders_sent, first.alerts) == (2, 1)

    # The setup changed through the service (an opening balance added, same first due date).
    monkeypatch.setitem(resources._RESOLVERS, "tenancy", TenancyResolver())
    async with AsyncSession(app_engine) as db:
        await set_db_scope(db, agency_id=w["agency"], user_id=w["staff"])
        ctx = Ctx(
            user_id=w["staff"],
            agency_id=w["agency"],
            agency_name="A",
            agency_kind="agency",
            membership_id=uuid4(),
            role_key="agency_staff",
            permissions=frozenset({"tenancies.manage"}),
            db=db,
            auth=AuthState(w["staff"], "sub", "token", None, None, None),
        )
        await rent_service.set_up(
            ctx,
            t["tenancy"],
            RentSetupIn(first_due_on=late, opening="owed", opening_pence=10_00),
        )
        await db.commit()
    rows = await _one(
        migrator_engine,
        w["agency"],
        "SELECT id, effective_on, reversed_at IS NOT NULL, reversal_reason FROM rent_entries "
        "WHERE tenancy_id = :t AND kind = 'charge' AND effective_on IN (:a, :b)",
        t=t["tenancy"],
        a=late,
        b=soon,
    )
    assert {r[0] for r in rows if r[2]} == set(t["charges"].values())
    assert {r[3] for r in rows if r[2]} == {rent_service.SETUP_CHANGED}
    new = {r[1]: r[0] for r in rows if not r[2]}
    assert set(new) == {soon, late}
    again = await _run(app_engine, w, datetime.now(UTC))
    assert again == ReminderJob()
    assert [await _kinds(migrator_engine, w, c) for c in new.values()] == [set(), set()]

    # Later stages still go once each: the late charge's final with no second alert, and the
    # other charge's first reminder after its due date, with its first alert.
    later = await _run(app_engine, w, datetime.now(UTC) + timedelta(days=10))
    assert (later.reminders_sent, later.alerts) == (2, 1)
    assert await _kinds(migrator_engine, w, new[late]) == {"final"}
    assert await _kinds(migrator_engine, w, new[soon]) == {"after", "alert"}
    assert await _types(migrator_engine, w, t["tenant"]) == [
        "rent.due_soon",
        "rent.unpaid",
        "rent.unpaid",
    ]
    assert await _types(migrator_engine, w, w["staff"]) == ["rent.arrears", "rent.arrears"]


async def _email_of(engine: AsyncEngine, w: dict[str, Any], user: UUID) -> str:
    [(email,)] = await _one(engine, w["agency"], "SELECT email FROM users WHERE id = :u", u=user)
    return str(email)


def _only(monkeypatch: pytest.MonkeyPatch, agencies: list[UUID], crash: dict[UUID, Any]) -> None:
    """The run sees only these workspaces (the test database is shared), and the work of a
    workspace in `crash` raises that exception after its reminders were made."""

    async def agencies_for_run(engine: AsyncEngine, *, active_only: bool = False) -> list[UUID]:
        assert active_only  # reminders leave out suspended workspaces (spec 12, D14)
        return agencies

    real = reminder_job.remind_agency

    async def remind(db: AsyncSession, agency_id: UUID, *, now: datetime) -> Any:
        done = await real(db, agency_id, now=now)
        if agency_id in crash:
            raise crash[agency_id]
        return done

    monkeypatch.setattr(maintenance, "maintenance_agencies", agencies_for_run)
    monkeypatch.setattr(reminder_job, "remind_agency", remind)


async def test_each_workspace_s_emails_go_right_after_its_own_commit(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Through `run_reminders`: a workspace that fails does not stop the other one, and a run
    cut short (a timeout) after one workspace committed has already sent that one's emails."""
    late = TODAY - timedelta(days=3)
    bad, good = await _world(migrator_engine), await _world(migrator_engine)
    bad_t, good_t = (
        await _tenancy(migrator_engine, bad, [late]),
        await _tenancy(migrator_engine, good, [late]),
    )
    outbox = FakeEmailSender()
    _only(monkeypatch, [bad["agency"], good["agency"]], {bad["agency"]: RuntimeError("boom")})
    with pytest.raises(PurgeIncomplete) as failed:
        await run_reminders(app_engine, outbox, "http://test")
    assert failed.value.failed == [bad["agency"]]
    assert failed.value.partial == ReminderJob(reminders_sent=1, alerts=1)
    assert await _kinds(migrator_engine, bad, bad_t["charges"][late]) == set()
    assert await _types(migrator_engine, bad, bad_t["tenant"]) == []
    assert [e.to for e in outbox.sent] == [await _email_of(migrator_engine, good, good_t["tenant"])]
    assert await _log(migrator_engine, good, good_t["tenant"]) == ["sent"]

    # The first workspace commits and gets its emails; the run then stops in the second one.
    first, cut = await _world(migrator_engine), await _world(migrator_engine)
    first_t = await _tenancy(migrator_engine, first, [late])
    await _tenancy(migrator_engine, cut, [late])
    outbox = FakeEmailSender()
    _only(monkeypatch, [first["agency"], cut["agency"]], {cut["agency"]: asyncio.CancelledError()})
    with pytest.raises(asyncio.CancelledError):
        await run_reminders(app_engine, outbox, "http://test")
    assert [e.to for e in outbox.sent] == [
        await _email_of(migrator_engine, first, first_t["tenant"])
    ]
    assert await _log(migrator_engine, first, first_t["tenant"]) == ["sent"]


async def test_failed_emails_are_counted_and_not_retried(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    late = TODAY - timedelta(days=3)
    w = await _world(migrator_engine)
    await _tenancy(migrator_engine, w, [late])
    await _tenancy(migrator_engine, w, [late])
    outbox = FakeEmailSender()
    outbox.fail_next = 1
    _only(monkeypatch, [w["agency"]], {})
    done = await run_reminders(app_engine, outbox, "http://test")
    assert done == ReminderJob(reminders_sent=2, alerts=2, emails_failed=1)
    assert len(outbox.sent) == 1
    again = await run_reminders(app_engine, outbox, "http://test")
    assert again == ReminderJob()
    assert len(outbox.sent) == 1


async def test_the_email_names_the_owner_in_a_self_managed_workspace(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    late = TODAY - timedelta(days=3)
    owner = await create_user(migrator_engine, sub=f"sub-{uuid4()}")
    agency, _ = await create_self_managed_workspace(migrator_engine, owner)
    await create_reminder_settings(migrator_engine, agency, owner)
    own = {"agency": agency, "staff": owner, "outbox": FakeEmailSender()}
    managed = await _world(migrator_engine)
    for w, contact in ((own, "the owner"), (managed, "the agency")):
        await _tenancy(migrator_engine, w, [late])
        await _run(app_engine, w, datetime.now(UTC))
        [email] = w["outbox"].sent
        assert email.type == "rent.unpaid"
        assert f"If you have already paid, please contact {contact}.\n" in email.text


async def test_candidates_are_only_the_workspace_s_own(
    migrator_engine: AsyncEngine,
) -> None:
    """Not left to row-level security alone: the owner role, which it does not bind, still
    gets only the workspace's own tenancies."""
    late = TODAY - timedelta(days=3)
    mine, other = await _world(migrator_engine), await _world(migrator_engine)
    t = await _tenancy(migrator_engine, mine, [late])
    await _tenancy(migrator_engine, other, [late])
    settings = reminder_job.JobSettings(Timings(3, 3, 14), TODAY - timedelta(days=400), "")
    async with AsyncSession(migrator_engine) as db:
        found = await reminder_job._candidates(db, mine["agency"], TODAY, settings)
    assert found == [t["tenancy"]]


async def test_an_email_sender_that_cannot_be_built_fails_only_the_reminders(
    migrator_engine: AsyncEngine,
    settings: Settings,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(settings: Settings) -> Any:
        raise RuntimeError("no email configuration")

    monkeypatch.setattr(cli, "build_email_sender", broken)
    with pytest.raises(cli.PurgeFailed, match="rent-reminders"):
        await cli._run(argparse.Namespace(command="purge-applications"), settings)
    out = json.loads(capsys.readouterr().out)
    assert (out["rent_reminders_sent"], out["rent_alerts"]) == (0, 0)
    assert out["rent_reminder_emails_failed"] == 0


def test_the_daily_command_registers_the_rent_email_composers() -> None:
    """The jobs process imports only `app.cli`: that alone must register the rent emails, or
    every reminder email would be `skipped`."""
    code = (
        "import app.cli\n"
        "from app.notifications.service import _COMPOSERS\n"
        "print(','.join(sorted(t for t in _COMPOSERS if t.startswith('rent.'))))\n"
    )
    done = subprocess.run(  # noqa: S603 - our own interpreter and a fixed snippet
        [sys.executable, "-c", code],
        cwd=Path(__file__).resolve().parents[2],
        capture_output=True,
        text=True,
        check=True,
    )
    assert done.stdout.strip() == "rent.due_soon,rent.unpaid"
