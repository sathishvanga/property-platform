# Public Marketplace with Operator Tools (Sub-project 5a) Implementation Plan - Overview

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Anyone, without signing in, can browse and search every published listing on the platform in one UK marketplace that search engines can index (a server-rendered public site); people can report a listing; a platform operator (not an agency) can take a listing down, restore it or dismiss its reports; listings gain an optional deposit with the England cap.

**Architecture:** Migration `0013` adds a public copy of published listings (`marketplace_listings`, public fields only, no row-level security), the ONS postcode reference tables (`postcodes`, `postcode_sectors`), `listing_moderation`, `listing_reports`, `platform_operators`, the `platform_operator` role with three permissions, and `listings.deposit_pence`. One function, `sync_marketplace_listing(db, listing_id)`, recomputes a copy row inside the caller's transaction and is called by every change that affects it; `rebuild-marketplace` recomputes everything and `import-postcodes` loads ONSPD. A new public API (`/api/v1/public/marketplace`, no session) reads only the copy and the postcode tables; an operator API (`/api/v1/operator`) reads the copy, moderation and reports, never an agency table. A new Next.js app in `public-site/` renders every public page as plain HTML from route handlers (no client JavaScript, no cookies), typed from the OpenAPI schema. The React app gains an operator area, the take-down banner and the deposit field. In AWS the site is a second Fargate service behind the existing CloudFront and load balancer and reaches the API by private DNS.

**Tech Stack:** As before (Python 3.12, uv, FastAPI, SQLAlchemy 2 async, asyncpg, Alembic, Pydantic v2, Redis; pytest, testcontainers; React 18, Vite, TypeScript, TanStack Query, openapi-fetch, MSW, Vitest; AWS CDK Python). New: `public-site/` on Next.js 16.5.2, React 19.3.1, TypeScript 5.9.3, openapi-fetch 0.17.0, openapi-typescript 7.13.0, Vitest 3.2.7, ESLint 9.39.5 with typescript-eslint 8.76.0 (ESLint 10 needs Node 20.19; this repository runs Node 20.11.1).

**Spec:** `docs/superpowers/specs/2026-12-16-public-marketplace-design.md` (binding). House style follows `docs/superpowers/plans/2026-12-15-landlord-own-properties.md`.

**Base:** branch `public-marketplace`, created from `main` at `6f4a0c3`. The spec's prerequisite (remove two-factor sign-in) is already on `main` (`9c0d724`, `302e545`, `f77000a`, `6f4a0c3`), so nothing else comes first.

## Plans and order

| Part | Plan | Produces | Depends on |
|---|---|---|---|
| 01 | `2026-12-16-marketplace-01-backend-data.md` | Migration 0013, models, the copy and every sync trigger, rebuild and postcode import commands, the deposit and its England cap | - |
| 02 | `2026-12-16-marketplace-02-backend-api-operator.md` | Public marketplace API, reports with abuse controls and retention, the operator role, idle timeout and commands, the operator API, take down, restore and dismiss, apply refusal for taken-down listings, isolation matrix, OpenAPI regeneration | 01 |
| 03 | `2026-12-16-marketplace-03-public-site.md` | The Next.js public site with every page, 404, 410 and 503, sitemap, robots, structured data, tests over HTTP without JavaScript, the container image and the compose service | 02 (the OpenAPI document) |
| 04 | `2026-12-16-marketplace-04-frontend-infra-docs.md` | Operator area, take-down banner and deposit field in the React app; CDK site service, private DNS, CloudFront behaviours and the report salt secret; CI for the site; runbook; final verification | 02 (frontend), 03 (infra and CI build the site) |

Each part ends with working, tested software. Parts 03 and the frontend tasks of 04 can run in parallel once 02 is committed. Parts 02 and 04 must ship together: from part 02 the API refuses to start outside `local` without `PP_REPORT_IP_SALT`, and part 04's infrastructure provides it. Nothing is deployed from this branch until it is merged, so this is a merge-time rule only.

### All tasks

| ID | Task | Part | Depends on |
|---|---|---|---|
| D-1 | Migration 0013 and the marketplace models | 01 | - |
| D-2 | Listing deposit with the England cap | 01 | D-1 |
| D-3 | `sync_marketplace_listing` and every trigger | 01 | D-2 |
| D-4 | `rebuild-marketplace` and `import-postcodes` | 01 | D-3 |
| D-5 | Part 01 verification | 01 | D-4 |
| A-1 | Public marketplace search, listing, locations and areas | 02 | D-5 |
| A-2 | Report a listing: abuse controls and retention | 02 | A-1 |
| A-3 | Platform operator role, commands and the 30-minute idle timeout | 02 | A-2 |
| A-4 | Operator API: reports queue, lookup, take down, restore, dismiss; banner field; apply refusal | 02 | A-3 |
| A-5 | Isolation matrix for operators and the marketplace routes; full gate | 02 | A-4 |
| S-1 | Public site scaffold, typed API client and HTML builder | 03 | A-5 |
| S-2 | Search, area, listing, report, sitemap and robots pages | 03 | S-1 |
| S-3 | Container image, compose service and HTTP tests | 03 | S-2 |
| F-1 | Deposit field, take-down banner, deposit on the apply page | 04 | A-5 |
| F-2 | Operator area | 04 | F-1 |
| I-1 | Infrastructure: site service, private DNS, CloudFront behaviours, report salt | 04 | S-3 |
| I-2 | CI and deploy workflow for the site | 04 | I-1 |
| R-1 | Runbook: marketplace, operators, the live run | 04 | F-2, I-2 |
| V-1 | Final verification | 04 | R-1 |

## Global Constraints

Every Foundation, sub-project 2, 3 and landlord-own-properties constraint still applies (`2026-12-11-foundation-00-overview.md`, `2026-12-12-properties-00-overview.md`, `2026-12-13-self-managing-00-overview.md`, `2026-12-15-landlord-own-properties.md`). Every task implicitly includes the lines below.

- No em dashes in any file (use a hyphen or rephrase); UK English; no company names anywhere.
- Commits: Conventional Commits on branch `public-marketplace`, each ending with exactly these two trailer lines (the commit steps pass them with `--trailer`):
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` and `Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24`. Never commit to `main`, never push, deploy, call AWS, run `cdk deploy` or the live browser run.
- Run backend commands from `backend/`, frontend commands from `frontend/`, site commands from `public-site/`, infra commands from `infra/`. Node: `export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"` first in every shell that runs `npm` or `npx`.
- Integration tests use the testcontainers fixtures in `backend/tests/conftest.py` (Docker must be running) and are marked `pytestmark = pytest.mark.integration`. The test database is shared by the whole session and never truncated: tests make their own unique towns, sectors (outward codes starting with `Q`) and slugs and assert on their own rows only.
- Backend gate for every backend task: `uv run ruff check . && uv run ruff format --check . && uv run mypy app` plus the task's tests. Frontend gate: `npm run lint && npm run typecheck` plus the task's tests. Site gate: `npm run lint && npm run typecheck && npm test`. Infra gate: `uv run ruff check . && uv run ruff format --check . && uv run mypy pp_infra && uv run pytest -q`.
- Whenever a backend task changes the API schema, regenerate and commit the client types in the same task: `(cd backend && uv run python -m app.cli export-openapi --out ../frontend/openapi.json) && (cd frontend && npm run gen:api)`; from task S-1 on also `(cd public-site && npm run gen:api)`. Never edit `openapi.json` or `schema.d.ts` by hand.
- Names, emails, report notes, operator notes and other free text never go into logs or audit metadata (ids and reason codes only).
- The public API, the public site and the operator API never set an agency scope and never read an agency table (spec 4, 7.5).
- Diff blocks are exact `git diff` output against the state left by the previous task: save one to a file under the repository's `tmp/` (git-ignored) and run `git apply <file>` from the repository root, or make the same edit by hand. New files are given in full. Generated files (`frontend/openapi.json`, `frontend/src/api/schema.d.ts`, `public-site/src/api/schema.d.ts`, `public-site/package-lock.json`) are produced by the commands in the steps.

## Owner decisions this plan implements (spec section 2)

Public browsing with no sign-in; one site-wide UK marketplace; indexable server-rendered pages; town, area and postcode district search plus radius search from the postcode sector centre (never the full postcode); public reports, an operator queue, take down, restore and dismiss; review after publication only; no two-factor sign-in for anyone, with the compensating controls of spec 7.6; an optional deposit; a separate public copy of listings, a Next.js public site and our own copy of ONS postcode data.

## Plan-writer notes (spec ambiguities and open questions resolved)

1. **410 and 503 from Next.js.** App Router pages can only answer 200, 404, a redirect or 500, and Next.js refuses `react-dom/server` inside route handlers (checked: `next build` fails with "Ecmascript file had an error" on that import). So every public page is an App Router **route handler** that returns HTML built by a small escaping template builder (`public-site/src/views/html.ts`) from typed view functions. The site ships no client JavaScript at all, sets no cookies and has full control of status codes and `Cache-Control`. A catch-all route answers our own 404 (Next.js's default 404 page ships scripts).
2. **How the site reaches the API, and whose IP the API sees.** In AWS the site calls `http://api.<prefix>.internal:8000` (an ECS Cloud Map private DNS name for the API service). The site passes on the `X-Forwarded-For` header it received (CloudFront and the load balancer have appended to it), so the API's `trusted_proxy_hops = 2` still finds the visitor, and per-IP limits and report hashes apply to visitors, not to the site. Locally (`trusted_proxy_hops = 0`) every request comes from the site container, which is fine for development.
3. **Load balancer routing.** CloudFront's new behaviours use the existing load balancer origin (with the origin-verify header). Two listener rules (priorities 5 and 6, before the API rule at 10, which matches every path) send `/to-rent*`, `/property/*`, `/sitemap.xml` and `/robots.txt` to the site; two rules because a rule allows five condition values in total.
4. **Operators in the session.** An operator has no membership. `GET /auth/me` gains `operator_permissions` (empty for everyone else); operator routes use a new dependency `require_operator(permission)` that accepts any signed-in user (cookie or bearer) who is in `platform_operators`, and audits a refusal (`permission.<key>`, `denied`, no agency). The role is a real `roles` row (`platform_operator`, id 7) holding permissions 21 to 23, so permissions stay data; a trigger refuses any membership with that role. Agency routes keep using `get_ctx`, which already answers 403 to a user without an active membership.
5. **30-minute idle timeout.** Sessions gain `idle_seconds` (a cap below the default). Sign-in sets it to `operator_session_idle_seconds` (1800) for an operator; `require_operator` also sets it on the first operator request of a session that began before the grant. It applies to the whole session of an operator account, including when the operator also has memberships (the conservative reading of "operator sessions"). Bearer tokens have no idle window and are accepted, as on agency routes.
6. **Take-down history and the restore note.** "Restore: required note. Clears the moderation record" needs a place for the note, so `listing_moderation` keeps history: restore closes the open record (`restored_at`, `restored_by`, `restore_note`); "taken down" means an open record exists (one at most, unique index). The copy's `hidden_at` and `hidden_reason` are derived from the open record by every sync, so a rebuild never loses a take-down (spec 5.2).
7. **Platform-level tables.** `listing_moderation`, `listing_reports` and `platform_operators` have no agency scope and no row-level security, like the three public tables; the runtime role gets only the grants it needs (`platform_operators` read only, `listing_moderation` without DELETE). Reports and moderation also store the listing's slug, so the operator can still address a listing after it has left the copy.
8. **Operator API addresses listings by slug**, the only public identifier; listing ids never leave the server.
9. **Apply link refusal for a taken-down listing.** `published_listing_agency()` (the SECURITY DEFINER lookup behind the old single-listing public route and `POST /apply/{slug}`) skips listings with an open take-down, so both answer 404 exactly as for a closed listing, with no reason given. Existing applications are untouched and can still be decided.
10. **Erasure and retention triggers.** No code path today deletes a listing or a property (erasure blanks people and applications, retention blanks applications), and the advertiser label is a workspace's public label, never a person's name. So there is no sync call to add there; `agency_id` stays on the copy for future jobs and `rebuild-marketplace` repairs any drift.
11. **Advertiser label "as today"** is `agencies.public_label` (the agency's name for an agency, "Private landlord" or the owner's chosen label for a workspace), exactly what the single-listing public payload shows. Its only runtime change is `PATCH /workspaces/current` with `public_label`, which syncs every listing of the workspace; agency names change only by command and are covered by a rebuild.
12. **Sync safety.** `sync_marketplace_listing` reads the source under the caller's agency scope; its delete is limited to rows of the scoped agency, so an id from another agency can never remove that agency's row. The upsert only writes when a public field changed, so `updated_at` means "last real change".
13. **ONSPD layout and town names.** Columns are found by header: `pcds`, `doterm`, `ctry`, `oslaua`, `lat`, `long`, plus a built-up area column `bua` followed by two digits when present. Town names come from one or more `--names` CSV files (the ONSPD "Documents" lookups, first column code, second column name). A postcode's town is its built-up area name, else its local authority district name; a sector's town is the most common town of its postcodes (alphabetical on a tie), its centre the mean position. Northern Ireland, the Channel Islands, the Isle of Man, terminated postcodes and postcodes without a grid reference (latitude 99.999999) are skipped. The command runs as the owner role (the reference tables are read-only for the runtime role) and then rebuilds the copy.
14. **ONS attribution (open question 13.1).** The site footer shows the standard ONSPD wording: "Contains OS data © Crown copyright and database right {year}. Contains Royal Mail data © Royal Mail copyright and database right {year}. Source: Office for National Statistics licensed under the Open Government Licence v.3.0." The year comes from `POSTCODE_DATA_YEAR`. Confirm the wording against the ONS licence page before launch.
15. **Deposit cap arithmetic (13.2 for other nations).** England only: 5 weeks' rent under £50,000 a year, 6 weeks otherwise; compared exactly in whole pence (`deposit x 52 <= weeks x monthly rent x 12`), the cap in the message rounded down to the penny. A rent change that makes an existing deposit too high is refused on the deposit field. A later change of the property's jurisdiction does not re-check listings. Other jurisdictions: not negative only, until legal confirmation.
16. **Search parameters.** `min_rent_pcm` and `max_rent_pcm` are whole pounds a month (they come from a plain form). `location` matches town, postcode district or area label exactly, case-insensitive. `near` accepts a full postcode (its sector centre), a sector, a district (mean of its sectors) or a town (mean of its sectors); without `radius_miles` the radius is 3 miles. 422 field errors, verbatim in the contracts below, cover: both `location` and `near`; a radius outside the six values; a radius without `near`; `sort=nearest` without `near`; minimum above maximum.
17. **Distance shown** is rounded to the nearest half mile and never below half a mile, so a listing in the searched sector reads "about 0.5 miles".
18. **The 410 body** is identical for closed, taken-down, unknown and malformed slugs (reason-free) and carries `Cache-Control: public, max-age=60`. 422 responses are not cached.
19. **"Links to a search for the same district" on the 410 page.** The API cannot know the district of a closed listing (its copy row is gone) and a district only for taken-down rows would reveal which is which, so the 410 page links to `/to-rent`. This is the one deliberate departure from the letter of spec 6.2.
20. **Area pages and slugs.** Town slug: lower case, every run of other characters a hyphen ("Newcastle upon Tyne" -> `newcastle-upon-tyne`); district slug: lower case (`ls6`). `/to-rent/{town}` and `/to-rent/{town}/{district}` answer 404 unless `/areas` lists them.
21. **Location suggestions without JavaScript.** The search form offers a `<datalist>` of towns from `/areas`, and a search with no results shows "Did you mean" links from `/locations`. No script is involved.
22. **Sitemap** pages through `/search` (24 per page, up to page 1000, so 24,000 listings) rather than adding an endpoint the spec does not list; enough for launch.
23. **Reports.** `POST /reports` answers 202 `{"received": true}` with `Cache-Control: no-store` whether the report was stored, was a repeat from the same IP within a day, or filled the honeypot field `website`. A taken-down or unknown slug answers 410. The IP is stored as an HMAC-SHA256 with a secret key, setting `report_ip_salt` (`PP_REPORT_IP_SALT`), required (32 or more characters) outside `local`; part 04 creates the secret and gives it to the API and migration tasks. Retention runs inside the existing daily `purge-applications` job (the spec's "retention job"), whose output gains `report_ip_hashes_cleared` and `reports_deleted`.
24. **grant-operator** needs an existing account (the person signs in or signs up once) and records who granted it (`--by`, kept in `platform_operators.created_by`); grant and revoke are audited (`operator.grant`, `operator.revoke`, no agency, no actor). `list-operators` prints email, date and grantor for the periodic review (spec 7.6).
25. **Operator audit rows** have no agency, the operator as actor, target type `listing` with the listing id, and metadata `{"reason": code}` for a take-down and nothing otherwise.
26. **Product name and domain (13.4).** The site uses the existing product name "Property Platform" and runs on the existing web host (`dev.<domain>` in dev); both are single constants or settings to change once decided. **Appeals contact (13.5):** the banner text is exactly the spec's, with no address.
27. **Northern Ireland (13.3):** no BT postcodes are loaded, so NI listings are found by town and district only.
28. **Postcode data in AWS** is not loaded automatically: the command reads a local file. Until it is loaded, town and district search work and a search near a place answers "We couldn't find that postcode or place". The runbook says so.
29. **Cloud Map on the existing API service.** Adding a service registry to `pp-dev-api` may or may not make CloudFormation replace the service; the runbook asks the operator to check `cdk diff` before the first deploy (agents cannot).
30. **Operator area in the app.** An operator with no membership lands on `/operator/reports`; one with a membership reaches it from Profile ("Operator area"). It has its own layout (Reports, Listings; no agency menu), a "Back to the app" link when a membership is active, and Log out.
31. **Queue and lookup sizes.** Reports queue: 50 groups per page, newest report first. Lookup: exact slug or headline containing the text, at most 20 results. Take down needs the listing in the copy (404 "This listing is not on the marketplace"); restore needs an open take-down (409); dismiss needs open reports (409).
32. **A pre-existing flaky test.** `tests/integration/test_deps.py::test_rotated_token_is_saved_even_if_the_request_is_cancelled` fails intermittently when run with coverage, on the base commit as well (checked); it is timing-based and unrelated. Re-run it once if it fails in the coverage gate.

## Shared contracts

### Database (migration `0013_public_marketplace.py`, revision `"0013"`, down_revision `"0012"`)

| Object | Definition |
|---|---|
| `listings.deposit_pence` | `bigint`, nullable, constraint `listings_deposit_not_negative` (`>= 0`) |
| `postcode_sectors` | `sector text PK` (`^[A-Z]{1,2}[0-9][A-Z0-9]? [0-9]$`), `district text`, `town text` (1..100), `lat`, `lng double precision`; indexes on `district` and `lower(town)` |
| `postcodes` | `postcode text PK` (normalised full postcode), `sector text REFERENCES postcode_sectors`, `lat`, `lng` |
| `marketplace_listings` | `listing_id uuid PK REFERENCES listings`, `slug UNIQUE`, `agency_id`, `headline`, `description`, `area_label`, `postcode_district`, `postcode_sector`, `sector_lat`, `sector_lng` (both null or both set), `town`, `property_type`, `bedrooms`, `bathrooms`, `furnishing`, `rent_pence`, `rent_frequency`, `rent_pcm_pence`, `deposit_pence`, `available_from`, `accepting_applications`, `published_at`, `advertiser_label`, `photos jsonb` (`[{"id", "width", "height"}]`, ready photos in order), `hidden_at`, `hidden_reason` (both null or both set), `updated_at` |
| `listing_moderation` | `id uuid PK`, `listing_id`, `slug`, `agency_id`, `hidden_at`, `reason`, `note` (1..1000), `operator_user_id`, `restored_at`, `restored_by`, `restore_note` (all three null or all set); unique `(listing_id) WHERE restored_at IS NULL` |
| `listing_reports` | `id uuid PK`, `listing_id`, `listing_slug`, `reason`, `note` (<= 1000), `contact_email` (<= 320), `ip_hash`, `created_at`, `resolved_at`, `resolution` (`taken_down`, `dismissed`; set with `resolved_at`) |
| `platform_operators` | `user_id uuid PK REFERENCES users`, `created_at`, `created_by text` (1..200) |
| Reasons (reports and take-downs) | `scam`, `discriminatory`, `misleading`, `already_let`, `offensive`, `other` |
| Role and permissions | role `platform_operator` (id 7); permissions `marketplace.reports.view` (21), `marketplace.listings.view` (22), `marketplace.listings.moderate` (23), all granted to that role only; trigger `memberships_no_platform_role` refuses a membership with it |
| Runtime grants (`app_user`) | `SELECT` on `postcode_sectors`, `postcodes`, `platform_operators`; `SELECT, INSERT, UPDATE, DELETE` on `marketplace_listings` and `listing_reports`; `SELECT, INSERT, UPDATE` on `listing_moderation` |
| `published_listing_agency(slug)` | replaced: also requires no open take-down |

### Backend modules and functions

| Name | Where | Contract |
|---|---|---|
| `postcode_district`, `postcode_sector`, `rent_pcm_pence`, `england_deposit_cap`, `deposit_cap_message`, `format_pounds` | `app/marketplace/rules.py` | Pure; `rent_pcm_pence(rent, "weekly") = (rent * 104 + 12) // 24` |
| `sync_marketplace_listing(db, listing_id)` | `app/marketplace/sync.py` | Upsert when published, delete otherwise, under the caller's scope |
| `sync_property_listings(db, property_id)`, `sync_agency_listings(db, agency_id)` | same | Every listing of a property or agency |
| `rebuild_agency(db, agency_id)`, `rebuild_marketplace(engine) -> RebuildResult` | same | `RebuildResult(added, updated, removed)`, `.as_dict()` |
| `import_postcodes(engine, path, names_paths) -> ImportResult` | `app/marketplace/postcodes.py` | `ImportResult(postcodes, sectors, skipped, marketplace)`; `PostcodeFileError` |
| `check_deposit(jurisdiction, deposit, rent, frequency)` | `app/listings/service.py` | Raises the 422 below |
| `SearchQuery`, `search`, `get_listing`, `locations`, `areas`, `resolve_near`, `round_half_mile`, `area_slug`, `listing_out` | `app/marketplace/search.py` | Public reads |
| `submit_report`, `hash_ip`, `purge_reports` | `app/marketplace/reports.py` | `purge_reports(engine) -> ReportPurge(ip_hashes_cleared, reports_deleted)` |
| `OperatorCtx`, `require_operator(permission)`, `is_operator`, `operator_permissions`, `grant_operator`, `revoke_operator`, `list_operators`, `OperatorRefused` | `app/marketplace/operators.py` | |
| `report_groups`, `lookup`, `detail`, `take_down`, `restore`, `dismiss` | `app/marketplace/moderation.py` | |
| `Gone` | `app/core/errors.py` | 410, type `gone`, title "This property is no longer available" |
| `rate_limit(bucket, setting, *, window_seconds=60, detail=None)` | `app/core/ratelimit.py` | |
| `SessionData.idle_seconds: int \| None` | `app/auth/sessions.py` | Per-session idle cap |

### Settings (env prefix `PP_`)

`rate_limit_reports_per_hour = 5`; `report_ip_salt` (default `local-only-report-ip-salt`; outside `local` required, 32+ characters); `operator_session_idle_seconds = 1800` (300..86400). The public reads share `rate_limit_public_per_minute`.

### Commands (`python -m app.cli ...`)

| Command | Role | Output |
|---|---|---|
| `rebuild-marketplace` | runtime (`app_user`) | `{"added": n, "updated": n, "removed": n}` |
| `import-postcodes <file> --names <csv> [--names <csv>]` | owner | `{"postcodes", "sectors", "skipped", "marketplace": {...}}` |
| `grant-operator <email> --by <name>` | owner | `{"user_id", "operator": true}` |
| `revoke-operator <email>` | owner | `{"user_id", "operator": false}` |
| `list-operators` | owner | `[{"email", "granted_at", "granted_by"}]` |
| `purge-applications` (changed) | runtime | `{"purged", "report_ip_hashes_cleared", "reports_deleted"}` |

### Public API (`/api/v1/public/marketplace`, no session, no CSRF)

| Route | Request | Response |
|---|---|---|
| `GET /search` | `location`, `near`, `radius_miles` (0.5, 1, 3, 5, 10, 20), `min_rent_pcm`, `max_rent_pcm` (pounds), `min_beds`, `max_beds`, `property_type` (repeat), `furnishing` (repeat), `available_by`, `accepting_applications`, `sort` (`newest`, `price_asc`, `price_desc`, `nearest`), `page` | `SearchOut {items: MarketplaceCardOut[], page, page_size: 24, total, total_pages}`; card: `slug, headline, town, postcode_district, area_label, rent_pence, rent_frequency, rent_pcm_pence, bedrooms, property_type, advertiser_label, photo (PublicPhoto or null), distance_miles` |
| `GET /listings/{slug}` | | `MarketplaceListingOut {slug, headline, description, area_label, town, postcode_district, property_type, bedrooms, bathrooms, furnishing, rent_pence, rent_frequency, rent_pcm_pence, deposit_pence, available_from, accepting_applications, published_at, advertiser_label, photos, apply_path}` or 410 |
| `GET /locations?q=` (2..60) | | `LocationOut[] {kind: town \| district \| area, name}`, at most 10 |
| `GET /areas` | | `AreasOut {towns: [{name, slug, count, districts: [{district, slug, count}]}]}` |
| `POST /reports` | `ReportIn {slug, reason, note?, contact_email?, website?}` (extra fields refused) | 202 `{"received": true}` |

Reads: `Cache-Control: public, max-age=60` (the 410 too). Reports: `Cache-Control: no-store`, own limit of 5 an hour per IP.

### Operator API (`/api/v1/operator`)

| Route | Permission | Response |
|---|---|---|
| `GET /reports?page=` | `marketplace.reports.view` | `ReportGroupsOut {items: [{slug, headline, town, on_marketplace, hidden, open_reports, reasons: {reason: count}, latest_report_at}], page, total, total_pages}` |
| `GET /listings?q=` (2..120) | `marketplace.listings.view` | `OperatorListingOut[]` (the public detail plus `hidden_at`, `hidden_reason`) |
| `GET /listings/{slug}` | `marketplace.listings.view` | `OperatorListingDetailOut {slug, listing (or null), moderation {reason, note, hidden_at} (or null), open_reports: [{id, reason, note, contact_email, created_at}]}` |
| `POST /listings/{slug}/take-down` | `marketplace.listings.moderate` | body `{reason, note}`; returns the detail |
| `POST /listings/{slug}/restore` | `marketplace.listings.moderate` | body `{note}`; returns the detail |
| `POST /listings/{slug}/dismiss` | `marketplace.listings.moderate` | returns the detail |

Other changed shapes: `ListingIn`, `ListingUpdate` (`deposit_pence`, which alone may be sent as null), `ListingOut` (`deposit_pence`, `moderation: {reason, hidden_at} | null`), `PublicListingOut` (`deposit_pence`), `MeOut` (`operator_permissions: string[]`).

### Messages, verbatim

| Where | Text |
|---|---|
| Deposit over the England cap (422, `loc ["body", "deposit_pence"]`) | `The deposit cannot be more than {n} weeks' rent (£{cap}) for a property in England.` (cap as `£1,500` or `£1,673.07`) |
| Unknown `near` (422, `loc ["query", "near"]`) | `We couldn't find that postcode or place` |
| `location` and `near` together (`near`) | `Search in a place or near a place, not both` |
| Bad radius (`radius_miles`) | `Choose a radius of 0.5, 1, 3, 5, 10 or 20 miles` |
| Radius without `near` (`radius_miles`) | `Choose a place to search near` |
| `sort=nearest` without `near` (`sort`) | `Sorting by distance needs a place to search near` |
| Minimum rent above maximum (`max_rent_pcm`) | `The maximum rent must be at least the minimum` |
| Minimum bedrooms above maximum (`max_beds`) | `The maximum bedrooms must be at least the minimum` |
| 410 title | `This property is no longer available` |
| Report limit (429 detail) | `Too many reports, please try again later` |
| Take down, not in the copy (404) | `This listing is not on the marketplace` |
| Take down twice (409) | `This listing is already taken down` |
| Restore without a take-down (409) | `This listing is not taken down` |
| Dismiss without open reports (409) | `There are no open reports for this listing` |
| grant-operator, unknown email | `no account with this email: the person must sign in once (or sign up) first` |
| App banner | `Removed from the marketplace by the platform: {reason label}. Contact support to appeal.` |
| Reason labels | Suspected scam; Discriminatory content; Misleading information; Already let; Offensive content; Other |
| Site 410 page | `This property is no longer available` |
| Site 503 page | `Temporarily unavailable` |
| Site report sent | `Thank you. Your report has been sent to our team.` |

### Audit actions

`marketplace.take_down` (metadata `{"reason": code}`), `marketplace.restore`, `marketplace.dismiss` (no agency, actor the operator, target `listing` and its id); `operator.grant`, `operator.revoke` (no agency, no actor, target `user`); a refused operator route: `permission.<key>`, `denied`, no agency.

### Public site

Env: `MARKETPLACE_API_URL` (API base), `SITE_URL` (canonical origin), `APP_URL` (where `/apply/{slug}` lives; defaults to `SITE_URL`), `POSTCODE_DATA_YEAR`. Pages: `/to-rent`, `/to-rent/{town}`, `/to-rent/{town}/{district}`, `/property/{slug}`, `/property/{slug}/report` (GET form, POST), `/sitemap.xml`, `/robots.txt`, anything else 404. Pages answer `public, max-age=60` (200, 404, 410) or `no-store` (422, 429, 503, the report pages).

### Infrastructure

Repository `pp-<env>-public-site`; parameter `/pp/<env>/site-image-tag`; Fargate service `pp-<env>-public-site` (port 3000, health `/robots.txt`); private DNS namespace `pp-<env>.internal` with the API as `api`; secret `pp-<env>/report-ip-salt` as `PP_REPORT_IP_SALT` in the API and migration tasks; CloudFront behaviours `/to-rent*`, `/property/*`, `/sitemap.xml`, `/robots.txt` with cache policy `pp-<env>-site` (60 s, query string in the key, no cookies or headers) and origin request policy `pp-<env>-site`.

## Repository file map (new and changed)

| File | Part | Responsibility |
|---|---|---|
| `backend/migrations/versions/0013_public_marketplace.py` | 01 | All schema of 5a |
| `backend/app/marketplace/models.py` | 01 | ORM models of the new tables |
| `backend/app/marketplace/rules.py` | 01 | District, sector, monthly rent, deposit cap |
| `backend/app/marketplace/sync.py` | 01 | Sync, property and agency sync, rebuild |
| `backend/app/marketplace/postcodes.py` | 01 | ONSPD import |
| `backend/app/listings/{models,schemas,repository,service}.py` | 01, 02 | Deposit, sync calls, take-down banner field |
| `backend/app/properties/service.py`, `backend/app/workspaces/service.py` | 01 | Sync triggers |
| `backend/app/models_registry.py` | 01 | Registers the new models |
| `backend/app/cli.py` | 01, 02 | New commands; purge output |
| `backend/app/marketplace/{schemas,search,public_router,reports,operators,moderation,operator_router}.py` | 02 | Public and operator APIs |
| `backend/app/core/{config,errors,ratelimit}.py` | 02 | Settings, `Gone`, rate-limit window |
| `backend/app/auth/{sessions,router,schemas}.py` | 02 | Idle cap, operator sign-in, `/me` |
| `backend/app/main.py` | 02 | Routers |
| `backend/tests/...` | 01, 02 | See the parts |
| `frontend/openapi.json`, `frontend/src/api/schema.d.ts` | 01, 02 | Regenerated |
| `frontend/src/test/fixtures.ts` | 01, 02 | New required fields |
| `public-site/**` | 03 | The public site |
| `docker-compose.yml` | 03 | `public-site` service |
| `frontend/src/{auth/AuthProvider.tsx,layout/nav.ts,lib/labels.ts,routes.tsx}` | 04 | Operator flags, nav, labels, routes |
| `frontend/src/pages/operator/*` | 04 | Operator area |
| `frontend/src/pages/{Profile.tsx,apply/ListingSummary.tsx,listings/ListingEditor.tsx,listings/ListingForm.tsx}` | 04 | Entry, deposit, banner |
| `infra/pp_infra/{app_service,web,registry,cicd,config}.py`, `infra/app.py`, `infra/tests/*` | 04 | AWS |
| `.github/workflows/{ci,deploy-dev}.yml` | 04 | CI and deploy |
| `docs/runbooks/{local-dev,dev-setup}.md` | 04 | Runbooks |

## How these plans were verified

Every task's code was applied, in order, in a throwaway clone of this repository under `/Users/satishvanga/Desktop/Dev/tmp/` (deleted afterwards) and committed there task by task; every diff and file in the part plans was generated from those commits. Results:

- Part 01: each task's tests and gate passed; full backend suite 821 passed.
- Part 02: each task's tests and gate passed; full backend suite with the coverage gate: 887 tests, total coverage 98% (the only failure seen was the pre-existing flaky test in note 32, which also fails intermittently on the base commit); OpenAPI export and client types regenerate with no diff.
- Part 03: `npm install` from the public registry, lint, type-check, 20 unit tests, `next build`, 4 HTTP tests against the built site and a fake API, `docker build` of the image and a container smoke test (robots 200, `/to-rent` 503 with no API, unknown path 404, runs as a non-root user).
- Part 04: frontend lint, type-check, 303 tests and build; infra lint, format, types and 102 tests including the whole-app synth with no warnings; workflow YAML parses; no em dash added on the branch.
- Not verified (by design): anything in AWS (`cdk deploy`, the CloudFront and load balancer behaviour live, Cloud Map replacement question in note 29), `docker compose up` of the full stack (the local stack was left untouched), the GitHub Actions run itself, and the live browser run in the runbook.
