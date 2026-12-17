# Issues and Complaints (Sub-project 8a) Part 04: Infrastructure, Runbook and Final Verification

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Read `2026-12-17-issues-complaints-00-overview.md` first: its Global Constraints, owner decisions, plan-writer notes and shared contracts apply to every task here.

**Spec:** `docs/superpowers/specs/2026-12-17-issues-complaints-design.md` (binding).

### Task I-1: GuardDuty scans evidence; API and jobs roles reach evidence/

`SCANNED_PREFIXES` gains `evidence/` (spec 8, "Scanning" and "Infra"), which drives the GuardDuty protected prefixes, the scan role's read and tag statements, the API role's object and tag statements and the jobs role's delete statement. The scan role's trust keeps its `aws:SourceAccount` condition and its description is unchanged. Synth and unit tests only.

**Files:**

- Modify: `infra/pp_infra/app_service.py`
- Modify: `infra/pp_infra/data.py`
- Modify: `infra/tests/test_app_service.py`
- Modify: `infra/tests/test_data.py`

**Interfaces:**

- `pp_infra.data`: `EVIDENCE_PREFIX = "evidence/"`, `SCANNED_PREFIXES = (DOCUMENT_PREFIX, MESSAGE_PREFIX, EVIDENCE_PREFIX)`.

- [ ] **Step 1: Write the tests**

Diff for `infra/tests/test_app_service.py`:

````diff
diff --git a/infra/tests/test_app_service.py b/infra/tests/test_app_service.py
index ab00a76..96d9ac2 100644
--- a/infra/tests/test_app_service.py
+++ b/infra/tests/test_app_service.py
@@ -513,6 +513,10 @@ def test_api_and_migrate_get_the_report_salt_secret(cfg: EnvConfig) -> None:
         assert "PP_REPORT_IP_SALT" in {s["Name"] for s in container["Secrets"]}
 
 
+# The documents bucket prefixes GuardDuty scans (pp_infra/data.py SCANNED_PREFIXES), as ARN suffixes.
+SCANNED = ["/agreements/*", "/evidence/*", "/messages/*"]
+
+
 def test_api_role_reads_and_writes_documents_but_never_deletes_them(cfg: EnvConfig) -> None:
     t, _ = build(cfg)
     statements = {s.get("Sid"): s for s in _role_statements(t, "ApiTaskTaskRole")}
@@ -520,12 +524,13 @@ def test_api_role_reads_and_writes_documents_but_never_deletes_them(cfg: EnvConf
     assert docs["Action"] == ["s3:GetObject", "s3:PutObject"]
     assert sorted(r["Fn::Join"][1][1] for r in docs["Resource"]) == [
         "/agreements/*",
+        "/evidence/*",
         "/incoming/*",
         "/messages/*",
     ]
     tags = statements["DocumentScanResult"]
     assert tags["Action"] == "s3:GetObjectTagging"
-    assert sorted(r["Fn::Join"][1][1] for r in tags["Resource"]) == ["/agreements/*", "/messages/*"]
+    assert sorted(r["Fn::Join"][1][1] for r in tags["Resource"]) == SCANNED
     for s in statements.values():
         if "Documents" in json.dumps(s["Resource"]):
             assert "s3:DeleteObject" not in json.dumps(s["Action"])
@@ -536,13 +541,13 @@ def test_api_role_reads_and_writes_documents_but_never_deletes_them(cfg: EnvConf
     assert "Fn::ImportValue" in json.dumps(env["PP_DOCUMENTS_BUCKET"])
 
 
-def test_only_the_jobs_role_deletes_agreement_documents_and_message_attachments(cfg: EnvConfig) -> None:
+def test_only_the_jobs_role_deletes_documents_attachments_and_evidence(cfg: EnvConfig) -> None:
     t, _ = build(cfg)
     (delete,) = [
         s for s in _role_statements(t, "JobsTaskTaskRole") if s.get("Sid") == "PurgeAgreementDocuments"
     ]
     assert delete["Action"] == "s3:DeleteObject"
-    assert sorted(r["Fn::Join"][1][1] for r in delete["Resource"]) == ["/agreements/*", "/messages/*"]
+    assert sorted(r["Fn::Join"][1][1] for r in delete["Resource"]) == SCANNED
     (jobs,) = t.find_resources("AWS::ECS::TaskDefinition", {"Properties": {"Family": "pp-dev-jobs"}}).values()
     (container,) = jobs["Properties"]["ContainerDefinitions"]
     assert container["Name"] == "jobs" and container["Command"] == PURGE_COMMAND
````

Diff for `infra/tests/test_data.py`:

````diff
diff --git a/infra/tests/test_data.py b/infra/tests/test_data.py
index 6307e85..5f7c712 100644
--- a/infra/tests/test_data.py
+++ b/infra/tests/test_data.py
@@ -222,13 +222,16 @@ def test_documents_bucket_is_private_encrypted_retained_and_not_public(cfg: EnvC
     t.has_output("DocumentsBucketName", {})
 
 
-def test_guardduty_scans_and_tags_the_agreements_and_messages_prefixes(cfg: EnvConfig) -> None:
+def test_guardduty_scans_and_tags_the_agreements_messages_and_evidence_prefixes(cfg: EnvConfig) -> None:
     t = build(cfg)
     logical_id, _ = _bucket(t, "Documents")
     (plan,) = t.find_resources("AWS::GuardDuty::MalwareProtectionPlan").values()
     props = plan["Properties"]
     assert props["ProtectedResource"] == {
-        "S3Bucket": {"BucketName": {"Ref": logical_id}, "ObjectPrefixes": ["agreements/", "messages/"]}
+        "S3Bucket": {
+            "BucketName": {"Ref": logical_id},
+            "ObjectPrefixes": ["agreements/", "messages/", "evidence/"],
+        }
     }
     assert props["Actions"] == {"Tagging": {"Status": "ENABLED"}}
     assert props["Role"]["Fn::GetAtt"][0].startswith("MalwareScanRole")
@@ -258,4 +261,5 @@ def test_guardduty_scans_and_tags_the_agreements_and_messages_prefixes(cfg: EnvC
         actions = [s["Action"]] if isinstance(s["Action"], str) else s["Action"]
         assert "s3:DeleteObject" not in actions
         if s["Sid"] in ("AllowPostScanTag", "AllowMalwareScan"):
-            assert sorted(r["Fn::Join"][1][1] for r in s["Resource"]) == ["/agreements/*", "/messages/*"]
+            resources = sorted(r["Fn::Join"][1][1] for r in s["Resource"])
+            assert resources == ["/agreements/*", "/evidence/*", "/messages/*"]
````

- [ ] **Step 2: Run them and see them fail**

```bash
cd infra && uv run pytest -q
```

Expected: three tests fail on the missing `evidence/` prefix (the GuardDuty plan, the API role and the jobs role).

- [ ] **Step 3: Implement**

Diff for `infra/pp_infra/app_service.py`:

````diff
diff --git a/infra/pp_infra/app_service.py b/infra/pp_infra/app_service.py
index 7a7a1e6..65a8b13 100644
--- a/infra/pp_infra/app_service.py
+++ b/infra/pp_infra/app_service.py
@@ -213,9 +213,9 @@ class AppStack(cdk.Stack):
                 resources=[data.media_bucket.arn_for_objects(f"{prefix}*") for prefix in MEDIA_PREFIXES],
             )
         )
-        # Agreement documents and message attachments: upload (presigned POST, signed by this role)
-        # and read incoming/, put the checked bytes to and read agreements/ and messages/, read
-        # GuardDuty's tag. Never delete (jobs role only).
+        # Agreement documents, message attachments and evidence: upload (presigned POST, signed by
+        # this role) and read incoming/, put the checked bytes to and read agreements/, messages/ and
+        # evidence/, read GuardDuty's tag. Never delete (jobs role only).
         api_task.task_role.add_to_principal_policy(
             iam.PolicyStatement(
                 sid="DocumentObjects",
````

Diff for `infra/pp_infra/data.py`:

````diff
diff --git a/infra/pp_infra/data.py b/infra/pp_infra/data.py
index c6c81ef..406ab1e 100644
--- a/infra/pp_infra/data.py
+++ b/infra/pp_infra/data.py
@@ -21,7 +21,10 @@ DOCUMENT_PREFIX = "agreements/"
 # Message attachments (backend app/messages/attachments.py, messages spec D6) share the bucket and
 # the incoming/ prefix; confirmed files live under messages/, which GuardDuty scans as well.
 MESSAGE_PREFIX = "messages/"
-SCANNED_PREFIXES = (DOCUMENT_PREFIX, MESSAGE_PREFIX)
+# Issue and complaint evidence (backend app/evidence/files.py, spec 8a section 7) shares the bucket
+# and the incoming/ prefix too; cleaned files and their thumbnails live under evidence/, also scanned.
+EVIDENCE_PREFIX = "evidence/"
+SCANNED_PREFIXES = (DOCUMENT_PREFIX, MESSAGE_PREFIX, EVIDENCE_PREFIX)
 
 
 class DataStack(cdk.Stack):
@@ -201,7 +204,7 @@ class DataStack(cdk.Stack):
                 ),
             ],
         )
-        # GuardDuty Malware Protection for S3 scans each new object under agreements/ and messages/
+        # GuardDuty Malware Protection for S3 scans each new object under agreements/, messages/ and evidence/
         # and writes its result to the GuardDutyMalwareScanStatus object tag, which the app reads. The
         # role follows the GuardDuty user guide's policy for a bucket with SSE-S3 (re-check it before
         # the first deploy: see the runbook).
````

- [ ] **Step 4: Run the tests and the gate**

```bash
cd infra && uv run ruff check . && uv run ruff format --check . && uv run mypy pp_infra && uv run pytest -q
```

Expected: all infra tests pass (107), including the whole-app synth test.

- [ ] **Step 5: Commit**

```bash
git add infra/pp_infra/app_service.py infra/pp_infra/data.py infra/tests/test_app_service.py infra/tests/test_data.py
git commit -m "feat(infra): scan and purge issue and complaint evidence under evidence/" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```


### Task R-1: Runbook: issues and complaints live run, settings, evidence, retention and erasure

Section 16 of the dev runbook (what changes, the pre-deploy `cdk diff` check with the GuardDuty quota and pricing caveat, settings, emails, evidence, the daily purge, erasure, downgrade, live check) and "Trying issues and complaints locally" (the end-to-end run of spec section 14: a tenant reports an issue with a phone photo, the agent checks the stored photo has no location data, moves it to In progress and Resolved with a note and a photo, the tenant reopens, a complaint gets an internal note, a response and an outcome, and the landlord sees only the summary). The live run is the owner's; agents do not run it.

**Files:**

- Modify: `docs/runbooks/dev-setup.md`
- Modify: `docs/runbooks/local-dev.md`

**Interfaces:** none.

- [ ] **Step 1: Implement**

Diff for `docs/runbooks/dev-setup.md`:

````diff
diff --git a/docs/runbooks/dev-setup.md b/docs/runbooks/dev-setup.md
index b6c7f2a..afd4c40 100644
--- a/docs/runbooks/dev-setup.md
+++ b/docs/runbooks/dev-setup.md
@@ -818,6 +818,56 @@ are not part of 7a.
   Otherwise check that the plan lists `messages/` in the GuardDuty console and run
   `aws s3api get-object-tagging --bucket "$DOCS" --key messages/<agency>/<conversation>/<attachment>` (14.2).
 
+## 16. Issues and complaints (sub-project 8a)
+
+What changes: migration `0017` adds `record_counters` (per-workspace reference numbers such as `ISS-00042` and
+`CMP-00007`), `issues`, `issue_updates`, `complaints`, `complaint_updates` and `evidence_files` (row-level security on
+all of them; none can be deleted by the runtime role, and text can only ever be blanked by retention), widens the
+notification categories and types, and adds the permissions `issues.view`, `issues.report`, `issues.update`,
+`issues.manage`, `complaints.view`, `complaints.raise` and `complaints.manage` (ids 33 to 39). The normal deploy runs the
+migration (3d and 3e). `PpData-dev` widens the GuardDuty malware protection plan to the `evidence/` prefix of the
+documents bucket, and `PpApp-dev` lets the API role read and write `evidence/*` and the jobs role delete it. No new
+schedule, secret or third-party account. The app does not arrange repairs or contact contractors: it records reports and
+the managing side's updates.
+
+- **Before the deploy (operator only):** from `infra/` with the section 1 variables exported, run
+  `npx cdk diff PpData-dev PpApp-dev`. Expect in-place changes (`[~]`) to the malware protection plan's protected
+  prefixes, the `MalwareScanRole` policy (its trust keeps the `aws:SourceAccount` condition) and the API and jobs task
+  role policies, and nothing else. Check the current GuardDuty quotas page for the number of protected prefixes a plan
+  may hold (three are used now) and the pricing page for the scanned volume; neither is confirmed here. If the diff
+  shows the plan as `[-/+]`, deploy in a quiet period (15). Deploy `PpData-dev` before `PpApp-dev` (10.0).
+- **Settings** (all optional, defaults shown): `PP_CASE_RATE_PER_HOUR` (10) issues and complaints a person may create
+  per hour; `PP_CASE_UPDATE_RATE_PER_HOUR` (60) updates per person per hour; `PP_EVIDENCE_MAX_BYTES` (10485760);
+  `PP_EVIDENCE_MAX_EDGE` (4096) pixels on the long edge of a stored photo; `PP_ISSUE_RETENTION_YEARS` (6);
+  `PP_COMPLAINT_RETENTION_YEARS` (6). Retention periods are still subject to legal advice before go-live.
+- **Emails:** the shared notification service of 15 sends the ten issue and complaint types under the categories
+  `issues` and `complaints`, which people can switch off on their profile. An email names the reference and the
+  address, never the description, an update or a file name. Internal complaint notes never reach the tenant.
+- **Evidence:** up to 5 JPEG, PNG, WebP or PDF files of at most 10 MB per entry, uploaded to `incoming/`, confirmed by
+  the API and stored under `evidence/<agency>/<issue or complaint>/<file>` (plus `.thumb` for photos), so GuardDuty
+  scans them. Photos are re-encoded without location, camera or other metadata before they are stored; PDFs are stored
+  as uploaded. A file cannot be downloaded, nor its thumbnail shown, until it is clean. Downloads are 5-minute links and
+  are audited (`evidence.download`); thumbnail views are not.
+- **Daily purge** (10.3 of the spec): the new family `cases` blanks issues 6 years after the later of the tenancy's
+  end and the last activity (issues without a tenancy once resolved; issues on an active tenancy never), and
+  complaints 6 years after they were closed (open complaints never). A purge deletes the evidence objects and
+  thumbnails, blanks titles, descriptions, update bodies and file names, and keeps the rows (audited as `issue.purge`
+  and `complaint.purge` with counts). Evidence never linked is removed after 24 hours (`evidence.purge`). Output gains
+  `cases_purged`, `complaints_purged` and `staged_evidence_purged`. A storage error skips that record until the next run
+  (logged). Only the jobs task role may delete evidence.
+- **Erasure:** a person with an open complaint cannot be erased until it is closed ("they have an open complaint").
+  Issues and complaints they reported or wrote on stay until retention ends and show "Erased person"; the person page
+  says "Issues and complaints they reported are kept until <date>, then removed".
+- **Downgrade:** rolling back migration `0017` drops every issue, complaint, update and evidence record and the
+  reference counters, and the issue and complaint notifications; evidence objects stay in the documents bucket. Do not
+  roll back after real use without a database snapshot.
+- **Live check:** after the first deploy that includes this release, follow "Trying issues and complaints locally" in
+  `docs/runbooks/local-dev.md` on `https://dev.<domain>` with real inboxes and a phone. A file shows "Checking file"
+  until GuardDuty tags it (usually under a minute; reload the page). If it never clears, look in the API log for an
+  error line from the scan-result read: `AccessDenied` means the API role lacks `s3:GetObjectTagging` on `evidence/*`.
+  Otherwise check that the plan lists `evidence/` in the GuardDuty console and run
+  `aws s3api get-object-tagging --bucket "$DOCS" --key evidence/<agency>/issue/<file>` (14.2).
+
 ## Cost control (dev)
 
 Roughly USD 90-130 per month, mostly NAT gateway, ALB and RDS. Out of hours:
````

Diff for `docs/runbooks/local-dev.md`:

````diff
diff --git a/docs/runbooks/local-dev.md b/docs/runbooks/local-dev.md
index 4e06bdd..62b02ae 100644
--- a/docs/runbooks/local-dev.md
+++ b/docs/runbooks/local-dev.md
@@ -195,6 +195,42 @@ were never sent after 24 hours, and deletes notifications and delivery rows olde
 `PP_NOTIFICATION_RETENTION_DAYS` (output `conversations_purged`, `unsent_attachments_purged`, `notifications_deleted`,
 `deliveries_deleted`).
 
+## Trying issues and complaints locally
+
+A tenant reports an issue with a phone photo, the agency works it through to Resolved, the tenant reopens it, and a
+complaint goes from submission to an outcome while the landlord sees only its summary. This is the live check for
+sub-project 8a (spec section 14); agents do not run it. Locally, files go to the moto bucket `pp-local-documents`, the
+fake scanner marks every file clean straight away (a PDF containing the EICAR test string is marked infected), and
+emails are only written to the API log as `email not sent (log sender)` with their type.
+
+1. Have an active tenancy whose tenant has an account (see "Trying agreements locally"), with a property that has a
+   landlord with an account, and sign in as the tenant on a phone (or a narrow browser window).
+2. Open **Issues** and choose **Report an issue**. Pick a category, write a short summary and what the problem is,
+   choose **Add photos or files** and take a photo with the camera. It shows "Uploading", then "Checking file" or
+   "Ready". Choose **Submit issue**: the page reads "Issue ISS-00001 received" and "We have let your agent know".
+3. As the agency admin, the bell shows "New issue ISS-00001 at <address>" and the API log shows one `issue.reported`
+   email. Open the issue and download the photo: check it has no location or camera data (for example with
+   `exiftool <file>`, which lists no GPS or Make/Model tags).
+4. Under **Add an update**, set **Change status to** "In progress", write a note and choose **Post update**. Then set
+   it to "Resolved": the note is now labelled "What was done to resolve it?" and is required. Attach a photo and post.
+5. As the tenant, open the issue: the timeline lists the report, "<name> changed the status to In progress" and the
+   resolution with its photo. Choose **Report that this is not fixed**, say what is still wrong and choose
+   **Reopen issue**: the status reads "Reopened" and the agency is notified.
+6. As the tenant, open **Complaints** and choose **Make a complaint**. Pick a category, write a summary and the
+   complaint and choose **Submit complaint**: the page reads "Complaint CMP-00001 received".
+7. As the admin, open the complaint. Add an **Internal note** (shown on a tinted background as "Internal note: not
+   visible to the tenant"), then a **Response to the tenant**, which asks you to confirm "The tenant will see this
+   response." Choose **Close complaint**, pick an outcome and write the final response.
+8. As the tenant, the complaint shows the outcome and the final response at the top and no internal note. As the
+   landlord, **Complaints** lists CMP-00001 without its summary, and opening it shows only the summary card with
+   "Complaint details are kept confidential between the tenant and the agency."
+9. Optional: on **Profile**, untick **Email me about issues**; the next issue update reaches the tenant in the app only
+   (logged as `suppressed`). Attach a PDF containing the EICAR test string: it shows "This file could not be accepted"
+   and cannot be sent or downloaded.
+
+Running the retention purge by hand also blanks issues and complaints past their retention and removes evidence that
+was never linked after 24 hours (output `cases_purged`, `complaints_purged`, `staged_evidence_purged`).
+
 ## Using the dev S3 bucket from your laptop
 
 Optional. Both modes use the **dev Cognito pool** (client `LocalClient`, values in `backend/.env`, see step 2 above), and it
````

- [ ] **Step 2: Run the tests and the gate**

```bash
grep -c "Trying issues and complaints locally" docs/runbooks/local-dev.md && grep -c "## 16. Issues and complaints" docs/runbooks/dev-setup.md && ! grep -n $'\xe2\x80\x94' docs/runbooks/local-dev.md docs/runbooks/dev-setup.md
```

Expected: one match each; no em dash.

- [ ] **Step 3: Commit**

```bash
git add docs/runbooks/dev-setup.md docs/runbooks/local-dev.md
git commit -m "docs(runbook): issues and complaints live run, settings, evidence, retention and erasure" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```


### Task V-1: Final verification

Run every gate on the finished branch from a clean checkout, then confirm the regenerated client types have no drift. No code changes; if anything fails, fix it in the task that introduced it and re-run this task.

**Files:** none.

**Interfaces:** none.

- [ ] **Step 1: Backend gate and the full suite with coverage**

```bash
cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest -q --cov=app --cov-report=term:skip-covered
```

Expected: ruff, format and mypy clean; every test passes and total coverage is above the 85% gate. `tests/integration/test_deps.py::test_rotated_token_is_saved_even_if_the_request_is_cancelled` is known to be flaky: if it alone fails, re-run it on its own and it passes.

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

Expected: clean lint and type-check; every test passes; the build succeeds.

- [ ] **Step 4: Public site (its client types changed)**

```bash
export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"
cd public-site && npm run lint && npm run typecheck && npm test && npm run build
```

Expected: all pass.

- [ ] **Step 5: Infrastructure**

```bash
cd infra && uv run ruff check . && uv run ruff format --check . && uv run mypy pp_infra && uv run pytest -q
```

Expected: all pass, including the whole-app synth test.

- [ ] **Step 6: House rules**

```bash
git diff --name-only 5f95a43 HEAD | xargs grep -n $'\xe2\x80\x94' ; echo "em dash check done"
git log --format='%b' 5f95a43..HEAD | grep -c "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
git rev-list --count 5f95a43..HEAD
```

Expected: no em dash listed; the trailer count equals the commit count (14).

Not verified by design: the live browser run (runbook "Trying issues and complaints locally"), anything in AWS (GuardDuty on `evidence/`, SES delivery, the deployed jobs task), and `docker compose up` of the full stack.
