from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.auth.deps import Ctx, require
from app.cases import limits
from app.core.pagination import DEFAULT_LIMIT, Page, clamp_limit
from app.core.ratelimit import rate_limit
from app.inspections import service
from app.inspections.schemas import (
    Bucket,
    DuePropertyOut,
    InspectionIn,
    InspectionListItem,
    InspectionOut,
    InspectionPatchIn,
    InspectionPurpose,
    InspectionStatus,
    InspectionSummaryOut,
    InspectionUpdateOut,
    LastMessageOut,
    PlanIn,
    PlanOut,
    ReasonIn,
    ResponseIn,
    ScheduleIn,
)

router = APIRouter(prefix="/api/v1", tags=["inspections"])
_view = require("inspections.view")
_manage = require("inspections.manage")
# The managing side schedules; a landlord of the property requests (spec D4, D5).
_arrange = require("inspections.manage", "inspections.request")
# Per-IP limit on top of the per-person hourly limits (spec 5.12).
WRITE_LIMIT = [Depends(rate_limit("case-write", "rate_limit_auth_per_minute"))]


async def _commit(request: Request, ctx: Ctx, limit: limits.Kind | None) -> None:
    """Commit, then count the hourly limit (never before the commit)."""
    await ctx.db.commit()
    if limit is not None:
        await limits.count(request, limit, ctx.user_id)


@router.get("/properties/{property_id}/inspection-plan", response_model=PlanOut)
async def get_plan(property_id: UUID, ctx: Ctx = Depends(_view)) -> PlanOut:
    return await service.get_plan(ctx, property_id)


@router.put("/properties/{property_id}/inspection-plan", response_model=PlanOut)
async def set_plan(
    property_id: UUID, body: PlanIn, request: Request, ctx: Ctx = Depends(_manage)
) -> PlanOut:
    out = await service.set_plan(ctx, property_id, body)
    await _commit(request, ctx, None)
    return out


@router.get("/inspections", response_model=Page[InspectionListItem])
async def list_inspections(
    status: InspectionStatus | None = None,
    purpose: InspectionPurpose | None = None,
    property_id: UUID | None = None,
    tenancy_id: UUID | None = None,
    bucket: Bucket | None = None,
    limit: int = DEFAULT_LIMIT,
    cursor: str | None = None,
    ctx: Ctx = Depends(_view),
) -> Page[InspectionListItem]:
    return await service.list_inspections(
        ctx,
        status=status,
        purpose=purpose,
        property_id=property_id,
        tenancy_id=tenancy_id,
        bucket=bucket,
        limit=clamp_limit(limit),
        cursor=cursor,
    )


@router.get("/inspections/summary", response_model=InspectionSummaryOut)
async def inspection_summary(ctx: Ctx = Depends(_view)) -> InspectionSummaryOut:
    return await service.summary(ctx)


@router.get("/inspections/due-properties", response_model=Page[DuePropertyOut])
async def due_properties(
    property_id: UUID | None = None,
    limit: int = DEFAULT_LIMIT,
    cursor: str | None = None,
    ctx: Ctx = Depends(require("inspections.manage", "inspections.request")),
) -> Page[DuePropertyOut]:
    return await service.due_properties(
        ctx, property_id=property_id, limit=clamp_limit(limit), cursor=cursor
    )


@router.get("/inspections/last-message", response_model=LastMessageOut)
async def last_message(ctx: Ctx = Depends(_manage)) -> LastMessageOut:
    return LastMessageOut(notice_message=await service.last_message(ctx))


@router.post(
    "/inspections", response_model=InspectionOut, status_code=201, dependencies=WRITE_LIMIT
)
async def create_inspection(
    body: InspectionIn, request: Request, ctx: Ctx = Depends(_arrange)
) -> InspectionOut:
    await limits.check(request, "inspection", ctx.user_id)
    inspection_id, _ = await service.create_inspection(ctx, body)
    out = await service.get_inspection(ctx, inspection_id)
    await _commit(request, ctx, "inspection")
    return out


@router.get("/inspections/{inspection_id}", response_model=InspectionOut)
async def get_inspection(inspection_id: UUID, ctx: Ctx = Depends(_view)) -> InspectionOut:
    return await service.get_inspection(ctx, inspection_id)


@router.get("/inspections/{inspection_id}/updates", response_model=Page[InspectionUpdateOut])
async def list_inspection_updates(
    inspection_id: UUID,
    cursor: str | None = None,
    limit: int = DEFAULT_LIMIT,
    ctx: Ctx = Depends(_view),
) -> Page[InspectionUpdateOut]:
    return await service.list_updates(ctx, inspection_id, cursor=cursor, limit=clamp_limit(limit))


@router.post("/inspections/{inspection_id}/schedule", response_model=InspectionOut)
async def schedule_inspection(
    inspection_id: UUID, body: ScheduleIn, request: Request, ctx: Ctx = Depends(_manage)
) -> InspectionOut:
    await service.schedule(ctx, inspection_id, body)
    out = await service.get_inspection(ctx, inspection_id)
    await _commit(request, ctx, None)
    return out


@router.post("/inspections/{inspection_id}/cancel", response_model=InspectionOut)
async def cancel_inspection(
    inspection_id: UUID, body: ReasonIn, request: Request, ctx: Ctx = Depends(_manage)
) -> InspectionOut:
    await service.cancel(ctx, inspection_id, body)
    out = await service.get_inspection(ctx, inspection_id)
    await _commit(request, ctx, None)
    return out


@router.post("/inspections/{inspection_id}/decline", response_model=InspectionOut)
async def decline_inspection(
    inspection_id: UUID, body: ReasonIn, request: Request, ctx: Ctx = Depends(_manage)
) -> InspectionOut:
    await service.decline(ctx, inspection_id, body)
    out = await service.get_inspection(ctx, inspection_id)
    await _commit(request, ctx, None)
    return out


@router.post("/inspections/{inspection_id}/missed", response_model=InspectionOut)
async def inspection_missed(
    inspection_id: UUID, body: ReasonIn, request: Request, ctx: Ctx = Depends(_manage)
) -> InspectionOut:
    await service.missed(ctx, inspection_id, body)
    out = await service.get_inspection(ctx, inspection_id)
    await _commit(request, ctx, None)
    return out


@router.post(
    "/inspections/{inspection_id}/response",
    response_model=InspectionUpdateOut,
    status_code=201,
    dependencies=WRITE_LIMIT,
)
async def respond_to_inspection(
    inspection_id: UUID,
    body: ResponseIn,
    request: Request,
    ctx: Ctx = Depends(require("inspections.respond")),
) -> InspectionUpdateOut:
    await limits.check(request, "inspection-update", ctx.user_id)
    update_id = await service.respond(ctx, inspection_id, body)
    out = await service.update_out(ctx, inspection_id, update_id)
    await _commit(request, ctx, "inspection-update")
    return out


@router.patch("/inspections/{inspection_id}", response_model=InspectionOut)
async def patch_inspection(
    inspection_id: UUID, body: InspectionPatchIn, request: Request, ctx: Ctx = Depends(_manage)
) -> InspectionOut:
    await service.patch(ctx, inspection_id, body)
    out = await service.get_inspection(ctx, inspection_id)
    await _commit(request, ctx, None)
    return out
