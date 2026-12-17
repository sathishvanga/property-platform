import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, ForeignKeyConstraint, Integer, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.access.models import Base

# Spec D3, D6 and D8.
ISSUE_STATUSES = (
    "submitted",
    "under_review",
    "action_being_arranged",
    "in_progress",
    "awaiting_completion",
    "resolved",
    "reopened",
)
# Statuses an updater may choose (spec D3); `reopened` has its own route.
SETTABLE_STATUSES = (
    "under_review",
    "action_being_arranged",
    "in_progress",
    "awaiting_completion",
    "resolved",
)
OPEN_STATUSES = tuple(s for s in ISSUE_STATUSES if s != "resolved")
PRIORITIES = ("low", "normal", "high", "urgent")
ISSUE_CATEGORIES = (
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
)
UPDATE_KINDS = ("reported", "comment", "status_change", "priority_change", "handler_change")
MAX_TITLE = 120
MAX_TEXT = 5000


class Issue(Base):
    __tablename__ = "issues"
    __table_args__ = (
        ForeignKeyConstraint(
            ["agency_id", "property_id"], ["properties.agency_id", "properties.id"]
        ),
        ForeignKeyConstraint(["agency_id", "tenancy_id"], ["tenancies.agency_id", "tenancies.id"]),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("agencies.id"))
    reference_no: Mapped[int] = mapped_column(Integer)
    property_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    tenancy_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    category: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="submitted")
    priority: Mapped[str] = mapped_column(Text, server_default="normal")
    handler_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    reported_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    first_response_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_activity_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class IssueUpdate(Base):
    __tablename__ = "issue_updates"
    __table_args__ = (
        ForeignKeyConstraint(["agency_id", "issue_id"], ["issues.agency_id", "issues.id"]),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    issue_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    author_user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    kind: Mapped[str] = mapped_column(Text)
    from_status: Mapped[str | None] = mapped_column(Text)
    to_status: Mapped[str | None] = mapped_column(Text)
    priority: Mapped[str | None] = mapped_column(Text)
    handler_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    body: Mapped[str] = mapped_column(Text, server_default="")
    blanked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
