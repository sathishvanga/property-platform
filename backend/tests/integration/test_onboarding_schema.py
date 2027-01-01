from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.factories import (
    create_agency,
    create_membership,
    create_self_managed_workspace,
    create_signed_up_agency,
    create_user,
    set_workspace_state,
)
from tests.rls_helpers import forced_rls_tables

pytestmark = pytest.mark.integration


async def _agency(engine: AsyncEngine, agency: UUID) -> dict[str, Any]:
    async with engine.connect() as conn:
        row = (
            (await conn.execute(text("SELECT * FROM agencies WHERE id = :a"), {"a": agency}))
            .mappings()
            .one()
        )
        return dict(row)


async def _advertiser(engine: AsyncEngine, agency: UUID) -> dict[str, Any]:
    async with engine.connect() as conn:
        row = (
            (
                await conn.execute(
                    text("SELECT * FROM marketplace_advertisers WHERE agency_id = :a"),
                    {"a": agency},
                )
            )
            .mappings()
            .one()
        )
        return dict(row)


async def _scoped_exec(engine: AsyncEngine, agency: UUID, user: UUID, sql: str, **p: Any) -> None:
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        await conn.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": str(user)})
        await conn.execute(text(sql), p)


async def test_a_directly_inserted_agency_is_active_and_can_advertise(
    migrator_engine: AsyncEngine,
) -> None:
    agency = await create_agency(migrator_engine)
    row = await _agency(migrator_engine, agency)
    assert (row["status"], row["advertising_status"]) == ("active", "approved")
    assert (await _advertiser(migrator_engine, agency))["live"] is True


async def test_sign_up_creates_a_waiting_agency_with_an_active_admin(
    migrator_engine: AsyncEngine,
) -> None:
    user = await create_user(migrator_engine)
    agency, membership = await create_signed_up_agency(migrator_engine, user, label="Hartley Lets")
    row = await _agency(migrator_engine, agency)
    assert row["advertising_status"] == "waiting" and row["status"] == "active"
    assert row["kind"] == "agency" and row["created_by"] == user
    assert row["slug"].startswith("agency-") and len(row["slug"]) == 19
    assert row["terms_version"] == "test-terms" and row["terms_accepted_by"] == user
    advertiser = await _advertiser(migrator_engine, agency)
    assert advertiser["live"] is False and advertiser["is_agent"] is True
    async with migrator_engine.connect() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        got = (
            await conn.execute(
                text(
                    "SELECT r.key, m.status FROM memberships m JOIN roles r ON r.id = m.role_id "
                    "WHERE m.id = :m"
                ),
                {"m": membership},
            )
        ).one()
    assert tuple(got) == ("agency_admin", "active")


async def test_create_agency_is_only_for_the_scoped_user(migrator_engine: AsyncEngine) -> None:
    user, other = await create_user(migrator_engine), await create_user(migrator_engine)
    with pytest.raises(DBAPIError, match="scoped user"):
        async with migrator_engine.begin() as conn:
            await conn.execute(
                text("SELECT set_config('app.user_id', :u, true)"), {"u": str(other)}
            )
            await conn.execute(
                text("SELECT * FROM create_agency(:u, 'A B', 'A B', '{}'::jsonb, 't')"), {"u": user}
            )


async def test_the_fourth_agency_of_one_account_is_refused(migrator_engine: AsyncEngine) -> None:
    user = await create_user(migrator_engine)
    for _ in range(3):
        await create_signed_up_agency(migrator_engine, user)
    with pytest.raises(DBAPIError, match="agency_limit"):
        await create_signed_up_agency(migrator_engine, user)


async def test_the_runtime_role_cannot_change_status_or_advertising(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    user = await create_user(migrator_engine)
    agency, _ = await create_signed_up_agency(migrator_engine, user)
    for column, value in (("status", "suspended"), ("advertising_status", "approved")):
        with pytest.raises(DBAPIError, match="permission denied"):
            await _scoped_exec(
                app_engine,
                agency,
                user,
                f"UPDATE agencies SET {column} = :v WHERE id = :a",  # noqa: S608
                v=value,
                a=agency,
            )


async def test_the_runtime_role_edits_only_its_own_agency_details(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    user = await create_user(migrator_engine)
    mine, _ = await create_signed_up_agency(migrator_engine, user)
    other = await create_agency(migrator_engine)
    sql = "UPDATE agencies SET contact_phone = '0113 496 0001' WHERE id = :a"
    await _scoped_exec(app_engine, mine, user, sql, a=mine)
    await _scoped_exec(app_engine, mine, user, sql, a=other)  # matches no row under the policy
    assert (await _agency(migrator_engine, mine))["contact_phone"] == "0113 496 0001"
    assert (await _agency(migrator_engine, other))["contact_phone"] == ""


async def test_renaming_after_approval_goes_back_to_waiting(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    user = await create_user(migrator_engine)
    agency, _ = await create_signed_up_agency(migrator_engine, user)
    await set_workspace_state(migrator_engine, agency, advertising_status="approved")
    assert (await _advertiser(migrator_engine, agency))["live"] is True
    await _scoped_exec(
        app_engine,
        agency,
        user,
        "UPDATE agencies SET public_label = 'New Name' WHERE id = :a",
        a=agency,
    )
    assert (await _agency(migrator_engine, agency))["advertising_status"] == "waiting"
    assert (await _advertiser(migrator_engine, agency))["live"] is False
    # Writing the same name again changes nothing.
    await set_workspace_state(migrator_engine, agency, advertising_status="approved")
    await _scoped_exec(
        app_engine,
        agency,
        user,
        "UPDATE agencies SET public_label = 'New Name' WHERE id = :a",
        a=agency,
    )
    assert (await _agency(migrator_engine, agency))["advertising_status"] == "approved"


@pytest.mark.parametrize("label", ["Private landlord", "Rivergate Homes"])
async def test_a_landlord_waits_for_approval_whatever_the_name(
    label: str, app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    owner = await create_user(migrator_engine)
    workspace, _ = await create_self_managed_workspace(
        migrator_engine, owner, public_label=label, approved=False
    )
    assert (await _agency(migrator_engine, workspace))["advertising_status"] == "waiting"
    assert (await _advertiser(migrator_engine, workspace))["live"] is False
    # A new name is looked at again, "Private landlord" like any other.
    for new in ("Carter Lets", "private landlord "):
        await set_workspace_state(migrator_engine, workspace, advertising_status="approved")
        assert (await _advertiser(migrator_engine, workspace))["live"] is True
        await _scoped_exec(
            app_engine,
            workspace,
            owner,
            "UPDATE agencies SET public_label = :l WHERE id = :a",
            a=workspace,
            l=new,
        )
        assert (await _agency(migrator_engine, workspace))["advertising_status"] == "waiting"
        assert (await _advertiser(migrator_engine, workspace))["live"] is False


async def test_the_advertiser_row_follows_suspension_and_stated_details(
    migrator_engine: AsyncEngine,
) -> None:
    agency = await create_agency(migrator_engine)
    await set_workspace_state(migrator_engine, agency, status="suspended")
    assert (await _advertiser(migrator_engine, agency))["live"] is False
    async with migrator_engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE agencies SET status = 'active', redress_scheme = 'tpo', "
                "redress_number = 'T1', cmp_state = 'member', cmp_scheme = 'rics', "
                "fees_url = 'https://example.test/fees' WHERE id = :a"
            ),
            {"a": agency},
        )
    advertiser = await _advertiser(migrator_engine, agency)
    assert advertiser["live"] is True
    assert (advertiser["redress_scheme"], advertiser["cmp_scheme"]) == ("tpo", "rics")
    assert advertiser["fees_url"] == "https://example.test/fees"


async def test_scheme_details_must_be_consistent(migrator_engine: AsyncEngine) -> None:
    agency = await create_agency(migrator_engine)
    with pytest.raises(IntegrityError, match="agencies_cmp_scheme"):
        async with migrator_engine.begin() as conn:
            await conn.execute(
                text("UPDATE agencies SET cmp_state = 'member' WHERE id = :a"), {"a": agency}
            )
    owner = await create_user(migrator_engine)
    workspace, _ = await create_self_managed_workspace(migrator_engine, owner)
    with pytest.raises(IntegrityError, match="agencies_stated_agency_only"):
        async with migrator_engine.begin() as conn:
            await conn.execute(
                text("UPDATE agencies SET redress_scheme = 'tpo' WHERE id = :a"), {"a": workspace}
            )


async def test_status_changed_at_moves_only_with_the_status(migrator_engine: AsyncEngine) -> None:
    agency = await create_agency(migrator_engine)
    membership = await create_membership(
        migrator_engine, agency, await create_user(migrator_engine), "tenant", status="pending"
    )

    async def stamps() -> tuple[datetime, datetime | None]:
        async with migrator_engine.connect() as conn:
            await conn.execute(
                text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)}
            )
            row = (
                await conn.execute(
                    text("SELECT status_changed_at, invite_sent_at FROM memberships WHERE id = :m"),
                    {"m": membership},
                )
            ).one()
            return row[0], row[1]

    first, sent = await stamps()
    assert sent is not None  # a row written without the column counts as invited now
    old = datetime.now(UTC) - timedelta(days=3)
    async with migrator_engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        await conn.execute(
            text("UPDATE memberships SET status_changed_at = :t, updated_at = now() WHERE id = :m"),
            {"t": old, "m": membership},
        )
    assert (await stamps())[0] == old
    async with migrator_engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        await conn.execute(
            text("UPDATE memberships SET status = 'active' WHERE id = :m"), {"m": membership}
        )
    assert (await stamps())[0] > old


async def test_operator_actions_is_closed_to_the_runtime_role(app_engine: AsyncEngine) -> None:
    assert await forced_rls_tables(app_engine, ["operator_actions"]) == {"operator_actions"}
    async with app_engine.connect() as conn:
        grants = (
            await conn.execute(
                text(
                    "SELECT privilege_type FROM information_schema.role_table_grants "
                    "WHERE grantee = 'app_user' AND table_name = 'operator_actions'"
                )
            )
        ).all()
        assert grants == []
        only_select = (
            await conn.execute(
                text(
                    "SELECT array_agg(privilege_type::text ORDER BY 1) "
                    "FROM information_schema.role_table_grants "
                    "WHERE grantee = 'app_user' AND table_name = 'marketplace_advertisers'"
                )
            )
        ).scalar_one()
    assert only_select == ["SELECT"]


async def test_a_hidden_advertiser_stops_the_published_listing_lookup(
    migrator_engine: AsyncEngine,
) -> None:
    from tests.factories import create_listing, create_property

    agency = await create_agency(migrator_engine)
    listing = await create_listing(
        migrator_engine, agency, await create_property(migrator_engine, agency), status="published"
    )
    async with migrator_engine.connect() as conn:
        slug = (
            await conn.execute(text("SELECT slug FROM listings WHERE id = :l"), {"l": listing})
        ).scalar_one()

    async def resolved() -> UUID | None:
        async with migrator_engine.connect() as conn:
            found: UUID | None = (
                await conn.execute(text("SELECT published_listing_agency(:s)"), {"s": slug})
            ).scalar_one()
            return found

    assert await resolved() == agency
    await set_workspace_state(migrator_engine, agency, advertising_status="waiting")
    assert await resolved() is None
    await set_workspace_state(migrator_engine, agency, advertising_status="approved")
    await set_workspace_state(migrator_engine, agency, status="suspended")
    assert await resolved() is None


async def test_reminders_skip_suspended_workspaces(migrator_engine: AsyncEngine) -> None:
    active, suspended = await create_agency(migrator_engine), await create_agency(migrator_engine)
    await set_workspace_state(migrator_engine, suspended, status="suspended")
    async with migrator_engine.connect() as conn:
        for_reminders = set((await conn.execute(text("SELECT agencies_for_reminders()"))).scalars())
        for_maintenance = set(
            (await conn.execute(text("SELECT agencies_for_maintenance()"))).scalars()
        )
    assert active in for_reminders and suspended not in for_reminders
    assert {active, suspended} <= for_maintenance
