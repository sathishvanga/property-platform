from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

NotificationCategory = Literal[
    "agreements", "messages", "issues", "complaints", "inspections", "rent", "tenancy", "lettings"
]
DeliveryStatus = Literal["sent", "failed", "skipped", "suppressed"]


class NotificationOut(BaseModel):
    """An in-app entry. `title` and `link` are composed when read (spec D14); `link` is None
    when the target no longer exists."""

    id: UUID
    type: str
    category: NotificationCategory
    target_type: Literal[
        "agreement",
        "conversation",
        "issue",
        "complaint",
        "inspection",
        "inspection_summary",
        "rent",
        "tenancy",
        "application",
        "viewing",
    ]
    target_id: UUID
    title: str
    link: str | None
    read_at: datetime | None
    created_at: datetime


class NotificationSummaryOut(BaseModel):
    unread: int
    unread_messages: int


class PreferenceIn(BaseModel):
    # A plain string so an unknown category gets the spec's own message (section 7).
    category: str = Field(max_length=40)
    email_enabled: bool


class PreferencesIn(BaseModel):
    categories: list[PreferenceIn] = Field(max_length=20)


class PreferenceOut(BaseModel):
    category: NotificationCategory
    email_enabled: bool


class PreferencesOut(BaseModel):
    categories: list[PreferenceOut]


class DeliveryOut(BaseModel):
    """One email attempt for the caller (spec D11): never an address, subject or body."""

    id: UUID
    type: str
    channel: Literal["email"]
    status: DeliveryStatus
    created_at: datetime
