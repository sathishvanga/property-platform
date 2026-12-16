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


async def maintenance_agencies(engine: AsyncEngine) -> list[UUID]:
    async with AsyncSession(engine) as db:
        async with db.begin():
            return list((await db.execute(text("SELECT agencies_for_maintenance()"))).scalars())


async def each_agency(
    engine: AsyncEngine, job: str, work: Callable[[AsyncSession, UUID], Awaitable[T]]
) -> tuple[list[tuple[UUID, T]], list[UUID]]:
    """Run `work` for every agency in its own transaction; returns (results, failed ids)."""
    done: list[tuple[UUID, T]] = []
    failed: list[UUID] = []
    for agency_id in await maintenance_agencies(engine):
        try:
            async with AsyncSession(engine) as db:
                async with db.begin():
                    result = await work(db, agency_id)
        except Exception as exc:  # noqa: BLE001 - one agency must not stop the others
            failed.append(agency_id)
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
            continue
        done.append((agency_id, result))
    return done, failed


def raise_if_failed(job: str, partial: Any, failed: list[UUID]) -> None:
    if failed:
        raise PurgeIncomplete(job, partial, failed)
