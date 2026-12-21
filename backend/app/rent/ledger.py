"""Balance, arrears and the state of each charge (spec 6a, 4.1), worked out from the entries
and never stored. Reversed entries are ignored. Payments and credits clear the oldest charge
first: by due date, then by when the charge was recorded."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal
from uuid import UUID

from app.rent.models import CREDIT_KINDS, DEBIT_KINDS

ChargeStatus = Literal["paid", "part_paid", "due", "overdue"]


@dataclass(frozen=True)
class LedgerEntry:
    id: UUID
    kind: str
    amount_pence: int
    effective_on: date
    created_at: datetime
    reversed: bool


@dataclass(frozen=True)
class Totals:
    # Positive: owed. Negative: paid ahead.
    balance_pence: int
    # Owed for what was due before today, never below zero.
    arrears_pence: int


@dataclass(frozen=True)
class ChargeState:
    status: ChargeStatus
    outstanding_pence: int


def _live(entries: Iterable[LedgerEntry]) -> list[LedgerEntry]:
    return [e for e in entries if not e.reversed]


def totals(entries: Iterable[LedgerEntry], today: date) -> Totals:
    live = _live(entries)
    credits = sum(e.amount_pence for e in live if e.kind in CREDIT_KINDS)
    debits = sum(e.amount_pence for e in live if e.kind in DEBIT_KINDS)
    due = sum(e.amount_pence for e in live if e.kind in DEBIT_KINDS and e.effective_on < today)
    return Totals(balance_pence=debits - credits, arrears_pence=max(0, due - credits))


def allocate(entries: Iterable[LedgerEntry], today: date) -> dict[UUID, ChargeState]:
    """The state of every live charge, opening amount owed and debit. Overdue: due before
    today and not fully covered (part payments included); Part paid: partly covered and not
    yet due; Due: nothing covered and not yet due."""
    live = _live(entries)
    pool = sum(e.amount_pence for e in live if e.kind in CREDIT_KINDS)
    owed = sorted(
        (e for e in live if e.kind in DEBIT_KINDS),
        key=lambda e: (e.effective_on, e.created_at, e.id),
    )
    states: dict[UUID, ChargeState] = {}
    for e in owed:
        covered = min(pool, e.amount_pence)
        pool -= covered
        outstanding = e.amount_pence - covered
        status: ChargeStatus
        if outstanding == 0:
            status = "paid"
        elif e.effective_on < today:
            status = "overdue"
        elif covered > 0:
            status = "part_paid"
        else:
            status = "due"
        states[e.id] = ChargeState(status, outstanding)
    return states


def next_due(entries: Iterable[LedgerEntry], today: date) -> tuple[date, int] | None:
    """The earliest charge due today or later with money still owed, and that unpaid amount.
    Charges already covered by payments and credits are passed over."""
    live = _live(entries)
    states = allocate(live, today)
    owed = [
        (e.effective_on, states[e.id].outstanding_pence)
        for e in live
        if e.kind == "charge" and e.effective_on >= today and states[e.id].outstanding_pence > 0
    ]
    return min(owed, default=None)
