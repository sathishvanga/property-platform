# Messages and Notifications (Sub-project 7a) Implementation Plan - Overview

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Tenants and landlords talk to the people who manage their tenancy or property inside the platform, and everyone sees what happened. A tenancy conversation is between the tenants of one tenancy and its managing side; a property conversation is between the landlords of one property and its managing side. Messages are immutable, can carry up to five scanned PDF, JPEG or PNG files, and show unread counts. Every notification creates an in-app entry (a bell in the header and a notification centre); email goes out according to each person's preferences, with message emails that never contain the message text and only when a conversation turns from read to unread. Every email attempt has a delivery status that the recipient, and for messages the managing side, can see. The agreement emails of sub-project 4 move onto the same service. Erasure and the daily retention purge cover the new data.

**Architecture:** Migration `0016` adds five agency-owned tables (`conversations`, `messages`, `message_attachments`, `conversation_reads`, `notifications`; row-level security, composite foreign keys, column grants and two guard triggers so messages can only be blanked and attachment scan results are final), the per-person `notification_preferences` table, extends `notification_log` (link to the in-app entry, `channel`, status `suppressed`) and adds the permissions `messages.use` and `messages.manage` (ids 31 and 32). A new module `app/notifications/` holds the shared service (`notify` in the action's transaction, `deliver` after the commit, a compose registry, the preference check), the notification centre and seven routes. A new module `app/messages/` serves ten routes under `/api/v1/conversations` with the `conversation` resolver, attachments through the documents bucket of sub-project 4 under `messages/`, message notifications with the email throttle and per-message delivery lines, and the retention purge. The React app gains the header bell, `/notifications`, notification settings and recent emails on the profile, `/messages` and `/messages/:conversationId`, Messages cards on the tenancy, property and My tenancy pages, and menu badges. CDK widens GuardDuty and the task roles to `messages/` (synth and unit tests only).

**Tech Stack:** As the agreements plans (Python 3.12, uv, FastAPI, SQLAlchemy 2 async, asyncpg, Alembic, Pydantic v2, Redis, boto3; pytest, testcontainers, moto; React 18, Vite, TypeScript, TanStack Query, openapi-fetch, MSW, Vitest; AWS CDK v2 in Python). No new dependencies.

**Spec:** `docs/superpowers/specs/2026-12-17-messages-notifications-design.md` (binding; the draft accepted with its decisions D1 to D17 as recommended). Its section 12 open questions stay unbuilt, with their recommended answers (see "Owner decisions"). House style follows `docs/superpowers/plans/2026-12-16-agreements-00-overview.md`.

**Base:** branch `agreements` at `a003db7` (sub-project 4 complete: migration 0015, `app/agreements`, the agreements frontend, the merged agreements infrastructure, runbook section 14 and the final fix wave). Work on a new branch `messages` created from it.

## Plans and order

| Part | Plan | Produces | Depends on |
|---|---|---|---|
| 01 | `2026-12-17-messages-01-backend-foundation.md` | Migration 0016, models, permissions, settings, factories; the shared notification service, notification centre, preferences and delivery status; agreement notices on the service | - |
| 02 | `2026-12-17-messages-02-backend-messages.md` | Conversations API with the isolation matrix; attachments; message notifications and delivery lines; erasure and retention; regenerated client types | 01 |
| 03 | `2026-12-17-messages-03-frontend.md` | Bell, notification centre and settings; messages list, thread, composer and new conversation dialog; record cards, badges and the owner menu entry | 02 (the regenerated schema) |
| 04 | `2026-12-17-messages-04-infra-runbook-verification.md` | GuardDuty and task roles for `messages/`; runbook; final verification | 02 (I-1), 03 (R-1, V-1) |

Each task ends with working, tested software and its own commit. I-1 can run in parallel with part 03 once part 02 is committed.

### All tasks

| ID | Task | Part | Depends on |
|---|---|---|---|
| B-1 | Migration 0016, models, message permissions and settings | 01 | - |
| B-2 | Shared notification service, notification centre, preferences and delivery status | 01 | B-1 |
| B-3 | Conversations API with access rules, closed states, rate limit and the isolation matrix | 02 | B-2 |
| B-4 | Attachments: presigned upload, sniffing, scanning, linking on send and downloads | 02 | B-3 |
| B-5 | Message notifications, the email throttle, the staff email rule and per-message delivery lines | 02 | B-4 |
| B-6 | Erasure and retention for messages, attachments and notifications; regenerate the client types | 02 | B-5 |
| F-1 | Notification bell, notification centre and notification settings on the profile | 03 | B-6 |
| F-2 | Messages list, conversation thread with attachments and delivery lines, new conversation dialog | 03 | F-1 |
| F-3 | Messages cards on tenancy, property and My tenancy; menu badges; the owner Messages entry | 03 | F-2 |
| I-1 | GuardDuty scans message attachments; API and jobs roles reach `messages/` | 04 | B-4 |
| R-1 | Runbook: messages live run, settings, retention and erasure | 04 | F-3, I-1 |
| V-1 | Final verification | 04 | R-1 |

The spec's delivery order (section 14) has nine tasks; this plan keeps its first eight and splits its ninth into F-3, R-1 and V-1, and adds I-1 because attachments under `messages/` need the GuardDuty plan and role statements widened.

## Global Constraints

Every Foundation, sub-project 2, 3, landlord-own-properties, marketplace, viewings and agreements constraint still applies (`2026-12-11-foundation-00-overview.md`, `2026-12-12-properties-00-overview.md`, `2026-12-13-self-managing-00-overview.md`, `2026-12-15-landlord-own-properties.md`, `2026-12-16-marketplace-00-overview.md`, `2026-12-16-viewings-00-overview.md`, `2026-12-16-agreements-00-overview.md`). Every task implicitly includes the lines below.

- No em dashes in any file (use a hyphen or rephrase); UK English; no company names anywhere.
- Commits: Conventional Commits on branch `messages`, each ending with exactly these two trailer lines (the commit steps pass them with `--trailer`):
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` and `Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24`. Never commit to `main`, never push, deploy, call AWS or run the live browser run.
- Run backend commands from `backend/`, frontend commands from `frontend/`, site commands from `public-site/`, infra commands from `infra/`. Node: `export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"` first in every shell that runs `npm` or `npx`.
- Integration tests use the testcontainers fixtures in `backend/tests/conftest.py` (Docker must be running) and are marked `pytestmark = pytest.mark.integration`. The test database is shared by the whole session and never truncated: tests make their own agencies, tenancies and users and assert on their own rows only.
- Backend gate for every backend task: `uv run ruff check . && uv run ruff format --check . && uv run mypy app` plus the full suite (`uv run pytest -q --deselect tests/integration/test_deps.py::test_rotated_token_is_saved_even_if_the_request_is_cancelled`; the deselected test is known to be flaky and is run with the rest in V-1). Frontend gate: `npm run lint && npm run typecheck && npm test`. Infra gate: `uv run ruff check . && uv run ruff format --check . && uv run mypy pp_infra && uv run pytest -q`.
- The client types are regenerated once, in B-6, for every schema change of B-2 to B-6: `(cd backend && uv run python -m app.cli export-openapi --out ../frontend/openapi.json) && (cd frontend && npm run gen:api) && (cd public-site && npm run gen:api)`. Never edit `openapi.json` or `schema.d.ts` by hand.
- Names, email addresses, subjects, message bodies, file names and free text never go into logs, audit metadata or `notifications` rows (ids, types, statuses, counts and codes only). `notification_log` stores the recipient id, type, channel and status, never an address, subject or body.
- Diff blocks are exact `git diff` output against the state left by the previous task: save one to a file under the repository's `tmp/` (git-ignored) and run `git apply <file>` from the repository root, or make the same edit by hand. New files are given in full (an empty block is an empty file: `backend/app/messages/__init__.py`, `backend/app/notifications/__init__.py`). Generated files (`frontend/openapi.json`, `frontend/src/api/schema.d.ts`, `public-site/src/api/schema.d.ts`) are produced by the commands in the steps.

## Owner decisions this plan implements

The spec's decision table (section 3, D1 to D17) as recommended, and its section 12 open questions left unbuilt with their recommended answers:

1. No shared landlord and tenant conversations on agency properties, and landlords never read tenant and agency conversations (12.1): the two kinds stay separate; the agency relays.
2. No pre-tenancy applicant messaging (12.2): applicants named on a draft tenancy may read and reply in that tenancy's conversations but cannot start one, and get no Messages menu entry; there is no listing or viewing conversation.
3. No push and no SMS in 7a (D16, 12.3, 12.4): the `channel` column allows only `email`; the preference table holds `email_enabled` only.
4. Retention as spec 10.3 (12.5): 6 years after the tenancy ends, 180 days after cancellation, 6 years after the last message for property conversations, 12 months for in-app entries and delivery rows; all settings because they remain subject to legal advice. An erased person's messages stay until retention ends.
5. No editing or deleting messages (12.6, D5).
6. Agreement emails can be switched off (12.7); the in-app entry and the "Action needed" card remain.
7. Message emails carry the subject, never the text (12.8).
8. Tenancy conversations close when the tenancy ends (12.9).
9. No shared agency notification address (12.10): agency staff are emailed only about conversations they started or wrote in.
10. Every agency staff member holds `messages.manage` (12.11).
11. The bell and the centre show the current workspace only (12.12).
12. Limits as proposed (12.14): 5 files of 10 MB, PDF, JPEG or PNG; 5,000 characters; 60 messages per person per hour. No quiet hours, digests or reminders (12.15).

## Plan-writer notes (spec refresh and ambiguities resolved)

1. **Numbering.** Migration `0016` (revision `"0016"`, down revision `"0015"`); permissions 31 (`messages.use`) and 32 (`messages.manage`). `messages.use`: agency admin, agency staff, owner landlord, landlord, tenant, applicant; `messages.manage`: agency admin, agency staff, owner landlord (granted explicitly, because 0011 copied the admin's grants once).
2. **Agreement notices on the shared service (D15).** `app/agreements/notifications.py` keeps `Notice`, the recipient helpers and the email wording; `notify_notices` turns notices into in-app entries and email jobs, and `compose_email` is registered for the five agreement types. The person who acted is now never notified about their own action (the shared `notify` drops the actor), which also applies to agreement notices; owners acting in their own workspace therefore no longer email themselves. The shared `deliver` keeps the fix-wave behaviour of agreements `deliver`: each email's `notification_log` row is written and committed straight after its send, in its own short transaction with its own rollback, so one failed insert never loses the records of emails already sent.
3. **`NotificationLog` moves** from `app/agreements/models.py` to `app/notifications/models.py` (the agreements module re-imports it), and gains `notification_id` and `channel`.
4. **Notification routes are own-rows routes.** They use the ordinary signed-in context (no permission), read only the caller's rows in the active workspace, and join `AGENCY_SCOPED_EXEMPT` in the isolation matrix with a dedicated test that one person never sees another's entries, preferences or deliveries. Preferences are per person and global (D10), so `notification_preferences` has no `agency_id` and no row-level security. An unknown notification id is 404 "notification not found".
5. **Attachment flow.** Presign needs the conversation id, so files are attached in the thread, not in the create call: `POST /conversations` has no `attachment_ids` (the spec lists it as optional; the dialog sends text only and the first reply can carry files). Uploads go to `incoming/<agency>/<conversation>/<id>` (the existing one-day expiry), bound in Redis to the uploader and conversation; confirm reads at most 10 MB, sniffs and hashes the bytes and writes those same bytes with `DocumentStore.put` to `messages/<agency>/<conversation>/<id>` (never a copy of the incoming object: the presigned POST can be reused until it expires, so the incoming object could be swapped after the check; agreements confirm does the same since the fix wave) and creates the row there (so `message_attachments` never holds an unconfirmed file). Confirming an unknown or already consumed upload is 422 "We could not find the uploaded file. Upload it again.". Purged files answer 410 "This file was removed under the retention policy", like infected and failed ones (410 "This file could not be accepted"); the problem title for these is "This file is not available". Threads re-read pending scan results when the document store is configured, as agreements do.
6. **Who is emailed about a message (9.2, D13).** Every other participant gets the in-app entry. Email goes to a recipient only when the conversation turns from read to unread for them (no earlier unread message from someone else), and on an agency's managing side only to staff who started the conversation or wrote in it; in a self-managed workspace the owners are always eligible. Recipients are tenants of the tenancy or landlords of the property with an active membership holding `messages.use`, plus managing members with `messages.manage`; erased people are skipped.
7. **Role labels.** "Agent" (agency) or "Owner" (self-managed workspace) for anyone who holds or held a managing role in the workspace, otherwise "Tenant" in tenancy conversations and "Landlord" in property ones. The participants line reads "Tenants of this tenancy and the agency" (or "the owner"), "Landlords of this property and the agency".
8. **Closed reasons.** Ended and cancelled tenancies both read "This conversation is closed because the tenancy has ended"; archived properties "This conversation is closed because the property is archived". Presign, confirm and send all check the closed state under a share lock.
9. **Frontend audiences.** Applicants have no New conversation button and no Messages menu entry (they reach their draft's conversations from links and notifications). Landlords see no Messages card on tenancy pages. The managing side sees delivery lines; others never do.
10. **Delivery lines (D11).** The lines of one message are the `message.received` entries created with it (same `created_at`, the message's transaction time) joined to their log rows; an entry without a log row reads `in_app_only` ("in the app only"), which is how the throttle and the staff rule show.
11. **Infrastructure.** I-1 extends the agreements infrastructure in the base: `SCANNED_PREFIXES` (`agreements/`, `messages/`) drives the GuardDuty protected prefixes, the scan role's read and tag statements, the API role's object and tag statements and the jobs role's delete statement. The scan role's trust keeps its `aws:SourceAccount` condition and its description is unchanged.
12. **Runbook.** R-1 adds section 15 after section 14 (agreements) of `dev-setup.md`, in the same shape: a pre-deploy `npx cdk diff` from `infra/` (in-place changes only; whether a change of protected prefixes replaces the GuardDuty plan is not confirmed here, so the runbook says to check the CloudFormation documentation and what to do if it does), the stack order of 10.0 and the scan-result checks of 14.2. "Trying messages locally" follows "Trying agreements locally" in `local-dev.md`.
13. **Retention details.** A cancelled tenancy's conversations use `PP_CANCELLED_AGREEMENT_RETENTION_DAYS` (180), as cancelled agreements do. Since the agreements fix wave a completed agreement on a cancelled tenancy is kept 6 years after the tenancy's `cancelled_at`; conversations keep the spec's rule (10.3: 180 days after cancellation, whatever the agreement's state), so a cancelled tenancy's messages can go long before its completed agreement. Property conversations expire 6 years after `last_message_at` whether or not the property is archived. Without a documents bucket (local runs with no bucket, tests) the purge skips conversations that have attachments rather than blank rows whose objects it cannot delete. Each purged conversation is audited as `conversation.purge` with counts; the notification clean-up as `notifications.purge` per workspace with counts.
14. **Erasure details.** `erase_notice` joins the agreement and message notices with ". ". Erasure deletes the person's notifications and read states in the current workspace (row-level security) and their preferences everywhere (they are per person). `person.erase` metadata gains `notifications_deleted` and `messages_kept`.
15. **Rate limits.** The per-person limit (`rl:message-user:<user>:<hour>`, counted after the commit, 429 with `Retry-After: 3600`) covers create and send; both also carry a per-IP limit (`message-send` bucket, reusing `PP_RATE_LIMIT_AUTH_PER_MINUTE`).
16. **Frontend fixtures and the agreements frontend.** F-1 adds the `messages.*` permissions to the role fixtures (alongside the agreements ones) and the notification handlers to the default MSW handlers (alongside the agreements ones). F-2 adds the message fixtures after the agreement fixtures. F-3 puts Messages after Agreements in the owner menu. Opening an agreement notification as a tenant lands on "Your agreement".
17. **Message text limits.** Subjects are trimmed and 1 to 120 characters, given only when a conversation is created; bodies are trimmed, 1 to 5,000 characters. The audit rows (`conversation.create`, `message.send`, `message.attachment_upload`, `message.attachment_download`) carry ids, kinds, counts and content types only.

## Shared contracts

### Database (migration `0016_messages_notifications.py`)

- `conversations` (`id`, `agency_id`, `kind` `tenancy` or `property`, `property_id`, `tenancy_id` (set exactly for tenancy kind), `subject` (1 to 120, blank only once purged), `created_by`, `last_message_at`, `purged_at`, timestamps). Composite foreign keys to properties and tenancies of the same agency. Runtime role: `SELECT`, `INSERT`, `UPDATE (last_message_at, updated_at, subject, purged_at)`; no `DELETE`.
- `messages` (`id`, `agency_id`, `conversation_id`, `sender_user_id`, `body` (1 to 5,000, or empty once blanked), `blanked_at`, `created_at`). `messages_guard` refuses every update except blanking. Runtime role: `SELECT`, `INSERT`, `UPDATE (body, blanked_at)`; no `DELETE`.
- `message_attachments` (`id`, `agency_id`, `conversation_id`, `message_id` (set once), `uploaded_by`, `object_key`, `display_filename` (blanked only at purge), `content_type` PDF, JPEG or PNG, `size_bytes` 1 to 10485760, `sha256`, `scan_status` `pending`, `clean`, `infected`, `failed` (final once not pending), `purged_at`, `created_at`). `message_attachments_guard` enforces those rules.
- `conversation_reads` (`agency_id`, `conversation_id`, `user_id`, `last_read_at`); `notifications` (`id`, `agency_id`, `recipient_user_id`, `type`, `category` `agreements` or `messages`, `target_type` `agreement` or `conversation`, `target_id`, `read_at`, `created_at`; runtime role may update `read_at` only and delete).
- `notification_preferences` (`user_id`, `category`, `email_enabled`; per person, no row-level security).
- `notification_log` gains `notification_id` (on delete set null), `channel` (`email`), status `suppressed`, and three indexes; the runtime role may delete (retention and erasure).
- Row-level security (`agency_isolation`, enabled and forced) on the five agency-owned tables.

### Backend modules

- `app/notifications/`: `models.py`, `service.py` (`notify`, `deliver`, `register_composer`, `email_enabled`, `PendingEmail`), `centre.py` (titles and links composed at read time, mark read, preferences, own deliveries), `schemas.py`, `router.py`.
- `app/messages/`: `models.py`, `repository.py`, `resolver.py` (`conversation`), `service.py`, `attachments.py`, `notify.py`, `retention.py`, `schemas.py`, `router.py`.
- Changed: `app/agreements/notifications.py` and `router.py` (notices through the shared service), `app/agreements/models.py` (log model moved), `app/people/erasure.py` and `repository.py`, `app/cli.py` (purge output), `app/core/config.py`, `app/models_registry.py`, `app/main.py`.

### Settings (env prefix `PP_`)

`MESSAGE_RATE_PER_HOUR` (60), `MESSAGE_ATTACHMENT_MAX_BYTES` (10485760), `NOTIFICATION_RETENTION_DAYS` (365), `MESSAGE_RETENTION_YEARS` (6). Reused: `DOCUMENTS_BUCKET`, `DOCUMENT_SCANNER`, `EMAIL_SENDER`, `APP_BASE_URL`, `CANCELLED_AGREEMENT_RETENTION_DAYS`, `RATE_LIMIT_AUTH_PER_MINUTE`.

### API (`/api/v1`)

| Method | Path | Access |
|---|---|---|
| GET | `/notifications?unread=&cursor=&limit=` | signed in, own rows |
| GET | `/notifications/summary` | signed in |
| POST | `/notifications/read-all` | own rows, 204 |
| POST | `/notifications/{notification_id}/read` | own row, 204 |
| GET, PUT | `/me/notification-preferences` | signed in (PUT audited as `notification_preferences.update`) |
| GET | `/me/notification-deliveries?cursor=&limit=` | own rows, last 90 days |
| GET | `/conversations?property_id=&tenancy_id=&unread=&cursor=&limit=` | `messages.use` + resolver |
| POST | `/conversations` | `messages.use`, spec 6.2, 201 |
| GET | `/conversations/{conversation_id}` | `messages.use` + resolver |
| GET | `/conversations/{conversation_id}/messages?before=&limit=` | `messages.use` + resolver, newest first |
| POST | `/conversations/{conversation_id}/messages` | `messages.use` + resolver, writable, rate limited, 201 |
| POST | `/conversations/{conversation_id}/read` | `messages.use` + resolver, 204 |
| POST | `/conversations/{conversation_id}/attachments/presign` | `messages.use` + resolver, writable |
| POST | `/conversations/{conversation_id}/attachments/{attachment_id}/confirm` | uploader, writable |
| GET | `/conversations/{conversation_id}/attachments/{attachment_id}/download` | `messages.use` + resolver, clean only |
| GET | `/conversations/{conversation_id}/messages/{message_id}/deliveries` | `messages.manage` + resolver |

### Messages, verbatim

| Case | Status | Text |
|---|---|---|
| Conversation unknown or not visible | 404 | "conversation not found" |
| Tenancy or property not visible | 404 | "tenancy not found" / "property not found" |
| Not allowed to start this kind | 403 | "You cannot start this kind of conversation" (audited as denied) |
| Missing record for the kind | 422 | "Choose a tenancy" / "Choose a property" |
| Closed | 409 | "This conversation is closed because the tenancy has ended" / "This conversation is closed because the property is archived" |
| Subject | 422 | "Enter a subject of up to 120 characters" |
| Body | 422 | "Enter a message of up to 5,000 characters" |
| Too many attachments | 422 | "You can attach up to 5 files to a message" |
| Attachment not usable | 422 | "One of the attached files cannot be used" |
| File type | 422 | "Attach a PDF, JPEG or PNG file" |
| File too large | 422 | "Each file must be 10 MB or smaller" |
| Upload unknown or consumed | 422 | "We could not find the uploaded file. Upload it again." |
| Download while scanning | 409 | "This file is still being checked. Try again in a minute." |
| Download infected or failed | 410 | "This file could not be accepted" |
| Download purged | 410 | "This file was removed under the retention policy" |
| Too many messages | 429 | the existing rate-limit problem, `Retry-After: 3600` |
| Unknown preference category | 422 | "Unknown notification category" |

Message email: subject "New message about {address}", body "You have a new message from the {role} about {address}." then the conversation subject and "Sign in to read it: {app_url}/messages/{id}". In-app title "New message about {address}". Agreement wording is unchanged.

### Events and audit actions

`conversation.create`, `message.send`, `message.attachment_upload`, `message.attachment_download`, `conversation.purge`, `notifications.purge`, `notification_preferences.update`; `person.erase` gains `notifications_deleted` and `messages_kept`. Notification types: the five `agreement.*` types and `message.received`.

### Commands

`purge-applications` output gains `conversations_purged`, `unsent_attachments_purged`, `notifications_deleted`, `deliveries_deleted`.

### Frontend routes and components

`/notifications` (`NotificationsPage`), `/messages` (`MessagesList`, replacing the coming-soon page), `/messages/:conversationId` (`ConversationPage` with `MessageItem` and `Composer`); `NotificationBell` in the header; `NotificationSettings` on `/profile`; `NewConversationDialog`; `MessagesCard` on the property, tenancy (managing side) and My tenancy pages; `MessagesBadge` on the Messages menu entry (permission `messages.use`; owners gain the entry after Tenancies).

### Infrastructure

`PpData`: GuardDuty protects `agreements/` and `messages/`; the scan role reads and tags both. `PpApp`: the API role gets and puts `incoming/*`, `agreements/*`, `messages/*` and reads the scan tag of both stored prefixes; only the jobs role deletes, on both.

## Repository file map (new and changed)

- Changed: `backend/app/agreements/models.py`
- Changed: `backend/app/agreements/notifications.py`
- Changed: `backend/app/agreements/router.py`
- Changed: `backend/app/cli.py`
- Changed: `backend/app/core/config.py`
- Changed: `backend/app/main.py`
- New: `backend/app/messages/__init__.py`
- New: `backend/app/messages/attachments.py`
- New: `backend/app/messages/models.py`
- New: `backend/app/messages/notify.py`
- New: `backend/app/messages/repository.py`
- New: `backend/app/messages/resolver.py`
- New: `backend/app/messages/retention.py`
- New: `backend/app/messages/router.py`
- New: `backend/app/messages/schemas.py`
- New: `backend/app/messages/service.py`
- Changed: `backend/app/models_registry.py`
- New: `backend/app/notifications/__init__.py`
- New: `backend/app/notifications/centre.py`
- New: `backend/app/notifications/models.py`
- New: `backend/app/notifications/router.py`
- New: `backend/app/notifications/schemas.py`
- New: `backend/app/notifications/service.py`
- Changed: `backend/app/people/erasure.py`
- Changed: `backend/app/people/repository.py`
- New: `backend/migrations/versions/0016_messages_notifications.py`
- Changed: `backend/tests/factories.py`
- Changed: `backend/tests/integration/test_access_schema.py`
- Changed: `backend/tests/integration/test_agreements_schema.py`
- Changed: `backend/tests/integration/test_auth_routes.py`
- New: `backend/tests/integration/test_conversations_api.py`
- Changed: `backend/tests/integration/test_marketplace_reports.py`
- New: `backend/tests/integration/test_message_attachments_api.py`
- New: `backend/tests/integration/test_message_notifications_api.py`
- New: `backend/tests/integration/test_messages_erasure_retention.py`
- New: `backend/tests/integration/test_messages_schema.py`
- New: `backend/tests/integration/test_notifications_api.py`
- Changed: `backend/tests/integration/test_people_api.py`
- Changed: `backend/tests/integration/test_reference_data.py`
- Changed: `backend/tests/integration/test_retention.py`
- Changed: `backend/tests/isolation/test_isolation_matrix.py`
- Changed: `docs/runbooks/dev-setup.md`
- Changed: `docs/runbooks/local-dev.md`
- Regenerated: `frontend/openapi.json`
- Regenerated: `frontend/src/api/schema.d.ts`
- Changed: `frontend/src/layout/AppLayout.tsx`
- Changed: `frontend/src/layout/Icon.tsx`
- Changed: `frontend/src/layout/nav.ts`
- Changed: `frontend/src/pages/Profile.tsx`
- New: `frontend/src/pages/messages/Composer.tsx`
- New: `frontend/src/pages/messages/ConversationPage.tsx`
- New: `frontend/src/pages/messages/MessageItem.tsx`
- New: `frontend/src/pages/messages/MessagesBadge.tsx`
- New: `frontend/src/pages/messages/MessagesCard.tsx`
- New: `frontend/src/pages/messages/MessagesList.tsx`
- New: `frontend/src/pages/messages/NewConversationDialog.tsx`
- New: `frontend/src/pages/messages/labels.ts`
- New: `frontend/src/pages/messages/messages-cards.test.tsx`
- New: `frontend/src/pages/messages/messages.test.tsx`
- New: `frontend/src/pages/messages/queries.ts`
- New: `frontend/src/pages/notifications/NotificationBell.tsx`
- New: `frontend/src/pages/notifications/NotificationSettings.tsx`
- New: `frontend/src/pages/notifications/NotificationsPage.tsx`
- New: `frontend/src/pages/notifications/labels.ts`
- New: `frontend/src/pages/notifications/notifications.test.tsx`
- New: `frontend/src/pages/notifications/queries.ts`
- Changed: `frontend/src/pages/owner.test.tsx`
- Changed: `frontend/src/pages/properties/PropertyDetail.tsx`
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

## Isolation matrix entries (B-2 to B-5)

Every new route is classified in `backend/tests/isolation/test_isolation_matrix.py`. The seven notification routes join `AGENCY_SCOPED_EXEMPT`, with `test_notification_routes_reach_only_own_rows` (B-2). The world gains a tenancy conversation with a message and a clean attachment; the conversation, message and attachment routes (read, messages, send, mark read, presign, confirm, download, deliveries) join `RECORD_ENDPOINTS` with their permissions, `GET /conversations` joins `LIST_ENDPOINTS` (filter `property_id`), the snapshot covers the new rows, the kind and own-key maps gain `conversation`, and `test_conversations_keep_tenants_and_landlords_to_their_own` proves within one agency that tenants never see property conversations and landlords never see tenancy ones (B-3 to B-5).

## How these plans were verified

Every task's code was written and committed, in order, in a throwaway clone of this repository under `/Users/satishvanga/Desktop/Dev/tmp/` (branch `messages` from `a003db7`, deleted afterwards); every diff and file in the part plans was generated from those commits, and the full backend suite passed at B-6. A second fresh clone then had every block of the four part plans applied in order (new files written, diffs applied with `git apply`, the client types regenerated at B-6, each task committed with its plan commit step). After each of the 11 tasks its git tree hash matched the original commit's exactly. All gates were then run on that replay:

- Backend: ruff, format and mypy clean; 1198 tests, total coverage 97.43%. The only failure was the known flaky `test_rotated_token_is_saved_even_if_the_request_is_cancelled`, which passed when re-run alone.
- OpenAPI export and both clients' types regenerate with no drift.
- Frontend: lint, type-check, 371 tests (43 files) and build.
- Public site: lint, type-check, 24 tests and `next build`.
- Infra: ruff, format, mypy and 107 tests including the whole-app synth.
- No em dash in any changed file; 11 commits, each with both trailers.

Not verified (by design): the live browser run in the runbook, anything in AWS (GuardDuty on `messages/`, SES, the deployed jobs task), and `docker compose up` of the full stack. The "see them fail" expectations describe the failure the missing code causes; they were reasoned from the code rather than each re-run.
