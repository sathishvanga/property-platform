"""Evidence files for issues and complaints (spec 8a, section 8), shared with 8b inspections.

A file is uploaded by presigned POST into `incoming/`, bound in Redis to its uploader, the
workspace, the record type and the property (and tenancy) for one hour. Confirm reads at most
10 MB, sniffs the real format, cleans photos (orientation, sRGB, no metadata, long edge capped,
a WebP thumbnail), hashes the cleaned bytes and stores exactly those bytes under `evidence/`,
the prefix the malware scan protects; the original upload is never kept. A confirmed file is
staged until a report or update links it to its record. Downloads are 5-minute links after the
permission check, clean files only. Audit rows hold ids and codes only.
"""

import asyncio
import dataclasses
import hashlib
import json
import uuid
from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import Request
from sqlalchemy import func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.access.resources import require_resource
from app.access.service import audit
from app.agreements.files import JPEG, PDF, PNG, WEBP, display_filename, sniff
from app.agreements.uploads import _scan_result
from app.auth.deps import Ctx
from app.complaints.models import ComplaintUpdate
from app.complaints.resolver import ComplaintResolver
from app.core.documents import DocumentStore
from app.core.errors import Conflict, NotFound, ProblemError
from app.core.evidence_images import InvalidImage, clean_evidence_image
from app.core.media import MediaNotFound, MediaTooLarge
from app.core.scanning import Scanner
from app.evidence.models import MAX_PER_ENTRY, MAX_PER_RECORD, EvidenceFile
from app.evidence.schemas import EvidencePresignIn, EvidencePresignOut, FileLinkOut, FileOut
from app.listings.schemas import PresignedPostOut
from app.viewings.rules import invalid

SOURCE_TYPES = (PDF, JPEG, PNG, WEBP)
IMAGE_TYPES = (JPEG, PNG, WEBP)
THUMB_TYPE = "image/webp"
MAX_DISPLAY_NAME = 200
UPLOAD_TTL_SECONDS = 3600
LINK_SECONDS = 300
TOO_MANY = "You can attach up to 5 files at a time"
RECORD_FULL = "This record already has the maximum of 50 files"
NOT_USABLE = "One of the attached files cannot be used"
WRONG_TYPE = "Attach a photo (JPEG, PNG or WebP) or a PDF"
UNREADABLE = "This photo could not be read. Try a different photo."
TOO_LARGE = "Each file must be 10 MB or smaller"
NOT_FOUND_UPLOAD = "We could not find the uploaded file. Upload it again."
STILL_CHECKING = "This file is still being checked. Try again in a minute."
NOT_ACCEPTED = "This file could not be accepted"
REMOVED = "This file was removed under the retention policy"
FILE_NOT_FOUND = "file not found"


class FileGone(ProblemError):
    """A file that will never be served: infected, failed or purged (spec 7.4: 410)."""

    status, type_, title = 410, "gone", "This file is not available"


@dataclasses.dataclass(frozen=True)
class Staging:
    """What an upload is bound to at presign: the record type, its property and tenancy, and
    the record itself when the file is for an existing issue or complaint."""

    subject_type: str
    property_id: UUID
    tenancy_id: UUID | None = None
    record_id: UUID | None = None


@dataclasses.dataclass(frozen=True)
class FileRow:
    id: UUID
    subject_type: str
    property_id: UUID
    issue_id: UUID | None
    complaint_id: UUID | None
    issue_update_id: UUID | None
    complaint_update_id: UUID | None
    uploaded_by: UUID
    object_key: str
    thumb_key: str | None
    display_filename: str
    content_type: str
    size_bytes: int
    width: int | None
    height: int | None
    scan_status: str
    purged_at: datetime | None

    @property
    def record_id(self) -> UUID | None:
        return _pick(self.subject_type, self.issue_id, self.complaint_id)

    @property
    def update_id(self) -> UUID | None:
        return _pick(self.subject_type, self.issue_update_id, self.complaint_update_id)


_COLUMNS = (
    EvidenceFile.id,
    EvidenceFile.subject_type,
    EvidenceFile.property_id,
    EvidenceFile.issue_id,
    EvidenceFile.complaint_id,
    EvidenceFile.issue_update_id,
    EvidenceFile.complaint_update_id,
    EvidenceFile.uploaded_by,
    EvidenceFile.object_key,
    EvidenceFile.thumb_key,
    EvidenceFile.display_filename,
    EvidenceFile.content_type,
    EvidenceFile.size_bytes,
    EvidenceFile.width,
    EvidenceFile.height,
    EvidenceFile.scan_status,
    EvidenceFile.purged_at,
)


def incoming_key(agency_id: UUID, file_id: UUID) -> str:
    """Where the browser uploads; expired by the bucket's `incoming/` lifecycle rule."""
    return f"incoming/{agency_id}/evidence/{file_id}"


def stored_key(agency_id: UUID, subject_type: str, file_id: UUID) -> str:
    """Server ids only (spec 5.6); the record id is not part of the key, so a staged file
    needs no rename when it is linked."""
    return f"evidence/{agency_id}/{subject_type}/{file_id}"


def _binding_key(file_id: UUID) -> str:
    return f"evidence-upload:{file_id}"


def to_out(f: FileRow) -> FileOut:
    return FileOut(
        id=f.id,
        display_filename=f.display_filename,
        content_type=f.content_type,
        size_bytes=f.size_bytes,
        width=f.width,
        height=f.height,
        scan_status=f.scan_status,
        has_thumbnail=f.thumb_key is not None,
    )


def _pick[T](subject_type: str, issue: T, complaint: T) -> T:
    """Explicit dispatch on the record type: a type this module does not know (8b inspections
    will add theirs) is a programming error, never a silent fallback to complaints."""
    if subject_type == "issue":
        return issue
    if subject_type == "complaint":
        return complaint
    raise ValueError(f"unsupported evidence subject type: {subject_type!r}")


def _record_column(subject_type: str) -> Any:
    return _pick(subject_type, EvidenceFile.issue_id, EvidenceFile.complaint_id)


def _update_column(subject_type: str) -> Any:
    return _pick(subject_type, EvidenceFile.issue_update_id, EvidenceFile.complaint_update_id)


async def files_of(db: AsyncSession, subject_type: str, record_id: UUID) -> list[FileRow]:
    """Every file linked to one record, oldest first."""
    rows = await db.execute(
        select(*_COLUMNS)
        .where(_record_column(subject_type) == record_id)
        .order_by(EvidenceFile.created_at, EvidenceFile.id)
    )
    return [FileRow(*r) for r in rows]


async def counts_of(db: AsyncSession, subject_type: str, record_ids: list[UUID]) -> dict[UUID, int]:
    """How many files each record has (for list rows)."""
    if not record_ids:
        return {}
    column = _record_column(subject_type)
    rows = await db.execute(
        select(column, func.count()).where(column.in_(record_ids)).group_by(column)
    )
    return {record_id: count for record_id, count in rows}


async def refresh(
    db: AsyncSession, store: DocumentStore, scanner: Scanner, rows: list[FileRow]
) -> list[FileRow]:
    """Read the scan result of pending files once more; the result is recorded once."""
    out = []
    for f in rows:
        if f.scan_status == "pending" and f.purged_at is None:
            result = await _scan_result(scanner, store, f.object_key, label="evidence file")
            if result != "pending":
                await db.execute(
                    update(EvidenceFile)
                    .where(EvidenceFile.id == f.id, EvidenceFile.scan_status == "pending")
                    .values(scan_status=result)
                )
                f = dataclasses.replace(f, scan_status=result)
        out.append(f)
    return out


async def presign(
    ctx: Ctx,
    request: Request,
    store: DocumentStore,
    staging: Staging,
    body: EvidencePresignIn,
) -> EvidencePresignOut:
    """The caller has checked that the person may add files here. The upload is bound to the
    caller and the staging for the confirm call."""
    _pick(staging.subject_type, None, None)  # refuses a record type this module cannot serve
    max_bytes: int = request.app.state.settings.evidence_max_bytes
    if body.size_bytes > max_bytes:
        raise invalid("size_bytes", TOO_LARGE, body.size_bytes)
    file_id = uuid.uuid4()
    post = store.presign_post(incoming_key(ctx.agency_id, file_id), max_bytes=max_bytes)
    await request.app.state.redis.set(
        _binding_key(file_id),
        json.dumps(
            {
                "agency_id": str(ctx.agency_id),
                "user_id": str(ctx.user_id),
                "subject_type": staging.subject_type,
                "property_id": str(staging.property_id),
                "tenancy_id": str(staging.tenancy_id) if staging.tenancy_id else None,
                "record_id": str(staging.record_id) if staging.record_id else None,
                "filename": body.filename,
            }
        ),
        ex=UPLOAD_TTL_SECONDS,
    )
    return EvidencePresignOut(
        file_id=file_id,
        upload=PresignedPostOut(url=post.url, fields=post.fields),
        max_bytes=max_bytes,
    )


async def _clean(request: Request, data: bytes, source_type: str) -> tuple[bytes, str, Any]:
    """(stored bytes, stored type, cleaned image or None). PDFs are stored as uploaded."""
    if source_type == PDF:
        return data, PDF, None
    slots: asyncio.Semaphore = request.app.state.photo_slots
    max_edge: int = request.app.state.settings.evidence_max_edge
    try:
        async with slots:
            cleaned = await asyncio.to_thread(
                clean_evidence_image, data, source_type, max_edge=max_edge
            )
    except InvalidImage as exc:
        raise invalid("file_id", UNREADABLE, None) from exc
    if len(cleaned.data) > request.app.state.settings.evidence_max_bytes:
        # Re-encoding can grow a file (a palette PNG): refuse it while the upload can still be
        # retried, before the binding is consumed and before anything is stored.
        raise invalid("file_id", TOO_LARGE, None)
    return cleaned.data, cleaned.content_type, cleaned


async def confirm(
    ctx: Ctx, request: Request, store: DocumentStore, scanner: Scanner, file_id: UUID
) -> FileRow:
    """Read the upload once with a size bound, check its real format, clean photos, store the
    cleaned bytes (and the thumbnail) under server keys and record them with their hash and
    scan state. Only the uploader can confirm, once. The caller commits."""
    redis = request.app.state.redis
    raw = await redis.get(_binding_key(file_id))
    bound: dict[str, Any] | None = json.loads(raw) if raw is not None else None
    if (
        bound is None
        or bound["user_id"] != str(ctx.user_id)
        or bound["agency_id"] != str(ctx.agency_id)
    ):
        # Unknown, expired, already confirmed, or asked for by someone else.
        raise invalid("file_id", NOT_FOUND_UPLOAD, None)
    max_bytes: int = request.app.state.settings.evidence_max_bytes
    try:
        data = await store.get(incoming_key(ctx.agency_id, file_id), max_bytes=max_bytes)
    except MediaTooLarge as exc:
        raise invalid("file_id", TOO_LARGE, None) from exc
    except MediaNotFound as exc:
        raise invalid("file_id", NOT_FOUND_UPLOAD, None) from exc
    source_type = sniff(data)
    if source_type not in SOURCE_TYPES:
        raise invalid("file_id", WRONG_TYPE, None)
    stored, content_type, image = await _clean(request, data, source_type)
    # Consume the binding atomically before anything is stored: of two simultaneous or repeated
    # confirms only one gets it, so the stored object cannot be overwritten afterwards.
    if await redis.getdel(_binding_key(file_id)) is None:
        raise invalid("file_id", NOT_FOUND_UPLOAD, None)
    subject_type = str(bound["subject_type"])
    key = stored_key(ctx.agency_id, subject_type, file_id)
    thumb_key = f"{key}.thumb" if image is not None else None
    await store.put(key, stored, content_type=content_type)
    if image is not None and thumb_key is not None:
        await store.put(thumb_key, image.thumb, content_type=THUMB_TYPE)
    name = display_filename(bound["filename"], content_type)[:MAX_DISPLAY_NAME]
    tenancy_id = UUID(bound["tenancy_id"]) if bound["tenancy_id"] else None
    await ctx.db.execute(
        insert(EvidenceFile).values(
            id=file_id,
            agency_id=ctx.agency_id,
            subject_type=subject_type,
            property_id=UUID(bound["property_id"]),
            tenancy_id=tenancy_id,
            uploaded_by=ctx.user_id,
            object_key=key,
            thumb_key=thumb_key,
            display_filename=name,
            content_type=content_type,
            size_bytes=len(stored),
            width=image.width if image is not None else None,
            height=image.height if image is not None else None,
            sha256=hashlib.sha256(stored).hexdigest(),
        )
    )
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action="evidence.upload",
        outcome="allowed",
        target_type=subject_type,
        target_id=bound["record_id"],
        metadata={"file_id": str(file_id), "content_type": content_type},
    )
    row = FileRow(
        id=file_id,
        subject_type=subject_type,
        property_id=UUID(bound["property_id"]),
        issue_id=None,
        complaint_id=None,
        issue_update_id=None,
        complaint_update_id=None,
        uploaded_by=ctx.user_id,
        object_key=key,
        thumb_key=thumb_key,
        display_filename=name,
        content_type=content_type,
        size_bytes=len(stored),
        width=image.width if image is not None else None,
        height=image.height if image is not None else None,
        scan_status="pending",
        purged_at=None,
    )
    return (await refresh(ctx.db, store, scanner, [row]))[0]


async def link(
    ctx: Ctx,
    file_ids: list[UUID],
    *,
    subject_type: str,
    property_id: UUID,
    record_id: UUID,
    update_id: UUID,
) -> int:
    """Link staged files to a record and the update that adds them (spec 7.1): each must be
    the caller's own, staged for the same record type and property, unlinked, not purged, and
    `clean` or `pending`; at most 5 per entry and 50 per record. Returns the number linked."""
    ids = list(dict.fromkeys(file_ids))
    if len(ids) > MAX_PER_ENTRY:
        raise invalid("file_ids", TOO_MANY, None)
    if not ids:
        return 0
    rows = [
        FileRow(*r)
        for r in await ctx.db.execute(
            select(*_COLUMNS).where(EvidenceFile.id.in_(ids)).with_for_update()
        )
    ]
    usable = [
        f
        for f in rows
        if f.uploaded_by == ctx.user_id
        and f.subject_type == subject_type
        and f.property_id == property_id
        and f.issue_id is None
        and f.complaint_id is None
        and f.purged_at is None
        and f.scan_status in ("pending", "clean")
    ]
    if len(usable) != len(ids):
        raise invalid("file_ids", NOT_USABLE, None)
    existing = (
        await ctx.db.execute(select(func.count()).where(_record_column(subject_type) == record_id))
    ).scalar_one()
    if existing + len(ids) > MAX_PER_RECORD:
        raise invalid("file_ids", RECORD_FULL, None)
    await ctx.db.execute(
        update(EvidenceFile)
        .where(EvidenceFile.id.in_(ids))
        .values({_record_column(subject_type): record_id, _update_column(subject_type): update_id})
    )
    return len(ids)


async def _visible_file(ctx: Ctx, file_id: UUID) -> FileRow:
    """The file, if the caller may open it (spec 6.2): staged files only for their uploader;
    linked ones for whoever can see the record, complaint files only at the `full` level, and
    files of internal complaint entries only for the managing side. Anything else is 404."""
    r = (await ctx.db.execute(select(*_COLUMNS).where(EvidenceFile.id == file_id))).one_or_none()
    if r is None:
        raise NotFound(FILE_NOT_FOUND)
    f = FileRow(*r)
    if f.record_id is None:
        if f.uploaded_by != ctx.user_id:
            raise NotFound(FILE_NOT_FOUND)
        return f
    if not ctx.has(f"{f.subject_type}s.view"):  # the route accepts either view permission
        raise NotFound(FILE_NOT_FOUND)
    if f.subject_type == "issue":
        try:
            await require_resource(ctx, "issue", f.record_id)
        except NotFound as exc:
            raise NotFound(FILE_NOT_FOUND) from exc
        return f
    if f.subject_type != "complaint":
        raise ValueError(f"unsupported evidence subject type: {f.subject_type!r}")
    if await ComplaintResolver().level(ctx, f.record_id) != "full":
        raise NotFound(FILE_NOT_FOUND)
    if f.complaint_update_id is not None and not ctx.has("complaints.manage"):
        visibility = (
            await ctx.db.execute(
                select(ComplaintUpdate.visibility).where(
                    ComplaintUpdate.id == f.complaint_update_id
                )
            )
        ).scalar_one()
        if visibility != "shared":
            raise NotFound(FILE_NOT_FOUND)
    return f


async def _servable(ctx: Ctx, store: DocumentStore, scanner: Scanner, file_id: UUID) -> FileRow:
    f = await _visible_file(ctx, file_id)
    if f.purged_at is not None:
        raise FileGone(REMOVED)
    f = (await refresh(ctx.db, store, scanner, [f]))[0]
    if f.scan_status == "pending":
        raise Conflict(STILL_CHECKING)
    if f.scan_status != "clean":
        raise FileGone(NOT_ACCEPTED)
    return f


async def download(ctx: Ctx, store: DocumentStore, scanner: Scanner, file_id: UUID) -> FileLinkOut:
    """A 5-minute attachment link to a clean file; every issued link is audited (spec 10.1)."""
    f = await _servable(ctx, store, scanner, file_id)
    url = store.presign_get(
        f.object_key,
        filename=f.display_filename,
        content_type=f.content_type,
        expires=LINK_SECONDS,
    )
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action="evidence.download",
        outcome="allowed",
        target_type=f.subject_type,
        target_id=str(f.record_id) if f.record_id else None,
        metadata={"file_id": str(f.id), "content_type": f.content_type},
    )
    return FileLinkOut(url=url, expires_in=LINK_SECONDS)


async def thumbnail(ctx: Ctx, store: DocumentStore, scanner: Scanner, file_id: UUID) -> FileLinkOut:
    """A 5-minute inline link to a photo's WebP thumbnail once the original is clean. Not
    audited: high volume, and the same content is already shown in the timeline."""
    f = await _servable(ctx, store, scanner, file_id)
    if f.thumb_key is None:
        raise NotFound(FILE_NOT_FOUND)
    stem = f.display_filename.rsplit(".", 1)[0] or "photo"
    url = store.presign_get(
        f.thumb_key,
        filename=f"{stem}.webp",
        content_type=THUMB_TYPE,
        expires=LINK_SECONDS,
        inline=True,
    )
    return FileLinkOut(url=url, expires_in=LINK_SECONDS)
