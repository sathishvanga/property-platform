"""Notices, the move-out record and the forwarding address (spec 9, D9 to D13).

A notice is recorded on an active tenancy and sets its scheduled end through
`app.tenancies.service.end` (reason `notice_given`); withdrawing it cancels that end while
the tenancy is still active. One live notice per tenancy; a notice is never edited. The app
never says whether a notice meets any requirement.

The move-out record (one per tenancy) is open while the tenancy is active with a last day, or
ended and not archived, and never for a tenancy ended by a renewal. Last save wins; every save
that changes something is audited with the changed field names only. The forwarding address
is seen by the managing side and the tenants of the tenancy only, and blanked
`move_out_forwarding_days` after the last day (the daily job) or when a tenant of the tenancy
is erased. Lock order: property, tenancy (both by `_locked`), then the notice or the move-out
record."""

from datetime import date, timedelta
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import exists, func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.access.resources import require_resource
from app.access.service import audit
from app.auth.deps import Ctx
from app.cases.counters import format_reference
from app.cases.people import managing_label
from app.core.config import get_settings
from app.core.errors import Conflict, NotFound
from app.inspections.repository import latest_move_inspection
from app.move_out.models import (
    END_CHANGED,
    GIVEN_BY,
    MAX_ADDRESS,
    MAX_KEYS_NOTE,
    MAX_METER_READINGS,
    MAX_NOTE,
    NOTICE_RENEWED,
    MoveOut,
    TenancyNotice,
)
from app.move_out.schemas import (
    CheckOutOut,
    ForwardingIn,
    ForwardingOut,
    MoveOutIn,
    MoveOutOut,
    NoticeIn,
    NoticeOut,
    ReasonIn,
    WithdrawnNoticeOut,
)
from app.properties.repository import lock_property
from app.rent import repository as rent_repo
from app.rent.deposits import carried_over
from app.rent.deposits import get_row as deposit_row
from app.rent.service import _no_control_characters
from app.tenancies import repository as repo
from app.tenancies import service as tenancies
from app.tenancies.models import TenancyTenant
from app.tenancies.schemas import TenancyEndIn
from app.viewings.rules import LONDON, invalid, london_today

KIND = "tenancy"
NOTICE_NOT_ACTIVE = "A notice can only be recorded on an active tenancy"
NOTICE_EXISTS = "This tenancy already has a notice. Withdraw it first."
NO_NOTICE = "This tenancy has no notice to withdraw"
WITHDRAW_ENDED = "A notice cannot be withdrawn after the tenancy has ended"
NOT_OPEN = "Move-out details can be recorded once the tenancy has a last day"
RENEWED = "This tenancy was renewed: nobody is moving out"
PURGED = "This move-out record was removed under the retention policy"
RECORD_DEPOSIT_FIRST = "Record the deposit first"
CARRIED = "The deposit was carried over to the renewal"
CHOOSE_GIVEN_BY = "Choose who gave notice"
GIVE_GIVEN_ON = "Enter the date the notice was given"
FUTURE_NOTICE = "A notice cannot be dated in the future"
NOTICE_BEFORE_START = "The notice cannot be dated before the tenancy started"
GIVE_LAST_DAY = "Enter the last day the notice gives"
LAST_BEFORE_GIVEN = "The last day cannot be before the notice was given"
LAST_BEFORE_START = "The last day cannot be before the tenancy started"
MOVE_OUT_BEFORE_START = "The move-out date cannot be before the tenancy started"
FUTURE_DATE = "A date cannot be in the future"
RETURNED_BEFORE_LAST_DAY = "The return date cannot be before the tenancy's last day"
LAST_DAY_TOO_LATE = "The last day cannot be more than 2 years ahead"
NOTICE_YEARS_AHEAD = 2
# What a tenant reads after "Last changed by" for a tenant's change (D31).
CHANGED_BY_YOU = "you"
CHANGED_BY_TENANT = "Tenant"
END_CANCELLED = "The last day was cancelled with the End tenancy form"
LENGTH_500 = "Enter up to 500 characters"
LENGTH_200 = "Enter up to 200 characters"
GIVE_ADDRESS = "Enter the forwarding address"
GIVE_REASON = "Give a reason"
FIELDS = (
    "move_out_on",
    "keys_returned_on",
    "keys_note",
    "meters_read_on",
    "meter_readings",
    "deposit_response",
    "deposit_returned_on",
    "note",
)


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


def _text(field: str, value: str, limit: int, message: str) -> str:
    value = value.strip()
    if len(value) > limit:
        raise invalid(field, message, None)
    _no_control_characters(field, value, allowed="\n\r\t")
    return value


def _past(field: str, value: date | None, today: date) -> date | None:
    if value is not None and value > today:
        raise invalid(field, FUTURE_DATE, value.isoformat())
    return value


def _years_after(day: date, years: int) -> date:
    try:
        return day.replace(year=day.year + years)
    except ValueError:  # 29 February
        return day.replace(year=day.year + years, day=28)


def open_for_move_out(row: repo.TenancyRow) -> bool:
    if row.archived_at is not None or row.end_reason == "renewed":
        return False
    return (row.status == "active" and row.ended_on is not None) or row.status == "ended"


def writable(row: repo.TenancyRow) -> None:
    tenancies.refuse_archived(row)
    if row.end_reason == "renewed":
        raise Conflict(RENEWED)
    if not open_for_move_out(row):
        raise Conflict(NOT_OPEN)


async def get_row(
    db: AsyncSession, tenancy_id: UUID, *, for_update: bool = False
) -> MoveOut | None:
    stmt = select(MoveOut).where(MoveOut.tenancy_id == tenancy_id)
    if for_update:
        stmt = stmt.with_for_update()
    return (await db.execute(stmt)).scalar_one_or_none()


async def live_notice(
    db: AsyncSession, tenancy_id: UUID, *, for_update: bool = False
) -> TenancyNotice | None:
    stmt = select(TenancyNotice).where(
        TenancyNotice.tenancy_id == tenancy_id, TenancyNotice.withdrawn_at.is_(None)
    )
    if for_update:
        stmt = stmt.with_for_update()
    return (await db.execute(stmt)).scalar_one_or_none()


async def _locked_as_tenant(ctx: Ctx, tenancy_id: UUID) -> repo.TenancyRow:
    """The same locks as `tenancies._locked` (property, then tenancy) for a caller who may see
    the tenancy but not the property (a tenant giving a forwarding address); the tenancy
    resolver check is the caller's."""
    found = await repo.get_tenancy(ctx.db, tenancy_id)
    if found is None:  # pragma: no cover - tenancies with a move-out are never deleted
        raise NotFound("tenancy not found")
    await lock_property(ctx.db, found.property_id)
    row = await repo.get_tenancy(ctx.db, tenancy_id, for_update=True)
    if row is None:  # pragma: no cover
        raise NotFound("tenancy not found")
    return row


async def is_tenant_of(db: AsyncSession, tenancy_id: UUID, user_id: UUID) -> bool:
    stmt = select(
        exists().where(TenancyTenant.tenancy_id == tenancy_id, TenancyTenant.user_id == user_id)
    )
    return bool((await db.execute(stmt)).scalar_one())


# ---- Notices (D9) ---------------------------------------------------------------------------


def _check_notice(ctx: Ctx, body: NoticeIn, row: repo.TenancyRow, today: date) -> dict[str, Any]:
    allowed = GIVEN_BY if ctx.agency_kind == "agency" else ("tenant", "landlord")
    if body.given_by not in allowed:
        raise invalid("given_by", CHOOSE_GIVEN_BY, body.given_by or None)
    if body.given_on is None:
        raise invalid("given_on", GIVE_GIVEN_ON, None)
    if body.given_on > today:
        raise invalid("given_on", FUTURE_NOTICE, body.given_on.isoformat())
    if body.given_on < row.start_date:
        raise invalid("given_on", NOTICE_BEFORE_START, body.given_on.isoformat())
    if body.last_day is None:
        raise invalid("last_day", GIVE_LAST_DAY, None)
    if body.last_day < body.given_on:
        raise invalid("last_day", LAST_BEFORE_GIVEN, body.last_day.isoformat())
    if body.last_day < row.start_date:
        raise invalid("last_day", LAST_BEFORE_START, body.last_day.isoformat())
    if body.last_day > _years_after(today, NOTICE_YEARS_AHEAD):  # a typing error, say 2099
        raise invalid("last_day", LAST_DAY_TOO_LATE, body.last_day.isoformat())
    return {
        "given_by": body.given_by,
        "given_on": body.given_on,
        "last_day": body.last_day,
        "note": _text("note", body.note, MAX_NOTE, LENGTH_500),
    }


async def record_notice(ctx: Ctx, tenancy_id: UUID, body: NoticeIn) -> UUID:
    """Record the notice and set the scheduled end; the router sends the notifications
    (`notify.notice_changed`) and commits."""
    row = await tenancies._locked(ctx, tenancy_id)
    tenancies.refuse_archived(row)
    values = _check_notice(ctx, body, row, london_today())
    if row.status != "active":
        raise Conflict(NOTICE_NOT_ACTIVE)
    if row.end_reason == "renewed":  # the renewal already sets its last day (D3)
        raise Conflict(RENEWED)
    if await tenancies._renewed(ctx, row):  # an earlier end kept by an active renewal
        raise Conflict(tenancies.RENEWED_END)
    if await live_notice(ctx.db, tenancy_id, for_update=True) is not None:
        raise Conflict(NOTICE_EXISTS)
    notice_id: UUID = (
        await ctx.db.execute(
            insert(TenancyNotice)
            .values(
                agency_id=ctx.agency_id, tenancy_id=tenancy_id, recorded_by=ctx.user_id, **values
            )
            .returning(TenancyNotice.id)
        )
    ).scalar_one()
    # The existing scheduled end (spec 9, D9): a later day is scheduled, today or earlier ends
    # the tenancy now; overlap and rent rules are end()'s own.
    await tenancies.end(
        ctx, tenancy_id, TenancyEndIn(ended_on=values["last_day"], end_reason="notice_given")
    )
    await _audit(
        ctx,
        "move_out.notice",
        tenancy_id,
        notice_id=str(notice_id),
        given_by=values["given_by"],
        given_on=values["given_on"].isoformat(),
        last_day=values["last_day"].isoformat(),
    )
    return notice_id


async def withdraw_notice(ctx: Ctx, tenancy_id: UUID, body: ReasonIn) -> UUID:
    reason = body.reason.strip()
    if not reason:
        raise invalid("reason", GIVE_REASON, None)
    reason = _text("reason", reason, MAX_NOTE, LENGTH_500)
    row = await tenancies._locked(ctx, tenancy_id)
    tenancies.refuse_archived(row)
    notice = await live_notice(ctx.db, tenancy_id, for_update=True)
    if notice is None:
        raise Conflict(NO_NOTICE)
    if row.status != "active":
        raise Conflict(WITHDRAW_ENDED)
    await ctx.db.execute(
        update(TenancyNotice)
        .where(TenancyNotice.id == notice.id)
        .values(withdrawn_at=func.now(), withdrawn_by=ctx.user_id, withdrawal_reason=reason)
    )
    # Only the end this notice set is cancelled; an end changed since stays.
    if row.ended_on == notice.last_day and row.end_reason == "notice_given":
        await tenancies.cancel_end(ctx, tenancy_id)
    await _audit(ctx, "move_out.notice_withdraw", tenancy_id, notice_id=str(notice.id))
    return notice.id


async def withdraw_for_renewal(ctx: Ctx, tenancy_id: UUID) -> bool:
    """Spec 9, D34: a renewal has just ended this tenancy (the caller holds the property and
    the tenancy), so a live notice, whoever gave it, is withdrawn with a fixed reason. Returns
    True when there was one."""
    notice = await live_notice(ctx.db, tenancy_id, for_update=True)
    if notice is None:
        return False
    await ctx.db.execute(
        update(TenancyNotice)
        .where(TenancyNotice.id == notice.id)
        .values(withdrawn_at=func.now(), withdrawn_by=ctx.user_id, withdrawal_reason=NOTICE_RENEWED)
    )
    await _audit(
        ctx, "move_out.notice_withdraw", tenancy_id, notice_id=str(notice.id), by_renewal=True
    )
    return True


async def _can_withdraw(ctx: Ctx, row: repo.TenancyRow, notice: TenancyNotice) -> bool:
    """Whether `withdraw_notice` would be accepted: withdrawing cancels the end the notice set,
    which is refused once another tenancy starts after it (D35)."""
    if row.status != "active":
        return False
    if row.ended_on != notice.last_day or row.end_reason != "notice_given":
        return True
    return await tenancies.end_can_be_cancelled(ctx, row)


async def follow_end_form(ctx: Ctx, tenancy_id: UUID) -> Literal["replaced", "withdrawn"] | None:
    """Spec 9, D27: after the End tenancy form changed or cancelled the last day (the caller
    holds the property and the tenancy), a live notice naming another last day no longer
    applies, so the notice and the scheduled end never disagree. The row is kept as evidence.
    With another last day the notice is `replaced`: it was given, and nobody withdrew it. With
    the end cancelled it is `withdrawn`. None when the notice still stands or there is none."""
    notice = await live_notice(ctx.db, tenancy_id, for_update=True)
    if notice is None:
        return None
    row = await repo.get_tenancy(ctx.db, tenancy_id)
    if row is None:  # pragma: no cover - the caller just locked it
        raise NotFound("tenancy not found")
    if row.ended_on == notice.last_day:
        return None
    replaced = row.ended_on is not None
    await ctx.db.execute(
        update(TenancyNotice)
        .where(TenancyNotice.id == notice.id)
        .values(
            withdrawn_at=func.now(),
            withdrawn_by=ctx.user_id,
            withdrawal_reason=END_CHANGED if replaced else END_CANCELLED,
        )
    )
    action = "move_out.notice_replace" if replaced else "move_out.notice_withdraw"
    await _audit(ctx, action, tenancy_id, notice_id=str(notice.id), by_end_form=True)
    return "replaced" if replaced else "withdrawn"


# ---- The move-out record (D10, D14) ---------------------------------------------------------


async def _check(
    ctx: Ctx, body: MoveOutIn, row: repo.TenancyRow, today: date, current: MoveOut | None
) -> dict[str, Any]:
    if body.move_out_on is not None and body.move_out_on < row.start_date:
        raise invalid("move_out_on", MOVE_OUT_BEFORE_START, body.move_out_on.isoformat())
    values: dict[str, Any] = {
        "move_out_on": body.move_out_on,
        "keys_returned_on": _past("keys_returned_on", body.keys_returned_on, today),
        "keys_note": _text("keys_note", body.keys_note, MAX_KEYS_NOTE, LENGTH_200),
        "meters_read_on": _past("meters_read_on", body.meters_read_on, today),
        "meter_readings": _text(
            "meter_readings", body.meter_readings, MAX_METER_READINGS, LENGTH_500
        ),
        "deposit_response": body.deposit_response,
        "deposit_returned_on": _past("deposit_returned_on", body.deposit_returned_on, today),
        "note": _text("note", body.note, MAX_NOTE, LENGTH_500),
    }
    returned_on = values["deposit_returned_on"]
    if returned_on is not None:
        deposit = await deposit_row(ctx.db, row.id)
        if deposit is None or deposit.purged_at is not None:
            raise invalid("deposit_returned_on", RECORD_DEPOSIT_FIRST, None)
        # D4: the deposit now sits on the renewal; it is returned at the final move-out.
        if await carried_over(ctx.db, row.id):
            raise invalid("deposit_returned_on", CARRIED, None)
    if returned_on is not None and (current is None or current.deposit_returned_on != returned_on):
        # Spec 9, D26: the balance is returned on or after the tenancy's last day, never before
        # it (so never before the start), and never while the tenancy has no last day.
        if row.ended_on is None:
            raise Conflict(NOT_OPEN)
        if returned_on < row.ended_on:
            raise invalid("deposit_returned_on", RETURNED_BEFORE_LAST_DAY, returned_on.isoformat())
    return values


async def save(ctx: Ctx, tenancy_id: UUID, body: MoveOutIn) -> bool:
    """Record or change the move-out details. Returns True when a deposit return date was
    newly recorded (B-6 notifies the tenants then)."""
    row = await tenancies._locked(ctx, tenancy_id)
    writable(row)
    current = await get_row(ctx.db, tenancy_id, for_update=True)
    values = await _check(ctx, body, row, london_today(), current)
    if current is None:
        changed = [f for f in FIELDS if values[f] not in (None, "", "not_recorded")]
        if not changed:
            return False
        await ctx.db.execute(
            insert(MoveOut).values(
                agency_id=ctx.agency_id,
                tenancy_id=tenancy_id,
                created_by=ctx.user_id,
                updated_by=ctx.user_id,
                **values,
            )
        )
        await _audit(ctx, "move_out.save", tenancy_id, change="recorded", fields=changed)
        return values["deposit_returned_on"] is not None
    if current.purged_at is not None:
        raise Conflict(PURGED)
    changed = [f for f in FIELDS if getattr(current, f) != values[f]]
    if not changed:
        return False
    await ctx.db.execute(
        update(MoveOut)
        .where(MoveOut.id == current.id)
        .values(updated_by=ctx.user_id, updated_at=func.now(), **values)
    )
    await _audit(ctx, "move_out.save", tenancy_id, change="changed", fields=changed)
    return current.deposit_returned_on is None and values["deposit_returned_on"] is not None


# ---- The forwarding address (D13) -----------------------------------------------------------


async def give_address(ctx: Ctx, tenancy_id: UUID, body: ForwardingIn) -> None:
    address = _text("address", body.address, MAX_ADDRESS, LENGTH_500)
    if not address:
        raise invalid("address", GIVE_ADDRESS, None)
    await require_resource(ctx, KIND, tenancy_id)
    if not ctx.has("move_out.manage") and not await is_tenant_of(ctx.db, tenancy_id, ctx.user_id):
        raise NotFound("tenancy not found")  # a landlord with a tenant role elsewhere, say
    row = await _locked_as_tenant(ctx, tenancy_id)
    writable(row)
    current = await get_row(ctx.db, tenancy_id, for_update=True)
    forwarding = {
        "forwarding_address": address,
        "forwarding_given_on": london_today(),
        "forwarding_given_by": ctx.user_id,
        "forwarding_blanked_at": None,
    }
    if current is None:
        await ctx.db.execute(
            insert(MoveOut).values(
                agency_id=ctx.agency_id,
                tenancy_id=tenancy_id,
                created_by=ctx.user_id,
                updated_by=ctx.user_id,
                **forwarding,
            )
        )
    else:
        if current.purged_at is not None:
            raise Conflict(PURGED)
        if current.forwarding_address == address:
            return
        await ctx.db.execute(
            update(MoveOut)
            .where(MoveOut.id == current.id)
            .values(updated_by=ctx.user_id, updated_at=func.now(), **forwarding)
        )
    await _audit(ctx, "move_out.forwarding", tenancy_id, change="given")


async def blank_forwarding_for_person(ctx: Ctx, user_id: UUID) -> int:
    """At erasure (D21): blank the forwarding address of every move-out of a tenancy the person
    is a tenant of, in the caller's transaction and workspace scope; one audit row per tenancy
    (D20, ids only)."""
    of_person = select(TenancyTenant.tenancy_id).where(TenancyTenant.user_id == user_id)
    done = await ctx.db.execute(
        update(MoveOut)
        .where(MoveOut.tenancy_id.in_(of_person), MoveOut.forwarding_address != "")
        .values(
            forwarding_address="",
            forwarding_given_on=None,
            forwarding_given_by=None,
            forwarding_blanked_at=func.now(),
        )
        .returning(MoveOut.tenancy_id)
    )
    blanked = sorted(done.scalars().all())
    for tenancy_id in blanked:
        await _audit(ctx, "move_out.forwarding", tenancy_id, change="blanked")
    return len(blanked)


def kept_until(last_day: date | None) -> date | None:
    if last_day is None:
        return None
    return last_day + timedelta(days=get_settings().move_out_forwarding_days)


# ---- Reading ---------------------------------------------------------------------------------


async def withdrawn_notices(db: AsyncSession, tenancy_id: UUID) -> list[WithdrawnNoticeOut]:
    london = func.timezone("Europe/London", TenancyNotice.withdrawn_at)
    rows = await db.execute(
        select(
            TenancyNotice.given_on,
            TenancyNotice.last_day,
            func.date(london),
            func.coalesce(TenancyNotice.withdrawal_reason == END_CHANGED, False),
        )
        .where(TenancyNotice.tenancy_id == tenancy_id, TenancyNotice.withdrawn_at.is_not(None))
        .order_by(TenancyNotice.withdrawn_at, TenancyNotice.id)
    )
    return [
        WithdrawnNoticeOut(given_on=g, last_day=last, withdrawn_on=w, replaced=replaced)
        for g, last, w, replaced in rows.all()
    ]


async def _name(ctx: Ctx, user_id: UUID | None) -> str | None:
    if user_id is None:
        return None
    if ctx.role_key == "tenant":
        return managing_label(ctx)
    return (await rent_repo.user_names(ctx.db, {user_id})).get(user_id, "")


async def _changed_by(ctx: Ctx, tenancy_id: UUID, user_id: UUID | None) -> str | None:
    """Who changed the move-out record last (spec 9, D28 and D31). The managing side reads the
    name. A tenant reads a label, never a name, and one that says who it really was: "you" for
    their own change, "Tenant" for another tenant of the tenancy (the forwarding address is a
    tenant's one change), otherwise the managing side's label."""
    if user_id is None:
        return None
    if ctx.role_key != "tenant":
        return (await rent_repo.user_names(ctx.db, {user_id})).get(user_id, "")
    if user_id == ctx.user_id:
        return CHANGED_BY_YOU
    if await is_tenant_of(ctx.db, tenancy_id, user_id):
        return CHANGED_BY_TENANT
    return managing_label(ctx)


async def get(ctx: Ctx, tenancy_id: UUID) -> MoveOutOut:
    from app.move_out import deductions  # noqa: PLC0415 - it builds on this module

    await require_resource(ctx, KIND, tenancy_id)
    row = await repo.get_tenancy(ctx.db, tenancy_id)
    if row is None:  # pragma: no cover - the resolver just saw it
        raise NotFound("tenancy not found")
    manage = ctx.has("move_out.manage")
    tenant = await is_tenant_of(ctx.db, tenancy_id, ctx.user_id)
    record = await get_row(ctx.db, tenancy_id)
    notice = await live_notice(ctx.db, tenancy_id)
    opened = open_for_move_out(row)
    check_out = await latest_move_inspection(ctx.db, tenancy_id, "check_out")
    forwarding = None
    if manage or tenant:
        forwarding = ForwardingOut(
            address=record.forwarding_address if record else "",
            given_on=record.forwarding_given_on if record else None,
            kept_until=kept_until(row.ended_on),
            blanked=record is not None and record.forwarding_blanked_at is not None,
        )
    deposit = await deductions.summary(ctx, row, record, manage)
    full = manage or tenant  # D28: landlords see the date only
    return MoveOutOut(
        tenancy_id=tenancy_id,
        tenancy_status=row.status,
        archived=row.archived_at is not None,
        last_day=row.ended_on,
        end_reason=row.end_reason,
        open=opened,
        renewed=row.end_reason == "renewed",
        notice=NoticeOut(
            id=notice.id,
            given_by=notice.given_by,
            given_on=notice.given_on,
            last_day=notice.last_day,
            note=notice.note,
            recorded_by=await _name(ctx, notice.recorded_by) or "",
            recorded_at=notice.recorded_at,
        )
        if notice
        else None,
        withdrawn_notices=await withdrawn_notices(ctx.db, tenancy_id),
        notice_period_days=row.notice_period_days,
        move_out_on=record.move_out_on if record else None,
        keys_returned_on=record.keys_returned_on if record else None,
        keys_note=record.keys_note if record else "",
        meters_read_on=record.meters_read_on if record else None,
        meter_readings=record.meter_readings if record else "",
        note=record.note if record else "",
        forwarding=forwarding,
        check_out=CheckOutOut(
            inspection_id=check_out.id,
            reference=format_reference("inspection", check_out.reference_no),
            status=check_out.status,
            planned_on=check_out.planned_on,
            completed_at=check_out.completed_at,
            shared_with_tenants=check_out.shared_with_tenants,
        )
        if check_out
        else None,
        deposit=deposit,
        updated_by=await _changed_by(ctx, tenancy_id, record.updated_by)
        if record and full
        else None,
        updated_at=record.updated_at if record and full else None,
        updated_on=record.updated_at.astimezone(LONDON).date() if record else None,
        today=london_today(),
        can_edit=manage and opened and (record is None or record.purged_at is None),
        can_give_address=(manage or (tenant and ctx.has("move_out.give_address"))) and opened,
        can_record_notice=manage
        and row.status == "active"
        and row.archived_at is None
        and notice is None
        and not await tenancies._renewed(ctx, row),
        can_withdraw_notice=manage and notice is not None and await _can_withdraw(ctx, row, notice),
        can_archive=manage and row.status == "ended" and row.archived_at is None,
    )
