# Rent reminders (Sub-project 6b) Implementation Plan - Part 03: Runbook and verification

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The operator knows what 6b changes, how to try it and how to roll it back; the whole change is verified.

**Architecture:** R-1 writes the runbook from the code as built; V-1 runs every gate on the finished branch.

**Tech Stack:** See `2026-12-21-rent-reminders-00-overview.md`.

**Spec:** `docs/superpowers/specs/2026-12-21-rent-and-money-design.md`, part 6b. The overview's Global Constraints, Decisions (D1 to D19) and Shared contracts apply to every task here.

---

### Task R-1: Runbook: rent reminders release notes, the daily job, SES and the live run

Section 19 of `docs/runbooks/dev-setup.md` says what the release changes, who gets what, what is never sent, the
at-most-once rule, the daily job, SES and the rollback; section 18's known limits point to it. `docs/runbooks/local-dev.md`
gains "Trying rent reminders locally", the live check (agents do not run it).

**Files:**

- Modify: `docs/runbooks/dev-setup.md`
- Modify: `docs/runbooks/local-dev.md`

**Interfaces:**

- Consumes: every earlier task (the names of buttons, messages, keys and audit actions must match them).
- Produces: nothing other tasks use.

- [ ] **Step 1: Write the runbook sections**

Diff for `docs/runbooks/dev-setup.md`:

```diff
diff --git a/docs/runbooks/dev-setup.md b/docs/runbooks/dev-setup.md
index 996d225..14a240c 100644
--- a/docs/runbooks/dev-setup.md
+++ b/docs/runbooks/dev-setup.md
@@ -952,12 +952,54 @@ money, and "arrears" only means "due and not recorded as received".
   tenancy has ended: "until 6 years after the tenancy ends"). Arrears do not block erasure.
 - **Downgrade:** rolling back migration `0019` drops every rent account and entry, the receipt counters and the two
   permissions. Do not roll back after real use without a database snapshot.
-- **Known limits:** no reminders (6b), deposits, statements or exports (6c) yet. A rent change needs a new tenancy.
+- **Known limits:** reminders are section 19 (6b); no deposits, statements or exports (6c) yet. A rent change needs a new tenancy.
   Part periods are not calculated: record a credit or an extra charge with a reason. Tenants lose access to their
   receipts when the tenancy ends and they have no other active tenancy, as with the rest of the tenancy.
 - **Live check:** after the first deploy that includes this release, follow "Trying rent tracking locally" in
   `docs/runbooks/local-dev.md` on `https://dev.<domain>`.
 
+## 19. Rent reminders (sub-project 6b)
+
+What changes: migration `0020` adds `rent_reminder_settings` (one row per workspace: on or off, the three day counts and
+the date reminders were last turned on) and `rent_reminders` (one row per charge and reminder kind, never changed or
+deleted by the runtime role), both with row-level security, and three columns on `rent_accounts` for the pause of one
+tenancy and its note. Notifications gain the category and target `rent`. The daily `purge-applications` job now sends
+email, so the **jobs task** gets `PP_EMAIL_SENDER=ses`, `PP_EMAIL_FROM` and the same `ses:SendEmail` permission as the
+API (restricted to the domain identity and the from address). Deploy `PpApp-dev` with the release (the normal pipeline
+does it); the migration runs in 3d and 3e. No new setting.
+
+- **Off by default.** Nothing is sent for a workspace until someone on the managing side opens **Rent** and turns
+  reminders on under **Rent reminders**. Defaults: 3 days before the due date, 3 days after and 14 days after (limits:
+  1 to 14 days before; 1 to 29 days after; the last reminder 2 to 30 days after and later than the first one after).
+  Changes are audited as `rent.reminder_settings`.
+- **Who gets what.** Current tenants of an active, tracked tenancy (on the tenancy, an active tenant membership in the
+  workspace, not erased) get an in-app notification and an email. The emails say only "Rent is due soon for
+  <address>." or "We have not recorded a rent payment for <address>. If you have already paid, please contact the
+  agency (or the owner).", with a link: never an amount or a date. The managing side gets one in-app alert per late
+  charge ("... is due and not recorded as received"), never an email: the person who set up tracking, or every holder
+  of `rent.manage` once that person has left. People switch the emails off under **Profile**, "Email me about rent".
+- **What is never sent.** A reminder goes only while the charge is not fully covered (oldest charge first), and it is
+  checked again when the email is written. Nothing for the opening balance or extra charges, for charges due before
+  tracking was set up or before reminders were last turned on (so turning them on sends nothing for old arrears), for
+  a charge more than 30 days old, for an ended tenancy or a purged rent record, or while the tenancy is paused (rent
+  page, **Pause reminders**, optional note seen by the managing side only; audited as `rent.reminders_pause` and
+  `rent.reminders_resume`, never with the note). After missed runs only the latest reminder that applies is sent.
+- **At most once.** Each charge gets each reminder at most once, and a tenancy gets at most one message of each kind
+  per run however many charges it covers. A failed email is logged `failed` in `notification_log` and **not retried**:
+  the in-app notification stays. Two runs at the same time send nothing twice.
+- **Daily job.** The new family `rent-reminders` runs after `rent` (so the day's charges exist), one transaction per
+  workspace, then sends that workspace's emails. "Today" is the date in Europe/London. Audited as `rent.reminders`
+  with counts only. Output gains `rent_reminders_sent` and `rent_alerts`.
+- **SES.** The SES sandbox applies to the jobs task too: until production access is granted only verified addresses
+  receive reminders (the others are logged `failed`, not retried). Each email is one `SendEmail` call; a large first
+  run is bounded by `PP_PURGE_TIMEOUT_SECONDS`.
+- **Retention and erasure.** The pause note is blanked with the rest of the rent record's text. `rent_reminders` holds
+  no person, text or amount. Erased people get nothing.
+- **Downgrade:** rolling back migration `0020` deletes the settings, the record of reminders sent and every rent
+  notification. Do not roll back after real use without a database snapshot; turning reminders off is the safe switch.
+- **Live check:** after the first deploy that includes this release, follow "Trying rent reminders locally" in
+  `docs/runbooks/local-dev.md` on `https://dev.<domain>`.
+
 ## Cost control (dev)
 
 Roughly USD 90-130 per month, mostly NAT gateway, ALB and RDS. Out of hours:
```

Diff for `docs/runbooks/local-dev.md`:

```diff
diff --git a/docs/runbooks/local-dev.md b/docs/runbooks/local-dev.md
index eafb2e0..7dde908 100644
--- a/docs/runbooks/local-dev.md
+++ b/docs/runbooks/local-dev.md
@@ -340,6 +340,28 @@ emailed in 6a. The receipt numbers below assume a workspace with no earlier rece
 Running the retention purge by hand also creates the day's rent charges and blanks rent records past their retention
 (output `rent_charges_created`, `rent_accounts_purged`).
 
+## Trying rent reminders locally
+
+The agency turns reminders on, the tenant gets one, the agency pauses them. This is the live check for sub-project 6b;
+agents do not run it. Locally emails are written to the API log by type only (`PP_EMAIL_SENDER=log`); on dev they are
+sent through SES.
+
+1. Have a tenancy tracked as in "Trying rent tracking locally", with a first due date of 3 days from today (or change
+   the setup to that date while no payment is recorded), and a tenant who has an account.
+2. As the agency admin, open **Rent**. **Rent reminders** reads "Reminders are off". Choose **Change reminders**,
+   tick **Send rent reminders to tenants**, keep 3, 3 and 14 days and choose **Save reminders**: it reads "On since"
+   today.
+3. Run the retention purge by hand (as above). The output shows `rent_reminders_sent` of at least 1. Run it again:
+   nothing more is sent for that charge today.
+4. As the tenant, open the bell: "Rent is due soon for <address>" links to the rent page. On dev the email has the
+   same sentence and the link, with no amount and no date. Under **Profile**, "Email me about rent" switches the
+   emails off.
+5. As the admin, on the tenancy's rent page choose **Pause reminders**, type a note and confirm: the **Summary** reads
+   "Paused: <note>". The tenant does not see the pause. Choose **Resume reminders** to undo it.
+6. Optional, on dev only: to see the reminders after the due date without waiting, record nothing and run the purge 3
+   days after the due date: the tenant gets "We have not recorded a rent payment for <address>" and the admin one
+   in-app alert. Record a payment for the whole charge before the 14th day: no final reminder follows.
+
 ## Using the dev S3 bucket from your laptop
 
 Optional. Both modes use the **dev Cognito pool** (client `LocalClient`, values in `backend/.env`, see step 2 above), and it
```

- [ ] **Step 2: Check the wording against the code**

```bash
grep -c $'\xe2\x80\x94' docs/runbooks/dev-setup.md docs/runbooks/local-dev.md
grep -rn "Change reminders\|Save reminders\|Pause reminders\|Resume reminders\|Send rent reminders to tenants" frontend/src/pages/rent/*.tsx | wc -l
grep -n "rent_reminders_sent\|rent_alerts" backend/app/cli.py
```

Expected: `0` em dashes in both files; the button and switch names are found in the components (at least 5 lines);
both output keys are printed by the CLI.

- [ ] **Step 3: Commit**

```bash
git add docs/runbooks/dev-setup.md docs/runbooks/local-dev.md
git commit -m "docs(rent): runbook for rent reminders (6b)" \
  --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

### Task V-1: Final verification

Nothing new is written here; every check must pass before 6b is called finished. A failure goes back to the task
that owns the file, with its own fix commit (never an amend).

**Files:** none changed.

**Interfaces:** Consumes every earlier task.

- [ ] **Step 1: Backend gate, including the known flaky test**

```bash
cd backend
uv run ruff check . && uv run ruff format --check . && uv run mypy app
uv run pytest -q
```

Expected: all checks clean (189 source files for mypy); the whole suite passes. If
`test_rotated_token_is_saved_even_if_the_request_is_cancelled` fails, run it alone three times; it passes on its own
and is not part of 6b.

- [ ] **Step 2: Migrations go down and up again**

```bash
cd backend
uv run pytest -q tests/integration/test_migrations_roundtrip.py tests/integration/test_models_match_migrations.py
```

Expected: pass (0020 downgrades to 0019 and upgrades again; the models match the migrations).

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

Expected: all pass (frontend 57 files, 545 tests; infra 107 tests).

- [ ] **Step 5: House rules over the whole change**

```bash
BASE=$(git log -1 --format=%H -- docs/superpowers/plans/2026-12-21-rent-reminders-00-overview.md)
git diff --stat $BASE..HEAD | tail -1
git diff $BASE..HEAD | grep -c $'\xe2\x80\x94'
git diff $BASE..HEAD -- backend/app | grep -n "logger\.\(info\|warning\|error\)" || true
git log --format="%s%n%b" $BASE..HEAD | grep -c "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

Expected: no em dashes (`0`); no new log line that writes a note, a name, an address or an amount (review any line
listed); the trailer count equals the number of commits since the plan commit (9 task commits plus any fix commits).

- [ ] **Step 6: Hand over**

Report the commits, the test counts and that the live run ("Trying rent reminders locally" on dev) and the SES
production-access request are left to the owner. Do not push, merge or deploy.
