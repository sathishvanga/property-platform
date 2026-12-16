from uuid import UUID

from sqlalchemy import Select, and_, or_, select

from app.auth.deps import Ctx
from app.messages.models import Conversation
from app.properties.models import PropertyLandlord
from app.tenancies.models import TenancyTenant


class ConversationResolver:
    """Agency-wide for `messages.manage` (the managing side, spec D1); otherwise tenancy
    conversations of tenancies the caller is on, and property conversations of properties the
    caller is a landlord of (spec 6.1). Checked on every request, so a removed tenant or
    landlord loses access at once (spec D4). Landlords never see tenancy conversations and
    tenants never see property conversations."""

    def visible_ids(self, ctx: Ctx) -> Select[tuple[UUID]] | None:
        if ctx.has("messages.manage"):
            return None
        as_tenant = select(TenancyTenant.tenancy_id).where(TenancyTenant.user_id == ctx.user_id)
        as_landlord = select(PropertyLandlord.property_id).where(
            PropertyLandlord.user_id == ctx.user_id
        )
        return select(Conversation.id).where(
            or_(
                and_(Conversation.kind == "tenancy", Conversation.tenancy_id.in_(as_tenant)),
                and_(Conversation.kind == "property", Conversation.property_id.in_(as_landlord)),
            )
        )

    async def can_see(self, ctx: Ctx, resource_id: UUID) -> bool:
        stmt = select(Conversation.id).where(Conversation.id == resource_id)
        ids = self.visible_ids(ctx)
        if ids is not None:
            stmt = stmt.where(Conversation.id.in_(ids))
        return (await ctx.db.execute(stmt)).first() is not None
