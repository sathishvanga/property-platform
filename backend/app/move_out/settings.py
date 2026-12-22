"""Renewal reminder settings of a workspace (spec 9, D5): on by default, 60 days before a
fixed term ends; no row means the defaults."""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.access.service import audit
from app.auth.deps import Ctx
from app.move_out.models import DEFAULT_LEAD_DAYS, LEAD_DAYS, RenewalSettings
from app.move_out.schemas import RenewalSettingsIn, RenewalSettingsOut
from app.viewings.rules import invalid

LEAD_DAYS_MESSAGE = "Choose between 14 and 180 days"


async def _row(db: AsyncSession, agency_id: UUID) -> RenewalSettings | None:
    return (
        await db.execute(select(RenewalSettings).where(RenewalSettings.agency_id == agency_id))
    ).scalar_one_or_none()


async def lead_days_for(db: AsyncSession, agency_id: UUID) -> int | None:
    """The lead time for the daily job; None when reminders are off."""
    row = await _row(db, agency_id)
    if row is None:
        return DEFAULT_LEAD_DAYS
    return row.lead_days if row.enabled else None


async def get_settings(ctx: Ctx) -> RenewalSettingsOut:
    row = await _row(ctx.db, ctx.agency_id)
    if row is None:
        return RenewalSettingsOut(enabled=True, lead_days=DEFAULT_LEAD_DAYS, updated_at=None)
    return RenewalSettingsOut(
        enabled=row.enabled, lead_days=row.lead_days, updated_at=row.updated_at
    )


async def save_settings(ctx: Ctx, body: RenewalSettingsIn) -> RenewalSettingsOut:
    days = body.lead_days
    if days is None or not LEAD_DAYS[0] <= days <= LEAD_DAYS[1]:
        raise invalid("lead_days", LEAD_DAYS_MESSAGE, days)
    current = await get_settings(ctx)
    if (current.enabled, current.lead_days) != (body.enabled, days) or current.updated_at is None:
        await ctx.db.execute(
            pg_insert(RenewalSettings)
            .values(
                agency_id=ctx.agency_id,
                enabled=body.enabled,
                lead_days=days,
                updated_by=ctx.user_id,
            )
            .on_conflict_do_update(
                index_elements=["agency_id"],
                set_={
                    "enabled": body.enabled,
                    "lead_days": days,
                    "updated_by": ctx.user_id,
                    "updated_at": func.now(),
                },
            )
        )
        await audit(
            ctx.db,
            agency_id=ctx.agency_id,
            actor_user_id=ctx.user_id,
            action="renewal.settings",
            outcome="allowed",
            target_type="agency",
            target_id=str(ctx.agency_id),
            metadata={"enabled": body.enabled, "lead_days": days},
        )
    return await get_settings(ctx)
