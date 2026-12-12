import uuid
from collections.abc import AsyncIterator

import pytest
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.access import repository as repo
from app.access.service import complete_login, load_active_membership
from app.core.db import set_db_scope
from tests.factories import create_agency, create_membership, create_user

pytestmark = pytest.mark.integration


@pytest.fixture
async def session(migrated_db: dict[str, str]) -> AsyncIterator[AsyncSession]:
    engine = create_async_engine(migrated_db["app"])
    async with async_sessionmaker(engine)() as s:
        await s.begin()
        yield s
        await s.rollback()
    await engine.dispose()


async def test_complete_login_upserts_user_and_activates_pending(
    migrator_engine: AsyncEngine, session: AsyncSession
) -> None:
    agency = await create_agency(migrator_engine, "Prime Test")
    sub = f"sub-{uuid.uuid4()}"
    email = f"login-{uuid.uuid4().hex[:8]}@example.test"
    user_id = await create_user(migrator_engine, email=email, sub=sub, full_name="")
    await create_membership(migrator_engine, agency, user_id, "landlord", status="pending")

    result = await complete_login(session, sub=sub, email=email, full_name="Jane Doe")

    assert result.user.id == user_id and result.user.full_name == "Jane Doe"
    assert [(m.agency_name, m.role_key, m.status) for m in result.memberships] == [
        ("Prime Test", "landlord", "active")
    ]


async def test_complete_login_creates_unknown_user_without_memberships(
    session: AsyncSession,
) -> None:
    result = await complete_login(
        session,
        sub=f"sub-{uuid.uuid4()}",
        email=f"new-{uuid.uuid4().hex[:8]}@example.test",
        full_name="N",
    )
    assert result.memberships == []


async def test_load_active_membership_returns_permissions(
    migrator_engine: AsyncEngine, session: AsyncSession
) -> None:
    agency = await create_agency(migrator_engine)
    user = await create_user(migrator_engine)
    m = await create_membership(migrator_engine, agency, user, "agency_staff")
    active = await load_active_membership(session, user_id=user, membership_id=m)
    assert active is not None
    assert active.agency_id == agency and active.role_key == "agency_staff"
    assert active.permissions == frozenset({"staff.view", "profile.view"})


async def test_load_active_membership_rejects_other_users_and_removed(
    migrator_engine: AsyncEngine, session: AsyncSession
) -> None:
    agency = await create_agency(migrator_engine)
    owner, other = await create_user(migrator_engine), await create_user(migrator_engine)
    m = await create_membership(migrator_engine, agency, owner, "tenant")
    removed = await create_membership(migrator_engine, agency, owner, "landlord", status="removed")
    assert await load_active_membership(session, user_id=other, membership_id=m) is None
    assert await load_active_membership(session, user_id=owner, membership_id=removed) is None


async def test_list_members_paginates_within_agency(
    migrator_engine: AsyncEngine, session: AsyncSession
) -> None:
    a, b = await create_agency(migrator_engine), await create_agency(migrator_engine)
    for _ in range(3):
        await create_membership(migrator_engine, a, await create_user(migrator_engine), "tenant")
    await create_membership(migrator_engine, b, await create_user(migrator_engine), "tenant")
    await set_db_scope(session, agency_id=a)
    first = await repo.list_members(session, a, limit=2, after=None)
    second = await repo.list_members(
        session, a, limit=2, after=(first[-1].created_at, str(first[-1].membership_id))
    )
    assert len(first) == 2 and len(second) == 1
    assert {r.membership_id for r in first}.isdisjoint({r.membership_id for r in second})


async def test_upsert_membership_reactivates_removed_as_pending(
    migrator_engine: AsyncEngine, session: AsyncSession
) -> None:
    agency = await create_agency(migrator_engine)
    user = await create_user(migrator_engine)
    await create_membership(migrator_engine, agency, user, "tenant", status="removed")
    await set_db_scope(session, agency_id=agency)
    row = await repo.upsert_membership(
        session, agency_id=agency, user_id=user, role_key="tenant", invited_by=None
    )
    assert row.status == "pending"


async def test_count_active_admins_counts_by_permission_and_status(
    migrator_engine: AsyncEngine, session: AsyncSession
) -> None:
    agency = await create_agency(migrator_engine)
    await create_membership(
        migrator_engine, agency, await create_user(migrator_engine), "agency_admin"
    )
    await create_membership(
        migrator_engine,
        agency,
        await create_user(migrator_engine),
        "agency_admin",
        status="pending",
    )
    await create_membership(
        migrator_engine, agency, await create_user(migrator_engine), "agency_staff"
    )
    await set_db_scope(session, agency_id=agency)
    assert await repo.count_active_admins(session, agency) == 1
