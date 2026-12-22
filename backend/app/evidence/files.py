"""Evidence files for issues and complaints (spec 8a, section 8) and inspections (spec 8b,
section 8).

A file is uploaded by presigned POST into `incoming/`, bound in Redis to its uploader, the
workspace, the record type and the property (and tenancy) for one hour. Confirm reads at most
10 MB, sniffs the real format, cleans photos (orientation, sRGB, no metadata, long edge capped,
a WebP thumbnail), hashes the cleaned bytes and stores exactly those bytes under `evidence/`,
the prefix the malware scan protects; the original upload is never kept. A confirmed file is
staged until a report or update links it to its record. Downloads are 5-minute links after the
permission check, clean files only. Audit rows hold ids and codes only.

Each record type registers a `Subject` (spec 8b, section 8): its record and update columns,
its view permission, its limits and messages, and who may open its linked files. A type that
is not registered is a programming error, never a fall-back to another type.
"""

import asyncio
import dataclasses
import hashlib
import json
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from fastapi import Request
from sqlalchemy import ColumnElement, func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.access.resources import require_resource
from app.access.service import audit
from app.agreements.files import JPEG, PDF, PNG, WEBP, display_filename, sniff
from app.agreements.uploads import _scan_result
from app.auth.deps import Ctx
from app.complaints.models import ComplaintUpdate
from app.complaints.resolver import ComplaintResolver
from app.core.config import Settings
from app.core.documents import DocumentStore
from app.core.errors import Conflict, NotFound, ProblemError
from app.core.evidence_images import InvalidImage, clean_evidence_image
from app.core.media import MediaNotFound, MediaTooLarge
from app.core.scanning import Scanner
from app.evidence.models import MAX_PER_ENTRY, MAX_PER_RECORD, EvidenceFile
from app.evidence.schemas import EvidencePresignIn, EvidencePresignOut, FileLinkOut, FileOut
from app.inspections.models import InspectionReport
from app.inspections.resolver import InspectionResolver
from app.listings.schemas import PresignedPostOut
from app.rent.models import DEPOSIT_FILES_PER_BATCH, MAX_DEPOSIT_FILES, TenancyDeposit
from app.viewings.rules import invalid

SOURCE_TYPES = (PDF, JPEG, PNG, WEBP)
IMAGE_TYPES = (JPEG, PNG, WEBP)
THUMB_TYPE = "image/webp"
MAX_DISPLAY_NAME = 200
UPLOAD_TTL_SECONDS = 3600
LINK_SECONDS = 300
TOO_MANY = "You can attach up to {limit} files at a time"
RECORD_FULL = "This record already has the maximum of {limit} files"
INSPECTION_TOO_MANY = "You can add up to {limit} files at a time"
INSPECTION_FULL = "This inspection already has the maximum of {limit} photos and files"
DEPOSIT_TOO_MANY = "You can add up to {limit} files at a time"
DEPOSIT_FULL = "This deposit already has the maximum of {limit} files"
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
    inspection_id: UUID | None
    deposit_id: UUID | None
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
    captured_at: datetime | None
    created_at: datetime

    @property
    def record_id(self) -> UUID | None:
        value: UUID | None = getattr(self, subject(self.subject_type).record_attr)
        return value

    @property
    def update_id(self) -> UUID | None:
        attr = subject(self.subject_type).update_attr
        value: UUID | None = getattr(self, attr) if attr is not None else None
        return value


@dataclasses.dataclass(frozen=True)
class Limits:
    per_batch: int
    per_record: int


@dataclasses.dataclass(frozen=True)
class Subject:
    """How one record type uses evidence files (spec 8b, section 8)."""

    kind: str
    record_attr: str  # the EvidenceFile column holding the record id
    update_attr: str | None  # the column holding the update id; None when files join the record
    view_permission: str
    limits: Callable[[Settings | None], Limits]
    too_many: str  # with {limit}
    record_full: str  # with {limit}
    # Whether the caller may open a file linked to a record (after the view permission check).
    visible: Callable[[Ctx, "FileRow"], Awaitable[bool]]
    keep_capture_time: bool = False

    @property
    def record_column(self) -> Any:
        return getattr(EvidenceFile, self.record_attr)

    @property
    def update_column(self) -> Any:
        return getattr(EvidenceFile, self.update_attr) if self.update_attr else None


_SUBJECTS: dict[str, Subject] = {}


def register_subject(entry: Subject) -> None:
    """Register a record type. The same entry again is harmless; a different one for the same
    type is a programming error."""
    existing = _SUBJECTS.get(entry.kind)
    if existing is not None and existing != entry:
        raise ValueError(f"a different evidence subject is already registered for {entry.kind!r}")
    _SUBJECTS[entry.kind] = entry


def subject(kind: str) -> Subject:
    try:
        return _SUBJECTS[kind]
    except KeyError:
        raise ValueError(f"unsupported evidence subject type: {kind!r}") from None


def unlinked() -> ColumnElement[bool]:
    """A file that belongs to no record yet: every record column is empty."""
    return func.coalesce(*(s.record_column for s in _SUBJECTS.values())).is_(None)


_COLUMNS = (
    EvidenceFile.id,
    EvidenceFile.subject_type,
    EvidenceFile.property_id,
    EvidenceFile.issue_id,
    EvidenceFile.complaint_id,
    EvidenceFile.issue_update_id,
    EvidenceFile.complaint_update_id,
    EvidenceFile.inspection_id,
    EvidenceFile.deposit_id,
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
    EvidenceFile.captured_at,
    EvidenceFile.created_at,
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
        captured_at=f.captured_at,
        created_at=f.created_at,
    )


async def files_of(db: AsyncSession, subject_type: str, record_id: UUID) -> list[FileRow]:
    """Every file linked to one record, oldest first."""
    rows = await db.execute(
        select(*_COLUMNS)
        .where(subject(subject_type).record_column == record_id)
        .order_by(EvidenceFile.created_at, EvidenceFile.id)
    )
    return [FileRow(*r) for r in rows]


async def files_by_id(db: AsyncSession, file_ids: list[UUID]) -> dict[UUID, FileRow]:
    """The files with these ids (any state), by id."""
    if not file_ids:
        return {}
    rows = await db.execute(select(*_COLUMNS).where(EvidenceFile.id.in_(file_ids)))
    return {r[0]: FileRow(*r) for r in rows}


async def counts_of(db: AsyncSession, subject_type: str, record_ids: list[UUID]) -> dict[UUID, int]:
    """How many files each record has (for list rows)."""
    if not record_ids:
        return {}
    column = subject(subject_type).record_column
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
    subject(staging.subject_type)  # refuses a record type this module cannot serve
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


async def _clean(
    request: Request, data: bytes, source_type: str, *, capture_time: bool
) -> tuple[bytes, str, Any]:
    """(stored bytes, stored type, cleaned image or None). PDFs are stored as uploaded. With
    `capture_time` the photo's device capture time is read before its metadata is dropped."""
    if source_type == PDF:
        return data, PDF, None
    slots: asyncio.Semaphore = request.app.state.photo_slots
    max_edge: int = request.app.state.settings.evidence_max_edge
    extra = {"uploaded_at": datetime.now(UTC)} if capture_time else {}
    try:
        async with slots:
            cleaned = await asyncio.to_thread(
                clean_evidence_image, data, source_type, max_edge=max_edge, **extra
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
    entry = subject(str(bound["subject_type"]))
    stored, content_type, image = await _clean(
        request, data, source_type, capture_time=entry.keep_capture_time
    )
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
    captured_at = image.captured_at if image is not None and entry.keep_capture_time else None
    created_at: datetime = (
        await ctx.db.execute(
            insert(EvidenceFile)
            .values(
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
                captured_at=captured_at,
            )
            .returning(EvidenceFile.created_at)
        )
    ).scalar_one()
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
        inspection_id=None,
        deposit_id=None,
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
        captured_at=captured_at,
        created_at=created_at,
    )
    return (await refresh(ctx.db, store, scanner, [row]))[0]


async def link(
    ctx: Ctx,
    file_ids: list[UUID],
    *,
    subject_type: str,
    property_id: UUID,
    record_id: UUID,
    update_id: UUID | None,
    settings: Settings | None = None,
    tenancy_id: UUID | None = None,
) -> int:
    """Link staged files to a record (and, for record types with updates, the update that adds
    them; spec 8a 7.1, 8b 7.3): each must be the caller's own, staged for the same record type
    and property, linked to no record, not purged, and `clean` or `pending`; the per-call and
    per-record limits come from the subject. When `tenancy_id` is given (deposit files), each file
    must also have been staged for that tenancy. Returns the number linked."""
    entry = subject(subject_type)
    limits = entry.limits(settings)
    ids = list(dict.fromkeys(file_ids))
    if len(ids) > limits.per_batch:
        raise invalid("file_ids", entry.too_many.format(limit=limits.per_batch), None)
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
        and f.record_id is None  # linked to no record of its own subject (D23)
        and f.purged_at is None
        and f.scan_status in ("pending", "clean")
    ]
    if tenancy_id is not None and usable:
        staged_for = {
            r[0]: r[1]
            for r in await ctx.db.execute(
                select(EvidenceFile.id, EvidenceFile.tenancy_id).where(
                    EvidenceFile.id.in_([f.id for f in usable])
                )
            )
        }
        usable = [f for f in usable if staged_for.get(f.id) == tenancy_id]
    if len(usable) != len(ids):
        raise invalid("file_ids", NOT_USABLE, None)
    existing = (
        await ctx.db.execute(select(func.count()).where(entry.record_column == record_id))
    ).scalar_one()
    if existing + len(ids) > limits.per_record:
        raise invalid("file_ids", entry.record_full.format(limit=limits.per_record), None)
    values: dict[Any, UUID | None] = {entry.record_column: record_id}
    if entry.update_column is not None:
        values[entry.update_column] = update_id
    await ctx.db.execute(update(EvidenceFile).where(EvidenceFile.id.in_(ids)).values(values))
    return len(ids)


async def _issue_visible(ctx: Ctx, f: FileRow) -> bool:
    """Whoever can see the issue (spec 8a, 6.2)."""
    try:
        await require_resource(ctx, "issue", f.issue_id)  # type: ignore[arg-type]
    except NotFound:
        return False
    return True


async def _complaint_visible(ctx: Ctx, f: FileRow) -> bool:
    """The `full` level only, and files of internal entries only for the managing side."""
    if f.complaint_id is None or await ComplaintResolver().level(ctx, f.complaint_id) != "full":
        return False
    if f.complaint_update_id is not None and not ctx.has("complaints.manage"):
        visibility = (
            await ctx.db.execute(
                select(ComplaintUpdate.visibility).where(
                    ComplaintUpdate.id == f.complaint_update_id
                )
            )
        ).scalar_one()
        return bool(visibility == "shared")
    return True


async def _inspection_visible(ctx: Ctx, f: FileRow) -> bool:
    """Spec 8b, section 8: the managing side always (the draft included); landlords when the
    file is in a published version; tenants when it is in a version shared with them."""
    if f.inspection_id is None:
        return False
    level = await InspectionResolver().level(ctx, f.inspection_id)
    if level == "manage":
        return True
    if level is None:
        return False
    stmt = select(InspectionReport.id).where(
        InspectionReport.inspection_id == f.inspection_id,
        InspectionReport.file_ids.contains([f.id]),
    )
    if level == "tenant":
        stmt = stmt.where(InspectionReport.shared_with_tenants_at.is_not(None))
    return (await ctx.db.execute(stmt.limit(1))).first() is not None


async def _deposit_visible(ctx: Ctx, f: FileRow) -> bool:
    """Spec 6c, 6.1: whoever can see the deposit's tenancy (the managing side, landlords of the
    property, tenants of the tenancy)."""
    if f.deposit_id is None:
        return False
    tenancy_id = (
        await ctx.db.execute(
            select(TenancyDeposit.tenancy_id).where(TenancyDeposit.id == f.deposit_id)
        )
    ).scalar_one_or_none()
    if tenancy_id is None:
        return False
    try:
        await require_resource(ctx, "tenancy", tenancy_id)
    except NotFound:
        return False
    return True


def _deposit_limits(settings: Settings | None) -> Limits:
    return Limits(DEPOSIT_FILES_PER_BATCH, MAX_DEPOSIT_FILES)


def _case_limits(settings: Settings | None) -> Limits:
    return Limits(MAX_PER_ENTRY, MAX_PER_RECORD)


def _inspection_limits(settings: Settings | None) -> Limits:
    if settings is None:
        return Limits(10, 200)  # the settings' defaults (spec 5.12)
    return Limits(settings.inspection_files_per_batch, settings.inspection_max_files)


register_subject(
    Subject(
        kind="issue",
        record_attr="issue_id",
        update_attr="issue_update_id",
        view_permission="issues.view",
        limits=_case_limits,
        too_many=TOO_MANY,
        record_full=RECORD_FULL,
        visible=_issue_visible,
    )
)
register_subject(
    Subject(
        kind="complaint",
        record_attr="complaint_id",
        update_attr="complaint_update_id",
        view_permission="complaints.view",
        limits=_case_limits,
        too_many=TOO_MANY,
        record_full=RECORD_FULL,
        visible=_complaint_visible,
    )
)
register_subject(
    Subject(
        kind="inspection",
        record_attr="inspection_id",
        update_attr=None,
        view_permission="inspections.view",
        limits=_inspection_limits,
        too_many=INSPECTION_TOO_MANY,
        record_full=INSPECTION_FULL,
        visible=_inspection_visible,
        keep_capture_time=True,
    )
)
register_subject(
    Subject(
        kind="deposit",
        record_attr="deposit_id",
        update_attr=None,
        view_permission="rent.view",
        limits=_deposit_limits,
        too_many=DEPOSIT_TOO_MANY,
        record_full=DEPOSIT_FULL,
        visible=_deposit_visible,
    )
)


async def _visible_file(ctx: Ctx, file_id: UUID) -> FileRow:
    """The file, if the caller may open it (spec 8a 6.2, 8b 8): staged files only for their
    uploader; linked ones for holders of the subject's view permission whom the subject lets
    see it. Anything else is 404."""
    r = (await ctx.db.execute(select(*_COLUMNS).where(EvidenceFile.id == file_id))).one_or_none()
    if r is None:
        raise NotFound(FILE_NOT_FOUND)
    f = FileRow(*r)
    if f.record_id is None:
        if f.uploaded_by != ctx.user_id:
            raise NotFound(FILE_NOT_FOUND)
        return f
    entry = subject(f.subject_type)
    # The route accepts any view permission: the file's own subject decides.
    if not ctx.has(entry.view_permission) or not await entry.visible(ctx, f):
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
