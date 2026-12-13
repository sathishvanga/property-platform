from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import exists, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.access.models import Agency


@dataclass(frozen=True)
class WorkspaceRow:
    id: UUID
    name: str
    kind: str
    public_label: str


async def owns_workspace(db: AsyncSession, user_id: UUID) -> bool:
    """Under the user scope the caller sees the agencies they hold a membership in, which
    always includes their own workspace (its owner membership is never deleted)."""
    stmt = select(exists().where(Agency.kind == "self_managed", Agency.owner_user_id == user_id))
    return bool((await db.execute(stmt)).scalar_one())


async def create_self_managed(
    db: AsyncSession, *, owner_user_id: UUID, name: str, public_label: str
) -> tuple[UUID, UUID]:
    """(agency_id, membership_id). Needs the transaction scoped to `owner_user_id`. Raises
    DBAPIError (SQLSTATE P0001, 'workspace_exists') if the owner already has a workspace."""
    row = (
        await db.execute(
            text("SELECT agency_id, membership_id FROM create_self_managed_workspace(:o, :n, :l)"),
            {"o": owner_user_id, "n": name, "l": public_label},
        )
    ).one()
    return row[0], row[1]


async def get_workspace(db: AsyncSession, agency_id: UUID) -> WorkspaceRow | None:
    stmt = select(Agency.id, Agency.name, Agency.kind, Agency.public_label).where(
        Agency.id == agency_id
    )
    row = (await db.execute(stmt)).one_or_none()
    return WorkspaceRow(*row) if row else None


async def update_workspace(db: AsyncSession, agency_id: UUID, values: dict[str, Any]) -> None:
    """Row-level security lets app_user update only the name and public label of the
    self-managed workspace it owns and is scoped to."""
    await db.execute(update(Agency).where(Agency.id == agency_id).values(**values))
