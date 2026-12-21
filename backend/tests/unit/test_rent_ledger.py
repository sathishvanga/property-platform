from datetime import UTC, date, datetime, timedelta
from uuid import UUID, uuid4

from app.rent.ledger import ChargeState, LedgerEntry, Totals, allocate, next_due, totals

TODAY = date(2027, 3, 10)
T0 = datetime(2027, 1, 1, 9, tzinfo=UTC)


def entry(
    kind: str, pence: int, on: date, *, reversed_: bool = False, minutes: int = 0
) -> LedgerEntry:
    return LedgerEntry(uuid4(), kind, pence, on, T0 + timedelta(minutes=minutes), reversed_)


def states(entries: list[LedgerEntry]) -> list[ChargeState]:
    found = allocate(entries, TODAY)
    return [found[e.id] for e in entries if e.id in found]


def test_part_payments_clear_the_oldest_charge_first() -> None:
    jan = entry("charge", 100_00, date(2027, 1, 10))
    feb = entry("charge", 100_00, date(2027, 2, 10))
    mar = entry("charge", 100_00, date(2027, 3, 10))
    apr = entry("charge", 100_00, date(2027, 4, 10))
    paid = entry("payment", 150_00, date(2027, 3, 1), minutes=5)
    assert states([jan, feb, mar, apr, paid]) == [
        ChargeState("paid", 0),
        ChargeState("overdue", 50_00),  # part paid and due before today
        ChargeState("due", 100_00),  # due today is not overdue yet
        ChargeState("due", 100_00),
    ]
    # Balance counts everything; arrears only what was due before today.
    assert totals([jan, feb, mar, apr, paid], TODAY) == Totals(250_00, 50_00)


def test_a_part_paid_charge_not_yet_due_is_part_paid() -> None:
    mar = entry("charge", 100_00, date(2027, 3, 20))
    paid = entry("payment", 40_00, date(2027, 3, 1))
    assert states([mar, paid]) == [ChargeState("part_paid", 60_00)]
    assert totals([mar, paid], TODAY) == Totals(60_00, 0)


def test_overpayment_leaves_a_credit_and_no_arrears() -> None:
    jan = entry("charge", 100_00, date(2027, 1, 10))
    paid = entry("payment", 130_00, date(2027, 1, 9))
    assert states([jan, paid]) == [ChargeState("paid", 0)]
    assert totals([jan, paid], TODAY) == Totals(-30_00, 0)


def test_credits_and_debits_count_like_payments_and_charges() -> None:
    jan = entry("charge", 100_00, date(2027, 1, 10))
    extra = entry("debit", 20_00, date(2027, 2, 1))
    credit = entry("credit", 110_00, date(2027, 2, 5))
    assert states([jan, extra, credit]) == [ChargeState("paid", 0), ChargeState("overdue", 10_00)]
    assert totals([jan, extra, credit], TODAY) == Totals(10_00, 10_00)


def test_reversed_entries_are_ignored() -> None:
    jan = entry("charge", 100_00, date(2027, 1, 10))
    bounced = entry("payment", 100_00, date(2027, 1, 10), reversed_=True)
    wrong = entry("charge", 100_00, date(2027, 2, 10), reversed_=True)
    found = allocate([jan, bounced, wrong], TODAY)
    assert found == {jan.id: ChargeState("overdue", 100_00)}
    assert totals([jan, bounced, wrong], TODAY) == Totals(100_00, 100_00)


def test_opening_balances_come_before_the_first_charge() -> None:
    owed = entry("opening_owed", 50_00, date(2027, 1, 9))
    jan = entry("charge", 100_00, date(2027, 1, 10))
    paid = entry("payment", 60_00, date(2027, 1, 20))
    assert states([jan, owed, paid]) == [ChargeState("overdue", 90_00), ChargeState("paid", 0)]
    ahead = entry("opening_credit", 100_00, date(2027, 1, 9))
    assert states([jan, ahead]) == [ChargeState("paid", 0)]
    assert totals([jan, ahead], TODAY) == Totals(0, 0)


def test_same_day_charges_are_cleared_in_the_order_they_were_recorded() -> None:
    first = entry("charge", 100_00, date(2027, 1, 10), minutes=1)
    second = entry("debit", 100_00, date(2027, 1, 10), minutes=2)
    paid = entry("payment", 100_00, date(2027, 1, 10), minutes=3)
    found = allocate([second, paid, first], TODAY)
    assert (found[first.id].status, found[second.id].status) == ("paid", "overdue")
    assert isinstance(next(iter(found)), UUID)


def test_next_due_passes_over_covered_charges_and_gives_what_is_left() -> None:
    mar = entry("charge", 100_00, date(2027, 3, 20))
    apr = entry("charge", 100_00, date(2027, 4, 20))
    gone = entry("charge", 100_00, date(2027, 3, 15), reversed_=True)
    paid = entry("payment", 130_00, date(2027, 3, 1))
    assert next_due([mar, apr, gone, paid], TODAY) == (date(2027, 4, 20), 70_00)
    assert next_due([mar, apr, entry("credit", 200_00, date(2027, 3, 1))], TODAY) is None
