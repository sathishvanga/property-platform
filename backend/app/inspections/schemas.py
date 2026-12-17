from datetime import date, datetime, time
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.cases.schemas import CasePersonOut

InspectionStatus = Literal["requested", "scheduled", "completed", "cancelled", "missed"]
InspectionPurpose = Literal["routine", "check_in", "check_out", "other"]
InspectionUpdateKind = Literal[
    "requested",
    "scheduled",
    "rescheduled",
    "response",
    "declined",
    "cancelled",
    "missed",
    "published",
    "shared",
    "comment",
    "comments_setting",
    "follow_up_done",
    "issue_created",
]
Bucket = Literal["upcoming", "overdue", "awaiting_report", "requests", "awaiting_acknowledgement"]
Level = Literal["manage", "landlord", "tenant"]
Response = Literal["suits", "another_time"]
TenantResponse = Literal["suits", "another_time", "none"]


class PlanIn(BaseModel):
    """Lengths and values are checked by the service so the messages match the spec (7.8)."""

    interval_months: int | None = None
    starts_on: date | None = None


class PlanOut(BaseModel):
    property_id: UUID
    interval_months: int | None
    starts_on: date | None
    next_due_on: date | None
    overdue: bool


class InspectionIn(BaseModel):
    """The managing side schedules (or records a past visit) with the date fields; a landlord
    requests with `preferred_on` and `request_note`. Fields for the other path are ignored."""

    property_id: UUID
    tenancy_id: UUID | None = None
    purpose: str = Field(max_length=40)
    purpose_label: str = Field(default="", max_length=1000)
    planned_on: date | None = None
    time_from: time | None = None
    time_to: time | None = None
    notice_message: str = Field(default="", max_length=20000)
    tenant_comments_enabled: bool | None = None  # None: on for check-in and check-out (D14)
    preferred_on: date | None = None
    request_note: str = Field(default="", max_length=20000)


class ScheduleIn(BaseModel):
    planned_on: date | None = None
    time_from: time | None = None
    time_to: time | None = None
    notice_message: str = Field(default="", max_length=20000)


class ReasonIn(BaseModel):
    reason: str = Field(default="", max_length=20000)


class ResponseIn(BaseModel):
    response: Response
    note: str = Field(default="", max_length=20000)


class InspectionPatchIn(BaseModel):
    tenant_comments_enabled: bool


class RequestOut(BaseModel):
    """A landlord's request (never shown to tenants)."""

    requested_by_name: str
    requested_by_me: bool
    preferred_on: date | None
    note: str


class InspectionListItem(BaseModel):
    id: UUID
    reference: str  # e.g. INS-00012
    purpose: InspectionPurpose
    purpose_label: str
    status: InspectionStatus
    property_id: UUID
    address: str
    tenancy_id: UUID | None
    planned_on: date | None
    time_from: time | None
    time_to: time | None
    latest_version: int | None  # the latest report version the caller can see
    # The household's reply since the visit was last proposed (spec 7.7).
    tenant_response: TenantResponse | None
    bucket_flags: list[Bucket]
    last_activity_at: datetime
    purged: bool


class InspectionOut(InspectionListItem):
    level: Level
    tenancy_status: str | None
    notice_message: str
    request: RequestOut | None  # not for tenants
    tenant_response_at: datetime | None
    tenant_response_note: str
    # The scheduler's name for the managing side and landlords, the role label for tenants.
    scheduled_by_label: str | None
    tenant_comments_enabled: bool
    completed_at: datetime | None
    closed_reason: str  # per spec 6.3: tenants see a cancellation reason only
    has_draft: bool | None  # the managing side only
    can_schedule: bool
    can_cancel: bool
    can_decline: bool
    can_mark_missed: bool
    can_reply: bool
    can_edit_report: bool
    can_comment: bool
    can_share: bool
    purged_at: datetime | None
    created_at: datetime


class InspectionUpdateOut(BaseModel):
    id: UUID
    kind: InspectionUpdateKind
    visibility: Literal["everyone", "landlords"] | None  # managing side and landlords only
    author: CasePersonOut
    planned_on: date | None
    time_from: time | None
    time_to: time | None
    response: Response | None
    report_version: int | None
    comments_enabled: bool | None
    follow_up_id: UUID | None
    issue_reference: str | None
    body: str
    blanked: bool
    created_at: datetime


class DuePropertyOut(BaseModel):
    """A property whose plan made it due before today with nothing arranged (spec 7.6 (a))."""

    property_id: UUID
    address: str
    next_due_on: date


class InspectionSummaryOut(BaseModel):
    """Dashboard counts for the caller (spec 7.6); None where a count does not apply to them."""

    upcoming: int
    overdue: int | None
    awaiting_report: int | None
    requests: int | None
    awaiting_acknowledgement: int | None
    replies_outstanding: int | None


class LastMessageOut(BaseModel):
    """The message to the tenants used last in the workspace (prefills the form, spec D7)."""

    notice_message: str
