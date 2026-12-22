"""Migration 0011: self-managed workspaces, the owner_landlord role and their database rules."""

from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.factories import (
    create_agency,
    create_membership,
    create_property,
    create_self_managed_workspace,
    create_user,
)

pytestmark = pytest.mark.integration


async def test_existing_agencies_are_kind_agency_with_label_equal_to_name(
    migrator_engine: AsyncEngine,
) -> None:
    agency = await create_agency(migrator_engine, "Riverside Lettings")
    async with migrator_engine.connect() as conn:
        row = (
            await conn.execute(
                text("SELECT kind, owner_user_id, public_label FROM agencies WHERE id = :a"),
                {"a": agency},
            )
        ).one()
    assert tuple(row) == ("agency", None, "Riverside Lettings")


async def test_create_self_managed_workspace_function(migrator_engine: AsyncEngine) -> None:
    owner = await create_user(migrator_engine, full_name="Olivia Owner")
    agency, membership = await create_self_managed_workspace(migrator_engine, owner)
    async with migrator_engine.connect() as conn:
        a = (
            await conn.execute(
                text(
                    "SELECT name, kind, owner_user_id, public_label, slug FROM agencies "
                    "WHERE id = :a"
                ),
                {"a": agency},
            )
        ).one()
        m = (
            await conn.execute(
                text(
                    "SELECT m.agency_id, m.user_id, r.key, m.status FROM memberships m "
                    "JOIN roles r ON r.id = m.role_id WHERE m.id = :m"
                ),
                {"m": membership},
            )
        ).one()
    assert (a.name, a.kind, a.owner_user_id, a.public_label) == (
        "My properties",
        "self_managed",
        owner,
        "Private landlord",
    )
    # The slug is random, never derived from a name (it is shown on public listings).
    assert a.slug.startswith("landlord-") and "olivia" not in a.slug
    assert tuple(m) == (agency, owner, "owner_landlord", "active")


async def test_one_self_managed_workspace_per_owner(migrator_engine: AsyncEngine) -> None:
    owner = await create_user(migrator_engine)
    await create_self_managed_workspace(migrator_engine, owner)
    with pytest.raises(DBAPIError) as exc:
        await create_self_managed_workspace(migrator_engine, owner, name="Second")
    # A dedicated, distinguishable error (not a generic unique violation).
    assert getattr(exc.value.orig, "sqlstate", None) == "P0001"
    assert "workspace_exists" in str(exc.value.orig)


async def test_function_only_creates_a_workspace_for_the_scoped_user(
    migrator_engine: AsyncEngine,
) -> None:
    owner, someone_else = await create_user(migrator_engine), await create_user(migrator_engine)
    with pytest.raises(DBAPIError) as exc:
        async with migrator_engine.begin() as conn:
            await conn.execute(
                text("SELECT set_config('app.user_id', :u, true)"), {"u": str(someone_else)}
            )
            await conn.execute(
                text("SELECT * FROM create_self_managed_workspace(:o, 'Mine', 'Private landlord')"),
                {"o": owner},
            )
    assert "scoped user" in str(exc.value.orig)


@pytest.mark.parametrize(
    ("name", "label"), [("", "Private landlord"), ("Mine", ""), ("x" * 121, "L")]
)
async def test_function_validates_name_and_label(
    migrator_engine: AsyncEngine, name: str, label: str
) -> None:
    owner = await create_user(migrator_engine)
    with pytest.raises(DBAPIError):
        await create_self_managed_workspace(migrator_engine, owner, name=name, public_label=label)


async def test_owner_kind_check_and_label_length(migrator_engine: AsyncEngine) -> None:
    user = await create_user(migrator_engine)
    insert = text(
        "INSERT INTO agencies (name, slug, public_label, kind, owner_user_id) "
        "VALUES ('A', :s, :l, :k, :o)"
    )
    bad = [
        # self_managed without an owner, an agency with one, an unknown kind, bad labels
        {"s": "bad-kind-1", "l": "A", "k": "self_managed", "o": None},
        {"s": "bad-kind-2", "l": "A", "k": "agency", "o": user},
        {"s": "bad-kind-3", "l": "A", "k": "other", "o": None},
        {"s": "bad-label-1", "l": "", "k": "agency", "o": None},
        {"s": "bad-label-2", "l": "x" * 81, "k": "agency", "o": None},
    ]
    for params in bad:
        with pytest.raises(IntegrityError):
            async with migrator_engine.begin() as conn:
                await conn.execute(insert, params)


async def test_owner_landlord_membership_only_in_own_workspace(
    migrator_engine: AsyncEngine,
) -> None:
    owner = await create_user(migrator_engine)
    workspace, _ = await create_self_managed_workspace(migrator_engine, owner)
    agency = await create_agency(migrator_engine)
    other = await create_user(migrator_engine)
    for agency_id, user_id in [(agency, owner), (workspace, other), (agency, other)]:
        with pytest.raises(DBAPIError) as exc:
            await create_membership(migrator_engine, agency_id, user_id, "owner_landlord")
        assert "owner_landlord" in str(exc.value.orig)
    # Other roles are still fine in a workspace (co-owners are landlords).
    await create_membership(migrator_engine, workspace, other, "landlord")


async def test_approval_authority_is_landlord_in_self_managed_workspaces(
    migrator_engine: AsyncEngine,
) -> None:
    owner = await create_user(migrator_engine)
    workspace, _ = await create_self_managed_workspace(migrator_engine, owner)
    with pytest.raises(DBAPIError) as exc:
        await create_property(migrator_engine, workspace, approval_authority="agency")
    assert "approval authority" in str(exc.value.orig)
    prop = await create_property(migrator_engine, workspace, approval_authority="landlord")
    with pytest.raises(DBAPIError):
        async with migrator_engine.begin() as conn:
            await conn.execute(
                text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(workspace)}
            )
            await conn.execute(
                text("UPDATE properties SET approval_authority = 'agency' WHERE id = :p"),
                {"p": prop},
            )
    # Agencies keep both choices.
    agency = await create_agency(migrator_engine)
    await create_property(migrator_engine, agency, approval_authority="agency")


async def _as_app_user(
    app_engine: AsyncEngine, sql: str, *, user: UUID | None = None, agency: UUID | None = None
) -> list[tuple[object, ...]]:
    async with app_engine.begin() as conn:
        if user is not None:
            await conn.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": str(user)})
        if agency is not None:
            await conn.execute(
                text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)}
            )
        return [tuple(r) for r in await conn.execute(text(sql))]


async def test_app_user_reads_what_it_needs_in_a_workspace(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    """User scope (login, /auth/me, switch): the owner sees their workspace row and membership.
    Agency scope (every agency route): the workspace row and its memberships and roles."""
    owner = await create_user(migrator_engine)
    workspace, membership = await create_self_managed_workspace(migrator_engine, owner)
    other_owner = await create_user(migrator_engine)
    other_ws, _ = await create_self_managed_workspace(migrator_engine, other_owner)
    sql = (
        "SELECT a.id, a.kind, a.public_label, m.id, r.key FROM memberships m "
        "JOIN agencies a ON a.id = m.agency_id JOIN roles r ON r.id = m.role_id"
    )
    expected = [(workspace, "self_managed", "Private landlord", membership, "owner_landlord")]
    assert await _as_app_user(app_engine, sql, user=owner) == expected
    assert await _as_app_user(app_engine, sql, agency=workspace) == expected
    # Unscoped, or scoped to someone else: nothing.
    assert await _as_app_user(app_engine, sql) == []
    seen = await _as_app_user(app_engine, sql, user=other_owner, agency=other_ws)
    assert seen and workspace not in {r[0] for r in seen}


async def test_app_user_updates_only_name_and_label_of_its_own_workspace(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    owner = await create_user(migrator_engine)
    workspace, _ = await create_self_managed_workspace(migrator_engine, owner)
    agency = await create_agency(migrator_engine, "Agency Name")

    async def update(scope: UUID, sql: str, user: UUID = owner) -> int:
        async with app_engine.begin() as conn:
            await conn.execute(
                text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(scope)}
            )
            await conn.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": str(user)})
            return (await conn.execute(text(sql))).rowcount

    # A co-owner (landlord) scoped to the workspace is not the owner: no rows.
    co_owner = await create_user(migrator_engine)
    await create_membership(migrator_engine, workspace, co_owner, "landlord")
    assert await update(workspace, "UPDATE agencies SET name = 'Nope'", user=co_owner) == 0
    assert await update(workspace, "UPDATE agencies SET name = 'Nope'", user=uuid4()) == 0
    assert await update(workspace, "UPDATE agencies SET name = 'Flats', public_label = 'J'") == 1
    # An agency row is never updated from another workspace's scope. In its own scope it can be
    # (migration 0024, policy agencies_agency_update): the app checks workspace.manage, as it
    # does for every agency table.
    other_scope = f"UPDATE agencies SET name = 'Nope' WHERE id = '{agency}'"  # noqa: S608
    assert await update(workspace, other_scope) == 0
    assert await update(agency, "UPDATE agencies SET name = 'Renamed'") == 1
    for column in ("status", "advertising_status", "advertising_note", "created_by"):
        with pytest.raises(DBAPIError) as denied:
            await update(agency, f"UPDATE agencies SET {column} = NULL")  # noqa: S608
        assert "permission denied" in str(denied.value.orig)
    with pytest.raises(DBAPIError) as exc:
        await update(workspace, "UPDATE agencies SET kind = 'agency'")
    assert "permission denied" in str(exc.value.orig)
    with pytest.raises(DBAPIError):
        await update(workspace, "UPDATE agencies SET owner_user_id = NULL")
    async with migrator_engine.connect() as conn:
        names = dict(
            (
                await conn.execute(
                    text("SELECT id, name FROM agencies WHERE id IN (:w, :a)"),
                    {"w": workspace, "a": agency},
                )
            ).all()
        )
    assert names == {workspace: "Flats", agency: "Renamed"}


async def test_workspace_function_grants(migrator_engine: AsyncEngine) -> None:
    async with migrator_engine.connect() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT p.prosecdef, p.proconfig, "
                    "has_function_privilege('app_user', p.oid, 'EXECUTE'), "
                    "has_function_privilege('public', p.oid, 'EXECUTE') "
                    "FROM pg_proc p WHERE p.proname = 'create_self_managed_workspace'"
                )
            )
        ).one()
    assert row[0] is True
    assert row[1] == ["search_path=pg_catalog, public, pg_temp"]
    assert (row[2], row[3]) == (True, False)


async def test_workspace_function_works_for_a_non_superuser_owner(
    migrator_engine: AsyncEngine,
) -> None:
    """The test migrator is a superuser; RDS's is not. Prove the owner policies on agencies and
    memberships are what make the function work for an owner that is subject to RLS."""
    owner = await create_user(migrator_engine)
    call = text(
        "SELECT * FROM create_self_managed_workspace(:o, 'My properties', 'Private landlord')"
    )
    async with migrator_engine.connect() as conn:
        trans = await conn.begin()
        try:
            await conn.execute(text("CREATE ROLE sb1_fn_owner NOSUPERUSER NOBYPASSRLS NOLOGIN"))
            await conn.execute(text("GRANT app_migrator TO sb1_fn_owner"))
            await conn.execute(
                text("GRANT SELECT, INSERT ON agencies, memberships TO sb1_fn_owner")
            )
            await conn.execute(text("GRANT SELECT ON roles, users TO sb1_fn_owner"))
            await conn.execute(text("GRANT USAGE ON SCHEMA public TO sb1_fn_owner"))
            await conn.execute(
                text(
                    "ALTER FUNCTION create_self_managed_workspace(uuid, text, text) "
                    "OWNER TO sb1_fn_owner"
                )
            )
            await conn.execute(text("SET LOCAL ROLE app_user"))
            await conn.execute(
                text("SELECT set_config('app.user_id', :u, true)"), {"u": str(owner)}
            )
            await conn.execute(text("SAVEPOINT before_call"))
            agency, membership = (await conn.execute(call, {"o": owner})).one()
            assert isinstance(agency, UUID) and isinstance(membership, UUID)

            # RED: without the owner insert policy on memberships the call fails.
            await conn.execute(text("ROLLBACK TO SAVEPOINT before_call"))
            await conn.execute(text("RESET ROLE"))
            await conn.execute(text("DROP POLICY memberships_owner_insert ON memberships"))
            await conn.execute(text("SET LOCAL ROLE app_user"))
            await conn.execute(text("SAVEPOINT red"))
            with pytest.raises(DBAPIError) as exc:
                await conn.execute(call, {"o": owner})
            assert "row-level security" in str(exc.value.orig)
            await conn.execute(text("ROLLBACK TO SAVEPOINT red"))
        finally:
            await trans.rollback()


async def test_agency_name_length_check(migrator_engine: AsyncEngine) -> None:
    for name in ("", "x" * 121):
        with pytest.raises(IntegrityError):
            async with migrator_engine.begin() as conn:
                await conn.execute(
                    text("INSERT INTO agencies (name, slug, public_label) VALUES (:n, :s, 'L')"),
                    {"n": name, "s": f"len-{len(name)}"},
                )
