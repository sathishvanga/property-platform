"""Notifications of sub-project 9 (spec section 7). Rows store no text; titles name the
address only. Emails go only to people who still have access when the email is written, and
never about an archived tenancy (then `skipped`)."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import Ctx
from app.cases.people import active_holders, is_active_holder
from app.notifications.centre import TITLES, tenancy_link
from app.notifications.models import Notification
from app.notifications.service import PendingEmail, notify, register_composer
from app.properties.address import property_address_expr
from app.properties.models import Property, PropertyLandlord
from app.rent.notify import current_tenants
from app.tenancies.models import Tenancy

CATEGORY = "tenancy"
TARGET = "tenancy"
MANAGE = "move_out.manage"
RENEWAL_DUE = "tenancy.renewal_due"
RENEWAL_DUE_TENANT = "tenancy.renewal_due_tenant"
NOTICE_RECORDED = "tenancy.notice_recorded"
NOTICE_WITHDRAWN = "tenancy.notice_withdrawn"
DEPOSIT_RETURNED = "tenancy.deposit_returned"
LAST_DAY_CHANGED = "tenancy.last_day_changed"
STARTED = "tenancy.started"
NOTICE_TYPES = (NOTICE_RECORDED, NOTICE_WITHDRAWN, LAST_DAY_CHANGED)
TYPES = (RENEWAL_DUE, RENEWAL_DUE_TENANT, *NOTICE_TYPES, STARTED, DEPOSIT_RETURNED)


async def landlords(db: AsyncSession, tenancy_id: UUID) -> list[UUID]:
    rows = await db.execute(
        select(PropertyLandlord.user_id)
        .join(Tenancy, Tenancy.property_id == PropertyLandlord.property_id)
        .where(Tenancy.id == tenancy_id)
    )
    return [u for u in rows.scalars() if u is not None]


async def managers(db: AsyncSession, agency_id: UUID) -> list[UUID]:
    return list((await db.execute(active_holders(MANAGE, agency_id))).scalars())


async def notice_changed(ctx: Ctx, tenancy_id: UUID, type_: str) -> list[PendingEmail]:
    """Tenants and, in an agency workspace, landlords (D18)."""
    recipients = await current_tenants(ctx.db, ctx.agency_id, tenancy_id)
    if ctx.agency_kind == "agency":
        recipients += await landlords(ctx.db, tenancy_id)
    return await notify(ctx, recipients, type_, CATEGORY, TARGET, tenancy_id)


async def started(ctx: Ctx, tenancy_id: UUID) -> list[PendingEmail]:
    """Each tenant with accepted access, once the tenancy is active. A tenant who still has to
    accept gets the invite instead."""
    tenants = await current_tenants(ctx.db, ctx.agency_id, tenancy_id)
    return await notify(ctx, tenants, STARTED, CATEGORY, TARGET, tenancy_id)


async def deposit_returned(ctx: Ctx, tenancy_id: UUID) -> list[PendingEmail]:
    """Once per tenant and tenancy (spec 9, D26): clearing the return date and recording it
    again tells nobody a second time, and clearing it retracts nothing."""
    told = set(
        (
            await ctx.db.execute(
                select(Notification.recipient_user_id).where(
                    Notification.type == DEPOSIT_RETURNED,
                    Notification.target_type == TARGET,
                    Notification.target_id == tenancy_id,
                )
            )
        ).scalars()
    )
    tenants = [u for u in await current_tenants(ctx.db, ctx.agency_id, tenancy_id) if u not in told]
    return await notify(ctx, tenants, DEPOSIT_RETURNED, CATEGORY, TARGET, tenancy_id)


async def _still_relevant(db: AsyncSession, job: PendingEmail) -> bool:
    found = (
        await db.execute(
            select(Tenancy.agency_id, Tenancy.archived_at).where(Tenancy.id == job.target_id)
        )
    ).one_or_none()
    if found is None or found[1] is not None:
        return False
    agency_id = found[0]
    if job.user_id in await current_tenants(db, agency_id, job.target_id):
        return True
    if job.type in (RENEWAL_DUE, *NOTICE_TYPES):
        if job.user_id in await landlords(db, job.target_id):
            return True
        return await is_active_holder(db, agency_id, job.user_id, MANAGE)
    return False


async def compose(db: AsyncSession, job: PendingEmail, app_url: str) -> tuple[str, str] | None:
    if not await _still_relevant(db, job):
        return None
    address = (
        await db.execute(
            select(property_address_expr())
            .join(Tenancy, Tenancy.property_id == Property.id)
            .where(Tenancy.id == job.target_id)
        )
    ).scalar_one()
    title = TITLES[job.type].format(address=address)
    agency_id = (
        await db.execute(select(Tenancy.agency_id).where(Tenancy.id == job.target_id))
    ).scalar_one()
    tenant = job.user_id in await current_tenants(db, agency_id, job.target_id)
    link = tenancy_link(job.type, job.target_id, tenant=tenant)
    return title, f"{title}.\n\nSign in to see it: {app_url}{link}\n"


for _type in TYPES:
    register_composer(_type, compose)
