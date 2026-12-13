# Local development

1. Install: Docker, `uv`, Node 20, AWS CLI v2.
2. Cognito comes from the **dev user pool** (`PpAuth-dev`), which has a second app client, `LocalClient`, whose callback
   is `http://localhost:5173/api/v1/auth/callback`. Its outputs (`UserPoolId`, `LocalClientId`, `DomainUrl`) give the three
   Cognito values. The pool allows self sign-up (applicants create their own accounts). There is no separate local-dev pool
   stack any more.
3. `cp backend/.env.example backend/.env` and fill in the three Cognito values (use `LocalClientId` as the client id).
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
   It needs AWS credentials for the dev account exported as environment variables in
   the same shell (compose forwards `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`,
   `AWS_SESSION_TOKEN`, `AWS_REGION`), for example
   `eval "$(aws configure export-credentials --profile <profile> --format env)"; export AWS_REGION=eu-west-2`.
   Named profiles are not forwarded (`~/.aws` is not mounted). Cognito emails a temporary password.
7. Frontend: `cd frontend && npm ci && npm run dev` (Vite on :5173 proxies `/api` to :8000).
8. Open http://localhost:5173 and log in.

## Trying the apply flow locally

1. As the admin, add a property, open its listing page, create a draft listing, add a photo and publish it.
2. Copy the apply link (`http://localhost:5173/apply/<12 characters>`) and open it in a private window.
3. Choose **Sign in to apply**, then **Sign up** on the Cognito page. Use a real inbox: Cognito
   emails the verification code. You return to the form after signing in.
4. Published photos load from `http://moto:5050/pp-local-media/public/...`; in AWS the same files are served from
   `https://dev.<domain>/media/...` through CloudFront.

## Trying the self-managed flow locally

1. Open http://localhost:5173 in a private window, choose **Log in**, then **Sign up** on the Cognito page with a real
   inbox (Cognito emails the verification code). After signing in you see "No access to any agency".
2. Choose **Manage my own properties**, keep or change the two names, and choose **Create workspace**.
3. Scan the QR code with an authenticator app, enter the 6-digit code, then log in again with the next code.
4. As the owner, add a property: there is no landlord or "who decides" step. Create and publish a listing as in the apply
   flow above; the apply page shows `Private landlord` (or the name you chose) instead of an agency.
5. A user can own one workspace. To try again from scratch, delete the Cognito user in the dev pool and reset the
   database (`docker compose down -v`, then `docker compose up --build`), which also removes every other local record.

Running the retention purge by hand: `docker compose run --rm api python -m app.cli purge-applications`.

## Running the laptop app against dev

This mode runs only the API and Redis on your laptop and uses the dev environment's real resources: the dev Cognito pool
(through `LocalClient`), the dev media S3 bucket and the dev RDS database. Sessions are throwaway (local Redis). Everything
stays in eu-west-2. It never runs migrations: schema changes reach dev only through the deploy pipeline (`Deploy dev`).

**Warning: the dev database becomes reachable from the internet** at the addresses you allow (TCP 5432, TLS required, login
required, but still public). Allow only your own `/32`, and remove it (step 1, then redeploy) when you do not need it. If
your home IP changes, update the value and redeploy, otherwise you are locked out.

1. Find your public IPv4 address, for example `curl -4 https://checkip.amazonaws.com`. Set (operator shell, from `infra/`,
   with the usual variables from [dev-setup.md](dev-setup.md) section 1):
   ```bash
   export PP_DB_ALLOWED_CIDRS="<your-ip>/32"        # comma-separated; each entry must be /24 or narrower
   # optional: export PP_LOCAL_APP_ORIGIN="http://localhost:5173"   # the default
   ```
   `PP_DB_ALLOWED_CIDRS` is only accepted when `PP_ENV=dev`. Unset or empty means no laptop access.
2. Deploy (operator only; agents and CI do not run this): `npx cdk deploy PpData-dev PpAuth-dev --require-approval broadening`.
   The first time, the database stays the same instance (its subnet group is already public in dev) and only the
   security group and the public flag change. Note the outputs `PpData-dev.DbEndpoint` (`host:port`),
   `PpData-dev.MediaBucketName`, `PpAuth-dev.UserPoolId`, `PpAuth-dev.LocalClientId` and `PpAuth-dev.DomainUrl`.
3. `cp backend/.env.dev-aws.example backend/.env.dev-aws` (git-ignored) and fill in the placeholders. The `app_user`
   password is in Secrets Manager secret `pp-dev/db/app-user`: in the AWS console open Secrets Manager, choose that secret,
   then **Retrieve secret value**, and copy the `password` into `PP_DATABASE_URL` (percent-encode special characters).
   Do not fetch it with a script or an agent. Keep `PP_ENV=local` (so the cookie works over http) and leave
   `PP_S3_ENDPOINT_URL` unset so the API talks to real S3 and never creates buckets. The dev CloudFront media URL is
   `https://dev.<domain>/media`.
4. Export short-lived credentials into the shell that runs Docker (compose forwards them; `~/.aws` is not mounted):
   ```bash
   eval "$(aws configure export-credentials --profile pp-personal --format env)"; export AWS_REGION=eu-west-2
   ```
5. `docker compose -f docker-compose.dev-aws.yml up --build` (API on :8000, Redis; no Postgres, no moto, no migrate).
6. `cd frontend && npm ci && npm run dev` and open http://localhost:5173. Sign in through the dev pool.

Credentials expire; export them again and restart the `api` container when uploads start failing with access errors.
The plain local stack (`docker-compose.yml`) is unchanged and does not use any of this.
