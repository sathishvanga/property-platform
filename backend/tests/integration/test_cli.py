import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.cli import seed_agency, set_app_user_password
from tests.fakes import FakeIdentityProvider

pytestmark = pytest.mark.integration


async def test_seed_agency_is_idempotent(migrator_engine: AsyncEngine) -> None:
    idp = FakeIdentityProvider()
    name = f"Seed Agency {uuid.uuid4().hex[:6]}"
    email = f"admin-{uuid.uuid4().hex[:6]}@example.test"
    a1, m1 = await seed_agency(
        migrator_engine, idp, name=name, admin_email=email, admin_name="Emma Carter"
    )
    a2, m2 = await seed_agency(
        migrator_engine, idp, name=name, admin_email=email, admin_name="Emma Carter"
    )
    assert (a1, m1) == (a2, m2)
    async with migrator_engine.connect() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(a1)})
        status, role = (
            await conn.execute(
                text(
                    "SELECT m.status, r.key FROM memberships m "
                    "JOIN roles r ON r.id = m.role_id WHERE m.id = :m"
                ),
                {"m": m1},
            )
        ).one()
    assert (status, role) == ("pending", "agency_admin")
    assert email in idp.users


async def test_set_app_user_password(
    migrator_engine: AsyncEngine, migrated_db: dict[str, str]
) -> None:
    await set_app_user_password(migrator_engine, "rotated-pass-1")
    try:
        engine = create_async_engine(migrated_db["app"].replace("app_user_test", "rotated-pass-1"))
        async with engine.connect() as conn:
            assert (await conn.execute(text("SELECT current_user"))).scalar_one() == "app_user"
        await engine.dispose()
    finally:
        await set_app_user_password(
            migrator_engine, "app_user_test"
        )  # other tests use the original password


async def test_set_app_user_password_quotes_literal(migrator_engine: AsyncEngine) -> None:
    tricky = "it's-a\"pa;ss--word"
    await set_app_user_password(migrator_engine, tricky)
    await set_app_user_password(migrator_engine, "app_user_test")
