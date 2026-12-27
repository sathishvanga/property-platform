---
address: c-000012
type: source
title: "Landlord own properties design"
created: 2026-12-15
updated: 2026-12-15
status: developing
tags:
  - source
  - property-platform
related:
  - "[[Roles and permissions]]"
  - "[[Rental lifecycle]]"
  - "[[Self-managed landlord workspace]]"
claim_ids:
  - clm-lo-own-permissions
  - clm-lo-listing-live-immediately
  - clm-lo-agency-retains
source_type: document
source_key: landlordown
date_published: 2026-12-15
---

# Landlord own properties design

**What it is:** a design note titled "Landlords manage their own properties inside an agency", dated 2026-12-15, status "approved approach (approach 1, 'own' permissions)".

**Why:** the [[Product blueprint]] gives the landlord "Create property listing: Yes", its lifecycle step 1 says a landlord or authorised agency creates a property profile and publishes a listing, and section 4 lists "Create or approve a listing" as a landlord action. Before this change a landlord under an agency could only view linked properties, decide applications where the landlord decides, and change who decides. Private-landlord (`owner_landlord`) workspaces are unchanged.

## Key points

- A landlord can add a property to their agency, edit its details, and run its listing (create, edit, photos, publish, close).
- A landlord's listing goes live straight away; there is no agency approval step. The agency sees landlord-added properties and listings immediately and can edit or close them.
- Archiving, managing landlords, setting the primary landlord, tenancies and the team stay with the agency.
- Migration `0012_landlord_own_properties` adds `properties.manage_own` and `listings.manage_own`, granted to `landlord`; the agency-wide `properties.manage` and `listings.manage` keep their meaning.
- A request is allowed with the agency-wide permission, or with the `_own` permission and being a landlord of the property. Ids the caller cannot see return 404; archive and landlord management return 403 for landlords.
- A landlord adding a property becomes its only, primary landlord and must start with `approval_authority = landlord`; other values return 422. They can change it later.
- Row-level security still scopes everything to the agency; the isolation matrix lists the new cases.
- Frontend: landlord sidebar gains Listings; wording stays agency wording.
- Out of scope: agency approval of landlord listings, landlords withdrawing agency access, splitting staff permissions by area, landlord-created tenancies.

Feeds: [[Roles and permissions]], [[Rental lifecycle]], [[Self-managed landlord workspace]].
