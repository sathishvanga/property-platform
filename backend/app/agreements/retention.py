"""Agreement retention (spec section 8), run by the daily `purge-applications` job.

Completed agreements are kept until `agreement_retention_years` after the tenancy ended (or,
when the draft tenancy was cancelled after the agreement completed, after the cancellation);
cancelled ones until `cancelled_agreement_retention_days` after cancellation. Then every file
is deleted from storage (only the job's role may delete) and the rows keep only ids, kinds,
dates and hashes: display names, on-behalf and correction reasons, other parties' names and
event reasons are cleared. Idempotent: purged agreements are skipped. A storage failure skips
that agreement until the next run.
"""

import logging
from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID

from sqlalchemy import and_, case, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.access.service import audit
from app.agreements.models import Agreement, AgreementEvent, AgreementFile, AgreementSigner
from app.core.db import set_db_scope
from app.core.documents import DocumentStore
from app.core.maintenance import each_agency, raise_if_failed
from app.tenancies.models import Tenancy

log = logging.getLogger(__name__)


def _years_after(day: date, years: int) -> date:
    try:
        return day.replace(year=day.year + years)
    except ValueError:  # 29 February
        return day.replace(year=day.year + years, day=28)


def kept_until(
    *,
    status: str,
    tenancy_status: str,
    ended_on: date | None,
    cancelled_at: datetime | None,
    years: int,
    cancelled_days: int,
    tenancy_cancelled_at: datetime | None = None,
) -> date | None:
    """The last day an agreement's files are kept, or None while the tenancy runs."""
    if status == "cancelled" and cancelled_at is not None:
        return (cancelled_at + timedelta(days=cancelled_days)).date()
    if tenancy_status == "ended" and ended_on is not None:
        return _years_after(ended_on, years)
    if tenancy_status == "cancelled" and tenancy_cancelled_at is not None:
        return _years_after(tenancy_cancelled_at.astimezone(UTC).date(), years)
    return None


async def _expired(
    db: AsyncSession, agency_id: UUID, *, now: datetime, years: int, cancelled_days: int
) -> list[UUID]:
    today = now.astimezone(UTC).date()
    try:
        ended_before = today.replace(year=today.year - years)
    except ValueError:  # 29 February
        ended_before = today.replace(year=today.year - years, day=28)
    cancelled_before = datetime.combine(ended_before, time.min, tzinfo=UTC)
    stmt = (
        select(Agreement.id)
        .join(Tenancy, Tenancy.id == Agreement.tenancy_id)
        .where(
            Agreement.agency_id == agency_id,
            Agreement.files_purged_at.is_(None),
            or_(
                and_(
                    Agreement.status == "cancelled",
                    Agreement.cancelled_at < now - timedelta(days=cancelled_days),
                ),
                and_(
                    Agreement.status == "completed",
                    Tenancy.status == "ended",
                    Tenancy.ended_on < ended_before,
                ),
                and_(
                    Agreement.status == "completed",
                    Tenancy.status == "cancelled",
                    Tenancy.cancelled_at < cancelled_before,
                ),
            ),
        )
        .order_by(Agreement.id)
    )
    return list((await db.execute(stmt)).scalars())


async def _purge_one(
    db: AsyncSession, store: DocumentStore, agency_id: UUID, agreement_id: UUID
) -> bool:
    keys = (
        await db.execute(
            select(AgreementFile.object_key).where(
                AgreementFile.agreement_id == agreement_id, AgreementFile.purged_at.is_(None)
            )
        )
    ).scalars()
    try:
        for key in keys:
            await store.delete(key)
    except Exception as exc:  # noqa: BLE001 - retried on the next daily run
        log.error(
            "agreement file delete failed",
            extra={"fields": {"agreement_id": str(agreement_id), "error_type": type(exc).__name__}},
        )
        return False
    await db.execute(
        update(AgreementFile)
        .where(AgreementFile.agreement_id == agreement_id, AgreementFile.purged_at.is_(None))
        .values(purged_at=func.now(), display_filename="", on_behalf_reason=None)
    )
    await db.execute(
        update(AgreementSigner)
        .where(AgreementSigner.agreement_id == agreement_id)
        .values(
            label=case((AgreementSigner.party == "other", ""), else_=None),
            correction_reason=case(
                (AgreementSigner.status == "correction_requested", ""), else_=None
            ),
            updated_at=func.now(),
        )
    )
    await db.execute(
        update(AgreementEvent)
        .where(AgreementEvent.agreement_id == agreement_id, AgreementEvent.reason.is_not(None))
        .values(reason=None)
    )
    await db.execute(
        update(Agreement)
        .where(Agreement.id == agreement_id)
        .values(
            files_purged_at=func.now(),
            cancel_reason=case((Agreement.status == "cancelled", ""), else_=None),
            updated_at=func.now(),
        )
    )
    await audit(
        db,
        agency_id=agency_id,
        actor_user_id=None,
        action="agreement.purge",
        outcome="allowed",
        target_type="agreement",
        target_id=str(agreement_id),
    )
    return True


async def purge_agency_agreements(
    db: AsyncSession,
    store: DocumentStore,
    agency_id: UUID,
    *,
    now: datetime,
    years: int,
    cancelled_days: int,
) -> int:
    await set_db_scope(db, agency_id=agency_id)
    purged = 0
    for agreement_id in await _expired(
        db, agency_id, now=now, years=years, cancelled_days=cancelled_days
    ):
        if await _purge_one(db, store, agency_id, agreement_id):
            purged += 1
    return purged


async def purge_agreements(
    engine: AsyncEngine,
    store: DocumentStore,
    *,
    years: int,
    cancelled_days: int,
    now: datetime | None = None,
) -> int:
    """One transaction per agency; returns the number of agreements purged. Raises
    `PurgeIncomplete` (after the other agencies ran) if any agency failed."""
    moment = now or datetime.now(UTC)

    async def work(db: AsyncSession, agency_id: UUID) -> int:
        return await purge_agency_agreements(
            db, store, agency_id, now=moment, years=years, cancelled_days=cancelled_days
        )

    done, failed = await each_agency(engine, "agreements", work)
    for agency_id, purged in done:
        if purged:
            log.info("retention purged %d agreements for agency %s", purged, agency_id)
    total = sum(purged for _, purged in done)
    raise_if_failed("agreements", total, failed)
    return total
