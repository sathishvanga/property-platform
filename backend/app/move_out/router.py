"""Routes of sub-project 9 (spec section 5). Later tasks add to this router."""

from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.auth.deps import Ctx, require
from app.core.ratelimit import rate_limit
from app.move_out import archive, deductions, notify, renewals, service
from app.move_out import settings as renewal_settings
from app.move_out.schemas import (
    DeductionIn,
    ForwardingIn,
    MoveOutIn,
    MoveOutOut,
    NoticeIn,
    ReasonIn,
    RenewalIn,
    RenewalSettingsIn,
    RenewalSettingsOut,
)
from app.notifications.service import deliver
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


@router.post(
    "/tenancies/{tenancy_id}/renewal",
    response_model=TenancyOut,
    status_code=201,
    dependencies=WRITE_LIMIT,
)
async def start_renewal(
    tenancy_id: UUID, body: RenewalIn, ctx: Ctx = Depends(require("tenancies.manage"))
) -> TenancyOut:
    new_id = await renewals.start(ctx, tenancy_id, body)
    out = await tenancies.get_tenancy_detail(ctx, new_id)
    await ctx.db.commit()
    return out


@router.get("/tenancies/{tenancy_id}/move-out", response_model=MoveOutOut)
async def get_move_out(tenancy_id: UUID, ctx: Ctx = Depends(_view)) -> MoveOutOut:
    return await service.get(ctx, tenancy_id)


@router.put(
    "/tenancies/{tenancy_id}/move-out/forwarding-address",
    response_model=MoveOutOut,
    dependencies=WRITE_LIMIT,
)
async def give_forwarding_address(
    tenancy_id: UUID,
    body: ForwardingIn,
    ctx: Ctx = Depends(require("move_out.give_address", "move_out.manage")),
) -> MoveOutOut:
    await service.give_address(ctx, tenancy_id, body)
    out = await service.get(ctx, tenancy_id)
    await ctx.db.commit()
    return out


@router.post(
    "/tenancies/{tenancy_id}/deposit/deductions",
    response_model=MoveOutOut,
    status_code=201,
    dependencies=WRITE_LIMIT,
)
async def add_deduction(
    tenancy_id: UUID, body: DeductionIn, ctx: Ctx = Depends(_manage)
) -> MoveOutOut:
    await deductions.record(ctx, tenancy_id, body)
    out = await service.get(ctx, tenancy_id)
    await ctx.db.commit()
    return out


@router.post(
    "/deposit-deductions/{deduction_id}/reverse",
    response_model=MoveOutOut,
    dependencies=WRITE_LIMIT,
)
async def reverse_deduction(
    deduction_id: UUID, body: ReasonIn, ctx: Ctx = Depends(_manage)
) -> MoveOutOut:
    tenancy_id = await deductions.reverse(ctx, deduction_id, body)
    out = await service.get(ctx, tenancy_id)
    await ctx.db.commit()
    return out


@router.get("/renewal-settings", response_model=RenewalSettingsOut)
async def get_renewal_settings(ctx: Ctx = Depends(_manage)) -> RenewalSettingsOut:
    return await renewal_settings.get_settings(ctx)


@router.put("/renewal-settings", response_model=RenewalSettingsOut, dependencies=WRITE_LIMIT)
async def save_renewal_settings(
    body: RenewalSettingsIn, ctx: Ctx = Depends(_manage)
) -> RenewalSettingsOut:
    out = await renewal_settings.save_settings(ctx, body)
    await ctx.db.commit()
    return out


@router.put("/tenancies/{tenancy_id}/move-out", response_model=MoveOutOut, dependencies=WRITE_LIMIT)
async def save_move_out(
    tenancy_id: UUID, body: MoveOutIn, request: Request, ctx: Ctx = Depends(_manage)
) -> MoveOutOut:
    returned = await service.save(ctx, tenancy_id, body)
    pending = await notify.deposit_returned(ctx, tenancy_id) if returned else []
    out = await service.get(ctx, tenancy_id)
    await ctx.db.commit()
    await deliver(ctx, request.app.state.email, request.app.state.settings.app_base_url, pending)
    return out


@router.post(
    "/tenancies/{tenancy_id}/notice",
    response_model=MoveOutOut,
    status_code=201,
    dependencies=WRITE_LIMIT,
)
async def record_notice(
    tenancy_id: UUID, body: NoticeIn, request: Request, ctx: Ctx = Depends(_manage)
) -> MoveOutOut:
    await service.record_notice(ctx, tenancy_id, body)
    pending = await notify.notice_changed(ctx, tenancy_id, notify.NOTICE_RECORDED)
    out = await service.get(ctx, tenancy_id)
    await ctx.db.commit()
    await deliver(ctx, request.app.state.email, request.app.state.settings.app_base_url, pending)
    return out


@router.post(
    "/tenancies/{tenancy_id}/notice/withdraw",
    response_model=MoveOutOut,
    dependencies=WRITE_LIMIT,
)
async def withdraw_notice(
    tenancy_id: UUID, body: ReasonIn, request: Request, ctx: Ctx = Depends(_manage)
) -> MoveOutOut:
    await service.withdraw_notice(ctx, tenancy_id, body)
    pending = await notify.notice_changed(ctx, tenancy_id, notify.NOTICE_WITHDRAWN)
    out = await service.get(ctx, tenancy_id)
    await ctx.db.commit()
    await deliver(ctx, request.app.state.email, request.app.state.settings.app_base_url, pending)
    return out
