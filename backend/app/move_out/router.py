"""Routes of sub-project 9 (spec section 5). Later tasks add to this router."""

from uuid import UUID

from fastapi import APIRouter, Depends

from app.auth.deps import Ctx, require
from app.core.ratelimit import rate_limit
from app.move_out import archive
from app.tenancies import service as tenancies
from app.tenancies.schemas import TenancyOut

router = APIRouter(prefix="/api/v1", tags=["move-out"])
_view = require("move_out.view")
_manage = require("move_out.manage")
WRITE_LIMIT = [Depends(rate_limit("move-out-write", "rate_limit_auth_per_minute"))]


@router.post("/tenancies/{tenancy_id}/archive", response_model=TenancyOut, dependencies=WRITE_LIMIT)
async def archive_tenancy(tenancy_id: UUID, ctx: Ctx = Depends(_manage)) -> TenancyOut:
    await archive.archive(ctx, tenancy_id)
    out = await tenancies.get_tenancy_detail(ctx, tenancy_id)
    await ctx.db.commit()
    return out
