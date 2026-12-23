"""Postcode districts are listed in the order people read them."""

from app.marketplace.search import district_order


def test_numbers_inside_a_district_sort_as_numbers() -> None:
    districts = ["M14", "M4", "M21", "M1", "EC2", "EC1A", "EC1", "E17", "E2", "E10", "RG30", "RG4"]
    assert sorted(districts, key=district_order) == [
        "E2",
        "E10",
        "E17",
        "EC1",
        "EC1A",
        "EC2",
        "M1",
        "M4",
        "M14",
        "M21",
        "RG4",
        "RG30",
    ]


def test_case_and_odd_values_never_fail() -> None:
    assert district_order("m4") == district_order("M4")
    assert sorted(["", "??", "7", "B1"], key=district_order) == ["", "7", "??", "B1"]
