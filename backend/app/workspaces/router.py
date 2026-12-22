from fastapi import APIRouter, Depends, Request

from app.access import repository as access_repo
from app.auth.deps import Ctx, UserCtx, get_ctx, require, require_user
from app.core.account_email import send_account_emails
from app.core.ratelimit import rate_limit
from app.workspaces import agencies, service
from app.workspaces.schemas import (
    AgencyIn,
    WorkspaceCreatedOut,
    WorkspaceIn,
    WorkspaceOut,
    WorkspaceUpdate,
)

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


agencies_router = APIRouter(prefix="/api/v1/agencies", tags=["workspaces"])


@agencies_router.post(
    "",
    response_model=WorkspaceCreatedOut,
    status_code=201,
    dependencies=[Depends(rate_limit("agency-create", "rate_limit_agency_create_per_minute"))],
)
async def create_agency(
    body: AgencyIn, request: Request, ctx: UserCtx = Depends(require_user)
) -> WorkspaceCreatedOut:
    settings = request.app.state.settings
    created = await agencies.create_agency(ctx, body, terms_version=settings.terms_version)
    founder = await access_repo.get_user(ctx.db, ctx.user_id)
    await ctx.db.commit()
    if founder is not None:
        await send_account_emails(
            request.app.state.email, "agency.welcome", [founder.email], settings.app_base_url
        )
    return WorkspaceCreatedOut(workspace=created.workspace, membership_id=created.membership_id)
