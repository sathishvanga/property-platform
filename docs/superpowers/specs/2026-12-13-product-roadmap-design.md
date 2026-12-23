# Product Roadmap and Blueprint v2 Alignment - Design Spec

Status: approved 2026-12-13.
Source: `property_management_platform_updated_agreement_workflow.pdf` (product concept and functional blueprint, version 2.0, November 2026), referred to below as "the blueprint".
Supersedes: the sub-project table in `2026-12-11-foundation-design.md` section 1. Every other Foundation product decision still applies.

## 1. Product statement

A connected property lifecycle platform for landlords, tenants and letting agencies. Agencies, or landlords managing their own properties, upload the agreement documents they choose for each tenancy; tenants download, sign and re-upload those documents; the platform securely manages versions, review status, final copies and audit history alongside rent, inspections, issues, complaints and tenancy records.

## 2. Confirmed scope boundaries (from the blueprint)

These bind every sub-project:

| Boundary | Rule |
|---|---|
| Customer roles | Landlord, tenant and agency (plus applicants, who become tenants) |
| Agreements | The agency, or a self-managing landlord, uploads its own agreement document. The platform never supplies, pre-loads, selects or generates a country-specific agreement, and never states that an uploaded agreement is legally valid or compliant |
| Signing | The tenant downloads the document, signs it by the method the agency instructs, and uploads the signed copy to the same tenancy record. E-signature is an optional later route and must never replace this process |
| Versions | Every uploaded file is a separate, immutable version. Nothing is silently replaced or erased |
| Maintenance | No technician, contractor or tradesperson accounts, directory, marketplace, booking, dispatch or payments. The app records issues, updates, evidence and status only; landlords and agencies arrange their own help |
| Money | The platform records rent and payments. It does not hold customer funds or offer regulated payment services; online collection, if added, goes through an established provider |
| Jurisdiction | Country, region and jurisdiction are metadata for records and reporting. They never drive contract selection. The UK is four jurisdictions (England, Wales, Scotland, Northern Ireland); local legal advice is required before launch |
| Privacy | Collect only what a purpose needs; retention schedules per data type; facial recognition never compulsory |

## 3. Decisions taken 2026-12-13

| Decision | Choice |
|---|---|
| Self-managing landlords (no agency) | Supported, as the **next** sub-project (3) |
| Order of the next two sub-projects | Self-managing landlords first (3), then Agreements (4), so agreements are built once for both agency-managed and self-managed properties |
| Landlord approval of an agreement before release | Follow the blueprint: the landlord approves "where required". Interpreted as: required when the property's existing `approval_authority` is `landlord` (the same delegation rule that already decides who approves tenants); not required when the agency has been delegated, or when the uploader is the landlord. See the Agreements spec |
| Agreement and tenancy activation | A tenancy can be activated only once its agreement is completed |
| Next sub-project after the built ones | Self-managing landlords (3), then Agreements (4) |
| Technology | Keep the built stack (FastAPI, React with Vite, PostgreSQL, AWS). The blueprint's Next.js, NestJS and React Native are suggestions; a native mobile app stays a later sub-project against the same API |

## 4. Roadmap

Blueprint phases map to sub-projects as follows. Each sub-project gets its own spec, plan and implementation, as before.

| # | Sub-project | Blueprint phase | Status |
|---|---|---|---|
| 1 | Foundation: repo, AWS dev, CI/CD, sign-in, roles, agency isolation, app shell | 1 | Built, on `main` |
| 2 | Properties and tenancies: properties, landlords, listings with photos, applications with checks, decisions, draft and active tenancies, erasure, retention | 1 and 2 | Built, on `main`. Task L1 (public listings delivery) blocked on a business decision, now moved into sub-project 5 |
| 3 | Self-managing landlords: a landlord's own workspace, landlord-led properties and listings, agency access transparency | 1 (landlord as customer), 3 permission model | Built. Spec: `2026-12-13-self-managing-landlords-design.md` |
| 4 | Agreements: agency or landlord upload, release, tenant download and signed re-upload, review and corrections, other signatures, executed copy, version history, audit, basic email notifications | 3 | Built. Spec: `2026-12-13-agreements-design.md` |
| 5 | Viewings and listing search: public browse and search page, viewing requests, viewing outcomes on applications, the public listings delivery decision (former L1) | 2 | Built (5a public marketplace and platform operators, 5b viewings) |
| 6 | Rent and money: rent schedules, payment records, receipts, arrears and reminders, deposit amount and protection records, landlord statements, exports | 4 | Built as records only (6a rent tracking, 6b reminders, 6c deposits, statements and exports). The platform does not collect or hold money |
| 7 | Messages and notifications: property and tenancy messaging, notification preferences, push and optional SMS, activity timelines (builds on the email basics from 4) | 4 | 7a, messages and notifications: built, on `main`. 7b part 1, activity timelines: built, on the branch `activity` (also inside `onboarding`), not yet on `main`; spec `2026-12-22-activity-timelines-design.md`. The rest of 7b, push and SMS: not started, each waits for an owner decision |
| 8 | Inspections, issues and complaints: inspection scheduling, room-by-room reports with dated photos, monthly summaries, tenant issue reporting with the blueprint's status model, formal complaints | 5 | Built (8a issues and complaints, 8b inspections) |
| 9 | Renewals and move-out: renewal reminders and new agreements, notice, check-out inspection, deposit reconciliation records, archive | 6 | Built, on `main`. Spec: `2026-12-22-renewals-move-out-design.md` |
| 10 | Expansion: further jurisdictions, currencies, languages, landlord-granted granular agency permissions and withdrawal, optional e-signature, identity verification provider, native mobile apps | 7 | Not started |
| 11 | Subscriptions and billing: landlord and agency plans (blueprint pricing hypotheses: landlord about 5 to 15 pounds a month, agency about 79 to 249 pounds a month or more, tenants free) | Business model | Not started. Needs a payment provider decision |
| 12 | Agency onboarding and people: self-service agency sign-up with an advertising review, one People area (team, landlords, tenants, invites, roles, access), agency settings, the operator's console for agencies, operators, activity and account lookup | 1 (agency as customer), platform operations | Built, in final testing, on the branch `onboarding`, not yet on `main`. Spec: `2026-12-22-agency-onboarding-people-design.md` |
| - | Public site redesign: a home page on `/to-rent`, new search results, area and listing pages, one look for the pages for agents and the terms, the site's own stylesheet, script, fonts and photographs served as versioned static files | 2 (the public marketplace of 5a) | Built alongside sub-project 12, in final testing, on the branch `onboarding`, not yet on `main`. No spec of its own: `docs/runbooks/dev-setup.md`, section 23, describes it. Three placeholder photographs must be replaced before launch |

Statuses in this table are as of 2026-12-24.

The blueprint's MVP must-haves are covered by sub-projects 1 to 4, plus basic rent tracking (6) and issue reporting (8).

## 5. What the blueprint changes in the built sub-projects

Nothing built has to be undone. The changes land in later sub-projects:

| Built behaviour | Change | Where |
|---|---|---|
| Every landlord sits under an agency; only agency staff create properties and listings | A landlord can open their own workspace and create properties and listings there | 3 |
| Agency staff can reach every property in their agency | Landlords can see which agency members can access their property (transparency). Landlord-granted granular permissions and withdrawal come later | 3, then 10 |
| A draft tenancy can be activated whenever staff choose | Activation requires a completed agreement. Tenancies already active before sub-project 4 are not affected | 4 |
| Deleting a draft tenancy removes it | When an agreement with any uploaded file exists, the draft is cancelled (kept for history) instead of deleted | 4 |
| No emails apart from Cognito's own | Basic transactional emails for agreement steps | 4 |
| Applicants reach a listing only by its link | Public browse and search, and viewing requests before applying | 5 |
| The application record has no viewing | Viewing date and outcome added to the application | 5 |
| `approval_authority` already defaults to `landlord` and properties already carry `jurisdiction` | No change needed: matches the blueprint | - |

## 6. Decisions still open (from the blueprint section 17)

To be settled before or during the sub-project named:

- Initial launch jurisdiction and first pilot customer segment (before go-live).
- Final product name, brand and domain (before go-live).
- Supported agreement file formats, size limits and document retention period (4; proposals in the Agreements spec).
- How many tenant and landlord signatures the first release tracks (4; proposal: every tenant on the tenancy, plus optional landlord and other parties).
- Whether e-signature is offered alongside re-upload (proposal: deferred to 10).
- Payment provider, identity verification provider (6 and 10).
- Pricing and support model (11).
- Public listings delivery option, the former L1 (5).
