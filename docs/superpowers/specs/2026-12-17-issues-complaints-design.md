# Issues and complaints (sub-project 8a) - design

Status: draft by the assistant on 2026-12-17, pending owner review. Every choice the owner has not already made is marked "Decision (recommended)" with the reason and the alternative, so each can be reversed in review.

Builds on: `2026-12-11-foundation-design.md`, `2026-12-12-properties-tenancies-design.md`, `2026-12-13-self-managing-landlords-design.md`, `2026-12-15-landlord-own-properties-design.md`, `2026-12-16-public-marketplace-design.md`, `2026-12-16-viewings-design.md`, `2026-12-13-agreements-design.md` (4) and `2026-12-17-messages-notifications-design.md` (7a). All their rules apply unless this spec changes them explicitly. Implementation starts only after the messages branch is merged to `main`: this sub-project adds notification types to the shared notification service from 7a, reuses the private document bucket, presigned upload and confirm pattern and malware scanning from 4, the image cleaning from 2, and migration 0017 follows 0016.

## 1. Purpose and core rule

A tenant can report a problem with their home, with photographs or other evidence, get a reference number, and follow what the landlord or agency records about it until it is resolved. Separately, a tenant can raise a formal complaint and follow it to an outcome, while the people handling it keep internal notes the tenant does not see.

Core rule: issue reporting is a communication and record-keeping workflow. The platform records the description, evidence, management notes, progress, status and completion evidence only. It never offers, books, dispatches, rates or pays technicians or contractors, and no contractor ever has an account. Landlords and agencies arrange their own help outside the platform.

Blueprint basis (`property_management_platform_updated_agreement_workflow.pdf`, version 2.0):

- Change summary and section 2: "No technician marketplace: landlords/agencies arrange their own external technicians. The app only records issues, updates, evidence and status." Excluded: "No technician, electrician, plumber, builder or contractor accounts." "No contractor directory, marketplace, booking, dispatch or contractor payments." "No platform-supplied maintenance workforce."
- Section 2, issue management boundary: "The tenant reports an issue. The landlord or agency reviews it, arranges its own external solution and updates the issue status. The platform records the description, evidence, management notes, progress and completion evidence only."
- Section 2, included: "Tenant issue reporting, complaint handling and status updates."
- Section 3, capabilities: "Submit issue: Landlord: Normally manage; Tenant: Yes; Agency: Yes, for managed property." "Update issue status: Landlord: Yes; Tenant: No; Agency: Yes, if authorised." Permission model: "Agency staff permissions can be divided into applications, agreements, finance, inspections, complaints and reporting." Navigation: landlord "Issues; Complaints", tenant "Report an Issue; Complaints", agency "Issues; Complaints".
- Section 4, landlord dashboard: "Open issues by status and priority; open complaints." Property profile: "issue history". Landlord actions: "Review complaints and issue updates; arrange external technicians independently."
- Section 5, tenant dashboard: "Issue and complaint status, messages and outstanding requests." Other tenant actions: "Submit issues with photographs or other evidence." "Raise a complaint and follow its status."
- Section 6, agency dashboard: "Open issues, complaints and tasks requiring action." Capabilities: "Manage rent records, inspections, issues, complaints and communications."
- Section 11: the tenant issue journey (8 steps), the seven suggested status values, and the complaint rules: "Separate formal complaint submission from routine issue reporting." "Record complaint category, date, handler and response deadline where applicable." "Keep internal notes separate from information visible to the tenant." "Record responses, escalation, outcome and closure." "Apply confidentiality and retention controls."
- Section 12: "Rent reminders, inspection notices and issue updates." "User notification preferences and delivery status."
- Section 13: "Role-based and property-level access enforced on the server." "Secure document storage, malware scanning and signed download links." "Audit logs for document access, uploads, downloads, approvals and status changes." The platform holds "photographs"; "Collect only information needed for a clear purpose." "Set retention schedules by data type and jurisdiction."
- Section 14: "Issue / Complaint: Description, priority, attachments, status, handler and timeline." File storage: "Agreement versions, reports and photo evidence."
- Section 16, MVP must-have: "Issue reporting and landlord/agency status updates." Testing checklist: "Role and property-level permission tests." "Cross-tenant and cross-agency data isolation tests." "Wrong file, corrupted file, oversized file and malware handling tests." "Audit trail, notifications and access revocation tests." "Accessibility, mobile usability".
- Section 17: tenant access to "issue reporting should remain free"; KPI "issue first-response time and complaint closure".
- Roadmap row 8 and section 2 boundaries (maintenance: records only; privacy: collect only what a purpose needs).

Approved exceptions relied on here: the owner workspace (the owner is the managing side of their own workspace, as the agency is of its own). No other feature beyond the blueprint is added.

## 2. Split: 8a and 8b

Roadmap row 8 holds three features of different weight: issues, complaints, and inspections with monthly summaries. Inspections alone (schedules, room-by-room observations, photographs, meter readings, immutable report versions, tenant acknowledgement, follow-up actions, a monthly summary job) are as large as issues and complaints together. Built together they exceed the 12 task budget, so the row is split:

| Part | Content | Why here |
|---|---|---|
| **8a (this spec)** | Tenant issue reporting with evidence, the blueprint's issue status model and timeline, landlord and agency updates; formal complaints with handler, deadline, responses, internal notes, escalation, outcome and closure; the shared evidence file pipeline (scan, metadata stripping, thumbnails); notification types; dashboard counts; retention and erasure | Issue reporting is an MVP must-have (blueprint section 16, roadmap section 4). Complaints share the same shape (reference, timeline, evidence, handler) and close the "complaints get internal notes in 8" item left by 7a |
| **8b (later spec, outline in `8b-outline.md`)** | Inspection scheduling and notices, inspection records with room-by-room observations and photographs, meter readings, immutable report versions, sharing and tenant acknowledgement, follow-up actions, monthly summaries, dashboard "upcoming and overdue inspections" | Not an MVP must-have. Reuses the evidence pipeline from 8a. Needs owner decisions on schedule configuration, entry-notice wording and the monthly summary delivery |

## 3. Decisions

The owner has made no issue- or complaint-specific decisions yet. The assistant took the following, each recommended:

| # | Decision (recommended) | Why | Alternative |
|---|---|---|---|
| D1 | An issue belongs to one property and, when reported by or for a tenant, to one tenancy on it. Tenants report on their own **active** tenancy only. The managing side (holders of `issues.manage`: agency admins and staff, or the owner in a self-managed workspace) can also record an issue on any property in the workspace, with or without a tenancy (for example a tenant who phoned, or a fault found at a vacant property). | Section 11 step 1: "Tenant selects the property and issue category". Section 3: agency "Yes, for managed property". A draft tenancy has no occupant yet, so there is nothing to report. | Allow reports on draft tenancies too: the people on them do not live there yet. |
| D2 | Landlords in an agency workspace do not submit issues in 8a. They see every issue on their properties and may add updates and change the status (with `issues.update`). Co-owners in a self-managed workspace (role `landlord`) get the same on the properties they co-own. | Section 3 says landlords "Normally manage" for submit and "Yes" for update status; section 4: "Review complaints and issue updates". Open question 13.1 asks whether a landlord should also be able to report. | Landlords view only: contradicts the blueprint's "Update issue status: Landlord: Yes". |
| D3 | The issue status model is exactly the blueprint's seven values: `submitted`, `under_review`, `action_being_arranged`, `in_progress`, `awaiting_completion`, `resolved`, `reopened`. A new issue is `submitted`. Updaters may move an issue to any of `under_review`, `action_being_arranged`, `in_progress`, `awaiting_completion` or `resolved` from any status other than the same one. `reopened` is reachable only from `resolved`, by a tenant of the tenancy or an updater. Nothing returns to `submitted`. | Section 11 lists the statuses as suggested values with meanings but no fixed order; real repairs skip steps. A strict linear order would force meaningless clicks. | A strict linear order: fewer states to reason about but does not fit how repairs happen. |
| D4 | Marking an issue `resolved` requires a completion note (1 to 5,000 characters) and allows completion evidence. Reopening requires a reason. There is no time limit on reopening while the tenancy is active. | Section 2: "completion evidence"; section 11 step 8: resolved "when the responsible landlord/agency confirms completion"; "Reopened: Tenant or manager has reported that the issue remains unresolved". | A reopen window (for example 30 days): not in the blueprint; open question 13.5. |
| D5 | Every issue update is visible to everyone who can see the issue: tenants of its tenancy, landlords of its property and the managing side. Issues have no internal notes in 8a. | Section 11 step 7: "Tenant receives relevant updates and can see the issue timeline". The blueprint asks for internal notes on complaints only. | Internal notes on issues too: not in the blueprint; open question 13.4. |
| D6 | Priority (`low`, `normal`, `high`, `urgent`, default `normal`) is set by updaters, not by the tenant. | Section 14 lists priority; section 4 wants issues "by status and priority". Letting reporters choose tends to make everything urgent; the person arranging the response judges it. | Tenant-chosen urgency: open question 13.6 (together with emergency guidance). |
| D7 | An issue may have a handler: one managing-side member, set and changed by the managing side. Unassigned is allowed. | Section 14: Issue / Complaint holds "handler". A handler also lets update emails go to one person instead of every staff member (D17). | No handler on issues (complaints only): the data model names it for both. |
| D8 | Issue categories are a fixed list in 8a: Plumbing and water, Heating and hot water, Electrical, Gas, Appliances, Damp and mould, Doors, windows and locks, Roof and structure, Pests, Outside areas, Other. | Section 11 step 1 asks for a category but gives no list. A fixed list keeps reporting and dashboard counts consistent across workspaces. | Workspace-defined categories: a settings screen not in the blueprint. List to confirm: open question 13.3. |
| D9 | Reference numbers per workspace, sequential, shown as `ISS-00042` for issues and `CMP-00007` for complaints, from a per-workspace counter table. | Section 11 step 3: "The system creates a reference number and confirms receipt." Per-workspace numbers do not reveal another workspace's volume and are short enough to read out on the phone. | A global sequence: leaks platform volume to every customer. A random code: harder to say aloud. |
| D10 | Complaints are a separate record type with their own route, form, statuses and numbering, never an issue category. | Section 11: "Separate formal complaint submission from routine issue reporting." | One "case" table with a type flag: mixes two audiences and two confidentiality rules. |
| D11 | Complaint status model (the blueprint gives none): `submitted`, `acknowledged`, `under_investigation`, `escalated`, `closed`. Closing requires an outcome (`upheld`, `partly_upheld`, `not_upheld`, `withdrawn`) and a final response to the complainant. A closed complaint cannot be reopened in 8a. | Section 11: "Record responses, escalation, outcome and closure." The five statuses are the fewest that record each of those steps. | Free-text status, or a reopen step: open question 13.7. |
| D12 | Who raises a complaint: a tenant on their own active tenancy. The managing side can record a complaint on a tenant's behalf (received by phone, email or letter) with the date it was received, on an active or ended tenancy. | Section 5: tenants "Raise a complaint and follow its status"; section 11: "Record complaint category, date". Complaints from former tenants usually arrive by other channels and the managing side records them. | Let former tenants raise complaints themselves for a period: open question 13.8. |
| D13 | A complaint is visible in full only to its complainant and the managing side. Co-tenants on the same tenancy do not see it. | Section 11: "Apply confidentiality". A complaint is personal; a household shares a home, not every grievance. | Visible to every tenant on the tenancy, like issues: weaker confidentiality. |
| D14 | Landlords of the property see a complaint **summary** only: reference, category, status, received date, response deadline, whether it is overdue, outcome and closed date. They never see the description, the shared responses, evidence or internal notes. | Section 4 lets landlords "Review complaints" and see "open complaints" on their dashboard; section 11 asks for confidentiality controls. The complaint may concern the landlord, or contain personal details the landlord has no need for. | Landlords see the shared thread too: open question 13.2. |
| D15 | Internal notes on complaints: written by the managing side, visible to the managing side only, shown in the same timeline with a clear "Internal note" marker, never sent to the complainant or the landlord in any response, email or export. Evidence attached to an internal note is internal too. | Section 11: "Keep internal notes separate from information visible to the tenant." The 7a spec deferred internal notes to 8. | A separate notes tab: the same rule with a less readable history. |
| D16 | Complaint handler and response deadline are optional fields set by the managing side. No default deadline is calculated. A complaint past its deadline and not closed shows "Overdue" in lists and on dashboards. No reminder emails in 8a. | Section 11: "handler and response deadline where applicable". A default period depends on each agency's own complaints procedure and its redress scheme rules, which the blueprint does not state. Reminders need a scheduled job. | A default period per workspace, or daily reminder emails: open questions 13.7 and 13.14. |
| D17 | Notifications go through the shared service from 7a, with two new categories, `issues` and `complaints`, each with its own email switch. Emails name the reference and address only, never descriptions, notes or responses. | Section 12: "issue updates" and "User notification preferences". A tenant may want routine repair updates off but complaint responses on. Same personal-content rule as 7a D12. | One `issues` category for both (the 7a spec listed only `issues`): coarser. |
| D18 | Evidence files (photographs and PDFs) go into the existing private document bucket under one new prefix `evidence/`, scanned by GuardDuty like `agreements/` and `messages/`, served by 5-minute presigned links after a permission check. One table, `evidence_files`, serves issues and complaints (and 8b inspections later). | Section 13: "Secure document storage, malware scanning and signed download links." One prefix keeps the GuardDuty protection plan change to a single entry. | A new bucket, or a prefix per record type: more infrastructure for the same controls. |
| D19 | Every image is cleaned on confirm: decoded with the listing-photo safeguards (formats, 40 megapixel limit, no animation), rotated by its orientation tag, converted to sRGB, and re-encoded without any metadata: no GPS location, device make or model, capture time or embedded thumbnail. JPEG and WebP inputs are stored as JPEG (quality 90), PNG as PNG; the long edge is capped at 4,096 pixels. A 400 pixel WebP thumbnail is stored alongside. Only the cleaned bytes are stored and hashed; the original upload is never kept. PDFs are stored as uploaded. | Section 13: "Collect only information needed for a clear purpose." Phone photos carry the home's GPS position and device details, which no purpose here needs: the property address is already on the record. Full detail is kept for evidence (no 1,600 pixel cap as for listings). Thumbnails make the timeline usable on a phone. | Store originals as uploaded (as 7a message attachments do): keeps location data the platform does not need. Keep the capture time from the photo: device clocks are unverified, and the upload time is recorded by the server; 8b decides for inspection photos. |
| D20 | Up to 5 files per report or update, at most 50 files per issue or complaint, 10 MiB each, JPEG, PNG, WebP or PDF. | Same per-entry limit and size as 7a attachments; the per-record cap bounds storage and abuse. Video is not supported (no scanning size budget, no preview); open question 13.9. | Larger limits or video: more storage and scanning cost; to confirm. |
| D21 | Issue and complaint text is a record: descriptions and updates are never edited or deleted by users, only blanked by retention. Reopening, correcting or adding information is a new update. | Same no-silent-change rule as agreement events and 7a messages; the history may matter in a dispute. | Edit within a short window: not in the blueprint. |
| D22 | Tenants lose the ability to report, comment or reopen when their tenancy ends, but keep read access to the issues of their tenancy until retention ends. The managing side and landlords can keep updating open issues after the tenancy ends, and on archived properties. No new issues on archived properties. | Matches the agreements resolver (former tenants still see their tenancy's records) and lets an issue open at move-out still be resolved. | Close every open issue when the tenancy ends: loses the record of how it was resolved. |
| D23 | Rate limits: `PP_CASE_RATE_PER_HOUR` (default 10) new issues and complaints per user per hour, `PP_CASE_UPDATE_RATE_PER_HOUR` (default 60) updates, counted in Redis after commit like the 7a message limit; plus the existing per-IP limit. | Stops a misused account flooding the managing side and the email channel. | No limit. |
| D24 | Staff permissions: every agency admin and staff member holds `issues.manage` and `complaints.manage` until granular staff permissions are built (sub-project 10). | Section 3 says staff permissions "can be divided into ... inspections, complaints", and roadmap row 10 holds "landlord-granted granular agency permissions". Splitting now would be guessed without the sub-project 10 design. | A separate complaints role now: open question 13.13. |

## 4. Scope

In scope (8a):

1. Migration 0017: tables `record_counters`, `issues`, `issue_updates`, `complaints`, `complaint_updates`, `evidence_files`; guards; row-level security; grants; permissions 33 to 39 with role grants; `notifications` and `notification_preferences` category and target checks widened.
2. Evidence pipeline (`app/evidence/`): presign, confirm (sniff, clean images, thumbnail, hash, store under `evidence/`, scan), link on create or update, download, thumbnail, staging clean-up. Infra: `evidence/` added to the GuardDuty protected prefixes and the app role's object permissions.
3. Issues API: report, record on behalf, list with filters, detail, timeline, update with optional status change, reopen, priority and handler, summary counts.
4. Complaints API: raise, record on behalf, list with filters, detail per audience, timeline per audience, shared responses and internal notes, status changes, handler and deadline, escalation, close with outcome, summary counts.
5. Notification types on the 7a service (section 9), categories `issues` and `complaints`, titles and email composers.
6. Audit, erasure and retention for issues, complaints, updates and evidence.
7. App frontend: `/issues`, `/issues/new`, `/issues/:id`, `/complaints`, `/complaints/new`, `/complaints/:id`; issue and complaint cards on Home, tenancy detail, property detail and My tenancy; notification settings switches; navigation changes.

Out of scope for 8a: inspections and monthly summaries (8b); anything to do with contractors (section 14); internal notes on issues; landlord issue reporting; tenant-chosen priority; video evidence; deadline reminder emails; issue or complaint exports and reports (blueprint section 6 "portfolio reports" belong to a later reporting sub-project); activity timeline entries (7b reads issue events once both exist); linking issues to conversations; cleaning metadata from 7a message attachments (follow-up noted in section 13.15).

## 5. Data model (migration `0017_issues_complaints`)

Agency-owned tables follow the Foundation rules: `agency_id`, row-level security enabled and forced with the `agency_isolation` policy (`USING` and `WITH CHECK` on `app.agency_id`, as in 0015 and 0016), composite foreign keys that include `agency_id`, `timestamptz` timestamps, least-privilege grants to `app_user`.

### 5.1 `record_counters`

`agency_id` uuid not null references `agencies`; `kind` text not null `CHECK (kind IN ('issue', 'complaint'))` (8b widens); `last_value` integer not null `CHECK (last_value >= 1)`; primary key (`agency_id`, `kind`). The next reference is taken inside the creating transaction with `INSERT ... ON CONFLICT (agency_id, kind) DO UPDATE SET last_value = record_counters.last_value + 1 RETURNING last_value`, which serialises concurrent reports in one workspace on that row. Grants: `SELECT, INSERT, UPDATE (last_value)`. No `DELETE`.

### 5.2 `issues`

| Column | Type and rule |
|---|---|
| `id` | uuid primary key, `gen_random_uuid()` |
| `agency_id` | uuid not null, references `agencies` |
| `reference_no` | integer not null; `UNIQUE (agency_id, reference_no)` |
| `property_id` | uuid not null; composite foreign key (`agency_id`, `property_id`) to `properties` |
| `tenancy_id` | uuid, nullable; composite foreign key (`agency_id`, `tenancy_id`) to `tenancies` |
| `category` | text not null, `CHECK (category IN ('plumbing', 'heating', 'electrical', 'gas', 'appliances', 'damp_mould', 'doors_windows_locks', 'roof_structure', 'pests', 'outside', 'other'))` |
| `title` | text not null, `char_length` 1 to 120 while not purged; `''` once purged |
| `description` | text not null, `char_length` 1 to 5,000 while not purged; `''` once purged |
| `status` | text not null default `submitted`, the seven values of D3 |
| `priority` | text not null default `normal`, `CHECK (priority IN ('low', 'normal', 'high', 'urgent'))` |
| `handler_user_id` | uuid, nullable, references `users` |
| `reported_by` | uuid not null, references `users` |
| `first_response_at` | timestamptz, nullable (first update by an updater; section 17 KPI "issue first-response time") |
| `resolved_at` | timestamptz, nullable (set on `resolved`, cleared on `reopened`) |
| `last_activity_at` | timestamptz not null |
| `purged_at` | timestamptz, nullable |
| `created_at`, `updated_at` | timestamptz not null default `now()` |

Constraints: `UNIQUE (agency_id, id)`; `issues_text_purge`: `(purged_at IS NULL AND char_length(title) BETWEEN 1 AND 120 AND char_length(description) BETWEEN 1 AND 5000) OR (purged_at IS NOT NULL AND title = '' AND description = '')`; `issues_resolved_at`: `(status = 'resolved') = (resolved_at IS NOT NULL)`. The service checks that `tenancy_id`, when set, belongs to `property_id`.

Indexes: (`agency_id`, `status`, `priority`); (`property_id`, `created_at DESC`); (`tenancy_id`); (`handler_user_id`) where status is not `resolved`.

Guard trigger `issues_guard` (same shape as `messages_guard`): `title` and `description` change only to `''` together with setting `purged_at`; `purged_at` is final; `status` never changes to `submitted`; `status` changes to `reopened` only from `resolved`; `reference_no`, `property_id`, `tenancy_id`, `reported_by` and `created_at` never change (also enforced by column grants).

Grants: `SELECT, INSERT`, and `UPDATE (status, priority, handler_user_id, first_response_at, resolved_at, last_activity_at, title, description, purged_at, updated_at)`. No `DELETE`.

### 5.3 `issue_updates`

| Column | Type and rule |
|---|---|
| `id` | uuid primary key |
| `agency_id` | uuid not null |
| `issue_id` | uuid not null; composite foreign key to `issues` |
| `author_user_id` | uuid not null, references `users` |
| `kind` | text not null, `CHECK (kind IN ('reported', 'comment', 'status_change', 'priority_change', 'handler_change'))` |
| `from_status`, `to_status` | text, nullable; both set exactly when `kind = 'status_change'` (also set on `reported`: null to `submitted`) |
| `priority` | text, nullable; set exactly when `kind = 'priority_change'` |
| `handler_user_id` | uuid, nullable, references `users`; meaningful only for `handler_change` (null means unassigned) |
| `body` | text not null default `''`; 0 to 5,000 characters; required (1 or more) for `comment`, for a status change to `resolved` or `reopened`, and empty for `reported` (the description lives on the issue) |
| `blanked_at` | timestamptz, nullable (retention) |
| `created_at` | timestamptz not null default `now()` |

Constraints: `UNIQUE (agency_id, id)`; kind-field consistency checks as listed. Index (`issue_id`, `created_at`). Guard trigger `issue_updates_guard`: an update may only set `blanked_at` (once) and `body = ''`. Grants: `SELECT, INSERT, UPDATE (body, blanked_at)`. No `DELETE`.

### 5.4 `complaints`

| Column | Type and rule |
|---|---|
| `id` | uuid primary key |
| `agency_id` | uuid not null, references `agencies` |
| `reference_no` | integer not null; `UNIQUE (agency_id, reference_no)` |
| `property_id` | uuid not null; composite foreign key to `properties` |
| `tenancy_id` | uuid not null; composite foreign key to `tenancies` |
| `complainant_user_id` | uuid not null, references `users` (a tenant of the tenancy at the time of creation) |
| `recorded_by` | uuid not null, references `users` (the complainant, or the managing-side member who recorded it) |
| `received_on` | date not null (today when raised in the app; chosen, not in the future, when recorded on behalf) |
| `category` | text not null, `CHECK (category IN ('service', 'repairs_handling', 'communication', 'staff_conduct', 'fees_charges', 'deposit', 'other'))` |
| `title` | text, 1 to 120 characters while not purged |
| `description` | text, 1 to 5,000 characters while not purged |
| `status` | text not null default `submitted`, the five values of D11 |
| `handler_user_id` | uuid, nullable, references `users` |
| `response_due_on` | date, nullable |
| `escalated_at` | timestamptz, nullable |
| `outcome` | text, nullable, `CHECK (outcome IN ('upheld', 'partly_upheld', 'not_upheld', 'withdrawn'))` |
| `closed_at` | timestamptz, nullable |
| `last_activity_at` | timestamptz not null |
| `purged_at` | timestamptz, nullable |
| `created_at`, `updated_at` | timestamptz not null default `now()` |

Constraints: `UNIQUE (agency_id, id)`; `complaints_text_purge` as for issues; `complaints_closed`: `(status = 'closed') = (closed_at IS NOT NULL) AND (status = 'closed') = (outcome IS NOT NULL)`; `complaints_escalated`: `status <> 'escalated' OR escalated_at IS NOT NULL`. Indexes: (`agency_id`, `status`); (`property_id`); (`complainant_user_id`); (`response_due_on`) where status is not `closed`.

Guard trigger `complaints_guard`: text changes only to `''` with `purged_at`; `purged_at` final; a `closed` complaint's `status`, `outcome`, `closed_at`, `handler_user_id` and `response_due_on` never change again; `escalated_at` is set once. Grants: `SELECT, INSERT`, `UPDATE (status, handler_user_id, response_due_on, escalated_at, outcome, closed_at, last_activity_at, title, description, purged_at, updated_at)`. No `DELETE`.

### 5.5 `complaint_updates`

As `issue_updates`, with: `complaint_id` (composite foreign key); `kind` `CHECK (kind IN ('submitted', 'response', 'comment', 'internal_note', 'status_change', 'handler_change', 'deadline_change', 'closed'))`; `visibility` text not null `CHECK (visibility IN ('shared', 'internal'))`, with `internal_note` and `handler_change` always `internal` and `submitted`, `response`, `comment`, `status_change`, `deadline_change` and `closed` always `shared`; `from_status`, `to_status`; `response_due_on` date (for `deadline_change`); `outcome` (for `closed`); `handler_user_id` (for `handler_change`); `body` (required for `response`, `comment`, `internal_note`, `closed` (the final response), and a status change to `escalated` (the reason)). `response` is written by the managing side, `comment` by the complainant. Same guard and grants as `issue_updates`.

Decision (recommended): handler changes are internal (the complainant sees "Being handled by the agency", not a staff name). Why: section 11 asks for confidentiality, and staff names add nothing for the complainant. Alternative: show the handler's name to the complainant; open question 13.7.

### 5.6 `evidence_files`

| Column | Type and rule |
|---|---|
| `id` | uuid primary key (server generated before upload) |
| `agency_id` | uuid not null |
| `subject_type` | text not null, `CHECK (subject_type IN ('issue', 'complaint'))` (8b widens to `inspection`) |
| `property_id` | uuid not null; composite foreign key to `properties` (known from presign, also for staged files) |
| `tenancy_id` | uuid, nullable; composite foreign key to `tenancies` |
| `issue_id` | uuid, nullable; composite foreign key to `issues` |
| `complaint_id` | uuid, nullable; composite foreign key to `complaints` |
| `issue_update_id`, `complaint_update_id` | uuid, nullable; composite foreign keys to the update tables |
| `uploaded_by` | uuid not null, references `users` |
| `object_key` | text not null unique (`evidence/{agency_id}/{subject_type}/{file_id}`) |
| `thumb_key` | text, nullable unique (`evidence/{agency_id}/{subject_type}/{file_id}.thumb`; images only) |
| `display_filename` | text not null, at most 200 characters, sanitised with the agreements helper (blanked to `''` at purge) |
| `content_type` | text not null, `CHECK (content_type IN ('application/pdf', 'image/jpeg', 'image/png'))` (the stored, cleaned type) |
| `size_bytes` | bigint not null, 1 to 10,485,760 |
| `width`, `height` | integer, nullable (images) |
| `sha256` | text not null, 64 lower-case hex characters, of the stored bytes |
| `scan_status` | text not null default `pending`: `pending`, `clean`, `infected`, `failed` |
| `purged_at` | timestamptz, nullable |
| `created_at` | timestamptz not null default `now()` |

Constraints: `UNIQUE (agency_id, id)`; `evidence_subject`: `issue_id` and `issue_update_id` only when `subject_type = 'issue'`, `complaint_id` and `complaint_update_id` only when `subject_type = 'complaint'`; an update id is set only together with its record id. The object key is built from server ids only; the subject id is not part of the key, so a staged file needs no rename when it is linked.

Guard trigger `evidence_files_guard` (same shape as `message_attachments_guard`): scan result final once it leaves `pending`; record id and update id each set once (null to a value); `display_filename` changes only to `''` with `purged_at`; `purged_at` final. Indexes: (`issue_id`); (`complaint_id`); partial (`created_at`) where both record ids are null (staging clean-up). Grants: `SELECT, INSERT`, `UPDATE (issue_id, complaint_id, issue_update_id, complaint_update_id, scan_status, display_filename, purged_at)`. No `DELETE`.

### 5.7 Changes to 0016 tables

- `notifications.category` and `notification_preferences.category`: `CHECK (category IN ('agreements', 'messages', 'issues', 'complaints'))`.
- `notifications.target_type`: `CHECK (target_type IN ('agreement', 'conversation', 'issue', 'complaint'))`.
- The downgrade deletes `notifications` and `notification_preferences` rows with the new values first (row-level security lifted for that step as 0016 did), then restores the 0016 checks.

### 5.8 Permissions and roles (same migration)

| Id | Permission | Description | Granted to |
|---|---|---|---|
| 33 | `issues.view` | See issues on your tenancy or your properties | `agency_admin`, `agency_staff`, `owner_landlord`, `landlord`, `tenant` |
| 34 | `issues.report` | Report an issue on your own active tenancy | `tenant` |
| 35 | `issues.update` | Add updates, change status and priority on issues you can see | `agency_admin`, `agency_staff`, `owner_landlord`, `landlord` |
| 36 | `issues.manage` | Act as the managing side for every issue in the workspace: record issues, assign handlers | `agency_admin`, `agency_staff`, `owner_landlord` |
| 37 | `complaints.view` | See complaints you raised, or summaries of complaints about your properties | `agency_admin`, `agency_staff`, `owner_landlord`, `landlord`, `tenant` |
| 38 | `complaints.raise` | Raise a complaint on your own active tenancy | `tenant` |
| 39 | `complaints.manage` | Handle every complaint in the workspace: record, respond, internal notes, assign, escalate, close | `agency_admin`, `agency_staff`, `owner_landlord` |

`applicant` gets none (D1). `owner_landlord` is granted explicitly (0011 copied permissions once). The downgrade removes the grants, permissions, new tables, policies, triggers and restores the 0016 checks. Tested upgrade and downgrade as the non-superuser owner.

### 5.9 Settings

| Setting | Default | Use |
|---|---|---|
| `PP_CASE_RATE_PER_HOUR` | 10 | D23, new issues and complaints |
| `PP_CASE_UPDATE_RATE_PER_HOUR` | 60 | D23, updates |
| `PP_EVIDENCE_MAX_BYTES` | 10485760 | D20 |
| `PP_EVIDENCE_MAX_EDGE` | 4096 | D19 |
| `PP_ISSUE_RETENTION_YEARS` | 6 | Section 10.3 |
| `PP_COMPLAINT_RETENTION_YEARS` | 6 | Section 10.3 |

## 6. Access

### 6.1 Resolvers

`IssueResolver`, kind `issue`. A caller can see an issue when:

- they hold `issues.manage` (row-level security still applies); or
- the issue has a tenancy and they are on it (`tenancy_tenants.user_id`), including ended tenancies (D22); or
- they are a landlord of its property (`property_landlords`).

`ComplaintResolver`, kind `complaint`, returns a visibility level, not just yes or no:

- `full`: they hold `complaints.manage`, or they are the complainant (`complainant_user_id`) and still on the tenancy (`tenancy_tenants`);
- `summary`: they are a landlord of the property and do not hold `complaints.manage`;
- none otherwise (404).

A complainant removed from the tenancy loses access at once (the blueprint's access revocation tests). Unknown ids and ids the caller cannot see both return 404.

Decision (recommended): a complainant keeps access after the tenancy ends, as long as their `tenancy_tenants` row stays (it does when a tenancy ends normally). Why: they need to see the outcome of a complaint raised near move-out. Alternative: lose access at tenancy end.

### 6.2 Who may do what

| Action | Rule |
|---|---|
| List issues, read one, read its timeline | `issues.view` and the issue resolver |
| Report an issue (tenant) | `issues.report`, on the tenancy, tenancy `active`, property not archived |
| Record an issue (managing side) | `issues.manage`; property not archived; tenancy optional, if given on that property and `active` |
| Comment on an issue | Updaters (`issues.update` and the resolver) at any time; a tenant of the tenancy while the tenancy is `active` |
| Change status or priority | `issues.update` and the resolver (D3); any open or resolved issue |
| Reopen | A tenant of the active tenancy, or an updater; issue is `resolved` |
| Assign handler | `issues.manage`; the handler must hold `issues.manage` in the workspace |
| Upload evidence to an issue | Whoever may comment on it; at most 50 files per issue |
| Download evidence or a thumbnail | Can see the parent record; file `clean`; for complaint files linked to an internal update, `complaints.manage` |
| List complaints | `complaints.view`; each row at the caller's visibility level |
| Raise a complaint (tenant) | `complaints.raise`, on the tenancy, tenancy `active` |
| Record a complaint (managing side) | `complaints.manage`; tenancy `active` or `ended`; complainant is a tenant of that tenancy |
| Read a complaint | Resolver: `full` gets the full record, `summary` the summary shape |
| Read the complaint timeline | `full`: managing side sees every entry; complainant sees `shared` entries only. `summary`: 403 |
| Comment (complainant) | Complainant with `full`, complaint not `closed`, tenancy `active` or `ended` |
| Respond, add internal note, change status, assign, set deadline, escalate, close | `complaints.manage`; complaint not `closed` |
| Summary counts | `issues.view` or `complaints.view`, counted over what the caller can see |

A refused action returns 403 with an audit row (`outcome=denied`). Every new route joins the isolation matrix (cookie and bearer, each role, other agency) and the route coverage test.

### 6.3 What each audience sees

| Field | Managing side | Landlord of the property | Tenant of the tenancy | Complainant |
|---|---|---|---|---|
| Issue: everything, including every update and file | Yes | Yes | Yes (issues of their tenancy) | n/a |
| Issue: reporter and update author names and role labels | Yes | Yes | Yes | n/a |
| Complaint: reference, category, status, received date, deadline, overdue, outcome, closed date | Yes | Yes (summary) | Only their own complaints | Yes |
| Complaint: title, description, shared responses and comments, shared files | Yes | No | Only their own complaints | Yes |
| Complaint: internal notes, internal files, handler name | Yes | No | No | No ("Being handled by the agency", or "by the owner") |

Role labels as in 7a: "Agent" in an agency workspace, "Owner" in a self-managed one, "Landlord", "Tenant". Erased people show as "Erased person".

## 7. API

All routes under `/api/v1`, Foundation conventions (problem JSON, CSRF on cookie writes, cursor pagination with `Page[T]`, `X-Membership-Id` for bearer).

### 7.1 Issues

| Method | Path | Body | Access | Success |
|---|---|---|---|---|
| GET | `/issues?status=&priority=&category=&property_id=&tenancy_id=&open=&handler=me&cursor=&limit=` | | `issues.view` + resolver | `Page[IssueListItem]`, most recent activity first |
| GET | `/issues/summary` | | `issues.view` | `{"open_by_status": {...}, "open_by_priority": {...}, "unassigned": n}` (unassigned only for the managing side) |
| POST | `/issues/files/presign` | `tenancy_id` or `property_id`, `filename`, `size_bytes` | may report or record on that record | `{"file_id", "upload": PresignedPost, "max_bytes"}` (staged file for a new issue) |
| POST | `/issues` | `tenancy_id` or `property_id`, `category`, `title`, `description`, `file_ids` (optional, up to 5) | section 6.2 | 201 `IssueOut` |
| GET | `/issues/{id}` | | resolver | `IssueOut` |
| GET | `/issues/{id}/updates?cursor=&limit=` | | resolver | `Page[IssueUpdateOut]`, oldest first |
| POST | `/issues/{id}/files/presign` | `filename`, `size_bytes` | may comment | `{"file_id", "upload", "max_bytes"}` |
| POST | `/issues/{id}/updates` | `body` (optional unless required), `status` (optional), `file_ids` (optional, up to 5) | comment and status rules, rate limited | 201 `IssueUpdateOut` (a status change with a note is one update) |
| POST | `/issues/{id}/reopen` | `reason` | reopen rule | 201 `IssueUpdateOut` |
| PATCH | `/issues/{id}` | `priority` and/or `handler_user_id` (null to unassign) | priority: `issues.update`; handler: `issues.manage` | `IssueOut` (each change also writes an update row) |
| GET | `/handlers?for=issues\|complaints` | | `issues.manage` or `complaints.manage` | `[{"user_id", "name"}]` managing-side members of the workspace |

Creating an issue runs in one transaction: take the reference number, insert the issue, insert the `reported` update, link the files (each must be the caller's own, staged for the same subject type and property, confirmed, `clean` or `pending`, unlinked, not purged), set `last_activity_at`, create in-app notifications, audit. Emails go after commit. Updates lock the issue row (lock order: property, tenancy, issue, matching sub-project 2) and re-check the tenancy status inside the transaction.

`IssueListItem`: `id`, `reference` (`ISS-00042`), `title`, `category`, `status`, `priority`, `property_id`, `address`, `tenancy_id`, `reported_at`, `last_activity_at`, `handler_name` (managing side only), `file_count`. `IssueOut` adds `description`, `reported_by` (`name`, `role_label`, `is_me`), `files`, `resolved_at`, `can_comment`, `can_update`, `can_reopen`, `allowed_statuses`. `IssueUpdateOut`: `id`, `kind`, `author` (`name`, `role_label`, `is_me`), `from_status`, `to_status`, `priority`, `handler_name`, `body`, `blanked`, `files`, `created_at`. `FileOut`: `id`, `display_filename`, `content_type`, `size_bytes`, `width`, `height`, `scan_status`, `has_thumbnail`.

### 7.2 Complaints

| Method | Path | Body | Access | Success |
|---|---|---|---|---|
| GET | `/complaints?status=&category=&property_id=&overdue=&handler=me&cursor=&limit=` | | `complaints.view` + resolver | `Page[ComplaintListItem]` (summary fields for landlords) |
| GET | `/complaints/summary` | | `complaints.view` | `{"open": n, "overdue": n, "escalated": n}` |
| POST | `/complaints/files/presign` | `tenancy_id`, `filename`, `size_bytes` | may raise or record on that tenancy | `{"file_id", "upload", "max_bytes"}` |
| POST | `/complaints` | tenant: `tenancy_id`, `category`, `title`, `description`, `file_ids`; managing side adds `complainant_user_id`, `received_on` | section 6.2 | 201 `ComplaintOut` |
| GET | `/complaints/{id}` | | resolver | `ComplaintOut` (`full`) or `ComplaintSummaryOut` (`summary`) |
| GET | `/complaints/{id}/updates?cursor=&limit=` | | resolver `full`; complainant gets `shared` only | `Page[ComplaintUpdateOut]`, oldest first |
| POST | `/complaints/{id}/files/presign` | `filename`, `size_bytes` | may comment, respond or add a note | `{"file_id", "upload", "max_bytes"}` |
| POST | `/complaints/{id}/updates` | `kind` (`response` or `internal_note` for the managing side; `comment` for the complainant), `body`, `file_ids` | section 6.2, rate limited | 201 `ComplaintUpdateOut` |
| POST | `/complaints/{id}/status` | `status` (`acknowledged`, `under_investigation`, `escalated`), `note` (required for `escalated`) | `complaints.manage` | 201 `ComplaintUpdateOut` |
| PATCH | `/complaints/{id}` | `handler_user_id` and/or `response_due_on` (null clears) | `complaints.manage` | `ComplaintOut` |
| POST | `/complaints/{id}/close` | `outcome`, `final_response` (1 to 5,000), `file_ids` | `complaints.manage` | `ComplaintOut` |

Complaint status rule: `submitted` to `acknowledged`, `under_investigation` or `escalated`; `acknowledged` to `under_investigation` or `escalated`; `under_investigation` to `escalated`; any open status to `closed` through `/close`. Nothing goes backwards and `escalated` is set once.

`ComplaintSummaryOut`: `id`, `reference` (`CMP-00007`), `category`, `status`, `property_id`, `address`, `received_on`, `response_due_on`, `overdue`, `outcome`, `closed_at`. `ComplaintOut` adds `title`, `description`, `complainant` (`name`, `is_me`), `recorded_by_role`, `files` (shared only for the complainant), `handler_name` (managing side only), `escalated_at`, `can_comment`, `can_manage`. `ComplaintUpdateOut`: `id`, `kind`, `visibility`, `author` (`name`, `role_label`, `is_me`), `from_status`, `to_status`, `response_due_on`, `outcome`, `handler_name`, `body`, `blanked`, `files`, `created_at`. For the complainant, the server filters out every `internal` row before pagination, so counts and cursors never reveal them.

### 7.3 Evidence files (shared)

| Method | Path | Access | Success |
|---|---|---|---|
| POST | `/evidence/{file_id}/confirm` | uploader, within 1 hour of presign (Redis binding as in 7a) | `FileOut` (sniffs, cleans images, writes the thumbnail, hashes, stores under `evidence/`, starts the scan) |
| GET | `/evidence/{file_id}/download` | section 6.2, `clean` | `{"url", "expires_in"}` (5 minutes, `Content-Disposition: attachment`) |
| GET | `/evidence/{file_id}/thumbnail` | section 6.2, original `clean` | `{"url", "expires_in"}` (5 minutes, `image/webp`, `Content-Disposition: inline`) |

Staged files (no record yet) are visible only to their uploader.

### 7.4 Messages (verbatim)

| Case | Status | Message |
|---|---|---|
| Issue unknown or not visible | 404 | "issue not found" |
| Complaint unknown or not visible | 404 | "complaint not found" |
| Tenancy or property not visible | 404 | "tenancy not found" / "property not found" (as existing routes) |
| Not allowed to report or record here | 403 | "You cannot report an issue here" |
| Not allowed to raise or record a complaint here | 403 | "You cannot raise a complaint here" |
| Landlord asks for a complaint timeline | 403 | "You can see a summary of this complaint only" |
| Tenancy not active (tenant report, raise, comment, reopen) | 409 | "This tenancy is not active, so you cannot add to it" |
| Property archived (new issue) | 409 | "This property is archived" |
| Same status, or a status not allowed from the current one | 409 | "This issue is already {status label}" / "You cannot move this issue to {status label}" |
| Reopen when not resolved | 409 | "Only a resolved issue can be reopened" |
| Complaint closed | 409 | "This complaint is closed" |
| Complaint status not allowed | 409 | "You cannot move this complaint to {status label}" |
| Handler not a managing-side member | 422 | "Choose someone from your team" |
| Category unknown | 422 | "Choose a category" |
| Title length | 422 | "Enter a short summary of up to 120 characters" |
| Description length | 422 | "Describe the problem in up to 5,000 characters" |
| Body missing where required | 422 | "Add a note to explain this change" |
| Body too long | 422 | "Enter up to 5,000 characters" |
| Received date in the future | 422 | "The date received cannot be in the future" |
| Response deadline before received date | 422 | "The response deadline must be on or after the date received" |
| Outcome missing or unknown | 422 | "Choose an outcome" |
| Complainant not a tenant of the tenancy | 422 | "Choose a tenant of this tenancy" |
| Too many files on one entry | 422 | "You can attach up to 5 files at a time" |
| Too many files on one record | 422 | "This record already has the maximum of 50 files" |
| File not usable (not yours, other record, already linked, infected, failed) | 422 | "One of the attached files cannot be used" |
| File type | 422 | "Attach a photo (JPEG, PNG or WebP) or a PDF" |
| Image unreadable, animated or over 40 megapixels | 422 | "This photo could not be read. Try a different photo." |
| File too large | 422 | "Each file must be 10 MB or smaller" |
| Upload not found or expired | 422 | "We could not find the uploaded file. Upload it again." |
| Download while scanning | 409 | "This file is still being checked. Try again in a minute." |
| Download infected or failed | 410 | "This file could not be accepted" |
| Download after purge | 410 | "This file was removed under the retention policy" |
| Too many reports or updates | 429 | the existing rate-limit problem, `Retry-After` 3600 |

## 8. Evidence files and photographs

- **Formats and limits** (D20): JPEG, PNG, WebP or PDF, at most 10 MiB, sniffed from the bytes (the agreements `sniff` helper gains WebP). Up to 5 per entry, 50 per record.
- **Upload path**: browser to S3 by presigned POST into `incoming/` (the existing one-day lifecycle rule), then `POST /evidence/{file_id}/confirm`. The API never trusts client-supplied keys or types. The binding (subject type, property, record, uploader, file name) lives in Redis for one hour and is consumed atomically on confirm, as in 7a.
- **Image cleaning** (D19), in a new `app/core/evidence_images.py` built on the helpers in `app/core/images.py` (`_decode` with its format, size, 40 megapixel, animation and decompression-bomb checks, `exif_transpose`, sRGB conversion, `_clean`): long edge capped at 4,096 pixels; JPEG and WebP inputs saved as JPEG quality 90 with no EXIF, ICC, XMP or comment; PNG inputs saved as PNG with no text chunks; a 400 pixel WebP thumbnail as for listing photos. The stored bytes are the cleaned bytes; their SHA-256 is recorded. An image that fails decoding is refused with the 422 above and nothing is stored.
- **PDFs** are stored as uploaded (no rewriting); their document properties may contain an author name. Open question 13.9.
- **Storage**: the existing private document bucket; keys `evidence/{agency_id}/{subject_type}/{file_id}` and `.thumb`. Never behind CloudFront.
- **Scanning**: GuardDuty Malware Protection for S3 gains the `evidence/` prefix (infra `SCANNED_PREFIXES`). The per-plan prefix limit and pricing must be checked against AWS documentation during planning. A file can be linked while `pending`; nobody can download it or its thumbnail until `clean`; `infected` or `failed` shows "This file could not be accepted" and is never served. Locally and in tests the fake scanner applies (EICAR is infected). EICAR in a PDF tests the scan; an image containing EICAR fails decoding first.
- **Infra**: the app task role gains put and get on `evidence/*`; only the retention job's role may delete, as for `agreements/` and `messages/`.
- **Downloads**: presigned GET for 5 minutes after the permission check; originals as attachments with the sanitised name, thumbnails inline as `image/webp`. Each original download is audited; thumbnail views are not (high volume, same content already visible in the timeline).
- **Staging clean-up**: staged files not linked within 24 hours are deleted from S3 and marked purged by the daily purge.

## 9. Notifications (on the 7a shared service)

New categories `issues` and `complaints` (D17); new target types `issue` and `complaint`; the centre's `_targets` and `TITLES` gain both; links `/issues/{id}` and `/complaints/{id}`. Notification rows store no text (7a D14). The actor is never notified of their own action. "Followers" of an issue are: the tenants of its tenancy, the landlords of its property, its handler, and every managing-side member who has written on it; when it has no handler and no managing-side member has written, every holder of `issues.manage`.

### 9.1 Types

| Type | Category | Recipients | Email |
|---|---|---|---|
| `issue.reported` | `issues` | Every holder of `issues.manage`, the landlords of the property, and, when recorded by the managing side, the tenants of the tenancy | Yes, to every recipient |
| `issue.status_changed` | `issues` | Followers | Yes |
| `issue.updated` (comment or evidence with no status change) | `issues` | Followers | Only when the recipient has no unread `issue.updated` entry for this issue (the 7a D13 read-to-unread rule) |
| `issue.assigned` | `issues` | The new handler | Yes |
| `complaint.submitted` | `complaints` | Every holder of `complaints.manage`; the landlords of the property | Yes |
| `complaint.updated` (shared response, shared status change, deadline change) | `complaints` | The complainant | Yes, with the read-to-unread rule |
| `complaint.comment` (complainant comment) | `complaints` | The handler, or every holder of `complaints.manage` when unassigned | Yes, with the read-to-unread rule |
| `complaint.assigned` | `complaints` | The new handler | Yes |
| `complaint.internal_note` | `complaints` | The handler, when someone else writes the note | No (in-app only) |
| `complaint.closed` | `complaints` | The complainant; the landlords of the property | Yes |

Internal entries never notify the complainant or landlords. Landlords are notified of complaints only on submission and closure, matching their summary view (D14).

### 9.2 Wording (verbatim)

In-app titles (composed at read time):

| Type | Title |
|---|---|
| `issue.reported` | "New issue {reference} at {address}" |
| `issue.status_changed` | "The status of issue {reference} at {address} has changed" |
| `issue.updated` | "New update on issue {reference} at {address}" |
| `issue.assigned` | "Issue {reference} at {address} has been assigned to you" |
| `complaint.submitted` | "New complaint {reference} about {address}" |
| `complaint.updated` | "There is an update on your complaint {reference}" |
| `complaint.comment` | "The tenant has added to complaint {reference}" |
| `complaint.assigned` | "Complaint {reference} has been assigned to you" |
| `complaint.internal_note` | "New internal note on complaint {reference}" |
| `complaint.closed` | "Complaint {reference} has been closed" |

Emails: subject equal to the title; body "{title}.\n\nSign in to see it: {app_url}/issues/{id}\n" (or `/complaints/{id}`). The status change email adds "It is now: {status label}." because the status is the update itself. No email ever contains a title, description, note, response, outcome text, file name or a person's name (D17).

"Confirms receipt" (section 11 step 3) is the confirmation screen and the issue page with its reference number; the reporter is not emailed about their own report (7a rule: the actor is never notified). Open question 13.10.

Preferences: `/profile` gains "Issues" and "Complaints" switches labelled "Email me", with the existing note.

## 10. Audit, erasure and retention

### 10.1 Audit

Metadata holds ids and codes only, never titles, descriptions, bodies, file names or addresses:

| Action | Target | Metadata |
|---|---|---|
| `issue.report` | issue | `property_id`, `tenancy_id`, `category`, `on_behalf` (bool) |
| `issue.update` | issue | `update_id`, `kind`, `from_status`, `to_status`, `file_count` |
| `issue.reopen` | issue | `update_id` |
| `issue.priority`, `issue.assign` | issue | `priority` / `handler_user_id` |
| `complaint.raise` | complaint | `property_id`, `tenancy_id`, `category`, `on_behalf` |
| `complaint.update` | complaint | `update_id`, `kind`, `visibility`, `file_count` |
| `complaint.status`, `complaint.assign`, `complaint.deadline`, `complaint.close` | complaint | statuses, `handler_user_id`, `outcome` |
| `evidence.upload`, `evidence.download` | issue / complaint | `file_id`, `content_type` |
| `issue.purge`, `complaint.purge`, `evidence.purge` | none | counts |

Reads of lists, records and timelines are not audited (high volume, no change); file downloads are (blueprint "audit logs for document access").

### 10.2 Erasure

- Issues and complaints a person reported, raised or wrote on stay while inside retention (10.3): they are part of the tenancy and property record others rely on, as messages are in 7a. The person shows as "Erased person". The erase notice adds "Issues and complaints they reported are kept until {date}, then removed."
- New erasure blocker `open_complaint`: "they have an open complaint". A complaint must reach an outcome before its complainant is erased; open issues are already covered by the existing `active_tenancy` blocker.
- A person who is the handler of open issues or complaints is staff, already blocked by `staff_member`. When a staff membership ends, their open issues and complaints show "Unassigned" (the handler column is kept for history; the UI and the followers rule treat a non-member handler as no handler).
- Evidence files are not changed by erasure; they follow retention.

Decision (recommended): keep text and evidence through erasure until retention ends, with the open complaint blocker. Alternative: blank the person's own text at once, which leaves gaps in a record the other side relies on. Open question 13.11.

### 10.3 Retention

Added to the existing daily `purge-applications` job as a new family `cases` (no new scheduled task), per agency with `each_agency`:

- Issues with a tenancy: kept until `PP_ISSUE_RETENTION_YEARS` (6) after the later of the tenancy's end date and the issue's `last_activity_at`. Issues without a tenancy: 6 years after `last_activity_at`, once resolved. Issues on an active tenancy are never purged.
- Complaints: `PP_COMPLAINT_RETENTION_YEARS` (6) after `closed_at`. Open complaints are never purged.
- A purge blanks the title, description and every update body, deletes the evidence objects and thumbnails from S3, blanks file names and sets `purged_at`. Rows are kept, so references, statuses, dates and counts remain (section 17 KPIs).
- Staged evidence older than 24 hours: objects deleted, rows marked purged.
- Idempotent: rows already purged are skipped. Each pass prints and audits counts (`cases_purged`, `complaints_purged`, `staged_evidence_purged`).

All periods are proposals subject to legal advice for the launch jurisdiction, as in 4 and 7a (open question 13.11).

## 11. Frontend (existing app)

Dates as `14 Jan 2027`, times as `10:30`, Europe/London. Status labels: "Submitted", "Under review", "Action being arranged", "In progress", "Awaiting completion", "Resolved", "Reopened"; complaint statuses "Submitted", "Acknowledged", "Under investigation", "Escalated", "Closed"; outcomes "Upheld", "Partly upheld", "Not upheld", "Withdrawn"; priorities "Low", "Normal", "High", "Urgent". Categories as in D8 and section 5.4 ("Service from the agency" (or "from the owner"), "Handling of repairs", "Communication", "Staff conduct", "Fees and charges", "Deposit", "Other").

| Route or component | Who | Content |
|---|---|---|
| `/issues` (replaces the coming-soon page) | `issues.view` | Title "Issues". Filters "Open only" (default on), status, priority, category, property (managing side and landlords), "Assigned to me" (managing side). Rows: reference, summary, address, category, status badge, priority (managing side and landlords), last update. Tenant: button "Report an issue". Managing side: button "Record an issue". Empty state: "No issues reported" |
| `/issues/new` | tenants (`issues.report`), managing side (`issues.manage`) | Title "Report an issue". Tenant: tenancy preselected (a choice only if they hold several active tenancies). Managing side: "Property" (search by address) and optional "Tenancy". Fields "Category", "Short summary", "What is the problem?" (hint "Say where it is, when it started and what you have noticed."), "Photos or files" (up to 5; "Add photos or files"; hint "Photos are stripped of location and camera details before they are stored."). Tenant boundary note: "Your agent (or owner) arranges any repair. This app records your report and their updates." Button "Submit issue" |
| Confirmation (after submit) | reporter | "Issue {reference} received". "We have let your agent know. You can follow its progress here." (owner workspace: "We have let the owner know.") Link "View issue" |
| `/issues/:id` | resolver | Header: reference, summary, status badge, priority, category, address, tenancy, "Reported by {name} ({role}) on {date}", handler (managing side: "Handler: {name}" or "Unassigned", with "Change"). Description, file gallery (thumbnails, "Checking file" while pending, "This file could not be accepted" when refused, PDFs as file rows with "Download"). Timeline oldest to newest: comments, status changes ("{name} changed the status to In progress"), priority and handler changes, each with files. Composer for updaters: "Add an update", optional "Change status to" select, "Attach photos or files", button "Post update"; choosing Resolved makes the note required with the label "What was done to resolve it?". Composer for tenants on an active tenancy: "Add a comment". On a resolved issue, tenants and updaters see "Report that this is not fixed", which asks "What is still wrong?" and reopens. Managing-side note above the composer: "Arrange any repair yourself outside the app, then record progress here." Ended tenancy (tenant view): "This tenancy has ended. You can still read this issue." |
| `/complaints` | `complaints.view` | Title "Complaints". Tenant: their own complaints; button "Make a complaint". Managing side: all, filters status, category, property, "Overdue only", "Assigned to me"; button "Record a complaint". Landlord: summaries of complaints about their properties (no summary text column). Overdue rows show an "Overdue" badge. Empty state "No complaints" |
| `/complaints/new` | tenants, managing side | Title "Make a complaint". Intro: "Use this form for a formal complaint about how your tenancy is managed. To report something that needs repairing, report an issue instead." with a link. Fields "Category", "Short summary", "Your complaint", "Supporting files" (up to 5). Managing side adds "Tenant" (from the tenancy) and "Date received". Button "Submit complaint". Confirmation "Complaint {reference} received. You will see updates here." |
| `/complaints/:id`, managing side | `complaints.manage` | Header: reference, status, category, address, complainant, "Received {date}", "Response due {date}" (or "No deadline set") with "Change", "Handler: {name}" or "Unassigned" with "Change", "Overdue" badge. Timeline with internal entries on a tinted background labelled "Internal note: not visible to the tenant". Composer with a choice "Response to the tenant" or "Internal note" (default "Internal note"); a response asks to confirm "The tenant will see this response." Actions: "Acknowledge", "Start investigation", "Escalate" (asks "Why is this being escalated?"), "Close complaint" (asks for "Outcome" and "Final response to the tenant", both required) |
| `/complaints/:id`, complainant | complainant | Header without handler name ("Being handled by your agent" or "by the owner"); shared timeline only; "Add to your complaint" composer while open; closed: outcome and final response highlighted at the top |
| `/complaints/:id`, landlord | landlord of the property | Summary card only: reference, category, status, received, response due, overdue, outcome, closed. Note: "Complaint details are kept confidential between the tenant and the agency." |
| Home, managing side | `issues.manage` | Cards "Open issues" (counts by status and by priority, "Unassigned: n", link to `/issues`) and "Open complaints" (open, overdue, escalated, link to `/complaints`) |
| Home, landlord | landlord | Cards "Open issues" (by status and priority) and "Open complaints" (open, overdue) for their properties |
| Home, tenant | tenant | Card "Your issues" (open issues with status) with "Report an issue"; card "Your complaints" when they have any |
| Tenancy detail, new "Issues" card | managing side, landlords | Issues of the tenancy with status; "Record an issue" (managing side) |
| Property detail, new "Issues" card | managing side, landlords | All issues on the property, open first ("issue history", section 4) |
| My tenancy, new "Issues" card | tenants | Their tenancy's issues; "Report an issue" |
| `/profile` notification settings | everyone | New switches "Issues" and "Complaints" |
| Navigation | | Agency sidebar: "Issues and complaints" becomes two items "Issues" (`/issues`, icon `alert`) and "Complaints" (`/complaints`, a new icon `flag` added to `Icon.tsx`). Landlord sidebar: "Issues" gains a target and "Complaints" is added. Tenant sidebar: "Support" becomes "Issues" (`/issues`), "Complaints" added. Tenant mobile tab "Support" becomes "Issues". Owner sidebar gains "Issues" and "Complaints". `/support` redirects to `/issues`. `/issues` leaves `COMING_SOON_ROUTES` |

All forms validate client-side with the API limits and show API problem details, as existing forms do. Photo upload works from a phone camera (`accept="image/jpeg,image/png,image/webp,application/pdf"`, with progress per file).

## 12. Error handling

- Email delivery is best effort after commit (as 7a): a failure logs `failed`; the in-app entry and the update remain.
- Scanning: files can be linked while `pending`; viewers see "Checking file" and cannot open it until `clean`.
- Concurrent status changes: the issue or complaint row is locked; the second request sees the new status and gets the 409 for a same or disallowed status.
- A tenancy ending while a tenant writes: the update re-checks the tenancy in the transaction and returns the 409 tenancy message.
- Access revoked mid-session: the next request returns 404, and the client shows the existing "access changed" page.
- Reference counter: taken inside the creating transaction, so a rolled-back report can leave a gap in numbers. Gaps are acceptable and documented.

## 13. Open questions (the blueprint does not settle these; nothing here is built)

1. Should landlords in an agency workspace be able to report issues (section 3 "Normally manage"), and should an agency be able to stop landlords changing issue status on properties it manages? Recommended: no and no for 8a; revisit with granular permissions in 10.
2. Should landlords see more of a complaint than the summary (D14), for example the shared responses? Should a tenant be able to mark a complaint as not shared with the landlord at all? Recommended: summary only, no tenant switch.
3. Confirm the issue categories (D8) and complaint categories (section 5.4).
4. Internal notes on issues (for example between agency and landlord about cost): not in the blueprint. Recommended: no; use 7a property conversations.
5. Should reopening a resolved issue have a time limit, and may a tenant withdraw an issue they reported? Recommended: no limit, no withdrawal (the managing side resolves it with a note).
6. Should the report form show emergency guidance (for example what to do about a gas smell, with the national emergency number), and should tenants flag urgency? The text would need checking for each UK jurisdiction. Recommended: owner supplies the wording before launch; no tenant urgency flag in 8a.
7. Complaint process: are the five statuses and four outcomes right? Should a closed complaint be reopenable? Should the complainant see the handler's name? Should the final response include the agency's redress scheme details (agents in England must belong to one) or a free-text "next steps" field? Should there be a default response deadline per workspace? Recommended: as designed; redress wording supplied by the agency inside the final response text.
8. Should former tenants be able to raise complaints themselves for a period after the tenancy ends (D12)? Recommended: no in 8a; the managing side records them.
9. Evidence formats: add video (common for leaks) or HEIC (iPhone)? Strip PDF document properties too? Are 5 files per entry, 50 per record, 10 MB and 4,096 pixels right? Recommended: no video or HEIC in 8a (phone browsers usually convert HEIC to JPEG on upload); PDF properties left as uploaded.
10. Should the reporter also get a receipt email with the reference number (section 11 step 3), as an exception to the "actor is never notified" rule? Recommended: no; the confirmation screen and issue page carry the reference.
11. Retention and erasure: 6 years for issues after the tenancy ends or last activity, 6 years for complaints after closure, text kept through erasure, open complaint blocks erasure. Subject to legal advice for the launch jurisdiction.
12. New issue emails go to every managing-side member (9.1). For large agencies, should only a chosen inbox or role receive them? Recommended: every member for 8a (new issues are rarer than messages and first response time matters); revisit with staff permissions in 10.
13. Staff permission division (section 3: "inspections, complaints"): confirm every agency staff member handles complaints until sub-project 10 (D24).
14. Response deadline reminders and overdue emails: not built (D16). Confirm the "Overdue" badge is enough for 8a.
15. 7a message attachments keep photo metadata (GPS) as uploaded. Should the D19 cleaning be applied to message image attachments as a small follow-up? Recommended: yes, as a separate small change after 8a.

## 14. Testing

Test first for every rule, with the existing gates (backend coverage at least 85%, ruff, format, mypy, pip-audit; frontend test, lint, typecheck, build; OpenAPI drift).

- Database: row-level security on every new agency-owned table (no scope gives zero rows; another agency gives zero rows; insert with another agency's id refused); composite foreign keys refuse cross-agency property, tenancy, issue, complaint and update ids; every check constraint (statuses, priorities, categories, text purge, resolved and closed consistency, update kind fields, visibility by kind, evidence subject consistency); guards (`issues_guard` refuses `submitted` after insert and `reopened` except from `resolved`, text changes only at purge; update guards allow only blanking; `complaints_guard` freezes closed complaints; `evidence_files_guard`); no `DELETE` grant on any new table; counter concurrency (two simultaneous reports get distinct numbers); widened notification checks; permissions 33 to 39 and role grants (no applicant grants); upgrade and downgrade as the non-superuser owner.
- Access matrix, for every route: agency admin, agency staff, owner landlord, co-owner landlord (self-managed), landlord of the property, landlord of another property, tenant on the tenancy, co-tenant, tenant of another tenancy, former tenant (ended tenancy), applicant on a draft tenancy, other agency; cookie and bearer; isolation matrix and route coverage.
- Visibility: tenants never see issues of another tenancy or property-level issues without their tenancy; co-tenants see each other's issues but not each other's complaints; landlords get `ComplaintSummaryOut` only (assert no title, description, handler or update fields in the JSON) and 403 on the timeline; the complainant's timeline never contains an `internal` row, and pagination counts are unchanged by hidden rows; internal files refuse download for the complainant and landlords (404); handler name absent for the complainant.
- Revocation: tenant removed from the tenancy, landlord removed from the property, staff membership ended: 404 on the next request for issues, complaints, timelines and file downloads.
- Issues: report by tenant on an active tenancy only (draft, ended refused); record by the managing side with and without a tenancy; archived property refused; reference format and per-workspace sequence; every allowed and refused status transition (D3); resolved requires a note; reopen only from resolved and only by the allowed people; ended tenancy makes tenants read-only while updaters continue; priority and handler rules; `first_response_at` set by the first updater action only; rate limits count only successes.
- Complaints: raise by tenant; record on behalf with received date (future refused) and complainant check; status rules (no going back, escalate once with a reason); deadline validation and overdue flag; close requires outcome and final response; closed complaint refuses every change; internal note and response visibility.
- Evidence: presign and confirm; binding consumed once; spoofed content type refused; oversize refused; WebP accepted and stored as JPEG; PNG stays PNG; a JPEG with GPS, orientation, make and ICC (the existing `image_factory.jpeg_with_gps_and_orientation` and `jpeg_with_icc_and_xmp`) is stored rotated, with no GPS, make, XMP or EXIF (`has_gps` false) and the recorded hash matches the stored bytes; 40 megapixel and animated images refused; images over 4,096 pixels downscaled; thumbnail written; EICAR PDF marked infected by the fake scanner and never downloadable; pending gives 409; staged files of another user, subject type or property refused at linking; 5 per entry and 50 per record; download and thumbnail issue 5-minute links; download audited.
- Notifications: each type reaches exactly the recipients in 9.1 and never the actor; internal notes never notify the complainant or landlords; read-to-unread email rule for `issue.updated`, `complaint.updated` and `complaint.comment`; preferences off gives `suppressed`; emails contain no title, description, body or names (assert on the composed text); centre titles and links for `issue` and `complaint` targets; gone targets show the 7a gone title.
- Audit: metadata never contains titles, descriptions, bodies, file names or addresses (assert on the rows); denied actions audited.
- Erasure and retention: open complaint blocks erasure; erasure keeps text inside retention and shows "Erased person"; erase notice text; purge blanks text and file names, deletes objects and thumbnails, keeps rows; issues on active tenancies and open complaints never purged; staged evidence cleaned after 24 hours; idempotent rerun; per-agency failure isolation (existing `test_purge_isolation` pattern).
- Frontend (MSW): issues list per role and filters; report form per role with photo progress, scanning and refused states; confirmation; issue detail with timeline, composer, status select, resolve note rule, reopen; complaints list per role (summary rows for landlords); make a complaint form and managing-side record form; complaint detail per audience (internal notes only for the managing side, confirm dialog for responses, close dialog); Home cards per role; tenancy, property and My tenancy cards; notification switches; navigation and `/support` redirect; mobile layout and keyboard access for the report form and timeline.
- End to end (operator's live run, documented in the runbook): as a tenant, report an issue with a phone photo; as the agent, see the notification, check the stored photo has no location data, move it to In progress, then Resolved with a note and a photo; as the tenant, see the timeline and reopen; as a tenant, make a complaint; as the agent, add an internal note and a response, then close with an outcome; as the landlord, see only the summary.

## 15. Delivery order (one plan, twelve tasks)

1. Migration 0017 (tables, counters, row-level security, guards, grants, widened notification checks, permissions 33 to 39 and role grants), models, resolver registration; database tests.
2. Evidence pipeline: image cleaning and thumbnails (`app/core/evidence_images.py`), presign, confirm, scan, download, thumbnail, linking helper; infra `evidence/` prefix and role permissions; tests.
3. Issues backend: report and record, reference numbers, list with filters, detail, timeline, resolver, audit; isolation matrix and route coverage.
4. Issue updates: comments, status transitions, resolve note, reopen, priority, handler, `/handlers`, evidence linking, rate limits.
5. Complaints backend: raise and record on behalf, list, detail per visibility level, landlord summary, timeline filtering; isolation matrix and route coverage.
6. Complaint handling: responses, comments, internal notes, status changes, handler and deadline, escalation, close with outcome, overdue.
7. Notifications: categories, target types, the ten types with recipients, followers rule, throttles, titles and email composers; preferences.
8. Erasure (blocker, notice) and the `cases` retention family; summary endpoints for dashboards; regenerate the OpenAPI schema.
9. App frontend: `/issues` list, `/issues/new` report and record forms with photo upload, confirmation.
10. App frontend: `/issues/:id` detail, gallery, timeline, composer, status and resolve, reopen, handler and priority controls.
11. App frontend: `/complaints` list, `/complaints/new`, `/complaints/:id` for each audience with internal notes and handling actions.
12. App frontend: Home cards, tenancy, property and My tenancy cards, navigation and `/support` redirect, notification switches; runbook entry for the end-to-end run; final verification.

## 16. 8b outline

Inspections and monthly summaries are outlined in `8b-outline.md` (to become their own spec after 8a is merged).
