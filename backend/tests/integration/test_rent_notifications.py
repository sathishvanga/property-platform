from datetime import timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.db import set_db_scope
from app.notifications.service import PendingEmail, deliver_in, notify_in
from app.rent import notify
from app.viewings.rules import london_today
from tests.factories import create_reminder_settings, create_rent_entry, set_user_erased
from tests.fakes import FakeEmailSender, FakeIdentityProvider
from tests.integration.test_conversations_api import _exec, _world
from tests.integration.test_messages_erasure_retention import _one
from tests.integration.test_rent_api import set_up
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
TODAY = london_today()


async def _tracked(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, engine: AsyncEngine
) -> dict[str, Any]:
    """The conversations world with rent tracked from 40 days ago, reminders on, and the
    charge due 20 days ago (unpaid)."""
    w = await _world(issuer, idp, engine)
    first = TODAY - timedelta(days=40)
    await _exec(
        engine,
        w["agency"],
        "UPDATE tenancies SET start_date = :d WHERE id = :t",
        d=first,
        t=w["tenancy"],
    )
    await set_up(client, w["tenancy"], w["staff"], first_due_on=first.isoformat())
    await create_reminder_settings(engine, w["agency"], w["staff_user"])
    [(charge,)] = await _one(
        engine,
        w["agency"],
        "SELECT id FROM rent_entries WHERE tenancy_id = :t AND kind = 'charge' "
        "AND effective_on = :d",
        t=w["tenancy"],
        d=first,
    )
    return w | {"charge": charge}


async def _notify(
    engine: AsyncEngine, w: dict[str, Any], type_: str, recipients: list[UUID], **extra: str
) -> list[PendingEmail]:
    async with AsyncSession(engine) as db, db.begin():
        await set_db_scope(db, agency_id=w["agency"])
        return await notify_in(
            db, w["agency"], recipients, type_, "rent", "rent", w["tenancy"], **extra
        )


async def _compose(engine: AsyncEngine, agency: UUID, job: PendingEmail) -> Any:
    async with AsyncSession(engine) as db, db.begin():
        await set_db_scope(db, agency_id=agency)
        return await notify.compose(db, job, "http://test")


async def test_rent_notifications_show_the_address_and_open_the_rent_page(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    app_engine: AsyncEngine,
    migrator_engine: AsyncEngine,
) -> None:
    w = await _tracked(client, issuer, idp, migrator_engine)
    await _notify(app_engine, w, notify.DUE_SOON, [w["tenant"]])
    await _notify(app_engine, w, notify.UNPAID, [w["tenant"]])
    await _notify(app_engine, w, notify.ARREARS, [w["staff_user"]])
    tenant = (await client.get("/api/v1/notifications", headers=w["tenant_h"])).json()["items"]
    link = f"/tenancies/{w['tenancy']}/rent"
    assert [(n["type"], n["category"], n["target_type"], n["link"]) for n in tenant] == [
        ("rent.unpaid", "rent", "rent", link),
        ("rent.due_soon", "rent", "rent", link),
    ]
    assert tenant[1]["title"].startswith("Rent is due soon for ")
    assert tenant[0]["title"].startswith("We have not recorded a rent payment for ")
    [alert] = (await client.get("/api/v1/notifications", headers=w["staff"])).json()["items"]
    assert alert["title"].endswith(" is due and not recorded as received")

    # A purged rent record shows the "gone" title and no link.
    await _exec(
        migrator_engine,
        w["agency"],
        "UPDATE rent_accounts SET purged_at = now() WHERE tenancy_id = :t",
        t=w["tenancy"],
    )
    gone = (await client.get("/api/v1/notifications", headers=w["tenant_h"])).json()["items"]
    assert {(n["title"], n["link"]) for n in gone} == {("This item is no longer available", None)}


async def test_rent_has_its_own_email_switch(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    prefs = (await client.get("/api/v1/me/notification-preferences", headers=w["tenant_h"])).json()
    assert prefs["categories"][-1] == {"category": "rent", "email_enabled": True}
    r = await client.put(
        "/api/v1/me/notification-preferences",
        headers=w["tenant_h"],
        json={"categories": [{"category": "rent", "email_enabled": False}]},
    )
    assert r.status_code == 200
    assert r.json()["categories"][-1] == {"category": "rent", "email_enabled": False}


async def test_the_email_names_the_address_and_who_to_contact_never_an_amount_or_a_date(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    app_engine: AsyncEngine,
    migrator_engine: AsyncEngine,
) -> None:
    w = await _tracked(client, issuer, idp, migrator_engine)
    [job] = await _notify(
        app_engine,
        w,
        notify.UNPAID,
        [w["tenant"]],
        entry_ids=str(w["charge"]),
        contact="the agency",
    )
    subject, body = await _compose(app_engine, w["agency"], job)
    assert subject.startswith("We have not recorded a rent payment for ")
    assert body == (
        f"{subject}. If you have already paid, please contact the agency.\n\n"
        f"Sign in to see it: http://test/tenancies/{w['tenancy']}/rent\n"
    )
    assert "£" not in body and "1850" not in body and str(TODAY.year) not in subject
    [soon] = await _notify(
        app_engine, w, notify.DUE_SOON, [w["tenant"]], entry_ids=str(w["charge"])
    )
    subject, body = await _compose(app_engine, w["agency"], soon)
    assert subject.startswith("Rent is due soon for ")
    assert body.startswith(f"{subject}.\n\nSign in to see it: ")


async def test_the_email_is_not_written_once_the_reminder_no_longer_applies(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    app_engine: AsyncEngine,
    migrator_engine: AsyncEngine,
) -> None:
    async def fresh() -> tuple[dict[str, Any], PendingEmail]:
        w = await _tracked(client, issuer, idp, migrator_engine)
        [job] = await _notify(
            app_engine, w, notify.UNPAID, [w["tenant"]], entry_ids=str(w["charge"])
        )
        assert await _compose(app_engine, w["agency"], job) is not None
        return w, job

    changes = [
        "UPDATE rent_reminder_settings SET enabled = false WHERE agency_id = :a",
        "UPDATE rent_accounts SET reminders_paused_at = now(), reminders_paused_by = :s "
        "WHERE tenancy_id = :t",
        "UPDATE tenancies SET status = 'ended', ended_on = current_date, end_reason = 'other' "
        "WHERE id = :t",
        "UPDATE memberships SET status = 'removed' WHERE user_id = :u AND agency_id = :a",
        "DELETE FROM tenancy_tenants WHERE tenancy_id = :t",
        "UPDATE rent_entries SET reversed_at = now(), reversed_by = :s, "
        "reversal_reason = 'Wrong date' WHERE id = :c",
        "UPDATE rent_accounts SET purged_at = now() WHERE tenancy_id = :t",
    ]
    for sql in changes:
        w, job = await fresh()
        await _exec(
            migrator_engine,
            w["agency"],
            sql,
            a=w["agency"],
            t=w["tenancy"],
            u=w["tenant"],
            s=w["staff_user"],
            c=w["charge"],
        )
        assert await _compose(app_engine, w["agency"], job) is None, sql

    # Paid in full meanwhile (oldest charge first): nothing to remind.
    w, job = await fresh()
    await create_rent_entry(migrator_engine, w["agency"], w["tenancy"], w["staff_user"])
    assert await _compose(app_engine, w["agency"], job) is None


async def test_delivery_outside_a_request_logs_failed_sent_suppressed_and_skipped(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    app_engine: AsyncEngine,
    migrator_engine: AsyncEngine,
) -> None:
    w = await _tracked(client, issuer, idp, migrator_engine)
    jobs = await _notify(app_engine, w, notify.UNPAID, [w["tenant"]], entry_ids=str(w["charge"]))
    outbox = FakeEmailSender()
    outbox.fail_next = 1
    async with AsyncSession(app_engine) as db:
        await deliver_in(db, w["agency"], outbox, "http://test", jobs)  # the send fails
        await deliver_in(db, w["agency"], outbox, "http://test", jobs)  # sent
    assert [e.type for e in outbox.sent] == ["rent.unpaid"]
    r = await client.put(
        "/api/v1/me/notification-preferences",
        headers=w["tenant_h"],
        json={"categories": [{"category": "rent", "email_enabled": False}]},
    )
    assert r.status_code == 200
    async with AsyncSession(app_engine) as db:
        await deliver_in(db, w["agency"], outbox, "http://test", jobs)  # switched off
    await set_user_erased(migrator_engine, w["tenant"])
    async with AsyncSession(app_engine) as db:
        await deliver_in(db, w["agency"], outbox, "http://test", jobs)  # erased
    assert len(outbox.sent) == 1
    statuses = await _one(
        migrator_engine,
        w["agency"],
        "SELECT status FROM notification_log WHERE recipient_user_id = :u ORDER BY created_at",
        u=w["tenant"],
    )
    assert [s for (s,) in statuses] == ["failed", "sent", "suppressed", "skipped"]
