"""Inspection reports: the draft, photos, published versions, sharing, acknowledgements,
comments and follow-up actions (spec 8b, sections 5.4 to 5.8 and 7.3 to 7.5).

A published version is never changed; corrections are published as a new version. Audit rows
hold ids and codes only, never attendees, summaries, observations, comments or notes.
"""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from fastapi import Request
from sqlalchemy import func, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.access.models import User
from app.auth.deps import Ctx
from app.cases.counters import format_reference
from app.cases.people import load_people, managing_label
from app.core.config import Settings
from app.core.display import display_name
from app.core.documents import DocumentStore
from app.core.errors import Conflict, NotFound
from app.core.pagination import Page, decode_id_cursor, encode_cursor
from app.core.scanning import Scanner
from app.evidence import files as evidence
from app.evidence.files import Staging
from app.evidence.models import EvidenceFile
from app.evidence.schemas import EvidencePresignIn, EvidencePresignOut, FileOut
from app.inspections import content as rules
from app.inspections import plans
from app.inspections import repository as repo
from app.inspections.models import (
    EMPTY_CONTENT,
    MAX_MESSAGE,
    MAX_NOTE,
    Inspection,
    InspectionAcknowledgement,
    InspectionDraft,
    InspectionFollowUp,
    InspectionReport,
)
from app.inspections.resolver import Level, landlord_of
from app.inspections.schemas import (
    AcknowledgementOut,
    CommentIn,
    DraftIn,
    DraftOut,
    FollowUpOut,
    PublishIn,
    ReportListItem,
    ReportOut,
    StartFromPreviousIn,
)
from app.inspections.service import (
    CANNOT_RESPOND,
    GONE,
    KIND,
    NOT_ACTIVE,
    NOTE_TOO_LONG,
    _audit,
    _lock,
    status_conflict,
    visible_row,
)
from app.issues.service import refuse
from app.properties.address import property_address_expr
from app.properties.models import Property
from app.tenancies.models import TenancyTenant
from app.viewings.rules import invalid, london_today

Files = tuple[DocumentStore, Scanner]
REPORT_NOT_FOUND = "report not found"
FOLLOW_UP_NOT_FOUND = "follow-up not found"
CHANGED = "This draft was changed by someone else. Reload to see the latest version."
ALREADY_SHARED = "This report version is already shared with the tenants"
ALREADY_DONE = "This follow-up is already done"
COMMENTS_OFF = "Comments are turned off for this inspection"
NO_PREVIOUS = "There is no earlier report for this property to start from"
FILE_NOT_USABLE = "One of the photos cannot be used. Remove it and try again."
CHANGE_NOTE = "Say what changed in this version"
COMMENT_MESSAGE = "Enter a comment of up to 2,000 characters"
NOT_SHARED_AUDIENCE = "This report version is not shared with the tenants, so choose landlords only"
EDITABLE = ("scheduled", "completed")


def _manage_only(level: Level) -> None:
    """Draft, photos, publishing and sharing are the managing side's; the route already checks
    the permission, so anyone else here cannot see the inspection at that level."""
    if level != "manage":  # pragma: no cover - the route requires inspections.manage
        raise NotFound("inspection not found")


# ---- Draft and photos (spec 7.3) ----


async def _draft(ctx: Ctx, inspection_id: UUID, *, lock: bool = False) -> Any:
    stmt = select(
        InspectionDraft.revision,
        InspectionDraft.conducted_on,
        InspectionDraft.attendees,
        InspectionDraft.tenant_present,
        InspectionDraft.summary,
        InspectionDraft.content,
        InspectionDraft.updated_at,
        InspectionDraft.updated_by,
        InspectionDraft.purged_at,
    ).where(InspectionDraft.inspection_id == inspection_id)
    if lock:
        stmt = stmt.with_for_update()
    return (await ctx.db.execute(stmt)).one_or_none()


async def _next_version(ctx: Ctx, inspection_id: UUID) -> int:
    found: int | None = (
        await ctx.db.execute(
            select(func.max(InspectionReport.version_no)).where(
                InspectionReport.inspection_id == inspection_id
            )
        )
    ).scalar_one()
    return (found or 0) + 1


async def _previous_report(ctx: Ctx, row: repo.InspectionRow) -> dict[str, Any] | None:
    """The content of the latest published version on another inspection of the property."""
    found: dict[str, Any] | None = (
        await ctx.db.execute(
            select(InspectionReport.content)
            .join(Inspection, Inspection.id == InspectionReport.inspection_id)
            .where(
                Inspection.property_id == row.property_id,
                Inspection.id != row.id,
                InspectionReport.purged_at.is_(None),
            )
            .order_by(InspectionReport.published_at.desc(), InspectionReport.version_no.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    return found


async def _inspection_files(
    ctx: Ctx, inspection_id: UUID, files: Files | None
) -> list[evidence.FileRow]:
    rows = await evidence.files_of(ctx.db, KIND, inspection_id)
    if files is not None:
        rows = await evidence.refresh(ctx.db, files[0], files[1], rows)
    return rows


async def get_draft(ctx: Ctx, inspection_id: UUID, files: Files | None = None) -> DraftOut:
    """Before the first save: the starter rooms with revision 0, nothing stored (spec 7.3)."""
    row, level = await visible_row(ctx, inspection_id)
    _manage_only(level)
    if row.purged_at is not None:
        raise Conflict(GONE)
    draft = await _draft(ctx, row.id)
    gallery = [evidence.to_out(f) for f in await _inspection_files(ctx, row.id, files)]
    previous = await _previous_report(ctx, row) is not None
    next_version = await _next_version(ctx, row.id)
    if draft is None:
        return DraftOut(
            revision=0,
            conducted_on=None,
            attendees="",
            tenant_present="not_recorded",
            summary="",
            content=rules.starter_content(),
            files=gallery,
            next_version=next_version,
            can_start_from_previous=previous,
            updated_at=None,
            updated_by_name=None,
        )
    people = await load_people(ctx, row.property_id, {draft[7]})
    return DraftOut(
        revision=draft[0],
        conducted_on=draft[1],
        attendees=draft[2],
        tenant_present=draft[3],
        summary=draft[4],
        content=draft[5],
        files=gallery,
        next_version=next_version,
        can_start_from_previous=previous,
        updated_at=draft[6],
        updated_by_name=people.name(draft[7]),
    )


async def _check_files(ctx: Ctx, inspection_id: UUID, ids: list[UUID], settings: Settings) -> None:
    """Every referenced file is linked to this inspection, not purged, and pending or clean;
    at most the per-inspection cap (spec 5.5)."""
    if len(ids) > settings.inspection_max_files:
        raise invalid(
            "content", evidence.INSPECTION_FULL.format(limit=settings.inspection_max_files), None
        )
    if not ids:
        return
    usable = (
        await ctx.db.execute(
            select(func.count()).where(
                EvidenceFile.id.in_(ids),
                EvidenceFile.inspection_id == inspection_id,
                EvidenceFile.purged_at.is_(None),
                EvidenceFile.scan_status.in_(("pending", "clean")),
            )
        )
    ).scalar_one()
    if usable != len(ids):
        raise invalid("content", FILE_NOT_USABLE, None)


async def _write_draft(
    ctx: Ctx,
    inspection_id: UUID,
    given: int,
    values: dict[str, Any],
    file_ids: list[UUID],
) -> int:
    """Insert the first draft (revision 0) or update the current revision (spec 5.4)."""
    current = await _draft(ctx, inspection_id, lock=True)
    if (current[0] if current is not None else 0) != given:
        raise Conflict(CHANGED)
    values = values | {"file_ids": file_ids, "updated_by": ctx.user_id, "updated_at": func.now()}
    if current is None:
        await ctx.db.execute(
            pg_insert(InspectionDraft)
            .values(agency_id=ctx.agency_id, inspection_id=inspection_id, revision=1, **values)
            .on_conflict_do_nothing()
        )
        return 1
    await ctx.db.execute(
        update(InspectionDraft)
        .where(InspectionDraft.inspection_id == inspection_id, InspectionDraft.revision == given)
        .values(revision=given + 1, **values)
    )
    return given + 1


async def _editable(ctx: Ctx, row: repo.InspectionRow) -> str:
    status = (await _lock(ctx, row)).status
    if status not in EDITABLE:
        raise status_conflict(status)
    return status


async def save_draft(ctx: Ctx, request: Request, inspection_id: UUID, body: DraftIn) -> DraftOut:
    row, level = await visible_row(ctx, inspection_id)
    _manage_only(level)
    stored = rules.clean(body.content)
    attendees, summary = rules.check_text(body.attendees, body.summary)
    await _editable(ctx, row)
    ids = rules.file_ids(stored)
    await _check_files(ctx, row.id, ids, request.app.state.settings)
    revision = await _write_draft(
        ctx,
        row.id,
        body.revision,
        {
            "conducted_on": body.conducted_on,
            "attendees": attendees,
            "tenant_present": body.tenant_present,
            "summary": summary,
            "content": stored,
        },
        ids,
    )
    await _audit(ctx, "inspection.draft_save", row.id, revision=revision, file_count=len(ids))
    return await get_draft(ctx, row.id)


async def start_from_previous(ctx: Ctx, inspection_id: UUID, body: StartFromPreviousIn) -> DraftOut:
    """Replace the draft's rooms with the rooms of the property's latest report (names, or
    names with their condition and notes); photos and observations are never copied (D10)."""
    row, level = await visible_row(ctx, inspection_id)
    _manage_only(level)
    await _editable(ctx, row)
    previous = await _previous_report(ctx, row)
    if previous is None:
        raise Conflict(NO_PREVIOUS)
    notes = body.include == "rooms_and_notes"
    rooms = [
        {
            "id": str(uuid4()),
            "name": r["name"],
            "condition": r["condition"] if notes else None,
            "notes": r["notes"] if notes else "",
            "inventory_changes": "",
            "photo_ids": [],
            "observations": [],
        }
        for r in previous["rooms"]
    ]
    draft = await _draft(ctx, row.id)
    values: dict[str, Any] = {}
    meters: list[Any] = []
    if draft is not None:
        values = {
            "conducted_on": draft[1],
            "attendees": draft[2],
            "tenant_present": draft[3],
            "summary": draft[4],
        }
        meters = draft[5]["meters"]
    stored = {"rooms": rooms, "meters": meters}
    ids = rules.file_ids(stored)
    revision = await _write_draft(ctx, row.id, body.revision, values | {"content": stored}, ids)
    await _audit(ctx, "inspection.draft_save", row.id, revision=revision, file_count=len(ids))
    return await get_draft(ctx, row.id)


async def presign(
    ctx: Ctx, request: Request, store: DocumentStore, inspection_id: UUID, body: EvidencePresignIn
) -> EvidencePresignOut:
    row, level = await visible_row(ctx, inspection_id)
    _manage_only(level)
    if row.purged_at is not None:
        raise Conflict(GONE)
    if row.status not in EDITABLE:
        raise status_conflict(row.status)
    staging = Staging(
        subject_type=KIND, property_id=row.property_id, tenancy_id=row.tenancy_id, record_id=row.id
    )
    return await evidence.presign(ctx, request, store, staging, body)


async def attach(
    ctx: Ctx, request: Request, inspection_id: UUID, file_ids: list[UUID]
) -> list[FileOut]:
    """Link confirmed files to the inspection (spec 7.3); the draft refers to them by id."""
    row, level = await visible_row(ctx, inspection_id)
    _manage_only(level)
    await _editable(ctx, row)
    await evidence.link(
        ctx,
        file_ids,
        subject_type=KIND,
        property_id=row.property_id,
        record_id=row.id,
        update_id=None,
        settings=request.app.state.settings,
    )
    linked = await evidence.files_by_id(ctx.db, list(dict.fromkeys(file_ids)))
    return [evidence.to_out(linked[f]) for f in dict.fromkeys(file_ids)]


# ---- Publishing (spec 7.4) ----


async def publish(
    ctx: Ctx, request: Request, inspection_id: UUID, body: PublishIn
) -> tuple[int, bool]:
    """One transaction: lock the inspection and the draft, check the revision, validate for
    publication, check the files, insert the next version, create follow-ups, complete the
    inspection on the first version, recompute the plan, write the timeline and the audit.
    Returns the version number and whether it was shared. The caller notifies and commits."""
    row, level = await visible_row(ctx, inspection_id)
    _manage_only(level)
    status = await _editable(ctx, row)
    draft = await _draft(ctx, row.id, lock=True)
    if (draft[0] if draft is not None else 0) != body.revision:
        raise Conflict(CHANGED)
    stored: dict[str, Any] = draft[5] if draft is not None else EMPTY_CONTENT
    if draft is None or draft[1] is None or draft[1] > london_today():
        raise invalid("conducted_on", rules.DATE_MESSAGE, None)
    rules.check_publishable(stored)
    version = await _next_version(ctx, row.id)
    note = body.change_note.strip()
    if version >= 2 and not note:
        raise invalid("change_note", CHANGE_NOTE, None)
    if len(note) > MAX_NOTE:
        raise invalid("change_note", NOTE_TOO_LONG, None)
    ids = rules.file_ids(stored)
    await _check_files(ctx, row.id, ids, request.app.state.settings)
    previous: dict[str, Any] = EMPTY_CONTENT
    if version > 1:
        previous = (
            await ctx.db.execute(
                select(InspectionReport.content).where(
                    InspectionReport.inspection_id == row.id,
                    InspectionReport.version_no == version - 1,
                )
            )
        ).scalar_one()
    observations = rules.observation_ids(stored)
    known = set(rules.observation_ids(previous))
    share = body.share_with_tenants and row.tenancy_id is not None
    report_id: UUID = (
        await ctx.db.execute(
            insert(InspectionReport)
            .values(
                agency_id=ctx.agency_id,
                inspection_id=row.id,
                version_no=version,
                conducted_on=draft[1],
                attendees=draft[2],
                tenant_present=draft[3],
                summary=draft[4],
                content=stored,
                file_ids=ids,
                observations_total=len(observations),
                observations_new=sum(1 for o in observations if o not in known),
                change_note=note if version >= 2 else "",
                published_by=ctx.user_id,
                shared_with_tenants_at=func.now() if share else None,
                shared_by=ctx.user_id if share else None,
            )
            .returning(InspectionReport.id)
        )
    ).scalar_one()
    flagged = [o["id"] for r in stored["rooms"] for o in r["observations"] if o["follow_up"]]
    created = 0
    if flagged:
        result = await ctx.db.execute(
            pg_insert(InspectionFollowUp)
            .values(
                [
                    {
                        "agency_id": ctx.agency_id,
                        "inspection_id": row.id,
                        "report_id": report_id,
                        "observation_id": UUID(o),
                    }
                    for o in flagged
                ]
            )
            .on_conflict_do_nothing(index_elements=["inspection_id", "observation_id"])
            .returning(InspectionFollowUp.id)
        )
        created = len(result.all())
    changes: dict[str, Any] = {}
    if status == "scheduled":
        changes = {"status": "completed", "completed_at": func.now()}
    await repo.set_inspection(ctx.db, row.id, changes)
    if status == "scheduled" and row.purpose in plans.PLAN_PURPOSES:
        await plans.recompute_due(ctx.db, row.property_id)
    base = {"agency_id": ctx.agency_id, "inspection_id": row.id, "author_user_id": ctx.user_id}
    await repo.insert_update(
        ctx.db, base | {"kind": "published", "visibility": "landlords", "report_version": version}
    )
    if share:
        await repo.insert_update(
            ctx.db, base | {"kind": "shared", "visibility": "everyone", "report_version": version}
        )
    await _audit(
        ctx,
        "inspection.publish",
        row.id,
        version=version,
        shared=share,
        observations_total=len(observations),
        observations_new=sum(1 for o in observations if o not in known),
        follow_ups_created=created,
    )
    return version, share


# ---- Reading versions ----


def _report_columns() -> Any:
    return select(
        InspectionReport.id,
        InspectionReport.version_no,
        InspectionReport.conducted_on,
        InspectionReport.published_at,
        InspectionReport.published_by,
        InspectionReport.shared_with_tenants_at,
        InspectionReport.change_note,
        InspectionReport.observations_total,
        InspectionReport.purged_at,
        InspectionReport.attendees,
        InspectionReport.tenant_present,
        InspectionReport.summary,
        InspectionReport.content,
        InspectionReport.file_ids,
        InspectionReport.observations_new,
    )


async def _reports(ctx: Ctx, inspection_id: UUID, level: Level) -> list[Any]:
    stmt = _report_columns().where(InspectionReport.inspection_id == inspection_id)
    if level == "tenant":
        stmt = stmt.where(InspectionReport.shared_with_tenants_at.is_not(None))
    return list((await ctx.db.execute(stmt.order_by(InspectionReport.version_no.desc()))).all())


async def _my_acknowledgements(ctx: Ctx, report_ids: list[UUID]) -> dict[UUID, datetime]:
    if not report_ids:
        return {}
    rows = await ctx.db.execute(
        select(
            InspectionAcknowledgement.report_id, InspectionAcknowledgement.acknowledged_at
        ).where(
            InspectionAcknowledgement.report_id.in_(report_ids),
            InspectionAcknowledgement.user_id == ctx.user_id,
        )
    )
    return {r[0]: r[1] for r in rows}


def _publisher(level: Level, ctx: Ctx, names: Any, user_id: UUID) -> str:
    return str(managing_label(ctx)) if level == "tenant" else names.name(user_id)


async def list_reports(ctx: Ctx, inspection_id: UUID) -> list[ReportListItem]:
    row, level = await visible_row(ctx, inspection_id)
    reports = await _reports(ctx, row.id, level)
    mine = await _my_acknowledgements(ctx, [r[0] for r in reports])
    people = await load_people(ctx, row.property_id, {r[4] for r in reports})
    return [
        ReportListItem(
            version=r[1],
            conducted_on=r[2],
            published_at=r[3],
            published_by=_publisher(level, ctx, people, r[4]),
            shared_with_tenants_at=r[5],
            change_note=r[6],
            observations_total=r[7],
            my_acknowledgement=mine.get(r[0]),
            purged=r[8] is not None,
        )
        for r in reports
    ]


async def _version(
    ctx: Ctx, inspection_id: UUID, version: int
) -> tuple[repo.InspectionRow, Level, Any, list[Any]]:
    row, level = await visible_row(ctx, inspection_id)
    reports = await _reports(ctx, row.id, level)
    found = next((r for r in reports if r[1] == version), None)
    if found is None:
        raise NotFound(REPORT_NOT_FOUND)
    return row, level, found, reports


async def get_report(
    ctx: Ctx, inspection_id: UUID, version: int, files: Files | None = None
) -> ReportOut:
    row, level, report, reports = await _version(ctx, inspection_id, version)
    return await _report_out(ctx, row, level, report, reports, files)


async def _report_out(
    ctx: Ctx,
    row: repo.InspectionRow,
    level: Level,
    r: Any,
    reports: list[Any],
    files: Files | None,
) -> ReportOut:
    acks = (
        await ctx.db.execute(
            select(InspectionAcknowledgement.user_id, InspectionAcknowledgement.acknowledged_at)
            .where(InspectionAcknowledgement.report_id == r[0])
            .order_by(InspectionAcknowledgement.acknowledged_at)
        )
    ).all()
    if level == "tenant" and row.tenancy_id is not None:  # their household's only (spec 6.3)
        household = set(
            (
                await ctx.db.execute(
                    select(TenancyTenant.user_id).where(TenancyTenant.tenancy_id == row.tenancy_id)
                )
            ).scalars()
        )
        acks = [a for a in acks if a[0] in household]
    people = await load_people(ctx, row.property_id, {r[4], *(a[0] for a in acks)})
    stored = await evidence.files_by_id(ctx.db, list(r[13]))
    found = [stored[f] for f in r[13] if f in stored]
    if files is not None:
        found = await evidence.refresh(ctx.db, files[0], files[1], found)
    mine = next((a[1] for a in acks if a[0] == ctx.user_id), None)
    live = row.purged_at is None and r[8] is None
    can_acknowledge = (
        live
        and mine is None
        and ctx.has("inspections.respond")
        and (level == "landlord" or (level == "tenant" and row.tenancy_status == "active"))
    )
    return ReportOut(
        version=r[1],
        conducted_on=r[2],
        published_at=r[3],
        published_by=_publisher(level, ctx, people, r[4]),
        shared_with_tenants_at=r[5],
        change_note=r[6],
        observations_total=r[7],
        my_acknowledgement=mine,
        purged=r[8] is not None,
        attendees=r[9],
        tenant_present=r[10],
        summary=r[11],
        content=r[12],
        files=[evidence.to_out(f) for f in found],
        observations_new=r[14],
        acknowledgements=[
            AcknowledgementOut(
                name=people.name(a[0]),
                role_label=people.label(a[0]),
                is_me=a[0] == ctx.user_id,
                acknowledged_at=a[1],
            )
            for a in acks
        ],
        total_versions=len(reports),
        latest=r[1] == reports[0][1],
        can_acknowledge=can_acknowledge,
        can_share=live and level == "manage" and row.tenancy_id is not None and r[5] is None,
    )


async def share(ctx: Ctx, inspection_id: UUID, version: int) -> None:
    """Share a version with the tenants of the tenancy: once, never undone (D12)."""
    row, level, report, _ = await _version(ctx, inspection_id, version)
    _manage_only(level)
    await _lock(ctx, row)
    if row.tenancy_id is None:
        raise Conflict("This inspection has no tenancy to share the report with")
    shared = (
        await ctx.db.execute(
            update(InspectionReport)
            .where(
                InspectionReport.id == report[0],
                InspectionReport.shared_with_tenants_at.is_(None),
            )
            .values(shared_with_tenants_at=func.now(), shared_by=ctx.user_id)
            .returning(InspectionReport.id)
        )
    ).first()
    if shared is None:
        raise Conflict(ALREADY_SHARED)
    await repo.set_inspection(ctx.db, row.id, {})
    await repo.insert_update(
        ctx.db,
        {
            "agency_id": ctx.agency_id,
            "inspection_id": row.id,
            "author_user_id": ctx.user_id,
            "kind": "shared",
            "visibility": "everyone",
            "report_version": version,
        },
    )
    await _audit(ctx, "inspection.share", row.id, version=version)


async def acknowledge(ctx: Ctx, inspection_id: UUID, version: int) -> tuple[datetime, bool]:
    """ "I have read this report" (D13): landlords, and tenants on a shared version while the
    tenancy is active. Returns the time and whether it is new (a repeat keeps the first)."""
    row, level, report, _ = await _version(ctx, inspection_id, version)
    if level == "manage":
        await refuse(ctx, "inspection.acknowledge", KIND, row.id, CANNOT_RESPOND)
    tenancy_status = (await _lock(ctx, row)).tenancy_status
    if level == "tenant" and tenancy_status != "active":
        raise Conflict(NOT_ACTIVE)
    inserted = (
        await ctx.db.execute(
            pg_insert(InspectionAcknowledgement)
            .values(agency_id=ctx.agency_id, report_id=report[0], user_id=ctx.user_id)
            .on_conflict_do_nothing()
            .returning(InspectionAcknowledgement.acknowledged_at)
        )
    ).scalar_one_or_none()
    if inserted is not None:
        await _audit(ctx, "inspection.acknowledge", row.id, version=version)
        return inserted, True
    first: datetime = (
        await ctx.db.execute(
            select(InspectionAcknowledgement.acknowledged_at).where(
                InspectionAcknowledgement.report_id == report[0],
                InspectionAcknowledgement.user_id == ctx.user_id,
            )
        )
    ).scalar_one()
    return first, False


async def comment(ctx: Ctx, inspection_id: UUID, body: CommentIn) -> tuple[UUID, Level, str]:
    """D14: the managing side chooses the audience; landlords' comments are for the managing
    side and landlords; tenants comment when comments are on, on a shared version, while the
    tenancy is active, and everyone who can see the inspection reads them."""
    row, level = await visible_row(ctx, inspection_id)
    if level != "manage" and not ctx.has("inspections.respond"):
        await refuse(ctx, "inspection.comment", KIND, row.id, CANNOT_RESPOND)
    text = body.body.strip()
    if not 1 <= len(text) <= MAX_MESSAGE:
        raise invalid("body", COMMENT_MESSAGE, None)
    reports = await _reports(ctx, row.id, level)
    version = next((r for r in reports if r[1] == body.report_version), None)
    if body.report_version is not None and version is None:
        raise NotFound(REPORT_NOT_FOUND)
    if level == "manage" and body.audience == "everyone" and version and version[5] is None:
        # The tenants would learn of a version that is not shared with them (D12, D14).
        raise invalid("audience", NOT_SHARED_AUDIENCE, None)
    if level == "tenant":
        if not row.tenant_comments_enabled:
            await refuse(ctx, "inspection.comment", KIND, row.id, COMMENTS_OFF)
        if not reports:
            await refuse(ctx, "inspection.comment", KIND, row.id, CANNOT_RESPOND)
    locked = await _lock(ctx, row)
    if level == "tenant" and not locked.tenant_comments_enabled:  # re-read under the lock
        await refuse(ctx, "inspection.comment", KIND, row.id, COMMENTS_OFF)
    if level == "tenant" and locked.tenancy_status != "active":
        raise Conflict(NOT_ACTIVE)
    if level == "manage":
        visibility = body.audience
    else:
        visibility = "everyone" if level == "tenant" else "landlords"
    await repo.set_inspection(ctx.db, row.id, {})
    update_id = await repo.insert_update(
        ctx.db,
        {
            "agency_id": ctx.agency_id,
            "inspection_id": row.id,
            "author_user_id": ctx.user_id,
            "kind": "comment",
            "visibility": visibility,
            "report_version": body.report_version,
            "body": text,
        },
    )
    await _audit(
        ctx,
        "inspection.comment",
        row.id,
        update_id=str(update_id),
        visibility=visibility,
        report_version=body.report_version,
    )
    return update_id, level, visibility


# ---- Follow-ups (spec 7.5) ----


def _follow_up_query() -> Any:
    def raised(column: Any) -> Any:
        return select(column).where(InspectionReport.id == InspectionFollowUp.report_id)

    latest = (
        select(InspectionReport.content)
        .where(InspectionReport.inspection_id == InspectionFollowUp.inspection_id)
        .order_by(InspectionReport.version_no.desc())
        .limit(1)
        .scalar_subquery()
    )
    return (
        select(
            InspectionFollowUp.id,
            InspectionFollowUp.inspection_id,
            Inspection.reference_no,
            Inspection.property_id,
            property_address_expr(),
            InspectionFollowUp.observation_id,
            raised(InspectionReport.version_no).scalar_subquery(),
            raised(InspectionReport.content).scalar_subquery(),
            latest,
            InspectionFollowUp.status,
            InspectionFollowUp.done_note,
            InspectionFollowUp.done_by,
            InspectionFollowUp.done_at,
            InspectionFollowUp.created_at,
            User.full_name,
            User.erased_at.is_not(None),
        )
        .join(Inspection, Inspection.id == InspectionFollowUp.inspection_id)
        .join(Property, Property.id == Inspection.property_id)
        .outerjoin(User, User.id == InspectionFollowUp.done_by)
    )


def _follow_up_out(r: Any) -> FollowUpOut:
    observation_id = str(r[5])
    found = rules.find_observation(r[7], observation_id)
    room_name, observation = found if found else ("", {})
    return FollowUpOut(
        id=r[0],
        inspection_id=r[1],
        inspection_reference=format_reference(KIND, r[2]),
        property_id=r[3],
        address=r[4],
        room_name=room_name,
        observation_text=observation.get("text", ""),
        severity=observation.get("severity"),
        raised_in_version=r[6],
        in_latest_version=observation_id in rules.observation_ids(r[8]),
        status=r[9],
        done_note=r[10],
        done_by_name=display_name(r[14], erased=r[15]) if r[11] is not None else None,
        done_at=r[12],
        issue=None,
        created_at=r[13],
    )


async def list_follow_ups(
    ctx: Ctx,
    *,
    status: str | None,
    property_id: UUID | None,
    limit: int,
    cursor: str | None,
) -> Page[FollowUpOut]:
    """The managing side sees the workspace's follow-ups, landlords those of their properties;
    tenants never see follow-ups (D16). Newest first."""
    stmt = _follow_up_query()
    if not ctx.has("inspections.manage"):
        stmt = stmt.where(Inspection.property_id.in_(landlord_of(ctx)))
    if status is not None:
        stmt = stmt.where(InspectionFollowUp.status == status)
    if property_id is not None:
        stmt = stmt.where(Inspection.property_id == property_id)
    if cursor:
        at, last_id = decode_id_cursor(cursor)
        stmt = stmt.where(
            (InspectionFollowUp.created_at < at)
            | ((InspectionFollowUp.created_at == at) & (InspectionFollowUp.id < last_id))
        )
    stmt = stmt.order_by(InspectionFollowUp.created_at.desc(), InspectionFollowUp.id.desc()).limit(
        limit + 1
    )
    rows = (await ctx.db.execute(stmt)).all()
    more = len(rows) > limit
    rows = rows[:limit]
    next_cursor = encode_cursor(rows[-1][13], str(rows[-1][0])) if more else None
    return Page[FollowUpOut](items=[_follow_up_out(r) for r in rows], next_cursor=next_cursor)


async def inspection_follow_ups(ctx: Ctx, inspection_id: UUID) -> list[FollowUpOut]:
    row, level = await visible_row(ctx, inspection_id)
    if level == "tenant":
        raise NotFound("inspection not found")
    rows = (
        await ctx.db.execute(
            _follow_up_query()
            .where(InspectionFollowUp.inspection_id == row.id)
            .order_by(InspectionFollowUp.created_at, InspectionFollowUp.id)
        )
    ).all()
    return [_follow_up_out(r) for r in rows]


async def follow_up_out(ctx: Ctx, follow_up_id: UUID) -> FollowUpOut:
    r = (
        await ctx.db.execute(_follow_up_query().where(InspectionFollowUp.id == follow_up_id))
    ).one()
    return _follow_up_out(r)


async def mark_done(ctx: Ctx, follow_up_id: UUID, note: str) -> None:
    """The managing side marks a follow-up done, once, with an optional note."""
    found = (
        await ctx.db.execute(
            select(InspectionFollowUp.inspection_id).where(InspectionFollowUp.id == follow_up_id)
        )
    ).scalar_one_or_none()
    if found is None:
        raise NotFound(FOLLOW_UP_NOT_FOUND)
    clean = note.strip()
    if len(clean) > MAX_NOTE:
        raise invalid("note", NOTE_TOO_LONG, None)
    row, _ = await visible_row(ctx, found)
    await _lock(ctx, row)
    done = (
        await ctx.db.execute(
            update(InspectionFollowUp)
            .where(InspectionFollowUp.id == follow_up_id, InspectionFollowUp.status == "open")
            .values(status="done", done_note=clean, done_by=ctx.user_id, done_at=func.now())
            .returning(InspectionFollowUp.id)
        )
    ).first()
    if done is None:
        raise Conflict(ALREADY_DONE)
    await repo.set_inspection(ctx.db, row.id, {})
    await repo.insert_update(
        ctx.db,
        {
            "agency_id": ctx.agency_id,
            "inspection_id": row.id,
            "author_user_id": ctx.user_id,
            "kind": "follow_up_done",
            "visibility": "landlords",
            "follow_up_id": follow_up_id,
            "body": clean,
        },
    )
    await _audit(
        ctx, "inspection.follow_up_done", row.id, follow_up_id=str(follow_up_id), issue_id=None
    )
