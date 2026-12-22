# Agency onboarding, People and the operator console (Sub-project 12) Implementation Plan - Part 01: Backend

> **For the builder:** work through the tasks in order. Steps use checkbox (`- [ ]`) syntax for tracking. No skill or plugin workflow is used to build this: follow the steps as written.

**Goal:** Migration 0024, the advertising gate and the single public filter, suspension, agency sign-up, workspace settings and the checklist, invites with expiry and Accept, the People list and member actions, the operator console API, the isolation matrix additions, the wording test and the regenerated client types.

**Architecture:** Ten tasks in order B-1 to B-10. Each starts from the state the previous one left. New files are given in full; changes to existing files are **Edits** (a `Find` block that occurs exactly once, and a `Replace with` block), as the overview's Global Constraints describe. Steps marked **Confirm** name code the planner did not open.

**Tech Stack:** See `2026-12-22-agency-onboarding-00-overview.md`.

**Spec:** `docs/superpowers/specs/2026-12-22-agency-onboarding-people-design.md` (D1 to D44). The overview's Global Constraints and Shared contracts apply to every task here.

---

### Task B-1: Migration 0024, models, config, factories, schema and function tests

Migration `0024` changes `agencies`, `memberships`, `users` and `platform_operators`, adds `marketplace_advertisers` and `operator_actions`, three triggers, owner-role policies, permissions 50 to 55 and the functions of spec 7.6. Run the numbering check of the overview first.

**Files:**

- Create: `backend/migrations/versions/0024_agency_onboarding.py`
- Modify: `backend/app/access/models.py`
- Modify: `backend/app/marketplace/models.py`
- Modify: `backend/app/core/config.py`
- Modify: `backend/tests/factories.py`
- Modify: `backend/tests/integration/test_reference_data.py`
- Create: `backend/tests/integration/test_onboarding_schema.py`
- Create: `backend/tests/integration/test_operator_functions.py`

**Interfaces:**

- Consumes: the schema as migration 0023 left it; `tests.rls_helpers.forced_rls_tables`; `tests.factories.create_agency`, `create_user`, `create_membership`, `create_self_managed_workspace`, `make_operator`.
- Produces: the database objects named in the overview's Shared contracts; `Agency` with the new columns; `Membership.invite_sent_at`, `Membership.status_changed_at`; `User.last_login_at`; `PlatformOperator.granted_by_user_id`; `app.marketplace.models.MarketplaceAdvertiser`; the settings of the overview.
- Produces (tests): `tests.factories.set_workspace_state(engine, agency_id, *, status=None, advertising_status=None)`, `set_last_login(engine, user_id, at=None)`, `set_invite_sent(engine, agency_id, membership_id, at)`, `call_as(engine, user_id, sql, **params)` (runs one statement with `app.user_id` set and returns the first column, JSON decoded), `create_signed_up_agency(engine, user_id, *, name=None, label=None)` (through `create_agency`).

- [ ] **Step 1: Write the failing tests**

Append to the end of `backend/tests/factories.py` (**Confirm** that `json` and `datetime` are imported at the top of the file; add the imports if not):

```python


# ---- Agency onboarding (sub-project 12) ----


async def set_workspace_state(
    engine: AsyncEngine,
    agency_id: UUID,
    *,
    status: str | None = None,
    advertising_status: str | None = None,
) -> None:
    """Set a workspace's status or advertising status directly (owner role), as an operator
    action would, without the history row."""
    async with engine.begin() as conn:
        if status is not None:
            await conn.execute(
                text("UPDATE agencies SET status = :s WHERE id = :a"), {"s": status, "a": agency_id}
            )
        if advertising_status is not None:
            await conn.execute(
                text("UPDATE agencies SET advertising_status = :s WHERE id = :a"),
                {"s": advertising_status, "a": agency_id},
            )


async def set_last_login(engine: AsyncEngine, user_id: UUID, at: datetime | None = None) -> None:
    """Mark a person as having signed in before (spec D19)."""
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE users SET last_login_at = coalesce(:at, now()) WHERE id = :u"),
            {"at": at, "u": user_id},
        )


async def set_invite_sent(
    engine: AsyncEngine, agency_id: UUID, membership_id: UUID, at: datetime | None
) -> None:
    async with engine.begin() as conn:
        await _scoped(conn, agency_id)
        await conn.execute(
            text("UPDATE memberships SET invite_sent_at = :at WHERE id = :m"),
            {"at": at, "m": membership_id},
        )


async def call_as(engine: AsyncEngine, user_id: UUID, sql: str, **params: Any) -> Any:
    """Run one statement with the transaction scoped to `user_id`; returns the first column of
    the first row, decoded when it is JSON text."""
    async with engine.begin() as conn:
        await conn.execute(
            text("SELECT set_config('app.user_id', :u, true)"), {"u": str(user_id)}
        )
        value = (await conn.execute(text(sql), params)).scalar()
    return json.loads(value) if isinstance(value, str) and value.startswith(("[", "{")) else value


async def create_signed_up_agency(
    engine: AsyncEngine, user_id: UUID, *, name: str | None = None, label: str | None = None
) -> tuple[UUID, UUID]:
    """(agency_id, membership_id) of an agency made the way sign-up makes it."""
    name = name or f"Agency {uuid.uuid4().hex[:6]}"
    async with engine.begin() as conn:
        await conn.execute(
            text("SELECT set_config('app.user_id', :u, true)"), {"u": str(user_id)}
        )
        row = (
            await conn.execute(
                text(
                    "SELECT agency_id, membership_id FROM create_agency(:u, :n, :l, "
                    "CAST(:d AS jsonb), 'test-terms')"
                ),
                {
                    "u": user_id,
                    "n": name,
                    "l": label or name,
                    "d": json.dumps(
                        {
                            "contact_email": "office@example.test",
                            "contact_phone": "0113 496 0000",
                            "office_postcode": "LS1 5HD",
                        }
                    ),
                },
            )
        ).one()
        return row[0], row[1]
```

Edit `backend/tests/integration/test_reference_data.py`: in `EXPECTED`, add `"people.manage"` and `"workspace.manage"` after `"move_out.manage",` in the `agency_admin` set; add `"people.manage"` after `"move_out.manage",` in the `agency_staff` set; add `"people.manage"` to the `owner_landlord` set (it already holds `"workspace.manage"`). **Confirm** how the file pins the operator role; if it lists `platform_operator`, add the five `platform.*` keys there, and if it does not, the function tests below pin them.

Create `backend/tests/integration/test_onboarding_schema.py`:

```python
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
            await conn.execute(text("SELECT * FROM agencies WHERE id = :a"), {"a": agency})
        ).mappings().one()
        return dict(row)


async def _advertiser(engine: AsyncEngine, agency: UUID) -> dict[str, Any]:
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text("SELECT * FROM marketplace_advertisers WHERE agency_id = :a"), {"a": agency}
            )
        ).mappings().one()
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
                app_engine, agency, user, f"UPDATE agencies SET {column} = :v WHERE id = :a",  # noqa: S608
                v=value, a=agency,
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
        app_engine, agency, user, "UPDATE agencies SET public_label = 'New Name' WHERE id = :a",
        a=agency,
    )
    assert (await _agency(migrator_engine, agency))["advertising_status"] == "waiting"
    assert (await _advertiser(migrator_engine, agency))["live"] is False
    # Writing the same name again changes nothing.
    await set_workspace_state(migrator_engine, agency, advertising_status="approved")
    await _scoped_exec(
        app_engine, agency, user, "UPDATE agencies SET public_label = 'New Name' WHERE id = :a",
        a=agency,
    )
    assert (await _agency(migrator_engine, agency))["advertising_status"] == "approved"


async def test_private_landlord_needs_no_look_and_a_custom_name_waits(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    plain_owner = await create_user(migrator_engine)
    plain, _ = await create_self_managed_workspace(migrator_engine, plain_owner)
    assert (await _agency(migrator_engine, plain))["advertising_status"] == "approved"
    custom_owner = await create_user(migrator_engine)
    custom, _ = await create_self_managed_workspace(
        migrator_engine, custom_owner, public_label="Rivergate Homes"
    )
    assert (await _agency(migrator_engine, custom))["advertising_status"] == "waiting"
    await _scoped_exec(
        app_engine, custom, custom_owner,
        "UPDATE agencies SET public_label = 'private landlord ' WHERE id = :a", a=custom,
    )
    assert (await _agency(migrator_engine, custom))["advertising_status"] == "approved"
    await _scoped_exec(
        app_engine, plain, plain_owner,
        "UPDATE agencies SET public_label = 'Rivergate Homes' WHERE id = :a", a=plain,
    )
    assert (await _agency(migrator_engine, plain))["advertising_status"] == "waiting"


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
```

**Confirm** the signature of `tests.factories.create_listing` (the test passes `status="published"`; if the factory takes the status differently, publish the listing the way `test_marketplace_public_api.py` does) and that `listings` rows are readable by the owner role without a scope (policy `listings_owner_select`, migration 0006).

Create `backend/tests/integration/test_operator_functions.py`:

```python
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.factories import (
    call_as,
    create_agency,
    create_membership,
    create_property,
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
    "SELECT operator_add_admin(gen_random_uuid(), gen_random_uuid(), 'a reason long enough')",
    "SELECT operator_account(gen_random_uuid())",
    "SELECT operator_resend_invite(gen_random_uuid())",
    "SELECT operator_grant(gen_random_uuid(), 'a reason long enough')",
    "SELECT operator_revoke(gen_random_uuid(), 'a reason long enough')",
    "SELECT operator_activity(NULL, NULL, 50, 0)",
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
    await create_membership(migrator_engine, agency, await create_user(migrator_engine), "agency_staff")
    tenant = await create_user(migrator_engine, full_name="Tess Tenant-Marker")
    await create_membership(migrator_engine, agency, tenant, "tenant")
    prop = await create_property(migrator_engine, agency)
    await create_tenancy(migrator_engine, agency, prop, status="active")

    listed: dict[str, Any] = await call_as(
        app_engine, operator, "SELECT operator_workspaces(:q, NULL, NULL, NULL, NULL, 25, 0)", q=name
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
        app_engine, operator,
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
        await call_as(app_engine, operator, action, a=agency, act="approve", r=REASON, l="Stale Check")
    await call_as(app_engine, operator, action, a=agency, act="suspend", r="Reported many times", l=None)
    detail = await call_as(app_engine, operator, "SELECT operator_workspace(:a)", a=agency)
    assert (detail["status"], detail["advertising_status"]) == ("suspended", "approved")
    assert detail["suspension_note"] == "Reported many times"
    assert [h["action"] for h in detail["history"]] == ["workspace.suspend", "advertising.approve"]
    assert detail["history"][0]["operator_name"] == "Olive Operator"
    await call_as(app_engine, operator, action, a=agency, act="reinstate", r=REASON, l=None)
    await call_as(app_engine, operator, action, a=agency, act="refuse", r="Add your redress scheme", l=None)
    detail = await call_as(app_engine, operator, "SELECT operator_workspace(:a)", a=agency)
    assert (detail["status"], detail["suspension_note"]) == ("active", "")
    assert (detail["advertising_status"], detail["advertising_note"]) == (
        "refused",
        "Add your redress scheme",
    )
    with pytest.raises(DBAPIError, match="not_found"):
        await call_as(app_engine, operator, action, a=uuid4(), act="suspend", r=REASON, l=None)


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
        app_engine, operator, "SELECT operator_workspace_action(:a, 'refuse', :r, NULL)",
        a=agency, r="Add your redress scheme",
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
    add = "SELECT operator_add_admin(:a, :u, :r)"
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
    assert staff_membership != UUID(promoted["membership_id"])
    with pytest.raises(DBAPIError, match="already_admin"):
        await call_as(app_engine, operator, add, a=agency, u=staff, r=REASON)
    owner = await create_user(migrator_engine)
    from tests.factories import create_self_managed_workspace

    workspace, _ = await create_self_managed_workspace(migrator_engine, owner)
    with pytest.raises(DBAPIError, match="not_agency"):
        await call_as(app_engine, operator, add, a=workspace, u=stranger, r=REASON)


async def test_grant_and_revoke_guard_self_and_the_last_operator(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine, operator: UUID
) -> None:
    never_signed_in = await create_user(migrator_engine)
    with pytest.raises(DBAPIError, match="no_account"):
        await call_as(app_engine, operator, "SELECT operator_grant(:u, :r)", u=never_signed_in, r=REASON)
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
            await conn.execute(
                text("SELECT prosrc FROM pg_proc WHERE proname = 'operator_revoke'")
            )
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
    assert await call_as(app_engine, operator, "SELECT operator_resend_invite(:m)", m=pending) == person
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
```

**Confirm** the keyword arguments of `tests.factories.create_tenancy` (`status="active"`) and `create_property`.

- [ ] **Step 2: Run them and see them fail**

Run: `uv run pytest -q tests/integration/test_onboarding_schema.py tests/integration/test_operator_functions.py tests/integration/test_reference_data.py`
Expected: failures of the kind "function create_agency does not exist", "column ... does not exist", "relation marketplace_advertisers does not exist" and the reference-data mismatch.

- [ ] **Step 3: Write the migration**

Create `backend/migrations/versions/0024_agency_onboarding.py`:

```python
"""agency onboarding: workspace status and advertising, invite timing, operator console

Revision ID: 0024
Revises: 0023
"""

from alembic import op

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None

AGENCY = "nullif(current_setting('app.agency_id', true), '')::uuid"
USER = "nullif(current_setting('app.user_id', true), '')::uuid"
DEFINER = "SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp"
PLAIN = "SET search_path = pg_catalog, public, pg_temp"
REDRESS = ("tpo", "property_redress", "other")
CMP_SCHEMES = (
    "client_money_protect",
    "money_shield",
    "propertymark",
    "rics",
    "safeagent",
    "ukala",
    "other",
)
STATED = "redress_scheme, redress_number, cmp_state, cmp_scheme, cmp_number, fees_url"
RUNTIME_COLUMNS = (
    f"contact_email, contact_phone, office_address, office_postcode, {STATED}, "
    "checklist_dismissed_at"
)
HISTORY_ACTIONS = (
    "workspace.create",
    "advertising.approve",
    "advertising.refuse",
    "workspace.suspend",
    "workspace.reinstate",
    "workspace.admin_invite",
    "operator.grant",
    "operator.revoke",
)
# The audit actions the operator activity log shows (spec D37).
ACTIVITY_ACTIONS = (
    "operator.workspace_create",
    "operator.advertising_approve",
    "operator.advertising_refuse",
    "operator.workspace_suspend",
    "operator.workspace_reinstate",
    "operator.admin_invite",
    "operator.grant",
    "operator.revoke",
    "operator.account_lookup",
    "operator.invite_resend",
    "marketplace.take_down",
    "marketplace.restore",
    "marketplace.dismiss",
)
PERMISSION_ROWS = [
    (50, "people.manage", "Invite, resend, remove and restore landlords and tenants"),
    (51, "platform.workspaces.view", "See the workspaces on the platform and their counts"),
    (52, "platform.workspaces.manage", "Review advertising, suspend, reinstate, recover"),
    (53, "platform.operators.manage", "See, add and remove platform operators"),
    (54, "platform.activity.view", "See the log of operator actions"),
    (55, "platform.accounts.lookup", "Look up an account by its exact email"),
]
NEW_PERMISSIONS = tuple(key for _, key, _ in PERMISSION_ROWS)
ROLE_GRANTS = {
    "people.manage": ("agency_admin", "agency_staff", "owner_landlord"),
    "workspace.manage": ("agency_admin",),
    "platform.workspaces.view": ("platform_operator",),
    "platform.workspaces.manage": ("platform_operator",),
    "platform.operators.manage": ("platform_operator",),
    "platform.activity.view": ("platform_operator",),
    "platform.accounts.lookup": ("platform_operator",),
}
RUNTIME_FUNCTIONS = (
    "create_agency(uuid, text, text, jsonb, text)",
    "request_advertising_review(uuid)",
    "agencies_for_reminders()",
    "operator_overview()",
    "operator_workspaces(text, text, text, text, integer, integer, integer)",
    "operator_workspace(uuid)",
    "operator_workspace_action(uuid, text, text, text)",
    "operator_create_agency(text, text, text)",
    "operator_add_admin(uuid, uuid, text)",
    "operator_account(uuid)",
    "operator_resend_invite(uuid)",
    "operator_grant(uuid, text)",
    "operator_revoke(uuid, text)",
    "operator_activity(text, uuid, integer, integer)",
)
INTERNAL_FUNCTIONS = ("operator_check()", "operator_workspace_row(agencies)")

# create_self_managed_workspace as migration 0011 wrote it, with two slots: the upgrade fills
# them with the advertising status (spec D9), the downgrade leaves them empty.
WORKSPACE_FN = """
    CREATE OR REPLACE FUNCTION create_self_managed_workspace(p_owner uuid, p_name text, p_label text)
      RETURNS TABLE (agency_id uuid, membership_id uuid)
      LANGUAGE plpgsql VOLATILE SECURITY DEFINER
      SET search_path = pg_catalog, public, pg_temp AS $fn$
    DECLARE
      v_slug text;
      v_agency uuid;
      v_membership uuid;
      v_constraint text;
    BEGIN
      IF p_owner IS NULL OR p_owner IS DISTINCT FROM {user} THEN
        RAISE EXCEPTION 'a workspace can only be created for the scoped user'
          USING ERRCODE = 'insufficient_privilege';
      END IF;
      IF char_length(btrim(coalesce(p_name, ''))) NOT BETWEEN 1 AND 120 THEN
        RAISE EXCEPTION 'workspace name must be 1 to 120 characters'
          USING ERRCODE = 'check_violation';
      END IF;
      LOOP
        v_slug := 'landlord-' || substr(replace(gen_random_uuid()::text, '-', ''), 1, 12);
        EXIT WHEN NOT EXISTS (SELECT 1 FROM agencies a WHERE a.slug = v_slug);
      END LOOP;
      IF EXISTS (
        SELECT 1 FROM agencies a WHERE a.kind = 'self_managed' AND a.owner_user_id = p_owner
      ) THEN
        RAISE EXCEPTION 'workspace_exists' USING ERRCODE = 'P0001';
      END IF;
      BEGIN
        INSERT INTO agencies (name, slug, kind, owner_user_id, public_label{extra_columns})
          VALUES (btrim(p_name), v_slug, 'self_managed', p_owner, btrim(p_label){extra_values})
          RETURNING id INTO v_agency;
      EXCEPTION WHEN unique_violation THEN
        GET STACKED DIAGNOSTICS v_constraint = CONSTRAINT_NAME;
        IF v_constraint = 'agencies_one_self_managed_per_owner' THEN
          RAISE EXCEPTION 'workspace_exists' USING ERRCODE = 'P0001';
        END IF;
        RAISE;
      END;
      INSERT INTO memberships (agency_id, user_id, role_id, status)
        VALUES (v_agency, p_owner, (SELECT id FROM roles WHERE key = 'owner_landlord'), 'active')
        RETURNING id INTO v_membership;
      RETURN QUERY SELECT v_agency, v_membership;
    END
    $fn$
"""
PUBLISHED_FN = """
    CREATE OR REPLACE FUNCTION published_listing_agency(p_slug text) RETURNS uuid
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $fn$
        SELECT l.agency_id FROM listings l
        WHERE l.slug = p_slug AND l.status = 'published'
          AND NOT EXISTS (
            SELECT 1 FROM listing_moderation m
            WHERE m.listing_id = l.id AND m.restored_at IS NULL
          ){extra}
    $fn$
"""

UPGRADE = [
    # --- agencies -------------------------------------------------------------------------------
    f"""
    ALTER TABLE agencies
      ADD COLUMN status text NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'suspended')),
      ADD COLUMN advertising_status text NOT NULL DEFAULT 'approved'
        CHECK (advertising_status IN ('waiting', 'approved', 'refused')),
      ADD COLUMN advertising_note text NOT NULL DEFAULT ''
        CHECK (char_length(advertising_note) <= 500),
      ADD COLUMN suspension_note text NOT NULL DEFAULT ''
        CHECK (char_length(suspension_note) <= 500),
      ADD COLUMN contact_email text NOT NULL DEFAULT ''
        CHECK (char_length(contact_email) <= 320),
      ADD COLUMN contact_phone text NOT NULL DEFAULT ''
        CHECK (char_length(contact_phone) <= 30),
      ADD COLUMN office_address text NOT NULL DEFAULT ''
        CHECK (char_length(office_address) <= 200),
      ADD COLUMN office_postcode text NOT NULL DEFAULT ''
        CHECK (char_length(office_postcode) <= 10),
      ADD COLUMN redress_scheme text CHECK (redress_scheme IN {REDRESS!r}),
      ADD COLUMN redress_number text NOT NULL DEFAULT ''
        CHECK (char_length(redress_number) <= 40),
      ADD COLUMN cmp_state text NOT NULL DEFAULT 'not_recorded'
        CHECK (cmp_state IN ('not_recorded', 'member', 'no_client_money')),
      ADD COLUMN cmp_scheme text CHECK (cmp_scheme IN {CMP_SCHEMES!r}),
      ADD COLUMN cmp_number text NOT NULL DEFAULT ''
        CHECK (char_length(cmp_number) <= 40),
      ADD COLUMN fees_url text NOT NULL DEFAULT '' CHECK (char_length(fees_url) <= 300),
      ADD COLUMN terms_version text,
      ADD COLUMN terms_accepted_at timestamptz,
      ADD COLUMN terms_accepted_by uuid REFERENCES users (id),
      ADD COLUMN created_by uuid REFERENCES users (id),
      ADD COLUMN checklist_dismissed_at timestamptz
    """,  # noqa: S608 - constants only, no user input
    """
    ALTER TABLE agencies ADD CONSTRAINT agencies_cmp_scheme
      CHECK ((cmp_state = 'member') = (cmp_scheme IS NOT NULL))
    """,
    """
    ALTER TABLE agencies ADD CONSTRAINT agencies_stated_agency_only CHECK (
      kind = 'agency'
      OR (redress_scheme IS NULL AND cmp_state = 'not_recorded' AND fees_url = '')
    )
    """,
    """
    ALTER TABLE agencies ADD CONSTRAINT agencies_terms
      CHECK ((terms_accepted_at IS NULL) = (terms_version IS NULL))
    """,
    "CREATE INDEX agencies_created_by_idx ON agencies (created_by) WHERE created_by IS NOT NULL",
    f"GRANT UPDATE ({RUNTIME_COLUMNS}) ON agencies TO app_user",
    f"""
    CREATE POLICY agencies_agency_update ON agencies FOR UPDATE TO app_user
      USING (id = {AGENCY} AND kind = 'agency')
      WITH CHECK (id = {AGENCY} AND kind = 'agency')
    """,
    # Used only inside the SECURITY DEFINER functions below. app_user never gets this policy.
    """
    CREATE POLICY agencies_owner_update ON agencies FOR UPDATE TO app_migrator
      USING (true) WITH CHECK (true)
    """,
    # --- the public copy of who advertises (spec D13) -------------------------------------------
    """
    CREATE TABLE marketplace_advertisers (
      agency_id uuid PRIMARY KEY REFERENCES agencies (id),
      live boolean NOT NULL,
      is_agent boolean NOT NULL,
      redress_scheme text,
      redress_number text NOT NULL DEFAULT '',
      cmp_state text NOT NULL DEFAULT 'not_recorded',
      cmp_scheme text,
      cmp_number text NOT NULL DEFAULT '',
      fees_url text NOT NULL DEFAULT '',
      updated_at timestamptz NOT NULL DEFAULT now()
    )
    """,
    "GRANT SELECT ON marketplace_advertisers TO app_user",
    f"""
    CREATE FUNCTION agencies_advertiser_sync() RETURNS trigger
      LANGUAGE plpgsql {DEFINER} AS $fn$
    BEGIN
      INSERT INTO marketplace_advertisers (agency_id, live, is_agent, {STATED})
        VALUES (NEW.id, NEW.status = 'active' AND NEW.advertising_status = 'approved',
                NEW.kind = 'agency', NEW.redress_scheme, NEW.redress_number, NEW.cmp_state,
                NEW.cmp_scheme, NEW.cmp_number, NEW.fees_url)
      ON CONFLICT (agency_id) DO UPDATE SET
        live = EXCLUDED.live, is_agent = EXCLUDED.is_agent,
        redress_scheme = EXCLUDED.redress_scheme, redress_number = EXCLUDED.redress_number,
        cmp_state = EXCLUDED.cmp_state, cmp_scheme = EXCLUDED.cmp_scheme,
        cmp_number = EXCLUDED.cmp_number, fees_url = EXCLUDED.fees_url, updated_at = now();
      RETURN NULL;
    END
    $fn$
    """,
    """
    CREATE TRIGGER agencies_advertiser_sync AFTER INSERT OR UPDATE ON agencies
      FOR EACH ROW EXECUTE FUNCTION agencies_advertiser_sync()
    """,
    f"""
    INSERT INTO marketplace_advertisers (agency_id, live, is_agent, {STATED})
      SELECT id, status = 'active' AND advertising_status = 'approved', kind = 'agency', {STATED}
      FROM agencies
    """,  # noqa: S608 - constants only, no user input
    # A changed public name is looked at again; "Private landlord" needs no look (spec D9, D11).
    f"""
    CREATE FUNCTION agencies_label_review() RETURNS trigger LANGUAGE plpgsql {PLAIN} AS $fn$
    BEGIN
      IF NEW.kind = 'self_managed' AND lower(btrim(NEW.public_label)) = 'private landlord' THEN
        NEW.advertising_status := 'approved';
      ELSE
        NEW.advertising_status := 'waiting';
      END IF;
      NEW.advertising_note := '';
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER agencies_label_review BEFORE UPDATE OF public_label ON agencies
      FOR EACH ROW WHEN (OLD.public_label IS DISTINCT FROM NEW.public_label)
      EXECUTE FUNCTION agencies_label_review()
    """,
    # --- memberships: invite timing (spec D18) --------------------------------------------------
    """
    ALTER TABLE memberships
      ADD COLUMN invite_sent_at timestamptz DEFAULT now(),
      ADD COLUMN status_changed_at timestamptz NOT NULL DEFAULT now()
    """,
    # memberships has FORCE ROW LEVEL SECURITY, which also binds the owner (RDS). Lift it.
    "ALTER TABLE memberships NO FORCE ROW LEVEL SECURITY",
    """
    UPDATE memberships SET
      invite_sent_at = CASE WHEN status = 'pending' THEN now() ELSE created_at END,
      status_changed_at = updated_at
    """,
    "ALTER TABLE memberships FORCE ROW LEVEL SECURITY",
    f"""
    CREATE FUNCTION memberships_status_changed() RETURNS trigger LANGUAGE plpgsql {PLAIN} AS $fn$
    BEGIN
      IF NEW.status IS DISTINCT FROM OLD.status THEN
        NEW.status_changed_at := now();
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER memberships_status_changed BEFORE UPDATE ON memberships
      FOR EACH ROW EXECUTE FUNCTION memberships_status_changed()
    """,
    """
    CREATE POLICY memberships_owner_update ON memberships FOR UPDATE TO app_migrator
      USING (true) WITH CHECK (true)
    """,
    # --- users and operators --------------------------------------------------------------------
    "ALTER TABLE users ADD COLUMN last_login_at timestamptz",
    "ALTER TABLE audit_log NO FORCE ROW LEVEL SECURITY",
    """
    UPDATE users u SET last_login_at = s.at
      FROM (
        SELECT actor_user_id, max(created_at) AS at FROM audit_log
        WHERE action = 'auth.login' AND outcome = 'allowed' AND actor_user_id IS NOT NULL
        GROUP BY actor_user_id
      ) s
      WHERE s.actor_user_id = u.id
    """,
    "ALTER TABLE audit_log FORCE ROW LEVEL SECURITY",
    "ALTER TABLE platform_operators ADD COLUMN granted_by_user_id uuid REFERENCES users (id)",
    f"""
    CREATE TABLE operator_actions (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      action text NOT NULL CHECK (action IN {HISTORY_ACTIONS!r}),
      agency_id uuid REFERENCES agencies (id),
      target_user_id uuid REFERENCES users (id),
      operator_user_id uuid NOT NULL REFERENCES users (id),
      reason text NOT NULL CHECK (char_length(reason) BETWEEN 10 AND 500),
      created_at timestamptz NOT NULL DEFAULT now(),
      CONSTRAINT operator_actions_target
        CHECK (agency_id IS NOT NULL OR target_user_id IS NOT NULL)
    )
    """,  # noqa: S608 - constants only, no user input
    "CREATE INDEX operator_actions_agency_idx ON operator_actions (agency_id, created_at DESC)",
    "ALTER TABLE operator_actions ENABLE ROW LEVEL SECURITY",
    "ALTER TABLE operator_actions FORCE ROW LEVEL SECURITY",
    # No grant and no policy for app_user: the table is reached only inside the functions.
    """
    CREATE POLICY operator_actions_owner ON operator_actions TO app_migrator
      USING (true) WITH CHECK (true)
    """,
    # Owner-role reads for the counts and the activity log. app_user never gets these.
    "CREATE POLICY properties_owner_select ON properties FOR SELECT TO app_migrator USING (true)",
    "CREATE POLICY tenancies_owner_select ON tenancies FOR SELECT TO app_migrator USING (true)",
    """
    CREATE POLICY audit_log_owner_select ON audit_log FOR SELECT TO app_migrator
      USING (agency_id IS NULL)
    """,
    # --- functions for a workspace's own people -------------------------------------------------
    f"""
    CREATE FUNCTION create_agency(
      p_user uuid, p_name text, p_label text, p_details jsonb, p_terms_version text
    ) RETURNS TABLE (agency_id uuid, membership_id uuid)
      LANGUAGE plpgsql VOLATILE {DEFINER} AS $fn$
    DECLARE
      v_slug text;
      v_agency uuid;
      v_membership uuid;
    BEGIN
      IF p_user IS NULL OR p_user IS DISTINCT FROM {USER} THEN
        RAISE EXCEPTION 'an agency can only be created by the scoped user'
          USING ERRCODE = 'insufficient_privilege';
      END IF;
      -- One creation at a time per account, so the limit cannot be passed by a race.
      PERFORM pg_advisory_xact_lock(hashtextextended('agency-create:' || p_user::text, 0));
      IF (SELECT count(*) FROM agencies a WHERE a.created_by = p_user) >= 3 THEN
        RAISE EXCEPTION 'agency_limit' USING ERRCODE = 'P0001';
      END IF;
      LOOP
        v_slug := 'agency-' || substr(replace(gen_random_uuid()::text, '-', ''), 1, 12);
        EXIT WHEN NOT EXISTS (SELECT 1 FROM agencies a WHERE a.slug = v_slug);
      END LOOP;
      INSERT INTO agencies (
        name, slug, kind, public_label, advertising_status,
        contact_email, contact_phone, office_address, office_postcode,
        redress_scheme, redress_number, cmp_state, cmp_scheme, cmp_number, fees_url,
        terms_version, terms_accepted_at, terms_accepted_by, created_by
      ) VALUES (
        btrim(p_name), v_slug, 'agency', btrim(p_label), 'waiting',
        coalesce(p_details->>'contact_email', ''), coalesce(p_details->>'contact_phone', ''),
        coalesce(p_details->>'office_address', ''), coalesce(p_details->>'office_postcode', ''),
        nullif(p_details->>'redress_scheme', ''), coalesce(p_details->>'redress_number', ''),
        coalesce(nullif(p_details->>'cmp_state', ''), 'not_recorded'),
        nullif(p_details->>'cmp_scheme', ''), coalesce(p_details->>'cmp_number', ''),
        coalesce(p_details->>'fees_url', ''),
        p_terms_version, now(), p_user, p_user
      ) RETURNING id INTO v_agency;
      INSERT INTO memberships (agency_id, user_id, role_id, status)
        VALUES (v_agency, p_user, (SELECT id FROM roles WHERE key = 'agency_admin'), 'active')
        RETURNING id INTO v_membership;
      RETURN QUERY SELECT v_agency, v_membership;
    END
    $fn$
    """,  # noqa: S608 - constants only, no user input
    WORKSPACE_FN.format(
        user=USER,
        extra_columns=", advertising_status",
        extra_values=(
            ", CASE WHEN lower(btrim(p_label)) = 'private landlord' "
            "THEN 'approved' ELSE 'waiting' END"
        ),
    ),
    f"""
    CREATE FUNCTION request_advertising_review(p_agency uuid) RETURNS void
      LANGUAGE plpgsql VOLATILE {DEFINER} AS $fn$
    BEGIN
      IF p_agency IS NULL OR p_agency IS DISTINCT FROM {AGENCY} THEN
        RAISE EXCEPTION 'a review can only be asked for the scoped workspace'
          USING ERRCODE = 'insufficient_privilege';
      END IF;
      UPDATE agencies SET advertising_status = 'waiting', advertising_note = ''
        WHERE id = p_agency AND advertising_status = 'refused';
      IF NOT FOUND THEN
        RAISE EXCEPTION 'not_refused' USING ERRCODE = 'P0001';
      END IF;
    END
    $fn$
    """,  # noqa: S608 - constants only, no user input
    PUBLISHED_FN.format(
        extra=(
            "\n          AND EXISTS (SELECT 1 FROM marketplace_advertisers a "
            "WHERE a.agency_id = l.agency_id AND a.live)"
        )
    ),
    """
    CREATE FUNCTION agencies_for_reminders() RETURNS SETOF uuid
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $fn$
        SELECT id FROM agencies WHERE status = 'active' ORDER BY id
    $fn$
    """,
    # --- functions for operators (spec D30) -----------------------------------------------------
    f"""
    CREATE FUNCTION operator_check() RETURNS uuid LANGUAGE plpgsql STABLE {PLAIN} AS $fn$
    DECLARE
      v_user uuid := {USER};
    BEGIN
      IF v_user IS NULL
         OR NOT EXISTS (SELECT 1 FROM platform_operators po WHERE po.user_id = v_user) THEN
        RAISE EXCEPTION 'operators only' USING ERRCODE = 'insufficient_privilege';
      END IF;
      RETURN v_user;
    END
    $fn$
    """,  # noqa: S608 - constants only, no user input
    f"""
    CREATE FUNCTION operator_workspace_row(a agencies) RETURNS jsonb
      LANGUAGE sql STABLE {PLAIN} AS $fn$
      SELECT jsonb_build_object(
        'id', a.id, 'name', a.name, 'public_label', a.public_label,
        'owner_name', (
          SELECT u.full_name FROM users u WHERE u.id = a.owner_user_id AND u.erased_at IS NULL
        ),
        'kind', a.kind, 'status', a.status, 'advertising_status', a.advertising_status,
        'created_at', a.created_at,
        'admins', (
          SELECT count(*) FROM memberships m JOIN roles r ON r.id = m.role_id
          WHERE m.agency_id = a.id AND m.status = 'active'
            AND r.key IN ('agency_admin', 'owner_landlord')
        ),
        'staff', (
          SELECT count(*) FROM memberships m JOIN roles r ON r.id = m.role_id
          WHERE m.agency_id = a.id AND m.status = 'active' AND r.key = 'agency_staff'
        ),
        'properties', (
          SELECT count(*) FROM properties p WHERE p.agency_id = a.id AND p.archived_at IS NULL
        ),
        'active_tenancies', (
          SELECT count(*) FROM tenancies t WHERE t.agency_id = a.id AND t.status = 'active'
        ),
        'live_listings', (
          SELECT count(*) FROM marketplace_listings ml
          WHERE ml.agency_id = a.id AND ml.hidden_at IS NULL
            AND a.status = 'active' AND a.advertising_status = 'approved'
        ),
        'last_team_sign_in', (
          SELECT max(u.last_login_at) FROM memberships m
          JOIN roles r ON r.id = m.role_id JOIN users u ON u.id = m.user_id
          WHERE m.agency_id = a.id AND m.status = 'active'
            AND r.key IN ('agency_admin', 'agency_staff', 'owner_landlord')
        )
      )
    $fn$
    """,
    f"""
    CREATE FUNCTION operator_overview() RETURNS jsonb LANGUAGE plpgsql STABLE {DEFINER} AS $fn$
    BEGIN
      PERFORM operator_check();
      RETURN (
        SELECT jsonb_build_object(
          'agencies_active',
            count(*) FILTER (WHERE a.kind = 'agency' AND a.status = 'active'),
          'agencies_suspended',
            count(*) FILTER (WHERE a.kind = 'agency' AND a.status = 'suspended'),
          'landlords_active',
            count(*) FILTER (WHERE a.kind = 'self_managed' AND a.status = 'active'),
          'landlords_suspended',
            count(*) FILTER (WHERE a.kind = 'self_managed' AND a.status = 'suspended'),
          'waiting_to_advertise', count(*) FILTER (WHERE a.advertising_status = 'waiting'),
          'new_7_days', count(*) FILTER (WHERE a.created_at > now() - interval '7 days'),
          'new_30_days', count(*) FILTER (WHERE a.created_at > now() - interval '30 days')
        ) FROM agencies a
      );
    END
    $fn$
    """,
    f"""
    CREATE FUNCTION operator_workspaces(
      p_q text, p_kind text, p_status text, p_advertising text, p_created_days integer,
      p_limit integer, p_offset integer
    ) RETURNS jsonb LANGUAGE plpgsql STABLE {DEFINER} AS $fn$
    DECLARE
      v_q text := nullif(btrim(coalesce(p_q, '')), '');
      v_like text;
      v_out jsonb;
    BEGIN
      PERFORM operator_check();
      v_like := '%'
        || replace(replace(replace(coalesce(v_q, ''), '!', '!!'), '%', '!%'), '_', '!_') || '%';
      WITH matched AS (
        SELECT a.id, a.created_at FROM agencies a
        WHERE (p_kind IS NULL OR a.kind = p_kind)
          AND (p_status IS NULL OR a.status = p_status)
          AND (p_advertising IS NULL OR a.advertising_status = p_advertising)
          AND (p_created_days IS NULL
               OR a.created_at > now() - make_interval(days => p_created_days))
          AND (
            v_q IS NULL
            OR a.name ILIKE v_like ESCAPE '!'
            OR a.public_label ILIKE v_like ESCAPE '!'
            OR EXISTS (
              SELECT 1 FROM memberships m
              JOIN roles r ON r.id = m.role_id JOIN users u ON u.id = m.user_id
              WHERE m.agency_id = a.id AND m.status <> 'removed'
                AND r.key IN ('agency_admin', 'owner_landlord') AND u.email = v_q::citext
            )
          )
      ), page AS (
        SELECT mt.id, row_number() OVER (
          ORDER BY CASE WHEN p_advertising = 'waiting' THEN mt.created_at END ASC NULLS LAST,
                   mt.created_at DESC, mt.id
        ) AS rn
        FROM matched mt ORDER BY rn LIMIT p_limit OFFSET p_offset
      )
      SELECT jsonb_build_object(
        'total', (SELECT count(*) FROM matched),
        'items', coalesce(
          (SELECT jsonb_agg(operator_workspace_row(a) ORDER BY pg.rn)
             FROM page pg JOIN agencies a ON a.id = pg.id),
          '[]'::jsonb)
      ) INTO v_out;
      RETURN v_out;
    END
    $fn$
    """,
    f"""
    CREATE FUNCTION operator_workspace(p_id uuid) RETURNS jsonb
      LANGUAGE plpgsql STABLE {DEFINER} AS $fn$
    DECLARE
      v_out jsonb;
    BEGIN
      PERFORM operator_check();
      SELECT operator_workspace_row(a) || jsonb_build_object(
        'advertising_note', a.advertising_note, 'suspension_note', a.suspension_note,
        'contact_email', a.contact_email, 'contact_phone', a.contact_phone,
        'office_address', a.office_address, 'office_postcode', a.office_postcode,
        'redress_scheme', a.redress_scheme, 'redress_number', a.redress_number,
        'cmp_state', a.cmp_state, 'cmp_scheme', a.cmp_scheme, 'cmp_number', a.cmp_number,
        'fees_url', a.fees_url, 'terms_accepted_at', a.terms_accepted_at,
        'same_name_workspaces', (
          SELECT count(*) FROM agencies o
          WHERE o.id <> a.id AND lower(btrim(o.public_label)) = lower(btrim(a.public_label))
            AND lower(btrim(a.public_label)) <> 'private landlord'
        ),
        'people', coalesce((
          SELECT jsonb_agg(jsonb_build_object(
            'user_id', u.id,
            'full_name', CASE WHEN u.erased_at IS NULL THEN u.full_name ELSE '' END,
            'email', CASE WHEN u.erased_at IS NULL THEN u.email::text ELSE '' END,
            'role', r.key, 'status', m.status, 'invite_sent_at', m.invite_sent_at
          ) ORDER BY m.created_at, m.id)
          FROM memberships m JOIN roles r ON r.id = m.role_id JOIN users u ON u.id = m.user_id
          WHERE m.agency_id = a.id AND m.status <> 'removed'
            AND r.key IN ('agency_admin', 'owner_landlord')
        ), '[]'::jsonb),
        'history', coalesce((
          SELECT jsonb_agg(jsonb_build_object(
            'id', oa.id, 'action', oa.action, 'reason', oa.reason,
            'operator_name', ou.full_name, 'created_at', oa.created_at
          ) ORDER BY oa.created_at DESC, oa.id)
          FROM operator_actions oa JOIN users ou ON ou.id = oa.operator_user_id
          WHERE oa.agency_id = a.id
        ), '[]'::jsonb)
      ) INTO v_out FROM agencies a WHERE a.id = p_id;
      RETURN v_out;
    END
    $fn$
    """,
    f"""
    CREATE FUNCTION operator_workspace_action(
      p_id uuid, p_action text, p_reason text, p_label text
    ) RETURNS uuid LANGUAGE plpgsql VOLATILE {DEFINER} AS $fn$
    DECLARE
      v_operator uuid;
      v_row agencies%ROWTYPE;
      v_action text;
      v_id uuid;
    BEGIN
      v_operator := operator_check();
      SELECT a.* INTO v_row FROM agencies a WHERE a.id = p_id FOR UPDATE;
      IF NOT FOUND THEN
        RAISE EXCEPTION 'not_found' USING ERRCODE = 'P0001';
      END IF;
      IF p_action = 'approve' THEN
        IF v_row.advertising_status = 'approved' THEN
          RAISE EXCEPTION 'no_change' USING ERRCODE = 'P0001';
        END IF;
        -- The operator approved the name they were shown; a rename in between is refused.
        IF p_label IS DISTINCT FROM v_row.public_label THEN
          RAISE EXCEPTION 'stale_state' USING ERRCODE = 'P0001';
        END IF;
        UPDATE agencies SET advertising_status = 'approved', advertising_note = ''
          WHERE id = p_id;
        v_action := 'advertising.approve';
      ELSIF p_action = 'refuse' THEN
        IF v_row.advertising_status = 'refused' THEN
          RAISE EXCEPTION 'no_change' USING ERRCODE = 'P0001';
        END IF;
        UPDATE agencies SET advertising_status = 'refused', advertising_note = btrim(p_reason)
          WHERE id = p_id;
        v_action := 'advertising.refuse';
      ELSIF p_action = 'suspend' THEN
        IF v_row.status = 'suspended' THEN
          RAISE EXCEPTION 'no_change' USING ERRCODE = 'P0001';
        END IF;
        UPDATE agencies SET status = 'suspended', suspension_note = btrim(p_reason)
          WHERE id = p_id;
        v_action := 'workspace.suspend';
      ELSIF p_action = 'reinstate' THEN
        IF v_row.status = 'active' THEN
          RAISE EXCEPTION 'no_change' USING ERRCODE = 'P0001';
        END IF;
        UPDATE agencies SET status = 'active', suspension_note = '' WHERE id = p_id;
        v_action := 'workspace.reinstate';
      ELSE
        RAISE EXCEPTION 'unknown action' USING ERRCODE = 'invalid_parameter_value';
      END IF;
      INSERT INTO operator_actions (action, agency_id, operator_user_id, reason)
        VALUES (v_action, p_id, v_operator, btrim(p_reason)) RETURNING id INTO v_id;
      RETURN v_id;
    END
    $fn$
    """,
    f"""
    CREATE FUNCTION operator_create_agency(p_name text, p_label text, p_reason text)
      RETURNS jsonb LANGUAGE plpgsql VOLATILE {DEFINER} AS $fn$
    DECLARE
      v_operator uuid;
      v_slug text;
      v_agency uuid;
      v_id uuid;
    BEGIN
      v_operator := operator_check();
      LOOP
        v_slug := 'agency-' || substr(replace(gen_random_uuid()::text, '-', ''), 1, 12);
        EXIT WHEN NOT EXISTS (SELECT 1 FROM agencies a WHERE a.slug = v_slug);
      END LOOP;
      INSERT INTO agencies (name, slug, kind, public_label, advertising_status)
        VALUES (btrim(p_name), v_slug, 'agency', btrim(p_label), 'waiting')
        RETURNING id INTO v_agency;
      INSERT INTO operator_actions (action, agency_id, operator_user_id, reason)
        VALUES ('workspace.create', v_agency, v_operator, btrim(p_reason)) RETURNING id INTO v_id;
      RETURN jsonb_build_object('agency_id', v_agency, 'action_id', v_id);
    END
    $fn$
    """,
    f"""
    CREATE FUNCTION operator_add_admin(p_agency uuid, p_user uuid, p_reason text)
      RETURNS jsonb LANGUAGE plpgsql VOLATILE {DEFINER} AS $fn$
    DECLARE
      v_operator uuid;
      v_kind text;
      v_admin smallint := (SELECT r.id FROM roles r WHERE r.key = 'agency_admin');
      v_staff smallint := (SELECT r.id FROM roles r WHERE r.key = 'agency_staff');
      v_was_staff boolean;
      v_membership uuid;
      v_id uuid;
    BEGIN
      v_operator := operator_check();
      SELECT a.kind INTO v_kind FROM agencies a WHERE a.id = p_agency FOR UPDATE;
      IF NOT FOUND
         OR NOT EXISTS (SELECT 1 FROM users u WHERE u.id = p_user AND u.erased_at IS NULL) THEN
        RAISE EXCEPTION 'not_found' USING ERRCODE = 'P0001';
      END IF;
      IF v_kind <> 'agency' THEN
        RAISE EXCEPTION 'not_agency' USING ERRCODE = 'P0001';
      END IF;
      -- The same lock remove_member takes, so the admin count cannot move underneath.
      PERFORM pg_advisory_xact_lock(hashtextextended(p_agency::text, 0));
      IF EXISTS (
        SELECT 1 FROM memberships m
        WHERE m.agency_id = p_agency AND m.user_id = p_user AND m.role_id = v_admin
          AND m.status = 'active'
      ) THEN
        RAISE EXCEPTION 'already_admin' USING ERRCODE = 'P0001';
      END IF;
      v_was_staff := EXISTS (
        SELECT 1 FROM memberships m
        WHERE m.agency_id = p_agency AND m.user_id = p_user AND m.role_id = v_staff
          AND m.status = 'active'
      );
      -- A person holds one team role: any staff row (active or invited) ends here.
      UPDATE memberships SET status = 'removed', updated_at = now()
        WHERE agency_id = p_agency AND user_id = p_user AND role_id = v_staff
          AND status <> 'removed';
      INSERT INTO memberships (agency_id, user_id, role_id, status, invited_by, invite_sent_at)
        VALUES (p_agency, p_user, v_admin,
                CASE WHEN v_was_staff THEN 'active' ELSE 'pending' END, v_operator, now())
        ON CONFLICT (agency_id, user_id, role_id) DO UPDATE SET
          status = EXCLUDED.status, removed_by_retention = false,
          invited_by = EXCLUDED.invited_by, invite_sent_at = now(), updated_at = now()
        RETURNING id INTO v_membership;
      INSERT INTO operator_actions (action, agency_id, target_user_id, operator_user_id, reason)
        VALUES ('workspace.admin_invite', p_agency, p_user, v_operator, btrim(p_reason))
        RETURNING id INTO v_id;
      RETURN jsonb_build_object(
        'membership_id', v_membership, 'active', v_was_staff, 'action_id', v_id);
    END
    $fn$
    """,
    f"""
    CREATE FUNCTION operator_account(p_user uuid) RETURNS jsonb
      LANGUAGE plpgsql STABLE {DEFINER} AS $fn$
    BEGIN
      PERFORM operator_check();
      RETURN coalesce((
        SELECT jsonb_agg(jsonb_build_object(
          'membership_id', m.id, 'workspace_id', a.id,
          'workspace_name', CASE
            WHEN a.kind = 'self_managed' AND r.key NOT IN ('owner_landlord', 'landlord')
              THEN a.public_label ELSE a.name END,
          'workspace_kind', a.kind, 'workspace_status', a.status, 'role', r.key,
          'status', m.status, 'invite_sent_at', m.invite_sent_at,
          'status_changed_at', m.status_changed_at
        ) ORDER BY m.created_at, m.id)
        FROM memberships m JOIN agencies a ON a.id = m.agency_id JOIN roles r ON r.id = m.role_id
        WHERE m.user_id = p_user
      ), '[]'::jsonb);
    END
    $fn$
    """,
    f"""
    CREATE FUNCTION operator_resend_invite(p_membership uuid) RETURNS uuid
      LANGUAGE plpgsql VOLATILE {DEFINER} AS $fn$
    DECLARE
      v_row memberships%ROWTYPE;
    BEGIN
      PERFORM operator_check();
      SELECT m.* INTO v_row FROM memberships m WHERE m.id = p_membership FOR UPDATE;
      IF NOT FOUND OR v_row.status <> 'pending' OR v_row.invite_sent_at IS NULL THEN
        RAISE EXCEPTION 'not_pending' USING ERRCODE = 'P0001';
      END IF;
      IF v_row.invite_sent_at > now() - interval '10 minutes' THEN
        RAISE EXCEPTION 'too_soon' USING ERRCODE = 'P0001';
      END IF;
      UPDATE memberships SET invite_sent_at = now(), updated_at = now() WHERE id = p_membership;
      RETURN v_row.user_id;
    END
    $fn$
    """,
    f"""
    CREATE FUNCTION operator_grant(p_user uuid, p_reason text) RETURNS uuid
      LANGUAGE plpgsql VOLATILE {DEFINER} AS $fn$
    DECLARE
      v_operator uuid;
      v_id uuid;
    BEGIN
      v_operator := operator_check();
      PERFORM pg_advisory_xact_lock(hashtextextended('platform-operators', 0));
      IF NOT EXISTS (
        SELECT 1 FROM users u
        WHERE u.id = p_user AND u.erased_at IS NULL AND u.last_login_at IS NOT NULL
      ) THEN
        RAISE EXCEPTION 'no_account' USING ERRCODE = 'P0001';
      END IF;
      IF EXISTS (SELECT 1 FROM platform_operators po WHERE po.user_id = p_user) THEN
        RAISE EXCEPTION 'already_operator' USING ERRCODE = 'P0001';
      END IF;
      INSERT INTO platform_operators (user_id, created_by, granted_by_user_id)
        VALUES (p_user, 'operator console', v_operator);
      INSERT INTO operator_actions (action, target_user_id, operator_user_id, reason)
        VALUES ('operator.grant', p_user, v_operator, btrim(p_reason)) RETURNING id INTO v_id;
      RETURN v_id;
    END
    $fn$
    """,
    f"""
    CREATE FUNCTION operator_revoke(p_user uuid, p_reason text) RETURNS uuid
      LANGUAGE plpgsql VOLATILE {DEFINER} AS $fn$
    DECLARE
      v_operator uuid;
      v_id uuid;
    BEGIN
      v_operator := operator_check();
      PERFORM pg_advisory_xact_lock(hashtextextended('platform-operators', 0));
      IF p_user = v_operator THEN
        RAISE EXCEPTION 'self' USING ERRCODE = 'P0001';
      END IF;
      IF NOT EXISTS (SELECT 1 FROM platform_operators po WHERE po.user_id = p_user) THEN
        RAISE EXCEPTION 'not_operator' USING ERRCODE = 'P0001';
      END IF;
      IF (SELECT count(*) FROM platform_operators) <= 1 THEN
        RAISE EXCEPTION 'last_operator' USING ERRCODE = 'P0001';
      END IF;
      DELETE FROM platform_operators po WHERE po.user_id = p_user;
      INSERT INTO operator_actions (action, target_user_id, operator_user_id, reason)
        VALUES ('operator.revoke', p_user, v_operator, btrim(p_reason)) RETURNING id INTO v_id;
      RETURN v_id;
    END
    $fn$
    """,
    f"""
    CREATE FUNCTION operator_activity(
      p_action text, p_operator uuid, p_limit integer, p_offset integer
    ) RETURNS jsonb LANGUAGE plpgsql STABLE {DEFINER} AS $fn$
    DECLARE
      v_out jsonb;
    BEGIN
      PERFORM operator_check();
      WITH matched AS (
        SELECT al.id, al.created_at, al.action, al.actor_user_id, al.target_type, al.target_id,
               al.metadata
        FROM audit_log al
        WHERE al.agency_id IS NULL AND al.outcome = 'allowed'
          AND al.action IN {ACTIVITY_ACTIONS!r}
          AND (p_action IS NULL OR al.action = p_action)
          AND (p_operator IS NULL OR al.actor_user_id = p_operator)
      ), page AS (
        SELECT mt.*, row_number() OVER (ORDER BY mt.created_at DESC, mt.id DESC) AS rn
        FROM matched mt ORDER BY rn LIMIT p_limit OFFSET p_offset
      )
      SELECT jsonb_build_object(
        'total', (SELECT count(*) FROM matched),
        'items', coalesce((
          SELECT jsonb_agg(jsonb_build_object(
            'id', pg.id, 'at', pg.created_at, 'action', pg.action,
            'operator_name', (SELECT u.full_name FROM users u WHERE u.id = pg.actor_user_id),
            'target_type', pg.target_type, 'target_id', pg.target_id,
            'target_label', CASE
              WHEN pg.target_type = 'agency' THEN (
                SELECT CASE WHEN a.kind = 'self_managed' THEN coalesce(
                         (SELECT u.full_name FROM users u
                           WHERE u.id = a.owner_user_id AND u.erased_at IS NULL),
                         a.public_label)
                       ELSE a.name END
                FROM agencies a WHERE a.id::text = pg.target_id)
              WHEN pg.target_type = 'listing' THEN (
                SELECT l.slug FROM listings l WHERE l.id::text = pg.target_id)
              WHEN pg.target_type = 'user' AND pg.action IN ('operator.grant', 'operator.revoke')
                THEN (SELECT u.full_name FROM users u WHERE u.id::text = pg.target_id)
            END,
            'reason', coalesce(
              (SELECT oa.reason FROM operator_actions oa
                WHERE oa.id::text = pg.metadata->>'action_id'),
              pg.metadata->>'reason')
          ) ORDER BY pg.rn)
          FROM page pg
        ), '[]'::jsonb)
      ) INTO v_out;
      RETURN v_out;
    END
    $fn$
    """,  # noqa: S608 - constants only, no user input
    *(f"REVOKE ALL ON FUNCTION {fn} FROM PUBLIC" for fn in RUNTIME_FUNCTIONS + INTERNAL_FUNCTIONS),
    *(f"GRANT EXECUTE ON FUNCTION {fn} TO app_user" for fn in RUNTIME_FUNCTIONS),
    # --- permissions ----------------------------------------------------------------------------
    *(
        f"INSERT INTO permissions (id, key, description) VALUES ({pid}, '{key}', '{desc}')"  # noqa: S608 - constants only
        for pid, key, desc in PERMISSION_ROWS
    ),
    *(
        f"""
        INSERT INTO role_permissions (role_id, permission_id)
          SELECT r.id, p.id FROM roles r, permissions p
          WHERE p.key = '{permission}' AND r.key IN ('{"', '".join(roles)}')
        """  # noqa: S608 - constants only, no user input
        for permission, roles in ROLE_GRANTS.items()
    ),
]

DOWNGRADE = [
    """
    DELETE FROM role_permissions
      WHERE role_id = (SELECT id FROM roles WHERE key = 'agency_admin')
        AND permission_id = (SELECT id FROM permissions WHERE key = 'workspace.manage')
    """,
    f"""
    DELETE FROM role_permissions
      WHERE permission_id IN (SELECT id FROM permissions WHERE key IN {NEW_PERMISSIONS!r})
    """,  # noqa: S608 - constants only, no user input
    f"DELETE FROM permissions WHERE key IN {NEW_PERMISSIONS!r}",  # noqa: S608 - constants
    *(f"DROP FUNCTION {fn}" for fn in reversed(RUNTIME_FUNCTIONS)),
    *(f"DROP FUNCTION {fn}" for fn in reversed(INTERNAL_FUNCTIONS)),
    PUBLISHED_FN.format(extra=""),
    WORKSPACE_FN.format(user=USER, extra_columns="", extra_values=""),
    "DROP POLICY audit_log_owner_select ON audit_log",
    "DROP POLICY tenancies_owner_select ON tenancies",
    "DROP POLICY properties_owner_select ON properties",
    "DROP TABLE operator_actions",
    "ALTER TABLE platform_operators DROP COLUMN granted_by_user_id",
    "ALTER TABLE users DROP COLUMN last_login_at",
    "DROP POLICY memberships_owner_update ON memberships",
    "DROP TRIGGER memberships_status_changed ON memberships",
    "DROP FUNCTION memberships_status_changed()",
    "ALTER TABLE memberships DROP COLUMN status_changed_at, DROP COLUMN invite_sent_at",
    "DROP TRIGGER agencies_label_review ON agencies",
    "DROP FUNCTION agencies_label_review()",
    "DROP TRIGGER agencies_advertiser_sync ON agencies",
    "DROP FUNCTION agencies_advertiser_sync()",
    "DROP TABLE marketplace_advertisers",
    "DROP POLICY agencies_owner_update ON agencies",
    "DROP POLICY agencies_agency_update ON agencies",
    f"REVOKE UPDATE ({RUNTIME_COLUMNS}) ON agencies FROM app_user",
    "DROP INDEX agencies_created_by_idx",
    """
    ALTER TABLE agencies
      DROP CONSTRAINT agencies_terms,
      DROP CONSTRAINT agencies_stated_agency_only,
      DROP CONSTRAINT agencies_cmp_scheme,
      DROP COLUMN checklist_dismissed_at, DROP COLUMN created_by,
      DROP COLUMN terms_accepted_by, DROP COLUMN terms_accepted_at, DROP COLUMN terms_version,
      DROP COLUMN fees_url, DROP COLUMN cmp_number, DROP COLUMN cmp_scheme,
      DROP COLUMN cmp_state, DROP COLUMN redress_number, DROP COLUMN redress_scheme,
      DROP COLUMN office_postcode, DROP COLUMN office_address, DROP COLUMN contact_phone,
      DROP COLUMN contact_email, DROP COLUMN suspension_note, DROP COLUMN advertising_note,
      DROP COLUMN advertising_status, DROP COLUMN status
    """,
]


def upgrade() -> None:
    for stmt in UPGRADE:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in DOWNGRADE:
        op.execute(stmt)
```

Notes for the builder on this file:

- `WORKSPACE_FN` and `PUBLISHED_FN` are filled with `str.format`, so they must contain no other braces. **Confirm** `WORKSPACE_FN` against the function body in `0011_self_managed.py` line by line; only the two slots may differ.
- The `agencies_cmp_scheme` test in `test_onboarding_schema.py` expects the violation to name the constraint; the `ALTER TABLE ... ADD CONSTRAINT` statements above give the names.
- `operator_check()` and `operator_workspace_row()` are not `SECURITY DEFINER`: called from a definer function they run as the owner; called by the runtime role they are refused by the missing `EXECUTE` grant.
- If the round-trip test (`test_migrations_roundtrip.py`) fails on the downgrade because rows written by other tests violate an older check, follow the pattern of 0023's downgrade (lift forced row-level security for the repair statement).

- [ ] **Step 4: Models and settings**

Edit `backend/app/access/models.py`. Find:

```python
    public_label: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class User(Base):
```

Replace with:

```python
    public_label: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # Sub-project 12: written only by the functions of migration 0024, never by app_user.
    status: Mapped[str] = mapped_column(Text, server_default="active")
    advertising_status: Mapped[str] = mapped_column(Text, server_default="approved")
    advertising_note: Mapped[str] = mapped_column(Text, server_default="")
    suspension_note: Mapped[str] = mapped_column(Text, server_default="")
    terms_version: Mapped[str | None] = mapped_column(Text)
    terms_accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    # Editable by the workspace (spec D29).
    contact_email: Mapped[str] = mapped_column(Text, server_default="")
    contact_phone: Mapped[str] = mapped_column(Text, server_default="")
    office_address: Mapped[str] = mapped_column(Text, server_default="")
    office_postcode: Mapped[str] = mapped_column(Text, server_default="")
    redress_scheme: Mapped[str | None] = mapped_column(Text)
    redress_number: Mapped[str] = mapped_column(Text, server_default="")
    cmp_state: Mapped[str] = mapped_column(Text, server_default="not_recorded")
    cmp_scheme: Mapped[str | None] = mapped_column(Text)
    cmp_number: Mapped[str] = mapped_column(Text, server_default="")
    fees_url: Mapped[str] = mapped_column(Text, server_default="")
    checklist_dismissed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class User(Base):
```

In `class User`, add after the `erased_at` line: `    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))`.

In `class Membership`, add after its `updated_at` column (**Confirm** the column order in the class):

```python
    invite_sent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    status_changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
```

Edit `backend/app/marketplace/models.py`: in `class PlatformOperator` add `    granted_by_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))`, and append:

```python


class MarketplaceAdvertiser(Base):
    """Who advertises and whether the public may see their listings (spec 12, D13). Written
    only by the trigger `agencies_advertiser_sync`; the app reads it."""

    __tablename__ = "marketplace_advertisers"
    agency_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agencies.id"), primary_key=True
    )
    live: Mapped[bool] = mapped_column(Boolean)
    is_agent: Mapped[bool] = mapped_column(Boolean)
    redress_scheme: Mapped[str | None] = mapped_column(Text)
    redress_number: Mapped[str] = mapped_column(Text, server_default="")
    cmp_state: Mapped[str] = mapped_column(Text, server_default="not_recorded")
    cmp_scheme: Mapped[str | None] = mapped_column(Text)
    cmp_number: Mapped[str] = mapped_column(Text, server_default="")
    fees_url: Mapped[str] = mapped_column(Text, server_default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
```

(**Confirm** `Boolean` is imported from `sqlalchemy` in that file; add it if not.)

Edit `backend/app/core/config.py`. Find:

```python
    rate_limit_reports_per_hour: int = Field(5, ge=1)  # public "Report this listing", per IP
```

Replace with:

```python
    rate_limit_reports_per_hour: int = Field(5, ge=1)  # public "Report this listing", per IP
    # Sub-project 12 (agency onboarding, People, operator console).
    rate_limit_agency_create_per_minute: int = Field(5, ge=1)
    rate_limit_account_lookup_per_minute: int = Field(10, ge=1)
    terms_version: str = "2026-12-draft"  # recorded with each agency's acceptance (spec D5)
    support_email: str = ""  # shown where the app says "contact support" (spec D42)
    # Must equal the sign-in pool's temporary password life (infra/pp_infra/auth.py).
    invite_valid_days: int = Field(7, ge=1, le=30)
    invite_daily_cap: int = Field(200, ge=1)  # invites one workspace may send in 24 hours
    invite_resend_gap_minutes: int = Field(10, ge=0, le=1440)
```

- [ ] **Step 5: Run the tests and the migration checks**

Run: `uv run pytest -q tests/integration/test_onboarding_schema.py tests/integration/test_operator_functions.py tests/integration/test_reference_data.py tests/integration/test_models_match_schema.py tests/integration/test_migrations_roundtrip.py tests/integration/test_migrations_nonsuperuser.py`
Expected: all pass. Then run the whole backend gate: the existing suites must still pass, in particular `test_workspaces_api.py`, `test_marketplace_public_api.py` and the isolation matrix. A self-managed test that publishes under a custom public name now meets a `waiting` workspace; if one fails for that reason, make that test call `set_workspace_state(..., advertising_status="approved")` after creating the workspace (do not weaken the rule).

- [ ] **Step 6: Commit**

```bash
git add backend/migrations/versions/0024_agency_onboarding.py backend/app/access/models.py backend/app/marketplace/models.py backend/app/core/config.py backend/tests/factories.py backend/tests/integration/test_reference_data.py backend/tests/integration/test_onboarding_schema.py backend/tests/integration/test_operator_functions.py
git commit -m "feat(db): migration 0024 for agency onboarding, invites and the operator console" --trailer "Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>"
```

---

### Task B-2: Advertising gate on publish, `public_filter()`, the advertiser on the public listing

**Files:**

- Create: `backend/app/workspaces/advertising.py`
- Modify: `backend/app/listings/service.py`
- Modify: `backend/app/marketplace/search.py`
- Modify: `backend/app/marketplace/reports.py`
- Modify: `backend/app/marketplace/schemas.py`
- Create: `backend/tests/integration/test_advertising_gate.py`
- Create: `backend/tests/unit/test_public_filter_used.py`

**Interfaces:**

- Consumes: `MarketplaceAdvertiser` and `set_workspace_state` (B-1); `app.listings.service.publish`; `app.marketplace.search` (`M`, `listing_out`, `get_listing`).
- Produces: `app.workspaces.advertising.require_can_advertise(ctx) -> None`, `NotAdvertising` (409, type `advertising-not-switched-on`), constants `WAITING_AGENCY`, `WAITING_LANDLORD`, `REFUSED`; `app.marketplace.search.public_filter() -> ColumnElement[bool]`; `app.marketplace.schemas.AdvertiserOut`; `MarketplaceListingOut.advertiser`.

- [ ] **Step 1: Write the failing tests**

Create `backend/tests/unit/test_public_filter_used.py`:

```python
"""Spec 12, D13: the public modules decide visibility in one place."""

import re
from pathlib import Path

MARKETPLACE = Path(__file__).resolve().parents[2] / "app" / "marketplace"
BARE = re.compile(r"hidden_at\.is_\(None\)")


def test_search_filters_on_hidden_at_only_inside_public_filter() -> None:
    source = (MARKETPLACE / "search.py").read_text()
    assert "def public_filter()" in source
    assert len(BARE.findall(source)) == 1  # the one inside public_filter()
    assert source.count("public_filter()") >= 6  # its definition and the five reads


def test_reports_use_the_public_filter() -> None:
    source = (MARKETPLACE / "reports.py").read_text()
    assert BARE.findall(source) == []
    assert "public_filter()" in source
```

Create `backend/tests/integration/test_advertising_gate.py`:

```python
"""Spec 12, D8 to D13: a workspace's listings are public only while it is active and can
advertise, and publishing is refused until then."""

import uuid
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.workspaces.advertising import REFUSED, WAITING_AGENCY
from tests.auth_helpers import login_as, me
from tests.factories import (
    create_listing,
    create_property,
    create_postcode_sector,
    create_signed_up_agency,
    create_user,
    new_sector,
    set_workspace_state,
)
from tests.integration.test_marketplace_public_api import _live
from tests.oidc_fakes import FakeCognito

pytestmark = pytest.mark.integration
BASE = "/api/v1/public/marketplace"


async def _seen(client: AsyncClient, slug: str, town: str) -> dict[str, bool]:
    detail = await client.get(f"{BASE}/listings/{slug}")
    return {
        "detail": detail.status_code == 200,
        "search": slug in (await client.get(f"{BASE}/search", params={"town": town})).text,
        "sitemap": slug in (await client.get(f"{BASE}/sitemap")).text,
        "locations": town in (await client.get(f"{BASE}/locations", params={"q": town})).text,
        "areas": town in (await client.get(f"{BASE}/areas")).text,
    }


async def test_listings_follow_the_workspace_in_every_public_read(
    client: AsyncClient, migrator_engine: AsyncEngine
) -> None:
    sector, town = new_sector(), f"Zq{uuid.uuid4().hex[:8]}"
    await create_postcode_sector(migrator_engine, sector)
    agency, _, slug = await _live(migrator_engine, sector=sector, town=town)
    everywhere = dict.fromkeys(["detail", "search", "sitemap", "locations", "areas"], True)
    nowhere = dict.fromkeys(everywhere, False)
    assert await _seen(client, slug, town) == everywhere
    for change in (
        {"advertising_status": "waiting"},
        {"advertising_status": "refused"},
        {"advertising_status": "approved", "status": "suspended"},
    ):
        await set_workspace_state(migrator_engine, agency, **change)
        assert await _seen(client, slug, town) == nowhere, change
        assert (await client.get(f"{BASE}/listings/{slug}")).status_code == 410
        report = await client.post(f"{BASE}/reports", json={"slug": slug, "reason": "scam"})
        assert report.status_code == 410
        assert (await client.get(f"/api/v1/public/listings/{slug}")).status_code in (404, 410)
    await set_workspace_state(migrator_engine, agency, status="active")
    assert await _seen(client, slug, town) == everywhere


async def test_the_public_listing_carries_what_the_agent_states(
    client: AsyncClient, migrator_engine: AsyncEngine
) -> None:
    sector = new_sector()
    await create_postcode_sector(migrator_engine, sector)
    agency, _, slug = await _live(migrator_engine, sector=sector)
    body: dict[str, Any] = (await client.get(f"{BASE}/listings/{slug}")).json()
    assert body["advertiser"] == {
        "is_agent": True,
        "redress_scheme": None,
        "redress_number": "",
        "cmp_state": "not_recorded",
        "cmp_scheme": None,
        "cmp_number": "",
        "fees_url": "",
    }
    async with migrator_engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE agencies SET redress_scheme = 'tpo', redress_number = 'T01234', "
                "cmp_state = 'no_client_money', fees_url = 'https://example.test/fees' "
                "WHERE id = :a"
            ),
            {"a": agency},
        )
    advertiser = (await client.get(f"{BASE}/listings/{slug}")).json()["advertiser"]
    assert (advertiser["redress_scheme"], advertiser["redress_number"]) == ("tpo", "T01234")
    assert advertiser["cmp_state"] == "no_client_money"
    assert advertiser["fees_url"] == "https://example.test/fees"


async def _founder(
    client: AsyncClient, cognito: FakeCognito, engine: AsyncEngine
) -> tuple[UUID, dict[str, str]]:
    sub, email = f"sub-{uuid.uuid4()}", f"founder-{uuid.uuid4().hex[:8]}@example.test"
    user = await create_user(engine, sub=sub, email=email)
    agency, _ = await create_signed_up_agency(engine, user)
    assert (await login_as(client, cognito, sub=sub, email=email)).status_code == 302
    return agency, {"X-CSRF-Token": (await me(client))["csrf_token"]}


async def test_publish_is_refused_until_the_workspace_can_advertise(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    agency, h = await _founder(client, cognito, migrator_engine)
    listing = await create_listing(
        migrator_engine, agency, await create_property(migrator_engine, agency)
    )
    r = await client.post(f"/api/v1/listings/{listing}/publish", headers=h)
    assert (r.status_code, r.json()["type"]) == (409, "advertising-not-switched-on")
    assert r.json()["detail"] == WAITING_AGENCY
    await set_workspace_state(migrator_engine, agency, advertising_status="refused")
    r = await client.post(f"/api/v1/listings/{listing}/publish", headers=h)
    assert (r.status_code, r.json()["detail"]) == (409, REFUSED)
    async with migrator_engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        status = (
            await conn.execute(text("SELECT status FROM listings WHERE id = :l"), {"l": listing})
        ).scalar_one()
    assert status == "draft"
    # Once the workspace can advertise the gate is passed: the next refusal is the ordinary
    # one for a listing with no photo.
    await set_workspace_state(migrator_engine, agency, advertising_status="approved")
    r = await client.post(f"/api/v1/listings/{listing}/publish", headers=h)
    assert (r.status_code, r.json()["detail"]) == (409, "Add at least one photo before publishing")
```

**Confirm** that `tests/integration/test_marketplace_public_api.py::_live` can be imported (the `tests` folders are packages) and that `client` in that module is the shared fixture; if `_live` cannot be imported, copy its body into this file. **Confirm** the body the reports route expects (`slug`, `reason`).

- [ ] **Step 2: Run them and see them fail**

Run: `uv run pytest -q tests/unit/test_public_filter_used.py tests/integration/test_advertising_gate.py`
Expected: import error for `app.workspaces.advertising`, then assertion failures (listings still public; publish answers the photo refusal straight away).

- [ ] **Step 3: The gate**

Create `backend/app/workspaces/advertising.py`:

```python
"""Whether a workspace may put a listing on the public site (spec 12, D8 to D10)."""

from sqlalchemy import select

from app.access.models import Agency
from app.auth.deps import Ctx
from app.core.errors import Conflict

WAITING_AGENCY = (
    "Your agency is waiting for review before it can advertise. "
    "Your listing is saved as a draft."
)
WAITING_LANDLORD = (
    "The name shown on your listings is waiting for review. Your listing is saved as a draft. "
    "To publish now, change the name back to Private landlord."
)
REFUSED = "This workspace cannot advertise at the moment. Open settings to see why."


class NotAdvertising(Conflict):
    type_ = "advertising-not-switched-on"
    title = "This workspace cannot advertise yet"


async def require_can_advertise(ctx: Ctx) -> None:
    """Refuse unless the caller's workspace can advertise. A suspended workspace never gets
    here: `get_ctx` refuses its writes first."""
    kind, advertising = (
        await ctx.db.execute(
            select(Agency.kind, Agency.advertising_status).where(Agency.id == ctx.agency_id)
        )
    ).one()
    if advertising == "approved":
        return
    if advertising == "refused":
        raise NotAdvertising(REFUSED)
    raise NotAdvertising(WAITING_AGENCY if kind == "agency" else WAITING_LANDLORD)
```

Edit `backend/app/listings/service.py`. Find:

```python
    if row.status != "draft":
        raise Conflict("Only a draft listing can be published")
    prop = await property_repo.get_property(ctx.db, row.property_id)
```

Replace with:

```python
    if row.status != "draft":
        raise Conflict("Only a draft listing can be published")
    await require_can_advertise(ctx)
    prop = await property_repo.get_property(ctx.db, row.property_id)
```

and add `from app.workspaces.advertising import require_can_advertise` to its imports. (`publish` is the only place a listing becomes `published`; **Confirm** with `grep -rn '"published"' app/listings`.)

- [ ] **Step 4: The public filter and the advertiser**

Edit `backend/app/marketplace/schemas.py`: add before `class MarketplaceListingOut` (**Confirm** the class name of the public listing answer; it is the one `search.get_listing` returns):

```python
class AdvertiserOut(BaseModel):
    """What the advertiser states about itself (spec 12, D29). Never checked by the platform."""

    is_agent: bool
    redress_scheme: str | None
    redress_number: str
    cmp_state: str
    cmp_scheme: str | None
    cmp_number: str
    fees_url: str
```

and add the field `advertiser: AdvertiserOut | None = None` as the last field of `MarketplaceListingOut`.

Edit `backend/app/marketplace/search.py`:

1. In the `sqlalchemy` import add `exists`; change the models import to `from app.marketplace.models import MarketplaceAdvertiser, MarketplaceListing, Postcode, PostcodeSector`; add `AdvertiserOut` to the names imported from `app.marketplace.schemas`.
2. After the line `M = MarketplaceListing` add:

```python
A = MarketplaceAdvertiser


def public_filter() -> ColumnElement[bool]:
    """The one rule for what the public may see (spec 12, D13): the listing is not taken down
    and its workspace is active and can advertise. Every read in this module and the report
    form use it; nothing else may filter on `hidden_at` by itself."""
    return and_(M.hidden_at.is_(None), exists().where(A.agency_id == M.agency_id, A.live))
```

3. Replace each of the five other `M.hidden_at.is_(None)` in the file (in `_filters`, `get_listing`, `locations`, `areas` and `sitemap`) with `public_filter()`.
4. Find:

```python
    return MarketplaceListingOut(**listing_out(row, base_url)) if row else None
```

Replace with:

```python
    if row is None:
        return None
    advertiser = (
        await db.execute(select(A).where(A.agency_id == row.agency_id))
    ).scalar_one_or_none()
    return MarketplaceListingOut(
        **listing_out(row, base_url),
        advertiser=AdvertiserOut(
            is_agent=advertiser.is_agent,
            redress_scheme=advertiser.redress_scheme,
            redress_number=advertiser.redress_number,
            cmp_state=advertiser.cmp_state,
            cmp_scheme=advertiser.cmp_scheme,
            cmp_number=advertiser.cmp_number,
            fees_url=advertiser.fees_url,
        )
        if advertiser
        else None,
    )
```

Edit `backend/app/marketplace/reports.py`. Find:

```python
            select(MarketplaceListing.listing_id).where(
                MarketplaceListing.slug == body.slug, MarketplaceListing.hidden_at.is_(None)
            )
```

Replace with:

```python
            select(MarketplaceListing.listing_id).where(
                MarketplaceListing.slug == body.slug, public_filter()
            )
```

and add `from app.marketplace.search import public_filter` to its imports. The operator's own reads in `moderation.py` are left alone: an operator must still see a listing whose workspace cannot advertise.

- [ ] **Step 5: Run the tests**

Run: `uv run pytest -q tests/unit/test_public_filter_used.py tests/integration/test_advertising_gate.py tests/integration/test_marketplace_public_api.py tests/integration/test_marketplace_reports.py tests/integration/test_listings_api.py`
Expected: all pass. Then the backend gate.

- [ ] **Step 6: Commit**

```bash
git add backend/app/workspaces/advertising.py backend/app/listings/service.py backend/app/marketplace backend/tests/integration/test_advertising_gate.py backend/tests/unit/test_public_filter_used.py
git commit -m "feat(marketplace): listings are public only while their workspace can advertise" --trailer "Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>"
```

---

### Task B-3: Suspension: write guard in `get_ctx`, statuses in `/auth/me`, reminders skip suspended workspaces

**Files:**

- Modify: `backend/app/core/errors.py`
- Modify: `backend/app/access/repository.py`
- Modify: `backend/app/access/service.py`
- Modify: `backend/app/auth/deps.py`
- Modify: `backend/app/auth/schemas.py`
- Modify: `backend/app/auth/router.py`
- Modify: `backend/app/core/maintenance.py`
- Modify: `backend/app/rent/reminders.py`, `backend/app/move_out/reminders.py`
- Create: `backend/tests/integration/test_suspension.py`

**Interfaces:**

- Consumes: `agencies.status`, `agencies_for_reminders()` (B-1).
- Produces: `app.core.errors.WorkspaceSuspended` (409, type `workspace-suspended`); `MembershipRow.agency_status`, `advertising_status`, `invite_sent_at`, `status_changed_at`; `ActiveMembership.agency_status`; `app.auth.deps.SUSPENDED_MESSAGE`, `SUSPENDED_ALLOWED`; `MembershipOut.agency_status`, `MembershipOut.advertising_status`; `MeOut.support_email`; `maintenance_agencies(engine, *, active_only=False)` and `each_agency(..., active_only=False)`.

- [ ] **Step 1: Write the failing tests**

Create `backend/tests/integration/test_suspension.py`:

```python
"""Spec 12, D14: in a suspended workspace reads work and every write is refused, in the one
place every agency request passes."""

from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from app.auth.deps import SUSPENDED_MESSAGE
from app.core.maintenance import maintenance_agencies
from tests.auth_helpers import bearer_for_role, login_with_role, me
from tests.factories import create_agency, create_membership, set_workspace_state
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito, FakeIssuer

pytestmark = pytest.mark.integration
INVITE = {"email": "new.person@example.test", "full_name": "New Person", "role": "landlord"}


def _refused(r) -> bool:  # type: ignore[no-untyped-def]
    return (r.status_code, r.json()["type"], r.json()["detail"]) == (
        409,
        "workspace-suspended",
        SUSPENDED_MESSAGE,
    )


@pytest.mark.parametrize("role", ["agency_admin", "agency_staff", "landlord", "tenant"])
async def test_reads_work_and_writes_are_refused_for_every_role(
    role: str,
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    who = await login_with_role(client, cognito, idp, migrator_engine, role)
    h = {"X-CSRF-Token": who["csrf"]}
    await set_workspace_state(migrator_engine, who["agency"], status="suspended")
    assert (await client.get("/api/v1/workspaces/current")).status_code == 200
    assert (await client.get("/api/v1/notifications/summary")).status_code == 200
    # Refused before the permission check, so the answer is the same for every role.
    assert _refused(await client.post("/api/v1/members/invite", json=INVITE, headers=h))
    assert _refused(await client.patch("/api/v1/workspaces/current", json={"name": "X Y"}, headers=h))
    assert _refused(await client.put("/api/v1/me/notification-preferences", json={}, headers=h))
    assert idp.users == {}
    membership = next(m for m in (await me(client))["memberships"] if m["id"] == str(who["membership"]))
    assert membership["agency_status"] == "suspended"
    # Marking notifications read is still allowed.
    assert (await client.post("/api/v1/notifications/read-all", headers=h)).status_code < 300
    await set_workspace_state(migrator_engine, who["agency"], status="active")
    assert not _refused(await client.post("/api/v1/members/invite", json=INVITE, headers=h))


async def test_bearer_callers_are_refused_too(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    who = await bearer_for_role(issuer, idp, migrator_engine, "agency_admin")
    await set_workspace_state(migrator_engine, who["agency"], status="suspended")
    assert (await client.get("/api/v1/members", headers=who["headers"])).status_code == 200
    assert _refused(await client.post("/api/v1/members/invite", json=INVITE, headers=who["headers"]))


async def test_a_member_can_switch_away_and_work_elsewhere(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    who = await login_with_role(client, cognito, idp, migrator_engine, "agency_admin")
    h = {"X-CSRF-Token": who["csrf"]}
    elsewhere: UUID = await create_agency(migrator_engine)
    other = await create_membership(migrator_engine, elsewhere, who["user"], "agency_admin")
    await set_workspace_state(migrator_engine, who["agency"], status="suspended")
    switched = await client.post(
        "/api/v1/auth/switch-membership", json={"membership_id": str(other)}, headers=h
    )
    assert switched.status_code == 204
    assert not _refused(await client.post("/api/v1/members/invite", json=INVITE, headers=h))
    # Switching back into the suspended workspace is allowed; it is read-only there.
    back = await client.post(
        "/api/v1/auth/switch-membership", json={"membership_id": str(who["membership"])}, headers=h
    )
    assert back.status_code == 204
    assert _refused(await client.post("/api/v1/members/invite", json=INVITE, headers=h))


async def test_me_carries_the_support_address(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    app,  # type: ignore[no-untyped-def]
) -> None:
    await login_with_role(client, cognito, idp, migrator_engine, "tenant")
    assert (await me(client))["support_email"] is None
    app.state.settings.support_email = "help@example.test"
    assert (await me(client))["support_email"] == "help@example.test"


async def test_reminder_jobs_leave_out_suspended_workspaces(migrator_engine: AsyncEngine) -> None:
    active, suspended = await create_agency(migrator_engine), await create_agency(migrator_engine)
    await set_workspace_state(migrator_engine, suspended, status="suspended")
    for_reminders = await maintenance_agencies(migrator_engine, active_only=True)
    everyone = await maintenance_agencies(migrator_engine)
    assert active in for_reminders and suspended not in for_reminders
    assert {active, suspended} <= set(everyone)
```

The guard runs in a dependency (every notification route depends on `get_ctx`), and FastAPI resolves dependencies before it reports body errors, so the empty body of the preferences call never matters.

- [ ] **Step 2: Run them and see them fail**

Run: `uv run pytest -q tests/integration/test_suspension.py`
Expected: import error for `SUSPENDED_MESSAGE`, then failures (writes succeed; `agency_status` missing).

- [ ] **Step 3: Carry the workspace status with the membership**

Edit `backend/app/core/errors.py`: after `class Conflict` add:

```python
class WorkspaceSuspended(Conflict):
    """Any write in a suspended workspace (spec 12, D14)."""

    type_ = "workspace-suspended"
    title = "This workspace is suspended"
```

Edit `backend/app/access/repository.py`. Find:

```python
           a.kind AS agency_kind, m.user_id,
           r.key AS role_key, m.status
    FROM memberships m
```

Replace with:

```python
           a.kind AS agency_kind, m.user_id,
           r.key AS role_key, m.status,
           a.status AS agency_status, a.advertising_status,
           m.invite_sent_at, m.status_changed_at
    FROM memberships m
```

and add four fields at the end of the `MembershipRow` dataclass (B-6 uses the last two): `agency_status: str = "active"`, `advertising_status: str = "approved"`, `invite_sent_at: datetime | None = None`, `status_changed_at: datetime | None = None`.

Edit `backend/app/access/service.py`: add `agency_status: str = "active"` as the last field of `ActiveMembership`, and in `load_active_membership` find:

```python
    return ActiveMembership(m.id, m.agency_id, m.agency_name, m.agency_kind, m.role_key, perms)
```

Replace with:

```python
    return ActiveMembership(
        m.id, m.agency_id, m.agency_name, m.agency_kind, m.role_key, perms,
        agency_status=m.agency_status,
    )
```

- [ ] **Step 4: The guard**

Edit `backend/app/auth/deps.py`. Add `import re` and `WorkspaceSuspended` to the names imported from `app.core.errors`, and after `CSRF_HEADER = "X-CSRF-Token"` add:

```python
SUSPENDED_MESSAGE = (
    "This workspace is suspended. You can read your records but cannot change anything."
)
# The only writes a member of a suspended workspace may make (spec 12, D14), as route
# templates with parameter names removed.
SUSPENDED_ALLOWED = frozenset(
    {
        ("POST", "/api/v1/notifications/{}/read"),
        ("POST", "/api/v1/notifications/read-all"),
    }
)
_PARAM = re.compile(r"\{[a-z_]+\}")


def _refused_when_suspended(request: Request) -> bool:
    if request.method not in UNSAFE_METHODS:
        return False
    route = request.scope.get("route")
    template = _PARAM.sub("{}", getattr(route, "path", ""))
    return (request.method, template) not in SUSPENDED_ALLOWED
```

Find:

```python
async def get_ctx(
    auth: AuthState = Depends(current_auth),
    db: AsyncSession = Depends(get_db),
) -> Ctx:
```

Replace with:

```python
async def get_ctx(
    request: Request,
    auth: AuthState = Depends(current_auth),
    db: AsyncSession = Depends(get_db),
) -> Ctx:
```

Find:

```python
    if active is None:
        raise Forbidden("membership is not active")
    await set_db_scope(db, agency_id=active.agency_id, user_id=auth.user_id)
```

Replace with:

```python
    if active is None:
        raise Forbidden("membership is not active")
    await set_db_scope(db, agency_id=active.agency_id, user_id=auth.user_id)
    # The single place suspension is enforced: every agency route is built on this dependency,
    # for cookie sessions and bearer tokens alike.
    if active.agency_status == "suspended" and _refused_when_suspended(request):
        raise WorkspaceSuspended(SUSPENDED_MESSAGE)
```

**Confirm** that `Request` is already imported in `deps.py` and that nothing calls `get_ctx(...)` directly as a function (`grep -rn "get_ctx(" app tests`); a direct caller must pass the request.

- [ ] **Step 5: `/auth/me`**

Edit `backend/app/auth/schemas.py`: add to `MembershipOut`, after `role: str`:

```python
    agency_status: str = "active"  # "active" | "suspended"
    advertising_status: str = "approved"  # "waiting" | "approved" | "refused"
```

and to `MeOut`, after `operator_permissions`:

```python
    # Where "contact support" points (spec 12, D42); null when the platform has not set one.
    support_email: str | None = None
```

Edit `backend/app/auth/router.py`: give `me` a `request: Request` parameter, add the two fields to the `MembershipOut(...)` call (`agency_status=m.agency_status, advertising_status=m.advertising_status`) and pass `support_email=request.app.state.settings.support_email or None` to `MeOut(...)`.

- [ ] **Step 6: Reminders**

Edit `backend/app/core/maintenance.py`. Find:

```python
async def maintenance_agencies(engine: AsyncEngine) -> list[UUID]:
    async with AsyncSession(engine) as db:
        async with db.begin():
            return list((await db.execute(text("SELECT agencies_for_maintenance()"))).scalars())
```

Replace with:

```python
async def maintenance_agencies(engine: AsyncEngine, *, active_only: bool = False) -> list[UUID]:
    """Every workspace, or with `active_only` the ones that are not suspended (reminder jobs:
    spec 12, D14). Retention and archive jobs always take every workspace."""
    function = "agencies_for_reminders" if active_only else "agencies_for_maintenance"
    async with AsyncSession(engine) as db:
        async with db.begin():
            return list((await db.execute(text(f"SELECT {function}()"))).scalars())  # noqa: S608
```

Give `each_agency` a keyword `active_only: bool = False` and pass it on: `for agency_id in await maintenance_agencies(engine, active_only=active_only):`. Then pass `active_only=True` in the two reminder families: the `each_agency(...)` call inside `run_reminders` in `app/rent/reminders.py` and inside `run_renewal_reminders` in `app/move_out/reminders.py`. (**Confirm** both call `each_agency`; if one loops over `maintenance_agencies` itself, pass the keyword there.)

- [ ] **Step 7: Run the tests**

Run: `uv run pytest -q tests/integration/test_suspension.py tests/integration/test_deps.py tests/integration/test_rent_reminders_job.py tests/integration/test_renewal_reminders_job.py --deselect tests/integration/test_deps.py::test_rotated_token_is_saved_even_if_the_request_is_cancelled`
Expected: all pass. Then the backend gate (the frontend fixtures change in F-1; the generated types change in B-10).

- [ ] **Step 8: Commit**

```bash
git add backend/app/core/errors.py backend/app/core/maintenance.py backend/app/access backend/app/auth backend/app/rent/reminders.py backend/app/move_out/reminders.py backend/tests/integration/test_suspension.py
git commit -m "feat(access): a suspended workspace is read-only, enforced where the request context is built" --trailer "Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>"
```

---

### Task B-4: Agency sign-up: `POST /api/v1/agencies`, account emails, `return_to`, the local-only seed

**Files:**

- Create: `backend/app/core/db_errors.py`
- Create: `backend/app/core/account_email.py`
- Create: `backend/app/workspaces/names.py`
- Create: `backend/app/workspaces/agencies.py`
- Modify: `backend/app/workspaces/schemas.py`
- Modify: `backend/app/workspaces/router.py`
- Modify: `backend/app/main.py`
- Modify: `backend/app/auth/router.py`
- Modify: `backend/app/cli.py`
- Modify: `backend/tests/isolation/test_isolation_matrix.py`
- Modify: `backend/tests/unit/test_return_to.py`, `backend/tests/integration/test_cli.py`
- Create: `backend/tests/unit/test_agency_names.py`
- Create: `backend/tests/integration/test_agency_signup_api.py`

**Interfaces:**

- Consumes: `create_agency(...)` (B-1); `app.workspaces.service._workspace`, `WorkspaceCreated`; `app.core.email.Email`, `EmailSender`; `require_user`.
- Produces: `app.core.db_errors.raised_word(exc) -> str | None`; `app.core.account_email.send_account_emails(sender, type_, recipients, app_base_url) -> tuple[int, int]` and `TEMPLATES`; `app.workspaces.names.check_name(value, *, minimum, maximum) -> str`, `PLATFORM_NAME`; `app.workspaces.schemas.AgencyIn`, `AgencyDetails` (the shared contact and scheme fields with their validators); `app.workspaces.agencies.create_agency(ctx, body, *, terms_version) -> WorkspaceCreated`, `AgencyLimit`; route `POST /api/v1/agencies`; `RETURN_TO_PATTERN` accepting `/start-agency` and `/join`.

- [ ] **Step 1: Write the failing tests**

Create `backend/tests/unit/test_agency_names.py`:

```python
import pytest

from app.workspaces.names import check_name


@pytest.mark.parametrize(
    "value", ["Hartley Lettings Ltd", "A & B (Leeds)", "O'Neill + Co.", "24/7 Lets", "Élan Homes"]
)
def test_ordinary_names_pass(value: str) -> None:
    assert check_name(value, minimum=2, maximum=120) == value


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ("A", "Enter between 2 and 120 characters"),
        ("x" * 121, "Enter between 2 and 120 characters"),
        ("Hartley <b>", "Use letters, numbers, spaces and & ' . , ( ) / + - only"),
        ("https://hartley.example", "Use letters, numbers, spaces and & ' . , ( ) / + - only"),
        ("Hartley\nLettings", "Use letters, numbers, spaces and & ' . , ( ) / + - only"),
        ("& Sons", "Start the name with a letter or a number"),
        ("Property Platform Support", "A name cannot include the platform's name"),
        ("property  platform lets", "A name cannot include the platform's name"),
    ],
)
def test_refused_names(value: str, message: str) -> None:
    with pytest.raises(ValueError, match=message.replace("(", r"\(").replace(")", r"\)").replace("+", r"\+").replace(".", r"\.")):
        check_name(value, minimum=2, maximum=120)
```

Append to `backend/tests/unit/test_return_to.py`:

```python


@pytest.mark.parametrize("value", ["/start-agency", "/join"])
def test_the_two_onboarding_paths_are_kept(value: str) -> None:
    assert safe_return_to(value) == value


@pytest.mark.parametrize(
    "value", ["/start-agency/", "/start-agency?x=1", "/joined", "//join", "/join/../people"]
)
def test_nothing_near_them_is(value: str) -> None:
    assert safe_return_to(value) is None
```

(**Confirm** `pytest` is imported in that file.)

Create `backend/tests/integration/test_agency_signup_api.py`:

```python
"""Spec 12, D1 to D7: a signed-in person creates an agency and is its admin at once."""

import uuid
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import login_as, me
from tests.factories import audit_rows, create_user
from tests.fakes import FakeEmailSender, FakeIdentityProvider
from tests.oidc_fakes import FakeCognito

pytestmark = pytest.mark.integration
BODY: dict[str, Any] = {
    "name": "Hartley Lettings Ltd",
    "public_label": "Hartley Lettings",
    "contact_email": "office@hartley.example",
    "contact_phone": "0113 496 0000",
    "office_postcode": "ls1 5hd",
    "accept_terms": True,
}


async def _signed_in(
    client: AsyncClient, cognito: FakeCognito, engine: AsyncEngine
) -> tuple[UUID, str, dict[str, str]]:
    sub, email = f"sub-{uuid.uuid4()}", f"founder-{uuid.uuid4().hex[:8]}@example.test"
    user = await create_user(engine, sub=sub, email=email)
    assert (await login_as(client, cognito, sub=sub, email=email)).status_code == 302
    return user, email, {"X-CSRF-Token": (await me(client))["csrf_token"]}


async def test_sign_up_makes_the_caller_the_admin_of_a_waiting_agency(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    outbox: FakeEmailSender,
    migrator_engine: AsyncEngine,
) -> None:
    user, email, h = await _signed_in(client, cognito, migrator_engine)
    assert (await me(client))["memberships"] == []
    r = await client.post("/api/v1/agencies", json=BODY, headers=h)
    assert r.status_code == 201, r.text
    created = r.json()
    assert created["workspace"]["name"] == "Hartley Lettings Ltd"
    assert created["workspace"]["kind"] == "agency"
    assert idp.users == {}  # no identity-provider call at all
    mine = (await me(client))["memberships"]
    assert [(m["id"], m["role"], m["agency_status"], m["advertising_status"]) for m in mine] == [
        (created["membership_id"], "agency_admin", "active", "waiting")
    ]
    switched = await client.post(
        "/api/v1/auth/switch-membership",
        json={"membership_id": created["membership_id"]},
        headers=h,
    )
    assert switched.status_code == 204
    assert "staff.invite" in (await me(client))["permissions"]
    [welcome] = outbox.of_type("agency.welcome")
    assert welcome.to == email
    assert "Hartley" not in welcome.subject + welcome.text  # no names in emails
    rows = await audit_rows(migrator_engine, UUID(created["workspace"]["id"]))
    assert [(a["action"], a["target_id"]) for a in rows if a["action"] == "agency.create"] == [
        ("agency.create", created["workspace"]["id"])
    ]
    assert "Hartley" not in str(rows)


async def test_optional_details_are_stored_and_normalised(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    _, _, h = await _signed_in(client, cognito, migrator_engine)
    body = BODY | {
        "office_address": "12 Park Row, Leeds",
        "redress_scheme": "tpo",
        "redress_number": "T01234",
        "cmp_state": "member",
        "cmp_scheme": "propertymark",
        "cmp_number": "C0012345",
        "fees_url": "https://hartley.example/fees",
    }
    created = (await client.post("/api/v1/agencies", json=body, headers=h)).json()
    await client.post(
        "/api/v1/auth/switch-membership",
        json={"membership_id": created["membership_id"]},
        headers=h,
    )
    details = (await client.get("/api/v1/workspaces/current")).json()["details"]
    assert details["office_postcode"] == "LS1 5HD"
    assert (details["cmp_state"], details["cmp_scheme"]) == ("member", "propertymark")
    assert details["fees_url"] == "https://hartley.example/fees"
    assert details["terms_accepted_at"] is not None


@pytest.mark.parametrize(
    ("change", "field"),
    [
        ({"name": "H"}, "name"),
        ({"public_label": "Property Platform"}, "public_label"),
        ({"contact_email": "not-an-email"}, "contact_email"),
        ({"contact_phone": "12"}, "contact_phone"),
        ({"office_postcode": "nowhere"}, "office_postcode"),
        ({"accept_terms": False}, "accept_terms"),
        ({"fees_url": "http://hartley.example/fees"}, "fees_url"),
        ({"fees_url": "https://user:pw@hartley.example"}, "fees_url"),
        ({"cmp_state": "member"}, "cmp_scheme"),
        ({"redress_scheme": "made-up"}, "redress_scheme"),
        ({"redress_number": "x" * 41}, "redress_number"),
    ],
)
async def test_validation(
    change: dict[str, Any],
    field: str,
    client: AsyncClient,
    cognito: FakeCognito,
    migrator_engine: AsyncEngine,
) -> None:
    _, _, h = await _signed_in(client, cognito, migrator_engine)
    r = await client.post("/api/v1/agencies", json=BODY | change, headers=h)
    assert r.status_code == 422, r.text
    assert field in str(r.json())
    assert (await me(client))["memberships"] == []


async def test_the_fourth_agency_is_refused(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    _, _, h = await _signed_in(client, cognito, migrator_engine)
    for n in range(3):
        ok = await client.post("/api/v1/agencies", json=BODY | {"name": f"Agency {n}0"}, headers=h)
        assert ok.status_code == 201
    r = await client.post("/api/v1/agencies", json=BODY, headers=h)
    assert (r.status_code, r.json()["type"]) == (409, "agency-limit")
    assert r.json()["detail"] == (
        "You have already set up 3 agencies with this account. "
        "Contact support if you need another."
    )
    assert len((await me(client))["memberships"]) == 3


async def test_creation_is_rate_limited_and_needs_a_session(
    app: FastAPI, client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    assert (await client.post("/api/v1/agencies", json=BODY)).status_code == 401
    _, _, h = await _signed_in(client, cognito, migrator_engine)
    app.state.settings.rate_limit_agency_create_per_minute = 1
    assert (await client.post("/api/v1/agencies", json=BODY, headers=h)).status_code == 201
    assert (await client.post("/api/v1/agencies", json=BODY, headers=h)).status_code == 429
```

**Confirm** `tests.factories.audit_rows(engine, agency_id)` returns dictionaries with `action` and `target_id`. In `backend/tests/integration/test_cli.py` add a test in the style of the existing `seed-agency` tests that builds settings with `env="dev"`, runs the command's entry point with `seed-agency` arguments and asserts exit code 2, the message `seed-agency is a local development seed: it runs only with PP_ENV=local`, and that no agency was created.

Add to `backend/tests/isolation/test_isolation_matrix.py`, in `OPEN_EXEMPT` (after `("POST", "/api/v1/workspaces"),`): `("POST", "/api/v1/agencies"),` with the comment `# Makes the caller the admin of a new agency (spec 12, D1). Tested in test_agency_signup_api.py.`

- [ ] **Step 2: Run them and see them fail**

Run: `uv run pytest -q tests/unit/test_agency_names.py tests/unit/test_return_to.py tests/integration/test_agency_signup_api.py`
Expected: import errors, then 404 for the route and the return-path failures.

- [ ] **Step 3: Shared helpers**

Create `backend/app/core/db_errors.py`:

```python
"""Reading the fixed refusal words the database functions raise (SQLSTATE P0001)."""

from sqlalchemy.exc import DBAPIError

RAISED = "P0001"
INSUFFICIENT_PRIVILEGE = "42501"


def _message(orig: object) -> str:
    """The driver's message without the "<class ...>: " prefix SQLAlchemy's adapter adds."""
    text = str(orig)
    return text.split(": ", 1)[1] if text.startswith("<class") else text


def raised_word(exc: DBAPIError) -> str | None:
    """The word a function raised with `RAISE EXCEPTION '<word>' USING ERRCODE = 'P0001'`, or
    None for any other database error."""
    orig = exc.orig
    return _message(orig) if getattr(orig, "sqlstate", None) == RAISED else None


def is_insufficient_privilege(exc: DBAPIError) -> bool:
    return getattr(exc.orig, "sqlstate", None) == INSUFFICIENT_PRIVILEGE
```

Create `backend/app/core/account_email.py`:

```python
"""Account emails (spec 12, section 10): fixed text, no names, no free text, sent after the
transaction commits. They ignore notification preferences and are not stored."""

import logging
from collections.abc import Iterable
from dataclasses import dataclass

from app.core.email import Email, EmailSender

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Template:
    subject: str
    body: str  # `{app}` is the app's address


TEMPLATES: dict[str, Template] = {
    "agency.welcome": Template(
        "Your agency is set up on Property Platform",
        "Your agency is ready to use. You can invite your team, add landlords and properties "
        "and create tenancies now. Listings can be published once we have looked at your "
        "agency; we will email you. Sign in: {app}",
    ),
    "access.invite": Template(
        "You have been invited to a workspace on Property Platform",
        "You have been invited to a workspace on Property Platform. Sign in to see who "
        "invited you and accept: {app}/join The invite can be used for 7 days.",
    ),
    "advertising.approved": Template(
        "You can now advertise on Property Platform",
        "Your listings can now be published on Property Platform. Sign in: {app}",
    ),
    "advertising.refused": Template(
        "Your advertising on Property Platform needs attention",
        "We could not switch on advertising for your workspace. Sign in to read why and what "
        "to change: {app}",
    ),
    "workspace.suspended": Template(
        "Your workspace on Property Platform is suspended",
        "Your workspace has been suspended. You can sign in and read your records but cannot "
        "change anything. Sign in to read why: {app}",
    ),
    "workspace.reinstated": Template(
        "Your workspace on Property Platform is working again",
        "Your workspace has been reinstated. Sign in: {app}",
    ),
    "workspace.admin_invited": Template(
        "An admin was invited to your agency",
        "Property Platform support invited a new admin to your agency. Sign in to see who "
        "under People: {app}",
    ),
    "workspace.made_admin": Template(
        "You are now an admin of your agency",
        "Property Platform support has made you an admin of your agency. Sign in: {app}",
    ),
    "operator.granted": Template(
        "You are now a Property Platform operator",
        "You have been given access to the operator console. Sign in: {app}/operator",
    ),
    "operator.revoked": Template(
        "Your operator access has been removed",
        "Your access to the Property Platform operator console has been removed.",
    ),
}


async def send_account_emails(
    sender: EmailSender, type_: str, recipients: Iterable[str], app_base_url: str
) -> tuple[int, int]:
    """Send one message of `type_` to each address; returns (sent, failed). Never raises: the
    action these emails report has already been committed. Erased accounts are skipped."""
    template = TEMPLATES[type_]
    sent = failed = 0
    addresses = dict.fromkeys(r.strip().lower() for r in recipients if r)
    for to in addresses:
        if "@" not in to or to.endswith("@invalid"):
            continue
        try:
            await sender.send(
                Email(
                    to=to,
                    subject=template.subject,
                    text=template.body.format(app=app_base_url),
                    type=type_,
                )
            )
            sent += 1
        except Exception as exc:  # noqa: BLE001 - an email must never undo a committed action
            failed += 1
            log.warning(
                "account email failed",
                extra={"fields": {"type": type_, "error_type": type(exc).__name__}},
            )
    return sent, failed
```

(The "7 days" in `access.invite` is the default of `invite_valid_days`; B-6's test pins the two together.)

Create `backend/app/workspaces/names.py`:

```python
"""Rules for the names a workspace shows (spec 12, D3)."""

import re

PLATFORM_NAME = "Property Platform"
ALLOWED_PUNCTUATION = frozenset(" &'.,()/+-")
LENGTH = "Enter between {minimum} and {maximum} characters"
CHARACTERS = "Use letters, numbers, spaces and & ' . , ( ) / + - only"
FIRST = "Start the name with a letter or a number"
PLATFORM = "A name cannot include the platform's name"


def check_name(value: str, *, minimum: int, maximum: int) -> str:
    """The trimmed name, or ValueError with the message to show under the field."""
    name = value.strip()
    if not minimum <= len(name) <= maximum:
        raise ValueError(LENGTH.format(minimum=minimum, maximum=maximum))
    if any(not (ch.isalnum() or ch in ALLOWED_PUNCTUATION) for ch in name):
        raise ValueError(CHARACTERS)
    if not name[0].isalnum():
        raise ValueError(FIRST)
    if PLATFORM_NAME.lower() in re.sub(r"\s+", " ", name.lower()):
        raise ValueError(PLATFORM)
    return name
```

- [ ] **Step 4: Schemas**

Append to `backend/app/workspaces/schemas.py` (and add the imports `re`, `Literal`, `urlsplit` from `urllib.parse`, `EmailStr`, `Field`, `ValidationInfo`, `field_validator` from `pydantic`, and `from app.properties.schemas import normalise_postcode`, `from app.workspaces.names import check_name`):

```python
RedressScheme = Literal["tpo", "property_redress", "other"]
CmpState = Literal["not_recorded", "member", "no_client_money"]
CmpScheme = Literal[
    "client_money_protect", "money_shield", "propertymark", "rics", "safeagent", "ukala", "other"
]
PHONE = re.compile(r"[0-9+() -]{7,30}")


def _phone(value: str) -> str:
    phone = value.strip()
    if not PHONE.fullmatch(phone) or not 7 <= sum(ch.isdigit() for ch in phone) <= 20:
        raise ValueError("Enter a phone number of 7 to 20 digits")
    return phone


def _postcode(value: str) -> str:
    try:
        return normalise_postcode(value)
    except ValueError as exc:
        raise ValueError("Enter a full UK postcode") from exc


def _fees_url(value: str) -> str:
    url = value.strip()
    if not url:
        return ""
    parts = urlsplit(url)
    if (
        len(url) > 300
        or parts.scheme != "https"
        or "." not in parts.netloc
        or "@" in parts.netloc
        or any(ch.isspace() or ord(ch) < 32 for ch in url)
    ):
        raise ValueError("Enter a link that starts with https://")
    return url


class AgencyDetails(BaseModel):
    """The contact and "as stated" fields, shared by sign-up and settings. Every field is
    optional here; `AgencyIn` makes the contact fields required."""

    model_config = ConfigDict(extra="forbid")
    contact_email: EmailStr | None = None
    contact_phone: str | None = None
    office_address: str | None = Field(None, max_length=200)
    office_postcode: str | None = None
    redress_scheme: RedressScheme | None = None
    redress_number: str | None = Field(None, max_length=40)
    cmp_state: CmpState | None = None
    cmp_scheme: CmpScheme | None = Field(None, validate_default=True)
    cmp_number: str | None = Field(None, max_length=40)
    fees_url: str | None = None

    @field_validator("cmp_scheme")
    @classmethod
    def _scheme_goes_with_state(cls, v: str | None, info: ValidationInfo) -> str | None:
        """A scheme is named exactly when the agency says it is a member of one. `cmp_state`
        is declared first, so it is already in `info.data` (absent when it failed)."""
        state = info.data.get("cmp_state")
        if state == "member" and v is None:
            raise ValueError("Choose a scheme")
        if state != "member" and v is not None:
            raise ValueError("A scheme can only be given with 'We are a member'")
        return v

    @field_validator("contact_phone")
    @classmethod
    def _check_phone(cls, v: str | None) -> str | None:
        return None if v is None else _phone(v)

    @field_validator("office_postcode")
    @classmethod
    def _check_postcode(cls, v: str | None) -> str | None:
        return None if v is None else _postcode(v)

    @field_validator("fees_url")
    @classmethod
    def _check_fees(cls, v: str | None) -> str | None:
        return None if v is None else _fees_url(v)

    @field_validator("office_address", "redress_number", "cmp_number")
    @classmethod
    def _trim(cls, v: str | None) -> str | None:
        return None if v is None else v.strip()


class AgencyIn(AgencyDetails):
    name: str
    public_label: str
    contact_email: EmailStr
    contact_phone: str
    office_postcode: str
    cmp_state: CmpState = "not_recorded"
    accept_terms: bool

    @field_validator("name")
    @classmethod
    def _check_name(cls, v: str) -> str:
        return check_name(v, minimum=2, maximum=120)

    @field_validator("public_label")
    @classmethod
    def _check_label(cls, v: str) -> str:
        return check_name(v, minimum=2, maximum=80)

    @field_validator("accept_terms")
    @classmethod
    def _must_accept(cls, v: bool) -> bool:
        if v is not True:
            raise ValueError("You must agree to the terms to continue")
        return v
```

Each rule is a field validator, so the 422 answer names the field in `errors[].loc` (the handler in `app/core/errors.py` passes pydantic's message through, with its usual "Value error, " prefix, as for every existing validator). `cmp_state` keeps its place before `cmp_scheme` in `AgencyIn` because a field redeclared in a subclass keeps the parent's position; the validation test for `{"cmp_state": "member"}` pins that.

- [ ] **Step 5: Service and route**

Create `backend/app/workspaces/agencies.py`:

```python
"""Agency sign-up (spec 12, D1 to D7): any signed-in person creates an agency and is its
active admin at once. The row is written by the SECURITY DEFINER function `create_agency`."""

import json

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.access.service import audit
from app.auth.deps import UserCtx
from app.core.db import set_db_scope
from app.core.db_errors import raised_word
from app.core.errors import Conflict
from app.workspaces.schemas import AgencyIn
from app.workspaces.service import WorkspaceCreated, _workspace

DETAIL_FIELDS = (
    "contact_phone",
    "office_address",
    "office_postcode",
    "redress_scheme",
    "redress_number",
    "cmp_state",
    "cmp_scheme",
    "cmp_number",
    "fees_url",
)
AGENCY_LIMIT_MESSAGE = (
    "You have already set up 3 agencies with this account. Contact support if you need another."
)


class AgencyLimit(Conflict):
    type_ = "agency-limit"
    title = "You cannot set up another agency"


async def create_agency(ctx: UserCtx, body: AgencyIn, *, terms_version: str) -> WorkspaceCreated:
    """Does not change the session's active membership (the app switches to it next)."""
    details = {field: getattr(body, field) or "" for field in DETAIL_FIELDS}
    details["contact_email"] = str(body.contact_email).lower()
    try:
        async with ctx.db.begin_nested():
            agency_id, membership_id = (
                await ctx.db.execute(
                    text(
                        "SELECT agency_id, membership_id FROM create_agency(:u, :n, :l, "
                        "CAST(:d AS jsonb), :t)"
                    ),
                    {
                        "u": ctx.user_id,
                        "n": body.name,
                        "l": body.public_label,
                        "d": json.dumps(details),
                        "t": terms_version,
                    },
                )
            ).one()
    except DBAPIError as exc:
        if raised_word(exc) == "agency_limit":
            raise AgencyLimit(AGENCY_LIMIT_MESSAGE) from exc
        raise
    await set_db_scope(ctx.db, agency_id=agency_id, user_id=ctx.user_id)
    await audit(
        ctx.db,
        agency_id=agency_id,
        actor_user_id=ctx.user_id,
        action="agency.create",
        outcome="allowed",
        target_type="agency",
        target_id=str(agency_id),
        metadata={"membership_id": str(membership_id)},
    )
    return WorkspaceCreated(await _workspace(ctx.db, agency_id), membership_id)
```

Edit `backend/app/workspaces/router.py`: add the imports (`Request`, `from app.access import repository as access_repo`, `from app.core.account_email import send_account_emails`, `from app.workspaces import agencies`, `AgencyIn`) and append:

```python
agencies_router = APIRouter(prefix="/api/v1/agencies", tags=["workspaces"])


@agencies_router.post(
    "",
    response_model=WorkspaceCreatedOut,
    status_code=201,
    dependencies=[Depends(rate_limit("agency-create", "rate_limit_agency_create_per_minute"))],
)
async def create_agency(
    body: AgencyIn, request: Request, ctx: UserCtx = Depends(require_user)
) -> WorkspaceCreatedOut:
    settings = request.app.state.settings
    created = await agencies.create_agency(ctx, body, terms_version=settings.terms_version)
    founder = await access_repo.get_user(ctx.db, ctx.user_id)
    await ctx.db.commit()
    if founder is not None:
        await send_account_emails(
            request.app.state.email, "agency.welcome", [founder.email], settings.app_base_url
        )
    return WorkspaceCreatedOut(workspace=created.workspace, membership_id=created.membership_id)
```

Edit `backend/app/main.py`: change the import to `from app.workspaces.router import agencies_router, router as workspaces_router` and add `app.include_router(agencies_router)` on the line after `app.include_router(workspaces_router)`.

The second test reads `details` from `GET /workspaces/current`; that field arrives in B-5. Until then mark `test_optional_details_are_stored_and_normalised` with `@pytest.mark.xfail(reason="details arrive in B-5", strict=True)`; B-5 removes the mark.

- [ ] **Step 6: `return_to` and the seed**

Edit `backend/app/auth/router.py`. Find:

```python
RETURN_TO_PATTERN = re.compile(r"/apply/[A-Za-z0-9]{12}")
```

Replace with:

```python
# The only places sign-in may return to (never an open redirect): an apply link, agency
# sign-up and the invite link (spec 12, D6). The app's loginRedirect.ts holds the same list.
RETURN_TO_PATTERN = re.compile(r"/apply/[A-Za-z0-9]{12}|/start-agency|/join")
```

Edit `backend/app/cli.py`: in the branch of `main()` (or `_run`) that handles `seed-agency`, before anything else:

```python
        if settings.env != "local":
            print(
                "seed-agency is a local development seed: it runs only with PP_ENV=local",
                file=sys.stderr,
            )
            raise SystemExit(2)
```

and change the command's help text to "Local development only: create an agency and its first admin". **Confirm** where the settings object is available in that branch and that `sys` is imported.

- [ ] **Step 7: Run the tests**

Run: `uv run pytest -q tests/unit/test_agency_names.py tests/unit/test_return_to.py tests/integration/test_agency_signup_api.py tests/integration/test_cli.py tests/integration/test_workspaces_api.py tests/isolation/test_isolation_matrix.py -k "not lettings_records"`
Expected: all pass (one strict xfail). Then the backend gate.

- [ ] **Step 8: Commit**

```bash
git add backend/app/core/db_errors.py backend/app/core/account_email.py backend/app/workspaces backend/app/main.py backend/app/auth/router.py backend/app/cli.py backend/tests
git commit -m "feat(agencies): self-service agency sign-up with the creator as admin" --trailer "Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>"
```

---

### Task B-5: Workspace settings, the review request and the Get started checklist

**Files:**

- Modify: `backend/app/workspaces/schemas.py`
- Modify: `backend/app/workspaces/repository.py`
- Modify: `backend/app/workspaces/service.py`
- Create: `backend/app/workspaces/getting_started.py`
- Modify: `backend/app/workspaces/router.py`
- Modify: `backend/tests/isolation/test_isolation_matrix.py`
- Modify: `backend/tests/integration/test_agency_signup_api.py` (remove the xfail mark)
- Create: `backend/tests/integration/test_workspace_settings_api.py`
- Create: `backend/tests/integration/test_getting_started_api.py`

**Interfaces:**

- Consumes: `AgencyDetails`, `check_name` (B-4); `request_advertising_review()` and the column grants (B-1); `raised_word` (B-4).
- Produces: `WorkspaceDetailsOut`; `WorkspaceOut.status`, `advertising_status`, `details`; `WorkspaceUpdate` with the detail fields; `GettingStartedOut`; `workspaces.service.update_current_workspace(ctx, body)`, `request_review(ctx)`; `workspaces.getting_started.getting_started(ctx)`, `dismiss(ctx)`; routes `POST /api/v1/workspaces/current/advertising-review`, `GET /api/v1/workspaces/current/getting-started`, `POST /api/v1/workspaces/current/getting-started/dismiss`.

- [ ] **Step 1: Write the failing tests**

Create `backend/tests/integration/test_workspace_settings_api.py`:

```python
"""Spec 12, D11 and D29: the workspace's own details and the review request."""

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import login_with_role
from tests.factories import audit_rows, set_workspace_state
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito

pytestmark = pytest.mark.integration
URL = "/api/v1/workspaces/current"
DETAILS: dict[str, Any] = {
    "contact_email": "Office@Hartley.example",
    "contact_phone": "0113 496 0000",
    "office_address": "12 Park Row, Leeds",
    "office_postcode": "ls1 5hd",
    "redress_scheme": "property_redress",
    "redress_number": "PRS012345",
    "cmp_state": "member",
    "cmp_scheme": "safeagent",
    "cmp_number": "A1234",
    "fees_url": "https://hartley.example/fees",
}


async def _as(
    role: str, client: AsyncClient, cognito: FakeCognito, idp: FakeIdentityProvider, engine: AsyncEngine
) -> tuple[dict[str, Any], dict[str, str]]:
    who = await login_with_role(client, cognito, idp, engine, role)
    return who, {"X-CSRF-Token": who["csrf"]}


async def test_an_admin_reads_and_edits_the_agency_details(
    client: AsyncClient, cognito: FakeCognito, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    who, h = await _as("agency_admin", client, cognito, idp, migrator_engine)
    before = (await client.get(URL)).json()
    assert (before["status"], before["advertising_status"]) == ("active", "approved")
    assert before["details"]["cmp_state"] == "not_recorded"
    r = await client.patch(URL, json=DETAILS, headers=h)
    assert r.status_code == 200, r.text
    details = r.json()["details"]
    assert details["contact_email"] == "office@hartley.example"
    assert details["office_postcode"] == "LS1 5HD"
    assert (details["cmp_state"], details["cmp_scheme"]) == ("member", "safeagent")
    assert r.json()["advertising_status"] == "approved"  # details never need a new look
    # "We do not hold client money" clears the scheme with it.
    r = await client.patch(URL, json={"cmp_state": "no_client_money"}, headers=h)
    assert (r.json()["details"]["cmp_state"], r.json()["details"]["cmp_scheme"]) == (
        "no_client_money",
        None,
    )
    changed = [a for a in await audit_rows(migrator_engine, who["agency"]) if a["action"] == "workspace.update"]
    assert sorted(changed[0]["metadata"]["fields"]) == sorted(DETAILS)
    assert "hartley" not in str(changed).lower()  # field names only


@pytest.mark.parametrize("role", ["agency_staff", "landlord", "tenant"])
async def test_other_roles_see_no_details_and_cannot_edit(
    role: str,
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    _, h = await _as(role, client, cognito, idp, migrator_engine)
    current = (await client.get(URL)).json()
    assert current["details"] is None and current["status"] == "active"
    assert (await client.patch(URL, json={"contact_phone": "0113 496 0000"}, headers=h)).status_code == 403
    assert (await client.post(f"{URL}/advertising-review", headers=h)).status_code == 403
    assert (await client.get(f"{URL}/getting-started")).status_code == 403


async def test_a_new_name_on_listings_waits_for_review(
    client: AsyncClient, cognito: FakeCognito, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    _, h = await _as("agency_admin", client, cognito, idp, migrator_engine)
    label = (await client.get(URL)).json()["public_label"]
    same = await client.patch(URL, json={"public_label": label}, headers=h)
    assert same.json()["advertising_status"] == "approved"
    renamed = await client.patch(URL, json={"public_label": "Hartley Homes"}, headers=h)
    assert renamed.json()["advertising_status"] == "waiting"


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"name": "Property Platform Help"}, "name"),
        ({"public_label": "<b>Lets</b>"}, "public_label"),
        ({"cmp_state": "member"}, "cmp_scheme"),
        ({"cmp_scheme": "rics"}, "cmp_scheme"),
        ({"fees_url": "javascript:alert(1)"}, "fees_url"),
        ({"contact_email": None}, "contact_email"),
        ({}, "body"),
        ({"status": "active"}, "status"),
        ({"advertising_status": "approved"}, "advertising_status"),
    ],
)
async def test_validation(
    body: dict[str, Any],
    field: str,
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    _, h = await _as("agency_admin", client, cognito, idp, migrator_engine)
    r = await client.patch(URL, json=body, headers=h)
    assert r.status_code == 422, r.text
    assert field in str(r.json()["errors"])


async def test_an_owner_edits_names_only(
    client: AsyncClient, cognito: FakeCognito, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    _, h = await _as("owner_landlord", client, cognito, idp, migrator_engine)
    r = await client.patch(URL, json={"contact_phone": "0113 496 0000"}, headers=h)
    assert (r.status_code, r.json()["detail"]) == (
        400,
        "Only an agency has contact and scheme details",
    )
    custom = await client.patch(URL, json={"public_label": "Rivergate Homes"}, headers=h)
    assert custom.json()["advertising_status"] == "waiting"
    back = await client.patch(URL, json={"public_label": "Private landlord"}, headers=h)
    assert back.json()["advertising_status"] == "approved"


async def test_asking_for_another_review(
    client: AsyncClient, cognito: FakeCognito, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    who, h = await _as("agency_admin", client, cognito, idp, migrator_engine)
    r = await client.post(f"{URL}/advertising-review", headers=h)
    assert (r.status_code, r.json()["detail"]) == (
        409,
        "Your agency is not waiting on a decision you can ask about.",
    )
    await set_workspace_state(migrator_engine, who["agency"], advertising_status="refused")
    r = await client.post(f"{URL}/advertising-review", headers=h)
    assert r.status_code == 200, r.text
    assert (r.json()["advertising_status"], r.json()["details"]["advertising_note"]) == ("waiting", "")
    actions = [a["action"] for a in await audit_rows(migrator_engine, who["agency"])]
    assert "workspace.review_request" in actions
```

Create `backend/tests/integration/test_getting_started_api.py`:

```python
"""Spec 12, D15: every step is ticked from real data."""

from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import login_with_role
from tests.factories import (
    create_listing,
    create_membership,
    create_property,
    create_tenancy,
    create_user,
)
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito

pytestmark = pytest.mark.integration
URL = "/api/v1/workspaces/current/getting-started"


async def _steps(client: AsyncClient) -> dict[str, bool]:
    body = (await client.get(URL)).json()
    return {s["key"]: s["done"] for s in body["steps"]}


async def test_an_agency_ticks_each_step_from_its_records(
    client: AsyncClient, cognito: FakeCognito, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    who = await login_with_role(client, cognito, idp, migrator_engine, "agency_admin")
    agency: UUID = who["agency"]
    h = {"X-CSRF-Token": who["csrf"]}
    assert await _steps(client) == dict.fromkeys(
        ["details", "team", "landlord", "property", "tenancy", "listing"], False
    )
    await create_membership(migrator_engine, agency, await create_user(migrator_engine), "agency_staff", status="pending")
    await create_membership(migrator_engine, agency, await create_user(migrator_engine), "landlord")
    prop = await create_property(migrator_engine, agency)
    assert await _steps(client) == {
        "details": False, "team": True, "landlord": True, "property": True,
        "tenancy": False, "listing": False,
    }
    await create_tenancy(migrator_engine, agency, prop, status="active")
    await create_listing(migrator_engine, agency, prop, status="published")
    async with migrator_engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE agencies SET contact_email = 'o@example.test', contact_phone = '01134960000', "
                "office_postcode = 'LS1 5HD', redress_scheme = 'tpo', "
                "cmp_state = 'no_client_money', fees_url = 'https://example.test/fees' WHERE id = :a"
            ),
            {"a": agency},
        )
    assert all((await _steps(client)).values())
    assert (await client.get(URL)).json()["dismissed"] is False
    assert (await client.post(f"{URL}/dismiss", headers=h)).status_code == 204
    after = (await client.get(URL)).json()
    assert after["dismissed"] is True and len(after["steps"]) == 6


async def test_an_owner_gets_the_three_steps_that_apply(
    client: AsyncClient, cognito: FakeCognito, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    await login_with_role(client, cognito, idp, migrator_engine, "owner_landlord")
    assert list(await _steps(client)) == ["property", "tenancy", "listing"]
```

`login_with_role(..., "owner_landlord")` opens a new self-managed workspace for a new person. **Confirm** that `audit_rows` returns `metadata` decoded (a dict); if it returns text, decode it in these tests.

In `backend/tests/integration/test_agency_signup_api.py` remove the `xfail` mark from `test_optional_details_are_stored_and_normalised`.

- [ ] **Step 2: Run them and see them fail**

Run: `uv run pytest -q tests/integration/test_workspace_settings_api.py tests/integration/test_getting_started_api.py`
Expected: `KeyError: 'status'` / `'details'`, 404 for the new routes, 422 for the detail fields (`extra="forbid"`).

- [ ] **Step 3: Schemas**

Edit `backend/app/workspaces/schemas.py`. `AgencyDetails` (added in B-4) must be defined above `WorkspaceUpdate`: move the block B-4 appended (from `RedressScheme = ...` to the end of `AgencyIn`) to just below the `PublicLabel` line. Then replace the whole `WorkspaceUpdate` and `WorkspaceOut` classes with:

```python
# Fields that may be sent as null: null clears the scheme.
CLEARABLE = frozenset({"redress_scheme", "cmp_scheme"})


class WorkspaceUpdate(AgencyDetails):
    """Only the fields sent are changed; at least one. The contact and scheme fields are for
    agencies only (the service refuses them for a self-managed workspace)."""

    name: str | None = None
    public_label: str | None = None

    @field_validator("name")
    @classmethod
    def _check_name(cls, v: str | None) -> str | None:
        return None if v is None else check_name(v, minimum=2, maximum=120)

    @field_validator("public_label")
    @classmethod
    def _check_label(cls, v: str | None) -> str | None:
        return None if v is None else check_name(v, minimum=2, maximum=80)

    @model_validator(mode="after")
    def _at_least_one(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("Send at least one field to change")
        nulled = [f for f in self.model_fields_set - CLEARABLE if getattr(self, f) is None]
        if nulled:
            raise ValueError(f"These fields cannot be empty: {', '.join(sorted(nulled))}")
        if "cmp_scheme" in self.model_fields_set and "cmp_state" not in self.model_fields_set:
            raise ValueError("Send cmp_state together with cmp_scheme")
        return self


class WorkspaceDetailsOut(BaseModel):
    """Seen only by people who manage the workspace (`workspace.manage`)."""

    advertising_note: str
    suspension_note: str
    contact_email: str
    contact_phone: str
    office_address: str
    office_postcode: str
    redress_scheme: str | None
    redress_number: str
    cmp_state: str
    cmp_scheme: str | None
    cmp_number: str
    fees_url: str
    terms_accepted_at: datetime | None


class WorkspaceOut(BaseModel):
    id: UUID
    name: str
    kind: AgencyKind
    public_label: str
    status: str = "active"  # "active" | "suspended"
    advertising_status: str = "approved"  # "waiting" | "approved" | "refused"
    details: WorkspaceDetailsOut | None = None


class GettingStartedStep(BaseModel):
    key: str
    done: bool


class GettingStartedOut(BaseModel):
    dismissed: bool
    steps: list[GettingStartedStep]
```

(add `from datetime import datetime`). The name rules of D3 now apply to every rename in both kinds of workspace; the default names pass. If an existing workspace test renames to a one-character name or to one with other punctuation, change the name in that test. The three model-level messages are reported with `loc` `["body"]`; the two validation cases `({"contact_email": None}, "contact_email")` and `({"cmp_scheme": "rics"}, "cmp_scheme")` pass because the field name is in the message (the second is refused earlier, by the field validator).

- [ ] **Step 4: Repository and service**

Edit `backend/app/workspaces/repository.py`: add `RowMapping` to the `sqlalchemy` import and append:

```python
async def get_agency_row(db: AsyncSession, agency_id: UUID) -> RowMapping | None:
    """Every column of the workspace as plain values (not the mapped object), so a read after
    an update also sees what the triggers changed."""
    return (
        (await db.execute(select(Agency.__table__).where(Agency.id == agency_id)))
        .mappings()
        .one_or_none()
    )


async def request_review(db: AsyncSession, agency_id: UUID) -> None:
    """Raises DBAPIError (P0001 'not_refused') unless advertising is refused."""
    await db.execute(text("SELECT request_advertising_review(:a)"), {"a": agency_id})
```

Change the docstring of `update_workspace` to: `"""Row-level security lets app_user update only its own scoped workspace, and the column grants only its names, contact and scheme details and the checklist date."""`.

Edit `backend/app/workspaces/service.py`. Replace the functions `_workspace`, `get_current_workspace` and `update_current_workspace` with:

```python
DETAIL_FIELDS = tuple(WorkspaceDetailsOut.model_fields)
NAME_FIELDS = frozenset({"name", "public_label"})
AGENCY_ONLY_MESSAGE = "Only an agency has contact and scheme details"
NOT_REFUSED_MESSAGE = "Your agency is not waiting on a decision you can ask about."


async def _workspace(
    db: AsyncSession, agency_id: UUID, role_key: str | None = None, *, details: bool = False
) -> WorkspaceOut:
    row = await repo.get_agency_row(db, agency_id)
    if row is None:  # pragma: no cover - the caller's own scoped agency is always visible
        raise NotFound("workspace not found")
    private = (
        row["kind"] == "self_managed"
        and role_key is not None
        and role_key not in NAME_VISIBLE_ROLES
    )
    return WorkspaceOut(
        id=row["id"],
        name=row["public_label"] if private else row["name"],
        kind=row["kind"],
        public_label=row["public_label"],
        status=row["status"],
        advertising_status=row["advertising_status"],
        details=WorkspaceDetailsOut(**{f: row[f] for f in DETAIL_FIELDS}) if details else None,
    )


async def get_current_workspace(ctx: Ctx) -> WorkspaceOut:
    return await _workspace(
        ctx.db, ctx.agency_id, ctx.role_key, details=ctx.has("workspace.manage")
    )


async def update_current_workspace(ctx: Ctx, body: WorkspaceUpdate) -> WorkspaceOut:
    """`WorkspaceUpdate` guarantees at least one field. A changed name on listings sends the
    workspace back to review: the trigger `agencies_label_review` does that, not this code."""
    values = body.model_dump(exclude_unset=True)
    if ctx.agency_kind != "agency" and values.keys() - NAME_FIELDS:
        raise BadRequest(AGENCY_ONLY_MESSAGE)
    if "contact_email" in values:
        values["contact_email"] = str(values["contact_email"]).lower()
    if "cmp_state" in values:  # the pair is always written together (constraint agencies_cmp_scheme)
        values.setdefault("cmp_scheme", None)
    await repo.update_workspace(ctx.db, ctx.agency_id, values)
    if "public_label" in values:  # the advertiser label of every marketplace listing
        await sync_agency_listings(ctx.db, ctx.agency_id)
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action="workspace.update",
        outcome="allowed",
        target_type="agency",
        target_id=str(ctx.agency_id),
        metadata={"fields": sorted(values)},
    )
    return await _workspace(ctx.db, ctx.agency_id, details=True)


async def request_review(ctx: Ctx) -> WorkspaceOut:
    """Refused back to waiting, so an operator looks again (spec 12, section 5.2)."""
    try:
        async with ctx.db.begin_nested():
            await repo.request_review(ctx.db, ctx.agency_id)
    except DBAPIError as exc:
        if raised_word(exc) == "not_refused":
            raise Conflict(NOT_REFUSED_MESSAGE) from exc
        raise
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action="workspace.review_request",
        outcome="allowed",
        target_type="agency",
        target_id=str(ctx.agency_id),
    )
    return await _workspace(ctx.db, ctx.agency_id, details=True)
```

Imports to add: `BadRequest` from `app.core.errors`, `raised_word` from `app.core.db_errors`, `WorkspaceDetailsOut` and `WorkspaceUpdate` from `app.workspaces.schemas`. Replace the body of `_is_workspace_exists` with `return raised_word(exc) == WORKSPACE_EXISTS_MESSAGE` and delete the local `_message` and `WORKSPACE_EXISTS_SQLSTATE` (the helper of B-4 holds them now).

A member whose `cmp_state` is `member` and who sends only `cmp_number` or only `redress_number` changes nothing else; a member who sends `cmp_state: "member"` without a scheme was refused by the schema; so the constraint cannot be reached from the API.

Create `backend/app/workspaces/getting_started.py`:

```python
"""The Get started checklist (spec 12, D15). Every step is read from the workspace's own
records in the caller's scope; nothing is stored except the date the card was dismissed."""

from sqlalchemy import text, update

from app.access.models import Agency
from app.auth.deps import Ctx
from app.workspaces import repository as repo
from app.workspaces.schemas import GettingStartedOut, GettingStartedStep

AGENCY_STEPS = ("details", "team", "landlord", "property", "tenancy", "listing")
OWNER_STEPS = ("property", "tenancy", "listing")
CHECKS = {
    "team": (
        "SELECT count(DISTINCT m.user_id) >= 2 FROM memberships m "
        "JOIN roles r ON r.id = m.role_id WHERE m.agency_id = :a AND m.status <> 'removed' "
        "AND r.key IN ('agency_admin', 'agency_staff')"
    ),
    "landlord": (
        "SELECT EXISTS (SELECT 1 FROM memberships m JOIN roles r ON r.id = m.role_id "
        "WHERE m.agency_id = :a AND m.status <> 'removed' AND r.key = 'landlord')"
    ),
    "property": "SELECT EXISTS (SELECT 1 FROM properties WHERE agency_id = :a)",
    "tenancy": (
        "SELECT EXISTS (SELECT 1 FROM tenancies WHERE agency_id = :a "
        "AND (activated_at IS NOT NULL OR status = 'active'))"
    ),
    "listing": (
        "SELECT EXISTS (SELECT 1 FROM listings WHERE agency_id = :a "
        "AND published_at IS NOT NULL)"
    ),
}


def _details_done(row: object) -> bool:
    get = row.__getitem__  # type: ignore[attr-defined]
    return bool(
        get("contact_email")
        and get("contact_phone")
        and get("office_postcode")
        and get("redress_scheme")
        and get("cmp_state") != "not_recorded"
        and get("fees_url")
    )


async def getting_started(ctx: Ctx) -> GettingStartedOut:
    row = await repo.get_agency_row(ctx.db, ctx.agency_id)
    if row is None:  # pragma: no cover - the caller's own scoped agency is always visible
        raise RuntimeError("workspace not visible")
    steps = []
    for key in AGENCY_STEPS if ctx.agency_kind == "agency" else OWNER_STEPS:
        if key == "details":
            done = _details_done(row)
        else:
            done = bool((await ctx.db.execute(text(CHECKS[key]), {"a": ctx.agency_id})).scalar())
        steps.append(GettingStartedStep(key=key, done=done))
    return GettingStartedOut(dismissed=row["checklist_dismissed_at"] is not None, steps=steps)


async def dismiss(ctx: Ctx) -> None:
    """Hides the Home card for everyone who manages this workspace; the page stays."""
    await ctx.db.execute(
        update(Agency)
        .where(Agency.id == ctx.agency_id, Agency.checklist_dismissed_at.is_(None))
        .values(checklist_dismissed_at=text("now()"))
    )
```

(If the type checker objects to `_details_done`, type the parameter as `RowMapping`.)

- [ ] **Step 5: Routes**

Edit `backend/app/workspaces/router.py`. Replace the `update_current_workspace` route with:

```python
@router.patch("/current", response_model=WorkspaceOut)
async def update_current_workspace(
    body: WorkspaceUpdate, ctx: Ctx = Depends(require("workspace.manage"))
) -> WorkspaceOut:
    out = await service.update_current_workspace(ctx, body)
    await ctx.db.commit()
    return out


@router.post("/current/advertising-review", response_model=WorkspaceOut)
async def request_advertising_review(
    ctx: Ctx = Depends(require("workspace.manage")),
) -> WorkspaceOut:
    out = await service.request_review(ctx)
    await ctx.db.commit()
    return out


@router.get("/current/getting-started", response_model=GettingStartedOut)
async def get_getting_started(
    ctx: Ctx = Depends(require("workspace.manage")),
) -> GettingStartedOut:
    return await getting_started.getting_started(ctx)


@router.post("/current/getting-started/dismiss", status_code=204, response_class=Response)
async def dismiss_getting_started(ctx: Ctx = Depends(require("workspace.manage"))) -> Response:
    await getting_started.dismiss(ctx)
    await ctx.db.commit()
    return Response(status_code=204)
```

(imports: `Response` from `fastapi`, `getting_started` from `app.workspaces`, `GettingStartedOut` from the schemas). In `backend/tests/isolation/test_isolation_matrix.py` classify the three new routes in the same set that holds `("PATCH", "/api/v1/workspaces/current")` (the workspace's own row, no record id to probe); B-10 adds the role checks for them.

- [ ] **Step 6: Run the tests**

Run: `uv run pytest -q tests/integration/test_workspace_settings_api.py tests/integration/test_getting_started_api.py tests/integration/test_workspaces_api.py tests/integration/test_agency_signup_api.py tests/isolation/test_isolation_matrix.py -k "not lettings_records"`
Expected: all pass. Then the backend gate.

- [ ] **Step 7: Commit**

```bash
git add backend/app/workspaces backend/tests
git commit -m "feat(workspaces): agency settings, review request and the Get started checklist" --trailer "Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>"
```

---

### Task B-6: Invites: delivery paths, expiry, Accept, the gap, the daily cap, adding without an invite

Every invite in the product passes through `access.service.invite_member` (the members route, the property form's landlord and tenancy activation). This task changes that one function and its two neighbours.

**Files:**

- Create: `backend/app/access/invites.py`
- Modify: `backend/app/access/repository.py`
- Modify: `backend/app/access/service.py`
- Modify: `backend/app/access/schemas.py`
- Modify: `backend/app/access/router.py`
- Modify: `backend/app/auth/idp.py`
- Modify: `backend/app/auth/deps.py`
- Modify: `backend/app/auth/service.py`, `backend/app/auth/schemas.py`, `backend/app/auth/router.py`
- Modify: `backend/app/properties/router.py`, `backend/app/tenancies/router.py`
- Modify: `backend/tests/fakes.py`
- Modify: `backend/tests/isolation/test_isolation_matrix.py`
- Create: `backend/tests/unit/test_invite_state.py`
- Create: `backend/tests/integration/test_invites.py`

**Interfaces:**

- Consumes: `memberships.invite_sent_at`, `users.last_login_at` (B-1); `send_account_emails` (B-4); `MembershipRow.invite_sent_at` (B-3); settings `invite_valid_days`, `invite_daily_cap`, `invite_resend_gap_minutes`.
- Produces: `app.access.invites`: `InviteRules`, `invite_state(status, invite_sent_at, *, now, valid_days) -> str`, `invite_expires_at(status, invite_sent_at, valid_days)`, `check_daily_cap(db, agency_id, cap)`, `queue_invite_email(db, email)`, `send_queued_invite_emails(db, sender, app_base_url)`, `TEAM_ROLES`, `PEOPLE_ROLES`, `require_row_permission(ctx, role_key, team_permission)`, messages `DAILY_CAP_MESSAGE`, `ON_TEAM_MESSAGE`, `too_soon_message(minutes)`.
- Produces: `Ctx.invite_rules`; `access.service.resolve_invitee(db, idp, *, email, full_name, send) -> ResolvedInvitee` and `IdentityMismatch` (B-9 reuses them); `invite_member(..., send_invite=True)`; `resend_invite` with the gap and both delivery paths; `access.service.activate_invites(session, user_id, *, valid_days)`; `IdentityProvider.create_user(email, full_name, *, send_invite=True)`; `MemberOut.state`, `invited_at`, `invite_expires_at`; `InviteIn.send_invite`; `MeOut.pending_invites`; route `POST /api/v1/auth/me/invites/accept`.

- [ ] **Step 1: Write the failing tests**

Edit `backend/tests/fakes.py`, class `FakeIdentityProvider`: in `__init__` add `self.invites_suppressed: list[str] = []` and `self.resend_unsupported: set[str] = set()  # emails whose identity has set its own password`. Replace `create_user` and `resend_invite` with:

```python
    async def create_user(
        self, email: str, full_name: str, *, send_invite: bool = True
    ) -> CreatedUser:
        key = email.lower()
        if key in self.users:
            stored, verified = self.existing_attrs.get(key, (key, True))
            return CreatedUser(
                sub=self.users[key], existed=True, email=stored, email_verified=verified
            )
        self.users[key] = f"sub-{uuid.uuid4()}"
        if not send_invite:
            self.invites_suppressed.append(key)
        return CreatedUser(sub=self.users[key], existed=False)

    async def resend_invite(self, email: str) -> None:
        if email.lower() in self.resend_unsupported:
            raise ClientError(
                {"Error": {"Code": "UnsupportedUserStateException", "Message": "fake"}},
                "AdminCreateUser",
            )
        self.invites_resent.append(email.lower())
```

Create `backend/tests/unit/test_invite_state.py`:

```python
from datetime import UTC, datetime, timedelta

import pytest

from app.access.invites import invite_expires_at, invite_state, too_soon_message
from app.core.account_email import TEMPLATES
from app.core.config import Settings

NOW = datetime(2027, 3, 10, 12, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("status", "sent_days_ago", "expected"),
    [
        ("pending", None, "not_invited"),
        ("pending", 0, "invited"),
        ("pending", 6.99, "invited"),
        ("pending", 7, "invite_expired"),
        ("pending", 30, "invite_expired"),
        ("active", 30, "active"),
        ("active", None, "active"),
        ("removed", 1, "removed"),
    ],
)
def test_states(status: str, sent_days_ago: float | None, expected: str) -> None:
    sent = None if sent_days_ago is None else NOW - timedelta(days=sent_days_ago)
    assert invite_state(status, sent, now=NOW, valid_days=7) == expected


def test_expiry_is_only_for_pending_invites() -> None:
    sent = NOW - timedelta(days=2)
    assert invite_expires_at("pending", sent, 7) == sent + timedelta(days=7)
    assert invite_expires_at("pending", None, 7) is None
    assert invite_expires_at("active", sent, 7) is None


def test_the_fixed_texts_agree_with_the_default_settings() -> None:
    """The invite email and the refusal say "7 days" and "10 minutes": the defaults."""
    fields = Settings.model_fields
    assert f"{fields['invite_valid_days'].default} days" in TEMPLATES["access.invite"].body
    assert too_soon_message(fields["invite_resend_gap_minutes"].default) == (
        "An invite was sent to this person in the last 10 minutes."
    )
```

Create `backend/tests/integration/test_invites.py`:

```python
"""Spec 12, D18 to D24 and D27: how an invite is delivered, how long it lasts, who may send
one and how it is accepted."""

import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.access.invites import DAILY_CAP_MESSAGE, ON_TEAM_MESSAGE
from tests.auth_helpers import login_as, login_with_role, me
from tests.factories import (
    audit_rows,
    create_agency,
    create_membership,
    create_user,
    set_invite_sent,
    set_last_login,
)
from tests.fakes import FakeEmailSender, FakeIdentityProvider
from tests.oidc_fakes import FakeCognito

pytestmark = pytest.mark.integration
APP = Path(__file__).resolve().parents[2] / "app"


def _email() -> str:
    return f"person-{uuid.uuid4().hex[:10]}@example.test"


def _invite(email: str, role: str = "landlord", **extra: Any) -> dict[str, Any]:
    return {"email": email, "full_name": "Pat Example", "role": role} | extra


async def _admin(
    client: AsyncClient, cognito: FakeCognito, idp: FakeIdentityProvider, engine: AsyncEngine
) -> tuple[dict[str, Any], dict[str, str]]:
    who = await login_with_role(client, cognito, idp, engine, "agency_admin")
    return who, {"X-CSRF-Token": who["csrf"]}


async def _row(engine: AsyncEngine, agency: UUID, membership: str) -> dict[str, Any]:
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        row = (
            await conn.execute(
                text("SELECT status, invite_sent_at FROM memberships WHERE id = :m"),
                {"m": membership},
            )
        ).mappings().one()
        return dict(row)


async def test_a_person_who_has_signed_in_gets_the_platform_email_and_no_provider_call(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    outbox: FakeEmailSender,
    migrator_engine: AsyncEngine,
) -> None:
    who, h = await _admin(client, cognito, idp, migrator_engine)
    email = _email()
    known = await create_user(migrator_engine, email=email)
    await set_last_login(migrator_engine, known)
    calls_before = dict(idp.users)
    r = await client.post("/api/v1/members/invite", json=_invite(email, "agency_staff"), headers=h)
    assert r.status_code == 201, r.text
    assert (r.json()["state"], r.json()["user_id"]) == ("invited", str(known))
    assert r.json()["invite_expires_at"] is not None
    assert idp.users == calls_before and idp.invites_resent == []
    [sent] = outbox.of_type("access.invite")
    assert sent.to == email
    # The email names nobody and no workspace (spec D20).
    assert "Pat" not in sent.text and "Agency" not in sent.text and "/join" in sent.text
    invited = [a for a in await audit_rows(migrator_engine, who["agency"]) if a["action"] == "member.invite"]
    assert invited[0]["metadata"]["sent"] is True
    assert email not in str(invited)


async def test_a_new_person_gets_the_provider_email(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    outbox: FakeEmailSender,
    migrator_engine: AsyncEngine,
) -> None:
    _, h = await _admin(client, cognito, idp, migrator_engine)
    email = _email()
    r = await client.post("/api/v1/members/invite", json=_invite(email), headers=h)
    assert (r.status_code, r.json()["state"]) == (201, "invited")
    assert email in idp.users and idp.invites_suppressed == []
    assert outbox.of_type("access.invite") == []


async def test_an_identity_that_never_signed_in_here_is_sent_to_again(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    outbox: FakeEmailSender,
    migrator_engine: AsyncEngine,
) -> None:
    """Invited by another workspace and never signed in: the provider sends a new temporary
    password. Registered by themselves but never opened the app: the platform's email."""
    _, h = await _admin(client, cognito, idp, migrator_engine)
    waiting, registered = _email(), _email()
    idp.users[waiting] = f"sub-{uuid.uuid4()}"
    idp.users[registered] = f"sub-{uuid.uuid4()}"
    idp.resend_unsupported.add(registered)
    for email in (waiting, registered):
        r = await client.post("/api/v1/members/invite", json=_invite(email), headers=h)
        assert (r.status_code, r.json()["state"]) == (201, "invited")
    assert idp.invites_resent == [waiting]
    assert [e.to for e in outbox.of_type("access.invite")] == [registered]


async def test_a_landlord_can_be_added_without_an_invite(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    outbox: FakeEmailSender,
    migrator_engine: AsyncEngine,
) -> None:
    who, h = await _admin(client, cognito, idp, migrator_engine)
    email = _email()
    r = await client.post(
        "/api/v1/members/invite", json=_invite(email, send_invite=False), headers=h
    )
    assert (r.status_code, r.json()["state"]) == (201, "not_invited")
    assert r.json()["invited_at"] is None
    assert idp.invites_suppressed == [email] and outbox.sent == []
    membership = r.json()["membership_id"]
    # "Send invite" is the resend action; there is no wait after "not invited".
    sent = await client.post(f"/api/v1/members/{membership}/resend-invite", headers=h)
    assert sent.status_code == 204
    assert idp.invites_resent == [email]
    assert (await _row(migrator_engine, who["agency"], membership))["invite_sent_at"] is not None
    refused = await client.post(
        "/api/v1/members/invite", json=_invite(_email(), "agency_staff", send_invite=False), headers=h
    )
    assert refused.status_code == 422
    assert "Only a landlord can be added without an invite" in refused.text


async def test_sign_in_activates_only_invites_that_have_not_expired(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    agency_live, agency_old, agency_never = [await create_agency(migrator_engine) for _ in range(3)]
    sub, email = f"sub-{uuid.uuid4()}", _email()
    user = await create_user(migrator_engine, sub=sub, email=email)
    live = await create_membership(migrator_engine, agency_live, user, "landlord", status="pending")
    old = await create_membership(migrator_engine, agency_old, user, "landlord", status="pending")
    never = await create_membership(migrator_engine, agency_never, user, "landlord", status="pending")
    await set_invite_sent(migrator_engine, agency_old, old, datetime.now(UTC) - timedelta(days=8))
    await set_invite_sent(migrator_engine, agency_never, never, None)
    assert (await login_as(client, cognito, sub=sub, email=email)).status_code == 302
    body = await me(client)
    assert [m["id"] for m in body["memberships"]] == [str(live)]
    assert body["pending_invites"] == []  # expired and not-invited rows are not offered


async def test_a_signed_in_person_accepts_without_signing_in_again(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    who = await login_with_role(client, cognito, idp, migrator_engine, "tenant")
    h = {"X-CSRF-Token": who["csrf"]}
    other = await create_agency(migrator_engine, "Second Lettings")
    pending = await create_membership(migrator_engine, other, who["user"], "landlord", status="pending")
    [invite] = (await me(client))["pending_invites"]
    assert (invite["membership_id"], invite["agency_name"], invite["role"]) == (
        str(pending),
        "Second Lettings",
        "landlord",
    )
    assert (await client.post("/api/v1/auth/me/invites/accept", headers=h)).status_code == 204
    after = await me(client)
    assert str(pending) in [m["id"] for m in after["memberships"]]
    assert after["pending_invites"] == []
    assert [n["id"] for n in after["new_memberships"]] == [str(pending)]
    activated = [a for a in await audit_rows(migrator_engine, other) if a["action"] == "membership.activate"]
    assert [a["target_id"] for a in activated] == [str(pending)]
    # Pressing it again changes nothing.
    assert (await client.post("/api/v1/auth/me/invites/accept", headers=h)).status_code == 204
    assert (await client.post("/api/v1/auth/me/invites/accept")).status_code == 403  # no CSRF token


async def test_resend_replaces_the_invite_and_waits_ten_minutes(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    outbox: FakeEmailSender,
    migrator_engine: AsyncEngine,
) -> None:
    who, h = await _admin(client, cognito, idp, migrator_engine)
    email = _email()
    membership = (
        await client.post("/api/v1/members/invite", json=_invite(email), headers=h)
    ).json()["membership_id"]
    url = f"/api/v1/members/{membership}/resend-invite"
    soon = await client.post(url, headers=h)
    assert (soon.status_code, soon.json()["detail"]) == (
        409,
        "An invite was sent to this person in the last 10 minutes.",
    )
    await set_invite_sent(
        migrator_engine, who["agency"], UUID(membership), datetime.now(UTC) - timedelta(days=9)
    )
    members = (await client.get("/api/v1/members")).json()["items"]
    assert next(m for m in members if m["membership_id"] == membership)["state"] == "invite_expired"
    assert (await client.post(url, headers=h)).status_code == 204
    assert idp.invites_resent == [email]
    row = await _row(migrator_engine, who["agency"], membership)
    assert row["status"] == "pending"
    assert row["invite_sent_at"] > datetime.now(UTC) - timedelta(minutes=1)


async def test_a_workspace_cannot_pass_its_daily_cap(
    app: FastAPI,
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    _, h = await _admin(client, cognito, idp, migrator_engine)
    app.state.settings.invite_daily_cap = 2
    for _ in range(2):
        ok = await client.post("/api/v1/members/invite", json=_invite(_email()), headers=h)
        assert ok.status_code == 201
    over = await client.post("/api/v1/members/invite", json=_invite(_email()), headers=h)
    assert (over.status_code, over.json()["detail"]) == (409, DAILY_CAP_MESSAGE)
    assert len(idp.users) == 2  # the third never reached the provider
    # Adding a landlord without an invite sends nothing, so it is not counted.
    quiet = await client.post(
        "/api/v1/members/invite", json=_invite(_email(), send_invite=False), headers=h
    )
    assert quiet.status_code == 201


async def test_a_person_holds_one_team_role(
    client: AsyncClient, cognito: FakeCognito, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    _, h = await _admin(client, cognito, idp, migrator_engine)
    email = _email()
    first = await client.post("/api/v1/members/invite", json=_invite(email, "agency_staff"), headers=h)
    assert first.status_code == 201
    second = await client.post("/api/v1/members/invite", json=_invite(email, "agency_admin"), headers=h)
    assert (second.status_code, second.json()["detail"]) == (409, ON_TEAM_MESSAGE)
    # The same person can still be a landlord as well.
    also = await client.post("/api/v1/members/invite", json=_invite(email, "landlord"), headers=h)
    assert also.status_code == 201


async def test_staff_invite_landlords_but_not_the_team(
    client: AsyncClient, cognito: FakeCognito, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    who = await login_with_role(client, cognito, idp, migrator_engine, "agency_staff")
    h = {"X-CSRF-Token": who["csrf"]}
    landlord = await client.post("/api/v1/members/invite", json=_invite(_email()), headers=h)
    assert landlord.status_code == 201
    team = await client.post("/api/v1/members/invite", json=_invite(_email(), "agency_staff"), headers=h)
    assert team.status_code == 403
    again = await client.post(
        f"/api/v1/members/{landlord.json()['membership_id']}/resend-invite", headers=h
    )
    assert again.status_code == 409  # allowed for staff; refused only because it is too soon
    admins_row = await client.post(f"/api/v1/members/{who['membership']}/resend-invite", headers=h)
    assert admins_row.status_code == 403


def test_every_place_that_can_invite_sends_the_queued_email() -> None:
    """`invite_member` queues the platform's email until the transaction commits. Each router
    whose service can reach it must send the queue after its commit."""
    callers = {
        path.relative_to(APP).as_posix()
        for path in APP.rglob("*.py")
        if "invite_member(" in path.read_text() and path.name != "invites.py"
    }
    assert callers == {
        "access/service.py",
        "access/router.py",
        "properties/service.py",
        "tenancies/service.py",
    }
    for router in ("access/router.py", "properties/router.py", "tenancies/router.py"):
        assert "send_queued_invite_emails(" in (APP / router).read_text(), router
```

**Confirm** the set of files that call `invite_member(` today with `grep -rln "invite_member(" app` and put that exact set in the last test (the planner saw the three services; `access/router.py` calls `service.invite_member(`). **Confirm** that an unsafe request without the CSRF header answers 403 on a cookie session.

Also extend two existing tests rather than writing new worlds: in the test that creates a property with a landlord's email (in `tests/integration/test_properties_api.py`, **Confirm** its name) and the test that makes a tenancy active with an invited tenant (in `tests/integration/test_tenancies_api.py`, **Confirm**), add a second person who has signed in before (`create_user` + `set_last_login`) and assert `outbox.of_type("access.invite")` holds one message to them after the request.

In `backend/tests/isolation/test_isolation_matrix.py` add `("POST", "/api/v1/auth/me/invites/accept"),` to `AUTH_EXEMPT` with the comment `# Activates the caller's own pending invites (spec 12, D21). Tested in test_invites.py.`

- [ ] **Step 2: Run them and see them fail**

Run: `uv run pytest -q tests/unit/test_invite_state.py tests/integration/test_invites.py`
Expected: import error for `app.access.invites`.

- [ ] **Step 3: The rules module**

Create `backend/app/access/invites.py`:

```python
"""Invite rules (spec 12, D18 to D27): how long an invite lasts, how its state is shown, how
many a workspace may send and who may act on which row. An invite is a pending membership
with `invite_sent_at`; there is no invite table and no token."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.account_email import send_account_emails
from app.core.email import EmailSender
from app.core.errors import Conflict, Forbidden

if TYPE_CHECKING:
    from app.auth.deps import Ctx

TEAM_ROLES = frozenset({"agency_admin", "agency_staff"})
PEOPLE_ROLES = frozenset({"landlord", "tenant"})
DAILY_CAP_MESSAGE = (
    "Your workspace has sent the most invites allowed in one day. Try again tomorrow."
)
ON_TEAM_MESSAGE = "This person is already on the team. Change their role instead."
# Audit actions that record one invite email when their metadata says `sent: true`.
SENT_ACTIONS = ("member.invite", "member.resend_invite", "member.restore")
_QUEUE = "invite_emails"


@dataclass(frozen=True)
class InviteRules:
    """The three invite settings, carried on the request context."""

    valid_days: int = 7
    daily_cap: int = 200
    resend_gap_minutes: int = 10


def too_soon_message(minutes: int) -> str:
    return f"An invite was sent to this person in the last {minutes} minutes."


def invite_state(
    status: str, invite_sent_at: datetime | None, *, now: datetime, valid_days: int
) -> str:
    """One of not_invited, invited, invite_expired, active, removed (spec 12, section 5.3)."""
    if status != "pending":
        return status
    if invite_sent_at is None:
        return "not_invited"
    return "invited" if now - invite_sent_at < timedelta(days=valid_days) else "invite_expired"


def invite_expires_at(
    status: str, invite_sent_at: datetime | None, valid_days: int
) -> datetime | None:
    if status != "pending" or invite_sent_at is None:
        return None
    return invite_sent_at + timedelta(days=valid_days)


def sent_recently(invite_sent_at: datetime | None, gap_minutes: int) -> bool:
    return invite_sent_at is not None and datetime.now(UTC) - invite_sent_at < timedelta(
        minutes=gap_minutes
    )


def require_row_permission(ctx: "Ctx", role_key: str, team_permission: str) -> None:
    """Spec 12, D27: who is on the team is an admin matter (`staff.invite`, `staff.remove`);
    landlord and tenant rows need `people.manage`. No other role is handled here."""
    if role_key in TEAM_ROLES:
        allowed = ctx.has(team_permission)
    else:
        allowed = role_key in PEOPLE_ROLES and ctx.has("people.manage")
    if not allowed:
        raise Forbidden("you cannot manage people with this role")


async def check_daily_cap(db: AsyncSession, agency_id: UUID, cap: int) -> None:
    """Refuse when the workspace has sent `cap` invite emails in the last 24 hours. Counted
    from the audit rows in the caller's scope. Two requests at the same moment can pass the
    cap by one; it is a brake on mass mailing, not an exact quota."""
    sent = (
        await db.execute(
            text(
                "SELECT count(*) FROM audit_log WHERE agency_id = :a AND outcome = 'allowed' "
                "AND created_at > now() - interval '24 hours' "
                "AND action IN ('member.invite', 'member.resend_invite', 'member.restore') "
                "AND metadata->>'sent' = 'true'"
            ),
            {"a": agency_id},
        )
    ).scalar_one()
    if sent >= cap:
        raise Conflict(DAILY_CAP_MESSAGE)


def queue_invite_email(db: AsyncSession, email: str) -> None:
    """Remember an address for the platform's invite email; it is sent after the commit."""
    db.info.setdefault(_QUEUE, []).append(email)


async def send_queued_invite_emails(
    db: AsyncSession, sender: EmailSender, app_base_url: str
) -> tuple[int, int]:
    """Send and empty the queue; (sent, failed). Call it after the commit, never before."""
    return await send_account_emails(
        sender, "access.invite", db.info.pop(_QUEUE, []), app_base_url
    )
```

(`SENT_ACTIONS` documents the list written into the query; keep the two in step.)

- [ ] **Step 4: Identity provider, context and repository**

Edit `backend/app/auth/idp.py`: change the protocol line to `async def create_user(self, email: str, full_name: str, *, send_invite: bool = True) -> CreatedUser: ...` and `CognitoIdentityProvider.create_user` to take the same keyword and build the delivery arguments from it. Find:

```python
                    {"Name": "name", "Value": full_name},
                ],
                DesiredDeliveryMediums=["EMAIL"],
            )
            return CreatedUser(sub=_sub(r["User"]["Attributes"]), existed=False, email=email)
```

Replace with:

```python
                    {"Name": "name", "Value": full_name},
                ],
                # Added without an invite (spec 12, D24): the identity exists, no email goes.
                **(
                    {"DesiredDeliveryMediums": ["EMAIL"]}
                    if send_invite
                    else {"MessageAction": "SUPPRESS"}
                ),
            )
            return CreatedUser(sub=_sub(r["User"]["Attributes"]), existed=False, email=email)
```

Add a unit test to `tests/unit/test_idp_cognito.py`, in the style of the tests there, asserting the stub client receives `MessageAction="SUPPRESS"` and no `DesiredDeliveryMediums` when `send_invite=False`.

Edit `backend/app/auth/deps.py`: import `InviteRules` from `app.access.invites` and `field` from `dataclasses`; add as the last field of `Ctx`:

```python
    invite_rules: InviteRules = field(default_factory=InviteRules)
```

and in `get_ctx`, pass it where the `Ctx(` is built (line ~288):

```python
        invite_rules=InviteRules(
            valid_days=settings.invite_valid_days,
            daily_cap=settings.invite_daily_cap,
            resend_gap_minutes=settings.invite_resend_gap_minutes,
        ),
```

with `settings = request.app.state.settings` above it.

Edit `backend/app/access/repository.py`:

1. Add to `MemberRow`, after `created_at`: `invite_sent_at: datetime | None = None` and `status_changed_at: datetime | None = None`; in both `list_members` and `get_member` change the select list to `m.id, u.id, u.email, u.full_name, r.key, m.status, m.created_at, m.invite_sent_at, m.status_changed_at`.
2. Replace `activate_pending` with:

```python
async def activate_pending(
    session: AsyncSession, user_id: UUID, valid_days: int
) -> list[tuple[UUID, UUID]]:
    """Activate the user's invites that have not expired; returns (membership_id, agency_id)
    pairs. A row with no `invite_sent_at` was added without an invite and is left alone."""
    rows = await session.execute(
        text(
            "UPDATE memberships SET status = 'active', updated_at = now() "
            "WHERE user_id = :u AND status = 'pending' "
            "AND invite_sent_at > now() - make_interval(days => :days) RETURNING id, agency_id"
        ),
        {"u": user_id, "days": valid_days},
    )
    return [(r[0], r[1]) for r in rows]
```

3. Replace the statement inside `upsert_membership` and give the function a keyword `sent: bool = True`:

```python
                INSERT INTO memberships (agency_id, user_id, role_id, status, invited_by,
                                         invite_sent_at)
                VALUES (:a, :u, (SELECT id FROM roles WHERE key = :r), 'pending', :by,
                        CASE WHEN CAST(:sent AS boolean) THEN now() END)
                ON CONFLICT (agency_id, user_id, role_id) DO UPDATE SET
                  status = CASE WHEN memberships.status = 'removed' THEN 'pending'
                                ELSE memberships.status END,
                  removed_by_retention = false,
                  invited_by = EXCLUDED.invited_by,
                  invite_sent_at = CASE
                    WHEN memberships.status = 'active' THEN memberships.invite_sent_at
                    WHEN CAST(:sent AS boolean) THEN now()
                    WHEN memberships.status = 'removed' THEN NULL
                    ELSE memberships.invite_sent_at END,
                  updated_at = now()
                RETURNING id
```

(parameters gain `"sent": sent`).

4. Append:

```python
@dataclass(frozen=True)
class Invitee:
    id: UUID
    email: str
    full_name: str
    erased: bool
    signed_in_before: bool


async def _invitee(session: AsyncSession, where: str, value: Any) -> Invitee | None:
    row = (
        await session.execute(
            text(
                "SELECT id, email, full_name, erased_at IS NOT NULL, last_login_at IS NOT NULL "
                f"FROM users WHERE {where}"  # noqa: S608 - a fixed column name, the value is bound
            ),
            {"v": value},
        )
    ).one_or_none()
    return Invitee(*row) if row else None


async def invitee_by_email(session: AsyncSession, email: str) -> Invitee | None:
    return await _invitee(session, "email = :v", email)


async def invitee_by_id(session: AsyncSession, user_id: UUID) -> Invitee | None:
    return await _invitee(session, "id = :v", user_id)


async def touch_last_login(session: AsyncSession, user_id: UUID) -> None:
    await session.execute(
        text("UPDATE users SET last_login_at = now() WHERE id = :u"), {"u": user_id}
    )


async def mark_invite_sent(session: AsyncSession, membership_id: UUID) -> None:
    await session.execute(
        text("UPDATE memberships SET invite_sent_at = now(), updated_at = now() WHERE id = :m"),
        {"m": membership_id},
    )


async def team_role_of(session: AsyncSession, agency_id: UUID, user_id: UUID) -> str | None:
    """The team role (admin or staff) the person holds or is invited to in this agency."""
    role: str | None = (
        await session.execute(
            text(
                "SELECT r.key FROM memberships m JOIN roles r ON r.id = m.role_id "
                "WHERE m.agency_id = :a AND m.user_id = :u AND m.status <> 'removed' "
                "AND r.key IN ('agency_admin', 'agency_staff') LIMIT 1"
            ),
            {"a": agency_id, "u": user_id},
        )
    ).scalar_one_or_none()
    return role


async def membership_status(
    session: AsyncSession, agency_id: UUID, user_id: UUID, role_key: str
) -> str | None:
    status: str | None = (
        await session.execute(
            text(
                "SELECT m.status FROM memberships m JOIN roles r ON r.id = m.role_id "
                "WHERE m.agency_id = :a AND m.user_id = :u AND r.key = :r"
            ),
            {"a": agency_id, "u": user_id, "r": role_key},
        )
    ).scalar_one_or_none()
    return status
```

- [ ] **Step 5: The service**

Edit `backend/app/access/service.py`. Add `from app.access import invites`. In `complete_login`, replace the lines from `await set_db_scope(session, user_id=user.id)` to the end of the `for` loop with:

```python
    await repo.touch_last_login(session, user.id)
    activated = await activate_invites(session, user.id, valid_days=invite_valid_days)
```

give `complete_login` the keyword `invite_valid_days: int = 7`, and add below it:

```python
async def activate_invites(
    session: AsyncSession, user_id: UUID, *, valid_days: int
) -> list[tuple[UUID, UUID]]:
    """Turn the person's unexpired invites into access: at sign-in and for the Accept button
    (spec 12, D21). Returns (membership_id, agency_id) pairs. Leaves the session scoped to the
    last agency written to."""
    await set_db_scope(session, user_id=user_id)
    activated = await repo.activate_pending(session, user_id, valid_days)
    for membership_id, agency_id in activated:
        await set_db_scope(session, agency_id=agency_id)
        await audit(
            session,
            agency_id=agency_id,
            actor_user_id=user_id,
            action="membership.activate",
            outcome="allowed",
            target_type="membership",
            target_id=str(membership_id),
        )
    return activated
```

Replace the whole of `invite_member` and `resend_invite` with:

```python
async def provider_resend(idp: IdentityProvider, email: str) -> bool:
    """True when the provider sent a new temporary password. False when the identity has
    already chosen its own password: the provider cannot invite it again, so the caller sends
    the platform's email instead."""
    async with _idp_errors():
        try:
            await idp.resend_invite(email)
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") == "UnsupportedUserStateException":
                return False
            raise
    return True


@dataclass(frozen=True)
class ResolvedInvitee:
    user_id: UUID
    existing_identity: bool
    by_platform: bool  # the platform's invite email is owed: send it after the commit


class IdentityMismatch(Exception):
    """The provider holds this email for an identity that must not be attached: its email is
    unverified or differs from the invited address."""


async def resolve_invitee(
    db: AsyncSession, idp: IdentityProvider, *, email: str, full_name: str, send: bool
) -> ResolvedInvitee:
    """Find or create the person behind an invited email and start the right delivery
    (spec 12, D19). Used by every invite, the workspace's and the operator's.

    - Signed in before: no provider call; the platform's email is owed.
    - Never seen: the provider creates the identity and emails a temporary password (or
      nothing when `send` is false).
    - Known to the provider but never signed in here: the provider is asked for a new
      temporary password; if it cannot (the identity chose its own password), the platform's
      email is owed."""
    known = await repo.invitee_by_email(db, email)
    if known is not None and known.signed_in_before:
        return ResolvedInvitee(known.id, existing_identity=True, by_platform=send)
    async with _idp_errors():
        created = await idp.create_user(email, full_name, send_invite=send)
    if not identity_matches_email(created, email):
        raise IdentityMismatch
    user = await repo.find_or_create_user(
        db, sub=created.sub, email=email, full_name=full_name, email_verified=True
    )
    by_platform = created.existed and send and not await provider_resend(idp, email)
    return ResolvedInvitee(user.id, existing_identity=created.existed, by_platform=by_platform)


async def invite_member(
    ctx: "Ctx",
    idp: IdentityProvider,
    *,
    email: str,
    full_name: str,
    role_key: str,
    send_invite: bool = True,
) -> repo.MemberRow:
    """The one function every workspace invite passes through: the members route, the
    landlord on the property form and tenancy activation (spec 12, D19 to D24). The platform's
    email, when owed, is queued until the commit (`invites.send_queued_invite_emails`).
    `send_invite=False` adds the person with no email."""
    email = email.strip().lower()
    known = await repo.invitee_by_email(ctx.db, email)
    current = (
        await repo.membership_status(ctx.db, ctx.agency_id, known.id, role_key) if known else None
    )
    if known and role_key in invites.TEAM_ROLES:
        held = await repo.team_role_of(ctx.db, ctx.agency_id, known.id)
        if held is not None and held != role_key:
            raise Conflict(invites.ON_TEAM_MESSAGE)
    # Someone who already has this access is left as they are and is sent nothing.
    send = send_invite and current != MembershipStatus.active
    if send:
        await invites.check_daily_cap(ctx.db, ctx.agency_id, ctx.invite_rules.daily_cap)
    try:
        person = await resolve_invitee(ctx.db, idp, email=email, full_name=full_name, send=send)
    except IdentityMismatch:
        await audit(
            ctx.db,
            agency_id=ctx.agency_id,
            actor_user_id=ctx.user_id,
            action="member.invite",
            outcome="denied",
            metadata={"reason": "existing_identity_email_mismatch"},
        )
        await ctx.db.commit()
        raise Conflict("This email can't be invited right now") from None
    if person.by_platform:
        invites.queue_invite_email(ctx.db, email)
    m = await repo.upsert_membership(
        ctx.db,
        agency_id=ctx.agency_id,
        user_id=person.user_id,
        role_key=role_key,
        invited_by=ctx.user_id,
        sent=send,
    )
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action="member.invite",
        outcome="allowed",
        target_type="membership",
        target_id=str(m.id),
        metadata={
            "role": role_key,
            "existing_identity": person.existing_identity,
            "sent": send,
        },
    )
    member = await repo.get_member(ctx.db, m.id)
    if member is None:  # pragma: no cover - row was just written in this transaction
        raise RuntimeError("member not visible after invite")
    return member


async def send_invite_again(ctx: "Ctx", idp: IdentityProvider, m: repo.MembershipRow) -> None:
    """Send (or send for the first time) the invite of a pending membership and start its
    days again (spec 12, D22). The caller audits."""
    rules = ctx.invite_rules
    if invites.sent_recently(m.invite_sent_at, rules.resend_gap_minutes):
        raise Conflict(invites.too_soon_message(rules.resend_gap_minutes))
    await invites.check_daily_cap(ctx.db, ctx.agency_id, rules.daily_cap)
    person = await repo.invitee_by_id(ctx.db, m.user_id)
    if person is None or person.erased:
        raise NotFound("member not found")
    if person.signed_in_before or not await provider_resend(idp, person.email):
        invites.queue_invite_email(ctx.db, person.email)
    await repo.mark_invite_sent(ctx.db, m.id)


async def resend_invite(ctx: "Ctx", idp: IdentityProvider, membership_id: UUID) -> None:
    m = await _membership_in_agency(ctx, membership_id)
    invites.require_row_permission(ctx, m.role_key, "staff.invite")
    if m.status != MembershipStatus.pending:
        raise Conflict("only pending invitations can be resent")
    await send_invite_again(ctx, idp, m)
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action="member.resend_invite",
        outcome="allowed",
        target_type="membership",
        target_id=str(m.id),
        metadata={"sent": True},
    )
```

Two behaviours changed on purpose and existing tests may pin the old ones: (1) inviting a person who has signed in before no longer calls the provider (a test that asserts `email in idp.users` for a person made with `login_with_role` must instead assert the `access.invite` email); (2) a second invite inside 10 minutes through the resend route is refused. Change such tests to the new rule; do not loosen the rule.

- [ ] **Step 6: Schemas and routes**

Edit `backend/app/access/schemas.py`: replace `InviteIn` and `MemberOut` with:

```python
class InviteIn(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=1, max_length=200)
    role: RoleKey
    # False adds a landlord with no email; "Send invite" later starts the 7 days (spec 12, D24).
    send_invite: bool = True

    @model_validator(mode="after")
    def _only_landlords_without_invite(self) -> Self:
        if not self.send_invite and self.role != "landlord":
            raise ValueError("Only a landlord can be added without an invite")
        return self


class MemberOut(BaseModel):
    membership_id: UUID
    user_id: UUID
    email: str
    full_name: str
    role: str
    status: str
    created_at: datetime
    # not_invited | invited | invite_expired | active | removed
    state: str = "active"
    invited_at: datetime | None = None
    invite_expires_at: datetime | None = None
```

(imports `Self`, `model_validator`).

Edit `backend/app/access/router.py`: replace `_member_out`, `invite` and `resend` with:

```python
def _member_out(m: repo.MemberRow, valid_days: int) -> MemberOut:
    return MemberOut(
        membership_id=m.membership_id,
        user_id=m.user_id,
        email=m.email,
        full_name=m.full_name,
        role=m.role_key,
        status=m.status,
        created_at=m.created_at,
        state=invite_state(
            m.status, m.invite_sent_at, now=datetime.now(UTC), valid_days=valid_days
        ),
        invited_at=m.invite_sent_at if m.status == "pending" else None,
        invite_expires_at=invite_expires_at(m.status, m.invite_sent_at, valid_days),
    )


async def _commit_and_send(ctx: Ctx, request: Request) -> None:
    """Commit, then send the platform's invite emails the service queued."""
    await ctx.db.commit()
    await send_queued_invite_emails(
        ctx.db, request.app.state.email, request.app.state.settings.app_base_url
    )


@router.post(
    "/members/invite",
    response_model=MemberOut,
    status_code=201,
    dependencies=[Depends(rate_limit("invite", "rate_limit_invite_per_minute"))],
)
async def invite(
    body: InviteIn, request: Request, ctx: Ctx = Depends(require("staff.invite", "people.manage"))
) -> MemberOut:
    require_row_permission(ctx, body.role, "staff.invite")
    member = await service.invite_member(
        ctx,
        request.app.state.idp,
        email=str(body.email),
        full_name=body.full_name,
        role_key=body.role,
        send_invite=body.send_invite,
    )
    await _commit_and_send(ctx, request)
    return _member_out(member, ctx.invite_rules.valid_days)


@router.post(
    "/members/{membership_id}/resend-invite",
    status_code=204,
    response_class=Response,
    dependencies=[Depends(rate_limit("invite", "rate_limit_invite_per_minute"))],
)
async def resend(
    membership_id: UUID,
    request: Request,
    ctx: Ctx = Depends(require("staff.invite", "people.manage")),
) -> Response:
    await service.resend_invite(ctx, request.app.state.idp, membership_id)
    await _commit_and_send(ctx, request)
    return Response(status_code=204)
```

and in `list_members` pass `ctx.invite_rules.valid_days` to `_member_out`. Imports: `UTC` from `datetime`, `invite_expires_at`, `invite_state`, `require_row_permission`, `send_queued_invite_emails` from `app.access.invites`.

Edit `backend/app/properties/router.py` and `backend/app/tenancies/router.py`: in each route whose service can reach `invite_member` (the property create and update routes that take a landlord's email, and the tenancy activation route; **Confirm** them with `grep -n "idp" app/properties/router.py app/tenancies/router.py`), add after the route's `await ctx.db.commit()`:

```python
    await send_queued_invite_emails(
        ctx.db, request.app.state.email, request.app.state.settings.app_base_url
    )
```

- [ ] **Step 7: Sign-in, `/auth/me` and Accept**

Edit `backend/app/auth/service.py`: give `finish_login` the keyword `invite_valid_days: int = 7` and pass it to `complete_login(..., invite_valid_days=invite_valid_days)`. In `backend/app/auth/router.py` the call becomes `outcome = await finish_login(db, id_claims=id_claims, invite_valid_days=settings.invite_valid_days)` (**Confirm** the name the callback route gives the settings object).

Edit `backend/app/auth/schemas.py`: add

```python
class PendingInviteOut(BaseModel):
    """An invite the signed-in person can accept (spec 12, D21)."""

    membership_id: UUID
    agency_name: str
    agency_kind: AgencyKind
    role: str
    invited_at: datetime
    expires_at: datetime
```

and `pending_invites: list[PendingInviteOut] = []` on `MeOut`.

Edit `backend/app/auth/router.py`, in `me`: read every membership once and split it. Replace

```python
    memberships = [
        m
        for m in await repo.list_user_memberships(db, auth.user_id)
        if m.status == MembershipStatus.active
    ]
```

with

```python
    every = await repo.list_user_memberships(db, auth.user_id)
    memberships = [m for m in every if m.status == MembershipStatus.active]
    valid_days = request.app.state.settings.invite_valid_days
    now = datetime.now(UTC)
    invited = [
        m
        for m in every
        if invite_state(m.status, m.invite_sent_at, now=now, valid_days=valid_days) == "invited"
    ]
```

pass to `MeOut(...)`:

```python
        pending_invites=[
            PendingInviteOut(
                membership_id=m.id,
                agency_name=m.agency_name,
                agency_kind=m.agency_kind,
                role=m.role_key,
                invited_at=m.invite_sent_at,
                expires_at=m.invite_sent_at + timedelta(days=valid_days),
            )
            for m in invited
            if m.invite_sent_at is not None
        ],
```

and add the route after `dismiss_notices`:

```python
@router.post("/me/invites/accept", status_code=204, response_class=Response)
async def accept_invites(
    request: Request,
    auth: AuthState = Depends(current_auth),
    store: SessionStore = Depends(get_store),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Accept every invite waiting for the signed-in person: exactly what their next sign-in
    would do (spec 12, D21). There is no decline; an unwanted invite expires."""
    activated = await activate_invites(
        db, auth.user_id, valid_days=request.app.state.settings.invite_valid_days
    )
    await db.commit()
    if activated and auth.session is not None and auth.session_id is not None:
        auth.session.new_membership_ids = [
            *auth.session.new_membership_ids,
            *(str(membership_id) for membership_id, _ in activated),
        ]
        if not await store.save(auth.session_id, auth.session):
            raise Unauthorized()
    return Response(status_code=204)
```

(imports: `UTC`, `datetime`, `timedelta`; `invite_state` from `app.access.invites`; `activate_invites` from `app.access.service`; `PendingInviteOut`). The workspace name of a pending row is visible to the invited person because `agencies_select` shows a person every workspace they hold a membership in; the `test_a_signed_in_person_accepts...` test pins that.

- [ ] **Step 8: Run the tests**

Run: `uv run pytest -q tests/unit/test_invite_state.py tests/integration/test_invites.py tests/integration/test_members_api.py tests/integration/test_auth_routes.py tests/integration/test_access_service.py tests/integration/test_properties_api.py tests/integration/test_tenancies_api.py tests/isolation`
Expected: all pass after the two deliberate changes above are carried into the older tests. Then the backend gate.

- [ ] **Step 9: Commit**

```bash
git add backend/app/access backend/app/auth backend/app/properties/router.py backend/app/tenancies/router.py backend/tests
git commit -m "feat(access): invites that expire, can be accepted while signed in and are capped" --trailer "Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>"
```

---

### Task B-7: People list, restore, role change, leave, resend all pending, the person page's access and history

**Files:**

- Modify: `backend/app/core/errors.py`
- Create: `backend/app/people/listing.py`
- Create: `backend/app/access/members.py`
- Modify: `backend/app/access/service.py`, `backend/app/access/invites.py`, `backend/app/access/schemas.py`, `backend/app/access/router.py`
- Modify: `backend/app/people/schemas.py`, `backend/app/people/repository.py`, `backend/app/people/service.py`, `backend/app/people/router.py`
- Modify: `backend/tests/isolation/test_isolation_matrix.py`
- Create: `backend/tests/integration/test_people_list_api.py`
- Create: `backend/tests/integration/test_member_actions_api.py`

**Interfaces:**

- Consumes: `invites.*`, `send_invite_again`, `repo.team_role_of`, `repo.invitee_by_id` (B-6); `remove_member` and its advisory lock (existing).
- Produces: `app.core.errors.field_error(*loc, msg)`; `GET /api/v1/people`; `POST /api/v1/members/{membership_id}/restore`, `POST /api/v1/members/{membership_id}/role`, `POST /api/v1/members/leave`, `POST /api/v1/members/resend-pending`; `DELETE /api/v1/members/{membership_id}` by the row's role; `PeoplePageOut`, `PeopleRowOut`, `ResendPendingIn`, `ResendPendingOut`, `RoleChangeIn`; `PersonOut.access`, `PersonOut.history`; `app.access.members.restore_member`, `change_role`, `leave`, `resend_pending`; `invites.sent_in_last_day(db, agency_id)`.

- [ ] **Step 1: Write the failing tests**

Create `backend/tests/integration/test_people_list_api.py`:

```python
"""Spec 12, D16: one read model for Team, Landlords and Tenants."""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import login_with_role
from tests.factories import (
    add_tenancy_tenant,
    create_agency,
    create_landlord_link,
    create_membership,
    create_property,
    create_tenancy,
    create_user,
    set_invite_sent,
    set_user_erased,
)
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito

pytestmark = pytest.mark.integration
URL = "/api/v1/people"


async def _person(
    engine: AsyncEngine, agency: UUID, role: str, name: str, status: str = "active"
) -> tuple[UUID, UUID]:
    user = await create_user(engine, full_name=name)
    return user, await create_membership(engine, agency, user, role, status=status)


async def _names(client: AsyncClient, **params: Any) -> list[str]:
    r = await client.get(URL, params=params)
    assert r.status_code == 200, r.text
    return [row["full_name"] for row in r.json()["items"]]


async def test_each_group_lists_its_roles_by_name_with_states_and_counts(
    client: AsyncClient, cognito: FakeCognito, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    who = await login_with_role(client, cognito, idp, migrator_engine, "agency_admin")
    agency: UUID = who["agency"]
    await _person(migrator_engine, agency, "agency_staff", "Zed Staff")
    lara, _ = await _person(migrator_engine, agency, "landlord", "Lara Landlord")
    _, expired = await _person(migrator_engine, agency, "landlord", "Eve Expired", "pending")
    _, never = await _person(migrator_engine, agency, "landlord", "Ned Notinvited", "pending")
    await _person(migrator_engine, agency, "landlord", "Ian Invited", "pending")
    await _person(migrator_engine, agency, "landlord", "Rex Removed", "removed")
    tess, _ = await _person(migrator_engine, agency, "tenant", "Tess Tenant")
    await set_invite_sent(migrator_engine, agency, expired, datetime.now(UTC) - timedelta(days=8))
    await set_invite_sent(migrator_engine, agency, never, None)
    prop = await create_property(migrator_engine, agency)
    await create_landlord_link(migrator_engine, agency, prop, lara)
    tenancy = await create_tenancy(migrator_engine, agency, prop, status="active")
    await add_tenancy_tenant(migrator_engine, agency, tenancy, user_id=tess, is_lead=True)
    # Another agency's people never appear.
    await _person(migrator_engine, await create_agency(migrator_engine), "landlord", "Olga Other")

    team = (await client.get(URL, params={"group": "team"})).json()
    assert [(r["full_name"], r["role"], r["is_you"]) for r in team["items"]] == [
        ("Test User", "agency_admin", True),
        ("Zed Staff", "agency_staff", False),
    ]
    landlords = (await client.get(URL, params={"group": "landlords"})).json()
    assert {r["full_name"]: r["state"] for r in landlords["items"]} == {
        "Eve Expired": "invite_expired",
        "Ian Invited": "invited",
        "Lara Landlord": "active",
        "Ned Notinvited": "not_invited",
    }
    assert (landlords["total"], landlords["page"], landlords["total_pages"]) == (4, 1, 1)
    assert landlords["pending"] == 2  # invited and expired; not the one never invited
    lara_row = next(r for r in landlords["items"] if r["full_name"] == "Lara Landlord")
    assert (lara_row["properties"], lara_row["invite_expires_at"]) == (1, None)
    ian = next(r for r in landlords["items"] if r["full_name"] == "Ian Invited")
    assert ian["invited_at"] is not None and ian["invite_expires_at"] is not None
    assert await _names(client, group="landlords", state="removed") == ["Rex Removed"]
    assert await _names(client, group="landlords", state="invite_expired") == ["Eve Expired"]
    assert await _names(client, group="landlords", state="not_invited") == ["Ned Notinvited"]
    tenants = (await client.get(URL, params={"group": "tenants"})).json()
    assert [(r["full_name"], r["tenancies"]) for r in tenants["items"]] == [("Tess Tenant", 1)]


async def test_search_matches_name_or_email_and_escapes_wildcards(
    client: AsyncClient, cognito: FakeCognito, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    who = await login_with_role(client, cognito, idp, migrator_engine, "agency_staff")
    agency: UUID = who["agency"]
    user = await create_user(migrator_engine, full_name="Lara Landlord", email="lara.x9@example.test")
    await create_membership(migrator_engine, agency, user, "landlord")
    await _person(migrator_engine, agency, "landlord", "Milo Other")
    assert await _names(client, group="landlords", q="lara") == ["Lara Landlord"]
    assert await _names(client, group="landlords", q="LARA.X9@") == ["Lara Landlord"]
    assert await _names(client, group="landlords", q="%%") == []
    assert await _names(client, group="landlords", q="__") == []
    short = await client.get(URL, params={"group": "landlords", "q": "l"})
    assert short.status_code == 422
    assert "Type at least 2 characters to search" in short.text


async def test_an_erased_person_is_listed_without_their_details(
    client: AsyncClient, cognito: FakeCognito, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    who = await login_with_role(client, cognito, idp, migrator_engine, "agency_admin")
    user, _ = await _person(migrator_engine, who["agency"], "tenant", "Gone Person", "removed")
    await set_user_erased(migrator_engine, user)
    [row] = (await client.get(URL, params={"group": "tenants", "state": "removed"})).json()["items"]
    assert (row["full_name"], row["email"]) == ("", "")


@pytest.mark.parametrize(
    ("role", "group", "status"),
    [
        ("agency_staff", "team", 200),
        ("agency_staff", "landlords", 200),
        ("owner_landlord", "team", 403),
        ("owner_landlord", "tenants", 200),
        ("landlord", "landlords", 403),
        ("tenant", "tenants", 403),
    ],
)
async def test_who_may_read_which_group(
    role: str,
    group: str,
    status: int,
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    await login_with_role(client, cognito, idp, migrator_engine, role)
    assert (await client.get(URL, params={"group": group})).status_code == status


async def test_bad_parameters_are_422(
    client: AsyncClient, cognito: FakeCognito, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    await login_with_role(client, cognito, idp, migrator_engine, "agency_admin")
    for params in ({}, {"group": "everyone"}, {"group": "team", "state": "gone"}, {"group": "team", "page": 0}):
        assert (await client.get(URL, params=params)).status_code == 422, params
```

**Confirm** that `owner_landlord` holds `people.view` and not `staff.view` (`tests/integration/test_reference_data.py`); if the owner does not hold `people.view`, migration 0024 does not change that and the row `("owner_landlord", "tenants", 200)` becomes 403, with a note in the frontend plan that the owner's People area needs the grant. **Confirm** the default `full_name` of `login_with_role`'s user ("Test User").

Create `backend/tests/integration/test_member_actions_api.py`:

```python
"""Spec 12, D22, D25 to D28: remove and cancel, restore, change role, leave, resend all
pending, and the access history on the person page."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from app.access.members import (
    ERASED_MESSAGE,
    LAST_ADMIN_MESSAGE,
    NOT_REMOVED_MESSAGE,
    NOT_TEAM_MESSAGE,
    ROLE_NOT_ACTIVE_MESSAGE,
    SAME_ROLE_MESSAGE,
)
from tests.auth_helpers import login_with_role, me
from tests.factories import (
    audit_rows,
    create_membership,
    create_user,
    set_invite_sent,
    set_last_login,
    set_user_erased,
)
from tests.fakes import FakeEmailSender, FakeIdentityProvider
from tests.oidc_fakes import FakeCognito

pytestmark = pytest.mark.integration
LONG_AGO = timedelta(days=9)


async def _as(
    role: str, client: AsyncClient, cognito: FakeCognito, idp: FakeIdentityProvider, engine: AsyncEngine
) -> tuple[dict[str, Any], dict[str, str]]:
    who = await login_with_role(client, cognito, idp, engine, role)
    return who, {"X-CSRF-Token": who["csrf"]}


async def _member(
    engine: AsyncEngine, agency: UUID, role: str, status: str = "active", *, signed_in: bool = True
) -> tuple[UUID, UUID, str]:
    email = f"{role}-{uuid.uuid4().hex[:10]}@example.test"
    user = await create_user(engine, email=email)
    if signed_in:
        await set_last_login(engine, user)
    return user, await create_membership(engine, agency, user, role, status=status), email


async def test_restore_is_a_new_invite(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    outbox: FakeEmailSender,
    migrator_engine: AsyncEngine,
) -> None:
    who, h = await _as("agency_staff", client, cognito, idp, migrator_engine)
    _, membership, email = await _member(migrator_engine, who["agency"], "landlord")
    url = f"/api/v1/members/{membership}"
    not_removed = await client.post(f"{url}/restore", headers=h)
    assert (not_removed.status_code, not_removed.json()["detail"]) == (409, NOT_REMOVED_MESSAGE)
    assert (await client.delete(url, headers=h)).status_code == 204
    await set_invite_sent(migrator_engine, who["agency"], membership, datetime.now(UTC) - LONG_AGO)
    restored = await client.post(f"{url}/restore", headers=h)
    assert restored.status_code == 200, restored.text
    assert (restored.json()["state"], restored.json()["status"]) == ("invited", "pending")
    assert [e.to for e in outbox.of_type("access.invite")] == [email]
    actions = [a["action"] for a in await audit_rows(migrator_engine, who["agency"])]
    assert actions[-2:] == ["member.remove", "member.restore"]


async def test_an_erased_person_cannot_be_restored(
    client: AsyncClient, cognito: FakeCognito, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    who, h = await _as("agency_admin", client, cognito, idp, migrator_engine)
    user, membership, _ = await _member(migrator_engine, who["agency"], "tenant", "removed")
    await set_user_erased(migrator_engine, user)
    r = await client.post(f"/api/v1/members/{membership}/restore", headers=h)
    assert (r.status_code, r.json()["detail"]) == (409, ERASED_MESSAGE)


async def test_staff_manage_landlords_and_tenants_but_not_the_team(
    client: AsyncClient, cognito: FakeCognito, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    who, h = await _as("agency_staff", client, cognito, idp, migrator_engine)
    _, tenant, _ = await _member(migrator_engine, who["agency"], "tenant")
    _, colleague, _ = await _member(migrator_engine, who["agency"], "agency_staff")
    _, gone, _ = await _member(migrator_engine, who["agency"], "agency_staff", "removed")
    assert (await client.delete(f"/api/v1/members/{tenant}", headers=h)).status_code == 204
    assert (await client.delete(f"/api/v1/members/{colleague}", headers=h)).status_code == 403
    assert (await client.post(f"/api/v1/members/{gone}/restore", headers=h)).status_code == 403
    role = await client.post(
        f"/api/v1/members/{colleague}/role", json={"role": "agency_admin"}, headers=h
    )
    assert role.status_code == 403
    pending = await client.post("/api/v1/members/resend-pending", json={"group": "team"}, headers=h)
    assert pending.status_code == 403


async def test_change_role_swaps_the_membership(
    client: AsyncClient, cognito: FakeCognito, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    who, h = await _as("agency_admin", client, cognito, idp, migrator_engine)
    user, staff, _ = await _member(migrator_engine, who["agency"], "agency_staff")
    url = f"/api/v1/members/{staff}/role"
    same = await client.post(url, json={"role": "agency_staff"}, headers=h)
    assert (same.status_code, same.json()["detail"]) == (409, SAME_ROLE_MESSAGE)
    made = await client.post(url, json={"role": "agency_admin"}, headers=h)
    assert made.status_code == 200, made.text
    new = made.json()
    assert (new["role"], new["state"], new["user_id"]) == ("agency_admin", "active", str(user))
    assert new["membership_id"] != str(staff)
    stale = await client.post(url, json={"role": "agency_admin"}, headers=h)
    assert stale.status_code == 404  # the old membership has ended
    back = await client.post(
        f"/api/v1/members/{new['membership_id']}/role", json={"role": "agency_staff"}, headers=h
    )
    assert (back.status_code, back.json()["membership_id"]) == (200, str(staff))
    changes = await audit_rows(migrator_engine, who["agency"], "member.role_change")
    assert [(c["metadata"]["from"], c["metadata"]["to"]) for c in changes] == [
        ("agency_staff", "agency_admin"),
        ("agency_admin", "agency_staff"),
    ]
    _, landlord, _ = await _member(migrator_engine, who["agency"], "landlord")
    r = await client.post(f"/api/v1/members/{landlord}/role", json={"role": "agency_staff"}, headers=h)
    assert (r.status_code, r.json()["detail"]) == (409, ROLE_NOT_ACTIVE_MESSAGE)
    _, invited, _ = await _member(migrator_engine, who["agency"], "agency_staff", "pending")
    r = await client.post(f"/api/v1/members/{invited}/role", json={"role": "agency_admin"}, headers=h)
    assert (r.status_code, r.json()["detail"]) == (409, ROLE_NOT_ACTIVE_MESSAGE)
    bad = await client.post(url, json={"role": "landlord"}, headers=h)
    assert bad.status_code == 422


async def test_the_last_admin_cannot_step_down_or_leave(
    client: AsyncClient, cognito: FakeCognito, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    who, h = await _as("agency_admin", client, cognito, idp, migrator_engine)
    own = f"/api/v1/members/{who['membership']}"
    down = await client.post(f"{own}/role", json={"role": "agency_staff"}, headers=h)
    assert (down.status_code, down.json()["detail"]) == (409, LAST_ADMIN_MESSAGE)
    leave = await client.post("/api/v1/members/leave", headers=h)
    assert (leave.status_code, leave.json()["detail"]) == (409, LAST_ADMIN_MESSAGE)
    await _member(migrator_engine, who["agency"], "agency_admin")
    assert (await client.post("/api/v1/members/leave", headers=h)).status_code == 204
    after = await me(client)
    assert after["memberships"] == [] and after["role_lost"] is True
    left = await audit_rows(migrator_engine, who["agency"], "member.leave")
    assert [a["target_id"] for a in left] == [str(who["membership"])]


@pytest.mark.parametrize("role", ["landlord", "tenant", "owner_landlord"])
async def test_only_team_members_can_leave(
    role: str,
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    _, h = await _as(role, client, cognito, idp, migrator_engine)
    r = await client.post("/api/v1/members/leave", headers=h)
    assert (r.status_code, r.json()["detail"]) == (409, NOT_TEAM_MESSAGE)


async def test_resend_all_pending_sends_skips_and_counts(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    outbox: FakeEmailSender,
    migrator_engine: AsyncEngine,
) -> None:
    who, h = await _as("agency_admin", client, cognito, idp, migrator_engine)
    agency: UUID = who["agency"]
    old = datetime.now(UTC) - LONG_AGO
    _, expired, expired_email = await _member(migrator_engine, agency, "landlord", "pending")
    _, fresh, _ = await _member(migrator_engine, agency, "landlord", "pending")
    _, never, _ = await _member(migrator_engine, agency, "landlord", "pending")
    _, unseen, unseen_email = await _member(
        migrator_engine, agency, "landlord", "pending", signed_in=False
    )
    await _member(migrator_engine, agency, "landlord")  # active: not touched
    _, team_invite, _ = await _member(migrator_engine, agency, "agency_staff", "pending")
    for membership in (expired, unseen, team_invite):
        await set_invite_sent(migrator_engine, agency, membership, old)
    await set_invite_sent(migrator_engine, agency, never, None)
    r = await client.post("/api/v1/members/resend-pending", json={"group": "landlords"}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json() == {"sent": 2, "skipped": 1, "failed": 0}
    assert [e.to for e in outbox.of_type("access.invite")] == [expired_email]
    assert idp.invites_resent == [unseen_email]
    summary = await audit_rows(migrator_engine, agency, "member.resend_pending")
    assert summary[0]["metadata"] == {"group": "landlords", "sent_count": 2, "skipped": 1, "failed": 0}
    assert len(await audit_rows(migrator_engine, agency, "member.resend_invite")) == 2
    again = await client.post("/api/v1/members/resend-pending", json={"group": "landlords"}, headers=h)
    assert again.json() == {"sent": 0, "skipped": 3, "failed": 0}


async def test_the_person_page_shows_access_and_its_history(
    client: AsyncClient, cognito: FakeCognito, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    who, h = await _as("agency_admin", client, cognito, idp, migrator_engine)
    invited = await client.post(
        "/api/v1/members/invite",
        json={"email": "new.landlord@example.test", "full_name": "Nora New", "role": "landlord"},
        headers=h,
    )
    membership, user = invited.json()["membership_id"], invited.json()["user_id"]
    assert (await client.delete(f"/api/v1/members/{membership}", headers=h)).status_code == 204
    person = (await client.get(f"/api/v1/people/{user}")).json()
    [access] = person["access"]
    assert (access["membership_id"], access["role"], access["state"]) == (
        membership,
        "landlord",
        "removed",
    )
    assert [(e["action"], e["by_name"]) for e in person["history"]] == [
        ("member.remove", "Test User"),
        ("member.invite", "Test User"),
    ]
```

In `backend/tests/isolation/test_isolation_matrix.py`, classify the five new routes so `test_matrix_covers_every_route` passes: `("GET", "/api/v1/people")` next to the other list routes' exemption or in `LIST_ENDPOINTS` (B-10 adds it there with its permission), and the four member routes in the set that holds `("POST", "/api/v1/members/invite")`. B-10 adds the cross-agency probes.

- [ ] **Step 2: Run them and see them fail**

Run: `uv run pytest -q tests/integration/test_people_list_api.py tests/integration/test_member_actions_api.py`
Expected: import error for `app.access.members`, then 404 and 405 for the new routes.

- [ ] **Step 3: A field error for values checked in a route**

Edit `backend/app/core/errors.py`: add above `register_error_handlers`:

```python
def field_error(*loc: str, msg: str) -> RequestValidationError:
    """A 422 for one field, in the same shape as a schema validation error. For the few rules
    a route checks itself, so the app can show the message under the field."""
    return RequestValidationError([{"loc": loc, "msg": msg, "type": "value_error"}])
```

- [ ] **Step 4: The People list**

Append to `backend/app/people/schemas.py`:

```python
PeopleGroup = Literal["team", "landlords", "tenants"]
PeopleState = Literal["not_invited", "invited", "invite_expired", "active", "removed"]


class PeopleRowOut(BaseModel):
    membership_id: UUID
    user_id: UUID
    full_name: str  # empty when the person's data was erased
    email: str
    role: str
    state: PeopleState
    invited_at: datetime | None
    invite_expires_at: datetime | None
    since: datetime  # when the current state began
    properties: int  # landlords: properties they are a landlord of
    tenancies: int  # tenants: tenancies they are on
    is_you: bool


class PeoplePageOut(BaseModel):
    items: list[PeopleRowOut]
    page: int
    total: int
    total_pages: int
    pending: int  # people in this group who are Invited or Invite expired


class AccessOut(BaseModel):
    membership_id: UUID
    role: str
    state: PeopleState
    invited_at: datetime | None
    invite_expires_at: datetime | None
    since: datetime


class AccessEventOut(BaseModel):
    at: datetime
    action: str  # the audit action, e.g. "member.invite"; the app turns it into words
    role: str | None = None  # for "member.role_change": the role the person was given
    by_name: str
```

and add to `PersonOut`, after `applications`: `access: list[AccessOut] = []` and `history: list[AccessEventOut] = []` (import `datetime`).

Create `backend/app/people/listing.py`:

```python
"""The People read model (spec 12, D16): who has access to the caller's workspace, by group.
Runs in the caller's agency scope; row-level security keeps it to that workspace."""

from datetime import UTC, datetime
from math import ceil
from typing import Any

from sqlalchemy import text

from app.access.invites import invite_expires_at, invite_state
from app.auth.deps import Ctx
from app.core.errors import Forbidden, field_error
from app.people.schemas import PeoplePageOut, PeopleRowOut

PAGE_SIZE = 50
GROUP_ROLES = {
    "team": ["agency_admin", "agency_staff"],
    "landlords": ["landlord"],
    "tenants": ["tenant"],
}
_EXPIRED = "m.invite_sent_at <= now() - make_interval(days => :days)"
STATE_SQL = {
    None: "m.status <> 'removed'",  # "All" leaves out removed people
    "not_invited": "m.status = 'pending' AND m.invite_sent_at IS NULL",
    "invited": f"m.status = 'pending' AND m.invite_sent_at IS NOT NULL AND NOT ({_EXPIRED})",
    "invite_expired": f"m.status = 'pending' AND {_EXPIRED}",
    "active": "m.status = 'active'",
    "removed": "m.status = 'removed'",
}
_FROM = """
    FROM memberships m JOIN users u ON u.id = m.user_id JOIN roles r ON r.id = m.role_id
    WHERE m.agency_id = :a AND r.key = ANY(:roles)
"""
_SEARCH = """
      AND (CAST(:like AS text) IS NULL OR (u.erased_at IS NULL AND (
        u.full_name ILIKE :like ESCAPE '!' OR u.email::text ILIKE :like ESCAPE '!')))
"""


def _like(q: str | None) -> str | None:
    if q is None:
        return None
    return "%" + q.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"


async def list_people(
    ctx: Ctx, *, group: str, q: str | None, state: str | None, page: int
) -> PeoplePageOut:
    if group == "team" and not ctx.has("staff.view"):
        raise Forbidden("you cannot see the team")
    q = q.strip() if q else None
    if q is not None and len(q) < 2:
        raise field_error("query", "q", msg="Type at least 2 characters to search")
    params: dict[str, Any] = {
        "a": ctx.agency_id,
        "roles": GROUP_ROLES[group],
        "like": _like(q),
        "days": ctx.invite_rules.valid_days,
    }
    where = f"{_FROM}{_SEARCH} AND ({STATE_SQL[state]})"
    total, pending = (
        await ctx.db.execute(
            text(
                f"""
                SELECT
                  (SELECT count(*) {where}
                     AND CAST(:days AS integer) IS NOT NULL),
                  (SELECT count(*) {_FROM}
                     AND m.status = 'pending' AND m.invite_sent_at IS NOT NULL)
                """  # noqa: S608 - fixed fragments, every value is bound
            ),
            params,
        )
    ).one()
    rows = await ctx.db.execute(
        text(
            f"""
            SELECT m.id, u.id AS user_id,
                   CASE WHEN u.erased_at IS NULL THEN u.full_name ELSE '' END AS full_name,
                   CASE WHEN u.erased_at IS NULL THEN u.email::text ELSE '' END AS email,
                   r.key AS role, m.status, m.invite_sent_at, m.status_changed_at, m.created_at,
                   (SELECT count(*) FROM property_landlords pl
                     WHERE pl.agency_id = m.agency_id AND pl.user_id = u.id) AS properties,
                   (SELECT count(DISTINCT tt.tenancy_id) FROM tenancy_tenants tt
                     WHERE tt.agency_id = m.agency_id AND tt.user_id = u.id) AS tenancies
            {where} AND CAST(:days AS integer) IS NOT NULL
            ORDER BY lower(u.full_name), u.email, m.id
            LIMIT :lim OFFSET :off
            """  # noqa: S608 - fixed fragments, every value is bound
        ),
        params | {"lim": PAGE_SIZE, "off": (page - 1) * PAGE_SIZE},
    )
    now, days = datetime.now(UTC), ctx.invite_rules.valid_days
    items = [
        PeopleRowOut(
            membership_id=r.id,
            user_id=r.user_id,
            full_name=r.full_name,
            email=r.email,
            role=r.role,
            state=invite_state(r.status, r.invite_sent_at, now=now, valid_days=days),
            invited_at=r.invite_sent_at if r.status == "pending" else None,
            invite_expires_at=invite_expires_at(r.status, r.invite_sent_at, days),
            since=(
                r.status_changed_at
                if r.status != "pending"
                else (r.invite_sent_at or r.created_at)
            ),
            properties=r.properties,
            tenancies=r.tenancies,
            is_you=r.user_id == ctx.user_id,
        )
        for r in rows
    ]
    return PeoplePageOut(
        items=items,
        page=page,
        total=total,
        total_pages=max(1, ceil(total / PAGE_SIZE)),
        pending=pending,
    )
```

(`CAST(:days AS integer) IS NOT NULL` keeps the `days` parameter in every statement whichever state fragment is chosen, so one parameter dictionary serves them all.)

Edit `backend/app/people/router.py`: add above the `/{user_id}` route:

```python
@router.get("", response_model=PeoplePageOut)
async def list_people(
    group: PeopleGroup,
    q: str | None = Query(None, max_length=100),
    state: PeopleState | None = None,
    page: int = Query(1, ge=1, le=10_000),
    ctx: Ctx = Depends(require("people.view")),
) -> PeoplePageOut:
    return await listing.list_people(ctx, group=group, q=q, state=state, page=page)
```

(imports: `Query`; `listing`; `PeopleGroup`, `PeoplePageOut`, `PeopleState`).

- [ ] **Step 5: The person page**

Append to `backend/app/people/repository.py`:

```python
ACCESS_ACTIONS = (
    "member.invite",
    "member.resend_invite",
    "membership.activate",
    "member.remove",
    "member.restore",
    "member.role_change",
    "member.leave",
)


async def access_rows(db: AsyncSession, agency_id: UUID, user_id: UUID) -> list[Any]:
    """The person's memberships in this agency: id, role, status, invite_sent_at,
    status_changed_at, created_at."""
    rows = await db.execute(
        text(
            "SELECT m.id, r.key AS role, m.status, m.invite_sent_at, m.status_changed_at, "
            "m.created_at FROM memberships m JOIN roles r ON r.id = m.role_id "
            "WHERE m.agency_id = :a AND m.user_id = :u ORDER BY m.created_at, m.id"
        ),
        {"a": agency_id, "u": user_id},
    )
    return list(rows)


async def access_history(
    db: AsyncSession, agency_id: UUID, membership_ids: list[UUID], limit: int = 50
) -> list[Any]:
    """The audit rows about these memberships, newest first: created_at, action, to_role
    (a role change's new role), by_name (empty for an erased or unknown actor). Ids and
    role keys only are stored; the name is joined here."""
    if not membership_ids:
        return []
    rows = await db.execute(
        text(
            "SELECT al.created_at, al.action, al.metadata->>'to' AS to_role, "
            "coalesce(CASE WHEN au.erased_at IS NULL THEN au.full_name END, '') AS by_name "
            "FROM audit_log al LEFT JOIN users au ON au.id = al.actor_user_id "
            "WHERE al.agency_id = :a AND al.outcome = 'allowed' AND al.target_type = 'membership' "
            "AND al.target_id = ANY(:ids) AND al.action = ANY(:actions) "
            "ORDER BY al.created_at DESC, al.id DESC LIMIT :lim"
        ),
        {
            "a": agency_id,
            "ids": [str(i) for i in membership_ids],
            "actions": list(ACCESS_ACTIONS),
            "lim": limit,
        },
    )
    return list(rows)
```

Edit `backend/app/people/service.py`: in `get_person_detail`, after the line `blockers = await erase_blockers(ctx, user)` add:

```python
    access = await repo.access_rows(ctx.db, ctx.agency_id, user_id)
    history = await repo.access_history(ctx.db, ctx.agency_id, [a.id for a in access])
    now, days = datetime.now(UTC), ctx.invite_rules.valid_days
```

and pass to `PersonOut(...)`, after `applications=[...]`:

```python
        access=[
            AccessOut(
                membership_id=a.id,
                role=a.role,
                state=invite_state(a.status, a.invite_sent_at, now=now, valid_days=days),
                invited_at=a.invite_sent_at if a.status == "pending" else None,
                invite_expires_at=invite_expires_at(a.status, a.invite_sent_at, days),
                since=(
                    a.status_changed_at
                    if a.status != "pending"
                    else (a.invite_sent_at or a.created_at)
                ),
            )
            for a in access
        ],
        history=[
            AccessEventOut(at=e.created_at, action=e.action, role=e.to_role, by_name=e.by_name)
            for e in history
        ],
```

(imports: `UTC`, `datetime`; `invite_expires_at`, `invite_state`; `AccessEventOut`, `AccessOut`).

- [ ] **Step 6: Member actions**

Edit `backend/app/access/invites.py`: split the count out of `check_daily_cap`:

```python
async def sent_in_last_day(db: AsyncSession, agency_id: UUID) -> int:
    """Invite emails this workspace caused in the last 24 hours, from its audit rows."""
    return int(
        (
            await db.execute(
                text(
                    "SELECT count(*) FROM audit_log WHERE agency_id = :a AND outcome = 'allowed' "
                    "AND created_at > now() - interval '24 hours' "
                    "AND action IN ('member.invite', 'member.resend_invite', 'member.restore') "
                    "AND metadata->>'sent' = 'true'"
                ),
                {"a": agency_id},
            )
        ).scalar_one()
    )


async def check_daily_cap(db: AsyncSession, agency_id: UUID, cap: int) -> None:
    """Refuse when the workspace has sent `cap` invite emails in the last 24 hours. Two
    requests at the same moment can pass the cap by one; it is a brake on mass mailing, not
    an exact quota."""
    if await sent_in_last_day(db, agency_id) >= cap:
        raise Conflict(DAILY_CAP_MESSAGE)
```

Edit `backend/app/access/service.py`:

1. Split `send_invite_again` so the bulk action can skip the two checks it does itself. Replace it with:

```python
async def deliver_invite(ctx: "Ctx", idp: IdentityProvider, m: repo.MembershipRow) -> None:
    """Send the invite of a pending membership by the right path and start its days again.
    No gap or cap check: the callers do those."""
    person = await repo.invitee_by_id(ctx.db, m.user_id)
    if person is None or person.erased:
        raise NotFound("member not found")
    if person.signed_in_before or not await provider_resend(idp, person.email):
        invites.queue_invite_email(ctx.db, person.email)
    await repo.mark_invite_sent(ctx.db, m.id)


async def send_invite_again(ctx: "Ctx", idp: IdentityProvider, m: repo.MembershipRow) -> None:
    """Send (or send for the first time) one invite and start its days again (spec 12, D22).
    The caller audits."""
    rules = ctx.invite_rules
    if invites.sent_recently(m.invite_sent_at, rules.resend_gap_minutes):
        raise Conflict(invites.too_soon_message(rules.resend_gap_minutes))
    await invites.check_daily_cap(ctx.db, ctx.agency_id, rules.daily_cap)
    await deliver_invite(ctx, idp, m)
```

2. In `remove_member`, after `m = await _membership_in_agency(ctx, membership_id)` add `invites.require_row_permission(ctx, m.role_key, "staff.remove")`. (The existing message "an agency must keep at least one active admin" stays on this route; existing tests pin it.)

Create `backend/app/access/members.py`:

```python
"""Member actions added with People (spec 12, D22, D25, D26): restore, change role, leave and
resend all pending. Removal and the single resend stay in `access.service`."""

from uuid import UUID

from sqlalchemy import text

from app.access import invites
from app.access import repository as repo
from app.access.models import MembershipStatus
from app.access.schemas import ResendPendingOut
from app.access.service import audit, deliver_invite, send_invite_again
from app.auth.deps import Ctx
from app.auth.idp import IdentityProvider
from app.core.errors import Conflict, Forbidden, NotFound, ProblemError

LAST_ADMIN_MESSAGE = "An agency must keep at least one active admin."
NOT_REMOVED_MESSAGE = "Only access that was removed can be restored."
ERASED_MESSAGE = "This person's data has been erased, so their access cannot be restored."
ROLE_NOT_ACTIVE_MESSAGE = "Only an active team member's role can be changed."
SAME_ROLE_MESSAGE = "This person already has that role."
NOT_TEAM_MESSAGE = "Only team members can leave. Ask the agency to remove your access."
RESEND_BATCH = 50
GROUP_ROLES = {
    "team": ["agency_admin", "agency_staff"],
    "landlords": ["landlord"],
    "tenants": ["tenant"],
}


async def _lock_agency(ctx: Ctx) -> None:
    """The lock `remove_member` takes: one change to the team at a time per agency, so two
    requests cannot together leave it without an admin."""
    await ctx.db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:a, 0))"), {"a": str(ctx.agency_id)}
    )


async def _require_another_admin(ctx: Ctx) -> None:
    if await repo.count_active_admins(ctx.db, ctx.agency_id) <= 1:
        raise Conflict(LAST_ADMIN_MESSAGE)


async def _member(ctx: Ctx, membership_id: UUID) -> repo.MemberRow:
    member = await repo.get_member(ctx.db, membership_id)
    if member is None:  # pragma: no cover - the row was just written in this transaction
        raise RuntimeError("member not visible")
    return member


async def restore_member(ctx: Ctx, idp: IdentityProvider, membership_id: UUID) -> repo.MemberRow:
    """Removed access becomes a new invite; nobody gets access back silently (spec 12, D25)."""
    m = await repo.get_membership(ctx.db, membership_id)
    # RLS also shows the caller's own memberships in other agencies; never act on those here.
    if m is None or m.agency_id != ctx.agency_id:
        raise NotFound("member not found")
    invites.require_row_permission(ctx, m.role_key, "staff.invite")
    if m.status != MembershipStatus.removed:
        raise Conflict(NOT_REMOVED_MESSAGE)
    person = await repo.invitee_by_id(ctx.db, m.user_id)
    if person is None or person.erased:
        raise Conflict(ERASED_MESSAGE)
    if m.role_key in invites.TEAM_ROLES and await repo.team_role_of(
        ctx.db, ctx.agency_id, m.user_id
    ):
        raise Conflict(invites.ON_TEAM_MESSAGE)
    await send_invite_again(ctx, idp, m)
    await repo.set_membership_status(ctx.db, m.id, MembershipStatus.pending)
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action="member.restore",
        outcome="allowed",
        target_type="membership",
        target_id=str(m.id),
        metadata={"sent": True},
    )
    return await _member(ctx, m.id)


async def change_role(ctx: Ctx, membership_id: UUID, role_key: str) -> repo.MemberRow:
    """Admin to staff or staff to admin. A membership's role never changes, so this ends one
    membership and grants the other, in one transaction under the agency lock (spec 12, D26)."""
    if not ctx.has("staff.remove"):
        raise Forbidden("you cannot change team roles")
    await _lock_agency(ctx)
    m = await repo.get_membership(ctx.db, membership_id)
    if m is None or m.agency_id != ctx.agency_id or m.status == MembershipStatus.removed:
        raise NotFound("member not found")
    if m.role_key not in invites.TEAM_ROLES or m.status != MembershipStatus.active:
        raise Conflict(ROLE_NOT_ACTIVE_MESSAGE)
    if m.role_key == role_key:
        raise Conflict(SAME_ROLE_MESSAGE)
    if m.role_key == "agency_admin":
        await _require_another_admin(ctx)
    await repo.set_membership_status(ctx.db, m.id, MembershipStatus.removed)
    new_id = await repo.grant_active_membership(
        ctx.db, agency_id=ctx.agency_id, user_id=m.user_id, role_key=role_key, invited_by=ctx.user_id
    )
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action="member.role_change",
        outcome="allowed",
        target_type="membership",
        target_id=str(m.id),
        metadata={"from": m.role_key, "to": role_key, "membership_id": str(new_id)},
    )
    return await _member(ctx, new_id)


async def leave(ctx: Ctx) -> None:
    """A team member ends their own access. Landlords and tenants are on records the agency
    keeps, so they ask the agency instead."""
    if ctx.role_key not in invites.TEAM_ROLES:
        raise Conflict(NOT_TEAM_MESSAGE)
    await _lock_agency(ctx)
    if ctx.role_key == "agency_admin":
        await _require_another_admin(ctx)
    await repo.set_membership_status(ctx.db, ctx.membership_id, MembershipStatus.removed)
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action="member.leave",
        outcome="allowed",
        target_type="membership",
        target_id=str(ctx.membership_id),
    )


async def resend_pending(ctx: Ctx, idp: IdentityProvider, group: str) -> ResendPendingOut:
    """Send a new invite to everyone in the group who is Invited or Invite expired: at most 50
    a call, oldest first, skipping anyone sent to inside the gap (spec 12, D22). People added
    without an invite are never included."""
    invites.require_row_permission(ctx, GROUP_ROLES[group][0], "staff.invite")
    rules = ctx.invite_rules
    rows = await ctx.db.execute(
        text(
            "SELECT m.id FROM memberships m JOIN roles r ON r.id = m.role_id "
            "WHERE m.agency_id = :a AND r.key = ANY(:roles) AND m.status = 'pending' "
            "AND m.invite_sent_at IS NOT NULL ORDER BY m.invite_sent_at, m.id LIMIT :lim"
        ),
        {"a": ctx.agency_id, "roles": GROUP_ROLES[group], "lim": RESEND_BATCH},
    )
    left = rules.daily_cap - await invites.sent_in_last_day(ctx.db, ctx.agency_id)
    sent = skipped = failed = 0
    for membership_id in [r[0] for r in rows]:
        m = await repo.get_membership(ctx.db, membership_id)
        if m is None:  # pragma: no cover - read in this transaction
            continue
        if invites.sent_recently(m.invite_sent_at, rules.resend_gap_minutes):
            skipped += 1
            continue
        if left <= 0:
            failed += 1
            continue
        try:
            await deliver_invite(ctx, idp, m)
        except ProblemError:  # the provider refused or was unavailable for this person
            failed += 1
            continue
        sent += 1
        left -= 1
        await audit(
            ctx.db,
            agency_id=ctx.agency_id,
            actor_user_id=ctx.user_id,
            action="member.resend_invite",
            outcome="allowed",
            target_type="membership",
            target_id=str(m.id),
            metadata={"sent": True},
        )
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action="member.resend_pending",
        outcome="allowed",
        metadata={"group": group, "sent_count": sent, "skipped": skipped, "failed": failed},
    )
    return ResendPendingOut(sent=sent, skipped=skipped, failed=failed)
```

Append to `backend/app/access/schemas.py`:

```python
class RoleChangeIn(BaseModel):
    role: Literal["agency_admin", "agency_staff"]


class ResendPendingIn(BaseModel):
    group: Literal["team", "landlords", "tenants"]


class ResendPendingOut(BaseModel):
    sent: int
    skipped: int  # sent to inside the last 10 minutes
    failed: int  # the daily cap was reached or the email could not be sent
```

Edit `backend/app/access/router.py`. Change the `DELETE /members/{membership_id}` route's dependency to `require("staff.remove", "people.manage")` and add **above** the `/members/{membership_id}/resend-invite` route (fixed paths first):

```python
@router.post("/members/leave", status_code=204, response_class=Response)
async def leave(ctx: Ctx = Depends(get_ctx)) -> Response:
    await members.leave(ctx)
    await ctx.db.commit()
    return Response(status_code=204)


@router.post(
    "/members/resend-pending",
    response_model=ResendPendingOut,
    dependencies=[Depends(rate_limit("invite", "rate_limit_invite_per_minute"))],
)
async def resend_pending(
    body: ResendPendingIn,
    request: Request,
    ctx: Ctx = Depends(require("staff.invite", "people.manage")),
) -> ResendPendingOut:
    out = await members.resend_pending(ctx, request.app.state.idp, body.group)
    await _commit_and_send(ctx, request)
    return out


@router.post(
    "/members/{membership_id}/restore",
    response_model=MemberOut,
    dependencies=[Depends(rate_limit("invite", "rate_limit_invite_per_minute"))],
)
async def restore(
    membership_id: UUID,
    request: Request,
    ctx: Ctx = Depends(require("staff.invite", "people.manage")),
) -> MemberOut:
    member = await members.restore_member(ctx, request.app.state.idp, membership_id)
    await _commit_and_send(ctx, request)
    return _member_out(member, ctx.invite_rules.valid_days)


@router.post("/members/{membership_id}/role", response_model=MemberOut)
async def change_role(
    membership_id: UUID, body: RoleChangeIn, ctx: Ctx = Depends(require("staff.invite"))
) -> MemberOut:
    member = await members.change_role(ctx, membership_id, body.role)
    await ctx.db.commit()
    return _member_out(member, ctx.invite_rules.valid_days)
```

(imports: `members` from `app.access`; `get_ctx`; the three schemas). The test `test_every_place_that_can_invite_sends_the_queued_email` of B-6 still passes: `members.py` calls `deliver_invite` and `send_invite_again`, not `invite_member`.

A team invite that is cancelled and restored inside 10 minutes is refused as too soon; that is the same brake as on Resend and is intended.

- [ ] **Step 7: Run the tests**

Run: `uv run pytest -q tests/integration/test_people_list_api.py tests/integration/test_member_actions_api.py tests/integration/test_invites.py tests/integration/test_members_api.py tests/integration/test_people_api.py tests/isolation`
Expected: all pass. Then the backend gate.

- [ ] **Step 8: Commit**

```bash
git add backend/app/access backend/app/people backend/app/core/errors.py backend/tests
git commit -m "feat(people): one People list with restore, role change, leave and resend all pending" --trailer "Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>"
```

---

### Task B-8: Operator console, part 1: overview, workspaces, the workspace page, advertising, suspend and reinstate

A new package `app/platform` holds the operator's view of workspaces. Every read and write goes through the `operator_*` functions of B-1 on a session that has only the user scope (`require_operator` sets it); the package never sets an agency scope.

**Files:**

- Create: `backend/app/platform/__init__.py` (empty), `schemas.py`, `repository.py`, `service.py`, `router.py`
- Modify: `backend/app/main.py`
- Modify: `backend/tests/auth_helpers.py`, `backend/tests/factories.py`
- Modify: `backend/tests/isolation/test_isolation_matrix.py`
- Create: `backend/tests/integration/test_operator_workspaces_api.py`

**Interfaces:**

- Consumes: the `operator_*` functions and permission keys (B-1); `require_operator`, `OperatorCtx` (`app.marketplace.operators`); `moderation.report_groups`; `send_account_emails`; `raised_word`, `is_insufficient_privilege`; `invite_state`.
- Produces: `app.platform.repository.call(db, sql, **params)`; `app.platform.service.overview`, `workspaces`, `workspace`, `workspace_action`, `run`, `audit_action`, `REFUSALS`, `refusal(word)`, classes `NoChange` (409 `no-change`), `OutOfDate` (409 `out-of-date`); routes `GET /api/v1/operator/overview`, `GET /workspaces`, `GET /workspaces/{workspace_id}`, `POST /workspaces/{workspace_id}/advertising`, `/suspend`, `/reinstate`; schemas `OverviewOut`, `OperatorWorkspaceRowOut`, `OperatorWorkspacesOut`, `OperatorWorkspaceOut`, `OperatorActionOut`, `ReasonIn`, `AdvertisingIn`.
- Produces (tests): `tests.auth_helpers.login_as_operator(client, cognito, engine, name="Olive Operator") -> {user, email, csrf}`; `tests.factories.operator_audit_rows(engine, actor_user_id, action=None)`.

- [ ] **Step 1: Write the failing tests**

Append to `backend/tests/auth_helpers.py` (import `make_operator` from `tests.factories`):

```python
async def login_as_operator(
    client: AsyncClient, cognito: FakeCognito, engine: AsyncEngine, name: str = "Olive Operator"
) -> dict[str, Any]:
    """Sign in (cookie session) as a new platform operator with no membership anywhere."""
    sub, email = f"sub-{uuid.uuid4()}", f"operator-{uuid.uuid4().hex[:8]}@example.test"
    user = await create_user(engine, sub=sub, email=email, full_name=name)
    await make_operator(engine, user)
    r = await login_as(client, cognito, sub=sub, email=email, name=name)
    assert r.status_code == 302, r.text
    return {"user": user, "email": email, "csrf": (await me(client))["csrf_token"]}
```

Append to `backend/tests/factories.py`, under the sub-project 12 banner:

```python
async def operator_audit_rows(
    engine: AsyncEngine, actor_user_id: UUID, action: str | None = None
) -> list[dict[str, Any]]:
    """One operator's audit rows (they have no agency), oldest first."""
    async with engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT action, outcome, target_type, target_id, metadata FROM audit_log "
                "WHERE agency_id IS NULL AND actor_user_id = :u "
                "AND (CAST(:act AS text) IS NULL OR action = :act) ORDER BY id"
            ),
            {"u": actor_user_id, "act": action},
        )
        return [dict(r._mapping) for r in rows]
```

Create `backend/tests/integration/test_operator_workspaces_api.py`:

```python
"""Spec 12, D30 to D35 and D39: what an operator sees of a workspace and what they can do."""

import uuid
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import login_as_operator
from tests.factories import (
    create_membership,
    create_postcode_sector,
    create_signed_up_agency,
    create_user,
    new_sector,
    operator_audit_rows,
    set_last_login,
    set_workspace_state,
)
from tests.fakes import FakeEmailSender
from tests.integration.test_marketplace_public_api import _live
from tests.oidc_fakes import FakeCognito

pytestmark = pytest.mark.integration
BASE = "/api/v1/operator"
REASON = "Checked the redress and client money details"


async def _waiting_agency(engine: AsyncEngine, label: str | None = None) -> tuple[UUID, str, str]:
    """(agency, founder's email, name on listings) of an agency made by sign-up."""
    email = f"founder-{uuid.uuid4().hex[:8]}@example.test"
    founder = await create_user(engine, email=email, full_name="Fay Founder")
    await set_last_login(engine, founder)
    label = label or f"Lets {uuid.uuid4().hex[:8]}"
    agency, _ = await create_signed_up_agency(engine, founder, name=f"{label} Ltd", label=label)
    return agency, email, label


async def test_overview_counts_move_with_the_platform(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    await login_as_operator(client, cognito, migrator_engine)
    before = (await client.get(f"{BASE}/overview")).json()
    agency, _, _ = await _waiting_agency(migrator_engine)
    after = (await client.get(f"{BASE}/overview")).json()
    assert after["agencies"]["active"] == before["agencies"]["active"] + 1
    assert after["waiting_to_advertise"] == before["waiting_to_advertise"] + 1
    assert after["new_7_days"] == before["new_7_days"] + 1
    assert after["open_report_listings"] == before["open_report_listings"]
    await set_workspace_state(migrator_engine, agency, status="suspended")
    suspended = (await client.get(f"{BASE}/overview")).json()
    assert suspended["agencies"]["suspended"] == before["agencies"]["suspended"] + 1
    assert suspended["agencies"]["active"] == before["agencies"]["active"]


async def test_the_list_filters_searches_and_orders_the_queue(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    await login_as_operator(client, cognito, migrator_engine)
    tag = uuid.uuid4().hex[:8]
    first, first_email, _ = await _waiting_agency(migrator_engine, f"Queue {tag} A")
    second, _, _ = await _waiting_agency(migrator_engine, f"Queue {tag} B")
    listed = (await client.get(f"{BASE}/workspaces", params={"q": f"queue {tag}"})).json()
    assert [w["id"] for w in listed["items"]] == [str(second), str(first)]  # newest first
    assert (listed["total"], listed["page"], listed["total_pages"]) == (2, 1, 1)
    row = listed["items"][1]
    assert (row["kind"], row["status"], row["advertising_status"]) == ("agency", "active", "waiting")
    assert (row["admins"], row["staff"], row["properties"], row["live_listings"]) == (1, 0, 0, 0)
    queue = (
        await client.get(f"{BASE}/workspaces", params={"q": f"queue {tag}", "advertising": "waiting"})
    ).json()
    assert [w["id"] for w in queue["items"]] == [str(first), str(second)]  # oldest first
    by_email = (await client.get(f"{BASE}/workspaces", params={"q": first_email.upper()})).json()
    assert [w["id"] for w in by_email["items"]] == [str(first)]
    none = (await client.get(f"{BASE}/workspaces", params={"q": f"queue {tag}", "kind": "self_managed"})).json()
    assert none["items"] == [] and none["total"] == 0
    for bad in ({"kind": "company"}, {"status": "gone"}, {"advertising": "yes"}, {"created_days": 5}, {"page": 0}):
        assert (await client.get(f"{BASE}/workspaces", params=bad)).status_code == 422, bad


async def test_the_workspace_page_shows_who_runs_it_and_no_records(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    await login_as_operator(client, cognito, migrator_engine)
    sector = new_sector()
    await create_postcode_sector(migrator_engine, sector)
    agency, _, slug = await _live(migrator_engine, sector=sector)
    admin = await create_user(migrator_engine, full_name="Ada Admin", email=f"ada-{uuid.uuid4().hex[:6]}@example.test")
    await create_membership(migrator_engine, agency, admin, "agency_admin")
    tenant = await create_user(migrator_engine, full_name="Tess Tenant-Marker")
    await create_membership(migrator_engine, agency, tenant, "tenant")
    body: dict[str, Any] = (await client.get(f"{BASE}/workspaces/{agency}")).json()
    assert [(p["full_name"], p["role"], p["state"]) for p in body["people"]] == [
        ("Ada Admin", "agency_admin", "active")
    ]
    assert [(listing["slug"], listing["hidden"]) for listing in body["listings"]] == [(slug, False)]
    assert body["history"] == [] and body["cmp_state"] == "not_recorded"
    assert "Tess Tenant-Marker" not in str(body)
    assert (await client.get(f"{BASE}/workspaces/{uuid.uuid4()}")).status_code == 404


async def test_approving_carries_the_name_the_operator_saw(
    client: AsyncClient, cognito: FakeCognito, outbox: FakeEmailSender, migrator_engine: AsyncEngine
) -> None:
    operator = await login_as_operator(client, cognito, migrator_engine)
    h = {"X-CSRF-Token": operator["csrf"]}
    agency, founder_email, label = await _waiting_agency(migrator_engine)
    url = f"{BASE}/workspaces/{agency}/advertising"
    stale = await client.post(
        url, json={"decision": "approve", "reason": REASON, "public_label": "Old Name"}, headers=h
    )
    assert (stale.status_code, stale.json()["type"]) == (409, "out-of-date")
    short = await client.post(
        url, json={"decision": "approve", "reason": "ok", "public_label": label}, headers=h
    )
    assert short.status_code == 422 and "Give a reason of at least 10 characters" in short.text
    done = await client.post(
        url, json={"decision": "approve", "reason": REASON, "public_label": label}, headers=h
    )
    assert done.status_code == 200, done.text
    body = done.json()
    assert body["workspace"]["advertising_status"] == "approved"
    assert (body["emails_sent"], body["emails_failed"]) == (1, 0)
    assert [h_["action"] for h_ in body["workspace"]["history"]] == ["advertising.approve"]
    assert body["workspace"]["history"][0]["operator_name"] == "Olive Operator"
    assert [e.to for e in outbox.of_type("advertising.approved")] == [founder_email]
    [audited] = await operator_audit_rows(migrator_engine, operator["user"], "operator.advertising_approve")
    assert (audited["target_type"], audited["target_id"]) == ("agency", str(agency))
    assert list(audited["metadata"]) == ["action_id"]  # ids only: no reason, no name
    again = await client.post(
        url, json={"decision": "approve", "reason": REASON, "public_label": label}, headers=h
    )
    assert (again.status_code, again.json()["type"]) == (409, "no-change")


async def test_refusing_shows_the_reason_to_the_workspace(
    client: AsyncClient, cognito: FakeCognito, outbox: FakeEmailSender, migrator_engine: AsyncEngine
) -> None:
    operator = await login_as_operator(client, cognito, migrator_engine)
    agency, founder_email, _ = await _waiting_agency(migrator_engine)
    r = await client.post(
        f"{BASE}/workspaces/{agency}/advertising",
        json={"decision": "refuse", "reason": "Add your redress scheme and try again"},
        headers={"X-CSRF-Token": operator["csrf"]},
    )
    assert r.status_code == 200, r.text
    workspace = r.json()["workspace"]
    assert (workspace["advertising_status"], workspace["advertising_note"]) == (
        "refused",
        "Add your redress scheme and try again",
    )
    [email] = outbox.of_type("advertising.refused")
    assert email.to == founder_email and "redress" not in email.text  # the reason is not emailed


async def test_suspending_hides_the_listings_and_reinstating_returns_them(
    client: AsyncClient, cognito: FakeCognito, outbox: FakeEmailSender, migrator_engine: AsyncEngine
) -> None:
    operator = await login_as_operator(client, cognito, migrator_engine)
    h = {"X-CSRF-Token": operator["csrf"]}
    sector = new_sector()
    await create_postcode_sector(migrator_engine, sector)
    agency, _, slug = await _live(migrator_engine, sector=sector)
    public = f"/api/v1/public/marketplace/listings/{slug}"
    assert (await client.get(public)).status_code == 200
    r = await client.post(
        f"{BASE}/workspaces/{agency}/suspend", json={"reason": "Reported as a scam many times"}, headers=h
    )
    assert r.status_code == 200, r.text
    workspace = r.json()["workspace"]
    assert (workspace["status"], workspace["suspension_note"], workspace["live_listings"]) == (
        "suspended",
        "Reported as a scam many times",
        0,
    )
    assert (await client.get(public)).status_code == 410
    twice = await client.post(f"{BASE}/workspaces/{agency}/suspend", json={"reason": REASON}, headers=h)
    assert (twice.status_code, twice.json()["type"]) == (409, "no-change")
    back = await client.post(f"{BASE}/workspaces/{agency}/reinstate", json={"reason": REASON}, headers=h)
    assert back.json()["workspace"]["status"] == "active"
    assert (await client.get(public)).status_code == 200
    actions = [a["action"] for a in await operator_audit_rows(migrator_engine, operator["user"])]
    assert actions[-2:] == ["operator.workspace_suspend", "operator.workspace_reinstate"]
    missing = await client.post(f"{BASE}/workspaces/{uuid.uuid4()}/suspend", json={"reason": REASON}, headers=h)
    assert missing.status_code == 404
```

(The `_live` agency has no admin, so no email is expected in the last test; `emails_sent` is 0.)

- [ ] **Step 2: Run them and see them fail**

Run: `uv run pytest -q tests/integration/test_operator_workspaces_api.py`
Expected: 404 on every route.

- [ ] **Step 3: Schemas**

Create `backend/app/platform/schemas.py`:

```python
"""What the operator console shows of a workspace (spec 12, D31): the public names, counts,
the details the workspace states about itself and the people who run it. Never a tenancy,
a tenant, a landlord, an address of a property, rent, a message or a document."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict

from app.workspaces.schemas import WorkspaceDetailsOut


def _reason(value: str) -> str:
    reason = value.strip()
    if len(reason) < 10:
        raise ValueError("Give a reason of at least 10 characters")
    if len(reason) > 500:
        raise ValueError("Enter up to 500 characters")
    return reason


Reason = Annotated[str, AfterValidator(_reason)]
WorkspaceKind = Literal["agency", "self_managed"]
WorkspaceStatus = Literal["active", "suspended"]
AdvertisingStatus = Literal["waiting", "approved", "refused"]


class StatusCounts(BaseModel):
    active: int
    suspended: int


class OverviewOut(BaseModel):
    agencies: StatusCounts
    landlords: StatusCounts
    waiting_to_advertise: int
    open_report_listings: int
    new_7_days: int
    new_30_days: int


class OperatorWorkspaceRowOut(BaseModel):
    id: UUID
    name: str
    public_label: str
    owner_name: str | None  # self-managed workspaces: the owner's name
    kind: WorkspaceKind
    status: WorkspaceStatus
    advertising_status: AdvertisingStatus
    created_at: datetime
    admins: int
    staff: int
    properties: int
    active_tenancies: int
    live_listings: int
    last_team_sign_in: datetime | None


class OperatorWorkspacesOut(BaseModel):
    items: list[OperatorWorkspaceRowOut]
    page: int
    total: int
    total_pages: int


class OperatorPersonOut(BaseModel):
    """An admin or the owner of the workspace: the people responsible for it."""

    user_id: UUID
    full_name: str
    email: str
    role: str
    state: str


class OperatorListingRefOut(BaseModel):
    slug: str
    headline: str
    town: str
    hidden: bool  # taken down by an operator


class OperatorHistoryOut(BaseModel):
    id: UUID
    action: str
    reason: str
    operator_name: str
    created_at: datetime


class OperatorWorkspaceOut(OperatorWorkspaceRowOut, WorkspaceDetailsOut):
    same_name_workspaces: int
    people: list[OperatorPersonOut]
    listings: list[OperatorListingRefOut]
    history: list[OperatorHistoryOut]


class OperatorActionOut(BaseModel):
    workspace: OperatorWorkspaceOut
    emails_sent: int
    emails_failed: int


class ReasonIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: Reason


class AdvertisingIn(ReasonIn):
    decision: Literal["approve", "refuse"]
    # For an approval: the name on listings the operator was shown. Required then.
    public_label: str | None = None
```

- [ ] **Step 4: Repository and service**

Create `backend/app/platform/repository.py`:

```python
"""Calls to the operator functions of migration 0024. The session carries the user scope
only; each function checks that the scoped user is an operator before it reads anything."""

import json
from typing import Any
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db_errors import is_insufficient_privilege
from app.core.errors import Forbidden
from app.marketplace.models import MarketplaceListing


async def call(db: AsyncSession, sql: str, **params: Any) -> Any:
    """Run one `SELECT operator_...(...)` and return its value (JSON decoded). A refusal word
    (SQLSTATE P0001) is left for the service to map; a lost operator role is a 403."""
    try:
        value = (await db.execute(text(sql), params)).scalar_one()
    except DBAPIError as exc:
        if is_insufficient_privilege(exc):
            raise Forbidden() from exc
        raise
    return json.loads(value) if isinstance(value, str | bytes) else value


async def workspace_listings(db: AsyncSession, agency_id: UUID, limit: int = 50) -> list[Any]:
    """The workspace's rows in the public copy: nothing here that the public site does not
    show, plus whether an operator has taken the listing down."""
    M = MarketplaceListing
    rows = await db.execute(
        select(M.slug, M.headline, M.town, M.hidden_at)
        .where(M.agency_id == agency_id)
        .order_by(M.published_at.desc(), M.slug)
        .limit(limit)
    )
    return list(rows)
```

Note on `call`: `operator_workspace_action` and the other functions that return `uuid` come back as `UUID` objects, the `jsonb` ones as dictionaries or lists (the driver decodes them; the `json.loads` branch covers a driver that does not).

Create `backend/app/platform/service.py`:

```python
"""The operator console's workspace actions (spec 12, D30 to D35). Each write: the function
(which writes the `operator_actions` history row), one audit row with ids only, the commit,
then the account emails. A failed email never undoes the action."""

from datetime import UTC, datetime
from math import ceil
from typing import Any
from uuid import UUID

from sqlalchemy.exc import DBAPIError

from app.access.invites import invite_state
from app.access.service import audit
from app.core.account_email import send_account_emails
from app.core.config import Settings
from app.core.db_errors import raised_word
from app.core.email import EmailSender
from app.core.errors import Conflict, NotFound, ProblemError
from app.marketplace import moderation
from app.marketplace.operators import OperatorCtx
from app.platform import repository as repo
from app.platform.schemas import (
    OperatorActionOut,
    OperatorListingRefOut,
    OperatorPersonOut,
    OperatorWorkspaceOut,
    OperatorWorkspacesOut,
    OverviewOut,
    StatusCounts,
)

PAGE_SIZE = 25


class NoChange(Conflict):
    type_ = "no-change"
    title = "Nothing to change"


class OutOfDate(Conflict):
    type_ = "out-of-date"
    title = "This page is out of date"


# The refusal words the operator functions raise (SQLSTATE P0001) and their answers.
REFUSALS: dict[str, tuple[type[ProblemError], str]] = {
    "not_found": (NotFound, "not found"),
    "no_change": (NoChange, "Nothing to change: the workspace is already in that state."),
    "stale_state": (
        OutOfDate,
        "The name shown on listings changed while you were reading. Reload and look again.",
    ),
    "not_agency": (Conflict, "Only an agency can be given an admin."),
    "already_admin": (Conflict, "This person is already an admin of this agency."),
    "not_pending": (Conflict, "This membership is not waiting for an invite."),
    "too_soon": (Conflict, "An invite was sent to this person in the last 10 minutes."),
    "no_account": (Conflict, "No account uses this email. The person must sign in once first."),
    "already_operator": (Conflict, "This person is already an operator."),
    "not_operator": (NotFound, "not found"),
    "self": (Conflict, "You cannot remove yourself."),
    "last_operator": (Conflict, "The last operator cannot be removed."),
}


def refusal(word: str) -> ProblemError:
    """A new answer for a refusal word."""
    kind, message = REFUSALS[word]
    return kind(message)


async def run(ctx: OperatorCtx, sql: str, **params: Any) -> Any:
    """`repo.call` for a function that can refuse: the refusal word becomes its answer."""
    try:
        return await repo.call(ctx.db, sql, **params)
    except DBAPIError as exc:
        word = raised_word(exc)
        if word not in REFUSALS:
            raise
        raise refusal(word) from exc


async def audit_action(
    ctx: OperatorCtx, action: str, target_type: str, target_id: object, action_id: object = None
) -> None:
    """One audit row with no agency and ids only (spec 12, section 7.7)."""
    await audit(
        ctx.db,
        agency_id=None,
        actor_user_id=ctx.user_id,
        action=action,
        outcome="allowed",
        target_type=target_type,
        target_id=str(target_id),
        metadata={"action_id": str(action_id)} if action_id else None,
    )


async def overview(ctx: OperatorCtx) -> OverviewOut:
    counts = await repo.call(ctx.db, "SELECT operator_overview()")
    reports = await moderation.report_groups(ctx.db, 1)
    return OverviewOut(
        agencies=StatusCounts(active=counts["agencies_active"], suspended=counts["agencies_suspended"]),
        landlords=StatusCounts(active=counts["landlords_active"], suspended=counts["landlords_suspended"]),
        waiting_to_advertise=counts["waiting_to_advertise"],
        open_report_listings=reports.total,
        new_7_days=counts["new_7_days"],
        new_30_days=counts["new_30_days"],
    )


async def workspaces(
    ctx: OperatorCtx,
    *,
    q: str | None,
    kind: str | None,
    status: str | None,
    advertising: str | None,
    created_days: int | None,
    page: int,
) -> OperatorWorkspacesOut:
    data = await repo.call(
        ctx.db,
        "SELECT operator_workspaces(:q, :kind, :status, :advertising, :days, :lim, :off)",
        q=q,
        kind=kind,
        status=status,
        advertising=advertising,
        days=created_days,
        lim=PAGE_SIZE,
        off=(page - 1) * PAGE_SIZE,
    )
    return OperatorWorkspacesOut(
        items=data["items"],
        page=page,
        total=data["total"],
        total_pages=max(1, ceil(data["total"] / PAGE_SIZE)),
    )


def _when(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


async def workspace(ctx: OperatorCtx, workspace_id: UUID, valid_days: int) -> OperatorWorkspaceOut:
    data = await repo.call(ctx.db, "SELECT operator_workspace(:id)", id=workspace_id)
    if data is None:
        raise NotFound("not found")
    now = datetime.now(UTC)
    people = [
        OperatorPersonOut(
            user_id=p["user_id"],
            full_name=p["full_name"],
            email=p["email"],
            role=p["role"],
            state=invite_state(
                p["status"], _when(p["invite_sent_at"]), now=now, valid_days=valid_days
            ),
        )
        for p in data.pop("people")
    ]
    listings = [
        OperatorListingRefOut(
            slug=row.slug, headline=row.headline, town=row.town, hidden=row.hidden_at is not None
        )
        for row in await repo.workspace_listings(ctx.db, workspace_id)
    ]
    return OperatorWorkspaceOut(**data, people=people, listings=listings)


# decision or action -> (audit action, email type)
_ACTIONS = {
    "approve": ("operator.advertising_approve", "advertising.approved"),
    "refuse": ("operator.advertising_refuse", "advertising.refused"),
    "suspend": ("operator.workspace_suspend", "workspace.suspended"),
    "reinstate": ("operator.workspace_reinstate", "workspace.reinstated"),
}


async def workspace_action(
    ctx: OperatorCtx,
    sender: EmailSender,
    settings: Settings,
    workspace_id: UUID,
    *,
    action: str,
    reason: str,
    label: str | None = None,
) -> OperatorActionOut:
    """Approve, refuse, suspend or reinstate. Commits, then emails the people who run the
    workspace. The reason of a refusal or suspension is stored on the workspace for them to
    read in the app; it is never put in an email."""
    audit_as, email_type = _ACTIONS[action]
    action_id = await run(
        ctx,
        "SELECT operator_workspace_action(:id, :action, :reason, :label)",
        id=workspace_id,
        action=action,
        reason=reason,
        label=label,
    )
    await audit_action(ctx, audit_as, "agency", workspace_id, action_id)
    detail = await workspace(ctx, workspace_id, settings.invite_valid_days)
    recipients = [p.email for p in detail.people if p.state == "active"]
    await ctx.db.commit()
    sent, failed = await send_account_emails(
        sender, email_type, recipients, settings.app_base_url
    )
    return OperatorActionOut(workspace=detail, emails_sent=sent, emails_failed=failed)
```

- [ ] **Step 5: Routes**

Create `backend/app/platform/router.py`:

```python
"""Operator API for workspaces (spec 12, section 8.3). Mounted under the same prefix as the
marketplace operator routes."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request

from app.core.errors import field_error
from app.marketplace.operators import OperatorCtx, require_operator
from app.platform import service
from app.platform.schemas import (
    AdvertisingIn,
    AdvertisingStatus,
    OperatorActionOut,
    OperatorWorkspaceOut,
    OperatorWorkspacesOut,
    OverviewOut,
    ReasonIn,
    WorkspaceKind,
    WorkspaceStatus,
)

router = APIRouter(prefix="/api/v1/operator", tags=["operator"])
_view = require_operator("platform.workspaces.view")
_manage = require_operator("platform.workspaces.manage")
CREATED_DAYS = (7, 30)


@router.get("/overview", response_model=OverviewOut)
async def get_overview(ctx: OperatorCtx = Depends(_view)) -> OverviewOut:
    return await service.overview(ctx)


@router.get("/workspaces", response_model=OperatorWorkspacesOut)
async def list_workspaces(
    q: Annotated[str | None, Query(min_length=2, max_length=320)] = None,
    kind: WorkspaceKind | None = None,
    status: WorkspaceStatus | None = None,
    advertising: AdvertisingStatus | None = None,
    created_days: int | None = None,
    page: Annotated[int, Query(ge=1, le=10_000)] = 1,
    ctx: OperatorCtx = Depends(_view),
) -> OperatorWorkspacesOut:
    if created_days is not None and created_days not in CREATED_DAYS:
        raise field_error("query", "created_days", msg="Choose 7 or 30 days")
    return await service.workspaces(
        ctx,
        q=q.strip().lower() if q else None,
        kind=kind,
        status=status,
        advertising=advertising,
        created_days=created_days,
        page=page,
    )


@router.get("/workspaces/{workspace_id}", response_model=OperatorWorkspaceOut)
async def get_workspace(
    workspace_id: UUID, request: Request, ctx: OperatorCtx = Depends(_view)
) -> OperatorWorkspaceOut:
    return await service.workspace(
        ctx, workspace_id, request.app.state.settings.invite_valid_days
    )


async def _act(
    request: Request, ctx: OperatorCtx, workspace_id: UUID, action: str, reason: str,
    label: str | None = None,
) -> OperatorActionOut:
    return await service.workspace_action(
        ctx,
        request.app.state.email,
        request.app.state.settings,
        workspace_id,
        action=action,
        reason=reason,
        label=label,
    )


@router.post("/workspaces/{workspace_id}/advertising", response_model=OperatorActionOut)
async def decide_advertising(
    workspace_id: UUID, body: AdvertisingIn, request: Request, ctx: OperatorCtx = Depends(_manage)
) -> OperatorActionOut:
    if body.decision == "approve" and not body.public_label:
        raise field_error("body", "public_label", msg="Send the name you were shown")
    return await _act(request, ctx, workspace_id, body.decision, body.reason, body.public_label)


@router.post("/workspaces/{workspace_id}/suspend", response_model=OperatorActionOut)
async def suspend(
    workspace_id: UUID, body: ReasonIn, request: Request, ctx: OperatorCtx = Depends(_manage)
) -> OperatorActionOut:
    return await _act(request, ctx, workspace_id, "suspend", body.reason)


@router.post("/workspaces/{workspace_id}/reinstate", response_model=OperatorActionOut)
async def reinstate(
    workspace_id: UUID, body: ReasonIn, request: Request, ctx: OperatorCtx = Depends(_manage)
) -> OperatorActionOut:
    return await _act(request, ctx, workspace_id, "reinstate", body.reason)
```

The search text is lower-cased before it reaches the function, which compares it with `ILIKE` for names and as `citext` for the exact email, so case never matters. Edit `backend/app/main.py`: import `from app.platform.router import router as platform_router` and add `app.include_router(platform_router)` after `app.include_router(operator_router)`.

- [ ] **Step 6: The isolation matrix learns the new operator routes**

Edit `backend/tests/isolation/test_isolation_matrix.py`:

1. Append to `OPERATOR_ENDPOINTS`:

```python
    ("GET", "/api/v1/operator/overview", None),
    ("GET", "/api/v1/operator/workspaces", None),
    ("GET", "/api/v1/operator/workspaces/{workspace_id}", None),
    (
        "POST",
        "/api/v1/operator/workspaces/{workspace_id}/advertising",
        {"decision": "refuse", "reason": "a reason long enough"},
    ),
    ("POST", "/api/v1/operator/workspaces/{workspace_id}/suspend", {"reason": "a reason long enough"}),
    ("POST", "/api/v1/operator/workspaces/{workspace_id}/reinstate", {"reason": "a reason long enough"}),
```

2. Replace the `OPERATOR_ROUTES` line with `OPERATOR_ROUTES = {(m, _template(p.split("?")[0])) for m, p, _ in OPERATOR_ENDPOINTS}` (move it below the definition of `_template` if that helper is defined later in the file), and in `test_matrix_covers_every_route` compare operator paths with `_template(path)` instead of `path.replace("{slug}", "{}")`. **Confirm** that `_template` turns every `{name}` into `{}`.
3. In `test_operator_routes_refuse_every_member_role`, replace `path.format(slug=slug)` with `path.format(slug=slug, workspace_id=world["agency"], user_id=uuid.uuid4(), membership_id=uuid.uuid4())` (**Confirm** the name of the agency in that test's world), and after the loop also assert the workspace was not touched:

```python
    async with migrator_engine.connect() as conn:
        state = (
            await conn.execute(
                text("SELECT status, advertising_status FROM agencies WHERE id = :a"),
                {"a": world["agency"]},
            )
        ).one()
    assert tuple(state) == ("active", "approved")
```

4. `test_an_operator_without_membership_reaches_no_agency_route` is unchanged: it probes agency routes, which the new operator still cannot reach.

- [ ] **Step 7: Run the tests**

Run: `uv run pytest -q tests/integration/test_operator_workspaces_api.py tests/integration/test_operator_functions.py tests/integration/test_marketplace_operator_api.py tests/isolation`
Expected: all pass (**Confirm** the name of the existing operator API test file). Then the backend gate.

- [ ] **Step 8: Commit**

```bash
git add backend/app/platform backend/app/main.py backend/tests
git commit -m "feat(operator): overview, workspaces and advertising, suspend and reinstate" --trailer "Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>"
```

---

### Task B-9: Operator console, part 2: recovery admin, create an agency, operators, activity, account lookup

**Files:**

- Modify: `backend/app/platform/schemas.py`, `repository.py`, `service.py`, `router.py`
- Modify: `backend/tests/isolation/test_isolation_matrix.py`
- Create: `backend/tests/integration/test_operator_admin_api.py`
- Create: `backend/tests/integration/test_operator_operators_api.py`
- Create: `backend/tests/integration/test_operator_activity_api.py`
- Create: `backend/tests/integration/test_operator_accounts_api.py`

**Interfaces:**

- Consumes: `resolve_invitee`, `IdentityMismatch` (B-6); `service.run`, `audit_action`, `workspace` (B-8); `operator_add_admin`, `operator_create_agency`, `operator_grant`, `operator_revoke`, `operator_activity`, `operator_account`, `operator_resend_invite` (B-1); `check_name` (B-4); rate-limit bucket `account-lookup`.
- Produces: routes `POST /api/v1/operator/workspaces`, `POST /workspaces/{workspace_id}/admins`, `GET /operators`, `POST /operators`, `POST /operators/{user_id}/remove`, `GET /activity`, `POST /accounts/lookup`, `POST /memberships/{membership_id}/resend-invite`; schemas `AdminInviteIn`, `OperatorAgencyIn`, `OperatorOut`, `OperatorAddIn`, `ActivityOut`, `AccountLookupIn`, `AccountOut`.

- [ ] **Step 1: Write the failing tests**

Create `backend/tests/integration/test_operator_admin_api.py`:

```python
"""Spec 12, D33 and D34: an operator invites an admin to an agency, or creates the agency."""

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import login_as, login_as_operator, me
from tests.factories import (
    create_agency,
    create_membership,
    create_self_managed_workspace,
    create_user,
    operator_audit_rows,
    set_last_login,
)
from tests.fakes import FakeEmailSender, FakeIdentityProvider
from tests.oidc_fakes import FakeCognito

pytestmark = pytest.mark.integration
BASE = "/api/v1/operator"
REASON = "The only admin has left the company"


def _email() -> str:
    return f"admin-{uuid.uuid4().hex[:10]}@example.test"


async def test_a_recovery_admin_is_an_ordinary_invite(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    outbox: FakeEmailSender,
    migrator_engine: AsyncEngine,
) -> None:
    operator = await login_as_operator(client, cognito, migrator_engine)
    h = {"X-CSRF-Token": operator["csrf"]}
    agency = await create_agency(migrator_engine)
    old_admin_email = _email()
    old_admin = await create_user(migrator_engine, email=old_admin_email)
    await create_membership(migrator_engine, agency, old_admin, "agency_admin")
    new_email = _email()
    r = await client.post(
        f"{BASE}/workspaces/{agency}/admins",
        json={"email": new_email, "full_name": "Rae Recovery", "reason": REASON},
        headers=h,
    )
    assert r.status_code == 200, r.text
    people = {p["email"]: p["state"] for p in r.json()["workspace"]["people"]}
    assert people == {old_admin_email: "active", new_email: "invited"}
    assert new_email in idp.users  # never signed in: the provider sends the temporary password
    assert [e.to for e in outbox.of_type("workspace.admin_invited")] == [old_admin_email]
    assert outbox.of_type("access.invite") == []
    assert r.json()["workspace"]["history"][0]["action"] == "workspace.admin_invite"
    [audited] = await operator_audit_rows(migrator_engine, operator["user"], "operator.admin_invite")
    assert (audited["target_id"], list(audited["metadata"])) == (str(agency), ["action_id"])
    # The invited person signs in and is the admin: no second way of becoming one.
    signed_in = await login_as(client, cognito, sub=idp.users[new_email], email=new_email)
    assert signed_in.status_code == 302
    assert [(m["agency_id"], m["role"]) for m in (await me(client))["memberships"]] == [
        (str(agency), "agency_admin")
    ]


async def test_active_staff_become_admin_at_once_and_known_people_get_the_platform_email(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    outbox: FakeEmailSender,
    migrator_engine: AsyncEngine,
) -> None:
    operator = await login_as_operator(client, cognito, migrator_engine)
    h = {"X-CSRF-Token": operator["csrf"]}
    agency = await create_agency(migrator_engine)
    staff_email, known_email = _email(), _email()
    staff = await create_user(migrator_engine, email=staff_email)
    await set_last_login(migrator_engine, staff)
    await create_membership(migrator_engine, agency, staff, "agency_staff")
    known = await create_user(migrator_engine, email=known_email)
    await set_last_login(migrator_engine, known)
    url = f"{BASE}/workspaces/{agency}/admins"
    promoted = await client.post(
        url, json={"email": staff_email, "full_name": "Sam Staff", "reason": REASON}, headers=h
    )
    assert promoted.status_code == 200, promoted.text
    assert {p["email"]: (p["role"], p["state"]) for p in promoted.json()["workspace"]["people"]} == {
        staff_email: ("agency_admin", "active")
    }
    assert [e.to for e in outbox.of_type("workspace.made_admin")] == [staff_email]
    invited = await client.post(
        url, json={"email": known_email, "full_name": "Kit Known", "reason": REASON}, headers=h
    )
    assert invited.status_code == 200
    assert [e.to for e in outbox.of_type("access.invite")] == [known_email]
    assert idp.users == {}  # both had signed in before: no provider call
    already = await client.post(
        url, json={"email": staff_email, "full_name": "Sam Staff", "reason": REASON}, headers=h
    )
    assert (already.status_code, already.json()["detail"]) == (
        409,
        "This person is already an admin of this agency.",
    )
    owner = await create_user(migrator_engine)
    workspace, _ = await create_self_managed_workspace(migrator_engine, owner)
    wrong = await client.post(
        f"{BASE}/workspaces/{workspace}/admins",
        json={"email": _email(), "full_name": "No One", "reason": REASON},
        headers=h,
    )
    assert (wrong.status_code, wrong.json()["detail"]) == (409, "Only an agency can be given an admin.")
    assert idp.users == {}  # refused before any identity was created


async def test_an_operator_creates_an_agency_that_waits_like_any_other(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    operator = await login_as_operator(client, cognito, migrator_engine)
    h = {"X-CSRF-Token": operator["csrf"]}
    email = _email()
    body = {
        "name": "Fourth Brand Lettings Ltd",
        "public_label": "Fourth Brand",
        "admin_email": email,
        "admin_full_name": "Gil Group",
        "reason": "A group that already has three agencies",
    }
    r = await client.post(f"{BASE}/workspaces", json=body, headers=h)
    assert r.status_code == 201, r.text
    workspace = r.json()["workspace"]
    assert (workspace["kind"], workspace["advertising_status"], workspace["admins"]) == (
        "agency",
        "waiting",
        0,
    )
    assert [(p["email"], p["state"]) for p in workspace["people"]] == [(email, "invited")]
    assert [h_["action"] for h_ in workspace["history"]] == [
        "workspace.admin_invite",
        "workspace.create",
    ]
    assert email in idp.users
    bad = await client.post(f"{BASE}/workspaces", json=body | {"name": "Property Platform"}, headers=h)
    assert bad.status_code == 422
```

Create `backend/tests/integration/test_operator_operators_api.py`:

```python
"""Spec 12, D36: operators add and remove operators; never themselves, never the last."""

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import login_as_operator
from tests.factories import create_user, operator_audit_rows, set_last_login
from tests.fakes import FakeEmailSender
from tests.oidc_fakes import FakeCognito

pytestmark = pytest.mark.integration
BASE = "/api/v1/operator/operators"
REASON = "Joining the support team this week"


async def test_add_list_and_remove(
    client: AsyncClient, cognito: FakeCognito, outbox: FakeEmailSender, migrator_engine: AsyncEngine
) -> None:
    operator = await login_as_operator(client, cognito, migrator_engine)
    h = {"X-CSRF-Token": operator["csrf"]}
    email = f"new-op-{uuid.uuid4().hex[:8]}@example.test"
    unknown = await client.post(BASE, json={"email": email, "reason": REASON}, headers=h)
    assert (unknown.status_code, unknown.json()["detail"]) == (
        409,
        "No account uses this email. The person must sign in once first.",
    )
    person = await create_user(migrator_engine, email=email, full_name="Nia New")
    never = await client.post(BASE, json={"email": email, "reason": REASON}, headers=h)
    assert never.status_code == 409  # an account that has never signed in
    await set_last_login(migrator_engine, person)
    added = await client.post(BASE, json={"email": email.upper(), "reason": REASON}, headers=h)
    assert added.status_code == 201, added.text
    rows = {o["email"]: o for o in added.json()}
    assert (rows[email]["full_name"], rows[email]["granted_by"], rows[email]["is_you"]) == (
        "Nia New",
        "Olive Operator",
        False,
    )
    assert rows[operator["email"]]["is_you"] is True
    assert rows[operator["email"]]["granted_by"] == "Command line"
    assert [e.to for e in outbox.of_type("operator.granted")] == [email]
    twice = await client.post(BASE, json={"email": email, "reason": REASON}, headers=h)
    assert (twice.status_code, twice.json()["detail"]) == (409, "This person is already an operator.")
    yourself = await client.post(f"{BASE}/{operator['user']}/remove", json={"reason": REASON}, headers=h)
    assert (yourself.status_code, yourself.json()["detail"]) == (409, "You cannot remove yourself.")
    removed = await client.post(f"{BASE}/{person}/remove", json={"reason": REASON}, headers=h)
    assert removed.status_code == 200
    assert email not in {o["email"] for o in removed.json()}
    assert [e.to for e in outbox.of_type("operator.revoked")] == [email]
    actions = [a["action"] for a in await operator_audit_rows(migrator_engine, operator["user"])]
    assert actions[-2:] == ["operator.grant", "operator.revoke"]
    gone = await client.post(f"{BASE}/{person}/remove", json={"reason": REASON}, headers=h)
    assert gone.status_code == 404


def test_the_last_operator_message_is_mapped() -> None:
    """The shared test database always holds several operators, so the refusal itself is
    pinned in the function's text (B-1) and its message here."""
    from app.platform.service import refusal

    answer = refusal("last_operator")
    assert (answer.status, answer.detail) == (409, "The last operator cannot be removed.")
```

Create `backend/tests/integration/test_operator_activity_api.py`:

```python
"""Spec 12, D37: operators can see what operators did."""

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import login_as_operator
from tests.factories import create_agency
from tests.oidc_fakes import FakeCognito

pytestmark = pytest.mark.integration
BASE = "/api/v1/operator"


async def test_the_log_shows_action_operator_target_and_reason(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    operator = await login_as_operator(client, cognito, migrator_engine)
    h = {"X-CSRF-Token": operator["csrf"]}
    agency = await create_agency(migrator_engine, "Logged Lettings")
    await client.post(
        f"{BASE}/workspaces/{agency}/suspend", json={"reason": "Many reports of a scam"}, headers=h
    )
    await client.post(
        f"{BASE}/accounts/lookup", json={"email": "nobody.here@example.test"}, headers=h
    )
    mine = (await client.get(f"{BASE}/activity", params={"operator": str(operator["user"])})).json()
    assert [(i["action"], i["target_label"], i["reason"]) for i in mine["items"]] == [
        ("operator.account_lookup", None, None),
        ("operator.workspace_suspend", "Logged Lettings", "Many reports of a scam"),
    ]
    assert mine["items"][1]["operator_name"] == "Olive Operator"
    assert (mine["page"], mine["total"], mine["total_pages"]) == (1, 2, 1)
    only = (
        await client.get(
            f"{BASE}/activity",
            params={"operator": str(operator["user"]), "action": "operator.workspace_suspend"},
        )
    ).json()
    assert [i["action"] for i in only["items"]] == ["operator.workspace_suspend"]
    assert (await client.get(f"{BASE}/activity", params={"action": "auth.login"})).status_code == 422
    # Reading the log is not itself logged, and sign-ins are not in it.
    again = (await client.get(f"{BASE}/activity", params={"operator": str(operator["user"])})).json()
    assert again["total"] == 2
```

Create `backend/tests/integration/test_operator_accounts_api.py`:

```python
"""Spec 12, D38: "why can this person not get in", by exact email, audited by user id."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import login_as_operator
from tests.factories import (
    create_agency,
    create_membership,
    create_user,
    operator_audit_rows,
    set_invite_sent,
    set_last_login,
    set_workspace_state,
)
from tests.fakes import FakeEmailSender, FakeIdentityProvider
from tests.oidc_fakes import FakeCognito

pytestmark = pytest.mark.integration
BASE = "/api/v1/operator"


async def test_lookup_is_exact_restricted_and_audited_by_id(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    outbox: FakeEmailSender,
    migrator_engine: AsyncEngine,
) -> None:
    operator = await login_as_operator(client, cognito, migrator_engine)
    h = {"X-CSRF-Token": operator["csrf"]}
    email = f"stuck-{uuid.uuid4().hex[:8]}@example.test"
    person = await create_user(migrator_engine, email=email, full_name="Sol Stuck")
    await set_last_login(migrator_engine, person)
    agency = await create_agency(migrator_engine, "Lookup Lettings")
    expired = await create_membership(migrator_engine, agency, person, "landlord", status="pending")
    await set_invite_sent(migrator_engine, agency, expired, datetime.now(UTC) - timedelta(days=9))
    suspended = await create_agency(migrator_engine, "Closed Lettings")
    await create_membership(migrator_engine, suspended, person, "tenant")
    await set_workspace_state(migrator_engine, suspended, status="suspended")

    part = await client.post(f"{BASE}/accounts/lookup", json={"email": email[:-5]}, headers=h)
    assert part.status_code == 422  # not an email address: there is no partial match
    missing = await client.post(
        f"{BASE}/accounts/lookup", json={"email": "x" + email}, headers=h
    )
    assert missing.json() == {
        "found": False, "user_id": None, "full_name": None, "last_sign_in_at": None,
        "erased": False, "memberships": [],
    }
    found = (await client.post(f"{BASE}/accounts/lookup", json={"email": email.upper()}, headers=h)).json()
    assert (found["found"], found["user_id"], found["full_name"]) == (True, str(person), "Sol Stuck")
    assert found["last_sign_in_at"] is not None
    by_name = {m["workspace_name"]: m for m in found["memberships"]}
    assert (by_name["Lookup Lettings"]["state"], by_name["Lookup Lettings"]["can_resend"]) == (
        "invite_expired",
        True,
    )
    assert (by_name["Closed Lettings"]["workspace_status"], by_name["Closed Lettings"]["can_resend"]) == (
        "suspended",
        False,
    )
    assert set(found) == {"found", "user_id", "full_name", "last_sign_in_at", "erased", "memberships"}
    lookups = await operator_audit_rows(migrator_engine, operator["user"], "operator.account_lookup")
    assert [(a["target_type"], a["target_id"], a["metadata"]) for a in lookups] == [
        (None, None, {"found": False}),
        ("user", str(person), {}),
    ]
    assert email not in str(lookups)  # the email is never written to the audit log

    resent = await client.post(f"{BASE}/memberships/{expired}/resend-invite", headers=h)
    assert resent.status_code == 204
    assert [e.to for e in outbox.of_type("access.invite")] == [email]
    soon = await client.post(f"{BASE}/memberships/{expired}/resend-invite", headers=h)
    assert (soon.status_code, soon.json()["detail"]) == (
        409,
        "An invite was sent to this person in the last 10 minutes.",
    )
    active = by_name["Closed Lettings"]["membership_id"]
    not_waiting = await client.post(f"{BASE}/memberships/{active}/resend-invite", headers=h)
    assert (not_waiting.status_code, not_waiting.json()["detail"]) == (
        409,
        "This membership is not waiting for an invite.",
    )


async def test_lookups_are_rate_limited(
    app: FastAPI, client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    operator = await login_as_operator(client, cognito, migrator_engine)
    h = {"X-CSRF-Token": operator["csrf"]}
    app.state.settings.rate_limit_account_lookup_per_minute = 1
    body = {"email": "anyone@example.test"}
    assert (await client.post(f"{BASE}/accounts/lookup", json=body, headers=h)).status_code == 200
    assert (await client.post(f"{BASE}/accounts/lookup", json=body, headers=h)).status_code == 429
```

- [ ] **Step 2: Run them and see them fail**

Run: `uv run pytest -q tests/integration/test_operator_admin_api.py tests/integration/test_operator_operators_api.py tests/integration/test_operator_activity_api.py tests/integration/test_operator_accounts_api.py`
Expected: 404 and 405 on the new routes.

- [ ] **Step 3: Schemas**

Append to `backend/app/platform/schemas.py` (imports: `EmailStr`, `Field`, `field_validator` from `pydantic`; `check_name` from `app.workspaces.names`):

```python
class AdminInviteIn(ReasonIn):
    email: EmailStr
    full_name: str = Field(min_length=1, max_length=200)


class OperatorAgencyIn(ReasonIn):
    name: str
    public_label: str
    admin_email: EmailStr
    admin_full_name: str = Field(min_length=1, max_length=200)

    @field_validator("name")
    @classmethod
    def _check_name(cls, v: str) -> str:
        return check_name(v, minimum=2, maximum=120)

    @field_validator("public_label")
    @classmethod
    def _check_label(cls, v: str) -> str:
        return check_name(v, minimum=2, maximum=80)


class OperatorOut(BaseModel):
    user_id: UUID
    full_name: str
    email: str
    granted_at: datetime
    granted_by: str  # an operator's name, or "Command line"
    is_you: bool


class OperatorAddIn(ReasonIn):
    email: EmailStr


class ActivityItemOut(BaseModel):
    id: int
    at: datetime
    action: str
    operator_name: str | None  # null: done from the command line
    target_type: str | None
    target_id: str | None
    target_label: str | None
    reason: str | None


class ActivityOut(BaseModel):
    items: list[ActivityItemOut]
    page: int
    total: int
    total_pages: int


class AccountLookupIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: EmailStr


class AccountMembershipOut(BaseModel):
    membership_id: UUID
    workspace_id: UUID
    workspace_name: str
    workspace_kind: WorkspaceKind
    workspace_status: WorkspaceStatus
    role: str
    state: str
    invited_at: datetime | None
    invite_expires_at: datetime | None
    since: datetime
    can_resend: bool


class AccountOut(BaseModel):
    """Only what answers "why can this person not get in" (spec 12, D38)."""

    found: bool
    user_id: UUID | None = None
    full_name: str | None = None
    last_sign_in_at: datetime | None = None
    erased: bool = False
    memberships: list[AccountMembershipOut] = []
```

- [ ] **Step 4: Repository and service**

Append to `backend/app/platform/repository.py`:

```python
async def operators(db: AsyncSession) -> list[Any]:
    """Every operator with who added them. `platform_operators` and `users` are readable by
    the runtime role; nothing here crosses into a workspace."""
    rows = await db.execute(
        text(
            "SELECT po.user_id, u.full_name, u.email::text AS email, po.created_at, "
            "g.full_name AS granted_by FROM platform_operators po "
            "JOIN users u ON u.id = po.user_id "
            "LEFT JOIN users g ON g.id = po.granted_by_user_id "
            "ORDER BY po.created_at, po.user_id"
        )
    )
    return list(rows)


async def account(db: AsyncSession, email: str) -> Any | None:
    """id, full_name, last_login_at, erased for the exact email, or None."""
    return (
        await db.execute(
            text(
                "SELECT id, full_name, last_login_at, erased_at IS NOT NULL AS erased "
                "FROM users WHERE email = :e"
            ),
            {"e": email},
        )
    ).one_or_none()


async def contact(db: AsyncSession, user_id: UUID) -> Any | None:
    """email and signed_in_before of a person whose data has not been erased, or None."""
    return (
        await db.execute(
            text(
                "SELECT email::text AS email, last_login_at IS NOT NULL AS signed_in_before "
                "FROM users WHERE id = :u AND erased_at IS NULL"
            ),
            {"u": user_id},
        )
    ).one_or_none()
```

Append to `backend/app/platform/service.py` (imports: `invite_expires_at`; `IdentityMismatch`, `provider_resend`, `resolve_invitee` from `app.access.service`; `IdentityProvider`; the new schemas):

```python
CANNOT_INVITE = "This email can't be invited right now"
ACTIVITY_PAGE = 50
ACTIVITY_ACTIONS = (
    "operator.workspace_create",
    "operator.advertising_approve",
    "operator.advertising_refuse",
    "operator.workspace_suspend",
    "operator.workspace_reinstate",
    "operator.admin_invite",
    "operator.grant",
    "operator.revoke",
    "operator.account_lookup",
    "operator.invite_resend",
    "marketplace.take_down",
    "marketplace.restore",
    "marketplace.dismiss",
)


async def _add_admin(
    ctx: OperatorCtx, idp: IdentityProvider, workspace_id: UUID, *, email: str, full_name: str,
    reason: str,
) -> tuple[str, str | None]:
    """Invite (or promote) the admin. Returns (their email, the account email owed to them:
    "workspace.made_admin", "access.invite" or None when the provider sent its own)."""
    email = email.strip().lower()
    try:
        person = await resolve_invitee(ctx.db, idp, email=email, full_name=full_name, send=True)
    except IdentityMismatch:
        raise Conflict(CANNOT_INVITE) from None
    result = await run(
        ctx, "SELECT operator_add_admin(:a, :u, :r)", a=workspace_id, u=person.user_id, r=reason
    )
    await audit_action(ctx, "operator.admin_invite", "agency", workspace_id, result["action_id"])
    if result["active"]:
        return email, "workspace.made_admin"
    return email, "access.invite" if person.by_platform else None


async def _finish_admin(
    ctx: OperatorCtx, sender: EmailSender, settings: Settings, workspace_id: UUID, email: str,
    owed: str | None,
) -> OperatorActionOut:
    detail = await workspace(ctx, workspace_id, settings.invite_valid_days)
    others = [p.email for p in detail.people if p.state == "active" and p.email != email]
    await ctx.db.commit()
    sent = failed = 0
    for type_, to in ((owed, [email]), ("workspace.admin_invited", others)):
        if type_ is not None:
            s, f = await send_account_emails(sender, type_, to, settings.app_base_url)
            sent, failed = sent + s, failed + f
    return OperatorActionOut(workspace=detail, emails_sent=sent, emails_failed=failed)


async def add_admin(
    ctx: OperatorCtx, idp: IdentityProvider, sender: EmailSender, settings: Settings,
    workspace_id: UUID, *, email: str, full_name: str, reason: str,
) -> OperatorActionOut:
    """The recovery path for an agency without a working admin (spec 12, D33). Checked
    before any identity is created: the workspace exists and is an agency."""
    current = await workspace(ctx, workspace_id, settings.invite_valid_days)
    if current.kind != "agency":
        raise refusal("not_agency")
    address, owed = await _add_admin(
        ctx, idp, workspace_id, email=email, full_name=full_name, reason=reason
    )
    return await _finish_admin(ctx, sender, settings, workspace_id, address, owed)


async def create_agency(
    ctx: OperatorCtx, idp: IdentityProvider, sender: EmailSender, settings: Settings, *,
    name: str, public_label: str, admin_email: str, admin_full_name: str, reason: str,
) -> OperatorActionOut:
    """An agency made for someone (spec 12, D34): it waits for review like any other, and its
    first admin is invited the ordinary way."""
    created = await run(
        ctx, "SELECT operator_create_agency(:n, :l, :r)", n=name, l=public_label, r=reason
    )
    workspace_id = UUID(created["agency_id"])
    await audit_action(
        ctx, "operator.workspace_create", "agency", workspace_id, created["action_id"]
    )
    address, owed = await _add_admin(
        ctx, idp, workspace_id, email=admin_email, full_name=admin_full_name, reason=reason
    )
    return await _finish_admin(ctx, sender, settings, workspace_id, address, owed)


async def list_operators(ctx: OperatorCtx) -> list[OperatorOut]:
    return [
        OperatorOut(
            user_id=row.user_id,
            full_name=row.full_name,
            email=row.email,
            granted_at=row.created_at,
            granted_by=row.granted_by or "Command line",
            is_you=row.user_id == ctx.user_id,
        )
        for row in await repo.operators(ctx.db)
    ]


async def add_operator(
    ctx: OperatorCtx, sender: EmailSender, settings: Settings, *, email: str, reason: str
) -> list[OperatorOut]:
    person = await repo.account(ctx.db, email.strip().lower())
    if person is None:
        raise refusal("no_account")
    action_id = await run(ctx, "SELECT operator_grant(:u, :r)", u=person.id, r=reason)
    await audit_action(ctx, "operator.grant", "user", person.id, action_id)
    out = await list_operators(ctx)
    await ctx.db.commit()
    await send_account_emails(
        sender, "operator.granted", [email.strip().lower()], settings.app_base_url
    )
    return out


async def remove_operator(
    ctx: OperatorCtx, sender: EmailSender, settings: Settings, user_id: UUID, *, reason: str
) -> list[OperatorOut]:
    action_id = await run(ctx, "SELECT operator_revoke(:u, :r)", u=user_id, r=reason)
    await audit_action(ctx, "operator.revoke", "user", user_id, action_id)
    person = await repo.contact(ctx.db, user_id)
    out = await list_operators(ctx)
    await ctx.db.commit()
    await send_account_emails(
        sender, "operator.revoked", [person.email] if person else [], settings.app_base_url
    )
    return out


async def activity(
    ctx: OperatorCtx, *, action: str | None, operator: UUID | None, page: int
) -> ActivityOut:
    data = await repo.call(
        ctx.db,
        "SELECT operator_activity(:action, :operator, :lim, :off)",
        action=action,
        operator=operator,
        lim=ACTIVITY_PAGE,
        off=(page - 1) * ACTIVITY_PAGE,
    )
    return ActivityOut(
        items=data["items"],
        page=page,
        total=data["total"],
        total_pages=max(1, ceil(data["total"] / ACTIVITY_PAGE)),
    )


async def lookup_account(ctx: OperatorCtx, email: str, valid_days: int) -> AccountOut:
    """Exact email only. Every lookup is audited with the user's id, never the email; a
    lookup that finds nothing is audited too (spec 12, D38)."""
    person = await repo.account(ctx.db, email.strip().lower())
    if person is None:
        await audit(
            ctx.db,
            agency_id=None,
            actor_user_id=ctx.user_id,
            action="operator.account_lookup",
            outcome="allowed",
            metadata={"found": False},
        )
        await ctx.db.commit()
        return AccountOut(found=False)
    rows = await repo.call(ctx.db, "SELECT operator_account(:u)", u=person.id)
    await audit_action(ctx, "operator.account_lookup", "user", person.id)
    await ctx.db.commit()
    now, memberships = datetime.now(UTC), []
    for m in rows:
        sent = _when(m["invite_sent_at"])
        state = invite_state(m["status"], sent, now=now, valid_days=valid_days)
        memberships.append(
            AccountMembershipOut(
                membership_id=m["membership_id"],
                workspace_id=m["workspace_id"],
                workspace_name=m["workspace_name"],
                workspace_kind=m["workspace_kind"],
                workspace_status=m["workspace_status"],
                role=m["role"],
                state=state,
                invited_at=sent if m["status"] == "pending" else None,
                invite_expires_at=invite_expires_at(m["status"], sent, valid_days),
                since=_when(m["status_changed_at"]) if m["status"] != "pending" else (sent or now),
                can_resend=state in ("invited", "invite_expired") and not person.erased,
            )
        )
    return AccountOut(
        found=True,
        user_id=person.id,
        full_name=None if person.erased else person.full_name,
        last_sign_in_at=person.last_login_at,
        erased=person.erased,
        memberships=memberships,
    )


async def resend_invite(
    ctx: OperatorCtx, idp: IdentityProvider, sender: EmailSender, settings: Settings,
    membership_id: UUID,
) -> None:
    """The one thing an operator can do from the account lookup: send again an invite that is
    Invited or Invite expired. Same two delivery paths as the workspace's own resend."""
    user_id = await run(ctx, "SELECT operator_resend_invite(:m)", m=membership_id)
    await audit_action(ctx, "operator.invite_resend", "membership", membership_id)
    person = await repo.contact(ctx.db, user_id)
    by_platform = person is not None and (
        person.signed_in_before or not await provider_resend(idp, person.email)
    )
    await ctx.db.commit()
    if person is not None and by_platform:
        await send_account_emails(
            sender, "access.invite", [person.email], settings.app_base_url
        )
```

In `operator_account` the workspace of a suspended membership is still listed, with `can_resend` false only because that row is active; a pending row in a suspended workspace can be resent, which is correct (the person may still read their records there).

- [ ] **Step 5: Routes**

Append to `backend/app/platform/router.py` (imports: `Response`; `rate_limit` from `app.core.ratelimit`; the new schemas; `ACTIVITY_ACTIONS` from the service):

```python
_operators = require_operator("platform.operators.manage")
_activity = require_operator("platform.activity.view")
_accounts = require_operator("platform.accounts.lookup")


@router.post("/workspaces", response_model=OperatorActionOut, status_code=201)
async def create_agency(
    body: OperatorAgencyIn, request: Request, ctx: OperatorCtx = Depends(_manage)
) -> OperatorActionOut:
    return await service.create_agency(
        ctx,
        request.app.state.idp,
        request.app.state.email,
        request.app.state.settings,
        name=body.name,
        public_label=body.public_label,
        admin_email=str(body.admin_email),
        admin_full_name=body.admin_full_name,
        reason=body.reason,
    )


@router.post("/workspaces/{workspace_id}/admins", response_model=OperatorActionOut)
async def add_admin(
    workspace_id: UUID, body: AdminInviteIn, request: Request, ctx: OperatorCtx = Depends(_manage)
) -> OperatorActionOut:
    return await service.add_admin(
        ctx,
        request.app.state.idp,
        request.app.state.email,
        request.app.state.settings,
        workspace_id,
        email=str(body.email),
        full_name=body.full_name,
        reason=body.reason,
    )


@router.get("/operators", response_model=list[OperatorOut])
async def list_operators(ctx: OperatorCtx = Depends(_operators)) -> list[OperatorOut]:
    return await service.list_operators(ctx)


@router.post("/operators", response_model=list[OperatorOut], status_code=201)
async def add_operator(
    body: OperatorAddIn, request: Request, ctx: OperatorCtx = Depends(_operators)
) -> list[OperatorOut]:
    return await service.add_operator(
        ctx, request.app.state.email, request.app.state.settings,
        email=str(body.email), reason=body.reason,
    )


@router.post("/operators/{user_id}/remove", response_model=list[OperatorOut])
async def remove_operator(
    user_id: UUID, body: ReasonIn, request: Request, ctx: OperatorCtx = Depends(_operators)
) -> list[OperatorOut]:
    return await service.remove_operator(
        ctx, request.app.state.email, request.app.state.settings, user_id, reason=body.reason
    )


@router.get("/activity", response_model=ActivityOut)
async def get_activity(
    action: str | None = None,
    operator: UUID | None = None,
    page: Annotated[int, Query(ge=1, le=10_000)] = 1,
    ctx: OperatorCtx = Depends(_activity),
) -> ActivityOut:
    if action is not None and action not in service.ACTIVITY_ACTIONS:
        raise field_error("query", "action", msg="Choose an action from the list")
    return await service.activity(ctx, action=action, operator=operator, page=page)


@router.post(
    "/accounts/lookup",
    response_model=AccountOut,
    dependencies=[Depends(rate_limit("account-lookup", "rate_limit_account_lookup_per_minute"))],
)
async def lookup_account(
    body: AccountLookupIn, request: Request, ctx: OperatorCtx = Depends(_accounts)
) -> AccountOut:
    """The email travels in the body, never in the address, so it reaches no access log."""
    return await service.lookup_account(
        ctx, str(body.email), request.app.state.settings.invite_valid_days
    )


@router.post(
    "/memberships/{membership_id}/resend-invite", status_code=204, response_class=Response
)
async def resend_invite(
    membership_id: UUID, request: Request, ctx: OperatorCtx = Depends(_accounts)
) -> Response:
    await service.resend_invite(
        ctx, request.app.state.idp, request.app.state.email, request.app.state.settings,
        membership_id,
    )
    return Response(status_code=204)
```

The list of actions in `service.ACTIVITY_ACTIONS` must equal `ACTIVITY_ACTIONS` in migration 0024; add to `tests/integration/test_operator_functions.py`:

```python
def test_the_activity_list_matches_the_migration() -> None:
    import importlib

    from app.platform.service import ACTIVITY_ACTIONS

    migration = importlib.import_module("migrations.versions.0024_agency_onboarding")
    assert tuple(migration.ACTIVITY_ACTIONS) == ACTIVITY_ACTIONS
```

**Confirm** how other tests import a migration module (the round-trip test loads them through Alembic); if `migrations` is not importable as a package, load the file with `importlib.util.spec_from_file_location`.

- [ ] **Step 6: The isolation matrix**

Append to `OPERATOR_ENDPOINTS` in `backend/tests/isolation/test_isolation_matrix.py`:

```python
    (
        "POST",
        "/api/v1/operator/workspaces",
        {
            "name": "Probe Lettings",
            "public_label": "Probe Lets",
            "admin_email": "probe.admin@example.test",
            "admin_full_name": "Probe Admin",
            "reason": "a reason long enough",
        },
    ),
    (
        "POST",
        "/api/v1/operator/workspaces/{workspace_id}/admins",
        {"email": "probe.admin@example.test", "full_name": "Probe Admin", "reason": "a reason long enough"},
    ),
    ("GET", "/api/v1/operator/operators", None),
    ("POST", "/api/v1/operator/operators", {"email": "probe@example.test", "reason": "a reason long enough"}),
    ("POST", "/api/v1/operator/operators/{user_id}/remove", {"reason": "a reason long enough"}),
    ("GET", "/api/v1/operator/activity", None),
    ("POST", "/api/v1/operator/accounts/lookup", {"email": "probe@example.test"}),
    ("POST", "/api/v1/operator/memberships/{membership_id}/resend-invite", None),
```

and in `test_operator_routes_refuse_every_member_role` also assert that no identity was created by the refused calls (`"probe.admin@example.test" not in idp.users`; add the `idp` fixture to the test if it does not take it).

- [ ] **Step 7: Run the tests**

Run: `uv run pytest -q tests/integration/test_operator_admin_api.py tests/integration/test_operator_operators_api.py tests/integration/test_operator_activity_api.py tests/integration/test_operator_accounts_api.py tests/integration/test_operator_functions.py tests/isolation`
Expected: all pass. Then the backend gate.

- [ ] **Step 8: Commit**

```bash
git add backend/app/platform backend/app/access/service.py backend/tests
git commit -m "feat(operator): recovery admin, assisted agency, operators, activity and account lookup" --trailer "Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>"
```

---

### Task B-10: Isolation matrix, the suspended-workspace sweep, the wording test, erasure, regenerated client types

**Files:**

- Modify: `backend/tests/isolation/test_isolation_matrix.py`
- Create: `backend/tests/isolation/test_suspended_workspace.py`
- Create: `backend/tests/unit/test_onboarding_wording.py`
- Modify: `backend/app/people/erasure.py`, `backend/tests/integration/test_people_api.py`
- Generated: `frontend/openapi.json`, `frontend/src/api/schema.d.ts`, `public-site/src/api/schema.d.ts`

**Interfaces:**

- Consumes: everything B-1 to B-9 produced.
- Produces: the matrix rows and the two sweeps below; `users.last_login_at` emptied by erasure; the regenerated client types that part 02 builds on.

- [ ] **Step 1: Matrix additions**

Edit `backend/tests/isolation/test_isolation_matrix.py`:

1. `EXPECTED_LETTINGS_PERMISSIONS` (and any per-role expectation next to it): add `people.manage` for `agency_admin`, `agency_staff` and `owner_landlord`, and `workspace.manage` for `agency_admin`. **Confirm** the structure of that constant and follow it.
2. `LIST_ENDPOINTS`: add the People list for each group, with its permission, in the tuple shape the list uses (**Confirm** the shape): `GET /api/v1/people?group=landlords` (`people.view`), `GET /api/v1/people?group=tenants` (`people.view`), `GET /api/v1/people?group=team` (`staff.view`). The matrix's list test then proves that a member of agency A never sees a person of agency B in any group, for both sign-in modes. If the list test asserts on an `items[].id` field, give it `membership_id` for these rows the way other rows name their id field.
3. Add this test below `test_own_pending_membership_in_other_agency_cannot_be_resent` (it uses the same world; **Confirm** the fixture or helper that builds `other_agency` with its `admin` and `pending` membership ids, and add a `removed` membership to that world):

```python
@pytest.mark.parametrize("mode", AUTH_MODES)
async def test_member_actions_never_reach_another_agency(
    mode: str,
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
    other_agency: dict[str, Any],
) -> None:
    """Restore, role change and the person page answer 404 for another agency's rows, and
    nothing there changes."""
    h = await _caller(mode, "agency_admin", client, cognito, idp, issuer, migrator_engine, None)
    before = await _snapshot(migrator_engine, other_agency["agency"])
    probes = [
        ("POST", f"/api/v1/members/{other_agency['removed']}/restore", None),
        ("POST", f"/api/v1/members/{other_agency['admin']}/role", {"role": "agency_staff"}),
        ("DELETE", f"/api/v1/members/{other_agency['pending']}", None),
        ("GET", f"/api/v1/people/{other_agency['admin_user']}", None),
    ]
    for method, path, body in probes:
        r = await client.request(method, path, headers=h, json=body)
        assert _problem(r) == NOT_FOUND, (method, path, r.text)
    assert await _snapshot(migrator_engine, other_agency["agency"]) == before
    assert idp.invites_resent == []
```

(**Confirm** the signatures of `_caller` and `_snapshot` and what `_caller` returns; the planner read their names and argument lists, not their bodies.)

4. Check that every route added in B-4 to B-9 is now in a matrix list or an exemption set with a comment naming the test file that covers it: `test_matrix_covers_every_route` must pass with no route left only "temporarily" classified.

- [ ] **Step 2: The suspended-workspace sweep**

Create `backend/tests/isolation/test_suspended_workspace.py`:

```python
"""Spec 12, D14: suspension is enforced where the request context is built, so no agency
route can forget it. This sweep finds every write route built on `get_ctx` from the app
itself; a route added later is covered without anyone remembering to list it."""

import re
import uuid

import pytest
from fastapi import FastAPI
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from app.auth.deps import SUSPENDED_ALLOWED, UNSAFE_METHODS, get_ctx
from tests.auth_helpers import bearer_for_role, login_with_role
from tests.factories import set_workspace_state
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito, FakeIssuer

pytestmark = pytest.mark.integration
PARAM = re.compile(r"\{[a-z_]+\}")


def _uses_ctx(dependant: Dependant) -> bool:
    return dependant.call is get_ctx or any(_uses_ctx(d) for d in dependant.dependencies)


def _agency_writes(app: FastAPI) -> list[tuple[str, str]]:
    found = []
    for route in app.routes:
        if isinstance(route, APIRoute) and _uses_ctx(route.dependant):
            for method in sorted(route.methods & UNSAFE_METHODS):
                if (method, PARAM.sub("{}", route.path)) not in SUSPENDED_ALLOWED:
                    found.append((method, route.path))
    return found


def test_the_sweep_sees_the_agency_routes(app: FastAPI) -> None:
    writes = _agency_writes(app)
    assert len(writes) > 100
    assert ("POST", "/api/v1/members/invite") in writes
    assert ("POST", "/api/v1/notifications/read-all") not in writes  # allowed while suspended
    assert not any(path.startswith("/api/v1/operator") for _, path in writes)


@pytest.mark.parametrize("mode", ["cookie", "bearer"])
@pytest.mark.parametrize("role", ["agency_admin", "tenant"])
async def test_every_agency_write_is_refused_while_suspended(
    mode: str,
    role: str,
    app: FastAPI,
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    if mode == "cookie":
        who = await login_with_role(client, cognito, idp, migrator_engine, role)
        headers = {"X-CSRF-Token": who["csrf"]}
    else:
        who = await bearer_for_role(issuer, idp, migrator_engine, role)
        headers = who["headers"]
    # No rate limit may answer first while this many requests are made.
    for name in type(app.state.settings).model_fields:
        if name.startswith("rate_limit_"):
            setattr(app.state.settings, name, 100_000)
    await set_workspace_state(migrator_engine, who["agency"], status="suspended")
    for method, template in _agency_writes(app):
        path = PARAM.sub(str(uuid.uuid4()), template)
        r = await client.request(method, path, headers=headers, json={})
        # Refused before the permission check, the record lookup and body validation: the
        # same answer for every role, every id and every body.
        assert (r.status_code, r.json().get("type")) == (409, "workspace-suspended"), (
            method,
            template,
            r.text,
        )
```

Notes: the guard raises inside the dependency, which FastAPI resolves before it reports a bad path parameter or body, so a random id and an empty body are enough for every route. **Confirm** the lower bound `> 100` against the real count (print `len(writes)` once and set the bound a little below it) and that every `rate_limit_*` setting is an integer per window; if one is a "per hour" or "per day" count the large value is still right.

- [ ] **Step 3: The wording test**

Create `backend/tests/unit/test_onboarding_wording.py`:

```python
"""Spec 12, sections 1.3 and 10: the platform never says it checked an agency. No message,
email or label written for this sub-project uses a word that judges, and none has a dash
used as punctuation."""

import ast
import re
from pathlib import Path

from app.core.account_email import TEMPLATES

APP = Path(__file__).resolve().parents[2] / "app"
BANNED = re.compile(
    r"\b(compliant|compliance|verified|verification|vetted|validated|certified|accredited|"
    r"regulated|trusted|guarantee|guaranteed|legitimate|lawful|legal)\b|\u2014|\u2013",
    re.IGNORECASE,
)
# Identifiers that happen to contain a banned word and are not shown to anyone.
NOT_WORDING = {"email_verified"}
FILES = [
    *sorted((APP / "platform").glob("*.py")),
    *sorted((APP / "workspaces").glob("*.py")),
    APP / "access" / "invites.py",
    APP / "access" / "members.py",
    APP / "people" / "listing.py",
    APP / "core" / "account_email.py",
]


def _strings(path: Path) -> list[str]:
    tree = ast.parse(path.read_text())
    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    ]


def test_no_banned_word_in_the_new_modules() -> None:
    assert len(FILES) >= 14
    for path in FILES:
        for literal in _strings(path):
            if literal in NOT_WORDING:
                continue
            assert not BANNED.search(literal), f"{path.name}: {literal!r}"


def test_account_emails_name_nobody_and_use_plain_words() -> None:
    assert len(TEMPLATES) == 10
    for type_, template in TEMPLATES.items():
        text = f"{template.subject} {template.body}"
        assert not BANNED.search(text), type_
        # Fixed text only: the one placeholder is the app's address.
        assert set(re.findall(r"\{(\w+)\}", text)) <= {"app"}, type_
        assert len(template.subject) <= 78, type_


def test_the_check_catches_a_banned_word() -> None:
    assert BANNED.search("A verified agent")
    assert BANNED.search("Checked \u2014 approved")
    assert not BANNED.search("As stated by the agent. Property Platform has not checked them.")
    assert not BANNED.search("Not recorded")
```

Docstrings are string constants too, so they are held to the same words; reword any docstring in these modules that trips the test (for example "verified" in a comment about an email address) rather than adding it to `NOT_WORDING`.

- [ ] **Step 4: Erasure**

In `backend/app/people/erasure.py`, in the statement that blanks the user's row (it sets `full_name`, `phone`, `email` and `erased_at`; **Confirm** its form), also set `last_login_at` to null, and add the field to the list in the module's docstring ("users: ... last_login_at -> NULL"). In `backend/tests/integration/test_people_api.py::test_erase_blanks_every_listed_field` add: before the erase `await set_last_login(migrator_engine, <the user>)`, and after it assert the column is null:

```python
    async with migrator_engine.connect() as conn:
        last_login = (
            await conn.execute(
                text("SELECT last_login_at FROM users WHERE id = :u"), {"u": user}
            )
        ).scalar_one()
    assert last_login is None
```

An erased person keeps their membership rows (already removed by the erasure); People shows them with an empty name and the state "Access removed", and Restore is refused (B-7).

- [ ] **Step 5: Run the tests, regenerate the client types, run the gate**

Run: `uv run pytest -q tests/isolation tests/unit/test_onboarding_wording.py tests/integration/test_people_api.py`
Expected: all pass.

Run: `(cd backend && uv run python -m app.cli export-openapi --out ../frontend/openapi.json) && (cd frontend && export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH" && npm run gen:api) && (cd public-site && export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH" && npm run gen:api)`
Expected: the three generated files change; `git diff --stat` shows only them besides the code. The frontend type check may now fail in `src/test/fixtures.ts` (new required fields on `MeOut` and `WorkspaceOut` have defaults, so it should not); part 02's first task owns any fix.

Then the whole backend gate.

- [ ] **Step 6: Commit**

```bash
git add backend frontend/openapi.json frontend/src/api/schema.d.ts public-site/src/api/schema.d.ts
git commit -m "test(onboarding): isolation rows, the suspended-workspace sweep, wording and erasure" --trailer "Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>"
```
