---
address: c-000005
type: concept
title: "Rental lifecycle"
created: 2026-12-15
updated: 2026-12-27
status: developing
tags:
  - concept
  - property-platform
related:
  - "[[Agreement workflow]]"
  - "[[Roles and permissions]]"
  - "[[Product roadmap]]"
sources:
  - "[[Product blueprint]]"
  - "[[Properties and tenancies design]]"
  - "[[Agreements design]]"
  - "[[Product roadmap design]]"
  - "[[Landlord own properties design]]"
  - "[[Public marketplace design]]"
  - "[[Product guide]]"
claim_ids:
  - clm-rl-ten-steps
  - clm-rl-approve-creates-draft
  - clm-rl-no-overlap
  - clm-rl-viewings-later
  - clm-rl-listing-review-step
---

# Rental lifecycle

## The blueprint's lifecycle

The [[Product blueprint]] describes a 10-step core tenancy lifecycle:

1. A landlord or authorised agency creates a property profile and publishes a listing.
2. A prospective tenant requests a viewing and submits an application.
3. The agency reviews the application and obtains landlord approval where required.
4. The parties agree the commercial tenancy terms.
5. The agency uploads its own unsigned agreement for the relevant jurisdiction.
6. The tenant downloads, signs and re-uploads it to the tenancy record.
7. The agency checks the returned file, requests corrections, coordinates remaining signatures.
8. The final executed agreement is made available to authorised users.
9. During the tenancy, rent, inspections, issues, complaints and communications are managed in the platform.
10. At renewal or move-out, updated documents and records are added to the tenancy history.

Its listing workflow (section 7) adds that the listing "is reviewed and published", the agency coordinates viewings and records outcomes, and after approval the platform creates or activates the tenancy record and opens the agreement workflow.

## How the specs implement it

| Stage | Built or designed behaviour | Source |
|---|---|---|
| Property | Agency staff create properties; landlords in an agency can also add their own; owners in a self-managed workspace too | [[Properties and tenancies design]], [[Landlord own properties design]] |
| Listing | `draft`/`published`/`closed`; publish needs at least one photo and a vacant property on `available_from`; at most one non-closed listing per property | [[Properties and tenancies design]] |
| Landlord listing | Goes live straight away, no agency approval step | [[Landlord own properties design]] |
| Discovery | Public search and listing pages, no sign-in needed | [[Public marketplace design]] |
| Viewings | Built: the applicant asks, staff offer a time and record the outcome | [[Product guide]] |
| Application | `submitted` to `under_review` to `approved`/`rejected`/`withdrawn`; manual checks checklist; approval needs all required checks passed | [[Properties and tenancies design]] |
| Approval | Creates a `draft` tenancy from the listing's rent and the move-in date; stops new applications on the listing | [[Properties and tenancies design]] |
| Agreement | One agreement per tenancy, created with the draft tenancy | [[Agreements design]] |
| Activation | Needs at least one tenant and one lead, no overlapping active tenancy, and (from sub-project 4) a `completed` agreement | [[Properties and tenancies design]], [[Agreements design]] |
| Active | Rent, frequency and dates frozen; corrections mean ending and re-creating | [[Properties and tenancies design]] |
| End | `ended_on` and a reason; tenant memberships removed if no other active tenancy | [[Properties and tenancies design]] |
| Cancel | A draft with an uploaded agreement file is cancelled, not deleted | [[Agreements design]] |

Rent records, inspections, issues, complaints, messages, renewals and move-out (blueprint steps 9 and 10) are built too; see [[Product as built]].

## Synthesis

- The specs split the blueprint's "creates or activates the tenancy record" into two moments: approval creates a draft, and activation waits for a completed agreement. This ordering matches blueprint steps 4 to 8 happening before occupation, but it is the specs' interpretation.
- Blueprint step 2 (viewing then application) is now possible. A viewing is optional: people can apply without one.
- The blueprint says listings are "reviewed and published"; the [[Landlord own properties design]] publishes landlord listings with no agency review. The [[Public marketplace design]] settles this: review happens after publication, when a listing is reported.
- The no-overlap rule for active tenancies is enforced in the database with an exclusion constraint.
