"""Spec 9, section 10: no message, title or label judges a notice, a deposit or a deduction."""

import re
from pathlib import Path

from app.notifications.centre import TITLES

BANNED = re.compile(
    r"\b(compliant|compliance|valid|invalid|legal|lawful|statutory|deadline)\b", re.IGNORECASE
)
PACKAGE = Path(__file__).resolve().parents[2] / "app" / "move_out"


def test_no_banned_word_in_move_out_strings() -> None:
    paths = sorted(PACKAGE.glob("*.py"))
    assert len(paths) > 5
    for path in paths:
        for literal in re.findall(r"\"([^\"\n]*)\"", path.read_text()):
            assert not BANNED.search(literal), f"{path.name}: {literal}"


def test_no_banned_word_in_tenancy_titles() -> None:
    titles = {key: title for key, title in TITLES.items() if key.startswith("tenancy.")}
    assert len(titles) == 7
    for key, title in titles.items():
        assert not BANNED.search(title), key


def test_the_check_catches_a_banned_word() -> None:
    assert BANNED.search("The notice is valid")
    assert not BANNED.search("Not recorded")
