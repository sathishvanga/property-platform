from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.listings.schemas import PresignedPostOut

ConversationKind = Literal["tenancy", "property"]
RoleLabel = Literal["Agent", "Owner", "Landlord", "Tenant"]
ScanStatus = Literal["pending", "clean", "infected", "failed"]
# `in_app_only`: an in-app entry and no email (the conversation was already unread for them,
# or they are agency staff not involved in it); the other values are email outcomes (D11).
DeliveryLineStatus = Literal["in_app_only", "sent", "failed", "skipped", "suppressed"]


class ConversationIn(BaseModel):
    """Lengths are checked by the service so the messages match the spec word for word. No
    attachments here: an upload needs the conversation's id, so files are added in the thread."""

    kind: ConversationKind
    tenancy_id: UUID | None = None
    property_id: UUID | None = None
    subject: str = Field(max_length=1000)
    body: str = Field(max_length=20000)


class MessageIn(BaseModel):
    body: str = Field(max_length=20000)
    # Confirmed attachments of this conversation; the service allows up to 5.
    attachment_ids: list[UUID] = Field(default_factory=list, max_length=50)


class AttachmentPresignIn(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    size_bytes: int = Field(ge=1)


class AttachmentPresignOut(BaseModel):
    attachment_id: UUID
    upload: PresignedPostOut
    max_bytes: int


class AttachmentDownloadOut(BaseModel):
    url: str
    expires_in: int


class AttachmentOut(BaseModel):
    id: UUID
    display_filename: str
    content_type: str
    size_bytes: int
    scan_status: ScanStatus


class SenderOut(BaseModel):
    name: str
    role_label: RoleLabel
    is_me: bool


class MessageOut(BaseModel):
    id: UUID
    sender: SenderOut
    body: str  # '' once blanked by retention
    blanked: bool
    attachments: list[AttachmentOut]
    created_at: datetime


class ConversationListItem(BaseModel):
    id: UUID
    kind: ConversationKind
    subject: str
    property_id: UUID
    tenancy_id: UUID | None
    address: str
    last_message_at: datetime
    last_sender_role: RoleLabel | None
    unread_count: int
    writable: bool


class ConversationOut(ConversationListItem):
    # Who can read it, e.g. "Tenants of this tenancy and the agency" (spec section 7).
    participants_summary: str
    can_send: bool
    # Why it is read-only, e.g. "This conversation is closed because the tenancy has ended".
    closed_reason: str | None
    created_at: datetime


class DeliveryLineOut(BaseModel):
    """One recipient of one message, for the managing side (D11): never an address."""

    recipient_role: RoleLabel
    recipient_name: str
    channel: Literal["in_app", "email"]
    status: DeliveryLineStatus
    at: datetime
