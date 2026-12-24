# Activity timelines (sub-project 7b, part 1) - design

Status: written by the implementer on 2026-12-22 without owner review (the owner asked for speed and will not answer questions). Every open choice is a decision in section 2, with why and what it costs if wrong. Treat the decisions as binding until the owner changes one.

Builds on the messages and notifications spec (`2026-12-17-messages-notifications-design.md`, section 2 split, D16, open questions 12.3 and 12.4, section 15 outline) and on every module that records history: tenancies, agreements, issues, inspections, rent and deposits, renewals and move-out. Their rules apply unless this spec changes them.

## 1. Purpose and scope

People want to see "what happened lately" without opening each record. 7b part 1 adds a read-only activity feed:

- a **property timeline** card on the property page (managing side and the property's landlords);
- a **tenancy timeline** card on the tenancy page and on the tenant's My tenancy page;
- **Recent activity** on Home for the managing side, owners and landlords (latest five, with a link to the Activity page);
- the **Activity page** (`/activity`, already in the menu as "Coming soon") with filters by type and by date range and "Load more".

Out of scope, recorded here so nobody waits for them:

- **Push notifications** (open question 12.3) and the **SMS channel** (open question 12.4). Both need a provider or delivery decision from the owner. D16 of 7a already shaped the notification tables for them; nothing in this part touches notifications. They stay in 7b as a later part, to be specified once 12.3 and 12.4 are decided.
- Activity from messages, complaints, viewings, applications and listings (D5).
- Writing new events, editing or hiding events, exports of the feed.

## 2. Decisions

| # | Decision | Why | Cost if wrong |
|---|---|---|---|
| D1 | **A read model, not a new table.** One service (`app/activity/`) builds the feed with a single SQL `UNION ALL` over the rows modules already keep (section 3), ordered newest first with a `(occurred_at, id)` cursor. Scope, date and cursor conditions are applied inside each source, and each source is ordered `occurred_at DESC, id DESC` and limited to one page plus one before the merge, so a request reads about one page per source (review ruling, 2026-12-23). No migration, no new write path, no copied data. | Nothing to keep in step, no backfill, every existing row shows up on day one, and the row-level security of each source table applies unchanged. | Each source still scans its own rows for the caller (no index on the computed times): slow only for very large workspaces. Mitigation if needed: an `activity_events` table filled by the services (migration 0024, forced RLS, no UPDATE or DELETE grants). Medium. |
| D2 | **Visibility is the source record's.** Each source is filtered with the same resolver rule as its own page (`TenancyResolver`, `IssueResolver`, `InspectionResolver` with its tenant level, `AgreementResolver`) and only when the caller holds that module's view permission (`tenancies.view`, `rent.view`, `move_out.view`, `issues.view`, `inspections.view`, `agreements.view`). Workspace isolation is the existing row-level security. | One rule per record type, already tested by each module; a removed tenant or landlord loses the feed at once because the resolvers read live links. | A per-audience event list that differs from the record pages would need its own matrix: small to add per source. |
| D3 | **No new permission key.** Any signed-in member may call the feed; what they get is decided by D2. Signed out is 401. | Every role already holds the view permissions it needs; a new key would add nothing a role could be refused. | If the owner wants to hide the feed from a role: add key 50 `activity.view` (one migration, small). |
| D4 | **Only facts, never content.** The feed never includes forwarding addresses, notes, meter readings, keys notes, message text, issue titles or descriptions, comment bodies, complaint anything, reversal reasons, withdrawal reasons, applicant details or people's names. Records are named by their reference (`ISS-00012`, `INS-00003`), amounts and UK dates. The property is shown by its first address line, which every viewer of that record already sees. | The safest way to keep the feed inside "what the viewer can already see" is to show less than every page does. | A richer feed (for example issue titles for the managing side) is a per-kind change: small. |
| D5 | **Sources in this part:** tenancy lifecycle (draft created, activated, cancelled, ended, archived), rent payments recorded and reversed, deposit recorded, notices recorded and withdrawn, move-out details recorded, issues reported and status changes, inspection requested, booked, moved, cancelled, missed, report published, report shared, and the agreement steps every viewer sees (draft uploaded, sent for signing, completed, cancelled), plus a signed copy coming in (D20). **Not included:** rent charges and opening balances (one per period, noise), messages (private, have their own unread counts), complaints (content and the complainant are sensitive and a landlord may not see them), viewings and applications (applicant details), listings, issue comments, priority and handler changes (names), the other agreement steps a tenant sees only for themselves (downloads, review, accept, correction requests). | Covers the events the blueprint lists for a timeline while keeping each one a fact every viewer of the record already sees. | Adding a source is one `SELECT` in the union plus a wording line and a test: small each. |
| D6 | **Inspections follow the tenant level.** The managing side and landlords of the property see every listed inspection kind; tenants see only kinds with `visibility = 'everyone'` (booked, moved, cancelled, report shared), and only once a visit was proposed. | The same rule the inspection timeline uses (inspections spec 6.1). | None expected. |
| D7 | **Wording lives in the backend.** The API returns one plain sentence per event (`text`), the category, the property line and a link target (`link_kind`, `link_id`). The app turns the target into a path for the viewer's role (a tenant's tenancy link goes to My tenancy, rent to Payments). No em dashes, no "compliant", "valid", "legal", "statutory", "lawful" or "deadline"; a wording test checks every template. | One source of wording for every screen and the tests; the app stays a renderer. | Translating later means moving templates to the app: medium. |
| D8 | **Dates.** `occurred_at` is a timestamp; the app shows UK dates (`22 Dec 2026`, `01 Jan 2027`) via the existing `formatDate`, and the sentences use the same form. Date-only facts (a tenancy ended on a day) are placed at noon London time on that day. The date filter is in London days: `from` and `to` are inclusive calendar dates. | Matches every other list in the app; noon keeps a date-only fact on the right day in both summer and winter time. | None expected. |
| D9 | **Retention follows the sources.** A row purged by its module (`purged_at` set) drops out of the feed; a deleted draft tenancy takes its events with it. Nothing is kept longer than the source. | Required by the brief; free with D1. | None. |
| D10 | **Paging.** `limit` 1 to 50 (default 20), opaque cursor of `(occurred_at, id)`; ids are `<source>:<row id>[:<step>]` text so two events from one row (a payment and its reversal) stay distinct. | Same shape as every other list (`Page[T]`). | None. |
| D11 | **Scopes are one endpoint:** `GET /api/v1/activity` with optional `property_id` or `tenancy_id`. A property scope needs the caller to see the property (404 otherwise, so a tenant gets 404); a tenancy scope needs the caller to see the tenancy (404 otherwise). Type filter `category` is one of `tenancy`, `rent`, `move_out`, `issues`, `inspections`, `agreements`. | One query path to secure and test. | None expected. |
| D12 | **Where it appears:** Home "Recent activity" for agency staff and admins, owners and landlords (tenants have My tenancy and its timeline; applicants have nothing to show). The Activity page is added to the owner's menu too (agency and landlord menus already list it). | The brief asks for landlord and agency; owners are the managing side of a self-managed workspace. | Showing Home activity to tenants: one condition. |
| D13 | **Small fixes bundled in this branch** (found in the 9 review): O1 the invite dialog's "Enter their full name" error clears as soon as a name is typed; O2 a tenancy with a scheduled or actual end shows that day as its end ("1 Jan 2026 to 12 Mar 2027") and never "periodic" or "Periodic (no fixed end)" beside "Ends on"; O3 the rent ledger marks a charge that replaces a reversed charge for the same date with a **Restored** badge and the line "Charged again after the earlier charge for this date was reversed", and the reversed one keeps its Reversed badge. Both lines stay visible. | O3: hiding the reversed pair would hide a real ledger entry and its reason; a label is the simplest honest view and needs no backend change. | O3: if the owner prefers hiding reversed charges, a filter toggle: small. |
| D14 | **Review rulings (2026-12-23).** R1 each source is limited to one page before the merge (see D1). R2 an activation before the start date reads "Tenancy activated, starting 01 Jan 2027"; on or after it, "Tenancy started on 01 Jan 2027" (London date of the event). R3 each issue status has its own full sentence (section 5); an unknown status reads "Issue ISS-00012 updated". R4 the deposit line is "Deposit recorded" with no amount, because the amount is live and can be edited, which would rewrite history. R5 for the managing side and landlords an agreement line opens `/tenancies/{tenancy_id}` (as the agreements list does); tenants and applicants keep `/agreements`. R6 My tenancy and Payments accept `?tenancy={id}` and select that tenancy when the tenant is on it (ignored otherwise); a tenant's tenancy and rent lines link with it, so a tenant with two tenancies lands on the right one. R7 every successful mutation marks the activity queries stale, from one place: the app's query client (`lib/queryClient.ts`, a `MutationCache` `onSuccess`), so the tenancy, property, rent, deposit, move-out, issue, inspection and agreement screens and any later one never show a stale timeline. Changes with no activity line refetch a timeline needlessly: cheap, since only a shown timeline refetches. R8 known limit, no code: the rent ledger's **Restored** badge (O3) compares only the ledger pages already loaded, so a charge whose reversed twin sits on a page not yet loaded shows no badge until "Load more" brings it in. R9 more tests: the type labels are checked from `CATEGORY_OPTIONS`; a tenant sees nothing of an earlier ended tenancy or a later draft on the same property (issue, inspection, payment, notice); a tenant never sees `missed` or `published` inspection lines; an applicant sees only their own agreement. | R2: the old line claimed a start that had not happened. | None expected. |
| D15 | **Any real date is accepted by the date filter** (browser test F1, owner ruling 2026-12-23). When a bound cannot be worked out (the day after 31 Dec 9999 does not exist; turning a London day into an instant is guarded the same way), that bound is left out, so `date_to=9999-12-31` and `date_from=0001-01-01` return the list and never a server error. | A filter that reaches the end of the calendar means "no limit on that side", which is what leaving the bound out gives. | None expected. |
| D16 | **A deposit line opens the page that has the Deposit card** (browser test F2, owner ruling 2026-12-23): `link_kind` `tenancy`, so the managing side and landlords land on `/tenancies/{tenancy_id}` and a tenant on `/tenancy?tenancy={id}`. The line stays in the type "Rent and deposits". | The rent page has no Deposit card, and with rent not set up it only says rent is not tracked. | None expected. |
| D17 | **A tenant's line links only where the tenant has a page for it** (browser test F6, owner ruling 2026-12-23). My tenancy and Payments list the tenant's active tenancies and the ended ones not yet archived. A tenancy or rent line of one of those (deposit, notice and move-out lines included) opens that tenancy with `?tenancy=` (R6), so a line of an ended tenancy opens the ended tenancy. A line of any other tenancy (a draft, a cancelled draft, an archived one) is plain text with no "Open" link; the app decides this from the same list those pages use. Tenants have no Activity entry in their menu, but opening `/activity` by its address is allowed: it shows only their own lines (D2). | A link that lands on another tenancy, or on "You don't have a current tenancy", is worse than no link. | Giving tenants a read-only page for a draft tenancy: one route. |
| D18 | **An agreement line opens a page that shows that agreement** (browser test F3, owner ruling 2026-12-23). The managing side and landlords go to the tenancy (R5). A tenant goes to My tenancy on that tenancy (`/tenancy?tenancy={id}`, whose "Your agreement" card shows that one agreement) when My tenancy lists it (D17); for any other tenancy (a draft being signed, a cancelled draft), and for applicants, the link is `/agreements`, which for them lists every agreement they sign in every state, completed and cancelled included, so no query parameter is needed. | The staff list opens on "All in progress" and hid completed and cancelled agreements; the tenant's page never filtered. | A page for one agreement by id: one route. |
| D19 | **A deposit carried over to a renewal is not called recorded** (browser test F4, owner ruling 2026-12-23). A deposit row with `carried_from_tenancy_id` set (written only when a renewal is activated, renewals spec D4) reads "Deposit carried over from the previous tenancy" (kind `deposit_carried`); every other deposit row keeps "Deposit recorded". No new column. The other half of F4, an activation before the start date, is R2. | Nothing was recorded when the renewal was activated: the record was copied. | None expected. |
| D20 | **A signed copy coming in is one line** (owner ruling 2026-12-23). `agreement_events` already keeps the time of each signed copy: `upload_signed` (a tenant's copy, also when the managing side uploads it for them) and `upload_other_signature` (a landlord's or another party's). Both read "Signed agreement uploaded", with no name, for everyone who can see the agreement, as the other agreement lines; they come from the same single agreements source, so the one-page limit of D1 holds. No migration. Downloads, the review, accepting a copy, correction requests and the executed copy stay out (D5). | The timeline jumped from "sent for signing" to "completed" with nothing between. | A joint tenant now reads that a signed copy came in, without whose: dropping the line for tenants is one condition. |
| D21 | **A notice ended by a renewal is its own line** (browser test U2-N1): "The notice no longer applies because the tenancy was renewed", in place of "Notice withdrawn", at the time the renewal withdrew it. A notice left live on a tenancy a renewal ended before that rule gives the same line at the time the renewal was activated. | "Notice withdrawn" reads as if a person had changed their mind. | None. |

## 3. Sources

Every source produces the same columns: `id` (text), `occurred_at`, `category`, `kind`, `property_id`, `tenancy_id`, `ref_no`, `amount_pence`, `on_date`, `status`, `link_kind`, `link_id`.

| Category | Source rows | Kinds and times |
|---|---|---|
| tenancy | `tenancies` | `created` (draft, `created_at`), `activated` (`activated_at`), `cancelled` (`cancelled_at`), `ended` (status ended, noon on `ended_on`), `archived` (`archived_at`) |
| rent | `rent_entries` kind `payment`, not purged; `tenancy_deposits` not purged | `payment` (`created_at`), `payment_reversed` (`reversed_at`), `deposit` (`created_at`), or `deposit_carried` when the row has `carried_from_tenancy_id` (D19) |
| move_out | `tenancy_notices` not purged; `move_outs` not purged | `notice` (`recorded_at`, with last day and who gave it: tenant, landlord or agency), `notice_withdrawn` (`withdrawn_at`), `move_out` (`created_at`) |
| issues | `issue_updates` kinds `reported`, `status_change` of issues not purged | `reported`, `status` (`created_at`, new status) |
| inspections | `inspection_updates` kinds `requested`, `scheduled`, `rescheduled`, `cancelled`, `missed`, `published`, `shared` of inspections not purged | as named (`created_at`; booked and moved carry the planned date) |
| agreements | `agreement_events` actions `upload_unsigned`, `release`, `upload_signed`, `upload_other_signature`, `complete`, `cancel` | as named (`created_at`) |

## 4. API

`GET /api/v1/activity?property_id=&tenancy_id=&category=&date_from=&date_to=&limit=&cursor=` returns `Page[ActivityOut]`:

```
ActivityOut { id, occurred_at, category, text, property_id, property_label, tenancy_id, link_kind, link_id }
```

`link_kind` is one of `tenancy`, `rent`, `issue`, `inspection`, `agreement`. Errors: 401 signed out, 404 for a scope the caller cannot see, 400 for a bad cursor, 422 for `date_from` after `date_to` ("The start date must be on or before the end date").

## 5. Wording (one line, no names)

| Kind | Text |
|---|---|
| tenancy created | Tenancy drafted, starting 01 Jan 2027 |
| tenancy activated | Tenancy started on 01 Jan 2027; when the start date is after the London date of the activation: Tenancy activated, starting 01 Jan 2027 (review ruling R2) |
| tenancy cancelled | Draft tenancy cancelled |
| tenancy ended | Tenancy ended on 12 Mar 2027 |
| tenancy archived | Tenancy archived |
| payment | Payment of £850.00 recorded |
| payment reversed | Payment of £850.00 reversed |
| deposit | Deposit recorded (no amount: the deposit amount can be edited later, R4) |
| deposit carried over | Deposit carried over from the previous tenancy (D19) |
| notice | Notice given by the tenant, last day 12 Mar 2027 (landlord, agency) |
| notice withdrawn | Notice withdrawn |
| notice ended by a renewal | The notice no longer applies because the tenancy was renewed (D21) |
| move_out | Move-out details recorded |
| issue reported | Issue ISS-00012 reported |
| issue status | one sentence per status (R3): Issue ISS-00012 submitted; Issue ISS-00012 is under review; Action is being arranged for issue ISS-00012; Work on issue ISS-00012 is in progress; Issue ISS-00012 is awaiting completion; Issue ISS-00012 resolved; Issue ISS-00012 reopened |
| inspection requested | Inspection INS-00003 requested |
| inspection booked | Inspection INS-00003 booked for 05 Feb 2027 |
| inspection moved | Inspection INS-00003 moved to 09 Feb 2027 |
| inspection cancelled | Inspection INS-00003 cancelled |
| inspection missed | Inspection INS-00003 marked as missed |
| inspection published | Inspection INS-00003 report published |
| inspection shared | Inspection INS-00003 report shared with tenants |
| agreement draft | Agreement draft uploaded |
| agreement released | Agreement sent for signing |
| agreement signed copy (a tenant's or another party's) | Signed agreement uploaded (D20) |
| agreement completed | Agreement completed |
| agreement cancelled | Agreement cancelled |

## 6. Screens

- **Activity page**: title "Activity", a Type select (All types, Tenancies, Rent and deposits, Notices and move-out, Issues, Inspections, Agreements), From and To date fields, the list (date, sentence, property line, "Open" link) and "Load more". Empty: "No activity yet" / "Nothing matches these filters".
- **Recent activity card** on Home: latest five; "See all activity" links to `/activity`.
- **Timeline card** ("Activity") on the property page and on the tenancy and My tenancy pages: latest ten in scope, "Load more".

## 7. Testing

- Backend: wording test over every kind (no em dash, none of the banned words); API tests per source; isolation tests: another workspace sees nothing (and 404 for a scoped request), another tenant sees nothing of this tenancy and gets 404 for its scope, a landlord sees only their properties and never notes or addresses, a tenant gets 404 for the property scope and sees no landlord-only inspection kinds, signed out is 401; content never leaks (notes, forwarding address, issue title, reversal reason are absent from the response body); purged rows drop out; date and type filters; cursor paging.
- Frontend: Activity page filters and load more, Home card, timeline cards, link mapping for tenants, a wording check on rendered output; O1, O2, O3 tests.
