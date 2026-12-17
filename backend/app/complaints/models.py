import uuid
from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, ForeignKeyConstraint, Integer, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.access.models import Base

# Spec D11 and section 5.4.
COMPLAINT_STATUSES = ("submitted", "acknowledged", "under_investigation", "escalated", "closed")
OPEN_STATUSES = tuple(s for s in COMPLAINT_STATUSES if s != "closed")
COMPLAINT_CATEGORIES = (
    "service",
    "repairs_handling",
    "communication",
    "staff_conduct",
    "fees_charges",
    "deposit",
    "other",
)
OUTCOMES = ("upheld", "partly_upheld", "not_upheld", "withdrawn")
UPDATE_KINDS = (
    "submitted",
    "response",
    "comment",
    "internal_note",
    "status_change",
    "handler_change",
    "deadline_change",
    "closed",
)
INTERNAL_KINDS = ("internal_note", "handler_change")


class Complaint(Base):
    __tablename__ = "complaints"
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
    tenancy_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    complainant_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    recorded_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    received_on: Mapped[date] = mapped_column(Date)
    category: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="submitted")
    handler_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    response_due_on: Mapped[date | None] = mapped_column(Date)
    escalated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    outcome: Mapped[str | None] = mapped_column(Text)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_activity_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ComplaintUpdate(Base):
    __tablename__ = "complaint_updates"
    __table_args__ = (
        ForeignKeyConstraint(
            ["agency_id", "complaint_id"], ["complaints.agency_id", "complaints.id"]
        ),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    complaint_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    author_user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    kind: Mapped[str] = mapped_column(Text)
    visibility: Mapped[str] = mapped_column(Text)
    from_status: Mapped[str | None] = mapped_column(Text)
    to_status: Mapped[str | None] = mapped_column(Text)
    response_due_on: Mapped[date | None] = mapped_column(Date)
    outcome: Mapped[str | None] = mapped_column(Text)
    handler_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    body: Mapped[str] = mapped_column(Text, server_default="")
    blanked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
