from datetime import date, timedelta
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.factories import (
    add_tenancy_tenant,
    create_agency,
    create_landlord_link,
    create_property,
    create_tenancy,
    create_user,
)
from tests.rls_helpers import assert_agency_isolated, assert_write_rejected, forced_rls_tables

pytestmark = pytest.mark.integration
TABLES = ["properties", "property_landlords", "tenancies", "tenancy_tenants"]


async def _portfolio(engine: AsyncEngine, agency: UUID) -> dict[str, UUID]:
    landlord, tenant = await create_user(engine), await create_user(engine)
    prop = await create_property(engine, agency)
    await create_landlord_link(engine, agency, prop, landlord)
    tenancy = await create_tenancy(engine, agency, prop)
    tt = await add_tenancy_tenant(engine, agency, tenancy, user_id=tenant, is_lead=True)
    return {
        "agency": agency,
        "landlord": landlord,
        "tenant": tenant,
        "property": prop,
        "tenancy": tenancy,
        "tenancy_tenant": tt,
    }


@pytest.fixture
async def two(migrator_engine: AsyncEngine) -> dict[str, dict[str, UUID]]:
    a = await _portfolio(migrator_engine, await create_agency(migrator_engine))
    b = await _portfolio(migrator_engine, await create_agency(migrator_engine))
    return {"a": a, "b": b}


async def test_rls_enabled_and_forced(app_engine: AsyncEngine) -> None:
    assert await forced_rls_tables(app_engine, TABLES) == set(TABLES)


@pytest.mark.parametrize("table", TABLES)
async def test_rows_visible_only_in_own_agency(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]], table: str
) -> None:
    await assert_agency_isolated(
        app_engine, table, owner=two["a"]["agency"], other=two["b"]["agency"]
    )


async def test_insert_with_other_agency_id_rejected(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a, b = two["a"], two["b"]
    cases = [
        (
            "INSERT INTO properties (agency_id, address_line1, town, postcode, jurisdiction, "
            "property_type, bedrooms, bathrooms, furnishing) VALUES (:b, '1 X St', 'Leeds', "
            "'LS1 1AA', 'england', 'flat', 1, 1, 'furnished')",
            {"b": b["agency"]},
        ),
        (
            "INSERT INTO property_landlords (agency_id, property_id, user_id) VALUES (:b, :p, :u)",
            {"b": b["agency"], "p": b["property"], "u": a["landlord"]},
        ),
        (
            "INSERT INTO tenancies (agency_id, property_id, start_date, rent_pence, "
            "rent_frequency) VALUES (:b, :p, current_date, 1000, 'monthly')",
            {"b": b["agency"], "p": b["property"]},
        ),
        (
            "INSERT INTO tenancy_tenants (agency_id, tenancy_id, user_id) VALUES (:b, :t, :u)",
            {"b": b["agency"], "t": b["tenancy"], "u": a["tenant"]},
        ),
    ]
    for sql, params in cases:
        await assert_write_rejected(app_engine, scope=a["agency"], sql=sql, params=params)


async def test_update_cannot_move_row_to_other_agency(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    await assert_write_rejected(
        app_engine,
        scope=two["a"]["agency"],
        sql="UPDATE properties SET agency_id = :b WHERE id = :p",
        params={"b": two["b"]["agency"], "p": two["a"]["property"]},
    )


@pytest.mark.parametrize(
    ("sql", "keys"),
    [
        (
            "INSERT INTO property_landlords (agency_id, property_id, user_id) "
            "VALUES (:a, :other_property, :user)",
            ("other_property",),
        ),
        (
            "INSERT INTO tenancies (agency_id, property_id, start_date, rent_pence, "
            "rent_frequency) VALUES (:a, :other_property, current_date, 1000, 'monthly')",
            ("other_property",),
        ),
        (
            "INSERT INTO tenancy_tenants (agency_id, tenancy_id, user_id) "
            "VALUES (:a, :other_tenancy, :user)",
            ("other_tenancy",),
        ),
    ],
)
async def test_composite_foreign_keys_block_cross_agency_links(
    migrator_engine: AsyncEngine,
    two: dict[str, dict[str, UUID]],
    sql: str,
    keys: tuple[str, ...],
) -> None:
    a, b = two["a"], two["b"]
    params = {
        "a": a["agency"],
        "user": await create_user(migrator_engine),
        "other_property": b["property"],
        "other_tenancy": b["tenancy"],
    }
    with pytest.raises(IntegrityError):
        async with migrator_engine.begin() as conn:
            await conn.execute(
                text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(a["agency"])}
            )
            await conn.execute(text(sql), {k: params[k] for k in ("a", "user", *keys)})


async def test_app_user_cannot_delete_properties(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    # Tenancies: migration 0007 grants DELETE, with a trigger that allows drafts only
    # (see test_tenancies_api.py).
    await assert_write_rejected(
        app_engine,
        scope=two["a"]["agency"],
        sql="DELETE FROM properties",
        params={},
        expect="permission denied",
    )


async def test_active_tenancies_on_one_property_cannot_overlap(
    migrator_engine: AsyncEngine,
) -> None:
    agency = await create_agency(migrator_engine)
    prop = await create_property(migrator_engine, agency)
    start = date(2027, 1, 1)
    await create_tenancy(
        migrator_engine,
        agency,
        prop,
        status="active",
        start_date=start,
        end_date=date(2027, 12, 31),
    )
    # Starting on the last day of the first tenancy overlaps (inclusive range).
    with pytest.raises(IntegrityError):
        await create_tenancy(
            migrator_engine, agency, prop, status="active", start_date=date(2027, 12, 31)
        )
    # Ending on the first tenancy's start date overlaps too (inclusive on both sides).
    with pytest.raises(IntegrityError):
        await create_tenancy(
            migrator_engine,
            agency,
            prop,
            status="active",
            start_date=date(2026, 6, 1),
            end_date=start,
        )
    # Periodic (no end date) starting inside the first one overlaps too.
    with pytest.raises(IntegrityError):
        await create_tenancy(
            migrator_engine, agency, prop, status="active", start_date=date(2027, 6, 1)
        )
    # The day after is fine, and drafts or ended tenancies never conflict.
    await create_tenancy(
        migrator_engine, agency, prop, status="active", start_date=date(2028, 1, 1)
    )
    await create_tenancy(migrator_engine, agency, prop, status="draft", start_date=start)
    await create_tenancy(migrator_engine, agency, prop, status="ended", start_date=start)
    # Another property is independent.
    other = await create_property(migrator_engine, agency)
    await create_tenancy(migrator_engine, agency, other, status="active", start_date=start)


async def test_tenancy_date_and_money_rules(migrator_engine: AsyncEngine) -> None:
    agency = await create_agency(migrator_engine)
    prop = await create_property(migrator_engine, agency)
    with pytest.raises(IntegrityError):
        await create_tenancy(
            migrator_engine, agency, prop, start_date=date(2027, 1, 1), end_date=date(2027, 1, 1)
        )
    with pytest.raises(IntegrityError):
        await create_tenancy(migrator_engine, agency, prop, rent_pence=0)
    with pytest.raises(IntegrityError):
        await create_tenancy(migrator_engine, agency, prop, notice_period_days=366)
    with pytest.raises(IntegrityError):
        await create_tenancy(migrator_engine, agency, prop, rent_frequency="daily")


async def test_one_lead_per_tenancy_and_unique_tenants(migrator_engine: AsyncEngine) -> None:
    agency = await create_agency(migrator_engine)
    prop = await create_property(migrator_engine, agency)
    tenancy = await create_tenancy(migrator_engine, agency, prop)
    u1, u2 = await create_user(migrator_engine), await create_user(migrator_engine)
    await add_tenancy_tenant(migrator_engine, agency, tenancy, user_id=u1, is_lead=True)
    with pytest.raises(IntegrityError):
        await add_tenancy_tenant(migrator_engine, agency, tenancy, user_id=u2, is_lead=True)
    with pytest.raises(IntegrityError):
        await add_tenancy_tenant(migrator_engine, agency, tenancy, user_id=u1)
    await add_tenancy_tenant(
        migrator_engine, agency, tenancy, invite_full_name="Sam Lee", invite_email="sam@x.test"
    )
    with pytest.raises(IntegrityError):
        await add_tenancy_tenant(
            migrator_engine, agency, tenancy, invite_full_name="Sam", invite_email="SAM@x.test"
        )


@pytest.mark.parametrize(
    ("user", "name", "email"),
    [
        (False, None, None),
        (False, "Only Name", None),
        (True, "Both", "both@x.test"),
        (False, None, "only@x.test"),
        (True, "Name", None),
        (True, None, "e@x.test"),
    ],
)
async def test_tenant_is_either_a_user_or_an_invite(
    migrator_engine: AsyncEngine, user: bool, name: str | None, email: str | None
) -> None:
    agency = await create_agency(migrator_engine)
    tenancy = await create_tenancy(
        migrator_engine, agency, await create_property(migrator_engine, agency)
    )
    user_id = await create_user(migrator_engine) if user else None
    with pytest.raises(IntegrityError):
        await add_tenancy_tenant(
            migrator_engine,
            agency,
            tenancy,
            user_id=user_id,
            invite_full_name=name,
            invite_email=email,
        )


async def test_one_primary_landlord_per_property(migrator_engine: AsyncEngine) -> None:
    agency = await create_agency(migrator_engine)
    prop = await create_property(migrator_engine, agency)
    await create_landlord_link(migrator_engine, agency, prop, await create_user(migrator_engine))
    await create_landlord_link(
        migrator_engine, agency, prop, await create_user(migrator_engine), is_primary=False
    )
    with pytest.raises(IntegrityError):
        await create_landlord_link(
            migrator_engine, agency, prop, await create_user(migrator_engine)
        )


@pytest.mark.parametrize("postcode", ["e14 5ab", "E145AB", "E14  5AB", "123 456", "E14 5A"])
async def test_postcode_must_be_normalised(migrator_engine: AsyncEngine, postcode: str) -> None:
    agency = await create_agency(migrator_engine)
    with pytest.raises(IntegrityError):
        await create_property(migrator_engine, agency, postcode=postcode)


@pytest.mark.parametrize("postcode", ["E14 5AB", "SW1A 1AA", "M1 1AE", "B33 8TH", "CR2 6XH"])
async def test_valid_postcodes_accepted(migrator_engine: AsyncEngine, postcode: str) -> None:
    await create_property(migrator_engine, await create_agency(migrator_engine), postcode=postcode)


async def test_trigram_search_index_exists(migrator_engine: AsyncEngine) -> None:
    async with migrator_engine.connect() as conn:
        indexdef = (
            await conn.execute(
                text("SELECT indexdef FROM pg_indexes WHERE indexname = 'properties_search_idx'")
            )
        ).scalar_one()
    assert "gin_trgm_ops" in indexdef


async def test_ended_tenancy_requires_end_fields(migrator_engine: AsyncEngine) -> None:
    agency = await create_agency(migrator_engine)
    tenancy = await create_tenancy(
        migrator_engine,
        agency,
        await create_property(migrator_engine, agency),
        status="active",
        start_date=date.today() - timedelta(days=30),
    )
    with pytest.raises(IntegrityError):
        async with migrator_engine.begin() as conn:
            await conn.execute(
                text("UPDATE tenancies SET status = 'ended' WHERE id = :t"), {"t": tenancy}
            )


async def test_app_user_can_write_own_agency_rows(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    """Guards the grants: the runtime role can do every write the services will need."""
    agency = await create_agency(migrator_engine)
    landlord, tenant = await create_user(migrator_engine), await create_user(migrator_engine)
    async with app_engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        prop = (
            await conn.execute(
                text(
                    "INSERT INTO properties (agency_id, address_line1, town, postcode, "
                    "jurisdiction, property_type, bedrooms, bathrooms, furnishing) VALUES "
                    "(:a, '1 X St', 'Leeds', 'LS1 1AA', 'england', 'flat', 1, 1, 'furnished') "
                    "RETURNING id"
                ),
                {"a": agency},
            )
        ).scalar_one()
        await conn.execute(
            text(
                "INSERT INTO property_landlords (agency_id, property_id, user_id) "
                "VALUES (:a, :p, :u)"
            ),
            {"a": agency, "p": prop, "u": landlord},
        )
        tenancy = (
            await conn.execute(
                text(
                    "INSERT INTO tenancies (agency_id, property_id, start_date, rent_pence, "
                    "rent_frequency) VALUES (:a, :p, current_date, 1000, 'monthly') RETURNING id"
                ),
                {"a": agency, "p": prop},
            )
        ).scalar_one()
        await conn.execute(
            text(
                "INSERT INTO tenancy_tenants (agency_id, tenancy_id, user_id) VALUES (:a, :t, :u)"
            ),
            {"a": agency, "t": tenancy, "u": tenant},
        )
        updated = [
            await conn.execute(
                text("UPDATE properties SET town = 'York' WHERE id = :p"), {"p": prop}
            ),
            await conn.execute(
                text("UPDATE tenancies SET rent_pence = 2000 WHERE id = :t"), {"t": tenancy}
            ),
        ]
        assert [r.rowcount for r in updated] == [1, 1]
        deleted = [
            await conn.execute(
                text("DELETE FROM property_landlords WHERE property_id = :p"), {"p": prop}
            ),
            await conn.execute(
                text("DELETE FROM tenancy_tenants WHERE tenancy_id = :t"), {"t": tenancy}
            ),
        ]
        assert [r.rowcount for r in deleted] == [1, 1]
