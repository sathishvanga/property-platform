"""Operator actions (spec 7.3): reports queue, listing lookup, take down, restore, dismiss.

Reads the public copy, `listing_moderation` and `listing_reports`; never an agency table and
never an agency scope. The one thing asked about a workspace is its two states, through
`operator_workspace_states`, to say why a listing is not public (spec 12, D89).
A take-down removes the listing's public photo objects (the private ones stay) and a restore
copies them back; the keys come from the public copy row.

Each action is one transaction and writes one audit row (no agency, target the listing,
metadata the reason code only; notes are never audited).
"""

import json
import logging
import math
from collections import defaultdict
from collections.abc import Collection
from datetime import datetime
from typing import Any, cast
from uuid import UUID

from sqlalchemy import func, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.access.service import audit
from app.core.errors import Conflict, NotFound
from app.core.media import MediaNotFound, MediaStore
from app.listings.media_keys import SIZES, private_key, public_key
from app.listings.service import PUBLIC_CACHE_CONTROL
from app.marketplace.models import ListingModeration, ListingReport, MarketplaceListing
from app.marketplace.operators import OperatorCtx
from app.marketplace.schemas import (
    ModerationOut,
    NotPublic,
    OperatorListingDetailOut,
    OperatorListingOut,
    ReportGroupOut,
    ReportGroupsOut,
    ReportOut,
)
from app.marketplace.search import listing_out, public_filter
from app.marketplace.sync import lock_copy_row

log = logging.getLogger(__name__)

M = MarketplaceListing
GROUPS_PER_PAGE = 50
LOOKUP_LIMIT = 20
NO_OPEN_REPORTS = "There are no open reports for this listing"


async def not_public(db: AsyncSession, slugs: Collection[str]) -> dict[str, NotPublic | None]:
    """Why the public cannot see each of these listings, or None when they can. Whether they
    can is `public_filter`, the rule every public read uses, so the console and the public
    site never disagree. A slug that is not on the marketplace is left out."""
    if not slugs:
        return {}
    rows = await db.execute(
        select(M.slug, M.agency_id, M.hidden_at, public_filter()).where(M.slug.in_(slugs))
    )
    why: dict[str, NotPublic | None] = {}
    stopped: dict[str, str] = {}  # listings that only their workspace keeps off the site
    for slug, agency_id, hidden_at, public in rows:
        why[slug] = None if public else "taken_down"
        if not public and hidden_at is None:
            stopped[slug] = str(agency_id)
    if stopped:
        found = (
            await db.execute(
                text("SELECT operator_workspace_states(CAST(:a AS uuid[]))"),
                {"a": sorted(set(stopped.values()))},
            )
        ).scalar_one()
        states = json.loads(found) if isinstance(found, str | bytes) else found
        for slug, agency in stopped.items():
            state = states[agency]
            if state["status"] == "suspended":
                why[slug] = "suspended"
            elif state["advertising_status"] == "approved":  # approved since the first read
                why[slug] = None
            else:
                why[slug] = cast(NotPublic, state["advertising_status"])
    return why


def _operator_listing(
    row: MarketplaceListing, media: MediaStore, base_url: str, why: NotPublic | None
) -> OperatorListingOut:
    fields = listing_out(row, base_url)
    if row.hidden_at is not None:
        # The public objects are gone: show the operator the private ones, briefly signed.
        for shown, photo in zip(fields["photos"], row.photos, strict=True):
            keys = {
                size: private_key(row.agency_id, row.listing_id, UUID(photo["id"]), size)
                for size in SIZES
            }
            shown.large_url = media.presign_get(keys["large"])
            shown.thumb_url = media.presign_get(keys["thumb"])
    return OperatorListingOut(
        **fields, hidden_at=row.hidden_at, hidden_reason=row.hidden_reason, not_public=why
    )


def _public_keys(row: MarketplaceListing) -> list[str]:
    return [public_key(row.slug, UUID(p["id"]), size) for p in row.photos for size in SIZES]


async def _publish_photos(media: MediaStore, row: MarketplaceListing) -> None:
    for photo in row.photos:
        photo_id = UUID(photo["id"])
        for size in SIZES:
            try:
                await media.copy(
                    private_key(row.agency_id, row.listing_id, photo_id, size),
                    public_key(row.slug, photo_id, size),
                    cache_control=PUBLIC_CACHE_CONTROL,
                )
            except MediaNotFound:
                # A lost object must not block the restore; the agency can upload it again.
                fields = {"listing_id": str(row.listing_id), "photo_id": str(photo_id)}
                log.error("photo missing on restore", extra={"fields": fields})


async def _copy(db: AsyncSession, slug: str, *, lock: bool = False) -> MarketplaceListing | None:
    stmt = select(M).where(M.slug == slug)
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    return (await db.execute(stmt)).scalar_one_or_none()


async def _open_moderation(
    db: AsyncSession, slug: str, *, lock: bool = False
) -> ListingModeration | None:
    stmt = select(ListingModeration).where(
        ListingModeration.slug == slug, ListingModeration.restored_at.is_(None)
    )
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    return (await db.execute(stmt)).scalar_one_or_none()


async def _open_reports(db: AsyncSession, slug: str) -> list[ListingReport]:
    stmt = (
        select(ListingReport)
        .where(ListingReport.listing_slug == slug, ListingReport.resolved_at.is_(None))
        .order_by(ListingReport.created_at.desc())
    )
    return list((await db.execute(stmt)).scalars())


async def report_groups(db: AsyncSession, page: int) -> ReportGroupsOut:
    """Open reports grouped by listing, newest report first."""
    rows = await db.execute(
        select(
            ListingReport.listing_slug,
            ListingReport.reason,
            func.count(),
            func.max(ListingReport.created_at),
        )
        .where(ListingReport.resolved_at.is_(None))
        .group_by(ListingReport.listing_slug, ListingReport.reason)
    )
    reasons: dict[str, dict[str, int]] = defaultdict(dict)
    latest: dict[str, datetime] = {}
    for slug, reason, count, newest in rows:
        reasons[slug][reason] = count
        latest[slug] = max(newest, latest.get(slug, newest))
    ordered = sorted(latest, key=lambda s: (latest[s], s), reverse=True)
    chosen = ordered[(page - 1) * GROUPS_PER_PAGE : page * GROUPS_PER_PAGE]
    copies = {c.slug: c for c in (await db.execute(select(M).where(M.slug.in_(chosen)))).scalars()}
    why = await not_public(db, copies)
    items = [
        ReportGroupOut(
            slug=slug,
            headline=copies[slug].headline if slug in copies else None,
            town=copies[slug].town if slug in copies else None,
            on_marketplace=slug in copies,
            hidden=slug in copies and copies[slug].hidden_at is not None,
            not_public=why.get(slug),
            open_reports=sum(reasons[slug].values()),
            reasons=dict(sorted(reasons[slug].items())),
            latest_report_at=latest[slug],
        )
        for slug in chosen
    ]
    total = len(ordered)
    return ReportGroupsOut(
        items=items, page=page, total=total, total_pages=max(1, math.ceil(total / GROUPS_PER_PAGE))
    )


async def lookup(
    db: AsyncSession, q: str, media: MediaStore, base_url: str
) -> list[OperatorListingOut]:
    """Published or hidden listings by exact slug or headline text."""
    wanted = q.strip()
    pattern = "%" + wanted.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    result = await db.execute(
        select(M)
        .where(or_(M.slug == wanted, M.headline.ilike(pattern)))
        .order_by(M.published_at.desc(), M.listing_id)
        .limit(LOOKUP_LIMIT)
    )
    rows = list(result.scalars())
    why = await not_public(db, [r.slug for r in rows])
    return [_operator_listing(r, media, base_url, why[r.slug]) for r in rows]


async def detail(
    db: AsyncSession, slug: str, media: MediaStore, base_url: str, *, strict: bool = True
) -> OperatorListingDetailOut:
    """The operator view of a slug. `strict` answers 404 when nothing at all is known; the
    write routes pass False so an action on a listing that has left the copy still commits."""
    copy = await _copy(db, slug)
    moderation = await _open_moderation(db, slug)
    reports = await _open_reports(db, slug)
    why = await not_public(db, [slug] if copy else [])
    if strict and copy is None and moderation is None and not reports:
        raise NotFound("listing not found")
    return OperatorListingDetailOut(
        slug=slug,
        listing=_operator_listing(copy, media, base_url, why[slug]) if copy else None,
        moderation=ModerationOut(
            reason=moderation.reason, note=moderation.note, hidden_at=moderation.hidden_at
        )
        if moderation
        else None,
        open_reports=[
            ReportOut(
                id=r.id,
                reason=r.reason,
                note=r.note,
                contact_email=r.contact_email,
                created_at=r.created_at,
            )
            for r in reports
        ],
    )


async def _resolve_reports(db: AsyncSession, slug: str, resolution: str) -> int:
    resolved = await db.execute(
        update(ListingReport)
        .where(ListingReport.listing_slug == slug, ListingReport.resolved_at.is_(None))
        .values(resolved_at=func.now(), resolution=resolution)
        .returning(ListingReport.id)
    )
    return len(resolved.all())


async def _audit(ctx: OperatorCtx, action: str, listing_id: UUID, **metadata: Any) -> None:
    await audit(
        ctx.db,
        agency_id=None,
        actor_user_id=ctx.user_id,
        action=action,
        outcome="allowed",
        target_type="listing",
        target_id=str(listing_id),
        metadata=dict(metadata) or None,
    )


async def take_down(ctx: OperatorCtx, slug: str, *, reason: str, note: str) -> list[str]:
    """Hide the listing at once: out of search, its page 410, its apply link refused (the
    database function behind apply skips open take-downs). Existing applications stay.
    Returns the public photo keys to delete after the commit.

    Locks the copy row first, the order `sync_marketplace_listing` uses (see `sync.py`)."""
    copy = await _copy(ctx.db, slug, lock=True)
    if copy is None:
        raise NotFound("This listing is not on the marketplace")
    if await _open_moderation(ctx.db, slug) is not None:
        raise Conflict("This listing is already taken down")
    moderation = ListingModeration(
        listing_id=copy.listing_id,
        slug=slug,
        agency_id=copy.agency_id,
        reason=reason,
        note=note,
        operator_user_id=ctx.user_id,
    )
    ctx.db.add(moderation)
    await ctx.db.flush()
    await ctx.db.execute(
        update(M)
        .where(M.listing_id == copy.listing_id)
        # now() is the transaction's start time: the same instant as the moderation row.
        .values(hidden_at=func.now(), hidden_reason=reason, updated_at=func.now())
    )
    await _resolve_reports(ctx.db, slug, "taken_down")
    await _audit(ctx, "marketplace.take_down", copy.listing_id, reason=reason)
    return _public_keys(copy)


async def restore(ctx: OperatorCtx, media: MediaStore, slug: str, *, note: str) -> None:
    """Close the take-down; the listing returns to search if it is still published.

    Same lock order as `sync_marketplace_listing` (see `sync.py`): the copy row, then the open
    moderation row, re-read under the lock in case another restore got there first."""
    found = await _open_moderation(ctx.db, slug)
    if found is None:
        raise Conflict("This listing is not taken down")
    await lock_copy_row(ctx.db, found.listing_id)
    moderation = await _open_moderation(ctx.db, slug, lock=True)
    if moderation is None:
        raise Conflict("This listing is not taken down")
    moderation.restored_at = func.now()
    moderation.restored_by = ctx.user_id
    moderation.restore_note = note
    await ctx.db.flush()
    await ctx.db.execute(
        update(M)
        .where(M.listing_id == moderation.listing_id)
        .values(hidden_at=None, hidden_reason=None, updated_at=func.now())
    )
    # No copy row means the listing was closed meanwhile: there is nothing to publish.
    copy = await _copy(ctx.db, slug, lock=True)
    if copy is not None:
        await _publish_photos(media, copy)
    await _audit(ctx, "marketplace.restore", moderation.listing_id)


async def dismiss(ctx: OperatorCtx, slug: str) -> None:
    """Resolve the open reports as dismissed, leaving the listing as it is."""
    reports = await _open_reports(ctx.db, slug)
    if not reports:
        raise Conflict(NO_OPEN_REPORTS)
    # A second press waits on the rows of the first and then finds none left open.
    if await _resolve_reports(ctx.db, slug, "dismissed") == 0:
        raise Conflict(NO_OPEN_REPORTS)
    await _audit(ctx, "marketplace.dismiss", reports[0].listing_id)
