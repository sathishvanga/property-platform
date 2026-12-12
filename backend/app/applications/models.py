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
from sqlalchemy.dialects.postgresql import ARRAY, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.access.models import Base

APPLICATION_STATUSES = ("submitted", "under_review", "approved", "rejected", "withdrawn")
OPEN_APPLICATION_STATUSES = ("submitted", "under_review")
PERSON_KINDS = ("lead", "joint_applicant", "occupier")
EMPLOYMENT_STATUSES = ("employed", "self_employed", "student", "retired", "unemployed", "other")
CHECK_STATUSES = ("pending", "passed", "failed", "not_required")
MAX_PEOPLE_PER_APPLICATION = 10


class Application(Base):
    __tablename__ = "applications"
    __table_args__ = (
        ForeignKeyConstraint(
            ["agency_id", "listing_id", "property_id"],
            ["listings.agency_id", "listings.id", "listings.property_id"],
        ),
        ForeignKeyConstraint(
            ["agency_id", "property_id"], ["properties.agency_id", "properties.id"]
        ),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("agencies.id"))
    listing_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    property_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    lead_user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(Text, server_default="submitted")
    move_in_date: Mapped[date] = mapped_column(Date)
    children_count: Mapped[int] = mapped_column(SmallInteger, server_default="0")
    has_pets: Mapped[bool] = mapped_column(Boolean, server_default="false")
    pets_detail: Mapped[str | None] = mapped_column(Text)
    message: Mapped[str | None] = mapped_column(Text)
    decided_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_reason: Mapped[str | None] = mapped_column(Text)
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    erased_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ApplicationPerson(Base):
    __tablename__ = "application_people"
    __table_args__ = (
        ForeignKeyConstraint(
            ["agency_id", "application_id"], ["applications.agency_id", "applications.id"]
        ),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    application_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    kind: Mapped[str] = mapped_column(Text)
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    full_name: Mapped[str] = mapped_column(Text)
    email: Mapped[str | None] = mapped_column(Text)
    employment_status: Mapped[str | None] = mapped_column(Text)
    annual_income_pence: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CheckType(Base):
    """Global reference data (seeded by migration 0004, read-only to the app)."""

    __tablename__ = "check_types"
    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    key: Mapped[str] = mapped_column(Text, unique=True)
    name: Mapped[str] = mapped_column(Text)
    applies_to: Mapped[str] = mapped_column(Text)
    required_in: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default="{}")
    position: Mapped[int] = mapped_column(SmallInteger)


class ApplicationCheck(Base):
    __tablename__ = "application_checks"
    __table_args__ = (
        ForeignKeyConstraint(
            ["agency_id", "application_person_id"],
            ["application_people.agency_id", "application_people.id"],
        ),
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    application_person_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    check_type_id: Mapped[int] = mapped_column(
        SmallInteger, ForeignKey("check_types.id"), primary_key=True
    )
    status: Mapped[str] = mapped_column(Text, server_default="pending")
    checked_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    note: Mapped[str | None] = mapped_column(Text)
    follow_up_on: Mapped[date | None] = mapped_column(Date)
