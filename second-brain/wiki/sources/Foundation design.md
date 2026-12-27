---
address: c-000011
type: source
title: "Foundation design"
created: 2026-12-15
updated: 2026-12-15
status: developing
tags:
  - source
  - property-platform
related:
  - "[[Roles and permissions]]"
  - "[[Access enforcement and data isolation]]"
  - "[[Environments and deployment]]"
  - "[[Product roadmap]]"
claim_ids:
  - clm-fd-stack
  - clm-fd-mfa-elevated
  - clm-fd-rls-forced
  - clm-fd-session-timeouts
source_type: document
source_key: foundation
date_published: 2026-12-11
---

# Foundation design

**What it is:** the design spec for sub-project 1, "Foundation", dated 2026-12-11, status "Draft for review". The UX source of truth is the clickable prototype file for the mobile app. It is a real production product handling real personal data under UK GDPR.

**Scope:** repository, AWS dev environment, CI/CD, sign-in, roles and permissions, agency isolation and the app shell. An update note dated 2026-12-13 says its sub-project list is superseded by the roadmap spec (see [[Product roadmap design]]).

## Key points

- Product decisions: responsive web app first, native apps later on the same backend; single agency at launch but every agency-owned record tagged with `agency_id`; Python FastAPI, React (Vite), PostgreSQL; AWS eu-west-2 on ECS Fargate deployed by GitHub Actions; `dev` environment only for now; a modular monolith.
- One origin through CloudFront: `/*` to S3, `/api/*` to an ALB and FastAPI. Redis holds server-side sessions; Cognito is the identity provider.
- MFA (TOTP) is required for `agency_admin` and `agency_staff`, optional for `landlord` and `tenant`, enforced by the backend at session creation.
- Accounts are invite-only in the Foundation; the first agency and admin come from an idempotent seed command.
- OAuth code flow with PKCE, `__Host-session` cookie, idle timeout 8 hours, absolute lifetime 12 hours, synchronizer CSRF token.
- Code checks permissions, never role names; permissions are read from the database on every request.
- Two isolation layers: repository filtering by `agency_id`, and Postgres row-level security enabled and forced, plus composite foreign keys.
- Append-only `audit_log`; personal data lives only in `users`, shaped for erasure.
- CDK stacks (Network, Data, Auth, App, Web, Monitoring), GitHub Actions with OIDC, migrations as a one-off ECS task, estimated dev cost USD 90 to 130 per month.
- Testing includes an isolation matrix over every endpoint, role and agency; 85% coverage gate.

Feeds: [[Roles and permissions]], [[Access enforcement and data isolation]], [[Environments and deployment]], [[Product roadmap]].
