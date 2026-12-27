from datetime import datetime
from uuid import UUID

from fastapi.exceptions import RequestValidationError
from sqlalchemy import Select

from app.access.own import acts_as_own, require_own_resource
from app.access.resources import require_resource, visible_ids
from app.access.service import audit, invite_member
from app.auth.deps import Ctx
from app.auth.idp import IdentityProvider
from app.core.display import display_email, display_name
from app.core.errors import BadRequest, Conflict, NotFound
from app.core.pagination import Page, decode_cursor, encode_cursor
from app.listings import repository as listings_repo
from app.marketplace.sync import sync_property_listings
from app.properties import repository as repo
from app.properties.repository import PropertyRow, occupancy_expr
from app.properties.schemas import (
    LandlordAddIn,
    LandlordOut,
    PropertyAccessMemberOut,
    PropertyAccessOut,
    PropertyIn,
    PropertyListItem,
    PropertyOut,
    PropertyUpdate,
    TenancySummary,
)

__all__ = ["occupancy_expr", "get_property_for_update"]

KIND = "property"
# Property fields copied (or derived) into the public marketplace copy (spec 5.2).
MARKETPLACE_FIELDS = frozenset(
    {"postcode", "town", "property_type", "bedrooms", "bathrooms", "furnishing"}
)


async def _audit(ctx: Ctx, action: str, property_id: UUID, **metadata: object) -> None:
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action=action,
        outcome="allowed",
        target_type="property",
        target_id=str(property_id),
        metadata=dict(metadata) or None,
    )


async def get_property_for_update(ctx: Ctx, property_id: UUID) -> PropertyRow:
    """Lock the property row (SELECT ... FOR UPDATE) after the per-record access check.

    Every write that depends on the property's state (archive, landlords, tenancies, listings)
    takes this lock first, so concurrent writes to one property are serialised."""
    await require_resource(ctx, KIND, property_id)
    row = await repo.get_property(ctx.db, property_id, for_update=True)
    if row is None:  # pragma: no cover - the resolver just saw it in this transaction
        raise NotFound(f"{KIND} not found")
    return row


def _invalid(field: str, message: str, value: object) -> RequestValidationError:
    """A 422 in the same shape as a request-body validation error."""
    return RequestValidationError(
        [{"type": "value_error", "loc": ("body", field), "msg": message, "input": value}]
    )


SELF_MANAGED_AUTHORITY = "In your own workspace the landlord always decides"
OWN_EMAIL_INVITE = "You already manage this property as its owner, so invite someone else"
OWNER_STAYS_PRIMARY = "You manage this property, so you stay its main landlord"
# A landlord adding a property in an agency (properties.manage_own, spec 2026-12-15).
OWN_LANDLORD = "You are the landlord of properties you add"
OWN_AUTHORITY = "Properties you add start with you deciding applications"


def _not_archived(row: PropertyRow) -> None:
    if row.archived_at is not None:
        raise Conflict("This property is archived")


async def _resolve_landlord(
    ctx: Ctx, idp: IdentityProvider, body: LandlordAddIn
) -> tuple[UUID, bool]:
    """(user_id, invited). Must run before any other write in the request: a refused invite
    commits its own audit row."""
    if body.invite is not None:
        if ctx.agency_kind == "self_managed":
            own_email = await repo.user_email(ctx.db, ctx.user_id)
            if own_email is not None and own_email.lower() == str(body.invite.email).lower():
                raise _invalid("landlord", OWN_EMAIL_INVITE, str(body.invite.email))
        member = await invite_member(
            ctx,
            idp,
            email=str(body.invite.email),
            full_name=body.invite.full_name,
            role_key="landlord",
        )
        return member.user_id, True
    if body.user_id is None:  # pragma: no cover - LandlordAddIn requires one of the two
        raise BadRequest("Give either user_id or invite")
    status = await repo.landlord_membership_status(
        ctx.db, agency_id=ctx.agency_id, user_id=body.user_id
    )
    if status not in ("active", "pending"):
        raise BadRequest(
            "Choose a landlord who has access to your properties"
            if ctx.agency_kind == "self_managed"
            else "Choose a landlord who is a member of your agency"
        )
    return body.user_id, False


async def create_property(ctx: Ctx, idp: IdentityProvider, body: PropertyIn) -> UUID:
    """In an agency the given landlord is the primary one. In a self-managed workspace the
    owner is always the primary landlord (a given landlord becomes a co-owner) and the
    landlord always decides (clarification 4). A landlord adding a property in an agency
    (`properties.manage_own`) becomes its only, primary landlord and decides its applications."""
    self_managed = ctx.agency_kind == "self_managed"
    own = acts_as_own(ctx, "properties.manage")
    if own and body.landlord is not None:
        raise _invalid("landlord", OWN_LANDLORD, None)
    if own and body.approval_authority != "landlord":
        raise _invalid("approval_authority", OWN_AUTHORITY, body.approval_authority)
    if self_managed and body.approval_authority != "landlord":
        raise _invalid("approval_authority", SELF_MANAGED_AUTHORITY, body.approval_authority)
    if body.landlord is None and not (self_managed or own):
        raise _invalid("landlord", "Field required", None)
    landlords: list[tuple[UUID, bool]] = [(ctx.user_id, False)] if self_managed or own else []
    if body.landlord is not None:
        landlord_id, invited = await _resolve_landlord(ctx, idp, body.landlord)
        if landlord_id != ctx.user_id or not self_managed:
            landlords.append((landlord_id, invited))
    property_id = await repo.insert_property(
        ctx.db, agency_id=ctx.agency_id, values=body.model_dump(exclude={"landlord"})
    )
    for position, (landlord_id, _) in enumerate(landlords):
        await repo.add_landlord(
            ctx.db,
            agency_id=ctx.agency_id,
            property_id=property_id,
            user_id=landlord_id,
            is_primary=position == 0,
            added_by=ctx.user_id,
        )
    await _audit(ctx, "property.create", property_id, approval_authority=body.approval_authority)
    for landlord_id, invited in landlords:
        await _audit(
            ctx,
            "property.landlord_add",
            property_id,
            landlord_user_id=str(landlord_id),
            invited=invited,
        )
    return property_id


async def update_property(ctx: Ctx, property_id: UUID, body: PropertyUpdate) -> None:
    await require_own_resource(
        ctx, KIND, property_id, agency_wide="properties.manage", action="property.update"
    )
    row = await get_property_for_update(ctx, property_id)
    _not_archived(row)
    values = body.model_dump(exclude_unset=True)
    if not values:
        return
    await repo.update_property(ctx.db, property_id, values)
    if values.keys() & MARKETPLACE_FIELDS:
        await sync_property_listings(ctx.db, property_id)
    await _audit(ctx, "property.update", property_id, fields=sorted(values))


async def archive_property(ctx: Ctx, property_id: UUID) -> None:
    row = await get_property_for_update(ctx, property_id)
    _not_archived(row)
    if await repo.has_open_tenancy(ctx.db, property_id):
        raise Conflict("End or cancel the draft or active tenancy before archiving")
    if await listings_repo.has_published_listing(ctx.db, property_id):
        raise Conflict("Close the published listing before archiving")
    await repo.archive_property(ctx.db, property_id)
    await sync_property_listings(ctx.db, property_id)
    await _audit(ctx, "property.archive", property_id)


async def set_approval_authority(ctx: Ctx, property_id: UUID, value: str) -> None:
    """Only a landlord of the property may change who decides its applications."""
    row = await get_property_for_update(ctx, property_id)
    if not await repo.is_landlord_of(ctx.db, property_id, ctx.user_id):
        raise NotFound(f"{KIND} not found")
    if ctx.agency_kind == "self_managed" and value != "landlord":
        raise _invalid("approval_authority", SELF_MANAGED_AUTHORITY, value)
    _not_archived(row)
    if row.approval_authority == value:
        return
    await repo.update_property(ctx.db, property_id, {"approval_authority": value})
    await _audit(
        ctx,
        "property.approval_authority",
        property_id,
        **{"from": row.approval_authority, "to": value},
    )


async def add_landlord(
    ctx: Ctx, idp: IdentityProvider, property_id: UUID, body: LandlordAddIn
) -> None:
    row = await get_property_for_update(ctx, property_id)
    _not_archived(row)
    landlord_id, invited = await _resolve_landlord(ctx, idp, body)
    added = await repo.add_landlord(
        ctx.db,
        agency_id=ctx.agency_id,
        property_id=property_id,
        user_id=landlord_id,
        is_primary=await repo.count_landlords(ctx.db, property_id) == 0,
        added_by=ctx.user_id,
    )
    if not added:
        raise Conflict("This person is already a landlord of the property")
    await _audit(
        ctx,
        "property.landlord_add",
        property_id,
        landlord_user_id=str(landlord_id),
        invited=invited,
    )


async def _refuse_owner_change(ctx: Ctx, user_id: UUID | None, *, removing: bool) -> None:
    """In a self-managed workspace the owner stays the primary landlord of every property."""
    if ctx.agency_kind != "self_managed":
        return
    owner = await repo.workspace_owner_id(ctx.db, ctx.agency_id)
    if (removing and user_id == owner) or (not removing and user_id != owner):
        raise Conflict(OWNER_STAYS_PRIMARY)


async def remove_landlord(ctx: Ctx, property_id: UUID, user_id: UUID) -> None:
    _not_archived(await get_property_for_update(ctx, property_id))
    if not await repo.is_landlord_of(ctx.db, property_id, user_id):
        raise NotFound("landlord not found")
    await _refuse_owner_change(ctx, user_id, removing=True)
    if await repo.count_landlords(ctx.db, property_id) <= 1:
        raise Conflict("A property must keep at least one landlord")
    was_primary = await repo.remove_landlord(ctx.db, property_id, user_id)
    if was_primary:
        await repo.promote_earliest_landlord(ctx.db, property_id)
    await _audit(ctx, "property.landlord_remove", property_id, landlord_user_id=str(user_id))


async def set_primary_landlord(ctx: Ctx, property_id: UUID, user_id: UUID) -> None:
    _not_archived(await get_property_for_update(ctx, property_id))
    if not await repo.is_landlord_of(ctx.db, property_id, user_id):
        raise NotFound("landlord not found")
    await _refuse_owner_change(ctx, user_id, removing=False)
    await repo.set_primary_landlord(ctx.db, property_id, user_id)
    await _audit(ctx, "property.landlord_primary", property_id, landlord_user_id=str(user_id))


def _landlord_out(ctx: Ctx, row: repo.LandlordRow) -> LandlordOut:
    # Landlords see their co-landlords' names but not their email addresses.
    show_email = ctx.has("properties.manage")
    return LandlordOut(
        user_id=row.user_id,
        full_name=display_name(row.full_name, erased=row.erased),
        email=display_email(row.email, erased=row.erased) if show_email else None,
        is_primary=row.is_primary,
        membership_status=row.membership_status or "removed",
    )


async def get_property_detail(ctx: Ctx, property_id: UUID) -> PropertyOut:
    await require_resource(ctx, KIND, property_id)
    row = await repo.get_property(ctx.db, property_id)
    if row is None:  # pragma: no cover - the resolver just saw it in this transaction
        raise NotFound(f"{KIND} not found")
    landlords = await repo.list_landlords(ctx.db, property_id)
    current = await repo.get_current_tenancy(ctx.db, property_id)
    occupancy, let_from = await repo.get_occupancy(ctx.db, property_id)
    is_landlord = any(landlord.user_id == ctx.user_id for landlord in landlords)
    return PropertyOut(
        id=row.id,
        reference=row.reference,
        address_line1=row.address_line1,
        address_line2=row.address_line2,
        town=row.town,
        postcode=row.postcode,
        jurisdiction=row.jurisdiction,
        property_type=row.property_type,
        bedrooms=row.bedrooms,
        bathrooms=row.bathrooms,
        furnishing=row.furnishing,
        approval_authority=row.approval_authority,
        archived_at=row.archived_at,
        occupancy=occupancy,
        let_from=let_from,
        current_tenancy=TenancySummary(**current.__dict__) if current else None,
        landlords=[_landlord_out(ctx, landlord) for landlord in landlords],
        can_manage=ctx.has("properties.manage"),
        # Never in a self-managed workspace: the landlord always decides there.
        can_set_approval=ctx.has("properties.set_approval")
        and is_landlord
        and ctx.agency_kind == "agency",
    )


def _cursor(cursor: str | None) -> tuple[datetime, UUID] | None:
    if not cursor:
        return None
    ts, id_ = decode_cursor(cursor)
    try:
        return ts, UUID(id_)
    except ValueError as exc:
        raise BadRequest("invalid cursor") from exc


async def list_properties(
    ctx: Ctx,
    *,
    q: str | None,
    occupancy: str | None,
    archived: bool,
    limit: int,
    cursor: str | None,
) -> Page[PropertyListItem]:
    visible: Select[tuple[UUID]] | None = visible_ids(ctx, KIND)
    rows = await repo.list_properties(
        ctx.db,
        visible=visible,
        q=q.strip() if q and q.strip() else None,
        occupancy=occupancy,
        archived=archived,
        limit=limit + 1,
        after=_cursor(cursor),
    )
    more = len(rows) > limit
    rows = rows[:limit]
    next_cursor = encode_cursor(rows[-1].created_at, str(rows[-1].id)) if more else None
    items = [
        PropertyListItem(
            id=r.id,
            address_line1=r.address_line1,
            town=r.town,
            postcode=r.postcode,
            occupancy=r.occupancy,
            let_from=r.let_from,
            rent_pence=r.rent_pence,
            rent_frequency=r.rent_frequency,
            lead_tenant_name=r.lead_tenant_name,
            archived_at=r.archived_at,
        )
        for r in rows
    ]
    return Page[PropertyListItem](items=items, next_cursor=next_cursor)


async def property_access(ctx: Ctx, property_id: UUID) -> PropertyAccessOut:
    """Who can access this property (spec 4.3), for a landlord of it in an agency workspace.
    Everyone else gets 404, the same as for an unknown id: agency-wide roles, landlords of
    other properties and every caller in a self-managed workspace."""
    if ctx.agency_kind != "agency" or ctx.has(repo.AGENCY_WIDE_PERMISSION):
        raise NotFound(f"{KIND} not found")
    # The landlord link is the per-record rule here (row-level security keeps it in-agency).
    since = await repo.landlord_since(ctx.db, property_id, ctx.user_id)
    if since is None:
        raise NotFound(f"{KIND} not found")
    members = await repo.list_access_members(ctx.db, ctx.agency_id)
    await _audit(ctx, "property.access_view", property_id)
    return PropertyAccessOut(
        agency_name=ctx.agency_name,
        managed_since=since.date(),
        members=[
            PropertyAccessMemberOut(
                full_name=display_name(m.full_name, erased=m.erased), role=m.role_key
            )
            for m in members
        ],
    )
