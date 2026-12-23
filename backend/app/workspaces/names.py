"""Rules for the names a workspace shows (spec 12, D3 and D55).

A name is what tenants and landlords read on a listing and in an invite, so it must not be
able to pass for the platform, for another agency with the same letters from another
alphabet, or for a link."""

import re

PLATFORM_NAME = "Property Platform"
ALLOWED_PUNCTUATION = frozenset(" &'.,()/+-")
LENGTH = "Enter between {minimum} and {maximum} characters"
CHARACTERS = "Use the letters A to Z, numbers, spaces and & ' . , ( ) / + - only"
FIRST = "Start the name with a letter or a number"
PLATFORM = "A name cannot include the platform's name"
WEB_ADDRESS = "A name cannot be a web address."

# The endings a word must not have: "hartley.co.uk", "lets.com". A full stop after a word
# ("Smith & Co.") is not an ending, and neither is "24/7".
_WEB_ENDING = re.compile(r"[a-z0-9]\.(com|co\.uk|uk|net|org|io|co|info|biz|app|online|site|xyz)$")
_NOT_IN_AN_ADDRESS = re.compile(r"[^a-z0-9.-]+")
_NOT_A_LETTER_OR_DIGIT = re.compile(r"[^a-z0-9]")


def fold(value: str) -> str:
    """The name in lower case with everything but the letters a to z and the digits taken
    out: two names with the same fold read the same ("Hartley-Lettings", "hartley lettings").
    The operator's duplicate hint compares the same form in SQL (`operator_workspace`)."""
    return _NOT_A_LETTER_OR_DIGIT.sub("", value.lower())


def looks_like_web_address(name: str) -> bool:
    lowered = name.lower()
    if "www." in lowered or "http" in lowered or "://" in lowered:
        return True
    return any(_WEB_ENDING.search(word.strip(".-")) for word in _NOT_IN_AN_ADDRESS.split(lowered))


def _allowed(ch: str) -> bool:
    # ASCII only: `str.isalnum` alone also accepts letters of every other alphabet, which
    # is how a name could look the same as another one and still be different.
    return (ch.isascii() and ch.isalnum()) or ch in ALLOWED_PUNCTUATION


def check_name(value: str, *, minimum: int, maximum: int) -> str:
    """The trimmed name, or ValueError with the message to show under the field."""
    name = value.strip()
    if not minimum <= len(name) <= maximum:
        raise ValueError(LENGTH.format(minimum=minimum, maximum=maximum))
    if looks_like_web_address(name):
        raise ValueError(WEB_ADDRESS)
    if not all(_allowed(ch) for ch in name):
        raise ValueError(CHARACTERS)
    if not name[0].isalnum():
        raise ValueError(FIRST)
    if fold(PLATFORM_NAME) in fold(name):
        raise ValueError(PLATFORM)
    return name
