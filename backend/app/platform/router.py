"""Operator API for workspaces (spec 12, section 8.3). Mounted under the same prefix as the
marketplace operator routes."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request

from app.access.schemas import InviteSentOut
from app.core.errors import field_error
from app.core.ratelimit import rate_limit
from app.marketplace.operators import OperatorCtx, require_operator
from app.platform import service
from app.platform.schemas import (
    AccountLookupIn,
    AccountOut,
    AdminInviteIn,
    AdvertisingIn,
    AdvertisingStatus,
    OperatorActionOut,
    OperatorActivityOut,
    OperatorAddIn,
    OperatorAgencyIn,
    OperatorOut,
    OperatorReasonIn,
    OperatorWorkspaceOut,
    OperatorWorkspacesOut,
    OverviewOut,
    WorkspaceKind,
    WorkspaceStatus,
)

router = APIRouter(prefix="/api/v1/operator", tags=["operator"])
_view = require_operator("platform.workspaces.view")
_manage = require_operator("platform.workspaces.manage")
_operators = require_operator("platform.operators.manage")
_activity = require_operator("platform.activity.view")
_accounts = require_operator("platform.accounts.lookup")
# Every operator write (spec 12, section 12).
write_limit = [Depends(rate_limit("auth", "rate_limit_auth_per_minute"))]
CREATED_DAYS = (7, 30)


@router.get("/overview", response_model=OverviewOut)
async def get_overview(ctx: OperatorCtx = Depends(_view)) -> OverviewOut:
    return await service.overview(ctx)


@router.get("/workspaces", response_model=OperatorWorkspacesOut)
async def list_workspaces(
    q: Annotated[str | None, Query(max_length=320)] = None,
    kind: WorkspaceKind | None = None,
    status: WorkspaceStatus | None = None,
    advertising: AdvertisingStatus | None = None,
    created_days: int | None = None,
    page: Annotated[int, Query(ge=1, le=10_000)] = 1,
    ctx: OperatorCtx = Depends(_view),
) -> OperatorWorkspacesOut:
    q = q.strip().lower() if q else None
    if q is not None and len(q) < 2:
        raise field_error("query", "q", msg="Type at least 2 characters to search")
    if created_days is not None and created_days not in CREATED_DAYS:
        raise field_error("query", "created_days", msg="Choose 7 or 30 days")
    return await service.workspaces(
        ctx,
        q=q,
        kind=kind,
        status=status,
        advertising=advertising,
        created_days=created_days,
        page=page,
    )


@router.get("/workspaces/{workspace_id}", response_model=OperatorWorkspaceOut)
async def get_workspace(
    workspace_id: UUID, request: Request, ctx: OperatorCtx = Depends(_view)
) -> OperatorWorkspaceOut:
    return await service.workspace(ctx, workspace_id, request.app.state.settings.invite_valid_days)


async def _act(
    request: Request,
    ctx: OperatorCtx,
    workspace_id: UUID,
    action: str,
    reason: str,
    label: str | None = None,
) -> OperatorActionOut:
    return await service.workspace_action(
        ctx,
        request.app.state.email,
        request.app.state.settings,
        workspace_id,
        action=action,
        reason=reason,
        label=label,
    )


@router.post(
    "/workspaces/{workspace_id}/advertising",
    response_model=OperatorActionOut,
    dependencies=write_limit,
)
async def decide_advertising(
    workspace_id: UUID, body: AdvertisingIn, request: Request, ctx: OperatorCtx = Depends(_manage)
) -> OperatorActionOut:
    if body.decision == "approve" and not body.public_label:
        raise field_error("body", "public_label", msg="Send the name you were shown")
    label = body.public_label if body.decision == "approve" else None
    return await _act(request, ctx, workspace_id, body.decision, body.reason, label)


@router.post(
    "/workspaces/{workspace_id}/suspend", response_model=OperatorActionOut, dependencies=write_limit
)
async def suspend(
    workspace_id: UUID,
    body: OperatorReasonIn,
    request: Request,
    ctx: OperatorCtx = Depends(_manage),
) -> OperatorActionOut:
    return await _act(request, ctx, workspace_id, "suspend", body.reason)


@router.post(
    "/workspaces/{workspace_id}/reinstate",
    response_model=OperatorActionOut,
    dependencies=write_limit,
)
async def reinstate(
    workspace_id: UUID,
    body: OperatorReasonIn,
    request: Request,
    ctx: OperatorCtx = Depends(_manage),
) -> OperatorActionOut:
    return await _act(request, ctx, workspace_id, "reinstate", body.reason)


@router.post(
    "/workspaces", response_model=OperatorActionOut, status_code=201, dependencies=write_limit
)
async def create_agency(
    body: OperatorAgencyIn, request: Request, ctx: OperatorCtx = Depends(_manage)
) -> OperatorActionOut:
    return await service.create_agency(
        ctx,
        request.app.state.idp,
        request.app.state.email,
        request.app.state.settings,
        name=body.name,
        public_label=body.public_label,
        admin_email=str(body.admin_email),
        admin_full_name=body.admin_full_name,
        reason=body.reason,
    )


@router.post(
    "/workspaces/{workspace_id}/admins", response_model=OperatorActionOut, dependencies=write_limit
)
async def add_admin(
    workspace_id: UUID, body: AdminInviteIn, request: Request, ctx: OperatorCtx = Depends(_manage)
) -> OperatorActionOut:
    return await service.add_admin(
        ctx,
        request.app.state.idp,
        request.app.state.email,
        request.app.state.settings,
        workspace_id,
        email=str(body.email),
        full_name=body.full_name,
        reason=body.reason,
    )


@router.get("/operators", response_model=list[OperatorOut])
async def list_operators(ctx: OperatorCtx = Depends(_operators)) -> list[OperatorOut]:
    return await service.list_operators(ctx)


@router.post(
    "/operators", response_model=list[OperatorOut], status_code=201, dependencies=write_limit
)
async def add_operator(
    body: OperatorAddIn, request: Request, ctx: OperatorCtx = Depends(_operators)
) -> list[OperatorOut]:
    return await service.add_operator(
        ctx,
        request.app.state.email,
        request.app.state.settings,
        email=str(body.email),
        reason=body.reason,
    )


@router.post(
    "/operators/{user_id}/remove", response_model=list[OperatorOut], dependencies=write_limit
)
async def remove_operator(
    user_id: UUID, body: OperatorReasonIn, request: Request, ctx: OperatorCtx = Depends(_operators)
) -> list[OperatorOut]:
    return await service.remove_operator(
        ctx, request.app.state.email, request.app.state.settings, user_id, reason=body.reason
    )


@router.get("/activity", response_model=OperatorActivityOut)
async def get_activity(
    action: str | None = None,
    operator: UUID | None = None,
    page: Annotated[int, Query(ge=1, le=10_000)] = 1,
    ctx: OperatorCtx = Depends(_activity),
) -> OperatorActivityOut:
    if action is not None and action not in service.ACTIVITY_ACTIONS:
        raise field_error("query", "action", msg="Choose an action from the list")
    return await service.activity(ctx, action=action, operator=operator, page=page)


@router.post(
    "/accounts/lookup",
    response_model=AccountOut,
    dependencies=[Depends(rate_limit("account-lookup", "rate_limit_account_lookup_per_minute"))],
)
async def lookup_account(
    body: AccountLookupIn, request: Request, ctx: OperatorCtx = Depends(_accounts)
) -> AccountOut:
    """The email travels in the body, never in the address, so it reaches no access log."""
    return await service.lookup_account(
        ctx, str(body.email), request.app.state.settings.invite_valid_days
    )


@router.post(
    "/memberships/{membership_id}/resend-invite",
    response_model=InviteSentOut,
    dependencies=write_limit,
)
async def resend_invite(
    membership_id: UUID, request: Request, ctx: OperatorCtx = Depends(_accounts)
) -> InviteSentOut:
    sent = await service.resend_invite(
        ctx,
        request.app.state.idp,
        request.app.state.email,
        request.app.state.settings,
        membership_id,
    )
    return InviteSentOut(email_sent=sent)
