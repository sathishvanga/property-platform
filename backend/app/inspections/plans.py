"""Inspection plans and due dates (spec D6, 5.1 and 7.6). A plan only produces a due date: it
never schedules a visit or sends a notice."""

import calendar
from datetime import date, timedelta
from uuid import UUID

from sqlalchemy import ColumnElement, and_, exists, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.inspections.models import Inspection, InspectionPlan, InspectionReport

# Completing one of these restarts the plan's interval (D6); a check-out does not.
PLAN_PURPOSES = ("routine", "check_in")


def add_months(day: date, months: int) -> date:
    """The same day `months` later, or the month's last day when it is shorter."""
    index = day.month - 1 + months
    year, month = day.year + index // 12, index % 12 + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


async def last_completed_on(db: AsyncSession, property_id: UUID) -> date | None:
    """The date the latest completed routine or check-in inspection of the property was
    carried out (its first published version)."""
    found: date | None = (
        await db.execute(
            select(func.max(InspectionReport.conducted_on))
            .join(Inspection, Inspection.id == InspectionReport.inspection_id)
            .where(
                Inspection.property_id == property_id,
                Inspection.status == "completed",
                Inspection.purpose.in_(PLAN_PURPOSES),
                InspectionReport.version_no == 1,
            )
        )
    ).scalar_one()
    return found


def next_due(interval: int | None, starts_on: date | None, last: date | None) -> date | None:
    """The start date until an inspection is completed, then that date plus the interval; never
    before the start date."""
    if interval is None or starts_on is None:
        return None
    if last is None:
        return starts_on
    return max(starts_on, add_months(last, interval))


async def save_plan(
    db: AsyncSession,
    agency_id: UUID,
    property_id: UUID,
    interval: int | None,
    starts_on: date | None,
    user_id: UUID,
) -> None:
    due = next_due(interval, starts_on, await last_completed_on(db, property_id))
    values = {
        "interval_months": interval,
        "starts_on": starts_on,
        "next_due_on": due,
        "updated_by": user_id,
        "updated_at": func.now(),
    }
    await db.execute(
        pg_insert(InspectionPlan)
        .values(agency_id=agency_id, property_id=property_id, **values)
        .on_conflict_do_update(index_elements=["agency_id", "property_id"], set_=values)
    )


async def recompute_due(db: AsyncSession, property_id: UUID) -> None:
    """After a first publication of a routine or check-in inspection (spec 7.4)."""
    plan = (
        await db.execute(
            select(InspectionPlan.interval_months, InspectionPlan.starts_on)
            .where(InspectionPlan.property_id == property_id)
            .with_for_update()
        )
    ).one_or_none()
    if plan is None or plan[0] is None:
        return
    due = next_due(plan[0], plan[1], await last_completed_on(db, property_id))
    await db.execute(
        update(InspectionPlan)
        .where(InspectionPlan.property_id == property_id)
        .values(next_due_on=due, updated_at=func.now())
    )


def overdue_plan(today: date) -> ColumnElement[bool]:
    """A plan whose due date is before today with no scheduled visit on or after it (spec 7.6
    (a)). A completed routine or check-in inspection moves the due date itself."""
    arranged = exists().where(
        Inspection.property_id == InspectionPlan.property_id,
        Inspection.status == "scheduled",
        Inspection.planned_on >= InspectionPlan.next_due_on,
    )
    return and_(InspectionPlan.next_due_on < today, ~arranged)


def upcoming_until(today: date) -> date:
    return today + timedelta(days=14)
