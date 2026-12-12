"""How people are shown in API responses. Erased people never show a name or email."""

ERASED_PERSON = "Erased person"


def display_name(full_name: str | None, *, erased: bool) -> str:
    return ERASED_PERSON if erased else (full_name or "")


def display_email(email: str | None, *, erased: bool) -> str | None:
    return None if erased else email
