---
address: c-000017
type: source
title: "Self-managing landlords design"
created: 2026-12-15
updated: 2026-12-15
status: developing
tags:
  - source
  - property-platform
related:
  - "[[Self-managed landlord workspace]]"
  - "[[Roles and permissions]]"
  - "[[Access enforcement and data isolation]]"
claim_ids:
  - clm-sm-workspace-as-agency-row
  - clm-sm-superseded-in-part
  - clm-sm-owner-mfa
  - clm-sm-access-transparency
source_type: document
source_key: selfmanaged
date_published: 2026-12-13
---

# Self-managing landlords design

**What it is:** the design spec for sub-project 3, approved 2026-12-13 with its open questions resolved by the proposals. A banner states it is superseded in part by a plan overview document: owners have no staff permissions and no Team page, co-owners are invited from a property's Landlords card, and in a self-managed workspace the owner and co-owners always decide. Sections 2, 3, 4.2 and 6 are affected.

**Scope:** lets a landlord manage their own properties without an agency, and gives landlords under an agency visibility of who can access their properties.

## Key points

- A self-managed landlord is modelled as a workspace: an `agencies` row with `kind = 'self_managed'`, owned by the landlord, so existing RLS, permissions, flows, retention and the isolation matrix work unchanged.
- Rejected alternatives: nullable `agency_id` on properties (rewrites RLS and composite keys) and separate landlord-only tables (duplicates every module).
- Any signed-in user can create one workspace; a second attempt returns 409.
- New role `owner_landlord` with agency capabilities over lettings within their own workspace; TOTP is required for it.
- `approval_authority` is fixed to `landlord` in self-managed workspaces, enforced by a database trigger.
- Public listings show a `public_label`, default "Private landlord", never the owner's name unless changed.
- Agency access transparency: a landlord under an agency sees, per property, the agency name, "managed since", and active agency admins and staff (name and role, no emails). Audited as `property.access_view`.
- Landlord-granted granular permissions, withdrawing an agency, and moving properties between workspaces are deferred to sub-project 10.
- Erasing an owner is refused while their workspace has any property.
- Co-owners act as landlords do (view and decide); agency takeover is deferred.

Feeds: [[Self-managed landlord workspace]], [[Roles and permissions]], [[Access enforcement and data isolation]].
