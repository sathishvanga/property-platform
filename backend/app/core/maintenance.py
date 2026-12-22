"""Per-agency maintenance loops for the daily purge.

Each agency runs in its own transaction. If one agency fails, its transaction is rolled back,
the agency id and the exception class are logged (never the message: database errors embed
SQL and row values), and the loop carries on with the next agency. When the loop ends,
`PurgeIncomplete` reports the failed agencies together with the totals of the rest, so the
job still exits non-zero.
"""

import logging
from collections.abc import Awaitable, Callable
from typing import Any, Generic, TypeVar
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

log = logging.getLogger(__name__)
T = TypeVar("T")


class PurgeIncomplete(Exception, Generic[T]):
    """Some agencies failed; `partial` holds the totals of the agencies that succeeded."""

    def __init__(self, job: str, partial: T, failed: list[UUID]) -> None:
        super().__init__(f"{job}: {len(failed)} agencies failed")
        self.job = job
        self.partial = partial
        self.failed = failed


async def maintenance_agencies(engine: AsyncEngine, *, active_only: bool = False) -> list[UUID]:
    """Every workspace, or with `active_only` the ones that are not suspended (reminder jobs:
    spec 12, D14). Retention and archive jobs always take every workspace."""
    query = (
        "SELECT agencies_for_reminders()" if active_only else "SELECT agencies_for_maintenance()"
    )
    async with AsyncSession(engine) as db:
        async with db.begin():
            return list((await db.execute(text(query))).scalars())


def _log_failure(job: str, agency_id: UUID, exc: Exception) -> None:
    log.error(
        "retention purge failed for an agency",
        extra={
            "fields": {
                "job": job,
                "agency_id": str(agency_id),
                "error_type": type(exc).__name__,
            }
        },
    )


async def each_agency(
    engine: AsyncEngine,
    job: str,
    work: Callable[[AsyncSession, UUID], Awaitable[T]],
    *,
    after_commit: Callable[[UUID, T], Awaitable[None]] | None = None,
    active_only: bool = False,
) -> tuple[list[tuple[UUID, T]], list[UUID]]:
    """Run `work` for every agency in its own transaction; returns (results, failed ids).
    `after_commit` runs for each agency right after its transaction commits, before the next
    agency starts; if it fails, the agency counts as failed but its committed result stays.
    `active_only` leaves out suspended workspaces (the reminder jobs)."""
    done: list[tuple[UUID, T]] = []
    failed: list[UUID] = []
    for agency_id in await maintenance_agencies(engine, active_only=active_only):
        try:
            async with AsyncSession(engine) as db:
                async with db.begin():
                    result = await work(db, agency_id)
        except Exception as exc:  # noqa: BLE001 - one agency must not stop the others
            failed.append(agency_id)
            _log_failure(job, agency_id, exc)
            continue
        done.append((agency_id, result))
        if after_commit is not None:
            try:
                await after_commit(agency_id, result)
            except Exception as exc:  # noqa: BLE001 - one agency must not stop the others
                failed.append(agency_id)
                _log_failure(job, agency_id, exc)
    return done, failed


def raise_if_failed(job: str, partial: Any, failed: list[UUID]) -> None:
    if failed:
        raise PurgeIncomplete(job, partial, failed)
