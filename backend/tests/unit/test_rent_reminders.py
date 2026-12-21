from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest

from app.rent.ledger import LedgerEntry
from app.rent.reminders import (
    DEFAULT_TIMINGS,
    Timings,
    eligible,
    reminder_to_send,
    stage_for,
    still_owed,
)

DUE = date(2027, 3, 10)
T0 = datetime(2027, 1, 1, 9, tzinfo=UTC)


def day(offset: int) -> date:
    """`offset` days after the due date (negative: before it)."""
    return DUE + timedelta(days=offset)


@pytest.mark.parametrize(
    ("offset", "stage"),
    [
        (-4, None),  # too early
        (-3, "before"),  # 3 days before
        (-1, "before"),  # a missed run: still inside the window
        (0, None),  # due today: nothing
        (2, None),
        (3, "after"),  # 3 days after
        (13, "after"),
        (14, "final"),  # 14 days after
        (30, "final"),
        (31, None),  # more than 30 days old: nothing ever again
    ],
)
def test_the_stage_follows_the_default_timings(offset: int, stage: str | None) -> None:
    assert DEFAULT_TIMINGS == Timings(before_days=3, after_days=3, final_days=14)
    assert stage_for(DUE, day(offset), DEFAULT_TIMINGS) == stage


def test_the_stage_follows_a_workspaces_own_timings() -> None:
    timings = Timings(before_days=7, after_days=1, final_days=30)
    assert stage_for(DUE, day(-7), timings) == "before"
    assert stage_for(DUE, day(1), timings) == "after"
    assert stage_for(DUE, day(29), timings) == "after"
    assert stage_for(DUE, day(30), timings) == "final"


def test_only_the_latest_applicable_reminder_goes_and_never_an_earlier_one_later() -> None:
    # The job missed every run between 3 and 14 days after: only the final reminder goes.
    assert reminder_to_send(DUE, day(20), DEFAULT_TIMINGS, sent=set()) == "final"
    assert reminder_to_send(DUE, day(5), DEFAULT_TIMINGS, sent={"before"}) == "after"
    # Each kind at most once.
    assert reminder_to_send(DUE, day(5), DEFAULT_TIMINGS, sent={"after"}) is None
    assert reminder_to_send(DUE, day(-2), DEFAULT_TIMINGS, sent={"before"}) is None
    # A later stage already went (for example the timings were made longer since): never an
    # earlier one after it.
    assert reminder_to_send(DUE, day(5), DEFAULT_TIMINGS, sent={"final"}) is None
    # The managing side's alert does not count as a reminder to the tenants.
    assert reminder_to_send(DUE, day(5), DEFAULT_TIMINGS, sent={"alert"}) == "after"


def test_charges_due_before_tracking_or_before_reminders_were_turned_on_get_none() -> None:
    assert eligible(DUE, tracked_from=DUE, reminders_from=DUE) is True
    assert eligible(DUE, tracked_from=day(1), reminders_from=DUE) is False
    assert eligible(DUE, tracked_from=DUE, reminders_from=day(1)) is False


def _entry(kind: str, pence: int, on: date, *, reversed_: bool = False) -> LedgerEntry:
    return LedgerEntry(uuid4(), kind, pence, on, T0, reversed_)


def test_a_charge_is_still_owed_only_while_it_is_not_fully_covered() -> None:
    feb = _entry("charge", 100_00, day(-28))
    mar = _entry("charge", 100_00, DUE)
    part = _entry("payment", 150_00, day(-20))
    assert still_owed([feb, mar, part], feb.id, day(5)) is False  # oldest first
    assert still_owed([feb, mar, part], mar.id, day(5)) is True  # 50 left
    rest = _entry("payment", 50_00, day(4))
    assert still_owed([feb, mar, part, rest], mar.id, day(5)) is False
    # Covered by a credit or an opening amount paid ahead too.
    ahead = _entry("opening_credit", 100_00, day(-40))
    assert still_owed([ahead, mar], mar.id, day(-3)) is False


def test_a_reversed_or_unknown_charge_is_not_owed() -> None:
    mar = _entry("charge", 100_00, DUE, reversed_=True)
    assert still_owed([mar], mar.id, day(5)) is False
    assert still_owed([], uuid4(), day(5)) is False
    # A reversed payment no longer covers the charge.
    live = _entry("charge", 100_00, DUE)
    bounced = _entry("payment", 100_00, day(-1), reversed_=True)
    assert still_owed([live, bounced], live.id, day(5)) is True
