"""What a workspace may read about a person (spec 12, D47).

Until a person accepts an invite to a workspace, that workspace reads only the name and email
it typed itself: never the account's name, which the person chose and which would also tell
the workspace that the email has an account. The rule lives in two database functions
(migration 0024), which answer for the caller's workspace only (row-level security); these
helpers put them into a query. Use them wherever a workspace reads the name or email of a
landlord, tenant or team member who may not have accepted yet."""

from typing import Any

from sqlalchemy import ColumnElement, cast, func, true
from sqlalchemy.dialects.postgresql import UUID


def scoped_agency() -> ColumnElement[Any]:
    """The caller's workspace, for a query with no agency column of its own."""
    return cast(func.nullif(func.current_setting("app.agency_id", true()), ""), UUID)


def shown_name(agency_id: Any, user_id: Any) -> ColumnElement[str]:
    """The account's name once the person has accepted here, otherwise the typed name.
    Null for a null user."""
    return func.workspace_person_name(agency_id, user_id)


def shown_email(agency_id: Any, user_id: Any) -> ColumnElement[str]:
    """The account's email once the person has accepted here, otherwise the typed email.
    Null for a null user."""
    return func.workspace_person_email(agency_id, user_id)
