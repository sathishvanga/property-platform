# Renewals and move-out (sub-project 9) - design

Status: written by the planner on 2026-12-22 without owner review (the owner asked for speed and will not answer questions). Every choice the earlier specs left open is a decision in section 2, with why and what it costs if wrong. Treat the decisions as binding until the owner changes one.

Builds on the Foundation, properties and tenancies (with the scheduled tenancy end of migration 0021), agreements, messages and notifications (7a), issues and complaints (8a, evidence), inspections (8b-1) and rent and money (6a, 6b, 6c) specs. Their rules apply unless this spec changes them.

## 1. Purpose and core rules

When a fixed term comes near its end, the managing side (an agency, or the owner of a self-managed workspace), the landlords and the tenants are reminded. The managing side either renews (a new tenancy record with its own uploaded agreement), lets the tenancy carry on, or records a notice to end it. Around move-out it keeps a dated checklist (keys, final meter readings, forwarding address, the check-out inspection), records what is proposed to be kept from the deposit and when the rest was returned, and finally archives the tenancy as read-only history.

Core rules, from the roadmap principles (`2026-12-13-product-roadmap-design.md`):

- **The platform never holds money.** A deposit summary is a record. Nothing is paid, returned or collected by the app, and the deposit never changes the rent ledger.
- **The platform never supplies or validates agreements.** A renewal uses the existing agreements upload flow: the agency (or owner) uploads its own document, the tenant downloads, signs and re-uploads. No template, no e-signature, no clause.
- **No legal advice or compliance wording.** The app never says a notice is valid, a deadline is met, a deposit is compliant or a deduction is lawful. An empty item reads "Not recorded". Words not used anywhere: "compliant", "valid", "legal", "statutory", "lawful", "deadline".
- **No contractor marketplace.** Cleaning or repairs at move-out are arranged outside the app; a deduction only records an amount and a description.

Blueprint section 12 ("Renewal workflow" steps 1 to 5 and "Move-out workflow") is the source. Section 5 ("Renewal and move-out information when relevant", "Review renewal or move-out instructions") and section 4 ("renewals awaiting attention") shape the screens.

## 2. Decisions

| # | Decision | Why | Cost if wrong |
|---|---|---|---|
| D1 | **A renewal is a new tenancy record linked to the old one** (`tenancies.renews_tenancy_id`), not a new agreement on the same tenancy. | Rent, rent frequency and dates are frozen on an active tenancy (properties spec, "a rent change needs a new tenancy"); the rent ledger, its opening balance and the receipts belong to one tenancy (6a); activation already requires a completed agreement on a draft (agreements spec); each tenancy keeps its own agreement history. A new linked record reuses all of that unchanged and leaves the old tenancy's rent, deposit and agreement history exactly as it was. | Moving to "new agreement on the same tenancy" later needs per-term agreements, per-term rent schedules and a rule to change frozen terms: large. |
| D2 | **Starting a renewal** (`POST /tenancies/{id}/renewal`, `tenancies.manage`) creates a draft tenancy on the same property with the current tenants who have accounts (the lead stays lead), the same notice period, and the start date, end date, rent and frequency from the form (start prefilled to the day after the fixed end, or the scheduled last day). Only from an `active`, not archived tenancy; at most one open renewal per tenancy (draft, active or ended; a cancelled or deleted draft frees it). The draft then follows the existing agreement and activation rules. | One action instead of retyping a tenancy; the agreement upload, tenant re-upload and review are the existing flow (blueprint steps 3 to 5). | Copying invited (no account) tenants too: small. |
| D3 | **Activating a renewal ends the old tenancy the day before the new start**, with the new end reason `renewed`, using the existing scheduled-end mechanics (a future day is scheduled, today or earlier ends it now and reverses later charges). If the old tenancy already ends earlier, it is left alone. The new start must be after the old start. `renewed` is never offered in the "End tenancy" form. | The overlap rule (`tenancies_no_overlap`) and the rent reversal already work on the last day; reusing them keeps rent correct with no new code path. | A gap or overlap rule other than "day before": one line. |
| D4 | **The deposit is carried over** when a renewal is activated: if the old tenancy has a deposit record (not purged) and the new one has none, the fields are copied to a new record on the new tenancy with `carried_from_tenancy_id`. Certificate files stay on the old record and the new card links to it. The old tenancy's move-out then shows "Carried over to the renewal" and offers no deductions. Activation is refused while the old tenancy's deposit has live deductions or a return date recorded ("The deposit of the tenancy this renews has deductions or a return date recorded. Reverse the deductions and clear the return date before activating the renewal."): the renewal ends the old tenancy with `renewed`, where no move-out applies, so they would be stranded. Once carried over or returned, the deposit record cannot be changed, and its amount can never go below the live deductions. | The money stays where it is in real life; a deposit summary at the final move-out must sit on the last tenancy of the chain. | Not copying: the managing side re-enters the deposit by hand (small). |
| D5 | **Renewal reminders** come from the daily job (new family `renewal-reminders`, after the rent families). Workspace settings in `renewal_settings`: on or off (default **on**) and a lead time of 14 to 180 days (default **60**). No row means on with 60 days. | Blueprint step 1 asks for the notification; defaulting on means nobody misses a term end. Off-switch for workspaces that remind by other means. | Default off: one default value. |
| D6 | **Which tenancies get a reminder:** `active`, not archived, with a fixed `end_date`, no scheduled end (`ended_on` empty, so no notice and no end recorded), no open renewal, and today (Europe/London) between `end_date - lead days` and `end_date` inclusive. Once per tenancy and end date (`renewal_reminders`, unique on both). After a missed run it is still sent if the end date has not passed; never after it. | A tenancy that already has a decision (renewal, notice or end) needs no nudge; after the end date the tenancy simply carries on (6a) and the reminder is no longer useful. | Sending a second reminder nearer the date: one more kind in the unique key. |
| D7 | **Reminder recipients:** the managing side (holders of `move_out.manage`), the landlords of the property in an agency workspace, and the current tenants, each in the app and by email. Titles name the address only: managing side and landlords "The fixed term of the tenancy at {address} ends soon", tenants "Your fixed term at {address} ends soon". No dates in email (as 6b): the link leads to the date. | Blueprint section 12 step 1 names agency and landlord; the task names agency and tenant; all three need to act. | Leaving landlords or tenants out: one list. |
| D8 | **No "renewal decision" field.** What is happening is read from the records: "Renewal in progress" (an open renewal draft), "Ending on {date}" (a scheduled end, from a notice or the End form), "Renewed" (ended with `renewed`), otherwise "No decision recorded"; after the fixed end date with none of these, "Continuing after the fixed term" (a fact, no legal label). | Blueprint step 2 ("record whether renewal or a new agreement is proposed") is covered by the renewal draft itself; a separate status would drift from the records. | A stored intent ("we plan to renew") would be one column and a select. |
| D9 | **Notice record** (`tenancy_notices`): who gave it (`tenant`, `landlord`, or `agency`; not `agency` in a self-managed workspace), the date it was given, the last day it names, and an optional note. Recorded by `move_out.manage` on an active, not archived tenancy. Recording it sets the tenancy's scheduled end to the last day with reason `notice_given` through the existing `end()` service (today or earlier ends the tenancy at once). One live notice per tenancy; a notice is never edited: it is withdrawn with a reason (which cancels the scheduled end while the tenancy is still active) and a new one recorded. The page shows the notice period on record for information and says "The app does not check whether a notice meets any requirement." | Ties the notice to the scheduled end the platform already enforces (rent reversal, overlap, daily end). No validity judgement (no legal advice). | Tenants giving notice in the app: a new permission and a form (medium, and legally sensitive). |
| D10 | **Move-out record** (`move_outs`, one per tenancy, created by its first save): the move-out date, keys returned (date and a note), final meter readings (date and text), a general note, and the deposit outcome (D14). Editable by `move_out.manage` while the tenancy is active with a last day, or ended and not archived. Last save wins; every save that changes something is audited with the changed field names only. Not offered for a tenancy ended with `renewed` (nobody moves out). | Blueprint "Record notice and key dates", "meter readings and keys returned". A single record with dated fields is the smallest thing that holds a dated checklist. | A free list of custom items: a child table (medium). |
| D11 | **The check-out inspection is linked, not copied.** The move-out card reads the tenancy's latest `check_out` inspection through a new read-only function `latest_move_inspection(db, tenancy_id, "check_out")` in the inspections module (status, planned date, completion, whether a published version is shared with the tenants) and links to it, or to "Schedule an inspection" while the tenancy is active (inspections spec D1: check-out needs an active tenancy). Meter readings in the report stay in the report. A completed check-out with no version shared with the tenants shows "The check-out report has not been shared with the tenants." | Inspections spec D2 promised sub-project 9 one read function and no new inspection type; open question 14.9 asked for this warning. | None: read-only. |
| D12 | **Tenants keep their workspace access after the tenancy ends, until it is archived.** Ending a tenancy no longer removes the `tenant` membership; archiving does, for tenants with no other draft, active or ended-and-not-archived tenancy in the workspace (a draft counts so that a pending renewal keeps the access it needs). Ended tenancies keep their existing read-only rules (conversations read-only, no new issues). | The deposit summary, the forwarding address and the check-out report all happen after the end date. Answers rent spec 11 row 7 (tenants keep receipts until archive) and inspections question 14.9. | Former tenants see their records for up to 180 days longer (D15); reverting is moving one loop back into `finish()`. |
| D13 | **Forwarding address**: one per move-out, up to 500 characters, given by the managing side or by any tenant of the tenancy (`move_out.give_address`) while the tenancy is active with a last day, or ended and not archived. Seen by the managing side and the tenants of the tenancy only, never by landlords in an agency workspace. Kept until **365 days after the tenancy's last day** (`PP_MOVE_OUT_FORWARDING_DAYS`), then blanked by the daily job; blanked at once when any tenant of the tenancy is erased. The card shows "Kept until {date}". | Needed to return the deposit and send final correspondence; personal data, so kept short and narrow. | A longer period: one setting. Per-person addresses for joint tenants: a child table (medium). |
| D14 | **Deposit reconciliation** is a summary worked out when opened: the deposit (from 6c), the proposed deductions (new table `deposit_deductions`: category `cleaning`, `damage`, `rent`, `missing_items`, `other`; description up to 200; amount), their total, and "Balance to return (as recorded)" = deposit minus live deductions. Two recorded facts on the move-out: the tenant's response (`not_recorded`, `agreed`, `disputed`) and the date the balance was recorded as returned. For information only, the rent figure "Rent due and not recorded as received" from the 6a ledger. No money moves; a `rent` deduction never changes the rent ledger. | Reuses the 6c deposit and the 6c deduction pattern (insert, reverse once with a reason, request key, never edited, blanked at purge). | A dispute workflow (evidence, scheme case numbers): new tables (medium). |
| D15 | **Deduction rules:** recorded and reversed by `move_out.manage` on a tenancy whose deposit is recorded, not carried over, not purged, and whose tenancy is active with a last day or ended and not archived. The live total may not exceed the deposit amount ("Deductions cannot be more than the deposit recorded"). Once a return date is recorded, deductions cannot be added or reversed until it is cleared ("Clear the return date to change deductions"). Visible to everyone who can see the deposit, tenants included. | Tenants need to see what is proposed to be kept; the cap stops a typing error reading as a debt. | Allowing more than the deposit (to show a shortfall): remove one check. |
| D16 | **Archive**: `tenancies.archived_at` and `archived_by` (a flag; the status stays `ended`). By `move_out.manage` on an ended tenancy at any time, after a confirmation; by the daily job **180 days after the last day** (`PP_MOVE_OUT_ARCHIVE_DAYS`). Never undone. An archived tenancy is read-only: no rent setup, entries, reversals or pause; no deposit edits or files; no notice, move-out, forwarding or deduction changes (409 "This tenancy is archived and cannot be changed"). Database guards refuse inserts on the related tables for an archived tenancy. Retention is unchanged: every module keeps its existing rule counted from the tenancy's end. | Blueprint "Close the active tenancy and archive the record while preserving authorised property history". A flag keeps every existing status list working. | Un-archive for corrections: a new action and an audit kind (small); for now a correction after archive needs a database change by the operator. |
| D17 | **Permissions** continue the numbering: 47 `move_out.view` (agency admin, agency staff, owner, landlord, tenant), 48 `move_out.manage` (agency admin, agency staff, owner), 49 `move_out.give_address` (tenant). Starting a renewal uses the existing `tenancies.manage`. Renewal settings use `move_out.manage`. | Mirrors 6a's `rent.view` and `rent.manage`; the tenant's only write is their address. | Folding into `tenancies.*`: tenants hold `tenancies.view` already, so no new view key would be needed, but the managing write would be indistinguishable. |
| D18 | **Notifications**: new category `tenancy` (own email switch) and target `tenancy` (link `/tenancies/{id}`; the tenancy page already sends a tenant on to My tenancy). Types: `tenancy.renewal_due` (D7, managing side and landlords) and `tenancy.renewal_due_tenant` (D7, tenants), `tenancy.notice_recorded` and `tenancy.notice_withdrawn` (to tenants and, in an agency workspace, landlords; in the app and by email), `tenancy.deposit_returned` (to tenants; in the app and by email). The actor is never notified. No amounts, dates or names in any title or email. | Blueprint section 12 "relevant communications"; 7a rules. | More events: one title each. |
| D19 | **Retention and purge** (new family `move-out` of `purge-applications`, after the rent families): (1) archive as D16; (2) blank forwarding addresses as D13; (3) `PP_MOVE_OUT_RETENTION_YEARS` (6, as rent) after the tenancy's end, blank the move-out's notes, keys note and meter readings, the notices' notes and withdrawal reasons, and the deposit deductions' descriptions and reasons; dates, amounts and rows stay. Audit rows hold counts only. | Same shape as every earlier purge. Six years matches rent, agreements and inspections (pending legal advice, as theirs). | Another period: one setting. |
| D20 | **Audit**: `tenancy.renewal_start`, `tenancy.renewed` (old id, new id, deposit carried yes or no), `tenancy.archive` (by a person or the job, tenant memberships removed), `move_out.notice`, `move_out.notice_withdraw`, `move_out.save` (field names), `move_out.forwarding` (given or blanked, never the text), `move_out.deduction`, `move_out.deduction_reverse` (category, amount), `move_out.purge` and `renewal.reminders` (counts), `renewal.settings`. Notes, addresses and descriptions never go into logs, audit metadata or notifications. | House rule. | None. |
| D21 | **Erasure**: blockers unchanged (an active tenancy blocks erasure). Erasing a person who is a tenant of a tenancy with a forwarding address blanks that address in the same transaction. Notices, move-outs and deductions hold no person's text; their people show as "Erased person". | Personal data goes first; records stay. | None. |
| D22 | **Screens**: on the tenancy page, a **Renewal** card (active tenancies with a fixed end, managing side and landlords), a **Move-out** card (active with a last day, or ended), a **Deposit return** card (where the Deposit card shows), an "Archived on {date}" banner and an **Archive** action. On My tenancy the tenant sees the Move-out card (without other tenants' notes hidden from them; there are none) and the Deposit return card, and gives a forwarding address. My tenancy lists active and ended-not-archived tenancies. The Tenancies list gains an "Archived" filter and badge. Renewal reminder settings sit on the Tenancies page for `move_out.manage`. | Blueprint sections 4 and 5. | Placement only. |
| D23 | **Migration `0023_renewals_move_out`**. | Next number after 0022. | None. |
| D24 | **Lock order** extends the house order: property (share), tenancy (update), then the deposit, the move-out and the notice (update). Activating a renewal locks the property, then the new (draft) tenancy as `activate()` does today, then the old tenancy; nothing else ever locks two tenancies of one property. | Avoids deadlocks with the rent job and the scheduled-end job. | None. |

## 3. Who can do what

| Action | Agency admin, agency staff, owner | Landlord (agency workspace) | Tenant |
|---|---|---|---|
| See renewal state and reminders | Yes | Own properties | Own tenancy |
| Start a renewal (draft tenancy) | Yes (`tenancies.manage`) | No | No |
| Renewal reminder settings | Yes | No | No |
| Record or withdraw a notice | Yes | No | No |
| See the notice | Yes | Own properties | Own tenancy |
| Edit the move-out record | Yes | No | No |
| See the move-out record | Yes | Own properties, without the forwarding address | Own tenancy |
| Give the forwarding address | Yes | No | Own tenancy |
| Record or reverse a deposit deduction, record the outcome and return date | Yes | No | No |
| See the deposit return summary | Yes | Own properties | Own tenancy |
| Archive | Yes | No | No |

Another workspace gets 404, as everywhere. A former tenant whose tenancy is archived has no membership left (D12) unless they have another tenancy.

## 4. Data model (migration `0023_renewals_move_out`)

Agency-owned tables follow the house rules: `agency_id`, forced row-level security with the policy `agency_isolation`, composite foreign keys, `UNIQUE (agency_id, id)`, no `DELETE` grant to the runtime role.

### 4.1 Changes to `tenancies`

- `renews_tenancy_id uuid`, foreign key `(agency_id, renews_tenancy_id)` to `tenancies (agency_id, id)`; check `renews_tenancy_id <> id`; unique index `tenancies_one_renewal` on `renews_tenancy_id` where `renews_tenancy_id IS NOT NULL AND status <> 'cancelled'`.
- `archived_at timestamptz`, `archived_by uuid REFERENCES users (id)` (null when the job archived it); check `tenancies_archived`: `archived_at IS NULL OR status = 'ended'`; trigger `tenancies_archive_guard`: an archived tenancy stays archived (archive fields set once, status never changes again), and `renews_tenancy_id` is set only when the tenancy is inserted (never changed by an update, not even from empty).
- The end reason check gains `renewed`.

### 4.2 `tenancy_deposits` (6c)

- `carried_from_tenancy_id uuid`, foreign key `(agency_id, carried_from_tenancy_id)` to `tenancies`. Set only by the renewal activation (D4).

### 4.3 New tables

- `renewal_settings`: `agency_id` primary key, `enabled boolean NOT NULL DEFAULT true`, `lead_days smallint NOT NULL DEFAULT 60 CHECK (lead_days BETWEEN 14 AND 180)`, `updated_by`, `updated_at`.
- `renewal_reminders`: `id`, `agency_id`, `tenancy_id`, `end_date date`, `recipients smallint`, `created_at`; `UNIQUE (tenancy_id, end_date)`. Insert only.
- `tenancy_notices`: `id`, `agency_id`, `tenancy_id`, `given_by text CHECK IN ('tenant', 'landlord', 'agency')`, `given_on date`, `last_day date` (`>= given_on`), `note text DEFAULT '' (<= 500)`, `recorded_by`, `recorded_at`, `withdrawn_at`, `withdrawn_by`, `withdrawal_reason text DEFAULT '' (<= 500)`, `purged_at`. Partial unique index `tenancy_notices_one_live` on `tenancy_id` where `withdrawn_at IS NULL`. Guard: never edited apart from one withdrawal and the purge blanking.
- `move_outs`: `id`, `agency_id`, `tenancy_id UNIQUE`, `move_out_on date`, `keys_returned_on date`, `keys_note text (<= 200)`, `meters_read_on date`, `meter_readings text (<= 500)`, `forwarding_address text (<= 500)`, `forwarding_given_on date`, `forwarding_given_by uuid`, `deposit_response text DEFAULT 'not_recorded' CHECK IN ('not_recorded', 'agreed', 'disputed')`, `deposit_returned_on date`, `note text (<= 500)`, `created_by`, `created_at`, `updated_by`, `updated_at`, `forwarding_blanked_at`, `purged_at`. Checks: the forwarding address, its date and its giver are all set or all empty; purged rows have blank text. Guard: keeps its tenancy and creator; a purged row never changes.
- `deposit_deductions`: `id`, `agency_id`, `tenancy_id`, `deposit_id` (foreign key `(agency_id, deposit_id)` to `tenancy_deposits`), `category text CHECK IN ('cleaning', 'damage', 'rent', 'missing_items', 'other')`, `description text (<= 200)`, `amount_pence bigint (1 to 100,000,000)`, `request_key uuid`, `created_by`, `created_at`, `reversed_at`, `reversed_by`, `reversal_reason`, `purged_at`; `UNIQUE (deposit_id, request_key)`. Same checks and guard as `rent_deductions` (6c).

### 4.4 Archive guard on inserts

One trigger function `refuse_archived_tenancy()` (BEFORE INSERT) on `rent_entries`, `tenancy_deposits`, `tenancy_notices`, `move_outs` and `deposit_deductions`: "this tenancy is archived". Updates are guarded in the services, because the retention purges update archived rows years later.

### 4.5 Reference data

- Permissions 47 `move_out.view`, 48 `move_out.manage`, 49 `move_out.give_address` with the role grants of D17.
- Notification category `tenancy` and target type `tenancy` added to the check constraints.

## 5. API (all under `/api/v1`)

| Method and path | Permission | Answer | Main refusals |
|---|---|---|---|
| `GET /tenancies?archived=true\|false` | `tenancies.view` | existing list, filtered | - |
| `POST /tenancies/{id}/renewal` | `tenancies.manage` | `TenancyOut` of the new draft (201) | 404; 409 not active, archived, already has an open renewal; 400 dates |
| `POST /tenancies/{id}/archive` | `move_out.manage` | `TenancyOut` | 404; 409 not ended, already archived |
| `GET /tenancies/{id}/move-out` | `move_out.view` | `MoveOutOut` | 404 |
| `PUT /tenancies/{id}/move-out` | `move_out.manage` | `MoveOutOut` | 404; 409 not open for move-out, archived, renewed; 422 fields |
| `PUT /tenancies/{id}/move-out/forwarding-address` | `move_out.give_address` or `move_out.manage` | `MoveOutOut` | 404 (a tenant of another tenancy too); 409; 422 |
| `POST /tenancies/{id}/notice` | `move_out.manage` | `MoveOutOut` (201) | 404; 409 not active, archived, a live notice exists, overlaps a later tenancy; 422 fields |
| `POST /tenancies/{id}/notice/withdraw` | `move_out.manage` | `MoveOutOut` | 404; 409 no live notice, tenancy ended; 422 reason |
| `POST /tenancies/{id}/deposit/deductions` | `move_out.manage` | `MoveOutOut` (201) | 404; 409 no deposit, carried over, purged, returned, archived, twice, above the deposit; 422 fields |
| `POST /deposit-deductions/{id}/reverse` | `move_out.manage` | `MoveOutOut` | 404; 409 reversed, returned, archived, purged; 422 reason |
| `GET /renewal-settings` | `move_out.manage` | `RenewalSettingsOut` | 403 |
| `PUT /renewal-settings` | `move_out.manage` | `RenewalSettingsOut` | 422 lead days |

`TenancyOut` gains `renews_tenancy_id`, `renewal_tenancy_id` (the open renewal, if any), `renewal_state` (`none`, `in_progress`, `ending`, `renewed`, `continuing`, `not_fixed_term`, `ended`), `archived_at`, `can_archive`, `can_renew`. `EndReason` in answers gains `renewed`; the end form's input does not.

`MoveOutOut`: `tenancy_id`, `tenancy_status`, `archived`, `last_day`, `end_reason`, `open` (editable now), `renewed`, `notice` (`NoticeOut` or null: `id`, `given_by`, `given_on`, `last_day`, `note`, `recorded_by`, `recorded_at`), `notice_period_days`, `move_out_on`, `keys_returned_on`, `keys_note`, `meters_read_on`, `meter_readings`, `note`, `forwarding` (`ForwardingOut` or null when the caller may not see it: `address`, `given_on`, `kept_until`, `blanked`), `check_out` (`CheckOutOut` or null: `inspection_id`, `reference`, `status`, `planned_on`, `completed_on`, `shared_with_tenants`), `deposit` (`DepositReturnOut` or null: `recorded`, `carried_over_to_renewal`, `carried_from_tenancy_id`, `amount_pence`, `held_by`, `scheme_name`, `deductions` (`DepositDeductionOut`), `deductions_pence`, `balance_pence`, `response`, `returned_on`, `rent_unpaid_pence` (null when rent is not tracked), `can_add_deduction`), `updated_by`, `updated_at`, `today`, `can_edit`, `can_give_address`, `can_record_notice`, `can_withdraw_notice`, `can_archive`.

## 6. Screens

- **Tenancy page, Renewal card** (managing side and landlords; active tenancies with a fixed end date, or a renewal link): "Fixed term ends {date}", the state of D8, a link to the renewal draft or to the tenancy it renews, and for `tenancies.manage` the button **Start a renewal** (dialog: start date, end date (optional), rent, frequency; note "The renewal is a new tenancy. Upload the agreement you will use for it; the tenant signs and uploads it back, as for any tenancy.").
- **Tenancy page, Move-out card** (active with a last day, or ended; not for `renewed`): rows Notice, Last day, Move-out date, Check-out inspection, Final meter readings, Keys returned, Forwarding address (managing side), each "Not recorded" when empty; buttons **Record notice**, **Withdraw notice**, **Edit move-out details**, **Forwarding address**; the warning of D11.
- **Deposit return card** (where the Deposit card shows, when the move-out applies): the summary of D14, **Add deduction**, **Reverse**, the response and return date in the move-out dialog. Fixed text: "This is a record. The app does not hold, pay or return deposit money."
- **Archive**: on an ended tenancy, **Archive tenancy** with the confirmation "Archive this tenancy? It becomes read-only history. Tenants without another tenancy here lose access. This cannot be undone." An archived tenancy shows "Archived on {date}. This tenancy is read-only."
- **My tenancy**: the tenant's active and ended-not-archived tenancies; the Move-out card (notice, dates, check-out link, their forwarding address with **Give a forwarding address**) and the Deposit return card.
- **Tenancies list**: an "Archived" filter (Current, Archived, All) and an "Archived" badge; for `move_out.manage`, a **Renewal reminders** card (on or off, days before the fixed end).

## 7. Notifications

Category `tenancy`, its own email switch in notification preferences ("Tenancy renewals and move-out"). Titles:

- `tenancy.renewal_due` (managing side and landlords): "The fixed term of the tenancy at {address} ends soon".
- `tenancy.renewal_due_tenant` (tenants): "Your fixed term at {address} ends soon".
- `tenancy.notice_recorded`: "A notice to end the tenancy at {address} has been recorded".
- `tenancy.notice_withdrawn`: "A notice to end the tenancy at {address} has been withdrawn".
- `tenancy.deposit_returned`: "The deposit for {address} is recorded as returned".

Emails: the title, then "Sign in to see it: {link}". Composers check again when writing that the recipient still has access and the tenancy is not archived (archived: `skipped`).

## 8. Retention and privacy

- Forwarding address: D13 (365 days after the last day; at once on erasure of a tenant of the tenancy).
- Move-out notes, keys note, meter readings, notice notes and withdrawal reasons, deposit deduction descriptions and reasons: blanked 6 years after the tenancy's end (D19); dates, amounts and rows stay.
- Archive does not shorten or lengthen any retention; it only removes tenant memberships and makes the record read-only.
- Logs and audit metadata: ids, kinds, field names, dates, counts and amounts only.
- Landlords in an agency workspace never see the forwarding address. Tenants never see another tenancy's records.

## 9. Out of scope

E-signature; payments of any kind (deposit return, rent, fees); deposit scheme integrations or dispute case handling; generating notices or any legal document; checking notice periods or validity; tenants giving notice in the app; contractor booking for cleaning or repairs; per-person forwarding addresses; un-archiving; changing rent on an active tenancy; SMS and push; PDF generation on the server; automatic renewal.

## 10. Test strategy

- **Schema** (testcontainers, non-superuser owner): every new check, guard and unique index; the archive insert guard on each of the five tables; `tenancies_archived` and `tenancies_archive_guard`; `renewed` end reason; row-level security (no scope, other agency, insert with another agency's id); no `DELETE` grants; upgrade and downgrade.
- **Renewal**: draft created with the tenants and the agreement; one open renewal; activation schedules or finishes the old tenancy, reverses its later charges, keeps tenant memberships, carries the deposit once; overlap refusals unchanged.
- **Notice**: record sets the scheduled end (future) or ends now (past); withdraw cancels it and restores reversed charges (6a rule); one live notice; refusals and messages.
- **Move-out and forwarding**: who can edit when; tenant gives own address, not another tenancy's (404); landlord never sees it; erasure blanks it.
- **Deposit return**: cap, request-key double submit, return date locks deductions, carried-over deposit refuses deductions, `rent` deduction leaves the ledger untouched.
- **Archive**: manual and by the job, memberships removed only without another tenancy, every write route returns 409 afterwards, retention purges still run on archived rows.
- **Jobs**: renewal reminder window (before, on and after the end date, lead time edges, missed runs, no repeats, off switch, decision recorded suppresses it); forwarding blanking; retention blanking; idempotent reruns.
- **Isolation matrix**: every new route against every role and another workspace; `test_role_permissions_match_the_spec` and `test_reference_data` updated for 47 to 49.
- **Frontend** (Vitest, MSW): each card per role, wording ("Not recorded", no banned words), dialogs with field checks, archived read-only view, My tenancy with an ended tenancy.
- **Wording check**: a unit test greps the new backend and frontend sources for the banned words of section 1.
