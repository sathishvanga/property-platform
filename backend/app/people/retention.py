"""Application data retention (spec 5.6): `python -m app.cli purge-applications`, daily.

Applications that ended `rejected` or `withdrawn` more than `application_retention_days` ago
(from `decided_at` or `withdrawn_at`) get the same blanking as erasure, application rows only.
A lead with no remaining (unerased) application in the agency loses their `applicant`
membership there; users are never deleted. Idempotent: erased applications are skipped.
"""

import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import case, exists, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.access.service import audit, remove_role_membership
from app.applications.models import Application
from app.core.db import set_db_scope
from app.people.erasure import blank_application_personal_data

log = logging.getLogger(__name__)


async def _expired(db: AsyncSession, agency_id: UUID, cutoff: datetime) -> list[tuple[UUID, UUID]]:
    ended_at = case(
        (Application.status == "rejected", Application.decided_at),
        else_=Application.withdrawn_at,
    )
    stmt = select(Application.id, Application.lead_user_id).where(
        Application.agency_id == agency_id,
        Application.status.in_(("rejected", "withdrawn")),
        Application.erased_at.is_(None),
        ended_at < cutoff,
    )
    return [(r[0], r[1]) for r in await db.execute(stmt)]


async def _has_live_application(db: AsyncSession, agency_id: UUID, user_id: UUID) -> bool:
    stmt = select(
        exists().where(
            Application.agency_id == agency_id,
            Application.lead_user_id == user_id,
            Application.erased_at.is_(None),
        )
    )
    return bool((await db.execute(stmt)).scalar_one())


async def purge_agency(
    db: AsyncSession, agency_id: UUID, *, retention_days: int, now: datetime
) -> int:
    await set_db_scope(db, agency_id=agency_id)
    expired = await _expired(db, agency_id, now - timedelta(days=retention_days))
    if not expired:
        return 0
    await blank_application_personal_data(db, application_ids=[a for a, _ in expired])
    for application_id, _ in expired:
        await audit(
            db,
            agency_id=agency_id,
            actor_user_id=None,
            action="application.purge",
            outcome="allowed",
            target_type="application",
            target_id=str(application_id),
            metadata={"retention_days": retention_days},
        )
    for lead in sorted({lead for _, lead in expired}):
        if not await _has_live_application(db, agency_id, lead):
            await remove_role_membership(
                db, agency_id=agency_id, user_id=lead, role_key="applicant", by_retention=True
            )
    return len(expired)


async def purge_applications(
    engine: AsyncEngine, *, retention_days: int, now: datetime | None = None
) -> int:
    """One transaction per agency; returns the number of applications purged."""
    moment = now or datetime.now(UTC)
    async with AsyncSession(engine) as db:
        async with db.begin():
            agencies = list((await db.execute(text("SELECT agencies_for_maintenance()"))).scalars())
    total = 0
    for agency_id in agencies:
        async with AsyncSession(engine) as db:
            async with db.begin():
                purged = await purge_agency(
                    db, agency_id, retention_days=retention_days, now=moment
                )
        total += purged
        if purged:
            log.info("retention purged %d applications for agency %s", purged, agency_id)
    return total
