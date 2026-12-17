"""How people appear on issues and complaints (spec 6.3): names and role labels. "Agent" in an
agency, "Owner" in a self-managed workspace, for anyone who holds or held a managing role in
the workspace; otherwise "Landlord" for a landlord of the property and "Tenant" for everyone
else. Erased people show as "Erased person"."""

from typing import Literal
from uuid import UUID

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.access.models import Membership, Permission, User, role_permissions
from app.auth.deps import Ctx
from app.core.display import display_name
from app.properties.models import PropertyLandlord

RoleLabel = Literal["Agent", "Owner", "Landlord", "Tenant"]
# Every role holding this is the managing side (agency admins and staff, workspace owners).
MANAGING_PERMISSION = "issues.manage"


def managing_label(ctx: Ctx) -> RoleLabel:
    return "Owner" if ctx.agency_kind == "self_managed" else "Agent"


def managing_side_name(ctx: Ctx) -> str:
    """ "the agency" or "the owner", for sentences shown to tenants and landlords."""
    return "the owner" if ctx.agency_kind == "self_managed" else "the agency"


def _managing_roles(permission: str) -> Select[tuple[int]]:
    return (
        select(role_permissions.c.role_id)
        .join(Permission, Permission.id == role_permissions.c.permission_id)
        .where(Permission.key == permission)
    )


async def staff_ids(db: AsyncSession, agency_id: UUID, user_ids: set[UUID]) -> set[UUID]:
    """Of `user_ids`, those who hold or held a managing role in the workspace (any membership
    status, so a former staff member is still labelled as the agent)."""
    if not user_ids:
        return set()
    rows = await db.execute(
        select(Membership.user_id).where(
            Membership.agency_id == agency_id,
            Membership.user_id.in_(user_ids),
            Membership.role_id.in_(_managing_roles(MANAGING_PERMISSION)),
        )
    )
    return set(rows.scalars())


def active_holders(permission: str, agency_id: UUID) -> Select[tuple[UUID]]:
    """Users with an active membership in the workspace whose role holds `permission` and who
    are not erased."""
    return (
        select(Membership.user_id)
        .join(role_permissions, role_permissions.c.role_id == Membership.role_id)
        .join(Permission, Permission.id == role_permissions.c.permission_id)
        .join(User, User.id == Membership.user_id)
        .where(
            Membership.agency_id == agency_id,
            Membership.status == "active",
            Permission.key == permission,
            User.erased_at.is_(None),
        )
    )


async def is_active_holder(
    db: AsyncSession, agency_id: UUID, user_id: UUID, permission: str
) -> bool:
    found = await db.execute(
        active_holders(permission, agency_id).where(Membership.user_id == user_id).limit(1)
    )
    return found.first() is not None


async def landlord_ids(db: AsyncSession, property_id: UUID, user_ids: set[UUID]) -> set[UUID]:
    if not user_ids:
        return set()
    rows = await db.execute(
        select(PropertyLandlord.user_id).where(
            PropertyLandlord.property_id == property_id, PropertyLandlord.user_id.in_(user_ids)
        )
    )
    return set(rows.scalars())


class People:
    """Names and labels for a set of users on one record, loaded in two queries."""

    def __init__(
        self,
        ctx: Ctx,
        names: dict[UUID, tuple[str, bool]],
        staff: set[UUID],
        landlords: set[UUID],
    ) -> None:
        self._ctx = ctx
        self._names = names
        self._staff = staff
        self._landlords = landlords

    def name(self, user_id: UUID | None) -> str:
        if user_id is None or user_id not in self._names:
            return ""
        full_name, erased = self._names[user_id]
        return display_name(full_name, erased=erased)

    def label(self, user_id: UUID) -> RoleLabel:
        if user_id in self._staff:
            return managing_label(self._ctx)
        return "Landlord" if user_id in self._landlords else "Tenant"


async def load_people(ctx: Ctx, property_id: UUID, user_ids: set[UUID | None]) -> People:
    ids = {u for u in user_ids if u is not None}
    names: dict[UUID, tuple[str, bool]] = {}
    if ids:
        rows = await ctx.db.execute(
            select(User.id, User.full_name, User.erased_at.is_not(None)).where(User.id.in_(ids))
        )
        names = {r[0]: (r[1], r[2]) for r in rows}
    return People(
        ctx,
        names,
        await staff_ids(ctx.db, ctx.agency_id, ids),
        await landlord_ids(ctx.db, property_id, ids),
    )
