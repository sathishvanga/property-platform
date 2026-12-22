from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import event, text
from sqlalchemy.engine import Engine
from sqlalchemy.ext.asyncio import AsyncEngine

from app.viewings.rules import london_today
from tests.factories import (
    _scoped,
    complete_agreement,
    create_deposit,
    create_inspection,
    create_issue,
    create_move_out,
    create_notice,
    create_rent_account,
    create_rent_entry,
)
from tests.fakes import FakeIdentityProvider
from tests.integration.test_conversations_api import _world
from tests.integration.test_renewals_api import _fixed_term, _start
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
TODAY = london_today()
SECRETS = (
    "Secret note about the notice",
    "1 Secret Lane, Leeds LS1 1AA",
    "Secret leaking tap title",
    "Secret kitchen description",
    "Bounced secret reason",
    "Secret meter 999",
    "Secret keys note",
)


def uk(d: Any) -> str:
    return f"{d:%d %b %Y}"


async def add_status_change(
    engine: AsyncEngine, agency: UUID, issue: UUID, author: UUID, to_status: str
) -> None:
    async with engine.begin() as conn:
        await _scoped(conn, agency)
        await conn.execute(
            text(
                "INSERT INTO issue_updates (agency_id, issue_id, author_user_id, kind, "
                "from_status, to_status) VALUES (:a, :i, :by, 'status_change', 'submitted', :s)"
            ),
            {"a": agency, "i": issue, "by": author, "s": to_status},
        )


async def add_agreement_event(
    engine: AsyncEngine, agency: UUID, tenancy: UUID, action: str, reason: str | None = None
) -> None:
    async with engine.begin() as conn:
        await _scoped(conn, agency)
        await conn.execute(
            text(
                "INSERT INTO agreements (agency_id, tenancy_id, jurisdiction, "
                "landlord_approval_required) "
                "SELECT :a, :t, p.jurisdiction, false FROM tenancies t "
                "JOIN properties p ON p.id = t.property_id WHERE t.id = :t "
                "AND NOT EXISTS (SELECT 1 FROM agreements WHERE tenancy_id = :t)"
            ),
            {"a": agency, "t": tenancy},
        )
        await conn.execute(
            text(
                "INSERT INTO agreement_events (agency_id, agreement_id, action, reason) "
                "SELECT :a, id, :act, :r FROM agreements WHERE tenancy_id = :t LIMIT 1"
            ),
            {"a": agency, "t": tenancy, "act": action, "r": reason},
        )


async def full_world(
    issuer: FakeIssuer, idp: FakeIdentityProvider, engine: AsyncEngine
) -> dict[str, Any]:
    """The `_world` of the conversations tests with one row of every source on the tenancy."""
    w = await _world(issuer, idp, engine)
    a, t, staff = w["agency"], w["tenancy"], w["staff_user"]
    await create_rent_account(engine, a, t, staff)
    await create_rent_entry(engine, a, t, staff, amount_pence=85000, note="Secret note about rent")
    await create_rent_entry(engine, a, t, staff, amount_pence=40000)
    await create_rent_entry(
        engine,
        a,
        t,
        staff,
        amount_pence=12345,
        reversed_at=datetime.now(UTC),
        reversal_reason="Bounced secret reason",
    )
    await create_deposit(engine, a, t, staff, amount_pence=120000)
    last_day = TODAY + timedelta(days=40)
    await create_notice(engine, a, t, staff, last_day=last_day, note="Secret note about the notice")
    await create_move_out(
        engine,
        a,
        t,
        staff,
        forwarding_address="1 Secret Lane, Leeds LS1 1AA",
        keys_note="Secret keys note",
        meter_readings="Secret meter 999",
    )
    issue = await create_issue(
        engine,
        a,
        w["property"],
        w["tenant"],
        tenancy_id=t,
        title="Secret leaking tap title",
        description="Secret kitchen description",
    )
    await add_status_change(engine, a, issue, staff, "in_progress")
    planned = TODAY + timedelta(days=10)
    await create_inspection(engine, a, w["property"], staff, tenancy_id=t, planned_on=planned)
    await create_inspection(
        engine,
        a,
        w["property"],
        staff,
        tenancy_id=t,
        status="requested",
        requested_by=w["landlord"],
        request_note="Secret request note",
    )
    await add_agreement_event(engine, a, t, "release")
    await add_agreement_event(engine, a, t, "request_correction", "Secret correction reason")
    w |= {"issue": issue, "planned": planned, "last_day": last_day}
    return w


async def feed(client: AsyncClient, headers: dict[str, str], **params: Any) -> dict[str, Any]:
    r = await client.get("/api/v1/activity", headers=headers, params=params)
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()
    return out


async def all_items(client: AsyncClient, headers: dict[str, str], **params: Any) -> list[Any]:
    items: list[Any] = []
    cursor = None
    while True:
        page = await feed(client, headers, **params, **({"cursor": cursor} if cursor else {}))
        items += page["items"]
        cursor = page["next_cursor"]
        if not cursor:
            return items


async def test_staff_see_every_source_in_plain_words(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await full_world(issuer, idp, migrator_engine)
    r = await client.get(
        "/api/v1/activity", headers=w["staff"], params={"tenancy_id": str(w["tenancy"])}
    )
    assert r.status_code == 200, r.text
    for secret in (*SECRETS, "Secret note about rent", "Secret request note", "Secret correction"):
        assert secret not in r.text
    items = r.json()["items"]
    texts = {i["text"] for i in items}
    assert {
        "Payment of £850.00 recorded",
        "Payment of £400.00 recorded",
        "Payment of £123.45 recorded",
        "Payment of £123.45 reversed",
        "Deposit recorded",
        f"Notice given by the tenant, last day {uk(w['last_day'])}",
        "Move-out details recorded",
        "Issue ISS-00001 reported",
        "Work on issue ISS-00001 is in progress",
        f"Inspection INS-00001 booked for {uk(w['planned'])}",
        "Inspection INS-00002 requested",
        "Agreement sent for signing",
    } <= texts
    assert any(t.startswith("Tenancy drafted, starting ") for t in texts)
    assert any(t.startswith("Tenancy started on ") for t in texts)
    # Only facts every viewer sees: correction requests are not in the feed.
    assert not any("correction" in t.lower() for t in texts)
    assert {i["tenancy_id"] for i in items} == {str(w["tenancy"])}
    by_text = {i["text"]: i for i in items}
    assert by_text["Issue ISS-00001 reported"]["link_kind"] == "issue"
    assert by_text["Issue ISS-00001 reported"]["link_id"] == str(w["issue"])
    # The deposit line opens the tenancy, where the Deposit card is (browser test F2), and
    # still counts as "Rent and deposits".
    deposit = by_text["Deposit recorded"]
    assert (deposit["category"], deposit["link_kind"]) == ("rent", "tenancy")
    assert deposit["link_id"] == str(w["tenancy"])
    assert by_text["Payment of £850.00 recorded"]["link_kind"] == "rent"
    # The deposit amount can be edited later, so the line never shows it (review ruling R4).
    assert "1,200.00" not in r.text
    assert by_text["Agreement sent for signing"]["link_kind"] == "agreement"
    assert by_text["Move-out details recorded"]["category"] == "move_out"
    assert all(i["property_label"] for i in items)
    occurred = [i["occurred_at"] for i in items]
    assert occurred == sorted(occurred, reverse=True)


async def test_filters_and_paging(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await full_world(issuer, idp, migrator_engine)
    h = w["staff"]
    every = (await feed(client, h, limit=50))["items"]
    paged = await all_items(client, h, limit=2)
    assert [i["id"] for i in paged] == [i["id"] for i in every]
    assert len({i["id"] for i in paged}) == len(paged)

    rent = (await feed(client, h, category="rent"))["items"]
    assert rent and {i["category"] for i in rent} == {"rent"}
    issues = (await feed(client, h, category="issues"))["items"]
    assert {i["text"] for i in issues} == {
        "Work on issue ISS-00001 is in progress",
        "Issue ISS-00001 reported",
    }

    tomorrow = (TODAY + timedelta(days=1)).isoformat()
    assert (await feed(client, h, date_from=tomorrow))["items"] == []
    today = await feed(client, h, date_from=TODAY.isoformat(), date_to=TODAY.isoformat(), limit=50)
    assert [i["id"] for i in today["items"]] == [i["id"] for i in every]
    yesterday = (TODAY - timedelta(days=1)).isoformat()
    assert (await feed(client, h, date_to=yesterday))["items"] == []

    r = await client.get(
        "/api/v1/activity", headers=h, params={"date_from": tomorrow, "date_to": yesterday}
    )
    assert r.status_code == 422
    [error] = r.json()["errors"]
    assert error["msg"] == "The start date must be on or before the end date"
    r = await client.get("/api/v1/activity", headers=h, params={"cursor": "not-a-cursor"})
    assert r.status_code == 400
    r = await client.get("/api/v1/activity", headers=h, params={"category": "messages"})
    assert r.status_code == 422


async def test_dates_at_either_end_of_the_calendar_are_never_an_error(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    """Browser test F1: a bound that cannot be worked out (the day after 31 Dec 9999) is
    skipped, so any real date gives a list and never a server error."""
    w = await full_world(issuer, idp, migrator_engine)
    h = w["staff"]
    every = [i["id"] for i in (await feed(client, h, limit=50))["items"]]
    assert every
    for params in (
        {"date_to": "9999-12-31"},
        {"date_from": "0001-01-01"},
        {"date_from": "0001-01-01", "date_to": "9999-12-31"},
    ):
        assert [i["id"] for i in (await feed(client, h, limit=50, **params))["items"]] == every
    assert (await feed(client, h, date_from="9999-12-31"))["items"] == []
    assert (await feed(client, h, date_to="0001-01-01"))["items"] == []


async def test_property_scope_and_ended_tenancy(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine, tenancy_status="ended")
    items = (await feed(client, w["staff"], property_id=str(w["property"])))["items"]
    assert {i["property_id"] for i in items} == {str(w["property"])}
    ended = [i for i in items if i["text"].startswith("Tenancy ended on ")]
    assert len(ended) == 1
    # The landlord's property scope shows the same rows.
    landlord = (await feed(client, w["landlord_h"], property_id=str(w["property"])))["items"]
    assert [i["id"] for i in landlord] == [i["id"] for i in items]


async def test_a_deposit_carried_over_to_a_renewal_is_not_called_recorded(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    """Browser test F4: activating a renewal copies the deposit record; nothing was recorded."""
    w = await _world(issuer, idp, migrator_engine)
    end = TODAY + timedelta(days=10)
    await _fixed_term(migrator_engine, w, TODAY - timedelta(days=355), end)
    await create_deposit(migrator_engine, w["agency"], w["tenancy"], w["staff_user"])
    renewal = (await _start(client, w, end + timedelta(days=1))).json()["id"]
    await complete_agreement(migrator_engine, w["agency"], UUID(renewal))
    r = await client.post(f"/api/v1/tenancies/{renewal}/activate", headers=w["staff"])
    assert r.status_code == 200, r.text

    carried = "Deposit carried over from the previous tenancy"
    for headers in (w["staff"], w["landlord_h"], w["tenant_h"]):
        new = (await feed(client, headers, tenancy_id=renewal, category="rent"))["items"]
        assert [i["text"] for i in new] == [carried]
        assert (new[0]["link_kind"], new[0]["link_id"]) == ("tenancy", renewal)
        old = (await feed(client, headers, tenancy_id=str(w["tenancy"]), category="rent"))["items"]
        assert [i["text"] for i in old] == ["Deposit recorded"]


SAME_MOMENT = datetime(2026, 12, 1, 9, 30, tzinfo=UTC)
TIMESTAMPS = (
    ("rent_entries", "created_at"),
    ("rent_entries", "reversed_at"),
    ("tenancy_deposits", "created_at"),
    ("tenancy_notices", "recorded_at"),
    ("move_outs", "created_at"),
    ("issue_updates", "created_at"),
    ("inspection_updates", "created_at"),
    ("agreement_events", "created_at"),
    ("tenancies", "created_at"),
    ("tenancies", "activated_at"),
)


async def test_paging_is_exact_when_many_events_share_one_moment(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await full_world(issuer, idp, migrator_engine)
    a, t, staff = w["agency"], w["tenancy"], w["staff_user"]
    for pence in range(1000, 1012):
        await create_rent_entry(migrator_engine, a, t, staff, amount_pence=pence)
    async with migrator_engine.begin() as conn:
        await _scoped(conn, a)
        # The append-only triggers refuse edits; this test only moves times.
        await conn.execute(text("SET LOCAL session_replication_role = replica"))
        for table, column in TIMESTAMPS:
            await conn.execute(
                text(f"UPDATE {table} SET {column} = :at WHERE {column} IS NOT NULL"),  # noqa: S608
                {"at": SAME_MOMENT},
            )
    h = w["staff"]
    every = (await feed(client, h, tenancy_id=str(t), limit=50))["items"]
    tied = [i for i in every if i["occurred_at"].startswith("2026-12-01T09:30")]
    assert len({i["category"] for i in tied}) >= 5 and len(tied) >= 25
    tied_ids = [i["id"] for i in tied]
    assert tied_ids == sorted(tied_ids, reverse=True)
    for size in (1, 3, 7):
        paged = await all_items(client, h, tenancy_id=str(t), limit=size)
        ids = [i["id"] for i in paged]
        assert len(ids) == len(set(ids)), size  # no repeats
        assert ids == [i["id"] for i in every], size  # no gaps, same order


async def test_each_source_is_limited_before_the_merge(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    """Spec D1: a request reads about one page per source, not the whole workspace."""
    w = await full_world(issuer, idp, migrator_engine)
    seen: list[str] = []

    def capture(_conn: Any, _cursor: Any, statement: str, *_args: Any) -> None:
        if "agreement_events" in statement and "inspection_updates" in statement:
            seen.append(statement)

    event.listen(Engine, "before_cursor_execute", capture)
    try:
        await feed(client, w["staff"], limit=5, date_from=TODAY.isoformat())
    finally:
        event.remove(Engine, "before_cursor_execute", capture)
    [sql] = seen
    branches = sql.count(" UNION ALL ") + 1
    assert branches >= 10
    # One LIMIT per branch plus the final one, each branch ordered newest first.
    assert sql.count("LIMIT") == branches + 1
    assert sql.count("DESC") >= 2 * (branches + 1)


async def test_a_signed_copy_upload_is_one_line_inside_the_agreements_page_limit(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    """A signed copy (a tenant's or another party's) gives "Signed agreement uploaded" to
    everyone who sees the agreement, from the same limited source as the other agreement lines
    (spec D1, D20). Steps only the people involved see stay out."""
    w = await _world(issuer, idp, migrator_engine)
    a, t = w["agency"], w["tenancy"]
    await add_agreement_event(migrator_engine, a, t, "release")
    for _ in range(6):
        await add_agreement_event(migrator_engine, a, t, "upload_signed")
    await add_agreement_event(migrator_engine, a, t, "upload_other_signature")
    for hidden in ("download", "start_review", "accept", "upload_executed"):
        await add_agreement_event(migrator_engine, a, t, hidden)
    await add_agreement_event(migrator_engine, a, t, "request_correction", "Secret correction")
    await add_agreement_event(migrator_engine, a, w["other_tenancy"], "upload_signed")

    expected = ["Signed agreement uploaded"] * 7 + ["Agreement sent for signing"]
    for headers in (w["staff"], w["landlord_h"], w["tenant_h"]):
        r = await client.get(
            "/api/v1/activity", headers=headers, params={"tenancy_id": str(t), "limit": 50}
        )
        assert r.status_code == 200 and "Secret correction" not in r.text
        lines = [i for i in r.json()["items"] if i["category"] == "agreements"]
        assert sorted(i["text"] for i in lines) == sorted(expected)
        assert {(i["link_kind"], i["tenancy_id"]) for i in lines} == {("agreement", str(t))}
    # Another tenancy's tenant sees only their own agreement's line.
    other = (await feed(client, w["other_tenant_h"], category="agreements"))["items"]
    assert [(i["text"], i["tenancy_id"]) for i in other] == [
        ("Signed agreement uploaded", str(w["other_tenancy"]))
    ]

    # Still one limited source: a page of 3 reads 4 agreement rows, and paging walks them all.
    seen: list[str] = []

    def capture(_conn: Any, _cursor: Any, statement: str, *_args: Any) -> None:
        if "agreement_events" in statement and "LIMIT" in statement:
            seen.append(statement)

    event.listen(Engine, "before_cursor_execute", capture)
    try:
        first = await feed(client, w["staff"], category="agreements", tenancy_id=str(t), limit=3)
    finally:
        event.remove(Engine, "before_cursor_execute", capture)
    [sql] = seen
    assert sql.count(" UNION ALL ") == 0  # the agreements type is a single source
    assert sql.count("LIMIT") == 2  # that source, then the merged page
    assert len(first["items"]) == 3 and first["next_cursor"]
    paged = await all_items(client, w["staff"], category="agreements", tenancy_id=str(t), limit=3)
    assert sorted(i["text"] for i in paged) == sorted(expected)
    assert len({i["id"] for i in paged}) == len(expected)
