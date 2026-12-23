import re

import pytest

from app.workspaces.names import CHARACTERS, PLATFORM, WEB_ADDRESS, check_name, fold


@pytest.mark.parametrize(
    "value",
    [
        "Hartley Lettings Ltd",
        "A & B (Leeds)",
        "O'Neill + Co.",
        "24/7 Lets",
        "A. Smith & Co.",
        "Lettings 24/7",
        "St. Ives Lettings, Cornwall",
        "No.1 Lettings",
        "U.K. Homes",
        "Private landlord",
        "Platform One Property",
    ],
)
def test_ordinary_names_pass(value: str) -> None:
    assert check_name(value, minimum=2, maximum=120) == value


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ("A", "Enter between 2 and 120 characters"),
        ("x" * 121, "Enter between 2 and 120 characters"),
        ("Hartley <b>", CHARACTERS),
        ("Hartley\nLettings", CHARACTERS),
        ("Hartley\u00a0Lettings", CHARACTERS),  # a no-break space
        ("Hartley\u200bLettings", CHARACTERS),  # a zero width space
        ("& Sons", "Start the name with a letter or a number"),
        ("Property Platform Support", PLATFORM),
        ("property  platform lets", PLATFORM),
    ],
)
def test_refused_names(value: str, message: str) -> None:
    with pytest.raises(ValueError, match=re.escape(message)):
        check_name(value, minimum=2, maximum=120)


@pytest.mark.parametrize(
    "value",
    [
        "\u00c9lan Homes",  # an accented letter
        "H\u0430rtley Lettings",  # a Cyrillic "a" that reads as the Latin one
        "\u041d\u0430rtley Lettings",
        "\uff28artley Lettings",  # a full width "H"
        "Hartley Lettings \u2460",  # a circled digit: a number to `str.isalnum`
        "\u0661\u0662 Lets",  # digits of another script
    ],
)
def test_letters_and_digits_of_other_alphabets_are_refused(value: str) -> None:
    """Security review M4: a name could read the same as another agency's and still differ,
    because any letter of any alphabet was accepted."""
    with pytest.raises(ValueError, match=re.escape(CHARACTERS)):
        check_name(value, minimum=2, maximum=120)


@pytest.mark.parametrize(
    "value",
    [
        "PropertyPlatform Lettings",
        "Property-Platform",
        "Property.Platform Support",
        "PROPERTY/PLATFORM",
        "The Property & Platform",
        "P r o p e r t y Platform",
        "Property (Platform) Billing",
    ],
)
def test_the_platform_name_is_refused_however_it_is_joined(value: str) -> None:
    """Security review M4: only the form with one space was caught."""
    with pytest.raises(ValueError, match=re.escape(PLATFORM)):
        check_name(value, minimum=2, maximum=120)


@pytest.mark.parametrize(
    "value",
    [
        "https://hartley.example",
        "www.lets.example/now",
        "Pay at www.hartley-lets",
        "lets.co.uk",
        "Hartley Lettings.com",
        "Hartley (hartley.co.uk)",
        "Hartley.UK",
        "Pay here hartley.io/pay",
        "hartley-lets.online.",
        "Hartley Lettings.Net Ltd",
        "hartley.org, Leeds",
        "Lets.app",
        "Smith.Co",
        "hartley.info",
        "hartley.biz",
        "hartley.site",
        "hartley.xyz",
    ],
)
def test_a_name_that_looks_like_a_web_address_is_refused(value: str) -> None:
    with pytest.raises(ValueError, match=re.escape(WEB_ADDRESS)):
        check_name(value, minimum=2, maximum=120)


def test_fold_keeps_only_letters_and_digits() -> None:
    assert fold("  Hartley-Lettings (Leeds) Ltd. ") == "hartleylettingsleedsltd"
    assert fold("A & B") == fold("a&b") == "ab"
