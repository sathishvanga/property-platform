# Agency onboarding, People and the operator console (Sub-project 12) Implementation Plan - Overview

> **For the builder:** work through the plans task by task, in the order below. Steps use checkbox (`- [ ]`) syntax for tracking. By the owner's rule for this repository, no skill or plugin workflow is used to build this: follow the steps as written.

**Goal:** A signed-in person creates a letting agency with one form and is its admin at once, with no command and no AWS credentials. A new agency works privately straight away and can advertise after one look by a platform operator. One People area shows the team, landlords and tenants of a workspace with each person's role and invite state, and the actions to invite, resend, cancel, remove, restore and change role. The operator gets a console: overview, every workspace with counts, the advertising review queue, suspend and reinstate, inviting a recovery admin, creating an agency for someone, the list of operators, a log of operator actions and an account lookup for support.

**Architecture:** Migration `0024_agency_onboarding` adds status, advertising and profile columns to `agencies`, invite timing to `memberships`, `users.last_login_at`, two tables (`marketplace_advertisers`, public data kept by a trigger; `operator_actions`, reachable only inside functions), triggers, owner-role policies, permissions 50 to 55 and a set of `SECURITY DEFINER` functions: `create_agency`, `request_advertising_review`, `agencies_for_reminders` and the `operator_*` family. The runtime role still cannot insert or list agencies and the operator session still never has an agency scope. Backend code: `app/workspaces/` gains agency sign-up, settings, advertising and the checklist; `app/access/` gains invite delivery, expiry, accept, restore, role change and leave; `app/people/` gains the list; a new package `app/platform/` holds the operator console; `app/core/account_email.py` sends the account emails; `app/auth/deps.py` refuses writes in a suspended workspace; `app/marketplace/search.py` gets the single `public_filter()`. The React app gains the sign-up page, the checklist, People, agency settings, banners, Join and seven operator pages. The public site gains `/for-letting-agents`, `/terms` and the "About this agent" block.

**Tech Stack:** As the sub-project 9 plans (Python 3.12, uv, FastAPI, SQLAlchemy 2 async, asyncpg, Alembic, Pydantic v2; pytest, testcontainers; React 18, Vite, TypeScript, TanStack Query, openapi-fetch, MSW, Vitest; Next.js route handlers for the public site; AWS CDK in Python). No new dependencies.

**Spec:** `docs/superpowers/specs/2026-12-22-agency-onboarding-people-design.md` (decisions D1 to D44, binding). House style and task shape follow `docs/superpowers/plans/2026-12-22-renewals-move-out-00-overview.md`.

**Base:** branch `onboarding` off `move-out` at `7aad26d`, plus the commits that add the spec and these plans. Work on that branch.

## Plans and order

| Part | Plan | Produces | Depends on |
|---|---|---|---|
| 01 | `2026-12-22-agency-onboarding-01-backend.md` | Migration 0024, advertising gate and public filter, suspension, agency sign-up, settings and checklist, invites, People list and member actions, the operator console API, isolation matrix, wording test, regenerated client types | - |
| 02 | `2026-12-22-agency-onboarding-02-frontend.md` | Sign-up, Join, checklist, People, person page, Profile, agency settings, banners, seven operator pages, wording test | 01 |
| 03 | `2026-12-22-agency-onboarding-03-public-site-runbook-verification.md` | Public pages and the "About this agent" block, routing of the two new public paths, runbooks, final verification | 02 |

### All tasks

| ID | Task | Part | Depends on |
|---|---|---|---|
| B-1 | Migration 0024, models, config, factories, schema and function tests | 01 | - |
| B-2 | Advertising gate on publish, `public_filter()`, the advertiser on the public listing | 01 | B-1 |
| B-3 | Suspension: write guard in `get_ctx`, statuses in `/auth/me`, reminders skip suspended workspaces | 01 | B-1 |
| B-4 | Agency sign-up: `POST /api/v1/agencies`, account emails, `return_to`, the local-only seed | 01 | B-3 |
| B-5 | Workspace settings, asking for another review, the Get started checklist | 01 | B-4 |
| B-6 | Invites: delivery paths, expiry, Accept, resend gap, daily cap, adding without an invite | 01 | B-4 |
| B-7 | People list, restore, change role, leave, resend all pending, person page access and history | 01 | B-6 |
| B-8 | Operator console 1: overview, workspaces, workspace page, advertising, suspend, reinstate | 01 | B-5 |
| B-9 | Operator console 2: recovery admin, create agency, operators, activity, account lookup | 01 | B-7, B-8 |
| B-10 | Isolation matrix, wording test, erasure, regenerated client types | 01 | B-9 |
| F-1 | Client types in use: `me` additions, labels, fixtures, suspended banner, sign-in return paths | 02 | B-10 |
| F-2 | Start an agency, the no-access screen, pending invites and Join | 02 | F-1 |
| F-3 | Home notices and the Get started card and page | 02 | F-2 |
| F-4 | People: tabs, list, search, filter, row actions, invite dialog; `/team` redirect; menu | 02 | F-3 |
| F-5 | Person page access and history; Profile "Your workspaces" and Leave | 02 | F-4 |
| F-6 | Agency settings and workspace settings with the rename confirmation; listings notice | 02 | F-5 |
| F-7 | Operator: menu, Overview, Agencies list, workspace page and dialogs, Create an agency | 02 | F-6 |
| F-8 | Operator: Operators, Activity, Accounts | 02 | F-7 |
| F-9 | Frontend wording test | 02 | F-8 |
| P-1 | Public site: `/for-letting-agents`, `/terms`, "About this agent", robots, sitemap, footer | 03 | B-10 |
| I-1 | Infrastructure code: route the two new public paths to the public site | 03 | P-1 |
| R-1 | Runbooks: local trial, release notes, first operator, seed-agency retired as onboarding | 03 | F-9, I-1 |
| V-1 | Final verification | 03 | R-1 |

B-2 and B-3 both start from B-1; write them in the order above (B-3's diff to the isolation matrix starts from B-2's state). B-6 and B-5 both follow B-4; write B-5 first.

## Global Constraints

Every constraint of the earlier overviews still applies (`2026-12-11-foundation-00-overview.md` to `2026-12-22-renewals-move-out-00-overview.md`). Every task implicitly includes the lines below.

- No em dashes in any file (use a hyphen or rephrase); UK English; no company names anywhere.
- Commits: Conventional Commits on branch `onboarding`, each ending with exactly one trailer line naming the model that did the work, passed with `--trailer`, for example `Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>`. Keep git hooks on. Never commit to `main`, never amend with hooks off; never push, merge, deploy, call AWS or run the live browser run.
- Run backend commands from `backend/`, frontend commands from `frontend/`, public-site commands from `public-site/`, CDK commands from `infra/`. Node: `export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"` first in every shell that runs `npm` or `npx`.
- Integration tests use the testcontainers fixtures in `backend/tests/conftest.py` (Docker must be running) and are marked `pytestmark = pytest.mark.integration`. The test database is shared by the session and never truncated: tests make their own agencies and users and assert on their own rows only. **Counts across the platform (the operator overview, list totals, the activity log) are asserted as differences or by searching for the test's own names, never as absolute numbers.**
- Backend gate for every backend task: `uv run ruff check . && uv run ruff format --check . && uv run mypy app` plus `uv run pytest -q --deselect tests/integration/test_deps.py::test_rotated_token_is_saved_even_if_the_request_is_cancelled`. Frontend gate: `npm run lint && npm run typecheck && npm test`. Public site gate: `npm run lint && npm run typecheck && npm test`. Infra gate: `uv run pytest -q` in `infra/`.
- The client types are regenerated once, in B-10: `(cd backend && uv run python -m app.cli export-openapi --out ../frontend/openapi.json) && (cd frontend && npm run gen:api) && (cd public-site && npm run gen:api)`. Never edit `openapi.json` or `schema.d.ts` by hand.
- Names, emails, reasons, notes and any other free text never go into logs, audit metadata or email bodies (ids, action names, role keys, field names, dates and counts only).
- **Wording:** no agency-facing or public text in this sub-project uses "verified", "compliant", "compliance", "accredited", "regulated", "vetted" or "approved"; an empty item reads "Not recorded". Operator screens may say "Approve". B-10 and F-9 check it with tests.
- **Edits.** New files are given in full. A change to an existing file is an **Edit**: a `Find` block that occurs exactly once in the file as the previous step left it, and a `Replace with` block. If a `Find` block is not found exactly once, stop: an earlier step was applied differently or the code has moved. Where a step says "add" without a Find block (a list entry in a long test table), the step names the exact list and the line to add.
- **Confirm marks.** A step marked **Confirm** names a helper, column or file the planner did not open; check it against the code before using it and adjust the step, not the spec.
- **Numbering (spec D44).** Before B-1, run `uv run alembic heads` and `SELECT max(id) FROM permissions`. If head is not `0023` or the highest permission id is not 49 (the activity-timelines branch landed first), use the next free revision and ids everywhere these plans say `0024` and 50 to 55, and change nothing else.
- Lock order wherever several rows are locked: the per-agency advisory lock (`hashtextextended(agency_id, 0)`, as `remove_member` takes it), then membership rows. Operator functions lock the `agencies` row first, then take the per-agency advisory lock when they touch memberships. Every check is read again under the locks.
- No operator route ever calls `set_db_scope` with an agency. No agency route ever calls an `operator_*` function.

## What goes wrong with these features, and where this plan stops it

| Risk | How it is prevented | Tested in |
|---|---|---|
| A scripted or bad actor creates agencies | Signed-in, verified email; 3 per account counted under a lock inside `create_agency`; 5 a minute per IP; name rules | B-1, B-4 |
| A new agency advertises before anyone has looked | Starts `waiting`; publish refused; public reads require a live advertiser | B-2 |
| Impersonation by renaming after approval | Trigger `agencies_label_review` sends the workspace back to `waiting`; approval names the label it was made for | B-1, B-8 |
| A public query forgets the visibility rule | One `public_filter()`; a unit test fails on a bare `hidden_at` filter in the public modules; `published_listing_agency` checks the same flag | B-2 |
| Invite email used to phish | Fixed text with no names; daily cap per workspace; 10 minute gap; IP rate limit | B-6 |
| An invite lives for ever | `invite_sent_at`; activation only inside `invite_valid_days`, at sign-in and at Accept | B-6 |
| An agency left with no admin | Remove, role change and leave share the per-agency lock and recount under it; the operator can add an admin | B-7, B-9 |
| A person holds both team roles | Invite refuses the second team role; role change swaps in one transaction; `operator_add_admin` ends the staff row | B-6, B-7, B-9 |
| A suspended workspace keeps working through some path | The guard is in `get_ctx`; a matrix test walks every unsafe agency route in both auth modes; public side through the advertiser flag | B-3, B-10 |
| The operator reads workspace records | No agency scope; only `operator_*` functions; each checks `platform_operators`; answers asserted to hold no tenant, tenancy or property address | B-1, B-8, B-9, B-10 |
| An ordinary session calls an operator function | The function raises `insufficient_privilege`; `operator_actions` has no runtime grant | B-1 |
| Reasons or emails leak into audit or logs | Audit metadata is built from ids only; tests search `audit_log` for the reason text and the looked-up email | B-8, B-9 |
| The last operator is removed, or two removals race | One advisory lock and a recount inside `operator_revoke`; self-removal refused there | B-1, B-9 |
| Open redirect through `return_to` | Fixed allow-list of three shapes on server and client | B-4, F-1 |
| The seed command used in a shared environment | Refuses unless `PP_ENV=local` | B-4 |

## Shared contracts

### Database (migration `0024_agency_onboarding.py`)

As spec section 7. Names used by the code: tables `marketplace_advertisers`, `operator_actions`; columns `agencies.status`, `advertising_status`, `advertising_note`, `suspension_note`, `contact_email`, `contact_phone`, `office_address`, `office_postcode`, `redress_scheme`, `redress_number`, `cmp_state`, `cmp_scheme`, `cmp_number`, `fees_url`, `terms_version`, `terms_accepted_at`, `terms_accepted_by`, `created_by`, `checklist_dismissed_at`; `memberships.invite_sent_at`, `memberships.status_changed_at`; `users.last_login_at`; `platform_operators.granted_by_user_id`; constraints `agencies_cmp_scheme`, `agencies_stated_agency_only`, `agencies_terms`; triggers `agencies_label_review`, `agencies_advertiser_sync`, `memberships_status_changed`; policies `agencies_agency_update`, `agencies_owner_update`, `memberships_owner_update`, `properties_owner_select`, `tenancies_owner_select`, `audit_log_owner_select`, `operator_actions_owner`; functions `create_agency`, `create_self_managed_workspace` (replaced), `request_advertising_review`, `published_listing_agency` (replaced), `agencies_for_reminders`, `operator_check`, `operator_workspace_row`, `operator_overview`, `operator_workspaces`, `operator_workspace`, `operator_workspace_action`, `operator_create_agency`, `operator_add_admin`, `operator_account`, `operator_resend_invite`, `operator_grant`, `operator_revoke`, `operator_activity`. Refusal words raised with SQLSTATE `P0001`: `agency_limit`, `not_refused`, `not_found`, `no_change`, `stale_state`, `not_agency`, `already_admin`, `not_pending`, `too_soon`, `no_account`, `already_operator`, `not_operator`, `self`, `last_operator`.

### API

As spec section 8. Rate limit buckets: `agency-create` (`rate_limit_agency_create_per_minute`), `account-lookup` (`rate_limit_account_lookup_per_minute`), existing `invite` and `auth`.

### Config (`app/core/config.py`)

`terms_version: str = "2026-12-draft"`, `support_email: str = ""`, `invite_valid_days: int = Field(7, ge=1, le=30)`, `invite_daily_cap: int = Field(200, ge=1)`, `invite_resend_gap_minutes: int = Field(10, ge=0, le=1440)`, `rate_limit_agency_create_per_minute: int = Field(5, ge=1)`, `rate_limit_account_lookup_per_minute: int = Field(10, ge=1)` (environment `PP_TERMS_VERSION`, `PP_SUPPORT_EMAIL`, `PP_INVITE_VALID_DAYS`, `PP_INVITE_DAILY_CAP`, `PP_INVITE_RESEND_GAP_MINUTES`, `PP_RATE_LIMIT_AGENCY_CREATE_PER_MINUTE`, `PP_RATE_LIMIT_ACCOUNT_LOOKUP_PER_MINUTE`). `GET /api/v1/auth/me` returns `support_email` (null when empty) so the app can show it.

### Messages, verbatim

Spec section 8.4 is the list. The backend keeps each message as a module constant next to the code that raises it; the frontend never rewrites a server message, it shows `detail`.

### Audit actions

Spec section 7.7. Operator actions: `agency_id` null, `actor_user_id` the operator, metadata `{"action_id": "<operator_actions.id>"}` and nothing else.

### Emails

Spec section 10. All through `app.core.account_email.send_account_emails`, after the commit.

### Commands

`python -m app.cli seed-agency` exits with code 2 and "seed-agency is a local development seed: it runs only with PP_ENV=local" in any other environment. `grant-operator`, `revoke-operator` and `list-operators` are unchanged. `purge-applications` output is unchanged.

### Frontend

New folders `src/pages/agency/` (`StartAgency.tsx`, `agencyForm.ts`, `AgencyFields.tsx`, `AgencySettings.tsx`, `GetStarted.tsx`, `AdvertisingNotice.tsx`, `Join.tsx`, `PendingInvites.tsx`, `queries.ts`, tests) and files in `src/pages/people/` (`PeoplePage.tsx`, `PeopleRow.tsx`, `InviteDialog.tsx`, `PeopleDialogs.tsx`, `AccessCard.tsx`, `queries.ts`, `labels.ts`, tests) and `src/pages/operator/` (`Overview.tsx`, `Workspaces.tsx`, `WorkspacePage.tsx`, `WorkspaceDialogs.tsx`, `CreateAgency.tsx`, `Operators.tsx`, `Activity.tsx`, `Accounts.tsx`, tests); `src/layout/WorkspaceBanner.tsx`. `src/pages/Team.tsx` and `src/pages/InviteDialog.tsx` are deleted. Query keys: `["people", group, q, state, page]`, `["workspace", "current"]`, `["getting-started"]`, `["operator", "overview"]`, `["operator", "workspaces", filters]`, `["operator", "workspace", id]`, `["operator", "operators"]`, `["operator", "activity", filters]`.

## Repository file map (new and changed)

- Backend new: `backend/migrations/versions/0024_agency_onboarding.py`; `backend/app/core/account_email.py`, `backend/app/core/db_errors.py`; `backend/app/workspaces/{agencies,advertising,getting_started,names}.py`; `backend/app/access/{invites,members}.py`; `backend/app/people/listing.py`; `backend/app/platform/{__init__,schemas,repository,service,router}.py`; tests `backend/tests/integration/test_onboarding_schema.py`, `test_operator_functions.py`, `test_advertising_gate.py`, `test_suspension.py`, `test_agency_signup_api.py`, `test_workspace_settings_api.py`, `test_getting_started_api.py`, `test_invites.py`, `test_people_list_api.py`, `test_member_actions_api.py`, `test_operator_workspaces_api.py`, `test_operator_admin_api.py`, `test_operator_operators_api.py`, `test_operator_activity_api.py`, `test_operator_accounts_api.py`; `backend/tests/unit/test_agency_names.py`, `test_invite_state.py`, `test_public_filter_used.py`, `test_onboarding_wording.py`; `backend/tests/isolation/test_suspended_workspace.py`.
- Backend changed: `app/access/{models,repository,schemas,service,router}.py`, `app/auth/{deps,router,schemas,service,idp}.py`, `app/workspaces/{repository,schemas,service,router}.py`, `app/people/{router,schemas,service,repository,erasure}.py`, `app/listings/service.py`, `app/marketplace/{models,search,reports,schemas}.py`, `app/core/{config,maintenance}.py`, `app/rent/reminders.py`, `app/move_out/reminders.py`, `app/properties/router.py`, `app/tenancies/router.py`, `app/models_registry.py`, `app/main.py`, `app/cli.py`; tests `factories.py`, `fakes.py`, `auth_helpers.py`, `test_reference_data.py`, `test_return_to.py`, `test_cli.py`, `test_members_api.py`, `test_workspaces_api.py`, `test_people_api.py`, `tests/isolation/test_isolation_matrix.py`; new `tests/unit/test_terms_version.py` (V-1).
- Frontend: as "Frontend" above, plus `src/routes.tsx`, `src/layout/{nav.ts,AppLayout.tsx}`, `src/auth/loginRedirect.ts`, `src/api/client.ts`, `src/pages/{AccessChanged,Home,Profile,MyApplications}.tsx`, `src/pages/people/PersonPage.tsx`, `src/pages/listings/{ListingsList,ListingEditor}.tsx`, `src/pages/operator/{OperatorLayout.tsx,queries.ts,labels.ts}`, `src/test/{fixtures,handlers}.ts`; generated `openapi.json`, `src/api/schema.d.ts`, `public-site/src/api/schema.d.ts`.
- Public site: `public-site/src/app/for-letting-agents/route.ts`, `public-site/src/app/terms/route.ts`, `public-site/src/views/{agents,terms}.ts`, `public-site/src/content/terms.ts`; changed `src/views/{layout,listing}.ts`, `src/lib/{pages,sitemap}.ts`, tests.
- Infra: `infra/pp_infra/{app_service,web}.py` and their tests.
- Docs: `docs/runbooks/local-dev.md`, `docs/runbooks/dev-setup.md`.

## How these plans were checked

Written from the code at `7aad26d` (access, auth, workspaces, people, marketplace and operator modules, migrations 0002 to 0023, the test harness and the isolation matrix, the React app's routes, menu, Team, Profile and operator pages, the public site's views and tests, the CDK path lists) and checked against spec sections 3 to 15 (see the self-review at the end of part 03). The code blocks were **not** built and run on a scratch clone before the plans were committed, and the migration's PL/pgSQL in particular has not been executed: the builder treats each task's "Run them and see them fail" and gate steps as the first real run, and fixes any defect in the task that owns the file with its own commit. Expected failures are given as the kind of failure, not exact counts. Where a step adds to a long existing test table (the isolation matrix, the expected permissions), it names the list and gives the rows in full rather than a Find block.
