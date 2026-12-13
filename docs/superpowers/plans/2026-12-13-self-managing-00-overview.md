# Self-Managing Landlords Implementation Plan - Overview

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build sub-project 3: a landlord can open their own workspace and manage properties, listings, applications and tenancies without an agency; landlords under an agency can see who can access their properties.

**Architecture:** A self-managed workspace is an `agencies` row with `kind = 'self_managed'` and an `owner_user_id`, so every existing agency-owned table, RLS policy, resolver, flow, retention job and the isolation matrix apply unchanged. A new role `owner_landlord` carries the agency's lettings permissions inside the owner's workspace only. A new `workspaces` module creates and edits workspaces; the agency row is inserted through a `SECURITY DEFINER` function because `app_user` cannot insert agencies. The React app adds the start-workspace flow, owner navigation and the property access card against regenerated OpenAPI types.

**Tech Stack:** As sub-project 2 (Python 3.12, FastAPI, SQLAlchemy 2 async, Alembic, Pydantic v2, Redis; React 18, Vite, TypeScript, Tailwind, TanStack Query, openapi-fetch, MSW, Vitest; Playwright for the operator-run e2e). No infrastructure changes: Cognito self sign-up is already enabled.

**Spec:** `docs/superpowers/specs/2026-12-13-self-managing-landlords-design.md` (builds on the Foundation and Properties and tenancies specs; roadmap `docs/superpowers/specs/2026-12-13-product-roadmap-design.md`)

**Plan files:**
- `2026-12-13-self-managing-00-overview.md` (this file): constraints, clarifications, cross-task contract, task graph
- `2026-12-13-self-managing-01-backend.md`: tasks S-B1 to S-B6
- `2026-12-13-self-managing-02-frontend.md`: tasks S-F1 to S-F4, and S-D1 (docs and e2e)

## Global Constraints

Every Foundation and sub-project 2 global constraint still applies (`2026-12-11-foundation-00-overview.md` and `2026-12-12-properties-00-overview.md`, "Global Constraints"). In particular: API prefix `/api/v1`; RFC 7807 problem JSON; lists `{"items", "next_cursor"}`; CSRF header on cookie writes; code checks permission keys, never role names (except the MFA role set and the role-validity rules below); agency-owned tables have `agency_id` with RLS enabled and forced; the app runs as `app_user`, migrations as `app_migrator`; names, emails and free text never go into logs or audit metadata; unknown and other people's ids return `404`; coverage gate 85%; no company names; no em dashes in any file.

Added for this sub-project:

- Migration `0011_self_managed.py`, revision `"0011"`, down_revision `"0010"`. It must pass the existing non-superuser migration test (`tests/migrations/`), which is extended with seeded self-managed data.
- Every `SECURITY DEFINER` function pins `search_path` (`SET search_path = pg_catalog, public`), revokes `EXECUTE` from `PUBLIC`, grants it to `app_user` only, and is proven by a test in which the function owner is a `NOSUPERUSER NOBYPASSRLS` role.
- Lock order for any new write that touches several rows: agency, then property, then listing, then tenancy (sub-project 2's final review fixed property before listing).
- Copy for owners says "your properties" or the workspace name, never "agency". The public label default is exactly `Private landlord`; the default workspace name is exactly `My properties`.
- Agents never call AWS, never deploy, never run the e2e.

## Spec clarifications adopted by the plan

1. **Co-owners are added from the property's Landlords card**, using the existing "add landlord" endpoint (which invites by email when needed). The owner does not get `staff.invite` or `staff.view`, and the Team page is not shown to owners. This replaces spec 3's "restricted `staff.invite`" and 4.2's "Team page shows co-owners"; co-owners hold the existing `landlord` role in the workspace (spec section 8 decision: same rights as landlords today).
2. **Public listing shape is unchanged.** `PublicAgency.name` returns `agencies.public_label` (which equals the agency name for existing agencies, backfilled by the migration). No frontend change for public pages.
3. **Workspace creation and the session.** `POST /api/v1/workspaces` works from any valid session, including a user-only session (`require_user`). It does not change the active membership. The frontend then calls the existing `POST /api/v1/auth/switch-membership` with the returned `membership_id`; because `owner_landlord` is in the MFA role set, the switch yields `mfa_setup_required: true` when TOTP is not enrolled and the existing MFA setup page takes over.
4. **Property creation in a self-managed workspace:** `PropertyIn.landlord` becomes optional. When the active workspace is `self_managed`, a missing `landlord` means "the owner as primary landlord"; `approval_authority` may be omitted (stored as `landlord`) and `agency` is refused with `422`. In an `agency` workspace both stay required exactly as today.
5. **Erasure blocker** for the owner: key `owns_workspace_properties` when the person owns a self-managed workspace that has any property (archived or not).
7. **Frontend plan-writer notes (adopted):** in self-managed workspaces the frontend sends `landlord: null, approval_authority: "landlord"` explicitly, so S-B4 accepts an explicit null; owners never call `GET /members` (no `staff.view`), so co-owners and manually added tenants are invited by email; there is no people-list endpoint, so the owner's People item opens a "Coming soon" page (erasure stays reachable from person links); owner Listings and Tenancies list pages use the existing list endpoints.
8. **Backend plan-writer notes (adopted):** the SECURITY DEFINER function's search_path is `pg_catalog, public, pg_temp`; it also requires `p_owner = app.user_id`, checks the name length and generates a random `landlord-<hex>` slug (public listings show the slug, so it must not reveal a name); 0011 adds an owner-only `memberships_owner_insert` policy and an `agencies` UPDATE grant on (`name`, `public_label`) limited by policy to the scoped self-managed row; `public_label` has no default (seed-agency and factories pass it); `agency_kind` lives on `Ctx`, not `AuthState`; switch-membership checks TOTP for elevated target roles (503 if the identity provider cannot answer); the decide rule changes so review holders decide as the agency only in agency workspaces; a `landlord` given at property creation in a workspace becomes a non-primary co-owner; `owns_workspace_properties` looks only at the current workspace; the access endpoint returns 404 to `properties.manage` holders and in non-agency workspaces; CI OpenAPI drift passes only after S-F4.
6. **Agency rename** is out of scope: `PATCH /api/v1/workspaces/current` needs the new permission `workspace.manage`, granted to `owner_landlord` only.

## Cross-task contract

### Database (S-B1)

```sql
ALTER TABLE agencies ADD COLUMN kind text NOT NULL DEFAULT 'agency' CHECK (kind IN ('agency', 'self_managed'));
ALTER TABLE agencies ADD COLUMN owner_user_id uuid NULL REFERENCES users (id);
ALTER TABLE agencies ADD COLUMN public_label text;            -- backfilled to name, then SET NOT NULL, CHECK length 1..80
ALTER TABLE agencies ADD CONSTRAINT agencies_owner_kind CHECK ((kind = 'self_managed') = (owner_user_id IS NOT NULL));
CREATE UNIQUE INDEX agencies_one_self_managed_per_owner ON agencies (owner_user_id) WHERE kind = 'self_managed';
-- roles: insert 'owner_landlord'; permissions: insert 'workspace.manage'
-- role_permissions for owner_landlord: every permission agency_admin holds EXCEPT staff.view, staff.invite,
--   staff.remove and properties.set_approval; PLUS workspace.manage. (The migration selects them from
--   agency_admin's grants minus the exclusions, so the set follows the seeded data.)
-- trigger properties_self_managed_authority: BEFORE INSERT OR UPDATE ON properties: if the agency is
--   self_managed and NEW.approval_authority <> 'landlord' -> raise check_violation
-- trigger memberships_owner_landlord_rule: BEFORE INSERT OR UPDATE ON memberships: a row with role
--   owner_landlord must belong to an agency of kind self_managed whose owner_user_id = NEW.user_id
-- function create_self_managed_workspace(p_owner uuid, p_name text, p_label text) RETURNS TABLE
--   (agency_id uuid, membership_id uuid) SECURITY DEFINER: inserts the agencies row (slug generated like
--   0004's backfill, unique) and the active owner_landlord membership; raises unique_violation if the
--   owner already has one
```

### Backend Python (exact names)

```python
# app/access/models.py
ROLE_KEYS = ("agency_admin", "agency_staff", "landlord", "tenant", "applicant", "owner_landlord")
AgencyKind = Literal["agency", "self_managed"]     # app/access/schemas.py
# Agency model gains: kind: Mapped[str], owner_user_id: Mapped[UUID | None], public_label: Mapped[str]

# app/access/service.py
ELEVATED_ROLES = frozenset({"agency_admin", "agency_staff", "owner_landlord"})   # MFA required
# ActiveMembership gains agency_kind: str (after agency_name); repository MembershipRow likewise
# grant_membership keeps refusing ELEVATED_ROLES (owner_landlord is never granted through it)

# app/auth/deps.py
# AuthState / Ctx expose agency_kind: str for the active membership ("agency" | "self_managed")

# app/workspaces/  (S-B2): models are not needed (agencies lives in access); router, schemas, service, repository
async def create_workspace(ctx: UserCtx, *, name: str, public_label: str) -> WorkspaceCreated: ...
async def get_current_workspace(ctx: Ctx) -> WorkspaceOut: ...
async def update_current_workspace(ctx: Ctx, *, name: str | None, public_label: str | None) -> WorkspaceOut: ...

# app/properties/service.py (S-B3)
async def property_access(ctx: Ctx, property_id: UUID) -> PropertyAccessOut: ...
```

Audit actions (ids and kinds only in metadata): `workspace.create`, `workspace.update`, `property.access_view`.

### API schemas (Pydantic class names = OpenAPI component names)

| Schema | Fields |
|---|---|
| `WorkspaceIn` (S-B2) | `name` (1-120, trimmed, default not applied server-side), `public_label` (1-80, trimmed) |
| `WorkspaceUpdate` (S-B2) | `name?`, `public_label?` (at least one) |
| `WorkspaceOut` (S-B2) | `id`, `name`, `kind` (`agency`/`self_managed`), `public_label` |
| `WorkspaceCreatedOut` (S-B2) | `workspace: WorkspaceOut`, `membership_id` |
| `PropertyAccessOut` (S-B3) | `agency_name`, `managed_since` (date: earliest `property_landlords.created_at` for the caller on this property), `members: PropertyAccessMemberOut[]` |
| `PropertyAccessMemberOut` (S-B3) | `full_name`, `role` (`agency_admin`/`agency_staff`) |
| `MembershipOut` (existing, S-B1) | adds `agency_kind` |
| `NewMembershipOut` (existing, S-B1) | adds `agency_kind` |
| `PropertyIn` (existing, S-B4) | `landlord` and `approval_authority` become optional (clarification 4) |
| `PersonOut.erase_blockers` (existing, S-B5) | may contain `owns_workspace_properties` |

### Endpoints

| Method | Path | Auth | Success | Errors |
|---|---|---|---|---|
| POST | `/api/v1/workspaces` | `require_user` (cookie needs CSRF) | 201 `WorkspaceCreatedOut` | 409 type `workspace-exists`; 422 validation |
| GET | `/api/v1/workspaces/current` | any active membership | 200 `WorkspaceOut` | 403 without membership |
| PATCH | `/api/v1/workspaces/current` | `workspace.manage` | 200 `WorkspaceOut` | 403 audited; 422 |
| GET | `/api/v1/properties/{property_id}/access` | `properties.view`, caller is a landlord of the property, workspace kind `agency` | 200 `PropertyAccessOut` | 404 otherwise (including self-managed workspaces and staff callers) |

### Frontend (exact names)

```ts
// src/auth: the me/membership types gain agency_kind ("agency" | "self_managed") from the regenerated schema
// src/pages/workspaces/StartWorkspace.tsx   (S-F1)  route /start-workspace
// src/pages/properties/PropertyAccessCard.tsx (S-F3)
export function isSelfManaged(me: Me): boolean;   // src/auth/workspace.ts (S-F1): active membership agency_kind === "self_managed"
```

Accessible names the e2e relies on: button `Manage my own properties`, heading level 1 `Start managing your properties`, fields `Workspace name` and `Name shown on listings`, button `Create workspace`, region `Who can access this property`.

## Task graph

| ID | Task | Depends on |
|---|---|---|
| S-B1 | Migration 0011, models, role sets, `agency_kind` in auth and memberships, non-superuser proofs | - |
| S-B2 | `workspaces` module: create, get, update; audit; MFA on switch | S-B1 |
| S-B3 | Property access transparency endpoint | S-B1 |
| S-B4 | Property creation and approval authority in self-managed workspaces | S-B1 |
| S-B5 | Erasure blocker, public label on public listings, retention coverage | S-B1 |
| S-B6 | Isolation matrix: `owner_landlord` and new routes; OpenAPI export; full backend gate | S-B2, S-B3, S-B4, S-B5 |
| S-F1 | Start-workspace flow, `isSelfManaged`, switcher label | S-B2 (contract only; builds against MSW) |
| S-F2 | Owner navigation and hidden controls (approval authority, Team) | S-F1 |
| S-F3 | Property access card | S-B3 (contract only) |
| S-F4 | Erase blocker copy, regenerate types, frontend gate | S-B6, S-F1, S-F2, S-F3 |
| S-D1 | Runbook updates and operator-run e2e for a self-managed landlord | S-F4 |

Execution waves: (1) S-B1, S-F1; (2) S-B2, S-B3, S-B4, S-B5, S-F2, S-F3; (3) S-B6; (4) S-F4; (5) S-D1.
