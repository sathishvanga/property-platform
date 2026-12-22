"""Calls to the operator functions of migration 0024. The session carries the user scope
only; each function checks that the scoped user is an operator before it reads anything."""

import json
from typing import Any
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db_errors import is_insufficient_privilege
from app.core.errors import Forbidden
from app.marketplace.models import MarketplaceListing


async def call(db: AsyncSession, sql: str, **params: Any) -> Any:
    """Run one `SELECT operator_...(...)` and return its value, with JSON decoded. A refusal
    word (SQLSTATE P0001) is left for the service to map; a lost operator role is a 403."""
    try:
        value = (await db.execute(text(sql), params)).scalar_one()
    except DBAPIError as exc:
        if is_insufficient_privilege(exc):
            raise Forbidden() from exc
        raise
    return json.loads(value) if isinstance(value, str | bytes) else value


async def workspace_listings(db: AsyncSession, agency_id: UUID, limit: int = 50) -> list[Any]:
    """The workspace's rows in the public copy: nothing here that the public site does not
    show, plus whether an operator has taken the listing down."""
    listing = MarketplaceListing
    rows = await db.execute(
        select(listing.slug, listing.headline, listing.town, listing.hidden_at)
        .where(listing.agency_id == agency_id)
        .order_by(listing.published_at.desc(), listing.slug)
        .limit(limit)
    )
    return list(rows)
