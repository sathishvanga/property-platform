"""Operator API (spec 7.3). Public listing fields and report contents only."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from app.core.media import MediaStore, get_media
from app.listings.service import delete_objects
from app.marketplace import moderation
from app.marketplace.operators import OperatorCtx, require_operator
from app.marketplace.schemas import (
    OperatorListingDetailOut,
    OperatorListingOut,
    ReportGroupsOut,
    RestoreIn,
    TakeDownIn,
)

router = APIRouter(prefix="/api/v1/operator", tags=["operator"])
_reports = require_operator("marketplace.reports.view")
_view = require_operator("marketplace.listings.view")
_moderate = require_operator("marketplace.listings.moderate")


def _base_url(request: Request) -> str:
    base: str = request.app.state.settings.media_public_base_url
    return base


@router.get("/reports", response_model=ReportGroupsOut)
async def list_report_groups(
    page: Annotated[int, Query(ge=1, le=1000)] = 1, ctx: OperatorCtx = Depends(_reports)
) -> ReportGroupsOut:
    return await moderation.report_groups(ctx.db, page)


@router.get("/listings", response_model=list[OperatorListingOut])
async def lookup_listings(
    request: Request,
    q: Annotated[str, Query(min_length=2, max_length=120)],
    ctx: OperatorCtx = Depends(_view),
    media: MediaStore = Depends(get_media),
) -> list[OperatorListingOut]:
    return await moderation.lookup(ctx.db, q, media, _base_url(request))


@router.get("/listings/{slug}", response_model=OperatorListingDetailOut)
async def get_listing(
    slug: str,
    request: Request,
    ctx: OperatorCtx = Depends(_view),
    media: MediaStore = Depends(get_media),
) -> OperatorListingDetailOut:
    return await moderation.detail(ctx.db, slug, media, _base_url(request))


@router.post("/listings/{slug}/take-down", response_model=OperatorListingDetailOut)
async def take_down(
    slug: str,
    body: TakeDownIn,
    request: Request,
    ctx: OperatorCtx = Depends(_moderate),
    media: MediaStore = Depends(get_media),
) -> OperatorListingDetailOut:
    public_keys = await moderation.take_down(ctx, slug, reason=body.reason, note=body.note)
    out = await moderation.detail(ctx.db, slug, media, _base_url(request), strict=False)
    await ctx.db.commit()
    await delete_objects(media, public_keys)
    return out


@router.post("/listings/{slug}/restore", response_model=OperatorListingDetailOut)
async def restore(
    slug: str,
    body: RestoreIn,
    request: Request,
    ctx: OperatorCtx = Depends(_moderate),
    media: MediaStore = Depends(get_media),
) -> OperatorListingDetailOut:
    await moderation.restore(ctx, media, slug, note=body.note)
    out = await moderation.detail(ctx.db, slug, media, _base_url(request), strict=False)
    await ctx.db.commit()
    return out


@router.post("/listings/{slug}/dismiss", response_model=OperatorListingDetailOut)
async def dismiss(
    slug: str,
    request: Request,
    ctx: OperatorCtx = Depends(_moderate),
    media: MediaStore = Depends(get_media),
) -> OperatorListingDetailOut:
    await moderation.dismiss(ctx, slug)
    out = await moderation.detail(ctx.db, slug, media, _base_url(request), strict=False)
    await ctx.db.commit()
    return out
