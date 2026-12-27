---
address: c-000003
type: concept
title: "Environments and deployment"
created: 2026-12-15
updated: 2026-12-15
status: developing
tags:
  - concept
  - property-platform
related:
  - "[[Access enforcement and data isolation]]"
  - "[[Product roadmap]]"
sources:
  - "[[Foundation design]]"
  - "[[Properties and tenancies design]]"
  - "[[Local development runbook]]"
  - "[[Dev environment runbook]]"
claim_ids:
  - clm-ed-dev-only
  - clm-ed-local-pool-conflict
  - clm-ed-pipeline-steps
  - clm-ed-migrations-before-code
  - clm-ed-synthetic-data
---

# Environments and deployment

## Environments

| Environment | What it is | Source |
|---|---|---|
| Local | Docker Compose: Postgres, Redis, moto (fake S3), migrations, API on port 8000; Vite frontend on 5173 | [[Local development runbook]] |
| Dev | Its own AWS account in eu-west-2 (CloudFront certificate in us-east-1), deployed only through GitHub Actions after first install | [[Foundation design]], [[Dev environment runbook]] |
| Prod / staging | Not built; prod to be a separate account added by configuration, promoting the same image tag with manual approval | [[Foundation design]], [[Dev environment runbook]] |

Dev holds only synthetic or test data, never real tenant or landlord personal data ([[Foundation design]], [[Dev environment runbook]]).

## Dev architecture

CloudFront serves one origin: `/*` from a private S3 bucket, `/api/*` to an ALB in front of FastAPI on ECS Fargate in private subnets. RDS PostgreSQL 16 and ElastiCache Redis have no public access; Cognito is the identity provider. CDK (Python) stacks: Network, Data, Auth, App, Web, Monitoring ([[Foundation design]]); the runbook also names registry, CI and edge-certificate stacks. Sub-project 2 added a media bucket, a `/media/*` CloudFront behaviour and a daily purge schedule ([[Properties and tenancies design]], [[Dev environment runbook]]). Estimated dev cost is roughly USD 90 to 130 per month.

## Cognito for local work

The sources disagree. The [[Foundation design]] says local development uses a dedicated local-dev Cognito user pool. The [[Local development runbook]] says there is no separate local-dev pool stack any more: local work uses the dev pool's second app client, and that pool is shared with the deployed dev site, so local seeding, erasure and purge affect real dev-pool users.

## Deploy pipeline

| Stage | Steps | Source |
|---|---|---|
| Pull request | Backend ruff, mypy, pytest with testcontainers, coverage gate; frontend eslint, tsc, vitest, OpenAPI drift check; security pip-audit, npm audit, gitleaks, Trivy | [[Foundation design]] |
| Merge to `main` (`Deploy dev`) | CI, build and push image tagged with the git SHA, run migrations, record the image tag, `cdk deploy`, publish the web app, smoke tests | [[Dev environment runbook]] |
| Auth to AWS | GitHub OIDC; the role trusts only the exact `main` branch subject; no long-lived keys | [[Foundation design]], [[Dev environment runbook]] |

`main` must be protected (pull request required, checks `backend`, `frontend`, `infra`, `security`, no force pushes), because the deploy role can change any dev stack, including its own trust policy ([[Dev environment runbook]]).

## First install

Order matters: registry and CI role; build the first image and record its tag in SSM; deploy all stacks with zero API tasks; run the first migration (which gives `app_user` a password and login); deploy normally; publish the web app by hand once. The readiness check fails until the migration has run, and the circuit breaker would roll back a service started earlier ([[Dev environment runbook]]).

## Migrations

- Alembic, run as a one-off ECS task before each deploy, as the owner role `app_migrator`; the app runs as `app_user` ([[Foundation design]], [[Dev environment runbook]]).
- Expand then contract: migrations run before new code is live and old tasks keep serving, so each migration must work with old and new code ([[Foundation design]], [[Dev environment runbook]]).
- Config needed by migrations or the CLI must ship in an earlier deploy, because the migration script reuses the latest task definition and runs before `cdk deploy` ([[Dev environment runbook]]).
- Dev migrations happen only through the pipeline, never from a laptop ([[Local development runbook]]).
- Never set `log_statement` to `ddl` or `all`, which would log the app user password ([[Dev environment runbook]]).

## Testing beyond CI

Playwright end-to-end suites run against dev by an operator, not in CI, and create real Cognito users ([[Dev environment runbook]]). The [[Foundation design]] lists Playwright against dev as its end-to-end level.

## Synthesis

- On the Cognito pool question, the runbook reads as the current operational practice and the Foundation statement as the original plan, but neither source dates the change.
- The pipeline is a single-account, single-environment setup designed to extend to prod by promotion of the same image.
- Cognito's 50 emails a day limit and the open self sign-up are flagged by the runbook as things to fix (SES, threat protection or a WAF) before any other environment enables self sign-up.
