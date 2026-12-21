from datetime import UTC, date, datetime

from app.rent.schedule import due_dates, nth_due
from app.viewings.rules import london_today


def test_monthly_keeps_the_31st_as_the_anchor_through_short_months() -> None:
    first = date(2027, 1, 31)
    assert [nth_due(first, "monthly", n) for n in range(4)] == [
        date(2027, 1, 31),
        date(2027, 2, 28),
        date(2027, 3, 31),
        date(2027, 4, 30),
    ]


def test_monthly_uses_29_february_in_a_leap_year_and_crosses_the_year() -> None:
    first = date(2027, 11, 30)
    assert due_dates(first, "monthly", after=None, through=date(2028, 3, 31)) == [
        date(2027, 11, 30),
        date(2027, 12, 30),
        date(2028, 1, 30),
        date(2028, 2, 29),
        date(2028, 3, 30),
    ]
    assert nth_due(date(2028, 2, 29), "monthly", 12) == date(2029, 2, 28)


def test_weekly_is_every_seven_days_across_both_clock_changes() -> None:
    # 2027: summer time starts on 28 March and ends on 31 October. Due dates are calendar days.
    assert due_dates(date(2027, 3, 21), "weekly", after=None, through=date(2027, 4, 4)) == [
        date(2027, 3, 21),
        date(2027, 3, 28),
        date(2027, 4, 4),
    ]
    assert due_dates(date(2027, 10, 24), "weekly", after=None, through=date(2027, 11, 7)) == [
        date(2027, 10, 24),
        date(2027, 10, 31),
        date(2027, 11, 7),
    ]


def test_due_dates_continue_after_the_last_one_created() -> None:
    first = date(2027, 1, 31)
    assert due_dates(first, "monthly", after=date(2027, 3, 31), through=date(2027, 6, 30)) == [
        date(2027, 4, 30),
        date(2027, 5, 31),
        date(2027, 6, 30),
    ]
    assert due_dates(first, "monthly", after=date(2027, 6, 30), through=date(2027, 6, 30)) == []
    weekly = due_dates(
        date(2027, 1, 4), "weekly", after=date(2027, 2, 1), through=date(2027, 2, 15)
    )
    assert weekly == [date(2027, 2, 8), date(2027, 2, 15)]
    assert due_dates(date(2027, 5, 1), "monthly", after=None, through=date(2027, 4, 30)) == []


def test_today_is_the_london_date_on_both_sides_of_the_clock_changes() -> None:
    assert london_today(datetime(2027, 6, 30, 23, 30, tzinfo=UTC)) == date(2027, 7, 1)  # BST
    assert london_today(datetime(2027, 12, 31, 23, 30, tzinfo=UTC)) == date(2027, 12, 31)  # GMT
    assert london_today(datetime(2027, 3, 28, 0, 30, tzinfo=UTC)) == date(2027, 3, 28)
    assert london_today(datetime(2027, 10, 30, 23, 30, tzinfo=UTC)) == date(2027, 10, 31)
