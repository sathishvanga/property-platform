from datetime import datetime
from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field, model_validator

# Roles an admin may invite. owner_landlord and applicant are never invited.
RoleKey = Literal["agency_admin", "agency_staff", "landlord", "tenant"]
AgencyKind = Literal["agency", "self_managed"]


# What People shows for a row (spec 12, section 5.3).
InviteState = Literal["not_invited", "invited", "invite_expired", "active", "removed"]


class InviteIn(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=1, max_length=200)
    role: RoleKey
    # False adds a landlord with no email; "Send invite" later starts the 7 days (spec 12, D24).
    send_invite: bool = True

    @model_validator(mode="after")
    def _only_landlords_without_invite(self) -> Self:
        if not self.send_invite and self.role != "landlord":
            raise ValueError("Only a landlord can be added without an invite")
        return self


class MemberOut(BaseModel):
    membership_id: UUID
    user_id: UUID
    email: str
    full_name: str
    role: str
    status: str
    created_at: datetime
    state: InviteState = "active"
    invited_at: datetime | None = None
    invite_expires_at: datetime | None = None


class InvitedMemberOut(MemberOut):
    """The answer to an invite or a restore. `email_sent` is true only when an invite email
    really went to the person in this call: false for a person added without an invite, for
    someone who already has the access, for the same invite asked for again inside the gap
    between two sends, and when the platform's email could not be handed to the sender."""

    email_sent: bool


class InviteSentOut(BaseModel):
    """The answer to a resend: whether the new invite email really went."""

    email_sent: bool


class RoleChangeIn(BaseModel):
    role: Literal["agency_admin", "agency_staff"]


class LeaveIn(BaseModel):
    # The workspace the page shows as open. Leave acts on the session's open workspace and
    # refuses when the two differ (the person switched in another tab).
    workspace_id: UUID


PeopleGroup = Literal["team", "landlords", "tenants"]


class ResendPendingIn(BaseModel):
    group: PeopleGroup


class ResendPendingOut(BaseModel):
    sent: int
    skipped: int  # sent to inside the last 10 minutes
    failed: int  # the daily cap was reached or the email could not be sent


class AuditOut(BaseModel):
    id: int
    actor_user_id: UUID | None
    action: str
    target_type: str | None
    target_id: str | None
    outcome: str
    created_at: datetime
