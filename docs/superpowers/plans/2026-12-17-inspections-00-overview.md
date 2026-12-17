# Inspections (Sub-project 8b-1) Implementation Plan - Overview

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The managing side (an agency, or the owner of a self-managed workspace) plans inspections of a property, proposes a visit to the tenants with neutral wording and its own message, records what was found room by room with dated photographs, meter readings and inventory changes, and publishes the result as numbered report versions that never change. Landlords request inspections, read every version and acknowledge it; tenants reply to proposed visits, read the versions shared with them, acknowledge them and comment where comments are on. Observations flagged for follow-up become follow-up actions. Notifications go through the 7a service, dashboards and record pages get inspection cards, and erasure and the daily retention purge cover the new data. The app records proposed visits, replies, findings and reports: it never states, calculates or implies a right to enter a home.

**Architecture:** Migration `0018` adds eight agency-owned tables (`inspection_plans`, `inspections`, `inspection_updates`, `inspection_drafts`, `inspection_reports`, `inspection_acknowledgements`, `inspection_follow_ups`, `inspection_summary_runs`; row-level security, composite foreign keys, column grants, no `DELETE` for the runtime role, guard triggers), adds `inspection_id` and `captured_at` to `evidence_files`, widens the counter, evidence and notification checks and adds the permissions 40 to 43. `app/evidence/files.py` gets a subject registry with an `inspection` subject; `app/core/evidence_images.py` can read the photo's capture time before cleaning. The new module `app/inspections/` holds models, resolver, plans, repository, service (scheduling), content and reports (drafts and versions), notify, retention, schemas and router. The React app gains `/inspections`, `/inspections/new`, `/inspections/:inspectionId`, `/inspections/:inspectionId/report` and `/inspections/:inspectionId/reports/:version`, cards on Home, property, tenancy and My tenancy, the menu entries and the email switch. No infrastructure change in 8b-1.

**Tech Stack:** As the issues and complaints plans (Python 3.12, uv, FastAPI, SQLAlchemy 2 async, asyncpg, Alembic, Pydantic v2, Redis, boto3, Pillow; pytest, testcontainers, moto; React 18, Vite, TypeScript, TanStack Query, openapi-fetch, MSW, Vitest; AWS CDK v2 in Python). No new dependencies.

**Spec:** `docs/superpowers/specs/2026-12-17-inspections-design.md` (binding; the draft of 2026-12-17 with its decisions D1 to D24 at their recommended options and the open questions of its section 14 answered as recommended). The spec's section 2 split is applied: this plan is **8b-1**; the monthly summary, "Create issue" from a follow-up, the jobs task email settings (I-1) and the `/inspections/summary` page are **8b-2**, a separate plan (see `NOTES.md` next to these files). Migration 0018 already creates everything 8b-2 needs (`inspection_summary_runs`, the `inspection_summary` target type, `inspection_follow_ups.issue_id`), so 8b-2 has no migration. House style follows `docs/superpowers/plans/2026-12-17-issues-complaints-00-overview.md`.

**Base:** branch `issues-complaints` at `b335c39` (sub-project 8a complete: migration 0017, the evidence pipeline, `app/issues`, `app/complaints`, `app/cases`, their frontend, the infrastructure for `evidence/` and runbook section 16). Work on a new branch `inspections` created from it.

## Plans and order

| Part | Plan | Produces | Depends on |
|---|---|---|---|
| 01 | `2026-12-17-inspections-01-backend-foundation-evidence.md` | Migration 0018, models, resolver, permissions, settings, factories; the evidence subject registry and capture time | - |
| 02 | `2026-12-17-inspections-02-backend-inspections.md` | Plans, scheduling, replies, drafts, versions, sharing, acknowledgements, comments, follow-ups, notifications, retention and erasure, with the isolation matrix; regenerated client types | 01 |
| 03 | `2026-12-17-inspections-03-frontend.md` | Inspections list and forms, detail per audience, report editor, report page, cards, navigation and the email switch | 02 (the regenerated schema) |
| 04 | `2026-12-17-inspections-04-runbook-verification.md` | Runbook section and live run; final verification | 03 |

Each task ends with working, tested software and its own commit, in the order below (the branch history matches the verified replay).

### All tasks

| ID | Task | Part | Depends on |
|---|---|---|---|
| B-1 | Migration 0018, models, resolver, inspection permissions and settings | 01 | - |
| B-2 | Evidence subject registry, inspection files and photo capture time | 01 | B-1 |
| B-3 | Plans, requests, scheduling, replies, lists, dashboard summary and timelines | 02 | B-2 |
| B-4 | Drafts, photos, published versions, sharing, acknowledgements, comments and follow-ups | 02 | B-3 |
| B-5 | Notifications, emails and the purged-target rule in the centre | 02 | B-4 |
| B-6 | Retention family, erase notice line and regenerated client types | 02 | B-5 |
| F-1 | Inspections list, schedule and request forms, navigation | 03 | B-6 |
| F-2 | Inspection detail for each audience, replies, timeline, comments and follow-ups | 03 | F-1 |
| F-3 | Report editor with rooms, observations, meters, photos and publishing | 03 | F-2 |
| F-4 | Report page, acknowledgements, sharing, plan and inspection cards, email switch | 03 | F-3 |
| R-1 | Runbook: inspections release notes, settings, photos, retention, erasure and the live run | 04 | F-4 |
| V-1 | Final verification | 04 | R-1 |

The spec's delivery order (section 16) has twelve tasks for the whole of 8b. Cut along its section 2: the monthly summary leaves B-5 and B-6, I-1 and "Create issue" leave B-4 and F-4, and the summary page leaves its task 12. Its F-1 property card with the plan dialog moved to F-4 with the other cards; its task 12 is split into R-1 and V-1.

## Global Constraints

Every Foundation, sub-project 2, 3, landlord-own-properties, marketplace, viewings, agreements, messages and issues-and-complaints constraint still applies (`2026-12-11-foundation-00-overview.md`, `2026-12-12-properties-00-overview.md`, `2026-12-13-self-managing-00-overview.md`, `2026-12-15-landlord-own-properties.md`, `2026-12-16-marketplace-00-overview.md`, `2026-12-16-viewings-00-overview.md`, `2026-12-16-agreements-00-overview.md`, `2026-12-17-messages-00-overview.md`, `2026-12-17-issues-complaints-00-overview.md`). Every task implicitly includes the lines below.

- No em dashes in any file (use a hyphen or rephrase); UK English; no company names anywhere.
- Commits: Conventional Commits on branch `inspections`, each ending with exactly these two trailer lines (the commit steps pass them with `--trailer`):
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` and `Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24`. Never commit to `main`, never push, merge, deploy, call AWS or run the live browser run.
- Run backend commands from `backend/`, frontend commands from `frontend/`, site commands from `public-site/`, infra commands from `infra/`. Node: `export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"` first in every shell that runs `npm` or `npx`.
- Integration tests use the testcontainers fixtures in `backend/tests/conftest.py` (Docker must be running) and are marked `pytestmark = pytest.mark.integration`. The test database is shared by the whole session and never truncated: tests make their own agencies, tenancies and users and assert on their own rows only (totals across agencies use `>=`).
- Backend gate for every backend task: `uv run ruff check . && uv run ruff format --check . && uv run mypy app` plus the full suite (`uv run pytest -q --deselect tests/integration/test_deps.py::test_rotated_token_is_saved_even_if_the_request_is_cancelled`; the deselected test is known to be flaky and is run with the rest in V-1). Frontend gate: `npm run lint && npm run typecheck && npm test`. Infra gate (V-1 only; no infra change): `uv run ruff check . && uv run ruff format --check . && uv run mypy pp_infra && uv run pytest -q`.
- The client types are regenerated once, in B-6, for every schema change of B-2 to B-6: `(cd backend && uv run python -m app.cli export-openapi --out ../frontend/openapi.json) && (cd frontend && npm run gen:api) && (cd public-site && npm run gen:api)`. Never edit `openapi.json` or `schema.d.ts` by hand.
- Messages to tenants, notes, reasons, observations, comments, attendees, summaries, file names, names, email addresses and addresses never go into logs, audit metadata or `notifications` rows (ids, types, statuses, counts and codes only). Emails name the reference and the address, never a date, time, message, note, observation, comment, count or name.
- Diff blocks are exact `git diff` output against the state left by the previous step: save each one to a file **outside the repository** (the repository's `tmp/` is not ignored in a fresh clone, so a block saved there would end up in the commit) and run `git apply <file>` from the repository root, or make the same edit by hand. Apply the blocks of a step in the order given. New files are given in full (an empty block is an empty file: `backend/app/inspections/__init__.py`). Generated files (`frontend/openapi.json`, `frontend/src/api/schema.d.ts`, `public-site/src/api/schema.d.ts`) are produced by the command in B-6 Step 4.
- Lock order wherever several rows are locked: property (`FOR SHARE`), then tenancy, then inspection (`FOR UPDATE`). Every check that something is "unchanged" or "not yet done" re-reads under the lock.

## Owner decisions this plan implements (approved, recommended options)

The owner approved planning and building with every spec decision at its recommended option. D1 to D24 are implemented as written in spec section 3 (D17 and D18 to D20 in 8b-2), and the section 14 open questions are answered as recommended:

1. Landlords request inspections; the managing side schedules them and proposes the time (14.1, D5). "Agency authorised by the landlord" is revisited in sub-project 10.
2. Per-property plans with intervals of 1, 2, 3, 4, 6 or 12 months, producing due dates only; no default (14.2, D6).
3. Owner-supplied message per visit, prefilled from the last one, with the app's neutral sentence and no notice period (14.3, D7). The owner has the neutral sentence and the scheduling reminder checked for each UK nation before launch.
4. Share per version, ticked by default for check-in and check-out only; tenant comments on by default for check-in and check-out only; no hiding of single observations (14.4, D12, D14).
5. Device capture time kept, labelled "device time, not verified", for inspection photos only; no photos on comments (14.5, D15).
6. The starter rooms of D10 plus "Start from the last report"; no template editor (14.6).
7. "Create issue" from a follow-up (14.7, D17): 8b-2.
8. Monthly summary as recommended (14.8, D18, D19): 8b-2.
9. The unshared check-out warning belongs to sub-project 9 (14.9); 8b-1 does not build `latest_report` either, which 9 adds when it needs it.
10. Retention 6 years after the tenancy ends (or after the last activity without a tenancy), text kept through erasure, all subject to legal advice (14.10).
11. Limits: 200 photos and files per inspection, 10 per batch, 40 rooms, 30 observations and 30 photos per room, 10 photos per observation, 10 meters (14.11).
12. No KPI dashboard (14.12, D20): "Completed: n of m planned" comes with the 8b-2 summary.
13. Role labels instead of staff names for tenants (14.13, D24).
14. No reminders before a visit and no overdue emails (14.14).

## Plan-writer notes (spec refresh and ambiguities resolved)

1. **Numbering.** Migration `0018` (revision `"0018"`, down revision `"0017"`); permissions 40 `inspections.view` (agency admin, agency staff, owner landlord, landlord, tenant), 41 `inspections.manage` (agency admin, agency staff, owner landlord), 42 `inspections.request` (landlord), 43 `inspections.respond` (landlord, tenant). Applicants hold none. References read `INS-00001`, per workspace.
2. **Tenant visibility.** Tenants see an inspection once it has a planned date (`planned_on IS NOT NULL`), not whenever its status is not `requested`: a declined request becomes `cancelled` without a date and must stay hidden. A past visit recorded by the managing side stores an empty message and notifies nobody.
3. **Statuses in messages.** The 409 "This inspection is {status}, so this cannot be done" uses "recorded as not gone ahead" for `missed`. "Did not go ahead" before the planned date is 409 "The visit date has not been reached yet".
4. **Extra routes the spec implies.** `GET /inspections/due-properties` (the overdue property rows of spec 7.6) and `GET /inspections/last-message` (the D7 prefill). Lists are ordered by `last_activity_at` descending in every bucket.
5. **Plan due date.** `next_due_on = max(starts_on, conducted_on of the latest version 1 of a completed routine or check-in + interval)`; check-out does not move it.
6. **Extra fields.** `InspectionOut` carries `can_schedule`, `can_cancel`, `can_decline`, `can_mark_missed`, `can_reply`, `can_edit_report`, `can_comment`, `can_share`, `tenant_response_at` and `tenant_response_note` so the frontend never re-derives permissions. `tenant_response` is the household's latest reply since the last schedule or reschedule; a "suits" reply stores no note.
7. **Summary shape.** `GET /inspections/summary` fills the buckets of the caller's role and leaves the others null (managing side: upcoming, overdue, awaiting report, requests; landlords: upcoming, overdue, requests, awaiting acknowledgement; tenants: upcoming, awaiting acknowledgement, replies outstanding).
8. **Report content.** Rooms, observations and meters refer to photos by id; `DraftOut` and `ReportOut` carry a `files` list. A draft may hold a meter without a reading; publishing requires it. Ids must be unique ("Each room, observation and meter needs its own id"). Start from the previous report gives new room ids, copies names (and conditions and notes when asked), never photos or observations, and keeps the draft's meters; without an earlier report it is 409 "There is no earlier report for this property to start from".
9. **Sharing without a tenancy** is 409 "This inspection has no tenancy to share the report with"; `share_with_tenants` is ignored on such an inspection. Tenants get `[]` from the follow-ups list. The follow-up `issue` field is always null in 8b-1.
10. **Notifications.** Titles are worded by the plan (spec 9.2 gives intent only). The reply line goes only into tenant proposal emails. `missed` and `acknowledged` are in-app only. A declined request notifies the requester and the landlords, never tenants. Tenants are those of the tenancy with an active tenant membership. The purged-target filter in the centre applies to issues, complaints and inspections.
11. **Retention.** The unused-file purge locks the inspection row with `SKIP LOCKED` (a draft save holds it), so a busy row waits until the next run. The pending erase notice for an inspection without an ended tenancy reads "... kept until 6 years after the inspection is closed, then removed". Kept inspections for the notice are those with a reply or comment written by the person. Audit metadata of `inspection.purge`: `inspections_purged`, `versions_blanked`, `updates_blanked`, `files_deleted`, `unused_files_deleted`.
12. **Frontend wording the spec leaves open.** Tenant "Reports" tab lists completed inspections; the managing side and landlords get a "Follow-ups" tab (open follow-ups across the workspace); the comment audience select is labelled "Who can see it"; the reschedule dialog's button is "Save new date", the missed dialog's "Record", the decline dialog's "Decline request"; the request date shown is the request's creation date; the plan dialog is titled "Regular inspections" with the option "No regular inspections"; "Start from the last report" offers "Room names only" and "Room names, conditions and notes". The "Monthly summary" links come with 8b-2.
13. **Editor behaviour.** A photo is linked to the inspection as soon as its upload is confirmed (`POST /inspections/{id}/files`) and then referred to by id in the draft. Any upload still in progress, failed or refused blocks "Save draft" and "Publish" until it is removed. "Publish" saves unsaved changes first. The app uses a component router without data routers, so "Leave without saving?" catches in-app links with a capture click handler and the browser's `beforeunload` for closing the tab.

## Shared contracts

### Database (migration `0018_inspections.py`)

- `inspection_plans` (`agency_id`, `property_id` unique, `interval_months` in 1, 2, 3, 4, 6, 12, `starts_on`, `next_due_on`, `updated_by`, timestamps).
- `inspections` (`id`, `agency_id`, `reference_no`, `property_id`, `tenancy_id` (optional; required and active for check-in and check-out), `purpose`, `purpose_label` (Other only, up to 80), `status` (`requested`, `scheduled`, `completed`, `cancelled`, `missed`), `planned_on`, `time_from`, `time_to`, `notice_message` (up to 2,000), `requested_by`, `request_note`, `preferred_on`, `scheduled_by`, `tenant_comments_enabled`, `closed_reason`, `completed_at`, `last_activity_at`, `purged_at`, timestamps). One open check-in and one open check-out per tenancy (partial unique index). `inspections_guard`: allowed transitions only, reschedule only while scheduled, purged rows frozen; `inspections_text_purge`: text blank once purged.
- `inspection_updates` (`kind` `requested`, `scheduled`, `rescheduled`, `cancelled`, `declined`, `missed`, `response`, `comment`, `published`, `shared`, `comments_setting`, `follow_up_done`; `visibility` `everyone` or `landlords` by kind; snapshot fields; `body`; `blanked_at`). Only blanking is allowed after insert.
- `inspection_drafts` (one per inspection, `revision`, `conducted_on`, `attendees`, `tenant_present`, `summary`, `content` JSON, `file_ids`).
- `inspection_reports` (`inspection_id`, `version` sequential, `content`, `file_ids`, `change_note` required from version 2, `observations_total`, `observations_new`, `shared_with_tenants_at` set once, `published_by`, `published_at`, `purged_at`). Frozen except the share and the purge.
- `inspection_acknowledgements` (insert only, one per person and version), `inspection_follow_ups` (one per flagged observation id; `done_at` and `done_note` final; `issue_id` set once, used by 8b-2), `inspection_summary_runs` (8b-2).
- `evidence_files` gains `inspection_id` (set once) and `captured_at`; `subject_type` gains `inspection`; the staged index is recreated with `inspection_id IS NULL`. `record_counters.kind` gains `inspection`. `notifications` and `notification_preferences` gain the category `inspections`, the target types `inspection` and `inspection_summary` and the types below.
- Row-level security (`agency_isolation`, enabled and forced) on all eight tables; composite foreign keys keep every reference inside one agency; no `DELETE` grant on any of them.

### Backend modules

- `app/inspections/`: `models.py`, `resolver.py`, `plans.py`, `repository.py`, `schemas.py`, `service.py`, `content.py`, `reports.py`, `notify.py`, `retention.py`, `router.py`.
- Changed: `app/evidence/` (`files.py` registry, `models.py`, `router.py`, `schemas.py`), `app/core/evidence_images.py` (capture time), `app/cases/` (`models.py` prefix `INS`, `limits.py` kinds, `retention.py` staged condition), `app/notifications/` (`models.py`, `schemas.py`, `centre.py`), `app/people/` (`erasure.py`, `repository.py`), `app/cli.py`, `app/core/config.py`, `app/main.py`, `app/models_registry.py`.

### Settings (env prefix `PP_`)

`INSPECTION_RETENTION_YEARS` (6), `INSPECTION_MAX_FILES` (200), `INSPECTION_FILES_PER_BATCH` (10). Reused: `CASE_RATE_PER_HOUR` (new requests and inspections, own counter), `CASE_UPDATE_RATE_PER_HOUR` (replies and comments, own counter), `RATE_LIMIT_AUTH_PER_MINUTE` (per-IP write limit), `EVIDENCE_MAX_BYTES`, `EVIDENCE_MAX_EDGE`, `DOCUMENTS_BUCKET`, `DOCUMENT_SCANNER`, `EMAIL_SENDER`, `APP_BASE_URL`.

### API (`/api/v1`)

| Method | Path | Access |
|---|---|---|
| GET | `/properties/{property_id}/inspection-plan` | `inspections.view` + property |
| PUT | `/properties/{property_id}/inspection-plan` | `inspections.manage` |
| GET | `/inspections?status=&purpose=&property_id=&tenancy_id=&bucket=&cursor=&limit=` | `inspections.view` + resolver |
| GET | `/inspections/summary` | `inspections.view` (counts over visible inspections) |
| GET | `/inspections/due-properties?property_id=&cursor=&limit=` | `inspections.manage` or `inspections.request` (landlords: their properties) |
| GET | `/inspections/last-message` | `inspections.manage` |
| POST | `/inspections` | `inspections.manage` (schedule or record a past visit) or `inspections.request` (landlord request), rate limited, 201 |
| GET | `/inspections/{inspection_id}`, `/inspections/{inspection_id}/updates` | `inspections.view` + level |
| POST | `/inspections/{inspection_id}/schedule`, `/cancel`, `/decline`, `/missed`; PATCH `/inspections/{inspection_id}` | `inspections.manage` |
| POST | `/inspections/{inspection_id}/response` | `inspections.respond` (tenants of the active tenancy), rate limited, 201 |
| GET, PUT | `/inspections/{inspection_id}/draft` | `inspections.manage` |
| POST | `/inspections/{inspection_id}/draft/start-from-previous`, `/files/presign`, `/files`, `/reports` (201) | `inspections.manage` |
| GET | `/inspections/{inspection_id}/reports`, `/reports/{version}` | `inspections.view` + level (tenants: shared versions only) |
| POST | `/inspections/{inspection_id}/reports/{version}/share` | `inspections.manage` |
| POST | `/inspections/{inspection_id}/reports/{version}/acknowledge` | `inspections.respond` |
| POST | `/inspections/{inspection_id}/comments` | `inspections.view` + D14 rules, rate limited, 201 |
| GET | `/inspections/{inspection_id}/follow-ups`, `/inspection-follow-ups?status=&property_id=&cursor=&limit=` | `inspections.view` (tenants get none) |
| POST | `/inspection-follow-ups/{follow_up_id}/done` | `inspections.manage` |
| GET | `/evidence/{file_id}/download`, `/evidence/{file_id}/thumbnail` | the 8a routes, now also `inspections.view` with the inspection visibility rule |

### Messages, verbatim

| Case | Status | Text |
|---|---|---|
| Record not visible | 404 | "inspection not found" / "report not found" / "follow-up not found" |
| Not allowed here | 403 | "You cannot arrange an inspection here" / "You cannot respond to this inspection" (audited as denied) |
| Archived property | 409 | "This property is archived" |
| Check-in or check-out without an active tenancy | 422 | "Choose an active tenancy for this inspection" |
| Tenancy not active | 409 | "This tenancy is not active, so you cannot add to it" |
| Second open check-in or check-out | 409 | "This tenancy already has an open {check-in or check-out} inspection" |
| Status | 409 | "This inspection is {status}, so this cannot be done" (`missed` reads "recorded as not gone ahead") |
| Purged inspection | 409 | "This inspection was removed under the retention policy" |
| Visit date | 409 | "This visit date has passed" / "The visit date has not been reached yet" |
| Purpose | 422 | "Choose a purpose" / "Say what this inspection is for in up to 80 characters" |
| Date and window | 422 | "Choose a date" / "Enter both times, with the end after the start" |
| Message, notes, reasons | 422 | "Enter up to 2,000 characters" / "Enter up to 1,000 characters" / "Give a reason" / "Say which times would suit you better" |
| Plan | 422 | "Choose how often to inspect" / "Choose when the first inspection is due" |
| Draft revision | 409 | "This draft was changed by someone else. Reload to see the latest version." |
| Content | 422 | "Enter a room name of up to 80 characters" / "Describe the observation in up to 1,000 characters" / "Enter the reading as digits, for example 012345.6" / "Each room, observation and meter needs its own id" / "Enter up to 2,000 characters" / "Enter up to 500 characters" / "Enter up to 5,000 characters" |
| Content limits | 422 | "This report has reached the limit of {limit} {rooms, meter readings, observations in a room, photos in a room, photos for an observation}" |
| Publication | 422 | "Add at least one room before publishing" / "Choose a condition for every room before publishing" / "Enter the date the inspection was carried out (not in the future)" / "Say what changed in this version" |
| Photos | 422 | "One of the photos cannot be used. Remove it and try again." / "You can add up to {limit} files at a time" / "This inspection already has the maximum of {limit} photos and files" |
| Start from previous | 409 | "There is no earlier report for this property to start from" |
| Share | 409 | "This report version is already shared with the tenants" / "This inspection has no tenancy to share the report with" |
| Comments | 403 / 422 | "Comments are turned off for this inspection" (audited as denied) / "Enter a comment of up to 2,000 characters" |
| Follow-up | 409 | "This follow-up is already done" |
| Too many requests, replies or comments | 429 | the existing rate-limit problem, `Retry-After: 3600` |
| Evidence (8a, unchanged) | 422 / 409 / 410 | "Attach a photo (JPEG, PNG or WebP) or a PDF", "This photo could not be read. Try a different photo.", "Each file must be 10 MB or smaller", "We could not find the uploaded file. Upload it again.", "This file is still being checked. Try again in a minute.", "This file could not be accepted", "This file was removed under the retention policy" |

In-app titles (`centre.TITLES`): "An inspection of {address} has been requested ({reference})", "An inspection visit to {address} has been proposed ({reference})", "The proposed inspection visit to {address} has changed ({reference})", "The inspection of {address} has been cancelled ({reference})", "The tenant has replied about inspection {reference} at {address}", "Inspection {reference} at {address} did not go ahead", "A new inspection report for {address} is ready ({reference})", "An inspection report for {address} has been shared with you ({reference})", "New comment on inspection {reference} at {address}", "An inspection report for {address} has been acknowledged ({reference})". Purged targets show "This item is no longer available". Tenant proposal emails add "You can reply in the app to say whether this time suits you."

### Events and audit actions

`inspection.plan`, `inspection.request`, `inspection.schedule`, `inspection.reschedule`, `inspection.cancel`, `inspection.decline`, `inspection.missed`, `inspection.reply`, `inspection.comments_setting`, `inspection.draft_save`, `inspection.publish`, `inspection.share`, `inspection.acknowledge`, `inspection.comment`, `inspection.follow_up_done`, `inspection.purge` (counts), and the 8a `evidence.upload` and `evidence.download`. Notification types: `inspection.requested`, `inspection.proposed`, `inspection.rescheduled`, `inspection.cancelled`, `inspection.reply`, `inspection.missed`, `inspection.report_published`, `inspection.report_shared`, `inspection.comment`, `inspection.acknowledged`.

### Commands

`purge-applications` gains the family `inspections` (after `cases`); its output gains `inspections_purged` and `unused_inspection_files_purged`.

### Frontend routes and components

`/inspections` (`InspectionsList`, replacing the coming-soon page), `/inspections/new` (`InspectionNew`: schedule, past visit, `?request=` and the landlord request), `/inspections/:inspectionId` (`InspectionDetail` with `InspectionTimeline`, `CommentBox`, `FollowUpList`, `NoteDialog`), `/inspections/:inspectionId/report` (`ReportEditor` with `PhotoField`), `/inspections/:inspectionId/reports/:version` (`ReportView`). Cards: `HomeInspectionsCard`, `PropertyInspectionsCard`, `TenancyInspectionsCard`, `MyTenancyInspectionsCard`. Menus: "Inspections" with `permission: "inspections.view"`, added to the owner sidebar after "Agreements". Profile: "Email me about inspections".

### Infrastructure

None in 8b-1. Inspection photos live under `evidence/<agency>/inspection/<file>`, which the 8a GuardDuty plan scans and the 8a task role policies already cover.

## Repository file map (new and changed)

Backend, new: `app/inspections/__init__.py`, `models.py`, `resolver.py` (B-1), `plans.py`, `repository.py`, `schemas.py`, `service.py`, `router.py` (B-3), `content.py`, `reports.py` (B-4), `notify.py` (B-5), `retention.py` (B-6); `migrations/versions/0018_inspections.py` (B-1); tests `tests/integration/test_inspections_schema.py` (B-1), `test_inspections_api.py` (B-3), `test_inspection_reports_api.py` (B-4), `test_inspection_notifications_api.py` (B-5), `test_inspections_retention.py` (B-6).

Backend, changed: `app/cases/models.py`, `app/core/config.py`, `app/evidence/models.py`, `app/main.py`, `app/models_registry.py` (B-1); `app/cases/retention.py`, `app/core/evidence_images.py`, `app/evidence/files.py`, `app/evidence/router.py`, `app/evidence/schemas.py` (B-2); `app/cases/limits.py`, `app/main.py` (B-3); `app/notifications/centre.py`, `models.py`, `schemas.py` (B-5); `app/cli.py`, `app/people/erasure.py`, `app/people/repository.py` (B-6); tests `tests/factories.py`, `test_access_schema.py`, `test_auth_routes.py`, `test_cases_schema.py`, `test_reference_data.py` (B-1), `tests/image_factory.py`, `test_evidence_api.py`, `tests/unit/test_evidence_images.py`, `tests/unit/test_evidence_subjects.py` (B-2), `tests/isolation/test_isolation_matrix.py` (B-3, B-4), `test_notifications_api.py` (B-5), `test_marketplace_reports.py`, `test_retention.py` (B-6).

Generated (B-6): `frontend/openapi.json`, `frontend/src/api/schema.d.ts`, `public-site/src/api/schema.d.ts`.

Frontend, new in `src/pages/inspections/`: `labels.ts`, `queries.ts`, `InspectionsList.tsx`, `InspectionNew.tsx`, `inspections.test.tsx` (F-1); `NoteDialog.tsx`, `InspectionTimeline.tsx`, `CommentBox.tsx`, `FollowUps.tsx`, `InspectionDetail.tsx`, `inspection-detail.test.tsx` (F-2); `draft.ts`, `PhotoField.tsx`, `ReportEditor.tsx`, `report-editor.test.tsx` (F-3); `ReportView.tsx`, `InspectionCards.tsx`, `inspection-report.test.tsx` (F-4).

Frontend, changed: `src/layout/nav.ts`, `src/routes.tsx`, `src/pages/owner.test.tsx` (F-1); `src/routes.tsx` (F-2 to F-4); `src/pages/cases/EvidenceUploader.tsx`, `src/pages/cases/FileGallery.tsx` (F-3); `src/pages/Home.tsx`, `src/pages/notifications/labels.ts`, `src/pages/properties/PropertyDetail.tsx`, `src/pages/tenancies/TenancyDetail.tsx`, `src/pages/tenancies/MyTenancy.tsx` (F-4); `src/test/fixtures.ts` (B-6, F-1 to F-4), `src/test/handlers.ts` (F-1, F-2, F-4).

Docs: `docs/runbooks/dev-setup.md`, `docs/runbooks/local-dev.md` (R-1).

## Isolation matrix entries (B-3 and B-4)

The world gains, on the draft tenancy of the existing fixture, a routine inspection proposed for today with a shared report version 1 whose flagged observation has a follow-up (keys `inspection`, `follow_up` and `version`). `RECORD_ENDPOINTS` gain every record route of the API table with its permission (`{inspection}`, `{follow_up}` and `{version}` placeholders); `LIST_ENDPOINTS` gain `/api/v1/inspections` (filter `property_id`) and `/api/v1/inspection-follow-ups`; `POST /api/v1/inspections` is reachable with `inspections.request`; `SNAPSHOT_SQL` rows cover inspections with their updates, plans, drafts, versions and acknowledgements, and follow-ups, so a refused write is shown to change nothing; `/api/v1/inspections/summary`, `/due-properties` and `/last-message` are in `AGENCY_SCOPED_EXEMPT` (counts or text over what the caller can see). Route coverage fails if any new route is missing.

## How these plans were verified

Every task was built for real in a scratch clone (branch `plan-8b` from `b335c39`), in order, one commit per task: the tests were written first and run to a genuine failure, then the code was written until the task's tests and the full gate passed. The diff and new-file blocks in parts 01 to 04 were then generated from those commits (`git diff <parent> <commit> -- <path>`, and `git show <commit>:<path>` for new files), and replayed into a fresh clone of the repository at `b335c39` on a branch `inspections`: each step's blocks applied in order (diffs saved outside the repository and applied with `git apply`), each "Run them and see them fail" command run and its failure recorded, the regeneration command of B-6 run, and each task committed with the commit step's command. After every task the replay's tree hash was compared with the build's: all 11 matched. On the replayed branch every gate passed (backend 1,515 tests plus the deselected one, frontend 465, public site 24, infra 107), both builds succeeded, the regenerated client types showed no drift, and no file contains an em dash. The live browser run and anything in AWS were not run (see V-1).
