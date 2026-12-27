---
address: c-000013
type: source
title: "Local development runbook"
created: 2026-12-15
updated: 2026-12-15
status: developing
tags:
  - source
  - property-platform
related:
  - "[[Environments and deployment]]"
  - "[[Self-managed landlord workspace]]"
claim_ids:
  - clm-ld-shared-dev-pool
  - clm-ld-moto-fake-s3
  - clm-ld-db-stays-local
source_type: document
source_key: localdev
---

# Local development runbook

**What it is:** the "Local development" runbook for the project. It states no date.

**Scope:** setting up the laptop stack with Docker Compose, seeding a first admin, trying the apply and self-managed flows locally, and an optional mode that uses the dev environment's media bucket.

## Key points

- Prerequisites: Docker, `uv`, Node 20, AWS CLI v2.
- Cognito comes from the dev user pool, which has a second app client `LocalClient` with a localhost callback. There is no separate local-dev pool stack any more. The pool is shared with the deployed dev site: use throwaway addresses and never delete or disable a user who is also used on the deployed site.
- `PP_TRUSTED_PROXY_HOPS=0` locally, 2 behind CloudFront and the ALB in AWS.
- Photos go to a local fake S3 (`moto` on port 5050), so the machine must resolve the host name `moto` to itself. moto keeps nothing when its container is removed.
- `docker compose up --build` starts Postgres, Redis, moto, migrations and the API on port 8000; the API creates the local media bucket and its CORS rule at startup.
- Seeding the first admin runs `seed-agency` and needs exported dev-account credentials, because named profiles are not forwarded into Docker. Cognito emails a temporary password.
- Frontend runs with Vite on port 5173 and proxies `/api` to the API.
- Walkthroughs for the apply flow and the self-managed flow (sign up, create workspace, enrol TOTP, add a property with no landlord or approval step).
- Optional dev-bucket mode: a compose override switches photos to the dev media bucket. The database stays local; the dev database is never reachable from a laptop, and migrations reach dev only through the deploy pipeline.
- Because the pool is real, local `seed-agency`, erasure or purge actions affect real dev-pool users.
- Photo objects left in the dev bucket are not cleaned by local resets or the deployed purge job.
- The local sign-in page uses Cognito's default styling.

Feeds: [[Environments and deployment]], [[Self-managed landlord workspace]].
