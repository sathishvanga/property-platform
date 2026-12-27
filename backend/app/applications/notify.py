"""Application notifications. A new one goes to everyone who reviews applications and, when the
landlord decides, to the landlords of the property; `ready` goes to those landlords once the last
required check is done. The applicant hears the decision, never a reason. Titles name a place
only: the address for the managing side and landlords, the listing's area for the applicant
(who is never given the address on an application)."""

from uuid import UUID

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.applications.models import OPEN_APPLICATION_STATUSES, Application
from app.auth.deps import Ctx
from app.cases.people import active_holders
from app.listings.models import Listing
from app.notifications.centre import LETTINGS_LINKS, lettings_title
from app.notifications.service import PendingEmail, notify, notify_in, register_composer
from app.properties.address import property_address_expr
from app.properties.models import Property, PropertyLandlord

CATEGORY = "lettings"
TARGET = "application"
RECEIVED = "application.received"
READY = "application.ready"
APPROVED = "application.approved"
UNSUCCESSFUL = "application.unsuccessful"
# The states in which each email is still true.
_STATUSES = {
    RECEIVED: OPEN_APPLICATION_STATUSES,
    READY: OPEN_APPLICATION_STATUSES,
    APPROVED: ("approved",),
    UNSUCCESSFUL: ("rejected",),
}


def _deciding_landlords(agency_id: UUID, application_id: UUID) -> Select[tuple[UUID]]:
    """Landlords of the property, when the landlord decides, who have accepted access here."""
    return (
        select(PropertyLandlord.user_id)
        .join(Property, Property.id == PropertyLandlord.property_id)
        .join(Application, Application.property_id == Property.id)
        .where(
            Application.id == application_id,
            Property.approval_authority == "landlord",
            PropertyLandlord.user_id.in_(active_holders("applications.decide", agency_id)),
        )
    )


async def received(
    db: AsyncSession, agency_id: UUID, application_id: UUID, *, actor: UUID
) -> list[PendingEmail]:
    """In the applicant's transaction (scoped to the listing's workspace, no `Ctx`)."""
    reviewers = (await db.execute(active_holders("applications.review", agency_id))).scalars()
    landlords = (await db.execute(_deciding_landlords(agency_id, application_id))).scalars()
    return await notify_in(
        db,
        agency_id,
        [*reviewers, *landlords],
        RECEIVED,
        CATEGORY,
        TARGET,
        application_id,
        actor=actor,
    )


async def ready(ctx: Ctx, application_id: UUID) -> list[PendingEmail]:
    landlords = (await ctx.db.execute(_deciding_landlords(ctx.agency_id, application_id))).scalars()
    return await notify(ctx, landlords, READY, CATEGORY, TARGET, application_id)


async def decided(ctx: Ctx, application_id: UUID, type_: str) -> list[PendingEmail]:
    lead = (
        await ctx.db.execute(
            select(Application.lead_user_id).where(
                Application.id == application_id, Application.erased_at.is_(None)
            )
        )
    ).scalars()
    return await notify(ctx, lead, type_, CATEGORY, TARGET, application_id)


async def compose(db: AsyncSession, job: PendingEmail, app_url: str) -> tuple[str, str] | None:
    found = (
        await db.execute(
            select(property_address_expr(), Listing.area_label, Application.status)
            .join(Property, Property.id == Application.property_id)
            .join(Listing, Listing.id == Application.listing_id)
            .where(Application.id == job.target_id)
        )
    ).one_or_none()
    if found is None or found[2] not in _STATUSES[job.type]:
        return None
    title = lettings_title(job.type, address=found[0], area=found[1])
    link = LETTINGS_LINKS[job.type].format(id=job.target_id)
    return title, f"{title}.\n\nSign in to see it: {app_url}{link}\n"


for _type in _STATUSES:
    register_composer(_type, compose)
