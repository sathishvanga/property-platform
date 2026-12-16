# Agreements (Sub-project 4) Part 04: Infrastructure, Runbook and Final Verification

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Read `2026-12-16-agreements-00-overview.md` first: its Global Constraints, owner decisions, plan-writer notes and shared contracts apply to every task here.

**Spec:** `docs/superpowers/specs/2026-12-13-agreements-design.md` (binding).

### Task I-1: Documents bucket, GuardDuty malware protection, SES identity and the jobs task

Spec section 7 and plan-writer notes 14 to 16. `PpData` gains the documents bucket (private, SSE-S3, TLS only, retained, `incoming/` expiring after a day, CORS POST from the app) and a GuardDuty Malware Protection plan tagging objects under `agreements/`. `PpApp` gains the SES domain identity (DKIM records in the hosted zone), the API settings and permissions (get and put on both prefixes, read the scan tag, send email from `no-reply@<domain>`, never delete), and a jobs task definition whose role is the only one that may delete agreement documents; the purge schedule runs it. `PpWeb` allows uploads to the documents bucket in `connect-src`. Synth and unit tests only: nothing is deployed.

**Files:**

- Modify: `infra/app.py`
- Modify: `infra/pp_infra/app_service.py`
- Modify: `infra/pp_infra/data.py`
- Modify: `infra/pp_infra/monitoring.py`
- Modify: `infra/pp_infra/web.py`
- Modify: `infra/tests/test_app_service.py`
- Modify: `infra/tests/test_data.py`
- Modify: `infra/tests/test_web.py`

**Interfaces:**

- `pp_infra.data`: `DOCUMENT_UPLOAD_PREFIX = "incoming/"`, `DOCUMENT_PREFIX = "agreements/"`, `DataStack.documents_bucket`, output `DocumentsBucketName`.
- `pp_infra.app_service`: `EMAIL_FROM_LOCAL_PART = "no-reply"`, task family `<prefix>-jobs` (container `jobs`), output `JobsTaskFamily`.
- `WebStack(..., documents_bucket=...)`; `content_security_policy(media_origin, documents_origin)`.

- [ ] **Step 1: Write the tests**

Diff for `infra/tests/test_app_service.py`:

````diff
diff --git a/infra/tests/test_app_service.py b/infra/tests/test_app_service.py
index 3441912..deae529 100644
--- a/infra/tests/test_app_service.py
+++ b/infra/tests/test_app_service.py
@@ -325,7 +325,7 @@ def test_api_media_and_retention_environment(cfg: EnvConfig) -> None:
 def test_api_role_s3_scoped_to_three_prefixes(cfg: EnvConfig) -> None:
     t, _ = build(cfg)
     statements = _role_statements(t, "ApiTaskTaskRole")
-    s3_statements = [s for s in statements if "s3:" in json.dumps(s["Action"])]
+    s3_statements = [s for s in statements if s.get("Sid") == "MediaObjects"]
     assert len(s3_statements) == 1
     st = s3_statements[0]
     assert st["Action"] == ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
@@ -353,7 +353,7 @@ def test_purge_command_is_the_backend_cli() -> None:
     assert PURGE_TASK_GROUP == "purge-applications"
 
 
-def test_purge_schedule_runs_api_task_daily_in_london(cfg: EnvConfig) -> None:
+def test_purge_schedule_runs_the_jobs_task_daily_in_london(cfg: EnvConfig) -> None:
     t, _ = build(cfg)
     t.has_resource_properties("AWS::Scheduler::ScheduleGroup", {"Name": "pp-dev-jobs"})
     (schedule,) = t.find_resources("AWS::Scheduler::Schedule").values()
@@ -367,13 +367,13 @@ def test_purge_schedule_runs_api_task_daily_in_london(cfg: EnvConfig) -> None:
     target = props["Target"]
     assert target["Arn"]["Fn::GetAtt"][0].startswith("Cluster")
     assert target["RoleArn"]["Fn::GetAtt"][0].startswith("PurgeScheduleRole")
-    assert json.loads(target["Input"]) == {"containerOverrides": [{"name": "api", "command": PURGE_COMMAND}]}
+    assert json.loads(target["Input"]) == {"containerOverrides": [{"name": "jobs", "command": PURGE_COMMAND}]}
     assert target["RetryPolicy"] == {"MaximumRetryAttempts": 2, "MaximumEventAgeInSeconds": 3600}
     ecs_params = target["EcsParameters"]
     assert ecs_params["LaunchType"] == "FARGATE"
     assert ecs_params["TaskCount"] == 1
     assert ecs_params["Group"] == PURGE_TASK_GROUP
-    assert ecs_params["TaskDefinitionArn"]["Ref"].startswith("ApiTask")
+    assert ecs_params["TaskDefinitionArn"]["Ref"].startswith("JobsTask")
     vpc = ecs_params["NetworkConfiguration"]["AwsvpcConfiguration"]
     assert vpc["AssignPublicIp"] == "DISABLED"
     (sg,) = vpc["SecurityGroups"]
@@ -381,7 +381,7 @@ def test_purge_schedule_runs_api_task_daily_in_london(cfg: EnvConfig) -> None:
     assert "DependsOn" in schedule and any(d.startswith("JobsGroup") for d in schedule["DependsOn"])
 
 
-def test_schedule_role_can_only_run_the_api_task_and_pass_its_roles(cfg: EnvConfig) -> None:
+def test_schedule_role_can_only_run_the_jobs_task_and_pass_its_roles(cfg: EnvConfig) -> None:
     t, _ = build(cfg)
     t.has_resource_properties(
         "AWS::IAM::Role",
@@ -401,13 +401,13 @@ def test_schedule_role_can_only_run_the_api_task_and_pass_its_roles(cfg: EnvConf
     statements = _role_statements(t, "PurgeScheduleRole")
     assert sorted(json.dumps(s["Action"]) for s in statements) == ['"ecs:RunTask"', '"iam:PassRole"']
     run = next(s for s in statements if s["Action"] == "ecs:RunTask")
-    assert "task-definition/pp-dev-api:*" in json.dumps(run["Resource"])
+    assert "task-definition/pp-dev-jobs:*" in json.dumps(run["Resource"])
     assert "ecs:cluster" in run["Condition"]["ArnEquals"]
     pass_role = next(s for s in statements if s["Action"] == "iam:PassRole")
     assert pass_role["Condition"] == {"StringEquals": {"iam:PassedToService": "ecs-tasks.amazonaws.com"}}
     refs = sorted(r["Fn::GetAtt"][0] for r in pass_role["Resource"])
     assert len(refs) == 2
-    assert refs[0].startswith("ApiTaskExecutionRole") and refs[1].startswith("ApiTaskTaskRole")
+    assert refs[0].startswith("JobsTaskExecutionRole") and refs[1].startswith("JobsTaskTaskRole")
 
 
 def test_jobs_security_group_reaches_database_only(cfg: EnvConfig) -> None:
@@ -511,3 +511,49 @@ def test_api_and_migrate_get_the_report_salt_secret(cfg: EnvConfig) -> None:
     for family in ("pp-dev-api", "pp-dev-migrate"):
         (container,) = _task(t, family)["ContainerDefinitions"]
         assert "PP_REPORT_IP_SALT" in {s["Name"] for s in container["Secrets"]}
+
+
+def test_api_role_reads_and_writes_documents_but_never_deletes_them(cfg: EnvConfig) -> None:
+    t, _ = build(cfg)
+    statements = {s.get("Sid"): s for s in _role_statements(t, "ApiTaskTaskRole")}
+    docs = statements["DocumentObjects"]
+    assert docs["Action"] == ["s3:GetObject", "s3:PutObject"]
+    assert sorted(r["Fn::Join"][1][1] for r in docs["Resource"]) == ["/agreements/*", "/incoming/*"]
+    tags = statements["DocumentScanResult"]
+    assert tags["Action"] == "s3:GetObjectTagging"
+    assert tags["Resource"]["Fn::Join"][1][1] == "/agreements/*"
+    for s in statements.values():
+        if "Documents" in json.dumps(s["Resource"]):
+            assert "s3:DeleteObject" not in json.dumps(s["Action"])
+    env = _api_env(t)
+    assert env["PP_DOCUMENT_SCANNER"] == "guardduty"
+    assert env["PP_EMAIL_SENDER"] == "ses"
+    assert env["PP_EMAIL_FROM"] == "no-reply@example.com"
+    assert "Fn::ImportValue" in json.dumps(env["PP_DOCUMENTS_BUCKET"])
+
+
+def test_only_the_jobs_role_deletes_agreement_documents(cfg: EnvConfig) -> None:
+    t, _ = build(cfg)
+    (delete,) = [
+        s for s in _role_statements(t, "JobsTaskTaskRole") if s.get("Sid") == "PurgeAgreementDocuments"
+    ]
+    assert delete["Action"] == "s3:DeleteObject"
+    assert delete["Resource"]["Fn::Join"][1][1] == "/agreements/*"
+    (jobs,) = t.find_resources("AWS::ECS::TaskDefinition", {"Properties": {"Family": "pp-dev-jobs"}}).values()
+    (container,) = jobs["Properties"]["ContainerDefinitions"]
+    assert container["Name"] == "jobs" and container["Command"] == PURGE_COMMAND
+    assert "HealthCheck" not in container
+    names = {e["Name"] for e in container["Environment"]}
+    assert {"PP_DOCUMENTS_BUCKET", "PP_APPLICATION_RETENTION_DAYS"} <= names
+    assert {s["Name"] for s in container["Secrets"]} == {"PP_DATABASE_SECRET", "PP_REPORT_IP_SALT"}
+
+
+def test_ses_domain_identity_and_send_permission(cfg: EnvConfig) -> None:
+    t, _ = build(cfg)
+    t.has_resource_properties("AWS::SES::EmailIdentity", {"EmailIdentity": "example.com"})
+    (send,) = [s for s in _role_statements(t, "ApiTaskTaskRole") if s.get("Sid") == "SendEmail"]
+    assert send["Action"] == "ses:SendEmail"
+    assert send["Condition"] == {"StringEquals": {"ses:FromAddress": "no-reply@example.com"}}
+    assert "SendEmail" not in json.dumps(_role_statements(t, "JobsTaskTaskRole"))
+    # DKIM records for the identity are written to the hosted zone
+    assert len(t.find_resources("AWS::Route53::RecordSet", {"Properties": {"Type": "CNAME"}})) >= 3
````

Diff for `infra/tests/test_data.py`:

````diff
diff --git a/infra/tests/test_data.py b/infra/tests/test_data.py
index 844872d..11b986f 100644
--- a/infra/tests/test_data.py
+++ b/infra/tests/test_data.py
@@ -78,18 +78,31 @@ def test_redis_encrypted(cfg: EnvConfig) -> None:
     )
 
 
-def _media(t: Template) -> tuple[str, dict]:
-    buckets = t.find_resources("AWS::S3::Bucket")
+def _bucket(t: Template, prefix: str) -> tuple[str, dict]:
+    buckets = {k: v for k, v in t.find_resources("AWS::S3::Bucket").items() if k.startswith(prefix)}
     assert len(buckets) == 1
     ((logical_id, bucket),) = buckets.items()
     return logical_id, bucket["Properties"]
 
 
-def _media_policy_statements(t: Template) -> list[dict]:
-    (policy,) = t.find_resources("AWS::S3::BucketPolicy").values()
+def _media(t: Template) -> tuple[str, dict]:
+    return _bucket(t, "Media")
+
+
+def _policy_statements(t: Template, prefix: str) -> list[dict]:
+    logical_id, _ = _bucket(t, prefix)
+    (policy,) = [
+        p
+        for p in t.find_resources("AWS::S3::BucketPolicy").values()
+        if p["Properties"]["Bucket"] == {"Ref": logical_id}
+    ]
     return policy["Properties"]["PolicyDocument"]["Statement"]
 
 
+def _media_policy_statements(t: Template) -> list[dict]:
+    return _policy_statements(t, "Media")
+
+
 def test_media_bucket_is_private_and_encrypted(cfg: EnvConfig) -> None:
     t = build(cfg)
     _, props = _media(t)
@@ -182,3 +195,62 @@ def test_media_cors_has_local_origin_in_dev_only(cfg: EnvConfig) -> None:
     assert custom["AllowedOrigins"][-1] == "http://127.0.0.1:3000"
     (prod,) = _cors(build(dataclasses.replace(cfg, env="prod")))
     assert prod["AllowedOrigins"] == ["https://prod.example.com"]
+
+
+def test_documents_bucket_is_private_encrypted_retained_and_not_public(cfg: EnvConfig) -> None:
+    t = build(cfg)
+    logical_id, props = _bucket(t, "Documents")
+    assert props["PublicAccessBlockConfiguration"] == {
+        "BlockPublicAcls": True,
+        "BlockPublicPolicy": True,
+        "IgnorePublicAcls": True,
+        "RestrictPublicBuckets": True,
+    }
+    assert props["BucketEncryption"] == {
+        "ServerSideEncryptionConfiguration": [{"ServerSideEncryptionByDefault": {"SSEAlgorithm": "AES256"}}]
+    }
+    assert t.find_resources("AWS::S3::Bucket")[logical_id]["DeletionPolicy"] == "Retain"
+    statements = _policy_statements(t, "Documents")
+    # TLS only, and nothing else: no CloudFront or public read, and no auto-delete custom resource
+    assert [(s["Effect"], s["Condition"]) for s in statements] == [
+        ("Deny", {"Bool": {"aws:SecureTransport": "false"}})
+    ]
+    rules = {r["Id"]: r for r in props["LifecycleConfiguration"]["Rules"]}
+    assert rules["expire-incoming"]["Prefix"] == "incoming/"
+    assert rules["expire-incoming"]["ExpirationInDays"] == 1
+    assert [r for r in rules.values() if "ExpirationInDays" in r] == [rules["expire-incoming"]]
+    t.has_output("DocumentsBucketName", {})
+
+
+def test_guardduty_scans_and_tags_the_agreements_prefix(cfg: EnvConfig) -> None:
+    t = build(cfg)
+    logical_id, _ = _bucket(t, "Documents")
+    (plan,) = t.find_resources("AWS::GuardDuty::MalwareProtectionPlan").values()
+    props = plan["Properties"]
+    assert props["ProtectedResource"] == {
+        "S3Bucket": {"BucketName": {"Ref": logical_id}, "ObjectPrefixes": ["agreements/"]}
+    }
+    assert props["Actions"] == {"Tagging": {"Status": "ENABLED"}}
+    assert props["Role"]["Fn::GetAtt"][0].startswith("MalwareScanRole")
+    t.has_resource_properties(
+        "AWS::IAM::Role",
+        {
+            "AssumeRolePolicyDocument": {
+                "Statement": [
+                    Match.object_like(
+                        {"Principal": {"Service": "malware-protection-plan.guardduty.amazonaws.com"}}
+                    )
+                ]
+            }
+        },
+    )
+    (policy,) = [
+        p
+        for p in t.find_resources("AWS::IAM::Policy").values()
+        if p["Properties"]["Roles"][0]["Ref"].startswith("MalwareScanRole")
+    ]
+    sids = {s["Sid"] for s in policy["Properties"]["PolicyDocument"]["Statement"]}
+    assert {"AllowPostScanTag", "AllowMalwareScan", "AllowEnableS3EventBridgeEvents"} <= sids
+    for s in policy["Properties"]["PolicyDocument"]["Statement"]:
+        actions = [s["Action"]] if isinstance(s["Action"], str) else s["Action"]
+        assert "s3:DeleteObject" not in actions
````

Diff for `infra/tests/test_web.py`:

````diff
diff --git a/infra/tests/test_web.py b/infra/tests/test_web.py
index 4804f91..e9c8b12 100644
--- a/infra/tests/test_web.py
+++ b/infra/tests/test_web.py
@@ -1,3 +1,5 @@
+import json
+
 import aws_cdk as cdk
 from aws_cdk import aws_s3 as s3
 from aws_cdk import aws_secretsmanager as secretsmanager
@@ -27,6 +29,7 @@ def build(cfg: EnvConfig) -> tuple[Template, Template]:
         cert=edge.cert,
         origin_secret=secret,
         media_bucket=media,
+        documents_bucket=s3.Bucket(holder, "Documents"),
         env=env,
         cross_region_references=True,
     )
@@ -44,13 +47,16 @@ def _behaviour(web: Template, path: str) -> dict:
 
 
 def _csp(web: Template) -> str:
-    """The CSP with the imported media domain token rendered as <MEDIA>."""
+    """The CSP with the imported bucket domain tokens rendered as <MEDIA> and <DOCUMENTS>."""
     (policy,) = web.find_resources("AWS::CloudFront::ResponseHeadersPolicy").values()
     value = policy["Properties"]["ResponseHeadersPolicyConfig"]["SecurityHeadersConfig"][
         "ContentSecurityPolicy"
     ]["ContentSecurityPolicy"]
     parts = value["Fn::Join"][1]
-    return "".join(p if isinstance(p, str) else "<MEDIA>" for p in parts)
+    return "".join(
+        p if isinstance(p, str) else "<DOCUMENTS>" if "Documents" in json.dumps(p) else "<MEDIA>"
+        for p in parts
+    )
 
 
 def test_edge_cert(cfg: EnvConfig) -> None:
@@ -168,6 +174,7 @@ def test_names_match_ci_deploy_role(cfg: EnvConfig) -> None:
         cert=edge.cert,
         origin_secret=secret,
         media_bucket=s3.Bucket(holder, "Media"),
+        documents_bucket=s3.Bucket(holder, "Documents"),
         env=env,
         cross_region_references=True,
     )
@@ -237,7 +244,7 @@ def test_web_stack_does_not_edit_media_bucket_policy(cfg: EnvConfig) -> None:
 def test_csp_allows_media_bucket_for_uploads_and_previews_only(cfg: EnvConfig) -> None:
     csp = _csp(build(cfg)[0])
     directives = dict(d.strip().split(" ", 1) for d in csp.split(";"))
-    assert directives["connect-src"] == "'self' https://<MEDIA>"
+    assert directives["connect-src"] == "'self' https://<MEDIA> https://<DOCUMENTS>"
     assert directives["img-src"] == "'self' data: https://<MEDIA>"
     assert directives["default-src"] == "'self'"
     assert directives["frame-ancestors"] == "'none'"
````

- [ ] **Step 2: Run them and see them fail**

```bash
cd infra && uv run pytest tests/test_data.py tests/test_app_service.py tests/test_web.py -q
```

Expected: the new tests find no `Documents` bucket, no `AWS::GuardDuty::MalwareProtectionPlan`, no jobs task and no SES identity; `WebStack` rejects the `documents_bucket` argument.

- [ ] **Step 3: Implement**

Diff for `infra/app.py`:

````diff
diff --git a/infra/app.py b/infra/app.py
index d482054..84d94f8 100644
--- a/infra/app.py
+++ b/infra/app.py
@@ -48,6 +48,7 @@ WebStack(
     cert=edge.cert,
     origin_secret=app_stack.origin_secret,
     media_bucket=data.media_bucket,
+    documents_bucket=data.documents_bucket,
     env=env,
     cross_region_references=True,
 )
````

Diff for `infra/pp_infra/app_service.py`:

````diff
diff --git a/infra/pp_infra/app_service.py b/infra/pp_infra/app_service.py
index b1aa26c..fa384fb 100644
--- a/infra/pp_infra/app_service.py
+++ b/infra/pp_infra/app_service.py
@@ -14,19 +14,22 @@ from aws_cdk import aws_route53_targets as targets
 from aws_cdk import aws_scheduler as scheduler
 from aws_cdk import aws_secretsmanager as secretsmanager
 from aws_cdk import aws_servicediscovery as servicediscovery
+from aws_cdk import aws_ses as ses
 from aws_cdk import aws_ssm as ssm
 from aws_cdk import custom_resources as cr
 from constructs import Construct
 
 from pp_infra.auth import AuthStack
 from pp_infra.config import EnvConfig
-from pp_infra.data import MEDIA_PREFIXES, DataStack
+from pp_infra.data import DOCUMENT_PREFIX, DOCUMENT_UPLOAD_PREFIX, MEDIA_PREFIXES, DataStack
 
 ORIGIN_HEADER = "X-Origin-Verify"
 APPLICATION_RETENTION_DAYS = 180
 PURGE_COMMAND = ["python", "-m", "app.cli", "purge-applications"]
 # ECS task group of the scheduled purge task; PpMonitoring matches stopped tasks on it.
 PURGE_TASK_GROUP = "purge-applications"
+# Transactional email (agreements spec section 6) is sent from this local part of the domain.
+EMAIL_FROM_LOCAL_PART = "no-reply"
 # Paths CloudFront and the load balancer send to the public marketplace site (spec 5a, section 9).
 # Two listener rules: a rule allows at most five condition values in total.
 SITE_PATHS = (("/to-rent*", "/property/*"), ("/sitemap.xml", "/robots.txt"))
@@ -96,6 +99,19 @@ class AppStack(cdk.Stack):
             retention=logs.RetentionDays.ONE_MONTH,
             removal_policy=cdk.RemovalPolicy.DESTROY,
         )
+        # Amazon SES: the domain identity, verified by DKIM records in the hosted zone. A new account
+        # is in the SES sandbox until production access is granted (runbook).
+        email_identity = ses.EmailIdentity(
+            self,
+            "EmailIdentity",
+            identity=ses.Identity.public_hosted_zone(
+                route53.PublicHostedZone.from_public_hosted_zone_attributes(
+                    self, "EmailZone", hosted_zone_id=cfg.hosted_zone_id, zone_name=cfg.domain_name
+                )
+            ),
+        )
+        email_from = f"{EMAIL_FROM_LOCAL_PART}@{cfg.domain_name}"
+
         image_tag = ssm.StringParameter.value_for_string_parameter(self, cfg.image_tag_param)
         image = ecs.ContainerImage.from_ecr_repository(repo, tag=image_tag)
         common_env = {
@@ -131,6 +147,10 @@ class AppStack(cdk.Stack):
                 "PP_MEDIA_BUCKET": data.media_bucket.bucket_name,
                 "PP_MEDIA_PUBLIC_BASE_URL": f"https://{cfg.web_host}/media",
                 "PP_APPLICATION_RETENTION_DAYS": str(APPLICATION_RETENTION_DAYS),
+                "PP_DOCUMENTS_BUCKET": data.documents_bucket.bucket_name,
+                "PP_DOCUMENT_SCANNER": "guardduty",
+                "PP_EMAIL_SENDER": "ses",
+                "PP_EMAIL_FROM": email_from,
             },
             secrets={
                 "PP_DATABASE_SECRET": ecs.Secret.from_secrets_manager(data.db_app_secret),
@@ -193,6 +213,35 @@ class AppStack(cdk.Stack):
                 resources=[data.media_bucket.arn_for_objects(f"{prefix}*") for prefix in MEDIA_PREFIXES],
             )
         )
+        # Agreement documents: upload (presigned POST, signed by this role) and read incoming/, write
+        # (copy) and read agreements/ and read GuardDuty's tag. Never delete: only the jobs role can.
+        api_task.task_role.add_to_principal_policy(
+            iam.PolicyStatement(
+                sid="DocumentObjects",
+                actions=["s3:GetObject", "s3:PutObject"],
+                resources=[
+                    data.documents_bucket.arn_for_objects(f"{DOCUMENT_UPLOAD_PREFIX}*"),
+                    data.documents_bucket.arn_for_objects(f"{DOCUMENT_PREFIX}*"),
+                ],
+            )
+        )
+        api_task.task_role.add_to_principal_policy(
+            iam.PolicyStatement(
+                sid="DocumentScanResult",
+                actions=["s3:GetObjectTagging"],
+                resources=[data.documents_bucket.arn_for_objects(f"{DOCUMENT_PREFIX}*")],
+            )
+        )
+        api_task.task_role.add_to_principal_policy(
+            iam.PolicyStatement(
+                sid="SendEmail",
+                actions=["ses:SendEmail"],
+                resources=[
+                    f"arn:{self.partition}:ses:{self.region}:{self.account}:identity/{email_identity.email_identity_name}"
+                ],
+                conditions={"StringEquals": {"ses:FromAddress": email_from}},
+            )
+        )
         api_task.task_role.add_to_principal_policy(
             iam.PolicyStatement(
                 sid="EraseDisablesUser",
@@ -444,15 +493,46 @@ class AppStack(cdk.Stack):
         )
 
         # --- Scheduled jobs --------------------------------------------------------------------------
-        # Daily retention purge (spec 5.6): the API task definition with the command overridden. It
-        # runs as a standalone task, so the container health check (which expects the web server)
-        # does not stop it.
+        # Daily retention purge (spec 5.6; agreements spec section 8): a task definition of its own,
+        # because its role is the only one that may delete agreement documents. Same image, settings
+        # and secrets as the API, no web server and no health check.
+        jobs_task = ecs.FargateTaskDefinition(
+            self,
+            "JobsTask",
+            family=f"{cfg.prefix}-jobs",
+            cpu=256,
+            memory_limit_mib=512,
+            runtime_platform=platform,
+        )
+        jobs_task.add_container(
+            "jobs",
+            container_name="jobs",
+            image=image,
+            command=PURGE_COMMAND,
+            environment={
+                **common_env,
+                "PP_APPLICATION_RETENTION_DAYS": str(APPLICATION_RETENTION_DAYS),
+                "PP_DOCUMENTS_BUCKET": data.documents_bucket.bucket_name,
+            },
+            secrets={
+                "PP_DATABASE_SECRET": ecs.Secret.from_secrets_manager(data.db_app_secret),
+                "PP_REPORT_IP_SALT": ecs.Secret.from_secrets_manager(report_salt),
+            },
+            logging=ecs.LogDrivers.aws_logs(stream_prefix="jobs", log_group=log_group),
+        )
+        jobs_task.task_role.add_to_principal_policy(
+            iam.PolicyStatement(
+                sid="PurgeAgreementDocuments",
+                actions=["s3:DeleteObject"],
+                resources=[data.documents_bucket.arn_for_objects(f"{DOCUMENT_PREFIX}*")],
+            )
+        )
         self.jobs_schedule_group_name = f"{cfg.prefix}-jobs"
         jobs_group = scheduler.CfnScheduleGroup(self, "JobsGroup", name=self.jobs_schedule_group_name)
         schedule_role = iam.Role(
             self,
             "PurgeScheduleRole",
-            description="EventBridge Scheduler - run the purge-applications task",
+            description="EventBridge Scheduler - run the purge-applications jobs task",
             assumed_by=iam.ServicePrincipal(
                 "scheduler.amazonaws.com",
                 conditions={"StringEquals": {"aws:SourceAccount": self.account}},
@@ -462,16 +542,16 @@ class AppStack(cdk.Stack):
             iam.PolicyStatement(
                 actions=["ecs:RunTask"],
                 resources=[
-                    f"arn:{self.partition}:ecs:{self.region}:{self.account}:task-definition/{cfg.prefix}-api:*"
+                    f"arn:{self.partition}:ecs:{self.region}:{self.account}:task-definition/{cfg.prefix}-jobs:*"
                 ],
                 conditions={"ArnEquals": {"ecs:cluster": self.cluster.cluster_arn}},
             )
         )
-        assert api_task.execution_role is not None
+        assert jobs_task.execution_role is not None
         schedule_role.add_to_policy(
             iam.PolicyStatement(
                 actions=["iam:PassRole"],
-                resources=[api_task.task_role.role_arn, api_task.execution_role.role_arn],
+                resources=[jobs_task.task_role.role_arn, jobs_task.execution_role.role_arn],
                 conditions={"StringEquals": {"iam:PassedToService": "ecs-tasks.amazonaws.com"}},
             )
         )
@@ -488,12 +568,12 @@ class AppStack(cdk.Stack):
             target=scheduler.CfnSchedule.TargetProperty(
                 arn=self.cluster.cluster_arn,
                 role_arn=schedule_role.role_arn,
-                input=json.dumps({"containerOverrides": [{"name": "api", "command": PURGE_COMMAND}]}),
+                input=json.dumps({"containerOverrides": [{"name": "jobs", "command": PURGE_COMMAND}]}),
                 retry_policy=scheduler.CfnSchedule.RetryPolicyProperty(
                     maximum_retry_attempts=2, maximum_event_age_in_seconds=3600
                 ),
                 ecs_parameters=scheduler.CfnSchedule.EcsParametersProperty(
-                    task_definition_arn=api_task.task_definition_arn,
+                    task_definition_arn=jobs_task.task_definition_arn,
                     launch_type="FARGATE",
                     platform_version="LATEST",
                     task_count=1,
@@ -519,6 +599,7 @@ class AppStack(cdk.Stack):
         cdk.CfnOutput(self, "MigrateSecurityGroupId", value=migrate_sg.security_group_id)
 
         cdk.CfnOutput(self, "ApiTaskFamily", value=f"{cfg.prefix}-api")
+        cdk.CfnOutput(self, "JobsTaskFamily", value=f"{cfg.prefix}-jobs")
         cdk.CfnOutput(self, "JobsSecurityGroupId", value=jobs_sg.security_group_id)
         cdk.CfnOutput(self, "PurgeScheduleName", value=purge.name or "")
         cdk.CfnOutput(
````

Diff for `infra/pp_infra/data.py`:

````diff
diff --git a/infra/pp_infra/data.py b/infra/pp_infra/data.py
index a20960b..8510260 100644
--- a/infra/pp_infra/data.py
+++ b/infra/pp_infra/data.py
@@ -3,6 +3,7 @@ from typing import Any
 import aws_cdk as cdk
 from aws_cdk import aws_ec2 as ec2
 from aws_cdk import aws_elasticache as elasticache
+from aws_cdk import aws_guardduty as guardduty
 from aws_cdk import aws_iam as iam
 from aws_cdk import aws_rds as rds
 from aws_cdk import aws_s3 as s3
@@ -13,6 +14,10 @@ from pp_infra.config import EnvConfig
 
 # Every key the app writes starts with one of these (backend app/listings/media_keys.py).
 MEDIA_PREFIXES = ("uploads/", "private/", "public/")
+# Agreement documents (backend app/agreements/files.py): browser uploads land in incoming/ and
+# expire after a day; confirmed files live under agreements/, the prefix GuardDuty scans.
+DOCUMENT_UPLOAD_PREFIX = "incoming/"
+DOCUMENT_PREFIX = "agreements/"
 
 
 class DataStack(cdk.Stack):
@@ -161,3 +166,123 @@ class DataStack(cdk.Stack):
             )
         )
         cdk.CfnOutput(self, "MediaBucketName", value=self.media_bucket.bucket_name)
+
+        # --- Agreement documents (agreements spec section 7) --------------------------------------
+        # Separate from the media bucket and never behind CloudFront. Retained on stack deletion:
+        # signed agreements have a legal retention period; only the daily job deletes them.
+        self.documents_bucket = s3.Bucket(
+            self,
+            "Documents",
+            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
+            encryption=s3.BucketEncryption.S3_MANAGED,
+            enforce_ssl=True,
+            versioned=False,
+            object_ownership=s3.ObjectOwnership.BUCKET_OWNER_ENFORCED,
+            removal_policy=cdk.RemovalPolicy.RETAIN,
+            cors=[
+                s3.CorsRule(
+                    allowed_methods=[s3.HttpMethods.POST],
+                    allowed_origins=[f"https://{cfg.web_host}", *([cfg.local_app_origin] if is_dev else [])],
+                    allowed_headers=["*"],
+                    max_age=3000,
+                )
+            ],
+            lifecycle_rules=[
+                s3.LifecycleRule(
+                    id="expire-incoming", prefix=DOCUMENT_UPLOAD_PREFIX, expiration=cdk.Duration.days(1)
+                ),
+                s3.LifecycleRule(
+                    id="abort-incomplete-multipart",
+                    abort_incomplete_multipart_upload_after=cdk.Duration.days(1),
+                ),
+            ],
+        )
+        # GuardDuty Malware Protection for S3 scans each new object under agreements/ and writes its
+        # result to the GuardDutyMalwareScanStatus object tag, which the app reads. The role follows
+        # the GuardDuty user guide's policy for a bucket with SSE-S3 (re-check it before the first
+        # deploy: see the runbook).
+        scan_role = iam.Role(
+            self,
+            "MalwareScanRole",
+            description="GuardDuty Malware Protection - scan and tag agreement documents",
+            assumed_by=iam.ServicePrincipal("malware-protection-plan.guardduty.amazonaws.com"),
+        )
+        rule_arn = (
+            f"arn:{self.partition}:events:{self.region}:{self.account}"
+            ":rule/DO-NOT-DELETE-AmazonGuardDutyMalwareProtectionS3*"
+        )
+        scan_role.add_to_policy(
+            iam.PolicyStatement(
+                sid="AllowManagedRuleToSendS3EventsToGuardDuty",
+                actions=["events:PutRule", "events:DeleteRule", "events:PutTargets", "events:RemoveTargets"],
+                resources=[rule_arn],
+                conditions={
+                    "StringLike": {"events:ManagedBy": "malware-protection-plan.guardduty.amazonaws.com"}
+                },
+            )
+        )
+        scan_role.add_to_policy(
+            iam.PolicyStatement(
+                sid="AllowGuardDutyToMonitorEventBridgeManagedRule",
+                actions=["events:DescribeRule", "events:ListTargetsByRule"],
+                resources=[rule_arn],
+            )
+        )
+        scan_role.add_to_policy(
+            iam.PolicyStatement(
+                sid="AllowPostScanTag",
+                actions=[
+                    "s3:PutObjectTagging",
+                    "s3:GetObjectTagging",
+                    "s3:PutObjectVersionTagging",
+                    "s3:GetObjectVersionTagging",
+                ],
+                resources=[self.documents_bucket.arn_for_objects(f"{DOCUMENT_PREFIX}*")],
+            )
+        )
+        scan_role.add_to_policy(
+            iam.PolicyStatement(
+                sid="AllowEnableS3EventBridgeEvents",
+                actions=["s3:PutBucketNotification", "s3:GetBucketNotification"],
+                resources=[self.documents_bucket.bucket_arn],
+            )
+        )
+        scan_role.add_to_policy(
+            iam.PolicyStatement(
+                sid="AllowPutValidationObject",
+                actions=["s3:PutObject"],
+                resources=[
+                    self.documents_bucket.arn_for_objects("malware-protection-resource-validation-object")
+                ],
+            )
+        )
+        scan_role.add_to_policy(
+            iam.PolicyStatement(
+                sid="AllowCheckBucketOwnership",
+                actions=["s3:ListBucket"],
+                resources=[self.documents_bucket.bucket_arn],
+            )
+        )
+        scan_role.add_to_policy(
+            iam.PolicyStatement(
+                sid="AllowMalwareScan",
+                actions=["s3:GetObject", "s3:GetObjectVersion"],
+                resources=[self.documents_bucket.arn_for_objects(f"{DOCUMENT_PREFIX}*")],
+            )
+        )
+        plan = guardduty.CfnMalwareProtectionPlan(
+            self,
+            "DocumentsMalwareProtection",
+            role=scan_role.role_arn,
+            protected_resource=guardduty.CfnMalwareProtectionPlan.CFNProtectedResourceProperty(
+                s3_bucket=guardduty.CfnMalwareProtectionPlan.S3BucketProperty(
+                    bucket_name=self.documents_bucket.bucket_name,
+                    object_prefixes=[DOCUMENT_PREFIX],
+                )
+            ),
+            actions=guardduty.CfnMalwareProtectionPlan.CFNActionsProperty(
+                tagging=guardduty.CfnMalwareProtectionPlan.CFNTaggingProperty(status="ENABLED")
+            ),
+        )
+        plan.node.add_dependency(scan_role)
+        cdk.CfnOutput(self, "DocumentsBucketName", value=self.documents_bucket.bucket_name)
````

Diff for `infra/pp_infra/monitoring.py`:

````diff
diff --git a/infra/pp_infra/monitoring.py b/infra/pp_infra/monitoring.py
index dd2d080..b69cbc5 100644
--- a/infra/pp_infra/monitoring.py
+++ b/infra/pp_infra/monitoring.py
@@ -139,7 +139,7 @@ class MonitoringStack(cdk.Stack):
                         f"{cfg.prefix} purge-applications task failed: task "
                         f"{events.EventField.from_path('$.detail.taskArn')}, stop code "
                         f"{events.EventField.from_path('$.detail.stopCode')}. Check the /{cfg.prefix}/api "
-                        "log group, stream prefix api/api/."
+                        "log group, stream prefix jobs/jobs/."
                     ),
                 )
             ],
````

Diff for `infra/pp_infra/web.py`:

````diff
diff --git a/infra/pp_infra/web.py b/infra/pp_infra/web.py
index 86ba144..c12d845 100644
--- a/infra/pp_infra/web.py
+++ b/infra/pp_infra/web.py
@@ -17,13 +17,15 @@ MEDIA_BEHAVIOUR = "/media/*"
 MEDIA_ORIGIN_PATH = "/public"
 
 
-def content_security_policy(media_origin: str) -> str:
+def content_security_policy(media_origin: str, documents_origin: str) -> str:
     """media_origin is https://<media bucket regional domain>: the browser POSTs photo uploads there
-    (connect-src) and staff previews load presigned private photos from it (img-src)."""
+    (connect-src) and staff previews load presigned private photos from it (img-src).
+    documents_origin is the agreement documents bucket: the browser POSTs uploads there only;
+    downloads are top-level navigations to a presigned URL, which the policy does not govern."""
     return (
         f"default-src 'self'; img-src 'self' data: {media_origin}; style-src 'self' 'unsafe-inline'; "
-        f"font-src 'self'; connect-src 'self' {media_origin}; frame-ancestors 'none'; base-uri 'self'; "
-        "form-action 'self' https://*.amazoncognito.com"
+        f"font-src 'self'; connect-src 'self' {media_origin} {documents_origin}; "
+        "frame-ancestors 'none'; base-uri 'self'; form-action 'self' https://*.amazoncognito.com"
     )
 
 
@@ -56,6 +58,7 @@ class WebStack(cdk.Stack):
         cert: acm.ICertificate,
         origin_secret: secretsmanager.ISecret,
         media_bucket: s3.IBucket,
+        documents_bucket: s3.IBucket,
         **kwargs: Any,
     ) -> None:
         super().__init__(scope, construct_id, **kwargs)
@@ -102,7 +105,8 @@ class WebStack(cdk.Stack):
                 ),
                 content_security_policy=cloudfront.ResponseHeadersContentSecurityPolicy(
                     content_security_policy=content_security_policy(
-                        f"https://{media_bucket.bucket_regional_domain_name}"
+                        f"https://{media_bucket.bucket_regional_domain_name}",
+                        f"https://{documents_bucket.bucket_regional_domain_name}",
                     ),
                     override=True,
                 ),
````

- [ ] **Step 4: Run the tests and the gate**

```bash
cd infra && uv run ruff check . && uv run ruff format --check . && uv run mypy pp_infra && uv run pytest -q
```

Expected: all infra tests pass, including the whole-app synth test.

- [ ] **Step 5: Commit**

```bash
git add infra/app.py infra/pp_infra/app_service.py infra/pp_infra/data.py infra/pp_infra/monitoring.py infra/pp_infra/web.py infra/tests/test_app_service.py infra/tests/test_data.py infra/tests/test_web.py
git commit -m "feat(infra): documents bucket with GuardDuty malware protection, SES identity and the jobs task" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```


### Task R-1: Runbook: agreements live run, GuardDuty and SES checks, jobs task and retention

The local live run (moto, fake scanner, logged emails), section 14 of the dev runbook (what changes, the operator's checks against AWS documentation before the first deploy, SES production access, post-deploy checks, settings, retention, erasure, downgrade), and the hand-run job instructions updated for the jobs task definition. The live browser run itself is the owner's; agents do not run it.

**Files:**

- Modify: `docs/runbooks/dev-setup.md`
- Modify: `docs/runbooks/local-dev.md`

**Interfaces:**

None (documentation).

- [ ] **Step 1: Implement**

Diff for `docs/runbooks/dev-setup.md`:

````diff
diff --git a/docs/runbooks/dev-setup.md b/docs/runbooks/dev-setup.md
index 36bfe5b..5bdf578 100644
--- a/docs/runbooks/dev-setup.md
+++ b/docs/runbooks/dev-setup.md
@@ -398,7 +398,7 @@ here needs a manual deploy.
 |---|---|
 | `PpData-dev` | Media bucket for listing photos (output `MediaBucketName`): private, all public access blocked, SSE-S3, TLS only, no versioning. `uploads/` objects expire after a day. CORS allows `POST` from `https://dev.<domain>` and, in dev, the local app origin (`http://localhost:5173`) only. Its bucket policy lets CloudFront read `public/*` and nothing else |
 | `PpWeb-dev` | `/media/*` CloudFront behaviour reading the media bucket's `public/` prefix through origin access control (1-hour cache). The content security policy also allows the media bucket's own address, for photo uploads and staff previews |
-| `PpApp-dev` | API settings `PP_MEDIA_BUCKET`, `PP_MEDIA_PUBLIC_BASE_URL`, `PP_APPLICATION_RETENTION_DAYS` (180). The API task role can read, write and delete objects under `uploads/`, `private/` and `public/` only, and can disable Cognito users (erasure). Schedule group `pp-dev-jobs` with schedule `pp-dev-purge-applications`, which runs the API task definition with `python -m app.cli purge-applications` every day at 03:00 UK time, in security group `JobsSg` (the only group besides the API and migration ones allowed into Postgres; outbound is open because the task needs AWS APIs) |
+| `PpApp-dev` | API settings `PP_MEDIA_BUCKET`, `PP_MEDIA_PUBLIC_BASE_URL`, `PP_APPLICATION_RETENTION_DAYS` (180). The API task role can read, write and delete objects under `uploads/`, `private/` and `public/` only, and can disable Cognito users (erasure). Schedule group `pp-dev-jobs` with schedule `pp-dev-purge-applications`, which runs `python -m app.cli purge-applications` every day at 03:00 UK time (on the jobs task definition since sub-project 4, section 14), in security group `JobsSg` (the only group besides the API and migration ones allowed into Postgres; outbound is open because the task needs AWS APIs) |
 | `PpMonitoring-dev` | Alarm `pp-dev-purge-schedule-dropped` and EventBridge rule `pp-dev-purge-task-failed` (emails the alarm topic) |
 | `PpAuth-dev` | Cognito self sign-up, with an emailed verification code. In dev it also has the app client `LocalClient` (callback `http://localhost:5173/api/v1/auth/callback`, output `LocalClientId`) for the laptop app |
 
@@ -465,20 +465,23 @@ pipeline. There is no separate local pool stack. Steps are in
 
 ### 10.3 Running a job by hand (purge now, or retry an erasure)
 
-Both commands run on the API task definition in the jobs security group. `purge-applications` is safe to repeat: it only
-erases applications that were rejected or withdrawn more than `PP_APPLICATION_RETENTION_DAYS` days ago.
+Both commands run in the jobs security group. `purge-applications` runs on the **jobs** task definition (output
+`JobsTaskFamily`, container `jobs`), whose role is the only one allowed to delete agreement documents;
+`retry-erasure-disable` runs on the **API** task definition (output `ApiTaskFamily`, container `api`), whose role may
+disable Cognito users. `purge-applications` is safe to repeat: it only erases applications that were rejected or
+withdrawn more than `PP_APPLICATION_RETENTION_DAYS` days ago, and agreement files past their retention (section 14).
 `retry-erasure-disable <user_id>` is the follow-up when an erasure could not disable the person's Cognito user (an audit
 row `person.erase.idp_disable` with outcome `denied` records it, and the API logs an error).
 
 ```bash
 out() { aws cloudformation describe-stacks --stack-name PpApp-dev \
   --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text; }
-CLUSTER="$(out ClusterName)"; FAMILY="$(out ApiTaskFamily)"
-SG="$(out JobsSecurityGroupId)"; SUBNETS="$(out PrivateSubnetIds)"
+CLUSTER="$(out ClusterName)"; SG="$(out JobsSecurityGroupId)"; SUBNETS="$(out PrivateSubnetIds)"
 
-COMMAND='["python","-m","app.cli","purge-applications"]'
-# or: COMMAND='["python","-m","app.cli","retry-erasure-disable","<user id>"]'
-OVERRIDES="$(jq -n --argjson c "$COMMAND" '{containerOverrides:[{name:"api",command:$c}]}')"
+FAMILY="$(out JobsTaskFamily)"; CONTAINER=jobs; COMMAND='["python","-m","app.cli","purge-applications"]'
+# or: FAMILY="$(out ApiTaskFamily)"; CONTAINER=api
+#     COMMAND='["python","-m","app.cli","retry-erasure-disable","<user id>"]'
+OVERRIDES="$(jq -n --arg n "$CONTAINER" --argjson c "$COMMAND" '{containerOverrides:[{name:$n,command:$c}]}')"
 TASK_ARN="$(aws ecs run-task --cluster "$CLUSTER" --task-definition "$FAMILY" --launch-type FARGATE \
   --group manual-job \
   --network-configuration "awsvpcConfiguration={subnets=[$SUBNETS],securityGroups=[$SG],assignPublicIp=DISABLED}" \
@@ -488,19 +491,21 @@ for i in 1 2 3 4 5 6; do   # each wait polls for up to 10 minutes; stop after ab
   [ "$i" = 6 ] && { echo "Task $TASK_ARN is still running after an hour; check it in the console" >&2; exit 1; }
 done
 aws ecs describe-tasks --cluster "$CLUSTER" --tasks "$TASK_ARN" \
-  --query "tasks[0].containers[?name=='api'] | [0].exitCode" --output text   # expect 0
-aws logs get-log-events --log-group-name /pp-dev/api --log-stream-name "api/api/${TASK_ARN##*/}" \
+  --query "tasks[0].containers[?name=='$CONTAINER'] | [0].exitCode" --output text   # expect 0
+aws logs get-log-events --log-group-name /pp-dev/api \
+  --log-stream-name "$CONTAINER/$CONTAINER/${TASK_ARN##*/}" \
   --query 'events[].message' --output text
 ```
 
 `--group manual-job` keeps hand-run tasks out of the `purge-applications` failure rule, so a failed manual run does not
-email the alarm topic; read its exit code instead. The task definition's health check expects the web server and reports
-the job container as unhealthy after about two minutes; ECS ignores that for one-off tasks and the job carries on.
+email the alarm topic; read its exit code instead. The API task definition's health check expects the web server and
+reports a retry container as unhealthy after about two minutes; ECS ignores that for one-off tasks and the job carries
+on. The jobs task definition has no health check.
 
 ### 10.4 The daily purge and its alerts
 
 The purge runs every day at **03:00 Europe/London** (the schedule `pp-dev-purge-applications` in group `pp-dev-jobs`). It
-runs the command `python -m app.cli purge-applications` on the API task definition and erases applications that were
+runs the command `python -m app.cli purge-applications` on the jobs task definition and erases applications that were
 rejected or withdrawn more than `PP_APPLICATION_RETENTION_DAYS` (180) days ago. The command has an overall time limit, so
 a hang exits non-zero instead of running on; a non-zero exit is what the failure alarm below reports. The purge also
 removes the `applicant` membership of a lead who has no unerased application left, so that person disappears from the
@@ -512,7 +517,7 @@ Two alerts cover failed runs, and both reach the alarm email:
   example the task definition or roles were changed by hand, or Fargate capacity was unavailable). Check
   `aws scheduler get-schedule ...` (10.1) and the most recent `Deploy dev` run, then run the purge by hand (10.3).
 - **"pp-dev purge-applications task failed" email:** the task started and exited non-zero, or failed to start. The email
-  gives the task ARN and stop code only. Read the log stream `api/api/<task id>` in `/pp-dev/api`, fix the cause, then run
+  gives the task ARN and stop code only. Read the log stream `jobs/jobs/<task id>` in `/pp-dev/api`, fix the cause, then run
   the purge by hand (10.3). A missed day is harmless: the next run erases everything that is due.
 
 ### 10.5 Cognito self sign-up
@@ -689,6 +694,65 @@ infrastructure, schedule or secret.
   `docs/runbooks/local-dev.md` on `https://dev.<domain>` (the public listing page is `/property/<slug>`, the request
   card is on `/apply/<slug>#viewing`).
 
+## 14. Agreements (sub-project 4)
+
+What changes: migration `0015` adds `agreements`, `agreement_signers`, `agreement_files`, `agreement_events` and
+`notification_log` (row-level security; files and events cannot be changed or deleted by the runtime role), the
+`cancelled` tenancy status and the permissions `agreements.view`, `agreements.manage`, `agreements.approve` and
+`agreements.sign` (ids 27 to 30). Every existing draft tenancy gets an agreement awaiting upload, so **existing drafts
+cannot be activated until their agreement is completed**; tenancies that are already active are not affected. Tell
+users before the deploy. `PpData-dev` gains the documents bucket and a GuardDuty malware protection plan, `PpApp-dev`
+the SES identity, new API settings and the jobs task definition, `PpWeb-dev` the documents bucket in `connect-src`.
+
+### 14.1 Before the first deploy that includes it (operator only)
+
+1. **GuardDuty Malware Protection for S3.** Check against the current AWS documentation, in eu-west-2, before
+   deploying: the service is available in the region; the IAM policy of `MalwareScanRole` in
+   `infra/pp_infra/data.py` matches the user guide's policy for a bucket with SSE-S3 (the plan fails to create, or
+   never tags, if a permission is missing); the result tag is still `GuardDutyMalwareScanStatus` with the values
+   `NO_THREATS_FOUND`, `THREATS_FOUND`, `UNSUPPORTED`, `ACCESS_DENIED` and `FAILED` (`backend/app/core/scanning.py`);
+   and the pricing (charged per GB scanned and per object). These were written from the plan, not verified against a
+   live account.
+2. **SES.** The `EmailIdentity` writes three DKIM `CNAME` records to the hosted zone; verification takes up to a few
+   hours. A new account is in the SES sandbox and can email verified addresses only: request production access for
+   eu-west-2 in the SES console (transactional mail, a low daily volume) before real tenants are invited. Mail is sent
+   from `no-reply@<domain>`.
+3. Deploy in the usual order (10.0): `PpData-dev`, then `PpApp-dev`, then `PpWeb-dev` and `PpMonitoring-dev`.
+
+### 14.2 Checks after that deploy
+
+```bash
+out() { aws cloudformation describe-stacks --stack-name "$1" \
+  --query "Stacks[0].Outputs[?OutputKey=='$2'].OutputValue" --output text; }
+DOCS="$(out PpData-dev DocumentsBucketName)"
+aws s3api get-public-access-block --bucket "$DOCS" --query PublicAccessBlockConfiguration   # all true
+aws s3api get-bucket-lifecycle-configuration --bucket "$DOCS" --query 'Rules[].{id:ID,prefix:Prefix}'
+aws guardduty list-malware-protection-plans --query 'MalwareProtectionPlans[].MalwareProtectionPlanId'
+aws sesv2 get-email-identity --email-identity "$PP_DOMAIN_NAME" --query '{verified:VerifiedForSendingStatus,dkim:DkimAttributes.Status}'
+```
+
+Then follow "Trying agreements locally" in `docs/runbooks/local-dev.md` on `https://dev.<domain>`, with real inboxes.
+After the first upload, the file shows "Checking the file..." until GuardDuty tags it (usually under a minute); the
+card refreshes by itself. If it never clears, check the plan's status in the GuardDuty console and
+`aws s3api get-object-tagging --bucket "$DOCS" --key agreements/<agency>/<agreement>/<file>`.
+
+### 14.3 Settings, retention and erasure
+
+- **Settings** (set by CDK): `PP_DOCUMENTS_BUCKET`, `PP_DOCUMENT_SCANNER=guardduty` (`fake` is refused outside local),
+  `PP_EMAIL_SENDER=ses`, `PP_EMAIL_FROM`. Optional: `PP_AGREEMENT_RETENTION_YEARS` (6) and
+  `PP_CANCELLED_AGREEMENT_RETENTION_DAYS` (180), both still subject to legal advice before go-live.
+- **Daily purge** (10.4): files of completed agreements are deleted 6 years after the tenancy ended, and of cancelled
+  agreements 180 days after cancellation; names, reasons and other parties' names are cleared, audited as
+  `agreement.purge`. Output gains `agreements_purged`. A storage error skips that agreement until the next run (logged).
+  Only the jobs task role may delete documents; the API role cannot.
+- **Erasure:** a person signing an agreement still in progress cannot be erased ("They are signing a tenancy agreement
+  that is still in progress."). Otherwise erasure goes ahead and leaves agreement files and signer records untouched;
+  the person page says "A signed agreement must be kept until <date>".
+- **Emails:** each attempt is logged in `notification_log` with its type and status (`sent`, `failed`, `skipped`); no
+  address, subject or body is stored. A failed send never undoes the action.
+- **Downgrade:** rolling back migration `0015` deletes cancelled tenancies and every agreement record; the documents
+  bucket keeps its objects (it is retained). Do not roll back after real use without a database snapshot.
+
 ## Cost control (dev)
 
 Roughly USD 90-130 per month, mostly NAT gateway, ALB and RDS. Out of hours:
````

Diff for `docs/runbooks/local-dev.md`:

````diff
diff --git a/docs/runbooks/local-dev.md b/docs/runbooks/local-dev.md
index 95ac217..6f46dff 100644
--- a/docs/runbooks/local-dev.md
+++ b/docs/runbooks/local-dev.md
@@ -125,6 +125,39 @@ reporters' IP hashes after 30 days, deletes resolved reports 12 months after res
 internal note of viewings that ended more than `PP_APPLICATION_RETENTION_DAYS` days ago; its output has
 `viewings_purged`).
 
+## Trying agreements locally
+
+The agency uploads the agreement it chose for a draft tenancy; the tenant downloads it, signs it and uploads the signed
+copy; the agency reviews and completes it, and only then can the tenancy be activated. This is the live check for
+sub-project 4; agents do not run it. Locally, documents go to the moto bucket `pp-local-documents`, the fake scanner
+marks every file clean straight away (a file containing the EICAR test string is marked infected), and emails are only
+written to the API log as `email not sent (log sender)` with their type.
+
+1. As the agency admin, open a property whose **Approval** is "Landlord decides applications" and that has a landlord
+   with an account. Create a draft tenancy with one tenant who has an account (an applicant who applied for a listing
+   of this agency, for example) and save it. The tenancy page shows the **Agreement** card: "Awaiting agency upload".
+2. Choose **Upload agreement**, pick a PDF or DOCX of 20 MB or less, fill in the title, keep the jurisdiction, tick
+   "I confirm we are responsible for choosing a suitable agreement for this tenancy" and choose **Upload**. The card
+   shows "Waiting for landlord approval"; the API log shows an `agreement.approval_needed` email for the landlord.
+3. Sign in as the landlord (switch membership from Profile if needed), open the tenancy from the property page,
+   download the agreement and choose **Approve agreement**.
+4. As the admin, choose **Send for signature**, optionally tick the landlord as a signer, and send. The tenant's
+   `agreement.released` email appears in the API log.
+5. As the tenant (the applicant membership), open **Agreement** in the menu: "Ready to sign". Download it, then choose
+   **Upload signed copy** with a PDF, JPEG or PNG. The section says the copy was received and will be checked.
+6. As the admin, choose **Start review**, then **Accept** the tenant's copy (try **Ask for a correction** first if you
+   like: the tenant sees the reason and uploads again; both uploads stay in **Versions and copies**). When every
+   signer is accepted, choose **Mark completed** and pick the executed copy.
+7. **Activate tenancy** is now enabled. Activate it: the tenant gets the tenant role and **My tenancy** shows **Your
+   agreement** with the final signed copy.
+8. Optional: on another draft, upload a file whose content includes the EICAR test string
+   `X5O!P%@AP[4\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*`: the file shows "This file could not be
+   accepted" and cannot be downloaded or released. Then choose **Delete draft** on a draft whose agreement has an
+   upload: it reads **Cancel draft** and the draft is kept as "Cancelled".
+
+The browser uploads straight to moto, so the `127.0.0.1 moto` line in `/etc/hosts` (as for photos) is needed. Running
+the retention purge by hand also purges agreement files that are past their retention (output `agreements_purged`).
+
 ## Using the dev S3 bucket from your laptop
 
 Optional. Both modes use the **dev Cognito pool** (client `LocalClient`, values in `backend/.env`, see step 2 above), and it
````

- [ ] **Step 2: Run the tests and the gate**

```bash
grep -c "Trying agreements locally" docs/runbooks/local-dev.md && grep -c "## 14. Agreements" docs/runbooks/dev-setup.md && ! grep -n $'\xe2\x80\x94' docs/runbooks/local-dev.md docs/runbooks/dev-setup.md
```

Expected: one match each; no em dash.

- [ ] **Step 3: Commit**

```bash
git add docs/runbooks/dev-setup.md docs/runbooks/local-dev.md
git commit -m "docs(runbook): agreements live run, GuardDuty and SES checks, jobs task and retention" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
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
git diff --name-only ab8446b HEAD | xargs grep -n $'\xe2\x80\x94' ; echo "em dash check done"
git log --format='%b' ab8446b..HEAD | grep -c "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```

Expected: no em dash listed; the trailer count equals the number of commits on the branch (9).

Not verified by design: the live browser run (runbook "Trying agreements locally"), anything in AWS (GuardDuty, SES, the deployed jobs task), and `docker compose up` of the full stack.
