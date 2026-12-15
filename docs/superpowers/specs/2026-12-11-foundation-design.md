# Foundation (Sub-project 1) - Design Spec

> **Update 2026-12-16:** two-factor sign-in was removed by owner decision (branch `remove-two-factor`). Statements below that require MFA or TOTP for elevated roles are superseded; `ELEVATED_ROLES` still controls how those roles are granted (invite or workspace only).

- **Date:** 2026-12-11
- **Status:** Draft for review
- **Product:** Property management platform for agencies, landlords and tenants (UK)
- **Source of truth for UX:** `Property Management Mobile App.html` (clickable prototype, mobile + web, three roles)

---

## 1. Context and product decisions

The prototype covers six functional areas for three roles. The product is a **real production product** (real users, real personal data, UK GDPR applies), so it is decomposed into sub-projects, each with its own spec, plan and implementation:

> **Updated 2026-12-13:** this sub-project list is superseded by `2026-12-13-product-roadmap-design.md` (blueprint v2 alignment). Sub-projects 1 and 2 are built; next are 3 Self-managing landlords and 4 Agreements. The product decisions table below still applies, except that self-managing landlord workspaces are added in sub-project 3.

| # | Sub-project | Outcome |
|---|---|---|
| **1** | **Foundation** (this spec) | Repo, AWS dev environment, CI/CD, sign-in, roles and permissions, agency isolation, app shell |
| 2 | Properties and tenancies | Portfolio, landlords, tenants, tenancies, applications (incl. applicant self-sign-up) |
| 3 | Agreements | Upload, sign, review, corrections, version history (8-step workflow) |
| 4 | Issues and inspections | Issue reporting and statuses, inspection calendar and checklists, move-out |
| 5 | Money | Rent schedule, recorded payments, deposits, finance summaries |
| 6 | Messages and notifications | Per-property threads, in-app alerts, email |

Product-level decisions (apply to all sub-projects):

| Decision | Choice |
|---|---|
| Goal | Real production product |
| Clients | Responsive web app first; native iOS/Android later against the same backend |
| Tenancy model | Single agency at launch, every agency-owned record tagged with `agency_id` from day one (multi-agency ready, no self-serve agency sign-up or billing yet) |
| Stack | Python FastAPI backend, React (Vite) frontend, PostgreSQL |
| Hosting | AWS, region eu-west-2 (London), ECS Fargate, deployed by GitHub Actions |
| Environments | `dev` only for now; `prod` (and optionally `staging`) added once dev is stable |
| Backend shape | Single FastAPI service, internally modular (modular monolith) |

Alternatives considered and rejected for the backend shape: separate auth and API services (more pipelines, network hop on every request, sized for a larger org) and serverless Lambda (cold starts, DB connection handling, conflicts with ECS decision).

---

## 2. System overview

```
                  ┌─────────── CloudFront (one domain, HTTPS) ───────────┐
 Browser ────────►│  /*      → S3: React app (static files)              │
                  │  /api/*  → ALB → ECS Fargate: FastAPI                │
                  └──────────────────────────────────────────────────────┘
                                           │            │            │
                                     RDS Postgres   ElastiCache    Cognito
                                     (private)      Redis          (user pool)
                                                    (sessions)
```

- Web app and API share **one origin** (e.g. `dev.<domain>` and `dev.<domain>/api`). No CORS; the session cookie is first-party.
- FastAPI runs in private subnets; only the ALB reaches it, and the ALB accepts traffic only from CloudFront (CloudFront managed prefix list plus a secret origin header).
- Postgres and Redis have no public access.
- Redis holds server-side sessions so FastAPI can run multiple tasks.

### Repository layout (monorepo)

```
property-platform/
├── backend/
│   ├── app/
│   │   ├── core/       settings, db, logging, errors, security, dependencies
│   │   ├── auth/       Cognito OAuth flow, sessions, /me
│   │   └── access/     agencies, users, memberships, roles, permissions, invites, audit
│   ├── migrations/     Alembic
│   └── tests/
├── frontend/           React + Vite + TypeScript + Tailwind
├── infra/              AWS CDK (Python)
├── .github/workflows/  CI and deploy
├── docker-compose.yml  local Postgres, Redis, backend, frontend
└── docs/
```

Local development uses Docker Compose for Postgres, Redis, backend and frontend, and a dedicated **local-dev Cognito user pool** (Cognito has no local emulator).

---

## 3. Authentication and sessions

### Identity provider

AWS Cognito user pool in eu-west-2. Cognito owns passwords, email verification, password reset and MFA. The application never sees passwords.

- **MFA (TOTP authenticator app):** required for `agency_admin` and `agency_staff`; optional for `landlord` and `tenant`. Cognito pool MFA is set to "optional" so the per-role rule is possible. Enforced by the backend at session creation: if the user holds an active `agency_admin` or `agency_staff` membership, the backend checks the Cognito user's MFA settings (`GetUser` with the access token: TOTP must be enabled and preferred). Once TOTP is preferred, Cognito challenges for it on every sign-in. If it is not set up, no full session is created; the user gets a restricted "set up MFA" session that only allows the TOTP enrolment endpoints (`AssociateSoftwareToken`, `VerifySoftwareToken`, `SetUserMFAPreference` via the backend), then must log in again. (Do not rely on token claims to prove MFA was used.)
- Hosted UI is branded with the product logo and colours. A custom login page is out of scope.

### Account creation (invite-only)

1. An `agency_admin` invites an email address with a role.
2. Backend calls Cognito `AdminCreateUser` (Cognito sends the temporary-password email), upserts the `users` row and creates a `memberships` row with status `pending`.
3. On the user's first successful login the membership becomes `active`.
4. If the email already has a Cognito user (e.g. a landlord now also becoming a tenant), no new Cognito user is created; only a new membership is added and an in-app notice is shown at next login.
5. The very first `agency` row and `agency_admin` are created by a one-off, idempotent seed command run by the operator (`python -m app.cli seed-agency --name ... --admin-email ...`).

No public self-sign-up in the Foundation. Applicant self-sign-up is designed in sub-project 2.

### Login flow (OAuth 2.0 authorization code + PKCE)

```
GET /api/v1/auth/login     → generate state + PKCE verifier (stored in Redis, 10 min TTL)
                           → 302 to Cognito Hosted UI
GET /api/v1/auth/callback  → validate state, exchange code for tokens server-side
                           → validate ID/access tokens (RS256, Cognito JWKS, iss, aud/client_id, token_use)
                           → upsert user (by Cognito sub), activate pending memberships, enforce MFA rule
                           → create session in Redis: {user_id, tokens, active_membership_id, csrf_token, created_at, last_seen}
                           → Set-Cookie: __Host-session=<random 256-bit id>; HttpOnly; Secure; SameSite=Lax; Path=/
                           → 302 to the app
```

- JWKS is cached; an unknown `kid` forces one re-fetch (handles key rotation). JWKS is fetched lazily, not at import time.
- Only `token_use=access` tokens are accepted for API authorization (bearer mode).

### Per-request session handling

- Session looked up in Redis by cookie id. Missing or invalid → `401 session-expired`.
- **Idle timeout 8 hours, absolute lifetime 12 hours.** Each request updates `last_seen`.
- If the Cognito access token is expired, the backend refreshes it with the refresh token. A failed refresh destroys the session → `401 session-expired`.
- Session id is rotated on login (no fixation).

### CSRF

`SameSite=Lax` plus a synchronizer token: `/api/v1/auth/me` returns `csrf_token`; every `POST/PUT/PATCH/DELETE` must send it in `X-CSRF-Token`. Mismatch → `403 csrf-failed`. Bearer-token requests (future mobile) are exempt because they carry no ambient credentials.

### Session expiry in the UI

API returns `401` with problem type `session-expired`. The React API client has one interceptor that shows a "Your session has expired" notice and redirects to `/api/v1/auth/login`.

### `/api/v1/auth/me`

Returns: user (id, name, email), all active memberships (agency + role), the active membership, its effective permissions, and `csrf_token`. The UI uses it for menus and button visibility; the backend never trusts the UI and re-checks every request.

`POST /api/v1/auth/switch-membership` changes `active_membership_id` in the session (must be one of the user's active memberships).

### Logout

`POST /api/v1/auth/logout`: deletes the Redis session, clears the cookie, returns the Cognito logout URL for the client to redirect to.

### Future mobile clients

Native apps authenticate with Cognito directly (PKCE) and send `Authorization: Bearer <access token>`. The auth dependency accepts **either** a session cookie **or** a bearer token and resolves the same request context. Membership selection for bearer requests uses an `X-Membership-Id` header validated against the user's memberships. Built and tested in the Foundation even though no mobile client exists yet.

---

## 4. Authorization and agency isolation

### Data model (Foundation tables)

| Table | Key columns | Notes |
|---|---|---|
| `agencies` | `id`, `name`, `created_at` | One row at launch |
| `users` | `id`, `cognito_sub` (unique), `email` (unique, citext), `full_name`, `phone`, `erased_at` | Global (not agency-owned); holds all personal data |
| `roles` | `id`, `key` (`agency_admin`, `agency_staff`, `landlord`, `tenant`), `name` | Seeded presets |
| `permissions` | `id`, `key` (e.g. `staff.invite`), `description` | Seeded; grows with each sub-project |
| `role_permissions` | `role_id`, `permission_id` | Seeded preset bundles |
| `memberships` | `id`, `agency_id`, `user_id`, `role_id`, `status` (`pending`/`active`/`removed`), `invited_by`, timestamps | Unique on (`agency_id`, `user_id`, `role_id`); agency-owned |
| `audit_log` | `id`, `agency_id`, `actor_user_id`, `action`, `target_type`, `target_id`, `outcome` (`allowed`/`denied`), `request_id`, `metadata` (jsonb), `created_at` | Append-only; agency-owned |

Roles and permissions are global presets in the Foundation. Per-agency custom roles (a role builder UI) are a future extension; the schema allows it by adding a nullable `agency_id` to `roles` later.

Foundation permission keys: `staff.view`, `staff.invite`, `staff.remove`, `audit.view`, `profile.view`. `agency_admin` gets all; `agency_staff` gets `staff.view`, `profile.view`; `landlord` and `tenant` get `profile.view`. Later sub-projects add their own keys and seed them via migrations.

### Request context and permission check

A single FastAPI dependency builds the request context for every authenticated route:

```python
@router.post("/members/invite")
async def invite(body: InviteIn, ctx: Ctx = Depends(require("staff.invite"))): ...
```

1. Resolve session (cookie) or bearer token → user.
2. Resolve active membership → `agency_id`, role. Membership must be `active`.
3. Load the role's permissions (cached per request). Missing permission → `403 forbidden` + `audit_log` entry with `outcome=denied`.
4. Open the DB transaction and execute `SET LOCAL app.agency_id = '<agency_id>'` and `SET LOCAL app.user_id = '<user_id>'`.

Code checks **permissions, never role names**. Permissions are read from the database on every request (no permissions in tokens), so revoking a membership takes effect on the next request.

### Two layers of agency isolation

1. **Application layer:** repositories always filter by `ctx.agency_id`. Any request that references another agency's id is **refused (403/404), never silently re-scoped**.
2. **Database layer:** Postgres **row-level security** enabled and **forced** on every agency-owned table:
   `USING (agency_id = current_setting('app.agency_id')::uuid)` with a matching `WITH CHECK`.
   - The app connects as role `app_user` (no `BYPASSRLS`, not table owner). Migrations run as `app_migrator` (owner). If `app.agency_id` is unset, `current_setting(..., true)` returns null and queries return zero rows.
   - The `users` table is not agency-owned; access to it goes only through the `access` service, which joins via `memberships` in the current agency.
3. **Composite foreign keys** include `agency_id` for agency-owned child rows (pattern used by later sub-projects, e.g. tenancy → property must share `agency_id`), making cross-agency links impossible to insert.

### Resource-level access (for later sub-projects)

Landlord and tenant access is further restricted to their own properties and tenancies. The Foundation provides the extension point: `ctx` exposes `require_resource(kind, id)` backed by per-module resolvers registered by later sub-projects. In the Foundation no resolvers exist yet.

### Audit and GDPR basics

- `audit_log` is append-only: `app_user` has `INSERT` and `SELECT` only. Logged events: login, logout, invite, membership activation/removal, membership switch, permission denials.
- Personal data lives only in `users`. Erasure ("delete a tenant's personal data") blanks `full_name`, `email` (replaced with a non-identifying placeholder), `phone`, disables the Cognito user, and sets `erased_at`; foreign keys stay intact. The erasure operation itself is implemented in sub-project 2 (where the UI action lives); the Foundation fixes the data shape that makes it possible.

### Foundation API endpoints

| Method | Path | Permission |
|---|---|---|
| GET | `/api/v1/auth/login` | public |
| GET | `/api/v1/auth/callback` | public |
| POST | `/api/v1/auth/logout` | authenticated |
| GET | `/api/v1/auth/me` | authenticated |
| POST | `/api/v1/auth/switch-membership` | authenticated |
| POST | `/api/v1/auth/mfa/setup` | restricted MFA-setup session or authenticated (returns TOTP secret / QR URI) |
| POST | `/api/v1/auth/mfa/verify` | restricted MFA-setup session or authenticated (verifies code, sets TOTP preferred) |
| GET | `/api/v1/members` | `staff.view` |
| POST | `/api/v1/members/invite` | `staff.invite` |
| POST | `/api/v1/members/{id}/resend-invite` | `staff.invite` |
| DELETE | `/api/v1/members/{id}` | `staff.remove` (cannot remove the last active `agency_admin`) |
| GET | `/api/v1/audit` | `audit.view` |
| GET | `/api/health/live` | public |
| GET | `/api/health/ready` | public |

In the Foundation, `staff.invite` can invite any of the four roles. Later sub-projects may narrow this (e.g. tenants invited from a tenancy).

---

## 5. Backend conventions

### Module structure

Each module (`auth`, `access`, later `properties` etc.):

```
router.py      thin HTTP layer: parse, call service, return schema
service.py     business rules
repository.py  database access only (SQLAlchemy 2 async)
schemas.py     Pydantic v2 request/response models
models.py      SQLAlchemy table definitions
```

Modules call each other only via the other module's `service.py`, never its tables. Dependencies are wired with FastAPI `Depends` (no module-level singletons), so tests can override any of them.

### API conventions

- Versioned under `/api/v1`.
- Lists are cursor-paginated: `{"items": [...], "next_cursor": "..." | null}`, `limit` default 25, max 100.
- Errors use RFC 7807 problem details everywhere:
  `{"type": "forbidden", "title": "...", "status": 403, "detail": "...", "request_id": "..."}`.
  Unhandled exceptions → `500` with `request_id` only, no internals.
- OpenAPI is generated by FastAPI; the frontend generates its typed API client from it (`openapi-typescript`), checked in CI so drift fails the build.

### Database

- SQLAlchemy 2 async with asyncpg; Alembic migrations run as a one-off ECS task before each deploy.
- Migrations must be backward compatible (expand, then contract) so a rollback of app code never breaks on the current schema.
- `statement_timeout` 5 s on the app role; small pool (size 5, overflow 5), `pre_ping`, recycle 30 min.

### Logging and observability

- Structured **JSON logs to stdout** → CloudWatch Logs. Every line: `request_id`, `user_id`, `agency_id`, method, path, status, `duration_ms`.
- PII masking: emails and names are never logged in clear.
- `request_id` generated per request (or taken from a validated inbound `X-Request-Id`), returned in responses.
- Request context is held in a per-request `ContextVar` set to a fresh object for every request (never a shared mutable default).
- `/api/health/live`: process up. `/api/health/ready`: DB and Redis reachable; used by the ALB target group.
- CloudWatch alarms: 5xx rate, p95 latency, unhealthy targets, DB CPU/storage → email.

### Security defaults

- One origin, no CORS middleware (cross-origin requests are not allowed).
- Security headers via CloudFront response headers policy: HSTS, CSP, X-Content-Type-Options, Referrer-Policy, frame-ancestors none.
- Rate limiting (Redis-backed) on `/auth/*` and `/members/invite`.
- Secrets in AWS Secrets Manager, injected into the ECS task definition; nothing secret in code, CDK context or GitHub.
- Container: pinned slim Python base image, non-root user, multi-stage build.

---

## 6. Infrastructure and delivery

### Environments

- **Now:** `dev` only, in its own AWS account (under a personal AWS Organization with a management account).
- **Later:** `prod` (and optionally `staging`) as separate accounts, added by configuration, once dev is stable.
- **Dev data rule:** only synthetic or test data in dev; no real tenant personal data.

### CDK stacks (Python, parameterised by environment name)

| Stack | Resources (dev sizing) |
|---|---|
| Network | VPC across 2 AZs, public and private subnets, 1 NAT gateway |
| Data | RDS PostgreSQL 16 (smallest Graviton class, encrypted, automated backups 7 days, single-AZ in dev), ElastiCache Redis (smallest), Secrets Manager secrets |
| Auth | Cognito user pool (MFA optional at pool level, password policy, invite message template), app client (PKCE, no client secret exposed to browser), hosted UI domain |
| App | ECR repository, ECS cluster, Fargate service (1 task in dev), ALB, migration task definition |
| Web | S3 bucket (private, OAC), CloudFront distribution (`/*` → S3, `/api/*` → ALB), ACM certificate (us-east-1 for CloudFront), Route 53 records |
| Monitoring | Log groups (retention 30 days in dev), alarms, SNS email topic |

### GitHub Actions

```
Pull request  → backend: ruff, mypy, pytest (Postgres via testcontainers), coverage gate
              → frontend: eslint, tsc, vitest, OpenAPI client drift check
              → security: pip-audit, npm audit, gitleaks, Trivy image scan
              → all must pass before merge (branch protection on main)

Merge to main → build image (tag = git SHA) → push to ECR
              → run Alembic migration task
              → ECS rolling deploy to dev (deployment circuit breaker with automatic rollback)
              → build frontend → sync to S3 → CloudFront invalidation
              → smoke test: /api/health/ready
```

- GitHub authenticates to AWS with **OIDC** (IAM role trusted only for this repo and branch). No long-lived AWS keys.
- The image is built once per commit; adding `prod` later means one more job that promotes the same image with a manual approval.

### Cost (dev, estimate - to be verified with AWS pricing before build)

Roughly USD 90-130 per month, dominated by the NAT gateway, ALB and RDS. Can be reduced by stopping RDS and scaling ECS to zero out of hours.

### Operator one-time setup (prerequisites)

- Personal AWS Organization with a management account and a `dev` account.
- A domain name (Route 53 hosted zone).
- A GitHub repository for `property-platform`.
- CDK bootstrap of the dev account in eu-west-2 and us-east-1.

---

## 7. Frontend shell

Stack: React 18, Vite, TypeScript, Tailwind, React Router, TanStack Query for server state, generated OpenAPI client.

Included in the Foundation:

- **Design system from the prototype** as Tailwind tokens and components: Inter font, primary `#356AE6` (hover/pressed `#2450C4`), navy `#14243A` for splash and dark surfaces, body text `#5B6676`, borders `#D5DBE5`, Card, Button (primary/secondary/destructive), Badge (status tones), Hero, ListRow, KeyValue, Toast, EmptyState.
- **Responsive layout:** bottom tab bar under the `md` breakpoint, sidebar from `md` up. Navigation items per role match the prototype (agency: Dashboard, Properties, Agreements, Applications, Finance, Inspections, Issues and complaints, Messages, Documents, Activity, Profile; landlord and tenant per prototype). Items for unbuilt sub-projects render a "Coming soon" page.
- **Splash / welcome** with "Log in" (→ `/api/v1/auth/login`).
- **MFA setup screen:** QR code + code entry, shown when the backend returns a restricted MFA-setup session; also reachable from Profile for landlords and tenants who opt in.
- **Membership switcher** (shown when the user has more than one membership).
- **Profile page:** name, email, current role, switch role, log out.
- **Team page** (requires `staff.view`; actions gated by `staff.invite` / `staff.remove`): list members with status, invite by email and role, resend invite, remove.
- **Session-expired notice**, 403 page, 404 page.

Navigation and buttons are driven by permissions from `/me`; the backend remains the enforcement point.

---

## 8. Testing strategy

| Level | Tooling | Scope |
|---|---|---|
| Backend unit | pytest | Services, permission resolution, session logic (fakes for repositories and Cognito) |
| Backend integration | pytest + testcontainers Postgres + Redis | Repositories, Alembic migrations up/down, RLS policies, audit append-only grants |
| **Isolation matrix** | pytest | Every Foundation endpoint × every role × own agency vs other agency (two seeded agencies). Any cross-agency read or write fails the build. Also direct SQL tests as `app_user` proving RLS blocks cross-agency rows and that unset `app.agency_id` returns zero rows. |
| Auth | pytest with a fake OIDC provider (locally signed RS256 tokens, JWKS endpoint) | Callback, state/PKCE checks, refresh, idle/absolute expiry, CSRF, MFA rule, bearer mode |
| Frontend | Vitest + Testing Library | Components, permission-gated navigation, session-expired handling |
| End-to-end | Playwright against dev | Invite → first login → role layout → switch membership → logout |

- Test-driven development: tests are written before implementation.
- Coverage gate: 85% lines on `backend/app` service and core packages.
- Failing tests block merge; no `|| true` or skipped gates.

---

## 9. Definition of done

1. `https://dev.<domain>` is live and deployed only through GitHub Actions.
2. The seeded `agency_admin` logs in with MFA, invites a landlord and a tenant; each logs in and sees their role's layout.
3. A user holding two memberships (e.g. landlord and tenant) can switch between them.
4. The isolation matrix passes with zero cross-agency access, including direct RLS tests.
5. Removing a membership takes effect on that user's next request.
6. JSON logs, alarms and RDS backups are visible and working in the dev account.

## 10. Out of scope (later sub-projects)

Properties, tenancies, agreements, issues, inspections, money, messages, email notifications beyond Cognito invites, applicant self-sign-up, personal-data erasure UI, custom roles, `prod`/`staging` environments, native mobile apps.
