# Rent tracking (Sub-project 6a) Implementation Plan - Overview

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The managing side (an agency, or the owner of a self-managed workspace) sets up rent tracking on an active or ended tenancy with a first due date and an opening balance, and from then on the app keeps a ledger: charges created up to 35 days ahead, payments recorded with a receipt, credits and extra charges with a reason, and reversals that never delete anything. Balance, arrears and each charge's state (Paid, Part paid, Due, Overdue, oldest charge first) are worked out from the ledger, never stored. Landlords read the ledger and receipts of their properties, tenants those of their tenancy. A `/rent` list and Home figures give the managing side the picture across tenancies. The daily job creates charges and applies retention; erasure keeps the records and says until when. The app records rent; it never takes, holds or sends money, and "arrears" only means "due and not recorded as received".

**Architecture:** Migration `0019` adds two agency-owned tables, `rent_accounts` (one per tenancy) and `rent_entries` (the ledger), with row-level security, composite foreign keys, column grants, no `DELETE` for the runtime role and guard triggers (an entry is never edited: only reversed once, or blanked by retention), widens the record counters with `receipt` and adds permissions 44 and 45. The new module `app/rent/` holds models, pure due-date (`schedule`) and ledger (`ledger`) arithmetic, charge creation (`charges`), repository, service, schemas, router and the daily family (`daily`). Access reuses the tenancy resolver; no new resolver. `app/tenancies/service.end` reverses charges after the end date. The React app gains `/tenancies/:tenancyId/rent`, `/rent/receipts/:entryId` and `/rent`, a Rent card on the tenancy page and My tenancy, Home figures and the **Rent** menu entry for the managing side. No infrastructure change.

**Tech Stack:** As the inspections plans (Python 3.12, uv, FastAPI, SQLAlchemy 2 async, asyncpg, Alembic, Pydantic v2, Redis; pytest, testcontainers; React 18, Vite, TypeScript, TanStack Query, openapi-fetch, MSW, Vitest). No new dependencies.

**Spec:** `docs/superpowers/specs/2026-12-21-rent-and-money-design.md` (approved, binding). Scope is part **6a** only: section 3 (the rows for tracking, entries, the ledger and receipts), section 4, and the 6a parts of sections 7, 8 and 9. Reminders (6b), deposits, statements and exports (6c) are out of scope; the "To confirm" answers of its section 11 are taken as proposed. House style follows `docs/superpowers/plans/2026-12-17-inspections-00-overview.md`.

**Base:** branch `rent` at `5bfe4f9` (the approved rent spec, on top of the inspections work: migration 0018, `app/inspections`, runbook section 17). Work on branch `rent`.

## Plans and order

| Part | Plan | Produces | Depends on |
|---|---|---|---|
| 01 | `2026-12-21-rent-01-backend-foundation.md` | Migration 0019, models, permissions, factories; due dates and ledger arithmetic | - |
| 02 | `2026-12-21-rent-02-backend-rent.md` | The rent API with the isolation matrix; the daily family, retention, erase notice; regenerated client types | 01 |
| 03 | `2026-12-21-rent-03-frontend.md` | Rent card, rent page, dialogs, receipts, `/rent`, Home figures and navigation | 02 (the regenerated schema) |
| 04 | `2026-12-21-rent-04-runbook-verification.md` | Runbook section and local run; final verification | 03 |

Each task ends with working, tested software and its own commit, in the order below.

### All tasks

| ID | Task | Part | Depends on |
|---|---|---|---|
| B-1 | Migration 0019, models, permissions and factories | 01 | - |
| B-2 | Due dates and the ledger arithmetic | 01 | B-1 |
| B-3 | Rent API: setup, payments, adjustments, reversals, ledger, receipts, list and summary (with the isolation matrix) | 02 | B-2 |
| B-4 | Daily charges, retention, erase notice and regenerated client types | 02 | B-3 |
| F-1 | Rent card, rent page with setup and ledger, entry dialogs and receipts | 03 | B-4 |
| F-2 | The `/rent` list, Home figures and navigation | 03 | F-1 |
| R-1 | Runbook: rent tracking release notes, settings, the daily job, erasure and the live run | 04 | F-2 |
| V-1 | Final verification | 04 | R-1 |

The isolation matrix is in B-3, not a task of its own: its route coverage test fails as soon as a route exists that it does not classify, so the routes and their matrix entries must land in one commit.

## Global Constraints

Every constraint of the earlier overviews still applies (`2026-12-11-foundation-00-overview.md` to `2026-12-17-inspections-00-overview.md`). Every task implicitly includes the lines below.

- No em dashes in any file (use a hyphen or rephrase); UK English; no company names anywhere.
- Commits: Conventional Commits on branch `rent`, each ending with exactly one trailer line, passed with `--trailer`: `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. If a different model implements a task, put that model's name in the trailer instead. Never commit to `main`; never push, merge, deploy, call AWS or run the live browser run.
- Run backend commands from `backend/`, frontend commands from `frontend/`, site commands from `public-site/`, infra commands from `infra/`. Node: `export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"` first in every shell that runs `npm` or `npx`.
- Integration tests use the testcontainers fixtures in `backend/tests/conftest.py` (Docker must be running) and are marked `pytestmark = pytest.mark.integration`. The test database is shared by the whole session and never truncated: tests make their own agencies, tenancies and users and assert on their own rows only. The daily job runs over every agency in the database, so job tests assert on their own agency's rows and audit, never on the job's totals except with `>=`.
- Backend gate for every backend task: `uv run ruff check . && uv run ruff format --check . && uv run mypy app` plus `uv run pytest -q --deselect tests/integration/test_deps.py::test_rotated_token_is_saved_even_if_the_request_is_cancelled` (known flaky; run with the rest in V-1). Frontend gate: `npm run lint && npm run typecheck && npm test`. Infra gate (V-1 only; no infra change): `uv run ruff check . && uv run ruff format --check . && uv run mypy pp_infra && uv run pytest -q`.
- The client types are regenerated once, in B-4 Step 4, for every schema change of B-3 and B-4: `(cd backend && uv run python -m app.cli export-openapi --out ../frontend/openapi.json) && (cd frontend && npm run gen:api) && (cd public-site && npm run gen:api)`. Never edit `openapi.json` or `schema.d.ts` by hand.
- References, notes, reversal reasons, names and addresses never go into logs, audit metadata or notifications (ids, kinds, amounts, dates and counts only). 6a sends no email.
- Diff blocks are exact `git diff` output against the state left by the previous step: save each one to a file **outside the repository** and run `git apply <file>` from the repository root, or make the same edit by hand. Apply the blocks of a step in the order given. New files are given in full (an empty block is an empty file: `backend/app/rent/__init__.py`). Generated files are produced by the command in B-4 Step 4.
- Lock order wherever several rows are locked: property (`FOR SHARE`; `FOR UPDATE` in the existing tenancy end), then tenancy (`FOR SHARE`, or `FOR UPDATE` for the rent setup and the tenancy end), then rent account (`FOR UPDATE`). Every check of state ("not tracked yet", "no payment yet", "key not used", "not reversed", "still expired", "still chargeable") is read again under the locks.
- "Today" is the date in Europe/London: `app.viewings.rules.london_today()` on the server, the account's `today` field in the browser (never the browser clock for limits).

## Decisions the plan made (spec silent, ambiguous or at odds with the code)

| # | Decision | Cost if wrong |
|---|---|---|
| D1 | Permissions get ids 44 `rent.view` and 45 `rent.manage`; receipts use the counter kind `receipt`, shown `RCT-00012`. | Renumbering before merge only. |
| D2 | No rent resolver: the `tenancy` resolver plus `rent.view` or `rent.manage` gives spec section 3 (managing side all, landlords their properties, tenants their tenancy, another workspace 404). | If landlords of ended tenancies should not see rent, a resolver is needed (half a day). |
| D3 | "Unique per tenancy and due date" is enforced for **live** charges only (partial unique index). A changed setup reverses the old charges and opening entry ("Tracking setup changed") and creates new ones, keeping entries immutable. `charged_through` stops the job re-creating a charge reversed by hand. | If reversed charges must also block their date, a setup change cannot move the first due date without editing entries, which the spec forbids. |
| D4 | Charges run to the earlier of today + 35 days and `ended_on` (an ended tenancy, including one ended with a future date, still gets its charges up to the end). On ending, charges after `ended_on` are reversed with `reversed_by` set to the person ending the tenancy and reason "The tenancy ended", audited as `rent.end_reversal`; the `tenancy.end` audit row is unchanged. | If "by the system" must show "System", `reversed_by` becomes NULL (one line plus a check change). |
| D5 | Charges have no `created_by` and show "System"; opening entries, payments and adjustments carry the person. | Display only. |
| D6 | The opening entry is dated the day before the earlier of the first due date and today, so an amount owed counts as arrears at once and a credit pays the first charge. | If an opening amount owed should only fall due on the first due date, arrears figures change (one line). |
| D7 | The setup is fixed once any payment was ever recorded, reversed ones included (receipts were issued against it); a database guard stops `first_due_on` changing then. | A payment recorded on the wrong tenancy and reversed forces corrections by adjustments. |
| D8 | States: **Paid** when covered; **Overdue** when due before today and not fully covered (part paid included, with what is left); **Part paid** when partly covered and not yet due; **Due** otherwise. Debits (extra charges) and an opening amount owed get states too. | Labels only. |
| D9 | "Next due" is the earliest live charge due today or later, worked out by the server (never picked from a list). Extra charges are not "next due". | Small. |
| D10 | A repeated `request_key` is refused with 409 "This payment has already been recorded" or "This adjustment has already been recorded", checked under the account lock (the unique constraint is the backstop). The form keeps the key per opening, so a retry after a lost response is refused, not doubled. | If the owner wants the retry to look successful, return the original entry with 200 instead (small). |
| D11 | The daily work runs as family `rent` inside `purge-applications` (charges, then retention, per workspace). No infrastructure change. | A failing workspace rolls back that day's charges for it; the 35-day horizon gives slack and the next run catches up. |
| D12 | Retention applies per rent account: tenancy ended before the cutoff and no entry recorded or reversed since. The purge blanks references, notes and reversal reasons, sets `purged_at`, keeps rows, amounts and dates, and makes the account read-only. 6 years by `PP_RENT_RETENTION_YEARS`. | Legal advice pending (spec says so); changing the years is a setting. |
| D13 | Erase notice line: "Rent records of their tenancy are kept until {date}, then their references and notes are removed" (or "... until 6 years after the tenancy ends ..." while it is active). Arrears do not block erasure. | Wording only. |
| D14 | Tenants see "Agent" or "Owner" instead of staff names on entries and receipts, as inspections (D24 there). | If receipts should name the person, one switch in `_Names`. |
| D15 | Payments may be dated any time in the past; only future dates are refused (London today). Adjustments may be dated in the future (an extra charge due later). | Small. |
| D16 | `/rent` lists active tenancies plus ended ones that are tracked, newest tenancy first with an `(created_at, id)` cursor; "Not tracked" shows active tenancies only. `/rent` and `/rent/summary` need `rent.manage`. | Old untracked ended tenancies are reached from the tenancy page, not the list. |
| D17 | Home figures: expected = live charges due this month; received = live payments dated this month; outstanding = the sum of today's arrears over every tracked tenancy (ended included); tracked and untracked counts are of active tenancies. All SQL aggregates, never summed from a page. | Definitions only; credits and extra charges are not in "expected" or "received". |
| D18 | The ledger route loads every entry of the tenancy, works out states over all of them, then pages newest first by `(effective_on, created_at, id)` with its own cursor. | Long ledgers cost memory per request (a weekly tenancy over ten years is about 520 rows: fine). |
| D19 | Setup is allowed on ended tenancies (spec 4.1) with a first due date between the start and `ended_on`, at most 366 days ahead. | Small. |
| D20 | The tenants' "Payments" menu item stays "Coming soon"; tenants reach rent from the Rent card on My tenancy. Landlords' menu is unchanged (they reach rent from the tenancy). | One menu line. |
| D21 | Messages the spec does not give were written by the plan (table below). | Wording only. |

## Defects caught in the last build's reviews, and how this plan avoids them

| Defect | Here |
|---|---|
| A list ordered by last activity read as "next" | "Next due" is computed by the server per tenancy (`next_due_on`); `/rent` is ordered by tenancy creation and never used to pick a "next". |
| 25-row (or 100-row) caps used as if complete | Home totals and counts are SQL aggregates (`/rent/summary`); every list has **Load more** until `next_cursor` is null; ledger states are worked out over all entries, not a page. Tests cover 30 tenancies and 32 ledger entries across pages. |
| Failed loads shown as "none" | Every card, page and list shows an error with **Retry** on failure; untracked is a server field, so a failed load never reads "Rent not tracked", "None" or £0 (tests for each). |
| Stale cached data refilling a form | Forms take initial values once (keyed setup form; dialogs mounted only while open) and never copy from refetched data. |
| Forms losing typed input | A refused or failed save keeps every field (tests type, fail, then check the values). |
| Expiry or state read before a lock and not re-checked | Writes re-read the tenancy, account, key and reversal under the locks; the job re-reads each account under its lock and the purge re-checks the rule in the locking query (tests force stale candidates). |
| Selects holding only the first page of options | No select is built from a list: the `/rent` property filter comes from the address (`?property_id=`), with "Show all properties". |

## Shared contracts

### Database (migration `0019_rent.py`)

- `rent_accounts(agency_id, tenancy_id, first_due_on, charged_through, created_by, created_at, updated_at, purged_at)`, primary key `(agency_id, tenancy_id)`, `UNIQUE (tenancy_id)`, foreign key to `tenancies(agency_id, id)`. Runtime grants: `SELECT`, `INSERT`, `UPDATE (first_due_on, charged_through, updated_at, purged_at)`.
- `rent_entries(id, agency_id, tenancy_id, kind, amount_pence, effective_on, method, reference, note, receipt_number, request_key, created_by, created_at, reversed_at, reversed_by, reversal_reason, purged_at)`; kinds `charge`, `opening_owed`, `opening_credit`, `payment`, `debit`, `credit`; methods `bank_transfer`, `standing_order`, `cash`, `cheque`, `card`, `other`; `amount_pence` 1 to 100,000,000; `UNIQUE (tenancy_id, request_key)`; partial unique indexes `rent_entries_one_charge (tenancy_id, effective_on)` for live charges, `rent_entries_one_opening (tenancy_id)` for live opening entries, `rent_entries_receipt (agency_id, receipt_number)`. Runtime grants: `SELECT`, `INSERT`, `UPDATE (reversed_at, reversed_by, reversal_reason, reference, note, purged_at)`.
- Guards: `rent_entries_guard` (immutable columns, one reversal, text blanked only by the purge, purged rows frozen) and `rent_accounts_guard` (purged accounts frozen, `first_due_on` fixed once a payment exists).
- `record_counters.kind` gains `receipt`; permissions 44 and 45 with their role grants.

### Backend modules

`app/rent/models.py`, `schedule.py`, `ledger.py`, `charges.py`, `repository.py`, `schemas.py`, `service.py`, `router.py`, `daily.py`. Changed: `app/cases/models.py`, `app/models_registry.py`, `app/main.py`, `app/tenancies/service.py`, `app/core/config.py`, `app/cli.py`, `app/people/erasure.py`, `app/people/repository.py`.

### Settings (env prefix `PP_`)

`PP_RENT_RETENTION_YEARS` (default 6, 1 to 50). Writes use the bucket `rent-write` with `PP_RATE_LIMIT_AUTH_PER_MINUTE` per IP.

### API (`/api/v1`)

| Method and path | Permission | Answer | Refusals |
|---|---|---|---|
| `GET /tenancies/{tenancy_id}/rent` | `rent.view` | `RentAccountOut` (figures `null` until tracked) | 404 `tenancy not found` |
| `PUT /tenancies/{tenancy_id}/rent` | `rent.manage` | `RentAccountOut` | 409 not trackable, setup fixed, purged; 422 fields |
| `GET /tenancies/{tenancy_id}/rent/entries?limit=&cursor=` | `rent.view` | `Page[RentEntryOut]`, newest first | 400 `invalid cursor` |
| `POST /tenancies/{tenancy_id}/rent/payments` | `rent.manage` | 201 `RentEntryOut` with `receipt_number` | 409 set up first, duplicate, purged; 422 fields |
| `POST /tenancies/{tenancy_id}/rent/adjustments` | `rent.manage` | 201 `RentEntryOut` | 409 set up first, duplicate, purged; 422 fields |
| `POST /rent/entries/{entry_id}/reverse` | `rent.manage` | `RentEntryOut` | 404 `entry not found`; 409 already reversed, purged; 422 reason |
| `GET /rent/receipts/{entry_id}` | `rent.view` | `ReceiptOut` (`cancelled` once reversed) | 404 `receipt not found` |
| `GET /rent?filter=all\|arrears\|untracked&property_id=&limit=&cursor=` | `rent.manage` | `Page[RentRowOut]` | 422 unknown filter |
| `GET /rent/summary` | `rent.manage` | `RentSummaryOut` | - |

### Messages, verbatim

409: "Rent can only be tracked on an active or ended tenancy", "Set up rent tracking first", "Tracking cannot be changed after a payment is recorded", "This payment has already been recorded", "This adjustment has already been recorded", "This entry is already reversed", "This rent record was removed under the retention policy".

422 (field): "Choose the first due date", "The first due date cannot be before the tenancy started", "The first due date cannot be after the tenancy ended", "Choose a first due date within the next 12 months", "Choose nothing owed, an amount owed or an amount paid ahead", "Enter an amount between £0.01 and £1,000,000", "Enter the date the payment was received", "A payment cannot be dated in the future", "Choose how it was paid", "Enter up to 100 characters", "Choose a credit or an extra charge", "Choose a date", "Give a reason for the adjustment", "Enter up to 500 characters", "Give a reason", "Reload the page and try again" (missing `request_key`).

Reversal reasons written by the system: "Tracking setup changed", "The tenancy ended". Recorder shown for charges: "System".

### Audit actions

`rent.setup`, `rent.setup_change` (first due date, opening kind and amount, charges created, entries reversed), `rent.entry` (tenancy id, kind, amount), `rent.reverse` (tenancy id, kind, amount), `rent.end_reversal` (charges reversed), `rent.charges` and `rent.purge` (counts, from the daily job).

### Commands

`python -m app.cli purge-applications` prints two new keys: `rent_charges_created`, `rent_accounts_purged`.

### Frontend routes and components

Routes: `/tenancies/:tenancyId/rent` (`RentPage`, `rent.view`), `/rent/receipts/:entryId` (`ReceiptPage`, `rent.view`), `/rent` (`RentList`, `rent.manage`). Cards: `TenancyRentCard` on the tenancy page (active or ended, `rent.view`) and My tenancy; `HomeRentCard` on Home and `/rent` (`rent.manage`). Menu: **Rent** in the agency and owner sidebars. Query keys: `["tenancy", id, "rent"]` (and `..., "entries"`), `["rent", ...]` for the list and summary.

### Infrastructure

None.

## Repository file map (new and changed)

- Backend new: `backend/migrations/versions/0019_rent.py`, `backend/app/rent/{__init__,models,schedule,ledger,charges,repository,schemas,service,router,daily}.py`; tests `backend/tests/unit/test_rent_{schedule,ledger,charges}.py`, `backend/tests/integration/test_rent_{schema,api,entries_api,list_api,job}.py`.
- Backend changed: `app/cases/models.py`, `app/models_registry.py`, `app/main.py`, `app/tenancies/service.py`, `app/core/config.py`, `app/cli.py`, `app/people/erasure.py`, `app/people/repository.py`; tests `factories.py`, `test_reference_data.py`, `test_access_schema.py`, `test_auth_routes.py`, `test_retention.py`, `test_marketplace_reports.py`, `tests/isolation/test_isolation_matrix.py`.
- Frontend new: `frontend/src/pages/rent/{labels,requestKey,queries}.ts`, `{RentCards,RentPage,EntryDialogs,ReceiptPage,RentList}.tsx`, tests `rent.test.tsx`, `rent-entries.test.tsx`, `rent-list.test.tsx`.
- Frontend changed: `routes.tsx`, `layout/nav.ts`, `pages/Home.tsx`, `pages/tenancies/TenancyDetail.tsx`, `pages/tenancies/MyTenancy.tsx`, `test/fixtures.ts`, `test/handlers.ts`, `pages/owner.test.tsx`; generated `openapi.json`, `src/api/schema.d.ts`, `public-site/src/api/schema.d.ts`.
- Docs: `docs/runbooks/dev-setup.md` (section 18), `docs/runbooks/local-dev.md` ("Trying rent tracking locally").

## Isolation matrix entries (B-3)

The world gains the tenant's earlier tenancy of the property, ended about 400 days ago, with rent tracked and one payment (keys `rent_tenancy`, `rent_entry`). `RECORD_ENDPOINTS` gain the seven record routes with their permissions; `LIST_ENDPOINTS` gain `/api/v1/rent` (`rent.manage`, filter `property_id`, own key `rent_tenancy`); `SNAPSHOT_SQL` gains the account's dates, purge mark, entry count and reversed count, so a refused write is shown to change nothing; `/api/v1/rent/summary` is in `AGENCY_SCOPED_EXEMPT` (totals over what the caller can see, tested in `test_rent_list_api.py`). Route coverage fails if any rent route is missing.

## How these plans were verified

Every task was built for real in a scratch clone of branch `rent` at `5bfe4f9`, one commit per task in the order above. For each task the tests of Step 1 were put on the previous task's tree and run, and the failure recorded in Step 2 is the one observed. The new-file and diff blocks in parts 01 to 04 were generated from those commits (`git show <commit>:<path>` and `git diff <parent> <commit> -- <path>`), then replayed into a fresh clone at `5bfe4f9`: every block applied with `git apply` (diffs) or written out (new files), the regeneration command of B-4 run, each task committed, and each task's tree compared with the build's. All 7 task trees matched. On the finished tree the backend gate passed (1,593 tests including the known flaky `test_deps` test, which failed in another run and fails at times on the base commit `5bfe4f9` too), the frontend gate passed (54 files, 519 tests) and the frontend production build succeeded, and the public site's lint, typecheck and 24 tests passed; the frontend gate also passed on F-1's tree alone. Not run: the infra gate (no infra change), the public-site production build (it could not run in the scratch clone), the live browser run and anything in AWS.
