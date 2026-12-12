import pytest

from app.access.slugs import SLUG_PATTERN, slug_base, with_suffix


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Example Lettings", "example-lettings"),
        ("  Smith & Sons (London) Ltd.  ", "smith-sons-london-ltd"),
        ("ÀBC Homes", "bc-homes"),
        ("AB", "ab-agency"),
        ("!!", "agency"),
        ("x" * 60, "x" * 40),
    ],
)
def test_slug_base(name: str, expected: str) -> None:
    assert slug_base(name) == expected
    assert SLUG_PATTERN.fullmatch(slug_base(name))


def test_suffix_keeps_within_forty_characters() -> None:
    base = "a" * 40
    assert with_suffix(base, 1) == base
    assert with_suffix(base, 2) == "a" * 38 + "-2"
    assert with_suffix(base, 12) == "a" * 37 + "-12"
    assert len(with_suffix("ab-" + "c" * 37, 3)) <= 40
