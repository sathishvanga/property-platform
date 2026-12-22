"""What the operator console shows of a workspace (spec 12, D31): the public names, counts,
the details the workspace states about itself and the people who run it. Never a tenancy,
a tenant, a landlord, an address of a property, rent, a message or a document."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict

from app.access.schemas import InviteState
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


class ReasonIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: Reason


class AdvertisingIn(ReasonIn):
    decision: Literal["approve", "refuse"]
    # For an approval: the name on listings the operator was shown. Required then.
    public_label: str | None = None
