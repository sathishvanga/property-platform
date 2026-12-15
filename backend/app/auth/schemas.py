from uuid import UUID

from pydantic import BaseModel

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
    new_memberships: list[NewMembershipOut]


class SwitchMembershipIn(BaseModel):
    membership_id: UUID


class LogoutOut(BaseModel):
    logout_url: str
