from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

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


class EraseIn(BaseModel):
    confirm_name: str = Field(min_length=1, max_length=200)
