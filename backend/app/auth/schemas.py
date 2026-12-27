from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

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


class PendingInviteOut(BaseModel):
    """An invite the signed-in person has been sent and that has not run out (spec 12, D21).
    One into a suspended workspace is listed too, and cannot be accepted until the workspace
    is reinstated (D45)."""

    membership_id: UUID
    agency_name: str
    agency_kind: AgencyKind
    role: str
    invited_at: datetime
    expires_at: datetime
    agency_status: Literal["active", "suspended"] = "active"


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
    # The public site's address, for links to its pages; null when it is the app's own host.
    public_site_url: str | None = None
    # Invites waiting for the person to press Accept (spec 12, D21).
    pending_invites: list[PendingInviteOut] = []


class ProfileIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    full_name: str = Field(min_length=1, max_length=120)


class SwitchMembershipIn(BaseModel):
    membership_id: UUID


class AcceptInvitesIn(BaseModel):
    """Which invite to accept. With no body, or no id, every waiting invite is accepted."""

    membership_id: UUID | None = None


class LogoutOut(BaseModel):
    logout_url: str
