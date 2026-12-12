# Local development

1. Install: Docker, `uv`, Node 20.
2. Create a **local-dev Cognito user pool** once (Plan 3 Task I4 deploys one with
   `npx cdk deploy PpLocalDevAuth` from `infra/`; its outputs give the pool id, client id and domain).
   Its callback URL is `http://localhost:5173/api/v1/auth/callback`.
3. `cp backend/.env.example backend/.env` and fill in the three Cognito values.
   `PP_TRUSTED_PROXY_HOPS=0` is correct locally (no proxy in front); it is 2 behind CloudFront + ALB in AWS.
4. `docker compose up --build` - Postgres, Redis, migrations, API on :8000.
5. Seed yourself as the first admin:
   `docker compose run --rm migrate python -m app.cli seed-agency --name "Demo Agency" --admin-email you@example.com --admin-name "Your Name"`
   It needs AWS credentials for the local-dev account exported as environment variables in
   the same shell (compose forwards `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`,
   `AWS_SESSION_TOKEN`, `AWS_REGION`), for example
   `eval "$(aws configure export-credentials --profile <profile> --format env)"; export AWS_REGION=eu-west-2`.
   Named profiles are not forwarded (`~/.aws` is not mounted). Cognito emails a temporary password.
6. Frontend: `cd frontend && npm ci && npm run dev` (Vite on :5173 proxies `/api` to :8000).
7. Open http://localhost:5173 and log in.
