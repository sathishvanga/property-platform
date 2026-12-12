from uuid import UUID

from sqlalchemy import Select, or_, select

from app.applications.models import Application, ApplicationPerson
from app.auth.deps import Ctx
from app.properties.models import PropertyLandlord


class ApplicationResolver:
    """Agency-wide for `applications.review`; otherwise applications the caller is a person on
    (applicants), plus applications for properties the caller is a landlord of."""

    def visible_ids(self, ctx: Ctx) -> Select[tuple[UUID]] | None:
        if ctx.has("applications.review"):
            return None
        as_person = select(ApplicationPerson.application_id).where(
            ApplicationPerson.user_id == ctx.user_id
        )
        as_landlord = select(PropertyLandlord.property_id).where(
            PropertyLandlord.user_id == ctx.user_id
        )
        return select(Application.id).where(
            or_(Application.id.in_(as_person), Application.property_id.in_(as_landlord))
        )

    async def can_see(self, ctx: Ctx, resource_id: UUID) -> bool:
        stmt = select(Application.id).where(Application.id == resource_id)
        ids = self.visible_ids(ctx)
        if ids is not None:
            stmt = stmt.where(Application.id.in_(ids))
        return (await ctx.db.execute(stmt)).first() is not None
