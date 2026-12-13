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

## Using the dev Cognito pool and S3 bucket from your laptop

Optional. The normal local stack (Postgres, Redis, migrations, API from `docker-compose.yml`) runs as usual, but the API
uses the dev environment's **Cognito user pool** (through the `LocalClient` app client) and its **media S3 bucket** instead
of moto. Everything stays in eu-west-2. The **database stays local**: the dev RDS database remains private and is never
reachable from your laptop, and migrations reach dev only through the deploy pipeline (`Deploy dev`), never from here.
Sessions are throwaway (local Redis).

1. Make sure `PpAuth-dev` and `PpData-dev` are deployed with `LocalClient` and the local CORS origin (operator only; agents
   and CI do not run this): `npx cdk deploy PpData-dev PpAuth-dev --require-approval broadening` from `infra/`. The
   origin defaults to `http://localhost:5173`; to use another port set `PP_LOCAL_APP_ORIGIN` (must be
   `http://localhost:<port>` or `http://127.0.0.1:<port>`, dev only) before deploying. Note the outputs
   `PpAuth-dev.UserPoolId`, `PpAuth-dev.LocalClientId`, `PpAuth-dev.DomainUrl` and `PpData-dev.MediaBucketName`.
2. `cp backend/.env.dev-aws.example backend/.env.dev-aws` (git-ignored) and fill in the placeholders: the Cognito pool
   id, `LocalClientId` (not `ClientId`), the domain, the bucket name and the dev CloudFront media URL
   `https://dev.<domain>/media`. Leave `PP_S3_ENDPOINT_URL` empty so the API uses real S3 and never creates a bucket.
   Keep `PP_ENV=local` (in `backend/.env`) so the cookie works over http.
3. Export short-lived credentials into the shell that runs Docker (compose forwards them; `~/.aws` is not mounted):
   ```bash
   eval "$(aws configure export-credentials --profile pp-personal --format env)"; export AWS_REGION=eu-west-2
   ```
4. Start the stack with the override (Docker Compose 2.24 or newer):
   `docker compose -f docker-compose.yml -f docker-compose.dev-aws.yml up --build`
   The override drops the moto settings from `api`, loads `backend/.env.dev-aws` after `backend/.env`, and forwards the AWS
   credentials. The moto container is not started and no `/etc/hosts` entry for it is needed.
5. `cd frontend && npm ci && npm run dev` and open http://localhost:5173. Sign in through the dev pool. Users you create
   there are real dev-pool users; photos you upload go to the real dev bucket.

Credentials expire; export them again and restart `api` when uploads fail with access errors. Without the second `-f` file
you are back on the fully local setup (local Cognito values in `backend/.env`, moto).
