import uuid
from datetime import UTC, datetime
from typing import Literal, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response

from app.access import members, service
from app.access import repository as repo
from app.access.invites import (
    invite_expires_at,
    invite_state,
    require_row_permission,
    send_queued_invite_emails,
)
from app.access.schemas import (
    AuditOut,
    InvitedMemberOut,
    InviteIn,
    InviteSentOut,
    InviteState,
    LeaveIn,
    MemberOut,
    ResendPendingIn,
    ResendPendingOut,
    RoleChangeIn,
)
from app.auth.deps import Ctx, get_ctx, require
from app.core.errors import BadRequest, Forbidden
from app.core.pagination import DEFAULT_LIMIT, Page, clamp_limit, decode_cursor, encode_cursor
from app.core.ratelimit import rate_limit

router = APIRouter(prefix="/api/v1", tags=["members"])
NO_INVITE_IN_OWN_WORKSPACE = (
    "Add a joint landlord from the property's page. Tenants are invited with their tenancy."
)
_auth_limit = rate_limit("auth", "rate_limit_auth_per_minute")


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
        ctx.db, request.app.state.email, request.app.state.settings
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


def invited_out(m: repo.MemberRow, valid_days: int, *, email_sent: bool) -> InvitedMemberOut:
    return InvitedMemberOut(**member_out(m, valid_days).model_dump(), email_sent=email_sent)


@router.post(
    "/members/invite",
    response_model=InvitedMemberOut,
    status_code=201,
    dependencies=[Depends(rate_limit("invite", "rate_limit_invite_per_minute"))],
)
async def invite(
    body: InviteIn, request: Request, ctx: Ctx = Depends(require("staff.invite", "people.manage"))
) -> InvitedMemberOut:
    # Who may invite which role (spec 12, D27): the team is an admin matter.
    require_row_permission(ctx, body.role, "staff.invite")
    if ctx.agency_kind == "self_managed":
        # Spec 12, 6.2: the owner manages the people already there; a joint landlord comes in
        # with a property and a tenant with a tenancy.
        raise Forbidden(NO_INVITE_IN_OWN_WORKSPACE)
    invited = await service.invite_and_report(
        ctx,
        request.app.state.idp,
        email=str(body.email),
        full_name=body.full_name,
        role_key=body.role,
        send_invite=body.send_invite,
    )
    # A platform email that could not be handed to the sender was not sent after all.
    _, undelivered = await commit_and_send(ctx, request)
    return invited_out(
        invited.member, ctx.invite_rules.valid_days, email_sent=invited.sent and undelivered == 0
    )


@router.post(
    "/members/{membership_id}/resend-invite",
    response_model=InviteSentOut,
    dependencies=[Depends(rate_limit("invite", "rate_limit_invite_per_minute"))],
)
async def resend(
    membership_id: UUID,
    request: Request,
    ctx: Ctx = Depends(require("staff.invite", "people.manage")),
) -> InviteSentOut:
    await service.resend_invite(ctx, request.app.state.idp, membership_id)
    _, undelivered = await commit_and_send(ctx, request)
    return InviteSentOut(email_sent=undelivered == 0)


@router.post(
    "/members/leave",
    status_code=204,
    response_class=Response,
    dependencies=[Depends(_auth_limit)],
)
async def leave(body: LeaveIn, ctx: Ctx = Depends(get_ctx)) -> Response:
    """A team member removes their own access to the active workspace (spec 12, D26). The
    body names the workspace the page showed; a different open workspace is 409 (D61)."""
    await members.leave(ctx, body.workspace_id)
    await ctx.db.commit()
    return Response(status_code=204)


@router.post(
    "/members/resend-pending",
    response_model=ResendPendingOut,
    dependencies=[Depends(rate_limit("invite", "rate_limit_invite_per_minute"))],
)
async def resend_pending(
    body: ResendPendingIn,
    request: Request,
    ctx: Ctx = Depends(require("staff.invite", "people.manage")),
) -> ResendPendingOut:
    out = await members.resend_pending(ctx, request.app.state.idp, body.group)
    _, undelivered = await commit_and_send(ctx, request)
    # A platform email that could not be handed to the sender was not sent after all.
    return ResendPendingOut(
        sent=out.sent - undelivered, skipped=out.skipped, failed=out.failed + undelivered
    )


@router.post(
    "/members/{membership_id}/restore",
    response_model=InvitedMemberOut,
    dependencies=[Depends(rate_limit("invite", "rate_limit_invite_per_minute"))],
)
async def restore(
    membership_id: UUID,
    request: Request,
    ctx: Ctx = Depends(require("staff.invite", "people.manage")),
) -> InvitedMemberOut:
    member = await members.restore_member(ctx, request.app.state.idp, membership_id)
    _, undelivered = await commit_and_send(ctx, request)
    return invited_out(member, ctx.invite_rules.valid_days, email_sent=undelivered == 0)


@router.post(
    "/members/{membership_id}/role",
    response_model=MemberOut,
    dependencies=[Depends(_auth_limit)],
)
async def change_role(
    membership_id: UUID, body: RoleChangeIn, ctx: Ctx = Depends(require("staff.invite"))
) -> MemberOut:
    member = await members.change_role(ctx, membership_id, body.role)
    await ctx.db.commit()
    return member_out(member, ctx.invite_rules.valid_days)


@router.delete("/members/{membership_id}", status_code=204, response_class=Response)
async def remove(
    membership_id: UUID,
    expect: Literal["pending"] | None = Query(
        default=None,
        description=(
            "Sent by Cancel invite: the row is expected to be an invite that still waits. "
            "409 when the person has accepted meanwhile."
        ),
    ),
    ctx: Ctx = Depends(require("staff.remove", "people.manage")),
) -> Response:
    await service.remove_member(ctx, membership_id, expect_pending=expect == "pending")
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
