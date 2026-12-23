from datetime import UTC, datetime, timedelta

import pytest

from app.access.invites import invite_expires_at, invite_state, too_soon_message
from app.core.account_email import TEMPLATES, days_text
from app.core.config import Settings

NOW = datetime(2027, 3, 10, 12, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("status", "sent_days_ago", "expected"),
    [
        ("pending", None, "not_invited"),
        ("pending", 0, "invited"),
        ("pending", 6.99, "invited"),
        ("pending", 7, "invite_expired"),
        ("pending", 30, "invite_expired"),
        ("active", 30, "active"),
        ("active", None, "active"),
        ("removed", 1, "removed"),
    ],
)
def test_states(status: str, sent_days_ago: float | None, expected: str) -> None:
    sent = None if sent_days_ago is None else NOW - timedelta(days=sent_days_ago)
    assert invite_state(status, sent, now=NOW, valid_days=7) == expected


def test_expiry_is_only_for_pending_invites() -> None:
    sent = NOW - timedelta(days=2)
    assert invite_expires_at("pending", sent, 7) == sent + timedelta(days=7)
    assert invite_expires_at("pending", None, 7) is None
    assert invite_expires_at("active", sent, 7) is None


def test_the_fixed_texts_agree_with_the_default_settings() -> None:
    """The refusal says "10 minutes", the default. The invite email takes its number of days
    from the setting when it is sent (security review L9): no number is written in it."""
    fields = Settings.model_fields
    assert "{days}" in TEMPLATES["access.invite"].body
    assert not any(ch.isdigit() for ch in TEMPLATES["access.invite"].body)
    assert (days_text(1), days_text(7), days_text(30)) == ("1 day", "7 days", "30 days")
    assert too_soon_message(fields["invite_resend_gap_minutes"].default) == (
        "An invite was sent to this person in the last 10 minutes."
    )
