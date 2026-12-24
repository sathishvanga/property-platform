"""Workspaces: a self-managed workspace is an `agencies` row of kind `self_managed` that its
owner manages with the `owner_landlord` role (spec section 4.1)."""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.access.service import audit
from app.auth.deps import Ctx, UserCtx
from app.core.db import set_db_scope
from app.core.db_errors import raised_word
from app.core.errors import BadRequest, Conflict, NotFound
from app.marketplace.sync import sync_agency_listings
from app.workspaces import repository as repo
from app.workspaces.schemas import WorkspaceDetailsOut, WorkspaceOut, WorkspaceUpdate

# create_self_managed_workspace raises this word (SQLSTATE P0001) for a second workspace,
# including when it loses the one-per-owner index race.
WORKSPACE_EXISTS_MESSAGE = "workspace_exists"
DETAIL_FIELDS = tuple(WorkspaceDetailsOut.model_fields)
NAME_FIELDS = frozenset({"name", "public_label"})
TERMS_AGENCY_ONLY_MESSAGE = "Only an agency accepts the terms here"
AGENCY_ONLY_MESSAGE = "Only an agency has contact and scheme details"
NOT_REFUSED_MESSAGE = "Your agency is not waiting on a decision you can ask about."


class WorkspaceExists(Conflict):
    type_ = "workspace-exists"
    title = "You already have your own workspace"


@dataclass(frozen=True)
class WorkspaceCreated:
    workspace: WorkspaceOut
    membership_id: UUID


def _is_workspace_exists(exc: DBAPIError) -> bool:
    return raised_word(exc) == WORKSPACE_EXISTS_MESSAGE


# Roles that may see the private workspace name; everyone else gets the public label.
NAME_VISIBLE_ROLES = ("owner_landlord", "landlord")


async def _workspace(
    db: AsyncSession, agency_id: UUID, role_key: str | None = None, *, details: bool = False
) -> WorkspaceOut:
    row = await repo.get_agency_row(db, agency_id)
    if row is None:  # pragma: no cover - the caller's own scoped agency is always visible
        raise NotFound("workspace not found")
    private = (
        row["kind"] == "self_managed"
        and role_key is not None
        and role_key not in NAME_VISIBLE_ROLES
    )
    return WorkspaceOut(
        id=row["id"],
        name=row["public_label"] if private else row["name"],
        kind=row["kind"],
        public_label=row["public_label"],
        status=row["status"],
        advertising_status=row["advertising_status"],
        details=WorkspaceDetailsOut(**{f: row[f] for f in DETAIL_FIELDS}) if details else None,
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
    # The creator manages the workspace, so the answer is what GET /workspaces/current gives.
    return WorkspaceCreated(await _workspace(ctx.db, agency_id, details=True), membership_id)


async def get_current_workspace(ctx: Ctx) -> WorkspaceOut:
    return await _workspace(
        ctx.db, ctx.agency_id, ctx.role_key, details=ctx.has("workspace.manage")
    )


async def update_current_workspace(ctx: Ctx, body: WorkspaceUpdate) -> WorkspaceOut:
    """`WorkspaceUpdate` guarantees at least one field. A changed name on listings sends the
    workspace back to review: the trigger `agencies_label_review` does that, not this code."""
    values = body.model_dump(exclude_unset=True)
    if ctx.agency_kind != "agency" and values.keys() - NAME_FIELDS:
        raise BadRequest(AGENCY_ONLY_MESSAGE)
    if "contact_email" in values:
        values["contact_email"] = str(values["contact_email"]).lower()
    if "cmp_state" in values:  # the pair is always written together (agencies_cmp_scheme)
        values.setdefault("cmp_scheme", None)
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
    return await _workspace(ctx.db, ctx.agency_id, details=True)


async def request_review(ctx: Ctx) -> WorkspaceOut:
    """Refused back to waiting, so an operator looks again (spec 12, section 5.2)."""
    try:
        async with ctx.db.begin_nested():
            await repo.request_review(ctx.db, ctx.agency_id)
    except DBAPIError as exc:
        if raised_word(exc) == "not_refused":
            raise Conflict(NOT_REFUSED_MESSAGE) from exc
        raise
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action="workspace.review_request",
        outcome="allowed",
        target_type="agency",
        target_id=str(ctx.agency_id),
    )
    return await _workspace(ctx.db, ctx.agency_id, details=True)


async def accept_terms(ctx: Ctx, *, terms_version: str) -> WorkspaceOut:
    """Record that an admin accepted the terms, for an agency that has no acceptance yet (one
    an operator made; spec 12, D88). A second acceptance changes nothing and is not audited."""
    if ctx.agency_kind != "agency":
        raise BadRequest(TERMS_AGENCY_ONLY_MESSAGE)
    if await repo.accept_terms(ctx.db, terms_version):
        await audit(
            ctx.db,
            agency_id=ctx.agency_id,
            actor_user_id=ctx.user_id,
            action="agency.accept_terms",
            outcome="allowed",
            target_type="agency",
            target_id=str(ctx.agency_id),
            metadata={"terms_version": terms_version},
        )
    return await _workspace(ctx.db, ctx.agency_id, details=True)
