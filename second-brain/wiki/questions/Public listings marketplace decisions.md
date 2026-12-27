---
type: question
title: "Public listings marketplace decisions"
created: 2026-12-15
updated: 2026-12-27
status: developing
tags:
  - question
  - decision
  - property-platform
related:
  - "[[Product roadmap]]"
  - "[[Rental lifecycle]]"
  - "[[Roles and permissions]]"
  - "[[Business model and comparable platforms]]"
  - "[[Open questions]]"
sources:
  - "[[Product blueprint]]"
  - "[[Product roadmap design]]"
  - "[[Properties and tenancies design]]"
  - "[[Public marketplace design]]"
---

# Public listings marketplace decisions

Decisions the product owner made in conversation on 2026-12-15, before the search and viewings sub-project was specified. They are owner decisions, not source evidence, so no claims were added to the claim ledger.

## Decided

| Decision | Detail |
|---|---|
| Browsing listings is public | Anyone can browse and search available properties without signing in. Signing in is needed only to request a viewing or to apply. |
| One marketplace | A single site-wide search across every agency and private landlord, not a separate page per agency. |
| Build order | Search and viewings (roadmap sub-project 5) is built before Agreements (sub-project 4), following the blueprint's phase 2 "Lettings: search, viewing requests, applications and decisions". |
| Privacy stays as today | Public pages show the area and postcode district only, never the street, and no landlord name for private landlords. |

## Who "we" are

The platform owner is the operator of the platform, not a letting agency. The [[Product blueprint]] implies this without naming an operator:

- Section 6 asks the agency portal to keep "each agency's records separate from other agencies", so many agencies share one platform.
- Section 17 lists agency subscriptions (about £79 to £249+ a month), individual landlord subscriptions (about £5 to £15 a month) and free tenant access.

The blueprint defines no operator role. The operator role has since been added, and agencies can sign up by themselves (sub-project 12). Billing is still sub-project 11.

## Answered since

The [[Public marketplace design]] (2026-12-16) answers the three questions below: operator tools are included, the public site is a separate server-rendered site, and the launch is UK first.

## Open on 2026-12-15, now answered

1. **Operator tools in the marketplace.** With one public marketplace the operator becomes responsible for what it shows. Should sub-project 5 include a small operator role (report a listing, take a listing down), which would also cover the blueprint's "listing is reviewed and published" step as review after publication? **Answer: yes, included.**
2. **How public pages are delivered** (public API plus the single-page app, pre-rendered pages for search engines, or a separate site). **Answer: a separate Next.js site.**
3. **Launch country.** The blueprint is written for the UK, but its section 17 leaves the launch jurisdiction open, and the owner was weighing India as well. **Answer: UK first.** See [[Business model and comparable platforms]].

## Effect on existing pages

Both are now built, so the order no longer matters. [[Product roadmap]] holds the current statuses.
