# Deposits, landlord statements and exports (Sub-project 6c) Implementation Plan - Part 03: Runbook and verification

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The operator knows what 6c changes, how to try it and how to roll it back; the whole change is verified against the spec.

**Architecture:** R-1 writes the runbook from the code as built; V-1 runs every gate on the finished branch and checks the spec line by line.

**Tech Stack:** See `2026-12-22-deposits-statements-00-overview.md`.

**Spec:** `docs/superpowers/specs/2026-12-21-rent-and-money-design.md`, part 6c. The overview's Global Constraints, Decisions (D1 to D25) and Shared contracts apply to every task here.

---

### Task R-1: Runbook: deposits, statements and exports release notes and the live run

Section 20 of `docs/runbooks/dev-setup.md` says what the release changes, who sees what, the files, the exports, the
daily job, erasure, the rollback and the known limits; section 18's known limits point to it. `docs/runbooks/local-dev.md`
gains "Trying deposits, statements and exports locally", the live check (agents do not run it).

**Files:**

- Modify: `docs/runbooks/dev-setup.md`
- Modify: `docs/runbooks/local-dev.md`

**Interfaces:**

- Consumes: every earlier task (the names of buttons, messages, keys and audit actions must match them; if a task
  changed a name while being built, use the built name and say so in the commit message).
- Produces: nothing other tasks use.

- [ ] **Step 1: Point section 18 at the new section**

Edit `docs/runbooks/dev-setup.md`:

Find:

```markdown
- **Known limits:** reminders are section 19 (6b); no deposits, statements or exports (6c) yet. A rent change needs a new tenancy.
```

Replace with:

```markdown
- **Known limits:** reminders are section 19 (6b); deposits, statements and exports are section 20 (6c). A rent change needs a new tenancy.
```

- [ ] **Step 2: Write section 20**

Edit `docs/runbooks/dev-setup.md` (insert before "## Cost control (dev)"):

Find:

```markdown
  `docs/runbooks/local-dev.md` on `https://dev.<domain>`.

## Cost control (dev)
```

Replace with:

````markdown
  `docs/runbooks/local-dev.md` on `https://dev.<domain>`.

## 20. Deposits, statements and exports (sub-project 6c)

What changes: migration `0022` adds `tenancy_deposits` (one deposit record per tenancy) and `rent_deductions`
(management fees, repairs and other amounts taken from a landlord's statement), both with row-level security and no
`DELETE` for the runtime role. Evidence files gain the subject `deposit` (column `deposit_id`) for certificates. The
permission `rent.statements` (id 46) is added for agency admins, staff, workspace owners and landlords; tenants and
applicants get none. The normal deploy runs the migration (3d and 3e). No infrastructure change: no new setting,
bucket, queue or email. The app records deposits and money received; it never takes, holds or sends money, and a
statement does not mean money has been sent.

- **Deposit record** (tenancy page and My tenancy, **Deposit** card): amount, date received, who holds it (a scheme,
  the landlord, or the agency; not the agency in a self-managed workspace), the scheme name (required when a scheme
  holds it), an optional reference, protection date and note. Recorded and changed by `rent.manage` on an active or
  ended tenancy; seen by everyone who can see the tenancy, the note included. "Not recorded as protected" shows to the
  managing side only; tenants and landlords read "Protected on: Not recorded". There is no deadline or compliance
  check. A deposit is a record only: it does not change the rent balance. Saves are last-save-wins and audited as
  `rent.deposit` with the changed field names, the amount, who holds it and whether it is protected (never the
  reference or the note).
- **Certificates:** photos or PDFs added on the card once the deposit is recorded, up to 5 at a time and 10 per
  deposit, cleaned and virus-scanned like other evidence (audited as `rent.deposit_files`, plus the usual
  `evidence.upload` and `evidence.download`). They cannot be removed in the app; the retention purge deletes them.
- **Landlord statements** (**Finance**, `/finance`): for one landlord and a period (by default the first of this month
  to today, at most 24 months, not after today): per property, the rent received (receipt number, method, lead tenant;
  never a payment reference or a note) and the deductions, with totals and the net (which may be negative). Reversed
  lines stay, marked, and do not count. A property with more than one linked landlord is marked "Shared with other
  landlords" and shown in full on each statement. The managing side picks any linked landlord; a landlord sees only
  their own (another landlord's is "not found"). Statements are worked out when opened, never saved, and printed
  through the browser. Opening one is not audited.
- **Deductions** are added and reversed (once, with a reason) by `rent.manage` from the statement, dated today or up to
  6 years back, with a description of up to 200 characters; never edited; tenants never see them. Audited as
  `rent.deduction` and `rent.deduction_reverse` with the property, category and amount only.
- **Exports** (CSV, on **Finance**): charges and payments for a period, arrears on a date, and the statement shown.
  The managing side exports the whole workspace; a landlord only their own properties. At most 50,000 rows and 24
  months (a larger one is refused with "This export has more than 50,000 rows. Choose a shorter period."). Files are
  UTF-8 with a byte order mark, amounts in pounds without a symbol, and any text cell starting with `=`, `+`, `-`,
  `@`, a tab or a carriage return is prefixed with `'` so spreadsheets do not run it as a formula. Each export is
  audited as `rent.export` with its kind, row count and period (never the contents). Exports share their own rate
  limit bucket `rent-export` (the sign-in rate, `PP_RATE_LIMIT_AUTH_PER_MINUTE`).
- **Daily job:** the `rent` family of `purge-applications` now also purges, `PP_RENT_RETENTION_YEARS` (6) after the
  tenancy ended and nothing about the deposit changed: the certificate files are deleted from storage first (a storage
  failure leaves the deposit for the next run), then the reference and the note are blanked; amount, dates, who held
  it and the scheme name stay. Deductions recorded (and reversed, if they were) before the cut-off lose their
  description and reason. Audited as `rent.deposit_purge` and `rent.deduction_purge` with counts only. Output gains
  `rent_deposits_purged` and `rent_deductions_purged` after `rent_accounts_purged`.
- **Erasure:** nothing new to erase: deposits and deductions hold no person's text. An erased landlord or recorder
  shows as "Erased person", and an erased landlord's statements stay reachable for the managing side.
- **Downgrade:** rolling back migration `0022` drops every deposit record and deduction, the deposit subject of
  evidence files (it deletes the deposit files' rows; their objects stay in the bucket) and the permission. Do not
  roll back after real use without a database snapshot.
- **Known limits:** no deposit return or dispute workflow; certificates cannot be removed; a landlord no longer linked
  to a property loses it from their statements (links have no history); statements are not emailed or saved; exports
  are CSV only.
- **Live check:** after the first deploy that includes this release, follow "Trying deposits, statements and exports
  locally" in `docs/runbooks/local-dev.md` on `https://dev.<domain>`.

## Cost control (dev)
````

Before committing, check the downgrade sentence against B-1's `DOWNGRADE` list as built.

- [ ] **Step 3: Write the local check**

Edit `docs/runbooks/local-dev.md`:

Find:

```markdown
## Using the dev S3 bucket from your laptop
```

Replace with:

```markdown
## Trying deposits, statements and exports locally

The agency records a deposit, the tenant and the landlord read it, the agency adds a deduction, and the landlord opens
and downloads their statement. This is the live check for sub-project 6c; agents do not run it.

1. Have an active tenancy tracked as in "Trying rent tracking locally", with a tenant and a landlord who have
   accounts, and at least one payment recorded this month.
2. As the agency admin, open the tenancy. The **Deposit** card reads "No deposit recorded". Choose **Record the
   deposit**, enter an amount, keep today's date, choose "A deposit protection scheme", type a scheme name and a
   reference, leave **Protected on** empty and choose **Save**: the card shows the record and "Not recorded as
   protected".
3. Under **Add certificate files** pick a PDF, wait for it to be checked, then choose **Add to the deposit**: it is
   listed under the certificate files and opens.
4. As the tenant, open **My tenancy**: the deposit shows with "Protected on: Not recorded" and the certificate, with
   no **Edit**. As the landlord, the tenancy page shows the same.
5. As the admin, open **Rent**, follow **Landlord statements and exports**, choose the landlord: the statement lists
   the payment with its receipt number, "This statement is a record. It does not mean money has been sent." and the
   time it was produced. Choose **Add a deduction**, pick "Management fee", enter an amount and a description and
   choose **Add deduction**: the net goes down. Reverse it with a reason: it stays, marked "Reversed", and the net
   goes back.
6. Under **Exports**, download the payments for this month and open the file in a spreadsheet: the payment is there,
   amounts in pounds. Record a payment whose reference starts with `=` first if you want to see it kept as text.
7. As the landlord, open **Finance**: only their own statement shows, with no **Add a deduction**; **Download as CSV**
   saves it, and **Print** opens the browser's print dialog.
8. In the audit log (as the admin), the actions `rent.deposit`, `rent.deposit_files`, `rent.deduction`,
   `rent.deduction_reverse` and `rent.export` are listed, none of them with a reference, a note or a description.

## Using the dev S3 bucket from your laptop
```

- [ ] **Step 4: Check the names against the code**

Run:

```bash
grep -rn "Record the deposit\|Add certificate files\|Add to the deposit\|Landlord statements and exports\|Add a deduction\|Download as CSV\|Not recorded as protected" frontend/src/pages/rent | wc -l
grep -n "rent_deposits_purged\|rent_deductions_purged" backend/app/cli.py
grep -n "rent.deposit_purge\|rent.deduction_purge\|rent.export\|rent.deposit_files" backend/app/rent/*.py | wc -l
```

Expected: the first count is at least 7; both keys are printed; the audit actions exist. Fix the runbook (not the
code) where a name differs.

- [ ] **Step 5: Commit**

```bash
git add docs/runbooks/dev-setup.md docs/runbooks/local-dev.md
git commit -m "docs(runbook): deposits, statements and exports (6c) release notes and live check" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task V-1: Final verification

Nothing new is written here; every check must pass before 6c is called finished. A failure goes back to the task
that owns the file, with its own fix commit (never an amend).

**Files:** none changed.

**Interfaces:** Consumes every earlier task.

- [ ] **Step 1: Backend gate, including the known flaky test**

```bash
cd backend
uv run ruff check . && uv run ruff format --check . && uv run mypy app
uv run pytest -q
```

Expected: all checks clean; the whole suite passes. If
`test_rotated_token_is_saved_even_if_the_request_is_cancelled` fails, run it alone three times; it passes on its own
and is not part of 6c.

- [ ] **Step 2: Migrations go down and up again**

```bash
cd backend
uv run pytest -q tests/integration/test_migrations_roundtrip.py tests/integration/test_models_match_migrations.py
```

Expected: pass (0022 downgrades to 0021 and upgrades again; the models match the migrations).

- [ ] **Step 3: Generated types are up to date**

```bash
export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"
(cd backend && uv run python -m app.cli export-openapi --out ../frontend/openapi.json) && (cd frontend && npm run gen:api) && (cd public-site && npm run gen:api)
git status --porcelain frontend public-site
```

Expected: no output from `git status` (nothing changed).

- [ ] **Step 4: Frontend, site and infra gates**

```bash
export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"
(cd frontend && npm run lint && npm run typecheck && npm test && npm run build)
(cd public-site && npm run lint && npm run typecheck && npm test)
(cd infra && uv run ruff check . && uv run ruff format --check . && uv run mypy pp_infra && uv run pytest -q)
```

Expected: all pass (the frontend gains three test files; infra is unchanged).

- [ ] **Step 5: House rules over the whole change**

```bash
BASE=$(git log -1 --format=%H -- docs/superpowers/plans/2026-12-22-deposits-statements-00-overview.md)
git diff --stat $BASE..HEAD | tail -1
git diff $BASE..HEAD | grep -c $'\xe2\x80\x94'
git diff $BASE..HEAD -- backend/app | grep -n "log\.\(info\|warning\|error\)\|logger\." || true
git diff $BASE..HEAD -- backend/app | grep -n "metadata=" || true
git log --format="%s%n%b" $BASE..HEAD | grep -c "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

Expected: no em dashes (`0`); no new log line that writes a reference, a note, a description, a name, an address or
an amount; every new audit `metadata=` holds only the keys of D17 (review each line listed); the trailer count equals
the number of commits since the plan commit (11 task commits plus any fix commits).

- [ ] **Step 6: The spec, line by line**

Tick each row only after finding the test that proves it (file and test name in the hand-over):

| Spec | Requirement | Task and test |
|---|---|---|
| 3 | Record deposit: managing only; tenant and landlord view deposit and certificate | B-2 `test_rent_deposits_api.py` (roles), B-3 files test, F-1 `deposit.test.tsx` |
| 3 | Deductions: managing only; statements: any landlord, their own; tenants no | B-4, B-5 (`landlord not found`, tenant 403), F-2 `finance.test.tsx` |
| 3 | Exports: workspace or own properties; tenants no | B-6 `test_rent_exports_api.py` |
| 6.1 | Amount, date received, scheme, reference, protection date, certificate upload | B-1, B-2, B-3 |
| 6.1 | "Not recorded as protected", no compliance claim | B-2 (`unprotected_notice`), F-1 |
| 6.1 | A deposit is not part of the rent balance | B-2 `test_the_managing_side_records_and_edits_a_deposit_and_others_read_it` (ledger unchanged), F-1 text |
| 6.2 | Per landlord and period: rent received, deductions, net, per property | B-5 |
| 6.2 | Deductions recorded, never edited, reversed with a reason | B-1 guards, B-4 |
| 6.2 | Shared properties shown in full and marked (11, row 4) | B-5 shared test, F-2 |
| 6.2 | Printable; "a record, not money sent" | F-2 |
| 6.3 | CSV of charges, payments, arrears, statement lines | B-6 |
| 6.3 | Formula escaping | B-6 `tests/unit/test_rent_exports.py` |
| 7 | Every change and every export audited, without text | B-2 to B-6 audit assertions, Step 5 above |
| 7 | Retention: blanking, deposit file deletion, counts in output | B-7 `test_rent_deposits_retention.py`, `test_retention.py` |
| 9 | Isolation: every new record endpoint in the matrix | B-2 to B-6 matrix rows; `tests/isolation/test_isolation_matrix.py` |
| 11 | Rows 3 and 4 as accepted | B-2 (D3), B-5 (D12) |

- [ ] **Step 7: Hand over**

Report the commits, the test counts, any row of Step 6 that needed a fix commit, and that the live run ("Trying
deposits, statements and exports locally" on dev) is left to the owner. Do not push, merge or deploy.
