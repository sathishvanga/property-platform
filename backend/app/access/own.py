"""Landlords acting on their own properties through an `_own` permission (migration 0012).

A route that accepts `properties.manage_own` or `listings.manage_own` relies on the resolvers
for the per-record rule: without the agency-wide permission a caller only sees the properties
(and their listings) they are a landlord of. `require_own_resource` adds the audit row for a
refused attempt, so a landlord reaching for someone else's record leaves the same trail as any
other denial.
"""

from uuid import UUID

from app.access.resources import require_resource
from app.access.service import OWN_PERMISSIONS, audit
from app.auth.deps import Ctx
from app.core.errors import NotFound


def acts_as_own(ctx: Ctx, agency_wide: str) -> bool:
    """True when the caller reaches the route only through the `_own` variant."""
    return not ctx.has(agency_wide) and ctx.has(OWN_PERMISSIONS[agency_wide])


async def require_own_resource(
    ctx: Ctx, kind: str, resource_id: UUID, *, agency_wide: str, action: str
) -> None:
    """`require_resource`, plus a committed denied audit row when a caller acting through the
    `_own` permission is refused. Call it before any write in the request."""
    try:
        await require_resource(ctx, kind, resource_id)
    except NotFound:
        if acts_as_own(ctx, agency_wide):
            await audit(
                ctx.db,
                agency_id=ctx.agency_id,
                actor_user_id=ctx.user_id,
                action=action,
                outcome="denied",
                target_type=kind,
                target_id=str(resource_id),
                metadata={"reason": "not_landlord"},
            )
            await ctx.db.commit()
        raise
