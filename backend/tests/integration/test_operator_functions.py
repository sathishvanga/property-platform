import importlib.util
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.platform.service import ACTIVITY_ACTIONS
from tests.factories import (
    call_as,
    create_agency,
    create_membership,
    create_property,
    create_self_managed_workspace,
    create_signed_up_agency,
    create_tenancy,
    create_user,
    make_operator,
    set_last_login,
)

pytestmark = pytest.mark.integration
REASON = "Looked at the agency's details"
OPERATOR_CALLS = [
    "SELECT operator_overview()",
    "SELECT operator_workspaces(NULL, NULL, NULL, NULL, NULL, 25, 0)",
    "SELECT operator_workspace(gen_random_uuid())",
    "SELECT operator_workspace_action(gen_random_uuid(), 'suspend', 'a reason long enough', NULL)",
    "SELECT operator_create_agency('A B', 'A B', 'a reason long enough')",
    "SELECT operator_add_admin(gen_random_uuid(), gen_random_uuid(), 'a reason long enough', "
    "'A Name', 'a@example.test')",
    "SELECT operator_account(gen_random_uuid())",
    "SELECT operator_resend_invite(gen_random_uuid())",
    "SELECT operator_grant(gen_random_uuid(), 'a reason long enough')",
    "SELECT operator_revoke(gen_random_uuid(), 'a reason long enough')",
    "SELECT operator_activity(NULL, NULL, 50, 0)",
    "SELECT operator_workspace_states(ARRAY[gen_random_uuid()])",
]


@pytest.fixture
async def operator(migrator_engine: AsyncEngine) -> UUID:
    user = await create_user(migrator_engine, full_name="Olive Operator")
    await make_operator(migrator_engine, user)
    return user


@pytest.mark.parametrize("sql", OPERATOR_CALLS)
async def test_every_operator_function_refuses_other_sessions(
    sql: str, app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    member = await create_user(migrator_engine)
    await create_membership(
        migrator_engine, await create_agency(migrator_engine), member, "agency_admin"
    )
    with pytest.raises(DBAPIError, match="operators only"):
        await call_as(app_engine, member, sql)
    with pytest.raises(DBAPIError, match="operators only"):
        async with app_engine.begin() as conn:  # no user scope at all
            await conn.execute(text(sql))


async def test_internal_helpers_are_not_callable_by_the_runtime_role(
    app_engine: AsyncEngine, operator: UUID
) -> None:
    with pytest.raises(DBAPIError, match="permission denied"):
        await call_as(app_engine, operator, "SELECT operator_check()")


async def test_workspace_row_counts_and_detail_hold_no_records(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine, operator: UUID
) -> None:
    name = f"Counted {uuid4().hex[:8]}"
    agency = await create_agency(migrator_engine, name)
    admin = await create_user(migrator_engine, full_name="Ada Admin")
    await create_membership(migrator_engine, agency, admin, "agency_admin")
    await set_last_login(migrator_engine, admin)
    await create_membership(
        migrator_engine, agency, await create_user(migrator_engine), "agency_staff"
    )
    tenant = await create_user(migrator_engine, full_name="Tess Tenant-Marker")
    await create_membership(migrator_engine, agency, tenant, "tenant")
    prop = await create_property(migrator_engine, agency)
    await create_tenancy(migrator_engine, agency, prop, status="active")

    listed: dict[str, Any] = await call_as(
        app_engine,
        operator,
        "SELECT operator_workspaces(:q, NULL, NULL, NULL, NULL, 25, 0)",
        q=name,
    )
    assert listed["total"] == 1
    row = listed["items"][0]
    assert (row["admins"], row["staff"], row["properties"], row["active_tenancies"]) == (1, 1, 1, 1)
    assert row["last_team_sign_in"] is not None

    detail: dict[str, Any] = await call_as(
        app_engine, operator, "SELECT operator_workspace(:a)", a=agency
    )
    assert [p["full_name"] for p in detail["people"]] == ["Ada Admin"]
    assert "Tess Tenant-Marker" not in str(detail)  # tenants are never in the answer
    assert not {"tenancies", "tenants", "landlords", "address_line1"} & set(detail)
    by_email: dict[str, Any] = await call_as(
        app_engine,
        operator,
        "SELECT operator_workspaces((SELECT email::text FROM users WHERE id = :u), "
        "NULL, NULL, NULL, NULL, 25, 0)",
        u=admin,
    )
    assert [i["id"] for i in by_email["items"]] == [str(agency)]


async def test_actions_move_the_states_and_write_history(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine, operator: UUID
) -> None:
    founder = await create_user(migrator_engine)
    agency, _ = await create_signed_up_agency(migrator_engine, founder, label="Stale Check")
    action = "SELECT operator_workspace_action(:a, :act, :r, :l)"
    with pytest.raises(DBAPIError, match="stale_state"):
        await call_as(app_engine, operator, action, a=agency, act="approve", r=REASON, l="Other")
    await call_as(app_engine, operator, action, a=agency, act="approve", r=REASON, l="Stale Check")
    with pytest.raises(DBAPIError, match="no_change"):
        await call_as(
            app_engine, operator, action, a=agency, act="approve", r=REASON, l="Stale Check"
        )
    await call_as(
        app_engine, operator, action, a=agency, act="suspend", r="Reported many times", l=None
    )
    detail = await call_as(app_engine, operator, "SELECT operator_workspace(:a)", a=agency)
    assert (detail["status"], detail["advertising_status"]) == ("suspended", "approved")
    assert detail["suspension_note"] == "Reported many times"
    assert [h["action"] for h in detail["history"]] == ["workspace.suspend", "advertising.approve"]
    assert detail["history"][0]["operator_name"] == "Olive Operator"
    await call_as(app_engine, operator, action, a=agency, act="reinstate", r=REASON, l=None)
    await call_as(
        app_engine, operator, action, a=agency, act="refuse", r="Add your redress scheme", l=None
    )
    detail = await call_as(app_engine, operator, "SELECT operator_workspace(:a)", a=agency)
    assert (detail["status"], detail["suspension_note"]) == ("active", "")
    assert (detail["advertising_status"], detail["advertising_note"]) == (
        "refused",
        "Add your redress scheme",
    )
    with pytest.raises(DBAPIError, match="not_found"):
        await call_as(app_engine, operator, action, a=uuid4(), act="suspend", r=REASON, l=None)


def test_the_activity_list_matches_the_migration() -> None:
    """The route refuses a filter that is not on the list; the function reads by the list."""
    path = Path(__file__).parents[2] / "migrations" / "versions" / "0024_agency_onboarding.py"
    spec = importlib.util.spec_from_file_location("migration_0024", path)
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    assert tuple(migration.ACTIVITY_ACTIONS) == ACTIVITY_ACTIONS


async def test_a_private_landlord_workspace_cannot_be_refused(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine, operator: UUID
) -> None:
    """D46: the rule is in the function, so no caller of it can get round it."""
    owner = await create_user(migrator_engine)
    workspace, _ = await create_self_managed_workspace(migrator_engine, owner)
    action = "SELECT operator_workspace_action(:a, 'refuse', :r, NULL)"
    with pytest.raises(DBAPIError, match="private_landlord"):
        await call_as(app_engine, operator, action, a=workspace, r=REASON)
    detail = await call_as(app_engine, operator, "SELECT operator_workspace(:a)", a=workspace)
    assert (detail["advertising_status"], detail["history"]) == ("approved", [])
    # With a name of its own the workspace is reviewed, and can be refused.
    async with migrator_engine.begin() as conn:
        await conn.execute(
            text("UPDATE agencies SET public_label = 'Rose Lettings' WHERE id = :a"),
            {"a": workspace},
        )
    await call_as(app_engine, operator, action, a=workspace, r=REASON)
    detail = await call_as(app_engine, operator, "SELECT operator_workspace(:a)", a=workspace)
    assert detail["advertising_status"] == "refused"


async def test_request_review_is_only_for_the_scoped_refused_workspace(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine, operator: UUID
) -> None:
    founder = await create_user(migrator_engine)
    agency, _ = await create_signed_up_agency(migrator_engine, founder)

    async def ask() -> None:
        async with app_engine.begin() as conn:
            await conn.execute(
                text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)}
            )
            await conn.execute(text("SELECT request_advertising_review(:a)"), {"a": agency})

    with pytest.raises(DBAPIError, match="not_refused"):
        await ask()
    await call_as(
        app_engine,
        operator,
        "SELECT operator_workspace_action(:a, 'refuse', :r, NULL)",
        a=agency,
        r="Add your redress scheme",
    )
    await ask()
    detail = await call_as(app_engine, operator, "SELECT operator_workspace(:a)", a=agency)
    assert (detail["advertising_status"], detail["advertising_note"]) == ("waiting", "")
    elsewhere = await create_agency(migrator_engine)
    with pytest.raises(DBAPIError, match="scoped workspace"):
        async with app_engine.begin() as conn:  # another workspace's scope
            await conn.execute(
                text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(elsewhere)}
            )
            await conn.execute(text("SELECT request_advertising_review(:a)"), {"a": agency})


async def test_add_admin_invites_a_stranger_and_promotes_active_staff(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine, operator: UUID
) -> None:
    agency = await create_agency(migrator_engine)
    stranger = await create_user(migrator_engine)
    staff = await create_user(migrator_engine)
    staff_membership = await create_membership(migrator_engine, agency, staff, "agency_staff")
    add = "SELECT operator_add_admin(:a, :u, :r, 'Typed Name', 'Typed@Example.test ')"
    invited = await call_as(app_engine, operator, add, a=agency, u=stranger, r=REASON)
    promoted = await call_as(app_engine, operator, add, a=agency, u=staff, r=REASON)
    assert invited["active"] is False and promoted["active"] is True
    async with migrator_engine.connect() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        rows = {
            (r[0], r[1]): r[2]
            for r in await conn.execute(
                text(
                    "SELECT m.user_id, r.key, m.status FROM memberships m "
                    "JOIN roles r ON r.id = m.role_id WHERE m.agency_id = :a"
                ),
                {"a": agency},
            )
        }
    assert rows[(stranger, "agency_admin")] == "pending"
    assert rows[(staff, "agency_admin")] == "active"
    assert rows[(staff, "agency_staff")] == "removed"
    # What the operator typed is kept for a row not accepted yet (D47); an accepted one
    # (the promoted member of staff) keeps nothing typed.
    async with migrator_engine.connect() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        typed = {
            r[0]: (r[1], r[2], r[3] is not None)
            for r in await conn.execute(
                text(
                    "SELECT m.user_id, m.invite_full_name, m.invite_email, m.accepted_at "
                    "FROM memberships m JOIN roles r ON r.id = m.role_id "
                    "WHERE m.agency_id = :a AND r.key = 'agency_admin'"
                ),
                {"a": agency},
            )
        }
    assert typed[stranger] == ("Typed Name", "typed@example.test", False)
    assert typed[staff] == ("", "", True)
    assert staff_membership != UUID(promoted["membership_id"])
    with pytest.raises(DBAPIError, match="already_admin"):
        await call_as(app_engine, operator, add, a=agency, u=staff, r=REASON)
    owner = await create_user(migrator_engine)
    from tests.factories import create_self_managed_workspace

    workspace, _ = await create_self_managed_workspace(migrator_engine, owner)
    with pytest.raises(DBAPIError, match="not_agency"):
        await call_as(app_engine, operator, add, a=workspace, u=stranger, r=REASON)


async def test_add_admin_refuses_a_platform_operator(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine, operator: UUID
) -> None:
    """Security review M3 (spec 12, D52): themselves or a colleague, and a colleague who is
    on the agency's staff is not promoted either."""
    agency = await create_agency(migrator_engine)
    add = "SELECT operator_add_admin(:a, :u, :r, 'Typed Name', 'typed@example.test')"
    colleague = await create_user(migrator_engine)
    await set_last_login(migrator_engine, colleague)
    await call_as(app_engine, operator, "SELECT operator_grant(:u, :r)", u=colleague, r=REASON)
    for target in (operator, colleague):
        with pytest.raises(DBAPIError, match="operator_target"):
            await call_as(app_engine, operator, add, a=agency, u=target, r=REASON)
    await create_membership(migrator_engine, agency, colleague, "agency_staff")
    with pytest.raises(DBAPIError, match="operator_target"):
        await call_as(app_engine, operator, add, a=agency, u=colleague, r=REASON)
    async with migrator_engine.connect() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        admins = (
            await conn.execute(
                text(
                    "SELECT count(*) FROM memberships m JOIN roles r ON r.id = m.role_id "
                    "WHERE m.agency_id = :a AND r.key = 'agency_admin'"
                ),
                {"a": agency},
            )
        ).scalar_one()
    assert admins == 0


async def test_add_admin_refuses_a_suspended_agency_and_a_second_invite_at_once(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine, operator: UUID
) -> None:
    """Security review L5 and L6 (spec 12, D53 and D54)."""
    from datetime import UTC, datetime, timedelta

    from tests.factories import set_invite_sent, set_workspace_state

    agency = await create_agency(migrator_engine)
    add = "SELECT operator_add_admin(:a, :u, :r, 'Typed Name', 'typed@example.test')"
    stranger = await create_user(migrator_engine)
    invited = await call_as(app_engine, operator, add, a=agency, u=stranger, r=REASON)
    with pytest.raises(DBAPIError, match="too_soon"):
        await call_as(app_engine, operator, add, a=agency, u=stranger, r=REASON)
    membership = UUID(invited["membership_id"])
    await set_invite_sent(migrator_engine, agency, membership, datetime.now(UTC) - timedelta(1))
    again = await call_as(app_engine, operator, add, a=agency, u=stranger, r=REASON)
    assert again["membership_id"] == invited["membership_id"]

    await set_workspace_state(migrator_engine, agency, status="suspended")
    await set_invite_sent(migrator_engine, agency, membership, datetime.now(UTC) - timedelta(1))
    with pytest.raises(DBAPIError, match="workspace_suspended"):
        await call_as(app_engine, operator, add, a=agency, u=stranger, r=REASON)
    with pytest.raises(DBAPIError, match="workspace_suspended"):
        await call_as(app_engine, operator, "SELECT operator_resend_invite(:m)", m=membership)
    async with migrator_engine.connect() as conn:
        actions = (
            await conn.execute(
                text(
                    "SELECT count(*) FROM operator_actions "
                    "WHERE agency_id = :a AND action = 'workspace.admin_invite'"
                ),
                {"a": agency},
            )
        ).scalar_one()
    assert actions == 2  # the two invites that went; no refusal left a row


async def test_add_admin_waits_for_the_agency_lock_without_holding_the_agency_row(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine, operator: UUID
) -> None:
    """Security review L3: the app takes the per-agency advisory lock and then writes rows
    that point at the agency. The function used to lock the agency row first and then wait
    for the advisory lock, so the two could wait for each other and one was aborted as a
    deadlock. Now it takes the advisory lock first: the app's write goes through at once and
    the function carries on after the app commits."""
    import asyncio

    agency = await create_agency(migrator_engine)
    stranger, landlord = await create_user(migrator_engine), await create_user(migrator_engine)
    add = "SELECT operator_add_admin(:a, :u, :r, 'Typed Name', 'typed@example.test')"
    async with app_engine.connect() as app_conn:
        tx = await app_conn.begin()
        await app_conn.execute(
            text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)}
        )
        await app_conn.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:a, 0))"), {"a": str(agency)}
        )
        waiting = asyncio.create_task(
            call_as(app_engine, operator, add, a=agency, u=stranger, r=REASON)
        )
        await asyncio.sleep(0.5)
        assert not waiting.done()  # it waits for the lock the app holds
        # The app's own change: a new membership, which takes a key-share lock on the agency.
        await asyncio.wait_for(
            app_conn.execute(
                text(
                    "INSERT INTO memberships (agency_id, user_id, role_id, status) VALUES "
                    "(:a, :u, (SELECT id FROM roles WHERE key = 'landlord'), 'pending')"
                ),
                {"a": agency, "u": landlord},
            ),
            timeout=0.8,  # under Postgres's one second deadlock check: it must not wait at all
        )
        await tx.commit()
    invited = await asyncio.wait_for(waiting, timeout=5)
    assert invited["active"] is False
    async with migrator_engine.connect() as conn:
        source: str = (
            await conn.execute(
                text("SELECT prosrc FROM pg_proc WHERE proname = 'operator_add_admin'")
            )
        ).scalar_one()
    assert "FOR SHARE" in source and "FOR UPDATE" not in source


async def test_grant_and_revoke_guard_self_and_the_last_operator(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine, operator: UUID
) -> None:
    never_signed_in = await create_user(migrator_engine)
    with pytest.raises(DBAPIError, match="no_account"):
        await call_as(
            app_engine, operator, "SELECT operator_grant(:u, :r)", u=never_signed_in, r=REASON
        )
    second = await create_user(migrator_engine)
    await set_last_login(migrator_engine, second)
    await call_as(app_engine, operator, "SELECT operator_grant(:u, :r)", u=second, r=REASON)
    with pytest.raises(DBAPIError, match="already_operator"):
        await call_as(app_engine, operator, "SELECT operator_grant(:u, :r)", u=second, r=REASON)
    with pytest.raises(DBAPIError, match="self"):
        await call_as(app_engine, operator, "SELECT operator_revoke(:u, :r)", u=operator, r=REASON)
    await call_as(app_engine, second, "SELECT operator_revoke(:u, :r)", u=operator, r=REASON)
    with pytest.raises(DBAPIError, match="operators only"):
        await call_as(app_engine, operator, "SELECT operator_overview()")
    async with migrator_engine.connect() as conn:
        granted_by = (
            await conn.execute(
                text("SELECT granted_by_user_id FROM platform_operators WHERE user_id = :u"),
                {"u": second},
            )
        ).scalar_one()
    assert granted_by == operator


async def test_the_last_operator_cannot_be_removed(
    migrator_engine: AsyncEngine, app_engine: AsyncEngine
) -> None:
    """The shared test database holds other operators, so the guard is read from the function
    text; the API test in B-9 covers the refusal message with a patched count."""
    async with migrator_engine.connect() as conn:
        source = (
            await conn.execute(text("SELECT prosrc FROM pg_proc WHERE proname = 'operator_revoke'"))
        ).scalar_one()
    assert "last_operator" in source and "pg_advisory_xact_lock" in source


async def test_account_and_resend(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine, operator: UUID
) -> None:
    agency = await create_agency(migrator_engine, "Lookup Lettings")
    person = await create_user(migrator_engine)
    pending = await create_membership(migrator_engine, agency, person, "landlord", status="pending")
    account = await call_as(app_engine, operator, "SELECT operator_account(:u)", u=person)
    assert [(m["workspace_name"], m["role"], m["status"]) for m in account] == [
        ("Lookup Lettings", "landlord", "pending")
    ]
    with pytest.raises(DBAPIError, match="too_soon"):
        await call_as(app_engine, operator, "SELECT operator_resend_invite(:m)", m=pending)
    from datetime import UTC, datetime, timedelta

    from tests.factories import set_invite_sent

    await set_invite_sent(migrator_engine, agency, pending, datetime.now(UTC) - timedelta(days=9))
    assert (
        await call_as(app_engine, operator, "SELECT operator_resend_invite(:m)", m=pending)
        == person
    )
    await set_invite_sent(migrator_engine, agency, pending, None)
    with pytest.raises(DBAPIError, match="not_pending"):
        await call_as(app_engine, operator, "SELECT operator_resend_invite(:m)", m=pending)


async def test_operator_role_holds_the_new_keys(migrator_engine: AsyncEngine) -> None:
    async with migrator_engine.connect() as conn:
        keys = set(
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
    assert {
        "platform.workspaces.view",
        "platform.workspaces.manage",
        "platform.operators.manage",
        "platform.activity.view",
        "platform.accounts.lookup",
    } <= keys


async def test_activity_cuts_the_page_first_and_survives_ids_that_are_not_uuids(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine, operator: UUID
) -> None:
    """Security review L7: ids are compared as uuid, behind a guard, and only the rows of the
    page are looked up."""
    agency = await create_agency(migrator_engine, "Paged Lettings")
    rows = [
        ("operator.workspace_suspend", "agency", str(agency), "{}", 3),
        ("operator.workspace_suspend", "agency", "not-a-uuid", '{"action_id": "nor-this"}', 2),
        ("operator.grant", "user", str(operator), '{"reason": "kept in the row"}', 1),
    ]
    async with migrator_engine.begin() as conn:
        for action, target_type, target_id, metadata, minutes_ago in rows:
            await conn.execute(
                text(
                    "INSERT INTO audit_log (actor_user_id, action, target_type, target_id, "
                    "outcome, metadata, created_at) VALUES (:o, :act, :tt, :t, 'allowed', "
                    "CAST(:m AS jsonb), now() - make_interval(mins => :ago))"
                ),
                {
                    "o": operator,
                    "act": action,
                    "tt": target_type,
                    "t": target_id,
                    "m": metadata,
                    "ago": minutes_ago,
                },
            )
    call = "SELECT operator_activity(NULL, :o, 2, :off)"
    first = await call_as(app_engine, operator, call, o=operator, off=0)
    second = await call_as(app_engine, operator, call, o=operator, off=2)
    assert (first["total"], second["total"]) == (3, 3)
    assert [(i["target_id"], i["target_label"], i["reason"]) for i in first["items"]] == [
        (str(operator), "Olive Operator", "kept in the row"),
        ("not-a-uuid", None, None),
    ]
    assert [(i["target_id"], i["target_label"]) for i in second["items"]] == [
        (str(agency), "Paged Lettings")
    ]
    only = await call_as(
        app_engine, operator, "SELECT operator_activity('operator.grant', :o, 50, 0)", o=operator
    )
    assert (only["total"], [i["action"] for i in only["items"]]) == (1, ["operator.grant"])
