from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.agreements import service, uploads, workflow
from app.agreements.notifications import Notice, notify_notices
from app.agreements.schemas import (
    AgreementEventOut,
    AgreementListItem,
    AgreementOut,
    AgreementStatus,
    AgreementSummaryOut,
    CancelIn,
    CompleteIn,
    ConfirmIn,
    CorrectionIn,
    DownloadOut,
    PresignIn,
    PresignOut,
    ReleaseIn,
)
from app.auth.deps import Ctx, require
from app.core.documents import DocumentStore, get_documents
from app.core.pagination import DEFAULT_LIMIT, Page, clamp_limit
from app.notifications.service import deliver

router = APIRouter(prefix="/api/v1", tags=["agreements"])


async def _finish(
    request: Request, ctx: Ctx, agreement_id: UUID, notices: list[Notice]
) -> AgreementOut:
    """Read the result, write the in-app entries, commit, then send the emails (never before
    the commit)."""
    out = await service.get_detail(ctx, agreement_id)
    pending = await notify_notices(ctx, notices)
    await ctx.db.commit()
    settings = request.app.state.settings
    await deliver(ctx, request.app.state.email, settings.app_base_url, pending)
    return out


@router.get("/tenancies/{tenancy_id}/agreement", response_model=AgreementOut)
async def get_tenancy_agreement(
    tenancy_id: UUID,
    request: Request,
    ctx: Ctx = Depends(require("agreements.view")),
) -> AgreementOut:
    out = await service.get_for_tenancy(ctx, tenancy_id)
    if (
        any(f.scan_status == "pending" for f in out.files)
        and request.app.state.settings.documents_bucket
    ):
        store: DocumentStore = request.app.state.documents
        if await uploads.refresh_scans(ctx, store, request.app.state.scanner, out.id):
            out = await service.get_detail(ctx, out.id)
            await ctx.db.commit()
    return out


@router.get("/agreements", response_model=Page[AgreementListItem])
async def list_agreements(
    property_id: UUID | None = None,
    status: AgreementStatus | None = None,
    include_closed: bool = False,
    action_needed: bool = False,
    limit: int = DEFAULT_LIMIT,
    cursor: str | None = None,
    ctx: Ctx = Depends(require("agreements.view")),
) -> Page[AgreementListItem]:
    return await service.list_agreements(
        ctx,
        property_id=property_id,
        status=status,
        include_closed=include_closed,
        action_needed=action_needed,
        limit=clamp_limit(limit),
        cursor=cursor,
    )


# Declared before /agreements/{agreement_id} so "summary" is never read as an id.
@router.get("/agreements/summary", response_model=AgreementSummaryOut)
async def agreements_summary(
    ctx: Ctx = Depends(require("agreements.manage")),
) -> AgreementSummaryOut:
    return await service.get_summary(ctx)


@router.get("/agreements/{agreement_id}", response_model=AgreementOut)
async def get_agreement(
    agreement_id: UUID, ctx: Ctx = Depends(require("agreements.view"))
) -> AgreementOut:
    return await service.get_detail(ctx, agreement_id)


@router.get("/agreements/{agreement_id}/events", response_model=list[AgreementEventOut])
async def agreement_events(
    agreement_id: UUID, ctx: Ctx = Depends(require("agreements.view"))
) -> list[AgreementEventOut]:
    return await service.list_events(ctx, agreement_id)


@router.post("/agreements/{agreement_id}/files/presign", response_model=PresignOut)
async def presign_agreement_file(
    agreement_id: UUID,
    body: PresignIn,
    request: Request,
    store: DocumentStore = Depends(get_documents),
    ctx: Ctx = Depends(require("agreements.manage", "agreements.sign")),
) -> PresignOut:
    return await uploads.presign(ctx, request, store, agreement_id, body)


@router.post("/agreements/{agreement_id}/files", response_model=AgreementOut, status_code=201)
async def confirm_agreement_file(
    agreement_id: UUID,
    body: ConfirmIn,
    request: Request,
    store: DocumentStore = Depends(get_documents),
    ctx: Ctx = Depends(require("agreements.manage", "agreements.sign")),
) -> AgreementOut:
    notices = await uploads.confirm(
        ctx, request, store, request.app.state.scanner, agreement_id, body
    )
    return await _finish(request, ctx, agreement_id, notices)


@router.get("/agreements/{agreement_id}/files/{file_id}/download", response_model=DownloadOut)
async def download_agreement_file(
    agreement_id: UUID,
    file_id: UUID,
    request: Request,
    store: DocumentStore = Depends(get_documents),
    ctx: Ctx = Depends(require("agreements.view")),
) -> DownloadOut:
    out = await uploads.download(ctx, store, request.app.state.scanner, agreement_id, file_id)
    await ctx.db.commit()
    return out


@router.post("/agreements/{agreement_id}/approve", response_model=AgreementOut)
async def approve_agreement(
    agreement_id: UUID, request: Request, ctx: Ctx = Depends(require("agreements.approve"))
) -> AgreementOut:
    return await _finish(request, ctx, agreement_id, await workflow.approve(ctx, agreement_id))


@router.post("/agreements/{agreement_id}/release", response_model=AgreementOut)
async def release_agreement(
    agreement_id: UUID,
    body: ReleaseIn,
    request: Request,
    ctx: Ctx = Depends(require("agreements.manage")),
) -> AgreementOut:
    notices = await workflow.release(ctx, agreement_id, body)
    return await _finish(request, ctx, agreement_id, notices)


@router.post("/agreements/{agreement_id}/review", response_model=AgreementOut)
async def start_agreement_review(
    agreement_id: UUID, request: Request, ctx: Ctx = Depends(require("agreements.manage"))
) -> AgreementOut:
    notices = await workflow.start_review(ctx, agreement_id)
    return await _finish(request, ctx, agreement_id, notices)


@router.post("/agreements/{agreement_id}/signers/{signer_id}/accept", response_model=AgreementOut)
async def accept_signed_copy(
    agreement_id: UUID,
    signer_id: UUID,
    request: Request,
    ctx: Ctx = Depends(require("agreements.manage")),
) -> AgreementOut:
    notices = await workflow.accept(ctx, agreement_id, signer_id)
    return await _finish(request, ctx, agreement_id, notices)


@router.post(
    "/agreements/{agreement_id}/signers/{signer_id}/correction", response_model=AgreementOut
)
async def request_signed_copy_correction(
    agreement_id: UUID,
    signer_id: UUID,
    body: CorrectionIn,
    request: Request,
    ctx: Ctx = Depends(require("agreements.manage")),
) -> AgreementOut:
    notices = await workflow.request_correction(ctx, agreement_id, signer_id, body)
    return await _finish(request, ctx, agreement_id, notices)


@router.post("/agreements/{agreement_id}/complete", response_model=AgreementOut)
async def complete_agreement(
    agreement_id: UUID,
    body: CompleteIn,
    request: Request,
    ctx: Ctx = Depends(require("agreements.manage")),
) -> AgreementOut:
    notices = await workflow.complete(ctx, agreement_id, body)
    return await _finish(request, ctx, agreement_id, notices)


@router.post("/agreements/{agreement_id}/cancel", response_model=AgreementOut)
async def cancel_agreement(
    agreement_id: UUID,
    body: CancelIn,
    request: Request,
    ctx: Ctx = Depends(require("agreements.manage")),
) -> AgreementOut:
    notices = await workflow.cancel(ctx, agreement_id, body)
    return await _finish(request, ctx, agreement_id, notices)
