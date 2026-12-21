"""Due dates (spec 6a, 4.1). Weekly: every 7 days from the first due date. Monthly: the same
day of the month, or the last day of a shorter month, always counted from the first due date,
so a 31st stays the anchor (31 January, 28 February, 31 March). Dates are calendar days: clock
changes never move them."""

import calendar
from datetime import date, timedelta


def nth_due(first: date, frequency: str, n: int) -> date:
    """The due date `n` periods after `first` (n = 0 is `first`)."""
    if frequency == "weekly":
        return first + timedelta(days=7 * n)
    index = first.month - 1 + n
    year, month = first.year + index // 12, index % 12 + 1
    return date(year, month, min(first.day, calendar.monthrange(year, month)[1]))


def _start_index(first: date, frequency: str, after: date) -> int:
    """A period index whose due date is on or before `after` (never past the first one after
    it), so the scan below starts close instead of at the first due date."""
    if after < first:
        return 0
    if frequency == "weekly":
        return (after - first).days // 7
    return max(0, (after.year - first.year) * 12 + after.month - first.month - 1)


def due_dates(first: date, frequency: str, *, after: date | None, through: date) -> list[date]:
    """Due dates d with `after` < d <= `through`, oldest first (all from `first` when `after`
    is None)."""
    n = 0 if after is None else _start_index(first, frequency, after)
    found: list[date] = []
    while (day := nth_due(first, frequency, n)) <= through:
        if after is None or day > after:
            found.append(day)
        n += 1
    return found
