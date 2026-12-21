from uuid import UUID

from fastapi import APIRouter, Depends

from app.auth.deps import Ctx, require
from app.core.pagination import DEFAULT_LIMIT, Page, clamp_limit
from app.core.ratelimit import rate_limit
from app.rent import reminder_settings, service
from app.rent.schemas import (
    AdjustmentIn,
    PaymentIn,
    ReceiptOut,
    ReminderPauseIn,
    ReminderSettingsIn,
    ReminderSettingsOut,
    RentAccountOut,
    RentEntryOut,
    RentFilter,
    RentRowOut,
    RentSetupIn,
    RentSummaryOut,
    ReverseIn,
)

router = APIRouter(prefix="/api/v1", tags=["rent"])
_view = require("rent.view")
_manage = require("rent.manage")
# Per-IP limit on writes, as for the other record writes.
WRITE_LIMIT = [Depends(rate_limit("rent-write", "rate_limit_auth_per_minute"))]


@router.get("/rent", response_model=Page[RentRowOut])
async def list_rent(
    filter: RentFilter = "all",
    property_id: UUID | None = None,
    limit: int = DEFAULT_LIMIT,
    cursor: str | None = None,
    ctx: Ctx = Depends(_manage),
) -> Page[RentRowOut]:
    return await service.list_rent(
        ctx, filter_=filter, property_id=property_id, limit=clamp_limit(limit), cursor=cursor
    )


@router.get("/rent/summary", response_model=RentSummaryOut)
async def rent_summary(ctx: Ctx = Depends(_manage)) -> RentSummaryOut:
    return await service.summary(ctx)


@router.get("/tenancies/{tenancy_id}/rent", response_model=RentAccountOut)
async def get_rent(tenancy_id: UUID, ctx: Ctx = Depends(_view)) -> RentAccountOut:
    return await service.get_account(ctx, tenancy_id)


@router.put("/tenancies/{tenancy_id}/rent", response_model=RentAccountOut, dependencies=WRITE_LIMIT)
async def set_up_rent(
    tenancy_id: UUID, body: RentSetupIn, ctx: Ctx = Depends(_manage)
) -> RentAccountOut:
    await service.set_up(ctx, tenancy_id, body)
    out = await service.get_account(ctx, tenancy_id)
    await ctx.db.commit()
    return out


@router.get("/tenancies/{tenancy_id}/rent/entries", response_model=Page[RentEntryOut])
async def list_entries(
    tenancy_id: UUID,
    limit: int = DEFAULT_LIMIT,
    cursor: str | None = None,
    ctx: Ctx = Depends(_view),
) -> Page[RentEntryOut]:
    return await service.list_entries(ctx, tenancy_id, limit=clamp_limit(limit), cursor=cursor)


@router.post(
    "/tenancies/{tenancy_id}/rent/payments",
    response_model=RentEntryOut,
    status_code=201,
    dependencies=WRITE_LIMIT,
)
async def record_payment(
    tenancy_id: UUID, body: PaymentIn, ctx: Ctx = Depends(_manage)
) -> RentEntryOut:
    entry_id = await service.record_payment(ctx, tenancy_id, body)
    out = await service.entry_out(ctx, entry_id)
    await ctx.db.commit()
    return out


@router.post(
    "/tenancies/{tenancy_id}/rent/adjustments",
    response_model=RentEntryOut,
    status_code=201,
    dependencies=WRITE_LIMIT,
)
async def record_adjustment(
    tenancy_id: UUID, body: AdjustmentIn, ctx: Ctx = Depends(_manage)
) -> RentEntryOut:
    entry_id = await service.record_adjustment(ctx, tenancy_id, body)
    out = await service.entry_out(ctx, entry_id)
    await ctx.db.commit()
    return out


@router.post(
    "/rent/entries/{entry_id}/reverse", response_model=RentEntryOut, dependencies=WRITE_LIMIT
)
async def reverse_entry(
    entry_id: UUID, body: ReverseIn, ctx: Ctx = Depends(_manage)
) -> RentEntryOut:
    await service.reverse(ctx, entry_id, body)
    out = await service.entry_out(ctx, entry_id)
    await ctx.db.commit()
    return out


@router.get("/rent/receipts/{entry_id}", response_model=ReceiptOut)
async def get_receipt(entry_id: UUID, ctx: Ctx = Depends(_view)) -> ReceiptOut:
    return await service.receipt(ctx, entry_id)


# ---- Reminders (spec 6b) ------------------------------------------------------------------


@router.get("/rent/reminder-settings", response_model=ReminderSettingsOut)
async def get_reminder_settings(ctx: Ctx = Depends(_manage)) -> ReminderSettingsOut:
    return await reminder_settings.get_settings(ctx)


@router.put("/rent/reminder-settings", response_model=ReminderSettingsOut, dependencies=WRITE_LIMIT)
async def save_reminder_settings(
    body: ReminderSettingsIn, ctx: Ctx = Depends(_manage)
) -> ReminderSettingsOut:
    out = await reminder_settings.save_settings(ctx, body)
    await ctx.db.commit()
    return out


@router.put(
    "/tenancies/{tenancy_id}/rent/reminders",
    response_model=RentAccountOut,
    dependencies=WRITE_LIMIT,
)
async def pause_reminders(
    tenancy_id: UUID, body: ReminderPauseIn, ctx: Ctx = Depends(_manage)
) -> RentAccountOut:
    await reminder_settings.set_pause(ctx, tenancy_id, body)
    out = await service.get_account(ctx, tenancy_id)
    await ctx.db.commit()
    return out
