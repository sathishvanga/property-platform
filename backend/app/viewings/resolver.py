from uuid import UUID

from sqlalchemy import Select, or_, select

from app.auth.deps import Ctx
from app.properties.models import PropertyLandlord
from app.viewings.models import Viewing


class ViewingResolver:
    """Agency-wide for `viewings.manage`; otherwise the viewings the caller requested, plus the
    viewings of properties the caller is a landlord of (spec 6.1)."""

    def visible_ids(self, ctx: Ctx) -> Select[tuple[UUID]] | None:
        if ctx.has("viewings.manage"):
            return None
        as_landlord = select(PropertyLandlord.property_id).where(
            PropertyLandlord.user_id == ctx.user_id
        )
        return select(Viewing.id).where(
            or_(Viewing.requester_user_id == ctx.user_id, Viewing.property_id.in_(as_landlord))
        )

    async def can_see(self, ctx: Ctx, resource_id: UUID) -> bool:
        stmt = select(Viewing.id).where(Viewing.id == resource_id)
        ids = self.visible_ids(ctx)
        if ids is not None:
            stmt = stmt.where(Viewing.id.in_(ids))
        return (await ctx.db.execute(stmt)).first() is not None
