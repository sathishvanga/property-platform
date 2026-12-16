from uuid import UUID

from sqlalchemy import Select, or_, select

from app.agreements.models import Agreement
from app.auth.deps import Ctx
from app.properties.models import PropertyLandlord
from app.tenancies.models import Tenancy, TenancyTenant


class AgreementResolver:
    """Agency-wide for `agreements.manage`; otherwise the agreements of tenancies the caller is
    a tenant of (so a removed tenant loses access at once), plus those of properties the caller
    is a landlord of (spec section 5)."""

    def visible_ids(self, ctx: Ctx) -> Select[tuple[UUID]] | None:
        if ctx.has("agreements.manage"):
            return None
        as_tenant = select(TenancyTenant.tenancy_id).where(TenancyTenant.user_id == ctx.user_id)
        as_landlord = select(Tenancy.id).where(
            Tenancy.property_id.in_(
                select(PropertyLandlord.property_id).where(PropertyLandlord.user_id == ctx.user_id)
            )
        )
        return select(Agreement.id).where(
            or_(Agreement.tenancy_id.in_(as_tenant), Agreement.tenancy_id.in_(as_landlord))
        )

    async def can_see(self, ctx: Ctx, resource_id: UUID) -> bool:
        stmt = select(Agreement.id).where(Agreement.id == resource_id)
        ids = self.visible_ids(ctx)
        if ids is not None:
            stmt = stmt.where(Agreement.id.in_(ids))
        return (await ctx.db.execute(stmt)).first() is not None
