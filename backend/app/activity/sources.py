"""One SELECT per source of activity (spec section 3), all with the same labelled columns.

Each source carries its own visibility clause (spec D2, D6): the resolver rule of the record it
comes from. Workspace isolation is row-level security underneath. Purged rows are left out, so
the feed never outlives its sources (D9).
"""

from collections.abc import Callable
from datetime import timedelta
from typing import Any

from sqlalchemy import (
    BigInteger,
    ColumnElement,
    Date,
    DateTime,
    Integer,
    Select,
    Text,
    and_,
    case,
    cast,
    func,
    literal,
    null,
    or_,
    select,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import aliased

from app.access.resources import visible_ids
from app.agreements.models import Agreement, AgreementEvent
from app.auth.deps import Ctx
from app.inspections.models import Inspection, InspectionUpdate
from app.inspections.resolver import landlord_of, proposed, tenant_of
from app.issues.models import Issue, IssueUpdate
from app.move_out.models import END_CHANGED, NOTICE_RENEWED, MoveOut, TenancyNotice
from app.rent.models import RentEntry, TenancyDeposit
from app.tenancies.models import Tenancy

COLUMNS = (
    "id",
    "occurred_at",
    "category",
    "kind",
    "property_id",
    "tenancy_id",
    "ref_no",
    "amount_pence",
    "on_date",
    "status",
    "link_kind",
    "link_id",
)
INSPECTION_KINDS = (
    "requested",
    "scheduled",
    "rescheduled",
    "cancelled",
    "missed",
    "published",
    "shared",
)
# The steps every viewer of the agreement sees, plus a signed copy coming in (a tenant's or
# another party's), which the feed shows to all of them as one nameless line (spec D20).
AGREEMENT_ACTIONS = (
    "upload_unsigned",
    "release",
    "upload_signed",
    "upload_other_signature",
    "complete",
    "cancel",
)
# A source's view permission (spec D2).
PERMISSIONS = {
    "tenancy": "tenancies.view",
    "rent": "rent.view",
    "move_out": "move_out.view",
    "issues": "issues.view",
    "inspections": "inspections.view",
    "agreements": "agreements.view",
}


def _id(prefix: str, row_id: Any, step: str = "") -> ColumnElement[str]:
    parts: list[Any] = [prefix + ":", cast(row_id, Text)]
    if step:
        parts.append(":" + step)
    return func.concat(*parts)


def _row(
    *,
    id_: ColumnElement[str],
    at: Any,
    category: str,
    kind: Any,
    property_id: Any,
    tenancy_id: Any = None,
    ref_no: Any = None,
    amount: Any = None,
    on_date: Any = None,
    status: Any = None,
    link_kind: str,
    link_id: Any,
) -> list[ColumnElement[Any]]:
    """The shared columns, typed so every SELECT of the union lines up."""
    kind_col = literal(kind, Text) if isinstance(kind, str) else cast(kind, Text)
    values: list[ColumnElement[Any]] = [
        cast(id_, Text),
        cast(at, DateTime(timezone=True)),
        literal(category, Text),
        kind_col,
        cast(property_id, PG_UUID(as_uuid=True)),
        cast(tenancy_id if tenancy_id is not None else null(), PG_UUID(as_uuid=True)),
        cast(ref_no if ref_no is not None else null(), Integer),
        cast(amount if amount is not None else null(), BigInteger),
        cast(on_date if on_date is not None else null(), Date),
        cast(status if status is not None else null(), Text),
        literal(link_kind, Text),
        cast(link_id, PG_UUID(as_uuid=True)),
    ]
    return [v.label(name) for v, name in zip(values, COLUMNS, strict=True)]


def _visible(column: Any, ctx: Ctx, kind: str) -> ColumnElement[bool]:
    ids = visible_ids(ctx, kind)
    return literal(True) if ids is None else column.in_(ids)


def _noon(day: Any) -> ColumnElement[Any]:
    """A date-only fact placed at noon London time on that day (spec D8)."""
    return func.timezone("Europe/London", cast(day, DateTime) + literal(timedelta(hours=12)))


def tenancy_sources(ctx: Ctx) -> list[Select[Any]]:
    seen = _visible(Tenancy.id, ctx, "tenancy")

    def one(kind: str, at: Any, where: ColumnElement[bool], on: Any = None) -> Select[Any]:
        cols = _row(
            id_=_id("tenancy", Tenancy.id, kind),
            at=at,
            category="tenancy",
            kind=kind,
            property_id=Tenancy.property_id,
            tenancy_id=Tenancy.id,
            on_date=on,
            link_kind="tenancy",
            link_id=Tenancy.id,
        )
        return select(*cols).where(seen, where)

    return [
        one("created", Tenancy.created_at, literal(True), Tenancy.start_date),
        one(
            "activated", Tenancy.activated_at, Tenancy.activated_at.is_not(None), Tenancy.start_date
        ),
        one("cancelled", Tenancy.cancelled_at, Tenancy.cancelled_at.is_not(None)),
        one(
            "ended",
            _noon(Tenancy.ended_on),
            and_(Tenancy.status == "ended", Tenancy.ended_on.is_not(None)),
            Tenancy.ended_on,
        ),
        one("archived", Tenancy.archived_at, Tenancy.archived_at.is_not(None)),
    ]


def rent_sources(ctx: Ctx) -> list[Select[Any]]:
    def payment(kind: str, at: Any, where: ColumnElement[bool]) -> Select[Any]:
        cols = _row(
            id_=_id("rent", RentEntry.id, kind),
            at=at,
            category="rent",
            kind=kind,
            property_id=Tenancy.property_id,
            tenancy_id=Tenancy.id,
            amount=RentEntry.amount_pence,
            link_kind="rent",
            link_id=Tenancy.id,
        )
        return (
            select(*cols)
            .join(Tenancy, Tenancy.id == RentEntry.tenancy_id)
            .where(
                _visible(Tenancy.id, ctx, "tenancy"),
                RentEntry.kind == "payment",
                RentEntry.purged_at.is_(None),
                where,
            )
        )

    deposit_cols = _row(
        id_=_id("deposit", TenancyDeposit.id),
        at=TenancyDeposit.created_at,
        category="rent",
        # A renewal's deposit is a copy of the earlier tenancy's record: carried over, not
        # recorded (the row's own marker, set only by the renewal activation).
        kind=case(
            (TenancyDeposit.carried_from_tenancy_id.is_not(None), "deposit_carried"),
            else_="deposit",
        ),
        property_id=Tenancy.property_id,
        tenancy_id=Tenancy.id,
        # The Deposit card is on the tenancy page (My tenancy for a tenant), not the rent page.
        link_kind="tenancy",
        link_id=Tenancy.id,
    )
    deposit = (
        select(*deposit_cols)
        .join(Tenancy, Tenancy.id == TenancyDeposit.tenancy_id)
        .where(_visible(Tenancy.id, ctx, "tenancy"), TenancyDeposit.purged_at.is_(None))
    )
    return [
        payment("payment", RentEntry.created_at, literal(True)),
        payment("payment_reversed", RentEntry.reversed_at, RentEntry.reversed_at.is_not(None)),
        deposit,
    ]


def move_out_sources(ctx: Ctx) -> list[Select[Any]]:
    seen = _visible(Tenancy.id, ctx, "tenancy")

    renewal = aliased(Tenancy)
    renewed_at = (
        select(func.max(renewal.activated_at))
        .where(renewal.renews_tenancy_id == Tenancy.id)
        .scalar_subquery()
    )

    def notice(kind: Any, at: Any, where: ColumnElement[bool], step: str) -> Select[Any]:
        cols = _row(
            id_=_id("notice", TenancyNotice.id, step),
            at=at,
            category="move_out",
            kind=kind,
            property_id=Tenancy.property_id,
            tenancy_id=Tenancy.id,
            on_date=TenancyNotice.last_day,
            status=TenancyNotice.given_by,
            link_kind="tenancy",
            link_id=Tenancy.id,
        )
        return (
            select(*cols)
            .join(Tenancy, Tenancy.id == TenancyNotice.tenancy_id)
            .where(seen, TenancyNotice.purged_at.is_(None), where)
        )

    move_cols = _row(
        id_=_id("move_out", MoveOut.id),
        at=MoveOut.created_at,
        category="move_out",
        kind="move_out",
        property_id=Tenancy.property_id,
        tenancy_id=Tenancy.id,
        link_kind="tenancy",
        link_id=Tenancy.id,
    )
    move = (
        select(*move_cols)
        .join(Tenancy, Tenancy.id == MoveOut.tenancy_id)
        .where(seen, MoveOut.purged_at.is_(None))
    )
    return [
        notice("notice", TenancyNotice.recorded_at, literal(True), "notice"),
        # Withdrawn, or no longer applying because a renewal ended the tenancy (spec 9, D34).
        # A renewal activated before that rule left its notice live: it reads the same, on the
        # day the renewal was activated.
        notice(
            case(
                (TenancyNotice.withdrawn_at.is_(None), "notice_renewed"),
                (TenancyNotice.withdrawal_reason == NOTICE_RENEWED, "notice_renewed"),
                (TenancyNotice.withdrawal_reason == END_CHANGED, "notice_replaced"),
                else_="notice_withdrawn",
            ),
            func.coalesce(TenancyNotice.withdrawn_at, renewed_at, TenancyNotice.recorded_at),
            or_(TenancyNotice.withdrawn_at.is_not(None), Tenancy.end_reason == "renewed"),
            "notice_withdrawn",
        ),
        move,
    ]


def issue_sources(ctx: Ctx) -> list[Select[Any]]:
    kind = func.coalesce(func.nullif(IssueUpdate.kind, "status_change"), literal("status", Text))
    cols = _row(
        id_=_id("issue", IssueUpdate.id),
        at=IssueUpdate.created_at,
        category="issues",
        kind=kind,
        property_id=Issue.property_id,
        tenancy_id=Issue.tenancy_id,
        ref_no=Issue.reference_no,
        status=IssueUpdate.to_status,
        link_kind="issue",
        link_id=Issue.id,
    )
    return [
        select(*cols)
        .join(Issue, Issue.id == IssueUpdate.issue_id)
        .where(
            _visible(Issue.id, ctx, "issue"),
            Issue.purged_at.is_(None),
            IssueUpdate.kind.in_(("reported", "status_change")),
        )
    ]


def _inspection_visible(ctx: Ctx) -> ColumnElement[bool]:
    """Spec D6: the managing side and landlords see every kind; tenants only `everyone` kinds,
    once a visit was proposed (the inspection resolver's tenant level)."""
    if ctx.has("inspections.manage"):
        return literal(True)
    return or_(
        Inspection.property_id.in_(landlord_of(ctx)),
        and_(
            Inspection.tenancy_id.in_(tenant_of(ctx)),
            proposed(),
            InspectionUpdate.visibility == "everyone",
        ),
    )


def inspection_sources(ctx: Ctx) -> list[Select[Any]]:
    cols = _row(
        id_=_id("inspection", InspectionUpdate.id),
        at=InspectionUpdate.created_at,
        category="inspections",
        kind=InspectionUpdate.kind,
        property_id=Inspection.property_id,
        tenancy_id=Inspection.tenancy_id,
        ref_no=Inspection.reference_no,
        on_date=InspectionUpdate.planned_on,
        link_kind="inspection",
        link_id=Inspection.id,
    )
    return [
        select(*cols)
        .join(Inspection, Inspection.id == InspectionUpdate.inspection_id)
        .where(
            _inspection_visible(ctx),
            Inspection.purged_at.is_(None),
            InspectionUpdate.kind.in_(INSPECTION_KINDS),
        )
    ]


def agreement_sources(ctx: Ctx) -> list[Select[Any]]:
    cols = _row(
        id_=_id("agreement", AgreementEvent.id),
        at=AgreementEvent.created_at,
        category="agreements",
        kind=AgreementEvent.action,
        property_id=Tenancy.property_id,
        tenancy_id=Tenancy.id,
        link_kind="agreement",
        link_id=Agreement.id,
    )
    return [
        select(*cols)
        .join(Agreement, Agreement.id == AgreementEvent.agreement_id)
        .join(Tenancy, Tenancy.id == Agreement.tenancy_id)
        .where(
            _visible(Agreement.id, ctx, "agreement"),
            AgreementEvent.action.in_(AGREEMENT_ACTIONS),
        )
    ]


SOURCES: dict[str, Callable[[Ctx], list[Select[Any]]]] = {
    "tenancy": tenancy_sources,
    "rent": rent_sources,
    "move_out": move_out_sources,
    "issues": issue_sources,
    "inspections": inspection_sources,
    "agreements": agreement_sources,
}


def selects_for(ctx: Ctx, category: str | None) -> list[Select[Any]]:
    """Every source the caller may read (their view permission), narrowed to one category."""
    out: list[Select[Any]] = []
    for name, build in SOURCES.items():
        if category not in (None, name) or not ctx.has(PERMISSIONS[name]):
            continue
        out.extend(build(ctx))
    return out
