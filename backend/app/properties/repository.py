from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    ColumnElement,
    Select,
    and_,
    case,
    delete,
    exists,
    func,
    insert,
    literal,
    or_,
    select,
    true,
    tuple_,
    update,
)
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.access.models import Agency, Membership, Permission, Role, User, role_permissions
from app.access.shown import shown_email, shown_name
from app.core.display import ERASED_PERSON
from app.properties.models import Property, PropertyLandlord
from app.tenancies.models import Tenancy, TenancyTenant, last_day

# Roles that make a person a landlord member: owner_landlord is the owner of a self-managed
# workspace, who is the primary landlord of every property they create there.
LANDLORD_ROLE_KEYS = ("landlord", "owner_landlord")

# Must stay identical to the expression of the trigram index in migration 0005.
SEARCH_TEXT = (
    func.coalesce(Property.reference, "")
    + " "
    + Property.address_line1
    + " "
    + func.coalesce(Property.address_line2, "")
    + " "
    + Property.town
    + " "
    + Property.postcode
)


@dataclass(frozen=True)
class PropertyRow:
    id: UUID
    agency_id: UUID
    reference: str | None
    address_line1: str
    address_line2: str | None
    town: str
    postcode: str
    jurisdiction: str
    property_type: str
    bedrooms: int
    bathrooms: int
    furnishing: str
    approval_authority: str
    archived_at: datetime | None
    created_at: datetime
    updated_at: datetime


_PROPERTY_COLUMNS = (
    Property.id,
    Property.agency_id,
    Property.reference,
    Property.address_line1,
    Property.address_line2,
    Property.town,
    Property.postcode,
    Property.jurisdiction,
    Property.property_type,
    Property.bedrooms,
    Property.bathrooms,
    Property.furnishing,
    Property.approval_authority,
    Property.archived_at,
    Property.created_at,
    Property.updated_at,
)


@dataclass(frozen=True)
class PropertyListRow:
    id: UUID
    address_line1: str
    town: str
    postcode: str
    occupancy: str
    let_from: date | None
    rent_pence: int | None
    rent_frequency: str | None
    lead_tenant_name: str | None
    archived_at: datetime | None
    created_at: datetime


@dataclass(frozen=True)
class TenancySummaryRow:
    id: UUID
    status: str
    start_date: date
    end_date: date | None
    rent_pence: int
    rent_frequency: str
    lead_tenant_name: str | None
    ended_on: date | None


@dataclass(frozen=True)
class AccessMemberRow:
    full_name: str
    erased: bool
    role_key: str


@dataclass(frozen=True)
class LandlordRow:
    user_id: UUID
    full_name: str
    email: str
    erased: bool
    is_primary: bool
    membership_status: str | None
    created_at: datetime


def _covers_today() -> ColumnElement[bool]:
    return and_(
        Tenancy.start_date <= func.current_date(),
        or_(last_day().is_(None), last_day() >= func.current_date()),
    )


def occupancy_expr() -> ColumnElement[str]:
    """'occupied' when an active tenancy covers today, else 'vacant'. Correlates to Property."""
    covering = exists().where(
        Tenancy.property_id == Property.id,
        Tenancy.status == "active",
        _covers_today(),
    )
    return case((covering, literal("occupied")), else_=literal("vacant"))


def let_from_expr() -> ColumnElement[Any]:
    """The first day of the next active tenancy that starts after today. Correlates to
    Property."""
    return (
        select(func.min(Tenancy.start_date))
        .where(
            Tenancy.property_id == Property.id,
            Tenancy.status == "active",
            Tenancy.start_date > func.current_date(),
        )
        .scalar_subquery()
    )


def lead_tenant_name_expr(tenancy_id: Any) -> ColumnElement[str]:
    """Display name of a tenancy's lead tenant (invite name for a pending invite)."""
    return (
        select(
            case(
                (User.erased_at.is_not(None), literal(ERASED_PERSON)),
                else_=func.coalesce(
                    shown_name(TenancyTenant.agency_id, TenancyTenant.user_id),
                    TenancyTenant.invite_full_name,
                ),
            )
        )
        .select_from(TenancyTenant)
        .outerjoin(User, User.id == TenancyTenant.user_id)
        .where(TenancyTenant.tenancy_id == tenancy_id, TenancyTenant.is_lead)
        .scalar_subquery()
    )


def _current_tenancy() -> Any:
    """LATERAL subquery: the property's current active tenancy (the one covering today first,
    otherwise the latest-starting active one)."""
    return (
        select(Tenancy.id, Tenancy.rent_pence, Tenancy.rent_frequency)
        .where(Tenancy.property_id == Property.id, Tenancy.status == "active")
        .order_by(_covers_today().desc(), Tenancy.start_date.desc())
        .limit(1)
        .lateral("cur")
    )


async def insert_property(db: AsyncSession, *, agency_id: UUID, values: dict[str, Any]) -> UUID:
    property_id: UUID = (
        await db.execute(
            insert(Property).values(agency_id=agency_id, **values).returning(Property.id)
        )
    ).scalar_one()
    return property_id


async def get_property(
    db: AsyncSession, property_id: UUID, *, for_update: bool = False
) -> PropertyRow | None:
    stmt = select(*_PROPERTY_COLUMNS).where(Property.id == property_id)
    if for_update:
        stmt = stmt.with_for_update(of=Property)
    row = (await db.execute(stmt)).one_or_none()
    return PropertyRow(*row) if row else None


async def lock_property(db: AsyncSession, property_id: UUID) -> None:
    """Take the property row lock. Every path that also locks a listing of the property
    takes this one first, so lock order is always property, then listing."""
    await db.execute(select(Property.id).where(Property.id == property_id).with_for_update())


async def update_property(db: AsyncSession, property_id: UUID, values: dict[str, Any]) -> None:
    await db.execute(
        update(Property).where(Property.id == property_id).values(**values, updated_at=func.now())
    )


async def archive_property(db: AsyncSession, property_id: UUID) -> None:
    await db.execute(
        update(Property)
        .where(Property.id == property_id)
        .values(archived_at=func.now(), updated_at=func.now())
    )


async def has_open_tenancy(db: AsyncSession, property_id: UUID) -> bool:
    stmt = select(
        exists().where(Tenancy.property_id == property_id, Tenancy.status.in_(("draft", "active")))
    )
    return bool((await db.execute(stmt)).scalar_one())


async def get_occupancy(db: AsyncSession, property_id: UUID) -> tuple[str, date | None]:
    """Occupancy today, and the day the property is let from when that is still to come."""
    stmt = (
        select(occupancy_expr(), let_from_expr())
        .select_from(Property)
        .where(Property.id == property_id)
    )
    row = (await db.execute(stmt)).one()
    return str(row[0]), row[1]


async def get_current_tenancy(db: AsyncSession, property_id: UUID) -> TenancySummaryRow | None:
    stmt = (
        select(
            Tenancy.id,
            Tenancy.status,
            Tenancy.start_date,
            Tenancy.end_date,
            Tenancy.rent_pence,
            Tenancy.rent_frequency,
            lead_tenant_name_expr(Tenancy.id),
            Tenancy.ended_on,
        )
        .where(Tenancy.property_id == property_id, Tenancy.status == "active")
        .order_by(_covers_today().desc(), Tenancy.start_date.desc())
        .limit(1)
    )
    row = (await db.execute(stmt)).one_or_none()
    return TenancySummaryRow(*row) if row else None


async def list_properties(
    db: AsyncSession,
    *,
    visible: Select[tuple[UUID]] | None,
    q: str | None,
    occupancy: str | None,
    archived: bool,
    limit: int,
    after: tuple[datetime, UUID] | None,
) -> list[PropertyListRow]:
    cur = _current_tenancy()
    occ = occupancy_expr()
    stmt = (
        select(
            Property.id,
            Property.address_line1,
            Property.town,
            Property.postcode,
            occ,
            let_from_expr(),
            cur.c.rent_pence,
            cur.c.rent_frequency,
            lead_tenant_name_expr(cur.c.id),
            Property.archived_at,
            Property.created_at,
        )
        .select_from(Property)
        .outerjoin(cur, true())
        .where(Property.archived_at.is_not(None) if archived else Property.archived_at.is_(None))
        .order_by(Property.created_at.desc(), Property.id.desc())
        .limit(limit)
    )
    if visible is not None:
        stmt = stmt.where(Property.id.in_(visible))
    if q:
        escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        stmt = stmt.where(SEARCH_TEXT.ilike(f"%{escaped}%", escape="\\"))
    if occupancy:
        stmt = stmt.where(occ == occupancy)
    if after:
        stmt = stmt.where(
            tuple_(Property.created_at, Property.id) < tuple_(literal(after[0]), literal(after[1]))
        )
    return [PropertyListRow(*r) for r in await db.execute(stmt)]


def _landlord_membership_status() -> ColumnElement[str]:
    return (
        select(Membership.status)
        .join(Role, Role.id == Membership.role_id)
        .where(
            Membership.agency_id == PropertyLandlord.agency_id,
            Membership.user_id == PropertyLandlord.user_id,
            Role.key.in_(LANDLORD_ROLE_KEYS),
        )
        .order_by((Membership.status == "active").desc())
        .limit(1)
        .scalar_subquery()
    )


async def list_landlords(db: AsyncSession, property_id: UUID) -> list[LandlordRow]:
    stmt = (
        select(
            PropertyLandlord.user_id,
            # What this workspace may read (spec 12, D47): typed values until they accept.
            shown_name(PropertyLandlord.agency_id, PropertyLandlord.user_id),
            shown_email(PropertyLandlord.agency_id, PropertyLandlord.user_id),
            User.erased_at.is_not(None),
            PropertyLandlord.is_primary,
            _landlord_membership_status(),
            PropertyLandlord.created_at,
        )
        .join(User, User.id == PropertyLandlord.user_id)
        .where(PropertyLandlord.property_id == property_id)
        .order_by(
            PropertyLandlord.is_primary.desc(),
            PropertyLandlord.created_at,
            PropertyLandlord.user_id,
        )
    )
    return [LandlordRow(*r) for r in await db.execute(stmt)]


async def landlord_membership_status(
    db: AsyncSession, *, agency_id: UUID, user_id: UUID
) -> str | None:
    stmt = (
        select(Membership.status)
        .join(Role, Role.id == Membership.role_id)
        .where(
            Membership.agency_id == agency_id,
            Membership.user_id == user_id,
            Role.key.in_(LANDLORD_ROLE_KEYS),
        )
        .order_by((Membership.status == "active").desc())
        .limit(1)
    )
    status: str | None = (await db.execute(stmt)).scalar_one_or_none()
    return status


async def workspace_owner_id(db: AsyncSession, agency_id: UUID) -> UUID | None:
    stmt = select(Agency.owner_user_id).where(Agency.id == agency_id)
    return (await db.execute(stmt)).scalar_one_or_none()


async def user_email(db: AsyncSession, user_id: UUID) -> str | None:
    return (await db.execute(select(User.email).where(User.id == user_id))).scalar_one_or_none()


async def is_landlord_of(db: AsyncSession, property_id: UUID, user_id: UUID) -> bool:
    stmt = select(
        exists().where(
            PropertyLandlord.property_id == property_id, PropertyLandlord.user_id == user_id
        )
    )
    return bool((await db.execute(stmt)).scalar_one())


async def add_landlord(
    db: AsyncSession,
    *,
    agency_id: UUID,
    property_id: UUID,
    user_id: UUID,
    is_primary: bool,
    added_by: UUID | None,
) -> bool:
    """True if added; False if the user is already a landlord of the property."""
    stmt = (
        pg_insert(PropertyLandlord)
        .values(
            agency_id=agency_id,
            property_id=property_id,
            user_id=user_id,
            is_primary=is_primary,
            added_by=added_by,
        )
        .on_conflict_do_nothing(index_elements=["property_id", "user_id"])
        .returning(PropertyLandlord.user_id)
    )
    return (await db.execute(stmt)).first() is not None


async def remove_landlord(db: AsyncSession, property_id: UUID, user_id: UUID) -> bool | None:
    """Delete the link; returns whether it was the primary, or None if there was no link."""
    stmt = (
        delete(PropertyLandlord)
        .where(PropertyLandlord.property_id == property_id, PropertyLandlord.user_id == user_id)
        .returning(PropertyLandlord.is_primary)
    )
    was_primary: bool | None = (await db.execute(stmt)).scalar_one_or_none()
    return was_primary


async def count_landlords(db: AsyncSession, property_id: UUID) -> int:
    stmt = select(func.count()).where(PropertyLandlord.property_id == property_id)
    return int((await db.execute(stmt)).scalar_one())


async def set_primary_landlord(db: AsyncSession, property_id: UUID, user_id: UUID) -> None:
    # Two statements: the one-primary unique index is checked row by row.
    await db.execute(
        update(PropertyLandlord)
        .where(PropertyLandlord.property_id == property_id, PropertyLandlord.is_primary)
        .values(is_primary=False)
    )
    await db.execute(
        update(PropertyLandlord)
        .where(PropertyLandlord.property_id == property_id, PropertyLandlord.user_id == user_id)
        .values(is_primary=True)
    )


async def promote_earliest_landlord(db: AsyncSession, property_id: UUID) -> None:
    earliest = (
        select(PropertyLandlord.user_id)
        .where(PropertyLandlord.property_id == property_id)
        .order_by(PropertyLandlord.created_at, PropertyLandlord.user_id)
        .limit(1)
        .scalar_subquery()
    )
    await db.execute(
        update(PropertyLandlord)
        .where(PropertyLandlord.property_id == property_id, PropertyLandlord.user_id == earliest)
        .values(is_primary=True)
    )


# Holders of this permission can reach every property of the agency (the property resolver).
AGENCY_WIDE_PERMISSION = "properties.manage"


async def landlord_since(db: AsyncSession, property_id: UUID, user_id: UUID) -> datetime | None:
    """When the user became a landlord of the property, or None if they are not one."""
    stmt = select(PropertyLandlord.created_at).where(
        PropertyLandlord.property_id == property_id, PropertyLandlord.user_id == user_id
    )
    since: datetime | None = (await db.execute(stmt)).scalar_one_or_none()
    return since


async def list_access_members(db: AsyncSession, agency_id: UUID) -> list[AccessMemberRow]:
    """Active members of the agency whose role reaches every property, admins first."""
    stmt = (
        select(User.full_name, User.erased_at.is_not(None), Role.key)
        .select_from(Membership)
        .join(User, User.id == Membership.user_id)
        .join(Role, Role.id == Membership.role_id)
        .where(
            Membership.agency_id == agency_id,
            Membership.status == "active",
            exists().where(
                role_permissions.c.role_id == Membership.role_id,
                role_permissions.c.permission_id == Permission.id,
                Permission.key == AGENCY_WIDE_PERMISSION,
            ),
        )
        .order_by(Role.id, User.full_name, User.id)
    )
    return [AccessMemberRow(*r) for r in await db.execute(stmt)]
