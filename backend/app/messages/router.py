from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response

from app.auth.deps import Ctx, require
from app.core.pagination import DEFAULT_LIMIT, Page, clamp_limit
from app.core.ratelimit import rate_limit
from app.messages import service
from app.messages.schemas import (
    ConversationIn,
    ConversationListItem,
    ConversationOut,
    MessageIn,
    MessageOut,
)

router = APIRouter(prefix="/api/v1", tags=["messages"])
# Per-IP limit on top of the per-user message limit (spec D17).
SEND_LIMIT = [Depends(rate_limit("message-send", "rate_limit_auth_per_minute"))]


@router.get("/conversations", response_model=Page[ConversationListItem])
async def list_conversations(
    property_id: UUID | None = None,
    tenancy_id: UUID | None = None,
    unread: bool = False,
    limit: int = DEFAULT_LIMIT,
    cursor: str | None = None,
    ctx: Ctx = Depends(require("messages.use")),
) -> Page[ConversationListItem]:
    return await service.list_conversations(
        ctx,
        property_id=property_id,
        tenancy_id=tenancy_id,
        unread=unread,
        limit=clamp_limit(limit),
        cursor=cursor,
    )


@router.post(
    "/conversations", response_model=ConversationOut, status_code=201, dependencies=SEND_LIMIT
)
async def create_conversation(
    body: ConversationIn, request: Request, ctx: Ctx = Depends(require("messages.use"))
) -> ConversationOut:
    await service.check_rate(request, ctx.user_id)
    conversation_id, _ = await service.create_conversation(ctx, body)
    out = await service.get_conversation(ctx, conversation_id)
    await ctx.db.commit()
    await service.count_message(request, ctx.user_id)
    return out


@router.get("/conversations/{conversation_id}", response_model=ConversationOut)
async def get_conversation(
    conversation_id: UUID, ctx: Ctx = Depends(require("messages.use"))
) -> ConversationOut:
    """Opening a conversation does not mark it read: the client calls /read when the thread
    is shown (spec section 7)."""
    return await service.get_conversation(ctx, conversation_id)


@router.get("/conversations/{conversation_id}/messages", response_model=Page[MessageOut])
async def list_messages(
    conversation_id: UUID,
    before: str | None = None,
    limit: int = DEFAULT_LIMIT,
    ctx: Ctx = Depends(require("messages.use")),
) -> Page[MessageOut]:
    return await service.list_messages(
        ctx, conversation_id, before=before, limit=clamp_limit(limit)
    )


@router.post(
    "/conversations/{conversation_id}/messages",
    response_model=MessageOut,
    status_code=201,
    dependencies=SEND_LIMIT,
)
async def send_message(
    conversation_id: UUID,
    body: MessageIn,
    request: Request,
    ctx: Ctx = Depends(require("messages.use")),
) -> MessageOut:
    await service.check_rate(request, ctx.user_id)
    message_id = await service.send_message(ctx, conversation_id, body)
    out = await service.get_message_out(ctx, conversation_id, message_id)
    await ctx.db.commit()
    await service.count_message(request, ctx.user_id)
    return out


@router.post("/conversations/{conversation_id}/read", status_code=204)
async def mark_conversation_read(
    conversation_id: UUID, ctx: Ctx = Depends(require("messages.use"))
) -> Response:
    await service.mark_read(ctx, conversation_id)
    await ctx.db.commit()
    return Response(status_code=204)
