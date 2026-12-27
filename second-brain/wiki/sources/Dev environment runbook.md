---
address: c-000010
type: source
title: "Dev environment runbook"
created: 2026-12-15
updated: 2026-12-15
status: developing
tags:
  - source
  - property-platform
related:
  - "[[Environments and deployment]]"
  - "[[Access enforcement and data isolation]]"
  - "[[Self-managed landlord workspace]]"
claim_ids:
  - clm-dr-first-install-order
  - clm-dr-expand-contract
  - clm-dr-protect-main
  - clm-dr-cognito-email-quota
  - clm-dr-e2e-operator-only
source_type: document
source_key: devsetup
---

# Dev environment runbook

**What it is:** "Dev environment: first-time setup and operations". It states no date. Sections 0 to 8 are run by a human operator from their own machine with a session for the dev account; afterwards every change reaches dev only through the GitHub Actions workflow `Deploy dev`.

**Scope:** prerequisites, operator variables, CDK bootstrap, first install order, seeding the first admin, connecting GitHub, verifying the Definition of Done, ongoing rules, end-to-end tests, listings and scheduled jobs, self-managed workspaces, cost control, and adding prod later.

## Key points

- Region eu-west-2; the CloudFront certificate stack lives in us-east-1, so both regions are bootstrapped. The image is `linux/arm64`.
- First install order matters: registry and CI role, push the first image and record its tag in SSM, deploy all stacks with zero API tasks, run the first migration (which enables the `app_user` login), then deploy normally, then publish the web app by hand once.
- The health check `/api/health/ready` fails until the migration task has run once, and the deployment circuit breaker would roll back a service started earlier.
- The ALB only admits CloudFront and requires a secret origin header; a direct request should return 403 or 000.
- Never set `log_statement` to `ddl` or `all`: the app user password would reach the Postgres log exported to CloudWatch.
- `main` must be protected (pull requests, required checks, no force pushes) because the deploy role can change any dev stack, including its own trust policy.
- Migrations are expand-then-contract; new config needed by migrations or the CLI needs an earlier deploy.
- Dev holds synthetic data only. Secrets live only in Secrets Manager.
- Playwright end-to-end suites (foundation, lettings, self-managed) are operator-run, not in CI, and create real Cognito users.
- Daily purge at 03:00 Europe/London with two failure alerts.
- Cognito's built-in email sender is limited to 50 emails a day; SES and threat protection or a WAF are needed before any other environment enables self sign-up.
- Owners have no Team page; co-owners are invited from a property's Landlords card.
- Dev cost roughly USD 90 to 130 per month; prod later promotes the same image tag.

Feeds: [[Environments and deployment]], [[Access enforcement and data isolation]], [[Self-managed landlord workspace]].
