from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response

from app.access.invites import send_queued_invite_emails
from app.auth.deps import Ctx, require
from app.core.pagination import DEFAULT_LIMIT, Page, clamp_limit
from app.core.ratelimit import rate_limit
from app.move_out import notify
from app.move_out import service as move_out
from app.notifications.service import PendingEmail, deliver
from app.properties.schemas import TenancyStatus
from app.tenancies import service
from app.tenancies.schemas import (
    TenancyEndIn,
    TenancyIn,
    TenancyListItem,
    TenancyOut,
    TenancyUpdate,
    TenantsIn,
)
from app.viewings import notify as viewings_notify

router = APIRouter(prefix="/api/v1/tenancies", tags=["tenancies"])
# Activation may send Cognito invites to tenants without an account.
_invite_limit = Depends(rate_limit("invite", "rate_limit_invite_per_minute"))


@router.get("", response_model=Page[TenancyListItem])
async def list_tenancies(
    property_id: UUID | None = None,
    status: TenancyStatus | None = None,
    archived: bool | None = None,
    limit: int = DEFAULT_LIMIT,
    cursor: str | None = None,
    ctx: Ctx = Depends(require("tenancies.view")),
) -> Page[TenancyListItem]:
    return await service.list_tenancies(
        ctx,
        property_id=property_id,
        status=status,
        limit=clamp_limit(limit),
        cursor=cursor,
        archived=archived,
    )


@router.post("", response_model=TenancyOut, status_code=201)
async def create_tenancy(
    body: TenancyIn, ctx: Ctx = Depends(require("tenancies.manage"))
) -> TenancyOut:
    tenancy_id = await service.create_draft_tenancy(
        ctx,
        property_id=body.property_id,
        start_date=body.start_date,
        end_date=body.end_date,
        rent_pence=body.rent_pence,
        rent_frequency=body.rent_frequency,
        notice_period_days=body.notice_period_days,
        tenants=service.specs_from(body.tenants),
    )
    out = await service.get_tenancy_detail(ctx, tenancy_id)
    await ctx.db.commit()
    return out


@router.get("/{tenancy_id}", response_model=TenancyOut)
async def get_tenancy(
    tenancy_id: UUID, ctx: Ctx = Depends(require("tenancies.view"))
) -> TenancyOut:
    return await service.get_tenancy_detail(ctx, tenancy_id)


@router.patch("/{tenancy_id}", response_model=TenancyOut)
async def update_tenancy(
    tenancy_id: UUID, body: TenancyUpdate, ctx: Ctx = Depends(require("tenancies.manage"))
) -> TenancyOut:
    await service.update_tenancy(ctx, tenancy_id, body)
    out = await service.get_tenancy_detail(ctx, tenancy_id)
    await ctx.db.commit()
    return out


@router.put("/{tenancy_id}/tenants", response_model=TenancyOut)
async def set_tenants(
    tenancy_id: UUID, body: TenantsIn, ctx: Ctx = Depends(require("tenancies.manage"))
) -> TenancyOut:
    await service.set_tenants(ctx, tenancy_id, service.specs_from(body.tenants))
    out = await service.get_tenancy_detail(ctx, tenancy_id)
    await ctx.db.commit()
    return out


@router.post("/{tenancy_id}/activate", response_model=TenancyOut, dependencies=[_invite_limit])
async def activate_tenancy(
    tenancy_id: UUID, request: Request, ctx: Ctx = Depends(require("tenancies.manage"))
) -> TenancyOut:
    result = await service.activate(ctx, request.app.state.idp, tenancy_id)
    # Spec 9, D34: the renewal ended the old tenancy, so its notice no longer stands.
    old = result.notice_withdrawn_on
    pending = await notify.notice_changed(ctx, old, notify.NOTICE_WITHDRAWN) if old else []
    pending += await notify.started(ctx, tenancy_id)
    pending += await viewings_notify.told_requesters(
        ctx, result.cancelled_viewings, viewings_notify.CANCELLED
    )
    out = await service.get_tenancy_detail(ctx, tenancy_id)
    await ctx.db.commit()
    await deliver(ctx, request.app.state.email, request.app.state.settings.app_base_url, pending)
    # The platform's invite email for tenants who have signed in before (spec 12, D19).
    await send_queued_invite_emails(ctx.db, request.app.state.email, request.app.state.settings)
    await service.remove_public_objects(request.app.state.media, result.public_keys)
    return out


async def _follow_end_form(ctx: Ctx, tenancy_id: UUID) -> list[PendingEmail]:
    """Spec 9, D27: a live notice naming another last day is replaced (the last day changed) or
    withdrawn (the end was cancelled), and told as what it is."""
    followed = await move_out.follow_end_form(ctx, tenancy_id)
    if followed is None:
        return []
    type_ = notify.LAST_DAY_CHANGED if followed == "replaced" else notify.NOTICE_WITHDRAWN
    return await notify.notice_changed(ctx, tenancy_id, type_)


@router.post("/{tenancy_id}/end", response_model=TenancyOut)
async def end_tenancy(
    tenancy_id: UUID,
    body: TenancyEndIn,
    request: Request,
    ctx: Ctx = Depends(require("tenancies.manage")),
) -> TenancyOut:
    await service.end(ctx, tenancy_id, body)
    pending = await _follow_end_form(ctx, tenancy_id)
    out = await service.get_tenancy_detail(ctx, tenancy_id)
    await ctx.db.commit()
    await deliver(ctx, request.app.state.email, request.app.state.settings.app_base_url, pending)
    return out


@router.delete("/{tenancy_id}/end", response_model=TenancyOut)
async def cancel_tenancy_end(
    tenancy_id: UUID, request: Request, ctx: Ctx = Depends(require("tenancies.manage"))
) -> TenancyOut:
    await service.cancel_end(ctx, tenancy_id)
    pending = await _follow_end_form(ctx, tenancy_id)
    out = await service.get_tenancy_detail(ctx, tenancy_id)
    await ctx.db.commit()
    await deliver(ctx, request.app.state.email, request.app.state.settings.app_base_url, pending)
    return out


@router.delete("/{tenancy_id}", status_code=204)
async def delete_tenancy(
    tenancy_id: UUID, ctx: Ctx = Depends(require("tenancies.manage"))
) -> Response:
    await service.delete_draft(ctx, tenancy_id)
    await ctx.db.commit()
    return Response(status_code=204)
