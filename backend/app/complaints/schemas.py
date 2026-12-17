from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.cases.people import RoleLabel
from app.cases.schemas import CasePersonOut
from app.evidence.schemas import FileOut

ComplaintStatus = Literal["submitted", "acknowledged", "under_investigation", "escalated", "closed"]
ComplaintCategory = Literal[
    "service",
    "repairs_handling",
    "communication",
    "staff_conduct",
    "fees_charges",
    "deposit",
    "other",
]
ComplaintOutcome = Literal["upheld", "partly_upheld", "not_upheld", "withdrawn"]
ComplaintUpdateKind = Literal[
    "submitted",
    "response",
    "comment",
    "internal_note",
    "status_change",
    "handler_change",
    "deadline_change",
    "closed",
]


class ComplaintIn(BaseModel):
    """A tenant gives their tenancy; the managing side also names the complainant and the date
    the complaint was received (spec 7.2). Category and lengths are checked by the service."""

    tenancy_id: UUID
    category: str = Field(max_length=60)
    title: str = Field(max_length=1000)
    description: str = Field(max_length=20000)
    file_ids: list[UUID] = Field(default_factory=list, max_length=50)
    complainant_user_id: UUID | None = None
    received_on: date | None = None


class NewComplaintFileIn(BaseModel):
    tenancy_id: UUID
    filename: str = Field(min_length=1, max_length=255)
    size_bytes: int = Field(ge=1)


class ComplaintSummaryOut(BaseModel):
    """What a landlord of the property sees (spec D14)."""

    level: Literal["summary"] = "summary"
    id: UUID
    reference: str  # e.g. CMP-00007
    category: ComplaintCategory
    status: ComplaintStatus
    property_id: UUID
    address: str
    received_on: date
    response_due_on: date | None
    overdue: bool
    outcome: ComplaintOutcome | None
    closed_at: datetime | None


class ComplainantOut(BaseModel):
    name: str
    is_me: bool


class ComplaintListItem(BaseModel):
    """One row per complaint at the caller's level: `title` and `handler_name` are None at the
    summary level, and `handler_name` is shown to the managing side only."""

    level: Literal["full", "summary"]
    id: UUID
    reference: str
    category: ComplaintCategory
    status: ComplaintStatus
    property_id: UUID
    address: str
    received_on: date
    response_due_on: date | None
    overdue: bool
    outcome: ComplaintOutcome | None
    closed_at: datetime | None
    last_activity_at: datetime | None  # None at the summary level (spec D14)
    title: str | None
    handler_name: str | None


class ComplaintOut(BaseModel):
    level: Literal["full"] = "full"
    id: UUID
    reference: str
    category: ComplaintCategory
    status: ComplaintStatus
    property_id: UUID
    address: str
    tenancy_id: UUID
    received_on: date
    response_due_on: date | None
    overdue: bool
    outcome: ComplaintOutcome | None
    closed_at: datetime | None
    last_activity_at: datetime
    title: str  # '' once purged
    description: str
    complainant: ComplainantOut
    # Who recorded it: the complainant themselves ("Tenant"), or the managing side.
    recorded_by_role: RoleLabel
    files: list[FileOut]
    handler_name: str | None  # the managing side only
    handler_user_id: UUID | None  # the managing side only
    escalated_at: datetime | None
    tenancy_status: str
    can_comment: bool
    can_manage: bool


class ComplaintUpdateOut(BaseModel):
    id: UUID
    kind: ComplaintUpdateKind
    visibility: Literal["shared", "internal"]
    author: CasePersonOut
    from_status: ComplaintStatus | None
    to_status: ComplaintStatus | None
    response_due_on: date | None
    outcome: ComplaintOutcome | None
    handler_name: str | None
    body: str
    blanked: bool
    files: list[FileOut]
    created_at: datetime


class ComplaintUpdateIn(BaseModel):
    """`response` or `internal_note` from the managing side, `comment` from the complainant."""

    kind: Literal["response", "internal_note", "comment"]
    body: str = Field(max_length=20000)
    file_ids: list[UUID] = Field(default_factory=list, max_length=50)


class ComplaintStatusIn(BaseModel):
    status: Literal["acknowledged", "under_investigation", "escalated"]
    note: str = Field(default="", max_length=20000)  # required for `escalated`


class ComplaintPatchIn(BaseModel):
    """Either or both; null clears. A field left out is not changed."""

    handler_user_id: UUID | None = None
    response_due_on: date | None = None


class ComplaintCloseIn(BaseModel):
    outcome: str | None = Field(default=None, max_length=60)
    final_response: str = Field(max_length=20000)
    file_ids: list[UUID] = Field(default_factory=list, max_length=50)


class ComplaintFileIn(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    size_bytes: int = Field(ge=1)


class ComplaintSummaryCountsOut(BaseModel):
    """Counts over the complaints the caller can see (spec 7.2)."""

    open: int
    overdue: int
    escalated: int
