"""The Get started checklist (spec 12, D15). Every step is read from the workspace's own
records in the caller's scope; nothing is stored except the date the card was dismissed."""

from sqlalchemy import RowMapping, func, text, update

from app.access.models import Agency
from app.auth.deps import Ctx
from app.core.errors import NotFound
from app.workspaces import repository as repo
from app.workspaces.schemas import GettingStartedOut, GettingStartedStep

AGENCY_STEPS = ("details", "team", "landlord", "property", "tenancy", "listing")
OWNER_STEPS = ("property", "tenancy", "listing")
CHECKS = {
    "team": (
        "SELECT count(DISTINCT m.user_id) >= 2 FROM memberships m "
        "JOIN roles r ON r.id = m.role_id WHERE m.agency_id = :a AND m.status <> 'removed' "
        "AND r.key IN ('agency_admin', 'agency_staff')"
    ),
    "landlord": (
        "SELECT EXISTS (SELECT 1 FROM memberships m JOIN roles r ON r.id = m.role_id "
        "WHERE m.agency_id = :a AND m.status <> 'removed' AND r.key = 'landlord')"
    ),
    "property": "SELECT EXISTS (SELECT 1 FROM properties WHERE agency_id = :a)",
    "tenancy": (
        "SELECT EXISTS (SELECT 1 FROM tenancies WHERE agency_id = :a "
        "AND (activated_at IS NOT NULL OR status = 'active'))"
    ),
    "listing": (
        "SELECT EXISTS (SELECT 1 FROM listings WHERE agency_id = :a AND published_at IS NOT NULL)"
    ),
}


def _details_done(row: RowMapping) -> bool:
    return bool(
        row["contact_email"]
        and row["contact_phone"]
        and row["office_postcode"]
        and row["redress_scheme"]
        and row["cmp_state"] != "not_recorded"
        and row["fees_url"]
    )


async def getting_started(ctx: Ctx) -> GettingStartedOut:
    row = await repo.get_agency_row(ctx.db, ctx.agency_id)
    if row is None:  # pragma: no cover - the caller's own scoped agency is always visible
        raise NotFound("workspace not found")
    steps = []
    for key in AGENCY_STEPS if ctx.agency_kind == "agency" else OWNER_STEPS:
        if key == "details":
            done = _details_done(row)
        else:
            done = bool((await ctx.db.execute(text(CHECKS[key]), {"a": ctx.agency_id})).scalar())
        steps.append(GettingStartedStep(key=key, done=done))
    return GettingStartedOut(dismissed=row["checklist_dismissed_at"] is not None, steps=steps)


async def dismiss(ctx: Ctx) -> None:
    """Hides the Home card for everyone who manages this workspace; the page stays."""
    await ctx.db.execute(
        update(Agency)
        .where(Agency.id == ctx.agency_id, Agency.checklist_dismissed_at.is_(None))
        .values(checklist_dismissed_at=func.now())
    )
