"""Rules for the names a workspace shows (spec 12, D3)."""

import re

PLATFORM_NAME = "Property Platform"
ALLOWED_PUNCTUATION = frozenset(" &'.,()/+-")
LENGTH = "Enter between {minimum} and {maximum} characters"
CHARACTERS = "Use letters, numbers, spaces and & ' . , ( ) / + - only"
FIRST = "Start the name with a letter or a number"
PLATFORM = "A name cannot include the platform's name"


def check_name(value: str, *, minimum: int, maximum: int) -> str:
    """The trimmed name, or ValueError with the message to show under the field."""
    name = value.strip()
    if not minimum <= len(name) <= maximum:
        raise ValueError(LENGTH.format(minimum=minimum, maximum=maximum))
    if any(not (ch.isalnum() or ch in ALLOWED_PUNCTUATION) for ch in name):
        raise ValueError(CHARACTERS)
    if not name[0].isalnum():
        raise ValueError(FIRST)
    if PLATFORM_NAME.lower() in re.sub(r"\s+", " ", name.lower()):
        raise ValueError(PLATFORM)
    return name
