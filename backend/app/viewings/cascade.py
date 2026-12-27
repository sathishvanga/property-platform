"""Cancelling the open viewings of a listing that is no longer offered (viewings spec D11).

Called inside the caller's transaction and agency scope by every path that closes a listing
(the listing close route and tenancy activation, reason `listing_closed`) and by application
approval, which stops the listing accepting applications (reason `no_longer_available`; the
lead and joint applicants of the approved application keep their own viewings). An operator
take-down never calls it: that is the platform's action and does not touch agency records.
"""

from collections.abc import Collection
from uuid import UUID

from sqlalchemy import func, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.access.service import audit
from app.viewings.models import OPEN_VIEWING_STATUSES, Viewing


async def cancel_open_viewings(
    db: AsyncSession,
    *,
    agency_id: UUID,
    listing_id: UUID,
    actor_user_id: UUID,
    reason: str = "listing_closed",
    keep_requesters: Collection[UUID] = (),
) -> list[UUID]:
    """Cancel every requested or booked viewing of the listing except those requested by
    `keep_requesters`, each audited once with the caller as actor. Returns the ids cancelled;
    the router tells their requesters (`notify.told_requesters`)."""
    stmt = (
        update(Viewing)
        .where(Viewing.listing_id == listing_id, Viewing.status.in_(OPEN_VIEWING_STATUSES))
        .values(
            status="cancelled",
            cancelled_by=actor_user_id,
            cancelled_at=func.now(),
            cancel_reason=reason,
            updated_at=func.now(),
        )
        .returning(Viewing.id)
    )
    if keep_requesters:
        stmt = stmt.where(Viewing.requester_user_id.not_in(list(keep_requesters)))
    cancelled = sorted(r[0] for r in await db.execute(stmt))
    for viewing_id in cancelled:
        await audit(
            db,
            agency_id=agency_id,
            actor_user_id=actor_user_id,
            action="viewing.cancel",
            outcome="allowed",
            target_type="viewing",
            target_id=str(viewing_id),
            metadata={"reason": reason},
        )
    return cancelled
