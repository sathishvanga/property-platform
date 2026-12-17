from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response

from app.auth.deps import Ctx, require
from app.cases import limits
from app.core.documents import DocumentStore, get_documents
from app.core.pagination import DEFAULT_LIMIT, Page, clamp_limit
from app.core.ratelimit import rate_limit
from app.evidence.schemas import EvidencePresignIn, EvidencePresignOut, FileOut
from app.inspections import notify, reports, service
from app.inspections.schemas import (
    AcknowledgedOut,
    Bucket,
    CommentIn,
    DraftIn,
    DraftOut,
    DuePropertyOut,
    FollowUpDoneIn,
    FollowUpOut,
    InspectionFilesIn,
    InspectionIn,
    InspectionListItem,
    InspectionOut,
    InspectionPatchIn,
    InspectionPurpose,
    InspectionStatus,
    InspectionSummaryOut,
    InspectionUpdateOut,
    LastMessageOut,
    PlanIn,
    PlanOut,
    PublishIn,
    ReasonIn,
    ReportListItem,
    ReportOut,
    ResponseIn,
    ScheduleIn,
    StartFromPreviousIn,
)
from app.notifications.service import PendingEmail, deliver

router = APIRouter(prefix="/api/v1", tags=["inspections"])
_view = require("inspections.view")
_manage = require("inspections.manage")
# The managing side schedules; a landlord of the property requests (spec D4, D5).
_arrange = require("inspections.manage", "inspections.request")
# Per-IP limit on top of the per-person hourly limits (spec 5.12).
WRITE_LIMIT = [Depends(rate_limit("case-write", "rate_limit_auth_per_minute"))]


async def _commit(
    request: Request,
    ctx: Ctx,
    limit: limits.Kind | None,
    pending: list[PendingEmail] | None = None,
) -> None:
    """Commit, count the hourly limit, then send the emails (never before the commit)."""
    await ctx.db.commit()
    if limit is not None:
        await limits.count(request, limit, ctx.user_id)
    if pending:
        settings = request.app.state.settings
        await deliver(ctx, request.app.state.email, settings.app_base_url, pending)


async def _row(ctx: Ctx, inspection_id: UUID) -> Any:
    row, _ = await service.visible_row(ctx, inspection_id)
    return row


@router.get("/properties/{property_id}/inspection-plan", response_model=PlanOut)
async def get_plan(property_id: UUID, ctx: Ctx = Depends(_view)) -> PlanOut:
    return await service.get_plan(ctx, property_id)


@router.put("/properties/{property_id}/inspection-plan", response_model=PlanOut)
async def set_plan(
    property_id: UUID, body: PlanIn, request: Request, ctx: Ctx = Depends(_manage)
) -> PlanOut:
    out = await service.set_plan(ctx, property_id, body)
    await _commit(request, ctx, None)
    return out


@router.get("/inspections", response_model=Page[InspectionListItem])
async def list_inspections(
    status: InspectionStatus | None = None,
    purpose: InspectionPurpose | None = None,
    property_id: UUID | None = None,
    tenancy_id: UUID | None = None,
    bucket: Bucket | None = None,
    limit: int = DEFAULT_LIMIT,
    cursor: str | None = None,
    ctx: Ctx = Depends(_view),
) -> Page[InspectionListItem]:
    return await service.list_inspections(
        ctx,
        status=status,
        purpose=purpose,
        property_id=property_id,
        tenancy_id=tenancy_id,
        bucket=bucket,
        limit=clamp_limit(limit),
        cursor=cursor,
    )


@router.get("/inspections/summary", response_model=InspectionSummaryOut)
async def inspection_summary(ctx: Ctx = Depends(_view)) -> InspectionSummaryOut:
    return await service.summary(ctx)


@router.get("/inspections/due-properties", response_model=Page[DuePropertyOut])
async def due_properties(
    property_id: UUID | None = None,
    limit: int = DEFAULT_LIMIT,
    cursor: str | None = None,
    ctx: Ctx = Depends(require("inspections.manage", "inspections.request")),
) -> Page[DuePropertyOut]:
    return await service.due_properties(
        ctx, property_id=property_id, limit=clamp_limit(limit), cursor=cursor
    )


@router.get("/inspections/last-message", response_model=LastMessageOut)
async def last_message(ctx: Ctx = Depends(_manage)) -> LastMessageOut:
    return LastMessageOut(notice_message=await service.last_message(ctx))


@router.post(
    "/inspections", response_model=InspectionOut, status_code=201, dependencies=WRITE_LIMIT
)
async def create_inspection(
    body: InspectionIn, request: Request, ctx: Ctx = Depends(_arrange)
) -> InspectionOut:
    await limits.check(request, "inspection", ctx.user_id)
    inspection_id, proposed = await service.create_inspection(ctx, body)
    row = await _row(ctx, inspection_id)
    pending = []
    if row.status == "requested":
        pending = await notify.requested(ctx, row)
    elif proposed:  # a visit that already took place notifies nobody (spec 7.2)
        pending = await notify.proposed(ctx, row, notify.PROPOSED)
    out = await service.get_inspection(ctx, inspection_id)
    await _commit(request, ctx, "inspection", pending)
    return out


@router.get("/inspections/{inspection_id}", response_model=InspectionOut)
async def get_inspection(inspection_id: UUID, ctx: Ctx = Depends(_view)) -> InspectionOut:
    return await service.get_inspection(ctx, inspection_id)


@router.get("/inspections/{inspection_id}/updates", response_model=Page[InspectionUpdateOut])
async def list_inspection_updates(
    inspection_id: UUID,
    cursor: str | None = None,
    limit: int = DEFAULT_LIMIT,
    ctx: Ctx = Depends(_view),
) -> Page[InspectionUpdateOut]:
    return await service.list_updates(ctx, inspection_id, cursor=cursor, limit=clamp_limit(limit))


@router.post("/inspections/{inspection_id}/schedule", response_model=InspectionOut)
async def schedule_inspection(
    inspection_id: UUID, body: ScheduleIn, request: Request, ctx: Ctx = Depends(_manage)
) -> InspectionOut:
    kind, proposed = await service.schedule(ctx, inspection_id, body)
    pending = []
    if proposed:
        type_ = notify.PROPOSED if kind == "scheduled" else notify.RESCHEDULED
        pending = await notify.proposed(ctx, await _row(ctx, inspection_id), type_)
    out = await service.get_inspection(ctx, inspection_id)
    await _commit(request, ctx, None, pending)
    return out


@router.post("/inspections/{inspection_id}/cancel", response_model=InspectionOut)
async def cancel_inspection(
    inspection_id: UUID, body: ReasonIn, request: Request, ctx: Ctx = Depends(_manage)
) -> InspectionOut:
    await service.cancel(ctx, inspection_id, body)
    pending = await notify.cancelled(ctx, await _row(ctx, inspection_id), declined=False)
    out = await service.get_inspection(ctx, inspection_id)
    await _commit(request, ctx, None, pending)
    return out


@router.post("/inspections/{inspection_id}/decline", response_model=InspectionOut)
async def decline_inspection(
    inspection_id: UUID, body: ReasonIn, request: Request, ctx: Ctx = Depends(_manage)
) -> InspectionOut:
    await service.decline(ctx, inspection_id, body)
    pending = await notify.cancelled(ctx, await _row(ctx, inspection_id), declined=True)
    out = await service.get_inspection(ctx, inspection_id)
    await _commit(request, ctx, None, pending)
    return out


@router.post("/inspections/{inspection_id}/missed", response_model=InspectionOut)
async def inspection_missed(
    inspection_id: UUID, body: ReasonIn, request: Request, ctx: Ctx = Depends(_manage)
) -> InspectionOut:
    await service.missed(ctx, inspection_id, body)
    pending = await notify.missed(ctx, await _row(ctx, inspection_id))
    out = await service.get_inspection(ctx, inspection_id)
    await _commit(request, ctx, None, pending)
    return out


@router.post(
    "/inspections/{inspection_id}/response",
    response_model=InspectionUpdateOut,
    status_code=201,
    dependencies=WRITE_LIMIT,
)
async def respond_to_inspection(
    inspection_id: UUID,
    body: ResponseIn,
    request: Request,
    ctx: Ctx = Depends(require("inspections.respond")),
) -> InspectionUpdateOut:
    await limits.check(request, "inspection-update", ctx.user_id)
    update_id = await service.respond(ctx, inspection_id, body)
    pending = await notify.reply(ctx, await _row(ctx, inspection_id))
    out = await service.update_out(ctx, inspection_id, update_id)
    await _commit(request, ctx, "inspection-update", pending)
    return out


@router.patch("/inspections/{inspection_id}", response_model=InspectionOut)
async def patch_inspection(
    inspection_id: UUID, body: InspectionPatchIn, request: Request, ctx: Ctx = Depends(_manage)
) -> InspectionOut:
    await service.patch(ctx, inspection_id, body)
    out = await service.get_inspection(ctx, inspection_id)
    await _commit(request, ctx, None)
    return out


def _files(request: Request) -> reports.Files | None:
    """Pending scan results are read again when the document store is configured."""
    if request.app.state.settings.documents_bucket:
        return request.app.state.documents, request.app.state.scanner
    return None


@router.get("/inspections/{inspection_id}/draft", response_model=DraftOut)
async def get_draft(inspection_id: UUID, request: Request, ctx: Ctx = Depends(_manage)) -> DraftOut:
    files = _files(request)
    out = await reports.get_draft(ctx, inspection_id, files)
    if files is not None:
        await ctx.db.commit()  # scan results read meanwhile
    return out


@router.put("/inspections/{inspection_id}/draft", response_model=DraftOut)
async def save_draft(
    inspection_id: UUID, body: DraftIn, request: Request, ctx: Ctx = Depends(_manage)
) -> DraftOut:
    out = await reports.save_draft(ctx, request, inspection_id, body)
    await _commit(request, ctx, None)
    return out


@router.post("/inspections/{inspection_id}/draft/start-from-previous", response_model=DraftOut)
async def start_from_previous(
    inspection_id: UUID,
    body: StartFromPreviousIn,
    request: Request,
    ctx: Ctx = Depends(_manage),
) -> DraftOut:
    out = await reports.start_from_previous(ctx, inspection_id, body)
    await _commit(request, ctx, None)
    return out


@router.post("/inspections/{inspection_id}/files/presign", response_model=EvidencePresignOut)
async def presign_inspection_file(
    inspection_id: UUID,
    body: EvidencePresignIn,
    request: Request,
    store: DocumentStore = Depends(get_documents),
    ctx: Ctx = Depends(_manage),
) -> EvidencePresignOut:
    return await reports.presign(ctx, request, store, inspection_id, body)


@router.post("/inspections/{inspection_id}/files", response_model=list[FileOut])
async def attach_inspection_files(
    inspection_id: UUID,
    body: InspectionFilesIn,
    request: Request,
    ctx: Ctx = Depends(_manage),
) -> list[FileOut]:
    out = await reports.attach(ctx, request, inspection_id, body.file_ids)
    await _commit(request, ctx, None)
    return out


@router.post("/inspections/{inspection_id}/reports", response_model=ReportOut, status_code=201)
async def publish_report(
    inspection_id: UUID, body: PublishIn, request: Request, ctx: Ctx = Depends(_manage)
) -> ReportOut:
    version, shared = await reports.publish(ctx, request, inspection_id, body)
    pending = await notify.published(ctx, await _row(ctx, inspection_id), shared=shared)
    out = await reports.get_report(ctx, inspection_id, version)
    await _commit(request, ctx, None, pending)
    return out


@router.get("/inspections/{inspection_id}/reports", response_model=list[ReportListItem])
async def list_reports(inspection_id: UUID, ctx: Ctx = Depends(_view)) -> list[ReportListItem]:
    return await reports.list_reports(ctx, inspection_id)


@router.get("/inspections/{inspection_id}/reports/{version}", response_model=ReportOut)
async def get_report(
    inspection_id: UUID, version: int, request: Request, ctx: Ctx = Depends(_view)
) -> ReportOut:
    files = _files(request)
    out = await reports.get_report(ctx, inspection_id, version, files)
    if files is not None:
        await ctx.db.commit()
    return out


@router.post("/inspections/{inspection_id}/reports/{version}/share", response_model=ReportOut)
async def share_report(
    inspection_id: UUID, version: int, request: Request, ctx: Ctx = Depends(_manage)
) -> ReportOut:
    await reports.share(ctx, inspection_id, version)
    pending = await notify.report_shared(ctx, await _row(ctx, inspection_id))
    out = await reports.get_report(ctx, inspection_id, version)
    await _commit(request, ctx, None, pending)
    return out


@router.post(
    "/inspections/{inspection_id}/reports/{version}/acknowledge",
    response_model=AcknowledgedOut,
    status_code=201,
)
async def acknowledge_report(
    inspection_id: UUID,
    version: int,
    request: Request,
    response: Response,
    ctx: Ctx = Depends(require("inspections.respond")),
) -> AcknowledgedOut:
    at, new = await reports.acknowledge(ctx, inspection_id, version)
    pending = []
    if new:
        pending = await notify.acknowledged(ctx, await _row(ctx, inspection_id), version)
    await _commit(request, ctx, None, pending)
    if not new:
        response.status_code = 200  # a repeat keeps the first time (spec 7.4)
    return AcknowledgedOut(acknowledged_at=at)


@router.post(
    "/inspections/{inspection_id}/comments",
    response_model=InspectionUpdateOut,
    status_code=201,
    dependencies=WRITE_LIMIT,
)
async def comment_on_inspection(
    inspection_id: UUID, body: CommentIn, request: Request, ctx: Ctx = Depends(_view)
) -> InspectionUpdateOut:
    await limits.check(request, "inspection-update", ctx.user_id)
    update_id, level, visibility = await reports.comment(ctx, inspection_id, body)
    pending = await notify.comment(ctx, await _row(ctx, inspection_id), level, visibility)
    out = await service.update_out(ctx, inspection_id, update_id)
    await _commit(request, ctx, "inspection-update", pending)
    return out


@router.get("/inspections/{inspection_id}/follow-ups", response_model=list[FollowUpOut])
async def inspection_follow_ups(
    inspection_id: UUID, ctx: Ctx = Depends(_view)
) -> list[FollowUpOut]:
    return await reports.inspection_follow_ups(ctx, inspection_id)


@router.get("/inspection-follow-ups", response_model=Page[FollowUpOut])
async def list_follow_ups(
    status: Literal["open", "done"] | None = None,
    property_id: UUID | None = None,
    limit: int = DEFAULT_LIMIT,
    cursor: str | None = None,
    ctx: Ctx = Depends(_view),
) -> Page[FollowUpOut]:
    return await reports.list_follow_ups(
        ctx, status=status, property_id=property_id, limit=clamp_limit(limit), cursor=cursor
    )


@router.post("/inspection-follow-ups/{follow_up_id}/done", response_model=FollowUpOut)
async def follow_up_done(
    follow_up_id: UUID, body: FollowUpDoneIn, request: Request, ctx: Ctx = Depends(_manage)
) -> FollowUpOut:
    await reports.mark_done(ctx, follow_up_id, body.note)
    out = await reports.follow_up_out(ctx, follow_up_id)
    await _commit(request, ctx, None)
    return out
