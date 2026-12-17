from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.auth.deps import Ctx, require
from app.cases import limits
from app.core.documents import DocumentStore, get_documents
from app.core.pagination import DEFAULT_LIMIT, Page, clamp_limit
from app.core.ratelimit import rate_limit
from app.evidence.schemas import EvidencePresignOut
from app.issues import notify, service
from app.issues.schemas import (
    IssueCategory,
    IssueFileIn,
    IssueIn,
    IssueListItem,
    IssueOut,
    IssuePatchIn,
    IssuePriority,
    IssueReopenIn,
    IssueStatus,
    IssueSummaryOut,
    IssueUpdateIn,
    IssueUpdateOut,
    NewIssueFileIn,
)
from app.notifications.service import PendingEmail, deliver

router = APIRouter(prefix="/api/v1", tags=["issues"])
# A tenant reports on their own tenancy; the managing side records anywhere (spec 6.2).
_report = require("issues.manage", "issues.report")
# Per-IP limit on top of the per-person hourly limits (spec D23).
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
    """Pending scan results are read again when the document store is configured."""
    if request.app.state.settings.documents_bucket:
        return request.app.state.documents, request.app.state.scanner
    return None


@router.get("/issues", response_model=Page[IssueListItem])
async def list_issues(
    status: IssueStatus | None = None,
    priority: IssuePriority | None = None,
    category: IssueCategory | None = None,
    property_id: UUID | None = None,
    tenancy_id: UUID | None = None,
    open: bool = False,
    handler: str | None = None,
    limit: int = DEFAULT_LIMIT,
    cursor: str | None = None,
    ctx: Ctx = Depends(require("issues.view")),
) -> Page[IssueListItem]:
    return await service.list_issues(
        ctx,
        status=status,
        priority=priority,
        category=category,
        property_id=property_id,
        tenancy_id=tenancy_id,
        open_only=open,
        mine=handler == "me",
        limit=clamp_limit(limit),
        cursor=cursor,
    )


@router.get("/issues/summary", response_model=IssueSummaryOut)
async def issue_summary(ctx: Ctx = Depends(require("issues.view"))) -> IssueSummaryOut:
    return await service.summary(ctx)


@router.post("/issues/files/presign", response_model=EvidencePresignOut)
async def presign_new_issue_file(
    body: NewIssueFileIn,
    request: Request,
    store: DocumentStore = Depends(get_documents),
    ctx: Ctx = Depends(_report),
) -> EvidencePresignOut:
    return await service.presign_new(ctx, request, store, body)


@router.post("/issues", response_model=IssueOut, status_code=201, dependencies=WRITE_LIMIT)
async def report_issue(body: IssueIn, request: Request, ctx: Ctx = Depends(_report)) -> IssueOut:
    await limits.check(request, "case", ctx.user_id)
    issue_id = await service.create_issue(ctx, body)
    pending = await notify.reported(ctx, await service.visible_row(ctx, issue_id))
    out = await service.get_issue(ctx, issue_id)
    await _commit_and_deliver(request, ctx, pending, "case")
    return out


@router.get("/issues/{issue_id}", response_model=IssueOut)
async def get_issue(
    issue_id: UUID, request: Request, ctx: Ctx = Depends(require("issues.view"))
) -> IssueOut:
    files = _files(request)
    out = await service.get_issue(ctx, issue_id, files)
    if files is not None:
        await ctx.db.commit()  # scan results read meanwhile
    return out


@router.get("/issues/{issue_id}/updates", response_model=Page[IssueUpdateOut])
async def list_issue_updates(
    issue_id: UUID,
    request: Request,
    cursor: str | None = None,
    limit: int = DEFAULT_LIMIT,
    ctx: Ctx = Depends(require("issues.view")),
) -> Page[IssueUpdateOut]:
    files = _files(request)
    out = await service.list_updates(
        ctx, issue_id, cursor=cursor, limit=clamp_limit(limit), files=files
    )
    if files is not None:
        await ctx.db.commit()
    return out


@router.post("/issues/{issue_id}/files/presign", response_model=EvidencePresignOut)
async def presign_issue_file(
    issue_id: UUID,
    body: IssueFileIn,
    request: Request,
    store: DocumentStore = Depends(get_documents),
    ctx: Ctx = Depends(require("issues.view")),
) -> EvidencePresignOut:
    return await service.presign_for(ctx, request, store, issue_id, body)


@router.post(
    "/issues/{issue_id}/updates",
    response_model=IssueUpdateOut,
    status_code=201,
    dependencies=WRITE_LIMIT,
)
async def add_issue_update(
    issue_id: UUID,
    body: IssueUpdateIn,
    request: Request,
    ctx: Ctx = Depends(require("issues.view")),
) -> IssueUpdateOut:
    await limits.check(request, "case-update", ctx.user_id)
    row, created = await service.add_update(ctx, issue_id, body)
    pending = await notify.updated(ctx, row, created)
    out = await service.update_out(ctx, row, created)
    await _commit_and_deliver(request, ctx, pending, "case-update")
    return out


@router.post(
    "/issues/{issue_id}/reopen",
    response_model=IssueUpdateOut,
    status_code=201,
    dependencies=WRITE_LIMIT,
)
async def reopen_issue(
    issue_id: UUID,
    body: IssueReopenIn,
    request: Request,
    ctx: Ctx = Depends(require("issues.view")),
) -> IssueUpdateOut:
    await limits.check(request, "case-update", ctx.user_id)
    row, created = await service.reopen(ctx, issue_id, body)
    pending = await notify.updated(ctx, row, created)
    out = await service.update_out(ctx, row, created)
    await _commit_and_deliver(request, ctx, pending, "case-update")
    return out


@router.patch("/issues/{issue_id}", response_model=IssueOut)
async def patch_issue(
    issue_id: UUID,
    body: IssuePatchIn,
    request: Request,
    ctx: Ctx = Depends(require("issues.update")),
) -> IssueOut:
    handler = await service.patch_issue(ctx, issue_id, body)
    pending = await notify.assigned(ctx, issue_id, handler) if handler else []
    out = await service.get_issue(ctx, issue_id)
    await _commit_and_deliver(request, ctx, pending, None)
    return out
