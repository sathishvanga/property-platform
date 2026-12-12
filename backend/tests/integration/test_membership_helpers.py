from collections.abc import AsyncIterator
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.access.service import grant_membership, remove_role_membership
from tests.factories import create_agency, create_membership, create_user

pytestmark = pytest.mark.integration


@pytest.fixture
async def session(migrated_db: dict[str, str]) -> AsyncIterator[AsyncSession]:
    engine = create_async_engine(migrated_db["app"])  # the runtime role, subject to RLS
    async with async_sessionmaker(engine)() as s:
        await s.begin()
        yield s
        await s.rollback()
    await engine.dispose()


async def _status(engine: AsyncEngine, agency: UUID, user: UUID, role: str) -> list[str]:
    async with engine.connect() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        rows = await conn.execute(
            text(
                "SELECT m.status FROM memberships m JOIN roles r ON r.id = m.role_id "
                "WHERE m.agency_id = :a AND m.user_id = :u AND r.key = :r"
            ),
            {"a": agency, "u": user, "r": role},
        )
        return list(rows.scalars())


async def test_grant_creates_active_membership_and_is_idempotent(
    session: AsyncSession, migrator_engine: AsyncEngine
) -> None:
    agency, user = await create_agency(migrator_engine), await create_user(migrator_engine)
    first = await grant_membership(
        session, agency_id=agency, user_id=user, role_key="tenant", invited_by=None
    )
    again = await grant_membership(
        session, agency_id=agency, user_id=user, role_key="tenant", invited_by=None
    )
    await session.commit()
    assert first.id == again.id
    assert (first.role_key, first.status, first.agency_id) == ("tenant", "active", agency)
    assert await _status(migrator_engine, agency, user, "tenant") == ["active"]


@pytest.mark.parametrize("existing", ["pending", "removed"])
async def test_grant_activates_pending_or_removed(
    session: AsyncSession, migrator_engine: AsyncEngine, existing: str
) -> None:
    agency, user = await create_agency(migrator_engine), await create_user(migrator_engine)
    await create_membership(migrator_engine, agency, user, "tenant", status=existing)
    m = await grant_membership(
        session, agency_id=agency, user_id=user, role_key="tenant", invited_by=None
    )
    await session.commit()
    assert m.status == "active"
    assert await _status(migrator_engine, agency, user, "tenant") == ["active"]


async def test_remove_role_membership(session: AsyncSession, migrator_engine: AsyncEngine) -> None:
    agency, user = await create_agency(migrator_engine), await create_user(migrator_engine)
    await create_membership(migrator_engine, agency, user, "tenant")
    await create_membership(migrator_engine, agency, user, "landlord")
    assert await remove_role_membership(session, agency_id=agency, user_id=user, role_key="tenant")
    assert not await remove_role_membership(
        session, agency_id=agency, user_id=user, role_key="tenant"
    )
    assert not await remove_role_membership(
        session, agency_id=agency, user_id=user, role_key="agency_staff"
    )
    await session.commit()
    assert await _status(migrator_engine, agency, user, "tenant") == ["removed"]
    assert await _status(migrator_engine, agency, user, "landlord") == ["active"]


async def test_helpers_never_touch_another_agency(
    session: AsyncSession, migrator_engine: AsyncEngine
) -> None:
    a, b = await create_agency(migrator_engine), await create_agency(migrator_engine)
    user = await create_user(migrator_engine)
    await create_membership(migrator_engine, b, user, "tenant")
    assert not await remove_role_membership(session, agency_id=a, user_id=user, role_key="tenant")
    await session.commit()
    assert await _status(migrator_engine, b, user, "tenant") == ["active"]


@pytest.mark.parametrize("role", ["agency_admin", "agency_staff"])
async def test_grant_refuses_elevated_roles(
    session: AsyncSession, migrator_engine: AsyncEngine, role: str
) -> None:
    agency, user = await create_agency(migrator_engine), await create_user(migrator_engine)
    with pytest.raises(ValueError):
        await grant_membership(
            session, agency_id=agency, user_id=user, role_key=role, invited_by=None
        )
    await session.rollback()
    assert await _status(migrator_engine, agency, user, role) == []
