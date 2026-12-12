# Local development

1. Install: Docker, `uv`, Node 20.
2. Create a **local-dev Cognito user pool** once (Plan 3 Task I4 deploys one with
   `npx cdk deploy PpLocalDevAuth` from `infra/`; its outputs give the pool id, client id and domain).
   Its callback URL is `http://localhost:5173/api/v1/auth/callback`.
3. `cp backend/.env.example backend/.env` and fill in the three Cognito values.
4. `docker compose up --build` - Postgres, Redis, migrations, API on :8000.
5. Seed yourself as the first admin:
   `docker compose run --rm migrate python -m app.cli seed-agency --name "Demo Agency" --admin-email you@example.com --admin-name "Your Name"`
   (needs AWS credentials for the local-dev account in your shell; Cognito emails a temporary password).
6. Frontend: `cd frontend && npm ci && npm run dev` (Vite on :5173 proxies `/api` to :8000).
7. Open http://localhost:5173 and log in.
