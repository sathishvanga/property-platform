"""Public, unauthenticated listing payload (spec section 8). No session, no CSRF."""

import re

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db, set_db_scope
from app.core.errors import NotFound
from app.core.ratelimit import rate_limit
from app.listings import repository as repo
from app.listings.schemas import PublicListingOut
from app.listings.service import to_public

router = APIRouter(prefix="/api/v1/public", tags=["public"])
SLUG = re.compile(r"[A-Za-z0-9]{12}")
CACHE_CONTROL = "public, max-age=60"


@router.get(
    "/listings/{slug}",
    response_model=PublicListingOut,
    dependencies=[Depends(rate_limit("public", "rate_limit_public_per_minute"))],
)
async def get_public_listing(
    slug: str, request: Request, response: Response, db: AsyncSession = Depends(get_db)
) -> PublicListingOut:
    if not SLUG.fullmatch(slug):
        raise NotFound("listing not found")
    # No scope yet: the SECURITY DEFINER function finds the agency of a published listing only.
    agency_id = await repo.published_listing_agency(db, slug)
    if agency_id is None:
        raise NotFound("listing not found")
    await set_db_scope(db, agency_id=agency_id)
    row = await repo.get_public_listing(db, slug)
    if row is None:  # pragma: no cover - closed between the two reads
        raise NotFound("listing not found")
    photos = await repo.list_photos(db, [row.listing_id])
    response.headers["Cache-Control"] = CACHE_CONTROL
    return to_public(row, photos, request.app.state.settings.media_public_base_url)
