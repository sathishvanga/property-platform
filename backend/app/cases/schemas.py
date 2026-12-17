from uuid import UUID

from pydantic import BaseModel

from app.cases.people import RoleLabel


class CasePersonOut(BaseModel):
    """Who wrote or reported something (spec 6.3)."""

    name: str
    role_label: RoleLabel
    is_me: bool


class HandlerOut(BaseModel):
    """A managing-side member who can be chosen as a handler."""

    user_id: UUID
    name: str
