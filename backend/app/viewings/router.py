import re
from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.auth.deps import Ctx, UserCtx, require, require_user
from app.core.errors import NotFound
from app.core.pagination import DEFAULT_LIMIT, Page, clamp_limit
from app.core.ratelimit import rate_limit
from app.viewings import service
from app.viewings.schemas import (
    CancelIn,
    OutcomeIn,
    ScheduleIn,
    ViewingListItem,
    ViewingOut,
    ViewingRequestIn,
    ViewingStatus,
    ViewingSummaryOut,
)

router = APIRouter(prefix="/api/v1", tags=["viewings"])
SLUG = re.compile(r"[A-Za-z0-9]{12}")


@router.post(
    "/viewings/request/{slug}",
    response_model=ViewingOut,
    status_code=201,
    dependencies=[Depends(rate_limit("viewing-request", "rate_limit_auth_per_minute"))],
)
async def request_viewing(
    slug: str, body: ViewingRequestIn, request: Request, user: UserCtx = Depends(require_user)
) -> ViewingOut:
    """Works for a user-only session (no membership yet): the applicant membership is created
    here, in the listing's agency, as applying does."""
    if not SLUG.fullmatch(slug):
        raise NotFound("listing not found")
    out = await service.request_viewing(request, user, slug, body)
    await user.db.commit()
    await service.count_request(request, user.user_id)
    return out


@router.get("/viewings", response_model=Page[ViewingListItem])
async def list_viewings(
    listing_id: UUID | None = None,
    property_id: UUID | None = None,
    status: ViewingStatus | None = None,
    outcome_needed: bool = False,
    limit: int = DEFAULT_LIMIT,
    cursor: str | None = None,
    ctx: Ctx = Depends(require("viewings.view")),
) -> Page[ViewingListItem]:
    return await service.list_viewings(
        ctx,
        listing_id=listing_id,
        property_id=property_id,
        status=status,
        outcome_needed=outcome_needed,
        limit=clamp_limit(limit),
        cursor=cursor,
    )


# Declared before /viewings/{viewing_id} so "summary" is never read as an id.
@router.get("/viewings/summary", response_model=ViewingSummaryOut)
async def viewings_summary(ctx: Ctx = Depends(require("viewings.manage"))) -> ViewingSummaryOut:
    return await service.get_summary(ctx)


@router.get("/viewings/{viewing_id}", response_model=ViewingOut)
async def get_viewing(viewing_id: UUID, ctx: Ctx = Depends(require("viewings.view"))) -> ViewingOut:
    return await service.get_viewing_detail(ctx, viewing_id)


@router.post("/viewings/{viewing_id}/schedule", response_model=ViewingOut)
async def schedule_viewing(
    viewing_id: UUID, body: ScheduleIn, ctx: Ctx = Depends(require("viewings.manage"))
) -> ViewingOut:
    await service.schedule(ctx, viewing_id, body)
    out = await service.get_viewing_detail(ctx, viewing_id)
    await ctx.db.commit()
    return out


@router.post("/viewings/{viewing_id}/confirm", response_model=ViewingOut)
async def confirm_viewing(
    viewing_id: UUID, ctx: Ctx = Depends(require("viewings.request"))
) -> ViewingOut:
    await service.confirm(ctx, viewing_id)
    out = await service.get_viewing_detail(ctx, viewing_id)
    await ctx.db.commit()
    return out


@router.post("/viewings/{viewing_id}/cancel", response_model=ViewingOut)
async def cancel_viewing(
    viewing_id: UUID,
    body: CancelIn,
    ctx: Ctx = Depends(require("viewings.manage", "viewings.request")),
) -> ViewingOut:
    await service.cancel(ctx, viewing_id, body)
    out = await service.get_viewing_detail(ctx, viewing_id)
    await ctx.db.commit()
    return out


@router.post("/viewings/{viewing_id}/outcome", response_model=ViewingOut)
async def record_viewing_outcome(
    viewing_id: UUID, body: OutcomeIn, ctx: Ctx = Depends(require("viewings.manage"))
) -> ViewingOut:
    await service.record_outcome(ctx, viewing_id, body)
    out = await service.get_viewing_detail(ctx, viewing_id)
    await ctx.db.commit()
    return out
