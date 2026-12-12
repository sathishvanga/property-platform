from uuid import UUID

from sqlalchemy import Select, select

from app.auth.deps import Ctx
from app.properties.models import Property, PropertyLandlord


class PropertyResolver:
    """Agency-wide for `properties.manage`; otherwise the properties the caller is a landlord of.

    Tenants have no `properties.view`; they see property details through their tenancy.
    """

    def visible_ids(self, ctx: Ctx) -> Select[tuple[UUID]] | None:
        if ctx.has("properties.manage"):
            return None
        return select(PropertyLandlord.property_id).where(PropertyLandlord.user_id == ctx.user_id)

    async def can_see(self, ctx: Ctx, resource_id: UUID) -> bool:
        stmt = select(Property.id).where(Property.id == resource_id)
        ids = self.visible_ids(ctx)
        if ids is not None:
            stmt = stmt.where(Property.id.in_(ids))
        return (await ctx.db.execute(stmt)).first() is not None
