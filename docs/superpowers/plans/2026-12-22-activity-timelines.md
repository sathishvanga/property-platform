# Activity timelines (Sub-project 7b, part 1) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A read-only activity feed (property, tenancy, Home "Recent activity", Activity page) built from rows modules already keep, filtered with each record's own access rules; plus the small fixes O1, O2, O3.

**Architecture:** New package `app/activity/` (`sources.py` builds one `SELECT` per source, `wording.py` turns a row into one sentence, `service.py` unions, pages and scopes, `router.py` serves `GET /api/v1/activity`). No migration, no new permission. The React app gains `src/pages/activity/` (queries, link mapping, `ActivityList`, `ActivityPage`, `RecentActivityCard`, `TimelineCard`) and wires them into Home, the property, tenancy and My tenancy pages.

**Tech Stack:** As the 9 plans (Python 3.12, uv, FastAPI, SQLAlchemy 2 async, pytest with testcontainers; React 18, TanStack Query, openapi-fetch, MSW, Vitest). No new dependencies.

**Spec:** `docs/superpowers/specs/2026-12-22-activity-timelines-design.md` (D1 to D13, binding).

**Base:** branch `activity` off `move-out` at `7aad26d`.

## Tasks

### Task 1: Wording (backend)

**Files:** Create `backend/app/activity/__init__.py`, `backend/app/activity/wording.py`; test `backend/tests/unit/test_activity_wording.py`.

- [ ] Write the failing test: every kind in `wording.KINDS` renders with sample values, has no em or en dash, none of "compliant", "valid", "legal", "statutory", "lawful", "deadline", is one line, and a few exact sentences match spec section 5.
- [ ] Run `TZ=Europe/London uv run pytest tests/unit/test_activity_wording.py -q`: fails (no module).
- [ ] Implement `ActivityRow` (dataclass of the union columns) and `text_for(row) -> str` with UK dates (`%-d %b %Y`) and money (`£1,200.00`).
- [ ] Run: passes. Commit `feat(activity): one plain sentence per event`.

### Task 2: Sources, service and endpoint (backend)

**Files:** Create `backend/app/activity/sources.py`, `service.py`, `schemas.py`, `router.py`; modify `backend/app/main.py`; test `backend/tests/integration/test_activity_api.py`.

- [ ] Write failing API tests on the `_world` fixture (staff, landlord, tenant, other tenant): each source shows up with the spec wording for staff; tenancy scope and property scope; category and date filters; paging with `limit=2` walks all rows without repeats; `date_from` after `date_to` is 422; bad cursor 400.
- [ ] Run: fail (404 route).
- [ ] Implement one `Select` per source with the shared labelled columns and its visibility clause (D2, D6), skip a source when the caller lacks its view permission or the category filter excludes it; `union_all`, outer filters (scope, dates in London days, cursor), order `occurred_at DESC, id DESC`, `limit + 1`; join `properties` for `property_label`. Scope checks with `require_resource` (404).
- [ ] Run: pass. Commit `feat(activity): read-only feed over existing records`.

### Task 3: Isolation and content tests (backend)

**Files:** test `backend/tests/integration/test_activity_isolation.py`.

- [ ] Tests: other workspace (empty list, 404 scopes); other tenant (empty, 404 tenancy scope); landlord (only own property rows, no other property's); tenant (404 property scope, no landlord-only inspection kinds, no requested inspection); signed out 401; notes, forwarding address, issue title, reversal reason, notice note never in the response body; purged rent entry and purged issue drop out.
- [ ] Run: pass (fix service if not). Commit `test(activity): isolation, content and retention`.

### Task 4: Client types

- [ ] Regenerate `frontend/openapi.json` and both `schema.d.ts` with the repo script; commit `chore(api): activity types`.

### Task 5: Frontend feed

**Files:** Create `frontend/src/pages/activity/{queries.ts,links.ts,ActivityList.tsx,ActivityPage.tsx,RecentActivityCard.tsx,TimelineCard.tsx,activity.test.tsx}`; modify `routes.tsx`, `layout/nav.ts`, `Home.tsx`, `properties/PropertyDetail.tsx`, `tenancies/TenancyDetail.tsx`, `tenancies/MyTenancy.tsx`, `test/handlers.ts`.

- [ ] Failing tests: Activity page lists items with UK dates and links, Type and date filters send the query, Load more; Home shows Recent activity for staff and landlords but not tenants; property and tenancy timeline cards call the scoped endpoint; tenant links go to `/tenancy` and `/payments`; rendered text has no em dash or banned word.
- [ ] Implement with `useCursorList`; remove `/activity` from `COMING_SOON_ROUTES`; add Activity to the owner menu.
- [ ] Run vitest on the file: pass. Commit `feat(activity): activity page, recent activity and timelines`.

### Task 6: Fixes O1, O2, O3 (frontend)

- [ ] O1 test: submit with an empty name shows "Enter their full name"; typing a name removes it. Fix: clear `noName` on change.
- [ ] O2 test: an active tenancy with `end_date: null` and `ended_on` set shows "Ends on" and the term "to <ended_on>", and no "periodic" text, on the tenancy, My tenancy and property pages. Fix: shared `endText` in `tenancies/queries.ts`; drop the "End" row when only `ended_on` is known.
- [ ] O3 test: a reversed charge and a live charge with the same date show "Reversed" and "Restored" with the explanation line. Fix in `RentPage.tsx` `Ledger`/`EntryRow`.
- [ ] Commit each `fix(...)`.

### Task 7: Runbook and gates

- [ ] Add "Trying activity timelines locally" to `docs/runbooks/local-dev.md`.
- [ ] Gates: `TZ=Europe/London uv run pytest -q`, `ruff check`, `ruff format --check`, `mypy app`; vitest (2 threads), `tsc -b`, lint, build. Commit `docs(runbook): trying activity timelines locally`.
