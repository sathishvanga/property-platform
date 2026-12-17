"""Per-workspace reference numbers (spec D9 and 5.1), e.g. ISS-00042 and CMP-00007."""

from uuid import UUID

from sqlalchemy import literal_column
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.cases.models import REFERENCE_PREFIXES, RecordCounter


async def next_reference(db: AsyncSession, agency_id: UUID, kind: str) -> int:
    """The next number for `kind` in the workspace, taken inside the creating transaction: the
    counter row serialises concurrent reports. A rolled-back report leaves a gap, which is
    acceptable (spec section 12)."""
    stmt = (
        pg_insert(RecordCounter)
        .values(agency_id=agency_id, kind=kind, last_value=1)
        .on_conflict_do_update(
            index_elements=["agency_id", "kind"],
            set_={"last_value": literal_column("record_counters.last_value") + 1},
        )
        .returning(RecordCounter.last_value)
    )
    value: int = (await db.execute(stmt)).scalar_one()
    return value


def format_reference(kind: str, number: int) -> str:
    return f"{REFERENCE_PREFIXES[kind]}-{number:05d}"
