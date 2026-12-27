from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.listings.schemas import PresignedPostOut
from app.properties.schemas import Jurisdiction, TenancyStatus

AgreementStatus = Literal[
    "awaiting_agency_upload",
    "agency_draft_uploaded",
    "awaiting_tenant_signature",
    "signed_document_received",
    "under_agency_review",
    "correction_requested",
    "awaiting_other_signature",
    "completed",
    "cancelled",
]
DocumentType = Literal["tenancy_agreement", "addendum", "other"]
FileKind = Literal["unsigned", "signed", "executed"]
ScanStatus = Literal["pending", "clean", "infected", "failed"]
Party = Literal["tenant", "landlord", "other"]
SignerStatus = Literal["awaiting", "received", "accepted", "correction_requested"]
EventAction = Literal[
    "upload_unsigned",
    "landlord_approve",
    "release",
    "download",
    "upload_signed",
    "start_review",
    "accept",
    "request_correction",
    "upload_other_signature",
    "complete",
    "cancel",
    "upload_executed",
]
MAX_OTHER_PARTIES = 5


class Reason(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    reason: str = Field(min_length=1, max_length=500)


class CorrectionIn(Reason):
    pass


class CancelIn(Reason):
    pass


class PresignIn(BaseModel):
    kind: FileKind
    signer_id: UUID | None = None


class PresignOut(BaseModel):
    upload_id: UUID
    upload: PresignedPostOut
    max_bytes: int


class ConfirmIn(BaseModel):
    """Confirm an upload. Unsigned versions carry the agreement details and the responsibility
    confirmation; signed copies name their signer (and a reason when sent on someone's behalf)."""

    model_config = ConfigDict(str_strip_whitespace=True)
    upload_id: UUID
    kind: FileKind
    filename: str = Field(min_length=1, max_length=255)
    signer_id: UUID | None = None
    on_behalf_reason: str | None = Field(None, min_length=1, max_length=500)
    title: str | None = Field(None, min_length=1, max_length=200)
    document_type: DocumentType | None = None
    jurisdiction: Jurisdiction | None = None
    version_label: str | None = Field(None, min_length=1, max_length=50)
    signing_deadline: date | None = None
    responsibility_confirmed: bool = False


class ReleaseIn(BaseModel):
    """Who signs besides the tenants: landlords of the property and named other parties."""

    model_config = ConfigDict(str_strip_whitespace=True)
    landlord_user_ids: list[UUID] = Field(default_factory=list, max_length=10)
    other_parties: list[str] = Field(default_factory=list, max_length=MAX_OTHER_PARTIES)


class CompleteIn(BaseModel):
    executed_file_id: UUID


class DownloadOut(BaseModel):
    url: str
    expires_in: int


class AgreementSignerOut(BaseModel):
    id: UUID
    party: Party
    name: str
    has_account: bool
    is_me: bool
    status: SignerStatus
    correction_reason: str | None
    current_file_id: UUID | None
    accepted_at: datetime | None
    can_upload: bool
    can_accept: bool
    can_request_correction: bool


class AgreementFileOut(BaseModel):
    id: UUID
    kind: FileKind
    version_no: int
    version_label: str | None
    display_filename: str
    content_type: str
    size_bytes: int
    scan_status: ScanStatus
    created_at: datetime
    uploaded_by_name: str
    signer_id: UUID | None
    on_behalf: bool
    on_behalf_reason: str | None
    signed_against_file_id: UUID | None
    is_current: bool
    purged: bool
    can_download: bool


class AgreementEventOut(BaseModel):
    id: UUID
    action: EventAction
    actor_name: str | None
    file_id: UUID | None
    signer_id: UUID | None
    reason: str | None
    created_at: datetime


class LandlordChoiceOut(BaseModel):
    user_id: UUID
    name: str


class AgreementOut(BaseModel):
    id: UUID
    tenancy_id: UUID
    property_id: UUID
    property_address: str
    tenancy_status: TenancyStatus
    status: AgreementStatus
    title: str | None
    document_type: DocumentType | None
    jurisdiction: Jurisdiction
    signing_deadline: date | None
    landlord_approval_required: bool
    landlord_approved_at: datetime | None
    waiting_for_landlord: bool
    ready_to_release: bool  # nothing left to approve or check: it can be sent to the tenants
    file_rejected: bool  # the version waiting to be sent failed the security check
    released_at: datetime | None
    completed_at: datetime | None
    executed_file_id: UUID | None
    cancelled_at: datetime | None
    cancel_reason: str | None
    files_purged: bool
    created_at: datetime
    signers: list[AgreementSignerOut]
    files: list[AgreementFileOut]
    can_upload_unsigned: bool
    can_approve: bool
    can_release: bool
    can_start_review: bool
    can_complete: bool
    can_cancel: bool
    # Landlords of the property, offered as signers at release (managers only).
    landlord_choices: list[LandlordChoiceOut]


class AgreementListItem(BaseModel):
    id: UUID
    tenancy_id: UUID
    property_id: UUID
    property_address: str
    status: AgreementStatus
    title: str | None
    signing_deadline: date | None
    waiting_for_landlord: bool
    ready_to_release: bool  # nothing left to approve or check: it can be sent to the tenants
    file_rejected: bool
    action_needed: bool
    updated_at: datetime


class AgreementSummaryOut(BaseModel):
    awaiting_upload: int
    awaiting_approval: int
    ready_to_release: int
    awaiting_signature: int
    ready_for_review: int
    under_review: int
    awaiting_other_signature: int
