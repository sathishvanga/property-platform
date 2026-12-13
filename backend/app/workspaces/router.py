from fastapi import APIRouter, Depends

from app.auth.deps import Ctx, UserCtx, get_ctx, require, require_user
from app.core.ratelimit import rate_limit
from app.workspaces import service
from app.workspaces.schemas import WorkspaceCreatedOut, WorkspaceIn, WorkspaceOut, WorkspaceUpdate

router = APIRouter(prefix="/api/v1/workspaces", tags=["workspaces"])


@router.post(
    "",
    response_model=WorkspaceCreatedOut,
    status_code=201,
    dependencies=[Depends(rate_limit("auth", "rate_limit_auth_per_minute"))],
)
async def create_workspace(
    body: WorkspaceIn, ctx: UserCtx = Depends(require_user)
) -> WorkspaceCreatedOut:
    created = await service.create_workspace(ctx, name=body.name, public_label=body.public_label)
    await ctx.db.commit()
    return WorkspaceCreatedOut(workspace=created.workspace, membership_id=created.membership_id)


@router.get("/current", response_model=WorkspaceOut)
async def get_current_workspace(ctx: Ctx = Depends(get_ctx)) -> WorkspaceOut:
    return await service.get_current_workspace(ctx)


@router.patch("/current", response_model=WorkspaceOut)
async def update_current_workspace(
    body: WorkspaceUpdate, ctx: Ctx = Depends(require("workspace.manage"))
) -> WorkspaceOut:
    out = await service.update_current_workspace(
        ctx, name=body.name, public_label=body.public_label
    )
    await ctx.db.commit()
    return out
