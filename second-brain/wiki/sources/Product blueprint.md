---
address: c-000014
type: source
title: "Product blueprint"
created: 2026-12-15
updated: 2026-12-15
status: developing
tags:
  - source
  - property-platform
related:
  - "[[Roles and permissions]]"
  - "[[Rental lifecycle]]"
  - "[[Agreement workflow]]"
  - "[[Access enforcement and data isolation]]"
  - "[[Product roadmap]]"
claim_ids:
  - clm-bp-three-roles
  - clm-bp-no-agreement-library
  - clm-bp-no-technician-marketplace
  - clm-bp-not-legal-advice
source_type: document
source_key: blueprint
date_published: 2026-11
---

# Product blueprint

**What it is:** the "Updated product concept and functional blueprint" for the property management platform, version 2.0, dated November 2026. It describes itself as a product concept, not legal advice or a final technical specification, prepared for discussion, prototyping and development planning.

**Scope:** 17 sections covering vision, scope, roles and portals, listings and applications, the agreement workflow, rent, inspections, issues and complaints, communications, renewals and move-out, security and privacy, data model, suggested stack, MVP roadmap, and business model.

## Key points

- The principal change in version 2.0 is the agreement process: agencies upload their own agreement documents; the platform does not pre-load or generate country-specific legal agreements. Tenants download, sign and re-upload the signed copy to the same tenancy record.
- Three customer roles: landlord, tenant and agency.
- Explicit exclusions: no agreement template library, no platform-generated legal agreement, no technician or contractor accounts, directory, marketplace, dispatch or payments.
- A 10-step core tenancy lifecycle runs from listing to renewal or move-out (see [[Rental lifecycle]]).
- A capability table assigns actions per role; agency access must rest on a documented management relationship and landlord-granted permissions, which landlords can review or withdraw (see [[Roles and permissions]]).
- An eight-status agreement model, immutable file versions, and a list of things the platform must not do (see [[Agreement workflow]]).
- Security: role-based and property-level access enforced on the server, MFA for privileged users and agency staff, encryption, malware scanning, audit logs (see [[Access enforcement and data isolation]]).
- Finance: record rent and payments, avoid holding customer funds.
- UK note: England, Wales, Scotland and Northern Ireland have distinct legal frameworks; local advice is needed before launch.
- Suggested stack: React / Next.js, React Native, Node.js / NestJS, PostgreSQL.
- Seven MVP phases from Foundation to Expansion (see [[Product roadmap]]).
- Indicative pricing: landlord £5 to £15 per month, agency £79 to £249+ per month, tenants free.
- A list of decisions to confirm before development (launch jurisdiction, file formats, landlord approval of every agreement, signature counts, e-signature, providers, pricing).
