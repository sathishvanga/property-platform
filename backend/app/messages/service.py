"""Property and tenancy conversations (spec 7a, sections 6 and 7).

A conversation belongs to one tenancy (its tenants and the managing side) or one property (its
landlords and the managing side). Access follows current relationships on every request; a
conversation is read-only once its tenancy has ended or been cancelled, or its property is
archived. Messages are never edited or deleted. Audit rows hold ids and codes only.
"""

import time
from uuid import UUID

from fastapi import Request

from app.access.resources import require_resource, visible_ids
from app.access.service import audit
from app.auth.deps import Ctx
from app.core.display import display_name
from app.core.documents import DocumentStore
from app.core.errors import Conflict, Forbidden, NotFound, RateLimited
from app.core.pagination import Page, decode_id_cursor, encode_cursor
from app.core.scanning import Scanner
from app.messages import attachments
from app.messages import repository as repo
from app.messages.models import MAX_BODY, MAX_SUBJECT, WRITABLE_TENANCY_STATUSES, Conversation
from app.messages.schemas import (
    AttachmentDownloadOut,
    AttachmentOut,
    AttachmentPresignIn,
    AttachmentPresignOut,
    ConversationIn,
    ConversationListItem,
    ConversationOut,
    MessageIn,
    MessageOut,
    RoleLabel,
    SenderOut,
)
from app.notifications import centre
from app.properties import repository as property_repo
from app.viewings.rules import invalid

KIND = "conversation"
Files = tuple[DocumentStore, Scanner]
RATE_WINDOW_SECONDS = 3600
# A repeat inside these is a double click or a retry, not a second message.
REPEAT_CONVERSATION_SECONDS = 60
REPEAT_MESSAGE_SECONDS = 5
SUBJECT_MESSAGE = "Enter a subject of up to 120 characters"
BODY_MESSAGE = "Enter a message of up to 5,000 characters"
CANNOT_START = "You cannot start this kind of conversation"
CLOSED_TENANCY = "This conversation is closed because the tenancy has ended"
CLOSED_PROPERTY = "This conversation is closed because the property is archived"


def closed_reason(kind: str, tenancy_status: str | None, archived: bool) -> str | None:
    """Why no one can write (spec D3), or None while the conversation is open."""
    if kind == "tenancy":
        return None if tenancy_status in WRITABLE_TENANCY_STATUSES else CLOSED_TENANCY
    return CLOSED_PROPERTY if archived else None


def _row_closed(row: repo.ConversationRow) -> str | None:
    if row.purged_at is not None:
        return CLOSED_TENANCY if row.kind == "tenancy" else CLOSED_PROPERTY
    return closed_reason(row.kind, row.tenancy_status, row.property_archived)


def managing_label(ctx: Ctx) -> RoleLabel:
    """ "Agent" in an agency, "Owner" in a self-managed workspace (spec section 8)."""
    return "Owner" if ctx.agency_kind == "self_managed" else "Agent"


def role_label(ctx: Ctx, kind: str, user_id: UUID, staff: set[UUID]) -> RoleLabel:
    """Writers are the managing side or the conversation's own audience, so anyone who is not
    (or was not) staff is a tenant in a tenancy conversation and a landlord in a property one."""
    if user_id in staff:
        return managing_label(ctx)
    return "Tenant" if kind == "tenancy" else "Landlord"


def participants_summary(ctx: Ctx, kind: str) -> str:
    side = "the owner" if ctx.agency_kind == "self_managed" else "the agency"
    if kind == "tenancy":
        return f"Tenants of this tenancy and {side}"
    return f"Landlords of this property and {side}"


async def _audit(ctx: Ctx, action: str, conversation_id: UUID, **metadata: object) -> None:
    """Ids and codes only: never subjects, bodies, file names or addresses (spec 10.1)."""
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action=action,
        outcome="allowed",
        target_type=KIND,
        target_id=str(conversation_id),
        metadata=dict(metadata) or None,
    )


def _item_fields(ctx: Ctx, row: repo.ConversationRow, staff: set[UUID]) -> dict[str, object]:
    return {
        "id": row.id,
        "kind": row.kind,
        "subject": row.subject,
        "property_id": row.property_id,
        "tenancy_id": row.tenancy_id,
        "address": row.address,
        "last_message_at": row.last_message_at,
        "last_sender_role": (
            role_label(ctx, row.kind, row.last_sender_id, staff) if row.last_sender_id else None
        ),
        "unread_count": row.unread_count,
        "writable": _row_closed(row) is None,
    }


async def visible_row(ctx: Ctx, conversation_id: UUID) -> repo.ConversationRow:
    await require_resource(ctx, KIND, conversation_id)
    row = await repo.get_conversation(ctx.db, conversation_id, ctx.user_id)
    if row is None:  # pragma: no cover - just checked by the resolver
        raise NotFound("conversation not found")
    return row


async def build_out(ctx: Ctx, row: repo.ConversationRow) -> ConversationOut:
    staff = await repo.staff_ids(
        ctx.db, ctx.agency_id, {row.last_sender_id} if row.last_sender_id else set()
    )
    closed = _row_closed(row)
    return ConversationOut(
        **_item_fields(ctx, row, staff),
        participants_summary=participants_summary(ctx, row.kind),
        can_send=closed is None,
        closed_reason=closed,
        created_at=row.created_at,
    )


async def get_conversation(ctx: Ctx, conversation_id: UUID) -> ConversationOut:
    return await build_out(ctx, await visible_row(ctx, conversation_id))


async def list_conversations(
    ctx: Ctx,
    *,
    property_id: UUID | None,
    tenancy_id: UUID | None,
    unread: bool,
    limit: int,
    cursor: str | None,
) -> Page[ConversationListItem]:
    """Most recent first (spec section 8)."""
    stmt = repo.conversation_query(ctx.user_id)
    ids = visible_ids(ctx, KIND)
    if ids is not None:
        stmt = stmt.where(Conversation.id.in_(ids))
    if property_id is not None:
        stmt = stmt.where(Conversation.property_id == property_id)
    if tenancy_id is not None:
        stmt = stmt.where(Conversation.tenancy_id == tenancy_id)
    if unread:
        stmt = stmt.where(repo.unread_count_expr(ctx.user_id) > 0)
    if cursor:
        at, last_id = decode_id_cursor(cursor)
        stmt = stmt.where(
            (Conversation.last_message_at < at)
            | ((Conversation.last_message_at == at) & (Conversation.id < last_id))
        )
    stmt = stmt.order_by(Conversation.last_message_at.desc(), Conversation.id.desc()).limit(
        limit + 1
    )
    rows = [repo.to_row(r) for r in await ctx.db.execute(stmt)]
    more = len(rows) > limit
    rows = rows[:limit]
    staff = await repo.staff_ids(
        ctx.db, ctx.agency_id, {r.last_sender_id for r in rows if r.last_sender_id}
    )
    items = [ConversationListItem(**_item_fields(ctx, r, staff)) for r in rows]
    next_cursor = encode_cursor(rows[-1].last_message_at, str(rows[-1].id)) if more else None
    return Page[ConversationListItem](items=items, next_cursor=next_cursor)


def _check_text(subject: str | None, body: str) -> tuple[str | None, str]:
    clean_subject = None
    if subject is not None:
        clean_subject = subject.strip()
        if not 1 <= len(clean_subject) <= MAX_SUBJECT:
            raise invalid("subject", SUBJECT_MESSAGE, None)
    clean_body = body.strip()
    if not 1 <= len(clean_body) <= MAX_BODY:
        raise invalid("body", BODY_MESSAGE, None)
    return clean_subject, clean_body


async def _refuse_start(ctx: Ctx, body: ConversationIn) -> Forbidden:
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action="conversation.create",
        outcome="denied",
        target_type="tenancy" if body.kind == "tenancy" else "property",
        target_id=str(body.tenancy_id or body.property_id),
        metadata={"kind": body.kind},
    )
    await ctx.db.commit()
    return Forbidden(CANNOT_START)


async def _record_for_create(ctx: Ctx, body: ConversationIn) -> tuple[UUID, UUID | None]:
    """(property id, tenancy id) for a new conversation, after the access and closed rules of
    spec 6.2: 404 for a record the caller cannot see, 403 when they may not start this kind,
    409 when it is closed."""
    manage = ctx.has("messages.manage")
    if body.kind == "tenancy":
        if body.tenancy_id is None:
            raise invalid("tenancy_id", "Choose a tenancy", None)
        await require_resource(ctx, "tenancy", body.tenancy_id)
        if not manage and not await repo.is_tenant_of(ctx.db, body.tenancy_id, ctx.user_id):
            raise await _refuse_start(ctx, body)
        found = await repo.tenancy_for_conversation(ctx.db, body.tenancy_id)
        if found is None:  # pragma: no cover - just checked by the resolver
            raise NotFound("tenancy not found")
        property_id, status = found
        if not manage and status == "draft":
            # Applicants on a draft tenancy may read and reply, never start (owner decision 2).
            raise await _refuse_start(ctx, body)
        if closed_reason("tenancy", status, False):
            raise Conflict(CLOSED_TENANCY)
        return property_id, body.tenancy_id
    if body.property_id is None:
        raise invalid("property_id", "Choose a property", None)
    await require_resource(ctx, "property", body.property_id)
    if not manage and not await property_repo.is_landlord_of(ctx.db, body.property_id, ctx.user_id):
        raise await _refuse_start(ctx, body)
    if await repo.property_archived(ctx.db, body.property_id):
        raise Conflict(CLOSED_PROPERTY)
    return body.property_id, None


async def create_conversation(ctx: Ctx, body: ConversationIn) -> tuple[UUID, UUID | None]:
    """One transaction: the conversation, its first message, the sender's read state and the
    audit rows. Returns (conversation id, message id). The caller commits. A repeat by the same
    person within a minute writes nothing: the first conversation, and no message id."""
    subject, text = _check_text(body.subject, body.body)
    property_id, tenancy_id = await _record_for_create(ctx, body)
    values = {
        "agency_id": ctx.agency_id,
        "kind": body.kind,
        "property_id": property_id,
        "tenancy_id": tenancy_id,
        "subject": subject,
        "created_by": ctx.user_id,
    }
    await repo.lock_sender(ctx.db, ctx.agency_id, ctx.user_id)
    first = await repo.repeated_conversation(ctx.db, values, text, REPEAT_CONVERSATION_SECONDS)
    if first is not None:
        return first, None
    conversation_id = await repo.insert_conversation(ctx.db, values)
    await _audit(
        ctx,
        "conversation.create",
        conversation_id,
        kind=body.kind,
        property_id=str(property_id),
        tenancy_id=str(tenancy_id) if tenancy_id else None,
    )
    message_id = await _add_message(ctx, conversation_id, text, [])
    return conversation_id, message_id


async def _add_message(
    ctx: Ctx, conversation_id: UUID, text: str, attachment_ids: list[UUID]
) -> UUID:
    message_id = await repo.insert_message(
        ctx.db,
        agency_id=ctx.agency_id,
        conversation_id=conversation_id,
        sender=ctx.user_id,
        body=text,
    )
    count = await attachments.link(ctx, conversation_id, message_id, attachment_ids)
    await repo.mark_read(
        ctx.db, agency_id=ctx.agency_id, conversation_id=conversation_id, user_id=ctx.user_id
    )
    await _audit(
        ctx, "message.send", conversation_id, message_id=str(message_id), attachment_count=count
    )
    return message_id


def _rate_key(user_id: UUID) -> str:
    return f"rl:message-user:{user_id}:{int(time.time() // RATE_WINDOW_SECONDS)}"


async def check_rate(request: Request, user_id: UUID) -> None:
    """Refuse once the user has sent `message_rate_per_hour` messages this hour (spec D17)."""
    limit: int = request.app.state.settings.message_rate_per_hour
    used = await request.app.state.redis.get(_rate_key(user_id))
    if used is not None and int(used) >= limit:
        raise RateLimited(headers={"Retry-After": str(RATE_WINDOW_SECONDS)})


async def count_message(request: Request, user_id: UUID) -> None:
    """Count one sent message (after the commit: refusals do not use quota)."""
    key = _rate_key(user_id)
    async with request.app.state.redis.pipeline(transaction=True) as pipe:
        pipe.incr(key)
        pipe.expire(key, RATE_WINDOW_SECONDS)
        await pipe.execute()


async def writable_row(ctx: Ctx, conversation_id: UUID) -> repo.ConversationRow:
    """A visible conversation that is still open; the tenancy status and the archive state are
    re-read under a share lock so a change made meanwhile is seen (spec section 11)."""
    row = await visible_row(ctx, conversation_id)
    status, archived = await repo.lock_status(ctx.db, row)
    closed = (
        _row_closed(row) if row.purged_at is not None else closed_reason(row.kind, status, archived)
    )
    if closed:
        raise Conflict(closed)
    return row


async def send_message(ctx: Ctx, conversation_id: UUID, body: MessageIn) -> tuple[UUID, bool]:
    """A new message, with its attachments, in an open conversation. Returns the message id and
    whether it is new: a repeat within seconds writes nothing and gives the first one. The
    caller commits."""
    _, text = _check_text(None, body.body)
    await repo.lock_sender(ctx.db, ctx.agency_id, ctx.user_id)
    await writable_row(ctx, conversation_id)
    first = await repo.repeated_message(
        ctx.db,
        conversation_id,
        ctx.user_id,
        text,
        set(body.attachment_ids),
        REPEAT_MESSAGE_SECONDS,
    )
    if first is not None:
        return first, False
    return await _add_message(ctx, conversation_id, text, body.attachment_ids), True


async def mark_read(ctx: Ctx, conversation_id: UUID) -> None:
    """Read up to now; the caller's message notifications for it are read too (spec 7)."""
    await visible_row(ctx, conversation_id)
    await repo.mark_read(
        ctx.db, agency_id=ctx.agency_id, conversation_id=conversation_id, user_id=ctx.user_id
    )
    await centre.mark_target_read(ctx, "message.received", conversation_id)


async def message_outs(
    ctx: Ctx,
    row: repo.ConversationRow,
    messages: list[repo.MessageRow],
    files: Files | None = None,
) -> list[MessageOut]:
    """Messages with their attachments; pending scans are read again when the document store
    is configured (`files`)."""
    staff = await repo.staff_ids(ctx.db, ctx.agency_id, {m.sender_user_id for m in messages})
    grouped = await attachments.for_messages(ctx.db, [m.id for m in messages])
    if files is not None:
        for message_id, rows in grouped.items():
            grouped[message_id] = await attachments.refresh(ctx.db, files[0], files[1], rows)
    return [
        MessageOut(
            id=m.id,
            sender=SenderOut(
                name=display_name(m.sender_name, erased=m.sender_erased),
                role_label=role_label(ctx, row.kind, m.sender_user_id, staff),
                is_me=m.sender_user_id == ctx.user_id,
            ),
            body="" if m.blanked_at else m.body,
            blanked=m.blanked_at is not None,
            attachments=[attachments.to_out(a) for a in grouped.get(m.id, [])],
            created_at=m.created_at,
        )
        for m in messages
    ]


async def list_messages(
    ctx: Ctx,
    conversation_id: UUID,
    *,
    before: str | None,
    limit: int,
    files: Files | None = None,
) -> Page[MessageOut]:
    """Newest first; `before` is the previous page's `next_cursor` ("Load earlier messages")."""
    row = await visible_row(ctx, conversation_id)
    position = None
    if before:
        position = decode_id_cursor(before)
    rows = await repo.list_messages(ctx.db, conversation_id, before=position, limit=limit)
    more = len(rows) > limit
    rows = rows[:limit]
    items = await message_outs(ctx, row, rows, files)
    next_cursor = encode_cursor(rows[-1].created_at, str(rows[-1].id)) if more else None
    return Page[MessageOut](items=items, next_cursor=next_cursor)


async def get_message_out(ctx: Ctx, conversation_id: UUID, message_id: UUID) -> MessageOut:
    row = await visible_row(ctx, conversation_id)
    message = await repo.get_message(ctx.db, conversation_id, message_id)
    if message is None:
        raise NotFound("message not found")
    return (await message_outs(ctx, row, [message]))[0]


async def presign_attachment(
    ctx: Ctx,
    request: Request,
    store: DocumentStore,
    conversation_id: UUID,
    body: AttachmentPresignIn,
) -> AttachmentPresignOut:
    await writable_row(ctx, conversation_id)
    return await attachments.presign(ctx, request, store, conversation_id, body)


async def confirm_attachment(
    ctx: Ctx,
    request: Request,
    store: DocumentStore,
    scanner: Scanner,
    conversation_id: UUID,
    attachment_id: UUID,
) -> AttachmentOut:
    await writable_row(ctx, conversation_id)
    row = await attachments.confirm(ctx, request, store, scanner, conversation_id, attachment_id)
    await _audit(
        ctx,
        "message.attachment_upload",
        conversation_id,
        attachment_id=str(attachment_id),
        content_type=row.content_type,
    )
    return attachments.to_out(row)


async def download_attachment(
    ctx: Ctx, store: DocumentStore, scanner: Scanner, conversation_id: UUID, attachment_id: UUID
) -> AttachmentDownloadOut:
    """Readable on closed conversations too; every issued link is audited (spec 10.1)."""
    await visible_row(ctx, conversation_id)
    out = await attachments.download(ctx, store, scanner, conversation_id, attachment_id)
    await _audit(
        ctx, "message.attachment_download", conversation_id, attachment_id=str(attachment_id)
    )
    return out
