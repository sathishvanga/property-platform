# Inspections (Sub-project 8b-1) Part 04: Infrastructure, runbook and verification

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Read `2026-12-17-inspections-00-overview.md` first: its Global Constraints, owner decisions, plan-writer notes and shared contracts apply to every task here.

**Spec:** `docs/superpowers/specs/2026-12-17-inspections-design.md` (binding).

8b-1 has no infrastructure task: inspection photos use the `evidence/` prefix that 8a already scans and grants, and the jobs task sends no new email until the monthly summary of 8b-2 (its task I-1 moves there with it). The infra gate still runs in V-1.

### Task R-1: Runbook: inspections release notes, settings, photos, retention, erasure and the live run

Section 17 of the dev runbook (what changes, no infrastructure change in 8b-1, settings, emails, photos, the daily purge, erasure, downgrade, live check) and "Trying inspections locally" (the end-to-end run of spec section 15 without the 8b-2 parts: request, schedule with a message, the tenant asks for another time, reschedule, the report with phone photos, a meter and a flagged observation, version 1 shared, acknowledgements and a comment, a correction as version 2, the follow-up done). The live run is the owner's; agents do not run it.

**Files:**

- Modify: `docs/runbooks/dev-setup.md`
- Modify: `docs/runbooks/local-dev.md`

**Interfaces:** none.

- [ ] **Step 1: Implement**

Diff for `docs/runbooks/dev-setup.md`:

````diff
diff --git a/docs/runbooks/dev-setup.md b/docs/runbooks/dev-setup.md
index 2e295f5..881a76e 100644
--- a/docs/runbooks/dev-setup.md
+++ b/docs/runbooks/dev-setup.md
@@ -872,6 +872,47 @@ the managing side's updates.
   Otherwise check that the plan lists `evidence/` in the GuardDuty console and run
   `aws s3api get-object-tagging --bucket "$DOCS" --key evidence/<agency>/issue/<file>` (14.2).
 
+## 17. Inspections (sub-project 8b-1)
+
+What changes: migration `0018` adds `inspection_plans`, `inspections`, `inspection_updates`, `inspection_drafts`,
+`inspection_reports`, `inspection_acknowledgements` and `inspection_follow_ups` (row-level security on all of them;
+none can be deleted by the runtime role, published versions never change except the one-time share and the retention
+blanking), adds `inspection_id` and `captured_at` to `evidence_files`, widens the reference counters (`INS-00001`), the
+evidence and notification checks, and adds the permissions `inspections.view`, `inspections.manage`,
+`inspections.request` and `inspections.respond` (ids 40 to 43; applicants get none). The normal deploy runs the
+migration (3d and 3e). No infrastructure change: inspection photos are stored under the `evidence/` prefix that 8a
+already scans and grants, and nothing new is scheduled or emailed from the jobs task (the monthly summary and its
+emails come with 8b-2). The app records proposed visits, the tenants' replies and the reports; it does not decide
+whether a visit may go ahead.
+
+- **Settings** (all optional, defaults shown): `PP_INSPECTION_RETENTION_YEARS` (6); `PP_INSPECTION_MAX_FILES` (200)
+  photos and files per inspection; `PP_INSPECTION_FILES_PER_BATCH` (10) per upload. New requests and inspections count
+  against `PP_CASE_RATE_PER_HOUR`, and replies and comments against `PP_CASE_UPDATE_RATE_PER_HOUR`, each under its own
+  counter. Retention periods are still subject to legal advice before go-live.
+- **Emails:** the shared notification service of 15 sends the ten inspection types under the category `inspections`,
+  which people can switch off on their profile. An email names the reference and the address, never a date, a time, a
+  message, a note, an observation, a comment or a name. Missed visits and acknowledgements are in-app only.
+- **Photos:** stored as 8a evidence under `evidence/<agency>/inspection/<file>`. Before the metadata is dropped, the
+  photo's own capture time (EXIF `DateTimeOriginal`) is kept and shown as "device time, not verified"; nothing else
+  from EXIF is kept. Landlords see the photos of published versions, tenants only those of versions shared with them;
+  photos only in the draft are visible to the managing side alone.
+- **Daily purge** (section 10.3 of `docs/superpowers/specs/2026-12-17-inspections-design.md`): the new family
+  `inspections` runs after `cases`. It blanks inspections 6 years after the later of the tenancy's end and the last
+  activity (inspections without a tenancy once completed, cancelled or did not go ahead; inspections on an active
+  tenancy, requested or scheduled ones never). A purge locks the inspection row, deletes its evidence objects and
+  thumbnails, blanks the draft, every version's text and content, update bodies, follow-up notes and the inspection's
+  messages, and keeps the rows (audited as `inspection.purge` with counts). Photos removed from a draft before
+  publication are deleted 7 days after upload. Output gains `inspections_purged` and `unused_inspection_files_purged`.
+  A purged inspection is read-only and its notifications show the "no longer available" title (now also for purged
+  issues and complaints). Storage errors behave as in 16.
+- **Erasure:** replies and comments a person wrote on inspections stay until retention ends and show "Erased person";
+  the person page says "Inspection replies and comments they wrote are kept until <date>, then removed".
+- **Downgrade:** rolling back migration `0018` drops every inspection, plan, draft, version, acknowledgement and
+  follow-up, the inspection notifications and the inspection columns of `evidence_files` (rows of inspection photos go
+  with them); the objects stay in the documents bucket. Do not roll back after real use without a database snapshot.
+- **Live check:** after the first deploy that includes this release, follow "Trying inspections locally" in
+  `docs/runbooks/local-dev.md` on `https://dev.<domain>` with real inboxes and a phone.
+
 ## Cost control (dev)
 
 Roughly USD 90-130 per month, mostly NAT gateway, ALB and RDS. Out of hours:
````

Diff for `docs/runbooks/local-dev.md`:

````diff
diff --git a/docs/runbooks/local-dev.md b/docs/runbooks/local-dev.md
index 6a6539f..637e4bc 100644
--- a/docs/runbooks/local-dev.md
+++ b/docs/runbooks/local-dev.md
@@ -234,6 +234,49 @@ emails are only written to the API log as `email not sent (log sender)` with the
 Running the retention purge by hand also blanks issues and complaints past their retention and removes evidence that
 was never linked after 24 hours (output `cases_purged`, `complaints_purged`, `staged_evidence_purged`).
 
+## Trying inspections locally
+
+A landlord asks for an inspection, the agent proposes a visit, the tenant asks for another time, the agent moves the
+visit and records the report from a phone, and the tenant and landlord read and acknowledge it. This is the live check
+for sub-project 8b-1 (spec section 15); agents do not run it. Locally, photos go to the moto bucket
+`pp-local-documents`, the fake scanner marks every file clean straight away, and emails are only written to the API log
+as `email not sent (log sender)` with their type.
+
+1. Have an active tenancy whose tenant has an account (see "Trying agreements locally"), on a property with a landlord
+   who has an account. On the property page, open the **Inspections** card as the agency admin, choose **Change**,
+   pick "Every 6 months" and a first due date in the past, and save: the card shows the next due date and
+   **Inspections** lists the property under "Properties due an inspection".
+2. As the landlord, open **Inspections** and choose **Request an inspection**. Pick the property, a purpose and an
+   optional preferred date and choose **Send request**: the page reads "Request INS-00001 sent".
+3. As the admin, the bell shows the request. Open it and choose **Schedule**. Pick a date, an optional time window and
+   a message to the tenants, and choose **Propose visit**. The API log shows `inspection.proposed` emails to the tenant
+   and the landlord, naming only the reference and the address.
+4. As the tenant on a phone, open the inspection: it reads "Your agent has proposed an inspection visit on ..." with
+   the message, and the note that the app does not decide whether a visit can go ahead. Choose **Ask for another
+   time**, say which times suit you better and choose **Send reply**.
+5. As the admin, the reply appears under the visit. Choose **Change date**, pick a new date and choose **Save new
+   date**: the tenant is told the visit moved and can reply again (**Change reply**).
+6. On the visit day, as the admin on a phone, choose **Write report**. Two starter rooms are there; add a room, set a
+   condition for each, take photos with the camera, add an observation with severity "Needs attention" and tick
+   **Needs follow-up**, add an electricity meter with its reading and choose **Save draft**. Each photo shows "Taken
+   <date and time> (device time, not verified)" and "Added <date and time>". Download one from the report page later
+   and check it has no location data (for example with `exiftool <file>`).
+7. Choose **Publish**: the dialog reads "Publish version 1?" with **Share with the tenants** (ticked for check-in and
+   check-out only); tick it and publish. The inspection is now Completed, the follow-up appears under **Follow-ups**,
+   and the landlord and tenant are notified.
+8. As the tenant, open the report: it shows the rooms, photos, observations and meter readings. Choose
+   **Acknowledge** (the page explains that this does not mean agreeing) and, if tenant comments are on, add a comment.
+   As the landlord, acknowledge too; the landlord's comments are never shown to tenants.
+9. As the admin, choose **Publish a correction**, change something, say what changed and publish version 2: version 1
+   now reads "A newer version of this report exists", and the landlord is asked to acknowledge again. Mark the
+   follow-up as done with a note.
+10. Optional: on **Profile**, untick **Email me about inspections**; the next inspection email to that person is logged
+    as `suppressed`. Create a second inspection and use **Did not go ahead** on its visit day, or **Cancel visit**
+    before it.
+
+Running the retention purge by hand also blanks inspections past their retention and removes draft photos that were
+never published after 7 days (output `inspections_purged`, `unused_inspection_files_purged`).
+
 ## Using the dev S3 bucket from your laptop
 
 Optional. Both modes use the **dev Cognito pool** (client `LocalClient`, values in `backend/.env`, see step 2 above), and it
````

- [ ] **Step 2: Run the tests and the gate**

```bash
grep -c "Trying inspections locally" docs/runbooks/local-dev.md && grep -c "## 17. Inspections" docs/runbooks/dev-setup.md && ! grep -n $'\xe2\x80\x94' docs/runbooks/local-dev.md docs/runbooks/dev-setup.md
```

Expected: `1` twice (the new heading in each file); no em dash listed.

- [ ] **Step 3: Commit**

```bash
git add docs/runbooks/dev-setup.md docs/runbooks/local-dev.md
git commit -m "docs(runbook): inspections release notes, settings, photos, retention, erasure and the live run" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```

### Task V-1: Final verification

Run every gate on the finished branch from a clean checkout, then confirm the regenerated client types have no drift. No code changes; if anything fails, fix it in the task that introduced it and re-run this task.

**Files:** none.

**Interfaces:** none.

- [ ] **Step 1: Backend gate and the full suite with coverage**

```bash
cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest -q --cov=app --cov-report=term:skip-covered
```

Expected: ruff, format and mypy clean; every test passes (1,516 including the flaky one) and total coverage is above the 85% gate. `tests/integration/test_deps.py::test_rotated_token_is_saved_even_if_the_request_is_cancelled` is known to be flaky: if it alone fails, re-run it on its own and it passes.

- [ ] **Step 2: OpenAPI export and client types have no drift**

```bash
export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"
(cd backend && uv run python -m app.cli export-openapi --out ../frontend/openapi.json) && (cd frontend && npm run gen:api) && (cd public-site && npm run gen:api)
git status --porcelain -- frontend/openapi.json frontend/src/api/schema.d.ts public-site/src/api/schema.d.ts
```

Expected: no output.

- [ ] **Step 3: Frontend gate, tests and build**

```bash
export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"
cd frontend && npm run lint && npm run typecheck && npm test && npm run build
```

Expected: clean lint and type-check; every test passes (465); the build succeeds.

- [ ] **Step 4: Public site (its client types changed)**

```bash
export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"
cd public-site && npm run lint && npm run typecheck && npm test && npm run build
```

Expected: all pass (24 tests).

- [ ] **Step 5: Infrastructure (unchanged in 8b-1)**

```bash
cd infra && uv run ruff check . && uv run ruff format --check . && uv run mypy pp_infra && uv run pytest -q
```

Expected: all pass (107 tests), including the whole-app synth test.

- [ ] **Step 6: House rules**

```bash
git diff --name-only b335c39 HEAD | xargs grep -n $'\xe2\x80\x94' ; echo "em dash check done"
git log --format='%b' b335c39..HEAD | grep -c "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
git rev-list --count b335c39..HEAD
```

Expected: no em dash listed; the trailer count equals the commit count (11).

Not verified by design: the live browser run (runbook "Trying inspections locally"), anything in AWS (SES delivery, GuardDuty scanning of inspection photos under `evidence/`), and `docker compose up` of the full stack. 8b-2 (monthly summary, "Create issue", I-1) is a separate plan.
