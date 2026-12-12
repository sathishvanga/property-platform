from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.factories import (
    add_application_person,
    create_agency,
    create_application,
    create_application_check,
    create_listing,
    create_listing_photo,
    create_property,
    create_tenancy,
    create_user,
    random_slug,
)
from tests.rls_helpers import assert_agency_isolated, assert_write_rejected, forced_rls_tables

pytestmark = pytest.mark.integration
TABLES = ["listings", "listing_photos", "applications", "application_people", "application_checks"]


async def _lettings(engine: AsyncEngine, agency: UUID) -> dict[str, UUID]:
    prop = await create_property(engine, agency)
    listing = await create_listing(engine, agency, prop, status="published")
    photo = await create_listing_photo(engine, agency, listing)
    lead = await create_user(engine)
    application = await create_application(engine, agency, listing, lead)
    async with engine.connect() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        person: UUID = (
            await conn.execute(
                text("SELECT id FROM application_people WHERE application_id = :a"),
                {"a": application},
            )
        ).scalar_one()
    await create_application_check(engine, agency, person, "right_to_rent")
    return {
        "agency": agency,
        "property": prop,
        "listing": listing,
        "photo": photo,
        "lead": lead,
        "application": application,
        "person": person,
    }


@pytest.fixture
async def two(migrator_engine: AsyncEngine) -> dict[str, dict[str, UUID]]:
    a = await _lettings(migrator_engine, await create_agency(migrator_engine))
    b = await _lettings(migrator_engine, await create_agency(migrator_engine))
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
            "INSERT INTO listings (agency_id, property_id, slug, headline, description, "
            "area_label, rent_pence, rent_frequency, available_from) VALUES (:b, :p, :slug, 'h', "
            "'d', 'x', 1000, 'monthly', current_date)",
            {"b": b["agency"], "p": b["property"], "slug": random_slug()},
        ),
        (
            "INSERT INTO listing_photos (agency_id, listing_id, position) VALUES (:b, :l, 7)",
            {"b": b["agency"], "l": b["listing"]},
        ),
        (
            "INSERT INTO applications (agency_id, listing_id, property_id, lead_user_id, "
            "move_in_date) VALUES (:b, :l, :p, :u, current_date)",
            {"b": b["agency"], "l": b["listing"], "p": b["property"], "u": a["lead"]},
        ),
        (
            "INSERT INTO application_people (agency_id, application_id, kind, full_name) "
            "VALUES (:b, :app, 'occupier', 'X')",
            {"b": b["agency"], "app": b["application"]},
        ),
        (
            "INSERT INTO application_checks (agency_id, application_person_id, check_type_id) "
            "VALUES (:b, :p, 2)",
            {"b": b["agency"], "p": b["person"]},
        ),
    ]
    for sql, params in cases:
        await assert_write_rejected(app_engine, scope=a["agency"], sql=sql, params=params)


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO listings (agency_id, property_id, slug, headline, description, area_label, "
        "rent_pence, rent_frequency, available_from) VALUES (:a, :other_property, :slug, 'h', "
        "'d', 'x', 1000, 'monthly', current_date)",
        "INSERT INTO listing_photos (agency_id, listing_id, position) "
        "VALUES (:a, :other_listing, 9)",
        "INSERT INTO applications (agency_id, listing_id, property_id, lead_user_id, "
        "move_in_date) VALUES (:a, :other_listing, :other_property, :user, current_date)",
        "INSERT INTO application_people (agency_id, application_id, kind, full_name) "
        "VALUES (:a, :other_application, 'occupier', 'X')",
        "INSERT INTO application_checks (agency_id, application_person_id, check_type_id) "
        "VALUES (:a, :other_person, 3)",
    ],
)
async def test_composite_foreign_keys_block_cross_agency_links(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]], sql: str
) -> None:
    a, b = two["a"], two["b"]
    # agency b property with no listing: only the composite FK can reject the insert
    b_bare_property = await create_property(migrator_engine, b["agency"])
    params = {
        "a": a["agency"],
        "user": a["lead"],
        "slug": random_slug(),
        "other_property": b_bare_property if "INTO listings" in sql else b["property"],
        "other_listing": b["listing"],
        "other_application": b["application"],
        "other_person": b["person"],
    }
    with pytest.raises(IntegrityError) as exc:
        async with migrator_engine.begin() as conn:
            await conn.execute(
                text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(a["agency"])}
            )
            await conn.execute(text(sql), {k: v for k, v in params.items() if f":{k}" in sql})
    assert exc.value.orig.sqlstate == "23503"  # type: ignore[union-attr]


async def test_application_property_must_match_listing(migrator_engine: AsyncEngine) -> None:
    agency = await create_agency(migrator_engine)
    p1, p2 = (
        await create_property(migrator_engine, agency),
        await create_property(migrator_engine, agency),
    )
    listing = await create_listing(migrator_engine, agency, p1, status="published")
    with pytest.raises(IntegrityError):
        async with migrator_engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO applications (agency_id, listing_id, property_id, lead_user_id, "
                    "move_in_date) VALUES (:a, :l, :p, :u, current_date)"
                ),
                {"a": agency, "l": listing, "p": p2, "u": await create_user(migrator_engine)},
            )


async def test_one_open_listing_per_property(migrator_engine: AsyncEngine) -> None:
    agency = await create_agency(migrator_engine)
    prop = await create_property(migrator_engine, agency)
    await create_listing(migrator_engine, agency, prop, status="closed")
    await create_listing(migrator_engine, agency, prop, status="draft")
    with pytest.raises(IntegrityError):
        await create_listing(migrator_engine, agency, prop, status="published")


@pytest.mark.parametrize("slug", ["short", "has-dash-1234", "toolongslug12345", "abc def ghij"])
async def test_listing_slug_format(migrator_engine: AsyncEngine, slug: str) -> None:
    agency = await create_agency(migrator_engine)
    with pytest.raises(IntegrityError):
        await create_listing(
            migrator_engine, agency, await create_property(migrator_engine, agency), slug=slug
        )


@pytest.mark.parametrize(
    "overrides",
    [
        {"headline": "x" * 121},
        {"area_label": "x" * 81},
        {"description": "x" * 5001},
        {"rent_pence": 0},
    ],
)
async def test_listing_limits(migrator_engine: AsyncEngine, overrides: dict[str, object]) -> None:
    agency = await create_agency(migrator_engine)
    with pytest.raises(IntegrityError):
        await create_listing(
            migrator_engine,
            agency,
            await create_property(migrator_engine, agency),
            **overrides,  # type: ignore[arg-type]
        )


async def test_photo_positions_unique_but_swappable_in_one_transaction(
    migrator_engine: AsyncEngine,
) -> None:
    agency = await create_agency(migrator_engine)
    listing = await create_listing(
        migrator_engine, agency, await create_property(migrator_engine, agency)
    )
    p0 = await create_listing_photo(migrator_engine, agency, listing, position=0)
    p1 = await create_listing_photo(migrator_engine, agency, listing, position=1)
    with pytest.raises(IntegrityError):
        await create_listing_photo(migrator_engine, agency, listing, position=1)
    async with migrator_engine.begin() as conn:
        await conn.execute(text("UPDATE listing_photos SET position = 1 WHERE id = :i"), {"i": p0})
        await conn.execute(text("UPDATE listing_photos SET position = 0 WHERE id = :i"), {"i": p1})
    with pytest.raises(IntegrityError, match="listing_photos_ready_size"):
        await create_listing_photo(
            migrator_engine, agency, listing, position=10, status="ready", width=None
        )


async def test_one_open_application_per_listing_and_lead(migrator_engine: AsyncEngine) -> None:
    agency = await create_agency(migrator_engine)
    listing = await create_listing(
        migrator_engine, agency, await create_property(migrator_engine, agency), status="published"
    )
    lead = await create_user(migrator_engine)
    await create_application(migrator_engine, agency, listing, lead, status="withdrawn")
    await create_application(migrator_engine, agency, listing, lead, status="rejected")
    await create_application(migrator_engine, agency, listing, lead)
    with pytest.raises(IntegrityError):
        await create_application(migrator_engine, agency, listing, lead, status="under_review")


async def test_one_lead_person_per_application(migrator_engine: AsyncEngine) -> None:
    agency = await create_agency(migrator_engine)
    listing = await create_listing(
        migrator_engine, agency, await create_property(migrator_engine, agency), status="published"
    )
    app_id = await create_application(
        migrator_engine, agency, listing, await create_user(migrator_engine)
    )
    with pytest.raises(IntegrityError):
        await add_application_person(
            migrator_engine,
            agency,
            app_id,
            kind="lead",
            user_id=await create_user(migrator_engine),
        )
    with pytest.raises(IntegrityError):  # an occupier has no finances
        await add_application_person(
            migrator_engine, agency, app_id, kind="occupier", employment_status="employed"
        )
    await add_application_person(
        migrator_engine,
        agency,
        app_id,
        kind="joint_applicant",
        email="joint@example.test",
        employment_status="student",
    )


async def test_application_state_fields(migrator_engine: AsyncEngine) -> None:
    agency = await create_agency(migrator_engine)
    listing = await create_listing(
        migrator_engine, agency, await create_property(migrator_engine, agency), status="published"
    )
    app_id = await create_application(
        migrator_engine, agency, listing, await create_user(migrator_engine)
    )
    for stmt in (
        "UPDATE applications SET status = 'approved' WHERE id = :i",
        "UPDATE applications SET status = 'withdrawn' WHERE id = :i",
        "UPDATE applications SET status = 'rejected', decided_at = now(), "
        "decided_by = lead_user_id WHERE id = :i",
        "UPDATE applications SET children_count = 21 WHERE id = :i",
    ):
        with pytest.raises(DBAPIError):
            async with migrator_engine.begin() as conn:
                await conn.execute(text(stmt), {"i": app_id})


async def test_recorded_check_needs_checker(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    with pytest.raises(IntegrityError):
        await create_application_check(
            migrator_engine, two["a"]["agency"], two["a"]["person"], "credit", status="passed"
        )
    await create_application_check(
        migrator_engine,
        two["a"]["agency"],
        two["a"]["person"],
        "credit",
        status="passed",
        checked_by=two["a"]["lead"],
    )


async def test_tenancy_application_must_be_same_agency(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    with pytest.raises(IntegrityError):
        await create_tenancy(
            migrator_engine,
            two["a"]["agency"],
            two["a"]["property"],
            application_id=two["b"]["application"],
        )
    await create_tenancy(
        migrator_engine,
        two["a"]["agency"],
        two["a"]["property"],
        application_id=two["a"]["application"],
    )


async def test_published_listing_agency_function(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    agency = await create_agency(migrator_engine)
    prop = await create_property(migrator_engine, agency)
    published_slug, draft_slug = random_slug(), random_slug()
    closed_slug = random_slug()
    await create_listing(migrator_engine, agency, prop, status="closed", slug=closed_slug)
    await create_listing(migrator_engine, agency, prop, status="published", slug=published_slug)
    other = await create_property(migrator_engine, agency)
    await create_listing(migrator_engine, agency, other, status="draft", slug=draft_slug)
    async with app_engine.connect() as conn:  # no agency scope at all
        found = (
            await conn.execute(text("SELECT published_listing_agency(:s)"), {"s": published_slug})
        ).scalar_one()
        draft = (
            await conn.execute(text("SELECT published_listing_agency(:s)"), {"s": draft_slug})
        ).scalar_one()
        unknown = (
            await conn.execute(text("SELECT published_listing_agency(:s)"), {"s": "nosuchslug12"})
        ).scalar_one()
        closed = (
            await conn.execute(text("SELECT published_listing_agency(:s)"), {"s": closed_slug})
        ).scalar_one()
        visible = (await conn.execute(text("SELECT count(*) FROM listings"))).scalar_one()
    assert (found, draft, unknown, closed, visible) == (agency, None, None, None, 0)


async def test_check_types_are_not_agency_scoped(app_engine: AsyncEngine) -> None:
    async with app_engine.connect() as conn:
        keys = (await conn.execute(text("SELECT key FROM check_types"))).scalars().all()
    assert len(keys) == 4


def test_registry_knows_lettings_tables() -> None:
    from app.models_registry import Base

    assert set(TABLES) | {"check_types"} <= set(Base.metadata.tables)


async def test_app_user_writes_are_scoped_to_the_owner_agency(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a, b = two["a"], two["b"]
    async with app_engine.begin() as conn:
        await conn.execute(
            text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(a["agency"])}
        )
        updated = await conn.execute(
            text("UPDATE listings SET headline = 'Updated' WHERE id = :i"), {"i": a["listing"]}
        )
        assert updated.rowcount == 1
        foreign = await conn.execute(
            text("UPDATE listings SET headline = 'Hacked' WHERE id = :i"), {"i": b["listing"]}
        )
        assert foreign.rowcount == 0
        inserted = await conn.execute(
            text("INSERT INTO listing_photos (agency_id, listing_id, position) VALUES (:a, :l, 5)"),
            {"a": a["agency"], "l": a["listing"]},
        )
        assert inserted.rowcount == 1
        deleted = await conn.execute(
            text("DELETE FROM listing_photos WHERE listing_id = :l AND position = 5"),
            {"l": a["listing"]},
        )
        assert deleted.rowcount == 1
        foreign_del = await conn.execute(
            text("DELETE FROM listing_photos WHERE id = :i"), {"i": b["photo"]}
        )
        assert foreign_del.rowcount == 0
        person_up = await conn.execute(
            text("UPDATE application_people SET full_name = 'Renamed' WHERE id = :i"),
            {"i": a["person"]},
        )
        assert person_up.rowcount == 1
        check_up = await conn.execute(
            text("UPDATE application_checks SET note = 'n' WHERE application_person_id = :i"),
            {"i": a["person"]},
        )
        assert check_up.rowcount == 1
        app_up = await conn.execute(
            text("UPDATE applications SET message = 'hi' WHERE id = :i"), {"i": a["application"]}
        )
        assert app_up.rowcount == 1


@pytest.mark.parametrize(
    "table", ["listings", "applications", "application_people", "application_checks"]
)
async def test_app_user_cannot_delete_where_no_grant(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]], table: str
) -> None:
    await assert_write_rejected(
        app_engine,
        scope=two["a"]["agency"],
        sql=f"DELETE FROM {table} WHERE agency_id = :a",  # noqa: S608
        params={"a": two["a"]["agency"]},
        expect="permission denied",
    )


async def test_published_listing_agency_works_for_a_non_superuser_owner(
    migrator_engine: AsyncEngine,
) -> None:
    """On RDS the function owner is not a superuser: listings_owner_select must carry it."""
    agency = await create_agency(migrator_engine)
    slug = random_slug()
    await create_listing(
        migrator_engine,
        agency,
        await create_property(migrator_engine, agency),
        status="published",
        slug=slug,
    )
    call = text("SELECT published_listing_agency(:s)")
    async with migrator_engine.connect() as conn:
        trans = await conn.begin()
        try:
            cat = (
                await conn.execute(
                    text(
                        "SELECT p.prosecdef, p.proconfig, pol.polcmd::text, "
                        "(SELECT array_agg(r.rolname) FROM pg_roles r "
                        " WHERE r.oid = ANY(pol.polroles)) "
                        "FROM pg_proc p, pg_policy pol "
                        "WHERE p.proname = 'published_listing_agency' "
                        "AND pol.polname = 'listings_owner_select'"
                    )
                )
            ).one()
            assert cat[0] is True
            assert "search_path=public, pg_temp" in cat[1]
            assert cat[2] == "r"
            assert cat[3] == ["app_migrator"]

            await conn.execute(text("CREATE ROLE b3_fn_owner NOSUPERUSER NOBYPASSRLS NOLOGIN"))
            await conn.execute(text("GRANT app_migrator TO b3_fn_owner"))
            await conn.execute(text("GRANT SELECT ON listings TO b3_fn_owner"))
            await conn.execute(text("GRANT USAGE ON SCHEMA public TO b3_fn_owner"))
            await conn.execute(
                text("ALTER FUNCTION published_listing_agency(text) OWNER TO b3_fn_owner")
            )
            await conn.execute(text("SET LOCAL ROLE app_user"))
            assert (await conn.execute(call, {"s": slug})).scalar_one() == agency

            # RED: without the policy the non-superuser owner sees no rows
            await conn.execute(text("RESET ROLE"))
            await conn.execute(text("DROP POLICY listings_owner_select ON listings"))
            await conn.execute(text("SET LOCAL ROLE app_user"))
            assert (await conn.execute(call, {"s": slug})).scalar_one() is None
        finally:
            await trans.rollback()
