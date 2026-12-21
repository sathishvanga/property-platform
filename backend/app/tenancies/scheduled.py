"""The `tenancies` family of the daily `purge-applications` job: a tenancy whose scheduled last
day has passed (Europe/London) is ended, exactly as ending it on the day would have done. It
runs before the rent families, so they see it as ended. One transaction per agency; each
tenancy is locked (property, tenancy) and re-read first, so running twice changes nothing."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.db import set_db_scope
from app.core.maintenance import each_agency, raise_if_failed
from app.properties.repository import lock_property
from app.tenancies import repository as repo
from app.tenancies.models import Tenancy
from app.tenancies.service import finish
from app.viewings.rules import london_today


async def end_agency(db: AsyncSession, agency_id: UUID, *, now: datetime) -> int:
    await set_db_scope(db, agency_id=agency_id)
    today = london_today(now)
    # Filtered by workspace here too, not by row-level security alone.
    passed = await db.execute(
        select(Tenancy.id, Tenancy.property_id)
        .where(Tenancy.agency_id == agency_id, Tenancy.status == "active", Tenancy.ended_on < today)
        .order_by(Tenancy.property_id, Tenancy.id)
    )
    ended = 0
    for tenancy_id, property_id in passed.all():
        await lock_property(db, property_id)
        row = await repo.get_tenancy(db, tenancy_id, for_update=True)
        if row is None or row.status != "active" or row.ended_on is None or row.ended_on >= today:
            continue
        await finish(db, row, ended_on=row.ended_on, end_reason=str(row.end_reason), actor=None)
        ended += 1
    return ended


async def run_scheduled_ends(engine: AsyncEngine, *, now: datetime | None = None) -> int:
    """Returns how many tenancies were ended. Raises `PurgeIncomplete` (after the other
    agencies ran) if any agency failed."""
    moment = now or datetime.now(UTC)

    async def work(db: AsyncSession, agency_id: UUID) -> int:
        return await end_agency(db, agency_id, now=moment)

    done, failed = await each_agency(engine, "tenancies", work)
    total = sum(count for _agency_id, count in done)
    raise_if_failed("tenancies", total, failed)
    return total
