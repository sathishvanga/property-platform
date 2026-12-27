---
type: question
title: "Prototype ideas pending approval"
created: 2026-12-15
updated: 2026-12-15
status: seed
tags:
  - question
  - property-platform
related:
  - "[[Rental lifecycle]]"
  - "[[Agreement workflow]]"
  - "[[Product roadmap]]"
  - "[[Public listings marketplace decisions]]"
sources:
  - "[[Product blueprint]]"
---

# Prototype ideas pending approval

Ideas from an earlier claude.ai design-prototype chat (a clickable mock-up of the agency, landlord and tenant apps, not real code). The project rule is to build only what the [[Product blueprint]] describes unless the owner explicitly approves an addition, so the two ideas not in the blueprint wait for that approval.

## Not in the blueprint: need explicit approval

1. **Property selector shared across screens.** One property dropdown at the top of Dashboard, Agreements, Finance, Inspections, Issues, Applications, Documents, Messages and Activity. The choice persists across screens until "All properties" is picked. Not shown on Properties, Profile or tenant screens (a tenant has one property). A landlord sees only their own properties in the list.
2. **Full tenancy record as a PDF.** One downloadable record holding the tenancy details, every agreement version, payments and receipts, inspections, issues, and notice and move-out dates. Available to the tenant, the agency and the landlord at any time, not only after move-out.

## In the blueprint: belongs to planned sub-projects

- **Notice to vacate.** After the agreement is complete, the tenant gives notice with an intended move-out date and an optional reason; the agency and landlord are notified, a check-out inspection is booked, and the agency confirms the property is vacated to close the tenancy. The prototype used a 30-day notice period as a placeholder; whether the agency sets it per tenancy is undecided. This maps to the blueprint's renewals and move-out section (section 12) and roadmap sub-project 9.
- **Security and holding deposit per property** in a finance view. The real app records deposit terms on listings and tenancies but does not track deposits yet; this belongs to the rent and payments sub-project.
- **Agreement version history** (1.0 to 2.1 in the prototype) belongs to the [[Agreement workflow]] sub-project.
