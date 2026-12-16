"""Application data retention (spec 5.6): `python -m app.cli purge-applications`, daily.

Applications that ended `rejected` or `withdrawn` more than `application_retention_days` ago
(from `decided_at` or `withdrawn_at`) get the same blanking as erasure, application rows only.
A lead with no remaining (unerased) application in the agency loses their `applicant`
membership there; users are never deleted. Idempotent: erased applications are skipped.

Viewings (viewings spec 10.3): the same job blanks the message and internal note of viewings
that ended (`attended`, `no_show`, `cancelled`) more than the same number of days ago (from
`outcome_at` or `cancelled_at`). An unerased viewing, open or ended, also keeps the requester's
applicant membership, so a person who only asked for a viewing loses it once that is purged.
"""

import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import case, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.access.service import audit
from app.applications.models import Application
from app.core.db import set_db_scope
from app.core.maintenance import each_agency, raise_if_failed
from app.people.erasure import blank_application_personal_data, blank_viewing_personal_data
from app.viewings.models import ENDED_VIEWING_STATUSES, Viewing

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


async def _remove_applicant_unless_live(db: AsyncSession, agency_id: UUID, user_id: UUID) -> None:
    """Remove the person's applicant membership unless they still have an unerased application
    or an unerased viewing (open, or ended and not yet purged).

    Apply and a viewing request upsert this membership row before inserting their application
    or viewing, in one transaction.
    Lock the row first: if an apply holds it we wait for its commit, and the UPDATE (a new
    statement, so a new READ COMMITTED snapshot) then sees its application. The removal and
    the NOT EXISTS check are one statement, so nothing slips in between them. (A lone UPDATE
    is not enough: when it waits on the row, Postgres rechecks the NOT EXISTS with the old
    snapshot.)"""
    params = {"a": agency_id, "u": user_id}
    await db.execute(
        text(
            "SELECT id FROM memberships WHERE agency_id = :a AND user_id = :u "
            "AND role_id = (SELECT id FROM roles WHERE key = 'applicant') FOR UPDATE"
        ),
        params,
    )
    await db.execute(
        text(
            "UPDATE memberships SET status = 'removed', removed_by_retention = true, "
            "updated_at = now() "
            "WHERE agency_id = :a AND user_id = :u "
            "AND role_id = (SELECT id FROM roles WHERE key = 'applicant') "
            "AND status <> 'removed' "
            "AND NOT EXISTS (SELECT 1 FROM applications WHERE agency_id = :a "
            "AND lead_user_id = :u AND erased_at IS NULL) "
            "AND NOT EXISTS (SELECT 1 FROM viewings WHERE agency_id = :a "
            "AND requester_user_id = :u AND erased_at IS NULL)"
        ),
        params,
    )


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
        await _remove_applicant_unless_live(db, agency_id, lead)
    return len(expired)


async def _expired_viewings(
    db: AsyncSession, agency_id: UUID, cutoff: datetime
) -> list[tuple[UUID, UUID]]:
    ended_at = case((Viewing.status == "cancelled", Viewing.cancelled_at), else_=Viewing.outcome_at)
    stmt = select(Viewing.id, Viewing.requester_user_id).where(
        Viewing.agency_id == agency_id,
        Viewing.status.in_(ENDED_VIEWING_STATUSES),
        Viewing.erased_at.is_(None),
        ended_at < cutoff,
    )
    return [(r[0], r[1]) for r in await db.execute(stmt)]


async def purge_agency_viewings(
    db: AsyncSession, agency_id: UUID, *, retention_days: int, now: datetime
) -> int:
    await set_db_scope(db, agency_id=agency_id)
    expired = await _expired_viewings(db, agency_id, now - timedelta(days=retention_days))
    if not expired:
        return 0
    await blank_viewing_personal_data(db, Viewing.id.in_([v for v, _ in expired]))
    for viewing_id, _ in expired:
        await audit(
            db,
            agency_id=agency_id,
            actor_user_id=None,
            action="viewing.purge",
            outcome="allowed",
            target_type="viewing",
            target_id=str(viewing_id),
        )
    for requester in sorted({r for _, r in expired}):
        await _remove_applicant_unless_live(db, agency_id, requester)
    return len(expired)


async def purge_viewings(
    engine: AsyncEngine, *, retention_days: int, now: datetime | None = None
) -> int:
    """One transaction per agency; returns the number of viewings purged. Raises
    `PurgeIncomplete` (after the other agencies ran) if any agency failed."""
    moment = now or datetime.now(UTC)

    async def work(db: AsyncSession, agency_id: UUID) -> int:
        return await purge_agency_viewings(db, agency_id, retention_days=retention_days, now=moment)

    done, failed = await each_agency(engine, "viewings", work)
    for agency_id, purged in done:
        if purged:
            log.info("retention purged %d viewings for agency %s", purged, agency_id)
    total = sum(purged for _, purged in done)
    raise_if_failed("viewings", total, failed)
    return total


async def purge_applications(
    engine: AsyncEngine, *, retention_days: int, now: datetime | None = None
) -> int:
    """One transaction per agency; returns the number of applications purged. Raises
    `PurgeIncomplete` (after the other agencies ran) if any agency failed."""
    moment = now or datetime.now(UTC)

    async def work(db: AsyncSession, agency_id: UUID) -> int:
        return await purge_agency(db, agency_id, retention_days=retention_days, now=moment)

    done, failed = await each_agency(engine, "applications", work)
    for agency_id, purged in done:
        if purged:
            log.info("retention purged %d applications for agency %s", purged, agency_id)
    total = sum(purged for _, purged in done)
    raise_if_failed("applications", total, failed)
    return total
