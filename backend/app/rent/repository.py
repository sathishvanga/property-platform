from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    ColumnElement,
    Select,
    Subquery,
    and_,
    case,
    cast,
    func,
    insert,
    literal,
    or_,
    select,
    tuple_,
    update,
)
from sqlalchemy.dialects.postgresql import ARRAY, aggregate_order_by
from sqlalchemy.ext.asyncio import AsyncSession

from app.access.models import User
from app.access.shown import scoped_agency, shown_name
from app.core.display import display_name
from app.properties.address import property_address_expr
from app.properties.models import Property
from app.properties.repository import lead_tenant_name_expr
from app.rent.models import CREDIT_KINDS, DEBIT_KINDS, OPENING_KINDS, RentAccount, RentEntry
from app.tenancies.models import Tenancy


@dataclass(frozen=True)
class TenancyFacts:
    id: UUID
    property_id: UUID
    status: str
    start_date: date
    ended_on: date | None
    rent_pence: int
    rent_frequency: str
    archived: bool  # spec 9, D16: read-only


async def tenancy_facts(
    db: AsyncSession, tenancy_id: UUID, *, lock: Literal["share", "update"] | None = None
) -> TenancyFacts | None:
    stmt = select(
        Tenancy.id,
        Tenancy.property_id,
        Tenancy.status,
        Tenancy.start_date,
        Tenancy.ended_on,
        Tenancy.rent_pence,
        Tenancy.rent_frequency,
        Tenancy.archived_at.is_not(None),
    ).where(Tenancy.id == tenancy_id)
    if lock is not None:
        stmt = stmt.with_for_update(read=lock == "share")
    row = (await db.execute(stmt)).one_or_none()
    return TenancyFacts(*row) if row else None


async def lock_property(db: AsyncSession, property_id: UUID) -> None:
    """The first lock of every rent write (lock order: property, tenancy, rent account)."""
    await db.execute(
        select(Property.id).where(Property.id == property_id).with_for_update(read=True)
    )


@dataclass(frozen=True)
class AccountRow:
    tenancy_id: UUID
    first_due_on: date
    charged_through: date | None
    purged: bool
    reminders_paused: bool
    reminders_pause_note: str


async def get_account(
    db: AsyncSession, tenancy_id: UUID, *, for_update: bool = False
) -> AccountRow | None:
    stmt = select(
        RentAccount.tenancy_id,
        RentAccount.first_due_on,
        RentAccount.charged_through,
        RentAccount.purged_at.is_not(None),
        RentAccount.reminders_paused_at.is_not(None),
        RentAccount.reminders_pause_note,
    ).where(RentAccount.tenancy_id == tenancy_id)
    if for_update:
        stmt = stmt.with_for_update()
    row = (await db.execute(stmt)).one_or_none()
    return AccountRow(*row) if row else None


async def insert_account(
    db: AsyncSession, *, agency_id: UUID, tenancy_id: UUID, first_due_on: date, actor: UUID
) -> None:
    await db.execute(
        insert(RentAccount).values(
            agency_id=agency_id, tenancy_id=tenancy_id, first_due_on=first_due_on, created_by=actor
        )
    )


async def restart_account(db: AsyncSession, tenancy_id: UUID, first_due_on: date) -> None:
    """A changed setup: charges start again from the new first due date."""
    await db.execute(
        update(RentAccount)
        .where(RentAccount.tenancy_id == tenancy_id)
        .values(first_due_on=first_due_on, charged_through=None, updated_at=func.now())
    )


async def ever_paid(db: AsyncSession, tenancy_id: UUID) -> bool:
    """Whether a payment was ever recorded, reversed ones included (the setup is then fixed)."""
    found = await db.execute(
        select(RentEntry.id)
        .where(RentEntry.tenancy_id == tenancy_id, RentEntry.kind == "payment")
        .limit(1)
    )
    return found.first() is not None


async def key_used(db: AsyncSession, tenancy_id: UUID, request_key: UUID) -> bool:
    found = await db.execute(
        select(RentEntry.id).where(
            RentEntry.tenancy_id == tenancy_id, RentEntry.request_key == request_key
        )
    )
    return found.first() is not None


@dataclass(frozen=True)
class EntryRow:
    id: UUID
    tenancy_id: UUID
    kind: str
    amount_pence: int
    effective_on: date
    method: str | None
    reference: str
    note: str
    receipt_number: int | None
    created_by: UUID | None
    created_at: datetime
    reversed_at: datetime | None
    reversed_by: UUID | None
    reversal_reason: str
    purged_at: datetime | None


_ENTRY_COLUMNS = (
    RentEntry.id,
    RentEntry.tenancy_id,
    RentEntry.kind,
    RentEntry.amount_pence,
    RentEntry.effective_on,
    RentEntry.method,
    RentEntry.reference,
    RentEntry.note,
    RentEntry.receipt_number,
    RentEntry.created_by,
    RentEntry.created_at,
    RentEntry.reversed_at,
    RentEntry.reversed_by,
    RentEntry.reversal_reason,
    RentEntry.purged_at,
)


async def entries(db: AsyncSession, tenancy_id: UUID) -> list[EntryRow]:
    """Every entry of the tenancy, reversed ones included, oldest first."""
    rows = await db.execute(
        select(*_ENTRY_COLUMNS)
        .where(RentEntry.tenancy_id == tenancy_id)
        .order_by(RentEntry.effective_on, RentEntry.created_at, RentEntry.id)
    )
    return [EntryRow(*r) for r in rows]


async def get_entry(db: AsyncSession, entry_id: UUID) -> EntryRow | None:
    row = (await db.execute(select(*_ENTRY_COLUMNS).where(RentEntry.id == entry_id))).one_or_none()
    return EntryRow(*row) if row else None


async def insert_entry(db: AsyncSession, values: dict[str, Any]) -> UUID:
    entry_id: UUID = (
        await db.execute(insert(RentEntry).values(**values).returning(RentEntry.id))
    ).scalar_one()
    return entry_id


async def reverse_entry(db: AsyncSession, entry_id: UUID, *, actor: UUID, reason: str) -> None:
    await db.execute(
        update(RentEntry)
        .where(RentEntry.id == entry_id)
        .values(reversed_at=func.now(), reversed_by=actor, reversal_reason=reason)
    )


async def reverse_setup(db: AsyncSession, tenancy_id: UUID, *, actor: UUID, reason: str) -> int:
    """A changed setup: the live charges and opening balance go (adjustments stay)."""
    done = await db.execute(
        update(RentEntry)
        .where(
            RentEntry.tenancy_id == tenancy_id,
            RentEntry.kind.in_(("charge", *OPENING_KINDS)),
            RentEntry.reversed_at.is_(None),
        )
        .values(reversed_at=func.now(), reversed_by=actor, reversal_reason=reason)
        .returning(RentEntry.id)
    )
    return len(done.all())


async def user_names(db: AsyncSession, user_ids: set[UUID]) -> dict[UUID, str]:
    """Names as the caller's workspace may read them (spec 12, D47): the account's name for
    anyone who has ever held access here (everyone who acted here has), the typed name for a
    landlord or tenant who has not accepted yet."""
    if not user_ids:
        return {}
    rows = await db.execute(
        select(User.id, shown_name(scoped_agency(), User.id), User.erased_at.is_not(None)).where(
            User.id.in_(user_ids)
        )
    )
    return {r[0]: display_name(r[1], erased=r[2]) for r in rows}


# ---- Lists and totals: the same arithmetic as app.rent.ledger, in SQL ----


def _amount_sum(condition: ColumnElement[bool]) -> ColumnElement[int]:
    return cast(func.sum(case((condition, RentEntry.amount_pence), else_=0)), BigInteger)


def figures(today: date) -> Subquery:
    """Per tracked tenancy: live debits, credits, debits due before today, the oldest day before
    today with money still owed, and the next charge due today or later that still has money
    owed, with that amount. Payments and credits clear
    the oldest debit first, as in app.rent.ledger."""
    debit = case((RentEntry.kind.in_(DEBIT_KINDS), RentEntry.amount_pence), else_=0)
    credit = case((RentEntry.kind.in_(CREDIT_KINDS), RentEntry.amount_pence), else_=0)
    live = (
        select(
            RentEntry.tenancy_id,
            RentEntry.kind,
            RentEntry.amount_pence,
            RentEntry.effective_on,
            # Debits up to and including this one, in the order they are cleared.
            func.sum(debit)
            .over(
                partition_by=RentEntry.tenancy_id,
                order_by=(RentEntry.effective_on, RentEntry.created_at, RentEntry.id),
            )
            .label("debited"),
            func.sum(credit).over(partition_by=RentEntry.tenancy_id).label("credited"),
        )
        .where(RentEntry.reversed_at.is_(None))
        .subquery("live")
    )
    outstanding = cast(
        func.least(live.c.amount_pence, func.greatest(live.c.debited - live.c.credited, 0)),
        BigInteger,
    )
    is_next = and_(live.c.kind == "charge", live.c.effective_on >= today, outstanding > 0)

    is_overdue = and_(live.c.kind.in_(DEBIT_KINDS), live.c.effective_on < today, outstanding > 0)

    def amount_sum(condition: ColumnElement[bool]) -> ColumnElement[int]:
        return cast(func.sum(case((condition, live.c.amount_pence), else_=0)), BigInteger)

    return (
        select(
            live.c.tenancy_id,
            amount_sum(live.c.kind.in_(DEBIT_KINDS)).label("debits"),
            amount_sum(live.c.kind.in_(CREDIT_KINDS)).label("credits"),
            amount_sum(and_(live.c.kind.in_(DEBIT_KINDS), live.c.effective_on < today)).label(
                "due"
            ),
            func.min(case((is_overdue, live.c.effective_on))).label("oldest_due"),
            func.min(case((is_next, live.c.effective_on))).label("next_due"),
            # A due date has at most one live charge, so the first in date order is that one.
            func.array_agg(
                aggregate_order_by(outstanding, live.c.effective_on),  # type: ignore[no-untyped-call]
                type_=ARRAY(BigInteger),
            )
            .filter(is_next)[1]
            .label("next_due_pence"),
        )
        .group_by(live.c.tenancy_id)
        .subquery("figures")
    )


def balance_of(f: Subquery) -> ColumnElement[int]:
    return func.coalesce(f.c.debits, 0) - func.coalesce(f.c.credits, 0)


def arrears_of(f: Subquery) -> ColumnElement[int]:
    return func.greatest(func.coalesce(f.c.due, 0) - func.coalesce(f.c.credits, 0), 0)


@dataclass(frozen=True)
class RentRow:
    id: UUID
    property_id: UUID
    address: str
    lead_tenant_name: str | None
    status: str
    rent_pence: int
    rent_frequency: str
    tracked: bool
    next_due_on: date | None
    next_due_pence: int | None
    balance_pence: int
    arrears_pence: int
    created_at: datetime


async def list_rows(
    db: AsyncSession,
    *,
    visible: Select[tuple[UUID]] | None,
    today: date,
    filter_: str,
    property_id: UUID | None,
    limit: int,
    after: tuple[datetime, UUID] | None,
) -> list[RentRow]:
    """Active tenancies, and ended ones that are tracked, newest tenancy first."""
    f = figures(today)
    tracked = RentAccount.tenancy_id.is_not(None)
    arrears = arrears_of(f)
    stmt = (
        select(
            Tenancy.id,
            Tenancy.property_id,
            property_address_expr(),
            lead_tenant_name_expr(Tenancy.id),
            Tenancy.status,
            Tenancy.rent_pence,
            Tenancy.rent_frequency,
            tracked,
            f.c.next_due,
            f.c.next_due_pence,
            balance_of(f),
            arrears,
            Tenancy.created_at,
        )
        .join(Property, Property.id == Tenancy.property_id)
        .outerjoin(RentAccount, RentAccount.tenancy_id == Tenancy.id)
        .outerjoin(f, f.c.tenancy_id == Tenancy.id)
        .where(or_(Tenancy.status == "active", and_(Tenancy.status == "ended", tracked)))
        .order_by(Tenancy.created_at.desc(), Tenancy.id.desc())
        .limit(limit)
    )
    if visible is not None:
        stmt = stmt.where(Tenancy.id.in_(visible))
    if property_id is not None:
        stmt = stmt.where(Tenancy.property_id == property_id)
    if filter_ == "arrears":
        stmt = stmt.where(tracked, arrears > 0)
    elif filter_ == "untracked":
        stmt = stmt.where(~tracked, Tenancy.status == "active")
    if after:
        stmt = stmt.where(
            tuple_(Tenancy.created_at, Tenancy.id) < tuple_(literal(after[0]), literal(after[1]))
        )
    return [RentRow(*r) for r in await db.execute(stmt)]


@dataclass(frozen=True)
class MonthFigures:
    expected_pence: int
    received_pence: int
    outstanding_pence: int
    tracked: int
    untracked: int


def next_month(day: date) -> date:
    return (day.replace(day=1) + timedelta(days=32)).replace(day=1)


async def month_figures(
    db: AsyncSession, *, visible: Select[tuple[UUID]] | None, today: date
) -> MonthFigures:
    """Charges due this month, payments dated this month, arrears today over every tracked
    tenancy, and how many active tenancies are tracked or not: totals in SQL, never summed
    from a page."""
    start, end = today.replace(day=1), next_month(today)

    def scoped(column: Any) -> ColumnElement[bool]:
        return literal(True) if visible is None else column.in_(visible)

    in_month = and_(
        RentEntry.reversed_at.is_(None),
        RentEntry.effective_on >= start,
        RentEntry.effective_on < end,
        scoped(RentEntry.tenancy_id),
    )
    expected = func.coalesce(_amount_sum(RentEntry.kind == "charge"), 0)
    received = func.coalesce(_amount_sum(RentEntry.kind == "payment"), 0)
    month = (await db.execute(select(expected, received).where(in_month))).one()
    f = figures(today)
    outstanding = (
        await db.execute(
            select(func.coalesce(cast(func.sum(arrears_of(f)), BigInteger), 0)).where(
                scoped(f.c.tenancy_id)
            )
        )
    ).scalar_one()
    has_account = RentAccount.tenancy_id.is_not(None)
    counts = (
        await db.execute(
            select(
                func.count().filter(has_account),
                func.count().filter(~has_account),
            )
            .select_from(Tenancy)
            .outerjoin(RentAccount, RentAccount.tenancy_id == Tenancy.id)
            .where(Tenancy.status == "active", scoped(Tenancy.id))
        )
    ).one()
    return MonthFigures(int(month[0]), int(month[1]), int(outstanding), counts[0], counts[1])
