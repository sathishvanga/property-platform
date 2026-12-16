"""Message attachments (spec 7a, D6 and section 7): a presigned upload into `incoming/`, a
confirm call that sniffs, hashes and stores the file under `messages/` (the prefix the malware
scan protects), linking on send, and 5-minute downloads of clean files only."""

import dataclasses
import hashlib
import json
import uuid
from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import Request
from sqlalchemy import insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.agreements.files import JPEG, PDF, PNG, display_filename, sniff
from app.agreements.uploads import _scan_result
from app.auth.deps import Ctx
from app.core.documents import DocumentStore
from app.core.errors import Conflict, NotFound, ProblemError
from app.core.media import MediaNotFound, MediaTooLarge
from app.core.scanning import Scanner
from app.listings.schemas import PresignedPostOut
from app.messages.models import MAX_ATTACHMENTS, MessageAttachment
from app.messages.schemas import (
    AttachmentDownloadOut,
    AttachmentOut,
    AttachmentPresignIn,
    AttachmentPresignOut,
)
from app.viewings.rules import invalid

TYPES = (PDF, JPEG, PNG)
MAX_DISPLAY_NAME = 200
UPLOAD_TTL_SECONDS = 3600
DOWNLOAD_SECONDS = 300
TOO_MANY = "You can attach up to 5 files to a message"
NOT_USABLE = "One of the attached files cannot be used"
WRONG_TYPE = "Attach a PDF, JPEG or PNG file"
TOO_LARGE = "Each file must be 10 MB or smaller"
NOT_FOUND_UPLOAD = "We could not find the uploaded file. Upload it again."
NOT_ACCEPTED = "This file could not be accepted"
STILL_CHECKING = "This file is still being checked. Try again in a minute."
REMOVED = "This file was removed under the retention policy"


class FileGone(ProblemError):
    """An attachment that will never be served: infected, failed or purged (spec section 7: 410)."""

    status, type_, title = 410, "gone", "This file is not available"


@dataclasses.dataclass(frozen=True)
class AttachmentRow:
    id: UUID
    conversation_id: UUID
    message_id: UUID | None
    uploaded_by: UUID
    object_key: str
    display_filename: str
    content_type: str
    size_bytes: int
    scan_status: str
    purged_at: datetime | None


_COLUMNS = (
    MessageAttachment.id,
    MessageAttachment.conversation_id,
    MessageAttachment.message_id,
    MessageAttachment.uploaded_by,
    MessageAttachment.object_key,
    MessageAttachment.display_filename,
    MessageAttachment.content_type,
    MessageAttachment.size_bytes,
    MessageAttachment.scan_status,
    MessageAttachment.purged_at,
)


def incoming_key(agency_id: UUID, conversation_id: UUID, attachment_id: UUID) -> str:
    """Where the browser uploads; expired by the bucket's `incoming/` lifecycle rule."""
    return f"incoming/{agency_id}/{conversation_id}/{attachment_id}"


def stored_key(agency_id: UUID, conversation_id: UUID, attachment_id: UUID) -> str:
    """Server ids only (spec 5.3); the prefix the malware scan protects."""
    return f"messages/{agency_id}/{conversation_id}/{attachment_id}"


def _binding_key(attachment_id: UUID) -> str:
    return f"message-upload:{attachment_id}"


def to_out(a: AttachmentRow) -> AttachmentOut:
    return AttachmentOut(
        id=a.id,
        display_filename=a.display_filename,
        content_type=a.content_type,
        size_bytes=a.size_bytes,
        scan_status=a.scan_status,
    )


async def for_messages(
    db: AsyncSession, message_ids: list[UUID]
) -> dict[UUID, list[AttachmentRow]]:
    """Attachments of the given messages, oldest first, grouped by message."""
    grouped: dict[UUID, list[AttachmentRow]] = {}
    if not message_ids:
        return grouped
    rows = await db.execute(
        select(*_COLUMNS)
        .where(MessageAttachment.message_id.in_(message_ids))
        .order_by(MessageAttachment.created_at, MessageAttachment.id)
    )
    for r in rows:
        a = AttachmentRow(*r)
        if a.message_id is not None:
            grouped.setdefault(a.message_id, []).append(a)
    return grouped


async def refresh(
    db: AsyncSession, store: DocumentStore, scanner: Scanner, rows: list[AttachmentRow]
) -> list[AttachmentRow]:
    """Read the scan result of pending files once more; the result is recorded once."""
    out = []
    for a in rows:
        if a.scan_status == "pending" and a.purged_at is None:
            result = await _scan_result(scanner, store, a.object_key, label="message attachment")
            if result != "pending":
                await db.execute(
                    update(MessageAttachment)
                    .where(MessageAttachment.id == a.id, MessageAttachment.scan_status == "pending")
                    .values(scan_status=result)
                )
                a = dataclasses.replace(a, scan_status=result)
        out.append(a)
    return out


async def presign(
    ctx: Ctx,
    request: Request,
    store: DocumentStore,
    conversation_id: UUID,
    body: AttachmentPresignIn,
) -> AttachmentPresignOut:
    """The caller must be able to write to the conversation (checked by the caller). The upload
    is bound to this caller and conversation for the confirm call."""
    max_bytes: int = request.app.state.settings.message_attachment_max_bytes
    if body.size_bytes > max_bytes:
        raise invalid("size_bytes", TOO_LARGE, body.size_bytes)
    attachment_id = uuid.uuid4()
    post = store.presign_post(
        incoming_key(ctx.agency_id, conversation_id, attachment_id), max_bytes=max_bytes
    )
    await request.app.state.redis.set(
        _binding_key(attachment_id),
        json.dumps(
            {
                "conversation_id": str(conversation_id),
                "user_id": str(ctx.user_id),
                "filename": body.filename,
            }
        ),
        ex=UPLOAD_TTL_SECONDS,
    )
    return AttachmentPresignOut(
        attachment_id=attachment_id,
        upload=PresignedPostOut(url=post.url, fields=post.fields),
        max_bytes=max_bytes,
    )


async def confirm(
    ctx: Ctx,
    request: Request,
    store: DocumentStore,
    scanner: Scanner,
    conversation_id: UUID,
    attachment_id: UUID,
) -> AttachmentRow:
    """Read the upload, check its real format and size, store it under a server key and record
    it with its hash and scan state. Only the uploader can confirm. The caller commits."""
    raw = await request.app.state.redis.get(_binding_key(attachment_id))
    bound: dict[str, Any] | None = json.loads(raw) if raw is not None else None
    if (
        bound is None
        or bound["conversation_id"] != str(conversation_id)
        or bound["user_id"] != str(ctx.user_id)
    ):
        # Unknown, expired, already confirmed, or asked for by someone else.
        raise invalid("attachment_id", NOT_FOUND_UPLOAD, None)
    max_bytes: int = request.app.state.settings.message_attachment_max_bytes
    source = incoming_key(ctx.agency_id, conversation_id, attachment_id)
    try:
        data = await store.get(source, max_bytes=max_bytes)
    except MediaTooLarge as exc:
        raise invalid("attachment_id", TOO_LARGE, None) from exc
    except MediaNotFound as exc:
        raise invalid("attachment_id", NOT_FOUND_UPLOAD, None) from exc
    content_type = sniff(data)
    if content_type not in TYPES:
        raise invalid("attachment_id", WRONG_TYPE, None)
    # Consume the binding atomically before anything is stored: of two simultaneous or repeated
    # confirms only one gets it, so the stored object cannot be overwritten afterwards.
    if await request.app.state.redis.getdel(_binding_key(attachment_id)) is None:
        raise invalid("attachment_id", NOT_FOUND_UPLOAD, None)
    key = stored_key(ctx.agency_id, conversation_id, attachment_id)
    # Write the bytes that were read, sniffed and hashed: the incoming object may have been
    # replaced since (the presigned POST can be reused until it expires).
    await store.put(key, data, content_type=content_type)
    name = display_filename(bound["filename"], content_type)[:MAX_DISPLAY_NAME]
    await ctx.db.execute(
        insert(MessageAttachment).values(
            id=attachment_id,
            agency_id=ctx.agency_id,
            conversation_id=conversation_id,
            uploaded_by=ctx.user_id,
            object_key=key,
            display_filename=name,
            content_type=content_type,
            size_bytes=len(data),
            sha256=hashlib.sha256(data).hexdigest(),
        )
    )
    row = AttachmentRow(
        attachment_id,
        conversation_id,
        None,
        ctx.user_id,
        key,
        name,
        content_type,
        len(data),
        "pending",
        None,
    )
    return (await refresh(ctx.db, store, scanner, [row]))[0]


async def link(
    ctx: Ctx, conversation_id: UUID, message_id: UUID, attachment_ids: list[UUID]
) -> int:
    """Attach confirmed files to a new message (spec section 7): each must be the caller's own,
    in this conversation, not yet sent, not purged, and `clean` or `pending`."""
    ids = list(dict.fromkeys(attachment_ids))
    if len(ids) > MAX_ATTACHMENTS:
        raise invalid("attachment_ids", TOO_MANY, None)
    if not ids:
        return 0
    rows = [
        AttachmentRow(*r)
        for r in await ctx.db.execute(
            select(*_COLUMNS).where(MessageAttachment.id.in_(ids)).with_for_update()
        )
    ]
    usable = [
        a
        for a in rows
        if a.uploaded_by == ctx.user_id
        and a.conversation_id == conversation_id
        and a.message_id is None
        and a.purged_at is None
        and a.scan_status in ("pending", "clean")
    ]
    if len(usable) != len(ids):
        raise invalid("attachment_ids", NOT_USABLE, None)
    await ctx.db.execute(
        update(MessageAttachment).where(MessageAttachment.id.in_(ids)).values(message_id=message_id)
    )
    return len(ids)


async def download(
    ctx: Ctx, store: DocumentStore, scanner: Scanner, conversation_id: UUID, attachment_id: UUID
) -> AttachmentDownloadOut:
    """A 5-minute link after the permission check (the caller checked the conversation). Only
    sent files and the caller's own unsent ones exist for them; pending ones are 409, infected,
    failed and purged ones 410."""
    r = (
        await ctx.db.execute(
            select(*_COLUMNS).where(
                MessageAttachment.id == attachment_id,
                MessageAttachment.conversation_id == conversation_id,
            )
        )
    ).one_or_none()
    if r is None:
        raise NotFound("attachment not found")
    a = AttachmentRow(*r)
    if a.message_id is None and a.uploaded_by != ctx.user_id:
        raise NotFound("attachment not found")
    if a.purged_at is not None:
        raise FileGone(REMOVED)
    a = (await refresh(ctx.db, store, scanner, [a]))[0]
    if a.scan_status == "pending":
        raise Conflict(STILL_CHECKING)
    if a.scan_status != "clean":
        raise FileGone(NOT_ACCEPTED)
    url = store.presign_get(
        a.object_key,
        filename=a.display_filename,
        content_type=a.content_type,
        expires=DOWNLOAD_SECONDS,
    )
    return AttachmentDownloadOut(url=url, expires_in=DOWNLOAD_SECONDS)
