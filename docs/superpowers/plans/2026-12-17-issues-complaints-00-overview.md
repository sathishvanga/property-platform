# Issues and Complaints (Sub-project 8a) Implementation Plan - Overview

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Tenants report problems with their home from a phone, with photos, and follow them to a resolution; the managing side records issues reported another way, works them through the blueprint's seven statuses with a timeline everyone involved can read, and agency landlords add updates on their properties. Formal complaints are kept apart from routine issues: a tenant raises one (or the managing side records it on their behalf), the managing side responds, keeps internal notes the tenant never sees, escalates and closes it with an outcome, and landlords see a summary only. Photos are stripped of location and camera details before they are stored, every file is malware-scanned before anyone can open it, and the shared evidence handling is built so inspections (8b) can reuse it. Notifications go through the 7a service; dashboards get counts; erasure and the daily retention purge cover the new data. The app records reports and updates: it never arranges repairs or contacts contractors.

**Architecture:** Migration `0017` adds six agency-owned tables (`record_counters`, `issues`, `issue_updates`, `complaints`, `complaint_updates`, `evidence_files`; row-level security, composite foreign keys, column grants, no `DELETE` for the runtime role and four guard triggers), widens the notification checks and adds the permissions 33 to 39. New modules: `app/evidence/` (presign, confirm with photo cleaning from the new `app/core/evidence_images.py`, scan refresh, linking, downloads and thumbnails), `app/issues/` and `app/complaints/` (resolvers, repositories, services, notifications, routers) and `app/cases/` (reference numbers, people and role labels, rate limits, `/handlers`, notification helpers, retention). The React app gains `/issues`, `/issues/new`, `/issues/:issueId`, `/complaints`, `/complaints/new`, `/complaints/:complaintId`, Home and record cards, the new menu entries and the `/support` redirect. CDK adds `evidence/` to the GuardDuty plan and the task roles (synth and unit tests only).

**Tech Stack:** As the messages plans (Python 3.12, uv, FastAPI, SQLAlchemy 2 async, asyncpg, Alembic, Pydantic v2, Redis, boto3, Pillow; pytest, testcontainers, moto; React 18, Vite, TypeScript, TanStack Query, openapi-fetch, MSW, Vitest; AWS CDK v2 in Python). No new dependencies: photo cleaning reuses Pillow (`pillow==13.0.0`, already a backend dependency, D19).

**Spec:** `docs/superpowers/specs/2026-12-17-issues-complaints-design.md` (binding; the draft of 2026-12-17 with its decisions D1 to D24 as recommended). Its section 13 open questions stay unbuilt, with their recommended answers (see "Owner decisions"). The 8b outline (`8b-outline.md`, inspections and monthly summaries) is not built; plan-writer note 4 says what 8b can reuse. House style follows `docs/superpowers/plans/2026-12-17-messages-00-overview.md`.

**Base:** branch `messages` at `5f95a43` (sub-project 7a complete: migration 0016, the shared notification service, `app/messages`, the messages frontend, the infrastructure for `messages/` and runbook section 15). Work on a new branch `issues-complaints` created from it.

## Plans and order

| Part | Plan | Produces | Depends on |
|---|---|---|---|
| 01 | `2026-12-17-issues-complaints-01-backend-foundation-evidence.md` | Migration 0017, models, resolvers, permissions, settings, factories; the evidence pipeline | - |
| 02 | `2026-12-17-issues-complaints-02-backend-issues-complaints.md` | Issues and complaints APIs with the isolation matrix; notifications; erasure, retention and summaries; regenerated client types | 01 |
| 03 | `2026-12-17-issues-complaints-03-frontend.md` | Issues list, form and detail; complaints list, form and detail per audience; Home and record cards, navigation, notification switches | 02 (the regenerated schema) |
| 04 | `2026-12-17-issues-complaints-04-infra-runbook-verification.md` | GuardDuty and task roles for `evidence/`; runbook; final verification | 01 (I-1), 03 (R-1, V-1) |

Each task ends with working, tested software and its own commit. I-1 can run in parallel with parts 02 and 03 once B-2 is committed; it is placed after F-4 so the branch history matches the verified replay.

### All tasks

| ID | Task | Part | Depends on |
|---|---|---|---|
| B-1 | Migration 0017, models, resolvers, case permissions and settings | 01 | - |
| B-2 | Evidence pipeline: photo cleaning, presign, confirm, scanning, downloads and thumbnails | 01 | B-1 |
| B-3 | Issues: report, record, list, detail and timeline | 02 | B-2 |
| B-4 | Issue updates: comments, status changes, resolve note, reopen, priority, handler and /handlers | 02 | B-3 |
| B-5 | Complaints: raise, record on behalf, list, detail per visibility level and timeline | 02 | B-4 |
| B-6 | Complaint handling: responses, internal notes, status, handler, deadline, escalation and closing | 02 | B-5 |
| B-7 | Issue and complaint notifications on the shared service | 02 | B-6 |
| B-8 | Erasure blocker and notice, the cases retention family, dashboard summaries; regenerate the client types | 02 | B-7 |
| F-1 | Issues list and the report or record form with photo upload | 03 | B-8 |
| F-2 | Issue detail: files, timeline, composer, resolve, reopen, handler and priority | 03 | F-1 |
| F-3 | Complaints: list, form and detail for the managing side, the complainant and landlords | 03 | F-2 |
| F-4 | Home and record cards, navigation and the /support redirect, notification switches, the open complaint blocker | 03 | F-3 |
| I-1 | GuardDuty scans evidence; API and jobs roles reach evidence/ | 04 | B-2 |
| R-1 | Runbook: issues and complaints live run, settings, evidence, retention and erasure | 04 | F-4, I-1 |
| V-1 | Final verification | 04 | R-1 |

The spec's delivery order (section 15) has twelve tasks; this plan keeps them in order (B-1 to B-8, F-1 to F-4), moves the infrastructure part of its task 2 into I-1, and splits the runbook and the final verification of its task 12 into R-1 and V-1.

## Global Constraints

Every Foundation, sub-project 2, 3, landlord-own-properties, marketplace, viewings, agreements and messages constraint still applies (`2026-12-11-foundation-00-overview.md`, `2026-12-12-properties-00-overview.md`, `2026-12-13-self-managing-00-overview.md`, `2026-12-15-landlord-own-properties.md`, `2026-12-16-marketplace-00-overview.md`, `2026-12-16-viewings-00-overview.md`, `2026-12-16-agreements-00-overview.md`, `2026-12-17-messages-00-overview.md`). Every task implicitly includes the lines below.

- No em dashes in any file (use a hyphen or rephrase); UK English; no company names anywhere.
- Commits: Conventional Commits on branch `issues-complaints`, each ending with exactly these two trailer lines (the commit steps pass them with `--trailer`):
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` and `Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24`. Never commit to `main`, never push, deploy, call AWS or run the live browser run.
- Run backend commands from `backend/`, frontend commands from `frontend/`, site commands from `public-site/`, infra commands from `infra/`. Node: `export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"` first in every shell that runs `npm` or `npx`.
- Integration tests use the testcontainers fixtures in `backend/tests/conftest.py` (Docker must be running) and are marked `pytestmark = pytest.mark.integration`. The test database is shared by the whole session and never truncated: tests make their own agencies, tenancies and users and assert on their own rows only.
- Backend gate for every backend task: `uv run ruff check . && uv run ruff format --check . && uv run mypy app` plus the full suite (`uv run pytest -q --deselect tests/integration/test_deps.py::test_rotated_token_is_saved_even_if_the_request_is_cancelled`; the deselected test is known to be flaky and is run with the rest in V-1). Frontend gate: `npm run lint && npm run typecheck && npm test`. Infra gate: `uv run ruff check . && uv run ruff format --check . && uv run mypy pp_infra && uv run pytest -q`.
- The client types are regenerated once, in B-8, for every schema change of B-2 to B-8: `(cd backend && uv run python -m app.cli export-openapi --out ../frontend/openapi.json) && (cd frontend && npm run gen:api) && (cd public-site && npm run gen:api)`. Never edit `openapi.json` or `schema.d.ts` by hand.
- Titles, descriptions, update text, file names, names, email addresses and addresses never go into logs, audit metadata or `notifications` rows (ids, types, statuses, counts and codes only). Emails name the reference and the address, never a description, an update or a file name.
- Diff blocks are exact `git diff` output against the state left by the previous task: save one to a file outside the repository (the repository's `tmp/` is not ignored in a fresh clone, so a block saved there would end up in the commit) and run `git apply <file>` from the repository root, or make the same edit by hand. New files are given in full (an empty block is an empty file: the `__init__.py` files of `app/cases`, `app/complaints`, `app/evidence` and `app/issues`). Generated files (`frontend/openapi.json`, `frontend/src/api/schema.d.ts`, `public-site/src/api/schema.d.ts`) are produced by the commands in the steps.

## Owner decisions this plan implements (provisional, recommended options)

The owner was not available when this plan was written. The spec's decision table (section 3, D1 to D24) is implemented as recommended, and its section 13 open questions stay unbuilt with their recommended answers. All of these are provisional and can be reversed in review:

1. Agency landlords do not report issues, and an agency cannot stop landlords changing issue status on its properties (13.1): landlords hold `issues.update`, not `issues.report`; revisit with granular permissions in sub-project 10.
2. Landlords see a complaint summary only (13.2, D14): reference, category, status, received date, response deadline, overdue, outcome and closed date; no tenant switch to hide a complaint from them.
3. Issue categories (D8) and complaint categories (5.4) as listed in the spec (13.3).
4. No internal notes on issues (13.4): agency and landlord use 7a property conversations.
5. No time limit on reopening and no withdrawal by the tenant (13.5).
6. No emergency guidance on the report form and no tenant urgency flag in 8a (13.6): the owner supplies the wording before launch.
7. Complaint statuses and outcomes as designed, closed complaints are final, the complainant does not see the handler's name, no default response deadline (D16) and redress wording goes inside the final response text (13.7).
8. Former tenants cannot raise complaints themselves; the managing side records them (13.8, D12).
9. No video or HEIC; PDFs stored as uploaded; 5 files per entry, 50 per record, 10 MB and 4,096 pixels (13.9).
10. No receipt email to the reporter; the confirmation screen and the issue page carry the reference (13.10).
11. Retention and erasure as spec 10.2 and 10.3 (13.11): 6 years for issues after the tenancy ends or the last activity, 6 years for complaints after closure, text kept through erasure, an open complaint blocks erasure; all settings because they remain subject to legal advice.
12. New issue emails go to every holder of `issues.manage` (13.12).
13. Every agency staff member handles complaints until sub-project 10 (13.13, D24).
14. No deadline reminders or overdue emails; the "Overdue" badge only (13.14).
15. 7a message attachments keep their photo metadata in 8a; applying the cleaning to them is a separate small change after 8a (13.15).

## Plan-writer notes (spec refresh and ambiguities resolved)

1. **Numbering.** Migration `0017` (revision `"0017"`, down revision `"0016"`); permissions 33 `issues.view`, 34 `issues.report`, 35 `issues.update`, 36 `issues.manage`, 37 `complaints.view`, 38 `complaints.raise`, 39 `complaints.manage`. `issues.view` and `complaints.view`: agency admin, agency staff, owner landlord, landlord, tenant; `issues.report` and `complaints.raise`: tenant; `issues.update`: the managing side and landlord; `issues.manage` and `complaints.manage`: agency admin, agency staff, owner landlord. Applicants hold none.
2. **Reference numbers.** `record_counters` (`agency_id`, `kind`, `last_value`) is advanced with one upsert per record, so two simultaneous reports get distinct numbers; references read `ISS-00001` and `CMP-00001`, per workspace.
3. **Timelines are ordered by `clock_timestamp()`.** Two entries written in one transaction (a status change and its note, a reopen) would share `now()`; both repositories insert updates with `created_at = clock_timestamp()` so the timeline order is stable.
4. **Evidence for 8b.** `app/evidence/files.py` knows nothing about issues or complaints beyond a `Staging` target (`subject_type`, `property_id`, `tenancy_id`, `record_id`) and the `subject_type` check in the schema: 8b adds `inspection` to `SUBJECT_TYPES`, the check constraint and its own presign routes, and reuses presign, confirm, cleaning, linking, scanning, downloads, thumbnails and the staged-file purge unchanged. Keys are `incoming/<agency>/evidence/<file>` (the existing one-day expiry) and `evidence/<agency>/<subject>/<file>` plus `.thumb`.
5. **Confirm and link.** Confirm checks only the Redis binding (uploader, workspace, subject, property, record), consumed atomically before anything is stored, and stores the cleaned bytes it read (never a copy of the incoming object). The record's own access is re-checked when files are linked (staged by the caller, same subject type and property, unlinked, not purged), so confirm is classified in the matrix as upload-bound (422 for another user's binding). WebP is accepted and stored as JPEG; PNG stays PNG; PDFs are stored as uploaded. Thumbnails are served inline as `image/webp` and are not audited; original downloads are attachments and audited (`evidence.download`).
6. **Messages the spec does not give.** 403 "You cannot update this issue", "You cannot add to this complaint" and "You cannot assign handlers here"; 422 "Choose a property" (managing side) or "Choose a tenancy" (tenant) when the report has no target; the shared verbatim table below lists every message.
7. **Received date and archived properties.** A complaint recorded on behalf without `received_on` is received today (London); complaints may be raised or recorded on archived properties (the tenancy decides), issues may not (409 "This property is archived").
8. **Handlers.** A handler who has left the managing side or been erased shows as "Unassigned" and is not a follower; the column keeps the id for history.
9. **First response.** `first_response_at` is set by the first update or reopen written by an updater (`issues.update`) who is not the reporter; tenants' comments never set it.
10. **Quiet changes.** Priority changes do not notify; PATCH with unchanged values writes no update and no audit row.
11. **Complaint shapes.** `ComplaintListItem` carries `level` (`full` or `summary`) and a null `title` at summary level; `GET /complaints/{id}` answers landlords with `ComplaintSummaryOut`; the timeline is refused to them (403 "You can see a summary of this complaint only", audited as `complaint.timeline` denied). Complainants see shared entries only.
12. **Notifications to the complainant** are sent only while they are on the tenancy (an ended tenant is still a tenant of it; a removed one is not).
13. **Retention details.** Staged evidence never linked is purged after 24 hours; the erase notice uses the latest keep-until date across the person's issues and complaints ("... kept until {date}, then removed", or "... {years} years after the tenancy ends, then removed" while a tenancy is still running). Without a documents bucket the purge skips records that have files rather than blank rows whose objects it cannot delete.
14. **OpenAPI name clash.** The case person schema is `CasePersonOut`, because `PersonOut` already names the people module's schema.
15. **Frontend audiences.** Tenants see no priority and no property filter; the managing side lands on the new issue or complaint after recording it, tenants see the confirmation. The issue composer is hidden on a resolved issue (reopen first). Placeholders read "Select a ..." so they never repeat the "Choose a ..." errors.
16. **Infrastructure.** I-1 extends `SCANNED_PREFIXES` with `evidence/`; the GuardDuty per-plan prefix limit and pricing could not be checked offline, so the runbook asks the operator to check both before the deploy.

## Shared contracts

### Database (migration `0017_issues_complaints.py`)

- `record_counters` (`agency_id`, `kind` `issue` or `complaint`, `last_value`).
- `issues` (`id`, `agency_id`, `reference_no`, `property_id`, `tenancy_id` (optional), `reported_by`, `category`, `title` (1 to 120), `description` (1 to 5,000), `status` (seven values), `priority`, `handler_user_id`, `first_response_at`, `resolved_at`, `last_activity_at`, `purged_at`, timestamps). `issues_guard`: no return to `submitted`, `reopened` only from `resolved`, text changes only at purge.
- `issue_updates` (`id`, `agency_id`, `issue_id`, `author_user_id`, `kind` `reported`, `comment`, `status_change`, `priority_change`, `handler_change`, `from_status`, `to_status`, `priority`, `handler_user_id`, `body`, `blanked_at`, `created_at`).
- `complaints` (`id`, `agency_id`, `reference_no`, `property_id`, `tenancy_id`, `complainant_user_id`, `recorded_by`, `category`, `title`, `description`, `status` (five values), `received_on`, `response_due_on`, `handler_user_id`, `escalated_at`, `outcome`, `closed_at`, `last_activity_at`, `purged_at`, timestamps). `complaints_guard` freezes closed complaints.
- `complaint_updates` (`id`, `agency_id`, `complaint_id`, `author_user_id`, `kind` `submitted`, `response`, `comment`, `internal_note`, `status_change`, `handler_change`, `deadline_change`, `closed`, `visibility` `shared` or `internal`, status, deadline, outcome and handler fields, `body`, `blanked_at`, `created_at`). `case_updates_guard` allows only blanking on both update tables.
- `evidence_files` (`id`, `agency_id`, `subject_type`, `property_id`, `tenancy_id`, the record and update ids (set once), `uploaded_by`, `object_key`, `thumb_key`, `display_filename`, `content_type` PDF, JPEG or PNG, `size_bytes`, `width`, `height`, `sha256`, `scan_status` (final once not pending), `purged_at`, `created_at`). `evidence_files_guard` enforces those rules.
- Row-level security (`agency_isolation`, enabled and forced) on all six; composite foreign keys keep every reference inside one agency; no `DELETE` grant on any of them. `notifications` checks gain the categories `issues` and `complaints`, the target types `issue` and `complaint` and the ten types.

### Backend modules

- `app/core/evidence_images.py` (new); `app/evidence/`: `models.py`, `schemas.py`, `files.py`, `router.py`.
- `app/cases/`: `models.py`, `counters.py`, `people.py`, `limits.py`, `schemas.py`, `router.py` (`/handlers`), `notify.py`, `retention.py`.
- `app/issues/` and `app/complaints/`: `models.py`, `resolver.py`, `repository.py`, `schemas.py`, `service.py`, `notify.py`, `router.py`.
- Changed: `app/agreements/files.py` (WebP sniff), `app/core/documents.py` (inline presigned GET), `app/notifications/` (categories, target types, titles), `app/people/` (blocker, notice), `app/cli.py` (purge output), `app/core/config.py`, `app/main.py`, `app/models_registry.py`.

### Settings (env prefix `PP_`)

`CASE_RATE_PER_HOUR` (10), `CASE_UPDATE_RATE_PER_HOUR` (60), `EVIDENCE_MAX_BYTES` (10485760), `EVIDENCE_MAX_EDGE` (4096), `ISSUE_RETENTION_YEARS` (6), `COMPLAINT_RETENTION_YEARS` (6). Reused: `DOCUMENTS_BUCKET`, `DOCUMENT_SCANNER`, `EMAIL_SENDER`, `APP_BASE_URL`, `RATE_LIMIT_AUTH_PER_MINUTE`.

### API (`/api/v1`)

| Method | Path | Access |
|---|---|---|
| POST | `/evidence/{file_id}/confirm` | uploader (Redis binding) |
| GET | `/evidence/{file_id}/download` | `issues.view` or `complaints.view` + the file's record, clean only, audited |
| GET | `/evidence/{file_id}/thumbnail` | as download, inline WebP, not audited |
| GET | `/issues?status=&priority=&category=&property_id=&tenancy_id=&open=&handler=&cursor=&limit=` | `issues.view` + resolver |
| GET | `/issues/summary` | `issues.view` (counts over visible issues) |
| POST | `/issues/files/presign` | `issues.report` or `issues.manage` |
| POST | `/issues` | `issues.report` (own active tenancy) or `issues.manage`, rate limited, 201 |
| GET | `/issues/{issue_id}`, `/issues/{issue_id}/updates` | `issues.view` + resolver |
| POST | `/issues/{issue_id}/files/presign`, `/issues/{issue_id}/updates`, `/issues/{issue_id}/reopen` | updaters, or tenants on an active tenancy (comments and reopen), rate limited |
| PATCH | `/issues/{issue_id}` | `issues.update` (priority); `issues.manage` (handler) |
| GET | `/handlers?for=issues\|complaints` | `issues.manage` or `complaints.manage` |
| GET | `/complaints?status=&category=&property_id=&overdue=&open=&handler=&cursor=&limit=` | `complaints.view` + level |
| GET | `/complaints/summary` | `complaints.view` |
| POST | `/complaints/files/presign`, `/complaints` | `complaints.raise` (own active tenancy) or `complaints.manage`, rate limited, 201 |
| GET | `/complaints/{complaint_id}` | full or summary by level |
| GET | `/complaints/{complaint_id}/updates` | full level only; shared entries only for the complainant |
| POST | `/complaints/{complaint_id}/files/presign`, `/complaints/{complaint_id}/updates` | `complaints.manage`, or the complainant while open (comments) |
| POST | `/complaints/{complaint_id}/status`, `/complaints/{complaint_id}/close`; PATCH `/complaints/{complaint_id}` | `complaints.manage` |

### Messages, verbatim

| Case | Status | Text |
|---|---|---|
| Record not visible | 404 | "issue not found" / "complaint not found" / "tenancy not found" / "file not found" |
| Not allowed here | 403 | "You cannot report an issue here" / "You cannot raise a complaint here" / "You cannot update this issue" / "You cannot add to this complaint" / "You cannot assign handlers here" (audited as denied) |
| Landlord asks for the timeline | 403 | "You can see a summary of this complaint only" |
| No target | 422 | "Choose a property" / "Choose a tenancy" |
| Tenancy not active | 409 | "This tenancy is not active, so you cannot add to it" |
| Archived property (issues) | 409 | "This property is archived" |
| Category | 422 | "Choose a category" |
| Title | 422 | "Enter a short summary of up to 120 characters" |
| Description | 422 | "Describe the problem in up to 5,000 characters" |
| Update text too long | 422 | "Enter up to 5,000 characters" |
| Note required (resolve, escalate) | 422 | "Add a note to explain this change" |
| Status transition | 409 | "This issue is already {status}" / "You cannot move this issue to {status}" / "You cannot move this complaint to {status}" |
| Reopen | 409 | "Only a resolved issue can be reopened" |
| Handler | 422 | "Choose someone from your team" |
| Complainant | 422 | "Choose a tenant of this tenancy" |
| Received date | 422 | "The date received cannot be in the future" |
| Deadline | 422 | "The response deadline must be on or after the date received" |
| Outcome | 422 | "Choose an outcome" |
| Closed complaint | 409 | "This complaint is closed" |
| Too many files | 422 | "You can attach up to 5 files at a time" / "This record already has the maximum of 50 files" |
| File not usable | 422 | "One of the attached files cannot be used" |
| File type | 422 | "Attach a photo (JPEG, PNG or WebP) or a PDF" |
| Unreadable photo | 422 | "This photo could not be read. Try a different photo." |
| File too large | 422 | "Each file must be 10 MB or smaller" |
| Upload unknown or consumed | 422 | "We could not find the uploaded file. Upload it again." |
| Download while scanning | 409 | "This file is still being checked. Try again in a minute." |
| Download infected or failed | 410 | "This file could not be accepted" |
| Download purged | 410 | "This file was removed under the retention policy" |
| Too many reports or updates | 429 | the existing rate-limit problem, `Retry-After: 3600` |

In-app titles: "New issue {reference} at {address}", "The status of issue {reference} at {address} has changed", "New update on issue {reference} at {address}", "Issue {reference} at {address} has been assigned to you", "New complaint {reference} about {address}", "There is an update on your complaint {reference}", "The tenant has added to complaint {reference}", "Complaint {reference} has been assigned to you", "New internal note on complaint {reference}", "Complaint {reference} has been closed".

### Events and audit actions

`issue.report`, `issue.update`, `issue.reopen`, `issue.priority`, `issue.assign`, `complaint.raise`, `complaint.update`, `complaint.status`, `complaint.assign`, `complaint.deadline`, `complaint.close`, `complaint.timeline` (denied only), `evidence.upload`, `evidence.download`, `issue.purge`, `complaint.purge`, `evidence.purge` (counts, no target). Notification types: `issue.reported`, `issue.status_changed`, `issue.updated`, `issue.assigned`, `complaint.submitted`, `complaint.updated`, `complaint.comment`, `complaint.assigned`, `complaint.internal_note`, `complaint.closed`.

### Commands

`purge-applications` gains the family `cases`; its output gains `cases_purged`, `complaints_purged`, `staged_evidence_purged`.

### Frontend routes and components

`/issues` (`IssuesList`, replacing the coming-soon page), `/issues/new` (`IssueNew`), `/issues/:issueId` (`IssueDetail` with `IssueTimeline` and `IssueComposer`), `/complaints` (`ComplaintsList`), `/complaints/new` (`ComplaintNew`), `/complaints/:complaintId` (`ComplaintDetail` with `ComplaintTimeline` and `ComplaintComposer`), `/support` redirects to `/issues`. Shared: `EvidenceUploader`, `FileGallery`, `ChoiceDialog`, `TextDialog`, case labels. Cards: `OpenIssuesCard`, `OpenComplaintsCard`, `YourIssuesCard`, `YourComplaintsCard` on Home; `IssuesCard` on the tenancy, property and My tenancy pages. Menus: "Issues" (`alert`) and "Complaints" (new icon `flag`) for every role but applicants.

### Infrastructure

`PpData`: GuardDuty protects `agreements/`, `messages/` and `evidence/`; the scan role reads and tags all three. `PpApp`: the API role gets and puts `incoming/*`, `agreements/*`, `messages/*`, `evidence/*` and reads the scan tag of the three stored prefixes; only the jobs role deletes, on all three.

## Repository file map (new and changed)

- Changed: `backend/app/agreements/files.py`
- New: `backend/app/cases/__init__.py`
- New: `backend/app/cases/counters.py`
- New: `backend/app/cases/limits.py`
- New: `backend/app/cases/models.py`
- New: `backend/app/cases/notify.py`
- New: `backend/app/cases/people.py`
- New: `backend/app/cases/retention.py`
- New: `backend/app/cases/router.py`
- New: `backend/app/cases/schemas.py`
- Changed: `backend/app/cli.py`
- New: `backend/app/complaints/__init__.py`
- New: `backend/app/complaints/models.py`
- New: `backend/app/complaints/notify.py`
- New: `backend/app/complaints/repository.py`
- New: `backend/app/complaints/resolver.py`
- New: `backend/app/complaints/router.py`
- New: `backend/app/complaints/schemas.py`
- New: `backend/app/complaints/service.py`
- Changed: `backend/app/core/config.py`
- Changed: `backend/app/core/documents.py`
- New: `backend/app/core/evidence_images.py`
- New: `backend/app/evidence/__init__.py`
- New: `backend/app/evidence/files.py`
- New: `backend/app/evidence/models.py`
- New: `backend/app/evidence/router.py`
- New: `backend/app/evidence/schemas.py`
- New: `backend/app/issues/__init__.py`
- New: `backend/app/issues/models.py`
- New: `backend/app/issues/notify.py`
- New: `backend/app/issues/repository.py`
- New: `backend/app/issues/resolver.py`
- New: `backend/app/issues/router.py`
- New: `backend/app/issues/schemas.py`
- New: `backend/app/issues/service.py`
- Changed: `backend/app/main.py`
- Changed: `backend/app/models_registry.py`
- Changed: `backend/app/notifications/centre.py`
- Changed: `backend/app/notifications/models.py`
- Changed: `backend/app/notifications/schemas.py`
- Changed: `backend/app/people/erasure.py`
- Changed: `backend/app/people/repository.py`
- Changed: `backend/app/people/schemas.py`
- New: `backend/migrations/versions/0017_issues_complaints.py`
- Changed: `backend/tests/factories.py`
- Changed: `backend/tests/fakes.py`
- Changed: `backend/tests/integration/test_access_schema.py`
- Changed: `backend/tests/integration/test_auth_routes.py`
- New: `backend/tests/integration/test_case_notifications_api.py`
- New: `backend/tests/integration/test_cases_erasure_retention.py`
- New: `backend/tests/integration/test_cases_schema.py`
- New: `backend/tests/integration/test_complaint_handling_api.py`
- New: `backend/tests/integration/test_complaints_api.py`
- New: `backend/tests/integration/test_evidence_api.py`
- New: `backend/tests/integration/test_issue_updates_api.py`
- New: `backend/tests/integration/test_issues_api.py`
- Changed: `backend/tests/integration/test_marketplace_reports.py`
- Changed: `backend/tests/integration/test_notifications_api.py`
- Changed: `backend/tests/integration/test_purge_isolation.py`
- Changed: `backend/tests/integration/test_reference_data.py`
- Changed: `backend/tests/integration/test_retention.py`
- Changed: `backend/tests/isolation/test_isolation_matrix.py`
- Changed: `backend/tests/unit/test_agreement_files.py`
- Changed: `backend/tests/unit/test_documents_s3.py`
- New: `backend/tests/unit/test_evidence_images.py`
- Changed: `docs/runbooks/dev-setup.md`
- Changed: `docs/runbooks/local-dev.md`
- Regenerated: `frontend/openapi.json`
- Regenerated: `frontend/src/api/schema.d.ts`
- Changed: `frontend/src/layout/Icon.tsx`
- Changed: `frontend/src/layout/layout.test.tsx`
- Changed: `frontend/src/layout/nav.ts`
- Changed: `frontend/src/pages/Home.tsx`
- New: `frontend/src/pages/cases/ChoiceDialog.tsx`
- New: `frontend/src/pages/cases/EvidenceUploader.tsx`
- New: `frontend/src/pages/cases/FileGallery.tsx`
- New: `frontend/src/pages/cases/HomeCards.tsx`
- New: `frontend/src/pages/cases/TextDialog.tsx`
- New: `frontend/src/pages/cases/cases-cards.test.tsx`
- New: `frontend/src/pages/cases/labels.ts`
- New: `frontend/src/pages/complaints/ComplaintComposer.tsx`
- New: `frontend/src/pages/complaints/ComplaintDetail.tsx`
- New: `frontend/src/pages/complaints/ComplaintNew.tsx`
- New: `frontend/src/pages/complaints/ComplaintTimeline.tsx`
- New: `frontend/src/pages/complaints/ComplaintsList.tsx`
- New: `frontend/src/pages/complaints/complaints.test.tsx`
- New: `frontend/src/pages/complaints/queries.ts`
- New: `frontend/src/pages/issues/IssueComposer.tsx`
- New: `frontend/src/pages/issues/IssueDetail.tsx`
- New: `frontend/src/pages/issues/IssueNew.tsx`
- New: `frontend/src/pages/issues/IssueTimeline.tsx`
- New: `frontend/src/pages/issues/IssuesCard.tsx`
- New: `frontend/src/pages/issues/IssuesList.tsx`
- New: `frontend/src/pages/issues/issue-detail.test.tsx`
- New: `frontend/src/pages/issues/issues.test.tsx`
- New: `frontend/src/pages/issues/queries.ts`
- Changed: `frontend/src/pages/notifications/labels.ts`
- Changed: `frontend/src/pages/owner.test.tsx`
- Changed: `frontend/src/pages/people/PersonPage.tsx`
- Changed: `frontend/src/pages/properties/PropertyDetail.tsx`
- Changed: `frontend/src/pages/properties/landlord-own.test.tsx`
- Changed: `frontend/src/pages/tenancies/MyTenancy.tsx`
- Changed: `frontend/src/pages/tenancies/TenancyDetail.tsx`
- Changed: `frontend/src/routes.tsx`
- Changed: `frontend/src/test/fixtures.ts`
- Changed: `frontend/src/test/handlers.ts`
- Changed: `infra/pp_infra/app_service.py`
- Changed: `infra/pp_infra/data.py`
- Changed: `infra/tests/test_app_service.py`
- Changed: `infra/tests/test_data.py`
- Regenerated: `public-site/src/api/schema.d.ts`

## Isolation matrix entries (B-2 to B-8)

Every new route is classified in `backend/tests/isolation/test_isolation_matrix.py`. The world gains an issue with an update and a clean evidence file, and a complaint with an update. The evidence download and thumbnail join `RECORD_ENDPOINTS`; confirm joins `UPLOAD_BOUND_ROUTES` and expects 422 `validation-error` for another person's upload (B-2). The issue and complaint routes (read, timeline, presign, updates, reopen, PATCH, status, close) join `RECORD_ENDPOINTS` with their permissions; `POST /issues` and `POST /issues/files/presign` accept `issues.report` as well (`ALSO_ACCEPTS`), and the complaint creation routes accept `complaints.raise`; `GET /issues` and `GET /complaints` join `LIST_ENDPOINTS`; the snapshot SQL covers the new rows (B-3 to B-6). `/handlers`, `/issues/summary` and `/complaints/summary` join `AGENCY_SCOPED_EXEMPT`: they answer from the caller's workspace only and their own tests prove it (B-4, B-8). The positive control runs as agency admin.

## How these plans were verified

Every task's code was written and committed, in order, in a throwaway clone of this repository under `/Users/satishvanga/Desktop/Dev/tmp/` (branch `plan-8a` from `5f95a43`, deleted afterwards). Each task had a genuine red run (its tests run with the implementation set aside, failing as its Step 2 says) and then a green run; the full backend suite passed at every backend task. Every diff and file in the part plans was generated from those commits. A second fresh clone of `5f95a43` then had every block of the four part plans applied in order (new files written, diffs applied with `git apply`, the client types regenerated at B-8, each task committed with its plan commit step). After each of the 14 tasks its git tree hash matched the original commit's exactly. All gates were then run on that replay:

- Backend: ruff, format and mypy clean; 1334 tests, total coverage 97.47%. The only failure was the known flaky `test_rotated_token_is_saved_even_if_the_request_is_cancelled`, which passed when re-run alone.
- OpenAPI export and both clients' types regenerate with no drift.
- Frontend: lint, type-check, 407 tests (47 files) and build.
- Public site: lint, type-check, 24 tests and `next build`.
- Infra: ruff, format, mypy and 107 tests including the whole-app synth.
- No em dash in any changed file; 14 commits, each with both trailers.

Not verified (by design): the live browser run in the runbook, anything in AWS (GuardDuty on `evidence/`, its prefix limit and pricing, SES, the deployed jobs task), and `docker compose up` of the full stack.
