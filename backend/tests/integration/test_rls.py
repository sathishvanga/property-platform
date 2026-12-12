from collections.abc import AsyncIterator
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine

from tests.factories import create_agency, create_membership, create_user

pytestmark = pytest.mark.integration


@pytest.fixture
async def app_engine(migrated_db: dict[str, str]) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(migrated_db["app"])
    yield engine
    await engine.dispose()


async def _scope(
    conn: AsyncConnection, agency: UUID | None = None, user: UUID | None = None
) -> None:
    if agency:
        await conn.execute(text("SELECT set_config('app.agency_id', :v, true)"), {"v": str(agency)})
    if user:
        await conn.execute(text("SELECT set_config('app.user_id', :v, true)"), {"v": str(user)})


@pytest.fixture
async def two_agencies(migrator_engine: AsyncEngine) -> dict[str, UUID]:
    a, b = await create_agency(migrator_engine), await create_agency(migrator_engine)
    ua, ub = await create_user(migrator_engine), await create_user(migrator_engine)
    ma = await create_membership(migrator_engine, a, ua, "agency_admin")
    mb = await create_membership(migrator_engine, b, ub, "agency_admin")
    return {"a": a, "b": b, "ua": ua, "ub": ub, "ma": ma, "mb": mb}


async def test_no_scope_sees_nothing(
    app_engine: AsyncEngine, two_agencies: dict[str, UUID]
) -> None:
    async with app_engine.begin() as conn:
        assert (await conn.execute(text("SELECT count(*) FROM memberships"))).scalar_one() == 0
        assert (await conn.execute(text("SELECT count(*) FROM agencies"))).scalar_one() == 0
        assert (await conn.execute(text("SELECT count(*) FROM audit_log"))).scalar_one() == 0


async def test_agency_scope_sees_only_own_rows(
    app_engine: AsyncEngine, two_agencies: dict[str, UUID]
) -> None:
    async with app_engine.begin() as conn:
        await _scope(conn, agency=two_agencies["a"])
        agencies = (await conn.execute(text("SELECT id FROM agencies"))).scalars().all()
        members = (await conn.execute(text("SELECT agency_id FROM memberships"))).scalars().all()
    assert agencies == [two_agencies["a"]]
    assert set(members) == {two_agencies["a"]}


async def test_user_scope_sees_own_memberships_and_their_agencies(
    app_engine: AsyncEngine, two_agencies: dict[str, UUID]
) -> None:
    async with app_engine.begin() as conn:
        await _scope(conn, user=two_agencies["ub"])
        members = (await conn.execute(text("SELECT id FROM memberships"))).scalars().all()
        agencies = (await conn.execute(text("SELECT id FROM agencies"))).scalars().all()
    assert members == [two_agencies["mb"]]
    assert agencies == [two_agencies["b"]]


async def test_cannot_insert_membership_into_other_agency(
    app_engine: AsyncEngine, two_agencies: dict[str, UUID]
) -> None:
    with pytest.raises(DBAPIError):
        async with app_engine.begin() as conn:
            await _scope(conn, agency=two_agencies["a"], user=two_agencies["ua"])
            await conn.execute(
                text(
                    "INSERT INTO memberships (agency_id, user_id, role_id, status) "
                    "VALUES (:b, :u, 4, 'active')"
                ),
                {"b": two_agencies["b"], "u": two_agencies["ua"]},
            )


async def test_audit_log_is_append_only(
    app_engine: AsyncEngine, two_agencies: dict[str, UUID]
) -> None:
    async with app_engine.begin() as conn:
        await _scope(conn, agency=two_agencies["a"])
        await conn.execute(
            text(
                "INSERT INTO audit_log (agency_id, action, outcome) VALUES (:a, 'test', 'allowed')"
            ),
            {"a": two_agencies["a"]},
        )
    for stmt in ("UPDATE audit_log SET action = 'x'", "DELETE FROM audit_log"):
        with pytest.raises(DBAPIError):
            async with app_engine.begin() as conn:
                await _scope(conn, agency=two_agencies["a"])
                await conn.execute(text(stmt))


async def test_app_user_cannot_bypass_rls(app_engine: AsyncEngine) -> None:
    async with app_engine.connect() as conn:
        bypass = (
            await conn.execute(text("SELECT rolbypassrls FROM pg_roles WHERE rolname = 'app_user'"))
        ).scalar_one()
        forced = (
            (
                await conn.execute(
                    text(
                        "SELECT relname FROM pg_class WHERE relname IN "
                        "('agencies','memberships','audit_log') AND relrowsecurity "
                        "AND relforcerowsecurity"
                    )
                )
            )
            .scalars()
            .all()
        )
    assert bypass is False
    assert set(forced) == {"agencies", "memberships", "audit_log"}
