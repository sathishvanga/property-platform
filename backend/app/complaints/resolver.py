from typing import Literal
from uuid import UUID

from sqlalchemy import Select, and_, or_, select

from app.auth.deps import Ctx
from app.complaints.models import Complaint
from app.properties.models import PropertyLandlord
from app.tenancies.models import TenancyTenant

Visibility = Literal["full", "summary"]


def _on_tenancy(ctx: Ctx) -> Select[tuple[UUID]]:
    return select(TenancyTenant.tenancy_id).where(TenancyTenant.user_id == ctx.user_id)


def _landlord_of(ctx: Ctx) -> Select[tuple[UUID]]:
    return select(PropertyLandlord.property_id).where(PropertyLandlord.user_id == ctx.user_id)


class ComplaintResolver:
    """A visibility level, not just yes or no (spec 6.1): `full` for `complaints.manage` and
    for the complainant while they are still on the tenancy, `summary` for landlords of the
    property, none (404) for everyone else, co-tenants included (spec D13)."""

    def visible_ids(self, ctx: Ctx) -> Select[tuple[UUID]] | None:
        if ctx.has("complaints.manage"):
            return None
        return select(Complaint.id).where(
            or_(
                and_(
                    Complaint.complainant_user_id == ctx.user_id,
                    Complaint.tenancy_id.in_(_on_tenancy(ctx)),
                ),
                Complaint.property_id.in_(_landlord_of(ctx)),
            )
        )

    async def can_see(self, ctx: Ctx, resource_id: UUID) -> bool:
        return await self.level(ctx, resource_id) is not None

    async def level(self, ctx: Ctx, resource_id: UUID) -> Visibility | None:
        stmt = select(Complaint.id).where(Complaint.id == resource_id)
        if ctx.has("complaints.manage"):
            return "full" if (await ctx.db.execute(stmt)).first() is not None else None
        complainant = and_(
            Complaint.complainant_user_id == ctx.user_id,
            Complaint.tenancy_id.in_(_on_tenancy(ctx)),
        )
        if (await ctx.db.execute(stmt.where(complainant))).first() is not None:
            return "full"
        landlord = Complaint.property_id.in_(_landlord_of(ctx))
        if (await ctx.db.execute(stmt.where(landlord))).first() is not None:
            return "summary"
        return None
