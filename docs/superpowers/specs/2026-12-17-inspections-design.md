# Inspections and monthly summaries (sub-project 8b) - design

Status: draft by the assistant on 2026-12-17, pending owner review. The owner asked for the spec now with a recommended option for every decision. Every choice is marked "Decision (recommended)" with the reason and the alternative, and every one is provisional until the owner confirms it.

Builds on: `2026-12-11-foundation-design.md`, `2026-12-12-properties-tenancies-design.md`, `2026-12-13-self-managing-landlords-design.md`, `2026-12-15-landlord-own-properties-design.md`, `2026-12-13-agreements-design.md` (4), `2026-12-17-messages-notifications-design.md` (7a) and `2026-12-17-issues-complaints-design.md` (8a). All their rules apply unless this spec changes them explicitly. Implementation starts only after the 8a branch (`issues-complaints`) is merged to `main`: this sub-project reuses the 8a evidence pipeline (`evidence_files`, the `evidence/` prefix, image cleaning, thumbnails, scanning), the `record_counters` table, the case notification helpers, the `cases` retention pattern, and migration 0018 follows 0017. Permissions continue from 40.

## 1. Purpose and core rule

The managing side (an agency, or the owner of a self-managed workspace) can plan inspections of a property, propose a visit to the tenants with neutral wording, record what was found room by room with photographs, meter readings and inventory changes, and publish the result as a dated, numbered report version that is never overwritten. Landlords review each report and acknowledge it; tenants see the reports the managing side shares with them and can acknowledge and comment where comments are on. Observations that need action become follow-up actions, which can be turned into an 8a issue. Once a month, landlords and the managing side get a summary of inspections completed, observations raised, outstanding follow-ups and how those figures changed since the previous month.

Core rule: the app records proposed visits, replies, findings and reports. It never states, calculates or implies that anyone has a right to enter a home. Any notice period or legal wording is text the managing side writes itself; the app does not check notice periods, consent or the legal basis for a visit.

Blueprint basis (`property_management_platform_updated_agreement_workflow.pdf`, version 2.0), confirmed against the PDF:

- Section 2, included: "Configurable inspection scheduling, reports, dated photographs and history."
- Section 3, capabilities: "Schedule inspections: Landlord: Yes; Tenant: View/respond; Agency: Yes, if authorised." Permission model: "Agency staff permissions can be divided into applications, agreements, finance, inspections, complaints and reporting." Navigation: "Inspections" in the landlord, tenant and agency portals.
- Section 4, landlord dashboard: "Upcoming and overdue inspections." Property profile: "Inspection reports, photographs and issue history." Landlord actions: "Review monthly inspection reports and acknowledge observations."
- Section 5, tenant dashboard: "Inspection notifications and reports shared with the tenant." Tenant actions: "Read inspection reports and submit comments where enabled."
- Section 6, agency dashboard: "Inspections due, overdue or awaiting report review." Capabilities: "Manage rent records, inspections, issues, complaints and communications."
- Section 10: "Inspection management creates a dated record of property condition and agreed follow-up actions. The platform can support monthly inspection workflows, but timing and access must remain configurable and lawful." Features: "Create inspection schedule and notify relevant parties." "Record inspection date, attendees and purpose." "Capture room-by-room observations and photographs." "Record meter readings or inventory changes where relevant." "Generate a dated report and share it with authorised users." "Allow tenant acknowledgement or comments where enabled." "Keep historic report versions; do not overwrite prior reports." Monthly reporting: "The landlord or agency can receive a monthly summary showing inspections completed, observations raised, outstanding follow-up actions and changes since the previous report. The product must not imply a right to enter a property without the notice, consent or other legal basis required in the relevant jurisdiction."
- Section 12: "Rent reminders, inspection notices and issue updates." Move-out workflow: "Schedule check-out inspection where appropriate." "Capture final condition, photographs, meter readings and keys returned."
- Section 13 (UK legal considerations): obtain local advice on "notices, inspections" before launch; England, Wales, Scotland and Northern Ireland differ.
- Section 14: "Inspection: Date, report version, observations and photographs." File storage: "reports and photo evidence".
- Section 17 KPI: "Operations: inspection completion, issue first-response time and complaint closure."
- Roadmap row 8 (property oversight: "Inspections, reports, issues and complaints") and row 9 (check-out inspection, reused from 8b).

Approved exceptions relied on here: the owner workspace (the owner is the managing side of their own workspace). No feature beyond the blueprint is added; "create an issue from an observation" (D17) connects two blueprint features and adds no new capability.

## 2. Size and split

8b fits one plan of twelve tasks (section 16) if the scope below holds. If planning finds it larger, split it this way:

| Part | Content | Why |
|---|---|---|
| **8b-1 (MVP)** | Plans and due dates, scheduling and notices, tenant replies, landlord requests, the report editor, immutable versions, sharing, acknowledgements and comments, follow-up actions, notifications, dashboards, retention and erasure | The inspection record itself is what the blueprint's section 10 features and section 14 entity describe; everything else reads from it |
| **8b-2** | Monthly summary (page, daily-job family, notifications, the jobs task email permission), "Create issue" from a follow-up | Both only read or link existing records. Migration 0018 already creates `inspection_summary_runs`, the `inspection_summary` target type and `inspection_follow_ups.issue_id`, so 8b-2 needs no migration |

## 3. Decisions

The owner has made no inspection-specific decisions yet. Every row is recommended and provisional.

| # | Decision (recommended) | Why | Alternative |
|---|---|---|---|
| D1 | An inspection belongs to one property and optionally to one tenancy on it. `routine` and `other` inspections may have an active tenancy or none (vacant property). `check_in` and `check_out` need an `active` tenancy. No new inspections on archived properties. | Section 10 records property condition, which matters between tenancies too. Tenants get their accounts and the `tenant` role only when a tenancy is activated, and a draft tenancy can be deleted, so a check-in on a draft tenancy could neither notify anyone nor keep its tenancy link. The managing side activates the tenancy on move-in day and records the check-in then. | Allow check-in on a draft tenancy: no tenant can be notified, and deleting the draft would be blocked by the inspection's foreign key. |
| D2 | Purposes are a fixed list: `routine`, `check_in`, `check_out`, `other` (with a label of up to 80 characters). At most one open (`requested` or `scheduled`) check-in and one open check-out per tenancy. Sub-project 9 reads the latest completed check-in and check-out of a tenancy through one service function, `latest_report(tenancy_id, purpose)`, and adds no new inspection type. | Section 10: "Record ... purpose"; section 12: "Schedule check-out inspection". A fixed list lets 9 rely on the values and keeps dashboards consistent. | Free-text purpose: 9 could not find the check-out report reliably. |
| D3 | Status model: `requested` (a landlord asked for one, D5), `scheduled`, `completed` (the first report version is published), `cancelled`, `missed` (the visit did not go ahead). `requested` goes to `scheduled` or `cancelled`; `scheduled` goes to `completed`, `cancelled` or `missed`; `completed`, `cancelled` and `missed` are final (a completed inspection can still get new report versions). Rescheduling changes the date of a `scheduled` inspection and is not a status change. "Overdue", "due" and "awaiting report" are derived, never stored. | The fewest states that record each blueprint step. Derived states cannot drift out of date. | A stored `overdue` status: needs a job to set it and goes stale. |
| D4 | Who schedules and records: the managing side (holders of `inspections.manage`: agency admins and staff, or the owner in a self-managed workspace) schedules, reschedules, cancels, records reports and publishes. | Section 3: "Agency: Yes, if authorised". The person who attends and writes the report must be the one who proposes the time, or tenants get conflicting notices. | Landlords schedule directly (D5 alternative). |
| D5 | **Landlord scheduling right.** A landlord of the property (role `landlord`, in an agency workspace or as a co-owner in a self-managed one) holds `inspections.request`: they can request an inspection with a purpose, an optional preferred date and a note. The request appears to the managing side as `requested`; the managing side schedules it (choosing the date and sending the notice) or declines it with a reason. Tenants never see requests. Whether an agency must be "authorised" by the landlord to inspect is deferred to sub-project 10 (landlord-granted agency permissions); until then every managing-side member may schedule, as 8a ruled for issue updates. | Section 3 gives the landlord "Yes" to schedule and the agency "Yes, if authorised": the landlord is the principal. A request keeps that right while one party proposes times to the tenant and attends. Same deferral as the 8a ruling on `issues.update`. | Landlords schedule directly and the tenant is notified at once: the agency may not be able to attend, and the tenant may get two notices for one visit. |
| D6 | **Recurrence.** A per-property plan set by the managing side: "Inspect every 1, 2, 3, 4, 6 or 12 months" or "No regular inspections" (the default), with a start date. The plan only produces a due date (`next_due_on`); it never schedules a visit or sends a notice by itself. `next_due_on` is the start date until a `routine` or `check_in` inspection is completed, then that inspection's date plus the interval. | Section 10: "timing and access must remain configurable and lawful". An automatic visit with an automatic notice is exactly what the app must not imply is allowed. "Monthly" is an option, not a default. | Create the next scheduled inspection automatically: sends notices nobody chose. A workspace default interval: properties differ (HMO versus a single let). |
| D7 | **Notice wording.** Proposing a visit shows the tenant a fixed neutral sentence ("{Agent or Owner} has proposed an inspection visit on {date}, between {from} and {to}.") followed by an optional "Message to the tenants" (up to 2,000 characters) written by the managing side, where any notice period, legal wording or access arrangements go. The app never computes or states a minimum notice period. The scheduling form reminds the managing side to check the notice and consent needed. The message field is prefilled with the last message used in the workspace. | Section 10: the product must not imply a right to enter. UK jurisdictions differ (section 13), so wording is owner-supplied. Prefilling from the last message gives a reusable template without a settings screen. | A workspace notice template setting: a new settings screen and table for the same result. A built-in notice period per nation: legal advice the app cannot give. |
| D8 | **Tenant reply.** Tenants of the tenancy can reply to a proposed visit with "This time suits me" or "Ask for another time" (a note is required). Replies are recorded, shown to the managing side and landlords, and change nothing by themselves; the managing side reschedules if needed. The app does not block a visit without a reply. | Section 3: tenant "View/respond". Whether a visit may proceed depends on the tenancy and the law, which the app does not judge. | A required tenant confirmation before the visit: implies the app decides consent. |
| D9 | **Report structure.** A report has: date carried out, attendees (free text, up to 500 characters), whether a tenant was present (yes, no, not recorded), an overall summary, rooms (name, condition, notes, inventory changes, photos, observations) and meter readings (type, reading, optional serial and photo). An observation has text, a severity and a "Needs follow-up" flag. Severity: `info` ("For information"), `minor` ("Minor"), `attention` ("Needs attention"), `urgent` ("Urgent"). Condition: "Good", "Fair", "Poor", "Not inspected". | Section 10 lists each item; severity lets summaries count what matters. Four levels are enough to sort without debating fine grades. | Free-form report text: no counts, no follow-ups. |
| D10 | **Rooms.** A new draft starts from a starter list ("Entrance and hallway", "Living room", "Kitchen", "Bathroom", "Bedroom 1", "Outside areas") or, when the property has a published report, from the rooms of the latest version (names only, or names with their last condition and notes, the managing side chooses). Rooms are added, renamed, reordered and removed in the draft. No workspace template editor in 8b. | Copying the previous report is what inspectors actually do and needs no new screen. | A workspace room-template editor: a settings screen not in the blueprint. |
| D11 | **Draft and versions.** The managing side edits one draft per inspection (saved explicitly, with a revision number so two editors cannot overwrite each other). Publishing validates the draft and stores it as report version 1, 2, 3 and so on: an immutable row, never edited, only blanked by retention. Version 2 onwards needs a "What changed" note. After publishing, the draft stays as the starting point for a correction. | Section 10: "Keep historic report versions; do not overwrite prior reports." A single mutable draft keeps editing simple; immutability starts at publication, which is when anyone else sees it. | Immutable drafts (a version per save): many meaningless versions. |
| D12 | **Sharing.** Every published version is visible at once to the managing side and the landlords of the property. Tenants of the tenancy see only versions the managing side shares (per version, at publish or later; once shared, a version stays shared). The share box is ticked by default for check-in and check-out reports and unticked for routine and other ones. | Section 10: "share it with authorised users"; section 5: "reports shared with the tenant". Check-in and check-out reports matter to the tenant's deposit; routine reports may contain remarks for the landlord. | Share every version with tenants: removes the managing side's judgement. Unshare: the tenant may already have read and saved it. |
| D13 | **Acknowledgement.** Landlords and tenants (who can see a version) can acknowledge it once. Acknowledgement records the person, the version and the time; it means "I have read this report", not agreement, and the screen says so. A new version needs a new acknowledgement. | Section 4: "acknowledge observations"; section 10: "tenant acknowledgement". Tying it to a version stops an old acknowledgement covering new content. | One acknowledgement per inspection: ambiguous after a correction. |
| D14 | **Comments.** A per-inspection switch "Tenant comments" (on by default for check-in and check-out, off otherwise). Tenants comment only when it is on, on a version shared with them, while their tenancy is active. Landlords can always comment. Managing-side comments choose "Landlords only" (default) or "Landlords and tenants". Tenant comments are seen by the managing side and landlords; landlord comments never by tenants. Comments are text only (no files in 8b), never edited or deleted. | Section 5: "submit comments where enabled". Landlord remarks (cost, the tenant's care of the home) are not for the tenant; a tenant comment about a report concerns the landlord too. | One shared thread for everyone: exposes landlord remarks to tenants. |
| D15 | **Photos.** Inspection photos and files use the 8a evidence pipeline unchanged (cleaning, no metadata kept, 4,096 pixel cap, thumbnails, scan, 5-minute links) with subject type `inspection`, up to 10 per upload batch and 200 per inspection. Before cleaning, the device capture time (EXIF `DateTimeOriginal`) of an inspection photo is read and kept in a new column `captured_at`, shown as "Taken {date} {time} (device time, not verified)" next to the server's "Added {date} {time}". Issue and complaint photos are unchanged (8a D19). | Section 2 asks for "dated photographs"; inspections are often photographed on site and uploaded later, so the upload time alone can mislead. Labelling the device time as unverified is honest about device clocks. A check-in inventory easily passes 50 photos. | Upload time only (as 8a): misleading for photos uploaded later. Keep the whole EXIF block: location data no purpose needs. |
| D16 | **Follow-up actions.** When a version is published, each observation flagged "Needs follow-up" that has no follow-up yet gets one (open). The managing side marks it done with a note. Follow-ups are seen by the managing side and landlords, not tenants. A follow-up whose observation disappears from a later version stays, marked "Not in the latest version". | Section 10: "agreed follow-up actions"; the monthly summary counts "outstanding follow-up actions". Follow-ups are management work, like 8a internal handling. | Track follow-ups only inside report text: nothing to count. |
| D17 | **Create issue from a follow-up.** The managing side can create an 8a issue from an open follow-up: the issue is recorded through the existing managing-side record path (category chosen, title prefilled from the room and observation, description prefilled with the observation text and "From inspection {reference}, version {n}"), on the inspection's tenancy when it is active, otherwise property-level. The follow-up stores the issue id and shows its reference and status. Photos stay on the inspection (an evidence file belongs to one record). Marking the follow-up done stays a separate step. | The 8a issue is where repairs are tracked, with statuses, tenant visibility and notifications. Linking avoids tracking the same repair twice. It reuses one service function and adds no capability beyond the blueprint. | No link: staff retype the observation as an issue. Auto-close the follow-up when the issue resolves: hides the managing side's judgement; can be added later. |
| D18 | **Monthly summary trigger.** A new family `inspection-summaries` in the existing daily `purge-applications` job (03:00 UK time), not a new scheduled task. On any run, for each workspace that has no summary run for the previous calendar month yet, it writes the in-app notifications, queues the emails and records the run. The summary itself is computed when the page is opened, from the records. | Cheapest option consistent with the codebase: the daily job already runs per agency with failure isolation, alerts and runbook steps. Checking "previous month not yet sent" rather than "today is the 1st" makes a failed run on the 1st catch up the next day. A monthly task would need a second schedule, role permission and alarm for the same work. The command keeps its name `purge-applications`; the runbook says it also sends the summaries. | A new monthly EventBridge schedule: more infrastructure. A stored snapshot per month: duplicates data that is already immutable. |
| D19 | **Summary content and delivery.** Landlords get a summary of their properties; the managing side gets one of the workspace. Tenants get none. In-app entry plus an email that only says the summary is ready, with a link: no counts, addresses or observations in the email. The page shows, for the month and the month before, with the difference: inspections completed (of those planned in the month), cancelled and did not go ahead, observations raised by severity, follow-ups opened and done, follow-ups outstanding at month end, properties overdue at month end. "Changes since the previous report" means these differences. No PDF in 8b. Summaries are sent only for months that start after 8b is deployed. | Section 10 names exactly these four figures; it addresses "the landlord or agency", not tenants. An email without figures follows the 8a rule (no record content by email) and costs nothing to keep consistent. A generated PDF is new infrastructure. | Email with counts: harmless but breaks the simple rule. A downloadable PDF: later reporting sub-project. |
| D20 | **KPI "inspection completion".** 8b records what the KPI needs (`planned_on`, `completed_at`, due dates, statuses) and shows "Completed: n of m planned" on the monthly summary. No KPI dashboard in 8b. | Matches 8a, which recorded `first_response_at` without building the KPI. KPI reporting belongs to the later reporting sub-project (blueprint section 6 "portfolio reports"). | A KPI tile on Home now: a definition the owner has not agreed. |
| D21 | Reference numbers per workspace from `record_counters` with kind `inspection`, shown as `INS-00012`. | Same as 8a D9; easy to quote on the phone. | Dates as identifiers: not unique. |
| D22 | Staff permissions: every agency admin and staff member holds `inspections.manage` until granular staff permissions (sub-project 10), as 8a D24. | Section 3 divides staff permissions by "inspections"; guessing the split before sub-project 10 would be redone. | A separate inspections role now. |
| D23 | Notifications use the 7a service with a new category `inspections` (its own email switch) and target types `inspection` and `inspection_summary`. Emails name the reference and address only (the summary email names the month only); never the message to tenants, notes, observations, comments, file names or people. | Section 12: "inspection notices" and "User notification preferences". Same personal-content rule as 7a D12 and 8a D17. | Inspection notices under `issues`: tenants could not switch one off without the other. |
| D24 | Who sees managing-side names: the managing side and landlords see staff names on timeline entries; tenants see the role label ("Agent" or "Owner") instead, applied in the backend timeline output, as the 8a ruling for complaint timelines. Attendees are free text written by the managing side and appear in the report as written. | Staff names add nothing for the tenant (8a ruling). Attendees are part of the dated record the blueprint asks for. | Names shown to everyone, as 8a issues. |

## 4. Scope

In scope (8b):

1. Migration 0018: tables `inspection_plans`, `inspections`, `inspection_updates`, `inspection_drafts`, `inspection_reports`, `inspection_acknowledgements`, `inspection_follow_ups`, `inspection_summary_runs`; guards; row-level security; grants; permissions 40 to 43 with role grants; `record_counters`, `evidence_files`, `notifications` and `notification_preferences` checks widened; `evidence_files.inspection_id` and `captured_at`.
2. Evidence: a small subject registry replacing the two-way `_pick` (the 8a ruling deferred it to 8b), the `inspection` subject with its own limits and visibility, capture time for inspection photos, staged clean-up that never touches inspection files.
3. Inspections API: plans, request, schedule, record a past inspection, reschedule, cancel, decline, did not go ahead, tenant reply, tenant comments switch, list with filters and dashboard buckets, detail per audience, timeline per audience.
4. Reports API: draft (get, save, start from previous), photo attach, publish versions, share, acknowledge, comments, follow-ups, create issue from a follow-up.
5. Monthly summary: page data endpoint, the daily-job family, runs table.
6. Notification types (section 9), the system-actor path for the job, centre titles and links.
7. Audit, erasure notice and the `inspections` retention family.
8. Infra: the jobs task gains the email settings and `ses:SendEmail`.
9. App frontend: `/inspections`, `/inspections/new`, `/inspections/:id`, `/inspections/:id/report`, `/inspections/:id/reports/:version`, `/inspections/summary`; cards on Home, property detail, tenancy detail and My tenancy; notification switch; navigation.

Out of scope for 8b: deposit reconciliation, keys returned and the move-out flow (sub-project 9 builds them on the check-out purpose); PDF reports or exports; a workspace room-template editor; files on comments; offline drafting; side-by-side comparison of two reports; automatic scheduling or reminders before a visit; KPI dashboards; tenant monthly summaries; calendar invitations; landlords recording reports themselves in an agency workspace.

## 5. Data model (migration `0018_inspections`)

Agency-owned tables follow the Foundation and 0017 rules: `agency_id`, row-level security enabled and forced with the `agency_isolation` policy (`USING` and `WITH CHECK` on `app.agency_id`), composite foreign keys that include `agency_id`, `UNIQUE (agency_id, id)` on every table referenced by a composite key, `timestamptz` timestamps, least-privilege grants to `app_user`, no `DELETE` grant on any new table, and guard triggers in the 0017 style (`RAISE EXCEPTION ... USING ERRCODE = 'check_violation'`).

### 5.1 `inspection_plans`

| Column | Type and rule |
|---|---|
| `agency_id` | uuid not null, references `agencies` |
| `property_id` | uuid not null; composite foreign key to `properties`; primary key (`agency_id`, `property_id`) |
| `interval_months` | integer, nullable, `CHECK (interval_months IN (1, 2, 3, 4, 6, 12))`; null means "No regular inspections" |
| `starts_on` | date, nullable; required when `interval_months` is set (`CHECK ((interval_months IS NULL) = (starts_on IS NULL))`) |
| `next_due_on` | date, nullable; maintained by the service (D6); null when there is no plan |
| `updated_by` | uuid not null, references `users` |
| `updated_at` | timestamptz not null default `now()` |

Index (`agency_id`, `next_due_on`) where `next_due_on IS NOT NULL`. Grants: `SELECT, INSERT, UPDATE (interval_months, starts_on, next_due_on, updated_by, updated_at)`. No guard (a plan is a setting, not a record); each change is audited.

### 5.2 `inspections`

| Column | Type and rule |
|---|---|
| `id` | uuid primary key, `gen_random_uuid()` |
| `agency_id` | uuid not null, references `agencies` |
| `reference_no` | integer not null, `CHECK (reference_no >= 1)`; `UNIQUE (agency_id, reference_no)` |
| `property_id` | uuid not null; composite foreign key to `properties` |
| `tenancy_id` | uuid, nullable; composite foreign key to `tenancies` |
| `purpose` | text not null, `CHECK (purpose IN ('routine', 'check_in', 'check_out', 'other'))` |
| `purpose_label` | text not null default `''`; 1 to 80 characters when `purpose = 'other'` and not purged, otherwise `''` |
| `status` | text not null, `CHECK (status IN ('requested', 'scheduled', 'completed', 'cancelled', 'missed'))` |
| `requested_by` | uuid, nullable, references `users` (set for landlord requests) |
| `preferred_on` | date, nullable (a landlord's preferred date) |
| `request_note` | text not null default `''`, 0 to 1,000 characters |
| `planned_on` | date, nullable; required unless `status = 'requested'` or (`status = 'cancelled'` and it was never scheduled) |
| `time_from`, `time_to` | time, nullable; both or neither; `time_to > time_from` |
| `notice_message` | text not null default `''`, 0 to 2,000 characters (D7) |
| `scheduled_by` | uuid, nullable, references `users` |
| `tenant_comments_enabled` | boolean not null default false |
| `completed_at` | timestamptz, nullable (first publication) |
| `closed_reason` | text not null default `''`, 0 to 1,000 characters (cancel, decline, did not go ahead) |
| `last_activity_at` | timestamptz not null |
| `purged_at` | timestamptz, nullable |
| `created_by` | uuid not null, references `users` |
| `created_at`, `updated_at` | timestamptz not null default `now()` |

Constraints: `UNIQUE (agency_id, id)`; `inspections_tenancy_purpose`: `purpose NOT IN ('check_in', 'check_out') OR tenancy_id IS NOT NULL`; `inspections_completed`: `(status = 'completed') = (completed_at IS NOT NULL)`; `inspections_planned`: `status IN ('requested', 'cancelled') OR planned_on IS NOT NULL`; `inspections_window`: `(time_from IS NULL) = (time_to IS NULL) AND (time_from IS NULL OR time_to > time_from)`; `inspections_text_purge`: when `purged_at` is set, `notice_message`, `request_note`, `closed_reason` and `purpose_label` are all `''`. Partial unique index `inspections_one_open_move` on (`tenancy_id`, `purpose`) where `purpose IN ('check_in', 'check_out') AND status IN ('requested', 'scheduled')` (D2).

Indexes: (`agency_id`, `status`, `planned_on`); (`property_id`, `planned_on DESC`); (`tenancy_id`); (`completed_at`) where `completed_at IS NOT NULL` (summaries).

Guard trigger `inspections_guard`:

- a purged inspection never changes again (every column frozen once `purged_at` is set; the 8a follow-up "purged records frozen");
- the four text columns change only to `''` together with setting `purged_at`, which is final, except `notice_message` while `status = 'scheduled'` or in the move from `requested` to `scheduled` (scheduling and rescheduling set it) and `closed_reason` once, when the status moves to `cancelled` or `missed`;
- status transitions only as D3 (`requested` to `scheduled` or `cancelled`; `scheduled` to `completed`, `cancelled` or `missed`; nothing leaves `completed`, `cancelled` or `missed`);
- `planned_on`, `time_from` and `time_to` change only while `status = 'scheduled'` (or in the move from `requested` to `scheduled`);
- `completed_at` is set once;
- `reference_no`, `property_id`, `tenancy_id`, `purpose`, `requested_by`, `preferred_on`, `request_note` (except at purge), `created_by` and `created_at` never change.

Grants: `SELECT, INSERT`, `UPDATE (status, planned_on, time_from, time_to, notice_message, scheduled_by, tenant_comments_enabled, completed_at, closed_reason, last_activity_at, purpose_label, request_note, purged_at, updated_at)`. No `DELETE`.

### 5.3 `inspection_updates` (the timeline)

| Column | Type and rule |
|---|---|
| `id` | uuid primary key |
| `agency_id` | uuid not null |
| `inspection_id` | uuid not null; composite foreign key to `inspections` |
| `author_user_id` | uuid not null, references `users` |
| `kind` | text not null, `CHECK (kind IN ('requested', 'scheduled', 'rescheduled', 'response', 'declined', 'cancelled', 'missed', 'published', 'shared', 'comment', 'comments_setting', 'follow_up_done', 'issue_created'))` |
| `visibility` | text not null, `CHECK (visibility IN ('everyone', 'landlords'))`; `everyone` is the managing side, landlords and tenants; `landlords` is the managing side and landlords |
| `planned_on`, `time_from`, `time_to` | date and times, nullable; set exactly for `scheduled` and `rescheduled` (a snapshot of what was proposed) |
| `response` | text, nullable, `CHECK (response IN ('suits', 'another_time'))`; set exactly for `response` |
| `report_version` | integer, nullable; set for `published` and `shared`, optional for `comment` (the version commented on) |
| `comments_enabled` | boolean, nullable; set exactly for `comments_setting` |
| `follow_up_id` | uuid, nullable; composite foreign key to `inspection_follow_ups`; set exactly for `follow_up_done` and `issue_created` |
| `issue_id` | uuid, nullable; composite foreign key to `issues`; set exactly for `issue_created` |
| `body` | text not null default `''`; 0 to 2,000 characters; required for `comment`, `declined`, `missed`, and `response` with `another_time`; optional for `cancelled` and `follow_up_done`; empty otherwise |
| `blanked_at` | timestamptz, nullable (retention) |
| `created_at` | timestamptz not null default `now()` |

Visibility by kind (check constraint `inspection_updates_visibility_by_kind`): `requested`, `declined`, `missed`, `published`, `follow_up_done`, `issue_created` are always `landlords`; `scheduled`, `rescheduled`, `response`, `cancelled`, `shared`, `comments_setting` are always `everyone`; `comment` is `everyone` when written by a tenant or by the managing side choosing "Landlords and tenants", `landlords` otherwise (checked by the service, which knows the author's role). Other consistency checks follow the 0017 `CASE kind` pattern. Index (`inspection_id`, `created_at`). Guard: the shared `case_updates_guard()` from 0017 (only blanking). Grants: `SELECT, INSERT, UPDATE (body, blanked_at)`. No `DELETE`.

Decision (recommended): a cancellation reason is shown to everyone who can see the inspection, and the form says so ("Reason (tenants will see this)"); the reason for "did not go ahead" is `landlords` only. Why: a cancelled visit concerns the tenant; a missed one may concern access the tenant refused, which is for the managing side and landlord to discuss. Alternative: both internal.

### 5.4 `inspection_drafts`

| Column | Type and rule |
|---|---|
| `agency_id` | uuid not null |
| `inspection_id` | uuid not null; composite foreign key to `inspections`; primary key (`agency_id`, `inspection_id`) |
| `revision` | integer not null default 1, `CHECK (revision >= 1)` |
| `conducted_on` | date, nullable |
| `attendees` | text not null default `''`, 0 to 500 characters |
| `tenant_present` | text not null default `not_recorded`, `CHECK (tenant_present IN ('yes', 'no', 'not_recorded'))` |
| `summary` | text not null default `''`, 0 to 5,000 characters |
| `content` | jsonb not null default `'{"rooms": [], "meters": []}'` (section 5.5) |
| `file_ids` | uuid[] not null default `'{}'` (every file id referenced by `content`, derived on save) |
| `updated_by` | uuid not null, references `users` |
| `updated_at` | timestamptz not null default `now()` |
| `purged_at` | timestamptz, nullable |

The draft is a working copy, visible to the managing side only. The row is inserted by the first save (sent with `revision` 0); later saves require the current `revision` and increment it (`UPDATE ... WHERE revision = :given`); a mismatch, or a first save when a row already exists, is a 409. Guard: once `purged_at` is set nothing changes; at purge the text columns become `''`, `content` becomes the empty shape and `file_ids` empty. Grants: `SELECT, INSERT, UPDATE (revision, conducted_on, attendees, tenant_present, summary, content, file_ids, updated_by, updated_at, purged_at)`. No `DELETE`. GIN index on `file_ids`.

### 5.5 Report content (validated by a Pydantic model before saving and again before publishing)

```
content = {
  "rooms": [                                   # 0 to 40 in a draft; 1 to 40 to publish
    {
      "id": uuid,                              # stable across drafts and versions
      "name": str (1-80),
      "condition": "good" | "fair" | "poor" | "not_inspected" | null,   # required to publish
      "notes": str (0-2000),
      "inventory_changes": str (0-2000),
      "photo_ids": [uuid] (0-30),
      "observations": [                        # 0 to 30 per room
        {"id": uuid, "text": str (1-1000), "severity": "info" | "minor" | "attention" | "urgent",
         "follow_up": bool, "photo_ids": [uuid] (0-10)}
      ]
    }
  ],
  "meters": [                                  # 0 to 10
    {"id": uuid, "type": "electricity" | "gas" | "water" | "heat" | "other",
     "label": str (0-80), "serial": str (0-40), "reading": str (1-20, digits, one decimal point allowed),
     "unit": str (0-10), "photo_id": uuid | null}
  ]
}
```

Every referenced file must be linked to this inspection, not purged and `pending` or `clean` (checked on save and on publish). At most 200 distinct file references (the per-inspection file cap). Ids are generated by the client for new rooms, observations and meters and must be unique within the content.

### 5.6 `inspection_reports` (immutable versions)

| Column | Type and rule |
|---|---|
| `id` | uuid primary key |
| `agency_id` | uuid not null |
| `inspection_id` | uuid not null; composite foreign key to `inspections` |
| `version_no` | integer not null, `CHECK (version_no >= 1)`; `UNIQUE (inspection_id, version_no)` |
| `conducted_on` | date not null, not in the future |
| `attendees`, `tenant_present`, `summary` | as the draft |
| `content` | jsonb not null (the validated content) |
| `file_ids` | uuid[] not null |
| `observations_total` | integer not null (observations in this version) |
| `observations_new` | integer not null (observation ids not in the previous version; what the monthly summary counts as "raised") |
| `change_note` | text not null default `''`; 1 to 1,000 characters for `version_no >= 2` while not purged; `''` for version 1 |
| `published_by` | uuid not null, references `users` |
| `published_at` | timestamptz not null default `now()` |
| `shared_with_tenants_at` | timestamptz, nullable (set once) |
| `shared_by` | uuid, nullable, references `users` |
| `purged_at` | timestamptz, nullable |

Constraints: `UNIQUE (agency_id, id)`; `UNIQUE (agency_id, inspection_id, version_no)`; `inspection_reports_text_purge` (when purged: `attendees`, `summary`, `change_note` are `''`, `content` is the empty shape, `file_ids` empty). GIN index on `file_ids`; index (`published_at`).

Guard trigger `inspection_reports_guard`: every column is frozen after insert except (a) `shared_with_tenants_at` and `shared_by`, null to a value once, and (b) the purge, which blanks the text and content together with setting `purged_at`, which is final. Grants: `SELECT, INSERT`, `UPDATE (shared_with_tenants_at, shared_by, attendees, summary, content, file_ids, change_note, purged_at)`. No `DELETE`.

### 5.7 `inspection_acknowledgements`

`agency_id`, `report_id` (composite foreign key to `inspection_reports`), `user_id` (references `users`), `acknowledged_at` timestamptz not null default `now()`; primary key (`agency_id`, `report_id`, `user_id`). Insert only: grants `SELECT, INSERT`. No `UPDATE`, no `DELETE`.

### 5.8 `inspection_follow_ups`

| Column | Type and rule |
|---|---|
| `id` | uuid primary key |
| `agency_id` | uuid not null |
| `inspection_id` | uuid not null; composite foreign key to `inspections` |
| `report_id` | uuid not null; composite foreign key to `inspection_reports` (the version that raised it) |
| `observation_id` | uuid not null; `UNIQUE (inspection_id, observation_id)` |
| `status` | text not null default `open`, `CHECK (status IN ('open', 'done'))` |
| `done_note` | text not null default `''`, 0 to 1,000 characters |
| `done_by` | uuid, nullable, references `users` |
| `done_at` | timestamptz, nullable; `(status = 'done') = (done_at IS NOT NULL)` |
| `issue_id` | uuid, nullable; composite foreign key to `issues` (D17) |
| `created_at` | timestamptz not null default `now()` |
| `purged_at` | timestamptz, nullable |

The observation's text, room and severity are read from the report version (not copied), so a purge removes them with the report. Guard: `done` is final; `done_at`, `done_by` and `issue_id` set once; `done_note` changes only to `''` at purge; frozen once purged. Index (`agency_id`, `status`). Grants: `SELECT, INSERT, UPDATE (status, done_note, done_by, done_at, issue_id, purged_at)`. No `DELETE`.

### 5.9 `inspection_summary_runs`

`id` uuid primary key; `agency_id` uuid not null references `agencies`; `period` date not null `CHECK (extract(day FROM period) = 1)`; `recipients` integer not null; `created_at` timestamptz not null default `now()`; `UNIQUE (agency_id, period)`; `UNIQUE (agency_id, id)`. Grants: `SELECT, INSERT`. The unique key makes a repeated run a no-op.

### 5.10 Changes to 0017 and 0016 tables

- `record_counters.kind`: `CHECK (kind IN ('issue', 'complaint', 'inspection'))`.
- `evidence_files`:
  - `subject_type`: `CHECK (subject_type IN ('issue', 'complaint', 'inspection'))`;
  - new column `inspection_id` uuid, nullable, composite foreign key to `inspections`;
  - new column `captured_at` timestamptz, nullable (D15; only for `inspection` images);
  - `evidence_subject` widened: `inspection_id` only when `subject_type = 'inspection'`; `captured_at` only when `subject_type = 'inspection'`;
  - `evidence_files_guard` widened: `inspection_id` set once (null to a value); `captured_at` never changes;
  - grant `UPDATE (inspection_id)` added;
  - index (`inspection_id`); the staged index is recreated with `WHERE issue_id IS NULL AND complaint_id IS NULL AND inspection_id IS NULL`.
- `notifications.category` and `notification_preferences.category`: add `'inspections'`.
- `notifications.target_type`: add `'inspection'` and `'inspection_summary'`.
- Downgrade: lifts row-level security as 0017 did, deletes notification rows and preferences with the new values, deletes `evidence_files` rows with `subject_type = 'inspection'` (their objects stay in S3 until the bucket lifecycle or a manual clean; the downgrade is for development only, said in the migration docstring), restores the 0017 checks, index and guard, then drops the new tables, functions and permissions.

### 5.11 Permissions and roles (same migration)

| Id | Permission | Description | Granted to |
|---|---|---|---|
| 40 | `inspections.view` | See inspections of your properties, or of your tenancy and the reports shared with you | `agency_admin`, `agency_staff`, `owner_landlord`, `landlord`, `tenant` |
| 41 | `inspections.manage` | Act as the managing side for inspections: plans, scheduling, reports, sharing, follow-ups | `agency_admin`, `agency_staff`, `owner_landlord` |
| 42 | `inspections.request` | Request an inspection of a property you are a landlord of | `landlord` |
| 43 | `inspections.respond` | Reply to proposed visits, acknowledge and comment on reports shared with you | `landlord`, `tenant` |

`applicant` gets none. `owner_landlord` is granted explicitly (0011 copied permissions once). A tenant's reply is limited to tenants of the tenancy by the resolver; a landlord's use of `inspections.respond` covers acknowledgement and comments only. Upgrade and downgrade are tested as the non-superuser owner.

### 5.12 Settings

| Setting | Default | Use |
|---|---|---|
| `PP_INSPECTION_RETENTION_YEARS` | 6 | Section 10.3 |
| `PP_INSPECTION_MAX_FILES` | 200 | D15, files per inspection |
| `PP_INSPECTION_FILES_PER_BATCH` | 10 | D15, files per attach call |

Comments and replies count against the existing `PP_CASE_UPDATE_RATE_PER_HOUR` (60) with a new limiter kind `inspection-update`; new requests and inspections against `PP_CASE_RATE_PER_HOUR` (10) with kind `inspection`. No new rate settings.

## 6. Access

### 6.1 Resolver

`InspectionResolver`, kind `inspection`, returns a level:

- `manage`: the caller holds `inspections.manage` (row-level security still applies);
- `landlord`: the caller is a landlord of the property (`property_landlords`) and does not hold `inspections.manage`;
- `tenant`: the inspection has a tenancy, the caller is on it (`tenancy_tenants`), and its status is not `requested`;
- none otherwise (404).

Checked on every request, so a tenant removed from the tenancy or a landlord removed from the property loses access at once. Unknown and invisible ids both return 404. Note: ending a tenancy removes the tenant membership of people with no other active tenancy (tenancies service), so most former tenants lose the workspace entirely; check-out reports should be shared and acknowledged before the tenancy is ended (open question 14.9).

### 6.2 Access matrix per role

| Action | Agency admin | Agency staff | Owner landlord (self-managed) | Landlord (agency workspace, or co-owner) | Tenant | Applicant |
|---|---|---|---|---|---|---|
| See the Inspections area | Yes | Yes | Yes | Yes (their properties) | Yes (their tenancy) | No |
| View or set a property's plan | Set | Set | Set | View | No | No |
| Request an inspection | No (they schedule) | No | No | Yes, their properties | No | No |
| Schedule, record a past visit, reschedule, cancel, decline a request, mark "did not go ahead" | Yes | Yes | Yes | No | No | No |
| See requests | Yes | Yes | Yes | Yes (their properties) | No | No |
| See a scheduled visit and its message | Yes | Yes | Yes | Yes | Yes | No |
| Reply to a proposed visit | No | No | No | No | Yes, active tenancy | No |
| Edit the draft, attach photos, publish | Yes | Yes | Yes | No | No | No |
| See published versions | All | All | All | All | Shared ones only | No |
| Share a version with tenants, switch tenant comments | Yes | Yes | Yes | No | No | No |
| Acknowledge a version | No | No | No | Yes | Yes, shared versions | No |
| Comment | Yes (chooses audience) | Yes | Yes | Yes (landlords only) | Yes, when enabled, shared version, active tenancy | No |
| See follow-ups | Yes | Yes | Yes | Yes | No | No |
| Mark a follow-up done, create an issue from it | Yes | Yes | Yes | No | No | No |
| Monthly summary | Workspace | Workspace | Workspace | Their properties | No | No |
| Download photos and files | Draft and all versions | Same | Same | Files in any published version | Files in shared versions | No |

A refused action returns 403 with an audit row (`outcome=denied`). Every new route joins the isolation matrix (cookie and bearer, each role, other agency) and the route coverage test.

### 6.3 What each audience sees

| Field | Managing side | Landlord of the property | Tenant of the tenancy |
|---|---|---|---|
| Reference, purpose, status, planned date and time window, address | Yes | Yes | Yes (not while `requested`) |
| Message to the tenants | Yes | Yes | Yes |
| Request note, preferred date, requester | Yes | Yes | No |
| Tenant replies | Yes | Yes | Yes (their household's) |
| Draft | Yes | No | No |
| Report versions | All | All | Shared ones |
| Comments | All | All | `everyone` ones |
| Acknowledgements (who and when) | Yes | Yes | Their household's |
| Follow-ups and linked issue | Yes | Yes | No |
| Cancellation reason | Yes | Yes | Yes |
| "Did not go ahead" reason, decline reason | Yes | Yes | No |
| Staff names on timeline entries | Yes | Yes | No (role label, D24) |
| Plan and next due date | Yes | Yes | No |

The server filters `landlords` entries out of a tenant's timeline before pagination, so counts and cursors never reveal them (as 8a complaints).

## 7. API

All routes under `/api/v1`, Foundation conventions (problem JSON, CSRF on cookie writes, cursor pagination with `Page[T]`, `X-Membership-Id` for bearer). Lock order for writes: property, tenancy, inspection (matching 8a).

### 7.1 Plans

| Method | Path | Body | Access | Success |
|---|---|---|---|---|
| GET | `/properties/{id}/inspection-plan` | | `inspections.manage`, or landlord of the property | `PlanOut` (`interval_months`, `starts_on`, `next_due_on`, `overdue`) |
| PUT | `/properties/{id}/inspection-plan` | `interval_months` (or null), `starts_on` | `inspections.manage`; property not archived | `PlanOut` |

### 7.2 Inspections

| Method | Path | Body | Access | Success |
|---|---|---|---|---|
| GET | `/inspections?status=&purpose=&property_id=&tenancy_id=&bucket=&cursor=&limit=` | | `inspections.view` + resolver | `Page[InspectionListItem]`; `bucket` is `upcoming`, `overdue`, `awaiting_report`, `requests` or `awaiting_acknowledgement` (section 7.6) |
| GET | `/inspections/summary` | | `inspections.view` | dashboard counts per bucket for the caller (section 7.6) |
| POST | `/inspections` | managing side: `property_id`, `tenancy_id` (optional), `purpose`, `purpose_label`, `planned_on`, `time_from`, `time_to`, `notice_message`, `tenant_comments_enabled`; landlord: `property_id`, `tenancy_id` (optional), `purpose`, `purpose_label`, `preferred_on`, `request_note` | `inspections.manage` (scheduled) or `inspections.request` on the property (requested); rate limited | 201 `InspectionOut` |
| GET | `/inspections/{id}` | | resolver | `InspectionOut` for the caller's level |
| GET | `/inspections/{id}/updates?cursor=&limit=` | | resolver | `Page[InspectionUpdateOut]`, oldest first, filtered by level |
| POST | `/inspections/{id}/schedule` | `planned_on`, `time_from`, `time_to`, `notice_message` | `inspections.manage`; status `requested` (schedules it) or `scheduled` (reschedules) | `InspectionOut` |
| POST | `/inspections/{id}/cancel` | `reason` (optional, 0 to 1,000) | `inspections.manage`; status `scheduled` | `InspectionOut` |
| POST | `/inspections/{id}/decline` | `reason` (1 to 1,000) | `inspections.manage`; status `requested` | `InspectionOut` (status `cancelled`) |
| POST | `/inspections/{id}/missed` | `reason` (1 to 1,000) | `inspections.manage`; status `scheduled`; `planned_on` today or earlier | `InspectionOut` |
| POST | `/inspections/{id}/response` | `response` (`suits` or `another_time`), `note` (required for `another_time`) | `inspections.respond`, level `tenant`, tenancy `active`, status `scheduled`, `planned_on` today or later; rate limited | 201 `InspectionUpdateOut` |
| PATCH | `/inspections/{id}` | `tenant_comments_enabled` | `inspections.manage`; status not `cancelled` or `missed` | `InspectionOut` |

Creating a scheduled inspection with `planned_on` before today records a visit that already happened: no notice is sent and the form calls it "Record an inspection that has already taken place". Proposing a visit for today or later notifies (section 9). The tenancy, when given, must be on the property and in an allowed status for the purpose (D1). Creation runs in one transaction: reference number, insert, the first update (`requested` or `scheduled`), in-app notifications, audit; emails after commit.

### 7.3 Draft and photos

| Method | Path | Body | Access | Success |
|---|---|---|---|---|
| GET | `/inspections/{id}/draft` | | `inspections.manage` | `DraftOut`; before the first save it returns the starter rooms with `revision` 0 and nothing is stored, so opening the editor does not count as "a draft exists" (section 7.6) |
| PUT | `/inspections/{id}/draft` | `revision`, `conducted_on`, `attendees`, `tenant_present`, `summary`, `content` | `inspections.manage`; status `scheduled` or `completed` | `DraftOut` with the new `revision` |
| POST | `/inspections/{id}/draft/start-from-previous` | `revision`, `include` (`rooms` or `rooms_and_notes`) | `inspections.manage`; the property has a published report on another inspection | `DraftOut` (photos are never copied) |
| POST | `/inspections/{id}/files/presign` | `filename`, `size_bytes` | `inspections.manage`; status `scheduled` or `completed` | `{"file_id", "upload", "max_bytes"}` |
| POST | `/inspections/{id}/files` | `file_ids` (1 to 10) | `inspections.manage` | `[FileOut]` (links the confirmed files to the inspection; confirm is the shared `/evidence/{file_id}/confirm`) |

`FileOut` gains `captured_at` (null for issue and complaint files) and `created_at`.

### 7.4 Reports, acknowledgements and comments

| Method | Path | Body | Access | Success |
|---|---|---|---|---|
| POST | `/inspections/{id}/reports` | `revision` (of the draft), `change_note` (version 2 onwards), `share_with_tenants` (bool) | `inspections.manage`; status `scheduled` or `completed` | 201 `ReportOut` |
| GET | `/inspections/{id}/reports` | | resolver; tenants get shared versions only | `[ReportListItem]` newest first |
| GET | `/inspections/{id}/reports/{version}` | | resolver; tenants: shared versions only (otherwise 404) | `ReportOut` |
| POST | `/inspections/{id}/reports/{version}/share` | | `inspections.manage`; the inspection has a tenancy; not already shared | `ReportOut` |
| POST | `/inspections/{id}/reports/{version}/acknowledge` | | `inspections.respond`; level `landlord`, or `tenant` with the version shared and the tenancy `active` | 201 `{"acknowledged_at"}`; a repeat returns 200 with the first time |
| POST | `/inspections/{id}/comments` | `body` (1 to 2,000), `report_version` (optional), `audience` (managing side only: `landlords` or `everyone`) | D14 rules; rate limited | 201 `InspectionUpdateOut` |

Publishing runs in one transaction: lock the inspection and the draft, check the revision, validate the content for publication (section 5.5), check every referenced file, compute `observations_total` and `observations_new`, insert the version with the next number, create follow-ups for new flagged observations, set `completed` and `completed_at` on the first publication, recompute the plan's `next_due_on` for a first `routine` or `check_in` publication, write `published` (and `shared` if shared) updates, notifications, audit.

### 7.5 Follow-ups

| Method | Path | Body | Access | Success |
|---|---|---|---|---|
| GET | `/inspection-follow-ups?status=&property_id=&cursor=&limit=` | | `inspections.manage`, or landlord (their properties) | `Page[FollowUpOut]` |
| GET | `/inspections/{id}/follow-ups` | | level `manage` or `landlord` | `[FollowUpOut]` |
| POST | `/inspection-follow-ups/{id}/done` | `note` (0 to 1,000) | `inspections.manage`; status `open` | `FollowUpOut` |
| POST | `/inspection-follow-ups/{id}/issue` | `category`, `title` (1 to 120), `description` (1 to 5,000) | `inspections.manage` and `issues.manage`; no issue linked yet; property not archived | 201 `{"issue_id", "reference"}` |

`FollowUpOut`: `id`, `inspection_id`, `inspection_reference`, `address`, `room_name`, `observation_text`, `severity`, `raised_in_version`, `in_latest_version`, `status`, `done_note`, `done_by_name`, `done_at`, `issue` (`id`, `reference`, `status`, or null). Creating the issue calls the 8a managing-side record function inside the same transaction (tenancy only when it is `active`; otherwise property-level), so the issue's own notifications and audit run as usual, and writes the `issue_created` update.

### 7.6 Dashboard buckets and the monthly summary

Buckets, computed in Europe/London dates:

- `upcoming`: `scheduled`, `planned_on` from today to 14 days ahead.
- `overdue`: (a) a property whose plan's `next_due_on` is before today with no `scheduled` inspection on or after that date and no `completed` routine or check-in inspection since; or (b) a `scheduled` inspection whose `planned_on` is before today and which has no draft yet. List rows for (a) are property rows ("Inspection due since {date}").
- `awaiting_report`: `scheduled`, `planned_on` before today, a draft exists (blueprint "awaiting report review").
- `requests`: `requested` (managing side and landlords).
- `awaiting_acknowledgement`: for landlords and tenants, the latest version they can see that they have not acknowledged.

`GET /inspections/summary` returns the counts per bucket the caller can see (tenants: `upcoming` and `awaiting_acknowledgement` only, plus replies outstanding: scheduled visits on their tenancy they have not replied to).

| Method | Path | Access | Success |
|---|---|---|---|
| GET | `/inspections/monthly?month=YYYY-MM` | `inspections.manage` (workspace) or landlord (their properties); months from the 8b release to last month | `MonthlySummaryOut` |

`MonthlySummaryOut`: `month`, `scope` (`workspace` or `my_properties`), and for the month and the previous month: `planned`, `completed`, `cancelled`, `missed`, `observations_raised` by severity (from `observations_new`), `follow_ups_opened`, `follow_ups_done`, `follow_ups_outstanding_at_end`, `properties_overdue_at_end`; plus `differences` and `properties` (`property_id`, `address`, `completed`, `observations_raised`, `follow_ups_outstanding`). Outstanding at month end counts follow-ups created on or before the last day and not done by then; overdue at month end uses plans and inspections as recorded (plans are settings, so a later plan change can alter past months; the page says "Figures are worked out from the records as they are now").

### 7.7 Shapes

`InspectionListItem`: `id`, `reference` (`INS-00012`), `purpose`, `purpose_label`, `status`, `property_id`, `address`, `tenancy_id`, `planned_on`, `time_from`, `time_to`, `latest_version`, `tenant_response` (`suits`, `another_time`, `none`; managing side and landlords), `bucket_flags`. `InspectionOut` adds `notice_message`, `request` (`requested_by_name`, `preferred_on`, `note`; not for tenants), `scheduled_by_label`, `tenant_comments_enabled`, `completed_at`, `closed_reason` (per 6.3), `has_draft` (managing side), `can_schedule`, `can_reply`, `can_edit_report`, `can_comment`, `can_share`, `purged`. `InspectionUpdateOut`: `id`, `kind`, `visibility` (managing side and landlords only), `author` (`name` or role label per D24, `role_label`, `is_me`), `planned_on`, `time_from`, `time_to`, `response`, `report_version`, `comments_enabled`, `follow_up_id`, `issue` (reference), `body`, `blanked`, `created_at`. `ReportOut`: `version`, `conducted_on`, `attendees`, `tenant_present`, `summary`, `content` (with each photo as `FileOut`), `change_note`, `published_by` (name or role label), `published_at`, `shared_with_tenants_at`, `acknowledgements` (per 6.3: `name`, `role_label`, `acknowledged_at`), `my_acknowledgement`, `purged`.

### 7.8 Messages (verbatim)

| Case | Status | Message |
|---|---|---|
| Inspection unknown or not visible | 404 | "inspection not found" |
| Report version unknown or not shared with a tenant | 404 | "report not found" |
| Follow-up unknown or not visible | 404 | "follow-up not found" |
| Property or tenancy not visible | 404 | "property not found" / "tenancy not found" (as existing routes) |
| Not allowed to schedule or request here | 403 | "You cannot arrange an inspection here" |
| Not allowed to reply, acknowledge or comment here | 403 | "You cannot respond to this inspection" |
| Tenant comments off | 403 | "Comments are turned off for this inspection" |
| Property archived | 409 | "This property is archived" |
| Tenancy not active | 409 | "Choose an active tenancy for this inspection" |
| Second open check-in or check-out | 409 | "This tenancy already has an open {check-in or check-out} inspection" |
| Action not allowed in the current status | 409 | "This inspection is {status label}, so this cannot be done" |
| Reply to a visit in the past | 409 | "This visit date has passed" |
| Tenancy not active (tenant reply, acknowledgement, comment) | 409 | "This tenancy is not active, so you cannot add to it" |
| Draft changed by someone else | 409 | "This draft was changed by someone else. Reload to see the latest version." |
| Version already shared | 409 | "This report version is already shared with the tenants" |
| Follow-up already done | 409 | "This follow-up is already done" |
| Follow-up already has an issue | 409 | "An issue has already been created for this follow-up" |
| Purged inspection | 409 | "This inspection was removed under the retention policy" |
| Purpose unknown | 422 | "Choose a purpose" |
| Other purpose without a label | 422 | "Say what this inspection is for in up to 80 characters" |
| Planned date missing | 422 | "Choose a date" |
| Time window incomplete or reversed | 422 | "Enter both times, with the end after the start" |
| Message too long | 422 | "Enter up to 2,000 characters" |
| Reason missing where required | 422 | "Give a reason" |
| Note missing for "Ask for another time" | 422 | "Say which times would suit you better" |
| Interval not offered | 422 | "Choose how often to inspect" |
| Plan without a start date | 422 | "Choose when the first inspection is due" |
| Date carried out missing or in the future | 422 | "Enter the date the inspection was carried out (not in the future)" |
| No rooms at publication | 422 | "Add at least one room before publishing" |
| Room without a condition at publication | 422 | "Choose a condition for every room before publishing" |
| Room name length | 422 | "Enter a room name of up to 80 characters" |
| Observation text length | 422 | "Describe the observation in up to 1,000 characters" |
| Too many rooms, observations or meters | 422 | "This report has reached the limit of {limit} {items}" |
| Meter reading format | 422 | "Enter the reading as digits, for example 012345.6" |
| What changed missing (version 2 onwards) | 422 | "Say what changed in this version" |
| Referenced file not usable | 422 | "One of the photos cannot be used. Remove it and try again." |
| Too many files in one batch | 422 | "You can add up to 10 files at a time" |
| Inspection file cap | 422 | "This inspection already has the maximum of 200 photos and files" |
| Comment empty or too long | 422 | "Enter a comment of up to 2,000 characters" |
| File type, size, unreadable image, upload expired, scanning, refused, purged | as 8a | the 8a evidence messages, unchanged |
| Too many requests, replies or comments | 429 | the existing rate-limit problem, `Retry-After` 3600 |

## 8. Evidence changes

- **Subject registry.** `app/evidence/files.py` replaces `_pick` with a registry: each subject type registers its record column, its update column (none for inspections), its view permission, its per-batch and per-record limits and their messages, and a visibility function. An unregistered subject type still raises `ValueError` (never falls into another path). Issues and complaints register exactly their 8a behaviour; their tests must pass unchanged.
- **Inspection visibility.** A linked inspection file is visible: at level `manage`, always; at level `landlord`, when its id is in `file_ids` of any published version; at level `tenant`, when its id is in `file_ids` of a version shared with tenants. Otherwise 404. Staged files stay visible to their uploader only. The evidence router's permission dependency gains `inspections.view`.
- **Linking.** `link()` takes the limits from the registry and treats a file as unlinked only when all three record ids are null. For inspections the update id is null; files are linked to the inspection by `POST /inspections/{id}/files`.
- **Capture time.** `clean_evidence_image` gains an option to return EXIF `DateTimeOriginal` (with `OffsetTimeOriginal` when present, otherwise read as Europe/London) before the metadata is dropped; values before 2000 or more than one day after the upload are ignored. Only `inspection` confirms store it. Nothing else from EXIF is kept.
- **Staged clean-up.** The 8a `cases` family's staged condition gains `inspection_id IS NULL` so it never deletes inspection photos.
- **Unused inspection files.** Files linked to an inspection but referenced by neither its draft nor any version are deleted by the `inspections` retention family 7 days after upload (a photo removed from the draft before publication).

## 9. Notifications (on the 7a service)

New category `inspections` (D23); target types `inspection` (link `/inspections/{id}`) and `inspection_summary` (link `/inspections/summary?month=YYYY-MM`). Notification rows store no text. The actor is never notified. "Tenants of the tenancy" means people on the tenancy who hold an active `tenant` membership. The "responsible manager" of an inspection is its `scheduled_by` while they still hold `inspections.manage`, otherwise every holder of `inspections.manage`.

### 9.1 Types

| Type | Recipients | Email |
|---|---|---|
| `inspection.requested` | Every holder of `inspections.manage`; other landlords of the property | Yes |
| `inspection.proposed` (scheduled for today or later, including a request being scheduled) | Tenants of the tenancy; landlords of the property; the requester | Yes |
| `inspection.rescheduled` | Same as `proposed` | Yes |
| `inspection.cancelled` (including a declined request) | Tenants (not for a declined request); landlords; the requester | Yes |
| `inspection.reply` (tenant reply) | The responsible manager; landlords | Yes to the manager, in-app for landlords; read-to-unread rule |
| `inspection.missed` | Landlords | No (in-app) |
| `inspection.report_published` | Landlords | Yes |
| `inspection.report_shared` | Tenants of the tenancy | Yes |
| `inspection.comment` | Managing side (publisher of the latest version, else responsible manager) for tenant and landlord comments; landlords for tenant comments and managing-side comments; tenants for `everyone` managing-side comments | Yes, with the read-to-unread rule |
| `inspection.acknowledged` | The publisher of that version | No (in-app) |
| `inspection.summary_ready` | Landlords with a property that had a plan or an inspection in the month; every holder of `inspections.manage` | Yes |

Landlord comments never notify tenants; requests, missed visits and follow-ups never notify tenants.

### 9.2 Wording (verbatim)

In-app titles (composed at read time):

| Type | Title |
|---|---|
| `inspection.requested` | "An inspection of {address} has been requested ({reference})" |
| `inspection.proposed` | "An inspection visit to {address} has been proposed ({reference})" |
| `inspection.rescheduled` | "The proposed inspection visit to {address} has changed ({reference})" |
| `inspection.cancelled` | "The inspection of {address} has been cancelled ({reference})" |
| `inspection.reply` | "The tenant has replied about inspection {reference} at {address}" |
| `inspection.missed` | "Inspection {reference} at {address} did not go ahead" |
| `inspection.report_published` | "A new inspection report for {address} is ready ({reference})" |
| `inspection.report_shared` | "An inspection report for {address} has been shared with you ({reference})" |
| `inspection.comment` | "New comment on inspection {reference} at {address}" |
| `inspection.acknowledged` | "An inspection report for {address} has been acknowledged ({reference})" |
| `inspection.summary_ready` | "Your inspection summary for {month} is ready" |

Emails: subject equal to the title; body "{title}.\n\nSign in to see it: {app_url}{link}\n". The tenant's `proposed` and `rescheduled` emails add "You can reply in the app to say whether this time suits you.\n\n" before the link. No email contains the date or time of a visit, the message to the tenants, a note, a reason, an observation, a comment, a file name, a count or a person's name. Words such as "proposed" are chosen so no title or email suggests the visit is a right.

Preferences: `/profile` gains an "Inspections" switch labelled "Email me", with the existing note.

### 9.3 Notifications from the daily job

`notify` and `deliver` take a `Ctx` today. 8b adds a small `Actor` value (`db`, `agency_id`, `user_id` or None) that both accept (a `Ctx` provides one), so the summary family can write in-app entries and send emails without a request. With no actor, nobody is excluded as "the actor". `deliver` keeps one short transaction per email and sets the agency scope each time. The plan must confirm that the jobs role can read recipients' email addresses under the agency scope, as the API does.

The `inspection-summaries` family (per agency, `each_agency`): if `inspection_summary_runs` has no row for the previous month and that month started after the 8b release date (a constant in the module), compute the recipients, insert the run row (the unique key makes concurrent or repeated runs no-ops), write the in-app entries in the same transaction, commit, then send the emails. Output gains `inspection_summaries_sent` (workspaces) and `inspection_summary_notifications`. A failure in one agency is logged and retried on the next daily run.

## 10. Audit, erasure and retention

### 10.1 Audit

Metadata holds ids and codes only, never messages, notes, observations, comments, attendees, file names or addresses:

| Action | Target | Metadata |
|---|---|---|
| `inspection.plan` | property | `interval_months`, `starts_on` |
| `inspection.request`, `inspection.schedule`, `inspection.reschedule` | inspection | `property_id`, `tenancy_id`, `purpose`, `planned_on`, `past_visit` (bool) |
| `inspection.cancel`, `inspection.decline`, `inspection.missed` | inspection | `from_status` |
| `inspection.reply` | inspection | `response` |
| `inspection.draft_save` | inspection | `revision`, `file_count` |
| `inspection.publish` | inspection | `version`, `shared` (bool), `observations_total`, `observations_new`, `follow_ups_created` |
| `inspection.share`, `inspection.acknowledge` | inspection | `version` |
| `inspection.comment` | inspection | `update_id`, `visibility`, `report_version` |
| `inspection.comments_setting` | inspection | `enabled` |
| `inspection.follow_up_done`, `inspection.issue_created` | inspection | `follow_up_id`, `issue_id` |
| `evidence.upload`, `evidence.download` | inspection | `file_id`, `content_type` (as 8a) |
| `inspection.purge`, `inspection.summary` | none | counts |

Reads of lists, records, reports and timelines are not audited; file downloads are (as 8a).

### 10.2 Erasure

- Inspections, replies, comments and acknowledgements a person wrote stay while inside retention: they are part of the property's condition record. The person shows as "Erased person". The erase notice adds "Inspection replies and comments they wrote are kept until {date}, then removed." (or, while the tenancy has no end date, "until {years} years after the tenancy ends").
- No new erasure blocker: a tenant on an active tenancy is already blocked by `active_tenancy`, staff by `staff_member`, owners by `owns_workspace_properties`. A landlord with an open request is not blocked; the request stays and shows "Erased person".
- When a staff membership ends, `scheduled_by` stays for history; the "responsible manager" rule (section 9) treats them as absent.
- Photos are not changed by erasure; they follow retention.

### 10.3 Retention

A new family `inspections` in the daily `purge-applications` job, per agency with `each_agency`, one transaction per agency:

- Inspections with a tenancy that has ended: kept until `PP_INSPECTION_RETENTION_YEARS` (6) after the later of the tenancy's end date and the inspection's `last_activity_at`. Inspections on an active tenancy are never purged. Inspections without a tenancy: 6 years after `last_activity_at`, once `completed`, `cancelled` or `missed`. `requested` and `scheduled` inspections are never purged.
- Each purge starts with `SELECT ... FOR UPDATE` on the inspection row `WHERE purged_at IS NULL` (the 8a follow-up N-1), then deletes every linked evidence object and thumbnail (only the jobs role may delete), blanks file names, the draft, every version's text and content, update bodies, follow-up notes and the inspection's text columns, and sets `purged_at` on each. A storage failure skips that inspection until the next run (logged), as 8a.
- Rows are kept, so references, purposes, statuses, dates, version numbers, observation counts and acknowledgement times remain.
- Unused inspection files (section 8) older than 7 days: objects deleted, rows marked purged.
- Idempotent: purged rows are skipped. Output gains `inspections_purged` and `unused_inspection_files_purged`; audited as `inspection.purge` with counts.

Notification centre: the `inspection` branch of `_targets` skips purged inspections, so their entries show the 7a "gone" title. 8b applies the same one-line filter to the `issue` and `complaint` branches (the 8a final-review follow-up on purged cases in the centre).

All periods are proposals subject to legal advice for the launch jurisdiction (open question 14.10). Six years matches agreements and issues; check-in and check-out reports matter for deposit disputes, which are normally raised within months of the tenancy ending.

## 11. Frontend (existing app)

Dates as `14 Jan 2027`, times as `10:30`, Europe/London. Status labels: "Requested", "Scheduled", "Completed", "Cancelled", "Did not go ahead". Purpose labels: "Routine inspection", "Check-in", "Check-out", and the label for "Other". Severity: "For information", "Minor", "Needs attention", "Urgent". Condition: "Good", "Fair", "Poor", "Not inspected". Reply labels: "This time suits me", "Asked for another time", "No reply yet". "{Agent}" below means "your agent" in an agency workspace and "the owner" in a self-managed one.

| Route or component | Who | Content |
|---|---|---|
| `/inspections` (replaces the coming-soon page) | `inspections.view` | Title "Inspections". Tabs for the managing side: "Upcoming", "Overdue", "Awaiting report", "Requests", "All"; landlords: "Upcoming", "Overdue", "To acknowledge", "Requests", "All"; tenants: "Upcoming", "Reports". Filters: purpose, status, property (managing side and landlords). Rows: reference, purpose, address, date and time window, status badge, latest version ("Report v2"), tenant reply (managing side and landlords). Overdue property rows: "{address}: inspection due since {date}" with "Schedule". Buttons: managing side "Schedule an inspection"; landlords "Request an inspection". Link "Monthly summary" (managing side and landlords). Empty state: "No inspections yet" |
| `/inspections/new`, managing side | `inspections.manage` | Title "Schedule an inspection". Fields "Property" (search by address), "Tenancy" (optional; required for check-in and check-out), "Purpose", "What is it for?" (Other only), "Date", "From" and "To" (optional), "Message to the tenants" (hint "Include any notice or access details you need to give. The app does not add any legal wording."), "Allow tenants to comment on reports". Note above the button: "Check the notice and consent needed for this property before you propose a visit. The app does not check notice periods or give anyone a right of entry." A date in the past changes the title to "Record an inspection that has already taken place", hides the message field and shows "Tenants are not notified about a past visit." Button "Propose visit" (past: "Record inspection"). From a request, the form is prefilled and the title is "Schedule requested inspection" |
| `/inspections/new`, landlord | `inspections.request` | Title "Request an inspection". Fields "Property", "Purpose", "Preferred date" (optional), "Note for {Agent}" (optional). Note: "{Agent} will arrange the visit and contact the tenants." Button "Send request". Confirmation "Request {reference} sent" |
| `/inspections/:id`, managing side | level `manage` | Header: reference, purpose, status badge, address, tenancy, "Planned for {date}, {from} to {to}" with "Change date" (reschedule dialog with the same fields and note), "Cancel visit" (asks "Reason (tenants will see this)"), "Did not go ahead" (from the planned date; asks "What happened?", note "Only you and the landlords will see this"). Requested: request details ("Requested by {name} on {date}", preferred date, note) with "Schedule" and "Decline" (asks "Why are you declining?"). "Tenant comments: On / Off" switch. Tenant replies panel ("This time suits me" / "Asked for another time: {note}" / "No reply yet"). Reports panel: versions newest first ("Version 2, published {date} by {name}", "Shared with tenants" or "Not shared", acknowledgements) and "Write report" or "Edit draft" or "Publish a correction". Follow-ups panel. Timeline oldest first; `landlords` entries marked "Not visible to tenants". Comment box with audience choice "Landlords only" (default) / "Landlords and tenants" |
| `/inspections/:id`, landlord | level `landlord` | Header as above without actions; request details if they requested it; tenant replies; reports with "Acknowledge" on each unacknowledged version; follow-ups (read only, with linked issue reference and status); timeline (staff names shown); comment box with note "Tenants will not see your comments" |
| `/inspections/:id`, tenant | level `tenant` | Notice block: "{Agent} has proposed an inspection visit on {date}, between {from} and {to}." (no times: "on {date}"), "Purpose: {purpose}", "Message from {Agent}:" followed by the message when there is one, and the footnote "This app records the proposed visit and your reply. It does not decide whether a visit can go ahead." Buttons "This time suits me" and "Ask for another time" (asks "Which times would suit you better?"), shown while the visit date is today or later; after replying: "You replied: {reply} on {date}" with "Change reply". Shared reports list with "Read report". Timeline of `everyone` entries, managing-side authors as "Agent" or "Owner". Ended tenancy: "This tenancy has ended. You can still read the shared reports." |
| `/inspections/:id/report` (draft editor) | level `manage` | Title "Inspection report: {reference}". Fields "Date carried out", "Who attended", "Was a tenant present?" (Yes / No / Not recorded), "Summary". "Start from the last report" (when available; choice "Room names only" or "Room names, conditions and notes"). Rooms as collapsible sections, each with "Room name", "Condition", "Notes", "Inventory changes", "Photos" ("Add photos"; each thumbnail shows "Taken {date} {time} (device time, not verified)" when known and "Added {date} {time}"), "Observations" ("Add observation": "What did you see?", "Severity", "Needs follow-up" checkbox, photos). "Add room", move up and down, "Remove room" (asks to confirm). "Meter readings": "Add meter" with "Type", "Label", "Serial number", "Reading", "Unit", photo. Buttons "Save draft" and "Publish". Publish dialog: "Publish version {n}?", "What changed?" (version 2 onwards, required), "Share with the tenants" (ticked by default for check-in and check-out), the note "Published versions cannot be changed. Corrections are published as a new version.", button "Publish version {n}". Leaving with unsaved changes asks "Leave without saving?". A revision conflict shows the 409 message with "Reload" |
| `/inspections/:id/reports/:version` | resolver | Title "Inspection report {reference}, version {n}". "Carried out on {date}", "Attended by: {attendees}", "Tenant present: {answer}", "Published {date}", "What changed: {note}" (version 2 onwards), "Version {n} of {total}" with links to the others the viewer can see, banner "A newer version of this report exists" on older versions. Summary, rooms (condition badge, notes, inventory changes, photo gallery with dates, observations with severity badges), meter readings table. Acknowledge box for landlords and tenants: "I have read this report" button "Acknowledge"; tenant note "Acknowledging means you have read the report. It does not mean you agree with it."; after: "You acknowledged this version on {date}". Comment box per D14 (tenant: shown only when comments are on: "Add a comment about this report"). Managing side: "Share with the tenants" when not shared (asks "The tenants will be able to read this version. This cannot be undone.") and the acknowledgement list. "Print" button (browser print with a print stylesheet) |
| Follow-ups panel and `/inspections` "Follow-ups" filter | managing side, landlords | Rows: room, observation, severity, "Raised in version {n}", "Not in the latest version" when so, status. Managing side actions: "Mark as done" (asks "What was done?", optional) and "Create issue" (dialog with "Category", "Short summary" prefilled "{room}: {observation start}", "What is the problem?" prefilled; note "Tenants of this tenancy will see the issue." when the tenancy is active), then "Issue {reference}: {status}" |
| `/inspections/summary` | managing side, landlords | Title "Monthly inspection summary". Month picker (last 12 months since the release). Tiles: "Inspections completed" ("{n} of {m} planned"), "Cancelled or did not go ahead", "Observations raised" (by severity), "Follow-ups outstanding", "Properties overdue", each with "{+n or -n} on {previous month}". Table per property with links. Note "Figures are worked out from the records as they are now." Empty: "No inspection activity in {month}" |
| Property detail, new "Inspections" card | managing side, landlords | Plan ("Every 3 months, next due {date}" or "No regular inspections"; managing side "Change" opens "How often?" and "First due on"), upcoming visit, latest report link, "Schedule an inspection" or "Request an inspection" ("inspection reports, photographs ... history", section 4) |
| Tenancy detail, new "Inspections" card | managing side, landlords | Check-in and check-out status ("Check-in: completed {date}" / "not recorded"), other inspections of the tenancy |
| My tenancy, new "Inspections" card | tenants | Next proposed visit with reply status, shared reports |
| Home, managing side | `inspections.manage` | Card "Inspections": upcoming, overdue, awaiting report, requests (counts linking to the tabs) |
| Home, landlord | landlords | Card "Inspections": upcoming, overdue, reports to acknowledge, link "Monthly summary" |
| Home, tenant | tenants | Card "Inspections": next proposed visit ("Reply needed" when not replied), reports to read |
| `/profile` notification settings | everyone with `inspections.view` | New switch "Inspections" |
| Navigation | | Agency, landlord and tenant sidebars keep "Inspections" (`/inspections`, icon `clip`) and gain `permission: "inspections.view"`. Owner sidebar gains "Inspections" after "Agreements". `/inspections` leaves `COMING_SOON_ROUTES` |

All forms validate client-side with the API limits and show API problem details. Photo upload works from a phone camera with progress per file, as the 8a uploader (`EvidenceUploader` gains configurable limits). Focus moves to a status region only after the user's own action and only when focus was lost (the 8a ruling); background refetches never move focus. A purged inspection shows "The details of this inspection were removed under the retention policy on {date}. The reference, dates and status are kept." and hides every action (the 8a follow-ups N-2 and N-3).

## 12. Error handling

- Email delivery is best effort after commit (as 7a); the in-app entry and the action remain.
- Scanning: photos can be referenced while `pending`; viewers see "Checking file"; publication allows `pending` photos (they show once clean) and refuses `infected` or `failed` ones with the "One of the photos cannot be used" message.
- Two editors: the draft revision check returns 409; the editor keeps the user's unsaved text on screen so it can be copied after reloading.
- Concurrent status changes: the inspection row is locked; the second request gets the status 409.
- A tenancy ending while a tenant replies or comments: re-checked in the transaction, 409 tenancy message.
- Reference counter gaps after a rollback are acceptable (as 8a).
- The summary family: a failure leaves no run row, so the next daily run retries; a crash after commit but before emails means in-app entries exist without emails, accepted and logged.

## 13. Changes outside the new `app/inspections/` module

1. `app/evidence/files.py`, `models.py`, `router.py`, `schemas.py`: subject registry, `inspection` subject, `inspection_id` and `captured_at`, limits per subject, `link()` unlinked test, `FileOut.captured_at` and `created_at`, router permission.
2. `app/core/evidence_images.py`: optional capture-time read before cleaning.
3. `app/cases/models.py` (`REFERENCE_PREFIXES` gains `inspection: INS`), `app/cases/limits.py` (two limiter kinds), `app/cases/retention.py` (staged condition gains `inspection_id IS NULL`).
4. `app/issues/service.py`: the managing-side record function callable from the follow-up endpoint inside an existing transaction (no behaviour change).
5. `app/notifications/service.py` (the `Actor` value for `notify` and `deliver`), `models.py` (category and target types), `centre.py` (titles, links, `_targets` branches, the purged filter for all case targets).
6. `app/people/erasure.py`: the inspection line in the erase notice.
7. `app/cli.py`: families `inspections` and `inspection-summaries` and their output keys.
8. `app/core/config.py`: three settings.
9. `infra/pp_infra/app_service.py`: the jobs container gains `PP_EMAIL_SENDER=ses` and `PP_EMAIL_FROM`; the jobs task role gains the same `ses:SendEmail` statement as the API role (same identity and `ses:FromAddress` condition). No new schedule, alarm, bucket prefix or secret: inspection files use the existing `evidence/` prefix.
10. Frontend: `layout/nav.ts`, `routes.tsx`, `pages/Home.tsx` cards, property, tenancy and My tenancy pages, `pages/cases/EvidenceUploader.tsx` and `FileGallery.tsx` (limits, capture time), `Profile.tsx` switch, regenerated API types.
11. `docs/runbooks/dev-setup.md`: a new 8b section.

## 14. Open questions for the owner (each with the recommended answer used in this draft)

1. **Landlord scheduling in an agency workspace (D5).** Should landlords request inspections that the agency schedules, or schedule directly? Recommended: request; the agency proposes the time and attends. Revisit "agency authorised by the landlord" in sub-project 10.
2. **Recurrence (D6).** Per-property interval set by the managing side, producing due dates only, no default? Recommended: yes; monthly is one option among 1, 2, 3, 4, 6 and 12 months.
3. **Notice wording (D7).** Owner-supplied message per visit, prefilled from the last one, with the app's neutral sentence and no notice period? Recommended: yes. Before launch the owner should have the neutral sentence and the scheduling reminder checked for each UK nation.
4. **Tenant sharing and comments (D12, D14).** Share per version, ticked by default for check-in and check-out only; comments on by default for check-in and check-out only? Recommended: yes. Should parts of a report (single observations) be hideable from tenants? Recommended: no in 8b; share or do not share the version.
5. **Dated photographs (D15).** Keep the device capture time, labelled unverified, for inspection photos only? Recommended: yes. Should tenants be able to attach photos to comments (for example at check-out)? Recommended: no in 8b.
6. **Room templates (D10).** Starter list plus "start from the last report", no template editor? Recommended: yes; confirm the starter rooms.
7. **Create issue from a follow-up (D17).** Recommended: yes, manual, with the follow-up closed separately.
8. **Monthly summary (D18, D19).** Sent on the first daily run of each month (03:00 UK time on the 1st), email without figures, no PDF, not to tenants, to every managing-side member? Recommended: yes. For large agencies, should only admins receive it? Recommended: every holder of `inspections.manage` until sub-project 10.
9. **Check-out and tenancy end.** Ending a tenancy removes most tenants' access, so a check-out report must be shared before the tenancy is ended. Should sub-project 9 warn when ending a tenancy with an unshared check-out report? Recommended: yes, in 9; 8b only provides `latest_report`.
10. **Retention.** 6 years after the tenancy ends (or after last activity without a tenancy), text kept through erasure. Subject to legal advice for the launch jurisdiction.
11. **Limits.** 200 photos and files per inspection, 10 per batch, 40 rooms, 30 observations per room, 10 meters? Recommended: yes; to revisit after real use.
12. **KPI (D20).** "Completed: n of m planned" on the monthly summary only, with KPI dashboards in the reporting sub-project? Recommended: yes.
13. **Staff names to tenants (D24).** Role label instead of staff names for tenants? Recommended: yes, consistent with the 8a complaint ruling.
14. **Reminders.** No reminder before a visit and no overdue emails in 8b (dashboards and the monthly summary show them)? Recommended: yes.

## 15. Testing

Test first for every rule, with the existing gates (backend coverage at least 85%, ruff, format, mypy, pip-audit; frontend test, lint, typecheck, build; OpenAPI drift).

- Database: row-level security on every new table (no scope gives zero rows; another agency gives zero rows; insert with another agency's id refused); composite foreign keys refuse cross-agency property, tenancy, inspection, report, follow-up and issue ids; every check constraint (purposes, statuses, window, completed consistency, tenancy for check-in and check-out, one open check-in or check-out per tenancy, update kind fields and visibility by kind, change note from version 2, purge shapes, plan interval and start date, summary period on the 1st); guards (status transitions; reschedule only while scheduled; purged rows frozen; report versions frozen except the one-time share and the purge; acknowledgements insert only; follow-up done final, issue set once; widened `evidence_files_guard` for `inspection_id` and `captured_at`); no `DELETE` grant on any new table; widened counter, evidence and notification checks; recreated staged index; permissions 40 to 43 and role grants (no applicant grants); upgrade and downgrade as the non-superuser owner.
- Access matrix, for every route: agency admin, agency staff, owner landlord, co-owner landlord (self-managed), landlord of the property, landlord of another property, tenant on the tenancy, co-tenant, tenant of another tenancy, former tenant, applicant on a draft tenancy, other agency; cookie and bearer; isolation matrix and route coverage.
- Visibility: tenants never see `requested` inspections, drafts, unshared versions, follow-ups, `landlords` timeline entries (and pagination counts are unchanged by hidden rows), staff names, request notes or missed and decline reasons; tenants get 404 on an unshared version and on its photos; landlords see every version and its photos but never the draft or draft-only photos; a draft-only photo is 404 for everyone but the managing side; a landlord comment never reaches a tenant in the API or a notification.
- Revocation: tenant removed from the tenancy, landlord removed from the property, staff membership ended: 404 on the next request for inspections, reports, timelines and photos.
- Scheduling: every allowed and refused status transition; past-date record sends no notification; check-in and check-out on active tenancies only (draft and ended refused); second open check-in refused; archived property refused; reschedule writes a snapshot; cancel and decline reasons and their visibility; "did not go ahead" only from the planned date; plan due dates (start date, recomputed after a completed routine or check-in, not after check-out, overdue bucket for properties); request by landlord on their property only.
- Replies: tenant only, active tenancy, visit today or later, note required for "another time", repeat replies allowed and the latest shown; rate limits count only successes.
- Draft and publish: revision conflict; content validation and limits; referenced files must belong to the inspection; start from the previous report copies names (and conditions and notes when asked) but never photos; publication validation (rooms, conditions, date); version numbers sequential under concurrency; change note required from version 2; versions never change (attempted update refused by the guard); `observations_new` counts only new observation ids; follow-ups created once per flagged observation and kept when the observation disappears; first publication completes the inspection.
- Sharing, acknowledgement and comments: share once, never unshare; tenants acknowledge shared versions only; a repeat acknowledgement keeps the first time; a new version needs a new acknowledgement; comment rules per D14 including the switch and the audience choice.
- Follow-ups and issues: done once; create issue requires `issues.manage`, links once, on an active tenancy only, otherwise property-level; the 8a issue notifications and audit run; the follow-up shows the issue status.
- Evidence: registry dispatch for each subject type and refusal of an unknown one; issue and complaint behaviour unchanged (the 8a evidence suite passes untouched); inspection limits (10 per batch, 200 per inspection); capture time read from a JPEG with `DateTimeOriginal` and dropped from the stored bytes (`has_gps` false, no EXIF); implausible capture times ignored; staged clean-up never touches inspection files; unused inspection files removed after 7 days.
- Notifications: each type reaches exactly the recipients in 9.1 and never the actor; read-to-unread rule for `reply` and `comment`; preference off gives `suppressed`; emails contain no date, time, message, note, observation, comment, count or names (assert on the composed text); centre titles and links for `inspection` and `inspection_summary`; purged inspection, issue and complaint targets show the gone title.
- Monthly summary: figures for a seeded month and the previous one (completed of planned, raised by severity from `observations_new`, follow-ups outstanding at month end, overdue properties); landlord scope limited to their properties; tenants refused; the job sends once per agency and month, catches up when the 1st was missed, skips months before the release, isolates a failing agency, and works without a `Ctx` through `Actor`.
- Audit: metadata never contains messages, notes, observations, comments, attendees, file names or addresses; denied actions audited.
- Erasure and retention: erase notice line; erasure keeps replies and comments and shows "Erased person"; purge locks the row first, blanks drafts, versions, updates and follow-up notes, deletes objects, keeps rows and counts; inspections on active tenancies and open inspections never purged; idempotent rerun; per-agency failure isolation.
- Infra: the jobs task has the email environment and the `ses:SendEmail` statement with the from-address condition (CDK assertion tests).
- Frontend (MSW): list tabs per role; schedule form (past date variant, reminder text, tenancy required for check-in and check-out), request form; detail per audience (notice block wording, reply buttons and "Change reply", cancel and missed dialogs with their audience notes, request schedule and decline); draft editor (rooms, observations, severity, follow-up flag, photos with capture time, meters, start from previous, unsaved changes prompt, revision conflict); publish dialog (change note from version 2, share default by purpose); version view (older version banner, acknowledge, tenant note, comments per audience, share confirmation, print); follow-ups (done, create issue); monthly summary page; Home, property, tenancy and My tenancy cards; notification switch; navigation and the coming-soon removal; focus only after the user's own action; purged inspection page; mobile layout and keyboard access for the reply buttons and the editor.
- End to end (operator's live run, documented in the runbook): as a landlord, request an inspection; as the agent, schedule it with a message; as the tenant, see the neutral notice and ask for another time; as the agent, reschedule, then record the report with phone photos, a meter reading and a flagged observation, publish version 1 shared with the tenant; check a stored photo has no location data and shows a device time; as the tenant, acknowledge and comment; as the landlord, acknowledge; as the agent, publish a correction (version 2) and create an issue from the follow-up; run the purge job by hand on a test month boundary to see the summary notification and page.

## 16. Delivery order (one plan, twelve tasks)

1. **B-1** Migration 0018 (tables, guards, row-level security, grants, widened counter, evidence and notification checks, `evidence_files.inspection_id` and `captured_at`, staged index, permissions 40 to 43 and role grants), models, resolver registration; database tests.
2. **B-2** Evidence registry (replacing `_pick`), the `inspection` subject with limits and visibility, capture time in `evidence_images`, the staged clean-up condition; the 8a evidence suite unchanged plus inspection tests.
3. **B-3** Plans and scheduling: plan endpoints and due dates, create (schedule, past visit, landlord request), schedule and reschedule, cancel, decline, did not go ahead, tenant reply, comments switch, list with filters and buckets, dashboard summary, detail and timeline per audience, audit; isolation matrix and route coverage.
4. **B-4** Draft and publication: draft get and save with revisions, starter rooms, start from previous, file presign and attach, content validation, publish versions, share, acknowledge, comments, follow-ups and create issue, plan recompute.
5. **B-5** Notifications: category, target types, the eleven types with recipients, titles and composers, the `Actor` value for `notify` and `deliver`, centre branches and the purged filter; preferences.
6. **B-6** Monthly summary endpoint and the `inspection-summaries` family; the `inspections` retention family; erasure notice; CLI output keys; regenerate the OpenAPI schema.
7. **I-1** Infra: the jobs container email settings and `ses:SendEmail` on the jobs task role; CDK tests. (Runs in parallel in its own worktree, as 8a I-1.)
8. **F-1** `/inspections` list with tabs per role, `/inspections/new` (schedule, past visit, request), property detail "Inspections" card with the plan dialog.
9. **F-2** `/inspections/:id` for each audience: notice block and replies, request handling, reschedule, cancel, did not go ahead, comments switch, timeline and comment box.
10. **F-3** `/inspections/:id/report` draft editor: rooms, observations, photos with capture time, meters, start from previous, save with revision conflict, publish dialog.
11. **F-4** `/inspections/:id/reports/:version` (versions, acknowledgement, comments, share, print) and the follow-ups panel with "Create issue".
12. **F-5 and R-1** `/inspections/summary`, Home, tenancy and My tenancy cards, navigation, notification switch; runbook section (no new schedule; the jobs task now sends email; the summary family and its output keys; the end-to-end run); final verification.

If planning shows this does not fit twelve tasks, cut along section 2: the monthly summary (from B-5 and B-6), I-1, "Create issue" (from B-4 and F-4) and the summary page (from F-5) move to 8b-2.
