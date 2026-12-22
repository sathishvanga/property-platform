import re
from datetime import UTC, date, datetime
from uuid import uuid4

import pytest

from app.activity.wording import KINDS, ActivityRow, text_for

BANNED = ("compliant", "valid", "legal", "statutory", "lawful", "deadline")


def _row(category: str, kind: str, **changes: object) -> ActivityRow:
    values: dict[str, object] = {
        "id": f"x:{uuid4()}",
        "occurred_at": datetime(2026, 12, 22, 10, tzinfo=UTC),
        "category": category,
        "kind": kind,
        "property_id": uuid4(),
        "tenancy_id": uuid4(),
        "ref_no": 12,
        "amount_pence": 120000,
        "on_date": date(2027, 3, 12),
        "status": "in_progress",
        "link_kind": "tenancy",
        "link_id": uuid4(),
    }
    values.update(changes)
    return ActivityRow(**values)  # type: ignore[arg-type]


@pytest.mark.parametrize(("category", "kind"), sorted(KINDS))
def test_every_kind_is_one_plain_line(category: str, kind: str) -> None:
    for status in ("tenant", "landlord", "agency", "in_progress", "resolved"):
        text = text_for(_row(category, kind, status=status))
        assert text and "\n" not in text
        assert "\u2014" not in text and "\u2013" not in text
        for word in BANNED:
            assert not re.search(rf"\b{word}\b", text, re.IGNORECASE), (kind, text)


def test_exact_sentences() -> None:
    assert text_for(_row("tenancy", "ended")) == "Tenancy ended on 12 Mar 2027"
    assert text_for(_row("rent", "deposit")) == "Deposit of £1,200.00 recorded"
    assert text_for(_row("rent", "payment", amount_pence=85000)) == "Payment of £850.00 recorded"
    assert (
        text_for(_row("move_out", "notice", status="tenant"))
        == "Notice given by the tenant, last day 12 Mar 2027"
    )
    assert text_for(_row("issues", "status")) == "Issue ISS-00012 is now in progress"
    assert text_for(_row("issues", "reported")) == "Issue ISS-00012 reported"
    assert (
        text_for(_row("inspections", "scheduled", ref_no=3))
        == "Inspection INS-00003 booked for 12 Mar 2027"
    )
    assert text_for(_row("agreements", "release")) == "Agreement sent for signing"


def test_unknown_kind_is_a_programming_error() -> None:
    with pytest.raises(KeyError):
        text_for(_row("tenancy", "nope"))
