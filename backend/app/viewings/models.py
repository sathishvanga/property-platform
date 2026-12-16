import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, ForeignKeyConstraint, SmallInteger, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.access.models import Base

VIEWING_STATUSES = ("requested", "scheduled", "attended", "no_show", "cancelled")
OPEN_VIEWING_STATUSES = ("requested", "scheduled")
ENDED_VIEWING_STATUSES = ("attended", "no_show", "cancelled")
OUTCOMES = ("attended", "no_show")
DAY_PARTS = ("morning", "afternoon", "evening")
DURATIONS = (15, 30, 45, 60)
CANCEL_REASONS = (
    "applicant_cancelled",
    "no_longer_available",
    "no_suitable_time",
    "listing_closed",
    "other",
)


class Viewing(Base):
    __tablename__ = "viewings"
    __table_args__ = (
        ForeignKeyConstraint(
            ["agency_id", "listing_id", "property_id"],
            ["listings.agency_id", "listings.id", "listings.property_id"],
        ),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("agencies.id"))
    listing_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    property_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    requester_user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(Text, server_default="requested")
    preferred_times: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    message: Mapped[str | None] = mapped_column(Text)
    starts_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_minutes: Mapped[int | None] = mapped_column(SmallInteger)
    arrival_instructions: Mapped[str | None] = mapped_column(Text)
    scheduled_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    applicant_confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    outcome_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    outcome_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    staff_note: Mapped[str | None] = mapped_column(Text)
    cancelled_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_reason: Mapped[str | None] = mapped_column(Text)
    erased_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
