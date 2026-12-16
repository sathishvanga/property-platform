# Messages and notifications (sub-project 7a) - design

Status: draft by the assistant on 2026-12-17, pending owner review. Every choice the owner has not already made is marked "Decision (recommended)" with the reason and the alternative, so each can be reversed in review.

Builds on: `2026-12-11-foundation-design.md`, `2026-12-12-properties-tenancies-design.md`, `2026-12-13-self-managing-landlords-design.md`, `2026-12-15-landlord-own-properties-design.md`, `2026-12-16-public-marketplace-design.md`, `2026-12-16-viewings-design.md` and `2026-12-13-agreements-design.md` (4). All their rules apply unless this spec changes them explicitly. Implementation starts only after the Agreements branch is merged to `main`: this sub-project reuses its email sender, its `notification_log` table, its private document bucket and its malware scanning, and migration 0016 follows 0015.

## 1. Purpose and core rule

People on a tenancy or a property can talk to the people who manage it, inside the platform, with a dated history and attachments. Every user gets an in-app list of notifications, chooses which notifications also come by email, and can see whether each email was sent.

Core rule: a conversation always belongs to one property or one tenancy, and only the people with a current relationship to that record can read or write in it. Messages are a record: once sent they are not edited or deleted by users, and they follow the retention schedule of the record they belong to.

Blueprint basis (`property_management_platform_updated_agreement_workflow.pdf`, version 2.0):

- Section 2, included capabilities: "Property-specific messaging, notifications and activity timelines."
- Section 3, portal navigation: "Messages" in the landlord, tenant and agency portals.
- Section 5, tenant dashboard: "Issue and complaint status, messages and outstanding requests"; other tenant actions: "Access tenancy documents and communications."
- Section 6, agency capabilities: "Manage rent records, inspections, issues, complaints and communications."
- Section 12, communications: "Property- and tenancy-linked messaging." "Email, push and optional SMS notifications." "Notifications for agreement upload, tenant re-upload, corrections and final completion." "Rent reminders, inspection notices and issue updates." "Message history with timestamps and attachments." "User notification preferences and delivery status."
- Section 13: the platform holds "communications"; "Set retention schedules by data type and jurisdiction."
- Section 14, core entities: "Message / Notification: Participants, delivery status, content reference and timestamps."; integration layer: "optional e-signature, identity, payment, email and push providers."
- Section 15: "Notifications: Email / push / optional SMS"; "Keep provider-specific integrations behind internal service interfaces."
- Section 16, phase 4: "Tenant dashboard, rent schedules, payment records and notifications."; testing checklist: "Audit trail, notifications and access revocation tests."
- Roadmap row 7: "property and tenancy messaging, notification preferences, push and optional SMS, activity timelines (builds on the email basics from 4)."

Approved exceptions relied on here: the owner workspace (the owner is the managing side of their own workspace, as the agency is of its own). No other feature beyond the blueprint is added.

## 2. Split: 7a and 7b

Roadmap row 7 holds four features of different weight. Built together they exceed the 8 to 10 task budget, so the row is split:

| Part | Content | Why here |
|---|---|---|
| **7a (this spec)** | In-app notifications, notification preferences, email delivery status, property and tenancy messaging with attachments; the agreement emails from 4 move onto the shared notification service | Everything needed for "Messages" in the three portals and section 12's preferences and delivery status, with no new third-party account (email already goes through Amazon SES from 4) |
| **7b (later spec)** | Activity timelines (property, tenancy, landlord dashboard "Recent activity"), push notifications, the SMS channel interface | Timelines read events from several modules and are better built once 6 and 8 add rent, inspection and issue events. Push needs a browser or app delivery decision (open question 12.3). SMS needs a provider and cost decision (open question 12.4) |

7a keeps the notification channel generic (section 5.6) so 7b adds push and SMS without changing the 7a tables, other than widening a check constraint.

## 3. Decisions

The owner has made no messaging-specific decisions yet. The assistant took the following, each recommended:

| # | Decision (recommended) | Why | Alternative |
|---|---|---|---|
| D1 | Two kinds of conversation. A **tenancy conversation** is between the tenants of one tenancy and its managing side. A **property conversation** is between the landlords of one property and its managing side. The managing side is everyone holding `messages.manage` in the workspace: agency admins and staff in an agency, the owner in a self-managed workspace. | Section 12 says "property- and tenancy-linked messaging", and section 6 puts communications with the agency. Two fixed audiences keep tenant and landlord conversations apart by default, so neither sees what was not written for them. In a self-managed workspace the owner is the managing side, so tenant and owner talk directly. | A three-way conversation (tenants, landlords and agency) on a tenancy: the blueprint never says tenants and landlords in an agency talk directly; open question 12.1. |
| D2 | Who can start a conversation: the managing side (either kind, on any property or tenancy in the workspace), a tenant (tenancy conversation on their own tenancy), a landlord (property conversation on their own property). Each conversation has a subject (1 to 120 characters). Several conversations per record are allowed. | Lets the tenant raise a topic and the agency keep topics apart (for example "Boiler access" and "Parking permit"), without inventing categories. | One conversation per tenancy: simpler, but topics mix and the history is harder to read. |
| D3 | Tenancy conversations exist for draft and active tenancies. Once the tenancy is ended or cancelled, its conversations become read-only. Property conversations become read-only when the property is archived. History stays visible to whoever still has access. | Matches "message history" while stopping new traffic on closed records. Move-out communications (9) happen while the tenancy is still active. | Keep conversations writable for a period after the end date: useful for deposit questions, but that is sub-project 9's workflow; open question 12.9. |
| D4 | Access follows current relationships, checked on every request: a tenant loses access when removed from the tenancy, a landlord when removed from the property, staff when their membership ends. People named on a draft tenancy who still hold the `applicant` role take part as tenants. | The blueprint's testing checklist requires access revocation tests; the same rule the Agreements resolver uses. Applicants on a draft tenancy already see the agreement (migration 0015 grants them `agreements.view`). | A participant list frozen at creation: a removed tenant would keep reading. |
| D5 | Messages are immutable: no editing or deleting by users. The body is blanked only by retention or erasure (section 10). | "Message history with timestamps" is a record that may matter in a dispute; the same no-silent-change rule as agreement files and events. | Edit or delete within a few minutes: common in chat apps, not in the blueprint; open question 12.6. |
| D6 | Attachments: up to 5 per message, PDF, JPEG or PNG, at most 10 MiB each, stored in the Agreements document bucket under their own prefix, scanned before anyone can download them, downloaded through 5-minute presigned links after a permission check. | "Message history with timestamps and attachments". Reuses the bucket, presigned upload, content sniffing, GuardDuty scan and fake scanner from 4, so no new infrastructure. Formats match signed agreement copies. | DOCX too (macro risk, no preview), or a separate attachments bucket (more infrastructure for the same controls). |
| D7 | Unread state per person per conversation (`last_read_at`). Unread counts show on "Messages" in the navigation and on each conversation. No read receipts are shown to other people. | Needed to know what is new. Read receipts are a social feature the blueprint does not mention. | Show "Seen by" to the sender: not in the blueprint. |
| D8 | Every notification creates an in-app entry for the recipient (the notification centre, a bell in the header with an unread count). In-app entries cannot be switched off. | The tenant portal must show "what action is required and what has happened" (section 5). An always-on in-app list means no notice is ever lost when email is off. | Make in-app optional too: a user could miss an agreement step entirely. |
| D9 | Preferences: per user, per category, email on or off; default on. Categories in 7a: `agreements` and `messages`. Sub-projects 6, 8 and 9 add `rent`, `inspections`, `issues` and `tenancy` when they add their notifications. Account emails sent by Cognito (sign-up, password reset) are not affected. | Section 12: "User notification preferences". Categories match the blueprint's own grouping of notifications (agreement steps, rent reminders, inspection notices, issue updates). Per category, not per type, keeps the settings page short. | Per notification type (many toggles), or one global switch (too coarse). Whether agreement emails may be switched off at all is open question 12.7. |
| D10 | Preferences are per user, not per workspace: one setting applies in every workspace the person belongs to. | A person with two landlord memberships expects one switch. The `users` table is global already. | Per membership: more settings for a rare case. |
| D11 | Delivery status: every email attempt is logged (`notification_log`, from 4) with channel, status (`sent`, `failed`, `skipped`, `suppressed`) and a link to the in-app entry. The recipient sees the status of their own recent emails on the notification settings page. The managing side sees, under each message they can read, a per-recipient line with the role label and status (for example "Tenant: emailed", "Tenant: email off"), never an address. | Section 12: "delivery status"; section 14: Message / Notification holds "delivery status". Lets staff know whether a tenant was told, without storing addresses or bodies. | Show delivery status to recipients only: staff could not tell whether an urgent message reached anyone. |
| D12 | Message emails contain no message text: "You have a new message from the agent about 12 High Street, London. Sign in to read it: <link>". The sender is described by role (agent, landlord, tenant, owner), never by name. | Keeps personal content inside the platform, matches the Agreements rule that emails never name other people, and avoids storing or logging bodies. | Include the first 200 characters: more convenient, but the text then sits in mail systems the platform cannot erase. Open question 12.8. |
| D13 | Message email throttle: a recipient gets a message email only when the conversation goes from read to unread for them (no earlier unread message from someone else). Further messages while it stays unread add in-app entries only. | Prevents a burst of emails during a back-and-forth, with no scheduler, queue or digest job. | A digest job every 15 minutes: needs a scheduled task and new infrastructure. |
| D14 | Notification entries store no text: a type, a category, a target (`agreement` or `conversation` id) and timestamps. Titles are composed when read, in the reader's view, from the type and target. | Section 14: "content reference". Nothing personal to erase in the entries themselves; matches the `notification_log` rule from 4. | Store a rendered title: simpler reads, but personal data (addresses, subjects) copied into another table. |
| D15 | The agreement notices from 4 move onto the shared notification service: they gain in-app entries, respect the `agreements` email preference, and log with the new columns. The existing email wording does not change. The agreement "Action needed" cards stay as they are. | One way to notify across the product; section 12 lists agreement notifications first. | Leave agreements on their own code path: two delivery paths and preferences that would not apply to agreements. |
| D16 | Push and SMS are not built in 7a. The channel column and preference table are shaped for them (section 5.6), and 7b adds each behind a sender interface with a logging implementation, as `EmailSender` has. | Section 15 asks for providers "behind internal service interfaces". Push needs a delivery decision and SMS needs a provider and cost decision before code is worth writing. | Build both interfaces now with log senders only: code with no user-facing effect, and its shape would be guessed before the decisions. |
| D17 | Rate limit: `PP_MESSAGE_RATE_PER_HOUR` (default 60) successful messages per user per hour, counted in Redis after commit like the viewing request limit; plus the existing per-IP limit. | Stops a compromised or misused account flooding a conversation and the email channel. | No limit: emails are throttled (D13), but in-app spam and storage are not. |

## 4. Scope

In scope (7a):

1. Migration 0016: tables `conversations`, `messages`, `message_attachments`, `conversation_reads`, `notifications`, `notification_preferences`; new columns on `notification_log`; permissions 31 and 32 with role grants.
2. A shared notification service (`app/notifications/`): create in-app entries inside the action's transaction, deliver emails after commit, check preferences, log every attempt. The agreement notices move onto it (D15).
3. API: notification centre (list, unread count, mark read, mark all read), preferences (read, update), recent delivery status; conversations (list, create, read with messages, send, mark read), attachments (presign, download), delivery summary per message.
4. Message notifications (in-app always, email with the throttle in D13).
5. Erasure and retention for messages, attachments, notifications and preferences.
6. App frontend: header bell and `/notifications`; `/messages` list and `/messages/:id` thread with composer and attachments; "New conversation" dialog; "Messages" cards on tenancy detail, property detail and My tenancy; notification settings on `/profile`; navigation changes.

Out of scope for 7a: activity timelines, push notifications and the SMS channel (7b); rent reminders, inspection notices and issue updates (added as notification types by 6 and 8 on this service); messaging for applicants about a listing or application (open question 12.2); three-way tenant, landlord and agency conversations (open question 12.1); editing or deleting messages; read receipts; quiet hours, digests or scheduled reminders; staff assignment to conversations; internal staff notes on conversations (complaints get internal notes in 8); message search; emails with message text.

## 5. Data model (migration `0016_messages_notifications`)

Agency-owned tables follow the Foundation rules: `agency_id`, row-level security enabled and forced with the `agency_isolation` policy (`USING` and `WITH CHECK` on `app.agency_id`, as in 0015), composite foreign keys that include `agency_id`, `timestamptz` timestamps, least-privilege grants to `app_user`.

### 5.1 `conversations`

| Column | Type and rule |
|---|---|
| `id` | uuid primary key, `gen_random_uuid()` |
| `agency_id` | uuid not null, references `agencies` |
| `kind` | text not null, `CHECK (kind IN ('tenancy', 'property'))` |
| `property_id` | uuid not null; composite foreign key (`agency_id`, `property_id`) to `properties` |
| `tenancy_id` | uuid, nullable; composite foreign key (`agency_id`, `tenancy_id`) to `tenancies` |
| `subject` | text not null, `char_length` 1 to 120 (blanked to `''` at purge) |
| `created_by` | uuid not null, references `users` |
| `last_message_at` | timestamptz not null |
| `purged_at` | timestamptz, nullable |
| `created_at`, `updated_at` | timestamptz not null default `now()` |

Constraints: `conversations_kind_fields`: `(kind = 'tenancy') = (tenancy_id IS NOT NULL)`; `UNIQUE (agency_id, id)`. The service checks that a tenancy conversation's `property_id` is the tenancy's property.

Indexes: (`agency_id`, `last_message_at DESC`); (`tenancy_id`); (`property_id`, `kind`).

Grants: `SELECT, INSERT` and `UPDATE (last_message_at, updated_at, subject, purged_at)`. No `DELETE`.

### 5.2 `messages`

| Column | Type and rule |
|---|---|
| `id` | uuid primary key |
| `agency_id` | uuid not null |
| `conversation_id` | uuid not null; composite foreign key to `conversations` |
| `sender_user_id` | uuid not null, references `users` |
| `body` | text not null, `char_length` 1 to 5,000 while not blanked; `''` once blanked |
| `blanked_at` | timestamptz, nullable (set by erasure or purge) |
| `created_at` | timestamptz not null default `now()` |

Constraint: `body <> '' OR blanked_at IS NOT NULL`. Index (`conversation_id`, `created_at`). Grants: `SELECT, INSERT`, and `UPDATE (body, blanked_at)` only. A `messages_guard` trigger (same shape as `agreement_events_guard`) allows an update only when it sets `blanked_at` and `body = ''`; anything else raises `check_violation`. No `DELETE`.

### 5.3 `message_attachments`

| Column | Type and rule |
|---|---|
| `id` | uuid primary key (server generated before upload) |
| `agency_id` | uuid not null |
| `conversation_id` | uuid not null; composite foreign key to `conversations` |
| `message_id` | uuid, nullable until the message is sent; composite foreign key to `messages` |
| `uploaded_by` | uuid not null, references `users` |
| `object_key` | text not null unique (built from server ids only: `messages/{agency_id}/{conversation_id}/{id}`) |
| `display_filename` | text not null, at most 200 characters, sanitised (blanked to `''` at purge) |
| `content_type` | text not null, `CHECK (content_type IN ('application/pdf', 'image/jpeg', 'image/png'))` |
| `size_bytes` | bigint not null, 1 to 10,485,760 |
| `sha256` | text not null, 64 lower-case hex characters |
| `scan_status` | text not null default `pending`, `pending`, `clean`, `infected` or `failed` |
| `purged_at` | timestamptz, nullable |
| `created_at` | timestamptz not null default `now()` |

Grants: `SELECT, INSERT`, `UPDATE (message_id, scan_status, display_filename, purged_at)`. A guard trigger keeps the scan result final once it leaves `pending`, allows `message_id` to be set once (null to a value), and allows `display_filename` to change only to `''` with `purged_at`. Index (`message_id`); partial index on (`created_at`) where `message_id IS NULL` for the staging clean-up.

### 5.4 `conversation_reads`

`agency_id`, `conversation_id`, `user_id` (references `users`), `last_read_at` timestamptz not null; primary key (`conversation_id`, `user_id`); composite foreign key to `conversations`. Grants: `SELECT, INSERT, UPDATE`, and `DELETE` (erasure removes a person's rows).

### 5.5 `notifications` (in-app entries)

| Column | Type and rule |
|---|---|
| `id` | uuid primary key |
| `agency_id` | uuid not null, references `agencies` |
| `recipient_user_id` | uuid not null, references `users` |
| `type` | text not null, 1 to 60 characters (for example `agreement.released`, `message.received`) |
| `category` | text not null, `CHECK (category IN ('agreements', 'messages'))` (widened by 6, 8 and 9) |
| `target_type` | text not null, `CHECK (target_type IN ('agreement', 'conversation'))` (widened likewise) |
| `target_id` | uuid not null (no foreign key: targets live in different tables) |
| `read_at` | timestamptz, nullable |
| `created_at` | timestamptz not null default `now()` |

Index (`recipient_user_id`, `agency_id`, `created_at DESC`) and a partial index where `read_at IS NULL`. Grants: `SELECT, INSERT, UPDATE (read_at), DELETE` (erasure and retention).

### 5.6 `notification_log` (from 0015, extended)

New columns: `notification_id` uuid, nullable (rows written before 0016 have none), foreign key to `notifications` `ON DELETE SET NULL`; `channel` text not null default `'email'`, `CHECK (channel IN ('email'))` (7b widens to `push` and `sms`). The status check gains `suppressed` (the recipient's preference is off). `skipped` keeps its 0015 meaning (recipient erased or target gone). Grants gain `DELETE` for the retention purge. Still no address, subject or body.

### 5.7 `notification_preferences`

`user_id` (references `users`), `category` text (`CHECK` as in 5.5), `email_enabled` boolean not null, `updated_at`; primary key (`user_id`, `category`). A missing row means the default (on). Not agency-owned: like `users`, the table has no row-level security; the preferences service always filters by the caller's own id, and the delivery service reads only the recipient's row. Grants: `SELECT, INSERT, UPDATE, DELETE`.

Decision (recommended): no row-level security on this table, matching `users`. Alternative: a user-scoped policy on `app.user_id`, which would then need a security-definer function so delivery can read another user's preference.

### 5.8 Permissions and roles (same migration)

| Id | Permission | Description | Granted to |
|---|---|---|---|
| 31 | `messages.use` | Read and write in conversations you take part in | `agency_admin`, `agency_staff`, `owner_landlord`, `landlord`, `tenant`, `applicant` |
| 32 | `messages.manage` | Act as the managing side in every conversation in the workspace | `agency_admin`, `agency_staff`, `owner_landlord` |

`owner_landlord` is granted explicitly (0011 copied permissions once). The notification centre and preferences need no permission: any signed-in user, own records only. The downgrade removes the grants, permissions, new tables, policies, triggers, new `notification_log` columns (deleting `suppressed` rows first) and restores the 0015 checks. Tested upgrade and downgrade as the non-superuser owner.

### 5.9 Settings

| Setting | Default | Use |
|---|---|---|
| `PP_MESSAGE_RATE_PER_HOUR` | 60 | D17 |
| `PP_MESSAGE_ATTACHMENT_MAX_BYTES` | 10485760 | D6 |
| `PP_NOTIFICATION_RETENTION_DAYS` | 365 | Section 10.3 |
| `PP_MESSAGE_RETENTION_YEARS` | 6 | Section 10.3 |

## 6. Access

### 6.1 Conversation resolver

New resolver `ConversationResolver`, kind `conversation`. A caller can see a conversation when:

- they hold `messages.manage` (row-level security still applies); or
- `kind = 'tenancy'` and they are on the tenancy (`tenancy_tenants.user_id`); or
- `kind = 'property'` and they are a landlord of the property (`property_landlords`).

In a self-managed workspace, co-owners hold the `landlord` role, so they take part in property conversations of the properties they co-own, and the owner sees everything as the managing side. Unknown ids and ids the caller cannot see both return 404.

### 6.2 Who may do what

| Action | Rule |
|---|---|
| List conversations, read one | `messages.use` (or `manage`) and the resolver |
| Start a tenancy conversation | `messages.manage` for any tenancy in the workspace; `messages.use` and on the tenancy (D2); tenancy is `draft` or `active` |
| Start a property conversation | `messages.manage` for any property; `messages.use` and landlord of the property; property not archived |
| Send a message | Can see the conversation, and it is writable (D3) |
| Upload or download an attachment | Can see the conversation; download only when `clean` |
| Mark read | Can see the conversation |
| Message delivery summary | `messages.manage` and can see the conversation |
| Notification centre, preferences, own delivery status | Signed in, own rows only |

A refused action returns 403 with an audit row (`outcome=denied`). Every new route joins the isolation matrix (cookie and bearer, each role, other agency) and the route coverage test.

### 6.3 What each audience sees

| Field | Managing side | Landlord (property conversation) | Tenant (tenancy conversation) |
|---|---|---|---|
| Sender name | Yes | Yes | Yes |
| Sender role label (Agent, Owner, Landlord, Tenant) | Yes | Yes | Yes |
| Message body, time, attachments | Yes | Yes | Yes |
| Per-recipient delivery line (D11) | Yes | No | No |
| Property address | Yes | Yes | Yes (their own tenancy) |

Erased people show as "Erased person", as elsewhere.

## 7. API

All routes under `/api/v1`, Foundation conventions (problem JSON, CSRF on cookie writes, cursor pagination with `Page[T]`, `X-Membership-Id` for bearer).

| Method | Path | Body | Access | Success |
|---|---|---|---|---|
| GET | `/notifications?unread=&cursor=&limit=` | | signed in | `Page[NotificationOut]` |
| GET | `/notifications/summary` | | signed in | `{"unread": n, "unread_messages": n}` |
| POST | `/notifications/{id}/read` | | own | 204 |
| POST | `/notifications/read-all` | | own | 204 |
| GET | `/me/notification-preferences` | | signed in | `{"categories": [{"category", "email_enabled"}]}` |
| PUT | `/me/notification-preferences` | `{"categories": [{"category", "email_enabled"}]}` | signed in | same shape |
| GET | `/me/notification-deliveries?cursor=&limit=` | | signed in | `Page[DeliveryOut]` (last 90 days, own) |
| GET | `/conversations?property_id=&tenancy_id=&unread=&cursor=&limit=` | | `messages.use` + resolver | `Page[ConversationListItem]` |
| POST | `/conversations` | `kind`, `tenancy_id` or `property_id`, `subject`, `body`, `attachment_ids` (optional) | section 6.2 | 201 `ConversationOut` |
| GET | `/conversations/{id}` | | resolver | `ConversationOut` |
| GET | `/conversations/{id}/messages?before=&limit=` | | resolver | `Page[MessageOut]`, newest first |
| POST | `/conversations/{id}/messages` | `body`, `attachment_ids` (optional, up to 5) | resolver, writable, rate limited | 201 `MessageOut` |
| POST | `/conversations/{id}/read` | | resolver | 204 |
| POST | `/conversations/{id}/attachments/presign` | `filename`, `size_bytes` | resolver, writable | `{"attachment_id", "upload": PresignedPost}` |
| POST | `/conversations/{id}/attachments/{attachment_id}/confirm` | | uploader | `AttachmentOut` (sniffs content type, records size and hash, starts the scan) |
| GET | `/conversations/{id}/attachments/{attachment_id}/download` | | resolver, `clean` | `{"url"}` (5 minutes, `Content-Disposition: attachment`) |
| GET | `/conversations/{id}/messages/{message_id}/deliveries` | | `messages.manage` + resolver | `[{"recipient_role", "recipient_name", "channel", "status", "at"}]` |

Creating a conversation and sending a message run in one transaction: insert the message, link the attachments (each must be the caller's own, confirmed, `clean` or `pending`, unattached and in the same conversation), update `last_message_at`, set the sender's `last_read_at`, create in-app notifications for every other participant, audit. Emails go after commit (section 9).

Opening a conversation (`GET /conversations/{id}`) does not mark it read; the client calls `/read` when the thread is shown. Marking a conversation read also marks that person's `message.received` notifications for it as read.

`NotificationOut`: `id`, `type`, `category`, `target_type`, `target_id`, `title`, `link`, `read_at`, `created_at` (title and link composed at read time, D14). `ConversationListItem`: `id`, `kind`, `subject`, `property_id`, `tenancy_id`, `address`, `last_message_at`, `last_sender_role`, `unread_count`, `writable`. `ConversationOut` adds `participants_summary` (for example "Tenants of this tenancy and the agency") and `can_send`. `MessageOut`: `id`, `sender` (`name`, `role_label`, `is_me`), `body`, `blanked`, `attachments` (`id`, `display_filename`, `content_type`, `size_bytes`, `scan_status`), `created_at`.

Messages (verbatim):

| Case | Status | Message |
|---|---|---|
| Conversation unknown or not visible | 404 | "conversation not found" |
| Tenancy or property not visible to the caller | 404 | "tenancy not found" / "property not found" (as existing routes) |
| Not allowed to start this kind | 403 | "You cannot start this kind of conversation" |
| Tenancy ended or cancelled, property archived | 409 | "This conversation is closed because the tenancy has ended" / "...because the property is archived" |
| Subject length | 422 | "Enter a subject of up to 120 characters" |
| Body empty or too long | 422 | "Enter a message of up to 5,000 characters" |
| Too many attachments | 422 | "You can attach up to 5 files to a message" |
| Attachment not usable (not yours, other conversation, already sent, infected, failed) | 422 | "One of the attached files cannot be used" |
| File type | 422 | "Attach a PDF, JPEG or PNG file" |
| File too large | 422 | "Each file must be 10 MB or smaller" |
| Download while scanning | 409 | "This file is still being checked. Try again in a minute." |
| Download infected or failed | 410 | "This file could not be accepted" |
| Too many messages | 429 | the existing rate-limit problem, `Retry-After` 3600 |
| Unknown preference category | 422 | "Unknown notification category" |

## 8. Frontend (existing app)

Dates as `14 Jan 2027`, times as `10:30`, Europe/London. Role labels towards tenants and landlords: "Agent" in an agency workspace, "Owner" in a self-managed one.

| Route or component | Who | Content |
|---|---|---|
| Header bell | every signed-in user with a membership | Unread count from `/notifications/summary` (refreshed on navigation and every 60 seconds while the tab is visible). Opens `/notifications` |
| `/notifications` | same | Newest first, unread in bold, "Mark all as read", each entry links to its target and marks itself read. Empty state "No notifications yet" |
| `/messages` (replaces the placeholder) | `messages.use` | Conversations, most recent first, with subject, address, last sender role, time, unread badge. Filter "Unread only". Button "New conversation" |
| "New conversation" dialog | as section 6.2 | Managing side: choose tenancy or property (search by address), then subject and message. Tenant: their tenancy is preselected. Landlord: choose one of their properties. Shows who will see it ("Visible to the tenants of this tenancy and the agency") |
| `/messages/:id` | resolver | Thread oldest to newest with "Load earlier messages", sender name and role, time, attachments (scanning state, download). Composer with "Attach files" (up to 5, progress, type and size checked client-side). Closed conversations show "This conversation is closed" and no composer. Managing side: "Delivery" link under each message opens the per-recipient lines (D11) |
| Tenancy detail, new "Messages" card | managing side | Conversations on the tenancy with unread badges; "Start conversation" |
| Property detail, new "Messages" card | managing side, landlords of the property | Property conversations; "Start conversation" |
| My tenancy, new "Messages" card | tenants (and applicants on a draft tenancy) | Their tenancy conversations; "Message the agent" (or "Message the owner") |
| `/profile`, new "Notifications" section | everyone | One switch per category ("Agreements", "Messages") labelled "Email me", note "You will always see notifications in the app.", and "Recent emails": type label, date, status label ("Sent", "Not sent: email off", "Failed", "Not sent") |
| Navigation | | "Messages" already exists for agency, landlord and tenant sidebars; it gains an unread badge. Owner sidebar gains "Messages" (icon `msg`). Tenant mobile tabs keep "Support"; "Messages" stays in the sidebar and the My tenancy card |

All forms validate client-side with the API limits and show API problem details, as existing forms do.

## 9. Notifications and email reuse

### 9.1 Shared service

`app/notifications/` takes over the pattern from `app/agreements/notifications.py`:

- `notify(ctx, recipients, type, category, target_type, target_id, **extra) -> list[PendingEmail]`: inside the action's transaction, inserts one `notifications` row per distinct recipient (the actor is never notified of their own action) and returns the email jobs.
- `deliver(ctx, sender, app_url, pending)`: after the route's commit, in a transaction of its own, for each job: skip if the recipient is erased or the target is gone (`skipped`); skip if their preference for the category is off (`suppressed`); otherwise compose and send through the existing `EmailSender` (`LoggingEmailSender` locally, `SesEmailSender` with SES). Each attempt is one `notification_log` row with `notification_id`, `channel = 'email'`, status and provider message id. Never raises; a failed send never undoes the action. Same logging rule as 4: type and status only.
- Composition is a registry of type to compose function. The agreement compose functions move unchanged; `message.received` is added.

### 9.2 Notification types in 7a

| Type | Category | Recipients | Email |
|---|---|---|---|
| `agreement.approval_needed`, `agreement.released`, `agreement.signed_received`, `agreement.correction_requested`, `agreement.completed` | `agreements` | As in 4 | As in 4 (wording unchanged) |
| `message.received` | `messages` | Every participant who can see the conversation except the sender; for the managing side, every holder of `messages.manage` in the workspace | Only when the conversation goes from read to unread for that recipient (D13) |

Message email: subject "New message about {address}"; body "You have a new message from the {role} about {address}.\n\nSubject: {conversation subject}\n\nSign in to read it: {app_url}/messages/{id}\n". The conversation subject is included because the participant wrote or received it inside the conversation; the message body never is (D12). Open question 12.8 covers whether even the subject should be left out.

Decision (recommended): every managing-side member is notified in-app, but by email only when they have previously sent a message in that conversation or created it. Why: a busy agency would otherwise email every staff member for every tenant message. Alternative: email every staff member, or a shared agency mailbox (needs a new agency setting not in the blueprint; open question 12.10).

## 10. Audit, erasure and retention

### 10.1 Audit

New actions; metadata holds ids and codes only, never subjects, bodies, file names or addresses:

| Action | Target | Metadata |
|---|---|---|
| `conversation.create` | conversation | `kind`, `property_id`, `tenancy_id` |
| `message.send` | conversation | `message_id`, `attachment_count` |
| `message.attachment_upload` | conversation | `attachment_id`, `content_type` |
| `message.attachment_download` | conversation | `attachment_id` |
| `notification_preferences.update` | user | `category`, `email_enabled` |
| `message.purge`, `notification.purge` | conversation / none | counts |

Reads of conversations and marking read are not audited (high volume, no change). Attachment downloads are, matching the blueprint's "audit logs for document access".

### 10.2 Erasure

- Messages a person sent stay while the conversation is inside its retention period (10.3): they are part of the tenancy or property record other people rely on, as signed agreements are in 4. The sender shows as "Erased person". The erase dialog adds "Messages they sent are kept until {date}, then removed." This is not a blocker.
- Erasure deletes the person's `notifications`, `conversation_reads` and `notification_preferences` rows. `notification_log` rows keep only the user id, status and type and are not changed.
- Conversation subjects the person wrote stay with the conversation, on the same basis.

Decision (recommended): keep message bodies through erasure until retention ends. Alternative: blank the erased person's bodies at once, which leaves the other side's record with gaps. Open question 12.5.

### 10.3 Retention

Added to the existing daily `purge-applications` job (no new scheduled task):

- Tenancy conversations: `PP_MESSAGE_RETENTION_YEARS` (6) after the tenancy ended, matching completed agreements; 180 days after a tenancy was cancelled, matching cancelled agreements. Property conversations: 6 years after `last_message_at` once the property is archived, or after the last message on an active property. A purge blanks every message body (`blanked_at`), blanks the subject, deletes attachment objects from S3 (the retention job's role already may delete), blanks attachment names and sets `purged_at`. Rows are kept so counts and timestamps stay.
- Unsent attachments (`message_id IS NULL`) older than 24 hours: object deleted, row marked purged.
- `notifications` and `notification_log` rows older than `PP_NOTIFICATION_RETENTION_DAYS` (365): deleted.
- Idempotent: rows already purged are skipped. Each pass audits a count.

All periods are proposals subject to legal advice, as in 4 (open question 12.5).

## 11. Error handling

- Email delivery is best effort after commit (as 4): a failure logs `failed` and the in-app entry still exists. No automatic retry in 7a; delivery status shows the failure to the recipient and to staff.
- Scanning: an attachment can be sent while `pending`; recipients see "Checking file" and cannot download until `clean`. `infected` or `failed` files show "This file could not be accepted" to everyone and are never served. The sender sees the same on their own message.
- Concurrent sends need no lock beyond the row update of `last_message_at`; the read-to-unread check for D13 reads the recipient's `last_read_at` and the previous message inside the sending transaction, so two simultaneous messages may at worst send two emails, never zero.
- A tenancy ending while a message is being written: the send re-checks the tenancy status in the transaction and returns the 409 closed message.
- Access revoked mid-session: the next request returns 404, and the client shows the existing "access changed" page.

## 12. Open questions (the blueprint does not settle these; nothing here is built)

1. In an agency-managed property, should tenants and landlords ever share one conversation (three-way), or should a landlord be able to read tenant-agency conversations on their property? Recommended: no to both for now; the agency relays. Section 6 puts communications with the agency.
2. Should applicants be able to message the agency about a listing, viewing or application before any tenancy exists? The blueprint says "property- and tenancy-linked messaging" only. Recommended: no.
3. Push provider (7b): Web Push from the browser with VAPID keys (no third-party account, works in the responsive web app; on iPhone only once the site is added to the home screen), or native push through Apple and Google services (needs an Apple developer account and the native app from sub-project 10). Recommended: Web Push in 7b, native push with the mobile app.
4. SMS provider and cost (7b): which provider (for example AWS End User Messaging SMS in the existing AWS account; UK sender ID rules and per-message prices to be confirmed against AWS documentation), who pays, which notifications may go by SMS, and whether phone numbers must be verified first. Recommended: build only the interface with a logging sender in 7b; send real SMS only after the owner decides.
5. Retention and erasure: are 6 years after the tenancy ends for tenancy conversations and attachments, 180 days after cancellation, and 12 months for notification entries and delivery logs right? Should an erased person's message bodies be blanked immediately instead (10.2)? Subject to legal advice for the launch jurisdiction.
6. Should a sender be able to edit or delete a message within a short window? Recommended: no (D5).
7. Should agreement emails be switchable off, given the blueprint says the tenant "receives a notification with a secure link"? The in-app entry and "Action needed" card always remain. Recommended: allow switching off, with the settings note.
8. Should message emails include the conversation subject (current proposal) or nothing beyond "new message about {address}"? Should they ever include the message text? Recommended: subject yes, text no.
9. Should tenancy conversations stay writable for a period after the tenancy ends (for deposit and move-out questions), or should that wait for sub-project 9? Recommended: wait for 9.
10. Should an agency be able to set a shared notification email address, or choose which staff are emailed? Not in the blueprint. Recommended: no; staff who took part are emailed (section 9.2).
11. Staff permissions: section 3 says agency staff permissions "can be divided into applications, agreements, finance, inspections, complaints and reporting", and communications is not in that list. Recommended: all agency staff hold `messages.manage` until granular staff permissions are built (sub-project 10).
12. Users with memberships in several workspaces: should the bell show notifications from every workspace, or only the current one (this spec)? Recommended: current workspace only, as every other list does.
13. Rent reminders, inspection notices and issue updates (section 12): confirm they are added as notification types by sub-projects 6 and 8 on this service, with their own categories, rather than in 7.
14. Are 5 attachments per message, 10 MB each, PDF, JPEG and PNG the right limits? Are 5,000 characters per message and 60 messages per hour right?
15. Quiet hours, daily digests and reminder emails for unread messages are not in the blueprint and are not built. Confirm.

## 13. Testing

Test first for every rule, with the existing gates (backend coverage at least 85%, ruff, format, mypy, pip-audit; frontend test, lint, typecheck, build; OpenAPI drift).

- Database: row-level security on every new agency-owned table (no scope gives zero rows; another agency gives zero rows; insert with another agency's id refused); composite foreign keys refuse cross-agency property, tenancy and conversation ids; every check constraint; `messages_guard` refuses edits other than blanking; attachment guard (scan final, `message_id` set once, name only blanked at purge); no `DELETE` grant on `messages` and `conversations`; `notification_log` new columns and statuses; permissions 31 and 32 and role grants; upgrade and downgrade as the non-superuser owner.
- Access: resolver matrix (managing side, landlord of the property, landlord of another property, tenant on the tenancy, tenant on another tenancy, applicant on a draft tenancy, co-owner in a self-managed workspace, other agency); landlords never see tenancy conversations and tenants never see property conversations; access revocation (tenant removed from tenancy, landlord removed from property, staff membership ended) gives 404 on the next request; isolation matrix and route coverage for cookie and bearer.
- Conversations: create both kinds by each allowed role and refuse the others; closed on ended and cancelled tenancies and archived properties; subject, body and attachment validation; rate limit counts only successes.
- Attachments: presign and confirm; content sniffing refuses spoofed types; oversize refused; EICAR marked infected by the fake scanner and never downloadable; pending refused with 409; attachments from another conversation or another user refused; download issues a 5-minute link and audits.
- Notifications: an entry per recipient, none for the actor; read-to-unread email rule (first message emails, second while unread does not, after reading the next one emails again); preferences off gives `suppressed` and no send; erased recipient gives `skipped`; sender failure gives `failed` and the action is kept; agreement notices now create entries and respect the `agreements` preference with unchanged wording; unread counts and mark read, mark all read; marking a conversation read clears its message notifications.
- Delivery status: own deliveries list shows only the caller's rows; per-message deliveries visible to the managing side only, with role labels and no addresses.
- Audit: metadata never contains subjects, bodies, file names or addresses (assert on the rows).
- Erasure and retention: erasure removes notifications, reads and preferences, keeps message bodies inside retention and shows "Erased person"; purge blanks bodies, subjects and attachment names, deletes objects, deletes old notifications and log rows, cleans unsent attachments after 24 hours; idempotent rerun.
- Frontend (MSW): bell count and notifications page; messages list, unread filter, new conversation dialog per role; thread with load earlier, composer, attachment progress and scanning states, closed state; delivery lines for the managing side only; tenancy, property and My tenancy cards; notification settings and recent emails; navigation badges.
- End to end (operator's live run, documented in the runbook): as a tenant, message the agent with a PDF attached; as the agent, see the unread badge and the email in the log sender output, reply; as the tenant, see the reply and the delivery status; switch message emails off and confirm the next message is logged as `suppressed`.

## 14. Delivery order (one plan, nine tasks)

1. Migration 0016 (tables, row-level security, guards, grants, `notification_log` changes, permissions and role grants), models, resolver registration; database tests.
2. Shared notification service: `notify`, `deliver`, preference check, compose registry; move the agreement notices onto it; notification centre and preferences API, own delivery status.
3. Conversations backend: resolver, list, create, read, messages page, send, mark read, closed rules, rate limit, audit; isolation matrix and route coverage.
4. Attachments backend: presign, confirm with sniffing and scan, download, linking on send, staging clean-up.
5. Message notifications: `message.received` entries, email throttle, staff email rule, per-message delivery summary.
6. Erasure and retention: erasure changes, purge of conversations, attachments, notifications and logs; regenerate the OpenAPI schema.
7. App frontend: header bell, `/notifications`, notification settings on `/profile`.
8. App frontend: `/messages` list, `/messages/:id` thread, composer with attachments, new conversation dialog, delivery lines.
9. App frontend: tenancy, property and My tenancy cards, navigation badges and the owner nav item; runbook entry for the end-to-end run; final verification.

## 15. 7b outline (for the next spec, not designed here)

- Activity timelines: a read-only, per-audience timeline on property and tenancy pages, and "Recent activity" on the landlord dashboard (section 4), built from existing domain events (agreement events, tenancy, listing, viewing and message events) and those added by 6 and 8. Needs a decision on which events each audience sees.
- Push: a `PushSender` interface with a logging implementation and, once open question 12.3 is decided, a real implementation; push subscriptions table; preferences gain a push switch per category; `notification_log.channel` widened.
- SMS: an `SmsSender` interface with a logging implementation only, until open question 12.4 is decided; phone verification if required; preferences gain an SMS switch for the categories the owner approves.
