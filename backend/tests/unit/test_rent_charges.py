from datetime import date

from app.rent.charges import charge_limit


def test_charges_go_35_days_ahead_and_stop_at_the_end_of_an_ended_tenancy() -> None:
    today = date(2027, 1, 10)
    assert charge_limit(today, "active", None) == date(2027, 2, 14)
    assert charge_limit(today, "ended", date(2027, 1, 31)) == date(2027, 1, 31)
    assert charge_limit(today, "ended", date(2027, 6, 1)) == date(2027, 2, 14)
