import uuid
from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    SmallInteger,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.access.models import Base

# Spec 6a, sections 4.1 and 4.2.
ENTRY_KINDS = ("charge", "opening_owed", "opening_credit", "payment", "debit", "credit")
# What is owed, and what pays it off: payments and credits clear the oldest charge first.
DEBIT_KINDS = ("charge", "opening_owed", "debit")
CREDIT_KINDS = ("payment", "opening_credit", "credit")
OPENING_KINDS = ("opening_owed", "opening_credit")
ADJUSTMENT_KINDS = ("debit", "credit")
METHODS = ("bank_transfer", "standing_order", "cash", "cheque", "card", "other")
TRACKABLE_STATUSES = ("active", "ended")
MAX_AMOUNT_PENCE = 100_000_000  # the tenancy rent ceiling: a typing-error guard
MAX_REFERENCE = 100
MAX_NOTE = 500
CHARGE_HORIZON_DAYS = 35  # charges are created this many days ahead
SETUP_AHEAD_DAYS = 366  # the first due date may be at most this far ahead
# Spec 6b, section 5: reminder kinds, the default timings and their limits.
REMINDER_KINDS = ("before", "after", "final")
ALERT = "alert"  # the managing side's one in-app arrears alert per charge
DEFAULT_BEFORE_DAYS = 3
DEFAULT_AFTER_DAYS = 3
DEFAULT_FINAL_DAYS = 14
MAX_BEFORE_DAYS = 14
MAX_REMINDER_AGE_DAYS = 30  # nothing for a charge more than 30 days old
MAX_PAUSE_NOTE = 200
# Spec 6c, section 6.
HELD_BY = ("scheme", "landlord", "agency")
MAX_SCHEME_NAME = 100
DEDUCTION_CATEGORIES = ("management_fee", "repair", "other")
MAX_DESCRIPTION = 200
DEPOSIT_FILES_PER_BATCH = 5
MAX_DEPOSIT_FILES = 10
MAX_STATEMENT_MONTHS = 24
MAX_EXPORT_ROWS = 50_000
MAX_DEDUCTION_AGE_YEARS = 6


class RentAccount(Base):
    """Rent tracking of one tenancy (spec 4.2): created by the setup."""

    __tablename__ = "rent_accounts"
    __table_args__ = (
        ForeignKeyConstraint(["agency_id", "tenancy_id"], ["tenancies.agency_id", "tenancies.id"]),
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agencies.id"), primary_key=True
    )
    tenancy_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    first_due_on: Mapped[date] = mapped_column(Date)
    # The last day charges were created up to (a due date or not); the job carries on after it.
    charged_through: Mapped[date | None] = mapped_column(Date)
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Spec 6b: reminders for this tenancy are paused, with an optional note (managing side only).
    reminders_paused_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reminders_paused_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    reminders_pause_note: Mapped[str] = mapped_column(Text, server_default="")


class RentEntry(Base):
    """One ledger line (spec 4.2). Never edited: reversed once, blanked by retention."""

    __tablename__ = "rent_entries"
    __table_args__ = (
        ForeignKeyConstraint(
            ["agency_id", "tenancy_id"], ["rent_accounts.agency_id", "rent_accounts.tenancy_id"]
        ),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    tenancy_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    kind: Mapped[str] = mapped_column(Text)
    amount_pence: Mapped[int] = mapped_column(BigInteger)
    effective_on: Mapped[date] = mapped_column(Date)
    method: Mapped[str | None] = mapped_column(Text)
    reference: Mapped[str] = mapped_column(Text, server_default="")
    note: Mapped[str] = mapped_column(Text, server_default="")
    receipt_number: Mapped[int | None] = mapped_column(Integer)
    request_key: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    reversed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reversed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    reversal_reason: Mapped[str] = mapped_column(Text, server_default="")
    purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RentReminderSettings(Base):
    """Reminder settings of one workspace (spec 6b). No row: off, with the default timings."""

    __tablename__ = "rent_reminder_settings"
    agency_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agencies.id"), primary_key=True
    )
    enabled: Mapped[bool] = mapped_column(Boolean, server_default="false")
    before_days: Mapped[int] = mapped_column(SmallInteger, server_default=str(DEFAULT_BEFORE_DAYS))
    after_days: Mapped[int] = mapped_column(SmallInteger, server_default=str(DEFAULT_AFTER_DAYS))
    final_days: Mapped[int] = mapped_column(SmallInteger, server_default=str(DEFAULT_FINAL_DAYS))
    # The London date reminders were last turned on: charges due before it get none.
    enabled_on: Mapped[date | None] = mapped_column(Date)
    updated_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class RentReminder(Base):
    """One reminder (or the managing side's alert) for one charge: at most one per kind."""

    __tablename__ = "rent_reminders"
    __table_args__ = (
        ForeignKeyConstraint(
            ["agency_id", "entry_id"], ["rent_entries.agency_id", "rent_entries.id"]
        ),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("agencies.id"))
    entry_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    kind: Mapped[str] = mapped_column(Text)
    recipients: Mapped[int] = mapped_column(SmallInteger)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TenancyDeposit(Base):
    """The deposit record of one tenancy (spec 6.1). A record only: it never changes the rent
    ledger. Edited by the managing side; frozen once the retention purge blanks it."""

    __tablename__ = "tenancy_deposits"
    __table_args__ = (
        ForeignKeyConstraint(["agency_id", "tenancy_id"], ["tenancies.agency_id", "tenancies.id"]),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("agencies.id"))
    tenancy_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), unique=True)
    amount_pence: Mapped[int] = mapped_column(BigInteger)
    received_on: Mapped[date] = mapped_column(Date)
    held_by: Mapped[str] = mapped_column(Text)
    scheme_name: Mapped[str] = mapped_column(Text, server_default="")
    reference: Mapped[str] = mapped_column(Text, server_default="")
    protected_on: Mapped[date | None] = mapped_column(Date)
    information_given_on: Mapped[date | None] = mapped_column(Date)
    note: Mapped[str] = mapped_column(Text, server_default="")
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Sub-project 9 (D4): copied from the tenancy this one renews when the renewal started.
    carried_from_tenancy_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))


class RentDeduction(Base):
    """A deduction against a property's rent on landlord statements (spec 6.2): management
    fee, repair or other. Reversed, never edited; blanked by retention."""

    __tablename__ = "rent_deductions"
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
    dated_on: Mapped[date] = mapped_column(Date)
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
