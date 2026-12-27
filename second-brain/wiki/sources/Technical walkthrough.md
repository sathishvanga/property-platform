---
address: c-000020
type: source
title: "Technical walkthrough"
created: 2026-12-27
updated: 2026-12-27
status: developing
tags:
  - source
  - property-platform
related:
  - "[[Environments and deployment]]"
  - "[[Access enforcement and data isolation]]"
  - "[[Product as built]]"
claim_ids:
  - clm-tw-rls-forced
  - clm-tw-public-site-next
source_type: document
source_key: tech
date_published: 2026-12-23
---

# Technical walkthrough

**What it is:** a tour of the code, storage, email and sign-in, written 2026-12-23 from the branch `activity`.

## Key points

- Stack: FastAPI, PostgreSQL 16, Redis 7, S3, Cognito, SES, GuardDuty scanning; React with Vite for the app; Next.js for the public site; AWS CDK.
- Every request passes one gate: session, CSRF check, active role, permission, row-level security in the database, business rule, audit row.
- Files go straight from the browser to S3 and can be downloaded only after a clean scan. New uploads are new versions; nothing is overwritten.
- Account emails (invites, codes, password resets) come from Cognito. Notification emails go through SES. On a laptop notification emails are only logged.
- One daily job handles retention, rent charges and reminders, scheduled tenancy ends, and renewals.
- Still to do when written: a live check with real SES; no git remote, so CI was not running.

**Out of date already:** it counts 24 migrations up to `0023`; the code on `main` had `0026` on 2026-12-27 (checked in the repository, not in this source).

Feeds: [[Environments and deployment]], [[Access enforcement and data isolation]].
