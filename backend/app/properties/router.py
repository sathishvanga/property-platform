from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response

from app.access.invites import send_queued_invite_emails
from app.auth.deps import Ctx, require
from app.core.pagination import DEFAULT_LIMIT, Page, clamp_limit
from app.core.ratelimit import rate_limit
from app.properties import service
from app.properties.schemas import (
    ApprovalAuthorityIn,
    LandlordAddIn,
    Occupancy,
    PropertyAccessOut,
    PropertyIn,
    PropertyListItem,
    PropertyOut,
    PropertyUpdate,
)

router = APIRouter(prefix="/api/v1/properties", tags=["properties"])
# Creating a property or adding a landlord may send a Cognito invite.
_invite_limit = Depends(rate_limit("invite", "rate_limit_invite_per_minute"))
# Adding and editing: agency-wide, or a landlord for their own properties (the resolver keeps
# them to those). Archiving and landlord changes stay with `properties.manage` alone.
_manage_or_own = require("properties.manage", "properties.manage_own")


async def _send_invite_emails(ctx: Ctx, request: Request) -> None:
    """After the commit: the platform's invite email for a landlord who has signed in before
    (spec 12, D19)."""
    await send_queued_invite_emails(
        ctx.db, request.app.state.email, request.app.state.settings.app_base_url
    )


@router.get("", response_model=Page[PropertyListItem])
async def list_properties(
    q: Annotated[str | None, Query(max_length=100)] = None,
    occupancy: Occupancy | None = None,
    archived: bool = False,
    limit: int = DEFAULT_LIMIT,
    cursor: str | None = None,
    ctx: Ctx = Depends(require("properties.view")),
) -> Page[PropertyListItem]:
    return await service.list_properties(
        ctx,
        q=q,
        occupancy=occupancy,
        archived=archived,
        limit=clamp_limit(limit),
        cursor=cursor,
    )


@router.post("", response_model=PropertyOut, status_code=201, dependencies=[_invite_limit])
async def create_property(
    body: PropertyIn, request: Request, ctx: Ctx = Depends(_manage_or_own)
) -> PropertyOut:
    property_id = await service.create_property(ctx, request.app.state.idp, body)
    out = await service.get_property_detail(ctx, property_id)
    await ctx.db.commit()
    await _send_invite_emails(ctx, request)
    return out


@router.get("/{property_id}", response_model=PropertyOut)
async def get_property(
    property_id: UUID, ctx: Ctx = Depends(require("properties.view"))
) -> PropertyOut:
    return await service.get_property_detail(ctx, property_id)


@router.get("/{property_id}/access", response_model=PropertyAccessOut)
async def get_property_access(
    property_id: UUID, ctx: Ctx = Depends(require("properties.view"))
) -> PropertyAccessOut:
    out = await service.property_access(ctx, property_id)
    await ctx.db.commit()  # the audit row of the view
    return out


@router.patch("/{property_id}", response_model=PropertyOut)
async def update_property(
    property_id: UUID, body: PropertyUpdate, ctx: Ctx = Depends(_manage_or_own)
) -> PropertyOut:
    await service.update_property(ctx, property_id, body)
    out = await service.get_property_detail(ctx, property_id)
    await ctx.db.commit()
    return out


@router.post("/{property_id}/archive", response_model=PropertyOut)
async def archive_property(
    property_id: UUID, ctx: Ctx = Depends(require("properties.manage"))
) -> PropertyOut:
    await service.archive_property(ctx, property_id)
    out = await service.get_property_detail(ctx, property_id)
    await ctx.db.commit()
    return out


@router.put("/{property_id}/approval-authority", response_model=PropertyOut)
async def set_approval_authority(
    property_id: UUID,
    body: ApprovalAuthorityIn,
    ctx: Ctx = Depends(require("properties.set_approval")),
) -> PropertyOut:
    await service.set_approval_authority(ctx, property_id, body.approval_authority)
    out = await service.get_property_detail(ctx, property_id)
    await ctx.db.commit()
    return out


@router.post(
    "/{property_id}/landlords",
    response_model=PropertyOut,
    status_code=201,
    dependencies=[_invite_limit],
)
async def add_landlord(
    property_id: UUID,
    body: LandlordAddIn,
    request: Request,
    ctx: Ctx = Depends(require("properties.manage")),
) -> PropertyOut:
    await service.add_landlord(ctx, request.app.state.idp, property_id, body)
    out = await service.get_property_detail(ctx, property_id)
    await ctx.db.commit()
    await _send_invite_emails(ctx, request)
    return out


@router.delete("/{property_id}/landlords/{user_id}", status_code=204, response_class=Response)
async def remove_landlord(
    property_id: UUID, user_id: UUID, ctx: Ctx = Depends(require("properties.manage"))
) -> Response:
    await service.remove_landlord(ctx, property_id, user_id)
    await ctx.db.commit()
    return Response(status_code=204)


@router.put("/{property_id}/landlords/{user_id}/primary", response_model=PropertyOut)
async def set_primary_landlord(
    property_id: UUID, user_id: UUID, ctx: Ctx = Depends(require("properties.manage"))
) -> PropertyOut:
    await service.set_primary_landlord(ctx, property_id, user_id)
    out = await service.get_property_detail(ctx, property_id)
    await ctx.db.commit()
    return out
