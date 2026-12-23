"""Spec 12, sections 1.3 and 15 (Wording): the first wording test reads the modules the
sub-project added. This one reads the older modules that gained sentences from it (the
suspended workspace, accepting an invite, erasure, the operator commands), and holds the
second half of the rule: nothing an agency reads says the platform approved it. An operator
approves; what the workspace reads afterwards is "can advertise"."""

import ast
import re
from pathlib import Path

from app.core.account_email import TEMPLATES
from tests.unit.test_onboarding_wording import BANNED

APP = Path(__file__).resolve().parents[2] / "app"
APPROVED = re.compile(r"\bapproved?\b", re.IGNORECASE)

# Older modules that hold sentences of this sub-project (spec 12, section 8.4).
GAINED_SENTENCES = [
    APP / "access" / "router.py",
    APP / "access" / "service.py",
    APP / "access" / "shown.py",
    APP / "auth" / "deps.py",
    APP / "auth" / "router.py",
    APP / "people" / "erasure.py",
    APP / "people" / "router.py",
    APP / "marketplace" / "operators.py",
]
# What an agency, a landlord or a tenant can be sent. The operator's modules (app/platform)
# are left out on purpose: "approve" is the operator's own word.
AGENCY_FACING = [
    *sorted((APP / "workspaces").glob("*.py")),
    APP / "access" / "invites.py",
    APP / "access" / "members.py",
    APP / "access" / "router.py",
    APP / "access" / "service.py",
    APP / "auth" / "deps.py",
    APP / "auth" / "router.py",
    APP / "people" / "erasure.py",
    APP / "people" / "listing.py",
]


def _shown(path: Path) -> list[str]:
    """The string literals of a module without its docstrings: a docstring is for the next
    builder, not for a person using the app."""
    tree = ast.parse(path.read_text())
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            first = node.body[0] if node.body else None
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                docstrings.add(id(first.value))
    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in docstrings
    ]


def _sentences(path: Path) -> list[str]:
    # A state value in code ("approved") is one word; wording has a space in it.
    return [text for text in _shown(path) if " " in text.strip()]


def test_the_older_modules_that_gained_sentences_use_plain_words() -> None:
    for path in GAINED_SENTENCES:
        assert path.exists(), path
        for literal in _shown(path):
            assert not BANNED.search(literal), f"{path.name}: {literal!r}"


def test_the_sentences_this_test_is_for_are_in_the_files_it_reads() -> None:
    # If a sentence moves to another module, this fails and the lists above are put right.
    expected = {
        "auth/deps.py": "This workspace is suspended. You can read your records",
        "access/invites.py": "invited or added the most people allowed in one day",
        "people/erasure.py": "has not accepted an invite to this workspace",
        "marketplace/operators.py": "must sign in once",
    }
    for name, start in expected.items():
        joined = " ".join(" ".join(text.split()) for text in _shown(APP / name))
        assert start in joined, name


def test_nothing_an_agency_reads_says_the_platform_approved_it() -> None:
    assert len(AGENCY_FACING) >= 14
    for path in AGENCY_FACING:
        assert path.exists(), path
        for sentence in _sentences(path):
            assert not APPROVED.search(sentence), f"{path.name}: {sentence!r}"


def test_no_account_email_says_approved() -> None:
    # The type "advertising.approved" is a key in the code. The person reads the subject and
    # the body, and those say what they can now do.
    for type_, template in TEMPLATES.items():
        assert not APPROVED.search(f"{template.subject} {template.body}"), type_
    assert TEMPLATES["advertising.approved"].subject == "You can now advertise on Property Platform"


def test_the_check_catches_what_it_is_for(tmp_path: Path) -> None:
    module = tmp_path / "sample.py"
    module.write_text(
        '"""An approved agency is described here for the next builder."""\n'
        'STATE = "approved"\n'
        'MESSAGE = "Your agency is approved to advertise."\n'
        'PLAIN = "Your listings can now be published."\n'
    )
    assert _shown(module) == [
        "approved",
        "Your agency is approved to advertise.",
        "Your listings can now be published.",
    ]
    assert [s for s in _sentences(module) if APPROVED.search(s)] == [
        "Your agency is approved to advertise."
    ]
