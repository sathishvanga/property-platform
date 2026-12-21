# Properties and Tenancies (Sub-project 2) - Design Spec

> **Update 2026-12-16:** two-factor sign-in was removed by owner decision (branch `remove-two-factor`). Statements below that require MFA or TOTP for elevated roles are superseded; `ELEVATED_ROLES` still controls how those roles are granted (invite or workspace only).

Status: approved in conversation 2026-12-12, pending written-spec review.
Builds on: `2026-12-11-foundation-design.md` (all Foundation rules apply unless this spec changes them explicitly).

## 1. Scope and decisions

Sub-project 2 delivers the portfolio: properties, landlords, tenancies, joint tenants, listings with photos, tenant applications with a manual checks checklist, applicant self-sign-up, and the personal-data erasure action. One spec, one plan.

| Decision | Choice |
|---|---|
| Split | One spec and one plan for all of sub-project 2 |
| How applicants find properties | Public listings (agency publishes a listing for a vacant property) |
| How public listings are delivered (public API + SPA, pre-rendered pages, or a separate site) | **Open - business decision pending.** This spec fixes the public listing payload contract that any option consumes; the delivery work is a separate task group, blocked until decided (section 9) |
| Right to Rent and referencing | Manual checklist recorded by staff; check types are data (a seeded table) so further checks or a third-party provider can be added later without schema changes |
| Joint parties | A tenancy has one or more tenants (one lead); a property has one or more landlords (one primary) |
| Who decides applications | Per property: the landlord, or the agency where the landlord has delegated it (prototype rule) |
| Email | No new emails. Only Cognito's own emails (sign-up verification, invites). Email notifications are sub-project 6 |

Out of scope: CSV bulk import of existing portfolios, third-party referencing, applicant document uploads, agreements (sub-project 3), money and deposits including holding deposits (sub-project 5), messaging (sub-project 6), the public listings browse and listing pages (blocked on the delivery decision).

## 2. Data model

All new tables are agency-owned and follow the Foundation rules: `agency_id` column, row-level security enabled and forced (`USING` and `WITH CHECK` on `app.agency_id`), composite foreign keys that include `agency_id`, `app_user` grants limited to what the code needs, money as integer pence (`bigint`, `CHECK (> 0)`), timestamps `timestamptz`. Personal data stays in `users`, except the application fields listed under erasure (section 6).

Foundation table change: `agencies` gains `slug` (unique, lowercase `[a-z0-9-]{3,40}`), backfilled from the name by migration, used in public listing URLs.

| Table | Columns | Rules |
|---|---|---|
| `properties` | `id`, `agency_id`, `reference` (agency's own ref, optional), `address_line1`, `address_line2`, `town`, `postcode`, `jurisdiction` (`england`/`wales`/`scotland`/`northern_ireland`), `property_type` (`flat`/`house`/`maisonette`/`bungalow`/`studio`/`room`/`other`), `bedrooms` (0-20), `bathrooms` (0-20), `furnishing` (`furnished`/`part_furnished`/`unfurnished`), `approval_authority` (`landlord`/`agency`, default `landlord`), `archived_at`, timestamps | Postcode stored normalised (upper case, single space). Occupancy (`occupied`/`vacant`) is derived from tenancies, never stored. Archive refused while a tenancy is draft or active or a listing is published |
| `property_landlords` | `agency_id`, `property_id`, `user_id`, `is_primary`, `added_by`, `created_at` | PK (`property_id`, `user_id`). Partial unique index: one `is_primary` per property. Service rule: a non-archived property always has at least one landlord; the last landlord cannot be removed. The user must hold an active or pending `landlord` membership in the agency |
| `tenancies` | `id`, `agency_id`, `property_id`, `application_id` (nullable), `status` (`draft`/`active`/`ended`), `start_date`, `end_date` (nullable = periodic), `rent_pence`, `rent_frequency` (`monthly`/`weekly`), `notice_period_days` (0-365), `ended_on`, `end_reason`, `activated_at`, `activated_by`, timestamps | `CHECK (end_date IS NULL OR end_date > start_date)`. Exclusion constraint (`btree_gist`): no two `active` tenancies on one property with overlapping `daterange(start_date, coalesce(end_date, 'infinity'))`. Ending sets `status=ended`, `ended_on` |
| `tenancy_tenants` | `agency_id`, `tenancy_id`, `user_id`, `is_lead`, `created_at` | PK (`tenancy_id`, `user_id`). Partial unique index: one lead per tenancy. Activation requires at least one tenant and exactly one lead |
| `listings` | `id`, `agency_id`, `property_id`, `slug` (random, 12 chars, unique), `status` (`draft`/`published`/`closed`), `headline` (max 120), `description` (max 5000), `area_label` (max 80, e.g. "Canary Wharf"), `rent_pence`, `rent_frequency`, `available_from`, `accepting_applications`, `published_at`, `closed_at`, timestamps | Partial unique index: at most one non-closed listing per property. Publish requires at least one photo and that the property is vacant on `available_from` (no active tenancy covering that date, ignoring tenancies whose `end_date` is before it) |
| `listing_photos` | `id`, `agency_id`, `listing_id`, `position`, `status` (`pending`/`ready`/`rejected`), `width`, `height`, `created_at` | Max 20 per listing. S3 keys are derived from ids (section 7), never user input |
| `applications` | `id`, `agency_id`, `listing_id`, `property_id`, `lead_user_id`, `status` (`submitted`/`under_review`/`approved`/`rejected`/`withdrawn`), `move_in_date`, `children_count` (0-20), `has_pets`, `pets_detail` (max 500), `message` (max 2000), `decided_by`, `decided_at`, `decision_reason` (internal, max 2000), `erased_at`, timestamps | Partial unique index: one open (`submitted`/`under_review`) application per (`listing_id`, `lead_user_id`). Children are a count only - no data about children is stored |
| `application_people` | `id`, `agency_id`, `application_id`, `kind` (`lead`/`joint_applicant`/`occupier`), `user_id` (nullable; set for the lead, and when a person later signs up or is invited), `full_name`, `email` (required for `lead` and `joint_applicant`), `employment_status` (`employed`/`self_employed`/`student`/`retired`/`unemployed`/`other`, applicants only), `annual_income_pence` (nullable), timestamps | Exactly one `lead` per application. Every adult who will live in the property is a row (all are Right to Rent subjects). Max 10 people |
| `check_types` | `id`, `key`, `name`, `applies_to` (`every_adult`/`applicants`), `required_in` (array of jurisdictions, empty = optional everywhere), `position` | Global seeded data (not agency-owned, read-only to `app_user`): `right_to_rent` (every adult, required in `england`), `affordability` (applicants, optional), `previous_landlord_reference` (applicants, optional), `credit` (applicants, optional) |
| `application_checks` | `agency_id`, `application_person_id`, `check_type_id`, `status` (`pending`/`passed`/`failed`/`not_required`), `checked_by`, `checked_at`, `note` (max 1000), `follow_up_on` (date, nullable) | PK (`application_person_id`, `check_type_id`). Rows created with `pending` on submission for every applicable (person, check type). `follow_up_on` is set for time-limited Right to Rent permission |

Migrations continue the Foundation numbering (`0004_...`). New tables get the same RLS and grant pattern as `0003_rls_and_grants.py`, and the Foundation's RLS test harness is extended to cover each.

## 3. Roles, permissions and per-record access

New preset role `applicant`. New permission keys (seeded by migration):

| Permission | agency_admin | agency_staff | landlord | tenant | applicant |
|---|---|---|---|---|---|
| `properties.view` | yes | yes | yes (own) | | |
| `properties.manage` | yes | yes | | | |
| `properties.set_approval` | | | yes (own) | | |
| `tenancies.view` | yes | yes | yes (own properties) | yes (own) | |
| `tenancies.manage` | yes | yes | | | |
| `listings.manage` | yes | yes | | | |
| `applications.view` | yes | yes | yes (own properties) | | yes (own) |
| `applications.review` | yes | yes | | | |
| `applications.decide` | yes | yes | yes (own properties) | | |
| `applications.apply` | | | | | yes |
| `people.view` | yes | yes | | | |
| `personal_data.erase` | yes | | | | |

`ELEVATED_ROLES` (MFA required) is unchanged: `agency_admin`, `agency_staff`.

**Decide rule** (business rule on top of `applications.decide`): a landlord may decide only when the property's `approval_authority = landlord` and they are a landlord of it; agency roles may decide only when it is `agency`. Any other attempt returns `403` and an audit row with `outcome=denied`, `reason=approval_authority`. At property creation staff set `approval_authority` (recording a delegation agreed offline); afterwards only a landlord of the property can change it (`properties.set_approval`), audited.

**Per-record access.** The Foundation spec described `ctx.require_resource(kind, id)` but it was not built; this sub-project builds it in `app/access/resources.py`:

```python
class ResourceResolver(Protocol):
    async def visible_ids(self, ctx: Ctx) -> Select | None: ...  # None = all rows in the agency
    async def can_see(self, ctx: Ctx, resource_id: UUID) -> bool: ...

register_resolver(kind: str, resolver: ResourceResolver) -> None
async def require_resource(ctx: Ctx, kind: str, resource_id: UUID) -> None  # raises NotFound
```

Rules: agency roles see all rows in the agency (RLS still applies). Landlords see properties via `property_landlords`, and tenancies, listings and applications of those properties. Tenants see tenancies via `tenancy_tenants` (and the property of those tenancies, read-only). Applicants see applications where they are an `application_people.user_id`. Unknown ids and other people's ids both return `404`. List endpoints filter through `visible_ids`; detail endpoints call `require_resource`.

## 4. Authentication changes

- **Cognito self sign-up enabled** (`self_sign_up_enabled=True`); email remains the username, auto-verified by code, `keep_original` email setting unchanged. Invites keep working.
- **User-only sessions.** Today a login with no membership creates no session. Now: when the user has no memberships, a session is created with `membership_id = null`. A new dependency `require_user()` returns `UserCtx(user_id, db)` with no agency scope. Only these routes accept it: `GET /api/v1/auth/me`, `POST /api/v1/auth/logout`, `POST /api/v1/apply/{slug}`. All other routes still require a membership (`require(...)`), so a user-only session cannot read agency data. `/me` returns `memberships: []` for such a user.
- **Return-to after login.** `GET /api/v1/auth/login?return_to=...` accepts only relative paths matching `^/apply/[A-Za-z0-9]{12}$`; anything else is ignored (no open redirect). The value is stored in the signed OAuth state cookie, not a query parameter on the callback.
- `complete_login` creates a `users` row for a new Cognito subject only when `email_verified` is true (already required by the Foundation re-link rules; now also for brand-new self-signed-up users).
- Frontend: a user with no memberships who arrived via an apply link lands on the apply form; otherwise they see the Foundation's no-access screen, which gains a "My applications" link when they have any.

## 5. Flows

### 5.1 Applying

1. Applicant opens `/apply/{slug}` (linked from wherever listings are shown - delivery TBD). The page loads `GET /api/v1/public/listings/{slug}` (public payload, section 8) and shows a summary.
2. If not signed in: "Sign in or create an account to apply" -> `/api/v1/auth/login?return_to=/apply/{slug}` -> Cognito hosted UI (sign in or sign up) -> back to the form.
3. Form: move-in date (>= today), children count, pets (+ detail), message; the lead's own name, employment status and annual income; zero or more joint applicants (name, email, employment status, income) and adult occupiers (name, optional email).
4. `POST /api/v1/apply/{slug}` in one transaction: lock the listing row; require `status=published` and `accepting_applications`; set DB scope to the listing's agency; create an `applicant` membership (active) for the user if they have none in that agency; create the application, its people and its pending checks; audit `application.submit`. Rate limit: 5 submissions per user per hour and the Foundation per-IP limit.
5. Applicant sees "My applications" with status shown as: Submitted, Under review, Successful, Unsuccessful, Withdrawn. They can withdraw while `submitted` or `under_review`.

### 5.2 Review and decision

1. Staff record check results (`PUT .../checks/{check_type_key}`). The first recorded result moves the application `submitted -> under_review`.
2. **Approve** requires every required check (per `check_types.required_in` for the property's jurisdiction and `applies_to`) to be `passed` or `not_required`, and the decide rule (section 3).
3. **Reject** requires `decision_reason`. The applicant sees only "Unsuccessful".
4. State changes use a conditional update (`WHERE status IN ('submitted','under_review')`); a lost race returns `409`.
5. Approve, in one transaction: create a `draft` tenancy (`application_id` set, `start_date = move_in_date`, `rent_pence` and `rent_frequency` from the listing, `notice_period_days` default 30) whose tenants are the lead (lead tenant) and joint applicants who have accounts; set the listing's `accepting_applications=false`; audit. Other open applications for the listing stay open until decided.

### 5.3 Tenancy lifecycle

- Staff can create a draft tenancy directly for any non-archived property (for existing tenants).
- **Draft:** all fields and the tenant list are editable. Tenants are added by existing user id (within the agency) or by name and email (a `tenant` membership invite is created at activation).
- **Activate:** requires at least one tenant and one lead; the exclusion constraint guards overlap (violation -> `409` with a clear message). For each tenant: grant an active `tenant` membership if the user exists and is verified, otherwise send the Foundation Cognito invite with role `tenant` (same existing-identity email rule as invites). Close any open listing for the property. Audit.
- **Active:** `rent_pence`, `rent_frequency`, `start_date` and `end_date` are frozen (agreements and rent schedules in sub-projects 3 and 5 depend on them); `notice_period_days` and the lead tenant can change. Correcting frozen fields means ending the tenancy and creating a new one.
- **End:** `ended_on` (>= `start_date`) and `end_reason` (`notice_given`/`fixed_term_ended`/`surrender`/`eviction`/`created_in_error`/`other`). Each tenant's `tenant` membership is removed if they have no other active tenancy in the agency; the Foundation access-changed screen handles their next visit.

**Scheduled end** (added 2026-12-21; replaces the above where `ended_on` is after today, UK date):

- The tenancy stays `active` with `ended_on` and `end_reason` set. Tenants and the landlord keep access. `POST /tenancies/{id}/end` again changes the day; `DELETE /tenancies/{id}/end` cancels it.
- Its last day is `coalesce(ended_on, end_date)` everywhere it matters: the overlap constraint and check (a new tenancy may start the day after), occupancy, and listing vacancy. Changing or cancelling is refused (`409`) if it would overlap another active tenancy.
- After that day has passed, the daily `purge-applications` job ends the tenancy (memberships, audit `tenancy.end` with no user), before its rent steps. Running it again changes nothing.
- Today or an earlier date ends the tenancy at once.
- Audit: `tenancy.schedule_end`, `tenancy.cancel_end`, `rent.end_restore`.

### 5.4 Landlords

Staff add a landlord to a property by choosing an existing landlord member, or by inviting a new person (Foundation invite with role `landlord`, which applies the existing-identity email rule). Staff set the primary landlord. The last landlord cannot be removed.

### 5.5 Erasure

`POST /api/v1/people/{user_id}/erase` with `{"confirm_name": "<current full name>"}`, permission `personal_data.erase`:

- Refused (`409`) if the person has an active tenancy in the agency, an open application, an active or pending membership in another agency, or is an `agency_admin`/`agency_staff`.
- In one transaction: blank `users.full_name`, `phone`; set `users.email` to `erased+<user id>@invalid`; set `erased_at`; blank `full_name`, `email`, `employment_status`, `annual_income_pence` on all their `application_people` rows and `message`, `pets_detail` on applications they lead (setting `applications.erased_at`); remove their memberships in the agency; audit `person.erase` (ids only).
- After commit: disable the Cognito user (`AdminDisableUser`) with 3 retries; on final failure log an error and record an audit row `person.erase.idp_disable` with `outcome=denied` so the operator can retry with the CLI command `retry-erasure-disable <user_id>`.
- Erased people render as "Erased person" in every list and detail view.

### 5.6 Application data retention

Applications that end `rejected` or `withdrawn` have their personal fields erased (same field list as 5.5, application rows only) after `PP_APPLICATION_RETENTION_DAYS` (default 180) from `decided_at` or withdrawal. CLI command `purge-applications` does this; it runs daily as a scheduled ECS task (section 7). Users who are only applicants are not deleted, just left with no memberships in that agency.

### 5.7 Audit

New audit actions (metadata carries ids, statuses and reasons, never names, emails, incomes or free text): `property.create`, `property.update`, `property.archive`, `property.approval_authority`, `property.landlord_add`, `property.landlord_remove`, `property.landlord_primary`, `listing.create`, `listing.update`, `listing.publish`, `listing.close`, `listing.photo_add`, `listing.photo_remove`, `application.submit`, `application.withdraw`, `application.check`, `application.approve`, `application.reject`, `tenancy.create`, `tenancy.update`, `tenancy.activate`, `tenancy.end`, `person.erase`, `application.purge`. Denials are audited as in the Foundation.

## 6. API

All routes under `/api/v1`, Foundation conventions (problem JSON, CSRF on cookie writes, cursor pagination with `Page[T]`, `X-Membership-Id` for bearer).

| Method | Path | Permission / access |
|---|---|---|
| GET | `/properties?q=&occupancy=&archived=&cursor=&limit=` | `properties.view` + resolver. `q` matches address, postcode, reference (trigram index) |
| POST | `/properties` | `properties.manage` (body includes initial landlord: existing user id or invite) |
| GET | `/properties/{id}` | `properties.view` + resolver (includes occupancy, current tenancy summary, landlords) |
| PATCH | `/properties/{id}` | `properties.manage` |
| POST | `/properties/{id}/archive` | `properties.manage` |
| PUT | `/properties/{id}/approval-authority` | `properties.set_approval` + landlord of property |
| POST | `/properties/{id}/landlords` | `properties.manage` |
| DELETE | `/properties/{id}/landlords/{user_id}` | `properties.manage` |
| PUT | `/properties/{id}/landlords/{user_id}/primary` | `properties.manage` |
| GET | `/tenancies?property_id=&status=&cursor=` | `tenancies.view` + resolver |
| POST | `/tenancies` | `tenancies.manage` |
| GET | `/tenancies/{id}` | `tenancies.view` + resolver |
| PATCH | `/tenancies/{id}` | `tenancies.manage` (frozen fields rejected when active) |
| PUT | `/tenancies/{id}/tenants` | `tenancies.manage` (draft: full list; active: lead change only) |
| POST | `/tenancies/{id}/activate` | `tenancies.manage` |
| POST | `/tenancies/{id}/end` | `tenancies.manage` |
| GET | `/listings?property_id=&status=` | `listings.manage` |
| POST | `/properties/{id}/listing` | `listings.manage` |
| GET / PATCH | `/listings/{id}` | `listings.manage` |
| POST | `/listings/{id}/publish`, `/listings/{id}/close` | `listings.manage` |
| POST | `/listings/{id}/photos` | `listings.manage` -> `{photo_id, upload: {url, fields}}` presigned POST |
| POST | `/listings/{id}/photos/{photo_id}/complete` | `listings.manage` -> processes the upload (section 7) |
| PUT | `/listings/{id}/photos/order` | `listings.manage` |
| DELETE | `/listings/{id}/photos/{photo_id}` | `listings.manage` |
| GET | `/public/listings/{slug}` | public, rate-limited, `Cache-Control: public, max-age=60`; published listings only, else `404` |
| POST | `/apply/{slug}` | `require_user()` (user-only or any session) |
| GET | `/applications?property_id=&status=&cursor=` | `applications.view` + resolver |
| GET | `/applications/{id}` | `applications.view` + resolver (applicants get a reduced view: no checks, no internal reason) |
| POST | `/applications/{id}/withdraw` | `applications.apply` + lead applicant |
| PUT | `/applications/{id}/people/{person_id}/checks/{check_type_key}` | `applications.review` |
| POST | `/applications/{id}/approve`, `/applications/{id}/reject` | `applications.decide` + decide rule |
| GET | `/check-types` | authenticated |
| GET | `/people/{user_id}` | `people.view` (memberships in this agency, tenancies, applications; never other agencies' data) |
| POST | `/people/{user_id}/erase` | `personal_data.erase` |

## 7. Media and infrastructure

- **Bucket** (in `PpData`): private, block all public access, SSE-S3, `enforce_ssl`, versioning off, CORS allowing `POST` from the web origin only. Prefixes: `uploads/{agency_id}/{photo_id}` (lifecycle: expire after 1 day), `private/{agency_id}/{listing_id}/{photo_id}/{size}.webp`, `public/{listing_slug}/{photo_id}/{size}.webp`.
- **Upload:** presigned POST, 5-minute expiry, conditions `content-length-range 1..10485760` and `Content-Type` in `image/jpeg`, `image/png`, `image/webp`.
- **Processing** (`complete` endpoint, in the API container): download from `uploads/`; open with Pillow with `Image.MAX_IMAGE_PIXELS = 40_000_000`; verify the real format is JPEG/PNG/WebP; apply EXIF orientation then drop all metadata; produce `large` (max 1600 px) and `thumb` (max 400 px) WebP; write to `private/`; delete the upload; set `ready` with dimensions. Invalid -> `rejected`, `422`.
- **Publish/close:** publish copies `ready` photos to `public/`; close and photo delete remove them from `public/`. Staff previews of `private/` use presigned GET (5 minutes).
- **CloudFront** (`PpWeb`): behaviour `/media/*` -> media bucket origin with OAC, origin path `/public`, caching optimised. The bucket policy allows CloudFront to read `public/*` only.
- **App role** (`PpApp`): `s3:PutObject`/`GetObject`/`DeleteObject` on the three prefixes only; `cognito-idp:AdminDisableUser` on the pool. Env: `PP_MEDIA_BUCKET`, `PP_MEDIA_PUBLIC_BASE_URL`, `PP_APPLICATION_RETENTION_DAYS`.
- **Scheduled task** (`PpApp`): EventBridge Scheduler, daily 03:00 Europe/London, runs the API task definition with command `python -m app.cli purge-applications`. Alarm on failed runs (`PpMonitoring`).
- **Cognito** (`PpAuth`): `self_sign_up_enabled=True`; hosted UI sign-up uses the existing CSS.
- New backend dependency: Pillow (latest release, pinned in `uv.lock`, pip-audit clean).

## 8. Public listing payload contract

`GET /api/v1/public/listings/{slug}` returns exactly these fields (a Pydantic model with `extra="forbid"`; a test asserts the field set so nothing private is added by accident):

```json
{
  "slug": "k3J9xQ2mP0aZ",
  "agency": {"name": "Example Lettings", "slug": "example-lettings"},
  "headline": "Bright two-bed flat near the river",
  "description": "...",
  "area_label": "Canary Wharf",
  "postcode_district": "E14",
  "property_type": "flat",
  "bedrooms": 2,
  "bathrooms": 1,
  "furnishing": "furnished",
  "rent_pence": 145000,
  "rent_frequency": "monthly",
  "available_from": "2027-01-15",
  "accepting_applications": true,
  "photos": [{"large_url": "https://.../media/k3J9xQ2mP0aZ/<id>/large.webp", "thumb_url": "...", "width": 1600, "height": 1067}]
}
```

`postcode_district` is the outward code only. Street address, landlord, tenants and internal references are never included.

## 9. Blocked task group: public listings delivery

Blocked until the business decides between (A) public API + SPA pages, (B) pre-rendered static pages, (C) a separate public site. Whichever is chosen consumes section 8 and adds: an agency listings index (`/l/{agency_slug}`), a listing page (`/l/{agency_slug}/{slug}`) with an Apply button to `/apply/{slug}`, caching, and search-engine metadata. Until then the `/apply/{slug}` page (built in this sub-project) is the only public page, and staff share its link.

## 10. Frontend

Routes (agency and landlord views share components; the API decides what each role sees):

| Route | Who | Content |
|---|---|---|
| `/properties` | agency, landlord | Prototype list: address, rent, current tenant, Occupied/Vacant badge; search, occupancy filter, "Load more" paging |
| `/properties/new`, `/properties/:id/edit` | agency | Property form including initial landlord and approval authority |
| `/properties/:id` | agency, landlord | Overview, landlords (manage for agency), tenancies, listing, applications; landlord sees the approval-authority toggle |
| `/properties/:id/listing` | agency | Listing editor: fields, photo upload with progress, reorder, delete, publish, close, copy apply link |
| `/applications` | agency, landlord | Prototype list with property filter, status filter, "Approval authority" note |
| `/applications/:id` | agency, landlord | People, per-person checks (agency edits), approve/reject (shown only to whoever may decide) |
| `/tenancies/new?property=`, `/tenancies/:id` | agency | Create/edit draft, tenants (lead), activate, end |
| `/my-tenancy` | tenant | Prototype "My tenancy": tenancy details, property information, landlord details ("Through your agency"), agreement documents "Coming soon" |
| `/people/:id` | agency | Person record; Erase personal data (admin) with typed-name confirmation dialog |
| `/apply/:slug` | public / signed in | Listing summary, sign-in prompt, application form |
| `/my-applications` | applicant | Status list, withdraw |

Navigation: Properties, Applications become real pages for agency; My properties for landlord; My tenancy for tenant; My applications for applicant (new nav set). Money is formatted `£1,850` from pence; dates `01 Dec 2026` (prototype style). All forms validate client-side with the same limits as the API and show API problem details.

## 11. Testing

- **Database:** RLS tests for every new table (no scope -> zero rows; other agency -> zero rows; insert with another agency's id rejected); composite FK cross-agency insert rejected; tenancy overlap exclusion constraint; one lead / one primary / one open application partial indexes.
- **API:** every endpoint tested via cookie and bearer, for allowed role, denied role (403 + audit), other agency (404), and resolver cross-access (landlord A vs landlord B's property, tenant A vs tenant B's tenancy, applicant A vs applicant B's application).
- **Rules:** decide rule matrix (landlord/agency x authority); approve blocked by pending required check; Right to Rent not required outside England; concurrent approve (exactly one wins); frozen fields on active tenancies; activation overlap -> 409; last landlord; archive refusals; user-only session cannot reach any agency route; `return_to` rejects anything but `/apply/{slug}`.
- **Media:** non-image rejected; oversized dimensions rejected; EXIF GPS removed (test image with GPS tag); keys never derived from client input; public copies created on publish and removed on close (S3 faked with moto).
- **Erasure and retention:** every listed field blanked; refusals; Cognito disable retried then audited; purge only after the retention period and only rejected/withdrawn.
- **Public payload:** exact field set; unpublished -> 404.
- **Frontend:** MSW-backed tests for each page, role-specific visibility, form validation, the apply flow including return-to.
- **Infra:** synth assertions for bucket policy (public access blocked, CloudFront reads `public/*` only), lifecycle rule, CORS, app role S3 scope, scheduler, Cognito self sign-up.
- **e2e (operator-run):** applicant signs up and applies; staff complete checks and approve; staff activate the tenancy; tenant signs in and sees My tenancy.
- Gates as in the Foundation: backend coverage >= 85%, ruff, format, mypy, pip-audit; frontend test, lint, typecheck, build, npm audit; OpenAPI drift; infra tests and credential-free synth; actionlint and shellcheck.

## 12. Definition of done

All gates green; every table in section 2 and endpoint in section 6 implemented and tested; runbook updated for the new bucket, scheduled task and Cognito self sign-up (operator deploys); final branch review fixes applied; the section 9 group left as a clearly marked, unstarted, blocked task group.

## 13. Blueprint v2 alignment (added 2026-12-13)

This sub-project is built and on `main`. The blueprint (`property_management_platform_updated_agreement_workflow.pdf`, version 2.0) and the roadmap (`2026-12-13-product-roadmap-design.md`) renumber later sub-projects and change some behaviour here in later work. Nothing built is undone:

| Here | Change | Sub-project |
|---|---|---|
| References to "agreements (sub-project 3)", "money (sub-project 5)", "messaging (sub-project 6)" | Now Agreements = 4, Rent and money = 6, Messages and notifications = 7 | Roadmap |
| Only agency roles create properties and listings | Self-managing landlords create them in their own workspace; `approval_authority` fixed to `landlord` there | 3 |
| Activation (5.3) has no agreement precondition | A draft tenancy can be activated only when its agreement is completed | 4 |
| Draft tenancy delete | Becomes cancel (new status `cancelled`) when the agreement has any uploaded file | 4 |
| "No new emails" (section 1) | Basic agreement emails through SES | 4 |
| Section 9, task L1 (public listings delivery, blocked) | Moved into sub-project 5 together with public search and viewings | 5 |
| Application record has no viewing | Viewing date and outcome added | 5 |
| `approval_authority` default `landlord`; `properties.jurisdiction` | Already match the blueprint | - |

