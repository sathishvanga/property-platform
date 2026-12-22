import re
from datetime import UTC, date, datetime
from uuid import uuid4

import pytest

from app.activity.wording import KINDS, ActivityRow, text_for
from app.issues.models import ISSUE_STATUSES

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
    assert text_for(_row("rent", "deposit")) == "Deposit recorded"
    assert (
        text_for(_row("rent", "deposit_carried"))
        == "Deposit carried over from the previous tenancy"
    )
    assert text_for(_row("rent", "payment", amount_pence=85000)) == "Payment of £850.00 recorded"
    assert (
        text_for(_row("move_out", "notice", status="tenant"))
        == "Notice given by the tenant, last day 12 Mar 2027"
    )
    assert text_for(_row("issues", "reported")) == "Issue ISS-00012 reported"
    assert (
        text_for(_row("inspections", "scheduled", ref_no=3))
        == "Inspection INS-00003 booked for 12 Mar 2027"
    )
    assert text_for(_row("agreements", "release")) == "Agreement sent for signing"
    for kind in ("upload_signed", "upload_other_signature"):
        assert text_for(_row("agreements", kind)) == "Signed agreement uploaded"


def test_unknown_kind_is_a_programming_error() -> None:
    with pytest.raises(KeyError):
        text_for(_row("tenancy", "nope"))


def test_activation_before_the_start_date_says_starting() -> None:
    # 23:30 UTC on 31 Dec 2026 is still 31 Dec in London (winter time).
    at = datetime(2026, 12, 31, 23, 30, tzinfo=UTC)
    early = _row("tenancy", "activated", occurred_at=at, on_date=date(2027, 1, 1))
    assert text_for(early) == "Tenancy activated, starting 01 Jan 2027"
    same_day = _row("tenancy", "activated", occurred_at=at, on_date=date(2026, 12, 31))
    assert text_for(same_day) == "Tenancy started on 31 Dec 2026"
    late = _row("tenancy", "activated", occurred_at=at, on_date=date(2026, 12, 1))
    assert text_for(late) == "Tenancy started on 01 Dec 2026"
    # 23:30 UTC on 30 Jun is 1 Jul in London (summer time): the start is not in the future.
    summer = datetime(2027, 6, 30, 23, 30, tzinfo=UTC)
    on_the_day = _row("tenancy", "activated", occurred_at=summer, on_date=date(2027, 7, 1))
    assert text_for(on_the_day) == "Tenancy started on 01 Jul 2027"


ISSUE_SENTENCES = {
    "submitted": "Issue ISS-00012 submitted",
    "under_review": "Issue ISS-00012 is under review",
    "action_being_arranged": "Action is being arranged for issue ISS-00012",
    "in_progress": "Work on issue ISS-00012 is in progress",
    "awaiting_completion": "Issue ISS-00012 is awaiting completion",
    "resolved": "Issue ISS-00012 resolved",
    "reopened": "Issue ISS-00012 reopened",
}


def test_every_issue_status_is_one_full_sentence() -> None:
    assert set(ISSUE_SENTENCES) == set(ISSUE_STATUSES)
    for status, sentence in ISSUE_SENTENCES.items():
        assert text_for(_row("issues", "status", status=status)) == sentence
    assert text_for(_row("issues", "status", status="nope")) == "Issue ISS-00012 updated"
