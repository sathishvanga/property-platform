"""Spec 12, D13: the public modules decide visibility in one place."""

import re
from pathlib import Path

MARKETPLACE = Path(__file__).resolve().parents[2] / "app" / "marketplace"
BARE = re.compile(r"hidden_at\.is_\(None\)")


def test_search_filters_on_hidden_at_only_inside_public_filter() -> None:
    source = (MARKETPLACE / "search.py").read_text()
    assert "def public_filter()" in source
    assert len(BARE.findall(source)) == 1  # the one inside public_filter()
    assert source.count("public_filter()") >= 6  # its definition and the five reads


def test_reports_use_the_public_filter() -> None:
    source = (MARKETPLACE / "reports.py").read_text()
    assert BARE.findall(source) == []
    assert "public_filter()" in source
