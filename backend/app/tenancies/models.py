import uuid
from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    ColumnElement,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    SmallInteger,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.access.models import Base

TENANCY_STATUSES = ("draft", "active", "ended", "cancelled")
RENT_FREQUENCIES = ("monthly", "weekly")
END_REASONS = (
    "notice_given",
    "fixed_term_ended",
    "surrender",
    "eviction",
    "created_in_error",
    "other",
    "renewed",  # set only by activating a renewal (spec D3), never offered in the end form
)


class Tenancy(Base):
    __tablename__ = "tenancies"
    __table_args__ = (
        ForeignKeyConstraint(
            ["agency_id", "property_id"], ["properties.agency_id", "properties.id"]
        ),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("agencies.id"))
    property_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    application_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    status: Mapped[str] = mapped_column(Text, server_default="draft")
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    rent_pence: Mapped[int] = mapped_column(BigInteger)
    rent_frequency: Mapped[str] = mapped_column(Text)
    notice_period_days: Mapped[int] = mapped_column(SmallInteger, server_default="30")
    ended_on: Mapped[date | None] = mapped_column(Date)
    end_reason: Mapped[str | None] = mapped_column(Text)
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    activated_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # Sub-project 9: the tenancy this one renews (D1), and the archive flag (D16).
    renews_tenancy_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    archived_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )


def last_day() -> ColumnElement[date]:
    """A tenancy's last day in SQL: the scheduled or actual end when there is one, else the
    fixed end date; NULL when periodic. The same expression as `tenancies_no_overlap`."""
    return func.coalesce(Tenancy.ended_on, Tenancy.end_date)


class TenancyTenant(Base):
    __tablename__ = "tenancy_tenants"
    __table_args__ = (
        ForeignKeyConstraint(["agency_id", "tenancy_id"], ["tenancies.agency_id", "tenancies.id"]),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    tenancy_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    invite_full_name: Mapped[str | None] = mapped_column(Text)
    invite_email: Mapped[str | None] = mapped_column(Text)
    is_lead: Mapped[bool] = mapped_column(Boolean, server_default="false")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
