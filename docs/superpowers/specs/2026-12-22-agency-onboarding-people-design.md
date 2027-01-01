# Agency onboarding, People and the operator console (Sub-project 12) - Design

**Status:** written by the planner on 2026-12-23 from the owner's request and the coordinator's design direction, without owner review. Every decision in section 3 was made by the planner and can be reversed; each row says what it costs if it is wrong.

**Builds on:** `2026-12-11-foundation-design.md` (accounts, memberships, roles, audit), `2026-12-13-self-managing-landlords-design.md` (workspaces, `owner_landlord`), `2026-12-16-public-marketplace-design.md` (public copy of listings, the platform operator, section 7.5 "What the operator never sees"), `2026-12-17-notifications-design.md` (email sender) and `2026-12-22-renewals-move-out-design.md` (house style of this document).

> **Changed 2027-01-01 (owner's decision).** A landlord's own workspace is approved once by an operator, like an agency,
> under any name. This replaces what D9, D11, D46 and D67 say about "Private landlord" needing no review (migration 0027).

## 1. Purpose and core rules

Today an agency exists only after someone with AWS credentials runs `python -m app.cli seed-agency`. Staff are invited from a Team page, landlords from the property form, tenants from a tenancy, and nobody can see all of them in one place. The operator can moderate listings and nothing else.

This sub-project replaces that with three things:

1. **Agency sign-up without an operator.** A signed-in person fills in one short form and is the admin of a working agency at once.
2. **One People area.** Team, landlords and tenants in one place, with each person's role, invite state and access, and the actions to invite, resend, remove, restore and change role.
3. **An operator console.** An overview, the list of every workspace, a review queue for advertising, suspend and reinstate, a recovery path when an agency has lost its admin, creating an agency for someone, the list of operators, a log of operator actions and an account lookup for support.

### 1.1 Goals

- No command and no AWS credentials are needed to create an agency, in any environment.
- A new agency can do everything privately in its first minute. Only public advertising waits for a person at the platform to look at the agency once.
- Anyone managing a workspace can answer "who has access, in what role, and did they accept?" from one page.
- An agency can never be left without an admin by a mistake inside the app, and when it happens outside the app (the only admin left the company) the operator can fix it.
- The operator can run the platform from the app: see, review, suspend, reinstate, recover, and see what other operators did.

### 1.2 Non-goals

- No billing, plans or trials (sub-project 11).
- No custom roles and no per-property limits for staff.
- No import of landlords or properties from a spreadsheet (sub-project 12b).
- No checks against a company register, a redress scheme or a client money protection scheme. The platform records what the agency states and says so.
- No change to how people sign in (hosted sign-in, no multi-factor change, no single sign-on).
- No closing or deleting of an agency by the agency itself.

### 1.3 Core rules

- **Trust before advertising, not before use.** Nothing a new workspace does is public until an operator has looked at the name it advertises under.
- **The platform states, it does not vouch.** Scheme details are shown "as stated by the agent". No page, email or label says "verified", "approved", "checked", "accredited" or "compliant" about an agency. An empty item reads "Not recorded".
- **The operator never enters a workspace.** No operator route sets an agency scope. The operator sees a workspace's profile, the names and emails of the people who run it, and counts. Never tenancies, tenants' details, rent, messages, agreements or documents.
- **Every operator action has a reason, an audit row and an email** to the people it affects. There are no internal notes: the reason is the history.
- **Ids only in audit rows and logs.** Names, emails, reasons and other free text never go into audit metadata or logs.
- **One place for each rule.** Suspension is enforced where the request context is built. Public visibility is one flag read by one predicate. The last-admin rule is one check under one lock.

## 2. Research: patterns worth copying

Gathered on 2026-12-22 from vendor help centres and guidance pages. Each pattern says what this design takes from it.

| # | Pattern | Seen in | What this design copies |
|---|---|---|---|
| R1 | Self-serve account, then a guided setup that saves progress | DoorLoop "Get started" flow, resumed from the side menu | Instant agency after sign-in, one short form, a "Get started" checklist ticked from real data and reachable from the menu (D1, D15) |
| R2 | Users live in one place under company settings | DoorLoop Settings > Users; Follow Up Boss Team page showing who accepted and who needs a resend | One People area with a state per person and resend on the row (D16) |
| R3 | A small set of preset roles explained in plain words | DoorLoop's four default roles; Yardi Breeze per-property limits as a later tier | Fixed roles, each explained at the moment of inviting; custom roles and per-property limits are later work (D17) |
| R4 | Tenants and owners are invited by the manager and never join a tenancy by themselves | AppFolio activation email; Arthur Online invites from the tenancy, singly or in a batch; DoorLoop "Invite to portal", bulk invite and "Resend invite" | Tenants stay invited through their tenancy; landlords from People or a property; invite state, resend and "Resend all pending" in People (D16, D22) |
| R5 | An invite is a state machine: pending, accepted, expired, revoked | Chargebee pending invitations; Encore's write-up of invitation back ends. Expiry of 7 or 14 days, resend replaces the old invite, revoke works at once, the role comes from the stored invite, only admins invite | Invite states with a 7 day life, resend replaces, cancel at once, role fixed on the stored row (D18 to D22) |
| R6 | The last admin is protected, and there is an escape hatch | Airtable and GitLab block the only owner from leaving or being demoted; Webflow users get stuck when the owner has left | Last-admin guard on remove, change role and leave; the operator can invite a recovery admin (D25, D26, D33) |
| R7 | Data import is the slowest part of onboarding | agentOS, Rex and Fixflo spreadsheet templates with a review step | Not built here; recorded as sub-project 12b (section 14) |
| R8 | Trust checks before public advertising | Zoopla says it vets agents. In England a letting agent must belong to a redress scheme (The Property Ombudsman or Property Redress), must belong to a client money protection scheme if it holds client money (Client Money Protect, Money Shield, Propertymark, RICS, Safeagent, UKALA) and must publish its fees and scheme memberships, including on third-party sites that advertise its properties | The agency states its scheme details at sign-up, they are shown on its public listings "as stated by the agent", and the first public listing waits for one operator review (D6 to D10, D29) |
| R9 | An operator console is the single view of customer organisations | Microsoft's multitenant lifecycle guidance; a public write-up of suspending a tenant without locking out bystanders, including the bug where a user is switched back into a suspended workspace | Operator console with audited lifecycle actions; suspension enforced in the one place every request passes (D11, D30 to D40) |

Sources:

- https://support.doorloop.com/en/articles/6301613-doorloop-getting-started
- https://support.doorloop.com/en/articles/6106066-adding-users
- https://support.doorloop.com/en/articles/6505776-users-and-user-roles
- https://support.doorloop.com/en/articles/6082689-invite-tenants-to-your-tenant-portal
- https://support.doorloop.com/en/articles/6295305-bulk-invite-tenants-to-your-portal
- https://support.arthuronline.co.uk/support/solutions/articles/202000051991-how-to-invite-tenants-individually-or-in-batch
- https://www.arthuronline.co.uk/knowledgebase/understanding-user-goups/
- https://www.appfolio.com/help/online-portal
- https://www.appfolio.com/help/owner
- https://www.yardibreeze.com/blog/2019/01/user-roles/
- https://letmc.zendesk.com/hc/en-us/articles/360003863132-Data-Import-Spreadsheets-and-Templates
- https://help.fixflo.com/support/solutions/articles/61000059434
- https://onboarding.rexsoftware.com/setting-up/8708883528
- https://www.chargebee.com/docs/billing/2.0/kb/manage-your-chargebee-account/how-do-i-manage-pending-team-invitations-in-chargebee
- https://encore.dev/articles/team-invitations-backend
- https://support.airtable.com/docs/transferring-airtable-workspace-base-and-interface-ownership
- https://gitlab.com/gitlab-org/gitlab/-/issues/441282
- https://help.webflow.com/hc/en-us/articles/38085947127059-The-owner-of-our-Workspace-has-left-our-organization-How-do-I-transfer-ownership
- https://www.gov.uk/client-money-protection-scheme-property-agents
- https://england.shelter.org.uk/professional_resources/legal/costs_of_renting/tenant_fees_and_other_costs/letting_agency_services_charges_and_regulation
- https://bristol.gov.uk/ntselat/letting-agency/publishing-fees-and-scheme-information
- https://help.zoopla.co.uk/hc/en-gb/articles/360006459898-Online-fraud
- https://dev.to/d_isaenko_dev/building-a-saas-engine-in-public-suspending-a-tenant-without-locking-out-the-bystanders-42bi
- https://learn.microsoft.com/azure/architecture/guide/multitenant/considerations/tenant-lifecycle

## 3. Decisions

"Workspace" means a row of `agencies` of either kind (`agency` or `self_managed`). "Team roles" are `agency_admin` and `agency_staff`.

### 3.1 Sign-up

| # | Decision | Why | Cost if wrong |
|---|---|---|---|
| D1 | Agency sign-up is `POST /api/v1/agencies` for any signed-in person. It creates the agency and an **active** `agency_admin` membership for the caller in one transaction. No identity-provider call, no operator step, no command. | The hosted sign-in already verifies the email by code before the first sign-in, so the person is known. Nothing else is needed to use the product privately. | A bad actor gets a private workspace in a minute. It cannot advertise (D6) and its invites are capped (D23). |
| D2 | Creation runs in a `SECURITY DEFINER` function `create_agency(...)`, the same way `create_self_managed_workspace` works. The runtime role still cannot insert or list agencies. | The existing wall (the runtime role never writes `agencies`) stays whole. One precedent, one more function. | None beyond the function itself. |
| D3 | Guard rails on creation: at most 3 agencies created per account (counted in the function under a per-user lock), 5 creations per minute per IP, and name rules: 2 to 120 characters (agency name) and 2 to 80 (name shown on listings), starting with a letter or digit, made of letters, digits, spaces and `& ' . , ( ) / + -`, and not containing the platform's own name. **Tightened by D55** (the letters A to Z only, no web addresses, the platform's name found however it is joined). | Stops scripted creation and names built to look like the platform or like a web address. | A legitimate group with more than 3 brands asks support; the operator creates the fourth (D34). |
| D4 | The form asks for: agency name, name shown on listings, contact email, contact phone, office postcode (all required), office address (optional), and "as stated" details that may be left for later: redress scheme and membership number, client money protection scheme and number or "We do not hold client money", and a link to the fees page. Acceptance of the terms is required. | Short enough to finish in two minutes; the optional items are the ones an operator looks at before advertising, so leaving them empty only delays advertising. | Some agencies skip the optional details and wait longer for review. The checklist and the review notice both point at them. |
| D5 | Terms: the server records `terms_version` (setting `PP_TERMS_VERSION`, default `2026-12-draft`), the time and the person on the agency row. The text lives on a new public page `/terms`. **The text itself is the owner's to supply**; the build ships a short plain draft marked as a draft. | Acceptance must be recorded against a version; the wording is a business and legal matter the planner cannot settle. | If the platform opens to the public before the owner replaces the draft, agencies have accepted a draft. The runbook lists this as a release check. |
| D6 | Entry points: the no-access screen in the app ("Set up a letting agency", next to "Manage my own properties") and a new public page `/for-letting-agents`. The sign-in `return_to` allow-list gains exactly `/start-agency` and `/join`. | One click from where a new agent lands. The allow-list stays a fixed set of paths, so it cannot become an open redirect. | None. |
| D7 | The agency's public slug is random (`agency-` and 12 hex characters), made inside the function. | The function cannot use the name-based slug helper, which needs to see every agency; a random slug needs no retry logic on names. | Slugs are not pretty. They are not shown in any page address today. |

### 3.2 Advertising and suspension

| # | Decision | Why | Cost if wrong |
|---|---|---|---|
| D8 | Each workspace has an **advertising status**: `waiting`, `approved`, `refused`. A listing is public only while its workspace is `active` and `approved`. A new agency starts `waiting`. Everything private works at once. | The research pattern R8 and the coordinator's ruling: hold the first public listing, not the product. | A slow operator delays an agency's first listing. The overview counts the queue and the operator is emailed nothing, so the queue must be looked at daily (runbook). |
| D9 | One rule for both kinds: **a workspace advertises only under a name an operator has looked at. "Private landlord" needs no look.** A self-managed workspace whose name on listings is exactly `Private landlord` is `approved` when it is created. Any other name waits. | Keeps the 2026-12-16 decision (no review before publishing) for anonymous private landlords, and closes the gap that a private landlord could type any brand name and publish at once. | Changes the 2026-12-16 decision for private landlords with a custom name: they now wait for a review. A scammer can still advertise as "Private landlord", exactly as today; reports and take-down remain the tool. |
| D10 | Publishing while not approved is refused (409, plain message); the listing stays a draft. Nothing is "published but hidden" by this rule at first publication. | Simplest state: nothing public exists before review, and the person is told why at the moment it matters. | An agency cannot queue a listing to go live at approval. It publishes with one click after the approval email. |
| D11 | Changing the name shown on listings after approval sends the workspace back to `waiting` (a database trigger on `agencies.public_label`), which hides its listings until an operator has looked at the new name. Changing a self-managed name back to `Private landlord` is `approved` at once. The app asks for confirmation first. | The simplest rule that makes impersonation by renaming impossible. No lock, no "contact support", no operator rename action. | A real rebrand takes the agency's listings off the site until reviewed. Later work could keep the old name live while the new one waits. |
| D12 | The migration marks every existing workspace `approved`. Column defaults are `active` and `approved`, so rows written directly by the owner role (the local seed, test factories) advertise; the two creation functions set `waiting` explicitly. | Existing workspaces already advertise and were created by the operator's own hand. | A future direct insert by the owner role skips review. Only migrations and the local seed can do that. |
| D13 | Public visibility is **one flag in one place**: a new table `marketplace_advertisers` (one row per workspace: `live`, whether it is an agent, the stated scheme details and fees link), kept by a trigger on `agencies`. Every public read uses one predicate, `public_filter()`, that requires the listing not to be taken down **and** its advertiser to be live. `published_listing_agency()` requires the same, which covers the single public listing, applying and viewing requests. | Evaluated at read time, so suspension, refusal and a name change take effect at once with no fan-out update and no race with publishing. The public code still never reads an agency table. | One more join on public reads (by primary key). A missing advertiser row hides the workspace's listings (it fails closed). |
| D14 | **Suspension** is `agencies.status` (`active`, `suspended`). It is enforced where the request context is built (`get_ctx`): in a suspended workspace every write is refused with 409 `workspace-suspended` and a plain message; reads work; signing in, switching workspace and signing out work. Two writes stay allowed: marking notifications read. Public listings disappear through D13. Reminder emails are not sent for a suspended workspace; retention and archive jobs still run. | One check that every agency route already passes, in both session and bearer paths, so no route can forget it. People keep access to their records. | Tenants of a suspended agency cannot report a repair in the app. Suspension is rare and serious; the banner tells them. |
| D15 | A **"Get started" checklist** for whoever manages the workspace (`workspace.manage`): complete your agency details, invite your team, add a landlord, add a property, create a tenancy and invite the tenant, publish a listing. Each step is ticked from real data, never from a click. The Home card can be dismissed (stored on the workspace); the page `/get-started` stays in the menu. Self-managed workspaces get the three steps that apply (property, tenancy, listing). | R1. Ticking from data means the list is never wrong and needs no bookkeeping. | Dismissal is per workspace, not per person: one admin hides the card for all admins. The page is still one click away. |

### 3.3 People, invites and roles

| # | Decision | Why | Cost if wrong |
|---|---|---|---|
| D16 | **One People area** at `/people` with tabs Team, Landlords and Tenants, a search box and a state filter. It replaces the Team page; `/team` redirects to it. The read model is a new `GET /api/v1/people`; the writes stay on the existing `/api/v1/members` routes, extended. | One page answers "who has access". Keeping the member routes avoids a second write path and keeps their tests. | Two route families for one screen. The split is read model and write actions. |
| D17 | Roles stay fixed: Admin, Staff, Landlord, Tenant (and the owner of a self-managed workspace). The invite dialog asks for the role first and explains each in one or two plain sentences. | R3. A role picker people understand beats a permission grid nobody reads. | An agency that wants "accounts only" staff cannot have it yet. |
| D18 | An invite is a `pending` membership with a new `invite_sent_at`. It can be accepted for **7 days** (`PP_INVITE_VALID_DAYS`, which must equal the temporary-password life of the sign-in pool). People sees five states: Not invited, Invited, Invite expired, Active, Access removed. | No invite table and no token of our own: the membership row is the invite, and the role comes from the stored row. 7 days matches the pool, so both clocks agree. | If the pool's setting is changed without the app's, "Invited" can show for a person whose temporary password has already expired. The runbook pins both. |
| D19 | **A person who has signed in before is invited without any identity-provider call** and gets an email from the platform. A person who has never signed in gets the identity provider's own email with a temporary password, as today. "Has signed in" is the new `users.last_login_at`. | Today an existing account gets no email at all when invited. It also means inviting a colleague who already has an account needs no AWS credentials, so the whole flow can be tried locally. | The local email of an account is trusted as of its last sign-in. The product has no change-email feature, so the two cannot drift today. |
| D20 | The platform's invite email names **nobody and no workspace**: "You have been invited to a workspace on Property Platform. Sign in to see who invited you." The workspace and role are shown after sign-in. | An invite email is the one message a new, unreviewed workspace can cause to be sent to any address. With no free text in it, it cannot be used for phishing. | The email is less personal. The existing house rule (no names in emails) already accepts that. |
| D21 | Accepting: a person sees "You have been invited" with an **Accept** button (`POST /api/v1/auth/me/invites/accept`). **Sign-in no longer accepts invites by itself, except in the one case of D51** (a first ever sign-in with exactly one invite waiting); the earlier rule, that every pending invite became active at the next sign-in, was withdrawn after the security review. Expired invites are never activated. There is no "decline": an unwanted invite expires. | Signed-in people should not have to sign out and in to accept, and nobody should gain a workspace they did not choose (D51). | Someone invited by mistake stays "Invited" for up to 7 days unless the workspace cancels it. |
| D22 | **Resend** replaces the earlier invite (new 7 days; a new temporary password for a person who has never signed in). At least 10 minutes between two sends to the same person. **Resend all pending** sends to every Invited or Invite expired person in the tab, at most 50 per call, skipping anyone sent to in the last 10 minutes. | R4 and R5. The gap and the cap stop a button being used to flood people. | A workspace with more than 50 pending people presses the button more than once. |
| D23 | A workspace can send at most **200 invites in any 24 hours** (`PP_INVITE_DAILY_CAP`), checked in the one function every invite passes through. A person added without an invite counts too (D49). | The last line against a hijacked or bad workspace mailing strangers. | A very large onboarding day hits the cap; the message says to continue tomorrow. Import (12b) will need its own rule. |
| D24 | **A landlord can be added without an invite** (the dialog's "Send the invite now" box unticked): the row is "Not invited" and can be linked to properties; "Send invite" later starts the 7 days. Only the Landlord role has this. Tenants are still invited when their tenancy is made active; the Tenants tab has no Invite button and says so. | Some landlords never use a portal but must be on the record. Tenants without a tenancy would see nothing. | None since D49: a person added without an invite gets no sign-in identity until an invite is really sent, and counts toward the daily cap. (As first built, the add made an identity with its email suppressed and was not counted.) |
| D25 | **Remove access**, **Cancel invite** (the same action on a pending row) and **Restore** (a removed row becomes Invited again and an invite is sent). The last active admin cannot be removed. | R5 and R6. Restore as a fresh invite means access is never given back silently. | A person restored by mistake receives an email. |
| D26 | **Change role** works only between Admin and Staff, on an active person. It removes one membership and grants the other in one transaction under the existing per-agency lock, with the last-admin guard. "Make admin" and "Make staff" are the two buttons. **Leave** lets a team member remove their own access; the last admin cannot leave. A person cannot hold both team roles. | Memberships are one row per role by design (the role of a row never changes), so a change is a swap. The lock and guard already exist for removal. | The person's open session shows "Your access changed" once, because their old membership ended. |
| D27 | Permissions by the row being acted on: Team rows need `staff.invite` or `staff.remove` (admins only, as today). Landlord and tenant rows need the new `people.manage`, held by Admin, Staff and the owner of a self-managed workspace. | Staff already invite landlords through the property form and tenants through tenancies; People should not be stricter than the rest of the app. Who is on the team stays an admin matter. | Staff can remove a landlord's or tenant's access. It is audited and Restore undoes it. |
| D28 | The **person page** gains "Access" (each role, its state and dates, with the row actions) and "Access history", read from the audit rows that already record invites, activations, removals, restores and role changes. No new history table. | The audit log is already the record of these events. | History shows only what was audited from this release on, plus the older invite, activate and remove rows. |
| D29 | **Agency settings** (`/settings/agency`): the admin edits the agency name, the name shown on listings, contact details and the stated scheme details. `workspace.manage` is also granted to `agency_admin` (no new key). The public listing page of an agent shows "About this agent" with the stated details, labelled "as stated by the agent. Property Platform has not checked them." | The agency must be able to keep what it states up to date, and the public must see whose statement it is. | A wrong statement by an agent is shown as stated. The label and "Report this listing" are the remedy. |

### 3.4 The operator

| # | Decision | Why | Cost if wrong |
|---|---|---|---|
| D30 | **How the operator reads across workspaces:** only through `SECURITY DEFINER` functions named `operator_*`. Each begins by checking that the scoped user (`app.user_id`) is in `platform_operators`, and returns only the columns and counts the console shows. The operator session never has an agency scope; no row-level policy is widened for the runtime role. | Follows the three existing functions of this kind. Counts of tenancies can be given without ever handing the runtime role a way to read a tenancy. | About ten small database functions to keep. A mistake in one is contained to the columns it returns. |
| D31 | **Ruling on marketplace spec 7.5.** That section said the operator never sees agency members. It is narrowed in two ways: the operator sees the **names and emails of a workspace's admins or owner** (the people responsible for it), and the **account lookup** (D38) shows a person's workspace memberships. Everything else in 7.5 stands: no street addresses of properties, no tenants, applicants or landlords as lists, no tenancies, rent, messages, agreements or documents. | Reviewing, suspending and recovering a workspace is impossible without knowing who runs it. | Operators hold contact details of agency admins. They are staff of the platform, few, audited and listed on the Operators page. |
| D32 | **Operator actions on a workspace:** approve or refuse advertising, suspend, reinstate. Each needs a reason of 10 to 500 characters, writes one row to `operator_actions` (operator-only history), one audit row with ids only, and emails the workspace's active admins (or owner). The reason of a **refusal** or **suspension** is shown to the workspace's admins; other reasons are seen by operators only, and each dialog says which. An approval carries the name the operator looked at; if the name changed meanwhile the action is refused as out of date. | The reason is the history (no notes feature). Showing refusal and suspension reasons is the only way the agency can fix the problem. | Operators must write refusal reasons knowing the agency reads them. The dialog says so. |
| D33 | **Recovery admin:** the operator invites a person as admin of an agency by email, with a reason. It is an ordinary pending invite (D18 to D21). The agency's active admins, if any, are emailed that an admin was invited by the platform. | R6: the escape hatch for an agency whose only admin has gone. Using the ordinary invite means no second way of becoming an admin. | An operator can add an admin to any agency, but never themselves or another operator (D52), never twice inside ten minutes (D53) and never into a suspended agency (D54). It is audited, emailed and in the activity log. |
| D34 | **Create an agency for someone:** the operator gives the two names, the admin's name and email and a reason. The agency starts `waiting` like any other and the admin is invited as in D33. This replaces `seed-agency` as the assisted path. | One assisted path that uses the same invite and the same review as self-service. | The operator presses Approve as a second step. That keeps one approval path with its own reason. |
| D35 | **Overview** is the operator's landing page: counts only, each a link to the filtered list (agencies and private landlords by status, waiting to advertise, listings with open reports, new workspaces in the last 7 and 30 days, suspended). | The operator needs to know what needs attention before choosing a list. | None. |
| D36 | **Operators page:** list operators (name, email, granted on, granted by); add one by the exact email of a person who has signed in; remove one. You cannot remove yourself and the last operator cannot be removed. Both need a reason, are audited (`operator.grant`, `operator.revoke`, the same actions the commands write) and email the person. Own permission key `platform.operators.manage`. **The command `grant-operator` remains only to create the very first operator.** The command `revoke-operator` has the same last-operator guard (D59). | The console must not depend on a command for day-to-day changes, but the first operator has nobody to add them. | Any operator with this key can add another. The key can be withheld from a future narrower role. |
| D37 | **Operator activity:** a read-only, paged log of operator actions (workspace created, advertising approved or refused, suspended, reinstated, admin invited, listing taken down or restored, report dismissed, operator added or removed, account looked up, invite resent) with date, operator, target and reason, filtered by action and by operator. It is read from the audit rows that have no agency, through `operator_activity()`; reasons come from `operator_actions`. The owner role's new read policy on the audit log covers only rows without an agency. | Operators watching operators is the main control on a small trusted group. Built on rows that already exist. | Actions taken by command show "Command line" as the operator. |
| D38 | **Account lookup:** the operator types an exact email (sent in a request body, never in an address). The answer is restricted to "why can this person not get in": whether an account exists, the name on it, whether and when it last signed in, whether its data was erased, and each workspace it belongs to with role, state, dates and whether that workspace is suspended. One action: resend an invite that is Invited or Invite expired. No partial match, no browsing, no tenancy, rent, message or document data. Every lookup writes an audit row with the operator, the time and the looked-up user's id (never the email); a lookup that finds nothing is audited too. 10 lookups per minute. | The commonest support question on any invite-based product. Exact match and audit keep it from becoming a people directory. | An operator can learn which workspaces a known email belongs to. That is the purpose; the activity log shows every lookup. |
| D39 | The workspace page lists that workspace's public listings (from the public copy), each a link to the existing operator listing page. | Reports and workspaces connect in both directions. | None. |
| D40 | "Last activity" of a workspace is the latest sign-in by one of its team (admins, staff or owner), from `users.last_login_at`. It is shown to operators only. | One column that answers "is anyone there?" without reading any workspace record. | It says nothing about what the team did. |

### 3.5 Email, commands and numbering

| # | Decision | Why | Cost if wrong |
|---|---|---|---|
| D41 | Account emails (welcome, invite, advertising outcome, suspended, reinstated, admin invited, operator added or removed) are sent straight through the email sender after the transaction commits. They ignore notification preferences and are not written to the notification centre. A failed email never undoes the action; the response says how many were sent. The in-app surface for a workspace's state is a banner. | These are account and security messages, not activity updates, and several have no workspace scope to store a notification in. | They are not in the delivery log. Failures are logged by type and count only. |
| D42 | A support address is a setting (`PP_SUPPORT_EMAIL`). Where the app says "contact support" it shows the address when set and plain words when not. | Suspension, refusal and a lost admin all end in "contact support", and the repository has no address. **The address is the owner's to supply.** | Until it is set, people are told to contact support without being told how. |
| D43 | `seed-agency` stays only as a local development seed and refuses to run unless `PP_ENV=local`. It leaves the runbooks as a way to onboard anyone. | The test harness and local setup use it; nothing else should. | A developer who seeded a shared environment by command must now use the console. |
| D44 | The migration is `0024_agency_onboarding` and the new permission ids are 50 to 55. **If the activity-timelines branch has taken 0024 or any of those ids when this is built, the builder renumbers (0025, and ids from the next free one) and changes nothing else.** | Two branches are being built side by side. | None if the builder checks `alembic heads` and the permissions table first, which task B-1 tells them to. |

### 3.6 Rulings made while building

Made by the coordinator on 2026-12-23, while tasks B-6 to B-10 were built.

| # | Decision | Why | Cost if wrong |
|---|---|---|---|
| D45 | **An invite into a suspended workspace waits.** Sign-in does not activate it and says nothing: it stays pending and can still run out after its 7 days. **Accept** answers 409 (type `workspace-suspended`) with "This workspace is suspended, so the invite cannot be accepted yet. You can accept it once the workspace is reinstated." when such an invite is the only thing waiting; invites into working workspaces are accepted as usual in the same call. After the workspace is reinstated the same invite is accepted normally, by Accept (or by sign-in in the one case of D51), while it is still inside its valid days. `MeOut.pending_invites` lists the invite with `agency_status: "suspended"` so the app can say why. Sending, resending and cancelling invites in a suspended workspace are already refused by the write guard (D14); the operator's own invite and resend into one are refused by D54. | Accepting is a write in the workspace (it changes who has access), and D14 says a suspended workspace accepts none. The Accept route sits outside the request context that enforces D14, so it needs its own rule. | A person invited just before a suspension cannot get in to read anything until the workspace is reinstated; the invite may run out meanwhile and must then be sent again. |
| D46 | **An operator cannot refuse advertising for a workspace that advertises as "Private landlord".** For a self-managed workspace whose name on listings is exactly `Private landlord` (compared trimmed, without case, as the trigger does), the refuse action answers 409 with "This workspace advertises as Private landlord, which needs no review, so there is nothing to refuse. Suspend the workspace if it must stop advertising." Approve and refuse work as designed for every other name. | By D9 and D11 that name needs no look and is approved automatically, so a refusal could be undone by renaming away and back. A refusal that does not hold is worse than none; suspension is the tool that does. | An operator who wants to stop one private landlord advertising, without stopping their other work, cannot; taking down the listings (reports) and suspension remain. |

### 3.7 Rulings after the security review

Made by the coordinator on 2026-12-23 after the security review of the backend. Where a row
changes an earlier decision, that decision's row above says so. The migration
`0024_agency_onboarding` had not been released, so it was changed in place.

| # | Decision | Why | Cost if wrong |
|---|---|---|---|
| D47 | **Until a person accepts, a workspace sees only what it typed.** The name and email typed in an invite are kept on the membership row (`invite_full_name`, `invite_email`), and `accepted_at` records the first time the row became active. For a person who has never accepted in this workspace, every answer the workspace can read (the invite answer, People, the person page, the landlord and tenant lists, signers, statements, names on rent records) carries the typed name and typed email only: no account name, no phone, `can_erase` false, no blockers, and nothing that says whether the email has an account or belongs to another workspace. An email the platform knows and one it has never seen give the same answer apart from ids. Once the person accepts, the workspace reads the account's name and email and the typed copies are emptied. Access is never given directly to a person who has not accepted here: a tenancy made active invites such a person instead. | An invite was a silent lookup: typing any email returned the account's real name and phone, and the typed name of one workspace could be read by another. | People who never accept keep the name the workspace typed, even if it is misspelt; the workspace cannot correct it without removing and adding the person. Rows that were pending when the migration ran show the account's name, as they did before. |
| D48 | **Erasure needs a relationship.** A workspace can erase a person's data only when that person has accepted a membership in this workspace (or made an application to it, which is an accepted applicant row). A person who never accepted here cannot be erased here, whether or not they have ever signed in: the answer is 409 "This person has not accepted an invite to this workspace, so their data cannot be erased here. You can remove their access instead." and the row can be removed. **A platform operator can never be erased by a workspace**: it is a blocker (`platform_operator`, "they are a platform operator"). | Any workspace could erase a stranger's account, an operator's included, by inviting their email and pressing Erase. | A workspace that added a person by mistake cannot erase the typed name; it removes the row. A person who is an operator and also a real tenant must give up the operator role before a workspace can erase them. |
| D49 | **Every add counts, and an add makes no identity.** A person added without an invite counts toward the daily cap of D23 exactly like an invite (a new row, or a removed row brought back; adding the same waiting person again is not counted twice). An add for an email the platform has never seen makes **no sign-in identity at the provider**: the person is a `users` row with a placeholder subject (`unlinked:` and a random id) and no name. The identity is made when an invite is first really sent (Send invite, the invite form with the box ticked, or a tenancy made active). If the person signs up on their own first, their sign-in is linked to the same row by the verified email, as for any re-linked account. The cap message becomes "Your workspace has invited or added the most people allowed in one day. Try again tomorrow." | Adds were unlimited and each made a sign-in identity for a stranger's email. | A large onboarding day reaches the cap sooner. Import (12b) will need its own rule. |
| D50 | **One lock for every access change.** Every invite, resend, resend all, restore and tenancy activation takes the per-agency advisory lock first, for every role (it was taken for team roles only), and holds it across the identity provider call. The operator's `operator_add_admin` takes the same lock first. | Two requests at the same moment could both pass the ten minute gap (two temporary passwords in a row) and the daily cap. | A workspace's invites are sent one at a time; a slow provider call makes the next invite of the same workspace wait. |
| D51 | **Sign-in accepts an invite only at a first sign-in with one invite waiting.** A pending invite becomes active automatically only at the person's first ever sign-in, and only when exactly one invite is waiting for them (sent, not expired; an invite into a suspended workspace counts as waiting and is never activated, D45). In every other case sign-in activates nothing: the person sees their invites (`MeOut.pending_invites`) and presses Accept. Accept takes an optional `membership_id` to accept one invite; with no body it accepts every waiting invite, as built. The workspace opened after sign-in is never one activated in that same sign-in when the person already had another. | Any workspace could invite a person, and that person's next sign-in accepted it and could open the inviting workspace, named to look like their own, in place of their real one. | A returning person must press Accept once. A new person invited by two workspaces sees both invites and chooses. |
| D52 | **An operator is never made an admin from the console.** "Invite an admin" and "Create an agency" refuse a person who is a platform operator, the operator themselves or a colleague, including one who is on the agency's staff: 409 "A platform operator cannot be made an admin of an agency from the console. The agency's own admin can invite them." Checked before any identity is made and again in `operator_add_admin`. `operator_grant` is unchanged: a person an agency itself invited may hold both roles. | The recovery path let an operator read any agency's records by inviting themselves. | An operator who really works for an agency is invited by that agency's admin, not through the console. |
| D53 | **The ten minute gap also holds for the operator's invite.** "Invite an admin" for a person whose admin invite to that agency was sent in the last ten minutes answers 409 "An invite was sent to this person in the last 10 minutes.", before any provider call. | The form could be pressed again and again to send one person email after email. | An operator who mistyped nothing but wants to resend waits ten minutes. |
| D54 | **Nobody is invited into a suspended workspace.** The operator's "Invite an admin" and the operator's resend answer 409 "This workspace is suspended, so nobody can be invited into it. Reinstate it first." while the workspace is suspended, and `can_resend` is false in the account lookup. An invite that was already waiting when the workspace was suspended still waits for it (D45). | The workspace's own invites were already refused (D14); the operator's were not, so a suspended workspace could still grow. | To recover a suspended agency with no admin, the operator reinstates it, invites the admin and may suspend it again. |
| D55 | **Names: A to Z, no web addresses, no joined platform name.** Both names of a workspace accept only the letters A to Z (either case), the digits 0 to 9, spaces and `& ' . , ( ) / + -`; anything else is refused with "Use the letters A to Z, numbers, spaces and & ' . , ( ) / + - only". A name that looks like a web address is refused with "A name cannot be a web address.": it contains `www.`, `http` or `://`, or a word ending in `.com`, `.co.uk`, `.uk`, `.net`, `.org`, `.io`, `.co`, `.info`, `.biz`, `.app`, `.online`, `.site` or `.xyz` ("A. Smith & Co." and "Lettings 24/7" pass). The platform's name is looked for in the folded name (lower case, everything but letters and digits removed), so "PropertyPlatform" and "Property-Platform" are refused. The operator's same-name hint compares the same folded form. Existing rows are not rewritten. | A name could use letters of another alphabet to read as another agency's, join the platform's name to pass the check, or be a link. | Names with accented letters are refused ("Elan" must be typed for "Élan"). An existing name that breaks the new rule stays, but fails when its settings form is next saved with the name in it. A look-alike made with digits ("Pr0perty Platform") still passes; the operator's review is the control. |
| D56 | **Scheme membership numbers are plain.** `redress_number` and `cmp_number` accept letters, digits, spaces, `/` and `-` only: 422 "Use letters, numbers, spaces, / and - only". | They are shown on every public listing of the agency and took any text. | A scheme whose numbers use another character cannot be recorded exactly. |
| D57 | **No query string in a tracing span.** The app never records the query string of any request on a tracing span. | The people list and the operator's workspace list are searched by exact email in the query string, and the framework's tracing writes it on every span. | A trace no longer shows which filters a slow list request used. |
| D58 | **The invite email states the real number of days**, from `PP_INVITE_VALID_DAYS` ("1 day", "3 days"), wherever it is sent. | It said 7 days whatever the setting was. | None. |
| D59 | **The command `revoke-operator` refuses to remove the last operator**, under the same lock as the console's function. | The command could leave the console with nobody. | To remove the only operator, another is granted first. |

Recorded as known limits, with no change:

- **Photo addresses** (review L2). A listing's photos are served from addresses that are long and random. When a listing is hidden (taken down, or its workspace suspended or not approved) its pages disappear at once, but a photo address someone already holds keeps working until the listing is unpublished. This is accepted.
- **Stated details may change after approval** (review question 4), and the invite route keeps the tenant role (review question 5): both stay as built.

### 3.8 Rulings in the fix pass

Made by the coordinator on 2026-12-24 after the review of the screens
(`tmp/onb-review/frontend-review.md`) and the items the security round left open. Where a
row changes an earlier decision or a screen of section 9, that text is corrected in place.
The migration `0024_agency_onboarding` was still unreleased and was changed in place for D60.

| # | Decision | Why | Cost if wrong |
|---|---|---|---|
| D60 | **Only access a person accepted elsewhere blocks erasure.** The blocker `other_agency` counts a membership in another workspace only when the person has accepted it (`accepted_at` is set). A row another workspace made for the person that they never accepted does not block, and is removed in the same transaction as the erasure (`person_remove_unaccepted_elsewhere`, which works only for a person whose data has just been erased and never touches the caller's own workspace). The blocker is read once more before the erasure is recorded, so an invite accepted elsewhere while the request ran still stops it. | Any workspace could block another workspace's erasure of a person by adding that person's email. | A workspace that added or invited the person, whose invite they never accepted, loses that row when another workspace erases them: it shows there as "Access removed". |
| D61 | **Leave names the workspace it leaves.** `POST /api/v1/members/leave` takes `{workspace_id}`, which must be the workspace the session has open: otherwise 409 "You are now in a different workspace. Reload the page and try again." and nothing is left. The screen sends the workspace of the row it showed and shows the refusal in the dialog. | With two tabs, "Leave Agency X?" could leave Agency Y and say otherwise. | None. |
| D62 | **Cancel invite says what the screen saw.** "Cancel invite" and "Remove" (a person who was never invited) send `DELETE /api/v1/members/{id}?expect=pending`. When the person has accepted since, the answer is 409 "This person has already accepted. Use Remove access." and nothing changes. "Remove access" sends no `expect`. Any other value of `expect` is 422. The row is locked while it is checked. | A person who accepted a minute ago lost their access to a button that said "Cancel invite". | None. |
| D63 | **An invite answer says whether an email was sent.** `POST /members/invite` and `POST /members/{id}/restore` answer `InvitedMemberOut` (`MemberOut` with `email_sent`); `POST /members/{id}/resend-invite` and the operator's `POST /operator/memberships/{id}/resend-invite` answer 200 `{email_sent}` (they answered 204); `OperatorActionOut` gains `invite_email_sent` (true or false for "Invite an admin" and "Create an agency", null for every other action and for a staff member made an admin at once). `email_sent` is true only when the provider's email or the platform's really went. The screens say "Invite sent" only then; otherwise an error-toned sentence that no new email was sent yet. | "Invite sent to {email}" was shown when the API had sent nothing (the same person invited again inside ten minutes, or an email that failed). | None. |
| D64 | **One Accept per invite, wherever the person is, and the join link accepts nothing by itself.** The pending invites card is shown on the no-access screen, on Home, on Profile, on `/join` and on the operator's Overview. Each invite has its own **Accept** (`POST /auth/me/invites/accept` with `{membership_id}`), the workspace name and the role, and the card carries one fixed line: "Only accept an invite from an agent or landlord you know." A refusal is shown beside the invite it is about. `/join` shows the card and accepts only on a press; when nothing waits and a workspace is open it goes Home. This replaces the single Accept of 9.1 and the automatic accept of 9.9. | Opening a link accepted every waiting invite, from any workspace, unread (D51 left this one path); a returning person on Home saw nothing about a waiting invite. | A person with many invites presses Accept once for each. |
| D65 | **Start an agency never creates a second agency.** When the agency was created but could not be opened, the form keeps the new agency's id, locks its fields, says "Your agency was created but could not be opened. Try again." and the button becomes **Try again**, which only opens it. | A second press created a second agency, toward the limit of 3 (D4). | None. |
| D66 | **A suspension shows without a reload.** `/auth/me` is read again when the person comes back to the window (at most once a minute), and at once when any write is refused with 409 `workspace-suspended`, so the banner appears with the refusal. | A person kept working in a workspace suspended after the page loaded and met only refusals. | One more small request when a window regains focus. |
| D67 | **Withdraw approval has its own words, and is not offered where it cannot work.** Dialog **Withdraw approval for {name}?** "Its listings leave the public site at once. **Its admins will read this reason**, so say what they need to change." Button **Withdraw approval**. It sends the same request as a refusal. For a self-managed workspace whose name on listings is exactly "Private landlord" the button is not shown (the API refuses it, D46); in its place: "This name needs no review. Suspend the workspace if it must stop advertising." | The refusal dialog said "Its listings stay off the public site" over a workspace whose listings were live, and the operator typed a reason for an action that could never work. | None. |
| D68 | **Get started.** The card on Home is not shown in a suspended workspace (the page in the menu stays). The Hide dialog reads "You can always find this list under Get started in the menu, or on your Profile on a phone." A refused Hide is shown in the dialog. | No step can be done while suspended and the banner already takes the top of the page; a phone has no menu. | None. |
| D69 | **A page number past the end goes to the last page.** People, the operator's workspaces and the operator's activity go to the last page when the API answers no rows for a page above 1 with a total above zero (the last row of the last page was removed, or the address is old). The first-use empty state is only for a list with nothing in it. | "No tenants yet" was shown over a list of 50. | One more request in that case. |
| D70 | **A refusal is shown where the person is.** A refusal of an action that asks no question first (send or resend an invite from a row, the operator's resend, "Ask for another review", hiding the Get started list) is shown in place, beside what was pressed, in the API's words, and stays until the next press. Error toasts stay 8 seconds (others 3.5). After a refused People action the list is read again. | These sentences were only in a toast that left after 3.5 seconds. | None. |
| D71 | **The account lookup's answer is about one email.** The result is shown only while the email in the field is the one that was looked up, and its heading names it: "Account found for {email}" or "No account uses {email}". After a resend the row reads "Invited" with "A new invite was sent to {email} just now." and has no button; the lookup is not run again (it is a recorded action). A waiting or expired invite that cannot be sent again (`can_resend` false) has no button and says why: "No invite can be sent while the workspace is suspended. Reinstate it first." or "No invite can be sent: this person's data has been erased." | An answer that arrived after the field was edited sat beside another email, and "Resend invite" then acted on the wrong person. | None. |
| D72 | **A person who has not accepted is shown as the workspace typed them.** On People and the person page: the typed name and email only. A row or page with no typed name goes by the email. The person page has no Phone row and, in place of Erase, the sentence "This person has not accepted an invite to this workspace, so their data cannot be erased here. You can remove their access instead." The blocker `platform_operator` reads "They are a platform operator." | The screens showed an empty title, an empty Phone row and an empty list of reasons. | None. |
| D73 | **No fixed number of days in the invite dialog.** The line under the button reads "The invite can be used until the date shown on their row." The date itself is on the row and the person page (`invite_expires_at`). | The dialog said 7 days whatever `PP_INVITE_VALID_DAYS` was (D58 fixed the email only). | None. |
| D74 | **Removing a person who was never invited is its own question.** **Remove {name}?** "{name} was added but never invited, so nothing changes for them. Their records stay. You can restore them later, which sends them an invite." **Remove**, **Keep**. Toast "{name} removed". | "Remove access?" is wrong for someone who has none. | None. |
| D75 | **Counts are worded for one and for many, and a tile opens what it counts.** "1 admin", "1 property", "1 person", "1 workspace", also on the Counts tiles of the operator's workspace page ("1" over "Admin"). The Overview tiles "Agencies - {n} active" and "Private landlords - {n} active" open the list with `status=active`, which says "Active workspaces only." with **Show suspended too**. | A tile said 12 and the list it opened showed 13. | None. |
| D76 | **Dialogs and focus.** A dialog that holds typed text (invite, erase, every operator dialog) is not closed by a click outside it; Escape and its buttons still close it. A dialog opens with focus on the chosen radio button of a group, not the first. When the control that opened a dialog or menu is gone afterwards, focus goes to something that stays: the list on People, Operators and the Access card, the page heading after "Hide this", the decisions on the operator's workspace page, the page after the operator's phone menu closes. A message under a field, the form's own or the API's, goes as soon as that field is edited, in dialogs as on pages. | A slip of the thumb threw away a typed reason; a screen reader heard "Admin, not checked" over a form set to Staff; focus fell to the page body. | None. |
| D77 | **Approve never offers a dead end.** When the name on listings changes while the Approve dialog is open, the dialog says "The name is now: {new name}. Close this and open it again to approve it." and **Approve** is disabled. | The dialog went on showing the old name over a button that was refused every time. | None. |
| D78 | **A refused email address reads "Enter an email address" everywhere.** The API gives that one sentence for any address its validator refuses, in every form of the app and the public site. | The validator's own sentence ("The part after the @-sign is a special-use or reserved name") reached the person. | It no longer says what is wrong with the address. |
| D79 | **"You already have an agency called {name}" on `/start-agency`.** Shown above the form for each agency the person runs as an admin, with **Open**. It stops nobody from creating another; the limit of three stays (D3). | After a failed opening and a reload, the empty form invited a second agency by accident. | None. |
| D80 | **Focus after an action.** A button that was pressed has focus again when its request has settled and it is still there; when it has gone, focus goes to the message about it, or to what stays (D76), also after **Stay** in a refused Leave dialog. After leaving a workspace nothing more is asked of it: the person's own settings are not read again until a workspace is open. | A browser drops focus to the page body when a button is disabled while its request is sent; two background requests were refused after leaving the only workspace. | None. |
| D81 | **One wording when the last admin cannot go:** "An agency must keep at least one active admin.", whichever action is refused. | Remove access had its own sentence. | None. |
| D82 | **A role replaced by a role change is not "Access removed".** The row a change of role ended is left out of the Access card and of the State filter "Access removed", so nobody is offered **Restore access** on it. The history keeps the change. | Restoring it would undo a role change by the side door. | None. |
| D83 | **"Added" and "Invited" are different lines of the history.** A person added without an invite reads "Added"; the first invite that is really sent reads "Invited", and later ones "Invite resent". | The history said "Invited" on the day a person was only added, and "Invite resent" for their first invite. | Read from the audit rows that exist, so older rows read right too. |
| D84 | **A refusal about someone whose row has gone is still said**, above the list as "{name}: {reason}", until the person looks at another list. | The list was read again after the refusal and took the row, and the reason, with it. | None. |
| D85 | **A page number of any size is accepted in the address**: one above the largest the API takes goes to the last page (People and the operator's lists). | 99999999999 gave an error with a Retry that could never work. | None. |
| D86 | **`/start-workspace`** has a **Back** link, sends one request however often the button is pressed, and says beforehand under **Name shown on listings**: "Applicants see this instead of your name. Private landlord can be used straight away. We look at any other name, such as a business name, before your adverts are shown." | An owner learned of the review only on Home, after choosing a business name. | None. |
| D87 | **The app is told where the public site is**: `MeOut.public_site_url`, from `PP_PUBLIC_SITE_URL`. Empty means the app's own host, as in AWS, and links stay relative. In the `local` environment it is `http://localhost:3000` unless set. | The terms link is a path of the public site, which locally runs on another port, so it opened the app. | A local stack with the public site on another port sets the variable. |
| D88 | **Terms accepted after creation.** The admin of an agency with no acceptance recorded sees on Home "Please read and accept the terms of use" with **Accept**. It records the server's configured version, the time and the person, once, through `accept_agency_terms` (7.6), and audits `agency.accept_terms`. It blocks nothing, is not shown to staff, landlords or tenants, and not while the workspace is suspended (writes are refused then). | An agency an operator made (D34), and any older one, had nobody's acceptance. | An agency can be used without accepting; the operator's workspace page says "Terms: Not recorded". |
| D89 | **The console calls a home "Live" only when the public can see it.** `not_public` is worked out with `public_filter()`, the rule of D13, on the workspace page, in Reports, in the listing lookup and on the listing's page. When the public cannot see it the badge says why: "Taken down", "Not public: workspace suspended", "Not public: waiting for review" or "Not public: advertising refused"; the listing's page says it as a sentence. A take-down is said first. | The label read only the take-down mark, so a suspended agency's homes read "Live" beside a count of 0. | Operators who may read reports only learn the two states of the workspace behind a listing, and nothing else about it. |
| D90 | **Take down, Restore and Dismiss act once.** A second press sends nothing; if two requests arrive together only one dismisses and writes the activity row, and the other is refused with "There are no open reports for this listing". A question opened again never shows an earlier refusal. A click outside does not close Take down or Restore, and focus goes to the listing's page afterwards (D76). | A double press wrote two "Report dismissed" rows. | None. |
| D91 | **Very long unbroken words wrap** on the operator's workspace page, in the title of every dialog and on Home. | They pushed the page sideways. | None. |
| D92 | **A malformed workspace address is "Workspace not found"**, with no **Retry**. | It showed "Invalid request" and a Retry that could never work. | None. |
| D93 | **Creating an agency says what happened to the invite:** "Agency created. Invite sent to {email}." or, in the error tone, "Agency created, but the invite email to {email} was not sent. Send it again from Account lookup in a few minutes." | "Done. 0 emails sent." read as a failure: the count leaves out the invite the identity provider sends. | None. |
| D94 | **Activity rows about listings use words.** The target is the listing's headline while it is on the marketplace and its code after it has left; a take-down's reason is shown in words ("Misleading information"). The operator's note stays on the listing's page. | The row showed the code of the listing and of the reason. | None. |
| D95 | **Small rulings of the last re-test.** When an action succeeds and its button goes with the notice or card, focus goes to the page's main area (extends D80). Adding the same person again without an invite is audited but is no step of their history (extends D83). An invite or access that is no longer there reads "This invite or access is no longer there. It may have been cancelled or removed."; the same words answer an id of another workspace. |
| D96 | **Work accounts do not apply or ask to view (owner's decision, 2026-12-27).** An active agency admin or staff member of any agency, and a platform operator, is told to use a personal account and can sign out and come back to the same listing. The API refuses them with 403 and audits `work_account`. Landlords, self-managing landlords, tenants and applicants are not affected; applications already sent are kept. |

Recorded as known limits in the fix pass, with no change:

- **Typed names on rows removed without being accepted** stay with the row (section 11). No retention rule covers them, and a workspace cannot correct a typed name except by removing and adding the person.
- **The name on a new account** is the one the first inviting workspace typed, because it is given to the identity provider (section 10). Other workspaces read it only after the person accepts there.
- **The per-agency lock is held across the identity provider call** (D50), so a slow provider makes the next invite of the same workspace wait.
- **Look-alikes made with digits** ("Pr0perty Platform") pass the name rule of D55.
- **An edge access log** in front of the app still records the address of a request, with the exact email of the two searches that take one in the query string (section 12, D57).
- **The ten minutes of the operator's invite functions are fixed in the database** (`operator_add_admin`, `operator_resend_invite`); the workspace's own gap follows the setting.
- **The list pages still each read their page number and search from the address in their own code** (review L16). The tab strip, the pager, the move to the last page and the form messages are shared.
- **The advertising notice is for holders of `workspace.manage` only** (review open point 4). Staff and landlords who can publish learn that the workspace cannot advertise from the refusal when they press Publish.

## 4. User journeys

### 4.1 Agency founder

1. Reads `/for-letting-agents` on the public site and presses **Set up your agency**.
2. Signs up or signs in on the hosted page (email verified by code) and lands on `/start-agency`.
3. Fills in the form (D4) and presses **Create agency**. They are now the admin, on Home, with the "Get started" card and the notice "Your agency is waiting for review before it can advertise."
4. They complete the agency details, invite a colleague as Staff, add a landlord and a property, and prepare a listing as a draft. Publishing is refused with a plain reason until the review is done.
5. An operator looks at the agency and approves advertising. The founder gets the email "Your agency can now advertise" and publishes the listing.

### 4.2 Staff member

1. Receives an invite email (from the sign-in service with a temporary password if they are new; from the platform if they already have an account).
2. Signs in. If this is their first ever sign-in and the one invite waiting for them, it becomes active at once; in every other case they press **Accept** on the "You have been invited" notice (D51).
3. Works as today. In People they see the team, and can invite, resend, remove and restore landlords and tenants, but not team members.
4. If they change job they press **Leave this agency** on their Profile.

### 4.3 Landlord

1. Is added by the agency in People (or with a property), with or without an invite.
2. If invited, signs in (and, if they already had an account, presses **Accept**, D51) and sees their properties. If they already managed their own properties in a self-managed workspace, Profile lists both workspaces with the role in each and they switch between them.
3. If their invite ran out, the agency sees "Invite expired" and presses **Resend**.

### 4.4 Tenant

1. Is invited when the agency makes the tenancy active (unchanged).
2. Appears on the Tenants tab as Invited, then Active once they sign in for the first time, or accept if they already had an account (D51).
3. If they lost the email, the agency presses **Resend** on their row, or **Resend all pending** after a batch of tenancies.

### 4.5 Operator

1. Is made an operator by another operator on the Operators page (the first one by command).
2. Lands on **Overview**, sees "3 waiting to advertise", and opens the queue.
3. Opens an agency, reads its details and stated schemes, sees no other workspace uses the same name, and presses **Approve advertising** with a reason. Or presses **Refuse** with a reason the agency will read.
4. Follows a report to a listing, then to its workspace, sees several reported listings and **suspends** the workspace with a reason. Its listings leave the site at once and its people can only read.
5. Gets a message that an agency's only admin has left: opens the agency, presses **Invite an admin**, and gives the new admin's email and a reason.
6. Gets "I was invited but cannot get in": opens **Accounts**, types the email, sees "Invite expired" for that workspace and presses **Resend invite**.
7. Reads **Activity** to see what the other operators did this week.

## 5. States

### 5.1 Workspace status

| State | Meaning | Moves |
|---|---|---|
| `active` | Normal. | To `suspended` by an operator. |
| `suspended` | Listings are off the public site; members can sign in and read; every write is refused. | To `active` by an operator (reinstate). |

### 5.2 Advertising status

| State | Shown to the workspace as | Moves |
|---|---|---|
| `waiting` | "Waiting for review" | To `approved` or `refused` by an operator. |
| `approved` | "Can advertise" | To `refused` by an operator (withdrawn). To `waiting` when the name shown on listings changes (D11). |
| `refused` | "Cannot advertise" with the reason | To `waiting` when the workspace presses **Ask for another review**, or changes the name shown on listings. To `approved` by an operator. |

A listing is public when: the listing is published, it is not taken down, the workspace is `active`, and the workspace is `approved`.

### 5.3 Invite and access states

Stored as `memberships.status` (`pending`, `active`, `removed`) and `memberships.invite_sent_at`.

| State | Stored as | Actions on the row |
|---|---|---|
| Not invited | `pending`, no `invite_sent_at` | Send invite, Remove |
| Invited | `pending`, sent within 7 days | Resend, Cancel invite |
| Invite expired | `pending`, sent more than 7 days ago | Resend, Cancel invite |
| Active | `active` | Remove access; Make admin or Make staff (team rows) |
| Access removed | `removed` | Restore |

Moves: invite (none to Invited, or Not invited when added without an invite); send or resend (to Invited, new 7 days); Accept, or a first ever sign-in with exactly one invite waiting (Invited to Active, D51); time (Invited to Invite expired); cancel or remove (any to Access removed); restore (Access removed to Invited).

## 6. Who can do what

### 6.1 Permissions

New keys continue after 49 (see D44 for renumbering).

| Id | Key | Held by | Allows |
|---|---|---|---|
| 18 (existing) | `workspace.manage` | `owner_landlord`, and now `agency_admin` | Edit the workspace's details; see the checklist; ask for another review |
| 50 | `people.manage` | `agency_admin`, `agency_staff`, `owner_landlord` | Invite landlords; resend, remove and restore landlords and tenants |
| 51 | `platform.workspaces.view` | `platform_operator` | Overview, workspace list and workspace page |
| 52 | `platform.workspaces.manage` | `platform_operator` | Approve or refuse advertising, suspend, reinstate, invite an admin, create an agency |
| 53 | `platform.operators.manage` | `platform_operator` | See, add and remove operators |
| 54 | `platform.activity.view` | `platform_operator` | Operator activity |
| 55 | `platform.accounts.lookup` | `platform_operator` | Account lookup and its resend |

Unchanged and used here: `staff.view` (Team tab), `staff.invite`, `staff.remove` (team rows, admins only), `people.view` (Landlords and Tenants tabs, the person page).

### 6.2 What each role sees

| Area | Admin | Staff | Landlord | Tenant | Owner (self-managed) | Operator |
|---|---|---|---|---|---|---|
| People: Team tab | See and manage | See | - | - | No tab (there is no team) | - |
| People: Landlords tab | See and manage | See and manage | - | - | See; resend, remove, restore (joint landlords are added from a property) | - |
| People: Tenants tab | See and manage | See and manage | - | - | See and manage | - |
| Person page with access and history | Yes | Yes | - | - | Yes | - |
| Agency settings | Edit | - | - | - | Edit own workspace's two names | - |
| Get started | Yes | - | - | - | Yes (three steps) | - |
| Profile: your workspaces, pending invites | Yes | Yes | Yes | Yes | Yes | Yes |
| Leave | Yes, unless the last admin | Yes | - | - | - | - |
| Suspended banner | Yes | Yes | Yes | Yes | Yes | - |
| Operator console | - | - | - | - | - | By permission key |

"Manage" on a tab means invite (not on Tenants), resend, cancel, remove and restore; on Team also Make admin and Make staff.

## 7. Data model

Migration `0024_agency_onboarding` (see D44); `0025_listing_state_and_terms` adds the two functions of D88 and D89 and changes no table, grant or policy. Every statement is a single SQL statement in the `UPGRADE` and `DOWNGRADE` lists, as in earlier migrations. Backfills that touch a table with forced row-level security lift it for that statement and put it back, as migration 0011 does.

### 7.1 `agencies` (changed)

New columns:

- `status text NOT NULL DEFAULT 'active'`, one of `active`, `suspended`.
- `advertising_status text NOT NULL DEFAULT 'approved'`, one of `waiting`, `approved`, `refused` (D12).
- `advertising_note text NOT NULL DEFAULT ''` and `suspension_note text NOT NULL DEFAULT ''`, each at most 500 characters: the operator's reason for the current refusal or suspension, shown to the workspace's admins. Emptied when the state ends.
- `contact_email text NOT NULL DEFAULT ''` (at most 320), `contact_phone text NOT NULL DEFAULT ''` (at most 30), `office_address text NOT NULL DEFAULT ''` (at most 200), `office_postcode text NOT NULL DEFAULT ''` (at most 10).
- `redress_scheme text`, null or one of `tpo`, `property_redress`, `other`; `redress_number text NOT NULL DEFAULT ''` (at most 40).
- `cmp_state text NOT NULL DEFAULT 'not_recorded'`, one of `not_recorded`, `member`, `no_client_money`; `cmp_scheme text`, null or one of `client_money_protect`, `money_shield`, `propertymark`, `rics`, `safeagent`, `ukala`, `other`; `cmp_number text NOT NULL DEFAULT ''` (at most 40).
- `fees_url text NOT NULL DEFAULT ''` (at most 300).
- `terms_version text`, `terms_accepted_at timestamptz`, `terms_accepted_by uuid REFERENCES users (id)`.
- `created_by uuid REFERENCES users (id)`: the person who created it through sign-up (null for older rows and for agencies an operator created).
- `checklist_dismissed_at timestamptz`.

Constraints: `agencies_cmp_scheme` (`cmp_scheme` is set exactly when `cmp_state = 'member'`), `agencies_stated_agency_only` (a self-managed row has no scheme details and no fees link), `agencies_terms` (version and time are set together).

Grants and policies:

- `GRANT UPDATE` to the runtime role on the contact, office, scheme, fees and `checklist_dismissed_at` columns (it already has `name` and `public_label`). **Never** on `status`, `advertising_status`, the two notes, the terms columns or `created_by`. The terms columns are written only by `create_agency` at sign-up and by `accept_agency_terms` (7.6, D88), which never overwrites an acceptance.
- New policy `agencies_agency_update` for the runtime role: `id` is the scoped agency and `kind = 'agency'`. The existing `agencies_self_managed_update` is unchanged. The permission (`workspace.manage`) is checked by the app, as for every agency table.
- New policy `agencies_owner_update` for the owner role (used only inside the functions of 7.6).

Triggers:

- `agencies_label_review` (before update, when `public_label` changes): sets `advertising_status` to `approved` if the row is self-managed and the new name is "Private landlord" (compared trimmed, without case), otherwise to `waiting`; empties `advertising_note` (D11).
- `agencies_advertiser_sync` (after insert or update): writes the workspace's row in `marketplace_advertisers` (7.2). A `SECURITY DEFINER` trigger function, so it also runs for rows written by the runtime role.

### 7.2 `marketplace_advertisers` (new, public data, no row-level security)

One row per workspace, written only by the trigger: `agency_id uuid PRIMARY KEY REFERENCES agencies (id)`, `live boolean NOT NULL` (true when `status = 'active'` and `advertising_status = 'approved'`), `is_agent boolean NOT NULL` (`kind = 'agency'`), `redress_scheme`, `redress_number`, `cmp_state`, `cmp_scheme`, `cmp_number`, `fees_url` (copies), `updated_at`. The runtime role gets `SELECT` only. The migration fills it for every existing workspace. It holds nothing that the public listing page does not show.

### 7.3 `memberships` (changed)

- `invite_sent_at timestamptz DEFAULT now()` (nullable): when the latest invite was sent; null means "added, not invited" (D24). Backfill: now for pending rows (existing pending invites get a fresh 7 days at release), `created_at` for the rest.
- `status_changed_at timestamptz NOT NULL DEFAULT now()`, set by the trigger `memberships_status_changed` whenever `status` changes. Backfill: `updated_at`.
- New policy `memberships_owner_update` for the owner role (functions of 7.6).

- `accepted_at timestamptz` (nullable): the first time the row became active (D47, D48). Set by the trigger `memberships_accepted` on any insert or update that makes a row active, whatever the path. Backfill: `created_at` for rows that are not pending, null for pending rows.
- `invite_full_name text NOT NULL DEFAULT ''` (at most 200) and `invite_email text NOT NULL DEFAULT ''` (at most 320): what the workspace typed, kept while the row has never been accepted and emptied by the same trigger once it has (D47). Backfill for pending rows: the account's name and email, which is what those rows showed before.

`activate_pending` (Accept, and sign-in in the one case of D51) activates only rows with `invite_sent_at` within the last `invite_valid_days`, in workspaces that are not suspended (D45); it can be limited to one membership.

### 7.4 `users` and `platform_operators` (changed)

- `users.last_login_at timestamptz`: set at every successful sign-in. Backfill: the latest allowed `auth.login` audit row of each person. Emptied when the person's data is erased.
- No new column: a person added without an invite whom the platform has never seen has `cognito_sub` set to `unlinked:` and a random id, and an empty name (D49). Nobody can sign in as that value. The first real invite, or the person's own first sign-in with the same verified email, puts the real subject there.
- `platform_operators.granted_by_user_id uuid REFERENCES users (id)`: the operator who added this one in the console (null for the command, which keeps its `created_by` text).

### 7.5 `operator_actions` (new, operator-only history)

`id uuid PRIMARY KEY`, `action text NOT NULL` (one of `workspace.create`, `advertising.approve`, `advertising.refuse`, `workspace.suspend`, `workspace.reinstate`, `workspace.admin_invite`, `operator.grant`, `operator.revoke`), `agency_id uuid REFERENCES agencies (id)`, `target_user_id uuid REFERENCES users (id)`, `operator_user_id uuid NOT NULL REFERENCES users (id)`, `reason text NOT NULL` (10 to 500 characters), `created_at timestamptz NOT NULL DEFAULT now()`; a check that at least one of `agency_id` and `target_user_id` is set; index on `(agency_id, created_at DESC)`.

Row-level security is enabled and forced with a single policy for the owner role. **The runtime role has no grant on this table at all**: it is read and written only inside the functions of 7.6.

### 7.6 Functions

All are `SECURITY DEFINER` with `SET search_path = pg_catalog, public, pg_temp`; `EXECUTE` is revoked from `PUBLIC` and granted to the runtime role. Refusals are raised with SQLSTATE `P0001` and a fixed word the service maps to a message. Functions that read return `jsonb` (one object, or an object with `items` and `total`), which the service turns into the shapes of section 8. `operator_check()` and the internal helper `operator_workspace_row(agencies)`, which builds one workspace's row for the list and the page, are not granted to the runtime role. New owner-role read policies make the counts possible: `properties_owner_select`, `tenancies_owner_select`, and `audit_log_owner_select` (rows **without** an agency only).

For the workspace's own people:

- `create_agency(p_user uuid, p_name text, p_label text, p_details jsonb, p_terms_version text) RETURNS TABLE (agency_id uuid, membership_id uuid)`: only for the scoped user; takes a per-user advisory lock; refuses the fourth agency (`agency_limit`); inserts the agency as `waiting` with a random slug and the caller's active `agency_admin` membership.
- `create_self_managed_workspace(...)` is replaced: it now sets `advertising_status` from the name (D9).
- `request_advertising_review(p_agency uuid)`: only for the scoped agency; `refused` to `waiting`; otherwise `not_refused`.
- `accept_agency_terms(p_version text) RETURNS boolean` (migration 0025, D88): takes the agency and the person from the scoped session, not from parameters; the person must hold an active, accepted `agency_admin` membership there; fills the three terms columns only when no acceptance is recorded (true), and otherwise changes nothing (false); `workspace_suspended` in a suspended agency.
- `published_listing_agency(p_slug text)` is replaced: it also requires a live row in `marketplace_advertisers`.
- `agencies_for_reminders() RETURNS SETOF uuid`: the active workspaces (D14).
- `person_other_agency_membership(p_user uuid)` (existing, replaced): the erasure blocker `other_agency`. It now counts an active or pending membership in another workspace only when `accepted_at` is set (D60).
- `person_remove_unaccepted_elsewhere(p_user uuid)` (D60): sets to `removed` the pending memberships of the person in other workspaces that were never accepted. It needs an agency scope, works only for a person whose `erased_at` is set (so only inside the transaction that has just erased them) and never touches the caller's own workspace. It returns nothing.
- `workspace_person_accepted(p_agency uuid, p_user uuid) RETURNS boolean`, `workspace_person_name(p_agency uuid, p_user uuid) RETURNS text` and `workspace_person_email(p_agency uuid, p_user uuid) RETURNS text` (D47): **invoker rights** (not `SECURITY DEFINER`), so they read `memberships` through the caller's row-level security. The name and email are the account's once the person has accepted in that workspace, and otherwise the latest values typed there. Every list and page of a workspace reads a person's name and email through them.

For operators (each starts with `operator_check()`, which raises `insufficient_privilege` unless the scoped user is in `platform_operators`):

- `operator_overview() RETURNS jsonb`: the counts of D35.
- `operator_workspaces(p_q, p_kind, p_status, p_advertising, p_created_days, p_limit, p_offset)`: one row per workspace with name, name on listings, owner's name (self-managed), kind, both statuses, created date, counts (active admins, active staff, properties, active tenancies, live listings), the last team sign-in and the total. `p_q` matches either name in part, or the exact email of an admin or owner.
- `operator_workspace(p_id uuid) RETURNS jsonb`: the row above plus the details of 7.1, the number of other workspaces with the same name on listings (compared on the folded name of D55, never counting "Private landlord"), the admins or owner (user id, name, email, role, state) and the workspace's `operator_actions` with operator names.
- `operator_workspace_states(p_agencies uuid[]) RETURNS jsonb` (migration 0025, D89): workspace id to its `status` and `advertising_status`, nothing else.
- `operator_workspace_action(p_id uuid, p_action text, p_reason text, p_label text) RETURNS uuid`: locks the row; `approve`, `refuse`, `suspend`, `reinstate`; refuses a move that changes nothing (`no_change`) and an approval whose `p_label` is not the current name (`stale_state`); sets or empties the notes; inserts the history row and returns its id.
- `operator_create_agency(p_name text, p_label text, p_reason text)`: a `waiting` agency with no members and its history row.
- `operator_add_admin(p_agency uuid, p_user uuid, p_reason text, p_full_name text, p_email text)`: takes the per-agency advisory lock first, then reads the agency row `FOR SHARE` (the order the app uses, D50). Agencies only (`not_agency`), not suspended (`workspace_suspended`, D54), and never a target who is a platform operator (`operator_target`, D52). An active admin is refused (`already_admin`), and so is a person whose admin invite here was sent in the last 10 minutes (`too_soon`, D53). The typed name and email are kept on the row until the person accepts (D47). An **active staff member is switched to an active admin at once** (they are already a known member; they are emailed). Anyone else gets a pending `agency_admin` membership with `invite_sent_at = now()`. Returns the membership id, whether it is active, and the history row id.
- `operator_account(p_user uuid)`: the person's memberships (membership id, workspace id, name as that role sees it, kind, workspace status, role, status, `invite_sent_at`, `status_changed_at`).
- `operator_resend_invite(p_membership uuid)`: a pending, already invited membership gets `invite_sent_at = now()`; returns the user id; otherwise `not_pending`, `workspace_suspended` when the workspace is suspended (D54), or `too_soon` when an invite was sent in the last 10 minutes.
- `operator_grant(p_user uuid, p_reason text)` and `operator_revoke(p_user uuid, p_reason text)`: under one advisory lock; refuse `already_operator`, `not_operator`, `self` and `last_operator`; granting also refuses a person who does not exist or whose data was erased (`no_account`).
- `operator_activity(p_action text, p_operator uuid, p_limit int, p_offset int)`: the audit rows without an agency whose action is one of the operator actions, with the operator's name, a label for the target (workspace name, listing slug, or operator's name), the reason from `operator_actions` (joined by the `action_id` in the audit metadata) or the reason code of a listing action, and the total. The page is cut before the look-ups, and the ids the audit log keeps as text are compared as `uuid` behind a guard.

### 7.7 Audit actions

With the workspace as `agency_id` (written in the workspace's scope): `agency.create`, `workspace.update` (existing; metadata is the list of changed field names), `workspace.review_request`, `member.invite` (existing; metadata gains `sent: true|false` and `added: true|false`, true for a new row or a removed row brought back, D49), `member.resend_invite` (existing), `member.resend_pending` (metadata: `group`, `sent_count`, `skipped`, `failed`), `member.remove` (existing), `member.restore`, `member.role_change` (the target is the membership that ended; metadata: `from`, `to` and `membership_id`, the new membership), `member.leave`, `membership.activate` (existing).

With no agency (operator actions; `actor_user_id` is the operator; metadata holds `action_id` and never text): `operator.workspace_create`, `operator.advertising_approve`, `operator.advertising_refuse`, `operator.workspace_suspend`, `operator.workspace_reinstate`, `operator.admin_invite` (target type `agency`); `operator.grant`, `operator.revoke` (target type `user`; the same actions the commands write); `operator.account_lookup` (target type `user` with the id, or no target and `{"found": false}`); `operator.invite_resend` (target type `membership`).

## 8. API

All unsafe methods on cookie sessions need the `X-CSRF-Token` header, as today. Errors are `application/problem+json`.

### 8.1 Workspace people

| Method and path | Permission | Answer | Main refusals |
|---|---|---|---|
| `POST /api/v1/agencies` | Signed in (no membership needed) | 201 `WorkspaceCreatedOut` | 422 per field; 409 `agency-limit`; 429 |
| `GET /api/v1/workspaces/current` | Any member (existing) | `WorkspaceOut`, now with `status`, `advertising_status` and, for holders of `workspace.manage`, `details` | - |
| `PATCH /api/v1/workspaces/current` | `workspace.manage` | `WorkspaceOut` | 400 scheme or contact fields sent for a self-managed workspace; 422 per field |
| `POST /api/v1/workspaces/current/advertising-review` | `workspace.manage` | `WorkspaceOut` | 409 unless `refused` |
| `POST /api/v1/workspaces/current/terms` (no body) | `workspace.manage` | `WorkspaceOut` | 400 self-managed; 200 with nothing changed when already accepted (D88) |
| `GET /api/v1/workspaces/current/getting-started` | `workspace.manage` | `GettingStartedOut` | - |
| `POST /api/v1/workspaces/current/getting-started/dismiss` | `workspace.manage` | 204 | - |
| `GET /api/v1/people?group=&q=&state=&page=` | `people.view`; `group=team` needs `staff.view` | `PeoplePageOut` | 403; 422 (`q` shorter than 2) |
| `GET /api/v1/people/{user_id}` | `people.view` (existing) | `PersonOut`, now with `access` and `history` | 404 |
| `POST /api/v1/members/invite` | `staff.invite` or `people.manage`, then by role (D27) | 201 `InvitedMemberOut` (`MemberOut` with `state` and `email_sent`, D63) | 403 role not allowed for the caller; 409 already on the team in the other role; 409 daily cap; 409 "This email can't be invited right now" (existing); 422 |
| `POST /api/v1/members/{id}/resend-invite` | By the row's role (D27) | 200 `InviteSentOut` (`email_sent`, D63) | 404; 409 not pending; 409 sent in the last 10 minutes; 409 daily cap |
| `POST /api/v1/members/resend-pending` | By group (D27) | `ResendPendingOut` | 403 |
| `DELETE /api/v1/members/{id}` (optional `?expect=pending`, D62) | By the row's role | 204 | 404; 409 last admin (existing); 409 with `expect=pending` when the person has accepted; 422 any other `expect` |
| `POST /api/v1/members/{id}/restore` | By the row's role | `InvitedMemberOut` (D63) | 404; 409 not removed; 409 erased person; 409 daily cap |
| `POST /api/v1/members/{id}/role` | `staff.invite` and `staff.remove` | `MemberOut` (the new membership) | 404; 409 not an active team member; 409 already that role; 409 last admin |
| `POST /api/v1/members/leave` (body `LeaveIn`, D61) | Any team member | 204 | 409 the workspace named is not the open one; 409 not a team role; 409 last admin; 422 no body |
| `GET /api/v1/auth/me` | Signed in (existing) | `MeOut`, memberships now carry `agency_status` and `advertising_status`; new `pending_invites` | - |
| `POST /api/v1/auth/me/invites/accept` | Signed in | 204 | Optional body `{membership_id}` accepts that one invite (D51); no body accepts every waiting invite. 404 "invite not found" when the id is not an invite waiting for the caller; 409 `workspace-suspended` when the invite asked for, or the only invite waiting, is into a suspended workspace (D45) |

Shapes (new or changed fields):

- `AgencyIn`: `name`, `public_label`, `contact_email`, `contact_phone`, `office_postcode` (required); `office_address`, `redress_scheme`, `redress_number`, `cmp_state` (default `not_recorded`), `cmp_scheme`, `cmp_number`, `fees_url` (optional); `accept_terms` (must be `true`).
- `WorkspaceOut`: `id`, `name`, `kind`, `public_label`, `status`, `advertising_status`, `details: WorkspaceDetailsOut | null`.
- `WorkspaceDetailsOut`: `advertising_note`, `suspension_note`, `contact_email`, `contact_phone`, `office_address`, `office_postcode`, `redress_scheme`, `redress_number`, `cmp_state`, `cmp_scheme`, `cmp_number`, `fees_url`, `terms_accepted_at`.
- `WorkspaceUpdate`: any of `name`, `public_label` and the contact, office, scheme and fees fields; at least one. The name rules of D3 apply to both names in both kinds of workspace.
- `GettingStartedOut`: `dismissed: bool`, `steps: [{key, done}]` with keys `details`, `team`, `landlord`, `property`, `tenancy`, `listing` (agency) or `property`, `tenancy`, `listing` (self-managed).
- `PeoplePageOut`: `items: PeopleRowOut[]`, `page`, `total`, `total_pages`, `pending` (people in this group who are Invited or Invite expired). 50 a page, by name.
- `PeopleRowOut`: `membership_id`, `user_id`, `full_name`, `email`, `role`, `state` (`not_invited`, `invited`, `invite_expired`, `active`, `removed`), `invited_at`, `invite_expires_at`, `since` (date of the current state), `properties` (landlords), `tenancies` (tenants), `is_you`.
- `InviteIn`: existing `email`, `full_name`, `role`, plus `send_invite: bool = true` (false only with `landlord`).
- `ResendPendingIn`: `group`. `ResendPendingOut`: `sent`, `skipped`, `failed`.
- `RoleChangeIn`: `role` (`agency_admin` or `agency_staff`).
- `PersonOut` gains `access: [{membership_id, role, state, invited_at, invite_expires_at, since}]` and `history: [{at, action, role, by_name}]` (newest first, at most 50): `action` is the audit action and `role` is the new role of a role change; the app turns them into the words of 9.5. An admin added by an operator has no workspace-scoped audit row, so their history starts at "Joined".
- `MemberOut` gains `state`, `invited_at` and `invite_expires_at`. `InvitedMemberOut` is `MemberOut` with `email_sent: bool`; `InviteSentOut` is `{email_sent: bool}` (D63). `LeaveIn`: `workspace_id` (D61).
- `MeOut.pending_invites: [{membership_id, agency_name, agency_kind, role, invited_at, expires_at, agency_status}]` (`agency_status` is `active` or `suspended`, D45); `MeOut.support_email` (null when no address is set, D42); `MeOut.public_site_url` (null when the public site is on the app's own host, D87). Since D51 the list is no longer empty after most sign-ins: it holds every invite a returning person has not accepted yet.
- `AcceptInvitesIn`: `membership_id` (optional).
- The person page's `erase_blockers` may hold `platform_operator` (D48). `other_agency` is there only for access the person accepted in another workspace (D60). For a person who has never accepted in the workspace, `full_name` and `email` are the typed values, `phone` is null, `can_erase` is false and `erase_blockers` is empty (D47).

A step is done when: `details`, the contact email, phone and office postcode are filled, a redress scheme is recorded, client money protection is not "not recorded" and a fees link is recorded; `team`, a second team member exists (not removed); `landlord`, a landlord exists (not removed); `property`, a property exists; `tenancy`, a tenancy has been made active; `listing`, a listing has been published.

### 8.2 Public

`GET /api/v1/public/marketplace/listings/{slug}` gains `advertiser: {is_agent, redress_scheme, redress_number, cmp_state, cmp_scheme, cmp_number, fees_url}`. For a private landlord `is_agent` is false and the rest are empty. Every public read (search, listing, locations, areas, sitemap, report target) excludes listings whose advertiser is not live.

### 8.3 Operator

All under `/api/v1/operator`, through `require_operator(key)`.

| Method and path | Permission key | Answer | Main refusals |
|---|---|---|---|
| `GET /overview` | `platform.workspaces.view` | `OverviewOut` | - |
| `GET /workspaces?q=&kind=&status=&advertising=&created_days=&page=` | `platform.workspaces.view` | `OperatorWorkspacesOut` | 422 |
| `GET /workspaces/{workspace_id}` | `platform.workspaces.view` | `OperatorWorkspaceOut` | 404 |
| `POST /workspaces` | `platform.workspaces.manage` | 201 `OperatorActionOut` | 422; 409 "This email can't be invited right now"; 409 the admin is a platform operator (D52) |
| `POST /workspaces/{workspace_id}/advertising` | `platform.workspaces.manage` | `OperatorActionOut` | 404; 409 `no-change`; 409 `out-of-date`; 409 refusing a workspace that advertises as "Private landlord" (D46) |
| `POST /workspaces/{workspace_id}/suspend` | `platform.workspaces.manage` | `OperatorActionOut` | 404; 409 `no-change` |
| `POST /workspaces/{workspace_id}/reinstate` | `platform.workspaces.manage` | `OperatorActionOut` | 404; 409 `no-change` |
| `POST /workspaces/{workspace_id}/admins` | `platform.workspaces.manage` | `OperatorActionOut` | 404; 409 already an admin; 409 not an agency; 409 a platform operator (D52); 409 sent in the last 10 minutes (D53); 409 suspended (D54) |
| `GET /operators` | `platform.operators.manage` | `OperatorOut[]` | - |
| `POST /operators` | `platform.operators.manage` | 201 `OperatorOut[]` | 409 no account with this email; 409 already an operator; 409 erased |
| `POST /operators/{user_id}/remove` | `platform.operators.manage` | `OperatorOut[]` | 409 yourself; 409 last operator; 404 |
| `GET /activity?action=&operator=&page=` | `platform.activity.view` | `ActivityOut` | 422 |
| `POST /accounts/lookup` | `platform.accounts.lookup` | `AccountOut` | 429; 422 |
| `POST /memberships/{membership_id}/resend-invite` | `platform.accounts.lookup` | 200 `InviteSentOut` (`email_sent`, D63) | 409 not waiting for an invite; 409 sent in the last 10 minutes; 409 suspended (D54) |

Shapes:

- `OverviewOut`: `agencies: {active, suspended}`, `landlords: {active, suspended}`, `waiting_to_advertise`, `open_report_listings`, `new_7_days`, `new_30_days`.
- `OperatorWorkspaceRowOut`: `id`, `name`, `public_label`, `owner_name`, `kind`, `status`, `advertising_status`, `created_at`, `admins`, `staff`, `properties`, `active_tenancies`, `live_listings`, `last_team_sign_in`. `OperatorWorkspacesOut`: `items`, `page`, `total`, `total_pages` (25 a page; newest first, or oldest first when `advertising=waiting`). `created_days` is 7 or 30.
- `OperatorWorkspaceOut`: the row, the fields of `WorkspaceDetailsOut`, `same_name_workspaces`, `people: [{user_id, full_name, email, role, state}]`, `listings: [{slug, headline, town, hidden, not_public}]` (`not_public`: null, `taken_down`, `suspended`, `waiting` or `refused`, D89; the reports queue, the listing lookup and the listing's page carry it too) (at most 50, newest first), `history: [{id, action, reason, operator_name, created_at}]`.
- `ReasonIn`: `reason` (10 to 500). `AdvertisingIn`: `decision` (`approve`, `refuse`), `reason`, `public_label` (the name the operator was shown). `AdminInviteIn`: `email`, `full_name`, `reason`. `OperatorAgencyIn`: `name`, `public_label`, `admin_email`, `admin_full_name`, `reason`.
- `OperatorActionOut`: `workspace: OperatorWorkspaceOut`, `emails_sent`, `emails_failed`, `invite_email_sent` (D63: whether the invite email to the new admin really went, for "Invite an admin" and "Create an agency"; null for every other action and for a staff member made an admin at once).
- `OperatorOut`: `user_id`, `full_name`, `email`, `granted_at`, `granted_by` (an operator's name, or "Command line"), `is_you`. `OperatorAddIn`: `email`, `reason`.
- `ActivityOut`: `items: [{id, at, action, operator_name, target_type, target_id, target_label, reason}]`, `page`, `total`, `total_pages` (50 a page).
- `AccountLookupIn`: `email`. `AccountOut`: `found` (when false the rest are empty), and when found `user_id`, `full_name`, `last_sign_in_at`, `erased`, `memberships: [{membership_id, workspace_id, workspace_name, workspace_kind, workspace_status, role, state, invited_at, invite_expires_at, since, can_resend}]`.

### 8.3a As built: where the API differs from the tables above

Found while the backend was built (tasks B-6 to B-10). The tables above are the design; these
lines are what the API does.

- **Two names.** The activity feed already has a shape called `ActivityOut`, and two other
  modules a `ReasonIn`. The operator's shapes are therefore `OperatorActivityOut` (items:
  `OperatorActivityItemOut`) and `OperatorReasonIn`. Their fields are as written above.
- **Activity targets.** `target_type` is `workspace`, `listing`, `user`, `membership` or
  null. For a listing, `target_id` is its slug (what the operator's listing page opens
  with), not its internal id. `operator_name` is null for an action taken by command.
- **Restore** is also refused with 409 "An invite was sent to this person in the last 10
  minutes." when the row's last invite is that recent, and so is inviting again a person
  whose invite was cancelled inside those 10 minutes (so cancel and invite cannot be used
  to send one person email after email). Adding them back without an invite is allowed.
- **Inviting the same waiting person again** from the invite form inside 10 minutes sends
  nothing: the answer is still 201 with the same row, and `email_sent` is false (D63).
- **`POST /api/v1/members/invite` in a self-managed workspace** answers 403 "Add a joint
  landlord from the property's page. Tenants are invited with their tenancy." (9.4 has no
  Invite button there; the route now agrees). The owner can still resend, remove and
  restore.
- **Search boxes** (`GET /people`, `GET /operator/workspaces`): the text is trimmed first;
  fewer than 2 characters is 422 "Type at least 2 characters to search" on `q`.
- **Accept** opens the accepted workspace when the session had none open, and lists every
  accepted workspace in `new_memberships`.
- **Operator resend** into a suspended workspace is refused (D54; as first built it was
  allowed and `can_resend` stayed true). An erased person's row answers 409 "This membership
  is not waiting for an invite."
- **Operator history** (`operator_actions`) is ordered by the wall clock, so "Workspace
  created" always comes before "Admin invited" for an agency the operator made.
- **Erasure** also empties `users.last_login_at`.

After the security review (D47 to D59):

- **Response shapes were unchanged by the security review** except for two additions: the
  person page's `erase_blockers` may hold `platform_operator`, and
  `POST /api/v1/auth/me/invites/accept` takes an optional body `{membership_id}`. What
  changed is the content: names, emails and phones of people who have not accepted (D47).
  The fix pass then changed four answers and two requests (D61 to D63): see the tables above.
- **`MemberOut` from an invite** carries the typed name and email. The `user_id` in it is
  still the person's id; it says nothing about whether the email had an account.
- **A person with no membership row at all in the workspace** (for example a landlord
  linked to a property whose membership was never made) is shown with an empty name
  wherever the workspace reads a name through the functions of D47.
- **Tenancy activation** invites a tenant who is listed in the workspace but has never
  accepted there (a landlord added without an invite who is now a tenant) in place of
  giving access directly; the answer's `invited` count includes them.
- **Direct grants** (`grant_membership`, used by tenancy activation and applications)
  refuse any role but applicant for a person who has not accepted in the workspace.
- **The pending invites screen** shows after sign-in whenever `pending_invites` is not
  empty, which now includes every returning person with a new invite (D51).

After the fix pass (D60 to D77):

- **Leave** needs its body: a request with none is 422 (D61).
- **Both resend routes answer 200 with a body** where they answered 204 (D63). A client
  that only checked for success is not affected.
- **`email_sent` is false** when the invite form is used again for the same waiting person
  inside 10 minutes, when the person already has the access, when a landlord is added
  without an invite, and when the email could not be handed to the sender. The row is made
  or kept in each case.
- **Erasure** removes, in the same transaction, the rows other workspaces made for the
  person that the person never accepted (D60). The audit row of the erasure is unchanged.

### 8.4 Messages, verbatim

- 409 on any write in a suspended workspace (type `workspace-suspended`): "This workspace is suspended. You can read your records but cannot change anything."
- 409 on publish (type `advertising-not-switched-on`): "Your agency is waiting for review before it can advertise. Your listing is saved as a draft." (agency, waiting); "The name shown on your listings is waiting for review. Your listing is saved as a draft. To publish now, change the name back to Private landlord." (self-managed, waiting); "This workspace cannot advertise at the moment. Open settings to see why." (refused).
- 409 `agency-limit`: "You have already set up 3 agencies with this account. Contact support if you need another."
- 409 invites: "Your workspace has invited or added the most people allowed in one day. Try again tomorrow." (D49); "An invite was sent to this person in the last 10 minutes."; "This person is already on the team. Change their role instead."; "This person's data has been erased, so their access cannot be restored."; "Only access that was removed can be restored."
- 409 roles: "An agency must keep at least one active admin." (existing rule, this wording on the new routes); "Only an active team member's role can be changed."; "This person already has that role."; "Only team members can leave. Ask the agency to remove your access."; "You are now in a different workspace. Reload the page and try again." (leave, D61).
- 409 cancelling an invite (D62): "This person has already accepted. Use Remove access."
- 409 accepting an invite (type `workspace-suspended`, D45): "This workspace is suspended, so the invite cannot be accepted yet. You can accept it once the workspace is reinstated."
- 409 review: "Your agency is not waiting on a decision you can ask about."
- 400 on `POST /api/v1/workspaces/current/terms` for a self-managed workspace: "Only an agency accepts the terms here".
- 400 on `PATCH /api/v1/workspaces/current` for a self-managed workspace: "Only an agency has contact and scheme details".
- 409 operator: "Nothing to change: the workspace is already in that state." (`no-change`); "The name shown on listings changed while you were reading. Reload and look again." (`out-of-date`); "This person is already an admin of this agency."; "Only an agency can be given an admin."; "No account uses this email. The person must sign in once first."; "This person is already an operator."; "You cannot remove yourself."; "The last operator cannot be removed."; "This membership is not waiting for an invite."; "This workspace advertises as Private landlord, which needs no review, so there is nothing to refuse. Suspend the workspace if it must stop advertising." (D46); "A platform operator cannot be made an admin of an agency from the console. The agency's own admin can invite them." (D52); "An invite was sent to this person in the last 10 minutes." (invite an admin, D53); "This workspace is suspended, so nobody can be invited into it. Reinstate it first." (invite an admin and operator resend, D54)
- 409 erasure (D48): "This person has not accepted an invite to this workspace, so their data cannot be erased here. You can remove their access instead."; blocker text "they are a platform operator".
- 404 accepting one invite (D51): "invite not found".
- 422: "Enter the agency's name"; "Enter between 2 and 120 characters" (`name`); "Enter between 2 and 80 characters" (`public_label`); "Use the letters A to Z, numbers, spaces and & ' . , ( ) / + - only" (D55); "A name cannot be a web address." (D55); "Start the name with a letter or a number"; "A name cannot include the platform's name"; "Use letters, numbers, spaces, / and - only" (`redress_number`, `cmp_number`, D56); "Enter an email address"; "Enter a phone number of 7 to 20 digits"; "Enter a full UK postcode"; "Choose a scheme"; "Enter up to 40 characters"; "Enter a link that starts with https://"; "You must agree to the terms to continue"; "Only a landlord can be added without an invite"; "Give a reason of at least 10 characters"; "Enter up to 500 characters"; "Type at least 2 characters to search"; "Choose 7 or 30 days" (`created_days`).

## 9. Screens

Wording is exact. Status is always a word, never colour alone. Dates are UK format ("23 Dec 2026").

### 9.1 No-access screen (changed)

Heading unchanged: **Welcome to Property Platform**. The empty state "You don't have access to any properties yet" now reads: "If a letting agent or landlord invited you, use the email address they invited. You can also start your own workspace." Buttons: **Set up a letting agency** (to `/start-agency`) and **Manage my own properties** (unchanged). When the person has pending invites, a card above it (D64): **You have been invited**, the line "Only accept an invite from an agent or landlord you know.", then one row per invite, "{workspace} - {role}, invited {date}", each with its own button **Accept**. The same card is shown to a person who already has a workspace, on Home and on Profile, and on `/join` and the operator's Overview: since D51 a returning person's invites are not accepted by signing in. Accepting one invite sends its `membership_id`; toast "Invite accepted". A refusal is shown beside the invite it is about: the 409 for a suspended workspace in the API's words, and for a 404 "The invite from {workspace} can no longer be used. Ask the person who invited you to send it again." (when the invite turns out to have been accepted already, in another tab, the card simply shows the new access). An invite into a suspended workspace has no button and reads, under its line, "This workspace is suspended. The invite can be accepted once it is reinstated."

### 9.2 Start an agency (`/start-agency`)

Heading **Set up your letting agency**. Intro: "This takes about two minutes. You will be the admin and can invite your team straight away."

Fields, in order:

- **Agency name**, hint "The name your team, landlords and tenants will see."
- **Name shown on listings**, hint "The name the public sees on your adverts. We look at it before your first listing goes live."
- **Contact email**, **Contact phone**, **Office postcode**; **Office address (optional)**.
- Group **Details shown on your listings**, intro "You can add these now or later. They are shown on your adverts as stated by you. Agencies that leave them empty usually wait longer for review."
  - **Redress scheme**: "Not recorded", "The Property Ombudsman", "Property Redress", "Another scheme"; **Membership number**.
  - **Client money protection**: "Not recorded", "We are a member of a scheme", "We do not hold client money"; then **Scheme** ("Client Money Protect", "Money Shield", "Propertymark", "RICS", "Safeagent", "UKALA", "Another scheme") and **Client money scheme membership number** (so the two number fields have different names).
  - **Link to your fees**, hint "The page on your website that lists your fees."
- Checkbox **I agree to the terms of use** (the words "terms of use" link to the public `/terms` page in a new tab, on the public site's own address, D87).

Button **Create agency**. On success: go to Home in the new agency, toast "Your agency is ready". When the agency was created but could not be opened (D65): the fields are locked, the form says "Your agency was created but could not be opened. Try again." and the button reads **Try again**, which opens the agency that exists and creates nothing.

### 9.3 Home (changed) and Get started (`/get-started`)

Above everything else, for anyone with an invite waiting: the pending invites card of 9.1 (D64).

For holders of `workspace.manage`, above the cards:

- Notice while an agency has no acceptance of the terms recorded (D88): "**Please read and accept the terms of use**", the last three words a link to `/terms` in a new tab, with **Accept**. Toast "Terms of use accepted".
- Notice when `waiting` (agency): "**Waiting for review.** Your agency can be used now. Listings can be published once we have looked at your agency. We will email you." Link **Complete your agency details** when the `details` step is not done.
- Notice when `waiting` (self-managed): "**Waiting for review.** The name shown on your listings is being looked at. Your listings are off the public site until then."
- Notice when `refused`: "**Your agency cannot advertise yet.** Reason: {advertising note}" with buttons **Open agency settings** and **Ask for another review**. A self-managed owner reads "**Your listings cannot be advertised yet.**" and **Open workspace settings**. A refused "Ask for another review" is shown in the notice, in the API's words (D70).
- Card **Get started** (unless dismissed, every step is done, or the workspace is suspended, D68): "{n} of {total} done", the steps as a list with a tick or an empty circle and a link each, and **Hide this** (confirm dialog **Hide this list?** "You can always find this list under Get started in the menu, or on your Profile on a phone." Buttons **Hide this**, **Keep it**; a refusal is shown in the dialog; afterwards focus is on the page heading).

Step labels and links: "Complete your agency details" (`/settings/agency`), "Invite your team" (`/people?tab=team`), "Add a landlord" (`/people?tab=landlords`), "Add a property" (`/properties/new`), "Create a tenancy and invite the tenant" (`/tenancies`), "Publish a listing" (`/listings`). A done step reads the same with "Done" after it.

`/get-started` shows the same list as a page titled **Get started**, with the line "Each step is ticked when it is really done." and, when all are done, "Everything is set up."

### 9.4 People (`/people`)

Page title **People**, subtitle "Everyone with access to {workspace name}". Tabs (links with `?tab=`): **Team**, **Landlords**, **Tenants**. Search box labelled **Search by name or email**. Filter **State**: "All", "Not invited", "Invited", "Invite expired", "Active", "Access removed" ("All" leaves out removed people).

Each row: name ("You" badge on your own row), email, role label, state badge, one line of dates and links. A person who has not accepted is shown as the workspace typed them; with no typed name the email is the row's title and is written once (D72):

- Invited: "Invited {date} - expires {date}". Invite expired: "Invite expired {date}". Not invited: "Added {date} - not invited". Active: "Active since {date}". Access removed: "Access removed {date}".
- Landlords: "{n} properties" (or "No properties yet"). Tenants: "{n} tenancies".

The name links to the person page. Row actions (buttons under a **Actions** menu on small screens):

- Not invited: **Send invite**, **Remove**.
- Invited, Invite expired: **Resend invite**, **Cancel invite**.
- Active: **Remove access**; on Team also **Make admin** or **Make staff**.
- Access removed: **Restore access**.
- Your own row has no actions (you leave from Profile, 9.7); nor has an applicant's or an owner's row.

**Send invite** and **Resend invite** ask no question. When the API refuses one, its sentence is shown under the row and stays there (D70). A page number past the end goes to the last page (D69). After a row has left the list, focus is on the list (D76).

Header buttons: **Invite** (Team and Landlords tabs; not on Tenants; not on Landlords in a self-managed workspace) and **Resend all pending ({n})** when `n` is above zero.

Under the Tenants tab title: "Tenants are invited when their tenancy is made active." with a link **Go to tenancies**. Under Landlords in a self-managed workspace: "Add a joint landlord from the property's page."

Empty states: Team, "Only you so far" with text "Invite the people who work with you." and **Invite**; Landlords, "No landlords yet" with "Add the landlords whose properties you manage." and **Invite**; Tenants, "No tenants yet" with "Tenants appear here when you create their tenancy."; a search with no match, "Nobody matches that search".

**Invite dialog**, title **Invite someone**:

1. **Role** (first), as a list of choices with the explanation under each:
   - **Admin**: "Can do everything, including inviting and removing team members and changing agency settings."
   - **Staff**: "Manages properties, tenancies, listings, repairs and rent. Can add landlords. Cannot invite or remove team members or change agency settings."
   - **Landlord**: "Sees their own properties, tenancies, rent and reports, and decides applications when a property is set up that way."
   - A line of text, not a choice: "Tenants are invited when their tenancy is made active."
   (Staff see only Landlord, with its explanation.)
2. **Full name**, **Email**.
3. For Landlord: checkbox **Send the invite now**, ticked, hint "Untick to add the landlord to your records without giving them access yet."

Button **Send invite** (or **Add landlord** when the box is unticked). Under the button, when an invite will be sent: "The invite can be used until the date shown on their row." (D73). Toasts: "Invite sent to {email}" only when the answer's `email_sent` is true; "{name} added. They have not been invited." when the box was unticked; otherwise, in the error tone, "No new email was sent to {email} yet. Try Resend invite in a few minutes." (D63). The same sentence follows a send, resend or restore from a row whose answer has `email_sent` false. The dialog opens with focus on the chosen role and is not closed by a click outside it (D76).

Confirm dialogs:

- **Remove access?** "{name} will no longer be able to open {workspace}. Their records stay. You can restore their access later." Buttons **Remove access**, **Keep**.
- **Cancel this invite?** "{name} will not be able to join with the invite they were sent." **Cancel invite**, **Keep**. When the person has accepted since, the API's "This person has already accepted. Use Remove access." is shown in the dialog and the list is read again (D62).
- **Remove {name}?** (a person who was never invited, D74) "{name} was added but never invited, so nothing changes for them. Their records stay. You can restore them later, which sends them an invite." **Remove**, **Keep**. Toast "{name} removed".
- **Make {name} an admin?** "Admins can do everything, including inviting and removing team members." **Make admin**, **Cancel**.
- **Make {name} staff?** "They will no longer be able to invite or remove team members or change agency settings." **Make staff**, **Cancel**.
- **Restore access?** "{name} will be sent a new invite." **Restore access**, **Cancel**.
- **Resend all pending invites?** "{n} people will be sent a new invite. Earlier invites stop working." (for one: "1 person will be sent a new invite.") **Resend all**, **Cancel**. Result toast: "{sent} sent" and, when any, ", {skipped} skipped because they were sent one in the last 10 minutes" and ", {failed} could not be sent".

### 9.5 Person page (changed)

New card **Access**, first on the page, in place of the older card "Access in this agency": one row per role with the state badge, the same date line as People, and the same actions. New card **Access history**: rows "{date} - {what} - {by}", where what is one of "Added", "Invited", "Invite resent", "Joined", "Access removed", "Access restored", "Made admin", "Made staff", "Left". Empty: "No access changes recorded".

A person who has not accepted (D72): the page title is the typed name, or the email when no name was typed; **Contact details** has no Phone row; **Personal data** has no Erase button and reads "This person has not accepted an invite to this workspace, so their data cannot be erased here. You can remove their access instead." Where erasure is blocked, each blocker is a sentence; the new one reads "They are a platform operator." A refused erasure shows the API's sentence in the dialog. After an erasure the People lists are read again.

### 9.6 Agency settings (`/settings/agency`)

Title **Agency settings**. Card **Your agency**: the fields of 9.2 without the terms box, button **Save changes**, toast "Saved". Card **Advertising**: the state in words ("Waiting for review", "Can advertise", "Cannot advertise"), the reason when refused, and **Ask for another review** when refused. A line under the scheme fields: "These details are shown on your public listings as stated by you. Property Platform does not check them."

Changing **Name shown on listings** while the state is "Can advertise" asks first: **Change the name on your listings?** "Your listings will come off the public site until we have looked at the new name." Buttons **Change name**, **Keep the current name**.

A self-managed owner sees the page titled **Workspace settings** with the two names only and the same confirmation, with the extra line "Changing it back to Private landlord puts your listings back at once."

### 9.7 Profile (changed)

The "Switch role" card becomes **Your workspaces**: one row per workspace with the workspace name, the role label, "Current" on the active one or the button **Switch**, "Suspended" when it is, and, on the current workspace's row for a team member unless it is suspended, **Leave** (confirm **Leave {workspace}?** "You will lose access at once. An admin can invite you again." **Leave**, **Stay**; the request names that workspace, and a refusal, such as the 409 of D61, is shown in the dialog). Pending invites appear above as in 9.1. The "Settings" card links to **People** and **Agency settings** by permission. The Home notice about a new role and the My applications note, which named the old card, now say "Your workspaces".

### 9.8 Banners

- In a suspended workspace, on every page, for every role: "**This workspace is suspended.** You can read your records but cannot change anything." For holders of `workspace.manage` it adds "Reason: {suspension note}" and "Contact support: {address}" (or "Contact support." when no address is set).
- On the Listings pages while not approved: the same notices as Home.

### 9.9 Join (`/join`)

The link in the platform's invite email. Signed out: the sign-in page, then back here. The page accepts nothing by itself (D64). Signed in with invites waiting: title **Your invites** and the card of 9.1; pressing **Accept** on the last one goes Home, where the existing "You now have access" notice shows. Signed in with none and a workspace open: straight to Home (the invite was accepted already). Signed in with none and no workspace: **Nothing to accept** "This invite has already been used, has expired or was cancelled. Ask the person who invited you to send it again." with **Go to Home**. (As first built, the page accepted every waiting invite on arrival.)

### 9.10 Operator console

Menu (in this order): **Overview**, **Agencies**, **Reports**, **Listings**, **Accounts**, **Activity**, **Operators**. Each item shows only with its permission key. An operator with no membership lands on Overview.

**Overview** (`/operator`): title **Overview**. Tiles, each a link: "Agencies - {n} active", "Private landlords - {n} active", "Waiting to advertise - {n}", "Listings with open reports - {n}", "New in the last 7 days - {n}", "New in the last 30 days - {n}", "Suspended - {n}". The two "active" tiles open the list of active workspaces of that kind (`status=active`, D75). Footnote: "Counts only. Nothing here opens a workspace's records." An operator with an invite waiting sees the card of 9.1 above the tiles (D64).

**Agencies** (`/operator/workspaces`): title **Agencies and landlords**. Tabs: **All**, **Waiting to advertise ({n})**, **Suspended**. Search **Search by name, or an admin's exact email**. Filter **Kind**: "All", "Agencies", "Private landlords". Button **Create an agency**. Each row: name (for a private landlord, the owner's name with "Private landlord" under it), kind badge, status badge ("Active", "Suspended"), advertising badge ("Waiting", "Can advertise", "Refused"), "Created {date}", counts "{a} admins - {s} staff - {p} properties - {t} active tenancies - {l} live listings", "Last team sign-in {date}" or "No team sign-in yet". Counts are worded for one and for many ("1 admin", D75). Opened from an "active" tile the list says "Active workspaces only." with **Show suspended too**. A tab never shows the rows of the tab before while it loads; a page number past the end goes to the last page (D69). Empty: "No workspaces match".

**Workspace page** (`/operator/workspaces/{id}`): title is the workspace name; badges as in the list. Cards:

- **Details**: agency name, name shown on listings, contact email and phone, office address and postcode, "Terms accepted {date}" or "Terms: Not recorded". When other workspaces use the same name on listings: warning "**{n} other workspaces use this name on listings.** Check before approving."
- **As stated by the agent**: redress scheme and number, client money protection, fees link (opens in a new tab), each "Not recorded" when empty, and the line "The platform has not checked these."
- **People who run it**: name, email, role, state for each admin (or the owner).
- **Counts**: as in the list row, each a number over its word ("1" over "Admin", "14" over "Properties"). Footnote "Counts only."
- **Public listings**: headline, town, "Live" or why it is not public (D89), each a link to the operator listing page; empty "No public listings".
- **History**: "{date} - {action} - {operator} - {reason}"; empty "No operator actions yet".

Buttons by state: **Approve advertising** and **Refuse** (waiting); **Withdraw approval** (approved; it sends a refusal; not shown for a self-managed workspace whose name on listings is exactly "Private landlord", which reads "This name needs no review. Suspend the workspace if it must stop advertising." instead, D67); **Approve advertising** (refused); **Suspend** (active); **Reinstate** (suspended); **Invite an admin** (agencies).

Dialogs (each has **Reason**, hint "At least 10 characters. Do not include personal details."):

- **Approve advertising for {name}?** "Its listings can be public from now. Its admins are emailed. Only operators see this reason." **Approve**. When the name on listings has changed since the dialog opened: "The name is now: {new name}. Close this and open it again to approve it." and **Approve** is disabled (D77).
- **Refuse advertising for {name}?** "Its listings stay off the public site. **Its admins will read this reason**, so say what they need to change." **Refuse**.
- **Withdraw approval for {name}?** "Its listings leave the public site at once. **Its admins will read this reason**, so say what they need to change." **Withdraw approval** (D67).
- **Suspend {name}?** "Its listings leave the public site at once. Its people can sign in and read, but cannot change anything. **Its admins will read this reason.**" **Suspend**.
- **Reinstate {name}?** "Its people can work again and its listings return if it can advertise. Only operators see this reason." **Reinstate**.
- **Invite an admin to {name}**: **Full name**, **Email**, **Reason**; "Use this when an agency has no admin who can sign in. The agency's admins, if any, are told." **Invite admin**. Toasts: "Invite sent" (only when `invite_email_sent` is true and no email failed, D63) or "{name} was already on the team and is now an admin"; in the error tone, "The invite email to {email} could not be sent. Send it again from Account lookup in a few minutes." when the invite did not go, and the result toast below when the invite went but an email to the agency's admins did not.

Result toast for every other action: "Done. {n} emails sent.", or, in the error tone, "Done. {n} emails sent, {m} could not be sent." when any failed ("1 email" for one). A refusal by the API is shown in the open dialog, in its words, with what was typed kept; no operator dialog is closed by a click outside it (D76).

**Create an agency** (`/operator/workspaces/new`): title **Create an agency for someone**. Fields **Agency name**, **Name shown on listings**, **Admin's full name**, **Admin's email**, **Reason**. Text: "The agency starts waiting to advertise, like any other. The admin is sent an invite." Button **Create agency**; then the workspace page, with the toast "Agency created. Invite sent to {email}.", or in the error tone "Agency created, but the invite email to {email} was not sent. Send it again from Account lookup in a few minutes." (D93) (D63).

**Operators** (`/operator/operators`): title **Operators**, subtitle "People who can use this console". Rows: name, email, "Granted {date} by {name}" (or "Granted {date} by command line"), "You" badge, button **Remove** (not on your own row). Button **Add an operator**: dialog with **Email** (hint "The exact email of someone who has signed in before.") and **Reason**; **Add operator**. Remove dialog: **Remove {name} as an operator?** "They lose access to this console at once and are emailed." **Reason**; **Remove operator**.

**Activity** (`/operator/activity`): title **Operator activity**, subtitle "What operators did, newest first". Filters **Action** ("All actions" and the labels below) and **Operator** ("All operators" and each operator). Rows: "{date and time} - {operator} - {action label} - {target} - {reason}". Action labels: "Agency created", "Advertising approved", "Advertising refused", "Workspace suspended", "Workspace reinstated", "Admin invited", "Listing taken down", "Listing restored", "Report dismissed", "Operator added", "Operator removed", "Account looked up", "Invite resent". An action taken by command shows the operator as "Command line". An action in the address that is not one of these is not sent to the API; a page number past the end goes to the last page (D69). Empty: "No actions match".

**Accounts** (`/operator/accounts`): title **Account lookup**, text "Type the exact email of the person. Every lookup is recorded." Field **Email**, button **Look up**. The result names the email it is about and is shown only while that email is still in the field (D71). Not found: "**No account uses {email}** The person has never signed in and has not been invited." Found: "**Account found for {email}**", "Name: {name}", "Last signed in: {date}" or "Has never signed in", and "This person's data has been erased." when so; then **Workspaces**, one row each: workspace name, kind, role label, state badge, the date line of People, "Workspace suspended" when so, and **Resend invite** on Invited and Invite expired rows whose `can_resend` is true. A row whose invite cannot be sent again has no button and says why: "No invite can be sent while the workspace is suspended. Reinstate it first." or "No invite can be sent: this person's data has been erased." After a resend: toast "Invite sent to {email}", and the row reads "Invited" with "A new invite was sent to {email} just now." and no button; when no email went the row keeps its button and says "No new email was sent to {email} yet. Try Resend invite in a few minutes."; a refusal by the API is shown on the row in its words (D70). No workspaces: "This account does not belong to any workspace."

### 9.11 Public site

Brought up to date on 2026-12-24: the public site was redesigned after this section was first written, and its pages no longer use the words given here before. The words below are the ones in `public-site/src/content/`. The rule is unchanged: the site shows what an advertiser states and never says the platform checked it.

**`/for-letting-agents`**: title **For letting agents and landlords**. Heading "Advertise a home. Run the whole let from one place." Button **Create your agency account** (to the app's `/start-agency`), with "Already have an account? Sign in" beside it. The header of every public page links to it as **For agents and landlords**; the footer as **How it works**.

**`/terms`**: title **Terms of use**, the version line "Version {version}", and the owner's text (D5). While the version has the word "draft" in it, the page shows "This is a draft. The final terms will replace it before the service opens to agencies.", asks search engines not to index it and is left out of the sitemap.

**Listing page**: a block headed **Who is letting this home**, with the name shown on listings and the tag "Letting agent" or "Private landlord". For an agent: "As stated by the agent." and "Property Platform has not checked these details. We reviewed this agent once, before their first advert went live, and we do not check each advert.", then "Redress scheme" with the scheme and its membership number (or "Not recorded"), "Client money protection" with the scheme and its number, or "The agent states that it does not hold client money", or "Not recorded", and "Fees" with the link "See this agent's fees" or "Not recorded". For a private landlord: "This advertiser says they are the landlord. We have not checked this, and we do not check each advert."

## 10. Emails and notifications

All are plain text, one recipient each, sent after the transaction commits (D41). None contains a person's name, a workspace's name, a reason or any other free text. `{app}` is the app's address. The name given to the identity provider for a person who has never signed in is the one the inviting workspace typed (it becomes the name on their account at first sign-in, as before).

| Type | To | Subject | Body |
|---|---|---|---|
| `agency.welcome` | The person who created the agency | "Your agency is set up on Property Platform" | "Your agency is ready to use. You can invite your team, add landlords and properties and create tenancies now. Listings can be published once we have looked at your agency; we will email you. Sign in: {app}" |
| `access.invite` | An invited person who has signed in before | "You have been invited to a workspace on Property Platform" | "You have been invited to a workspace on Property Platform. Sign in to see who invited you and accept: {app}/join The invite can be used for {days}." (`{days}` is the setting `PP_INVITE_VALID_DAYS` in words: "7 days", "1 day"; D58) |
| (identity provider's own email) | An invited person who has never signed in | Unchanged | Unchanged: the temporary password, valid 7 days |
| `advertising.approved` | The workspace's active admins or owner | "You can now advertise on Property Platform" | "Your listings can now be published on Property Platform. Sign in: {app}" |
| `advertising.refused` | Same | "Your advertising on Property Platform needs attention" | "We could not switch on advertising for your workspace. Sign in to read why and what to change: {app}" |
| `workspace.suspended` | Same | "Your workspace on Property Platform is suspended" | "Your workspace has been suspended. You can sign in and read your records but cannot change anything. Sign in to read why: {app}" |
| `workspace.reinstated` | Same | "Your workspace on Property Platform is working again" | "Your workspace has been reinstated. Sign in: {app}" |
| `workspace.admin_invited` | The agency's active admins | "An admin was invited to your agency" | "Property Platform support invited a new admin to your agency. Sign in to see who under People: {app}" |
| `workspace.made_admin` | A staff member the operator made an admin | "You are now an admin of your agency" | "Property Platform support has made you an admin of your agency. Sign in: {app}" |
| `operator.granted` | The new operator | "You are now a Property Platform operator" | "You have been given access to the operator console. Sign in: {app}/operator" |
| `operator.revoked` | The removed operator | "Your operator access has been removed" | "Your access to the Property Platform operator console has been removed." |

No in-app notification types are added. A workspace's state is shown by the banners and notices of section 9.

## 11. Privacy and retention

- **New personal data:** `users.last_login_at` (shown to operators only: as a workspace's last team sign-in and in the account lookup; emptied at erasure), `memberships.invite_sent_at` and `status_changed_at` (shown to the workspace's staff), an agency's contact email and phone (often a person's for a small agency; shown to the workspace's admins and to operators, **never on the public site**).
- **Public:** only the name on listings (as today) and the stated scheme details and fees link.
- **Operators** see what D31 allows and nothing else. The account lookup returns memberships only and is audited by user id.
- **Reasons** in `operator_actions` are free text. Each dialog says "Do not include personal details." The table is unreachable by the runtime role. Rows are kept for as long as the platform keeps the workspace record: they are the history of decisions about it. Refusal and suspension reasons are copied to the workspace row while that state lasts and emptied after.
- **Audit and logs** carry ids, action names, role keys, counts and field names only. The looked-up email is never stored.
- **Removed memberships** are kept as today (they are the access record); nothing new is purged or kept longer.
- **Typed names and emails** (`memberships.invite_full_name`, `invite_email`, D47) are personal data the workspace entered about a person who has not accepted. They are read only by that workspace, emptied when the person accepts, and emptied on that workspace's rows when the person's data is erased there. On a row that was removed without ever being accepted they stay with the row, like the rest of the access record.
- **A person added without an invite** whom the platform has never seen holds no sign-in identity at the provider until an invite is sent (D49).
- **Erasure** by a workspace needs the person to have accepted there, and is never possible for a platform operator (D48). Access the person accepted in another workspace blocks it; a row another workspace made that the person never accepted does not, and is removed with the erasure (D60).
- **Terms acceptance** (version, time, person) is kept with the agency.
- Closing an agency and deleting its data on request is not built here (section 14).

## 12. Security considerations

- **Sign-up abuse.** Only a signed-in person with an email the sign-in service verified can create an agency; 3 per account; 5 per minute per IP; names restricted (D3). A new agency cannot advertise (D8) and its invite email carries no text of its own (D20), so the only thing it can make the platform send a stranger is a fixed sentence, at most 200 times a day (D23) and 20 a minute per IP (existing); people added without an invite count toward the same 200 and make no sign-in identity (D49). Operators see new workspaces on the Overview and can suspend.
- **Impersonation.** No public name without a look by an operator; a later change of name goes back to waiting (D11); the review page warns when another workspace uses the same name; a name cannot contain the platform's name however it is joined, cannot use letters outside A to Z and cannot be a web address (D55); scheme membership numbers take plain characters only (D56); scheme details are labelled as stated and the fees link must be `https`, is escaped and opens with `rel="nofollow noopener noreferrer"`. The in-app agency name is seen only by people the agency itself invited.
- **Access to another workspace's rows.** Every member route resolves the membership inside the caller's workspace and answers 404 otherwise; `GET /people` filters by the scoped agency on top of row-level security; role change and restore never take a workspace id from the request; leave takes one only to compare it with the workspace the session has open, and refuses when they differ (D61). The isolation matrix gains every new route.
- **Operator scope.** No operator route sets an agency scope. Cross-workspace data comes only from the `operator_*` functions, each of which checks `platform_operators` against the scoped user before doing anything, so calling one from an ordinary session fails in the database even if a route check were forgotten. `operator_actions` has no grant to the runtime role. The owner role's audit read policy covers rows without an agency only. Operator sessions keep the 30 minute idle limit.
- **CSRF.** Every new unsafe route is under the existing cookie session check (`X-CSRF-Token`). The account lookup is a `POST` so the email is never in an address, a referrer or an access log. The two searches that do take an exact email in the query string (`GET /people?q=`, `GET /operator/workspaces?q=`) are kept out of tracing spans, as every query string is (D57); an edge access log in front of the app still records the address it was asked for.
- **Rate limits.** `agency-create` (5 a minute), existing `invite` (20 a minute) on invite, resend, restore and resend-pending, `account-lookup` (10 a minute), existing `auth` (30 a minute) on accept, leave, role change and every operator write.
- **Last admin.** Remove, change role and leave take the existing per-agency advisory lock and count active admins again under it. Two admins demoting each other at once: the second is refused. Every invite, resend and restore takes the same lock first, so the ten minute gap and the daily cap also hold for requests at the same moment (D50).
- **Last operator.** Add and remove run under one advisory lock inside the function; removing yourself and removing the last operator are refused there, not only in the app. The command `revoke-operator` takes the same lock and refuses the last operator too (D59).
- **Concurrent changes.** An operator action locks the workspace row and refuses a move that changes nothing; an approval names the public name it was made for and is refused if the name changed (D32). Accept and remove racing: the activation only touches rows still pending. Publish and suspend racing: visibility is decided at read time (D13), so there is nothing to race. Agency creation is counted under a per-user lock.
- **Suspended workspace in every path.** Sign-in, switching and the bearer header all end in `get_ctx`, which refuses writes; the user-only routes that reach a workspace (apply, viewing request, the single public listing) go through `published_listing_agency`, which now requires a live advertiser. A test walks every unsafe agency route in a suspended workspace.
- **Open redirect.** `return_to` accepts `/apply/{12 characters}`, `/start-agency` and `/join` exactly, on both the server and the app.
- **Enumeration.** Inviting an email never reveals whether an account exists: until the person accepts, the workspace reads back only the name and email it typed, in the invite answer and everywhere else, the row cannot be erased and shows no blockers (D47, D48). An email the platform knows and one it has never seen give the same answers apart from ids; only the kind of email the person receives differs. (As first built, the invite answer and the person page returned the account's name and phone.) The account lookup does reveal whether an account exists, to operators only, and is audited.
- **Erasing a stranger.** A workspace can erase only a person who has accepted there, and never a platform operator (D48).
- **Blocking another workspace's erasure.** Adding a person's email to a workspace does not block their erasure elsewhere: only access they accepted does (D60). The function that removes the unaccepted rows works only for a person erased in the same transaction and never in the caller's own workspace, so it cannot be used to cancel another workspace's invite to anyone else.
- **Acting on an out-of-date screen.** Leave names its workspace (D61) and Cancel invite names the state it saw (D62), so a second tab or a person who has just accepted cannot turn one action into another.
- **Invites cannot push a workspace onto a person.** Sign-in accepts an invite only at a first ever sign-in with one invite waiting; everyone else chooses (D51). The join link accepts nothing by itself, each invite has its own Accept, and the card warns "Only accept an invite from an agent or landlord you know." (D64).
- **A suspension reaches an open page.** `/auth/me` is read again when the window regains focus and whenever a write is refused as suspended (D66). The refusal itself was always enforced by the server.
- **Operators and agencies.** The console cannot make an operator an admin of an agency (D52).
- **The local seed.** `seed-agency` refuses to run outside `PP_ENV=local`.
- **Known limit: photo addresses.** A hidden listing's pages disappear at once, but a photo address someone already holds (long and random) keeps working until the listing is unpublished (section 3.7).

## 13. Accessibility and phone layout

- Tabs are links inside a `nav` with `aria-current="page"` on the open one; they wrap, they do not scroll sideways.
- Lists are one column of rows on a phone: name and badge on the first line, email and dates under it, actions behind one **Actions** button per row (a menu of buttons, each at least 44 pixels high). On wide screens the actions sit on the row.
- Every state is a badge with words; colour only supports it.
- Dialogs use the kit's `Dialog` (focus moves in, is kept in, and returns to the button that opened it; Escape closes). The role choices are radio buttons with the explanation tied to each by `aria-describedby`; the dialog opens with focus on the chosen one. A dialog that holds typed text is not closed by a click outside it. When the button that opened a dialog is gone afterwards, focus goes to the list or heading that stays (D76).
- A name that is the only link on a row, and any other text link that is the only way to something, is 44 pixels tall without making its row taller; a checkbox's whole row ticks it.
- Forms use the kit's fields: a visible label, errors under the field tied to it, focus moved to the first error on submit. The long sign-up form is one column with the optional group under a heading.
- Toasts are announced politely, and a refusal as an alert that stays 8 seconds; a refusal of an action that asked no question is also shown in place (D70). The suspended banner is in the page's landmark order before the main content and is not a pop-up.
- Operator tiles are links with the count in the link text ("Waiting to advertise - 3").
- The public pages stay plain HTML with no cookie. Since the redesign every public page loads one small script that only adds comforts (sorting as soon as a choice is made, keys and focus in the photo viewer and the filter panel); every page works without it.

## 14. Out of scope (later work)

- Import of landlords and properties from a spreadsheet, with a preview step (12b).
- Custom roles; per-property access for staff.
- Billing, plans and trials (11).
- Checks against Companies House, a redress scheme or a client money protection scheme.
- Single sign-on; any change to multi-factor sign-in.
- Closing or deleting an agency; transferring a property portfolio between agencies.
- Keeping the old name live while a new name waits for review (D11).
- Declining an invite; changing the email of an account.
- An operator editing a workspace's details or name; internal operator notes.
- Emailing operators when the review queue grows.

## 15. Test strategy

- **Migration and schema:** round trip up and down as the owner role without superuser; models match the schema; reference data (permission ids 50 to 55, `workspace.manage` for `agency_admin`); forced row-level security on `operator_actions`; no grant on it to the runtime role; the runtime role cannot update `status` or `advertising_status`; triggers (name change goes to waiting; "Private landlord" approves; the advertiser row follows every change; `status_changed_at` moves with status).
- **Functions:** each `operator_*` function refuses a session that is not an operator; `create_agency` refuses another user's id and the fourth agency; `operator_revoke` refuses self and last; `operator_workspace_action` refuses no-change and a stale name.
- **Sign-up API:** creates an active admin, `waiting`, audit row, welcome email, no identity-provider call; validation of every field; the limit; the rate limit.
- **Advertising:** publish refused while waiting or refused; allowed when approved; a waiting, refused or suspended workspace's listings are absent from search, listing, locations, areas, sitemap and the report form, and apply and viewing requests answer 404; they return on approval or reinstatement; a unit test fails if any public query filters on `hidden_at` without `public_filter()`.
- **Suspension:** every unsafe agency route (the isolation matrix's record, create and agency-scoped lists) answers 409 `workspace-suspended` for every role, in cookie and bearer modes; reads answer as before; switching away works; the two notification writes are allowed; reminders skip the workspace.
- **Invites:** three delivery paths (never signed in: provider email; signed in before: platform email and no provider call; without invite: neither); expiry (not activated after 7 days, by sign-in or Accept); resend gap; daily cap; resend-pending counts; restore; erased person; the email text has no name.
- **After the security review (D47 to D59):** a known and an unknown email give the same invite answer, person page, People row and search result, and neither can be erased; the typed name of one workspace is never read by another; an operator is never erased and never made an admin from the console; adds count toward the cap and make no identity until a real invite; two invites, and a burst of adds, at the same moment keep the gap and the cap; sign-in activates only a first sign-in's single invite and never opens a workspace it has just activated beside an older one; Accept by id; names of other alphabets, joined platform names and web addresses are refused while "A. Smith & Co." and "Lettings 24/7" pass; the operator's invite keeps the gap and refuses a suspended agency; no span holds a query string; the invite email states the setting's days; the command refuses the last operator.
- **Roles:** change role swaps memberships and audits; last admin cannot be removed, demoted or leave, including two requests at once; a second team role is refused; staff cannot act on team rows but can on landlord and tenant rows; the owner of a self-managed workspace cannot open the Team group.
- **People list:** groups, search, state filter, counts, paging; never another workspace's people (isolation matrix: list and record routes).
- **Operator API:** every route refuses every member role (the existing matrix test, now over all operator routes) and an operator without the specific key; overview counts; list filters and search by exact email; the workspace answer never contains a tenant, a tenancy or an address of a property (asserted on the JSON keys and on seeded marker values); each action writes history, audit (ids only; the reason text is absent from `audit_log`) and emails; recovery admin for a stranger, for an existing account and for active staff; create agency; operators add and remove with guards; activity filters and command-line rows; lookup found, not found (both audited without the email), resend.
- **Wording:** a backend test and a frontend test fail on "verified", "compliant", "compliance", "accredited", "regulated", "vetted" or "approved" in any agency-facing or public string of this sub-project (operator screens may say "approve"); the public site test checks "as stated by the agent" and that the page has no script and sets no cookie.
- **Frontend:** component tests for sign-up, checklist, People (tabs, states, each action and dialog, role explanations, staff view, self-managed view), settings with the rename confirmation, Profile, banners, Join, and each operator page; `/team` redirects.
- **After the browser tests (D78 to D94):** backend: every refused email with one sentence; an agency's terms accepted once by its admin, refused to staff, a landlord, a tenant and another agency's admin, with a direct write of the columns still refused and the migration down and up again; a listing's `not_public` against the public API in every state of its workspace; two dismissals at once. Frontend: focus after a refused press, a double press on each new button, the notice on Home, and the console's badges, toasts and activity rows.
- **After the fix pass (D60 to D77):** backend: a row never accepted elsewhere does not block erasure and is removed with it, while accepted access elsewhere does block, including an invite accepted while the erasure ran; leave with another workspace's id, with none and with the open one; `expect=pending` on a pending row, on a person who has accepted, and with another value; `email_sent` true and false on invite, resend, restore, the operator's resend and both operator invites. Frontend: one Accept per invite on each screen that shows the card, the refusals beside the invite, and Join accepting nothing by itself; Start an agency with the switch failing; a 409 `workspace-suspended` bringing the banner, and the window regaining focus; a page past the end on People, the operator's list and the activity; the honest toasts; the lookup with the field edited before the answer; the three operator refusals of D52 to D54 inside the open dialog; focus after a row is removed, after "Hide this" and after the phone menu; the send-once guard on its own, with a reset during a send.
- **Public site:** the two new pages, the "About this agent" block in each of its forms, robots and sitemap entries.
- **Infrastructure:** the two new public paths are routed to the public site (CDK tests).
- **Local run:** the runbook section "Trying agency sign-up, People and the operator console locally", with no AWS credentials beyond local sign-in.
