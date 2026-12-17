from uuid import UUID

from sqlalchemy import Select, or_, select

from app.auth.deps import Ctx
from app.issues.models import Issue
from app.properties.models import PropertyLandlord
from app.tenancies.models import TenancyTenant


class IssueResolver:
    """Agency-wide for `issues.manage` (the managing side); otherwise the issues of tenancies
    the caller is on, ended ones included (spec D22), and the issues of properties the caller is
    a landlord of (spec 6.1). Checked on every request, so a removed tenant or landlord loses
    access at once."""

    def visible_ids(self, ctx: Ctx) -> Select[tuple[UUID]] | None:
        if ctx.has("issues.manage"):
            return None
        as_tenant = select(TenancyTenant.tenancy_id).where(TenancyTenant.user_id == ctx.user_id)
        as_landlord = select(PropertyLandlord.property_id).where(
            PropertyLandlord.user_id == ctx.user_id
        )
        return select(Issue.id).where(
            or_(Issue.tenancy_id.in_(as_tenant), Issue.property_id.in_(as_landlord))
        )

    async def can_see(self, ctx: Ctx, resource_id: UUID) -> bool:
        stmt = select(Issue.id).where(Issue.id == resource_id)
        ids = self.visible_ids(ctx)
        if ids is not None:
            stmt = stmt.where(Issue.id.in_(ids))
        return (await ctx.db.execute(stmt)).first() is not None
