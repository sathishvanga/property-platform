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
3. Choose **Sign in to apply**, then **Sign up** on the Cognito page. Use a real inbox: Cognito
   emails the verification code. You return to the form after signing in.
4. Published photos load from `http://moto:5050/pp-local-media/public/...`; in AWS the same files are served from
   `https://dev.<domain>/media/...` through CloudFront.

Running the retention purge by hand: `docker compose run --rm api python -m app.cli purge-applications`.
