import asyncio
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.move_out.renewals import TOO_EARLY
from app.tenancies.scheduled import end_agency
from app.viewings.rules import london_today
from tests.factories import (
    add_tenancy_tenant,
    audit_rows,
    complete_agreement,
    create_deposit,
    create_deposit_deduction,
    create_membership,
    create_move_out,
    create_notice,
    create_rent_account,
    create_rent_entry,
    create_tenancy,
    create_user,
)
from tests.fakes import FakeIdentityProvider
from tests.integration.test_conversations_api import _world
from tests.integration.test_move_out_notifications import _titles
from tests.integration.test_tenancies_api import _membership_status
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
TODAY = london_today()
RENEWED_END = "This tenancy was renewed: its end is set by the renewal"
SETTLING = (
    "The deposit of the tenancy this renews has deductions or a return date recorded. "
    "Reverse the deductions and clear the return date before activating the renewal."
)


async def _fixed_term(engine: AsyncEngine, w: dict[str, Any], start: date, end: date) -> None:
    async with engine.begin() as conn:
        await conn.execute(
            text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(w["agency"])}
        )
        await conn.execute(
            text("UPDATE tenancies SET start_date = :s, end_date = :e WHERE id = :t"),
            {"s": start, "e": end, "t": w["tenancy"]},
        )


async def _start(client: AsyncClient, w: dict[str, Any], start: date, **changes: Any) -> Any:
    body = {
        "start_date": start.isoformat(),
        "end_date": (start + timedelta(days=364)).isoformat(),
        "rent_pence": 195000,
        "rent_frequency": "monthly",
    } | changes
    return await client.post(
        f"/api/v1/tenancies/{w['tenancy']}/renewal", headers=w["staff"], json=body
    )


async def test_a_renewal_is_a_linked_draft_with_the_same_tenants(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    end = TODAY + timedelta(days=40)
    await _fixed_term(migrator_engine, w, TODAY - timedelta(days=325), end)
    before = (await client.get(f"/api/v1/tenancies/{w['tenancy']}", headers=w["staff"])).json()
    assert before["renewal_state"] == "none" and before["can_renew"] is True

    r = await _start(client, w, end + timedelta(days=1))
    assert r.status_code == 201, r.text
    draft = r.json()
    assert draft["status"] == "draft" and draft["renews_tenancy_id"] == str(w["tenancy"])
    assert [t["user_id"] for t in draft["tenants"]] == [str(w["tenant"])]
    assert draft["rent_pence"] == 195000 and draft["agreement_status"] is not None

    old = (await client.get(f"/api/v1/tenancies/{w['tenancy']}", headers=w["staff"])).json()
    assert old["renewal_state"] == "in_progress" and old["renewal_tenancy_id"] == draft["id"]
    assert old["can_renew"] is False

    twice = await _start(client, w, end + timedelta(days=1))
    assert (twice.status_code, twice.json()["detail"]) == (
        409,
        "This tenancy already has a renewal",
    )
    for h in (w["tenant_h"], w["landlord_h"]):
        assert (await _start(client, w | {"staff": h}, end)).status_code == 403
    [row] = await audit_rows(migrator_engine, w["agency"], "tenancy.renewal_start")
    assert row["metadata"] == {"renewal_id": draft["id"]}


async def test_activating_the_renewal_ends_the_old_tenancy_and_carries_the_deposit(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    end = TODAY + timedelta(days=10)
    await _fixed_term(migrator_engine, w, TODAY - timedelta(days=355), end)
    await create_rent_account(
        migrator_engine,
        w["agency"],
        w["tenancy"],
        w["staff_user"],
        first_due_on=TODAY - timedelta(days=355),
    )
    await create_deposit(
        migrator_engine,
        w["agency"],
        w["tenancy"],
        w["staff_user"],
        received_on=TODAY - timedelta(days=355),
        note="Held with the scheme",
    )
    draft = (await _start(client, w, end + timedelta(days=1))).json()
    await complete_agreement(migrator_engine, w["agency"], UUID(draft["id"]))

    r = await client.post(f"/api/v1/tenancies/{draft['id']}/activate", headers=w["staff"])
    assert r.status_code == 200, r.text
    old = (await client.get(f"/api/v1/tenancies/{w['tenancy']}", headers=w["staff"])).json()
    # The last day is in the future: scheduled, still active (spec 9, D3).
    assert (old["status"], old["ended_on"], old["end_reason"]) == (
        "active",
        end.isoformat(),
        "renewed",
    )
    assert old["renewal_state"] == "renewed"
    assert await _membership_status(migrator_engine, w["agency"], w["tenant"], "tenant") == "active"

    carried = (
        await client.get(f"/api/v1/tenancies/{draft['id']}/deposit", headers=w["staff"])
    ).json()
    assert carried["recorded"] is True and carried["note"] == "Held with the scheme"
    assert carried["carried_from_tenancy_id"] == str(w["tenancy"])
    assert carried["carried_to_renewal"] is False
    source = (
        await client.get(f"/api/v1/tenancies/{w['tenancy']}/deposit", headers=w["staff"])
    ).json()
    assert source["carried_to_renewal"] is True and source["carried_from_tenancy_id"] is None
    assert source["can_edit"] is False
    # Spec 9, D33: the fields are locked, but certificate files can still be added there.
    assert source["can_add_files"] is True
    as_tenant = (
        await client.get(f"/api/v1/tenancies/{draft['id']}/deposit", headers=w["tenant_h"])
    ).json()
    assert as_tenant["carried_from_tenancy_id"] is None  # no other tenancy's id for tenants
    # Activity browser test F9: what the "carried over" sentence needs, for everyone, without
    # the id.
    assert as_tenant["carried_from_earlier_tenancy"] is True
    assert carried["carried_from_earlier_tenancy"] is True
    assert source["carried_from_earlier_tenancy"] is False

    # The same on the renewal's deposit return summary, once it has a last day.
    body = {"ended_on": (end + timedelta(days=40)).isoformat(), "end_reason": "notice_given"}
    r = await client.post(f"/api/v1/tenancies/{draft['id']}/end", headers=w["staff"], json=body)
    assert r.status_code == 200, r.text
    for headers, shown in ((w["staff"], str(w["tenancy"])), (w["landlord_h"], str(w["tenancy"]))):
        r = await client.get(f"/api/v1/tenancies/{draft['id']}/move-out", headers=headers)
        summary = r.json()["deposit"]
        assert summary["carried_from_earlier_tenancy"] is True
        assert summary["carried_from_tenancy_id"] == shown
    r = await client.get(f"/api/v1/tenancies/{draft['id']}/move-out", headers=w["tenant_h"])
    summary = r.json()["deposit"]
    assert summary["carried_from_earlier_tenancy"] is True
    assert summary["carried_from_tenancy_id"] is None
    rows = await audit_rows(migrator_engine, w["agency"], "tenancy.renewed")
    assert rows[-1]["metadata"] == {
        "renewed_tenancy_id": str(w["tenancy"]),
        "renewal_id": draft["id"],
        "deposit_carried": True,
    }


async def test_a_renewal_starting_today_ends_the_old_tenancy_now(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    await _fixed_term(migrator_engine, w, TODAY - timedelta(days=400), TODAY - timedelta(days=30))
    draft = (await _start(client, w, TODAY)).json()
    await complete_agreement(migrator_engine, w["agency"], UUID(draft["id"]))
    r = await client.post(f"/api/v1/tenancies/{draft['id']}/activate", headers=w["staff"])
    assert r.status_code == 200, r.text
    old = (await client.get(f"/api/v1/tenancies/{w['tenancy']}", headers=w["staff"])).json()
    assert (old["status"], old["ended_on"], old["end_reason"]) == (
        "ended",
        (TODAY - timedelta(days=1)).isoformat(),
        "renewed",
    )


async def test_a_periodic_tenancy_or_a_start_too_close_to_the_old_start_is_refused(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    """Spec 9, D25."""
    w = await _world(issuer, idp, migrator_engine)
    periodic = (await client.get(f"/api/v1/tenancies/{w['tenancy']}", headers=w["staff"])).json()
    assert periodic["end_date"] is None and periodic["can_renew"] is False
    r = await _start(client, w, TODAY + timedelta(days=30))
    assert (r.status_code, r.json()["detail"]) == (
        409,
        "Only a tenancy with a fixed end date can be renewed",
    )

    old_start = TODAY - timedelta(days=10)
    await _fixed_term(migrator_engine, w, old_start, TODAY + timedelta(days=60))
    for start in (old_start - timedelta(days=1), old_start, old_start + timedelta(days=6)):
        r = await _start(client, w, start)
        assert (r.status_code, r.json()["detail"]) == (400, TOO_EARLY), start
    assert TOO_EARLY == "The renewal must start at least 7 days after the current tenancy started"
    r = await _start(client, w, old_start + timedelta(days=7))
    assert r.status_code == 201, r.text


# ---- The activation flow, tested hard (spec 9, D3 and D4) ----


async def _sql(engine: AsyncEngine, agency: UUID, sql: str, **params: Any) -> Any:
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        result = await conn.execute(text(sql), params)
        return result.all() if result.returns_rows else None


async def _renewal_ready(
    client: AsyncClient, engine: AsyncEngine, w: dict[str, Any], start: date
) -> str:
    r = await _start(client, w, start)
    assert r.status_code == 201, r.text
    draft: str = r.json()["id"]
    await complete_agreement(engine, w["agency"], UUID(draft))
    return draft


async def _activate(client: AsyncClient, w: dict[str, Any], tenancy: str) -> Any:
    return await client.post(f"/api/v1/tenancies/{tenancy}/activate", headers=w["staff"])


async def _get(client: AsyncClient, w: dict[str, Any], tenancy: Any) -> Any:
    return (await client.get(f"/api/v1/tenancies/{tenancy}", headers=w["staff"])).json()


async def test_activating_twice_changes_nothing_the_second_time(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    end = TODAY + timedelta(days=20)
    await _fixed_term(migrator_engine, w, TODAY - timedelta(days=345), end)
    await create_deposit(
        migrator_engine, w["agency"], w["tenancy"], w["staff_user"], received_on=TODAY
    )
    draft = await _renewal_ready(client, migrator_engine, w, end + timedelta(days=1))
    assert (await _activate(client, w, draft)).status_code == 200
    again = await _activate(client, w, draft)
    assert (again.status_code, again.json()["detail"]) == (
        409,
        "Only a draft tenancy can be activated",
    )
    assert len(await audit_rows(migrator_engine, w["agency"], "tenancy.renewed")) == 1
    deposits = await _sql(
        migrator_engine,
        w["agency"],
        "SELECT tenancy_id, carried_from_tenancy_id FROM tenancy_deposits "
        "WHERE tenancy_id IN (:o, :n) ORDER BY created_at",
        o=w["tenancy"],
        n=UUID(draft),
    )
    assert deposits == [(w["tenancy"], None), (UUID(draft), w["tenancy"])]
    # A second renewal of the old tenancy is refused: it already has one.
    twice = await _start(client, w, end + timedelta(days=1))
    assert twice.status_code == 409


async def test_a_later_scheduled_end_is_replaced_and_its_extra_charges_reversed(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    app_engine: AsyncEngine,
) -> None:
    """A notice ends the old tenancy in 60 days; the renewal starts in 31: the old tenancy now
    ends the day before (reason `renewed`), and the charges due after that day are reversed."""
    w = await _world(issuer, idp, migrator_engine)
    start = TODAY - timedelta(days=300)
    await _fixed_term(migrator_engine, w, start, TODAY + timedelta(days=5))
    await create_rent_account(
        migrator_engine, w["agency"], w["tenancy"], w["staff_user"], first_due_on=start
    )
    notice_end = TODAY + timedelta(days=60)
    r = await client.post(
        f"/api/v1/tenancies/{w['tenancy']}/end",
        headers=w["staff"],
        json={"ended_on": notice_end.isoformat(), "end_reason": "notice_given"},
    )
    assert r.status_code == 200, r.text
    # Weekly-like detail is not needed: insert one live charge due after the new last day.
    new_start = TODAY + timedelta(days=31)
    await create_rent_entry(
        migrator_engine,
        w["agency"],
        w["tenancy"],
        None,
        kind="charge",
        effective_on=new_start + timedelta(days=5),
    )
    draft = await _renewal_ready(client, migrator_engine, w, new_start)
    assert (await _activate(client, w, draft)).status_code == 200, "activation"
    old = await _get(client, w, w["tenancy"])
    last = new_start - timedelta(days=1)
    assert (old["status"], old["ended_on"], old["end_reason"]) == (
        "active",
        last.isoformat(),
        "renewed",
    )
    live_after = await _sql(
        migrator_engine,
        w["agency"],
        "SELECT count(*) FROM rent_entries WHERE tenancy_id = :t AND kind = 'charge' "
        "AND reversed_at IS NULL AND effective_on > :d",
        t=w["tenancy"],
        d=last,
    )
    assert live_after == [(0,)]
    # Cancelling the old tenancy's end would run into the renewal: refused.
    r = await client.delete(f"/api/v1/tenancies/{w['tenancy']}/end", headers=w["staff"])
    assert r.status_code == 409, r.text
    # Moving the old end later would too.
    r = await client.post(
        f"/api/v1/tenancies/{w['tenancy']}/end",
        headers=w["staff"],
        json={"ended_on": notice_end.isoformat(), "end_reason": "notice_given"},
    )
    assert r.status_code == 409, r.text

    # The scheduled-end job later ends it with the reason kept.
    async with app_engine.begin() as conn, AsyncSession(bind=conn) as db:
        later = datetime.combine(new_start, time(12), tzinfo=UTC)
        assert await end_agency(db, w["agency"], now=later) == 1
    old = await _get(client, w, w["tenancy"])
    assert (old["status"], old["end_reason"], old["renewal_state"]) == (
        "ended",
        "renewed",
        "renewed",
    )
    new = await _get(client, w, draft)
    assert new["status"] == "active" and new["renews_tenancy_id"] == str(w["tenancy"])


async def test_an_earlier_scheduled_end_is_left_alone(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    await _fixed_term(migrator_engine, w, TODAY - timedelta(days=300), TODAY + timedelta(days=60))
    early_end = TODAY + timedelta(days=10)
    r = await client.post(
        f"/api/v1/tenancies/{w['tenancy']}/end",
        headers=w["staff"],
        json={"ended_on": early_end.isoformat(), "end_reason": "notice_given"},
    )
    assert r.status_code == 200, r.text
    draft = await _renewal_ready(client, migrator_engine, w, TODAY + timedelta(days=30))
    assert (await _activate(client, w, draft)).status_code == 200
    old = await _get(client, w, w["tenancy"])
    assert (old["status"], old["ended_on"], old["end_reason"]) == (
        "active",
        early_end.isoformat(),
        "notice_given",
    )
    assert old["renewal_state"] == "renewed"


async def test_an_end_already_set_for_the_day_before_the_renewal_becomes_renewed(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    """Activity browser test F5 (spec 9, D3): the old tenancy already ends on the day before
    the renewal starts, set with the End form. It does not end earlier, so the renewal ends it:
    the reason becomes `renewed`, and the End form, a notice and the move-out record are all
    refused."""
    w = await _world(issuer, idp, migrator_engine)
    end = TODAY + timedelta(days=30)
    await _fixed_term(migrator_engine, w, TODAY - timedelta(days=330), end)
    await create_deposit(
        migrator_engine, w["agency"], w["tenancy"], w["staff_user"], received_on=TODAY
    )
    await create_rent_account(
        migrator_engine,
        w["agency"],
        w["tenancy"],
        w["staff_user"],
        first_due_on=TODAY - timedelta(days=330),
        charged_through=end + timedelta(days=40),  # nothing left for the charge job to add
    )
    for due in (TODAY - timedelta(days=5), end - timedelta(days=2), end + timedelta(days=3)):
        await create_rent_entry(
            migrator_engine, w["agency"], w["tenancy"], None, kind="charge", effective_on=due
        )
    url = f"/api/v1/tenancies/{w['tenancy']}"
    body = {"ended_on": end.isoformat(), "end_reason": "fixed_term_ended"}
    assert (await client.post(f"{url}/end", headers=w["staff"], json=body)).status_code == 200
    before = (await client.get(f"{url}/move-out", headers=w["staff"])).json()
    assert (before["open"], before["renewed"], before["can_edit"]) == (True, False, True)
    charges = (
        "SELECT effective_on, reversed_at IS NULL FROM rent_entries "
        "WHERE tenancy_id = :t AND kind = 'charge' ORDER BY effective_on, created_at"
    )
    charged = await _sql(migrator_engine, w["agency"], charges, t=w["tenancy"])
    assert (end + timedelta(days=3), False) in charged  # the scheduled end reversed it

    draft = await _renewal_ready(client, migrator_engine, w, end + timedelta(days=1))
    assert (await _activate(client, w, draft)).status_code == 200
    # The day did not move, so the rent charges are exactly as the End form left them.
    assert await _sql(migrator_engine, w["agency"], charges, t=w["tenancy"]) == charged
    old = await _get(client, w, w["tenancy"])
    assert (old["status"], old["ended_on"], old["end_reason"], old["renewal_state"]) == (
        "active",
        end.isoformat(),
        "renewed",
        "renewed",
    )
    for headers in (w["staff"], w["landlord_h"], w["tenant_h"]):
        seen = (await client.get(f"{url}/move-out", headers=headers)).json()
        assert (seen["renewed"], seen["open"], seen["end_reason"]) == (True, False, "renewed")
        for flag in ("can_edit", "can_give_address", "can_record_notice", "can_withdraw_notice"):
            assert seen[flag] is False, flag
        assert seen["deposit"] is None  # no deposit return on a renewed tenancy
    deposit = (await client.get(f"{url}/deposit", headers=w["staff"])).json()
    assert (deposit["carried_to_renewal"], deposit["can_edit"]) == (True, False)

    # Nothing the page no longer offers is accepted by the server either.
    nobody = "This tenancy was renewed: nobody is moving out"
    details = {
        "move_out_on": end.isoformat(),
        "keys_returned_on": None,
        "keys_note": "",
        "meters_read_on": None,
        "meter_readings": "",
        "deposit_response": "not_recorded",
        "deposit_returned_on": None,
        "note": "",
    }
    r = await client.put(f"{url}/move-out", headers=w["staff"], json=details)
    assert (r.status_code, r.json()["detail"]) == (409, nobody)
    for headers in (w["staff"], w["tenant_h"]):
        r = await client.put(
            f"{url}/move-out/forwarding-address", headers=headers, json={"address": "1 New Road"}
        )
        assert (r.status_code, r.json()["detail"]) == (409, nobody)
    notice = {
        "given_by": "tenant",
        "given_on": TODAY.isoformat(),
        "last_day": (TODAY + timedelta(days=5)).isoformat(),
        "note": "",
    }
    r = await client.post(f"{url}/notice", headers=w["staff"], json=notice)
    assert (r.status_code, r.json()["detail"]) == (409, nobody)
    for day in (end, end - timedelta(days=3)):
        body = {"ended_on": day.isoformat(), "end_reason": "other"}
        r = await client.post(f"{url}/end", headers=w["staff"], json=body)
        assert (r.status_code, r.json()["detail"]) == (409, RENEWED_END), day
    assert (await client.delete(f"{url}/end", headers=w["staff"])).status_code == 409
    after = await _get(client, w, w["tenancy"])
    assert (after["ended_on"], after["end_reason"]) == (end.isoformat(), "renewed")
    rows = await audit_rows(migrator_engine, w["agency"], "tenancy.schedule_end")
    assert rows[-1]["metadata"] == {"end_reason": "renewed", "ended_on": end.isoformat()}


async def test_a_renewal_overlapping_another_tenancy_is_refused_and_nothing_changes(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    """The old tenancy is left out of the overlap pre-check, nothing else is: a third tenancy
    starting after the old one's scheduled end still blocks a renewal that reaches into it."""
    w = await _world(issuer, idp, migrator_engine)
    await _fixed_term(migrator_engine, w, TODAY - timedelta(days=300), TODAY + timedelta(days=60))
    old_end = TODAY + timedelta(days=10)
    r = await client.post(
        f"/api/v1/tenancies/{w['tenancy']}/end",
        headers=w["staff"],
        json={"ended_on": old_end.isoformat(), "end_reason": "notice_given"},
    )
    assert r.status_code == 200, r.text
    third = await create_tenancy(
        migrator_engine,
        w["agency"],
        w["property"],
        status="active",
        start_date=old_end + timedelta(days=1),
        end_date=old_end + timedelta(days=100),
    )
    draft = await _renewal_ready(client, migrator_engine, w, old_end + timedelta(days=50))
    r = await _activate(client, w, draft)
    assert (r.status_code, r.json()["detail"]) == (
        409,
        "This tenancy overlaps another active tenancy on the property",
    )
    old = await _get(client, w, w["tenancy"])
    assert (old["ended_on"], old["end_reason"]) == (old_end.isoformat(), "notice_given")
    assert (await _get(client, w, draft))["status"] == "draft"
    assert (await _get(client, w, third))["status"] == "active"


async def test_a_draft_moved_before_the_old_start_cannot_be_activated(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    old_start = TODAY - timedelta(days=300)
    await _fixed_term(migrator_engine, w, old_start, TODAY + timedelta(days=60))
    draft = await _renewal_ready(client, migrator_engine, w, TODAY + timedelta(days=61))
    await _sql(
        migrator_engine,
        w["agency"],
        "UPDATE tenancies SET start_date = :s, end_date = NULL WHERE id = :t",
        s=old_start,
        t=UUID(draft),
    )
    r = await _activate(client, w, draft)
    assert (r.status_code, r.json()["detail"]) == (409, TOO_EARLY)
    old = await _get(client, w, w["tenancy"])
    assert (old["status"], old["ended_on"]) == ("active", None)


async def test_only_tenants_with_access_are_copied_and_the_lead_is_kept(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    await _fixed_term(migrator_engine, w, TODAY - timedelta(days=300), TODAY + timedelta(days=60))
    second = await create_user(migrator_engine, full_name="Sam Second")
    await create_membership(migrator_engine, w["agency"], second, "tenant")
    await add_tenancy_tenant(migrator_engine, w["agency"], w["tenancy"], user_id=second)
    gone = await create_user(migrator_engine, full_name="Gil Gone")
    await add_tenancy_tenant(migrator_engine, w["agency"], w["tenancy"], user_id=gone)
    r = await _start(client, w, TODAY + timedelta(days=61))
    assert r.status_code == 201, r.text
    tenants = {(t["user_id"], t["is_lead"]) for t in r.json()["tenants"]}
    assert tenants == {(str(w["tenant"]), True), (str(second), False)}


async def test_activation_is_refused_while_the_old_deposit_is_being_settled(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    """Spec 9, D4: deductions or a return date on the old tenancy's deposit would be stranded
    once the renewal ends it with `renewed` (no move-out applies then): refused before any
    change, until the deductions are reversed and the return date is cleared."""
    w = await _world(issuer, idp, migrator_engine)
    await _fixed_term(migrator_engine, w, TODAY - timedelta(days=300), TODAY + timedelta(days=60))
    deposit = await create_deposit(
        migrator_engine, w["agency"], w["tenancy"], w["staff_user"], received_on=TODAY
    )
    url = f"/api/v1/tenancies/{w['tenancy']}"
    notice_end = TODAY + timedelta(days=90)
    r = await client.post(
        f"{url}/end",
        headers=w["staff"],
        json={"ended_on": notice_end.isoformat(), "end_reason": "notice_given"},
    )
    assert r.status_code == 200, r.text
    deduction = await create_deposit_deduction(
        migrator_engine, w["agency"], w["tenancy"], deposit, w["staff_user"]
    )
    draft = await _renewal_ready(client, migrator_engine, w, TODAY + timedelta(days=61))

    r = await _activate(client, w, draft)
    assert (r.status_code, r.json()["detail"]) == (409, SETTLING)
    old = await _get(client, w, w["tenancy"])
    assert (old["ended_on"], old["end_reason"]) == (notice_end.isoformat(), "notice_given")
    assert (await _get(client, w, draft))["status"] == "draft"

    r = await client.post(
        f"/api/v1/deposit-deductions/{deduction}/reverse",
        headers=w["staff"],
        json={"reason": "Renewing"},
    )
    assert r.status_code == 200, r.text
    details = {
        "move_out_on": None,
        "keys_returned_on": None,
        "keys_note": "",
        "meters_read_on": None,
        "meter_readings": "",
        "deposit_response": "agreed",
        "deposit_returned_on": TODAY.isoformat(),
        "note": "",
    }
    # D26 keeps a return date before the last day out of the API; one recorded before that
    # rule (or by the operator) still blocks the activation.
    await create_move_out(
        migrator_engine, w["agency"], w["tenancy"], w["staff_user"], deposit_returned_on=TODAY
    )
    r = await _activate(client, w, draft)
    assert (r.status_code, r.json()["detail"]) == (409, SETTLING)

    r = await client.put(
        f"{url}/move-out", headers=w["staff"], json=details | {"deposit_returned_on": None}
    )
    assert r.status_code == 200, r.text
    assert (await _activate(client, w, draft)).status_code == 200
    rows = await audit_rows(migrator_engine, w["agency"], "tenancy.renewed")
    assert rows[-1]["metadata"]["deposit_carried"] is True


async def test_a_carried_deposit_received_long_ago_can_still_be_edited(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    old_start = TODAY - timedelta(days=800)
    await _fixed_term(migrator_engine, w, old_start, TODAY - timedelta(days=70))
    await create_deposit(
        migrator_engine, w["agency"], w["tenancy"], w["staff_user"], received_on=old_start
    )
    draft = await _renewal_ready(client, migrator_engine, w, TODAY)
    assert (await _activate(client, w, draft)).status_code == 200
    got = (await client.get(f"/api/v1/tenancies/{draft}/deposit", headers=w["staff"])).json()
    assert got["received_on"] == old_start.isoformat()
    assert got["earliest_received_on"] <= old_start.isoformat()
    r = await client.put(
        f"/api/v1/tenancies/{draft}/deposit",
        headers=w["staff"],
        json={
            "amount_pence": got["amount_pence"],
            "received_on": got["received_on"],
            "held_by": got["held_by"],
            "scheme_name": got["scheme_name"],
            "reference": "NEW-REF",
            "protected_on": None,
            "information_given_on": None,
            "note": "",
        },
    )
    assert r.status_code == 200, r.text


async def test_the_old_tenancy_ending_today_through_a_renewal_reverses_todays_charge(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    await _fixed_term(migrator_engine, w, TODAY - timedelta(days=400), TODAY - timedelta(days=30))
    await create_rent_account(
        migrator_engine, w["agency"], w["tenancy"], w["staff_user"], first_due_on=TODAY
    )
    await create_rent_entry(
        migrator_engine, w["agency"], w["tenancy"], None, kind="charge", effective_on=TODAY
    )
    draft = await _renewal_ready(client, migrator_engine, w, TODAY)
    assert (await _activate(client, w, draft)).status_code == 200
    live = await _sql(
        migrator_engine,
        w["agency"],
        "SELECT count(*) FROM rent_entries WHERE tenancy_id = :t AND kind = 'charge' "
        "AND reversed_at IS NULL",
        t=w["tenancy"],
    )
    assert live == [(0,)]
    # Tenants keep their access (D12) and are tenants of the new tenancy too.
    assert await _membership_status(migrator_engine, w["agency"], w["tenant"], "tenant") == "active"
    seen = await client.get(f"/api/v1/tenancies/{draft}", headers=w["tenant_h"])
    assert seen.status_code == 200, seen.text


async def test_concurrent_starts_and_activations_make_one_renewal(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    """Double submit: the old tenancy (start) and the draft (activate) are locked, so the
    second request waits and then sees the first one's result."""
    w = await _world(issuer, idp, migrator_engine)
    end = TODAY + timedelta(days=30)
    await _fixed_term(migrator_engine, w, TODAY - timedelta(days=330), end)
    await create_deposit(
        migrator_engine, w["agency"], w["tenancy"], w["staff_user"], received_on=TODAY
    )
    starts = await asyncio.gather(
        _start(client, w, end + timedelta(days=1)), _start(client, w, end + timedelta(days=1))
    )
    assert sorted(r.status_code for r in starts) == [201, 409]
    draft = next(r for r in starts if r.status_code == 201).json()["id"]
    await complete_agreement(migrator_engine, w["agency"], UUID(draft))
    done = await asyncio.gather(_activate(client, w, draft), _activate(client, w, draft))
    assert sorted(r.status_code for r in done) == [200, 409]
    assert len(await audit_rows(migrator_engine, w["agency"], "tenancy.renewed")) == 1
    copies = await _sql(
        migrator_engine,
        w["agency"],
        "SELECT count(*) FROM tenancy_deposits WHERE tenancy_id = :n",
        n=UUID(draft),
    )
    assert copies == [(1,)]


async def test_the_end_of_a_renewed_tenancy_cannot_be_changed(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    """Spec 9, D3: once the renewal is active the old tenancy's end belongs to it, so the
    reason `renewed` is never overwritten, not even by an earlier day."""
    w = await _world(issuer, idp, migrator_engine)
    end = TODAY + timedelta(days=30)
    await _fixed_term(migrator_engine, w, TODAY - timedelta(days=330), end)
    draft = await _renewal_ready(client, migrator_engine, w, end + timedelta(days=1))
    assert (await _activate(client, w, draft)).status_code == 200
    for day in (TODAY + timedelta(days=10), end, TODAY):
        r = await client.post(
            f"/api/v1/tenancies/{w['tenancy']}/end",
            headers=w["staff"],
            json={"ended_on": day.isoformat(), "end_reason": "notice_given"},
        )
        assert (r.status_code, r.json()["detail"]) == (409, RENEWED_END), day
    old = await _get(client, w, w["tenancy"])
    assert (old["status"], old["ended_on"], old["end_reason"]) == (
        "active",
        end.isoformat(),
        "renewed",
    )


async def test_an_earlier_end_kept_by_an_active_renewal_cannot_be_changed(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    await _fixed_term(migrator_engine, w, TODAY - timedelta(days=300), TODAY + timedelta(days=60))
    early_end = TODAY + timedelta(days=10)
    url = f"/api/v1/tenancies/{w['tenancy']}/end"
    body = {"ended_on": early_end.isoformat(), "end_reason": "notice_given"}
    assert (await client.post(url, headers=w["staff"], json=body)).status_code == 200
    draft = await _renewal_ready(client, migrator_engine, w, TODAY + timedelta(days=30))
    # While the renewal is a draft the end can still change.
    moved = early_end - timedelta(days=1)
    body = {"ended_on": moved.isoformat(), "end_reason": "other"}
    assert (await client.post(url, headers=w["staff"], json=body)).status_code == 200
    assert (await _activate(client, w, draft)).status_code == 200
    body = {"ended_on": (moved - timedelta(days=1)).isoformat(), "end_reason": "other"}
    r = await client.post(url, headers=w["staff"], json=body)
    assert (r.status_code, r.json()["detail"]) == (409, RENEWED_END)
    assert (await _get(client, w, w["tenancy"]))["ended_on"] == moved.isoformat()


async def test_no_return_date_for_a_deposit_carried_over_and_no_notification(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    """An earlier end is left alone by the renewal (D3), so the old move-out stays open, but
    its deposit now sits on the renewal (D4): no return date is recorded there."""
    w = await _world(issuer, idp, migrator_engine)
    await _fixed_term(migrator_engine, w, TODAY - timedelta(days=300), TODAY + timedelta(days=60))
    await create_deposit(
        migrator_engine, w["agency"], w["tenancy"], w["staff_user"], received_on=TODAY
    )
    url = f"/api/v1/tenancies/{w['tenancy']}"
    body = {"ended_on": (TODAY + timedelta(days=10)).isoformat(), "end_reason": "notice_given"}
    assert (await client.post(f"{url}/end", headers=w["staff"], json=body)).status_code == 200
    draft = await _renewal_ready(client, migrator_engine, w, TODAY + timedelta(days=30))
    assert (await _activate(client, w, draft)).status_code == 200
    seen = (await client.get(f"{url}/move-out", headers=w["staff"])).json()
    assert seen["can_record_notice"] is False
    r = await client.post(
        f"{url}/notice",
        headers=w["staff"],
        json={
            "given_by": "tenant",
            "given_on": TODAY.isoformat(),
            "last_day": (TODAY + timedelta(days=5)).isoformat(),
            "note": "",
        },
    )
    assert (r.status_code, r.json()["detail"]) == (
        409,
        RENEWED_END,
    )
    before = await _titles(client, w["tenant_h"])
    details = {
        "move_out_on": None,
        "keys_returned_on": None,
        "keys_note": "",
        "meters_read_on": None,
        "meter_readings": "",
        "deposit_response": "agreed",
        "deposit_returned_on": TODAY.isoformat(),
        "note": "",
    }
    r = await client.put(f"{url}/move-out", headers=w["staff"], json=details)
    assert r.status_code == 422, r.text
    [error] = r.json()["errors"]
    assert (error["loc"][-1], error["msg"]) == (
        "deposit_returned_on",
        "The deposit was carried over to the renewal",
    )
    assert await _titles(client, w["tenant_h"]) == before
    r = await client.put(
        f"{url}/move-out", headers=w["staff"], json=details | {"deposit_returned_on": None}
    )
    assert r.status_code == 200, r.text
    assert await _titles(client, w["tenant_h"]) == before


async def test_a_tenant_not_on_the_renewal_does_not_see_it(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    from tests.auth_helpers import bearer_for_role

    w = await _world(issuer, idp, migrator_engine)
    end = TODAY + timedelta(days=40)
    await _fixed_term(migrator_engine, w, TODAY - timedelta(days=325), end)
    draft = (await _start(client, w, end + timedelta(days=1))).json()["id"]
    # A tenant added to the current tenancy after the renewal started is not on it.
    late = await bearer_for_role(issuer, idp, migrator_engine, "tenant", w["agency"])
    await add_tenancy_tenant(migrator_engine, w["agency"], w["tenancy"], user_id=late["user"])
    url = f"/api/v1/tenancies/{w['tenancy']}"

    on = (await client.get(url, headers=w["tenant_h"])).json()
    assert (on["renewal_tenancy_id"], on["renewal_state"]) == (draft, "in_progress")
    off = (await client.get(url, headers=late["headers"])).json()
    assert (off["renewal_tenancy_id"], off["renewal_state"]) == (None, "none")
    staff = await _get(client, w, w["tenancy"])
    assert (staff["renewal_tenancy_id"], staff["renewal_state"]) == (draft, "in_progress")


async def _notice(client: AsyncClient, w: dict[str, Any], last: date, given_by: str) -> None:
    r = await client.post(
        f"/api/v1/tenancies/{w['tenancy']}/notice",
        headers=w["staff"],
        json={
            "given_by": given_by,
            "given_on": TODAY.isoformat(),
            "last_day": last.isoformat(),
            "note": "",
        },
    )
    assert r.status_code == 201, r.text


async def _feed(client: AsyncClient, w: dict[str, Any], headers: Any) -> list[str]:
    r = await client.get(
        "/api/v1/activity", headers=headers, params={"tenancy_id": str(w["tenancy"])}
    )
    assert r.status_code == 200, r.text
    return [i["text"] for i in r.json()["items"]]


NO_LONGER = "The notice no longer applies because the tenancy was renewed"


@pytest.mark.parametrize("given_by", ["tenant", "agency"])
@pytest.mark.parametrize("starts_in", [0, 30])
async def test_a_renewal_withdraws_the_notice_on_the_tenancy_it_ends(
    given_by: str,
    starts_in: int,
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    """Spec 9, D34: in the activation's own transaction, whoever gave the notice, whether the
    old tenancy ends now or on a later day; and the daily job then changes nothing."""
    w = await _world(issuer, idp, migrator_engine)
    start = TODAY + timedelta(days=starts_in)
    await _fixed_term(migrator_engine, w, TODAY - timedelta(days=300), TODAY + timedelta(days=60))
    await _notice(client, w, TODAY + timedelta(days=45), given_by)
    draft = await _renewal_ready(client, migrator_engine, w, start)
    assert (await _activate(client, w, draft)).status_code == 200

    old = await _get(client, w, w["tenancy"])
    assert (old["status"], old["end_reason"]) == ("active" if starts_in else "ended", "renewed")
    assert old["ended_on"] == (start - timedelta(days=1)).isoformat()
    for headers in (w["staff"], w["landlord_h"], w["tenant_h"]):
        seen = (
            await client.get(f"/api/v1/tenancies/{w['tenancy']}/move-out", headers=headers)
        ).json()
        assert seen["notice"] is None and seen["can_withdraw_notice"] is False
        assert len(seen["withdrawn_notices"]) == 1
        lines = await _feed(client, w, headers)
        assert lines.count(NO_LONGER) == 1 and "Notice withdrawn" not in lines
        assert any(line.startswith("Notice given by") for line in lines)
    [row] = await audit_rows(migrator_engine, w["agency"], "move_out.notice_withdraw")
    assert row["metadata"]["by_renewal"] is True
    for headers in (w["tenant_h"], w["landlord_h"]):
        titles = [t for t, _ in await _titles(client, headers)]
        assert sum("has been withdrawn" in t for t in titles) == 1

    async with AsyncSession(migrator_engine) as db, db.begin():
        await end_agency(
            db, w["agency"], now=datetime.combine(start, time(12), UTC) + timedelta(days=1)
        )
    assert (await _get(client, w, w["tenancy"]))["status"] == "ended"
    assert (await _feed(client, w, w["staff"])).count(NO_LONGER) == 1
    assert len(await audit_rows(migrator_engine, w["agency"], "move_out.notice_withdraw")) == 1


async def test_a_notice_ending_the_tenancy_before_the_renewal_stands_and_cannot_be_withdrawn(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    """Spec 9, D35: the notice, not the renewal, ends the tenancy. Withdrawing it would run
    into the renewal, which the server refuses, so it is not offered."""
    w = await _world(issuer, idp, migrator_engine)
    url = f"/api/v1/tenancies/{w['tenancy']}"
    await _fixed_term(migrator_engine, w, TODAY - timedelta(days=300), TODAY + timedelta(days=60))
    await _notice(client, w, TODAY + timedelta(days=10), "tenant")
    before = (await client.get(f"{url}/move-out", headers=w["staff"])).json()
    assert before["can_withdraw_notice"] is True
    draft = await _renewal_ready(client, migrator_engine, w, TODAY + timedelta(days=30))
    assert (await _activate(client, w, draft)).status_code == 200
    seen = (await client.get(f"{url}/move-out", headers=w["staff"])).json()
    assert seen["notice"] is not None and seen["end_reason"] == "notice_given"
    assert seen["can_withdraw_notice"] is False
    r = await client.post(f"{url}/notice/withdraw", headers=w["staff"], json={"reason": "Stays"})
    assert r.status_code == 409
    assert NO_LONGER not in await _feed(client, w, w["staff"])


async def test_a_notice_left_on_a_renewed_tenancy_reads_as_no_longer_applying(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    """A renewal activated before D34 left its notice live: nothing is rewritten, it is shown
    as no longer applying from the day the renewal was activated."""
    w = await _world(issuer, idp, migrator_engine)
    await _fixed_term(migrator_engine, w, TODAY - timedelta(days=300), TODAY + timedelta(days=60))
    draft = await _renewal_ready(client, migrator_engine, w, TODAY)
    assert (await _activate(client, w, draft)).status_code == 200
    await create_notice(
        migrator_engine,
        w["agency"],
        w["tenancy"],
        w["staff_user"],
        last_day=TODAY + timedelta(days=45),
    )
    await _sql(
        migrator_engine,
        w["agency"],
        "UPDATE tenancies SET activated_at = now() + interval '1 minute' WHERE id = :t",
        t=UUID(draft),
    )
    for headers in (w["staff"], w["landlord_h"], w["tenant_h"]):
        lines = await _feed(client, w, headers)
        assert lines.count(NO_LONGER) == 1
        given = next(i for i, line in enumerate(lines) if line.startswith("Notice given by"))
        assert lines.index(NO_LONGER) < given  # newest first
