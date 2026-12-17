from typing import Literal
from uuid import UUID

from sqlalchemy import ColumnElement, Select, and_, or_, select

from app.auth.deps import Ctx
from app.inspections.models import Inspection
from app.properties.models import PropertyLandlord
from app.tenancies.models import TenancyTenant

Level = Literal["manage", "landlord", "tenant"]


def landlord_of(ctx: Ctx) -> Select[tuple[UUID]]:
    return select(PropertyLandlord.property_id).where(PropertyLandlord.user_id == ctx.user_id)


def tenant_of(ctx: Ctx) -> Select[tuple[UUID]]:
    return select(TenancyTenant.tenancy_id).where(TenancyTenant.user_id == ctx.user_id)


def proposed() -> ColumnElement[bool]:
    """A visit has been proposed to the tenants: only scheduling sets the planned date."""
    return Inspection.planned_on.is_not(None)


class InspectionResolver:
    """A level, not just yes or no (spec 6.1): `manage` for holders of `inspections.manage`,
    `landlord` for a landlord of the property, `tenant` for someone on the inspection's tenancy
    once a visit has been proposed (`planned_on` is set: a request, and a request that was
    declined, never reach the tenants), none (404) otherwise. Read on every request, so a
    removed tenant or landlord loses access at once."""

    def visible_ids(self, ctx: Ctx) -> Select[tuple[UUID]] | None:
        if ctx.has("inspections.manage"):
            return None
        return select(Inspection.id).where(
            or_(
                Inspection.property_id.in_(landlord_of(ctx)),
                and_(Inspection.tenancy_id.in_(tenant_of(ctx)), proposed()),
            )
        )

    async def can_see(self, ctx: Ctx, resource_id: UUID) -> bool:
        return await self.level(ctx, resource_id) is not None

    async def level(self, ctx: Ctx, resource_id: UUID) -> Level | None:
        stmt = select(Inspection.id).where(Inspection.id == resource_id)
        if ctx.has("inspections.manage"):
            return "manage" if (await ctx.db.execute(stmt)).first() is not None else None
        landlord = Inspection.property_id.in_(landlord_of(ctx))
        if (await ctx.db.execute(stmt.where(landlord))).first() is not None:
            return "landlord"
        tenant = and_(Inspection.tenancy_id.in_(tenant_of(ctx)), proposed())
        if (await ctx.db.execute(stmt.where(tenant))).first() is not None:
            return "tenant"
        return None
