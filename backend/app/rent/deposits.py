"""Deposit records (spec 6c, 6.1): one per tenancy, recorded and edited by the managing side,
read by everyone who can see the tenancy's rent, with certificate files through the evidence
pipeline (B-3).

A deposit is a record only: it never changes the rent ledger, and the only wording about
protection is "Not recorded as protected", for the managing side, while no protection date is
recorded. No deadline and no compliance statement. Saves of one tenancy run one at a time
(property share, tenancy update, deposit update). Every save that changes something is audited
with the changed field names, the amount, who holds it and whether a protection date is
recorded; never the reference, the scheme name or the note."""

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
from uuid import UUID

from fastapi import Request
from sqlalchemy import func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.access.resources import require_resource
from app.access.service import audit
from app.auth.deps import Ctx
from app.cases.people import managing_label
from app.core.documents import DocumentStore
from app.core.errors import Conflict, NotFound
from app.core.scanning import Scanner
from app.evidence import files as evidence
from app.evidence.schemas import EvidencePresignIn, EvidencePresignOut
from app.move_out.models import DepositDeduction, MoveOut
from app.rent import repository as repo
from app.rent.models import (
    HELD_BY,
    MAX_DEPOSIT_FILES,
    MAX_NOTE,
    MAX_REFERENCE,
    MAX_SCHEME_NAME,
    TRACKABLE_STATUSES,
    TenancyDeposit,
)
from app.rent.schedule import nth_due
from app.rent.schemas import DepositIn, DepositOut
from app.rent.service import (
    ARCHIVED,
    DATE_TOO_EARLY,
    NOTE_LENGTH,
    REFERENCE_LENGTH,
    TENANCY,
    _amount,
    _no_control_characters,
)
from app.viewings.rules import invalid, london_today

KIND = "deposit"  # the evidence subject of certificate files
NOT_RECORDABLE = "A deposit can only be recorded on an active or ended tenancy"
RECORD_FIRST = "Record the deposit first"
PURGED = "This deposit record was removed under the retention policy"
CARRIED = "The deposit was carried over to the renewal"
RETURNED = "Clear the return date to change the deposit"
BELOW_DEDUCTIONS = "Deductions cannot be more than the deposit recorded"
CHOOSE_RECEIVED = "Enter the date the deposit was received"
FUTURE_RECEIVED = "A deposit cannot be dated in the future"
CHOOSE_HELD_BY = "Choose who holds the deposit"
GIVE_SCHEME = "Enter the scheme name"
FUTURE_PROTECTED = "A protection date cannot be in the future"
PROTECTED_BEFORE_RECEIVED = "The protection date cannot be before the deposit was received"
FUTURE_INFORMATION = "The date the information was given cannot be in the future"
INFORMATION_BEFORE_RECEIVED = (
    "The date the information was given cannot be before the deposit was received"
)
FIELDS = (
    "amount_pence",
    "received_on",
    "held_by",
    "scheme_name",
    "reference",
    "protected_on",
    "information_given_on",
    "note",
)


@dataclass(frozen=True)
class DepositRow:
    id: UUID
    tenancy_id: UUID
    amount_pence: int
    received_on: date
    held_by: str
    scheme_name: str
    reference: str
    protected_on: date | None
    information_given_on: date | None
    note: str
    updated_by: UUID
    updated_at: datetime
    purged_at: datetime | None
    carried_from_tenancy_id: UUID | None


_COLUMNS = (
    TenancyDeposit.id,
    TenancyDeposit.tenancy_id,
    TenancyDeposit.amount_pence,
    TenancyDeposit.received_on,
    TenancyDeposit.held_by,
    TenancyDeposit.scheme_name,
    TenancyDeposit.reference,
    TenancyDeposit.protected_on,
    TenancyDeposit.information_given_on,
    TenancyDeposit.note,
    TenancyDeposit.updated_by,
    TenancyDeposit.updated_at,
    TenancyDeposit.purged_at,
    TenancyDeposit.carried_from_tenancy_id,
)


async def get_row(
    db: AsyncSession, tenancy_id: UUID, *, for_update: bool = False
) -> DepositRow | None:
    stmt = select(*_COLUMNS).where(TenancyDeposit.tenancy_id == tenancy_id)
    if for_update:
        stmt = stmt.with_for_update()
    row = (await db.execute(stmt)).one_or_none()
    return DepositRow(*row) if row else None


def earliest_received(tenancy: repo.TenancyFacts) -> date:
    """A deposit may be taken up to a year before the tenancy starts (D2)."""
    return nth_due(tenancy.start_date, "monthly", -12)


def _held_by_options(ctx: Ctx) -> tuple[str, ...]:
    """A self-managed workspace has no agency to hold the money (D2)."""
    return HELD_BY if ctx.agency_kind == "agency" else tuple(h for h in HELD_BY if h != "agency")


def _text(field: str, value: str, limit: int, message: str, *, multiline: bool = False) -> str:
    value = value.strip()
    if len(value) > limit:
        raise invalid(field, message, None)
    _no_control_characters(field, value, allowed="\n\r\t" if multiline else "")
    return value


def check(
    ctx: Ctx,
    body: DepositIn,
    tenancy: repo.TenancyFacts,
    today: date,
    stored_received: date | None = None,
) -> dict[str, Any]:
    """The stored values of a save; raises the plan's 422s, in form order. `stored_received` is
    the date already on record: kept unchanged, it is not checked against the earliest date (a
    deposit carried over to a renewal keeps its first date, spec 9, D4)."""
    amount = _amount("amount_pence", body.amount_pence)
    received = body.received_on
    if received is None:
        raise invalid("received_on", CHOOSE_RECEIVED, None)
    if received > today:
        raise invalid("received_on", FUTURE_RECEIVED, received.isoformat())
    earliest = earliest_received(tenancy)
    if received < earliest and received != stored_received:
        raise invalid(
            "received_on",
            DATE_TOO_EARLY.format(f"{earliest.day} {earliest:%b %Y}"),
            received.isoformat(),
        )
    if body.held_by not in _held_by_options(ctx):
        raise invalid("held_by", CHOOSE_HELD_BY, body.held_by)
    scheme = _text("scheme_name", body.scheme_name, MAX_SCHEME_NAME, REFERENCE_LENGTH)
    if body.held_by == "scheme" and not scheme:
        raise invalid("scheme_name", GIVE_SCHEME, None)
    reference = _text("reference", body.reference, MAX_REFERENCE, REFERENCE_LENGTH)
    protected = body.protected_on
    if protected is not None and protected > today:
        raise invalid("protected_on", FUTURE_PROTECTED, protected.isoformat())
    if protected is not None and protected < received:
        raise invalid("protected_on", PROTECTED_BEFORE_RECEIVED, protected.isoformat())
    given = body.information_given_on
    if given is not None and given > today:
        raise invalid("information_given_on", FUTURE_INFORMATION, given.isoformat())
    if given is not None and given < received:
        raise invalid("information_given_on", INFORMATION_BEFORE_RECEIVED, given.isoformat())
    note = _text("note", body.note, MAX_NOTE, NOTE_LENGTH, multiline=True)
    return {
        "amount_pence": amount,
        "received_on": received,
        "held_by": body.held_by,
        "scheme_name": scheme,
        "reference": reference,
        "protected_on": protected,
        "information_given_on": given,
        "note": note,
    }


async def _audit(ctx: Ctx, action: str, tenancy_id: UUID, **metadata: object) -> None:
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action=action,
        outcome="allowed",
        target_type=TENANCY,
        target_id=str(tenancy_id),
        metadata=dict(metadata),
    )


@dataclass(frozen=True)
class Locked:
    tenancy: repo.TenancyFacts
    deposit: DepositRow | None


async def lock(ctx: Ctx, tenancy_id: UUID) -> Locked:
    """Property (share), tenancy (update: one save of a tenancy at a time), deposit (update);
    everything re-read under the locks."""
    found = await repo.tenancy_facts(ctx.db, tenancy_id)
    if found is None:
        raise NotFound(f"{TENANCY} not found")
    await repo.lock_property(ctx.db, found.property_id)
    tenancy = await repo.tenancy_facts(ctx.db, tenancy_id, lock="update")
    if tenancy is None:  # pragma: no cover - tenancies are never deleted once active
        raise NotFound(f"{TENANCY} not found")
    if tenancy.archived:
        raise Conflict(ARCHIVED)  # spec 9, D16
    return Locked(tenancy, await get_row(ctx.db, tenancy_id, for_update=True))


def writable(deposit: DepositRow | None) -> DepositRow:
    if deposit is None:
        raise Conflict(RECORD_FIRST)
    if deposit.purged_at is not None:
        raise Conflict(PURGED)
    return deposit


async def carried_over(db: AsyncSession, tenancy_id: UUID) -> bool:
    """Spec 9, D4: this tenancy's deposit record was copied to its renewal."""
    moved = await db.execute(
        select(TenancyDeposit.id).where(TenancyDeposit.carried_from_tenancy_id == tenancy_id)
    )
    return moved.first() is not None


async def returned_on(db: AsyncSession, tenancy_id: UUID) -> date | None:
    """Spec 9, D14: the date the balance was recorded as returned on the move-out, if any."""
    found = await db.execute(
        select(MoveOut.deposit_returned_on).where(MoveOut.tenancy_id == tenancy_id)
    )
    return found.scalar_one_or_none()


async def live_deductions_total(db: AsyncSession, deposit_id: UUID) -> int:
    """Spec 9, D15: the total of the deposit's deductions that are not reversed."""
    total = await db.execute(
        select(func.coalesce(func.sum(DepositDeduction.amount_pence), 0)).where(
            DepositDeduction.deposit_id == deposit_id, DepositDeduction.reversed_at.is_(None)
        )
    )
    return int(total.scalar_one())


async def _settled(db: AsyncSession, tenancy_id: UUID) -> bool:
    return await carried_over(db, tenancy_id) or await returned_on(db, tenancy_id) is not None


def _summary(values: dict[str, Any]) -> dict[str, object]:
    """What the audit may hold: the amount, who holds it, whether it is protected."""
    return {
        "amount_pence": values["amount_pence"],
        "held_by": values["held_by"],
        "protected": values["protected_on"] is not None,
    }


async def save(ctx: Ctx, tenancy_id: UUID, body: DepositIn) -> None:
    """Record the deposit, or change it (last save wins, D4). Saving it unchanged does nothing.
    A change is refused once the deposit was carried over to a renewal or its return date is
    recorded, and the amount may not go below the live deductions (spec 9, D4, D15)."""
    await require_resource(ctx, TENANCY, tenancy_id)
    found = await repo.tenancy_facts(ctx.db, tenancy_id)
    if found is None:  # pragma: no cover - the resolver just saw it
        raise NotFound(f"{TENANCY} not found")
    stored = await get_row(ctx.db, tenancy_id)
    values = check(ctx, body, found, london_today(), stored.received_on if stored else None)
    locked = await lock(ctx, tenancy_id)
    if locked.tenancy.status not in TRACKABLE_STATUSES:
        raise Conflict(NOT_RECORDABLE)
    current = locked.deposit
    if current is None:
        deposit_id: UUID = (
            await ctx.db.execute(
                insert(TenancyDeposit)
                .values(
                    agency_id=ctx.agency_id,
                    tenancy_id=tenancy_id,
                    created_by=ctx.user_id,
                    updated_by=ctx.user_id,
                    **values,
                )
                .returning(TenancyDeposit.id)
            )
        ).scalar_one()
        changed = [f for f in FIELDS if values[f] not in (None, "")]
        await _audit(
            ctx,
            "rent.deposit",
            tenancy_id,
            deposit_id=str(deposit_id),
            change="recorded",
            fields=changed,
            **_summary(values),
        )
        return
    if current.purged_at is not None:
        raise Conflict(PURGED)
    changed = [f for f in FIELDS if getattr(current, f) != values[f]]
    if not changed:
        return
    # Spec 9, D4 and D15, under the deposit lock (deductions take the same lock): a deposit
    # carried over or returned is settled, and the amount stays at or above the deductions.
    if await carried_over(ctx.db, tenancy_id):
        raise Conflict(CARRIED)
    if await returned_on(ctx.db, tenancy_id) is not None:
        raise Conflict(RETURNED)
    if values["amount_pence"] < await live_deductions_total(ctx.db, current.id):
        raise Conflict(BELOW_DEDUCTIONS)
    await ctx.db.execute(
        update(TenancyDeposit)
        .where(TenancyDeposit.id == current.id)
        .values(updated_by=ctx.user_id, updated_at=func.now(), **values)
    )
    await _audit(
        ctx,
        "rent.deposit",
        tenancy_id,
        deposit_id=str(current.id),
        change="changed",
        fields=changed,
        **_summary(values),
    )


async def _updated_by(ctx: Ctx, user_id: UUID) -> str:
    """A name, except for tenants, who see the managing side's label."""
    if ctx.role_key == "tenant":
        return managing_label(ctx)
    return (await repo.user_names(ctx.db, {user_id})).get(user_id, "")


async def get(
    ctx: Ctx, tenancy_id: UUID, files: tuple[DocumentStore, Scanner] | None = None
) -> DepositOut:
    """The record as the caller sees it. With `files` the scan results of pending certificate
    files are read again (the caller commits)."""
    await require_resource(ctx, TENANCY, tenancy_id)
    tenancy = await repo.tenancy_facts(ctx.db, tenancy_id)
    if tenancy is None:  # pragma: no cover - the resolver just saw it
        raise NotFound(f"{TENANCY} not found")
    row = await get_row(ctx.db, tenancy_id)
    manage = ctx.has("rent.manage")
    recordable = tenancy.status in TRACKABLE_STATUSES
    stored: list[evidence.FileRow] = []
    if row is not None:
        stored = [f for f in await evidence.files_of(ctx.db, KIND, row.id) if f.purged_at is None]
    if files is not None and stored:
        stored = await evidence.refresh(ctx.db, files[0], files[1], stored)
    editable = manage and row is not None and row.purged_at is None and not tenancy.archived
    settled = editable and await _settled(ctx.db, tenancy_id)
    return DepositOut(
        tenancy_id=tenancy_id,
        tenancy_status=tenancy.status,
        recorded=row is not None,
        purged=row is not None and row.purged_at is not None,
        amount_pence=row.amount_pence if row else None,
        received_on=row.received_on if row else None,
        held_by=row.held_by if row else None,
        scheme_name=row.scheme_name if row else "",
        reference=row.reference if row else "",
        protected_on=row.protected_on if row else None,
        information_given_on=row.information_given_on if row else None,
        note=row.note if row else "",
        unprotected_notice=manage and row is not None and row.protected_on is None,
        updated_by=await _updated_by(ctx, row.updated_by) if row else None,
        updated_at=row.updated_at if row else None,
        today=london_today(),
        earliest_received_on=min(earliest_received(tenancy), row.received_on)
        if row
        else earliest_received(tenancy),
        files=[evidence.to_out(f) for f in stored],
        carried_to_renewal=row is not None and await carried_over(ctx.db, tenancy_id),
        carried_from_earlier_tenancy=row is not None and row.carried_from_tenancy_id is not None,
        # Not for tenants: one added on the renewal was never on the earlier tenancy.
        carried_from_tenancy_id=(
            row.carried_from_tenancy_id if row and ctx.role_key != "tenant" else None
        ),
        can_record=manage and recordable and row is None and not tenancy.archived,
        can_edit=editable and not settled,
        can_add_files=editable and len(stored) < MAX_DEPOSIT_FILES,
    )


# ---- Certificate files (D6) -----------------------------------------------------------------


async def presign(
    ctx: Ctx,
    request: Request,
    store: DocumentStore,
    tenancy_id: UUID,
    body: EvidencePresignIn,
) -> EvidencePresignOut:
    """An upload for the deposit's certificate, bound to the caller, the tenancy and the
    deposit for one hour."""
    await require_resource(ctx, TENANCY, tenancy_id)
    tenancy = await repo.tenancy_facts(ctx.db, tenancy_id)
    if tenancy is None:  # pragma: no cover - the resolver just saw it
        raise NotFound(f"{TENANCY} not found")
    if tenancy.archived:
        raise Conflict(ARCHIVED)  # spec 9, D16
    deposit = writable(await get_row(ctx.db, tenancy_id))
    staging = evidence.Staging(
        subject_type=KIND,
        property_id=tenancy.property_id,
        tenancy_id=tenancy_id,
        record_id=deposit.id,
    )
    return await evidence.presign(ctx, request, store, staging, body)


async def attach(ctx: Ctx, request: Request, tenancy_id: UUID, file_ids: list[UUID]) -> int:
    """Link confirmed files to the deposit under the deposit's locks; returns how many."""
    await require_resource(ctx, TENANCY, tenancy_id)
    locked = await lock(ctx, tenancy_id)
    deposit = writable(locked.deposit)
    count = await evidence.link(
        ctx,
        file_ids,
        subject_type=KIND,
        property_id=locked.tenancy.property_id,
        record_id=deposit.id,
        update_id=None,
        settings=request.app.state.settings,
        tenancy_id=tenancy_id,
    )
    if count:
        await _audit(ctx, "rent.deposit_files", tenancy_id, deposit_id=str(deposit.id), files=count)
    return count
