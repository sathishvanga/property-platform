# Renewals and move-out (Sub-project 9) Implementation Plan - Overview

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Before a fixed term ends, the daily job reminds the managing side, the landlords and the tenants (lead time per workspace). The managing side starts a renewal as a new draft tenancy linked to the old one, which then goes through the existing agreement upload, tenant re-upload and activation; activation ends the old tenancy the day before and carries the deposit record over. A notice to end is recorded (who, when, last day) and sets the existing scheduled end. A dated move-out record holds the move-out date, keys, final meter readings, a forwarding address kept for 365 days after the last day, and the link to the check-out inspection. A deposit return summary reuses the 6c deposit and records proposed deductions, the tenant's response and the date the balance was recorded as returned; no money moves. An ended tenancy is archived by hand or 180 days after its end and becomes read-only history; tenants keep access until then.

**Architecture:** Migration `0023_renewals_move_out` adds two columns and two checks to `tenancies` (renewal link, archive), one to `tenancy_deposits` (carried over), five agency-owned tables (`renewal_settings`, `renewal_reminders`, `tenancy_notices`, `move_outs`, `deposit_deductions`), an insert guard that refuses rows for an archived tenancy, the `renewed` end reason, permissions 47 to 49 and the notification category and target `tenancy`. A new package `app/move_out/` (models, schemas, service, deductions, renewals, archive, notify, daily, settings, router) sits beside `app/tenancies/` and calls its `end()`, `cancel_end()` and `finish()`. `app/tenancies/service.py` stops removing tenant memberships at the end and gains the renewal hook in `activate()`. `app/inspections/repository.py` gains `latest_move_inspection`. Two new families run in `purge-applications` after the rent families: `move-out` (archive, forwarding blanking, retention) and `renewal-reminders` (emails after each workspace commits, as 6b). The React app gains the Renewal, Move-out and Deposit return cards, the archive action, the archived filter and the renewal reminder settings.

**Tech Stack:** As the 6c plans (Python 3.12, uv, FastAPI, SQLAlchemy 2 async, asyncpg, Alembic, Pydantic v2; pytest, testcontainers; React 18, Vite, TypeScript, TanStack Query, openapi-fetch, MSW, Vitest). No new dependencies.

**Spec:** `docs/superpowers/specs/2026-12-22-renewals-move-out-design.md` (decisions D1 to D24, binding). House style and task shape follow `docs/superpowers/plans/2026-12-22-deposits-statements-00-overview.md`; the code at `8a8bc93` (6c and the end-to-end fixes merged) is the base.

**Base:** branch `move-out` off `main` at `8a8bc93`, plus the commits that add the spec and these plans. Work on that branch.

## Plans and order

| Part | Plan | Produces | Depends on |
|---|---|---|---|
| 01 | `2026-12-22-renewals-move-out-01-backend.md` | Migration 0023, archive, renewals, notices, move-out records, forwarding addresses, deposit deductions and summary, notifications, settings, the two job families, erasure, regenerated client types | - |
| 02 | `2026-12-22-renewals-move-out-02-frontend.md` | Archive and archived views, Renewal card and settings, Move-out card, Deposit return card, My tenancy changes | 01 |
| 03 | `2026-12-22-renewals-move-out-03-runbook-verification.md` | Runbook section 21 and the local run; final verification | 02 |

### All tasks

| ID | Task | Part | Depends on |
|---|---|---|---|
| B-1 | Migration 0023, models, factories, schema tests | 01 | - |
| B-2 | Archive: tenants keep access until archive, manual archive, read-only guards, list filter, `TenancyOut` fields | 01 | B-1 |
| B-3 | Renewals: start a renewal, activation ends the old tenancy and carries the deposit, renewal state | 01 | B-2 |
| B-4 | Notices and the move-out record, forwarding address, check-out link | 01 | B-2 |
| B-5 | Deposit deductions and the deposit return summary | 01 | B-4 |
| B-6 | Notifications (category and target `tenancy`) and renewal settings | 01 | B-5 |
| B-7 | Daily jobs: `move-out` and `renewal-reminders`; erasure; CLI output; regenerated client types | 01 | B-3, B-6 |
| F-1 | Archive, archived views, list filter, My tenancy shows ended tenancies | 02 | B-7 |
| F-2 | Renewal card, start renewal dialog, reminder settings | 02 | F-1 |
| F-3 | Move-out card: notice, details, forwarding address, check-out link | 02 | F-2 |
| F-4 | Deposit return card: deductions, response, return date | 02 | F-3 |
| R-1 | Runbook: release notes, retention, rollback, live run | 03 | F-4 |
| V-1 | Final verification and the wording check | 03 | R-1 |

B-3 and B-4 both start from B-2; write them in the order above (B-4's diffs to `router.py`, `schemas.py` and the isolation matrix start from B-3's state).

## Global Constraints

Every constraint of the earlier overviews still applies (`2026-12-11-foundation-00-overview.md` to `2026-12-22-deposits-statements-00-overview.md`). Every task implicitly includes the lines below.

- No em dashes in any file (use a hyphen or rephrase); UK English; no company names anywhere.
- Commits: Conventional Commits on branch `move-out`, each ending with exactly one trailer line, passed with `--trailer`: `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>` (if a different model implements a task, put that model's name in the trailer instead). Keep git hooks on. Never commit to `main`, never amend with hooks off; never push, merge, deploy, call AWS or run the live browser run.
- Run backend commands from `backend/`, frontend commands from `frontend/`. Node: `export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"` first in every shell that runs `npm` or `npx`.
- Integration tests use the testcontainers fixtures in `backend/tests/conftest.py` (Docker must be running) and are marked `pytestmark = pytest.mark.integration`. The test database is shared by the session and never truncated: tests make their own agencies, tenancies and users and assert on their own rows only. **Job tests never run a family over every workspace at a moved clock**: they call the per-agency function (`daily.move_out_agency`, `reminders.remind_agency`) for their own workspace.
- Backend gate for every backend task: `uv run ruff check . && uv run ruff format --check . && uv run mypy app` plus `uv run pytest -q --deselect tests/integration/test_deps.py::test_rotated_token_is_saved_even_if_the_request_is_cancelled`. Frontend gate: `npm run lint && npm run typecheck && npm test`.
- The client types are regenerated once, in B-7: `(cd backend && uv run python -m app.cli export-openapi --out ../frontend/openapi.json) && (cd frontend && npm run gen:api) && (cd public-site && npm run gen:api)`. Never edit `openapi.json` or `schema.d.ts` by hand.
- Notes, addresses (forwarding and property), descriptions, reasons and names never go into logs, audit metadata or notification rows (ids, kinds, field names, dates, counts and amounts only).
- **Wording:** no user-facing text in this sub-project uses "compliant", "valid", "legal", "statutory", "lawful" or "deadline"; an empty item reads "Not recorded". V-1 checks it with a test.
- **Edits.** New files are given in full. A change to an existing file is an **Edit**: a `Find` block that occurs exactly once in the file as the previous step left it, and a `Replace with` block. If a `Find` block is not found exactly once, stop: an earlier step was applied differently. Where a step says "add" without a Find block (a list entry in a long test table), the step names the exact list and the line to add.
- Lock order wherever several rows are locked: property (`FOR SHARE`), tenancy (`FOR UPDATE`), then the record (deposit, move-out, notice, deduction, `FOR UPDATE`). A renewal activation locks the property, the new (draft) tenancy, then the old tenancy. Every check is read again under the locks.
- "Today" is the date in Europe/London: `app.viewings.rules.london_today(now)` on the server, `londonTodayIso()` on the client.
- Money in the API is integer pence.

## What goes wrong with these features, and where this plan stops it

| Risk | How it is prevented | Tested in |
|---|---|---|
| Rent charged on two tenancies after a renewal | Activation sets the old tenancy's last day to the day before the new start through `_apply_last_day` (reverses later charges); overlap rule unchanged | B-3 |
| A renewal activated twice or two renewals of one tenancy | Unique index `tenancies_one_renewal` (status not cancelled); service 409 "This tenancy already has a renewal" | B-1, B-3 |
| The deposit counted twice | Carried over only when the new tenancy has none, inside the activation transaction; the old summary says "Carried over to the renewal" and refuses deductions | B-3, B-5 |
| A notice read as legally checked | No validity logic; fixed sentence "The app does not check whether a notice meets any requirement."; banned-word test | B-4, V-1 |
| A notice and the scheduled end disagree | A notice is only recorded through `end()` in the same transaction; withdrawing calls `cancel_end()`; a later End form change leaves the notice as history (shown as recorded) | B-4 |
| Former tenants lose access before the deposit is settled | `finish()` keeps memberships; archive removes them | B-2 |
| Writes after archive | Service checks on every write route (409) and an insert guard on five tables | B-1, B-2 |
| Forwarding address kept too long or seen by landlords | Blanked by the job 365 days after the last day and at erasure; `forwarding` is null in the answer for callers who are neither managing side nor tenants of the tenancy | B-4, B-7 |
| Deductions above the deposit or recorded twice | Cap under the deposit lock; `UNIQUE (deposit_id, request_key)` with `ON CONFLICT DO NOTHING` | B-5 |
| A deposit deduction changes the rent ledger | Separate table, never read by `app.rent.ledger`; test counts rent entries | B-5 |
| Reminder storms or repeats | Unique `(tenancy_id, end_date)`; window ends on the end date; off switch | B-7 |
| Text in audit or logs | Audit metadata built from ids, field names, amounts and counts; tests assert the note, address and description are absent | B-4, B-5, B-7 |
| Someone reaches another workspace's move-out | Every route through the tenancy resolver; deduction reverse through the deduction's tenancy; isolation matrix rows | B-2 to B-6 |

## Shared contracts

### Database (migration `0023_renewals_move_out.py`)

As spec section 4. Names used by the code: tables `renewal_settings`, `renewal_reminders`, `tenancy_notices`, `move_outs`, `deposit_deductions`; columns `tenancies.renews_tenancy_id`, `tenancies.archived_at`, `tenancies.archived_by`, `tenancy_deposits.carried_from_tenancy_id`; constraints `tenancies_archived`, `tenancies_renews_other`, `tenancies_end_reason_check`; index `tenancies_one_renewal`, `tenancy_notices_one_live`; triggers `tenancies_archive_guard`, `tenancy_notices_guard`, `move_outs_guard`, `deposit_deductions_guard`, `<table>_archived_guard` (function `refuse_archived_tenancy()`). Runtime grants: `SELECT, INSERT` on every new table; `UPDATE (enabled, lead_days, updated_by, updated_at)` on `renewal_settings`; `UPDATE (withdrawn_at, withdrawn_by, withdrawal_reason, note, purged_at)` on `tenancy_notices`; `UPDATE (move_out_on, keys_returned_on, keys_note, meters_read_on, meter_readings, forwarding_address, forwarding_given_on, forwarding_given_by, deposit_response, deposit_returned_on, note, updated_by, updated_at, forwarding_blanked_at, purged_at)` on `move_outs`; `UPDATE (reversed_at, reversed_by, reversal_reason, description, purged_at)` on `deposit_deductions`. `tenancies` already has a table-wide `UPDATE` grant (migration 0005).

### API

As spec section 5. Rate limits: writes use the existing `rent-write` bucket name pattern with a new bucket `move-out-write` (`rate_limit_auth_per_minute`).

### Config (`app/core/config.py`)

`move_out_archive_days: int = Field(180, ge=30, le=3650)`, `move_out_forwarding_days: int = Field(365, ge=30, le=3650)`, `move_out_retention_years: int = Field(6, ge=1, le=50)` (environment `PP_MOVE_OUT_ARCHIVE_DAYS`, `PP_MOVE_OUT_FORWARDING_DAYS`, `PP_MOVE_OUT_RETENTION_YEARS`).

### Messages, verbatim

- 409: "This tenancy is archived and cannot be changed", "Only an ended tenancy can be archived", "Only an active tenancy can be renewed", "This tenancy already has a renewal", "A notice can only be recorded on an active tenancy", "This tenancy already has a notice. Withdraw it first.", "This tenancy has no notice to withdraw", "A notice cannot be withdrawn after the tenancy has ended", "Move-out details can be recorded once the tenancy has a last day", "This tenancy was renewed: nobody is moving out", "Record the deposit first", "The deposit was carried over to the renewal", "This deposit record was removed under the retention policy", "Deductions cannot be more than the deposit recorded", "Clear the return date to change deductions", "This deduction has already been recorded", "This deduction is already reversed".
- 400: "The renewal must start after the current tenancy started", "The end date must be after the start date" (the existing `create_draft_tenancy` check).
- 422: "Choose who gave notice" (`given_by`), "Enter the date the notice was given", "A notice cannot be dated in the future", "The notice cannot be dated before the tenancy started" (`given_on`), "Enter the last day the notice gives", "The last day cannot be before the notice was given", "The last day cannot be before the tenancy started" (`last_day`), "Enter up to 500 characters" (`note`, `meter_readings`, `forwarding_address`, `reason`), "Enter up to 200 characters" (`keys_note`, `description`), "A date cannot be in the future" (`keys_returned_on`, `meters_read_on`, `deposit_returned_on`), "Enter the forwarding address" (`address`), "Choose what the deduction is for" (`category`), "Describe the deduction" (`description`), "Enter an amount between £0.01 and £1,000,000" (`amount_pence`), "Give a reason" (`reason`), "Choose between 14 and 180 days" (`lead_days`), "Remove any control characters".
- Page text: "Not recorded"; "No notice recorded"; "The app does not check whether a notice meets any requirement."; "This is a record only. The platform does not hold or move money."; "The deposit was carried over to the renewal."; "Report not shared with tenants yet"; "This tenancy is archived. It can be read but not changed."; "kept until {date}"; "This tenancy was renewed: nobody is moving out."

### Audit actions

Spec D20. Targets: `tenancy` for everything except `move_out.deduction_reverse` (`deposit_deduction`) and `renewal.settings` (`agency`); job rows use the `_audit_counts` helper of `app.cases.retention`.

### Commands

`python -m app.cli purge-applications` prints, after `rent_reminder_emails_failed`: `tenancies_archived`, `forwarding_addresses_blanked`, `move_outs_purged`, `renewal_reminders_sent`, `renewal_reminder_emails_failed`.

### Frontend

`src/pages/move-out/queries.ts` (`moveOutKey(id)` = `["tenancy", id, "move-out"]`, `useMoveOut`, `useRenewalSettings`), `MoveOutCard.tsx`, `NoticeDialogs.tsx`, `MoveOutDialogs.tsx` (includes `ArchiveDialog`), `DepositReturn.tsx`, `RenewalCard.tsx`, `RenewalSettings.tsx`, `labels.ts`; tests `archive.test.tsx`, `renewal.test.tsx`, `move-out.test.tsx`, `deposit-return.test.tsx`, `wording.test.ts`. Fixtures gain `move_out.view`, `move_out.manage` (agency roles and owner), `move_out.view` (landlord), `move_out.view` and `move_out.give_address` (tenant), `moveOutFixture`, and the new `TenancyOut` fields.

## Repository file map (new and changed)

- Backend new: `backend/migrations/versions/0023_renewals_move_out.py`, `backend/app/move_out/{__init__,models,schemas,service,deductions,renewals,archive,notify,settings,daily,reminders,router}.py`; tests `backend/tests/integration/test_move_out_schema.py`, `test_archive_api.py`, `test_renewals_api.py`, `test_notices_api.py`, `test_move_out_api.py`, `test_deposit_deductions_api.py`, `test_move_out_notifications.py`, `test_renewal_settings_api.py`, `test_move_out_job.py`, `test_renewal_reminders_job.py`, `backend/tests/unit/test_move_out_wording.py`.
- Backend changed: `app/tenancies/{models,repository,schemas,service,router}.py`, `app/rent/{models,service,deposits,reminder_settings}.py`, `app/inspections/repository.py`, `app/notifications/{models,centre}.py`, `app/people/erasure.py`, `app/core/config.py`, `app/main.py`, `app/models_registry.py`, `app/cli.py`; tests `factories.py`, `test_reference_data.py`, `test_tenancies_api.py`, `test_scheduled_end.py`, `tests/isolation/test_isolation_matrix.py`.
- Frontend new: `frontend/src/pages/move-out/*` (above). Changed: `pages/tenancies/{TenancyDetail,MyTenancy,TenanciesList,queries}.tsx|ts`, `lib/labels.ts`, `pages/notifications` preference labels, `test/fixtures.ts`, `test/handlers.ts`; generated `openapi.json`, `src/api/schema.d.ts`, `public-site/src/api/schema.d.ts`.
- Docs: `docs/runbooks/dev-setup.md` (section 21), `docs/runbooks/local-dev.md` ("Trying renewals and move-out locally").

## How these plans were checked

Written from the code at `8a8bc93` (tenancies with the scheduled end, rent 6a to 6c, inspections 8b-1, notifications 7a, the evidence pipeline, the isolation matrix) and checked against spec sections 2 to 10 (see the self-review at the end of part 03). The code blocks were **not** built and replayed on a scratch clone before the plans were committed: the executor treats each task's "Run them and see them fail" and gate steps as the first real run, and fixes any defect in the task that owns the file with its own commit. Expected failures are given as the kind of failure, not exact counts. Where a step adds to a long existing test table (the isolation matrix, the expected permissions), it names the list and gives the rows in full rather than a Find block.
