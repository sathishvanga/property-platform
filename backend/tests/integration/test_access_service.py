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
from app.access.service import activate_invites, complete_login, load_active_membership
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
        email_verified=True,
    )
    assert result.memberships == []


async def test_complete_login_refuses_new_identity_with_unverified_email(
    migrator_engine: AsyncEngine, session: AsyncSession
) -> None:
    email = f"unverified-{uuid.uuid4().hex[:8]}@example.test"
    with pytest.raises(repo.UnverifiedNewIdentity):
        await complete_login(
            session, sub=f"sub-{uuid.uuid4()}", email=email, full_name="N", email_verified=False
        )
    await session.rollback()
    async with migrator_engine.connect() as conn:
        from sqlalchemy import text

        count = (
            await conn.execute(text("SELECT count(*) FROM users WHERE email = :e"), {"e": email})
        ).scalar_one()
    assert count == 0


async def test_load_active_membership_returns_permissions(
    migrator_engine: AsyncEngine, session: AsyncSession
) -> None:
    agency = await create_agency(migrator_engine)
    user = await create_user(migrator_engine)
    m = await create_membership(migrator_engine, agency, user, "agency_staff")
    active = await load_active_membership(session, user_id=user, membership_id=m)
    assert active is not None
    assert active.agency_id == agency and active.role_key == "agency_staff"
    assert {"staff.view", "profile.view", "properties.manage"} <= active.permissions
    assert "personal_data.erase" not in active.permissions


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


async def _user_row(engine: AsyncEngine, email: str) -> dict[str, str]:
    from sqlalchemy import text

    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT id::text, cognito_sub, email::text, full_name FROM users "
                    "WHERE email = :e"
                ),
                {"e": email},
            )
        ).one()
    return {"id": row[0], "sub": row[1], "email": row[2], "name": row[3]}


async def test_login_relinks_same_email_under_new_sub(
    migrator_engine: AsyncEngine, session: AsyncSession
) -> None:
    email = f"relink-{uuid.uuid4().hex[:8]}@example.test"
    old_id = await create_user(migrator_engine, email=email, sub="old-sub", full_name="Old")
    new_sub = f"sub-{uuid.uuid4()}"
    result = await complete_login(
        session, sub=new_sub, email=email.upper(), full_name="New", email_verified=True
    )
    assert result.user.id == old_id and result.user.cognito_sub == new_sub


async def test_login_ignores_unverified_email_change(
    migrator_engine: AsyncEngine, session: AsyncSession
) -> None:
    sub = f"sub-{uuid.uuid4()}"
    email = f"keep-{uuid.uuid4().hex[:8]}@example.test"
    await create_user(migrator_engine, email=email, sub=sub, full_name="Keep")
    result = await complete_login(
        session, sub=sub, email="attacker@example.test", full_name="Keep", email_verified=False
    )
    assert result.user.email == email


async def test_login_accepts_verified_email_change(
    migrator_engine: AsyncEngine, session: AsyncSession
) -> None:
    sub = f"sub-{uuid.uuid4()}"
    await create_user(migrator_engine, email=f"a-{uuid.uuid4().hex[:8]}@example.test", sub=sub)
    new_email = f"b-{uuid.uuid4().hex[:8]}@example.test"
    result = await complete_login(
        session, sub=sub, email=new_email, full_name="N", email_verified=True
    )
    assert result.user.email == new_email


async def test_complete_login_returns_activated_ids(
    migrator_engine: AsyncEngine, session: AsyncSession
) -> None:
    agency = await create_agency(migrator_engine)
    sub = f"sub-{uuid.uuid4()}"
    email = f"act-{uuid.uuid4().hex[:8]}@example.test"
    user_id = await create_user(migrator_engine, email=email, sub=sub)
    m1 = await create_membership(migrator_engine, agency, user_id, "landlord", status="pending")
    result = await complete_login(session, sub=sub, email=email, full_name="x", email_verified=True)
    assert result.activated == [m1]


async def test_activation_writes_one_audit_row_per_membership_in_its_agency(
    migrator_engine: AsyncEngine, session: AsyncSession
) -> None:
    from sqlalchemy import text

    a1, a2 = await create_agency(migrator_engine), await create_agency(migrator_engine)
    sub = f"sub-{uuid.uuid4()}"
    email = f"aud-{uuid.uuid4().hex[:8]}@example.test"
    user_id = await create_user(migrator_engine, email=email, sub=sub)
    m1 = await create_membership(migrator_engine, a1, user_id, "landlord", status="pending")
    m2 = await create_membership(migrator_engine, a2, user_id, "tenant", status="pending")
    # With two invites waiting, sign-in activates neither (spec 12, D51); Accept does.
    result = await complete_login(session, sub=sub, email=email, full_name="x", email_verified=True)
    assert result.activated == [] and result.memberships == []
    await activate_invites(session, user_id, valid_days=7)
    seen: dict[str, tuple[object, object]] = {}
    for agency in (a1, a2):
        await set_db_scope(session, agency_id=agency)
        rows = await session.execute(
            text(
                "SELECT target_id, agency_id, actor_user_id FROM audit_log "
                "WHERE action = 'membership.activate' AND agency_id = :a"
            ),
            {"a": agency},
        )
        seen.update({r[0]: (r[1], r[2]) for r in rows})
    assert seen == {str(m1): (a1, user_id), str(m2): (a2, user_id)}


async def test_unverified_email_of_new_sub_never_relinks_or_inserts(
    migrator_engine: AsyncEngine, session: AsyncSession
) -> None:
    from app.access.repository import EmailOwnedByAnotherIdentity

    victim_sub = f"sub-{uuid.uuid4()}"
    email = f"victim-{uuid.uuid4().hex[:8]}@example.test"
    victim = await create_user(migrator_engine, email=email, sub=victim_sub, full_name="Victim")
    attacker_sub = f"sub-{uuid.uuid4()}"
    with pytest.raises(EmailOwnedByAnotherIdentity):
        await complete_login(
            session, sub=attacker_sub, email=email, full_name="Attacker", email_verified=False
        )
    await session.rollback()
    async with migrator_engine.connect() as conn:
        from sqlalchemy import text

        rows = (
            await conn.execute(
                text("SELECT id, cognito_sub, full_name FROM users WHERE email = :e"), {"e": email}
            )
        ).all()
    assert [tuple(r) for r in rows] == [(victim, victim_sub, "Victim")]
