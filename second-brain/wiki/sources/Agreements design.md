---
address: c-000009
type: source
title: "Agreements design"
created: 2026-12-15
updated: 2026-12-15
status: developing
tags:
  - source
  - property-platform
related:
  - "[[Agreement workflow]]"
  - "[[Rental lifecycle]]"
  - "[[Roles and permissions]]"
  - "[[Product roadmap]]"
claim_ids:
  - clm-ag-activation-requires-completed
  - clm-ag-immutable-files
  - clm-ag-malware-scan
  - clm-ag-retention-proposal
source_type: document
source_key: agreements
date_published: 2026-12-13
---

# Agreements design

**What it is:** the design spec for sub-project 4, "Agreements", approved 2026-12-13, with retention periods still subject to legal advice before go-live. It builds on the Foundation, Properties and tenancies, and Self-managing landlords specs, and implements blueprint sections 8, 8.1 and 8.2.

**Scope:** agreement upload, landlord approval, release, tenant download and signed re-upload, review and corrections, other signatures, executed copy, version history, audit, file storage and scanning, retention, and basic notifications.

## Key points

- Core rule: the agency (or, in a self-managed workspace, the landlord) uploads the agreement it chooses; the platform stores and routes files and never certifies legal suitability.
- One open agreement per tenancy, created automatically when a draft tenancy is created.
- Landlord approval before release is required when the property's `approval_authority` is `landlord` in an agency workspace; not when the agency was delegated or in a self-managed workspace.
- Every tenant signs, tracked separately with the version signed; landlord and named other parties can be added at release.
- A draft tenancy can be activated only when its agreement is `completed`; a draft with uploaded files is cancelled rather than deleted.
- Status model: the blueprint's eight statuses plus `cancelled`. A new unsigned version resets every signer.
- Tables: `agreements`, `agreement_files` (immutable, no DELETE grant), `agreement_signers`, `agreement_events` (append-only), `notification_log` (no message body or address).
- New permissions: `agreements.view`, `agreements.manage`, `agreements.approve`, `agreements.sign`.
- Files: unsigned and executed PDF or DOCX, signed copies PDF, JPEG or PNG, at most 20 MiB; content type sniffed; stored in a separate private documents bucket never behind CloudFront.
- Malware scanning with GuardDuty Malware Protection for S3; only `clean` files are downloadable. Product details must be checked against AWS documentation during planning.
- Notifications: basic transactional email through Amazon SES plus in-app "Action needed" cards.
- Retention proposal: completed agreements kept until 6 years after the tenancy ends; cancelled agreement files purged after 180 days.
- E-signature is out of scope (sub-project 10).

Feeds: [[Agreement workflow]], [[Rental lifecycle]], [[Roles and permissions]], [[Product roadmap]].
