import re
from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.applications import decisions, service
from app.applications.schemas import (
    ApplicationListItem,
    ApplicationOut,
    ApplicationStatus,
    ApplyIn,
    ApproveOut,
    CheckIn,
    CheckOut,
    CheckTypeOut,
    RejectIn,
)
from app.auth.deps import Ctx, UserCtx, require, require_user
from app.core.errors import NotFound
from app.core.pagination import DEFAULT_LIMIT, Page, clamp_limit
from app.core.ratelimit import rate_limit

router = APIRouter(prefix="/api/v1", tags=["applications"])
SLUG = re.compile(r"[A-Za-z0-9]{12}")


@router.post(
    "/apply/{slug}",
    response_model=ApplicationOut,
    status_code=201,
    dependencies=[Depends(rate_limit("apply", "rate_limit_auth_per_minute"))],
)
async def apply(
    slug: str, body: ApplyIn, request: Request, user: UserCtx = Depends(require_user)
) -> ApplicationOut:
    """Works for a user-only session (no membership yet): the applicant membership is created
    here, in the listing's agency."""
    if not SLUG.fullmatch(slug):
        raise NotFound("listing not found")
    out = await service.apply(request, user, slug, body)
    await user.db.commit()
    await service.count_apply(request, user.user_id)
    return out


@router.get("/applications", response_model=Page[ApplicationListItem])
async def list_applications(
    property_id: UUID | None = None,
    status: ApplicationStatus | None = None,
    limit: int = DEFAULT_LIMIT,
    cursor: str | None = None,
    ctx: Ctx = Depends(require("applications.view")),
) -> Page[ApplicationListItem]:
    return await service.list_applications(
        ctx, property_id=property_id, status=status, limit=clamp_limit(limit), cursor=cursor
    )


@router.get("/applications/{application_id}", response_model=ApplicationOut)
async def get_application(
    application_id: UUID, ctx: Ctx = Depends(require("applications.view"))
) -> ApplicationOut:
    return await service.get_application_detail(ctx, application_id)


@router.post("/applications/{application_id}/withdraw", response_model=ApplicationOut)
async def withdraw_application(
    application_id: UUID, ctx: Ctx = Depends(require("applications.apply"))
) -> ApplicationOut:
    await service.withdraw(ctx, application_id)
    out = await service.get_application_detail(ctx, application_id)
    await ctx.db.commit()
    return out


@router.put(
    "/applications/{application_id}/people/{person_id}/checks/{check_type_key}",
    response_model=CheckOut,
)
async def record_check(
    application_id: UUID,
    person_id: UUID,
    check_type_key: str,
    body: CheckIn,
    ctx: Ctx = Depends(require("applications.review")),
) -> CheckOut:
    out = await service.record_check(ctx, application_id, person_id, check_type_key, body)
    await ctx.db.commit()
    return out


@router.post("/applications/{application_id}/approve", response_model=ApproveOut)
async def approve_application(
    application_id: UUID, ctx: Ctx = Depends(require("applications.decide"))
) -> ApproveOut:
    tenancy_id = await decisions.approve(ctx, application_id)
    await ctx.db.commit()
    return ApproveOut(tenancy_id=tenancy_id)


@router.post("/applications/{application_id}/reject", response_model=ApplicationOut)
async def reject_application(
    application_id: UUID, body: RejectIn, ctx: Ctx = Depends(require("applications.decide"))
) -> ApplicationOut:
    await decisions.reject(ctx, application_id, body.reason)
    out = await service.get_application_detail(ctx, application_id)
    await ctx.db.commit()
    return out


@router.get("/check-types", response_model=list[CheckTypeOut])
async def list_check_types(user: UserCtx = Depends(require_user)) -> list[CheckTypeOut]:
    return await service.list_check_types(user)
