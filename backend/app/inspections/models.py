import uuid
from datetime import date, datetime, time
from typing import Any

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    Text,
    Time,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.access.models import Base

# Spec D2, D3, D6, D9 and sections 5.2 to 5.8.
PURPOSES = ("routine", "check_in", "check_out", "other")
MOVE_PURPOSES = ("check_in", "check_out")
STATUSES = ("requested", "scheduled", "completed", "cancelled", "missed")
OPEN_STATUSES = ("requested", "scheduled")
CLOSED_STATUSES = ("completed", "cancelled", "missed")
INTERVALS = (1, 2, 3, 4, 6, 12)
UPDATE_KINDS = (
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
)
# Spec 5.3: entries the tenants of the tenancy never see.
LANDLORD_KINDS = ("requested", "declined", "missed", "published", "follow_up_done", "issue_created")
RESPONSES = ("suits", "another_time")
TENANT_PRESENT = ("yes", "no", "not_recorded")
CONDITIONS = ("good", "fair", "poor", "not_inspected")
SEVERITIES = ("info", "minor", "attention", "urgent")
METER_TYPES = ("electricity", "gas", "water", "heat", "other")
MAX_LABEL = 80
MAX_NOTE = 1000
MAX_MESSAGE = 2000
MAX_ATTENDEES = 500
MAX_SUMMARY = 5000
# "This inspection is {label}, so this cannot be done" (spec 7.8).
STATUS_LABELS = {
    "requested": "requested",
    "scheduled": "scheduled",
    "completed": "completed",
    "cancelled": "cancelled",
    "missed": "recorded as not gone ahead",
}
EMPTY_CONTENT: dict[str, Any] = {"rooms": [], "meters": []}


def _fk(columns: list[str], table: str) -> ForeignKeyConstraint:
    return ForeignKeyConstraint(["agency_id", *columns], [f"{table}.agency_id", f"{table}.id"])


class InspectionPlan(Base):
    """How often a property should be inspected (spec 5.1): produces a due date only."""

    __tablename__ = "inspection_plans"
    __table_args__ = (_fk(["property_id"], "properties"),)
    agency_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agencies.id"), primary_key=True
    )
    property_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    interval_months: Mapped[int | None] = mapped_column(Integer)
    starts_on: Mapped[date | None] = mapped_column(Date)
    next_due_on: Mapped[date | None] = mapped_column(Date)
    updated_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Inspection(Base):
    __tablename__ = "inspections"
    __table_args__ = (_fk(["property_id"], "properties"), _fk(["tenancy_id"], "tenancies"))
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("agencies.id"))
    reference_no: Mapped[int] = mapped_column(Integer)
    property_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    tenancy_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    purpose: Mapped[str] = mapped_column(Text)
    purpose_label: Mapped[str] = mapped_column(Text, server_default="")
    status: Mapped[str] = mapped_column(Text)
    requested_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    preferred_on: Mapped[date | None] = mapped_column(Date)
    request_note: Mapped[str] = mapped_column(Text, server_default="")
    planned_on: Mapped[date | None] = mapped_column(Date)
    time_from: Mapped[time | None] = mapped_column(Time)
    time_to: Mapped[time | None] = mapped_column(Time)
    notice_message: Mapped[str] = mapped_column(Text, server_default="")
    scheduled_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    tenant_comments_enabled: Mapped[bool] = mapped_column(Boolean, server_default="false")
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_reason: Mapped[str] = mapped_column(Text, server_default="")
    last_activity_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class InspectionDraft(Base):
    """The managing side's working copy of the next report version (spec 5.4)."""

    __tablename__ = "inspection_drafts"
    __table_args__ = (_fk(["inspection_id"], "inspections"),)
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    inspection_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    revision: Mapped[int] = mapped_column(Integer, server_default="1")
    conducted_on: Mapped[date | None] = mapped_column(Date)
    attendees: Mapped[str] = mapped_column(Text, server_default="")
    tenant_present: Mapped[str] = mapped_column(Text, server_default="not_recorded")
    summary: Mapped[str] = mapped_column(Text, server_default="")
    content: Mapped[dict[str, Any]] = mapped_column(JSONB)
    file_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(UUID(as_uuid=True)))
    updated_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class InspectionReport(Base):
    """A published report version (spec 5.6): never changed, only blanked by retention."""

    __tablename__ = "inspection_reports"
    __table_args__ = (_fk(["inspection_id"], "inspections"),)
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    inspection_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    version_no: Mapped[int] = mapped_column(Integer)
    conducted_on: Mapped[date] = mapped_column(Date)
    attendees: Mapped[str] = mapped_column(Text, server_default="")
    tenant_present: Mapped[str] = mapped_column(Text)
    summary: Mapped[str] = mapped_column(Text, server_default="")
    content: Mapped[dict[str, Any]] = mapped_column(JSONB)
    file_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(UUID(as_uuid=True)))
    observations_total: Mapped[int] = mapped_column(Integer)
    observations_new: Mapped[int] = mapped_column(Integer)
    change_note: Mapped[str] = mapped_column(Text, server_default="")
    published_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    published_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    shared_with_tenants_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    shared_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class InspectionAcknowledgement(Base):
    """ "I have read this report version" (spec 5.7, D13): insert only."""

    __tablename__ = "inspection_acknowledgements"
    __table_args__ = (_fk(["report_id"], "inspection_reports"),)
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    report_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), primary_key=True
    )
    acknowledged_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class InspectionFollowUp(Base):
    """An action for an observation flagged "Needs follow-up" (spec 5.8, D16). The observation
    itself is read from the report version that raised it."""

    __tablename__ = "inspection_follow_ups"
    __table_args__ = (
        _fk(["inspection_id"], "inspections"),
        _fk(["report_id"], "inspection_reports"),
        _fk(["issue_id"], "issues"),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    inspection_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    report_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    observation_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    status: Mapped[str] = mapped_column(Text, server_default="open")
    done_note: Mapped[str] = mapped_column(Text, server_default="")
    done_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    issue_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class InspectionUpdate(Base):
    """One timeline entry (spec 5.3)."""

    __tablename__ = "inspection_updates"
    __table_args__ = (
        _fk(["inspection_id"], "inspections"),
        _fk(["follow_up_id"], "inspection_follow_ups"),
        _fk(["issue_id"], "issues"),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    inspection_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    author_user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    kind: Mapped[str] = mapped_column(Text)
    visibility: Mapped[str] = mapped_column(Text)
    planned_on: Mapped[date | None] = mapped_column(Date)
    time_from: Mapped[time | None] = mapped_column(Time)
    time_to: Mapped[time | None] = mapped_column(Time)
    response: Mapped[str | None] = mapped_column(Text)
    report_version: Mapped[int | None] = mapped_column(Integer)
    comments_enabled: Mapped[bool | None] = mapped_column(Boolean)
    follow_up_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    issue_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    body: Mapped[str] = mapped_column(Text, server_default="")
    blanked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class InspectionSummaryRun(Base):
    """One monthly summary sent per workspace and month (spec 5.9; sent by 8b-2)."""

    __tablename__ = "inspection_summary_runs"
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("agencies.id"))
    period: Mapped[date] = mapped_column(Date)
    recipients: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
