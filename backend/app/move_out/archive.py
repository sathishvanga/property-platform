"""Archive (spec 9, D12 and D16): an ended tenancy becomes read-only history. By the managing
side at any time after the end, or by the daily job `move_out_archive_days` after the last day.
Never undone. Archiving removes the `tenant` membership of each tenant who has no other active,
or ended and not archived, tenancy in the workspace. Retention is not changed."""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.access.service import audit, remove_role_membership
from app.auth.deps import Ctx
from app.core.errors import Conflict
from app.tenancies import repository as repo
from app.tenancies.service import ARCHIVED, _locked

NOT_ENDED = "Only an ended tenancy can be archived"


async def archive_row(db: AsyncSession, row: repo.TenancyRow, *, actor: UUID | None) -> list[str]:
    """Archive a locked, ended tenancy; returns the user ids whose membership was removed."""
    await repo.mark_archived(db, row.id, actor)
    removed: list[str] = []
    for t in await repo.list_tenants(db, row.id):
        if t.user_id is None:  # pragma: no cover - activation links every invite row
            continue
        if await repo.has_other_current_tenancy(db, user_id=t.user_id, exclude_tenancy_id=row.id):
            continue
        if await remove_role_membership(
            db, agency_id=row.agency_id, user_id=t.user_id, role_key="tenant"
        ):
            removed.append(str(t.user_id))
    await audit(
        db,
        agency_id=row.agency_id,
        actor_user_id=actor,
        action="tenancy.archive",
        outcome="allowed",
        target_type="tenancy",
        target_id=str(row.id),
        metadata={"removed_tenant_memberships": removed, "by_job": actor is None},
    )
    return removed


async def archive(ctx: Ctx, tenancy_id: UUID) -> None:
    row = await _locked(ctx, tenancy_id)
    if row.archived_at is not None:
        raise Conflict(ARCHIVED)
    if row.status != "ended":
        raise Conflict(NOT_ENDED)
    await archive_row(ctx.db, row, actor=ctx.user_id)
