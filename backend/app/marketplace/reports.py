"""Public "Report this listing" (spec 7.1) and the retention of reports.

Abuse controls: the rate limit (5 an hour per IP) is a route dependency; here a filled honeypot
and a repeat report (same IP, same listing, within a day) both answer like a stored report
without storing anything. Report notes and contact emails are never logged or audited.
"""

import hashlib
import hmac
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import exists, func, insert, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.errors import Gone
from app.marketplace.models import ListingReport, MarketplaceListing
from app.marketplace.schemas import ReportIn
from app.marketplace.search import public_filter

DUPLICATE_WINDOW = timedelta(days=1)
IP_HASH_KEPT_DAYS = 30


def hash_ip(ip: str, salt: str) -> str:
    """Keyed SHA-256 of the address: comparable for abuse checks, not reversible."""
    return hmac.new(salt.encode(), ip.encode(), hashlib.sha256).hexdigest()


async def submit_report(db: AsyncSession, body: ReportIn, *, ip: str, salt: str) -> bool:
    """True when a report row was stored (the caller commits). Every accepted outcome gets
    the same response, so a bot cannot tell which one it hit."""
    if body.website:
        return False
    listing = (
        await db.execute(
            select(MarketplaceListing.listing_id).where(
                MarketplaceListing.slug == body.slug, public_filter()
            )
        )
    ).scalar_one_or_none()
    if listing is None:
        raise Gone()
    ip_hash = hash_ip(ip, salt)
    duplicate = await db.execute(
        select(
            exists().where(
                ListingReport.listing_id == listing,
                ListingReport.ip_hash == ip_hash,
                ListingReport.created_at > func.now() - DUPLICATE_WINDOW,
            )
        )
    )
    if duplicate.scalar_one():
        return False
    await db.execute(
        insert(ListingReport).values(
            listing_id=listing,
            listing_slug=body.slug,
            reason=body.reason,
            note=body.note,
            contact_email=str(body.contact_email) if body.contact_email else None,
            ip_hash=ip_hash,
        )
    )
    return True


@dataclass(frozen=True)
class ReportPurge:
    ip_hashes_cleared: int
    reports_deleted: int


async def purge_reports(engine: AsyncEngine, *, now: datetime | None = None) -> ReportPurge:
    """Daily, with the application purge: clear IP hashes older than 30 days and delete
    resolved reports 12 months after their resolution."""
    moment = now or datetime.now(UTC)
    async with AsyncSession(engine) as db:
        async with db.begin():
            cleared = await db.execute(
                text(
                    "UPDATE listing_reports SET ip_hash = NULL WHERE ip_hash IS NOT NULL "
                    "AND created_at < CAST(:now AS timestamptz) - make_interval(days => :days)"
                ),
                {"now": moment, "days": IP_HASH_KEPT_DAYS},
            )
            deleted = await db.execute(
                text(
                    "DELETE FROM listing_reports WHERE resolved_at IS NOT NULL "
                    "AND resolved_at < CAST(:now AS timestamptz) - interval '12 months'"
                ),
                {"now": moment},
            )
    return ReportPurge(cleared.rowcount, deleted.rowcount)  # type: ignore[attr-defined]
