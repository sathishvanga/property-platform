"""Inspection retention (spec 8b, section 10.3): the `inspections` family of the daily
`purge-applications` job, one transaction per agency.

- Inspections on a tenancy that has ended are kept until `inspection_retention_years` after
  the later of the tenancy's end date and the inspection's last activity; those without a
  tenancy until that many years after their last activity. Only completed, cancelled and
  missed inspections are purged: never a requested or scheduled one, never one on a tenancy
  that has not ended.
- Each purge first locks the inspection row (`FOR UPDATE ... WHERE purged_at IS NULL`, the 8a
  follow-up N-1, and the retention rule checked again, as the row may have changed since the
  candidates were listed), then deletes every linked evidence object and thumbnail, and blanks the
  file names, the draft, every version's text and content, the timeline bodies, the
  follow-up notes and the inspection's own text. Rows stay, so references, purposes,
  statuses, dates, version numbers, observation counts and acknowledgement times remain. A
  storage failure skips that inspection until the next run.
- Files linked to an inspection but referenced by neither its draft nor any version are
  deleted 7 days after upload, with the inspection row locked (draft saves lock it too).
Idempotent: purged rows are skipped. Audit rows hold counts only.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, and_, exists, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.cases.retention import _audit_counts, _cutoff, _purge_files
from app.core.db import set_db_scope
from app.core.documents import DocumentStore
from app.core.maintenance import each_agency, raise_if_failed
from app.evidence.models import EvidenceFile
from app.inspections.models import (
    CLOSED_STATUSES,
    Inspection,
    InspectionDraft,
    InspectionFollowUp,
    InspectionReport,
    InspectionUpdate,
)
from app.tenancies.models import Tenancy

UNUSED_DAYS = 7
EMPTY_CONTENT: dict[str, Any] = {"rooms": [], "meters": []}


@dataclass
class InspectionPurge:
    inspections: int = 0
    unused_files: int = 0

    def add(self, other: "InspectionPurge") -> None:
        self.inspections += other.inspections
        self.unused_files += other.unused_files


@dataclass
class _Counts:
    inspections: int = 0
    versions: int = 0
    updates: int = 0
    files: int = 0
    unused_files: int = 0


def _is_expired(cutoff: datetime) -> ColumnElement[bool]:
    """The retention rule for one inspection row (no join, so it can sit in a locking query)."""
    tenancy_ended = exists().where(
        Tenancy.id == Inspection.tenancy_id,
        Tenancy.status == "ended",
        Tenancy.ended_on < cutoff.date(),
    )
    return and_(
        Inspection.purged_at.is_(None),
        Inspection.status.in_(CLOSED_STATUSES),
        Inspection.last_activity_at < cutoff,
        or_(Inspection.tenancy_id.is_(None), tenancy_ended),
    )


async def _expired(db: AsyncSession, cutoff: datetime) -> list[UUID]:
    stmt = select(Inspection.id).where(_is_expired(cutoff)).order_by(Inspection.id)
    return list((await db.execute(stmt)).scalars())


async def _lock(
    db: AsyncSession,
    inspection_id: UUID,
    *,
    skip_locked: bool = False,
    expired_before: datetime | None = None,
) -> bool:
    """Lock the inspection row; False when it is purged meanwhile (or held, when skipping),
    or, with `expired_before`, when it no longer meets the retention rule."""
    condition = (
        Inspection.purged_at.is_(None) if expired_before is None else _is_expired(expired_before)
    )
    found = await db.execute(
        select(Inspection.id)
        .where(Inspection.id == inspection_id, condition)
        .with_for_update(skip_locked=skip_locked)
    )
    return found.scalar_one_or_none() is not None


async def _purge_inspection(
    db: AsyncSession,
    store: DocumentStore | None,
    inspection_id: UUID,
    cutoff: datetime,
    counts: _Counts,
) -> None:
    if not await _lock(db, inspection_id, expired_before=cutoff):
        return
    files = await _purge_files(
        db, store, EvidenceFile.inspection_id == inspection_id, "inspections"
    )
    if files is None:
        return
    blank = {"attendees": "", "summary": "", "content": EMPTY_CONTENT, "file_ids": []}
    await db.execute(
        update(InspectionDraft)
        .where(InspectionDraft.inspection_id == inspection_id, InspectionDraft.purged_at.is_(None))
        .values(**blank, purged_at=func.now())
    )
    versions = (
        await db.execute(
            update(InspectionReport)
            .where(
                InspectionReport.inspection_id == inspection_id,
                InspectionReport.purged_at.is_(None),
            )
            .values(**blank, change_note="", purged_at=func.now())
            .returning(InspectionReport.id)
        )
    ).all()
    blanked = (
        await db.execute(
            update(InspectionUpdate)
            .where(
                InspectionUpdate.inspection_id == inspection_id,
                InspectionUpdate.blanked_at.is_(None),
            )
            .values(body="", blanked_at=func.now())
            .returning(InspectionUpdate.id)
        )
    ).all()
    await db.execute(
        update(InspectionFollowUp)
        .where(
            InspectionFollowUp.inspection_id == inspection_id,
            InspectionFollowUp.purged_at.is_(None),
        )
        .values(done_note="", purged_at=func.now())
    )
    await db.execute(
        update(Inspection)
        .where(Inspection.id == inspection_id)
        .values(
            notice_message="",
            request_note="",
            closed_reason="",
            purpose_label="",
            purged_at=func.now(),
            updated_at=func.now(),
        )
    )
    counts.inspections += 1
    counts.versions += len(versions)
    counts.updates += len(blanked)
    counts.files += files


def _unused(inspection_id: UUID | None, before: datetime) -> Any:
    """Files of an inspection that neither its draft nor any version refers to."""
    target: ColumnElement[bool] = (
        EvidenceFile.inspection_id.is_not(None)
        if inspection_id is None
        else EvidenceFile.inspection_id == inspection_id
    )
    return and_(
        target,
        EvidenceFile.created_at < before,
        ~exists().where(
            InspectionDraft.inspection_id == EvidenceFile.inspection_id,
            EvidenceFile.id == func.any(InspectionDraft.file_ids),
        ),
        ~exists().where(
            InspectionReport.inspection_id == EvidenceFile.inspection_id,
            EvidenceFile.id == func.any(InspectionReport.file_ids),
        ),
    )


async def _purge_unused(
    db: AsyncSession, store: DocumentStore | None, before: datetime, counts: _Counts
) -> None:
    owners = (
        await db.execute(
            select(EvidenceFile.inspection_id)
            .where(_unused(None, before), EvidenceFile.purged_at.is_(None))
            .distinct()
        )
    ).scalars()
    for inspection_id in sorted(i for i in owners if i is not None):
        # A draft save holds the row: skip it until the next run rather than wait.
        if not await _lock(db, inspection_id, skip_locked=True):
            continue
        files = await _purge_files(db, store, _unused(inspection_id, before), "unused")
        counts.unused_files += files or 0


async def purge_agency_inspections(
    db: AsyncSession, store: DocumentStore | None, agency_id: UUID, *, now: datetime, years: int
) -> InspectionPurge:
    await set_db_scope(db, agency_id=agency_id)
    counts = _Counts()
    cutoff = _cutoff(now, years)
    for inspection_id in await _expired(db, cutoff):
        await _purge_inspection(db, store, inspection_id, cutoff, counts)
    await _purge_unused(db, store, now - timedelta(days=UNUSED_DAYS), counts)
    if counts.inspections or counts.unused_files:
        await _audit_counts(
            db,
            agency_id,
            "inspection.purge",
            inspections_purged=counts.inspections,
            versions_blanked=counts.versions,
            updates_blanked=counts.updates,
            files_deleted=counts.files,
            unused_files_deleted=counts.unused_files,
        )
    return InspectionPurge(counts.inspections, counts.unused_files)


async def purge_inspections(
    engine: AsyncEngine,
    store: DocumentStore | None,
    *,
    years: int,
    now: datetime | None = None,
) -> InspectionPurge:
    """One transaction per agency; returns the totals. Raises `PurgeIncomplete` (after the
    other agencies ran) if any agency failed."""
    moment = now or datetime.now(UTC)

    async def work(db: AsyncSession, agency_id: UUID) -> InspectionPurge:
        return await purge_agency_inspections(db, store, agency_id, now=moment, years=years)

    done, failed = await each_agency(engine, "inspections", work)
    total = InspectionPurge()
    for _agency_id, result in done:
        total.add(result)
    raise_if_failed("inspections", total, failed)
    return total
