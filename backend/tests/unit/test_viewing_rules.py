from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.exceptions import RequestValidationError

from app.viewings.rules import (
    BOOKING_PAST,
    BOOKING_TOO_FAR,
    PHONE_FORMAT,
    TIMES_COUNT,
    TIMES_DUPLICATE,
    TIMES_RANGE,
    check_booking,
    check_phone,
    check_preferred_times,
    london_today,
)

TODAY = date(2027, 3, 1)


def _message(exc: pytest.ExceptionInfo[RequestValidationError]) -> tuple[tuple[str, str], str]:
    error = exc.value.errors()[0]
    return error["loc"], error["msg"]


def test_london_today_follows_the_uk_calendar() -> None:
    # 23:30 UTC on 30 June is already 1 July in London (BST).
    assert london_today(datetime(2027, 6, 30, 23, 30, tzinfo=UTC)) == date(2027, 7, 1)
    assert london_today(datetime(2027, 1, 31, 23, 30, tzinfo=UTC)) == date(2027, 1, 31)


@pytest.mark.parametrize(
    ("times", "message"),
    [
        ([], TIMES_COUNT),
        ([(TODAY + timedelta(days=i), "morning") for i in range(4)], TIMES_COUNT),
        ([(TODAY - timedelta(days=1), "morning")], TIMES_RANGE),
        ([(TODAY + timedelta(days=61), "evening")], TIMES_RANGE),
        ([(TODAY, "evening"), (TODAY, "evening")], TIMES_DUPLICATE),
    ],
)
def test_preferred_time_refusals(times: list[tuple[date, str]], message: str) -> None:
    with pytest.raises(RequestValidationError) as exc:
        check_preferred_times(times, TODAY)
    assert _message(exc) == (("body", "preferred_times"), message)


def test_preferred_times_at_the_edges_are_accepted() -> None:
    check_preferred_times(
        [(TODAY, "morning"), (TODAY, "evening"), (TODAY + timedelta(days=60), "afternoon")], TODAY
    )


@pytest.mark.parametrize("phone", [None, "07700 900123", "+44 7700 900123", "1234567", "1" * 20])
def test_phones_accepted(phone: str | None) -> None:
    check_phone(phone)


@pytest.mark.parametrize(
    "phone", ["123456", "1" * 21, "07700-900123", "+ 7700900123", "44+7700900"]
)
def test_phones_refused(phone: str) -> None:
    with pytest.raises(RequestValidationError) as exc:
        check_phone(phone)
    assert _message(exc) == (("body", "phone"), PHONE_FORMAT)


def test_booking_window() -> None:
    now = datetime(2027, 3, 1, 9, 0, tzinfo=UTC)
    check_booking(now + timedelta(minutes=1), now)
    check_booking(now + timedelta(days=90), now)
    for when, message in [
        (now, BOOKING_PAST),
        (now - timedelta(days=1), BOOKING_PAST),
        (now + timedelta(days=90, seconds=1), BOOKING_TOO_FAR),
    ]:
        with pytest.raises(RequestValidationError) as exc:
            check_booking(when, now)
        assert _message(exc) == (("body", "starts_at"), message)
