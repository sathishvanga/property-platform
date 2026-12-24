"""Renewals (spec 9, D1 to D4). A renewal is a new draft tenancy linked to the one it renews;
it follows the existing agreement and activation rules. Activating it ends the old tenancy the
day before the new start with the reason `renewed` (scheduled when that day is after today),
and copies the old deposit record when the new tenancy has none. It is refused while the old
deposit has live deductions or a return date (they would be stranded on a renewed tenancy).

Lock order (D24): `activate` holds the property and the new (draft) tenancy; this module then
locks the old tenancy, and `end_for_renewal` the old tenancy's rent account, and the deposit
copy the old deposit. Nothing else locks two tenancies of one property."""

from datetime import date, timedelta
from uuid import UUID

from sqlalchemy import insert

from app.access.service import audit
from app.auth.deps import Ctx
from app.core.errors import BadRequest, Conflict, NotFound
from app.move_out.schemas import RenewalIn
from app.move_out.service import withdraw_for_renewal
from app.rent import deposits
from app.rent.deposits import get_row as deposit_row
from app.rent.models import TenancyDeposit
from app.tenancies import repository as repo
from app.tenancies import service as tenancies
from app.tenancies.service import ARCHIVED, TenantSpec

NOT_ACTIVE = "Only an active tenancy can be renewed"
ALREADY = "This tenancy already has a renewal"
PERIODIC = "Only a tenancy with a fixed end date can be renewed"
TOO_EARLY = "The renewal must start at least 7 days after the current tenancy started"
MIN_DAYS_AFTER_START = 7  # D25: never ends the old tenancy on (or right after) its own start
SETTLING = (
    "The deposit of the tenancy this renews has deductions or a return date recorded. "
    "Reverse the deductions and clear the return date before activating the renewal."
)
KIND = "tenancy"


async def _audit(ctx: Ctx, action: str, tenancy_id: UUID, **metadata: object) -> None:
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action=action,
        outcome="allowed",
        target_type=KIND,
        target_id=str(tenancy_id),
        metadata=dict(metadata),
    )


def _too_early(start: date, old: repo.TenancyRow) -> bool:
    return start < old.start_date + timedelta(days=MIN_DAYS_AFTER_START)


async def start(ctx: Ctx, tenancy_id: UUID, body: RenewalIn) -> UUID:
    """Create the renewal draft (D2); the caller commits. The old tenancy is locked first
    (property, tenancy), so two starts of one tenancy run one after the other."""
    old = await tenancies._locked(ctx, tenancy_id)
    if old.archived_at is not None:
        raise Conflict(ARCHIVED)
    if old.status != "active" or old.end_reason == "renewed":
        raise Conflict(NOT_ACTIVE)
    if old.end_date is None:  # D25, as `can_renew`: a periodic tenancy has no term to renew
        raise Conflict(PERIODIC)
    if await repo.renewal_of(ctx.db, tenancy_id) is not None:
        raise Conflict(ALREADY)
    if _too_early(body.start_date, old):
        raise BadRequest(TOO_EARLY)
    # D2: the current tenants who have an account and still have access (the lead stays lead).
    current = [t for t in await repo.list_tenants(ctx.db, tenancy_id) if t.user_id and not t.erased]
    members = await repo.agency_member_ids(
        ctx.db, ctx.agency_id, [t.user_id for t in current if t.user_id]
    )
    tenants = [
        TenantSpec(t.user_id, None, None, t.is_lead) for t in current if t.user_id in members
    ]
    if tenants and not any(t.is_lead for t in tenants):
        tenants[0] = TenantSpec(tenants[0].user_id, None, None, True)
    new_id = await tenancies.create_draft_tenancy(
        ctx,
        property_id=old.property_id,
        start_date=body.start_date,
        end_date=body.end_date,
        rent_pence=body.rent_pence,
        rent_frequency=body.rent_frequency,
        notice_period_days=old.notice_period_days,
        tenants=tenants,
        renews_tenancy_id=tenancy_id,
    )
    await _audit(ctx, "tenancy.renewal_start", tenancy_id, renewal_id=str(new_id))
    return new_id


async def previous_for_activation(ctx: Ctx, new: repo.TenancyRow) -> repo.TenancyRow | None:
    """Before any invite is sent: lock and check the tenancy a draft renews (None when it
    renews nothing or the old one is no longer active). `activate` already holds the property
    and the new tenancy."""
    if new.renews_tenancy_id is None:
        return None
    old = await repo.get_tenancy(ctx.db, new.renews_tenancy_id, for_update=True)
    if old is None:  # pragma: no cover - a tenancy that was renewed is never deleted
        raise NotFound("tenancy not found")
    if old.archived_at is not None or old.status != "active":
        return None
    if _too_early(new.start_date, old):
        raise Conflict(TOO_EARLY)
    if await _settling_on_old(ctx, old.id):
        raise Conflict(SETTLING)
    return old


async def end_previous(ctx: Ctx, new: repo.TenancyRow, old: repo.TenancyRow) -> bool:
    """D3: the old tenancy's last day becomes the day before the new start, with the reason
    `renewed`. One that already ends earlier is left alone. One that already ends on that very
    day keeps the day and takes the reason, so it is a renewed tenancy like any other (its
    end, a notice and the move-out record are closed), not a move-out nobody is making.

    Returns True when a live notice was withdrawn with it (D34). A notice that ends the
    tenancy earlier than the renewal would still stands, and so does the end it set."""
    last = new.start_date - timedelta(days=1)
    if old.ended_on is not None and old.ended_on < last:
        return False
    await tenancies.end_for_renewal(ctx.db, old, last, ctx.user_id)
    return await withdraw_for_renewal(ctx, old.id)


async def _settling_on_old(ctx: Ctx, old_id: UUID) -> bool:
    """D4: a live deduction or a return date on the old tenancy's deposit means the money is
    being settled there. The renewal would end the old tenancy with `renewed`, where no
    move-out applies, and strand them, so activation is refused until they are undone. Read
    under the old tenancy's lock, which deductions and move-out saves also take."""
    if await deposits.returned_on(ctx.db, old_id) is not None:
        return True
    deposit = await deposit_row(ctx.db, old_id)
    return deposit is not None and await deposits.live_deductions_total(ctx.db, deposit.id) > 0


async def carry_deposit(ctx: Ctx, old_id: UUID, new_id: UUID) -> bool:
    """D4: copy the old deposit record (not its files) once the new tenancy is active."""
    old = await deposit_row(ctx.db, old_id, for_update=True)
    if old is None or old.purged_at is not None:
        return False
    if await deposit_row(ctx.db, new_id) is not None:
        return False
    await ctx.db.execute(
        insert(TenancyDeposit).values(
            agency_id=ctx.agency_id,
            tenancy_id=new_id,
            amount_pence=old.amount_pence,
            received_on=old.received_on,
            held_by=old.held_by,
            scheme_name=old.scheme_name,
            reference=old.reference,
            protected_on=old.protected_on,
            information_given_on=old.information_given_on,
            note=old.note,
            created_by=ctx.user_id,
            updated_by=ctx.user_id,
            carried_from_tenancy_id=old_id,
        )
    )
    return True


async def after_activation(ctx: Ctx, new_id: UUID, old: repo.TenancyRow) -> None:
    """After `mark_active`: copy the deposit and audit the renewal."""
    carried = await carry_deposit(ctx, old.id, new_id)
    await _audit(
        ctx,
        "tenancy.renewed",
        old.id,
        renewed_tenancy_id=str(old.id),
        renewal_id=str(new_id),
        deposit_carried=carried,
    )
