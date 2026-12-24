"""Calls to the operator functions of migration 0024. The session carries the user scope
only; each function checks that the scoped user is an operator before it reads anything."""

import json
from collections.abc import Collection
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


async def headlines(db: AsyncSession, slugs: Collection[str]) -> dict[str, str]:
    """Slug to headline, from the public copy: a listing that has left the marketplace has
    none here, so a draft's words are never shown to an operator."""
    if not slugs:
        return {}
    listing = MarketplaceListing
    rows = await db.execute(select(listing.slug, listing.headline).where(listing.slug.in_(slugs)))
    return {slug: headline for slug, headline in rows}


async def operators(db: AsyncSession) -> list[Any]:
    """Every operator with who added them. `platform_operators` and `users` are readable by
    the runtime role; nothing here crosses into a workspace."""
    rows = await db.execute(
        text(
            "SELECT po.user_id, u.full_name, u.email::text AS email, po.created_at, "
            "g.full_name AS granted_by FROM platform_operators po "
            "JOIN users u ON u.id = po.user_id "
            "LEFT JOIN users g ON g.id = po.granted_by_user_id "
            "ORDER BY po.created_at, po.user_id"
        )
    )
    return list(rows)


async def account(db: AsyncSession, email: str) -> Any | None:
    """id, full_name, last_login_at, erased for the exact email, or None."""
    return (
        await db.execute(
            text(
                "SELECT id, full_name, last_login_at, erased_at IS NOT NULL AS erased "
                "FROM users WHERE email = :e"
            ),
            {"e": email},
        )
    ).one_or_none()


async def is_operator(db: AsyncSession, user_id: UUID) -> bool:
    found: bool = (
        await db.execute(
            text("SELECT EXISTS (SELECT 1 FROM platform_operators WHERE user_id = :u)"),
            {"u": user_id},
        )
    ).scalar_one()
    return found


async def contact(db: AsyncSession, user_id: UUID) -> Any | None:
    """email and signed_in_before of a person whose data has not been erased, or None."""
    return (
        await db.execute(
            text(
                "SELECT email::text AS email, last_login_at IS NOT NULL AS signed_in_before "
                "FROM users WHERE id = :u AND erased_at IS NULL"
            ),
            {"u": user_id},
        )
    ).one_or_none()
