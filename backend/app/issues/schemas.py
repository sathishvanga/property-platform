from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.cases.schemas import CasePersonOut
from app.evidence.schemas import FileOut

IssueStatus = Literal[
    "submitted",
    "under_review",
    "action_being_arranged",
    "in_progress",
    "awaiting_completion",
    "resolved",
    "reopened",
]
IssuePriority = Literal["low", "normal", "high", "urgent"]
IssueCategory = Literal[
    "plumbing",
    "heating",
    "electrical",
    "gas",
    "appliances",
    "damp_mould",
    "doors_windows_locks",
    "roof_structure",
    "pests",
    "outside",
    "other",
]
IssueUpdateKind = Literal[
    "reported", "comment", "status_change", "priority_change", "handler_change"
]


class IssueIn(BaseModel):
    """A tenant gives their tenancy; the managing side gives a property, a tenancy, or both.
    Category and lengths are checked by the service so the messages match the spec."""

    tenancy_id: UUID | None = None
    property_id: UUID | None = None
    category: str = Field(max_length=60)
    title: str = Field(max_length=1000)
    description: str = Field(max_length=20000)
    # Confirmed files staged for a new issue on this property; the service allows up to 5.
    file_ids: list[UUID] = Field(default_factory=list, max_length=50)


class NewIssueFileIn(BaseModel):
    """A file for an issue that does not exist yet (spec 7.1)."""

    tenancy_id: UUID | None = None
    property_id: UUID | None = None
    filename: str = Field(min_length=1, max_length=255)
    size_bytes: int = Field(ge=1)


class IssueListItem(BaseModel):
    id: UUID
    reference: str  # e.g. ISS-00042
    title: str  # '' once purged
    category: IssueCategory
    status: IssueStatus
    priority: IssuePriority
    property_id: UUID
    address: str
    tenancy_id: UUID | None
    reported_at: datetime
    last_activity_at: datetime
    handler_name: str | None  # the managing side only; None when unassigned
    file_count: int


class IssueOut(IssueListItem):
    description: str
    reported_by: CasePersonOut
    # The files added with the report; later files belong to their timeline entries.
    files: list[FileOut]
    resolved_at: datetime | None
    # The managing side only: the current handler, for the "Change" control.
    handler_user_id: UUID | None
    # The issue's tenancy status (None for property-level issues), so a tenant whose tenancy
    # has ended can be told why they can only read.
    tenancy_status: str | None
    can_comment: bool
    can_update: bool
    can_reopen: bool
    allowed_statuses: list[IssueStatus]


class IssueUpdateOut(BaseModel):
    id: UUID
    kind: IssueUpdateKind
    author: CasePersonOut
    from_status: IssueStatus | None
    to_status: IssueStatus | None
    priority: IssuePriority | None
    handler_name: str | None
    body: str  # '' once blanked by retention
    blanked: bool
    files: list[FileOut]
    created_at: datetime


class IssueUpdateIn(BaseModel):
    """A comment, a status change, or both in one update (spec 7.1). The body is required for a
    comment and for `resolved`; lengths are checked by the service."""

    body: str = Field(default="", max_length=20000)
    status: IssueStatus | None = None
    file_ids: list[UUID] = Field(default_factory=list, max_length=50)


class IssueReopenIn(BaseModel):
    reason: str = Field(max_length=20000)
    file_ids: list[UUID] = Field(default_factory=list, max_length=50)


class IssuePatchIn(BaseModel):
    """Either or both; `handler_user_id: null` unassigns. A field left out is not changed."""

    priority: IssuePriority | None = None
    handler_user_id: UUID | None = None


class IssueFileIn(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    size_bytes: int = Field(ge=1)


class IssueSummaryOut(BaseModel):
    """Open issues the caller can see (spec 7.1). `unassigned` is for the managing side only."""

    open_by_status: dict[IssueStatus, int]
    open_by_priority: dict[IssuePriority, int]
    unassigned: int | None
