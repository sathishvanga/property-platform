# Viewings (Sub-project 5b) Implementation Plan - Overview

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A signed-in prospective tenant asks to view a listed property; the agency, or the owner of a self-managed workspace, books a time, moves it or cancels it, and afterwards records whether the person attended; the viewing date and outcome then appear on that person's application. Landlords in an agency see the viewings of their own properties read only. The public listing page links to the request.

**Architecture:** Migration `0014` adds the agency-owned `viewings` table (row-level security, composite key to `listings`, no `DELETE` for the runtime role) and the permissions `viewings.view`, `viewings.manage` and `viewings.request` (ids 24 to 26). A new backend module `app/viewings/` serves `/api/v1/viewings`: the request route works for a user-only session and makes the person an applicant of the listing's agency exactly as `POST /apply/{slug}` does; every other route uses `require(...)`, the `viewing` resolver and conditional updates. Closing a listing (the close route or tenancy activation) and approving an application cancel open viewings in the same transaction; an operator take-down does not. `ApplicationOut` gains a `viewing` derived at read time. Erasure refuses a person with an open viewing and blanks ended ones; the daily `purge-applications` job also purges ended viewings. The React app gains the request card, My viewings, the Viewings list and detail, a property card and an application row; the public site gains one link.

**Tech Stack:** As the marketplace plans (Python 3.12, uv, FastAPI, SQLAlchemy 2 async, asyncpg, Alembic, Pydantic v2, Redis; pytest, testcontainers; React 18, Vite, TypeScript, TanStack Query, openapi-fetch, MSW, Vitest; the Next.js public site). No new dependencies, no new infrastructure.

**Spec:** `docs/superpowers/specs/2026-12-16-viewings-design.md` (binding). Its section 13 open questions are settled as its recommendations (see "Owner decisions" below). House style follows `docs/superpowers/plans/2026-12-16-marketplace-00-overview.md`.

**Base:** branch `public-marketplace` at `a1ed2a6` (sub-project 5a: migration 0013, `app/marketplace`, `public-site/`). Work on a new branch `viewings` created from it.

## Plans and order

| Part | Plan | Produces | Depends on |
|---|---|---|---|
| 01 | `2026-12-16-viewings-01-backend.md` | Migration 0014 and model; the viewings API with rate limits, audit and the isolation matrix; the listing close and approval cascade; the application's viewing; erasure and retention; regenerated client types | - |
| 02 | `2026-12-16-viewings-02-frontend.md` | Request card, My viewings, Viewings list and detail with dialogs, property card, application row, blocker text | 01 (the regenerated schema) |
| 03 | `2026-12-16-viewings-03-site-runbook-verification.md` | Public site link, runbook sections, final verification | 01 (site), 02 (runbook, verification) |

Each task ends with working, tested software and its own commit. Part 03's P-1 can run in parallel with part 02 once part 01 is committed.

### All tasks

| ID | Task | Part | Depends on |
|---|---|---|---|
| B-1 | Migration 0014, model, permissions and role grants | 01 | - |
| B-2 | Viewings API, rate limit, audit and the isolation matrix | 01 | B-1 |
| B-3 | Listing close and approval cancel open viewings; the application's viewing | 01 | B-2 |
| B-4 | Erasure, retention, purge output; regenerated client types | 01 | B-3 |
| F-1 | Request card on the apply page, My viewings, applicant navigation | 02 | B-4 |
| F-2 | Viewings list with badge, detail and dialogs, property card, application row, blocker text | 02 | F-1 |
| P-1 | "Request a viewing" link on the public listing page | 03 | B-4 |
| R-1 | Runbook: viewings live run and operations | 03 | F-2, P-1 |
| V-1 | Final verification | 03 | R-1 |

## Global Constraints

Every Foundation, sub-project 2, 3, landlord-own-properties and marketplace constraint still applies (`2026-12-11-foundation-00-overview.md`, `2026-12-12-properties-00-overview.md`, `2026-12-13-self-managing-00-overview.md`, `2026-12-15-landlord-own-properties.md`, `2026-12-16-marketplace-00-overview.md`). Every task implicitly includes the lines below.

- No em dashes in any file (use a hyphen or rephrase); UK English; no company names anywhere.
- Commits: Conventional Commits on branch `viewings`, each ending with exactly these two trailer lines (the commit steps pass them with `--trailer`):
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` and `Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24`. Never commit to `main`, never push, deploy, call AWS or run the live browser run.
- Run backend commands from `backend/`, frontend commands from `frontend/`, site commands from `public-site/`. Node: `export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"` first in every shell that runs `npm` or `npx`.
- Integration tests use the testcontainers fixtures in `backend/tests/conftest.py` (Docker must be running) and are marked `pytestmark = pytest.mark.integration`. The test database is shared by the whole session and never truncated: tests make their own agencies, listings, users and slugs and assert on their own rows only.
- Backend gate for every backend task: `uv run ruff check . && uv run ruff format --check . && uv run mypy app` plus the task's tests. Frontend gate: `npm run lint && npm run typecheck` plus the task's tests. Site gate: `npm run lint && npm run typecheck && npm test`.
- Whenever a backend task changes the API schema, regenerate and commit the client types in the same task: `(cd backend && uv run python -m app.cli export-openapi --out ../frontend/openapi.json) && (cd frontend && npm run gen:api) && (cd public-site && npm run gen:api)`. Never edit `openapi.json` or `schema.d.ts` by hand.
- Names, phone numbers, messages, notes, arrival instructions and booked times never go into logs or audit metadata (ids and codes only).
- Diff blocks are exact `git diff` output against the state left by the previous task: save one to a file under the repository's `tmp/` (git-ignored) and run `git apply <file>` from the repository root, or make the same edit by hand. New files are given in full. Generated files (`frontend/openapi.json`, `frontend/src/api/schema.d.ts`, `public-site/src/api/schema.d.ts`) are produced by the commands in the steps.

## Owner decisions this plan implements

The spec's decisions D1 to D12 (all "recommended", accepted), and its section 13 open questions settled as recommended:

1. Landlords in an agency see viewings of their own properties read only; there is no `viewings.manage_own`.
2. No email, push or SMS: requests and bookings are seen on My viewings and the Viewings list (with its badge).
3. Staff cannot book a viewing for someone who has no account; every viewing starts from a signed-in request.
4. Limits stay as specified: preferred dates from today to 60 days ahead, bookings at most 90 days ahead, lengths of 15, 30, 45 or 60 minutes.
5. Landlords keep the same visibility of viewings as of applications (the requester's name on ended viewings after the listing closes).

## Plan-writer notes (spec ambiguities resolved)

1. **Approval cancels too.** Approving an application stops the listing accepting applications (it does not close it). The plan also cancels open viewings there, as the controller asked: every open viewing of the listing except the approved lead's own, with reason `no_longer_available` ("The property is no longer available"), because "The listing has closed" would be untrue while the listing is still published. The approved lead's viewing stays so it can still take place or be recorded. Turning off "accepting applications" by hand on the listing cancels nothing (new requests are refused by the listing gate; existing ones are the agency's to handle). Closing a listing and tenancy activation use `listing_closed`.
2. **One internal note.** The data model has a single `staff_note` while the API takes a `note` on both cancel and outcome. A note given on either replaces `staff_note`; an omitted or blank note leaves it unchanged (so correcting an outcome keeps the earlier note). A requester's `note` on cancel is ignored.
3. **Conditional updates use the status and `updated_at` the action read.** "A conditional update on the expected status" alone would let two concurrent moves of a booked viewing both succeed; adding `updated_at` (set by every write) makes exactly one of any two concurrent actions win. The loser gets 409 with the existing retry text "Someone else changed this at the same time. Please try again." (`TRY_AGAIN`), since the status-specific messages would not describe a lost race.
4. **`ViewingListItem` carries a little more than the spec lists**: `duration_minutes`, `arrival_instructions`, `cancel_reason`, `can_confirm` and `can_cancel`, so My viewings (which shows length, instructions, the cancel label and both buttons) works from one list call. The address rules of spec 6.3 apply to the list as to the detail.
5. **List order and paging.** Requests awaiting a time (oldest first), then booked viewings by start time, then ended viewings newest first, paged by one cursor over `(group, timestamp, id)`; ended rows sort on a mirrored creation time so all three groups ascend. The "Outcome needed" filter is `outcome_needed=true` (booked, start time passed); `status` filters the rest.
6. **"Once the start time has passed"** means `starts_at <= now` (not start plus length), for both "Outcome needed" and recording the outcome.
7. **Preferred dates are UK calendar days** (`Europe/London`), unlike `ApplyIn`, which uses the server date; the booking window is measured in instants.
8. **Phone format.** Digits and spaces with an optional leading `+`, 7 to 20 characters, and the first character after any `+` is a digit (so "+ " alone is refused). The phone given replaces `users.phone` only when it differs; a blank phone leaves the account's phone unchanged.
9. **Request card behaviour** (part 02 note 1): closed by default with a "Request a viewing" button, open when the URL hash is `#viewing` (the public site's link). This avoids two "Your full name" fields in the usual apply flow; the login redirect still returns to `/apply/{slug}` only.
10. **Property card scope.** The card lists the property's viewings through `property_id` (open first, at most five), not only those of the current listing: the property page does not load its listing's id, and older viewings of a re-listed property are still useful history.
11. **Erasure blanking scope.** Erasure blanks `message` and `staff_note` of every viewing the person requested in the agency (all ended, since an open one blocks erasure) and keeps an earlier blanking date. `arrival_instructions` are the agency's text and are kept, as the spec lists only the two fields.
12. **Retention runs inside `purge-applications`** as a second pass (`purge_viewings`, one transaction per agency, after the application pass), and both passes keep the applicant membership while any unerased viewing exists. The command's output gains `viewings_purged`. No new schedule.

## Shared contracts

### Database (migration `0014_viewings.py`, revision `"0014"`, down_revision `"0013"`)

| Object | Definition |
|---|---|
| `viewings` | `id uuid PK`, `agency_id` (agencies), `listing_id`, `property_id` (composite FK `(agency_id, listing_id, property_id)` to `listings`), `requester_user_id` (users), `status` (`requested`, `scheduled`, `attended`, `no_show`, `cancelled`; default `requested`), `preferred_times jsonb` (array of 1 to 3 `{"date", "part"}`), `message` (<= 1000), `starts_at`, `duration_minutes smallint` (15, 30, 45, 60), `arrival_instructions` (<= 500), `scheduled_by`, `scheduled_at`, `applicant_confirmed_at`, `outcome_by`, `outcome_at`, `staff_note` (<= 1000), `cancelled_by`, `cancelled_at`, `cancel_reason` (`applicant_cancelled`, `no_longer_available`, `no_suitable_time`, `listing_closed`, `other`), `erased_at`, `created_at`, `updated_at`; `UNIQUE (agency_id, id)` |
| Constraints | `viewings_booked_fields`, `viewings_outcome_fields`, `viewings_cancel_fields`, `viewings_confirm_fields`, `viewings_preferred_count` (as spec 5.1) plus the column checks |
| Indexes | `viewings_one_open` unique `(listing_id, requester_user_id) WHERE status IN ('requested', 'scheduled')`; `viewings_agency_status_idx (agency_id, status, starts_at)`; `viewings_listing_idx (agency_id, listing_id)`; `viewings_requester_idx (requester_user_id, listing_id)` |
| Security | RLS enabled and forced, policy `agency_isolation` on `app.agency_id` (`USING` and `WITH CHECK`); `GRANT SELECT, INSERT, UPDATE` to `app_user` |
| Permissions | `viewings.view` (24): `agency_admin`, `agency_staff`, `owner_landlord`, `landlord`, `applicant`; `viewings.manage` (25): `agency_admin`, `agency_staff`, `owner_landlord`; `viewings.request` (26): `applicant` |

### Backend modules and functions

| Name | Where | Contract |
|---|---|---|
| `Viewing`, `VIEWING_STATUSES`, `OPEN_VIEWING_STATUSES`, `ENDED_VIEWING_STATUSES`, `OUTCOMES`, `DAY_PARTS`, `DURATIONS`, `CANCEL_REASONS` | `app/viewings/models.py` | ORM and constants |
| `london_today`, `invalid`, `check_preferred_times`, `check_phone`, `check_booking` | `app/viewings/rules.py` | Raise `RequestValidationError` with the verbatim messages, `loc ["body", field]` |
| `PreferredTime`, `ViewingRequestIn`, `ScheduleIn`, `CancelIn`, `OutcomeIn`, `ViewingRequesterOut`, `ViewingOut`, `ViewingListItem`, `ViewingSummaryOut` | `app/viewings/schemas.py` | Request and response shapes |
| `ViewingRow`, `get_viewing`, `has_open_viewing`, `set_user_phone`, `insert_viewing`, `list_viewings`, `summary`, `book`, `confirm`, `cancel`, `record_outcome`, `LatestViewing`, `latest_for_application` | `app/viewings/repository.py` | Actions take the row as read (`seen`) and return `True` only if it was unchanged |
| `ViewingResolver` | `app/viewings/resolver.py` | `viewings.manage`: the agency; otherwise own requests plus viewings of properties the caller is a landlord of |
| `View`, `view_for`, `build_out`, `request_viewing`, `count_request`, `get_viewing_detail`, `schedule`, `confirm`, `cancel`, `record_outcome`, `list_viewings`, `get_summary` | `app/viewings/service.py` | |
| `cancel_open_viewings(db, *, agency_id, listing_id, actor_user_id, reason="listing_closed", keep_requester=None)` | `app/viewings/cascade.py` | Called by `listings.service.close`, `tenancies.service.activate`, `applications.decisions.approve` |
| `blank_viewing_personal_data(db, *where)` | `app/people/erasure.py` | Message and staff note to NULL, `erased_at` set (kept if earlier) |
| `purge_agency_viewings`, `purge_viewings(engine, *, retention_days, now=None) -> int` | `app/people/retention.py` | |
| `has_open_viewing(db, user_id)` | `app/people/repository.py` | Erasure blocker `open_viewing` |

### Settings (env prefix `PP_`)

`viewing_request_rate_per_hour = 5` (successful requests per user per hour, counted in Redis after the commit). The request route also uses the per-IP bucket `viewing-request` with `rate_limit_auth_per_minute`.

### API (`/api/v1`)

| Route | Access | Body | Response |
|---|---|---|---|
| `POST /viewings/request/{slug}` | `require_user`, both limits | `{full_name, preferred_times: [{date, part}], phone?, message?}` | 201 `ViewingOut` |
| `GET /viewings?listing_id=&property_id=&status=&outcome_needed=&cursor=&limit=` | `viewings.view` + resolver | | `Page[ViewingListItem]` |
| `GET /viewings/summary` | `viewings.manage` | | `{awaiting_time, outcome_needed}` |
| `GET /viewings/{viewing_id}` | `viewings.view` + resolver | | `ViewingOut` |
| `POST /viewings/{viewing_id}/schedule` | `viewings.manage` | `{starts_at (with offset), duration_minutes = 30, arrival_instructions?}` | `ViewingOut` |
| `POST /viewings/{viewing_id}/confirm` | `viewings.request`, requester only (else 404) | | `ViewingOut` |
| `POST /viewings/{viewing_id}/cancel` | `viewings.manage` or `viewings.request` | `{reason, note?}` | `ViewingOut` |
| `POST /viewings/{viewing_id}/outcome` | `viewings.manage` | `{outcome: attended or no_show, note?}` | `ViewingOut` |

`ViewingOut`: `id, listing_id, property_id, headline, address, status, requester {name, email, phone}, preferred_times, message, starts_at, duration_minutes, arrival_instructions, applicant_confirmed_at, outcome_at, staff_note, cancel_reason, cancelled_at, created_at, can_schedule, can_confirm, can_cancel, can_record_outcome`. `ViewingListItem`: `id, listing_id, property_id, headline, address, requester_name, status, starts_at, duration_minutes, arrival_instructions, applicant_confirmed, outcome_needed, cancel_reason, created_at, can_confirm, can_cancel`. `ApplicationOut.viewing`: `{starts_at, status (requested, scheduled, attended, no_show), note}` or null.

Who sees what (spec 6.3): `address` is the full address for `viewings.manage` and landlords of the property, and for the requester only while `scheduled` (otherwise the listing's area label); `requester.email` and `.phone` for `viewings.manage` and the requester only; `staff_note` never for the requester; erased requesters read "Erased person" with no email or phone.

### Messages, verbatim

| Case | Status | Text |
|---|---|---|
| Unknown, closed, draft or taken-down listing; malformed slug | 404 | `listing not found` |
| Listing not accepting applications | 409 | `This listing is not accepting viewing requests` |
| Already an open viewing for the listing | 409 | `You already have a viewing request for this listing` |
| Membership removed by staff | 403 | `You cannot request a viewing with this agency` |
| Too many requests | 429 | the existing rate-limit problem, `Retry-After: 3600` |
| Preferred times count (`preferred_times`) | 422 | `Choose between one and three preferred times` |
| Preferred date out of range (`preferred_times`) | 422 | `Preferred dates must be from today and within the next 60 days` |
| Duplicate preferred time (`preferred_times`) | 422 | `Each preferred time must be different` |
| Phone format (`phone`) | 422 | `Enter a phone number using digits, spaces and an optional + at the start` |
| Booking in the past (`starts_at`) | 422 | `The viewing time must be in the future` |
| Booking too far ahead (`starts_at`) | 422 | `The viewing must be within the next 90 days` |
| Booking a cancelled or finished viewing | 409 | `This viewing can no longer be booked` |
| Confirming when not booked | 409 | `Only a booked viewing can be confirmed` |
| Cancelling when finished or cancelled | 409 | `This viewing is already finished or cancelled` |
| Reason not allowed for the caller, or `listing_closed` (`reason`) | 422 | `That cancellation reason is not available` |
| Outcome before the start time | 409 | `You can record the outcome once the viewing time has passed` |
| Outcome on a requested or cancelled viewing | 409 | `Only a booked viewing can have an outcome recorded` |
| Lost race (any action) | 409 | `Someone else changed this at the same time. Please try again.` |
| Erasure blocker | 409 | `This person's data can't be erased: they have an open viewing` |
| App request card, signed out | | `Sign in or create an account to request a viewing. You'll come straight back here afterwards.` and button `Sign in to request a viewing` |
| App request card, sent | | `Viewing requested. The agent or landlord will offer a time, which will appear under My viewings.` |
| App toasts | | `Viewing confirmed`, `Viewing cancelled`, `Viewing booked`, `Viewing moved`, `Outcome saved` |
| App erase dialog blocker | | `They have an open viewing. Cancel it first.` |
| Apply page header fallback | | `View or apply for a property` |

### Audit actions (target type `viewing`)

`viewing.request` (`{"listing_id"}`; a refusal for a removed membership is `denied`, target `listing`, `{"reason": "membership_removed"}`), `viewing.schedule`, `viewing.reschedule`, `viewing.confirm` (no metadata), `viewing.cancel` (`{"reason": code}`; the cascade writes one per viewing with the closer or approver as actor), `viewing.outcome` (`{"outcome": code}`), `viewing.purge` (no metadata, no actor). `person.erase` metadata gains `viewings_erased`.

### Commands

`purge-applications` output: `{"purged", "viewings_purged", "report_ip_hashes_cleared", "reports_deleted"}`.

### Frontend routes and components

`/apply/:slug` gains `ViewingRequestCard` (anchor `#viewing`); `/my-viewings` (`MyViewings`, applicants; others go to `/viewings`); `/viewings` (`ViewingsList`, `viewings.manage`; applicants go to `/my-viewings`); `/viewings/:viewingId` (`ViewingDetail`, `viewings.view`); `ViewingsCard` on the property page (`viewings.view`); the Viewing row on the application detail; sidebar "Viewings" with `ViewingsBadge` for agency and owner; "My viewings" in the applicant sidebar and tabs.

### Public site

`/property/{slug}`: when accepting applications, `<a class="button secondary" href="{APP_URL}/apply/{slug}#viewing">Request a viewing</a>` next to "Apply for this home"; neither link otherwise.

## Repository file map (new and changed)

| File | Part | Responsibility |
|---|---|---|
| `backend/migrations/versions/0014_viewings.py` | 01 | All schema of 5b |
| `backend/app/viewings/{__init__,models,rules,schemas,repository,resolver,service,router,cascade}.py` | 01 | The viewings module |
| `backend/app/{models_registry,main}.py`, `backend/app/core/config.py`, `backend/app/auth/deps.py` | 01 | Registration, setting, user-only route list |
| `backend/app/listings/service.py`, `backend/app/tenancies/service.py`, `backend/app/applications/{decisions,schemas,service}.py` | 01 | Cascade calls; application viewing |
| `backend/app/people/{erasure,repository,schemas,retention}.py`, `backend/app/cli.py` | 01 | Erasure and retention |
| `backend/tests/...` | 01 | See part 01 |
| `frontend/openapi.json`, `frontend/src/api/schema.d.ts`, `public-site/src/api/schema.d.ts` | 01 | Regenerated |
| `frontend/src/pages/viewings/*`, `frontend/src/pages/apply/ViewingRequestCard.tsx` | 02 | New screens |
| `frontend/src/{routes.tsx,layout/nav.ts,layout/AppLayout.tsx,lib/format.ts}`, `frontend/src/pages/{apply/ApplyPage,properties/PropertyDetail,applications/ApplicationDetail,people/PersonPage}.tsx`, `frontend/src/test/{fixtures,handlers}.ts` | 02 | Wiring |
| `public-site/src/views/{listing,layout}.ts`, `public-site/tests/pages.test.ts` | 03 | The link |
| `docs/runbooks/{local-dev,dev-setup}.md` | 03 | Runbooks |

## How these plans were verified

Every task's code was applied, in order, in a throwaway clone of this repository under `/Users/satishvanga/Desktop/Dev/tmp/` (branch from `a1ed2a6`, deleted afterwards) and committed there task by task; every diff and file in the part plans was generated from those commits. A second fresh clone then had every block of the three part plans applied in order (new files written, diffs applied with `git apply`) and the client types regenerated: the result was identical to the verified tree. Results:

- Part 01: each task's tests and gate passed; full backend suite with the coverage gate: 991 tests, total coverage 98% (the only failure seen was the known flaky `test_rotated_token_is_saved_even_if_the_request_is_cancelled`, which passed when re-run alone); OpenAPI export and both clients' types regenerate with no diff.
- Part 02: frontend lint, type-check, 331 tests and build.
- Part 03: site lint, type-check, 24 unit tests, `next build` and 4 HTTP tests; no em dash added on the branch.
- Not verified (by design): the live browser run in the runbook, anything in AWS, and `docker compose up` of the full stack. The "verify they fail" expectations in each task describe the failure the missing code causes; they were reasoned from the code rather than each re-run.
