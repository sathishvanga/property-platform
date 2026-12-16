# Messages and Notifications (Sub-project 7a) Part 04: Infrastructure, Runbook and Final Verification

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Read `2026-12-17-messages-00-overview.md` first: its Global Constraints, owner decisions, plan-writer notes and shared contracts apply to every task here.

**Spec:** `docs/superpowers/specs/2026-12-17-messages-notifications-design.md` (binding).

### Task I-1: GuardDuty scans message attachments; API and jobs roles reach messages/

Message attachments share the documents bucket of sub-project 4 (D6) under their own prefix. The GuardDuty malware protection plan and its role cover `messages/` as well as `agreements/`; the API role may read and write `messages/*` and read its scan tag; the jobs role alone may delete it. The scan role's trust keeps its `aws:SourceAccount` condition; the existing test for it stays in the renamed GuardDuty test. The role's description is left as it is, so the deploy changes only policies and prefixes.

**Files:**

- Modify: `infra/pp_infra/app_service.py`
- Modify: `infra/pp_infra/data.py`
- Modify: `infra/tests/test_app_service.py`
- Modify: `infra/tests/test_data.py`

**Interfaces:**

- `pp_infra.data`: `MESSAGE_PREFIX = "messages/"`, `SCANNED_PREFIXES = (DOCUMENT_PREFIX, MESSAGE_PREFIX)`.

- [ ] **Step 1: Write the tests**

Diff for `infra/tests/test_app_service.py`:

````diff
diff --git a/infra/tests/test_app_service.py b/infra/tests/test_app_service.py
index deae529..ab00a76 100644
--- a/infra/tests/test_app_service.py
+++ b/infra/tests/test_app_service.py
@@ -518,10 +518,14 @@ def test_api_role_reads_and_writes_documents_but_never_deletes_them(cfg: EnvConf
     statements = {s.get("Sid"): s for s in _role_statements(t, "ApiTaskTaskRole")}
     docs = statements["DocumentObjects"]
     assert docs["Action"] == ["s3:GetObject", "s3:PutObject"]
-    assert sorted(r["Fn::Join"][1][1] for r in docs["Resource"]) == ["/agreements/*", "/incoming/*"]
+    assert sorted(r["Fn::Join"][1][1] for r in docs["Resource"]) == [
+        "/agreements/*",
+        "/incoming/*",
+        "/messages/*",
+    ]
     tags = statements["DocumentScanResult"]
     assert tags["Action"] == "s3:GetObjectTagging"
-    assert tags["Resource"]["Fn::Join"][1][1] == "/agreements/*"
+    assert sorted(r["Fn::Join"][1][1] for r in tags["Resource"]) == ["/agreements/*", "/messages/*"]
     for s in statements.values():
         if "Documents" in json.dumps(s["Resource"]):
             assert "s3:DeleteObject" not in json.dumps(s["Action"])
@@ -532,13 +536,13 @@ def test_api_role_reads_and_writes_documents_but_never_deletes_them(cfg: EnvConf
     assert "Fn::ImportValue" in json.dumps(env["PP_DOCUMENTS_BUCKET"])
 
 
-def test_only_the_jobs_role_deletes_agreement_documents(cfg: EnvConfig) -> None:
+def test_only_the_jobs_role_deletes_agreement_documents_and_message_attachments(cfg: EnvConfig) -> None:
     t, _ = build(cfg)
     (delete,) = [
         s for s in _role_statements(t, "JobsTaskTaskRole") if s.get("Sid") == "PurgeAgreementDocuments"
     ]
     assert delete["Action"] == "s3:DeleteObject"
-    assert delete["Resource"]["Fn::Join"][1][1] == "/agreements/*"
+    assert sorted(r["Fn::Join"][1][1] for r in delete["Resource"]) == ["/agreements/*", "/messages/*"]
     (jobs,) = t.find_resources("AWS::ECS::TaskDefinition", {"Properties": {"Family": "pp-dev-jobs"}}).values()
     (container,) = jobs["Properties"]["ContainerDefinitions"]
     assert container["Name"] == "jobs" and container["Command"] == PURGE_COMMAND
````

Diff for `infra/tests/test_data.py`:

````diff
diff --git a/infra/tests/test_data.py b/infra/tests/test_data.py
index 50c4d68..6307e85 100644
--- a/infra/tests/test_data.py
+++ b/infra/tests/test_data.py
@@ -222,13 +222,13 @@ def test_documents_bucket_is_private_encrypted_retained_and_not_public(cfg: EnvC
     t.has_output("DocumentsBucketName", {})
 
 
-def test_guardduty_scans_and_tags_the_agreements_prefix(cfg: EnvConfig) -> None:
+def test_guardduty_scans_and_tags_the_agreements_and_messages_prefixes(cfg: EnvConfig) -> None:
     t = build(cfg)
     logical_id, _ = _bucket(t, "Documents")
     (plan,) = t.find_resources("AWS::GuardDuty::MalwareProtectionPlan").values()
     props = plan["Properties"]
     assert props["ProtectedResource"] == {
-        "S3Bucket": {"BucketName": {"Ref": logical_id}, "ObjectPrefixes": ["agreements/"]}
+        "S3Bucket": {"BucketName": {"Ref": logical_id}, "ObjectPrefixes": ["agreements/", "messages/"]}
     }
     assert props["Actions"] == {"Tagging": {"Status": "ENABLED"}}
     assert props["Role"]["Fn::GetAtt"][0].startswith("MalwareScanRole")
@@ -257,3 +257,5 @@ def test_guardduty_scans_and_tags_the_agreements_prefix(cfg: EnvConfig) -> None:
     for s in policy["Properties"]["PolicyDocument"]["Statement"]:
         actions = [s["Action"]] if isinstance(s["Action"], str) else s["Action"]
         assert "s3:DeleteObject" not in actions
+        if s["Sid"] in ("AllowPostScanTag", "AllowMalwareScan"):
+            assert sorted(r["Fn::Join"][1][1] for r in s["Resource"]) == ["/agreements/*", "/messages/*"]
````

- [ ] **Step 2: Run them and see them fail**

```bash
cd infra && uv run pytest tests/test_data.py tests/test_app_service.py -q
```

Expected: the four infra tests fail on the missing `messages/` resources and prefix.

- [ ] **Step 3: Implement**

Diff for `infra/pp_infra/app_service.py`:

````diff
diff --git a/infra/pp_infra/app_service.py b/infra/pp_infra/app_service.py
index e25e7e6..7a7a1e6 100644
--- a/infra/pp_infra/app_service.py
+++ b/infra/pp_infra/app_service.py
@@ -21,7 +21,7 @@ from constructs import Construct
 
 from pp_infra.auth import AuthStack
 from pp_infra.config import EnvConfig
-from pp_infra.data import DOCUMENT_PREFIX, DOCUMENT_UPLOAD_PREFIX, MEDIA_PREFIXES, DataStack
+from pp_infra.data import DOCUMENT_UPLOAD_PREFIX, MEDIA_PREFIXES, SCANNED_PREFIXES, DataStack
 
 ORIGIN_HEADER = "X-Origin-Verify"
 APPLICATION_RETENTION_DAYS = 180
@@ -213,15 +213,16 @@ class AppStack(cdk.Stack):
                 resources=[data.media_bucket.arn_for_objects(f"{prefix}*") for prefix in MEDIA_PREFIXES],
             )
         )
-        # Agreement documents: upload (presigned POST, signed by this role) and read incoming/, put
-        # the checked bytes to and read agreements/, read GuardDuty's tag. Never delete (jobs role only).
+        # Agreement documents and message attachments: upload (presigned POST, signed by this role)
+        # and read incoming/, put the checked bytes to and read agreements/ and messages/, read
+        # GuardDuty's tag. Never delete (jobs role only).
         api_task.task_role.add_to_principal_policy(
             iam.PolicyStatement(
                 sid="DocumentObjects",
                 actions=["s3:GetObject", "s3:PutObject"],
                 resources=[
-                    data.documents_bucket.arn_for_objects(f"{DOCUMENT_UPLOAD_PREFIX}*"),
-                    data.documents_bucket.arn_for_objects(f"{DOCUMENT_PREFIX}*"),
+                    data.documents_bucket.arn_for_objects(f"{p}*")
+                    for p in (DOCUMENT_UPLOAD_PREFIX, *SCANNED_PREFIXES)
                 ],
             )
         )
@@ -229,7 +230,7 @@ class AppStack(cdk.Stack):
             iam.PolicyStatement(
                 sid="DocumentScanResult",
                 actions=["s3:GetObjectTagging"],
-                resources=[data.documents_bucket.arn_for_objects(f"{DOCUMENT_PREFIX}*")],
+                resources=[data.documents_bucket.arn_for_objects(f"{p}*") for p in SCANNED_PREFIXES],
             )
         )
         api_task.task_role.add_to_principal_policy(
@@ -494,7 +495,8 @@ class AppStack(cdk.Stack):
 
         # --- Scheduled jobs --------------------------------------------------------------------------
         # Daily retention purge (spec 5.6; agreements spec section 8): a task definition of its own,
-        # because its role is the only one that may delete agreement documents. Same image, settings
+        # because its role is the only one that may delete agreement documents and message attachments
+        # (messages spec 10.3). Same image, settings
         # and secrets as the API, no web server and no health check.
         jobs_task = ecs.FargateTaskDefinition(
             self,
@@ -524,7 +526,7 @@ class AppStack(cdk.Stack):
             iam.PolicyStatement(
                 sid="PurgeAgreementDocuments",
                 actions=["s3:DeleteObject"],
-                resources=[data.documents_bucket.arn_for_objects(f"{DOCUMENT_PREFIX}*")],
+                resources=[data.documents_bucket.arn_for_objects(f"{p}*") for p in SCANNED_PREFIXES],
             )
         )
         self.jobs_schedule_group_name = f"{cfg.prefix}-jobs"
````

Diff for `infra/pp_infra/data.py`:

````diff
diff --git a/infra/pp_infra/data.py b/infra/pp_infra/data.py
index 9417297..c6c81ef 100644
--- a/infra/pp_infra/data.py
+++ b/infra/pp_infra/data.py
@@ -18,6 +18,10 @@ MEDIA_PREFIXES = ("uploads/", "private/", "public/")
 # expire after a day; confirmed files live under agreements/, the prefix GuardDuty scans.
 DOCUMENT_UPLOAD_PREFIX = "incoming/"
 DOCUMENT_PREFIX = "agreements/"
+# Message attachments (backend app/messages/attachments.py, messages spec D6) share the bucket and
+# the incoming/ prefix; confirmed files live under messages/, which GuardDuty scans as well.
+MESSAGE_PREFIX = "messages/"
+SCANNED_PREFIXES = (DOCUMENT_PREFIX, MESSAGE_PREFIX)
 
 
 class DataStack(cdk.Stack):
@@ -197,10 +201,10 @@ class DataStack(cdk.Stack):
                 ),
             ],
         )
-        # GuardDuty Malware Protection for S3 scans each new object under agreements/ and writes its
-        # result to the GuardDutyMalwareScanStatus object tag, which the app reads. The role follows
-        # the GuardDuty user guide's policy for a bucket with SSE-S3 (re-check it before the first
-        # deploy: see the runbook).
+        # GuardDuty Malware Protection for S3 scans each new object under agreements/ and messages/
+        # and writes its result to the GuardDutyMalwareScanStatus object tag, which the app reads. The
+        # role follows the GuardDuty user guide's policy for a bucket with SSE-S3 (re-check it before
+        # the first deploy: see the runbook).
         scan_role = iam.Role(
             self,
             "MalwareScanRole",
@@ -241,7 +245,7 @@ class DataStack(cdk.Stack):
                     "s3:PutObjectVersionTagging",
                     "s3:GetObjectVersionTagging",
                 ],
-                resources=[self.documents_bucket.arn_for_objects(f"{DOCUMENT_PREFIX}*")],
+                resources=[self.documents_bucket.arn_for_objects(f"{p}*") for p in SCANNED_PREFIXES],
             )
         )
         scan_role.add_to_policy(
@@ -271,7 +275,7 @@ class DataStack(cdk.Stack):
             iam.PolicyStatement(
                 sid="AllowMalwareScan",
                 actions=["s3:GetObject", "s3:GetObjectVersion"],
-                resources=[self.documents_bucket.arn_for_objects(f"{DOCUMENT_PREFIX}*")],
+                resources=[self.documents_bucket.arn_for_objects(f"{p}*") for p in SCANNED_PREFIXES],
             )
         )
         plan = guardduty.CfnMalwareProtectionPlan(
@@ -281,7 +285,7 @@ class DataStack(cdk.Stack):
             protected_resource=guardduty.CfnMalwareProtectionPlan.CFNProtectedResourceProperty(
                 s3_bucket=guardduty.CfnMalwareProtectionPlan.S3BucketProperty(
                     bucket_name=self.documents_bucket.bucket_name,
-                    object_prefixes=[DOCUMENT_PREFIX],
+                    object_prefixes=list(SCANNED_PREFIXES),
                 )
             ),
             actions=guardduty.CfnMalwareProtectionPlan.CFNActionsProperty(
````

- [ ] **Step 4: Run the tests and the gate**

```bash
cd infra && uv run ruff check . && uv run ruff format --check . && uv run mypy pp_infra && uv run pytest -q
```

Expected: all infra tests pass (107), including the whole-app synth test.

- [ ] **Step 5: Commit**

```bash
git add infra/pp_infra/app_service.py infra/pp_infra/data.py infra/tests/test_app_service.py infra/tests/test_data.py
git commit -m "feat(infra): GuardDuty scans message attachments; API role reads and writes them, jobs role deletes them" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```


### Task R-1: Runbook: messages live run, settings, retention and erasure

Section 15 of the dev runbook (what changes, settings, emails, attachments, the daily purge, erasure, downgrade, live check) and "Trying messages locally" (the end-to-end run of spec section 13: a tenant messages the agent with a PDF, the agent sees the badge and the logged email and replies, the tenant sees the reply and the delivery status, then switches message emails off and the next one is `suppressed`). The live run is the owner's; agents do not run it. Section 15 follows the conventions of section 14 (agreements): a pre-deploy `npx cdk diff` check run from `infra/`, the stack order of 10.0, and the scan-result checks of 14.2.

**Files:**

- Modify: `docs/runbooks/dev-setup.md`
- Modify: `docs/runbooks/local-dev.md`

**Interfaces:** none.

- [ ] **Step 1: Implement**

Diff for `docs/runbooks/dev-setup.md`:

````diff
diff --git a/docs/runbooks/dev-setup.md b/docs/runbooks/dev-setup.md
index fedf826..bf275c9 100644
--- a/docs/runbooks/dev-setup.md
+++ b/docs/runbooks/dev-setup.md
@@ -763,6 +763,57 @@ scan-result read: `AccessDenied` means the API role lacks `s3:GetObjectTagging`
 - **Downgrade:** rolling back migration `0015` deletes cancelled tenancies and every agreement record; the documents
   bucket keeps its objects (it is retained). Do not roll back after real use without a database snapshot.
 
+## 15. Messages and notifications (sub-project 7a)
+
+What changes: migration `0016` adds `conversations`, `messages`, `message_attachments`, `conversation_reads`,
+`notifications` (row-level security on all five; messages and conversations cannot be deleted by the runtime role, and a
+message can only ever be blanked by retention) and `notification_preferences` (per person, not per workspace), gives
+`notification_log` a link to the in-app entry, a `channel` and the status `suppressed`, and adds the permissions
+`messages.use` and `messages.manage` (ids 31 and 32). The agreement emails of sub-project 4 now go through the shared
+notification service: their wording is unchanged, each also creates an in-app entry, and the person who acted is no
+longer emailed about their own action. The normal deploy runs the migration (3d and 3e). `PpData-dev` widens the
+GuardDuty malware protection plan to the `messages/` prefix of the documents bucket, and `PpApp-dev` lets the API role
+read and write `messages/*` and the jobs role delete it. No new schedule, secret or third-party account; push and SMS
+are not part of 7a.
+
+- **Before the deploy (operator only):** from `infra/` with the section 1 variables exported, run
+  `npx cdk diff PpData-dev PpApp-dev`. Expect in-place changes (`[~]`) to the malware protection plan's protected
+  prefixes, the `MalwareScanRole` policy (its trust keeps the `aws:SourceAccount` condition) and the API and jobs task
+  role policies, and nothing else. Whether a change of protected prefixes updates the plan in place is not confirmed
+  here: check the `AWS::GuardDuty::MalwareProtectionPlan` page of the current CloudFormation documentation, and if the
+  diff shows the plan as `[-/+]`, deploy in a quiet period (uploads during the swap may stay "Checking file"; see the
+  live check below). Deploy `PpData-dev` before `PpApp-dev` (10.0).
+- **Settings** (all optional, defaults shown): `PP_MESSAGE_RATE_PER_HOUR` (60) successful messages per person per hour,
+  on top of the per-IP limit; `PP_MESSAGE_ATTACHMENT_MAX_BYTES` (10485760); `PP_MESSAGE_RETENTION_YEARS` (6);
+  `PP_NOTIFICATION_RETENTION_DAYS` (365). Retention periods are still subject to legal advice before go-live.
+- **Emails:** a message email names the sender's role and the address, never the message text: "You have a new
+  message from the agent about <address>". A recipient is emailed only when the conversation turns from read to unread
+  for them; agency staff are emailed only about conversations they started or wrote in (all staff get the in-app
+  entry); in a self-managed workspace the owners are always emailed. Each attempt is one `notification_log` row with
+  type and status (`sent`, `failed`, `skipped`, `suppressed`); no address, subject or body is stored.
+- **Attachments:** up to 5 PDF, JPEG or PNG files of at most 10 MB per message, uploaded to `incoming/` and stored under
+  `messages/<agency>/<conversation>/<attachment>`, so GuardDuty scans them; a file cannot be downloaded until it is
+  clean. Downloads are 5-minute links and are audited (`message.attachment_download`).
+- **Daily purge** (10.4): tenancy conversations are blanked 6 years after the tenancy ended, or 180 days after it was
+  cancelled (`PP_CANCELLED_AGREEMENT_RETENTION_DAYS`); property conversations 6 years after their last message. A purge
+  deletes the attachment objects, blanks bodies, the subject and file names, and keeps the rows (audited as
+  `conversation.purge`). Files never sent are removed after 24 hours; in-app entries and delivery rows older than
+  `PP_NOTIFICATION_RETENTION_DAYS` are deleted (audited as `notifications.purge` with counts). Output gains
+  `conversations_purged`, `unsent_attachments_purged`, `notifications_deleted` and `deliveries_deleted`. A storage error
+  skips that conversation until the next run (logged). Only the jobs task role may delete attachments.
+- **Erasure:** messages a person sent stay until their conversation's retention ends and show "Erased person"; the
+  person page says "Messages they sent are kept until <date>, then removed". Erasure deletes their in-app entries,
+  read states and notification preferences; delivery rows keep only the user id, type and status.
+- **Downgrade:** rolling back migration `0016` drops every conversation, message, attachment record, in-app entry and
+  preference, and the `suppressed` delivery rows; attachment objects stay in the documents bucket. Do not roll back
+  after real use without a database snapshot.
+- **Live check:** after the first deploy that includes this release, follow "Trying messages locally" in
+  `docs/runbooks/local-dev.md` on `https://dev.<domain>` with real inboxes. An attachment shows "Checking file" until
+  GuardDuty tags it (usually under a minute; reload the thread). If it never clears, look in the API log for an
+  error line from the scan-result read: `AccessDenied` means the API role lacks `s3:GetObjectTagging` on `messages/*`.
+  Otherwise check that the plan lists `messages/` in the GuardDuty console and run
+  `aws s3api get-object-tagging --bucket "$DOCS" --key messages/<agency>/<conversation>/<attachment>` (14.2).
+
 ## Cost control (dev)
 
 Roughly USD 90-130 per month, mostly NAT gateway, ALB and RDS. Out of hours:
````

Diff for `docs/runbooks/local-dev.md`:

````diff
diff --git a/docs/runbooks/local-dev.md b/docs/runbooks/local-dev.md
index 2bf199b..4e890c4 100644
--- a/docs/runbooks/local-dev.md
+++ b/docs/runbooks/local-dev.md
@@ -161,6 +161,39 @@ on the signed-in person.
 The browser uploads straight to moto, so the `127.0.0.1 moto` line in `/etc/hosts` (as for photos) is needed. Running
 the retention purge by hand also purges agreement files that are past their retention (output `agreements_purged`).
 
+## Trying messages locally
+
+A tenant messages the agency about their tenancy with a file attached, the agency replies, and each side sees unread
+counts, notifications and delivery status. This is the live check for sub-project 7a; agents do not run it. Locally,
+attachments go to the moto bucket `pp-local-documents`, the fake scanner marks every file clean straight away (a file
+containing the EICAR test string is marked infected), and emails are only written to the API log as
+`email not sent (log sender)` with their type.
+
+1. Have an active tenancy whose tenant has an account (see "Trying agreements locally", or activate a draft), and an
+   agency staff member besides the admin.
+2. As the tenant, open **My tenancy**: the **Messages** card reads "No conversations yet". Choose
+   **Start a conversation**, enter a subject and a message and choose **Send**. The thread opens.
+3. In the composer choose **Attach files** and pick a PDF of 10 MB or less: it shows "Uploading", then "Ready". Write
+   a short message and choose **Send**.
+4. As the agency admin, the header bell and the **Messages** menu entry show a count. Open **Messages**: the
+   conversation shows "2 unread" and "Tenant" as the last sender. No message email went to the admin or the other staff
+   member (staff are emailed only about conversations they started or wrote in). Open it, download the PDF, and reply.
+5. The API log shows one `message.received` email for the tenant. Under your reply choose **Delivery**: it reads
+   "Tenant, <name>: emailed". Send a second reply straight away: its delivery line reads "in the app only", because the
+   conversation is still unread for the tenant.
+6. As the tenant, open **Profile**: **Recent emails** lists "New message - Emailed". Untick
+   **Email me about messages**. Open the bell: the reply is listed; open it, which marks it read.
+7. As the admin, reply again. As the tenant there is a new in-app notification and no new email in the API log; under
+   the admin's reply, **Delivery** reads "Tenant, <name>: email off" (logged as `suppressed`).
+8. Optional: attach a file whose content includes the EICAR test string: it shows "This file could not be accepted"
+   and cannot be sent or downloaded. End the tenancy: the thread reads "This conversation is closed" and has no
+   composer; the landlord of the property never sees the conversation.
+
+Running the retention purge by hand also blanks conversations that are past their retention, removes attachments that
+were never sent after 24 hours, and deletes notifications and delivery rows older than
+`PP_NOTIFICATION_RETENTION_DAYS` (output `conversations_purged`, `unsent_attachments_purged`, `notifications_deleted`,
+`deliveries_deleted`).
+
 ## Using the dev S3 bucket from your laptop
 
 Optional. Both modes use the **dev Cognito pool** (client `LocalClient`, values in `backend/.env`, see step 2 above), and it
````

- [ ] **Step 2: Run the tests and the gate**

```bash
grep -c "Trying messages locally" docs/runbooks/local-dev.md && grep -c "## 15. Messages and notifications" docs/runbooks/dev-setup.md && ! grep -n $'\xe2\x80\x94' docs/runbooks/local-dev.md docs/runbooks/dev-setup.md
```

Expected: one match each; no em dash.

- [ ] **Step 3: Commit**

```bash
git add docs/runbooks/dev-setup.md docs/runbooks/local-dev.md
git commit -m "docs(runbook): messages and notifications live run, settings, retention and erasure" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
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
git diff --name-only a003db7 HEAD | xargs grep -n $'\xe2\x80\x94' ; echo "em dash check done"
git log --format='%b' a003db7..HEAD | grep -c "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
git rev-list --count a003db7..HEAD
```

Expected: no em dash listed; the trailer count equals the commit count (11).

Not verified by design: the live browser run (runbook "Trying messages locally"), anything in AWS (GuardDuty on `messages/`, SES delivery, the deployed jobs task), and `docker compose up` of the full stack.
