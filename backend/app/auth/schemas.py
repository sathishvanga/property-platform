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
    agency_status: str = "active"  # "active" | "suspended"
    advertising_status: str = "approved"  # "waiting" | "approved" | "refused"


class NewMembershipOut(BaseModel):
    id: UUID
    agency_name: str
    agency_kind: AgencyKind
    role: str


class MeOut(BaseModel):
    user: UserOut
    memberships: list[MembershipOut]
    active_membership_id: UUID | None
    # The session had a role that is no longer active. False for a session that never had one.
    role_lost: bool
    permissions: list[str]
    csrf_token: str | None
    new_memberships: list[NewMembershipOut]
    # Platform operator permissions (spec 2026-12-16, 7.2); empty for everyone else.
    operator_permissions: list[str]
    # Where "contact support" points (spec 12, D42); null when the platform has not set one.
    support_email: str | None = None


class SwitchMembershipIn(BaseModel):
    membership_id: UUID


class LogoutOut(BaseModel):
    logout_url: str
