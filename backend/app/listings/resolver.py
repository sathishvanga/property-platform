from uuid import UUID

from sqlalchemy import Select, select

from app.auth.deps import Ctx
from app.listings.models import Listing
from app.properties.models import PropertyLandlord


class ListingResolver:
    """Agency-wide for `listings.manage`; otherwise listings of properties the caller is a
    landlord of (landlords reach the listing routes through `listings.manage_own`, and
    applications use the same rule)."""

    def visible_ids(self, ctx: Ctx) -> Select[tuple[UUID]] | None:
        if ctx.has("listings.manage"):
            return None
        own = select(PropertyLandlord.property_id).where(PropertyLandlord.user_id == ctx.user_id)
        return select(Listing.id).where(Listing.property_id.in_(own))

    async def can_see(self, ctx: Ctx, resource_id: UUID) -> bool:
        stmt = select(Listing.id).where(Listing.id == resource_id)
        ids = self.visible_ids(ctx)
        if ids is not None:
            stmt = stmt.where(Listing.id.in_(ids))
        return (await ctx.db.execute(stmt)).first() is not None
