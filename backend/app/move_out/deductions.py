"""Deductions from a deposit and the deposit return summary (spec 9, D14 and D15).

A deduction records what the managing side proposes to keep from the deposit: never edited,
reversed once with a reason, and a request key makes a double submit harmless (the 6c rules).
The live total may not exceed the deposit amount. Once a return date is recorded on the
move-out, deductions are locked until it is cleared. A `rent` deduction never changes the rent
ledger. Lock order: property, tenancy (by `_locked`), deposit, move-out record. The summary is
worked out when read; no money moves."""

from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.access.service import audit
from app.auth.deps import Ctx
from app.cases.people import managing_label
from app.core.errors import Conflict, NotFound
from app.move_out import service
from app.move_out.models import DEDUCTION_CATEGORIES, MAX_DESCRIPTION, DepositDeduction, MoveOut
from app.move_out.schemas import DeductionIn, DepositDeductionOut, DepositReturnOut, ReasonIn
from app.rent import repository as rent_repo
from app.rent.deposits import DepositRow
from app.rent.deposits import get_row as deposit_row
from app.rent.models import TenancyDeposit
from app.rent.service import _amount, _request_key
from app.tenancies import repository as repo
from app.tenancies import service as tenancies
from app.viewings.rules import invalid, london_today

RECORD_FIRST = "Record the deposit first"
CARRIED = "The deposit was carried over to the renewal"
PURGED = "This deposit record was removed under the retention policy"
ABOVE = "Deductions cannot be more than the deposit recorded"
RETURNED = "Clear the return date to change deductions"
TWICE = "This deduction has already been recorded"
REVERSED = "This deduction is already reversed"
CHOOSE_CATEGORY = "Choose what the deduction is for"
DESCRIBE = "Describe the deduction"
LENGTH_200 = "Enter up to 200 characters"


async def _live_total(ctx: Ctx, deposit_id: UUID) -> int:
    total = await ctx.db.execute(
        select(func.coalesce(func.sum(DepositDeduction.amount_pence), 0)).where(
            DepositDeduction.deposit_id == deposit_id, DepositDeduction.reversed_at.is_(None)
        )
    )
    return int(total.scalar_one())


async def _carried_over(ctx: Ctx, tenancy_id: UUID) -> bool:
    """D4: this tenancy's deposit record was copied to its renewal."""
    moved = await ctx.db.execute(
        select(TenancyDeposit.id).where(TenancyDeposit.carried_from_tenancy_id == tenancy_id)
    )
    return moved.first() is not None


async def _carried_from(ctx: Ctx, tenancy_id: UUID) -> UUID | None:
    found = await ctx.db.execute(
        select(TenancyDeposit.carried_from_tenancy_id).where(
            TenancyDeposit.tenancy_id == tenancy_id
        )
    )
    return found.scalar_one_or_none()


async def _locked_deposit(ctx: Ctx, tenancy_id: UUID) -> tuple[repo.TenancyRow, DepositRow]:
    row = await tenancies._locked(ctx, tenancy_id)
    service.writable(row)
    deposit = await deposit_row(ctx.db, tenancy_id, for_update=True)
    if deposit is None:
        raise Conflict(RECORD_FIRST)
    if deposit.purged_at is not None:
        raise Conflict(PURGED)
    if await _carried_over(ctx, tenancy_id):
        raise Conflict(CARRIED)
    record = await service.get_row(ctx.db, tenancy_id, for_update=True)
    if record is not None and record.deposit_returned_on is not None:
        raise Conflict(RETURNED)
    return row, deposit


async def _audit(
    ctx: Ctx, action: str, target_type: str, target_id: UUID, **metadata: object
) -> None:
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action=action,
        outcome="allowed",
        target_type=target_type,
        target_id=str(target_id),
        metadata=dict(metadata),
    )


async def record(ctx: Ctx, tenancy_id: UUID, body: DeductionIn) -> UUID:
    if body.category not in DEDUCTION_CATEGORIES:
        raise invalid("category", CHOOSE_CATEGORY, body.category or None)
    description = service._text("description", body.description, MAX_DESCRIPTION, LENGTH_200)
    if not description:
        raise invalid("description", DESCRIBE, None)
    amount = _amount("amount_pence", body.amount_pence)
    key = _request_key(body.request_key)
    _row, deposit = await _locked_deposit(ctx, tenancy_id)
    if await _live_total(ctx, deposit.id) + amount > deposit.amount_pence:
        raise Conflict(ABOVE)
    done = await ctx.db.execute(
        pg_insert(DepositDeduction)
        .values(
            agency_id=ctx.agency_id,
            tenancy_id=tenancy_id,
            deposit_id=deposit.id,
            category=body.category,
            description=description,
            amount_pence=amount,
            request_key=key,
            created_by=ctx.user_id,
        )
        .on_conflict_do_nothing(index_elements=["deposit_id", "request_key"])
        .returning(DepositDeduction.id)
    )
    deduction_id = done.scalar_one_or_none()
    if deduction_id is None:
        raise Conflict(TWICE)
    await _audit(
        ctx,
        "move_out.deduction",
        "tenancy",
        tenancy_id,
        deduction_id=str(deduction_id),
        category=body.category,
        amount_pence=amount,
    )
    return deduction_id


async def reverse(ctx: Ctx, deduction_id: UUID, body: ReasonIn) -> UUID:
    reason = service._text("reason", body.reason, 500, "Enter up to 500 characters")
    if not reason:
        raise invalid("reason", service.GIVE_REASON, None)
    found = (
        await ctx.db.execute(
            select(DepositDeduction.tenancy_id).where(DepositDeduction.id == deduction_id)
        )
    ).scalar_one_or_none()
    if found is None:
        raise NotFound("deduction not found")
    try:
        await _locked_deposit(ctx, found)
    except NotFound:
        raise NotFound("deduction not found") from None
    current = (
        await ctx.db.execute(
            select(DepositDeduction).where(DepositDeduction.id == deduction_id).with_for_update()
        )
    ).scalar_one()
    if current.reversed_at is not None:
        raise Conflict(REVERSED)
    if current.purged_at is not None:
        raise Conflict(PURGED)
    await ctx.db.execute(
        update(DepositDeduction)
        .where(DepositDeduction.id == deduction_id)
        .values(reversed_at=func.now(), reversed_by=ctx.user_id, reversal_reason=reason)
    )
    await _audit(
        ctx,
        "move_out.deduction_reverse",
        "deposit_deduction",
        deduction_id,
        tenancy_id=str(found),
        category=current.category,
        amount_pence=current.amount_pence,
    )
    return found


async def _rent_unpaid(ctx: Ctx, tenancy_id: UUID) -> int | None:
    """For information only (D14): the 6a arrears figure today, None when not tracked."""
    account = await rent_repo.get_account(ctx.db, tenancy_id)
    if account is None or account.purged:
        return None
    f = rent_repo.figures(london_today())
    value = (
        await ctx.db.execute(select(rent_repo.arrears_of(f)).where(f.c.tenancy_id == tenancy_id))
    ).scalar_one_or_none()
    return int(value or 0)


async def summary(
    ctx: Ctx, row: repo.TenancyRow, record: MoveOut | None, manage: bool
) -> DepositReturnOut | None:
    """The deposit return summary; None when no move-out applies to this tenancy."""
    if not (service.open_for_move_out(row) or row.archived_at is not None):
        return None
    deposit = await deposit_row(ctx.db, row.id)
    carried = await _carried_over(ctx, row.id)
    lines = []
    if deposit is not None:
        rows = (
            await ctx.db.execute(
                select(DepositDeduction)
                .where(DepositDeduction.deposit_id == deposit.id)
                .order_by(DepositDeduction.created_at, DepositDeduction.id)
            )
        ).scalars()
        lines = list(rows)
    names = await rent_repo.user_names(ctx.db, {d.created_by for d in lines})
    returned = record.deposit_returned_on if record else None
    editable = (
        manage
        and deposit is not None
        and deposit.purged_at is None
        and not carried
        and service.open_for_move_out(row)
        and returned is None
    )
    total = sum(d.amount_pence for d in lines if d.reversed_at is None)
    return DepositReturnOut(
        recorded=deposit is not None,
        carried_over_to_renewal=carried,
        carried_from_tenancy_id=await _carried_from(ctx, row.id) if deposit else None,
        amount_pence=deposit.amount_pence if deposit else None,
        held_by=deposit.held_by if deposit else None,
        scheme_name=deposit.scheme_name if deposit else "",
        deductions=[
            DepositDeductionOut(
                id=d.id,
                category=d.category,
                description=d.description,
                amount_pence=d.amount_pence,
                recorded_by=managing_label(ctx)
                if ctx.role_key == "tenant"
                else names.get(d.created_by, ""),
                recorded_at=d.created_at,
                reversed=d.reversed_at is not None,
                reversed_at=d.reversed_at,
                reversal_reason=d.reversal_reason,
                can_reverse=editable and d.reversed_at is None,
            )
            for d in lines
        ],
        deductions_pence=total,
        balance_pence=deposit.amount_pence - total if deposit else None,
        response=record.deposit_response if record else "not_recorded",
        returned_on=returned,
        rent_unpaid_pence=await _rent_unpaid(ctx, row.id),
        can_add_deduction=editable,
    )
