# Deposits, landlord statements and exports (Sub-project 6c) Implementation Plan - Overview

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The managing side records each tenancy's deposit (amount, date received, who holds it, scheme, reference, protection date, note) with its certificate files, sees "Not recorded as protected" while no protection date is recorded, and every change is audited; tenants and landlords who can see the tenancy's rent can read the record and open its files. The managing side records and reverses deductions per property (management fee, repair, other). Any landlord's statement (the managing side) or their own (a landlord) shows, for up to 24 months, each of their properties with the rent received, the deductions and the net, worked out when opened, with reversed lines listed and left out of the totals, shared properties shown in full and marked, and a clear note that it is a record and not a payment. CSV exports of charges, payments, arrears and statement lines are limited to what the user can already see, escape spreadsheet formulas and are audited. The retention purge blanks deposit references and notes and deduction descriptions and reasons, and deletes deposit files.

**Architecture:** Migration `0022_deposits_statements` adds `tenancy_deposits` (one per tenancy) and `rent_deductions` (insert, reverse once, blank at purge), both agency-owned with forced row-level security, composite foreign keys, guards and no `DELETE` grant; makes deposit certificates a fourth evidence subject (`evidence_files.deposit_id`); and adds the permission `rent.statements`. New modules `app/rent/deposits.py`, `app/rent/deductions.py`, `app/rent/statements.py` and `app/rent/exports.py` sit behind new routes in `app/rent/router.py`; `app/evidence/files.py` registers the `deposit` subject; the `rent` family of `purge-applications` (`app/rent/daily.py`) gains the deposit and deduction purge and receives the document store. The React app gains the **Deposit** card on the tenancy page and My tenancy, and the **Finance** page (`/finance`: statements, deductions, exports), linked from **Rent**.

**Tech Stack:** As the 6a and 6b plans (Python 3.12, uv, FastAPI, SQLAlchemy 2 async, asyncpg, Alembic, Pydantic v2; pytest, testcontainers; React 18, Vite, TypeScript, TanStack Query, openapi-fetch, MSW, Vitest). No new dependencies (CSV uses the standard library `csv` module).

**Spec:** `docs/superpowers/specs/2026-12-21-rent-and-money-design.md` (approved, binding). Scope is part **6c** only: section 6 (6.1 deposits, 6.2 landlord statements, 6.3 exports; migration `0022_deposits_statements`), the 6c rows of section 3 ("Record a deposit", "View deposit record and certificate", "Deductions", "Statements", "Exports"), the 6c parts of section 7 (audit: deposit changed, export made; retention: blank references, notes and reasons, delete deposit files) and section 9 (CSV escaping and scope; the isolation matrix for every new route), and the accepted answers of section 11 (row 3: statements are not saved, they show when produced; row 4: shared properties in full, no ownership shares). Out of scope (spec section 6.1 and 10): deposit returns and deductions from a deposit (sub-project 9), PDF generation on the server, paying landlords, tax reports. House style and task shape follow `docs/superpowers/plans/2026-12-21-rent-reminders-00-overview.md`; the code as built for 6a, 6b and migration 0021 is the base.

**Base:** branch `rent-6c` (6a, 6b and migration `0021_scheduled_tenancy_end` merged; head `78e62dc`) plus the commit that adds these plans. Work on that branch.

## Plans and order

| Part | Plan | Produces | Depends on |
|---|---|---|---|
| 01 | `2026-12-22-deposits-statements-01-backend.md` | Migration 0022, deposits and their files, deductions, statements, exports, the retention purge, regenerated client types | - |
| 02 | `2026-12-22-deposits-statements-02-frontend.md` | The Deposit card, the Finance page (statements and deductions) and the exports | 01 |
| 03 | `2026-12-22-deposits-statements-03-runbook-verification.md` | Runbook section 20 and the local run; final verification | 02 |

Each task ends with working, tested software and its own commit, in the order below.

### All tasks

| ID | Task | Part | Depends on |
|---|---|---|---|
| B-1 | Migration 0022, models, the `deposit` evidence subject in the schema, factories | 01 | - |
| B-2 | Deposit records: read and save (API, audit, isolation matrix) | 01 | B-1 |
| B-3 | Deposit certificate files through the evidence pipeline (and the staged-file purge never touches them) | 01 | B-2 |
| B-4 | Deductions per property: record and reverse | 01 | B-1 |
| B-5 | Landlord statements and the landlord list | 01 | B-4 |
| B-6 | CSV exports (charges, payments, arrears, statement lines) | 01 | B-5 |
| B-7 | Retention: deposits, their files and deductions; the regenerated client types | 01 | B-3, B-6 |
| F-1 | The Deposit card: record, edit, files | 02 | B-7 |
| F-2 | The Finance page: landlord statements and deductions | 02 | F-1 |
| F-3 | Exports on the Finance page | 02 | F-2 |
| R-1 | Runbook: release notes, retention and the live run | 03 | F-3 |
| V-1 | Final verification | 03 | R-1 |

B-2 to B-6 are written in order (each one's diffs to `router.py`, `schemas.py` and the isolation matrix start from the previous task's state); B-4 does not use B-2 or B-3 code.

## Global Constraints

Every constraint of the earlier overviews still applies (`2026-12-11-foundation-00-overview.md` to `2026-12-21-rent-reminders-00-overview.md`). Every task implicitly includes the lines below.

- No em dashes in any file (use a hyphen or rephrase); UK English; no company names anywhere.
- Commits: Conventional Commits on branch `rent-6c`, each ending with exactly one trailer line, passed with `--trailer`: `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` (if a different model implements a task, put that model's name in the trailer instead). Keep git hooks on; a trailer a hook adds is fine. Never commit to `main`, never amend with hooks off; never push, merge, deploy, call AWS or run the live browser run.
- Run backend commands from `backend/`, frontend commands from `frontend/`, site commands from `public-site/`. Node: `export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"` first in every shell that runs `npm` or `npx`.
- Integration tests use the testcontainers fixtures in `backend/tests/conftest.py` (Docker must be running; the fixtures start their own containers and never touch a running Compose project) and are marked `pytestmark = pytest.mark.integration`. The test database is shared by the whole session and never truncated: tests make their own agencies, tenancies and users and assert on their own rows only. **Retention tests never run the rent family over every workspace at a moved clock**: they call `daily.rent_agency` for their own workspace (B-7).
- Backend gate for every backend task: `uv run ruff check . && uv run ruff format --check . && uv run mypy app` plus `uv run pytest -q --deselect tests/integration/test_deps.py::test_rotated_token_is_saved_even_if_the_request_is_cancelled` (known flaky; run with the rest in V-1). Frontend gate: `npm run lint && npm run typecheck && npm test`.
- The client types are regenerated once, in B-7, for every schema change of B-2 to B-7: `(cd backend && uv run python -m app.cli export-openapi --out ../frontend/openapi.json) && (cd frontend && npm run gen:api) && (cd public-site && npm run gen:api)`. Never edit `openapi.json` or `schema.d.ts` by hand.
- References, notes, scheme names, deduction descriptions, reasons, names and addresses never go into logs or audit metadata (ids, kinds, field names, dates, counts and amounts only). 6c sends no notifications and no email.
- **Edits.** New files are given in full. A change to an existing file is given as an **Edit**: a `Find` block that occurs exactly once in the file as the previous step left it, and a `Replace with` block; apply it with an exact find-and-replace (an editor or the agent's edit tool), in the order given. An Edit marked **(every occurrence)** replaces each occurrence. If a `Find` block is not found exactly once, stop: an earlier step was applied differently. Generated files are produced only by the command in B-7.
- Lock order wherever several rows are locked: property (`FOR SHARE`), tenancy (`FOR SHARE`, or `FOR UPDATE` where a write must run one at a time per tenancy, as the 6a setup does), then the record (rent account, deposit or deduction, `FOR UPDATE`). Every check is read again under the locks.
- "Today" is the date in Europe/London: `app.viewings.rules.london_today(now)` on the server, the same calendar day on the client (`Intl.DateTimeFormat` with `timeZone: "Europe/London"`).
- Money in the API is integer pence. In CSV files it is pounds with two decimals and no symbol (`1234.50`); dates are ISO (`2027-03-31`).

## What goes wrong with these features, and where this plan stops it

| Risk | How it is prevented | Tested in |
|---|---|---|
| A deposit read as a compliance judgement or a deadline | The only wording is "Not recorded as protected" (managing side) or "Not recorded" (others) while `protected_on` is empty; no date arithmetic; the card says a deposit is a record only | B-2; F-1 |
| A deposit changes the rent balance | Separate table, never read by `app.rent.ledger`, `figures` or the exports of charges and payments | B-2 ("the ledger is untouched") |
| An edit lost or unaudited | Saves of one tenancy run one at a time (tenancy `FOR UPDATE`); every save that changes something writes `rent.deposit` with the changed field names; a save with no change writes nothing | B-2 |
| Free text in audit or logs | Audit metadata built from ids, field names, amounts, `held_by` and booleans only; tests assert the reference, scheme name, note and description are absent | B-2, B-3, B-4, B-6 |
| Someone sees a deposit or certificate they should not | Every route goes through the tenancy resolver (`rent.view`); certificate downloads through the evidence subject `deposit`, whose visibility is the deposit's tenancy; isolation matrix rows for every route | B-2, B-3 matrix |
| A linked certificate deleted by the 24-hour staged-file purge | The staged purge's condition gains `deposit_id IS NULL`; a test runs the case purge after two days | B-3 |
| A deduction recorded twice | `UNIQUE (property_id, request_key)` and `INSERT ... ON CONFLICT DO NOTHING`; a refused insert is the 409 "This deduction has already been recorded" | B-4 (double submit) |
| A statement or export shows another landlord's or workspace's money | Landlords may name only themselves (else 404); the landlord's properties come from `property_landlords` in the active workspace (row-level security); exports filter through the property resolver; matrix and cross-workspace tests | B-5, B-6 |
| Totals include reversed lines | Reversed payments and deductions are returned with `reversed: true` and left out of every total, in the API and the CSV | B-5, B-6 |
| A statement read as a payment | The page and the CSV call it a record; "It does not mean money has been sent"; produced time shown; not saved | B-5; F-2 |
| CSV injection | Every text cell starting with `=`, `+`, `-`, `@`, a tab or a carriage return is prefixed with an apostrophe; numbers and dates the server writes are not text cells | B-6 (unit and API) |
| A huge export | 24 months at most and 50,000 rows at most (422 beyond) | B-6 |
| Retention leaves text or files behind | The `rent` family blanks deposit references and notes (files deleted first, a storage failure skips the deposit until the next run) and deduction descriptions and reasons; guards forbid any later change to a purged row | B-1 guards; B-7 |

## Decisions the plan made (spec silent, "proposed" or ambiguous)

| # | Ruling | Cost if wrong |
|---|---|---|
| D1 | **One deposit record per tenancy**, recorded on an `active` or `ended` tenancy only (as rent tracking, spec 4.1), by `rent.manage`. A draft's deposit is recorded once the tenancy is active. Enforced by the service (409) and a database insert guard. | Allowing drafts is one status list and the guard; tenants of a draft would then see it. |
| D2 | **Deposit fields.** Amount 1p to £1,000,000 (the rent ceiling); date received required, not in the future, at most 12 months before the tenancy started; `held_by` one of `scheme`, `landlord`, `agency`; scheme name required when held by a scheme and optional otherwise (an insured scheme protects money the landlord or agency holds); reference up to 100 characters; protection date optional, not in the future, not before the date received, allowed whoever holds the money; note up to 500 characters; no control characters. In a self-managed workspace the form does not offer "The agency", and the server refuses `agency` there with "Choose who holds the deposit". | Field rules only. |
| D3 | **"Not recorded as protected"** is shown only to the managing side (`unprotected_notice`), as the spec says; tenants and landlords see "Protected on: Not recorded". No deadline, no other wording. | One flag. |
| D4 | **Edits are last-save-wins** under the tenancy lock (no version check). Every save that changes something is audited as `rent.deposit` with `change` (`recorded` or `changed`), the changed field names, the amount, `held_by` and `protected` (true or false); a save that changes nothing is not audited. No change history is shown in the app (the audit log holds it). | An optimistic version check would need a field in the form (small). |
| D5 | **Deposit note** is visible to everyone who can see the record (as rent adjustment notes are); the form says so. | Hiding it from tenants and landlords is one line in `deposits._out`. |
| D6 | **Certificates** are evidence files of a new subject `deposit` (column `evidence_files.deposit_id`): photos or PDFs, cleaned and scanned as other evidence; up to 5 per upload and 10 per deposit; added by `rent.manage` once the deposit is recorded; opened by anyone who can see the deposit; not removable in 6c (the record keeps them; the retention purge deletes them). | Removal would need an unlink rule in the evidence guard (medium). |
| D7 | **New permission `rent.statements`** (id 46) for `agency_admin`, `agency_staff`, `owner_landlord` and `landlord`: statements, the landlord list and exports. Tenants lack it (403), matching spec section 3 ("Statements: No", "Exports: No" for tenants). | None if roles stay as they are. |
| D8 | **Deductions** belong to a property (spec 6.2), are recorded and reversed by `rent.manage` from the statement page, dated today or earlier and at most 6 years ago, with a description of up to 200 characters; never edited, reversed once with a reason (the rent entry rules). A request key makes a double submit harmless. Deductions are not shown to tenants. | Field rules only. |
| D9 | **Who is a landlord on a statement:** a person linked to the property now (`property_landlords`). A property they are no longer linked to is not on their statement (links have no history). The landlord list (`GET /rent/landlords`) gives the managing side every linked person, a landlord only themselves. | Keeping link history would need a new table (medium). |
| D10 | **Statement content:** payments (rent received, by date received, on any tenancy of the property), deductions (by date), per property and in total: received, deductions, net (may be negative). Charges, credits, extra charges and deposits are not on it. Not paged (it is a document); the CSV export covers long periods. | Adding charges is a section in `statements.build` and the page. |
| D11 | **Period:** `from` and `to` query parameters, by default the first of the current month to today; `to` not after today; `from` not after `to`; at most 24 months (`to` before the same day 24 months after `from`, month ends as in the rent schedule). The same rule for exports. | Rules only. |
| D12 | **Shared properties:** "Shared with other landlords" when the property has more than one linked landlord now; the property appears in full on each statement (spec 11, row 4). | None. |
| D13 | **Produced at** is the server time the statement was worked out; the page shows it with "This statement is a record. It does not mean money has been sent." Opening a statement is not audited (reading the ledger is not either); exporting it is. | Auditing views is one call. |
| D14 | **Statement privacy:** a landlord asking for another landlord's statement gets 404 `landlord not found` (as for a record of another workspace). Statement lines carry the receipt number, method and lead tenant name, never a payment reference or a note. | One field. |
| D15 | **Exports:** four CSVs. Charges (charges, opening amounts owed and extra charges, by due date), payments (by date received, with receipt number, method and reference), arrears on a date (per tracked tenancy with arrears: live charges and extra charges due before that date, minus live payments and credits dated on or before it; for today this is the rent page's figure apart from credits dated in the future), statement lines (one landlord). Scope: the whole workspace for the managing side, their own properties for a landlord; an optional `property_id` goes through the property resolver (404 otherwise). At most 50,000 rows. Deposits are not exported (spec 6.3 lists the four). | Another export is one function and one route. |
| D16 | **CSV format:** UTF-8 with a byte order mark (spreadsheets open it with the right characters), CRLF line ends, one header row, ISO dates, pounds with two decimals and no symbol, `Yes`/`No`. A text cell starting with `=`, `+`, `-`, `@`, tab or carriage return is prefixed with `'`. Numbers and dates the server writes are not escaped (a negative net stays a number). Downloaded as an attachment with `Cache-Control: no-store`. | Format only. |
| D17 | **Audit:** `rent.deposit` (D4), `rent.deposit_files` (`deposit_id`, `files`), `rent.deduction` and `rent.deduction_reverse` (`property_id`, `category`, `amount_pence`), `rent.export` (`kind`, `rows`, `from`, `to` or `on`, and `property_id` or `landlord_id` when given), `rent.deposit_purge` (`deposits_purged`, `files_deleted`) and `rent.deduction_purge` (`deductions_purged`) from the job. Upload and download of files keep their `evidence.upload` and `evidence.download` rows. | Small. |
| D18 | **Retention** (spec 7, proposed 6 years, `rent_retention_years`): a deposit is purged once its tenancy ended before the cut-off and neither the record nor any of its files changed since; the purge deletes its files (first; a storage failure leaves the deposit for the next run), blanks the reference and the note, keeps amount, dates, `held_by` and scheme name. A deduction is purged once it was recorded, and reversed if it was, before the cut-off: description and reason blanked. Both run in the `rent` family, which now receives the document store; output gains `rent_deposits_purged` and `rent_deductions_purged`. | Another rule is one query each. |
| D19 | **Routes and permissions** (all under `/api/v1`): `GET`/`PUT /tenancies/{id}/deposit` (`rent.view`/`rent.manage`), `POST /tenancies/{id}/deposit/files/presign` and `POST /tenancies/{id}/deposit/files` (`rent.manage`), `POST /properties/{id}/rent-deductions` and `POST /rent-deductions/{id}/reverse` (`rent.manage`), `GET /rent/landlords` (`rent.statements`, no record id: `AGENCY_SCOPED_EXEMPT`), `GET /rent/statements/{landlord_id}` and `GET /rent/statements/{landlord_id}/export` (`rent.statements`), `GET /rent/exports/charges`, `/payments`, `/arrears` (`rent.statements`, `AGENCY_SCOPED_EXEMPT`, property filter through the resolver). Writes use the `rent-write` rate limit, exports a new `rent-export` bucket. The evidence routes also accept `rent.view`. | Small. |
| D20 | **Screens:** the **Deposit** card on the tenancy page (active and ended tenancies) and on My tenancy; the **Finance** page at `/finance` (it replaces "Coming soon"; the landlord's existing Finance tab and sidebar entry and the agency sidebar's Finance entry reach it, now behind `rent.statements`; the owner's sidebar gains Finance), linked from **Rent** for the managing side as "Landlord statements and exports". Statements print through the browser (spec 6.2). | Placement only. |
| D21 | **Erasure:** nothing new to erase; an erased landlord or recorder shows as "Erased person". Deposits and deductions hold no person's text. | None. |
| D22 | Messages the spec does not give were written by the plan (see Shared contracts). | Wording only. |
| D23 | **Linking a staged file** to a record checks "linked to no record" through the file's own subject column (generalised in `evidence.files.link`), instead of a fixed list of columns; `FileRow` gains `deposit_id`. The staged-file purge leaves deposit files alone. | A missed column would let a file be linked twice: covered by the guard and a test. |
| D24 | **`run_rent` and `rent_agency` take an optional `store`** (default `None`, so existing callers and tests keep working). Without a store, deposits that have files are skipped and retried; the rest of the purge runs. The CLI passes the store it already builds. | A job run without storage leaves old deposits for later (logged). |
| D25 | **The landlord list** (`GET /rent/landlords`) shows an erased landlord as "Erased person" with their properties, so their statements stay reachable for the records. | One label. |

## Shared contracts

### Database (migration `0022_deposits_statements.py`)

- `tenancy_deposits(id PRIMARY KEY DEFAULT gen_random_uuid(), agency_id, tenancy_id UNIQUE, amount_pence, received_on, held_by, scheme_name, reference, protected_on, note, created_by, created_at, updated_by, updated_at, purged_at)`: checks amount 1 to 100,000,000; `held_by IN ('scheme', 'landlord', 'agency')`; text lengths 100, 100, 500; `tenancy_deposits_scheme` (a scheme name when held by a scheme); `tenancy_deposits_protected` (`protected_on >= received_on`); `tenancy_deposits_text` (no whitespace-only text); `tenancy_deposits_text_purge` (purged: reference and note blank). Guards: `tenancy_deposits_insert_guard` ("a deposit is recorded only on an active or ended tenancy"), `tenancy_deposits_guard` ("a deposit record keeps its tenancy and creator", "a purged deposit record never changes"). Runtime grants: `SELECT`, `INSERT`, `UPDATE (amount_pence, received_on, held_by, scheme_name, reference, protected_on, note, updated_by, updated_at, purged_at)`.
- `rent_deductions(id PRIMARY KEY DEFAULT gen_random_uuid(), agency_id, property_id, dated_on, category, description, amount_pence, request_key, created_by, created_at, reversed_at, reversed_by, reversal_reason, purged_at)`: `category IN ('management_fee', 'repair', 'other')`; `UNIQUE (property_id, request_key)`; checks as `rent_entries` (description required unless purged; reversal fields together; purged text blank). Guard `rent_deductions_guard` ("a deduction is never edited", "a deduction is reversed once", "a reversal reason is written once", "a deduction is not reversed and purged at once", "a purged deduction never changes"). Runtime grants: `SELECT`, `INSERT`, `UPDATE (reversed_at, reversed_by, reversal_reason, description, purged_at)`.
- Both tables: composite foreign keys (`(agency_id, tenancy_id)` to `tenancies`, `(agency_id, property_id)` to `properties`), `UNIQUE (agency_id, id)`, row-level security enabled and forced, policy `agency_isolation`, no `DELETE`.
- `evidence_files`: `subject_type` gains `deposit`; new column `deposit_id` with foreign key `(agency_id, deposit_id)` to `tenancy_deposits`; `evidence_subject` gains "only a `deposit` file has a `deposit_id`, and a `deposit` file names its tenancy"; the evidence guard sets the deposit link once; the staged index excludes deposit files; runtime grant `UPDATE (deposit_id)`.
- Permission 46 `rent.statements` ("See landlord statements and export rent records") for `agency_admin`, `agency_staff`, `owner_landlord`, `landlord`.

### API (`/api/v1`)

| Method and path | Permission | Answer | Refusals |
|---|---|---|---|
| `GET /tenancies/{tenancy_id}/deposit` | `rent.view` | `DepositOut` | 404 `tenancy not found` |
| `PUT /tenancies/{tenancy_id}/deposit` | `rent.manage` | `DepositOut` | 404; 409 not active or ended, purged; 422 fields |
| `POST /tenancies/{tenancy_id}/deposit/files/presign` | `rent.manage` | `EvidencePresignOut` | 404; 409 record first, purged; 422 size |
| `POST /tenancies/{tenancy_id}/deposit/files` | `rent.manage` | `DepositOut` | 404; 409 record first, purged; 422 `file_ids` |
| `POST /properties/{property_id}/rent-deductions` | `rent.manage` | `DeductionOut` (201) | 404 `property not found`; 409 twice; 422 fields |
| `POST /rent-deductions/{deduction_id}/reverse` | `rent.manage` | `DeductionOut` | 404 `deduction not found`; 409 reversed, purged; 422 `reason` |
| `GET /rent/landlords` | `rent.statements` | `list[LandlordOut]` (`user_id`, `name`, `properties`) | 403 |
| `GET /rent/statements/{landlord_id}?from&to` | `rent.statements` | `StatementOut` | 404 `landlord not found`; 422 period |
| `GET /rent/statements/{landlord_id}/export?from&to` | `rent.statements` | `text/csv` | as above; 422 rows |
| `GET /rent/exports/charges?from&to&property_id` | `rent.statements` | `text/csv` | 404 `property not found`; 422 period, rows |
| `GET /rent/exports/payments?from&to&property_id` | `rent.statements` | `text/csv` | as above |
| `GET /rent/exports/arrears?on&property_id` | `rent.statements` | `text/csv` | 404; 422 `on`, rows |

`DepositOut`: `tenancy_id`, `tenancy_status`, `recorded`, `purged`, `amount_pence`, `received_on`, `held_by`, `scheme_name`, `reference`, `protected_on`, `note` (null or empty until recorded), `unprotected_notice`, `updated_by` (a name; "Agent" or "Owner" for tenants), `updated_at`, `today`, `earliest_received_on`, `files` (`FileOut`), `can_record`, `can_edit`, `can_add_files`.

`DeductionOut`: `id`, `property_id`, `dated_on`, `category`, `description`, `amount_pence`, `recorded_by`, `recorded_at`, `reversed`, `reversed_at`, `reversed_by`, `reversal_reason`, `can_reverse`.

`StatementOut`: `landlord_id`, `landlord_name`, `workspace_name`, `period_from`, `period_to`, `produced_at`, `properties` (`StatementPropertyOut`: `property_id`, `address`, `shared`, `payments` (`StatementPaymentOut`: `id`, `tenancy_id`, `received_on`, `receipt_number`, `method`, `lead_tenant_name`, `amount_pence`, `reversed`), `deductions`, `received_pence`, `deductions_pence`, `net_pence`), `received_pence`, `deductions_pence`, `net_pence`, `can_add_deduction`.

### CSV columns

- Charges: `Due date, Property, Lead tenant, Type, Amount (GBP), Reversed` (types "Rent due", "Owed before tracking", "Extra charge"). File `rent-charges-<from>-to-<to>.csv`.
- Payments: `Date received, Receipt, Property, Lead tenant, Method, Reference, Amount (GBP), Reversed`. File `rent-payments-<from>-to-<to>.csv`.
- Arrears: `Property, Lead tenant, Tenancy status, Arrears on <date> (GBP)`. File `rent-arrears-<date>.csv`.
- Statement: `Property, Shared with other landlords, Line, Date, Details, Amount (GBP), Reversed, In totals`; lines "Rent received" and "Deduction", then per property "Total received", "Total deductions", "Net", then "Total received, all properties", "Total deductions, all properties", "Net, all properties". File `landlord-statement-<from>-to-<to>.csv`.

### Messages, verbatim

Deposits, 422: "Enter an amount between £0.01 and £1,000,000" (`amount_pence`), "Enter the date the deposit was received", "A deposit cannot be dated in the future", "Enter a date on or after {d Mon YYYY}" (`received_on`), "Choose who holds the deposit" (`held_by`), "Enter the scheme name", "Enter up to 100 characters" (`scheme_name`, `reference`), "A protection date cannot be in the future", "The protection date cannot be before the deposit was received" (`protected_on`), "Enter up to 500 characters" (`note`), "Remove any control characters". 409: "A deposit can only be recorded on an active or ended tenancy", "Record the deposit first", "This deposit record was removed under the retention policy". Files, 422: "You can add up to 5 files at a time", "This deposit already has the maximum of 10 files", and the evidence pipeline's own messages.

Deductions, 422: "Choose what the deduction is for" (`category`), "Choose a date", "A deduction cannot be dated in the future", "Enter a date on or after {d Mon YYYY}" (`dated_on`), "Describe the deduction", "Enter up to 200 characters" (`description`), 6a's amount, reason and "Reload the page and try again" messages. 409: "This deduction has already been recorded", "This deduction is already reversed", "This deduction was removed under the retention policy".

Statements and exports, 422 (location `query`): "Choose an end date on or before today" (`to`), "The start date must be on or before the end date" (`from`), "Choose a period of up to 24 months" (`to`), "Choose a date on or before today" (`on`), "This export has more than 50,000 rows. Choose a shorter period." (`to` or `on`). 404: "landlord not found".

Page text: "Not recorded as protected"; "A deposit is a record only: it does not change the rent balance."; "Shared with other landlords"; "This statement is a record. It does not mean money has been sent."

### Audit actions

See D17. Targets: `tenancy` (deposit actions), `rent_deduction` (deduction actions), `agency` (exports).

### Commands

`python -m app.cli purge-applications`: the `rent` family receives the document store and prints two new keys after `rent_accounts_purged`: `rent_deposits_purged`, `rent_deductions_purged`.

### Frontend

`TenancyDepositCard` (query key `["tenancy", id, "deposit"]`) on `TenancyDetail` (active and ended) and `MyTenancy`; `/finance` renders `FinancePage` (statements under `["rent", "statement", landlord, from, to]`, landlords under `["rent", "landlords"]`, `ExportsCard`); `RentList` links to `/finance`; `src/lib/download.ts` saves a downloaded file. Fixtures gain `rent.statements` for agency roles, owners and landlords.

## Repository file map (new and changed)

- Backend new: `backend/migrations/versions/0022_deposits_statements.py`, `backend/app/rent/{deposits,deductions,statements,exports}.py`; tests `backend/tests/unit/test_rent_exports.py`, `backend/tests/integration/test_rent_deposits_{schema,api,files_api,retention}.py`, `backend/tests/integration/test_rent_deductions_api.py`, `backend/tests/integration/test_rent_statements_api.py`, `backend/tests/integration/test_rent_exports_api.py`.
- Backend changed: `app/rent/{models,schemas,router,daily}.py`, `app/evidence/{models,files,router}.py`, `app/cases/retention.py`, `app/cli.py`; tests `factories.py`, `test_reference_data.py`, `test_retention.py`, `test_marketplace_reports.py`, `tests/isolation/test_isolation_matrix.py`.
- Frontend new: `frontend/src/pages/rent/{deposit.ts,DepositCard.tsx,statements.ts,FinancePage.tsx,DeductionDialogs.tsx,ExportsCard.tsx}`, `frontend/src/lib/download.ts`, tests `frontend/src/pages/rent/{deposit,finance,exports}.test.tsx`. Changed: `pages/tenancies/{TenancyDetail,MyTenancy}.tsx`, `pages/rent/RentList.tsx`, `routes.tsx`, `layout/nav.ts`, `layout/layout.test.tsx`, `test/fixtures.ts`, `test/handlers.ts`; generated `openapi.json`, `src/api/schema.d.ts`, `public-site/src/api/schema.d.ts`.
- Docs: `docs/runbooks/dev-setup.md` (section 20, and section 18's known limits), `docs/runbooks/local-dev.md` ("Trying deposits, statements and exports locally").

## How these plans were checked

The plans were written from the code at `78e62dc` (rent 6a and 6b as built, migration 0021, the evidence pipeline of 8a and 8b, the isolation matrix) and checked against spec sections 3, 6, 7, 9 and 11 line by line (see the self-review at the end of part 03). Unlike the 6b plans, the code blocks here were **not** built and replayed on a scratch clone before the plans were committed: the executor must treat each task's "Run them and see them fail" and gate steps as the first real run, and fix any defect in the task that owns the file with its own commit. Expected failure messages are given as the kind of failure, not as exact counts.
