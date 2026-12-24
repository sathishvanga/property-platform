"""What the operator console shows of a workspace (spec 12, D31): the public names, counts,
the details the workspace states about itself and the people who run it. Never a tenancy,
a tenant, a landlord, an address of a property, rent, a message or a document."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, EmailStr, field_validator

from app.access.schemas import InviteState
from app.marketplace.schemas import NotPublic
from app.workspaces.names import check_name
from app.workspaces.schemas import WorkspaceDetailsOut


def _reason(value: str) -> str:
    reason = value.strip()
    if len(reason) < 10:
        raise ValueError("Give a reason of at least 10 characters")
    if len(reason) > 500:
        raise ValueError("Enter up to 500 characters")
    return reason


Reason = Annotated[str, AfterValidator(_reason)]
WorkspaceKind = Literal["agency", "self_managed"]
WorkspaceStatus = Literal["active", "suspended"]
AdvertisingStatus = Literal["waiting", "approved", "refused"]


class StatusCounts(BaseModel):
    active: int
    suspended: int


class OverviewOut(BaseModel):
    agencies: StatusCounts
    landlords: StatusCounts
    waiting_to_advertise: int
    open_report_listings: int
    new_7_days: int
    new_30_days: int


class OperatorWorkspaceRowOut(BaseModel):
    id: UUID
    name: str
    public_label: str
    owner_name: str | None  # self-managed workspaces: the owner's name
    kind: WorkspaceKind
    status: WorkspaceStatus
    advertising_status: AdvertisingStatus
    created_at: datetime
    admins: int  # active admins, or the owner
    staff: int
    properties: int
    active_tenancies: int
    live_listings: int
    last_team_sign_in: datetime | None


class OperatorWorkspacesOut(BaseModel):
    items: list[OperatorWorkspaceRowOut]
    page: int
    total: int
    total_pages: int


class OperatorPersonOut(BaseModel):
    """An admin or the owner of the workspace: the people responsible for it."""

    user_id: UUID
    full_name: str  # empty when the person's data was erased
    email: str
    role: str
    state: InviteState


class OperatorListingRefOut(BaseModel):
    slug: str
    headline: str
    town: str
    hidden: bool  # taken down by an operator
    not_public: NotPublic | None  # why the public cannot see it; null when they can


class OperatorHistoryOut(BaseModel):
    id: UUID
    action: str
    reason: str
    operator_name: str
    created_at: datetime


class OperatorWorkspaceOut(OperatorWorkspaceRowOut, WorkspaceDetailsOut):
    same_name_workspaces: int
    people: list[OperatorPersonOut]
    listings: list[OperatorListingRefOut]
    history: list[OperatorHistoryOut]


class OperatorActionOut(BaseModel):
    workspace: OperatorWorkspaceOut
    emails_sent: int
    emails_failed: int
    # For "Invite an admin" and "Create an agency": whether the invite email really went to
    # the new admin. Null for every other action, and for a staff member who was made an
    # admin at once (nobody was invited).
    invite_email_sent: bool | None = None


class OperatorReasonIn(BaseModel):
    """The spec calls this `ReasonIn`; other modules already have a class of that name, and
    two classes with one name get long generated names in the API description."""

    model_config = ConfigDict(extra="forbid")
    reason: Reason


class AdvertisingIn(OperatorReasonIn):
    decision: Literal["approve", "refuse"]
    # For an approval: the name on listings the operator was shown. Required then.
    public_label: str | None = None


def _person_name(value: str) -> str:
    name = value.strip()
    if not 1 <= len(name) <= 200:
        raise ValueError("Enter a name of up to 200 characters")
    return name


PersonName = Annotated[str, AfterValidator(_person_name)]


class AdminInviteIn(OperatorReasonIn):
    email: EmailStr
    full_name: PersonName


class OperatorAgencyIn(OperatorReasonIn):
    name: str
    public_label: str
    admin_email: EmailStr
    admin_full_name: PersonName

    @field_validator("name")
    @classmethod
    def _check_name(cls, v: str) -> str:
        return check_name(v, minimum=2, maximum=120)

    @field_validator("public_label")
    @classmethod
    def _check_label(cls, v: str) -> str:
        return check_name(v, minimum=2, maximum=80)


class OperatorOut(BaseModel):
    user_id: UUID
    full_name: str
    email: str
    granted_at: datetime
    granted_by: str  # an operator's name, or "Command line"
    is_you: bool


class OperatorAddIn(OperatorReasonIn):
    email: EmailStr


class OperatorActivityItemOut(BaseModel):
    id: int
    at: datetime
    action: str
    operator_name: str | None  # null: done from the command line
    target_type: Literal["workspace", "listing", "user", "membership"] | None
    # What the operator API knows the target by: a workspace's or user's id, a listing's slug.
    target_id: str | None
    target_label: str | None
    reason: str | None


class OperatorActivityOut(BaseModel):
    """The spec's `ActivityOut`, renamed: the activity feed already has an `ActivityOut`."""

    items: list[OperatorActivityItemOut]
    page: int
    total: int
    total_pages: int


class AccountLookupIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: EmailStr


class AccountMembershipOut(BaseModel):
    membership_id: UUID
    workspace_id: UUID
    workspace_name: str
    workspace_kind: WorkspaceKind
    workspace_status: WorkspaceStatus
    role: str
    state: InviteState
    invited_at: datetime | None
    invite_expires_at: datetime | None
    since: datetime
    can_resend: bool


class AccountOut(BaseModel):
    """Only what answers "why can this person not get in" (spec 12, D38)."""

    found: bool
    user_id: UUID | None = None
    full_name: str | None = None
    last_sign_in_at: datetime | None = None
    erased: bool = False
    memberships: list[AccountMembershipOut] = []
