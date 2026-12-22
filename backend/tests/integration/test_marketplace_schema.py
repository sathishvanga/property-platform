"""Migration 0013: the public copy, postcode reference data, moderation, reports, operators."""

import asyncio
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.factories import (
    create_agency,
    create_listing,
    create_property,
    create_user,
    random_slug,
)

pytestmark = pytest.mark.integration
BACKEND = Path(__file__).resolve().parents[2]

# Spec 5.1, exactly. A new column must be added here on purpose, after checking it is public.
MARKETPLACE_COLUMNS = {
    "listing_id",
    "slug",
    "agency_id",
    "headline",
    "description",
    "area_label",
    "postcode_district",
    "postcode_sector",
    "sector_lat",
    "sector_lng",
    "town",
    "property_type",
    "bedrooms",
    "bathrooms",
    "furnishing",
    "rent_pence",
    "rent_frequency",
    "rent_pcm_pence",
    "deposit_pence",
    "available_from",
    "accepting_applications",
    "published_at",
    "advertiser_label",
    "photos",
    "hidden_at",
    "hidden_reason",
    "updated_at",
}
PRIVATE_COLUMNS = {
    "address_line1",
    "address_line2",
    "postcode",
    "reference",
    "full_name",
    "email",
    "phone",
    "property_id",
    "approval_authority",
    "status",
}
NEW_TABLES = (
    "marketplace_listings",
    "postcode_sectors",
    "postcodes",
    "listing_moderation",
    "listing_reports",
    "platform_operators",
)


async def _columns(engine: AsyncEngine, table: str) -> set[str]:
    async with engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = :t"
            ),
            {"t": table},
        )
        return {r[0] for r in rows}


async def test_the_copy_holds_public_columns_only(migrator_engine: AsyncEngine) -> None:
    columns = await _columns(migrator_engine, "marketplace_listings")
    assert columns == MARKETPLACE_COLUMNS
    assert columns.isdisjoint(PRIVATE_COLUMNS)


async def test_new_tables_have_no_row_level_security(migrator_engine: AsyncEngine) -> None:
    async with migrator_engine.connect() as conn:
        rows = (
            await conn.execute(
                text("SELECT relname, relrowsecurity FROM pg_class WHERE relname = ANY(:t)"),
                {"t": list(NEW_TABLES)},
            )
        ).all()
    assert dict(rows) == {t: False for t in NEW_TABLES}


async def test_runtime_role_grants(app_engine: AsyncEngine, migrator_engine: AsyncEngine) -> None:
    async with app_engine.connect() as conn:
        for table in NEW_TABLES:
            await conn.execute(text(f"SELECT count(*) FROM {table}"))  # noqa: S608 - constants
    for stmt in (
        "INSERT INTO postcode_sectors (sector, district, town, lat, lng) "
        "VALUES ('QQ9 9', 'QQ9', 'X', 0, 0)",
        "DELETE FROM postcodes",
        "INSERT INTO platform_operators (user_id, created_by) "
        "VALUES ('00000000-0000-0000-0000-000000000000', 'x')",
        "DELETE FROM listing_moderation",
    ):
        with pytest.raises(DBAPIError):
            async with app_engine.begin() as conn:
                await conn.execute(text(stmt))

    # The positive grants: one write per table the runtime role may write, rolled back.
    agency = await create_agency(migrator_engine)
    slug = random_slug()
    listing = await create_listing(
        migrator_engine,
        agency,
        await create_property(migrator_engine, agency),
        status="published",
        slug=slug,
    )
    operator = await create_user(migrator_engine)
    async with app_engine.connect() as conn:
        await conn.execute(
            text(
                "INSERT INTO marketplace_listings (listing_id, slug, agency_id, headline, "
                "description, area_label, postcode_district, postcode_sector, town, "
                "property_type, bedrooms, bathrooms, furnishing, rent_pence, rent_frequency, "
                "rent_pcm_pence, available_from, accepting_applications, published_at, "
                "advertiser_label) VALUES (:l, :s, :a, 'h', 'd', 'x', 'QQ9', 'QQ9 9', 'X', "
                "'flat', 1, 1, 'furnished', 100000, 'monthly', 100000, current_date, true, "
                "now(), 'x')"
            ),
            {"l": listing, "s": slug, "a": agency},
        )
        await conn.execute(
            text("UPDATE marketplace_listings SET headline = 'h2' WHERE listing_id = :l"),
            {"l": listing},
        )
        await conn.execute(
            text("DELETE FROM marketplace_listings WHERE listing_id = :l"), {"l": listing}
        )
        await conn.execute(
            text(
                "INSERT INTO listing_reports (listing_id, listing_slug, reason) "
                "VALUES (:l, :s, 'scam')"
            ),
            {"l": listing, "s": slug},
        )
        await conn.execute(
            text("DELETE FROM listing_reports WHERE listing_id = :l"), {"l": listing}
        )
        await conn.execute(
            text(
                "INSERT INTO listing_moderation (listing_id, slug, agency_id, reason, note, "
                "operator_user_id) VALUES (:l, :s, :a, 'scam', 'Fake', :o)"
            ),
            {"l": listing, "s": slug, "a": agency, "o": operator},
        )
        await conn.execute(
            text("UPDATE listing_moderation SET note = 'Fake 2' WHERE listing_id = :l"),
            {"l": listing},
        )
        await conn.rollback()


async def test_listing_deposit_column(migrator_engine: AsyncEngine) -> None:
    agency = await create_agency(migrator_engine)
    listing = await create_listing(
        migrator_engine, agency, await create_property(migrator_engine, agency)
    )
    with pytest.raises(DBAPIError):
        async with migrator_engine.begin() as conn:
            await conn.execute(
                text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)}
            )
            await conn.execute(
                text("UPDATE listings SET deposit_pence = -1 WHERE id = :l"), {"l": listing}
            )


async def test_operator_role_and_permissions_cannot_be_a_membership(
    migrator_engine: AsyncEngine,
) -> None:
    async with migrator_engine.connect() as conn:
        perms = set(
            (
                await conn.execute(
                    text(
                        "SELECT p.key FROM permissions p JOIN role_permissions rp "
                        "ON rp.permission_id = p.id JOIN roles r ON r.id = rp.role_id "
                        "WHERE r.key = 'platform_operator'"
                    )
                )
            ).scalars()
        )
    assert perms == {
        "marketplace.reports.view",
        "marketplace.listings.view",
        "marketplace.listings.moderate",
        # Migration 0024: the operator console.
        "platform.workspaces.view",
        "platform.workspaces.manage",
        "platform.operators.manage",
        "platform.activity.view",
        "platform.accounts.lookup",
    }
    agency = await create_agency(migrator_engine)
    user = await create_user(migrator_engine)
    with pytest.raises(DBAPIError, match="platform_operator is held through platform_operators"):
        async with migrator_engine.begin() as conn:
            await conn.execute(
                text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)}
            )
            await conn.execute(
                text(
                    "INSERT INTO memberships (agency_id, user_id, role_id, status) VALUES "
                    "(:a, :u, (SELECT id FROM roles WHERE key = 'platform_operator'), 'active')"
                ),
                {"a": agency, "u": user},
            )


async def test_membership_cannot_be_updated_to_the_operator_role(
    migrator_engine: AsyncEngine,
) -> None:
    # role_id is already immutable (an older trigger fires first); the new trigger also
    # covers UPDATE OF role_id as defence in depth.
    agency = await create_agency(migrator_engine)
    user = await create_user(migrator_engine)
    async with migrator_engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        membership = (
            await conn.execute(
                text(
                    "INSERT INTO memberships (agency_id, user_id, role_id, status) VALUES "
                    "(:a, :u, (SELECT id FROM roles WHERE key = 'agency_staff'), 'active') "
                    "RETURNING id"
                ),
                {"a": agency, "u": user},
            )
        ).scalar_one()
    with pytest.raises(DBAPIError, match="immutable|platform_operator is held"):
        async with migrator_engine.begin() as conn:
            await conn.execute(
                text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)}
            )
            await conn.execute(
                text(
                    "UPDATE memberships SET role_id = "
                    "(SELECT id FROM roles WHERE key = 'platform_operator') WHERE id = :m"
                ),
                {"m": membership},
            )


async def test_published_listing_agency_skips_taken_down_listings(
    migrator_engine: AsyncEngine, app_engine: AsyncEngine
) -> None:
    agency = await create_agency(migrator_engine)
    slug = random_slug()
    listing = await create_listing(
        migrator_engine,
        agency,
        await create_property(migrator_engine, agency),
        status="published",
        slug=slug,
    )
    operator = await create_user(migrator_engine)

    async def lookup() -> object:
        async with app_engine.connect() as conn:
            return (
                await conn.execute(text("SELECT published_listing_agency(:s)"), {"s": slug})
            ).scalar_one()

    assert await lookup() == agency
    async with migrator_engine.begin() as conn:
        moderation = (
            await conn.execute(
                text(
                    "INSERT INTO listing_moderation (listing_id, slug, agency_id, reason, note, "
                    "operator_user_id) VALUES (:l, :s, :a, 'scam', 'Fake', :o) RETURNING id"
                ),
                {"l": listing, "s": slug, "a": agency, "o": operator},
            )
        ).scalar_one()
    assert await lookup() is None
    async with migrator_engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE listing_moderation SET restored_at = now(), restored_by = :o, "
                "restore_note = 'Checked' WHERE id = :m"
            ),
            {"o": operator, "m": moderation},
        )
    assert await lookup() == agency


async def test_downgrade_removes_0013_and_upgrade_restores_it(
    migrated_db: dict[str, str], migrator_engine: AsyncEngine
) -> None:
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "migrations"))
    cfg.set_main_option("sqlalchemy.url", migrated_db["migrator"])
    await asyncio.to_thread(command.downgrade, cfg, "0012")
    assert await _columns(migrator_engine, "marketplace_listings") == set()
    assert "deposit_pence" not in await _columns(migrator_engine, "listings")
    async with migrator_engine.connect() as conn:
        role = (
            await conn.execute(text("SELECT count(*) FROM roles WHERE key = 'platform_operator'"))
        ).scalar_one()
    assert role == 0
    await asyncio.to_thread(command.upgrade, cfg, "head")
    assert await _columns(migrator_engine, "marketplace_listings") == MARKETPLACE_COLUMNS
