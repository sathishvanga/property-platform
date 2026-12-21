"""Inspections: plans, requests, scheduling, replies, lists and timelines (spec 8b, sections 6
and 7.1 to 7.2 and 7.6).

The app records proposed visits, replies, findings and reports. It never states or checks that
anyone may enter a home: any notice wording is the managing side's own message. Access follows
current relationships on every request. Audit rows hold ids and codes only, never messages,
notes, reasons or addresses.
"""

from dataclasses import dataclass
from datetime import date, datetime, time
from typing import Any
from uuid import UUID

from sqlalchemy import Select, and_, exists, false, func, not_, select

from app.access.resources import require_resource, visible_ids
from app.access.service import audit
from app.auth.deps import Ctx
from app.cases.counters import format_reference, next_reference
from app.cases.people import People, load_people, managing_label
from app.cases.schemas import CasePersonOut
from app.core.errors import Conflict, NotFound
from app.core.pagination import Page, decode_id_cursor, encode_cursor
from app.inspections import plans
from app.inspections import repository as repo
from app.inspections.models import (
    INTERVALS,
    MAX_LABEL,
    MAX_MESSAGE,
    MAX_NOTE,
    MOVE_PURPOSES,
    PURPOSES,
    STATUS_LABELS,
    Inspection,
    InspectionAcknowledgement,
    InspectionDraft,
    InspectionPlan,
    InspectionReport,
    InspectionUpdate,
)
from app.inspections.resolver import InspectionResolver, Level, landlord_of, tenant_of
from app.inspections.schemas import (
    Bucket,
    DuePropertyOut,
    InspectionIn,
    InspectionListItem,
    InspectionOut,
    InspectionPatchIn,
    InspectionSummaryOut,
    InspectionUpdateOut,
    PlanIn,
    PlanOut,
    ReasonIn,
    RequestOut,
    ResponseIn,
    ScheduleIn,
)
from app.issues.service import refuse
from app.properties.address import property_address_expr
from app.properties.models import Property
from app.viewings.rules import invalid, london_today

KIND = "inspection"
NOT_FOUND = "inspection not found"
CANNOT_ARRANGE = "You cannot arrange an inspection here"
CANNOT_RESPOND = "You cannot respond to this inspection"
ARCHIVED = "This property is archived"
NEEDS_ACTIVE = "Choose an active tenancy for this inspection"
PASSED = "This visit date has passed"
NOT_REACHED = "The visit date has not been reached yet"
NOT_ACTIVE = "This tenancy is not active, so you cannot add to it"
GONE = "This inspection was removed under the retention policy"
CHOOSE_PURPOSE = "Choose a purpose"
LABEL_MESSAGE = "Say what this inspection is for in up to 80 characters"
CHOOSE_DATE = "Choose a date"
WINDOW_MESSAGE = "Enter both times, with the end after the start"
MESSAGE_TOO_LONG = "Enter up to 2,000 characters"
PREFERRED_PAST = "Choose today or a later date"
NOTE_TOO_LONG = "Enter up to 1,000 characters"
GIVE_REASON = "Give a reason"
ANOTHER_TIME_NOTE = "Say which times would suit you better"
CHOOSE_INTERVAL = "Choose how often to inspect"
CHOOSE_START = "Choose when the first inspection is due"
MOVE_LABELS = {"check_in": "check-in", "check_out": "check-out"}


def status_conflict(status: str) -> Conflict:
    return Conflict(f"This inspection is {STATUS_LABELS[status]}, so this cannot be done")


async def _audit(ctx: Ctx, action: str, target_id: UUID, **metadata: object) -> None:
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action=action,
        outcome="allowed",
        target_type=KIND,
        target_id=str(target_id),
        metadata=dict(metadata) or None,
    )


# ---- Plans (spec 7.1) ----


async def _plan_out(ctx: Ctx, property_id: UUID) -> PlanOut:
    today = london_today()
    row = (
        await ctx.db.execute(
            select(
                InspectionPlan.interval_months,
                InspectionPlan.starts_on,
                InspectionPlan.next_due_on,
                plans.overdue_plan(today),
            ).where(InspectionPlan.property_id == property_id)
        )
    ).one_or_none()
    if row is None:
        return PlanOut(
            property_id=property_id,
            interval_months=None,
            starts_on=None,
            next_due_on=None,
            overdue=False,
        )
    return PlanOut(
        property_id=property_id,
        interval_months=row[0],
        starts_on=row[1],
        next_due_on=row[2],
        overdue=bool(row[3]),
    )


async def get_plan(ctx: Ctx, property_id: UUID) -> PlanOut:
    """The managing side, or a landlord of the property; anyone else gets 404."""
    await require_resource(ctx, "property", property_id)
    if not ctx.has("inspections.manage") and not await repo.is_landlord_of(
        ctx.db, property_id, ctx.user_id
    ):
        raise NotFound("property not found")
    return await _plan_out(ctx, property_id)


async def set_plan(ctx: Ctx, property_id: UUID, body: PlanIn) -> PlanOut:
    await require_resource(ctx, "property", property_id)
    if body.interval_months is not None and body.interval_months not in INTERVALS:
        raise invalid("interval_months", CHOOSE_INTERVAL, body.interval_months)
    if body.interval_months is not None and body.starts_on is None:
        raise invalid("starts_on", CHOOSE_START, None)
    if await repo.lock_property(ctx.db, property_id):
        raise Conflict(ARCHIVED)
    starts_on = body.starts_on if body.interval_months is not None else None
    await plans.save_plan(
        ctx.db, ctx.agency_id, property_id, body.interval_months, starts_on, ctx.user_id
    )
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action="inspection.plan",
        outcome="allowed",
        target_type="property",
        target_id=str(property_id),
        metadata={
            "interval_months": body.interval_months,
            "starts_on": starts_on.isoformat() if starts_on else None,
        },
    )
    return await _plan_out(ctx, property_id)


async def due_properties(
    ctx: Ctx, *, property_id: UUID | None, limit: int, cursor: str | None
) -> Page[DuePropertyOut]:
    """Properties overdue by their plan (spec 7.6 (a)): the managing side sees the workspace,
    a landlord their own properties, earliest due first."""
    stmt = (
        select(InspectionPlan.property_id, property_address_expr(), InspectionPlan.next_due_on)
        .join(Property, Property.id == InspectionPlan.property_id)
        .where(plans.overdue_plan(london_today()), Property.archived_at.is_(None))
    )
    if not ctx.has("inspections.manage"):
        stmt = stmt.where(InspectionPlan.property_id.in_(landlord_of(ctx)))
    if property_id is not None:
        stmt = stmt.where(InspectionPlan.property_id == property_id)
    if cursor:
        at, last_id = decode_id_cursor(cursor)
        due = at.date()
        stmt = stmt.where(
            (InspectionPlan.next_due_on > due)
            | ((InspectionPlan.next_due_on == due) & (InspectionPlan.property_id > last_id))
        )
    stmt = stmt.order_by(InspectionPlan.next_due_on, InspectionPlan.property_id).limit(limit + 1)
    rows = (await ctx.db.execute(stmt)).all()
    more = len(rows) > limit
    rows = rows[:limit]
    items = [DuePropertyOut(property_id=r[0], address=r[1], next_due_on=r[2]) for r in rows]
    next_cursor = None
    if more:
        last = rows[-1]
        next_cursor = encode_cursor(datetime.combine(last[2], time()), str(last[0]))
    return Page[DuePropertyOut](items=items, next_cursor=next_cursor)


async def last_message(ctx: Ctx) -> str:
    return await repo.last_notice_message(ctx.db)


# ---- Reading ----


async def level_of(ctx: Ctx, inspection_id: UUID) -> Level:
    level = await InspectionResolver().level(ctx, inspection_id)
    if level is None:
        raise NotFound(NOT_FOUND)
    return level


async def visible_row(ctx: Ctx, inspection_id: UUID) -> tuple[repo.InspectionRow, Level]:
    level = await level_of(ctx, inspection_id)
    row = await repo.get_inspection(ctx.db, inspection_id, ctx.user_id, level == "tenant")
    if row is None:  # pragma: no cover - just checked by the resolver
        raise NotFound(NOT_FOUND)
    return row, level


def _flags(row: repo.InspectionRow, level: Level, today: date) -> list[Bucket]:
    flags: list[Bucket] = []
    if row.purged_at is not None:
        return flags
    if row.status == "scheduled" and row.planned_on is not None:
        if today <= row.planned_on <= plans.upcoming_until(today):
            flags.append("upcoming")
        elif row.planned_on < today:
            flags.append("awaiting_report" if row.has_draft else "overdue")
    if row.status == "requested":
        flags.append("requests")
    if level != "manage" and row.latest_version is not None and not row.acknowledged_latest:
        flags.append("awaiting_acknowledgement")
    return flags


def _response(row: repo.InspectionRow) -> Any:
    """The household's latest reply since the visit was last proposed; none for a request."""
    return None if row.status == "requested" else (row.response or "none")


def _item(row: repo.InspectionRow, level: Level, today: date) -> dict[str, Any]:
    return {
        "id": row.id,
        "reference": format_reference(KIND, row.reference_no),
        "purpose": row.purpose,
        "purpose_label": row.purpose_label,
        "status": row.status,
        "property_id": row.property_id,
        "address": row.address,
        "tenancy_id": row.tenancy_id,
        "planned_on": row.planned_on,
        "time_from": row.time_from,
        "time_to": row.time_to,
        "latest_version": row.latest_version,
        "tenant_response": _response(row),
        "bucket_flags": _flags(row, level, today),
        "last_activity_at": row.last_activity_at,
        "purged": row.purged_at is not None,
    }


def _row_level(ctx: Ctx, row: repo.InspectionRow, landlord_of_props: set[UUID]) -> Level:
    if ctx.has("inspections.manage"):
        return "manage"
    return "landlord" if row.property_id in landlord_of_props else "tenant"


async def _landlord_properties(ctx: Ctx) -> set[UUID]:
    if ctx.has("inspections.manage"):
        return set()
    return set((await ctx.db.execute(landlord_of(ctx))).scalars())


def _bucket_filter(ctx: Ctx, stmt: Select[Any], bucket: str, today: date) -> Select[Any]:
    has_draft = exists().where(InspectionDraft.inspection_id == Inspection.id)
    scheduled = and_(Inspection.status == "scheduled", Inspection.purged_at.is_(None))
    if bucket == "upcoming":
        return stmt.where(
            scheduled,
            Inspection.planned_on >= today,
            Inspection.planned_on <= plans.upcoming_until(today),
        )
    if bucket == "overdue":
        return stmt.where(scheduled, Inspection.planned_on < today, not_(has_draft))
    if bucket == "awaiting_report":
        return stmt.where(scheduled, Inspection.planned_on < today, has_draft)
    if bucket == "requests":
        return stmt.where(Inspection.status == "requested")
    # awaiting_acknowledgement: landlords and tenants only.
    if ctx.has("inspections.manage"):
        return stmt.where(false())
    landlord = Inspection.property_id.in_(landlord_of(ctx))
    latest_any = repo.latest_version(False)
    latest_shared = repo.latest_version(True)
    report = InspectionReport.inspection_id == Inspection.id

    def unacknowledged(version: Any) -> Any:
        acknowledged = exists().where(
            report,
            InspectionReport.version_no == version,
            InspectionAcknowledgement.report_id == InspectionReport.id,
            InspectionAcknowledgement.user_id == ctx.user_id,
        )
        return and_(version.is_not(None), not_(acknowledged))

    return stmt.where(
        Inspection.purged_at.is_(None),
        (landlord & unacknowledged(latest_any)) | (~landlord & unacknowledged(latest_shared)),
    )


async def list_inspections(
    ctx: Ctx,
    *,
    status: str | None,
    purpose: str | None,
    property_id: UUID | None,
    tenancy_id: UUID | None,
    bucket: str | None,
    limit: int,
    cursor: str | None,
) -> Page[InspectionListItem]:
    """Most recent activity first. A tenant's latest version counts shared versions only."""
    tenant_role = ctx.role_key == "tenant"
    stmt = repo.inspection_query(ctx.user_id, tenant_role)
    ids = visible_ids(ctx, KIND)
    if ids is not None:
        stmt = stmt.where(Inspection.id.in_(ids))
    if status is not None:
        stmt = stmt.where(Inspection.status == status)
    if purpose is not None:
        stmt = stmt.where(Inspection.purpose == purpose)
    if property_id is not None:
        stmt = stmt.where(Inspection.property_id == property_id)
    if tenancy_id is not None:
        stmt = stmt.where(Inspection.tenancy_id == tenancy_id)
    today = london_today()
    if bucket is not None:
        stmt = _bucket_filter(ctx, stmt, bucket, today)
    if cursor:
        at, last_id = decode_id_cursor(cursor)
        stmt = stmt.where(
            (Inspection.last_activity_at < at)
            | ((Inspection.last_activity_at == at) & (Inspection.id < last_id))
        )
    stmt = stmt.order_by(Inspection.last_activity_at.desc(), Inspection.id.desc()).limit(limit + 1)
    rows = await repo.list_inspections(ctx.db, stmt)
    more = len(rows) > limit
    rows = rows[:limit]
    landlord_props = await _landlord_properties(ctx)
    items = []
    for r in rows:
        level = _row_level(ctx, r, landlord_props)
        if level == "tenant" and not tenant_role:  # a landlord who is also a tenant elsewhere
            r = await repo.get_inspection(ctx.db, r.id, ctx.user_id, True) or r
        items.append(InspectionListItem(**_item(r, level, today)))
    next_cursor = encode_cursor(rows[-1].last_activity_at, str(rows[-1].id)) if more else None
    return Page[InspectionListItem](items=items, next_cursor=next_cursor)


async def _count(ctx: Ctx, bucket: str, today: date, scope: Any = None) -> int:
    stmt = select(func.count()).select_from(Inspection)
    ids = visible_ids(ctx, KIND)
    if ids is not None:
        stmt = stmt.where(Inspection.id.in_(ids))
    if scope is not None:
        stmt = stmt.where(scope)
    stmt = _bucket_filter(ctx, stmt, bucket, today)
    found: int = (await ctx.db.execute(stmt)).scalar_one()
    return found


async def _due_count(ctx: Ctx, today: date) -> int:
    stmt = (
        select(func.count())
        .select_from(InspectionPlan)
        .join(Property, Property.id == InspectionPlan.property_id)
        .where(plans.overdue_plan(today), Property.archived_at.is_(None))
    )
    if not ctx.has("inspections.manage"):
        stmt = stmt.where(InspectionPlan.property_id.in_(landlord_of(ctx)))
    found: int = (await ctx.db.execute(stmt)).scalar_one()
    return found


async def summary(ctx: Ctx) -> InspectionSummaryOut:
    """Counts per bucket for the caller (spec 7.6). Tenants get upcoming visits, reports to
    acknowledge and visits their household has not replied to."""
    today = london_today()
    upcoming = await _count(ctx, "upcoming", today)
    if ctx.has("inspections.manage"):
        return InspectionSummaryOut(
            upcoming=upcoming,
            overdue=await _count(ctx, "overdue", today) + await _due_count(ctx, today),
            awaiting_report=await _count(ctx, "awaiting_report", today),
            requests=await _count(ctx, "requests", today),
            awaiting_acknowledgement=None,
            replies_outstanding=None,
        )
    acknowledge = await _count(ctx, "awaiting_acknowledgement", today)
    if ctx.role_key == "tenant":
        replied = exists().where(
            InspectionUpdate.inspection_id == Inspection.id,
            InspectionUpdate.kind == "response",
            InspectionUpdate.created_at > repo.last_proposed(),
        )
        outstanding = (
            select(func.count())
            .select_from(Inspection)
            .where(
                Inspection.tenancy_id.in_(tenant_of(ctx)),
                Inspection.status == "scheduled",
                Inspection.planned_on >= today,
                not_(replied),
            )
        )
        return InspectionSummaryOut(
            upcoming=upcoming,
            overdue=None,
            awaiting_report=None,
            requests=None,
            awaiting_acknowledgement=acknowledge,
            replies_outstanding=(await ctx.db.execute(outstanding)).scalar_one(),
        )
    own = Inspection.property_id.in_(landlord_of(ctx))
    return InspectionSummaryOut(
        upcoming=upcoming,
        overdue=await _count(ctx, "overdue", today, own) + await _due_count(ctx, today),
        awaiting_report=None,
        requests=await _count(ctx, "requests", today, own),
        awaiting_acknowledgement=acknowledge,
        replies_outstanding=None,
    )


async def build_out(ctx: Ctx, row: repo.InspectionRow, level: Level) -> InspectionOut:
    today = london_today()
    people = await load_people(ctx, row.property_id, {row.requested_by, row.scheduled_by})
    live = row.purged_at is None
    manage = level == "manage"
    request = None
    if level != "tenant" and row.requested_by is not None:
        request = RequestOut(
            requested_by_name=people.name(row.requested_by),
            requested_by_me=row.requested_by == ctx.user_id,
            preferred_on=row.preferred_on,
            note=row.request_note,
        )
    scheduled_by = None
    if row.scheduled_by is not None:
        scheduled_by = managing_label(ctx) if level == "tenant" else people.name(row.scheduled_by)
    # Tenants see a cancellation reason; the reasons for a decline and for a visit that did
    # not go ahead are for the managing side and landlords (spec 6.3).
    closed_reason = row.closed_reason
    if level == "tenant" and row.status != "cancelled":
        closed_reason = ""
    tenant_ok = (
        level == "tenant" and ctx.has("inspections.respond") and row.tenancy_status == "active"
    )
    if manage or level == "landlord":
        can_comment = live and (manage or ctx.has("inspections.respond"))
    else:
        can_comment = (
            live and tenant_ok and row.tenant_comments_enabled and row.latest_version is not None
        )
    unshared = row.latest_version is not None and (row.latest_shared or 0) < row.latest_version
    return InspectionOut(
        **_item(row, level, today),
        level=level,
        tenancy_status=row.tenancy_status,
        notice_message=row.notice_message,
        request=request,
        tenant_response_at=row.response_at,
        tenant_response_note=row.response_note or "",
        scheduled_by_label=scheduled_by,
        tenant_comments_enabled=row.tenant_comments_enabled,
        completed_at=row.completed_at,
        closed_reason=closed_reason,
        has_draft=row.has_draft if manage else None,
        can_schedule=live and manage and row.status in ("requested", "scheduled"),
        can_cancel=live and manage and row.status == "scheduled",
        can_decline=live and manage and row.status == "requested",
        can_mark_missed=(
            live
            and manage
            and row.status == "scheduled"
            and row.planned_on is not None
            and row.planned_on <= today
        ),
        can_reply=(
            live
            and tenant_ok
            and row.status == "scheduled"
            and row.planned_on is not None
            and row.planned_on >= today
        ),
        can_edit_report=live and manage and row.status in ("scheduled", "completed"),
        can_comment=can_comment,
        can_share=live and manage and row.tenancy_id is not None and unshared,
        purged_at=row.purged_at,
        created_at=row.created_at,
    )


async def get_inspection(ctx: Ctx, inspection_id: UUID) -> InspectionOut:
    row, level = await visible_row(ctx, inspection_id)
    return await build_out(ctx, row, level)


def _update_out(ctx: Ctx, u: repo.UpdateRow, level: Level, people: People) -> InspectionUpdateOut:
    label = people.label(u.author_user_id)
    name = people.name(u.author_user_id)
    if level == "tenant" and label in ("Agent", "Owner"):
        name = label  # staff names are not shown to tenants (D24)
    return InspectionUpdateOut(
        id=u.id,
        kind=u.kind,
        visibility=None if level == "tenant" else u.visibility,
        author=CasePersonOut(name=name, role_label=label, is_me=u.author_user_id == ctx.user_id),
        planned_on=u.planned_on,
        time_from=u.time_from,
        time_to=u.time_to,
        response=u.response,
        report_version=u.report_version,
        comments_enabled=u.comments_enabled,
        follow_up_id=u.follow_up_id,
        issue_reference=(
            format_reference("issue", u.issue_reference_no) if u.issue_reference_no else None
        ),
        body="" if u.blanked_at else u.body,
        blanked=u.blanked_at is not None,
        created_at=u.created_at,
    )


async def update_outs(
    ctx: Ctx, property_id: UUID, level: Level, updates: list[repo.UpdateRow]
) -> list[InspectionUpdateOut]:
    people = await load_people(ctx, property_id, {u.author_user_id for u in updates})
    return [_update_out(ctx, u, level, people) for u in updates]


async def list_updates(
    ctx: Ctx, inspection_id: UUID, *, cursor: str | None, limit: int
) -> Page[InspectionUpdateOut]:
    """The timeline, oldest first; tenants get `everyone` entries only (spec 6.3)."""
    row, level = await visible_row(ctx, inspection_id)
    after = decode_id_cursor(cursor) if cursor else None
    updates = await repo.list_updates(
        ctx.db, inspection_id, everyone_only=level == "tenant", after=after, limit=limit
    )
    more = len(updates) > limit
    updates = updates[:limit]
    items = await update_outs(ctx, row.property_id, level, updates)
    next_cursor = encode_cursor(updates[-1].created_at, str(updates[-1].id)) if more else None
    return Page[InspectionUpdateOut](items=items, next_cursor=next_cursor)


async def update_out(ctx: Ctx, inspection_id: UUID, update_id: UUID) -> InspectionUpdateOut:
    row, level = await visible_row(ctx, inspection_id)
    update = await repo.get_update(ctx.db, update_id)
    return (await update_outs(ctx, row.property_id, level, [update]))[0]


# ---- Writing (spec 7.2) ----


def _check_purpose(purpose: str, label: str) -> str:
    if purpose not in PURPOSES:
        raise invalid("purpose", CHOOSE_PURPOSE, purpose)
    clean = label.strip()
    if purpose == "other":
        if not 1 <= len(clean) <= MAX_LABEL:
            raise invalid("purpose_label", LABEL_MESSAGE, None)
        return clean
    return ""


def _check_visit(
    planned_on: date | None, time_from: time | None, time_to: time | None, message: str
) -> tuple[date, str]:
    if planned_on is None:
        raise invalid("planned_on", CHOOSE_DATE, None)
    if (time_from is None) != (time_to is None) or (
        time_from is not None and time_to is not None and time_to <= time_from
    ):
        raise invalid("time_to", WINDOW_MESSAGE, None)
    clean = message.strip()
    if len(clean) > MAX_MESSAGE:
        raise invalid("notice_message", MESSAGE_TOO_LONG, None)
    return planned_on, clean


def _check_reason(reason: str, *, required: bool) -> str:
    clean = reason.strip()
    if len(clean) > MAX_NOTE:
        raise invalid("reason", NOTE_TOO_LONG, None)
    if required and not clean:
        raise invalid("reason", GIVE_REASON, None)
    return clean


async def _target(
    ctx: Ctx, property_id: UUID, tenancy_id: UUID | None, purpose: str, manage: bool
) -> None:
    """Spec 6.2 and D1: 404 for a property or tenancy the caller cannot see, 403 when they may
    not arrange an inspection there, 409 for an archived property, a tenancy that is not active
    or a second open check-in or check-out. Locks the property, then the tenancy."""
    await require_resource(ctx, "property", property_id)
    if not manage and not await repo.is_landlord_of(ctx.db, property_id, ctx.user_id):
        await refuse(ctx, "inspection.request", "property", property_id, CANNOT_ARRANGE)
    if tenancy_id is not None:
        await require_resource(ctx, "tenancy", tenancy_id)
        if await repo.tenancy_property(ctx.db, tenancy_id) != property_id:
            raise NotFound("tenancy not found")
    elif purpose in MOVE_PURPOSES:
        raise invalid("tenancy_id", NEEDS_ACTIVE, None)
    if await repo.lock_property(ctx.db, property_id):
        raise Conflict(ARCHIVED)
    if tenancy_id is None:
        return
    move = purpose in MOVE_PURPOSES
    if await repo.lock_tenancy(ctx.db, tenancy_id, exclusive=move) != "active":
        raise Conflict(NEEDS_ACTIVE)
    if move and await repo.open_move(ctx.db, tenancy_id, purpose):
        raise Conflict(f"This tenancy already has an open {MOVE_LABELS[purpose]} inspection")


async def create_inspection(ctx: Ctx, body: InspectionIn) -> tuple[UUID, bool]:
    """One transaction: reference number, insert, the first timeline entry, audit. Returns the
    id and whether a visit was proposed to the tenants (today or later). The caller notifies,
    commits and counts the rate limit."""
    label = _check_purpose(body.purpose, body.purpose_label)
    manage = ctx.has("inspections.manage")
    comments = body.tenant_comments_enabled
    if comments is None:
        comments = body.purpose in MOVE_PURPOSES
    today = london_today()
    if manage:
        planned_on, message = _check_visit(
            body.planned_on, body.time_from, body.time_to, body.notice_message
        )
    else:
        if body.preferred_on is not None and body.preferred_on < today:
            raise invalid("preferred_on", PREFERRED_PAST, body.preferred_on.isoformat())
        note = body.request_note.strip()
        if len(note) > MAX_NOTE:
            raise invalid("request_note", NOTE_TOO_LONG, None)
    await _target(ctx, body.property_id, body.tenancy_id, body.purpose, manage)
    number = await next_reference(ctx.db, ctx.agency_id, KIND)
    values: dict[str, Any] = {
        "agency_id": ctx.agency_id,
        "reference_no": number,
        "property_id": body.property_id,
        "tenancy_id": body.tenancy_id,
        "purpose": body.purpose,
        "purpose_label": label,
        "tenant_comments_enabled": comments,
        "created_by": ctx.user_id,
    }
    if manage:
        past = planned_on < today
        values |= {
            "status": "scheduled",
            "planned_on": planned_on,
            "time_from": body.time_from,
            "time_to": body.time_to,
            # A visit that already took place is recorded without a notice (spec 7.2).
            "notice_message": "" if past else message,
            "scheduled_by": ctx.user_id,
        }
    else:
        past = False
        values |= {
            "status": "requested",
            "requested_by": ctx.user_id,
            "preferred_on": body.preferred_on,
            "request_note": note,
        }
    inspection_id = await repo.insert_inspection(ctx.db, values)
    first: dict[str, Any] = {
        "agency_id": ctx.agency_id,
        "inspection_id": inspection_id,
        "author_user_id": ctx.user_id,
    }
    if manage:
        first |= {
            "kind": "scheduled",
            "visibility": "everyone",
            "planned_on": body.planned_on,
            "time_from": body.time_from,
            "time_to": body.time_to,
        }
    else:
        first |= {"kind": "requested", "visibility": "landlords"}
    await repo.insert_update(ctx.db, first)
    await _audit(
        ctx,
        "inspection.schedule" if manage else "inspection.request",
        inspection_id,
        property_id=str(body.property_id),
        tenancy_id=str(body.tenancy_id) if body.tenancy_id else None,
        purpose=body.purpose,
        planned_on=body.planned_on.isoformat() if manage and body.planned_on else None,
        past_visit=past,
    )
    return inspection_id, manage and not past


@dataclass(frozen=True)
class Locked:
    """What `_lock` re-read under the locks."""

    status: str
    tenancy_status: str | None
    planned_on: date | None
    archived: bool  # the property's
    tenant_comments_enabled: bool


async def _lock(ctx: Ctx, row: repo.InspectionRow) -> Locked:
    """Lock property, tenancy, inspection (in that order) and re-read the property's archived
    state, the inspection's status, its tenancy's status, the planned date and the comments
    switch. Refuses a purged inspection."""
    archived = await repo.lock_property(ctx.db, row.property_id)
    tenancy_status = (
        await repo.lock_tenancy(ctx.db, row.tenancy_id) if row.tenancy_id is not None else None
    )
    found = await repo.lock_inspection(ctx.db, row.id)
    if found.purged:  # a purged inspection is a frozen record
        raise Conflict(GONE)
    return Locked(
        found.status, tenancy_status, found.planned_on, archived, found.tenant_comments_enabled
    )


async def schedule(ctx: Ctx, inspection_id: UUID, body: ScheduleIn) -> tuple[str, bool]:
    """Schedule a request, or reschedule a scheduled visit. Returns the timeline kind and
    whether the visit is today or later (notified)."""
    row, _ = await visible_row(ctx, inspection_id)
    planned_on, message = _check_visit(
        body.planned_on, body.time_from, body.time_to, body.notice_message
    )
    locked = await _lock(ctx, row)
    status, tenancy_status = locked.status, locked.tenancy_status
    if status not in ("requested", "scheduled"):
        raise status_conflict(status)
    if locked.archived:
        raise Conflict(ARCHIVED)
    if row.tenancy_id is not None and tenancy_status != "active":
        raise Conflict(NEEDS_ACTIVE)
    kind = "scheduled" if status == "requested" else "rescheduled"
    await repo.set_inspection(
        ctx.db,
        row.id,
        {
            "status": "scheduled",
            "planned_on": planned_on,
            "time_from": body.time_from,
            "time_to": body.time_to,
            "notice_message": message,
            "scheduled_by": ctx.user_id,
        },
    )
    await repo.insert_update(
        ctx.db,
        {
            "agency_id": ctx.agency_id,
            "inspection_id": row.id,
            "author_user_id": ctx.user_id,
            "kind": kind,
            "visibility": "everyone",
            "planned_on": planned_on,
            "time_from": body.time_from,
            "time_to": body.time_to,
        },
    )
    past = planned_on < london_today()
    await _audit(
        ctx,
        "inspection.schedule" if kind == "scheduled" else "inspection.reschedule",
        row.id,
        property_id=str(row.property_id),
        tenancy_id=str(row.tenancy_id) if row.tenancy_id else None,
        purpose=row.purpose,
        planned_on=planned_on.isoformat(),
        past_visit=past,
    )
    return kind, not past


async def _close(
    ctx: Ctx,
    inspection_id: UUID,
    *,
    allowed_from: str,
    to_status: str,
    kind: str,
    visibility: str,
    reason: str,
    action: str,
    planned_check: bool = False,
) -> str:
    row, _ = await visible_row(ctx, inspection_id)
    locked = await _lock(ctx, row)
    status, planned_on = locked.status, locked.planned_on
    if status != allowed_from:
        raise status_conflict(status)
    if planned_check and (planned_on is None or planned_on > london_today()):
        raise Conflict(NOT_REACHED)
    await repo.set_inspection(ctx.db, row.id, {"status": to_status, "closed_reason": reason})
    await repo.insert_update(
        ctx.db,
        {
            "agency_id": ctx.agency_id,
            "inspection_id": row.id,
            "author_user_id": ctx.user_id,
            "kind": kind,
            "visibility": visibility,
            "body": reason,
        },
    )
    await _audit(ctx, action, row.id, from_status=status)
    return status


async def cancel(ctx: Ctx, inspection_id: UUID, body: ReasonIn) -> None:
    """A scheduled visit is cancelled; the reason is shown to everyone who can see it."""
    await _close(
        ctx,
        inspection_id,
        allowed_from="scheduled",
        to_status="cancelled",
        kind="cancelled",
        visibility="everyone",
        reason=_check_reason(body.reason, required=False),
        action="inspection.cancel",
    )


async def decline(ctx: Ctx, inspection_id: UUID, body: ReasonIn) -> None:
    """A request is declined (status `cancelled`); tenants never see it."""
    await _close(
        ctx,
        inspection_id,
        allowed_from="requested",
        to_status="cancelled",
        kind="declined",
        visibility="landlords",
        reason=_check_reason(body.reason, required=True),
        action="inspection.decline",
    )


async def missed(ctx: Ctx, inspection_id: UUID, body: ReasonIn) -> None:
    """The visit did not go ahead (from its planned date); the reason is not for tenants."""
    await _close(
        ctx,
        inspection_id,
        allowed_from="scheduled",
        to_status="missed",
        kind="missed",
        visibility="landlords",
        reason=_check_reason(body.reason, required=True),
        action="inspection.missed",
        planned_check=True,
    )


async def respond(ctx: Ctx, inspection_id: UUID, body: ResponseIn) -> UUID:
    """A tenant of the tenancy replies to a proposed visit (D8). The reply changes nothing by
    itself. A note is kept only for "Ask for another time"."""
    row, level = await visible_row(ctx, inspection_id)
    if level != "tenant":
        await refuse(ctx, "inspection.reply", KIND, row.id, CANNOT_RESPOND)
    note = body.note.strip()
    if body.response == "another_time":
        if not note:
            raise invalid("note", ANOTHER_TIME_NOTE, None)
        if len(note) > MAX_MESSAGE:
            raise invalid("note", MESSAGE_TOO_LONG, None)
    else:
        note = ""
    locked = await _lock(ctx, row)
    status, tenancy_status, planned_on = locked.status, locked.tenancy_status, locked.planned_on
    if tenancy_status != "active":
        raise Conflict(NOT_ACTIVE)
    if status != "scheduled":
        raise status_conflict(status)
    if planned_on is None or planned_on < london_today():
        raise Conflict(PASSED)
    await repo.set_inspection(ctx.db, row.id, {})
    update_id = await repo.insert_update(
        ctx.db,
        {
            "agency_id": ctx.agency_id,
            "inspection_id": row.id,
            "author_user_id": ctx.user_id,
            "kind": "response",
            "visibility": "everyone",
            "response": body.response,
            "body": note,
        },
    )
    await _audit(ctx, "inspection.reply", row.id, response=body.response)
    return update_id


async def patch(ctx: Ctx, inspection_id: UUID, body: InspectionPatchIn) -> None:
    """The tenant comments switch (D14). An unchanged value writes nothing."""
    row, _ = await visible_row(ctx, inspection_id)
    status = (await _lock(ctx, row)).status
    if status in ("cancelled", "missed"):
        raise status_conflict(status)
    current = (
        await ctx.db.execute(
            select(Inspection.tenant_comments_enabled).where(Inspection.id == row.id)
        )
    ).scalar_one()
    if current == body.tenant_comments_enabled:
        return
    await repo.set_inspection(
        ctx.db, row.id, {"tenant_comments_enabled": body.tenant_comments_enabled}
    )
    await repo.insert_update(
        ctx.db,
        {
            "agency_id": ctx.agency_id,
            "inspection_id": row.id,
            "author_user_id": ctx.user_id,
            "kind": "comments_setting",
            "visibility": "everyone",
            "comments_enabled": body.tenant_comments_enabled,
        },
    )
    await _audit(ctx, "inspection.comments_setting", row.id, enabled=body.tenant_comments_enabled)
