# Dev environment: first-time setup and operations

Everything in sections 0 to 8 runs from your own machine with an AWS session for the **dev account**.
It is done by a human operator; no agent or pipeline performs the first install.
After this one-time setup, every change reaches dev only through GitHub Actions (`Deploy dev`, `.github/workflows/deploy-dev.yml`).

Local development (Docker Compose) is a separate procedure: see [local-dev.md](local-dev.md).

## 0. Prerequisites

- An AWS account for dev (ideally inside an AWS Organization, with a separate management account) and an AWS CLI
  profile for it, for example from IAM Identity Center.
  Region is `eu-west-2`; the CloudFront certificate stack (`PpEdgeCert-dev`) lives in `us-east-1`.
- A Route 53 **public hosted zone in the dev account** whose zone name is exactly `PP_DOMAIN_NAME` (the stacks look the
  zone up by id and name; a delegated subdomain zone works if the zone name is that subdomain).
- A private GitHub repository for this code.
- Tools: Docker with buildx, Node 20, `uv`, `jq`, AWS CLI v2, `curl`. The image is `linux/arm64` (the ECS task definitions
  in `app_service.py` use `CpuArchitecture.ARM64`). On Apple Silicon buildx builds it natively; on an x86 machine buildx
  needs QEMU/binfmt emulation (for example `docker run --privileged --rm tonistiigi/binfmt --install arm64`) and is slow.
- **An admin-equivalent session in the dev account.** The first install creates IAM roles, networking, RDS, CloudFront and
  more, so use an administrator role. Besides what CDK needs, the later manual steps call `ecs:RunTask`,
  `ecs:RegisterTaskDefinition`, `iam:PassRole` on the `PpApp-dev-*` task roles, `logs:GetLogEvents`, S3 writes to the web
  bucket, `cloudfront:CreateInvalidation`, `ssm:PutParameter` and (for the E2E run) `cognito-idp:Admin*` on the user pool.
- **The GitHub OIDC provider must not already exist.** `PpCicd-dev` creates the provider for
  `token.actions.githubusercontent.com` (`cicd.py`); if the account already has one, step 3a fails with
  `EntityAlreadyExists`. Check first:
  ```bash
  aws iam list-open-id-connect-providers --query "OpenIDConnectProviderList[].Arn" --output text | tr '\t' '\n' | grep token.actions.githubusercontent.com
  ```
  No output means you can proceed. If it prints an ARN, this stack expects to own it: use a fresh dev account, or delete
  the old provider only if nothing else in the account uses it.

## 1. Operator variables

```bash
export AWS_PROFILE=pp-dev
export AWS_REGION=eu-west-2
export PP_ENV=dev
export PP_AWS_ACCOUNT=123456789012          # 12 digits
export PP_DOMAIN_NAME=example.com           # web host becomes dev.example.com
export PP_HOSTED_ZONE_ID=Z0123456789ABC
export PP_ALARM_EMAIL=alerts@example.com    # an inbox you can read
export PP_GITHUB_REPO=owner/property-platform
```

These are read by `infra/pp_infra/config.py`; CDK refuses to synth if any is missing.

- `PP_GITHUB_REPO` must match the repository name **with exactly the same letter case** as GitHub shows. The deploy
  role trusts the OIDC subject `repo:<PP_GITHUB_REPO>:ref:refs/heads/main` (`infra/pp_infra/cicd.py`) and that
  comparison is case-sensitive. In CI the value is `github.repository`, so a mismatch here means the workflow cannot
  assume the role.
- The same account id, domain, hosted zone id and alarm email are later stored as GitHub repository variables (section 5)
  and must equal what you use here, or the pipeline will try to change the stacks.

## 2. Bootstrap CDK (once per account, in two regions)

`PpEdgeCert-dev` is in `us-east-1`, so that region needs the bootstrap stack as well as `eu-west-2`.

```bash
cd infra
npm ci && uv sync --frozen
npx cdk bootstrap "aws://$PP_AWS_ACCOUNT/eu-west-2" "aws://$PP_AWS_ACCOUNT/us-east-1"
```

Keep the default bootstrap qualifier: the deploy role is allowed to assume `cdk-hnb659fds-*` roles only.

## 3. First install: order matters

Why the order is not just "deploy everything, then migrate":

- The API image does not exist until the registry stack exists, and `PpApp-dev` reads the image tag from the SSM
  parameter `/pp/dev/image-tag` while CloudFormation deploys it, so that parameter (and an image with that tag) must exist
  **before** `PpApp-dev` is deployed.
- `PpApp-dev` creates the migration task, which is how the schema is built and how the runtime database login is enabled.
  So migrations can only run **after** `PpApp-dev` exists.
- The `app_user` database role is created `NOLOGIN` by the first migration and only gets a password and `LOGIN` when the
  migrate task runs `app.cli set-app-user-password`. `GET /api/health/ready` runs `SELECT 1` as `app_user` (plus a Redis
  ping), so it **fails until that task has run once**. The ALB target group health-checks `/api/health/ready` and the ECS
  deployment circuit breaker rolls back, so a service started before the migration never becomes healthy.
- Therefore: deploy with the service at zero tasks (`-c apiDesiredCount=0`, read in `app_service.py`), migrate, then
  deploy normally (default desired count 1).

All `cdk` commands run from `infra/` with the section 1 variables exported.

### 3a. Registry, CI role and local-dev auth

```bash
npx cdk deploy PpRegistry-dev PpCicd-dev PpLocalDevAuth --require-approval broadening
```

Record the outputs:

- `PpCicd-dev.DeployRoleArn` (GitHub variable `PP_DEPLOY_ROLE_ARN`, section 5).
- `PpLocalDevAuth.UserPoolId`, `ClientId`, `DomainUrl` for `backend/.env` (see [local-dev.md](local-dev.md)).

### 3b. Build and push the first image, then record its tag

The repository `pp-dev-api` has immutable tags and is ARM64-only.

```bash
cd ..    # repo root
REGISTRY="$PP_AWS_ACCOUNT.dkr.ecr.$AWS_REGION.amazonaws.com"
TAG="$(git rev-parse HEAD)"    # REGISTRY and TAG are used again in 3d
# The subshell stops at the first failure without closing your terminal.
(
  set -euo pipefail
  test -z "$(git status --porcelain)" || { echo "commit or stash your changes first" >&2; exit 1; }
  aws ecr get-login-password | docker login --username AWS --password-stdin "$REGISTRY"
  docker buildx build --platform linux/arm64 -t "$REGISTRY/pp-dev-api:$TAG" --push backend
  aws ssm put-parameter --name /pp/dev/image-tag --type String --value "$TAG"
)
```

Build from a **clean checkout**: the tag is the commit SHA, tags are immutable, and `Deploy dev` skips rebuilding a tag that
already exists, so an image built from uncommitted changes would be reused as that commit's image.

If you re-run this step for the same commit, the push fails because the tag exists; skip the build and just make sure
the parameter exists (`aws ssm get-parameter --name /pp/dev/image-tag`; add `--overwrite` to `put-parameter` to replace it).

### 3c. Deploy every stack with zero API tasks

```bash
cd infra
npx cdk deploy 'Pp*-dev' -c apiDesiredCount=0 --require-approval broadening
cd ..
```

This takes a while (RDS, ElastiCache, CloudFront, certificate validation through your hosted zone). The pattern
`'Pp*-dev'` also covers `PpEdgeCert-dev` in `us-east-1`; it does not match `PpLocalDevAuth`, which you already deployed.

Right after this deploy:

1. **Confirm the SNS email subscription.** `PpMonitoring-dev` sends "AWS Notification - Subscription Confirmation" to
   `PP_ALARM_EMAIL`. Confirm it now, before anything else.
2. **Expect one alarm email.** The `pp-dev-api-no-tasks` alarm treats missing data as breaching and fires about three
   minutes after the service is created with zero tasks. This is expected during first install. It returns to `OK` (and
   emails again) once the service runs a task in step 3e. An unconfirmed subscription would silently drop it.
3. **Check the migrator secret has connection details.** The RDS secret must be attached to the instance so it contains
   `host`, `port` and `dbname` as well as `username` and `password` (the migrate task builds its URL from them). List the
   keys only; never print the values:
   ```bash
   aws secretsmanager get-secret-value --secret-id pp-dev/db/migrator --query SecretString --output text | jq -r 'keys[]'
   ```
   Expect `dbInstanceIdentifier`, `dbname`, `engine`, `host`, `password`, `port`, `username` (a subset including
   `host`, `port` and `dbname` is the point). Do not paste this command's output with the `jq` stage removed, and do not
   copy secret values into tickets, chat or shell history.
4. **Check the web bucket name.** The deploy role can only write S3 buckets whose name starts with `ppweb-dev-site`:
   ```bash
   aws cloudformation describe-stacks --stack-name PpWeb-dev \
     --query "Stacks[0].Outputs[?OutputKey=='BucketName'].OutputValue" --output text
   ```
   The result must start with `ppweb-dev-site`. If it does not, stop: the pipeline's web publish step would be denied.

### 3d. Run the first migration

`scripts/run-migrations.sh` registers a new revision of the `pp-dev-migrate` task definition with the image you give it,
runs it as a one-off Fargate task, prints its log and fails on a non-zero exit code. It needs `PP_ENV`, the AWS CLI and `jq`.

```bash
PP_ENV=dev scripts/run-migrations.sh "$REGISTRY/pp-dev-api:$TAG"
```

The task runs `alembic upgrade head && python -m app.cli set-app-user-password` as the master login `app_migrator`.
Success ends with `Migrations applied.`. Logs are in the `/pp-dev/api` log group, stream `migrate/migrate/<task-id>`.

Database safety notes:

- The RDS master login **is** `app_migrator` (secret `pp-dev/db/migrator`). The row-level-security policies are written
  `TO app_migrator`, and that role has `CREATEROLE`, which is how it sets the `app_user` password.
- **Never set `log_statement` to `ddl` or `all` on the DB parameter group (`DbParams` in `data.py`).** The password is set
  with `ALTER ROLE app_user ... PASSWORD '...'`; those settings would write the password into the Postgres log, which is
  exported to CloudWatch (`cloudwatch_logs_exports=["postgresql"]`). The CLI already hides the password from its own
  errors; the server log is the remaining exposure.

### 3e. Normal deploy (desired count 1)

```bash
cd infra
npx cdk deploy 'Pp*-dev' --require-approval broadening
cd ..
```

Do not pass `apiDesiredCount` this time. The service starts one task; `/api/health/ready` now passes because `app_user`
can log in. The `api-no-tasks` alarm should return to `OK`.

### 3f. Publish the web app (manual, first time only)

The site bucket is empty after the deploy: `PpWeb-dev` has no bucket deployment, and the single-page app is normally uploaded
by `Deploy dev`. Until you do this, `https://dev.<domain>` shows nothing useful and you cannot log in. These commands mirror
the "Build and publish the web app" step of `deploy-dev.yml`, using your own session:

```bash
# The subshell stops at the first failure without closing your terminal (run from the repo root).
(
  set -euo pipefail
  out() { aws cloudformation describe-stacks --stack-name PpWeb-dev \
    --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text; }
  BUCKET="$(out BucketName)"
  DIST="$(out DistributionId)"
  case "$BUCKET" in ppweb-dev-site*) ;; *) echo "unexpected bucket $BUCKET" >&2; exit 1;; esac
  cd frontend
  npm ci
  npm run build
  aws s3 sync dist "s3://$BUCKET" --delete --exclude index.html --exclude "*.map" \
    --cache-control "public,max-age=31536000,immutable"
  aws s3 cp dist/index.html "s3://$BUCKET/index.html" --cache-control "no-cache"
  aws cloudfront create-invalidation --distribution-id "$DIST" --paths /index.html
)
```

### 3g. Check the origin is protected

Check the origin is not reachable around CloudFront (the ALB only admits CloudFront's address ranges and requires the
`X-Origin-Verify` header). This prints `403` or `000`, never `200`:

```bash
curl -s -o /dev/null --max-time 10 -w '%{http_code}\n' "https://origin.dev.$PP_DOMAIN_NAME/api/health/ready"
```

## 4. Seed the first agency admin

The migrate task definition is the only place with migrator database access, and its role can create Cognito users
(`AdminCreateUser`, `AdminGetUser`). Run the CLI there (`backend/app/cli.py`, subcommand `seed-agency`, all three options
required):

```bash
out() { aws cloudformation describe-stacks --stack-name PpApp-dev \
  --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text; }
CLUSTER="$(out ClusterName)"; FAMILY="$(out MigrateTaskFamily)"
SG="$(out MigrateSecurityGroupId)"; SUBNETS="$(out PrivateSubnetIds)"

AGENCY_NAME="Demo Agency"; ADMIN_EMAIL="you@example.com"; ADMIN_NAME="Your Name"
OVERRIDES="$(jq -n --arg n "$AGENCY_NAME" --arg e "$ADMIN_EMAIL" --arg a "$ADMIN_NAME" \
  '{containerOverrides:[{name:"migrate",command:["python","-m","app.cli","seed-agency","--name",$n,"--admin-email",$e,"--admin-name",$a]}]}')"
TASK_ARN="$(aws ecs run-task --cluster "$CLUSTER" --task-definition "$FAMILY" --launch-type FARGATE \
  --network-configuration "awsvpcConfiguration={subnets=[$SUBNETS],securityGroups=[$SG],assignPublicIp=DISABLED}" \
  --overrides "$OVERRIDES" --query 'tasks[0].taskArn' --output text)"
aws ecs wait tasks-stopped --cluster "$CLUSTER" --tasks "$TASK_ARN"
aws ecs describe-tasks --cluster "$CLUSTER" --tasks "$TASK_ARN" \
  --query "tasks[0].containers[?name=='migrate'] | [0].exitCode" --output text   # expect 0
aws logs get-log-events --log-group-name /pp-dev/api --log-stream-name "migrate/migrate/${TASK_ARN##*/}" \
  --query 'events[].message' --output text
```

On success the log shows `{"agency_id": "...", "membership_id": "..."}`. The command is idempotent for the same agency name
and email. Cognito emails a temporary password to `ADMIN_EMAIL` (the email address is also stored lowercased).

If a Cognito user for that email already exists but its email is unverified or differs from `ADMIN_EMAIL`, the command prints
`error: refusing to seed: ...` to stderr, exits 1 and creates no database rows; fix the user in Cognito first.

The temporary password is valid for **7 days** (`temp_password_validity=Duration.days(7)` in `auth.py`). If it expires or the
email is lost, re-running `seed-agency` does not resend it for an existing user (`idp.py` returns the existing user without
sending anything). Resend it with:

```bash
aws cognito-idp admin-create-user --user-pool-id "$(aws cloudformation describe-stacks --stack-name PpAuth-dev \
  --query "Stacks[0].Outputs[?OutputKey=='UserPoolId'].OutputValue" --output text)" \
  --username "$ADMIN_EMAIL" --message-action RESEND
```

Then, in a browser (the web app must already be published, step 3f):

1. Open `https://dev.<your domain>` and log in with the emailed temporary password; choose a new password.
2. The agency admin role requires two-factor sign-in: complete the **TOTP setup** on first login (scan the QR code or
   copy the secret key shown by the app's own MFA setup page). **Save the TOTP secret key in your password manager now.** It cannot be
   shown again, and the E2E run needs it as `E2E_ADMIN_TOTP_SECRET`.
3. Log in again with a code to confirm MFA works.

## 5. Connect GitHub

1. Repository **variables** (Settings, Secrets and variables, Actions, Variables). No repository secrets are needed.

   | Variable | Value |
   |---|---|
   | `PP_AWS_ACCOUNT` | the dev account id |
   | `PP_DOMAIN_NAME` | same as section 1 |
   | `PP_HOSTED_ZONE_ID` | same as section 1 |
   | `PP_ALARM_EMAIL` | same as section 1 |
   | `PP_DEPLOY_ROLE_ARN` | `PpCicd-dev.DeployRoleArn` from step 3a |

   `PP_GITHUB_REPO` is not a variable; the workflow uses `github.repository`.
2. **Protect `main` before the first merge** (Settings, Branches, or a ruleset):
   - require a pull request before merging;
   - require status checks `backend`, `frontend`, `infra` and `security` (the jobs in `ci.yml`) to pass;
   - block force pushes and deletions.

   This is a security control, not tidiness. The deploy role (`pp-dev-github-deploy`) may assume the CDK roles and so can
   change any `Pp*-dev` stack, including `PpCicd-dev` (its own trust policy). Anything that reaches `main` can deploy, so
   `main` must only change through reviewed, CI-checked pull requests.
3. The role trusts only the exact subject `repo:<owner/repo>:ref:refs/heads/main`. **Do not add `environment: dev` to the
   deploy job** (or any GitHub environment) without also changing the `sub` condition in `infra/pp_infra/cicd.py`,
   because the subject then becomes `repo:<owner/repo>:environment:dev` and the role would reject the workflow.
4. Merge a pull request. `Deploy dev` runs CI, then builds and pushes the image, runs migrations, records the image tag,
   runs `cdk deploy`, publishes the web app and runs smoke tests.

## 6. Verify the Definition of Done

1. `https://dev.<domain>` loads, and the last deployment came from GitHub Actions (the `Deploy dev` run for `main` is green).
2. Run the end-to-end suite (section 8).
3. The tenant-isolation matrix passes in CI (`backend` job, `tests/isolation`).
4. CloudWatch Logs Insights on `/pp-dev/api`:
   `fields @timestamp, request_id, status, duration_ms, path | sort @timestamp desc | limit 20` shows JSON fields, and no
   email addresses in clear.
5. CloudWatch alarms `pp-dev-*` exist and are `OK`; RDS shows a recent automated backup.

## 7. Rules for ongoing work

- **Migrations are expand-then-contract.** `Deploy dev` runs migrations **before** the new code is live, and the old tasks
  keep serving while the new ones roll out. So every migration must work with both the old and the new code: add tables,
  nullable columns and indexes in one release; remove or rename only in a later release, after no deployed code uses
  them.
- **New config for migrations or the CLI needs its own earlier deploy.** `scripts/run-migrations.sh` copies the latest
  existing migrate task definition and only swaps the image, and it runs **before** `cdk deploy`. So a commit that adds
  an environment variable or secret needed by the migrations or by `app.cli` runs once with the old config. Add such
  config in an earlier deploy (expand), then use it from code in a later one. If it must ship in a single change, run
  `cdk deploy PpApp-dev` first and migrate afterwards.
- **Dev holds synthetic data only.** Never put real tenant or landlord personal data in dev.
- **Secrets live in Secrets Manager only:** `pp-dev/db/migrator`, `pp-dev/db/app-user`, `pp-dev/origin-verify`. Never
  print secret values or commit them.
- **Rotating the app user password:** put a new `password` into `pp-dev/db/app-user` (keep the other JSON keys), then run
  a deploy (the migrate task re-applies it with `set-app-user-password`). Running tasks keep the old value until restarted,
  so follow with
  `aws ecs update-service --cluster pp-dev --service pp-dev-api --force-new-deployment`.
- **Rotating the origin secret** (`pp-dev/origin-verify`) needs a coordinated deploy. The CloudFront origin header
  (`PpWeb-dev`) and the ALB listener rule (`PpApp-dev`) both read the value **at CloudFormation deploy time**, so changing
  the secret alone breaks nothing until the next deploy, and a partial deploy would make the API return 403 through
  CloudFront. Rotate the value, then deploy both stacks in the same `cdk deploy 'Pp*-dev'` run, and verify the smoke checks
  afterwards.
- **Never** set `log_statement` to `ddl` or `all` on the RDS parameter group (see step 3d).

## 8. Running the end-to-end tests (operator only, not in CI)

The Playwright project lives in `e2e/` in this repository. It is not part of CI.

It **creates real Cognito users and sends real email**: the admin invites a landlord and a tenant, and Cognito emails
invitations to `E2E_INBOX`. It also uses AWS credentials (default credential chain, region `eu-west-2`) to set a permanent
password for, and delete, those test users, so the session needs `cognito-idp:AdminSetUserPassword` and
`cognito-idp:AdminDeleteUser` on the dev user pool. Use an inbox that supports `+` addressing; test addresses are
`local+e2e-<run>-landlord@domain` and `...-tenant@domain`.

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
npm run test:headed                 # or: npm test
```

Cleanup: the suite deletes the two Cognito users in `afterAll` and removes the memberships in its last test. If a run is
aborted, delete leftovers with `aws cognito-idp admin-delete-user --user-pool-id "$E2E_USER_POOL_ID" --username <email>`
and remove any remaining members on the Team page. Test results and traces (`e2e/test-results`, `e2e/playwright-report`)
can contain emails and screenshots, so do not share them.

## 9. Local development

`AWS_PROFILE` is not forwarded into Docker Compose and `~/.aws` is not mounted. To run `seed-agency` locally, export
temporary credentials into the shell as described in [local-dev.md](local-dev.md) (`aws configure export-credentials`).
Do not duplicate those steps here; use that file as the source of truth.

## Cost control (dev)

Roughly USD 90-130 per month, mostly NAT gateway, ALB and RDS. Out of hours:

```bash
aws ecs update-service --cluster pp-dev --service pp-dev-api --desired-count 0
aws rds stop-db-instance --db-instance-identifier "$(aws rds describe-db-instances \
  --query "DBInstances[?DBName=='pp'].DBInstanceIdentifier" --output text)"
```

Expect the `api-no-tasks` alarm email while stopped. RDS restarts by itself after 7 days. To resume, start RDS first
(`aws rds start-db-instance ...`), wait until it is available, then run
`aws ecs update-service --cluster pp-dev --service pp-dev-api --desired-count 1`. Do not rely on a deploy to reset the count:
CloudFormation only changes `DesiredCount` when the service resource itself is updated.

## Later: adding prod

Add a prod account, a `PP_ENV=prod` configuration with production sizing (Multi-AZ RDS, 2 tasks, deletion protection,
longer log retention), a `PpCicd-prod` role trusted for a GitHub `production` environment with required reviewers, and a
`deploy-prod.yml` job that promotes the **same image tag** already running in dev.
