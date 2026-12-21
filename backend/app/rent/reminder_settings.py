"""Reminder settings of a workspace and the pause of one tenancy (spec 6b, section 5).

Reminders are off until the managing side turns them on. The date they were last turned on
is kept: charges due before it never get a reminder, so turning reminders on does not send a
flood for old arrears. A pause note is for the managing side only and never goes into audit
metadata or notifications."""

from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.access.resources import require_resource
from app.access.service import audit
from app.auth.deps import Ctx
from app.core.errors import Conflict
from app.rent.models import (
    DEFAULT_AFTER_DAYS,
    DEFAULT_BEFORE_DAYS,
    DEFAULT_FINAL_DAYS,
    MAX_BEFORE_DAYS,
    MAX_PAUSE_NOTE,
    MAX_REMINDER_AGE_DAYS,
    RentAccount,
    RentReminderSettings,
)
from app.rent.schemas import ReminderPauseIn, ReminderSettingsIn, ReminderSettingsOut
from app.rent.service import PURGED, TENANCY, _lock, _no_control_characters, _tracked
from app.viewings.rules import invalid, london_today

BEFORE_RANGE = f"Choose between 1 and {MAX_BEFORE_DAYS} days"
AFTER_RANGE = f"Choose between 1 and {MAX_REMINDER_AGE_DAYS - 1} days"
FINAL_RANGE = f"Choose between 2 and {MAX_REMINDER_AGE_DAYS} days"
FINAL_ORDER = "The last reminder must come later than the first one after the due date"
PAUSE_NOTE_LENGTH = f"Enter up to {MAX_PAUSE_NOTE} characters"


def _out(row: RentReminderSettings | None) -> ReminderSettingsOut:
    if row is None:
        return ReminderSettingsOut(
            enabled=False,
            before_days=DEFAULT_BEFORE_DAYS,
            after_days=DEFAULT_AFTER_DAYS,
            final_days=DEFAULT_FINAL_DAYS,
            enabled_on=None,
        )
    return ReminderSettingsOut(
        enabled=row.enabled,
        before_days=row.before_days,
        after_days=row.after_days,
        final_days=row.final_days,
        enabled_on=row.enabled_on,
    )


async def _row(ctx: Ctx) -> RentReminderSettings | None:
    stmt = select(RentReminderSettings).where(RentReminderSettings.agency_id == ctx.agency_id)
    return (await ctx.db.execute(stmt)).scalar_one_or_none()


async def get_settings(ctx: Ctx) -> ReminderSettingsOut:
    return _out(await _row(ctx))


def _days(field: str, value: int | None, low: int, high: int, message: str) -> int:
    if value is None or not low <= value <= high:
        raise invalid(field, message, value)
    return value


async def save_settings(ctx: Ctx, body: ReminderSettingsIn) -> ReminderSettingsOut:
    before = _days("before_days", body.before_days, 1, MAX_BEFORE_DAYS, BEFORE_RANGE)
    after = _days("after_days", body.after_days, 1, MAX_REMINDER_AGE_DAYS - 1, AFTER_RANGE)
    final = _days("final_days", body.final_days, 2, MAX_REMINDER_AGE_DAYS, FINAL_RANGE)
    if final <= after:
        raise invalid("final_days", FINAL_ORDER, final)
    # Make the row once, then lock it, so two saves at once run one after the other.
    await ctx.db.execute(
        pg_insert(RentReminderSettings)
        .values(agency_id=ctx.agency_id, updated_by=ctx.user_id)
        .on_conflict_do_nothing(index_elements=["agency_id"])
    )
    current = (
        await ctx.db.execute(
            select(RentReminderSettings)
            .where(RentReminderSettings.agency_id == ctx.agency_id)
            .with_for_update()
        )
    ).scalar_one()
    wanted = (body.enabled, before, after, final)
    if (current.enabled, current.before_days, current.after_days, current.final_days) == wanted:
        return _out(current)
    turned_on = body.enabled and not current.enabled
    await ctx.db.execute(
        update(RentReminderSettings)
        .where(RentReminderSettings.agency_id == ctx.agency_id)
        .values(
            enabled=body.enabled,
            before_days=before,
            after_days=after,
            final_days=final,
            enabled_on=london_today() if turned_on else current.enabled_on,
            updated_by=ctx.user_id,
            updated_at=func.now(),
        )
    )
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action="rent.reminder_settings",
        outcome="allowed",
        target_type="agency",
        target_id=str(ctx.agency_id),
        metadata={
            "enabled": body.enabled,
            "before_days": before,
            "after_days": after,
            "final_days": final,
        },
    )
    await ctx.db.refresh(current)
    return _out(current)


async def set_pause(ctx: Ctx, tenancy_id: UUID, body: ReminderPauseIn) -> None:
    """Pause (with an optional note) or resume reminders for one tracked tenancy. Saving the
    state it already has changes nothing."""
    await require_resource(ctx, TENANCY, tenancy_id)
    note = body.note.strip() if body.paused else ""
    if len(note) > MAX_PAUSE_NOTE:
        raise invalid("note", PAUSE_NOTE_LENGTH, None)
    _no_control_characters("note", note, allowed="\n\r\t")
    account = _tracked(await _lock(ctx, tenancy_id))
    if account.purged:  # pragma: no cover - _tracked refuses a purged account
        raise Conflict(PURGED)
    if (account.reminders_paused, account.reminders_pause_note) == (body.paused, note):
        return
    values: dict[str, object] = {"reminders_pause_note": note}
    if body.paused and not account.reminders_paused:
        values |= {"reminders_paused_at": func.now(), "reminders_paused_by": ctx.user_id}
    elif not body.paused:
        values |= {"reminders_paused_at": None, "reminders_paused_by": None}
    await ctx.db.execute(
        update(RentAccount).where(RentAccount.tenancy_id == tenancy_id).values(**values)
    )
    if body.paused != account.reminders_paused:
        await audit(
            ctx.db,
            agency_id=ctx.agency_id,
            actor_user_id=ctx.user_id,
            action="rent.reminders_pause" if body.paused else "rent.reminders_resume",
            outcome="allowed",
            target_type=TENANCY,
            target_id=str(tenancy_id),
        )
