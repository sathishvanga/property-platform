# Self-Managing Landlords Plan 1 - Backend Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Backend for sub-project 3: self-managed workspaces (an `agencies` row of kind `self_managed` owned by a landlord), the `owner_landlord` role, the `workspaces` API, the property access transparency endpoint, landlord-only decisions in workspaces, the owner erasure blocker, public labels on public listings, and the isolation matrix for all of it.

**Architecture:** Migration `0011` adds `kind`, `owner_user_id` and `public_label` to `agencies`, the `owner_landlord` role and `workspace.manage` permission, two triggers (approval authority, owner role placement), an owner-only insert policy on `memberships`, a column-limited update grant for workspace edits, and the `SECURITY DEFINER` function `create_self_managed_workspace`. `agency_kind` flows from the membership query through `ActiveMembership` into `Ctx`, `/auth/me` and the membership schemas. A new `app/workspaces` module (router, schemas, service, repository) creates, reads and edits workspaces; the properties, applications, people and listings modules get small, kind-aware changes. Every existing RLS policy, resolver and flow applies to workspaces unchanged.

**Tech Stack:** Python 3.12, uv, FastAPI, SQLAlchemy 2 async + asyncpg, Alembic, Pydantic v2, redis-py; pytest, testcontainers, httpx. No new dependencies.

**Spec:** `docs/superpowers/specs/2026-12-13-self-managing-landlords-design.md`, read with `docs/superpowers/plans/2026-12-13-self-managing-00-overview.md` (its Global Constraints, spec clarifications and cross-task contract apply to every task; the plan-writer notes below record where this plan adapts the contract to the real code).

## Global Constraints

See the overview (and through it the Foundation and sub-project 2 overviews). Every task implicitly includes them. Lane-specific:

- Run commands from `backend/` unless stated. Integration tests use the testcontainers fixtures in `tests/conftest.py` (Docker must be running) and are marked `pytestmark = pytest.mark.integration`.
- Migrations are raw SQL in `op.execute`, one statement per call (asyncpg rejects multi-statement strings), and never import application code.
- Every `SECURITY DEFINER` function: `SET search_path = pg_catalog, public, pg_temp`, `REVOKE ALL ... FROM PUBLIC`, `GRANT EXECUTE ... TO app_user` only, and a test in which the function owner is a `NOSUPERUSER NOBYPASSRLS` role.
- Test factories run as the migrator (a superuser in the test container) but still set `app.agency_id` (or `app.user_id`) before writing, so they keep working if the migrator is ever subject to RLS.
- Code checks permission keys, never role names, except the MFA role set (`ELEVATED_ROLES`), the role-placement rules for `owner_landlord`, and the landlord-membership lookup that already named `landlord`.
- Names, emails and free text never go into logs or audit metadata (ids, kinds and field names only).
- No em dashes and no company names in any file. Owner-facing copy says "your properties" or the workspace name, never "agency".
- Gate for every task: `uv run ruff check . && uv run ruff format --check . && uv run mypy app` plus the task's tests. S-B6 runs the full gate with coverage and the dependency audit.
- Diff blocks are exact `git diff` output against the state left by the previous task: save one to a file and run `git apply <file>` from the repository root, or make the same edit by hand. New files are given in full.
- Commit messages: Conventional Commits, ending with the attribution trailer your session requires. Never commit to `main` directly; work on the feature branch.

## Plan-writer notes (adaptations of the overview contract to the real code)

External names (API paths, schema names, field names, migration number and revision, function and trigger names, audit actions, `ROLE_KEYS`, `ELEVATED_ROLES`, `AgencyKind`, `agency_kind`) are exactly as in the contract. Internals adapted:

1. **`search_path` of the new function** is `pg_catalog, public, pg_temp`, not `pg_catalog, public`: when `pg_temp` is not listed, PostgreSQL searches the temporary schema first for tables, which a caller could use to shadow `agencies`. The existing functions (0006, 0008, 0009) use `public, pg_temp`.
2. **`create_self_managed_workspace` hardening:** it refuses (`insufficient_privilege`) unless `p_owner` equals the transaction's `app.user_id`, so `app_user` cannot create a workspace for someone else; it validates the name (1 to 120 characters after trimming; the label length is a table `CHECK`). The slug is **random** (`landlord-` plus 12 hex characters), not derived from the name as in 0004: public listings expose `agency.slug`, and a workspace name may contain the owner's name.
3. **New owner-only policy `memberships_owner_insert`** (`FOR INSERT TO app_migrator`): `memberships_insert` requires the agency scope, which does not exist yet when the function inserts the first membership. Without it the function fails for a `NOSUPERUSER` owner (proved by the test).
4. **Workspace edits need a write path the contract did not list:** `app_user` had `SELECT` only on `agencies`. Migration 0011 grants `UPDATE (name, public_label)` and adds `agencies_self_managed_update` (`FOR UPDATE TO app_user`, only the scoped row and only when `kind = 'self_managed'`). Agency rows stay read-only to the app even in their own scope.
5. **`public_label` is `NOT NULL` without a default:** existing rows are backfilled with `left(name, 80)`; `seed-agency` (`app/cli.py`) and the test factory `create_agency` pass it explicitly.
6. **`agency_kind` lives on `Ctx`, not `AuthState`:** `AuthState` is built before any membership is loaded; `get_ctx` loads it.
7. **MFA on switch:** `POST /auth/switch-membership` had no MFA check (cookie sessions were only checked at login). It now asks the identity provider when the target membership's role is elevated and sets `mfa_setup_only` if TOTP is not enrolled; a provider failure is a `503` and the session is unchanged. Only the target role is checked; login keeps its "any elevated membership" rule and bearer requests keep theirs.
8. **The decide rule does change** (spec 3 said it would not): `owner_landlord` holds `applications.review`, and `decide_allowed` treated every review holder as agency staff (decide only when authority is `agency`), so the owner could never decide. Now review holders decide as the agency only in an `agency` workspace; in a self-managed workspace the owner decides as a landlord of the property, like co-owners.
9. **Property creation in a workspace with a `landlord` given:** the owner is still the primary landlord and the given person is added as a co-owner (non-primary); naming the owner is de-duplicated. `approval_authority` keeps today's default `landlord` (it was already optional); an explicit `null` landlord is accepted (overview clarification 7). The `422` for `agency` uses the validation-error shape (`errors[].loc == ["body", "approval_authority"]`). Co-owner landlords hold `properties.set_approval`, so `PUT .../approval-authority` with `agency` is also a `422` in a workspace, and `can_set_approval` is `false` there.
10. **The owner counts as a landlord member:** the landlord membership lookups accept `owner_landlord`, so `LandlordOut.membership_status` is `active` for the owner and the owner may be named as a landlord.
11. **Erasure blocker scope:** `owns_workspace_properties` is computed for the scoped workspace (the person owns it and it has any property, archived or not). From any other agency the existing `other_agency` blocker already applies, and that agency must not learn that the person owns a workspace with properties.
12. **Property access rule:** `404` when the workspace kind is not `agency`, when the caller holds `properties.manage` (agency admin and staff, by permission), or when the caller has no landlord link to the property. Members are the active memberships whose role holds `properties.manage`, admins first, names only. `managed_since` is the UTC date of the caller's `property_landlords.created_at` (one row per property and user).
13. **Route coverage stays green per task:** the isolation matrix's route-coverage test fails on any unclassified route, so S-B2 classifies the workspace routes and S-B3 adds the access route to `RECORD_ENDPOINTS` in the same commits; S-B6 adds the owner role and the workspace isolation tests.
14. `POST /workspaces` uses the per-IP `auth` rate-limit bucket. A second attempt is caught by a pre-check, and a concurrent one by the unique index inside a savepoint; both return `409` with type `workspace-exists`.
15. `frontend/openapi.json` is regenerated in S-B6. The CI drift step also compares `frontend/src/api/schema.d.ts`, which S-F4 regenerates, so that CI step is green once S-F4 lands.

## Names for later tasks

The frontend plan and S-B6 rely on these (all defined below):

- `GET /api/v1/auth/me`: every `memberships[]` and `new_memberships[]` item has `agency_kind` (`"agency"` or `"self_managed"`).
- `POST /api/v1/workspaces` body `WorkspaceIn {name, public_label}` (both required, trimmed; 1-120 and 1-80) returns 201 `WorkspaceCreatedOut {workspace: WorkspaceOut, membership_id}`; 409 problem type `workspace-exists`; 422 `validation-error`. Cookie calls need `X-CSRF-Token`.
- `GET /api/v1/workspaces/current` returns `WorkspaceOut {id, name, kind, public_label}` for the active membership (agencies too); 403 without one.
- `PATCH /api/v1/workspaces/current` body `WorkspaceUpdate {name?, public_label?}` (at least one, neither null) needs `workspace.manage`; returns `WorkspaceOut`.
- `POST /api/v1/auth/switch-membership` to an `owner_landlord` membership without TOTP: 204, then `/auth/me` has `mfa_setup_required: true` and agency routes answer 403 `mfa-setup-required`.
- `GET /api/v1/properties/{property_id}/access` returns `PropertyAccessOut {agency_name, managed_since, members: [{full_name, role}]}`; 404 for everyone but landlords of the property in an agency.
- `POST /api/v1/properties` in a workspace: `landlord` may be omitted or `null`; `approval_authority: "agency"` is 422 with `errors[0].loc == ["body", "approval_authority"]`.
- `PersonOut.erase_blockers` may contain `owns_workspace_properties`.
- Python: `app.access.models.ROLE_KEYS`, `app.access.schemas.AgencyKind`, `app.access.service.ELEVATED_ROLES`, `ActiveMembership.agency_kind`, `MembershipRow.agency_kind`, `Ctx.agency_kind`, `app.workspaces.service.create_workspace / get_current_workspace / update_current_workspace / WorkspaceCreated / WorkspaceExists`, `app.properties.service.property_access`, `app.properties.repository.LANDLORD_ROLE_KEYS`.
- Test helpers: `tests.factories.create_self_managed_workspace(engine, owner_user_id, *, name="My properties", public_label="Private landlord") -> (agency_id, membership_id)`, `tests.factories.workspace_owner(engine, agency_id) -> (user_id, membership_id, cognito_sub)`; `login_with_role` and `bearer_for_role` accept `"owner_landlord"` (a new workspace when `agency_id` is omitted, the workspace's owner when it is given) and enable TOTP for every role in `ELEVATED_ROLES`.

---

### Task S-B1: Migration 0011, models, role sets, `agency_kind` in auth and memberships, non-superuser proofs

**Depends on:** nothing (wave 1).

**Files:**
- Create: `backend/migrations/versions/0011_self_managed.py`
- Modify: `backend/app/access/models.py`, `backend/app/access/schemas.py`, `backend/app/access/repository.py`, `backend/app/access/service.py`, `backend/app/auth/deps.py`, `backend/app/auth/schemas.py`, `backend/app/auth/router.py`, `backend/app/cli.py`
- Test (create): `backend/tests/integration/test_self_managed_schema.py`, `backend/tests/integration/test_owner_landlord_auth.py`
- Test (modify): `backend/tests/factories.py`, `backend/tests/auth_helpers.py`, `backend/tests/integration/test_migrations_nonsuperuser.py`, `backend/tests/integration/test_reference_data.py`, `backend/tests/integration/test_access_schema.py`, `backend/tests/integration/test_auth_routes.py`, `backend/tests/unit/test_resources.py`

**Interfaces:**
- Consumes: migrations 0001-0010; `app.access.repository._MEMBERSHIP_SELECT`, `MembershipRow`, `load_active_membership`, `get_ctx`, `/auth/me`.
- Produces:
  - Schema: `agencies.kind text NOT NULL DEFAULT 'agency'` (`agency`/`self_managed`), `agencies.owner_user_id uuid NULL REFERENCES users`, `agencies.public_label text NOT NULL` (1-80), `CHECK agencies_owner_kind`, unique index `agencies_one_self_managed_per_owner`; role id 6 `owner_landlord`; permission id 18 `workspace.manage`; triggers `properties_self_managed_authority` and `memberships_owner_landlord_rule` (`check_violation`); policy `memberships_owner_insert`; `GRANT UPDATE (name, public_label) ON agencies TO app_user` with policy `agencies_self_managed_update`.
  - SQL: `create_self_managed_workspace(p_owner uuid, p_name text, p_label text) RETURNS TABLE (agency_id uuid, membership_id uuid)`, `SECURITY DEFINER`; needs `app.user_id = p_owner`; raises `unique_violation` (23505) for a second workspace.
  - Python: `ROLE_KEYS` ends with `"owner_landlord"`; `Agency.kind`, `Agency.owner_user_id`, `Agency.public_label`; `AgencyKind = Literal["agency", "self_managed"]`; `ELEVATED_ROLES = frozenset({"agency_admin", "agency_staff", "owner_landlord"})`; `MembershipRow.agency_kind` and `ActiveMembership.agency_kind` (after `agency_name`); `Ctx.agency_kind: str`; `MembershipOut.agency_kind`, `NewMembershipOut.agency_kind`.
  - Test helpers: `create_self_managed_workspace`, `workspace_owner`; `login_with_role` / `bearer_for_role` support `owner_landlord`.

What this task proves: the migration runs up and down as a non-superuser owner with self-managed data; `owner_landlord` exists only in its owner's own workspace (trigger) and is never granted through `grant_membership` or invited; one workspace per user; approval authority is `landlord` in workspaces at the database level; `app_user` can read its workspace row, membership and role under user scope and agency scope, and can edit only name and label of its own workspace; the new `SECURITY DEFINER` function works for a `NOSUPERUSER NOBYPASSRLS` owner and only because of `memberships_owner_insert`; an owner without TOTP gets the MFA-setup session (cookie) or `mfa-setup-required` (bearer); `/auth/me` and `Ctx` carry `agency_kind`.

- [ ] **Step 1: Test helpers**

The factory writes `public_label` and gains the workspace helpers; the auth helpers learn `owner_landlord`.

`backend/tests/factories.py` (apply this change):
```diff
diff --git a/backend/tests/factories.py b/backend/tests/factories.py
index efc919f..932d0c2 100644
--- a/backend/tests/factories.py
+++ b/backend/tests/factories.py
@@ -11,18 +11,63 @@ from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine
 async def create_agency(
     engine: AsyncEngine, name: str | None = None, slug: str | None = None
 ) -> UUID:
+    name = name or f"Agency {uuid.uuid4().hex[:6]}"
     async with engine.begin() as conn:
         return (
             await conn.execute(
-                text("INSERT INTO agencies (name, slug) VALUES (:n, :s) RETURNING id"),
-                {
-                    "n": name or f"Agency {uuid.uuid4().hex[:6]}",
-                    "s": slug or f"agency-{uuid.uuid4().hex[:12]}",
-                },
+                text(
+                    "INSERT INTO agencies (name, slug, public_label) VALUES (:n, :s, :n) "
+                    "RETURNING id"
+                ),
+                {"n": name, "s": slug or f"agency-{uuid.uuid4().hex[:12]}"},
             )
         ).scalar_one()
 
 
+async def create_self_managed_workspace(
+    engine: AsyncEngine,
+    owner_user_id: UUID,
+    *,
+    name: str = "My properties",
+    public_label: str = "Private landlord",
+) -> tuple[UUID, UUID]:
+    """(agency_id, membership_id) of a new self-managed workspace, made the way the API makes
+    it: through the SECURITY DEFINER function, with the transaction scoped to the owner."""
+    async with engine.begin() as conn:
+        await conn.execute(
+            text("SELECT set_config('app.user_id', :u, true)"), {"u": str(owner_user_id)}
+        )
+        row = (
+            await conn.execute(
+                text(
+                    "SELECT agency_id, membership_id "
+                    "FROM create_self_managed_workspace(:o, :n, :l)"
+                ),
+                {"o": owner_user_id, "n": name, "l": public_label},
+            )
+        ).one()
+        return row[0], row[1]
+
+
+async def workspace_owner(engine: AsyncEngine, agency_id: UUID) -> tuple[UUID, UUID, str]:
+    """(user_id, membership_id, cognito_sub) of a self-managed workspace's owner."""
+    async with engine.connect() as conn:
+        await _scoped(conn, agency_id)
+        row = (
+            await conn.execute(
+                text(
+                    "SELECT u.id, m.id, u.cognito_sub FROM agencies a "
+                    "JOIN users u ON u.id = a.owner_user_id "
+                    "JOIN memberships m ON m.agency_id = a.id AND m.user_id = u.id "
+                    "JOIN roles r ON r.id = m.role_id AND r.key = 'owner_landlord' "
+                    "WHERE a.id = :a"
+                ),
+                {"a": agency_id},
+            )
+        ).one()
+        return row[0], row[1], row[2]
+
+
 async def create_user(
     engine: AsyncEngine,
     email: str | None = None,
```

`backend/tests/auth_helpers.py` (apply this change):
```diff
diff --git a/backend/tests/auth_helpers.py b/backend/tests/auth_helpers.py
index 1cde77c..5ee49c7 100644
--- a/backend/tests/auth_helpers.py
+++ b/backend/tests/auth_helpers.py
@@ -10,8 +10,15 @@ from httpx import AsyncClient, Response
 from sqlalchemy import text
 from sqlalchemy.ext.asyncio import AsyncEngine
 
+from app.access.service import ELEVATED_ROLES
 from app.auth.sessions import SessionData, SessionStore
-from tests.factories import create_agency, create_membership, create_user
+from tests.factories import (
+    create_agency,
+    create_membership,
+    create_self_managed_workspace,
+    create_user,
+    workspace_owner,
+)
 from tests.fakes import FakeIdentityProvider
 from tests.oidc_fakes import FakeCognito, FakeIssuer
 
@@ -72,11 +79,22 @@ async def login_with_role(
     role: str,
     agency_id: UUID | None = None,
 ) -> dict[str, Any]:
+    """Sign in (cookie session) as a new member with `role`, TOTP on for elevated roles.
+
+    For `owner_landlord`: with no `agency_id` a new user opens a new self-managed workspace;
+    with the id of an existing workspace, its owner signs in."""
     sub, email = f"sub-{uuid.uuid4()}", f"{role}-{uuid.uuid4().hex[:8]}@example.test"
-    agency = agency_id or await create_agency(engine)
-    user = await create_user(engine, sub=sub, email=email)
-    membership = await create_membership(engine, agency, user, role)
-    if role in ("agency_admin", "agency_staff"):
+    if role == "owner_landlord" and agency_id is not None:
+        agency = agency_id
+        user, membership, sub = await workspace_owner(engine, agency)
+    elif role == "owner_landlord":
+        user = await create_user(engine, sub=sub, email=email)
+        agency, membership = await create_self_managed_workspace(engine, user)
+    else:
+        agency = agency_id or await create_agency(engine)
+        user = await create_user(engine, sub=sub, email=email)
+        membership = await create_membership(engine, agency, user, role)
+    if role in ELEVATED_ROLES:
         idp.totp_subs.add(sub)
     r = await login_as(client, cognito, sub=sub, email=email)
     assert r.status_code == 302, r.text
@@ -99,16 +117,25 @@ async def bearer_for_role(
     agency_id: UUID | None = None,
     user_id: UUID | None = None,
 ) -> dict[str, Any]:
-    """A bearer-token caller with an active membership (TOTP on for staff roles).
+    """A bearer-token caller with an active membership (TOTP on for elevated roles).
 
     Pass `user_id` to give an existing user (e.g. a property's landlord) a token; that user
-    must have been created with a known sub, so a new user is created when it is omitted."""
+    must have been created with a known sub, so a new user is created when it is omitted.
+    For `owner_landlord` the token is the workspace owner's (a new workspace and owner when
+    `agency_id` is omitted)."""
     sub = f"sub-{uuid.uuid4()}"
-    agency = agency_id or await create_agency(engine)
     membership: UUID | None = None
-    if user_id is None:
+    if role == "owner_landlord" and agency_id is not None:
+        agency = agency_id
+        user, membership, sub = await workspace_owner(engine, agency)
+    elif role == "owner_landlord":
+        user = await create_user(engine, sub=sub)
+        agency, membership = await create_self_managed_workspace(engine, user)
+    elif user_id is None:
+        agency = agency_id or await create_agency(engine)
         user = await create_user(engine, sub=sub)
     else:
+        agency = agency_id or await create_agency(engine)
         user = user_id
         async with engine.begin() as conn:
             await conn.execute(
@@ -129,7 +156,7 @@ async def bearer_for_role(
             ).scalar_one_or_none()
     if membership is None:
         membership = await create_membership(engine, agency, user, role)
-    if role in ("agency_admin", "agency_staff"):
+    if role in ELEVATED_ROLES:
         idp.totp_subs.add(sub)
     return {
         "agency": agency,
```

- [ ] **Step 2: Write the failing tests**

`backend/tests/integration/test_self_managed_schema.py` (new file):
```python
"""Migration 0011: self-managed workspaces, the owner_landlord role and their database rules."""

from uuid import UUID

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
    with pytest.raises(IntegrityError) as exc:
        await create_self_managed_workspace(migrator_engine, owner, name="Second")
    assert getattr(exc.value.orig, "sqlstate", None) == "23505"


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

    async def update(scope: UUID, sql: str) -> int:
        async with app_engine.begin() as conn:
            await conn.execute(
                text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(scope)}
            )
            return (await conn.execute(text(sql))).rowcount

    assert await update(workspace, "UPDATE agencies SET name = 'Flats', public_label = 'J'") == 1
    # An agency row is never updated by app_user, even in its own scope.
    assert await update(agency, "UPDATE agencies SET name = 'Renamed'") == 0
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
    assert names == {workspace: "Flats", agency: "Agency Name"}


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
```

`backend/tests/integration/test_owner_landlord_auth.py` (new file):
```python
"""owner_landlord in sessions: agency_kind everywhere, MFA required, never granted directly."""

import uuid
from collections.abc import AsyncIterator

import pytest
from asgi_lifespan import LifespanManager
from fastapi import APIRouter, Depends, FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

from app.access.service import ELEVATED_ROLES, grant_membership
from app.auth.deps import Ctx, get_ctx
from tests.auth_helpers import login_as, me
from tests.factories import (
    create_agency,
    create_membership,
    create_self_managed_workspace,
    create_user,
)
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito, FakeIssuer

pytestmark = pytest.mark.integration

probe = APIRouter()


@probe.get("/probe/kind")
async def kind(ctx: Ctx = Depends(get_ctx)) -> dict[str, str]:
    return {"agency_kind": ctx.agency_kind, "role": ctx.role_key}


@pytest.fixture
async def c(app: FastAPI) -> AsyncIterator[AsyncClient]:
    app.include_router(probe)
    async with LifespanManager(app) as m:
        async with AsyncClient(
            transport=ASGITransport(app=m.app), base_url="http://test"
        ) as client:
            yield client


def _ids() -> tuple[str, str]:
    return f"sub-{uuid.uuid4()}", f"o-{uuid.uuid4().hex[:10]}@example.test"


def test_owner_landlord_requires_mfa() -> None:
    assert "owner_landlord" in ELEVATED_ROLES


async def test_owner_without_totp_gets_mfa_setup_session(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    sub, email = _ids()
    user = await create_user(migrator_engine, sub=sub, email=email)
    await create_self_managed_workspace(migrator_engine, user)
    r = await login_as(client, cognito, sub=sub, email=email)
    assert r.headers["location"] == "http://test/mfa-setup"
    body = await me(client)
    assert body["mfa_setup_required"] is True and body["permissions"] == []


async def test_me_lists_agency_kind_for_every_membership(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    sub, email = _ids()
    idp.totp_subs.add(sub)
    user = await create_user(migrator_engine, sub=sub, email=email)
    agency = await create_agency(migrator_engine, "Zeta Lettings")
    await create_membership(migrator_engine, agency, user, "landlord")
    workspace, owner_m = await create_self_managed_workspace(
        migrator_engine, user, name="Alpha flats"
    )
    await login_as(client, cognito, sub=sub, email=email)
    body = await me(client)
    kinds = {m["agency_name"]: m["agency_kind"] for m in body["memberships"]}
    assert kinds == {"Alpha flats": "self_managed", "Zeta Lettings": "agency"}
    # Memberships are ordered by agency name, so the workspace is the active one.
    assert body["active_membership_id"] == str(owner_m)
    assert "workspace.manage" in body["permissions"]
    assert "staff.invite" not in body["permissions"]
    assert body["new_memberships"] == []
    assert workspace


async def test_ctx_exposes_agency_kind(
    c: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    sub, _ = _ids()
    user = await create_user(migrator_engine, sub=sub)
    _, owner_m = await create_self_managed_workspace(migrator_engine, user)
    agency = await create_agency(migrator_engine)
    tenant_m = await create_membership(migrator_engine, agency, user, "tenant")
    idp.totp_subs.add(sub)
    auth = {"Authorization": f"Bearer {issuer.access_token(sub)}"}
    r = await c.get("/probe/kind", headers={**auth, "X-Membership-Id": str(owner_m)})
    assert r.json() == {"agency_kind": "self_managed", "role": "owner_landlord"}
    r = await c.get("/probe/kind", headers={**auth, "X-Membership-Id": str(tenant_m)})
    assert r.json() == {"agency_kind": "agency", "role": "tenant"}


async def test_bearer_owner_without_totp_is_refused(
    c: AsyncClient, issuer: FakeIssuer, migrator_engine: AsyncEngine
) -> None:
    sub, _ = _ids()
    user = await create_user(migrator_engine, sub=sub)
    _, owner_m = await create_self_managed_workspace(migrator_engine, user)
    r = await c.get(
        "/probe/kind",
        headers={
            "Authorization": f"Bearer {issuer.access_token(sub)}",
            "X-Membership-Id": str(owner_m),
        },
    )
    assert r.status_code == 403 and r.json()["type"] == "mfa-setup-required"


async def test_grant_membership_refuses_owner_landlord(
    migrated_db: dict[str, str], migrator_engine: AsyncEngine
) -> None:
    owner = await create_user(migrator_engine)
    workspace, _ = await create_self_managed_workspace(migrator_engine, owner)
    other = await create_user(migrator_engine)
    engine = create_async_engine(migrated_db["app"])
    try:
        async with async_sessionmaker(engine)() as session:
            for user in (owner, other):
                with pytest.raises(ValueError, match="cannot be granted directly"):
                    await grant_membership(
                        session,
                        agency_id=workspace,
                        user_id=user,
                        role_key="owner_landlord",
                        invited_by=None,
                    )
    finally:
        await engine.dispose()


async def test_invite_cannot_name_owner_landlord(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    sub, email = _ids()
    idp.totp_subs.add(sub)
    agency = await create_agency(migrator_engine)
    admin = await create_user(migrator_engine, sub=sub, email=email)
    await create_membership(migrator_engine, agency, admin, "agency_admin")
    await login_as(client, cognito, sub=sub, email=email)
    csrf = (await me(client))["csrf_token"]
    r = await client.post(
        "/api/v1/members/invite",
        headers={"X-CSRF-Token": csrf},
        json={"email": "x@example.test", "full_name": "X", "role": "owner_landlord"},
    )
    assert r.status_code == 422
    assert idp.users == {}
```

The non-superuser chain test gains self-managed data and a 0011 round trip; the seeded role tables and `/auth/me` payloads gain the new role and field; the unit `Ctx` builder passes `agency_kind`.

`backend/tests/integration/test_migrations_nonsuperuser.py` (apply this change):
```diff
diff --git a/backend/tests/integration/test_migrations_nonsuperuser.py b/backend/tests/integration/test_migrations_nonsuperuser.py
index 0d00c71..8c53781 100644
--- a/backend/tests/integration/test_migrations_nonsuperuser.py
+++ b/backend/tests/integration/test_migrations_nonsuperuser.py
@@ -21,8 +21,10 @@ from testcontainers.postgres import PostgresContainer
 
 from tests.factories import (
     add_tenancy_tenant,
+    create_landlord_link,
     create_membership,
     create_property,
+    create_self_managed_workspace,
     create_tenancy,
     create_user,
 )
@@ -63,6 +65,12 @@ async def _scalar(engine: AsyncEngine, query: str, **params: object) -> object:
         return (await conn.execute(text(query), params)).scalar_one()
 
 
+async def _scoped_scalar(engine: AsyncEngine, agency: UUID, query: str, **params: object) -> object:
+    async with engine.begin() as conn:
+        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
+        return (await conn.execute(text(query), params)).scalar_one()
+
+
 async def test_chain_with_data_as_non_superuser_owner(owner_url: str) -> None:
     cfg = _cfg(owner_url)
     engine = create_async_engine(owner_url)
@@ -92,6 +100,57 @@ async def test_chain_with_data_as_non_superuser_owner(owner_url: str) -> None:
             == "example-lettings"
         )
 
+        # A self-managed workspace (0011), created through the SECURITY DEFINER function
+        # owned by this non-superuser owner, with a property and its owner as landlord.
+        owner = await create_user(engine, full_name="Olivia Owner")
+        workspace, _ = await create_self_managed_workspace(engine, owner)
+        ws_property = await create_property(engine, workspace)
+        await create_landlord_link(engine, workspace, ws_property, owner)
+        assert (
+            await _scalar(
+                engine,
+                "SELECT kind || ':' || public_label FROM agencies WHERE id = :i",
+                i=workspace,
+            )
+            == "self_managed:Private landlord"
+        )
+        owner_memberships = (
+            "SELECT count(*) FROM memberships m JOIN roles r ON r.id = m.role_id "
+            "WHERE m.agency_id = :a AND r.key = 'owner_landlord'"
+        )
+        assert await _scoped_scalar(engine, workspace, owner_memberships, a=workspace) == 1
+
+        # 0011 downgrade and upgrade: the workspace stays (as an agency) with its property.
+        await asyncio.to_thread(command.downgrade, cfg, "0010")
+        assert (
+            await _scoped_scalar(
+                engine,
+                workspace,
+                "SELECT count(*) FROM memberships WHERE agency_id = :a AND user_id = :u",
+                a=workspace,
+                u=owner,
+            )
+            == 0
+        )
+        await asyncio.to_thread(command.upgrade, cfg, "head")
+        assert (
+            await _scalar(
+                engine,
+                "SELECT kind || ':' || public_label || ':' || (owner_user_id IS NULL)::text "
+                "FROM agencies WHERE id = :i",
+                i=workspace,
+            )
+            == "agency:My properties:true"
+        )
+        assert (
+            await _scoped_scalar(
+                engine, workspace, "SELECT count(*) FROM properties WHERE id = :p", p=ws_property
+            )
+            == 1
+        )
+        # The owner can start a new workspace after the round trip.
+        await create_self_managed_workspace(engine, owner)
+
         # Data for every downgrade that touches rows: an applicant membership (0004) and a
         # draft tenancy with two erased invite rows (0010).
         applicant = await create_user(engine, full_name="Applicant Person")
```

`backend/tests/integration/test_reference_data.py` (apply this change):
```diff
diff --git a/backend/tests/integration/test_reference_data.py b/backend/tests/integration/test_reference_data.py
index 87ad62b..93b2f2f 100644
--- a/backend/tests/integration/test_reference_data.py
+++ b/backend/tests/integration/test_reference_data.py
@@ -51,6 +51,22 @@ EXPECTED = {
     },
     "tenant": {"profile.view", "tenancies.view"},
     "applicant": {"profile.view", "applications.view", "applications.apply"},
+    # agency_admin's grants without staff management, plus workspace.manage (migration 0011).
+    "owner_landlord": {
+        "audit.view",
+        "profile.view",
+        "properties.view",
+        "properties.manage",
+        "tenancies.view",
+        "tenancies.manage",
+        "listings.manage",
+        "applications.view",
+        "applications.review",
+        "applications.decide",
+        "people.view",
+        "personal_data.erase",
+        "workspace.manage",
+    },
 }
 
 
```

`backend/tests/integration/test_access_schema.py` (apply this change):
```diff
diff --git a/backend/tests/integration/test_access_schema.py b/backend/tests/integration/test_access_schema.py
index e39fed7..2897698 100644
--- a/backend/tests/integration/test_access_schema.py
+++ b/backend/tests/integration/test_access_schema.py
@@ -37,7 +37,14 @@ async def test_roles_and_permissions_seeded(migrator_engine: AsyncEngine) -> Non
             .scalars()
             .all()
         )
-    assert roles == ["agency_admin", "agency_staff", "landlord", "tenant", "applicant"]
+    assert roles == [
+        "agency_admin",
+        "agency_staff",
+        "landlord",
+        "tenant",
+        "applicant",
+        "owner_landlord",
+    ]
     assert set(admin_perms) >= {
         "audit.view",
         "profile.view",
```

`backend/tests/integration/test_auth_routes.py` (apply this change):
```diff
diff --git a/backend/tests/integration/test_auth_routes.py b/backend/tests/integration/test_auth_routes.py
index a11cb5c..840c51f 100644
--- a/backend/tests/integration/test_auth_routes.py
+++ b/backend/tests/integration/test_auth_routes.py
@@ -418,7 +418,12 @@ async def test_second_invite_sets_new_membership_notice_and_dismiss_clears(
     await login_as(client, cognito, sub=sub, email=email)
     body = await me(client)
     assert body["new_memberships"] == [
-        {"id": str(new_m), "agency_name": "Second Agency", "role": "tenant"}
+        {
+            "id": str(new_m),
+            "agency_name": "Second Agency",
+            "agency_kind": "agency",
+            "role": "tenant",
+        }
     ]
 
     r = await client.post("/api/v1/auth/me/notices/dismiss")
```

`backend/tests/unit/test_resources.py` (apply this change):
```diff
diff --git a/backend/tests/unit/test_resources.py b/backend/tests/unit/test_resources.py
index d3a4b99..01729f5 100644
--- a/backend/tests/unit/test_resources.py
+++ b/backend/tests/unit/test_resources.py
@@ -25,6 +25,7 @@ def _ctx(*permissions: str) -> Ctx:
         user_id=uuid4(),
         agency_id=uuid4(),
         agency_name="A",
+        agency_kind="agency",
         membership_id=uuid4(),
         role_key="x",
         permissions=frozenset(permissions),
```

- [ ] **Step 3: Run the tests to verify they fail**

Run: `uv run pytest -q tests/integration/test_self_managed_schema.py tests/integration/test_owner_landlord_auth.py tests/integration/test_migrations_nonsuperuser.py tests/integration/test_reference_data.py tests/integration/test_access_schema.py tests/integration/test_auth_routes.py tests/unit/test_resources.py`
Expected: FAIL (about 53 failed, 13 passed). Most errors are `column "public_label" of relation "agencies" does not exist` (the factory writes it) or `function create_self_managed_workspace(...) does not exist`; `tests/unit/test_resources.py` fails with `unexpected keyword argument 'agency_kind'`.

- [ ] **Step 4: Write migration 0011**

`backend/migrations/versions/0011_self_managed.py` (new file):
```python
"""self-managed workspaces: agency kind, owner and public label; owner_landlord role

Revision ID: 0011
Revises: 0010
"""

from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

AGENCY = "nullif(current_setting('app.agency_id', true), '')::uuid"
USER = "nullif(current_setting('app.user_id', true), '')::uuid"
# The permissions agency_admin holds that the owner of a self-managed workspace does not get:
# no staff management (co-owners are added from a property's landlords) and no delegation of
# decisions (the landlord always decides in their own workspace).
OWNER_EXCLUDED = ("staff.view", "staff.invite", "staff.remove", "properties.set_approval")

UPGRADE = [
    """
    ALTER TABLE agencies ADD COLUMN kind text NOT NULL DEFAULT 'agency'
      CHECK (kind IN ('agency', 'self_managed'))
    """,
    "ALTER TABLE agencies ADD COLUMN owner_user_id uuid REFERENCES users (id)",
    "ALTER TABLE agencies ADD COLUMN public_label text",
    # agencies has FORCE ROW LEVEL SECURITY and no UPDATE policy for the owner, so on RDS
    # (owner is neither superuser nor BYPASSRLS) the backfill would match no rows. Lift it.
    "ALTER TABLE agencies NO FORCE ROW LEVEL SECURITY",
    "UPDATE agencies SET public_label = left(name, 80)",
    "ALTER TABLE agencies FORCE ROW LEVEL SECURITY",
    "ALTER TABLE agencies ALTER COLUMN public_label SET NOT NULL",
    """
    ALTER TABLE agencies ADD CONSTRAINT agencies_public_label_length
      CHECK (char_length(public_label) BETWEEN 1 AND 80)
    """,
    """
    ALTER TABLE agencies ADD CONSTRAINT agencies_owner_kind
      CHECK ((kind = 'self_managed') = (owner_user_id IS NOT NULL))
    """,
    """
    CREATE UNIQUE INDEX agencies_one_self_managed_per_owner
      ON agencies (owner_user_id) WHERE kind = 'self_managed'
    """,
    "INSERT INTO roles (id, key, name) VALUES (6, 'owner_landlord', 'Owner landlord')",
    """
    INSERT INTO permissions (id, key, description)
      VALUES (18, 'workspace.manage', 'Edit the name and public label of own workspace')
    """,
    f"""
    INSERT INTO role_permissions (role_id, permission_id)
      SELECT (SELECT id FROM roles WHERE key = 'owner_landlord'), rp.permission_id
      FROM role_permissions rp
      JOIN roles r ON r.id = rp.role_id
      JOIN permissions p ON p.id = rp.permission_id
      WHERE r.key = 'agency_admin' AND p.key NOT IN {OWNER_EXCLUDED!r}
      UNION
      SELECT (SELECT id FROM roles WHERE key = 'owner_landlord'),
             (SELECT id FROM permissions WHERE key = 'workspace.manage')
    """,  # noqa: S608 - constants only, no user input
    # In a self-managed workspace the landlord always decides. Read as the invoker: app_user
    # sees the agency it is scoped to, which is the only agency it can write properties for.
    """
    CREATE FUNCTION properties_self_managed_authority() RETURNS trigger
      LANGUAGE plpgsql AS $fn$
    BEGIN
      IF NEW.approval_authority <> 'landlord' AND (
        SELECT kind FROM agencies WHERE id = NEW.agency_id
      ) IS DISTINCT FROM 'agency' THEN
        RAISE EXCEPTION 'approval authority must be landlord in a self-managed workspace'
          USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER properties_self_managed_authority
      BEFORE INSERT OR UPDATE OF approval_authority, agency_id ON properties
      FOR EACH ROW EXECUTE FUNCTION properties_self_managed_authority()
    """,
    # owner_landlord exists only in the owner's own self-managed workspace. If the agency row
    # is not visible to the writer, the check fails (closed).
    """
    CREATE FUNCTION memberships_owner_landlord_rule() RETURNS trigger
      LANGUAGE plpgsql AS $fn$
    BEGIN
      IF NEW.role_id = (SELECT id FROM roles WHERE key = 'owner_landlord') AND NOT EXISTS (
        SELECT 1 FROM agencies a
        WHERE a.id = NEW.agency_id AND a.kind = 'self_managed' AND a.owner_user_id = NEW.user_id
      ) THEN
        RAISE EXCEPTION 'owner_landlord is only for the owner of a self-managed workspace'
          USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER memberships_owner_landlord_rule BEFORE INSERT OR UPDATE ON memberships
      FOR EACH ROW EXECUTE FUNCTION memberships_owner_landlord_rule()
    """,
    # Lets the owner (and so the SECURITY DEFINER function below) insert the first membership
    # of a new workspace before any agency scope exists. app_user never gets this policy.
    """
    CREATE POLICY memberships_owner_insert ON memberships FOR INSERT TO app_migrator
      WITH CHECK (true)
    """,
    # app_user cannot insert agencies. This creates the workspace and its active owner
    # membership in the caller's transaction, only for the user the transaction is scoped to.
    # A second workspace for the same owner raises unique_violation (partial unique index).
    f"""
    CREATE FUNCTION create_self_managed_workspace(p_owner uuid, p_name text, p_label text)
      RETURNS TABLE (agency_id uuid, membership_id uuid)
      LANGUAGE plpgsql VOLATILE SECURITY DEFINER
      SET search_path = pg_catalog, public, pg_temp AS $fn$
    DECLARE
      v_slug text;
      v_agency uuid;
      v_membership uuid;
    BEGIN
      IF p_owner IS NULL OR p_owner IS DISTINCT FROM {USER} THEN
        RAISE EXCEPTION 'a workspace can only be created for the scoped user'
          USING ERRCODE = 'insufficient_privilege';
      END IF;
      IF char_length(btrim(coalesce(p_name, ''))) NOT BETWEEN 1 AND 120 THEN
        RAISE EXCEPTION 'workspace name must be 1 to 120 characters'
          USING ERRCODE = 'check_violation';
      END IF;
      -- Random, so a public listing never shows a slug made from a person's name.
      LOOP
        v_slug := 'landlord-' || substr(replace(gen_random_uuid()::text, '-', ''), 1, 12);
        EXIT WHEN NOT EXISTS (SELECT 1 FROM agencies a WHERE a.slug = v_slug);
      END LOOP;
      INSERT INTO agencies (name, slug, kind, owner_user_id, public_label)
        VALUES (btrim(p_name), v_slug, 'self_managed', p_owner, btrim(p_label))
        RETURNING id INTO v_agency;
      INSERT INTO memberships (agency_id, user_id, role_id, status)
        VALUES (v_agency, p_owner, (SELECT id FROM roles WHERE key = 'owner_landlord'), 'active')
        RETURNING id INTO v_membership;
      RETURN QUERY SELECT v_agency, v_membership;
    END
    $fn$
    """,  # noqa: S608 - constants only, no user input
    "REVOKE ALL ON FUNCTION create_self_managed_workspace(uuid, text, text) FROM PUBLIC",
    "GRANT EXECUTE ON FUNCTION create_self_managed_workspace(uuid, text, text) TO app_user",
    # The owner edits their workspace's name and public label; agency rows stay read-only.
    "GRANT UPDATE (name, public_label) ON agencies TO app_user",
    f"""
    CREATE POLICY agencies_self_managed_update ON agencies FOR UPDATE TO app_user
      USING (id = {AGENCY} AND kind = 'self_managed')
      WITH CHECK (id = {AGENCY} AND kind = 'self_managed')
    """,
]

DOWNGRADE = [
    "DROP POLICY agencies_self_managed_update ON agencies",
    "REVOKE UPDATE (name, public_label) ON agencies FROM app_user",
    "DROP FUNCTION create_self_managed_workspace(uuid, text, text)",
    "DROP POLICY memberships_owner_insert ON memberships",
    "DROP TRIGGER memberships_owner_landlord_rule ON memberships",
    "DROP FUNCTION memberships_owner_landlord_rule()",
    "DROP TRIGGER properties_self_managed_authority ON properties",
    "DROP FUNCTION properties_self_managed_authority()",
    # owner_landlord memberships cannot outlive their role. memberships has FORCE ROW LEVEL
    # SECURITY, which also binds the table owner (RDS), so lift it for this delete.
    "ALTER TABLE memberships NO FORCE ROW LEVEL SECURITY",
    "DELETE FROM memberships WHERE role_id = (SELECT id FROM roles WHERE key = 'owner_landlord')",
    "ALTER TABLE memberships FORCE ROW LEVEL SECURITY",
    """
    DELETE FROM role_permissions
      WHERE role_id = (SELECT id FROM roles WHERE key = 'owner_landlord')
         OR permission_id = (SELECT id FROM permissions WHERE key = 'workspace.manage')
    """,
    "DELETE FROM permissions WHERE key = 'workspace.manage'",
    "DELETE FROM roles WHERE key = 'owner_landlord'",
    # Workspaces stay as ordinary agencies (their properties and people are kept).
    "DROP INDEX agencies_one_self_managed_per_owner",
    "ALTER TABLE agencies DROP CONSTRAINT agencies_owner_kind",
    "ALTER TABLE agencies DROP CONSTRAINT agencies_public_label_length",
    "ALTER TABLE agencies DROP COLUMN public_label",
    "ALTER TABLE agencies DROP COLUMN owner_user_id",
    "ALTER TABLE agencies DROP COLUMN kind",
]


def upgrade() -> None:
    # One statement per call: asyncpg cannot run multiple commands in one execute.
    for stmt in UPGRADE:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in DOWNGRADE:
        op.execute(stmt)
```

- [ ] **Step 5: Run the database tests**

Run: `uv run pytest -q tests/integration/test_self_managed_schema.py tests/integration/test_migrations_nonsuperuser.py tests/integration/test_reference_data.py tests/integration/test_access_schema.py`
Expected: PASS (all). `tests/integration/test_owner_landlord_auth.py` and `tests/unit/test_resources.py` still fail (no `agency_kind` yet).

- [ ] **Step 6: Carry `kind` and `agency_kind` through models, memberships, `Ctx` and `/auth/me`**

`backend/app/access/models.py` (apply this change):
```diff
diff --git a/backend/app/access/models.py b/backend/app/access/models.py
index 645c59f..1aa4cb9 100644
--- a/backend/app/access/models.py
+++ b/backend/app/access/models.py
@@ -7,7 +7,7 @@ from sqlalchemy import Column, DateTime, ForeignKey, SmallInteger, Table, Text,
 from sqlalchemy.dialects.postgresql import CITEXT, JSONB, UUID
 from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
 
-ROLE_KEYS = ("agency_admin", "agency_staff", "landlord", "tenant", "applicant")
+ROLE_KEYS = ("agency_admin", "agency_staff", "landlord", "tenant", "applicant", "owner_landlord")
 
 
 class MembershipStatus(StrEnum):
@@ -27,6 +27,11 @@ class Agency(Base):
     )
     name: Mapped[str] = mapped_column(Text)
     slug: Mapped[str] = mapped_column(Text, unique=True)
+    kind: Mapped[str] = mapped_column(Text, server_default="agency")
+    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(
+        UUID(as_uuid=True), ForeignKey("users.id")
+    )
+    public_label: Mapped[str] = mapped_column(Text)
     created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
 
 
```

`backend/app/access/schemas.py` (apply this change):
```diff
diff --git a/backend/app/access/schemas.py b/backend/app/access/schemas.py
index d3e50b5..079053d 100644
--- a/backend/app/access/schemas.py
+++ b/backend/app/access/schemas.py
@@ -4,7 +4,9 @@ from uuid import UUID
 
 from pydantic import BaseModel, EmailStr, Field
 
+# Roles an admin may invite. owner_landlord and applicant are never invited.
 RoleKey = Literal["agency_admin", "agency_staff", "landlord", "tenant"]
+AgencyKind = Literal["agency", "self_managed"]
 
 
 class InviteIn(BaseModel):
```

`backend/app/access/repository.py` (apply this change):
```diff
diff --git a/backend/app/access/repository.py b/backend/app/access/repository.py
index d4c0950..71b81df 100644
--- a/backend/app/access/repository.py
+++ b/backend/app/access/repository.py
@@ -21,6 +21,7 @@ class MembershipRow:
     id: UUID
     agency_id: UUID
     agency_name: str
+    agency_kind: str
     user_id: UUID
     role_key: str
     status: str
@@ -51,7 +52,8 @@ class AuditRow:
 ADMIN_FLOOR_PERMISSION = "staff.remove"
 
 _MEMBERSHIP_SELECT = """
-    SELECT m.id, m.agency_id, a.name AS agency_name, m.user_id, r.key AS role_key, m.status
+    SELECT m.id, m.agency_id, a.name AS agency_name, a.kind AS agency_kind, m.user_id,
+           r.key AS role_key, m.status
     FROM memberships m
     JOIN agencies a ON a.id = m.agency_id
     JOIN roles r ON r.id = m.role_id
```

`backend/app/access/service.py` (apply this change):
```diff
diff --git a/backend/app/access/service.py b/backend/app/access/service.py
index 913e86d..8082732 100644
--- a/backend/app/access/service.py
+++ b/backend/app/access/service.py
@@ -22,8 +22,9 @@ if TYPE_CHECKING:
 
 log = logging.getLogger(__name__)
 
-# Roles that must have TOTP enrolled (spec MFA rule); not an authorization gate.
-ELEVATED_ROLES = frozenset({"agency_admin", "agency_staff"})
+# Roles that must have TOTP enrolled (spec MFA rule); not an authorization gate. Also never
+# granted through `grant_membership`.
+ELEVATED_ROLES = frozenset({"agency_admin", "agency_staff", "owner_landlord"})
 
 
 @dataclass(frozen=True)
@@ -38,6 +39,7 @@ class ActiveMembership:
     membership_id: UUID
     agency_id: UUID
     agency_name: str
+    agency_kind: str
     role_key: str
     permissions: frozenset[str]
 
@@ -83,7 +85,7 @@ async def load_active_membership(
     if m is None or m.user_id != user_id or m.status != MembershipStatus.active:
         return None
     perms = await repo.permissions_for_role(session, m.role_key)
-    return ActiveMembership(m.id, m.agency_id, m.agency_name, m.role_key, perms)
+    return ActiveMembership(m.id, m.agency_id, m.agency_name, m.agency_kind, m.role_key, perms)
 
 
 async def audit(
```

`backend/app/auth/deps.py` (apply this change):
```diff
diff --git a/backend/app/auth/deps.py b/backend/app/auth/deps.py
index 87499ef..05cde6d 100644
--- a/backend/app/auth/deps.py
+++ b/backend/app/auth/deps.py
@@ -45,6 +45,7 @@ class Ctx:
     user_id: UUID
     agency_id: UUID
     agency_name: str
+    agency_kind: str  # "agency" | "self_managed"
     membership_id: UUID
     role_key: str
     permissions: frozenset[str]
@@ -216,6 +217,7 @@ async def get_ctx(
         user_id=auth.user_id,
         agency_id=active.agency_id,
         agency_name=active.agency_name,
+        agency_kind=active.agency_kind,
         membership_id=active.membership_id,
         role_key=active.role_key,
         permissions=active.permissions,
```

`backend/app/auth/schemas.py` (apply this change):
```diff
diff --git a/backend/app/auth/schemas.py b/backend/app/auth/schemas.py
index 01dcb8d..1fef297 100644
--- a/backend/app/auth/schemas.py
+++ b/backend/app/auth/schemas.py
@@ -2,6 +2,8 @@ from uuid import UUID
 
 from pydantic import BaseModel, Field
 
+from app.access.schemas import AgencyKind
+
 
 class UserOut(BaseModel):
     id: UUID
@@ -13,12 +15,14 @@ class MembershipOut(BaseModel):
     id: UUID
     agency_id: UUID
     agency_name: str
+    agency_kind: AgencyKind
     role: str
 
 
 class NewMembershipOut(BaseModel):
     id: UUID
     agency_name: str
+    agency_kind: AgencyKind
     role: str
 
 
```

`backend/app/auth/router.py` (apply this change):
```diff
diff --git a/backend/app/auth/router.py b/backend/app/auth/router.py
index f6c0a27..3f92b4d 100644
--- a/backend/app/auth/router.py
+++ b/backend/app/auth/router.py
@@ -231,7 +231,11 @@ async def me(auth: AuthState = Depends(current_auth), db: AsyncSession = Depends
         user=UserOut(id=user.id, email=user.email, full_name=user.full_name),
         memberships=[
             MembershipOut(
-                id=m.id, agency_id=m.agency_id, agency_name=m.agency_name, role=m.role_key
+                id=m.id,
+                agency_id=m.agency_id,
+                agency_name=m.agency_name,
+                agency_kind=m.agency_kind,
+                role=m.role_key,
             )
             for m in memberships
         ],
@@ -240,7 +244,9 @@ async def me(auth: AuthState = Depends(current_auth), db: AsyncSession = Depends
         csrf_token=auth.session.csrf_token if auth.session else None,
         mfa_setup_required=auth.mfa_setup_only,
         new_memberships=[
-            NewMembershipOut(id=m.id, agency_name=m.agency_name, role=m.role_key)
+            NewMembershipOut(
+                id=m.id, agency_name=m.agency_name, agency_kind=m.agency_kind, role=m.role_key
+            )
             for m in memberships
             if str(m.id) in pending_notice
         ],
```

`backend/app/cli.py` (apply this change):
```diff
diff --git a/backend/app/cli.py b/backend/app/cli.py
index 25a6a48..fe858e4 100644
--- a/backend/app/cli.py
+++ b/backend/app/cli.py
@@ -48,7 +48,10 @@ async def seed_agency(
         await set_db_scope(session, agency_id=agency_id)
         if existing is None:
             await session.execute(
-                text("INSERT INTO agencies (id, name, slug) VALUES (:id, :n, :s)"),
+                text(
+                    "INSERT INTO agencies (id, name, slug, public_label) "
+                    "VALUES (:id, :n, :s, left(:n, 80))"
+                ),
                 {"id": agency_id, "n": name, "s": await unique_agency_slug(session, name)},
             )
         user = await repo.find_or_create_user(
```

- [ ] **Step 7: Run the task tests and the gate**

Run: `uv run pytest -q tests/integration/test_self_managed_schema.py tests/integration/test_owner_landlord_auth.py tests/integration/test_migrations_nonsuperuser.py tests/integration/test_reference_data.py tests/integration/test_access_schema.py tests/integration/test_auth_routes.py tests/integration/test_models_match_schema.py tests/integration/test_cli.py tests/unit`
Expected: PASS.

Run: `uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest -q`
Expected: `All checks passed!`, `Success: no issues found`, and the whole suite passes (about 664 tests).

- [ ] **Step 8: Commit**

```bash
git add backend/migrations/versions/0011_self_managed.py backend/app/access backend/app/auth backend/app/cli.py backend/tests
git commit -m "feat(access): self-managed workspaces schema, owner_landlord role and agency_kind"
```

---

### Task S-B2: `workspaces` module: create, get, update; audit; MFA on switch

**Depends on:** S-B1 (wave 2).

**Files:**
- Create: `backend/app/workspaces/__init__.py` (empty), `backend/app/workspaces/schemas.py`, `backend/app/workspaces/repository.py`, `backend/app/workspaces/service.py`, `backend/app/workspaces/router.py`
- Modify: `backend/app/main.py`, `backend/app/auth/router.py` (switch-membership MFA), `backend/app/auth/deps.py` (docstring of `require_user`)
- Test (create): `backend/tests/integration/test_workspaces_api.py`
- Test (modify): `backend/tests/isolation/test_isolation_matrix.py` (classify the three routes)

**Interfaces:**
- Consumes: `create_self_managed_workspace` (SQL), `Agency` model, `require_user`, `get_ctx`, `require`, `audit`, `set_db_scope`, `rate_limit`, `ELEVATED_ROLES`, `IdentityProvider.totp_enabled`; test helpers from S-B1.
- Produces:
  - `app.workspaces.schemas`: `WorkspaceIn`, `WorkspaceUpdate`, `WorkspaceOut`, `WorkspaceCreatedOut`.
  - `app.workspaces.repository`: `WorkspaceRow(id, name, kind, public_label)`, `owns_workspace(db, user_id) -> bool`, `create_self_managed(db, *, owner_user_id, name, public_label) -> tuple[UUID, UUID]`, `get_workspace(db, agency_id) -> WorkspaceRow | None`, `update_workspace(db, agency_id, values) -> None`.
  - `app.workspaces.service`: `WorkspaceExists(Conflict)` (type `workspace-exists`), `WorkspaceCreated(workspace: WorkspaceOut, membership_id: UUID)`, `create_workspace(ctx: UserCtx, *, name: str, public_label: str) -> WorkspaceCreated`, `get_current_workspace(ctx: Ctx) -> WorkspaceOut`, `update_current_workspace(ctx: Ctx, *, name: str | None, public_label: str | None) -> WorkspaceOut`.
  - Routes `POST /api/v1/workspaces`, `GET /api/v1/workspaces/current`, `PATCH /api/v1/workspaces/current`; audit actions `workspace.create` (metadata `{"membership_id": ...}`) and `workspace.update` (metadata `{"fields": [...]}`).

- [ ] **Step 1: Write the failing tests**

`backend/tests/integration/test_workspaces_api.py` (new file):
```python
"""POST /workspaces, GET and PATCH /workspaces/current, and the MFA rule on switching."""

import uuid
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.workspaces import repository as workspaces_repo
from tests.auth_helpers import bearer_for_role, login_as, login_with_role, me
from tests.factories import audit_rows, create_membership, create_user
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito, FakeIssuer

pytestmark = pytest.mark.integration
BODY = {"name": "My properties", "public_label": "Private landlord"}


async def _user_only_session(
    client: AsyncClient, cognito: FakeCognito, engine: AsyncEngine, *, name: str = "Olivia Owner"
) -> dict[str, Any]:
    sub, email = f"sub-{uuid.uuid4()}", f"o-{uuid.uuid4().hex[:10]}@example.test"
    user = await create_user(engine, sub=sub, email=email, full_name=name)
    r = await login_as(client, cognito, sub=sub, email=email, name=name)
    assert r.status_code == 302, r.text
    body = await me(client)
    assert body["memberships"] == [] and body["active_membership_id"] is None
    return {"user": user, "sub": sub, "h": {"X-CSRF-Token": body["csrf_token"]}}


async def _agencies_owned_by(engine: AsyncEngine, user: uuid.UUID) -> list[tuple[Any, ...]]:
    async with engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT id, name, kind, public_label FROM agencies WHERE owner_user_id = :u "
                "ORDER BY created_at"
            ),
            {"u": user},
        )
        return [tuple(r) for r in rows]


async def test_user_only_session_creates_a_workspace(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    caller = await _user_only_session(client, cognito, migrator_engine)
    r = await client.post(
        "/api/v1/workspaces",
        headers=caller["h"],
        json={"name": "  Flats by the river ", "public_label": " Private landlord "},
    )
    assert r.status_code == 201, r.text
    body = r.json()
    workspace = body["workspace"]
    assert workspace["name"] == "Flats by the river"
    assert workspace["kind"] == "self_managed"
    assert workspace["public_label"] == "Private landlord"
    assert await _agencies_owned_by(migrator_engine, caller["user"]) == [
        (
            uuid.UUID(workspace["id"]),
            "Flats by the river",
            "self_managed",
            "Private landlord",
        )
    ]
    # The new membership is listed, but the session's active membership is unchanged.
    after = await me(client)
    assert after["active_membership_id"] is None
    assert [(m["id"], m["agency_kind"], m["role"]) for m in after["memberships"]] == [
        (body["membership_id"], "self_managed", "owner_landlord")
    ]
    rows = await audit_rows(migrator_engine, uuid.UUID(workspace["id"]), "workspace.create")
    assert [(a["outcome"], a["target_id"], a["actor_user_id"]) for a in rows] == [
        ("allowed", workspace["id"], caller["user"])
    ]
    # Ids only: no workspace name, label or person data in the audit metadata.
    assert rows[0]["metadata"] == {"membership_id": body["membership_id"]}


async def test_second_workspace_is_refused(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    caller = await _user_only_session(client, cognito, migrator_engine)
    first = await client.post("/api/v1/workspaces", headers=caller["h"], json=BODY)
    assert first.status_code == 201, first.text
    again = await client.post(
        "/api/v1/workspaces", headers=caller["h"], json={**BODY, "name": "Another"}
    )
    assert again.status_code == 409
    assert again.json()["type"] == "workspace-exists"
    assert len(await _agencies_owned_by(migrator_engine, caller["user"])) == 1


async def test_lost_race_is_refused_by_the_database(
    client: AsyncClient,
    cognito: FakeCognito,
    migrator_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two concurrent creations both pass the pre-check; the unique index refuses the second."""
    caller = await _user_only_session(client, cognito, migrator_engine)

    async def never(*_: object) -> bool:
        return False

    monkeypatch.setattr(workspaces_repo, "owns_workspace", never)
    first = await client.post("/api/v1/workspaces", headers=caller["h"], json=BODY)
    assert first.status_code == 201, first.text
    second = await client.post("/api/v1/workspaces", headers=caller["h"], json=BODY)
    assert second.status_code == 409 and second.json()["type"] == "workspace-exists"
    assert len(await _agencies_owned_by(migrator_engine, caller["user"])) == 1


@pytest.mark.parametrize(
    "body",
    [
        {"public_label": "Private landlord"},
        {"name": "My properties"},
        {"name": "   ", "public_label": "Private landlord"},
        {"name": "My properties", "public_label": ""},
        {"name": "x" * 121, "public_label": "Private landlord"},
        {"name": "My properties", "public_label": "x" * 81},
    ],
)
async def test_create_validation(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine, body: dict[str, str]
) -> None:
    caller = await _user_only_session(client, cognito, migrator_engine)
    r = await client.post("/api/v1/workspaces", headers=caller["h"], json=body)
    assert r.status_code == 422, r.text
    assert await _agencies_owned_by(migrator_engine, caller["user"]) == []


async def test_cookie_creation_needs_csrf(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    caller = await _user_only_session(client, cognito, migrator_engine)
    r = await client.post("/api/v1/workspaces", json=BODY)
    assert r.status_code == 403 and r.json()["type"] == "csrf-failed"
    assert await _agencies_owned_by(migrator_engine, caller["user"]) == []


async def test_anonymous_cannot_create(client: AsyncClient) -> None:
    assert (await client.post("/api/v1/workspaces", json=BODY)).status_code == 401


async def test_switch_to_new_workspace_needs_mfa(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    caller = await _user_only_session(client, cognito, migrator_engine)
    created = (await client.post("/api/v1/workspaces", headers=caller["h"], json=BODY)).json()
    r = await client.post(
        "/api/v1/auth/switch-membership",
        headers=caller["h"],
        json={"membership_id": created["membership_id"]},
    )
    assert r.status_code == 204
    body = await me(client)
    assert body["mfa_setup_required"] is True and body["permissions"] == []
    assert body["active_membership_id"] == created["membership_id"]
    blocked = await client.get("/api/v1/workspaces/current")
    assert blocked.status_code == 403 and blocked.json()["type"] == "mfa-setup-required"

    # After enrolling (the existing MFA flow), signing in again gives the full session.
    assert (await client.post("/api/v1/auth/mfa/setup", headers=caller["h"])).status_code == 200
    verify = await client.post(
        "/api/v1/auth/mfa/verify", headers=caller["h"], json={"code": idp.valid_code}
    )
    assert verify.json() == {"relogin_required": True}
    email = f"o-{uuid.uuid4().hex[:10]}@example.test"
    await login_as(client, cognito, sub=caller["sub"], email=email)
    body = await me(client)
    assert body["mfa_setup_required"] is False
    assert body["active_membership_id"] == created["membership_id"]
    assert "workspace.manage" in body["permissions"]


async def test_switch_with_totp_gives_full_session(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    caller = await _user_only_session(client, cognito, migrator_engine)
    idp.totp_subs.add(caller["sub"])
    created = (await client.post("/api/v1/workspaces", headers=caller["h"], json=BODY)).json()
    r = await client.post(
        "/api/v1/auth/switch-membership",
        headers=caller["h"],
        json={"membership_id": created["membership_id"]},
    )
    assert r.status_code == 204
    body = await me(client)
    assert body["mfa_setup_required"] is False
    assert "properties.manage" in body["permissions"]
    current = await client.get("/api/v1/workspaces/current")
    assert current.status_code == 200 and current.json() == created["workspace"]


async def test_switch_fails_closed_when_totp_status_is_unknown(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    caller = await _user_only_session(client, cognito, migrator_engine)
    created = (await client.post("/api/v1/workspaces", headers=caller["h"], json=BODY)).json()

    async def broken(_: str) -> bool:
        raise RuntimeError("provider down")

    monkeypatch.setattr(idp, "totp_enabled", broken)
    r = await client.post(
        "/api/v1/auth/switch-membership",
        headers=caller["h"],
        json={"membership_id": created["membership_id"]},
    )
    assert r.status_code == 503
    assert (await me(client))["active_membership_id"] is None


async def test_bearer_creates_and_then_needs_totp(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    sub = f"sub-{uuid.uuid4()}"
    await create_user(migrator_engine, sub=sub)
    auth = {"Authorization": f"Bearer {issuer.access_token(sub)}"}
    r = await client.post("/api/v1/workspaces", headers=auth, json=BODY)
    assert r.status_code == 201, r.text
    scoped = {**auth, "X-Membership-Id": r.json()["membership_id"]}
    blocked = await client.get("/api/v1/workspaces/current", headers=scoped)
    assert blocked.status_code == 403 and blocked.json()["type"] == "mfa-setup-required"
    # Once the user holds an elevated membership, user-only routes need TOTP too.
    again = await client.post("/api/v1/workspaces", headers=auth, json=BODY)
    assert again.status_code == 403 and again.json()["type"] == "mfa-setup-required"
    idp.totp_subs.add(sub)
    assert (await client.get("/api/v1/workspaces/current", headers=scoped)).status_code == 200


async def test_member_of_an_agency_can_also_create_a_workspace(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    landlord = await login_with_role(client, cognito, idp, migrator_engine, "landlord")
    h = {"X-CSRF-Token": landlord["csrf"]}
    r = await client.post("/api/v1/workspaces", headers=h, json=BODY)
    assert r.status_code == 201, r.text
    body = await me(client)
    assert body["active_membership_id"] == str(landlord["membership"])
    assert {m["agency_kind"] for m in body["memberships"]} == {"agency", "self_managed"}


async def test_get_current_for_agency_and_without_membership(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    admin = await login_with_role(client, cognito, idp, migrator_engine, "agency_admin")
    r = await client.get("/api/v1/workspaces/current")
    assert r.status_code == 200
    assert r.json()["id"] == str(admin["agency"]) and r.json()["kind"] == "agency"
    assert r.json()["public_label"] == r.json()["name"]
    client.cookies.clear()
    await _user_only_session(client, cognito, migrator_engine)
    r = await client.get("/api/v1/workspaces/current")
    assert r.status_code == 403 and r.json()["type"] == "forbidden"


async def test_owner_updates_name_and_label(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    owner = await login_with_role(client, cognito, idp, migrator_engine, "owner_landlord")
    h = {"X-CSRF-Token": owner["csrf"]}
    r = await client.patch(
        "/api/v1/workspaces/current", headers=h, json={"public_label": " J. Smith Lettings "}
    )
    assert r.status_code == 200, r.text
    assert r.json() == {
        "id": str(owner["agency"]),
        "name": "My properties",
        "kind": "self_managed",
        "public_label": "J. Smith Lettings",
    }
    r = await client.patch("/api/v1/workspaces/current", headers=h, json={"name": "Flats"})
    assert r.json()["name"] == "Flats" and r.json()["public_label"] == "J. Smith Lettings"
    rows = await audit_rows(migrator_engine, owner["agency"], "workspace.update")
    assert [(a["outcome"], a["metadata"]) for a in rows] == [
        ("allowed", {"fields": ["public_label"]}),
        ("allowed", {"fields": ["name"]}),
    ]


@pytest.mark.parametrize(
    "body",
    [{}, {"name": None}, {"name": ""}, {"public_label": "  "}, {"public_label": "x" * 81}],
)
async def test_update_validation(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    body: dict[str, Any],
) -> None:
    owner = await login_with_role(client, cognito, idp, migrator_engine, "owner_landlord")
    r = await client.patch(
        "/api/v1/workspaces/current", headers={"X-CSRF-Token": owner["csrf"]}, json=body
    )
    assert r.status_code == 422, r.text


@pytest.mark.parametrize("role", ["agency_admin", "agency_staff", "landlord"])
async def test_update_needs_workspace_manage(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    role: str,
) -> None:
    caller = await login_with_role(client, cognito, idp, migrator_engine, role)
    r = await client.patch(
        "/api/v1/workspaces/current",
        headers={"X-CSRF-Token": caller["csrf"]},
        json={"name": "Renamed"},
    )
    assert r.status_code == 403 and r.json()["type"] == "forbidden"
    rows = await audit_rows(migrator_engine, caller["agency"], "permission.workspace.manage")
    assert [a["outcome"] for a in rows] == ["denied"]
    async with migrator_engine.connect() as conn:
        name = (
            await conn.execute(
                text("SELECT name FROM agencies WHERE id = :a"), {"a": caller["agency"]}
            )
        ).scalar_one()
    assert name != "Renamed"


async def test_co_owner_in_a_workspace_cannot_update_it(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    owner = await bearer_for_role(issuer, idp, migrator_engine, "owner_landlord")
    co_owner = await create_user(migrator_engine, sub=f"sub-{uuid.uuid4()}")
    await create_membership(migrator_engine, owner["agency"], co_owner, "landlord")
    caller = await bearer_for_role(
        issuer, idp, migrator_engine, "landlord", owner["agency"], co_owner
    )
    r = await client.patch(
        "/api/v1/workspaces/current", headers=caller["headers"], json={"name": "Mine now"}
    )
    assert r.status_code == 403
    current = await client.get("/api/v1/workspaces/current", headers=caller["headers"])
    assert current.json()["name"] == "My properties"
```

`backend/tests/isolation/test_isolation_matrix.py` (apply this change):
```diff
diff --git a/backend/tests/isolation/test_isolation_matrix.py b/backend/tests/isolation/test_isolation_matrix.py
index a7c7a5c..0f9914f 100644
--- a/backend/tests/isolation/test_isolation_matrix.py
+++ b/backend/tests/isolation/test_isolation_matrix.py
@@ -500,6 +500,11 @@ NOT_AGENCY_RECORD_ROUTES = {
     # by design; both are tested in their own task files.
     ("GET", "/api/v1/public/listings/{}"),
     ("POST", "/api/v1/apply/{}"),
+    # Workspaces: creation makes the caller's own new workspace; "current" reads and edits
+    # only the active membership's agency. Tested in test_workspaces_api.py.
+    ("POST", "/api/v1/workspaces"),
+    ("GET", "/api/v1/workspaces/current"),
+    ("PATCH", "/api/v1/workspaces/current"),
 }
 NON_API_ROUTES = {"/api/health/live", "/api/health/ready"}
 # The lettings permissions each role must hold (spec section 3), as literals.
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest -q tests/integration/test_workspaces_api.py`
Expected: FAIL at collection with `ModuleNotFoundError: No module named 'app.workspaces'`. (Once the module exists but before Step 4, the route tests fail with 404 and the switch tests with `mfa_setup_required` false.)

- [ ] **Step 3: Write the module**

`backend/app/workspaces/__init__.py`: an empty file.

`backend/app/workspaces/schemas.py` (new file):
```python
from typing import Annotated, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, StringConstraints, model_validator

from app.access.schemas import AgencyKind

WorkspaceName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)
]
PublicLabel = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]


class WorkspaceIn(BaseModel):
    """Both fields are required: the defaults ("My properties", "Private landlord") are
    filled in by the app's form, never by the server."""

    name: WorkspaceName
    public_label: PublicLabel


class WorkspaceUpdate(BaseModel):
    """Only the fields sent are changed; at least one, and neither may be null."""

    model_config = ConfigDict(extra="forbid")
    name: WorkspaceName | None = None
    public_label: PublicLabel | None = None

    @model_validator(mode="after")
    def _at_least_one(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("Send a name or a public label")
        nulled = [f for f in self.model_fields_set if getattr(self, f) is None]
        if nulled:
            raise ValueError(f"These fields cannot be empty: {', '.join(sorted(nulled))}")
        return self


class WorkspaceOut(BaseModel):
    id: UUID
    name: str
    kind: AgencyKind
    public_label: str


class WorkspaceCreatedOut(BaseModel):
    workspace: WorkspaceOut
    membership_id: UUID
```

`backend/app/workspaces/repository.py` (new file):
```python
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import exists, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.access.models import Agency


@dataclass(frozen=True)
class WorkspaceRow:
    id: UUID
    name: str
    kind: str
    public_label: str


async def owns_workspace(db: AsyncSession, user_id: UUID) -> bool:
    """Under the user scope the caller sees the agencies they hold a membership in, which
    always includes their own workspace (its owner membership is never deleted)."""
    stmt = select(exists().where(Agency.kind == "self_managed", Agency.owner_user_id == user_id))
    return bool((await db.execute(stmt)).scalar_one())


async def create_self_managed(
    db: AsyncSession, *, owner_user_id: UUID, name: str, public_label: str
) -> tuple[UUID, UUID]:
    """(agency_id, membership_id). Needs the transaction scoped to `owner_user_id`. Raises
    IntegrityError (unique_violation) if the owner already has a workspace."""
    row = (
        await db.execute(
            text("SELECT agency_id, membership_id FROM create_self_managed_workspace(:o, :n, :l)"),
            {"o": owner_user_id, "n": name, "l": public_label},
        )
    ).one()
    return row[0], row[1]


async def get_workspace(db: AsyncSession, agency_id: UUID) -> WorkspaceRow | None:
    stmt = select(Agency.id, Agency.name, Agency.kind, Agency.public_label).where(
        Agency.id == agency_id
    )
    row = (await db.execute(stmt)).one_or_none()
    return WorkspaceRow(*row) if row else None


async def update_workspace(db: AsyncSession, agency_id: UUID, values: dict[str, Any]) -> None:
    """Row-level security lets app_user update only the name and public label of the
    self-managed workspace it is scoped to."""
    await db.execute(update(Agency).where(Agency.id == agency_id).values(**values))
```

`backend/app/workspaces/service.py` (new file):
```python
"""Workspaces: a self-managed workspace is an `agencies` row of kind `self_managed` that its
owner manages with the `owner_landlord` role (spec section 4.1)."""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.access.service import audit
from app.auth.deps import Ctx, UserCtx
from app.core.db import set_db_scope
from app.core.errors import Conflict, NotFound
from app.workspaces import repository as repo
from app.workspaces.schemas import WorkspaceOut

UNIQUE_VIOLATION = "23505"


class WorkspaceExists(Conflict):
    type_ = "workspace-exists"
    title = "You already have your own workspace"


@dataclass(frozen=True)
class WorkspaceCreated:
    workspace: WorkspaceOut
    membership_id: UUID


async def _workspace(db: AsyncSession, agency_id: UUID) -> WorkspaceOut:
    row = await repo.get_workspace(db, agency_id)
    if row is None:  # pragma: no cover - the caller's own scoped agency is always visible
        raise NotFound("workspace not found")
    return WorkspaceOut(id=row.id, name=row.name, kind=row.kind, public_label=row.public_label)


async def create_workspace(ctx: UserCtx, *, name: str, public_label: str) -> WorkspaceCreated:
    """Create the caller's self-managed workspace and active `owner_landlord` membership.
    Does not change the session's active membership (the app switches to it next)."""
    if await repo.owns_workspace(ctx.db, ctx.user_id):
        raise WorkspaceExists("You already have your own workspace")
    try:
        async with ctx.db.begin_nested():
            agency_id, membership_id = await repo.create_self_managed(
                ctx.db, owner_user_id=ctx.user_id, name=name, public_label=public_label
            )
    except IntegrityError as exc:  # lost a race with a concurrent creation
        if getattr(exc.orig, "sqlstate", None) != UNIQUE_VIOLATION:
            raise
        raise WorkspaceExists("You already have your own workspace") from exc
    await set_db_scope(ctx.db, agency_id=agency_id, user_id=ctx.user_id)
    await audit(
        ctx.db,
        agency_id=agency_id,
        actor_user_id=ctx.user_id,
        action="workspace.create",
        outcome="allowed",
        target_type="agency",
        target_id=str(agency_id),
        metadata={"membership_id": str(membership_id)},
    )
    return WorkspaceCreated(await _workspace(ctx.db, agency_id), membership_id)


async def get_current_workspace(ctx: Ctx) -> WorkspaceOut:
    return await _workspace(ctx.db, ctx.agency_id)


async def update_current_workspace(
    ctx: Ctx, *, name: str | None, public_label: str | None
) -> WorkspaceOut:
    """`WorkspaceUpdate` guarantees at least one non-null field."""
    values = {k: v for k, v in (("name", name), ("public_label", public_label)) if v is not None}
    await repo.update_workspace(ctx.db, ctx.agency_id, values)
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
    return await _workspace(ctx.db, ctx.agency_id)
```

`backend/app/workspaces/router.py` (new file):
```python
from fastapi import APIRouter, Depends

from app.auth.deps import Ctx, UserCtx, get_ctx, require, require_user
from app.core.ratelimit import rate_limit
from app.workspaces import service
from app.workspaces.schemas import WorkspaceCreatedOut, WorkspaceIn, WorkspaceOut, WorkspaceUpdate

router = APIRouter(prefix="/api/v1/workspaces", tags=["workspaces"])


@router.post(
    "",
    response_model=WorkspaceCreatedOut,
    status_code=201,
    dependencies=[Depends(rate_limit("auth", "rate_limit_auth_per_minute"))],
)
async def create_workspace(
    body: WorkspaceIn, ctx: UserCtx = Depends(require_user)
) -> WorkspaceCreatedOut:
    created = await service.create_workspace(ctx, name=body.name, public_label=body.public_label)
    await ctx.db.commit()
    return WorkspaceCreatedOut(workspace=created.workspace, membership_id=created.membership_id)


@router.get("/current", response_model=WorkspaceOut)
async def get_current_workspace(ctx: Ctx = Depends(get_ctx)) -> WorkspaceOut:
    return await service.get_current_workspace(ctx)


@router.patch("/current", response_model=WorkspaceOut)
async def update_current_workspace(
    body: WorkspaceUpdate, ctx: Ctx = Depends(require("workspace.manage"))
) -> WorkspaceOut:
    out = await service.update_current_workspace(
        ctx, name=body.name, public_label=body.public_label
    )
    await ctx.db.commit()
    return out
```

- [ ] **Step 4: Register the router and enforce MFA on switch**

`backend/app/main.py` (apply this change):
```diff
diff --git a/backend/app/main.py b/backend/app/main.py
index 6a73cff..4db23f0 100644
--- a/backend/app/main.py
+++ b/backend/app/main.py
@@ -31,6 +31,7 @@ from app.properties.resolver import PropertyResolver
 from app.properties.router import router as properties_router
 from app.tenancies.resolver import TenancyResolver
 from app.tenancies.router import router as tenancies_router
+from app.workspaces.router import router as workspaces_router
 
 AUTH_PATH_PREFIX = "/api/v1/auth"
 
@@ -99,6 +100,7 @@ def create_app(
     app.include_router(health_router)
     app.include_router(auth_router)
     app.include_router(access_router)
+    app.include_router(workspaces_router)
     # One block per module: include its router(s) and register its per-record resolver.
     app.include_router(properties_router)
     register_resolver("property", PropertyResolver())
```

`backend/app/auth/router.py` (apply this change):
```diff
diff --git a/backend/app/auth/router.py b/backend/app/auth/router.py
index 3f92b4d..7f41382 100644
--- a/backend/app/auth/router.py
+++ b/backend/app/auth/router.py
@@ -13,7 +13,7 @@ from sqlalchemy.ext.asyncio import AsyncSession
 
 from app.access import repository as repo
 from app.access.models import MembershipStatus
-from app.access.service import audit, load_active_membership
+from app.access.service import ELEVATED_ROLES, audit, load_active_membership
 from app.auth.deps import AuthState, current_auth, get_store
 from app.auth.oidc import InvalidToken, OidcClient, OidcError, new_pkce
 from app.auth.schemas import (
@@ -264,9 +264,21 @@ async def dismiss_notices(
     return Response(status_code=204)
 
 
+async def _totp_enabled(request: Request, access_token: str) -> bool:
+    try:
+        enabled: bool = await request.app.state.idp.totp_enabled(access_token)
+    except Exception as exc:  # fail closed; never surface provider text
+        log.warning(
+            "totp status lookup failed", extra={"fields": {"error_type": type(exc).__name__}}
+        )
+        raise ServiceUnavailable("could not verify two-factor status; try again") from exc
+    return enabled
+
+
 @router.post("/switch-membership", status_code=204, response_class=Response)
 async def switch_membership(
     body: SwitchMembershipIn,
+    request: Request,
     auth: AuthState = Depends(current_auth),
     store: SessionStore = Depends(get_store),
     db: AsyncSession = Depends(get_db),
@@ -288,6 +300,10 @@ async def switch_membership(
         )
         await db.commit()
         raise Forbidden("membership is not available")
+    # A membership gained after sign-in (e.g. a new workspace) is held to the login MFA rule:
+    # an elevated role without TOTP gets the restricted "set up MFA" session.
+    if active.role_key in ELEVATED_ROLES and not auth.session.mfa_setup_only:
+        auth.session.mfa_setup_only = not await _totp_enabled(request, auth.access_token)
     auth.session.active_membership_id = str(active.membership_id)
     await store.save(auth.session_id, auth.session)
     await set_db_scope(db, agency_id=active.agency_id)
```

`backend/app/auth/deps.py` (apply this change):
```diff
diff --git a/backend/app/auth/deps.py b/backend/app/auth/deps.py
index 05cde6d..5fd2dc3 100644
--- a/backend/app/auth/deps.py
+++ b/backend/app/auth/deps.py
@@ -234,8 +234,9 @@ async def require_user(
     """Any valid session or bearer token, with or without a membership.
 
     A user-only session can reach exactly: `/auth/me`, `/auth/logout`, `/auth/switch-membership`,
-    `/auth/me/notices/dismiss`, `/auth/mfa/setup` and `/auth/mfa/verify` (own account only), and
-    `/apply/{slug}` and `GET /check-types` (global data, no personal data); every agency route
+    `/auth/me/notices/dismiss`, `/auth/mfa/setup` and `/auth/mfa/verify` (own account only),
+    `POST /workspaces` (creates the caller's own workspace), and `/apply/{slug}` and
+    `GET /check-types` (global data, no personal data); every agency route
     uses `require(...)`. The DB scope carries the user
     only, so row-level security hides all agency-owned rows until the route sets an agency.
     """
```

- [ ] **Step 5: Run the tests to verify they pass**

Run: `uv run pytest -q tests/integration/test_workspaces_api.py tests/integration/test_auth_routes.py tests/integration/test_user_sessions.py tests/isolation`
Expected: PASS.

Run: `uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest -q`
Expected: all checks pass and the whole suite passes.

- [ ] **Step 6: Commit**

```bash
git add backend/app/workspaces backend/app/main.py backend/app/auth backend/tests/integration/test_workspaces_api.py backend/tests/isolation/test_isolation_matrix.py
git commit -m "feat(workspaces): create, read and edit self-managed workspaces; MFA on switch"
```

---

### Task S-B3: Property access transparency endpoint

**Depends on:** S-B1 (wave 2).

**Files:**
- Modify: `backend/app/properties/schemas.py`, `backend/app/properties/repository.py`, `backend/app/properties/service.py`, `backend/app/properties/router.py`
- Test (create): `backend/tests/integration/test_property_access_api.py`
- Test (modify): `backend/tests/isolation/test_isolation_matrix.py` (the route joins `RECORD_ENDPOINTS`; the own-agency positive control calls it as the property's landlord)

**Interfaces:**
- Consumes: `Ctx.agency_kind`, `Ctx.agency_name`, `PropertyLandlord`, `Membership`, `Role`, `Permission`, `role_permissions`, `display_name`, the property service's `_audit`; test helpers from S-B1.
- Produces:
  - `app.properties.schemas`: `AccessRole = Literal["agency_admin", "agency_staff"]`, `PropertyAccessMemberOut(full_name, role)`, `PropertyAccessOut(agency_name, managed_since: date, members)`.
  - `app.properties.repository`: `AGENCY_WIDE_PERMISSION = "properties.manage"`, `AccessMemberRow(full_name, erased, role_key)`, `landlord_since(db, property_id, user_id) -> datetime | None`, `list_access_members(db, agency_id) -> list[AccessMemberRow]`.
  - `app.properties.service.property_access(ctx: Ctx, property_id: UUID) -> PropertyAccessOut`; route `GET /api/v1/properties/{property_id}/access` (`properties.view`); audit `property.access_view` (no metadata).

- [ ] **Step 1: Write the failing tests**

`backend/tests/integration/test_property_access_api.py` (new file):
```python
"""GET /properties/{id}/access: who can access a property, for its landlords in an agency."""

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import bearer_for_role, login_as, me
from tests.factories import (
    audit_rows,
    create_agency,
    create_landlord_link,
    create_membership,
    create_property,
    create_self_managed_workspace,
    create_user,
)
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito, FakeIssuer

pytestmark = pytest.mark.integration


async def _member(
    engine: AsyncEngine, agency: uuid.UUID, role: str, name: str, **kw: Any
) -> uuid.UUID:
    user = await create_user(
        engine,
        sub=f"sub-{uuid.uuid4()}",
        email=f"{role}-{uuid.uuid4().hex[:8]}@example.test",
        full_name=name,
    )
    await create_membership(engine, agency, user, role, **kw)
    return user


@pytest.fixture
async def world(migrator_engine: AsyncEngine) -> dict[str, Any]:
    agency = await create_agency(migrator_engine, "Riverside Lettings")
    await _member(migrator_engine, agency, "agency_staff", "Sam Staff")
    await _member(migrator_engine, agency, "agency_admin", "Ada Admin")
    await _member(migrator_engine, agency, "agency_staff", "Pat Pending", status="pending")
    await _member(migrator_engine, agency, "agency_staff", "Rex Removed", status="removed")
    await _member(migrator_engine, agency, "tenant", "Tia Tenant")
    prop = await create_property(migrator_engine, agency)
    landlord = await _member(migrator_engine, agency, "landlord", "Lorna Landlord")
    await create_landlord_link(migrator_engine, agency, prop, landlord)
    other_landlord = await _member(migrator_engine, agency, "landlord", "Owen Other")
    return {
        "agency": agency,
        "property": prop,
        "landlord": landlord,
        "other_landlord": other_landlord,
    }


async def _headers(
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    engine: AsyncEngine,
    role: str,
    agency: uuid.UUID,
    user: uuid.UUID | None = None,
) -> dict[str, str]:
    caller = await bearer_for_role(issuer, idp, engine, role, agency, user)
    headers: dict[str, str] = caller["headers"]
    return headers


async def test_landlord_sees_agency_and_members_without_emails(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    world: dict[str, Any],
) -> None:
    h = await _headers(issuer, idp, migrator_engine, "landlord", world["agency"], world["landlord"])
    r = await client.get(f"/api/v1/properties/{world['property']}/access", headers=h)
    assert r.status_code == 200, r.text
    assert r.json() == {
        "agency_name": "Riverside Lettings",
        "managed_since": datetime.now(UTC).date().isoformat(),
        "members": [
            {"full_name": "Ada Admin", "role": "agency_admin"},
            {"full_name": "Sam Staff", "role": "agency_staff"},
        ],
    }
    assert "@" not in r.text
    rows = await audit_rows(migrator_engine, world["agency"], "property.access_view")
    assert [(a["outcome"], a["target_id"], a["metadata"]) for a in rows] == [
        ("allowed", str(world["property"]), {})
    ]


async def test_managed_since_is_when_the_caller_became_a_landlord(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    world: dict[str, Any],
) -> None:
    async with migrator_engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE property_landlords SET created_at = '2025-03-04T23:30:00+00' "
                "WHERE property_id = :p AND user_id = :u"
            ),
            {"p": world["property"], "u": world["landlord"]},
        )
    h = await _headers(issuer, idp, migrator_engine, "landlord", world["agency"], world["landlord"])
    r = await client.get(f"/api/v1/properties/{world['property']}/access", headers=h)
    assert r.json()["managed_since"] == "2025-03-04"


async def test_cookie_session_landlord(
    client: AsyncClient,
    cognito: FakeCognito,
    migrator_engine: AsyncEngine,
    world: dict[str, Any],
) -> None:
    async with migrator_engine.connect() as conn:
        sub = (
            await conn.execute(
                text("SELECT cognito_sub FROM users WHERE id = :u"), {"u": world["landlord"]}
            )
        ).scalar_one()
    await login_as(client, cognito, sub=sub, email=f"l-{uuid.uuid4().hex[:8]}@example.test")
    await me(client)
    r = await client.get(f"/api/v1/properties/{world['property']}/access")
    assert r.status_code == 200 and len(r.json()["members"]) == 2


@pytest.mark.parametrize("role", ["agency_admin", "agency_staff"])
async def test_staff_get_not_found(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    world: dict[str, Any],
    role: str,
) -> None:
    h = await _headers(issuer, idp, migrator_engine, role, world["agency"])
    r = await client.get(f"/api/v1/properties/{world['property']}/access", headers=h)
    assert r.status_code == 404 and r.json()["type"] == "not-found"
    assert await audit_rows(migrator_engine, world["agency"], "property.access_view") == []


async def test_other_landlord_unknown_and_other_agency_get_not_found(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    world: dict[str, Any],
) -> None:
    other = await _headers(
        issuer, idp, migrator_engine, "landlord", world["agency"], world["other_landlord"]
    )
    own = await _headers(
        issuer, idp, migrator_engine, "landlord", world["agency"], world["landlord"]
    )
    agency_b = await create_agency(migrator_engine)
    prop_b = await create_property(migrator_engine, agency_b)
    landlord_b = await _member(migrator_engine, agency_b, "landlord", "Bea B")
    await create_landlord_link(migrator_engine, agency_b, prop_b, landlord_b)
    for h, prop in [
        (other, world["property"]),
        (own, uuid.uuid4()),
        (own, prop_b),
    ]:
        r = await client.get(f"/api/v1/properties/{prop}/access", headers=h)
        assert r.status_code == 404, (prop, r.text)


async def test_tenant_has_no_properties_view(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    world: dict[str, Any],
) -> None:
    h = await _headers(issuer, idp, migrator_engine, "tenant", world["agency"])
    r = await client.get(f"/api/v1/properties/{world['property']}/access", headers=h)
    assert r.status_code == 403


async def test_not_found_in_a_self_managed_workspace(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    owner = await create_user(migrator_engine, sub=f"sub-{uuid.uuid4()}")
    workspace, _ = await create_self_managed_workspace(migrator_engine, owner)
    prop = await create_property(migrator_engine, workspace)
    await create_landlord_link(migrator_engine, workspace, prop, owner)
    co_owner = await _member(migrator_engine, workspace, "landlord", "Cody Co")
    await create_landlord_link(migrator_engine, workspace, prop, co_owner, is_primary=False)
    for role, user in [("owner_landlord", None), ("landlord", co_owner)]:
        h = await _headers(issuer, idp, migrator_engine, role, workspace, user)
        r = await client.get(f"/api/v1/properties/{prop}/access", headers=h)
        assert r.status_code == 404, (role, r.text)
```

`backend/tests/isolation/test_isolation_matrix.py` (apply this change):
```diff
diff --git a/backend/tests/isolation/test_isolation_matrix.py b/backend/tests/isolation/test_isolation_matrix.py
index 0f9914f..0746c16 100644
--- a/backend/tests/isolation/test_isolation_matrix.py
+++ b/backend/tests/isolation/test_isolation_matrix.py
@@ -348,6 +348,7 @@ async def _lettings_world(
 # (method, path template, json body, permission checked by the route)
 RECORD_ENDPOINTS: list[tuple[str, str, Any, str]] = [
     ("GET", "/api/v1/properties/{property}", None, "properties.view"),
+    ("GET", "/api/v1/properties/{property}/access", None, "properties.view"),
     ("PATCH", "/api/v1/properties/{property}", {"bedrooms": 3}, "properties.manage"),
     ("POST", "/api/v1/properties/{property}/archive", None, "properties.manage"),
     (
@@ -446,6 +447,9 @@ RECORD_ENDPOINTS: list[tuple[str, str, Any, str]] = [
     ),
 ]
 
+# Record routes answered only for a landlord of the property (agency roles get 404 too).
+LANDLORD_ONLY_ROUTES = {"/api/v1/properties/{property}/access"}
+
 # Collection routes: lists are checked by the list tests, creation by the creation test.
 LIST_ENDPOINTS: list[tuple[str, str, str]] = [
     ("/api/v1/properties", "properties.view", "property_id"),
@@ -763,14 +767,18 @@ async def test_matrix_requests_work_in_the_callers_own_agency(
     admin_permissions = await _role_permissions(migrator_engine, "agency_admin")
     for method, path, body, permission in RECORD_ENDPOINTS:
         world = await _lettings_world(migrator_engine, agency)
-        if permission in admin_permissions:
+        if permission in admin_permissions and path not in LANDLORD_ONLY_ROUTES:
             h = await _caller(
                 mode, "agency_admin", client, cognito, idp, issuer, migrator_engine, agency
             )
-        else:  # only the record's own landlord or applicant holds this permission
-            role = {"properties.set_approval": "landlord", "applications.apply": "applicant"}[
-                permission
-            ]
+        else:  # only the record's own landlord or applicant may use this route
+            role = (
+                "landlord"
+                if path in LANDLORD_ONLY_ROUTES
+                else {"properties.set_approval": "landlord", "applications.apply": "applicant"}[
+                    permission
+                ]
+            )
             h = await _as_user(
                 mode, client, cognito, idp, issuer, migrator_engine, role, agency, world[role]
             )
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest -q tests/integration/test_property_access_api.py`
Expected: FAIL (4 failed, 4 passed): the landlord tests get 404 because the route does not exist yet, and the tenant test expects 403 but gets 404. The 404-only tests pass already and must keep passing.

- [ ] **Step 3: Implement the endpoint**

`backend/app/properties/schemas.py` (apply this change):
```diff
diff --git a/backend/app/properties/schemas.py b/backend/app/properties/schemas.py
index 840f983..39c8c88 100644
--- a/backend/app/properties/schemas.py
+++ b/backend/app/properties/schemas.py
@@ -13,6 +13,7 @@ Occupancy = Literal["occupied", "vacant"]
 TenancyStatus = Literal["draft", "active", "ended"]
 RentFrequency = Literal["monthly", "weekly"]
 MembershipStatusOut = Literal["pending", "active", "removed"]
+AccessRole = Literal["agency_admin", "agency_staff"]
 
 # Outward code, space, inward code; the same rule is a CHECK constraint on properties.postcode.
 POSTCODE_PATTERN = re.compile(r"[A-Z]{1,2}[0-9][A-Z0-9]? [0-9][A-Z]{2}")
@@ -173,3 +174,17 @@ class PropertyOut(BaseModel):
     landlords: list[LandlordOut]
     can_manage: bool
     can_set_approval: bool
+
+
+class PropertyAccessMemberOut(BaseModel):
+    """An agency member who can access every property of the agency. Never an email."""
+
+    full_name: str
+    role: AccessRole
+
+
+class PropertyAccessOut(BaseModel):
+    agency_name: str
+    # When the caller became a landlord of this property.
+    managed_since: date
+    members: list[PropertyAccessMemberOut]
```

`backend/app/properties/repository.py` (apply this change):
```diff
diff --git a/backend/app/properties/repository.py b/backend/app/properties/repository.py
index 6681d2f..adbedce 100644
--- a/backend/app/properties/repository.py
+++ b/backend/app/properties/repository.py
@@ -22,7 +22,7 @@ from sqlalchemy import (
 from sqlalchemy.dialects.postgresql import insert as pg_insert
 from sqlalchemy.ext.asyncio import AsyncSession
 
-from app.access.models import Membership, Role, User
+from app.access.models import Membership, Permission, Role, User, role_permissions
 from app.core.display import ERASED_PERSON
 from app.properties.models import Property, PropertyLandlord
 from app.tenancies.models import Tenancy, TenancyTenant
@@ -106,6 +106,13 @@ class TenancySummaryRow:
     lead_tenant_name: str | None
 
 
+@dataclass(frozen=True)
+class AccessMemberRow:
+    full_name: str
+    erased: bool
+    role_key: str
+
+
 @dataclass(frozen=True)
 class LandlordRow:
     user_id: UUID
@@ -405,3 +412,37 @@ async def promote_earliest_landlord(db: AsyncSession, property_id: UUID) -> None
         .where(PropertyLandlord.property_id == property_id, PropertyLandlord.user_id == earliest)
         .values(is_primary=True)
     )
+
+
+# Holders of this permission can reach every property of the agency (the property resolver).
+AGENCY_WIDE_PERMISSION = "properties.manage"
+
+
+async def landlord_since(db: AsyncSession, property_id: UUID, user_id: UUID) -> datetime | None:
+    """When the user became a landlord of the property, or None if they are not one."""
+    stmt = select(PropertyLandlord.created_at).where(
+        PropertyLandlord.property_id == property_id, PropertyLandlord.user_id == user_id
+    )
+    since: datetime | None = (await db.execute(stmt)).scalar_one_or_none()
+    return since
+
+
+async def list_access_members(db: AsyncSession, agency_id: UUID) -> list[AccessMemberRow]:
+    """Active members of the agency whose role reaches every property, admins first."""
+    stmt = (
+        select(User.full_name, User.erased_at.is_not(None), Role.key)
+        .select_from(Membership)
+        .join(User, User.id == Membership.user_id)
+        .join(Role, Role.id == Membership.role_id)
+        .where(
+            Membership.agency_id == agency_id,
+            Membership.status == "active",
+            exists().where(
+                role_permissions.c.role_id == Membership.role_id,
+                role_permissions.c.permission_id == Permission.id,
+                Permission.key == AGENCY_WIDE_PERMISSION,
+            ),
+        )
+        .order_by(Role.id, User.full_name, User.id)
+    )
+    return [AccessMemberRow(*r) for r in await db.execute(stmt)]
```

`backend/app/properties/service.py` (apply this change):
```diff
diff --git a/backend/app/properties/service.py b/backend/app/properties/service.py
index c631959..5e4583c 100644
--- a/backend/app/properties/service.py
+++ b/backend/app/properties/service.py
@@ -16,6 +16,8 @@ from app.properties.repository import PropertyRow, occupancy_expr
 from app.properties.schemas import (
     LandlordAddIn,
     LandlordOut,
+    PropertyAccessMemberOut,
+    PropertyAccessOut,
     PropertyIn,
     PropertyListItem,
     PropertyOut,
@@ -278,3 +280,27 @@ async def list_properties(
         for r in rows
     ]
     return Page[PropertyListItem](items=items, next_cursor=next_cursor)
+
+
+async def property_access(ctx: Ctx, property_id: UUID) -> PropertyAccessOut:
+    """Who can access this property (spec 4.3), for a landlord of it in an agency workspace.
+    Everyone else gets 404, the same as for an unknown id: agency-wide roles, landlords of
+    other properties and every caller in a self-managed workspace."""
+    if ctx.agency_kind != "agency" or ctx.has(repo.AGENCY_WIDE_PERMISSION):
+        raise NotFound(f"{KIND} not found")
+    # The landlord link is the per-record rule here (row-level security keeps it in-agency).
+    since = await repo.landlord_since(ctx.db, property_id, ctx.user_id)
+    if since is None:
+        raise NotFound(f"{KIND} not found")
+    members = await repo.list_access_members(ctx.db, ctx.agency_id)
+    await _audit(ctx, "property.access_view", property_id)
+    return PropertyAccessOut(
+        agency_name=ctx.agency_name,
+        managed_since=since.date(),
+        members=[
+            PropertyAccessMemberOut(
+                full_name=display_name(m.full_name, erased=m.erased), role=m.role_key
+            )
+            for m in members
+        ],
+    )
```

`backend/app/properties/router.py` (apply this change):
```diff
diff --git a/backend/app/properties/router.py b/backend/app/properties/router.py
index c8aab22..f7a92da 100644
--- a/backend/app/properties/router.py
+++ b/backend/app/properties/router.py
@@ -11,6 +11,7 @@ from app.properties.schemas import (
     ApprovalAuthorityIn,
     LandlordAddIn,
     Occupancy,
+    PropertyAccessOut,
     PropertyIn,
     PropertyListItem,
     PropertyOut,
@@ -58,6 +59,15 @@ async def get_property(
     return await service.get_property_detail(ctx, property_id)
 
 
+@router.get("/{property_id}/access", response_model=PropertyAccessOut)
+async def get_property_access(
+    property_id: UUID, ctx: Ctx = Depends(require("properties.view"))
+) -> PropertyAccessOut:
+    out = await service.property_access(ctx, property_id)
+    await ctx.db.commit()  # the audit row of the view
+    return out
+
+
 @router.patch("/{property_id}", response_model=PropertyOut)
 async def update_property(
     property_id: UUID, body: PropertyUpdate, ctx: Ctx = Depends(require("properties.manage"))
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `uv run pytest -q tests/integration/test_property_access_api.py tests/isolation`
Expected: PASS.

Run: `uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest -q`
Expected: all checks pass and the whole suite passes.

- [ ] **Step 5: Commit**

```bash
git add backend/app/properties backend/tests/integration/test_property_access_api.py backend/tests/isolation/test_isolation_matrix.py
git commit -m "feat(properties): who can access this property, for landlords under an agency"
```

---

### Task S-B4: Property creation and approval authority in self-managed workspaces

**Depends on:** S-B1 (wave 2). Touches `app/properties/*` like S-B3; the diffs below were made on top of S-B3 but also apply cleanly (checked with `git apply --check`) on top of S-B1 alone, so the two can run in parallel.

**Files:**
- Modify: `backend/app/properties/schemas.py`, `backend/app/properties/repository.py`, `backend/app/properties/service.py`, `backend/app/applications/service.py`
- Test (create): `backend/tests/integration/test_self_managed_properties_api.py`

**Interfaces:**
- Consumes: `Ctx.agency_kind`, `_resolve_landlord`, `repo.add_landlord`, `decide_allowed`; test helpers from S-B1.
- Produces:
  - `PropertyIn.landlord: LandlordAddIn | None = None` (`approval_authority` keeps its default `"landlord"`).
  - `app.properties.repository.LANDLORD_ROLE_KEYS = ("landlord", "owner_landlord")`, used by `landlord_membership_status` and the `membership_status` of `LandlordOut`.
  - `app.properties.service.SELF_MANAGED_AUTHORITY` (the 422 message) and `_invalid(field, message, value) -> RequestValidationError`.
  - Behaviour: in a self-managed workspace the owner is the primary landlord of every created property, `agency` authority is a 422 on create and on `PUT .../approval-authority`, `can_set_approval` is false, and `decide_allowed` lets the owner decide as a landlord of the property.

- [ ] **Step 1: Write the failing tests**

`backend/tests/integration/test_self_managed_properties_api.py` (new file):
```python
"""Properties, approval authority and decisions in a self-managed workspace (clarification 4)."""

import uuid
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import bearer_for_role
from tests.factories import (
    audit_rows,
    create_application,
    create_landlord_link,
    create_listing,
    create_membership,
    create_property,
    create_user,
)
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration


def _body(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "address_line1": "4 Canal Walk",
        "town": "Leeds",
        "postcode": "LS1 4AB",
        "jurisdiction": "england",
        "property_type": "flat",
        "bedrooms": 1,
        "bathrooms": 1,
        "furnishing": "unfurnished",
    }
    body.update(overrides)
    return body


@pytest.fixture
async def owner(
    issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> dict[str, Any]:
    caller = await bearer_for_role(issuer, idp, migrator_engine, "owner_landlord")
    async with migrator_engine.begin() as conn:
        await conn.execute(
            text("UPDATE users SET full_name = 'Olivia Owner' WHERE id = :u"),
            {"u": caller["user"]},
        )
    return caller


async def _property_count(engine: AsyncEngine, agency: uuid.UUID) -> int:
    async with engine.connect() as conn:
        return int(
            (
                await conn.execute(
                    text("SELECT count(*) FROM properties WHERE agency_id = :a"), {"a": agency}
                )
            ).scalar_one()
        )


async def test_owner_creates_property_as_primary_landlord(
    client: AsyncClient, owner: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    # The app sends both fields explicitly (overview clarification 7).
    r = await client.post(
        "/api/v1/properties",
        headers=owner["headers"],
        json=_body(landlord=None, approval_authority="landlord"),
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["approval_authority"] == "landlord"
    assert body["can_manage"] is True and body["can_set_approval"] is False
    assert [
        (lo["user_id"], lo["full_name"], lo["is_primary"], lo["membership_status"])
        for lo in body["landlords"]
    ] == [(str(owner["user"]), "Olivia Owner", True, "active")]
    rows = await audit_rows(migrator_engine, owner["agency"])
    assert [(a["action"], a["metadata"]) for a in rows if a["action"].startswith("property.")] == [
        ("property.create", {"approval_authority": "landlord"}),
        ("property.landlord_add", {"landlord_user_id": str(owner["user"]), "invited": False}),
    ]


async def test_owner_cannot_delegate_decisions_to_an_agency(
    client: AsyncClient, owner: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    r = await client.post(
        "/api/v1/properties", headers=owner["headers"], json=_body(approval_authority="agency")
    )
    assert r.status_code == 422, r.text
    assert r.json()["type"] == "validation-error"
    assert [e["loc"] for e in r.json()["errors"]] == [["body", "approval_authority"]]
    assert await _property_count(migrator_engine, owner["agency"]) == 0
    ok = await client.post(
        "/api/v1/properties", headers=owner["headers"], json=_body(approval_authority="landlord")
    )
    assert ok.status_code == 201


async def test_owner_creates_property_with_an_invited_co_owner(
    client: AsyncClient,
    owner: dict[str, Any],
    idp: FakeIdentityProvider,
) -> None:
    invite = {"invite": {"email": "Cody@Example.com", "full_name": "Cody Co"}}
    r = await client.post(
        "/api/v1/properties", headers=owner["headers"], json=_body(landlord=invite)
    )
    assert r.status_code == 201, r.text
    assert [
        (lo["full_name"], lo["is_primary"], lo["membership_status"]) for lo in r.json()["landlords"]
    ] == [("Olivia Owner", True, "active"), ("Cody Co", False, "pending")]
    assert "cody@example.com" in idp.users


async def test_naming_the_owner_as_landlord_adds_them_once(
    client: AsyncClient, owner: dict[str, Any]
) -> None:
    r = await client.post(
        "/api/v1/properties",
        headers=owner["headers"],
        json=_body(landlord={"user_id": str(owner["user"])}),
    )
    assert r.status_code == 201, r.text
    assert [lo["user_id"] for lo in r.json()["landlords"]] == [str(owner["user"])]


async def test_agency_still_needs_a_landlord(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    staff = await bearer_for_role(issuer, idp, migrator_engine, "agency_staff")
    r = await client.post("/api/v1/properties", headers=staff["headers"], json=_body())
    assert r.status_code == 422, r.text
    assert [e["loc"] for e in r.json()["errors"]] == [["body", "landlord"]]
    # The frontend sends an explicit null in self-managed workspaces; in an
    # agency workspace an explicit null is rejected exactly like an absent field.
    r = await client.post("/api/v1/properties", headers=staff["headers"], json=_body(landlord=None))
    assert r.status_code == 422, r.text
    assert [e["loc"] for e in r.json()["errors"]] == [["body", "landlord"]]
    assert await _property_count(migrator_engine, staff["agency"]) == 0


async def test_owner_adds_a_co_owner_from_the_landlords_card(
    client: AsyncClient, owner: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    prop = (await client.post("/api/v1/properties", headers=owner["headers"], json=_body())).json()[
        "id"
    ]
    r = await client.post(
        f"/api/v1/properties/{prop}/landlords",
        headers=owner["headers"],
        json={"invite": {"email": "co@example.com", "full_name": "Cody Co"}},
    )
    assert r.status_code == 201, r.text
    async with migrator_engine.connect() as conn:
        roles = (
            await conn.execute(
                text(
                    "SELECT r.key FROM memberships m JOIN roles r ON r.id = m.role_id "
                    "JOIN users u ON u.id = m.user_id "
                    "WHERE m.agency_id = :a AND u.email = 'co@example.com'"
                ),
                {"a": owner["agency"]},
            )
        ).scalars()
        assert list(roles) == ["landlord"]


async def _workspace_property(
    engine: AsyncEngine, owner: dict[str, Any]
) -> tuple[uuid.UUID, uuid.UUID]:
    """A property with the owner (primary) and a co-owner landlord; returns both ids."""
    prop = await create_property(engine, owner["agency"])
    await create_landlord_link(engine, owner["agency"], prop, owner["user"])
    co_owner = await create_user(engine, sub=f"sub-{uuid.uuid4()}", full_name="Cody Co")
    await create_membership(engine, owner["agency"], co_owner, "landlord")
    await create_landlord_link(engine, owner["agency"], prop, co_owner, is_primary=False)
    return prop, co_owner


async def test_co_owner_cannot_set_agency_authority(
    client: AsyncClient,
    owner: dict[str, Any],
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    prop, co_owner = await _workspace_property(migrator_engine, owner)
    co = await bearer_for_role(issuer, idp, migrator_engine, "landlord", owner["agency"], co_owner)
    url = f"/api/v1/properties/{prop}/approval-authority"
    r = await client.put(url, headers=co["headers"], json={"approval_authority": "agency"})
    assert r.status_code == 422, r.text
    assert [e["loc"] for e in r.json()["errors"]] == [["body", "approval_authority"]]
    same = await client.put(url, headers=co["headers"], json={"approval_authority": "landlord"})
    assert same.status_code == 200 and same.json()["can_set_approval"] is False
    # The owner has no properties.set_approval at all.
    denied = await client.put(
        url, headers=owner["headers"], json={"approval_authority": "landlord"}
    )
    assert denied.status_code == 403
    async with migrator_engine.connect() as conn:
        authority = (
            await conn.execute(
                text("SELECT approval_authority FROM properties WHERE id = :p"), {"p": prop}
            )
        ).scalar_one()
    assert authority == "landlord"


async def _application(engine: AsyncEngine, agency: uuid.UUID, prop: uuid.UUID) -> uuid.UUID:
    listing = await create_listing(engine, agency, prop, status="published")
    lead = await create_user(engine, full_name="Amelia Grant")
    await create_membership(engine, agency, lead, "applicant")
    return await create_application(engine, agency, listing, lead)


async def test_owner_and_co_owner_decide_as_landlords(
    client: AsyncClient,
    owner: dict[str, Any],
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    prop, co_owner = await _workspace_property(migrator_engine, owner)
    first = await _application(migrator_engine, owner["agency"], prop)
    r = await client.post(
        f"/api/v1/applications/{first}/reject", headers=owner["headers"], json={"reason": "No"}
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "rejected"

    co = await bearer_for_role(issuer, idp, migrator_engine, "landlord", owner["agency"], co_owner)
    second_prop = await create_property(migrator_engine, owner["agency"])
    await create_landlord_link(migrator_engine, owner["agency"], second_prop, co_owner)
    second = await _application(migrator_engine, owner["agency"], second_prop)
    # The owner is not a landlord of the second property, so only the co-owner decides.
    denied = await client.post(
        f"/api/v1/applications/{second}/reject", headers=owner["headers"], json={"reason": "No"}
    )
    assert denied.status_code == 403
    ok = await client.post(
        f"/api/v1/applications/{second}/reject", headers=co["headers"], json={"reason": "No"}
    )
    assert ok.status_code == 200, ok.text
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest -q tests/integration/test_self_managed_properties_api.py`
Expected: FAIL (7 failed, 1 passed): every owner creation without a landlord is a 422 `["body", "landlord"]` (the field is still required), the co-owner's `agency` authority is refused only by the database trigger (an unhandled `check_violation`), and the owner's reject is a 403 (`approval_authority`). `test_agency_still_needs_a_landlord` passes already.

- [ ] **Step 3: Implement**

`backend/app/properties/schemas.py` (apply this change):
```diff
diff --git a/backend/app/properties/schemas.py b/backend/app/properties/schemas.py
index 39c8c88..29e0408 100644
--- a/backend/app/properties/schemas.py
+++ b/backend/app/properties/schemas.py
@@ -80,7 +80,9 @@ class PropertyIn(_PropertyFields):
     bathrooms: int = Field(ge=0, le=20)
     furnishing: Furnishing
     approval_authority: ApprovalAuthority = "landlord"
-    landlord: LandlordAddIn
+    # Required in an agency. In a self-managed workspace the owner is always the primary
+    # landlord, and a landlord given here is added as a co-owner.
+    landlord: LandlordAddIn | None = None
 
 
 _REQUIRED_ON_UPDATE = (
```

`backend/app/properties/repository.py` (apply this change):
```diff
diff --git a/backend/app/properties/repository.py b/backend/app/properties/repository.py
index adbedce..2c6aa2d 100644
--- a/backend/app/properties/repository.py
+++ b/backend/app/properties/repository.py
@@ -27,6 +27,10 @@ from app.core.display import ERASED_PERSON
 from app.properties.models import Property, PropertyLandlord
 from app.tenancies.models import Tenancy, TenancyTenant
 
+# Roles that make a person a landlord member: owner_landlord is the owner of a self-managed
+# workspace, who is the primary landlord of every property they create there.
+LANDLORD_ROLE_KEYS = ("landlord", "owner_landlord")
+
 # Must stay identical to the expression of the trigram index in migration 0005.
 SEARCH_TEXT = (
     func.coalesce(Property.reference, "")
@@ -291,8 +295,10 @@ def _landlord_membership_status() -> ColumnElement[str]:
         .where(
             Membership.agency_id == PropertyLandlord.agency_id,
             Membership.user_id == PropertyLandlord.user_id,
-            Role.key == "landlord",
+            Role.key.in_(LANDLORD_ROLE_KEYS),
         )
+        .order_by((Membership.status == "active").desc())
+        .limit(1)
         .scalar_subquery()
     )
 
@@ -328,8 +334,10 @@ async def landlord_membership_status(
         .where(
             Membership.agency_id == agency_id,
             Membership.user_id == user_id,
-            Role.key == "landlord",
+            Role.key.in_(LANDLORD_ROLE_KEYS),
         )
+        .order_by((Membership.status == "active").desc())
+        .limit(1)
     )
     status: str | None = (await db.execute(stmt)).scalar_one_or_none()
     return status
```

`backend/app/properties/service.py` (apply this change):
```diff
diff --git a/backend/app/properties/service.py b/backend/app/properties/service.py
index 5e4583c..11f6f8a 100644
--- a/backend/app/properties/service.py
+++ b/backend/app/properties/service.py
@@ -1,6 +1,7 @@
 from datetime import datetime
 from uuid import UUID
 
+from fastapi.exceptions import RequestValidationError
 from sqlalchemy import Select
 
 from app.access.resources import require_resource, visible_ids
@@ -55,6 +56,16 @@ async def get_property_for_update(ctx: Ctx, property_id: UUID) -> PropertyRow:
     return row
 
 
+def _invalid(field: str, message: str, value: object) -> RequestValidationError:
+    """A 422 in the same shape as a request-body validation error."""
+    return RequestValidationError(
+        [{"type": "value_error", "loc": ("body", field), "msg": message, "input": value}]
+    )
+
+
+SELF_MANAGED_AUTHORITY = "In your own workspace the landlord always decides"
+
+
 def _not_archived(row: PropertyRow) -> None:
     if row.archived_at is not None:
         raise Conflict("This property is archived")
@@ -85,26 +96,40 @@ async def _resolve_landlord(
 
 
 async def create_property(ctx: Ctx, idp: IdentityProvider, body: PropertyIn) -> UUID:
-    landlord_id, invited = await _resolve_landlord(ctx, idp, body.landlord)
+    """In an agency the given landlord is the primary one. In a self-managed workspace the
+    owner is always the primary landlord (a given landlord becomes a co-owner) and the
+    landlord always decides (clarification 4)."""
+    self_managed = ctx.agency_kind == "self_managed"
+    if self_managed and body.approval_authority != "landlord":
+        raise _invalid("approval_authority", SELF_MANAGED_AUTHORITY, body.approval_authority)
+    if body.landlord is None and not self_managed:
+        raise _invalid("landlord", "Field required", None)
+    landlords: list[tuple[UUID, bool]] = [(ctx.user_id, False)] if self_managed else []
+    if body.landlord is not None:
+        landlord = await _resolve_landlord(ctx, idp, body.landlord)
+        if landlord[0] != ctx.user_id or not self_managed:
+            landlords.append(landlord)
     property_id = await repo.insert_property(
         ctx.db, agency_id=ctx.agency_id, values=body.model_dump(exclude={"landlord"})
     )
-    await repo.add_landlord(
-        ctx.db,
-        agency_id=ctx.agency_id,
-        property_id=property_id,
-        user_id=landlord_id,
-        is_primary=True,
-        added_by=ctx.user_id,
-    )
+    for position, (landlord_id, _) in enumerate(landlords):
+        await repo.add_landlord(
+            ctx.db,
+            agency_id=ctx.agency_id,
+            property_id=property_id,
+            user_id=landlord_id,
+            is_primary=position == 0,
+            added_by=ctx.user_id,
+        )
     await _audit(ctx, "property.create", property_id, approval_authority=body.approval_authority)
-    await _audit(
-        ctx,
-        "property.landlord_add",
-        property_id,
-        landlord_user_id=str(landlord_id),
-        invited=invited,
-    )
+    for landlord_id, invited in landlords:
+        await _audit(
+            ctx,
+            "property.landlord_add",
+            property_id,
+            landlord_user_id=str(landlord_id),
+            invited=invited,
+        )
     return property_id
 
 
@@ -134,6 +159,8 @@ async def set_approval_authority(ctx: Ctx, property_id: UUID, value: str) -> Non
     row = await get_property_for_update(ctx, property_id)
     if not await repo.is_landlord_of(ctx.db, property_id, ctx.user_id):
         raise NotFound(f"{KIND} not found")
+    if ctx.agency_kind == "self_managed" and value != "landlord":
+        raise _invalid("approval_authority", SELF_MANAGED_AUTHORITY, value)
     _not_archived(row)
     if row.approval_authority == value:
         return
@@ -229,7 +256,10 @@ async def get_property_detail(ctx: Ctx, property_id: UUID) -> PropertyOut:
         current_tenancy=TenancySummary(**current.__dict__) if current else None,
         landlords=[_landlord_out(ctx, landlord) for landlord in landlords],
         can_manage=ctx.has("properties.manage"),
-        can_set_approval=ctx.has("properties.set_approval") and is_landlord,
+        # Never in a self-managed workspace: the landlord always decides there.
+        can_set_approval=ctx.has("properties.set_approval")
+        and is_landlord
+        and ctx.agency_kind == "agency",
     )
 
 
```

`backend/app/applications/service.py` (apply this change):
```diff
diff --git a/backend/app/applications/service.py b/backend/app/applications/service.py
index 0ac4f57..5a1e6dc 100644
--- a/backend/app/applications/service.py
+++ b/backend/app/applications/service.py
@@ -52,10 +52,12 @@ class Viewer:
 def decide_allowed(ctx: Ctx, *, approval_authority: str, is_landlord: bool) -> bool:
     """The decide rule (spec section 3), on top of `applications.decide`: agency roles (they
     hold `applications.review`) decide only when the property's authority is `agency`; a
-    landlord of the property decides only when it is `landlord`."""
+    landlord of the property decides only when it is `landlord`. In a self-managed workspace
+    the authority is always `landlord`, and the owner (who also reviews) decides as a landlord
+    of the property."""
     if not ctx.has("applications.decide"):
         return False
-    if ctx.has("applications.review"):
+    if ctx.has("applications.review") and ctx.agency_kind == "agency":
         return approval_authority == "agency"
     return approval_authority == "landlord" and is_landlord
 
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `uv run pytest -q tests/integration/test_self_managed_properties_api.py tests/integration/test_properties_api.py tests/integration/test_property_landlords_api.py tests/integration/test_decisions_api.py`
Expected: PASS.

Run: `uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest -q`
Expected: all checks pass and the whole suite passes.

- [ ] **Step 5: Commit**

```bash
git add backend/app/properties backend/app/applications/service.py backend/tests/integration/test_self_managed_properties_api.py
git commit -m "feat(properties): owner is primary landlord and always decides in a self-managed workspace"
```

---

### Task S-B5: Erasure blocker, public label on public listings, retention coverage

**Depends on:** S-B1 (wave 2).

**Files:**
- Modify: `backend/app/people/schemas.py`, `backend/app/people/erasure.py`, `backend/app/people/repository.py`, `backend/app/listings/repository.py`, `backend/app/listings/service.py`
- Test (create): `backend/tests/integration/test_self_managed_people_listings.py`

**Interfaces:**
- Consumes: `Agency.kind`, `Agency.owner_user_id`, `Agency.public_label`, `erase_blockers`, `get_public_listing`, `purge_applications` (unchanged: `agencies_for_maintenance()` already returns every agency row, workspaces included); test helpers from S-B1.
- Produces:
  - `EraseBlocker` gains `"owns_workspace_properties"`; `BLOCKER_TEXT["owns_workspace_properties"]` (contains "archive or hand over the properties first").
  - `app.people.repository.owns_workspace_with_properties(db, agency_id, user_id) -> bool`.
  - `PublicListingRow.agency_public_label` (renamed from `agency_name`); `PublicAgency.name` is the agency's `public_label`.

- [ ] **Step 1: Write the failing tests**

`backend/tests/integration/test_self_managed_people_listings.py` (new file):
```python
"""Self-managed workspaces in erasure, public listings and retention (spec 4.2, 4.5)."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.people import erasure
from app.people.retention import purge_applications
from tests.auth_helpers import bearer_for_role
from tests.factories import (
    create_agency,
    create_application,
    create_landlord_link,
    create_listing,
    create_membership,
    create_property,
    create_user,
)
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
OWNER_NAME = "Olivia Owner"


@pytest.fixture(autouse=True)
def _no_retry_delay(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(erasure, "RETRY_DELAYS_SECONDS", (0.0, 0.0, 0.0))


@pytest.fixture
async def owner(
    issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> dict[str, Any]:
    caller = await bearer_for_role(issuer, idp, migrator_engine, "owner_landlord")
    async with migrator_engine.begin() as conn:
        await conn.execute(
            text("UPDATE users SET full_name = :n, email = :e WHERE id = :u"),
            {
                "n": OWNER_NAME,
                "e": f"olivia-{uuid.uuid4().hex[:8]}@example.com",
                "u": caller["user"],
            },
        )
    return caller


async def test_owner_with_properties_cannot_be_erased(
    client: AsyncClient, owner: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    url = f"/api/v1/people/{owner['user']}"
    before = (await client.get(url, headers=owner["headers"])).json()
    assert "owns_workspace_properties" not in before["erase_blockers"]

    # Any property counts, archived or not.
    await create_property(migrator_engine, owner["agency"], archived=True)
    body = (await client.get(url, headers=owner["headers"])).json()
    assert "owns_workspace_properties" in body["erase_blockers"]
    assert body["can_erase"] is False
    r = await client.post(
        f"{url}/erase", headers=owner["headers"], json={"confirm_name": OWNER_NAME}
    )
    assert r.status_code == 409
    assert "archive or hand over the properties first" in r.json()["detail"]
    async with migrator_engine.connect() as conn:
        erased = (
            await conn.execute(
                text("SELECT erased_at FROM users WHERE id = :u"), {"u": owner["user"]}
            )
        ).scalar_one()
    assert erased is None


async def test_other_agency_sees_no_workspace_details(
    client: AsyncClient,
    owner: dict[str, Any],
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    """An agency where the owner is also a landlord learns only "other_agency", never that the
    person owns a workspace with properties."""
    await create_property(migrator_engine, owner["agency"])
    agency = await create_agency(migrator_engine)
    await create_membership(migrator_engine, agency, owner["user"], "landlord")
    admin = await bearer_for_role(issuer, idp, migrator_engine, "agency_admin", agency)
    body = (await client.get(f"/api/v1/people/{owner['user']}", headers=admin["headers"])).json()
    assert body["erase_blockers"] == ["other_agency"]


async def test_owner_erases_a_former_applicant(
    client: AsyncClient, owner: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    prop = await create_property(migrator_engine, owner["agency"])
    await create_landlord_link(migrator_engine, owner["agency"], prop, owner["user"])
    listing = await create_listing(migrator_engine, owner["agency"], prop, status="published")
    applicant = await create_user(migrator_engine, full_name="Amelia Grant")
    await create_membership(migrator_engine, owner["agency"], applicant, "applicant")
    await create_application(
        migrator_engine, owner["agency"], listing, applicant, status="rejected"
    )
    r = await client.post(
        f"/api/v1/people/{applicant}/erase",
        headers=owner["headers"],
        json={"confirm_name": "Amelia Grant"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["erased"] is True


async def test_public_listing_shows_the_public_label(
    client: AsyncClient, owner: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    prop = await create_property(migrator_engine, owner["agency"])
    listing_slug = "PubLabel0001"
    await create_listing(
        migrator_engine, owner["agency"], prop, status="published", slug=listing_slug
    )
    r = await client.get(f"/api/v1/public/listings/{listing_slug}")
    assert r.status_code == 200, r.text
    agency = r.json()["agency"]
    assert agency["name"] == "Private landlord"
    assert agency["slug"].startswith("landlord-")
    assert "Olivia" not in r.text and "@" not in r.text and "My properties" not in r.text


async def test_public_listing_of_an_agency_uses_its_label(
    client: AsyncClient, migrator_engine: AsyncEngine
) -> None:
    agency = await create_agency(migrator_engine, "Riverside Lettings Limited")
    async with migrator_engine.begin() as conn:
        await conn.execute(
            text("UPDATE agencies SET public_label = 'Riverside Lettings' WHERE id = :a"),
            {"a": agency},
        )
    prop = await create_property(migrator_engine, agency)
    await create_listing(migrator_engine, agency, prop, status="published", slug="PubLabel0002")
    r = await client.get("/api/v1/public/listings/PubLabel0002")
    assert r.json()["agency"]["name"] == "Riverside Lettings"


async def test_retention_purges_self_managed_workspaces(
    owner: dict[str, Any], app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    now = datetime(2027, 6, 1, 3, 0, tzinfo=UTC)
    prop = await create_property(migrator_engine, owner["agency"])
    listing = await create_listing(migrator_engine, owner["agency"], prop, status="published")
    lead = await create_user(migrator_engine)
    await create_membership(migrator_engine, owner["agency"], lead, "applicant")
    application = await create_application(
        migrator_engine, owner["agency"], listing, lead, status="rejected"
    )
    async with migrator_engine.begin() as conn:
        await conn.execute(
            text("UPDATE applications SET decided_at = :t WHERE id = :a"),
            {"t": now - timedelta(days=181), "a": application},
        )
    await purge_applications(app_engine, retention_days=180, now=now)
    async with migrator_engine.connect() as conn:
        erased = (
            await conn.execute(
                text("SELECT erased_at IS NOT NULL FROM applications WHERE id = :a"),
                {"a": application},
            )
        ).scalar_one()
    assert erased is True
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest -q tests/integration/test_self_managed_people_listings.py`
Expected: FAIL (3 failed, 3 passed): no `owns_workspace_properties` blocker, and public listings show the internal name (`My properties`, `Riverside Lettings Limited`). The other-agency, erase-applicant and retention tests pass already; they pin behaviour that must not change.

- [ ] **Step 3: Implement**

`backend/app/people/schemas.py` (apply this change):
```diff
diff --git a/backend/app/people/schemas.py b/backend/app/people/schemas.py
index c4eb0af..4ecb050 100644
--- a/backend/app/people/schemas.py
+++ b/backend/app/people/schemas.py
@@ -7,7 +7,12 @@ from app.applications.schemas import ApplicationStatus
 from app.properties.schemas import MembershipStatusOut, TenancyStatus
 
 EraseBlocker = Literal[
-    "active_tenancy", "open_application", "other_agency", "staff_member", "already_erased"
+    "active_tenancy",
+    "open_application",
+    "other_agency",
+    "staff_member",
+    "already_erased",
+    "owns_workspace_properties",
 ]
 
 
```

`backend/app/people/erasure.py` (apply this change):
```diff
diff --git a/backend/app/people/erasure.py b/backend/app/people/erasure.py
index fe46e2b..912620d 100644
--- a/backend/app/people/erasure.py
+++ b/backend/app/people/erasure.py
@@ -46,6 +46,10 @@ BLOCKER_TEXT = {
     "other_agency": "they have access to another agency",
     "staff_member": "they are a member of agency staff",
     "already_erased": "their personal data has already been erased",
+    "owns_workspace_properties": (
+        "they own this workspace and it has properties (archive or hand over the properties "
+        "first)"
+    ),
 }
 
 
@@ -119,6 +123,8 @@ async def erase_blockers(ctx: Ctx, user: repo.UserRecord) -> list[str]:
         blockers.append("other_agency")
     if await repo.is_staff_member(ctx.db, ctx.agency_id, user.id):
         blockers.append("staff_member")
+    if await repo.owns_workspace_with_properties(ctx.db, ctx.agency_id, user.id):
+        blockers.append("owns_workspace_properties")
     return blockers
 
 
```

`backend/app/people/repository.py` (apply this change):
```diff
diff --git a/backend/app/people/repository.py b/backend/app/people/repository.py
index 8128c32..a09680c 100644
--- a/backend/app/people/repository.py
+++ b/backend/app/people/repository.py
@@ -9,7 +9,7 @@ from uuid import UUID
 from sqlalchemy import exists, func, or_, select, text
 from sqlalchemy.ext.asyncio import AsyncSession
 
-from app.access.models import Membership, Permission, Role, User, role_permissions
+from app.access.models import Agency, Membership, Permission, Role, User, role_permissions
 from app.applications.models import OPEN_APPLICATION_STATUSES, Application, ApplicationPerson
 from app.properties.address import property_address_expr
 from app.properties.models import Property, PropertyLandlord
@@ -142,6 +142,21 @@ async def is_staff_member(db: AsyncSession, agency_id: UUID, user_id: UUID) -> b
     return bool((await db.execute(stmt)).scalar_one())
 
 
+async def owns_workspace_with_properties(db: AsyncSession, agency_id: UUID, user_id: UUID) -> bool:
+    """The person owns the scoped self-managed workspace and it has any property (archived
+    or not). Only the scoped agency is checked: elsewhere the `other_agency` blocker already
+    applies, and another agency must not learn about the person's own workspace."""
+    stmt = select(
+        exists().where(
+            Agency.id == agency_id,
+            Agency.kind == "self_managed",
+            Agency.owner_user_id == user_id,
+        )
+        & exists().where(Property.agency_id == agency_id)
+    )
+    return bool((await db.execute(stmt)).scalar_one())
+
+
 async def led_application_ids(db: AsyncSession, user_id: UUID) -> list[UUID]:
     stmt = select(Application.id).where(Application.lead_user_id == user_id)
     return list((await db.execute(stmt)).scalars())
```

`backend/app/listings/repository.py` (apply this change):
```diff
diff --git a/backend/app/listings/repository.py b/backend/app/listings/repository.py
index b6b6766..d2a65bb 100644
--- a/backend/app/listings/repository.py
+++ b/backend/app/listings/repository.py
@@ -78,7 +78,7 @@ class PhotoRow:
 @dataclass(frozen=True)
 class PublicListingRow:
     slug: str
-    agency_name: str
+    agency_public_label: str
     agency_slug: str
     headline: str
     description: str
@@ -267,7 +267,8 @@ async def get_public_listing(db: AsyncSession, slug: str) -> PublicListingRow |
     stmt = (
         select(
             Listing.slug,
-            Agency.name,
+            # Never the agency's (or a self-managed workspace's) internal name.
+            Agency.public_label,
             Agency.slug,
             Listing.headline,
             Listing.description,
```

`backend/app/listings/service.py` (apply this change):
```diff
diff --git a/backend/app/listings/service.py b/backend/app/listings/service.py
index 5b220cf..cf421e3 100644
--- a/backend/app/listings/service.py
+++ b/backend/app/listings/service.py
@@ -398,7 +398,9 @@ def to_public(
 ) -> PublicListingOut:
     return PublicListingOut(
         slug=row.slug,
-        agency=PublicAgency(name=row.agency_name, slug=row.agency_slug),
+        # `name` is the public label (clarification 2): the agency name for existing agencies,
+        # "Private landlord" by default for a self-managed workspace.
+        agency=PublicAgency(name=row.agency_public_label, slug=row.agency_slug),
         headline=row.headline,
         description=row.description,
         area_label=row.area_label,
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `uv run pytest -q tests/integration/test_self_managed_people_listings.py tests/integration/test_public_listings_api.py tests/integration/test_people_api.py tests/integration/test_retention.py`
Expected: PASS.

Run: `uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest -q`
Expected: all checks pass and the whole suite passes.

- [ ] **Step 5: Commit**

```bash
git add backend/app/people backend/app/listings backend/tests/integration/test_self_managed_people_listings.py
git commit -m "feat(people,listings): owner erasure blocker and public label on public listings"
```

---

### Task S-B6: Isolation matrix: `owner_landlord` and new routes; OpenAPI export; full backend gate

**Depends on:** S-B2, S-B3, S-B4, S-B5 (wave 3).

**Files:**
- Test (modify): `backend/tests/isolation/test_isolation_matrix.py`
- Regenerate: `frontend/openapi.json`

**Interfaces:**
- Consumes: every route of S-B2 to S-B5; `create_self_managed_workspace`, `workspace_owner`, `login_with_role` / `bearer_for_role` with `owner_landlord`.
- Produces: the extended matrix (helpers `_workspace_owner_of`, `_caller_agency`, `_assert_records_unreachable`, `AGENCY_WIDE_ROLES`) and the regenerated `frontend/openapi.json` (new paths `/api/v1/workspaces`, `/api/v1/workspaces/current`, `/api/v1/properties/{property_id}/access`; new components `WorkspaceIn`, `WorkspaceUpdate`, `WorkspaceOut`, `WorkspaceCreatedOut`, `PropertyAccessOut`, `PropertyAccessMemberOut`; `agency_kind` on `MembershipOut` and `NewMembershipOut`; optional `landlord` on `PropertyIn`; `owns_workspace_properties` in `PersonOut.erase_blockers`).

What the matrix now checks, each with a cookie session and with a bearer token:
- `owner_landlord` is a lettings role: its literal permission set is pinned in `EXPECTED_LETTINGS_PERMISSIONS`; in part A it cannot touch another agency's members, audit or memberships.
- Every role, the owner included (working in its own workspace), gets 404 (holds the permission) or 403 with a denied audit row (does not) from every record route aimed at an agency's records, and nothing there changes.
- The same for every role against **a landlord's self-managed workspace**: agency roles (self-managed vs agency) and the owner of another workspace (vs another landlord's workspace).
- Lists never show another agency's or workspace's rows, and the owner sees all of its own workspace; property creation stays in the caller's own workspace.
- Positive control: the owner's requests work on its own workspace's records for every route it holds the permission for.
- Workspace routes reach only the active workspace: the owner reads and edits its own; a second creation is 409; another owner's membership in `X-Membership-Id` is 403; an agency admin cannot edit its agency row.
- The access route is in `RECORD_ENDPOINTS` (S-B3) and the workspace routes are classified (S-B2), so the route-coverage test passes.

- [ ] **Step 1: Extend the matrix**

`backend/tests/isolation/test_isolation_matrix.py` (apply this change):
```diff
diff --git a/backend/tests/isolation/test_isolation_matrix.py b/backend/tests/isolation/test_isolation_matrix.py
index 0746c16..6aff39a 100644
--- a/backend/tests/isolation/test_isolation_matrix.py
+++ b/backend/tests/isolation/test_isolation_matrix.py
@@ -21,14 +21,16 @@ from tests.factories import (
     create_listing_photo,
     create_membership,
     create_property,
+    create_self_managed_workspace,
     create_tenancy,
     create_user,
+    workspace_owner,
 )
 from tests.fakes import FakeIdentityProvider
 from tests.oidc_fakes import FakeCognito, FakeIssuer
 
 pytestmark = pytest.mark.integration
-ROLES = ["agency_admin", "agency_staff", "landlord", "tenant"]
+ROLES = ["agency_admin", "agency_staff", "landlord", "tenant", "owner_landlord"]
 AUDIT_B_TARGET = "agency-b-audit-marker"
 
 
@@ -297,21 +299,56 @@ async def test_invite_by_other_agency_does_not_rename_existing_user(
 # Part B: every properties, tenancies, listings, applications and people endpoint.
 # ---------------------------------------------------------------------------------------------
 
-LETTINGS_ROLES = ["agency_admin", "agency_staff", "landlord", "tenant", "applicant"]
+LETTINGS_ROLES = [
+    "agency_admin",
+    "agency_staff",
+    "landlord",
+    "tenant",
+    "applicant",
+    "owner_landlord",
+]
+# Roles that see every record of their agency or workspace.
+AGENCY_WIDE_ROLES = ("agency_admin", "agency_staff", "owner_landlord")
 AUTH_MODES = ["cookie", "bearer"]
 FUTURE = (date.today() + timedelta(days=60)).isoformat()
 
 
+async def _workspace_owner_of(engine: AsyncEngine, agency: UUID) -> UUID | None:
+    """The owner of a self-managed workspace, or None for an agency."""
+    async with engine.connect() as conn:
+        owner: UUID | None = (
+            await conn.execute(
+                text("SELECT owner_user_id FROM agencies WHERE id = :a"), {"a": agency}
+            )
+        ).scalar_one()
+    return owner
+
+
+async def _caller_agency(role: str, engine: AsyncEngine) -> UUID:
+    """Where a caller with `role` works: its own new workspace for the owner role, otherwise
+    a new agency."""
+    if role == "owner_landlord":
+        workspace, _ = await create_self_managed_workspace(engine, await create_user(engine))
+        return workspace
+    return await create_agency(engine)
+
+
 async def _lettings_world(
-    engine: AsyncEngine, agency: UUID | None = None, approval_authority: str = "agency"
+    engine: AsyncEngine, agency: UUID | None = None, approval_authority: str | None = None
 ) -> dict[str, UUID]:
     """One agency's records: a property with a landlord, a draft tenancy with a tenant, a
-    published listing with a photo, and an application whose lead is an applicant member."""
+    published listing with a photo, and an application whose lead is an applicant member.
+    In a self-managed workspace the authority is `landlord` and the owner is a co-landlord
+    (as on every property they create)."""
     agency = agency or await create_agency(engine)
-    prop = await create_property(engine, agency, approval_authority=approval_authority)
+    owner = await _workspace_owner_of(engine, agency)
+    authority = approval_authority or ("agency" if owner is None else "landlord")
+    prop = await create_property(engine, agency, approval_authority=authority)
     landlord = await create_user(engine, full_name="Lorna Landlord")
     await create_membership(engine, agency, landlord, "landlord")
     await create_landlord_link(engine, agency, prop, landlord)
+    if owner is not None:
+        await create_landlord_link(engine, agency, prop, owner, is_primary=False)
     tenant = await create_user(engine, full_name="Tom Tenant")
     await create_membership(engine, agency, tenant, "tenant")
     tenancy = await create_tenancy(engine, agency, prop)
@@ -505,7 +542,8 @@ NOT_AGENCY_RECORD_ROUTES = {
     ("GET", "/api/v1/public/listings/{}"),
     ("POST", "/api/v1/apply/{}"),
     # Workspaces: creation makes the caller's own new workspace; "current" reads and edits
-    # only the active membership's agency. Tested in test_workspaces_api.py.
+    # only the active membership's agency. Tested in test_workspaces_api.py and by
+    # test_workspace_routes_reach_only_the_active_workspace below.
     ("POST", "/api/v1/workspaces"),
     ("GET", "/api/v1/workspaces/current"),
     ("PATCH", "/api/v1/workspaces/current"),
@@ -545,6 +583,19 @@ EXPECTED_LETTINGS_PERMISSIONS = {
     },
     "tenant": {"tenancies.view"},
     "applicant": {"applications.view", "applications.apply"},
+    # agency_admin's lettings permissions; never properties.set_approval (migration 0011).
+    "owner_landlord": {
+        "properties.view",
+        "properties.manage",
+        "tenancies.view",
+        "tenancies.manage",
+        "listings.manage",
+        "applications.view",
+        "applications.review",
+        "applications.decide",
+        "people.view",
+        "personal_data.erase",
+    },
 }
 LETTINGS_PERMISSIONS = {p for perms in EXPECTED_LETTINGS_PERMISSIONS.values() for p in perms}
 NOT_FOUND = (404, "not-found")
@@ -721,35 +772,76 @@ async def test_role_permissions_match_the_spec(migrator_engine: AsyncEngine) ->
         assert granted & LETTINGS_PERMISSIONS == expected, role
 
 
-@pytest.mark.parametrize("mode", AUTH_MODES)
-@pytest.mark.parametrize("role", LETTINGS_ROLES)
-async def test_lettings_records_of_other_agency_are_unreachable(
+async def _assert_records_unreachable(
+    world_b: dict[str, UUID],
     role: str,
     mode: str,
     client: AsyncClient,
     cognito: FakeCognito,
     idp: FakeIdentityProvider,
     issuer: FakeIssuer,
-    migrator_engine: AsyncEngine,
+    engine: AsyncEngine,
 ) -> None:
-    world_b = await _lettings_world(migrator_engine)
-    agency_a = await create_agency(migrator_engine)
-    h = await _caller(mode, role, client, cognito, idp, issuer, migrator_engine, agency_a)
-    permissions = await _role_permissions(migrator_engine, role)
-    before = await _snapshot(migrator_engine, world_b)
+    """A caller with `role` in its own agency or workspace gets 404 (holds the permission) or
+    403 with a denied audit row (does not) from every record route aimed at `world_b`, and
+    nothing in `world_b` changes."""
+    agency_a = await _caller_agency(role, engine)
+    h = await _caller(mode, role, client, cognito, idp, issuer, engine, agency_a)
+    permissions = await _role_permissions(engine, role)
+    before = await _snapshot(engine, world_b)
     invited_before = dict(idp.users)
-    denied_before = await _denied_count(migrator_engine, agency_a)
+    denied_before = await _denied_count(engine, agency_a)
     got, expected = {}, {}
     for method, path, body, permission in RECORD_ENDPOINTS:
         r = await client.request(method, _fill(path, world_b), headers=h, json=_fill(body, world_b))
         got[(method, path)] = _problem(r)
         expected[(method, path)] = NOT_FOUND if permission in permissions else FORBIDDEN
     assert got == expected
-    assert await _snapshot(migrator_engine, world_b) == before
+    assert await _snapshot(engine, world_b) == before
     assert idp.users == invited_before and idp.disabled == []  # no invite, no disable
     # Every refusal leaves its own denied audit row.
     refusals = sum(1 for status in expected.values() if status == FORBIDDEN)
-    assert await _denied_count(migrator_engine, agency_a) - denied_before >= refusals
+    assert await _denied_count(engine, agency_a) - denied_before >= refusals
+
+
+@pytest.mark.parametrize("mode", AUTH_MODES)
+@pytest.mark.parametrize("role", LETTINGS_ROLES)
+async def test_lettings_records_of_other_agency_are_unreachable(
+    role: str,
+    mode: str,
+    client: AsyncClient,
+    cognito: FakeCognito,
+    idp: FakeIdentityProvider,
+    issuer: FakeIssuer,
+    migrator_engine: AsyncEngine,
+) -> None:
+    """Every role, including a workspace owner, against an agency's records."""
+    world_b = await _lettings_world(migrator_engine)
+    await _assert_records_unreachable(
+        world_b, role, mode, client, cognito, idp, issuer, migrator_engine
+    )
+
+
+@pytest.mark.parametrize("mode", AUTH_MODES)
+@pytest.mark.parametrize("role", LETTINGS_ROLES)
+async def test_records_of_a_self_managed_workspace_are_unreachable(
+    role: str,
+    mode: str,
+    client: AsyncClient,
+    cognito: FakeCognito,
+    idp: FakeIdentityProvider,
+    issuer: FakeIssuer,
+    migrator_engine: AsyncEngine,
+) -> None:
+    """Every agency role, and the owner of another workspace, against a landlord's
+    self-managed workspace."""
+    workspace, _ = await create_self_managed_workspace(
+        migrator_engine, await create_user(migrator_engine)
+    )
+    world_b = await _lettings_world(migrator_engine, workspace)
+    await _assert_records_unreachable(
+        world_b, role, mode, client, cognito, idp, issuer, migrator_engine
+    )
 
 
 @pytest.mark.parametrize("mode", AUTH_MODES)
@@ -787,6 +879,31 @@ async def test_matrix_requests_work_in_the_callers_own_agency(
         assert r.status_code < 500, (method, path, r.text)
 
 
+@pytest.mark.parametrize("mode", AUTH_MODES)
+async def test_owner_requests_work_in_their_own_workspace(
+    mode: str,
+    client: AsyncClient,
+    cognito: FakeCognito,
+    idp: FakeIdentityProvider,
+    issuer: FakeIssuer,
+    migrator_engine: AsyncEngine,
+) -> None:
+    """Positive control for the owner role: every route it holds the permission for works on
+    its own workspace's records (the access route is for agency landlords only)."""
+    workspace = await _caller_agency("owner_landlord", migrator_engine)
+    permissions = await _role_permissions(migrator_engine, "owner_landlord")
+    for method, path, body, permission in RECORD_ENDPOINTS:
+        if permission not in permissions or path in LANDLORD_ONLY_ROUTES:
+            continue
+        world = await _lettings_world(migrator_engine, workspace)
+        h = await _caller(
+            mode, "owner_landlord", client, cognito, idp, issuer, migrator_engine, workspace
+        )
+        r = await client.request(method, _fill(path, world), headers=h, json=_fill(body, world))
+        assert r.status_code not in (403, 404), (method, path, r.text)
+        assert r.status_code < 500, (method, path, r.text)
+
+
 @pytest.mark.parametrize("mode", AUTH_MODES)
 @pytest.mark.parametrize("role", LETTINGS_ROLES)
 async def test_property_creation_stays_in_the_callers_agency(
@@ -799,7 +916,7 @@ async def test_property_creation_stays_in_the_callers_agency(
     migrator_engine: AsyncEngine,
 ) -> None:
     world_b = await _lettings_world(migrator_engine)
-    agency_a = await create_agency(migrator_engine)
+    agency_a = await _caller_agency(role, migrator_engine)
     h = await _caller(mode, role, client, cognito, idp, issuer, migrator_engine, agency_a)
     permissions = await _role_permissions(migrator_engine, role)
     before = await _snapshot(migrator_engine, world_b)
@@ -838,7 +955,7 @@ async def test_lettings_lists_never_show_other_agency(
     migrator_engine: AsyncEngine,
 ) -> None:
     world_b = await _lettings_world(migrator_engine)
-    agency_a = await create_agency(migrator_engine)
+    agency_a = await _caller_agency(role, migrator_engine)
     world_a = await _lettings_world(migrator_engine, agency_a)  # so the lists are not empty
     h = await _caller(mode, role, client, cognito, idp, issuer, migrator_engine, agency_a)
     permissions = await _role_permissions(migrator_engine, role)
@@ -858,7 +975,7 @@ async def test_lettings_lists_never_show_other_agency(
             continue
         ids = {i["id"] for i in await _all_items(client, plain, h)}
         assert b_ids.isdisjoint(ids), plain
-        if role in ("agency_admin", "agency_staff"):  # agency-wide roles see all of A
+        if role in AGENCY_WIDE_ROLES:  # agency-wide roles see all of A
             assert str(world_a[own_key[path]]) in ids, plain
         shown = {i["id"] for i in await _all_items(client, filtered, h)}
         assert b_ids.isdisjoint(shown), filtered
@@ -1039,3 +1156,55 @@ async def test_signed_in_user_without_active_membership_reaches_no_agency_route(
     for path, _, _ in LIST_ENDPOINTS:
         assert _problem(await client.get(path, headers=h)) == FORBIDDEN, path
     assert await _snapshot(migrator_engine, world) == before
+
+
+async def _names(engine: AsyncEngine, *agencies: UUID) -> dict[UUID, tuple[str, str]]:
+    async with engine.connect() as conn:
+        rows = await conn.execute(
+            text("SELECT id, name, public_label FROM agencies WHERE id = ANY(:ids)"),
+            {"ids": list(agencies)},
+        )
+        return {r[0]: (r[1], r[2]) for r in rows}
+
+
+@pytest.mark.parametrize("mode", AUTH_MODES)
+async def test_workspace_routes_reach_only_the_active_workspace(
+    mode: str,
+    client: AsyncClient,
+    cognito: FakeCognito,
+    idp: FakeIdentityProvider,
+    issuer: FakeIssuer,
+    migrator_engine: AsyncEngine,
+) -> None:
+    agency = await create_agency(migrator_engine, "Agency Unchanged")
+    other = await _caller_agency("owner_landlord", migrator_engine)
+    own = await _caller_agency("owner_landlord", migrator_engine)
+    before = await _names(migrator_engine, agency, other)
+
+    h = await _caller(mode, "owner_landlord", client, cognito, idp, issuer, migrator_engine, own)
+    assert (await client.get("/api/v1/workspaces/current", headers=h)).json()["id"] == str(own)
+    r = await client.patch(
+        "/api/v1/workspaces/current",
+        headers=h,
+        json={"name": "Changed", "public_label": "Changed label"},
+    )
+    assert r.status_code == 200 and r.json()["id"] == str(own)
+    again = await client.post(
+        "/api/v1/workspaces", headers=h, json={"name": "Second", "public_label": "Second"}
+    )
+    assert _problem(again) == (409, "workspace-exists")
+    if mode == "bearer":  # another owner's membership in the header is refused
+        _, other_membership, _ = await workspace_owner(migrator_engine, other)
+        foreign = {**h, "X-Membership-Id": str(other_membership)}
+        assert _problem(await client.get("/api/v1/workspaces/current", headers=foreign)) == (
+            FORBIDDEN
+        )
+        r = await client.patch("/api/v1/workspaces/current", headers=foreign, json={"name": "X"})
+        assert _problem(r) == FORBIDDEN
+
+    # An agency admin holds no workspace.manage: its agency row is never edited.
+    h = await _caller(mode, "agency_admin", client, cognito, idp, issuer, migrator_engine, agency)
+    r = await client.patch("/api/v1/workspaces/current", headers=h, json={"name": "Changed"})
+    assert _problem(r) == FORBIDDEN
+    assert await _names(migrator_engine, agency, other) == before
+    assert (await _names(migrator_engine, own))[own] == ("Changed", "Changed label")
```

- [ ] **Step 2: Run the matrix**

Run: `uv run pytest -q tests/isolation`
Expected: PASS (78 tests). This task adds coverage, not behaviour: a failure is an isolation bug in the owning task's code (fix it there, with a regression test in that task's test file), never a reason to weaken the matrix.

- [ ] **Step 3: Regenerate the OpenAPI document**

Run: `uv run python -m app.cli export-openapi --out ../frontend/openapi.json`

Run: `python3 -c "import json; s=json.load(open('../frontend/openapi.json')); print(sorted(p for p in s['paths'] if 'workspaces' in p or p.endswith('/access'))); print(sorted(k for k in s['components']['schemas'] if k.startswith(('Workspace', 'PropertyAccess')))); print(s['components']['schemas']['MembershipOut']['required'])"`
Expected:
```
['/api/v1/properties/{property_id}/access', '/api/v1/workspaces', '/api/v1/workspaces/current']
['PropertyAccessMemberOut', 'PropertyAccessOut', 'WorkspaceCreatedOut', 'WorkspaceIn', 'WorkspaceOut', 'WorkspaceUpdate']
['id', 'agency_id', 'agency_name', 'agency_kind', 'role']
```

- [ ] **Step 4: Full backend gate**

Run: `uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest -q --cov=app --cov-fail-under=85`
Expected: `All checks passed!`, every file already formatted, `Success: no issues found in 78 source files`, about 736 passed, and `Required test coverage of 85% reached` (about 97%).

Run: `uv export --frozen --no-dev --no-hashes --format requirements-txt > requirements-audit.txt && uvx pip-audit==2.7.3 --strict -r requirements-audit.txt; rm requirements-audit.txt`
Expected: `No known vulnerabilities found` (no dependency changed in this plan).

- [ ] **Step 5: Commit**

```bash
git add backend/tests/isolation/test_isolation_matrix.py frontend/openapi.json
git commit -m "test(isolation): owner_landlord, self-managed workspaces and new routes; regenerate OpenAPI"
```
