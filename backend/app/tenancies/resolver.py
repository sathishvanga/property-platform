from uuid import UUID

from sqlalchemy import Select, or_, select

from app.auth.deps import Ctx
from app.properties.models import PropertyLandlord
from app.tenancies.models import Tenancy, TenancyTenant


class TenancyResolver:
    """Agency-wide for `tenancies.manage`; otherwise tenancies the caller is a tenant of, plus
    tenancies of properties the caller is a landlord of."""

    def visible_ids(self, ctx: Ctx) -> Select[tuple[UUID]] | None:
        if ctx.has("tenancies.manage"):
            return None
        as_tenant = select(TenancyTenant.tenancy_id).where(TenancyTenant.user_id == ctx.user_id)
        as_landlord = select(PropertyLandlord.property_id).where(
            PropertyLandlord.user_id == ctx.user_id
        )
        return select(Tenancy.id).where(
            or_(Tenancy.id.in_(as_tenant), Tenancy.property_id.in_(as_landlord))
        )

    async def can_see(self, ctx: Ctx, resource_id: UUID) -> bool:
        stmt = select(Tenancy.id).where(Tenancy.id == resource_id)
        ids = self.visible_ids(ctx)
        if ids is not None:
            stmt = stmt.where(Tenancy.id.in_(ids))
        return (await ctx.db.execute(stmt)).first() is not None
