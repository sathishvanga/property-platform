"""What needs doing, for the Home page. A read model like the activity feed: each kind of task is
one query over a module's own rows, narrowed by that module's resolver and by the permission the
action needs, so a person only gets what they may see and can act on now.

Order: overdue (oldest first), due today, no date (it can be done now, longest waiting first),
then later dates. Titles name a reference or an amount and the address, never a person."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, Date, Select, and_, case, cast, exists, func, null, or_
from sqlalchemy.sql import select

from app.access.resources import filter_visible
from app.activity.wording import money
from app.agreements.models import (
    RELEASED_STATUSES,
    Agreement,
    AgreementFile,
    AgreementSigner,
)
from app.applications.models import (
    OPEN_APPLICATION_STATUSES,
    Application,
    ApplicationCheck,
    ApplicationPerson,
    CheckType,
)
from app.auth.deps import Ctx
from app.cases.counters import format_reference
from app.cases.people import active_holders
from app.complaints.models import OPEN_STATUSES as OPEN_COMPLAINTS
from app.complaints.models import Complaint
from app.home.schemas import HomeTask, HomeTasksOut
from app.inspections.models import Inspection
from app.inspections.service import awaiting_my_reply, bucket_filter
from app.issues.models import OPEN_STATUSES as OPEN_ISSUES
from app.issues.models import Issue
from app.properties.address import property_address_expr
from app.properties.models import Property, PropertyLandlord
from app.rent import repository as rent_repo
from app.rent.models import RentAccount
from app.tenancies.models import Tenancy, TenancyTenant
from app.viewings.models import Viewing
from app.viewings.rules import london_today

MAX_TASKS = 12
NO_DATE: Any = cast(null(), Date)


@dataclass(frozen=True)
class Found:
    """One source's first tasks in Home order, and how many it has in all."""

    tasks: list[tuple[tuple[Any, ...], HomeTask]]
    total: int


NOTHING = Found([], 0)
Row = Any
# (title, link, button) of one row: `id`, `due` and the source's own columns.
Words = Callable[[Row], tuple[str, str, str]]


def _rank(due: date | None, today: date) -> int:
    if due is None:
        return 2
    return 0 if due < today else 1 if due == today else 3


async def _find(
    ctx: Ctx,
    stmt: Select[Any],
    *,
    kind: str,
    today: date,
    due: Any,
    at: Any,
    id_: Any,
    words: Words,
    columns: dict[str, Any] | None = None,
) -> Found:
    """`stmt` holds the joins (Property included) and the conditions; `columns` is what `words`
    reads besides the id and the day."""
    rank = case((due.is_(None), 2), (due < today, 0), (due == today, 1), else_=3)
    rows = (
        await ctx.db.execute(
            stmt.add_columns(
                id_.label("id"),
                property_address_expr().label("address"),
                due.label("due"),
                at.label("at"),
                *(column.label(name) for name, column in (columns or {}).items()),
                func.count().over().label("total"),
            )
            .order_by(rank, due, at, id_)
            .limit(MAX_TASKS)
        )
    ).all()
    tasks = []
    for r in rows:
        title, link, action = words(r)
        task = HomeTask(
            key=f"{kind}:{r.id}",
            kind=kind,
            title=title,
            detail=r.address,
            due_on=r.due,
            overdue=r.due is not None and r.due < today,
            link=link,
            action=action,
        )
        tasks.append(((_rank(r.due, today), r.due or date.min, r.at, task.key), task))
    return Found(tasks, rows[0].total if rows else 0)


def _landlord_of(ctx: Ctx) -> Select[tuple[UUID]]:
    return select(PropertyLandlord.property_id).where(PropertyLandlord.user_id == ctx.user_id)


# ---- Applications and viewings --------------------------------------------------------------


def _unrecorded() -> Any:
    """Names of the required checks of the outer application nobody has recorded yet."""
    return (
        select(CheckType.name)
        .select_from(ApplicationCheck)
        .join(CheckType, CheckType.id == ApplicationCheck.check_type_id)
        .join(ApplicationPerson, ApplicationPerson.id == ApplicationCheck.application_person_id)
        .where(
            ApplicationPerson.application_id == Application.id,
            ApplicationCheck.status == "pending",
            Property.jurisdiction == func.any(CheckType.required_in),
        )
        .correlate(Application, Property)
    )


def _open_applications(ctx: Ctx) -> Select[Any]:
    stmt = (
        select()
        .select_from(Application)
        .join(Property, Property.id == Application.property_id)
        .where(Application.status.in_(OPEN_APPLICATION_STATUSES))
    )
    return filter_visible(stmt, Application.id, ctx, "application")


async def _checks(ctx: Ctx, today: date) -> Found:
    if not ctx.has("applications.review"):
        return NOTHING
    return await _find(
        ctx,
        _open_applications(ctx).where(_unrecorded().exists()),
        kind="application_check",
        today=today,
        due=NO_DATE,
        at=Application.created_at,
        id_=Application.id,
        columns={"check": _unrecorded().order_by(CheckType.position).limit(1).scalar_subquery()},
        words=lambda r: (f"Record {r.check}", f"/applications/{r.id}", "Record check"),
    )


async def _decisions(ctx: Ctx, today: date) -> Found:
    """The rule of `applications.service.decide_allowed`, as a condition."""
    if not ctx.has("applications.decide"):
        return NOTHING
    if ctx.has("applications.review") and ctx.agency_kind == "agency":
        mine: ColumnElement[bool] = Property.approval_authority == "agency"
    else:
        mine = and_(Property.approval_authority == "landlord", Property.id.in_(_landlord_of(ctx)))
    return await _find(
        ctx,
        _open_applications(ctx).where(mine, ~_unrecorded().exists()),
        kind="application_decision",
        today=today,
        due=NO_DATE,
        at=Application.created_at,
        id_=Application.id,
        words=lambda r: ("Decide on an application", f"/applications/{r.id}", "Decide"),
    )


async def _viewing_requests(ctx: Ctx, today: date) -> Found:
    if not ctx.has("viewings.manage"):
        return NOTHING
    stmt = (
        select()
        .select_from(Viewing)
        .join(Property, Property.id == Viewing.property_id)
        .where(Viewing.status == "requested")
    )
    return await _find(
        ctx,
        filter_visible(stmt, Viewing.id, ctx, "viewing"),
        kind="viewing_request",
        today=today,
        due=NO_DATE,
        at=Viewing.created_at,
        id_=Viewing.id,
        words=lambda r: ("Set a time for a viewing", f"/viewings/{r.id}", "Set a time"),
    )


# ---- Issues and complaints ------------------------------------------------------------------


async def _unassigned(ctx: Ctx, today: date, kind: str) -> Found:
    """Open cases with no handler, or one who has left the team."""
    permission = f"{kind}s.manage"
    if not ctx.has(permission):
        return NOTHING
    model: Any = Issue if kind == "issue" else Complaint
    team = active_holders(permission, ctx.agency_id)
    stmt = (
        select()
        .select_from(model)
        .join(Property, Property.id == model.property_id)
        .where(
            model.status.in_(OPEN_ISSUES if kind == "issue" else OPEN_COMPLAINTS),
            model.purged_at.is_(None),
            or_(model.handler_user_id.is_(None), model.handler_user_id.not_in(team)),
        )
    )
    return await _find(
        ctx,
        filter_visible(stmt, model.id, ctx, kind),
        kind=f"{kind}_unassigned",
        today=today,
        due=NO_DATE if kind == "issue" else Complaint.response_due_on,
        at=model.created_at,
        id_=model.id,
        columns={"number": model.reference_no},
        words=lambda r: (
            f"Assign {kind} {format_reference(kind, r.number)}",
            f"/{kind}s/{r.id}",
            "Assign",
        ),
    )


async def _issues(ctx: Ctx, today: date) -> Found:
    return await _unassigned(ctx, today, "issue")


async def _complaints(ctx: Ctx, today: date) -> Found:
    return await _unassigned(ctx, today, "complaint")


# ---- Agreements -----------------------------------------------------------------------------


def _agreements(ctx: Ctx) -> Select[Any]:
    stmt = (
        select()
        .select_from(Agreement)
        .join(Tenancy, Tenancy.id == Agreement.tenancy_id)
        .join(Property, Property.id == Tenancy.property_id)
    )
    return filter_visible(stmt, Agreement.id, ctx, "agreement")


def _scan() -> Any:
    """The security check of the outer agreement's current file to sign."""
    return (
        select(AgreementFile.scan_status)
        .where(AgreementFile.agreement_id == Agreement.id, AgreementFile.kind == "unsigned")
        .order_by(AgreementFile.version_no.desc())
        .limit(1)
        .scalar_subquery()
    )


# Together the three agreement sources cover every agreement whose list row says `action_needed`
# to the caller (`agreements.service._action_needed`).
_REJECTED = ("infected", "failed")
_DOCUMENTS = "/tenancies/{id}?section=documents"
_MANAGE_WORDS = {
    "upload": ("Upload the agreement", "Upload"),
    "rejected": ("Upload the agreement again: the file was rejected", "Upload"),
    "release": ("Send the agreement for signing", "Send"),
    "checking": ("The agreement file is being checked", "Open"),
    "review": ("Review the signed agreement", "Review"),
}


async def _managed_agreements(ctx: Ctx, today: date) -> Found:
    if not ctx.has("agreements.manage"):
        return NOTHING
    received = exists().where(
        AgreementSigner.agreement_id == Agreement.id,
        AgreementSigner.removed_at.is_(None),
        AgreementSigner.status == "received",
    )
    approved = or_(
        Agreement.landlord_approval_required.is_(False),
        Agreement.landlord_approved_at.is_not(None),
    )
    uploaded = Agreement.status == "agency_draft_uploaded"
    step = case(
        (Agreement.status == "awaiting_agency_upload", "upload"),
        (and_(uploaded, _scan().in_(_REJECTED)), "rejected"),
        (and_(uploaded, approved, _scan() == "clean"), "release"),
        (and_(uploaded, approved), "checking"),
        (Agreement.status.in_(("signed_document_received", "under_agency_review")), "review"),
        (and_(Agreement.status == "awaiting_other_signature", received), "review"),
    )

    def words(r: Row) -> tuple[str, str, str]:
        title, action = _MANAGE_WORDS[r.step]
        return title, _DOCUMENTS.format(id=r.tenancy), action

    return await _find(
        ctx,
        _agreements(ctx).where(step.is_not(None)),
        kind="agreement",
        today=today,
        due=NO_DATE,
        at=Agreement.updated_at,
        id_=Agreement.id,
        columns={"step": step, "tenancy": Agreement.tenancy_id},
        words=words,
    )


async def _approvals(ctx: Ctx, today: date) -> Found:
    if not ctx.has("agreements.approve"):
        return NOTHING
    return await _find(
        ctx,
        _agreements(ctx).where(
            Property.id.in_(_landlord_of(ctx)),
            Agreement.status == "agency_draft_uploaded",
            Agreement.landlord_approval_required.is_(True),
            Agreement.landlord_approved_at.is_(None),
            # A rejected file is the agency's to replace, not the landlord's to approve.
            func.coalesce(_scan(), "").not_in(_REJECTED),
        ),
        kind="agreement_approval",
        today=today,
        due=NO_DATE,
        at=Agreement.updated_at,
        id_=Agreement.id,
        columns={"tenancy": Agreement.tenancy_id},
        words=lambda r: ("Approve the agreement", _DOCUMENTS.format(id=r.tenancy), "Review"),
    )


async def _signatures(ctx: Ctx, today: date) -> Found:
    """Tenants, applicants on a draft tenancy, and landlords who were asked to sign."""
    if not ctx.has("agreements.sign"):
        return NOTHING
    # The managing side and landlords act on the tenancy page, everyone else on their own.
    on_tenancy_page = ctx.has("agreements.approve") or ctx.has("agreements.manage")

    def words(r: Row) -> tuple[str, str, str]:
        link = _DOCUMENTS.format(id=r.tenancy) if on_tenancy_page else "/agreements"
        if r.signer == "correction_requested":
            return "Your signed agreement needs a correction", link, "Correct it"
        return "Sign your agreement", link, "Sign"

    return await _find(
        ctx,
        _agreements(ctx)
        .join(AgreementSigner, AgreementSigner.agreement_id == Agreement.id)
        .where(
            Agreement.status.in_(RELEASED_STATUSES),
            AgreementSigner.user_id == ctx.user_id,
            AgreementSigner.removed_at.is_(None),
            AgreementSigner.status.in_(("awaiting", "correction_requested")),
        ),
        kind="agreement_signature",
        today=today,
        due=Agreement.signing_deadline,
        at=Agreement.updated_at,
        id_=Agreement.id,
        columns={"tenancy": Agreement.tenancy_id, "signer": AgreementSigner.status},
        words=words,
    )


# ---- Rent -----------------------------------------------------------------------------------


def _rent(ctx: Ctx, figures: Any) -> Select[Any]:
    stmt = (
        select()
        .select_from(Tenancy)
        .join(Property, Property.id == Tenancy.property_id)
        .join(RentAccount, RentAccount.tenancy_id == Tenancy.id)
        .join(figures, figures.c.tenancy_id == Tenancy.id)
        .where(RentAccount.purged_at.is_(None), Tenancy.archived_at.is_(None))
    )
    return filter_visible(stmt, Tenancy.id, ctx, "tenancy")


async def _arrears(ctx: Ctx, today: date) -> Found:
    if not ctx.has("rent.manage"):
        return NOTHING
    f = rent_repo.figures(today)
    return await _find(
        ctx,
        _rent(ctx, f).where(f.c.oldest_due.is_not(None)),
        kind="rent_overdue",
        today=today,
        due=f.c.oldest_due,
        at=Tenancy.created_at,
        id_=Tenancy.id,
        columns={"owed": rent_repo.arrears_of(f)},
        words=lambda r: (
            f"Rent overdue: {money(int(r.owed))}",
            f"/tenancies/{r.id}/rent",
            "Open rent",
        ),
    )


async def _my_rent(ctx: Ctx, today: date) -> Found:
    """The oldest rent day of the caller's own tenancy that is not covered yet."""
    if ctx.role_key != "tenant" or not ctx.has("rent.view"):
        return NOTHING
    f = rent_repo.figures(today)
    due = func.coalesce(f.c.oldest_due, f.c.next_due)
    late = f.c.oldest_due.is_not(None)
    on_it = select(TenancyTenant.tenancy_id).where(TenancyTenant.user_id == ctx.user_id)
    return await _find(
        ctx,
        _rent(ctx, f).where(Tenancy.id.in_(on_it), due.is_not(None)),
        kind="rent_due",
        today=today,
        due=due,
        at=Tenancy.created_at,
        id_=Tenancy.id,
        columns={"owed": case((late, rent_repo.arrears_of(f)), else_=f.c.next_due_pence)},
        words=lambda r: (
            f"Rent not recorded as received: {money(int(r.owed))}"
            if r.due < today
            else f"Next rent due: {money(int(r.owed))}",
            f"/tenancies/{r.id}/rent",
            "View rent",
        ),
    )


# ---- Inspections ----------------------------------------------------------------------------


def _inspections(ctx: Ctx) -> Select[Any]:
    stmt = (
        select()
        .select_from(Inspection)
        .join(Property, Property.id == Inspection.property_id)
        .where(Inspection.purged_at.is_(None))
    )
    return filter_visible(stmt, Inspection.id, ctx, "inspection")


async def _visits(ctx: Ctx, today: date) -> Found:
    if not ctx.has("inspections.manage"):
        return NOTHING

    def words(r: Row) -> tuple[str, str, str]:
        reference = format_reference("inspection", r.number)
        if r.due < today:
            return f"Record what happened at {reference}", f"/inspections/{r.id}", "Record outcome"
        return f"Inspection {reference} is today", f"/inspections/{r.id}", "Open inspection"

    return await _find(
        ctx,
        _inspections(ctx).where(Inspection.status == "scheduled", Inspection.planned_on <= today),
        kind="inspection_visit",
        today=today,
        due=Inspection.planned_on,
        at=Inspection.created_at,
        id_=Inspection.id,
        columns={"number": Inspection.reference_no},
        words=words,
    )


async def _proposals(ctx: Ctx, today: date) -> Found:
    if ctx.role_key != "tenant" or not ctx.has("inspections.respond"):
        return NOTHING
    stmt = _inspections(ctx).join(Tenancy, Tenancy.id == Inspection.tenancy_id)
    return await _find(
        ctx,
        stmt.where(awaiting_my_reply(ctx, today), Tenancy.status == "active"),
        kind="inspection_reply",
        today=today,
        due=Inspection.planned_on,
        at=Inspection.created_at,
        id_=Inspection.id,
        words=lambda r: ("Reply to a proposed visit", f"/inspections/{r.id}", "Reply"),
    )


async def _reports(ctx: Ctx, today: date) -> Found:
    if ctx.role_key != "tenant" or not ctx.has("inspections.respond"):
        return NOTHING
    stmt = _inspections(ctx).join(Tenancy, Tenancy.id == Inspection.tenancy_id)
    return await _find(
        ctx,
        bucket_filter(ctx, stmt, "awaiting_acknowledgement", today).where(
            Tenancy.status == "active"
        ),
        kind="report_acknowledgement",
        today=today,
        due=NO_DATE,
        at=Inspection.last_activity_at,
        id_=Inspection.id,
        words=lambda r: ("Read and acknowledge a report", f"/inspections/{r.id}", "Read report"),
    )


SOURCES: tuple[Callable[[Ctx, date], Awaitable[Found]], ...] = (
    _checks,
    _decisions,
    _viewing_requests,
    _issues,
    _complaints,
    _managed_agreements,
    _approvals,
    _signatures,
    _arrears,
    _my_rent,
    _visits,
    _proposals,
    _reports,
)


async def home_tasks(ctx: Ctx) -> HomeTasksOut:
    today = london_today()
    # One after another: they share the request's database session.
    found = [await source(ctx, today) for source in SOURCES]
    tasks = sorted((t for f in found for t in f.tasks), key=lambda t: t[0])
    items = [task for _, task in tasks[:MAX_TASKS]]
    return HomeTasksOut(items=items, more=sum(f.total for f in found) - len(items))
