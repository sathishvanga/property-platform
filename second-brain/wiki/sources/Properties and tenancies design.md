---
address: c-000016
type: source
title: "Properties and tenancies design"
created: 2026-12-15
updated: 2026-12-15
status: developing
tags:
  - source
  - property-platform
related:
  - "[[Rental lifecycle]]"
  - "[[Roles and permissions]]"
  - "[[Access enforcement and data isolation]]"
  - "[[Product roadmap]]"
claim_ids:
  - clm-pt-approval-authority
  - clm-pt-frozen-fields
  - clm-pt-public-listing-payload
  - clm-pt-retention-180
source_type: document
source_key: properties
date_published: 2026-12-12
---

# Properties and tenancies design

**What it is:** the design spec for sub-project 2, approved in conversation on 2026-12-12. It builds on the [[Foundation design]] and keeps all Foundation rules unless it changes them. A section added 2026-12-13 records alignment with the blueprint and states the sub-project is built and on `main`.

**Scope:** properties, landlords, tenancies with joint tenants, listings with photos, applications with a manual checks checklist, applicant self-sign-up, and personal-data erasure.

## Key points

- How public listings are delivered is an open business decision; the spec fixes only the public payload contract, and the delivery work is a blocked task group.
- Right to Rent and referencing are a manual staff checklist; check types are seeded data (Right to Rent required for every adult in England, other checks optional).
- A tenancy has one or more tenants with one lead; a property has one or more landlords with one primary.
- Who decides applications is per property (`approval_authority`, default `landlord`): the landlord, or the agency where delegated.
- New `applicant` role; a set of new permissions; per-record access built through resource resolvers (unknown and other people's ids both return 404).
- User-only sessions for people with no membership, usable only for `/me`, logout and applying.
- Approving an application creates a `draft` tenancy. Activation needs at least one tenant and one lead; once active, rent, frequency and dates are frozen.
- Erasure blanks personal fields, removes memberships and disables the Cognito user; rejected or withdrawn applications are purged after 180 days by a daily job.
- Media: private S3 bucket, presigned uploads, Pillow processing that strips metadata, public copies served through CloudFront `/media/*`.
- The public listing payload never includes street address, landlord, tenants or internal references.
- Blueprint alignment table: later sub-projects renumbered; landlord workspaces, agreement precondition on activation, and viewings come later.

Feeds: [[Rental lifecycle]], [[Roles and permissions]], [[Access enforcement and data isolation]], [[Product roadmap]].
