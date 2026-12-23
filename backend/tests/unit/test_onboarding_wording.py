"""Spec 12, sections 1.3 and 10: the platform never says it checked an agency. No message,
email or label written for this sub-project uses a word that judges, and none has a dash
used as punctuation."""

import ast
import re
from pathlib import Path

from app.core.account_email import TEMPLATES

APP = Path(__file__).resolve().parents[2] / "app"
BANNED = re.compile(
    r"\b(compliant|compliance|verified|verification|vetted|validated|certified|accredited|"
    r"regulated|trusted|guarantee|guaranteed|legitimate|lawful|legal)\b|\u2014|\u2013",
    re.IGNORECASE,
)
# Identifiers that happen to contain a banned word and are not shown to anyone.
NOT_WORDING = {"email_verified"}
FILES = [
    *sorted((APP / "platform").glob("*.py")),
    *sorted((APP / "workspaces").glob("*.py")),
    APP / "access" / "invites.py",
    APP / "access" / "members.py",
    APP / "people" / "listing.py",
    APP / "core" / "account_email.py",
]


def _strings(path: Path) -> list[str]:
    tree = ast.parse(path.read_text())
    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    ]


def test_no_banned_word_in_the_new_modules() -> None:
    assert len(FILES) >= 14
    for path in FILES:
        assert path.exists(), path
        for literal in _strings(path):
            if literal in NOT_WORDING:
                continue
            assert not BANNED.search(literal), f"{path.name}: {literal!r}"


def test_account_emails_name_nobody_and_use_plain_words() -> None:
    assert len(TEMPLATES) == 10
    for type_, template in TEMPLATES.items():
        text = f"{template.subject} {template.body}"
        assert not BANNED.search(text), type_
        # Fixed text only: the app's address and, in the invite, the number of days an
        # invite lasts, which comes from a setting and never from a person (spec 12, D58).
        allowed = {"app", "days"} if type_ == "access.invite" else {"app"}
        assert set(re.findall(r"\{(\w+)\}", text)) <= allowed, type_
        assert len(template.subject) <= 78, type_


def test_the_check_catches_a_banned_word() -> None:
    assert BANNED.search("A verified agent")
    assert BANNED.search("Checked \u2014 approved")
    assert not BANNED.search("As stated by the agent. Property Platform has not checked them.")
    assert not BANNED.search("Not recorded")
