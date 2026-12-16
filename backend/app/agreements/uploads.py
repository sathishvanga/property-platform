"""Agreement files (spec section 7): presigned upload into `incoming/`, a confirm call that
sniffs, hashes and stores the file under a key built from server ids, and short-lived
downloads of clean files only."""

import dataclasses
import hashlib
import json
import logging
import uuid
from uuid import UUID

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import Request
from sqlalchemy import func

from app.access.service import audit
from app.agreements import repository as repo
from app.agreements.files import (
    ALLOWED_TYPES,
    MAX_FILE_BYTES,
    display_filename,
    incoming_key,
    sniff,
    stored_key,
)
from app.agreements.models import CLOSED_STATUSES, RELEASED_STATUSES
from app.agreements.notifications import Notice, landlord_notices
from app.agreements.schemas import ConfirmIn, DownloadOut, PresignIn, PresignOut
from app.agreements.service import (
    KIND,
    can_download,
    current_unsigned,
    locked_row,
    signer_can_upload,
    view_for,
    visible_row,
)
from app.agreements.workflow import after_signed_upload
from app.auth.deps import Ctx
from app.core.documents import DocumentStore
from app.core.errors import Conflict, Forbidden, NotFound
from app.core.media import MediaNotFound, MediaTooLarge
from app.core.scanning import Scanner, ScanResult
from app.listings.schemas import PresignedPostOut
from app.viewings.rules import invalid

log = logging.getLogger(__name__)
# Only these mean the object is not there (yet). AccessDenied or 403 on a tag read is a missing
# grant and must be logged.
_OBJECT_MISSING_CODES = frozenset({"NoSuchKey", "404"})
UPLOAD_TTL_SECONDS = 3600
DOWNLOAD_SECONDS = 300
NOT_ACCEPTED = "This file could not be accepted"
TOO_LARGE = "The file must be 20 MB or smaller"
NOT_FOUND_UPLOAD = "We could not find the uploaded file. Upload it again."
WRONG_FORMAT = {
    "unsigned": "Upload the agreement as a PDF or Word (DOCX) file",
    "executed": "Upload the agreement as a PDF or Word (DOCX) file",
    "signed": "Upload the signed copy as a PDF, JPEG or PNG file",
}
RESPONSIBILITY = "Confirm that you are responsible for choosing a suitable agreement"


def _upload_key(upload_id: UUID) -> str:
    return f"agreement-upload:{upload_id}"


async def _audit(ctx: Ctx, action: str, agreement_id: UUID, **metadata: object) -> None:
    """Ids and statuses only: never names, file names or free text (spec section 4)."""
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action=action,
        outcome="allowed",
        target_type=KIND,
        target_id=str(agreement_id),
        metadata=dict(metadata) or None,
    )


async def _check_may_upload(
    ctx: Ctx, row: repo.AgreementRow, kind: str, signer_id: UUID | None
) -> repo.SignerRow | None:
    """Who may upload what (spec section 5); returns the signer for a signed copy."""
    view = await view_for(ctx, row)
    if kind in ("unsigned", "executed"):
        if not view.manage:
            await audit(
                ctx.db,
                agency_id=ctx.agency_id,
                actor_user_id=ctx.user_id,
                action="agreement.upload",
                outcome="denied",
                target_type=KIND,
                target_id=str(row.id),
                metadata={"kind": kind},
            )
            await ctx.db.commit()
            raise Forbidden("Only the agency can upload this kind of file")
        if row.status in CLOSED_STATUSES:
            raise Conflict("This agreement is closed")
        if kind == "executed" and row.status not in (
            "under_agency_review",
            "awaiting_other_signature",
        ):
            raise Conflict("Upload the executed copy once every signed copy is accepted")
        return None
    if signer_id is None:
        raise invalid("signer_id", "Choose whose signed copy this is", None)
    signer = next((s for s in await repo.list_signers(ctx.db, row.id) if s.id == signer_id), None)
    if signer is None:
        raise NotFound("signer not found")
    if not view.manage and signer.user_id != ctx.user_id:
        raise NotFound("signer not found")
    if row.status not in RELEASED_STATUSES:
        raise Conflict("Signed copies can be uploaded once the agreement is released")
    if not signer_can_upload(view, row, signer):
        raise Conflict("This signed copy has already been accepted")
    return signer


async def presign(
    ctx: Ctx, request: Request, store: DocumentStore, agreement_id: UUID, body: PresignIn
) -> PresignOut:
    row = await visible_row(ctx, agreement_id)
    await _check_may_upload(ctx, row, body.kind, body.signer_id)
    upload_id = uuid.uuid4()
    post = store.presign_post(
        incoming_key(ctx.agency_id, agreement_id, upload_id), max_bytes=MAX_FILE_BYTES
    )
    # Binds the upload to this caller, agreement, kind and signer for the confirm call.
    await request.app.state.redis.set(
        _upload_key(upload_id),
        json.dumps(
            {
                "agreement_id": str(agreement_id),
                "user_id": str(ctx.user_id),
                "kind": body.kind,
                "signer_id": str(body.signer_id) if body.signer_id else None,
            }
        ),
        ex=UPLOAD_TTL_SECONDS,
    )
    return PresignOut(
        upload_id=upload_id,
        upload=PresignedPostOut(url=post.url, fields=post.fields),
        max_bytes=MAX_FILE_BYTES,
    )


async def _bound(request: Request, ctx: Ctx, agreement_id: UUID, body: ConfirmIn) -> None:
    raw = await request.app.state.redis.get(_upload_key(body.upload_id))
    expected = {
        "agreement_id": str(agreement_id),
        "user_id": str(ctx.user_id),
        "kind": body.kind,
        "signer_id": str(body.signer_id) if body.signer_id else None,
    }
    if raw is None or json.loads(raw) != expected:
        # Unknown, expired, already confirmed, or asked for by someone else.
        raise invalid("upload_id", NOT_FOUND_UPLOAD, None)


def _check_unsigned_details(body: ConfirmIn) -> None:
    for field in ("title", "document_type", "jurisdiction"):
        if getattr(body, field) is None:
            raise invalid(field, "This field is required for the agreement", None)
    if not body.responsibility_confirmed:
        raise invalid("responsibility_confirmed", RESPONSIBILITY, False)


async def confirm(
    ctx: Ctx,
    request: Request,
    store: DocumentStore,
    scanner: Scanner,
    agreement_id: UUID,
    body: ConfirmIn,
) -> list[Notice]:
    """Read the upload (at most 20 MiB), check its real format, store it under a server key,
    record it with its hash and scan state, and move the workflow on. The caller commits."""
    await visible_row(ctx, agreement_id)
    await _bound(request, ctx, agreement_id, body)
    if body.kind == "unsigned":
        _check_unsigned_details(body)
    source = incoming_key(ctx.agency_id, agreement_id, body.upload_id)
    try:
        data = await store.get(source, max_bytes=MAX_FILE_BYTES)
    except MediaTooLarge as exc:
        raise invalid("upload_id", TOO_LARGE, None) from exc
    except MediaNotFound as exc:
        raise invalid("upload_id", NOT_FOUND_UPLOAD, None) from exc
    content_type = sniff(data)
    if content_type is None or content_type not in ALLOWED_TYPES[body.kind]:
        raise invalid("upload_id", WRONG_FORMAT[body.kind], None)
    if body.kind == "signed" and body.signer_id is None:  # pragma: no cover - bound at presign
        raise invalid("signer_id", "Choose whose signed copy this is", None)

    row = await locked_row(ctx, agreement_id)
    signer = await _check_may_upload(ctx, row, body.kind, body.signer_id)
    on_behalf = signer is not None and signer.user_id != ctx.user_id
    if on_behalf and not body.on_behalf_reason:
        raise invalid(
            "on_behalf_reason", "Say why you are uploading this on the signer's behalf", None
        )
    files = await repo.list_files(ctx.db, agreement_id)
    current = current_unsigned(files)
    file_id = uuid.uuid4()
    key = stored_key(ctx.agency_id, agreement_id, file_id)
    # Write the bytes that were read, sniffed and hashed: the incoming object may have been
    # replaced since (the presigned POST can be reused until it expires).
    await store.put(key, data, content_type=content_type)
    await repo.insert_file(
        ctx.db,
        {
            "id": file_id,
            "agency_id": ctx.agency_id,
            "agreement_id": agreement_id,
            "kind": body.kind,
            "version_no": await repo.next_version(ctx.db, agreement_id, body.kind),
            "version_label": body.version_label if body.kind == "unsigned" else None,
            "supersedes_file_id": current.id if body.kind == "unsigned" and current else None,
            "signed_against_file_id": current.id if body.kind == "signed" and current else None,
            "signer_id": signer.id if signer else None,
            "uploaded_by": ctx.user_id,
            "uploaded_on_behalf_of_signer_id": signer.id if signer and on_behalf else None,
            "on_behalf_reason": body.on_behalf_reason if on_behalf else None,
            "object_key": key,
            "display_filename": display_filename(body.filename, content_type),
            "content_type": content_type,
            "size_bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        },
    )
    # Consume the binding atomically: of two simultaneous confirms only one gets it.
    if await request.app.state.redis.getdel(_upload_key(body.upload_id)) is None:
        raise invalid("upload_id", NOT_FOUND_UPLOAD, None)
    scan = await _scan_result(scanner, store, key)
    if scan != "pending":
        await repo.set_scan_status(ctx.db, file_id, scan)

    notices: list[Notice] = []
    if body.kind == "unsigned":
        notices = await _new_version(ctx, row, file_id, body)
    elif body.kind == "signed" and signer is not None:
        action = "upload_signed" if signer.party == "tenant" else "upload_other_signature"
        await repo.insert_event(
            ctx.db,
            agency_id=ctx.agency_id,
            agreement_id=agreement_id,
            actor_user_id=ctx.user_id,
            action=action,
            file_id=file_id,
            signer_id=signer.id,
            reason=body.on_behalf_reason if on_behalf else None,
        )
        await repo.update_signer(
            ctx.db,
            signer.id,
            {"status": "received", "current_file_id": file_id, "correction_reason": None},
        )
        await _audit(
            ctx,
            f"agreement.{action}",
            agreement_id,
            file_id=str(file_id),
            signer_id=str(signer.id),
            on_behalf=on_behalf,
        )
        notices = await after_signed_upload(ctx, row)
    else:
        await repo.insert_event(
            ctx.db,
            agency_id=ctx.agency_id,
            agreement_id=agreement_id,
            actor_user_id=ctx.user_id,
            action="upload_executed",
            file_id=file_id,
        )
        await _audit(ctx, "agreement.upload_executed", agreement_id, file_id=str(file_id))
    return notices


async def _new_version(
    ctx: Ctx, row: repo.AgreementRow, file_id: UUID, body: ConfirmIn
) -> list[Notice]:
    """A new unsigned version (spec section 3): it supersedes the last, retires the signers
    (a fresh set comes with the next release), goes back to agency_draft_uploaded and needs
    the landlord's approval again where required."""
    retired = await repo.remove_signers(ctx.db, row.id)
    await repo.update_agreement(
        ctx.db,
        row.id,
        {
            "status": "agency_draft_uploaded",
            "title": body.title,
            "document_type": body.document_type,
            "jurisdiction": body.jurisdiction,
            "signing_deadline": body.signing_deadline,
            "responsibility_confirmed_at": func.now(),
            "responsibility_confirmed_by": ctx.user_id,
            "landlord_approved_at": None,
            "landlord_approved_by": None,
        },
    )
    await repo.insert_event(
        ctx.db,
        agency_id=ctx.agency_id,
        agreement_id=row.id,
        actor_user_id=ctx.user_id,
        action="upload_unsigned",
        file_id=file_id,
    )
    await _audit(
        ctx,
        "agreement.upload_unsigned",
        row.id,
        file_id=str(file_id),
        from_status=row.status,
        signers_reset=retired,
    )
    if row.landlord_approval_required:
        return await landlord_notices(ctx, row, "agreement.approval_needed")
    return []


async def _scan_result(
    scanner: Scanner, store: DocumentStore, key: str, *, label: str = "agreement"
) -> ScanResult:
    """The scan result, or `pending` when the object or its tags cannot be read (a missing
    object must not become a 500; the file stays unserved until a result can be read).
    Only the error type is logged: never a key, a name or the storage error text."""
    try:
        return await scanner.result(store, key)
    except MediaNotFound:
        return "pending"
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code")
        if code not in _OBJECT_MISSING_CODES:
            log.error(
                f"{label} scan result unavailable",
                extra={"fields": {"error_type": "ClientError", "aws_error_code": str(code)}},
            )
        return "pending"
    except BotoCoreError as exc:
        log.error(
            f"{label} scan result unavailable",
            extra={"fields": {"error_type": type(exc).__name__}},
        )
        return "pending"


async def refresh_scans(
    ctx: Ctx, store: DocumentStore, scanner: Scanner, agreement_id: UUID
) -> bool:
    """Record GuardDuty results for files still pending (read on view and on download, so no
    event wiring is needed). Returns True when anything changed. The caller commits."""
    changed = False
    for f in await repo.list_files(ctx.db, agreement_id):
        if f.scan_status != "pending" or f.purged_at is not None:
            continue
        result = await _scan_result(scanner, store, f.object_key)
        if result != "pending" and await repo.set_scan_status(ctx.db, f.id, result):
            changed = True
    return changed


async def download(
    ctx: Ctx, store: DocumentStore, scanner: Scanner, agreement_id: UUID, file_id: UUID
) -> DownloadOut:
    """A 5-minute attachment URL, only after the permission check; each issue is a `download`
    event. Files the caller may not see are 404; visible but not yet clean ones are 409."""
    row = await visible_row(ctx, agreement_id)
    f = await repo.get_file(ctx.db, agreement_id, file_id)
    if f is None:
        raise NotFound("file not found")
    if f.scan_status == "pending" and f.purged_at is None:
        result = await _scan_result(scanner, store, f.object_key)
        if result != "pending":
            await repo.set_scan_status(ctx.db, f.id, result)
            f = dataclasses.replace(f, scan_status=result)
    view = await view_for(ctx, row)
    own = await repo.signer_ids_of_user(ctx.db, agreement_id, ctx.user_id)
    # Visibility first (as if clean), so a file the caller may never have is a plain 404.
    if not can_download(
        view, row, dataclasses.replace(f, scan_status="clean", purged_at=None), own
    ):
        raise NotFound("file not found")
    if f.purged_at is not None:
        raise Conflict("This file was removed under the retention policy")
    if f.scan_status == "pending":
        raise Conflict("This file is still being checked. Try again in a minute.")
    if f.scan_status != "clean":
        raise Conflict(NOT_ACCEPTED)
    url = store.presign_get(
        f.object_key,
        filename=f.display_filename,
        content_type=f.content_type,
        expires=DOWNLOAD_SECONDS,
    )
    await repo.insert_event(
        ctx.db,
        agency_id=ctx.agency_id,
        agreement_id=agreement_id,
        actor_user_id=ctx.user_id,
        action="download",
        file_id=file_id,
    )
    await _audit(ctx, "agreement.download", agreement_id, file_id=str(file_id))
    return DownloadOut(url=url, expires_in=DOWNLOAD_SECONDS)
