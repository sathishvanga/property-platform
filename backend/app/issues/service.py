"""Issue reporting (spec 8a, sections 6 and 7.1).

A tenant reports an issue on their own active tenancy; the managing side records one on any
property in the workspace, with or without a tenancy. Each issue has a per-workspace reference,
a timeline of updates and evidence files. The platform records the report, updates, status and
evidence only: it never arranges any repair. Access follows current relationships on every
request. Audit rows hold ids and codes only, never titles, descriptions, bodies, file names or
addresses.
"""

from uuid import UUID

from fastapi import Request
from sqlalchemy import func, or_, select

from app.access.resources import require_resource, visible_ids
from app.access.service import audit
from app.auth.deps import Ctx
from app.cases.counters import format_reference, next_reference
from app.cases.people import People, active_holders, is_active_holder, load_people
from app.cases.schemas import CasePersonOut
from app.core.documents import DocumentStore
from app.core.errors import Conflict, Forbidden, NotFound
from app.core.pagination import Page, decode_id_cursor, encode_cursor
from app.core.scanning import Scanner
from app.evidence import files as evidence
from app.evidence.files import Staging
from app.evidence.schemas import EvidencePresignIn, EvidencePresignOut
from app.issues import repository as repo
from app.issues.models import (
    ISSUE_CATEGORIES,
    MAX_TEXT,
    MAX_TITLE,
    OPEN_STATUSES,
    SETTABLE_STATUSES,
    Issue,
)
from app.issues.schemas import (
    IssueFileIn,
    IssueIn,
    IssueListItem,
    IssueOut,
    IssuePatchIn,
    IssueReopenIn,
    IssueSummaryOut,
    IssueUpdateIn,
    IssueUpdateOut,
    NewIssueFileIn,
)
from app.viewings.rules import invalid

KIND = "issue"
Files = tuple[DocumentStore, Scanner]
CANNOT_REPORT = "You cannot report an issue here"
NOT_ACTIVE = "This tenancy is not active, so you cannot add to it"
ARCHIVED = "This property is archived"
CHOOSE_CATEGORY = "Choose a category"
TITLE_MESSAGE = "Enter a short summary of up to 120 characters"
DESCRIPTION_MESSAGE = "Describe the problem in up to 5,000 characters"
NOTE_REQUIRED = "Add a note to explain this change"
BODY_TOO_LONG = "Enter up to 5,000 characters"
CANNOT_UPDATE = "You cannot update this issue"
CANNOT_ASSIGN = "You cannot assign handlers here"
GONE = "This issue is no longer available"
ONLY_RESOLVED = "Only a resolved issue can be reopened"
NOT_TEAM = "Choose someone from your team"
STATUS_LABELS = {
    "submitted": "submitted",
    "under_review": "under review",
    "action_being_arranged": "action being arranged",
    "in_progress": "in progress",
    "awaiting_completion": "awaiting completion",
    "resolved": "resolved",
    "reopened": "reopened",
}


async def _audit(ctx: Ctx, action: str, issue_id: UUID, **metadata: object) -> None:
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action=action,
        outcome="allowed",
        target_type=KIND,
        target_id=str(issue_id),
        metadata=dict(metadata) or None,
    )


async def refuse(
    ctx: Ctx, action: str, target_type: str, target_id: UUID | None, message: str
) -> None:
    """Audit a refused action (outcome=denied), commit it and raise the 403."""
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action=action,
        outcome="denied",
        target_type=target_type,
        target_id=str(target_id) if target_id is not None else None,
    )
    await ctx.db.commit()
    raise Forbidden(message)


def check_category(category: str) -> str:
    if category not in ISSUE_CATEGORIES:
        raise invalid("category", CHOOSE_CATEGORY, category)
    return category


def check_text(title: str, description: str) -> tuple[str, str]:
    clean_title, clean_description = title.strip(), description.strip()
    if not 1 <= len(clean_title) <= MAX_TITLE:
        raise invalid("title", TITLE_MESSAGE, None)
    if not 1 <= len(clean_description) <= MAX_TEXT:
        raise invalid("description", DESCRIPTION_MESSAGE, None)
    return clean_title, clean_description


async def _report_target(
    ctx: Ctx, tenancy_id: UUID | None, property_id: UUID | None
) -> tuple[UUID, UUID | None]:
    """(property id, tenancy id) for a new issue, after spec 6.2: 404 for a record the caller
    cannot see, 403 when they may not report there, 409 when the tenancy is not active or the
    property is archived. Locks the property, then the tenancy, for share."""
    manage = ctx.has("issues.manage")
    if tenancy_id is not None:
        await require_resource(ctx, "tenancy", tenancy_id)
        tenancy_property = await repo.tenancy_property(ctx.db, tenancy_id)
        if tenancy_property is None or (
            property_id is not None and property_id != tenancy_property
        ):
            raise NotFound("tenancy not found")
        if not manage and not await repo.is_tenant_of(ctx.db, tenancy_id, ctx.user_id):
            await refuse(ctx, "issue.report", "tenancy", tenancy_id, CANNOT_REPORT)
        archived = await repo.lock_property(ctx.db, tenancy_property)
        if await repo.lock_tenancy(ctx.db, tenancy_id) != "active":
            raise Conflict(NOT_ACTIVE)
        if archived:
            raise Conflict(ARCHIVED)
        return tenancy_property, tenancy_id
    if property_id is None:
        field = "property_id" if manage else "tenancy_id"
        raise invalid(field, "Choose a property" if manage else "Choose a tenancy", None)
    await require_resource(ctx, "property", property_id)
    if not manage:
        await refuse(ctx, "issue.report", "property", property_id, CANNOT_REPORT)
    if await repo.lock_property(ctx.db, property_id):
        raise Conflict(ARCHIVED)
    return property_id, None


async def presign_new(
    ctx: Ctx, request: Request, store: DocumentStore, body: NewIssueFileIn
) -> EvidencePresignOut:
    """A file for an issue that is about to be reported here (spec 7.1)."""
    property_id, tenancy_id = await _report_target(ctx, body.tenancy_id, body.property_id)
    staging = Staging(subject_type=KIND, property_id=property_id, tenancy_id=tenancy_id)
    return await evidence.presign(
        ctx,
        request,
        store,
        staging,
        EvidencePresignIn(filename=body.filename, size_bytes=body.size_bytes),
    )


async def create_issue(ctx: Ctx, body: IssueIn) -> UUID:
    """One transaction: the reference number, the issue, its `reported` update, the linked
    files and the audit row. The caller notifies, commits and counts the rate limit."""
    category = check_category(body.category)
    title, description = check_text(body.title, body.description)
    property_id, tenancy_id = await _report_target(ctx, body.tenancy_id, body.property_id)
    number = await next_reference(ctx.db, ctx.agency_id, KIND)
    issue_id = await repo.insert_issue(
        ctx.db,
        {
            "agency_id": ctx.agency_id,
            "reference_no": number,
            "property_id": property_id,
            "tenancy_id": tenancy_id,
            "category": category,
            "title": title,
            "description": description,
            "reported_by": ctx.user_id,
        },
    )
    update_id = await repo.insert_update(
        ctx.db,
        {
            "agency_id": ctx.agency_id,
            "issue_id": issue_id,
            "author_user_id": ctx.user_id,
            "kind": "reported",
            "to_status": "submitted",
        },
    )
    await evidence.link(
        ctx,
        body.file_ids,
        subject_type=KIND,
        property_id=property_id,
        record_id=issue_id,
        update_id=update_id,
    )
    await _audit(
        ctx,
        "issue.report",
        issue_id,
        property_id=str(property_id),
        tenancy_id=str(tenancy_id) if tenancy_id else None,
        category=category,
        on_behalf=ctx.has("issues.manage"),
    )
    return issue_id


async def visible_row(ctx: Ctx, issue_id: UUID) -> repo.IssueRow:
    await require_resource(ctx, KIND, issue_id)
    row = await repo.get_issue(ctx.db, issue_id)
    if row is None:  # pragma: no cover - just checked by the resolver
        raise NotFound("issue not found")
    return row


async def handler_name(ctx: Ctx, row: repo.IssueRow, people: People) -> str | None:
    """The handler's name for the managing side; a handler who is no longer a managing-side
    member shows as unassigned (spec 10.2). Never shown to tenants or landlords."""
    if not ctx.has("issues.manage") or row.handler_user_id is None:
        return None
    if not await is_active_holder(ctx.db, ctx.agency_id, row.handler_user_id, "issues.manage"):
        return None
    return people.name(row.handler_user_id)


def _item(row: repo.IssueRow, handler: str | None, file_count: int) -> dict[str, object]:
    return {
        "id": row.id,
        "reference": format_reference(KIND, row.reference_no),
        "title": row.title,
        "category": row.category,
        "status": row.status,
        "priority": row.priority,
        "property_id": row.property_id,
        "address": row.address,
        "tenancy_id": row.tenancy_id,
        "reported_at": row.created_at,
        "last_activity_at": row.last_activity_at,
        "handler_name": handler,
        "file_count": file_count,
    }


async def list_issues(
    ctx: Ctx,
    *,
    status: str | None,
    priority: str | None,
    category: str | None,
    property_id: UUID | None,
    tenancy_id: UUID | None,
    open_only: bool,
    mine: bool,
    limit: int,
    cursor: str | None,
) -> Page[IssueListItem]:
    """Most recent activity first (spec 7.1)."""
    stmt = repo.issue_query()
    ids = visible_ids(ctx, KIND)
    if ids is not None:
        stmt = stmt.where(Issue.id.in_(ids))
    if status is not None:
        stmt = stmt.where(Issue.status == status)
    if priority is not None:
        stmt = stmt.where(Issue.priority == priority)
    if category is not None:
        stmt = stmt.where(Issue.category == category)
    if property_id is not None:
        stmt = stmt.where(Issue.property_id == property_id)
    if tenancy_id is not None:
        stmt = stmt.where(Issue.tenancy_id == tenancy_id)
    if open_only:
        stmt = stmt.where(Issue.status.in_(OPEN_STATUSES), Issue.purged_at.is_(None))
    if mine and ctx.has("issues.manage"):
        stmt = stmt.where(Issue.handler_user_id == ctx.user_id, Issue.purged_at.is_(None))
    if cursor:
        at, last_id = decode_id_cursor(cursor)
        stmt = stmt.where(
            (Issue.last_activity_at < at) | ((Issue.last_activity_at == at) & (Issue.id < last_id))
        )
    stmt = stmt.order_by(Issue.last_activity_at.desc(), Issue.id.desc()).limit(limit + 1)
    rows = await repo.list_issues(ctx.db, stmt)
    more = len(rows) > limit
    rows = rows[:limit]
    counts = await evidence.counts_of(ctx.db, KIND, [r.id for r in rows])
    items = []
    for r in rows:
        people = await load_people(ctx, r.property_id, {r.handler_user_id})
        items.append(
            IssueListItem(**_item(r, await handler_name(ctx, r, people), counts.get(r.id, 0)))
        )
    next_cursor = encode_cursor(rows[-1].last_activity_at, str(rows[-1].id)) if more else None
    return Page[IssueListItem](items=items, next_cursor=next_cursor)


async def permissions_on(ctx: Ctx, row: repo.IssueRow) -> tuple[bool, bool, bool]:
    """(is an updater, is a tenant of the issue's tenancy, the tenancy is active)."""
    updater = ctx.has("issues.update")
    tenant = row.tenancy_id is not None and await repo.is_tenant_of(
        ctx.db, row.tenancy_id, ctx.user_id
    )
    return updater, tenant, row.tenancy_status == "active"


async def _files_by_update(
    ctx: Ctx, issue_id: UUID, files: Files | None
) -> dict[UUID | None, list[evidence.FileRow]]:
    rows = await evidence.files_of(ctx.db, KIND, issue_id)
    if files is not None:
        rows = await evidence.refresh(ctx.db, files[0], files[1], rows)
    grouped: dict[UUID | None, list[evidence.FileRow]] = {}
    for f in rows:
        grouped.setdefault(f.update_id, []).append(f)
    return grouped


async def build_out(ctx: Ctx, row: repo.IssueRow, files: Files | None = None) -> IssueOut:
    people = await load_people(ctx, row.property_id, {row.reported_by, row.handler_user_id})
    handler = await handler_name(ctx, row, people)
    grouped = await _files_by_update(ctx, row.id, files)
    reported = await repo.reported_update_id(ctx.db, row.id)
    updater, tenant, active = await permissions_on(ctx, row)
    live = row.purged_at is None  # a purged issue is read-only
    return IssueOut(
        **_item(row, handler, sum(len(v) for v in grouped.values())),
        description=row.description,
        reported_by=CasePersonOut(
            name=people.name(row.reported_by),
            role_label=people.label(row.reported_by),
            is_me=row.reported_by == ctx.user_id,
        ),
        files=[evidence.to_out(f) for f in grouped.get(reported, [])],
        resolved_at=row.resolved_at,
        handler_user_id=row.handler_user_id if handler is not None else None,
        tenancy_status=row.tenancy_status,
        can_comment=live and (updater or (tenant and active)),
        can_update=live and updater,
        can_reopen=live and row.status == "resolved" and (updater or (tenant and active)),
        allowed_statuses=(
            [s for s in SETTABLE_STATUSES if s != row.status] if live and updater else []
        ),
    )


async def get_issue(ctx: Ctx, issue_id: UUID, files: Files | None = None) -> IssueOut:
    return await build_out(ctx, await visible_row(ctx, issue_id), files)


async def update_outs(
    ctx: Ctx, row: repo.IssueRow, updates: list[repo.UpdateRow], files: Files | None = None
) -> list[IssueUpdateOut]:
    involved: set[UUID | None] = {u.author_user_id for u in updates}
    involved |= {u.handler_user_id for u in updates}
    people = await load_people(ctx, row.property_id, involved)
    grouped = await _files_by_update(ctx, row.id, files)
    return [
        IssueUpdateOut(
            id=u.id,
            kind=u.kind,
            author=CasePersonOut(
                name=people.name(u.author_user_id),
                role_label=people.label(u.author_user_id),
                is_me=u.author_user_id == ctx.user_id,
            ),
            from_status=u.from_status,
            to_status=u.to_status,
            priority=u.priority,
            handler_name=people.name(u.handler_user_id) if u.handler_user_id else None,
            body="" if u.blanked_at else u.body,
            blanked=u.blanked_at is not None,
            files=[evidence.to_out(f) for f in grouped.get(u.id, [])],
            created_at=u.created_at,
        )
        for u in updates
    ]


async def list_updates(
    ctx: Ctx, issue_id: UUID, *, cursor: str | None, limit: int, files: Files | None = None
) -> Page[IssueUpdateOut]:
    """The timeline, oldest first (spec 7.1)."""
    row = await visible_row(ctx, issue_id)
    after = decode_id_cursor(cursor) if cursor else None
    updates = await repo.list_updates(ctx.db, issue_id, after=after, limit=limit)
    more = len(updates) > limit
    updates = updates[:limit]
    items = await update_outs(ctx, row, updates, files)
    next_cursor = encode_cursor(updates[-1].created_at, str(updates[-1].id)) if more else None
    return Page[IssueUpdateOut](items=items, next_cursor=next_cursor)


def _status_label(status: str) -> str:
    return STATUS_LABELS[status]


def _check_body(body: str, *, required: bool, field: str = "body") -> str:
    clean = body.strip()
    if len(clean) > MAX_TEXT:
        raise invalid(field, BODY_TOO_LONG, None)
    if required and not clean:
        raise invalid(field, NOTE_REQUIRED, None)
    return clean


async def _lock(ctx: Ctx, row: repo.IssueRow) -> tuple[str, str | None]:
    """Lock in the order property, tenancy, issue (sub-project 2) and return the issue's
    current status and its tenancy's status, read inside the transaction. Refuses a purged
    issue."""
    await repo.lock_property(ctx.db, row.property_id)
    tenancy_status = (
        await repo.lock_tenancy(ctx.db, row.tenancy_id) if row.tenancy_id is not None else None
    )
    status, purged = await repo.lock_issue(ctx.db, row.id)
    if purged:  # a purged issue is a frozen record (spec 10.3)
        raise Conflict(GONE)
    return status, tenancy_status


async def _may_add(ctx: Ctx, row: repo.IssueRow, action: str) -> bool:
    """Whether the caller may add to the issue (spec 6.2): updaters at any time, a tenant of
    the issue's tenancy while it is active. Returns True for an updater. Refuses others with a
    403 (audited) and a tenant of an ended tenancy with a 409."""
    if ctx.has("issues.update"):
        return True
    if row.tenancy_id is None or not await repo.is_tenant_of(ctx.db, row.tenancy_id, ctx.user_id):
        await refuse(ctx, action, KIND, row.id, CANNOT_UPDATE)
    if row.tenancy_status != "active":
        raise Conflict(NOT_ACTIVE)
    return False


async def presign_for(
    ctx: Ctx, request: Request, store: DocumentStore, issue_id: UUID, body: IssueFileIn
) -> EvidencePresignOut:
    """A file for a later update on this issue (spec 7.1): whoever may comment on it."""
    row = await visible_row(ctx, issue_id)
    if row.purged_at is not None:
        raise Conflict(GONE)
    await _may_add(ctx, row, "issue.update")
    staging = Staging(
        subject_type=KIND, property_id=row.property_id, tenancy_id=row.tenancy_id, record_id=row.id
    )
    return await evidence.presign(
        ctx,
        request,
        store,
        staging,
        EvidencePresignIn(filename=body.filename, size_bytes=body.size_bytes),
    )


async def _write(
    ctx: Ctx,
    row: repo.IssueRow,
    *,
    kind: str,
    updater: bool,
    issue_values: dict[str, object],
    file_ids: list[UUID] | None = None,
    **update_values: object,
) -> repo.UpdateRow:
    """Insert one update, link its files, and move the issue's activity time (and its first
    response time on an updater's first update)."""
    update_id = await repo.insert_update(
        ctx.db,
        {
            "agency_id": ctx.agency_id,
            "issue_id": row.id,
            "author_user_id": ctx.user_id,
            "kind": kind,
            **update_values,
        },
    )
    if file_ids:
        await evidence.link(
            ctx,
            file_ids,
            subject_type=KIND,
            property_id=row.property_id,
            record_id=row.id,
            update_id=update_id,
        )
    values = dict(issue_values)
    if updater and row.reported_by != ctx.user_id:
        # coalesce, so a concurrent first response keeps the earlier time (decided in the database)
        values["first_response_at"] = func.coalesce(Issue.first_response_at, func.now())
    await repo.set_issue(ctx.db, row.id, values)
    created = await repo.get_update(ctx.db, row.id, update_id)
    if created is None:  # pragma: no cover - inserted above in this transaction
        raise NotFound("issue not found")
    return created


async def add_update(
    ctx: Ctx, issue_id: UUID, body: IssueUpdateIn
) -> tuple[repo.IssueRow, repo.UpdateRow]:
    """A comment, or a status change with an optional note (required for `resolved`), as one
    update. The caller notifies, commits and counts the rate limit."""
    row = await visible_row(ctx, issue_id)
    updater = await _may_add(ctx, row, "issue.update")
    if body.status is not None and not updater:
        await refuse(ctx, "issue.update", KIND, row.id, CANNOT_UPDATE)
    status, tenancy_status = await _lock(ctx, row)
    if not updater and tenancy_status != "active":
        raise Conflict(NOT_ACTIVE)
    if body.status is None:
        note = _check_body(body.body, required=True)
        created = await _write(
            ctx,
            row,
            kind="comment",
            updater=updater,
            issue_values={},
            file_ids=body.file_ids,
            body=note,
        )
        await _audit(
            ctx,
            "issue.update",
            row.id,
            update_id=str(created.id),
            kind="comment",
            from_status=None,
            to_status=None,
            file_count=len(body.file_ids),
        )
        return row, created
    if body.status == status:
        raise Conflict(f"This issue is already {_status_label(status)}")
    if body.status not in SETTABLE_STATUSES:
        raise Conflict(f"You cannot move this issue to {_status_label(body.status)}")
    note = _check_body(body.body, required=body.status == "resolved")
    created = await _write(
        ctx,
        row,
        kind="status_change",
        updater=updater,
        issue_values={
            "status": body.status,
            "resolved_at": func.now() if body.status == "resolved" else None,
        },
        file_ids=body.file_ids,
        from_status=status,
        to_status=body.status,
        body=note,
    )
    await _audit(
        ctx,
        "issue.update",
        row.id,
        update_id=str(created.id),
        kind="status_change",
        from_status=status,
        to_status=body.status,
        file_count=len(body.file_ids),
    )
    return row, created


async def reopen(
    ctx: Ctx, issue_id: UUID, body: IssueReopenIn
) -> tuple[repo.IssueRow, repo.UpdateRow]:
    """A tenant of the active tenancy or an updater says a resolved issue is not fixed."""
    row = await visible_row(ctx, issue_id)
    updater = await _may_add(ctx, row, "issue.reopen")
    status, tenancy_status = await _lock(ctx, row)
    if not updater and tenancy_status != "active":
        raise Conflict(NOT_ACTIVE)
    if status != "resolved":
        raise Conflict(ONLY_RESOLVED)
    reason = _check_body(body.reason, required=True, field="reason")
    created = await _write(
        ctx,
        row,
        kind="status_change",
        updater=updater,
        issue_values={"status": "reopened", "resolved_at": None},
        file_ids=body.file_ids,
        from_status="resolved",
        to_status="reopened",
        body=reason,
    )
    await _audit(ctx, "issue.reopen", row.id, update_id=str(created.id))
    return row, created


async def patch_issue(ctx: Ctx, issue_id: UUID, body: IssuePatchIn) -> UUID | None:
    """Priority (updaters) and handler (the managing side); each change writes its own update
    row. An unchanged value writes nothing. Returns the newly assigned handler, if any."""
    row = await visible_row(ctx, issue_id)
    fields = body.model_fields_set
    if "handler_user_id" in fields and not ctx.has("issues.manage"):
        await refuse(ctx, "issue.assign", KIND, row.id, CANNOT_ASSIGN)
    if "priority" in fields and body.priority is None:
        raise invalid("priority", "Choose a priority", None)
    await _lock(ctx, row)
    current = await repo.get_issue(ctx.db, row.id)  # read again under the lock
    if current is None:  # pragma: no cover - checked by the resolver above
        raise NotFound("issue not found")
    assigned: UUID | None = None
    if "priority" in fields and body.priority != current.priority:
        await _write(
            ctx,
            current,
            kind="priority_change",
            updater=True,
            issue_values={"priority": body.priority},
            priority=body.priority,
        )
        await _audit(ctx, "issue.priority", row.id, priority=body.priority)
    if "handler_user_id" in fields and body.handler_user_id != current.handler_user_id:
        handler = body.handler_user_id
        if handler is not None and not await is_active_holder(
            ctx.db, ctx.agency_id, handler, "issues.manage"
        ):
            raise invalid("handler_user_id", NOT_TEAM, str(handler))
        await _write(
            ctx,
            current,
            kind="handler_change",
            updater=True,
            issue_values={"handler_user_id": handler},
            handler_user_id=handler,
        )
        await _audit(ctx, "issue.assign", row.id, handler_user_id=str(handler) if handler else None)
        assigned = handler
    return assigned


async def update_out(ctx: Ctx, row: repo.IssueRow, update_row: repo.UpdateRow) -> IssueUpdateOut:
    return (await update_outs(ctx, row, [update_row]))[0]


async def summary(ctx: Ctx) -> IssueSummaryOut:
    """Counts of open issues by status and priority over what the caller can see; for the
    managing side also how many have no handler (or one who has left the team)."""
    base = select(Issue.status, Issue.priority, Issue.handler_user_id).where(
        Issue.status.in_(OPEN_STATUSES), Issue.purged_at.is_(None)
    )
    ids = visible_ids(ctx, KIND)
    if ids is not None:
        base = base.where(Issue.id.in_(ids))
    sub = base.subquery()
    by_status = dict.fromkeys(OPEN_STATUSES, 0)
    for status, count in await ctx.db.execute(
        select(sub.c.status, func.count()).group_by(sub.c.status)
    ):
        by_status[status] = count
    by_priority = {"low": 0, "normal": 0, "high": 0, "urgent": 0}
    for priority, count in await ctx.db.execute(
        select(sub.c.priority, func.count()).group_by(sub.c.priority)
    ):
        by_priority[priority] = count
    unassigned = None
    if ctx.has("issues.manage"):
        team = active_holders("issues.manage", ctx.agency_id)
        unassigned = (
            await ctx.db.execute(
                select(func.count()).where(
                    or_(sub.c.handler_user_id.is_(None), sub.c.handler_user_id.not_in(team))
                )
            )
        ).scalar_one()
    return IssueSummaryOut(
        open_by_status=by_status,
        open_by_priority=by_priority,
        unassigned=unassigned,
    )
