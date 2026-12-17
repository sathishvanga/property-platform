from datetime import date, datetime, time
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.cases.schemas import CasePersonOut
from app.evidence.schemas import FileOut
from app.inspections.content import ContentIn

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


class DraftIn(BaseModel):
    """`revision` is 0 for the first save, then the revision last read (spec 5.4)."""

    revision: int = Field(ge=0)
    conducted_on: date | None = None
    attendees: str = Field(default="", max_length=20000)
    tenant_present: Literal["yes", "no", "not_recorded"] = "not_recorded"
    summary: str = Field(default="", max_length=50000)
    content: ContentIn = Field(default_factory=ContentIn)


class StartFromPreviousIn(BaseModel):
    revision: int = Field(ge=0)
    include: Literal["rooms", "rooms_and_notes"]


class DraftOut(BaseModel):
    """The draft (or, before the first save, the starter rooms with `revision` 0). `files` are
    every photo and file linked to the inspection, for the editor's gallery."""

    revision: int
    conducted_on: date | None
    attendees: str
    tenant_present: Literal["yes", "no", "not_recorded"]
    summary: str
    content: dict[str, Any]
    files: list[FileOut]
    next_version: int
    can_start_from_previous: bool
    updated_at: datetime | None
    updated_by_name: str | None


class InspectionFilesIn(BaseModel):
    file_ids: list[UUID] = Field(min_length=1, max_length=50)


class PublishIn(BaseModel):
    revision: int = Field(ge=0)
    change_note: str = Field(default="", max_length=20000)
    share_with_tenants: bool = False


class AcknowledgementOut(BaseModel):
    name: str
    role_label: str
    is_me: bool
    acknowledged_at: datetime


class AcknowledgedOut(BaseModel):
    acknowledged_at: datetime


class ReportListItem(BaseModel):
    version: int
    conducted_on: date
    published_at: datetime
    published_by: str  # the name, or the role label for tenants (D24)
    shared_with_tenants_at: datetime | None
    change_note: str
    observations_total: int
    my_acknowledgement: datetime | None
    purged: bool


class ReportOut(ReportListItem):
    """A published version. Photos are listed once in `files` and referred to by id in
    `content`."""

    attendees: str
    tenant_present: Literal["yes", "no", "not_recorded"]
    summary: str
    content: dict[str, Any]
    files: list[FileOut]
    observations_new: int
    acknowledgements: list[AcknowledgementOut]
    total_versions: int  # the versions the caller can see
    latest: bool
    can_acknowledge: bool
    can_share: bool


class CommentIn(BaseModel):
    body: str = Field(max_length=20000)
    report_version: int | None = None
    audience: Literal["landlords", "everyone"] = "landlords"  # the managing side only


class FollowUpIssueOut(BaseModel):
    id: UUID
    reference: str
    status: str


class FollowUpOut(BaseModel):
    id: UUID
    inspection_id: UUID
    inspection_reference: str
    property_id: UUID
    address: str
    room_name: str
    observation_text: str
    severity: str | None
    raised_in_version: int
    in_latest_version: bool
    status: Literal["open", "done"]
    done_note: str
    done_by_name: str | None
    done_at: datetime | None
    issue: FollowUpIssueOut | None  # an issue created from it (8b-2)
    created_at: datetime


class FollowUpDoneIn(BaseModel):
    note: str = Field(default="", max_length=20000)
