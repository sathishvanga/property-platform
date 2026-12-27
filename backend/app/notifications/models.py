import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.access.models import Base

# Preference categories (spec D9); sub-projects 6, 8 and 9 add theirs with the check constraint.
CATEGORIES = (
    "agreements",
    "messages",
    "issues",
    "complaints",
    "inspections",
    "rent",
    "tenancy",
    "lettings",  # applications and viewings
)
TARGET_TYPES = (
    "agreement",
    "conversation",
    "issue",
    "complaint",
    "inspection",
    "inspection_summary",
    "rent",  # a tenancy's rent: the target id is the tenancy (spec 6b)
    "tenancy",  # renewals and move-out: the target id is the tenancy (spec 9, D18)
    "application",
    "viewing",
)
CHANNELS = ("email",)
# `skipped`: recipient erased or target gone; `suppressed`: the recipient's preference is off.
DELIVERY_STATUSES = ("sent", "failed", "skipped", "suppressed")


class Notification(Base):
    """An in-app entry (spec 5.5). No text: titles are composed when read (spec D14)."""

    __tablename__ = "notifications"
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("agencies.id"))
    recipient_user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    type: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(Text)
    target_type: Mapped[str] = mapped_column(Text)
    target_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class NotificationPreference(Base):
    """Per person, not per workspace (spec D10); a missing row means email on."""

    __tablename__ = "notification_preferences"
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), primary_key=True
    )
    category: Mapped[str] = mapped_column(Text, primary_key=True)
    email_enabled: Mapped[bool] = mapped_column(Boolean)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class NotificationLog(Base):
    """One row per delivery attempt (migration 0015, extended by 0016). Never an address,
    subject or body."""

    __tablename__ = "notification_log"
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("agencies.id"))
    recipient_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    type: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    provider_message_id: Mapped[str | None] = mapped_column(Text)
    notification_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("notifications.id", ondelete="SET NULL")
    )
    channel: Mapped[str] = mapped_column(Text, server_default="email")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
