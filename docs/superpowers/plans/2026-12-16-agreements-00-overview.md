# Agreements (Sub-project 4) Implementation Plan - Overview

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every draft tenancy carries one agreement. The agency (or, in a self-managed workspace, the owner) uploads the agreement document it chose; where the landlord decides for the property in an agency, the landlord approves it first; the agency releases it to every tenant (and, if chosen, landlords and named other parties); each signer downloads it and uploads a signed copy; the agency reviews each copy (accept, or ask for a correction) and marks the executed copy, after which the tenancy can be activated. Every file is scanned for malware before anyone can download it, nothing is ever overwritten, each step is recorded, and the people concerned get an email and an "Action needed" card. Signed agreements outlive erasure until their retention ends, then a daily job deletes their files.

**Architecture:** Migration `0015` adds five agency-owned tables (`agreements`, `agreement_signers`, `agreement_files`, `agreement_events`, `notification_log`; row-level security, files and events immutable for the runtime role apart from guarded purge columns), the `cancelled` tenancy status and the permissions `agreements.view`, `agreements.manage`, `agreements.approve`, `agreements.sign` (ids 27 to 30), and backfills an agreement for every existing draft. Three core modules serve it: a private documents bucket (`DocumentStore`), GuardDuty's scan result tag (`Scanner`) and transactional email (`EmailSender`, log or Amazon SES). A new module `app/agreements/` serves 13 routes under `/api/v1`; every action locks property, tenancy and agreement, writes an event and an ids-only audit row, and sends its emails after the commit. Tenancies create the agreement with the draft, refuse activation until it is completed and cancel (rather than delete) a draft whose agreement has uploads. Erasure refuses a signer of an agreement in progress and otherwise keeps agreement records; the daily purge deletes expired agreement files through a new jobs task whose role alone may delete documents. The React app gains the agreement card on the tenancy page, the Agreements page (agency list, landlord list, tenant "Your agreement"), action-needed and summary cards on Home, and the erasure notice. CDK gains the documents bucket, the GuardDuty plan, the SES identity and the jobs task (synth and unit tests only).

**Tech Stack:** As the viewings plans (Python 3.12, uv, FastAPI, SQLAlchemy 2 async, asyncpg, Alembic, Pydantic v2, Redis, boto3; pytest, testcontainers, moto; React 18, Vite, TypeScript, TanStack Query, openapi-fetch, MSW, Vitest; AWS CDK v2 in Python). No new dependencies.

**Spec:** `docs/superpowers/specs/2026-12-13-agreements-design.md` (approved 2026-12-13, binding). Its section 12 questions are settled as its proposals (see "Owner decisions"). The spec predates later sub-projects; the plan-writer notes below record every place where what has landed since changes how it is built, each resolved in favour of the spec's intent. Blueprint sections 8, 8.1 and 8.2 (`property_management_platform_updated_agreement_workflow.pdf`) are the source of the statuses and the checklist. House style follows `docs/superpowers/plans/2026-12-16-viewings-00-overview.md`.

**Base:** branch `viewings` at `ab8446b` (sub-project 5b with its fix wave: migration 0014, `app/viewings`). Work on a new branch `agreements` created from it.

## Plans and order

| Part | Plan | Produces | Depends on |
|---|---|---|---|
| 01 | `2026-12-16-agreements-01-backend-data.md` | Migration 0015, models, permissions, factories; document storage, scanner, email sender and settings | - |
| 02 | `2026-12-16-agreements-02-backend-api.md` | The agreements API with the isolation matrix; tenancy integration; erasure and retention; regenerated client types | 01 |
| 03 | `2026-12-16-agreements-03-frontend.md` | Agreement card and dialogs; Agreements page, Your agreement, Home cards, navigation, erasure notice | 02 (the regenerated schema) |
| 04 | `2026-12-16-agreements-04-infra-runbook-verification.md` | Documents bucket, GuardDuty plan, SES identity, jobs task; runbook; final verification | 02 (I-1, settings names), 03 (R-1, V-1) |

Each task ends with working, tested software and its own commit. I-1 can run in parallel with part 03 once part 02 is committed.

### All tasks

| ID | Task | Part | Depends on |
|---|---|---|---|
| B-1 | Migration 0015, models, permissions and the cancelled tenancy status | 01 | - |
| B-2 | Document storage, malware scan results and transactional email | 01 | B-1 |
| B-3 | Agreements API: uploads, downloads, workflow, emails and the isolation matrix | 02 | B-2 |
| B-4 | Tenancy integration: every draft gets its agreement, activation waits for it | 02 | B-3 |
| B-5 | Erasure keeps signed agreements; the daily purge deletes expired agreement files; client types | 02 | B-4 |
| F-1 | Agreement card on the tenancy page | 03 | B-5 |
| F-2 | Your agreement, the Agreements list, action-needed cards and the erasure notice | 03 | F-1 |
| I-1 | Documents bucket, GuardDuty malware protection, SES identity and the jobs task | 04 | B-5 |
| R-1 | Runbook: agreements live run, GuardDuty and SES checks, jobs task and retention | 04 | F-2, I-1 |
| V-1 | Final verification | 04 | R-1 |

## Global Constraints

Every Foundation, sub-project 2, 3, landlord-own-properties, marketplace and viewings constraint still applies (`2026-12-11-foundation-00-overview.md`, `2026-12-12-properties-00-overview.md`, `2026-12-13-self-managing-00-overview.md`, `2026-12-15-landlord-own-properties.md`, `2026-12-16-marketplace-00-overview.md`, `2026-12-16-viewings-00-overview.md`). Every task implicitly includes the lines below.

- No em dashes in any file (use a hyphen or rephrase); UK English; no company names anywhere.
- Commits: Conventional Commits on branch `agreements`, each ending with exactly these two trailer lines (the commit steps pass them with `--trailer`):
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` and `Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24`. Never commit to `main`, never push, deploy, call AWS or run the live browser run.
- Run backend commands from `backend/`, frontend commands from `frontend/`, site commands from `public-site/`, infra commands from `infra/`. Node: `export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"` first in every shell that runs `npm` or `npx`.
- Integration tests use the testcontainers fixtures in `backend/tests/conftest.py` (Docker must be running) and are marked `pytestmark = pytest.mark.integration`. The test database is shared by the whole session and never truncated: tests make their own agencies, tenancies and users and assert on their own rows only.
- Backend gate for every backend task: `uv run ruff check . && uv run ruff format --check . && uv run mypy app` plus the task's tests. Frontend gate: `npm run lint && npm run typecheck` plus the task's tests. Infra gate: `uv run ruff check . && uv run ruff format --check . && uv run mypy pp_infra && uv run pytest -q`.
- The client types are regenerated once, in B-5, for every schema change of B-3 to B-5: `(cd backend && uv run python -m app.cli export-openapi --out ../frontend/openapi.json) && (cd frontend && npm run gen:api) && (cd public-site && npm run gen:api)`. Never edit `openapi.json` or `schema.d.ts` by hand. Between B-5 and F-1 the frontend type-check fails on its fixtures; F-1 fixes them.
- Names, email addresses, file names, reasons and free text never go into logs or audit metadata (ids, statuses and codes only). `notification_log` stores the recipient id, type and status, never an address, subject or body.
- Diff blocks are exact `git diff` output against the state left by the previous task: save one to a file under the repository's `tmp/` (git-ignored) and run `git apply <file>` from the repository root, or make the same edit by hand. New files are given in full (an empty block is an empty file: `backend/app/agreements/__init__.py`). Generated files (`frontend/openapi.json`, `frontend/src/api/schema.d.ts`, `public-site/src/api/schema.d.ts`) are produced by the commands in the steps.

## Owner decisions this plan implements

The spec's decision table (section 2) as approved, and its section 12 review decisions:

1. Unsigned and executed copies are PDF or DOCX; signed copies are PDF, JPEG or PNG; at most 20 MiB per file.
2. Retention as section 8: completed agreements kept until 6 years after the tenancy ends, cancelled ones 180 days after cancellation. Both are settings (`PP_AGREEMENT_RETENTION_YEARS`, `PP_CANCELLED_AGREEMENT_RETENTION_DAYS`) because they remain subject to legal advice before go-live.
3. DOCX is allowed for the unsigned agreement.
4. A landlord signature is offered at release (the landlords of the property are listed as optional signers), alongside named other parties.
5. Landlord approval is required when the property's approval authority is `landlord` and the workspace is an agency; never when the agency was delegated or in a self-managed workspace. It is fixed when the agreement is created.
6. E-signature, preferences, push and SMS stay out of scope (sub-projects 10 and 7); agreements on tenancies that were already active are not created.

## Plan-writer notes (spec refresh and ambiguities resolved)

1. **Numbering.** Migration `0015` (revision `"0015"`, down revision `"0014"`); permissions 27 (`agreements.view`), 28 (`agreements.manage`), 29 (`agreements.approve`), 30 (`agreements.sign`). Ids 21 to 23 are the operator's (0013) and 24 to 26 viewings (0014).
2. **Self-managed workspaces (owner role, 0011).** `owner_landlord` is granted `agreements.view`, `agreements.manage` and `agreements.sign` explicitly (0011 copied the admin's grants once and does not follow additions). In a workspace approval is never required (the creation rule reads `ctx.agency_kind`). The owner is a co-landlord of every property, so they can choose themselves as a landlord signer and upload their own copy (not "on behalf").
3. **Draft tenants are applicants, not tenants.** The tenant role is granted at activation, which now needs the completed agreement, so the people signing a draft usually hold only the `applicant` role (approval of their application creates the draft). `applicant` therefore holds `agreements.view` and `agreements.sign` as well as `tenant`, the resolver grants access by tenancy membership (`tenancy_tenants.user_id`), and applicants get an "Agreement" menu entry. Tenants without an account (invite rows) become signers without a user; staff upload on their behalf with a reason (spec section 2).
4. **Landlords managing their own properties (0012).** There is no `agreements.manage_own`: landlords never manage tenancies, so agreements stay with the agency (and the owner). Landlords hold `agreements.view`, `agreements.approve` and `agreements.sign`; a landlord who can approve can open the tenancy page from the property's Tenancies card (it was a plain row for non-managers).
5. **Two-factor removed.** There is no step-up before downloads or uploads; access is the session plus the permission and resolver checks, as for every other route.
6. **Marketplace (0013) and operators (role 7).** Agreements are agency records only: no public route, nothing in the public copy, and a platform operator (who has no membership) reaches no agreement route, which the matrix's no-membership and operator tests already enforce for every agency-scoped route. Activation still closes open listings, syncs the public copy and cancels viewings through `close_open_listings` and `cancel_open_viewings`; the agreement check runs before invites and before that cascade, so a refused activation changes nothing.
7. **Viewings (0014).** Cancelling a draft tenancy touches no listing or viewing. Approval of an application creates the draft (and so its agreement) through `create_draft_tenancy`, so its viewing cascade is unchanged.
8. **The cancelled tenancy status.** `tenancies.status` gains `cancelled` with `cancelled_at` and `cancelled_by`; the status trigger allows `draft` to `cancelled` only, and `tenancies_activation_fields` exempts it. Every existing check (archive refusal, occupancy, overlap, erasure's active tenancy) counts only `draft` or `active`, so a cancelled tenancy blocks nothing. A cancelled tenancy cannot be edited, activated or deleted. Downgrading 0015 deletes cancelled tenancies (they cannot be expressed before it).
9. **Existing drafts.** The migration creates an agreement for every draft that exists, with row-level security lifted for the copy (as 0004 did), so the RDS owner (not a superuser) sees the rows. Those drafts cannot be activated until their agreement is completed; tenancies already active are not affected (spec section 2). The runbook asks the operator to tell users.
10. **Signer sets.** The spec says a new unsigned version "resets every signer to awaiting". Signers are created at release, so a new version retires the current set (`removed_at`, kept as history with their files and events) and the next release creates a fresh set, all awaiting: the same outcome, with the history intact. `tenancy_tenant_id` is a plain column, not a foreign key, because a draft's tenant rows are replaced whenever its tenants are edited; once the agreement is out for signing (or completed) the tenants cannot change (409), so the signers always match.
11. **Cancelling while the tenancy is a draft** opens a fresh agreement at once (awaiting upload), otherwise the draft could never be activated. The cancelled agreement keeps its files and history.
12. **Delete or cancel the draft.** The spec cancels the draft "if the agreement has any uploaded file". The plan also cancels when the agreement has any event (an event without a file can only be a cancellation, whose record must stay). An untouched agreement is deleted with the draft; the runtime role has `DELETE` on `agreements` only, behind a trigger that refuses a row with files or events.
13. **Immutable files and events versus retention.** `agreement_files`: `INSERT` and `SELECT`, and `UPDATE` on `scan_status`, `purged_at`, `display_filename` and `on_behalf_reason` only, with a trigger that lets the scan result change once (from `pending`) and the other three change only at purge, and only to cleared values. `agreement_events`: `INSERT`, `SELECT` and `UPDATE (reason)` to `NULL` only. Nothing can be deleted by the runtime role.
14. **Email (no existing pattern).** A small `EmailSender` interface with a logging sender (local, and dev before SES is set up) and an SES v2 sender; CDK adds the domain identity with DKIM records. Actions collect notices inside their transaction and the route sends them after its commit, then logs each attempt (`sent`, `failed`, `skipped` for an erased or missing user) in `notification_log` in a transaction of its own. Recipients: approval needed, the landlords of the property; released, every signer with an account; signed copies received, the person who released it; correction requested, that signer; completed, every signer with an account and the landlords (once each). In-app "Action needed" cards come from the agreements list (`action_needed`).
15. **Storage follows the photo pattern.** Presigned POST into `incoming/<agency>/<agreement>/<upload id>` (no content-type condition: the real format is sniffed on confirm), then a confirm call; the upload id is bound in Redis for an hour to the caller, agreement, kind and signer, so another person's or a replayed upload is refused (422). The API copies the bytes to `agreements/<agency>/<agreement>/<file id>` (server ids only) and records the SHA-256. moto locally (second bucket `pp-local-documents`).
16. **Scanning.** GuardDuty Malware Protection for S3 tags each new object under `agreements/` with `GuardDutyMalwareScanStatus`; the app reads the tag when the agreement is viewed with a pending file and on download, so no event wiring is needed, and the card polls every few seconds while a file is pending. `NO_THREATS_FOUND` is clean, `THREATS_FOUND` infected, anything else failed (never served). A pending file blocks approval, release, acceptance and download. The tag name and values, the role policy, eu-west-2 availability and pricing could not be checked against AWS documentation here (no network); they are written from the plan and the runbook (14.1) makes checking them the operator's first step before deploying. The fake scanner (local and tests only, refused outside `PP_ENV=local`) marks every file clean except one containing the EICAR string.
17. **Only the retention job deletes documents.** The purge used to run on the API task definition. It now runs on a jobs task definition of its own (same image and settings) whose role alone has `s3:DeleteObject` on `agreements/*`; the API role can get and put but never delete. `retry-erasure-disable` still runs on the API task definition (its role may disable Cognito users).
18. **Erasure.** A person with a current signer record on an agreement still in progress cannot be erased (blocker `open_agreement`, "They are signing a tenancy agreement that is still in progress."). Otherwise erasure proceeds as before and changes nothing in the agreement tables or storage ("without changing any stored file"); the person page shows "A signed agreement must be kept until <date>" (the latest kept-until date of their closed, unpurged agreements, or "6 years after the tenancy ends" while the tenancy runs), and `person.erase` metadata gains `agreements_kept`.
19. **Retention dates.** Completed: 6 years after `tenancies.ended_on` (29 February becomes 28 February); only ended tenancies expire. Cancelled: 180 days after `agreements.cancelled_at`. The purge deletes every file of the agreement, then clears display names, on-behalf and correction reasons, other parties' names, event reasons and the cancel reason, sets `files_purged_at` and audits `agreement.purge`. A storage error skips that agreement until the next day.
20. **Columns and routes beyond the spec's tables.** `agreement_files.version_label` (the upload dialog asks for one), `agreements.released_by`, `cancelled_by`, `files_purged_at`, `agreement_signers.removed_at`, `created_at`, `updated_at`, the event `upload_executed`, and `GET /agreements/summary` (the agency dashboard counts); `GET /agreements` also takes `property_id` (for the isolation list test) and `include_closed`. `GET /tenancies/{id}/agreement` returns the open agreement, or the latest cancelled one when none is open.
21. **Who sees which file (section 5 as built).** Managers and landlords of the property see every file. A tenant sees the unsigned versions only while the agreement is released or completed, their own signed uploads, and the executed copy once completed. Before release a landlord may download the unsigned file only when their approval is required. After cancellation only managers may download. Signed copies show their uploader, and an on-behalf reason to managers and landlords only; a tenant sees events about their own signer record, their own actions, and the shared steps (upload, release, completion, cancellation).
22. **Workflow details the spec leaves open.** Signers may upload again while their copy is awaiting, received or needs correction (each upload is a new file); landlord and other-party copies may arrive at any time after release and are accepted like tenants' copies; a correction for a landlord or other party does not change the agreement's status. Completion needs every current signer accepted, during review or awaiting other signatures, and an executed copy that is either an uploaded executed file or an accepted signed copy. All tenant copies accepted with other signatures outstanding moves the agreement to `awaiting_other_signature`.
23. **Task split.** In B-1 the factory writes a draft's agreement, so `delete_draft` deletes that untouched agreement with the draft; B-3 replaces this with the final cancel-or-delete rule (the isolation world's agreement has files). The rest of the tenancy integration is B-4.

## Shared contracts

### Database (migration `0015_agreements.py`)

| Object | Definition |
|---|---|
| `tenancies` | `status` check gains `cancelled`; `cancelled_at`, `cancelled_by`; `tenancies_cancelled_fields`; `tenancies_activation_fields` exempts `cancelled`; trigger allows `draft` to `cancelled` |
| `agreements` | `id`, `agency_id`, `tenancy_id` (composite FK to `tenancies`), `status` (9 values, default `awaiting_agency_upload`), `title` (1 to 200), `document_type` (`tenancy_agreement`, `addendum`, `other`), `jurisdiction`, `signing_deadline`, `landlord_approval_required`, `landlord_approved_at/by`, `responsibility_confirmed_at/by`, `released_at/by`, `completed_at`, `executed_file_id`, `cancelled_at/by`, `cancel_reason` (<= 500), `files_purged_at`, `created_at`, `updated_at`; checks `agreements_approval_fields`, `_completed_fields`, `_cancel_fields`, `_uploaded_fields`, `_released_fields`; unique index `agreements_one_open_per_tenancy` (`status <> 'cancelled'`) |
| `agreement_signers` | `party` (`tenant`, `landlord`, `other`), `tenancy_tenant_id`, `user_id`, `label` (<= 120), `status` (`awaiting`, `received`, `accepted`, `correction_requested`), `current_file_id`, `correction_reason`, `accepted_at/by`, `removed_at`; checks `agreement_signers_party_fields`, `_status_fields` |
| `agreement_files` | `id` (set by the app), `kind`, `version_no` (unique per agreement and kind), `version_label`, `supersedes_file_id`, `signed_against_file_id`, `signer_id`, `uploaded_by`, `uploaded_on_behalf_of_signer_id`, `on_behalf_reason`, `object_key` (unique), `display_filename`, `content_type` (the four formats), `size_bytes` (1 to 20 MiB), `sha256`, `scan_status`, `purged_at`, `created_at`; trigger `agreement_files_guard` |
| `agreement_events` | `actor_user_id`, `action` (12 values), `file_id`, `signer_id`, `reason`, `created_at`; trigger `agreement_events_guard` |
| `notification_log` | `recipient_user_id`, `type`, `status` (`sent`, `failed`, `skipped`), `provider_message_id`, `created_at` |
| Security | RLS enabled and forced on all five, policy `agency_isolation`; grants: agreements `SELECT, INSERT, UPDATE, DELETE` (trigger `agreements_delete_guard`), signers `SELECT, INSERT, UPDATE`, files `SELECT, INSERT` + column `UPDATE`, events `SELECT, INSERT` + `UPDATE (reason)`, notification log `SELECT, INSERT` |
| Permissions | `agreements.view` (27): admin, staff, owner, landlord, tenant, applicant; `agreements.manage` (28): admin, staff, owner; `agreements.approve` (29): landlord; `agreements.sign` (30): landlord, owner, tenant, applicant |

### Backend modules

| Module | Contract |
|---|---|
| `app/core/documents.py` | `DocumentStore`, `S3DocumentStore`, `attachment_header`, `get_documents` |
| `app/core/scanning.py` | `Scanner`, `GuardDutyTagScanner`, `FakeScanner`, `SCAN_TAG`, `EICAR`, `build_scanner` |
| `app/core/email.py` | `Email`, `EmailSender`, `LoggingEmailSender`, `SesEmailSender`, `build_email_sender` |
| `app/agreements/models.py` | ORM and constants |
| `app/agreements/files.py` | keys, `sniff`, `display_filename`, `ALLOWED_TYPES`, `MAX_FILE_BYTES` |
| `app/agreements/repository.py` | rows and queries (all under the agency scope) |
| `app/agreements/resolver.py` | `AgreementResolver`, registered as `"agreement"` |
| `app/agreements/service.py` | access rules (`View`), read side, list and summary, `create_for_tenancy` |
| `app/agreements/uploads.py` | `presign`, `confirm`, `refresh_scans`, `download` |
| `app/agreements/workflow.py` | `approve`, `release`, `start_review`, `accept`, `request_correction`, `complete`, `cancel`, `close_agreement` |
| `app/agreements/notifications.py` | `Notice`, recipients, `compose`, `deliver` |
| `app/agreements/retention.py` | `kept_until`, `purge_agreements` |
| `app/agreements/router.py` | the 13 routes below |

### Settings (env prefix `PP_`)

`documents_bucket` (empty: document routes answer 503), `document_scanner` (`guardduty`, or `fake` locally), `agreement_retention_years = 6`, `cancelled_agreement_retention_days = 180`, `email_sender` (`log` or `ses`), `email_from` (required with `ses`).

### API (`/api/v1`)

| Route | Access | Body | Response |
|---|---|---|---|
| `GET /tenancies/{tenancy_id}/agreement` | `agreements.view` + resolver | | `AgreementOut` (records pending scan results) |
| `GET /agreements?property_id=&status=&include_closed=&cursor=&limit=` | `agreements.view` + resolver | | `Page[AgreementListItem]` (oldest change first) |
| `GET /agreements/summary` | `agreements.manage` | | `AgreementSummaryOut` |
| `GET /agreements/{agreement_id}` | `agreements.view` + resolver | | `AgreementOut` |
| `GET /agreements/{agreement_id}/events` | `agreements.view` + resolver | | `list[AgreementEventOut]` |
| `POST /agreements/{agreement_id}/files/presign` | `agreements.manage` or `agreements.sign` | `{kind, signer_id?}` | `{upload_id, upload {url, fields}, max_bytes}` |
| `POST /agreements/{agreement_id}/files` | `agreements.manage` or `agreements.sign` | `{upload_id, kind, filename, signer_id?, on_behalf_reason?, title?, document_type?, jurisdiction?, version_label?, signing_deadline?, responsibility_confirmed}` | 201 `AgreementOut` |
| `GET /agreements/{agreement_id}/files/{file_id}/download` | `agreements.view` + section 5 | | `{url, expires_in: 300}` |
| `POST /agreements/{agreement_id}/approve` | `agreements.approve`, landlord of the property | | `AgreementOut` |
| `POST /agreements/{agreement_id}/release` | `agreements.manage` | `{landlord_user_ids: [], other_parties: []}` (at most 5 parties) | `AgreementOut` |
| `POST /agreements/{agreement_id}/review` | `agreements.manage` | | `AgreementOut` |
| `POST /agreements/{agreement_id}/signers/{signer_id}/accept` | `agreements.manage` | | `AgreementOut` |
| `POST /agreements/{agreement_id}/signers/{signer_id}/correction` | `agreements.manage` | `{reason}` (1 to 500) | `AgreementOut` |
| `POST /agreements/{agreement_id}/complete` | `agreements.manage` | `{executed_file_id}` | `AgreementOut` |
| `POST /agreements/{agreement_id}/cancel` | `agreements.manage` | `{reason}` (1 to 500) | `AgreementOut` |

`AgreementOut`: `id, tenancy_id, property_id, property_address, tenancy_status, status, title, document_type, jurisdiction, signing_deadline, landlord_approval_required, landlord_approved_at, waiting_for_landlord, released_at, completed_at, executed_file_id, cancelled_at, cancel_reason (full viewers only), files_purged, created_at, signers[], files[], can_upload_unsigned, can_approve, can_release, can_start_review, can_complete, can_cancel, landlord_choices[] (managers only)`. `AgreementSignerOut`: `id, party, name, has_account, is_me, status, correction_reason, current_file_id, accepted_at, can_upload, can_accept, can_request_correction`. `AgreementFileOut`: `id, kind, version_no, version_label, display_filename, content_type, size_bytes, scan_status, created_at, uploaded_by_name, signer_id, on_behalf, on_behalf_reason, signed_against_file_id, is_current, purged, can_download`. `AgreementListItem`: `id, tenancy_id, property_id, property_address, status, title, signing_deadline, waiting_for_landlord, action_needed, updated_at`. `AgreementSummaryOut`: `awaiting_upload, awaiting_approval, ready_to_release, awaiting_signature, ready_for_review, under_review, awaiting_other_signature`. `TenancyOut` gains `agreement_status, cancelled_at`; `TenancyListItem` gains `agreement_status`; `PersonOut` gains `erase_notice`.

### Messages, verbatim

| Case | Status | Text |
|---|---|---|
| Wrong format, unsigned or executed (`upload_id`) | 422 | `Upload the agreement as a PDF or Word (DOCX) file` |
| Wrong format, signed (`upload_id`) | 422 | `Upload the signed copy as a PDF, JPEG or PNG file` |
| Too large (`upload_id`) | 422 | `The file must be 20 MB or smaller` |
| Missing, unbound, replayed or someone else's upload (`upload_id`) | 422 | `We could not find the uploaded file. Upload it again.` |
| Responsibility not ticked (`responsibility_confirmed`) | 422 | `Confirm that you are responsible for choosing a suitable agreement` |
| On-behalf upload without a reason (`on_behalf_reason`) | 422 | `Say why you are uploading this on the signer's behalf` |
| Infected or failed file, on download or accept | 409 | `This file could not be accepted` |
| Pending file, on download | 409 | `This file is still being checked. Try again in a minute.` |
| Purged file, on download | 409 | `This file was removed under the retention policy` |
| Release before approval | 409 | `The landlord must approve this agreement before it is released` |
| Approval when not waiting | 409 | `This agreement is not waiting for your approval` |
| Completion before every copy is accepted | 409 | `Accept every signed copy before completing the agreement` |
| Tenant or landlord uploading an unsigned or executed file | 403 | `Only the agency can upload this kind of file` (audited `agreement.upload`, denied) |
| Activation before completion | 409 | `The tenancy agreement must be completed before the tenancy can start` |
| Changing the tenants once out for signing | 409 | `The tenants cannot change once the agreement has been sent for signing. Upload a new version of the agreement, or cancel a completed one, first.` |
| Editing a cancelled draft | 409 | `This draft tenancy was cancelled and cannot be changed` |
| Cancel reason written by `delete_draft` | | `The draft tenancy was cancelled` |
| Erasure blocker | 409 | `This person's data can't be erased: they are signing a tenancy agreement that is still in progress` |
| Erasure notice | | `A signed agreement must be kept until <d Month yyyy>` or `... until 6 years after the tenancy ends` |
| App status labels (staff) | | the blueprint's: `Awaiting agency upload`, `Agency draft uploaded` (or `Waiting for landlord approval`), `Awaiting tenant signature`, `Signed document received`, `Under agency review`, `Correction requested`, `Awaiting other signature`, `Completed`, `Cancelled` |
| App status labels (tenant) | | `Being prepared`, `Ready to sign`, `Received`, `Under review`, `Correction needed`, `Waiting for other signatures` |
| App toasts | | `Agreement uploaded`, `New version uploaded`, `Agreement approved`, `Agreement sent for signature`, `Signed copy uploaded`, `Review started`, `Signed copy accepted`, `Correction requested`, `Agreement completed`, `Agreement cancelled`, `Draft tenancy cancelled` |
| Activation hint | | `The tenancy agreement must be completed before the tenancy can start.` |

### Events and audit actions

Events (`agreement_events.action`): `upload_unsigned`, `landlord_approve`, `release`, `download`, `upload_signed`, `start_review`, `accept`, `request_correction`, `upload_other_signature`, `upload_executed`, `complete`, `cancel`. Audit actions (target type `agreement`, ids and statuses only): `agreement.create`, `agreement.upload_unsigned`, `agreement.upload_signed`, `agreement.upload_other_signature`, `agreement.upload_executed`, `agreement.upload` (denied), `agreement.landlord_approve`, `agreement.release`, `agreement.download`, `agreement.start_review`, `agreement.status`, `agreement.accept`, `agreement.request_correction`, `agreement.complete`, `agreement.cancel`, `agreement.purge`; `tenancy.cancel`; `person.erase` metadata gains `agreements_kept`. Email types: `agreement.approval_needed`, `agreement.released`, `agreement.signed_received`, `agreement.correction_requested`, `agreement.completed`.

### Commands

`purge-applications` output: `{"purged", "viewings_purged", "agreements_purged", "report_ip_hashes_cleared", "reports_deleted"}`; the agreement pass runs only when `PP_DOCUMENTS_BUCKET` is set.

### Frontend routes and components

`/tenancies/:tenancyId` gains `AgreementCard` (`agreements.view`, hidden for a tenancy without an agreement); `/agreements` (`AgreementsPage`: agency list with `AgreementSummaryCard` and a status filter, landlord list, tenant and applicant `YourAgreement` sections); `/tenancy` (My tenancy) shows `YourAgreement`; Home shows `ActionNeededCard` and, with `agreements.manage`, `AgreementSummaryCard`; the person page explains `open_agreement` and shows `erase_notice`. Navigation: owners get "Agreements", applicants "Agreement"; the agency, landlord and tenant entries for `/agreements` already existed (no longer "Coming soon").

### Infrastructure

`PpData`: bucket `Documents` (output `DocumentsBucketName`), role `MalwareScanRole`, `AWS::GuardDuty::MalwareProtectionPlan` on prefix `agreements/` with tagging. `PpApp`: `AWS::SES::EmailIdentity` for the domain, API settings `PP_DOCUMENTS_BUCKET`, `PP_DOCUMENT_SCANNER=guardduty`, `PP_EMAIL_SENDER=ses`, `PP_EMAIL_FROM=no-reply@<domain>`, API role statements `DocumentObjects`, `DocumentScanResult`, `SendEmail`, task definition `<prefix>-jobs` (role statement `PurgeAgreementDocuments`) run by the purge schedule, output `JobsTaskFamily`. `PpWeb`: `connect-src` adds the documents bucket. `PpMonitoring`: the failure message points at stream `jobs/jobs/`.

## Repository file map (new and changed)

| File | Task | Responsibility |
|---|---|---|
| `backend/migrations/versions/0015_agreements.py` | B-1 | All schema of sub-project 4 |
| `backend/app/agreements/{__init__,models}.py`, `backend/app/models_registry.py`, `backend/app/tenancies/models.py` | B-1 | Models |
| `backend/app/core/{config,documents,scanning,email}.py`, `backend/app/main.py` | B-2, B-3 | Storage, scanning, email, wiring |
| `backend/app/agreements/{files,repository,resolver,schemas,service,uploads,workflow,notifications,router}.py` | B-3 | The agreements module |
| `backend/app/tenancies/{service,repository,schemas}.py`, `backend/app/properties/schemas.py` | B-1, B-3, B-4 | Tenancy integration |
| `backend/app/agreements/retention.py`, `backend/app/people/{erasure,repository,schemas,service,router}.py`, `backend/app/cli.py` | B-5 | Erasure and retention |
| `backend/tests/...`, `docker-compose*.yml`, `backend/.env*.example` | B-1 to B-5 | Tests, fakes, factories, local settings |
| `frontend/openapi.json`, `frontend/src/api/schema.d.ts`, `public-site/src/api/schema.d.ts` | B-5 | Regenerated |
| `frontend/src/pages/agreements/*`, `frontend/src/pages/tenancies/*`, `frontend/src/pages/listings/upload*.ts`, `frontend/src/ui/StatusBadge.tsx`, `frontend/src/test/*` | F-1 | Card and dialogs |
| `frontend/src/{routes.tsx,layout/nav.ts}`, `frontend/src/pages/{Home,people/PersonPage,tenancies/MyTenancy}.tsx` | F-2 | Pages and wiring |
| `infra/{app.py,pp_infra/*,tests/*}` | I-1 | Infrastructure |
| `docs/runbooks/{local-dev,dev-setup}.md` | R-1 | Runbooks |

## Isolation matrix entries (B-3)

Every new route is classified in `backend/tests/isolation/test_isolation_matrix.py`: the 12 record routes above (all but the list and the summary) join `RECORD_ENDPOINTS` with their permission, the world gains an agreement under review (`agreement`, `agreement_file`, `signer`), `ALSO_ACCEPTS` adds `agreements.sign` for the two upload routes, `GET /agreements` joins `LIST_ENDPOINTS` (filter `property_id`), `GET /agreements/summary` joins `AGENCY_SCOPED_EXEMPT`, the snapshot covers the agreement, its files, events, signer and the tenancy's agreement count, and the same-agency resolver tests cover landlords and tenants reading their own agreement, never another's, and a tenant uploading only to their own signer record.

## How these plans were verified

Every task's code was written and committed, in order, in a throwaway clone of this repository under `/Users/satishvanga/Desktop/Dev/tmp/` (branch `agreements` from `ab8446b`, deleted afterwards); every diff and file in the part plans was generated from those commits, and the full backend suite passed at B-1, B-3, B-4 and B-5. A second fresh clone then had every block of the four part plans applied in order (new files written, diffs applied with `git apply`, the client types regenerated at B-5, one commit per task): its final tree was identical to the verified tree (same git tree hash). Results of the V-1 gates in that clone:

- Backend: ruff, format and mypy clean; 1094 tests, total coverage 97.21%. The only failure was the known flaky `test_rotated_token_is_saved_even_if_the_request_is_cancelled`, which passed when re-run alone.
- OpenAPI export and both clients' types regenerate with no drift.
- Frontend: lint, type-check, 346 tests (40 files) and build.
- Public site: lint, type-check, 24 tests and `next build`.
- Infra: ruff, format, mypy and 107 tests including the whole-app synth.
- No em dash in any changed file; 9 commits, each with both trailers.

Not verified (by design): the live browser run in the runbook, anything in AWS (GuardDuty, SES, the deployed jobs task), and `docker compose up` of the full stack. The "see them fail" expectations describe the failure the missing code causes; they were reasoned from the code rather than each re-run.
