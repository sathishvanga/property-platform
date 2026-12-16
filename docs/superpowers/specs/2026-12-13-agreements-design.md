# Agreements (Sub-project 4) - Design Spec

Status: approved 2026-12-13 (open questions resolved with the proposals, section 12; retention periods remain subject to legal advice before go-live).
Builds on: Foundation, Properties and tenancies, and Self-managing landlords (`2026-12-13-self-managing-landlords-design.md`). Roadmap: `2026-12-13-product-roadmap-design.md`. Source: the blueprint, sections 8, 8.1 and 8.2.

## 1. Core rule

The platform does not come with tenancy agreements organised by country. The agency (or, in a self-managed workspace, the landlord) uploads the agreement document it chooses for the tenancy. The tenant downloads that document, signs it, and uploads the signed copy back to the same tenancy record. The platform stores and routes files and tracks the workflow; it never certifies that an agreement is legally suitable.

The platform must not:

- pre-load country-specific agreement templates;
- choose a contract based on country selection;
- create legal clauses or state that an uploaded agreement complies with local law;
- silently replace the uploader's original file or the tenant's signed upload;
- mark an agreement legally valid merely because a file was uploaded.

## 2. Scope and decisions

| Decision | Choice |
|---|---|
| Where an agreement lives | One open agreement per tenancy, created automatically (status "Awaiting agency upload") when a draft tenancy is created |
| Who uploads the unsigned agreement | Agency admin or staff with `agreements.manage`; the `owner_landlord` in a self-managed workspace |
| Landlord approval before release | Required "where required" (blueprint). Required when the property's `approval_authority` is `landlord` and the workspace is an agency. Not required when the agency was delegated, or in a self-managed workspace |
| Who signs | Every tenant on the tenancy, tracked separately with the version they signed. Optionally the landlord and named other parties, chosen at release |
| Activation | A draft tenancy can be activated only when its agreement is "Completed". Tenancies active before this sub-project are not affected |
| Draft tenancy removal | If the agreement has any uploaded file, the draft is **cancelled** (new tenancy status `cancelled`, kept for history) instead of deleted; the agreement is cancelled with the reason. With no files, delete works as today |
| Tenant cannot upload | Staff upload on the tenant's behalf, with a required reason; the record shows who uploaded and for whom |
| E-signature | Out of scope (sub-project 10). The upload, download and re-upload process must keep working without it |
| Notifications | Basic transactional email through Amazon SES for the steps in section 6, plus in-app "Action needed" cards. Preferences, push and SMS are sub-project 7 |
| Malware scanning | Every uploaded file is scanned before anyone can download it (section 7) |
| Agreements on tenancies that were already active | Out of scope; a later "upload executed agreement for records" action can be added |

## 3. Status model

The agreement status uses the blueprint's eight statuses, plus `cancelled`:

| Status | Meaning | Next |
|---|---|---|
| `awaiting_agency_upload` | No agreement file supplied yet | Upload unsigned file |
| `agency_draft_uploaded` | A file is uploaded but not released. Shows "Waiting for landlord approval" when approval is required and not yet given | Landlord approves (if required), then release; or upload a new version |
| `awaiting_tenant_signature` | Released: tenants can download and sign | Each tenant uploads a signed copy |
| `signed_document_received` | Every tenant signer has uploaded a signed copy | Agency starts review |
| `under_agency_review` | The agency is checking the returned files | Accept each, or request a correction |
| `correction_requested` | At least one signer was asked to re-upload, with a reason | That signer uploads a new version (back to `signed_document_received` when all tenant signers have a current upload) |
| `awaiting_other_signature` | All tenant copies accepted; landlord or other signatures outstanding | Agency uploads or records them |
| `completed` | The agency marked a final executed copy; available to authorised parties | Terminal |
| `cancelled` | Closed before completion, with a reason | Terminal |

Rules:

- A new unsigned version can be uploaded at any status before `completed` (terms changed). It records that it supersedes the previous one, resets every signer to "awaiting", sends the agreement back to `agency_draft_uploaded`, and requires landlord approval again where required. Earlier versions and signed copies stay in history, marked as signed against the earlier version.
- "Completed" requires choosing the executed copy: upload a new file, or mark an already accepted file as the executed copy.
- Status changes run in one transaction with a row lock on the agreement (lock order: property, tenancy, agreement, matching the order fixed in sub-project 2's final review).

## 4. Data model

All tables are agency-owned: `agency_id`, composite foreign keys including `agency_id`, RLS policy `agency_isolation` enabled and forced, least-privilege grants to `app_user`.

| Table | Columns | Notes |
|---|---|---|
| `agreements` | `id`, `agency_id`, `tenancy_id`, `status`, `title` (max 200), `document_type` (`tenancy_agreement`/`addendum`/`other`), `jurisdiction` (defaults from the property, confirmed by the uploader; metadata only), `signing_deadline` (nullable date), `landlord_approval_required` (bool, fixed at creation), `landlord_approved_at`, `landlord_approved_by`, `responsibility_confirmed_at`, `responsibility_confirmed_by`, `released_at`, `completed_at`, `executed_file_id`, `cancelled_at`, `cancel_reason`, timestamps | Partial unique index: one agreement per tenancy where status is not `cancelled` |
| `agreement_files` | `id`, `agency_id`, `agreement_id`, `kind` (`unsigned`/`signed`/`executed`), `version_no` (per agreement and kind), `supersedes_file_id`, `signed_against_file_id` (for signed copies), `signer_id` (for signed copies), `uploaded_by`, `uploaded_on_behalf_of_signer_id`, `on_behalf_reason`, `object_key`, `display_filename` (sanitised, display only), `content_type`, `size_bytes`, `sha256`, `scan_status` (`pending`/`clean`/`infected`/`failed`), `created_at` | Immutable: `app_user` has INSERT and SELECT, and UPDATE on `scan_status` only (column grant); no DELETE. Object keys built only from server ids |
| `agreement_signers` | `id`, `agency_id`, `agreement_id`, `party` (`tenant`/`landlord`/`other`), `tenancy_tenant_id` (for tenants), `user_id` (nullable), `label` (for other parties, max 120), `status` (`awaiting`/`received`/`accepted`/`correction_requested`), `current_file_id`, `correction_reason`, `accepted_at`, `accepted_by` | Created at release: one per tenant on the tenancy, plus the chosen landlord and other parties |
| `agreement_events` | `id`, `agency_id`, `agreement_id`, `actor_user_id`, `action`, `file_id`, `signer_id`, `reason`, `created_at` | Append-only workflow history (blueprint: "keep document content separate from workflow metadata and audit events"). INSERT and SELECT only |
| `notification_log` | `id`, `agency_id`, `recipient_user_id`, `type`, `status` (`sent`/`failed`/`skipped`), `provider_message_id`, `created_at` | No message body, subject or email address stored |
| `tenancies.status` | Adds `cancelled` | Status trigger from sub-project 2 extended: `draft` to `cancelled` allowed |

Events recorded in `agreement_events`: `upload_unsigned`, `landlord_approve`, `release`, `download` (who downloaded which file), `upload_signed`, `start_review`, `accept`, `request_correction`, `upload_other_signature`, `complete`, `cancel`. Matching audit actions (`agreement.*`) carry ids and statuses only, never names, file names or free text.

## 5. Permissions

New permission keys: `agreements.view`, `agreements.manage`, `agreements.approve`, `agreements.sign`.

| Capability | Agency admin / staff | Landlord (agency workspace) | Owner landlord (self-managed) | Tenant |
|---|---|---|---|---|
| View agreement status and history | Yes | Own property | Yes | Own tenancy |
| Upload unsigned, release, review, request correction, complete, cancel | Yes (`manage`) | No | Yes | No |
| Approve before release (where required) | No | Yes, landlord of the property (`approve`) | Not needed | No |
| Download unsigned (released) | Yes | Own property | Yes | Own tenancy |
| Download unsigned before release | Yes | Only when their approval is required | Yes | No |
| Upload signed copy | On behalf of a signer, with a reason | When they are a landlord signer | When they are a landlord signer | Own signer record only |
| See signed copies | All | All for own property | All | Their own signed uploads only |
| Download executed copy | Yes | Own property | Yes | Own tenancy |

Per-record access follows sub-project 2: unknown id and someone else's record both return `404`.

## 6. Flows

1. **Terms agreed.** The draft tenancy already holds rent, dates and notice. A deposit amount is recorded in sub-project 6; until then terms live in the document.
2. **Upload.** The uploader picks the file and enters title, document type, jurisdiction (prefilled from the property), version label and optional signing deadline. They tick "I confirm we are responsible for choosing a suitable agreement for this tenancy" (recorded). They can preview it before release. Status `agency_draft_uploaded`. If landlord approval is required, the landlord gets an email and an "Action needed" card.
3. **Landlord approval** (where required). The landlord downloads and approves (`landlord_approve`), or tells the agency outside the app what to change. The agency then uploads a new version.
4. **Release.** The agency chooses whether the landlord and other parties must also sign, then releases. Signers are created; status `awaiting_tenant_signature`. Each tenant with an account gets an email and an "Action needed" card with the document name, version, instructions and deadline. Tenants without an account (invite rows) are listed for staff, who can upload on their behalf.
5. **Download and sign.** The tenant downloads (recorded), signs by the method the agency instructed, and uploads the signed copy to their signer record. The screen explains that uploading is not the same as the agency confirming the agreement is complete.
6. **Signed copy received.** When every tenant signer has a current upload, status `signed_document_received`; the agency gets an email.
7. **Agency review.** The agency starts review (`under_agency_review`, the tenant sees "Under review"). For each signed copy: accept, or request a correction with a reason (wrong file, unreadable, unsigned or partly signed). The tenant gets an email and re-uploads; nothing is overwritten.
8. **Other signatures.** When all tenant copies are accepted and other signers exist, status `awaiting_other_signature`. The landlord uploads their signed copy, or the agency uploads one on behalf of a party, with a reason.
9. **Completed.** The agency marks the executed copy. Status `completed`; tenants, landlords and the agency can download it; tenants and landlords get an email. The draft tenancy can now be activated.

Cancellation: the agency can cancel with a reason at any status before `completed`. Removing a draft tenancy cancels its agreement automatically (section 2). Files are kept per section 8.

## 7. Files, storage and scanning

- **Formats.** Unsigned and executed: PDF or DOCX. Signed copies: PDF, JPEG or PNG. Proposal, to confirm.
- **Size.** At most 20 MiB per file. Proposal, to confirm.
- **Checks.** Content type is sniffed from the file bytes, not trusted from the browser. The file name is sanitised and stored for display only. The SHA-256 is recorded.
- **Storage.** A new private S3 bucket for documents, separate from the media bucket and never behind CloudFront. Block public access, encryption at rest, TLS only. The app's task role can put and get objects but not delete them; only the retention job's role can delete.
- **Upload path.** As for photos: browser to S3 by presigned POST into an `incoming/` prefix, then a confirm call. The API never trusts client-supplied keys.
- **Scanning.** Amazon GuardDuty Malware Protection for S3 scans each new object. The app reads the scan result tag and stores `scan_status`. A file can be downloaded only when `clean`; `infected` files are never served, and the uploader sees "This file could not be accepted". Product details (tag names and values, eu-west-2 availability, pricing) must be checked against AWS documentation during planning. Locally and in tests, a fake scanner marks files clean, except the EICAR test string, which is marked infected.
- **Downloads.** Presigned GET URLs valid for 5 minutes, with `Content-Disposition: attachment` and the sanitised name, issued only after a permission check. Each issue is recorded as a `download` event.

## 8. Retention and erasure

Proposals, to be confirmed with legal advice for the launch jurisdiction:

- Completed agreements and all their files: kept until 6 years after the tenancy ends (the usual UK limitation period for contract claims), then purged by the daily maintenance job. When a draft tenancy is cancelled after its agreement completed, the agreement stays completed and is kept until 6 years after the cancellation.
- Cancelled agreements: files purged 180 days after cancellation, matching unsuccessful applications.
- Erasure: a person who is a signer on an agreement still inside its retention period cannot be fully erased. The erase screen gives the plain-words reason "A signed agreement must be kept until <date>". Their profile data outside the agreement is still erasable, without changing any stored file.

## 9. API

| Method | Path | Permission |
|---|---|---|
| GET | `/api/v1/tenancies/{id}/agreement` | `agreements.view` + per-record access |
| POST | `/api/v1/agreements/{id}/files/presign` | depends on file kind: `manage`, or `sign` for own signer |
| POST | `/api/v1/agreements/{id}/files` | confirm an upload (kind, metadata, signer, on-behalf reason) |
| GET | `/api/v1/agreements/{id}/files/{file_id}/download` | per section 5; returns a short-lived URL |
| POST | `/api/v1/agreements/{id}/approve` | `agreements.approve`, landlord of the property, approval required |
| POST | `/api/v1/agreements/{id}/release` | `agreements.manage`; body: extra signers |
| POST | `/api/v1/agreements/{id}/review` | `agreements.manage` (start review) |
| POST | `/api/v1/agreements/{id}/signers/{signer_id}/accept` | `agreements.manage` |
| POST | `/api/v1/agreements/{id}/signers/{signer_id}/correction` | `agreements.manage`; body: reason |
| POST | `/api/v1/agreements/{id}/complete` | `agreements.manage`; body: executed file |
| POST | `/api/v1/agreements/{id}/cancel` | `agreements.manage`; body: reason |
| GET | `/api/v1/agreements/{id}/events` | `agreements.view` + per-record access (tenants see events about their own records only) |
| GET | `/api/v1/agreements?status=` | `agreements.view`; agency list of agreements awaiting action |

Errors follow the platform conventions: `409` with a plain-words reason for a wrong status, `422` for validation, `404` for unknown or another person's records. Every route joins the isolation matrix and the route coverage test.

## 10. Frontend

| Screen | Content |
|---|---|
| Tenancy detail (agency and owner landlord) | Agreement card: status with the blueprint label, steps, signer list with per-signer status, actions for the current step, version history and event timeline |
| Upload dialog | File, title, type, jurisdiction, version label, deadline, responsibility checkbox, preview after upload, scanning progress |
| Landlord property view | Agreement status per tenancy; "Approve agreement" when required; download |
| My tenancy (tenant) | "Your agreement" section: what to do now, download, upload signed copy with progress and receipt, status ("Received", "Under review", "Correction needed: <reason>", "Completed"), download the executed copy |
| Agency dashboard | Agreements awaiting upload, approval, tenant signature, review or completion |
| Activate tenancy | Disabled until the agreement is completed, with the reason |

## 11. Testing

From the blueprint's checklist:

- Role and per-record permission tests for every action in section 5; cross-agency and cross-workspace isolation via the matrix.
- Agency upload, tenant download and signed re-upload; landlord approval where required and skipped where not.
- Wrong, corrupted, oversized and infected files (EICAR via the fake scanner); content-type spoofing.
- Version history and no silent overwrite: new unsigned versions reset signers; earlier files stay downloadable to authorised users.
- Several tenants and extra signatures; on-behalf uploads record who and why.
- Activation refused until completed; draft cancel instead of delete when files exist.
- Audit trail, events, notification log entries and access revocation (a removed tenant loses access).
- Database: immutability grants (no UPDATE except `scan_status`, no DELETE), RLS, migrations as the non-superuser owner.
- Accessibility and mobile layout of the upload and status screens.

## 12. Review decisions (2026-12-13)

Resolved with the proposals: unsigned and executed files PDF or DOCX, signed copies PDF, JPEG or PNG, 20 MiB limit; retention as section 8 (subject to legal advice before go-live); DOCX allowed for the unsigned agreement; the landlord signature is offered at release.

Original questions:

1. Accepted file formats and the 20 MiB limit (section 7).
2. Retention periods (section 8), subject to legal advice.
3. Should DOCX be allowed for the unsigned agreement, or PDF only (simpler to preview, cannot carry macros)?
4. Is a landlord signature common enough to offer at release, or should it be "other party" only?
