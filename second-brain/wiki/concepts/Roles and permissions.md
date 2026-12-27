---
address: c-000006
type: concept
title: "Roles and permissions"
created: 2026-12-15
updated: 2026-12-27
status: developing
tags:
  - concept
  - property-platform
related:
  - "[[Access enforcement and data isolation]]"
  - "[[Self-managed landlord workspace]]"
  - "[[Agreement workflow]]"
  - "[[Rental lifecycle]]"
sources:
  - "[[Product blueprint]]"
  - "[[Foundation design]]"
  - "[[Properties and tenancies design]]"
  - "[[Self-managing landlords design]]"
  - "[[Landlord own properties design]]"
  - "[[Agreements design]]"
  - "[[Dev environment runbook]]"
  - "[[Public marketplace design]]"
  - "[[Product guide]]"
claim_ids:
  - clm-rp-permissions-not-roles
  - clm-rp-preset-roles
  - clm-rp-decide-rule
  - clm-rp-landlord-granted-deferred
  - clm-rp-mfa-roles
---

# Roles and permissions

## What the blueprint asks for

The [[Product blueprint]] names three customer roles: landlord, tenant and agency. Its capability table (section 3) includes:

| Capability | Landlord | Tenant | Agency |
|---|---|---|---|
| Create property listing | Yes | No | Yes, if authorised |
| Submit application | No | Yes | No |
| Approve tenant | Yes | No | Only if delegated |
| Upload unsigned agreement | Yes / agency | No | Yes, if authorised |
| Upload signed agreement | If signing party | Yes | If authorised / final copy |
| Update issue status | Yes | No | Yes, if authorised |
| Manage agency staff | No | No | Yes |

Its permission model says agency access must rest on a documented management relationship and landlord-granted permissions; landlords can see which agency and staff have access and review or withdraw permissions; agency staff permissions can be divided into applications, agreements, finance, inspections, complaints and reporting; tenants see only their own tenancy.

## What the specs build

**Preset roles.** The [[Foundation design]] seeds `agency_admin`, `agency_staff`, `landlord` and `tenant` as global presets; per-agency custom roles are a future extension. The [[Properties and tenancies design]] adds `applicant`; the [[Self-managing landlords design]] adds `owner_landlord`.

**Permissions, not role names.** Code checks permission keys, never role names, and permissions are read from the database on every request, so revoking a membership takes effect on the next request ([[Foundation design]]).

**Permission keys by sub-project.**

| Source | Keys |
|---|---|
| [[Foundation design]] | `staff.view`, `staff.invite`, `staff.remove`, `audit.view`, `profile.view` |
| [[Properties and tenancies design]] | `properties.view/manage/set_approval`, `tenancies.view/manage`, `listings.manage`, `applications.view/review/decide/apply`, `people.view`, `personal_data.erase` |
| [[Agreements design]] | `agreements.view/manage/approve/sign` |
| [[Landlord own properties design]] | `properties.manage_own`, `listings.manage_own` (granted to `landlord`) |

**Decide rule.** Per property, `approval_authority` (default `landlord`) decides who approves applications: a landlord of the property when it is `landlord`, agency roles when it is `agency`. Other attempts return 403 and are audited. Only a landlord of the property can change it ([[Properties and tenancies design]]).

**Landlords inside an agency.** The [[Landlord own properties design]] lets a `landlord` add properties, edit them and run their listings through the `_own` permissions, while archiving, landlord management, tenancies and the team stay with the agency.

**Owners.** `owner_landlord` has agency lettings capabilities in its own workspace only. The original spec also gave it `staff.view` and a restricted `staff.invite`; a later plan overview, reflected in the [[Dev environment runbook]], removes staff permissions and the Team page (see [[Self-managed landlord workspace]]).

**Platform operator.** A separate platform role, not an agency membership. It approves agencies to advertise, handles reported listings and looks up accounts, and cannot open tenancies, rent, messages or agreements ([[Public marketplace design]], [[Product guide]]).

**Two-factor sign-in.** Not required for anyone, by owner decision of 2026-12-16 ([[Public marketplace design]]). This replaces the earlier plan, kept here for history: TOTP required for `agency_admin` and `agency_staff` ([[Foundation design]]) and for `owner_landlord` ([[Self-managing landlords design]]); optional for landlords and tenants. The blueprint asks for MFA for "privileged users and agency staff".

**Agreements.** Agency admin or staff with `agreements.manage` upload and run the workflow; the landlord approves where required; tenants upload only to their own signer record ([[Agreements design]]).

## Synthesis

- The blueprint's coarse three-role table is implemented as a finer permission model with six preset agency roles, plus the platform operator. The two extra roles (`applicant`, `owner_landlord`) come from the specs, not the blueprint.
- The blueprint's "landlord-granted permissions" and the split of agency staff permissions by area are not built. The [[Self-managing landlords design]] and [[Landlord own properties design]] both defer them to sub-project 10; the built model gives agency roles agency-wide access, with only read-only transparency for landlords. This is a known departure, recorded in [[Open questions]].
- The blueprint's "Approve tenant: Only if delegated" for agencies matches the `approval_authority` rule closely.
