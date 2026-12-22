"""Issue, complaint and evidence retention (spec 8a, section 10.3): the `cases` family of the
daily `purge-applications` job, one transaction per agency.

- Issues with a tenancy are kept until `issue_retention_years` after the later of the
  tenancy's end date and the issue's last activity; issues on a tenancy that has not ended are
  never purged. Issues without a tenancy are kept until that many years after their last
  activity, once resolved.
- Complaints are kept until `complaint_retention_years` after they were closed; open
  complaints are never purged.
- A purge deletes the evidence objects and thumbnails (only the job's role may delete),
  blanks the title, the description, every update body and the file names, and sets
  `purged_at`. Rows stay, so references, statuses, dates and counts remain. A storage failure
  skips that record until the next run.
- Evidence staged more than 24 hours ago and never linked to any record (an inspection
  included) is deleted and marked purged.
Idempotent: purged rows are skipped. Audit rows hold counts only.
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.access.service import audit
from app.complaints.models import Complaint, ComplaintUpdate
from app.core.db import set_db_scope
from app.core.documents import DocumentStore
from app.core.maintenance import each_agency, raise_if_failed
from app.evidence.models import EvidenceFile
from app.issues.models import Issue, IssueUpdate
from app.tenancies.models import Tenancy

log = logging.getLogger(__name__)
STAGED_HOURS = 24


@dataclass
class CasePurge:
    issues: int = 0
    complaints: int = 0
    staged_evidence: int = 0

    def add(self, other: "CasePurge") -> None:
        self.issues += other.issues
        self.complaints += other.complaints
        self.staged_evidence += other.staged_evidence


@dataclass
class _Counts:
    records: int = 0
    updates: int = 0
    files: int = 0


def years_after(day: date, years: int) -> date:
    try:
        return day.replace(year=day.year + years)
    except ValueError:  # 29 February
        return day.replace(year=day.year + years, day=28)


def _cutoff(now: datetime, years: int) -> datetime:
    day = years_after(now.date(), -years)
    return now.replace(year=day.year, month=day.month, day=day.day)


async def _expired_issues(db: AsyncSession, cutoff: datetime) -> list[UUID]:
    stmt = (
        select(Issue.id)
        .outerjoin(Tenancy, Tenancy.id == Issue.tenancy_id)
        .where(
            Issue.purged_at.is_(None),
            Issue.last_activity_at < cutoff,
            or_(
                and_(Issue.tenancy_id.is_(None), Issue.status == "resolved"),
                and_(Tenancy.status == "ended", Tenancy.ended_on < cutoff.date()),
            ),
        )
        .order_by(Issue.id)
    )
    return list((await db.execute(stmt)).scalars())


async def _expired_complaints(db: AsyncSession, cutoff: datetime) -> list[UUID]:
    stmt = (
        select(Complaint.id)
        .where(
            Complaint.purged_at.is_(None),
            Complaint.status == "closed",
            Complaint.closed_at < cutoff,
        )
        .order_by(Complaint.id)
    )
    return list((await db.execute(stmt)).scalars())


async def _delete_objects(store: DocumentStore | None, keys: list[str], what: str) -> bool:
    """Delete the objects; False (retry on the next run) when storage fails or is not set up."""
    if not keys:
        return True
    if store is None:
        log.error("case retention needs document storage", extra={"fields": {"what": what}})
        return False
    try:
        for key in keys:
            await store.delete(key)
    except Exception as exc:  # noqa: BLE001 - retried on the next daily run
        log.error(
            "evidence delete failed",
            extra={"fields": {"what": what, "error_type": type(exc).__name__}},
        )
        return False
    return True


def _keys(rows: Sequence[Any]) -> list[str]:
    return [k for r in rows for k in (r.object_key, r.thumb_key) if k]


async def _purge_files(
    db: AsyncSession,
    store: DocumentStore | None,
    where: Any,
    what: str,
    *,
    skip_locked: bool = False,
) -> int | None:
    """Delete and mark the files matched by `where`; None when storage failed. Rows another
    transaction holds (a `link()` claiming a staged file) are skipped until the next run, and
    `where` is checked again when marking, so a file claimed meanwhile is never marked."""
    rows = (
        await db.execute(
            select(EvidenceFile.id, EvidenceFile.object_key, EvidenceFile.thumb_key)
            .where(where, EvidenceFile.purged_at.is_(None))
            .with_for_update(skip_locked=skip_locked)
        )
    ).all()
    if not await _delete_objects(store, _keys(rows), what):
        return None
    if rows:
        await db.execute(
            update(EvidenceFile)
            .where(EvidenceFile.id.in_([r.id for r in rows]), where)
            .values(purged_at=func.now(), display_filename="")
        )
    return len(rows)


async def _purge_record(
    db: AsyncSession,
    store: DocumentStore | None,
    record: Any,
    updates: Any,
    file_column: Any,
    update_column: Any,
    record_id: UUID,
    counts: _Counts,
) -> None:
    files = await _purge_files(db, store, file_column == record_id, record.__tablename__)
    if files is None:
        return
    blanked = (
        await db.execute(
            update(updates)
            .where(update_column == record_id, updates.blanked_at.is_(None))
            .values(body="", blanked_at=func.now())
            .returning(updates.id)
        )
    ).all()
    await db.execute(
        update(record)
        .where(record.id == record_id)
        .values(title="", description="", purged_at=func.now(), updated_at=func.now())
    )
    counts.records += 1
    counts.updates += len(blanked)
    counts.files += files


async def _audit_counts(db: AsyncSession, agency_id: UUID, action: str, **counts: int) -> None:
    await audit(
        db,
        agency_id=agency_id,
        actor_user_id=None,
        action=action,
        outcome="allowed",
        metadata=counts,
    )


async def purge_agency_cases(
    db: AsyncSession,
    store: DocumentStore | None,
    agency_id: UUID,
    *,
    now: datetime,
    issue_years: int,
    complaint_years: int,
) -> CasePurge:
    await set_db_scope(db, agency_id=agency_id)
    issues, complaints = _Counts(), _Counts()
    for issue_id in await _expired_issues(db, _cutoff(now, issue_years)):
        await _purge_record(
            db,
            store,
            Issue,
            IssueUpdate,
            EvidenceFile.issue_id,
            IssueUpdate.issue_id,
            issue_id,
            issues,
        )
    for complaint_id in await _expired_complaints(db, _cutoff(now, complaint_years)):
        await _purge_record(
            db,
            store,
            Complaint,
            ComplaintUpdate,
            EvidenceFile.complaint_id,
            ComplaintUpdate.complaint_id,
            complaint_id,
            complaints,
        )
    staged = await _purge_files(
        db,
        store,
        and_(
            EvidenceFile.issue_id.is_(None),
            EvidenceFile.complaint_id.is_(None),
            EvidenceFile.inspection_id.is_(None),  # never an inspection's photo (spec 8b, 8)
            EvidenceFile.deposit_id.is_(None),  # never a deposit certificate (spec 6c, 6.1)
            EvidenceFile.created_at < now - timedelta(hours=STAGED_HOURS),
        ),
        "staged",
        skip_locked=True,
    )
    if issues.records:
        await _audit_counts(
            db,
            agency_id,
            "issue.purge",
            issues_purged=issues.records,
            updates_blanked=issues.updates,
            files_deleted=issues.files,
        )
    if complaints.records:
        await _audit_counts(
            db,
            agency_id,
            "complaint.purge",
            complaints_purged=complaints.records,
            updates_blanked=complaints.updates,
            files_deleted=complaints.files,
        )
    if staged:
        await _audit_counts(db, agency_id, "evidence.purge", staged_files_deleted=staged)
    return CasePurge(issues.records, complaints.records, staged or 0)


async def purge_cases(
    engine: AsyncEngine,
    store: DocumentStore | None,
    *,
    issue_years: int,
    complaint_years: int,
    now: datetime | None = None,
) -> CasePurge:
    """One transaction per agency; returns the totals. Raises `PurgeIncomplete` (after the
    other agencies ran) if any agency failed."""
    moment = now or datetime.now(UTC)

    async def work(db: AsyncSession, agency_id: UUID) -> CasePurge:
        return await purge_agency_cases(
            db,
            store,
            agency_id,
            now=moment,
            issue_years=issue_years,
            complaint_years=complaint_years,
        )

    done, failed = await each_agency(engine, "cases", work)
    total = CasePurge()
    for _agency_id, result in done:
        total.add(result)
    raise_if_failed("cases", total, failed)
    return total
