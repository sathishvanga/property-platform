# Rent reminders (Sub-project 6b) Implementation Plan - Overview

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The managing side turns rent reminders on for its workspace (off by default), adjusts the three timings (3 days before the due date, 3 days after and 14 days after) and can pause one tenancy with a note. The daily job then reminds the current tenants of active, tracked tenancies, in the app and by email, about each charge that is not fully covered, each reminder at most once, and gives the managing side one in-app alert per late charge. Emails name the address only: never an amount or a date. Nothing is sent for opening balances, for charges due before tracking was set up or before reminders were turned on, for charges more than 30 days old, or to anyone who is not a current tenant. Rent gets its own email switch.

**Architecture:** Migration `0020` adds `rent_reminder_settings` (one row per workspace), the pause columns on `rent_accounts`, and `rent_reminders` (one row per charge and kind, unique, insert-only), and widens the notification checks with `rent`. Pure rules in `app/rent/reminders.py` decide which reminder a charge gets on a London date. `app/rent/reminder_settings.py` serves the settings and the pause; `app/rent/notify.py` names the recipients and writes the emails (checking again, at writing time, that the reminder still applies); `app/rent/reminder_job.py` is the new `rent-reminders` family of `purge-applications`, after `rent`: one transaction per workspace, each tenancy locked in the house order, then the emails through the new `deliver_in`. The jobs task gets the SES settings and permission. The React app gains the **Rent reminders** card on `/rent`, the pause on the rent page and the rent notification labels.

**Tech Stack:** As the 6a plans (Python 3.12, uv, FastAPI, SQLAlchemy 2 async, asyncpg, Alembic, Pydantic v2; pytest, testcontainers; React 18, Vite, TypeScript, TanStack Query, openapi-fetch, MSW, Vitest; AWS CDK in Python). No new dependencies.

**Spec:** `docs/superpowers/specs/2026-12-21-rent-and-money-design.md` (approved, binding). Scope is part **6b** only: section 5, the 6b rows of section 3 ("Reminder settings and pause": managing side only), the 6b parts of sections 7 (audit: settings changed) and 9 (reminders: paid before sending, paused, opted out, missed runs, no repeats), and the accepted answers of section 11 (row 2: no amounts or dates in reminder emails, link only). House style and task shape follow `docs/superpowers/plans/2026-12-21-rent-00-overview.md`; the code as built (with its review fixes) is the base, not that plan's blocks.

**Base:** branch `rent-reminders`: 6a finished (`3ef5788`: migration 0019, `app/rent`, runbook section 18) plus the commit that adds these plans. Work on that branch.

## Plans and order

| Part | Plan | Produces | Depends on |
|---|---|---|---|
| 01 | `2026-12-21-rent-reminders-01-backend.md` | Migration 0020, the rules, the settings and pause API, rent notifications, the daily reminders, regenerated client types | - |
| 02 | `2026-12-21-rent-reminders-02-infra-frontend.md` | The jobs task's email permission; the settings card, the pause and the labels | 01 |
| 03 | `2026-12-21-rent-reminders-03-runbook-verification.md` | Runbook section 19 and the local run; final verification | 02 |

Each task ends with working, tested software and its own commit, in the order below.

### All tasks

| ID | Task | Part | Depends on |
|---|---|---|---|
| B-1 | Migration 0020, models and factories | 01 | - |
| B-2 | Reminder timing and coverage rules | 01 | B-1 |
| B-3 | Reminder settings and a pause per tenancy (API, with the isolation matrix) | 01 | B-2 |
| B-4 | Rent notifications, their email switch and delivery outside a request | 01 | B-3 |
| B-5 | The daily reminders and the regenerated client types | 01 | B-4 |
| I-1 | The jobs task can email rent reminders | 02 | B-5 |
| F-1 | Reminder settings on the rent page and rent notification labels | 02 | B-5 |
| F-2 | Pause and resume reminders for one tenancy | 02 | F-1 |
| R-1 | Runbook: rent reminders release notes, the daily job, SES and the live run | 03 | F-2, I-1 |
| V-1 | Final verification | 03 | R-1 |

## Global Constraints

Every constraint of the earlier overviews still applies (`2026-12-11-foundation-00-overview.md` to `2026-12-21-rent-00-overview.md`). Every task implicitly includes the lines below.

- No em dashes in any file (use a hyphen or rephrase); UK English; no company names anywhere.
- Commits: Conventional Commits on branch `rent-reminders`, each ending with exactly one trailer line, passed with `--trailer`: `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` (if a different model implements a task, put that model's name in the trailer instead). Keep git hooks on; a trailer a hook adds is fine. Never commit to `main`, never amend with hooks off; never push, merge, deploy, call AWS or run the live browser run.
- Run backend commands from `backend/`, frontend commands from `frontend/`, site commands from `public-site/`, infra commands from `infra/`. Node: `export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"` first in every shell that runs `npm` or `npx`.
- Integration tests use the testcontainers fixtures in `backend/tests/conftest.py` (Docker must be running) and are marked `pytestmark = pytest.mark.integration`. The test database is shared by the whole session and never truncated: tests make their own agencies, tenancies and users and assert on their own rows only. **Reminder tests never run the job over every workspace at a moved clock** (that would use up other tests' reminders): they call `remind_agency` for their own workspace; only the CLI test runs the whole job, at the real time, and asserts on its own rows with `>=` for totals.
- Backend gate for every backend task: `uv run ruff check . && uv run ruff format --check . && uv run mypy app` plus `uv run pytest -q --deselect tests/integration/test_deps.py::test_rotated_token_is_saved_even_if_the_request_is_cancelled` (known flaky; run with the rest in V-1). Frontend gate: `npm run lint && npm run typecheck && npm test`. Infra gate (I-1 and V-1): `uv run ruff check . && uv run ruff format --check . && uv run mypy pp_infra && uv run pytest -q`.
- The client types are regenerated once, in B-5, for every schema change of B-3 to B-5: `(cd backend && uv run python -m app.cli export-openapi --out ../frontend/openapi.json) && (cd frontend && npm run gen:api) && (cd public-site && npm run gen:api)`. Never edit `openapi.json` or `schema.d.ts` by hand.
- References, notes (the pause note included), names, addresses and amounts never go into logs, audit metadata or notification rows (ids, kinds, dates and counts only). Reminder emails and titles name the property address only (spec section 11, row 2): never an amount, a date, a reference or a person.
- Diff blocks are exact `git diff` output against the state left by the previous step: save each one to a file **outside the repository** (for example a `6b-diffs/` folder next to the worktree, inside the workspace) and run `git apply <file>` from the repository root, or make the same edit by hand. Apply the blocks of a step in the order given. New files are given in full. Generated files are produced by the command in B-5.
- Lock order wherever several rows are locked: property (`FOR SHARE`), tenancy (`FOR SHARE`), rent account (`FOR UPDATE`); the reminder job also holds the workspace's settings row `FOR SHARE` for its run. Every check (tracked, not purged, not paused, active, still owed, not yet sent) is read again under the locks.
- "Today" is the date in Europe/London: `app.viewings.rules.london_today(now)` on the server.

## What goes wrong with reminders, and where this plan stops it

| Risk | How it is prevented | Tested in |
|---|---|---|
| Sent twice | `rent_reminders` unique on `(entry_id, kind)`; inserted with `ON CONFLICT DO NOTHING` and only an inserted row notifies; the account is locked `FOR UPDATE` while deciding; never an earlier stage after a later one | B-1 schema; B-2 rules; B-5 "goes once", "two runs at once", "not retried" |
| Several messages at once | One message per kind per tenancy per run, however many charges it covers (rows are still per charge) | B-5 "missed runs" (weekly arrears: one message) |
| Charge already paid | Oldest-first allocation over the whole ledger (credits and an opening credit included) under the account lock, the same lock a payment takes; checked again when each email is written (else `skipped`) | B-2; B-4 composer; B-5 "covered" |
| Charge reversed, tenancy ended, record purged | Live charges only; active tenancies only; purged accounts skipped; all re-checked under the lock and when writing the email | B-4; B-5 |
| Wrong person | Current tenants only: on the tenancy, an active `tenant` membership in this workspace, not erased. Invited people without an account, removed or erased people, tenants of another workspace and landlords get nothing; the alert goes to the person who set up tracking while they hold `rent.manage`, else to every holder | B-4; B-5 "not current tenants", "alert ... has left" |
| Another workspace | Forced row-level security on both new tables, composite foreign keys, the job scoped per workspace; the settings routes read only the active workspace; the pause route is in the isolation matrix | B-1; B-3 matrix |
| Failed send lost or retried forever | At most once: the reminder is recorded before the email goes; a failed email is logged `failed` and not retried; the in-app entry stays. A crash after the commit loses only the email | B-4 delivery; B-5 "failed email is not retried" |
| Flood on the first run | Nothing for charges due before reminders were last turned on (`enabled_on`) or before tracking was set up, nothing for opening balances or extra charges, nothing older than 30 days, only the latest stage | B-2; B-5 "covered ... or before tracking or reminders" |
| Time zones | Stages are counted in London dates from `london_today(now)`; tests at 23:30 and 00:30 UTC in summer and winter | B-5 "days are counted in London" |
| Paused, turned off, opted out | Candidates exclude paused accounts and workspaces with reminders off; the email switch `rent` suppresses the email and keeps the in-app entry | B-4; B-5 |
| Settings changed during a run | The settings row is held `FOR SHARE` for the workspace's run; a save waits | B-5 (by construction) |

## Decisions the plan made (spec silent, ambiguous or at odds with the code)

| # | Decision | Cost if wrong |
|---|---|---|
| D1 | Settings are one row per workspace, made on the first save; no row means off with the defaults. `enabled_on` is the London date reminders were last turned on (turning them off keeps it); charges due before it never get a reminder, so turning reminders on (again) sends nothing for old arrears. | If old arrears should be reminded on the first run, drop one condition (small); expect a burst of emails. |
| D2 | Limits: before 1 to 14 days; after 1 to 29; the last reminder 2 to 30 and later than the first one after. Keeps every reminder inside the spec's 30-day cut-off. | Limits only. |
| D3 | Stages on London dates: `before` from `before_days` before the due date to the day before it; `after` from `after_days` after it; `final` from `final_days` after it; nothing on the due date itself or once the charge is more than 30 days old. | Small. |
| D4 | After missed runs only the latest stage that applies goes, and never a stage at or before one already sent (also when timings are lengthened later). | Small. |
| D5 | Only entries of kind `charge` get reminders: never an opening balance or an extra charge (`debit`). "Charges due before tracking was set up" means a due date before the London date of `rent_accounts.created_at` (a changed setup keeps that date). | Extra charges could be added later with their own wording. |
| D6 | "Not fully covered" is 6a's allocation (oldest first, credits and an opening credit included); a part-paid charge is still reminded. Checked under the account lock and again when each email is written. | Small. |
| D7 | At most once: the reminder row is written before the email; a failed email is logged `failed` and **not retried**; the in-app entry stays. A crash between the commit and the send loses that email. | If retries are wanted, a retry would risk a second email when SES accepted but timed out. |
| D8 | One message per kind (`rent.due_soon`, `rent.unpaid`) per tenancy per run, covering every charge reminded that run; rows stay per charge. The emails carry no amounts or dates, so two identical emails would add nothing. | Small. |
| D9 | Recipients: tenants on the tenancy with an active `tenant` membership in the workspace who are not erased. Landlords get nothing (spec names tenants and the managing side only). | One recipient function. |
| D10 | A reminder with no current tenant is still recorded (`recipients = 0`) and not sent later when someone joins. | Small. |
| D11 | The managing side's alert (`rent.arrears`, in the app only, kind `alert`) comes with a charge's first `after` or `final` reminder; it goes to the person who set up tracking while they still hold `rent.manage`, otherwise to every holder of `rent.manage`. No alert while paused or with reminders off. | If every manager should always get it, one line. |
| D12 | "{Agent or Owner}" is written "the agency" or "the owner" (workspace kind), as other tenant-facing sentences do. | Wording only. |
| D13 | Titles: "Rent is due soon for {address}", "We have not recorded a rent payment for {address}" (the email adds "If you have already paid, please contact the agency."), and for the managing side "Rent for {address} is due and not recorded as received". Subject = title; body = the sentence(s) and the link `/tenancies/{id}/rent`. | Wording only. |
| D14 | The pause lives on `rent_accounts` with an optional note (up to 200 characters) that only the managing side sees (tenants and landlords get `null`); it is allowed on any tracked, not purged account. Resuming applies the normal rules at the next run (at most one reminder per unpaid charge of the last 30 days); no catch-up date is kept. The retention purge blanks the note. | If resuming should skip charges that fell due while paused, store a resume date (small). |
| D15 | Audit: `rent.reminder_settings` (the four values, only when something changed), `rent.reminders_pause` and `rent.reminders_resume` (no metadata: the note never goes into audit), `rent.reminders` from the job (counts). | Small. |
| D16 | Routes: `GET`/`PUT /api/v1/rent/reminder-settings` (`rent.manage`; no record id, in `AGENCY_SCOPED_EXEMPT`), `PUT /api/v1/tenancies/{tenancy_id}/rent/reminders` (`rent.manage`; in the isolation matrix). Writes use the `rent-write` rate limit. No new permission: `rent.manage` is spec section 3's "managing side". | Small. |
| D17 | The work runs as family `rent-reminders` inside `purge-applications`, after `rent`; one transaction per workspace, its emails after its commit. A failing workspace rolls back its own reminders and the next run catches up (within the 30-day window). | Small. |
| D18 | The category `rent` is listed last in the email preferences; the pre-existing tests that assumed `inspections` was last now look it up. | Display order only. |
| D19 | Messages the spec does not give were written by the plan (see Shared contracts). | Wording only. |

## Shared contracts

### Database (migration `0020_rent_reminders.py`)

- `rent_reminder_settings(agency_id PK, enabled, before_days, after_days, final_days, enabled_on, updated_by, updated_at)`: checks `before_days` 1-14, `after_days` 1-29, `final_days` 2-30, `final_days > after_days`, `enabled` needs `enabled_on`. Runtime grants: `SELECT`, `INSERT`, `UPDATE (enabled, before_days, after_days, final_days, enabled_on, updated_by, updated_at)`.
- `rent_accounts` gains `reminders_paused_at`, `reminders_paused_by`, `reminders_pause_note` (up to 200, not only whitespace), check `rent_accounts_pause` (who and when together; a note only while paused). Runtime grant: `UPDATE` on those three columns. 6a's guard keeps a purged account frozen.
- `rent_reminders(id, agency_id, entry_id, kind, recipients, created_at)`: kinds `before`, `after`, `final`, `alert`; `UNIQUE (entry_id, kind)`; foreign key `(agency_id, entry_id)` to `rent_entries`; guard `rent_reminders_guard` (only a `charge`). Runtime grants: `SELECT`, `INSERT`.
- Both tables: row-level security enabled and forced, policy `agency_isolation`. `notifications.category`, `notifications.target_type` and `notification_preferences.category` gain `rent`.

### API (`/api/v1`)

| Method and path | Permission | Answer | Refusals |
|---|---|---|---|
| `GET /rent/reminder-settings` | `rent.manage` | `ReminderSettingsOut` (`enabled`, `before_days`, `after_days`, `final_days`, `enabled_on`) | 403 |
| `PUT /rent/reminder-settings` | `rent.manage` | `ReminderSettingsOut` | 403; 422 fields |
| `PUT /tenancies/{tenancy_id}/rent/reminders` | `rent.manage` | `RentAccountOut` | 404 `tenancy not found`; 409 set up first, purged; 422 note |
| `GET /tenancies/{tenancy_id}/rent` (6a) | `rent.view` | gains `reminders_paused`, `reminders_pause_note` (`null` without `rent.manage`), `can_pause` | - |

### Messages, verbatim

422: "Choose between 1 and 14 days" (`before_days`), "Choose between 1 and 29 days" (`after_days`), "Choose between 2 and 30 days" (`final_days`), "The last reminder must come later than the first one after the due date" (`final_days`), "Enter up to 200 characters" and "Remove any control characters" (`note`). 409: 6a's "Set up rent tracking first" and "This rent record was removed under the retention policy".

Notification titles: "Rent is due soon for {address}", "We have not recorded a rent payment for {address}", "Rent for {address} is due and not recorded as received". Email bodies: the title and a full stop; for `rent.unpaid` also "If you have already paid, please contact the agency." (or "the owner."); then "Sign in to see it: {app_url}/tenancies/{id}/rent".

### Notifications

Category and target `rent` (target id: the tenancy). Types `rent.due_soon` and `rent.unpaid` (tenants, in the app and by email), `rent.arrears` (managing side, in the app only). Labels in the app: "Rent due soon", "Rent payment not recorded", "Late rent"; preference "Email me about rent".

### Audit actions

`rent.reminder_settings` (`enabled`, `before_days`, `after_days`, `final_days`), `rent.reminders_pause`, `rent.reminders_resume` (target the tenancy, no metadata), `rent.reminders` (`reminders_sent`, `alerts`, `tenancies`, from the job).

### Commands

`python -m app.cli purge-applications` runs the new family `rent-reminders` after `rent` and prints two new keys: `rent_reminders_sent`, `rent_alerts`.

### Frontend

`/rent` gains the **Rent reminders** card (`ReminderSettingsCard`, query key `["rent", "reminder-settings"]`); the rent page's **Summary** gains the pause (`ReminderPause`). Notification labels and the preference gain `rent`.

### Infrastructure

The jobs task gets `PP_EMAIL_SENDER=ses`, `PP_EMAIL_FROM` and the statement `SendEmail` (`ses:SendEmail` on the domain identity with `ses:FromAddress`).

## Repository file map (new and changed)

- Backend new: `backend/migrations/versions/0020_rent_reminders.py`, `backend/app/rent/{reminders,reminder_settings,notify,reminder_job}.py`; tests `backend/tests/unit/test_rent_reminders.py`, `backend/tests/integration/test_rent_reminders_{schema,api,job}.py`, `backend/tests/integration/test_rent_notifications.py`.
- Backend changed: `app/rent/{models,daily,repository,schemas,service,router}.py`, `app/notifications/{models,schemas,service,centre}.py`, `app/cli.py`; tests `factories.py`, `test_rent_job.py`, `test_notifications_api.py`, `test_inspection_notifications_api.py`, `test_retention.py`, `test_marketplace_reports.py`, `tests/isolation/test_isolation_matrix.py`.
- Infra changed: `infra/pp_infra/app_service.py`, `infra/tests/test_app_service.py`.
- Frontend new: `frontend/src/pages/rent/{ReminderSettings,ReminderPause}.tsx`, tests `rent-reminders.test.tsx`, `rent-pause.test.tsx`. Changed: `pages/rent/{RentList,RentPage}.tsx`, `pages/notifications/labels.ts`, `test/fixtures.ts`, `test/handlers.ts`; generated `openapi.json`, `src/api/schema.d.ts`, `public-site/src/api/schema.d.ts`.
- Docs: `docs/runbooks/dev-setup.md` (section 19, and section 18's known limits), `docs/runbooks/local-dev.md` ("Trying rent reminders locally").

## How these plans were verified

The code was built first, task by task, on a scratch clone of `rent-reminders` at `3ef5788`, one commit per task, and
every block in these plans is taken from those commits (`git diff` against the previous task, new files whole). Then
the plans themselves were replayed on a second, fresh clone at `3ef5788`: every block applied with `git apply` (or
written whole) in the order given, the generation command of B-5 run, and each task committed with its own commit
command. After each of the nine commits the replayed tree was identical to the built tree (`git rev-parse <c>^{tree}`),
generated files included. Both scratch clones were deleted afterwards.

Failing first: each task's tests were run against the previous task's code with only the task's test files applied;
the "Run them and see them fail" steps quote what was seen.

Results on the replayed tree (21 December 2026):

| Gate | Result |
|---|---|
| Backend ruff, format, mypy | clean; 336 files formatted; 189 source files |
| Backend tests (`--deselect` the known flaky test) | 1,665 passed, 1 deselected |
| Frontend lint, typecheck, tests, build | clean; 57 files, 545 tests pass; build succeeds |
| Public site lint, typecheck, tests | clean; 3 files, 24 tests pass |
| Infra ruff, format, mypy, tests | clean; 10 source files; 107 tests pass |

Found and fixed while building (already in the blocks): three older schema tests used `rent` as their example of an
unknown notification category, and two notification tests assumed `inspections` was the last category; a reminder row
of another workspace is refused by row-level security before the guard can speak, so the schema test checks both.
A mutation check showed that removing the coverage check in the job fails the tests; removing the re-check of the
pause under the lock does not (the candidate query already leaves paused tenancies out, and a pause racing the run
is not reproducible in a test); it stays as a defence.

Not verified here: the live run on dev (left to the owner, runbook "Trying rent reminders locally"), real SES sending,
and the CDK synth against AWS (the infra tests synthesise the stacks locally).
