"""Complaints (spec 8a, sections 6 and 7.2).

A formal complaint is its own record type (D10). A tenant raises one on their own active
tenancy; the managing side records one on a tenant's behalf on an active or ended tenancy,
with the date it was received. The complainant and the managing side see it in full; landlords
of the property see a summary only (D14); co-tenants see nothing (D13). Internal notes and
handler changes never reach the complainant: the server filters them out before pagination.
Audit rows hold ids and codes only.
"""

from datetime import date
from uuid import UUID

from fastapi import Request
from sqlalchemy import select

from app.access.resources import require_resource
from app.access.service import audit
from app.auth.deps import Ctx
from app.cases.counters import format_reference, next_reference
from app.cases.people import is_active_holder, load_people, managing_label
from app.cases.schemas import PersonOut
from app.complaints import repository as repo
from app.complaints.models import COMPLAINT_CATEGORIES, OPEN_STATUSES, Complaint
from app.complaints.resolver import ComplaintResolver, Visibility
from app.complaints.schemas import (
    ComplainantOut,
    ComplaintIn,
    ComplaintListItem,
    ComplaintOut,
    ComplaintSummaryOut,
    ComplaintUpdateOut,
    NewComplaintFileIn,
)
from app.core.documents import DocumentStore
from app.core.errors import Conflict, NotFound
from app.core.pagination import Page, decode_id_cursor, encode_cursor
from app.core.scanning import Scanner
from app.evidence import files as evidence
from app.evidence.files import Staging
from app.evidence.schemas import EvidencePresignIn, EvidencePresignOut
from app.issues import repository as issues_repo
from app.issues.service import check_text, refuse
from app.tenancies.models import TenancyTenant
from app.viewings.rules import invalid, london_today

KIND = "complaint"
Files = tuple[DocumentStore, Scanner]
CANNOT_RAISE = "You cannot raise a complaint here"
SUMMARY_ONLY = "You can see a summary of this complaint only"
NOT_ACTIVE = "This tenancy is not active, so you cannot add to it"
CHOOSE_CATEGORY = "Choose a category"
CHOOSE_TENANT = "Choose a tenant of this tenancy"
FUTURE_RECEIVED = "The date received cannot be in the future"
RESOLVER = ComplaintResolver()


async def _audit(ctx: Ctx, action: str, complaint_id: UUID, **metadata: object) -> None:
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action=action,
        outcome="allowed",
        target_type=KIND,
        target_id=str(complaint_id),
        metadata=dict(metadata) or None,
    )


def is_overdue(row: repo.ComplaintRow, today: date | None = None) -> bool:
    """Past its response deadline and not closed (spec D16), on the UK calendar."""
    return (
        row.status != "closed"
        and row.response_due_on is not None
        and row.response_due_on < (today or london_today())
    )


async def _raise_target(ctx: Ctx, tenancy_id: UUID) -> tuple[UUID, str]:
    """(property id, tenancy status) after spec 6.2, with the property then the tenancy locked
    for share. 404 for a tenancy the caller cannot see; 403 for a tenant not on it; 409 when a
    tenant's tenancy is not active, or a recorded complaint's tenancy is still a draft."""
    await require_resource(ctx, "tenancy", tenancy_id)
    property_id = await issues_repo.tenancy_property(ctx.db, tenancy_id)
    if property_id is None:  # pragma: no cover - just checked by the resolver
        raise NotFound("tenancy not found")
    manage = ctx.has("complaints.manage")
    if not manage and not await issues_repo.is_tenant_of(ctx.db, tenancy_id, ctx.user_id):
        await refuse(ctx, "complaint.raise", "tenancy", tenancy_id, CANNOT_RAISE)
    await issues_repo.lock_property(ctx.db, property_id)
    status = await issues_repo.lock_tenancy(ctx.db, tenancy_id)
    allowed = ("active", "ended") if manage else ("active",)
    if status not in allowed:
        raise Conflict(NOT_ACTIVE)
    return property_id, status


async def presign_new(
    ctx: Ctx, request: Request, store: DocumentStore, body: NewComplaintFileIn
) -> EvidencePresignOut:
    """A file for a complaint about to be raised or recorded on this tenancy (spec 7.2)."""
    property_id, _ = await _raise_target(ctx, body.tenancy_id)
    staging = Staging(subject_type=KIND, property_id=property_id, tenancy_id=body.tenancy_id)
    return await evidence.presign(
        ctx,
        request,
        store,
        staging,
        EvidencePresignIn(filename=body.filename, size_bytes=body.size_bytes),
    )


async def create_complaint(ctx: Ctx, body: ComplaintIn) -> UUID:
    """One transaction: the reference number, the complaint, its `submitted` update, the linked
    files and the audit row. The caller notifies, commits and counts the rate limit."""
    if body.category not in COMPLAINT_CATEGORIES:
        raise invalid("category", CHOOSE_CATEGORY, body.category)
    title, description = check_text(body.title, body.description)
    manage = ctx.has("complaints.manage")
    today = london_today()
    if manage:
        complainant = body.complainant_user_id
        received_on = body.received_on or today
        if received_on > today:
            raise invalid("received_on", FUTURE_RECEIVED, str(received_on))
    else:
        complainant, received_on = ctx.user_id, today
    property_id, _ = await _raise_target(ctx, body.tenancy_id)
    if complainant is None or not await issues_repo.is_tenant_of(
        ctx.db, body.tenancy_id, complainant
    ):
        raise invalid("complainant_user_id", CHOOSE_TENANT, None)
    number = await next_reference(ctx.db, ctx.agency_id, KIND)
    complaint_id = await repo.insert_complaint(
        ctx.db,
        {
            "agency_id": ctx.agency_id,
            "reference_no": number,
            "property_id": property_id,
            "tenancy_id": body.tenancy_id,
            "complainant_user_id": complainant,
            "recorded_by": ctx.user_id,
            "received_on": received_on,
            "category": body.category,
            "title": title,
            "description": description,
        },
    )
    update_id = await repo.insert_update(
        ctx.db,
        {
            "agency_id": ctx.agency_id,
            "complaint_id": complaint_id,
            "author_user_id": ctx.user_id,
            "kind": "submitted",
            "visibility": "shared",
            "to_status": "submitted",
        },
    )
    await evidence.link(
        ctx,
        body.file_ids,
        subject_type=KIND,
        property_id=property_id,
        record_id=complaint_id,
        update_id=update_id,
    )
    await _audit(
        ctx,
        "complaint.raise",
        complaint_id,
        property_id=str(property_id),
        tenancy_id=str(body.tenancy_id),
        category=body.category,
        on_behalf=manage,
    )
    return complaint_id


async def visible(ctx: Ctx, complaint_id: UUID) -> tuple[repo.ComplaintRow, Visibility]:
    level = await RESOLVER.level(ctx, complaint_id)
    row = await repo.get_complaint(ctx.db, complaint_id) if level else None
    if level is None or row is None:
        raise NotFound("complaint not found")
    return row, level


async def full_row(ctx: Ctx, complaint_id: UUID, action: str) -> repo.ComplaintRow:
    """The complaint for an action that needs the full record; landlords get the 403 of spec
    7.4 (audited)."""
    row, level = await visible(ctx, complaint_id)
    if level != "full":
        await refuse(ctx, action, KIND, complaint_id, SUMMARY_ONLY)
    return row


def summary_out(row: repo.ComplaintRow) -> ComplaintSummaryOut:
    return ComplaintSummaryOut(
        id=row.id,
        reference=format_reference(KIND, row.reference_no),
        category=row.category,
        status=row.status,
        property_id=row.property_id,
        address=row.address,
        received_on=row.received_on,
        response_due_on=row.response_due_on,
        overdue=is_overdue(row),
        outcome=row.outcome,
        closed_at=row.closed_at,
    )


async def _handler_name(ctx: Ctx, row: repo.ComplaintRow, name: str) -> str | None:
    if not ctx.has("complaints.manage") or row.handler_user_id is None:
        return None
    if not await is_active_holder(ctx.db, ctx.agency_id, row.handler_user_id, "complaints.manage"):
        return None
    return name


def _row_level(ctx: Ctx, row: repo.ComplaintRow, on_tenancy: set[UUID]) -> Visibility:
    if ctx.has("complaints.manage"):
        return "full"
    if row.complainant_user_id == ctx.user_id and row.tenancy_id in on_tenancy:
        return "full"
    return "summary"


async def list_complaints(
    ctx: Ctx,
    *,
    status: str | None,
    category: str | None,
    property_id: UUID | None,
    overdue: bool,
    mine: bool,
    open_only: bool,
    limit: int,
    cursor: str | None,
) -> Page[ComplaintListItem]:
    """Most recent activity first, each row at the caller's level (spec 7.2)."""
    stmt = repo.complaint_query()
    ids = RESOLVER.visible_ids(ctx)
    if ids is not None:
        stmt = stmt.where(Complaint.id.in_(ids))
    if status is not None:
        stmt = stmt.where(Complaint.status == status)
    if category is not None:
        stmt = stmt.where(Complaint.category == category)
    if property_id is not None:
        stmt = stmt.where(Complaint.property_id == property_id)
    if open_only:
        stmt = stmt.where(Complaint.status.in_(OPEN_STATUSES))
    if overdue:
        stmt = stmt.where(Complaint.status != "closed", Complaint.response_due_on < london_today())
    if mine and ctx.has("complaints.manage"):
        stmt = stmt.where(Complaint.handler_user_id == ctx.user_id)
    if cursor:
        at, last_id = decode_id_cursor(cursor)
        stmt = stmt.where(
            (Complaint.last_activity_at < at)
            | ((Complaint.last_activity_at == at) & (Complaint.id < last_id))
        )
    stmt = stmt.order_by(Complaint.last_activity_at.desc(), Complaint.id.desc()).limit(limit + 1)
    rows = await repo.list_complaints(ctx.db, stmt)
    more = len(rows) > limit
    rows = rows[:limit]
    on_tenancy = set(
        (
            await ctx.db.execute(
                select(TenancyTenant.tenancy_id).where(TenancyTenant.user_id == ctx.user_id)
            )
        ).scalars()
    )
    items = []
    for r in rows:
        level = _row_level(ctx, r, on_tenancy)
        people = await load_people(ctx, r.property_id, {r.handler_user_id})
        items.append(
            ComplaintListItem(
                **summary_out(r).model_dump(exclude={"level"}),
                level=level,
                last_activity_at=r.last_activity_at if level == "full" else None,
                title=r.title if level == "full" else None,
                handler_name=await _handler_name(ctx, r, people.name(r.handler_user_id)),
            )
        )
    next_cursor = encode_cursor(rows[-1].last_activity_at, str(rows[-1].id)) if more else None
    return Page[ComplaintListItem](items=items, next_cursor=next_cursor)


async def _files_by_update(
    ctx: Ctx, row: repo.ComplaintRow, files: Files | None
) -> dict[UUID | None, list[evidence.FileRow]]:
    found = await evidence.files_of(ctx.db, KIND, row.id)
    if files is not None:
        found = await evidence.refresh(ctx.db, files[0], files[1], found)
    grouped: dict[UUID | None, list[evidence.FileRow]] = {}
    for f in found:
        grouped.setdefault(f.update_id, []).append(f)
    return grouped


def can_comment(ctx: Ctx, row: repo.ComplaintRow) -> bool:
    return (
        row.complainant_user_id == ctx.user_id
        and row.status != "closed"
        and row.tenancy_status in ("active", "ended")
    )


async def build_out(ctx: Ctx, row: repo.ComplaintRow, files: Files | None = None) -> ComplaintOut:
    people = await load_people(
        ctx, row.property_id, {row.complainant_user_id, row.recorded_by, row.handler_user_id}
    )
    grouped = await _files_by_update(ctx, row, files)
    submitted = await repo.submitted_update_id(ctx.db, row.id)
    manage = ctx.has("complaints.manage")
    handler = await _handler_name(ctx, row, people.name(row.handler_user_id))
    recorded_by_role = (
        managing_label(ctx)
        if row.recorded_by != row.complainant_user_id
        else people.label(row.recorded_by)
    )
    return ComplaintOut(
        **summary_out(row).model_dump(exclude={"level"}),
        tenancy_id=row.tenancy_id,
        last_activity_at=row.last_activity_at,
        title=row.title,
        description=row.description,
        complainant=ComplainantOut(
            name=people.name(row.complainant_user_id),
            is_me=row.complainant_user_id == ctx.user_id,
        ),
        recorded_by_role=recorded_by_role,
        files=[evidence.to_out(f) for f in grouped.get(submitted, [])],
        handler_name=handler,
        handler_user_id=row.handler_user_id if handler is not None else None,
        escalated_at=row.escalated_at,
        tenancy_status=row.tenancy_status,
        can_comment=can_comment(ctx, row),
        can_manage=manage and row.status != "closed",
    )


async def get_complaint(
    ctx: Ctx, complaint_id: UUID, files: Files | None = None
) -> ComplaintOut | ComplaintSummaryOut:
    row, level = await visible(ctx, complaint_id)
    if level == "summary":
        return summary_out(row)
    return await build_out(ctx, row, files)


async def update_outs(
    ctx: Ctx, row: repo.ComplaintRow, updates: list[repo.UpdateRow], files: Files | None = None
) -> list[ComplaintUpdateOut]:
    involved: set[UUID | None] = {u.author_user_id for u in updates}
    involved |= {u.handler_user_id for u in updates}
    people = await load_people(ctx, row.property_id, involved)
    grouped = await _files_by_update(ctx, row, files)
    return [
        ComplaintUpdateOut(
            id=u.id,
            kind=u.kind,
            visibility=u.visibility,
            author=PersonOut(
                name=people.name(u.author_user_id),
                role_label=people.label(u.author_user_id),
                is_me=u.author_user_id == ctx.user_id,
            ),
            from_status=u.from_status,
            to_status=u.to_status,
            response_due_on=u.response_due_on,
            outcome=u.outcome,
            handler_name=people.name(u.handler_user_id) if u.handler_user_id else None,
            body="" if u.blanked_at else u.body,
            blanked=u.blanked_at is not None,
            files=[evidence.to_out(f) for f in grouped.get(u.id, [])],
            created_at=u.created_at,
        )
        for u in updates
    ]


async def list_updates(
    ctx: Ctx, complaint_id: UUID, *, cursor: str | None, limit: int, files: Files | None = None
) -> Page[ComplaintUpdateOut]:
    """The timeline, oldest first: every entry for the managing side, shared entries only for
    the complainant, and a 403 for the summary level (spec 6.2)."""
    row = await full_row(ctx, complaint_id, "complaint.timeline")
    after = decode_id_cursor(cursor) if cursor else None
    updates = await repo.list_updates(
        ctx.db,
        complaint_id,
        shared_only=not ctx.has("complaints.manage"),
        after=after,
        limit=limit,
    )
    more = len(updates) > limit
    updates = updates[:limit]
    items = await update_outs(ctx, row, updates, files)
    next_cursor = encode_cursor(updates[-1].created_at, str(updates[-1].id)) if more else None
    return Page[ComplaintUpdateOut](items=items, next_cursor=next_cursor)
