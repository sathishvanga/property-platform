import asyncio
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.viewings.rules import london_today
from tests.auth_helpers import bearer_for_role
from tests.factories import audit_rows
from tests.fakes import FakeIdentityProvider
from tests.integration.test_apply_api import _wait_for_lock_wait
from tests.integration.test_conversations_api import _exec, _world
from tests.integration.test_rent_api import _rent, set_up
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
SETTINGS = "/api/v1/rent/reminder-settings"
DEFAULTS = {"enabled": False, "before_days": 3, "after_days": 3, "final_days": 14}


async def _settings(client: AsyncClient, headers: dict[str, str]) -> dict[str, Any]:
    r = await client.get(SETTINGS, headers=headers)
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()
    return out


async def _save(client: AsyncClient, headers: dict[str, str], **body: Any) -> dict[str, Any]:
    r = await client.put(SETTINGS, headers=headers, json=DEFAULTS | body)
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()
    return out


async def test_reminders_are_off_until_the_managing_side_turns_them_on(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    assert await _settings(client, w["staff"]) == DEFAULTS | {"enabled_on": None}

    on = await _save(client, w["staff"], enabled=True, before_days=5, final_days=21)
    today = london_today().isoformat()
    assert on == {
        "enabled": True,
        "before_days": 5,
        "after_days": 3,
        "final_days": 21,
        "enabled_on": today,
    }
    assert await _settings(client, w["staff"]) == on
    # Saving the same values changes nothing and is not audited again.
    assert await _save(client, w["staff"], enabled=True, before_days=5, final_days=21) == on
    [row] = await audit_rows(migrator_engine, w["agency"], "rent.reminder_settings")
    assert row["target_type"] == "agency" and row["target_id"] == str(w["agency"])
    assert row["metadata"] == {"enabled": True, "before_days": 5, "after_days": 3, "final_days": 21}

    # Turned off: the date they were last turned on stays (turned on again, it moves).
    off = await _save(client, w["staff"], enabled=False, before_days=5, final_days=21)
    assert off["enabled"] is False and off["enabled_on"] == today
    assert len(await audit_rows(migrator_engine, w["agency"], "rent.reminder_settings")) == 2

    # Another workspace keeps its own settings.
    other = await bearer_for_role(issuer, idp, migrator_engine, "agency_staff")
    assert await _settings(client, other["headers"]) == DEFAULTS | {"enabled_on": None}


async def test_turning_reminders_on_again_moves_the_date_they_count_from(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    await _save(client, w["staff"], enabled=True)
    await _exec(
        migrator_engine,
        w["agency"],
        "UPDATE rent_reminder_settings SET enabled = false, enabled_on = DATE '2026-01-05' "
        "WHERE agency_id = :a",
        a=w["agency"],
    )
    again = await _save(client, w["staff"], enabled=True)
    assert again["enabled_on"] == london_today().isoformat()


@pytest.mark.parametrize(
    ("body", "field", "message"),
    [
        ({"before_days": 0}, "before_days", "Choose between 1 and 14 days"),
        ({"before_days": 15}, "before_days", "Choose between 1 and 14 days"),
        ({"before_days": None}, "before_days", "Choose between 1 and 14 days"),
        ({"after_days": 0}, "after_days", "Choose between 1 and 29 days"),
        ({"after_days": 30, "final_days": 30}, "after_days", "Choose between 1 and 29 days"),
        ({"final_days": 31}, "final_days", "Choose between 2 and 30 days"),
        (
            {"after_days": 10, "final_days": 10},
            "final_days",
            "The last reminder must come later than the first one after the due date",
        ),
    ],
)
async def test_settings_are_checked(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    body: dict[str, Any],
    field: str,
    message: str,
) -> None:
    staff = await bearer_for_role(issuer, idp, migrator_engine, "agency_staff")
    r = await client.put(SETTINGS, headers=staff["headers"], json=DEFAULTS | body)
    assert r.status_code == 422, r.text
    [error] = r.json()["errors"]
    assert (error["loc"][-1], error["msg"]) == (field, message)
    assert await _settings(client, staff["headers"]) == DEFAULTS | {"enabled_on": None}


async def test_a_save_without_enabled_is_refused_and_leaves_reminders_on(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    """A body that leaves `enabled` out must not turn reminders off by default."""
    staff = await bearer_for_role(issuer, idp, migrator_engine, "agency_staff")
    on = await _save(client, staff["headers"], enabled=True)
    body = {k: v for k, v in DEFAULTS.items() if k != "enabled"} | {"before_days": 5}
    r = await client.put(SETTINGS, headers=staff["headers"], json=body)
    assert r.status_code == 422, r.text
    assert [e["loc"][-1] for e in r.json()["errors"]] == ["enabled"]
    assert await _settings(client, staff["headers"]) == on


async def test_only_the_managing_side_reads_or_changes_the_settings(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    for headers in (w["tenant_h"], w["landlord_h"]):
        assert (await client.get(SETTINGS, headers=headers)).status_code == 403
        r = await client.put(SETTINGS, headers=headers, json=DEFAULTS | {"enabled": True})
        assert r.status_code == 403
    owner = await bearer_for_role(issuer, idp, migrator_engine, "owner_landlord")
    assert (await _save(client, owner["headers"], enabled=True))["enabled"] is True


async def test_the_managing_side_pauses_and_resumes_one_tenancy(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    url = f"/api/v1/tenancies/{w['tenancy']}/rent/reminders"
    r = await client.put(url, headers=w["staff"], json={"paused": True})
    assert r.status_code == 409 and r.json()["detail"] == "Set up rent tracking first"

    tracked = await set_up(client, w["tenancy"], w["staff"])
    assert (tracked["reminders_paused"], tracked["reminders_pause_note"]) == (False, "")
    assert tracked["can_pause"] is True

    r = await client.put(
        url, headers=w["staff"], json={"paused": True, "note": "  Payment plan agreed  "}
    )
    assert r.status_code == 200, r.text
    out = r.json()
    assert (out["reminders_paused"], out["reminders_pause_note"]) == (True, "Payment plan agreed")
    # Tenants and landlords see neither the pause nor its note.
    for headers in (w["tenant_h"], w["landlord_h"]):
        seen = await _rent(client, w["tenancy"], headers)
        assert (seen["reminders_paused"], seen["reminders_pause_note"]) == (None, None)
        assert seen["can_pause"] is False
        assert (await client.put(url, headers=headers, json={"paused": False})).status_code == 403

    # Pausing again with the same note changes nothing.
    again = await client.put(
        url, headers=w["staff"], json={"paused": True, "note": "Payment plan agreed"}
    )
    assert again.json() == out
    resumed = (await client.put(url, headers=w["staff"], json={"paused": False})).json()
    assert (resumed["reminders_paused"], resumed["reminders_pause_note"]) == (False, "")

    audits = await audit_rows(migrator_engine, w["agency"])
    pauses = [a for a in audits if a["action"].startswith("rent.reminders_")]
    assert [(a["action"], a["target_id"], a["metadata"]) for a in pauses] == [
        ("rent.reminders_pause", str(w["tenancy"]), {}),
        ("rent.reminders_resume", str(w["tenancy"]), {}),
    ]


async def test_a_pause_request_without_paused_is_refused_and_leaves_the_pause(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    """A body that leaves `paused` out must not resume reminders by default."""
    w = await _world(issuer, idp, migrator_engine)
    await set_up(client, w["tenancy"], w["staff"])
    url = f"/api/v1/tenancies/{w['tenancy']}/rent/reminders"
    r = await client.put(url, headers=w["staff"], json={"paused": True, "note": "Plan agreed"})
    assert r.status_code == 200, r.text
    for body in ({}, {"note": "Plan agreed"}):
        r = await client.put(url, headers=w["staff"], json=body)
        assert r.status_code == 422, r.text
        assert [e["loc"][-1] for e in r.json()["errors"]] == ["paused"]
    seen = await _rent(client, w["tenancy"], w["staff"])
    assert (seen["reminders_paused"], seen["reminders_pause_note"]) == (True, "Plan agreed")


@pytest.mark.parametrize(
    ("note", "message"),
    [("x" * 201, "Enter up to 200 characters"), ("Plan\x00", "Remove any control characters")],
)
async def test_a_pause_note_is_checked(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    note: str,
    message: str,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    await set_up(client, w["tenancy"], w["staff"])
    r = await client.put(
        f"/api/v1/tenancies/{w['tenancy']}/rent/reminders",
        headers=w["staff"],
        json={"paused": True, "note": note},
    )
    assert r.status_code == 422, r.text
    [error] = r.json()["errors"]
    assert (error["loc"][-1], error["msg"]) == ("note", message)


async def test_a_pause_note_may_have_line_breaks(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    await set_up(client, w["tenancy"], w["staff"])
    note = "Payment plan agreed:\r\n\t£100 a week"
    r = await client.put(
        f"/api/v1/tenancies/{w['tenancy']}/rent/reminders",
        headers=w["staff"],
        json={"paused": True, "note": note},
    )
    assert r.status_code == 200, r.text
    assert r.json()["reminders_pause_note"] == note


async def test_a_purged_rent_record_cannot_be_paused(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    await set_up(client, w["tenancy"], w["staff"])
    await _exec(
        migrator_engine,
        w["agency"],
        "UPDATE rent_accounts SET purged_at = now() WHERE tenancy_id = :t",
        t=w["tenancy"],
    )
    r = await client.put(
        f"/api/v1/tenancies/{w['tenancy']}/rent/reminders",
        headers=w["staff"],
        json={"paused": True},
    )
    assert r.status_code == 409
    assert r.json()["detail"] == "This rent record was removed under the retention policy"
    assert (await _rent(client, w["tenancy"], w["staff"]))["can_pause"] is False


@pytest.mark.parametrize("paused", [True, False], ids=["pause", "resume"])
async def test_a_pause_or_resume_that_races_the_purge_is_refused(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    paused: bool,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    await set_up(client, w["tenancy"], w["staff"])
    url = f"/api/v1/tenancies/{w['tenancy']}/rent/reminders"
    if not paused:
        r = await client.put(url, headers=w["staff"], json={"paused": True, "note": "Plan"})
        assert r.status_code == 200, r.text
    async with migrator_engine.connect() as purge:
        await purge.begin()
        await purge.execute(
            text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(w["agency"])}
        )
        # What the retention job does to the account: lock it, then mark it purged.
        await purge.execute(
            text(
                "UPDATE rent_accounts SET purged_at = now(), reminders_pause_note = '' "
                "WHERE tenancy_id = :t"
            ),
            {"t": w["tenancy"]},
        )
        task = asyncio.create_task(client.put(url, headers=w["staff"], json={"paused": paused}))
        try:
            await _wait_for_lock_wait(migrator_engine)
        finally:
            await purge.commit()
    r = await task
    assert r.status_code == 409, r.text
    assert r.json()["detail"] == "This rent record was removed under the retention policy"
    # The refused request is not audited: only the pause made before the purge is there.
    done = [a["action"] for a in await audit_rows(migrator_engine, w["agency"])]
    assert [a for a in done if a.startswith("rent.reminders_")] == (
        [] if paused else ["rent.reminders_pause"]
    )
