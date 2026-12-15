"""Workspaces: a self-managed workspace is an `agencies` row of kind `self_managed` that its
owner manages with the `owner_landlord` role (spec section 4.1)."""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.access.service import audit
from app.auth.deps import Ctx, UserCtx
from app.core.db import set_db_scope
from app.core.errors import Conflict, NotFound
from app.marketplace.sync import sync_agency_listings
from app.workspaces import repository as repo
from app.workspaces.schemas import WorkspaceOut

# create_self_managed_workspace raises this (with the message below) for a second workspace,
# including when it loses the one-per-owner index race.
WORKSPACE_EXISTS_SQLSTATE = "P0001"
WORKSPACE_EXISTS_MESSAGE = "workspace_exists"


class WorkspaceExists(Conflict):
    type_ = "workspace-exists"
    title = "You already have your own workspace"


@dataclass(frozen=True)
class WorkspaceCreated:
    workspace: WorkspaceOut
    membership_id: UUID


def _message(orig: object) -> str:
    """The driver's message without the "<class ...>: " prefix SQLAlchemy's adapter adds."""
    text = str(orig)
    return text.split(": ", 1)[1] if text.startswith("<class") else text


def _is_workspace_exists(exc: DBAPIError) -> bool:
    orig = exc.orig
    return (
        getattr(orig, "sqlstate", None) == WORKSPACE_EXISTS_SQLSTATE
        and _message(orig) == WORKSPACE_EXISTS_MESSAGE
    )


# Roles that may see the private workspace name; everyone else gets the public label.
NAME_VISIBLE_ROLES = ("owner_landlord", "landlord")


async def _workspace(
    db: AsyncSession, agency_id: UUID, role_key: str | None = None
) -> WorkspaceOut:
    row = await repo.get_workspace(db, agency_id)
    if row is None:  # pragma: no cover - the caller's own scoped agency is always visible
        raise NotFound("workspace not found")
    private = (
        row.kind == "self_managed" and role_key is not None and role_key not in NAME_VISIBLE_ROLES
    )
    return WorkspaceOut(
        id=row.id,
        name=row.public_label if private else row.name,
        kind=row.kind,
        public_label=row.public_label,
    )


async def create_workspace(ctx: UserCtx, *, name: str, public_label: str) -> WorkspaceCreated:
    """Create the caller's self-managed workspace and active `owner_landlord` membership.
    Does not change the session's active membership (the app switches to it next)."""
    if await repo.owns_workspace(ctx.db, ctx.user_id):
        raise WorkspaceExists("You already have your own workspace")
    try:
        async with ctx.db.begin_nested():
            agency_id, membership_id = await repo.create_self_managed(
                ctx.db, owner_user_id=ctx.user_id, name=name, public_label=public_label
            )
    except DBAPIError as exc:  # a concurrent creation won the race
        if not _is_workspace_exists(exc):
            raise
        raise WorkspaceExists("You already have your own workspace") from exc
    await set_db_scope(ctx.db, agency_id=agency_id, user_id=ctx.user_id)
    await audit(
        ctx.db,
        agency_id=agency_id,
        actor_user_id=ctx.user_id,
        action="workspace.create",
        outcome="allowed",
        target_type="agency",
        target_id=str(agency_id),
        metadata={"membership_id": str(membership_id)},
    )
    return WorkspaceCreated(await _workspace(ctx.db, agency_id), membership_id)


async def get_current_workspace(ctx: Ctx) -> WorkspaceOut:
    return await _workspace(ctx.db, ctx.agency_id, ctx.role_key)


async def update_current_workspace(
    ctx: Ctx, *, name: str | None, public_label: str | None
) -> WorkspaceOut:
    """`WorkspaceUpdate` guarantees at least one non-null field."""
    values = {k: v for k, v in (("name", name), ("public_label", public_label)) if v is not None}
    await repo.update_workspace(ctx.db, ctx.agency_id, values)
    if "public_label" in values:  # the advertiser label of every marketplace listing
        await sync_agency_listings(ctx.db, ctx.agency_id)
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action="workspace.update",
        outcome="allowed",
        target_type="agency",
        target_id=str(ctx.agency_id),
        metadata={"fields": sorted(values)},
    )
    return await _workspace(ctx.db, ctx.agency_id)
