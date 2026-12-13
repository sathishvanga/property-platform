from typing import Annotated, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, StringConstraints, model_validator

from app.access.schemas import AgencyKind

WorkspaceName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)
]
PublicLabel = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]


class WorkspaceIn(BaseModel):
    """Both fields are required: the defaults ("My properties", "Private landlord") are
    filled in by the app's form, never by the server."""

    name: WorkspaceName
    public_label: PublicLabel


class WorkspaceUpdate(BaseModel):
    """Only the fields sent are changed; at least one, and neither may be null."""

    model_config = ConfigDict(extra="forbid")
    name: WorkspaceName | None = None
    public_label: PublicLabel | None = None

    @model_validator(mode="after")
    def _at_least_one(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("Send a name or a public label")
        nulled = [f for f in self.model_fields_set if getattr(self, f) is None]
        if nulled:
            raise ValueError(f"These fields cannot be empty: {', '.join(sorted(nulled))}")
        return self


class WorkspaceOut(BaseModel):
    id: UUID
    name: str
    kind: AgencyKind
    public_label: str


class WorkspaceCreatedOut(BaseModel):
    workspace: WorkspaceOut
    membership_id: UUID
