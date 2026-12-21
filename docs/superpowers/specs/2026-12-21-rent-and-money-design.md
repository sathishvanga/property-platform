# Rent and money (sub-project 6) - design

Status: approved by the owner on 2026-12-21, including the proposed answers in section 11.

Builds on the Foundation, properties and tenancies, self-managing landlords, landlord-own-properties, messages and notifications (7a), issues and complaints (8a, evidence files) and inspections (8b-1) specs. Their rules apply unless this spec changes them.

## 1. Purpose and core rule

The managing side (an agency, or the owner of a self-managed workspace) tracks what rent is due on each tenancy and records what was received. Tenants and landlords can see it.

**Core rule: the app keeps records. It does not take, hold or send money.** It never states that someone is legally in arrears, gives a legal deadline or judges compliance. "Arrears" in the app means "due and not recorded as received".

## 2. Owner decisions (2026-12-21)

| # | Decision |
|---|---|
| O1 | Payments are recorded only. No online collection. |
| O2 | The whole roadmap item is in scope: rent tracking, reminders, deposits, landlord statements and exports. |
| O3 | Built in three parts: 6a tracking, 6b reminders, 6c deposits, statements and exports. |
| O4 | Tracking starts from a first due date chosen per tenancy, with an opening balance. |
| O5 | Balances come from a ledger of entries. Payments clear the oldest charge first. |
| O6 | The designs of 6a, 6b and 6c in sections 4 to 6 were approved section by section. |

Points marked **(proposed)** were not discussed. They are listed again in section 11 for confirmation.

## 3. Who can do what

| Action | Managing side | Landlord in an agency | Tenant |
|---|---|---|---|
| Set up tracking, record and reverse entries | Yes | No | No |
| View ledger and receipts | Yes | Own properties | Own tenancy |
| Reminder settings and pause | Yes | No | No |
| Record a deposit | Yes | No | No |
| View deposit record and certificate | Yes | Own properties | Own tenancy |
| Deductions | Yes | No | No |
| Statements | Any landlord | Their own | No |
| Exports | Workspace | Own properties | No |

New permissions: `rent.manage` (agency admin, agency staff, workspace owner) and `rent.view` (those roles, landlords and tenants). Co-owners of a self-managed property are on the managing side only if they are the workspace owner, as elsewhere. Another workspace gets 404.

## 4. Part 6a: rent tracking

### 4.1 Rules

- Tracking can be set up on an `active` or `ended` tenancy. Draft and cancelled tenancies have none.
- Setup takes a **first tracked due date** and an **opening balance**: nothing owed, an amount owed, or an amount paid ahead. Until setup, the tenancy shows "Rent not tracked", never zero or arrears.
- Amount and frequency come from the tenancy's `rent_pence` and `rent_frequency`, which are frozen on an active tenancy.
- Weekly: every 7 days from the first due date. Monthly: the same day of the month, or the last day of a shorter month. A 31st stays the anchor: 31 January, 28 February, 31 March.
- Charges are created up to 35 days ahead, at setup and by the daily job. Creating them twice is impossible (unique per tenancy and due date).
- Charges continue while the tenancy is active, including after a fixed `end_date`. When a tenancy ends, charges with a due date after `ended_on` are reversed by the system.
- **Scheduled end** (added 2026-12-21). A last day after today is stored on the tenancy, which stays `active` (properties and tenancies spec, 5.3). Charges and reminders run up to and including that day; charges after it are reversed at once and none are created. If the day moves later or the end is cancelled, every due date of the current schedule whose latest charge was reversed by the end is charged again (as a new entry; the reversed one stays in the ledger). A charge reversed by hand stays reversed. Once the day has passed the tenancy is `ended`, and reminders stop, as for any ended tenancy.
- No automatic part-period calculation **(proposed)**. The managing side records a credit or an extra charge with a reason.
- A rent change needs a new tenancy (existing rule). The old ledger stays; the new one starts with its own opening balance.
- Setup can be changed only while no payment has been recorded. After that, correct with adjustments.
- **Balance** = all charges and debits, minus all payments and credits, ignoring reversed entries.
- **Arrears** = charges and debits due before today, minus all payments and credits, if above zero. Today is the date in Europe/London.
- A charge is **Paid**, **Part paid**, **Due** or **Overdue**, worked out by applying credits to the oldest charge first. Allocation is never stored.

### 4.2 Data (migration `0019_rent`)

Agency-owned tables follow the existing rules: `agency_id`, forced row-level security, composite foreign keys, no `DELETE` grant to the app role.

- `rent_accounts`: one per tenancy. `first_due_on`, `created_by`, `created_at`, `updated_at`.
- `rent_entries`: `tenancy_id`, `kind` (`charge`, `opening_owed`, `opening_credit`, `payment`, `debit`, `credit`), `amount_pence` (above zero), `effective_on` (due date or date received), `method` (payments: `bank_transfer`, `standing_order`, `cash`, `cheque`, `card`, `other`), `reference` (up to 100), `note` (up to 500, required for `debit` and `credit`), `receipt_number` (payments only), `request_key` (unique per tenancy), `created_by`, `created_at`, `reversed_at`, `reversed_by`, `reversal_reason` (required when reversed).

An entry is never edited. The only change allowed is setting the reversal fields once, enforced by a database guard. Receipt numbers come from `record_counters`, shown as `RCT-00012`.

`request_key` is sent by the form, so a double click or a retried request cannot record a payment twice. Payments dated in the future are refused.

### 4.3 Screens and API

- Tenancy page: a "Rent" card (next due, balance, arrears) and `/tenancies/:id/rent` with the ledger, set up, record payment, add adjustment and reverse.
- `/rent`: managing-side list of tenancies with next due date, balance and arrears, filters "In arrears" and "Not tracked".
- Home: expected this month (charges due this month), received this month (payments dated this month), outstanding (total arrears today). A count of tracked and untracked tenancies sits beside them, so the totals are not read as complete.
- Tenant, on My tenancy: next due date, amount, balance, payment history and receipts.
- Receipt page `/rent/receipts/:id`: number, date received, amount, method, property address, tenant names, who recorded it. A reversed payment's receipt stays, marked "Cancelled". Printed or saved through the browser.
- Lists are paged and failed loads show an error, never "nothing owed".

Lock order: property (share), tenancy, rent account.

## 5. Part 6b: reminders (migration `0020_rent_reminders`)

- **Off** for a workspace until the managing side turns it on. A single tenancy can be paused, with an optional note.
- Only tracked, active tenancies.
- Stored in `rent_reminder_settings` (one per workspace: enabled and the three day counts) and on `rent_accounts` (`reminders_paused_at`, `reminders_pause_note`).
- Default timings, adjustable per workspace: 3 days before the due date, 3 days after, and 14 days after. Nothing further.
- A reminder goes only if that charge is not fully covered when it is sent.
- Never for the opening balance, or for charges due before tracking was set up.
- Each charge gets each reminder at most once (`rent_reminders`, unique on entry and kind). After a missed job run, only the latest applicable reminder is sent, and nothing for a charge more than 30 days old.
- Recipients: current tenants of the tenancy, by email and in the notification list. The managing side gets one in-app arrears alert per tenancy per charge, no email.
- Wording, fixed:
  - Before: "Rent is due soon for {address}."
  - After: "We have not recorded a rent payment for {address}. If you have already paid, please contact {Agent or Owner}."
- No amounts or dates in email **(proposed)**, matching how other emails name only a reference and address. The link leads to the figures.
- New notification category `rent` with its own email switch.
- Sent by the daily job after charges are created. The jobs task needs the email settings and `ses:SendEmail`, which it does not have today.

## 6. Part 6c: deposits, statements and exports (migration `0022_deposits_statements`; `0021` became the scheduled tenancy end)

### 6.1 Deposits

- `tenancy_deposits`: `amount_pence`, `received_on`, `held_by` (`scheme`, `landlord`, `agency`), `scheme_name`, `reference`, `protected_on`, `note`. Editable by the managing side, with every change audited.
- Optional certificate file through the existing evidence pipeline (cleaned and scanned), visible to everyone who can see the record.
- A deposit never changes the rent ledger.
- The managing side sees "Not recorded as protected" while `protected_on` is empty. No deadline and no compliance statement.
- Returns and deductions from a deposit belong to sub-project 9.

### 6.2 Landlord statements

- For one landlord and a date range of up to 24 months: by property, rent received, deductions and net.
- `rent_deductions`: `property_id`, `dated_on`, `category` (`management_fee`, `repair`, `other`), `description`, `amount_pence`. Reversed, never edited.
- A statement is worked out when opened. It is not saved, so a later reversal changes an earlier period. The page shows when it was produced **(proposed)**.
- Reversed payments and deductions are listed, marked, and left out of totals.
- A property with several landlords appears in full on each one's statement, with "Shared with other landlords". No ownership shares are recorded **(proposed)**.
- The page says it is a record and does not mean money has been sent. Printed or saved through the browser.

### 6.3 Exports

CSV of charges, payments, arrears and statement lines for a date range, limited to what the user can already see. Values that a spreadsheet would treat as a formula are escaped. Each export is audited.

## 7. Audit, erasure and retention

- Audit: tracking set up or changed, entry created, entry reversed, settings changed, deposit changed, export made. Ids, types and amounts only. References and notes never go into logs, audit metadata or notifications.
- Erasure keeps financial records inside retention; the person shows as "Erased person". The erase notice says until when.
- Retention: 6 years after the tenancy ends, or after the last entry if later **(proposed, needs legal advice)**. A purge blanks references, notes and reasons, deletes deposit files and keeps amounts, dates and rows.
- Arrears do not block erasure **(proposed)**.

## 8. Errors

Refusals use the existing problem format, for example: "Set up rent tracking first", "This payment has already been recorded", "This entry is already reversed", "A payment cannot be dated in the future", "Tracking cannot be changed after a payment is recorded".

## 9. Testing

- Due-date arithmetic: month ends, leap years, weekly, the British clock changes.
- Allocation: part payments, overpayment, credits, reversals, opening balances.
- Isolation matrix for every route across roles and workspaces.
- Concurrency: double submit, two reversals at once, job against manual entry, tenancy ending while a payment is recorded.
- Reminders: paid before sending, paused, opted out, missed runs, no repeats.
- CSV escaping and scope.

## 10. Out of scope

Online collection and bank feeds, late fees and interest, legal notices, automatic part-period rent, deposit returns (9), paying landlords, tax reports, PDF generation on the server, multiple currencies, SMS and push.

## 11. To confirm

| # | Question | Proposed answer |
|---|---|---|
| 1 | Calculate part periods automatically? | No, record an adjustment |
| 2 | Amounts in reminder emails? | No, link only |
| 3 | Save statements as fixed copies? | No, show when produced |
| 4 | Split shared properties between landlords? | No, show in full and say so |
| 5 | Keep records for 6 years? | Yes, pending legal advice |
| 6 | Should arrears block erasing a person? | No |
| 7 | Tenants lose most access when a tenancy ends. Should they keep their receipts? | Not in this sub-project; decide with move-out (9) |

## 12. Delivery

Three plans, built in order, each usable and reviewable on its own: 6a (tracking), 6b (reminders), 6c (deposits, statements, exports). Each plan is written when the one before it is built.
