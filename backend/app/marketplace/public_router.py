"""Public marketplace API (spec 6.1): no session, no CSRF, no agency scope.

Every read answers with `Cache-Control: public, max-age=60` (the 410 too); reports never do.
"""

import re
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db
from app.core.errors import Gone
from app.core.ratelimit import client_ip, rate_limit
from app.marketplace import reports, search
from app.marketplace.schemas import (
    AreasOut,
    LocationOut,
    MarketplaceListingOut,
    ReportIn,
    ReportReceivedOut,
    SearchOut,
    SitemapOut,
)

router = APIRouter(prefix="/api/v1/public/marketplace", tags=["marketplace"])
CACHE_CONTROL = "public, max-age=60"
SLUG = re.compile(r"[A-Za-z0-9]{12}")
TOO_MANY_REPORTS = "Too many reports, please try again later"
# Search and detail share the existing public limit (one bucket with the listing payload).
_public = [Depends(rate_limit("public", "rate_limit_public_per_minute"))]


def _base_url(request: Request) -> str:
    base: str = request.app.state.settings.media_public_base_url
    return base


@router.get("/search", response_model=SearchOut, dependencies=_public)
async def search_listings(
    q: Annotated[search.SearchQuery, Query()],
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> SearchOut:
    out = await search.search(db, q, _base_url(request))
    response.headers["Cache-Control"] = CACHE_CONTROL
    return out


@router.get(
    "/listings/{slug}",
    response_model=MarketplaceListingOut,
    dependencies=_public,
    responses={410: {"description": "Closed, taken down or unknown (the body never says which)"}},
)
async def get_listing(
    slug: str, request: Request, response: Response, db: AsyncSession = Depends(get_db)
) -> MarketplaceListingOut:
    out = await search.get_listing(db, slug, _base_url(request)) if SLUG.fullmatch(slug) else None
    if out is None:
        raise Gone(headers={"Cache-Control": CACHE_CONTROL})
    response.headers["Cache-Control"] = CACHE_CONTROL
    return out


@router.get("/locations", response_model=list[LocationOut], dependencies=_public)
async def suggest_locations(
    response: Response,
    q: Annotated[str, Query(min_length=2, max_length=60)],
    db: AsyncSession = Depends(get_db),
) -> list[LocationOut]:
    out = await search.locations(db, q)
    response.headers["Cache-Control"] = CACHE_CONTROL
    return out


@router.get("/areas", response_model=AreasOut, dependencies=_public)
async def list_areas(response: Response, db: AsyncSession = Depends(get_db)) -> AreasOut:
    out = await search.areas(db)
    response.headers["Cache-Control"] = CACHE_CONTROL
    return out


@router.get(
    "/sitemap",
    response_model=SitemapOut,
    dependencies=[Depends(rate_limit("sitemap", "rate_limit_sitemap_per_minute"))],
)
async def sitemap(response: Response, db: AsyncSession = Depends(get_db)) -> SitemapOut:
    out = await search.sitemap(db)
    response.headers["Cache-Control"] = CACHE_CONTROL
    return out


@router.post(
    "/reports",
    response_model=ReportReceivedOut,
    status_code=202,
    dependencies=[
        Depends(
            rate_limit(
                "reports",
                "rate_limit_reports_per_hour",
                window_seconds=3600,
                detail=TOO_MANY_REPORTS,
            )
        )
    ],
)
async def report_listing(
    body: ReportIn, request: Request, response: Response, db: AsyncSession = Depends(get_db)
) -> ReportReceivedOut:
    settings = request.app.state.settings
    stored = await reports.submit_report(
        db,
        body,
        ip=client_ip(request, settings.trusted_proxy_hops),
        salt=settings.report_ip_salt,
    )
    if stored:
        await db.commit()
    response.headers["Cache-Control"] = "no-store"
    return ReportReceivedOut()
