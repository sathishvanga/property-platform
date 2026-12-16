# Viewings (sub-project 5b) - design

Status: drafted by the assistant on 2026-12-16 under the owner's standing instruction to proceed with recommended options, pending owner review. Every choice the owner has not already made is marked "Decision (recommended)" with the reason and the alternative, so each can be reversed in review.

Builds on: `2026-12-11-foundation-design.md`, `2026-12-12-properties-tenancies-design.md`, `2026-12-13-self-managing-landlords-design.md` (as superseded by its plan overview), `2026-12-15-landlord-own-properties-design.md` and `2026-12-16-public-marketplace-design.md` (5a). All their rules apply unless this spec changes them explicitly.

## 1. Purpose

A signed-in prospective tenant can ask to view a listed property. The agency, or the owner of a self-managed workspace, offers a time, moves it or cancels it, and afterwards records whether the person attended. The viewing date and outcome then appear on that person's application.

Blueprint basis (`property_management_platform_updated_agreement_workflow.pdf`, version 2.0):

- Section 1, lifecycle step 2: "A prospective tenant requests a viewing and submits an application."
- Section 2, included capabilities: "Property listings, viewing requests and tenant applications."
- Section 7, listing workflow steps 4 and 5: "Prospective tenants browse and request a viewing." and "The agency coordinates viewing arrangements and records attendance or outcome."
- Section 7, application record: "Viewing date and outcome."
- Section 14, core entities: Application holds "Applicant, viewing, checks, decision and timestamps."
- Section 16, phase 2: "Search, viewing requests, applications and decisions."
- Roadmap (`2026-12-13-product-roadmap-design.md`) section 5: "The application record has no viewing - Viewing date and outcome added to the application."

Approved exceptions relied on here: the owner workspace for self-managing landlords (the owner coordinates viewings in their own workspace, as the agency does) and public browsing (the public site gains a link into the request flow). No other feature beyond the blueprint is added.

## 2. Decisions

The owner has made no viewing-specific decisions yet. The assistant took the following, each recommended:

| # | Decision (recommended) | Why | Alternative |
|---|---|---|---|
| D1 | Only a signed-in user can request a viewing, from a published listing that is accepting applications. | Matches 5a ("sign-in only to apply and to request a viewing") and the blueprint ("prospective tenants ... request a viewing"). The agency needs a known person to contact and an audit actor. The same listing gate as applying keeps one rule for applicants. | Anonymous requests with an email address: needs anti-abuse and an email channel the platform does not have yet. |
| D2 | The request carries one to three preferred times (a date plus morning, afternoon or evening), an optional phone number and an optional message. | Enough for the agency to offer a time without a calendar product; structured times hold no personal data. | A free-text availability box (more personal data to erase), or bookable slots published by the agency (a calendar feature the blueprint does not ask for). |
| D3 | The agency books a single time (status `scheduled`). The applicant sees it and can confirm they will attend or cancel. Moving the time is the same booking action again, which clears the confirmation. | Covers "coordinates viewing arrangements" with the fewest states. Confirmation tells the agency the person has seen the time, which matters while there are no notifications (D9). | Agency proposes several slots and the applicant picks one: more states and screens for little gain at this stage. |
| D4 | Attendance is the outcome: `attended` or `no_show`, recorded by the agency once the start time has passed, with an optional internal note. The agency can correct it later. | The blueprint says "records attendance or outcome" and the application shows "viewing date and outcome". Interest is shown by whether the person applies. | A wider outcome list (interested, not interested, offer made): invents a pipeline the blueprint does not describe. |
| D5 | A viewing is optional. Applying does not require one, and a viewing does not start an application. | The blueprint orders the steps but never makes a viewing a precondition; many lets happen without one. | Require an attended viewing before applying: blocks remote applicants and is not in the blueprint. |
| D6 | The application shows the viewing derived at read time: the latest non-cancelled viewing by the application's lead applicant for the same listing. No foreign key is added to `applications`. | No second place to keep in step, works whether the person applied before or after the viewing, and needs no change to the apply flow. | An `applications.viewing_id` column set at apply time and on later booking: two writes to keep consistent. |
| D7 | Who coordinates: agency admins and staff in an agency workspace, and the owner in a self-managed workspace (`viewings.manage`). Landlords in an agency see the viewings of their own properties read-only. | Section 7 says "the agency coordinates". The self-managed owner is the agency of their workspace (approved exception). | Give landlords in an agency `viewings.manage_own` to match `listings.manage_own`: reasonable, but goes past the blueprint wording, so left as open question 13.1. |
| D8 | The full property address is shown to the applicant only while their viewing is booked (`scheduled`). Before and after, they see the listing's area label, as they do for applications. | They need the address to attend; otherwise the existing privacy rule (applicants see the area label) holds. | Show the address from the request onwards: exposes addresses to anyone who asks. |
| D9 | No new notifications. The applicant sees requests and bookings on a "My viewings" page; the agency sees requests in a "Viewings" list with a count of requests awaiting a time. | The platform has no notification channel yet (emails arrive with Agreements, sub-project 4, for agreement steps only; messaging and notifications are sub-project 7). The blueprint does not list viewing notifications among the ones it requires (section 12). | Pull a basic viewing email forward from sub-project 7: open question 13.2. |
| D10 | The optional phone number is saved to the person's account (`users.phone`), which person erasure already blanks. | Reuses an existing field and its erasure path; the agency sees one number for the person. | A `contact_phone` column on each viewing: a second copy of the same personal data to erase and purge. |
| D11 | Closing a listing cancels its open viewings (requested or booked) in the same transaction, reason `listing_closed`. An operator take-down does not. | Closing means the property is no longer offered (often a tenancy was activated), so the open viewings are moot. A take-down is the platform's action and must not touch agency records (5a section 7.5); the agency can cancel them. | Leave open viewings untouched on close: the agency would have to cancel each by hand and applicants would see stale bookings. |
| D12 | An open viewing blocks person erasure, as an open application already does. Ended viewings are blanked by erasure and by the existing daily retention job. | Same pattern as applications; no new kind of refusal for staff to learn. | Erasure cancels open viewings itself: a second side effect inside erasure for a rare case. |

## 3. Scope

In scope:

1. Table `viewings` (migration 0014) with row-level security, permissions `viewings.view`, `viewings.manage`, `viewings.request`.
2. API: request a viewing from a listing slug, list and read viewings, book or move a time, confirm, cancel, record the outcome.
3. Listing close cancels open viewings (D11).
4. Viewing date and outcome on the application detail (D6).
5. Erasure blocker and blanking, retention purge of ended viewings, applicant membership kept while a viewing is open.
6. App frontend: request card on the `/apply/{slug}` page, "My viewings" for applicants, "Viewings" list and detail for agencies and owners, viewings card on property detail (read-only for landlords), viewing row on application detail.
7. Public site: a "Request a viewing" link on the listing page next to "Apply for this home".

Out of scope (later or never): email, push or SMS notifications and reminders (sub-project 7); calendar invites and calendar sync; bookable availability slots; group or open-house viewings; virtual viewings; staff booking a viewing for someone who has not requested one (open question 13.3); landlords in an agency managing viewings (open question 13.1); messaging between applicant and agency (sub-project 7); assigning a staff member to a viewing.

## 4. Flows

### 4.1 Requesting a viewing (applicant)

1. From the public listing page `/property/{slug}` the person follows "Request a viewing" to the app page `/apply/{slug}#viewing`. That page already shows the listing summary and the application form; it gains a "Request a viewing" card above the form.
2. If not signed in, the card shows "Sign in or create an account to request a viewing. You'll come straight back here afterwards." and the button "Sign in to request a viewing", which uses the existing login redirect with `return_to=/apply/{slug}` (no change to the allowed return paths).
3. Signed in, the form asks for: your full name (prefilled from the account), one to three preferred times (date and part of day), phone number (optional) and a message (optional).
4. `POST /api/v1/viewings/request/{slug}` (section 7). In one transaction: resolve the listing's agency with `published_listing_agency` (which already excludes closed and taken-down listings); set the database scope; require `accepting_applications`; refuse if the user already has an open viewing for the listing; refuse if staff removed the user's membership in that agency (same rule and denial audit as apply); grant the `applicant` membership if the user has none there (as apply does); set the user's name and, when given, phone; insert the viewing with status `requested`; audit `viewing.request`.
5. The card is replaced by "Viewing requested. The agent or landlord will offer a time, which will appear under My viewings." The person can still apply on the same page.

### 4.2 Booking and moving a time (agency or owner)

1. The "Viewings" list shows requests awaiting a time first (oldest first), then booked viewings by start time.
2. On a viewing, "Offer a time" opens a dialog: date, start time (Europe/London), length (15, 30, 45 or 60 minutes, default 30) and arrival instructions (optional, for example "Ring flat 2, the agent will meet you outside").
3. `POST /api/v1/viewings/{id}/schedule` from `requested` sets status `scheduled` and audits `viewing.schedule`. From `scheduled` it moves the time, clears the applicant's confirmation and audits `viewing.reschedule`. The start must be in the future and no more than 90 days ahead.
4. The applicant sees the booked time, the full address (D8), the arrival instructions and "Confirm I can attend". `POST /api/v1/viewings/{id}/confirm` sets `applicant_confirmed_at` and audits `viewing.confirm`.

### 4.3 Cancelling

- The applicant can cancel a requested or booked viewing (reason `applicant_cancelled`).
- The agency can cancel a requested or booked viewing with a reason: `no_longer_available`, `no_suitable_time` or `other`, and an optional internal note.
- Closing the listing cancels every open viewing on it with reason `listing_closed` (D11), audited once per viewing with the closing user as actor.
- Cancelled is final. A person who still wants to view requests again (the one-open-viewing rule then allows it).

### 4.4 Recording the outcome

Once the start time has passed, the agency records `attended` or `no_show` with an optional internal note (`POST /api/v1/viewings/{id}/outcome`). The viewing leaves the open set. The outcome can be changed later by the same route (audited again); it can never return to `scheduled`. A booked viewing whose time has passed without an outcome shows "Outcome needed" to the agency.

### 4.5 On the application

`GET /api/v1/applications/{id}` gains a `viewing` object (D6): `starts_at`, `status` and, for the full view only, `outcome_note`. The detail shows "Viewing: 14 Jan 2027, 10:30 - Attended", "Viewing: 14 Jan 2027, 10:30 - Booked", "Viewing: requested" or "No viewing". Applicants see their own viewing on their application without the internal note.

## 5. Data model (migration `0014_viewings`)

### 5.1 `viewings`

Agency-owned, following the Foundation rules: `agency_id`, row-level security enabled and forced with `USING` and `WITH CHECK` on `app.agency_id` (same policy shape as the lettings tables in 0006), composite foreign keys that include `agency_id`, timestamps `timestamptz`.

| Column | Type and rule |
|---|---|
| `id` | uuid primary key, `gen_random_uuid()` |
| `agency_id` | uuid not null, references `agencies` |
| `listing_id`, `property_id` | uuid not null; composite foreign key (`agency_id`, `listing_id`, `property_id`) to `listings` (as `applications` does) |
| `requester_user_id` | uuid not null, references `users` |
| `status` | text not null default `requested`, `CHECK (status IN ('requested', 'scheduled', 'attended', 'no_show', 'cancelled'))` |
| `preferred_times` | jsonb not null: an array of one to three `{"date": "YYYY-MM-DD", "part": "morning" or "afternoon" or "evening"}` (shape checked in the service; a database check holds the array length 1 to 3) |
| `message` | text, nullable, at most 1,000 characters (applicant's message; personal, blanked by erasure and purge) |
| `starts_at` | timestamptz, nullable |
| `duration_minutes` | smallint, nullable, `CHECK (duration_minutes IN (15, 30, 45, 60))` |
| `arrival_instructions` | text, nullable, at most 500 characters |
| `scheduled_by`, `scheduled_at` | uuid references `users`, timestamptz; set on every booking or move |
| `applicant_confirmed_at` | timestamptz, nullable; cleared on every move |
| `outcome_by`, `outcome_at` | uuid references `users`, timestamptz |
| `staff_note` | text, nullable, at most 1,000 characters (internal; blanked by erasure and purge) |
| `cancelled_by`, `cancelled_at` | uuid references `users` (null for none), timestamptz |
| `cancel_reason` | text, `CHECK (cancel_reason IN ('applicant_cancelled', 'no_longer_available', 'no_suitable_time', 'listing_closed', 'other'))` |
| `erased_at` | timestamptz, nullable |
| `created_at`, `updated_at` | timestamptz not null default `now()` |

Constraints:

- `viewings_booked_fields`: when status is `scheduled`, `attended` or `no_show`, `starts_at`, `duration_minutes`, `scheduled_by` and `scheduled_at` are not null.
- `viewings_outcome_fields`: `(status IN ('attended', 'no_show')) = (outcome_at IS NOT NULL)`, and `outcome_by` is not null whenever `outcome_at` is.
- `viewings_cancel_fields`: `(status = 'cancelled') = (cancelled_at IS NOT NULL)` and `(cancelled_at IS NULL) = (cancel_reason IS NULL)`.
- `viewings_confirm_fields`: `applicant_confirmed_at IS NULL OR status <> 'requested'`.
- `viewings_preferred_count`: `jsonb_array_length(preferred_times) BETWEEN 1 AND 3`.
- Text length checks for `message`, `arrival_instructions`, `staff_note`.

Indexes:

- `viewings_one_open`: unique on (`listing_id`, `requester_user_id`) where `status IN ('requested', 'scheduled')`.
- `viewings_agency_status_idx` on (`agency_id`, `status`, `starts_at`).
- `viewings_listing_idx` on (`agency_id`, `listing_id`).
- `viewings_requester_idx` on (`requester_user_id`, `listing_id`).

Grants: `SELECT, INSERT, UPDATE` to `app_user` (no `DELETE`: rows are kept and blanked, as applications are).

### 5.2 Permissions and roles (same migration)

| Id | Permission | Description | Granted to |
|---|---|---|---|
| 24 | `viewings.view` | View viewings | `agency_admin`, `agency_staff`, `owner_landlord`, `landlord` (own properties), `applicant` (own) |
| 25 | `viewings.manage` | Book, move, cancel and record the outcome of viewings | `agency_admin`, `agency_staff`, `owner_landlord` |
| 26 | `viewings.request` | Request and cancel own viewings | `applicant` |

`owner_landlord` is granted explicitly (migration 0011 copied the agency admin permissions once; it does not follow later additions). The downgrade deletes the role grants, the permissions, the table and its policy. The migration passes the existing non-superuser migration test, upgrade and downgrade.

### 5.3 Settings

`PP_VIEWING_REQUEST_RATE_PER_HOUR` (default 5): successful viewing requests per user per hour, counted in Redis after commit like `apply_rate_per_hour`. The route also uses the existing per-IP limit (`rate_limit_auth_per_minute`, as apply does).

## 6. Access

### 6.1 Per-record access

New resolver `ViewingResolver`, registered as kind `viewing`:

- `viewings.manage`: every viewing in the agency (row-level security still applies).
- Otherwise: viewings the caller requested (`requester_user_id`), plus viewings of properties the caller is a landlord of (`property_landlords`).

Unknown ids and ids the caller cannot see both return 404. List routes filter through `visible_ids`; detail and action routes call `require_resource`.

### 6.2 Who may do what

| Action | Rule |
|---|---|
| Request | Signed in (`require_user`, a user-only session works, as for apply). The `viewings.request` permission is granted with the applicant membership the request creates |
| List, read | `viewings.view` and the resolver |
| Book, move, cancel with an agency reason, record outcome | `viewings.manage` |
| Confirm | `viewings.request` and the caller is the requester |
| Cancel as applicant | `viewings.request` and the caller is the requester |

A refused action returns 403 with an audit row (`outcome=denied`), as existing routes do. Every new route joins the isolation matrix (cookie and bearer, each role, other agency) and the route coverage test.

### 6.3 What each audience sees

| Field | Agency and owner | Landlord of the property | Requester |
|---|---|---|---|
| Requester name and email, phone | Yes | Name only | Own |
| Preferred times, message | Yes | Yes | Own |
| Property address | Yes | Yes | Only while `scheduled` (D8); otherwise the area label |
| Booked time, length, arrival instructions, confirmation | Yes | Yes | Yes |
| Outcome | Yes | Yes | Yes |
| Staff note, cancel note | Yes | Yes | Never |
| Cancel reason | Yes | Yes | As a label (section 8) |

Erased people show as "Erased person", as elsewhere.

## 7. API

All routes under `/api/v1`, Foundation conventions (problem JSON, CSRF on cookie writes, cursor pagination with `Page[T]`, `X-Membership-Id` for bearer). Action routes use a conditional update on the expected status; a lost race returns 409.

| Method | Path | Body | Access | Success |
|---|---|---|---|---|
| POST | `/viewings/request/{slug}` | `full_name`, `preferred_times` (1 to 3 of `date`, `part`), `phone` (optional), `message` (optional) | `require_user`, rate limited | 201 `ViewingOut` |
| GET | `/viewings?listing_id=&property_id=&status=&outcome_needed=&cursor=&limit=` | | `viewings.view` + resolver | `Page[ViewingListItem]` |
| GET | `/viewings/summary` | | `viewings.manage` | `{"awaiting_time": n, "outcome_needed": n}` |
| GET | `/viewings/{id}` | | `viewings.view` + resolver | `ViewingOut` |
| POST | `/viewings/{id}/schedule` | `starts_at` (ISO 8601 with offset), `duration_minutes`, `arrival_instructions` (optional) | `viewings.manage` | `ViewingOut` |
| POST | `/viewings/{id}/confirm` | | `viewings.request` + requester | `ViewingOut` |
| POST | `/viewings/{id}/cancel` | `reason`, `note` (optional; staff only) | requester (`applicant_cancelled` only) or `viewings.manage` (other reasons, not `listing_closed`) | `ViewingOut` |
| POST | `/viewings/{id}/outcome` | `outcome` (`attended` or `no_show`), `note` (optional) | `viewings.manage` | `ViewingOut` |

`ViewingOut`: `id`, `listing_id`, `property_id`, `headline`, `address` (per 6.3), `status`, `requester` (`name`, `email`, `phone`, each null when not visible), `preferred_times`, `message`, `starts_at`, `duration_minutes`, `arrival_instructions`, `applicant_confirmed_at`, `outcome_at`, `staff_note` (null for requesters), `cancel_reason`, `cancelled_at`, `created_at`, and flags `can_schedule`, `can_confirm`, `can_cancel`, `can_record_outcome`. `ViewingListItem`: `id`, `listing_id`, `property_id`, `headline`, `address`, `requester_name`, `status`, `starts_at`, `applicant_confirmed`, `outcome_needed`, `created_at`.

`ApplicationOut` gains `viewing`: `{starts_at, status, note}` or null (D6; `note` is the staff note, null for applicants).

Messages (verbatim):

| Case | Status | Message |
|---|---|---|
| Unknown, closed or taken-down listing | 404 | "listing not found" (as apply) |
| Listing not accepting applications | 409 | "This listing is not accepting viewing requests" |
| Already an open viewing for this listing | 409 | "You already have a viewing request for this listing" |
| Membership removed by staff | 403 | "You cannot request a viewing with this agency" |
| Too many requests | 429 | the existing rate-limit problem, `Retry-After` 3600 |
| Preferred times count | 422 | "Choose between one and three preferred times" |
| Preferred date out of range | 422 | "Preferred dates must be from today and within the next 60 days" |
| Duplicate preferred time | 422 | "Each preferred time must be different" |
| Phone format | 422 | "Enter a phone number using digits, spaces and an optional + at the start" (7 to 20 characters) |
| Booking in the past | 422 | "The viewing time must be in the future" |
| Booking too far ahead | 422 | "The viewing must be within the next 90 days" |
| Booking a cancelled or finished viewing | 409 | "This viewing can no longer be booked" |
| Confirming when not booked | 409 | "Only a booked viewing can be confirmed" |
| Cancelling when finished or cancelled | 409 | "This viewing is already finished or cancelled" |
| Applicant using an agency reason, or anyone using `listing_closed` | 422 | "That cancellation reason is not available" |
| Outcome before the start time | 409 | "You can record the outcome once the viewing time has passed" |
| Outcome on a requested or cancelled viewing | 409 | "Only a booked viewing can have an outcome recorded" |

## 8. Frontend (existing app)

Copy uses "agent or landlord" towards applicants, since the advertiser may be either. Dates as `14 Jan 2027`, times as `10:30`, all in Europe/London.

Status labels:

| Status | Applicant sees | Agency, owner and landlord see |
|---|---|---|
| `requested` | Requested | Awaiting a time |
| `scheduled` | Booked (with "Confirmed" or "Please confirm") | Booked (with "Confirmed" or "Not confirmed yet"); "Outcome needed" once the time has passed |
| `attended` | Viewed | Attended |
| `no_show` | Missed | No-show |
| `cancelled` | Cancelled | Cancelled |

Cancel reason labels shown to the applicant: `applicant_cancelled` "You cancelled this viewing"; `no_longer_available` "The property is no longer available"; `no_suitable_time` "No suitable time could be found"; `listing_closed` "The listing has closed"; `other` "The agent or landlord cancelled this viewing".

| Route or component | Who | Content |
|---|---|---|
| `/apply/:slug`, new "Request a viewing" card (anchor `viewing`) | public, signed in | Section 4.1. Fields: Your full name; Preferred times (one row each, "Add another time" up to three, date and part of day); Phone number (optional, "Saved to your account"); Message (optional). Button "Request viewing". Success text as in 4.1. Hidden when the listing is not accepting applications. Header fallback text becomes "View or apply for a property" |
| `/my-viewings` | applicant | List of own viewings in the active membership: headline, status label, booked time and length, address while booked, arrival instructions, cancel reason label. Buttons "Confirm I can attend" (booked, not confirmed) and "Cancel viewing" (open) with a confirmation dialog "Cancel this viewing?". Toasts "Viewing confirmed", "Viewing cancelled" |
| Applicant navigation | applicant | Adds "My viewings" (icon `clip`) after "My applications" in the sidebar and mobile tabs |
| `/viewings` | `viewings.manage` | Sidebar item "Viewings" for agency and owner, with a count badge from `/viewings/summary` (awaiting a time plus outcome needed). Status filter (Awaiting a time, Booked, Outcome needed, Attended, No-show, Cancelled) and "Load more" paging |
| `/viewings/:id` | `viewings.view` | Requester, preferred times, message, booking, outcome, notes. Agency and owner: "Offer a time" or "Move viewing" dialog (toast "Viewing booked" or "Viewing moved"), "Cancel viewing" dialog with reason and note (toast "Viewing cancelled"), "Record outcome" dialog once the time has passed (Attended or No-show, note; toast "Outcome saved"). Landlords: read only |
| Property detail, new "Viewings" card | agency, owner, landlord | Open and recent viewings for the property's current listing, linking to `/viewings/:id` |
| Application detail, "Viewing" row | anyone who can see the application | Section 4.5 |

All forms validate client-side with the same limits as the API and show API problem details, as existing forms do.

## 9. Public site

`/property/{slug}` (`public-site/src/views/listing.ts`): when the listing is accepting applications, a second link "Request a viewing" sits next to "Apply for this home", pointing to `{app origin}/apply/{slug}#viewing` (built the same way as the apply link). When not accepting applications, the existing notice stays and neither link shows. No new public API route, no cookies, no scripts. Rendering test updated.

## 10. Audit, erasure and retention

### 10.1 Audit

New actions, target type `viewing`, target id the viewing id. Metadata holds ids and codes only, never names, phone numbers, messages, notes, instructions or times:

| Action | Metadata |
|---|---|
| `viewing.request` | `listing_id` |
| `viewing.schedule`, `viewing.reschedule` | none |
| `viewing.confirm` | none |
| `viewing.cancel` | `reason` (code) |
| `viewing.outcome` | `outcome` (code) |
| `viewing.purge` | none |

Denials are audited as in the Foundation; a refused request from a person removed by staff writes `viewing.request` with `outcome=denied`, target the listing, `reason=membership_removed` (as apply does).

### 10.2 Erasure

- New blocker code `open_viewing`: the person has a `requested` or `scheduled` viewing in the agency. The erasure dialog shows "They have an open viewing. Cancel it first."
- Erasing a person blanks `message` and `staff_note` on every viewing they requested in the agency and sets `erased_at` (alongside the existing application blanking). `users.phone` is already blanked by erasure. The viewing rows keep status, times and outcome so applications still show "viewing date and outcome" without personal data.

### 10.3 Retention

- The existing daily `purge-applications` job also blanks `message` and `staff_note` and sets `erased_at` on viewings that ended (`attended`, `no_show` or `cancelled`) more than `PP_APPLICATION_RETENTION_DAYS` ago, measured from `outcome_at` or `cancelled_at`, and audits `viewing.purge`. Idempotent: rows with `erased_at` set are skipped.
- The rule that removes an `applicant` membership with no remaining unerased application is widened: the membership also stays while the person has a viewing in the agency with `erased_at` null. The lock-then-update statement in `_remove_applicant_unless_live` gains that `NOT EXISTS` clause, and the purge runs the removal for viewing requesters too, so a person who only ever requested a viewing loses the applicant membership once that viewing is purged.
- No new scheduled task and no new infrastructure.

## 11. Testing

Test first for every rule, with the existing gates (backend coverage at least 85%, ruff, format, mypy, pip-audit; frontend test, lint, typecheck, build; public site tests; OpenAPI drift).

- Database: row-level security on `viewings` (no scope gives zero rows; another agency gives zero rows; insert with another agency's id refused); composite foreign key refuses a cross-agency listing; every check constraint; one open viewing per listing and person; migration upgrade and downgrade as the non-superuser owner; permissions and role grants as in 5.2.
- Request: success creates the applicant membership and audit row; user-only session works; closed, taken-down and not-accepting listings refused; duplicate open request 409, and allowed again after cancel; removed-by-staff 403 with denial audit; preferred-time validation; per-user rate limit counts only successes; name and phone saved to the account.
- Actions: book, move (clears confirmation, audits reschedule), confirm, both cancel paths and their reason rules, outcome before and after start time, outcome correction; conditional-update race (two concurrent bookings or outcome versus cancel, exactly one wins).
- Access: resolver matrix (agency, owner, landlord of the property, landlord of another property, requester, another applicant, tenant); landlord cannot act; requester never sees staff notes; address visible to the requester only while booked; isolation matrix and route coverage updated for cookie and bearer.
- Listing close cancels open viewings with `listing_closed`; operator take-down does not; tenancy activation (which closes the listing) cancels them.
- Application detail shows the derived viewing: none, requested only, booked, attended; cancelled viewings ignored; latest wins; applicant view has no note.
- Erasure: `open_viewing` blocker; blanking of the listed fields. Retention: blanking only after the period and only for ended viewings; membership kept while a viewing is open or unpurged, removed after; idempotent rerun.
- Audit: metadata never contains names, phone, message, notes or times (assert on the rows).
- Frontend (MSW): request card signed out and signed in, validation, success; My viewings states and actions; agency list filters and badge; detail dialogs and permission-based visibility; landlord read-only; property card; application viewing row.
- Public site: the listing page shows both links when accepting applications and neither otherwise.
- End to end (operator's live run, documented in the runbook): find a listing on `/to-rent`, request a viewing after signing up, book it as the agency, confirm it as the applicant, record attended after the time (using a short booking), apply, and see the viewing on the application.

## 12. Delivery order (one plan, six tasks)

1. Migration 0014 (table, row-level security, grants, permissions and role grants), model, resolver registration; database tests.
2. Backend viewings module: request, list, summary, detail, schedule, confirm, cancel, outcome, rate limit, audit; listing close cascade; isolation matrix and route coverage.
3. Backend integration: application `viewing` field, erasure blocker and blanking, retention purge and membership rule; regenerate the OpenAPI schema for the app and the public site.
4. App frontend for applicants: request card on `/apply/:slug`, My viewings, navigation.
5. App frontend for agencies, owners and landlords: Viewings list with badge, detail with dialogs, property card, application viewing row.
6. Public site link, runbook entry for the end-to-end run, final verification.

## 13. Open questions (do not block the plan)

1. Should landlords in an agency coordinate viewings for listings they run themselves (a `viewings.manage_own` permission, matching `listings.manage_own`)? Recommended for now: no, read-only, because the blueprint says the agency coordinates.
2. Should a basic "your viewing is booked" email be pulled forward from sub-project 7, using the email sending added in sub-project 4? Recommended for now: no; revisit when sub-project 7 is planned.
3. Should staff be able to book a viewing for someone who has not requested one through the platform (for example a phone enquiry)? That needs a person record for someone with no account, so it is left out.
4. Are 60 days for preferred dates, 90 days for bookings and lengths of 15 to 60 minutes the right limits?
5. Should viewings that ended be shown to the landlord with the requester's name after the listing closes, or only counts? This spec keeps the same visibility as applications.
