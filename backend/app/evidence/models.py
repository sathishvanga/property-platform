import uuid
from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, ForeignKeyConstraint, Integer, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.access.models import Base

# Record types evidence can belong to (spec 8a D18, 8b D15).
SUBJECT_TYPES = ("issue", "complaint", "inspection", "deposit")  # deposit: spec 6c, 6.1
STORED_TYPES = ("application/pdf", "image/jpeg", "image/png")
SCAN_STATUSES = ("pending", "clean", "infected", "failed")
MAX_PER_ENTRY = 5
MAX_PER_RECORD = 50


class EvidenceFile(Base):
    """A confirmed, cleaned and stored evidence file (spec 5.6). Staged until linked to a
    record (and, for files added with an update, to that update)."""

    __tablename__ = "evidence_files"
    __table_args__ = (
        ForeignKeyConstraint(
            ["agency_id", "property_id"], ["properties.agency_id", "properties.id"]
        ),
        ForeignKeyConstraint(["agency_id", "tenancy_id"], ["tenancies.agency_id", "tenancies.id"]),
        ForeignKeyConstraint(["agency_id", "issue_id"], ["issues.agency_id", "issues.id"]),
        ForeignKeyConstraint(
            ["agency_id", "complaint_id"], ["complaints.agency_id", "complaints.id"]
        ),
        ForeignKeyConstraint(
            ["agency_id", "issue_update_id"], ["issue_updates.agency_id", "issue_updates.id"]
        ),
        ForeignKeyConstraint(
            ["agency_id", "complaint_update_id"],
            ["complaint_updates.agency_id", "complaint_updates.id"],
        ),
        ForeignKeyConstraint(
            ["agency_id", "inspection_id"], ["inspections.agency_id", "inspections.id"]
        ),
        ForeignKeyConstraint(
            ["agency_id", "deposit_id"], ["tenancy_deposits.agency_id", "tenancy_deposits.id"]
        ),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    subject_type: Mapped[str] = mapped_column(Text)
    property_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    tenancy_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    issue_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    complaint_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    issue_update_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    complaint_update_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    inspection_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    deposit_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    uploaded_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    object_key: Mapped[str] = mapped_column(Text, unique=True)
    thumb_key: Mapped[str | None] = mapped_column(Text, unique=True)
    display_filename: Mapped[str] = mapped_column(Text)
    content_type: Mapped[str] = mapped_column(Text)
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(Text)
    scan_status: Mapped[str] = mapped_column(Text, server_default="pending")
    purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The device capture time of an inspection photo, read before cleaning (spec 8b, D15).
    captured_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
