# Properties and Tenancies Implementation Plan - Overview

> **Status (2026-12-13):** completed and merged to `main`. Kept as the record of how Properties and tenancies was built. Future work follows `docs/superpowers/specs/2026-12-13-product-roadmap-design.md`.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build sub-project 2: properties, landlords, tenancies with joint tenants, listings with photos, tenant applications with a manual checks checklist, applicant self-sign-up, personal-data erasure and application data retention.

**Architecture:** New modules in the existing FastAPI modular monolith (`properties`, `tenancies`, `listings`, `applications`, `people`), each with `router.py` / `service.py` / `repository.py` / `schemas.py` / `models.py`, plus shared infrastructure in `core` (`media.py`, `images.py`) and `access` (`resources.py` per-record access). Photos go browser -> S3 by presigned POST, are processed by the API with Pillow, and are served publicly through CloudFront only after publish. The React app gains the agency, landlord, tenant and applicant screens against the regenerated OpenAPI types.

**Tech Stack:** As the Foundation (Python 3.12, FastAPI, SQLAlchemy 2 async, Alembic, Pydantic v2, Redis, boto3; React 18, Vite, TypeScript, Tailwind, TanStack Query, openapi-fetch, MSW, Vitest; AWS CDK Python; Playwright), plus Pillow (backend) and moto (backend tests, local S3).

**Spec:** `docs/superpowers/specs/2026-12-12-properties-tenancies-design.md` (builds on `docs/superpowers/specs/2026-12-11-foundation-design.md`)

## Global Constraints

Every Foundation global constraint still applies (`docs/superpowers/plans/2026-12-11-foundation-00-overview.md`, "Global Constraints"). In particular: API prefix `/api/v1`; RFC 7807 problem JSON; lists `{"items", "next_cursor"}` with `limit` default 25 max 100; CSRF header on cookie writes; code checks permission keys never role names; agency-owned tables have `agency_id` and RLS enabled and forced; app runs as `app_user`, migrations as `app_migrator`; names, emails, incomes and free text never logged or put in audit metadata; coverage gate 85%; no company names anywhere; no em dashes in any file.

Added for this sub-project:

- Money is integer pence (`bigint` in Postgres, `int` in Python and TypeScript), `CHECK (... > 0)` for rents. Never floats.
- Dates are ISO `YYYY-MM-DD` on the wire (`date` in Pydantic); timestamps `timestamptz`.
- Every agency-owned child table has a composite foreign key that includes `agency_id`, e.g. `FOREIGN KEY (agency_id, property_id) REFERENCES properties (agency_id, id)`; parents therefore carry `UNIQUE (agency_id, id)`.
- RLS policy name `agency_isolation` on every new agency-owned table, `USING (agency_id = current_setting('app.agency_id', true)::uuid)` with the same `WITH CHECK`. Grants to `app_user` are the minimum each table needs (listed per migration).
- Unknown id and another person's id both return `404` (never `403`) for per-record access.
- S3 object keys are built only from server-generated ids (`app/listings/media_keys.py`); never from client input.
- Uploads: JPEG, PNG or WebP, at most 10 MiB (10485760 bytes), at most 40,000,000 pixels; outputs WebP `large` (max 1600 px long edge) and `thumb` (max 400 px).
- Public listing payload has exactly the fields in spec section 8 (`extra="forbid"`, field-set test).
- Settings (env prefix `PP_`): `media_bucket: str = ""`, `media_public_base_url: str = ""`, `s3_endpoint_url: str | None = None` (local and tests only), `application_retention_days: int = 180`, `apply_rate_per_hour: int = 5`.
- No new emails beyond Cognito's own (sign-up verification, invites).
- Agents never run `cdk deploy`, never call AWS. Infra is verified with the credential-free `cdk synth` from the Foundation.

## Spec clarifications adopted by the plan

1. **Tenants without an account in a draft tenancy.** `tenancy_tenants` gets a surrogate `id` PK, nullable `user_id`, and `invite_full_name` / `invite_email` (both required when `user_id` is null, both null otherwise; `CHECK` enforced). Unique (`tenancy_id`, `user_id`) where `user_id` is not null; unique (`tenancy_id`, lower(`invite_email`)) where not null. On activation, each invite row is invited through `access.service.invite_member(..., role_key="tenant")`, its `user_id` set and its invite fields cleared. Erasure and retention also blank invite fields on draft tenancies.
2. **Approval includes every joint applicant** as a tenant of the draft tenancy (those without an account as invite rows from clarification 1). Occupiers are not tenants. This supersedes "joint applicants who have accounts" in spec 5.2.
3. **Tenant route** stays `/tenancy` (the existing Foundation nav item "My Tenancy") instead of `/my-tenancy`.
4. **Resolvers decide agency-wide visibility by permission, not role:** agency-wide if `ctx.has("properties.manage")` for `property`, `tenancies.manage` for `tenancy`, `listings.manage` for `listing`, `applications.review` for `application`. `visible_ids` is synchronous (it builds a `Select`, no I/O).
5. **Local S3:** `docker-compose.yml` adds a `motoserver/moto` container on port 5000; the local API uses `PP_S3_ENDPOINT_URL=http://moto:5000`. Tests use moto in-process (`moto[s3]`).
6. **Agency slug backfill** in migration 0004: lowercase name, non `[a-z0-9]` runs replaced by `-`, trimmed to 40, de-duplicated with `-2`, `-3`.

## Cross-task contract

Exact names later tasks rely on. A task's implementer sees only their own task; these are the shared names and types.

### Backend

```python
# app/access/resources.py  (B4)
class ResourceResolver(Protocol):
    def visible_ids(self, ctx: Ctx) -> Select[tuple[UUID]] | None: ...  # None = every row in the agency
    async def can_see(self, ctx: Ctx, resource_id: UUID) -> bool: ...

def register_resolver(kind: str, resolver: ResourceResolver) -> None: ...
def visible_ids(ctx: Ctx, kind: str) -> Select[tuple[UUID]] | None: ...
async def require_resource(ctx: Ctx, kind: str, resource_id: UUID) -> None: ...  # raises NotFound
# kinds: "property" (B7), "tenancy" (B8), "listing" (B9), "application" (B10)

# app/auth/deps.py  (B5)
AuthState.membership_id: UUID | None          # None for a user-only session
@dataclass
class UserCtx:
    user_id: UUID
    db: AsyncSession
    auth: AuthState
async def require_user(...) -> UserCtx: ...   # any valid session or bearer, membership optional

# app/access/service.py  (B5)
async def grant_membership(db: AsyncSession, *, agency_id: UUID, user_id: UUID, role_key: str,
                           invited_by: UUID | None) -> repo.MembershipRow: ...   # active; idempotent
async def remove_role_membership(db: AsyncSession, *, agency_id: UUID, user_id: UUID,
                                 role_key: str) -> bool: ...                     # True if one was removed
# existing, reused: invite_member(ctx, idp, *, email, full_name, role_key) -> repo.MemberRow

# app/auth/idp.py  (B5)
class IdentityProvider(Protocol):  # existing methods plus:
    async def disable_user(self, sub: str) -> None: ...

# app/core/media.py  (B6)
@dataclass(frozen=True)
class PresignedPost:
    url: str
    fields: dict[str, str]
class MediaStore(Protocol):
    def presign_post(self, key: str, *, max_bytes: int, content_types: tuple[str, ...],
                     expires: int = 300) -> PresignedPost: ...
    def presign_get(self, key: str, *, expires: int = 300) -> str: ...
    async def get(self, key: str) -> bytes: ...
    async def put(self, key: str, data: bytes, content_type: str) -> None: ...
    async def copy(self, src: str, dst: str) -> None: ...
    async def delete(self, key: str) -> None: ...
class S3MediaStore: ...           # implements MediaStore with boto3 (calls run in a thread)
def get_media(request: Request) -> MediaStore: ...   # from app.state.media; create_app(..., media=...)
# tests/fakes.py gains FakeMediaStore (in-memory dict) and conftest fixture `media`

# app/core/images.py  (B6)
class InvalidImage(Exception): ...
@dataclass(frozen=True)
class ProcessedImage:
    large: bytes
    thumb: bytes
    width: int    # of large
    height: int
def process_image(data: bytes) -> ProcessedImage: ...

# app/listings/media_keys.py  (B6)
def upload_key(agency_id: UUID, photo_id: UUID) -> str: ...            # uploads/{agency}/{photo}
def private_key(agency_id: UUID, listing_id: UUID, photo_id: UUID, size: str) -> str: ...
def public_key(listing_slug: str, photo_id: UUID, size: str) -> str: ...  # public/{slug}/{photo}/{size}.webp
SIZES = ("large", "thumb")

# app/properties/service.py  (B7)
async def get_property_for_update(ctx: Ctx, property_id: UUID) -> PropertyRow: ...  # SELECT ... FOR UPDATE
def occupancy_expr() -> ColumnElement[str]: ...   # 'occupied' | 'vacant' as of today

# app/tenancies/service.py  (B8)
@dataclass(frozen=True)
class TenantSpec:
    user_id: UUID | None
    full_name: str | None   # required when user_id is None
    email: str | None       # required when user_id is None
    is_lead: bool
async def create_draft_tenancy(ctx: Ctx, *, property_id: UUID, start_date: date, end_date: date | None,
                               rent_pence: int, rent_frequency: str, notice_period_days: int,
                               tenants: list[TenantSpec], application_id: UUID | None = None) -> UUID: ...

# app/people/erasure.py  (B12)
async def blank_application_personal_data(db: AsyncSession, *, application_ids: list[UUID]) -> None: ...
async def erase_person(ctx: Ctx, idp: IdentityProvider, *, user_id: UUID, confirm_name: str) -> None: ...

# CLI commands (app/cli.py): retry-erasure-disable <user_id> (B12), purge-applications (B13)
```

Module layout for each new module: `app/<module>/{__init__,models,repository,service,schemas,router}.py`; routers are included in `app/main.py`; models are imported in `app/models_registry.py` (created in B2) so Alembic metadata sees them.

### API schemas (Pydantic class names = OpenAPI component names the frontend uses)

Field lists are exact; `?` marks nullable. Names of people are resolved server-side; an erased person's name is returned as `"Erased person"` and email as `null`.

| Schema | Fields |
|---|---|
| `PropertyIn` (B7) | `reference?`, `address_line1`, `address_line2?`, `town`, `postcode`, `jurisdiction`, `property_type`, `bedrooms`, `bathrooms`, `furnishing`, `approval_authority`, `landlord: LandlordAddIn` |
| `PropertyUpdate` (B7) | all `PropertyIn` fields except `landlord` and `approval_authority`, each optional |
| `PropertyListItem` (B7) | `id`, `address_line1`, `town`, `postcode`, `occupancy` (`occupied`/`vacant`), `rent_pence?`, `rent_frequency?`, `lead_tenant_name?`, `archived_at?` |
| `PropertyOut` (B7) | `id`, `reference?`, `address_line1`, `address_line2?`, `town`, `postcode`, `jurisdiction`, `property_type`, `bedrooms`, `bathrooms`, `furnishing`, `approval_authority`, `archived_at?`, `occupancy`, `current_tenancy: TenancySummary?`, `landlords: LandlordOut[]`, `can_manage: bool`, `can_set_approval: bool` |
| `TenancySummary` (B7) | `id`, `status`, `start_date`, `end_date?`, `rent_pence`, `rent_frequency`, `lead_tenant_name?` |
| `LandlordOut` (B7) | `user_id`, `full_name`, `email?`, `is_primary`, `membership_status` |
| `LandlordAddIn` (B7) | `user_id?` or `invite: InviteIn?` (exactly one); `InviteIn` = `email`, `full_name` |
| `ApprovalAuthorityIn` (B7) | `approval_authority` |
| `TenancyIn` (B8) | `property_id`, `start_date`, `end_date?`, `rent_pence`, `rent_frequency`, `notice_period_days`, `tenants: TenantIn[]` |
| `TenancyUpdate` (B8) | `start_date?`, `end_date?`, `rent_pence?`, `rent_frequency?`, `notice_period_days?` |
| `TenantIn` (B8) | `user_id?`, `full_name?`, `email?`, `is_lead` |
| `TenantsIn` (B8) | `tenants: TenantIn[]` |
| `TenancyEndIn` (B8) | `ended_on`, `end_reason` |
| `TenancyOut` (B8) | `id`, `property_id`, `property_address` (one line), `property_type`, `jurisdiction`, `application_id?`, `status`, `start_date`, `end_date?`, `rent_pence`, `rent_frequency`, `notice_period_days`, `ended_on?`, `end_reason?`, `tenants: TenancyTenantOut[]`, `landlord_names: str[]`, `agency_name`, `can_manage: bool` |
| `TenancyTenantOut` (B8) | `id`, `user_id?`, `full_name`, `email?`, `is_lead`, `pending_invite: bool` |
| `TenancyListItem` (B8) | `id`, `property_id`, `property_address`, `status`, `start_date`, `end_date?`, `rent_pence`, `rent_frequency`, `lead_tenant_name?` |
| `ListingIn` (B9) | `headline`, `description`, `area_label`, `rent_pence`, `rent_frequency`, `available_from`, `accepting_applications` |
| `ListingUpdate` (B9) | every `ListingIn` field optional |
| `ListingOut` (B9) | `id`, `property_id`, `property_address`, `slug`, `status`, all `ListingIn` fields, `published_at?`, `closed_at?`, `photos: PhotoOut[]`, `apply_path` (`/apply/{slug}`) |
| `PhotoOut` (B9) | `id`, `position`, `status`, `width?`, `height?`, `thumb_url?`, `large_url?` (presigned private URLs, null unless `ready`) |
| `PhotoUploadOut` (B9) | `photo_id`, `upload: PresignedPostOut` (`url`, `fields: dict[str, str]`) |
| `PhotoOrderIn` (B9) | `photo_ids: UUID[]` |
| `PublicListingOut` (B9) | exactly spec section 8; nested `PublicAgency` (`name`, `slug`), `PublicPhoto` (`large_url`, `thumb_url`, `width`, `height`) |
| `ApplyIn` (B10) | `move_in_date`, `children_count`, `has_pets`, `pets_detail?`, `message?`, `lead: LeadApplicantIn`, `joint_applicants: JointApplicantIn[]`, `occupiers: OccupierIn[]` |
| `LeadApplicantIn` (B10) | `full_name`, `employment_status`, `annual_income_pence?` (email comes from the signed-in user) |
| `JointApplicantIn` (B10) | `full_name`, `email`, `employment_status`, `annual_income_pence?` |
| `OccupierIn` (B10) | `full_name`, `email?` |
| `ApplicationListItem` (B10) | `id`, `listing_id`, `property_id`, `property_address` (applicants get the listing `area_label` instead), `headline`, `lead_name`, `status`, `created_at` |
| `ApplicationOut` (B10) | `id`, `listing_id`, `property_id`, `property_address`, `headline`, `status`, `move_in_date`, `children_count`, `has_pets`, `pets_detail?`, `message?`, `created_at`, `people: ApplicationPersonOut[]`, `decision: DecisionOut?`, `can_review: bool`, `can_decide: bool`, `can_withdraw: bool`, `tenancy_id?` |
| `ApplicationPersonOut` (B10) | `id`, `kind`, `full_name`, `email?`, `employment_status?`, `annual_income_pence?`, `checks: CheckOut[]` (empty for applicants) |
| `CheckOut` (B10) | `check_type_key`, `name`, `required: bool`, `status`, `checked_by_name?`, `checked_at?`, `note?`, `follow_up_on?` |
| `CheckIn` (B10) | `status`, `note?`, `follow_up_on?` |
| `DecisionOut` (B10) | `decided_at`, `decided_by_name?`, `reason?` (`reason` null for applicants) |
| `CheckTypeOut` (B10) | `key`, `name`, `applies_to`, `required_in: str[]` |
| `RejectIn` (B11) | `reason` |
| `ApproveOut` (B11) | `tenancy_id` |
| `PersonOut` (B12) | `user_id`, `full_name`, `email?`, `phone?`, `erased: bool`, `memberships: PersonMembershipOut[]` (`role_key`, `status`), `tenancies: PersonTenancyOut[]` (`id`, `property_address`, `status`), `applications: PersonApplicationOut[]` (`id`, `property_address`, `status`), `can_erase: bool`, `erase_blockers: str[]` (codes: `active_tenancy`, `open_application`, `other_agency`, `staff_member`, `already_erased`) |
| `EraseIn` (B12) | `confirm_name` |

Enum values are exactly the spec's (e.g. `occupancy`, `status`, `rent_frequency`, `end_reason`, `kind`, `employment_status`, check `status`), declared as `Literal[...]` so they appear as string unions in TypeScript.

### Frontend

```ts
// src/lib/format.ts  (F1)
export function formatMoney(pence: number): string;                       // "£1,850" / "£1,850.50"
export function formatRent(pence: number, frequency: "monthly" | "weekly"): string; // "£1,850 / month"
export function formatDate(iso: string): string;                          // "01 Dec 2026"
export function poundsToPence(input: string): number | null;              // "1,850.50" -> 185050

// src/lib/useCursorList.ts  (F1)
export function useCursorList<T>(key: unknown[], fetchPage: (cursor: string | null) => Promise<{ items: T[]; next_cursor: string | null }>): {
  items: T[]; isLoading: boolean; error: unknown; hasMore: boolean; loadMore: () => void; isLoadingMore: boolean;
};

// src/ui/Field.tsx  (F1)
export function TextField(props: { label: string; name: string; value: string; onChange: (v: string) => void; error?: string; type?: string; required?: boolean; maxLength?: number; hint?: string }): JSX.Element;
export function TextArea(props: { label: string; name: string; value: string; onChange: (v: string) => void; error?: string; maxLength?: number; rows?: number }): JSX.Element;
export function SelectField(props: { label: string; name: string; value: string; onChange: (v: string) => void; options: { value: string; label: string }[]; error?: string }): JSX.Element;
export function DateField(props: { label: string; name: string; value: string; onChange: (v: string) => void; error?: string; min?: string }): JSX.Element;
export function CheckboxField(props: { label: string; name: string; checked: boolean; onChange: (v: boolean) => void }): JSX.Element;

// src/ui/StatusBadge.tsx  (F1)
export function StatusBadge(props: { status: string }): JSX.Element;  // maps every status in the spec to label + tone

// src/layout/nav.ts  (F1)
export type RoleGroup = "agency" | "landlord" | "tenant" | "applicant";
```

Routes are registered in `src/routes.tsx`; MSW handlers in `src/test/handlers.ts`, fixtures in `src/test/fixtures.ts`. API types come from `src/api/schema.d.ts`, regenerated with `cd backend && uv run python -m app.cli export-openapi --out ../frontend/openapi.json && cd ../frontend && npm run gen:api` after the backend task each frontend task depends on is merged.

## Plans and order

| Plan | File | Delivers |
|---|---|---|
| 1 | `2026-12-12-properties-01-backend.md` | Migrations 0004-0006, resolvers, auth changes, media, five modules, erasure, retention, isolation matrix |
| 2 | `2026-12-12-properties-02-frontend.md` | Shared form and format helpers, agency/landlord/tenant/applicant screens |
| 3 | `2026-12-12-properties-03-infra-delivery.md` | Media bucket and CDN route, app permissions and scheduled purge, Cognito self sign-up, e2e journey, runbook; blocked group L |

### Tasks

| Id | Task | Depends on |
|---|---|---|
| B1 | Migration 0004: extensions (`btree_gist`, `pg_trgm`), `agencies.slug`, `applicant` role, new permissions and role grants, `check_types` | - |
| B2 | Migration 0005: `properties`, `property_landlords`, `tenancies`, `tenancy_tenants`; models; DB tests | B1 |
| B3 | Migration 0006: `listings`, `listing_photos`, `applications`, `application_people`, `application_checks`; models; DB tests | B2 |
| B4 | Per-record access framework `app/access/resources.py` | - |
| B5 | Auth: user-only sessions, `require_user`, `return_to`, membership helpers, `disable_user` | - |
| B6 | Media store, image processing, media keys, settings, local moto | - |
| B7 | Properties module: CRUD, search, archive, landlords, approval authority, `property` resolver | B2, B4, B5 |
| B8 | Tenancies module: drafts, tenants, activate, end, frozen fields, `tenancy` resolver | B7 |
| B9 | Listings module: CRUD, photos, publish/close, public payload, `listing` resolver | B3, B6, B7 |
| B10 | Applications: apply, list/detail, withdraw, checks, `application` resolver, `/check-types` | B5, B9 |
| B11 | Decisions: approve/reject, decide rule, draft tenancy creation | B8, B10 |
| B12 | People record, erasure, `retry-erasure-disable` | B5, B10 |
| B13 | Retention: `purge-applications` | B12 |
| B14 | Isolation matrix extension, OpenAPI export, full backend gate | B11, B12, B13 |
| F1 | Shared format/form/list helpers, nav for new screens and applicant role, route skeleton | - |
| F2 | Properties list and detail (agency and landlord), approval authority toggle | F1, B7 |
| F3 | Property create/edit, landlord management | F2 |
| F4 | Listing editor with photo upload | F2, B9 |
| F5 | Applications list and detail: checks, approve/reject | F2, B11 |
| F6 | Tenancy create/edit/detail, activate/end; tenant My Tenancy | F2, B8 |
| F7 | Apply page, My applications, login return-to, no-access link | F1, B5, B10 |
| F8 | Person record and erasure dialog | F1, B12 |
| I1 | Media bucket (`PpData`) and CloudFront `/media/*` (`PpWeb`) | - |
| I2 | App role S3 and Cognito permissions, env vars, scheduled purge task and alarm | I1 |
| I3 | Cognito self sign-up | - |
| I4 | e2e applicant-to-tenant journey, runbook and local-dev docs | F5, F6, F7, I2, I3 |
| L1 | Public listings delivery - **BLOCKED** pending business decision (A/B/C, spec section 9). Do not start | decision |

Totals: 14 backend, 8 frontend, 4 infra/delivery (26) plus blocked L1.

### Execution waves

| Wave | Backend | Frontend | Infra and delivery |
|---|---|---|---|
| 1 | B1, B4, B5, B6 | F1 | I1, I3 |
| 2 | B2 | | I2 |
| 3 | B3, B7 | | |
| 4 | B8, B9 | F2 | |
| 5 | B10 | F3, F4, F6 | |
| 6 | B11, B12 | F7 | |
| 7 | B13 | F5, F8 | |
| 8 | B14 | | I4 |

Migrations are strictly sequential (B1 -> B2 -> B3) because each revision's `down_revision` names the previous one.

Shared-file note: parallel backend tasks all add lines to `backend/app/main.py` (router includes), `backend/tests/conftest.py` and `backend/tests/fakes.py`; parallel frontend tasks add to `src/routes.tsx`, `src/test/handlers.ts` and `src/test/fixtures.ts`. Each task appends its own block; resolve these small conflicts at merge time.

## Repository file map (new and changed)

```
backend/
  app/
    models_registry.py                 B2   imports every module's models
    access/resources.py                B4
    access/service.py                  B5   grant_membership, remove_role_membership
    auth/{deps,router,service,idp,sessions}.py  B5
    core/config.py                     B6   media settings
    core/media.py, core/images.py      B6
    properties/{models,repository,service,schemas,router}.py   B2 (models), B7
    tenancies/{models,repository,service,schemas,router}.py    B2 (models), B8
    listings/{models,repository,service,schemas,router,media_keys,public_router}.py  B3 (models), B6 (media_keys), B9
    applications/{models,repository,service,schemas,router,decisions}.py  B3 (models), B10, B11
    people/{repository,service,schemas,router,erasure,retention}.py  B12, B13
    cli.py                             B12, B13
  migrations/versions/0004_reference_data.py, 0005_portfolio.py, 0006_lettings.py
  tests/
    integration/test_*_api.py per module, test_portfolio_schema.py, test_lettings_schema.py
    unit/test_images.py, test_media_keys.py, test_resources.py
    isolation/test_isolation_matrix.py (extended in B14)
    fixtures/images/ (small test images incl. one with GPS EXIF, generated in B6)
docker-compose.yml                     B6   moto service
frontend/src/
  lib/format.ts, lib/useCursorList.ts  F1
  ui/Field.tsx, ui/StatusBadge.tsx     F1
  pages/properties/*                   F2, F3
  pages/listings/*                     F4
  pages/applications/*                 F5
  pages/tenancies/*, pages/MyTenancy.tsx  F6
  pages/apply/*, pages/MyApplications.tsx F7
  pages/people/*                       F8
infra/pp_infra/{data,web,app_service,monitoring,auth}.py   I1-I3
e2e/tests/lettings.spec.ts             I4
docs/runbooks/dev-setup.md, local-dev.md  I4
```

## Definition of done

All 26 tasks merged; full gate green (backend tests, coverage >= 85%, ruff, format, mypy, pip-audit; OpenAPI drift none; frontend test, lint, typecheck, build, npm audit; e2e tsc; infra tests, ruff, mypy, credential-free synth; actionlint, shellcheck); final whole-branch review findings fixed; L1 left unstarted and marked blocked.
