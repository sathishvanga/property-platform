import uuid
from datetime import UTC, datetime
from typing import cast
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response

from app.access import repository as repo
from app.access import service
from app.access.invites import (
    invite_expires_at,
    invite_state,
    require_row_permission,
    send_queued_invite_emails,
)
from app.access.schemas import AuditOut, InviteIn, InviteState, MemberOut
from app.auth.deps import Ctx, require
from app.core.errors import BadRequest
from app.core.pagination import DEFAULT_LIMIT, Page, clamp_limit, decode_cursor, encode_cursor
from app.core.ratelimit import rate_limit

router = APIRouter(prefix="/api/v1", tags=["members"])


def _uuid_cursor(cursor: str | None) -> tuple[datetime, str] | None:
    if not cursor:
        return None
    ts, id_ = decode_cursor(cursor)
    try:
        uuid.UUID(id_)
    except ValueError as exc:
        raise BadRequest("invalid cursor") from exc
    return ts, id_


def _int_cursor(cursor: str | None) -> tuple[datetime, str] | None:
    if not cursor:
        return None
    ts, id_ = decode_cursor(cursor)
    if not id_.isascii() or not id_.isdigit() or int(id_) >= 2**63:
        raise BadRequest("invalid cursor")
    return ts, id_


def member_out(m: repo.MemberRow, valid_days: int) -> MemberOut:
    state = invite_state(m.status, m.invite_sent_at, now=datetime.now(UTC), valid_days=valid_days)
    return MemberOut(
        membership_id=m.membership_id,
        user_id=m.user_id,
        email=m.email,
        full_name=m.full_name,
        role=m.role_key,
        status=m.status,
        created_at=m.created_at,
        state=cast(InviteState, state),
        invited_at=m.invite_sent_at if m.status == "pending" else None,
        invite_expires_at=invite_expires_at(m.status, m.invite_sent_at, valid_days),
    )


async def commit_and_send(ctx: Ctx, request: Request) -> tuple[int, int]:
    """Commit, then send the platform's invite emails the service queued: (sent, failed)."""
    await ctx.db.commit()
    return await send_queued_invite_emails(
        ctx.db, request.app.state.email, request.app.state.settings.app_base_url
    )


@router.get("/members", response_model=Page[MemberOut])
async def list_members(
    limit: int = DEFAULT_LIMIT,
    cursor: str | None = None,
    ctx: Ctx = Depends(require("staff.view")),
) -> Page[MemberOut]:
    lim = clamp_limit(limit)
    rows = await repo.list_members(ctx.db, ctx.agency_id, limit=lim + 1, after=_uuid_cursor(cursor))
    more = len(rows) > lim
    rows = rows[:lim]
    next_cursor = encode_cursor(rows[-1].created_at, str(rows[-1].membership_id)) if more else None
    valid_days = ctx.invite_rules.valid_days
    return Page[MemberOut](items=[member_out(r, valid_days) for r in rows], next_cursor=next_cursor)


@router.post(
    "/members/invite",
    response_model=MemberOut,
    status_code=201,
    dependencies=[Depends(rate_limit("invite", "rate_limit_invite_per_minute"))],
)
async def invite(
    body: InviteIn, request: Request, ctx: Ctx = Depends(require("staff.invite", "people.manage"))
) -> MemberOut:
    # Who may invite which role (spec 12, D27): the team is an admin matter.
    require_row_permission(ctx, body.role, "staff.invite")
    member = await service.invite_member(
        ctx,
        request.app.state.idp,
        email=str(body.email),
        full_name=body.full_name,
        role_key=body.role,
        send_invite=body.send_invite,
    )
    await commit_and_send(ctx, request)
    return member_out(member, ctx.invite_rules.valid_days)


@router.post(
    "/members/{membership_id}/resend-invite",
    status_code=204,
    response_class=Response,
    dependencies=[Depends(rate_limit("invite", "rate_limit_invite_per_minute"))],
)
async def resend(
    membership_id: UUID,
    request: Request,
    ctx: Ctx = Depends(require("staff.invite", "people.manage")),
) -> Response:
    await service.resend_invite(ctx, request.app.state.idp, membership_id)
    await commit_and_send(ctx, request)
    return Response(status_code=204)


@router.delete("/members/{membership_id}", status_code=204, response_class=Response)
async def remove(membership_id: UUID, ctx: Ctx = Depends(require("staff.remove"))) -> Response:
    await service.remove_member(ctx, membership_id)
    await ctx.db.commit()
    return Response(status_code=204)


@router.get("/audit", response_model=Page[AuditOut])
async def list_audit(
    limit: int = DEFAULT_LIMIT,
    cursor: str | None = None,
    ctx: Ctx = Depends(require("audit.view")),
) -> Page[AuditOut]:
    lim = clamp_limit(limit)
    rows = await repo.list_audit(ctx.db, ctx.agency_id, limit=lim + 1, after=_int_cursor(cursor))
    more = len(rows) > lim
    rows = rows[:lim]
    next_cursor = encode_cursor(rows[-1].created_at, str(rows[-1].id)) if more else None
    return Page[AuditOut](items=[AuditOut(**r.__dict__) for r in rows], next_cursor=next_cursor)
