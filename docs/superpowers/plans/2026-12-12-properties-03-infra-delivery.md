# Properties and Tenancies Plan 3 - Infrastructure and Delivery Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give the dev environment what sub-project 2 needs: a private media bucket for listing photos served publicly through CloudFront `/media/*` only after publish, scoped app permissions and settings, a daily scheduled `purge-applications` task with failure alerting, Cognito self sign-up for applicants, an operator-run end-to-end applicant-to-tenant journey and updated runbooks. The public listings delivery group (L1) is recorded as blocked.

**Architecture:** The media bucket lives in `PpData-dev` and carries its own bucket policy (CloudFront may read `public/*` only). `PpWeb-dev` re-imports the bucket by attributes and adds a `/media/*` behaviour (OAC, origin path `/public`, a viewer-request function that strips `/media`), plus the bucket's regional domain in the CSP for presigned uploads and previews. `PpApp-dev` grants the API task role object access on the three key prefixes and `cognito-idp:AdminDisableUser`, adds the media and retention settings, and owns an EventBridge Scheduler schedule (group `pp-dev-jobs`) that runs the API task definition with `python -m app.cli purge-applications` daily at 03:00 Europe/London. `PpMonitoring-dev` alarms when the schedule drops an invocation and emails when the purge task stops with an error. `PpAuth-dev` (and `PpLocalDevAuth`) enable self sign-up with code verification.

**Tech Stack:** As the Foundation infra plan: AWS CDK v2 Python (`aws-cdk-lib` 2.173.4, L1 `aws_scheduler` because the scheduler L2 is not in this version), pytest with `aws_cdk.assertions`, Playwright 1.66 with `@aws-sdk/client-cognito-identity-provider` 3.1189.0.

**Spec:** `docs/superpowers/specs/2026-12-12-properties-tenancies-design.md` (sections 4, 5.6, 7, 9, 11, 12), with `docs/superpowers/plans/2026-12-12-properties-00-overview.md` (binding contract) and `docs/superpowers/specs/2026-12-11-foundation-design.md`.

## Global Constraints

See the overview file (`2026-12-12-properties-00-overview.md`) and the Foundation overview. Infra-specific, unchanged from the Foundation infra plan:

- Region `eu-west-2`; `PpEdgeCert-dev` in `us-east-1` (`cross_region_references=True`).
- Resource names and descriptions use hyphens, never em dashes; names are prefixed `pp-dev-` (stacks `Pp...-dev`).
- No secret values in code, CDK context, `cdk.json` or GitHub.
- Agents never run `cdk deploy` and never call AWS. Every infra task is verified with `uv run pytest -q`, ruff, mypy and the credential-free synth:
  `env -i HOME="$HOME" PATH="$PATH" PP_ENV=dev PP_AWS_ACCOUNT=123456789012 PP_DOMAIN_NAME=example.com PP_HOSTED_ZONE_ID=Z0123456789ABC PP_ALARM_EMAIL=ops@example.test PP_GITHUB_REPO=owner/repo npx cdk synth --quiet -o "$(mktemp -d)"`
  run from `infra/` after `uv sync --frozen && npm ci`. No context lookups may be added (no `Vpc.from_lookup`, no `HostedZone.from_lookup`).
- Dev removal policy: everything except RDS (`SNAPSHOT`) and the Cognito pools (`RETAIN`, Foundation) is destroyed with its stack; the media bucket is emptied on destroy like the web bucket.
- Infra tests build stacks with the `cfg` fixture from `infra/tests/conftest.py` and need no AWS credentials.

## Conventions for every task

- Run infra commands from `infra/`: `uv run pytest -q`, `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy pp_infra`, then the credential-free synth above. That set is "the infra gate" below.
- Commits use Conventional Commits and end with `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`. Stage explicit paths only.
- The code in this plan was prototyped against the real `infra/` tree at the time of writing (CDK 2.173.4): the full suite passed (68 tests) and the whole app synthesised with no warnings and no dependency cycle. If the real files have moved on since, keep their changes and apply the shown edits around them.

## Contract additions

Names introduced here that other tasks, the backend or the runbook rely on:

| Name | Where | Meaning |
|---|---|---|
| `MEDIA_PREFIXES = ("uploads/", "private/", "public/")` | `infra/pp_infra/data.py` (I1) | The only key prefixes the app role may touch; must match `backend/app/listings/media_keys.py` (B6) |
| `DataStack.media_bucket: s3.Bucket` | `data.py` (I1) | The media bucket; stack output `MediaBucketName` |
| `WebStack(..., media_bucket: s3.IBucket)` | `infra/pp_infra/web.py` (I1) | New required keyword argument |
| `content_security_policy(media_origin: str) -> str`, `MEDIA_BEHAVIOUR = "/media/*"`, `MEDIA_ORIGIN_PATH = "/public"` | `web.py` (I1) | CSP builder; CloudFront path and origin path |
| `APPLICATION_RETENTION_DAYS = 180`, `PURGE_COMMAND = ["python", "-m", "app.cli", "purge-applications"]`, `PURGE_TASK_GROUP = "purge-applications"` | `infra/pp_infra/app_service.py` (I2) | Scheduled job constants |
| `AppStack.jobs_schedule_group_name` (`pp-dev-jobs`); outputs `ApiTaskFamily`, `JobsSecurityGroupId`, `PurgeScheduleName` | `app_service.py` (I2) | Used by `PpMonitoring` and the runbook |
| `MonitoringStack(..., cluster: ecs.ICluster, jobs_schedule_group: str, purge_task_group: str)` | `infra/pp_infra/monitoring.py` (I2) | New required keyword arguments |
| ECS env on the `api` container: `PP_MEDIA_BUCKET` (bucket name), `PP_MEDIA_PUBLIC_BASE_URL=https://<web host>/media`, `PP_APPLICATION_RETENTION_DAYS=180` | I2 | Backend settings `media_bucket`, `media_public_base_url`, `application_retention_days` (overview) |
| Public photo URL = `PP_MEDIA_PUBLIC_BASE_URL + "/" + public_key(...)` without its leading `public/`, i.e. `https://<web host>/media/{listing_slug}/{photo_id}/{size}.webp` | I1 / B9 | CloudFront strips `/media`, the origin path adds `/public` |
| Backend S3 client (B6): `app.core.media.s3_client_kwargs(settings)` sets region `eu-west-2`, SigV4 and regional virtual-hosted addressing in AWS (path style only when `s3_endpoint_url` is set); B6's unit test asserts the presigned URL shape `https://<bucket>.s3.eu-west-2.amazonaws.com/` | B6 | That exact origin is what the CSP allows in `connect-src` and `img-src`; runbook 10.1 re-checks it once in dev |
| Backend: `MediaStore.get` maps `NoSuchKey`/404 and `AccessDenied`/403 to one `MediaNotFound`, because the app role has no `s3:ListBucket` | B6 (confirmed) | Lets the role stay object-only |
| `confirmSelfSignUp(email)`, `signUpOnHostedUi(page, email, password)`, `signInOnHostedUi(page, email, password)` | `e2e/support/cognito.ts` (I4) | e2e helpers |
| `tinyPng(width, height)` | `e2e/support/image.ts` (I4) | Generates a valid PNG buffer for the photo upload |
| UI accessible names used by `e2e/tests/lettings.spec.ts` | I4 | Listed in Task I4 Step 1; they must match the frontend plan (F3-F7) |

## Decisions made while planning

1. **No cross-stack cycle for the OAC grant.** CDK's `S3BucketOrigin.with_origin_access_control` on a bucket from another stack adds a statement to that bucket's policy with the distribution id (PpData -> PpWeb) while PpWeb already references the bucket (PpWeb -> PpData), which is a cycle; it would also grant `*` rather than `public/*`. So the bucket policy statement is written in `PpData` (`s3:GetObject` on `public/*`, principal `cloudfront.amazonaws.com`, `AWS:SourceAccount` = this account, `AWS:SourceArn` like `arn:aws:cloudfront::<account>:distribution/*`), and `PpWeb` re-imports the bucket with `Bucket.from_bucket_attributes` so CDK does not try to edit the policy (its warning is acknowledged with a reason). The wildcard distribution id is the same trade-off CDK itself makes for KMS keys with OAC; it is acceptable because `public/*` only ever holds published listing photos. A whole-app synth test asserts PpData depends on neither PpWeb nor PpApp.
2. **`/media` prefix is stripped by a CloudFront Function.** With origin path `/public`, CloudFront would request `public/media/<slug>/...`. A viewer-request function on `/media/*` rewrites the URI to `/<slug>/...` so the key becomes `public/<slug>/...` as spec section 7 defines.
3. **Media cache policy has a 1-hour TTL, not the managed CachingOptimized (1 day default).** Closing a listing or deleting a photo removes its public copy; a short TTL stops CloudFront serving it within the hour (safer reading of "caching optimised"). No cookies, headers or query strings in the key; compression off (WebP).
4. **CSP gains the media bucket origin.** The browser POSTs uploads straight to S3 and staff previews load presigned `private/` URLs from S3, both blocked by the Foundation CSP (`connect-src 'self'`, `img-src 'self' data:`). Only `https://<bucket regional domain>` is added, to those two directives only.
5. **CORS allows any request header.** `XMLHttpRequest` upload progress forces a preflight; `allowed_headers=["*"]` avoids breaking it. The security control is the single allowed origin (`https://<web host>`) and method (`POST`) plus the presigned policy conditions.
6. **No `s3:ListBucket` for the app role.** Least privilege; consequence for the backend recorded under contract additions.
7. **Scheduler uses L1 `CfnSchedule`** (no L2 in CDK 2.173.4). Target is the cluster ARN with `EcsParameters` (Fargate, private subnets, no public IP), `Input` = `{"containerOverrides":[{"name":"api","command":PURGE_COMMAND}]}`, retry 2 attempts within 1 hour. The schedule role may run only `task-definition/pp-dev-api:*` on this cluster (`ecs:cluster` condition) and pass only the API task and execution roles to `ecs-tasks.amazonaws.com`; it trusts `scheduler.amazonaws.com` with `aws:SourceAccount`.
8. **A dedicated `JobsSg`** with Postgres ingress only (no Redis, no ALB) runs the scheduled task, instead of reusing the service group.
9. **Container health check on the scheduled task.** The API container's health check expects the web server; ECS ignores health status for standalone tasks (not part of a service), so the purge task is not stopped by it. No separate task definition is created.
10. **"Alarm on failed runs" has two parts.** A CloudWatch alarm on `AWS/Scheduler` `InvocationDroppedCount` for schedule group `pp-dev-jobs` (the schedule could not start the task after retries), and an EventBridge rule on `ECS Task State Change` for task group `purge-applications`, `lastStatus=STOPPED`, with a non-zero container exit code or `stopCode=TaskFailedToStart`, which publishes an ids-only message to the existing alarm topic. Scheduler metrics alone cannot see a task that started and then failed.
11. **Deploy role (`PpCicd-dev`) needs no new permissions.** CloudFormation creates the bucket, schedule and roles through the CDK bootstrap roles; the workflow's own S3 writes still target only `ppweb-dev-site*`; it never touches photos. A guard test asserts the deploy role has no media bucket or scheduler access.
12. **Self sign-up also applies to `PpLocalDevAuth`** (same `AuthStack` class), so local development can exercise the apply flow; the operator redeploys that stack by hand because `'Pp*-dev'` does not match it.
13. **The Cognito verification email** is a code (`CONFIRM_WITH_CODE`) with subject "Verify your email for Property Platform". Cognito's default sender limit (50 emails a day) is documented in the runbook; SES is out of scope.
14. **e2e confirms the self-signed-up applicant with admin calls** (`AdminConfirmSignUp` plus `email_verified=true`) instead of reading the emailed code, so the run needs no mailbox access. The hosted UI sign-up form is still driven through the browser.
15. **e2e photo is generated in code** (a valid PNG built with `node:zlib`), so no binary fixture is committed.
16. **Local S3 details (moto) are owned by B6.** The local-dev runbook in I4 documents the compose service and variables B6 defines; Task I4 Step 7 reconciles the documented values with B6's merged `docker-compose.yml` and settings.

---
### Task I1: Media bucket (`PpData`) and CloudFront `/media/*` (`PpWeb`)

**Depends on:** - (wave 1)

**Files:**
- Modify: `infra/pp_infra/data.py` (media bucket, its policy, output, `MEDIA_PREFIXES`)
- Modify: `infra/pp_infra/web.py` (media origin and behaviour, rewrite function, cache policy, CSP)
- Modify: `infra/app.py` (pass `media_bucket` to `WebStack`)
- Test: `infra/tests/test_data.py` (append), `infra/tests/test_web.py` (replace), `infra/tests/test_app_synth.py` (create)

**Interfaces:**
- Consumes: `EnvConfig` (`web_host`, `prefix`, `account`), existing `DataStack`, `WebStack`, `ORIGIN_HEADER`.
- Produces:
  - `pp_infra.data.MEDIA_PREFIXES: tuple[str, str, str] = ("uploads/", "private/", "public/")`
  - `DataStack.media_bucket: s3.Bucket`; CloudFormation output `MediaBucketName`.
  - `WebStack.__init__(self, scope, construct_id, *, cfg: EnvConfig, cert: acm.ICertificate, origin_secret: secretsmanager.ISecret, media_bucket: s3.IBucket, **kwargs)`
  - `pp_infra.web.content_security_policy(media_origin: str) -> str`, `MEDIA_BEHAVIOUR = "/media/*"`, `MEDIA_ORIGIN_PATH = "/public"`.
  - Public URL shape `https://<web host>/media/<listing_slug>/<photo_id>/<size>.webp` -> S3 key `public/<listing_slug>/<photo_id>/<size>.webp`.

- [ ] **Step 1: Write the failing data stack tests**

Append to `infra/tests/test_data.py` (the existing imports `cdk`, `Match`, `Template`, `EnvConfig`, `DataStack`, `NetworkStack` and the `build(cfg)` helper stay as they are):

```python
def _media(t: Template) -> tuple[str, dict]:
    buckets = t.find_resources("AWS::S3::Bucket")
    assert len(buckets) == 1
    ((logical_id, bucket),) = buckets.items()
    return logical_id, bucket["Properties"]


def _media_policy_statements(t: Template) -> list[dict]:
    (policy,) = t.find_resources("AWS::S3::BucketPolicy").values()
    return policy["Properties"]["PolicyDocument"]["Statement"]


def test_media_bucket_is_private_and_encrypted(cfg: EnvConfig) -> None:
    t = build(cfg)
    _, props = _media(t)
    assert props["PublicAccessBlockConfiguration"] == {
        "BlockPublicAcls": True,
        "BlockPublicPolicy": True,
        "IgnorePublicAcls": True,
        "RestrictPublicBuckets": True,
    }
    assert props["BucketEncryption"] == {
        "ServerSideEncryptionConfiguration": [{"ServerSideEncryptionByDefault": {"SSEAlgorithm": "AES256"}}]
    }
    assert props["OwnershipControls"] == {"Rules": [{"ObjectOwnership": "BucketOwnerEnforced"}]}
    assert "VersioningConfiguration" not in props
    t.has_output("MediaBucketName", {})


def test_media_bucket_enforces_ssl(cfg: EnvConfig) -> None:
    deny = [s for s in _media_policy_statements(build(cfg)) if s["Effect"] == "Deny"]
    assert len(deny) == 1
    assert deny[0]["Action"] == "s3:*"
    assert deny[0]["Condition"] == {"Bool": {"aws:SecureTransport": "false"}}


def test_media_uploads_expire_after_one_day(cfg: EnvConfig) -> None:
    _, props = _media(build(cfg))
    rules = {r["Id"]: r for r in props["LifecycleConfiguration"]["Rules"]}
    assert rules["expire-uploads"] == {
        "Id": "expire-uploads",
        "Prefix": "uploads/",
        "ExpirationInDays": 1,
        "Status": "Enabled",
    }
    assert rules["abort-incomplete-multipart"]["AbortIncompleteMultipartUpload"] == {"DaysAfterInitiation": 1}
    # nothing outside uploads/ ever expires
    assert [r for r in rules.values() if "ExpirationInDays" in r] == [rules["expire-uploads"]]


def test_media_cors_allows_post_from_web_origin_only(cfg: EnvConfig) -> None:
    _, props = _media(build(cfg))
    assert props["CorsConfiguration"] == {
        "CorsRules": [
            {
                "AllowedMethods": ["POST"],
                "AllowedOrigins": ["https://dev.example.com"],
                "AllowedHeaders": ["*"],
                "MaxAge": 3000,
            }
        ]
    }


def test_cloudfront_reads_public_prefix_only(cfg: EnvConfig) -> None:
    t = build(cfg)
    logical_id, _ = _media(t)
    statements = _media_policy_statements(t)
    cloudfront = [s for s in statements if s.get("Principal") == {"Service": "cloudfront.amazonaws.com"}]
    assert len(cloudfront) == 1
    st = cloudfront[0]
    assert st["Effect"] == "Allow"
    assert st["Action"] == "s3:GetObject"
    assert st["Resource"] == {"Fn::Join": ["", [{"Fn::GetAtt": [logical_id, "Arn"]}, "/public/*"]]}
    assert st["Condition"]["StringEquals"] == {"AWS:SourceAccount": cfg.account}
    assert st["Condition"]["ArnLike"]["AWS:SourceArn"] == {
        "Fn::Join": ["", ["arn:", {"Ref": "AWS::Partition"}, f":cloudfront::{cfg.account}:distribution/*"]]
    }
    # No statement grants anyone (other than the auto-delete custom resource, on destroy) more.
    for s in statements:
        if s["Effect"] == "Allow" and s is not st:
            assert "CustomS3AutoDeleteObjects" in str(s["Principal"])
```

- [ ] **Step 2: Write the failing web stack tests**

Replace `infra/tests/test_web.py` with (existing tests kept; the build helpers now pass a media bucket; the CloudFront function count is 2 and the OAC count is 2; the `/api/*` checks find the behaviour by path because there are now two behaviours):

```python
import aws_cdk as cdk
from aws_cdk import aws_s3 as s3
from aws_cdk import aws_secretsmanager as secretsmanager
from aws_cdk.assertions import Match, Template

from pp_infra.config import EnvConfig
from pp_infra.web import EdgeCertStack, WebStack


def build(cfg: EnvConfig) -> tuple[Template, Template]:
    app = cdk.App()
    edge = EdgeCertStack(
        app,
        "Edge",
        cfg=cfg,
        env=cdk.Environment(account=cfg.account, region="us-east-1"),
        cross_region_references=True,
    )
    env = cdk.Environment(account=cfg.account, region=cfg.region)
    holder = cdk.Stack(app, "Holder", env=env)
    secret = secretsmanager.Secret(holder, "S")
    media = s3.Bucket(holder, "Media")
    web = WebStack(
        app,
        "Web",
        cfg=cfg,
        cert=edge.cert,
        origin_secret=secret,
        media_bucket=media,
        env=env,
        cross_region_references=True,
    )
    return Template.from_stack(web), Template.from_stack(edge)


def _distribution_config(web: Template) -> dict:
    (dist,) = web.find_resources("AWS::CloudFront::Distribution").values()
    return dist["Properties"]["DistributionConfig"]


def _behaviour(web: Template, path: str) -> dict:
    (behaviour,) = [b for b in _distribution_config(web)["CacheBehaviors"] if b["PathPattern"] == path]
    return behaviour


def _csp(web: Template) -> str:
    """The CSP with the imported media domain token rendered as <MEDIA>."""
    (policy,) = web.find_resources("AWS::CloudFront::ResponseHeadersPolicy").values()
    value = policy["Properties"]["ResponseHeadersPolicyConfig"]["SecurityHeadersConfig"][
        "ContentSecurityPolicy"
    ]["ContentSecurityPolicy"]
    parts = value["Fn::Join"][1]
    return "".join(p if isinstance(p, str) else "<MEDIA>" for p in parts)


def test_edge_cert(cfg: EnvConfig) -> None:
    _, edge = build(cfg)
    edge.has_resource_properties("AWS::CertificateManager::Certificate", {"DomainName": "dev.example.com"})


def test_bucket_is_private(cfg: EnvConfig) -> None:
    web, _ = build(cfg)
    web.has_resource_properties(
        "AWS::S3::Bucket",
        {
            "PublicAccessBlockConfiguration": {
                "BlockPublicAcls": True,
                "BlockPublicPolicy": True,
                "IgnorePublicAcls": True,
                "RestrictPublicBuckets": True,
            }
        },
    )
    # one OAC for the site bucket, one for the media bucket (/media/*)
    web.resource_count_is("AWS::CloudFront::OriginAccessControl", 2)


def test_distribution_routes_and_headers(cfg: EnvConfig) -> None:
    web, _ = build(cfg)
    web.has_resource_properties(
        "AWS::CloudFront::Distribution",
        {
            "DistributionConfig": Match.object_like(
                {
                    "Aliases": ["dev.example.com"],
                    "CacheBehaviors": Match.array_with(
                        [
                            Match.object_like(
                                {
                                    "PathPattern": "/api/*",
                                    "ViewerProtocolPolicy": "redirect-to-https",
                                    "AllowedMethods": Match.array_with(["POST", "DELETE"]),
                                }
                            )
                        ]
                    ),
                    "DefaultCacheBehavior": Match.object_like(
                        {"FunctionAssociations": [Match.object_like({"EventType": "viewer-request"})]}
                    ),
                    "Origins": Match.array_with(
                        [
                            Match.object_like(
                                {
                                    "DomainName": "origin.dev.example.com",
                                    "OriginCustomHeaders": [
                                        Match.object_like({"HeaderName": "X-Origin-Verify"})
                                    ],
                                }
                            )
                        ]
                    ),
                }
            )
        },
    )
    web.has_resource_properties(
        "AWS::CloudFront::ResponseHeadersPolicy",
        {
            "ResponseHeadersPolicyConfig": Match.object_like(
                {
                    "Name": "pp-dev-security",
                    "SecurityHeadersConfig": Match.object_like(
                        {
                            "StrictTransportSecurity": Match.object_like(
                                {"AccessControlMaxAgeSec": 63072000, "Preload": True}
                            ),
                            "FrameOptions": {"FrameOption": "DENY", "Override": True},
                            "ContentSecurityPolicy": Match.object_like({"Override": True}),
                        }
                    ),
                }
            )
        },
    )
    web.resource_count_is("AWS::Route53::RecordSet", 2)
    web.resource_count_is("AWS::CloudFront::Function", 2)
    assert "CustomErrorResponses" not in str(web.to_json())


def test_api_forwards_everything_and_never_caches(cfg: EnvConfig) -> None:
    # Cookie (__Host-session), X-CSRF-Token, X-Membership-Id and X-Forwarded-For all reach the
    # origin: managed policy ALL_VIEWER_EXCEPT_HOST_HEADER forwards every viewer header and cookie;
    # CachingDisabled keeps responses out of the cache.
    web, _ = build(cfg)
    behaviour = _behaviour(web, "/api/*")
    assert behaviour["CachePolicyId"] == "4135ea2d-6df8-44a3-9df3-4b5a84be39ad"
    assert behaviour["OriginRequestPolicyId"] == "b689b0a8-53d0-40ab-baf2-68738e2966ac"


def test_names_match_ci_deploy_role(cfg: EnvConfig) -> None:
    # cicd.py grants s3 on arn:aws:s3:::ppweb-dev-site*; the auto-generated bucket name is
    # <stack>-<logical id>-<suffix> lowercased, so stack PpWeb-dev + logical id Site... must hold.
    app = cdk.App()
    edge = EdgeCertStack(
        app,
        f"PpEdgeCert-{cfg.env}",
        cfg=cfg,
        env=cdk.Environment(account=cfg.account, region="us-east-1"),
        cross_region_references=True,
    )
    env = cdk.Environment(account=cfg.account, region=cfg.region)
    holder = cdk.Stack(app, "Holder", env=env)
    secret = secretsmanager.Secret(holder, "S")
    web = WebStack(
        app,
        f"PpWeb-{cfg.env}",
        cfg=cfg,
        cert=edge.cert,
        origin_secret=secret,
        media_bucket=s3.Bucket(holder, "Media"),
        env=env,
        cross_region_references=True,
    )
    template = Template.from_stack(web)
    (bucket_id,) = template.find_resources("AWS::S3::Bucket").keys()
    assert f"{web.stack_name}-{bucket_id}".lower().startswith(f"ppweb-{cfg.env}-site")
    template.has_output("BucketName", {})
    template.has_output("DistributionId", {})


def test_media_behaviour_reads_public_prefix_through_oac(cfg: EnvConfig) -> None:
    web, _ = build(cfg)
    media = _behaviour(web, "/media/*")
    assert media["AllowedMethods"] == ["GET", "HEAD"]
    assert media["ViewerProtocolPolicy"] == "redirect-to-https"
    assert media["Compress"] is False
    (association,) = media["FunctionAssociations"]
    assert association["EventType"] == "viewer-request"
    (origin,) = [o for o in _distribution_config(web)["Origins"] if o["Id"] == media["TargetOriginId"]]
    assert origin["OriginPath"] == "/public"
    assert "OriginAccessControlId" in origin
    assert "Fn::ImportValue" in str(origin["DomainName"])
    web.resource_count_is("AWS::CloudFront::OriginAccessControl", 2)


def test_media_function_strips_media_prefix(cfg: EnvConfig) -> None:
    web, _ = build(cfg)
    functions = web.find_resources(
        "AWS::CloudFront::Function", {"Properties": {"Name": "pp-dev-media-rewrite"}}
    )
    (fn,) = functions.values()
    code = fn["Properties"]["FunctionCode"]
    assert "request.uri.replace(/^\\/media\\//, '/')" in code


def test_media_cache_is_short_and_ignores_viewer_input(cfg: EnvConfig) -> None:
    web, _ = build(cfg)
    web.has_resource_properties(
        "AWS::CloudFront::CachePolicy",
        {
            "CachePolicyConfig": Match.object_like(
                {
                    "Name": "pp-dev-media",
                    "DefaultTTL": 3600,
                    "MaxTTL": 3600,
                    "MinTTL": 0,
                    "ParametersInCacheKeyAndForwardedToOrigin": Match.object_like(
                        {
                            "CookiesConfig": {"CookieBehavior": "none"},
                            "HeadersConfig": {"HeaderBehavior": "none"},
                            "QueryStringsConfig": {"QueryStringBehavior": "none"},
                        }
                    ),
                }
            )
        },
    )


def test_web_stack_does_not_edit_media_bucket_policy(cfg: EnvConfig) -> None:
    # The bucket policy lives in PpData; a policy here would replace it or create a stack cycle.
    web, _ = build(cfg)
    policies = web.find_resources("AWS::S3::BucketPolicy")
    assert all("Site" in str(p["Properties"]["Bucket"]) for p in policies.values())


def test_csp_allows_media_bucket_for_uploads_and_previews_only(cfg: EnvConfig) -> None:
    csp = _csp(build(cfg)[0])
    directives = dict(d.strip().split(" ", 1) for d in csp.split(";"))
    assert directives["connect-src"] == "'self' https://<MEDIA>"
    assert directives["img-src"] == "'self' data: https://<MEDIA>"
    assert directives["default-src"] == "'self'"
    assert directives["frame-ancestors"] == "'none'"
    assert directives["form-action"] == "'self' https://*.amazoncognito.com"
```

- [ ] **Step 3: Write the failing whole-app synth test**

Create `infra/tests/test_app_synth.py`. It runs the real `app.py` with only the operator variables (no AWS credentials, no context), so any dependency cycle, lookup or unacknowledged warning fails the suite, not just the CI synth step:

```python
import json
import os
import subprocess
import sys
from pathlib import Path

INFRA = Path(__file__).resolve().parent.parent
OPERATOR_ENV = {
    "PP_ENV": "dev",
    "PP_AWS_ACCOUNT": "123456789012",
    "PP_DOMAIN_NAME": "example.com",
    "PP_HOSTED_ZONE_ID": "Z0123456789ABC",
    "PP_ALARM_EMAIL": "ops@example.test",
    "PP_GITHUB_REPO": "owner/repo",
}


def test_whole_app_synthesises_without_credentials_or_cycles(tmp_path: Path) -> None:
    # The real app.py, with no AWS variables at all: a dependency cycle or a lookup fails here.
    env = {"HOME": os.environ.get("HOME", "/tmp"), "PATH": os.environ["PATH"], **OPERATOR_ENV}
    env["CDK_OUTDIR"] = str(tmp_path)
    result = subprocess.run(
        [sys.executable, "app.py"], cwd=INFRA, env=env, capture_output=True, text=True, timeout=300
    )
    assert result.returncode == 0, result.stderr
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    artifacts = manifest["artifacts"]
    data_deps = artifacts["PpData-dev"].get("dependencies", [])
    assert not any(d.startswith(("PpWeb", "PpApp", "PpMonitoring")) for d in data_deps)
    assert "PpData-dev" in artifacts["PpWeb-dev"]["dependencies"]
    warnings = [
        e["data"]
        for a in artifacts.values()
        for entries in a.get("metadata", {}).values()
        for e in entries
        if e["type"] in ("aws:cdk:warning", "aws:cdk:error")
    ]
    assert warnings == []
```

- [ ] **Step 4: Run the tests to verify they fail**

Run (in `infra/`): `uv run pytest -q tests/test_data.py tests/test_web.py tests/test_app_synth.py`
Expected: FAIL. `test_data.py` media tests fail on `assert len(buckets) == 1` (0 buckets); every `test_web.py` test fails with `TypeError: ... got an unexpected keyword argument 'media_bucket'`; `test_app_synth.py` fails on `assert "PpData-dev" in artifacts["PpWeb-dev"]["dependencies"]`.

- [ ] **Step 5: Implement the media bucket**

In `infra/pp_infra/data.py`:

1. Replace the import block and add the prefix constant, so the top of the file reads:

```python
from typing import Any

import aws_cdk as cdk
from aws_cdk import aws_ec2 as ec2
from aws_cdk import aws_elasticache as elasticache
from aws_cdk import aws_iam as iam
from aws_cdk import aws_rds as rds
from aws_cdk import aws_s3 as s3
from aws_cdk import aws_secretsmanager as secretsmanager
from constructs import Construct

from pp_infra.config import EnvConfig

# Every key the app writes starts with one of these (backend app/listings/media_keys.py).
MEDIA_PREFIXES = ("uploads/", "private/", "public/")
```

2. Append at the end of `DataStack.__init__` (after `self.redis_url = ...`):

```python
        # --- Listing photos -----------------------------------------------------------------------
        # Private bucket. The browser uploads to uploads/ with a presigned POST; the API writes
        # private/ and public/. CloudFront (PpWeb) reads public/ only, through OAC.
        self.media_bucket = s3.Bucket(
            self,
            "Media",
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            encryption=s3.BucketEncryption.S3_MANAGED,
            enforce_ssl=True,
            versioned=False,
            object_ownership=s3.ObjectOwnership.BUCKET_OWNER_ENFORCED,
            removal_policy=cdk.RemovalPolicy.DESTROY,
            auto_delete_objects=True,
            cors=[
                s3.CorsRule(
                    allowed_methods=[s3.HttpMethods.POST],
                    allowed_origins=[f"https://{cfg.web_host}"],
                    allowed_headers=["*"],
                    max_age=3000,
                )
            ],
            lifecycle_rules=[
                s3.LifecycleRule(id="expire-uploads", prefix="uploads/", expiration=cdk.Duration.days(1)),
                s3.LifecycleRule(
                    id="abort-incomplete-multipart",
                    abort_incomplete_multipart_upload_after=cdk.Duration.days(1),
                ),
            ],
        )
        # Written here, not by the CloudFront origin in PpWeb: an OAC origin on a bucket from another
        # stack would put the distribution id into this stack's bucket policy (PpData -> PpWeb) while
        # PpWeb already reads the bucket (PpWeb -> PpData), a dependency cycle. The distribution id is
        # therefore matched by wildcard within this account; the grant covers public/* only, which
        # holds published listing photos that are public by design.
        self.media_bucket.add_to_resource_policy(
            iam.PolicyStatement(
                sid="CloudFrontReadsPublicPhotosOnly",
                principals=[iam.ServicePrincipal("cloudfront.amazonaws.com")],
                actions=["s3:GetObject"],
                resources=[self.media_bucket.arn_for_objects("public/*")],
                conditions={
                    "StringEquals": {"AWS:SourceAccount": self.account},
                    "ArnLike": {
                        "AWS:SourceArn": f"arn:{self.partition}:cloudfront::{self.account}:distribution/*"
                    },
                },
            )
        )
        cdk.CfnOutput(self, "MediaBucketName", value=self.media_bucket.bucket_name)
```

- [ ] **Step 6: Implement the media route and CSP**

Replace `infra/pp_infra/web.py` with:

```python
from typing import Any

import aws_cdk as cdk
from aws_cdk import aws_certificatemanager as acm
from aws_cdk import aws_cloudfront as cloudfront
from aws_cdk import aws_cloudfront_origins as origins
from aws_cdk import aws_route53 as route53
from aws_cdk import aws_route53_targets as targets
from aws_cdk import aws_s3 as s3
from aws_cdk import aws_secretsmanager as secretsmanager
from constructs import Construct

from pp_infra.app_service import ORIGIN_HEADER
from pp_infra.config import EnvConfig

MEDIA_BEHAVIOUR = "/media/*"
MEDIA_ORIGIN_PATH = "/public"


def content_security_policy(media_origin: str) -> str:
    """media_origin is https://<media bucket regional domain>: the browser POSTs photo uploads there
    (connect-src) and staff previews load presigned private photos from it (img-src)."""
    return (
        f"default-src 'self'; img-src 'self' data: {media_origin}; style-src 'self' 'unsafe-inline'; "
        f"font-src 'self'; connect-src 'self' {media_origin}; frame-ancestors 'none'; base-uri 'self'; "
        "form-action 'self' https://*.amazoncognito.com"
    )


def _zone(scope: Construct, cfg: EnvConfig) -> route53.IHostedZone:
    return route53.HostedZone.from_hosted_zone_attributes(
        scope, "Zone", hosted_zone_id=cfg.hosted_zone_id, zone_name=cfg.domain_name
    )


class EdgeCertStack(cdk.Stack):
    """CloudFront requires its certificate in us-east-1."""

    def __init__(self, scope: Construct, construct_id: str, *, cfg: EnvConfig, **kwargs: Any) -> None:
        super().__init__(scope, construct_id, **kwargs)
        self.cert = acm.Certificate(
            self,
            "WebCert",
            domain_name=cfg.web_host,
            validation=acm.CertificateValidation.from_dns(_zone(self, cfg)),
        )


class WebStack(cdk.Stack):
    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        cfg: EnvConfig,
        cert: acm.ICertificate,
        origin_secret: secretsmanager.ISecret,
        media_bucket: s3.IBucket,
        **kwargs: Any,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)
        # Re-imported by attributes so the OAC origin below does not try to edit the bucket policy,
        # which lives in PpData (see data.py: that avoids a PpData <-> PpWeb dependency cycle).
        media = s3.Bucket.from_bucket_attributes(
            self,
            "MediaBucket",
            bucket_arn=media_bucket.bucket_arn,
            bucket_regional_domain_name=media_bucket.bucket_regional_domain_name,
        )
        cdk.Annotations.of(self).acknowledge_warning(
            "@aws-cdk/aws-cloudfront-origins:updateImportedBucketPolicyOac",
            "The media bucket policy is defined in PpData and allows CloudFront to read public/* only",
        )
        # Logical id "Site" keeps the bucket name under ppweb-<env>-site*, which the CI role targets.
        self.bucket = s3.Bucket(
            self,
            "Site",
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            encryption=s3.BucketEncryption.S3_MANAGED,
            enforce_ssl=True,
            removal_policy=cdk.RemovalPolicy.DESTROY,
            auto_delete_objects=True,
        )
        headers = cloudfront.ResponseHeadersPolicy(
            self,
            "Security",
            response_headers_policy_name=f"{cfg.prefix}-security",
            security_headers_behavior=cloudfront.ResponseSecurityHeadersBehavior(
                strict_transport_security=cloudfront.ResponseHeadersStrictTransportSecurity(
                    access_control_max_age=cdk.Duration.days(730),
                    include_subdomains=True,
                    preload=True,
                    override=True,
                ),
                content_type_options=cloudfront.ResponseHeadersContentTypeOptions(override=True),
                referrer_policy=cloudfront.ResponseHeadersReferrerPolicy(
                    referrer_policy=cloudfront.HeadersReferrerPolicy.STRICT_ORIGIN_WHEN_CROSS_ORIGIN,
                    override=True,
                ),
                frame_options=cloudfront.ResponseHeadersFrameOptions(
                    frame_option=cloudfront.HeadersFrameOption.DENY, override=True
                ),
                content_security_policy=cloudfront.ResponseHeadersContentSecurityPolicy(
                    content_security_policy=content_security_policy(
                        f"https://{media_bucket.bucket_regional_domain_name}"
                    ),
                    override=True,
                ),
            ),
        )
        spa_rewrite = cloudfront.Function(
            self,
            "SpaRewrite",
            function_name=f"{cfg.prefix}-spa-rewrite",
            runtime=cloudfront.FunctionRuntime.JS_2_0,
            code=cloudfront.FunctionCode.from_inline(
                "function handler(event) {\n"
                "  var uri = event.request.uri;\n"
                "  if (!uri.includes('.')) { event.request.uri = '/index.html'; }\n"
                "  return event.request;\n"
                "}"
            ),
        )
        # /media/<slug>/<photo>/<size>.webp -> s3://<media>/public/<slug>/<photo>/<size>.webp: the
        # origin path adds /public, this function removes the /media prefix CloudFront would forward.
        media_rewrite = cloudfront.Function(
            self,
            "MediaRewrite",
            function_name=f"{cfg.prefix}-media-rewrite",
            runtime=cloudfront.FunctionRuntime.JS_2_0,
            code=cloudfront.FunctionCode.from_inline(
                "function handler(event) {\n"
                "  var request = event.request;\n"
                "  request.uri = request.uri.replace(/^\\/media\\//, '/');\n"
                "  return request;\n"
                "}"
            ),
        )
        # Short default TTL: a closed listing's photos are deleted from public/ and should stop being
        # served within the hour, not after the managed policy's one-day default.
        media_cache = cloudfront.CachePolicy(
            self,
            "MediaCache",
            cache_policy_name=f"{cfg.prefix}-media",
            comment="Published listing photos",
            default_ttl=cdk.Duration.hours(1),
            min_ttl=cdk.Duration.seconds(0),
            max_ttl=cdk.Duration.hours(1),
            cookie_behavior=cloudfront.CacheCookieBehavior.none(),
            header_behavior=cloudfront.CacheHeaderBehavior.none(),
            query_string_behavior=cloudfront.CacheQueryStringBehavior.none(),
        )
        api_origin = origins.HttpOrigin(
            cfg.origin_host,
            protocol_policy=cloudfront.OriginProtocolPolicy.HTTPS_ONLY,
            custom_headers={ORIGIN_HEADER: origin_secret.secret_value.unsafe_unwrap()},
        )
        self.distribution = cloudfront.Distribution(
            self,
            "Cdn",
            comment=f"{cfg.prefix} web and api",
            domain_names=[cfg.web_host],
            certificate=cert,
            minimum_protocol_version=cloudfront.SecurityPolicyProtocol.TLS_V1_2_2021,
            price_class=cloudfront.PriceClass.PRICE_CLASS_100,
            default_root_object="index.html",
            default_behavior=cloudfront.BehaviorOptions(
                origin=origins.S3BucketOrigin.with_origin_access_control(self.bucket),
                viewer_protocol_policy=cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
                cache_policy=cloudfront.CachePolicy.CACHING_OPTIMIZED,
                response_headers_policy=headers,
                compress=True,
                function_associations=[
                    cloudfront.FunctionAssociation(
                        function=spa_rewrite, event_type=cloudfront.FunctionEventType.VIEWER_REQUEST
                    )
                ],
            ),
            additional_behaviors={
                # CloudFront -> ALB -> ECS: X-Forwarded-For ends with client, CloudFront (2 trusted hops).
                "/api/*": cloudfront.BehaviorOptions(
                    origin=api_origin,
                    viewer_protocol_policy=cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
                    allowed_methods=cloudfront.AllowedMethods.ALLOW_ALL,
                    cache_policy=cloudfront.CachePolicy.CACHING_DISABLED,
                    origin_request_policy=cloudfront.OriginRequestPolicy.ALL_VIEWER_EXCEPT_HOST_HEADER,
                    response_headers_policy=headers,
                ),
                MEDIA_BEHAVIOUR: cloudfront.BehaviorOptions(
                    origin=origins.S3BucketOrigin.with_origin_access_control(
                        media,
                        origin_path=MEDIA_ORIGIN_PATH,
                        origin_access_levels=[cloudfront.AccessLevel.READ],
                    ),
                    viewer_protocol_policy=cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
                    allowed_methods=cloudfront.AllowedMethods.ALLOW_GET_HEAD,
                    cache_policy=media_cache,
                    response_headers_policy=headers,
                    compress=False,
                    function_associations=[
                        cloudfront.FunctionAssociation(
                            function=media_rewrite, event_type=cloudfront.FunctionEventType.VIEWER_REQUEST
                        )
                    ],
                ),
            },
        )
        zone = _zone(self, cfg)
        alias = route53.RecordTarget.from_alias(targets.CloudFrontTarget(self.distribution))
        route53.ARecord(self, "WebA", zone=zone, record_name=cfg.web_host, target=alias)
        route53.AaaaRecord(self, "WebAaaa", zone=zone, record_name=cfg.web_host, target=alias)
        cdk.CfnOutput(self, "BucketName", value=self.bucket.bucket_name)
        cdk.CfnOutput(self, "DistributionId", value=self.distribution.distribution_id)
```

- [ ] **Step 7: Wire the bucket into the app**

In `infra/app.py`, add `media_bucket=data.media_bucket,` to the `WebStack(...)` call, directly after `origin_secret=app_stack.origin_secret,`:

```python
WebStack(
    app,
    f"PpWeb-{cfg.env}",
    cfg=cfg,
    cert=edge.cert,
    origin_secret=app_stack.origin_secret,
    media_bucket=data.media_bucket,
    env=env,
    cross_region_references=True,
)
```

- [ ] **Step 8: Run the tests to verify they pass**

Run (in `infra/`): `uv run pytest -q`
Expected: PASS, all tests (the Foundation tests plus 5 new data tests, 5 new web tests and the synth test).

- [ ] **Step 9: Infra gate**

Run (in `infra/`):
```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy pp_infra
env -i HOME="$HOME" PATH="$PATH" PP_ENV=dev PP_AWS_ACCOUNT=123456789012 PP_DOMAIN_NAME=example.com \
  PP_HOSTED_ZONE_ID=Z0123456789ABC PP_ALARM_EMAIL=ops@example.test PP_GITHUB_REPO=owner/repo \
  npx cdk synth --quiet -o "$(mktemp -d)"
```
Expected: `All checks passed!`, `... files already formatted`, `Success: no issues found in 10 source files`, and synth exits 0 with no output (no warnings, no cycle error such as `'PpWeb-dev' depends on 'PpData-dev' ... Adding this dependency would create a cyclic reference`).

- [ ] **Step 10: Commit**

```bash
git add infra/pp_infra/data.py infra/pp_infra/web.py infra/app.py \
  infra/tests/test_data.py infra/tests/test_web.py infra/tests/test_app_synth.py
git commit -m "feat(infra): media bucket and CloudFront /media route for listing photos

Private SSE-S3 bucket in PpData with uploads/ expiry, POST-only CORS from the
web origin and a bucket policy letting CloudFront read public/* only. PpWeb
re-imports it (no stack cycle), serves /media/* through OAC with origin path
/public, and allows the bucket origin in the CSP for uploads and previews.

Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task I2: App role permissions, settings, scheduled purge task and alarm

**Depends on:** I1

**Files:**
- Modify: `infra/pp_infra/app_service.py` (task role S3 and Cognito statements, API env, `JobsSg`, schedule group, schedule role, schedule, outputs)
- Modify: `infra/pp_infra/monitoring.py` (dropped-invocation alarm, failed-task rule)
- Modify: `infra/app.py` (pass cluster, schedule group and task group to `MonitoringStack`)
- Test: `infra/tests/test_app_service.py` (edit one test, append), `infra/tests/test_monitoring.py` (replace), `infra/tests/test_cicd.py` (append)

**Interfaces:**
- Consumes: `DataStack.media_bucket`, `MEDIA_PREFIXES` (I1); `AuthStack.user_pool`; existing `AppStack` internals (`api_task`, `self.cluster`, `log_group` with stream prefix `api`).
- Produces:
  - `pp_infra.app_service.APPLICATION_RETENTION_DAYS = 180`, `PURGE_COMMAND = ["python", "-m", "app.cli", "purge-applications"]`, `PURGE_TASK_GROUP = "purge-applications"`.
  - `AppStack.jobs_schedule_group_name: str` (`f"{cfg.prefix}-jobs"`); outputs `ApiTaskFamily` (`pp-dev-api`), `JobsSecurityGroupId`, `PurgeScheduleName` (`pp-dev-purge-applications`).
  - API container env: `PP_MEDIA_BUCKET`, `PP_MEDIA_PUBLIC_BASE_URL` (`https://<web host>/media`), `PP_APPLICATION_RETENTION_DAYS` (`180`). The migrate container is unchanged.
  - API task role: `s3:GetObject`, `s3:PutObject`, `s3:DeleteObject` on `<media>/uploads/*`, `<media>/private/*`, `<media>/public/*`; `cognito-idp:AdminDisableUser` on the user pool.
  - `MonitoringStack.__init__(..., db: rds.DatabaseInstance, cluster: ecs.ICluster, jobs_schedule_group: str, purge_task_group: str, **kwargs)`; alarm `pp-dev-purge-schedule-dropped`; rule `pp-dev-purge-task-failed`.
  - Scheduled task logs: log group `/pp-dev/api`, stream `api/api/<task-id>`.

- [ ] **Step 1: Write the failing app stack tests**

In `infra/tests/test_app_service.py`:

1. Replace the import block at the top with:

```python
import json

import aws_cdk as cdk
import pytest
from aws_cdk.assertions import Match, Template

from pp_infra.app_service import PURGE_COMMAND, PURGE_TASK_GROUP, AppStack
from pp_infra.auth import AuthStack
from pp_infra.config import EnvConfig
from pp_infra.data import DataStack
from pp_infra.network import NetworkStack
from pp_infra.registry import RegistryStack
```

2. Replace `test_ingress_only_from_api_and_migrate_groups` with (the jobs group adds a third Postgres rule and no Redis rule):

```python
def test_ingress_only_from_api_and_migrate_groups(cfg: EnvConfig) -> None:
    t, _ = build(cfg)
    ingress = t.find_resources("AWS::EC2::SecurityGroupIngress")
    # Postgres: API, migrate and scheduled jobs. Redis: API and migrate only.
    for port, groups in ((5432, 3), (6379, 2)):
        rules = [r["Properties"] for r in ingress.values() if r["Properties"].get("FromPort") == port]
        assert len(rules) == groups
        assert all("SourceSecurityGroupId" in r and "CidrIp" not in r for r in rules)
        assert len({str(r["SourceSecurityGroupId"]) for r in rules}) == groups
```

3. Append:

```python
def _api_env(t: Template) -> dict[str, object]:
    tds = t.find_resources("AWS::ECS::TaskDefinition", {"Properties": {"Family": "pp-dev-api"}})
    (td,) = tds.values()
    (container,) = td["Properties"]["ContainerDefinitions"]
    return {e["Name"]: e["Value"] for e in container["Environment"]}


def _role_statements(t: Template, role_logical_prefix: str) -> list[dict]:
    out: list[dict] = []
    for pol in t.find_resources("AWS::IAM::Policy").values():
        roles = pol["Properties"]["Roles"]
        if any(r["Ref"].startswith(role_logical_prefix) for r in roles):
            out.extend(pol["Properties"]["PolicyDocument"]["Statement"])
    return out


def test_api_media_and_retention_environment(cfg: EnvConfig) -> None:
    t, _ = build(cfg)
    env = _api_env(t)
    assert env["PP_MEDIA_PUBLIC_BASE_URL"] == "https://dev.example.com/media"
    assert env["PP_APPLICATION_RETENTION_DAYS"] == "180"
    assert "Fn::ImportValue" in json.dumps(env["PP_MEDIA_BUCKET"])
    # migrations never touch media
    (migrate,) = t.find_resources(
        "AWS::ECS::TaskDefinition", {"Properties": {"Family": "pp-dev-migrate"}}
    ).values()
    names = {e["Name"] for e in migrate["Properties"]["ContainerDefinitions"][0]["Environment"]}
    assert "PP_MEDIA_BUCKET" not in names


def test_api_role_s3_scoped_to_three_prefixes(cfg: EnvConfig) -> None:
    t, _ = build(cfg)
    statements = _role_statements(t, "ApiTaskTaskRole")
    s3_statements = [s for s in statements if "s3:" in json.dumps(s["Action"])]
    assert len(s3_statements) == 1
    st = s3_statements[0]
    assert st["Action"] == ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
    suffixes = sorted(r["Fn::Join"][1][1] for r in st["Resource"])
    assert suffixes == ["/private/*", "/public/*", "/uploads/*"]
    # no bucket-level or wildcard S3 actions anywhere in the template
    for pol in t.find_resources("AWS::IAM::Policy").values():
        for s in pol["Properties"]["PolicyDocument"]["Statement"]:
            actions = [s["Action"]] if isinstance(s["Action"], str) else s["Action"]
            assert not any(a in ("s3:*", "s3:ListBucket", "s3:PutBucketPolicy") for a in actions)


def test_only_api_role_can_disable_cognito_users(cfg: EnvConfig) -> None:
    t, _ = build(cfg)
    disable = [
        s for s in _role_statements(t, "ApiTaskTaskRole") if s["Action"] == "cognito-idp:AdminDisableUser"
    ]
    assert len(disable) == 1
    assert "Fn::ImportValue" in json.dumps(disable[0]["Resource"])
    assert "AdminDisableUser" not in json.dumps(_role_statements(t, "MigrateTaskTaskRole"))


def test_purge_command_is_the_backend_cli() -> None:
    assert PURGE_COMMAND == ["python", "-m", "app.cli", "purge-applications"]
    assert PURGE_TASK_GROUP == "purge-applications"


def test_purge_schedule_runs_api_task_daily_in_london(cfg: EnvConfig) -> None:
    t, _ = build(cfg)
    t.has_resource_properties("AWS::Scheduler::ScheduleGroup", {"Name": "pp-dev-jobs"})
    (schedule,) = t.find_resources("AWS::Scheduler::Schedule").values()
    props = schedule["Properties"]
    assert props["Name"] == "pp-dev-purge-applications"
    assert props["GroupName"] == "pp-dev-jobs"
    assert props["ScheduleExpression"] == "cron(0 3 * * ? *)"
    assert props["ScheduleExpressionTimezone"] == "Europe/London"
    assert props["FlexibleTimeWindow"] == {"Mode": "OFF"}
    assert props["State"] == "ENABLED"
    target = props["Target"]
    assert target["Arn"]["Fn::GetAtt"][0].startswith("Cluster")
    assert target["RoleArn"]["Fn::GetAtt"][0].startswith("PurgeScheduleRole")
    assert json.loads(target["Input"]) == {"containerOverrides": [{"name": "api", "command": PURGE_COMMAND}]}
    assert target["RetryPolicy"] == {"MaximumRetryAttempts": 2, "MaximumEventAgeInSeconds": 3600}
    ecs_params = target["EcsParameters"]
    assert ecs_params["LaunchType"] == "FARGATE"
    assert ecs_params["TaskCount"] == 1
    assert ecs_params["Group"] == PURGE_TASK_GROUP
    assert ecs_params["TaskDefinitionArn"]["Ref"].startswith("ApiTask")
    vpc = ecs_params["NetworkConfiguration"]["AwsvpcConfiguration"]
    assert vpc["AssignPublicIp"] == "DISABLED"
    (sg,) = vpc["SecurityGroups"]
    assert sg["Fn::GetAtt"][0].startswith("JobsSg")
    assert "DependsOn" in schedule and any(d.startswith("JobsGroup") for d in schedule["DependsOn"])


def test_schedule_role_can_only_run_the_api_task_and_pass_its_roles(cfg: EnvConfig) -> None:
    t, _ = build(cfg)
    t.has_resource_properties(
        "AWS::IAM::Role",
        {
            "AssumeRolePolicyDocument": {
                "Statement": [
                    Match.object_like(
                        {
                            "Principal": {"Service": "scheduler.amazonaws.com"},
                            "Condition": {"StringEquals": {"aws:SourceAccount": cfg.account}},
                        }
                    )
                ]
            }
        },
    )
    statements = _role_statements(t, "PurgeScheduleRole")
    assert sorted(json.dumps(s["Action"]) for s in statements) == ['"ecs:RunTask"', '"iam:PassRole"']
    run = next(s for s in statements if s["Action"] == "ecs:RunTask")
    assert "task-definition/pp-dev-api:*" in json.dumps(run["Resource"])
    assert "ecs:cluster" in run["Condition"]["ArnEquals"]
    pass_role = next(s for s in statements if s["Action"] == "iam:PassRole")
    assert pass_role["Condition"] == {"StringEquals": {"iam:PassedToService": "ecs-tasks.amazonaws.com"}}
    refs = sorted(r["Fn::GetAtt"][0] for r in pass_role["Resource"])
    assert len(refs) == 2
    assert refs[0].startswith("ApiTaskExecutionRole") and refs[1].startswith("ApiTaskTaskRole")


def test_jobs_security_group_reaches_database_only(cfg: EnvConfig) -> None:
    t, _ = build(cfg)
    (jobs_id,) = t.find_resources(
        "AWS::EC2::SecurityGroup", {"Properties": {"GroupDescription": "Scheduled jobs - database only"}}
    ).keys()
    ingress = t.find_resources("AWS::EC2::SecurityGroupIngress")
    from_jobs = [
        r["Properties"]
        for r in ingress.values()
        if jobs_id in json.dumps(r["Properties"].get("SourceSecurityGroupId", ""))
    ]
    assert [r["FromPort"] for r in from_jobs] == [5432]
```

- [ ] **Step 2: Write the failing monitoring and deploy-role tests**

Replace `infra/tests/test_monitoring.py` with (the existing alarm assertions are kept; the alarm count becomes 7):

```python
import json

import aws_cdk as cdk
from aws_cdk.assertions import Match, Template

from pp_infra.app_service import PURGE_TASK_GROUP, AppStack
from pp_infra.auth import AuthStack
from pp_infra.config import EnvConfig
from pp_infra.data import DataStack
from pp_infra.monitoring import MonitoringStack
from pp_infra.network import NetworkStack
from pp_infra.registry import RegistryStack


def build(cfg: EnvConfig) -> Template:
    app = cdk.App()
    env = cdk.Environment(account=cfg.account, region=cfg.region)
    net = NetworkStack(app, "Net", cfg=cfg, env=env)
    data = DataStack(app, "Data", cfg=cfg, vpc=net.vpc, env=env)
    auth = AuthStack(
        app,
        "Auth",
        name="pp-dev",
        domain_prefix="pp-dev-x",
        app_base_urls=["https://dev.example.com"],
        env=env,
    )
    reg = RegistryStack(app, "Reg", cfg=cfg, env=env)
    a = AppStack(app, "App", cfg=cfg, vpc=net.vpc, data=data, auth=auth, repo=reg.repo, env=env)
    mon = MonitoringStack(
        app,
        "Mon",
        cfg=cfg,
        alb=a.alb,
        target_group=a.target_group,
        service=a.service,
        db=data.db,
        cluster=a.cluster,
        jobs_schedule_group=a.jobs_schedule_group_name,
        purge_task_group=PURGE_TASK_GROUP,
        env=env,
    )
    return Template.from_stack(mon)


def test_topic_and_subscription(cfg: EnvConfig) -> None:
    t = build(cfg)
    t.has_resource_properties("AWS::SNS::Topic", {"TopicName": "pp-dev-alarms"})
    t.has_resource_properties(
        "AWS::SNS::Subscription", {"Protocol": "email", "Endpoint": "alerts@example.com"}
    )


def test_alarms(cfg: EnvConfig) -> None:
    t = build(cfg)
    t.resource_count_is("AWS::CloudWatch::Alarm", 7)
    t.has_resource_properties(
        "AWS::CloudWatch::Alarm",
        {
            "AlarmName": "pp-dev-api-5xx",
            "MetricName": "HTTPCode_Target_5XX_Count",
            "Threshold": 5,
            "AlarmActions": [Match.any_value()],
            "OKActions": [Match.any_value()],
        },
    )
    t.has_resource_properties(
        "AWS::CloudWatch::Alarm",
        {
            "AlarmName": "pp-dev-api-p95-latency",
            "ExtendedStatistic": "p95",
            "Threshold": 1,
            "EvaluationPeriods": 5,
            "DatapointsToAlarm": 3,
        },
    )
    t.has_resource_properties(
        "AWS::CloudWatch::Alarm", {"AlarmName": "pp-dev-api-no-tasks", "TreatMissingData": "breaching"}
    )
    t.has_resource_properties(
        "AWS::CloudWatch::Alarm",
        {"AlarmName": "pp-dev-db-storage", "MetricName": "FreeStorageSpace", "Threshold": 2 * 1024**3},
    )


def test_purge_schedule_dropped_alarm(cfg: EnvConfig) -> None:
    build(cfg).has_resource_properties(
        "AWS::CloudWatch::Alarm",
        {
            "AlarmName": "pp-dev-purge-schedule-dropped",
            "Namespace": "AWS/Scheduler",
            "MetricName": "InvocationDroppedCount",
            "Dimensions": [{"Name": "ScheduleGroup", "Value": "pp-dev-jobs"}],
            "Statistic": "Sum",
            "Threshold": 1,
            "ComparisonOperator": "GreaterThanOrEqualToThreshold",
            "TreatMissingData": "notBreaching",
            "AlarmActions": [Match.any_value()],
        },
    )


def test_failed_purge_task_notifies_alarm_topic(cfg: EnvConfig) -> None:
    t = build(cfg)
    (rule,) = t.find_resources(
        "AWS::Events::Rule", {"Properties": {"Name": "pp-dev-purge-task-failed"}}
    ).values()
    pattern = rule["Properties"]["EventPattern"]
    assert pattern["source"] == ["aws.ecs"]
    assert pattern["detail-type"] == ["ECS Task State Change"]
    detail = pattern["detail"]
    assert detail["group"] == ["purge-applications"]
    assert detail["lastStatus"] == ["STOPPED"]
    assert "Fn::ImportValue" in json.dumps(detail["clusterArn"])
    assert detail["$or"] == [
        {"stopCode": ["TaskFailedToStart"]},
        {"containers": {"exitCode": [{"anything-but": 0}]}},
    ]
    (target,) = rule["Properties"]["Targets"]
    (topic_id,) = t.find_resources("AWS::SNS::Topic").keys()
    assert target["Arn"] == {"Ref": topic_id}
    # ids only in the notification, never personal data
    template = json.dumps(target["InputTransformer"])
    assert "$.detail.taskArn" in template and "$.detail.stopCode" in template
    t.has_resource_properties(
        "AWS::SNS::TopicPolicy",
        {
            "PolicyDocument": {
                "Statement": [
                    Match.object_like(
                        {"Action": "sns:Publish", "Principal": {"Service": "events.amazonaws.com"}}
                    )
                ]
            }
        },
    )
```

Append to `infra/tests/test_cicd.py` (a guard: it passes before and after this task and fails if someone later widens the deploy role towards photos or schedules):

```python
def test_deploy_role_has_no_media_or_scheduler_access(cfg: EnvConfig) -> None:
    # Photos are written only by the API task role; CloudFormation (through the CDK roles) creates
    # the bucket and the schedule, so the GitHub role itself needs nothing new.
    for st in _statements(cfg):
        rendered = str(st["Resource"])
        assert "ppdata" not in rendered.lower(), st
        actions = [st["Action"]] if isinstance(st["Action"], str) else st["Action"]
        assert not any(a.startswith("scheduler:") for a in actions), st
```

- [ ] **Step 3: Run the tests to verify they fail**

Run (in `infra/`): `uv run pytest -q tests/test_app_service.py tests/test_monitoring.py tests/test_cicd.py`
Expected: FAIL with collection errors: `ImportError: cannot import name 'PURGE_COMMAND' from 'pp_infra.app_service'` (`test_app_service.py`) and `cannot import name 'PURGE_TASK_GROUP'` (`test_monitoring.py`); `test_cicd.py` passes.

- [ ] **Step 4: Implement the app stack changes**

In `infra/pp_infra/app_service.py`:

1. Add `import json` as the first import, add `from aws_cdk import aws_scheduler as scheduler` after the `aws_route53_targets` import, and replace `from pp_infra.data import DataStack` and the `ORIGIN_HEADER` line with:

```python
from pp_infra.data import MEDIA_PREFIXES, DataStack

ORIGIN_HEADER = "X-Origin-Verify"
APPLICATION_RETENTION_DAYS = 180
PURGE_COMMAND = ["python", "-m", "app.cli", "purge-applications"]
# ECS task group of the scheduled purge task; PpMonitoring matches stopped tasks on it.
PURGE_TASK_GROUP = "purge-applications"
```

2. In `api_task.add_container("api", ...)`, replace `environment=common_env,` with:

```python
            environment={
                **common_env,
                "PP_MEDIA_BUCKET": data.media_bucket.bucket_name,
                "PP_MEDIA_PUBLIC_BASE_URL": f"https://{cfg.web_host}/media",
                "PP_APPLICATION_RETENTION_DAYS": str(APPLICATION_RETENTION_DAYS),
            },
```

3. Directly before `service_sg = ec2.SecurityGroup(self, "ServiceSg", ...)`, insert:

```python
        # Listing photos: object access on the three key prefixes only; no ListBucket, no bucket-level
        # actions. Erasure disables the Cognito user after commit.
        api_task.task_role.add_to_principal_policy(
            iam.PolicyStatement(
                sid="MediaObjects",
                actions=["s3:GetObject", "s3:PutObject", "s3:DeleteObject"],
                resources=[data.media_bucket.arn_for_objects(f"{prefix}*") for prefix in MEDIA_PREFIXES],
            )
        )
        api_task.task_role.add_to_principal_policy(
            iam.PolicyStatement(
                sid="EraseDisablesUser",
                actions=["cognito-idp:AdminDisableUser"],
                resources=[auth.user_pool.user_pool_arn],
            )
        )
```

4. Directly after `migrate_sg = ec2.SecurityGroup(self, "MigrateSg", ...)`, insert (the jobs group gets Postgres only, so it is not added to the existing Service/Migrate loop that also opens Redis):

```python
        jobs_sg = ec2.SecurityGroup(self, "JobsSg", vpc=vpc, description="Scheduled jobs - database only")
        ec2.CfnSecurityGroupIngress(
            self,
            "DbFromJobs",
            group_id=data.db_sg.security_group_id,
            source_security_group_id=jobs_sg.security_group_id,
            ip_protocol="tcp",
            from_port=5432,
            to_port=5432,
            description="Postgres from jobs",
        )
```

5. Directly before `cdk.CfnOutput(self, "ClusterName", ...)`, insert:

```python
        # --- Scheduled jobs --------------------------------------------------------------------------
        # Daily retention purge (spec 5.6): the API task definition with the command overridden. It
        # runs as a standalone task, so the container health check (which expects the web server)
        # does not stop it.
        self.jobs_schedule_group_name = f"{cfg.prefix}-jobs"
        jobs_group = scheduler.CfnScheduleGroup(self, "JobsGroup", name=self.jobs_schedule_group_name)
        schedule_role = iam.Role(
            self,
            "PurgeScheduleRole",
            description="EventBridge Scheduler - run the purge-applications task",
            assumed_by=iam.ServicePrincipal(
                "scheduler.amazonaws.com",
                conditions={"StringEquals": {"aws:SourceAccount": self.account}},
            ),
        )
        schedule_role.add_to_policy(
            iam.PolicyStatement(
                actions=["ecs:RunTask"],
                resources=[
                    f"arn:{self.partition}:ecs:{self.region}:{self.account}:task-definition/{cfg.prefix}-api:*"
                ],
                conditions={"ArnEquals": {"ecs:cluster": self.cluster.cluster_arn}},
            )
        )
        assert api_task.execution_role is not None
        schedule_role.add_to_policy(
            iam.PolicyStatement(
                actions=["iam:PassRole"],
                resources=[api_task.task_role.role_arn, api_task.execution_role.role_arn],
                conditions={"StringEquals": {"iam:PassedToService": "ecs-tasks.amazonaws.com"}},
            )
        )
        purge = scheduler.CfnSchedule(
            self,
            "PurgeApplications",
            name=f"{cfg.prefix}-purge-applications",
            group_name=self.jobs_schedule_group_name,
            description="Daily erasure of personal data on expired rejected and withdrawn applications",
            schedule_expression="cron(0 3 * * ? *)",
            schedule_expression_timezone="Europe/London",
            flexible_time_window=scheduler.CfnSchedule.FlexibleTimeWindowProperty(mode="OFF"),
            state="ENABLED",
            target=scheduler.CfnSchedule.TargetProperty(
                arn=self.cluster.cluster_arn,
                role_arn=schedule_role.role_arn,
                input=json.dumps({"containerOverrides": [{"name": "api", "command": PURGE_COMMAND}]}),
                retry_policy=scheduler.CfnSchedule.RetryPolicyProperty(
                    maximum_retry_attempts=2, maximum_event_age_in_seconds=3600
                ),
                ecs_parameters=scheduler.CfnSchedule.EcsParametersProperty(
                    task_definition_arn=api_task.task_definition_arn,
                    launch_type="FARGATE",
                    platform_version="LATEST",
                    task_count=1,
                    group=PURGE_TASK_GROUP,
                    network_configuration=scheduler.CfnSchedule.NetworkConfigurationProperty(
                        awsvpc_configuration=scheduler.CfnSchedule.AwsVpcConfigurationProperty(
                            subnets=vpc.select_subnets(
                                subnet_type=ec2.SubnetType.PRIVATE_WITH_EGRESS
                            ).subnet_ids,
                            security_groups=[jobs_sg.security_group_id],
                            assign_public_ip="DISABLED",
                        )
                    ),
                ),
            ),
        )
        purge.add_dependency(jobs_group)
```

6. After `cdk.CfnOutput(self, "MigrateSecurityGroupId", ...)`, add:

```python
        cdk.CfnOutput(self, "ApiTaskFamily", value=f"{cfg.prefix}-api")
        cdk.CfnOutput(self, "JobsSecurityGroupId", value=jobs_sg.security_group_id)
        cdk.CfnOutput(self, "PurgeScheduleName", value=purge.name or "")
```

- [ ] **Step 5: Implement the monitoring changes**

In `infra/pp_infra/monitoring.py`:

1. Add after the `aws_elasticloadbalancingv2` import:

```python
from aws_cdk import aws_events as events
from aws_cdk import aws_events_targets as events_targets
```

2. Add three keyword parameters after `db: rds.DatabaseInstance,`:

```python
        cluster: ecs.ICluster,
        jobs_schedule_group: str,
        purge_task_group: str,
```

3. Append at the end of `__init__` (after the `db-storage` alarm):

```python
        # Scheduled purge: the schedule could not start the task after its retries...
        alarm(
            "purge-schedule-dropped",
            cw.Metric(
                namespace="AWS/Scheduler",
                metric_name="InvocationDroppedCount",
                dimensions_map={"ScheduleGroup": jobs_schedule_group},
                period=M5,
                statistic="Sum",
            ),
            1,
        )
        # ...or the task ran and failed (non-zero exit, or it never started). The message carries ids only.
        events.Rule(
            self,
            "PurgeTaskFailed",
            rule_name=f"{cfg.prefix}-purge-task-failed",
            description="purge-applications task stopped with an error",
            event_pattern=events.EventPattern(
                source=["aws.ecs"],
                detail_type=["ECS Task State Change"],
                detail={
                    "clusterArn": [cluster.cluster_arn],
                    "group": [purge_task_group],
                    "lastStatus": ["STOPPED"],
                    "$or": [
                        {"stopCode": ["TaskFailedToStart"]},
                        {"containers": {"exitCode": [{"anything-but": 0}]}},
                    ],
                },
            ),
            targets=[
                events_targets.SnsTopic(
                    topic,
                    message=events.RuleTargetInput.from_text(
                        f"{cfg.prefix} purge-applications task failed: task "
                        f"{events.EventField.from_path('$.detail.taskArn')}, stop code "
                        f"{events.EventField.from_path('$.detail.stopCode')}. Check the /{cfg.prefix}/api "
                        "log group, stream prefix api/api/."
                    ),
                )
            ],
        )
```

The `events_targets.SnsTopic` target adds the topic policy that lets `events.amazonaws.com` publish to the alarm topic.

- [ ] **Step 6: Wire monitoring in the app**

In `infra/app.py`, change the app-service import to `from pp_infra.app_service import PURGE_TASK_GROUP, AppStack` and add three arguments to the `MonitoringStack(...)` call after `db=data.db,`:

```python
    cluster=app_stack.cluster,
    jobs_schedule_group=app_stack.jobs_schedule_group_name,
    purge_task_group=PURGE_TASK_GROUP,
```

- [ ] **Step 7: Run the tests to verify they pass**

Run (in `infra/`): `uv run pytest -q`
Expected: PASS (all tests, including `test_app_synth.py`, which now also synthesises the schedule, the rule and the alarm).

- [ ] **Step 8: Infra gate**

Run (in `infra/`):
```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy pp_infra
env -i HOME="$HOME" PATH="$PATH" PP_ENV=dev PP_AWS_ACCOUNT=123456789012 PP_DOMAIN_NAME=example.com \
  PP_HOSTED_ZONE_ID=Z0123456789ABC PP_ALARM_EMAIL=ops@example.test PP_GITHUB_REPO=owner/repo \
  npx cdk synth --quiet -o "$(mktemp -d)"
```
Expected: lint, format and mypy clean; synth exits 0 with no output.

- [ ] **Step 9: Commit**

```bash
git add infra/pp_infra/app_service.py infra/pp_infra/monitoring.py infra/app.py \
  infra/tests/test_app_service.py infra/tests/test_monitoring.py infra/tests/test_cicd.py
git commit -m "feat(infra): media and erasure permissions, daily application purge schedule

API task role gets object access on uploads/, private/ and public/ and
cognito-idp:AdminDisableUser; media and retention settings are passed in.
EventBridge Scheduler runs purge-applications at 03:00 Europe/London on the
API task definition; PpMonitoring alarms on dropped invocations and emails
when the purge task fails.

Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task I3: Cognito self sign-up

**Depends on:** - (wave 1)

**Files:**
- Modify: `infra/pp_infra/auth.py`
- Test: `infra/tests/test_auth.py` (edit one assertion, append)

**Interfaces:**
- Consumes: existing `AuthStack(scope, construct_id, *, name, domain_prefix, app_base_urls, **kwargs)` (unchanged signature).
- Produces: user pools `pp-dev-users` and `pp-localdev-users` with `AllowAdminCreateUserOnly: false`, email verification by code (`CONFIRM_WITH_CODE`), unchanged invite template, `keep_original` email, MFA, password policy and hosted UI CSS. The hosted UI "Sign up" link appears on the existing branded page; a self-signed-up user has a Cognito identity but no agency access until the backend grants a membership (spec section 4, B5/B10).

- [ ] **Step 1: Write the failing tests**

In `infra/tests/test_auth.py`, in `test_user_pool_policy`, change
`"AdminCreateUserConfig": Match.object_like({"AllowAdminCreateUserOnly": True}),`
to
`"AdminCreateUserConfig": Match.object_like({"AllowAdminCreateUserOnly": False}),`
and append:

```python
def test_self_sign_up_verifies_email_by_code() -> None:
    build().has_resource_properties(
        "AWS::Cognito::UserPool",
        {
            "AdminCreateUserConfig": Match.object_like({"AllowAdminCreateUserOnly": False}),
            "AutoVerifiedAttributes": ["email"],
            "VerificationMessageTemplate": Match.object_like(
                {
                    "DefaultEmailOption": "CONFIRM_WITH_CODE",
                    "EmailSubject": "Verify your email for Property Platform",
                    "EmailMessage": Match.string_like_regexp(r"\{####\}"),
                }
            ),
        },
    )


def test_invites_still_work_with_self_sign_up() -> None:
    build().has_resource_properties(
        "AWS::Cognito::UserPool",
        {
            "AdminCreateUserConfig": Match.object_like(
                {
                    "InviteMessageTemplate": Match.object_like(
                        {"EmailSubject": "You're invited to Property Platform"}
                    )
                }
            )
        },
    )
```

- [ ] **Step 2: Run the tests to verify they fail**

Run (in `infra/`): `uv run pytest -q tests/test_auth.py`
Expected: FAIL. `test_user_pool_policy` and `test_self_sign_up_verifies_email_by_code` fail because the template has `"AllowAdminCreateUserOnly": true` and no `VerificationMessageTemplate` with `CONFIRM_WITH_CODE`; `test_invites_still_work_with_self_sign_up` passes (it guards the existing invite email).

- [ ] **Step 3: Implement**

In `infra/pp_infra/auth.py`, in the `cognito.UserPool(...)` call, replace `self_sign_up_enabled=False,` with:

```python
            # Applicants create their own accounts from the apply page (spec section 4); a self-signed-up
            # user gets no agency access until the backend grants a membership.
            self_sign_up_enabled=True,
            user_verification=cognito.UserVerificationConfig(
                email_subject="Verify your email for Property Platform",
                email_body="Your Property Platform verification code is {####}.",
                email_style=cognito.VerificationEmailStyle.CODE,
            ),
```

Leave every other pool and client setting unchanged (`auto_verify` email, `keep_original` email, required email, optional mutable full name, OPTIONAL TOTP MFA, password policy, invite template, `prevent_user_existence_errors=True`, client `write_attributes` limited to `name`).

- [ ] **Step 4: Run the tests to verify they pass**

Run (in `infra/`): `uv run pytest -q`
Expected: PASS (all tests).

- [ ] **Step 5: Infra gate**

Run (in `infra/`):
```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy pp_infra
env -i HOME="$HOME" PATH="$PATH" PP_ENV=dev PP_AWS_ACCOUNT=123456789012 PP_DOMAIN_NAME=example.com \
  PP_HOSTED_ZONE_ID=Z0123456789ABC PP_ALARM_EMAIL=ops@example.test PP_GITHUB_REPO=owner/repo \
  npx cdk synth --quiet -o "$(mktemp -d)"
```
Expected: clean; synth exits 0 with no output.

- [ ] **Step 6: Commit**

```bash
git add infra/pp_infra/auth.py infra/tests/test_auth.py
git commit -m "feat(infra): enable Cognito self sign-up with email code verification

Applicants create their own accounts from the apply page. Invites, MFA,
password policy and hosted UI branding are unchanged.

Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task I4: e2e applicant-to-tenant journey, runbook and local-dev docs

**Depends on:** F5, F6, F7, I2, I3

**Files:**
- Create: `e2e/support/image.ts`, `e2e/tests/lettings.spec.ts`
- Modify: `e2e/support/cognito.ts` (self sign-up helpers; `logIn` reuses `signInOnHostedUi`)
- Modify: `docs/runbooks/dev-setup.md` (section 6 item, section 7 rule, section 8 replaced, new section 10)
- Modify: `docs/runbooks/local-dev.md` (replaced)

**Interfaces:**
- Consumes: the deployed dev stack from I1-I3 and the F3-F7 screens (accessible names below); `env`, `testEmail` (`e2e/support/env.ts`); `logIn`, `deleteCognitoUser`, `TEST_PASSWORD` (`e2e/support/cognito.ts`); backend `GET /api/v1/public/listings/{slug}` (B9) and `POST /api/v1/apply/{slug}` (B10).
- Produces:
  - `export function tinyPng(width: number, height: number): Buffer` (`e2e/support/image.ts`)
  - `export async function confirmSelfSignUp(email: string): Promise<void>`
  - `export async function signInOnHostedUi(page: Page, email: string, password: string): Promise<void>`
  - `export async function signUpOnHostedUi(page: Page, email: string, password: string): Promise<void>` (all in `e2e/support/cognito.ts`)
  - The operator-run suite `e2e/tests/lettings.spec.ts`; runbook sections for the new bucket, schedule, self sign-up, listings and the apply link.

The e2e suite is operator-run only (it needs the deployed dev stack, the admin's TOTP secret and AWS credentials): agents verify it with the TypeScript compiler and `playwright test --list`, never by running it against AWS.

- [ ] **Step 1: Check the accessible names against the merged frontend**

The suite drives the UI by these names, taken from the frontend plan (F3-F7) and confirmed by its author:

```ts
const UI = {
  // F3 property form
  addPropertyHeading: "Add property",
  addressLine1: "Address line 1",
  town: "Town or city",
  postcode: "Postcode",
  bedrooms: "Bedrooms",
  furnishing: "Furnishing",
  landlordMode: "How to add the landlord",
  landlordName: "Landlord's full name",
  landlordEmail: "Landlord's email",
  approvalAuthority: "Who decides applications",
  addPropertyButton: "Add property",
  propertyAddedToast: "Property added",
  // F4 listing editor
  headline: "Headline",
  description: "Description",
  area: "Area shown to applicants",
  rent: "Rent (£)",
  rentFrequency: "Rent is paid",
  availableFrom: "Available from",
  accepting: "Accepting applications",
  createListing: "Create draft listing",
  draftCreatedToast: "Draft listing created",
  addPhotos: "Add photos",
  photoAlt: "Photo 1",
  statusRegion: "Status",
  publish: "Publish listing",
  published: "Published",
  applyLink: "Apply link",
  // F7 apply and My applications
  signInToApply: "Sign in to apply",
  moveInDate: "Move-in date",
  children: "Number of children",
  fullName: "Your full name",
  employment: "Your employment status",
  income: "Your annual income (£, optional)",
  message: "Message to the agency (optional)",
  submitApplication: "Send application",
  applicationSent: "Application sent",
  viewMyApplications: "View my applications",
  myApplicationsHeading: "My applications",
  submitted: "Submitted",
  // F5 application detail
  recordRightToRent: (person: string) => `Record Right to Rent result for ${person}`,
  checkResult: "Result",
  saveResult: "Save result",
  checkRecordedToast: "Check recorded",
  approve: "Approve",
  approveConfirm: "Approve application",
  approvedToast: "Application approved",
  viewTenancy: "View draft tenancy",
  // F6 tenancy and My tenancy
  activate: "Activate tenancy",
  activateConfirm: "Activate",
  activatedToast: "Tenancy activated",
  active: "Active",
  endTenancy: "End tenancy",
  endedOn: "Last day of the tenancy",
  endReason: "Reason",
  endedToast: "Tenancy ended",
  ended: "Ended",
  myTenancyHeading: "My tenancy",
  // F3 archive
  archive: "Archive",
  archiveConfirm: "Archive property",
  archivedToast: "Property archived",
} as const;
```

Before writing the spec, confirm each against the merged frontend code (all F tasks are merged before I4):

```bash
cd frontend/src
for name in "Add property" "Town or city" "How to add the landlord" "Landlord's full name" "Landlord's email" \
  "Who decides applications" "Property added" "Create draft listing" "Draft listing created" "Area shown to applicants" \
  "Rent is paid" "Accepting applications" "Add photos" "Publish listing" "Apply link" \
  "Sign in to apply" "Move-in date" "Number of children" "Your full name" "Your employment status" \
  "Your annual income (£, optional)" "Message to the agency (optional)" "Send application" "Application sent" \
  "View my applications" "My applications" "Record " "Save result" "Check recorded" "Approve application" \
  "Application approved" "View draft tenancy" "Activate tenancy" "Tenancy activated" "End tenancy" \
  "Last day of the tenancy" "Tenancy ended" "My tenancy" "Property archived" "Archive property"; do
  grep -rqF -- "$name" pages layout ui || echo "NOT FOUND: $name"
done
```

Expected: no `NOT FOUND` lines. For any that are reported, find the real label in the page component and change only the matching value in `UI` in Step 4 (the test code reads every name from `UI`).

- [ ] **Step 2: Write the failing compile check**

The spec in Step 4 imports `tinyPng`, `confirmSelfSignUp`, `signInOnHostedUi` and `signUpOnHostedUi`, which do not exist yet. Create `e2e/tests/lettings.spec.ts` now with the Step 4 content, then run (in `e2e/`):

```bash
npm ci
npx tsc -p tsconfig.json
```

Expected: FAIL with `Cannot find module '../support/image'` and `Module '"../support/cognito"' has no exported member 'confirmSelfSignUp'` (also `signInOnHostedUi`, `signUpOnHostedUi`).

- [ ] **Step 3: Implement the helpers**

Create `e2e/support/image.ts`:

```ts
import { deflateSync } from "node:zlib";

const CRC_TABLE = (() => {
  const table = new Uint32Array(256);
  for (let n = 0; n < 256; n++) {
    let c = n;
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    table[n] = c >>> 0;
  }
  return table;
})();

function crc32(bytes: Buffer): number {
  let c = 0xffffffff;
  for (const b of bytes) c = CRC_TABLE[(c ^ b) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

function chunk(type: string, data: Buffer): Buffer {
  const length = Buffer.alloc(4);
  length.writeUInt32BE(data.length);
  const body = Buffer.concat([Buffer.from(type, "ascii"), data]);
  const crc = Buffer.alloc(4);
  crc.writeUInt32BE(crc32(body));
  return Buffer.concat([length, body, crc]);
}

/** A valid solid-colour RGB PNG, so the e2e run commits no binary fixture. No metadata. */
export function tinyPng(width: number, height: number): Buffer {
  const header = Buffer.alloc(13);
  header.writeUInt32BE(width, 0);
  header.writeUInt32BE(height, 4);
  header[8] = 8; // bit depth
  header[9] = 2; // colour type RGB
  const row = Buffer.alloc(1 + width * 3); // leading 0 = filter "none"
  for (let x = 0; x < width; x++) row.set([0x35, 0x6a, 0xe6], 1 + x * 3);
  const pixels = Buffer.concat(Array.from({ length: height }, () => row));
  return Buffer.concat([
    Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
    chunk("IHDR", header),
    chunk("IDAT", deflateSync(pixels)),
    chunk("IEND", Buffer.alloc(0)),
  ]);
}
```

Replace `e2e/support/cognito.ts` with (adds the admin confirm call and the two hosted UI helpers; `logIn` now calls `signInOnHostedUi`, behaviour unchanged):

```ts
import {
  AdminConfirmSignUpCommand,
  AdminDeleteUserCommand,
  AdminSetUserPasswordCommand,
  AdminUpdateUserAttributesCommand,
  CognitoIdentityProviderClient,
} from "@aws-sdk/client-cognito-identity-provider";
import { expect, type Page } from "@playwright/test";
import { authenticator } from "otplib";
import { env } from "./env";

const client = new CognitoIdentityProviderClient({ region: "eu-west-2" });

export const TEST_PASSWORD = `E2e-${Date.now()}-Aa1!`;

/** Skip the emailed temporary password: make the invited user's password permanent. */
export async function setPermanentPassword(email: string): Promise<void> {
  await client.send(new AdminSetUserPasswordCommand({
    UserPoolId: env.userPoolId, Username: email, Password: TEST_PASSWORD, Permanent: true,
  }));
}

export async function deleteCognitoUser(email: string): Promise<void> {
  await client.send(new AdminDeleteUserCommand({ UserPoolId: env.userPoolId, Username: email }))
    .catch((e: { name?: string }) => { if (e.name !== "UserNotFoundException") throw e; });
}

/**
 * Confirm a self-signed-up user without reading the emailed code, and mark the email verified:
 * the backend only creates a user row for a verified email (spec section 4).
 */
export async function confirmSelfSignUp(email: string): Promise<void> {
  await client.send(new AdminConfirmSignUpCommand({ UserPoolId: env.userPoolId, Username: email }));
  await client.send(new AdminUpdateUserAttributesCommand({
    UserPoolId: env.userPoolId,
    Username: email,
    UserAttributes: [{ Name: "email_verified", Value: "true" }],
  }));
}

let lastTotp = "";

/** A TOTP code that is valid for at least a few more seconds and differs from the previous one used. */
async function freshTotp(secret: string): Promise<string> {
  for (;;) {
    const remainingMs = authenticator.timeRemaining() * 1000;
    if (remainingMs < 3000) {
      await new Promise((r) => setTimeout(r, remainingMs + 500));
      continue;
    }
    const code = authenticator.generate(secret);
    if (code !== lastTotp) {
      lastTotp = code;
      return code;
    }
    await new Promise((r) => setTimeout(r, remainingMs + 500));
  }
}

function isAppRoot(url: URL): boolean {
  return url.origin === new URL(env.baseUrl).origin;
}

/**
 * Log in from the app's welcome screen through the Cognito hosted UI.
 * Selectors match the Cognito classic hosted UI (the default for domains created by AuthStack).
 * The classic UI renders the sign-in form twice (desktop and mobile); `:visible` picks the shown one.
 * These selectors can only be confirmed on the first real run.
 */
export async function logIn(page: Page, email: string, password: string, totpSecret?: string): Promise<void> {
  await page.goto("/");
  await page.getByRole("button", { name: "Log in", exact: true }).click();
  await signInOnHostedUi(page, email, password);
  if (totpSecret) {
    const code = page.locator('input[name="totpCode"]:visible, input#totpCode:visible').first();
    await code.waitFor();
    await code.fill(await freshTotp(totpSecret));
    await page.locator('button[type="submit"]:visible, input[type="submit"]:visible').first().click();
  }
  await page.waitForURL(isAppRoot);
  await expect(page.getByRole("navigation", { name: "Main" })).toBeVisible();
}

export async function logOut(page: Page): Promise<void> {
  await page.goto("/profile");
  await page.getByRole("button", { name: "Log out", exact: true }).click();
  // The app redirects to the Cognito logout endpoint, which returns to the app root.
  await page.waitForURL((url) => isAppRoot(url) && url.pathname === "/");
  await expect(page.getByRole("button", { name: "Log in", exact: true })).toBeVisible();
}

/** Fill the Cognito hosted UI sign-in form the page has been redirected to (no MFA step). */
export async function signInOnHostedUi(page: Page, email: string, password: string): Promise<void> {
  await page.waitForURL(/amazoncognito\.com/);
  await page.locator('input[name="username"]:visible').fill(email);
  await page.locator('input[name="password"]:visible').fill(password);
  await page.locator('input[name="signInSubmitButton"]:visible').click();
}

/**
 * From the Cognito hosted UI sign-in page, follow "Sign up", create the account and stop at the
 * verification-code screen. Like the sign-in selectors, these match the classic hosted UI and can
 * only be confirmed on the first real run.
 */
export async function signUpOnHostedUi(page: Page, email: string, password: string): Promise<void> {
  await page.waitForURL(/amazoncognito\.com/);
  await page.locator("a:visible", { hasText: "Sign up" }).first().click();
  await page.waitForURL(/\/signup/);
  await page.locator('input[name="username"]:visible, input[name="requiredAttributes[email]"]:visible').first().fill(email);
  await page.locator('input[name="password"]:visible').fill(password);
  await page.locator('button[name="signUpButton"]:visible, button[type="submit"]:visible').first().click();
  await page.locator('input[name="code"]:visible, input#code:visible').first().waitFor();
}
```

- [ ] **Step 4: The journey spec**

`e2e/tests/lettings.spec.ts` (created in Step 2):

```ts
import { expect, test, type Browser, type BrowserContext, type Page } from "@playwright/test";
import {
  confirmSelfSignUp,
  deleteCognitoUser,
  logIn,
  signInOnHostedUi,
  signUpOnHostedUi,
  TEST_PASSWORD,
} from "../support/cognito";
import { env, testEmail } from "../support/env";
import { tinyPng } from "../support/image";

/**
 * Applicant-to-tenant journey (spec section 11, e2e). Operator-run against dev only; see
 * docs/runbooks/dev-setup.md section 8. Accessible names come from the frontend plan (F3-F7);
 * they are collected in UI so a wording change is a one-line fix here.
 */
const UI = {
  // F3 property form
  addPropertyHeading: "Add property",
  addressLine1: "Address line 1",
  town: "Town or city",
  postcode: "Postcode",
  bedrooms: "Bedrooms",
  furnishing: "Furnishing",
  landlordMode: "How to add the landlord",
  landlordName: "Landlord's full name",
  landlordEmail: "Landlord's email",
  approvalAuthority: "Who decides applications",
  addPropertyButton: "Add property",
  propertyAddedToast: "Property added",
  // F4 listing editor
  headline: "Headline",
  description: "Description",
  area: "Area shown to applicants",
  rent: "Rent (£)",
  rentFrequency: "Rent is paid",
  availableFrom: "Available from",
  accepting: "Accepting applications",
  createListing: "Create draft listing",
  draftCreatedToast: "Draft listing created",
  addPhotos: "Add photos",
  photoAlt: "Photo 1",
  statusRegion: "Status",
  publish: "Publish listing",
  published: "Published",
  applyLink: "Apply link",
  // F7 apply and My applications
  signInToApply: "Sign in to apply",
  moveInDate: "Move-in date",
  children: "Number of children",
  fullName: "Your full name",
  employment: "Your employment status",
  income: "Your annual income (£, optional)",
  message: "Message to the agency (optional)",
  submitApplication: "Send application",
  applicationSent: "Application sent",
  viewMyApplications: "View my applications",
  myApplicationsHeading: "My applications",
  submitted: "Submitted",
  // F5 application detail
  recordRightToRent: (person: string) => `Record Right to Rent result for ${person}`,
  checkResult: "Result",
  saveResult: "Save result",
  checkRecordedToast: "Check recorded",
  approve: "Approve",
  approveConfirm: "Approve application",
  approvedToast: "Application approved",
  viewTenancy: "View draft tenancy",
  // F6 tenancy and My tenancy
  activate: "Activate tenancy",
  activateConfirm: "Activate",
  activatedToast: "Tenancy activated",
  active: "Active",
  endTenancy: "End tenancy",
  endedOn: "Last day of the tenancy",
  endReason: "Reason",
  endedToast: "Tenancy ended",
  ended: "Ended",
  myTenancyHeading: "My tenancy",
  // F3 archive
  archive: "Archive",
  archiveConfirm: "Archive property",
  archivedToast: "Property archived",
} as const;

test.describe.configure({ mode: "serial" });

const run = Date.now().toString(36);
const street = `${run} E2E Street`;
const headline = `E2E two-bed flat ${run}`;
const applicantName = "E2E Applicant";
const landlord = testEmail("lettings-landlord");
const applicant = testEmail("applicant");

/** ISO date `days` from today (UTC), for "Available from" and the move-in date. */
function isoInDays(days: number): string {
  return new Date(Date.now() + days * 86_400_000).toISOString().slice(0, 10);
}
const availableFrom = isoInDays(14);

let admin: Page;
let applicantPage: Page;
let propertyPath = "";
let applyPath = "";
let tenancyPath = "";
const contexts: BrowserContext[] = [];

async function newPage(browser: Browser): Promise<Page> {
  const context = await browser.newContext();
  contexts.push(context);
  return context.newPage();
}

/** The toast is role=status; the loading spinner is too, so always match by text. */
function toast(page: Page, text: string) {
  return page.getByRole("status").filter({ hasText: text });
}

function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

test.beforeAll(async ({ browser }) => {
  admin = await newPage(browser);
});

test.afterAll(async () => {
  const emails = [applicant, landlord];
  const results = await Promise.allSettled(emails.map((e) => deleteCognitoUser(e)));
  await Promise.allSettled(contexts.map((c) => c.close()));
  const leaked = emails.filter((_, i) => results[i].status === "rejected");
  if (leaked.length > 0) {
    console.error(`E2E cleanup failed, delete these Cognito users manually: ${leaked.join(", ")}`);
    throw new Error(`Could not delete Cognito users: ${leaked.join(", ")}`);
  }
});

test("admin adds a vacant property, inviting its landlord and delegating decisions", async () => {
  await logIn(admin, env.adminEmail, env.adminPassword, env.adminTotpSecret);
  await admin.goto("/properties/new");
  await expect(admin.getByRole("heading", { level: 1, name: UI.addPropertyHeading })).toBeVisible();
  await admin.getByLabel(UI.addressLine1).fill(street);
  await admin.getByLabel(UI.town).fill("London");
  await admin.getByLabel(UI.postcode).fill("e14 5ab");
  await admin.getByLabel(UI.bedrooms).fill("2");
  await admin.getByLabel(UI.furnishing).selectOption("furnished");
  await admin.getByLabel(UI.landlordMode).selectOption("invite");
  await admin.getByLabel(UI.landlordName).fill("E2E Lettings Landlord");
  await admin.getByLabel(UI.landlordEmail).fill(landlord);
  // The agency decides, so the admin can approve below (decide rule, spec section 3).
  await admin.getByLabel(UI.approvalAuthority).selectOption("agency");
  await admin.getByRole("button", { name: UI.addPropertyButton }).click();

  await expect(admin.getByRole("heading", { level: 1, name: street })).toBeVisible();
  await expect(toast(admin, UI.propertyAddedToast)).toBeVisible();
  await expect(admin.getByText("Vacant", { exact: true })).toBeVisible();
  propertyPath = new URL(admin.url()).pathname;
  expect(propertyPath).toMatch(/^\/properties\/[0-9a-f-]{36}$/);
});

test("admin creates a listing with a photo and publishes it", async ({ request }) => {
  await admin.goto(`${propertyPath}/listing`);
  await admin.getByLabel(UI.headline).fill(headline);
  await admin.getByLabel(UI.description).fill("A bright flat used by the end-to-end test. Synthetic data.");
  await admin.getByLabel(UI.area).fill("Canary Wharf");
  await admin.getByLabel(UI.rent).fill("1450");
  await admin.getByLabel(UI.rentFrequency).selectOption("monthly");
  await admin.getByLabel(UI.availableFrom).fill(availableFrom);
  await admin.getByLabel(UI.accepting).check();
  await admin.getByRole("button", { name: UI.createListing }).click();
  await expect(toast(admin, UI.draftCreatedToast)).toBeVisible();

  // Browser -> S3 presigned POST (CSP connect-src and bucket CORS), then the API processes it.
  await admin.getByLabel(UI.addPhotos).setInputFiles({
    name: "e2e-flat.png",
    mimeType: "image/png",
    buffer: tinyPng(800, 600),
  });
  // The staff preview is a presigned private S3 URL (CSP img-src). Until the photo is ready a
  // placeholder div carries the same accessible name, so wait for the real <img>.
  const preview = admin.locator(`img[alt="${UI.photoAlt}"]`);
  await expect(preview).toBeVisible({ timeout: 60_000 });
  await expect.poll(() => preview.evaluate((img: HTMLImageElement) => img.naturalWidth)).toBeGreaterThan(0);

  const status = admin.getByRole("region", { name: UI.statusRegion });
  await status.getByRole("button", { name: UI.publish }).click();
  await expect(status.getByText(UI.published, { exact: true })).toBeVisible();

  const applyLink = await status.getByLabel(UI.applyLink).inputValue();
  expect(applyLink).toMatch(new RegExp(`^${escapeRegExp(env.baseUrl)}/apply/[A-Za-z0-9]{12}$`));
  applyPath = new URL(applyLink).pathname;

  // Public payload and the CloudFront /media/* route (I1): the photo is served from public/.
  const slug = applyPath.split("/").pop()!;
  const listing = await request.get(`${env.baseUrl}/api/v1/public/listings/${slug}`);
  expect(listing.status()).toBe(200);
  const body = (await listing.json()) as { headline: string; photos: { large_url: string; thumb_url: string }[] };
  expect(body.headline).toBe(headline);
  expect(body).not.toHaveProperty("address_line1");
  expect(body.photos).toHaveLength(1);
  expect(body.photos[0].large_url.startsWith(`${env.baseUrl}/media/${slug}/`)).toBe(true);
  for (const url of [body.photos[0].large_url, body.photos[0].thumb_url]) {
    const photo = await request.get(url);
    expect(photo.status()).toBe(200);
    expect(photo.headers()["content-type"]).toBe("image/webp");
  }
});

test("applicant signs up through the Cognito page and applies", async ({ browser }) => {
  applicantPage = await newPage(browser);
  await applicantPage.goto(applyPath);
  await expect(applicantPage.getByRole("heading", { name: headline })).toBeVisible();

  await applicantPage.getByRole("button", { name: UI.signInToApply }).click();
  await signUpOnHostedUi(applicantPage, applicant, TEST_PASSWORD);
  // Stand-in for typing the emailed code; also sets email_verified, which the backend requires.
  await confirmSelfSignUp(applicant);

  await applicantPage.goto(applyPath);
  await applicantPage.getByRole("button", { name: UI.signInToApply }).click();
  await signInOnHostedUi(applicantPage, applicant, TEST_PASSWORD);
  // return_to brings the user back to the form, not to the no-access screen.
  await applicantPage.waitForURL((url) => url.pathname === applyPath);

  await applicantPage.getByLabel(UI.moveInDate).fill(availableFrom);
  await applicantPage.getByLabel(UI.children).fill("0");
  await applicantPage.getByLabel(UI.fullName).fill(applicantName);
  await applicantPage.getByLabel(UI.employment).selectOption("employed");
  await applicantPage.getByLabel(UI.income).fill("52000");
  await applicantPage.getByLabel(UI.message).fill("End-to-end test application. Synthetic data.");
  await applicantPage.getByRole("button", { name: UI.submitApplication }).click();
  await expect(applicantPage.getByRole("heading", { level: 2, name: UI.applicationSent })).toBeFocused();

  await applicantPage.getByRole("button", { name: UI.viewMyApplications }).click();
  await applicantPage.waitForURL((url) => url.pathname === "/my-applications");
  await expect(applicantPage.getByRole("heading", { level: 1, name: UI.myApplicationsHeading })).toBeVisible();
  const row = applicantPage.getByRole("listitem", { name: headline });
  await expect(row).toBeVisible();
  await expect(row.getByText(UI.submitted, { exact: true })).toBeVisible();
});

test("admin records Right to Rent, approves, and activates the tenancy", async () => {
  await admin.goto("/applications");
  await admin.getByRole("link", { name: new RegExp(escapeRegExp(street)) }).first().click();
  await admin.waitForURL(/\/applications\/[0-9a-f-]{36}$/);

  // England: Right to Rent is required for every adult before approval (spec 5.2).
  await admin.getByRole("button", { name: UI.recordRightToRent(applicantName) }).click();
  const checkDialog = admin.getByRole("dialog", { name: `Right to Rent: ${applicantName}` });
  await checkDialog.getByLabel(UI.checkResult).selectOption("passed");
  await checkDialog.getByRole("button", { name: UI.saveResult }).click();
  await expect(toast(admin, UI.checkRecordedToast)).toBeVisible();

  await admin.getByRole("button", { name: UI.approve, exact: true }).click();
  await admin.getByRole("dialog").getByRole("button", { name: UI.approveConfirm }).click();
  await expect(toast(admin, UI.approvedToast)).toBeVisible();
  await admin.getByRole("link", { name: UI.viewTenancy }).click();
  await admin.waitForURL(/\/tenancies\/[0-9a-f-]{36}$/);
  tenancyPath = new URL(admin.url()).pathname;

  await admin.getByRole("button", { name: UI.activate }).click();
  await admin.getByRole("dialog").getByRole("button", { name: UI.activateConfirm, exact: true }).click();
  await expect(toast(admin, UI.activatedToast)).toBeVisible();
  await expect(admin.getByText(UI.active, { exact: true })).toBeVisible();
});

test("the applicant, now a tenant, sees My tenancy", async () => {
  // Activation granted a tenant membership; switch to it (or it is already active after a re-login).
  await applicantPage.goto("/profile");
  const switchToTenant = applicantPage.getByRole("button", { name: /Tenant/ });
  if ((await switchToTenant.count()) > 0) {
    await switchToTenant.first().click();
    await expect(toast(applicantPage, "Now viewing as Tenant")).toBeVisible();
  }
  const nav = applicantPage.getByRole("navigation", { name: "Main" });
  await nav.getByRole("link", { name: "My tenancy" }).click();
  await expect(applicantPage.getByRole("heading", { level: 1, name: UI.myTenancyHeading })).toBeVisible();
  // Full address in the "Property information" card.
  await expect(applicantPage.getByText(street).first()).toBeVisible();
});

test("admin ends the tenancy and archives the property", async () => {
  await admin.goto(tenancyPath);
  await admin.getByRole("button", { name: UI.endTenancy }).click();
  const dialog = admin.getByRole("dialog");
  await dialog.getByLabel(UI.endedOn).fill(availableFrom);
  await dialog.getByLabel(UI.endReason).selectOption("created_in_error");
  await dialog.getByRole("button", { name: UI.endTenancy }).click();
  await expect(toast(admin, UI.endedToast)).toBeVisible();
  await expect(admin.getByText(UI.ended, { exact: true })).toBeVisible();

  await admin.goto(propertyPath);
  await admin.getByRole("button", { name: UI.archive, exact: true }).click();
  await admin.getByRole("dialog").getByRole("button", { name: UI.archiveConfirm }).click();
  await expect(toast(admin, UI.archivedToast)).toBeVisible();
});
```

- [ ] **Step 5: Run the compile check and list the tests**

Run (in `e2e/`):

```bash
npx tsc -p tsconfig.json
E2E_BASE_URL=https://dev.example.com E2E_ADMIN_EMAIL=a@example.test E2E_ADMIN_PASSWORD=x \
  E2E_ADMIN_TOTP_SECRET=JBSWY3DPEHPK3PXP E2E_INBOX=i@example.test E2E_USER_POOL_ID=eu-west-2_x \
  npx playwright test --list
```

Expected: `tsc` exits 0 with no output; the list shows `Total: 11 tests in 2 files` (5 in `foundation.spec.ts`, 6 in `lettings.spec.ts`). Nothing contacts AWS: the dummy variables only satisfy `support/env.ts`.

- [ ] **Step 6: Update the dev runbook**

In `docs/runbooks/dev-setup.md`:

1. In section 6 ("Verify the Definition of Done"), change item 2 to:
   ```markdown
   2. Run the end-to-end suites (section 8), including `tests/lettings.spec.ts` once the properties release is deployed.
   ```
2. In section 7 ("Rules for ongoing work"), add after the "Dev holds synthetic data only" bullet:
   ```markdown
   - **Photos are written only by the API.** The media bucket has no human or pipeline write path; do not add one to the deploy role. Hand-run jobs use section 10.3.
   ```
3. Replace the whole of section 8 with:

````markdown
## 8. Running the end-to-end tests (operator only, not in CI)

The Playwright project lives in `e2e/` in this repository. It is not part of CI. It has two suites, run in file order:

- `tests/foundation.spec.ts`: admin login with MFA, invites, role switching and removal.
- `tests/lettings.spec.ts`: the applicant-to-tenant journey. The admin adds a property (inviting a landlord), creates a
  listing with a generated photo and publishes it, and checks the photo is served through `/media/`; an applicant signs up
  through the Cognito page from the apply link and applies; the admin records Right to Rent, approves, and activates the
  tenancy; the applicant, now a tenant, sees **My tenancy**. It then ends the tenancy and archives the property.

Both **create real Cognito users and send real email** to `E2E_INBOX` (invitations, and Cognito's sign-up code for the
applicant, which the suite does not need to read). They use AWS credentials (default credential chain, region `eu-west-2`)
to manage those test users, so the session needs these actions on the dev user pool:
`cognito-idp:AdminSetUserPassword`, `cognito-idp:AdminDeleteUser`, `cognito-idp:AdminConfirmSignUp` and
`cognito-idp:AdminUpdateUserAttributes`. Use an inbox that supports `+` addressing; test addresses are
`local+e2e-<run>-<label>@domain` (labels `landlord`, `tenant`, `lettings-landlord`, `applicant`).

```bash
export E2E_BASE_URL="https://dev.$PP_DOMAIN_NAME"
export E2E_ADMIN_EMAIL=you@example.com              # the seeded admin
read -rs E2E_ADMIN_PASSWORD; export E2E_ADMIN_PASSWORD         # admin permanent password (no echo)
read -rs E2E_ADMIN_TOTP_SECRET; export E2E_ADMIN_TOTP_SECRET   # TOTP secret saved in step 4 (no echo)
export E2E_INBOX=you@example.com
export E2E_USER_POOL_ID="$(aws cloudformation describe-stacks --stack-name PpAuth-dev \
  --query "Stacks[0].Outputs[?OutputKey=='UserPoolId'].OutputValue" --output text)"

cd e2e
npm ci
npx playwright install chromium     # Playwright 1.66 needs its own Chromium download
npm run test:headed                 # or: npm test; one suite only: npx playwright test tests/lettings.spec.ts
```

Both suites sign the admin in with a TOTP code, and Cognito refuses a code that was already used. If the second suite's
admin sign-in fails at the code step, wait 30 seconds and run that suite on its own.

Cleanup: each suite deletes the Cognito users it created in `afterAll`. The foundation suite removes its memberships in its
last test; the lettings suite ends its tenancy (reason "Created in error") and archives its property, which removes the
tenant membership. Its property, listing, application and tenancy rows stay in the dev database as synthetic history
(address `<run id> E2E Street`). If a run is aborted, delete leftover users with
`aws cognito-idp admin-delete-user --user-pool-id "$E2E_USER_POOL_ID" --username <email>`, remove remaining members on the
Team page, and end or archive leftover `E2E Street` tenancies and properties in the app. Test results and traces
(`e2e/test-results`, `e2e/playwright-report`) can contain emails and screenshots, so do not share them.
````

4. Insert this new section after section 9 ("Local development") and before "Cost control (dev)":

````markdown
## 10. Listings, applications and scheduled jobs

The properties and tenancies release adds these resources. They arrive through `Deploy dev` like any other change; nothing
here needs a manual deploy except `PpLocalDevAuth` (10.2).

| Stack | What is new |
|---|---|
| `PpData-dev` | Media bucket for listing photos (output `MediaBucketName`): private, all public access blocked, SSE-S3, TLS only, no versioning. `uploads/` objects expire after a day. CORS allows `POST` from `https://dev.<domain>` only. Its bucket policy lets CloudFront read `public/*` and nothing else |
| `PpWeb-dev` | `/media/*` CloudFront behaviour reading the media bucket's `public/` prefix through origin access control (1-hour cache). The content security policy also allows the media bucket's own address, for photo uploads and staff previews |
| `PpApp-dev` | API settings `PP_MEDIA_BUCKET`, `PP_MEDIA_PUBLIC_BASE_URL`, `PP_APPLICATION_RETENTION_DAYS` (180). The API task role can read, write and delete objects under `uploads/`, `private/` and `public/` only, and can disable Cognito users (erasure). Schedule group `pp-dev-jobs` with schedule `pp-dev-purge-applications`, which runs the API task definition with `python -m app.cli purge-applications` every day at 03:00 UK time, in security group `JobsSg` (database access only) |
| `PpMonitoring-dev` | Alarm `pp-dev-purge-schedule-dropped` and EventBridge rule `pp-dev-purge-task-failed` (emails the alarm topic) |
| `PpAuth-dev`, `PpLocalDevAuth` | Cognito self sign-up, with an emailed verification code |

The GitHub deploy role (`pp-dev-github-deploy`) needs no new permissions: CloudFormation creates these resources through
the CDK roles, and the workflow never reads or writes photos.

### 10.1 Checks after the first deploy that includes this release

Run from the repo root with the section 1 variables exported.

```bash
out() { aws cloudformation describe-stacks --stack-name "$1" \
  --query "Stacks[0].Outputs[?OutputKey=='$2'].OutputValue" --output text; }
MEDIA="$(out PpData-dev MediaBucketName)"

# All four settings must be true.
aws s3api get-public-access-block --bucket "$MEDIA" --query PublicAccessBlockConfiguration
# One rule expiring uploads/ after 1 day, one aborting incomplete multipart uploads.
aws s3api get-bucket-lifecycle-configuration --bucket "$MEDIA" --query 'Rules[].{id:ID,prefix:Prefix,days:Expiration.Days}'
# POST from https://dev.<domain> only.
aws s3api get-bucket-cors --bucket "$MEDIA"

# CloudFront reaches the bucket but there is nothing to read yet: expect 403 (not 200, not 502).
curl -s -o /dev/null -w '%{http_code}\n' "https://dev.$PP_DOMAIN_NAME/media/none/none/large.webp"

# The schedule exists, is enabled and runs at 03:00 Europe/London.
aws scheduler get-schedule --group-name pp-dev-jobs --name pp-dev-purge-applications \
  --query '{state:State,expression:ScheduleExpression,timezone:ScheduleExpressionTimezone}'
```

Then open `https://dev.<domain>`, choose **Log in**, and check the Cognito page shows a **Sign up** link.

Belt and braces for photo uploads: on a listing page, add a photo with the browser's developer tools open. The upload
request must go to `https://<MediaBucketName>.s3.eu-west-2.amazonaws.com/` and succeed; a "Refused to connect" CSP error
means the API signed a different S3 address than the one `PpWeb-dev` allows.

### 10.2 Local-dev user pool

`'Pp*-dev'` does not match `PpLocalDevAuth`, so the pipeline never updates it. To get self sign-up locally, deploy it by
hand once from `infra/`:

```bash
npx cdk deploy PpLocalDevAuth --require-approval broadening
```

The pool id, client id and domain do not change.

### 10.3 Running a job by hand (purge now, or retry an erasure)

Both commands run on the API task definition in the jobs security group. `purge-applications` is safe to repeat: it only
erases applications that were rejected or withdrawn more than `PP_APPLICATION_RETENTION_DAYS` days ago.
`retry-erasure-disable <user_id>` is the follow-up when an erasure could not disable the person's Cognito user (an audit
row `person.erase.idp_disable` with outcome `denied` records it, and the API logs an error).

```bash
out() { aws cloudformation describe-stacks --stack-name PpApp-dev \
  --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text; }
CLUSTER="$(out ClusterName)"; FAMILY="$(out ApiTaskFamily)"
SG="$(out JobsSecurityGroupId)"; SUBNETS="$(out PrivateSubnetIds)"

COMMAND='["python","-m","app.cli","purge-applications"]'
# or: COMMAND='["python","-m","app.cli","retry-erasure-disable","<user id>"]'
OVERRIDES="$(jq -n --argjson c "$COMMAND" '{containerOverrides:[{name:"api",command:$c}]}')"
TASK_ARN="$(aws ecs run-task --cluster "$CLUSTER" --task-definition "$FAMILY" --launch-type FARGATE \
  --group manual-job \
  --network-configuration "awsvpcConfiguration={subnets=[$SUBNETS],securityGroups=[$SG],assignPublicIp=DISABLED}" \
  --overrides "$OVERRIDES" --query 'tasks[0].taskArn' --output text)"
aws ecs wait tasks-stopped --cluster "$CLUSTER" --tasks "$TASK_ARN"
aws ecs describe-tasks --cluster "$CLUSTER" --tasks "$TASK_ARN" \
  --query "tasks[0].containers[?name=='api'] | [0].exitCode" --output text   # expect 0
aws logs get-log-events --log-group-name /pp-dev/api --log-stream-name "api/api/${TASK_ARN##*/}" \
  --query 'events[].message' --output text
```

`--group manual-job` keeps hand-run tasks out of the `purge-applications` failure rule, so a failed manual run does not
email the alarm topic; read its exit code instead. The task definition's health check expects the web server and reports
the job container as unhealthy after about two minutes; ECS ignores that for one-off tasks and the job carries on.

### 10.4 When the purge alerts fire

- **`pp-dev-purge-schedule-dropped` alarm:** EventBridge Scheduler could not start the task after three attempts (for
  example the task definition or roles were changed by hand, or Fargate capacity was unavailable). Check
  `aws scheduler get-schedule ...` (10.1) and the most recent `Deploy dev` run, then run the purge by hand (10.3).
- **"pp-dev purge-applications task failed" email:** the task started and exited non-zero, or failed to start. The email
  gives the task ARN and stop code only. Read the log stream `api/api/<task id>` in `/pp-dev/api`, fix the cause, then run
  the purge by hand (10.3). A missed day is harmless: the next run erases everything that is due.

### 10.5 Cognito self sign-up

Anyone with the link to the Cognito page can now create an account. An account on its own gives no access to any agency
data: the API grants an `applicant` membership only when the person submits an application to a published listing.

- Cognito's built-in email sender is limited to **50 emails a day** per account, shared by sign-up codes, invites and
  password resets. Dev usage stays well under that; if it is ever reached, invites stop arriving until the next day.
  Moving to SES is a later change.
- Watch the user count (`aws cognito-idp describe-user-pool --user-pool-id <id> --query UserPool.EstimatedNumberOfUsers`).
  To switch self sign-up off, set `self_sign_up_enabled=False` in `infra/pp_infra/auth.py` and merge it; a console change
  is drift that the next deploy reverts.

### 10.6 Creating a listing and sharing the apply link

The public listings pages are not built yet (blocked on a business decision), so the apply page is the only public page and
staff share its link directly.

1. Sign in as agency staff or admin. **Properties**, **Add property**: enter the address, choose who decides applications
   (the landlord, or the agency where the landlord has delegated it) and add the landlord (an existing landlord member, or
   invite one).
2. Open the property and go to its **listing** page: fill in the headline, description, area, rent, frequency and
   available-from date, tick **Accepting applications**, and save.
3. Add photos (JPEG, PNG or WebP, up to 10 MB each, up to 20). Each is checked and resized by the API; a photo that is not
   a real image is rejected.
4. **Publish.** This needs at least one ready photo and the property must be vacant on the available-from date.
5. **Copy apply link** gives `https://dev.<domain>/apply/<12 characters>`. Send that link to applicants. They create an
   account (or sign in) from that page and come straight back to the form.
6. Closing the listing (or activating a tenancy on the property) stops new applications and removes the public photo
   copies; CloudFront may keep serving a removed photo for up to an hour.

### 10.7 Photos and personal data

- Dev holds synthetic data only (section 7). Do not upload photos showing people, documents or house numbers.
- Published photos (`public/` in the media bucket) are on the open internet through `https://dev.<domain>/media/...`;
  unpublished ones (`private/`) are only reachable through 5-minute links the API signs for staff.
- The media bucket is emptied and deleted if `PpData-dev` is destroyed.
````

- [ ] **Step 7: Update the local-dev runbook**

Replace `docs/runbooks/local-dev.md` with:

````markdown
# Local development

1. Install: Docker, `uv`, Node 20, AWS CLI v2.
2. Create a **local-dev Cognito user pool** once (Plan 3 Task I4 deploys one with
   `npx cdk deploy PpLocalDevAuth` from `infra/`; its outputs give the pool id, client id and domain).
   Its callback URL is `http://localhost:5173/api/v1/auth/callback`. The pool allows self sign-up (applicants create their
   own accounts); if yours was deployed before that change, redeploy it with the same command.
3. `cp backend/.env.example backend/.env` and fill in the three Cognito values.
   `PP_TRUSTED_PROXY_HOPS=0` is correct locally (no proxy in front); it is 2 behind CloudFront + ALB in AWS.
   The photo settings in the example file (`PP_S3_ENDPOINT_URL=http://localhost:5050`, `PP_MEDIA_BUCKET=pp-local-media`,
   `PP_MEDIA_PUBLIC_BASE_URL=http://localhost:5050/pp-local-media/public`) are for running the API outside Docker.
   Under Docker Compose the `api` service overrides them with `PP_S3_ENDPOINT_URL=http://moto:5050`,
   `PP_MEDIA_BUCKET=pp-local-media` and `PP_MEDIA_PUBLIC_BASE_URL=http://moto:5050/pp-local-media/public`
   (`docker-compose.yml`). Never set `PP_S3_ENDPOINT_URL` in AWS; the settings refuse it outside `PP_ENV=local`.
4. Photos are stored in a local fake S3 (the `moto` service, `motoserver/moto:5.2.7` on port 5050), not in AWS. The
   browser uploads to, and loads photos from, the addresses the API signs, `http://moto:5050/...`, so your machine must
   resolve `moto` to itself. Add this line to `/etc/hosts` once:
   ```
   127.0.0.1 moto
   ```
5. `docker compose up --build` - Postgres, Redis, moto, migrations, API on :8000. When `PP_ENV=local` and an S3 endpoint
   is set, the API creates the `pp-local-media` bucket in moto at startup if it is missing, with a CORS rule for
   `PP_APP_BASE_URL` (default `http://localhost:5173`), so there is no manual bucket or CORS step. moto keeps nothing when its container is removed; photos uploaded before that are gone and their listings show
   broken images.
6. Seed yourself as the first admin:
   `docker compose run --rm migrate python -m app.cli seed-agency --name "Demo Agency" --admin-email you@example.com --admin-name "Your Name"`
   It needs AWS credentials for the local-dev account exported as environment variables in
   the same shell (compose forwards `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`,
   `AWS_SESSION_TOKEN`, `AWS_REGION`), for example
   `eval "$(aws configure export-credentials --profile <profile> --format env)"; export AWS_REGION=eu-west-2`.
   Named profiles are not forwarded (`~/.aws` is not mounted). Cognito emails a temporary password.
7. Frontend: `cd frontend && npm ci && npm run dev` (Vite on :5173 proxies `/api` to :8000).
8. Open http://localhost:5173 and log in.

## Trying the apply flow locally

1. As the admin, add a property, open its listing page, create a draft listing, add a photo and publish it.
2. Copy the apply link (`http://localhost:5173/apply/<12 characters>`) and open it in a private window.
3. Choose **Sign in or create an account to apply**, then **Sign up** on the Cognito page. Use a real inbox: Cognito
   emails the verification code. You return to the form after signing in.
4. Published photos load from `http://moto:5050/pp-local-media/public/...`; in AWS the same files are served from
   `https://dev.<domain>/media/...` through CloudFront.

Running the retention purge by hand: `docker compose run --rm api python -m app.cli purge-applications`.
````

`backend/.env.example` already carries the photo settings and the `/etc/hosts` note (B6); do not change it.

Then check the doc against what B6 merged: `grep -n "moto" -A6 docker-compose.yml` must show `motoserver/moto:5.2.7` with `MOTO_PORT: "5050"` and ports `5050:5050`, and the `api` service must have `PP_S3_ENDPOINT_URL: http://moto:5050`, `PP_MEDIA_BUCKET: pp-local-media` and `PP_MEDIA_PUBLIC_BASE_URL: http://moto:5050/pp-local-media/public`; `grep -n "ensure_bucket" backend/app/main.py` must show the startup call. If anything differs, the merged compose file and code win: change the values in the local-dev text to match.

- [ ] **Step 8: Docs gate**

Run (repo root):

```bash
LC_ALL=C grep -n $'\xe2\x80\x94' docs/runbooks/dev-setup.md docs/runbooks/local-dev.md e2e/tests/lettings.spec.ts e2e/support/*.ts || echo "no em dashes"
grep -n "^## " docs/runbooks/dev-setup.md
```

Expected: `no em dashes`; headings run `## 0.` to `## 10.` in order, then `## Cost control (dev)` and `## Later: adding prod`.

- [ ] **Step 9: Commit**

```bash
git add e2e/support/image.ts e2e/support/cognito.ts e2e/tests/lettings.spec.ts \
  docs/runbooks/dev-setup.md docs/runbooks/local-dev.md
git commit -m "test(e2e): applicant-to-tenant journey; runbooks for media, purge job and sign-up

Operator-run Playwright suite: property and listing with a generated photo,
public payload and /media check, hosted UI self sign-up and application,
Right to Rent, approval, activation and My tenancy, then cleanup. Runbooks
cover the media bucket, the purge schedule and alerts, self sign-up limits,
sharing the apply link, and local photos with moto.

Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task L1: Public listings delivery - BLOCKED

**Depends on:** decision (spec section 9). **Status: BLOCKED pending the business decision. Do not start. There are no implementation steps.**

Spec section 9 leaves open how public listings reach applicants: (A) public API plus pages in the existing single-page app, (B) pre-rendered static pages, or (C) a separate public site. Whatever is chosen consumes the public listing payload contract (spec section 8, `GET /api/v1/public/listings/{slug}`, built in B9) and must add an agency listings index at `/l/{agency_slug}`, a listing page at `/l/{agency_slug}/{slug}` with an Apply button linking to `/apply/{slug}`, caching, and search-engine metadata. Until then `/apply/{slug}` is the only public page and staff share its link (runbook section 10.6).

What each option would need to add (for sizing the decision, not for implementation):

| Option | Backend | Frontend / pages | Infra | Notes |
|---|---|---|---|---|
| A. Public API + SPA pages | A public, rate-limited, cacheable agency index endpoint (published listings of one agency by `agencies.slug`), with the same `extra="forbid"` field-set discipline as section 8 | Public routes `/l/:agencySlug` and `/l/:agencySlug/:slug` in the React app that render without a session | CloudFront cache behaviour for `/api/v1/public/*` honouring `Cache-Control` (today `/api/*` is CachingDisabled); the SPA rewrite already serves the routes | Weakest for search engines (client-rendered); title and description tags need a client-side head manager |
| B. Pre-rendered static pages | The same index endpoint, plus a trigger when a listing is published, updated or closed | A small renderer that writes HTML per agency and per listing (title, description, Open Graph, canonical URL) to a `pages/` location | A writer path for rendered pages (a prefix in the web bucket or its own bucket) with a CloudFront behaviour for `/l/*`, invalidation on change, and a worker (scheduled or event-driven ECS task) with write access to that prefix only | Best for search engines and cost; adds a render pipeline and invalidations |
| C. Separate public site | The same index endpoint, called cross-origin or server-side | A separate project and build (framework to be chosen) | Its own hostname, certificate, distribution and deploy job; CORS or a server-side fetch for the payload; a cross-site apply link to `/apply/{slug}` | Most flexible for marketing; a second codebase and pipeline to maintain |

All three keep: no private fields beyond section 8, published listings only, `404` for anything else, and the apply flow staying on `/apply/{slug}` in the app.

When the business decides, a new plan section (Task group L, written against the then-current code) will be added with full TDD steps for the chosen option. Until then this task stays unstarted and is excluded from the Definition of Done except as "left unstarted and marked blocked".
