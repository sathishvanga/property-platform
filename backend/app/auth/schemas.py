from uuid import UUID

from pydantic import BaseModel


class UserOut(BaseModel):
    id: UUID
    email: str
    full_name: str


class MembershipOut(BaseModel):
    id: UUID
    agency_id: UUID
    agency_name: str
    role: str


class MeOut(BaseModel):
    user: UserOut
    memberships: list[MembershipOut]
    active_membership_id: UUID | None
    permissions: list[str]
    csrf_token: str | None
    mfa_setup_required: bool


class SwitchMembershipIn(BaseModel):
    membership_id: UUID


class LogoutOut(BaseModel):
    logout_url: str
