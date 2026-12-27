# Technical walkthrough (code, storage, email, users)

Written 2026-12-23 from the code on branch `activity` (the newest). Companion to `PRODUCT-WALKTHROUGH.md`.

## 1. Tech stack

| Layer | What we use |
|---|---|
| Backend API | Python 3.12, FastAPI, SQLAlchemy 2 (async) with asyncpg, Pydantic 2, Alembic migrations, `uv` for packages |
| Database | PostgreSQL 16 with forced row-level security (24 migrations, head `0023`) |
| Cache and sessions | Redis 7 |
| File storage | Amazon S3: a private documents bucket and a media bucket for listing photos |
| Sign-in | Amazon Cognito user pool with its hosted sign-in page |
| Email | Cognito for account emails, Amazon SES for notification emails |
| Malware scan | Amazon GuardDuty Malware Protection for S3 |
| App (logged-in) | React 18, TypeScript, Vite, TanStack Query, React Router, Tailwind |
| Public site | Next.js, server-rendered pages for search engines |
| Infrastructure | AWS CDK (Python): VPC, RDS, ElastiCache, S3, Cognito, ECS Fargate, load balancer, CloudFront, Route 53, ECR, CloudWatch alarms |
| Local | Docker Compose: postgres, redis, moto (mock AWS), migrate, api, public-site; Vite dev server for the app |
| Tests | pytest with real Postgres in containers, Vitest, Playwright |

## 2. Repository layout

```
property-platform/
├── backend/            the API
│   ├── app/
│   │   ├── main.py         wires 24 routers and middleware
│   │   ├── cli.py          commands and the daily job
│   │   ├── core/           shared: config, db, email, documents (S3), scanning,
│   │   │                   rate limits, errors, logging
│   │   ├── auth/           sign-in (oidc), Cognito calls (idp), sessions, permission checks
│   │   ├── access/         memberships, roles, permissions, invites
│   │   ├── properties/ listings/ marketplace/ viewings/ applications/
│   │   ├── tenancies/ agreements/ rent/ move_out/
│   │   ├── messages/ notifications/ issues/ complaints/ cases/ inspections/ evidence/
│   │   ├── people/ workspaces/ activity/
│   ├── migrations/     Alembic, one file per schema change
│   └── tests/          unit and integration
├── frontend/           the logged-in app (React)
│   └── src/  pages/ (one folder per feature)  ui/  layout/  auth/  api/ (generated types)
├── public-site/        the public website (Next.js)
├── infra/              AWS as code (CDK): network, data, auth, app_service, web, registry, cicd, monitoring
├── e2e/                Playwright tests
└── docs/               specs, plans and runbooks
```

**Every backend feature folder has the same shape:**

| File | Job |
|---|---|
| `router.py` | The endpoints: who may call, what goes in and out |
| `schemas.py` | The request and response shapes |
| `service.py` or `workflow.py` | The business rules |
| `repository.py` | The SQL |
| `models.py` | The tables |

The frontend never hand-writes API types: the API publishes an OpenAPI file and both sites generate their types from it.

## 3. How a request travels

```
 Browser
   |
 CloudFront ------------------> S3 site bucket   (the React app's files)
   |   \---- /media/* --------> S3 media bucket  (public listing photos)
   v
 Load balancer --> API container (FastAPI on ECS Fargate)
                     |-- PostgreSQL (RDS)      all records
                     |-- Redis (ElastiCache)   sessions, rate limits
                     |-- S3 documents bucket   private files
                     |-- Cognito               sign-in and invites
                     |-- SES                   notification emails
 Scheduler ------> the same container image, once a day (the daily job)
```

**Inside the API, every call goes through the same gate:**

```
 session cookie --> load session from Redis --> CSRF check (for changes)
   --> which agency and role is active --> permission check
   --> tell Postgres "this is agency X, user Y" --> row-level security
   --> business rule --> SQL --> audit row
```

Row-level security means the database itself refuses rows from another agency, even if the code had a bug.

## 4. Where everything is stored

| Thing | Where |
|---|---|
| Passwords, email verification | Cognito (we never store passwords) |
| The person's profile, their roles in each agency | Postgres: `users`, `memberships`, `roles`, `permissions`, `platform_operators` |
| Login sessions, rate limits, short upload tickets | Redis |
| Business records | Postgres, about 55 tables: `properties`, `listings`, `applications`, `viewings`, `tenancies`, `agreements`, `rent_entries`, `tenancy_deposits`, `issues`, `inspections`, `messages`, `notifications`, ... |
| Agreement files, deposit certificates, issue and inspection photos, message attachments | Private S3 storage, reached only through short-lived links |
| Listing photos | S3 media bucket: a private original and public copies served at `/media/` |
| The audit trail | Postgres `audit_log`: who did what to which record. Ids only, never names or free text |
| Database passwords | AWS Secrets Manager |

## 5. Example: a visitor applies for a property

```
 Public site property page  --"Apply"-->  app page /apply/{slug}
        |
 Cognito hosted page: sign up, confirm email
        |
 POST /api/v1/apply/{slug}          (rate limited)
        |
   applications/service.py
        |-- finds the listing by its slug
        |-- inserts rows: applications, application_people
        |-- adds an "applicant" membership in that advertiser's agency
        |-- audit row; notification to the agency (in-app and email)
        v
 Agency: GET /applications --> record checks (application_checks)
         --> POST /applications/{id}/approve  or  /reject
```

A viewing request is the same shape: `POST /api/v1/viewings/request/{slug}` writes a `viewings` row.

## 6. Example: the agreement, from upload to signed copy

```
 Draft tenancy created --> an "agreements" row appears (awaiting agency upload)

 1. Agency chooses a file
    POST /agreements/{id}/files/presign
      API checks permission and status, returns a one-time S3 upload form,
      notes the upload in Redis
 2. Browser uploads the file STRAIGHT TO S3 (incoming/ area), not through the API
 3. POST /agreements/{id}/files   (confirm)
      API reads the file, checks its real type, takes a SHA-256 fingerprint,
      stores it under a name built from server ids
      rows: agreement_files (version n, scan pending), agreement_events, audit_log
 4. Malware scan: GuardDuty tags the file; the app reads the tag.
    Only a clean file can ever be downloaded.
 5. POST /agreements/{id}/release
      rows: agreement_signers (one per tenant); emails go to the tenants
 6. Tenant: GET /agreements/{id}/files/{file}/download
      returns a link valid for a few minutes; the download is recorded
    Tenant uploads the signed copy with the same presign + confirm steps
 7. Agency: accept or ask for a correction per signer, then
    POST /agreements/{id}/complete   (chooses the executed copy)
 8. Only now can the tenancy be activated.
```

Files are never overwritten: a new upload is a new version, and old ones stay in history.

## 7. How email works

| Kind of email | Sent by | Examples |
|---|---|---|
| Account emails | Cognito itself | Invite with a temporary password, email confirmation code, password reset |
| Notification emails | Our API through Amazon SES | "An agreement is ready to sign", "Rent reminder", "Inspection booked" |

```
 A module (say agreements) --> notifications service
     --> notifications row            (the bell in the app)
     --> notification_preferences     (has this person switched it off?)
     --> notification_log row         (sent, suppressed, skipped or failed)
     --> EmailSender: SES in AWS, a log line on a laptop
```

- Emails carry a short line and a link. Private content stays in the app.
- Locally no real email is sent; the "log" sender just records it.
- The live check with real SES is still to do.

## 8. How users are managed

```
 "Log in" --> Cognito hosted page (email + password; sign-up with email code)
     --> back to the API with a one-time code (PKCE and nonce protect the exchange)
     --> API swaps the code for tokens and verifies the signature
     --> finish_login: find or create the "users" row; pending memberships become active
     --> a session is created in Redis; the browser holds only a session cookie
```

- **One person, many roles.** `memberships` links a user to an agency with a role and a status. The role switcher picks the active one.
- **Invites.** The app asks Cognito to create the user (Cognito sends the invite email) and stores a pending membership. It turns active at first sign-in.
- **Sessions.** Server-side in Redis: 8 hours idle, 12 hours at most. Operators get 30 minutes idle.
- **Operators.** A separate `platform_operators` table, granted today by the `grant-operator` command.
- **Changes need a CSRF token** as well as the cookie.

## 9. The daily job

One scheduled run a day of `python -m app.cli purge-applications`. It works through "families", each isolated so one failure does not stop the rest:

- retention: remove or blank old applications, notifications, messages, files after their period
- rent: create due charges, send reminders
- tenancies: end those whose last day has passed
- renewals and move-out: renewal reminders, archive after 180 days, blank forwarding addresses

## 10. Quality and delivery

- About 1,880 backend tests (against a real Postgres), about 670 frontend tests, plus browser tests.
- An "isolation matrix" test calls every route as every kind of user and checks nobody sees another agency's data.
- CI and deploy workflow files exist, but the project has no git remote yet, so they are not running.
- AWS deploys are done by the owner by hand.
