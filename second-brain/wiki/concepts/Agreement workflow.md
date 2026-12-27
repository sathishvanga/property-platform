---
address: c-000002
type: concept
title: "Agreement workflow"
created: 2026-12-15
updated: 2026-12-15
status: developing
tags:
  - concept
  - property-platform
related:
  - "[[Rental lifecycle]]"
  - "[[Roles and permissions]]"
  - "[[Access enforcement and data isolation]]"
  - "[[Product roadmap]]"
sources:
  - "[[Product blueprint]]"
  - "[[Agreements design]]"
  - "[[Product roadmap design]]"
  - "[[Properties and tenancies design]]"
claim_ids:
  - clm-aw-no-certification
  - clm-aw-status-model
  - clm-aw-landlord-approval-interpretation
  - clm-aw-new-version-resets
  - clm-aw-esign-optional
---

# Agreement workflow

## Core rule

Both the [[Product blueprint]] and the [[Agreements design]] state the same rule: the platform does not come with tenancy agreements organised by country. The agency (and, in the specs, a self-managing landlord) uploads the agreement it chooses; the tenant downloads, signs and re-uploads it to the same tenancy record. The platform stores and routes files and tracks the workflow; it does not certify that an agreement is legally suitable.

Things the platform must not do (blueprint section 8, repeated in the spec): pre-load country templates, choose a contract by country, create legal clauses or claim compliance, silently replace an original or signed upload, or mark an agreement legally valid because a file was uploaded.

## Steps

| Step | Blueprint | Agreements spec |
|---|---|---|
| Terms agreed | Record rent, dates, deposit; no contract generated | Draft tenancy holds rent, dates and notice; deposit recorded in sub-project 6 |
| Upload | Agency uploads unsigned file, identifies jurisdiction and type | Uploader enters title, type, jurisdiction (prefilled), version label, deadline, and confirms responsibility |
| Review and release | Agency checks, obtains landlord approval if required | Landlord approval required when `approval_authority` is `landlord` in an agency workspace |
| Notify | Secure link, name, version, instructions | Email through SES plus "Action needed" card |
| Download and sign | Method set by the agency | Download recorded as an event |
| Re-upload | Uploader, timestamp, file, version recorded | Each tenant uploads to their own signer record |
| Agency review | Accept or request correction with a reason | Per signer: accept or request correction |
| Other signatures | Agency coordinates | Landlord or other parties chosen at release |
| Final copy | Marked complete, history kept | Agency marks an executed copy; tenancy can then be activated |

## Status model

The blueprint lists eight statuses; the spec uses them as `awaiting_agency_upload`, `agency_draft_uploaded`, `awaiting_tenant_signature`, `signed_document_received`, `under_agency_review`, `correction_requested`, `awaiting_other_signature`, `completed`, and adds `cancelled`.

One refinement: the blueprint defines "Signed document received" as "Tenant has re-uploaded a signed copy"; the spec moves to it only when every tenant signer has a current upload.

## Versions and integrity

- Blueprint: each version is a separate immutable record; the tenant can replace a file only by creating a new version; changed terms produce a new version that supersedes the previous draft.
- Spec: `agreement_files` is immutable (`app_user` has INSERT and SELECT, UPDATE only on `scan_status`, no DELETE); a new unsigned version resets every signer, returns the agreement to `agency_draft_uploaded` and requires landlord approval again where required; workflow events are append-only in `agreement_events`.
- Files go to a separate private documents bucket, are malware-scanned (GuardDuty Malware Protection for S3), and are downloadable only when `clean`, through 5-minute presigned links.

## Edge cases from the blueprint

Wrong or unreadable file, unsigned copy, multiple tenants, landlord signature, changed terms, cancellation before completion, and agency-assisted upload. The spec covers each: correction requests, per-signer tracking, extra signers at release, version supersession, cancellation with a reason, and on-behalf uploads with a required reason.

## Retention

The blueprint says retention follows policy. The spec proposes completed agreements kept until 6 years after the tenancy ends and cancelled agreement files purged after 180 days, subject to legal advice.

## Synthesis

- The spec follows the blueprint closely; departures are additions (self-managed landlord as uploader, `cancelled` status, activation gated on completion) rather than removals.
- "Landlord approval where required" is the main interpretive choice: the [[Product roadmap design]] ties it to the existing `approval_authority` flag. The blueprint itself lists "whether landlords must approve every agreement before tenant release" as a decision to confirm.
- E-signature stays optional and later in both: the blueprint says it must not replace the re-upload process; the spec puts it in sub-project 10.
