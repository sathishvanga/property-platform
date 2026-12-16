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
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.access.models import Base

AGREEMENT_STATUSES = (
    "awaiting_agency_upload",
    "agency_draft_uploaded",
    "awaiting_tenant_signature",
    "signed_document_received",
    "under_agency_review",
    "correction_requested",
    "awaiting_other_signature",
    "completed",
    "cancelled",
)
CLOSED_STATUSES = ("completed", "cancelled")
# Statuses after release and before the end: signers exist and can upload.
RELEASED_STATUSES = (
    "awaiting_tenant_signature",
    "signed_document_received",
    "under_agency_review",
    "correction_requested",
    "awaiting_other_signature",
)
DOCUMENT_TYPES = ("tenancy_agreement", "addendum", "other")
FILE_KINDS = ("unsigned", "signed", "executed")
SCAN_STATUSES = ("pending", "clean", "infected", "failed")
PARTIES = ("tenant", "landlord", "other")
SIGNER_STATUSES = ("awaiting", "received", "accepted", "correction_requested")


class Agreement(Base):
    __tablename__ = "agreements"
    __table_args__ = (
        ForeignKeyConstraint(["agency_id", "tenancy_id"], ["tenancies.agency_id", "tenancies.id"]),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("agencies.id"))
    tenancy_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    status: Mapped[str] = mapped_column(Text, server_default="awaiting_agency_upload")
    title: Mapped[str | None] = mapped_column(Text)
    document_type: Mapped[str | None] = mapped_column(Text)
    jurisdiction: Mapped[str] = mapped_column(Text)
    signing_deadline: Mapped[date | None] = mapped_column(Date)
    landlord_approval_required: Mapped[bool] = mapped_column(Boolean)
    landlord_approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    landlord_approved_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    responsibility_confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    responsibility_confirmed_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    released_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    executed_file_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    cancel_reason: Mapped[str | None] = mapped_column(Text)
    files_purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AgreementSigner(Base):
    __tablename__ = "agreement_signers"
    __table_args__ = (
        ForeignKeyConstraint(
            ["agency_id", "agreement_id"], ["agreements.agency_id", "agreements.id"]
        ),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    agreement_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    party: Mapped[str] = mapped_column(Text)
    tenancy_tenant_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    label: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="awaiting")
    current_file_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    correction_reason: Mapped[str | None] = mapped_column(Text)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    accepted_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AgreementFile(Base):
    __tablename__ = "agreement_files"
    __table_args__ = (
        ForeignKeyConstraint(
            ["agency_id", "agreement_id"], ["agreements.agency_id", "agreements.id"]
        ),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    agreement_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    kind: Mapped[str] = mapped_column(Text)
    version_no: Mapped[int] = mapped_column(Integer)
    version_label: Mapped[str | None] = mapped_column(Text)
    supersedes_file_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    signed_against_file_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    signer_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    uploaded_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    uploaded_on_behalf_of_signer_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    on_behalf_reason: Mapped[str | None] = mapped_column(Text)
    object_key: Mapped[str] = mapped_column(Text)
    display_filename: Mapped[str] = mapped_column(Text)
    content_type: Mapped[str] = mapped_column(Text)
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(Text)
    scan_status: Mapped[str] = mapped_column(Text, server_default="pending")
    purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AgreementEvent(Base):
    __tablename__ = "agreement_events"
    __table_args__ = (
        ForeignKeyConstraint(
            ["agency_id", "agreement_id"], ["agreements.agency_id", "agreements.id"]
        ),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    agreement_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    action: Mapped[str] = mapped_column(Text)
    file_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    signer_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class NotificationLog(Base):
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
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
