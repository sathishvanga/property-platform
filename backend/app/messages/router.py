from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response

from app.auth.deps import Ctx, require
from app.core.documents import DocumentStore, get_documents
from app.core.pagination import DEFAULT_LIMIT, Page, clamp_limit
from app.core.ratelimit import rate_limit
from app.messages import service
from app.messages.notify import deliveries, notify_message
from app.messages.schemas import (
    AttachmentDownloadOut,
    AttachmentOut,
    AttachmentPresignIn,
    AttachmentPresignOut,
    ConversationIn,
    ConversationListItem,
    ConversationOut,
    DeliveryLineOut,
    MessageIn,
    MessageOut,
)
from app.notifications.service import PendingEmail, deliver

router = APIRouter(prefix="/api/v1", tags=["messages"])
# Per-IP limit on top of the per-user message limit (spec D17).
SEND_LIMIT = [Depends(rate_limit("message-send", "rate_limit_auth_per_minute"))]


async def _commit_and_deliver(request: Request, ctx: Ctx, pending: list[PendingEmail]) -> None:
    """Commit the message, count it against the sender's hourly limit, then send the emails
    (never before the commit)."""
    await ctx.db.commit()
    await service.count_message(request, ctx.user_id)
    settings = request.app.state.settings
    await deliver(ctx, request.app.state.email, settings.app_base_url, pending)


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
    conversation_id, message_id = await service.create_conversation(ctx, body)
    row = await service.visible_row(ctx, conversation_id)
    out = await service.build_out(ctx, row)
    if message_id is None:  # a repeat of the one just sent
        return out
    pending = await notify_message(ctx, row, message_id)
    await _commit_and_deliver(request, ctx, pending)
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
    request: Request,
    before: str | None = None,
    limit: int = DEFAULT_LIMIT,
    ctx: Ctx = Depends(require("messages.use")),
) -> Page[MessageOut]:
    files = None
    if request.app.state.settings.documents_bucket:
        files = (request.app.state.documents, request.app.state.scanner)
    out = await service.list_messages(
        ctx, conversation_id, before=before, limit=clamp_limit(limit), files=files
    )
    if files is not None:
        await ctx.db.commit()  # scan results read meanwhile
    return out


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
    message_id, is_new = await service.send_message(ctx, conversation_id, body)
    out = await service.get_message_out(ctx, conversation_id, message_id)
    if not is_new:
        return out
    row = await service.visible_row(ctx, conversation_id)
    pending = await notify_message(ctx, row, message_id)
    await _commit_and_deliver(request, ctx, pending)
    return out


@router.post("/conversations/{conversation_id}/read", status_code=204)
async def mark_conversation_read(
    conversation_id: UUID, ctx: Ctx = Depends(require("messages.use"))
) -> Response:
    await service.mark_read(ctx, conversation_id)
    await ctx.db.commit()
    return Response(status_code=204)


@router.post(
    "/conversations/{conversation_id}/attachments/presign", response_model=AttachmentPresignOut
)
async def presign_attachment(
    conversation_id: UUID,
    body: AttachmentPresignIn,
    request: Request,
    store: DocumentStore = Depends(get_documents),
    ctx: Ctx = Depends(require("messages.use")),
) -> AttachmentPresignOut:
    return await service.presign_attachment(ctx, request, store, conversation_id, body)


@router.post(
    "/conversations/{conversation_id}/attachments/{attachment_id}/confirm",
    response_model=AttachmentOut,
)
async def confirm_attachment(
    conversation_id: UUID,
    attachment_id: UUID,
    request: Request,
    store: DocumentStore = Depends(get_documents),
    ctx: Ctx = Depends(require("messages.use")),
) -> AttachmentOut:
    out = await service.confirm_attachment(
        ctx, request, store, request.app.state.scanner, conversation_id, attachment_id
    )
    await ctx.db.commit()
    return out


@router.get(
    "/conversations/{conversation_id}/attachments/{attachment_id}/download",
    response_model=AttachmentDownloadOut,
)
async def download_attachment(
    conversation_id: UUID,
    attachment_id: UUID,
    request: Request,
    store: DocumentStore = Depends(get_documents),
    ctx: Ctx = Depends(require("messages.use")),
) -> AttachmentDownloadOut:
    out = await service.download_attachment(
        ctx, store, request.app.state.scanner, conversation_id, attachment_id
    )
    await ctx.db.commit()
    return out


@router.get(
    "/conversations/{conversation_id}/messages/{message_id}/deliveries",
    response_model=list[DeliveryLineOut],
)
async def message_deliveries(
    conversation_id: UUID,
    message_id: UUID,
    ctx: Ctx = Depends(require("messages.manage")),
) -> list[DeliveryLineOut]:
    """Who was told about one message, and how (D11); the managing side only."""
    row = await service.visible_row(ctx, conversation_id)
    return await deliveries(ctx, row, message_id)
