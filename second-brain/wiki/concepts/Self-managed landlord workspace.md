---
address: c-000007
type: concept
title: "Self-managed landlord workspace"
created: 2026-12-15
updated: 2026-12-27
status: developing
tags:
  - concept
  - property-platform
related:
  - "[[Roles and permissions]]"
  - "[[Access enforcement and data isolation]]"
  - "[[Product roadmap]]"
  - "[[Agreement workflow]]"
sources:
  - "[[Self-managing landlords design]]"
  - "[[Product roadmap design]]"
  - "[[Landlord own properties design]]"
  - "[[Agreements design]]"
  - "[[Local development runbook]]"
  - "[[Dev environment runbook]]"
  - "[[Product blueprint]]"
claim_ids:
  - clm-sw-one-per-user
  - clm-sw-private-landlord-label
  - clm-sw-no-team-page
  - clm-sw-owner-uploads-agreements
  - clm-sw-erase-owner-refused
---

# Self-managed landlord workspace

## Why it exists

The [[Product blueprint]] treats landlords as customers ("a landlord or authorised agency creates a property profile") and prices an individual landlord subscription. Before sub-project 3 every landlord sat under an agency. The [[Product roadmap design]] made self-managing landlords the next sub-project, before Agreements, so agreements are built once for both kinds of workspace.

## Model

The [[Self-managing landlords design]] models the landlord's workspace as an `agencies` row with `kind = 'self_managed'` and an `owner_user_id`. This was chosen over a nullable `agency_id` (which would rewrite RLS, composite keys and the isolation matrix) and over separate landlord tables (which would duplicate every module).

| Aspect | Rule | Source |
|---|---|---|
| Who can create | Any signed-in user, one workspace each; a second attempt returns 409 `workspace-exists` | [[Self-managing landlords design]], [[Dev environment runbook]] |
| Role | `owner_landlord`, active in exactly one workspace, the one they own | [[Self-managing landlords design]] |
| MFA | Not required, by owner decision of 2026-12-16 ([[Public marketplace design]]). The original design required TOTP | [[Self-managing landlords design]], [[Dev environment runbook]] |
| Approving tenants | `approval_authority` fixed to `landlord` by a database trigger; owner and co-owners always decide | [[Self-managing landlords design]] |
| Public listings | Show `public_label`, default "Private landlord", never the owner's name or email | [[Self-managing landlords design]], [[Dev environment runbook]] |
| Co-owners | Invited from a property's Landlords card and get the `landlord` role for that property | [[Dev environment runbook]] |
| Agreements | The `owner_landlord` uploads and runs the agreement workflow; no landlord approval step | [[Agreements design]] |
| Erasure | Erasing the owner is refused while the workspace has any property, archived or not | [[Self-managing landlords design]], [[Dev environment runbook]] |
| Closing a workspace | Not built; deferred to sub-project 10 | [[Dev environment runbook]] |

## Spec versus later rulings

The spec originally gave owners `staff.view`, a restricted `staff.invite`, a Team page showing co-owners and a "Co-owners" navigation item. Its own banner says a plan overview supersedes this: owners have no staff permissions and no Team page, and co-owners are invited from a property's Landlords card. The [[Dev environment runbook]] matches the overview and lists the owner navigation as Dashboard, Properties, Listings, Applications, Tenancies, People (coming soon) and Profile. The spec's navigation lists People without "coming soon" and includes Co-owners.

## Agency access transparency

The same sub-project gives a landlord in an agency workspace a read-only "Who can access this property" card: agency name, when they became a landlord of the property, and active agency admins and staff by name and role, no emails. Opening it is audited as `property.access_view`.

## Relation to landlords inside an agency

The [[Landlord own properties design]] is separate: it lets `landlord` users inside an agency add and edit properties and run listings with `_own` permissions, and states that `owner_landlord` workspaces are unchanged.

## Local trial

The [[Local development runbook]] walks through sign-up, "Manage my own properties", TOTP enrolment, and adding a property with no landlord or "who decides" step; the apply page then shows "Private landlord".

## Synthesis

- Reusing the agency row is the key design move: it gives self-managed landlords the full isolation guarantees with almost no new security surface.
- The blueprint's landlord-granted agency permissions and withdrawal are not part of this; only transparency is delivered now.
