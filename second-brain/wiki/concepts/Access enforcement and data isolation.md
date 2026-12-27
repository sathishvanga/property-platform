---
address: c-000001
type: concept
title: "Access enforcement and data isolation"
created: 2026-12-15
updated: 2026-12-15
status: developing
tags:
  - concept
  - property-platform
related:
  - "[[Roles and permissions]]"
  - "[[Self-managed landlord workspace]]"
  - "[[Environments and deployment]]"
sources:
  - "[[Product blueprint]]"
  - "[[Foundation design]]"
  - "[[Properties and tenancies design]]"
  - "[[Self-managing landlords design]]"
  - "[[Landlord own properties design]]"
  - "[[Agreements design]]"
  - "[[Dev environment runbook]]"
claim_ids:
  - clm-ai-server-enforced
  - clm-ai-rls-unset-zero-rows
  - clm-ai-404-for-others
  - clm-ai-user-only-session
  - clm-ai-isolation-matrix
  - clm-ai-require-resource-built-later
---

# Access enforcement and data isolation

## Blueprint requirements

The [[Product blueprint]] asks for role-based and property-level access enforced on the server, MFA for privileged users and agency staff, encryption in transit and at rest, signed download links, malware scanning, and audit logs for document access, uploads, downloads, approvals and status changes. Its testing checklist includes role and property-level permission tests and cross-tenant and cross-agency data isolation tests. The agency portal must keep each agency's records separate.

## Layers as designed

| Layer | Mechanism | Source |
|---|---|---|
| Authentication | Cognito; server-side sessions in Redis; `__Host-session` cookie; CSRF token on writes; bearer tokens for future mobile | [[Foundation design]] |
| Permission check | One dependency resolves user, active membership and permissions; missing permission gives 403 and an audit row with `outcome=denied` | [[Foundation design]] |
| Application filter | Repositories always filter by the active `agency_id`; references to another agency are refused, never silently re-scoped | [[Foundation design]] |
| Database RLS | Row-level security enabled and forced on every agency-owned table, keyed on `app.agency_id`; app connects as `app_user` without `BYPASSRLS`; unset scope returns zero rows | [[Foundation design]] |
| Composite keys | Child rows carry `agency_id` in foreign keys, so cross-agency links cannot be inserted | [[Foundation design]] |
| Per-record access | Resource resolvers: landlords see their properties, tenants their tenancies, applicants their applications; unknown and other people's ids both return 404 | [[Properties and tenancies design]] |
| Own-property writes | `_own` permissions require being a landlord of the property; other landlords' ids return 404 | [[Landlord own properties design]] |
| Document files | Immutable file rows, append-only events, downloads only after a permission check and only for clean files | [[Agreements design]] |
| Network | ALB admits only CloudFront plus a secret origin header; database and Redis private | [[Foundation design]], [[Dev environment runbook]] |

## User-only sessions

A person who has signed up but has no membership gets a session with no agency scope, accepted only by `/me`, logout and the apply endpoint, so it cannot read agency data. Self sign-up on its own gives no access; an `applicant` membership is created only on submitting an application to a published listing ([[Properties and tenancies design]], [[Dev environment runbook]]).

## Workspaces reuse agency isolation

A self-managed landlord's workspace is an `agencies` row, so RLS, composite keys and the isolation matrix apply unchanged. Agency staff never see a self-managed workspace's records and the owner never sees an agency's ([[Self-managing landlords design]], [[Dev environment runbook]]).

## Audit and personal data

`audit_log` is append-only (`app_user` has INSERT and SELECT only). Audit metadata carries ids, statuses and reasons, never names, emails, incomes or free text. Personal data lives in `users` (and some application fields), and erasure blanks it while keeping foreign keys ([[Foundation design]], [[Properties and tenancies design]]). Logs mask emails and names.

## Testing

The isolation matrix tests every endpoint against every role, own agency versus another agency, plus direct SQL tests as `app_user`; any cross-agency read or write fails the build ([[Foundation design]]). Each later sub-project extends it: resolver cross-access cases, `owner_landlord` with cookie and bearer, landlord `_own` cases, and every agreement route. The [[Dev environment runbook]] lists the matrix passing in CI as part of the Definition of Done.

## Synthesis

- Isolation is defence in depth: even if an application-layer filter is missed, forced RLS returns nothing outside the session's agency.
- The [[Foundation design]] describes `require_resource` as a Foundation extension point, while the [[Properties and tenancies design]] says it was described but not built until sub-project 2. Both are recorded.
- Within one agency, isolation between agency staff and landlords' properties is by permission and resolver, not by RLS. Blueprint-style landlord-granted limits on agency staff are not yet built (see [[Roles and permissions]]).
