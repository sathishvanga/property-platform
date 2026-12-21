"""Which rent reminder a charge gets today (spec 6b, section 5), as pure rules.

Before the due date, after it, and a final one: by default 3 days before, 3 days after and
14 days after. After a missed run only the latest applicable reminder goes, never an earlier
one after a later one, and nothing for a charge more than 30 days old. Charges due before
tracking was set up, or before reminders were turned on, never get one. A reminder goes only
while the charge is not fully covered, worked out oldest first as the ledger does."""

from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import date
from typing import Literal
from uuid import UUID

from app.rent.ledger import LedgerEntry, allocate
from app.rent.models import (
    DEFAULT_AFTER_DAYS,
    DEFAULT_BEFORE_DAYS,
    DEFAULT_FINAL_DAYS,
    MAX_REMINDER_AGE_DAYS,
    REMINDER_KINDS,
)

Stage = Literal["before", "after", "final"]


@dataclass(frozen=True)
class Timings:
    before_days: int
    after_days: int
    final_days: int


DEFAULT_TIMINGS = Timings(DEFAULT_BEFORE_DAYS, DEFAULT_AFTER_DAYS, DEFAULT_FINAL_DAYS)


def stage_for(due_on: date, today: date, timings: Timings) -> Stage | None:
    """The latest reminder that applies today to a charge due on `due_on`, if any."""
    age = (today - due_on).days
    if age > MAX_REMINDER_AGE_DAYS:
        return None
    if age >= timings.final_days:
        return "final"
    if age >= timings.after_days:
        return "after"
    if -timings.before_days <= age < 0:
        return "before"
    return None


def reminder_to_send(
    due_on: date, today: date, timings: Timings, *, sent: Collection[str]
) -> Stage | None:
    """The stage to send now: None when nothing applies, or when that stage or a later one was
    already sent (each at most once, never an earlier one after a later one)."""
    stage = stage_for(due_on, today, timings)
    if stage is None:
        return None
    rank = REMINDER_KINDS.index(stage)
    if any(REMINDER_KINDS.index(s) >= rank for s in sent if s in REMINDER_KINDS):
        return None
    return stage


def eligible(due_on: date, *, tracked_from: date, reminders_from: date) -> bool:
    """Charges due before tracking was set up, or before reminders were turned on, get none."""
    return due_on >= tracked_from and due_on >= reminders_from


def still_owed(entries: Iterable[LedgerEntry], entry_id: UUID, today: date) -> bool:
    """Whether the charge is live and not fully covered by payments and credits."""
    state = allocate(entries, today).get(entry_id)
    return state is not None and state.outstanding_pence > 0
