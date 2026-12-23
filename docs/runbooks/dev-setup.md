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
- Two more variables are optional and read by the same file: `PP_SUPPORT_EMAIL` (the address shown where the app says
  "Contact support") and `PP_TERMS_VERSION`. Leave both unset for a first install; section 22.6, item 3 explains them.
  Once a repository variable of section 5 holds one of them, export the same value here before any deploy by hand.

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

### 3a. Registry and CI role

```bash
npx cdk deploy PpRegistry-dev PpCicd-dev --require-approval broadening
```

Record the outputs:

- `PpCicd-dev.DeployRoleArn` (GitHub variable `PP_DEPLOY_ROLE_ARN`, section 5).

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
  # --overwrite: the parameters exist after the first run (and after any Deploy dev).
  aws ssm put-parameter --name /pp/dev/image-tag --type String --value "$TAG" --overwrite
  # The public marketplace site (repository pp-dev-public-site): same tag, its own parameter.
  docker buildx build --platform linux/arm64 -t "$REGISTRY/pp-dev-public-site:$TAG" --push public-site
  aws ssm put-parameter --name /pp/dev/site-image-tag --type String --value "$TAG" --overwrite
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
`'Pp*-dev'` also covers `PpEdgeCert-dev` in `us-east-1`.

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

## 4. The first agency

Agencies are not created by command. An agency signs itself up at `/start-agency` (linked from the public page
`/for-letting-agents` and from the screen a signed-in person with no access sees), or an operator creates one for
someone in the operator console (**Agencies**, **Create an agency**). Both leave the agency waiting to advertise
until an operator approves it. See section 22.

The command `seed-agency` is a local development seed only: it refuses to run unless `PP_ENV=local`
("seed-agency is a local development seed: it runs only with PP_ENV=local", exit code 2).

On a new environment, do this in a browser once the web app is published (step 3f):

1. Open `https://dev.<your domain>/for-letting-agents` and choose **Create your agency account**.
2. On the sign-in page choose **Sign up**. Use the address that will run the first agency, choose a password and enter
   the code that arrives by email. You come back to the form **Set up your letting agency**.
3. Fill in the form, tick **I agree to the terms of use** and choose **Create agency**. You land on the agency's
   dashboard, which says "Waiting for review".
4. Save the password in your password manager: the E2E run (section 8) signs in as this admin and needs it as
   `E2E_ADMIN_PASSWORD`.
5. Sign up with a second address, make it the first operator (section 12.3), sign in with it and approve the agency
   (section 22.4). Until then the agency can be used but cannot publish a listing.

An environment that already had agencies before this release needs none of these steps: the migration leaves them as
they were, able to advertise (section 22.7, check 5).

If an invite email is lost, resend it from **People** (the agency's admin) or from **Accounts** in the operator
console. A person who has never signed in gets the sign-in service's own email with a temporary password, which is
valid for **7 days** (`INVITE_VALID_DAYS` in `infra/pp_infra/auth.py`); resending asks for a new one.

## 5. Connect GitHub

1. Repository **variables** (Settings, Secrets and variables, Actions, Variables). No repository secrets are needed.

   | Variable | Value |
   |---|---|
   | `PP_AWS_ACCOUNT` | the dev account id |
   | `PP_DOMAIN_NAME` | same as section 1 |
   | `PP_HOSTED_ZONE_ID` | same as section 1 |
   | `PP_ALARM_EMAIL` | same as section 1 |
   | `PP_DEPLOY_ROLE_ARN` | `PpCicd-dev.DeployRoleArn` from step 3a |
   | `PP_SUPPORT_EMAIL` | optional: the support address the app shows (section 22.6, item 3) |
   | `PP_TERMS_VERSION` | optional: leave it unset (section 22.7, check 1) |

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
2. Run the end-to-end suites (section 8), including `tests/lettings.spec.ts` once the properties release is deployed and
   `tests/self-managed.spec.ts` once the self-managing landlords release is deployed.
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
- **Photos are written only by the API.** The media bucket has no human or pipeline write path; do not add one to the deploy role. Hand-run jobs use section 10.3.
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

The Playwright project lives in `e2e/` in this repository. It is not part of CI. It has three suites, run in file order:

- `tests/foundation.spec.ts`: sign-in, **People** and **Your workspaces**. The admin signs in, opens the old `/team`
  address (which lands on **People**), checks that the **Tenants** tab has no **Invite**, and invites a member of staff
  and a landlord. The landlord's first sign-in accepts the invite by itself. The member of staff is then invited as a
  landlord too, chooses **Accept** on **Profile**, switches between the two under **Your workspaces**, and loses the
  landlord access when the admin removes it. The admin removes both people at the end.
- `tests/lettings.spec.ts`: the applicant-to-tenant journey. The admin adds a property (inviting a landlord), creates a
  listing with a generated photo and publishes it, and checks the photo is served through `/media/`; an applicant signs up
  through the Cognito page from the apply link and applies; the admin records Right to Rent, approves, and activates the
  tenancy; the applicant, now a tenant, sees **My tenancy**. It then ends the tenancy and archives the property.
- `tests/self-managed.spec.ts`: a self-managing landlord. A new user signs up through the Cognito page, chooses
  **Manage my own properties**, keeps the defaults (`My properties`, `Private landlord`), creates the workspace and lands
  on the owner dashboard. The owner then adds a property (no landlord or approval step), publishes a listing with a generated photo, checks the public listing shows
  `Private landlord` and not the owner, closes the listing and archives the property.

All three **create real Cognito users and send real email** to `E2E_INBOX` (invitations, and Cognito's sign-up code for the
applicant, which the suite does not need to read). They use AWS credentials (default credential chain, region `eu-west-2`)
to manage those test users, so the session needs these actions on the dev user pool:
`cognito-idp:AdminSetUserPassword`, `cognito-idp:AdminDeleteUser`, `cognito-idp:AdminConfirmSignUp` and
`cognito-idp:AdminUpdateUserAttributes`. Use an inbox that supports `+` addressing; test addresses are
`local+e2e-<run>-<label>@domain` (labels `landlord`, `staff`, `lettings-landlord`, `applicant`, `owner`). The second
invite of the foundation suite is the platform's own email, sent through SES; the suite does not need it to arrive.

```bash
export E2E_BASE_URL="https://dev.$PP_DOMAIN_NAME"
export E2E_ADMIN_EMAIL=you@example.com              # an agency admin (section 4)
read -rs E2E_ADMIN_PASSWORD; export E2E_ADMIN_PASSWORD         # admin permanent password (no echo)
export E2E_INBOX=you@example.com
export E2E_USER_POOL_ID="$(aws cloudformation describe-stacks --stack-name PpAuth-dev \
  --query "Stacks[0].Outputs[?OutputKey=='UserPoolId'].OutputValue" --output text)"

cd e2e
npm ci
npx playwright install chromium     # Playwright 1.66 needs its own Chromium download
npm run test:headed                 # or: npm test; one suite only: npx playwright test tests/lettings.spec.ts
```

The self-managed suite does not sign the admin in, so it needs no admin variables.

Two things changed with sub-project 12 (section 22). The admin's agency must be able to advertise, or the lettings
suite cannot publish its listing: approve it in the operator console first. And `tests/foundation.spec.ts` was
rewritten for **People** and **Your workspaces**, and the lettings suite now reaches the tenant's access through
**Your workspaces** on **Profile**. **Neither change has been run against a deployed environment yet.** The new steps
were written from the design spec's wording and the screens' code, and they type-check, so on the first real run
expect to correct a name or two, as with the sign-in page selectors in `support/cognito.ts`. The foundation suite
reads no toast: each step waits for what the page shows afterwards.

After changing a suite, run `npm run typecheck` in `e2e/`: it checks the types and writes nothing. `npx playwright
test --list` then reads the files without opening a browser or signing in; it needs the five `E2E_` variables set,
to any value.

Cleanup: each suite deletes the Cognito users it created in `afterAll`. The foundation suite removes the access it gave in
its last test (the two people stay in the dev database with access removed, and **People** lists them only when
**State** is **Access removed**); the lettings suite ends its tenancy (reason "Created in error"), which removes the tenant membership, and then
archives its property. Its property, listing, application and tenancy rows stay in the dev database as synthetic history
(address `<run id> E2E Street`). Two leftovers also stay after every lettings run: the invited landlord (`lettings-landlord`,
shown as invited under **People**, **Landlords**, with its Cognito user deleted) and the applicant's user row and
`applicant` membership. Remove the invited landlord there now and then, so real members stay easy to tell apart. If a
run is aborted, delete leftover users with
`aws cognito-idp admin-delete-user --user-pool-id "$E2E_USER_POOL_ID" --username <email>`, remove remaining members
under **People**, and end or archive leftover `E2E Street` tenancies and properties in the app. Test results and traces
(`e2e/test-results`, `e2e/playwright-report`) can contain emails and screenshots, so do not share them.

The self-managed suite deletes its Cognito user in `afterAll` and archives its property. Its workspace (`My properties`,
owned by the deleted user), the `owner_landlord` membership, the user row, and the archived property and closed listing
(address `<run id> E2E Owner Street`) stay in the dev database: closing a workspace is not built yet. They are invisible to
every other workspace. If a run is aborted before the last test, sign in is no longer possible (the Cognito user is gone),
so the listing may stay published until someone with database access closes it; delete the Cognito user as above.

## 9. Local development

`AWS_PROFILE` is not forwarded into Docker Compose and `~/.aws` is not mounted. To run `seed-agency` locally (it is a
local seed only, section 4), or to invite a person who has never signed in, export temporary credentials into the
shell as described in [local-dev.md](local-dev.md) (`aws configure export-credentials`).
Do not duplicate those steps here; use that file as the source of truth.

## 10. Listings, applications and scheduled jobs

The properties and tenancies release adds these resources. They arrive through `Deploy dev` like any other change; nothing
here needs a manual deploy.

| Stack | What is new |
|---|---|
| `PpData-dev` | Media bucket for listing photos (output `MediaBucketName`): private, all public access blocked, SSE-S3, TLS only, no versioning. `uploads/` objects expire after a day. CORS allows `POST` from `https://dev.<domain>` and, in dev, the local app origin (`http://localhost:5173`) only. Its bucket policy lets CloudFront read `public/*` and nothing else |
| `PpWeb-dev` | `/media/*` CloudFront behaviour reading the media bucket's `public/` prefix through origin access control (1-hour cache). The content security policy also allows the media bucket's own address, for photo uploads and staff previews |
| `PpApp-dev` | API settings `PP_MEDIA_BUCKET`, `PP_MEDIA_PUBLIC_BASE_URL`, `PP_APPLICATION_RETENTION_DAYS` (180). The API task role can read, write and delete objects under `uploads/`, `private/` and `public/` only, and can disable Cognito users (erasure). Schedule group `pp-dev-jobs` with schedule `pp-dev-purge-applications`, which runs `python -m app.cli purge-applications` every day at 03:00 UK time (on the jobs task definition since sub-project 4, section 14), in security group `JobsSg` (the only group besides the API and migration ones allowed into Postgres; outbound is open because the task needs AWS APIs) |
| `PpMonitoring-dev` | Alarm `pp-dev-purge-schedule-dropped` and EventBridge rule `pp-dev-purge-task-failed` (emails the alarm topic) |
| `PpAuth-dev` | Cognito self sign-up, with an emailed verification code. In dev it also has the app client `LocalClient` (callback `http://localhost:5173/api/v1/auth/callback`, output `LocalClientId`) for the laptop app |

### 10.0 Deploy order (operator only)

`Deploy dev` normally does all of this. If you deploy by hand (operator only; agents and CI never run these commands), use
this order from `infra/` with the section 1 variables exported, because later stacks read values from earlier ones:

1. `PpData-dev` (media bucket and its policy).
2. `PpAuth-dev` (self sign-up). `PpApp-dev` reads the user pool from it, so it must come before `PpApp-dev`.
3. `PpApp-dev` (settings, task role permissions, schedule group and the purge schedule).
4. `PpWeb-dev` (the `/media/*` behaviour and the content security policy).
5. `PpMonitoring-dev` (the purge alarm and failure rule).

```bash
npx cdk deploy PpData-dev PpAuth-dev PpApp-dev PpWeb-dev PpMonitoring-dev --require-approval broadening
```

Run database migrations before the API code that needs them (section 7, expand then contract). The bucket policy lives in
`PpData-dev` on purpose, so `PpData-dev` never depends on `PpWeb-dev` or `PpApp-dev`.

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

**Check the browser content security policy on the first real photo upload.** On a listing page, add a photo with the
browser's developer tools open (Console and Network). The upload request must go to
`https://<MediaBucketName>.s3.eu-west-2.amazonaws.com/` and succeed, and the staff preview must load from the same host.
A "Refused to connect" or "Refused to load the image" CSP error means the API signed a different S3 address than the one
`PpWeb-dev` allows in `connect-src` and `img-src`; fix the address (do not widen the policy) and redeploy. The e2e suite
exercises the same path, but this one-time manual look shows the exact violation if there is one.

### 10.2 Laptop app with the dev bucket

The laptop app can use the dev pool (client `LocalClient`, output `PpAuth-dev.LocalClientId`) and the dev media bucket
(its CORS allows the local origin). The database stays local; dev RDS stays private and is changed only by the deploy
pipeline. There is no separate local pool stack. Steps are in
[local-dev.md](local-dev.md#using-the-dev-s3-bucket-from-your-laptop).

### 10.3 Running a job by hand (purge now, or retry an erasure)

Both commands run in the jobs security group. `purge-applications` runs on the **jobs** task definition (output
`JobsTaskFamily`, container `jobs`), whose role is the only one allowed to delete agreement documents;
`retry-erasure-disable` runs on the **API** task definition (output `ApiTaskFamily`, container `api`), whose role may
disable Cognito users. `purge-applications` is safe to repeat: it only erases applications that were rejected or
withdrawn more than `PP_APPLICATION_RETENTION_DAYS` days ago, and agreement files past their retention (section 14).
`retry-erasure-disable <user_id>` is the follow-up when an erasure could not disable the person's Cognito user (an audit
row `person.erase.idp_disable` with outcome `denied` records it, and the API logs an error).

```bash
out() { aws cloudformation describe-stacks --stack-name PpApp-dev \
  --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text; }
CLUSTER="$(out ClusterName)"; SG="$(out JobsSecurityGroupId)"; SUBNETS="$(out PrivateSubnetIds)"

FAMILY="$(out JobsTaskFamily)"; CONTAINER=jobs; COMMAND='["python","-m","app.cli","purge-applications"]'
# or: FAMILY="$(out ApiTaskFamily)"; CONTAINER=api
#     COMMAND='["python","-m","app.cli","retry-erasure-disable","<user id>"]'
OVERRIDES="$(jq -n --arg n "$CONTAINER" --argjson c "$COMMAND" '{containerOverrides:[{name:$n,command:$c}]}')"
TASK_ARN="$(aws ecs run-task --cluster "$CLUSTER" --task-definition "$FAMILY" --launch-type FARGATE \
  --group manual-job \
  --network-configuration "awsvpcConfiguration={subnets=[$SUBNETS],securityGroups=[$SG],assignPublicIp=DISABLED}" \
  --overrides "$OVERRIDES" --query 'tasks[0].taskArn' --output text)"
for i in 1 2 3 4 5 6; do   # each wait polls for up to 10 minutes; stop after about an hour
  aws ecs wait tasks-stopped --cluster "$CLUSTER" --tasks "$TASK_ARN" && break
  [ "$i" = 6 ] && { echo "Task $TASK_ARN is still running after an hour; check it in the console" >&2; exit 1; }
done
aws ecs describe-tasks --cluster "$CLUSTER" --tasks "$TASK_ARN" \
  --query "tasks[0].containers[?name=='$CONTAINER'] | [0].exitCode" --output text   # expect 0
aws logs get-log-events --log-group-name /pp-dev/api \
  --log-stream-name "$CONTAINER/$CONTAINER/${TASK_ARN##*/}" \
  --query 'events[].message' --output text
```

The commands print their result (for `purge-applications`, the counts) as one JSON object on stdout, and log JSON lines
to stderr at `PP_LOG_LEVEL` (`INFO`), with ids, types and counts only. Both reach the log stream; the result is the
line without a `level` field. Locally, `2>/dev/null` leaves only the result.

`--group manual-job` keeps hand-run tasks out of the `purge-applications` failure rule, so a failed manual run does not
email the alarm topic; read its exit code instead. The API task definition's health check expects the web server and
reports a retry container as unhealthy after about two minutes; ECS ignores that for one-off tasks and the job carries
on. The jobs task definition has no health check.

### 10.4 The daily purge and its alerts

The purge runs every day at **03:00 Europe/London** (the schedule `pp-dev-purge-applications` in group `pp-dev-jobs`). It
runs the command `python -m app.cli purge-applications` on the jobs task definition and erases applications that were
rejected or withdrawn more than `PP_APPLICATION_RETENTION_DAYS` (180) days ago. The command has an overall time limit, so
a hang exits non-zero instead of running on; a non-zero exit is what the failure alarm below reports. The purge also
removes the `applicant` membership of a lead who has no unerased application left, so that person no longer belongs to
the agency.

Two alerts cover failed runs, and both reach the alarm email:

- **`pp-dev-purge-schedule-dropped` alarm:** EventBridge Scheduler could not start the task after three attempts (for
  example the task definition or roles were changed by hand, or Fargate capacity was unavailable). Check
  `aws scheduler get-schedule ...` (10.1) and the most recent `Deploy dev` run, then run the purge by hand (10.3).
- **"pp-dev purge-applications task failed" email:** the task started and exited non-zero, or failed to start. The email
  gives the task ARN and stop code only. Read the log stream `jobs/jobs/<task id>` in `/pp-dev/api`, fix the cause, then run
  the purge by hand (10.3). A missed day is harmless: the next run erases everything that is due.

### 10.5 Cognito self sign-up

Anyone with the link to the Cognito page can now create an account. An account on its own gives no access to any agency
data: the API grants an `applicant` membership only when the person submits an application to a published listing.

- Cognito's built-in email sender is limited to **50 emails a day** per account, shared by sign-up codes, invites and
  password resets. Dev usage stays well under that; if it is ever reached, invites stop arriving until the next day.
  Moving to SES is a later change.
- Outsiders can also use that quota, because the web client is public. If invites stop arriving, check the email limit
  first. If an invite answers "This email can't be invited right now", look for an unconfirmed self sign-up with that
  address (`aws cognito-idp admin-get-user --user-pool-id <id> --username <email>`, status UNCONFIRMED) and delete it
  with `admin-delete-user`.
- Before any environment other than dev enables self sign-up, put SES and Cognito threat protection or a WAF in front of it.
- Watch the user count (`aws cognito-idp describe-user-pool --user-pool-id <id> --query UserPool.EstimatedNumberOfUsers`).
  To switch self sign-up off, set `self_sign_up_enabled=False` in `infra/pp_infra/auth.py` and merge it; a console change
  is drift that the next deploy reverts.

**Pool protection and token rotation.** The user pool has deletion protection on (and a Retain removal policy), so
`DeleteUserPool`, and a stack delete that reaches it, fail. To delete it on purpose, first set `deletion_protection=False`
in `infra/pp_infra/auth.py` and deploy, then delete. Both app clients rotate refresh tokens (feature plan Essentials): every
refresh returns a new refresh token and the old one stops working after a 10 second grace period. The API stores the new
one in the session and refreshes each session under a Redis lock, so parallel requests do not invalidate each other.

### 10.6 Creating a listing and sharing the apply link

Published homes are listed on the public site (sections 12 and 23). Staff can also share a listing's apply link
directly.

1. Sign in as agency staff or admin. **Properties**, **Add property**: enter the address, choose who decides applications
   (the landlord, or the agency where the landlord has delegated it) and add the landlord (an existing landlord member, or
   invite one).
2. Open the property and go to its **listing** page: fill in the headline, description, area, rent, frequency and
   available-from date, tick **Accepting applications**, and save.
3. Add photos (JPEG, PNG or WebP, up to 10 MB each, up to 20). Each is checked and resized by the API; a photo that is not
   a real image is rejected.
4. **Publish.** This needs at least one ready photo, the property must be vacant on the available-from date, and the
   agency must be able to advertise (an operator has approved it, section 22).
5. **Copy apply link** gives `https://dev.<domain>/apply/<12 characters>`. Send that link to applicants. They create an
   account (or sign in) from that page and come straight back to the form.
6. Closing the listing (or activating a tenancy on the property) stops new applications and removes the public photo
   copies; CloudFront may keep serving a removed photo for up to an hour.

### 10.7 Photos and personal data

- Dev holds synthetic data only (section 7). Do not upload photos showing people, documents or house numbers.
- Published photos (`public/` in the media bucket) are on the open internet through `https://dev.<domain>/media/...`;
  unpublished ones (`private/`) are only reachable through 5-minute links the API signs for staff.
- The media bucket is emptied and deleted if `PpData-dev` is destroyed.

## 11. Self-managed workspaces

The self-managing landlords release lets a landlord manage their own properties without an agency. It changes no AWS
resources: it arrives through `Deploy dev` with migration `0011` (run by the normal migration step), and Cognito self
sign-up (10.5) is already on.

### 11.1 What a workspace is

- A signed-in user with no workspace of their own can choose **Manage my own properties** (on the "Welcome to Property Platform"
  screen, or in **Profile**, **Settings**). They confirm a workspace name (default `My properties`) and the name shown on
  listings (default `Private landlord`). Each person can own one workspace; a second attempt is refused with 409 `workspace-exists`.
- The owner's role is **Owner** (`owner_landlord`). Creating the workspace switches the user into it straight away and
  opens the owner dashboard. Like agency admins and staff, the role is only ever granted deliberately (by creating a
  workspace, or for agency roles by an invite), never as a side effect of another action.
- Owners have their own menu. It includes **People** (the tabs **Landlords** and **Tenants**; there is no **Team**
  tab), **Get started** and **Workspace settings**. A co-owner is invited from a property's **Landlords** card
  (**Invite co-owner**, by name and email) and gets the landlord role for that property. Invitations to a person who
  has never signed in use Cognito's email quota (10.5).
- Every property the owner adds has the owner as primary landlord, and the owner always decides applications.
  The owner cannot be removed as a landlord, and no other landlord can be made primary (409 "You manage this property, so
  you stay its main landlord").
- Public listings show the workspace's "name shown on listings", never the owner's name or email. A workspace that
  keeps the name `Private landlord` can advertise at once. Under any other name it waits for an operator (section 22).
- Workspaces are isolated exactly like agencies: agency staff never see a self-managed workspace's records, and the owner
  never sees an agency's.

### 11.2 Landlords under an agency

A landlord in an agency workspace sees a **Who can access this property** card on each property: the agency name, when they
became a landlord of the property, and the names and roles of the agency's active admins and staff (no emails). Opening it
is audited as `property.access_view`.

### 11.3 Support notes

- **Audit actions:** `workspace.create`, `workspace.update` and `property.access_view` (ids only in metadata).
- **Erasing an owner** is refused only while their workspace has any property, archived or not. The person page says "They
  manage their own properties. Archive or hand over the properties first." With no property left, the owner can be erased. Closing or deleting a workspace, and moving a
  property to an agency, are not built yet (sub-project 10); leave such workspaces in place.
- **Renaming:** a workspace's owner, and since sub-project 12 an agency's admin, can change the workspace name and the
  name shown on listings (**Workspace settings** or **Agency settings**, `PATCH /api/v1/workspaces/current`). A new
  name on listings takes the listings off the public site until an operator has looked at it; a landlord's own
  workspace that goes back to exactly `Private landlord` advertises again at once (section 22).

## 12. Public marketplace and platform operators (sub-project 5a)

What the stacks add: repository `pp-dev-public-site`; in `PpApp-dev` a second Fargate service `pp-dev-public-site`
(256 CPU, 512 MB, no secrets, no task role permissions, security group reaching the API only), a private DNS namespace
`pp-dev.internal` where the API registers as `api`, two load balancer rules that send `/to-rent*`, `/property/*`,
`/sitemap.xml` and `/robots.txt` to the site, and the secret `pp-dev/report-ip-salt` (given to the API and migration
tasks as `PP_REPORT_IP_SALT`); in `PpWeb-dev` four CloudFront behaviours for those paths that cache pages for 60 seconds.

### 12.1 Before the first deploy that includes it

The API service gains a service-discovery registration. Run `npx cdk diff PpApp-dev` from `infra/` and check the API
service (`Service`) is updated in place, not replaced; if CloudFormation would replace it, deploy in a quiet period.
`Deploy dev` builds and pushes the site image and records `/pp/dev/site-image-tag` before `cdk deploy`.

If this is the first deploy of the site, the `pp-dev-public-site` repository must exist before the `Deploy dev` workflow
pushes the site image. The registry stack defines it, so deploy `PpRegistry-dev` first (`npx cdk deploy PpRegistry-dev`
from `infra/`; see 3a). The `/pp/dev/site-image-tag` parameter is not part of any stack: the `Deploy dev` workflow creates
or updates it with `put-parameter --overwrite` after pushing the image (or the manual step in 3b does), and the app stack
reads it at deploy time, so it must exist before `cdk deploy PpApp-dev`.

Confirm the API setting `trusted_proxy_hops` (`PP_TRUSTED_PROXY_HOPS`) is 2 in AWS (CloudFront plus the load
balancer). Otherwise the per-IP report limits and IP hashes see one shared address.

### 12.2 After the first deploy: fill the marketplace

Run `rebuild-marketplace` once as in 10.3 with
`COMMAND='["python","-m","app.cli","rebuild-marketplace"]'`. It is safe to repeat and prints `added`, `updated` and
`removed`. Until postcode data is loaded, town and district search work and a search near a place answers "We couldn't
find that postcode or place". Loading the ONS Postcode Directory in dev needs the file inside a task (the command reads a
local path); it is a separate operator step, not automated here.

When you run `import-postcodes`, supply the local authority district names file(s) with `--names` so they cover every
`oslaua` in the data; otherwise a postcode with no built-up area name falls back to its district code as the town name.
If the rebuild after the import fails, the postcode tables are already replaced, so run `rebuild-marketplace` again.

### 12.3 Platform operators

The commands below run on the **migration** task definition (they use the owner login). The person must have signed
in once (or signed up) first.
This command is needed once, for the very first operator, who has nobody to add them. Every later operator is added
and removed in the console (**Operators**).
A person granted operator rights mid-session should sign out and in again so the 30-minute idle limit applies from the
start.

```bash
out() { aws cloudformation describe-stacks --stack-name PpApp-dev \
  --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text; }
CLUSTER="$(out ClusterName)"; FAMILY="$(out MigrateTaskFamily)"
SG="$(out MigrateSecurityGroupId)"; SUBNETS="$(out PrivateSubnetIds)"
COMMAND='["python","-m","app.cli","grant-operator","<email>","--by","<your name>"]'
# or: '["python","-m","app.cli","revoke-operator","<email>"]' or '["python","-m","app.cli","list-operators"]'
OVERRIDES="$(jq -n --argjson c "$COMMAND" '{containerOverrides:[{name:"migrate",command:$c}]}')"
aws ecs run-task --cluster "$CLUSTER" --task-definition "$FAMILY" --launch-type FARGATE --group manual-job \
  --network-configuration "awsvpcConfiguration={subnets=[$SUBNETS],securityGroups=[$SG],assignPublicIp=DISABLED}" \
  --overrides "$OVERRIDES" --query 'tasks[0].taskArn' --output text
```

Read the result in the `/pp-dev/api` log group, stream `migrate/migrate/<task id>`. A refusal prints `error: ...` and
the task exits 1. `revoke-operator` refuses to remove the last operator ("this is the last platform operator: give
the role to another person first (grant-operator), so that the console is never left with nobody"): grant another
first. Review the operators every month on the console's **Operators** page (or with `list-operators`) and remove
anyone who no longer needs access. Operators have no two-factor sign-in (owner decision); their sessions end after 30
minutes without activity, and every action is audited with no agency (`marketplace.take_down`,
`marketplace.restore`, `marketplace.dismiss`, and the `operator.*` actions of section 22). What an operator can and
cannot do is in section 22.4.

### 12.4 Reports and their retention

Reports are kept in `listing_reports`. The daily `purge-applications` job also clears reporters' IP hashes after 30 days
and deletes resolved reports 12 months after resolution; its output now has `report_ip_hashes_cleared` and
`reports_deleted`. Report notes and emails are never logged.

## 13. Viewings (sub-project 5b)

What changes: migration `0014` adds the `viewings` table (row-level security, no `DELETE` for the runtime role) and the
permissions `viewings.view`, `viewings.manage` and `viewings.request`; the normal deploy runs it (3d and 3e). No new
infrastructure, schedule or secret.

- **Setting:** `PP_VIEWING_REQUEST_RATE_PER_HOUR` (default 5) limits successful viewing requests per person per hour.
  Leave it unset unless the default needs changing. Requests also share the per-IP limit of applying.
- **Daily purge:** the `purge-applications` job (10.4) also blanks the message and internal note of viewings that ended
  (attended, no-show or cancelled) more than `PP_APPLICATION_RETENTION_DAYS` days ago, audited as `viewing.purge`. Its
  output gains `viewings_purged`. A person whose only link to an agency was a viewing loses the `applicant` membership
  once that viewing is purged.
- **Erasure:** an open viewing (requested or booked) blocks erasing the person: "They have an open viewing. Cancel it
  first." Erasure blanks the message and internal note of the person's ended viewings; dates and outcomes stay.
- **Closing a listing** (by hand or by activating a tenancy) cancels its open viewings with "The listing has closed";
  approving an application cancels other people's open viewings with "The property is no longer available". An operator
  take-down leaves viewings alone.
- **Live check:** after the first deploy that includes this release, follow "Trying viewings locally" in
  `docs/runbooks/local-dev.md` on `https://dev.<domain>` (the public listing page is `/property/<slug>`, the request
  card is on `/apply/<slug>#viewing`).

## 14. Agreements (sub-project 4)

What changes: migration `0015` adds `agreements`, `agreement_signers`, `agreement_files`, `agreement_events` and
`notification_log` (row-level security; files and events cannot be changed or deleted by the runtime role), the
`cancelled` tenancy status and the permissions `agreements.view`, `agreements.manage`, `agreements.approve` and
`agreements.sign` (ids 27 to 30). Every existing draft tenancy gets an agreement awaiting upload, so **existing drafts
cannot be activated until their agreement is completed**; tenancies that are already active are not affected. Tell
users before the deploy. `PpData-dev` gains the documents bucket and a GuardDuty malware protection plan, `PpApp-dev`
the SES identity, new API settings and the jobs task definition, `PpWeb-dev` the documents bucket in `connect-src`.

### 14.1 Before the first deploy that includes it (operator only)

1. **GuardDuty Malware Protection for S3.** The scan tag name (`GuardDutyMalwareScanStatus`), its values
   (`NO_THREATS_FOUND`, `THREATS_FOUND`, `UNSUPPORTED`, `ACCESS_DENIED`, `FAILED`; see `backend/app/core/scanning.py`)
   and the `MalwareScanRole` policy in `infra/pp_infra/data.py` were checked against the AWS GuardDuty user guide. You
   still check, in the current AWS documentation, that the service is available in eu-west-2 and what it costs (charged
   per GB scanned and per object).
2. **SES.** The `EmailIdentity` writes three DKIM `CNAME` records to the hosted zone; verification takes up to a few
   hours. A new account is in the SES sandbox and can email verified addresses only: request production access for
   eu-west-2 in the SES console (transactional mail, a low daily volume) before real tenants are invited. Mail is sent
   from `no-reply@<domain>`. Until production access is granted, emails only reach verified recipient addresses, so
   verify the addresses of your test users (for example you@example.com) in the SES console first.
3. **Permissions.** `cdk deploy PpData-dev` creates `AWS::GuardDuty::MalwareProtectionPlan` and `cdk deploy PpApp-dev`
   creates the SES identity. If CloudFormation reports AccessDenied for `guardduty:CreateMalwareProtectionPlan`,
   `iam:PassRole` or `ses:CreateEmailIdentity`, re-bootstrap or extend the bootstrap execution policy (section 2) and
   deploy again.
4. **Diff.** From `infra/` with the section 1 variables exported, run `npx cdk diff PpData-dev PpAuth-dev PpApp-dev`.
   A replaced resource shows as `[-/+]` (or "requires replacement"), not `[~]`. The API task definition showing as
   `[-/+]` is expected: its container settings change, so ECS registers a new revision and the service rolls onto it.
   Only the ECS service (`Service`) and the load balancer target group must not show replacement; if either would be
   replaced, stop and deploy in a quiet period. The jobs task definition appears as a new resource next to it.
5. Deploy in the order of 10.0: `PpData-dev`, `PpAuth-dev`, `PpApp-dev`, then `PpWeb-dev` and `PpMonitoring-dev`.

### 14.2 Checks after that deploy

```bash
out() { aws cloudformation describe-stacks --stack-name "$1" \
  --query "Stacks[0].Outputs[?OutputKey=='$2'].OutputValue" --output text; }
DOCS="$(out PpData-dev DocumentsBucketName)"
aws s3api get-public-access-block --bucket "$DOCS" --query PublicAccessBlockConfiguration   # all true
aws s3api get-bucket-lifecycle-configuration --bucket "$DOCS" --query 'Rules[].{id:ID,prefix:Prefix}'
aws guardduty list-malware-protection-plans --query 'MalwareProtectionPlans[].MalwareProtectionPlanId'
aws sesv2 get-email-identity --email-identity "$PP_DOMAIN_NAME" --query '{verified:VerifiedForSendingStatus,dkim:DkimAttributes.Status}'
```

Then follow "Trying agreements locally" in `docs/runbooks/local-dev.md` on `https://dev.<domain>`, with real inboxes.
After the first upload, the file shows "Checking the file..." until GuardDuty tags it (usually under a minute); the
card refreshes by itself. If it never clears, look in the API log for an error line carrying the AWS error code from the
scan-result read: `AccessDenied` means the API role lacks `s3:GetObjectTagging` on `agreements/*` (the file stays
"Checking the file..." until that is fixed). Otherwise check the plan's status in the GuardDuty console and
`aws s3api get-object-tagging --bucket "$DOCS" --key agreements/<agency>/<agreement>/<file>`.

### 14.3 Settings, retention and erasure

- **Settings** (set by CDK): `PP_DOCUMENTS_BUCKET`, `PP_DOCUMENT_SCANNER=guardduty` (`fake` is refused outside local),
  `PP_EMAIL_SENDER=ses`, `PP_EMAIL_FROM`. Optional: `PP_AGREEMENT_RETENTION_YEARS` (6) and
  `PP_CANCELLED_AGREEMENT_RETENTION_DAYS` (180), both still subject to legal advice before go-live.
- **Daily purge** (10.4): files of completed agreements are deleted 6 years after the tenancy ended, and of cancelled
  agreements 180 days after cancellation; names, reasons and other parties' names are cleared, audited as
  `agreement.purge`. Output gains `agreements_purged`. A storage error skips that agreement until the next run (logged).
  Only the jobs task role may delete documents; the API role cannot.
- **Erasure:** a person signing an agreement still in progress cannot be erased ("They are signing a tenancy agreement
  that is still in progress."). Otherwise erasure goes ahead and leaves agreement files and signer records untouched;
  the person page says "A signed agreement must be kept until <date>".
- **Emails:** each attempt is logged in `notification_log` with its type and status (`sent`, `failed`, `skipped`); no
  address, subject or body is stored. A failed send never undoes the action.
- **Downgrade:** rolling back migration `0015` deletes cancelled tenancies and every agreement record; the documents
  bucket keeps its objects (it is retained). Do not roll back after real use without a database snapshot.

## 15. Messages and notifications (sub-project 7a)

What changes: migration `0016` adds `conversations`, `messages`, `message_attachments`, `conversation_reads`,
`notifications` (row-level security on all five; messages and conversations cannot be deleted by the runtime role, and a
message can only ever be blanked by retention) and `notification_preferences` (per person, not per workspace), gives
`notification_log` a link to the in-app entry, a `channel` and the status `suppressed`, and adds the permissions
`messages.use` and `messages.manage` (ids 31 and 32). The agreement emails of sub-project 4 now go through the shared
notification service: their wording is unchanged, each also creates an in-app entry, and the person who acted is no
longer emailed about their own action. The normal deploy runs the migration (3d and 3e). `PpData-dev` widens the
GuardDuty malware protection plan to the `messages/` prefix of the documents bucket, and `PpApp-dev` lets the API role
read and write `messages/*` and the jobs role delete it. No new schedule, secret or third-party account; push and SMS
are not part of 7a.

- **Before the deploy (operator only):** from `infra/` with the section 1 variables exported, run
  `npx cdk diff PpData-dev PpApp-dev`. Expect in-place changes (`[~]`) to the malware protection plan's protected
  prefixes, the `MalwareScanRole` policy (its trust keeps the `aws:SourceAccount` condition) and the API and jobs task
  role policies, plus a new API task definition revision, and nothing else. The API task definition showing as `[-/+]`
  is expected, as in 14.1 step 4: ECS registers a new revision and the service rolls onto it. Adding a prefix to the
  plan is an in-place update (CloudFormation: "Update requires: No interruption"). Only the GuardDuty malware
  protection plan, the documents bucket and the ECS services must not show `[-/+]` replacement; if any of them does,
  stop and investigate before deploying. Deploy
  `PpData-dev` before `PpApp-dev` (10.0).
- **Settings** (all optional, defaults shown): `PP_MESSAGE_RATE_PER_HOUR` (60) successful messages per person per hour,
  on top of the per-IP limit; `PP_MESSAGE_ATTACHMENT_MAX_BYTES` (10485760); `PP_MESSAGE_RETENTION_YEARS` (6);
  `PP_NOTIFICATION_RETENTION_DAYS` (365). Retention periods are still subject to legal advice before go-live.
- **Who can start a conversation:** an applicant on a draft tenancy can read and reply to a conversation but cannot
  start one (the API returns 403); an active tenant can.
- **Emails:** a message email names the sender's role and the address, never the message text: "You have a new
  message from the agent about <address>". A recipient is emailed only when the conversation turns from read to unread
  for them; agency staff are emailed only about conversations they started or wrote in (all staff get the in-app
  entry); in a self-managed workspace the owners are always emailed. Each attempt is one `notification_log` row with
  type and status (`sent`, `failed`, `skipped`, `suppressed`); no address, subject or body is stored.
- **Attachments:** up to 5 PDF, JPEG or PNG files of at most 10 MB per message, uploaded to `incoming/` and stored under
  `messages/<agency>/<conversation>/<attachment>`, so GuardDuty scans them; a file cannot be downloaded until it is
  clean. Downloads are 5-minute links and are audited (`message.attachment_download`).
- **Daily purge** (10.4): tenancy conversations are blanked 6 years after the tenancy ended, or 180 days after it was
  cancelled (`PP_CANCELLED_AGREEMENT_RETENTION_DAYS`); property conversations 6 years after their last message. A purge
  deletes the attachment objects, blanks bodies, the subject and file names, and keeps the rows (audited as
  `conversation.purge`). Files never sent are removed after 24 hours; in-app entries and delivery rows older than
  `PP_NOTIFICATION_RETENTION_DAYS` are deleted (audited as `notifications.purge` with counts). Output gains
  `conversations_purged`, `unsent_attachments_purged`, `notifications_deleted` and `deliveries_deleted`. A storage error
  skips that conversation until the next run (logged). Only the jobs task role may delete attachments.
- **Erasure:** messages a person sent stay until their conversation's retention ends and show "Erased person"; the
  person page says "Messages they sent are kept until <date>, then removed". Erasure deletes their in-app entries,
  read states and notification preferences; delivery rows keep only the user id, type and status.
- **Downgrade:** rolling back migration `0016` drops every conversation, message, attachment record, in-app entry and
  preference, and the `suppressed` delivery rows; attachment objects stay in the documents bucket. Do not roll back
  after real use without a database snapshot.
- **Live check:** after the first deploy that includes this release, follow "Trying messages locally" in
  `docs/runbooks/local-dev.md` on `https://dev.<domain>` with real inboxes. An attachment shows "Checking file" until
  GuardDuty tags it (usually under a minute; reload the thread). If it never clears, look in the API log for an
  error line from the scan-result read: `AccessDenied` means the API role lacks `s3:GetObjectTagging` on `messages/*`.
  Otherwise check that the plan lists `messages/` in the GuardDuty console and run
  `aws s3api get-object-tagging --bucket "$DOCS" --key messages/<agency>/<conversation>/<attachment>` (14.2).

## 16. Issues and complaints (sub-project 8a)

What changes: migration `0017` adds `record_counters` (per-workspace reference numbers such as `ISS-00042` and
`CMP-00007`), `issues`, `issue_updates`, `complaints`, `complaint_updates` and `evidence_files` (row-level security on
all of them; none can be deleted by the runtime role, and text can only ever be blanked by retention), widens the
notification categories and types, and adds the permissions `issues.view`, `issues.report`, `issues.update`,
`issues.manage`, `complaints.view`, `complaints.raise` and `complaints.manage` (ids 33 to 39). The normal deploy runs the
migration (3d and 3e). `PpData-dev` widens the GuardDuty malware protection plan to the `evidence/` prefix of the
documents bucket, and `PpApp-dev` lets the API role read and write `evidence/*` and the jobs role delete it. No new
schedule, secret or third-party account. The app does not arrange repairs or contact contractors: it records reports and
the managing side's updates.

- **Before the deploy (operator only):** from `infra/` with the section 1 variables exported, run
  `npx cdk diff PpData-dev PpApp-dev`. Expect in-place changes (`[~]`) to the malware protection plan's protected
  prefixes, the `MalwareScanRole` policy (its trust keeps the `aws:SourceAccount` condition) and the API and jobs task
  role policies, and nothing else. Check the current GuardDuty quotas page for the number of protected prefixes a plan
  may hold (three after this release: `agreements/`, `messages/` and `evidence/`) and the pricing page for the scanned
  volume; neither is confirmed here. If the diff shows the plan as `[-/+]`, deploy in a quiet period (15). Deploy
  `PpData-dev` before `PpApp-dev` (10.0).
- **Settings** (all optional, defaults shown): `PP_CASE_RATE_PER_HOUR` (10) issues and complaints a person may create
  per hour; `PP_CASE_UPDATE_RATE_PER_HOUR` (60) updates per person per hour; `PP_EVIDENCE_MAX_BYTES` (10485760);
  `PP_EVIDENCE_MAX_EDGE` (4096) pixels on the long edge of a stored photo; `PP_ISSUE_RETENTION_YEARS` (6);
  `PP_COMPLAINT_RETENTION_YEARS` (6). Retention periods are still subject to legal advice before go-live.
- **Emails:** the shared notification service of 15 sends the ten issue and complaint types under the categories
  `issues` and `complaints`, which people can switch off on their profile. An email names the reference and the
  address, never the description, an update or a file name. Internal complaint notes never reach the tenant.
- **Evidence:** up to 5 JPEG, PNG, WebP or PDF files of at most 10 MB per entry, uploaded to `incoming/`, confirmed by
  the API and stored under `evidence/<agency>/<issue or complaint>/<file>` (plus `.thumb` for photos), so GuardDuty
  scans them. Photos are re-encoded without location, camera or other metadata before they are stored; a cleaned
  photo that is still over the limit is refused with 422 "Each file must be 10 MB or smaller" before anything is
  stored. PDFs are stored as uploaded. A file cannot be downloaded, nor its thumbnail shown, until it is clean.
  Downloads are 5-minute links and are audited (`evidence.download`); thumbnail views are not.
- **Daily purge** (section 10.3 of `docs/superpowers/specs/2026-12-17-issues-complaints-design.md`): the new family `cases` blanks issues 6 years after the later of the tenancy's
  end and the last activity (issues without a tenancy once resolved; issues on an active tenancy never), and
  complaints 6 years after they were closed (open complaints never). A purge deletes the evidence objects and
  thumbnails, blanks titles, descriptions, update bodies and file names, and keeps the rows (audited as `issue.purge`
  and `complaint.purge` with counts). Evidence never linked is removed after 24 hours (`evidence.purge`). Output gains
  `cases_purged`, `complaints_purged` and `staged_evidence_purged`. A purged issue is read-only and is left out of the open counts and the open list. A storage error skips that
  record, is logged, and the run still exits 0 (no failure email); the record is tried again the next day. A family
  or an agency that fails as a whole makes the command exit 1 after printing the counters (failure email, spec 10.4).
  Only the jobs task role may delete evidence.
- **Erasure:** a person with an open complaint cannot be erased until it is closed ("they have an open complaint").
  Issues and complaints they reported or wrote on stay until retention ends and show "Erased person"; the person page
  says "Issues and complaints they reported are kept until <date>, then removed".
- **Downgrade:** rolling back migration `0017` drops every issue, complaint, update and evidence record and the
  reference counters, and the issue and complaint notifications; evidence objects stay in the documents bucket. Do not
  roll back after real use without a database snapshot.
- **Live check:** after the first deploy that includes this release, follow "Trying issues and complaints locally" in
  `docs/runbooks/local-dev.md` on `https://dev.<domain>` with real inboxes and a phone. A file shows "Checking file"
  until GuardDuty tags it (usually under a minute; reload the page). If it never clears, look in the API log for an
  error line from the scan-result read: `AccessDenied` means the API role lacks `s3:GetObjectTagging` on `evidence/*`.
  Otherwise check that the plan lists `evidence/` in the GuardDuty console and run
  `aws s3api get-object-tagging --bucket "$DOCS" --key evidence/<agency>/issue/<file>` (14.2).

## 17. Inspections (sub-project 8b-1)

What changes: migration `0018` adds `inspection_plans`, `inspections`, `inspection_updates`, `inspection_drafts`,
`inspection_reports`, `inspection_acknowledgements`, `inspection_follow_ups` and `inspection_summary_runs` (unused
until 8b-2; row-level security on all of them;
none can be deleted by the runtime role, published versions never change except the one-time share and the retention
blanking), adds `inspection_id` and `captured_at` to `evidence_files`, widens the reference counters (`INS-00001`), the
evidence and notification checks, and adds the permissions `inspections.view`, `inspections.manage`,
`inspections.request` and `inspections.respond` (ids 40 to 43; applicants get none). The normal deploy runs the
migration (3d and 3e). No infrastructure change: inspection photos are stored under the `evidence/` prefix that 8a
already scans and grants, and nothing new is scheduled or emailed from the jobs task (the monthly summary and its
emails come with 8b-2). The app records proposed visits, the tenants' replies and the reports; it does not decide
whether a visit may go ahead.

- **Settings** (all optional, defaults shown): `PP_INSPECTION_RETENTION_YEARS` (6); `PP_INSPECTION_MAX_FILES` (200)
  photos and files per inspection; `PP_INSPECTION_FILES_PER_BATCH` (10) per upload. New requests and inspections count
  against `PP_CASE_RATE_PER_HOUR`, and replies and comments against `PP_CASE_UPDATE_RATE_PER_HOUR`, each under its own
  counter. Retention periods are still subject to legal advice before go-live.
- **Emails:** the shared notification service of 15 sends the ten inspection types under the category `inspections`,
  which people can switch off on their profile. An email names the reference and the address, never a date, a time, a
  message, a note, an observation, a comment or a name. Missed visits and acknowledgements are in-app only.
- **Photos:** stored as 8a evidence under `evidence/<agency>/inspection/<file>`. Before the metadata is dropped, the
  photo's own capture time (EXIF `DateTimeOriginal`) is kept and shown as "device time, not verified"; nothing else
  from EXIF is kept. Landlords see the photos of published versions, tenants only those of versions shared with them;
  photos only in the draft are visible to the managing side alone.
- **Daily purge** (section 10.3 of `docs/superpowers/specs/2026-12-17-inspections-design.md`): the new family
  `inspections` runs after `cases`. It blanks inspections 6 years after the later of the tenancy's end and the last
  activity (inspections without a tenancy once completed, cancelled or did not go ahead; inspections on an active
  tenancy, requested or scheduled ones never). A purge locks the inspection row, deletes its evidence objects and
  thumbnails, blanks file names, the draft, every version's text and content, update bodies, follow-up notes and the
  inspection's messages, and keeps the rows (audited as `inspection.purge` with counts). A photo not used in any draft
  or version 7 days after upload is deleted by the daily job. Output gains `inspections_purged` and `unused_inspection_files_purged`.
  A purged inspection is read-only and its notifications show the "no longer available" title (now also for purged
  issues and complaints). Storage errors behave as in 16.
- **Erasure:** replies and comments a person wrote on inspections stay until retention ends and show "Erased person";
  the person page says "Inspection replies and comments they wrote are kept until <date>, then removed".
- **Downgrade:** rolling back migration `0018` drops every inspection, plan, draft, version, acknowledgement and
  follow-up, the inspection notifications and the inspection columns of `evidence_files` (rows of inspection photos go
  with them); the objects stay in the documents bucket. Do not roll back after real use without a database snapshot.
- **Known limits:** a landlord's request is not linked to a tenancy (the request form has no tenancy field and
  scheduling the request does not add one), so tenants never see or hear about that inspection; to involve them, the
  managing side schedules an inspection with the tenancy chosen. Inspection photos show as thumbnails only: there is no
  download button.
- **Live check:** after the first deploy that includes this release, follow "Trying inspections locally" in
  `docs/runbooks/local-dev.md` on `https://dev.<domain>` with real inboxes and a phone.

## 18. Rent tracking (sub-project 6a)

What changes: migration `0019` adds `rent_accounts` (one per tenancy) and `rent_entries` (the ledger: charges, opening
balances, payments, extra charges and credits), both with row-level security; neither can be deleted by the runtime
role, and an entry's amount and dates are never edited: it can only be reversed once, with a reason (only the retention
blanking clears its text). The reference counters gain receipt numbers (`RCT-00001`), and the permissions `rent.view`
and `rent.manage` are added (ids 44 and 45; `rent.view` for agency admins, staff, workspace owners, landlords and
tenants, `rent.manage` for the managing side only; applicants get none). The normal deploy runs the migration (3d and
3e). No infrastructure change: the daily charges and the retention blanking run inside the existing
`purge-applications` job, and nothing is emailed. The app records rent due and received; it never takes, holds or sends
money, and "arrears" only means "due and not recorded as received".

- **Settings** (optional, default shown): `PP_RENT_RETENTION_YEARS` (6, from 1 to 50). Rent writes are limited per IP
  at the sign-in rate (`PP_RATE_LIMIT_AUTH_PER_MINUTE`, own bucket `rent-write`). The retention period is subject to
  legal advice.
- **Charges:** created up to 35 days ahead when tracking is set up and by the daily job, never twice for one due date.
  Monthly charges keep the first due date's day (the 31st becomes the last day of a shorter month); weekly ones fall
  every 7 days. When a tenancy ends, charges due after its end date are reversed ("The tenancy ended", audited as
  `rent.end_reversal`). A charge reversed by hand is not created again, unless the setup is then changed.
- **Changes and repeats:** the setup can be changed only until the first payment is recorded (a reversed payment
  counts); the old charges and opening balance are reversed ("Tracking setup changed") and created again. Saving the
  setup unchanged changes nothing. A payment or adjustment sent twice from one form is recorded once: the dialog then
  offers only **Close**, as for any refusal of this kind (409). References, notes and reasons with control characters
  are refused.
- **Daily job** (spec section 7 of `docs/superpowers/specs/2026-12-21-rent-and-money-design.md`): the new family
  `rent` runs after `inspections`, one transaction per workspace. It creates the day's charges (audited as
  `rent.charges` with counts), then blanks the references, notes and reversal reasons of rent records 6 years after the
  later of the tenancy's end and the last entry recorded or reversed, keeping amounts, dates and rows (audited as
  `rent.purge`). A purged rent record is read-only. Output gains `rent_charges_created` and `rent_accounts_purged`.
- **Erasure:** rent records stay until retention ends and the person shows as "Erased person"; the person page says
  "Rent records of their tenancy are kept until <date>, then their references and notes are removed" (before the
  tenancy has ended: "until 6 years after the tenancy ends"). Arrears do not block erasure.
- **Downgrade:** rolling back migration `0019` drops every rent account and entry, the receipt counters and the two
  permissions. Do not roll back after real use without a database snapshot.
- **Known limits:** reminders are section 19 (6b); deposits, statements and exports are section 20 (6c). A rent change needs a new tenancy.
  Part periods are not calculated: record a credit or an extra charge with a reason. Tenants lose access to their
  receipts when the tenancy ends and they have no other active tenancy, as with the rest of the tenancy.
- **Live check:** after the first deploy that includes this release, follow "Trying rent tracking locally" in
  `docs/runbooks/local-dev.md` on `https://dev.<domain>`.

## 19. Rent reminders (sub-project 6b)

What changes: migration `0020` adds `rent_reminder_settings` (one row per workspace: on or off, the three day counts and
the date reminders were last turned on) and `rent_reminders` (one row per charge and reminder kind, never changed or
deleted by the runtime role), both with row-level security, and three columns on `rent_accounts` for the pause of one
tenancy and its note. Notifications gain the category and target `rent`. The daily `purge-applications` job now sends
email, so the **jobs task** gets `PP_EMAIL_SENDER=ses`, `PP_EMAIL_FROM` and the same `ses:SendEmail` permission as the
API (restricted to the domain identity and the from address). Deploy `PpApp-dev` with the release (the normal pipeline
does it); the migration runs in 3d and 3e. There is nothing to set by hand.

- **Off by default.** Nothing is sent for a workspace until someone with `rent.manage` opens **Rent** and turns
  reminders on under **Rent reminders**. Defaults: 3 days before the due date, 3 days after and 14 days after (limits:
  1 to 14 days before; 1 to 29 days after; the last reminder 2 to 30 days after and later than the first one after).
  Changes are audited as `rent.reminder_settings`. A save is refused if the settings changed since the form was
  opened; saving the settings or a pause while offline fails at once instead of waiting.
- **Who gets what.** Current tenants of an active, tracked tenancy (on the tenancy, an active tenant membership in the
  workspace, not erased) get an in-app notification and an email. The emails say only "Rent is due soon for
  <address>." or "We have not recorded a rent payment for <address>. If you have already paid, please contact the
  agency." ("the owner" for a self-managed workspace), with a link: never an amount or a date. The managing side gets
  an in-app alert ("Rent for <address> is due and not recorded as received"), never an email: one per tenancy in a run,
  and only once for each due date. It goes to the person who set up tracking while they still hold `rent.manage`,
  otherwise to everyone who holds it. Tenants switch the emails off under **Profile**, "Email me about rent". A tenancy
  with no current tenant still has its reminder recorded (and the alert sent), so someone who joins later does not get
  that one.
- **What is never sent.** A reminder goes only while the charge is not fully covered (payments and credits count
  against the oldest amount first), and this is checked again when the email is written (the delivery is then logged
  `skipped`). Nothing for the opening balance or extra charges, for charges due before tracking was set up or before
  reminders were last turned on (so turning them on sends nothing for old arrears), for a charge more than 30 days old,
  for an ended tenancy or a purged rent record, or while the tenancy is paused (rent page, **Pause reminders**, with an
  optional note seen by the managing side only; no alerts either; audited as `rent.reminders_pause` and
  `rent.reminders_resume`, never with the note). After missed runs only the latest reminder that applies is sent.
- **At most once.** A sent reminder counts per due date: each due date of a tenancy gets each reminder at most once,
  even after a changed setup has reversed the charges and created them again (so a corrected amount is not reminded
  again at the same stage). A tenant gets at most one "due soon" and one "not recorded" message per tenancy in a run,
  however many charges it covers. A failed email is logged `failed` in `notification_log` and **not retried**: the
  in-app notification stays. Two runs at the same time send nothing twice.
- **Daily job** (03:00 UK time, 10.4). The new family `rent-reminders` runs after `rent` (so the day's charges exist),
  one transaction per workspace, and sends that workspace's emails right after its commit, before the next workspace.
  "Today" is the date in Europe/London. Audited as `rent.reminders` with counts only. Output gains
  `rent_reminders_sent` (charge reminders recorded, not emails), `rent_alerts` and `rent_reminder_emails_failed`
  (reminder emails that failed, or whose delivery could not be recorded; they are not retried and the job still exits
  0). Each failed email is also logged as a warning `notification email failed` with its type and error type only.
- **Time limit.** `PP_PURGE_TIMEOUT_SECONDS` (900) covers the whole job, sending included, and each email is one
  `SendEmail` call. A very large first run could run out of time: the unsent emails of the workspace being sent are
  then lost for good (their reminders are recorded; the in-app entries stay) and no counts are printed. Workspaces not
  yet reached are handled by the next run.
- **SES.** The SES sandbox applies to the jobs task too: until production access is granted only verified addresses
  receive reminders (the others are logged `failed`, not retried). In the sandbox the task's permission may also have
  to cover the recipient's verified identity, not only the sending domain: this is not confirmed, so check in the live
  run that the delivery is `sent`, not `failed`.
- **Retention and erasure.** The pause note is blanked with the rest of the rent record's text. `rent_reminders` holds
  no person, text or amount. Erased people get nothing.
- **Downgrade:** rolling back migration `0020` deletes the settings, the pauses, the record of reminders sent, every
  rent notification and the rent email preferences. Do not roll back after real use without a database snapshot;
  turning reminders off is the safe switch.
- **Live check:** after the first deploy that includes this release, follow "Trying rent reminders locally" in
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
  holds it), an optional reference, protection date, an optional "Deposit information given on" date
  (`information_given_on`: when the tenant was given the deposit information; it cannot be in the future or before the
  deposit was received) and note. Recorded and changed by `rent.manage` on an active or
  ended tenancy; seen by everyone who can see the tenancy, the note included. "Not recorded as protected" shows to the
  managing side only; tenants and landlords read "Protected on: Not recorded". There is no deadline or compliance
  check. A deposit is a record only: it does not change the rent balance. Saves are last-save-wins and audited as
  `rent.deposit` with the changed field names (the information date included, by name only), the amount, who holds it
  and whether it is protected (never the reference or the note).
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
- **Known limits:** deposit returns are recorded in section 21 (sub-project 9), with no dispute workflow; certificates
  cannot be removed; a landlord no longer linked
  to a property loses it from their statements (links have no history); statements are not emailed or saved; exports
  are CSV only.
- **Live check:** after the first deploy that includes this release, follow "Trying deposits, statements and exports
  locally" in `docs/runbooks/local-dev.md` on `https://dev.<domain>`.

## 21. Renewals and move-out (sub-project 9)

What changes: migration `0023` adds a renewal link and an archive flag to `tenancies` (with the end reason `renewed`),
a carried-over marker to `tenancy_deposits`, and five tables with row-level security and no `DELETE` for the runtime
role: `renewal_settings`, `renewal_reminders`, `tenancy_notices`, `move_outs` and `deposit_deductions`. An insert guard
refuses new rent entries, deposits, notices, move-out records and deductions for an archived tenancy. Permissions 47
`move_out.view` (admins, staff, workspace owners, landlords, tenants), 48 `move_out.manage` (admins, staff, workspace
owners) and 49 `move_out.give_address` (tenants) are added. The notification category `tenancy` gets its own email
switch ("Tenancy renewals and move-out"). Three settings with defaults: `PP_MOVE_OUT_ARCHIVE_DAYS` (180),
`PP_MOVE_OUT_FORWARDING_DAYS` (365) and `PP_MOVE_OUT_RETENTION_YEARS` (6); no infrastructure change. The app records
what happened; it never takes, holds or sends money, supplies or checks agreements, or says whether a notice or a
deduction meets any requirement.

- **Renewals:** **Start a renewal** in the **Renewal** card of an active tenancy creates a new draft tenancy linked to
  it, with the same tenants who have accounts and the same notice period. It needs its own uploaded agreement and is
  activated as usual. Activation ends the old tenancy the day before the new start with the reason "Renewed"
  (scheduled if that day is in the future) and copies the deposit record (not its files) to the new tenancy. The old
  tenancy's last day cannot then be changed or cancelled from its page, and no notice can be recorded on it.
- **Renewal state:** the card reads "No decision recorded", "Renewal in progress", "Ending on {date}", "Renewed" or
  "Continuing after the fixed term", worked out from the records; nothing is stored.
- **Reminders:** the daily job sends one reminder per fixed end date, by default 60 days before (14 to 180, set in the
  **Renewal reminders** card on the Tenancies page, on by default), to the managing side, the landlords (agency
  workspaces) and the tenants. None once a renewal is started or a last day is recorded, and none after the end date.
- **Notices:** **Record notice** in the **Move-out** card sets the tenancy's end date through the normal scheduled end
  (today or earlier ends it now); **Withdraw notice** removes that end while the tenancy is active. Tenants and, in
  agency workspaces, landlords are notified.
- **Move-out:** once a last day exists, the managing side records the move-out date, keys, final meter readings, a
  note, the tenant's response to the deposit return and the date the balance was returned (**Edit move-out details**);
  tenants give a forwarding address on My tenancy, which landlords never see. The latest check-out inspection is
  linked, with a warning when its report has not been shared with the tenants. Tenants keep access to an ended
  tenancy until it is archived (before this release, ending removed their access at once); My tenancy and Payments
  list ended tenancies that are not archived.
- **Deposit return:** a **Deposit return** card beside the Move-out card. Deductions (cleaning, damage, rent, missing
  items, other) are recorded and reversed like statement deductions, capped at the deposit amount and locked once a
  return date is recorded. A rent deduction never changes the rent balance. A deposit carried over to a renewal reads
  "Carried over to the renewal." on the old tenancy.
- **Archive:** **Archive tenancy** on an ended tenancy, or the daily job 180 days after the last day, makes it
  read-only ("Archived on {date}. This tenancy is read-only.") and removes the tenant role from tenants with no other
  current tenancy. It cannot be undone. The Tenancies list has a **Show** filter (Current, Archived, All).
- **Daily job:** two families after `rent-reminders`: `move-out` (archive, forwarding addresses blanked 365 days after
  the last day, notes and deduction text blanked 6 years after the end) and `renewal-reminders` (emails after each
  workspace commits). The JSON output gains `tenancies_archived`, `forwarding_addresses_blanked`, `move_outs_purged`,
  `renewal_reminders_sent` and `renewal_reminder_emails_failed`.
- **Audit:** `tenancy.renewal_start`, `tenancy.renewed`, `tenancy.archive`, `move_out.notice`,
  `move_out.notice_withdraw`, `move_out.save` (field names only), `move_out.forwarding`, `move_out.deduction`,
  `move_out.deduction_reverse`, `move_out.purge`, `renewal.settings`, `renewal.reminders`. None holds a note, an
  address or a description.
- **Erasure:** erasing a tenant blanks the forwarding address of every move-out record of their tenancies.
- **Downgrade:** rolling back migration `0023` drops every notice, move-out record, deposit deduction, renewal setting
  and reminder, deletes every tenancy notification and email preference, drops the archive flags, the renewal links
  and the carried-over marker (copied deposit records stay on the renewals) and turns "Renewed" end reasons into
  "Other". Memberships removed by archiving are not restored. Do not roll back after real use without a database
  snapshot.
- **Known limits:** no e-signature, no payments, no deposit dispute workflow; a renewal copies tenants who have
  accounts only; one live notice per tenancy and withdrawn notices are not shown; an archived tenancy cannot be
  unarchived; reminders are not sent for periodic tenancies; renewals awaiting attention are not yet listed on Home.
- **Live check:** after the first deploy that includes this release, follow "Trying renewals and move-out locally" in
  `docs/runbooks/local-dev.md` on `https://dev.<domain>`.

Sub-project 12 is in section 22.

## 22. Agency onboarding, People and the operator console (sub-project 12)

### 22.1 What the release adds

Migration `0024` adds to `agencies` a status (`active`, `suspended`), an advertising status (`waiting`, `approved`,
`refused`), the note that goes with each, the contact and office fields, the details an agency states about itself
(redress scheme, client money protection, fees link), the accepted terms version, time and person, who created it and
when "Get started" was hidden. Existing workspaces are set to `active` and `approved`. It adds `users.last_login_at`;
on `memberships` the columns `invite_sent_at`, `status_changed_at`, `accepted_at`, `invite_full_name` and
`invite_email`; `platform_operators.granted_by_user_id`; the table `operator_actions` (the runtime role cannot read it
directly) and the table `marketplace_advertisers`, kept by a trigger, which every public read checks. Permissions 50
`people.manage` (admins, staff, workspace owners) and 51 to 55 for the operator (`platform.workspaces.view`,
`platform.workspaces.manage`, `platform.operators.manage`, `platform.activity.view`, `platform.accounts.lookup`) are
added, and `workspace.manage` is also given to agency admins. There are seven settings, all with defaults (22.6), and
ten new emails (22.5). Two public pages, `/for-letting-agents` and `/terms`, and the site's static files under
`/site-assets/` are routed to the public site: one more load balancer rule (three in all) and three more CloudFront
behaviours (seven in all). The platform records what an agency states about itself and shows it as stated; it does
not check it.

### 22.2 How an agency gets started

Nobody runs a command. There are two ways.

**The agency signs itself up.**

1. The person opens `/for-letting-agents` on the public site and chooses **Create your agency account**. Or they sign
   in to the app with an account that has no access yet and choose **Set up a letting agency**.
2. They fill in **Set up your letting agency**: the agency's name, the name shown on listings, a contact email, a
   contact phone and the office postcode. The scheme details and the fees link can wait.
3. They tick **I agree to the terms of use** and choose **Create agency**.
4. They are the agency's admin at once. They can invite the team, add landlords and properties and create tenancies.
   The dashboard says "Waiting for review" and a **Get started** card lists six steps.
5. Publishing a listing is refused ("Your agency is waiting for review before it can advertise. Your listing is saved
   as a draft.") until an operator approves the agency (22.4). The agency's admins are emailed when that happens.

**An operator creates it for someone.** In the console open **Agencies** and choose **Create an agency**. Give the
two names, the admin's name and email and a reason. The admin is sent an invite. The agency starts waiting to
advertise, like any other, so approve it as a second step.

Rules worth knowing when somebody asks for help:

- One account can set up at most three agencies: "You have already set up 3 agencies with this account. Contact
  support if you need another."
- Sign-ups are limited to 5 a minute from one IP address (`PP_RATE_LIMIT_AGENCY_CREATE_PER_MINUTE`).
- A name uses the letters A to Z, numbers, spaces and `& ' . , ( ) / + -` only. It cannot be a web address and cannot
  include the platform's name.
- A landlord's own workspace follows the same rule for advertising: under the name `Private landlord` it can advertise
  at once, and under any other name it waits for an operator.
- Changing the name shown on listings after approval sends the workspace back to waiting, and its listings leave the
  public site until an operator approves the new name. The app asks the person to confirm first.

### 22.3 The first operator

1. The person signs in to the app once (or signs up). They see the welcome screen.
2. Run `grant-operator` for their address as in 12.3. This is the only time the command is needed.
3. They reload the page and land on **Overview** in the operator console.
4. For every later operator, open **Operators** and choose **Add an operator**. Type the exact email of someone who
   has signed in before and a reason, and choose **Add operator**. The new operator is emailed.
5. To take the role away, choose **Remove** on the person's row, type a reason and choose **Remove operator**. They
   lose the console at once and are emailed.

You cannot remove yourself ("You cannot remove yourself."). The last operator cannot be removed, in the console ("The
last operator cannot be removed.") or by command. To replace the only operator, add the new one first. Keep at least
two operators, so that one can always remove the other.

### 22.4 The operator console day to day

The console is at `/operator`. An operator who belongs to no workspace lands on it after signing in. An operator who
also belongs to a workspace opens **Profile** and, under **Platform**, chooses **Operator console**; **Back to the
app** returns. To everyone else the address answers "Page not found". An operator's session ends after 30 minutes
without activity. On a phone the menu is behind one **Menu** button.

**Every working day, look at the two queues.** Open **Overview**. Under **Waiting for an operator** there are two
numbers:

- **Waiting to advertise**: workspaces that cannot publish until you decide.
- **Listings with open reports**: listings a visitor reported (12.4).

Nothing emails an operator when a queue grows, so somebody has to look.

**To decide on a workspace that is waiting:**

1. On **Overview** choose **Waiting to advertise**. The list is oldest first.
2. Open the workspace.
3. Read **Details**. The name shown on listings is what the public will see. If the page warns that other workspaces
   use this name on listings, find out why before you go on.
4. Read **As stated by the agent**: the redress scheme, the client money protection and the fees link the agency
   typed. The platform has not checked them, and approving does not check them either.
5. To let it advertise, choose **Approve advertising**, type a reason and choose **Approve**.
6. To turn it down, choose **Refuse**, type the reason and choose **Refuse**. The agency's admins read this reason on
   their dashboard, so write what they should change and put no personal details in it.

Every decision needs a reason of 10 to 500 characters. After each one a message says how many emails were sent.

| You choose | On | What happens |
|---|---|---|
| **Approve advertising** | A workspace that is waiting or refused | It can publish listings. Its admins are emailed. |
| **Refuse** | A workspace that is waiting | It still cannot publish. Its admins read your reason and can choose **Ask for another review**, which puts it back in the queue. |
| **Withdraw approval** | A workspace that can advertise | Its listings leave the public site within a minute. Its admins read your reason. Everything else in the workspace works as before. |
| **Suspend** | A workspace that is active | Its people can sign in and read, but every change is refused ("This workspace is suspended. You can read your records but cannot change anything."). Its listings leave the public site and its reminder emails stop. Its admins read your reason. |
| **Reinstate** | A workspace that is suspended | Everything **Suspend** stopped starts again. |
| **Invite an admin** | An agency, under **People who run it** | For an agency whose admin has gone. The person is invited as an admin; a member of staff becomes an admin at once. The agency's other admins are told by email. |
| **Create an agency** | **Agencies** | See 22.2. |

**Refuse or Suspend?** **Refuse** is a decision about the name a workspace wants to show on its listings, not about
the people behind it. The listings stay off the public site until an operator approves; the workspace can ask for
another review, or change the name, which puts it back in the queue. A landlord's own workspace has one more way out:
when a business-style name is refused, the landlord can change it back to `Private landlord`, which needs no review,
and advertise at once. That is as designed, and it is why `Private landlord` itself cannot be refused. To stop a
workspace from using the platform, use **Suspend**: its listings leave the public site and every change is refused,
whatever name it uses, until you choose **Reinstate**. Suspend acts on one workspace, not on a person's account. Its
people can still sign in and read their records, they keep any other workspace they belong to, and the same person
can still set up an agency (up to three for one account), which then waits in your queue like any other. Nothing in
the console blocks an account, so read **People who run it** before you approve a new agency.

**The other pages:**

- **Agencies** lists every workspace, with the tabs **All**, **Waiting to advertise** and **Suspended**, a search by
  name or by an admin's exact email, and a **Kind** filter. A workspace's page shows what it stated, who runs it,
  counts, its public listings and the history of operator decisions. It never shows the workspace's records.
- **Accounts** is for when somebody says they cannot get in. Type their exact email and choose **Look up**. You see
  whether an account exists, when it last signed in and which workspaces it belongs to, with the state of each. Where
  an invite is waiting, **Resend invite** sends it again. Every lookup is recorded, and lookups are limited to 10 a
  minute from one IP address (`PP_RATE_LIMIT_ACCOUNT_LOOKUP_PER_MINUTE`).
- **Activity** lists what operators did, newest first. Filter it by **Action** or **Operator**.
- **Operators** lists who can use the console (22.3).
- **Reports** and **Listings** are unchanged (section 12).

**When the console says no:**

| Message | What to do |
|---|---|
| "This workspace advertises as Private landlord, which needs no review, so there is nothing to refuse. Suspend the workspace if it must stop advertising." | A landlord's own workspace under the name `Private landlord` is never reviewed, so a refusal would not hold. Suspend it instead. |
| "A platform operator cannot be made an admin of an agency from the console. The agency's own admin can invite them." | You cannot put yourself or another operator into an agency. |
| "This workspace is suspended, so nobody can be invited into it. Reinstate it first." | Reinstate it, invite the admin, and suspend it again if you must. |
| "An invite was sent to this person in the last 10 minutes." | Wait ten minutes before you send it again. |
| "The name shown on listings changed while you were reading. Reload and look again." | The agency renamed itself after you opened the page. Reload, read the new name, then decide. |
| "No account uses this email. The person must sign in once first." | An operator can be added only from an account that has signed in. |

**What an operator cannot do:** open a workspace's properties, tenancies, rent, messages or documents; sign in as
someone else; change a role inside a workspace, other than adding an admin; change a workspace's name or details;
make an operator an agency's admin; delete a workspace.

### 22.5 People and invites: support notes

- **People** (`/people`) replaces the Team page. It has the tabs **Team**, **Landlords** and **Tenants**. Tenants are
  not invited from here: they are invited when their tenancy is made active.
- **Two kinds of invite email.** A person who has signed in before gets the platform's own email ("You have been
  invited to a workspace on Property Platform"), which names nobody and links to `/join`. A person who never has gets
  the sign-in service's email with a temporary password. Both last `PP_INVITE_VALID_DAYS` days (7).
- **Accepting.** A person's very first sign-in accepts their invite for them, when exactly one is waiting. Everyone
  else sees a card **You have been invited** (on the dashboard, on **Profile**, on the welcome screen and at `/join`)
  and chooses **Accept** on the invite they want. An invite into a suspended workspace waits until the workspace is
  reinstated.
- **Until a person accepts**, the workspace sees only the name and email it typed, never the account's own name or
  phone, and cannot erase that person. It can remove the row.
- **Limits.** The same person cannot be sent an invite twice within `PP_INVITE_RESEND_GAP_MINUTES` (10): "An invite
  was sent to this person in the last 10 minutes." A workspace can invite or add `PP_INVITE_DAILY_CAP` (200) people
  in 24 hours: "Your workspace has invited or added the most people allowed in one day. Try again tomorrow." Invites
  are also limited to 20 a minute from one IP address.
- **A landlord without access.** Unticking **Send the invite now** adds a landlord to the records with no email and no
  sign-in account. **Send invite** on their row invites them later.
- **Roles.** An admin can **Make admin**, **Make staff**, **Remove access** and **Restore access**. An agency must keep
  one active admin ("An agency must keep at least one active admin."). If the only admin has gone, an operator uses
  **Invite an admin** (22.4).
- **Removed people** are left out of the list until **State** is set to **Access removed**.
- **Leaving.** A team member leaves from **Profile**, **Your workspaces**, **Leave**.
- **Erasing.** A workspace can erase only a person who accepted there, and never a platform operator.
- **Emails this release sends**, by the type the logs show: `agency.welcome`, `access.invite`,
  `advertising.approved`, `advertising.refused`, `workspace.suspended`, `workspace.reinstated`,
  `workspace.admin_invited`, `workspace.made_admin`, `operator.granted` and `operator.revoked`. None holds a person's
  name, a workspace's name or a reason. They are sent through SES (14.1, step 2): while the account is in the SES
  sandbox only verified addresses receive them, and the message after an operator's decision then counts the others
  as "could not be sent".
- **Audit actions:** `operator.workspace_create`, `operator.advertising_approve`, `operator.advertising_refuse`,
  `operator.workspace_suspend`, `operator.workspace_reinstate`, `operator.admin_invite`, `operator.grant`,
  `operator.revoke`, `operator.account_lookup` and `operator.invite_resend`, all with no agency and ids only. The
  reason an operator typed is kept in `operator_actions`, which only operators read. The looked-up email is never
  stored.

### 22.6 Deploying it

The release arrives through `Deploy dev` like any other. Four things need care.

1. **Run the migration in a quiet window.** `0024` alters `agencies`, `memberships`, `audit_log` and `users`,
   rewrites every membership row and scans the audit log, all in one transaction. The app waits while it runs.
2. **Migration `0024` was changed in place while it was built**, always under the same number. A database that ran
   an earlier copy looks up to date and is not: the app fails on missing columns and functions, and nothing notices
   by itself. The deployed dev database is safe as long as this release reaches it only through `Deploy dev` from
   `main`, because no earlier copy was ever merged. A local database made from the branch while it was being built is
   not: make it new (`docker compose down -v`, then `docker compose up --build`). Going down to `0023` and up again
   also works when the down step succeeds, but today's down step drops things the earliest copies never made. On
   such a database it stops with "does not exist" and changes nothing (each migration is one transaction).
3. **The settings.** All seven have defaults in the backend (`backend/app/core/config.py`). The infrastructure sets
   three of them on every task that runs the backend (the API, the migrate task and the jobs task), in `common_env`
   in `infra/pp_infra/app_service.py`. It does not set the other four, so the backend's defaults apply to them.

   | Setting | Default | Set by the infrastructure | What it does |
   |---|---|---|---|
   | `PP_SUPPORT_EMAIL` | empty | Only when the repository variable `PP_SUPPORT_EMAIL` holds an address. Left out while it is empty. | The address shown where the app says "Contact support". While empty the app shows the words without an address. |
   | `PP_TERMS_VERSION` | `2026-12-draft` | Always: the repository variable `PP_TERMS_VERSION` when it is set, else `DEFAULT_TERMS_VERSION` in `infra/pp_infra/config.py`. | The terms version recorded when an agency signs up. It must equal the version the page `/terms` shows (22.7, check 1). |
   | `PP_INVITE_VALID_DAYS` | 7 (1 to 30) | Always, from `INVITE_VALID_DAYS` in `infra/pp_infra/auth.py`. There is no variable for it. | How long an invite lasts, and the number of days the invite email states. The same constant sets the sign-in pool's temporary password life, so the two cannot differ (22.7, check 4). |
   | `PP_INVITE_DAILY_CAP` | 200 | No | The people one workspace may invite or add in 24 hours. |
   | `PP_INVITE_RESEND_GAP_MINUTES` | 10 (0 to 1440) | No | The wait before the same person can be sent an invite again. |
   | `PP_RATE_LIMIT_AGENCY_CREATE_PER_MINUTE` | 5 | No | Agency sign-ups a minute from one IP address. |
   | `PP_RATE_LIMIT_ACCOUNT_LOOKUP_PER_MINUTE` | 10 | No | Operator account lookups a minute from one IP address. |

   **To set the support address**, the owner types it in GitHub, not in AWS: open the repository's Settings, Secrets
   and variables, Actions, Variables, choose **New repository variable**, give it the name `PP_SUPPORT_EMAIL` and the
   address as its value. The value is one plain address, for example `help@example.com`: no name in front, no
   `mailto:` and no second address. Then run `Deploy dev` (Actions, **Deploy dev**, **Run workflow** on `main`, or
   merge any pull request). The workflow hands the variable to `cdk deploy`, `PpApp-dev` gets new task definitions and
   the API restarts with the address. To take the address away, delete the variable and deploy again.

   - A value that is not one plain address stops the run at the step **CDK deploy** with "PP_SUPPORT_EMAIL must be one
     email address", before CDK changes anything. Correct the variable and run `Deploy dev` again.
   - `PP_TERMS_VERSION` is read the same way, but leave it unset: the default is held to the version the page shows
     by tests, and a variable is not (22.7, check 1).
   - Before a deploy by hand from your own machine, export the same values with the section 1 variables (for example
     `export PP_SUPPORT_EMAIL=help@example.com`). A hand deploy without it removes the address until the next
     `Deploy dev`.

   To change one of the four settings the infrastructure does not set, add a line to `common_env` in
   `infra/pp_infra/app_service.py` (for example `"PP_INVITE_DAILY_CAP": "500",`), merge it and let `Deploy dev` deploy
   `PpApp-dev`. A value typed into the ECS console is lost at the next deploy.
4. **The new paths.** The load balancer and CloudFront send `/for-letting-agents`, `/terms` and `/site-assets/*` to
   the public site (`SITE_PATHS` in `infra/pp_infra/app_service.py`). Both `PpApp-dev` and `PpWeb-dev` must be
   deployed, which `Deploy dev` does. If one is missing, those addresses show the app instead and the public pages
   arrive with no styling.

### 22.7 Release checks

Do these before people outside the team use it.

1. **Real terms text.** The page `/terms` ships a short draft. While its version has the word `draft` in it, the
   page says it is a draft, asks search engines not to index it and is left out of the sitemap. When the owner
   supplies the final text, in one commit: replace the `TERMS` text in `public-site/src/content/terms.ts`; give
   `TERMS_VERSION` in that file a name without the word `draft` (for example `2027-01`); change the default of
   `terms_version` in `backend/app/core/config.py` and `DEFAULT_TERMS_VERSION` in `infra/pp_infra/config.py` to the
   same value; and update the site test that expects the draft (`public-site/tests/pages.test.ts`, "the terms shipped
   with this build are a draft"). `backend/tests/unit/test_terms_version.py` and
   `infra/tests/test_backend_settings.py` fail while the three values differ. The notice, the request not to index
   and the gap in the sitemap all end by themselves. Do not set the repository variable `PP_TERMS_VERSION` (22.6,
   item 3): it replaces the default in AWS and no test compares it with the page. Agencies that signed up earlier
   accepted the draft version, which stays on their row; nothing asks them to accept the new one.
2. **Real support address.** Set the repository variable `PP_SUPPORT_EMAIL` to the address the owner chooses and run
   `Deploy dev` (22.6, item 3). Until then a suspended agency is told "Contact support." with no way to do it.
3. **Replace the placeholder photographs.** Three photographs of the public site are placeholders (23.4).
4. **Invite days.** `PP_INVITE_VALID_DAYS` and the sign-in pool's temporary password life are both set from
   `INVITE_VALID_DAYS` in `infra/pp_infra/auth.py` (7), so they cannot differ in AWS. To change the number, change
   that constant and the default of `invite_valid_days` in `backend/app/core/config.py` in one commit:
   `infra/tests/test_backend_settings.py` fails while the two differ, and `infra/tests/test_auth.py` names the 7.
   The invite form in the app says "7 days" whatever the setting is.
5. **Existing workspaces.** After the migration, **Agencies** shows every workspace that existed before as "Can
   advertise", although no operator looked at it. The public site tells visitors that every letting agent is reviewed
   before its first advert goes live. Open each one, read it as in 22.4, and choose **Withdraw approval** or
   **Suspend** for any that should not advertise.
6. **Operators.** **Operators** lists at least two people. If it lists none, grant the first by command (22.3).
7. **Email.** The SES account has production access (14.1, step 2). Without it the ten emails of 22.5 reach verified
   addresses only.
8. **Somebody owns the queues.** One named person opens **Overview** every working day (22.4).

### 22.8 Rolling back

1. Take a database snapshot.
2. Deploy the previous images.
3. Run the migration down to `0023`: the command of 12.3 with `COMMAND='["alembic","downgrade","0023"]'`. This has
   not yet been tried on dev.

The down step drops the new columns, tables, functions and permissions. Agencies made by sign-up stay as ordinary
agencies. Lost for good: who accepted which terms, every advertising decision and its reason, every suspension, the
operator history, invite dates and the names typed for people who have not accepted. Every workspace can advertise
again, and a suspended one works again. Do not roll back after real use without the snapshot.

### 22.9 Known limits

- The platform checks nothing an agency states: not Companies House, not the redress scheme, not the client money
  protection scheme. Stated details can change after approval without a new look.
- An agency cannot be closed or deleted, and a portfolio cannot be moved between agencies.
- An operator cannot change a workspace's name or details and has nowhere to keep notes.
- A new name on listings takes the listings off the site until it is approved; the old name is not kept live.
- An invite cannot be declined, only left to run out. An account's email cannot be changed.
- An agency made by an operator has no terms acceptance on record ("Terms: Not recorded" on its page).
- The operator's own invites keep a fixed 10 minute gap, whatever `PP_INVITE_RESEND_GAP_MINUTES` is.
- A name saved before this release that breaks the new name rule stays until the settings form is next saved with
  it. A look-alike made with digits ("Pr0perty Platform") passes the rule.
- A hidden listing's pages go at once, but a photo address somebody already holds keeps working until the listing is
  unpublished.
- People and the operator's list are searched by exact email in the address. The app keeps that out of its traces,
  but an access log at the edge still records it.
- No import of landlords and properties from a spreadsheet (12b).
- The foundation end-to-end suite was rewritten for People, but has not been run against a deployed environment yet
  (section 8).

**Live check:** after the first deploy that includes this release, follow "Trying agency sign-up, People and the
operator console locally" in `docs/runbooks/local-dev.md` on `https://dev.<domain>`. There the emails are real, the
**terms of use** link opens the real page, and the first operator is granted as in 12.3.

## 23. The redesigned public site

The public site (section 12) was redesigned alongside sub-project 12. It is the same service, `pp-dev-public-site`,
and needs nothing new in AWS beyond the paths of 22.6. It still has no database access and sets no cookie.

### 23.1 What changed for a visitor

- **A home page.** `/to-rent` with no search is now a home page: a search box with **Search homes**, then
  **Homes to rent by area**, **Newest homes**, **How renting works here**, **Why renting here is safer** and a pointer
  for agents and landlords.
- **Results.** A search lists the homes beside a **Filters** panel (place or near a postcode, rent, bedrooms, property
  type, furnishing, available by) with **Sort by** above them. The filters in use are shown and each can be taken
  off. When nothing matches, the page suggests what to try next.
- **A home's page.** The block **Who is letting this home** says whether the advertiser is a letting agent or a
  private landlord. For an agent it shows what the agent states (redress scheme, client money protection, fees),
  marked "As stated by the agent." For a private landlord it says only that the advertiser says they are the
  landlord. The page also has **Request a viewing**, **Apply for this home**, **Before you pay anything**,
  **Report this listing** and more homes in the same town.
- **Two new pages.** `/for-letting-agents` ("For letting agents and landlords", with the button
  **Create your agency account**) and `/terms` (**Terms of use**).
- **The top of every page** has **Homes to rent**, **For agents and landlords** and **Sign in**.
- Every page loads one stylesheet, one small script and the site's own fonts. The pages work without the script.

### 23.2 How the home page and the results share `/to-rent`

One address serves both.

- `/to-rent` with nothing after it is the home page.
- `/to-rent` with any of the search form's own fields in the address, even an empty one, is the results page. Examples:
  `/to-rent?location=leeds`, `/to-rent?location=` and `/to-rent?sort=newest`.
- **Homes to rent** at the top of every page goes to `/to-rent?sort=newest`, which lists every home.
- Anything else in the address, such as a tracking tag, is ignored: the visitor gets the home page.
- `/to-rent/<town>` and `/to-rent/<town>/<district>` are the area pages, as before.

For search engines, the home page and the area pages can be indexed. Results on `/to-rent`, and an area page with
filters, are marked `noindex` and name no canonical page. The terms are treated the same way while they are a draft
(22.7, check 1).

### 23.3 How static files are versioned and cached

- The files are in `public-site/public/site-assets/`: `site.css`, `site.js`, `fonts/` and `img/`. The `Dockerfile`
  copies them into the image.
- Pages link each one as `/site-assets/<version>/<file>`, for example `/site-assets/v3fa9c01b2d/site.css`. The
  version is `v` and ten characters worked out at build time from the name and content of every file in the folder
  (`public-site/src/lib/assets.ts`). Change any file and every address changes with the next build. Nobody sets the
  version by hand.
- A file asked for under the build's own version is sent with `Cache-Control: public, max-age=31536000, immutable`: a
  browser keeps it for a year and does not ask again. That is safe because a changed file gets a new address.
- A file asked for under any other version is still served, without that header, so it is not kept. This covers a
  page opened just before a deploy, and the minutes of a deploy when old and new tasks answer side by side.
- Pages are kept for 60 seconds (`Cache-Control: public, max-age=60`). CloudFront keeps nothing from the site for
  longer than 60 seconds, static files included; the one year is the browser's.
- So within about a minute of a deploy every page links the new files. There is nothing to invalidate.

### 23.4 The placeholder photographs

`public-site/SITE-IMAGES.md` lists the only photographs kept in the repository and where each is shown: one on the
home page ("How renting works here") and two on the page for agents. All three are placeholders taken from the design
mockup, from Unsplash, with no photographer recorded. Replace each with an owned or licensed image before launch:

1. Save the new image as WebP in two sizes: 1600 pixels on the long edge as `<name>-large.webp` and 800 pixels as
   `<name>-thumb.webp`.
2. Put both files in `public-site/public/site-assets/img/`.
3. Change the name where the image is used, in `public-site/src/views/home.ts` or `public-site/src/views/agents.ts`.
4. Update the table in `SITE-IMAGES.md` with the new source and licence.

The version in the files' addresses changes by itself. The photograph at the top of the home page is not one of
these: it is the photo of the newest listing that has one, and the page has a plain layout for when there is none.

### 23.5 What to check after a release

`Deploy dev` already checks `/robots.txt` and `/to-rent`. From a laptop, once it has finished:

```bash
SITE="https://dev.$PP_DOMAIN_NAME"
for path in /to-rent "/to-rent?sort=newest" /for-letting-agents /terms /sitemap.xml /robots.txt; do
  printf '%s %s\n' "$(curl -s -o /dev/null --max-time 10 -w '%{http_code}' "$SITE$path")" "$path"   # 200 each
done
CSS="$(curl -s --max-time 10 "$SITE/to-rent" | grep -o '/site-assets/v[0-9a-f]\{10\}/site\.css' | head -1)"
echo "$CSS"   # /site-assets/v<ten characters>/site.css
curl -s -o /dev/null -D - --max-time 10 "$SITE$CSS" | grep -i '^cache-control'       # public, max-age=31536000, immutable
curl -s -o /dev/null -D - --max-time 10 "$SITE/to-rent" | grep -i '^cache-control\|^set-cookie'   # public, max-age=60 only
```

Then in a browser:

1. Open `/to-rent`. The page is styled. If it is plain text with no layout, `/site-assets/*` is not reaching the site:
   check that `PpApp-dev` and `PpWeb-dev` were both deployed (22.6, item 4).
2. Search for a town that has a home. The address gains `?location=` and the page lists homes.
3. Choose **Homes to rent** at the top. Every home is listed, newest first.
4. Open a home. **Who is letting this home** names the advertiser and, for an agent, shows what it states.
5. Open `/for-letting-agents` and choose **Create your agency account**. You arrive at the app's sign-in page.
6. Open `/terms`. The version line shows the same value as `PP_TERMS_VERSION`. While the text is the draft, the page
   says so and `/sitemap.xml` does not list it.
7. Narrow the window to the width of a phone. **Filters** opens the panel and nothing scrolls sideways.

Known limits: a home's page makes one more API call than before, for the other homes in its town; it waits 1.5
seconds at most and is shown without them if they have not arrived. What the pages say about review ("We reviewed
this agent once, before their first advert went live") is only true if an operator really looks at each agency (22.7,
checks 5 and 8).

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
