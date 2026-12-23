"""Landlord statements (spec 6c, 6.2), worked out when opened and never saved: for one
landlord and a period of up to 24 months, each property they are linked to now with the rent
received, the deductions and the net. Reversed payments and deductions are listed, marked and
left out of every total. A property with several landlords appears in full on each one's
statement, marked as shared; no ownership shares are recorded.

The managing side may open any landlord's statement; a landlord only their own (anything else
is 404, as for another workspace's record). Lines carry the receipt number, the method and the
lead tenant's name, never a payment reference or a note."""

from dataclasses import dataclass
from datetime import UTC, date, datetime
from uuid import UUID

from fastapi.exceptions import RequestValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import aliased

from app.access.models import User
from app.access.shown import shown_name
from app.auth.deps import Ctx
from app.cases.counters import format_reference
from app.core.display import display_name
from app.core.errors import NotFound
from app.properties.address import property_address_expr
from app.properties.models import Property, PropertyLandlord
from app.properties.repository import lead_tenant_name_expr
from app.rent import deductions
from app.rent import repository as repo
from app.rent.models import MAX_EXPORT_ROWS, MAX_STATEMENT_MONTHS, RentEntry
from app.rent.schedule import nth_due
from app.rent.schemas import (
    StatementLandlordOut,
    StatementOut,
    StatementPaymentOut,
    StatementPropertyOut,
)
from app.tenancies.models import Tenancy

LANDLORD_NOT_FOUND = "landlord not found"
END_AFTER_TODAY = "Choose an end date on or before today"
START_AFTER_END = "The start date must be on or before the end date"
TOO_LONG = "Choose a period of up to 24 months"


MAX_LINES = MAX_EXPORT_ROWS  # read at call time, so a test can lower it
TOO_MANY_LINES = "This statement has more than 50,000 lines. Choose a shorter period."


def query_invalid(field: str, message: str, value: object) -> RequestValidationError:
    """A 422 pointing at a query parameter (statements and exports take their period there)."""
    return RequestValidationError(
        [{"type": "value_error", "loc": ("query", field), "msg": message, "input": value}]
    )


def period(from_: date | None, to: date | None, today: date) -> tuple[date, date]:
    """D11: by default the first of the end date's month to today; the end not after today, the
    start not after the end, and the end before the same day 24 months after the start (month
    ends as in the rent schedule)."""
    end = to or today
    start = from_ or end.replace(day=1)
    if end > today:
        raise query_invalid("to", END_AFTER_TODAY, end.isoformat())
    if start > end:
        raise query_invalid("from", START_AFTER_END, start.isoformat())
    if end >= nth_due(start, "monthly", MAX_STATEMENT_MONTHS):
        raise query_invalid("to", TOO_LONG, end.isoformat())
    return start, end


async def landlords(ctx: Ctx) -> list[StatementLandlordOut]:
    """Everyone linked to a property of the workspace (row-level security) for the managing
    side; only the caller for a landlord."""
    # The name this workspace may read (spec 12, D47): the typed one until they accept.
    name = shown_name(PropertyLandlord.agency_id, PropertyLandlord.user_id)
    stmt = (
        select(
            PropertyLandlord.user_id,
            name,
            User.erased_at.is_not(None),
            func.count(PropertyLandlord.property_id),
        )
        .join(User, User.id == PropertyLandlord.user_id)
        .group_by(PropertyLandlord.user_id, PropertyLandlord.agency_id, User.erased_at)
        .order_by(name, PropertyLandlord.user_id)
    )
    if not ctx.has("rent.manage"):
        stmt = stmt.where(PropertyLandlord.user_id == ctx.user_id)
    return [
        StatementLandlordOut(user_id=r[0], name=display_name(r[1], erased=r[2]), properties=r[3])
        for r in await ctx.db.execute(stmt)
    ]


@dataclass(frozen=True)
class _Property:
    id: UUID
    address: str
    shared: bool


async def landlord_properties(ctx: Ctx, landlord_id: UUID) -> list[_Property]:
    """The landlord's properties in this workspace, by address; 404 when the caller may not
    name this landlord or the person is linked to none."""
    if not ctx.has("rent.manage") and landlord_id != ctx.user_id:
        raise NotFound(LANDLORD_NOT_FOUND)
    others = aliased(PropertyLandlord)
    landlords_of = (
        select(func.count()).select_from(others).where(others.property_id == Property.id)
    ).scalar_subquery()
    address = property_address_expr()
    rows = await ctx.db.execute(
        select(Property.id, address, landlords_of > 1)
        .join(PropertyLandlord, PropertyLandlord.property_id == Property.id)
        .where(PropertyLandlord.user_id == landlord_id)
        .order_by(address, Property.id)
    )
    found = [_Property(*r) for r in rows]
    if not found:
        raise NotFound(LANDLORD_NOT_FOUND)
    return found


async def _payments(
    ctx: Ctx, property_ids: list[UUID], start: date, end: date, limit: int
) -> dict[UUID, list[StatementPaymentOut]]:
    rows = await ctx.db.execute(
        select(
            Tenancy.property_id,
            RentEntry.id,
            RentEntry.tenancy_id,
            RentEntry.effective_on,
            RentEntry.receipt_number,
            RentEntry.method,
            lead_tenant_name_expr(Tenancy.id),
            RentEntry.amount_pence,
            RentEntry.reversed_at.is_not(None),
        )
        .join(Tenancy, Tenancy.id == RentEntry.tenancy_id)
        .where(
            RentEntry.kind == "payment",
            Tenancy.property_id.in_(property_ids),
            RentEntry.effective_on >= start,
            RentEntry.effective_on <= end,
        )
        .order_by(RentEntry.effective_on, RentEntry.created_at, RentEntry.id)
        .limit(limit)
    )
    out: dict[UUID, list[StatementPaymentOut]] = {}
    for r in rows:
        out.setdefault(r[0], []).append(
            StatementPaymentOut(
                id=r[1],
                tenancy_id=r[2],
                received_on=r[3],
                receipt_number=format_reference("receipt", r[4]),
                method=r[5],
                lead_tenant_name=r[6],
                amount_pence=r[7],
                reversed=r[8],
            )
        )
    return out


async def build(
    ctx: Ctx,
    landlord_id: UUID,
    start: date,
    end: date,
    *,
    max_lines: int | None = None,
    too_many: str = TOO_MANY_LINES,
) -> StatementOut:
    """The statement; one that would list more than `max_lines` payments and deductions
    together (default `MAX_LINES`) is refused with `too_many`, after reading at most one line
    more than the cap."""
    cap = MAX_LINES if max_lines is None else max_lines
    props = await landlord_properties(ctx, landlord_id)
    ids = [p.id for p in props]
    payments = await _payments(ctx, ids, start, end, cap + 1)
    paid_lines = sum(len(v) for v in payments.values())
    if paid_lines > cap:
        raise query_invalid("to", too_many, paid_lines)
    taken = await deductions.rows_for(ctx.db, ids, start, end, limit=cap + 1 - paid_lines)
    if paid_lines + len(taken) > cap:
        raise query_invalid("to", too_many, paid_lines + len(taken))
    names = await repo.user_names(ctx.db, deductions.people(taken) | {landlord_id})
    out_props = []
    for p in props:
        paid = payments.get(p.id, [])
        mine = [deductions.to_out(ctx, d, names) for d in taken if d.property_id == p.id]
        received = sum(x.amount_pence for x in paid if not x.reversed)
        deducted = sum(x.amount_pence for x in mine if not x.reversed)
        out_props.append(
            StatementPropertyOut(
                property_id=p.id,
                address=p.address,
                shared=p.shared,
                payments=paid,
                deductions=mine,
                received_pence=received,
                deductions_pence=deducted,
                net_pence=received - deducted,
            )
        )
    received_all = sum(p.received_pence for p in out_props)
    deducted_all = sum(p.deductions_pence for p in out_props)
    return StatementOut(
        landlord_id=landlord_id,
        landlord_name=names.get(landlord_id, ""),
        workspace_name=ctx.agency_name,
        period_from=start,
        period_to=end,
        produced_at=datetime.now(UTC),
        properties=out_props,
        received_pence=received_all,
        deductions_pence=deducted_all,
        net_pence=received_all - deducted_all,
        can_add_deduction=ctx.has("rent.manage"),
    )
