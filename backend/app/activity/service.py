"""The activity feed (spec D1): a read model over rows modules already keep, newest first."""

from datetime import date, datetime, time, timedelta
from typing import Any
from uuid import UUID

from fastapi.exceptions import RequestValidationError
from sqlalchemy import literal, tuple_, union_all
from sqlalchemy.sql import select

from app.access.resources import require_resource
from app.activity.schemas import ActivityOut, Category
from app.activity.sources import COLUMNS, selects_for
from app.activity.wording import ActivityRow, text_for
from app.auth.deps import Ctx
from app.core.pagination import Page, decode_cursor, encode_cursor
from app.properties.models import Property
from app.viewings.rules import LONDON

DATE_ORDER = "The start date must be on or before the end date"


def _london_midnight(day: date) -> datetime:
    return datetime.combine(day, time(0), LONDON)


async def list_activity(
    ctx: Ctx,
    *,
    property_id: UUID | None,
    tenancy_id: UUID | None,
    category: Category | None,
    date_from: date | None,
    date_to: date | None,
    limit: int,
    cursor: str | None,
) -> Page[ActivityOut]:
    if date_from and date_to and date_from > date_to:
        raise RequestValidationError(
            [{"type": "value_error", "loc": ("query", "date_from"), "msg": DATE_ORDER}]
        )
    after = decode_cursor(cursor) if cursor else None
    # A scope the caller cannot see is a 404, as on the record's own page (spec D11).
    if property_id is not None:
        await require_resource(ctx, "property", property_id)
    if tenancy_id is not None:
        await require_resource(ctx, "tenancy", tenancy_id)
    selects = selects_for(ctx, category)
    if not selects:
        return Page(items=[], next_cursor=None)

    def page_of(source: Any) -> Any:
        """One source narrowed by scope, dates and cursor, newest first, at most one page
        (spec D1): the merge below then sorts a few pages, never the whole workspace."""
        b = source.subquery()
        conds: list[Any] = []
        if property_id is not None:
            conds.append(b.c.property_id == property_id)
        if tenancy_id is not None:
            conds.append(b.c.tenancy_id == tenancy_id)
        if date_from is not None:
            conds.append(b.c.occurred_at >= _london_midnight(date_from))
        if date_to is not None:
            conds.append(b.c.occurred_at < _london_midnight(date_to + timedelta(days=1)))
        if after is not None:
            conds.append(
                tuple_(b.c.occurred_at, b.c.id) < tuple_(literal(after[0]), literal(after[1]))
            )
        return (
            select(*(b.c[name] for name in COLUMNS))
            .where(*conds)
            .order_by(b.c.occurred_at.desc(), b.c.id.desc())
            .limit(limit + 1)
        )

    feed = union_all(*(page_of(s) for s in selects)).subquery("feed")
    c = feed.c
    stmt: Any = (
        select(*(c[name] for name in COLUMNS), Property.address_line1)
        .join(Property, Property.id == c.property_id)
        .order_by(c.occurred_at.desc(), c.id.desc())
        .limit(limit + 1)
    )
    rows = (await ctx.db.execute(stmt)).all()
    more = len(rows) > limit
    items = []
    for r in rows[:limit]:
        row = ActivityRow(*r[: len(COLUMNS)])
        items.append(
            ActivityOut(
                id=row.id,
                occurred_at=row.occurred_at,
                category=row.category,
                text=text_for(row),
                property_id=row.property_id,
                property_label=r[-1],
                tenancy_id=row.tenancy_id,
                link_kind=row.link_kind,
                link_id=row.link_id,
            )
        )
    next_cursor = encode_cursor(items[-1].occurred_at, items[-1].id) if more else None
    return Page(items=items, next_cursor=next_cursor)
