"""Operator API for workspaces (spec 12, section 8.3). Mounted under the same prefix as the
marketplace operator routes."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request

from app.core.errors import field_error
from app.core.ratelimit import rate_limit
from app.marketplace.operators import OperatorCtx, require_operator
from app.platform import service
from app.platform.schemas import (
    AdvertisingIn,
    AdvertisingStatus,
    OperatorActionOut,
    OperatorWorkspaceOut,
    OperatorWorkspacesOut,
    OverviewOut,
    ReasonIn,
    WorkspaceKind,
    WorkspaceStatus,
)

router = APIRouter(prefix="/api/v1/operator", tags=["operator"])
_view = require_operator("platform.workspaces.view")
_manage = require_operator("platform.workspaces.manage")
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
    workspace_id: UUID, body: ReasonIn, request: Request, ctx: OperatorCtx = Depends(_manage)
) -> OperatorActionOut:
    return await _act(request, ctx, workspace_id, "suspend", body.reason)


@router.post(
    "/workspaces/{workspace_id}/reinstate",
    response_model=OperatorActionOut,
    dependencies=write_limit,
)
async def reinstate(
    workspace_id: UUID, body: ReasonIn, request: Request, ctx: OperatorCtx = Depends(_manage)
) -> OperatorActionOut:
    return await _act(request, ctx, workspace_id, "reinstate", body.reason)
