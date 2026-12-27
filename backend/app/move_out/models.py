"""Renewals and move-out (sub-project 9): renewal settings and reminders, notices, move-out
records and deductions from a deposit. Agency-owned, row-level security forced (migration
0023)."""

import uuid
from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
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

GIVEN_BY = ("tenant", "landlord", "agency")
DEPOSIT_RESPONSES = ("not_recorded", "agreed", "disputed")
DEDUCTION_CATEGORIES = ("cleaning", "damage", "rent", "missing_items", "other")
MAX_NOTE = 500
# Why a notice was withdrawn when a renewal ended the tenancy (spec 9, D34). Stored on the
# notice, where the activity feed recognises it.
NOTICE_RENEWED = "The notice no longer applies because the tenancy was renewed"
# The End tenancy form gave another last day. Nobody withdrew the notice: it is read as replaced.
END_CHANGED = "The last day was changed with the End tenancy form"
MAX_KEYS_NOTE = 200
MAX_METER_READINGS = 500
MAX_ADDRESS = 500
MAX_DESCRIPTION = 200
LEAD_DAYS = (14, 180)
DEFAULT_LEAD_DAYS = 60


class RenewalSettings(Base):
    __tablename__ = "renewal_settings"
    agency_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agencies.id"), primary_key=True
    )
    enabled: Mapped[bool] = mapped_column(Boolean, server_default="true")
    lead_days: Mapped[int] = mapped_column(SmallInteger, server_default="60")
    updated_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class RenewalReminder(Base):
    __tablename__ = "renewal_reminders"
    __table_args__ = (
        ForeignKeyConstraint(["agency_id", "tenancy_id"], ["tenancies.agency_id", "tenancies.id"]),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("agencies.id"))
    tenancy_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    end_date: Mapped[date] = mapped_column(Date)
    recipients: Mapped[int] = mapped_column(SmallInteger)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TenancyNotice(Base):
    __tablename__ = "tenancy_notices"
    __table_args__ = (
        ForeignKeyConstraint(["agency_id", "tenancy_id"], ["tenancies.agency_id", "tenancies.id"]),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("agencies.id"))
    tenancy_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    given_by: Mapped[str] = mapped_column(Text)
    given_on: Mapped[date] = mapped_column(Date)
    last_day: Mapped[date] = mapped_column(Date)
    note: Mapped[str] = mapped_column(Text, server_default="")
    recorded_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    withdrawn_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    withdrawal_reason: Mapped[str] = mapped_column(Text, server_default="")
    purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class MoveOut(Base):
    __tablename__ = "move_outs"
    __table_args__ = (
        ForeignKeyConstraint(["agency_id", "tenancy_id"], ["tenancies.agency_id", "tenancies.id"]),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("agencies.id"))
    tenancy_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), unique=True)
    move_out_on: Mapped[date | None] = mapped_column(Date)
    keys_returned_on: Mapped[date | None] = mapped_column(Date)
    keys_note: Mapped[str] = mapped_column(Text, server_default="")
    meters_read_on: Mapped[date | None] = mapped_column(Date)
    meter_readings: Mapped[str] = mapped_column(Text, server_default="")
    forwarding_address: Mapped[str] = mapped_column(Text, server_default="")
    forwarding_given_on: Mapped[date | None] = mapped_column(Date)
    forwarding_given_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    deposit_response: Mapped[str] = mapped_column(Text, server_default="not_recorded")
    deposit_returned_on: Mapped[date | None] = mapped_column(Date)
    note: Mapped[str] = mapped_column(Text, server_default="")
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    forwarding_blanked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DepositDeduction(Base):
    __tablename__ = "deposit_deductions"
    __table_args__ = (
        ForeignKeyConstraint(["agency_id", "tenancy_id"], ["tenancies.agency_id", "tenancies.id"]),
        ForeignKeyConstraint(
            ["agency_id", "deposit_id"], ["tenancy_deposits.agency_id", "tenancy_deposits.id"]
        ),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("agencies.id"))
    tenancy_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    deposit_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    category: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text, server_default="")
    amount_pence: Mapped[int] = mapped_column(BigInteger)
    request_key: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    reversed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reversed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    reversal_reason: Mapped[str] = mapped_column(Text, server_default="")
    purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
