from uuid import UUID

from fastapi import APIRouter, Depends, Response

from app.auth.deps import Ctx, get_ctx
from app.core.pagination import DEFAULT_LIMIT, Page, clamp_limit
from app.notifications import centre
from app.notifications.schemas import (
    DeliveryOut,
    NotificationOut,
    NotificationSummaryOut,
    PreferencesIn,
    PreferencesOut,
)

# No permission: any member, own rows only (spec section 6.2).
router = APIRouter(prefix="/api/v1", tags=["notifications"])


@router.get("/notifications", response_model=Page[NotificationOut])
async def list_notifications(
    unread: bool = False,
    limit: int = DEFAULT_LIMIT,
    cursor: str | None = None,
    ctx: Ctx = Depends(get_ctx),
) -> Page[NotificationOut]:
    return await centre.list_notifications(
        ctx, unread=unread, limit=clamp_limit(limit), cursor=cursor
    )


# Declared before /notifications/{notification_id}/read so "summary" is never read as an id.
@router.get("/notifications/summary", response_model=NotificationSummaryOut)
async def notifications_summary(ctx: Ctx = Depends(get_ctx)) -> NotificationSummaryOut:
    return await centre.summary(ctx)


@router.post("/notifications/read-all", status_code=204)
async def read_all_notifications(ctx: Ctx = Depends(get_ctx)) -> Response:
    await centre.mark_all_read(ctx)
    await ctx.db.commit()
    return Response(status_code=204)


@router.post("/notifications/{notification_id}/read", status_code=204)
async def read_notification(notification_id: UUID, ctx: Ctx = Depends(get_ctx)) -> Response:
    await centre.mark_read(ctx, notification_id)
    await ctx.db.commit()
    return Response(status_code=204)


@router.get("/me/notification-preferences", response_model=PreferencesOut)
async def get_notification_preferences(ctx: Ctx = Depends(get_ctx)) -> PreferencesOut:
    return await centre.get_preferences(ctx)


@router.put("/me/notification-preferences", response_model=PreferencesOut)
async def put_notification_preferences(
    body: PreferencesIn, ctx: Ctx = Depends(get_ctx)
) -> PreferencesOut:
    out = await centre.set_preferences(ctx, body)
    await ctx.db.commit()
    return out


@router.get("/me/notification-deliveries", response_model=Page[DeliveryOut])
async def list_notification_deliveries(
    limit: int = DEFAULT_LIMIT, cursor: str | None = None, ctx: Ctx = Depends(get_ctx)
) -> Page[DeliveryOut]:
    return await centre.list_deliveries(ctx, limit=clamp_limit(limit), cursor=cursor)
