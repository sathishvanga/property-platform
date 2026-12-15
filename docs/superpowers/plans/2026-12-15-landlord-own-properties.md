# Landlords Manage Their Own Properties Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A landlord in an agency (role `landlord`) can add a property (becoming its only, primary landlord, deciding its applications), edit the properties they are a landlord of, and run those properties' listings (create, edit, photos, publish, close), with no agency approval step. Archiving, landlord management, the primary landlord, tenancies and the team stay with the agency. Private-landlord workspaces are unchanged.

**Architecture:** Migration `0012` adds two permissions, `properties.manage_own` and `listings.manage_own`, granted to `landlord` only. `load_active_membership` drops them outside an `agency` workspace, so `Ctx` and `/auth/me` agree and co-owners in a self-managed workspace keep today's rights. `require()` gains alternatives (`require("properties.manage", "properties.manage_own")`); the existing resolvers already keep a caller without the agency-wide permission to properties (and listings of properties) they are a landlord of, so the per-record rule needs no new query. A small `app/access/own.py` adds the denied audit row when a landlord acting through an `_own` permission is refused a record (404). `create_property` gets the landlord branch with the two 422 rules. The React app checks either permission through a new `canAny`, hides the landlord and approval fields for a landlord, and adds **Listings** to the landlord sidebar.

**Tech Stack:** Python 3.12, uv, FastAPI, SQLAlchemy 2 async + asyncpg, Alembic, Pydantic v2; pytest, testcontainers, httpx. React 18, Vite, TypeScript, TanStack Query, openapi-fetch, MSW, Vitest. No new dependencies, no infrastructure change.

**Spec:** `docs/superpowers/specs/2026-12-15-landlord-own-properties-design.md` (approach 1, "own" permissions). House style follows `docs/superpowers/plans/2026-12-13-self-managing-01-backend.md` and `-02-frontend.md`.

## Global Constraints

Every Foundation, sub-project 2 and sub-project 3 global constraint still applies (`2026-12-11-foundation-00-overview.md`, `2026-12-12-properties-00-overview.md`, `2026-12-13-self-managing-00-overview.md`). Every task implicitly includes the lines below.

- Migration: `backend/migrations/versions/0012_landlord_own_properties.py`, revision `"0012"`, down_revision `"0011"`; it only inserts into `permissions` (ids 19 and 20) and `role_permissions`, and its downgrade only deletes those rows.
- Permission names, exactly: `properties.manage_own` and `listings.manage_own`, granted to role `landlord` only (never `owner_landlord`, `agency_admin`, `agency_staff`, `tenant`, `applicant`).
- `properties.manage` and `listings.manage` keep their meaning: agency-wide.
- The `_own` permissions count only in a workspace of kind `agency`: `load_active_membership` removes them elsewhere, so `/auth/me`, `Ctx` and the routes agree.
- A request is allowed when the caller holds the agency-wide permission, or holds the `_own` permission and is a landlord of the property (`property_landlords`); the resolvers enforce the second half.
- 404 (`not-found`) for any id the caller cannot see, as today; when the caller acts through an `_own` permission the refusal also writes a committed audit row: `outcome="denied"`, the route's action, `metadata={"reason": "not_landlord"}`.
- 403 (`forbidden`, audited `permission.properties.manage`) for a landlord on `POST /properties/{id}/archive`, `POST /properties/{id}/landlords`, `DELETE /properties/{id}/landlords/{user_id}` and `PUT /properties/{id}/landlords/{user_id}/primary`.
- A route that accepts two permissions audits a 403 as `permission.<first permission>` with `target_id` the first permission and `metadata={"alternatives": [...]}`.
- 422 messages, verbatim, in the validation-error shape: `loc ["body", "landlord"]` "You are the landlord of properties you add"; `loc ["body", "approval_authority"]` "Properties you add start with you deciding applications".
- Frontend copy, verbatim: "You will be this property's landlord and decide its applications."; landlord sidebar item `Listings` linking to `/listings`, after `My properties`.
- Wording for these landlords stays agency wording ("your agency"): they work in an agency.
- Names, emails and free text never go into logs or audit metadata (ids, keys and reasons only).
- No em dashes in any file (use a hyphen or rephrase); UK English; no company names.
- Commits: Conventional Commits on branch `landlord-own-properties`, each message ending with the trailer `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`. Never commit to `main`, never push, deploy, call AWS, or run the e2e or live browser run.
- Run backend commands from `backend/`, frontend commands from `frontend/`. Integration tests use the testcontainers fixtures in `backend/tests/conftest.py` (Docker must be running) and are marked `pytestmark = pytest.mark.integration`.
- Backend gate for every backend task: `uv run ruff check . && uv run ruff format --check . && uv run mypy app` plus the task's tests. Frontend gate: `npm run lint && npm run typecheck` plus the task's tests.
- If Vitest cannot resolve `qrcode.react`, the local `node_modules` predates that dependency: run `npm ci` in `frontend/` once.
- Diff blocks are exact `git diff` output against the state left by the previous task: save one to a file under the repository's `tmp/` and run `git apply <file>` from the repository root (or make the same edit by hand). New files are given in full.

## Plan-writer notes (spec ambiguities resolved)

1. **Co-owners in a self-managed workspace hold the `landlord` role too.** The spec says private-landlord workspaces are unchanged, and there the owner must stay primary landlord of every property. So the `_own` permissions count only in `agency` workspaces: `load_active_membership` removes them (constant `AGENCY_ONLY_PERMISSIONS`), and `/auth/me` therefore never offers a co-owner "Add property" or "Listings".
2. **"Audited the same way other denials are" for a 404.** Today a 403 leaves a `permission.<key>` row and a refused decision leaves a row under its action with a `reason`; a resolver 404 leaves none. Resolution: when a caller acting through an `_own` permission is refused a record, `require_own_resource` writes a denied row under the route's action with `{"reason": "not_landlord"}` and commits it before the 404 (the shape of decision denials). Agency-wide callers' 404s stay unaudited, so existing behaviour and tests are unchanged. `GET /properties/{id}` (`properties.view`, unchanged by this spec) is not audited.
3. **Audit actions for refused landlord attempts:** `property.update`; `listing.create` (target type `property`); `listing.view` (`GET /listings/{id}`); `listing.update` (PATCH and photo reorder); `listing.publish`; `listing.close`; `listing.photo_add` (start and complete upload); `listing.photo_remove`. They match the actions of the successful writes.
4. **403 on a route with two accepted permissions** is audited under the agency-wide permission (`permission.properties.manage`, `permission.listings.manage`), so existing audit queries keep working; the alternatives go in metadata.
5. **Both 422 rules broken at once:** the `landlord` error is returned (one error per response, like the existing `_invalid`). Both checks run before any invite, so a refused request never sends a Cognito invite, and the error carries no input value.
6. **`PropertyOut.can_manage` keeps meaning `properties.manage`.** The frontend shows Archive and the Landlords card controls from it, and Edit from `canAny("properties.manage", "properties.manage_own")`. No per-record flag is added (spec).
7. **`approval_authority` change afterwards:** unchanged route (`properties.set_approval`, which landlords already hold); Task 2 pins that a landlord can still use it on a property they added.
8. **OpenAPI:** route dependencies do not appear in the document and no schema changes, so the export and `npm run gen:api` must produce no diff. Task 4 runs them and commits the two files only if they changed.
9. **Live browser run:** the local stack signs in through the shared dev Cognito pool, so the run is documented in the runbook (Task 6) for the operator, as in earlier plans; agents do not run it.
10. **Mobile tabs:** the spec names the sidebar only; the landlord tabs are unchanged.
11. **Landlord list empty state:** a landlord who can add properties sees "Add your first property to start letting it." (the text the add-capable roles already see).

## File Structure

| File | Responsibility | Task |
|---|---|---|
| `backend/migrations/versions/0012_landlord_own_properties.py` (create) | Seed `properties.manage_own` (19) and `listings.manage_own` (20) for `landlord`; downgrade removes them | 1 |
| `backend/app/access/service.py` (modify) | `OWN_PERMISSIONS`, `AGENCY_ONLY_PERMISSIONS`; drop `_own` outside agencies in `load_active_membership` | 1 |
| `backend/app/auth/deps.py` (modify) | `require(permission, *alternatives)` | 1 |
| `backend/app/access/own.py` (create) | `acts_as_own`, `require_own_resource` (404 plus denied audit row for `_own` callers) | 2 |
| `backend/app/properties/router.py` (modify) | `POST /properties` and `PATCH /properties/{id}` accept `properties.manage_own` | 2 |
| `backend/app/properties/service.py` (modify) | Landlord branch of `create_property` (422 rules, caller as primary landlord); audited own-check in `update_property` | 2 |
| `backend/app/listings/router.py` (modify) | Every listing route accepts `listings.manage_own`; `GET /listings/{id}` uses `view_listing` | 3 |
| `backend/app/listings/service.py` (modify) | `_visible`, `_locked(..., action)`, own-check in `create_listing` and `complete_photo`, `view_listing` | 3 |
| `backend/app/listings/resolver.py` (modify) | Docstring now that landlords reach listing routes | 3 |
| `backend/tests/integration/test_landlord_own_permissions.py` (create) | Seed, downgrade and upgrade, `/auth/me` in agency and workspace | 1 |
| `backend/tests/integration/test_deps.py` (modify) | `require` with alternatives: accepts either, audits refusal, no `_own` in workspaces | 1 |
| `backend/tests/integration/test_reference_data.py`, `test_auth_routes.py` (modify) | Landlord permission set now includes the two `_own` keys | 1 |
| `backend/tests/integration/test_landlord_own_properties_api.py` (create) | Add, edit, 422s, 404 and audit, refused agency actions, agency sees and edits | 2 |
| `backend/tests/integration/test_properties_api.py` (modify) | Two landlord tests whose 403s became 200 or 422 | 2 |
| `backend/tests/integration/test_landlord_own_listings_api.py` (create) | Full listing lifecycle, 404 and audit on another landlord's listing, own-only list, agency edits and closes | 3 |
| `backend/tests/integration/test_listings_api.py` (modify) | "Without listings.manage" test uses a tenant | 3 |
| `backend/tests/isolation/test_isolation_matrix.py` (modify) | `OWN_VARIANT`, `OWN_ROUTES`, `_accepted` (Tasks 2, 3); landlord permission pin and two landlord tests (Task 4) | 2, 3, 4 |
| `frontend/openapi.json`, `frontend/src/api/schema.d.ts` (regenerate) | Expected unchanged; committed only if the export differs | 4 |
| `frontend/src/auth/AuthProvider.tsx` (modify) | `canAny(...permissions)` | 5 |
| `frontend/src/layout/nav.ts` (modify) | Landlord sidebar `Listings` (permission `listings.manage_own`) | 5 |
| `frontend/src/pages/properties/PropertiesList.tsx`, `PropertyDetail.tsx`, `PropertyActions.tsx`, `PropertyForm.tsx` (modify) | Add property, Edit, listing card for either permission; Archive only with `can_manage`; landlord add form | 5 |
| `frontend/src/pages/listings/ListingsList.tsx`, `ListingEditor.tsx` (modify) | Open for either listing permission | 5 |
| `frontend/src/test/fixtures.ts` (modify) | Landlord fixture holds the two `_own` permissions | 5 |
| `frontend/src/pages/properties/landlord-own.test.tsx` (create) | Landlord sidebar, add form, detail, edit, listing editor and list | 5 |
| `frontend/src/pages/properties/properties.test.tsx`, `landlords.test.tsx`, `property-form.test.tsx`, `frontend/src/pages/listings/listing.test.tsx`, `frontend/src/pages/owner.test.tsx` (modify) | Landlord expectations that the change reverses; co-owner fixture without `_own` | 5 |
| `docs/runbooks/local-dev.md` (modify) | "Trying the landlord flow locally" (operator's live run) | 6 |

## Task graph

| ID | Task | Depends on |
|---|---|---|
| L-1 | Migration 0012, agency-only `_own` permissions, `require` with alternatives | - |
| L-2 | Landlords add and edit their own properties; agency-only property actions stay refused | L-1 |
| L-3 | Landlords run the listings of their own properties | L-2 |
| L-4 | Isolation matrix: landlord `_own` cases and permission pin; OpenAPI drift check | L-3 |
| L-5 | Frontend: either-permission checks, landlord add form, Listings in the landlord sidebar | L-1 (contract only; builds against MSW) |
| L-6 | Runbook: the landlord flow for the operator's live run | L-5 |
| L-7 | Final verification | L-4, L-5, L-6 |

---

### Task L-1: Migration 0012, agency-only `_own` permissions, `require` with alternatives

**Depends on:** nothing.

**Files:**
- Create: `backend/migrations/versions/0012_landlord_own_properties.py`
- Modify: `backend/app/access/service.py` (constants after `ELEVATED_ROLES`, lines 25-27; `load_active_membership`, lines 80-88), `backend/app/auth/deps.py` (`require`, lines 365-381)
- Test (create): `backend/tests/integration/test_landlord_own_permissions.py`
- Test (modify): `backend/tests/integration/test_deps.py` (imports lines 15-18, probe routes after line 34, three tests appended at the end), `backend/tests/integration/test_reference_data.py` (`EXPECTED["landlord"]`, lines 44-51), `backend/tests/integration/test_auth_routes.py` (landlord permissions list, lines 49-56)

**Interfaces:**
- Consumes: migrations 0001-0011; `app.access.repository.permissions_for_role`; `MembershipRow.agency_kind`; test helpers `login_with_role`, `me`, `make_session`, `create_agency`, `create_user`, `create_membership`, `create_self_managed_workspace`.
- Produces:
  - Database: `permissions` rows `(19, 'properties.manage_own')`, `(20, 'listings.manage_own')`; `role_permissions` for `landlord` only.
  - `app.access.service.OWN_PERMISSIONS: dict[str, str] = {"properties.manage": "properties.manage_own", "listings.manage": "listings.manage_own"}`
  - `app.access.service.AGENCY_ONLY_PERMISSIONS: frozenset[str]` (the two `_own` keys)
  - `load_active_membership(...)` returns `ActiveMembership.permissions` without the `_own` keys when `agency_kind != "agency"`
  - `app.auth.deps.require(permission: str, *alternatives: str) -> Callable[..., Awaitable[Ctx]]`

What this task proves: the two permissions exist with the fixed ids, only landlords hold them, the downgrade removes them and the upgrade restores them; an agency landlord's `/auth/me` lists them and a co-owner's in a self-managed workspace does not; `require` lets either permission through and audits a refusal under the first permission, naming the alternatives.

- [ ] **Step 1: Write the failing tests**

`backend/tests/integration/test_landlord_own_permissions.py` (new file):
```python
"""Migration 0012: landlords in an agency hold properties.manage_own and listings.manage_own."""

import asyncio
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import login_with_role, me
from tests.factories import create_self_managed_workspace, create_user
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito

pytestmark = pytest.mark.integration
BACKEND = Path(__file__).resolve().parents[2]
OWN = {"properties.manage_own", "listings.manage_own"}


async def _holders(engine: AsyncEngine) -> dict[str, set[str]]:
    """Permission key -> roles holding it, for the two `_own` permissions."""
    async with engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT p.key, r.key FROM permissions p "
                "LEFT JOIN role_permissions rp ON rp.permission_id = p.id "
                "LEFT JOIN roles r ON r.id = rp.role_id "
                "WHERE p.key IN ('properties.manage_own', 'listings.manage_own')"
            )
        )
        held: dict[str, set[str]] = {}
        for permission, role in rows:
            held.setdefault(permission, set()).update({role} if role else set())
        return held


async def test_only_landlords_hold_the_own_permissions(migrator_engine: AsyncEngine) -> None:
    assert await _holders(migrator_engine) == {
        "properties.manage_own": {"landlord"},
        "listings.manage_own": {"landlord"},
    }
    async with migrator_engine.connect() as conn:
        ids = dict(
            (
                await conn.execute(
                    text("SELECT key, id FROM permissions WHERE key LIKE '%.manage_own'")
                )
            ).all()
        )
    assert ids == {"properties.manage_own": 19, "listings.manage_own": 20}


async def test_downgrade_removes_the_own_permissions_and_upgrade_restores_them(
    migrated_db: dict[str, str], migrator_engine: AsyncEngine
) -> None:
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "migrations"))
    cfg.set_main_option("sqlalchemy.url", migrated_db["migrator"])
    await asyncio.to_thread(command.downgrade, cfg, "0011")
    assert await _holders(migrator_engine) == {}
    await asyncio.to_thread(command.upgrade, cfg, "head")
    assert await _holders(migrator_engine) == {
        "properties.manage_own": {"landlord"},
        "listings.manage_own": {"landlord"},
    }


async def test_agency_landlord_sees_the_own_permissions_in_me(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    await login_with_role(client, cognito, idp, migrator_engine, "landlord")
    assert OWN <= set((await me(client))["permissions"])


async def test_co_owner_in_a_self_managed_workspace_has_no_own_permissions(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    workspace, _ = await create_self_managed_workspace(
        migrator_engine, await create_user(migrator_engine)
    )
    await login_with_role(client, cognito, idp, migrator_engine, "landlord", workspace)
    permissions = set((await me(client))["permissions"])
    assert "properties.view" in permissions and permissions.isdisjoint(OWN)
```

Apply this change to the existing tests:
```diff
diff --git a/backend/tests/integration/test_auth_routes.py b/backend/tests/integration/test_auth_routes.py
index 840c51f..46d7023 100644
--- a/backend/tests/integration/test_auth_routes.py
+++ b/backend/tests/integration/test_auth_routes.py
@@ -49,7 +49,9 @@ async def test_invited_landlord_logs_in_and_membership_activates(
     assert body["permissions"] == [
         "applications.decide",
         "applications.view",
+        "listings.manage_own",
         "profile.view",
+        "properties.manage_own",
         "properties.set_approval",
         "properties.view",
         "tenancies.view",
diff --git a/backend/tests/integration/test_deps.py b/backend/tests/integration/test_deps.py
index c7abcc8..3334686 100644
--- a/backend/tests/integration/test_deps.py
+++ b/backend/tests/integration/test_deps.py
@@ -15,7 +15,12 @@ from app.auth import deps
 from app.auth.deps import Ctx, require
 from app.auth.oidc import RefreshRejected
 from tests.auth_helpers import make_session
-from tests.factories import create_agency, create_membership, create_user
+from tests.factories import (
+    create_agency,
+    create_membership,
+    create_self_managed_workspace,
+    create_user,
+)
 from tests.fakes import FakeIdentityProvider
 from tests.oidc_fakes import FakeCognito, FakeIssuer
 
@@ -34,6 +39,13 @@ async def invite(ctx: Ctx = Depends(require("staff.invite"))) -> dict[str, str]:
     return {"ok": "yes"}
 
 
+@probe.get("/probe/manage")
+async def manage(
+    ctx: Ctx = Depends(require("properties.manage", "properties.manage_own")),
+) -> dict[str, str]:
+    return {"role": ctx.role_key}
+
+
 @pytest.fixture
 async def c(app: FastAPI) -> AsyncIterator[AsyncClient]:
     app.include_router(probe)
@@ -565,3 +577,56 @@ async def test_waiter_with_a_still_valid_access_token_is_not_failed(
     c.cookies.set("session", sid)
     first, second = await asyncio.gather(c.get("/probe/view"), c.get("/probe/view"))
     assert first.status_code == second.status_code == 200
+
+
+async def _session_for(app: FastAPI, engine: AsyncEngine, agency: uuid.UUID, role: str) -> str:
+    sub = f"sub-{uuid.uuid4()}"
+    user = await create_user(engine, sub=sub)
+    membership = await create_membership(engine, agency, user, role)
+    sid, _ = await make_session(app, user_id=user, sub=sub, membership_id=membership)
+    return sid
+
+
+@pytest.mark.parametrize("role", ["agency_staff", "landlord"])
+async def test_require_accepts_any_of_the_given_permissions(
+    c: AsyncClient, app: FastAPI, migrator_engine: AsyncEngine, role: str
+) -> None:
+    agency = await create_agency(migrator_engine)
+    c.cookies.set("session", await _session_for(app, migrator_engine, agency, role))
+    r = await c.get("/probe/manage")
+    assert r.status_code == 200 and r.json() == {"role": role}
+
+
+async def test_require_with_alternatives_audits_the_refusal_under_the_first(
+    c: AsyncClient, app: FastAPI, migrator_engine: AsyncEngine
+) -> None:
+    agency = await create_agency(migrator_engine)
+    c.cookies.set("session", await _session_for(app, migrator_engine, agency, "tenant"))
+    r = await c.get("/probe/manage")
+    assert r.status_code == 403 and r.json()["type"] == "forbidden"
+    async with migrator_engine.connect() as conn:
+        row = (
+            await conn.execute(
+                text(
+                    "SELECT outcome, target_id, metadata FROM audit_log "
+                    "WHERE agency_id = :a AND action = 'permission.properties.manage'"
+                ),
+                {"a": agency},
+            )
+        ).one()
+    assert tuple(row) == (
+        "denied",
+        "properties.manage",
+        {"alternatives": ["properties.manage_own"]},
+    )
+
+
+async def test_own_permissions_do_not_apply_in_a_self_managed_workspace(
+    c: AsyncClient, app: FastAPI, migrator_engine: AsyncEngine
+) -> None:
+    """A co-owner holds the `landlord` role in someone's workspace: no `_own` permissions."""
+    workspace, _ = await create_self_managed_workspace(
+        migrator_engine, await create_user(migrator_engine)
+    )
+    c.cookies.set("session", await _session_for(app, migrator_engine, workspace, "landlord"))
+    assert (await c.get("/probe/manage")).status_code == 403
diff --git a/backend/tests/integration/test_reference_data.py b/backend/tests/integration/test_reference_data.py
index 93b2f2f..66a324a 100644
--- a/backend/tests/integration/test_reference_data.py
+++ b/backend/tests/integration/test_reference_data.py
@@ -41,11 +41,14 @@ EXPECTED = {
         "applications.decide",
         "people.view",
     },
+    # properties.manage_own and listings.manage_own: migration 0012.
     "landlord": {
         "profile.view",
         "properties.view",
         "properties.set_approval",
+        "properties.manage_own",
         "tenancies.view",
+        "listings.manage_own",
         "applications.view",
         "applications.decide",
     },
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/integration/test_landlord_own_permissions.py tests/integration/test_deps.py tests/integration/test_reference_data.py tests/integration/test_auth_routes.py -q`
Expected: FAIL. `test_deps.py` errors at collection with `TypeError: require() takes 1 positional argument but 2 were given`; `test_only_landlords_hold_the_own_permissions` fails (`{} != {...}`); `test_agency_landlord_sees_the_own_permissions_in_me`, `test_role_permission_matrix` and `test_invited_landlord_logs_in_and_membership_activates` fail on the missing keys.

- [ ] **Step 3: Write migration 0012**

`backend/migrations/versions/0012_landlord_own_properties.py` (new file):
```python
"""landlords manage their own properties: properties.manage_own and listings.manage_own

Revision ID: 0012
Revises: 0011
"""

from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None

OWN_PERMISSIONS = ("properties.manage_own", "listings.manage_own")

UPGRADE = [
    """
    INSERT INTO permissions (id, key, description)
      VALUES (19, 'properties.manage_own',
              'Add properties and edit the properties one is a landlord of')
    """,
    """
    INSERT INTO permissions (id, key, description)
      VALUES (20, 'listings.manage_own', 'Run the listings of properties one is a landlord of')
    """,
    f"""
    INSERT INTO role_permissions (role_id, permission_id)
      SELECT r.id, p.id FROM roles r, permissions p
      WHERE r.key = 'landlord' AND p.key IN {OWN_PERMISSIONS!r}
    """,  # noqa: S608 - constants only, no user input
]

DOWNGRADE = [
    f"""
    DELETE FROM role_permissions
      WHERE permission_id IN (SELECT id FROM permissions WHERE key IN {OWN_PERMISSIONS!r})
    """,  # noqa: S608 - constants only, no user input
    f"DELETE FROM permissions WHERE key IN {OWN_PERMISSIONS!r}",  # noqa: S608 - constants only
]


def upgrade() -> None:
    # One statement per call: asyncpg cannot run multiple commands in one execute.
    for stmt in UPGRADE:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in DOWNGRADE:
        op.execute(stmt)
```

- [ ] **Step 4: Drop `_own` outside agencies and accept alternatives in `require`**

```diff
diff --git a/backend/app/access/service.py b/backend/app/access/service.py
index 8082732..8ef8479 100644
--- a/backend/app/access/service.py
+++ b/backend/app/access/service.py
@@ -25,6 +25,15 @@ log = logging.getLogger(__name__)
 # Roles that must have TOTP enrolled (spec MFA rule); not an authorization gate. Also never
 # granted through `grant_membership`.
 ELEVATED_ROLES = frozenset({"agency_admin", "agency_staff", "owner_landlord"})
+# Migration 0012: a landlord in an agency may add properties and run listings, but only for the
+# properties they are a landlord of. Each agency-wide permission maps to its `_own` variant.
+OWN_PERMISSIONS = {
+    "properties.manage": "properties.manage_own",
+    "listings.manage": "listings.manage_own",
+}
+# Held only in an agency: in a self-managed workspace the owner already manages every property
+# and co-owners keep the rights they had (spec 2026-12-15: private-landlord workspaces unchanged).
+AGENCY_ONLY_PERMISSIONS = frozenset(OWN_PERMISSIONS.values())
 
 
 @dataclass(frozen=True)
@@ -85,6 +94,8 @@ async def load_active_membership(
     if m is None or m.user_id != user_id or m.status != MembershipStatus.active:
         return None
     perms = await repo.permissions_for_role(session, m.role_key)
+    if m.agency_kind != "agency":
+        perms = perms - AGENCY_ONLY_PERMISSIONS
     return ActiveMembership(m.id, m.agency_id, m.agency_name, m.agency_kind, m.role_key, perms)
 
 
diff --git a/backend/app/auth/deps.py b/backend/app/auth/deps.py
index 2433c95..354ed85 100644
--- a/backend/app/auth/deps.py
+++ b/backend/app/auth/deps.py
@@ -362,9 +362,13 @@ async def require_user(
     return UserCtx(user_id=auth.user_id, db=db, auth=auth)
 
 
-def require(permission: str) -> Callable[..., Awaitable[Ctx]]:
+def require(permission: str, *alternatives: str) -> Callable[..., Awaitable[Ctx]]:
+    """The caller must hold `permission` or one of `alternatives` (for example an `_own`
+    variant). A refusal is audited under the first permission, naming the alternatives."""
+    accepted = frozenset((permission, *alternatives))
+
     async def dependency(ctx: Ctx = Depends(get_ctx)) -> Ctx:
-        if permission not in ctx.permissions:
+        if accepted.isdisjoint(ctx.permissions):
             await audit(
                 ctx.db,
                 agency_id=ctx.agency_id,
@@ -373,6 +377,7 @@ def require(permission: str) -> Callable[..., Awaitable[Ctx]]:
                 outcome="denied",
                 target_type="permission",
                 target_id=permission,
+                metadata={"alternatives": list(alternatives)} if alternatives else None,
             )
             await ctx.db.commit()
             raise Forbidden()
```

- [ ] **Step 5: Run the tests and the gate**

Run: `uv run pytest tests/integration/test_landlord_own_permissions.py tests/integration/test_deps.py tests/integration/test_reference_data.py tests/integration/test_auth_routes.py tests/integration/test_migrations_nonsuperuser.py tests/integration/test_migrations_roundtrip.py tests/isolation -q && uv run ruff check . && uv run ruff format --check . && uv run mypy app`
Expected: PASS (the isolation matrix is unchanged at this point: no route accepts the `_own` permissions yet, and its permission pin ignores keys outside its lettings set).

- [ ] **Step 6: Commit**

```bash
git add backend/migrations/versions/0012_landlord_own_properties.py backend/app/access/service.py backend/app/auth/deps.py backend/tests/integration/test_landlord_own_permissions.py backend/tests/integration/test_deps.py backend/tests/integration/test_reference_data.py backend/tests/integration/test_auth_routes.py
git commit -m "feat(access): properties.manage_own and listings.manage_own for landlords in an agency" -m "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task L-2: Landlords add and edit their own properties; agency-only property actions stay refused

**Depends on:** L-1.

**Files:**
- Create: `backend/app/access/own.py`
- Modify: `backend/app/properties/router.py` (after `_invite_limit`, line 23; `create_property`, lines 45-48; `update_property`, lines 71-74), `backend/app/properties/service.py` (imports, line 7; constants after `OWNER_STAYS_PRIMARY`, line 68; `create_property`, lines 108-117; `update_property`, lines 146-147)
- Test (create): `backend/tests/integration/test_landlord_own_properties_api.py`
- Test (modify): `backend/tests/integration/test_properties_api.py` (`test_landlord_sees_only_own_properties`, lines 308-311; `test_bearer_landlord_resolver_and_denial`, line 401), `backend/tests/isolation/test_isolation_matrix.py` (after `LANDLORD_ONLY_ROUTES`, line 488; `_assert_records_unreachable`, line 798; `test_property_creation_stays_in_the_callers_agency`, lines 923-925)

**Interfaces:**
- Consumes: `OWN_PERMISSIONS` and `require(permission, *alternatives)` (L-1); `app.access.resources.require_resource`; `app.access.service.audit`; `PropertyResolver` (unchanged); `_invalid`, `get_property_for_update`, `repo.add_landlord`.
- Produces:
  - `app.access.own.acts_as_own(ctx: Ctx, agency_wide: str) -> bool`
  - `app.access.own.require_own_resource(ctx: Ctx, kind: str, resource_id: UUID, *, agency_wide: str, action: str) -> None` (async)
  - `app.properties.service.OWN_LANDLORD = "You are the landlord of properties you add"`, `OWN_AUTHORITY = "Properties you add start with you deciding applications"`
  - `POST /api/v1/properties` and `PATCH /api/v1/properties/{property_id}`: `require("properties.manage", "properties.manage_own")`
  - Matrix helpers: `OWN_VARIANT: dict[str, str]`, `OWN_ROUTES: set[tuple[str, str]]`, `_accepted(method: str, path: str, permission: str) -> set[str]`

What this task proves: a landlord adds a property and is its only, primary landlord with `approval_authority` `landlord`, audited as `property.create` and `property.landlord_add` with the landlord as actor; another landlord or `agency` authority is a 422 with the exact messages and nothing is created or invited; a landlord edits their own property and gets 404 (audited, `not_landlord`) on another landlord's; archive and the three landlord routes stay 403 (audited) while the approval setting still works; agency admin and staff see and edit the landlord's property; the matrix still holds for every role.

- [ ] **Step 1: Write the failing tests**

`backend/tests/integration/test_landlord_own_properties_api.py` (new file):
```python
"""A landlord in an agency adds and edits their own properties (spec 2026-12-15)."""

from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import bearer_for_role, login_with_role
from tests.factories import (
    audit_rows,
    create_landlord_link,
    create_membership,
    create_property,
    create_user,
)
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito, FakeIssuer

pytestmark = pytest.mark.integration


def _body(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "address_line1": "7 Mill Lane",
        "town": "York",
        "postcode": "yo1 7aa",
        "jurisdiction": "england",
        "property_type": "house",
        "bedrooms": 3,
        "bathrooms": 1,
        "furnishing": "unfurnished",
    }
    body.update(overrides)
    return body


@pytest.fixture
async def landlord(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> dict[str, Any]:
    me = await login_with_role(client, cognito, idp, migrator_engine, "landlord")
    me["h"] = {"X-CSRF-Token": me["csrf"]}
    return me


async def _property_ids(engine: AsyncEngine, agency: UUID) -> set[UUID]:
    async with engine.connect() as conn:
        rows = await conn.execute(
            text("SELECT id FROM properties WHERE agency_id = :a"), {"a": agency}
        )
        return {r[0] for r in rows}


async def _town(engine: AsyncEngine, property_id: UUID) -> str:
    async with engine.connect() as conn:
        town: str = (
            await conn.execute(
                text("SELECT town FROM properties WHERE id = :p"), {"p": property_id}
            )
        ).scalar_one()
    return town


async def test_landlord_adds_a_property_and_becomes_its_primary_landlord(
    client: AsyncClient, landlord: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    r = await client.post("/api/v1/properties", headers=landlord["h"], json=_body())
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["postcode"] == "YO1 7AA" and body["approval_authority"] == "landlord"
    assert [(lo["user_id"], lo["is_primary"], lo["email"]) for lo in body["landlords"]] == [
        (str(landlord["user"]), True, None)
    ]
    assert body["landlords"][0]["membership_status"] == "active"
    assert body["can_manage"] is False and body["can_set_approval"] is True
    listed = (await client.get("/api/v1/properties")).json()["items"]
    assert [i["id"] for i in listed] == [body["id"]]
    rows = [
        (a["action"], a["outcome"], a["metadata"], a["actor_user_id"])
        for a in await audit_rows(migrator_engine, landlord["agency"])
        if a["target_id"] == body["id"]
    ]
    assert rows == [
        ("property.create", "allowed", {"approval_authority": "landlord"}, landlord["user"]),
        (
            "property.landlord_add",
            "allowed",
            {"landlord_user_id": str(landlord["user"]), "invited": False},
            landlord["user"],
        ),
    ]


async def test_landlord_may_send_an_explicit_null_landlord_and_landlord_authority(
    client: AsyncClient, landlord: dict[str, Any]
) -> None:
    r = await client.post(
        "/api/v1/properties",
        headers=landlord["h"],
        json=_body(landlord=None, approval_authority="landlord"),
    )
    assert r.status_code == 201, r.text


@pytest.mark.parametrize(
    "landlord_field",
    [
        "existing",
        {"invite": {"email": "someone-else@example.com", "full_name": "Someone Else"}},
    ],
)
async def test_landlord_cannot_name_another_landlord(
    client: AsyncClient,
    landlord: dict[str, Any],
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    landlord_field: Any,
) -> None:
    if landlord_field == "existing":
        other = await create_user(migrator_engine)
        await create_membership(migrator_engine, landlord["agency"], other, "landlord")
        landlord_field = {"user_id": str(other)}
    invited_before = dict(idp.users)
    r = await client.post(
        "/api/v1/properties", headers=landlord["h"], json=_body(landlord=landlord_field)
    )
    assert r.status_code == 422, r.text
    assert r.json()["errors"] == [
        {"loc": ["body", "landlord"], "msg": "You are the landlord of properties you add"}
    ]
    assert await _property_ids(migrator_engine, landlord["agency"]) == set()
    assert idp.users == invited_before  # no invite was sent


async def test_landlord_cannot_hand_decisions_to_the_agency(
    client: AsyncClient, landlord: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    r = await client.post(
        "/api/v1/properties", headers=landlord["h"], json=_body(approval_authority="agency")
    )
    assert r.status_code == 422, r.text
    assert r.json()["errors"] == [
        {
            "loc": ["body", "approval_authority"],
            "msg": "Properties you add start with you deciding applications",
        }
    ]
    assert await _property_ids(migrator_engine, landlord["agency"]) == set()


async def test_landlord_edits_own_property_and_gets_404_on_another_landlords(
    client: AsyncClient, landlord: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    agency = landlord["agency"]
    mine, theirs = (
        await create_property(migrator_engine, agency),
        await create_property(migrator_engine, agency),
    )
    other = await create_user(migrator_engine)
    await create_membership(migrator_engine, agency, other, "landlord")
    await create_landlord_link(migrator_engine, agency, mine, landlord["user"])
    await create_landlord_link(migrator_engine, agency, theirs, other)

    r = await client.patch(
        f"/api/v1/properties/{mine}", headers=landlord["h"], json={"town": "Leeds"}
    )
    assert r.status_code == 200, r.text
    assert r.json()["town"] == "Leeds"
    updated = await audit_rows(migrator_engine, agency, "property.update")
    assert [(u["outcome"], u["target_id"]) for u in updated] == [("allowed", str(mine))]

    for target in (theirs, uuid4()):
        r = await client.patch(
            f"/api/v1/properties/{target}", headers=landlord["h"], json={"town": "Hacked"}
        )
        assert r.status_code == 404 and r.json()["type"] == "not-found"
    assert await _town(migrator_engine, theirs) == "London"
    denied = [
        (d["target_id"], d["metadata"])
        for d in await audit_rows(migrator_engine, agency, "property.update")
        if d["outcome"] == "denied"
    ]
    assert denied[0] == (str(theirs), {"reason": "not_landlord"}) and len(denied) == 2


async def test_landlord_cannot_archive_or_change_landlords_of_own_property(
    client: AsyncClient, landlord: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    """These stay with the agency: 403 with a denied audit row, nothing changes. The approval
    setting stays with the landlord."""
    agency = landlord["agency"]
    prop = await create_property(migrator_engine, agency, approval_authority="landlord")
    co = await create_user(migrator_engine)
    await create_membership(migrator_engine, agency, co, "landlord")
    await create_landlord_link(migrator_engine, agency, prop, landlord["user"])
    await create_landlord_link(migrator_engine, agency, prop, co, is_primary=False)
    base = f"/api/v1/properties/{prop}"
    h = landlord["h"]
    refused = [
        await client.post(f"{base}/archive", headers=h),
        await client.post(f"{base}/landlords", headers=h, json={"user_id": str(co)}),
        await client.delete(f"{base}/landlords/{co}", headers=h),
        await client.put(f"{base}/landlords/{co}/primary", headers=h),
    ]
    assert [(r.status_code, r.json()["type"]) for r in refused] == [(403, "forbidden")] * 4
    denied = await audit_rows(migrator_engine, agency, "permission.properties.manage")
    assert len(denied) == 4 and {d["outcome"] for d in denied} == {"denied"}
    detail = (await client.get(base)).json()
    assert detail["archived_at"] is None
    assert [(lo["user_id"], lo["is_primary"]) for lo in detail["landlords"]] == [
        (str(landlord["user"]), True),
        (str(co), False),
    ]
    r = await client.put(
        f"{base}/approval-authority", headers=h, json={"approval_authority": "agency"}
    )
    assert r.status_code == 200 and r.json()["approval_authority"] == "agency"


async def test_agency_staff_see_and_edit_a_property_a_landlord_added(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    landlord = await bearer_for_role(issuer, idp, migrator_engine, "landlord")
    agency = landlord["agency"]
    r = await client.post("/api/v1/properties", headers=landlord["headers"], json=_body())
    assert r.status_code == 201, r.text  # bearer requests need no CSRF token
    prop = r.json()["id"]
    for role in ("agency_admin", "agency_staff"):
        staff = await bearer_for_role(issuer, idp, migrator_engine, role, agency)
        listed = await client.get("/api/v1/properties", headers=staff["headers"])
        assert prop in {i["id"] for i in listed.json()["items"]}
        detail = await client.get(f"/api/v1/properties/{prop}", headers=staff["headers"])
        assert detail.json()["can_manage"] is True
        assert detail.json()["landlords"][0]["user_id"] == str(landlord["user"])
        r = await client.patch(
            f"/api/v1/properties/{prop}", headers=staff["headers"], json={"bedrooms": 4}
        )
        assert r.status_code == 200 and r.json()["bedrooms"] == 4
```

Apply this change to the existing tests (two landlord expectations reversed by the spec, and the matrix taught that `POST /properties` and `PATCH /properties/{id}` accept `properties.manage_own`):
```diff
diff --git a/backend/tests/integration/test_properties_api.py b/backend/tests/integration/test_properties_api.py
index eb94021..37f837c 100644
--- a/backend/tests/integration/test_properties_api.py
+++ b/backend/tests/integration/test_properties_api.py
@@ -305,10 +305,10 @@ async def test_landlord_sees_only_own_properties(
     assert {lo["email"] for lo in detail["landlords"]} == {None}  # no co-landlord emails
     assert (await client.get(f"/api/v1/properties/{theirs}")).status_code == 404
     assert (await client.get(f"/api/v1/properties/{uuid4()}")).status_code == 404
-    r = await client.patch(
-        f"/api/v1/properties/{mine}", headers={"X-CSRF-Token": me["csrf"]}, json={"town": "X"}
+    r = await client.post(
+        f"/api/v1/properties/{mine}/archive", headers={"X-CSRF-Token": me["csrf"]}
     )
-    assert r.status_code == 403
+    assert r.status_code == 403  # archiving stays with the agency (properties.manage)
     denied = await audit_rows(migrator_engine, agency, "permission.properties.manage")
     assert denied and denied[-1]["outcome"] == "denied"
 
@@ -398,7 +398,8 @@ async def test_bearer_landlord_resolver_and_denial(
     r = await client.post(
         "/api/v1/properties", headers=a["headers"], json=_body({"user_id": str(existing)})
     )
-    assert r.status_code == 403
+    assert r.status_code == 422  # a landlord adds properties only as their own landlord
+    assert r.json()["errors"][0]["loc"] == ["body", "landlord"]
 
 
 async def test_csrf_required_for_cookie_writes(
diff --git a/backend/tests/isolation/test_isolation_matrix.py b/backend/tests/isolation/test_isolation_matrix.py
index 6aff39a..22c3550 100644
--- a/backend/tests/isolation/test_isolation_matrix.py
+++ b/backend/tests/isolation/test_isolation_matrix.py
@@ -487,6 +487,25 @@ RECORD_ENDPOINTS: list[tuple[str, str, Any, str]] = [
 # Record routes answered only for a landlord of the property (agency roles get 404 too).
 LANDLORD_ONLY_ROUTES = {"/api/v1/properties/{property}/access"}
 
+# Routes that also accept the `_own` variant of their permission (migration 0012): a landlord
+# reaches them for their own properties, so against anyone else's records they get 404.
+OWN_VARIANT = {
+    "properties.manage": "properties.manage_own",
+    "listings.manage": "listings.manage_own",
+}
+OWN_ROUTES = {
+    ("POST", "/api/v1/properties"),
+    ("PATCH", "/api/v1/properties/{property}"),
+}
+
+
+def _accepted(method: str, path: str, permission: str) -> set[str]:
+    """The permissions a route accepts: its own, plus the `_own` variant on OWN_ROUTES."""
+    if (method, path) in OWN_ROUTES:
+        return {permission, OWN_VARIANT[permission]}
+    return {permission}
+
+
 # Collection routes: lists are checked by the list tests, creation by the creation test.
 LIST_ENDPOINTS: list[tuple[str, str, str]] = [
     ("/api/v1/properties", "properties.view", "property_id"),
@@ -795,7 +814,8 @@ async def _assert_records_unreachable(
     for method, path, body, permission in RECORD_ENDPOINTS:
         r = await client.request(method, _fill(path, world_b), headers=h, json=_fill(body, world_b))
         got[(method, path)] = _problem(r)
-        expected[(method, path)] = NOT_FOUND if permission in permissions else FORBIDDEN
+        allowed = _accepted(method, path, permission) & permissions
+        expected[(method, path)] = NOT_FOUND if allowed else FORBIDDEN
     assert got == expected
     assert await _snapshot(engine, world_b) == before
     assert idp.users == invited_before and idp.disabled == []  # no invite, no disable
@@ -921,8 +941,10 @@ async def test_property_creation_stays_in_the_callers_agency(
     permissions = await _role_permissions(migrator_engine, role)
     before = await _snapshot(migrator_engine, world_b)
     for method, path, body, permission in CREATE_ENDPOINTS:
+        if permission not in permissions:  # a landlord adds a property as its own landlord
+            body = {k: v for k, v in body.items() if k != "landlord"}
         r = await client.request(method, path, headers=h, json=body)
-        if permission in permissions:
+        if _accepted(method, path, permission) & permissions:
             assert r.status_code == 201, r.text
             created = r.json()["id"]
         else:
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/integration/test_landlord_own_properties_api.py tests/integration/test_properties_api.py tests/isolation/test_isolation_matrix.py -q`
Expected: FAIL, 14 tests: every test in the new file except `test_landlord_cannot_archive_or_change_landlords_of_own_property` (403 instead of 201, 200 or 422; that one is a guard and passes before and after), `test_bearer_landlord_resolver_and_denial` (403 != 422), and the `landlord-cookie` and `landlord-bearer` cases of `test_lettings_records_of_other_agency_are_unreachable`, `test_records_of_a_self_managed_workspace_are_unreachable` and `test_property_creation_stays_in_the_callers_agency`.

- [ ] **Step 3: Add the own-record check**

`backend/app/access/own.py` (new file):
```python
"""Landlords acting on their own properties through an `_own` permission (migration 0012).

A route that accepts `properties.manage_own` or `listings.manage_own` relies on the resolvers
for the per-record rule: without the agency-wide permission a caller only sees the properties
(and their listings) they are a landlord of. `require_own_resource` adds the audit row for a
refused attempt, so a landlord reaching for someone else's record leaves the same trail as any
other denial.
"""

from uuid import UUID

from app.access.resources import require_resource
from app.access.service import OWN_PERMISSIONS, audit
from app.auth.deps import Ctx
from app.core.errors import NotFound


def acts_as_own(ctx: Ctx, agency_wide: str) -> bool:
    """True when the caller reaches the route only through the `_own` variant."""
    return not ctx.has(agency_wide) and ctx.has(OWN_PERMISSIONS[agency_wide])


async def require_own_resource(
    ctx: Ctx, kind: str, resource_id: UUID, *, agency_wide: str, action: str
) -> None:
    """`require_resource`, plus a committed denied audit row when a caller acting through the
    `_own` permission is refused. Call it before any write in the request."""
    try:
        await require_resource(ctx, kind, resource_id)
    except NotFound:
        if acts_as_own(ctx, agency_wide):
            await audit(
                ctx.db,
                agency_id=ctx.agency_id,
                actor_user_id=ctx.user_id,
                action=action,
                outcome="denied",
                target_type=kind,
                target_id=str(resource_id),
                metadata={"reason": "not_landlord"},
            )
            await ctx.db.commit()
        raise
```

- [ ] **Step 4: Accept `properties.manage_own` on add and edit; the landlord branch of `create_property`**

```diff
diff --git a/backend/app/properties/router.py b/backend/app/properties/router.py
index f7a92da..94a2bba 100644
--- a/backend/app/properties/router.py
+++ b/backend/app/properties/router.py
@@ -21,6 +21,9 @@ from app.properties.schemas import (
 router = APIRouter(prefix="/api/v1/properties", tags=["properties"])
 # Creating a property or adding a landlord may send a Cognito invite.
 _invite_limit = Depends(rate_limit("invite", "rate_limit_invite_per_minute"))
+# Adding and editing: agency-wide, or a landlord for their own properties (the resolver keeps
+# them to those). Archiving and landlord changes stay with `properties.manage` alone.
+_manage_or_own = require("properties.manage", "properties.manage_own")
 
 
 @router.get("", response_model=Page[PropertyListItem])
@@ -44,7 +47,7 @@ async def list_properties(
 
 @router.post("", response_model=PropertyOut, status_code=201, dependencies=[_invite_limit])
 async def create_property(
-    body: PropertyIn, request: Request, ctx: Ctx = Depends(require("properties.manage"))
+    body: PropertyIn, request: Request, ctx: Ctx = Depends(_manage_or_own)
 ) -> PropertyOut:
     property_id = await service.create_property(ctx, request.app.state.idp, body)
     out = await service.get_property_detail(ctx, property_id)
@@ -70,7 +73,7 @@ async def get_property_access(
 
 @router.patch("/{property_id}", response_model=PropertyOut)
 async def update_property(
-    property_id: UUID, body: PropertyUpdate, ctx: Ctx = Depends(require("properties.manage"))
+    property_id: UUID, body: PropertyUpdate, ctx: Ctx = Depends(_manage_or_own)
 ) -> PropertyOut:
     await service.update_property(ctx, property_id, body)
     out = await service.get_property_detail(ctx, property_id)
diff --git a/backend/app/properties/service.py b/backend/app/properties/service.py
index a0c65ae..d6b0d8e 100644
--- a/backend/app/properties/service.py
+++ b/backend/app/properties/service.py
@@ -4,6 +4,7 @@ from uuid import UUID
 from fastapi.exceptions import RequestValidationError
 from sqlalchemy import Select
 
+from app.access.own import acts_as_own, require_own_resource
 from app.access.resources import require_resource, visible_ids
 from app.access.service import audit, invite_member
 from app.auth.deps import Ctx
@@ -66,6 +67,9 @@ def _invalid(field: str, message: str, value: object) -> RequestValidationError:
 SELF_MANAGED_AUTHORITY = "In your own workspace the landlord always decides"
 OWN_EMAIL_INVITE = "You already manage this property as its owner, so invite someone else"
 OWNER_STAYS_PRIMARY = "You manage this property, so you stay its main landlord"
+# A landlord adding a property in an agency (properties.manage_own, spec 2026-12-15).
+OWN_LANDLORD = "You are the landlord of properties you add"
+OWN_AUTHORITY = "Properties you add start with you deciding applications"
 
 
 def _not_archived(row: PropertyRow) -> None:
@@ -108,13 +112,19 @@ async def _resolve_landlord(
 async def create_property(ctx: Ctx, idp: IdentityProvider, body: PropertyIn) -> UUID:
     """In an agency the given landlord is the primary one. In a self-managed workspace the
     owner is always the primary landlord (a given landlord becomes a co-owner) and the
-    landlord always decides (clarification 4)."""
+    landlord always decides (clarification 4). A landlord adding a property in an agency
+    (`properties.manage_own`) becomes its only, primary landlord and decides its applications."""
     self_managed = ctx.agency_kind == "self_managed"
+    own = acts_as_own(ctx, "properties.manage")
+    if own and body.landlord is not None:
+        raise _invalid("landlord", OWN_LANDLORD, None)
+    if own and body.approval_authority != "landlord":
+        raise _invalid("approval_authority", OWN_AUTHORITY, body.approval_authority)
     if self_managed and body.approval_authority != "landlord":
         raise _invalid("approval_authority", SELF_MANAGED_AUTHORITY, body.approval_authority)
-    if body.landlord is None and not self_managed:
+    if body.landlord is None and not (self_managed or own):
         raise _invalid("landlord", "Field required", None)
-    landlords: list[tuple[UUID, bool]] = [(ctx.user_id, False)] if self_managed else []
+    landlords: list[tuple[UUID, bool]] = [(ctx.user_id, False)] if self_managed or own else []
     if body.landlord is not None:
         landlord_id, invited = await _resolve_landlord(ctx, idp, body.landlord)
         if landlord_id != ctx.user_id or not self_managed:
@@ -144,6 +154,9 @@ async def create_property(ctx: Ctx, idp: IdentityProvider, body: PropertyIn) ->
 
 
 async def update_property(ctx: Ctx, property_id: UUID, body: PropertyUpdate) -> None:
+    await require_own_resource(
+        ctx, KIND, property_id, agency_wide="properties.manage", action="property.update"
+    )
     row = await get_property_for_update(ctx, property_id)
     _not_archived(row)
     values = body.model_dump(exclude_unset=True)
```

- [ ] **Step 5: Run the tests and the gate**

Run: `uv run pytest tests/integration/test_landlord_own_properties_api.py tests/integration/test_properties_api.py tests/integration/test_property_landlords_api.py tests/integration/test_self_managed_properties_api.py tests/isolation -q && uv run ruff check . && uv run ruff format --check . && uv run mypy app`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add backend/app/access/own.py backend/app/properties/router.py backend/app/properties/service.py backend/tests/integration/test_landlord_own_properties_api.py backend/tests/integration/test_properties_api.py backend/tests/isolation/test_isolation_matrix.py
git commit -m "feat(properties): landlords in an agency add and edit their own properties" -m "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task L-3: Landlords run the listings of their own properties

**Depends on:** L-2.

**Files:**
- Modify: `backend/app/listings/router.py` (`_manage`, line 21; `get_listing`, line 66), `backend/app/listings/service.py` (imports, line 10; `_locked`, lines 74-76; `create_listing`, line 88; every `_locked` call, lines 105, 136, 170, 186, 243, 267, 283; `complete_photo`, line 215; new `view_listing` before `get_listing_detail`, line 353), `backend/app/listings/resolver.py` (docstring, lines 11-12)
- Test (create): `backend/tests/integration/test_landlord_own_listings_api.py`
- Test (modify): `backend/tests/integration/test_listings_api.py` (imports, line 14; `test_roles_without_listings_manage_are_denied_and_audited`, lines 255-260), `backend/tests/isolation/test_isolation_matrix.py` (`OWN_ROUTES`; `test_lettings_lists_never_show_other_agency`, line 993)

**Interfaces:**
- Consumes: `require_own_resource` (L-2); `ListingResolver` (unchanged rule); `get_property_for_update`; matrix `OWN_ROUTES`, `_accepted` (L-2); test helpers `create_listing`, `create_listing_photo`, `image_bytes`, fixture `media: FakeMediaStore`.
- Produces:
  - Every route in `app/listings/router.py`: `require("listings.manage", "listings.manage_own")`
  - `app.listings.service._visible(ctx: Ctx, listing_id: UUID, action: str) -> None` (async)
  - `app.listings.service._locked(ctx: Ctx, listing_id: UUID, action: str) -> repo.ListingRow` (async; gains `action`)
  - `app.listings.service.view_listing(ctx: Ctx, media: MediaStore, listing_id: UUID) -> ListingOut` (async)
  - `OWN_ROUTES` covers `GET /api/v1/listings` and every record route whose permission is `listings.manage`

What this task proves: a landlord creates, edits, photographs (upload, reorder, delete), publishes and closes a listing on their own property, every step audited with them as actor; all nine listing routes answer 404 on another landlord's listing or property, each with its own denied audit row and nothing changed; `GET /listings` shows only their own; agency staff list, edit and close the landlord's listing.

- [ ] **Step 1: Write the failing tests**

`backend/tests/integration/test_landlord_own_listings_api.py` (new file):
```python
"""A landlord in an agency runs the listings of their own properties (spec 2026-12-15)."""

from datetime import date
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import bearer_for_role, login_with_role
from tests.factories import (
    audit_rows,
    create_landlord_link,
    create_listing,
    create_listing_photo,
    create_membership,
    create_property,
    create_user,
)
from tests.fakes import FakeIdentityProvider, FakeMediaStore
from tests.image_factory import image_bytes
from tests.oidc_fakes import FakeCognito, FakeIssuer

pytestmark = pytest.mark.integration
AVAILABLE = date(2027, 1, 15)
LISTING_BODY = {
    "headline": "Three-bed house by the river",
    "description": "A family house with a garden.",
    "area_label": "Bishopthorpe",
    "rent_pence": 125000,
    "rent_frequency": "monthly",
    "available_from": AVAILABLE.isoformat(),
    "accepting_applications": True,
}


@pytest.fixture
async def landlord(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> dict[str, Any]:
    me = await login_with_role(client, cognito, idp, migrator_engine, "landlord")
    me["h"] = {"X-CSRF-Token": me["csrf"]}
    return me


async def _own_property(engine: AsyncEngine, agency: UUID, user: UUID) -> UUID:
    prop = await create_property(engine, agency)
    await create_landlord_link(engine, agency, prop, user)
    return prop


async def _other_landlords_property(engine: AsyncEngine, agency: UUID) -> UUID:
    other = await create_user(engine)
    await create_membership(engine, agency, other, "landlord")
    return await _own_property(engine, agency, other)


async def _listing_row(engine: AsyncEngine, listing: UUID) -> tuple[str, str]:
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text("SELECT status, headline FROM listings WHERE id = :l"), {"l": listing}
            )
        ).one()
    return row[0], row[1]


async def _upload(
    client: AsyncClient, h: dict[str, str], media: FakeMediaStore, agency: UUID, listing: str
) -> str:
    start = await client.post(f"/api/v1/listings/{listing}/photos", headers=h)
    assert start.status_code == 201, start.text
    photo: str = start.json()["photo_id"]
    await media.put(f"uploads/{agency}/{photo}", image_bytes(), "image/jpeg")
    done = await client.post(f"/api/v1/listings/{listing}/photos/{photo}/complete", headers=h)
    assert done.status_code == 200 and done.json()["status"] == "ready", done.text
    return photo


async def test_landlord_runs_the_whole_listing_lifecycle_on_own_property(
    client: AsyncClient,
    landlord: dict[str, Any],
    migrator_engine: AsyncEngine,
    media: FakeMediaStore,
) -> None:
    agency, h = landlord["agency"], landlord["h"]
    prop = await _own_property(migrator_engine, agency, landlord["user"])

    created = await client.post(f"/api/v1/properties/{prop}/listing", headers=h, json=LISTING_BODY)
    assert created.status_code == 201, created.text
    listing = created.json()["id"]
    assert (await client.get(f"/api/v1/listings/{listing}")).json()["status"] == "draft"
    edited = await client.patch(
        f"/api/v1/listings/{listing}", headers=h, json={"headline": "Family house by the river"}
    )
    assert edited.status_code == 200 and edited.json()["headline"] == "Family house by the river"
    first = await _upload(client, h, media, agency, listing)
    second = await _upload(client, h, media, agency, listing)
    order = await client.put(
        f"/api/v1/listings/{listing}/photos/order", headers=h, json={"photo_ids": [second, first]}
    )
    assert order.status_code == 200, order.text
    removed = await client.delete(f"/api/v1/listings/{listing}/photos/{first}", headers=h)
    assert removed.status_code == 204
    published = await client.post(f"/api/v1/listings/{listing}/publish", headers=h)
    assert published.status_code == 200 and published.json()["status"] == "published"
    slug = published.json()["slug"]
    assert media.keys(f"public/{slug}/") == {
        f"public/{slug}/{second}/large.webp",
        f"public/{slug}/{second}/thumb.webp",
    }
    closed = await client.post(f"/api/v1/listings/{listing}/close", headers=h)
    assert closed.status_code == 200 and closed.json()["status"] == "closed"

    rows = [
        (a["action"], a["outcome"], a["actor_user_id"])
        for a in await audit_rows(migrator_engine, agency)
        if a["target_id"] == listing
    ]
    assert rows == [
        (action, "allowed", landlord["user"])
        for action in (
            "listing.create",
            "listing.update",
            "listing.photo_add",
            "listing.photo_add",
            "listing.update",
            "listing.photo_remove",
            "listing.publish",
            "listing.close",
        )
    ]


async def test_landlord_gets_404_on_another_landlords_listing_and_each_attempt_is_audited(
    client: AsyncClient, landlord: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    agency, h = landlord["agency"], landlord["h"]
    theirs = await _other_landlords_property(migrator_engine, agency)
    listing = await create_listing(migrator_engine, agency, theirs, available_from=AVAILABLE)
    photo = await create_listing_photo(migrator_engine, agency, listing)
    base = f"/api/v1/listings/{listing}"
    responses = [
        await client.get(base),
        await client.patch(base, headers=h, json={"headline": "Hacked"}),
        await client.post(f"{base}/publish", headers=h),
        await client.post(f"{base}/close", headers=h),
        await client.post(f"{base}/photos", headers=h),
        await client.post(f"{base}/photos/{photo}/complete", headers=h),
        await client.put(f"{base}/photos/order", headers=h, json={"photo_ids": [str(photo)]}),
        await client.delete(f"{base}/photos/{photo}", headers=h),
        await client.post(f"/api/v1/properties/{theirs}/listing", headers=h, json=LISTING_BODY),
    ]
    assert [(r.status_code, r.json()["type"]) for r in responses] == [(404, "not-found")] * 9
    assert await _listing_row(migrator_engine, listing) == (
        "draft",
        "Bright two-bed flat near the river",
    )
    denied = [
        (d["action"], d["target_type"], d["target_id"], d["metadata"])
        for d in await audit_rows(migrator_engine, agency)
        if d["outcome"] == "denied"
    ]
    on_listing = [
        (action, "listing", str(listing), {"reason": "not_landlord"})
        for action in (
            "listing.view",
            "listing.update",
            "listing.publish",
            "listing.close",
            "listing.photo_add",
            "listing.photo_add",
            "listing.update",
            "listing.photo_remove",
        )
    ]
    assert denied == [
        *on_listing,
        ("listing.create", "property", str(theirs), {"reason": "not_landlord"}),
    ]


async def test_landlord_lists_only_the_listings_of_own_properties(
    client: AsyncClient, landlord: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    agency = landlord["agency"]
    mine = await _own_property(migrator_engine, agency, landlord["user"])
    theirs = await _other_landlords_property(migrator_engine, agency)
    own_listing = await create_listing(migrator_engine, agency, mine)
    await create_listing(migrator_engine, agency, theirs)
    listed = (await client.get("/api/v1/listings")).json()["items"]
    assert [i["id"] for i in listed] == [str(own_listing)]
    filtered = (await client.get(f"/api/v1/listings?property_id={theirs}")).json()["items"]
    assert filtered == []


async def test_agency_staff_see_edit_and_close_a_landlords_listing(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    landlord = await bearer_for_role(issuer, idp, migrator_engine, "landlord")
    agency = landlord["agency"]
    prop = await _own_property(migrator_engine, agency, landlord["user"])
    created = await client.post(
        f"/api/v1/properties/{prop}/listing", headers=landlord["headers"], json=LISTING_BODY
    )
    assert created.status_code == 201, created.text
    listing = created.json()["id"]
    staff = await bearer_for_role(issuer, idp, migrator_engine, "agency_staff", agency)
    listed = (await client.get("/api/v1/listings", headers=staff["headers"])).json()["items"]
    assert listing in {i["id"] for i in listed}
    r = await client.patch(
        f"/api/v1/listings/{listing}", headers=staff["headers"], json={"headline": "Edited"}
    )
    assert r.status_code == 200 and r.json()["headline"] == "Edited"
    r = await client.post(f"/api/v1/listings/{listing}/close", headers=staff["headers"])
    assert r.status_code == 200 and r.json()["status"] == "closed"
```

Apply this change to the existing tests (the "no listing permission" case becomes a tenant, and the matrix learns the listing routes):
```diff
diff --git a/backend/tests/integration/test_listings_api.py b/backend/tests/integration/test_listings_api.py
index 05d7c33..739a1b3 100644
--- a/backend/tests/integration/test_listings_api.py
+++ b/backend/tests/integration/test_listings_api.py
@@ -11,7 +11,6 @@ from tests.auth_helpers import bearer_for_role, login_with_role
 from tests.factories import (
     audit_rows,
     create_agency,
-    create_landlord_link,
     create_listing,
     create_listing_photo,
     create_property,
@@ -252,12 +251,13 @@ async def test_roles_without_listings_manage_are_denied_and_audited(
     issuer: FakeIssuer,
     migrator_engine: AsyncEngine,
 ) -> None:
-    landlord = await bearer_for_role(issuer, idp, migrator_engine, "landlord")
-    agency = landlord["agency"]
+    # Landlords hold listings.manage_own (test_landlord_own_listings_api.py); tenants hold
+    # neither permission.
+    tenant = await bearer_for_role(issuer, idp, migrator_engine, "tenant")
+    agency = tenant["agency"]
     prop = await create_property(migrator_engine, agency)
-    await create_landlord_link(migrator_engine, agency, prop, landlord["user"])
     listing = await create_listing(migrator_engine, agency, prop)
-    h = landlord["headers"]
+    h = tenant["headers"]
     assert (await client.get("/api/v1/listings", headers=h)).status_code == 403
     assert (await client.get(f"/api/v1/listings/{listing}", headers=h)).status_code == 403
     r = await client.post(f"/api/v1/properties/{prop}/listing", headers=h, json=_body())
diff --git a/backend/tests/isolation/test_isolation_matrix.py b/backend/tests/isolation/test_isolation_matrix.py
index 22c3550..6496569 100644
--- a/backend/tests/isolation/test_isolation_matrix.py
+++ b/backend/tests/isolation/test_isolation_matrix.py
@@ -496,6 +496,8 @@ OWN_VARIANT = {
 OWN_ROUTES = {
     ("POST", "/api/v1/properties"),
     ("PATCH", "/api/v1/properties/{property}"),
+    ("GET", "/api/v1/listings"),
+    *((m, p) for m, p, _, perm in RECORD_ENDPOINTS if perm == "listings.manage"),
 }
 
 
@@ -990,7 +992,7 @@ async def test_lettings_lists_never_show_other_agency(
     }
     for path, permission, filter_name in LIST_ENDPOINTS:
         plain, filtered = path + "?limit=100", f"{path}?{filter_name}={world_b['property']}"
-        if permission not in permissions:
+        if not _accepted("GET", path, permission) & permissions:
             for url in (plain, filtered):
                 r = await client.get(url, headers=h)
                 assert _problem(r) == FORBIDDEN, (url, r.text)
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/integration/test_landlord_own_listings_api.py tests/integration/test_listings_api.py tests/isolation/test_isolation_matrix.py -q`
Expected: FAIL, 10 tests: the four in the new file (403 instead of 201, 404 or 200), and the `landlord-cookie` and `landlord-bearer` cases of `test_lettings_records_of_other_agency_are_unreachable`, `test_records_of_a_self_managed_workspace_are_unreachable` and `test_lettings_lists_never_show_other_agency`.

- [ ] **Step 3: Accept `listings.manage_own` on every listing route, with audited own-checks**

```diff
diff --git a/backend/app/listings/resolver.py b/backend/app/listings/resolver.py
index 84b2b84..6021749 100644
--- a/backend/app/listings/resolver.py
+++ b/backend/app/listings/resolver.py
@@ -9,7 +9,8 @@ from app.properties.models import PropertyLandlord
 
 class ListingResolver:
     """Agency-wide for `listings.manage`; otherwise listings of properties the caller is a
-    landlord of (landlords have no listing routes today; applications use this rule)."""
+    landlord of (landlords reach the listing routes through `listings.manage_own`, and
+    applications use the same rule)."""
 
     def visible_ids(self, ctx: Ctx) -> Select[tuple[UUID]] | None:
         if ctx.has("listings.manage"):
diff --git a/backend/app/listings/router.py b/backend/app/listings/router.py
index c0e54b1..c7393af 100644
--- a/backend/app/listings/router.py
+++ b/backend/app/listings/router.py
@@ -18,7 +18,9 @@ from app.listings.schemas import (
 )
 
 router = APIRouter(prefix="/api/v1", tags=["listings"])
-_manage = require("listings.manage")
+# Every listing route: agency-wide, or a landlord for the listings of their own properties
+# (ListingResolver keeps them to those).
+_manage = require("listings.manage", "listings.manage_own")
 
 
 def _slots(request: Request) -> asyncio.Semaphore:
@@ -63,7 +65,7 @@ async def create_listing(
 async def get_listing(
     listing_id: UUID, ctx: Ctx = Depends(_manage), media: MediaStore = Depends(_media)
 ) -> ListingOut:
-    return await service.get_listing_detail(ctx, media, listing_id)
+    return await service.view_listing(ctx, media, listing_id)
 
 
 @router.patch("/listings/{listing_id}", response_model=ListingOut)
diff --git a/backend/app/listings/service.py b/backend/app/listings/service.py
index b89f60d..c067647 100644
--- a/backend/app/listings/service.py
+++ b/backend/app/listings/service.py
@@ -7,6 +7,7 @@ from uuid import UUID
 
 from sqlalchemy import func
 
+from app.access.own import require_own_resource
 from app.access.resources import require_resource, visible_ids
 from app.access.service import audit
 from app.auth.deps import Ctx
@@ -71,9 +72,14 @@ async def _audit(ctx: Ctx, action: str, listing_id: UUID, **metadata: object) ->
     )
 
 
-async def _locked(ctx: Ctx, listing_id: UUID) -> repo.ListingRow:
+async def _visible(ctx: Ctx, listing_id: UUID, action: str) -> None:
+    """Resolver check; a landlord refused here (listings.manage_own) is audited as `action`."""
+    await require_own_resource(ctx, KIND, listing_id, agency_wide="listings.manage", action=action)
+
+
+async def _locked(ctx: Ctx, listing_id: UUID, action: str) -> repo.ListingRow:
     """Resolver check, then lock the property and the listing (always in that order)."""
-    await require_resource(ctx, KIND, listing_id)
+    await _visible(ctx, listing_id, action)
     row = await repo.get_listing(ctx.db, listing_id)
     if row is None:  # pragma: no cover - the resolver just saw it in this transaction
         raise NotFound(f"{KIND} not found")
@@ -85,6 +91,9 @@ async def _locked(ctx: Ctx, listing_id: UUID) -> repo.ListingRow:
 
 
 async def create_listing(ctx: Ctx, property_id: UUID, body: ListingIn) -> UUID:
+    await require_own_resource(
+        ctx, "property", property_id, agency_wide="listings.manage", action="listing.create"
+    )
     prop = await get_property_for_update(ctx, property_id)
     if prop.archived_at is not None:
         raise Conflict("This property is archived")
@@ -102,7 +111,7 @@ async def create_listing(ctx: Ctx, property_id: UUID, body: ListingIn) -> UUID:
 
 
 async def update_listing(ctx: Ctx, listing_id: UUID, body: ListingUpdate) -> None:
-    row = await _locked(ctx, listing_id)
+    row = await _locked(ctx, listing_id, "listing.update")
     if row.status == "closed":
         raise Conflict("This listing is closed")
     values = {k: v for k, v in body.model_dump(exclude_unset=True).items() if getattr(row, k) != v}
@@ -133,7 +142,7 @@ def public_keys_for(slug: str, photo_ids: list[UUID]) -> list[str]:
 
 async def publish(ctx: Ctx, media: MediaStore, listing_id: UUID) -> None:
     """Checks, then copies every ready photo to the public prefix before the commit."""
-    row = await _locked(ctx, listing_id)
+    row = await _locked(ctx, listing_id, "listing.publish")
     if row.status != "draft":
         raise Conflict("Only a draft listing can be published")
     prop = await property_repo.get_property(ctx.db, row.property_id)
@@ -167,7 +176,7 @@ async def publish(ctx: Ctx, media: MediaStore, listing_id: UUID) -> None:
 
 async def close(ctx: Ctx, listing_id: UUID) -> list[str]:
     """Close the listing. Returns the public keys to delete after the commit."""
-    row = await _locked(ctx, listing_id)
+    row = await _locked(ctx, listing_id, "listing.close")
     if row.status == "closed":
         raise Conflict("This listing is already closed")
     await repo.update_listing(
@@ -183,7 +192,7 @@ async def close(ctx: Ctx, listing_id: UUID) -> list[str]:
 
 
 async def start_photo_upload(ctx: Ctx, media: MediaStore, listing_id: UUID) -> PhotoUploadOut:
-    row = await _locked(ctx, listing_id)
+    row = await _locked(ctx, listing_id, "listing.photo_add")
     if row.status == "closed":
         raise Conflict("This listing is closed")
     if await repo.count_live_photos(ctx.db, listing_id) >= MAX_PHOTOS_PER_LISTING:
@@ -212,7 +221,7 @@ async def complete_photo(
     decoding or writing: check unlocked, end the transaction, do the I/O, then lock, re-check
     `pending` and record the result. On a missing or invalid upload the photo is marked
     rejected and `InvalidPhoto` is raised; the router commits that before answering 422."""
-    await require_resource(ctx, KIND, listing_id)
+    await _visible(ctx, listing_id, "listing.photo_add")
     pre = await repo.get_listing(ctx.db, listing_id)
     photo = await repo.get_photo(ctx.db, listing_id, photo_id)
     if pre is None or photo is None:
@@ -240,7 +249,7 @@ async def complete_photo(
         failure = "We could not find the uploaded photo. Upload it again."
 
     await _rescope(ctx)
-    row = await _locked(ctx, listing_id)
+    row = await _locked(ctx, listing_id, "listing.photo_add")
     current = await repo.get_photo(ctx.db, listing_id, photo_id, for_update=True)
     if current is None:
         raise NotFound("photo not found")
@@ -264,7 +273,7 @@ async def complete_photo(
 
 
 async def reorder_photos(ctx: Ctx, listing_id: UUID, photo_ids: list[UUID]) -> None:
-    row = await _locked(ctx, listing_id)
+    row = await _locked(ctx, listing_id, "listing.update")
     if row.status == "closed":
         raise Conflict("This listing is closed")
     photos = await repo.list_photos(ctx.db, [listing_id])
@@ -280,7 +289,7 @@ async def reorder_photos(ctx: Ctx, listing_id: UUID, photo_ids: list[UUID]) -> N
 
 async def delete_photo(ctx: Ctx, listing_id: UUID, photo_id: UUID) -> list[str]:
     """Delete the photo row. Returns every object key to delete after the commit."""
-    row = await _locked(ctx, listing_id)
+    row = await _locked(ctx, listing_id, "listing.photo_remove")
     if row.status == "closed":
         raise Conflict("This listing is closed")
     photo = await repo.get_photo(ctx.db, listing_id, photo_id, for_update=True)
@@ -350,6 +359,12 @@ def _listing_out(
     )
 
 
+async def view_listing(ctx: Ctx, media: MediaStore, listing_id: UUID) -> ListingOut:
+    """GET /listings/{id}: the detail, with a refused landlord audited as `listing.view`."""
+    await _visible(ctx, listing_id, "listing.view")
+    return await get_listing_detail(ctx, media, listing_id)
+
+
 async def get_listing_detail(ctx: Ctx, media: MediaStore, listing_id: UUID) -> ListingOut:
     await require_resource(ctx, KIND, listing_id)
     row = await repo.get_listing(ctx.db, listing_id)
```

- [ ] **Step 4: Run the tests and the gate**

Run: `uv run pytest tests/integration/test_landlord_own_listings_api.py tests/integration/test_listings_api.py tests/integration/test_listing_photos_api.py tests/integration/test_self_managed_people_listings.py tests/integration/test_public_listings_api.py tests/isolation -q && uv run ruff check . && uv run ruff format --check . && uv run mypy app`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app/listings/router.py backend/app/listings/service.py backend/app/listings/resolver.py backend/tests/integration/test_landlord_own_listings_api.py backend/tests/integration/test_listings_api.py backend/tests/isolation/test_isolation_matrix.py
git commit -m "feat(listings): landlords in an agency run the listings of their own properties" -m "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task L-4: Isolation matrix: landlord `_own` cases and permission pin; OpenAPI drift check

**Depends on:** L-3.

**Files:**
- Modify: `backend/tests/isolation/test_isolation_matrix.py` (`EXPECTED_LETTINGS_PERMISSIONS["landlord"]`, lines 598-604; two tests inserted after `test_owner_requests_work_in_their_own_workspace`, line 929)
- Regenerate (expected unchanged): `frontend/openapi.json`, `frontend/src/api/schema.d.ts`

**Interfaces:**
- Consumes: `OWN_VARIANT`, `OWN_ROUTES`, `_accepted` (L-2, L-3); matrix helpers `_lettings_world`, `_as_user`, `_snapshot`, `_denied_count`, `_all_items`, `_fill`, `_problem`, `RECORD_ENDPOINTS`, `CREATE_ENDPOINTS`, `NOT_FOUND`, `FORBIDDEN`, `AUTH_MODES`.
- Produces: `test_landlord_own_routes_work_on_own_property_and_agency_actions_stay_refused`, `test_landlord_own_routes_never_reach_another_landlords_records` (each for `cookie` and `bearer`); the landlord row of `EXPECTED_LETTINGS_PERMISSIONS` pins the two `_own` keys, and owners provably lack them.

What this task proves: the matrix lists the new allowed and refused landlord cases (spec "Isolation and audit"). On their own property a landlord gets neither 403 nor 404 from every `OWN_ROUTES` record route and 403 from archive and the landlord routes, and can create a property without naming a landlord. Against another landlord's records in the same agency every `OWN_ROUTES` route is 404 with exactly one denied audit row each, nothing changes, and `GET /listings` shows only their own. The seeded permissions match the spec for every role. This task adds coverage for behaviour built in L-2 and L-3, so its new tests pass on first run; a failure means an earlier task is incomplete and is fixed there.

- [ ] **Step 1: Extend the matrix**

```diff
diff --git a/backend/tests/isolation/test_isolation_matrix.py b/backend/tests/isolation/test_isolation_matrix.py
index 6496569..c2f1c01 100644
--- a/backend/tests/isolation/test_isolation_matrix.py
+++ b/backend/tests/isolation/test_isolation_matrix.py
@@ -595,10 +595,13 @@ EXPECTED_LETTINGS_PERMISSIONS = {
         "applications.decide",
         "people.view",
     },
+    # The two `_own` permissions: migration 0012. Owners never hold them.
     "landlord": {
         "properties.view",
         "properties.set_approval",
+        "properties.manage_own",
         "tenancies.view",
+        "listings.manage_own",
         "applications.view",
         "applications.decide",
     },
@@ -926,6 +929,74 @@ async def test_owner_requests_work_in_their_own_workspace(
         assert r.status_code < 500, (method, path, r.text)
 
 
+@pytest.mark.parametrize("mode", AUTH_MODES)
+async def test_landlord_own_routes_work_on_own_property_and_agency_actions_stay_refused(
+    mode: str,
+    client: AsyncClient,
+    cognito: FakeCognito,
+    idp: FakeIdentityProvider,
+    issuer: FakeIssuer,
+    migrator_engine: AsyncEngine,
+) -> None:
+    """Positive control for `_own` (spec 2026-12-15): a landlord's requests on their own
+    property work for every route in OWN_ROUTES, while archive and landlord changes stay 403."""
+    agency = await create_agency(migrator_engine)
+    for method, path, body, permission in RECORD_ENDPOINTS:
+        if permission not in OWN_VARIANT:  # only the agency-wide manage routes
+            continue
+        world = await _lettings_world(migrator_engine, agency)
+        h = await _as_user(
+            mode,
+            client,
+            cognito,
+            idp,
+            issuer,
+            migrator_engine,
+            "landlord",
+            agency,
+            world["landlord"],
+        )
+        r = await client.request(method, _fill(path, world), headers=h, json=_fill(body, world))
+        if (method, path) in OWN_ROUTES:
+            assert r.status_code not in (403, 404), (method, path, r.text)
+            assert r.status_code < 500, (method, path, r.text)
+        else:
+            assert _problem(r) == FORBIDDEN, (method, path, r.text)
+    for method, path, body, _ in CREATE_ENDPOINTS:
+        own_body = {k: v for k, v in body.items() if k != "landlord"}
+        r = await client.request(method, path, headers=h, json=own_body)
+        assert r.status_code == 201, r.text
+
+
+@pytest.mark.parametrize("mode", AUTH_MODES)
+async def test_landlord_own_routes_never_reach_another_landlords_records(
+    mode: str,
+    client: AsyncClient,
+    cognito: FakeCognito,
+    idp: FakeIdentityProvider,
+    issuer: FakeIssuer,
+    migrator_engine: AsyncEngine,
+) -> None:
+    """Same agency: landlord A gets 404 from every `_own` route aimed at landlord B's
+    property and listing, each refusal is audited, and nothing of B's changes."""
+    world_a = await _lettings_world(migrator_engine)
+    agency = world_a["agency"]
+    world_b = await _lettings_world(migrator_engine, agency)
+    h = await _as_user(
+        mode, client, cognito, idp, issuer, migrator_engine, "landlord", agency, world_a["landlord"]
+    )
+    before = await _snapshot(migrator_engine, world_b)
+    denied_before = await _denied_count(migrator_engine, agency)
+    own_routes = [e for e in RECORD_ENDPOINTS if (e[0], e[1]) in OWN_ROUTES]
+    for method, path, body, _ in own_routes:
+        r = await client.request(method, _fill(path, world_b), headers=h, json=_fill(body, world_b))
+        assert _problem(r) == NOT_FOUND, (method, path, r.text)
+    assert await _snapshot(migrator_engine, world_b) == before
+    assert await _denied_count(migrator_engine, agency) - denied_before == len(own_routes)
+    listed = {i["id"] for i in await _all_items(client, "/api/v1/listings?limit=100", h)}
+    assert listed == {str(world_a["listing"])}
+
+
 @pytest.mark.parametrize("mode", AUTH_MODES)
 @pytest.mark.parametrize("role", LETTINGS_ROLES)
 async def test_property_creation_stays_in_the_callers_agency(
```

- [ ] **Step 2: Run the matrix**

Run: `uv run pytest tests/isolation -q`
Expected: PASS (82 tests).

- [ ] **Step 3: Regenerate the OpenAPI document and the client types**

Run (from the repository root): `(cd backend && uv run python -m app.cli export-openapi --out ../frontend/openapi.json) && (cd frontend && npm run gen:api) && git status --short frontend/openapi.json frontend/src/api/schema.d.ts`
Expected: no output (no schema changed: route dependencies are not part of the document). If either file is listed, inspect the diff, keep it only if it comes from this branch's changes, and add both files to the commit below.

- [ ] **Step 4: Full backend gate**

Run: `uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest --cov=app --cov-report=term-missing --cov-fail-under=85 -q`
Expected: PASS, coverage at least 85% (`app/access/own.py` 100%).

- [ ] **Step 5: Commit**

```bash
git add backend/tests/isolation/test_isolation_matrix.py
git commit -m "test(isolation): landlord own-property routes, allowed and refused" -m "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task L-5: Frontend: either-permission checks, landlord add form, Listings in the landlord sidebar

**Depends on:** L-1 for the contract (permission names in `/auth/me`); builds and tests against MSW, so it can run in parallel with L-2 to L-4.

**Files:**
- Modify: `frontend/src/auth/AuthProvider.tsx` (`AuthApi`, lines 16-19; value, line 65), `frontend/src/layout/nav.ts` (`SIDEBAR.landlord`, lines 93-96), `frontend/src/pages/properties/PropertiesList.tsx` (lines 38-44, 75, 110), `frontend/src/pages/properties/PropertyActions.tsx` (lines 12, 40), `frontend/src/pages/properties/PropertyDetail.tsx` (lines 59-60, 74, 99), `frontend/src/pages/properties/PropertyForm.tsx` (lines 85-100, 119-120, 136, 165, 194), `frontend/src/pages/listings/ListingsList.tsx` (lines 13-14), `frontend/src/pages/listings/ListingEditor.tsx` (lines 13-14)
- Test (create): `frontend/src/pages/properties/landlord-own.test.tsx`
- Test (modify): `frontend/src/test/fixtures.ts` (`PERMS.landlord`, line 20), `frontend/src/pages/properties/properties.test.tsx` (lines 56-64), `frontend/src/pages/properties/landlords.test.tsx` (lines 84-93), `frontend/src/pages/properties/property-form.test.tsx` (lines 166-167), `frontend/src/pages/listings/listing.test.tsx` (lines 25-26), `frontend/src/pages/owner.test.tsx` (co-owner test, lines 242-244; lists test, lines 101-108)

**Interfaces:**
- Consumes: `/api/v1/auth/me` `permissions` (may contain `properties.manage_own`, `listings.manage_own`, only in an agency); `PropertyOut.can_manage` (still agency-wide); `POST /api/v1/properties` with `landlord: null, approval_authority: "landlord"`; existing routes `/properties/new`, `/properties/:propertyId/edit`, `/properties/:propertyId/listing`, `/listings` in `frontend/src/routes.tsx` (unchanged).
- Produces:
  - `AuthApi.canAny: (...permissions: string[]) => boolean` (from `useAuth()`)
  - `PropertyActions({ property, canArchive }: { property: PropertyOut; canArchive: boolean })`
  - `SIDEBAR.landlord` item `{ label: "Listings", to: "/listings", icon: "photo", permission: "listings.manage_own" }`
  - Accessible names the operator's run relies on: link `Add property`, link `Edit`, link `Create listing`, button `Create draft listing`, sidebar link `Listings`, text "You will be this property's landlord and decide its applications."

What this task proves: an agency landlord sees Listings in the sidebar (a co-owner without the `_own` keys does not), Add property on the list (no archived filter), the add form without the Landlord and "Who decides applications" fields and with the explanation, and sends `landlord: null, approval_authority: "landlord"` without calling `GET /members`; on their own property they see Edit and the listing card but no Archive or landlord controls; they open the edit form, the listing editor and the listings page. Agency and owner screens behave as before (their existing tests stay green).

- [ ] **Step 1: Write the failing tests**

`frontend/src/pages/properties/landlord-own.test.tsx` (new file):
```tsx
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { ALDER, listingFixture, meFixture, PROPERTY_LIST, propertyFixture } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

// Spec 2026-12-15: a landlord in an agency adds and edits their own properties and runs their
// listings. Landlords lack staff.view, so no landlord screen may call GET /members.
let membersCalls = 0;
afterEach(() => expect(membersCalls).toBe(0));

function signInAsLandlord(me = meFixture("landlord")) {
  membersCalls = 0;
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(me)),
    http.get("*/api/v1/properties", () => HttpResponse.json({ items: PROPERTY_LIST, next_cursor: null })),
    http.get("*/api/v1/properties/p-riverside", () => HttpResponse.json(propertyFixture({ can_manage: false }))),
    http.get("*/api/v1/properties/p-alder", () => HttpResponse.json({ ...ALDER, can_manage: false })),
    http.get("*/api/v1/members", () => {
      membersCalls += 1;
      return HttpResponse.json({ type: "forbidden", title: "You don't have permission", status: 403 }, { status: 403 });
    }),
  );
}

test("the landlord sidebar has Listings after My properties", async () => {
  signInAsLandlord();
  renderWithProviders(<AppRoutes />, { route: "/home" });
  const main = await screen.findByRole("navigation", { name: "Main" });
  expect(within(main).getAllByRole("link").map((a) => a.textContent)).toEqual([
    "Dashboard", "My properties", "Listings", "Agreements", "Finance", "Inspections", "Issues", "Messages", "Activity", "Profile",
  ]);
});

test("a co-owner in a private landlord's workspace gets no Listings item", async () => {
  const base = meFixture("landlord");
  signInAsLandlord({
    ...base,
    memberships: base.memberships.map((m) => ({ ...m, agency_kind: "self_managed" as const })),
    permissions: base.permissions.filter((p) => !p.endsWith(".manage_own")),
  });
  renderWithProviders(<AppRoutes />, { route: "/home" });
  const main = await screen.findByRole("navigation", { name: "Main" });
  expect(within(main).queryByRole("link", { name: "Listings" })).toBeNull();
});

test("the add form hides the landlord and approval fields and sends the landlord as decider", async () => {
  signInAsLandlord();
  let body: Record<string, unknown> = {};
  server.use(
    http.post("*/api/v1/properties", async ({ request }) => {
      body = (await request.json()) as Record<string, unknown>;
      return HttpResponse.json(propertyFixture({ id: "p-new", address_line1: "7 Mill Lane", can_manage: false }), { status: 201 });
    }),
    http.get("*/api/v1/properties/p-new", () =>
      HttpResponse.json(propertyFixture({ id: "p-new", address_line1: "7 Mill Lane", can_manage: false })),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/new" });
  await screen.findByRole("heading", { level: 1, name: "Add property" });
  expect(screen.getByText("You will be this property's landlord and decide its applications.")).toBeInTheDocument();
  expect(screen.queryByLabelText("How to add the landlord")).toBeNull();
  expect(screen.queryByLabelText("Who decides applications")).toBeNull();
  expect(screen.queryByRole("region", { name: "Landlord and applications" })).toBeNull();
  expect(screen.getByLabelText("Your reference (optional)")).toHaveAccessibleDescription("Your agency's own reference for this property.");
  await userEvent.type(screen.getByLabelText("Address line 1"), "7 Mill Lane");
  await userEvent.type(screen.getByLabelText("Town or city"), "York");
  await userEvent.type(screen.getByLabelText("Postcode"), "yo1 7aa");
  await userEvent.click(screen.getByRole("button", { name: "Add property" }));
  expect(await screen.findByRole("heading", { level: 1, name: "7 Mill Lane" })).toBeInTheDocument();
  expect(body).toMatchObject({ address_line1: "7 Mill Lane", town: "York", postcode: "YO1 7AA", landlord: null, approval_authority: "landlord" });
});

test("on their own property a landlord sees Edit and the listing card, but no archive or landlord controls", async () => {
  signInAsLandlord();
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  expect(await screen.findByRole("link", { name: "Edit" })).toHaveAttribute("href", "/properties/p-riverside/edit");
  const card = await screen.findByRole("region", { name: "Listing" });
  expect(await within(card).findByRole("link", { name: "Create listing" })).toHaveAttribute("href", "/properties/p-riverside/listing");
  for (const name of ["Archive", "Add landlord"]) {
    expect(screen.queryByRole("button", { name })).toBeNull();
  }
});

test("a landlord opens the edit form for their property", async () => {
  signInAsLandlord();
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside/edit" });
  expect(await screen.findByRole("heading", { level: 1, name: "Edit property" })).toBeInTheDocument();
  expect(screen.getByLabelText("Address line 1")).toHaveValue("24 Riverside Apartments");
});

test("a landlord opens the listing editor and the listings page", async () => {
  signInAsLandlord();
  server.use(
    http.get("*/api/v1/listings", ({ request }) => {
      const propertyId = new URL(request.url).searchParams.get("property_id");
      return HttpResponse.json({ items: propertyId === "p-alder" ? [] : [listingFixture()], next_cursor: null });
    }),
  );
  const first = renderWithProviders(<AppRoutes />, { route: "/properties/p-alder/listing" });
  expect(await screen.findByRole("heading", { level: 1, name: "Listing" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Create draft listing" })).toBeInTheDocument();
  first.unmount();
  renderWithProviders(<AppRoutes />, { route: "/listings" });
  expect(await screen.findByRole("heading", { level: 1, name: "Listings" })).toBeInTheDocument();
  expect(await screen.findByRole("link", { name: /Bright two-bed flat near the river/ })).toHaveAttribute("href", "/properties/p-alder/listing");
});
```

Apply this change to the existing tests and fixtures:
```diff
diff --git a/frontend/src/pages/listings/listing.test.tsx b/frontend/src/pages/listings/listing.test.tsx
index c10b2ab..14cd4da 100644
--- a/frontend/src/pages/listings/listing.test.tsx
+++ b/frontend/src/pages/listings/listing.test.tsx
@@ -22,8 +22,8 @@ function setup(role: Role, listing: Schemas["ListingOut"] | null) {
   return state;
 }
 
-test("landlords cannot open the listing editor", async () => {
-  setup("landlord", null);
+test("tenants cannot open the listing editor", async () => {
+  setup("tenant", null);
   renderWithProviders(<AppRoutes />, { route: "/properties/p-alder/listing" });
   expect(await screen.findByRole("heading", { name: "You don't have access to this page" })).toBeInTheDocument();
 });
diff --git a/frontend/src/pages/owner.test.tsx b/frontend/src/pages/owner.test.tsx
index 2563dc1..6a6c638 100644
--- a/frontend/src/pages/owner.test.tsx
+++ b/frontend/src/pages/owner.test.tsx
@@ -98,12 +98,13 @@ test("people is not built yet and says so", async () => {
   expect(screen.getByText("Coming soon")).toBeInTheDocument();
 });
 
-test("landlords and tenants cannot open the lists", async () => {
+test("landlords cannot open the tenancies list and tenants cannot open the listings list", async () => {
   server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("landlord"))));
-  const first = renderWithProviders(<AppRoutes />, { route: "/listings" });
+  const first = renderWithProviders(<AppRoutes />, { route: "/tenancies" });
   expect(await screen.findByRole("heading", { name: "You don't have access to this page" })).toBeInTheDocument();
   first.unmount();
-  renderWithProviders(<AppRoutes />, { route: "/tenancies" });
+  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("tenant"))));
+  renderWithProviders(<AppRoutes />, { route: "/listings" });
   expect(await screen.findByRole("heading", { name: "You don't have access to this page" })).toBeInTheDocument();
 });
 
@@ -241,7 +242,12 @@ test("a draft tenancy from an approved application names its existing tenant wit
 
 test("co-owners (landlords in a self-managed workspace) never see agency wording either", async () => {
   const base = meFixture("landlord");
-  const coOwner = { ...base, memberships: base.memberships.map((m) => ({ ...m, agency_kind: "self_managed" as const })) };
+  // The API leaves out the `_own` permissions outside an agency (migration 0012).
+  const coOwner = {
+    ...base,
+    memberships: base.memberships.map((m) => ({ ...m, agency_kind: "self_managed" as const })),
+    permissions: base.permissions.filter((p) => !p.endsWith(".manage_own")),
+  };
   server.use(
     http.get("*/api/v1/auth/me", () => HttpResponse.json(coOwner)),
     http.get("*/api/v1/properties", () => HttpResponse.json({ items: [], next_cursor: null })),
diff --git a/frontend/src/pages/properties/landlords.test.tsx b/frontend/src/pages/properties/landlords.test.tsx
index 767e3e6..4f597cf 100644
--- a/frontend/src/pages/properties/landlords.test.tsx
+++ b/frontend/src/pages/properties/landlords.test.tsx
@@ -81,7 +81,7 @@ test("landlord names link to the person record for agency staff", async () => {
   expect(await screen.findByRole("link", { name: "James Anderson" })).toHaveAttribute("href", "/people/u-james");
 });
 
-test("landlords see the list but no management controls", async () => {
+test("landlords see the list and Edit, but no landlord or archive controls", async () => {
   setup("landlord", { can_manage: false, landlords: [LANDLORD_JAMES, LANDLORD_OLIVIA] });
   renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
   expect(await screen.findByText("Olivia Brown")).toBeInTheDocument();
@@ -89,7 +89,7 @@ test("landlords see the list but no management controls", async () => {
   for (const name of ["Add landlord", "Remove Olivia Brown", "Make primary landlord: Olivia Brown", "Archive"]) {
     expect(screen.queryByRole("button", { name })).toBeNull();
   }
-  expect(screen.queryByRole("link", { name: "Edit" })).toBeNull();
+  expect(screen.getByRole("link", { name: "Edit" })).toHaveAttribute("href", "/properties/p-riverside/edit");
 });
 
 test("archive is confirmed and refusals stay in the dialog", async () => {
diff --git a/frontend/src/pages/properties/properties.test.tsx b/frontend/src/pages/properties/properties.test.tsx
index 5b97ecd..2d11b06 100644
--- a/frontend/src/pages/properties/properties.test.tsx
+++ b/frontend/src/pages/properties/properties.test.tsx
@@ -53,13 +53,13 @@ test("search, occupancy and archived filters are sent to the API", async () => {
   expect(seen[0].get("archived")).toBeNull();
 });
 
-test("landlord sees My properties without management controls", async () => {
+test("landlord sees My properties with Add property but no archived filter", async () => {
   signIn("landlord");
   listReturns([PROPERTY_LIST[0]]);
   renderWithProviders(<AppRoutes />, { route: "/properties" });
   expect(await screen.findByRole("heading", { level: 1, name: "My properties" })).toBeInTheDocument();
   expect(await screen.findByText("1 shown")).toBeInTheDocument();
-  expect(screen.queryByRole("link", { name: "Add property" })).toBeNull();
+  expect(screen.getByRole("link", { name: "Add property" })).toHaveAttribute("href", "/properties/new");
   expect(screen.queryByLabelText("Show archived only")).toBeNull();
 });
 
diff --git a/frontend/src/pages/properties/property-form.test.tsx b/frontend/src/pages/properties/property-form.test.tsx
index 68becc6..4ef51e0 100644
--- a/frontend/src/pages/properties/property-form.test.tsx
+++ b/frontend/src/pages/properties/property-form.test.tsx
@@ -163,8 +163,8 @@ test("edit form is prefilled and sends a PATCH without landlord or approval fiel
   });
 });
 
-test("landlords cannot open the create form", async () => {
-  signIn("landlord");
+test("tenants cannot open the create form", async () => {
+  signIn("tenant");
   renderWithProviders(<AppRoutes />, { route: "/properties/new" });
   expect(await screen.findByRole("heading", { name: "You don't have access to this page" })).toBeInTheDocument();
 });
diff --git a/frontend/src/test/fixtures.ts b/frontend/src/test/fixtures.ts
index cb3d3c6..f85a162 100644
--- a/frontend/src/test/fixtures.ts
+++ b/frontend/src/test/fixtures.ts
@@ -17,7 +17,11 @@ const PERMS: Record<Role, string[]> = {
   // Overview contract (S-B1): agency_admin's grants minus the staff and approval keys, plus workspace.manage.
   owner_landlord: [...ADMIN_PERMS.filter((p) => !OWNER_EXCLUDED.has(p)), "workspace.manage"].sort(),
   agency_staff: AGENCY_PERMS,
-  landlord: ["applications.decide", "applications.view", "profile.view", "properties.set_approval", "properties.view", "tenancies.view"],
+  // listings.manage_own and properties.manage_own: migration 0012 (agency landlords only).
+  landlord: [
+    "applications.decide", "applications.view", "listings.manage_own", "profile.view", "properties.manage_own",
+    "properties.set_approval", "properties.view", "tenancies.view",
+  ],
   tenant: ["profile.view", "tenancies.view"],
   applicant: ["applications.apply", "applications.view", "profile.view"],
 };
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `npx vitest run src/pages/properties src/pages/listings src/pages/owner.test.tsx src/layout`
Expected: FAIL, 7 tests: `landlords see the list and Edit, but no landlord or archive controls`, `landlord sees My properties with Add property but no archived filter`, and five in `landlord-own.test.tsx` (`the landlord sidebar has Listings after My properties`, `the add form hides ...`, `on their own property ...`, `a landlord opens the edit form ...`, `a landlord opens the listing editor and the listings page`), each finding the old landlord screen ("You don't have access to this page", no `Listings`, no `Add property`, no `Edit`).

- [ ] **Step 3: Implement**

```diff
diff --git a/frontend/src/auth/AuthProvider.tsx b/frontend/src/auth/AuthProvider.tsx
index 4916d57..b391871 100644
--- a/frontend/src/auth/AuthProvider.tsx
+++ b/frontend/src/auth/AuthProvider.tsx
@@ -16,6 +16,8 @@ type AuthApi = {
   activeMembership: Membership | null;
   role: string | null;
   can: (permission: string) => boolean;
+  /** True when the user holds any of the permissions (for example `properties.manage` or its `_own` variant). */
+  canAny: (...permissions: string[]) => boolean;
 };
 
 const AuthContext = createContext<AuthApi | null>(null);
@@ -63,6 +65,7 @@ export function AuthProvider({ children }: { children: ReactNode }) {
       activeMembership,
       role: activeMembership?.role ?? null,
       can: (permission) => me?.permissions.includes(permission) ?? false,
+      canAny: (...permissions) => permissions.some((p) => me?.permissions.includes(p) ?? false),
     };
   }, [me, query.isPending, query.isError, refetch, queryClient]);
 
diff --git a/frontend/src/layout/nav.ts b/frontend/src/layout/nav.ts
index 0b669a1..3be25b8 100644
--- a/frontend/src/layout/nav.ts
+++ b/frontend/src/layout/nav.ts
@@ -93,6 +93,8 @@ export const SIDEBAR: Record<RoleGroup, NavItem[]> = {
   landlord: [
     { label: "Dashboard", to: "/home", icon: "home" },
     { label: "My properties", to: "/properties", icon: "building" },
+    // Landlords in an agency run their own listings; co-owners in a workspace hold no listings.manage_own.
+    { label: "Listings", to: "/listings", icon: "photo", permission: "listings.manage_own" },
     { label: "Agreements", to: "/agreements", icon: "file" },
     { label: "Finance", to: "/finance", icon: "wallet" },
     { label: "Inspections", to: "/inspections", icon: "clip" },
diff --git a/frontend/src/pages/listings/ListingEditor.tsx b/frontend/src/pages/listings/ListingEditor.tsx
index 6823865..30fb29c 100644
--- a/frontend/src/pages/listings/ListingEditor.tsx
+++ b/frontend/src/pages/listings/ListingEditor.tsx
@@ -10,8 +10,8 @@ import { usePropertyListing } from "./queries";
 
 export function ListingEditor() {
   const { propertyId = "" } = useParams();
-  const { can } = useAuth();
-  if (!can("listings.manage")) return <Forbidden />;
+  const { canAny } = useAuth();
+  if (!canAny("listings.manage", "listings.manage_own")) return <Forbidden />;
   return <ListingEditorBody propertyId={propertyId} />;
 }
 
diff --git a/frontend/src/pages/listings/ListingsList.tsx b/frontend/src/pages/listings/ListingsList.tsx
index 056ce13..730734b 100644
--- a/frontend/src/pages/listings/ListingsList.tsx
+++ b/frontend/src/pages/listings/ListingsList.tsx
@@ -10,8 +10,8 @@ import { Forbidden } from "../Forbidden";
 type ListingOut = components["schemas"]["ListingOut"];
 
 export function ListingsList() {
-  const { can } = useAuth();
-  if (!can("listings.manage")) return <Forbidden />;
+  const { canAny } = useAuth();
+  if (!canAny("listings.manage", "listings.manage_own")) return <Forbidden />;
   return <ListingsListBody />;
 }
 
diff --git a/frontend/src/pages/properties/PropertiesList.tsx b/frontend/src/pages/properties/PropertiesList.tsx
index 5139378..e559a12 100644
--- a/frontend/src/pages/properties/PropertiesList.tsx
+++ b/frontend/src/pages/properties/PropertiesList.tsx
@@ -36,12 +36,18 @@ export function rentLine(p: PropertyListItem): string {
 }
 
 export function PropertiesList() {
-  const { can, role } = useAuth();
+  const { can, canAny, role } = useAuth();
   if (!can("properties.view")) return <Forbidden />;
-  return <PropertiesListBody landlordView={roleGroup(role) === "landlord"} canManage={can("properties.manage")} />;
+  return (
+    <PropertiesListBody
+      landlordView={roleGroup(role) === "landlord"}
+      canAdd={canAny("properties.manage", "properties.manage_own")}
+      canManage={can("properties.manage")}
+    />
+  );
 }
 
-function PropertiesListBody({ landlordView, canManage }: { landlordView: boolean; canManage: boolean }) {
+function PropertiesListBody({ landlordView, canAdd, canManage }: { landlordView: boolean; canAdd: boolean; canManage: boolean }) {
   const selfManaged = useSelfManaged();
   const [search, setSearch] = useState("");
   const q = useDebounced(search.trim());
@@ -72,7 +78,7 @@ function PropertiesListBody({ landlordView, canManage }: { landlordView: boolean
         title={landlordView ? "My properties" : "Properties"}
         subtitle={list.isLoading ? undefined : `${list.items.length} shown`}
         actions={
-          canManage ? (
+          canAdd ? (
             <Link to="/properties/new" className="inline-flex h-11 w-full items-center justify-center rounded-xl bg-primary px-4 text-sm font-semibold text-white hover:bg-primary-dark md:w-auto">
               Add property
             </Link>
@@ -107,7 +113,7 @@ function PropertiesListBody({ landlordView, canManage }: { landlordView: boolean
         ) : (
           <EmptyState
             title="No properties yet"
-            text={canManage ? "Add your first property to start letting it." : selfManaged ? "Properties you own will appear here once they are added." : "Properties you own will appear here once your agency adds them."}
+            text={canAdd ? "Add your first property to start letting it." : selfManaged ? "Properties you own will appear here once they are added." : "Properties you own will appear here once your agency adds them."}
           />
         )
       ) : (
diff --git a/frontend/src/pages/properties/PropertyActions.tsx b/frontend/src/pages/properties/PropertyActions.tsx
index 7efc747..2c2b49f 100644
--- a/frontend/src/pages/properties/PropertyActions.tsx
+++ b/frontend/src/pages/properties/PropertyActions.tsx
@@ -9,7 +9,8 @@ import { focusPageHeading } from "./focus";
 
 type PropertyOut = components["schemas"]["PropertyOut"];
 
-export function PropertyActions({ property }: { property: PropertyOut }) {
+/** Edit for anyone who may edit the property; Archive only for the agency (`canArchive`). */
+export function PropertyActions({ property, canArchive }: { property: PropertyOut; canArchive: boolean }) {
   const queryClient = useQueryClient();
   const toast = useToast();
   const [confirming, setConfirming] = useState(false);
@@ -37,7 +38,9 @@ export function PropertyActions({ property }: { property: PropertyOut }) {
       >
         Edit
       </Link>
-      <Button variant="destructive" className="flex-1 md:flex-none" onClick={() => setConfirming(true)}>Archive</Button>
+      {canArchive && (
+        <Button variant="destructive" className="flex-1 md:flex-none" onClick={() => setConfirming(true)}>Archive</Button>
+      )}
       <Dialog
         open={confirming}
         title="Archive this property?"
diff --git a/frontend/src/pages/properties/PropertyDetail.tsx b/frontend/src/pages/properties/PropertyDetail.tsx
index 55f23d0..550da13 100644
--- a/frontend/src/pages/properties/PropertyDetail.tsx
+++ b/frontend/src/pages/properties/PropertyDetail.tsx
@@ -57,7 +57,9 @@ function CurrentTenancyCard({ property, canOpen }: { property: PropertyOut; canO
 }
 
 function PropertyDetailBody({ propertyId }: { propertyId: string }) {
-  const { can, role } = useAuth();
+  const { can, canAny, role } = useAuth();
+  // A landlord with the `_own` permissions only ever sees properties they are a landlord of.
+  const canEdit = canAny("properties.manage", "properties.manage_own");
   // Spec 4.3: only landlords under an agency see who at the agency can open the property.
   const selfManaged = useSelfManaged();
   const showAccess = roleGroup(role) === "landlord" && !selfManaged;
@@ -71,7 +73,7 @@ function PropertyDetailBody({ propertyId }: { propertyId: string }) {
         back="/properties"
         title={p.address_line1}
         subtitle={`${p.town} ${p.postcode}`}
-        actions={p.can_manage ? <PropertyActions property={p} /> : undefined}
+        actions={canEdit ? <PropertyActions property={p} canArchive={p.can_manage} /> : undefined}
       />
       <div className="flex flex-wrap gap-2">
         <StatusBadge status={p.occupancy} />
@@ -96,7 +98,7 @@ function PropertyDetailBody({ propertyId }: { propertyId: string }) {
         <LandlordsCard property={p} />
         {can("tenancies.view") && <TenanciesCard property={p} />}
         {p.can_set_approval && <ApprovalToggle property={p} />}
-        {can("listings.manage") && !p.archived_at && <ListingCard propertyId={p.id} />}
+        {canAny("listings.manage", "listings.manage_own") && !p.archived_at && <ListingCard propertyId={p.id} />}
         {can("applications.view") && <ApplicationsCard propertyId={p.id} />}
         {showAccess && <PropertyAccessCard propertyId={p.id} />}
       </div>
diff --git a/frontend/src/pages/properties/PropertyForm.tsx b/frontend/src/pages/properties/PropertyForm.tsx
index bbc6bb9..a3c19a5 100644
--- a/frontend/src/pages/properties/PropertyForm.tsx
+++ b/frontend/src/pages/properties/PropertyForm.tsx
@@ -83,8 +83,8 @@ function baseBody(v: PropertyValues) {
 }
 
 export function PropertyNew() {
-  const { can } = useAuth();
-  if (!can("properties.manage")) return <Forbidden />;
+  const { canAny } = useAuth();
+  if (!canAny("properties.manage", "properties.manage_own")) return <Forbidden />;
   return (
     <div className="space-y-4">
       <PageHeader back="/properties" title="Add property" />
@@ -95,8 +95,8 @@ export function PropertyNew() {
 
 export function PropertyEdit() {
   const { propertyId = "" } = useParams();
-  const { can } = useAuth();
-  if (!can("properties.manage")) return <Forbidden />;
+  const { canAny } = useAuth();
+  if (!canAny("properties.manage", "properties.manage_own")) return <Forbidden />;
   return <PropertyEditBody propertyId={propertyId} />;
 }
 
@@ -118,6 +118,10 @@ function PropertyForm({ mode, initial, propertyId = "" }: { mode: "create" | "ed
   const toast = useToast();
   // Clarification 4: in the owner's own workspace the owner is the landlord and always decides.
   const selfManaged = useSelfManaged();
+  const { can } = useAuth();
+  // A landlord in an agency (properties.manage_own) adds a property as its landlord and decides.
+  const landlordAdds = !can("properties.manage");
+  const chooseLandlord = mode === "create" && !selfManaged && !landlordAdds;
   const formRef = useRef<HTMLFormElement>(null);
   const [values, setValues] = useState(initial);
   const [landlord, setLandlord] = useState<LandlordChoice>(EMPTY_LANDLORD);
@@ -133,7 +137,7 @@ function PropertyForm({ mode, initial, propertyId = "" }: { mode: "create" | "ed
         // Self-managed (clarification 4): no landlord means "the owner as primary landlord", and the
         // owner always decides. Explicit values keep the body valid whichever way the regenerated type
         // marks these fields.
-        const body: PropertyIn = selfManaged
+        const body: PropertyIn = selfManaged || landlordAdds
           ? { ...baseBody(values), approval_authority: "landlord", landlord: null }
           : {
               ...baseBody(values),
@@ -162,7 +166,7 @@ function PropertyForm({ mode, initial, propertyId = "" }: { mode: "create" | "ed
 
   const submit = (e: FormEvent) => {
     e.preventDefault();
-    const found = { ...validateProperty(values), ...(mode === "create" && !selfManaged ? validateLandlord(landlord, "landlord") : {}) };
+    const found = { ...validateProperty(values), ...(chooseLandlord ? validateLandlord(landlord, "landlord") : {}) };
     setClientErrors(found);
     if (Object.keys(found).length > 0) {
       setAttempt((a) => a + 1);
@@ -191,7 +195,10 @@ function PropertyForm({ mode, initial, propertyId = "" }: { mode: "create" | "ed
           <TextField label="Bathrooms" name="bathrooms" value={values.bathrooms} onChange={set("bathrooms")} error={errors.bathrooms} inputMode="numeric" maxLength={2} required />
         </div>
       </Card>
-      {mode === "create" && !selfManaged && (
+      {mode === "create" && landlordAdds && !selfManaged && (
+        <p className="text-sm text-body">You will be this property's landlord and decide its applications.</p>
+      )}
+      {chooseLandlord && (
         <Card title="Landlord and applications">
           <div className="space-y-4">
             <LandlordPicker value={landlord} onChange={setLandlord} errors={errors} prefix="landlord" />
```

- [ ] **Step 4: Run the tests and the gate**

Run: `npm test && npm run lint && npm run typecheck && npm run build`
Expected: PASS (33 test files, 299 tests); lint, typecheck and build clean.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/auth/AuthProvider.tsx frontend/src/layout/nav.ts frontend/src/pages/properties/PropertiesList.tsx frontend/src/pages/properties/PropertyActions.tsx frontend/src/pages/properties/PropertyDetail.tsx frontend/src/pages/properties/PropertyForm.tsx frontend/src/pages/listings/ListingsList.tsx frontend/src/pages/listings/ListingEditor.tsx frontend/src/test/fixtures.ts frontend/src/pages/properties/landlord-own.test.tsx frontend/src/pages/properties/properties.test.tsx frontend/src/pages/properties/landlords.test.tsx frontend/src/pages/properties/property-form.test.tsx frontend/src/pages/listings/listing.test.tsx frontend/src/pages/owner.test.tsx
git commit -m "feat(frontend): landlords add and edit their own properties and run their listings" -m "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task L-6: Runbook: the landlord flow for the operator's live run

**Depends on:** L-5.

**Files:**
- Modify: `docs/runbooks/local-dev.md` (new section after "Trying the self-managed flow locally", before line 57 "Running the retention purge by hand")

**Interfaces:**
- Consumes: the accessible names from L-5; the existing local stack steps (sections 1 to 8 of the runbook); Team invite with role **Landlord** (`frontend/src/pages/InviteDialog.tsx`).
- Produces: section "Trying the landlord flow locally", the spec's "Live: one browser run of the landlord flow against the local stack", to be run by the operator.

- [ ] **Step 1: Add the section**

```diff
diff --git a/docs/runbooks/local-dev.md b/docs/runbooks/local-dev.md
index d0fa253..3665632 100644
--- a/docs/runbooks/local-dev.md
+++ b/docs/runbooks/local-dev.md
@@ -54,6 +54,22 @@
    (never one used on the deployed dev site) and reset the
    database (`docker compose down -v`, then `docker compose up --build`), which also removes every other local record.
 
+## Trying the landlord flow locally
+
+A landlord in an agency adds and lets their own properties (`properties.manage_own` and `listings.manage_own`,
+migration 0012). This is the live check for that change; agents do not run it.
+
+1. As the agency admin, open **Team** and invite a landlord with a throwaway address on a real inbox (role
+   **Landlord**). Cognito emails a temporary password. Sign in as the landlord in a private window.
+2. As the landlord, open **My properties** and choose **Add property**. There is no landlord or "who decides" step;
+   the form says "You will be this property's landlord and decide its applications." Add the property.
+3. On the new property's page, **Edit** is shown; **Archive** and the landlord controls are not. Choose
+   **Create listing**, fill it in, add a photo and publish it. It goes live straight away, with no approval step, and
+   **Listings** in the sidebar shows it.
+4. As the agency admin, open **Properties**: the landlord's property and its listing are there, and the admin can edit
+   the property and close the listing.
+5. Invite a second landlord the same way: they see neither the first landlord's property nor its listing.
+
 Running the retention purge by hand: `docker compose run --rm api python -m app.cli purge-applications`.
 
 ## Using the dev S3 bucket from your laptop
```

- [ ] **Step 2: Check the wording**

Run (from the repository root): `git diff -- docs/runbooks/local-dev.md | perl -CSD -ne 'print if /^\+/ && /\x{2014}/'`
Expected: no output (no em dash added).

- [ ] **Step 3: Commit**

```bash
git add docs/runbooks/local-dev.md
git commit -m "docs: runbook steps for a landlord adding and letting their own property" -m "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task L-7: Final verification

**Depends on:** L-4, L-5, L-6.

**Files:** none changed (fix any failure in the task that introduced it, with its own commit).

**Interfaces:**
- Consumes: everything above.
- Produces: a clean branch ready for review; nothing is pushed.

- [ ] **Step 1: Full backend suite, lint, format and types**

Run (from `backend/`): `uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest --cov=app --cov-report=term-missing --cov-fail-under=85 -q`
Expected: PASS (about 800 tests), coverage at least 85%.

- [ ] **Step 2: OpenAPI drift check (the CI step)**

Run (from the repository root): `(cd backend && uv run python -m app.cli export-openapi --out ../frontend/openapi.json) && (cd frontend && npm run gen:api) && git diff --exit-code -- frontend/openapi.json frontend/src/api/schema.d.ts`
Expected: exit code 0, no diff.

- [ ] **Step 3: Frontend tests, types, lint and build**

Run (from `frontend/`): `npm test && npm run typecheck && npm run lint && npm run build`
Expected: PASS; build writes `dist/` (ignored by git).

- [ ] **Step 4: Infrastructure and CI untouched**

Run (from the repository root): `git diff --stat $(git merge-base main HEAD) HEAD -- infra .github docker-compose.yml docker-compose.override.yml docker-compose.dev-aws.yml`
Expected: no output.

- [ ] **Step 5: No em dashes added anywhere on the branch**

Run (from the repository root): `git diff $(git merge-base main HEAD) HEAD | perl -CSD -ne 'print if /^\+/ && /\x{2014}/'`
Expected: no output.

- [ ] **Step 6: Scope check**

Run (from the repository root): `git diff --name-only $(git merge-base main HEAD) HEAD`
Expected: exactly the files in the File Structure table (plus this plan and the spec), and `git status --short` shows nothing staged or modified. Do not push; hand the branch to review (superpowers:requesting-code-review, then superpowers:finishing-a-development-branch).

---

## Self-review against the spec

| Spec item | Where |
|---|---|
| Migration `0012_landlord_own_properties` inserts only into `permissions` and `role_permissions`; downgrade removes them | L-1 Step 3; `test_downgrade_removes_the_own_permissions_and_upgrade_restores_them` |
| `properties.manage_own`, `listings.manage_own` granted to `landlord` | L-1; `test_only_landlords_hold_the_own_permissions`, `test_role_permission_matrix`, matrix pin (L-4) |
| `properties.manage` and `listings.manage` keep the agency-wide meaning | Resolvers unchanged; agency tests unchanged and green |
| Private-landlord workspaces unchanged | Plan-writer note 1; `test_co_owner_in_a_self_managed_workspace_has_no_own_permissions`, `test_own_permissions_do_not_apply_in_a_self_managed_workspace`, owner matrix tests |
| `POST /properties` allowed with rules | L-2; `test_landlord_adds_a_property_and_becomes_its_primary_landlord` |
| Caller becomes only, primary landlord | same test (`landlords` list) |
| `landlord` omitted or null, else 422 "You are the landlord of properties you add" | `test_landlord_may_send_an_explicit_null_landlord_and_landlord_authority`, `test_landlord_cannot_name_another_landlord` |
| `approval_authority` must be `landlord`, else 422 "Properties you add start with you deciding applications" | `test_landlord_cannot_hand_decisions_to_the_agency` |
| Landlord can change approval afterwards | `test_landlord_cannot_archive_or_change_landlords_of_own_property` (last request) |
| Audit `property.create` and `property.landlord_add`, actor the landlord | `test_landlord_adds_a_property_and_becomes_its_primary_landlord` |
| `PATCH /properties/{id}` own only; 404 on another landlord's | `test_landlord_edits_own_property_and_gets_404_on_another_landlords`; matrix (L-4) |
| Archive, landlords, primary refused (403) | `test_landlord_cannot_archive_or_change_landlords_of_own_property`; matrix positive control (L-4) |
| `GET /listings` own only | `test_landlord_lists_only_the_listings_of_own_properties`; matrix (L-4) |
| `POST /properties/{id}/listing`, `GET/PATCH /listings/{id}`, publish, close, photo routes own only | `test_landlord_runs_the_whole_listing_lifecycle_on_own_property`, `test_landlord_gets_404_on_another_landlords_listing_and_each_attempt_is_audited` |
| Listing goes live straight away (no approval step) | lifecycle test (`publish` gives `published`) |
| Agency sees and can edit or close landlord-added properties and listings | `test_agency_staff_see_and_edit_a_property_a_landlord_added`, `test_agency_staff_see_edit_and_close_a_landlords_listing` |
| `PropertyResolver` and `ListingResolver` rules unchanged | No resolver logic change (only a docstring in L-3) |
| RLS still scopes to the agency | No policy change; matrix other-agency tests for the landlord role (L-2, L-3) |
| Another landlord's property: 404 and audited | Plan-writer note 2; `require_own_resource`; tests above and the matrix denied-count assertion |
| Isolation matrix lists the new allowed and refused landlord cases | L-2, L-3, L-4 |
| Frontend: landlord sidebar gains Listings | L-5 nav; `the landlord sidebar has Listings after My properties` |
| `can()` checks accept either permission | `canAny` in L-5 |
| Form hides Landlord and "Who decides applications", shows the explanation | `the add form hides the landlord and approval fields and sends the landlord as decider` |
| Archive, landlord management, set primary, tenancy actions hidden | `on their own property ...` and `landlords see the list and Edit, ...`; tenancy actions keep `tenancies.manage` (landlords lack it) |
| Agency wording kept | `Your agency's own reference for this property.` asserted for the landlord |
| Agency and owner screens unchanged | existing agency and owner tests unchanged and green (L-5 Step 4) |
| OpenAPI regenerated | L-4 Step 3, L-7 Step 2 |
| Live run of the landlord flow | L-6 (operator) |
| Out of scope (agency approval, withdrawing access, staff split by area, landlord tenancies) | not touched |

Placeholder scan: no "TBD", "TODO", "similar to Task", or step without its code. Names used across tasks match: `OWN_PERMISSIONS`, `AGENCY_ONLY_PERMISSIONS`, `require(permission, *alternatives)`, `acts_as_own`, `require_own_resource`, `OWN_LANDLORD`, `OWN_AUTHORITY`, `_visible`, `_locked(ctx, listing_id, action)`, `view_listing`, `OWN_VARIANT`, `OWN_ROUTES`, `_accepted`, `canAny`, `PropertyActions({ property, canArchive })`. Every diff was produced against the real code at commit `8138374` and the whole sequence was run once end to end in a scratch copy: backend 799 tests passing with 97% coverage, frontend 299 tests passing, lint, types and build clean, OpenAPI export unchanged.
