import asyncio
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response

from app.auth.deps import Ctx, require
from app.core.media import MediaStore, get_media
from app.core.pagination import DEFAULT_LIMIT, Page, clamp_limit
from app.listings import service
from app.listings.schemas import (
    ListingIn,
    ListingOut,
    ListingStatus,
    ListingUpdate,
    PhotoOrderIn,
    PhotoOut,
    PhotoUploadOut,
)
from app.notifications.service import deliver
from app.viewings import notify as viewings_notify

router = APIRouter(prefix="/api/v1", tags=["listings"])
# Every listing route: agency-wide, or a landlord for the listings of their own properties
# (ListingResolver keeps them to those).
_manage = require("listings.manage", "listings.manage_own")


def _slots(request: Request) -> asyncio.Semaphore:
    slots: asyncio.Semaphore = request.app.state.photo_slots
    return slots


def _media(request: Request) -> MediaStore:
    """For reads and closes: presigning needs no bucket call, so no 503 when unconfigured."""
    media: MediaStore = request.app.state.media
    return media


@router.get("/listings", response_model=Page[ListingOut])
async def list_listings(
    property_id: UUID | None = None,
    status: ListingStatus | None = None,
    limit: int = DEFAULT_LIMIT,
    cursor: str | None = None,
    ctx: Ctx = Depends(_manage),
    media: MediaStore = Depends(_media),
) -> Page[ListingOut]:
    return await service.list_listings(
        ctx, media, property_id=property_id, status=status, limit=clamp_limit(limit), cursor=cursor
    )


@router.post("/properties/{property_id}/listing", response_model=ListingOut, status_code=201)
async def create_listing(
    property_id: UUID,
    body: ListingIn,
    ctx: Ctx = Depends(_manage),
    media: MediaStore = Depends(_media),
) -> ListingOut:
    listing_id = await service.create_listing(ctx, property_id, body)
    out = await service.get_listing_detail(ctx, media, listing_id)
    await ctx.db.commit()
    return out


@router.get("/listings/{listing_id}", response_model=ListingOut)
async def get_listing(
    listing_id: UUID, ctx: Ctx = Depends(_manage), media: MediaStore = Depends(_media)
) -> ListingOut:
    return await service.view_listing(ctx, media, listing_id)


@router.patch("/listings/{listing_id}", response_model=ListingOut)
async def update_listing(
    listing_id: UUID,
    body: ListingUpdate,
    ctx: Ctx = Depends(_manage),
    media: MediaStore = Depends(_media),
) -> ListingOut:
    await service.update_listing(ctx, listing_id, body)
    out = await service.get_listing_detail(ctx, media, listing_id)
    await ctx.db.commit()
    return out


@router.post("/listings/{listing_id}/publish", response_model=ListingOut)
async def publish_listing(
    listing_id: UUID, ctx: Ctx = Depends(_manage), media: MediaStore = Depends(get_media)
) -> ListingOut:
    await service.publish(ctx, media, listing_id)
    out = await service.get_listing_detail(ctx, media, listing_id)
    await ctx.db.commit()
    return out


@router.post("/listings/{listing_id}/close", response_model=ListingOut)
async def close_listing(
    listing_id: UUID,
    request: Request,
    ctx: Ctx = Depends(_manage),
    media: MediaStore = Depends(_media),
) -> ListingOut:
    keys, cancelled = await service.close(ctx, listing_id)
    pending = await viewings_notify.told_requesters(ctx, cancelled, viewings_notify.CANCELLED)
    out = await service.get_listing_detail(ctx, media, listing_id)
    await ctx.db.commit()
    await deliver(ctx, request.app.state.email, request.app.state.settings.app_base_url, pending)
    await service.delete_objects(media, keys)
    return out


@router.post("/listings/{listing_id}/photos", response_model=PhotoUploadOut, status_code=201)
async def start_photo_upload(
    listing_id: UUID, ctx: Ctx = Depends(_manage), media: MediaStore = Depends(get_media)
) -> PhotoUploadOut:
    out = await service.start_photo_upload(ctx, media, listing_id)
    await ctx.db.commit()
    return out


@router.post("/listings/{listing_id}/photos/{photo_id}/complete", response_model=PhotoOut)
async def complete_photo(
    listing_id: UUID,
    photo_id: UUID,
    ctx: Ctx = Depends(_manage),
    media: MediaStore = Depends(get_media),
    slots: asyncio.Semaphore = Depends(_slots),
) -> PhotoOut:
    try:
        out = await service.complete_photo(ctx, media, slots, listing_id, photo_id)
    except service.InvalidPhoto:
        await ctx.db.commit()  # keep the photo marked rejected
        raise
    await ctx.db.commit()
    return out


@router.put("/listings/{listing_id}/photos/order", response_model=ListingOut)
async def reorder_photos(
    listing_id: UUID,
    body: PhotoOrderIn,
    ctx: Ctx = Depends(_manage),
    media: MediaStore = Depends(_media),
) -> ListingOut:
    await service.reorder_photos(ctx, listing_id, body.photo_ids)
    out = await service.get_listing_detail(ctx, media, listing_id)
    await ctx.db.commit()
    return out


@router.delete("/listings/{listing_id}/photos/{photo_id}", status_code=204, response_class=Response)
async def delete_photo(
    listing_id: UUID,
    photo_id: UUID,
    ctx: Ctx = Depends(_manage),
    media: MediaStore = Depends(_media),
) -> Response:
    keys = await service.delete_photo(ctx, listing_id, photo_id)
    await ctx.db.commit()
    await service.delete_objects(media, keys)
    return Response(status_code=204)
