"""Reading the fixed refusal words the database functions raise (SQLSTATE P0001)."""

from sqlalchemy.exc import DBAPIError

RAISED = "P0001"
INSUFFICIENT_PRIVILEGE = "42501"


def _message(orig: object) -> str:
    """The driver's message without the "<class ...>: " prefix SQLAlchemy's adapter adds."""
    text = str(orig)
    return text.split(": ", 1)[1] if text.startswith("<class") else text


def raised_word(exc: DBAPIError) -> str | None:
    """The word a function raised with `RAISE EXCEPTION '<word>' USING ERRCODE = 'P0001'`, or
    None for any other database error."""
    orig = exc.orig
    return _message(orig) if getattr(orig, "sqlstate", None) == RAISED else None


def is_insufficient_privilege(exc: DBAPIError) -> bool:
    return getattr(exc.orig, "sqlstate", None) == INSUFFICIENT_PRIVILEGE
