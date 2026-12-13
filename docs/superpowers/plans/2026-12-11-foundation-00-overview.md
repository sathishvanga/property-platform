# Foundation Implementation Plan - Overview

> **Status (2026-12-13):** completed and merged to `main`. Kept as the record of how Foundation was built. Future work follows `docs/superpowers/specs/2026-12-13-product-roadmap-design.md`.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build sub-project 1 (Foundation) of the property platform: sign-in, roles and permissions, agency isolation, app shell, and a dev environment on AWS deployed by GitHub Actions.

**Architecture:** One FastAPI service (modular monolith: `core`, `auth`, `access`) behind CloudFront on the same origin as a static React app. Cognito owns credentials; FastAPI runs the OAuth code+PKCE flow and keeps tokens in Redis-backed server-side sessions. Permissions are read from Postgres on every request; agency isolation is enforced in the app and by Postgres row-level security.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy 2 (async, asyncpg), Alembic, Pydantic v2, Redis, boto3 (Cognito), PyJWT; React 18, Vite, TypeScript, Tailwind, TanStack Query, openapi-fetch; AWS CDK (Python), ECS Fargate, RDS PostgreSQL 16, ElastiCache Redis, CloudFront, S3, Cognito; GitHub Actions.

**Spec:** `docs/superpowers/specs/2026-12-11-foundation-design.md`

## Global Constraints

- AWS region `eu-west-2` (London); CloudFront certificate in `us-east-1`.
- Environment: `dev` only. All infra parameterised by environment name.
- Python 3.12; dependencies managed with `uv`; versions pinned in `backend/pyproject.toml` / `uv.lock`.
- Node 20 LTS; `npm ci`; versions pinned in `frontend/package-lock.json`.
- API prefix `/api/v1`; health at `/api/health/live` and `/api/health/ready`.
- Errors: RFC 7807 problem JSON `{"type","title","status","detail","request_id"}` everywhere.
- Lists: `{"items": [...], "next_cursor": str | null}`, `limit` default 25, max 100.
- Session cookie `__Host-session` (HttpOnly, Secure, SameSite=Lax, Path=/); local HTTP dev uses `session` with Secure off. Idle timeout 8 h (28800 s), absolute 12 h (43200 s).
- CSRF header `X-CSRF-Token` required on POST/PUT/PATCH/DELETE for cookie-authenticated requests.
- MFA (TOTP) required for `agency_admin` and `agency_staff`; optional for `landlord` and `tenant`.
- Code checks permission keys, never role names.
- Agency-owned tables carry `agency_id` and have RLS **enabled and forced**. App connects as `app_user` (no BYPASSRLS, not owner); migrations run as `app_migrator`.
- `statement_timeout` 5 s for `app_user`. DB pool size 5, overflow 5, pre_ping, recycle 1800 s.
- JSON logs to stdout; emails/names never logged in clear.
- No secrets in code, CDK context or GitHub; AWS auth from GitHub via OIDC only.
- Coverage gate 85% lines on `backend/app`. Failing tests block merge; no `|| true`.
- Dev holds synthetic/test data only.
- No company/employer names, code or identifiers anywhere in this repo.

## Before you start

- Work on a feature branch (e.g. `feat/foundation`, or one branch per task when running tasks in parallel worktrees). Direct commits to `main` are blocked in this workspace; `main` changes only by merge.
- Every task ends with a commit step. Agent-written commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- No task runs `cdk deploy` or touches AWS. The only AWS steps are in Plan 3 Task I12, run by the operator.
- Deviation from the spec, on purpose: `docker-compose.yml` runs Postgres, Redis, migrations and the API; the frontend runs on the host with `npm run dev` (Vite proxy), which gives faster reloads than a container.

## Spec clarification adopted by the plan

- RLS on `memberships` also allows a user to see and update **their own** memberships across agencies (`user_id = app.user_id`). Needed so login can find and activate memberships before an agency is selected. All other agency-owned tables use agency-only policies.
- `audit_log` accepts inserts with `agency_id` NULL (e.g. a denied login for a user with no membership); such rows are visible to no agency.

## Plans and order

| Plan | File | Delivers | Depends on |
|---|---|---|---|
| 1 | `2026-12-11-foundation-01-backend.md` | FastAPI service, DB schema + RLS, auth, access, members API, isolation matrix, Docker | - |
| 2 | `2026-12-11-foundation-02-frontend.md` | React shell, design system, auth flow UI, profile and MFA setup, team page | F1-F2 start at once; F3 onwards needs Plan 1 Task B15 (OpenAPI export) |
| 3 | `2026-12-11-foundation-03-infra-delivery.md` | CDK stacks, GitHub Actions CI/CD, Playwright E2E, operator runbook | I1, I2, I4, I8 start at once; I3 onwards needs B17; I9 onwards needs F7 |

### Execution waves

Each task starts as soon as everything on its **Depends on** line is merged. The table shows the earliest wave for each task.

| Wave | Backend | Frontend | Infra and delivery |
|---|---|---|---|
| 1 | B1 | F1 | I1 |
| 2 | B2, B7, B9 | F2 | I2, I4, I8 |
| 3 | B3 | | |
| 4 | B4, B6 | | |
| 5 | B5 | | |
| 6 | B8 | | |
| 7 | B10 | | |
| 8 | B11 | | |
| 9 | B12, B13 | | |
| 10 | B14, B15 | | |
| 11 | B16 | F3 | |
| 12 | B17 | F4 | |
| 13 | | F5 | I3 |
| 14 | | F6 | I5 |
| 15 | | F7 | I6, I7 |
| 16 | | | I9 |
| 17 | | | I10 |
| 18 | | | I11 (runs against dev after the first deploy) |
| 19 | | | I12 (operator runs the runbook; no agent deploys) |

Totals: 17 backend, 7 frontend and 12 infra/delivery tasks (36).

Shared-file note: B-tasks that run in the same wave touch different files, except `backend/app/main.py` and `backend/tests/conftest.py`. When B12/B13 or B14/B15 run in parallel, merge one before starting the other's final commit, or resolve the small conflict in those two files at merge time.

Task ids: `B*` backend, `F*` frontend, `I*` infra/delivery. Each task's **Depends on** line in its plan is authoritative.

## Repository file map

```
property-platform/
├── backend/
│   ├── pyproject.toml, uv.lock, alembic.ini, Dockerfile, .dockerignore
│   ├── app/
│   │   ├── main.py                 create_app(), lifespan
│   │   ├── cli.py                  seed-agency, set-app-user-password, export-openapi
│   │   ├── core/
│   │   │   ├── config.py           Settings, get_settings()
│   │   │   ├── errors.py           ProblemError family + handlers
│   │   │   ├── request_context.py  RequestInfo ContextVar
│   │   │   ├── logging.py          JSON formatter, mask_email
│   │   │   ├── middleware.py       request id + access log middleware
│   │   │   ├── db.py               engine, sessionmaker, get_db
│   │   │   ├── redis.py            redis client factory
│   │   │   ├── ratelimit.py        rate_limit() dependency
│   │   │   ├── pagination.py       Page[T], cursor encode/decode
│   │   │   └── health.py           /api/health/*
│   │   ├── auth/
│   │   │   ├── sessions.py         SessionStore, SessionData
│   │   │   ├── oidc.py             PKCE, authorize URL, token exchange, JWT validation
│   │   │   ├── idp.py              IdentityProvider protocol + Cognito gateway
│   │   │   ├── deps.py             current_auth, get_ctx, require(), Ctx
│   │   │   ├── schemas.py
│   │   │   ├── service.py          login completion, MFA rule
│   │   │   └── router.py           /auth/*
│   │   └── access/
│   │       ├── models.py           SQLAlchemy tables
│   │       ├── repository.py
│   │       ├── schemas.py
│   │       ├── service.py
│   │       └── router.py           /members, /audit
│   ├── migrations/                 env.py, versions/0001..0003
│   └── tests/                      conftest.py, unit/, integration/, isolation/
├── frontend/                       Vite React app (see Plan 2)
├── infra/                          CDK app (see Plan 3)
├── e2e/                            Playwright (see Plan 3)
├── scripts/run-migrations.sh
├── .github/workflows/ci.yml, deploy-dev.yml
├── docker-compose.yml
└── docs/runbooks/dev-setup.md, local-dev.md
```
