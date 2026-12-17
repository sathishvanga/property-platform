from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.auth.deps import Ctx, require
from app.cases import limits
from app.complaints import notify, service
from app.complaints.schemas import (
    ComplaintCategory,
    ComplaintCloseIn,
    ComplaintFileIn,
    ComplaintIn,
    ComplaintListItem,
    ComplaintOut,
    ComplaintPatchIn,
    ComplaintStatus,
    ComplaintStatusIn,
    ComplaintSummaryCountsOut,
    ComplaintSummaryOut,
    ComplaintUpdateIn,
    ComplaintUpdateOut,
    NewComplaintFileIn,
)
from app.core.documents import DocumentStore, get_documents
from app.core.pagination import DEFAULT_LIMIT, Page, clamp_limit
from app.core.ratelimit import rate_limit
from app.evidence.schemas import EvidencePresignOut
from app.notifications.service import PendingEmail, deliver

router = APIRouter(prefix="/api/v1", tags=["complaints"])
# A tenant raises on their own tenancy; the managing side records on a tenant's behalf.
_raise = require("complaints.manage", "complaints.raise")
WRITE_LIMIT = [Depends(rate_limit("case-write", "rate_limit_auth_per_minute"))]


async def _commit_and_deliver(
    request: Request, ctx: Ctx, pending: list[PendingEmail], limit: limits.Kind | None
) -> None:
    """Commit, count the hourly limit, then send the emails (never before the commit)."""
    await ctx.db.commit()
    if limit is not None:
        await limits.count(request, limit, ctx.user_id)
    settings = request.app.state.settings
    await deliver(ctx, request.app.state.email, settings.app_base_url, pending)


def _files(request: Request) -> service.Files | None:
    if request.app.state.settings.documents_bucket:
        return request.app.state.documents, request.app.state.scanner
    return None


@router.get("/complaints", response_model=Page[ComplaintListItem])
async def list_complaints(
    status: ComplaintStatus | None = None,
    category: ComplaintCategory | None = None,
    property_id: UUID | None = None,
    overdue: bool = False,
    open: bool = False,
    handler: str | None = None,
    limit: int = DEFAULT_LIMIT,
    cursor: str | None = None,
    ctx: Ctx = Depends(require("complaints.view")),
) -> Page[ComplaintListItem]:
    return await service.list_complaints(
        ctx,
        status=status,
        category=category,
        property_id=property_id,
        overdue=overdue,
        mine=handler == "me",
        open_only=open,
        limit=clamp_limit(limit),
        cursor=cursor,
    )


@router.get("/complaints/summary", response_model=ComplaintSummaryCountsOut)
async def complaint_summary(
    ctx: Ctx = Depends(require("complaints.view")),
) -> ComplaintSummaryCountsOut:
    return await service.summary(ctx)


@router.post("/complaints/files/presign", response_model=EvidencePresignOut)
async def presign_new_complaint_file(
    body: NewComplaintFileIn,
    request: Request,
    store: DocumentStore = Depends(get_documents),
    ctx: Ctx = Depends(_raise),
) -> EvidencePresignOut:
    return await service.presign_new(ctx, request, store, body)


@router.post("/complaints", response_model=ComplaintOut, status_code=201, dependencies=WRITE_LIMIT)
async def raise_complaint(
    body: ComplaintIn, request: Request, ctx: Ctx = Depends(_raise)
) -> ComplaintOut:
    await limits.check(request, "case", ctx.user_id)
    complaint_id = await service.create_complaint(ctx, body)
    row, _ = await service.visible(ctx, complaint_id)
    pending = await notify.submitted(ctx, row)
    out = await service.build_out(ctx, row)
    await _commit_and_deliver(request, ctx, pending, "case")
    return out


@router.get("/complaints/{complaint_id}", response_model=ComplaintOut | ComplaintSummaryOut)
async def get_complaint(
    complaint_id: UUID, request: Request, ctx: Ctx = Depends(require("complaints.view"))
) -> ComplaintOut | ComplaintSummaryOut:
    files = _files(request)
    out = await service.get_complaint(ctx, complaint_id, files)
    if files is not None:
        await ctx.db.commit()
    return out


@router.get("/complaints/{complaint_id}/updates", response_model=Page[ComplaintUpdateOut])
async def list_complaint_updates(
    complaint_id: UUID,
    request: Request,
    cursor: str | None = None,
    limit: int = DEFAULT_LIMIT,
    ctx: Ctx = Depends(require("complaints.view")),
) -> Page[ComplaintUpdateOut]:
    files = _files(request)
    out = await service.list_updates(
        ctx, complaint_id, cursor=cursor, limit=clamp_limit(limit), files=files
    )
    if files is not None:
        await ctx.db.commit()
    return out


@router.post("/complaints/{complaint_id}/files/presign", response_model=EvidencePresignOut)
async def presign_complaint_file(
    complaint_id: UUID,
    body: ComplaintFileIn,
    request: Request,
    store: DocumentStore = Depends(get_documents),
    ctx: Ctx = Depends(require("complaints.view")),
) -> EvidencePresignOut:
    return await service.presign_for(ctx, request, store, complaint_id, body)


@router.post(
    "/complaints/{complaint_id}/updates",
    response_model=ComplaintUpdateOut,
    status_code=201,
    dependencies=WRITE_LIMIT,
)
async def add_complaint_update(
    complaint_id: UUID,
    body: ComplaintUpdateIn,
    request: Request,
    ctx: Ctx = Depends(require("complaints.view")),
) -> ComplaintUpdateOut:
    await limits.check(request, "case-update", ctx.user_id)
    row, created = await service.add_update(ctx, complaint_id, body)
    pending = await notify.updated(ctx, row, created)
    out = await service.update_out(ctx, row, created)
    await _commit_and_deliver(request, ctx, pending, "case-update")
    return out


@router.post(
    "/complaints/{complaint_id}/status", response_model=ComplaintUpdateOut, status_code=201
)
async def change_complaint_status(
    complaint_id: UUID,
    body: ComplaintStatusIn,
    request: Request,
    ctx: Ctx = Depends(require("complaints.manage")),
) -> ComplaintUpdateOut:
    row, created = await service.change_status(ctx, complaint_id, body)
    pending = await notify.updated(ctx, row, created)
    out = await service.update_out(ctx, row, created)
    await _commit_and_deliver(request, ctx, pending, None)
    return out


@router.patch("/complaints/{complaint_id}", response_model=ComplaintOut)
async def patch_complaint(
    complaint_id: UUID,
    body: ComplaintPatchIn,
    request: Request,
    ctx: Ctx = Depends(require("complaints.manage")),
) -> ComplaintOut:
    row, deadline, handler = await service.patch_complaint(ctx, complaint_id, body)
    pending = await notify.updated(ctx, row, deadline) if deadline else []
    if handler is not None:
        pending += await notify.assigned(ctx, complaint_id, handler)
    row, _ = await service.visible(ctx, complaint_id)
    out = await service.build_out(ctx, row)
    await _commit_and_deliver(request, ctx, pending, None)
    return out


@router.post("/complaints/{complaint_id}/close", response_model=ComplaintOut)
async def close_complaint(
    complaint_id: UUID,
    body: ComplaintCloseIn,
    request: Request,
    ctx: Ctx = Depends(require("complaints.manage")),
) -> ComplaintOut:
    row, _ = await service.close(ctx, complaint_id, body)
    pending = await notify.closed(ctx, row)
    row, _ = await service.visible(ctx, complaint_id)
    out = await service.build_out(ctx, row)
    await _commit_and_deliver(request, ctx, pending, None)
    return out
