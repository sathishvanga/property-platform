from collections.abc import AsyncIterator
from uuid import UUID

from fastapi import Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import Settings


def build_engine(url: str, settings: Settings) -> AsyncEngine:
    return create_async_engine(
        url,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        pool_pre_ping=True,
        pool_recycle=1800,
        hide_parameters=True,
    )


def build_sessionmaker(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


async def get_db(request: Request) -> AsyncIterator[AsyncSession]:
    """One transaction per request. Writers commit explicitly; the rest is rolled back."""
    maker: async_sessionmaker[AsyncSession] = request.app.state.sessionmaker
    async with maker() as session:
        await session.begin()
        try:
            yield session
        finally:
            if session.in_transaction():
                await session.rollback()


async def set_db_scope(
    session: AsyncSession, *, agency_id: UUID | None = None, user_id: UUID | None = None
) -> None:
    """Transaction-local settings read by the row-level security policies."""
    if agency_id is not None:
        await session.execute(
            text("SELECT set_config('app.agency_id', :v, true)"), {"v": str(agency_id)}
        )
    if user_id is not None:
        await session.execute(
            text("SELECT set_config('app.user_id', :v, true)"), {"v": str(user_id)}
        )
