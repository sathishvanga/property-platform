"""Viewing notifications: a new request to the managing side, a booked or cancelled time to the
person who asked. Titles name a place only: the address for the managing side, the listing's
area for the requester (they get the address on the viewing itself, and only while it is
booked). Each email is written after the commit and skipped when it is no longer true."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import Ctx
from app.cases.people import active_holders
from app.notifications.centre import LETTINGS_LINKS, lettings_title
from app.notifications.service import PendingEmail, notify, notify_in, register_composer
from app.properties.address import property_address_expr
from app.properties.models import Property
from app.viewings.models import Viewing

CATEGORY = "lettings"
TARGET = "viewing"
REQUESTED = "viewing.requested"
SCHEDULED = "viewing.scheduled"
CANCELLED = "viewing.cancelled"
# The state in which each email is still true.
_STATUS = {REQUESTED: "requested", SCHEDULED: "scheduled", CANCELLED: "cancelled"}


async def requested(
    db: AsyncSession, agency_id: UUID, viewing_id: UUID, *, actor: UUID
) -> list[PendingEmail]:
    """In the requester's transaction (scoped to the listing's workspace, no `Ctx`)."""
    managers = (await db.execute(active_holders("viewings.manage", agency_id))).scalars()
    return await notify_in(
        db, agency_id, managers, REQUESTED, CATEGORY, TARGET, viewing_id, actor=actor
    )


async def told_requesters(ctx: Ctx, viewing_ids: Sequence[UUID], type_: str) -> list[PendingEmail]:
    """Tell each viewing's requester, unless they did it themselves."""
    if not viewing_ids:
        return []
    rows = await ctx.db.execute(
        select(Viewing.id, Viewing.requester_user_id).where(
            Viewing.id.in_(viewing_ids), Viewing.erased_at.is_(None)
        )
    )
    pending: list[PendingEmail] = []
    for viewing_id, requester in rows.all():
        pending += await notify(ctx, [requester], type_, CATEGORY, TARGET, viewing_id)
    return pending


async def compose(db: AsyncSession, job: PendingEmail, app_url: str) -> tuple[str, str] | None:
    from app.listings.models import Listing  # noqa: PLC0415 - import cycle

    found = (
        await db.execute(
            select(property_address_expr(), Listing.area_label, Viewing.status)
            .join(Property, Property.id == Viewing.property_id)
            .join(Listing, Listing.id == Viewing.listing_id)
            .where(Viewing.id == job.target_id)
        )
    ).one_or_none()
    if found is None or found[2] != _STATUS[job.type]:
        return None
    title = lettings_title(job.type, address=found[0], area=found[1])
    link = LETTINGS_LINKS[job.type].format(id=job.target_id)
    return title, f"{title}.\n\nSign in to see it: {app_url}{link}\n"


for _type in _STATUS:
    register_composer(_type, compose)
