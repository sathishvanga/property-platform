"""Shared row-level security assertions for agency-owned tables."""

from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine


async def _count(engine: AsyncEngine, table: str, *, scope: UUID | None, owner: UUID) -> int:
    async with engine.begin() as conn:
        if scope is not None:
            await conn.execute(
                text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(scope)}
            )
        return int(
            (
                await conn.execute(
                    text(f"SELECT count(*) FROM {table} WHERE agency_id = :o"),  # noqa: S608
                    {"o": owner},
                )
            ).scalar_one()
        )


async def assert_agency_isolated(
    app_engine: AsyncEngine, table: str, *, owner: UUID, other: UUID
) -> None:
    """Rows of `owner` are visible only when the transaction is scoped to `owner`."""
    assert await _count(app_engine, table, scope=owner, owner=owner) > 0
    assert await _count(app_engine, table, scope=None, owner=owner) == 0
    assert await _count(app_engine, table, scope=other, owner=owner) == 0
    async with app_engine.begin() as conn:
        total = (await conn.execute(text(f"SELECT count(*) FROM {table}"))).scalar_one()  # noqa: S608
    assert total == 0


async def assert_write_rejected(
    app_engine: AsyncEngine,
    *,
    scope: UUID,
    sql: str,
    params: dict[str, Any],
    expect: str = "row-level security",
) -> None:
    """The write fails, and the database error text contains `expect`.

    Use "row-level security" for policy rejections and "permission denied" for missing grants.
    """
    with pytest.raises(DBAPIError) as exc:
        async with app_engine.begin() as conn:
            await conn.execute(
                text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(scope)}
            )
            await conn.execute(text(sql), params)
    assert expect in str(exc.value.orig)


async def forced_rls_tables(app_engine: AsyncEngine, tables: list[str]) -> set[str]:
    async with app_engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT relname FROM pg_class WHERE relname = ANY(:t) "
                "AND relrowsecurity AND relforcerowsecurity"
            ),
            {"t": tables},
        )
        return set(rows.scalars())
