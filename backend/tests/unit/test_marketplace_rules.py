import pytest

from app.marketplace.rules import (
    deposit_cap_message,
    england_deposit_cap,
    format_pounds,
    postcode_district,
    postcode_sector,
    rent_pcm_pence,
)


@pytest.mark.parametrize(
    ("postcode", "district", "sector"),
    [("LS6 2AB", "LS6", "LS6 2"), ("E14 5AB", "E14", "E14 5"), ("SW1A 1AA", "SW1A", "SW1A 1")],
)
def test_district_and_sector(postcode: str, district: str, sector: str) -> None:
    assert postcode_district(postcode) == district
    assert postcode_sector(postcode) == sector


@pytest.mark.parametrize(
    ("rent", "frequency", "pcm"),
    [
        (145000, "monthly", 145000),
        (30000, "weekly", 130000),  # 300 x 52 / 12 = 1300 exactly
        (100, "weekly", 433),  # 433.33 -> 433
        (23, "weekly", 100),  # 99.67 -> 100
        (34999, "weekly", 151662),  # 151662.33 -> 151662
    ],
)
def test_rent_per_month(rent: int, frequency: str, pcm: int) -> None:
    assert rent_pcm_pence(rent, frequency) == pcm


def test_england_cap_is_five_weeks_under_fifty_thousand_a_year() -> None:
    cap = england_deposit_cap(145000, "monthly")  # £17,400 a year
    assert cap.weeks == 5
    assert cap.cap_pence == 145000 * 12 * 5 // 52  # £1,673.07
    assert cap.allows(167307, 145000, "monthly")
    assert not cap.allows(167308, 145000, "monthly")
    assert deposit_cap_message(cap) == (
        "The deposit cannot be more than 5 weeks' rent (£1,673.07) for a property in England."
    )


def test_england_cap_is_six_weeks_from_fifty_thousand_a_year() -> None:
    under = england_deposit_cap(416666, "monthly")  # £49,999.92 a year
    at = england_deposit_cap(416667, "monthly")  # £50,000.04 a year
    assert (under.weeks, at.weeks) == (5, 6)
    weekly = england_deposit_cap(100000, "weekly")  # £52,000 a year
    assert (weekly.weeks, weekly.cap_pence) == (6, 600000)
    assert weekly.allows(600000, 100000, "weekly") and not weekly.allows(600001, 100000, "weekly")
    assert deposit_cap_message(weekly) == (
        "The deposit cannot be more than 6 weeks' rent (£6,000) for a property in England."
    )


def test_format_pounds() -> None:
    assert format_pounds(150000) == "£1,500"
    assert format_pounds(167307) == "£1,673.07"
    assert format_pounds(5) == "£0.05"
