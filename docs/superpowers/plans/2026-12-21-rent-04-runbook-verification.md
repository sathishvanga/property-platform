# Rent tracking (Sub-project 6a) Part 04: Runbook and verification

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Read `2026-12-21-rent-00-overview.md` first: its Global Constraints, decisions and shared contracts apply to every task here.

**Spec:** `docs/superpowers/specs/2026-12-21-rent-and-money-design.md` (binding; part 6a only).

6a has no infrastructure task: the daily charges and the retention blanking run inside the existing `purge-applications` job, and nothing is emailed. The infra gate still runs in V-1.

### Task R-1: Runbook: rent tracking release notes, settings, the daily job, erasure and the live run

Section 18 of the dev runbook (what changes, no infrastructure change, settings, charges, the daily job, erasure, downgrade, known limits, live check) and "Trying rent tracking locally" (setup with an amount owed, a part payment, a reversal and its cancelled receipt, a credit, the list and Home, the tenant's view, ending the tenancy). The live run is the owner's; agents do not run it.

**Files:**

- Modify: `docs/runbooks/dev-setup.md`
- Modify: `docs/runbooks/local-dev.md`

**Interfaces:** none.

- [ ] **Step 1: Implement**

Diff for `docs/runbooks/dev-setup.md`:

````diff
diff --git a/docs/runbooks/dev-setup.md b/docs/runbooks/dev-setup.md
index f83c876..d1c9c58 100644
--- a/docs/runbooks/dev-setup.md
+++ b/docs/runbooks/dev-setup.md
@@ -918,6 +918,39 @@ whether a visit may go ahead.
 - **Live check:** after the first deploy that includes this release, follow "Trying inspections locally" in
   `docs/runbooks/local-dev.md` on `https://dev.<domain>` with real inboxes and a phone.
 
+## 18. Rent tracking (sub-project 6a)
+
+What changes: migration `0019` adds `rent_accounts` (one per tenancy) and `rent_entries` (the ledger: charges, opening
+balances, payments, extra charges and credits), both with row-level security; neither can be deleted by the runtime
+role, and an entry is never edited: it can only be reversed once, with a reason. The reference counters gain receipt
+numbers (`RCT-00001`), and the permissions `rent.view` and `rent.manage` are added (ids 44 and 45; `rent.view` for
+agency admins, staff, workspace owners, landlords and tenants, `rent.manage` for the managing side only; applicants
+get none). The normal deploy runs the migration (3d and 3e). No infrastructure change: the daily charges and the
+retention blanking run inside the existing `purge-applications` job, and nothing is emailed. The app records rent due
+and received; it never takes, holds or sends money, and "arrears" only means "due and not recorded as received".
+
+- **Settings** (optional, default shown): `PP_RENT_RETENTION_YEARS` (6). Rent writes are limited per IP like sign-in
+  (`PP_RATE_LIMIT_AUTH_PER_MINUTE`, bucket `rent-write`). The retention period is subject to legal advice.
+- **Charges:** created up to 35 days ahead when tracking is set up and by the daily job, never twice for one due date.
+  Monthly charges keep the first due date's day (the 31st becomes the last day of a shorter month); weekly ones fall
+  every 7 days. When a tenancy ends, charges due after its end date are reversed ("The tenancy ended", audited as
+  `rent.end_reversal`). A charge reversed by hand is not created again.
+- **Daily job** (spec section 7 of `docs/superpowers/specs/2026-12-21-rent-and-money-design.md`): the new family
+  `rent` runs after `inspections`, one transaction per workspace. It creates the day's charges (audited as
+  `rent.charges` with counts), then blanks the references, notes and reversal reasons of rent records 6 years after the
+  later of the tenancy's end and the last entry recorded or reversed, keeping amounts, dates and rows (audited as
+  `rent.purge`). A purged rent record is read-only. Output gains `rent_charges_created` and `rent_accounts_purged`.
+- **Erasure:** rent records stay until retention ends and the person shows as "Erased person"; the person page says
+  "Rent records of their tenancy are kept until <date>, then their references and notes are removed". Arrears do not
+  block erasure.
+- **Downgrade:** rolling back migration `0019` drops every rent account and entry and the receipt counters. Do not roll
+  back after real use without a database snapshot.
+- **Known limits:** no reminders, deposits, statements or exports yet (6b and 6c). A rent change needs a new tenancy.
+  Part periods are not calculated: record a credit or an extra charge with a reason. Tenants lose access to their
+  receipts when the tenancy ends, as with the rest of the tenancy.
+- **Live check:** after the first deploy that includes this release, follow "Trying rent tracking locally" in
+  `docs/runbooks/local-dev.md` on `https://dev.<domain>`.
+
 ## Cost control (dev)
 
 Roughly USD 90-130 per month, mostly NAT gateway, ALB and RDS. Out of hours:
````

Diff for `docs/runbooks/local-dev.md`:

````diff
diff --git a/docs/runbooks/local-dev.md b/docs/runbooks/local-dev.md
index 49c31a8..7162487 100644
--- a/docs/runbooks/local-dev.md
+++ b/docs/runbooks/local-dev.md
@@ -305,6 +305,33 @@ scheduled. The later tenant steps use a second inspection, scheduled from the te
 Running the retention purge by hand also blanks inspections past their retention and removes inspection photos not used in
 any draft or version 7 days after upload (output `inspections_purged`, `unused_inspection_files_purged`).
 
+## Trying rent tracking locally
+
+The agent sets up rent tracking on a tenancy, records a part payment, reverses a payment recorded in error, and the
+tenant reads the ledger and a receipt. This is the live check for sub-project 6a; agents do not run it. Nothing is
+emailed in 6a. The receipt numbers below assume a workspace with no earlier receipts.
+
+1. Have an active tenancy whose tenant has an account (see "Trying agreements locally"). As the agency admin, open the
+   tenancy: the **Rent** card reads "Rent not tracked". Choose **Set up rent tracking**.
+2. Pick a first due date a month ago, choose "An amount is owed" under **Before tracking starts**, enter `250` and
+   choose **Start tracking**. The summary shows the arrears (£250 plus last month's rent) and the next due date; the
+   ledger lists the charges up to 35 days ahead, recorded by "System".
+3. Choose **Record a payment**, enter half a month's rent, today's date, "Bank transfer" and a reference, and save. The
+   toast names receipt `RCT-00001`; the oldest charge shows **Paid** or **Overdue** with what is left, oldest first.
+   Choose **Change setup**: it is no longer offered once a payment exists.
+4. Record a second payment of `1`, then choose **Reverse** on it and give a reason. It stays in the ledger, struck
+   through, and its receipt (`RCT-00002`) reads "Cancelled".
+5. Choose **Add an adjustment**, pick "Credit", enter an amount and a reason: the balance goes down.
+6. Open **Rent** in the menu: the tenancy is listed with its balance and arrears; **In arrears** and **Not tracked**
+   filter the list. Home shows **Rent this month** with the expected, received and outstanding totals and how many
+   active tenancies are not tracked.
+7. As the tenant, open **My tenancy**: the **Rent** card shows the balance, arrears and next due date. Open the ledger
+   and a receipt, and print it from the browser. The tenant sees "Agent" (or "Owner") as who recorded each entry.
+8. As the admin, end the tenancy today: charges due after today are reversed with "The tenancy ended".
+
+Running the retention purge by hand also creates the day's rent charges and blanks rent records past their retention
+(output `rent_charges_created`, `rent_accounts_purged`).
+
 ## Using the dev S3 bucket from your laptop
 
 Optional. Both modes use the **dev Cognito pool** (client `LocalClient`, values in `backend/.env`, see step 2 above), and it
````

- [ ] **Step 2: Check**

````bash
grep -n "$(printf '\xe2\x80\x94')" docs/runbooks/dev-setup.md docs/runbooks/local-dev.md || echo "no em dashes"
````

Expected: `no em dashes`.

- [ ] **Step 3: Commit**

````bash
git add docs/runbooks
git commit -m "docs(rent): runbook for rent tracking (6a)" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
````

### Task V-1: Final verification

No code. Run every gate on the finished branch and record the results in the hand-off.

**Files:** none.

**Interfaces:** none.

- [ ] **Step 1: Backend, with the flaky test included**

````bash
cd backend
uv run ruff check . && uv run ruff format --check . && uv run mypy app
uv run pytest -q
````

Expected: clean, and every test passes (the plan's replay: 1,593 passed). If only
`test_rotated_token_is_saved_even_if_the_request_is_cancelled` fails, it is the known flaky test: when the plan was
written it passed in one full run and failed in another, and fails at times on the base commit `5bfe4f9` too, so it is not
caused by rent. Report it.

- [ ] **Step 2: Frontend, public site and infrastructure**

````bash
export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"
(cd frontend && npm run lint && npm run typecheck && npm test && npm run build)
(cd public-site && npm run lint && npm run typecheck && npm test && npm run build)
(cd infra && uv run ruff check . && uv run ruff format --check . && uv run mypy pp_infra && uv run pytest -q)
````

Expected: all clean and passing (the plan's build: frontend 54 test files and 519 tests, public site 24 tests); both builds succeed. No infrastructure file changed in 6a.

- [ ] **Step 3: No drift, no em dashes, nothing out of scope**

````bash
(cd backend && uv run python -m app.cli export-openapi --out ../frontend/openapi.json) && (cd frontend && npm run gen:api) && (cd public-site && npm run gen:api)
git status --short
git grep -n "$(printf '\xe2\x80\x94')" -- backend frontend/src docs/runbooks docs/superpowers/plans/2026-12-21-rent-0*.md || echo "no em dashes"
git diff --stat 5bfe4f9 -- infra
````

Expected: `git status --short` prints nothing (the regenerated types match the committed ones), `no em dashes`, and no
change under `infra/`.

- [ ] **Step 4: Hand-off**

Report the gate results, the commits of B-1 to R-1, and that the live run in "Trying rent tracking locally" is the
owner's (not run by agents). Do not push, merge or deploy.
