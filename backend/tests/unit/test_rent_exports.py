import pytest

from app.rent.exports import cell, pounds, to_csv


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("=SUM(A1:A9)", "'=SUM(A1:A9)"),
        ("+44 20 7946 0000", "'+44 20 7946 0000"),
        ("-1", "'-1"),
        ("@cmd", "'@cmd"),
        ("\tlead", "'\tlead"),
        ("\rlead", "'\rlead"),
        ("Bank transfer", "Bank transfer"),
        ("", ""),
        ("a=b", "a=b"),
    ],
)
def test_text_that_a_spreadsheet_would_run_is_escaped(value: str, expected: str) -> None:
    assert cell(value) == expected


@pytest.mark.parametrize(
    ("pence", "expected"),
    [(0, "0.00"), (5, "0.05"), (123450, "1234.50"), (-10000, "-100.00"), (-5, "-0.05")],
)
def test_pounds_have_two_decimals_and_no_symbol(pence: int, expected: str) -> None:
    assert pounds(pence) == expected


def test_a_file_has_a_byte_order_mark_crlf_and_quotes_where_needed() -> None:
    data = to_csv(["Date", "Details"], [["2027-03-31", 'Says "hi", twice']])
    assert data.startswith("\ufeff".encode())
    assert data.decode("utf-8") == '\ufeffDate,Details\r\n2027-03-31,"Says ""hi"", twice"\r\n'
