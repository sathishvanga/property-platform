from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.access.schemas import InviteState
from app.applications.schemas import ApplicationStatus
from app.properties.schemas import MembershipStatusOut, TenancyStatus

EraseBlocker = Literal[
    "active_tenancy",
    "open_application",
    "open_viewing",
    "open_agreement",
    "other_agency",
    "staff_member",
    "already_erased",
    "owns_workspace_properties",
    "open_complaint",
    "platform_operator",
]


class PersonMembershipOut(BaseModel):
    role_key: str
    status: MembershipStatusOut


class PersonTenancyOut(BaseModel):
    id: UUID
    property_address: str
    status: TenancyStatus


class PersonApplicationOut(BaseModel):
    id: UUID
    property_address: str
    status: ApplicationStatus


class AccessOut(BaseModel):
    """One role the person holds, or held, in this workspace (spec 12, D28)."""

    membership_id: UUID
    role: str
    state: InviteState
    invited_at: datetime | None
    invite_expires_at: datetime | None
    since: datetime  # when the current state began


class AccessEventOut(BaseModel):
    at: datetime
    action: str  # e.g. "member.invite" (see `access_history`); the app turns it into words
    role: str | None = None  # for "member.role_change": the role the person was given
    by_name: str  # empty when the person who did it has been erased


class PersonOut(BaseModel):
    """A person as this agency knows them. Never shows other agencies' data."""

    user_id: UUID
    full_name: str
    email: str | None
    phone: str | None
    erased: bool
    memberships: list[PersonMembershipOut]
    tenancies: list[PersonTenancyOut]
    applications: list[PersonApplicationOut]
    can_erase: bool
    erase_blockers: list[EraseBlocker]
    # What the erase dialog asks the admin to type: the name, or the email when it is blank.
    erase_confirm_with: Literal["full_name", "email"]
    # Data that erasure keeps, in plain words, e.g. "A signed agreement must be kept until
    # 1 March 2033" (agreements spec section 8). None when nothing is kept.
    erase_notice: str | None
    # Every role in this workspace with its invite state, and what happened to them (D28).
    access: list[AccessOut] = []
    history: list[AccessEventOut] = []


class PeopleRowOut(BaseModel):
    membership_id: UUID
    user_id: UUID
    full_name: str  # empty when the person's data was erased
    email: str
    role: str
    state: InviteState
    invited_at: datetime | None
    invite_expires_at: datetime | None
    since: datetime  # when the current state began
    properties: int  # landlords: properties they are a landlord of
    tenancies: int  # tenants: tenancies they are on
    is_you: bool


class PeoplePageOut(BaseModel):
    items: list[PeopleRowOut]
    page: int
    total: int
    total_pages: int
    pending: int  # people in this group who are Invited or Invite expired


class EraseIn(BaseModel):
    confirm_name: str = Field(min_length=1, max_length=200)
