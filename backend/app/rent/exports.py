"""CSV exports (spec 6c, 6.3): charges, payments, arrears on a date and the lines of a landlord
statement, limited to what the caller can already see (the whole workspace for the managing
side, their own properties for a landlord). UTF-8 with a byte order mark, CRLF line ends, ISO
dates, pounds with two decimals and no symbol. A text cell that a spreadsheet would treat as a
formula is prefixed with an apostrophe; numbers and dates the server writes are not text cells.
Each export is audited with its kind, row count, period and filter, never a cell's content."""

import csv
import io
from datetime import date
from typing import Any
from uuid import UUID

from sqlalchemy import BigInteger, ColumnElement, Select, and_, case, cast, func, select

from app.access.resources import require_resource, visible_ids
from app.access.service import audit
from app.auth.deps import Ctx
from app.cases.counters import format_reference
from app.core.errors import NotFound
from app.properties.address import property_address_expr
from app.properties.models import Property
from app.properties.repository import lead_tenant_name_expr
from app.rent import statements
from app.rent.deductions import CATEGORY_LABELS
from app.rent.models import CREDIT_KINDS, DEBIT_KINDS, MAX_EXPORT_ROWS, RentEntry
from app.tenancies.models import Tenancy
from app.viewings.rules import london_today

MAX_ROWS = MAX_EXPORT_ROWS  # read at call time, so a test can lower it
TOO_MANY_ROWS = "This export has more than 50,000 rows. Choose a shorter period."
ON_AFTER_TODAY = "Choose a date on or before today"
PROPERTY_NOT_FOUND = "property not found"
FORMULA_START = ("=", "+", "-", "@", "\t", "\r")
TYPE_LABELS = {
    "charge": "Rent due",
    "opening_owed": "Owed before tracking",
    "debit": "Extra charge",
}
METHOD_LABELS = {
    "bank_transfer": "Bank transfer",
    "standing_order": "Standing order",
    "cash": "Cash",
    "cheque": "Cheque",
    "card": "Card",
    "other": "Other",
}
STATUS_LABELS = {"active": "Active", "ended": "Ended"}


def cell(value: str) -> str:
    """A text cell: prefixed with an apostrophe when a spreadsheet would run it as a formula."""
    return "'" + value if value.startswith(FORMULA_START) else value


def pounds(pence: int) -> str:
    sign = "-" if pence < 0 else ""
    whole, part = divmod(abs(pence), 100)
    return f"{sign}{whole}.{part:02d}"


def yes_no(value: bool) -> str:
    return "Yes" if value else "No"


def to_csv(header: list[str], rows: list[list[str]]) -> bytes:
    """Rows are already formatted (text cells through `cell`)."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(header)
    writer.writerows(rows)
    return ("\ufeff" + buffer.getvalue()).encode("utf-8")


def _check_rows(count: int, field: str) -> None:
    if count > MAX_ROWS:
        raise statements.query_invalid(field, TOO_MANY_ROWS, count)


async def _audit(ctx: Ctx, **metadata: object) -> None:
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action="rent.export",
        outcome="allowed",
        target_type="agency",
        target_id=str(ctx.agency_id),
        metadata={k: v for k, v in metadata.items() if v is not None},
    )


async def _scoped(ctx: Ctx, stmt: Select[Any], property_id: UUID | None) -> Select[Any]:
    """Restrict to the caller's visible properties, and to one when asked (404 otherwise)."""
    if property_id is not None:
        try:
            await require_resource(ctx, "property", property_id)
        except NotFound:
            raise NotFound(PROPERTY_NOT_FOUND) from None
        stmt = stmt.where(Tenancy.property_id == property_id)
    visible = visible_ids(ctx, "property")
    return stmt if visible is None else stmt.where(Tenancy.property_id.in_(visible))


def _base(*columns: Any) -> Select[Any]:
    return (
        select(*columns)
        .select_from(RentEntry)
        .join(Tenancy, Tenancy.id == RentEntry.tenancy_id)
        .join(Property, Property.id == Tenancy.property_id)
    )


async def charges(
    ctx: Ctx, *, from_: date | None, to: date | None, property_id: UUID | None
) -> tuple[bytes, str]:
    start, end = statements.period(from_, to, london_today())
    stmt = _base(
        RentEntry.effective_on,
        property_address_expr(),
        lead_tenant_name_expr(Tenancy.id),
        RentEntry.kind,
        RentEntry.amount_pence,
        RentEntry.reversed_at.is_not(None),
    ).where(
        RentEntry.kind.in_(DEBIT_KINDS),
        RentEntry.effective_on >= start,
        RentEntry.effective_on <= end,
    )
    stmt = (await _scoped(ctx, stmt, property_id)).order_by(
        RentEntry.effective_on, property_address_expr(), RentEntry.created_at, RentEntry.id
    )
    found = (await ctx.db.execute(stmt.limit(MAX_ROWS + 1))).all()
    _check_rows(len(found), "to")
    rows = [
        [
            d.isoformat(),
            cell(address),
            cell(lead or ""),
            TYPE_LABELS[kind],
            pounds(amount),
            yes_no(rev),
        ]
        for d, address, lead, kind, amount, rev in found
    ]
    await _audit(
        ctx,
        kind="charges",
        rows=len(rows),
        **{"from": start.isoformat(), "to": end.isoformat()},
        property_id=str(property_id) if property_id else None,
    )
    header = ["Due date", "Property", "Lead tenant", "Type", "Amount (GBP)", "Reversed"]
    return to_csv(header, rows), f"rent-charges-{start.isoformat()}-to-{end.isoformat()}.csv"


async def payments(
    ctx: Ctx, *, from_: date | None, to: date | None, property_id: UUID | None
) -> tuple[bytes, str]:
    start, end = statements.period(from_, to, london_today())
    stmt = _base(
        RentEntry.effective_on,
        RentEntry.receipt_number,
        property_address_expr(),
        lead_tenant_name_expr(Tenancy.id),
        RentEntry.method,
        RentEntry.reference,
        RentEntry.amount_pence,
        RentEntry.reversed_at.is_not(None),
    ).where(
        RentEntry.kind == "payment",
        RentEntry.effective_on >= start,
        RentEntry.effective_on <= end,
    )
    stmt = (await _scoped(ctx, stmt, property_id)).order_by(
        RentEntry.effective_on, RentEntry.receipt_number
    )
    found = (await ctx.db.execute(stmt.limit(MAX_ROWS + 1))).all()
    _check_rows(len(found), "to")
    rows = [
        [
            d.isoformat(),
            format_reference("receipt", number),
            cell(address),
            cell(lead or ""),
            METHOD_LABELS.get(method or "", ""),
            cell(reference),
            pounds(amount),
            yes_no(rev),
        ]
        for d, number, address, lead, method, reference, amount, rev in found
    ]
    await _audit(
        ctx,
        kind="payments",
        rows=len(rows),
        **{"from": start.isoformat(), "to": end.isoformat()},
        property_id=str(property_id) if property_id else None,
    )
    header = [
        "Date received",
        "Receipt",
        "Property",
        "Lead tenant",
        "Method",
        "Reference",
        "Amount (GBP)",
        "Reversed",
    ]
    return to_csv(header, rows), f"rent-payments-{start.isoformat()}-to-{end.isoformat()}.csv"


async def arrears(ctx: Ctx, *, on: date | None, property_id: UUID | None) -> tuple[bytes, str]:
    """Per tracked tenancy with arrears on `on`: live charges and extra charges due before that
    date, minus live payments and credits dated on or before it (D15)."""
    today = london_today()
    day = on or today
    if day > today:
        raise statements.query_invalid("on", ON_AFTER_TODAY, day.isoformat())

    def amount_sum(condition: ColumnElement[bool]) -> ColumnElement[int]:
        return cast(func.sum(case((condition, RentEntry.amount_pence), else_=0)), BigInteger)

    due = amount_sum(and_(RentEntry.kind.in_(DEBIT_KINDS), RentEntry.effective_on < day))
    paid = amount_sum(and_(RentEntry.kind.in_(CREDIT_KINDS), RentEntry.effective_on <= day))
    owed = due - paid
    stmt = (
        _base(property_address_expr(), lead_tenant_name_expr(Tenancy.id), Tenancy.status, owed)
        .where(RentEntry.reversed_at.is_(None))
        .group_by(Tenancy.id, Property.id)
        .having(owed > 0)
    )
    stmt = (await _scoped(ctx, stmt, property_id)).order_by(property_address_expr(), Tenancy.id)
    found = (await ctx.db.execute(stmt.limit(MAX_ROWS + 1))).all()
    _check_rows(len(found), "on")
    rows = [
        [cell(address), cell(lead or ""), STATUS_LABELS.get(status, status), pounds(int(amount))]
        for address, lead, status, amount in found
    ]
    await _audit(
        ctx,
        kind="arrears",
        rows=len(rows),
        on=day.isoformat(),
        property_id=str(property_id) if property_id else None,
    )
    header = ["Property", "Lead tenant", "Tenancy status", f"Arrears on {day.isoformat()} (GBP)"]
    return to_csv(header, rows), f"rent-arrears-{day.isoformat()}.csv"


async def statement(
    ctx: Ctx, landlord_id: UUID, *, from_: date | None, to: date | None
) -> tuple[bytes, str]:
    """The statement's lines, then per property and overall the totals (reversed lines are
    listed with "In totals: No")."""
    start, end = statements.period(from_, to, london_today())
    s = await statements.build(
        ctx, landlord_id, start, end, max_lines=MAX_ROWS, too_many=TOO_MANY_ROWS
    )
    lines = sum(len(p.payments) + len(p.deductions) for p in s.properties)
    rows: list[list[str]] = []
    for p in s.properties:
        address, shared = cell(p.address), yes_no(p.shared)
        for pay in p.payments:
            details = ", ".join(
                x
                for x in (pay.receipt_number, METHOD_LABELS[pay.method], pay.lead_tenant_name or "")
                if x
            )
            rows.append(
                [
                    address,
                    shared,
                    "Rent received",
                    pay.received_on.isoformat(),
                    cell(details),
                    pounds(pay.amount_pence),
                    yes_no(pay.reversed),
                    yes_no(not pay.reversed),
                ]
            )
        for d in p.deductions:
            label = CATEGORY_LABELS[d.category]
            details = f"{label}: {d.description}" if d.description else label
            rows.append(
                [
                    address,
                    shared,
                    "Deduction",
                    d.dated_on.isoformat(),
                    cell(details),
                    pounds(d.amount_pence),
                    yes_no(d.reversed),
                    yes_no(not d.reversed),
                ]
            )
        for label, amount in (
            ("Total received", p.received_pence),
            ("Total deductions", p.deductions_pence),
            ("Net", p.net_pence),
        ):
            rows.append([address, shared, label, "", "", pounds(amount), "", ""])
    for label, amount in (
        ("Total received, all properties", s.received_pence),
        ("Total deductions, all properties", s.deductions_pence),
        ("Net, all properties", s.net_pence),
    ):
        rows.append(["", "", label, "", "", pounds(amount), "", ""])
    await _audit(
        ctx,
        kind="statement",
        rows=lines,
        **{"from": start.isoformat(), "to": end.isoformat()},
        landlord_id=str(landlord_id),
    )
    header = [
        "Property",
        "Shared with other landlords",
        "Line",
        "Date",
        "Details",
        "Amount (GBP)",
        "Reversed",
        "In totals",
    ]
    return to_csv(header, rows), f"landlord-statement-{start.isoformat()}-to-{end.isoformat()}.csv"
