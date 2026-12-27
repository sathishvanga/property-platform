---
address: c-000015
type: source
title: "Product roadmap design"
created: 2026-12-15
updated: 2026-12-27
status: developing
tags:
  - source
  - property-platform
related:
  - "[[Product roadmap]]"
  - "[[Self-managed landlord workspace]]"
  - "[[Agreement workflow]]"
claim_ids:
  - clm-rm-supersedes-foundation-list
  - clm-rm-selfmanaged-before-agreements
  - clm-rm-keep-stack
source_type: document
source_key: roadmap
date_published: 2026-12-13
---

# Product roadmap design

**What it is:** the "Product Roadmap and Blueprint v2 Alignment" design spec, approved 2026-12-13. It uses the [[Product blueprint]] (version 2.0) as its source and supersedes the sub-project table in the [[Foundation design]]; every other Foundation product decision still applies.

**Scope:** product statement, binding scope boundaries taken from the blueprint, decisions taken on 2026-12-13, the sub-project roadmap (11 items at first, 12 since), changes the blueprint makes to built behaviour, and decisions still open.

## Key points

- Product statement extends the blueprint's: agencies, or landlords managing their own properties, upload agreement documents.
- Binding boundaries: roles (landlord, tenant, agency, plus applicants), agency or self-managing landlord uploads agreements, tenant re-upload, immutable versions, no maintenance marketplace, no holding customer funds, jurisdiction as metadata only, privacy limits.
- Self-managing landlords (3) came before Agreements (4), so agreements were built once for both agency-managed and self-managed properties.
- Landlord approval of an agreement is interpreted as required when `approval_authority` is `landlord`.
- A tenancy can be activated only once its agreement is completed.
- The built stack (FastAPI, React with Vite, PostgreSQL, AWS) is kept; the blueprint's Next.js, NestJS and React Native are treated as suggestions.
- Version of 2026-12-24: sub-projects 1 to 9 and 12 are built, except push and SMS in 7; 11 (billing) is not started. The first captured version, from 2026-12-13, had only 1 and 2 built.
- Blueprint MVP must-haves are covered by sub-projects 1 to 4, plus basic rent tracking (6) and issue reporting (8).
- Nothing built has to be undone; changes land in later sub-projects.
- Open decisions: launch jurisdiction and pilot segment, product name and domain, file formats and retention, signature counts, e-signature, payment and identity providers, pricing, public listings delivery.

Feeds: [[Product roadmap]], [[Self-managed landlord workspace]], [[Agreement workflow]].
