from uuid import UUID

from pydantic import BaseModel, Field

from app.access.schemas import AgencyKind


class UserOut(BaseModel):
    id: UUID
    email: str
    full_name: str


class MembershipOut(BaseModel):
    id: UUID
    agency_id: UUID
    agency_name: str
    agency_kind: AgencyKind
    role: str


class NewMembershipOut(BaseModel):
    id: UUID
    agency_name: str
    agency_kind: AgencyKind
    role: str


class MeOut(BaseModel):
    user: UserOut
    memberships: list[MembershipOut]
    active_membership_id: UUID | None
    permissions: list[str]
    csrf_token: str | None
    mfa_setup_required: bool
    new_memberships: list[NewMembershipOut]


class SwitchMembershipIn(BaseModel):
    membership_id: UUID


class LogoutOut(BaseModel):
    logout_url: str


class MfaSetupOut(BaseModel):
    secret: str
    otpauth_uri: str


class MfaVerifyIn(BaseModel):
    code: str = Field(pattern=r"^\d{6}$")


class MfaVerifyOut(BaseModel):
    relogin_required: bool
