from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

ConversationKind = Literal["tenancy", "property"]
RoleLabel = Literal["Agent", "Owner", "Landlord", "Tenant"]
ScanStatus = Literal["pending", "clean", "infected", "failed"]


class ConversationIn(BaseModel):
    """Lengths are checked by the service so the messages match the spec word for word."""

    kind: ConversationKind
    tenancy_id: UUID | None = None
    property_id: UUID | None = None
    subject: str = Field(max_length=1000)
    body: str = Field(max_length=20000)


class MessageIn(BaseModel):
    body: str = Field(max_length=20000)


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
