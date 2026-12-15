# Self-Managing Landlords (Sub-project 3) - Design Spec

> **Update 2026-12-16:** two-factor sign-in was removed by owner decision (branch `remove-two-factor`). Statements below that require MFA or TOTP for elevated roles are superseded; `ELEVATED_ROLES` still controls how those roles are granted (invite or workspace only).

Status: approved 2026-12-13 (open questions resolved with the proposals, section 8).
> **Superseded in part by the plan overview** (`docs/superpowers/plans/2026-12-13-self-managing-00-overview.md`, clarifications 1, 7 and 8, and its decide-rule ruling). Where this spec mentions `staff.view`, a restricted `staff.invite`, a Team page for co-owners, a "Co-owners" nav item, or "the decide rule needs no change", the overview wins: owners have no staff permissions and no Team page, co-owners are invited from a property's Landlords card, and in a self-managed workspace the owner and co-owners always decide. Sections 2, 3, 4.2 and 6 are the ones affected. Later sub-projects must build on the overview.

Builds on: `2026-12-11-foundation-design.md` and `2026-12-12-properties-tenancies-design.md` (all their rules apply unless this spec changes them). Roadmap: `2026-12-13-product-roadmap-design.md`.

## 1. Scope and decisions

The blueprint treats landlords as customers in their own right: "a landlord or authorised agency creates a property profile and publishes a listing". Today every landlord sits under an agency. This sub-project lets a landlord manage their own properties without an agency, and gives landlords under an agency visibility of who can access their properties.

| Decision | Choice |
|---|---|
| How a self-managing landlord is modelled | As a **workspace**: an `agencies` row with `kind = 'self_managed'`, owned by the landlord. Every existing agency-owned table, RLS policy, permission check, flow, retention job and the isolation matrix work unchanged |
| Who can create one | Any signed-in user, through self sign-up (already enabled). One self-managed workspace per user |
| The landlord's role in it | New role `owner_landlord`: the agency capabilities over properties, listings, applications, checks, decisions, tenancies and erasure, within their own workspace only |
| Approving tenants | Always the landlord: `approval_authority` is fixed to `landlord` in self-managed workspaces and the delegation control is hidden |
| Second factor (TOTP) | Required for `owner_landlord`, as for agency admins and staff: they handle Right to Rent results, incomes and erasure |
| Co-owners | The owner can invite a co-owner as a `landlord` of a specific property (existing invite flow, role restricted to `landlord`). Staff, helpers and other owners are out of scope |
| Agency access transparency | A landlord under an agency can see, per property, the managing agency and the agency members who can access it. Read-only |
| Landlord-granted granular permissions, withdrawing an agency, moving a property between workspaces | Out of scope; sub-project 10 (Expansion). Recorded so the blueprint's permission model is not lost |

Alternatives considered and rejected:

- **Properties with an optional agency (`agency_id` nullable, landlord-owned rows).** Rewrites RLS on every table, every composite foreign key and the isolation matrix. High risk to the built isolation guarantees.
- **Separate landlord-only tables and screens.** Duplicates every module (properties, listings, applications, tenancies) and every later sub-project would have to be built twice.

Out of scope: billing and plans (sub-project 11), messaging (7), moving a property between an agency and a landlord (10), agency staff permission groups (10).

## 2. Data model

| Change | Detail |
|---|---|
| `agencies.kind` | New column `kind text NOT NULL DEFAULT 'agency' CHECK (kind IN ('agency', 'self_managed'))`. Existing rows stay `agency` |
| `agencies.owner_user_id` | Nullable; set only for `self_managed`. Partial unique index: one self-managed workspace per owner. `CHECK ((kind = 'self_managed') = (owner_user_id IS NOT NULL))` |
| `agencies.public_label` | Text shown on public listings. Defaults: the agency name for `agency`; "Private landlord" for `self_managed` (never the person's name unless they change it) |
| `roles` | New preset `owner_landlord` |
| `role_permissions` | `owner_landlord` gets every lettings permission `agency_admin` has (properties, landlords, listings, applications, checks, decide, tenancies, people erase, audit view) plus `staff.view`, and a restricted `staff.invite` (see 3). Not `properties.set_approval` |
| Trigger | In a `self_managed` workspace, `properties.approval_authority` must be `landlord` (insert and update), enforced in the database |

The migration follows the 0001 to 0010 chain and must pass the non-superuser migration test.

## 3. Roles, permissions and per-record access

- An `owner_landlord` membership is always `active` in exactly one workspace, the one they own. Granting that role to anyone else, or in a `kind = 'agency'` row, is refused (service rule and a database check through a trigger on `memberships`).
- `staff.invite` for `owner_landlord` allows only the `landlord` role, and only together with linking the invitee to one of the owner's properties. Other roles return `403`, audited.
- The decide rule from sub-project 2 needs no change: the owner is added as primary landlord on every property they create, and authority is always `landlord`.
- Per-record access for tenants and applicants in self-managed workspaces is unchanged.
- MFA: the session rule adds `owner_landlord` to the roles that require TOTP. Until enrolled, the user gets the existing restricted "set up MFA" session.

## 4. Flows

### 4.1 Starting a workspace

1. A signed-in user chooses "Manage my own properties" (on the access screen when they have no membership, or from their profile).
2. They confirm a workspace name (default "My properties") and the public label (default "Private landlord").
3. In one transaction: create the `agencies` row (`kind = 'self_managed'`, `owner_user_id`), the `owner_landlord` membership (active), and audit `workspace.create`. A second attempt returns `409`.
4. If TOTP is not enrolled, the next session is the restricted MFA-setup session; after enrolment they land on their dashboard.

Rate limit: one creation per user (enforced by the unique index) and the Foundation per-IP limits.

### 4.2 Working in the workspace

The owner uses the sub-project 2 flows with the agency capabilities. Differences:

- Creating a property adds the owner as primary landlord automatically. Approval authority is fixed and not shown.
- The public listing page shows `public_label`, never the owner's name or email.
- Applicants apply exactly as today; the owner reviews, records checks and decides.
- The Team page shows co-owners only and the "Invite co-owner" action.

### 4.3 Agency access transparency

On each property, a landlord in an `agency` workspace sees a "Who can access this property" card: the agency name, "managed since" (when they became a landlord of the property), and the list of active agency admin and staff members (name and role, no emails). Audited view: `property.access_view`.

### 4.4 Switching

A user can own a self-managed workspace and also be a landlord, tenant or applicant in agency workspaces. The existing membership switch covers it; the switcher shows the workspace kind ("Your properties" or the agency name).

### 4.5 Erasure and retention

- The daily application purge already runs for every agency row, so it covers self-managed workspaces.
- An owner can erase applicants and former tenants in their workspace with the existing rules.
- Erasing the owner themselves is refused while their workspace has any property (plain-words reason: "Archive or hand over the properties first"). Closing a workspace is out of scope.

## 5. API

| Method | Path | Permission | Notes |
|---|---|---|---|
| POST | `/api/v1/workspaces` | signed-in user, no existing self-managed workspace | Body: `name`, `public_label`. 201 with the workspace and membership. 409 if one exists |
| GET | `/api/v1/workspaces/current` | any member | Name, kind, public label |
| PATCH | `/api/v1/workspaces/current` | `owner_landlord` | Name and public label only |
| GET | `/api/v1/properties/{id}/access` | `properties.view` and landlord of the property, in an `agency` workspace | Agency name, managed since, member list |

`/api/v1/auth/me` and the membership list gain `agency_kind`. Public listing payload: `agency_name` is replaced by `public_label` (the field keeps its meaning for agencies). Every new route joins the isolation matrix and the route coverage test.

## 6. Frontend

| Screen | Change |
|---|---|
| Access screen (no membership) | "Manage my own properties" action next to the existing messages |
| Start workspace | Name and public label form, then MFA enrolment if needed |
| Navigation for `owner_landlord` | Dashboard, Properties, Listings, Applications, Tenancies, People, Co-owners, Profile. Copy says "your properties", never "agency" |
| Property form | No approval authority control in self-managed workspaces |
| Property detail (landlord in an agency) | "Who can access this property" card |
| Membership switcher | Shows workspace kind |

## 7. Testing

- Migration: `kind`, owner and trigger rules, run as the non-superuser owner with seeded data, upgrade and downgrade.
- Workspace creation: success, second attempt 409, MFA required, audit row, public label never the owner's name by default.
- `owner_landlord` cannot be granted to others or in an agency; invite restricted to co-owner landlords.
- Approval authority locked to `landlord` in self-managed workspaces (API and database).
- Isolation matrix: add `owner_landlord` with cookie and bearer; a self-managed workspace cannot reach an agency's records or another landlord's workspace, and the reverse.
- Access transparency: only landlords of the property see it; no emails exposed.
- Frontend: start flow, navigation, hidden controls, access card.

## 8. Review decisions (2026-12-13)

All three resolved with the proposals: co-owners act as landlords do today (view and decide); the default public label is "Private landlord"; agency takeover of a self-managed property is deferred to sub-project 10.

Original questions:

1. Should co-owners be able to approve tenants and manage listings, or only view? Proposal: same as a landlord today (view and decide).
2. Is "Private landlord" the right default public label?
3. Should an agency be able to take over a self-managed property later (sub-project 10), and should that be designed now? Proposal: later.
