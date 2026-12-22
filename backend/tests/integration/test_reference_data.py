import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.access.slugs import unique_agency_slug
from tests.factories import create_agency

pytestmark = pytest.mark.integration

EXPECTED = {
    "agency_admin": {
        "audit.view",
        "profile.view",
        "staff.invite",
        "staff.remove",
        "staff.view",
        "properties.view",
        "properties.manage",
        "tenancies.view",
        "tenancies.manage",
        "listings.manage",
        "applications.view",
        "applications.review",
        "applications.decide",
        "people.view",
        "personal_data.erase",
        "viewings.view",
        "viewings.manage",
        "agreements.view",
        "agreements.manage",
        "messages.use",
        "messages.manage",
        "issues.view",
        "issues.update",
        "issues.manage",
        "complaints.view",
        "complaints.manage",
        "inspections.view",
        "inspections.manage",
        "rent.view",
        "rent.manage",
        "rent.statements",
        "move_out.view",
        "move_out.manage",
        "people.manage",
        "workspace.manage",
    },
    "agency_staff": {
        "staff.view",
        "profile.view",
        "properties.view",
        "properties.manage",
        "tenancies.view",
        "tenancies.manage",
        "listings.manage",
        "applications.view",
        "applications.review",
        "applications.decide",
        "people.view",
        "viewings.view",
        "viewings.manage",
        "agreements.view",
        "agreements.manage",
        "messages.use",
        "messages.manage",
        "issues.view",
        "issues.update",
        "issues.manage",
        "complaints.view",
        "complaints.manage",
        "inspections.view",
        "inspections.manage",
        "rent.view",
        "rent.manage",
        "rent.statements",
        "move_out.view",
        "move_out.manage",
        "people.manage",
    },
    # properties.manage_own and listings.manage_own: migration 0012.
    "landlord": {
        "profile.view",
        "properties.view",
        "properties.set_approval",
        "properties.manage_own",
        "tenancies.view",
        "listings.manage_own",
        "applications.view",
        "applications.decide",
        "viewings.view",
        "agreements.view",
        "agreements.approve",
        "agreements.sign",
        "messages.use",
        "issues.view",
        "issues.update",
        "complaints.view",
        "inspections.view",
        "inspections.request",
        "inspections.respond",
        "rent.view",
        "rent.statements",
        "move_out.view",
    },
    # agreements.*: migration 0015; messages.use: migration 0016; issues and complaints: 0017;
    # inspections: 0018; rent: 0019.
    "tenant": {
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
    },
    # viewings.*: migration 0014.
    "applicant": {
        "profile.view",
        "applications.view",
        "applications.apply",
        "viewings.view",
        "viewings.request",
        "agreements.view",
        "agreements.sign",
        "messages.use",
    },
    # agency_admin's grants without staff management, plus workspace.manage (migration 0011).
    # people.manage, and workspace.manage for agency_admin: migration 0024.
    "owner_landlord": {
        "audit.view",
        "profile.view",
        "properties.view",
        "properties.manage",
        "tenancies.view",
        "tenancies.manage",
        "listings.manage",
        "applications.view",
        "applications.review",
        "applications.decide",
        "people.view",
        "personal_data.erase",
        "workspace.manage",
        "viewings.view",
        "viewings.manage",
        "agreements.view",
        "agreements.manage",
        "agreements.sign",
        "messages.use",
        "messages.manage",
        "issues.view",
        "issues.update",
        "issues.manage",
        "complaints.view",
        "complaints.manage",
        "inspections.view",
        "inspections.manage",
        "rent.view",
        "rent.manage",
        "rent.statements",
        "move_out.view",
        "move_out.manage",
        "people.manage",
    },
    # Migration 0013: the platform operator (never a membership role). The platform.* keys:
    # migration 0024.
    "platform_operator": {
        "marketplace.reports.view",
        "marketplace.listings.view",
        "marketplace.listings.moderate",
        "platform.workspaces.view",
        "platform.workspaces.manage",
        "platform.operators.manage",
        "platform.activity.view",
        "platform.accounts.lookup",
    },
}


async def test_role_permission_matrix(migrator_engine: AsyncEngine) -> None:
    async with migrator_engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT r.key, p.key FROM roles r "
                    "JOIN role_permissions rp ON rp.role_id = r.id "
                    "JOIN permissions p ON p.id = rp.permission_id"
                )
            )
        ).all()
    actual: dict[str, set[str]] = {}
    for role, perm in rows:
        actual.setdefault(role, set()).add(perm)
    assert actual == EXPECTED


async def test_check_types_seeded(migrator_engine: AsyncEngine) -> None:
    async with migrator_engine.connect() as conn:
        rows = (
            await conn.execute(
                text("SELECT key, applies_to, required_in FROM check_types ORDER BY position")
            )
        ).all()
    assert [tuple(r) for r in rows] == [
        ("right_to_rent", "every_adult", ["england"]),
        ("affordability", "applicants", []),
        ("previous_landlord_reference", "applicants", []),
        ("credit", "applicants", []),
    ]


async def test_app_user_reads_check_types_but_cannot_change_them(
    migrated_db: dict[str, str],
) -> None:
    engine = create_async_engine(migrated_db["app"])
    try:
        async with engine.connect() as conn:
            count = (await conn.execute(text("SELECT count(*) FROM check_types"))).scalar_one()
        assert count == 4
        for stmt in (
            "UPDATE check_types SET name = 'x'",
            "DELETE FROM check_types",
            "INSERT INTO check_types (id, key, name, applies_to, position) "
            "VALUES (99, 'x', 'x', 'applicants', 99)",
        ):
            with pytest.raises(DBAPIError):
                async with engine.begin() as conn:
                    await conn.execute(text(stmt))
    finally:
        await engine.dispose()


async def test_extensions_installed(migrator_engine: AsyncEngine) -> None:
    async with migrator_engine.connect() as conn:
        names = set(
            (
                await conn.execute(
                    text(
                        "SELECT extname FROM pg_extension "
                        "WHERE extname IN ('btree_gist', 'pg_trgm')"
                    )
                )
            ).scalars()
        )
    assert names == {"btree_gist", "pg_trgm"}


@pytest.mark.parametrize("slug", ["ab", "Upper-Case", "has space", "x" * 41, "under_score"])
async def test_agency_slug_format_enforced(migrator_engine: AsyncEngine, slug: str) -> None:
    with pytest.raises(IntegrityError):
        await create_agency(migrator_engine, slug=slug)


async def test_agency_slug_unique(migrator_engine: AsyncEngine) -> None:
    slug = f"dup-{uuid.uuid4().hex[:8]}"
    await create_agency(migrator_engine, slug=slug)
    with pytest.raises(IntegrityError):
        await create_agency(migrator_engine, slug=slug)


async def test_unique_agency_slug_skips_taken(migrator_engine: AsyncEngine) -> None:
    name = f"Slug Test {uuid.uuid4().hex[:6]}"
    base = name.lower().replace(" ", "-")
    await create_agency(migrator_engine, slug=base)
    await create_agency(migrator_engine, slug=f"{base}-2")
    async with migrator_engine.connect() as conn:
        from sqlalchemy.ext.asyncio import AsyncSession

        session = AsyncSession(bind=conn)
        assert await unique_agency_slug(session, name) == f"{base}-3"
