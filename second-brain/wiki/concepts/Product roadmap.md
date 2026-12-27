---
address: c-000004
type: concept
title: "Product roadmap"
created: 2026-12-15
updated: 2026-12-27
status: developing
tags:
  - concept
  - property-platform
related:
  - "[[Rental lifecycle]]"
  - "[[Agreement workflow]]"
  - "[[Self-managed landlord workspace]]"
  - "[[Open questions]]"
sources:
  - "[[Product blueprint]]"
  - "[[Product roadmap design]]"
  - "[[Foundation design]]"
  - "[[Properties and tenancies design]]"
  - "[[Dev environment runbook]]"
  - "[[Public marketplace design]]"
claim_ids:
  - clm-pr-status-dec-2026
  - clm-pr-blueprint-seven-phases
  - clm-pr-viewings-after-agreements
  - clm-pr-foundation-list-superseded
  - clm-pr-stack-differs
---

# Product roadmap

## Blueprint phases

The [[Product blueprint]] (section 16) proposes seven phases:

| Phase | Scope |
|---|---|
| 1. Foundation | Accounts, roles, agencies, landlords, properties and listings |
| 2. Lettings | Search, viewing requests, applications and decisions |
| 3. Agreements | Agency upload, tenant download, signed re-upload, review, version history and audit |
| 4. Tenancy operations | Tenant dashboard, rent schedules, payment records, notifications |
| 5. Property oversight | Inspections, reports, issues and complaints |
| 6. Tenancy closure | Renewals, notices, check-out and archive |
| 7. Expansion | Local configuration, currencies, language, integrations |

## The project's sub-projects

The [[Product roadmap design]] (approved 2026-12-13) maps these to numbered sub-projects. Statuses are those of the version dated 2026-12-24:

| # | Sub-project | Blueprint phase | Status in the roadmap |
|---|---|---|---|
| 1 | Foundation | 1 | Built |
| 2 | Properties and tenancies | 1 and 2 | Built; public listings delivery moved to 5 |
| 3 | Self-managing landlords | 1, 3 permission model | Built |
| 4 | Agreements | 3 | Built |
| 5 | Viewings and listing search | 2 | Built (5a public marketplace and operators, 5b viewings) |
| 6 | Rent and money | 4 | Built as records only; no money is collected or held |
| 7 | Messages and notifications | 4 | Messages, notifications and activity timelines built; push and SMS not started |
| 8 | Inspections, issues and complaints | 5 | Built |
| 9 | Renewals and move-out | 6 | Built |
| 10 | Expansion | 7 | Not started |
| 11 | Subscriptions and billing | Business model | Not started; needs a payment provider decision |
| 12 | Agency onboarding and people | 1 | Built |
| - | Public site redesign | 2 | Built; three placeholder photographs must be replaced before launch |

The 2026-12-24 roadmap lists activity timelines, sub-project 12 and the public site redesign as not yet on `main`. A check of the repository on 2026-12-27 found all their branches merged.

The roadmap says the blueprint's MVP must-haves are covered by sub-projects 1 to 4, plus basic rent tracking (6) and issue reporting (8).

Historical note (2026-12-15): the self-managing landlords and agreements specs themselves carry "approved 2026-12-13", and the [[Dev environment runbook]] describes the self-managing landlords release arriving through `Deploy dev` with migration 0011. The roadmap table still labels both as "Draft spec".

## Where the order differs

This compares the blueprint with the first roadmap. The owner later moved viewings and search ahead of Agreements ([[Public listings marketplace decisions]]).

| Difference | Detail |
|---|---|
| Viewings after agreements | Blueprint phase 2 (search and viewings) precedes Agreements (phase 3). The project built applications in sub-project 2 but put viewings and public search in sub-project 5, after Agreements (4) |
| Self-managing landlords inserted | Sub-project 3 has no blueprint phase of its own; it draws on phase 1 (landlord as customer) and the section 3 permission model |
| Phase 4 split | Tenancy operations become two sub-projects, Rent and money (6) and Messages and notifications (7) |
| Basic email early | Agreements (4) brings basic transactional email before the full notifications sub-project |
| Billing | Not a blueprint phase; added as sub-project 11 |

## Earlier plan

The [[Foundation design]] originally listed six sub-projects: Foundation, Properties and tenancies, Agreements (3), Issues and inspections (4), Money (5), Messages and notifications (6). Its update note and the [[Properties and tenancies design]] alignment table record the renumbering (Agreements to 4, Rent and money to 6, Messages to 7).

## Technology

The blueprint suggests React / Next.js, React Native and Node.js / NestJS. The project keeps FastAPI, React with Vite, PostgreSQL and AWS, treating the blueprint's choices as suggestions; a native mobile app stays a later sub-project against the same API ([[Product roadmap design]]).

## Synthesis

- The re-ordering is deliberate: building self-managed workspaces before agreements avoids building the agreement workflow twice.
- Blueprint phases 1 to 6 are now covered. What remains is expansion (10), billing (11), push and SMS, and the launch decisions in [[Open questions]].
