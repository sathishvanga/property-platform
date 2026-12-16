"""Viewing rules whose messages are part of the contract (spec section 7). Each refusal is a
422 in the same shape as a request-body validation error, so forms can show it on the field."""

import re
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi.exceptions import RequestValidationError

LONDON = ZoneInfo("Europe/London")
MAX_PREFERRED_TIMES = 3
PREFERRED_DAYS_AHEAD = 60
BOOKING_DAYS_AHEAD = 90
PHONE_MIN, PHONE_MAX = 7, 20
PHONE = re.compile(r"\+?[0-9][0-9 ]*")

TIMES_COUNT = "Choose between one and three preferred times"
TIMES_RANGE = "Preferred dates must be from today and within the next 60 days"
TIMES_DUPLICATE = "Each preferred time must be different"
PHONE_FORMAT = "Enter a phone number using digits, spaces and an optional + at the start"
BOOKING_PAST = "The viewing time must be in the future"
BOOKING_TOO_FAR = "The viewing must be within the next 90 days"


def london_today(now: datetime | None = None) -> date:
    """Today's date in Europe/London (preferred dates are UK calendar days)."""
    return (now or datetime.now(UTC)).astimezone(LONDON).date()


def invalid(field: str, message: str, value: object) -> RequestValidationError:
    return RequestValidationError(
        [{"type": "value_error", "loc": ("body", field), "msg": message, "input": value}]
    )


def check_preferred_times(times: list[tuple[date, str]], today: date) -> None:
    """One to three (date, part of day) pairs, each different, from today to 60 days ahead."""
    if not 1 <= len(times) <= MAX_PREFERRED_TIMES:
        raise invalid("preferred_times", TIMES_COUNT, len(times))
    last = today + timedelta(days=PREFERRED_DAYS_AHEAD)
    if any(not today <= day <= last for day, _ in times):
        raise invalid("preferred_times", TIMES_RANGE, [d.isoformat() for d, _ in times])
    if len(set(times)) != len(times):
        raise invalid("preferred_times", TIMES_DUPLICATE, len(times))


def check_phone(phone: str | None) -> None:
    """Digits and spaces with an optional leading +, 7 to 20 characters. None means no phone."""
    if phone is None:
        return
    if not PHONE_MIN <= len(phone) <= PHONE_MAX or not PHONE.fullmatch(phone):
        raise invalid("phone", PHONE_FORMAT, phone)


def check_booking(starts_at: datetime, now: datetime) -> None:
    """The booked start must be in the future and no more than 90 days ahead."""
    if starts_at <= now:
        raise invalid("starts_at", BOOKING_PAST, starts_at.isoformat())
    if starts_at > now + timedelta(days=BOOKING_DAYS_AHEAD):
        raise invalid("starts_at", BOOKING_TOO_FAR, starts_at.isoformat())
