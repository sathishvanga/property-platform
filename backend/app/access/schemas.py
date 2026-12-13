from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field

# Roles an admin may invite. owner_landlord and applicant are never invited.
RoleKey = Literal["agency_admin", "agency_staff", "landlord", "tenant"]
AgencyKind = Literal["agency", "self_managed"]


class InviteIn(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=1, max_length=200)
    role: RoleKey


class MemberOut(BaseModel):
    membership_id: UUID
    user_id: UUID
    email: str
    full_name: str
    role: str
    status: str
    created_at: datetime


class AuditOut(BaseModel):
    id: int
    actor_user_id: UUID | None
    action: str
    target_type: str | None
    target_id: str | None
    outcome: str
    created_at: datetime
