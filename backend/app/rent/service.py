"""Rent tracking (spec 6a, section 4): setup, payments, adjustments, reversals, the ledger,
receipts, the managing-side list and the Home figures.

The app keeps records: it never takes, holds or sends money, and "arrears" only means "due and
not recorded as received". Access is the tenancy's: `rent.view` with the tenancy resolver
(the managing side, landlords of the property, tenants of the tenancy), `rent.manage` for
writes. Every write takes the locks in the house order (property share, tenancy, rent
account) and re-reads what it checks under them. References, notes and reasons never go into
audit metadata (ids, kinds and amounts only)."""

import base64
import json
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from uuid import UUID

from app.access.resources import require_resource, visible_ids
from app.access.service import audit
from app.auth.deps import Ctx
from app.cases.counters import format_reference, next_reference
from app.cases.people import managing_label
from app.core.display import display_name
from app.core.errors import BadRequest, Conflict, NotFound
from app.core.pagination import Page, decode_id_cursor, encode_cursor
from app.properties import repository as property_repo
from app.properties.address import one_line_address
from app.rent import repository as repo
from app.rent.charges import charge_limit, create_charges
from app.rent.ledger import ChargeState, LedgerEntry, allocate, next_due, totals
from app.rent.models import (
    ADJUSTMENT_KINDS,
    MAX_AMOUNT_PENCE,
    MAX_NOTE,
    MAX_REFERENCE,
    METHODS,
    OPENING_KINDS,
    SETUP_AHEAD_DAYS,
    TRACKABLE_STATUSES,
)
from app.rent.schedule import nth_due
from app.rent.schemas import (
    AdjustmentIn,
    OpeningOut,
    PaymentIn,
    ReceiptOut,
    RentAccountOut,
    RentEntryOut,
    RentRowOut,
    RentSetupIn,
    RentSummaryOut,
    ReverseIn,
)
from app.tenancies import repository as tenancy_repo
from app.viewings.rules import invalid, london_today

TENANCY = "tenancy"
# Spec section 8 and the plan's messages table.
NOT_TRACKABLE = "Rent can only be tracked on an active or ended tenancy"
SET_UP_FIRST = "Set up rent tracking first"
SETUP_LOCKED = "Tracking cannot be changed after a payment is recorded"
PAYMENT_TWICE = "This payment has already been recorded"
ADJUSTMENT_TWICE = "This adjustment has already been recorded"
ALREADY_REVERSED = "This entry is already reversed"
PURGED = "This rent record was removed under the retention policy"
FUTURE_PAYMENT = "A payment cannot be dated in the future"
CHOOSE_FIRST_DUE = "Choose the first due date"
FIRST_DUE_BEFORE_START = "The first due date cannot be before the tenancy started"
FIRST_DUE_AFTER_END = "The first due date cannot be after the tenancy ended"
FIRST_DUE_TOO_FAR = "Choose a first due date within the next 12 months"
CHOOSE_OPENING = "Choose nothing owed, an amount owed or an amount paid ahead"
AMOUNT = "Enter an amount between £0.01 and £1,000,000"
CHOOSE_RECEIVED = "Enter the date the payment was received"
CHOOSE_METHOD = "Choose how it was paid"
REFERENCE_LENGTH = "Enter up to 100 characters"
CHOOSE_ADJUSTMENT = "Choose a credit or an extra charge"
CHOOSE_DATE = "Choose a date"
DATE_TOO_EARLY = "Enter a date on or after {}"
DATE_TOO_LATE = "Enter a date on or before {}"
GIVE_NOTE = "Give a reason for the adjustment"
NOTE_LENGTH = "Enter up to 500 characters"
GIVE_REASON = "Give a reason"
RELOAD = "Reload the page and try again"
CONTROL_CHARACTERS = "Remove any control characters"
SETUP_CHANGED = "Tracking setup changed"
ARCHIVED = "This tenancy is archived and cannot be changed"
SYSTEM = "System"


async def _audit(ctx: Ctx, action: str, target_id: UUID, **metadata: object) -> None:
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action=action,
        outcome="allowed",
        target_type=TENANCY if action.startswith("rent.setup") else "rent_entry",
        target_id=str(target_id),
        metadata=dict(metadata) or None,
    )


@dataclass(frozen=True)
class _Locked:
    tenancy: repo.TenancyFacts
    account: repo.AccountRow | None


async def _lock(ctx: Ctx, tenancy_id: UUID, *, exclusive: bool = False) -> _Locked:
    """Property (share), tenancy (share; update for the setup, so two setups of one tenancy
    run one after the other), rent account (update); everything re-read under the locks."""
    found = await repo.tenancy_facts(ctx.db, tenancy_id)
    if found is None:
        raise NotFound(f"{TENANCY} not found")
    await repo.lock_property(ctx.db, found.property_id)
    tenancy = await repo.tenancy_facts(ctx.db, tenancy_id, lock="update" if exclusive else "share")
    if tenancy is None:  # pragma: no cover - tenancies are never deleted once active
        raise NotFound(f"{TENANCY} not found")
    if tenancy.archived:
        raise Conflict(ARCHIVED)  # spec 9, D16
    account = await repo.get_account(ctx.db, tenancy_id, for_update=True)
    return _Locked(tenancy, account)


def _tracked(locked: _Locked) -> repo.AccountRow:
    if locked.account is None:
        raise Conflict(SET_UP_FIRST)
    if locked.account.purged:
        raise Conflict(PURGED)
    return locked.account


def _date_bounds(tenancy: repo.TenancyFacts, today: date) -> tuple[date, date]:
    """The dates an entry may carry: from a year before the tenancy started (rent or a holding
    payment taken early) to a year ahead. A payment is further limited to today."""
    return (
        nth_due(tenancy.start_date, "monthly", -12),
        nth_due(max(today, tenancy.start_date), "monthly", 12),
    )


def _check_date(field: str, value: date, tenancy: repo.TenancyFacts) -> None:
    earliest, latest = _date_bounds(tenancy, london_today())
    for outside, message, limit in (
        (value < earliest, DATE_TOO_EARLY, earliest),
        (value > latest, DATE_TOO_LATE, latest),
    ):
        if outside:
            raise invalid(field, message.format(f"{limit.day} {limit:%b %Y}"), value.isoformat())


def _amount(field: str, value: int | None) -> int:
    if value is None or not 1 <= value <= MAX_AMOUNT_PENCE:
        raise invalid(field, AMOUNT, value)
    return value


def _no_control_characters(field: str, value: str, *, allowed: str = "") -> None:
    """NUL cannot be stored, and no other control character belongs in typed text."""
    if any(unicodedata.category(c) == "Cc" and c not in allowed for c in value):
        raise invalid(field, CONTROL_CHARACTERS, None)


def _request_key(value: UUID | None) -> UUID:
    if value is None:
        raise invalid("request_key", RELOAD, None)
    return value


# ---- Setup -------------------------------------------------------------------------------


def _check_setup(body: RentSetupIn, tenancy: repo.TenancyFacts, today: date) -> tuple[date, int]:
    """The first due date and the opening amount in pence (0 for nothing owed); raises the
    spec's 422s."""
    first = body.first_due_on
    if first is None:
        raise invalid("first_due_on", CHOOSE_FIRST_DUE, None)
    if first < tenancy.start_date:
        raise invalid("first_due_on", FIRST_DUE_BEFORE_START, first.isoformat())
    if tenancy.ended_on is not None and first > tenancy.ended_on:
        raise invalid("first_due_on", FIRST_DUE_AFTER_END, first.isoformat())
    if first > today + timedelta(days=SETUP_AHEAD_DAYS):
        raise invalid("first_due_on", FIRST_DUE_TOO_FAR, first.isoformat())
    if body.opening not in ("none", "owed", "credit"):
        raise invalid("opening", CHOOSE_OPENING, body.opening)
    if body.opening == "none":
        return first, 0
    return first, _amount("opening_pence", body.opening_pence)


def _opening(rows: list[repo.EntryRow]) -> OpeningOut | None:
    row = next((r for r in rows if r.reversed_at is None and r.kind in OPENING_KINDS), None)
    if row is None:
        return None
    return OpeningOut(
        kind="owed" if row.kind == "opening_owed" else "credit", amount_pence=row.amount_pence
    )


async def set_up(ctx: Ctx, tenancy_id: UUID, body: RentSetupIn) -> None:
    """Start tracking, or change the setup while no payment has ever been recorded: the old
    charges and opening balance are reversed and charges start again from the new date.
    Saving the setup as it already is changes nothing."""
    await require_resource(ctx, TENANCY, tenancy_id)
    locked = await _lock(ctx, tenancy_id, exclusive=True)
    tenancy, account = locked.tenancy, locked.account
    if tenancy.status not in TRACKABLE_STATUSES:
        raise Conflict(NOT_TRACKABLE)
    today = london_today()
    first, opening_pence = _check_setup(body, tenancy, today)
    if account is None:
        await repo.insert_account(
            ctx.db,
            agency_id=ctx.agency_id,
            tenancy_id=tenancy_id,
            first_due_on=first,
            actor=ctx.user_id,
        )
        action, reversed_count = "rent.setup", 0
    else:
        if account.purged:
            raise Conflict(PURGED)
        current = _opening(await repo.entries(ctx.db, tenancy_id))
        kept = (current.kind, current.amount_pence) if current else ("none", 0)
        if (account.first_due_on, *kept) == (first, body.opening, opening_pence):
            return
        if await repo.ever_paid(ctx.db, tenancy_id):
            raise Conflict(SETUP_LOCKED)
        reversed_count = await repo.reverse_setup(
            ctx.db, tenancy_id, actor=ctx.user_id, reason=SETUP_CHANGED
        )
        await repo.restart_account(ctx.db, tenancy_id, first)
        action = "rent.setup_change"
    if opening_pence:
        # Owed (or paid ahead) before the first tracked due date, so it is due already.
        await repo.insert_entry(
            ctx.db,
            {
                "agency_id": ctx.agency_id,
                "tenancy_id": tenancy_id,
                "kind": "opening_owed" if body.opening == "owed" else "opening_credit",
                "amount_pence": opening_pence,
                "effective_on": min(first, today) - timedelta(days=1),
                "created_by": ctx.user_id,
            },
        )
    created = await create_charges(
        ctx.db,
        agency_id=ctx.agency_id,
        tenancy_id=tenancy_id,
        first_due_on=first,
        charged_through=None,
        frequency=tenancy.rent_frequency,
        amount_pence=tenancy.rent_pence,
        through=charge_limit(today, tenancy.ended_on),
    )
    await _audit(
        ctx,
        action,
        tenancy_id,
        first_due_on=first.isoformat(),
        opening=body.opening,
        opening_pence=opening_pence,
        charges_created=created,
        entries_reversed=reversed_count,
    )


# ---- Payments, adjustments and reversals --------------------------------------------------


async def record_payment(ctx: Ctx, tenancy_id: UUID, body: PaymentIn) -> UUID:
    await require_resource(ctx, TENANCY, tenancy_id)
    key = _request_key(body.request_key)
    amount = _amount("amount_pence", body.amount_pence)
    if body.received_on is None:
        raise invalid("received_on", CHOOSE_RECEIVED, None)
    if body.received_on > london_today():
        raise invalid("received_on", FUTURE_PAYMENT, body.received_on.isoformat())
    if body.method not in METHODS:
        raise invalid("method", CHOOSE_METHOD, body.method)
    reference = body.reference.strip()
    if len(reference) > MAX_REFERENCE:
        raise invalid("reference", REFERENCE_LENGTH, None)
    _no_control_characters("reference", reference)
    locked = await _lock(ctx, tenancy_id)
    _tracked(locked)
    _check_date("received_on", body.received_on, locked.tenancy)
    # Checked under the account lock: a double click or a retry waits here, then is refused.
    if await repo.key_used(ctx.db, tenancy_id, key):
        raise Conflict(PAYMENT_TWICE)
    number = await next_reference(ctx.db, ctx.agency_id, "receipt")
    entry_id = await repo.insert_entry(
        ctx.db,
        {
            "agency_id": ctx.agency_id,
            "tenancy_id": tenancy_id,
            "kind": "payment",
            "amount_pence": amount,
            "effective_on": body.received_on,
            "method": body.method,
            "reference": reference,
            "receipt_number": number,
            "request_key": key,
            "created_by": ctx.user_id,
        },
    )
    await _audit(
        ctx, "rent.entry", entry_id, tenancy_id=str(tenancy_id), kind="payment", amount_pence=amount
    )
    return entry_id


async def record_adjustment(ctx: Ctx, tenancy_id: UUID, body: AdjustmentIn) -> UUID:
    """A credit, or an extra charge (`debit`), always with a reason (spec 4.1: no automatic
    part-period rent)."""
    await require_resource(ctx, TENANCY, tenancy_id)
    key = _request_key(body.request_key)
    if body.kind not in ADJUSTMENT_KINDS:
        raise invalid("kind", CHOOSE_ADJUSTMENT, body.kind)
    amount = _amount("amount_pence", body.amount_pence)
    if body.effective_on is None:
        raise invalid("effective_on", CHOOSE_DATE, None)
    note = body.note.strip()
    if not note:
        raise invalid("note", GIVE_NOTE, None)
    if len(note) > MAX_NOTE:
        raise invalid("note", NOTE_LENGTH, None)
    _no_control_characters("note", note, allowed="\n\r\t")
    locked = await _lock(ctx, tenancy_id)
    _tracked(locked)
    _check_date("effective_on", body.effective_on, locked.tenancy)
    if await repo.key_used(ctx.db, tenancy_id, key):
        raise Conflict(ADJUSTMENT_TWICE)
    entry_id = await repo.insert_entry(
        ctx.db,
        {
            "agency_id": ctx.agency_id,
            "tenancy_id": tenancy_id,
            "kind": body.kind,
            "amount_pence": amount,
            "effective_on": body.effective_on,
            "note": note,
            "request_key": key,
            "created_by": ctx.user_id,
        },
    )
    await _audit(
        ctx, "rent.entry", entry_id, tenancy_id=str(tenancy_id), kind=body.kind, amount_pence=amount
    )
    return entry_id


async def _visible_entry(ctx: Ctx, entry_id: UUID, thing: str) -> repo.EntryRow:
    """The entry when the caller can see its tenancy; 404 naming `thing` otherwise."""
    row = await repo.get_entry(ctx.db, entry_id)
    if row is None:
        raise NotFound(f"{thing} not found")
    try:
        await require_resource(ctx, TENANCY, row.tenancy_id)
    except NotFound:
        raise NotFound(f"{thing} not found") from None
    return row


async def reverse(ctx: Ctx, entry_id: UUID, body: ReverseIn) -> None:
    reason = body.reason.strip()
    found = await _visible_entry(ctx, entry_id, "entry")
    if not reason:
        raise invalid("reason", GIVE_REASON, None)
    if len(reason) > MAX_NOTE:
        raise invalid("reason", NOTE_LENGTH, None)
    _no_control_characters("reason", reason, allowed="\n\r\t")
    _tracked(await _lock(ctx, found.tenancy_id))
    entry = await repo.get_entry(ctx.db, entry_id)  # re-read under the account lock
    if entry is None:  # pragma: no cover - entries are never deleted
        raise NotFound("entry not found")
    if entry.reversed_at is not None:
        raise Conflict(ALREADY_REVERSED)
    await repo.reverse_entry(ctx.db, entry_id, actor=ctx.user_id, reason=reason)
    await _audit(
        ctx,
        "rent.reverse",
        entry_id,
        tenancy_id=str(entry.tenancy_id),
        kind=entry.kind,
        amount_pence=entry.amount_pence,
    )


# ---- Reading -------------------------------------------------------------------------------


def _ledger(rows: list[repo.EntryRow]) -> list[LedgerEntry]:
    return [
        LedgerEntry(
            r.id, r.kind, r.amount_pence, r.effective_on, r.created_at, r.reversed_at is not None
        )
        for r in rows
    ]


async def get_account(ctx: Ctx, tenancy_id: UUID) -> RentAccountOut:
    await require_resource(ctx, TENANCY, tenancy_id)
    tenancy = await repo.tenancy_facts(ctx.db, tenancy_id)
    if tenancy is None:  # pragma: no cover - the resolver just saw it
        raise NotFound(f"{TENANCY} not found")
    account = await repo.get_account(ctx.db, tenancy_id)
    today = london_today()
    earliest, latest = _date_bounds(tenancy, today)
    manage = ctx.has("rent.manage")
    trackable = tenancy.status in TRACKABLE_STATUSES
    if account is None:
        return RentAccountOut(
            tenancy_id=tenancy_id,
            tenancy_status=tenancy.status,
            tracked=False,
            purged=False,
            rent_pence=tenancy.rent_pence,
            rent_frequency=tenancy.rent_frequency,
            first_due_on=None,
            opening=None,
            balance_pence=None,
            arrears_pence=None,
            next_due_on=None,
            next_due_pence=None,
            today=today,
            earliest_entry_on=earliest,
            latest_adjustment_on=latest,
            can_set_up=manage and trackable and not tenancy.archived,
            can_change_setup=False,
            can_record=False,
            reminders_paused=None,
            reminders_pause_note=None,
            can_pause=False,
        )
    rows = await repo.entries(ctx.db, tenancy_id)
    figures = totals(_ledger(rows), today)
    due_on, due_pence = next_due(_ledger(rows), today) or (None, None)
    # spec 9, D16: an archived tenancy is read-only, so no write is offered.
    writable = manage and not account.purged and not tenancy.archived
    return RentAccountOut(
        tenancy_id=tenancy_id,
        tenancy_status=tenancy.status,
        tracked=True,
        purged=account.purged,
        rent_pence=tenancy.rent_pence,
        rent_frequency=tenancy.rent_frequency,
        first_due_on=account.first_due_on,
        opening=_opening(rows),
        balance_pence=figures.balance_pence,
        arrears_pence=figures.arrears_pence,
        next_due_on=due_on,
        next_due_pence=due_pence,
        today=today,
        earliest_entry_on=earliest,
        latest_adjustment_on=latest,
        can_set_up=False,
        can_change_setup=writable and trackable and not await repo.ever_paid(ctx.db, tenancy_id),
        can_record=writable,
        # The pause and its note are the managing side's (spec 6b).
        reminders_paused=account.reminders_paused if manage else None,
        reminders_pause_note=account.reminders_pause_note if manage else None,
        can_pause=writable,
    )


class _Names:
    """Who recorded and reversed entries: names, except for tenants, who see the managing
    side's label (as on issues and inspections); "System" for charges."""

    def __init__(self, ctx: Ctx, names: dict[UUID, str]) -> None:
        self._ctx = ctx
        self._names = names
        self._labels = ctx.role_key == "tenant"

    def of(self, user_id: UUID | None) -> str:
        if user_id is None:
            return SYSTEM
        return managing_label(self._ctx) if self._labels else self._names.get(user_id, "")


async def _names(ctx: Ctx, rows: list[repo.EntryRow]) -> _Names:
    ids = {u for r in rows for u in (r.created_by, r.reversed_by) if u is not None}
    return _Names(ctx, await repo.user_names(ctx.db, ids))


def _entry_out(
    ctx: Ctx,
    row: repo.EntryRow,
    states: dict[UUID, ChargeState],
    names: _Names,
    *,
    archived: bool,
) -> RentEntryOut:
    state = states.get(row.id)
    return RentEntryOut(
        id=row.id,
        tenancy_id=row.tenancy_id,
        kind=row.kind,
        amount_pence=row.amount_pence,
        effective_on=row.effective_on,
        method=row.method,
        reference=row.reference,
        note=row.note,
        receipt_number=(
            format_reference("receipt", row.receipt_number) if row.receipt_number else None
        ),
        recorded_by=names.of(row.created_by),
        recorded_at=row.created_at,
        reversed=row.reversed_at is not None,
        reversed_at=row.reversed_at,
        reversed_by=names.of(row.reversed_by) if row.reversed_by else None,
        reversal_reason=row.reversal_reason,
        status=state.status if state else None,
        outstanding_pence=state.outstanding_pence if state else None,
        can_reverse=(
            ctx.has("rent.manage")
            and row.reversed_at is None
            and row.purged_at is None
            and not archived  # spec 9, D16
        ),
    )


async def _archived(ctx: Ctx, tenancy_id: UUID) -> bool:
    tenancy = await repo.tenancy_facts(ctx.db, tenancy_id)
    return tenancy is not None and tenancy.archived


def _sort_key(row: repo.EntryRow) -> tuple[date, datetime, UUID]:
    return (row.effective_on, row.created_at, row.id)


def _encode(row: repo.EntryRow) -> str:
    raw = json.dumps([row.effective_on.isoformat(), row.created_at.isoformat(), str(row.id)])
    return base64.urlsafe_b64encode(raw.encode()).decode()


def _decode(cursor: str) -> tuple[date, datetime, UUID]:
    try:
        day, at, id_ = json.loads(base64.urlsafe_b64decode(cursor.encode()))
        when = datetime.fromisoformat(at)
        if when.tzinfo is None:  # cannot be compared with the entries' times
            raise ValueError("no offset")
        return date.fromisoformat(day), when, UUID(id_)
    except (ValueError, TypeError, AttributeError, RecursionError) as exc:
        raise BadRequest("invalid cursor") from exc


async def list_entries(
    ctx: Ctx, tenancy_id: UUID, *, limit: int, cursor: str | None
) -> Page[RentEntryOut]:
    """The ledger, newest first. States are worked out over every entry of the tenancy, never
    over one page."""
    await require_resource(ctx, TENANCY, tenancy_id)
    after = _decode(cursor) if cursor else None
    rows = await repo.entries(ctx.db, tenancy_id)
    states = allocate(_ledger(rows), london_today())
    newest = sorted(rows, key=_sort_key, reverse=True)
    if after is not None:
        newest = [r for r in newest if _sort_key(r) < after]
    page, more = newest[:limit], len(newest) > limit
    names = await _names(ctx, page)
    archived = await _archived(ctx, tenancy_id)
    return Page[RentEntryOut](
        items=[_entry_out(ctx, r, states, names, archived=archived) for r in page],
        next_cursor=_encode(page[-1]) if more else None,
    )


async def entry_out(ctx: Ctx, entry_id: UUID) -> RentEntryOut:
    row = await _visible_entry(ctx, entry_id, "entry")
    rows = await repo.entries(ctx.db, row.tenancy_id)
    states = allocate(_ledger(rows), london_today())
    return _entry_out(
        ctx,
        row,
        states,
        await _names(ctx, [row]),
        archived=await _archived(ctx, row.tenancy_id),
    )


async def receipt(ctx: Ctx, entry_id: UUID) -> ReceiptOut:
    row = await _visible_entry(ctx, entry_id, "receipt")
    if row.kind != "payment" or row.receipt_number is None or row.method is None:
        raise NotFound("receipt not found")
    tenancy = await repo.tenancy_facts(ctx.db, row.tenancy_id)
    prop = await property_repo.get_property(ctx.db, tenancy.property_id) if tenancy else None
    if prop is None:  # pragma: no cover - properties are archived, never deleted
        raise NotFound("receipt not found")
    tenants = await tenancy_repo.list_tenants(ctx.db, row.tenancy_id)
    names = await _names(ctx, [row])
    return ReceiptOut(
        id=row.id,
        tenancy_id=row.tenancy_id,
        number=format_reference("receipt", row.receipt_number),
        received_on=row.effective_on,
        amount_pence=row.amount_pence,
        method=row.method,
        reference=row.reference,
        property_address=one_line_address(
            prop.address_line1, prop.address_line2, prop.town, prop.postcode
        ),
        tenant_names=[
            display_name(t.user_full_name or t.invite_full_name, erased=t.erased) for t in tenants
        ],
        workspace_name=ctx.agency_name,
        recorded_by=names.of(row.created_by),
        recorded_at=row.created_at,
        cancelled=row.reversed_at is not None,
        cancelled_at=row.reversed_at,
    )


async def list_rent(
    ctx: Ctx, *, filter_: str, property_id: UUID | None, limit: int, cursor: str | None
) -> Page[RentRowOut]:
    rows = await repo.list_rows(
        ctx.db,
        visible=visible_ids(ctx, TENANCY),
        today=london_today(),
        filter_=filter_,
        property_id=property_id,
        limit=limit + 1,
        after=decode_id_cursor(cursor) if cursor else None,
    )
    more = len(rows) > limit
    rows = rows[:limit]
    return Page[RentRowOut](
        items=[
            RentRowOut(
                id=r.id,
                property_id=r.property_id,
                address=r.address,
                lead_tenant_name=r.lead_tenant_name,
                tenancy_status=r.status,
                tracked=r.tracked,
                rent_pence=r.rent_pence,
                rent_frequency=r.rent_frequency,
                next_due_on=r.next_due_on if r.tracked else None,
                next_due_pence=r.next_due_pence if r.tracked else None,
                balance_pence=int(r.balance_pence) if r.tracked else None,
                arrears_pence=int(r.arrears_pence) if r.tracked else None,
            )
            for r in rows
        ],
        next_cursor=encode_cursor(rows[-1].created_at, str(rows[-1].id)) if more else None,
    )


async def summary(ctx: Ctx) -> RentSummaryOut:
    today = london_today()
    f = await repo.month_figures(ctx.db, visible=visible_ids(ctx, TENANCY), today=today)
    return RentSummaryOut(
        month_start=today.replace(day=1),
        expected_pence=f.expected_pence,
        received_pence=f.received_pence,
        outstanding_pence=f.outstanding_pence,
        tracked=f.tracked,
        untracked=f.untracked,
    )
