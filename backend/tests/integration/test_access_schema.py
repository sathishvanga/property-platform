import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.factories import create_agency, create_membership, create_user

pytestmark = pytest.mark.integration


async def test_roles_and_permissions_seeded(migrator_engine: AsyncEngine) -> None:
    async with migrator_engine.connect() as conn:
        roles = (await conn.execute(text("SELECT key FROM roles ORDER BY id"))).scalars().all()
        admin_perms = (
            (
                await conn.execute(
                    text(
                        "SELECT p.key FROM permissions p JOIN role_permissions rp "
                        "ON rp.permission_id = p.id JOIN roles r ON r.id = rp.role_id "
                        "WHERE r.key = 'agency_admin' ORDER BY p.key"
                    )
                )
            )
            .scalars()
            .all()
        )
        tenant_perms = (
            (
                await conn.execute(
                    text(
                        "SELECT p.key FROM permissions p JOIN role_permissions rp "
                        "ON rp.permission_id = p.id JOIN roles r ON r.id = rp.role_id "
                        "WHERE r.key = 'tenant'"
                    )
                )
            )
            .scalars()
            .all()
        )
    assert roles == [
        "agency_admin",
        "agency_staff",
        "landlord",
        "tenant",
        "applicant",
        "owner_landlord",
        "platform_operator",  # migration 0013: held through platform_operators only
    ]
    assert set(admin_perms) >= {
        "audit.view",
        "profile.view",
        "staff.invite",
        "staff.remove",
        "staff.view",
    }
    # agreements.view and agreements.sign: migration 0015; messages.use: migration 0016;
    # issues and complaints: migration 0017; inspections: migration 0018; rent: migration 0019.
    assert set(tenant_perms) == {
        "profile.view",
        "tenancies.view",
        "agreements.view",
        "agreements.sign",
        "messages.use",
        "issues.view",
        "issues.report",
        "complaints.view",
        "complaints.raise",
        "inspections.view",
        "inspections.respond",
        "rent.view",
        "move_out.view",
        "move_out.give_address",
    }


async def test_membership_unique_per_agency_user_role(migrator_engine: AsyncEngine) -> None:
    agency = await create_agency(migrator_engine)
    user = await create_user(migrator_engine)
    await create_membership(migrator_engine, agency, user, "landlord")
    await create_membership(migrator_engine, agency, user, "tenant")  # different role is fine
    with pytest.raises(IntegrityError):
        await create_membership(migrator_engine, agency, user, "landlord")


async def test_email_is_case_insensitive_unique(migrator_engine: AsyncEngine) -> None:
    await create_user(migrator_engine, email="Case.Test@Example.com")
    with pytest.raises(IntegrityError):
        await create_user(migrator_engine, email="case.test@example.com")
