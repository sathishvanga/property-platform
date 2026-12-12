# Properties and Tenancies Plan 1 - Backend Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Backend for sub-project 2: reference data and schema for properties, landlords, tenancies, listings and applications; per-record access; user-only sessions for applicants; photo storage and processing; the properties module; then (part B) tenancies, listings, applications, decisions, people/erasure, retention and the isolation matrix.

**Architecture:** New modules in the FastAPI modular monolith (`app/properties`, `app/tenancies`, `app/listings`, `app/applications`, `app/people`), each with `models.py` / `repository.py` / `service.py` / `schemas.py` / `router.py` (and `resolver.py` for its per-record access rule). Routers are thin and commit; services hold rules and audit; repositories hold SQL (SQLAlchemy Core over the ORM models). Shared pieces: `app/access/resources.py` (per-record access), `app/core/media.py` and `app/core/images.py` (S3 and Pillow), `app/core/display.py` (erased-person rendering).

**Tech Stack:** As the Foundation backend (Python 3.12, uv, FastAPI, SQLAlchemy 2 async + asyncpg, Alembic, Pydantic v2, redis-py, boto3; pytest, testcontainers, respx), plus Pillow 13.0.0 and, for tests, moto 5.2.7 (`moto[s3]`) and `boto3-stubs[s3]`.

**Spec:** `docs/superpowers/specs/2026-12-12-properties-tenancies-design.md` (read with `docs/superpowers/plans/2026-12-12-properties-00-overview.md`, whose Global Constraints, spec clarifications and cross-task contract apply to every task).

## Global Constraints

See the overview (and through it the Foundation overview). Every task implicitly includes them.

Lane-specific:

- Run commands from `backend/` unless stated. Integration tests use the testcontainers fixtures in `tests/conftest.py` and are marked `pytestmark = pytest.mark.integration`; unit tests never need Docker.
- Migrations are raw SQL in `op.execute`, one statement per call (asyncpg rejects multi-statement strings), and never import application code.
- Every new agency-owned table: `agency_id NOT NULL`, RLS enabled and forced, one policy `agency_isolation` with `USING` and `WITH CHECK` on `nullif(current_setting('app.agency_id', true), '')::uuid`, composite foreign keys including `agency_id`, minimum grants to `app_user`.
- Test factories run as the migrator (a superuser in the test container) but still set `app.agency_id` before writing agency-owned rows, so they keep working if the migrator is ever subject to RLS.
- Gate for every task: `uv run ruff check . && uv run ruff format --check . && uv run mypy app` and the task's tests; the full suite with `uv run pytest --cov=app --cov-fail-under=85 -q` before the commit of B7.
- Commit messages: Conventional Commits, ending with the line `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.

## Names for later tasks

Part B (B8-B14) and the frontend rely on these exact names. Everything listed here is defined in B1-B7 below.

**Tables and columns** (all agency-owned tables have `agency_id`; timestamps are `timestamptz`; money is `bigint` pence):

| Table (task) | Columns | Keys, indexes, notes |
|---|---|---|
| `agencies` (B1, altered) | adds `slug text NOT NULL UNIQUE` (`^[a-z0-9-]{3,40}$`) | backfilled in 0004; new agencies get one from `app.access.slugs.unique_agency_slug` |
| `check_types` (B1) | `id smallint`, `key`, `name`, `applies_to` (`every_adult`/`applicants`), `required_in text[]`, `position` | global, no RLS, `SELECT` only for `app_user`; ids 1-4 = `right_to_rent`, `affordability`, `previous_landlord_reference`, `credit` |
| `properties` (B2) | `id`, `agency_id`, `reference`, `address_line1`, `address_line2`, `town`, `postcode`, `jurisdiction`, `property_type`, `bedrooms`, `bathrooms`, `furnishing`, `approval_authority`, `archived_at`, `created_at`, `updated_at` | `UNIQUE (agency_id, id)`; trigram GIN index on the search expression; grants S/I/U |
| `property_landlords` (B2) | `agency_id`, `property_id`, `user_id`, `is_primary`, `added_by`, `created_at` | PK (`property_id`, `user_id`); partial unique `property_landlords_one_primary`; grants S/I/U/D |
| `tenancies` (B2) | `id`, `agency_id`, `property_id`, `application_id`, `status`, `start_date`, `end_date`, `rent_pence`, `rent_frequency`, `notice_period_days`, `ended_on`, `end_reason`, `activated_at`, `activated_by`, `created_at`, `updated_at` | exclusion constraint `tenancies_no_overlap` (active only, inclusive `daterange(start_date, coalesce(end_date, 'infinity'), '[]')`); `CHECK`s: `tenancies_end_after_start`, `tenancies_ended_on_after_start`, `tenancies_ended_fields` (status `ended` iff `ended_on` and `end_reason` set), `tenancies_activation_fields` (non-draft needs `activated_at`); unique `tenancies_one_per_application`; FK `tenancies_application_fk` added in 0006; grants S/I/U |
| `tenancy_tenants` (B2) | `id`, `agency_id`, `tenancy_id`, `user_id` (nullable), `invite_full_name`, `invite_email`, `is_lead`, `created_at` | `CHECK tenancy_tenants_user_or_invite` (user XOR both invite fields); unique (`tenancy_id`, `user_id`), unique (`tenancy_id`, `lower(invite_email)`), `tenancy_tenants_one_lead`; store `invite_email` lower-cased; grants S/I/U/D |
| `listings` (B3) | `id`, `agency_id`, `property_id`, `slug`, `status`, `headline`, `description`, `area_label`, `rent_pence`, `rent_frequency`, `available_from`, `accepting_applications`, `published_at`, `closed_at`, `created_at`, `updated_at` | slug `^[A-Za-z0-9]{12}$` unique; `listings_one_open_per_property` (status <> `closed`); `CHECK`s `listings_published_at`, `listings_closed_at` (`closed` iff `closed_at`); `UNIQUE (agency_id, id, property_id)`; grants S/I/U |
| `listing_photos` (B3) | `id`, `agency_id`, `listing_id`, `position`, `status`, `width`, `height`, `created_at` | `listing_photos_position_uq UNIQUE (listing_id, position) DEFERRABLE INITIALLY DEFERRED` (reorder in one transaction); `ready` needs width and height; grants S/I/U/D |
| `applications` (B3) | `id`, `agency_id`, `listing_id`, `property_id`, `lead_user_id`, `status`, `move_in_date`, `children_count`, `has_pets`, `pets_detail`, `message`, `decided_by`, `decided_at`, `decision_reason`, `withdrawn_at`, `erased_at`, `created_at`, `updated_at` | FK (`agency_id`, `listing_id`, `property_id`) to listings (property must match the listing); `applications_one_open_per_lead`; `CHECK`s `applications_decided_fields`, `applications_reject_reason`, `applications_withdrawn_at`; grants S/I/U |
| `application_people` (B3) | `id`, `agency_id`, `application_id`, `kind`, `user_id`, `full_name`, `email`, `employment_status`, `annual_income_pence`, `created_at`, `updated_at` | `application_people_one_lead`; lead needs `user_id`; occupiers have no finances; email and employment status required-ness is enforced by API schemas (erasure blanks them); grants S/I/U |
| `application_checks` (B3) | `agency_id`, `application_person_id`, `check_type_id`, `status`, `checked_by`, `checked_at`, `note`, `follow_up_on` | PK (`application_person_id`, `check_type_id`); non-pending needs `checked_by` and `checked_at`; grants S/I/U |

SQL function (B3): `published_listing_agency(p_slug text) RETURNS uuid` - `SECURITY DEFINER`, returns the agency of a **published** listing or NULL; `EXECUTE` granted to `app_user`. Public and apply routes call it with no scope, then `set_db_scope(db, agency_id=...)` and re-read the listing under RLS (apply re-reads `FOR UPDATE`).

**ORM models** (all on `app.access.models.Base`; `app/models_registry.py` imports every module's models - add one line per new module):

- `app.properties.models`: `Property`, `PropertyLandlord`; constants `JURISDICTIONS`, `PROPERTY_TYPES`, `FURNISHINGS`, `APPROVAL_AUTHORITIES`.
- `app.tenancies.models`: `Tenancy`, `TenancyTenant`; constants `TENANCY_STATUSES`, `RENT_FREQUENCIES`, `END_REASONS`.
- `app.listings.models`: `Listing`, `ListingPhoto`; constants `LISTING_STATUSES`, `PHOTO_STATUSES`, `MAX_PHOTOS_PER_LISTING = 20`.
- `app.applications.models`: `Application`, `ApplicationPerson`, `CheckType`, `ApplicationCheck`; constants `APPLICATION_STATUSES`, `OPEN_APPLICATION_STATUSES`, `PERSON_KINDS`, `EMPLOYMENT_STATUSES`, `CHECK_STATUSES`, `MAX_PEOPLE_PER_APPLICATION = 10`.
- `app.access.models`: `Agency.slug` added; `ROLE_KEYS` now ends with `"applicant"`.

**Per-record access** (B4, `app/access/resources.py`): `ResourceResolver`, `register_resolver(kind, resolver)`, `visible_ids(ctx, kind)`, `filter_visible(stmt, column, ctx, kind)` (adds `column IN (visible select)` or returns `stmt` unchanged), `require_resource(ctx, kind, id)` (raises `NotFound("<kind> not found")`). Registration pattern (B7, copy it): each module has `app/<module>/resolver.py` with a resolver class; `create_app` in `app/main.py` includes the module's router and calls `register_resolver("<kind>", <Kind>Resolver())` right after, in one block per module:

```python
    app.include_router(access_router)
    # One block per module: include its router(s) and register its per-record resolver.
    app.include_router(properties_router)
    register_resolver("property", PropertyResolver())
```

Re-registering the same class (a second `create_app` in tests) is allowed; a different class for a kind raises `ValueError`. Resolver rule shape (copy from `PropertyResolver`): `visible_ids` returns `None` when `ctx.has("<module>.manage")` (overview clarification 4 gives the key per kind), else a `select(<id column>)` built from the caller's links; `can_see` runs `select(<Model>.id).where(<Model>.id == id)` plus the same restriction.

**Auth** (B5): `AuthState.membership_id: UUID | None`; `POST /api/v1/auth/switch-membership` works from a user-only session to any active membership the user holds, including one created after login (the apply flow: submit, refetch `/me` (it reads memberships from the database), switch); afterwards `require(...)` routes run with that membership's permissions; ids the user does not hold, removed memberships and unknown ids stay `403` (tested in `test_user_sessions.py`); `UserCtx(user_id, db, auth)`; `require_user` (dependency; sets only `app.user_id`; refuses MFA-setup-only sessions; applies the bearer TOTP rule to users with an elevated membership). `app.access.service.grant_membership(db, *, agency_id, user_id, role_key, invited_by) -> MembershipRow` and `remove_role_membership(db, *, agency_id, user_id, role_key) -> bool` (both set the agency scope themselves; callers audit). `IdentityProvider.disable_user(sub)`. `app.access.repository.UnverifiedNewIdentity`. `app.auth.router.safe_return_to(value) -> str | None`.

**Media** (B6): `app.core.media`: `PresignedPost`, `MediaStore`, `MediaNotFound` (raised by `MediaStore.get` for a missing key; S3 reports a missing key as 403 `AccessDenied` because the app role has no `s3:ListBucket`, so 403 and 404 are both `MediaNotFound`; any other S3 error propagates), `S3MediaStore`, `s3_client_kwargs(settings)` (in AWS: region `cognito_region` (eu-west-2), SigV4, virtual-hosted addressing, so URLs are `https://<bucket>.s3.eu-west-2.amazonaws.com/...`; with `s3_endpoint_url` (local moto): path-style `http://moto:5050/<bucket>/...`), `get_media` (dependency; `503` if `media_bucket` is empty). `app.core.images`: `process_image`, `ProcessedImage`, `InvalidImage` (message safe to show), `MAX_UPLOAD_BYTES = 10485760`, `MAX_PIXELS`, `ALLOWED_CONTENT_TYPES = ("image/jpeg", "image/png", "image/webp")`, `LARGE_EDGE = 1600`, `THUMB_EDGE = 400`. `app.listings.media_keys`: `upload_key`, `private_key`, `public_key`, `public_url(base_url, slug, photo_id, size)`, `SIZES`. Settings: `media_bucket`, `media_public_base_url` (trailing `/` stripped), `s3_endpoint_url`, `application_retention_days`, `apply_rate_per_hour`.

**Properties** (B7): router prefix `/api/v1/properties`; `app.properties.service`: `get_property_for_update(ctx, property_id) -> PropertyRow` (resolver check, then `SELECT ... FOR UPDATE`), `occupancy_expr()`, `create_property`, `update_property`, `archive_property`, `set_approval_authority`, `add_landlord`, `remove_landlord`, `set_primary_landlord`, `get_property_detail(ctx, id) -> PropertyOut`, `list_properties`. `app.properties.repository`: row dataclasses `PropertyRow`, `PropertyListRow`, `TenancySummaryRow`, `LandlordRow`; functions `get_property`, `insert_property`, `update_property`, `archive_property`, `has_open_tenancy`, `get_occupancy`, `get_current_tenancy`, `list_properties`, `list_landlords`, `landlord_membership_status`, `is_landlord_of`, `add_landlord`, `remove_landlord`, `count_landlords`, `set_primary_landlord`, `promote_earliest_landlord`, `occupancy_expr`, `lead_tenant_name_expr(tenancy_id_column)` (display name of a tenancy's lead, "Erased person" when erased), `SEARCH_TEXT`. Schemas: `PropertyIn`, `PropertyUpdate`, `PropertyListItem`, `PropertyOut`, `TenancySummary`, `LandlordOut`, `LandlordAddIn`, `LandlordInviteIn`, `ApprovalAuthorityIn`, Literal aliases `Jurisdiction`, `PropertyType`, `Furnishing`, `ApprovalAuthority`, `Occupancy`, `TenancyStatus`, `RentFrequency`, `MembershipStatusOut`, helper `normalise_postcode`. **B9 must add** the "published listing blocks archive" rule to `archive_property` (listings do not exist when B7 is written).

**Path parameters** (all routers, B7 onwards; the frontend generates its client from these names): `{property_id}`, `{tenancy_id}`, `{listing_id}`, `{photo_id}`, `{application_id}`, `{person_id}`, `{user_id}`, `{slug}`, `{check_type_key}`. B7 uses `/properties/{property_id}` and `/properties/{property_id}/landlords/{user_id}`. Part B uses `/tenancies/{tenancy_id}`, `/listings/{listing_id}`, `/listings/{listing_id}/photos/{photo_id}`, `/applications/{application_id}`, `/applications/{application_id}/people/{person_id}/checks/{check_type_key}`, `/people/{user_id}`, `/public/listings/{slug}`, `/apply/{slug}`.

**Response shapes** (B7 sets the pattern; part B must keep it): create and update endpoints return the resource's `Out` model (`POST /properties` 201 `PropertyOut`; landlord add/remove/primary return `PropertyOut`); lists return `Page[<Item>]` with the Foundation cursor; 422 keeps the Foundation body `{"detail": ..., "errors": [{"loc", "msg"}]}`. `GET /properties?archived=true` lists archived properties only, `false` (default) active only. **Part B must:** return `201 ApplicationOut` from `POST /api/v1/apply/{slug}`; return `Page[ListingOut]` from `GET /api/v1/listings`; keep `GET /api/v1/members?limit=100` usable for pickers (do not lower the Foundation page cap below 100).

**Display** (B7, `app/core/display.py`): `ERASED_PERSON = "Erased person"`, `display_name(full_name, *, erased) -> str`, `display_email(email, *, erased) -> str | None`.

**Audit metadata pattern** (B7): `target_type` is the module kind (`"property"`), `target_id` the row id, metadata ids/statuses only, e.g. `{"landlord_user_id": "...", "invited": false}`, `{"fields": ["bedrooms", "postcode"]}` (field names, never values), `{"from": "landlord", "to": "agency"}`.

**Test helpers** (all in `backend/tests/`):

- `factories.py` (async, first argument the migrator engine): `create_agency(engine, name=None, slug=None)`, `create_user`, `create_membership`, `create_property(engine, agency_id, *, address_line1=None, town="London", postcode="E14 5AB", jurisdiction="england", property_type="flat", bedrooms=2, bathrooms=1, furnishing="furnished", approval_authority="landlord", reference=None, archived=False) -> UUID`, `create_landlord_link(engine, agency_id, property_id, user_id, *, is_primary=True)`, `create_tenancy(engine, agency_id, property_id, *, status="draft", start_date=None (today), end_date=None, rent_pence=185000, rent_frequency="monthly", notice_period_days=30, application_id=None) -> UUID` (non-draft sets `activated_at`; `ended` sets `ended_on = start_date`, `end_reason = 'other'`), `add_tenancy_tenant(engine, agency_id, tenancy_id, *, user_id=None, invite_full_name=None, invite_email=None, is_lead=False) -> UUID`, `random_slug() -> str`, `create_listing(engine, agency_id, property_id, *, status="draft", slug=None, headline=..., description=..., area_label="Canary Wharf", rent_pence=145000, rent_frequency="monthly", available_from=None (today), accepting_applications=True) -> UUID`, `create_listing_photo(engine, agency_id, listing_id, *, position=0, status="ready", width=1600, height=1067) -> UUID`, `create_application(engine, agency_id, listing_id, lead_user_id, *, status="submitted", move_in_date=None (today + 30), lead_full_name="Lead Applicant", lead_email=None, decided_by=None, decision_reason=None) -> UUID` (also inserts the `lead` person row), `add_application_person(engine, agency_id, application_id, *, kind, full_name="Joint Applicant", email=None, user_id=None, employment_status=None, annual_income_pence=None) -> UUID`, `create_application_check(engine, agency_id, person_id, check_type_key, *, status="pending", checked_by=None)`, `audit_rows(engine, agency_id, action=None) -> list[dict]` (keys `action`, `outcome`, `target_type`, `target_id`, `metadata`, `actor_user_id`), `set_user_erased(engine, user_id)`.
- `auth_helpers.py`: `login_with_role(...)` (cookie, existing) and new `bearer_for_role(issuer, idp, engine, role, agency_id=None, user_id=None) -> dict` with keys `agency`, `user`, `membership`, `sub`, `headers` (Authorization + `X-Membership-Id`); `user_id` reuses an existing user (e.g. a property's landlord) and their existing active membership for that role.
- `rls_helpers.py`: `assert_agency_isolated(app_engine, table, *, owner, other)`, `assert_write_rejected(app_engine, *, scope, sql, params)`, `forced_rls_tables(app_engine, tables) -> set[str]`.
- `fakes.py`: `FakeIdentityProvider.disabled: list[str]`, `.disable_failures: int` (next N `disable_user` calls raise `ClientError`); `FakeMediaStore` (`objects: dict[key, (bytes, content_type)]`, `posts`, `keys(prefix="") -> set[str]`).
- `image_factory.py`: `image_bytes(width=800, height=600, fmt="JPEG", mode="RGB")`, `jpeg_with_gps_and_orientation(width=200, height=100)`, `has_gps(data)`.
- `conftest.py` fixtures: `app_engine` (runtime role engine), `media` (`FakeMediaStore`, injected into `app`); settings carry `media_bucket="test-media"`, `media_public_base_url="https://media.test/media"`.

## Contract additions

Names not in the overview contract, defined here (one line each):

- `app.access.resources.filter_visible(stmt, column, ctx, kind)` - list-query helper over `visible_ids`.
- `app.access.slugs`: `slug_base(name)`, `with_suffix(base, n)`, `unique_agency_slug(session, name)`, `SLUG_PATTERN`.
- `app.access.repository.UnverifiedNewIdentity`, `grant_active_membership(...)`, `remove_role_membership(...)` (repository halves of the B5 service helpers).
- `app.auth.sessions.OAuthState` (NamedTuple `verifier`, `nonce`, `binding_hash`, `return_to`); `put_oauth_state(..., return_to=None)`; `pop_oauth_state` returns `OAuthState | None`.
- `app.auth.router.safe_return_to` and `RETURN_TO_PATTERN`.
- `app.core.media.MediaNotFound` (covers S3 404 and 403), `s3_client_kwargs`, `S3MediaStore.ensure_bucket()` (local only: bucket and CORS); `create_app(..., media=...)`.
- `app.core.images` constants listed above; `app.listings.media_keys.public_url`.
- Column `applications.withdrawn_at` (retention counts from it).
- SQL function `published_listing_agency(text)` and owner-only policy `listings_owner_select`.
- `app/core/display.py` (`ERASED_PERSON`, `display_name`, `display_email`).
- Schema `LandlordInviteIn` (overview wrote `InviteIn`, which is already the members invite schema; two models named `InviteIn` would rename both OpenAPI components and break the generated frontend types).
- Properties repository/service names and row dataclasses listed above; `app/properties/resolver.py` `PropertyResolver`.
- Test helpers listed above (`rls_helpers.py`, `image_factory.py`, `bearer_for_role`, `audit_rows`, `set_user_erased`, new factories, `app_engine` and `media` fixtures).

## Decisions made while planning

1. RLS policies use the Foundation expression `nullif(current_setting('app.agency_id', true), '')::uuid` (as in 0003), not the bare `::uuid` cast in the overview: an empty setting must mean "no rows", not an error.
2. `return_to` is stored in the server-side OAuth state record in Redis (already bound to the browser by the binding cookie) instead of a signed cookie; it is never on the callback URL. Validation uses `fullmatch`, so a trailing newline is rejected.
3. A login with no memberships now creates a user-only session and redirects to the validated `return_to`, else `/` (the existing frontend shows the no-access screen when `active_membership_id` is null). The `auth.login` audit row becomes `allowed` with metadata `{"user_only": true}`.
4. A brand-new identity whose email is not verified is refused (`UnverifiedNewIdentity`, audit reason `email_unverified_new`, no user row). The existing unit test that created such a user is updated to pass `email_verified=True`.
5. `require_user` refuses MFA-setup-only sessions and applies the Foundation bearer TOTP rule to users holding an elevated membership.
6. The `applicant` role also gets `profile.view` (every Foundation role has it; the spec table lists only the new keys).
7. Tenancy overlap uses inclusive ranges (`'[]'`): `end_date` is the last day of the tenancy, so a new tenancy can start the day after, not on the same day.
8. `applications.withdrawn_at` is added so retention can count from withdrawal (spec 5.6).
9. Erasure blanks `application_people.email`/`employment_status` and tenancy invite fields, so their "required" rules live in API schemas; the database enforces only what survives erasure (lead has a user, occupiers have no finances, lengths, enums).
10. An application's `property_id` must equal its listing's (composite FK to `listings (agency_id, id, property_id)`).
11. Public slug lookup is a `SECURITY DEFINER` function plus an owner-only SELECT policy on `listings`; `app_user` never bypasses RLS.
12. Agency slugs: the rule lives in `app/access/slugs.py` (used by `seed-agency`); migration 0004 keeps a frozen copy. Names that slug to fewer than 3 characters get `-agency` appended.
13. The `property` resolver covers landlords only. Tenants have no `properties.view`; they read property details through their tenancy (least privilege).
14. Landlords see co-landlords' names but not their emails (`email` is null unless the caller has `properties.manage`).
15. Occupancy is "an active tenancy covers today". `current_tenancy` is the active tenancy covering today, else the latest-starting active one, so a future active tenancy shows while the property is still `vacant`.
16. Archive refusal for a published listing is added by B9 (listings are built in parallel with B7).
17. S3 POST policies cannot express "one of these types", so the policy uses `starts-with image/` and the real format is verified by Pillow when the upload is completed.
18. moto runs on port 5050 (`MOTO_PORT`) because macOS reserves 5000 for AirPlay; this replaces port 5000 in overview clarification 5. Compose sets `PP_S3_ENDPOINT_URL=http://moto:5050`, `PP_MEDIA_BUCKET=pp-local-media`, `PP_MEDIA_PUBLIC_BASE_URL=http://moto:5050/pp-local-media/public`. Presigned and public URLs therefore use the host `moto`, so the browser needs `127.0.0.1 moto` in `/etc/hosts` (documented in `.env.example`; I4 should repeat it in `docs/runbooks/local-dev.md`). The API creates the bucket and its CORS rule (origin `app_base_url`, POST and GET) at start-up when `env=local` and an endpoint is set, so no manual `aws s3 mb` or `put-bucket-cors` step is needed.
19. `s3_endpoint_url` is refused outside `env=local`. The media bucket is not required at start-up (photo endpoints return 503 through `get_media` until it is set) so the API keeps booting before I2 deploys.
20. Coverage gains `concurrency = ["greenlet", "thread"]`: SQLAlchemy asyncio runs DB calls in greenlets and lines after them were reported as unrun.
21. Postcodes are normalised (upper case, one space before the inward code) and must match `^[A-Z]{1,2}[0-9][A-Z0-9]? [0-9][A-Z]{2}$` (also a DB `CHECK`).
22. Property search is `ILIKE` on the indexed expression with `%`, `_` and `\` escaped; lists are newest first with the Foundation cursor.
23. Animated images are rejected; transparency is kept (RGBA WebP).
24. Setting the approval authority to its current value is a no-op (no audit row).
25. `grant_membership`/`remove_role_membership` do not audit (their contract signatures have no actor); the calling flow's own audit row (`application.submit`, `tenancy.activate`, `tenancy.end`, `person.erase`) covers them.
26. The S3 client uses SigV4 with virtual-hosted regional addressing in AWS (matches the web CSP `https://<bucket>.s3.eu-west-2.amazonaws.com`) and path-style addressing only when `s3_endpoint_url` is set (moto). The region is `cognito_region`, which is eu-west-2 in every environment; no separate media region setting.
27. `MediaStore.get` treats S3 403 `AccessDenied` like 404 `NoSuchKey` (both raise `MediaNotFound`), because the task role has no `s3:ListBucket`. Other errors (throttling, 5xx) propagate as 500s rather than being reported as a missing upload.
28. `disable_user` passes the Cognito `sub` as `Username` (with email as the sign-in attribute the username is the sub). Verify against the pool during I-lane deployment.
29. `switch-membership` needed no code change for user-only sessions (it loads the target membership by user and id, not from the current one, and `/me` reads memberships from the database). B5 pins the apply flow with tests: membership granted after login appears in `/me`, switch returns 204, a `require("profile.view")` route then answers with that membership; foreign, removed and unknown ids return 403 and leave the session user-only. B6 tests assert the presigned POST URL in both modes (`https://<bucket>.s3.eu-west-2.amazonaws.com/` and `http://moto:5050/<bucket>`).

---

### Task B1: Migration 0004 - extensions, agency slugs, applicant role, permissions, check types

**Depends on:** - (wave 1).

**Files:**
- Create: `backend/migrations/versions/0004_reference_data.py`, `backend/app/access/slugs.py`, `backend/tests/integration/test_reference_data.py`, `backend/tests/unit/test_agency_slugs.py`
- Modify: `backend/app/access/models.py`, `backend/app/cli.py`, `backend/tests/factories.py`, `backend/tests/integration/test_access_schema.py`, `backend/tests/integration/test_access_service.py`, `backend/tests/integration/test_auth_routes.py`, `backend/tests/integration/test_cli.py`

**Interfaces:**
- Consumes: Foundation tables and seeds (0001-0003); `migrator_engine`, `migrated_db` fixtures.
- Produces:
  - Extensions `btree_gist`, `pg_trgm`.
  - `agencies.slug text NOT NULL UNIQUE CHECK (slug ~ '^[a-z0-9-]{3,40}$')`; `Agency.slug` on the ORM model.
  - Role `(5, "applicant")`; `ROLE_KEYS = ("agency_admin", "agency_staff", "landlord", "tenant", "applicant")`.
  - Permissions 6-17: `properties.view`, `properties.manage`, `properties.set_approval`, `tenancies.view`, `tenancies.manage`, `listings.manage`, `applications.view`, `applications.review`, `applications.decide`, `applications.apply`, `people.view`, `personal_data.erase`, granted per spec section 3 (applicant also keeps `profile.view`).
  - Table `check_types` with the four seeded rows (ids 1-4); `app_user` SELECT only.
  - `app.access.slugs`: `SLUG_MAX = 40`, `SLUG_PATTERN`, `slug_base(name: str) -> str`, `with_suffix(base: str, n: int) -> str`, `async unique_agency_slug(session: AsyncSession, name: str) -> str`.
  - `tests/factories.create_agency(engine, name: str | None = None, slug: str | None = None) -> UUID` (now always inserts a slug).

- [ ] **Step 1: Write the failing tests**

`backend/tests/unit/test_agency_slugs.py`:
```python
import pytest

from app.access.slugs import SLUG_PATTERN, slug_base, with_suffix


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Example Lettings", "example-lettings"),
        ("  Smith & Sons (London) Ltd.  ", "smith-sons-london-ltd"),
        ("ÀBC Homes", "bc-homes"),
        ("AB", "ab-agency"),
        ("!!", "agency"),
        ("x" * 60, "x" * 40),
    ],
)
def test_slug_base(name: str, expected: str) -> None:
    assert slug_base(name) == expected
    assert SLUG_PATTERN.fullmatch(slug_base(name))


def test_suffix_keeps_within_forty_characters() -> None:
    base = "a" * 40
    assert with_suffix(base, 1) == base
    assert with_suffix(base, 2) == "a" * 38 + "-2"
    assert with_suffix(base, 12) == "a" * 37 + "-12"
    assert len(with_suffix("ab-" + "c" * 37, 3)) <= 40
```

`backend/tests/integration/test_reference_data.py`:
```python
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.access.slugs import unique_agency_slug
from tests.factories import create_agency

pytestmark = pytest.mark.integration

EXPECTED = {
    "agency_admin": {
        "audit.view",
        "profile.view",
        "staff.invite",
        "staff.remove",
        "staff.view",
        "properties.view",
        "properties.manage",
        "tenancies.view",
        "tenancies.manage",
        "listings.manage",
        "applications.view",
        "applications.review",
        "applications.decide",
        "people.view",
        "personal_data.erase",
    },
    "agency_staff": {
        "staff.view",
        "profile.view",
        "properties.view",
        "properties.manage",
        "tenancies.view",
        "tenancies.manage",
        "listings.manage",
        "applications.view",
        "applications.review",
        "applications.decide",
        "people.view",
    },
    "landlord": {
        "profile.view",
        "properties.view",
        "properties.set_approval",
        "tenancies.view",
        "applications.view",
        "applications.decide",
    },
    "tenant": {"profile.view", "tenancies.view"},
    "applicant": {"profile.view", "applications.view", "applications.apply"},
}


async def test_role_permission_matrix(migrator_engine: AsyncEngine) -> None:
    async with migrator_engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT r.key, p.key FROM roles r "
                    "JOIN role_permissions rp ON rp.role_id = r.id "
                    "JOIN permissions p ON p.id = rp.permission_id"
                )
            )
        ).all()
    actual: dict[str, set[str]] = {}
    for role, perm in rows:
        actual.setdefault(role, set()).add(perm)
    assert actual == EXPECTED


async def test_check_types_seeded(migrator_engine: AsyncEngine) -> None:
    async with migrator_engine.connect() as conn:
        rows = (
            await conn.execute(
                text("SELECT key, applies_to, required_in FROM check_types ORDER BY position")
            )
        ).all()
    assert [tuple(r) for r in rows] == [
        ("right_to_rent", "every_adult", ["england"]),
        ("affordability", "applicants", []),
        ("previous_landlord_reference", "applicants", []),
        ("credit", "applicants", []),
    ]


async def test_app_user_reads_check_types_but_cannot_change_them(
    migrated_db: dict[str, str],
) -> None:
    engine = create_async_engine(migrated_db["app"])
    try:
        async with engine.connect() as conn:
            count = (await conn.execute(text("SELECT count(*) FROM check_types"))).scalar_one()
        assert count == 4
        for stmt in (
            "UPDATE check_types SET name = 'x'",
            "DELETE FROM check_types",
            "INSERT INTO check_types (id, key, name, applies_to, position) "
            "VALUES (99, 'x', 'x', 'applicants', 99)",
        ):
            with pytest.raises(DBAPIError):
                async with engine.begin() as conn:
                    await conn.execute(text(stmt))
    finally:
        await engine.dispose()


async def test_extensions_installed(migrator_engine: AsyncEngine) -> None:
    async with migrator_engine.connect() as conn:
        names = set(
            (
                await conn.execute(
                    text(
                        "SELECT extname FROM pg_extension "
                        "WHERE extname IN ('btree_gist', 'pg_trgm')"
                    )
                )
            ).scalars()
        )
    assert names == {"btree_gist", "pg_trgm"}


@pytest.mark.parametrize("slug", ["ab", "Upper-Case", "has space", "x" * 41, "under_score"])
async def test_agency_slug_format_enforced(migrator_engine: AsyncEngine, slug: str) -> None:
    with pytest.raises(IntegrityError):
        await create_agency(migrator_engine, slug=slug)


async def test_agency_slug_unique(migrator_engine: AsyncEngine) -> None:
    slug = f"dup-{uuid.uuid4().hex[:8]}"
    await create_agency(migrator_engine, slug=slug)
    with pytest.raises(IntegrityError):
        await create_agency(migrator_engine, slug=slug)


async def test_unique_agency_slug_skips_taken(migrator_engine: AsyncEngine) -> None:
    name = f"Slug Test {uuid.uuid4().hex[:6]}"
    base = name.lower().replace(" ", "-")
    await create_agency(migrator_engine, slug=base)
    await create_agency(migrator_engine, slug=f"{base}-2")
    async with migrator_engine.connect() as conn:
        from sqlalchemy.ext.asyncio import AsyncSession

        session = AsyncSession(bind=conn)
        assert await unique_agency_slug(session, name) == f"{base}-3"
```

Existing tests that pin the Foundation's role and permission lists change with the new seeds:

`backend/tests/integration/test_access_schema.py` (apply this change):
```diff
--- a/backend/tests/integration/test_access_schema.py
+++ b/backend/tests/integration/test_access_schema.py
@@ -37,15 +37,15 @@ async def test_roles_and_permissions_seeded(migrator_engine: AsyncEngine) -> Non
             .scalars()
             .all()
         )
-    assert roles == ["agency_admin", "agency_staff", "landlord", "tenant"]
-    assert admin_perms == [
+    assert roles == ["agency_admin", "agency_staff", "landlord", "tenant", "applicant"]
+    assert set(admin_perms) >= {
         "audit.view",
         "profile.view",
         "staff.invite",
         "staff.remove",
         "staff.view",
-    ]
-    assert tenant_perms == ["profile.view"]
+    }
+    assert set(tenant_perms) == {"profile.view", "tenancies.view"}
 
 
 async def test_membership_unique_per_agency_user_role(migrator_engine: AsyncEngine) -> None:
```

`backend/tests/integration/test_access_service.py` (apply this change):
```diff
--- a/backend/tests/integration/test_access_service.py
+++ b/backend/tests/integration/test_access_service.py
@@ -65,7 +65,8 @@ async def test_load_active_membership_returns_permissions(
     active = await load_active_membership(session, user_id=user, membership_id=m)
     assert active is not None
     assert active.agency_id == agency and active.role_key == "agency_staff"
-    assert active.permissions == frozenset({"staff.view", "profile.view"})
+    assert {"staff.view", "profile.view", "properties.manage"} <= active.permissions
+    assert "personal_data.erase" not in active.permissions
 
 
 async def test_load_active_membership_rejects_other_users_and_removed(
```

`backend/tests/integration/test_auth_routes.py` (apply this change):
```diff
--- a/backend/tests/integration/test_auth_routes.py
+++ b/backend/tests/integration/test_auth_routes.py
@@ -46,7 +46,14 @@ async def test_invited_landlord_logs_in_and_membership_activates(
     body = await me(client)
     assert body["user"]["full_name"] == "James Anderson"
     assert [m["role"] for m in body["memberships"]] == ["landlord"]
-    assert body["permissions"] == ["profile.view"]
+    assert body["permissions"] == [
+        "applications.decide",
+        "applications.view",
+        "profile.view",
+        "properties.set_approval",
+        "properties.view",
+        "tenancies.view",
+    ]
     assert body["csrf_token"] and body["mfa_setup_required"] is False
```

`backend/tests/integration/test_cli.py` (apply this change):
```diff
--- a/backend/tests/integration/test_cli.py
+++ b/backend/tests/integration/test_cli.py
@@ -157,3 +157,32 @@ def test_cli_main_exits_nonzero_with_stderr_message_on_refusal(
         cli.main()
     assert exc.value.code == 1
     assert "refusing to seed" in capsys.readouterr().err
+
+
+async def test_seed_agency_gives_new_agency_a_unique_slug(migrator_engine: AsyncEngine) -> None:
+    idp = FakeIdentityProvider()
+    suffix = uuid.uuid4().hex[:6]
+    a1, _ = await seed_agency(
+        migrator_engine,
+        idp,
+        name=f"Slug Lettings {suffix}",
+        admin_email=f"a1-{suffix}@example.test",
+        admin_name="A One",
+    )
+    a2, _ = await seed_agency(
+        migrator_engine,
+        idp,
+        name=f"Slug Lettings {suffix}!",
+        admin_email=f"a2-{suffix}@example.test",
+        admin_name="A Two",
+    )
+    async with migrator_engine.connect() as conn:
+        slugs = dict(
+            (
+                await conn.execute(
+                    text("SELECT id, slug FROM agencies WHERE id IN (:a, :b)"), {"a": a1, "b": a2}
+                )
+            ).all()
+        )
+    assert slugs[a1] == f"slug-lettings-{suffix}"
+    assert slugs[a2] == f"slug-lettings-{suffix}-2"
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest -q tests/unit/test_agency_slugs.py tests/integration/test_reference_data.py tests/integration/test_access_schema.py tests/integration/test_cli.py`
Expected: FAIL - collection error `ModuleNotFoundError: No module named 'app.access.slugs'`; after creating an empty module the integration tests fail with `relation "check_types" does not exist` and `column "slug" of relation "agencies" does not exist`.

- [ ] **Step 3: Write the migration**

The slug rule is copied into the migration on purpose (migrations never import application code, so later changes to the app cannot change what this revision did).

`backend/migrations/versions/0004_reference_data.py`:
```python
"""reference data: extensions, agency slugs, applicant role, new permissions, check types

Revision ID: 0004
Revises: 0003
"""

import re

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

NEW_ROLES = [(5, "applicant", "Applicant")]
NEW_PERMISSIONS = [
    (6, "properties.view", "View properties"),
    (7, "properties.manage", "Create, edit and archive properties and their landlords"),
    (8, "properties.set_approval", "Choose who decides applications for own property"),
    (9, "tenancies.view", "View tenancies"),
    (10, "tenancies.manage", "Create, activate and end tenancies"),
    (11, "listings.manage", "Create and publish listings"),
    (12, "applications.view", "View applications"),
    (13, "applications.review", "Record application checks"),
    (14, "applications.decide", "Approve or reject applications"),
    (15, "applications.apply", "Apply for a listing"),
    (16, "people.view", "View person records"),
    (17, "personal_data.erase", "Erase a person's personal data"),
]
_AGENCY_WIDE = [
    "properties.view",
    "properties.manage",
    "tenancies.view",
    "tenancies.manage",
    "listings.manage",
    "applications.view",
    "applications.review",
    "applications.decide",
    "people.view",
]
NEW_ROLE_PERMISSIONS = {
    "agency_admin": [*_AGENCY_WIDE, "personal_data.erase"],
    "agency_staff": _AGENCY_WIDE,
    "landlord": [
        "properties.view",
        "properties.set_approval",
        "tenancies.view",
        "applications.view",
        "applications.decide",
    ],
    "tenant": ["tenancies.view"],
    "applicant": ["profile.view", "applications.view", "applications.apply"],
}
CHECK_TYPES = [
    (1, "right_to_rent", "Right to Rent", "every_adult", ["england"], 1),
    (2, "affordability", "Affordability", "applicants", [], 2),
    (3, "previous_landlord_reference", "Previous landlord reference", "applicants", [], 3),
    (4, "credit", "Credit check", "applicants", [], 4),
]

# Frozen copy of the slug rule (migrations never import app code).
_NON_SLUG = re.compile(r"[^a-z0-9]+")
_SLUG_MAX = 40


def _slug_base(name: str) -> str:
    base = _NON_SLUG.sub("-", name.lower()).strip("-")[:_SLUG_MAX].strip("-")
    return base if len(base) >= 3 else (base + "-agency").strip("-")


def _unique_slug(name: str, taken: set[str]) -> str:
    base = _slug_base(name)
    candidate, n = base, 1
    while candidate in taken:
        n += 1
        suffix = f"-{n}"
        candidate = base[: _SLUG_MAX - len(suffix)].rstrip("-") + suffix
    taken.add(candidate)
    return candidate


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")

    op.execute("ALTER TABLE agencies ADD COLUMN slug text")
    bind = op.get_bind()
    taken: set[str] = set()
    rows = bind.execute(sa.text("SELECT id, name FROM agencies ORDER BY created_at, id")).all()
    for agency_id, name in rows:
        bind.execute(
            sa.text("UPDATE agencies SET slug = :s WHERE id = :i"),
            {"s": _unique_slug(name, taken), "i": agency_id},
        )
    op.execute("ALTER TABLE agencies ALTER COLUMN slug SET NOT NULL")
    op.execute("ALTER TABLE agencies ADD CONSTRAINT agencies_slug_key UNIQUE (slug)")
    op.execute(
        "ALTER TABLE agencies ADD CONSTRAINT agencies_slug_format "
        "CHECK (slug ~ '^[a-z0-9-]{3,40}$')"
    )

    for rid, key, name in NEW_ROLES:
        bind.execute(
            sa.text("INSERT INTO roles (id, key, name) VALUES (:i, :k, :n)"),
            {"i": rid, "k": key, "n": name},
        )
    for pid, key, desc in NEW_PERMISSIONS:
        bind.execute(
            sa.text("INSERT INTO permissions (id, key, description) VALUES (:i, :k, :d)"),
            {"i": pid, "k": key, "d": desc},
        )
    for role, perms in NEW_ROLE_PERMISSIONS.items():
        for perm in perms:
            bind.execute(
                sa.text(
                    "INSERT INTO role_permissions (role_id, permission_id) "
                    "SELECT r.id, p.id FROM roles r, permissions p "
                    "WHERE r.key = :r AND p.key = :p"
                ),
                {"r": role, "p": perm},
            )

    op.execute(
        """
        CREATE TABLE check_types (
          id smallint PRIMARY KEY,
          key text NOT NULL UNIQUE,
          name text NOT NULL,
          applies_to text NOT NULL CHECK (applies_to IN ('every_adult', 'applicants')),
          required_in text[] NOT NULL DEFAULT '{}'
            CHECK (required_in <@ ARRAY['england', 'wales', 'scotland', 'northern_ireland']),
          position smallint NOT NULL
        )
        """
    )
    for cid, key, name, applies_to, required_in, position in CHECK_TYPES:
        bind.execute(
            sa.text(
                "INSERT INTO check_types (id, key, name, applies_to, required_in, position) "
                "VALUES (:i, :k, :n, :a, :r, :p)"
            ),
            {
                "i": cid,
                "k": key,
                "n": name,
                "a": applies_to,
                "r": required_in,
                "p": position,
            },
        )
    # Global reference data: read-only to the app, no row-level security.
    op.execute("GRANT SELECT ON check_types TO app_user")


def downgrade() -> None:
    op.execute("REVOKE ALL ON check_types FROM app_user")
    op.execute("DROP TABLE check_types")
    bind = op.get_bind()
    new_keys = [key for _, key, _ in NEW_PERMISSIONS]
    bind.execute(
        sa.text(
            "DELETE FROM role_permissions WHERE permission_id IN "
            "(SELECT id FROM permissions WHERE key = ANY(:k))"
        ),
        {"k": new_keys},
    )
    bind.execute(
        sa.text(
            "DELETE FROM role_permissions WHERE role_id IN "
            "(SELECT id FROM roles WHERE key = 'applicant')"
        )
    )
    bind.execute(sa.text("DELETE FROM permissions WHERE key = ANY(:k)"), {"k": new_keys})
    # Applicant memberships cannot outlive the role they point at.
    bind.execute(
        sa.text(
            "DELETE FROM memberships WHERE role_id IN "
            "(SELECT id FROM roles WHERE key = 'applicant')"
        )
    )
    bind.execute(sa.text("DELETE FROM roles WHERE key = 'applicant'"))
    op.execute("ALTER TABLE agencies DROP CONSTRAINT agencies_slug_format")
    op.execute("ALTER TABLE agencies DROP CONSTRAINT agencies_slug_key")
    op.execute("ALTER TABLE agencies DROP COLUMN slug")
    op.execute("DROP EXTENSION IF EXISTS pg_trgm")
    op.execute("DROP EXTENSION IF EXISTS btree_gist")
```

- [ ] **Step 4: Implement the slug rule, model change, CLI and factory**

`backend/app/access/slugs.py`:
```python
import re

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

SLUG_MAX = 40
SLUG_PATTERN = re.compile(r"[a-z0-9-]{3,40}")
_NON_SLUG = re.compile(r"[^a-z0-9]+")


def slug_base(name: str) -> str:
    """Lowercase, runs of anything outside [a-z0-9] become '-', trimmed to 40 characters."""
    base = _NON_SLUG.sub("-", name.lower()).strip("-")[:SLUG_MAX].strip("-")
    return base if len(base) >= 3 else (base + "-agency").strip("-")


def with_suffix(base: str, n: int) -> str:
    if n <= 1:
        return base
    suffix = f"-{n}"
    return base[: SLUG_MAX - len(suffix)].rstrip("-") + suffix


async def unique_agency_slug(session: AsyncSession, name: str) -> str:
    """First free slug for a new agency: base, base-2, base-3, ...

    Needs a session that can see every agency (the migrator's owner policy).
    """
    base = slug_base(name)
    taken = set(
        (
            await session.execute(
                text("SELECT slug FROM agencies WHERE slug = :b OR slug LIKE :p"),
                {"b": base, "p": base[: SLUG_MAX - 4] + "%"},
            )
        ).scalars()
    )
    n = 1
    while with_suffix(base, n) in taken:
        n += 1
    return with_suffix(base, n)
```

`backend/app/access/models.py` (apply this change):
```diff
--- a/backend/app/access/models.py
+++ b/backend/app/access/models.py
@@ -7,7 +7,7 @@ from sqlalchemy import Column, DateTime, ForeignKey, SmallInteger, Table, Text,
 from sqlalchemy.dialects.postgresql import CITEXT, JSONB, UUID
 from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
 
-ROLE_KEYS = ("agency_admin", "agency_staff", "landlord", "tenant")
+ROLE_KEYS = ("agency_admin", "agency_staff", "landlord", "tenant", "applicant")
 
 
 class MembershipStatus(StrEnum):
@@ -26,6 +26,7 @@ class Agency(Base):
         UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
     )
     name: Mapped[str] = mapped_column(Text)
+    slug: Mapped[str] = mapped_column(Text, unique=True)
     created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
```

`seed-agency` must give a new agency a slug now that the column is `NOT NULL`:

`backend/app/cli.py` (apply this change):
```diff
--- a/backend/app/cli.py
+++ b/backend/app/cli.py
@@ -13,6 +13,7 @@ from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engin
 
 from app.access import repository as repo
 from app.access.service import identity_matches_email
+from app.access.slugs import unique_agency_slug
 from app.auth.idp import CognitoIdentityProvider, IdentityProvider
 from app.core.config import Settings, get_settings
 from app.core.db import set_db_scope
@@ -44,8 +45,8 @@ async def seed_agency(
         await set_db_scope(session, agency_id=agency_id)
         if existing is None:
             await session.execute(
-                text("INSERT INTO agencies (id, name) VALUES (:id, :n)"),
-                {"id": agency_id, "n": name},
+                text("INSERT INTO agencies (id, name, slug) VALUES (:id, :n, :s)"),
+                {"id": agency_id, "n": name, "s": await unique_agency_slug(session, name)},
             )
         user = await repo.find_or_create_user(
             session,
```

`backend/tests/factories.py` (apply this change):
```diff
--- a/backend/tests/factories.py
+++ b/backend/tests/factories.py
@@ -5,12 +5,17 @@ from sqlalchemy import text
 from sqlalchemy.ext.asyncio import AsyncEngine
 
 
-async def create_agency(engine: AsyncEngine, name: str | None = None) -> UUID:
+async def create_agency(
+    engine: AsyncEngine, name: str | None = None, slug: str | None = None
+) -> UUID:
     async with engine.begin() as conn:
         return (
             await conn.execute(
-                text("INSERT INTO agencies (name) VALUES (:n) RETURNING id"),
-                {"n": name or f"Agency {uuid.uuid4().hex[:6]}"},
+                text("INSERT INTO agencies (name, slug) VALUES (:n, :s) RETURNING id"),
+                {
+                    "n": name or f"Agency {uuid.uuid4().hex[:6]}",
+                    "s": slug or f"agency-{uuid.uuid4().hex[:12]}",
+                },
             )
         ).scalar_one()
```

- [ ] **Step 5: Run the tests to verify they pass**

Run: `uv run pytest -q tests/unit/test_agency_slugs.py tests/integration/test_reference_data.py tests/integration/test_access_schema.py tests/integration/test_cli.py tests/integration/test_access_service.py tests/integration/test_auth_routes.py tests/integration/test_migrations_roundtrip.py`
Expected: all pass (the round-trip test downgrades to 0001 and upgrades again, exercising the 0004 downgrade and the slug backfill over existing agencies).

Then the whole suite: `uv run pytest -q` - expected: all pass.

- [ ] **Step 6: Lint and type-check**

Run: `uv run ruff check . && uv run ruff format --check . && uv run mypy app`
Expected: `All checks passed!`, files already formatted, `Success: no issues found`.

- [ ] **Step 7: Commit**

```bash
git add backend/migrations/versions/0004_reference_data.py backend/app/access/slugs.py backend/app/access/models.py backend/app/cli.py backend/tests/factories.py backend/tests/unit/test_agency_slugs.py backend/tests/integration/test_reference_data.py backend/tests/integration/test_access_schema.py backend/tests/integration/test_access_service.py backend/tests/integration/test_auth_routes.py backend/tests/integration/test_cli.py
git commit -m "feat(backend): reference data for properties - agency slugs, applicant role, permissions, check types

Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task B2: Migration 0005 - properties, landlords, tenancies, tenants; models; DB tests

**Depends on:** B1 (wave 2).

**Files:**
- Create: `backend/migrations/versions/0005_portfolio.py`, `backend/app/models_registry.py`, `backend/app/properties/__init__.py`, `backend/app/properties/models.py`, `backend/app/tenancies/__init__.py`, `backend/app/tenancies/models.py`, `backend/tests/rls_helpers.py`, `backend/tests/integration/test_portfolio_schema.py`, `backend/tests/integration/test_models_match_schema.py`
- Modify: `backend/tests/conftest.py`, `backend/tests/factories.py`

**Interfaces:**
- Consumes: `agencies`, `users`, `btree_gist`, `pg_trgm` (B1); `migrator_engine`, `migrated_db`.
- Produces:
  - Tables `properties`, `property_landlords`, `tenancies`, `tenancy_tenants` exactly as in "Names for later tasks", RLS forced with policy `agency_isolation`, grants: properties S/I/U, property_landlords S/I/U/D, tenancies S/I/U, tenancy_tenants S/I/U/D.
  - ORM classes `Property`, `PropertyLandlord`, `Tenancy`, `TenancyTenant` and their constants; `app.models_registry` (`Base` with every model imported).
  - Fixture `app_engine`; module `tests/rls_helpers.py`; factories `create_property`, `create_landlord_link`, `create_tenancy`, `add_tenancy_tenant` (signatures in "Names for later tasks").

- [ ] **Step 1: Write the test helpers and failing tests**

`backend/tests/rls_helpers.py`:
```python
"""Shared row-level security assertions for agency-owned tables."""

from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine


async def _count(engine: AsyncEngine, table: str, *, scope: UUID | None, owner: UUID) -> int:
    async with engine.begin() as conn:
        if scope is not None:
            await conn.execute(
                text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(scope)}
            )
        return int(
            (
                await conn.execute(
                    text(f"SELECT count(*) FROM {table} WHERE agency_id = :o"),  # noqa: S608
                    {"o": owner},
                )
            ).scalar_one()
        )


async def assert_agency_isolated(
    app_engine: AsyncEngine, table: str, *, owner: UUID, other: UUID
) -> None:
    """Rows of `owner` are visible only when the transaction is scoped to `owner`."""
    assert await _count(app_engine, table, scope=owner, owner=owner) > 0
    assert await _count(app_engine, table, scope=None, owner=owner) == 0
    assert await _count(app_engine, table, scope=other, owner=owner) == 0
    async with app_engine.begin() as conn:
        total = (await conn.execute(text(f"SELECT count(*) FROM {table}"))).scalar_one()  # noqa: S608
    assert total == 0


async def assert_write_rejected(
    app_engine: AsyncEngine, *, scope: UUID, sql: str, params: dict[str, Any]
) -> None:
    with pytest.raises(DBAPIError):
        async with app_engine.begin() as conn:
            await conn.execute(
                text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(scope)}
            )
            await conn.execute(text(sql), params)


async def forced_rls_tables(app_engine: AsyncEngine, tables: list[str]) -> set[str]:
    async with app_engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT relname FROM pg_class WHERE relname = ANY(:t) "
                "AND relrowsecurity AND relforcerowsecurity"
            ),
            {"t": tables},
        )
        return set(rows.scalars())
```

`backend/tests/conftest.py` (apply this change):
```diff
--- a/backend/tests/conftest.py
+++ b/backend/tests/conftest.py
@@ -113,3 +113,11 @@ async def migrator_engine(migrated_db: dict[str, str]) -> AsyncIterator[AsyncEng
     engine = create_async_engine(migrated_db["migrator"])
     yield engine
     await engine.dispose()
+
+
+@pytest.fixture
+async def app_engine(migrated_db: dict[str, str]) -> AsyncIterator[AsyncEngine]:
+    """Engine connected as the runtime role (subject to row-level security)."""
+    engine = create_async_engine(migrated_db["app"])
+    yield engine
+    await engine.dispose()
```

`backend/tests/factories.py` (apply this change):
```diff
--- a/backend/tests/factories.py
+++ b/backend/tests/factories.py
@@ -1,8 +1,9 @@
 import uuid
+from datetime import date
 from uuid import UUID
 
 from sqlalchemy import text
-from sqlalchemy.ext.asyncio import AsyncEngine
+from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine
 
 
 async def create_agency(
@@ -59,3 +60,142 @@ async def create_membership(
                 {"a": agency_id, "u": user_id, "r": role_key, "s": status},
             )
         ).scalar_one()
+
+
+async def _scoped(conn: AsyncConnection, agency_id: UUID) -> None:
+    await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency_id)})
+
+
+async def create_property(
+    engine: AsyncEngine,
+    agency_id: UUID,
+    *,
+    address_line1: str | None = None,
+    town: str = "London",
+    postcode: str = "E14 5AB",
+    jurisdiction: str = "england",
+    property_type: str = "flat",
+    bedrooms: int = 2,
+    bathrooms: int = 1,
+    furnishing: str = "furnished",
+    approval_authority: str = "landlord",
+    reference: str | None = None,
+    archived: bool = False,
+) -> UUID:
+    async with engine.begin() as conn:
+        await _scoped(conn, agency_id)
+        return (
+            await conn.execute(
+                text(
+                    "INSERT INTO properties (agency_id, reference, address_line1, town, postcode, "
+                    "jurisdiction, property_type, bedrooms, bathrooms, furnishing, "
+                    "approval_authority, archived_at) VALUES (:a, :ref, :l1, :town, :pc, :j, :pt, "
+                    ":bed, :bath, :f, :aa, CASE WHEN :arch THEN now() END) RETURNING id"
+                ),
+                {
+                    "a": agency_id,
+                    "ref": reference,
+                    "l1": address_line1 or f"{uuid.uuid4().int % 900 + 1} Test Street",
+                    "town": town,
+                    "pc": postcode,
+                    "j": jurisdiction,
+                    "pt": property_type,
+                    "bed": bedrooms,
+                    "bath": bathrooms,
+                    "f": furnishing,
+                    "aa": approval_authority,
+                    "arch": archived,
+                },
+            )
+        ).scalar_one()
+
+
+async def create_landlord_link(
+    engine: AsyncEngine,
+    agency_id: UUID,
+    property_id: UUID,
+    user_id: UUID,
+    *,
+    is_primary: bool = True,
+) -> None:
+    async with engine.begin() as conn:
+        await _scoped(conn, agency_id)
+        await conn.execute(
+            text(
+                "INSERT INTO property_landlords (agency_id, property_id, user_id, is_primary) "
+                "VALUES (:a, :p, :u, :prim)"
+            ),
+            {"a": agency_id, "p": property_id, "u": user_id, "prim": is_primary},
+        )
+
+
+async def create_tenancy(
+    engine: AsyncEngine,
+    agency_id: UUID,
+    property_id: UUID,
+    *,
+    status: str = "draft",
+    start_date: date | None = None,
+    end_date: date | None = None,
+    rent_pence: int = 185000,
+    rent_frequency: str = "monthly",
+    notice_period_days: int = 30,
+    application_id: UUID | None = None,
+) -> UUID:
+    start = start_date or date.today()
+    async with engine.begin() as conn:
+        await _scoped(conn, agency_id)
+        return (
+            await conn.execute(
+                text(
+                    "INSERT INTO tenancies (agency_id, property_id, application_id, status, "
+                    "start_date, end_date, rent_pence, rent_frequency, notice_period_days, "
+                    "activated_at, ended_on, end_reason) VALUES (:a, :p, :app, :s, :sd, :ed, "
+                    ":rent, :freq, :notice, CASE WHEN :s <> 'draft' THEN now() END, "
+                    "CASE WHEN :s = 'ended' THEN CAST(:sd AS date) END, "
+                    "CASE WHEN :s = 'ended' THEN 'other' END) RETURNING id"
+                ),
+                {
+                    "a": agency_id,
+                    "p": property_id,
+                    "app": application_id,
+                    "s": status,
+                    "sd": start,
+                    "ed": end_date,
+                    "rent": rent_pence,
+                    "freq": rent_frequency,
+                    "notice": notice_period_days,
+                },
+            )
+        ).scalar_one()
+
+
+async def add_tenancy_tenant(
+    engine: AsyncEngine,
+    agency_id: UUID,
+    tenancy_id: UUID,
+    *,
+    user_id: UUID | None = None,
+    invite_full_name: str | None = None,
+    invite_email: str | None = None,
+    is_lead: bool = False,
+) -> UUID:
+    async with engine.begin() as conn:
+        await _scoped(conn, agency_id)
+        return (
+            await conn.execute(
+                text(
+                    "INSERT INTO tenancy_tenants (agency_id, tenancy_id, user_id, "
+                    "invite_full_name, invite_email, is_lead) VALUES (:a, :t, :u, :n, :e, :lead) "
+                    "RETURNING id"
+                ),
+                {
+                    "a": agency_id,
+                    "t": tenancy_id,
+                    "u": user_id,
+                    "n": invite_full_name,
+                    "e": invite_email,
+                    "lead": is_lead,
+                },
+            )
+        ).scalar_one()
```

`backend/tests/integration/test_portfolio_schema.py`:
```python
from datetime import date, timedelta
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.factories import (
    add_tenancy_tenant,
    create_agency,
    create_landlord_link,
    create_property,
    create_tenancy,
    create_user,
)
from tests.rls_helpers import assert_agency_isolated, assert_write_rejected, forced_rls_tables

pytestmark = pytest.mark.integration
TABLES = ["properties", "property_landlords", "tenancies", "tenancy_tenants"]


async def _portfolio(engine: AsyncEngine, agency: UUID) -> dict[str, UUID]:
    landlord, tenant = await create_user(engine), await create_user(engine)
    prop = await create_property(engine, agency)
    await create_landlord_link(engine, agency, prop, landlord)
    tenancy = await create_tenancy(engine, agency, prop)
    tt = await add_tenancy_tenant(engine, agency, tenancy, user_id=tenant, is_lead=True)
    return {
        "agency": agency,
        "landlord": landlord,
        "tenant": tenant,
        "property": prop,
        "tenancy": tenancy,
        "tenancy_tenant": tt,
    }


@pytest.fixture
async def two(migrator_engine: AsyncEngine) -> dict[str, dict[str, UUID]]:
    a = await _portfolio(migrator_engine, await create_agency(migrator_engine))
    b = await _portfolio(migrator_engine, await create_agency(migrator_engine))
    return {"a": a, "b": b}


async def test_rls_enabled_and_forced(app_engine: AsyncEngine) -> None:
    assert await forced_rls_tables(app_engine, TABLES) == set(TABLES)


@pytest.mark.parametrize("table", TABLES)
async def test_rows_visible_only_in_own_agency(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]], table: str
) -> None:
    await assert_agency_isolated(
        app_engine, table, owner=two["a"]["agency"], other=two["b"]["agency"]
    )


async def test_insert_with_other_agency_id_rejected(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a, b = two["a"], two["b"]
    cases = [
        (
            "INSERT INTO properties (agency_id, address_line1, town, postcode, jurisdiction, "
            "property_type, bedrooms, bathrooms, furnishing) VALUES (:b, '1 X St', 'Leeds', "
            "'LS1 1AA', 'england', 'flat', 1, 1, 'furnished')",
            {"b": b["agency"]},
        ),
        (
            "INSERT INTO property_landlords (agency_id, property_id, user_id) VALUES (:b, :p, :u)",
            {"b": b["agency"], "p": b["property"], "u": a["landlord"]},
        ),
        (
            "INSERT INTO tenancies (agency_id, property_id, start_date, rent_pence, "
            "rent_frequency) VALUES (:b, :p, current_date, 1000, 'monthly')",
            {"b": b["agency"], "p": b["property"]},
        ),
        (
            "INSERT INTO tenancy_tenants (agency_id, tenancy_id, user_id) VALUES (:b, :t, :u)",
            {"b": b["agency"], "t": b["tenancy"], "u": a["tenant"]},
        ),
    ]
    for sql, params in cases:
        await assert_write_rejected(app_engine, scope=a["agency"], sql=sql, params=params)


async def test_update_cannot_move_row_to_other_agency(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    await assert_write_rejected(
        app_engine,
        scope=two["a"]["agency"],
        sql="UPDATE properties SET agency_id = :b WHERE id = :p",
        params={"b": two["b"]["agency"], "p": two["a"]["property"]},
    )


@pytest.mark.parametrize(
    ("sql", "keys"),
    [
        (
            "INSERT INTO property_landlords (agency_id, property_id, user_id) "
            "VALUES (:a, :other_property, :user)",
            ("other_property",),
        ),
        (
            "INSERT INTO tenancies (agency_id, property_id, start_date, rent_pence, "
            "rent_frequency) VALUES (:a, :other_property, current_date, 1000, 'monthly')",
            ("other_property",),
        ),
        (
            "INSERT INTO tenancy_tenants (agency_id, tenancy_id, user_id) "
            "VALUES (:a, :other_tenancy, :user)",
            ("other_tenancy",),
        ),
    ],
)
async def test_composite_foreign_keys_block_cross_agency_links(
    migrator_engine: AsyncEngine,
    two: dict[str, dict[str, UUID]],
    sql: str,
    keys: tuple[str, ...],
) -> None:
    a, b = two["a"], two["b"]
    params = {
        "a": a["agency"],
        "user": await create_user(migrator_engine),
        "other_property": b["property"],
        "other_tenancy": b["tenancy"],
    }
    with pytest.raises(IntegrityError):
        async with migrator_engine.begin() as conn:
            await conn.execute(
                text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(a["agency"])}
            )
            await conn.execute(text(sql), {k: params[k] for k in ("a", "user", *keys)})


async def test_app_user_cannot_delete_properties_or_tenancies(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    for table in ("properties", "tenancies"):
        await assert_write_rejected(
            app_engine,
            scope=two["a"]["agency"],
            sql=f"DELETE FROM {table}",  # noqa: S608
            params={},
        )


async def test_active_tenancies_on_one_property_cannot_overlap(
    migrator_engine: AsyncEngine,
) -> None:
    agency = await create_agency(migrator_engine)
    prop = await create_property(migrator_engine, agency)
    start = date(2027, 1, 1)
    await create_tenancy(
        migrator_engine,
        agency,
        prop,
        status="active",
        start_date=start,
        end_date=date(2027, 12, 31),
    )
    # Ending on the last day of the first tenancy overlaps (inclusive range).
    with pytest.raises(IntegrityError):
        await create_tenancy(
            migrator_engine, agency, prop, status="active", start_date=date(2027, 12, 31)
        )
    # Periodic (no end date) starting inside the first one overlaps too.
    with pytest.raises(IntegrityError):
        await create_tenancy(
            migrator_engine, agency, prop, status="active", start_date=date(2027, 6, 1)
        )
    # The day after is fine, and drafts or ended tenancies never conflict.
    await create_tenancy(
        migrator_engine, agency, prop, status="active", start_date=date(2028, 1, 1)
    )
    await create_tenancy(migrator_engine, agency, prop, status="draft", start_date=start)
    await create_tenancy(migrator_engine, agency, prop, status="ended", start_date=start)
    # Another property is independent.
    other = await create_property(migrator_engine, agency)
    await create_tenancy(migrator_engine, agency, other, status="active", start_date=start)


async def test_tenancy_date_and_money_rules(migrator_engine: AsyncEngine) -> None:
    agency = await create_agency(migrator_engine)
    prop = await create_property(migrator_engine, agency)
    with pytest.raises(IntegrityError):
        await create_tenancy(
            migrator_engine, agency, prop, start_date=date(2027, 1, 1), end_date=date(2027, 1, 1)
        )
    with pytest.raises(IntegrityError):
        await create_tenancy(migrator_engine, agency, prop, rent_pence=0)
    with pytest.raises(IntegrityError):
        await create_tenancy(migrator_engine, agency, prop, notice_period_days=366)
    with pytest.raises(IntegrityError):
        await create_tenancy(migrator_engine, agency, prop, rent_frequency="daily")


async def test_one_lead_per_tenancy_and_unique_tenants(migrator_engine: AsyncEngine) -> None:
    agency = await create_agency(migrator_engine)
    prop = await create_property(migrator_engine, agency)
    tenancy = await create_tenancy(migrator_engine, agency, prop)
    u1, u2 = await create_user(migrator_engine), await create_user(migrator_engine)
    await add_tenancy_tenant(migrator_engine, agency, tenancy, user_id=u1, is_lead=True)
    with pytest.raises(IntegrityError):
        await add_tenancy_tenant(migrator_engine, agency, tenancy, user_id=u2, is_lead=True)
    with pytest.raises(IntegrityError):
        await add_tenancy_tenant(migrator_engine, agency, tenancy, user_id=u1)
    await add_tenancy_tenant(
        migrator_engine, agency, tenancy, invite_full_name="Sam Lee", invite_email="sam@x.test"
    )
    with pytest.raises(IntegrityError):
        await add_tenancy_tenant(
            migrator_engine, agency, tenancy, invite_full_name="Sam", invite_email="SAM@x.test"
        )


@pytest.mark.parametrize(
    ("user", "name", "email"),
    [(False, None, None), (False, "Only Name", None), (True, "Both", "both@x.test")],
)
async def test_tenant_is_either_a_user_or_an_invite(
    migrator_engine: AsyncEngine, user: bool, name: str | None, email: str | None
) -> None:
    agency = await create_agency(migrator_engine)
    tenancy = await create_tenancy(
        migrator_engine, agency, await create_property(migrator_engine, agency)
    )
    user_id = await create_user(migrator_engine) if user else None
    with pytest.raises(IntegrityError):
        await add_tenancy_tenant(
            migrator_engine,
            agency,
            tenancy,
            user_id=user_id,
            invite_full_name=name,
            invite_email=email,
        )


async def test_one_primary_landlord_per_property(migrator_engine: AsyncEngine) -> None:
    agency = await create_agency(migrator_engine)
    prop = await create_property(migrator_engine, agency)
    await create_landlord_link(migrator_engine, agency, prop, await create_user(migrator_engine))
    await create_landlord_link(
        migrator_engine, agency, prop, await create_user(migrator_engine), is_primary=False
    )
    with pytest.raises(IntegrityError):
        await create_landlord_link(
            migrator_engine, agency, prop, await create_user(migrator_engine)
        )


@pytest.mark.parametrize("postcode", ["e14 5ab", "E145AB", "E14  5AB", "123 456", "E14 5A"])
async def test_postcode_must_be_normalised(migrator_engine: AsyncEngine, postcode: str) -> None:
    agency = await create_agency(migrator_engine)
    with pytest.raises(IntegrityError):
        await create_property(migrator_engine, agency, postcode=postcode)


@pytest.mark.parametrize("postcode", ["E14 5AB", "SW1A 1AA", "M1 1AE", "B33 8TH", "CR2 6XH"])
async def test_valid_postcodes_accepted(migrator_engine: AsyncEngine, postcode: str) -> None:
    await create_property(migrator_engine, await create_agency(migrator_engine), postcode=postcode)


async def test_trigram_search_index_exists(migrator_engine: AsyncEngine) -> None:
    async with migrator_engine.connect() as conn:
        indexdef = (
            await conn.execute(
                text("SELECT indexdef FROM pg_indexes WHERE indexname = 'properties_search_idx'")
            )
        ).scalar_one()
    assert "gin_trgm_ops" in indexdef


async def test_ended_tenancy_requires_end_fields(migrator_engine: AsyncEngine) -> None:
    agency = await create_agency(migrator_engine)
    tenancy = await create_tenancy(
        migrator_engine,
        agency,
        await create_property(migrator_engine, agency),
        status="active",
        start_date=date.today() - timedelta(days=30),
    )
    with pytest.raises(DBAPIError):
        async with migrator_engine.begin() as conn:
            await conn.execute(
                text("UPDATE tenancies SET status = 'ended' WHERE id = :t"), {"t": tenancy}
            )
```

`backend/tests/integration/test_models_match_schema.py`:
```python
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.models_registry import Base

pytestmark = pytest.mark.integration


async def test_every_model_column_exists_in_the_database(migrator_engine: AsyncEngine) -> None:
    async with migrator_engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT table_name, column_name FROM information_schema.columns "
                    "WHERE table_schema = 'public'"
                )
            )
        ).all()
    db_columns = {(t, c) for t, c in rows}
    missing = [
        (table.name, column.name)
        for table in Base.metadata.sorted_tables
        for column in table.columns
        if (table.name, column.name) not in db_columns
    ]
    assert missing == []


def test_registry_knows_portfolio_tables() -> None:
    assert {"properties", "property_landlords", "tenancies", "tenancy_tenants"} <= set(
        Base.metadata.tables
    )
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest -q tests/integration/test_portfolio_schema.py tests/integration/test_models_match_schema.py`
Expected: FAIL - `ModuleNotFoundError: No module named 'app.models_registry'` for the models test, and `relation "properties" does not exist` from the factories in the schema tests.

- [ ] **Step 3: Write the migration**

The tenancy overlap rule is an exclusion constraint over active tenancies only; draft and ended tenancies never conflict. `application_id` gets its foreign key in 0006, once `applications` exists.

`backend/migrations/versions/0005_portfolio.py`:
```python
"""portfolio: properties, property landlords, tenancies, tenancy tenants

Revision ID: 0005
Revises: 0004
"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

AGENCY = "nullif(current_setting('app.agency_id', true), '')::uuid"
POSTCODE_RE = "^[A-Z]{1,2}[0-9][A-Z0-9]? [0-9][A-Z]{2}$"
# Search text for the trigram index; repository queries must use the identical expression.
SEARCH_EXPR = (
    "(coalesce(reference, '') || ' ' || address_line1 || ' ' || coalesce(address_line2, '') "
    "|| ' ' || town || ' ' || postcode)"
)
AGENCY_TABLES = ["properties", "property_landlords", "tenancies", "tenancy_tenants"]
GRANTS = {
    "properties": "SELECT, INSERT, UPDATE",
    "property_landlords": "SELECT, INSERT, UPDATE, DELETE",
    "tenancies": "SELECT, INSERT, UPDATE",
    "tenancy_tenants": "SELECT, INSERT, UPDATE, DELETE",
}

TABLES = [
    f"""
    CREATE TABLE properties (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL REFERENCES agencies(id),
      reference text CHECK (reference IS NULL OR char_length(reference) BETWEEN 1 AND 50),
      address_line1 text NOT NULL CHECK (char_length(address_line1) BETWEEN 1 AND 200),
      address_line2 text CHECK (address_line2 IS NULL OR char_length(address_line2) <= 200),
      town text NOT NULL CHECK (char_length(town) BETWEEN 1 AND 100),
      postcode text NOT NULL CHECK (postcode ~ '{POSTCODE_RE}'),
      jurisdiction text NOT NULL
        CHECK (jurisdiction IN ('england', 'wales', 'scotland', 'northern_ireland')),
      property_type text NOT NULL CHECK (property_type IN
        ('flat', 'house', 'maisonette', 'bungalow', 'studio', 'room', 'other')),
      bedrooms smallint NOT NULL CHECK (bedrooms BETWEEN 0 AND 20),
      bathrooms smallint NOT NULL CHECK (bathrooms BETWEEN 0 AND 20),
      furnishing text NOT NULL
        CHECK (furnishing IN ('furnished', 'part_furnished', 'unfurnished')),
      approval_authority text NOT NULL DEFAULT 'landlord'
        CHECK (approval_authority IN ('landlord', 'agency')),
      archived_at timestamptz,
      created_at timestamptz NOT NULL DEFAULT now(),
      updated_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (agency_id, id)
    )
    """,
    "CREATE INDEX properties_agency_created_idx ON properties (agency_id, created_at, id)",
    f"CREATE INDEX properties_search_idx ON properties USING gin ({SEARCH_EXPR} gin_trgm_ops)",
    """
    CREATE TABLE property_landlords (
      agency_id uuid NOT NULL,
      property_id uuid NOT NULL,
      user_id uuid NOT NULL REFERENCES users(id),
      is_primary boolean NOT NULL DEFAULT false,
      added_by uuid REFERENCES users(id),
      created_at timestamptz NOT NULL DEFAULT now(),
      PRIMARY KEY (property_id, user_id),
      FOREIGN KEY (agency_id, property_id) REFERENCES properties (agency_id, id)
    )
    """,
    """
    CREATE UNIQUE INDEX property_landlords_one_primary
      ON property_landlords (property_id) WHERE is_primary
    """,
    "CREATE INDEX property_landlords_user_idx ON property_landlords (agency_id, user_id)",
    """
    CREATE TABLE tenancies (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL REFERENCES agencies(id),
      property_id uuid NOT NULL,
      application_id uuid,
      status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'active', 'ended')),
      start_date date NOT NULL,
      end_date date,
      rent_pence bigint NOT NULL CHECK (rent_pence > 0),
      rent_frequency text NOT NULL CHECK (rent_frequency IN ('monthly', 'weekly')),
      notice_period_days smallint NOT NULL DEFAULT 30
        CHECK (notice_period_days BETWEEN 0 AND 365),
      ended_on date,
      end_reason text CHECK (end_reason IS NULL OR end_reason IN
        ('notice_given', 'fixed_term_ended', 'surrender', 'eviction', 'created_in_error',
         'other')),
      activated_at timestamptz,
      activated_by uuid REFERENCES users(id),
      created_at timestamptz NOT NULL DEFAULT now(),
      updated_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (agency_id, id),
      FOREIGN KEY (agency_id, property_id) REFERENCES properties (agency_id, id),
      CONSTRAINT tenancies_end_after_start CHECK (end_date IS NULL OR end_date > start_date),
      CONSTRAINT tenancies_ended_on_after_start
        CHECK (ended_on IS NULL OR ended_on >= start_date),
      CONSTRAINT tenancies_ended_fields
        CHECK ((status = 'ended') = (ended_on IS NOT NULL AND end_reason IS NOT NULL)),
      CONSTRAINT tenancies_activation_fields
        CHECK (status = 'draft' OR activated_at IS NOT NULL),
      CONSTRAINT tenancies_no_overlap EXCLUDE USING gist (
        property_id WITH =,
        daterange(start_date, coalesce(end_date, 'infinity'::date), '[]') WITH &&
      ) WHERE (status = 'active')
    )
    """,
    "CREATE INDEX tenancies_agency_created_idx ON tenancies (agency_id, created_at, id)",
    "CREATE INDEX tenancies_property_idx ON tenancies (property_id, status)",
    """
    CREATE UNIQUE INDEX tenancies_one_per_application
      ON tenancies (application_id) WHERE application_id IS NOT NULL
    """,
    """
    CREATE TABLE tenancy_tenants (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL,
      tenancy_id uuid NOT NULL,
      user_id uuid REFERENCES users(id),
      invite_full_name text
        CHECK (invite_full_name IS NULL OR char_length(invite_full_name) <= 200),
      invite_email text CHECK (invite_email IS NULL OR char_length(invite_email) <= 320),
      is_lead boolean NOT NULL DEFAULT false,
      created_at timestamptz NOT NULL DEFAULT now(),
      FOREIGN KEY (agency_id, tenancy_id) REFERENCES tenancies (agency_id, id),
      CONSTRAINT tenancy_tenants_user_or_invite CHECK (
        (user_id IS NOT NULL AND invite_full_name IS NULL AND invite_email IS NULL)
        OR (user_id IS NULL AND invite_full_name IS NOT NULL AND invite_email IS NOT NULL)
      )
    )
    """,
    """
    CREATE UNIQUE INDEX tenancy_tenants_user_uq
      ON tenancy_tenants (tenancy_id, user_id) WHERE user_id IS NOT NULL
    """,
    """
    CREATE UNIQUE INDEX tenancy_tenants_invite_uq
      ON tenancy_tenants (tenancy_id, lower(invite_email)) WHERE invite_email IS NOT NULL
    """,
    "CREATE UNIQUE INDEX tenancy_tenants_one_lead ON tenancy_tenants (tenancy_id) WHERE is_lead",
    "CREATE INDEX tenancy_tenants_user_idx ON tenancy_tenants (agency_id, user_id)",
]


def _rls(table: str) -> list[str]:
    return [
        f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY",
        f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY",
        f"""
        CREATE POLICY agency_isolation ON {table}
          USING (agency_id = {AGENCY}) WITH CHECK (agency_id = {AGENCY})
        """,
        f"GRANT {GRANTS[table]} ON {table} TO app_user",
    ]


def upgrade() -> None:
    for stmt in TABLES:
        op.execute(stmt)
    for table in AGENCY_TABLES:
        for stmt in _rls(table):
            op.execute(stmt)


def downgrade() -> None:
    for table in reversed(AGENCY_TABLES):
        op.execute(f"REVOKE ALL ON {table} FROM app_user")
        op.execute(f"DROP TABLE {table}")
```

- [ ] **Step 4: Write the ORM models and the registry**

`backend/app/properties/__init__.py`: empty file.

`backend/app/properties/models.py`:
```python
import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    SmallInteger,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.access.models import Base

JURISDICTIONS = ("england", "wales", "scotland", "northern_ireland")
PROPERTY_TYPES = ("flat", "house", "maisonette", "bungalow", "studio", "room", "other")
FURNISHINGS = ("furnished", "part_furnished", "unfurnished")
APPROVAL_AUTHORITIES = ("landlord", "agency")


class Property(Base):
    __tablename__ = "properties"
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("agencies.id"))
    reference: Mapped[str | None] = mapped_column(Text)
    address_line1: Mapped[str] = mapped_column(Text)
    address_line2: Mapped[str | None] = mapped_column(Text)
    town: Mapped[str] = mapped_column(Text)
    postcode: Mapped[str] = mapped_column(Text)
    jurisdiction: Mapped[str] = mapped_column(Text)
    property_type: Mapped[str] = mapped_column(Text)
    bedrooms: Mapped[int] = mapped_column(SmallInteger)
    bathrooms: Mapped[int] = mapped_column(SmallInteger)
    furnishing: Mapped[str] = mapped_column(Text)
    approval_authority: Mapped[str] = mapped_column(Text, server_default="landlord")
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PropertyLandlord(Base):
    __tablename__ = "property_landlords"
    __table_args__ = (
        ForeignKeyConstraint(
            ["agency_id", "property_id"], ["properties.agency_id", "properties.id"]
        ),
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    property_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), primary_key=True
    )
    is_primary: Mapped[bool] = mapped_column(Boolean, server_default="false")
    added_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
```

`backend/app/tenancies/__init__.py`: empty file.

`backend/app/tenancies/models.py`:
```python
import uuid
from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    SmallInteger,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.access.models import Base

TENANCY_STATUSES = ("draft", "active", "ended")
RENT_FREQUENCIES = ("monthly", "weekly")
END_REASONS = (
    "notice_given",
    "fixed_term_ended",
    "surrender",
    "eviction",
    "created_in_error",
    "other",
)


class Tenancy(Base):
    __tablename__ = "tenancies"
    __table_args__ = (
        ForeignKeyConstraint(
            ["agency_id", "property_id"], ["properties.agency_id", "properties.id"]
        ),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("agencies.id"))
    property_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    application_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    status: Mapped[str] = mapped_column(Text, server_default="draft")
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    rent_pence: Mapped[int] = mapped_column(BigInteger)
    rent_frequency: Mapped[str] = mapped_column(Text)
    notice_period_days: Mapped[int] = mapped_column(SmallInteger, server_default="30")
    ended_on: Mapped[date | None] = mapped_column(Date)
    end_reason: Mapped[str | None] = mapped_column(Text)
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    activated_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TenancyTenant(Base):
    __tablename__ = "tenancy_tenants"
    __table_args__ = (
        ForeignKeyConstraint(["agency_id", "tenancy_id"], ["tenancies.agency_id", "tenancies.id"]),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    tenancy_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    invite_full_name: Mapped[str | None] = mapped_column(Text)
    invite_email: Mapped[str | None] = mapped_column(Text)
    is_lead: Mapped[bool] = mapped_column(Boolean, server_default="false")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
```

`backend/app/models_registry.py`:
```python
"""Imports every module's ORM models so `Base.metadata` knows every table.

Add one import line per module that defines models.
"""

from app.access import models as access_models
from app.access.models import Base
from app.properties import models as properties_models
from app.tenancies import models as tenancies_models

__all__ = ["Base", "access_models", "properties_models", "tenancies_models"]
```

- [ ] **Step 5: Run the tests to verify they pass**

Run: `uv run pytest -q tests/integration/test_portfolio_schema.py tests/integration/test_models_match_schema.py tests/integration/test_migrations_roundtrip.py tests/integration/test_rls.py`
Expected: all pass (32 in the two new files).

- [ ] **Step 6: Lint, type-check, full suite**

Run: `uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest -q`
Expected: clean, all tests pass.

- [ ] **Step 7: Commit**

```bash
git add backend/migrations/versions/0005_portfolio.py backend/app/models_registry.py backend/app/properties/__init__.py backend/app/properties/models.py backend/app/tenancies/__init__.py backend/app/tenancies/models.py backend/tests/rls_helpers.py backend/tests/conftest.py backend/tests/factories.py backend/tests/integration/test_portfolio_schema.py backend/tests/integration/test_models_match_schema.py
git commit -m "feat(backend): portfolio schema - properties, landlords, tenancies, tenants with RLS

Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task B3: Migration 0006 - listings, photos, applications, people, checks; models; DB tests

**Depends on:** B2 (wave 3).

**Files:**
- Create: `backend/migrations/versions/0006_lettings.py`, `backend/app/listings/__init__.py` (empty; B6 may already have created it), `backend/app/listings/models.py`, `backend/app/applications/__init__.py`, `backend/app/applications/models.py`, `backend/tests/integration/test_lettings_schema.py`
- Modify: `backend/app/models_registry.py`, `backend/tests/factories.py`

**Interfaces:**
- Consumes: B2 tables, `check_types` (B1), `rls_helpers`, `app_engine`, B2 factories.
- Produces:
  - Tables `listings`, `listing_photos`, `applications`, `application_people`, `application_checks` (see "Names for later tasks"), RLS forced, grants: listings S/I/U, listing_photos S/I/U/D, applications S/I/U, application_people S/I/U, application_checks S/I/U.
  - FK `tenancies_application_fk` (`tenancies (agency_id, application_id)` to `applications (agency_id, id)`).
  - Policy `listings_owner_select` (app_migrator only) and function `published_listing_agency(p_slug text) RETURNS uuid`.
  - ORM classes `Listing`, `ListingPhoto`, `Application`, `ApplicationPerson`, `CheckType`, `ApplicationCheck` and constants.
  - Factories `random_slug`, `create_listing`, `create_listing_photo`, `create_application`, `add_application_person`, `create_application_check`.

- [ ] **Step 1: Write the factories and failing tests**

`backend/tests/factories.py` (apply this change):
```diff
--- a/backend/tests/factories.py
+++ b/backend/tests/factories.py
@@ -1,5 +1,6 @@
+import secrets
 import uuid
-from datetime import date
+from datetime import date, timedelta
 from uuid import UUID
 
 from sqlalchemy import text
@@ -199,3 +200,194 @@ async def add_tenancy_tenant(
                 },
             )
         ).scalar_one()
+
+
+def random_slug() -> str:
+    return secrets.token_hex(6)
+
+
+async def create_listing(
+    engine: AsyncEngine,
+    agency_id: UUID,
+    property_id: UUID,
+    *,
+    status: str = "draft",
+    slug: str | None = None,
+    headline: str = "Bright two-bed flat near the river",
+    description: str = "A bright flat with a balcony.",
+    area_label: str = "Canary Wharf",
+    rent_pence: int = 145000,
+    rent_frequency: str = "monthly",
+    available_from: date | None = None,
+    accepting_applications: bool = True,
+) -> UUID:
+    async with engine.begin() as conn:
+        await _scoped(conn, agency_id)
+        return (
+            await conn.execute(
+                text(
+                    "INSERT INTO listings (agency_id, property_id, slug, status, headline, "
+                    "description, area_label, rent_pence, rent_frequency, available_from, "
+                    "accepting_applications, published_at, closed_at) VALUES (:a, :p, :slug, :s, "
+                    ":h, :d, :area, :rent, :freq, :af, :acc, "
+                    "CASE WHEN :s IN ('published', 'closed') THEN now() END, "
+                    "CASE WHEN :s = 'closed' THEN now() END) RETURNING id"
+                ),
+                {
+                    "a": agency_id,
+                    "p": property_id,
+                    "slug": slug or random_slug(),
+                    "s": status,
+                    "h": headline,
+                    "d": description,
+                    "area": area_label,
+                    "rent": rent_pence,
+                    "freq": rent_frequency,
+                    "af": available_from or date.today(),
+                    "acc": accepting_applications,
+                },
+            )
+        ).scalar_one()
+
+
+async def create_listing_photo(
+    engine: AsyncEngine,
+    agency_id: UUID,
+    listing_id: UUID,
+    *,
+    position: int = 0,
+    status: str = "ready",
+    width: int | None = 1600,
+    height: int | None = 1067,
+) -> UUID:
+    async with engine.begin() as conn:
+        await _scoped(conn, agency_id)
+        return (
+            await conn.execute(
+                text(
+                    "INSERT INTO listing_photos (agency_id, listing_id, position, status, width, "
+                    "height) VALUES (:a, :l, :pos, :s, :w, :h) RETURNING id"
+                ),
+                {
+                    "a": agency_id,
+                    "l": listing_id,
+                    "pos": position,
+                    "s": status,
+                    "w": width if status == "ready" else None,
+                    "h": height if status == "ready" else None,
+                },
+            )
+        ).scalar_one()
+
+
+async def create_application(
+    engine: AsyncEngine,
+    agency_id: UUID,
+    listing_id: UUID,
+    lead_user_id: UUID,
+    *,
+    status: str = "submitted",
+    move_in_date: date | None = None,
+    lead_full_name: str = "Lead Applicant",
+    lead_email: str | None = None,
+    decided_by: UUID | None = None,
+    decision_reason: str | None = None,
+) -> UUID:
+    """An application with its lead person row (kind='lead')."""
+    decided = status in ("approved", "rejected")
+    async with engine.begin() as conn:
+        await _scoped(conn, agency_id)
+        application_id: UUID = (
+            await conn.execute(
+                text(
+                    "INSERT INTO applications (agency_id, listing_id, property_id, lead_user_id, "
+                    "status, move_in_date, decided_by, decided_at, decision_reason, withdrawn_at) "
+                    "SELECT :a, l.id, l.property_id, :lead, :s, :mid, :by, "
+                    "CASE WHEN :decided THEN now() END, :reason, "
+                    "CASE WHEN :s = 'withdrawn' THEN now() END "
+                    "FROM listings l WHERE l.id = :l RETURNING id"
+                ),
+                {
+                    "a": agency_id,
+                    "l": listing_id,
+                    "lead": lead_user_id,
+                    "s": status,
+                    "mid": move_in_date or date.today() + timedelta(days=30),
+                    "by": (decided_by or lead_user_id) if decided else None,
+                    "decided": decided,
+                    "reason": decision_reason
+                    or ("Did not meet criteria" if status == "rejected" else None),
+                },
+            )
+        ).scalar_one()
+        await conn.execute(
+            text(
+                "INSERT INTO application_people (agency_id, application_id, kind, user_id, "
+                "full_name, email, employment_status) "
+                "VALUES (:a, :app, 'lead', :u, :n, :e, 'employed')"
+            ),
+            {
+                "a": agency_id,
+                "app": application_id,
+                "u": lead_user_id,
+                "n": lead_full_name,
+                "e": lead_email or f"lead-{uuid.uuid4().hex[:8]}@example.test",
+            },
+        )
+        return application_id
+
+
+async def add_application_person(
+    engine: AsyncEngine,
+    agency_id: UUID,
+    application_id: UUID,
+    *,
+    kind: str,
+    full_name: str = "Joint Applicant",
+    email: str | None = None,
+    user_id: UUID | None = None,
+    employment_status: str | None = None,
+    annual_income_pence: int | None = None,
+) -> UUID:
+    async with engine.begin() as conn:
+        await _scoped(conn, agency_id)
+        return (
+            await conn.execute(
+                text(
+                    "INSERT INTO application_people (agency_id, application_id, kind, user_id, "
+                    "full_name, email, employment_status, annual_income_pence) "
+                    "VALUES (:a, :app, :k, :u, :n, :e, :emp, :inc) RETURNING id"
+                ),
+                {
+                    "a": agency_id,
+                    "app": application_id,
+                    "k": kind,
+                    "u": user_id,
+                    "n": full_name,
+                    "e": email,
+                    "emp": employment_status,
+                    "inc": annual_income_pence,
+                },
+            )
+        ).scalar_one()
+
+
+async def create_application_check(
+    engine: AsyncEngine,
+    agency_id: UUID,
+    person_id: UUID,
+    check_type_key: str,
+    *,
+    status: str = "pending",
+    checked_by: UUID | None = None,
+) -> None:
+    async with engine.begin() as conn:
+        await _scoped(conn, agency_id)
+        await conn.execute(
+            text(
+                "INSERT INTO application_checks (agency_id, application_person_id, "
+                "check_type_id, status, checked_by, checked_at) SELECT :a, :p, ct.id, :s, :by, "
+                "CASE WHEN :s <> 'pending' THEN now() END FROM check_types ct WHERE ct.key = :k"
+            ),
+            {"a": agency_id, "p": person_id, "s": status, "by": checked_by, "k": check_type_key},
+        )
```

`backend/tests/integration/test_lettings_schema.py`:
```python
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.factories import (
    add_application_person,
    create_agency,
    create_application,
    create_application_check,
    create_listing,
    create_listing_photo,
    create_property,
    create_tenancy,
    create_user,
    random_slug,
)
from tests.rls_helpers import assert_agency_isolated, assert_write_rejected, forced_rls_tables

pytestmark = pytest.mark.integration
TABLES = ["listings", "listing_photos", "applications", "application_people", "application_checks"]


async def _lettings(engine: AsyncEngine, agency: UUID) -> dict[str, UUID]:
    prop = await create_property(engine, agency)
    listing = await create_listing(engine, agency, prop, status="published")
    photo = await create_listing_photo(engine, agency, listing)
    lead = await create_user(engine)
    application = await create_application(engine, agency, listing, lead)
    async with engine.connect() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        person: UUID = (
            await conn.execute(
                text("SELECT id FROM application_people WHERE application_id = :a"),
                {"a": application},
            )
        ).scalar_one()
    await create_application_check(engine, agency, person, "right_to_rent")
    return {
        "agency": agency,
        "property": prop,
        "listing": listing,
        "photo": photo,
        "lead": lead,
        "application": application,
        "person": person,
    }


@pytest.fixture
async def two(migrator_engine: AsyncEngine) -> dict[str, dict[str, UUID]]:
    a = await _lettings(migrator_engine, await create_agency(migrator_engine))
    b = await _lettings(migrator_engine, await create_agency(migrator_engine))
    return {"a": a, "b": b}


async def test_rls_enabled_and_forced(app_engine: AsyncEngine) -> None:
    assert await forced_rls_tables(app_engine, TABLES) == set(TABLES)


@pytest.mark.parametrize("table", TABLES)
async def test_rows_visible_only_in_own_agency(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]], table: str
) -> None:
    await assert_agency_isolated(
        app_engine, table, owner=two["a"]["agency"], other=two["b"]["agency"]
    )


async def test_insert_with_other_agency_id_rejected(
    app_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    a, b = two["a"], two["b"]
    cases = [
        (
            "INSERT INTO listings (agency_id, property_id, slug, headline, description, "
            "area_label, rent_pence, rent_frequency, available_from) VALUES (:b, :p, :slug, 'h', "
            "'d', 'x', 1000, 'monthly', current_date)",
            {"b": b["agency"], "p": b["property"], "slug": random_slug()},
        ),
        (
            "INSERT INTO listing_photos (agency_id, listing_id, position) VALUES (:b, :l, 7)",
            {"b": b["agency"], "l": b["listing"]},
        ),
        (
            "INSERT INTO applications (agency_id, listing_id, property_id, lead_user_id, "
            "move_in_date) VALUES (:b, :l, :p, :u, current_date)",
            {"b": b["agency"], "l": b["listing"], "p": b["property"], "u": a["lead"]},
        ),
        (
            "INSERT INTO application_people (agency_id, application_id, kind, full_name) "
            "VALUES (:b, :app, 'occupier', 'X')",
            {"b": b["agency"], "app": b["application"]},
        ),
        (
            "INSERT INTO application_checks (agency_id, application_person_id, check_type_id) "
            "VALUES (:b, :p, 2)",
            {"b": b["agency"], "p": b["person"]},
        ),
    ]
    for sql, params in cases:
        await assert_write_rejected(app_engine, scope=a["agency"], sql=sql, params=params)


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO listings (agency_id, property_id, slug, headline, description, area_label, "
        "rent_pence, rent_frequency, available_from) VALUES (:a, :other_property, :slug, 'h', "
        "'d', 'x', 1000, 'monthly', current_date)",
        "INSERT INTO listing_photos (agency_id, listing_id, position) "
        "VALUES (:a, :other_listing, 9)",
        "INSERT INTO applications (agency_id, listing_id, property_id, lead_user_id, "
        "move_in_date) VALUES (:a, :other_listing, :other_property, :user, current_date)",
        "INSERT INTO application_people (agency_id, application_id, kind, full_name) "
        "VALUES (:a, :other_application, 'occupier', 'X')",
        "INSERT INTO application_checks (agency_id, application_person_id, check_type_id) "
        "VALUES (:a, :other_person, 3)",
    ],
)
async def test_composite_foreign_keys_block_cross_agency_links(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]], sql: str
) -> None:
    a, b = two["a"], two["b"]
    params = {
        "a": a["agency"],
        "user": a["lead"],
        "slug": random_slug(),
        "other_property": b["property"],
        "other_listing": b["listing"],
        "other_application": b["application"],
        "other_person": b["person"],
    }
    with pytest.raises(IntegrityError):
        async with migrator_engine.begin() as conn:
            await conn.execute(
                text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(a["agency"])}
            )
            await conn.execute(text(sql), {k: v for k, v in params.items() if f":{k}" in sql})


async def test_application_property_must_match_listing(migrator_engine: AsyncEngine) -> None:
    agency = await create_agency(migrator_engine)
    p1, p2 = (
        await create_property(migrator_engine, agency),
        await create_property(migrator_engine, agency),
    )
    listing = await create_listing(migrator_engine, agency, p1, status="published")
    with pytest.raises(IntegrityError):
        async with migrator_engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO applications (agency_id, listing_id, property_id, lead_user_id, "
                    "move_in_date) VALUES (:a, :l, :p, :u, current_date)"
                ),
                {"a": agency, "l": listing, "p": p2, "u": await create_user(migrator_engine)},
            )


async def test_one_open_listing_per_property(migrator_engine: AsyncEngine) -> None:
    agency = await create_agency(migrator_engine)
    prop = await create_property(migrator_engine, agency)
    await create_listing(migrator_engine, agency, prop, status="closed")
    await create_listing(migrator_engine, agency, prop, status="draft")
    with pytest.raises(IntegrityError):
        await create_listing(migrator_engine, agency, prop, status="published")


@pytest.mark.parametrize("slug", ["short", "has-dash-1234", "toolongslug12345", "abc def ghij"])
async def test_listing_slug_format(migrator_engine: AsyncEngine, slug: str) -> None:
    agency = await create_agency(migrator_engine)
    with pytest.raises(IntegrityError):
        await create_listing(
            migrator_engine, agency, await create_property(migrator_engine, agency), slug=slug
        )


@pytest.mark.parametrize(
    "overrides",
    [
        {"headline": "x" * 121},
        {"area_label": "x" * 81},
        {"description": "x" * 5001},
        {"rent_pence": 0},
    ],
)
async def test_listing_limits(migrator_engine: AsyncEngine, overrides: dict[str, object]) -> None:
    agency = await create_agency(migrator_engine)
    with pytest.raises(IntegrityError):
        await create_listing(
            migrator_engine,
            agency,
            await create_property(migrator_engine, agency),
            **overrides,  # type: ignore[arg-type]
        )


async def test_photo_positions_unique_but_swappable_in_one_transaction(
    migrator_engine: AsyncEngine,
) -> None:
    agency = await create_agency(migrator_engine)
    listing = await create_listing(
        migrator_engine, agency, await create_property(migrator_engine, agency)
    )
    p0 = await create_listing_photo(migrator_engine, agency, listing, position=0)
    p1 = await create_listing_photo(migrator_engine, agency, listing, position=1)
    with pytest.raises(IntegrityError):
        await create_listing_photo(migrator_engine, agency, listing, position=1)
    async with migrator_engine.begin() as conn:
        await conn.execute(text("UPDATE listing_photos SET position = 1 WHERE id = :i"), {"i": p0})
        await conn.execute(text("UPDATE listing_photos SET position = 0 WHERE id = :i"), {"i": p1})
    with pytest.raises(IntegrityError):
        await create_listing_photo(migrator_engine, agency, listing, status="ready", width=None)


async def test_one_open_application_per_listing_and_lead(migrator_engine: AsyncEngine) -> None:
    agency = await create_agency(migrator_engine)
    listing = await create_listing(
        migrator_engine, agency, await create_property(migrator_engine, agency), status="published"
    )
    lead = await create_user(migrator_engine)
    await create_application(migrator_engine, agency, listing, lead, status="withdrawn")
    await create_application(migrator_engine, agency, listing, lead, status="rejected")
    await create_application(migrator_engine, agency, listing, lead)
    with pytest.raises(IntegrityError):
        await create_application(migrator_engine, agency, listing, lead, status="under_review")


async def test_one_lead_person_per_application(migrator_engine: AsyncEngine) -> None:
    agency = await create_agency(migrator_engine)
    listing = await create_listing(
        migrator_engine, agency, await create_property(migrator_engine, agency), status="published"
    )
    app_id = await create_application(
        migrator_engine, agency, listing, await create_user(migrator_engine)
    )
    with pytest.raises(IntegrityError):
        await add_application_person(
            migrator_engine,
            agency,
            app_id,
            kind="lead",
            user_id=await create_user(migrator_engine),
        )
    with pytest.raises(IntegrityError):  # an occupier has no finances
        await add_application_person(
            migrator_engine, agency, app_id, kind="occupier", employment_status="employed"
        )
    await add_application_person(
        migrator_engine,
        agency,
        app_id,
        kind="joint_applicant",
        email="joint@example.test",
        employment_status="student",
    )


async def test_application_state_fields(migrator_engine: AsyncEngine) -> None:
    agency = await create_agency(migrator_engine)
    listing = await create_listing(
        migrator_engine, agency, await create_property(migrator_engine, agency), status="published"
    )
    app_id = await create_application(
        migrator_engine, agency, listing, await create_user(migrator_engine)
    )
    for stmt in (
        "UPDATE applications SET status = 'approved' WHERE id = :i",
        "UPDATE applications SET status = 'withdrawn' WHERE id = :i",
        "UPDATE applications SET status = 'rejected', decided_at = now(), "
        "decided_by = lead_user_id WHERE id = :i",
        "UPDATE applications SET children_count = 21 WHERE id = :i",
    ):
        with pytest.raises(DBAPIError):
            async with migrator_engine.begin() as conn:
                await conn.execute(text(stmt), {"i": app_id})


async def test_recorded_check_needs_checker(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    with pytest.raises(IntegrityError):
        await create_application_check(
            migrator_engine, two["a"]["agency"], two["a"]["person"], "credit", status="passed"
        )
    await create_application_check(
        migrator_engine,
        two["a"]["agency"],
        two["a"]["person"],
        "credit",
        status="passed",
        checked_by=two["a"]["lead"],
    )


async def test_tenancy_application_must_be_same_agency(
    migrator_engine: AsyncEngine, two: dict[str, dict[str, UUID]]
) -> None:
    with pytest.raises(IntegrityError):
        await create_tenancy(
            migrator_engine,
            two["a"]["agency"],
            two["a"]["property"],
            application_id=two["b"]["application"],
        )
    await create_tenancy(
        migrator_engine,
        two["a"]["agency"],
        two["a"]["property"],
        application_id=two["a"]["application"],
    )


async def test_published_listing_agency_function(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    agency = await create_agency(migrator_engine)
    prop = await create_property(migrator_engine, agency)
    published_slug, draft_slug = random_slug(), random_slug()
    await create_listing(migrator_engine, agency, prop, status="closed", slug=random_slug())
    await create_listing(migrator_engine, agency, prop, status="published", slug=published_slug)
    other = await create_property(migrator_engine, agency)
    await create_listing(migrator_engine, agency, other, status="draft", slug=draft_slug)
    async with app_engine.connect() as conn:  # no agency scope at all
        found = (
            await conn.execute(text("SELECT published_listing_agency(:s)"), {"s": published_slug})
        ).scalar_one()
        draft = (
            await conn.execute(text("SELECT published_listing_agency(:s)"), {"s": draft_slug})
        ).scalar_one()
        unknown = (
            await conn.execute(text("SELECT published_listing_agency(:s)"), {"s": "nosuchslug12"})
        ).scalar_one()
        visible = (await conn.execute(text("SELECT count(*) FROM listings"))).scalar_one()
    assert (found, draft, unknown, visible) == (agency, None, None, 0)


async def test_check_types_are_not_agency_scoped(app_engine: AsyncEngine) -> None:
    async with app_engine.connect() as conn:
        keys = (await conn.execute(text("SELECT key FROM check_types"))).scalars().all()
    assert len(keys) == 4


def test_registry_knows_lettings_tables() -> None:
    from app.models_registry import Base

    assert set(TABLES) | {"check_types"} <= set(Base.metadata.tables)
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest -q tests/integration/test_lettings_schema.py`
Expected: FAIL - `relation "listings" does not exist` from the factories, and `test_registry_knows_lettings_tables` fails because the registry lacks the new tables.

- [ ] **Step 3: Write the migration**

`backend/migrations/versions/0006_lettings.py`:
```python
"""lettings: listings, listing photos, applications, application people and checks

Revision ID: 0006
Revises: 0005
"""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

AGENCY = "nullif(current_setting('app.agency_id', true), '')::uuid"
AGENCY_TABLES = [
    "listings",
    "listing_photos",
    "applications",
    "application_people",
    "application_checks",
]
GRANTS = {
    "listings": "SELECT, INSERT, UPDATE",
    "listing_photos": "SELECT, INSERT, UPDATE, DELETE",
    "applications": "SELECT, INSERT, UPDATE",
    "application_people": "SELECT, INSERT, UPDATE",
    "application_checks": "SELECT, INSERT, UPDATE",
}

TABLES = [
    """
    CREATE TABLE listings (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL REFERENCES agencies(id),
      property_id uuid NOT NULL,
      slug text NOT NULL UNIQUE CHECK (slug ~ '^[A-Za-z0-9]{12}$'),
      status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'published', 'closed')),
      headline text NOT NULL CHECK (char_length(headline) BETWEEN 1 AND 120),
      description text NOT NULL CHECK (char_length(description) BETWEEN 1 AND 5000),
      area_label text NOT NULL CHECK (char_length(area_label) BETWEEN 1 AND 80),
      rent_pence bigint NOT NULL CHECK (rent_pence > 0),
      rent_frequency text NOT NULL CHECK (rent_frequency IN ('monthly', 'weekly')),
      available_from date NOT NULL,
      accepting_applications boolean NOT NULL DEFAULT true,
      published_at timestamptz,
      closed_at timestamptz,
      created_at timestamptz NOT NULL DEFAULT now(),
      updated_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (agency_id, id),
      UNIQUE (agency_id, id, property_id),
      FOREIGN KEY (agency_id, property_id) REFERENCES properties (agency_id, id),
      CONSTRAINT listings_published_at CHECK (status <> 'published' OR published_at IS NOT NULL),
      CONSTRAINT listings_closed_at CHECK ((status = 'closed') = (closed_at IS NOT NULL))
    )
    """,
    """
    CREATE UNIQUE INDEX listings_one_open_per_property
      ON listings (property_id) WHERE status <> 'closed'
    """,
    "CREATE INDEX listings_agency_created_idx ON listings (agency_id, created_at, id)",
    """
    CREATE TABLE listing_photos (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL,
      listing_id uuid NOT NULL,
      position smallint NOT NULL CHECK (position >= 0),
      status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'ready', 'rejected')),
      width integer CHECK (width IS NULL OR width > 0),
      height integer CHECK (height IS NULL OR height > 0),
      created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (agency_id, id),
      FOREIGN KEY (agency_id, listing_id) REFERENCES listings (agency_id, id),
      CONSTRAINT listing_photos_position_uq UNIQUE (listing_id, position)
        DEFERRABLE INITIALLY DEFERRED,
      CONSTRAINT listing_photos_ready_size
        CHECK (status <> 'ready' OR (width IS NOT NULL AND height IS NOT NULL))
    )
    """,
    """
    CREATE TABLE applications (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL REFERENCES agencies(id),
      listing_id uuid NOT NULL,
      property_id uuid NOT NULL,
      lead_user_id uuid NOT NULL REFERENCES users(id),
      status text NOT NULL DEFAULT 'submitted' CHECK (status IN
        ('submitted', 'under_review', 'approved', 'rejected', 'withdrawn')),
      move_in_date date NOT NULL,
      children_count smallint NOT NULL DEFAULT 0 CHECK (children_count BETWEEN 0 AND 20),
      has_pets boolean NOT NULL DEFAULT false,
      pets_detail text CHECK (pets_detail IS NULL OR char_length(pets_detail) <= 500),
      message text CHECK (message IS NULL OR char_length(message) <= 2000),
      decided_by uuid REFERENCES users(id),
      decided_at timestamptz,
      decision_reason text CHECK (decision_reason IS NULL OR char_length(decision_reason) <= 2000),
      withdrawn_at timestamptz,
      erased_at timestamptz,
      created_at timestamptz NOT NULL DEFAULT now(),
      updated_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (agency_id, id),
      FOREIGN KEY (agency_id, listing_id, property_id)
        REFERENCES listings (agency_id, id, property_id),
      FOREIGN KEY (agency_id, property_id) REFERENCES properties (agency_id, id),
      CONSTRAINT applications_decided_fields CHECK (
        status NOT IN ('approved', 'rejected')
        OR (decided_at IS NOT NULL AND decided_by IS NOT NULL)
      ),
      CONSTRAINT applications_reject_reason
        CHECK (status <> 'rejected' OR decision_reason IS NOT NULL),
      CONSTRAINT applications_withdrawn_at CHECK (status <> 'withdrawn' OR withdrawn_at IS NOT NULL)
    )
    """,
    """
    CREATE UNIQUE INDEX applications_one_open_per_lead
      ON applications (listing_id, lead_user_id) WHERE status IN ('submitted', 'under_review')
    """,
    "CREATE INDEX applications_agency_created_idx ON applications (agency_id, created_at, id)",
    "CREATE INDEX applications_property_idx ON applications (property_id, status)",
    "CREATE INDEX applications_lead_user_idx ON applications (lead_user_id)",
    """
    CREATE TABLE application_people (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL,
      application_id uuid NOT NULL,
      kind text NOT NULL CHECK (kind IN ('lead', 'joint_applicant', 'occupier')),
      user_id uuid REFERENCES users(id),
      full_name text NOT NULL CHECK (char_length(full_name) <= 200),
      email text CHECK (email IS NULL OR char_length(email) <= 320),
      employment_status text CHECK (employment_status IS NULL OR employment_status IN
        ('employed', 'self_employed', 'student', 'retired', 'unemployed', 'other')),
      annual_income_pence bigint CHECK (annual_income_pence IS NULL OR annual_income_pence >= 0),
      created_at timestamptz NOT NULL DEFAULT now(),
      updated_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (agency_id, id),
      FOREIGN KEY (agency_id, application_id) REFERENCES applications (agency_id, id),
      CONSTRAINT application_people_lead_has_user CHECK (kind <> 'lead' OR user_id IS NOT NULL),
      CONSTRAINT application_people_occupier_no_finances CHECK (
        kind <> 'occupier' OR (employment_status IS NULL AND annual_income_pence IS NULL)
      )
    )
    """,
    """
    CREATE UNIQUE INDEX application_people_one_lead
      ON application_people (application_id) WHERE kind = 'lead'
    """,
    "CREATE INDEX application_people_user_idx ON application_people (agency_id, user_id)",
    "CREATE INDEX application_people_application_idx ON application_people (application_id)",
    """
    CREATE TABLE application_checks (
      agency_id uuid NOT NULL,
      application_person_id uuid NOT NULL,
      check_type_id smallint NOT NULL REFERENCES check_types(id),
      status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'passed', 'failed', 'not_required')),
      checked_by uuid REFERENCES users(id),
      checked_at timestamptz,
      note text CHECK (note IS NULL OR char_length(note) <= 1000),
      follow_up_on date,
      PRIMARY KEY (application_person_id, check_type_id),
      FOREIGN KEY (agency_id, application_person_id)
        REFERENCES application_people (agency_id, id),
      CONSTRAINT application_checks_recorded CHECK (
        status = 'pending' OR (checked_by IS NOT NULL AND checked_at IS NOT NULL)
      )
    )
    """,
    """
    ALTER TABLE tenancies ADD CONSTRAINT tenancies_application_fk
      FOREIGN KEY (agency_id, application_id) REFERENCES applications (agency_id, id)
    """,
    # Lets the owner (and so the SECURITY DEFINER function below) find a listing by slug
    # before any agency scope exists. app_user never gets this policy.
    "CREATE POLICY listings_owner_select ON listings FOR SELECT TO app_migrator USING (true)",
    """
    CREATE FUNCTION published_listing_agency(p_slug text) RETURNS uuid
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $fn$
        SELECT agency_id FROM listings WHERE slug = p_slug AND status = 'published'
    $fn$
    """,
    "REVOKE ALL ON FUNCTION published_listing_agency(text) FROM PUBLIC",
    "GRANT EXECUTE ON FUNCTION published_listing_agency(text) TO app_user",
]


def _rls(table: str) -> list[str]:
    return [
        f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY",
        f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY",
        f"""
        CREATE POLICY agency_isolation ON {table}
          USING (agency_id = {AGENCY}) WITH CHECK (agency_id = {AGENCY})
        """,
        f"GRANT {GRANTS[table]} ON {table} TO app_user",
    ]


def upgrade() -> None:
    for stmt in TABLES:
        op.execute(stmt)
    for table in AGENCY_TABLES:
        for stmt in _rls(table):
            op.execute(stmt)


def downgrade() -> None:
    op.execute("DROP FUNCTION published_listing_agency(text)")
    op.execute("ALTER TABLE tenancies DROP CONSTRAINT tenancies_application_fk")
    for table in reversed(AGENCY_TABLES):
        op.execute(f"REVOKE ALL ON {table} FROM app_user")
        op.execute(f"DROP TABLE {table}")
```

- [ ] **Step 4: Write the ORM models and register them**

`backend/app/listings/__init__.py`: empty file.

`backend/app/listings/models.py`:
```python
import uuid
from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    SmallInteger,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.access.models import Base

LISTING_STATUSES = ("draft", "published", "closed")
PHOTO_STATUSES = ("pending", "ready", "rejected")
MAX_PHOTOS_PER_LISTING = 20


class Listing(Base):
    __tablename__ = "listings"
    __table_args__ = (
        ForeignKeyConstraint(
            ["agency_id", "property_id"], ["properties.agency_id", "properties.id"]
        ),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("agencies.id"))
    property_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    slug: Mapped[str] = mapped_column(Text, unique=True)
    status: Mapped[str] = mapped_column(Text, server_default="draft")
    headline: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text)
    area_label: Mapped[str] = mapped_column(Text)
    rent_pence: Mapped[int] = mapped_column(BigInteger)
    rent_frequency: Mapped[str] = mapped_column(Text)
    available_from: Mapped[date] = mapped_column(Date)
    accepting_applications: Mapped[bool] = mapped_column(Boolean, server_default="true")
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ListingPhoto(Base):
    __tablename__ = "listing_photos"
    __table_args__ = (
        ForeignKeyConstraint(["agency_id", "listing_id"], ["listings.agency_id", "listings.id"]),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    listing_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    position: Mapped[int] = mapped_column(SmallInteger)
    status: Mapped[str] = mapped_column(Text, server_default="pending")
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
```

`backend/app/applications/__init__.py`: empty file.

`backend/app/applications/models.py`:
```python
import uuid
from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    SmallInteger,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.access.models import Base

APPLICATION_STATUSES = ("submitted", "under_review", "approved", "rejected", "withdrawn")
OPEN_APPLICATION_STATUSES = ("submitted", "under_review")
PERSON_KINDS = ("lead", "joint_applicant", "occupier")
EMPLOYMENT_STATUSES = ("employed", "self_employed", "student", "retired", "unemployed", "other")
CHECK_STATUSES = ("pending", "passed", "failed", "not_required")
MAX_PEOPLE_PER_APPLICATION = 10


class Application(Base):
    __tablename__ = "applications"
    __table_args__ = (
        ForeignKeyConstraint(
            ["agency_id", "listing_id", "property_id"],
            ["listings.agency_id", "listings.id", "listings.property_id"],
        ),
        ForeignKeyConstraint(
            ["agency_id", "property_id"], ["properties.agency_id", "properties.id"]
        ),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("agencies.id"))
    listing_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    property_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    lead_user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(Text, server_default="submitted")
    move_in_date: Mapped[date] = mapped_column(Date)
    children_count: Mapped[int] = mapped_column(SmallInteger, server_default="0")
    has_pets: Mapped[bool] = mapped_column(Boolean, server_default="false")
    pets_detail: Mapped[str | None] = mapped_column(Text)
    message: Mapped[str | None] = mapped_column(Text)
    decided_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_reason: Mapped[str | None] = mapped_column(Text)
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    erased_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ApplicationPerson(Base):
    __tablename__ = "application_people"
    __table_args__ = (
        ForeignKeyConstraint(
            ["agency_id", "application_id"], ["applications.agency_id", "applications.id"]
        ),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    application_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    kind: Mapped[str] = mapped_column(Text)
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    full_name: Mapped[str] = mapped_column(Text)
    email: Mapped[str | None] = mapped_column(Text)
    employment_status: Mapped[str | None] = mapped_column(Text)
    annual_income_pence: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CheckType(Base):
    """Global reference data (seeded by migration 0004, read-only to the app)."""

    __tablename__ = "check_types"
    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    key: Mapped[str] = mapped_column(Text, unique=True)
    name: Mapped[str] = mapped_column(Text)
    applies_to: Mapped[str] = mapped_column(Text)
    required_in: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default="{}")
    position: Mapped[int] = mapped_column(SmallInteger)


class ApplicationCheck(Base):
    __tablename__ = "application_checks"
    __table_args__ = (
        ForeignKeyConstraint(
            ["agency_id", "application_person_id"],
            ["application_people.agency_id", "application_people.id"],
        ),
    )
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    application_person_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    check_type_id: Mapped[int] = mapped_column(
        SmallInteger, ForeignKey("check_types.id"), primary_key=True
    )
    status: Mapped[str] = mapped_column(Text, server_default="pending")
    checked_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    note: Mapped[str | None] = mapped_column(Text)
    follow_up_on: Mapped[date | None] = mapped_column(Date)
```

`backend/app/models_registry.py` (apply this change):
```diff
--- a/backend/app/models_registry.py
+++ b/backend/app/models_registry.py
@@ -5,7 +5,16 @@ Add one import line per module that defines models.
 
 from app.access import models as access_models
 from app.access.models import Base
+from app.applications import models as applications_models
+from app.listings import models as listings_models
 from app.properties import models as properties_models
 from app.tenancies import models as tenancies_models
 
-__all__ = ["Base", "access_models", "properties_models", "tenancies_models"]
+__all__ = [
+    "Base",
+    "access_models",
+    "applications_models",
+    "listings_models",
+    "properties_models",
+    "tenancies_models",
+]
```

- [ ] **Step 5: Run the tests to verify they pass**

Run: `uv run pytest -q tests/integration/test_lettings_schema.py tests/integration/test_models_match_schema.py tests/integration/test_migrations_roundtrip.py`
Expected: all pass (31 in `test_lettings_schema.py`).

- [ ] **Step 6: Lint, type-check, full suite**

Run: `uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest -q`
Expected: clean, all tests pass.

- [ ] **Step 7: Commit**

```bash
git add backend/migrations/versions/0006_lettings.py backend/app/listings/__init__.py backend/app/listings/models.py backend/app/applications/__init__.py backend/app/applications/models.py backend/app/models_registry.py backend/tests/factories.py backend/tests/integration/test_lettings_schema.py
git commit -m "feat(backend): lettings schema - listings, photos, applications, people, checks with RLS

Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task B4: Per-record access framework

**Depends on:** - (wave 1).

**Files:**
- Create: `backend/app/access/resources.py`, `backend/tests/unit/test_resources.py`

**Interfaces:**
- Consumes: `app.auth.deps.Ctx` (existing), `app.core.errors.NotFound`.
- Produces (exact, matching the overview contract plus `filter_visible`):

```python
class ResourceResolver(Protocol):
    def visible_ids(self, ctx: Ctx) -> Select[tuple[UUID]] | None: ...  # None = every row in the agency
    async def can_see(self, ctx: Ctx, resource_id: UUID) -> bool: ...

def register_resolver(kind: str, resolver: ResourceResolver) -> None: ...
def visible_ids(ctx: Ctx, kind: str) -> Select[tuple[UUID]] | None: ...
def filter_visible(stmt: Select[T], column: ColumnElement[UUID], ctx: Ctx, kind: str) -> Select[T]: ...
async def require_resource(ctx: Ctx, kind: str, resource_id: UUID) -> None: ...  # raises NotFound
```

- [ ] **Step 1: Write the failing tests**

`backend/tests/unit/test_resources.py`:
```python
from collections.abc import Iterator
from typing import cast
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Select, column, select, table
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncSession

from app.access import resources
from app.access.resources import (
    filter_visible,
    register_resolver,
    require_resource,
    visible_ids,
)
from app.auth.deps import AuthState, Ctx
from app.core.errors import NotFound

things = table("things", column("id"), column("owner_id"))


def _ctx(*permissions: str) -> Ctx:
    return Ctx(
        user_id=uuid4(),
        agency_id=uuid4(),
        agency_name="A",
        membership_id=uuid4(),
        role_key="x",
        permissions=frozenset(permissions),
        db=cast(AsyncSession, None),
        auth=cast(AuthState, None),
    )


class ThingResolver:
    def __init__(self) -> None:
        self.allowed: set[UUID] = set()

    def visible_ids(self, ctx: Ctx) -> Select[tuple[UUID]] | None:
        if ctx.has("things.manage"):
            return None
        return select(things.c.id).where(things.c.owner_id == ctx.user_id)

    async def can_see(self, ctx: Ctx, resource_id: UUID) -> bool:
        return ctx.has("things.manage") or resource_id in self.allowed


class OtherResolver(ThingResolver):
    pass


@pytest.fixture(autouse=True)
def empty_registry(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(resources, "_RESOLVERS", {})
    yield


def _sql(stmt: Select[tuple[object, ...]]) -> str:
    return str(stmt.compile(dialect=postgresql.dialect()))


def test_manager_sees_everything_and_query_is_unchanged() -> None:
    register_resolver("thing", ThingResolver())
    ctx = _ctx("things.manage")
    assert visible_ids(ctx, "thing") is None
    stmt = select(things.c.id)
    assert filter_visible(stmt, things.c.id, ctx, "thing") is stmt


def test_others_are_filtered_by_the_resolver_select() -> None:
    register_resolver("thing", ThingResolver())
    stmt = filter_visible(select(things.c.id), things.c.id, _ctx(), "thing")
    sql = _sql(stmt)
    assert "things.id IN (SELECT things.id" in sql and "things.owner_id =" in sql


async def test_require_resource_raises_not_found_when_hidden() -> None:
    resolver = ThingResolver()
    register_resolver("thing", resolver)
    visible, hidden = uuid4(), uuid4()
    resolver.allowed.add(visible)
    await require_resource(_ctx(), "thing", visible)
    with pytest.raises(NotFound) as exc:
        await require_resource(_ctx(), "thing", hidden)
    assert exc.value.status == 404 and exc.value.detail == "thing not found"


def test_unknown_kind_is_a_programming_error() -> None:
    with pytest.raises(LookupError):
        visible_ids(_ctx(), "nope")


def test_reregistering_same_class_replaces_but_other_class_is_refused() -> None:
    first, second = ThingResolver(), ThingResolver()
    register_resolver("thing", first)
    register_resolver("thing", second)
    assert resources._RESOLVERS["thing"] is second
    with pytest.raises(ValueError):
        register_resolver("thing", OtherResolver())
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest -q tests/unit/test_resources.py`
Expected: FAIL - `ModuleNotFoundError: No module named 'app.access.resources'`.

- [ ] **Step 3: Implement**

`Ctx` is imported only for type checking: `app.auth.deps` imports `app.access.service`, so a runtime import here would risk a cycle when services import this module.

`backend/app/access/resources.py`:
```python
"""Per-record access: which rows of a kind the caller may see.

Each module registers one resolver per resource kind at app start-up (see `create_app`).
List endpoints filter with `filter_visible` / `visible_ids`; detail endpoints call
`require_resource`. Unknown ids and other people's ids both raise `NotFound` (404).
Row-level security still applies underneath: resolvers only narrow within the agency.
"""

from typing import TYPE_CHECKING, Any, Protocol, TypeVar
from uuid import UUID

from sqlalchemy import ColumnElement, Select

from app.core.errors import NotFound

if TYPE_CHECKING:
    from app.auth.deps import Ctx

T = TypeVar("T", bound=tuple[Any, ...])


class ResourceResolver(Protocol):
    def visible_ids(self, ctx: "Ctx") -> Select[tuple[UUID]] | None:
        """A SELECT of visible ids, or None when every row in the agency is visible."""
        ...

    async def can_see(self, ctx: "Ctx", resource_id: UUID) -> bool: ...


_RESOLVERS: dict[str, ResourceResolver] = {}


def register_resolver(kind: str, resolver: ResourceResolver) -> None:
    """Register the resolver for `kind`. Re-registering the same resolver class (e.g. when
    `create_app` runs again in tests) replaces it; a different class is a programming error."""
    existing = _RESOLVERS.get(kind)
    if existing is not None and type(existing) is not type(resolver):
        raise ValueError(f"a different resolver is already registered for {kind!r}")
    _RESOLVERS[kind] = resolver


def _resolver(kind: str) -> ResourceResolver:
    try:
        return _RESOLVERS[kind]
    except KeyError:
        raise LookupError(f"no resolver registered for {kind!r}") from None


def visible_ids(ctx: "Ctx", kind: str) -> Select[tuple[UUID]] | None:
    return _resolver(kind).visible_ids(ctx)


def filter_visible(
    stmt: Select[T], column: ColumnElement[UUID], ctx: "Ctx", kind: str
) -> Select[T]:
    """Restrict a list query to the rows of `kind` the caller may see."""
    ids = visible_ids(ctx, kind)
    return stmt if ids is None else stmt.where(column.in_(ids))


async def require_resource(ctx: "Ctx", kind: str, resource_id: UUID) -> None:
    if not await _resolver(kind).can_see(ctx, resource_id):
        raise NotFound(f"{kind} not found")
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `uv run pytest -q tests/unit/test_resources.py`
Expected: 5 passed.

- [ ] **Step 5: Lint and type-check**

Run: `uv run ruff check . && uv run ruff format --check . && uv run mypy app`
Expected: clean.

- [ ] **Step 6: Commit**

```bash
git add backend/app/access/resources.py backend/tests/unit/test_resources.py
git commit -m "feat(backend): per-record access resolvers with not-found for hidden rows

Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task B5: Auth - user-only sessions, `require_user`, `return_to`, membership helpers, `disable_user`

**Depends on:** - (wave 1).

**Files:**
- Create: `backend/tests/integration/test_user_sessions.py`, `backend/tests/integration/test_membership_helpers.py`, `backend/tests/unit/test_return_to.py`
- Modify: `backend/app/auth/sessions.py`, `backend/app/auth/router.py`, `backend/app/auth/service.py`, `backend/app/auth/deps.py`, `backend/app/auth/idp.py`, `backend/app/access/repository.py`, `backend/app/access/service.py`, `backend/tests/fakes.py`, `backend/tests/integration/test_sessions.py`, `backend/tests/integration/test_auth_routes.py`, `backend/tests/integration/test_access_service.py`, `backend/tests/unit/test_idp_cognito.py`

**Interfaces:**
- Consumes: Foundation auth and access modules.
- Produces:

```python
# app/auth/deps.py
AuthState.membership_id: UUID | None          # None for a user-only session (unchanged type)
@dataclass
class UserCtx:
    user_id: UUID
    db: AsyncSession
    auth: AuthState
async def require_user(request: Request, auth: AuthState = Depends(current_auth),
                       db: AsyncSession = Depends(get_db)) -> UserCtx: ...

# app/access/service.py
async def grant_membership(db: AsyncSession, *, agency_id: UUID, user_id: UUID, role_key: str,
                           invited_by: UUID | None) -> repo.MembershipRow: ...   # active; idempotent
async def remove_role_membership(db: AsyncSession, *, agency_id: UUID, user_id: UUID,
                                 role_key: str) -> bool: ...

# app/access/repository.py
class UnverifiedNewIdentity(Exception): ...
async def grant_active_membership(session, *, agency_id, user_id, role_key, invited_by) -> UUID: ...
async def remove_role_membership(session, *, agency_id, user_id, role_key) -> UUID | None: ...

# app/auth/idp.py
class IdentityProvider(Protocol):  # existing methods plus:
    async def disable_user(self, sub: str) -> None: ...

# app/auth/sessions.py
class OAuthState(NamedTuple):
    verifier: str
    nonce: str
    binding_hash: str
    return_to: str | None = None

# app/auth/router.py
RETURN_TO_PATTERN = re.compile(r"/apply/[A-Za-z0-9]{12}")   # used with fullmatch
def safe_return_to(value: str | None) -> str | None: ...
```

Behaviour: `GET /api/v1/auth/login?return_to=/apply/<12 alphanumerics>` stores the path with the OAuth state; anything else is dropped. The callback creates a session even with no memberships (`active_membership_id = None`) and redirects to `/mfa-setup` (if required), else the stored `return_to`, else `/`. `/auth/me` and `/auth/logout` keep using `current_auth`, so they work for user-only sessions; every other existing route keeps `require(...)` and returns 403 for them.

- [ ] **Step 1: Write the failing tests**

`backend/tests/unit/test_return_to.py`:
```python
import pytest

from app.auth.router import safe_return_to


def test_apply_path_is_accepted() -> None:
    assert safe_return_to("/apply/k3J9xQ2mP0aZ") == "/apply/k3J9xQ2mP0aZ"


@pytest.mark.parametrize(
    "value",
    [
        None,
        "",
        "/",
        "/apply/short",
        "/apply/k3J9xQ2mP0aZ1",
        "/apply/k3J9xQ2mP0aZ/",
        "/apply/k3J9xQ2mP0aZ\n",
        "/apply/k3J9xQ2mP0a-",
        "//evil.example/apply/k3J9xQ2mP0aZ",
        "https://evil.example/apply/k3J9xQ2mP0aZ",
        "/apply/../properties/x",
        "/properties",
        "/apply/k3J9xQ2mP0aZ?next=https://evil.example",
        "\\\\evil.example/apply/k3J9xQ2mP0aZ",
    ],
)
def test_anything_else_is_ignored(value: str | None) -> None:
    assert safe_return_to(value) is None
```

`backend/tests/integration/test_user_sessions.py`:
```python
import uuid
from collections.abc import AsyncIterator
from urllib.parse import parse_qs, urlparse

import pytest
from asgi_lifespan import LifespanManager
from fastapi import APIRouter, Depends, FastAPI
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.auth.deps import Ctx, UserCtx, require, require_user
from tests.auth_helpers import make_session, me
from tests.factories import create_agency, create_membership, create_user
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito, FakeIssuer

pytestmark = pytest.mark.integration
APPLY_PATH = "/apply/k3J9xQ2mP0aZ"

probe = APIRouter()


@probe.get("/probe/user")
async def user_probe(u: UserCtx = Depends(require_user)) -> dict[str, str]:
    return {"user_id": str(u.user_id)}


@probe.post("/probe/user")
async def user_probe_write(u: UserCtx = Depends(require_user)) -> dict[str, str]:
    rows = (await u.db.execute(text("SELECT count(*) FROM audit_log"))).scalar_one()
    return {"user_id": str(u.user_id), "visible_audit_rows": str(rows)}


@probe.get("/probe/profile")
async def profile_probe(ctx: Ctx = Depends(require("profile.view"))) -> dict[str, str]:
    return {"membership_id": str(ctx.membership_id), "agency_id": str(ctx.agency_id)}


@pytest.fixture
async def c(app: FastAPI) -> AsyncIterator[AsyncClient]:
    app.include_router(probe)
    async with LifespanManager(app) as m:
        async with AsyncClient(
            transport=ASGITransport(app=m.app), base_url="http://test"
        ) as client:
            yield client


def _ids() -> tuple[str, str]:
    return f"sub-{uuid.uuid4()}", f"u-{uuid.uuid4().hex[:10]}@example.test"


async def _login(
    client: AsyncClient,
    cognito: FakeCognito,
    *,
    sub: str,
    email: str,
    return_to: str | None = None,
    email_verified: bool = True,
) -> Response:
    params = {"return_to": return_to} if return_to is not None else {}
    r = await client.get("/api/v1/auth/login", params=params)
    assert r.status_code == 302
    q = parse_qs(urlparse(r.headers["location"]).query)
    code = cognito.authorize(
        nonce=q["nonce"][0], sub=sub, email=email, email_verified=email_verified
    )
    return await client.get("/api/v1/auth/callback", params={"code": code, "state": q["state"][0]})


async def test_new_user_returns_to_apply_page(c: AsyncClient, cognito: FakeCognito) -> None:
    sub, email = _ids()
    r = await _login(c, cognito, sub=sub, email=email, return_to=APPLY_PATH)
    assert r.headers["location"] == f"http://test{APPLY_PATH}"
    assert (await me(c))["memberships"] == []


@pytest.mark.parametrize(
    "return_to",
    [
        "https://evil.example/apply/k3J9xQ2mP0aZ",
        "//evil.example/apply/k3J9xQ2mP0aZ",
        "/apply/k3J9xQ2mP0aZ\n",
        "/properties",
        "/apply/short",
    ],
)
async def test_unsafe_return_to_is_ignored(
    c: AsyncClient, cognito: FakeCognito, return_to: str
) -> None:
    sub, email = _ids()
    r = await _login(c, cognito, sub=sub, email=email, return_to=return_to)
    assert r.headers["location"] == "http://test/"


async def test_return_to_is_never_put_on_the_provider_url(c: AsyncClient) -> None:
    r = await c.get("/api/v1/auth/login", params={"return_to": APPLY_PATH})
    assert "apply" not in r.headers["location"]


async def test_member_also_returns_to_apply_page(
    c: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    sub, email = _ids()
    agency = await create_agency(migrator_engine)
    user = await create_user(migrator_engine, sub=sub, email=email)
    await create_membership(migrator_engine, agency, user, "tenant")
    r = await _login(c, cognito, sub=sub, email=email, return_to=APPLY_PATH)
    assert r.headers["location"] == f"http://test{APPLY_PATH}"


async def test_mfa_setup_wins_over_return_to(
    c: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    sub, email = _ids()
    agency = await create_agency(migrator_engine)
    user = await create_user(migrator_engine, sub=sub, email=email)
    await create_membership(migrator_engine, agency, user, "agency_staff")
    r = await _login(c, cognito, sub=sub, email=email, return_to=APPLY_PATH)
    assert r.headers["location"] == "http://test/mfa-setup"


async def test_unverified_new_identity_is_refused_without_a_user_row(
    c: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    sub, email = _ids()
    r = await _login(c, cognito, sub=sub, email=email, email_verified=False)
    assert r.headers["location"] == "http://test/?login_error=failed"
    assert not any(x.startswith("session=") for x in r.headers.get_list("set-cookie"))
    async with migrator_engine.connect() as conn:
        users = (
            await conn.execute(text("SELECT count(*) FROM users WHERE email = :e"), {"e": email})
        ).scalar_one()
    assert users == 0


async def test_user_only_session_cannot_reach_agency_routes(
    c: AsyncClient, cognito: FakeCognito
) -> None:
    sub, email = _ids()
    await _login(c, cognito, sub=sub, email=email)
    csrf = (await me(c))["csrf_token"]
    assert (await c.get("/api/v1/members")).status_code == 403
    assert (await c.get("/api/v1/audit")).status_code == 403
    r = await c.post(
        "/api/v1/members/invite",
        headers={"X-CSRF-Token": csrf},
        json={"email": "x@example.test", "full_name": "X", "role": "tenant"},
    )
    assert r.status_code == 403
    r = await c.post(
        "/api/v1/auth/switch-membership",
        headers={"X-CSRF-Token": csrf},
        json={"membership_id": str(uuid.uuid4())},
    )
    assert r.status_code == 403
    assert (await c.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf})).status_code == 200
    assert (await c.get("/api/v1/auth/me")).status_code == 401


async def test_require_user_accepts_user_only_and_member_sessions(
    c: AsyncClient, app: FastAPI, migrator_engine: AsyncEngine
) -> None:
    lone = await create_user(migrator_engine)
    sid, _ = await make_session(app, user_id=lone, sub="s1")
    r = await c.get("/probe/user", cookies={"session": sid})
    assert r.status_code == 200 and r.json() == {"user_id": str(lone)}

    agency = await create_agency(migrator_engine)
    member = await create_user(migrator_engine)
    membership = await create_membership(migrator_engine, agency, member, "tenant")
    sid2, _ = await make_session(app, user_id=member, sub="s2", membership_id=membership)
    assert (await c.get("/probe/user", cookies={"session": sid2})).status_code == 200


async def test_require_user_rules(
    c: AsyncClient, app: FastAPI, migrator_engine: AsyncEngine
) -> None:
    assert (await c.get("/probe/user")).status_code == 401
    user = await create_user(migrator_engine)
    sid, csrf = await make_session(app, user_id=user, sub="s3")
    no_csrf = await c.post("/probe/user", cookies={"session": sid})
    assert no_csrf.status_code == 403 and no_csrf.json()["type"] == "csrf-failed"
    ok = await c.post("/probe/user", cookies={"session": sid}, headers={"X-CSRF-Token": csrf})
    # The user scope alone shows no agency-owned rows.
    assert ok.status_code == 200 and ok.json()["visible_audit_rows"] == "0"
    mfa_sid, _ = await make_session(app, user_id=user, sub="s3", mfa_setup_only=True)
    r = await c.get("/probe/user", cookies={"session": mfa_sid})
    assert r.status_code == 403 and r.json()["type"] == "mfa-setup-required"


async def test_require_user_with_bearer(
    c: AsyncClient, issuer: FakeIssuer, migrator_engine: AsyncEngine
) -> None:
    sub = f"sub-{uuid.uuid4()}"
    user = await create_user(migrator_engine, sub=sub)
    r = await c.get("/probe/user", headers={"Authorization": f"Bearer {issuer.access_token(sub)}"})
    assert r.status_code == 200 and r.json() == {"user_id": str(user)}


async def test_require_user_bearer_for_staff_needs_totp(
    c: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    sub = f"sub-{uuid.uuid4()}"
    user = await create_user(migrator_engine, sub=sub)
    await create_membership(
        migrator_engine, await create_agency(migrator_engine), user, "agency_staff"
    )
    headers = {"Authorization": f"Bearer {issuer.access_token(sub)}"}
    r = await c.get("/probe/user", headers=headers)
    assert r.status_code == 403 and r.json()["type"] == "mfa-setup-required"
    idp.totp_subs.add(sub)
    assert (await c.get("/probe/user", headers=headers)).status_code == 200


async def _user_id(engine: AsyncEngine, sub: str) -> uuid.UUID:
    async with engine.connect() as conn:
        found: uuid.UUID = (
            await conn.execute(text("SELECT id FROM users WHERE cognito_sub = :s"), {"s": sub})
        ).scalar_one()
    return found


async def _switch(client: AsyncClient, csrf: str, membership_id: uuid.UUID) -> Response:
    return await client.post(
        "/api/v1/auth/switch-membership",
        headers={"X-CSRF-Token": csrf},
        json={"membership_id": str(membership_id)},
    )


async def test_user_only_session_can_switch_to_a_new_membership(
    c: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    # The apply flow: a user-only session gains a membership after login (the applicant
    # membership in B10), the frontend refetches /me and switches to it without signing in again.
    sub, email = _ids()
    await _login(c, cognito, sub=sub, email=email)
    before = await me(c)
    assert before["active_membership_id"] is None
    assert before["memberships"] == []
    assert (await c.get("/probe/profile")).status_code == 403  # require(...) needs a membership

    agency = await create_agency(migrator_engine)
    membership = await create_membership(
        migrator_engine, agency, await _user_id(migrator_engine, sub), "tenant"
    )
    after = await me(c)  # /me reads memberships from the database, not from the session
    assert [m["id"] for m in after["memberships"]] == [str(membership)]
    assert after["active_membership_id"] is None

    assert (await _switch(c, after["csrf_token"], membership)).status_code == 204
    switched = await me(c)
    assert switched["active_membership_id"] == str(membership)
    assert "profile.view" in switched["permissions"]
    r = await c.get("/probe/profile")  # require(...) routes now run with this membership
    assert r.status_code == 200
    assert r.json() == {"membership_id": str(membership), "agency_id": str(agency)}


async def test_user_only_session_cannot_switch_to_a_membership_it_does_not_hold(
    c: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    sub, email = _ids()
    await _login(c, cognito, sub=sub, email=email)
    agency = await create_agency(migrator_engine)
    someone_else = await create_user(migrator_engine)
    foreign = await create_membership(migrator_engine, agency, someone_else, "tenant")
    removed = await create_membership(
        migrator_engine, agency, await _user_id(migrator_engine, sub), "tenant", status="removed"
    )
    body = await me(c)
    for membership in (foreign, removed, uuid.uuid4()):
        r = await _switch(c, body["csrf_token"], membership)
        assert r.status_code == 403
    assert (await me(c))["active_membership_id"] is None
    assert (await c.get("/probe/profile")).status_code == 403
```

`backend/tests/integration/test_membership_helpers.py`:
```python
from collections.abc import AsyncIterator
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.access.service import grant_membership, remove_role_membership
from tests.factories import create_agency, create_membership, create_user

pytestmark = pytest.mark.integration


@pytest.fixture
async def session(migrated_db: dict[str, str]) -> AsyncIterator[AsyncSession]:
    engine = create_async_engine(migrated_db["app"])  # the runtime role, subject to RLS
    async with async_sessionmaker(engine)() as s:
        await s.begin()
        yield s
        await s.rollback()
    await engine.dispose()


async def _status(engine: AsyncEngine, agency: UUID, user: UUID, role: str) -> list[str]:
    async with engine.connect() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        rows = await conn.execute(
            text(
                "SELECT m.status FROM memberships m JOIN roles r ON r.id = m.role_id "
                "WHERE m.agency_id = :a AND m.user_id = :u AND r.key = :r"
            ),
            {"a": agency, "u": user, "r": role},
        )
        return list(rows.scalars())


async def test_grant_creates_active_membership_and_is_idempotent(
    session: AsyncSession, migrator_engine: AsyncEngine
) -> None:
    agency, user = await create_agency(migrator_engine), await create_user(migrator_engine)
    first = await grant_membership(
        session, agency_id=agency, user_id=user, role_key="tenant", invited_by=None
    )
    again = await grant_membership(
        session, agency_id=agency, user_id=user, role_key="tenant", invited_by=None
    )
    await session.commit()
    assert first.id == again.id
    assert (first.role_key, first.status, first.agency_id) == ("tenant", "active", agency)
    assert await _status(migrator_engine, agency, user, "tenant") == ["active"]


@pytest.mark.parametrize("existing", ["pending", "removed"])
async def test_grant_activates_pending_or_removed(
    session: AsyncSession, migrator_engine: AsyncEngine, existing: str
) -> None:
    agency, user = await create_agency(migrator_engine), await create_user(migrator_engine)
    await create_membership(migrator_engine, agency, user, "tenant", status=existing)
    m = await grant_membership(
        session, agency_id=agency, user_id=user, role_key="tenant", invited_by=None
    )
    await session.commit()
    assert m.status == "active"
    assert await _status(migrator_engine, agency, user, "tenant") == ["active"]


async def test_remove_role_membership(session: AsyncSession, migrator_engine: AsyncEngine) -> None:
    agency, user = await create_agency(migrator_engine), await create_user(migrator_engine)
    await create_membership(migrator_engine, agency, user, "tenant")
    await create_membership(migrator_engine, agency, user, "landlord")
    assert await remove_role_membership(session, agency_id=agency, user_id=user, role_key="tenant")
    assert not await remove_role_membership(
        session, agency_id=agency, user_id=user, role_key="tenant"
    )
    assert not await remove_role_membership(
        session, agency_id=agency, user_id=user, role_key="agency_staff"
    )
    await session.commit()
    assert await _status(migrator_engine, agency, user, "tenant") == ["removed"]
    assert await _status(migrator_engine, agency, user, "landlord") == ["active"]


async def test_helpers_never_touch_another_agency(
    session: AsyncSession, migrator_engine: AsyncEngine
) -> None:
    a, b = await create_agency(migrator_engine), await create_agency(migrator_engine)
    user = await create_user(migrator_engine)
    await create_membership(migrator_engine, b, user, "tenant")
    assert not await remove_role_membership(session, agency_id=a, user_id=user, role_key="tenant")
    await session.commit()
    assert await _status(migrator_engine, b, user, "tenant") == ["active"]
```

`backend/tests/unit/test_idp_cognito.py` (apply this change):
```diff
--- a/backend/tests/unit/test_idp_cognito.py
+++ b/backend/tests/unit/test_idp_cognito.py
@@ -86,3 +86,15 @@ async def test_verify_totp_sets_preference(
     with stub:
         assert await idp.verify_totp("tok", "123456") is True
         assert await idp.verify_totp("tok", "000000") is False
+
+
+async def test_disable_user_uses_sub_as_username(
+    stubbed: tuple[CognitoIdentityProvider, Stubber],
+) -> None:
+    idp, stub = stubbed
+    stub.add_response(
+        "admin_disable_user", {}, {"UserPoolId": "eu-west-2_pool", "Username": "sub-42"}
+    )
+    with stub:
+        await idp.disable_user("sub-42")
+    stub.assert_no_pending_responses()
```

`backend/tests/integration/test_sessions.py` (apply this change):
```diff
--- a/backend/tests/integration/test_sessions.py
+++ b/backend/tests/integration/test_sessions.py
@@ -88,10 +88,28 @@ async def test_delete(redis: Redis) -> None:
 async def test_oauth_state_is_single_use(redis: Redis) -> None:
     store = SessionStore(redis, idle_seconds=600, absolute_seconds=1200)
     await store.put_oauth_state("st", "verifier", "nonce", "binding")
-    assert await store.pop_oauth_state("st") == ("verifier", "nonce", hash_binding("binding"))
+    assert await store.pop_oauth_state("st") == (
+        "verifier",
+        "nonce",
+        hash_binding("binding"),
+        None,
+    )
     assert await store.pop_oauth_state("st") is None
 
 
+async def test_oauth_state_carries_return_to(redis: Redis) -> None:
+    store = SessionStore(redis, idle_seconds=3600, absolute_seconds=7200)
+    await store.put_oauth_state("st2", "v", "n", "b", return_to="/apply/abcDEF123456")
+    popped = await store.pop_oauth_state("st2")
+    assert popped is not None and popped.return_to == "/apply/abcDEF123456"
+
+
+async def test_oauth_state_written_by_older_build_still_reads(redis: Redis) -> None:
+    store = SessionStore(redis, idle_seconds=3600, absolute_seconds=7200)
+    await redis.set("oauth:old", '["v", "n", "h"]')
+    assert await store.pop_oauth_state("old") == ("v", "n", "h", None)
+
+
 async def test_get_ignores_unknown_keys_and_defaults_missing_ones(redis: Redis) -> None:
     import json
```

The Foundation test that expected "no membership, no session" now expects a user-only session:

`backend/tests/integration/test_auth_routes.py` (apply this change):
```diff
--- a/backend/tests/integration/test_auth_routes.py
+++ b/backend/tests/integration/test_auth_routes.py
@@ -114,24 +114,28 @@ async def test_idp_failure_redirects_failed_without_leaking(
     assert "secret-aws-text" not in r.text
 
 
-async def test_user_without_membership_is_refused_and_audited(
+async def test_user_without_membership_gets_user_only_session(
     client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
 ) -> None:
     sub, email = _ids()
     r = await login_as(client, cognito, sub=sub, email=email)
-    assert r.headers["location"] == "http://test/?login_error=no_access"
-    assert not any(c.startswith("session=") for c in r.headers.get_list("set-cookie"))
+    assert r.headers["location"] == "http://test/"
+    assert any(c.startswith("session=") for c in r.headers.get_list("set-cookie"))
+    body = await me(client)
+    assert body["memberships"] == [] and body["active_membership_id"] is None
+    assert body["permissions"] == []
     async with migrator_engine.connect() as conn:
-        outcome = (
+        outcome, user_only = (
             await conn.execute(
                 text(
-                    "SELECT a.outcome FROM audit_log a JOIN users u ON u.id = a.actor_user_id "
+                    "SELECT a.outcome, a.metadata->>'user_only' FROM audit_log a "
+                    "JOIN users u ON u.id = a.actor_user_id "
                     "WHERE u.cognito_sub = :s AND a.action = 'auth.login'"
                 ),
                 {"s": sub},
             )
-        ).scalar_one()
-    assert outcome == "denied"
+        ).one()
+    assert (outcome, user_only) == ("allowed", "true")
 
 
 async def test_staff_without_totp_gets_mfa_setup_session(
```

A brand-new identity must have a verified email:

`backend/tests/integration/test_access_service.py` (apply this change):
```diff
--- a/backend/tests/integration/test_access_service.py
+++ b/backend/tests/integration/test_access_service.py
@@ -52,10 +52,29 @@ async def test_complete_login_creates_unknown_user_without_memberships(
         sub=f"sub-{uuid.uuid4()}",
         email=f"new-{uuid.uuid4().hex[:8]}@example.test",
         full_name="N",
+        email_verified=True,
     )
     assert result.memberships == []
 
 
+async def test_complete_login_refuses_new_identity_with_unverified_email(
+    migrator_engine: AsyncEngine, session: AsyncSession
+) -> None:
+    email = f"unverified-{uuid.uuid4().hex[:8]}@example.test"
+    with pytest.raises(repo.UnverifiedNewIdentity):
+        await complete_login(
+            session, sub=f"sub-{uuid.uuid4()}", email=email, full_name="N", email_verified=False
+        )
+    await session.rollback()
+    async with migrator_engine.connect() as conn:
+        from sqlalchemy import text
+
+        count = (
+            await conn.execute(text("SELECT count(*) FROM users WHERE email = :e"), {"e": email})
+        ).scalar_one()
+    assert count == 0
+
+
 async def test_load_active_membership_returns_permissions(
     migrator_engine: AsyncEngine, session: AsyncSession
 ) -> None:
```

`FakeIdentityProvider` gains `disable_user` with failure injection (used by B12):

`backend/tests/fakes.py` (apply this change):
```diff
--- a/backend/tests/fakes.py
+++ b/backend/tests/fakes.py
@@ -1,6 +1,7 @@
 import uuid
 
 import jwt
+from botocore.exceptions import ClientError
 
 from app.auth.idp import CreatedUser
 
@@ -17,6 +18,8 @@ class FakeIdentityProvider:
         self.valid_code = "123456"
         # Existing-user attribute overrides: email -> (stored email, email_verified).
         self.existing_attrs: dict[str, tuple[str, bool]] = {}
+        self.disabled: list[str] = []
+        self.disable_failures = 0  # the next N disable_user calls raise ClientError
 
     async def create_user(self, email: str, full_name: str) -> CreatedUser:
         key = email.lower()
@@ -42,3 +45,12 @@ class FakeIdentityProvider:
             return False
         self.totp_subs.add(_sub(access_token))
         return True
+
+    async def disable_user(self, sub: str) -> None:
+        if self.disable_failures > 0:
+            self.disable_failures -= 1
+            raise ClientError(
+                {"Error": {"Code": "InternalErrorException", "Message": "fake"}},
+                "AdminDisableUser",
+            )
+        self.disabled.append(sub)
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest -q tests/unit/test_return_to.py tests/unit/test_idp_cognito.py tests/integration/test_user_sessions.py tests/integration/test_membership_helpers.py tests/integration/test_sessions.py tests/integration/test_auth_routes.py tests/integration/test_access_service.py`
Expected: FAIL - import errors for `safe_return_to`, `UserCtx`/`require_user`, `grant_membership`/`remove_role_membership`; `test_disable_user_uses_sub_as_username` fails with `AttributeError`; the user-only session test gets `login_error=no_access`.

- [ ] **Step 3: Store `return_to` with the OAuth state**

`backend/app/auth/sessions.py` (apply this change):
```diff
--- a/backend/app/auth/sessions.py
+++ b/backend/app/auth/sessions.py
@@ -4,6 +4,7 @@ import secrets
 import time
 from collections.abc import Callable
 from dataclasses import asdict, dataclass, field, fields
+from typing import NamedTuple
 
 from redis.asyncio import Redis
 
@@ -25,6 +26,13 @@ class SessionData:
     new_membership_ids: list[str] = field(default_factory=list)
 
 
+class OAuthState(NamedTuple):
+    verifier: str
+    nonce: str
+    binding_hash: str
+    return_to: str | None = None
+
+
 def hash_binding(binding: str) -> str:
     return hashlib.sha256(binding.encode()).hexdigest()
 
@@ -79,15 +87,24 @@ class SessionStore:
     async def delete(self, session_id: str) -> None:
         await self._redis.delete(_key(session_id))
 
-    async def put_oauth_state(self, state: str, verifier: str, nonce: str, binding: str) -> None:
-        """Store the login state; only a SHA-256 of the browser-binding value is kept."""
-        record = json.dumps([verifier, nonce, hash_binding(binding)])
+    async def put_oauth_state(
+        self,
+        state: str,
+        verifier: str,
+        nonce: str,
+        binding: str,
+        return_to: str | None = None,
+    ) -> None:
+        """Store the login state server-side; only a SHA-256 of the browser-binding value is
+        kept. `return_to` must already be validated by the caller."""
+        record = json.dumps([verifier, nonce, hash_binding(binding), return_to])
         await self._redis.set(f"oauth:{state}", record, ex=OAUTH_STATE_TTL)
 
-    async def pop_oauth_state(self, state: str) -> tuple[str, str, str] | None:
-        """Consume a login state: (verifier, nonce, binding_hash)."""
+    async def pop_oauth_state(self, state: str) -> OAuthState | None:
+        """Consume a login state (single use)."""
         raw = await self._redis.getdel(f"oauth:{state}")
         if raw is None:
             return None
-        verifier, nonce, binding_hash = json.loads(raw)
-        return verifier, nonce, binding_hash
+        values = json.loads(raw)
+        # Records written before return_to existed have three elements.
+        return OAuthState(*values[:4])
```

- [ ] **Step 4: Refuse unverified new identities; add the membership repository helpers**

`backend/app/access/repository.py` (apply this change):
```diff
--- a/backend/app/access/repository.py
+++ b/backend/app/access/repository.py
@@ -62,6 +62,10 @@ class EmailOwnedByAnotherIdentity(Exception):
     """An unverified email matches a user row that belongs to a different identity."""
 
 
+class UnverifiedNewIdentity(Exception):
+    """A brand-new identity whose email the provider has not verified: no row is created."""
+
+
 async def find_or_create_user(
     session: AsyncSession, *, sub: str, email: str, full_name: str, email_verified: bool
 ) -> UserRow:
@@ -71,7 +75,8 @@ async def find_or_create_user(
     under a different sub is the same person whose Cognito user was recreated: re-link it to
     the new sub, but only when the email is verified by the provider; an unverified claim
     could belong to anyone, so it is refused (never re-linked, never inserted).
-    Only a brand-new person gets a row with the typed name.
+    Only a brand-new person with a verified email gets a row with the typed name
+    (self sign-up verifies the email by code before the first login).
     """
     user = await get_user_by_sub(session, sub)
     if user is not None:
@@ -79,6 +84,8 @@ async def find_or_create_user(
     user = await _relink_or_refuse(session, sub=sub, email=email, email_verified=email_verified)
     if user is not None:
         return user
+    if not email_verified:
+        raise UnverifiedNewIdentity
     row = (
         await session.execute(
             text(
@@ -230,6 +237,47 @@ async def upsert_membership(
     return row
 
 
+async def grant_active_membership(
+    session: AsyncSession, *, agency_id: UUID, user_id: UUID, role_key: str, invited_by: UUID | None
+) -> UUID:
+    """Insert or reactivate a membership as active. Needs the agency scope set."""
+    membership_id: UUID = (
+        await session.execute(
+            text(
+                """
+                INSERT INTO memberships (agency_id, user_id, role_id, status, invited_by)
+                VALUES (:a, :u, (SELECT id FROM roles WHERE key = :r), 'active', :by)
+                ON CONFLICT (agency_id, user_id, role_id) DO UPDATE SET
+                  status = 'active',
+                  invited_by = COALESCE(memberships.invited_by, EXCLUDED.invited_by),
+                  updated_at = now()
+                RETURNING id
+                """
+            ),
+            {"a": agency_id, "u": user_id, "r": role_key, "by": invited_by},
+        )
+    ).scalar_one()
+    return membership_id
+
+
+async def remove_role_membership(
+    session: AsyncSession, *, agency_id: UUID, user_id: UUID, role_key: str
+) -> UUID | None:
+    """Mark the user's membership with this role as removed; returns its id if one changed."""
+    removed: UUID | None = (
+        await session.execute(
+            text(
+                "UPDATE memberships SET status = 'removed', updated_at = now() "
+                "WHERE agency_id = :a AND user_id = :u "
+                "AND role_id = (SELECT id FROM roles WHERE key = :r) AND status <> 'removed' "
+                "RETURNING id"
+            ),
+            {"a": agency_id, "u": user_id, "r": role_key},
+        )
+    ).scalar_one_or_none()
+    return removed
+
+
 async def set_membership_status(session: AsyncSession, membership_id: UUID, status: str) -> None:
     await session.execute(
         text("UPDATE memberships SET status = :s, updated_at = now() WHERE id = :id"),
```

- [ ] **Step 5: Membership service helpers**

`backend/app/access/service.py` (apply this change):
```diff
--- a/backend/app/access/service.py
+++ b/backend/app/access/service.py
@@ -222,6 +222,34 @@ async def resend_invite(ctx: "Ctx", idp: IdentityProvider, membership_id: UUID)
     )
 
 
+async def grant_membership(
+    db: AsyncSession, *, agency_id: UUID, user_id: UUID, role_key: str, invited_by: UUID | None
+) -> repo.MembershipRow:
+    """Give the user an active membership with this role in the agency (idempotent: an existing
+    pending or removed one becomes active). Sets the agency scope; the caller audits."""
+    await set_db_scope(db, agency_id=agency_id)
+    membership_id = await repo.grant_active_membership(
+        db, agency_id=agency_id, user_id=user_id, role_key=role_key, invited_by=invited_by
+    )
+    m = await repo.get_membership(db, membership_id)
+    if m is None:  # pragma: no cover - row was just written in this transaction
+        raise RuntimeError("membership not visible after grant")
+    return m
+
+
+async def remove_role_membership(
+    db: AsyncSession, *, agency_id: UUID, user_id: UUID, role_key: str
+) -> bool:
+    """Remove the user's membership with this role in the agency. True if one was removed.
+    Sets the agency scope; the caller audits. Their next request sees the access-changed
+    screen because the membership is no longer active."""
+    await set_db_scope(db, agency_id=agency_id)
+    removed = await repo.remove_role_membership(
+        db, agency_id=agency_id, user_id=user_id, role_key=role_key
+    )
+    return removed is not None
+
+
 async def remove_member(ctx: "Ctx", membership_id: UUID) -> None:
     # Serialize removals per agency so two concurrent removals cannot each see "another admin
     # remains" and together leave the agency with none. Released at commit/rollback.
```

- [ ] **Step 6: Login outcome for users without memberships**

`backend/app/auth/service.py` (apply this change):
```diff
--- a/backend/app/auth/service.py
+++ b/backend/app/auth/service.py
@@ -4,7 +4,11 @@ from uuid import UUID
 
 from sqlalchemy.ext.asyncio import AsyncSession
 
-from app.access.repository import EmailOwnedByAnotherIdentity, MembershipRow
+from app.access.repository import (
+    EmailOwnedByAnotherIdentity,
+    MembershipRow,
+    UnverifiedNewIdentity,
+)
 from app.access.service import ELEVATED_ROLES, audit, complete_login
 from app.auth.idp import IdentityProvider
 from app.core.db import set_db_scope
@@ -30,24 +34,30 @@ async def finish_login(
             full_name=str(id_claims.get("name", "")),
             email_verified=id_claims.get("email_verified") in (True, "true"),
         )
-    except EmailOwnedByAnotherIdentity:
+    except (EmailOwnedByAnotherIdentity, UnverifiedNewIdentity) as exc:
+        reason = (
+            "email_unverified_conflict"
+            if isinstance(exc, EmailOwnedByAnotherIdentity)
+            else "email_unverified_new"
+        )
         await audit(
             db,
             agency_id=None,
             actor_user_id=None,
             action="auth.login",
             outcome="denied",
-            metadata={"reason": "email_unverified_conflict"},
+            metadata={"reason": reason},
         )
         return LoginOutcome(None, None, False, refused=True)
     if not result.memberships:
+        # A user-only session: it can reach only /auth/me, /auth/logout and /apply/{slug}.
         await audit(
             db,
             agency_id=None,
             actor_user_id=result.user.id,
             action="auth.login",
-            outcome="denied",
-            metadata={"reason": "no_membership"},
+            outcome="allowed",
+            metadata={"user_only": True},
         )
         return LoginOutcome(result.user.id, None, False)
     chosen = result.memberships[0]
```

- [ ] **Step 7: Login route and callback**

`backend/app/auth/router.py` (apply this change):
```diff
--- a/backend/app/auth/router.py
+++ b/backend/app/auth/router.py
@@ -1,5 +1,6 @@
 import hmac
 import logging
+import re
 import secrets
 import time
 from urllib.parse import quote
@@ -36,6 +37,13 @@ from app.core.ratelimit import rate_limit
 log = logging.getLogger(__name__)
 router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
 OTP_ISSUER = "Property Platform"
+# The only place a login may return to: the apply page of a listing. Anything else is ignored,
+# so the login endpoint can never be used as an open redirect.
+RETURN_TO_PATTERN = re.compile(r"/apply/[A-Za-z0-9]{12}")
+
+
+def safe_return_to(value: str | None) -> str | None:
+    return value if value and RETURN_TO_PATTERN.fullmatch(value) else None
 
 
 def _settings(request: Request) -> Settings:
@@ -58,11 +66,17 @@ def _app_redirect(settings: Settings, path: str = "/") -> RedirectResponse:
     status_code=302,
     dependencies=[Depends(rate_limit("auth", "rate_limit_auth_per_minute"))],
 )
-async def login(request: Request, store: SessionStore = Depends(get_store)) -> RedirectResponse:
+async def login(
+    request: Request,
+    return_to: str | None = None,
+    store: SessionStore = Depends(get_store),
+) -> RedirectResponse:
     pkce = new_pkce()
     state, nonce = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
     binding = secrets.token_urlsafe(32)
-    await store.put_oauth_state(state, pkce.verifier, nonce, binding)
+    await store.put_oauth_state(
+        state, pkce.verifier, nonce, binding, return_to=safe_return_to(return_to)
+    )
     settings = _settings(request)
     response = RedirectResponse(_oidc(request).authorize_url(state, pkce.challenge, nonce), 302)
     # Binds the OAuth state to this browser so a victim cannot be logged in with an
@@ -127,7 +141,7 @@ async def _finish_callback(
     popped = await store.pop_oauth_state(state)
     if popped is None:
         return _app_redirect(settings, "/?login_error=expired")
-    verifier, nonce, binding_hash = popped
+    verifier, nonce, binding_hash, return_to = popped
     presented = request.cookies.get(settings.oauth_cookie_name, "")
     if not presented or not hmac.compare_digest(hash_binding(presented), binding_hash):
         log.warning("login failed", extra={"fields": {"reason": "state_not_bound"}})
@@ -151,8 +165,6 @@ async def _finish_callback(
     await db.commit()
     if outcome.refused or outcome.user_id is None:
         return _app_redirect(settings, "/?login_error=failed")
-    if outcome.membership is None:
-        return _app_redirect(settings, "/?login_error=no_access")
 
     old = request.cookies.get(settings.cookie_name)
     if old:
@@ -168,12 +180,18 @@ async def _finish_callback(
             csrf_token=secrets.token_urlsafe(32),
             created_at=now,
             last_seen=now,
-            active_membership_id=str(outcome.membership.id),
+            # None for a user-only session (no memberships yet, e.g. a new applicant).
+            active_membership_id=str(outcome.membership.id) if outcome.membership else None,
             mfa_setup_only=outcome.mfa_setup_only,
             new_membership_ids=[str(i) for i in outcome.new_membership_ids],
         )
     )
-    response = _app_redirect(settings, "/mfa-setup" if outcome.mfa_setup_only else "/")
+    if outcome.mfa_setup_only:
+        target = "/mfa-setup"
+    else:
+        # Re-checked here even though only validated values are ever stored.
+        target = safe_return_to(return_to) or "/"
+    response = _app_redirect(settings, target)
     response.set_cookie(
         settings.cookie_name,
         session_id,
```

- [ ] **Step 8: `UserCtx` and `require_user`**

The user scope is set before the elevated-membership lookup: `memberships` rows are visible to the runtime role only through `app.user_id` or `app.agency_id`.

`backend/app/auth/deps.py` (apply this change):
```diff
--- a/backend/app/auth/deps.py
+++ b/backend/app/auth/deps.py
@@ -54,6 +54,15 @@ class Ctx:
         return permission in self.permissions
 
 
+@dataclass
+class UserCtx:
+    """A signed-in user without agency scope (membership optional)."""
+
+    user_id: UUID
+    db: AsyncSession
+    auth: AuthState
+
+
 def get_store(request: Request) -> SessionStore:
     store: SessionStore = request.app.state.session_store
     return store
@@ -192,6 +201,28 @@ async def get_ctx(
     )
 
 
+async def require_user(
+    request: Request,
+    auth: AuthState = Depends(current_auth),
+    db: AsyncSession = Depends(get_db),
+) -> UserCtx:
+    """Any valid session or bearer token, with or without a membership.
+
+    Only for routes that must work for a user-only session (`/auth/me`, `/auth/logout`,
+    `/apply/{slug}`); every agency route uses `require(...)`. The DB scope carries the user
+    only, so row-level security hides all agency-owned rows until the route sets an agency.
+    """
+    if auth.mfa_setup_only:
+        raise MfaSetupRequired()
+    await set_db_scope(db, user_id=auth.user_id)
+    if auth.session is None and await _has_elevated_membership(db, auth.user_id):
+        await _require_totp_for_bearer(request, auth.access_token)
+    info = get_request_info()
+    if info is not None:
+        info.user_id = str(auth.user_id)
+    return UserCtx(user_id=auth.user_id, db=db, auth=auth)
+
+
 def require(permission: str) -> Callable[..., Awaitable[Ctx]]:
     async def dependency(ctx: Ctx = Depends(get_ctx)) -> Ctx:
         if permission not in ctx.permissions:
```

- [ ] **Step 9: `disable_user` on the identity provider**

`backend/app/auth/idp.py` (apply this change):
```diff
--- a/backend/app/auth/idp.py
+++ b/backend/app/auth/idp.py
@@ -25,6 +25,7 @@ class IdentityProvider(Protocol):
     async def totp_enabled(self, access_token: str) -> bool: ...
     async def start_totp(self, access_token: str) -> str: ...
     async def verify_totp(self, access_token: str, code: str) -> bool: ...
+    async def disable_user(self, sub: str) -> None: ...
 
 
 def _attr(attributes: list[dict[str, str]], name: str) -> str:
@@ -110,3 +111,7 @@ class CognitoIdentityProvider:
             SoftwareTokenMfaSettings={"Enabled": True, "PreferredMfa": True},
         )
         return True
+
+    async def disable_user(self, sub: str) -> None:
+        # With email as the sign-in attribute, the Cognito username is the user's sub.
+        await self._call("admin_disable_user", UserPoolId=self._pool, Username=sub)
```

- [ ] **Step 10: Run the tests to verify they pass**

Run: `uv run pytest -q tests/unit/test_return_to.py tests/unit/test_idp_cognito.py tests/integration/test_user_sessions.py tests/integration/test_membership_helpers.py tests/integration/test_sessions.py tests/integration/test_auth_routes.py tests/integration/test_access_service.py tests/integration/test_deps.py`
Expected: all pass.

- [ ] **Step 11: Lint, type-check, full suite**

Run: `uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest -q`
Expected: clean, all tests pass.

- [ ] **Step 12: Commit**

```bash
git add backend/app/auth/sessions.py backend/app/auth/router.py backend/app/auth/service.py backend/app/auth/deps.py backend/app/auth/idp.py backend/app/access/repository.py backend/app/access/service.py backend/tests/fakes.py backend/tests/unit/test_return_to.py backend/tests/unit/test_idp_cognito.py backend/tests/integration/test_user_sessions.py backend/tests/integration/test_membership_helpers.py backend/tests/integration/test_sessions.py backend/tests/integration/test_auth_routes.py backend/tests/integration/test_access_service.py
git commit -m "feat(backend): user-only sessions, require_user, safe return-to, membership helpers, disable_user

Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task B6: Media store, image processing, media keys, settings, local moto

**Depends on:** - (wave 1).

**Files:**
- Create: `backend/app/core/media.py`, `backend/app/core/images.py`, `backend/app/listings/__init__.py` (empty, if B3 has not created it), `backend/app/listings/media_keys.py`, `backend/tests/image_factory.py`, `backend/tests/unit/test_images.py`, `backend/tests/unit/test_media_keys.py`, `backend/tests/unit/test_media_s3.py`, `backend/tests/integration/test_media_wiring.py`
- Modify: `backend/pyproject.toml`, `backend/uv.lock` (generated), `backend/app/core/config.py`, `backend/app/main.py`, `backend/tests/fakes.py`, `backend/tests/conftest.py`, `backend/tests/unit/test_config.py`, `backend/.env.example`, `docker-compose.yml`

**Interfaces:**
- Consumes: `Settings`, `create_app`.
- Produces (overview contract, plus additions marked):

```python
# app/core/media.py
@dataclass(frozen=True)
class PresignedPost:
    url: str
    fields: dict[str, str]
class MediaNotFound(Exception): ...  # addition; NoSuchKey/404 and AccessDenied/403 both mean missing
class MediaStore(Protocol):
    def presign_post(self, key: str, *, max_bytes: int, content_types: tuple[str, ...],
                     expires: int = 300) -> PresignedPost: ...
    def presign_get(self, key: str, *, expires: int = 300) -> str: ...
    async def get(self, key: str) -> bytes: ...                      # raises MediaNotFound
    async def put(self, key: str, data: bytes, content_type: str) -> None: ...
    async def copy(self, src: str, dst: str) -> None: ...
    async def delete(self, key: str) -> None: ...                    # missing key is not an error
class S3MediaStore:  # MediaStore with boto3 in a worker thread; ensure_bucket() for local moto
    def __init__(self, settings: Settings, client: Any | None = None) -> None: ...
    async def ensure_bucket(self) -> None: ...  # addition; local only: create bucket + CORS for app_base_url
def s3_client_kwargs(settings: Settings) -> dict[str, Any]: ...  # addition; virtual-hosted in AWS, path-style with s3_endpoint_url
def get_media(request: Request) -> MediaStore: ...                   # 503 when media_bucket is ""
# create_app(settings=None, *, idp=None, http_transport=None, media: MediaStore | None = None)

# app/core/images.py
class InvalidImage(Exception): ...
@dataclass(frozen=True)
class ProcessedImage:
    large: bytes
    thumb: bytes
    width: int    # of large
    height: int
def process_image(data: bytes) -> ProcessedImage: ...

# app/listings/media_keys.py
SIZES = ("large", "thumb")
def upload_key(agency_id: UUID, photo_id: UUID) -> str: ...            # uploads/{agency}/{photo}
def private_key(agency_id: UUID, listing_id: UUID, photo_id: UUID, size: str) -> str: ...
def public_key(listing_slug: str, photo_id: UUID, size: str) -> str: ...  # public/{slug}/{photo}/{size}.webp
def public_url(base_url: str, listing_slug: str, photo_id: UUID, size: str) -> str: ...  # addition

# Settings (PP_ prefix)
media_bucket: str = ""
media_public_base_url: str = ""
s3_endpoint_url: str | None = None      # refused unless env == "local"
application_retention_days: int = 180   # 1..3650
apply_rate_per_hour: int = 5            # >= 1
```

- [ ] **Step 1: Add the dependencies**

Pillow 13.0.0 and moto 5.2.7 are the latest releases at planning time; `boto3-stubs` stays on the version that matches `boto3==1.35.80`.

`backend/pyproject.toml` (apply this change):
```diff
--- a/backend/pyproject.toml
+++ b/backend/pyproject.toml
@@ -15,6 +15,7 @@ dependencies = [
   "httpx==0.28.1",
   "pyjwt[crypto]==2.15.1",
   "boto3==1.35.80",
+  "pillow==13.0.0",
 ]
 
 [dependency-groups]
@@ -28,7 +29,8 @@ dev = [
   "respx==0.22.0",
   "ruff==0.8.4",
   "mypy==1.14.0",
-  "boto3-stubs[cognito-idp]==1.35.80",
+  "boto3-stubs[cognito-idp,s3]==1.35.80",
+  "moto[s3]==5.2.7",
 ]
 
 [tool.pytest.ini_options]
```

Run: `uv lock && uv sync`
Expected: lock resolves; `uv.lock` gains `pillow 13.0.0`, `moto 5.2.7`, `mypy-boto3-s3` and moto's dependencies (`responses`, `werkzeug`, `xmltodict`).

Run the audit the CI runs: `uv export --frozen --no-dev --no-hashes --format requirements-txt > requirements-audit.txt && uvx pip-audit==2.7.3 --strict -r requirements-audit.txt; rm requirements-audit.txt`
Expected: `No known vulnerabilities found`. If a vulnerability is reported, pin the newest fixed release of that package instead and record it in the commit message.

- [ ] **Step 2: Write the test image helpers, fakes, fixtures and failing tests**

`backend/tests/image_factory.py`:
```python
"""Test images built in memory with Pillow (no binary fixtures in the repository)."""

from io import BytesIO

from PIL import ExifTags, Image


def image_bytes(width: int = 800, height: int = 600, fmt: str = "JPEG", mode: str = "RGB") -> bytes:
    out = BytesIO()
    Image.new(mode, (width, height), color=(200, 120, 40) if mode == "RGB" else 1).save(
        out, format=fmt
    )
    return out.getvalue()


def jpeg_with_gps_and_orientation(width: int = 200, height: int = 100) -> bytes:
    """A JPEG whose EXIF carries a GPS position and orientation 6 (rotate 90 degrees)."""
    exif = Image.Exif()
    exif[ExifTags.Base.Orientation] = 6
    exif[ExifTags.Base.Make] = "TestCam"
    gps = exif.get_ifd(ExifTags.IFD.GPSInfo)
    gps[ExifTags.GPS.GPSLatitudeRef] = "N"
    gps[ExifTags.GPS.GPSLatitude] = (51.0, 30.0, 0.0)
    gps[ExifTags.GPS.GPSLongitudeRef] = "W"
    gps[ExifTags.GPS.GPSLongitude] = (0.0, 7.0, 0.0)
    out = BytesIO()
    Image.new("RGB", (width, height), color=(10, 200, 10)).save(out, format="JPEG", exif=exif)
    return out.getvalue()


def has_gps(data: bytes) -> bool:
    with Image.open(BytesIO(data)) as im:
        return bool(im.getexif().get_ifd(ExifTags.IFD.GPSInfo))
```

`backend/tests/fakes.py` (apply this change):
```diff
--- a/backend/tests/fakes.py
+++ b/backend/tests/fakes.py
@@ -4,6 +4,7 @@ import jwt
 from botocore.exceptions import ClientError
 
 from app.auth.idp import CreatedUser
+from app.core.media import MediaNotFound, PresignedPost
 
 
 def _sub(access_token: str) -> str:
@@ -54,3 +55,39 @@ class FakeIdentityProvider:
                 "AdminDisableUser",
             )
         self.disabled.append(sub)
+
+
+class FakeMediaStore:
+    """In-memory MediaStore: objects are (bytes, content_type) by key."""
+
+    def __init__(self) -> None:
+        self.objects: dict[str, tuple[bytes, str]] = {}
+        self.posts: list[tuple[str, int, tuple[str, ...], int]] = []
+
+    def presign_post(
+        self, key: str, *, max_bytes: int, content_types: tuple[str, ...], expires: int = 300
+    ) -> PresignedPost:
+        self.posts.append((key, max_bytes, content_types, expires))
+        return PresignedPost(url="https://media.test/upload", fields={"key": key})
+
+    def presign_get(self, key: str, *, expires: int = 300) -> str:
+        return f"https://media.test/get/{key}?expires={expires}"
+
+    async def get(self, key: str) -> bytes:
+        if key not in self.objects:
+            raise MediaNotFound(key)
+        return self.objects[key][0]
+
+    async def put(self, key: str, data: bytes, content_type: str) -> None:
+        self.objects[key] = (data, content_type)
+
+    async def copy(self, src: str, dst: str) -> None:
+        if src not in self.objects:
+            raise MediaNotFound(src)
+        self.objects[dst] = self.objects[src]
+
+    async def delete(self, key: str) -> None:
+        self.objects.pop(key, None)
+
+    def keys(self, prefix: str = "") -> set[str]:
+        return {k for k in self.objects if k.startswith(prefix)}
```

`backend/tests/conftest.py` (apply this change):
```diff
--- a/backend/tests/conftest.py
+++ b/backend/tests/conftest.py
@@ -15,7 +15,7 @@ from testcontainers.redis import RedisContainer
 
 from app.core.config import Settings
 from app.main import create_app
-from tests.fakes import FakeIdentityProvider
+from tests.fakes import FakeIdentityProvider, FakeMediaStore
 from tests.oidc_fakes import FakeCognito, FakeIssuer
 
 BACKEND = Path(__file__).resolve().parents[1]
@@ -76,6 +76,8 @@ def settings(migrated_db: dict[str, str], redis_url: str) -> Settings:
         cognito_domain="https://auth.test",
         rate_limit_auth_per_minute=10_000,
         rate_limit_invite_per_minute=10_000,
+        media_bucket="test-media",
+        media_public_base_url="https://media.test/media",
     )
 
 
@@ -95,8 +97,15 @@ def idp() -> FakeIdentityProvider:
 
 
 @pytest.fixture
-def app(settings: Settings, idp: FakeIdentityProvider, cognito: FakeCognito) -> FastAPI:
-    return create_app(settings, idp=idp, http_transport=cognito.transport())
+def media() -> FakeMediaStore:
+    return FakeMediaStore()
+
+
+@pytest.fixture
+def app(
+    settings: Settings, idp: FakeIdentityProvider, cognito: FakeCognito, media: FakeMediaStore
+) -> FastAPI:
+    return create_app(settings, idp=idp, http_transport=cognito.transport(), media=media)
 
 
 @pytest.fixture
```

`backend/tests/unit/test_images.py`:
```python
from io import BytesIO

import pytest
from PIL import Image

from app.core import images
from app.core.images import InvalidImage, process_image
from tests.image_factory import has_gps, image_bytes, jpeg_with_gps_and_orientation


def _open(data: bytes) -> Image.Image:
    im = Image.open(BytesIO(data))
    im.load()
    return im


@pytest.mark.parametrize("fmt", ["JPEG", "PNG", "WEBP"])
def test_accepted_formats_become_webp_large_and_thumb(fmt: str) -> None:
    result = process_image(image_bytes(3200, 1600, fmt))
    large, thumb = _open(result.large), _open(result.thumb)
    assert (large.format, thumb.format) == ("WEBP", "WEBP")
    assert large.size == (1600, 800) and (result.width, result.height) == (1600, 800)
    assert thumb.size == (400, 200)


def test_small_images_are_not_upscaled() -> None:
    result = process_image(image_bytes(300, 200))
    assert (result.width, result.height) == (300, 200)
    assert _open(result.thumb).size == (300, 200)


def test_exif_orientation_applied_and_all_metadata_removed() -> None:
    src = jpeg_with_gps_and_orientation(200, 100)
    assert has_gps(src)  # the fixture really carries a GPS position
    result = process_image(src)
    assert (result.width, result.height) == (100, 200)  # rotated by the orientation tag
    for out in (result.large, result.thumb):
        im = _open(out)
        assert dict(im.getexif()) == {}
        assert "exif" not in im.info and "xmp" not in im.info and "icc_profile" not in im.info
        assert b"Exif" not in out and b"TestCam" not in out


def test_transparency_is_kept() -> None:
    result = process_image(image_bytes(50, 50, "PNG", mode="RGBA"))
    assert _open(result.large).mode == "RGBA"


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"not an image at all",
        b"%PDF-1.7 pretend",
        image_bytes(10, 10, "GIF", mode="P"),
        image_bytes(10, 10, "BMP"),
        image_bytes(400, 300)[:200],  # truncated JPEG
    ],
)
def test_non_images_and_other_formats_rejected(data: bytes) -> None:
    with pytest.raises(InvalidImage):
        process_image(data)


def test_too_many_bytes_rejected_before_decoding() -> None:
    with pytest.raises(InvalidImage):
        process_image(b"\xff" * (images.MAX_UPLOAD_BYTES + 1))


def test_decompression_bomb_rejected() -> None:
    # 100 million 1-bit pixels compress to a tiny PNG but would need gigabytes to decode.
    bomb = image_bytes(10_000, 10_000, "PNG", mode="1")
    assert len(bomb) < images.MAX_UPLOAD_BYTES
    with pytest.raises(InvalidImage):
        process_image(bomb)


def test_pixel_limit_checked_explicitly(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(images, "MAX_PIXELS", 10_000)
    with pytest.raises(InvalidImage, match="megapixels"):
        process_image(image_bytes(200, 100))


def test_animated_images_rejected() -> None:
    out = BytesIO()
    frames = [Image.new("RGB", (20, 20), c) for c in ((255, 0, 0), (0, 255, 0))]
    frames[0].save(out, format="WEBP", save_all=True, append_images=frames[1:])
    with pytest.raises(InvalidImage, match="Animated"):
        process_image(out.getvalue())
```

`backend/tests/unit/test_media_keys.py`:
```python
from uuid import UUID, uuid4

import pytest

from app.listings.media_keys import (
    SIZES,
    private_key,
    public_key,
    public_url,
    upload_key,
)

A = UUID("11111111-1111-1111-1111-111111111111")
L = UUID("22222222-2222-2222-2222-222222222222")
P = UUID("33333333-3333-3333-3333-333333333333")


def test_key_layout() -> None:
    assert SIZES == ("large", "thumb")
    assert upload_key(A, P) == f"uploads/{A}/{P}"
    assert private_key(A, L, P, "large") == f"private/{A}/{L}/{P}/large.webp"
    assert public_key("k3J9xQ2mP0aZ", P, "thumb") == f"public/k3J9xQ2mP0aZ/{P}/thumb.webp"
    assert (
        public_url("https://cdn.test/media/", "k3J9xQ2mP0aZ", P, "large")
        == f"https://cdn.test/media/k3J9xQ2mP0aZ/{P}/large.webp"
    )


@pytest.mark.parametrize("bad", ["../../etc/passwd", str(uuid4()), "x"])
def test_ids_must_be_uuids_never_strings(bad: str) -> None:
    with pytest.raises(TypeError):
        upload_key(bad, P)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        private_key(A, L, bad, "large")  # type: ignore[arg-type]


@pytest.mark.parametrize("slug", ["../secret12", "short", "k3J9xQ2mP0aZ/x", "k3J9xQ2mP0a\n"])
def test_slug_must_be_twelve_alphanumerics(slug: str) -> None:
    with pytest.raises(ValueError):
        public_key(slug, P, "large")


@pytest.mark.parametrize("size", ["original", "../large", ""])
def test_size_must_be_known(size: str) -> None:
    with pytest.raises(ValueError):
        private_key(A, L, P, size)
```

`backend/tests/unit/test_media_s3.py`:
```python
import base64
import json
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import boto3
import pytest
from botocore.stub import Stubber
from moto import mock_aws

from app.core.config import Settings
from app.core.media import MediaNotFound, S3MediaStore, s3_client_kwargs

BUCKET = "unit-media"


@pytest.fixture
def store() -> Iterator[S3MediaStore]:
    with mock_aws():
        client = boto3.client("s3", region_name="eu-west-2")
        client.create_bucket(
            Bucket=BUCKET, CreateBucketConfiguration={"LocationConstraint": "eu-west-2"}
        )
        yield S3MediaStore(Settings(media_bucket=BUCKET), client=client)


def _policy(fields: dict[str, str]) -> dict[str, Any]:
    policy: dict[str, Any] = json.loads(base64.b64decode(fields["policy"]))
    return policy


async def test_put_get_copy_delete(store: S3MediaStore) -> None:
    await store.put("private/a/b.webp", b"data", "image/webp")
    assert await store.get("private/a/b.webp") == b"data"
    await store.copy("private/a/b.webp", "public/s/b.webp")
    assert await store.get("public/s/b.webp") == b"data"
    await store.delete("public/s/b.webp")
    with pytest.raises(MediaNotFound):
        await store.get("public/s/b.webp")
    await store.delete("never/existed")  # deleting a missing key is not an error


def test_presigned_post_limits_size_type_and_key(store: S3MediaStore) -> None:
    post = store.presign_post(
        "uploads/a/p",
        max_bytes=10_485_760,
        content_types=("image/jpeg", "image/png", "image/webp"),
    )
    assert post.fields["key"] == "uploads/a/p"
    conditions = _policy(post.fields)["conditions"]
    assert ["content-length-range", 1, 10_485_760] in conditions
    assert ["starts-with", "$Content-Type", "image/"] in conditions
    assert {"bucket": BUCKET} in conditions and {"key": "uploads/a/p"} in conditions


def test_single_content_type_is_matched_exactly(store: S3MediaStore) -> None:
    post = store.presign_post("uploads/a/q", max_bytes=10, content_types=("image/png",))
    assert ["eq", "$Content-Type", "image/png"] in _policy(post.fields)["conditions"]


def test_presigned_post_expires_in_five_minutes(store: S3MediaStore) -> None:
    post = store.presign_post("uploads/a/r", max_bytes=10, content_types=("image/png",))
    raw = str(_policy(post.fields)["expiration"]).split(".")[0].rstrip("Z")
    expires = datetime.fromisoformat(raw).replace(tzinfo=UTC)
    assert 240 <= (expires - datetime.now(UTC)).total_seconds() <= 301


def test_presigned_get(store: S3MediaStore) -> None:
    url = store.presign_get("private/a/b.webp")
    assert "private/a/b.webp" in url and "X-Amz-Expires=300" in url


async def test_ensure_bucket_creates_missing_bucket_once() -> None:
    with mock_aws():
        client = boto3.client("s3", region_name="eu-west-2")
        store = S3MediaStore(Settings(media_bucket="fresh-bucket"), client=client)
        await store.ensure_bucket()
        await store.ensure_bucket()
        assert [b["Name"] for b in client.list_buckets()["Buckets"]] == ["fresh-bucket"]


async def test_ensure_bucket_allows_browser_uploads_from_web_origin() -> None:
    with mock_aws():
        client = boto3.client("s3", region_name="eu-west-2")
        settings = Settings(media_bucket="cors-bucket", app_base_url="http://localhost:5173")
        await S3MediaStore(settings, client=client).ensure_bucket()
        rule = client.get_bucket_cors(Bucket="cors-bucket")["CORSRules"][0]
    assert rule["AllowedOrigins"] == ["http://localhost:5173"]
    assert set(rule["AllowedMethods"]) == {"POST", "GET"}


async def test_access_denied_means_missing() -> None:
    # The app role has no s3:ListBucket, so S3 reports a missing key as 403 AccessDenied.
    client = boto3.client(
        "s3", region_name="eu-west-2", aws_access_key_id="x", aws_secret_access_key="x"
    )
    store = S3MediaStore(Settings(media_bucket=BUCKET), client=client)
    with Stubber(client) as stub:
        stub.add_client_error("get_object", service_error_code="AccessDenied", http_status_code=403)
        with pytest.raises(MediaNotFound):
            await store.get("uploads/a/missing")
        stub.add_client_error("get_object", service_error_code="SlowDown", http_status_code=503)
        with pytest.raises(Exception) as exc:
            await store.get("uploads/a/other")
        assert not isinstance(exc.value, MediaNotFound)


def test_aws_urls_are_regional_virtual_hosted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "x")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "x")
    client = boto3.client("s3", **s3_client_kwargs(Settings(media_bucket="pp-media")))
    store = S3MediaStore(Settings(media_bucket="pp-media"), client=client)
    assert store.presign_get("private/a.webp").startswith(
        "https://pp-media.s3.eu-west-2.amazonaws.com/private/a.webp?"
    )
    post = store.presign_post("uploads/a/p", max_bytes=10, content_types=("image/png",))
    assert post.url == "https://pp-media.s3.eu-west-2.amazonaws.com/"


def test_local_endpoint_uses_path_style() -> None:
    settings = Settings(media_bucket="pp-local-media", s3_endpoint_url="http://moto:5050")
    store = S3MediaStore(settings)
    assert store.presign_get("private/a.webp").startswith(
        "http://moto:5050/pp-local-media/private/a.webp?"
    )
    post = store.presign_post("uploads/a/p", max_bytes=10, content_types=("image/png",))
    assert post.url == "http://moto:5050/pp-local-media"
```

`backend/tests/unit/test_config.py` (apply this change):
```diff
--- a/backend/tests/unit/test_config.py
+++ b/backend/tests/unit/test_config.py
@@ -35,3 +35,22 @@ def test_engine_hides_sql_parameters() -> None:
 
     engine = build_engine("postgresql+asyncpg://u:p@localhost/db", Settings())
     assert engine.sync_engine.hide_parameters is True
+
+
+def test_media_settings_defaults() -> None:
+    s = Settings(media_public_base_url="https://cdn.test/media/")
+    assert s.media_bucket == "" and s.s3_endpoint_url is None
+    assert s.media_public_base_url == "https://cdn.test/media"
+    assert s.application_retention_days == 180 and s.apply_rate_per_hour == 5
+
+
+def test_s3_endpoint_override_only_locally() -> None:
+    assert Settings(s3_endpoint_url="http://moto:5050").s3_endpoint_url == "http://moto:5050"
+    with pytest.raises(ValidationError):
+        Settings(
+            env="dev",
+            cognito_user_pool_id="p",
+            cognito_client_id="c",
+            cognito_domain="https://auth.test",
+            s3_endpoint_url="http://moto:5050",
+        )
```

`backend/tests/integration/test_media_wiring.py`:
```python
import pytest
from fastapi import Depends, FastAPI
from httpx import AsyncClient

from app.core.media import MediaStore, get_media
from tests.fakes import FakeMediaStore

pytestmark = pytest.mark.integration


async def test_app_uses_injected_media_store(
    app: FastAPI, client: AsyncClient, media: FakeMediaStore
) -> None:
    assert app.state.media is media


async def test_get_media_refuses_when_bucket_not_configured(app: FastAPI) -> None:
    from asgi_lifespan import LifespanManager
    from httpx import ASGITransport

    @app.get("/probe/media")
    async def probe(store: MediaStore = Depends(get_media)) -> dict[str, str]:
        return {"ok": "yes"}

    async with LifespanManager(app) as m:
        async with AsyncClient(transport=ASGITransport(app=m.app), base_url="http://t") as c:
            assert (await c.get("/probe/media")).status_code == 200
            app.state.settings = app.state.settings.model_copy(update={"media_bucket": ""})
            r = await c.get("/probe/media")
    assert r.status_code == 503 and r.json()["type"] == "service-unavailable"
```

- [ ] **Step 3: Run the tests to verify they fail**

Run: `uv run pytest -q tests/unit/test_images.py tests/unit/test_media_keys.py tests/unit/test_media_s3.py tests/unit/test_config.py tests/integration/test_media_wiring.py`
Expected: FAIL - `ModuleNotFoundError: No module named 'app.core.media'` (also `app.core.images`, `app.listings.media_keys`); config tests fail on unknown settings.

- [ ] **Step 4: Settings**

`backend/app/core/config.py` (apply this change):
```diff
--- a/backend/app/core/config.py
+++ b/backend/app/core/config.py
@@ -38,6 +38,13 @@ class Settings(BaseSettings):
     # Number of trusted proxies appending to X-Forwarded-For (CloudFront + ALB = 2).
     trusted_proxy_hops: int = Field(0, ge=0)
 
+    # Listing photos (S3). The endpoint override exists only for local moto and tests.
+    media_bucket: str = ""
+    media_public_base_url: str = ""  # e.g. https://dev.example.co.uk/media (no trailing /)
+    s3_endpoint_url: str | None = None
+    application_retention_days: int = Field(180, ge=1, le=3650)
+    apply_rate_per_hour: int = Field(5, ge=1)
+
     db_pool_size: int = Field(5, ge=1, le=50)
     db_max_overflow: int = Field(5, ge=0, le=50)
     log_level: str = "INFO"
@@ -71,6 +78,13 @@ class Settings(BaseSettings):
                 raise ValueError(f"missing settings for env={self.env}: {', '.join(missing)}")
         return self
 
+    @model_validator(mode="after")
+    def _no_s3_endpoint_override_outside_local(self) -> Self:
+        if self.env != "local" and self.s3_endpoint_url:
+            raise ValueError("s3_endpoint_url is only allowed when env=local")
+        self.media_public_base_url = self.media_public_base_url.rstrip("/")
+        return self
+
     @property
     def cookie_name(self) -> str:
         return "__Host-session" if self.cookie_secure else "session"
```

- [ ] **Step 5: Media store**

`backend/app/core/media.py`:
```python
"""Object storage for listing photos (S3; moto locally and in tests).

Keys are built only by `app.listings.media_keys` from server-generated ids.
boto3 is synchronous, so every call runs in a worker thread.
"""

import asyncio
import os
from dataclasses import dataclass
from typing import Any, Protocol

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError
from fastapi import Request

from app.core.config import Settings
from app.core.errors import ServiceUnavailable


@dataclass(frozen=True)
class PresignedPost:
    url: str
    fields: dict[str, str]


class MediaNotFound(Exception):
    """The object does not exist (e.g. the browser never finished the upload).

    The app role has no s3:ListBucket, so S3 answers a missing key with 403 AccessDenied
    instead of 404 NoSuchKey; both mean "not there" to callers."""


_MISSING_CODES = frozenset({"NoSuchKey", "404", "AccessDenied", "403"})


class MediaStore(Protocol):
    def presign_post(
        self, key: str, *, max_bytes: int, content_types: tuple[str, ...], expires: int = 300
    ) -> PresignedPost: ...
    def presign_get(self, key: str, *, expires: int = 300) -> str: ...
    async def get(self, key: str) -> bytes: ...
    async def put(self, key: str, data: bytes, content_type: str) -> None: ...
    async def copy(self, src: str, dst: str) -> None: ...
    async def delete(self, key: str) -> None: ...


def _content_type_condition(content_types: tuple[str, ...]) -> list[str]:
    """S3 POST policies cannot express "one of": a single type is matched exactly, several
    types by their common prefix (e.g. "image/"). The real format is verified on processing."""
    if not content_types:
        raise ValueError("at least one content type is required")
    if len(content_types) == 1:
        return ["eq", "$Content-Type", content_types[0]]
    prefix = os.path.commonprefix(list(content_types))
    if not prefix:
        raise ValueError("content types share no common prefix")
    return ["starts-with", "$Content-Type", prefix]


def s3_client_kwargs(settings: Settings) -> dict[str, Any]:
    """In AWS: regional virtual-hosted URLs (https://<bucket>.s3.<region>.amazonaws.com), which
    the web CSP allows. With a local moto endpoint: path-style URLs (http://moto:5050/<bucket>)."""
    kwargs: dict[str, Any] = {"region_name": settings.cognito_region}
    if settings.s3_endpoint_url:
        # Local moto only (settings refuse an endpoint override outside env=local).
        kwargs.update(
            endpoint_url=settings.s3_endpoint_url,
            aws_access_key_id="local",
            aws_secret_access_key="local",  # noqa: S106 - moto accepts any credentials
            config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
        )
    else:
        kwargs["config"] = Config(signature_version="s3v4", s3={"addressing_style": "virtual"})
    return kwargs


class S3MediaStore:
    def __init__(self, settings: Settings, client: Any | None = None) -> None:
        self._bucket = settings.media_bucket
        self._cors_origin = settings.app_base_url
        if client is None:
            client = boto3.client("s3", **s3_client_kwargs(settings))
        self._client: Any = client

    def presign_post(
        self, key: str, *, max_bytes: int, content_types: tuple[str, ...], expires: int = 300
    ) -> PresignedPost:
        result = self._client.generate_presigned_post(
            Bucket=self._bucket,
            Key=key,
            Fields=None,
            Conditions=[
                ["content-length-range", 1, max_bytes],
                _content_type_condition(content_types),
            ],
            ExpiresIn=expires,
        )
        return PresignedPost(url=str(result["url"]), fields=dict(result["fields"]))

    def presign_get(self, key: str, *, expires: int = 300) -> str:
        return str(
            self._client.generate_presigned_url(
                "get_object", Params={"Bucket": self._bucket, "Key": key}, ExpiresIn=expires
            )
        )

    async def get(self, key: str) -> bytes:
        def _read() -> bytes:
            try:
                obj = self._client.get_object(Bucket=self._bucket, Key=key)
            except ClientError as exc:
                if exc.response.get("Error", {}).get("Code") in _MISSING_CODES:
                    raise MediaNotFound(key) from exc
                raise
            data: bytes = obj["Body"].read()
            return data

        return await asyncio.to_thread(_read)

    async def put(self, key: str, data: bytes, content_type: str) -> None:
        await asyncio.to_thread(
            self._client.put_object,
            Bucket=self._bucket,
            Key=key,
            Body=data,
            ContentType=content_type,
        )

    async def copy(self, src: str, dst: str) -> None:
        await asyncio.to_thread(
            self._client.copy_object,
            Bucket=self._bucket,
            Key=dst,
            CopySource={"Bucket": self._bucket, "Key": src},
        )

    async def delete(self, key: str) -> None:
        await asyncio.to_thread(self._client.delete_object, Bucket=self._bucket, Key=key)

    async def ensure_bucket(self) -> None:
        """Local development only: create the bucket in moto if it is missing and allow browser
        uploads and reads from the web origin (CORS)."""

        def _create() -> None:
            try:
                self._client.head_bucket(Bucket=self._bucket)
            except ClientError:
                self._client.create_bucket(
                    Bucket=self._bucket,
                    CreateBucketConfiguration={"LocationConstraint": self._client.meta.region_name},
                )
            self._client.put_bucket_cors(
                Bucket=self._bucket,
                CORSConfiguration={
                    "CORSRules": [
                        {
                            "AllowedOrigins": [self._cors_origin],
                            "AllowedMethods": ["POST", "GET"],
                            "AllowedHeaders": ["*"],
                            "MaxAgeSeconds": 3000,
                        }
                    ]
                },
            )

        await asyncio.to_thread(_create)


def get_media(request: Request) -> MediaStore:
    """FastAPI dependency: the media store created at start-up (`create_app(..., media=...)`)."""
    if not request.app.state.settings.media_bucket:
        raise ServiceUnavailable("photo storage is not configured")
    media: MediaStore = request.app.state.media
    return media
```

- [ ] **Step 6: Image processing**

Pixels are copied into a fresh image before encoding, so no EXIF (including GPS), XMP or ICC data can reach the output; `ImageOps.exif_transpose` applies the orientation first. `Image.MAX_IMAGE_PIXELS` makes Pillow refuse decompression bombs; the explicit check covers sizes between the warning and error thresholds.

`backend/app/core/images.py`:
```python
"""Listing photo processing: verify, orient, strip metadata, resize to WebP."""

import warnings
from dataclasses import dataclass
from io import BytesIO

from PIL import Image, ImageOps, UnidentifiedImageError

MAX_UPLOAD_BYTES = 10 * 1024 * 1024  # 10485760, the presigned POST limit
MAX_PIXELS = 40_000_000
ALLOWED_FORMATS = ("JPEG", "PNG", "WEBP")
ALLOWED_CONTENT_TYPES = ("image/jpeg", "image/png", "image/webp")
LARGE_EDGE = 1600
THUMB_EDGE = 400
WEBP_QUALITY = 82

# Pillow refuses to decode anything far beyond this (decompression bombs).
Image.MAX_IMAGE_PIXELS = MAX_PIXELS


class InvalidImage(Exception):
    """Not a JPEG, PNG or WebP we accept. The message is safe to show to staff."""


@dataclass(frozen=True)
class ProcessedImage:
    large: bytes
    thumb: bytes
    width: int  # of large
    height: int


def _decode(data: bytes) -> Image.Image:
    if not data or len(data) > MAX_UPLOAD_BYTES:
        raise InvalidImage("The photo must be between 1 byte and 10 MB")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(data), formats=list(ALLOWED_FORMATS)) as im:
                if im.format not in ALLOWED_FORMATS:
                    raise InvalidImage("The photo must be a JPEG, PNG or WebP image")
                if im.width * im.height > MAX_PIXELS:
                    raise InvalidImage("The photo is too large (more than 40 megapixels)")
                if getattr(im, "n_frames", 1) > 1:
                    raise InvalidImage("Animated images are not supported")
                im.load()
                # Applies the EXIF orientation and returns a new image.
                oriented = ImageOps.exif_transpose(im)
    except InvalidImage:
        raise
    except (
        UnidentifiedImageError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
        OSError,
        SyntaxError,
        ValueError,
    ) as exc:
        raise InvalidImage("The photo must be a JPEG, PNG or WebP image") from exc
    return oriented


def _clean(im: Image.Image) -> Image.Image:
    """Copy only the pixels into a fresh image: no EXIF, GPS, XMP or ICC data survives."""
    mode = "RGBA" if im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info else "RGB"
    converted = im.convert(mode)
    clean = Image.new(mode, converted.size)
    clean.paste(converted)
    return clean


def _webp(im: Image.Image, edge: int) -> tuple[bytes, int, int]:
    resized = im.copy()
    resized.thumbnail((edge, edge), Image.Resampling.LANCZOS)  # never upscales
    resized.info.clear()
    out = BytesIO()
    resized.save(out, format="WEBP", quality=WEBP_QUALITY, method=4, exif=b"")
    return out.getvalue(), resized.width, resized.height


def process_image(data: bytes) -> ProcessedImage:
    clean = _clean(_decode(data))
    large, width, height = _webp(clean, LARGE_EDGE)
    thumb, _, _ = _webp(clean, THUMB_EDGE)
    return ProcessedImage(large=large, thumb=thumb, width=width, height=height)
```

- [ ] **Step 7: Media keys**

`backend/app/listings/__init__.py`: empty file (create it only if B3 has not already).

`backend/app/listings/media_keys.py`:
```python
"""The only place S3 object keys are built. Inputs are server-generated ids, never client text."""

import re
from uuid import UUID

SIZES = ("large", "thumb")
_SLUG = re.compile(r"[A-Za-z0-9]{12}")


def _id(value: UUID) -> str:
    if not isinstance(value, UUID):
        raise TypeError("media keys are built from UUIDs only")
    return str(value)


def _size(size: str) -> str:
    if size not in SIZES:
        raise ValueError(f"unknown size {size!r}")
    return size


def _slug(slug: str) -> str:
    if not _SLUG.fullmatch(slug):
        raise ValueError("invalid listing slug")
    return slug


def upload_key(agency_id: UUID, photo_id: UUID) -> str:
    return f"uploads/{_id(agency_id)}/{_id(photo_id)}"


def private_key(agency_id: UUID, listing_id: UUID, photo_id: UUID, size: str) -> str:
    return f"private/{_id(agency_id)}/{_id(listing_id)}/{_id(photo_id)}/{_size(size)}.webp"


def public_key(listing_slug: str, photo_id: UUID, size: str) -> str:
    return f"public/{_slug(listing_slug)}/{_id(photo_id)}/{_size(size)}.webp"


def public_url(base_url: str, listing_slug: str, photo_id: UUID, size: str) -> str:
    """Browser URL of a published photo: `{PP_MEDIA_PUBLIC_BASE_URL}/{slug}/{photo}/{size}.webp`
    (the CDN maps that path to the `public/` prefix of the bucket)."""
    return f"{base_url.rstrip('/')}/{_slug(listing_slug)}/{_id(photo_id)}/{_size(size)}.webp"
```

- [ ] **Step 8: Wire the store into the app**

`backend/app/main.py` (apply this change):
```diff
--- a/backend/app/main.py
+++ b/backend/app/main.py
@@ -16,6 +16,7 @@ from app.core.db import build_engine, build_sessionmaker
 from app.core.errors import register_error_handlers
 from app.core.health import health_router
 from app.core.logging import configure_logging
+from app.core.media import MediaStore, S3MediaStore
 from app.core.middleware import RequestContextMiddleware
 from app.core.redis import build_redis
 
@@ -38,6 +39,7 @@ def create_app(
     *,
     idp: IdentityProvider | None = None,
     http_transport: httpx.AsyncBaseTransport | None = None,
+    media: MediaStore | None = None,
 ) -> FastAPI:
     settings = settings or get_settings()
     configure_logging(settings.log_level)
@@ -53,6 +55,13 @@ def create_app(
             app.state.redis, settings.session_idle_seconds, settings.session_absolute_seconds
         )
         app.state.idp = idp or CognitoIdentityProvider(settings)
+        if media is not None:
+            app.state.media = media
+        else:
+            store = S3MediaStore(settings)
+            if settings.env == "local" and settings.s3_endpoint_url and settings.media_bucket:
+                await store.ensure_bucket()
+            app.state.media = store
         try:
             yield
         finally:
```

- [ ] **Step 9: Local S3 (moto) for docker compose**

`docker-compose.yml` (apply this change):
```diff
--- a/docker-compose.yml
+++ b/docker-compose.yml
@@ -13,6 +13,12 @@ services:
   redis:
     image: redis:7-alpine
     ports: ["6379:6379"]
+  moto:
+    # Local stand-in for the S3 media bucket. Port 5050 because macOS uses 5000 for AirPlay.
+    image: motoserver/moto:5.2.7
+    environment:
+      MOTO_PORT: "5050"
+    ports: ["5050:5050"]
   migrate:
     build: ./backend
     command: ["sh", "-c", "alembic upgrade head && python -m app.cli set-app-user-password"]
@@ -33,7 +39,11 @@ services:
     environment:
       PP_DATABASE_URL: postgresql+asyncpg://app_user:app_user_local_password@postgres:5432/pp
       PP_REDIS_URL: redis://redis:6379/0
+      PP_S3_ENDPOINT_URL: http://moto:5050
+      PP_MEDIA_BUCKET: pp-local-media
+      PP_MEDIA_PUBLIC_BASE_URL: http://moto:5050/pp-local-media/public
     ports: ["8000:8000"]
     depends_on:
       migrate: { condition: service_completed_successfully }
       redis: { condition: service_started }
+      moto: { condition: service_started }
```

`backend/.env.example` (apply this change):
```diff
--- a/backend/.env.example
+++ b/backend/.env.example
@@ -12,3 +12,10 @@ PP_COGNITO_REGION=eu-west-2
 PP_COGNITO_USER_POOL_ID=
 PP_COGNITO_CLIENT_ID=
 PP_COGNITO_DOMAIN=
+# Listing photos. Locally the API talks to the moto container (docker-compose sets these for
+# the api service); add "127.0.0.1 moto" to /etc/hosts so the browser can reach upload URLs.
+PP_S3_ENDPOINT_URL=http://localhost:5050
+PP_MEDIA_BUCKET=pp-local-media
+PP_MEDIA_PUBLIC_BASE_URL=http://localhost:5050/pp-local-media/public
+PP_APPLICATION_RETENTION_DAYS=180
+PP_APPLY_RATE_PER_HOUR=5
```

Verify the moto image and port once (from the repository root): `docker compose up -d moto && curl -s -o /dev/null -w "%{http_code}\n" http://localhost:5050/moto-api/ && docker compose stop moto`
Expected: `200`.

- [ ] **Step 10: Run the tests to verify they pass**

Run: `uv run pytest -q tests/unit/test_images.py tests/unit/test_media_keys.py tests/unit/test_media_s3.py tests/unit/test_config.py tests/integration/test_media_wiring.py`
Expected: 46 passed (moto and botocore may print `datetime.utcnow()` deprecation warnings; they are not failures).

- [ ] **Step 11: Lint, type-check, full suite**

Run: `uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest -q`
Expected: clean, all tests pass.

- [ ] **Step 12: Commit**

```bash
git add backend/pyproject.toml backend/uv.lock backend/app/core/config.py backend/app/core/media.py backend/app/core/images.py backend/app/listings/__init__.py backend/app/listings/media_keys.py backend/app/main.py backend/tests/fakes.py backend/tests/conftest.py backend/tests/image_factory.py backend/tests/unit/test_images.py backend/tests/unit/test_media_keys.py backend/tests/unit/test_media_s3.py backend/tests/unit/test_config.py backend/tests/integration/test_media_wiring.py backend/.env.example docker-compose.yml
git commit -m "feat(backend): photo storage on S3, safe image processing, media keys, local moto

Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task B7: Properties module - CRUD, search, archive, landlords, approval authority, `property` resolver

**Depends on:** B2, B4, B5 (wave 3).

**Files:**
- Create: `backend/app/core/display.py`, `backend/app/properties/schemas.py`, `backend/app/properties/repository.py`, `backend/app/properties/resolver.py`, `backend/app/properties/service.py`, `backend/app/properties/router.py`, `backend/tests/integration/test_properties_api.py`, `backend/tests/integration/test_property_landlords_api.py`
- Modify: `backend/app/main.py`, `backend/pyproject.toml` (coverage setting), `backend/tests/auth_helpers.py`, `backend/tests/factories.py`

**Interfaces:**
- Consumes: `Property`, `PropertyLandlord`, `Tenancy`, `TenancyTenant` (B2); `register_resolver`, `require_resource`, `visible_ids` (B4); `invite_member`, `audit`, `require`, `Ctx` (Foundation); `Page`, cursor helpers.
- Produces:
  - Routes (all `/api/v1/properties`, Foundation conventions):

| Method | Path | Permission | Response |
|---|---|---|---|
| GET | `` (list) `?q=&occupancy=&archived=&limit=&cursor=` | `properties.view` + resolver | `Page[PropertyListItem]` |
| POST | `` | `properties.manage` (+ invite rate limit) | 201 `PropertyOut` |
| GET | `/{property_id}` | `properties.view` + resolver | `PropertyOut` |
| PATCH | `/{property_id}` | `properties.manage` | `PropertyOut` |
| POST | `/{property_id}/archive` | `properties.manage` | `PropertyOut` |
| PUT | `/{property_id}/approval-authority` | `properties.set_approval` + landlord of the property | `PropertyOut` |
| POST | `/{property_id}/landlords` | `properties.manage` (+ invite rate limit) | 201 `PropertyOut` |
| DELETE | `/{property_id}/landlords/{user_id}` | `properties.manage` | 204 |
| PUT | `/{property_id}/landlords/{user_id}/primary` | `properties.manage` | `PropertyOut` |

  - Schemas exactly as the overview table (`PropertyIn`, `PropertyUpdate`, `PropertyListItem`, `PropertyOut`, `TenancySummary`, `LandlordOut`, `LandlordAddIn`, `ApprovalAuthorityIn`), with the nested invite model named `LandlordInviteIn` (`email`, `full_name`).
  - `app.properties.service.get_property_for_update(ctx: Ctx, property_id: UUID) -> PropertyRow` and `occupancy_expr() -> ColumnElement[str]` (overview contract), plus the service, repository and display names in "Names for later tasks".
  - Resolver `"property"` registered in `create_app`.
  - Audit actions `property.create`, `property.update`, `property.archive`, `property.approval_authority`, `property.landlord_add`, `property.landlord_remove`, `property.landlord_primary`.
  - Test helpers `bearer_for_role`, `audit_rows`, `set_user_erased`.

Rules implemented here: postcode normalised; an existing landlord must hold an active or pending `landlord` membership in the agency (otherwise 400, the same answer for unknown ids and other agencies' users); an invited landlord goes through the Foundation invite (existing-identity email rule included) before any other write; archive refused while a draft or active tenancy exists (409); archived properties refuse edits, landlord changes and approval changes (409); the last landlord cannot be removed (409) and removing the primary promotes the earliest remaining landlord; only a landlord of the property may change the approval authority (others with the permission get 404); unknown and other people's property ids are 404.

- [ ] **Step 1: Add the test helpers**

`backend/tests/auth_helpers.py` (apply this change):
```diff
--- a/backend/tests/auth_helpers.py
+++ b/backend/tests/auth_helpers.py
@@ -7,12 +7,13 @@ from uuid import UUID
 
 from fastapi import FastAPI
 from httpx import AsyncClient, Response
+from sqlalchemy import text
 from sqlalchemy.ext.asyncio import AsyncEngine
 
 from app.auth.sessions import SessionData, SessionStore
 from tests.factories import create_agency, create_membership, create_user
 from tests.fakes import FakeIdentityProvider
-from tests.oidc_fakes import FakeCognito
+from tests.oidc_fakes import FakeCognito, FakeIssuer
 
 
 async def make_session(
@@ -88,3 +89,55 @@ async def login_with_role(
         "email": email,
         "csrf": csrf,
     }
+
+
+async def bearer_for_role(
+    issuer: FakeIssuer,
+    idp: FakeIdentityProvider,
+    engine: AsyncEngine,
+    role: str,
+    agency_id: UUID | None = None,
+    user_id: UUID | None = None,
+) -> dict[str, Any]:
+    """A bearer-token caller with an active membership (TOTP on for staff roles).
+
+    Pass `user_id` to give an existing user (e.g. a property's landlord) a token; that user
+    must have been created with a known sub, so a new user is created when it is omitted."""
+    sub = f"sub-{uuid.uuid4()}"
+    agency = agency_id or await create_agency(engine)
+    membership: UUID | None = None
+    if user_id is None:
+        user = await create_user(engine, sub=sub)
+    else:
+        user = user_id
+        async with engine.begin() as conn:
+            await conn.execute(
+                text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)}
+            )
+            sub = (
+                await conn.execute(text("SELECT cognito_sub FROM users WHERE id = :u"), {"u": user})
+            ).scalar_one()
+            membership = (
+                await conn.execute(
+                    text(
+                        "SELECT m.id FROM memberships m JOIN roles r ON r.id = m.role_id "
+                        "WHERE m.agency_id = :a AND m.user_id = :u AND r.key = :r "
+                        "AND m.status = 'active'"
+                    ),
+                    {"a": agency, "u": user, "r": role},
+                )
+            ).scalar_one_or_none()
+    if membership is None:
+        membership = await create_membership(engine, agency, user, role)
+    if role in ("agency_admin", "agency_staff"):
+        idp.totp_subs.add(sub)
+    return {
+        "agency": agency,
+        "user": user,
+        "membership": membership,
+        "sub": sub,
+        "headers": {
+            "Authorization": f"Bearer {issuer.access_token(sub)}",
+            "X-Membership-Id": str(membership),
+        },
+    }
```

`backend/tests/factories.py` (apply this change):
```diff
--- a/backend/tests/factories.py
+++ b/backend/tests/factories.py
@@ -1,6 +1,7 @@
 import secrets
 import uuid
 from datetime import date, timedelta
+from typing import Any
 from uuid import UUID
 
 from sqlalchemy import text
@@ -391,3 +392,32 @@ async def create_application_check(
             ),
             {"a": agency_id, "p": person_id, "s": status, "by": checked_by, "k": check_type_key},
         )
+
+
+async def audit_rows(
+    engine: AsyncEngine, agency_id: UUID, action: str | None = None
+) -> list[dict[str, Any]]:
+    """Audit rows of one agency, oldest first, as dicts (action, outcome, target_id, metadata)."""
+    async with engine.connect() as conn:
+        await _scoped(conn, agency_id)
+        rows = await conn.execute(
+            text(
+                "SELECT action, outcome, target_type, target_id, metadata, actor_user_id "
+                "FROM audit_log WHERE agency_id = :a AND (CAST(:act AS text) IS NULL "
+                "OR action = :act) ORDER BY id"
+            ),
+            {"a": agency_id, "act": action},
+        )
+        return [dict(r._mapping) for r in rows]
+
+
+async def set_user_erased(engine: AsyncEngine, user_id: UUID) -> None:
+    """Mark a user as erased the way the erasure service will (test shortcut)."""
+    async with engine.begin() as conn:
+        await conn.execute(
+            text(
+                "UPDATE users SET full_name = '', phone = NULL, erased_at = now(), "
+                "email = 'erased+' || id::text || '@invalid' WHERE id = :u"
+            ),
+            {"u": user_id},
+        )
```

- [ ] **Step 2: Write the failing tests**

`backend/tests/integration/test_properties_api.py`:
```python
from datetime import date, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import bearer_for_role, login_with_role
from tests.factories import (
    add_tenancy_tenant,
    audit_rows,
    create_agency,
    create_landlord_link,
    create_membership,
    create_property,
    create_tenancy,
    create_user,
    set_user_erased,
)
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito, FakeIssuer

pytestmark = pytest.mark.integration


def _body(landlord: dict[str, Any], **overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "reference": "REF-1",
        "address_line1": "Flat 3, 12 River Street",
        "address_line2": None,
        "town": "London",
        "postcode": " e14  5ab ",
        "jurisdiction": "england",
        "property_type": "flat",
        "bedrooms": 2,
        "bathrooms": 1,
        "furnishing": "furnished",
        "approval_authority": "landlord",
        "landlord": landlord,
    }
    body.update(overrides)
    return body


async def _landlord_member(engine: AsyncEngine, agency: UUID, status: str = "active") -> UUID:
    user = await create_user(engine, full_name="Lorna Landlord")
    await create_membership(engine, agency, user, "landlord", status=status)
    return user


@pytest.fixture
async def staff(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> dict[str, Any]:
    me = await login_with_role(client, cognito, idp, migrator_engine, "agency_staff")
    me["h"] = {"X-CSRF-Token": me["csrf"]}
    return me


async def test_staff_creates_property_with_existing_landlord(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    landlord = await _landlord_member(migrator_engine, staff["agency"])
    r = await client.post(
        "/api/v1/properties", headers=staff["h"], json=_body({"user_id": str(landlord)})
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["postcode"] == "E14 5AB" and body["reference"] == "REF-1"
    assert body["occupancy"] == "vacant" and body["current_tenancy"] is None
    assert body["can_manage"] is True and body["can_set_approval"] is False
    assert body["landlords"] == [
        {
            "user_id": str(landlord),
            "full_name": "Lorna Landlord",
            "email": body["landlords"][0]["email"],
            "is_primary": True,
            "membership_status": "active",
        }
    ]
    assert body["landlords"][0]["email"].endswith("@example.test")
    rows = await audit_rows(migrator_engine, staff["agency"])
    actions = {(r["action"], r["target_id"]) for r in rows}
    assert {("property.create", body["id"]), ("property.landlord_add", body["id"])} <= actions
    add = next(r for r in rows if r["action"] == "property.landlord_add")
    assert add["metadata"] == {"landlord_user_id": str(landlord), "invited": False}


async def test_create_with_invited_landlord(
    client: AsyncClient, staff: dict[str, Any], idp: FakeIdentityProvider
) -> None:
    r = await client.post(
        "/api/v1/properties",
        headers=staff["h"],
        json=_body({"invite": {"email": "New.Owner@Example.com", "full_name": "New Owner"}}),
    )
    assert r.status_code == 201, r.text
    landlord = r.json()["landlords"][0]
    assert landlord["membership_status"] == "pending" and landlord["full_name"] == "New Owner"
    assert "new.owner@example.com" in idp.users


@pytest.mark.parametrize("who", ["tenant_member", "other_agency_landlord", "unknown"])
async def test_initial_landlord_must_be_a_landlord_of_this_agency(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine, who: str
) -> None:
    if who == "tenant_member":
        user = await create_user(migrator_engine)
        await create_membership(migrator_engine, staff["agency"], user, "tenant")
    elif who == "other_agency_landlord":
        user = await _landlord_member(migrator_engine, await create_agency(migrator_engine))
    else:
        user = uuid4()
    r = await client.post(
        "/api/v1/properties", headers=staff["h"], json=_body({"user_id": str(user)})
    )
    assert r.status_code == 400
    assert (await client.get("/api/v1/properties")).json()["items"] == []


@pytest.mark.parametrize(
    "overrides",
    [
        {"landlord": {}},
        {"landlord": {"user_id": str(uuid4()), "invite": {"email": "a@b.test", "full_name": "A"}}},
        {"bedrooms": 21},
        {"bathrooms": -1},
        {"postcode": "NOT A POSTCODE"},
        {"jurisdiction": "france"},
        {"property_type": "castle"},
        {"address_line1": ""},
        {"reference": "x" * 51},
    ],
)
async def test_create_validation(
    client: AsyncClient, staff: dict[str, Any], overrides: dict[str, Any]
) -> None:
    body = {**_body({"user_id": str(uuid4())}), **overrides}
    r = await client.post("/api/v1/properties", headers=staff["h"], json=body)
    assert r.status_code == 422, r.text


async def test_list_search_filters_and_paging(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    agency = staff["agency"]
    occupied = await create_property(
        migrator_engine, agency, address_line1="1 Harbour Way", postcode="E14 9AA"
    )
    await create_property(migrator_engine, agency, address_line1="2 Mill Lane", reference="MILL-7")
    await create_property(migrator_engine, agency, address_line1="3 Old Road", archived=True)
    tenancy = await create_tenancy(
        migrator_engine,
        agency,
        occupied,
        status="active",
        start_date=date.today() - timedelta(days=10),
        rent_pence=185000,
    )
    tenant = await create_user(migrator_engine, full_name="Tia Tenant")
    await add_tenancy_tenant(migrator_engine, agency, tenancy, user_id=tenant, is_lead=True)

    items = (await client.get("/api/v1/properties")).json()["items"]
    assert {i["address_line1"] for i in items} == {"1 Harbour Way", "2 Mill Lane"}
    harbour = next(i for i in items if i["address_line1"] == "1 Harbour Way")
    assert harbour["occupancy"] == "occupied"
    assert (harbour["rent_pence"], harbour["rent_frequency"]) == (185000, "monthly")
    assert harbour["lead_tenant_name"] == "Tia Tenant"

    async def addresses(query: str) -> set[str]:
        r = await client.get(f"/api/v1/properties?{query}")
        assert r.status_code == 200, r.text
        return {i["address_line1"] for i in r.json()["items"]}

    assert await addresses("q=harbour") == {"1 Harbour Way"}
    assert await addresses("q=e14%209a") == {"1 Harbour Way"}
    assert await addresses("q=mill-7") == {"2 Mill Lane"}
    assert await addresses("q=%25") == set()  # % is matched literally
    assert await addresses("occupancy=occupied") == {"1 Harbour Way"}
    assert await addresses("occupancy=vacant") == {"2 Mill Lane"}
    assert await addresses("archived=true") == {"3 Old Road"}

    first = (await client.get("/api/v1/properties?limit=1")).json()
    assert len(first["items"]) == 1 and first["next_cursor"]
    second = (await client.get(f"/api/v1/properties?limit=1&cursor={first['next_cursor']}")).json()
    assert len(second["items"]) == 1 and second["next_cursor"] is None
    assert first["items"][0]["id"] != second["items"][0]["id"]
    assert (await client.get("/api/v1/properties?cursor=bogus")).status_code == 400
    assert (await client.get("/api/v1/properties?occupancy=full")).status_code == 422


async def test_detail_shows_current_tenancy_and_erased_lead(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    agency = staff["agency"]
    prop = await create_property(migrator_engine, agency)
    landlord = await _landlord_member(migrator_engine, agency)
    await create_landlord_link(migrator_engine, agency, prop, landlord)
    start = date.today() - timedelta(days=5)
    tenancy = await create_tenancy(migrator_engine, agency, prop, status="active", start_date=start)
    tenant = await create_user(migrator_engine, full_name="Gone Person")
    await add_tenancy_tenant(migrator_engine, agency, tenancy, user_id=tenant, is_lead=True)
    await set_user_erased(migrator_engine, tenant)
    await set_user_erased(migrator_engine, landlord)

    body = (await client.get(f"/api/v1/properties/{prop}")).json()
    assert body["occupancy"] == "occupied"
    assert body["current_tenancy"] == {
        "id": str(tenancy),
        "status": "active",
        "start_date": start.isoformat(),
        "end_date": None,
        "rent_pence": 185000,
        "rent_frequency": "monthly",
        "lead_tenant_name": "Erased person",
    }
    assert body["landlords"][0]["full_name"] == "Erased person"
    assert body["landlords"][0]["email"] is None


async def test_future_tenancy_does_not_make_property_occupied(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    prop = await create_property(migrator_engine, staff["agency"])
    await create_tenancy(
        migrator_engine,
        staff["agency"],
        prop,
        status="active",
        start_date=date.today() + timedelta(days=20),
    )
    body = (await client.get(f"/api/v1/properties/{prop}")).json()
    assert body["occupancy"] == "vacant" and body["current_tenancy"]["status"] == "active"


async def test_patch_updates_only_sent_fields(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    prop = await create_property(migrator_engine, staff["agency"], reference="OLD")
    r = await client.patch(
        f"/api/v1/properties/{prop}",
        headers=staff["h"],
        json={"postcode": "sw1a1aa", "bedrooms": 3, "reference": None},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["postcode"], body["bedrooms"], body["reference"]) == ("SW1A 1AA", 3, None)
    assert body["town"] == "London"
    update = (await audit_rows(migrator_engine, staff["agency"], "property.update"))[-1]
    assert update["metadata"] == {"fields": ["bedrooms", "postcode", "reference"]}

    for bad in ({"town": None}, {"bedrooms": 30}, {"postcode": "12345"}):
        assert (
            await client.patch(f"/api/v1/properties/{prop}", headers=staff["h"], json=bad)
        ).status_code == 422


async def test_archive_rules(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    agency = staff["agency"]
    for status in ("draft", "active"):
        prop = await create_property(migrator_engine, agency)
        await create_tenancy(migrator_engine, agency, prop, status=status)
        r = await client.post(f"/api/v1/properties/{prop}/archive", headers=staff["h"])
        assert r.status_code == 409, status

    prop = await create_property(migrator_engine, agency)
    await create_tenancy(migrator_engine, agency, prop, status="ended")
    r = await client.post(f"/api/v1/properties/{prop}/archive", headers=staff["h"])
    assert r.status_code == 200 and r.json()["archived_at"] is not None
    again = await client.post(f"/api/v1/properties/{prop}/archive", headers=staff["h"])
    assert again.status_code == 409
    patch = await client.patch(f"/api/v1/properties/{prop}", headers=staff["h"], json={"town": "X"})
    assert patch.status_code == 409
    assert await audit_rows(migrator_engine, agency, "property.archive")


async def test_landlord_sees_only_own_properties(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    me = await login_with_role(client, cognito, idp, migrator_engine, "landlord")
    agency = me["agency"]
    mine, theirs = (
        await create_property(migrator_engine, agency),
        await create_property(migrator_engine, agency),
    )
    co_landlord = await _landlord_member(migrator_engine, agency)
    await create_landlord_link(migrator_engine, agency, mine, me["user"])
    await create_landlord_link(migrator_engine, agency, mine, co_landlord, is_primary=False)
    await create_landlord_link(migrator_engine, agency, theirs, co_landlord)

    items = (await client.get("/api/v1/properties")).json()["items"]
    assert [i["id"] for i in items] == [str(mine)]
    detail = (await client.get(f"/api/v1/properties/{mine}")).json()
    assert detail["can_manage"] is False and detail["can_set_approval"] is True
    assert {lo["email"] for lo in detail["landlords"]} == {None}  # no co-landlord emails
    assert (await client.get(f"/api/v1/properties/{theirs}")).status_code == 404
    assert (await client.get(f"/api/v1/properties/{uuid4()}")).status_code == 404
    r = await client.patch(
        f"/api/v1/properties/{mine}", headers={"X-CSRF-Token": me["csrf"]}, json={"town": "X"}
    )
    assert r.status_code == 403
    denied = await audit_rows(migrator_engine, agency, "permission.properties.manage")
    assert denied and denied[-1]["outcome"] == "denied"


@pytest.mark.parametrize("role", ["tenant", "applicant"])
async def test_tenant_and_applicant_cannot_view_properties(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    role: str,
) -> None:
    me = await login_with_role(client, cognito, idp, migrator_engine, role)
    prop = await create_property(migrator_engine, me["agency"])
    assert (await client.get("/api/v1/properties")).status_code == 403
    assert (await client.get(f"/api/v1/properties/{prop}")).status_code == 403
    denied = await audit_rows(migrator_engine, me["agency"], "permission.properties.view")
    assert len(denied) == 2 and {d["outcome"] for d in denied} == {"denied"}


async def test_other_agency_property_is_not_found_and_unchanged(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    other = await create_agency(migrator_engine)
    prop = await create_property(migrator_engine, other)
    landlord = await _landlord_member(migrator_engine, other)
    await create_landlord_link(migrator_engine, other, prop, landlord)
    h = staff["h"]
    calls = [
        client.get(f"/api/v1/properties/{prop}"),
        client.patch(f"/api/v1/properties/{prop}", headers=h, json={"town": "Hacked"}),
        client.post(f"/api/v1/properties/{prop}/archive", headers=h),
        client.post(
            f"/api/v1/properties/{prop}/landlords", headers=h, json={"user_id": str(landlord)}
        ),
        client.delete(f"/api/v1/properties/{prop}/landlords/{landlord}", headers=h),
        client.put(f"/api/v1/properties/{prop}/landlords/{landlord}/primary", headers=h),
    ]
    for call in calls:
        assert (await call).status_code == 404
    assert prop not in {i["id"] for i in (await client.get("/api/v1/properties")).json()["items"]}
    async with migrator_engine.connect() as conn:
        town, archived = (
            await conn.execute(
                text("SELECT town, archived_at FROM properties WHERE id = :p"), {"p": prop}
            )
        ).one()
    assert (town, archived) == ("London", None)


async def test_bearer_staff_lists_and_creates(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    staff = await bearer_for_role(issuer, idp, migrator_engine, "agency_admin")
    landlord = await _landlord_member(migrator_engine, staff["agency"])
    r = await client.post(
        "/api/v1/properties", headers=staff["headers"], json=_body({"user_id": str(landlord)})
    )
    assert r.status_code == 201, r.text  # bearer requests need no CSRF token
    listed = await client.get("/api/v1/properties", headers=staff["headers"])
    assert [i["id"] for i in listed.json()["items"]] == [r.json()["id"]]


async def test_bearer_landlord_resolver_and_denial(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    agency = await create_agency(migrator_engine)
    a = await bearer_for_role(issuer, idp, migrator_engine, "landlord", agency_id=agency)
    b = await bearer_for_role(issuer, idp, migrator_engine, "landlord", agency_id=agency)
    prop_a = await create_property(migrator_engine, agency)
    prop_b = await create_property(migrator_engine, agency)
    await create_landlord_link(migrator_engine, agency, prop_a, a["user"])
    await create_landlord_link(migrator_engine, agency, prop_b, b["user"])
    assert (
        await client.get(f"/api/v1/properties/{prop_b}", headers=a["headers"])
    ).status_code == 404
    assert (
        await client.get(f"/api/v1/properties/{prop_a}", headers=a["headers"])
    ).status_code == 200
    r = await client.post("/api/v1/properties", headers=a["headers"], json=_body({}))
    assert r.status_code in (403, 422)


async def test_csrf_required_for_cookie_writes(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    prop = await create_property(migrator_engine, staff["agency"])
    r = await client.patch(f"/api/v1/properties/{prop}", json={"town": "X"})
    assert r.status_code == 403 and r.json()["type"] == "csrf-failed"
```

`backend/tests/integration/test_property_landlords_api.py`:
```python
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import bearer_for_role, login_with_role
from tests.factories import (
    audit_rows,
    create_agency,
    create_landlord_link,
    create_membership,
    create_property,
    create_user,
)
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito, FakeIssuer

pytestmark = pytest.mark.integration


async def _landlord(engine: AsyncEngine, agency: UUID, name: str) -> UUID:
    user = await create_user(engine, full_name=name)
    await create_membership(engine, agency, user, "landlord")
    return user


@pytest.fixture
async def staff(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> dict[str, Any]:
    me = await login_with_role(client, cognito, idp, migrator_engine, "agency_staff")
    me["h"] = {"X-CSRF-Token": me["csrf"]}
    return me


@pytest.fixture
async def prop(staff: dict[str, Any], migrator_engine: AsyncEngine) -> dict[str, UUID]:
    agency = staff["agency"]
    property_id = await create_property(migrator_engine, agency)
    first = await _landlord(migrator_engine, agency, "First Owner")
    await create_landlord_link(migrator_engine, agency, property_id, first)
    return {"id": property_id, "first": first}


def _names(body: dict[str, Any]) -> list[tuple[str, bool]]:
    return [(lo["full_name"], lo["is_primary"]) for lo in body["landlords"]]


async def test_add_set_primary_and_remove(
    client: AsyncClient,
    staff: dict[str, Any],
    prop: dict[str, UUID],
    migrator_engine: AsyncEngine,
) -> None:
    second = await _landlord(migrator_engine, staff["agency"], "Second Owner")
    base = f"/api/v1/properties/{prop['id']}/landlords"
    r = await client.post(base, headers=staff["h"], json={"user_id": str(second)})
    assert r.status_code == 201, r.text
    assert _names(r.json()) == [("First Owner", True), ("Second Owner", False)]

    dup = await client.post(base, headers=staff["h"], json={"user_id": str(second)})
    assert dup.status_code == 409

    r = await client.put(f"{base}/{second}/primary", headers=staff["h"])
    assert r.status_code == 200 and _names(r.json()) == [
        ("Second Owner", True),
        ("First Owner", False),
    ]

    r = await client.delete(f"{base}/{second}", headers=staff["h"])
    assert r.status_code == 204
    body = (await client.get(f"/api/v1/properties/{prop['id']}")).json()
    assert _names(body) == [("First Owner", True)]  # promoted when the primary left

    last = await client.delete(f"{base}/{prop['first']}", headers=staff["h"])
    assert last.status_code == 409
    actions = [r["action"] for r in await audit_rows(migrator_engine, staff["agency"])]
    for action in (
        "property.landlord_add",
        "property.landlord_primary",
        "property.landlord_remove",
    ):
        assert action in actions


async def test_invite_new_landlord(
    client: AsyncClient,
    staff: dict[str, Any],
    prop: dict[str, UUID],
    idp: FakeIdentityProvider,
) -> None:
    r = await client.post(
        f"/api/v1/properties/{prop['id']}/landlords",
        headers=staff["h"],
        json={"invite": {"email": "co.owner@example.com", "full_name": "Co Owner"}},
    )
    assert r.status_code == 201, r.text
    added = next(lo for lo in r.json()["landlords"] if lo["full_name"] == "Co Owner")
    assert added["membership_status"] == "pending" and added["is_primary"] is False
    assert "co.owner@example.com" in idp.users


async def test_landlord_must_be_member_and_unknown_links_404(
    client: AsyncClient,
    staff: dict[str, Any],
    prop: dict[str, UUID],
    migrator_engine: AsyncEngine,
) -> None:
    base = f"/api/v1/properties/{prop['id']}/landlords"
    tenant = await create_user(migrator_engine)
    await create_membership(migrator_engine, staff["agency"], tenant, "tenant")
    r = await client.post(base, headers=staff["h"], json={"user_id": str(tenant)})
    assert r.status_code == 400
    stranger = uuid4()
    assert (await client.delete(f"{base}/{stranger}", headers=staff["h"])).status_code == 404
    assert (await client.put(f"{base}/{stranger}/primary", headers=staff["h"])).status_code == 404


async def test_no_landlord_changes_on_archived_property(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    agency = staff["agency"]
    archived = await create_property(migrator_engine, agency, archived=True)
    await create_landlord_link(
        migrator_engine, agency, archived, await _landlord(migrator_engine, agency, "A")
    )
    other = await _landlord(migrator_engine, agency, "B")
    r = await client.post(
        f"/api/v1/properties/{archived}/landlords", headers=staff["h"], json={"user_id": str(other)}
    )
    assert r.status_code == 409


async def test_landlord_cannot_manage_landlords(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    prop: dict[str, UUID],
    staff: dict[str, Any],
    migrator_engine: AsyncEngine,
) -> None:
    landlord = await bearer_for_role(
        issuer, idp, migrator_engine, "landlord", agency_id=staff["agency"], user_id=prop["first"]
    )
    r = await client.post(
        f"/api/v1/properties/{prop['id']}/landlords",
        headers=landlord["headers"],
        json={"user_id": str(uuid4())},
    )
    assert r.status_code == 403


async def test_approval_authority_only_by_a_landlord_of_the_property(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    prop: dict[str, UUID],
    staff: dict[str, Any],
    migrator_engine: AsyncEngine,
) -> None:
    agency = staff["agency"]
    url = f"/api/v1/properties/{prop['id']}/approval-authority"
    # Staff hold properties.manage but not properties.set_approval.
    r = await client.put(url, headers=staff["h"], json={"approval_authority": "agency"})
    assert r.status_code == 403
    assert await audit_rows(migrator_engine, agency, "permission.properties.set_approval")

    outsider = await bearer_for_role(issuer, idp, migrator_engine, "landlord", agency_id=agency)
    r = await client.put(url, headers=outsider["headers"], json={"approval_authority": "agency"})
    assert r.status_code == 404

    owner = await bearer_for_role(
        issuer, idp, migrator_engine, "landlord", agency_id=agency, user_id=prop["first"]
    )
    r = await client.put(url, headers=owner["headers"], json={"approval_authority": "agency"})
    assert r.status_code == 200 and r.json()["approval_authority"] == "agency"
    row = (await audit_rows(migrator_engine, agency, "property.approval_authority"))[-1]
    assert row["metadata"] == {"from": "landlord", "to": "agency"}
    assert row["actor_user_id"] == prop["first"]
    bad = await client.put(url, headers=owner["headers"], json={"approval_authority": "tenant"})
    assert bad.status_code == 422


async def test_approval_authority_refused_on_archived_property(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    agency = await create_agency(migrator_engine)
    owner = await bearer_for_role(issuer, idp, migrator_engine, "landlord", agency_id=agency)
    archived = await create_property(migrator_engine, agency, archived=True)
    await create_landlord_link(migrator_engine, agency, archived, owner["user"])
    r = await client.put(
        f"/api/v1/properties/{archived}/approval-authority",
        headers=owner["headers"],
        json={"approval_authority": "agency"},
    )
    assert r.status_code == 409
```

- [ ] **Step 3: Run the tests to verify they fail**

Run: `uv run pytest -q tests/integration/test_properties_api.py tests/integration/test_property_landlords_api.py`
Expected: FAIL - every request to `/api/v1/properties...` returns 404 (no router), so the first assertion of each test fails (e.g. `assert 404 == 201`).

- [ ] **Step 4: Display helper and schemas**

`backend/app/core/display.py`:
```python
"""How people are shown in API responses. Erased people never show a name or email."""

ERASED_PERSON = "Erased person"


def display_name(full_name: str | None, *, erased: bool) -> str:
    return ERASED_PERSON if erased else (full_name or "")


def display_email(email: str | None, *, erased: bool) -> str | None:
    return None if erased else email
```

`backend/app/properties/schemas.py`:
```python
import re
from datetime import date, datetime
from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

Jurisdiction = Literal["england", "wales", "scotland", "northern_ireland"]
PropertyType = Literal["flat", "house", "maisonette", "bungalow", "studio", "room", "other"]
Furnishing = Literal["furnished", "part_furnished", "unfurnished"]
ApprovalAuthority = Literal["landlord", "agency"]
Occupancy = Literal["occupied", "vacant"]
TenancyStatus = Literal["draft", "active", "ended"]
RentFrequency = Literal["monthly", "weekly"]
MembershipStatusOut = Literal["pending", "active", "removed"]

# Outward code, space, inward code; the same rule is a CHECK constraint on properties.postcode.
POSTCODE_PATTERN = re.compile(r"[A-Z]{1,2}[0-9][A-Z0-9]? [0-9][A-Z]{2}")


def normalise_postcode(raw: str) -> str:
    """Upper case with a single space before the inward code: ' e14  5ab ' -> 'E14 5AB'."""
    compact = re.sub(r"\s+", "", raw).upper()
    formatted = f"{compact[:-3]} {compact[-3:]}" if len(compact) > 3 else compact
    if not POSTCODE_PATTERN.fullmatch(formatted):
        raise ValueError("Enter a valid UK postcode, like E14 5AB")
    return formatted


def _blank_to_none(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


class LandlordInviteIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    email: EmailStr
    full_name: str = Field(min_length=1, max_length=200)


class LandlordAddIn(BaseModel):
    """Exactly one of: an existing landlord member (`user_id`), or a new person to invite."""

    user_id: UUID | None = None
    invite: LandlordInviteIn | None = None

    @model_validator(mode="after")
    def _exactly_one(self) -> Self:
        if (self.user_id is None) == (self.invite is None):
            raise ValueError("Give either user_id or invite, not both")
        return self


class _PropertyFields(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    @field_validator("postcode", check_fields=False)
    @classmethod
    def _postcode(cls, value: str | None) -> str | None:
        return None if value is None else normalise_postcode(value)

    @field_validator("reference", "address_line2", mode="before", check_fields=False)
    @classmethod
    def _optional_text(cls, value: str | None) -> str | None:
        return _blank_to_none(value)


class PropertyIn(_PropertyFields):
    reference: str | None = Field(None, max_length=50)
    address_line1: str = Field(min_length=1, max_length=200)
    address_line2: str | None = Field(None, max_length=200)
    town: str = Field(min_length=1, max_length=100)
    postcode: str = Field(max_length=16)
    jurisdiction: Jurisdiction
    property_type: PropertyType
    bedrooms: int = Field(ge=0, le=20)
    bathrooms: int = Field(ge=0, le=20)
    furnishing: Furnishing
    approval_authority: ApprovalAuthority = "landlord"
    landlord: LandlordAddIn


_REQUIRED_ON_UPDATE = (
    "address_line1",
    "town",
    "postcode",
    "jurisdiction",
    "property_type",
    "bedrooms",
    "bathrooms",
    "furnishing",
)


class PropertyUpdate(_PropertyFields):
    """Only the fields sent are changed. `reference` and `address_line2` may be cleared."""

    reference: str | None = Field(None, max_length=50)
    address_line1: str | None = Field(None, min_length=1, max_length=200)
    address_line2: str | None = Field(None, max_length=200)
    town: str | None = Field(None, min_length=1, max_length=100)
    postcode: str | None = Field(None, max_length=16)
    jurisdiction: Jurisdiction | None = None
    property_type: PropertyType | None = None
    bedrooms: int | None = Field(None, ge=0, le=20)
    bathrooms: int | None = Field(None, ge=0, le=20)
    furnishing: Furnishing | None = None

    @model_validator(mode="after")
    def _required_not_null(self) -> Self:
        nulled = [
            f
            for f in _REQUIRED_ON_UPDATE
            if f in self.model_fields_set and getattr(self, f) is None
        ]
        if nulled:
            raise ValueError(f"These fields cannot be empty: {', '.join(nulled)}")
        return self


class ApprovalAuthorityIn(BaseModel):
    approval_authority: ApprovalAuthority


class TenancySummary(BaseModel):
    id: UUID
    status: TenancyStatus
    start_date: date
    end_date: date | None
    rent_pence: int
    rent_frequency: RentFrequency
    lead_tenant_name: str | None


class LandlordOut(BaseModel):
    user_id: UUID
    full_name: str
    email: str | None
    is_primary: bool
    membership_status: MembershipStatusOut


class PropertyListItem(BaseModel):
    id: UUID
    address_line1: str
    town: str
    postcode: str
    occupancy: Occupancy
    rent_pence: int | None
    rent_frequency: RentFrequency | None
    lead_tenant_name: str | None
    archived_at: datetime | None


class PropertyOut(BaseModel):
    id: UUID
    reference: str | None
    address_line1: str
    address_line2: str | None
    town: str
    postcode: str
    jurisdiction: Jurisdiction
    property_type: PropertyType
    bedrooms: int
    bathrooms: int
    furnishing: Furnishing
    approval_authority: ApprovalAuthority
    archived_at: datetime | None
    occupancy: Occupancy
    current_tenancy: TenancySummary | None
    landlords: list[LandlordOut]
    can_manage: bool
    can_set_approval: bool
```

- [ ] **Step 5: Repository**

`SEARCH_TEXT` must stay identical to the indexed expression in migration 0005 so Postgres can use the trigram index. The current tenancy is a `LATERAL` subquery so the list stays one query.

`backend/app/properties/repository.py`:
```python
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    ColumnElement,
    Select,
    case,
    delete,
    exists,
    func,
    insert,
    literal,
    or_,
    select,
    true,
    tuple_,
    update,
)
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.access.models import Membership, Role, User
from app.core.display import ERASED_PERSON
from app.properties.models import Property, PropertyLandlord
from app.tenancies.models import Tenancy, TenancyTenant

# Must stay identical to the expression of the trigram index in migration 0005.
SEARCH_TEXT = (
    func.coalesce(Property.reference, "")
    + " "
    + Property.address_line1
    + " "
    + func.coalesce(Property.address_line2, "")
    + " "
    + Property.town
    + " "
    + Property.postcode
)


@dataclass(frozen=True)
class PropertyRow:
    id: UUID
    agency_id: UUID
    reference: str | None
    address_line1: str
    address_line2: str | None
    town: str
    postcode: str
    jurisdiction: str
    property_type: str
    bedrooms: int
    bathrooms: int
    furnishing: str
    approval_authority: str
    archived_at: datetime | None
    created_at: datetime
    updated_at: datetime


_PROPERTY_COLUMNS = (
    Property.id,
    Property.agency_id,
    Property.reference,
    Property.address_line1,
    Property.address_line2,
    Property.town,
    Property.postcode,
    Property.jurisdiction,
    Property.property_type,
    Property.bedrooms,
    Property.bathrooms,
    Property.furnishing,
    Property.approval_authority,
    Property.archived_at,
    Property.created_at,
    Property.updated_at,
)


@dataclass(frozen=True)
class PropertyListRow:
    id: UUID
    address_line1: str
    town: str
    postcode: str
    occupancy: str
    rent_pence: int | None
    rent_frequency: str | None
    lead_tenant_name: str | None
    archived_at: datetime | None
    created_at: datetime


@dataclass(frozen=True)
class TenancySummaryRow:
    id: UUID
    status: str
    start_date: date
    end_date: date | None
    rent_pence: int
    rent_frequency: str
    lead_tenant_name: str | None


@dataclass(frozen=True)
class LandlordRow:
    user_id: UUID
    full_name: str
    email: str
    erased: bool
    is_primary: bool
    membership_status: str | None
    created_at: datetime


def occupancy_expr() -> ColumnElement[str]:
    """'occupied' when an active tenancy covers today, else 'vacant'. Correlates to Property."""
    covering = exists().where(
        Tenancy.property_id == Property.id,
        Tenancy.status == "active",
        Tenancy.start_date <= func.current_date(),
        or_(Tenancy.end_date.is_(None), Tenancy.end_date >= func.current_date()),
    )
    return case((covering, literal("occupied")), else_=literal("vacant"))


def lead_tenant_name_expr(tenancy_id: Any) -> ColumnElement[str]:
    """Display name of a tenancy's lead tenant (invite name for a pending invite)."""
    return (
        select(
            case(
                (User.erased_at.is_not(None), literal(ERASED_PERSON)),
                else_=func.coalesce(User.full_name, TenancyTenant.invite_full_name),
            )
        )
        .select_from(TenancyTenant)
        .outerjoin(User, User.id == TenancyTenant.user_id)
        .where(TenancyTenant.tenancy_id == tenancy_id, TenancyTenant.is_lead)
        .scalar_subquery()
    )


def _current_tenancy() -> Any:
    """LATERAL subquery: the property's current active tenancy (the one covering today first,
    otherwise the latest-starting active one)."""
    return (
        select(Tenancy.id, Tenancy.rent_pence, Tenancy.rent_frequency)
        .where(Tenancy.property_id == Property.id, Tenancy.status == "active")
        .order_by((Tenancy.start_date <= func.current_date()).desc(), Tenancy.start_date.desc())
        .limit(1)
        .lateral("cur")
    )


async def insert_property(db: AsyncSession, *, agency_id: UUID, values: dict[str, Any]) -> UUID:
    property_id: UUID = (
        await db.execute(
            insert(Property).values(agency_id=agency_id, **values).returning(Property.id)
        )
    ).scalar_one()
    return property_id


async def get_property(
    db: AsyncSession, property_id: UUID, *, for_update: bool = False
) -> PropertyRow | None:
    stmt = select(*_PROPERTY_COLUMNS).where(Property.id == property_id)
    if for_update:
        stmt = stmt.with_for_update(of=Property)
    row = (await db.execute(stmt)).one_or_none()
    return PropertyRow(*row) if row else None


async def update_property(db: AsyncSession, property_id: UUID, values: dict[str, Any]) -> None:
    await db.execute(
        update(Property).where(Property.id == property_id).values(**values, updated_at=func.now())
    )


async def archive_property(db: AsyncSession, property_id: UUID) -> None:
    await db.execute(
        update(Property)
        .where(Property.id == property_id)
        .values(archived_at=func.now(), updated_at=func.now())
    )


async def has_open_tenancy(db: AsyncSession, property_id: UUID) -> bool:
    stmt = select(
        exists().where(Tenancy.property_id == property_id, Tenancy.status.in_(("draft", "active")))
    )
    return bool((await db.execute(stmt)).scalar_one())


async def get_occupancy(db: AsyncSession, property_id: UUID) -> str:
    stmt = select(occupancy_expr()).select_from(Property).where(Property.id == property_id)
    return str((await db.execute(stmt)).scalar_one())


async def get_current_tenancy(db: AsyncSession, property_id: UUID) -> TenancySummaryRow | None:
    stmt = (
        select(
            Tenancy.id,
            Tenancy.status,
            Tenancy.start_date,
            Tenancy.end_date,
            Tenancy.rent_pence,
            Tenancy.rent_frequency,
            lead_tenant_name_expr(Tenancy.id),
        )
        .where(Tenancy.property_id == property_id, Tenancy.status == "active")
        .order_by((Tenancy.start_date <= func.current_date()).desc(), Tenancy.start_date.desc())
        .limit(1)
    )
    row = (await db.execute(stmt)).one_or_none()
    return TenancySummaryRow(*row) if row else None


async def list_properties(
    db: AsyncSession,
    *,
    visible: Select[tuple[UUID]] | None,
    q: str | None,
    occupancy: str | None,
    archived: bool,
    limit: int,
    after: tuple[datetime, UUID] | None,
) -> list[PropertyListRow]:
    cur = _current_tenancy()
    occ = occupancy_expr()
    stmt = (
        select(
            Property.id,
            Property.address_line1,
            Property.town,
            Property.postcode,
            occ,
            cur.c.rent_pence,
            cur.c.rent_frequency,
            lead_tenant_name_expr(cur.c.id),
            Property.archived_at,
            Property.created_at,
        )
        .select_from(Property)
        .outerjoin(cur, true())
        .where(Property.archived_at.is_not(None) if archived else Property.archived_at.is_(None))
        .order_by(Property.created_at.desc(), Property.id.desc())
        .limit(limit)
    )
    if visible is not None:
        stmt = stmt.where(Property.id.in_(visible))
    if q:
        escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        stmt = stmt.where(SEARCH_TEXT.ilike(f"%{escaped}%", escape="\\"))
    if occupancy:
        stmt = stmt.where(occ == occupancy)
    if after:
        stmt = stmt.where(
            tuple_(Property.created_at, Property.id) < tuple_(literal(after[0]), literal(after[1]))
        )
    return [PropertyListRow(*r) for r in await db.execute(stmt)]


def _landlord_membership_status() -> ColumnElement[str]:
    return (
        select(Membership.status)
        .join(Role, Role.id == Membership.role_id)
        .where(
            Membership.agency_id == PropertyLandlord.agency_id,
            Membership.user_id == PropertyLandlord.user_id,
            Role.key == "landlord",
        )
        .scalar_subquery()
    )


async def list_landlords(db: AsyncSession, property_id: UUID) -> list[LandlordRow]:
    stmt = (
        select(
            PropertyLandlord.user_id,
            User.full_name,
            User.email,
            User.erased_at.is_not(None),
            PropertyLandlord.is_primary,
            _landlord_membership_status(),
            PropertyLandlord.created_at,
        )
        .join(User, User.id == PropertyLandlord.user_id)
        .where(PropertyLandlord.property_id == property_id)
        .order_by(
            PropertyLandlord.is_primary.desc(),
            PropertyLandlord.created_at,
            PropertyLandlord.user_id,
        )
    )
    return [LandlordRow(*r) for r in await db.execute(stmt)]


async def landlord_membership_status(
    db: AsyncSession, *, agency_id: UUID, user_id: UUID
) -> str | None:
    stmt = (
        select(Membership.status)
        .join(Role, Role.id == Membership.role_id)
        .where(
            Membership.agency_id == agency_id,
            Membership.user_id == user_id,
            Role.key == "landlord",
        )
    )
    status: str | None = (await db.execute(stmt)).scalar_one_or_none()
    return status


async def is_landlord_of(db: AsyncSession, property_id: UUID, user_id: UUID) -> bool:
    stmt = select(
        exists().where(
            PropertyLandlord.property_id == property_id, PropertyLandlord.user_id == user_id
        )
    )
    return bool((await db.execute(stmt)).scalar_one())


async def add_landlord(
    db: AsyncSession,
    *,
    agency_id: UUID,
    property_id: UUID,
    user_id: UUID,
    is_primary: bool,
    added_by: UUID | None,
) -> bool:
    """True if added; False if the user is already a landlord of the property."""
    stmt = (
        pg_insert(PropertyLandlord)
        .values(
            agency_id=agency_id,
            property_id=property_id,
            user_id=user_id,
            is_primary=is_primary,
            added_by=added_by,
        )
        .on_conflict_do_nothing(index_elements=["property_id", "user_id"])
        .returning(PropertyLandlord.user_id)
    )
    return (await db.execute(stmt)).first() is not None


async def remove_landlord(db: AsyncSession, property_id: UUID, user_id: UUID) -> bool | None:
    """Delete the link; returns whether it was the primary, or None if there was no link."""
    stmt = (
        delete(PropertyLandlord)
        .where(PropertyLandlord.property_id == property_id, PropertyLandlord.user_id == user_id)
        .returning(PropertyLandlord.is_primary)
    )
    was_primary: bool | None = (await db.execute(stmt)).scalar_one_or_none()
    return was_primary


async def count_landlords(db: AsyncSession, property_id: UUID) -> int:
    stmt = select(func.count()).where(PropertyLandlord.property_id == property_id)
    return int((await db.execute(stmt)).scalar_one())


async def set_primary_landlord(db: AsyncSession, property_id: UUID, user_id: UUID) -> None:
    # Two statements: the one-primary unique index is checked row by row.
    await db.execute(
        update(PropertyLandlord)
        .where(PropertyLandlord.property_id == property_id, PropertyLandlord.is_primary)
        .values(is_primary=False)
    )
    await db.execute(
        update(PropertyLandlord)
        .where(PropertyLandlord.property_id == property_id, PropertyLandlord.user_id == user_id)
        .values(is_primary=True)
    )


async def promote_earliest_landlord(db: AsyncSession, property_id: UUID) -> None:
    earliest = (
        select(PropertyLandlord.user_id)
        .where(PropertyLandlord.property_id == property_id)
        .order_by(PropertyLandlord.created_at, PropertyLandlord.user_id)
        .limit(1)
        .scalar_subquery()
    )
    await db.execute(
        update(PropertyLandlord)
        .where(PropertyLandlord.property_id == property_id, PropertyLandlord.user_id == earliest)
        .values(is_primary=True)
    )
```

- [ ] **Step 6: Resolver**

`backend/app/properties/resolver.py`:
```python
from uuid import UUID

from sqlalchemy import Select, select

from app.auth.deps import Ctx
from app.properties.models import Property, PropertyLandlord


class PropertyResolver:
    """Agency-wide for `properties.manage`; otherwise the properties the caller is a landlord of.

    Tenants have no `properties.view`; they see property details through their tenancy.
    """

    def visible_ids(self, ctx: Ctx) -> Select[tuple[UUID]] | None:
        if ctx.has("properties.manage"):
            return None
        return select(PropertyLandlord.property_id).where(PropertyLandlord.user_id == ctx.user_id)

    async def can_see(self, ctx: Ctx, resource_id: UUID) -> bool:
        stmt = select(Property.id).where(Property.id == resource_id)
        ids = self.visible_ids(ctx)
        if ids is not None:
            stmt = stmt.where(Property.id.in_(ids))
        return (await ctx.db.execute(stmt)).first() is not None
```

- [ ] **Step 7: Service**

`backend/app/properties/service.py`:
```python
from datetime import datetime
from uuid import UUID

from sqlalchemy import Select

from app.access.resources import require_resource, visible_ids
from app.access.service import audit, invite_member
from app.auth.deps import Ctx
from app.auth.idp import IdentityProvider
from app.core.display import display_email, display_name
from app.core.errors import BadRequest, Conflict, NotFound
from app.core.pagination import Page, decode_cursor, encode_cursor
from app.properties import repository as repo
from app.properties.repository import PropertyRow, occupancy_expr
from app.properties.schemas import (
    LandlordAddIn,
    LandlordOut,
    PropertyIn,
    PropertyListItem,
    PropertyOut,
    PropertyUpdate,
    TenancySummary,
)

__all__ = ["occupancy_expr", "get_property_for_update"]

KIND = "property"


async def _audit(ctx: Ctx, action: str, property_id: UUID, **metadata: object) -> None:
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action=action,
        outcome="allowed",
        target_type="property",
        target_id=str(property_id),
        metadata=dict(metadata) or None,
    )


async def get_property_for_update(ctx: Ctx, property_id: UUID) -> PropertyRow:
    """Lock the property row (SELECT ... FOR UPDATE) after the per-record access check.

    Every write that depends on the property's state (archive, landlords, tenancies, listings)
    takes this lock first, so concurrent writes to one property are serialised."""
    await require_resource(ctx, KIND, property_id)
    row = await repo.get_property(ctx.db, property_id, for_update=True)
    if row is None:  # pragma: no cover - the resolver just saw it in this transaction
        raise NotFound(f"{KIND} not found")
    return row


def _not_archived(row: PropertyRow) -> None:
    if row.archived_at is not None:
        raise Conflict("This property is archived")


async def _resolve_landlord(
    ctx: Ctx, idp: IdentityProvider, body: LandlordAddIn
) -> tuple[UUID, bool]:
    """(user_id, invited). Must run before any other write in the request: a refused invite
    commits its own audit row."""
    if body.invite is not None:
        member = await invite_member(
            ctx,
            idp,
            email=str(body.invite.email),
            full_name=body.invite.full_name,
            role_key="landlord",
        )
        return member.user_id, True
    if body.user_id is None:  # pragma: no cover - LandlordAddIn requires one of the two
        raise BadRequest("Give either user_id or invite")
    status = await repo.landlord_membership_status(
        ctx.db, agency_id=ctx.agency_id, user_id=body.user_id
    )
    if status not in ("active", "pending"):
        raise BadRequest("Choose a landlord who is a member of your agency")
    return body.user_id, False


async def create_property(ctx: Ctx, idp: IdentityProvider, body: PropertyIn) -> UUID:
    landlord_id, invited = await _resolve_landlord(ctx, idp, body.landlord)
    property_id = await repo.insert_property(
        ctx.db, agency_id=ctx.agency_id, values=body.model_dump(exclude={"landlord"})
    )
    await repo.add_landlord(
        ctx.db,
        agency_id=ctx.agency_id,
        property_id=property_id,
        user_id=landlord_id,
        is_primary=True,
        added_by=ctx.user_id,
    )
    await _audit(ctx, "property.create", property_id, approval_authority=body.approval_authority)
    await _audit(
        ctx,
        "property.landlord_add",
        property_id,
        landlord_user_id=str(landlord_id),
        invited=invited,
    )
    return property_id


async def update_property(ctx: Ctx, property_id: UUID, body: PropertyUpdate) -> None:
    row = await get_property_for_update(ctx, property_id)
    _not_archived(row)
    values = body.model_dump(exclude_unset=True)
    if not values:
        return
    await repo.update_property(ctx.db, property_id, values)
    await _audit(ctx, "property.update", property_id, fields=sorted(values))


async def archive_property(ctx: Ctx, property_id: UUID) -> None:
    row = await get_property_for_update(ctx, property_id)
    _not_archived(row)
    if await repo.has_open_tenancy(ctx.db, property_id):
        raise Conflict("End or cancel the draft or active tenancy before archiving")
    await repo.archive_property(ctx.db, property_id)
    await _audit(ctx, "property.archive", property_id)


async def set_approval_authority(ctx: Ctx, property_id: UUID, value: str) -> None:
    """Only a landlord of the property may change who decides its applications."""
    row = await get_property_for_update(ctx, property_id)
    if not await repo.is_landlord_of(ctx.db, property_id, ctx.user_id):
        raise NotFound(f"{KIND} not found")
    _not_archived(row)
    if row.approval_authority == value:
        return
    await repo.update_property(ctx.db, property_id, {"approval_authority": value})
    await _audit(
        ctx,
        "property.approval_authority",
        property_id,
        **{"from": row.approval_authority, "to": value},
    )


async def add_landlord(
    ctx: Ctx, idp: IdentityProvider, property_id: UUID, body: LandlordAddIn
) -> None:
    row = await get_property_for_update(ctx, property_id)
    _not_archived(row)
    landlord_id, invited = await _resolve_landlord(ctx, idp, body)
    added = await repo.add_landlord(
        ctx.db,
        agency_id=ctx.agency_id,
        property_id=property_id,
        user_id=landlord_id,
        is_primary=await repo.count_landlords(ctx.db, property_id) == 0,
        added_by=ctx.user_id,
    )
    if not added:
        raise Conflict("This person is already a landlord of the property")
    await _audit(
        ctx,
        "property.landlord_add",
        property_id,
        landlord_user_id=str(landlord_id),
        invited=invited,
    )


async def remove_landlord(ctx: Ctx, property_id: UUID, user_id: UUID) -> None:
    await get_property_for_update(ctx, property_id)
    if not await repo.is_landlord_of(ctx.db, property_id, user_id):
        raise NotFound("landlord not found")
    if await repo.count_landlords(ctx.db, property_id) <= 1:
        raise Conflict("A property must keep at least one landlord")
    was_primary = await repo.remove_landlord(ctx.db, property_id, user_id)
    if was_primary:
        await repo.promote_earliest_landlord(ctx.db, property_id)
    await _audit(ctx, "property.landlord_remove", property_id, landlord_user_id=str(user_id))


async def set_primary_landlord(ctx: Ctx, property_id: UUID, user_id: UUID) -> None:
    await get_property_for_update(ctx, property_id)
    if not await repo.is_landlord_of(ctx.db, property_id, user_id):
        raise NotFound("landlord not found")
    await repo.set_primary_landlord(ctx.db, property_id, user_id)
    await _audit(ctx, "property.landlord_primary", property_id, landlord_user_id=str(user_id))


def _landlord_out(ctx: Ctx, row: repo.LandlordRow) -> LandlordOut:
    # Landlords see their co-landlords' names but not their email addresses.
    show_email = ctx.has("properties.manage")
    return LandlordOut(
        user_id=row.user_id,
        full_name=display_name(row.full_name, erased=row.erased),
        email=display_email(row.email, erased=row.erased) if show_email else None,
        is_primary=row.is_primary,
        membership_status=row.membership_status or "removed",
    )


async def get_property_detail(ctx: Ctx, property_id: UUID) -> PropertyOut:
    await require_resource(ctx, KIND, property_id)
    row = await repo.get_property(ctx.db, property_id)
    if row is None:  # pragma: no cover - the resolver just saw it in this transaction
        raise NotFound(f"{KIND} not found")
    landlords = await repo.list_landlords(ctx.db, property_id)
    current = await repo.get_current_tenancy(ctx.db, property_id)
    is_landlord = any(landlord.user_id == ctx.user_id for landlord in landlords)
    return PropertyOut(
        id=row.id,
        reference=row.reference,
        address_line1=row.address_line1,
        address_line2=row.address_line2,
        town=row.town,
        postcode=row.postcode,
        jurisdiction=row.jurisdiction,
        property_type=row.property_type,
        bedrooms=row.bedrooms,
        bathrooms=row.bathrooms,
        furnishing=row.furnishing,
        approval_authority=row.approval_authority,
        archived_at=row.archived_at,
        occupancy=await repo.get_occupancy(ctx.db, property_id),
        current_tenancy=TenancySummary(**current.__dict__) if current else None,
        landlords=[_landlord_out(ctx, landlord) for landlord in landlords],
        can_manage=ctx.has("properties.manage"),
        can_set_approval=ctx.has("properties.set_approval") and is_landlord,
    )


def _cursor(cursor: str | None) -> tuple[datetime, UUID] | None:
    if not cursor:
        return None
    ts, id_ = decode_cursor(cursor)
    try:
        return ts, UUID(id_)
    except ValueError as exc:
        raise BadRequest("invalid cursor") from exc


async def list_properties(
    ctx: Ctx,
    *,
    q: str | None,
    occupancy: str | None,
    archived: bool,
    limit: int,
    cursor: str | None,
) -> Page[PropertyListItem]:
    visible: Select[tuple[UUID]] | None = visible_ids(ctx, KIND)
    rows = await repo.list_properties(
        ctx.db,
        visible=visible,
        q=q.strip() if q and q.strip() else None,
        occupancy=occupancy,
        archived=archived,
        limit=limit + 1,
        after=_cursor(cursor),
    )
    more = len(rows) > limit
    rows = rows[:limit]
    next_cursor = encode_cursor(rows[-1].created_at, str(rows[-1].id)) if more else None
    items = [
        PropertyListItem(
            id=r.id,
            address_line1=r.address_line1,
            town=r.town,
            postcode=r.postcode,
            occupancy=r.occupancy,
            rent_pence=r.rent_pence,
            rent_frequency=r.rent_frequency,
            lead_tenant_name=r.lead_tenant_name,
            archived_at=r.archived_at,
        )
        for r in rows
    ]
    return Page[PropertyListItem](items=items, next_cursor=next_cursor)
```

- [ ] **Step 8: Router and app wiring**

`backend/app/properties/router.py`:
```python
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response

from app.auth.deps import Ctx, require
from app.core.pagination import DEFAULT_LIMIT, Page, clamp_limit
from app.core.ratelimit import rate_limit
from app.properties import service
from app.properties.schemas import (
    ApprovalAuthorityIn,
    LandlordAddIn,
    Occupancy,
    PropertyIn,
    PropertyListItem,
    PropertyOut,
    PropertyUpdate,
)

router = APIRouter(prefix="/api/v1/properties", tags=["properties"])
# Creating a property or adding a landlord may send a Cognito invite.
_invite_limit = Depends(rate_limit("invite", "rate_limit_invite_per_minute"))


@router.get("", response_model=Page[PropertyListItem])
async def list_properties(
    q: Annotated[str | None, Query(max_length=100)] = None,
    occupancy: Occupancy | None = None,
    archived: bool = False,
    limit: int = DEFAULT_LIMIT,
    cursor: str | None = None,
    ctx: Ctx = Depends(require("properties.view")),
) -> Page[PropertyListItem]:
    return await service.list_properties(
        ctx,
        q=q,
        occupancy=occupancy,
        archived=archived,
        limit=clamp_limit(limit),
        cursor=cursor,
    )


@router.post("", response_model=PropertyOut, status_code=201, dependencies=[_invite_limit])
async def create_property(
    body: PropertyIn, request: Request, ctx: Ctx = Depends(require("properties.manage"))
) -> PropertyOut:
    property_id = await service.create_property(ctx, request.app.state.idp, body)
    out = await service.get_property_detail(ctx, property_id)
    await ctx.db.commit()
    return out


@router.get("/{property_id}", response_model=PropertyOut)
async def get_property(
    property_id: UUID, ctx: Ctx = Depends(require("properties.view"))
) -> PropertyOut:
    return await service.get_property_detail(ctx, property_id)


@router.patch("/{property_id}", response_model=PropertyOut)
async def update_property(
    property_id: UUID, body: PropertyUpdate, ctx: Ctx = Depends(require("properties.manage"))
) -> PropertyOut:
    await service.update_property(ctx, property_id, body)
    out = await service.get_property_detail(ctx, property_id)
    await ctx.db.commit()
    return out


@router.post("/{property_id}/archive", response_model=PropertyOut)
async def archive_property(
    property_id: UUID, ctx: Ctx = Depends(require("properties.manage"))
) -> PropertyOut:
    await service.archive_property(ctx, property_id)
    out = await service.get_property_detail(ctx, property_id)
    await ctx.db.commit()
    return out


@router.put("/{property_id}/approval-authority", response_model=PropertyOut)
async def set_approval_authority(
    property_id: UUID,
    body: ApprovalAuthorityIn,
    ctx: Ctx = Depends(require("properties.set_approval")),
) -> PropertyOut:
    await service.set_approval_authority(ctx, property_id, body.approval_authority)
    out = await service.get_property_detail(ctx, property_id)
    await ctx.db.commit()
    return out


@router.post(
    "/{property_id}/landlords",
    response_model=PropertyOut,
    status_code=201,
    dependencies=[_invite_limit],
)
async def add_landlord(
    property_id: UUID,
    body: LandlordAddIn,
    request: Request,
    ctx: Ctx = Depends(require("properties.manage")),
) -> PropertyOut:
    await service.add_landlord(ctx, request.app.state.idp, property_id, body)
    out = await service.get_property_detail(ctx, property_id)
    await ctx.db.commit()
    return out


@router.delete("/{property_id}/landlords/{user_id}", status_code=204, response_class=Response)
async def remove_landlord(
    property_id: UUID, user_id: UUID, ctx: Ctx = Depends(require("properties.manage"))
) -> Response:
    await service.remove_landlord(ctx, property_id, user_id)
    await ctx.db.commit()
    return Response(status_code=204)


@router.put("/{property_id}/landlords/{user_id}/primary", response_model=PropertyOut)
async def set_primary_landlord(
    property_id: UUID, user_id: UUID, ctx: Ctx = Depends(require("properties.manage"))
) -> PropertyOut:
    await service.set_primary_landlord(ctx, property_id, user_id)
    out = await service.get_property_detail(ctx, property_id)
    await ctx.db.commit()
    return out
```

This is the pattern every later module copies: include the router, then register the resolver, in one block.

`backend/app/main.py` (apply this change):
```diff
--- a/backend/app/main.py
+++ b/backend/app/main.py
@@ -6,6 +6,7 @@ import httpx
 from fastapi import FastAPI
 from fastapi.telemetry import TelemetryConfig
 
+from app.access.resources import register_resolver
 from app.access.router import router as access_router
 from app.auth.idp import CognitoIdentityProvider, IdentityProvider
 from app.auth.oidc import OidcClient
@@ -19,6 +20,8 @@ from app.core.logging import configure_logging
 from app.core.media import MediaStore, S3MediaStore
 from app.core.middleware import RequestContextMiddleware
 from app.core.redis import build_redis
+from app.properties.resolver import PropertyResolver
+from app.properties.router import router as properties_router
 
 AUTH_PATH_PREFIX = "/api/v1/auth"
 
@@ -85,4 +88,7 @@ def create_app(
     app.include_router(health_router)
     app.include_router(auth_router)
     app.include_router(access_router)
+    # One block per module: include its router(s) and register its per-record resolver.
+    app.include_router(properties_router)
+    register_resolver("property", PropertyResolver())
     return app
```

SQLAlchemy's asyncio layer runs database calls in greenlets; tell coverage so lines after `await db.execute(...)` are counted:

`backend/pyproject.toml` (apply this change):
```diff
--- a/backend/pyproject.toml
+++ b/backend/pyproject.toml
@@ -65,6 +65,8 @@ ignore_missing_imports = true
 [tool.coverage.run]
 source = ["app"]
 branch = true
+# SQLAlchemy asyncio runs DB calls in greenlets; without this, lines after them look unrun.
+concurrency = ["greenlet", "thread"]
 
 [tool.coverage.report]
 fail_under = 85
```

- [ ] **Step 9: Run the tests to verify they pass**

Run: `uv run pytest -q tests/integration/test_properties_api.py tests/integration/test_property_landlords_api.py`
Expected: 33 passed.

- [ ] **Step 10: Check the OpenAPI component names**

Run: `uv run python -m app.cli export-openapi --out /dev/stdout | python -c "import json,sys; print(sorted(json.load(sys.stdin)['components']['schemas']))"`
Expected: the list contains `InviteIn`, `LandlordAddIn`, `LandlordInviteIn`, `LandlordOut`, `Page_PropertyListItem_`, `PropertyIn`, `PropertyListItem`, `PropertyOut`, `PropertyUpdate`, `ApprovalAuthorityIn`, `TenancySummary`, and no name with a module prefix (such as `app__properties__schemas__...`).

- [ ] **Step 11: Lint, type-check, full suite with coverage**

Run: `uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest --cov=app --cov-fail-under=85 -q`
Expected: clean; all tests pass; total coverage well above 85% (about 97% at this point).

- [ ] **Step 12: Commit**

```bash
git add backend/app/core/display.py backend/app/properties/schemas.py backend/app/properties/repository.py backend/app/properties/resolver.py backend/app/properties/service.py backend/app/properties/router.py backend/app/main.py backend/pyproject.toml backend/tests/auth_helpers.py backend/tests/factories.py backend/tests/integration/test_properties_api.py backend/tests/integration/test_property_landlords_api.py
git commit -m "feat(backend): properties API with landlords, approval authority, search and per-record access

Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

<!-- END PART A -->

## Part B

Tasks B8 to B14: tenancies, listings and photos, applications, decisions, the person record with erasure, retention, and the isolation matrix. Part B uses part A's models, row dataclasses, repository and service names, resolver registration, router-include pattern, factories and test helpers unchanged. Commands run from the repository root (`cd backend && ...`); the integration tests use the part A testcontainers fixtures (Postgres and Redis), `FakeIdentityProvider` and `FakeMediaStore`. Every task below was replayed in order on a copy of the part A code (B7 complete) exactly as written here: each task's tests failed before its implementation, passed after it, and the lint and type gate was clean. B8 and B9 were also replayed on their own, and B10, B11, B12 and B13 without the tasks they do not depend on.

### Contract additions

Names not in the overview contract, defined in part B (one line each):

- `app/properties/address.py`: `property_address_expr()`, `one_line_address(line1, line2, town, postcode)`; B8 and B9 create the file with identical content.
- Setting `rate_limit_public_per_minute` (default 60, per client IP) for `GET /api/v1/public/listings/{slug}`; tests set it to 10,000.
- `app.tenancies.service`: `specs_from(tenants)`, `ActivationResult(public_keys)`, `remove_public_objects(media, keys)`, `OVERLAP_MESSAGE`, `FROZEN_WHEN_ACTIVE`, `KIND`; resolver class `TenancyResolver`.
- `app.tenancies.repository`: `TenancyRow`, `TenantRow`, `TenancyListRow`, `ClosedListing` and the query functions shown in B8.
- `app.listings.service`: `InvalidPhoto` (422 problem type `invalid-photo`), `new_slug()`, `postcode_district(postcode)`, `public_keys_for(slug, photo_ids)`, `delete_objects(media, keys)`, `to_public(row, photos, base_url)`; resolver class `ListingResolver`.
- `app.listings.repository`: `ListingRow`, `PhotoRow`, `PublicListingRow`, `has_published_listing(db, property_id)` (used by `archive_property`) and the query functions shown in B9; schema literals `ListingStatus`, `PhotoStatus`.
- `app.applications.service`: `Viewer`, `decide_allowed(ctx, *, approval_authority, is_landlord)`, `viewer_for`, `get_visible`, `build_out`, `KIND`; resolver class `ApplicationResolver`.
- `app.applications.schemas`: literals `ApplicationStatus`, `PersonKind`, `EmploymentStatus`, `CheckStatus`, `RecordedCheckStatus` (`passed`, `failed`, `not_required`: the values `CheckIn.status` accepts), `AppliesTo`.
- `app.applications.decisions`: `approve(ctx, application_id) -> UUID`, `reject(ctx, application_id, reason)`, `DEFAULT_NOTICE_PERIOD_DAYS = 30`.
- `app.people.erasure`: `RETRY_DELAYS_SECONDS`, `BLOCKER_TEXT`, `erase_blockers`, `disable_identity`, `RetryRefused`, `retry_erasure_disable`; `app.people.repository` (`UserRecord`, `LinkRow` and lookups); `app.people.service.get_person_detail`.
- `app.people.retention`: `purge_applications(engine, *, retention_days, now=None) -> int`, `purge_agency(...)`.
- Migration `0007`: owner-only policy `memberships_owner_select` and `SECURITY DEFINER` function `person_other_agency_membership(uuid) -> boolean`.
- Migration `0008`: `SECURITY DEFINER` function `agencies_for_maintenance() RETURNS SETOF uuid`.
- `app.cli._run(args, settings, idp=None)` and `APP_USER_COMMANDS` (maintenance commands run as `app_user`, under row-level security).
- Audit actions: `tenancy.create|update|activate|end`, `listing.create|update|publish|close|photo_add|photo_remove`, `application.submit|withdraw|check|approve|reject|purge`, `person.erase`, `person.erase.idp_disable`.
- Test constants in `tests/isolation/test_isolation_matrix.py`: `RECORD_ENDPOINTS`, `LIST_ENDPOINTS`, `COLLECTION_ROUTES`, `LETTINGS_ROLES`.

### Decisions made while planning

30. B8 and B9 run in parallel, so neither can import new code from the other: both create the same `app/properties/address.py`, and B8 closes listings with its own SQL on the B3 models.
31. Activation checks everything, including the overlap, under the property lock before sending any invite, so a tenancy that cannot activate never sends invites. If a later invite is refused (the existing-identity email rule commits its own denied row), invites already sent stay sent; the tenancy stays draft.
32. Frozen fields on an active tenancy are refused only when the value changes; an ended tenancy is read-only; on an active tenancy only the lead can change among tenants.
33. A tenant `user_id` must hold a non-removed membership in the agency (400, the same answer for unknown users and other agencies' users). Erased tenants, including invite rows blanked by erasure, block activation.
34. Tenant emails in `TenancyOut` are shown only to callers with `tenancies.manage` (landlords and tenants see names), matching part A decision 14.
35. Closing a listing, by hand or through activation, also sets `accepting_applications = false`.
36. A missing upload or a refused image on `complete` marks the photo `rejected` (committed) and answers 422 `invalid-photo` (not 404): the photo row exists, the upload is what failed, and the client uploads again.
37. Public photo copies are written before the publish commit and deleted after the close, photo-delete or activation commit, best effort with an error log: a failure can leave orphaned public objects, never a published listing with missing photos.
38. A published listing cannot lose its last ready photo (409); a reorder must list every non-rejected photo exactly once (400); rejected photos keep later positions.
39. Apply rate limits: per IP with the existing `rate_limit_auth_per_minute`, per user with `apply_rate_per_hour` (Redis, hourly window).
40. Apply always ensures an active `applicant` membership in the listing's agency, even when the user already holds another role there (the applicant view and withdraw need it).
41. A pending check row is created for every applicable (person, check type), optional types included; `required` is derived from the property's jurisdiction when read; `CheckIn.status` accepts only recorded results (`passed`, `failed`, `not_required`).
42. The applicant view applies when the caller has `applications.apply` and not `applications.review`: no checks, the listing's `area_label` instead of the address, the decision date without the decider's name or reason, no tenancy id.
43. The `application` resolver also shows an application to a joint applicant whose account is linked to it (they are a person on it); withdraw stays lead-only (404 for others).
44. Decide rule: agency authority -> callers with `applications.review`; landlord authority -> a landlord of the property only (agency staff cannot override). Denials answer 403 and are audited with `{"reason": "approval_authority"}`.
45. Approval leaves the listing's other open applications open (they can still be decided; a second approval creates a second draft, and activation's overlap check keeps only one active). Overview clarification 2 is followed: every joint applicant becomes a tenant row; occupiers do not.
46. The reject reason is stored as the internal decision reason and never written to audit metadata.
47. Person visibility: any membership row in the agency (any status) or any application person, tenancy tenant or landlord link; anyone else is 404, so ids from other agencies reveal nothing.
48. `other_agency` is answered by a `SECURITY DEFINER` boolean function plus an owner-only SELECT policy on `memberships` (the migrator is not a superuser on RDS); `app_user` still cannot read other agencies' memberships.
49. `staff_member` is permission-based: an active or pending membership whose role holds `people.view`.
50. Erasure blanks tenancy invite rows (`''` passes the CHECK) instead of deleting them, as the erasure field list requires and part A decision 9 anticipates; the draft shows "Erased person" and cannot activate until the row is replaced.
51. Erase refusals answer 409 with the reasons in plain words (the frontend shows `detail`); the codes stay in `erase_blockers`.
52. Erase answers the erased `PersonOut`; reject and withdraw answer `ApplicationOut`; reorder, publish, close and PATCH answer `ListingOut`; photo delete answers 204.
53. Identity-provider disable after erasure: one attempt and three retries (0.5 s, 1 s, 2 s). After the final failure: error log plus a denied `person.erase.idp_disable` audit row; `retry-erasure-disable` (as `app_user`) records an allowed row with no agency.
54. Retention counts from `decided_at` for rejected and `withdrawn_at` for withdrawn applications; approved applications are never purged; the agency list for maintenance comes from a `SECURITY DEFINER` function; one transaction per agency.
55. The isolation matrix checks route coverage through the OpenAPI document: FastAPI 0.168 wraps included routers in an internal `_IncludedRouter`, so `app.routes` no longer lists the API routes.
56. Not solved here: a draft tenancy cannot be cancelled or deleted (no route in the contract, and `tenancies_activation_fields` forbids ending a draft), so a draft created by approval blocks archiving its property. A follow-up should add `DELETE /api/v1/tenancies/{tenancy_id}` for drafts.

---

### Task B8: Tenancies module - drafts, tenants, activate, end, frozen fields, `tenancy` resolver

**Depends on:** B7 (wave 4).

**Files:**
- Create: `backend/app/properties/address.py`, `backend/app/tenancies/schemas.py`, `backend/app/tenancies/repository.py`, `backend/app/tenancies/service.py`, `backend/app/tenancies/resolver.py`, `backend/app/tenancies/router.py`
- Modify: `backend/app/main.py`
- Test: `backend/tests/integration/test_tenancies_api.py`

**Interfaces:**
- Consumes: `get_property_for_update`, `PropertyRow`, `properties.repository.get_property`, `is_landlord_of`, `lead_tenant_name_expr` (B7); `Tenancy`, `TenancyTenant` (B2); `Listing`, `ListingPhoto` (B3, for closing open listings on activation); `register_resolver`, `require_resource`, `filter_visible` (B4); `grant_membership`, `remove_role_membership` (B5); `MediaStore`, `media_keys.public_key`, `SIZES` (B6); `invite_member`, `audit`, `require`, `Ctx`, `rate_limit`, `Page` and cursor helpers (Foundation); `display_name`, `display_email` (B7).
- Produces:
  - Routes under `/api/v1/tenancies` (table below), all answering `TenancyOut` except the list.
  - Overview contract: `TenantSpec`, `create_draft_tenancy(ctx, *, property_id, start_date, end_date, rent_pence, rent_frequency, notice_period_days, tenants, application_id=None) -> UUID` (used by B11).
  - `app/properties/address.py` (`property_address_expr()`, `one_line_address(...)`), shared with B9, B10, B12.
  - Resolver `"tenancy"`: agency-wide with `tenancies.manage`, else tenant of the tenancy or landlord of its property.
  - Audit actions `tenancy.create`, `tenancy.update` (`fields`), `tenancy.activate` (`invited`, `granted`, `closed_listing_ids`), `tenancy.end` (`end_reason`, `removed_tenant_memberships`), `listing.close` (`reason: tenancy_activated`).
  - Module names (signatures as in the code below):
    - `app.properties.address`: `property_address_expr() -> ColumnElement[str]`, `one_line_address(address_line1: str, address_line2: str | None, town: str, postcode: str) -> str`
    - `app.tenancies.schemas`: `MAX_TENANTS`, `MAX_RENT_PENCE`, `TenantIn`, `check_tenant_list(tenants: list[TenantIn]) -> None`, `TenantsIn`, `TenancyIn`, `TenancyUpdate`, `TenancyEndIn`, `TenancyTenantOut`, `TenancyOut`, `TenancyListItem`
    - `app.tenancies.repository`: `TenancyRow`, `TenantRow`, `TenancyListRow`, `ClosedListing`, `async get_tenancy(db: AsyncSession, tenancy_id: UUID, *, for_update: bool=False) -> TenancyRow | None`, `async insert_tenancy(db: AsyncSession, *, agency_id: UUID, values: dict[str, Any]) -> UUID`, `async update_tenancy(db: AsyncSession, tenancy_id: UUID, values: dict[str, Any]) -> None`, `async list_tenants(db: AsyncSession, tenancy_id: UUID) -> list[TenantRow]`, `async insert_tenant(db: AsyncSession, *, agency_id: UUID, tenancy_id: UUID, user_id: UUID | None, invite_full_name: str | None, invite_email: str | None, is_lead: bool) -> None`, `async delete_tenants(db: AsyncSession, tenancy_id: UUID) -> None`, `async delete_tenant(db: AsyncSession, tenant_id: UUID) -> None`, `async set_lead(db: AsyncSession, tenancy_id: UUID, tenant_id: UUID) -> None`, `async link_invite(db: AsyncSession, tenant_id: UUID, user_id: UUID) -> None`, `async agency_member_ids(db: AsyncSession, agency_id: UUID, user_ids: list[UUID]) -> set[UUID]`, `async erased_user_ids(db: AsyncSession, user_ids: list[UUID]) -> set[UUID]`, `async active_overlap_exists(db: AsyncSession, *, property_id: UUID, start: date, end: date | None, exclude_id: UUID) -> bool`, `async mark_active(db: AsyncSession, tenancy_id: UUID, actor: UUID) -> None`, `async mark_ended(db: AsyncSession, tenancy_id: UUID, ended_on: date, reason: str) -> None`, `async has_other_active_tenancy(db: AsyncSession, *, user_id: UUID, exclude_tenancy_id: UUID) -> bool`, `async close_open_listings(db: AsyncSession, property_id: UUID) -> list[ClosedListing]`, `async list_tenancies(db: AsyncSession, *, visible: Select[tuple[UUID]] | None, property_id: UUID | None, status: str | None, limit: int, after: tuple[datetime, UUID] | None) -> list[TenancyListRow]`
    - `app.tenancies.service`: `KIND`, `FROZEN_WHEN_ACTIVE`, `OVERLAP_MESSAGE`, `TenantSpec`, `ActivationResult`, `specs_from(tenants: list[TenantIn]) -> list[TenantSpec]`, `async create_draft_tenancy(ctx: Ctx, *, property_id: UUID, start_date: date, end_date: date | None, rent_pence: int, rent_frequency: str, notice_period_days: int, tenants: list[TenantSpec], application_id: UUID | None=None) -> UUID`, `async update_tenancy(ctx: Ctx, tenancy_id: UUID, body: TenancyUpdate) -> None`, `async set_tenants(ctx: Ctx, tenancy_id: UUID, tenants: list[TenantSpec]) -> None`, `async activate(ctx: Ctx, idp: IdentityProvider, tenancy_id: UUID) -> ActivationResult`, `async remove_public_objects(media: MediaStore, keys: list[str]) -> None`, `async end(ctx: Ctx, tenancy_id: UUID, body: TenancyEndIn) -> None`, `async get_tenancy_detail(ctx: Ctx, tenancy_id: UUID) -> TenancyOut`, `async list_tenancies(ctx: Ctx, *, property_id: UUID | None, status: str | None, limit: int, cursor: str | None) -> Page[TenancyListItem]`
    - `app.tenancies.resolver`: `TenancyResolver`
    - `app.tenancies.router`: `async list_tenancies(property_id: UUID | None=None, status: TenancyStatus | None=None, limit: int=DEFAULT_LIMIT, cursor: str | None=None, ctx: Ctx=Depends(require('tenancies.view'))) -> Page[TenancyListItem]`, `async create_tenancy(body: TenancyIn, ctx: Ctx=Depends(require('tenancies.manage'))) -> TenancyOut`, `async get_tenancy(tenancy_id: UUID, ctx: Ctx=Depends(require('tenancies.view'))) -> TenancyOut`, `async update_tenancy(tenancy_id: UUID, body: TenancyUpdate, ctx: Ctx=Depends(require('tenancies.manage'))) -> TenancyOut`, `async set_tenants(tenancy_id: UUID, body: TenantsIn, ctx: Ctx=Depends(require('tenancies.manage'))) -> TenancyOut`, `async activate_tenancy(tenancy_id: UUID, request: Request, ctx: Ctx=Depends(require('tenancies.manage'))) -> TenancyOut`, `async end_tenancy(tenancy_id: UUID, body: TenancyEndIn, ctx: Ctx=Depends(require('tenancies.manage'))) -> TenancyOut`

| Method | Path | Permission | Response |
|---|---|---|---|
| GET | `/api/v1/tenancies?property_id=&status=&limit=&cursor=` | `tenancies.view` + resolver | `Page[TenancyListItem]` |
| POST | `/api/v1/tenancies` | `tenancies.manage` | 201 `TenancyOut` |
| GET | `/api/v1/tenancies/{tenancy_id}` | `tenancies.view` + resolver | `TenancyOut` |
| PATCH | `/api/v1/tenancies/{tenancy_id}` | `tenancies.manage` | `TenancyOut` |
| PUT | `/api/v1/tenancies/{tenancy_id}/tenants` | `tenancies.manage` | `TenancyOut` |
| POST | `/api/v1/tenancies/{tenancy_id}/activate` | `tenancies.manage` (+ invite rate limit) | `TenancyOut` |
| POST | `/api/v1/tenancies/{tenancy_id}/end` | `tenancies.manage` | `TenancyOut` |

Rules implemented here. Every write locks the property (`get_property_for_update`) and then the tenancy row. A draft needs a non-archived property; each tenant is an existing user with a non-removed membership in the agency (`user_id`) or a name and email to invite at activation; a non-empty list has exactly one lead and no duplicates (400). Activation validates everything before any side effect: draft only, property not archived, at least one tenant and one lead, no erased tenant, and no overlapping active tenancy on the property (inclusive dates, 409 with the overlap message, so no invite is ever sent for a tenancy that cannot activate). Then each invite row goes through the Foundation `invite_member` (the existing-identity email rule applies; a mismatch answers 409 and commits its own denied audit row), user rows get an active `tenant` membership through `grant_membership`, the tenancy becomes active (the exclusion constraint is the backstop for a race), and every open listing on the property is closed (also `accepting_applications = false`) with a `listing.close` audit row. Public photo copies of a closed published listing are deleted after the commit, best effort. While active, `start_date`, `end_date`, `rent_pence` and `rent_frequency` are frozen (409 when a different value is sent; the same value is accepted), and only the lead can change among tenants. An ended tenancy is read-only. Ending needs `ended_on` on or after the start date; each tenant loses the `tenant` membership only when no other active tenancy in the agency lists them. Tenant emails are shown only to callers with `tenancies.manage`; erased people show as "Erased person".

- [ ] **Step 1: Write the failing tests**

`backend/tests/integration/test_tenancies_api.py`:
```python
from datetime import date, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import bearer_for_role, login_with_role
from tests.factories import (
    add_tenancy_tenant,
    audit_rows,
    create_agency,
    create_landlord_link,
    create_listing,
    create_listing_photo,
    create_membership,
    create_property,
    create_tenancy,
    create_user,
)
from tests.fakes import FakeIdentityProvider, FakeMediaStore
from tests.oidc_fakes import FakeCognito, FakeIssuer

pytestmark = pytest.mark.integration
START = date(2027, 1, 1)


@pytest.fixture
async def staff(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> dict[str, Any]:
    me = await login_with_role(client, cognito, idp, migrator_engine, "agency_staff")
    me["h"] = {"X-CSRF-Token": me["csrf"]}
    return me


async def _member(engine: AsyncEngine, agency: UUID, role: str = "applicant", **kw: Any) -> UUID:
    user = await create_user(engine, **kw)
    await create_membership(engine, agency, user, role)
    return user


async def _membership_status(
    engine: AsyncEngine, agency: UUID, user: UUID, role: str
) -> str | None:
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        status: str | None = (
            await conn.execute(
                text(
                    "SELECT m.status FROM memberships m JOIN roles r ON r.id = m.role_id "
                    "WHERE m.agency_id = :a AND m.user_id = :u AND r.key = :r"
                ),
                {"a": agency, "u": user, "r": role},
            )
        ).scalar_one_or_none()
    return status


def _new(property_id: UUID, tenants: list[dict[str, Any]], **overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "property_id": str(property_id),
        "start_date": START.isoformat(),
        "end_date": None,
        "rent_pence": 185000,
        "rent_frequency": "monthly",
        "notice_period_days": 30,
        "tenants": tenants,
    }
    body.update(overrides)
    return body


async def test_staff_creates_draft_with_member_and_invite(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    agency = staff["agency"]
    prop = await create_property(migrator_engine, agency, address_line1="12 River Street")
    landlord = await _member(migrator_engine, agency, "landlord", full_name="Lorna Landlord")
    await create_landlord_link(migrator_engine, agency, prop, landlord)
    member = await _member(migrator_engine, agency, full_name="Amelia Grant")
    r = await client.post(
        "/api/v1/tenancies",
        headers=staff["h"],
        json=_new(
            prop,
            [
                {"user_id": str(member), "is_lead": True},
                {"full_name": "Ben Grant", "email": "Ben@Example.com", "is_lead": False},
            ],
        ),
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert (
        body["status"] == "draft" and body["property_address"] == "12 River Street, London E14 5AB"
    )
    assert body["landlord_names"] == ["Lorna Landlord"] and body["can_manage"] is True
    assert (
        body["agency_name"]
        == (await client.get("/api/v1/auth/me")).json()["memberships"][0]["agency_name"]
    )
    tenants = [
        (t["full_name"], t["email"], t["is_lead"], t["pending_invite"]) for t in body["tenants"]
    ]
    assert tenants[0][0] == "Amelia Grant" and tenants[0][2:] == (True, False)
    assert tenants[1] == ("Ben Grant", "ben@example.com", False, True)
    create = await audit_rows(migrator_engine, agency, "tenancy.create")
    assert create[-1]["target_id"] == body["id"]
    assert create[-1]["metadata"] == {
        "property_id": str(prop),
        "application_id": None,
        "tenants": 2,
    }


@pytest.mark.parametrize(
    ("case", "status"),
    [
        ("non_member", 400),
        ("archived", 409),
        ("two_leads", 422),
        ("end_before_start", 422),
        ("duplicate_email", 422),
        ("user_and_invite", 422),
        ("other_agency_property", 404),
    ],
)
async def test_create_refusals(
    client: AsyncClient,
    staff: dict[str, Any],
    migrator_engine: AsyncEngine,
    case: str,
    status: int,
) -> None:
    agency = staff["agency"]
    prop = await create_property(migrator_engine, agency, archived=case == "archived")
    member = await _member(migrator_engine, agency)
    lead = {"user_id": str(member), "is_lead": True}
    body = _new(prop, [lead])
    if case == "non_member":
        body["tenants"] = [{"user_id": str(await create_user(migrator_engine)), "is_lead": True}]
    elif case == "two_leads":
        body["tenants"] = [lead, {"full_name": "B", "email": "b@example.com", "is_lead": True}]
    elif case == "end_before_start":
        body["end_date"] = START.isoformat()
    elif case == "duplicate_email":
        body["tenants"] = [
            {"full_name": "A", "email": "a@example.com", "is_lead": True},
            {"full_name": "A2", "email": "A@example.com"},
        ]
    elif case == "user_and_invite":
        body["tenants"] = [{**lead, "full_name": "X", "email": "x@example.com"}]
    elif case == "other_agency_property":
        other = await create_agency(migrator_engine)
        body["property_id"] = str(await create_property(migrator_engine, other))
    r = await client.post("/api/v1/tenancies", headers=staff["h"], json=body)
    assert r.status_code == status, r.text


async def test_patch_draft_then_frozen_fields_when_active(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    agency = staff["agency"]
    prop = await create_property(migrator_engine, agency)
    draft = await create_tenancy(migrator_engine, agency, prop, start_date=START)
    r = await client.patch(
        f"/api/v1/tenancies/{draft}",
        headers=staff["h"],
        json={"rent_pence": 190000, "end_date": "2027-12-31", "notice_period_days": 60},
    )
    assert r.status_code == 200, r.text
    assert (r.json()["rent_pence"], r.json()["end_date"]) == (190000, "2027-12-31")
    upd = await audit_rows(migrator_engine, agency, "tenancy.update")
    assert upd[-1]["metadata"] == {"fields": ["end_date", "notice_period_days", "rent_pence"]}
    bad = await client.patch(
        f"/api/v1/tenancies/{draft}", headers=staff["h"], json={"end_date": "2026-12-01"}
    )
    assert bad.status_code == 400

    active = await create_tenancy(
        migrator_engine,
        agency,
        await create_property(migrator_engine, agency),
        status="active",
        start_date=START,
    )
    for field, value in [
        ("rent_pence", 1),
        ("rent_frequency", "weekly"),
        ("start_date", "2027-02-01"),
        ("end_date", "2028-01-01"),
    ]:
        r = await client.patch(
            f"/api/v1/tenancies/{active}", headers=staff["h"], json={field: value}
        )
        assert r.status_code == 409, field
    # Sending the unchanged frozen values with a notice change is allowed.
    r = await client.patch(
        f"/api/v1/tenancies/{active}",
        headers=staff["h"],
        json={"rent_pence": 185000, "start_date": START.isoformat(), "notice_period_days": 90},
    )
    assert r.status_code == 200 and r.json()["notice_period_days"] == 90
    ended = await create_tenancy(
        migrator_engine, agency, await create_property(migrator_engine, agency), status="ended"
    )
    r = await client.patch(
        f"/api/v1/tenancies/{ended}", headers=staff["h"], json={"notice_period_days": 10}
    )
    assert r.status_code == 409
    r = await client.patch(
        f"/api/v1/tenancies/{draft}", headers=staff["h"], json={"rent_pence": None}
    )
    assert r.status_code == 422


async def test_set_tenants_draft_replaces_and_active_allows_lead_change_only(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    agency = staff["agency"]
    prop = await create_property(migrator_engine, agency)
    a, b = await _member(migrator_engine, agency), await _member(migrator_engine, agency)
    draft = await create_tenancy(migrator_engine, agency, prop)
    await add_tenancy_tenant(migrator_engine, agency, draft, user_id=a, is_lead=True)
    r = await client.put(
        f"/api/v1/tenancies/{draft}/tenants",
        headers=staff["h"],
        json={"tenants": [{"user_id": str(b), "is_lead": True}]},
    )
    assert r.status_code == 200, r.text
    assert [t["user_id"] for t in r.json()["tenants"]] == [str(b)]

    active = await create_tenancy(
        migrator_engine, agency, await create_property(migrator_engine, agency), status="active"
    )
    await add_tenancy_tenant(migrator_engine, agency, active, user_id=a, is_lead=True)
    await add_tenancy_tenant(migrator_engine, agency, active, user_id=b)
    swap = {"tenants": [{"user_id": str(a)}, {"user_id": str(b), "is_lead": True}]}
    r = await client.put(f"/api/v1/tenancies/{active}/tenants", headers=staff["h"], json=swap)
    assert r.status_code == 200, r.text
    assert [(t["user_id"], t["is_lead"]) for t in r.json()["tenants"]][0] == (str(b), True)
    upd = await audit_rows(migrator_engine, agency, "tenancy.update")
    assert upd[-1]["metadata"] == {"fields": ["lead_tenant"]}
    c = await _member(migrator_engine, agency)
    add = {"tenants": [*swap["tenants"], {"user_id": str(c)}]}
    r = await client.put(f"/api/v1/tenancies/{active}/tenants", headers=staff["h"], json=add)
    assert r.status_code == 409


async def test_activate_invites_grants_and_closes_listing(
    client: AsyncClient,
    staff: dict[str, Any],
    migrator_engine: AsyncEngine,
    idp: FakeIdentityProvider,
    media: FakeMediaStore,
) -> None:
    agency = staff["agency"]
    prop = await create_property(migrator_engine, agency)
    member = await _member(migrator_engine, agency)
    tenancy = await create_tenancy(migrator_engine, agency, prop, start_date=START)
    await add_tenancy_tenant(migrator_engine, agency, tenancy, user_id=member, is_lead=True)
    await add_tenancy_tenant(
        migrator_engine,
        agency,
        tenancy,
        invite_full_name="Ben Grant",
        invite_email="ben@example.com",
    )
    slug = "k3J9xQ2mP0aZ"
    listing = await create_listing(migrator_engine, agency, prop, status="published", slug=slug)
    photo = await create_listing_photo(migrator_engine, agency, listing)
    for size in ("large", "thumb"):
        await media.put(f"public/{slug}/{photo}/{size}.webp", b"x", "image/webp")

    r = await client.post(f"/api/v1/tenancies/{tenancy}/activate", headers=staff["h"])
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "active"
    assert all(not t["pending_invite"] for t in body["tenants"])
    assert "ben@example.com" in idp.users
    assert await _membership_status(migrator_engine, agency, member, "tenant") == "active"
    async with migrator_engine.connect() as conn:
        invited_user = (
            await conn.execute(text("SELECT id FROM users WHERE email = 'ben@example.com'"))
        ).scalar_one()
        listing_row = (
            await conn.execute(
                text("SELECT status, accepting_applications FROM listings WHERE id = :l"),
                {"l": listing},
            )
        ).one()
    assert await _membership_status(migrator_engine, agency, invited_user, "tenant") == "pending"
    assert tuple(listing_row) == ("closed", False)
    assert media.keys("public/") == set()
    act = (await audit_rows(migrator_engine, agency, "tenancy.activate"))[-1]
    assert act["metadata"] == {"invited": 1, "granted": 1, "closed_listing_ids": [str(listing)]}
    close = (await audit_rows(migrator_engine, agency, "listing.close"))[-1]
    assert close["target_id"] == str(listing)
    assert close["metadata"] == {"reason": "tenancy_activated", "tenancy_id": str(tenancy)}


async def test_activate_overlap_is_409_and_sends_no_invites(
    client: AsyncClient,
    staff: dict[str, Any],
    migrator_engine: AsyncEngine,
    idp: FakeIdentityProvider,
) -> None:
    agency = staff["agency"]
    prop = await create_property(migrator_engine, agency)
    await create_tenancy(
        migrator_engine, agency, prop, status="active", start_date=START, end_date=date(2027, 6, 30)
    )
    tenancy = await create_tenancy(migrator_engine, agency, prop, start_date=date(2027, 6, 30))
    await add_tenancy_tenant(
        migrator_engine,
        agency,
        tenancy,
        invite_full_name="Cy",
        invite_email="cy@example.com",
        is_lead=True,
    )
    r = await client.post(f"/api/v1/tenancies/{tenancy}/activate", headers=staff["h"])
    assert r.status_code == 409
    assert "overlaps" in r.json()["detail"]
    assert idp.users == {}


@pytest.mark.parametrize("case", ["no_tenants", "not_draft", "mismatched_identity"])
async def test_activate_refusals(
    client: AsyncClient,
    staff: dict[str, Any],
    migrator_engine: AsyncEngine,
    idp: FakeIdentityProvider,
    case: str,
) -> None:
    agency = staff["agency"]
    prop = await create_property(migrator_engine, agency)
    status = "active" if case == "not_draft" else "draft"
    tenancy = await create_tenancy(migrator_engine, agency, prop, status=status)
    if case == "mismatched_identity":
        idp.users["dee@example.com"] = "sub-existing"
        idp.existing_attrs["dee@example.com"] = ("other@example.com", True)
        await add_tenancy_tenant(
            migrator_engine,
            agency,
            tenancy,
            invite_full_name="Dee",
            invite_email="dee@example.com",
            is_lead=True,
        )
    elif case == "not_draft":
        await add_tenancy_tenant(
            migrator_engine,
            agency,
            tenancy,
            user_id=await _member(migrator_engine, agency),
            is_lead=True,
        )
    r = await client.post(f"/api/v1/tenancies/{tenancy}/activate", headers=staff["h"])
    assert r.status_code == 409
    async with migrator_engine.connect() as conn:
        db_status = (
            await conn.execute(text("SELECT status FROM tenancies WHERE id = :t"), {"t": tenancy})
        ).scalar_one()
    assert db_status == status


async def test_end_removes_tenant_membership_only_without_other_active_tenancy(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    agency = staff["agency"]
    only, both = (
        await _member(migrator_engine, agency, "tenant"),
        await _member(migrator_engine, agency, "tenant"),
    )
    tenancy = await create_tenancy(
        migrator_engine,
        agency,
        await create_property(migrator_engine, agency),
        status="active",
        start_date=START,
    )
    await add_tenancy_tenant(migrator_engine, agency, tenancy, user_id=only, is_lead=True)
    await add_tenancy_tenant(migrator_engine, agency, tenancy, user_id=both)
    other = await create_tenancy(
        migrator_engine, agency, await create_property(migrator_engine, agency), status="active"
    )
    await add_tenancy_tenant(migrator_engine, agency, other, user_id=both, is_lead=True)

    early = await client.post(
        f"/api/v1/tenancies/{tenancy}/end",
        headers=staff["h"],
        json={"ended_on": "2026-12-31", "end_reason": "surrender"},
    )
    assert early.status_code == 400
    r = await client.post(
        f"/api/v1/tenancies/{tenancy}/end",
        headers=staff["h"],
        json={"ended_on": "2027-03-31", "end_reason": "notice_given"},
    )
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["ended_on"], r.json()["end_reason"]) == (
        "ended",
        "2027-03-31",
        "notice_given",
    )
    assert await _membership_status(migrator_engine, agency, only, "tenant") == "removed"
    assert await _membership_status(migrator_engine, agency, both, "tenant") == "active"
    end = (await audit_rows(migrator_engine, agency, "tenancy.end"))[-1]
    assert end["metadata"] == {
        "end_reason": "notice_given",
        "removed_tenant_memberships": [str(only)],
    }
    again = await client.post(
        f"/api/v1/tenancies/{tenancy}/end",
        headers=staff["h"],
        json={"ended_on": "2027-03-31", "end_reason": "notice_given"},
    )
    assert again.status_code == 409


async def test_list_filters_and_paging(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    agency = staff["agency"]
    prop = await create_property(migrator_engine, agency)
    ids = [await create_tenancy(migrator_engine, agency, prop) for _ in range(3)]
    active = await create_tenancy(
        migrator_engine, agency, await create_property(migrator_engine, agency), status="active"
    )
    await add_tenancy_tenant(
        migrator_engine,
        agency,
        active,
        user_id=await _member(migrator_engine, agency, full_name="Lead Person"),
        is_lead=True,
    )
    first = (await client.get(f"/api/v1/tenancies?property_id={prop}&limit=2")).json()
    assert len(first["items"]) == 2 and first["next_cursor"]
    second = (
        await client.get(
            f"/api/v1/tenancies?property_id={prop}&limit=2&cursor={first['next_cursor']}"
        )
    ).json()
    seen = [i["id"] for i in first["items"] + second["items"]]
    assert sorted(seen) == sorted(str(i) for i in ids) and second["next_cursor"] is None
    act = (await client.get("/api/v1/tenancies?status=active")).json()["items"]
    assert [(i["id"], i["lead_tenant_name"]) for i in act] == [(str(active), "Lead Person")]
    assert (await client.get("/api/v1/tenancies?cursor=bad")).status_code == 400


async def test_resolver_tenant_and_landlord_cross_access(
    client: AsyncClient,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    agency = await create_agency(migrator_engine)
    prop_a, prop_b = (
        await create_property(migrator_engine, agency),
        await create_property(migrator_engine, agency),
    )
    landlord_a = await _member(migrator_engine, agency, "landlord")
    await create_landlord_link(migrator_engine, agency, prop_a, landlord_a)
    t_a = await create_tenancy(migrator_engine, agency, prop_a, status="active")
    t_b = await create_tenancy(migrator_engine, agency, prop_b, status="active")
    tenant_a = await bearer_for_role(issuer, idp, migrator_engine, "tenant", agency)
    await add_tenancy_tenant(migrator_engine, agency, t_a, user_id=tenant_a["user"], is_lead=True)
    other_tenant = await _member(migrator_engine, agency, "tenant")
    await add_tenancy_tenant(migrator_engine, agency, t_b, user_id=other_tenant, is_lead=True)

    h = tenant_a["headers"]
    own = await client.get(f"/api/v1/tenancies/{t_a}", headers=h)
    assert own.status_code == 200 and own.json()["can_manage"] is False
    assert own.json()["tenants"][0]["email"] is None  # emails only for tenancies.manage
    assert (await client.get(f"/api/v1/tenancies/{t_b}", headers=h)).status_code == 404
    assert (await client.get(f"/api/v1/tenancies/{uuid4()}", headers=h)).status_code == 404
    listed = (await client.get("/api/v1/tenancies", headers=h)).json()["items"]
    assert [i["id"] for i in listed] == [str(t_a)]

    landlord = await bearer_for_role(issuer, idp, migrator_engine, "landlord", agency, landlord_a)
    lh = landlord["headers"]
    assert (await client.get(f"/api/v1/tenancies/{t_a}", headers=lh)).status_code == 200
    assert (await client.get(f"/api/v1/tenancies/{t_b}", headers=lh)).status_code == 404
    assert [
        i["id"] for i in (await client.get("/api/v1/tenancies", headers=lh)).json()["items"]
    ] == [str(t_a)]


async def test_denied_roles_get_403_and_audit(
    client: AsyncClient,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    landlord = await bearer_for_role(issuer, idp, migrator_engine, "landlord")
    agency = landlord["agency"]
    prop = await create_property(migrator_engine, agency)
    await create_landlord_link(migrator_engine, agency, prop, landlord["user"])
    tenancy = await create_tenancy(migrator_engine, agency, prop)
    h = landlord["headers"]
    r = await client.post("/api/v1/tenancies", headers=h, json=_new(prop, []))
    assert r.status_code == 403
    assert (
        await client.post(f"/api/v1/tenancies/{tenancy}/activate", headers=h)
    ).status_code == 403
    denied = await audit_rows(migrator_engine, agency, "permission.tenancies.manage")
    assert [d["outcome"] for d in denied] == ["denied", "denied"]
    applicant = await bearer_for_role(issuer, idp, migrator_engine, "applicant", agency)
    r = await client.get("/api/v1/tenancies", headers=applicant["headers"])
    assert r.status_code == 403


async def test_other_agency_tenancy_is_not_found_and_unchanged(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    other = await create_agency(migrator_engine)
    tenancy = await create_tenancy(
        migrator_engine, other, await create_property(migrator_engine, other)
    )
    h = staff["h"]
    assert (await client.get(f"/api/v1/tenancies/{tenancy}")).status_code == 404
    calls = [
        client.patch(f"/api/v1/tenancies/{tenancy}", headers=h, json={"rent_pence": 5}),
        client.put(f"/api/v1/tenancies/{tenancy}/tenants", headers=h, json={"tenants": []}),
        client.post(f"/api/v1/tenancies/{tenancy}/activate", headers=h),
        client.post(
            f"/api/v1/tenancies/{tenancy}/end",
            headers=h,
            json={"ended_on": "2027-01-01", "end_reason": "other"},
        ),
    ]
    for call in calls:
        assert (await call).status_code == 404
    async with migrator_engine.connect() as conn:
        row = (
            await conn.execute(
                text("SELECT status, rent_pence FROM tenancies WHERE id = :t"), {"t": tenancy}
            )
        ).one()
    assert tuple(row) == ("draft", 185000)


async def test_bearer_staff_creates_and_reads(
    client: AsyncClient,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    staff = await bearer_for_role(issuer, idp, migrator_engine, "agency_admin")
    prop = await create_property(migrator_engine, staff["agency"])
    r = await client.post(
        "/api/v1/tenancies",
        headers=staff["headers"],
        json=_new(
            prop,
            [{"full_name": "New Person", "email": "np@example.com", "is_lead": True}],
            end_date=(START + timedelta(days=364)).isoformat(),
        ),
    )
    assert r.status_code == 201, r.text
    got = await client.get(f"/api/v1/tenancies/{r.json()['id']}", headers=staff["headers"])
    assert got.json()["tenants"][0]["email"] == "np@example.com"


async def test_csrf_required_for_cookie_writes(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    prop = await create_property(migrator_engine, staff["agency"])
    r = await client.post("/api/v1/tenancies", json=_new(prop, []))
    assert r.status_code == 403 and r.json()["type"] == "csrf-failed"


async def test_invite_blanked_by_erasure_shows_erased_and_blocks_activation(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    agency = staff["agency"]
    tenancy = await create_tenancy(
        migrator_engine, agency, await create_property(migrator_engine, agency)
    )
    # Erasure (B12) blanks invite rows to '' rather than deleting them.
    await add_tenancy_tenant(
        migrator_engine, agency, tenancy, invite_full_name="", invite_email="", is_lead=True
    )
    body = (await client.get(f"/api/v1/tenancies/{tenancy}")).json()
    assert [(t["full_name"], t["email"]) for t in body["tenants"]] == [("Erased person", None)]
    r = await client.post(f"/api/v1/tenancies/{tenancy}/activate", headers=staff["h"])
    assert r.status_code == 409
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `cd backend && uv run pytest -q tests/integration/test_tenancies_api.py`
Expected: FAIL - the requests to `/api/v1/tenancies` return 404 (no router yet), so every test fails on its first status assertion.

- [ ] **Step 3: Add the shared one-line address helper**

B9 creates the same file with identical content (B8 and B9 run in parallel in wave 4 and cannot share new code). Whichever lands second sees no diff.

`backend/app/properties/address.py`:
```python
"""One-line property addresses for API responses, e.g. "Flat 3, 12 River Street, London E14 5AB".

The SQL expression and the Python function must produce the same text.
"""

from sqlalchemy import ColumnElement, func

from app.properties.models import Property


def property_address_expr() -> ColumnElement[str]:
    """SQL: address line 1, optional line 2, then "town postcode" (NULL parts are skipped)."""
    return func.concat_ws(
        ", ",
        Property.address_line1,
        Property.address_line2,
        Property.town + " " + Property.postcode,
    )


def one_line_address(
    address_line1: str, address_line2: str | None, town: str, postcode: str
) -> str:
    parts = [address_line1, address_line2, f"{town} {postcode}"]
    return ", ".join(p for p in parts if p)
```

- [ ] **Step 4: Write the schemas**

`backend/app/tenancies/schemas.py`:
```python
from datetime import date
from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from app.properties.schemas import Jurisdiction, PropertyType, RentFrequency, TenancyStatus

EndReason = Literal[
    "notice_given", "fixed_term_ended", "surrender", "eviction", "created_in_error", "other"
]
MAX_TENANTS = 10
MAX_RENT_PENCE = 100_000_000  # £1,000,000 per period: a typing-error guard, not a business rule


class TenantIn(BaseModel):
    """An existing member (`user_id`), or a new person to invite at activation (name + email)."""

    model_config = ConfigDict(str_strip_whitespace=True)
    user_id: UUID | None = None
    full_name: str | None = Field(None, min_length=1, max_length=200)
    email: EmailStr | None = None
    is_lead: bool = False

    @field_validator("email")
    @classmethod
    def _lower(cls, value: str | None) -> str | None:
        return value.lower() if value else value

    @model_validator(mode="after")
    def _user_or_invite(self) -> Self:
        if self.user_id is not None and (self.full_name or self.email):
            raise ValueError("Give either user_id, or full_name and email, not both")
        if self.user_id is None and not (self.full_name and self.email):
            raise ValueError("A new tenant needs a full name and an email address")
        return self


def check_tenant_list(tenants: list[TenantIn]) -> None:
    """Exactly one lead when there are tenants; no person listed twice."""
    if tenants and sum(t.is_lead for t in tenants) != 1:
        raise ValueError("Choose exactly one lead tenant")
    users = [t.user_id for t in tenants if t.user_id is not None]
    emails = [t.email for t in tenants if t.email is not None]
    if len(users) != len(set(users)) or len(emails) != len(set(emails)):
        raise ValueError("The same person is listed twice")


class TenantsIn(BaseModel):
    tenants: list[TenantIn] = Field(max_length=MAX_TENANTS)

    @model_validator(mode="after")
    def _valid_list(self) -> Self:
        check_tenant_list(self.tenants)
        return self


class TenancyIn(BaseModel):
    property_id: UUID
    start_date: date
    end_date: date | None = None
    rent_pence: int = Field(gt=0, le=MAX_RENT_PENCE)
    rent_frequency: RentFrequency
    notice_period_days: int = Field(30, ge=0, le=365)
    tenants: list[TenantIn] = Field(default_factory=list, max_length=MAX_TENANTS)

    @model_validator(mode="after")
    def _valid(self) -> Self:
        if self.end_date is not None and self.end_date <= self.start_date:
            raise ValueError("The end date must be after the start date")
        check_tenant_list(self.tenants)
        return self


class TenancyUpdate(BaseModel):
    """Only the fields sent are changed. Send `end_date: null` to make a tenancy periodic."""

    start_date: date | None = None
    end_date: date | None = None
    rent_pence: int | None = Field(None, gt=0, le=MAX_RENT_PENCE)
    rent_frequency: RentFrequency | None = None
    notice_period_days: int | None = Field(None, ge=0, le=365)

    @model_validator(mode="after")
    def _required_not_null(self) -> Self:
        required = ("start_date", "rent_pence", "rent_frequency", "notice_period_days")
        nulled = [f for f in required if f in self.model_fields_set and getattr(self, f) is None]
        if nulled:
            raise ValueError(f"These fields cannot be empty: {', '.join(nulled)}")
        return self


class TenancyEndIn(BaseModel):
    ended_on: date
    end_reason: EndReason


class TenancyTenantOut(BaseModel):
    id: UUID
    user_id: UUID | None
    full_name: str
    email: str | None
    is_lead: bool
    pending_invite: bool


class TenancyOut(BaseModel):
    id: UUID
    property_id: UUID
    property_address: str
    property_type: PropertyType
    jurisdiction: Jurisdiction
    application_id: UUID | None
    status: TenancyStatus
    start_date: date
    end_date: date | None
    rent_pence: int
    rent_frequency: RentFrequency
    notice_period_days: int
    ended_on: date | None
    end_reason: EndReason | None
    tenants: list[TenancyTenantOut]
    landlord_names: list[str]
    agency_name: str
    can_manage: bool


class TenancyListItem(BaseModel):
    id: UUID
    property_id: UUID
    property_address: str
    status: TenancyStatus
    start_date: date
    end_date: date | None
    rent_pence: int
    rent_frequency: RentFrequency
    lead_tenant_name: str | None
```

- [ ] **Step 5: Write the repository**

`backend/app/tenancies/repository.py`:
```python
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Select,
    and_,
    delete,
    exists,
    func,
    insert,
    literal,
    or_,
    select,
    tuple_,
    update,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.access.models import Membership, User
from app.listings.models import Listing, ListingPhoto
from app.properties.address import property_address_expr
from app.properties.models import Property
from app.properties.repository import lead_tenant_name_expr
from app.tenancies.models import Tenancy, TenancyTenant


@dataclass(frozen=True)
class TenancyRow:
    id: UUID
    agency_id: UUID
    property_id: UUID
    application_id: UUID | None
    status: str
    start_date: date
    end_date: date | None
    rent_pence: int
    rent_frequency: str
    notice_period_days: int
    ended_on: date | None
    end_reason: str | None
    created_at: datetime


_TENANCY_COLUMNS = (
    Tenancy.id,
    Tenancy.agency_id,
    Tenancy.property_id,
    Tenancy.application_id,
    Tenancy.status,
    Tenancy.start_date,
    Tenancy.end_date,
    Tenancy.rent_pence,
    Tenancy.rent_frequency,
    Tenancy.notice_period_days,
    Tenancy.ended_on,
    Tenancy.end_reason,
    Tenancy.created_at,
)


@dataclass(frozen=True)
class TenantRow:
    id: UUID
    user_id: UUID | None
    invite_full_name: str | None
    invite_email: str | None
    is_lead: bool
    user_full_name: str | None
    user_email: str | None
    erased: bool


@dataclass(frozen=True)
class TenancyListRow:
    id: UUID
    property_id: UUID
    property_address: str
    status: str
    start_date: date
    end_date: date | None
    rent_pence: int
    rent_frequency: str
    lead_tenant_name: str | None
    created_at: datetime


@dataclass(frozen=True)
class ClosedListing:
    id: UUID
    slug: str
    was_published: bool
    ready_photo_ids: list[UUID]


async def get_tenancy(
    db: AsyncSession, tenancy_id: UUID, *, for_update: bool = False
) -> TenancyRow | None:
    stmt = select(*_TENANCY_COLUMNS).where(Tenancy.id == tenancy_id)
    if for_update:
        stmt = stmt.with_for_update(of=Tenancy)
    row = (await db.execute(stmt)).one_or_none()
    return TenancyRow(*row) if row else None


async def insert_tenancy(db: AsyncSession, *, agency_id: UUID, values: dict[str, Any]) -> UUID:
    tenancy_id: UUID = (
        await db.execute(
            insert(Tenancy).values(agency_id=agency_id, **values).returning(Tenancy.id)
        )
    ).scalar_one()
    return tenancy_id


async def update_tenancy(db: AsyncSession, tenancy_id: UUID, values: dict[str, Any]) -> None:
    await db.execute(
        update(Tenancy).where(Tenancy.id == tenancy_id).values(**values, updated_at=func.now())
    )


async def list_tenants(db: AsyncSession, tenancy_id: UUID) -> list[TenantRow]:
    stmt = (
        select(
            TenancyTenant.id,
            TenancyTenant.user_id,
            TenancyTenant.invite_full_name,
            TenancyTenant.invite_email,
            TenancyTenant.is_lead,
            User.full_name,
            User.email,
            # Erased: the linked user was erased, or erasure blanked this invite row.
            or_(
                func.coalesce(User.erased_at.is_not(None), False),
                and_(TenancyTenant.user_id.is_(None), TenancyTenant.invite_email == ""),
            ),
        )
        .outerjoin(User, User.id == TenancyTenant.user_id)
        .where(TenancyTenant.tenancy_id == tenancy_id)
        .order_by(TenancyTenant.is_lead.desc(), TenancyTenant.created_at, TenancyTenant.id)
    )
    return [TenantRow(*r) for r in await db.execute(stmt)]


async def insert_tenant(
    db: AsyncSession,
    *,
    agency_id: UUID,
    tenancy_id: UUID,
    user_id: UUID | None,
    invite_full_name: str | None,
    invite_email: str | None,
    is_lead: bool,
) -> None:
    await db.execute(
        insert(TenancyTenant).values(
            agency_id=agency_id,
            tenancy_id=tenancy_id,
            user_id=user_id,
            invite_full_name=invite_full_name,
            invite_email=invite_email.lower() if invite_email else None,
            is_lead=is_lead,
        )
    )


async def delete_tenants(db: AsyncSession, tenancy_id: UUID) -> None:
    await db.execute(delete(TenancyTenant).where(TenancyTenant.tenancy_id == tenancy_id))


async def delete_tenant(db: AsyncSession, tenant_id: UUID) -> None:
    await db.execute(delete(TenancyTenant).where(TenancyTenant.id == tenant_id))


async def set_lead(db: AsyncSession, tenancy_id: UUID, tenant_id: UUID) -> None:
    # Two statements: the one-lead unique index is checked row by row.
    await db.execute(
        update(TenancyTenant)
        .where(TenancyTenant.tenancy_id == tenancy_id, TenancyTenant.is_lead)
        .values(is_lead=False)
    )
    await db.execute(
        update(TenancyTenant).where(TenancyTenant.id == tenant_id).values(is_lead=True)
    )


async def link_invite(db: AsyncSession, tenant_id: UUID, user_id: UUID) -> None:
    """Turn an invite row into a user row (invite fields cleared)."""
    await db.execute(
        update(TenancyTenant)
        .where(TenancyTenant.id == tenant_id)
        .values(user_id=user_id, invite_full_name=None, invite_email=None)
    )


async def agency_member_ids(db: AsyncSession, agency_id: UUID, user_ids: list[UUID]) -> set[UUID]:
    """Which of these users hold a non-removed membership (any role) in the agency."""
    if not user_ids:
        return set()
    stmt = select(Membership.user_id).where(
        Membership.agency_id == agency_id,
        Membership.user_id.in_(user_ids),
        Membership.status != "removed",
    )
    return set((await db.execute(stmt)).scalars())


async def erased_user_ids(db: AsyncSession, user_ids: list[UUID]) -> set[UUID]:
    if not user_ids:
        return set()
    stmt = select(User.id).where(User.id.in_(user_ids), User.erased_at.is_not(None))
    return set((await db.execute(stmt)).scalars())


async def active_overlap_exists(
    db: AsyncSession, *, property_id: UUID, start: date, end: date | None, exclude_id: UUID
) -> bool:
    """Same rule as the `tenancies_no_overlap` constraint (inclusive ranges, NULL end = open)."""
    conditions = [
        Tenancy.property_id == property_id,
        Tenancy.status == "active",
        Tenancy.id != exclude_id,
        or_(Tenancy.end_date.is_(None), Tenancy.end_date >= start),
    ]
    if end is not None:
        conditions.append(Tenancy.start_date <= end)
    return bool((await db.execute(select(exists().where(*conditions)))).scalar_one())


async def mark_active(db: AsyncSession, tenancy_id: UUID, actor: UUID) -> None:
    await update_tenancy(
        db, tenancy_id, {"status": "active", "activated_at": func.now(), "activated_by": actor}
    )


async def mark_ended(db: AsyncSession, tenancy_id: UUID, ended_on: date, reason: str) -> None:
    await update_tenancy(
        db, tenancy_id, {"status": "ended", "ended_on": ended_on, "end_reason": reason}
    )


async def has_other_active_tenancy(
    db: AsyncSession, *, user_id: UUID, exclude_tenancy_id: UUID
) -> bool:
    stmt = select(
        exists().where(
            TenancyTenant.user_id == user_id,
            TenancyTenant.tenancy_id == Tenancy.id,
            Tenancy.status == "active",
            Tenancy.id != exclude_tenancy_id,
        )
    )
    return bool((await db.execute(stmt)).scalar_one())


async def close_open_listings(db: AsyncSession, property_id: UUID) -> list[ClosedListing]:
    """Close the property's draft or published listing (at most one by index)."""
    open_rows = (
        await db.execute(
            select(Listing.id, Listing.slug, Listing.status)
            .where(Listing.property_id == property_id, Listing.status != "closed")
            .with_for_update(of=Listing)
        )
    ).all()
    closed: list[ClosedListing] = []
    for listing_id, slug, status in open_rows:
        await db.execute(
            update(Listing)
            .where(Listing.id == listing_id)
            .values(
                status="closed",
                closed_at=func.now(),
                accepting_applications=False,
                updated_at=func.now(),
            )
        )
        photo_ids = list(
            (
                await db.execute(
                    select(ListingPhoto.id).where(
                        ListingPhoto.listing_id == listing_id, ListingPhoto.status == "ready"
                    )
                )
            ).scalars()
        )
        closed.append(ClosedListing(listing_id, slug, status == "published", photo_ids))
    return closed


async def list_tenancies(
    db: AsyncSession,
    *,
    visible: Select[tuple[UUID]] | None,
    property_id: UUID | None,
    status: str | None,
    limit: int,
    after: tuple[datetime, UUID] | None,
) -> list[TenancyListRow]:
    stmt = (
        select(
            Tenancy.id,
            Tenancy.property_id,
            property_address_expr(),
            Tenancy.status,
            Tenancy.start_date,
            Tenancy.end_date,
            Tenancy.rent_pence,
            Tenancy.rent_frequency,
            lead_tenant_name_expr(Tenancy.id),
            Tenancy.created_at,
        )
        .join(Property, Property.id == Tenancy.property_id)
        .order_by(Tenancy.created_at.desc(), Tenancy.id.desc())
        .limit(limit)
    )
    if visible is not None:
        stmt = stmt.where(Tenancy.id.in_(visible))
    if property_id is not None:
        stmt = stmt.where(Tenancy.property_id == property_id)
    if status is not None:
        stmt = stmt.where(Tenancy.status == status)
    if after:
        stmt = stmt.where(
            tuple_(Tenancy.created_at, Tenancy.id) < tuple_(literal(after[0]), literal(after[1]))
        )
    return [TenancyListRow(*r) for r in await db.execute(stmt)]
```

- [ ] **Step 6: Write the service**

`backend/app/tenancies/service.py`:
```python
import logging
from dataclasses import dataclass, field
from datetime import date, datetime
from uuid import UUID

from sqlalchemy.exc import IntegrityError

from app.access.resources import require_resource, visible_ids
from app.access.service import audit, grant_membership, invite_member, remove_role_membership
from app.auth.deps import Ctx
from app.auth.idp import IdentityProvider
from app.core.display import display_email, display_name
from app.core.errors import BadRequest, Conflict, NotFound
from app.core.media import MediaStore
from app.core.pagination import Page, decode_cursor, encode_cursor
from app.listings.media_keys import SIZES, public_key
from app.properties import repository as property_repo
from app.properties.address import one_line_address
from app.properties.service import get_property_for_update
from app.tenancies import repository as repo
from app.tenancies.schemas import (
    TenancyEndIn,
    TenancyListItem,
    TenancyOut,
    TenancyTenantOut,
    TenancyUpdate,
    TenantIn,
)

log = logging.getLogger(__name__)

KIND = "tenancy"
FROZEN_WHEN_ACTIVE = ("start_date", "end_date", "rent_pence", "rent_frequency")
OVERLAP_MESSAGE = "This tenancy overlaps another active tenancy on the property"


@dataclass(frozen=True)
class TenantSpec:
    user_id: UUID | None
    full_name: str | None  # required when user_id is None
    email: str | None  # required when user_id is None
    is_lead: bool


@dataclass
class ActivationResult:
    """Public photo keys to delete after the commit (listings closed by the activation)."""

    public_keys: list[str] = field(default_factory=list)


def specs_from(tenants: list[TenantIn]) -> list[TenantSpec]:
    return [TenantSpec(t.user_id, t.full_name, t.email, t.is_lead) for t in tenants]


async def _audit(ctx: Ctx, action: str, target_id: UUID, **metadata: object) -> None:
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action=action,
        outcome="allowed",
        target_type=KIND,
        target_id=str(target_id),
        metadata=dict(metadata) or None,
    )


async def _check_tenants(ctx: Ctx, tenants: list[TenantSpec]) -> None:
    if tenants and sum(t.is_lead for t in tenants) != 1:
        raise BadRequest("Choose exactly one lead tenant")
    user_ids = [t.user_id for t in tenants if t.user_id is not None]
    emails = [t.email.lower() for t in tenants if t.user_id is None and t.email]
    if len(user_ids) != len(set(user_ids)) or len(emails) != len(set(emails)):
        raise BadRequest("The same person is listed twice")
    if any(t.user_id is None and not (t.full_name and t.email) for t in tenants):
        raise BadRequest("A new tenant needs a full name and an email address")
    members = await repo.agency_member_ids(ctx.db, ctx.agency_id, user_ids)
    if set(user_ids) - members:
        raise BadRequest("Choose tenants who are members of your agency, or invite them")


async def _insert_tenants(ctx: Ctx, tenancy_id: UUID, tenants: list[TenantSpec]) -> None:
    for t in tenants:
        await repo.insert_tenant(
            ctx.db,
            agency_id=ctx.agency_id,
            tenancy_id=tenancy_id,
            user_id=t.user_id,
            invite_full_name=None if t.user_id else t.full_name,
            invite_email=None if t.user_id else t.email,
            is_lead=t.is_lead,
        )


async def create_draft_tenancy(
    ctx: Ctx,
    *,
    property_id: UUID,
    start_date: date,
    end_date: date | None,
    rent_pence: int,
    rent_frequency: str,
    notice_period_days: int,
    tenants: list[TenantSpec],
    application_id: UUID | None = None,
) -> UUID:
    """Create a draft tenancy with its tenants. Locks the property row; refuses archived ones."""
    prop = await get_property_for_update(ctx, property_id)
    if prop.archived_at is not None:
        raise Conflict("This property is archived")
    if end_date is not None and end_date <= start_date:
        raise BadRequest("The end date must be after the start date")
    await _check_tenants(ctx, tenants)
    tenancy_id = await repo.insert_tenancy(
        ctx.db,
        agency_id=ctx.agency_id,
        values={
            "property_id": property_id,
            "application_id": application_id,
            "start_date": start_date,
            "end_date": end_date,
            "rent_pence": rent_pence,
            "rent_frequency": rent_frequency,
            "notice_period_days": notice_period_days,
        },
    )
    await _insert_tenants(ctx, tenancy_id, tenants)
    await _audit(
        ctx,
        "tenancy.create",
        tenancy_id,
        property_id=str(property_id),
        application_id=str(application_id) if application_id else None,
        tenants=len(tenants),
    )
    return tenancy_id


async def _locked(ctx: Ctx, tenancy_id: UUID) -> repo.TenancyRow:
    """Resolver check, then lock the property and the tenancy (always in that order)."""
    await require_resource(ctx, KIND, tenancy_id)
    row = await repo.get_tenancy(ctx.db, tenancy_id)
    if row is None:  # pragma: no cover - the resolver just saw it in this transaction
        raise NotFound(f"{KIND} not found")
    await get_property_for_update(ctx, row.property_id)
    locked = await repo.get_tenancy(ctx.db, tenancy_id, for_update=True)
    if locked is None:  # pragma: no cover - rows are never deleted
        raise NotFound(f"{KIND} not found")
    return locked


async def update_tenancy(ctx: Ctx, tenancy_id: UUID, body: TenancyUpdate) -> None:
    row = await _locked(ctx, tenancy_id)
    sent = body.model_dump(exclude_unset=True)
    changed = {k: v for k, v in sent.items() if getattr(row, k) != v}
    if not changed:
        return
    if row.status == "ended":
        raise Conflict("This tenancy has ended and cannot be changed")
    frozen = sorted(set(changed) & set(FROZEN_WHEN_ACTIVE))
    if row.status == "active" and frozen:
        raise Conflict(
            "Rent, rent frequency, start date and end date cannot change once a tenancy is "
            "active. End it and create a new tenancy instead."
        )
    start = changed.get("start_date", row.start_date)
    end = changed["end_date"] if "end_date" in changed else row.end_date
    if end is not None and end <= start:
        raise BadRequest("The end date must be after the start date")
    await repo.update_tenancy(ctx.db, tenancy_id, changed)
    await _audit(ctx, "tenancy.update", tenancy_id, fields=sorted(changed))


def _person_key(user_id: UUID | None, email: str | None) -> str:
    return f"user:{user_id}" if user_id else f"email:{(email or '').lower()}"


async def set_tenants(ctx: Ctx, tenancy_id: UUID, tenants: list[TenantSpec]) -> None:
    """Draft: replace the whole list. Active: only the lead may change (same people)."""
    row = await _locked(ctx, tenancy_id)
    if row.status == "ended":
        raise Conflict("This tenancy has ended and cannot be changed")
    if row.status == "draft":
        await _check_tenants(ctx, tenants)
        await repo.delete_tenants(ctx.db, tenancy_id)
        await _insert_tenants(ctx, tenancy_id, tenants)
        await _audit(ctx, "tenancy.update", tenancy_id, fields=["tenants"])
        return
    current = await repo.list_tenants(ctx.db, tenancy_id)
    by_key = {_person_key(t.user_id, t.invite_email): t for t in current}
    wanted = {_person_key(t.user_id, t.email): t for t in tenants}
    if set(by_key) != set(wanted) or sum(t.is_lead for t in tenants) != 1:
        raise Conflict(
            "Only the lead tenant can change on an active tenancy. End it and create a new "
            "tenancy to change who the tenants are."
        )
    new_lead = next(by_key[k] for k, t in wanted.items() if t.is_lead)
    if not new_lead.is_lead:
        await repo.set_lead(ctx.db, tenancy_id, new_lead.id)
        await _audit(ctx, "tenancy.update", tenancy_id, fields=["lead_tenant"])


def _public_keys(closed: list[repo.ClosedListing]) -> list[str]:
    return [
        public_key(c.slug, photo_id, size)
        for c in closed
        if c.was_published
        for photo_id in c.ready_photo_ids
        for size in SIZES
    ]


async def activate(ctx: Ctx, idp: IdentityProvider, tenancy_id: UUID) -> ActivationResult:
    """Validate everything first, then send invites (a refused invite commits its own audit
    row, so no tenancy writes may happen before the invites), then activate."""
    row = await _locked(ctx, tenancy_id)
    if row.status != "draft":
        raise Conflict("Only a draft tenancy can be activated")
    prop = await property_repo.get_property(ctx.db, row.property_id)
    if prop is None or prop.archived_at is not None:
        raise Conflict("This property is archived")
    tenants = await repo.list_tenants(ctx.db, tenancy_id)
    if not tenants or sum(t.is_lead for t in tenants) != 1:
        raise Conflict("Add at least one tenant and choose a lead tenant before activating")
    if any(t.erased for t in tenants):
        raise Conflict("Remove erased people from the tenants before activating")
    if await repo.active_overlap_exists(
        ctx.db,
        property_id=row.property_id,
        start=row.start_date,
        end=row.end_date,
        exclude_id=tenancy_id,
    ):
        raise Conflict(OVERLAP_MESSAGE)

    invited = 0
    seen_users = {t.user_id for t in tenants if t.user_id is not None}
    for t in tenants:
        if t.user_id is not None or t.invite_email is None or t.invite_full_name is None:
            continue
        member = await invite_member(
            ctx, idp, email=t.invite_email, full_name=t.invite_full_name, role_key="tenant"
        )
        invited += 1
        if member.user_id in seen_users:
            # The invited address belongs to someone already listed: keep one row.
            await repo.delete_tenant(ctx.db, t.id)
            if t.is_lead:
                keep = next(x for x in tenants if x.user_id == member.user_id)
                await repo.set_lead(ctx.db, tenancy_id, keep.id)
        else:
            await repo.link_invite(ctx.db, t.id, member.user_id)
            seen_users.add(member.user_id)
    granted = 0
    for t in tenants:
        if t.user_id is not None:
            await grant_membership(
                ctx.db,
                agency_id=ctx.agency_id,
                user_id=t.user_id,
                role_key="tenant",
                invited_by=ctx.user_id,
            )
            granted += 1

    try:
        async with ctx.db.begin_nested():
            await repo.mark_active(ctx.db, tenancy_id, ctx.user_id)
    except IntegrityError as exc:  # pragma: no cover - the locked pre-check above wins
        if "tenancies_no_overlap" in str(exc.orig):
            raise Conflict(OVERLAP_MESSAGE) from exc
        raise
    closed = await repo.close_open_listings(ctx.db, row.property_id)
    for c in closed:
        await audit(
            ctx.db,
            agency_id=ctx.agency_id,
            actor_user_id=ctx.user_id,
            action="listing.close",
            outcome="allowed",
            target_type="listing",
            target_id=str(c.id),
            metadata={"reason": "tenancy_activated", "tenancy_id": str(tenancy_id)},
        )
    await _audit(
        ctx,
        "tenancy.activate",
        tenancy_id,
        invited=invited,
        granted=granted,
        closed_listing_ids=[str(c.id) for c in closed],
    )
    return ActivationResult(public_keys=_public_keys(closed))


async def remove_public_objects(media: MediaStore, keys: list[str]) -> None:
    """After the commit: delete public photo copies. A failure is logged, never raised."""
    for key in keys:
        try:
            await media.delete(key)
        except Exception as exc:  # noqa: BLE001 - best effort; the listing is already closed
            log.error(
                "public photo delete failed",
                extra={"fields": {"key": key, "error_type": type(exc).__name__}},
            )


async def end(ctx: Ctx, tenancy_id: UUID, body: TenancyEndIn) -> None:
    row = await _locked(ctx, tenancy_id)
    if row.status != "active":
        raise Conflict("Only an active tenancy can be ended")
    if body.ended_on < row.start_date:
        raise BadRequest("The end date cannot be before the tenancy started")
    await repo.mark_ended(ctx.db, tenancy_id, body.ended_on, body.end_reason)
    removed: list[str] = []
    for t in await repo.list_tenants(ctx.db, tenancy_id):
        if t.user_id is None:  # pragma: no cover - activation links every invite row
            continue
        if await repo.has_other_active_tenancy(
            ctx.db, user_id=t.user_id, exclude_tenancy_id=tenancy_id
        ):
            continue
        if await remove_role_membership(
            ctx.db, agency_id=ctx.agency_id, user_id=t.user_id, role_key="tenant"
        ):
            removed.append(str(t.user_id))
    await _audit(
        ctx,
        "tenancy.end",
        tenancy_id,
        end_reason=body.end_reason,
        removed_tenant_memberships=removed,
    )


def _tenant_out(ctx: Ctx, t: repo.TenantRow) -> TenancyTenantOut:
    show_email = ctx.has("tenancies.manage")
    if t.user_id is None:
        name = display_name(t.invite_full_name, erased=t.erased)
        email = display_email(t.invite_email, erased=t.erased)
    else:
        name = display_name(t.user_full_name, erased=t.erased)
        email = display_email(t.user_email, erased=t.erased)
    return TenancyTenantOut(
        id=t.id,
        user_id=t.user_id,
        full_name=name,
        email=email if show_email else None,
        is_lead=t.is_lead,
        pending_invite=t.user_id is None,
    )


async def get_tenancy_detail(ctx: Ctx, tenancy_id: UUID) -> TenancyOut:
    await require_resource(ctx, KIND, tenancy_id)
    row = await repo.get_tenancy(ctx.db, tenancy_id)
    prop = await property_repo.get_property(ctx.db, row.property_id) if row else None
    if row is None or prop is None:  # pragma: no cover - the resolver just saw it
        raise NotFound(f"{KIND} not found")
    landlords = await property_repo.list_landlords(ctx.db, row.property_id)
    return TenancyOut(
        id=row.id,
        property_id=row.property_id,
        property_address=one_line_address(
            prop.address_line1, prop.address_line2, prop.town, prop.postcode
        ),
        property_type=prop.property_type,
        jurisdiction=prop.jurisdiction,
        application_id=row.application_id,
        status=row.status,
        start_date=row.start_date,
        end_date=row.end_date,
        rent_pence=row.rent_pence,
        rent_frequency=row.rent_frequency,
        notice_period_days=row.notice_period_days,
        ended_on=row.ended_on,
        end_reason=row.end_reason,
        tenants=[_tenant_out(ctx, t) for t in await repo.list_tenants(ctx.db, tenancy_id)],
        landlord_names=[display_name(lo.full_name, erased=lo.erased) for lo in landlords],
        agency_name=ctx.agency_name,
        can_manage=ctx.has("tenancies.manage"),
    )


def _cursor(cursor: str | None) -> tuple[datetime, UUID] | None:
    if not cursor:
        return None
    ts, id_ = decode_cursor(cursor)
    try:
        return ts, UUID(id_)
    except ValueError as exc:
        raise BadRequest("invalid cursor") from exc


async def list_tenancies(
    ctx: Ctx,
    *,
    property_id: UUID | None,
    status: str | None,
    limit: int,
    cursor: str | None,
) -> Page[TenancyListItem]:
    rows = await repo.list_tenancies(
        ctx.db,
        visible=visible_ids(ctx, KIND),
        property_id=property_id,
        status=status,
        limit=limit + 1,
        after=_cursor(cursor),
    )
    more = len(rows) > limit
    rows = rows[:limit]
    next_cursor = encode_cursor(rows[-1].created_at, str(rows[-1].id)) if more else None
    items = [
        TenancyListItem(
            id=r.id,
            property_id=r.property_id,
            property_address=r.property_address,
            status=r.status,
            start_date=r.start_date,
            end_date=r.end_date,
            rent_pence=r.rent_pence,
            rent_frequency=r.rent_frequency,
            lead_tenant_name=r.lead_tenant_name,
        )
        for r in rows
    ]
    return Page[TenancyListItem](items=items, next_cursor=next_cursor)
```

- [ ] **Step 7: Write the resolver**

`backend/app/tenancies/resolver.py`:
```python
from uuid import UUID

from sqlalchemy import Select, or_, select

from app.auth.deps import Ctx
from app.properties.models import PropertyLandlord
from app.tenancies.models import Tenancy, TenancyTenant


class TenancyResolver:
    """Agency-wide for `tenancies.manage`; otherwise tenancies the caller is a tenant of, plus
    tenancies of properties the caller is a landlord of."""

    def visible_ids(self, ctx: Ctx) -> Select[tuple[UUID]] | None:
        if ctx.has("tenancies.manage"):
            return None
        as_tenant = select(TenancyTenant.tenancy_id).where(TenancyTenant.user_id == ctx.user_id)
        as_landlord = select(PropertyLandlord.property_id).where(
            PropertyLandlord.user_id == ctx.user_id
        )
        return select(Tenancy.id).where(
            or_(Tenancy.id.in_(as_tenant), Tenancy.property_id.in_(as_landlord))
        )

    async def can_see(self, ctx: Ctx, resource_id: UUID) -> bool:
        stmt = select(Tenancy.id).where(Tenancy.id == resource_id)
        ids = self.visible_ids(ctx)
        if ids is not None:
            stmt = stmt.where(Tenancy.id.in_(ids))
        return (await ctx.db.execute(stmt)).first() is not None
```

- [ ] **Step 8: Write the router**

`backend/app/tenancies/router.py`:
```python
from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.auth.deps import Ctx, require
from app.core.pagination import DEFAULT_LIMIT, Page, clamp_limit
from app.core.ratelimit import rate_limit
from app.properties.schemas import TenancyStatus
from app.tenancies import service
from app.tenancies.schemas import (
    TenancyEndIn,
    TenancyIn,
    TenancyListItem,
    TenancyOut,
    TenancyUpdate,
    TenantsIn,
)

router = APIRouter(prefix="/api/v1/tenancies", tags=["tenancies"])
# Activation may send Cognito invites to tenants without an account.
_invite_limit = Depends(rate_limit("invite", "rate_limit_invite_per_minute"))


@router.get("", response_model=Page[TenancyListItem])
async def list_tenancies(
    property_id: UUID | None = None,
    status: TenancyStatus | None = None,
    limit: int = DEFAULT_LIMIT,
    cursor: str | None = None,
    ctx: Ctx = Depends(require("tenancies.view")),
) -> Page[TenancyListItem]:
    return await service.list_tenancies(
        ctx, property_id=property_id, status=status, limit=clamp_limit(limit), cursor=cursor
    )


@router.post("", response_model=TenancyOut, status_code=201)
async def create_tenancy(
    body: TenancyIn, ctx: Ctx = Depends(require("tenancies.manage"))
) -> TenancyOut:
    tenancy_id = await service.create_draft_tenancy(
        ctx,
        property_id=body.property_id,
        start_date=body.start_date,
        end_date=body.end_date,
        rent_pence=body.rent_pence,
        rent_frequency=body.rent_frequency,
        notice_period_days=body.notice_period_days,
        tenants=service.specs_from(body.tenants),
    )
    out = await service.get_tenancy_detail(ctx, tenancy_id)
    await ctx.db.commit()
    return out


@router.get("/{tenancy_id}", response_model=TenancyOut)
async def get_tenancy(
    tenancy_id: UUID, ctx: Ctx = Depends(require("tenancies.view"))
) -> TenancyOut:
    return await service.get_tenancy_detail(ctx, tenancy_id)


@router.patch("/{tenancy_id}", response_model=TenancyOut)
async def update_tenancy(
    tenancy_id: UUID, body: TenancyUpdate, ctx: Ctx = Depends(require("tenancies.manage"))
) -> TenancyOut:
    await service.update_tenancy(ctx, tenancy_id, body)
    out = await service.get_tenancy_detail(ctx, tenancy_id)
    await ctx.db.commit()
    return out


@router.put("/{tenancy_id}/tenants", response_model=TenancyOut)
async def set_tenants(
    tenancy_id: UUID, body: TenantsIn, ctx: Ctx = Depends(require("tenancies.manage"))
) -> TenancyOut:
    await service.set_tenants(ctx, tenancy_id, service.specs_from(body.tenants))
    out = await service.get_tenancy_detail(ctx, tenancy_id)
    await ctx.db.commit()
    return out


@router.post("/{tenancy_id}/activate", response_model=TenancyOut, dependencies=[_invite_limit])
async def activate_tenancy(
    tenancy_id: UUID, request: Request, ctx: Ctx = Depends(require("tenancies.manage"))
) -> TenancyOut:
    result = await service.activate(ctx, request.app.state.idp, tenancy_id)
    out = await service.get_tenancy_detail(ctx, tenancy_id)
    await ctx.db.commit()
    await service.remove_public_objects(request.app.state.media, result.public_keys)
    return out


@router.post("/{tenancy_id}/end", response_model=TenancyOut)
async def end_tenancy(
    tenancy_id: UUID, body: TenancyEndIn, ctx: Ctx = Depends(require("tenancies.manage"))
) -> TenancyOut:
    await service.end(ctx, tenancy_id, body)
    out = await service.get_tenancy_detail(ctx, tenancy_id)
    await ctx.db.commit()
    return out
```

- [ ] **Step 9: Register the router and the `tenancy` resolver**

`backend/app/main.py` (apply these insertions; each anchor line is unique in the file):

Immediately after the line `from app.properties.router import router as properties_router` insert:
```python
from app.tenancies.resolver import TenancyResolver
from app.tenancies.router import router as tenancies_router
```

Immediately after the line `    register_resolver("property", PropertyResolver())` insert:
```python
    app.include_router(tenancies_router)
    register_resolver("tenancy", TenancyResolver())
```

- [ ] **Step 10: Run the tests to verify they pass**

Run: `cd backend && uv run pytest -q tests/integration/test_tenancies_api.py`
Expected: 23 passed.

- [ ] **Step 11: Lint and type-check**

Run: `cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app`
Expected: no findings; `Success: no issues found`.

- [ ] **Step 12: Commit**

```bash
git add backend/tests/integration/test_tenancies_api.py backend/app/properties/address.py backend/app/tenancies/schemas.py backend/app/tenancies/repository.py backend/app/tenancies/service.py backend/app/tenancies/resolver.py backend/app/tenancies/router.py backend/app/main.py
git commit -m "feat(backend): tenancies API with drafts, tenants, activation, ending and per-record access

Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task B9: Listings module - CRUD, photos, publish/close, public payload, `listing` resolver

**Depends on:** B3, B6, B7 (wave 4).

**Files:**
- Create: `backend/app/listings/schemas.py`, `backend/app/listings/repository.py`, `backend/app/listings/service.py`, `backend/app/listings/resolver.py`, `backend/app/listings/router.py`, `backend/app/listings/public_router.py`
- Modify: `backend/tests/conftest.py`, `backend/app/properties/address.py`, `backend/app/core/config.py`, `backend/app/properties/service.py`, `backend/app/main.py`
- Test: `backend/tests/integration/test_listings_api.py`, `backend/tests/integration/test_listing_photos_api.py`, `backend/tests/integration/test_public_listings_api.py`

**Interfaces:**
- Consumes: `get_property_for_update`, `properties.repository.get_property` (B7); `Listing`, `ListingPhoto`, `MAX_PHOTOS_PER_LISTING`, SQL function `published_listing_agency(text)` (B3); `register_resolver`, `require_resource`, `filter_visible` (B4); `MediaStore`, `MediaNotFound`, `get_media`, `process_image`, `InvalidImage`, `MAX_UPLOAD_BYTES`, `ALLOWED_CONTENT_TYPES`, `upload_key`, `private_key`, `public_key`, `public_url`, `SIZES` (B6); `audit`, `require`, `Ctx`, `rate_limit`, `ProblemError`, `Page` (Foundation).
- Produces:
  - Routes in the table below.
  - Setting `rate_limit_public_per_minute` (default 60, per client IP) and `listings.repository.has_published_listing` (used by `archive_property`).
  - `InvalidPhoto` problem (422, type `invalid-photo`, title "Photo not accepted").
  - Resolver `"listing"`: agency-wide with `listings.manage` (clarification 4).
  - Audit actions `listing.create`, `listing.update` (`fields`), `listing.publish` (`photos`), `listing.close` (`previous_status`), `listing.photo_add`, `listing.photo_remove` (`photo_id`).
  - Module names (signatures as in the code below):
    - `app.listings.schemas`: `MAX_RENT_PENCE`, `ListingIn`, `ListingUpdate`, `PhotoOut`, `ListingOut`, `PresignedPostOut`, `PhotoUploadOut`, `PhotoOrderIn`, `PublicAgency`, `PublicPhoto`, `PublicListingOut`
    - `app.listings.repository`: `ListingRow`, `PhotoRow`, `PublicListingRow`, `async get_listing(db: AsyncSession, listing_id: UUID, *, for_update: bool=False) -> ListingRow | None`, `async insert_listing(db: AsyncSession, *, agency_id: UUID, property_id: UUID, slug: str, values: dict[str, Any]) -> UUID`, `async update_listing(db: AsyncSession, listing_id: UUID, values: dict[str, Any]) -> None`, `async has_open_listing(db: AsyncSession, property_id: UUID) -> bool`, `async has_published_listing(db: AsyncSession, property_id: UUID) -> bool`, `async vacant_on(db: AsyncSession, property_id: UUID, day: date) -> bool`, `async list_listings(db: AsyncSession, *, visible: Select[tuple[UUID]] | None, property_id: UUID | None, status: str | None, limit: int, after: tuple[datetime, UUID] | None) -> list[ListingRow]`, `async list_photos(db: AsyncSession, listing_ids: list[UUID]) -> list[PhotoRow]`, `async get_photo(db: AsyncSession, listing_id: UUID, photo_id: UUID, *, for_update: bool=False) -> PhotoRow | None`, `async count_live_photos(db: AsyncSession, listing_id: UUID) -> int`, `async insert_photo(db: AsyncSession, *, agency_id: UUID, listing_id: UUID) -> UUID`, `async set_photo_ready(db: AsyncSession, photo_id: UUID, width: int, height: int) -> None`, `async set_photo_rejected(db: AsyncSession, photo_id: UUID) -> None`, `async set_photo_position(db: AsyncSession, photo_id: UUID, position: int) -> None`, `async delete_photo(db: AsyncSession, photo_id: UUID) -> None`, `async published_listing_agency(db: AsyncSession, slug: str) -> UUID | None`, `async get_public_listing(db: AsyncSession, slug: str) -> PublicListingRow | None`
    - `app.listings.service`: `KIND`, `SLUG_ALPHABET`, `SLUG_LENGTH`, `WEBP`, `InvalidPhoto`, `new_slug() -> str`, `postcode_district(postcode: str) -> str`, `async create_listing(ctx: Ctx, property_id: UUID, body: ListingIn) -> UUID`, `async update_listing(ctx: Ctx, listing_id: UUID, body: ListingUpdate) -> None`, `public_keys_for(slug: str, photo_ids: list[UUID]) -> list[str]`, `async publish(ctx: Ctx, media: MediaStore, listing_id: UUID) -> None`, `async close(ctx: Ctx, listing_id: UUID) -> list[str]`, `async start_photo_upload(ctx: Ctx, media: MediaStore, listing_id: UUID) -> PhotoUploadOut`, `async complete_photo(ctx: Ctx, media: MediaStore, listing_id: UUID, photo_id: UUID) -> PhotoOut`, `async reorder_photos(ctx: Ctx, listing_id: UUID, photo_ids: list[UUID]) -> None`, `async delete_photo(ctx: Ctx, listing_id: UUID, photo_id: UUID) -> list[str]`, `async delete_objects(media: MediaStore, keys: list[str]) -> None`, `async get_listing_detail(ctx: Ctx, media: MediaStore, listing_id: UUID) -> ListingOut`, `async list_listings(ctx: Ctx, media: MediaStore, *, property_id: UUID | None, status: str | None, limit: int, cursor: str | None) -> Page[ListingOut]`, `to_public(row: repo.PublicListingRow, photos: list[repo.PhotoRow], base_url: str) -> PublicListingOut`
    - `app.listings.resolver`: `ListingResolver`
    - `app.listings.router`: `async list_listings(property_id: UUID | None=None, status: ListingStatus | None=None, limit: int=DEFAULT_LIMIT, cursor: str | None=None, ctx: Ctx=Depends(_manage), media: MediaStore=Depends(_media)) -> Page[ListingOut]`, `async create_listing(property_id: UUID, body: ListingIn, ctx: Ctx=Depends(_manage), media: MediaStore=Depends(_media)) -> ListingOut`, `async get_listing(listing_id: UUID, ctx: Ctx=Depends(_manage), media: MediaStore=Depends(_media)) -> ListingOut`, `async update_listing(listing_id: UUID, body: ListingUpdate, ctx: Ctx=Depends(_manage), media: MediaStore=Depends(_media)) -> ListingOut`, `async publish_listing(listing_id: UUID, ctx: Ctx=Depends(_manage), media: MediaStore=Depends(get_media)) -> ListingOut`, `async close_listing(listing_id: UUID, ctx: Ctx=Depends(_manage), media: MediaStore=Depends(_media)) -> ListingOut`, `async start_photo_upload(listing_id: UUID, ctx: Ctx=Depends(_manage), media: MediaStore=Depends(get_media)) -> PhotoUploadOut`, `async complete_photo(listing_id: UUID, photo_id: UUID, ctx: Ctx=Depends(_manage), media: MediaStore=Depends(get_media)) -> PhotoOut`, `async reorder_photos(listing_id: UUID, body: PhotoOrderIn, ctx: Ctx=Depends(_manage), media: MediaStore=Depends(_media)) -> ListingOut`, `async delete_photo(listing_id: UUID, photo_id: UUID, ctx: Ctx=Depends(_manage), media: MediaStore=Depends(_media)) -> Response`
    - `app.listings.public_router`: `SLUG`, `CACHE_CONTROL`, `async get_public_listing(slug: str, request: Request, response: Response, db: AsyncSession=Depends(get_db)) -> PublicListingOut`

| Method | Path | Permission | Response |
|---|---|---|---|
| GET | `/api/v1/listings?property_id=&status=&limit=&cursor=` | `listings.manage` | `Page[ListingOut]` |
| POST | `/api/v1/properties/{property_id}/listing` | `listings.manage` | 201 `ListingOut` |
| GET | `/api/v1/listings/{listing_id}` | `listings.manage` | `ListingOut` |
| PATCH | `/api/v1/listings/{listing_id}` | `listings.manage` | `ListingOut` |
| POST | `/api/v1/listings/{listing_id}/publish` | `listings.manage` | `ListingOut` |
| POST | `/api/v1/listings/{listing_id}/close` | `listings.manage` | `ListingOut` |
| POST | `/api/v1/listings/{listing_id}/photos` | `listings.manage` | 201 `PhotoUploadOut` |
| POST | `/api/v1/listings/{listing_id}/photos/{photo_id}/complete` | `listings.manage` | `PhotoOut` (422 `invalid-photo`) |
| PUT | `/api/v1/listings/{listing_id}/photos/order` | `listings.manage` | `ListingOut` |
| DELETE | `/api/v1/listings/{listing_id}/photos/{photo_id}` | `listings.manage` | 204 |
| GET | `/api/v1/public/listings/{slug}` | none (public rate limit) | `PublicListingOut`, `Cache-Control: public, max-age=60` |

Rules implemented here. One open (draft or published) listing per property, none on an archived property (409). Slugs are 12 random letters and digits. A closed listing is read-only. Publishing needs a draft, a non-archived property, at least one ready photo and a property that is vacant on `available_from` (no active tenancy covering that day); the same vacancy rule applies when a published listing's `available_from` changes. Photo upload: `POST .../photos` creates a pending row (20 per listing, rejected photos excluded) and returns a presigned POST for `uploads/{agency}/{photo}`; `complete` reads the upload, runs `process_image` in a worker thread, stores both WebP sizes under the private prefix, deletes the upload and marks the photo ready; when the listing is already published it also copies both sizes to the public prefix. A missing upload (`MediaNotFound`) or an image Pillow refuses marks the photo rejected (committed) and answers 422 `invalid-photo`, so the client uploads again. Publishing copies every ready photo to `public/{slug}/...` before the commit; closing, deleting a photo and tenancy activation delete the public copies after the commit (best effort, logged on failure). A published listing cannot lose its last ready photo (409). Reordering must list every non-rejected photo exactly once (400); rejected photos keep later positions. The public endpoint answers 404 for a malformed slug, an unknown slug and any listing that is not published, finds the agency through the `SECURITY DEFINER` function, then reads under that agency's scope; its payload is exactly `PublicListingOut` (no address, no ids, no landlord). Archiving a property with a published listing is refused (409).

- [ ] **Step 1: Write the failing tests**

`backend/tests/integration/test_listings_api.py`:
```python
from datetime import date, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import bearer_for_role, login_with_role
from tests.factories import (
    audit_rows,
    create_agency,
    create_landlord_link,
    create_listing,
    create_listing_photo,
    create_property,
    create_tenancy,
    random_slug,
)
from tests.fakes import FakeIdentityProvider, FakeMediaStore
from tests.oidc_fakes import FakeCognito, FakeIssuer

pytestmark = pytest.mark.integration
AVAILABLE = date(2027, 1, 15)


@pytest.fixture
async def staff(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> dict[str, Any]:
    me = await login_with_role(client, cognito, idp, migrator_engine, "agency_staff")
    me["h"] = {"X-CSRF-Token": me["csrf"]}
    return me


def _body(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "headline": "Bright two-bed flat near the river",
        "description": "A bright flat with a balcony.",
        "area_label": "Canary Wharf",
        "rent_pence": 145000,
        "rent_frequency": "monthly",
        "available_from": AVAILABLE.isoformat(),
        "accepting_applications": True,
    }
    body.update(overrides)
    return body


async def _status(engine: AsyncEngine, listing: UUID) -> str:
    async with engine.connect() as conn:
        status: str = (
            await conn.execute(text("SELECT status FROM listings WHERE id = :l"), {"l": listing})
        ).scalar_one()
    return status


async def test_create_get_and_update(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    agency = staff["agency"]
    prop = await create_property(migrator_engine, agency, address_line1="15 Alder Court")
    r = await client.post(f"/api/v1/properties/{prop}/listing", headers=staff["h"], json=_body())
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == "draft" and body["photos"] == []
    assert len(body["slug"]) == 12 and body["slug"].isalnum()
    assert body["apply_path"] == f"/apply/{body['slug']}"
    assert body["property_address"] == "15 Alder Court, London E14 5AB"
    created = (await audit_rows(migrator_engine, agency, "listing.create"))[-1]
    assert created["metadata"] == {"property_id": str(prop)}

    r = await client.patch(
        f"/api/v1/listings/{body['id']}",
        headers=staff["h"],
        json={"headline": "  New headline  ", "rent_pence": 150000},
    )
    assert r.status_code == 200, r.text
    assert (r.json()["headline"], r.json()["rent_pence"]) == ("New headline", 150000)
    upd = (await audit_rows(migrator_engine, agency, "listing.update"))[-1]
    assert upd["metadata"] == {"fields": ["headline", "rent_pence"]}
    assert (await client.get(f"/api/v1/listings/{body['id']}")).json()["headline"] == "New headline"
    bad = await client.patch(
        f"/api/v1/listings/{body['id']}", headers=staff["h"], json={"headline": None}
    )
    assert bad.status_code == 422


@pytest.mark.parametrize("case", ["open_listing", "archived", "too_long", "zero_rent"])
async def test_create_refusals(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine, case: str
) -> None:
    agency = staff["agency"]
    prop = await create_property(migrator_engine, agency, archived=case == "archived")
    body = _body()
    if case == "open_listing":
        await create_listing(migrator_engine, agency, prop)
    elif case == "too_long":
        body["headline"] = "x" * 121
    elif case == "zero_rent":
        body["rent_pence"] = 0
    r = await client.post(f"/api/v1/properties/{prop}/listing", headers=staff["h"], json=body)
    expected = {"open_listing": 409, "archived": 409, "too_long": 422, "zero_rent": 422}[case]
    assert r.status_code == expected


async def test_publish_requires_photo_and_vacancy_and_copies_to_public(
    client: AsyncClient,
    staff: dict[str, Any],
    migrator_engine: AsyncEngine,
    media: FakeMediaStore,
) -> None:
    agency = staff["agency"]
    prop = await create_property(migrator_engine, agency)
    slug = random_slug()
    listing = await create_listing(
        migrator_engine, agency, prop, slug=slug, available_from=AVAILABLE
    )
    no_photo = await client.post(f"/api/v1/listings/{listing}/publish", headers=staff["h"])
    assert no_photo.status_code == 409 and "photo" in no_photo.json()["detail"]
    await create_listing_photo(migrator_engine, agency, listing, status="pending")
    still = await client.post(f"/api/v1/listings/{listing}/publish", headers=staff["h"])
    assert still.status_code == 409  # pending photos do not count
    photo = await create_listing_photo(migrator_engine, agency, listing, position=1)
    for size in ("large", "thumb"):
        await media.put(f"private/{agency}/{listing}/{photo}/{size}.webp", b"img", "image/webp")

    # An active tenancy covering the available-from date blocks publishing...
    tenancy_end = AVAILABLE + timedelta(days=10)
    await create_tenancy(
        migrator_engine,
        agency,
        prop,
        status="active",
        start_date=date(2026, 1, 1),
        end_date=tenancy_end,
    )
    let = await client.post(f"/api/v1/listings/{listing}/publish", headers=staff["h"])
    assert let.status_code == 409 and "let" in let.json()["detail"]
    # ...but one ending before it does not.
    await client.patch(
        f"/api/v1/listings/{listing}",
        headers=staff["h"],
        json={"available_from": (tenancy_end + timedelta(days=1)).isoformat()},
    )
    r = await client.post(f"/api/v1/listings/{listing}/publish", headers=staff["h"])
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "published" and r.json()["published_at"]
    assert media.keys("public/") == {
        f"public/{slug}/{photo}/large.webp",
        f"public/{slug}/{photo}/thumb.webp",
    }
    pub = (await audit_rows(migrator_engine, agency, "listing.publish"))[-1]
    assert pub["metadata"] == {"photos": 1}
    again = await client.post(f"/api/v1/listings/{listing}/publish", headers=staff["h"])
    assert again.status_code == 409
    # Moving a published listing onto a let date is refused.
    moved = await client.patch(
        f"/api/v1/listings/{listing}",
        headers=staff["h"],
        json={"available_from": AVAILABLE.isoformat()},
    )
    assert moved.status_code == 409


async def test_close_removes_public_copies_and_blocks_changes(
    client: AsyncClient,
    staff: dict[str, Any],
    migrator_engine: AsyncEngine,
    media: FakeMediaStore,
) -> None:
    agency = staff["agency"]
    prop = await create_property(migrator_engine, agency)
    slug = random_slug()
    listing = await create_listing(migrator_engine, agency, prop, status="published", slug=slug)
    photo = await create_listing_photo(migrator_engine, agency, listing)
    for size in ("large", "thumb"):
        await media.put(f"public/{slug}/{photo}/{size}.webp", b"img", "image/webp")
        await media.put(f"private/{agency}/{listing}/{photo}/{size}.webp", b"img", "image/webp")
    r = await client.post(f"/api/v1/listings/{listing}/close", headers=staff["h"])
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "closed" and r.json()["accepting_applications"] is False
    assert media.keys("public/") == set()
    assert len(media.keys("private/")) == 2  # private copies stay for the record
    closed = (await audit_rows(migrator_engine, agency, "listing.close"))[-1]
    assert closed["metadata"] == {"previous_status": "published"}
    assert (
        await client.post(f"/api/v1/listings/{listing}/close", headers=staff["h"])
    ).status_code == 409
    assert (
        await client.post(f"/api/v1/listings/{listing}/publish", headers=staff["h"])
    ).status_code == 409
    patch = await client.patch(
        f"/api/v1/listings/{listing}", headers=staff["h"], json={"headline": "x"}
    )
    assert patch.status_code == 409
    # A new listing can now be created for the property.
    new = await client.post(f"/api/v1/properties/{prop}/listing", headers=staff["h"], json=_body())
    assert new.status_code == 201


async def test_archive_refused_while_a_listing_is_published(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    agency = staff["agency"]
    prop = await create_property(migrator_engine, agency)
    listing = await create_listing(migrator_engine, agency, prop, status="published")
    r = await client.post(f"/api/v1/properties/{prop}/archive", headers=staff["h"])
    assert r.status_code == 409 and "listing" in r.json()["detail"]
    await client.post(f"/api/v1/listings/{listing}/close", headers=staff["h"])
    assert (
        await client.post(f"/api/v1/properties/{prop}/archive", headers=staff["h"])
    ).status_code == 200


async def test_list_filters_and_paging(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    agency = staff["agency"]
    prop = await create_property(migrator_engine, agency)
    closed = [
        await create_listing(migrator_engine, agency, prop, status="closed") for _ in range(2)
    ]
    open_ = await create_listing(migrator_engine, agency, prop)
    await create_listing_photo(migrator_engine, agency, open_)
    page = (await client.get(f"/api/v1/listings?property_id={prop}&limit=2")).json()
    assert len(page["items"]) == 2 and page["next_cursor"]
    rest = (
        await client.get(
            f"/api/v1/listings?property_id={prop}&limit=2&cursor={page['next_cursor']}"
        )
    ).json()
    ids = {i["id"] for i in page["items"] + rest["items"]}
    assert ids == {str(open_), *map(str, closed)}
    drafts = (await client.get(f"/api/v1/listings?property_id={prop}&status=draft")).json()["items"]
    assert [d["id"] for d in drafts] == [str(open_)]
    photo = drafts[0]["photos"][0]
    assert photo["status"] == "ready" and photo["thumb_url"].startswith(
        "https://media.test/get/private/"
    )


async def test_roles_without_listings_manage_are_denied_and_audited(
    client: AsyncClient,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    landlord = await bearer_for_role(issuer, idp, migrator_engine, "landlord")
    agency = landlord["agency"]
    prop = await create_property(migrator_engine, agency)
    await create_landlord_link(migrator_engine, agency, prop, landlord["user"])
    listing = await create_listing(migrator_engine, agency, prop)
    h = landlord["headers"]
    assert (await client.get("/api/v1/listings", headers=h)).status_code == 403
    assert (await client.get(f"/api/v1/listings/{listing}", headers=h)).status_code == 403
    r = await client.post(f"/api/v1/properties/{prop}/listing", headers=h, json=_body())
    assert r.status_code == 403
    denied = await audit_rows(migrator_engine, agency, "permission.listings.manage")
    assert len(denied) == 3 and {d["outcome"] for d in denied} == {"denied"}


async def test_other_agency_listing_is_not_found_and_unchanged(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    other = await create_agency(migrator_engine)
    prop = await create_property(migrator_engine, other)
    listing = await create_listing(migrator_engine, other, prop)
    photo = await create_listing_photo(migrator_engine, other, listing)
    h = staff["h"]
    responses = [
        await client.get(f"/api/v1/listings/{listing}"),
        await client.patch(f"/api/v1/listings/{listing}", headers=h, json={"headline": "x"}),
        await client.post(f"/api/v1/listings/{listing}/publish", headers=h),
        await client.post(f"/api/v1/listings/{listing}/close", headers=h),
        await client.post(f"/api/v1/listings/{listing}/photos", headers=h),
        await client.post(f"/api/v1/listings/{listing}/photos/{photo}/complete", headers=h),
        await client.put(
            f"/api/v1/listings/{listing}/photos/order", headers=h, json={"photo_ids": [str(photo)]}
        ),
        await client.delete(f"/api/v1/listings/{listing}/photos/{photo}", headers=h),
        await client.post(f"/api/v1/properties/{prop}/listing", headers=h, json=_body()),
        await client.get(f"/api/v1/listings/{uuid4()}"),
    ]
    assert [r.status_code for r in responses] == [404] * len(responses)
    listed = (await client.get(f"/api/v1/listings?property_id={prop}")).json()["items"]
    assert listed == []
    assert await _status(migrator_engine, listing) == "draft"


async def test_bearer_staff_creates_and_lists(
    client: AsyncClient,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    staff = await bearer_for_role(issuer, idp, migrator_engine, "agency_admin")
    prop = await create_property(migrator_engine, staff["agency"])
    r = await client.post(
        f"/api/v1/properties/{prop}/listing", headers=staff["headers"], json=_body()
    )
    assert r.status_code == 201
    items = (await client.get("/api/v1/listings", headers=staff["headers"])).json()["items"]
    assert [i["id"] for i in items] == [r.json()["id"]]
```

`backend/tests/integration/test_listing_photos_api.py`:
```python
from io import BytesIO
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from PIL import Image
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.images import ALLOWED_CONTENT_TYPES, MAX_UPLOAD_BYTES
from tests.auth_helpers import login_with_role
from tests.factories import (
    audit_rows,
    create_listing,
    create_listing_photo,
    create_property,
    random_slug,
)
from tests.fakes import FakeIdentityProvider, FakeMediaStore
from tests.image_factory import has_gps, image_bytes, jpeg_with_gps_and_orientation
from tests.oidc_fakes import FakeCognito

pytestmark = pytest.mark.integration


@pytest.fixture
async def staff(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> dict[str, Any]:
    me = await login_with_role(client, cognito, idp, migrator_engine, "agency_staff")
    me["h"] = {"X-CSRF-Token": me["csrf"]}
    return me


async def _listing(engine: AsyncEngine, agency: UUID, **kw: Any) -> UUID:
    return await create_listing(engine, agency, await create_property(engine, agency), **kw)


async def _photo_status(engine: AsyncEngine, photo: UUID) -> str | None:
    async with engine.connect() as conn:
        status: str | None = (
            await conn.execute(
                text("SELECT status FROM listing_photos WHERE id = :p"), {"p": photo}
            )
        ).scalar_one_or_none()
    return status


async def _start(client: AsyncClient, staff: dict[str, Any], listing: UUID) -> dict[str, Any]:
    r = await client.post(f"/api/v1/listings/{listing}/photos", headers=staff["h"])
    assert r.status_code == 201, r.text
    body: dict[str, Any] = r.json()
    return body


async def test_upload_pipeline_strips_metadata_and_keeps_keys_server_side(
    client: AsyncClient,
    staff: dict[str, Any],
    migrator_engine: AsyncEngine,
    media: FakeMediaStore,
) -> None:
    agency = staff["agency"]
    listing = await _listing(migrator_engine, agency)
    start = await _start(client, staff, listing)
    photo = start["photo_id"]
    key = f"uploads/{agency}/{photo}"
    assert start["upload"]["fields"]["key"] == key
    assert media.posts == [(key, MAX_UPLOAD_BYTES, ALLOWED_CONTENT_TYPES, 300)]

    await media.put(key, jpeg_with_gps_and_orientation(200, 100), "image/jpeg")
    r = await client.post(f"/api/v1/listings/{listing}/photos/{photo}/complete", headers=staff["h"])
    assert r.status_code == 200, r.text
    out = r.json()
    # Orientation 6 rotates the 200x100 image to 100x200.
    assert (out["status"], out["width"], out["height"]) == ("ready", 100, 200)
    assert out["thumb_url"].startswith(
        f"https://media.test/get/private/{agency}/{listing}/{photo}/"
    )
    assert media.keys() == {
        f"private/{agency}/{listing}/{photo}/large.webp",
        f"private/{agency}/{listing}/{photo}/thumb.webp",
    }
    large = media.objects[f"private/{agency}/{listing}/{photo}/large.webp"]
    assert large[1] == "image/webp" and not has_gps(large[0])
    with Image.open(BytesIO(large[0])) as im:
        assert im.format == "WEBP" and not im.getexif()
    added = (await audit_rows(migrator_engine, agency, "listing.photo_add"))[-1]
    assert added["metadata"] == {"photo_id": photo}
    again = await client.post(
        f"/api/v1/listings/{listing}/photos/{photo}/complete", headers=staff["h"]
    )
    assert again.status_code == 409


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        (b"%PDF-1.4 not an image", "JPEG, PNG or WebP"),
        # 48 megapixels: over the 40 MP decompression-bomb limit.
        (image_bytes(8000, 6000, fmt="PNG", mode="1"), "JPEG, PNG or WebP"),
        (None, "Upload it again"),
    ],
    ids=["not_an_image", "too_many_pixels", "never_uploaded"],
)
async def test_invalid_or_missing_upload_is_rejected_with_422(
    client: AsyncClient,
    staff: dict[str, Any],
    migrator_engine: AsyncEngine,
    media: FakeMediaStore,
    payload: bytes | None,
    message: str,
) -> None:
    agency = staff["agency"]
    listing = await _listing(migrator_engine, agency)
    photo = (await _start(client, staff, listing))["photo_id"]
    if payload is not None:
        await media.put(f"uploads/{agency}/{photo}", payload, "image/png")
    r = await client.post(f"/api/v1/listings/{listing}/photos/{photo}/complete", headers=staff["h"])
    assert r.status_code == 422
    assert r.json()["type"] == "invalid-photo" and message in r.json()["detail"]
    assert await _photo_status(migrator_engine, UUID(photo)) == "rejected"
    assert media.keys() == set()


async def test_photo_completed_on_a_published_listing_goes_public(
    client: AsyncClient,
    staff: dict[str, Any],
    migrator_engine: AsyncEngine,
    media: FakeMediaStore,
) -> None:
    agency = staff["agency"]
    slug = random_slug()
    listing = await _listing(migrator_engine, agency, status="published", slug=slug)
    photo = (await _start(client, staff, listing))["photo_id"]
    await media.put(f"uploads/{agency}/{photo}", image_bytes(), "image/jpeg")
    r = await client.post(f"/api/v1/listings/{listing}/photos/{photo}/complete", headers=staff["h"])
    assert r.status_code == 200
    assert media.keys("public/") == {
        f"public/{slug}/{photo}/large.webp",
        f"public/{slug}/{photo}/thumb.webp",
    }


async def test_photo_limit_and_closed_listing(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    agency = staff["agency"]
    listing = await _listing(migrator_engine, agency)
    for position in range(20):
        await create_listing_photo(migrator_engine, agency, listing, position=position)
    full = await client.post(f"/api/v1/listings/{listing}/photos", headers=staff["h"])
    assert full.status_code == 409 and "20" in full.json()["detail"]
    closed = await _listing(migrator_engine, agency, status="closed")
    r = await client.post(f"/api/v1/listings/{closed}/photos", headers=staff["h"])
    assert r.status_code == 409


async def test_reorder_and_delete(
    client: AsyncClient,
    staff: dict[str, Any],
    migrator_engine: AsyncEngine,
    media: FakeMediaStore,
) -> None:
    agency = staff["agency"]
    slug = random_slug()
    listing = await _listing(migrator_engine, agency, status="published", slug=slug)
    a = await create_listing_photo(migrator_engine, agency, listing, position=0)
    b = await create_listing_photo(migrator_engine, agency, listing, position=1)
    rejected = await create_listing_photo(
        migrator_engine, agency, listing, position=2, status="rejected"
    )
    r = await client.put(
        f"/api/v1/listings/{listing}/photos/order",
        headers=staff["h"],
        json={"photo_ids": [str(b), str(a)]},
    )
    assert r.status_code == 200, r.text
    assert [(p["id"], p["position"]) for p in r.json()["photos"]] == [
        (str(b), 0),
        (str(a), 1),
        (str(rejected), 2),
    ]
    partial = await client.put(
        f"/api/v1/listings/{listing}/photos/order", headers=staff["h"], json={"photo_ids": [str(a)]}
    )
    assert partial.status_code == 400

    for size in ("large", "thumb"):
        await media.put(f"public/{slug}/{a}/{size}.webp", b"x", "image/webp")
        await media.put(f"private/{agency}/{listing}/{a}/{size}.webp", b"x", "image/webp")
    d = await client.delete(f"/api/v1/listings/{listing}/photos/{a}", headers=staff["h"])
    assert d.status_code == 204
    assert media.keys() == set() and await _photo_status(migrator_engine, a) is None
    removed = (await audit_rows(migrator_engine, agency, "listing.photo_remove"))[-1]
    assert removed["metadata"] == {"photo_id": str(a)}
    last = await client.delete(f"/api/v1/listings/{listing}/photos/{b}", headers=staff["h"])
    assert last.status_code == 409  # a published listing keeps at least one photo
    assert (
        await client.delete(f"/api/v1/listings/{listing}/photos/{a}", headers=staff["h"])
    ).status_code == 404


async def test_photo_endpoints_answer_503_without_a_bucket(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine, settings: Any
) -> None:
    listing = await _listing(migrator_engine, staff["agency"])
    settings.media_bucket = ""
    r = await client.post(f"/api/v1/listings/{listing}/photos", headers=staff["h"])
    assert r.status_code == 503
    assert (await client.get(f"/api/v1/listings/{listing}")).status_code == 200
```

`backend/tests/integration/test_public_listings_api.py`:
```python
from collections.abc import Iterator
from typing import Any
from uuid import uuid4

import boto3
import pytest
from asgi_lifespan import LifespanManager
from httpx import ASGITransport, AsyncClient
from moto import mock_aws
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import Settings
from app.core.media import S3MediaStore
from app.listings.schemas import PublicListingOut
from app.main import create_app
from tests.auth_helpers import login_with_role
from tests.factories import (
    create_agency,
    create_listing,
    create_listing_photo,
    create_property,
    random_slug,
)
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito

pytestmark = pytest.mark.integration
SPEC_FIELDS = {
    "slug",
    "agency",
    "headline",
    "description",
    "area_label",
    "postcode_district",
    "property_type",
    "bedrooms",
    "bathrooms",
    "furnishing",
    "rent_pence",
    "rent_frequency",
    "available_from",
    "accepting_applications",
    "photos",
}


def test_public_model_has_exactly_the_spec_fields() -> None:
    assert set(PublicListingOut.model_fields) == SPEC_FIELDS
    assert PublicListingOut.model_config.get("extra") == "forbid"


async def test_published_listing_payload(client: AsyncClient, migrator_engine: AsyncEngine) -> None:
    agency = await create_agency(migrator_engine, "Example Lettings", "example-lettings")
    prop = await create_property(
        migrator_engine,
        agency,
        address_line1="Flat 3, 12 Secret Street",
        postcode="E14 5AB",
        reference="INTERNAL-9",
    )
    slug = random_slug()
    listing = await create_listing(migrator_engine, agency, prop, status="published", slug=slug)
    second = await create_listing_photo(
        migrator_engine, agency, listing, position=1, width=800, height=600
    )
    first = await create_listing_photo(migrator_engine, agency, listing, position=0)
    await create_listing_photo(migrator_engine, agency, listing, position=2, status="pending")

    r = await client.get(f"/api/v1/public/listings/{slug}")  # no session at all
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "public, max-age=60"
    body = r.json()
    assert set(body) == SPEC_FIELDS
    assert body["agency"] == {"name": "Example Lettings", "slug": "example-lettings"}
    assert body["postcode_district"] == "E14"
    assert body["photos"] == [
        {
            "large_url": f"https://media.test/media/{slug}/{first}/large.webp",
            "thumb_url": f"https://media.test/media/{slug}/{first}/thumb.webp",
            "width": 1600,
            "height": 1067,
        },
        {
            "large_url": f"https://media.test/media/{slug}/{second}/large.webp",
            "thumb_url": f"https://media.test/media/{slug}/{second}/thumb.webp",
            "width": 800,
            "height": 600,
        },
    ]
    text_body = r.text
    for private in ("Secret Street", "INTERNAL-9", "5AB", str(prop), str(agency)):
        assert private not in text_body


@pytest.mark.parametrize("status", ["draft", "closed"])
async def test_unpublished_or_unknown_slug_is_404(
    client: AsyncClient, migrator_engine: AsyncEngine, status: str
) -> None:
    agency = await create_agency(migrator_engine)
    slug = random_slug()
    await create_listing(
        migrator_engine,
        agency,
        await create_property(migrator_engine, agency),
        status=status,
        slug=slug,
    )
    assert (await client.get(f"/api/v1/public/listings/{slug}")).status_code == 404
    assert (await client.get("/api/v1/public/listings/NoSuchSlug12")).status_code == 404
    assert (await client.get("/api/v1/public/listings/bad-slug!")).status_code == 404


async def test_public_listing_is_rate_limited_per_ip(
    app: Any, client: AsyncClient, migrator_engine: AsyncEngine
) -> None:
    app.state.settings.rate_limit_public_per_minute = 2
    app.state.settings.trusted_proxy_hops = 1
    ip = {"X-Forwarded-For": f"203.0.113.{uuid4().int % 250}"}  # a fresh client address
    url = "/api/v1/public/listings/NoSuchSlug99"
    codes = [(await client.get(url, headers=ip)).status_code for _ in range(3)]
    assert codes == [404, 404, 429]


@pytest.fixture
def moto_media(settings: Settings) -> Iterator[S3MediaStore]:
    with mock_aws():
        s3 = boto3.client("s3", region_name="eu-west-2")
        s3.create_bucket(
            Bucket=settings.media_bucket,
            CreateBucketConfiguration={"LocationConstraint": "eu-west-2"},
        )
        yield S3MediaStore(settings, client=s3)


async def test_publish_and_close_with_moto_s3(
    settings: Settings,
    idp: FakeIdentityProvider,
    cognito: FakeCognito,
    moto_media: S3MediaStore,
    migrator_engine: AsyncEngine,
) -> None:
    """The same flow against an S3 API (moto): public copies appear on publish, go on close."""
    app = create_app(settings, idp=idp, http_transport=cognito.transport(), media=moto_media)
    async with LifespanManager(app) as manager:
        async with AsyncClient(
            transport=ASGITransport(app=manager.app), base_url="http://test"
        ) as c:
            me = await login_with_role(c, cognito, idp, migrator_engine, "agency_staff")
            h = {"X-CSRF-Token": me["csrf"]}
            agency = me["agency"]
            slug = random_slug()
            listing = await create_listing(
                migrator_engine,
                agency,
                await create_property(migrator_engine, agency),
                slug=slug,
            )
            photo = await create_listing_photo(migrator_engine, agency, listing)
            for size in ("large", "thumb"):
                await moto_media.put(
                    f"private/{agency}/{listing}/{photo}/{size}.webp", b"w", "image/webp"
                )
            assert (
                await c.post(f"/api/v1/listings/{listing}/publish", headers=h)
            ).status_code == 200
            assert await moto_media.get(f"public/{slug}/{photo}/large.webp") == b"w"
            assert (await c.get(f"/api/v1/public/listings/{slug}")).status_code == 200
            assert (await c.post(f"/api/v1/listings/{listing}/close", headers=h)).status_code == 200
            assert (await c.get(f"/api/v1/public/listings/{slug}")).status_code == 404
    s3: Any = moto_media._client
    keys = {o["Key"] for o in s3.list_objects_v2(Bucket=settings.media_bucket).get("Contents", [])}
    assert keys == {
        f"private/{agency}/{listing}/{photo}/large.webp",
        f"private/{agency}/{listing}/{photo}/thumb.webp",
    }
```

`backend/tests/conftest.py` (apply this change):
```diff
--- a/backend/tests/conftest.py
+++ b/backend/tests/conftest.py
@@ -76,6 +76,7 @@
         cognito_domain="https://auth.test",
         rate_limit_auth_per_minute=10_000,
         rate_limit_invite_per_minute=10_000,
+        rate_limit_public_per_minute=10_000,
         media_bucket="test-media",
         media_public_base_url="https://media.test/media",
     )
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `cd backend && uv run pytest -q tests/integration/test_listings_api.py tests/integration/test_listing_photos_api.py tests/integration/test_public_listings_api.py`
Expected: FAIL - `test_public_listings_api.py` fails to import `app.listings.schemas` (`ModuleNotFoundError`), and the other two files get 404 from the missing routes.

- [ ] **Step 3: Add the shared one-line address helper**

B8 creates the same file with identical content (B8 and B9 run in parallel in wave 4). Whichever lands second sees no diff.

`backend/app/properties/address.py` (apply this change):
```diff

```

- [ ] **Step 4: Add the public rate-limit setting**

`backend/app/core/config.py` (apply this change):
```diff
--- a/backend/app/core/config.py
+++ b/backend/app/core/config.py
@@ -34,6 +34,7 @@
 
     rate_limit_auth_per_minute: int = Field(30, ge=1)
     rate_limit_invite_per_minute: int = Field(20, ge=1)
+    rate_limit_public_per_minute: int = Field(60, ge=1)  # public listing payload, per IP
 
     # Number of trusted proxies appending to X-Forwarded-For (CloudFront + ALB = 2).
     trusted_proxy_hops: int = Field(0, ge=0)
```

- [ ] **Step 5: Write the schemas**

`backend/app/listings/schemas.py`:
```python
from datetime import date, datetime
from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.properties.schemas import Furnishing, PropertyType, RentFrequency

ListingStatus = Literal["draft", "published", "closed"]
PhotoStatus = Literal["pending", "ready", "rejected"]
MAX_RENT_PENCE = 100_000_000


class ListingIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    headline: str = Field(min_length=1, max_length=120)
    description: str = Field(min_length=1, max_length=5000)
    area_label: str = Field(min_length=1, max_length=80)
    rent_pence: int = Field(gt=0, le=MAX_RENT_PENCE)
    rent_frequency: RentFrequency
    available_from: date
    accepting_applications: bool = True


class ListingUpdate(BaseModel):
    """Only the fields sent are changed; none of them may be null."""

    model_config = ConfigDict(str_strip_whitespace=True)
    headline: str | None = Field(None, min_length=1, max_length=120)
    description: str | None = Field(None, min_length=1, max_length=5000)
    area_label: str | None = Field(None, min_length=1, max_length=80)
    rent_pence: int | None = Field(None, gt=0, le=MAX_RENT_PENCE)
    rent_frequency: RentFrequency | None = None
    available_from: date | None = None
    accepting_applications: bool | None = None

    @model_validator(mode="after")
    def _not_null(self) -> Self:
        nulled = [f for f in self.model_fields_set if getattr(self, f) is None]
        if nulled:
            raise ValueError(f"These fields cannot be empty: {', '.join(sorted(nulled))}")
        return self


class PhotoOut(BaseModel):
    id: UUID
    position: int
    status: PhotoStatus
    width: int | None
    height: int | None
    thumb_url: str | None  # presigned private URLs (5 minutes), null unless ready
    large_url: str | None


class ListingOut(BaseModel):
    id: UUID
    property_id: UUID
    property_address: str
    slug: str
    status: ListingStatus
    headline: str
    description: str
    area_label: str
    rent_pence: int
    rent_frequency: RentFrequency
    available_from: date
    accepting_applications: bool
    published_at: datetime | None
    closed_at: datetime | None
    photos: list[PhotoOut]
    apply_path: str


class PresignedPostOut(BaseModel):
    url: str
    fields: dict[str, str]


class PhotoUploadOut(BaseModel):
    photo_id: UUID
    upload: PresignedPostOut


class PhotoOrderIn(BaseModel):
    photo_ids: list[UUID] = Field(max_length=20)


class PublicAgency(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    slug: str


class PublicPhoto(BaseModel):
    model_config = ConfigDict(extra="forbid")
    large_url: str
    thumb_url: str
    width: int
    height: int


class PublicListingOut(BaseModel):
    """Spec section 8, exactly. Never add address, landlord, tenant or internal fields."""

    model_config = ConfigDict(extra="forbid")
    slug: str
    agency: PublicAgency
    headline: str
    description: str
    area_label: str
    postcode_district: str
    property_type: PropertyType
    bedrooms: int
    bathrooms: int
    furnishing: Furnishing
    rent_pence: int
    rent_frequency: RentFrequency
    available_from: date
    accepting_applications: bool
    photos: list[PublicPhoto]
```

- [ ] **Step 6: Write the repository**

`backend/app/listings/repository.py`:
```python
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Select,
    delete,
    exists,
    func,
    insert,
    literal,
    or_,
    select,
    text,
    tuple_,
    update,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.access.models import Agency
from app.listings.models import Listing, ListingPhoto
from app.properties.address import property_address_expr
from app.properties.models import Property
from app.tenancies.models import Tenancy


@dataclass(frozen=True)
class ListingRow:
    id: UUID
    agency_id: UUID
    property_id: UUID
    property_address: str
    slug: str
    status: str
    headline: str
    description: str
    area_label: str
    rent_pence: int
    rent_frequency: str
    available_from: date
    accepting_applications: bool
    published_at: datetime | None
    closed_at: datetime | None
    created_at: datetime


_LISTING_COLUMNS = (
    Listing.id,
    Listing.agency_id,
    Listing.property_id,
    property_address_expr(),
    Listing.slug,
    Listing.status,
    Listing.headline,
    Listing.description,
    Listing.area_label,
    Listing.rent_pence,
    Listing.rent_frequency,
    Listing.available_from,
    Listing.accepting_applications,
    Listing.published_at,
    Listing.closed_at,
    Listing.created_at,
)


@dataclass(frozen=True)
class PhotoRow:
    id: UUID
    listing_id: UUID
    position: int
    status: str
    width: int | None
    height: int | None


@dataclass(frozen=True)
class PublicListingRow:
    slug: str
    agency_name: str
    agency_slug: str
    headline: str
    description: str
    area_label: str
    postcode: str
    property_type: str
    bedrooms: int
    bathrooms: int
    furnishing: str
    rent_pence: int
    rent_frequency: str
    available_from: date
    accepting_applications: bool
    listing_id: UUID


def _listing_select() -> Select[Any]:
    return select(*_LISTING_COLUMNS).join(Property, Property.id == Listing.property_id)


async def get_listing(
    db: AsyncSession, listing_id: UUID, *, for_update: bool = False
) -> ListingRow | None:
    stmt = _listing_select().where(Listing.id == listing_id)
    if for_update:
        stmt = stmt.with_for_update(of=Listing)
    row = (await db.execute(stmt)).one_or_none()
    return ListingRow(*row) if row else None


async def insert_listing(
    db: AsyncSession, *, agency_id: UUID, property_id: UUID, slug: str, values: dict[str, Any]
) -> UUID:
    listing_id: UUID = (
        await db.execute(
            insert(Listing)
            .values(agency_id=agency_id, property_id=property_id, slug=slug, **values)
            .returning(Listing.id)
        )
    ).scalar_one()
    return listing_id


async def update_listing(db: AsyncSession, listing_id: UUID, values: dict[str, Any]) -> None:
    await db.execute(
        update(Listing).where(Listing.id == listing_id).values(**values, updated_at=func.now())
    )


async def has_open_listing(db: AsyncSession, property_id: UUID) -> bool:
    stmt = select(exists().where(Listing.property_id == property_id, Listing.status != "closed"))
    return bool((await db.execute(stmt)).scalar_one())


async def has_published_listing(db: AsyncSession, property_id: UUID) -> bool:
    stmt = select(exists().where(Listing.property_id == property_id, Listing.status == "published"))
    return bool((await db.execute(stmt)).scalar_one())


async def vacant_on(db: AsyncSession, property_id: UUID, day: date) -> bool:
    """No active tenancy covers `day` (tenancies that end before it are ignored)."""
    covering = exists().where(
        Tenancy.property_id == property_id,
        Tenancy.status == "active",
        Tenancy.start_date <= day,
        or_(Tenancy.end_date.is_(None), Tenancy.end_date >= day),
    )
    return not bool((await db.execute(select(covering))).scalar_one())


async def list_listings(
    db: AsyncSession,
    *,
    visible: Select[tuple[UUID]] | None,
    property_id: UUID | None,
    status: str | None,
    limit: int,
    after: tuple[datetime, UUID] | None,
) -> list[ListingRow]:
    stmt = _listing_select().order_by(Listing.created_at.desc(), Listing.id.desc()).limit(limit)
    if visible is not None:
        stmt = stmt.where(Listing.id.in_(visible))
    if property_id is not None:
        stmt = stmt.where(Listing.property_id == property_id)
    if status is not None:
        stmt = stmt.where(Listing.status == status)
    if after:
        stmt = stmt.where(
            tuple_(Listing.created_at, Listing.id) < tuple_(literal(after[0]), literal(after[1]))
        )
    return [ListingRow(*r) for r in await db.execute(stmt)]


async def list_photos(db: AsyncSession, listing_ids: list[UUID]) -> list[PhotoRow]:
    if not listing_ids:
        return []
    stmt = (
        select(
            ListingPhoto.id,
            ListingPhoto.listing_id,
            ListingPhoto.position,
            ListingPhoto.status,
            ListingPhoto.width,
            ListingPhoto.height,
        )
        .where(ListingPhoto.listing_id.in_(listing_ids))
        .order_by(ListingPhoto.listing_id, ListingPhoto.position, ListingPhoto.created_at)
    )
    return [PhotoRow(*r) for r in await db.execute(stmt)]


async def get_photo(
    db: AsyncSession, listing_id: UUID, photo_id: UUID, *, for_update: bool = False
) -> PhotoRow | None:
    stmt = select(
        ListingPhoto.id,
        ListingPhoto.listing_id,
        ListingPhoto.position,
        ListingPhoto.status,
        ListingPhoto.width,
        ListingPhoto.height,
    ).where(ListingPhoto.id == photo_id, ListingPhoto.listing_id == listing_id)
    if for_update:
        stmt = stmt.with_for_update(of=ListingPhoto)
    row = (await db.execute(stmt)).one_or_none()
    return PhotoRow(*row) if row else None


async def count_live_photos(db: AsyncSession, listing_id: UUID) -> int:
    """Photos that count towards the limit: pending and ready (rejected ones do not)."""
    stmt = select(func.count()).where(
        ListingPhoto.listing_id == listing_id, ListingPhoto.status != "rejected"
    )
    return int((await db.execute(stmt)).scalar_one())


async def insert_photo(db: AsyncSession, *, agency_id: UUID, listing_id: UUID) -> UUID:
    next_position = (
        select(func.coalesce(func.max(ListingPhoto.position) + 1, 0))
        .where(ListingPhoto.listing_id == listing_id)
        .scalar_subquery()
    )
    photo_id: UUID = (
        await db.execute(
            insert(ListingPhoto)
            .values(agency_id=agency_id, listing_id=listing_id, position=next_position)
            .returning(ListingPhoto.id)
        )
    ).scalar_one()
    return photo_id


async def set_photo_ready(db: AsyncSession, photo_id: UUID, width: int, height: int) -> None:
    await db.execute(
        update(ListingPhoto)
        .where(ListingPhoto.id == photo_id)
        .values(status="ready", width=width, height=height)
    )


async def set_photo_rejected(db: AsyncSession, photo_id: UUID) -> None:
    await db.execute(
        update(ListingPhoto).where(ListingPhoto.id == photo_id).values(status="rejected")
    )


async def set_photo_position(db: AsyncSession, photo_id: UUID, position: int) -> None:
    await db.execute(
        update(ListingPhoto).where(ListingPhoto.id == photo_id).values(position=position)
    )


async def delete_photo(db: AsyncSession, photo_id: UUID) -> None:
    await db.execute(delete(ListingPhoto).where(ListingPhoto.id == photo_id))


async def published_listing_agency(db: AsyncSession, slug: str) -> UUID | None:
    agency: UUID | None = (
        await db.execute(text("SELECT published_listing_agency(:s)"), {"s": slug})
    ).scalar_one()
    return agency


async def get_public_listing(db: AsyncSession, slug: str) -> PublicListingRow | None:
    """Needs the listing's agency scope set (RLS); published listings only."""
    stmt = (
        select(
            Listing.slug,
            Agency.name,
            Agency.slug,
            Listing.headline,
            Listing.description,
            Listing.area_label,
            Property.postcode,
            Property.property_type,
            Property.bedrooms,
            Property.bathrooms,
            Property.furnishing,
            Listing.rent_pence,
            Listing.rent_frequency,
            Listing.available_from,
            Listing.accepting_applications,
            Listing.id,
        )
        .join(Property, Property.id == Listing.property_id)
        .join(Agency, Agency.id == Listing.agency_id)
        .where(Listing.slug == slug, Listing.status == "published")
    )
    row = (await db.execute(stmt)).one_or_none()
    return PublicListingRow(*row) if row else None
```

- [ ] **Step 7: Write the service**

`backend/app/listings/service.py`:
```python
import asyncio
import logging
import secrets
import string
from datetime import datetime
from uuid import UUID

from sqlalchemy import func

from app.access.resources import require_resource, visible_ids
from app.access.service import audit
from app.auth.deps import Ctx
from app.core.errors import BadRequest, Conflict, NotFound, ProblemError
from app.core.images import ALLOWED_CONTENT_TYPES, MAX_UPLOAD_BYTES, InvalidImage, process_image
from app.core.media import MediaNotFound, MediaStore
from app.core.pagination import Page, decode_cursor, encode_cursor
from app.listings import repository as repo
from app.listings.media_keys import SIZES, private_key, public_key, public_url, upload_key
from app.listings.models import MAX_PHOTOS_PER_LISTING
from app.listings.schemas import (
    ListingIn,
    ListingOut,
    ListingUpdate,
    PhotoOut,
    PhotoUploadOut,
    PresignedPostOut,
    PublicAgency,
    PublicListingOut,
    PublicPhoto,
)
from app.properties import repository as property_repo
from app.properties.service import get_property_for_update

log = logging.getLogger(__name__)

KIND = "listing"
SLUG_ALPHABET = string.ascii_letters + string.digits
SLUG_LENGTH = 12
WEBP = "image/webp"


class InvalidPhoto(ProblemError):
    """The upload is missing or is not an image we accept. The photo is marked rejected."""

    status, type_, title = 422, "invalid-photo", "Photo not accepted"


def new_slug() -> str:
    return "".join(secrets.choice(SLUG_ALPHABET) for _ in range(SLUG_LENGTH))


def postcode_district(postcode: str) -> str:
    """Outward code only: "E14 5AB" -> "E14" (postcodes are stored normalised)."""
    return postcode.split(" ", 1)[0]


async def _audit(ctx: Ctx, action: str, listing_id: UUID, **metadata: object) -> None:
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action=action,
        outcome="allowed",
        target_type=KIND,
        target_id=str(listing_id),
        metadata=dict(metadata) or None,
    )


async def _locked(ctx: Ctx, listing_id: UUID) -> repo.ListingRow:
    """Resolver check, then lock the property and the listing (always in that order)."""
    await require_resource(ctx, KIND, listing_id)
    row = await repo.get_listing(ctx.db, listing_id)
    if row is None:  # pragma: no cover - the resolver just saw it in this transaction
        raise NotFound(f"{KIND} not found")
    await get_property_for_update(ctx, row.property_id)
    locked = await repo.get_listing(ctx.db, listing_id, for_update=True)
    if locked is None:  # pragma: no cover - listings are never deleted
        raise NotFound(f"{KIND} not found")
    return locked


async def create_listing(ctx: Ctx, property_id: UUID, body: ListingIn) -> UUID:
    prop = await get_property_for_update(ctx, property_id)
    if prop.archived_at is not None:
        raise Conflict("This property is archived")
    if await repo.has_open_listing(ctx.db, property_id):
        raise Conflict("This property already has a listing. Close it to start a new one.")
    listing_id = await repo.insert_listing(
        ctx.db,
        agency_id=ctx.agency_id,
        property_id=property_id,
        slug=new_slug(),
        values=body.model_dump(),
    )
    await _audit(ctx, "listing.create", listing_id, property_id=str(property_id))
    return listing_id


async def update_listing(ctx: Ctx, listing_id: UUID, body: ListingUpdate) -> None:
    row = await _locked(ctx, listing_id)
    if row.status == "closed":
        raise Conflict("This listing is closed")
    values = {k: v for k, v in body.model_dump(exclude_unset=True).items() if getattr(row, k) != v}
    if not values:
        return
    if (
        row.status == "published"
        and "available_from" in values
        and not await repo.vacant_on(ctx.db, row.property_id, values["available_from"])
    ):
        raise Conflict("The property is let on that date. Choose a date when it is vacant.")
    await repo.update_listing(ctx.db, listing_id, values)
    await _audit(ctx, "listing.update", listing_id, fields=sorted(values))


async def _copy_public(media: MediaStore, row: repo.ListingRow, photo_id: UUID) -> None:
    for size in SIZES:
        await media.copy(
            private_key(row.agency_id, row.id, photo_id, size),
            public_key(row.slug, photo_id, size),
        )


def public_keys_for(slug: str, photo_ids: list[UUID]) -> list[str]:
    return [public_key(slug, photo_id, size) for photo_id in photo_ids for size in SIZES]


async def publish(ctx: Ctx, media: MediaStore, listing_id: UUID) -> None:
    """Checks, then copies every ready photo to the public prefix before the commit."""
    row = await _locked(ctx, listing_id)
    if row.status != "draft":
        raise Conflict("Only a draft listing can be published")
    prop = await property_repo.get_property(ctx.db, row.property_id)
    if prop is None or prop.archived_at is not None:
        raise Conflict("This property is archived")
    ready = [p for p in await repo.list_photos(ctx.db, [listing_id]) if p.status == "ready"]
    if not ready:
        raise Conflict("Add at least one photo before publishing")
    if not await repo.vacant_on(ctx.db, row.property_id, row.available_from):
        raise Conflict(
            "The property is let on the available-from date. Choose a date when it is vacant."
        )
    for photo in ready:
        await _copy_public(media, row, photo.id)
    await repo.update_listing(
        ctx.db, listing_id, {"status": "published", "published_at": func.now()}
    )
    await _audit(ctx, "listing.publish", listing_id, photos=len(ready))


async def close(ctx: Ctx, listing_id: UUID) -> list[str]:
    """Close the listing. Returns the public keys to delete after the commit."""
    row = await _locked(ctx, listing_id)
    if row.status == "closed":
        raise Conflict("This listing is already closed")
    await repo.update_listing(
        ctx.db,
        listing_id,
        {"status": "closed", "closed_at": func.now(), "accepting_applications": False},
    )
    await _audit(ctx, "listing.close", listing_id, previous_status=row.status)
    if row.status != "published":
        return []
    photos = await repo.list_photos(ctx.db, [listing_id])
    return public_keys_for(row.slug, [p.id for p in photos if p.status == "ready"])


async def start_photo_upload(ctx: Ctx, media: MediaStore, listing_id: UUID) -> PhotoUploadOut:
    row = await _locked(ctx, listing_id)
    if row.status == "closed":
        raise Conflict("This listing is closed")
    if await repo.count_live_photos(ctx.db, listing_id) >= MAX_PHOTOS_PER_LISTING:
        raise Conflict(f"A listing can have at most {MAX_PHOTOS_PER_LISTING} photos")
    photo_id = await repo.insert_photo(ctx.db, agency_id=ctx.agency_id, listing_id=listing_id)
    post = media.presign_post(
        upload_key(ctx.agency_id, photo_id),
        max_bytes=MAX_UPLOAD_BYTES,
        content_types=ALLOWED_CONTENT_TYPES,
        expires=300,
    )
    return PhotoUploadOut(
        photo_id=photo_id, upload=PresignedPostOut(url=post.url, fields=post.fields)
    )


async def complete_photo(ctx: Ctx, media: MediaStore, listing_id: UUID, photo_id: UUID) -> PhotoOut:
    """Process the uploaded file. On a missing or invalid upload the photo is marked rejected
    and `InvalidPhoto` is raised; the router commits that before answering 422."""
    row = await _locked(ctx, listing_id)
    photo = await repo.get_photo(ctx.db, listing_id, photo_id, for_update=True)
    if photo is None:
        raise NotFound("photo not found")
    if photo.status != "pending":
        raise Conflict("This photo has already been processed")
    source = upload_key(ctx.agency_id, photo_id)
    try:
        data = await media.get(source)
        processed = await asyncio.to_thread(process_image, data)
    except (MediaNotFound, InvalidImage) as exc:
        await repo.set_photo_rejected(ctx.db, photo_id)
        await media.delete(source)
        message = (
            str(exc)
            if isinstance(exc, InvalidImage)
            else "We could not find the uploaded photo. Upload it again."
        )
        raise InvalidPhoto(message) from exc
    for size, data_out in (("large", processed.large), ("thumb", processed.thumb)):
        await media.put(private_key(ctx.agency_id, listing_id, photo_id, size), data_out, WEBP)
    await media.delete(source)
    await repo.set_photo_ready(ctx.db, photo_id, processed.width, processed.height)
    if row.status == "published":
        await _copy_public(media, row, photo_id)
    await _audit(ctx, "listing.photo_add", listing_id, photo_id=str(photo_id))
    ready = repo.PhotoRow(
        photo_id, listing_id, photo.position, "ready", processed.width, processed.height
    )
    return _photo_out(media, ctx.agency_id, ready)


async def reorder_photos(ctx: Ctx, listing_id: UUID, photo_ids: list[UUID]) -> None:
    await _locked(ctx, listing_id)
    photos = await repo.list_photos(ctx.db, [listing_id])
    live = [p for p in photos if p.status != "rejected"]
    if len(photo_ids) != len(set(photo_ids)) or set(photo_ids) != {p.id for p in live}:
        raise BadRequest("Send every photo of the listing exactly once")
    # Rejected photos keep places after the live ones; the unique index is deferred to commit.
    order = photo_ids + [p.id for p in photos if p.status == "rejected"]
    for position, pid in enumerate(order):
        await repo.set_photo_position(ctx.db, pid, position)
    await _audit(ctx, "listing.update", listing_id, fields=["photo_order"])


async def delete_photo(ctx: Ctx, listing_id: UUID, photo_id: UUID) -> list[str]:
    """Delete the photo row. Returns every object key to delete after the commit."""
    row = await _locked(ctx, listing_id)
    photo = await repo.get_photo(ctx.db, listing_id, photo_id, for_update=True)
    if photo is None:
        raise NotFound("photo not found")
    if row.status == "published" and photo.status == "ready":
        ready = [p for p in await repo.list_photos(ctx.db, [listing_id]) if p.status == "ready"]
        if len(ready) <= 1:
            raise Conflict("A published listing needs at least one photo")
    await repo.delete_photo(ctx.db, photo_id)
    await _audit(ctx, "listing.photo_remove", listing_id, photo_id=str(photo_id))
    keys = [upload_key(ctx.agency_id, photo_id)]
    keys += [private_key(ctx.agency_id, listing_id, photo_id, size) for size in SIZES]
    keys += public_keys_for(row.slug, [photo_id])
    return keys


async def delete_objects(media: MediaStore, keys: list[str]) -> None:
    """After the commit: delete objects. A failure is logged, never raised."""
    for key in keys:
        try:
            await media.delete(key)
        except Exception as exc:  # noqa: BLE001 - best effort; the database is the record
            log.error(
                "photo object delete failed",
                extra={"fields": {"key": key, "error_type": type(exc).__name__}},
            )


def _photo_out(media: MediaStore, agency_id: UUID, p: repo.PhotoRow) -> PhotoOut:
    ready = p.status == "ready"
    return PhotoOut(
        id=p.id,
        position=p.position,
        status=p.status,
        width=p.width,
        height=p.height,
        thumb_url=media.presign_get(private_key(agency_id, p.listing_id, p.id, "thumb"))
        if ready
        else None,
        large_url=media.presign_get(private_key(agency_id, p.listing_id, p.id, "large"))
        if ready
        else None,
    )


def _listing_out(
    media: MediaStore, row: repo.ListingRow, photos: list[repo.PhotoRow]
) -> ListingOut:
    return ListingOut(
        id=row.id,
        property_id=row.property_id,
        property_address=row.property_address,
        slug=row.slug,
        status=row.status,
        headline=row.headline,
        description=row.description,
        area_label=row.area_label,
        rent_pence=row.rent_pence,
        rent_frequency=row.rent_frequency,
        available_from=row.available_from,
        accepting_applications=row.accepting_applications,
        published_at=row.published_at,
        closed_at=row.closed_at,
        photos=[_photo_out(media, row.agency_id, p) for p in photos if p.listing_id == row.id],
        apply_path=f"/apply/{row.slug}",
    )


async def get_listing_detail(ctx: Ctx, media: MediaStore, listing_id: UUID) -> ListingOut:
    await require_resource(ctx, KIND, listing_id)
    row = await repo.get_listing(ctx.db, listing_id)
    if row is None:  # pragma: no cover - the resolver just saw it in this transaction
        raise NotFound(f"{KIND} not found")
    return _listing_out(media, row, await repo.list_photos(ctx.db, [listing_id]))


def _cursor(cursor: str | None) -> tuple[datetime, UUID] | None:
    if not cursor:
        return None
    ts, id_ = decode_cursor(cursor)
    try:
        return ts, UUID(id_)
    except ValueError as exc:
        raise BadRequest("invalid cursor") from exc


async def list_listings(
    ctx: Ctx,
    media: MediaStore,
    *,
    property_id: UUID | None,
    status: str | None,
    limit: int,
    cursor: str | None,
) -> Page[ListingOut]:
    rows = await repo.list_listings(
        ctx.db,
        visible=visible_ids(ctx, KIND),
        property_id=property_id,
        status=status,
        limit=limit + 1,
        after=_cursor(cursor),
    )
    more = len(rows) > limit
    rows = rows[:limit]
    next_cursor = encode_cursor(rows[-1].created_at, str(rows[-1].id)) if more else None
    photos = await repo.list_photos(ctx.db, [r.id for r in rows])
    items = [_listing_out(media, r, photos) for r in rows]
    return Page[ListingOut](items=items, next_cursor=next_cursor)


def to_public(
    row: repo.PublicListingRow, photos: list[repo.PhotoRow], base_url: str
) -> PublicListingOut:
    return PublicListingOut(
        slug=row.slug,
        agency=PublicAgency(name=row.agency_name, slug=row.agency_slug),
        headline=row.headline,
        description=row.description,
        area_label=row.area_label,
        postcode_district=postcode_district(row.postcode),
        property_type=row.property_type,
        bedrooms=row.bedrooms,
        bathrooms=row.bathrooms,
        furnishing=row.furnishing,
        rent_pence=row.rent_pence,
        rent_frequency=row.rent_frequency,
        available_from=row.available_from,
        accepting_applications=row.accepting_applications,
        photos=[
            PublicPhoto(
                large_url=public_url(base_url, row.slug, p.id, "large"),
                thumb_url=public_url(base_url, row.slug, p.id, "thumb"),
                width=p.width or 0,
                height=p.height or 0,
            )
            for p in photos
            if p.status == "ready"
        ],
    )
```

- [ ] **Step 8: Write the resolver**

`backend/app/listings/resolver.py`:
```python
from uuid import UUID

from sqlalchemy import Select, select

from app.auth.deps import Ctx
from app.listings.models import Listing
from app.properties.models import PropertyLandlord


class ListingResolver:
    """Agency-wide for `listings.manage`; otherwise listings of properties the caller is a
    landlord of (landlords have no listing routes today; applications use this rule)."""

    def visible_ids(self, ctx: Ctx) -> Select[tuple[UUID]] | None:
        if ctx.has("listings.manage"):
            return None
        own = select(PropertyLandlord.property_id).where(PropertyLandlord.user_id == ctx.user_id)
        return select(Listing.id).where(Listing.property_id.in_(own))

    async def can_see(self, ctx: Ctx, resource_id: UUID) -> bool:
        stmt = select(Listing.id).where(Listing.id == resource_id)
        ids = self.visible_ids(ctx)
        if ids is not None:
            stmt = stmt.where(Listing.id.in_(ids))
        return (await ctx.db.execute(stmt)).first() is not None
```

- [ ] **Step 9: Write the agency router**

`backend/app/listings/router.py`:
```python
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response

from app.auth.deps import Ctx, require
from app.core.media import MediaStore, get_media
from app.core.pagination import DEFAULT_LIMIT, Page, clamp_limit
from app.listings import service
from app.listings.schemas import (
    ListingIn,
    ListingOut,
    ListingStatus,
    ListingUpdate,
    PhotoOrderIn,
    PhotoOut,
    PhotoUploadOut,
)

router = APIRouter(prefix="/api/v1", tags=["listings"])
_manage = require("listings.manage")


def _media(request: Request) -> MediaStore:
    """For reads and closes: presigning needs no bucket call, so no 503 when unconfigured."""
    media: MediaStore = request.app.state.media
    return media


@router.get("/listings", response_model=Page[ListingOut])
async def list_listings(
    property_id: UUID | None = None,
    status: ListingStatus | None = None,
    limit: int = DEFAULT_LIMIT,
    cursor: str | None = None,
    ctx: Ctx = Depends(_manage),
    media: MediaStore = Depends(_media),
) -> Page[ListingOut]:
    return await service.list_listings(
        ctx, media, property_id=property_id, status=status, limit=clamp_limit(limit), cursor=cursor
    )


@router.post("/properties/{property_id}/listing", response_model=ListingOut, status_code=201)
async def create_listing(
    property_id: UUID,
    body: ListingIn,
    ctx: Ctx = Depends(_manage),
    media: MediaStore = Depends(_media),
) -> ListingOut:
    listing_id = await service.create_listing(ctx, property_id, body)
    out = await service.get_listing_detail(ctx, media, listing_id)
    await ctx.db.commit()
    return out


@router.get("/listings/{listing_id}", response_model=ListingOut)
async def get_listing(
    listing_id: UUID, ctx: Ctx = Depends(_manage), media: MediaStore = Depends(_media)
) -> ListingOut:
    return await service.get_listing_detail(ctx, media, listing_id)


@router.patch("/listings/{listing_id}", response_model=ListingOut)
async def update_listing(
    listing_id: UUID,
    body: ListingUpdate,
    ctx: Ctx = Depends(_manage),
    media: MediaStore = Depends(_media),
) -> ListingOut:
    await service.update_listing(ctx, listing_id, body)
    out = await service.get_listing_detail(ctx, media, listing_id)
    await ctx.db.commit()
    return out


@router.post("/listings/{listing_id}/publish", response_model=ListingOut)
async def publish_listing(
    listing_id: UUID, ctx: Ctx = Depends(_manage), media: MediaStore = Depends(get_media)
) -> ListingOut:
    await service.publish(ctx, media, listing_id)
    out = await service.get_listing_detail(ctx, media, listing_id)
    await ctx.db.commit()
    return out


@router.post("/listings/{listing_id}/close", response_model=ListingOut)
async def close_listing(
    listing_id: UUID, ctx: Ctx = Depends(_manage), media: MediaStore = Depends(_media)
) -> ListingOut:
    keys = await service.close(ctx, listing_id)
    out = await service.get_listing_detail(ctx, media, listing_id)
    await ctx.db.commit()
    await service.delete_objects(media, keys)
    return out


@router.post("/listings/{listing_id}/photos", response_model=PhotoUploadOut, status_code=201)
async def start_photo_upload(
    listing_id: UUID, ctx: Ctx = Depends(_manage), media: MediaStore = Depends(get_media)
) -> PhotoUploadOut:
    out = await service.start_photo_upload(ctx, media, listing_id)
    await ctx.db.commit()
    return out


@router.post("/listings/{listing_id}/photos/{photo_id}/complete", response_model=PhotoOut)
async def complete_photo(
    listing_id: UUID,
    photo_id: UUID,
    ctx: Ctx = Depends(_manage),
    media: MediaStore = Depends(get_media),
) -> PhotoOut:
    try:
        out = await service.complete_photo(ctx, media, listing_id, photo_id)
    except service.InvalidPhoto:
        await ctx.db.commit()  # keep the photo marked rejected
        raise
    await ctx.db.commit()
    return out


@router.put("/listings/{listing_id}/photos/order", response_model=ListingOut)
async def reorder_photos(
    listing_id: UUID,
    body: PhotoOrderIn,
    ctx: Ctx = Depends(_manage),
    media: MediaStore = Depends(_media),
) -> ListingOut:
    await service.reorder_photos(ctx, listing_id, body.photo_ids)
    out = await service.get_listing_detail(ctx, media, listing_id)
    await ctx.db.commit()
    return out


@router.delete("/listings/{listing_id}/photos/{photo_id}", status_code=204, response_class=Response)
async def delete_photo(
    listing_id: UUID,
    photo_id: UUID,
    ctx: Ctx = Depends(_manage),
    media: MediaStore = Depends(_media),
) -> Response:
    keys = await service.delete_photo(ctx, listing_id, photo_id)
    await ctx.db.commit()
    await service.delete_objects(media, keys)
    return Response(status_code=204)
```

- [ ] **Step 10: Write the public router**

`backend/app/listings/public_router.py`:
```python
"""Public, unauthenticated listing payload (spec section 8). No session, no CSRF."""

import re

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db, set_db_scope
from app.core.errors import NotFound
from app.core.ratelimit import rate_limit
from app.listings import repository as repo
from app.listings.schemas import PublicListingOut
from app.listings.service import to_public

router = APIRouter(prefix="/api/v1/public", tags=["public"])
SLUG = re.compile(r"[A-Za-z0-9]{12}")
CACHE_CONTROL = "public, max-age=60"


@router.get(
    "/listings/{slug}",
    response_model=PublicListingOut,
    dependencies=[Depends(rate_limit("public", "rate_limit_public_per_minute"))],
)
async def get_public_listing(
    slug: str, request: Request, response: Response, db: AsyncSession = Depends(get_db)
) -> PublicListingOut:
    if not SLUG.fullmatch(slug):
        raise NotFound("listing not found")
    # No scope yet: the SECURITY DEFINER function finds the agency of a published listing only.
    agency_id = await repo.published_listing_agency(db, slug)
    if agency_id is None:
        raise NotFound("listing not found")
    await set_db_scope(db, agency_id=agency_id)
    row = await repo.get_public_listing(db, slug)
    if row is None:  # pragma: no cover - closed between the two reads
        raise NotFound("listing not found")
    photos = await repo.list_photos(db, [row.listing_id])
    response.headers["Cache-Control"] = CACHE_CONTROL
    return to_public(row, photos, request.app.state.settings.media_public_base_url)
```

- [ ] **Step 11: Refuse archiving a property with a published listing**

Part A decision 16 leaves this check to B9.

`backend/app/properties/service.py` (apply this change):
```diff
--- a/backend/app/properties/service.py
+++ b/backend/app/properties/service.py
@@ -10,6 +10,7 @@
 from app.core.display import display_email, display_name
 from app.core.errors import BadRequest, Conflict, NotFound
 from app.core.pagination import Page, decode_cursor, encode_cursor
+from app.listings import repository as listings_repo
 from app.properties import repository as repo
 from app.properties.repository import PropertyRow, occupancy_expr
 from app.properties.schemas import (
@@ -120,6 +121,8 @@
     _not_archived(row)
     if await repo.has_open_tenancy(ctx.db, property_id):
         raise Conflict("End or cancel the draft or active tenancy before archiving")
+    if await listings_repo.has_published_listing(ctx.db, property_id):
+        raise Conflict("Close the published listing before archiving")
     await repo.archive_property(ctx.db, property_id)
     await _audit(ctx, "property.archive", property_id)
```

- [ ] **Step 12: Register the routers and the `listing` resolver**

`backend/app/main.py` (apply these insertions; each anchor line is unique in the file):

Immediately before the line `from app.properties.resolver import PropertyResolver` insert:
```python
from app.listings.public_router import router as public_listings_router
from app.listings.resolver import ListingResolver
from app.listings.router import router as listings_router
```

Immediately after the line `    register_resolver("property", PropertyResolver())` insert:
```python
    app.include_router(listings_router)
    app.include_router(public_listings_router)
    register_resolver("listing", ListingResolver())
```

- [ ] **Step 13: Run the tests to verify they pass**

Run: `cd backend && uv run pytest -q tests/integration/test_listings_api.py tests/integration/test_listing_photos_api.py tests/integration/test_public_listings_api.py`
Expected: 26 passed.

- [ ] **Step 14: Lint and type-check**

Run: `cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app`
Expected: no findings; `Success: no issues found`.

- [ ] **Step 15: Commit**

```bash
git add backend/tests/integration/test_listings_api.py backend/tests/integration/test_listing_photos_api.py backend/tests/integration/test_public_listings_api.py backend/app/listings/schemas.py backend/app/listings/repository.py backend/app/listings/service.py backend/app/listings/resolver.py backend/app/listings/router.py backend/app/listings/public_router.py backend/tests/conftest.py backend/app/properties/address.py backend/app/core/config.py backend/app/properties/service.py backend/app/main.py
git commit -m "feat(backend): listings API with photo pipeline, publish and close, public payload and per-record access

Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task B10: Applications - apply, list/detail, withdraw, checks, `application` resolver, `/check-types`

**Depends on:** B5, B9 (wave 5).

**Files:**
- Create: `backend/app/applications/schemas.py`, `backend/app/applications/repository.py`, `backend/app/applications/service.py`, `backend/app/applications/resolver.py`, `backend/app/applications/router.py`
- Modify: `backend/app/main.py`
- Test: `backend/tests/integration/test_apply_api.py`, `backend/tests/integration/test_applications_api.py`

**Interfaces:**
- Consumes: `require_user`, `UserCtx`, `grant_membership` (B5); `published_listing_agency` (B3); `listings.repository.published_listing_agency` (B9); `property_address_expr` (B8 or B9); `Application`, `ApplicationPerson`, `ApplicationCheck`, `CheckType`, `OPEN_APPLICATION_STATUSES`, `MAX_PEOPLE_PER_APPLICATION` (B3); `register_resolver`, `require_resource`, `filter_visible` (B4); `is_landlord_of` (B7); settings `apply_rate_per_hour`, `rate_limit_auth_per_minute`; Redis; `audit`, `require`, `Ctx`, `Page` (Foundation).
- Produces:
  - Routes in the table below.
  - `app.applications.service.decide_allowed(ctx, *, approval_authority, is_landlord) -> bool`, `Viewer`, `viewer_for`, `get_visible`, `build_out`, `KIND` (used by B11).
  - Resolver `"application"`: agency-wide with `applications.review`, else a person on the application (the lead, or a joint applicant linked to the caller's account) or a landlord of its property.
  - Audit actions `application.submit` (`listing_id`, `people`, `checks` counts), `application.withdraw` (`previous_status`), `application.check` (`person_id`, `check_type`, `status`).
  - Module names (signatures as in the code below):
    - `app.applications.schemas`: `MAX_INCOME_PENCE`, `LeadApplicantIn`, `JointApplicantIn`, `OccupierIn`, `ApplyIn`, `CheckIn`, `CheckOut`, `ApplicationPersonOut`, `DecisionOut`, `ApplicationOut`, `ApplicationListItem`, `CheckTypeOut`
    - `app.applications.repository`: `ApplyListingRow`, `CheckTypeRow`, `ApplicationRow`, `PersonRow`, `CheckRow`, `ApplicationListRow`, `lead_name_expr() -> ColumnElement[str]`, `async get_listing_for_apply(db: AsyncSession, slug: str) -> ApplyListingRow | None`, `async has_open_application(db: AsyncSession, listing_id: UUID, user_id: UUID) -> bool`, `async insert_application(db: AsyncSession, values: dict[str, Any]) -> UUID`, `async insert_person(db: AsyncSession, values: dict[str, Any]) -> UUID`, `async list_check_types(db: AsyncSession) -> list[CheckTypeRow]`, `async insert_pending_check(db: AsyncSession, *, agency_id: UUID, person_id: UUID, check_type_id: int) -> None`, `async get_application(db: AsyncSession, application_id: UUID, *, for_update: bool=False) -> ApplicationRow | None`, `async list_people(db: AsyncSession, application_id: UUID) -> list[PersonRow]`, `async list_checks(db: AsyncSession, application_id: UUID) -> list[CheckRow]`, `async tenancy_for_application(db: AsyncSession, application_id: UUID) -> UUID | None`, `async list_applications(db: AsyncSession, *, visible: Select[tuple[UUID]] | None, property_id: UUID | None, status: str | None, limit: int, after: tuple[datetime, UUID] | None) -> list[ApplicationListRow]`, `async withdraw(db: AsyncSession, application_id: UUID) -> bool`, `async person_in_application(db: AsyncSession, application_id: UUID, person_id: UUID) -> bool`, `async record_check(db: AsyncSession, *, person_id: UUID, check_type_key: str, status: str, checked_by: UUID, note: str | None, follow_up_on: date | None) -> bool`, `async mark_under_review(db: AsyncSession, application_id: UUID) -> None`
    - `app.applications.service`: `KIND`, `APPLY_WINDOW_SECONDS`, `Viewer`, `decide_allowed(ctx: Ctx, *, approval_authority: str, is_landlord: bool) -> bool`, `async viewer_for(ctx: Ctx, row: repo.ApplicationRow) -> Viewer`, `async apply(request: Request, user: UserCtx, slug: str, body: ApplyIn) -> ApplicationOut`, `async build_out(db: AsyncSession, row: repo.ApplicationRow, viewer: Viewer) -> ApplicationOut`, `async get_visible(ctx: Ctx, application_id: UUID, *, for_update: bool=False) -> repo.ApplicationRow`, `async get_application_detail(ctx: Ctx, application_id: UUID) -> ApplicationOut`, `async withdraw(ctx: Ctx, application_id: UUID) -> None`, `async record_check(ctx: Ctx, application_id: UUID, person_id: UUID, check_type_key: str, body: CheckIn) -> CheckOut`, `async list_applications(ctx: Ctx, *, property_id: UUID | None, status: str | None, limit: int, cursor: str | None) -> Page[ApplicationListItem]`, `async list_check_types(user: UserCtx) -> list[CheckTypeOut]`
    - `app.applications.resolver`: `ApplicationResolver`
    - `app.applications.router`: `SLUG`, `async apply(slug: str, body: ApplyIn, request: Request, user: UserCtx=Depends(require_user)) -> ApplicationOut`, `async list_applications(property_id: UUID | None=None, status: ApplicationStatus | None=None, limit: int=DEFAULT_LIMIT, cursor: str | None=None, ctx: Ctx=Depends(require('applications.view'))) -> Page[ApplicationListItem]`, `async get_application(application_id: UUID, ctx: Ctx=Depends(require('applications.view'))) -> ApplicationOut`, `async withdraw_application(application_id: UUID, ctx: Ctx=Depends(require('applications.apply'))) -> ApplicationOut`, `async record_check(application_id: UUID, person_id: UUID, check_type_key: str, body: CheckIn, ctx: Ctx=Depends(require('applications.review'))) -> CheckOut`, `async list_check_types(user: UserCtx=Depends(require_user)) -> list[CheckTypeOut]`

| Method | Path | Permission | Response |
|---|---|---|---|
| POST | `/api/v1/apply/{slug}` | signed in (`require_user`; user-only session allowed) + per-IP and per-user limits | 201 `ApplicationOut` (applicant view) |
| GET | `/api/v1/applications?property_id=&status=&limit=&cursor=` | `applications.view` + resolver | `Page[ApplicationListItem]` |
| GET | `/api/v1/applications/{application_id}` | `applications.view` + resolver | `ApplicationOut` |
| POST | `/api/v1/applications/{application_id}/withdraw` | `applications.apply`, lead only | `ApplicationOut` |
| PUT | `/api/v1/applications/{application_id}/people/{person_id}/checks/{check_type_key}` | `applications.review` | `CheckOut` |
| GET | `/api/v1/check-types` | signed in | `CheckTypeOut[]` |

Rules implemented here. Applying works from a user-only session: the listing's agency comes from the `SECURITY DEFINER` lookup, the transaction is scoped to that agency, the listing row is locked, and it must be published and accepting applications (404 for unknown, malformed, draft and closed slugs; 409 when not accepting). One open application per user per listing (409). The lead's email is the account email; other people may not reuse it and emails are unique within the application (400/422). The user gets an active `applicant` membership through `grant_membership` (also when they already hold another role there). People rows are written for the lead, joint applicants and occupiers, and a pending check row for every applicable (person, check type): `every_adult` types for everyone, `applicants` types for the lead and joint applicants. `required` is computed per check from the property's jurisdiction and the type's `required_in`. Rate limits: per IP (`rate_limit_auth_per_minute`) and per user per hour (`apply_rate_per_hour`, Redis key `rl:apply-user:{user}:{hour}`), 429 beyond. The applicant view (caller has `applications.apply` and not `applications.review`) hides checks, shows the listing's `area_label` instead of the address, shows the decision date only (no name, no reason) and no tenancy id. Withdraw: lead only (others 404), open statuses only (409), sets `withdrawn_at`. Recording a check needs an open application (409), a person of that application (404) and an existing check row for that type (404); `pending` cannot be recorded (422); the first recorded result moves `submitted` to `under_review`.

- [ ] **Step 1: Write the failing tests**

`backend/tests/integration/test_apply_api.py`:
```python
import uuid
from datetime import date, timedelta
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import login_as, me
from tests.factories import (
    audit_rows,
    create_agency,
    create_listing,
    create_membership,
    create_property,
    create_user,
    random_slug,
)
from tests.oidc_fakes import FakeCognito, FakeIssuer

pytestmark = pytest.mark.integration


async def _published(engine: AsyncEngine, **kw: Any) -> dict[str, Any]:
    agency = await create_agency(engine)
    prop = await create_property(engine, agency, jurisdiction=kw.pop("jurisdiction", "england"))
    slug = random_slug()
    listing = await create_listing(
        engine, agency, prop, slug=slug, status=kw.pop("status", "published"), **kw
    )
    return {"agency": agency, "property": prop, "listing": listing, "slug": slug}


async def _applicant(client: AsyncClient, cognito: FakeCognito) -> dict[str, Any]:
    """A brand-new self-signed-up user: a user-only session with no memberships."""
    sub, email = f"sub-{uuid.uuid4()}", f"amelia-{uuid.uuid4().hex[:8]}@example.com"
    r = await login_as(client, cognito, sub=sub, email=email, name="Amelia Grant")
    assert r.status_code == 302
    body = await me(client)
    assert body["memberships"] == []
    return {"sub": sub, "email": email, "h": {"X-CSRF-Token": body["csrf_token"]}}


def _form(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "move_in_date": (date.today() + timedelta(days=30)).isoformat(),
        "children_count": 1,
        "has_pets": True,
        "pets_detail": "One cat",
        "message": "We would love to rent the flat.",
        "lead": {
            "full_name": "Amelia Grant",
            "employment_status": "employed",
            "annual_income_pence": 4200000,
        },
        "joint_applicants": [
            {
                "full_name": "Sam Grant",
                "email": "Sam.Grant@Example.com",
                "employment_status": "self_employed",
                "annual_income_pence": 3100000,
            }
        ],
        "occupiers": [{"full_name": "Ben Grant", "email": None}],
    }
    body.update(overrides)
    return body


async def _memberships(engine: AsyncEngine, agency: UUID, sub: str) -> list[tuple[str, str]]:
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        rows = await conn.execute(
            text(
                "SELECT r.key, m.status FROM memberships m JOIN roles r ON r.id = m.role_id "
                "JOIN users u ON u.id = m.user_id WHERE m.agency_id = :a AND u.cognito_sub = :s"
            ),
            {"a": agency, "s": sub},
        )
        return [(r[0], r[1]) for r in rows]


async def test_user_only_session_applies_and_gets_reduced_view(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    world = await _published(migrator_engine, area_label="Canary Wharf")
    who = await _applicant(client, cognito)
    r = await client.post(f"/api/v1/apply/{world['slug']}", headers=who["h"], json=_form())
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == "submitted" and body["property_address"] == "Canary Wharf"
    assert (body["can_withdraw"], body["can_review"], body["can_decide"]) == (True, False, False)
    assert body["tenancy_id"] is None and body["decision"] is None
    people = [(p["kind"], p["full_name"], p["email"], p["checks"]) for p in body["people"]]
    assert people == [
        ("lead", "Amelia Grant", who["email"], []),
        ("joint_applicant", "Sam Grant", "sam.grant@example.com", []),
        ("occupier", "Ben Grant", None, []),
    ]
    assert await _memberships(migrator_engine, world["agency"], who["sub"]) == [
        ("applicant", "active")
    ]
    async with migrator_engine.connect() as conn:
        checks = (
            await conn.execute(
                text(
                    "SELECT p.kind, ct.key, c.status FROM application_checks c "
                    "JOIN application_people p ON p.id = c.application_person_id "
                    "JOIN check_types ct ON ct.id = c.check_type_id WHERE p.application_id = :a"
                ),
                {"a": body["id"]},
            )
        ).all()
    by_kind: dict[str, set[str]] = {}
    for kind, key, status in checks:
        assert status == "pending"
        by_kind.setdefault(kind, set()).add(key)
    applicant_checks = {"right_to_rent", "affordability", "previous_landlord_reference", "credit"}
    assert by_kind == {
        "lead": applicant_checks,
        "joint_applicant": applicant_checks,
        "occupier": {"right_to_rent"},  # every adult, but applicant-only checks skip occupiers
    }
    submit = (await audit_rows(migrator_engine, world["agency"], "application.submit"))[-1]
    assert submit["target_id"] == body["id"]
    assert submit["metadata"] == {"listing_id": str(world["listing"]), "people": 3, "checks": 9}
    assert "Grant" not in str(submit["metadata"])


async def test_applicant_switches_membership_and_lists_own_applications(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    world = await _published(migrator_engine, area_label="Bow")
    who = await _applicant(client, cognito)
    app_id = (
        await client.post(f"/api/v1/apply/{world['slug']}", headers=who["h"], json=_form())
    ).json()["id"]
    membership = (await me(client))["memberships"][0]["id"]
    r = await client.post(
        "/api/v1/auth/switch-membership", headers=who["h"], json={"membership_id": membership}
    )
    assert r.status_code in (200, 204), r.text
    items = (await client.get("/api/v1/applications")).json()["items"]
    assert [(i["id"], i["property_address"], i["lead_name"]) for i in items] == [
        (app_id, "Bow", "Amelia Grant")
    ]
    detail = (await client.get(f"/api/v1/applications/{app_id}")).json()
    assert all(p["checks"] == [] for p in detail["people"]) and detail["can_withdraw"] is True


@pytest.mark.parametrize(
    ("case", "status"),
    [
        ("unknown_slug", 404),
        ("bad_slug", 404),
        ("draft_listing", 404),
        ("closed_listing", 404),
        ("not_accepting", 409),
        ("second_open_application", 409),
        ("move_in_past", 422),
        ("too_many_people", 422),
        ("duplicate_emails", 422),
        ("lead_email_reused", 400),
    ],
)
async def test_apply_refusals(
    client: AsyncClient,
    cognito: FakeCognito,
    migrator_engine: AsyncEngine,
    case: str,
    status: int,
) -> None:
    listing_status = {"draft_listing": "draft", "closed_listing": "closed"}.get(case, "published")
    world = await _published(
        migrator_engine, status=listing_status, accepting_applications=case != "not_accepting"
    )
    who = await _applicant(client, cognito)
    slug, body = world["slug"], _form()
    if case == "unknown_slug":
        slug = random_slug()
    elif case == "bad_slug":
        slug = "not-a-slug"
    elif case == "second_open_application":
        first = await client.post(f"/api/v1/apply/{slug}", headers=who["h"], json=_form())
        assert first.status_code == 201
    elif case == "move_in_past":
        body["move_in_date"] = (date.today() - timedelta(days=1)).isoformat()
    elif case == "too_many_people":
        body["occupiers"] = [{"full_name": f"Person {i}"} for i in range(9)]
    elif case == "duplicate_emails":
        body["occupiers"] = [{"full_name": "Twin", "email": "sam.grant@example.com"}]
    elif case == "lead_email_reused":
        body["occupiers"] = [{"full_name": "Me Again", "email": who["email"].upper()}]
    r = await client.post(f"/api/v1/apply/{slug}", headers=who["h"], json=body)
    assert r.status_code == status, r.text


async def test_apply_needs_a_session_and_csrf(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    world = await _published(migrator_engine)
    assert (await client.post(f"/api/v1/apply/{world['slug']}", json=_form())).status_code == 401
    await _applicant(client, cognito)
    r = await client.post(f"/api/v1/apply/{world['slug']}", json=_form())
    assert r.status_code == 403 and r.json()["type"] == "csrf-failed"


async def test_apply_is_rate_limited_per_user(
    app: FastAPI, client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    app.state.settings.apply_rate_per_hour = 2
    who = await _applicant(client, cognito)
    codes = []
    for _ in range(3):
        world = await _published(migrator_engine)
        r = await client.post(f"/api/v1/apply/{world['slug']}", headers=who["h"], json=_form())
        codes.append(r.status_code)
    assert codes == [201, 201, 429]


async def test_bearer_user_without_membership_applies(
    client: AsyncClient, issuer: FakeIssuer, migrator_engine: AsyncEngine
) -> None:
    world = await _published(migrator_engine)
    sub = f"sub-{uuid.uuid4()}"
    await create_user(migrator_engine, sub=sub, email=f"b-{uuid.uuid4().hex[:8]}@example.com")
    h = {"Authorization": f"Bearer {issuer.access_token(sub)}"}
    r = await client.post(f"/api/v1/apply/{world['slug']}", headers=h, json=_form())
    assert r.status_code == 201, r.text
    assert await _memberships(migrator_engine, world["agency"], sub) == [("applicant", "active")]


async def test_existing_tenant_also_gets_an_applicant_membership(
    client: AsyncClient, issuer: FakeIssuer, migrator_engine: AsyncEngine
) -> None:
    world = await _published(migrator_engine)
    sub = f"sub-{uuid.uuid4()}"
    user = await create_user(migrator_engine, sub=sub)
    await create_membership(migrator_engine, world["agency"], user, "tenant")
    h = {"Authorization": f"Bearer {issuer.access_token(sub)}"}
    r = await client.post(f"/api/v1/apply/{world['slug']}", headers=h, json=_form())
    assert r.status_code == 201
    assert sorted(await _memberships(migrator_engine, world["agency"], sub)) == [
        ("applicant", "active"),
        ("tenant", "active"),
    ]


async def test_user_only_session_cannot_reach_agency_routes(
    client: AsyncClient, cognito: FakeCognito
) -> None:
    await _applicant(client, cognito)
    for path in ("/api/v1/applications", "/api/v1/properties", "/api/v1/listings"):
        assert (await client.get(path)).status_code == 403
    r = await client.get("/api/v1/check-types")
    assert r.status_code == 200
    assert [c["key"] for c in r.json()] == [
        "right_to_rent",
        "affordability",
        "previous_landlord_reference",
        "credit",
    ]
    assert r.json()[0] == {
        "key": "right_to_rent",
        "name": "Right to Rent",
        "applies_to": "every_adult",
        "required_in": ["england"],
    }
```

`backend/tests/integration/test_applications_api.py`:
```python
from datetime import date
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import bearer_for_role, login_with_role
from tests.factories import (
    add_application_person,
    audit_rows,
    create_agency,
    create_application,
    create_application_check,
    create_landlord_link,
    create_listing,
    create_membership,
    create_property,
    create_user,
    set_user_erased,
)
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito, FakeIssuer

pytestmark = pytest.mark.integration


@pytest.fixture
async def staff(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> dict[str, Any]:
    me = await login_with_role(client, cognito, idp, migrator_engine, "agency_staff")
    me["h"] = {"X-CSRF-Token": me["csrf"]}
    return me


async def _lead_person(engine: AsyncEngine, application: UUID) -> UUID:
    async with engine.connect() as conn:
        person: UUID = (
            await conn.execute(
                text(
                    "SELECT id FROM application_people WHERE application_id = :a AND kind = 'lead'"
                ),
                {"a": application},
            )
        ).scalar_one()
    return person


async def _application(
    engine: AsyncEngine,
    agency: UUID,
    *,
    jurisdiction: str = "england",
    approval_authority: str = "landlord",
    lead: UUID | None = None,
    status: str = "submitted",
) -> dict[str, UUID]:
    prop = await create_property(
        engine, agency, jurisdiction=jurisdiction, approval_authority=approval_authority
    )
    listing = await create_listing(engine, agency, prop, status="published")
    lead_user = lead or await create_user(engine, full_name="Amelia Grant")
    application = await create_application(
        engine, agency, listing, lead_user, status=status, lead_full_name="Amelia Grant"
    )
    person = await _lead_person(engine, application)
    for key in ("right_to_rent", "affordability"):
        await create_application_check(engine, agency, person, key)
    occupier = await add_application_person(
        engine, agency, application, kind="occupier", full_name="Ben Grant"
    )
    await create_application_check(engine, agency, occupier, "right_to_rent")
    return {
        "property": prop,
        "listing": listing,
        "application": application,
        "lead": lead_user,
        "person": person,
        "occupier": occupier,
    }


async def _status(engine: AsyncEngine, application: UUID) -> str:
    async with engine.connect() as conn:
        status: str = (
            await conn.execute(
                text("SELECT status FROM applications WHERE id = :a"), {"a": application}
            )
        ).scalar_one()
    return status


async def test_staff_detail_has_checks_and_required_flags(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    world = await _application(migrator_engine, staff["agency"])
    r = await client.get(f"/api/v1/applications/{world['application']}")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["property_address"].endswith("London E14 5AB")
    assert (body["can_review"], body["can_decide"], body["can_withdraw"]) == (True, False, False)
    lead, occupier = body["people"]
    assert lead["kind"] == "lead" and lead["full_name"] == "Amelia Grant"
    assert [(c["check_type_key"], c["required"], c["status"]) for c in lead["checks"]] == [
        ("right_to_rent", True, "pending"),
        ("affordability", False, "pending"),
    ]
    assert [c["check_type_key"] for c in occupier["checks"]] == ["right_to_rent"]


async def test_right_to_rent_not_required_outside_england(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    world = await _application(migrator_engine, staff["agency"], jurisdiction="scotland")
    body = (await client.get(f"/api/v1/applications/{world['application']}")).json()
    assert all(not c["required"] for p in body["people"] for c in p["checks"])


async def test_can_decide_follows_approval_authority_for_staff(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    world = await _application(migrator_engine, staff["agency"], approval_authority="agency")
    body = (await client.get(f"/api/v1/applications/{world['application']}")).json()
    assert body["can_decide"] is True


async def test_record_check_moves_to_under_review_and_audits(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    agency = staff["agency"]
    world = await _application(migrator_engine, agency)
    url = (
        f"/api/v1/applications/{world['application']}/people/{world['person']}"
        "/checks/right_to_rent"
    )
    r = await client.put(
        url,
        headers=staff["h"],
        json={"status": "passed", "note": "  Passport seen  ", "follow_up_on": "2027-06-30"},
    )
    assert r.status_code == 200, r.text
    out = r.json()
    assert (out["status"], out["required"], out["note"], out["follow_up_on"]) == (
        "passed",
        True,
        "Passport seen",
        "2027-06-30",
    )
    assert out["checked_by_name"] == "Test User" and out["checked_at"]
    assert await _status(migrator_engine, world["application"]) == "under_review"
    check = (await audit_rows(migrator_engine, agency, "application.check"))[-1]
    assert check["metadata"] == {
        "person_id": str(world["person"]),
        "check_type": "right_to_rent",
        "status": "passed",
    }
    again = await client.put(url, headers=staff["h"], json={"status": "failed"})
    assert again.status_code == 200
    assert await _status(migrator_engine, world["application"]) == "under_review"


@pytest.mark.parametrize(
    ("case", "status"),
    [
        ("unknown_key", 404),
        ("not_applicable", 404),
        ("other_application_person", 404),
        ("pending_is_not_a_result", 422),
        ("decided_application", 409),
    ],
)
async def test_record_check_refusals(
    client: AsyncClient,
    staff: dict[str, Any],
    migrator_engine: AsyncEngine,
    case: str,
    status: int,
) -> None:
    agency = staff["agency"]
    world = await _application(
        migrator_engine, agency, status="rejected" if case == "decided_application" else "submitted"
    )
    person, key, body = world["person"], "right_to_rent", {"status": "passed"}
    if case == "unknown_key":
        key = "astrology"
    elif case == "not_applicable":
        person, key = world["occupier"], "affordability"
    elif case == "other_application_person":
        person = (await _application(migrator_engine, agency))["person"]
    elif case == "pending_is_not_a_result":
        body = {"status": "pending"}
    r = await client.put(
        f"/api/v1/applications/{world['application']}/people/{person}/checks/{key}",
        headers=staff["h"],
        json=body,
    )
    assert r.status_code == status, r.text


async def test_withdraw_by_lead_applicant_only(
    client: AsyncClient,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    applicant = await bearer_for_role(issuer, idp, migrator_engine, "applicant")
    agency = applicant["agency"]
    world = await _application(migrator_engine, agency, lead=applicant["user"])
    other = await bearer_for_role(issuer, idp, migrator_engine, "applicant", agency)
    url = f"/api/v1/applications/{world['application']}/withdraw"
    assert (await client.post(url, headers=other["headers"])).status_code == 404
    staff = await bearer_for_role(issuer, idp, migrator_engine, "agency_staff", agency)
    assert (await client.post(url, headers=staff["headers"])).status_code == 403
    r = await client.post(url, headers=applicant["headers"])
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "withdrawn" and r.json()["can_withdraw"] is False
    w = (await audit_rows(migrator_engine, agency, "application.withdraw"))[-1]
    assert w["metadata"] == {"previous_status": "submitted"}
    assert (await client.post(url, headers=applicant["headers"])).status_code == 409
    async with migrator_engine.connect() as conn:
        withdrawn_at = (
            await conn.execute(
                text("SELECT withdrawn_at FROM applications WHERE id = :a"),
                {"a": world["application"]},
            )
        ).scalar_one()
    assert withdrawn_at is not None


async def test_resolver_applicants_and_landlords_see_only_their_own(
    client: AsyncClient,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    agency = await create_agency(migrator_engine)
    applicant_a = await bearer_for_role(issuer, idp, migrator_engine, "applicant", agency)
    applicant_b = await bearer_for_role(issuer, idp, migrator_engine, "applicant", agency)
    a = await _application(migrator_engine, agency, lead=applicant_a["user"])
    b = await _application(migrator_engine, agency, lead=applicant_b["user"])
    ha = applicant_a["headers"]
    assert (
        await client.get(f"/api/v1/applications/{a['application']}", headers=ha)
    ).status_code == 200
    assert (
        await client.get(f"/api/v1/applications/{b['application']}", headers=ha)
    ).status_code == 404
    listed = (await client.get("/api/v1/applications", headers=ha)).json()["items"]
    assert [i["id"] for i in listed] == [str(a["application"])]
    assert listed[0]["property_address"] == "Canary Wharf"

    landlord_user = await create_user(migrator_engine, full_name="Lorna Landlord")
    await create_membership(migrator_engine, agency, landlord_user, "landlord")
    await create_landlord_link(migrator_engine, agency, a["property"], landlord_user)
    landlord = await bearer_for_role(
        issuer, idp, migrator_engine, "landlord", agency, landlord_user
    )
    hl = landlord["headers"]
    detail = await client.get(f"/api/v1/applications/{a['application']}", headers=hl)
    assert detail.status_code == 200
    body = detail.json()
    assert body["can_decide"] is True and body["can_review"] is False  # authority = landlord
    assert body["people"][0]["checks"]  # landlords see checks; applicants do not
    assert (
        await client.get(f"/api/v1/applications/{b['application']}", headers=hl)
    ).status_code == 404
    assert [
        i["id"] for i in (await client.get("/api/v1/applications", headers=hl)).json()["items"]
    ] == [str(a["application"])]
    tenant = await bearer_for_role(issuer, idp, migrator_engine, "tenant", agency)
    assert (await client.get("/api/v1/applications", headers=tenant["headers"])).status_code == 403
    denied = await audit_rows(migrator_engine, agency, "permission.applications.view")
    assert denied[-1]["outcome"] == "denied"


async def test_list_filters_paging_and_erased_lead(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    agency = staff["agency"]
    first = await _application(migrator_engine, agency)
    prop, listing = first["property"], first["listing"]
    more = [
        await create_application(
            migrator_engine, agency, listing, await create_user(migrator_engine)
        )
        for _ in range(2)
    ]
    rejected = await create_application(
        migrator_engine, agency, listing, await create_user(migrator_engine), status="rejected"
    )
    await set_user_erased(migrator_engine, first["lead"])
    page = (await client.get(f"/api/v1/applications?property_id={prop}&limit=2")).json()
    rest = (
        await client.get(
            f"/api/v1/applications?property_id={prop}&limit=2&cursor={page['next_cursor']}"
        )
    ).json()
    ids = {i["id"] for i in page["items"] + rest["items"]}
    assert ids == {str(first["application"]), str(rejected), *map(str, more)}
    names = {i["id"]: i["lead_name"] for i in page["items"] + rest["items"]}
    assert names[str(first["application"])] == "Erased person"
    only = (await client.get(f"/api/v1/applications?property_id={prop}&status=rejected")).json()
    assert [i["id"] for i in only["items"]] == [str(rejected)]
    detail = (await client.get(f"/api/v1/applications/{first['application']}")).json()
    assert (detail["people"][0]["full_name"], detail["people"][0]["email"]) == (
        "Erased person",
        None,
    )
    rej = (await client.get(f"/api/v1/applications/{rejected}")).json()
    assert rej["decision"]["reason"] == "Did not meet criteria"


async def test_applicant_sees_no_internal_decision_reason(
    client: AsyncClient,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    applicant = await bearer_for_role(issuer, idp, migrator_engine, "applicant")
    agency = applicant["agency"]
    world = await _application(migrator_engine, agency, lead=applicant["user"], status="rejected")
    body = (
        await client.get(
            f"/api/v1/applications/{world['application']}", headers=applicant["headers"]
        )
    ).json()
    assert body["status"] == "rejected"
    assert body["decision"]["reason"] is None and body["decision"]["decided_by_name"] is None
    assert body["decision"]["decided_at"]


async def test_other_agency_application_is_not_found_and_unchanged(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    other = await create_agency(migrator_engine)
    world = await _application(migrator_engine, other)
    app_id, h = world["application"], staff["h"]
    responses = [
        await client.get(f"/api/v1/applications/{app_id}"),
        await client.put(
            f"/api/v1/applications/{app_id}/people/{world['person']}/checks/right_to_rent",
            headers=h,
            json={"status": "passed"},
        ),
        await client.get(f"/api/v1/applications/{uuid4()}"),
    ]
    assert [r.status_code for r in responses] == [404, 404, 404]
    assert (await client.get(f"/api/v1/applications?property_id={world['property']}")).json()[
        "items"
    ] == []
    assert await _status(migrator_engine, app_id) == "submitted"


async def test_move_in_date_is_returned_as_iso_date(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    world = await _application(migrator_engine, staff["agency"])
    body = (await client.get(f"/api/v1/applications/{world['application']}")).json()
    assert date.fromisoformat(body["move_in_date"]) > date.today()
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `cd backend && uv run pytest -q tests/integration/test_apply_api.py tests/integration/test_applications_api.py`
Expected: FAIL - the apply, applications and check-types routes do not exist, so the requests return 404 and every test fails on its first status assertion.

- [ ] **Step 3: Write the schemas**

`backend/app/applications/schemas.py`:
```python
from datetime import date, datetime
from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from app.applications.models import MAX_PEOPLE_PER_APPLICATION

ApplicationStatus = Literal["submitted", "under_review", "approved", "rejected", "withdrawn"]
PersonKind = Literal["lead", "joint_applicant", "occupier"]
EmploymentStatus = Literal["employed", "self_employed", "student", "retired", "unemployed", "other"]
CheckStatus = Literal["pending", "passed", "failed", "not_required"]
RecordedCheckStatus = Literal["passed", "failed", "not_required"]
AppliesTo = Literal["every_adult", "applicants"]
MAX_INCOME_PENCE = 100_000_000_00  # £100m a year: a typing-error guard


def _blank_to_none(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


class LeadApplicantIn(BaseModel):
    """The signed-in applicant. Their email comes from their account, never from the form."""

    model_config = ConfigDict(str_strip_whitespace=True)
    full_name: str = Field(min_length=1, max_length=200)
    employment_status: EmploymentStatus
    annual_income_pence: int | None = Field(None, ge=0, le=MAX_INCOME_PENCE)


class JointApplicantIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    full_name: str = Field(min_length=1, max_length=200)
    email: EmailStr
    employment_status: EmploymentStatus
    annual_income_pence: int | None = Field(None, ge=0, le=MAX_INCOME_PENCE)

    @field_validator("email")
    @classmethod
    def _lower(cls, value: str) -> str:
        return value.lower()


class OccupierIn(BaseModel):
    """Another adult who will live in the property (a Right to Rent subject)."""

    model_config = ConfigDict(str_strip_whitespace=True)
    full_name: str = Field(min_length=1, max_length=200)
    email: EmailStr | None = None

    @field_validator("email")
    @classmethod
    def _lower(cls, value: str | None) -> str | None:
        return value.lower() if value else None


class ApplyIn(BaseModel):
    move_in_date: date
    children_count: int = Field(0, ge=0, le=20)
    has_pets: bool = False
    pets_detail: str | None = Field(None, max_length=500)
    message: str | None = Field(None, max_length=2000)
    lead: LeadApplicantIn
    joint_applicants: list[JointApplicantIn] = Field(default_factory=list)
    occupiers: list[OccupierIn] = Field(default_factory=list)

    @field_validator("pets_detail", "message", mode="before")
    @classmethod
    def _optional_text(cls, value: str | None) -> str | None:
        return _blank_to_none(value)

    @model_validator(mode="after")
    def _rules(self) -> Self:
        if self.move_in_date < date.today():
            raise ValueError("The move-in date cannot be in the past")
        if 1 + len(self.joint_applicants) + len(self.occupiers) > MAX_PEOPLE_PER_APPLICATION:
            raise ValueError(f"An application can list at most {MAX_PEOPLE_PER_APPLICATION} people")
        emails = [j.email for j in self.joint_applicants] + [
            o.email for o in self.occupiers if o.email
        ]
        if len(emails) != len(set(emails)):
            raise ValueError("Each person needs their own email address")
        if not self.has_pets:
            self.pets_detail = None
        return self


class CheckIn(BaseModel):
    status: RecordedCheckStatus
    note: str | None = Field(None, max_length=1000)
    follow_up_on: date | None = None

    @field_validator("note", mode="before")
    @classmethod
    def _optional_text(cls, value: str | None) -> str | None:
        return _blank_to_none(value)


class CheckOut(BaseModel):
    check_type_key: str
    name: str
    required: bool
    status: CheckStatus
    checked_by_name: str | None
    checked_at: datetime | None
    note: str | None
    follow_up_on: date | None


class ApplicationPersonOut(BaseModel):
    id: UUID
    kind: PersonKind
    full_name: str
    email: str | None
    employment_status: EmploymentStatus | None
    annual_income_pence: int | None
    checks: list[CheckOut]  # empty for applicants


class DecisionOut(BaseModel):
    decided_at: datetime
    decided_by_name: str | None
    reason: str | None  # internal: null for applicants


class ApplicationOut(BaseModel):
    id: UUID
    listing_id: UUID
    property_id: UUID
    property_address: str  # applicants get the listing's area label
    headline: str
    status: ApplicationStatus
    move_in_date: date
    children_count: int
    has_pets: bool
    pets_detail: str | None
    message: str | None
    created_at: datetime
    people: list[ApplicationPersonOut]
    decision: DecisionOut | None
    can_review: bool
    can_decide: bool
    can_withdraw: bool
    tenancy_id: UUID | None


class ApplicationListItem(BaseModel):
    id: UUID
    listing_id: UUID
    property_id: UUID
    property_address: str  # applicants get the listing's area label
    headline: str
    lead_name: str
    status: ApplicationStatus
    created_at: datetime


class CheckTypeOut(BaseModel):
    key: str
    name: str
    applies_to: AppliesTo
    required_in: list[str]
```

- [ ] **Step 4: Write the repository**

`backend/app/applications/repository.py`:
```python
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    ColumnElement,
    Select,
    and_,
    case,
    exists,
    func,
    insert,
    literal,
    select,
    tuple_,
    update,
)
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.access.models import User
from app.applications.models import (
    OPEN_APPLICATION_STATUSES,
    Application,
    ApplicationCheck,
    ApplicationPerson,
    CheckType,
)
from app.core.display import ERASED_PERSON
from app.listings.models import Listing
from app.properties.address import property_address_expr
from app.properties.models import Property
from app.tenancies.models import Tenancy


@dataclass(frozen=True)
class ApplyListingRow:
    id: UUID
    agency_id: UUID
    property_id: UUID
    status: str
    accepting_applications: bool
    jurisdiction: str


@dataclass(frozen=True)
class CheckTypeRow:
    id: int
    key: str
    name: str
    applies_to: str
    required_in: list[str]
    position: int


@dataclass(frozen=True)
class ApplicationRow:
    id: UUID
    agency_id: UUID
    listing_id: UUID
    property_id: UUID
    lead_user_id: UUID
    status: str
    move_in_date: date
    children_count: int
    has_pets: bool
    pets_detail: str | None
    message: str | None
    decided_at: datetime | None
    decision_reason: str | None
    erased_at: datetime | None
    created_at: datetime
    headline: str
    area_label: str
    property_address: str
    jurisdiction: str
    approval_authority: str
    listing_rent_pence: int
    listing_rent_frequency: str
    decided_by_name: str | None


@dataclass(frozen=True)
class PersonRow:
    id: UUID
    kind: str
    user_id: UUID | None
    full_name: str
    email: str | None
    employment_status: str | None
    annual_income_pence: int | None
    user_erased: bool


@dataclass(frozen=True)
class CheckRow:
    person_id: UUID
    check_type_key: str
    name: str
    required_in: list[str]
    status: str
    checked_by_name: str | None
    checked_at: datetime | None
    note: str | None
    follow_up_on: date | None


@dataclass(frozen=True)
class ApplicationListRow:
    id: UUID
    listing_id: UUID
    property_id: UUID
    property_address: str
    area_label: str
    headline: str
    lead_name: str
    status: str
    created_at: datetime


def _user_display_name(user: Any) -> ColumnElement[str | None]:
    return case((user.erased_at.is_not(None), literal(ERASED_PERSON)), else_=user.full_name)


def lead_name_expr() -> ColumnElement[str]:
    """Display name of an application's lead (erased application or user -> Erased person)."""
    lead_user = aliased(User)
    return (
        select(
            case(
                (
                    (Application.erased_at.is_not(None))
                    | (lead_user.erased_at.is_not(None))
                    | (ApplicationPerson.full_name == ""),
                    literal(ERASED_PERSON),
                ),
                else_=ApplicationPerson.full_name,
            )
        )
        .select_from(ApplicationPerson)
        .outerjoin(lead_user, lead_user.id == ApplicationPerson.user_id)
        .where(ApplicationPerson.application_id == Application.id, ApplicationPerson.kind == "lead")
        .scalar_subquery()
    )


async def get_listing_for_apply(db: AsyncSession, slug: str) -> ApplyListingRow | None:
    """Lock the listing row (needs the listing's agency scope set)."""
    stmt = (
        select(
            Listing.id,
            Listing.agency_id,
            Listing.property_id,
            Listing.status,
            Listing.accepting_applications,
            Property.jurisdiction,
        )
        .join(Property, Property.id == Listing.property_id)
        .where(Listing.slug == slug)
        .with_for_update(of=Listing)
    )
    row = (await db.execute(stmt)).one_or_none()
    return ApplyListingRow(*row) if row else None


async def has_open_application(db: AsyncSession, listing_id: UUID, user_id: UUID) -> bool:
    stmt = select(
        exists().where(
            Application.listing_id == listing_id,
            Application.lead_user_id == user_id,
            Application.status.in_(OPEN_APPLICATION_STATUSES),
        )
    )
    return bool((await db.execute(stmt)).scalar_one())


async def insert_application(db: AsyncSession, values: dict[str, Any]) -> UUID:
    application_id: UUID = (
        await db.execute(insert(Application).values(**values).returning(Application.id))
    ).scalar_one()
    return application_id


async def insert_person(db: AsyncSession, values: dict[str, Any]) -> UUID:
    person_id: UUID = (
        await db.execute(insert(ApplicationPerson).values(**values).returning(ApplicationPerson.id))
    ).scalar_one()
    return person_id


async def list_check_types(db: AsyncSession) -> list[CheckTypeRow]:
    stmt = select(
        CheckType.id,
        CheckType.key,
        CheckType.name,
        CheckType.applies_to,
        CheckType.required_in,
        CheckType.position,
    ).order_by(CheckType.position, CheckType.id)
    return [CheckTypeRow(*r) for r in await db.execute(stmt)]


async def insert_pending_check(
    db: AsyncSession, *, agency_id: UUID, person_id: UUID, check_type_id: int
) -> None:
    await db.execute(
        insert(ApplicationCheck).values(
            agency_id=agency_id, application_person_id=person_id, check_type_id=check_type_id
        )
    )


async def get_application(
    db: AsyncSession, application_id: UUID, *, for_update: bool = False
) -> ApplicationRow | None:
    decider = aliased(User)
    stmt = (
        select(
            Application.id,
            Application.agency_id,
            Application.listing_id,
            Application.property_id,
            Application.lead_user_id,
            Application.status,
            Application.move_in_date,
            Application.children_count,
            Application.has_pets,
            Application.pets_detail,
            Application.message,
            Application.decided_at,
            Application.decision_reason,
            Application.erased_at,
            Application.created_at,
            Listing.headline,
            Listing.area_label,
            property_address_expr(),
            Property.jurisdiction,
            Property.approval_authority,
            Listing.rent_pence,
            Listing.rent_frequency,
            _user_display_name(decider),
        )
        .join(Listing, Listing.id == Application.listing_id)
        .join(Property, Property.id == Application.property_id)
        .outerjoin(decider, decider.id == Application.decided_by)
        .where(Application.id == application_id)
    )
    if for_update:
        stmt = stmt.with_for_update(of=Application)
    row = (await db.execute(stmt)).one_or_none()
    return ApplicationRow(*row) if row else None


async def list_people(db: AsyncSession, application_id: UUID) -> list[PersonRow]:
    kind_order = case(
        (ApplicationPerson.kind == "lead", 0),
        (ApplicationPerson.kind == "joint_applicant", 1),
        else_=2,
    )
    stmt = (
        select(
            ApplicationPerson.id,
            ApplicationPerson.kind,
            ApplicationPerson.user_id,
            ApplicationPerson.full_name,
            ApplicationPerson.email,
            ApplicationPerson.employment_status,
            ApplicationPerson.annual_income_pence,
            func.coalesce(User.erased_at.is_not(None), False),
        )
        .outerjoin(User, User.id == ApplicationPerson.user_id)
        .where(ApplicationPerson.application_id == application_id)
        .order_by(kind_order, ApplicationPerson.created_at, ApplicationPerson.id)
    )
    return [PersonRow(*r) for r in await db.execute(stmt)]


async def list_checks(db: AsyncSession, application_id: UUID) -> list[CheckRow]:
    checker = aliased(User)
    stmt = (
        select(
            ApplicationCheck.application_person_id,
            CheckType.key,
            CheckType.name,
            CheckType.required_in,
            ApplicationCheck.status,
            _user_display_name(checker),
            ApplicationCheck.checked_at,
            ApplicationCheck.note,
            ApplicationCheck.follow_up_on,
        )
        .join(CheckType, CheckType.id == ApplicationCheck.check_type_id)
        .join(ApplicationPerson, ApplicationPerson.id == ApplicationCheck.application_person_id)
        .outerjoin(checker, checker.id == ApplicationCheck.checked_by)
        .where(ApplicationPerson.application_id == application_id)
        .order_by(CheckType.position)
    )
    return [CheckRow(*r) for r in await db.execute(stmt)]


async def tenancy_for_application(db: AsyncSession, application_id: UUID) -> UUID | None:
    stmt = select(Tenancy.id).where(Tenancy.application_id == application_id)
    tenancy_id: UUID | None = (await db.execute(stmt)).scalar_one_or_none()
    return tenancy_id


async def list_applications(
    db: AsyncSession,
    *,
    visible: Select[tuple[UUID]] | None,
    property_id: UUID | None,
    status: str | None,
    limit: int,
    after: tuple[datetime, UUID] | None,
) -> list[ApplicationListRow]:
    stmt = (
        select(
            Application.id,
            Application.listing_id,
            Application.property_id,
            property_address_expr(),
            Listing.area_label,
            Listing.headline,
            lead_name_expr(),
            Application.status,
            Application.created_at,
        )
        .join(Listing, Listing.id == Application.listing_id)
        .join(Property, Property.id == Application.property_id)
        .order_by(Application.created_at.desc(), Application.id.desc())
        .limit(limit)
    )
    if visible is not None:
        stmt = stmt.where(Application.id.in_(visible))
    if property_id is not None:
        stmt = stmt.where(Application.property_id == property_id)
    if status is not None:
        stmt = stmt.where(Application.status == status)
    if after:
        stmt = stmt.where(
            tuple_(Application.created_at, Application.id)
            < tuple_(literal(after[0]), literal(after[1]))
        )
    return [ApplicationListRow(*r) for r in await db.execute(stmt)]


async def withdraw(db: AsyncSession, application_id: UUID) -> bool:
    """Conditional update: True only if the application was still open."""
    stmt = (
        update(Application)
        .where(Application.id == application_id, Application.status.in_(OPEN_APPLICATION_STATUSES))
        .values(status="withdrawn", withdrawn_at=func.now(), updated_at=func.now())
        .returning(Application.id)
    )
    return (await db.execute(stmt)).first() is not None


async def person_in_application(db: AsyncSession, application_id: UUID, person_id: UUID) -> bool:
    stmt = select(
        exists().where(
            ApplicationPerson.id == person_id, ApplicationPerson.application_id == application_id
        )
    )
    return bool((await db.execute(stmt)).scalar_one())


async def record_check(
    db: AsyncSession,
    *,
    person_id: UUID,
    check_type_key: str,
    status: str,
    checked_by: UUID,
    note: str | None,
    follow_up_on: date | None,
) -> bool:
    """Record a result on an existing check row; False if the check does not apply."""
    type_id = select(CheckType.id).where(CheckType.key == check_type_key).scalar_subquery()
    stmt = (
        update(ApplicationCheck)
        .where(
            and_(
                ApplicationCheck.application_person_id == person_id,
                ApplicationCheck.check_type_id == type_id,
            )
        )
        .values(
            status=status,
            checked_by=checked_by,
            checked_at=func.now(),
            note=note,
            follow_up_on=follow_up_on,
        )
        .returning(ApplicationCheck.application_person_id)
    )
    return (await db.execute(stmt)).first() is not None


async def mark_under_review(db: AsyncSession, application_id: UUID) -> None:
    await db.execute(
        update(Application)
        .where(Application.id == application_id, Application.status == "submitted")
        .values(status="under_review", updated_at=func.now())
    )
```

- [ ] **Step 5: Write the service**

`backend/app/applications/service.py`:
```python
import time
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.access import repository as access_repo
from app.access.resources import require_resource, visible_ids
from app.access.service import audit, grant_membership
from app.applications import repository as repo
from app.applications.models import OPEN_APPLICATION_STATUSES
from app.applications.schemas import (
    ApplicationListItem,
    ApplicationOut,
    ApplicationPersonOut,
    ApplyIn,
    CheckIn,
    CheckOut,
    CheckTypeOut,
    DecisionOut,
)
from app.auth.deps import Ctx, UserCtx
from app.core.db import set_db_scope
from app.core.display import display_email, display_name
from app.core.errors import BadRequest, Conflict, NotFound, RateLimited
from app.core.pagination import Page, decode_cursor, encode_cursor
from app.listings import repository as listings_repo
from app.properties import repository as property_repo

KIND = "application"
APPLY_WINDOW_SECONDS = 3600


@dataclass(frozen=True)
class Viewer:
    """What the caller may see and do on one application."""

    applicant_view: bool  # reduced view: no checks, no internal reason, area instead of address
    can_review: bool
    can_decide: bool
    can_withdraw: bool


def decide_allowed(ctx: Ctx, *, approval_authority: str, is_landlord: bool) -> bool:
    """The decide rule (spec section 3), on top of `applications.decide`: agency roles (they
    hold `applications.review`) decide only when the property's authority is `agency`; a
    landlord of the property decides only when it is `landlord`."""
    if not ctx.has("applications.decide"):
        return False
    if ctx.has("applications.review"):
        return approval_authority == "agency"
    return approval_authority == "landlord" and is_landlord


async def viewer_for(ctx: Ctx, row: repo.ApplicationRow) -> Viewer:
    is_open = row.status in OPEN_APPLICATION_STATUSES
    applicant_view = ctx.has("applications.apply") and not ctx.has("applications.review")
    is_landlord = await property_repo.is_landlord_of(ctx.db, row.property_id, ctx.user_id)
    return Viewer(
        applicant_view=applicant_view,
        can_review=is_open and ctx.has("applications.review"),
        can_decide=is_open
        and decide_allowed(ctx, approval_authority=row.approval_authority, is_landlord=is_landlord),
        can_withdraw=is_open and ctx.has("applications.apply") and row.lead_user_id == ctx.user_id,
    )


async def _audit(ctx: Ctx, action: str, application_id: UUID, **metadata: object) -> None:
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action=action,
        outcome="allowed",
        target_type=KIND,
        target_id=str(application_id),
        metadata=dict(metadata) or None,
    )


async def _apply_rate_limit(request: Request, user_id: UUID) -> None:
    """At most `apply_rate_per_hour` submissions per user (on top of the per-IP limit)."""
    limit: int = request.app.state.settings.apply_rate_per_hour
    key = f"rl:apply-user:{user_id}:{int(time.time() // APPLY_WINDOW_SECONDS)}"
    async with request.app.state.redis.pipeline(transaction=True) as pipe:
        pipe.incr(key)
        pipe.expire(key, APPLY_WINDOW_SECONDS)
        count, _ = await pipe.execute()
    if count > limit:
        raise RateLimited(headers={"Retry-After": str(APPLY_WINDOW_SECONDS)})


async def apply(request: Request, user: UserCtx, slug: str, body: ApplyIn) -> ApplicationOut:
    """One transaction: lock the listing, add the applicant membership, the application, its
    people and their pending checks, and audit. The caller commits."""
    await _apply_rate_limit(request, user.user_id)
    db = user.db
    agency_id = await listings_repo.published_listing_agency(db, slug)
    if agency_id is None:
        raise NotFound("listing not found")
    await set_db_scope(db, agency_id=agency_id)
    listing = await repo.get_listing_for_apply(db, slug)
    if listing is None or listing.status != "published":  # pragma: no cover - just checked
        raise NotFound("listing not found")
    if not listing.accepting_applications:
        raise Conflict("This listing is not accepting applications")
    if await repo.has_open_application(db, listing.id, user.user_id):
        raise Conflict("You already have an open application for this listing")
    account = await access_repo.get_user(db, user.user_id)
    if account is None:  # pragma: no cover - the session's user always exists
        raise NotFound("user not found")
    lead_email = str(account.email).lower()
    others = [j.email for j in body.joint_applicants] + [o.email for o in body.occupiers]
    if lead_email in others:
        raise BadRequest("Another person on the application cannot use your email address")

    await grant_membership(
        db, agency_id=agency_id, user_id=user.user_id, role_key="applicant", invited_by=None
    )
    application_id = await repo.insert_application(
        db,
        {
            "agency_id": agency_id,
            "listing_id": listing.id,
            "property_id": listing.property_id,
            "lead_user_id": user.user_id,
            "move_in_date": body.move_in_date,
            "children_count": body.children_count,
            "has_pets": body.has_pets,
            "pets_detail": body.pets_detail,
            "message": body.message,
        },
    )
    people: list[tuple[UUID, str]] = []

    async def add(kind: str, **values: object) -> None:
        person_id = await repo.insert_person(
            db, {"agency_id": agency_id, "application_id": application_id, "kind": kind, **values}
        )
        people.append((person_id, kind))

    await add(
        "lead",
        user_id=user.user_id,
        full_name=body.lead.full_name,
        email=lead_email,
        employment_status=body.lead.employment_status,
        annual_income_pence=body.lead.annual_income_pence,
    )
    for j in body.joint_applicants:
        await add(
            "joint_applicant",
            full_name=j.full_name,
            email=j.email,
            employment_status=j.employment_status,
            annual_income_pence=j.annual_income_pence,
        )
    for o in body.occupiers:
        await add("occupier", full_name=o.full_name, email=o.email)
    checks = 0
    for check_type in await repo.list_check_types(db):
        for person_id, kind in people:
            if check_type.applies_to == "applicants" and kind == "occupier":
                continue
            await repo.insert_pending_check(
                db, agency_id=agency_id, person_id=person_id, check_type_id=check_type.id
            )
            checks += 1
    await audit(
        db,
        agency_id=agency_id,
        actor_user_id=user.user_id,
        action="application.submit",
        outcome="allowed",
        target_type=KIND,
        target_id=str(application_id),
        metadata={"listing_id": str(listing.id), "people": len(people), "checks": checks},
    )
    row = await repo.get_application(db, application_id)
    if row is None:  # pragma: no cover - written in this transaction
        raise NotFound(f"{KIND} not found")
    viewer = Viewer(applicant_view=True, can_review=False, can_decide=False, can_withdraw=True)
    return await build_out(db, row, viewer)


async def build_out(db: AsyncSession, row: repo.ApplicationRow, viewer: Viewer) -> ApplicationOut:
    erased_app = row.erased_at is not None
    checks = [] if viewer.applicant_view else await repo.list_checks(db, row.id)
    people = []
    for p in await repo.list_people(db, row.id):
        erased = erased_app or p.user_erased or p.full_name == ""
        people.append(
            ApplicationPersonOut(
                id=p.id,
                kind=p.kind,
                full_name=display_name(p.full_name, erased=erased),
                email=display_email(p.email, erased=erased),
                employment_status=p.employment_status,
                annual_income_pence=p.annual_income_pence,
                checks=[
                    CheckOut(
                        check_type_key=c.check_type_key,
                        name=c.name,
                        required=row.jurisdiction in c.required_in,
                        status=c.status,
                        checked_by_name=c.checked_by_name,
                        checked_at=c.checked_at,
                        note=c.note,
                        follow_up_on=c.follow_up_on,
                    )
                    for c in checks
                    if c.person_id == p.id
                ],
            )
        )
    decision = None
    if row.decided_at is not None:
        decision = DecisionOut(
            decided_at=row.decided_at,
            decided_by_name=None if viewer.applicant_view else row.decided_by_name,
            reason=None if viewer.applicant_view else row.decision_reason,
        )
    return ApplicationOut(
        id=row.id,
        listing_id=row.listing_id,
        property_id=row.property_id,
        property_address=row.area_label if viewer.applicant_view else row.property_address,
        headline=row.headline,
        status=row.status,
        move_in_date=row.move_in_date,
        children_count=row.children_count,
        has_pets=row.has_pets,
        pets_detail=row.pets_detail,
        message=row.message,
        created_at=row.created_at,
        people=people,
        decision=decision,
        can_review=viewer.can_review,
        can_decide=viewer.can_decide,
        can_withdraw=viewer.can_withdraw,
        tenancy_id=None
        if viewer.applicant_view
        else await repo.tenancy_for_application(db, row.id),
    )


async def get_visible(
    ctx: Ctx, application_id: UUID, *, for_update: bool = False
) -> repo.ApplicationRow:
    await require_resource(ctx, KIND, application_id)
    row = await repo.get_application(ctx.db, application_id, for_update=for_update)
    if row is None:  # pragma: no cover - the resolver just saw it in this transaction
        raise NotFound(f"{KIND} not found")
    return row


async def get_application_detail(ctx: Ctx, application_id: UUID) -> ApplicationOut:
    row = await get_visible(ctx, application_id)
    return await build_out(ctx.db, row, await viewer_for(ctx, row))


async def withdraw(ctx: Ctx, application_id: UUID) -> None:
    row = await get_visible(ctx, application_id)
    if row.lead_user_id != ctx.user_id:
        raise NotFound(f"{KIND} not found")
    if not await repo.withdraw(ctx.db, application_id):
        raise Conflict("This application can no longer be withdrawn")
    await _audit(ctx, "application.withdraw", application_id, previous_status=row.status)


async def record_check(
    ctx: Ctx, application_id: UUID, person_id: UUID, check_type_key: str, body: CheckIn
) -> CheckOut:
    row = await get_visible(ctx, application_id, for_update=True)
    if row.status not in OPEN_APPLICATION_STATUSES:
        raise Conflict("Checks can only be recorded while the application is open")
    if not await repo.person_in_application(ctx.db, application_id, person_id):
        raise NotFound("person not found")
    recorded = await repo.record_check(
        ctx.db,
        person_id=person_id,
        check_type_key=check_type_key,
        status=body.status,
        checked_by=ctx.user_id,
        note=body.note,
        follow_up_on=body.follow_up_on,
    )
    if not recorded:
        raise NotFound("This check does not apply to this person")
    await repo.mark_under_review(ctx.db, application_id)
    await _audit(
        ctx,
        "application.check",
        application_id,
        person_id=str(person_id),
        check_type=check_type_key,
        status=body.status,
    )
    check = next(
        c
        for c in await repo.list_checks(ctx.db, application_id)
        if c.person_id == person_id and c.check_type_key == check_type_key
    )
    return CheckOut(
        check_type_key=check.check_type_key,
        name=check.name,
        required=row.jurisdiction in check.required_in,
        status=check.status,
        checked_by_name=check.checked_by_name,
        checked_at=check.checked_at,
        note=check.note,
        follow_up_on=check.follow_up_on,
    )


def _cursor(cursor: str | None) -> tuple[datetime, UUID] | None:
    if not cursor:
        return None
    ts, id_ = decode_cursor(cursor)
    try:
        return ts, UUID(id_)
    except ValueError as exc:
        raise BadRequest("invalid cursor") from exc


async def list_applications(
    ctx: Ctx, *, property_id: UUID | None, status: str | None, limit: int, cursor: str | None
) -> Page[ApplicationListItem]:
    rows = await repo.list_applications(
        ctx.db,
        visible=visible_ids(ctx, KIND),
        property_id=property_id,
        status=status,
        limit=limit + 1,
        after=_cursor(cursor),
    )
    more = len(rows) > limit
    rows = rows[:limit]
    next_cursor = encode_cursor(rows[-1].created_at, str(rows[-1].id)) if more else None
    applicant_view = ctx.has("applications.apply") and not ctx.has("applications.review")
    items = [
        ApplicationListItem(
            id=r.id,
            listing_id=r.listing_id,
            property_id=r.property_id,
            property_address=r.area_label if applicant_view else r.property_address,
            headline=r.headline,
            lead_name=r.lead_name,
            status=r.status,
            created_at=r.created_at,
        )
        for r in rows
    ]
    return Page[ApplicationListItem](items=items, next_cursor=next_cursor)


async def list_check_types(user: UserCtx) -> list[CheckTypeOut]:
    return [
        CheckTypeOut(key=c.key, name=c.name, applies_to=c.applies_to, required_in=c.required_in)
        for c in await repo.list_check_types(user.db)
    ]
```

- [ ] **Step 6: Write the resolver**

`backend/app/applications/resolver.py`:
```python
from uuid import UUID

from sqlalchemy import Select, or_, select

from app.applications.models import Application, ApplicationPerson
from app.auth.deps import Ctx
from app.properties.models import PropertyLandlord


class ApplicationResolver:
    """Agency-wide for `applications.review`; otherwise applications the caller is a person on
    (applicants), plus applications for properties the caller is a landlord of."""

    def visible_ids(self, ctx: Ctx) -> Select[tuple[UUID]] | None:
        if ctx.has("applications.review"):
            return None
        as_person = select(ApplicationPerson.application_id).where(
            ApplicationPerson.user_id == ctx.user_id
        )
        as_landlord = select(PropertyLandlord.property_id).where(
            PropertyLandlord.user_id == ctx.user_id
        )
        return select(Application.id).where(
            or_(Application.id.in_(as_person), Application.property_id.in_(as_landlord))
        )

    async def can_see(self, ctx: Ctx, resource_id: UUID) -> bool:
        stmt = select(Application.id).where(Application.id == resource_id)
        ids = self.visible_ids(ctx)
        if ids is not None:
            stmt = stmt.where(Application.id.in_(ids))
        return (await ctx.db.execute(stmt)).first() is not None
```

- [ ] **Step 7: Write the router**

`backend/app/applications/router.py`:
```python
import re
from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.applications import service
from app.applications.schemas import (
    ApplicationListItem,
    ApplicationOut,
    ApplicationStatus,
    ApplyIn,
    CheckIn,
    CheckOut,
    CheckTypeOut,
)
from app.auth.deps import Ctx, UserCtx, require, require_user
from app.core.errors import NotFound
from app.core.pagination import DEFAULT_LIMIT, Page, clamp_limit
from app.core.ratelimit import rate_limit

router = APIRouter(prefix="/api/v1", tags=["applications"])
SLUG = re.compile(r"[A-Za-z0-9]{12}")


@router.post(
    "/apply/{slug}",
    response_model=ApplicationOut,
    status_code=201,
    dependencies=[Depends(rate_limit("apply", "rate_limit_auth_per_minute"))],
)
async def apply(
    slug: str, body: ApplyIn, request: Request, user: UserCtx = Depends(require_user)
) -> ApplicationOut:
    """Works for a user-only session (no membership yet): the applicant membership is created
    here, in the listing's agency."""
    if not SLUG.fullmatch(slug):
        raise NotFound("listing not found")
    out = await service.apply(request, user, slug, body)
    await user.db.commit()
    return out


@router.get("/applications", response_model=Page[ApplicationListItem])
async def list_applications(
    property_id: UUID | None = None,
    status: ApplicationStatus | None = None,
    limit: int = DEFAULT_LIMIT,
    cursor: str | None = None,
    ctx: Ctx = Depends(require("applications.view")),
) -> Page[ApplicationListItem]:
    return await service.list_applications(
        ctx, property_id=property_id, status=status, limit=clamp_limit(limit), cursor=cursor
    )


@router.get("/applications/{application_id}", response_model=ApplicationOut)
async def get_application(
    application_id: UUID, ctx: Ctx = Depends(require("applications.view"))
) -> ApplicationOut:
    return await service.get_application_detail(ctx, application_id)


@router.post("/applications/{application_id}/withdraw", response_model=ApplicationOut)
async def withdraw_application(
    application_id: UUID, ctx: Ctx = Depends(require("applications.apply"))
) -> ApplicationOut:
    await service.withdraw(ctx, application_id)
    out = await service.get_application_detail(ctx, application_id)
    await ctx.db.commit()
    return out


@router.put(
    "/applications/{application_id}/people/{person_id}/checks/{check_type_key}",
    response_model=CheckOut,
)
async def record_check(
    application_id: UUID,
    person_id: UUID,
    check_type_key: str,
    body: CheckIn,
    ctx: Ctx = Depends(require("applications.review")),
) -> CheckOut:
    out = await service.record_check(ctx, application_id, person_id, check_type_key, body)
    await ctx.db.commit()
    return out


@router.get("/check-types", response_model=list[CheckTypeOut])
async def list_check_types(user: UserCtx = Depends(require_user)) -> list[CheckTypeOut]:
    return await service.list_check_types(user)
```

- [ ] **Step 8: Register the router and the `application` resolver**

`backend/app/main.py` (apply these insertions; each anchor line is unique in the file):

Immediately after the line `from app.access.router import router as access_router` insert:
```python
from app.applications.resolver import ApplicationResolver
from app.applications.router import router as applications_router
```

Immediately before the line `    return app` insert:
```python
    app.include_router(applications_router)
    register_resolver("application", ApplicationResolver())
```

- [ ] **Step 9: Run the tests to verify they pass**

Run: `cd backend && uv run pytest -q tests/integration/test_apply_api.py tests/integration/test_applications_api.py`
Expected: 32 passed.

- [ ] **Step 10: Lint and type-check**

Run: `cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app`
Expected: no findings; `Success: no issues found`.

- [ ] **Step 11: Commit**

```bash
git add backend/tests/integration/test_apply_api.py backend/tests/integration/test_applications_api.py backend/app/applications/schemas.py backend/app/applications/repository.py backend/app/applications/service.py backend/app/applications/resolver.py backend/app/applications/router.py backend/app/main.py
git commit -m "feat(backend): applications API with apply, reduced applicant view, withdraw and checks

Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task B11: Decisions - approve/reject, decide rule, draft tenancy creation

**Depends on:** B8, B10 (wave 6).

**Files:**
- Create: `backend/app/applications/decisions.py`
- Modify: `backend/app/applications/schemas.py`, `backend/app/applications/router.py`
- Test: `backend/tests/integration/test_decisions_api.py`

**Interfaces:**
- Consumes: `decide_allowed`, `get_visible`, `KIND`, applications repository (B10); `create_draft_tenancy`, `TenantSpec` (B8); `get_property_for_update`, `is_landlord_of` (B7); `audit`, `require`, `Ctx` (Foundation).
- Produces:
  - `POST /api/v1/applications/{application_id}/approve` (`applications.decide`) -> `ApproveOut`; `POST /api/v1/applications/{application_id}/reject` (`applications.decide`, `RejectIn`) -> `ApplicationOut`.
  - `app.applications.decisions.approve(ctx, application_id) -> UUID`, `reject(ctx, application_id, reason) -> None`.
  - Audit actions `application.approve` (`tenancy_id`), `application.reject` (`previous_status`; the reason is never in audit metadata), and denied rows for both with `{"reason": "approval_authority"}`.
  - Module names (signatures as in the code below):
    - `app.applications.decisions`: `DEFAULT_NOTICE_PERIOD_DAYS`, `async approve(ctx: Ctx, application_id: UUID) -> UUID`, `async reject(ctx: Ctx, application_id: UUID, reason: str) -> None`

Rules implemented here. Both decisions check the resolver (404), lock the property, apply the decide rule, then lock the application. Decide rule: when the property's `approval_authority` is `agency`, callers with `applications.review` (agency admin and staff) decide; when it is `landlord`, only a landlord of the property decides. A caller with `applications.decide` who fails the rule gets 403 with a committed denied audit row. Only open applications can be decided (409). Approving needs every check whose type is required in the property's jurisdiction to be `passed` or `not_required` (409); optional checks never block. Approval sets `approved`, `decided_by`, `decided_at`, creates a draft tenancy through `create_draft_tenancy` (start = move-in date, rent and frequency from the listing, notice 30 days, `application_id` set) whose tenants are the lead (user, lead) and every joint applicant (their user when linked, else an invite row with name and email); occupiers are not tenants. The listing stops accepting applications; other open applications stay open and can still be decided. The status change is a conditional update on an open status under the row lock, so of two concurrent approvals exactly one wins and the other gets 409; everything rolls back if the draft cannot be created (for example an archived property, 409). Rejecting needs a reason of 1 to 2000 characters, stored as the internal decision reason.

- [ ] **Step 1: Write the failing tests**

`backend/tests/integration/test_decisions_api.py`:
```python
import asyncio
from datetime import date, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import bearer_for_role
from tests.factories import (
    add_application_person,
    audit_rows,
    create_agency,
    create_application,
    create_application_check,
    create_landlord_link,
    create_listing,
    create_membership,
    create_property,
    create_user,
)
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
MOVE_IN = date.today() + timedelta(days=45)


async def _world(
    engine: AsyncEngine,
    *,
    authority: str = "landlord",
    jurisdiction: str = "england",
    checks: str = "pending",
) -> dict[str, Any]:
    """An application with a lead (applicant member), a joint applicant and an occupier,
    each with a Right to Rent check, plus optional affordability checks for applicants."""
    agency = await create_agency(engine)
    prop = await create_property(
        engine, agency, approval_authority=authority, jurisdiction=jurisdiction
    )
    landlord = await create_user(engine, full_name="Lorna Landlord")
    await create_membership(engine, agency, landlord, "landlord")
    await create_landlord_link(engine, agency, prop, landlord)
    listing = await create_listing(
        engine, agency, prop, status="published", rent_pence=152000, rent_frequency="monthly"
    )
    lead = await create_user(engine, full_name="Amelia Grant")
    await create_membership(engine, agency, lead, "applicant")
    application = await create_application(
        engine, agency, listing, lead, move_in_date=MOVE_IN, lead_full_name="Amelia Grant"
    )
    async with engine.connect() as conn:
        lead_person = (
            await conn.execute(
                text("SELECT id FROM application_people WHERE application_id = :a"),
                {"a": application},
            )
        ).scalar_one()
    joint = await add_application_person(
        engine,
        agency,
        application,
        kind="joint_applicant",
        full_name="Sam Grant",
        email="sam@example.com",
        employment_status="employed",
    )
    occupier = await add_application_person(
        engine, agency, application, kind="occupier", full_name="Ben Grant"
    )
    for person in (lead_person, joint, occupier):
        await create_application_check(
            engine,
            agency,
            person,
            "right_to_rent",
            status=checks,
            checked_by=landlord if checks != "pending" else None,
        )
    for person in (lead_person, joint):
        await create_application_check(engine, agency, person, "affordability")
    return {
        "agency": agency,
        "property": prop,
        "landlord": landlord,
        "listing": listing,
        "application": application,
        "lead": lead,
        "people": {"lead": lead_person, "joint": joint, "occupier": occupier},
    }


async def _caller(
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    engine: AsyncEngine,
    world: dict[str, Any],
    who: str,
) -> dict[str, str]:
    if who == "landlord":
        caller = await bearer_for_role(
            issuer, idp, engine, "landlord", world["agency"], world["landlord"]
        )
    else:
        caller = await bearer_for_role(issuer, idp, engine, who, world["agency"])
    headers: dict[str, str] = caller["headers"]
    return headers


@pytest.mark.parametrize(
    ("who", "authority", "allowed"),
    [
        ("landlord", "landlord", True),
        ("landlord", "agency", False),
        ("agency_staff", "agency", True),
        ("agency_staff", "landlord", False),
        ("agency_admin", "agency", True),
        ("agency_admin", "landlord", False),
    ],
)
@pytest.mark.parametrize("action", ["approve", "reject"])
async def test_decide_rule_matrix(
    client: AsyncClient,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
    who: str,
    authority: str,
    allowed: bool,
    action: str,
) -> None:
    world = await _world(migrator_engine, authority=authority, checks="passed")
    h = await _caller(issuer, idp, migrator_engine, world, who)
    body = {"reason": "Income too low for the rent"} if action == "reject" else None
    r = await client.post(
        f"/api/v1/applications/{world['application']}/{action}", headers=h, json=body
    )
    if allowed:
        assert r.status_code == 200, r.text
    else:
        assert r.status_code == 403, r.text
        denied = await audit_rows(migrator_engine, world["agency"], f"application.{action}")
        assert [(d["outcome"], d["metadata"]) for d in denied] == [
            ("denied", {"reason": "approval_authority"})
        ]


async def test_landlord_of_another_property_cannot_see_or_decide(
    client: AsyncClient,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    world = await _world(migrator_engine, checks="passed")
    stranger = await bearer_for_role(issuer, idp, migrator_engine, "landlord", world["agency"])
    r = await client.post(
        f"/api/v1/applications/{world['application']}/approve", headers=stranger["headers"]
    )
    assert r.status_code == 404


async def test_approve_blocked_until_required_checks_pass(
    client: AsyncClient,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    world = await _world(migrator_engine)
    staff = await bearer_for_role(issuer, idp, migrator_engine, "agency_staff", world["agency"])
    h = await _caller(issuer, idp, migrator_engine, world, "landlord")
    url = f"/api/v1/applications/{world['application']}/approve"
    blocked = await client.post(url, headers=h)
    assert blocked.status_code == 409 and "required checks" in blocked.json()["detail"]
    statuses = {"lead": "passed", "joint": "passed", "occupier": "not_required"}
    for name, person in world["people"].items():
        r = await client.put(
            f"/api/v1/applications/{world['application']}/people/{person}/checks/right_to_rent",
            headers=staff["headers"],
            json={"status": statuses[name]},
        )
        assert r.status_code == 200, r.text
    # Optional affordability checks are still pending: they do not block.
    r = await client.post(url, headers=h)
    assert r.status_code == 200, r.text


async def test_right_to_rent_does_not_block_outside_england(
    client: AsyncClient,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    world = await _world(migrator_engine, jurisdiction="wales")
    h = await _caller(issuer, idp, migrator_engine, world, "landlord")
    r = await client.post(f"/api/v1/applications/{world['application']}/approve", headers=h)
    assert r.status_code == 200, r.text


async def test_approve_creates_draft_tenancy_with_all_joint_applicants(
    client: AsyncClient,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    world = await _world(migrator_engine, checks="passed")
    agency = world["agency"]
    competing = await create_application(
        migrator_engine, agency, world["listing"], await create_user(migrator_engine)
    )
    h = await _caller(issuer, idp, migrator_engine, world, "landlord")
    r = await client.post(f"/api/v1/applications/{world['application']}/approve", headers=h)
    assert r.status_code == 200, r.text
    tenancy_id = r.json()["tenancy_id"]

    staff = await bearer_for_role(issuer, idp, migrator_engine, "agency_staff", agency)
    t = (await client.get(f"/api/v1/tenancies/{tenancy_id}", headers=staff["headers"])).json()
    assert (t["status"], t["start_date"], t["end_date"]) == ("draft", MOVE_IN.isoformat(), None)
    assert (t["rent_pence"], t["rent_frequency"], t["notice_period_days"]) == (
        152000,
        "monthly",
        30,
    )
    assert t["application_id"] == str(world["application"])
    tenants = [
        (x["full_name"], x["user_id"], x["is_lead"], x["pending_invite"]) for x in t["tenants"]
    ]
    assert tenants == [
        ("Amelia Grant", str(world["lead"]), True, False),
        ("Sam Grant", None, False, True),  # joint applicant without an account: an invite row
    ]  # the occupier is not a tenant
    async with migrator_engine.connect() as conn:
        listing = (
            await conn.execute(
                text("SELECT status, accepting_applications FROM listings WHERE id = :l"),
                {"l": world["listing"]},
            )
        ).one()
        decided = (
            await conn.execute(
                text("SELECT status, decided_by, decided_at FROM applications WHERE id = :a"),
                {"a": world["application"]},
            )
        ).one()
    assert tuple(listing) == ("published", False)
    assert decided[0] == "approved" and decided[1] == world["landlord"] and decided[2]
    approve = (await audit_rows(migrator_engine, agency, "application.approve"))[-1]
    assert approve["metadata"] == {"tenancy_id": tenancy_id}
    other = await client.get(f"/api/v1/applications/{competing}", headers=staff["headers"])
    assert other.json()["status"] == "submitted"  # stays open until decided
    detail = await client.get(f"/api/v1/applications/{world['application']}", headers=h)
    assert detail.json()["tenancy_id"] == tenancy_id and detail.json()["can_decide"] is False


async def test_concurrent_approve_exactly_one_wins(
    client: AsyncClient,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    world = await _world(migrator_engine, authority="agency", checks="passed")
    a = await _caller(issuer, idp, migrator_engine, world, "agency_staff")
    b = await _caller(issuer, idp, migrator_engine, world, "agency_admin")
    url = f"/api/v1/applications/{world['application']}/approve"
    results = await asyncio.gather(client.post(url, headers=a), client.post(url, headers=b))
    assert sorted(r.status_code for r in results) == [200, 409]
    async with migrator_engine.connect() as conn:
        tenancies = (
            await conn.execute(
                text("SELECT count(*) FROM tenancies WHERE application_id = :a"),
                {"a": world["application"]},
            )
        ).scalar_one()
    assert tenancies == 1


async def test_reject_needs_reason_and_hides_it_from_applicant_and_audit(
    client: AsyncClient,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    world = await _world(migrator_engine, authority="agency")
    staff = await _caller(issuer, idp, migrator_engine, world, "agency_staff")
    url = f"/api/v1/applications/{world['application']}/reject"
    assert (await client.post(url, headers=staff, json={"reason": "   "})).status_code == 422
    r = await client.post(url, headers=staff, json={"reason": "References were poor"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "rejected"
    assert r.json()["decision"]["reason"] == "References were poor"
    rej = (await audit_rows(migrator_engine, world["agency"], "application.reject"))[-1]
    assert rej["metadata"] == {"previous_status": "submitted"}
    applicant = await bearer_for_role(
        issuer, idp, migrator_engine, "applicant", world["agency"], world["lead"]
    )
    seen = (
        await client.get(
            f"/api/v1/applications/{world['application']}", headers=applicant["headers"]
        )
    ).json()
    assert seen["status"] == "rejected" and seen["decision"]["reason"] is None
    again = await client.post(url, headers=staff, json={"reason": "Twice"})
    assert again.status_code == 409


async def test_decisions_on_withdrawn_application_conflict_and_applicant_cannot_decide(
    client: AsyncClient,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    world = await _world(migrator_engine, authority="agency", checks="passed")
    applicant = await bearer_for_role(
        issuer, idp, migrator_engine, "applicant", world["agency"], world["lead"]
    )
    url = f"/api/v1/applications/{world['application']}"
    assert (await client.post(f"{url}/approve", headers=applicant["headers"])).status_code == 403
    assert (await client.post(f"{url}/withdraw", headers=applicant["headers"])).status_code == 200
    staff = await _caller(issuer, idp, migrator_engine, world, "agency_staff")
    assert (await client.post(f"{url}/approve", headers=staff)).status_code == 409
    r = await client.post(f"{url}/reject", headers=staff, json={"reason": "x"})
    assert r.status_code == 409


async def test_approve_on_archived_property_conflicts(
    client: AsyncClient,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    world = await _world(migrator_engine, checks="passed")
    async with migrator_engine.begin() as conn:
        await conn.execute(
            text("UPDATE properties SET archived_at = now() WHERE id = :p"),
            {"p": world["property"]},
        )
    h = await _caller(issuer, idp, migrator_engine, world, "landlord")
    r = await client.post(f"/api/v1/applications/{world['application']}/approve", headers=h)
    assert r.status_code == 409
    async with migrator_engine.connect() as conn:
        status = (
            await conn.execute(
                text("SELECT status FROM applications WHERE id = :a"), {"a": world["application"]}
            )
        ).scalar_one()
    assert status == "submitted"  # the whole approval rolled back
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `cd backend && uv run pytest -q tests/integration/test_decisions_api.py`
Expected: FAIL - `POST /api/v1/applications/{application_id}/approve` and `/reject` return 404 (no routes yet).

- [ ] **Step 3: Add the decision schemas**

`backend/app/applications/schemas.py` (apply this change):
```diff
--- a/backend/app/applications/schemas.py
+++ b/backend/app/applications/schemas.py
@@ -163,3 +163,18 @@
     name: str
     applies_to: AppliesTo
     required_in: list[str]
+
+
+class RejectIn(BaseModel):
+    """Internal reason (never shown to the applicant, never put in audit metadata)."""
+
+    reason: str = Field(min_length=1, max_length=2000)
+
+    @field_validator("reason", mode="before")
+    @classmethod
+    def _strip(cls, value: str) -> str:
+        return value.strip() if isinstance(value, str) else value
+
+
+class ApproveOut(BaseModel):
+    tenancy_id: UUID
```

- [ ] **Step 4: Write the decisions module**

`backend/app/applications/decisions.py`:
```python
"""Approve and reject (spec 5.2). Both lock the property, then the application, and change the
status with a conditional update, so of two concurrent decisions exactly one wins."""

from uuid import UUID

from sqlalchemy import func, update

from app.access.service import audit
from app.applications import repository as repo
from app.applications.models import OPEN_APPLICATION_STATUSES, Application
from app.applications.service import KIND, decide_allowed, get_visible
from app.auth.deps import Ctx
from app.core.errors import Conflict, Forbidden
from app.listings.models import Listing
from app.properties import repository as property_repo
from app.properties.service import get_property_for_update
from app.tenancies.service import TenantSpec, create_draft_tenancy

DEFAULT_NOTICE_PERIOD_DAYS = 30


async def _decide_guard(ctx: Ctx, application_id: UUID, action: str) -> repo.ApplicationRow:
    """Resolver check, property lock, decide rule (denials audited), application lock."""
    row = await get_visible(ctx, application_id)
    prop = await get_property_for_update(ctx, row.property_id)
    is_landlord = await property_repo.is_landlord_of(ctx.db, row.property_id, ctx.user_id)
    if not decide_allowed(ctx, approval_authority=prop.approval_authority, is_landlord=is_landlord):
        await audit(
            ctx.db,
            agency_id=ctx.agency_id,
            actor_user_id=ctx.user_id,
            action=action,
            outcome="denied",
            target_type=KIND,
            target_id=str(application_id),
            metadata={"reason": "approval_authority"},
        )
        await ctx.db.commit()
        raise Forbidden(
            "Applications for this property are decided by the "
            + ("landlord" if prop.approval_authority == "landlord" else "agency")
        )
    locked = await repo.get_application(ctx.db, application_id, for_update=True)
    if locked is None or locked.status not in OPEN_APPLICATION_STATUSES:
        raise Conflict("This application has already been decided or withdrawn")
    return locked


async def _set_decision(ctx: Ctx, application_id: UUID, status: str, reason: str | None) -> None:
    stmt = (
        update(Application)
        .where(Application.id == application_id, Application.status.in_(OPEN_APPLICATION_STATUSES))
        .values(
            status=status,
            decided_by=ctx.user_id,
            decided_at=func.now(),
            decision_reason=reason,
            updated_at=func.now(),
        )
        .returning(Application.id)
    )
    if (await ctx.db.execute(stmt)).first() is None:  # pragma: no cover - row is locked
        raise Conflict("This application has already been decided or withdrawn")


async def approve(ctx: Ctx, application_id: UUID) -> UUID:
    """Approve: required checks done, draft tenancy for the lead and every joint applicant,
    listing stops accepting applications. Returns the new tenancy id."""
    row = await _decide_guard(ctx, application_id, "application.approve")
    checks = await repo.list_checks(ctx.db, application_id)
    outstanding = [
        c
        for c in checks
        if row.jurisdiction in c.required_in and c.status not in ("passed", "not_required")
    ]
    if outstanding:
        raise Conflict("Complete the required checks before approving")
    people = await repo.list_people(ctx.db, application_id)
    tenants = [
        TenantSpec(user_id=p.user_id, full_name=None, email=None, is_lead=p.kind == "lead")
        if p.user_id is not None
        else TenantSpec(user_id=None, full_name=p.full_name, email=p.email, is_lead=False)
        for p in people
        if p.kind in ("lead", "joint_applicant")
    ]
    await _set_decision(ctx, application_id, "approved", None)
    tenancy_id = await create_draft_tenancy(
        ctx,
        property_id=row.property_id,
        start_date=row.move_in_date,
        end_date=None,
        rent_pence=row.listing_rent_pence,
        rent_frequency=row.listing_rent_frequency,
        notice_period_days=DEFAULT_NOTICE_PERIOD_DAYS,
        tenants=tenants,
        application_id=application_id,
    )
    await ctx.db.execute(
        update(Listing)
        .where(Listing.id == row.listing_id)
        .values(accepting_applications=False, updated_at=func.now())
    )
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action="application.approve",
        outcome="allowed",
        target_type=KIND,
        target_id=str(application_id),
        metadata={"tenancy_id": str(tenancy_id)},
    )
    return tenancy_id


async def reject(ctx: Ctx, application_id: UUID, reason: str) -> None:
    row = await _decide_guard(ctx, application_id, "application.reject")
    await _set_decision(ctx, application_id, "rejected", reason)
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action="application.reject",
        outcome="allowed",
        target_type=KIND,
        target_id=str(application_id),
        metadata={"previous_status": row.status},
    )
```

- [ ] **Step 5: Add the routes**

`backend/app/applications/router.py` (apply this change):
```diff
--- a/backend/app/applications/router.py
+++ b/backend/app/applications/router.py
@@ -3,15 +3,17 @@
 
 from fastapi import APIRouter, Depends, Request
 
-from app.applications import service
+from app.applications import decisions, service
 from app.applications.schemas import (
     ApplicationListItem,
     ApplicationOut,
     ApplicationStatus,
     ApplyIn,
+    ApproveOut,
     CheckIn,
     CheckOut,
     CheckTypeOut,
+    RejectIn,
 )
 from app.auth.deps import Ctx, UserCtx, require, require_user
 from app.core.errors import NotFound
@@ -86,6 +88,25 @@
     return out
 
 
+@router.post("/applications/{application_id}/approve", response_model=ApproveOut)
+async def approve_application(
+    application_id: UUID, ctx: Ctx = Depends(require("applications.decide"))
+) -> ApproveOut:
+    tenancy_id = await decisions.approve(ctx, application_id)
+    await ctx.db.commit()
+    return ApproveOut(tenancy_id=tenancy_id)
+
+
+@router.post("/applications/{application_id}/reject", response_model=ApplicationOut)
+async def reject_application(
+    application_id: UUID, body: RejectIn, ctx: Ctx = Depends(require("applications.decide"))
+) -> ApplicationOut:
+    await decisions.reject(ctx, application_id, body.reason)
+    out = await service.get_application_detail(ctx, application_id)
+    await ctx.db.commit()
+    return out
+
+
 @router.get("/check-types", response_model=list[CheckTypeOut])
 async def list_check_types(user: UserCtx = Depends(require_user)) -> list[CheckTypeOut]:
     return await service.list_check_types(user)
```

- [ ] **Step 6: Run the tests to verify they pass**

Run: `cd backend && uv run pytest -q tests/integration/test_decisions_api.py`
Expected: 20 passed.

- [ ] **Step 7: Lint and type-check**

Run: `cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app`
Expected: no findings; `Success: no issues found`.

- [ ] **Step 8: Commit**

```bash
git add backend/tests/integration/test_decisions_api.py backend/app/applications/decisions.py backend/app/applications/schemas.py backend/app/applications/router.py
git commit -m "feat(backend): approve and reject applications with the decide rule and draft tenancy creation

Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task B12: People record, erasure, `retry-erasure-disable`

**Depends on:** B5, B10 (wave 6).

**Files:**
- Create: `backend/migrations/versions/0007_people.py`, `backend/app/people/__init__.py`, `backend/app/people/schemas.py`, `backend/app/people/repository.py`, `backend/app/people/erasure.py`, `backend/app/people/service.py`, `backend/app/people/router.py`
- Modify: `backend/app/main.py`, `backend/app/cli.py`
- Test: `backend/tests/integration/test_people_api.py`

**Interfaces:**
- Consumes: `disable_user` on `IdentityProvider`, `FakeIdentityProvider.disabled` / `.disable_failures` (B5); applications, tenancies, properties tables and models (B2, B3); `property_address_expr` (B8); `display_name`, `display_email` (B7); `set_db_scope`, `audit`, `require`, `Ctx` (Foundation); `app.state.idp`.
- Produces:
  - `GET /api/v1/people/{user_id}` (`people.view`) -> `PersonOut`; `POST /api/v1/people/{user_id}/erase` (`personal_data.erase`, `EraseIn`) -> `PersonOut` (the erased record).
  - Overview contract: `blank_application_personal_data(db, *, application_ids)` (used by B13), `erase_person(ctx, idp, *, user_id, confirm_name)`.
  - Migration `0007`: owner-only policy `memberships_owner_select` and `SECURITY DEFINER` function `person_other_agency_membership(uuid) -> boolean` (EXECUTE to `app_user`).
  - CLI `python -m app.cli retry-erasure-disable <user_id>`; `cli._run(args, settings, idp=None)`; `APP_USER_COMMANDS` (commands that run as `app_user`).
  - `erasure.RETRY_DELAYS_SECONDS`, `BLOCKER_TEXT`, `RetryRefused`, `disable_identity`, `retry_erasure_disable`, `erase_blockers`.
  - Audit actions `person.erase` (counts only), `person.erase.idp_disable` (denied after the final failed attempt; allowed, with no agency, when the CLI retry succeeds).
  - Module names (signatures as in the code below):
    - `app.people.schemas`: `PersonMembershipOut`, `PersonTenancyOut`, `PersonApplicationOut`, `PersonOut`, `EraseIn`
    - `app.people.repository`: `STAFF_PERMISSION`, `UserRecord`, `LinkRow`, `async is_known_to_agency(db: AsyncSession, agency_id: UUID, user_id: UUID) -> bool`, `async get_user_record(db: AsyncSession, user_id: UUID, *, for_update: bool=False) -> UserRecord | None`, `async memberships(db: AsyncSession, agency_id: UUID, user_id: UUID) -> list[tuple[str, str]]`, `async tenancies(db: AsyncSession, user_id: UUID) -> list[LinkRow]`, `async applications(db: AsyncSession, user_id: UUID) -> list[LinkRow]`, `async has_active_tenancy(db: AsyncSession, user_id: UUID) -> bool`, `async has_open_application(db: AsyncSession, user_id: UUID) -> bool`, `async has_other_agency_membership(db: AsyncSession, user_id: UUID) -> bool`, `async is_staff_member(db: AsyncSession, agency_id: UUID, user_id: UUID) -> bool`, `async led_application_ids(db: AsyncSession, user_id: UUID) -> list[UUID]`
    - `app.people.erasure`: `RETRY_DELAYS_SECONDS`, `BLOCKER_TEXT`, `async blank_application_personal_data(db: AsyncSession, *, application_ids: list[UUID]) -> None`, `async erase_blockers(ctx: Ctx, user: repo.UserRecord) -> list[str]`, `async disable_identity(idp: IdentityProvider, sub: str) -> bool`, `async erase_person(ctx: Ctx, idp: IdentityProvider, *, user_id: UUID, confirm_name: str) -> None`, `RetryRefused`, `async retry_erasure_disable(db: AsyncSession, idp: IdentityProvider, user_id: UUID) -> None`
    - `app.people.service`: `async get_person_detail(ctx: Ctx, user_id: UUID) -> PersonOut`
    - `app.people.router`: `async get_person(user_id: UUID, ctx: Ctx=Depends(require('people.view'))) -> PersonOut`, `async erase_person(user_id: UUID, body: EraseIn, request: Request, ctx: Ctx=Depends(require('personal_data.erase'))) -> PersonOut`

Rules implemented here. A person is visible to an agency when they have any membership row there (any status) or appear in its application people, tenancy tenants or property landlords; anyone else is 404 for both routes. The record lists this agency's non-removed memberships, tenancies and applications only. `erase_blockers` codes: `active_tenancy` (tenant of an active tenancy), `open_application` (person of an open application), `other_agency` (active or pending membership in any other agency, answered by the boolean function so no other agency's rows are read), `staff_member` (an active or pending membership whose role holds `people.view`), `already_erased` (alone). `can_erase` needs `personal_data.erase` and no blocker. Erase: blockers -> 409 with the reasons in words; `confirm_name` (trimmed) must equal the current full name exactly -> 400. Fields blanked in one transaction: `users` (full name '', phone NULL, email `erased+<id>@invalid`, `erased_at`); every application the person leads through `blank_application_personal_data` (all people's names, emails, employment and income; message, pets detail, check notes; decision reason '' when rejected else NULL; `erased_at`), including withdrawn ones; their own person rows on other applications (by user id or email); tenancy invite rows with their email (name and email ''; the draft then shows "Erased person" and cannot activate until the row is replaced); their memberships in this agency become `removed`. After the commit the identity-provider user is disabled: one attempt and three retries (`RETRY_DELAYS_SECONDS`); after the final failure the error is logged and a denied `person.erase.idp_disable` row is written for the operator, who runs `retry-erasure-disable`, which works as `app_user`, refuses unknown or not-erased users, and records an allowed row with no agency.

- [ ] **Step 1: Write the failing tests**

`backend/tests/integration/test_people_api.py`:
```python
import argparse
import json
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app import cli
from app.core.config import Settings
from app.people import erasure
from tests.auth_helpers import bearer_for_role
from tests.factories import (
    add_application_person,
    add_tenancy_tenant,
    audit_rows,
    create_agency,
    create_application,
    create_application_check,
    create_listing,
    create_membership,
    create_property,
    create_tenancy,
    create_user,
)
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
NAME = "Amelia Grant"


@pytest.fixture(autouse=True)
def _no_retry_delay(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(erasure, "RETRY_DELAYS_SECONDS", (0.0, 0.0, 0.0))


@pytest.fixture
async def admin(
    idp: FakeIdentityProvider, issuer: FakeIssuer, migrator_engine: AsyncEngine
) -> dict[str, Any]:
    return await bearer_for_role(issuer, idp, migrator_engine, "agency_admin")


async def _person(engine: AsyncEngine, agency: UUID) -> dict[str, Any]:
    """An applicant with a rejected and a withdrawn application, a joint-applicant row on
    someone else's application, a row matching their email only, and a draft-tenancy invite."""
    email = f"amelia-{uuid4().hex[:8]}@example.com"
    sub = f"sub-{uuid4()}"
    user = await create_user(engine, email=email, sub=sub, full_name=NAME)
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE users SET phone = '07700 900123' WHERE id = :u"), {"u": user}
        )
    await create_membership(engine, agency, user, "applicant")
    prop = await create_property(engine, agency, address_line1="15 Alder Court")
    listing = await create_listing(engine, agency, prop, status="published")
    rejected = await create_application(
        engine,
        agency,
        listing,
        user,
        status="rejected",
        lead_full_name=NAME,
        lead_email=email,
        decision_reason="Poor references from a named landlord",
    )
    withdrawn = await create_application(
        engine, agency, listing, user, status="withdrawn", lead_full_name=NAME, lead_email=email
    )
    joint = await add_application_person(
        engine,
        agency,
        rejected,
        kind="joint_applicant",
        full_name="Sam Grant",
        email="sam@example.com",
        employment_status="employed",
        annual_income_pence=3000000,
    )
    await create_application_check(
        engine, agency, joint, "right_to_rent", status="failed", checked_by=user
    )
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        await conn.execute(
            text(
                "UPDATE application_checks SET note = 'Visa expired' "
                "WHERE application_person_id = :p"
            ),
            {"p": joint},
        )
        await conn.execute(
            text("UPDATE applications SET message = 'Hello', pets_detail = 'A cat' WHERE id = :a"),
            {"a": rejected},
        )
    someone = await create_user(engine)
    other_app = await create_application(engine, agency, listing, someone, status="rejected")
    as_joint = await add_application_person(
        engine,
        agency,
        other_app,
        kind="joint_applicant",
        full_name=NAME,
        user_id=user,
        email=email,
        employment_status="student",
    )
    by_email = await add_application_person(
        engine, agency, other_app, kind="occupier", full_name="A. Grant", email=email.upper()
    )
    draft = await create_tenancy(engine, agency, await create_property(engine, agency))
    invite = await add_tenancy_tenant(
        engine, agency, draft, invite_full_name=NAME, invite_email=email, is_lead=True
    )
    return {
        "user": user,
        "sub": sub,
        "email": email,
        "rejected": rejected,
        "withdrawn": withdrawn,
        "joint": joint,
        "as_joint": as_joint,
        "by_email": by_email,
        "invite": invite,
        "other_app": other_app,
    }


async def test_person_record_lists_only_this_agency(
    client: AsyncClient,
    admin: dict[str, Any],
    migrator_engine: AsyncEngine,
) -> None:
    agency = admin["agency"]
    p = await _person(migrator_engine, agency)
    other = await create_agency(migrator_engine)
    await create_membership(migrator_engine, other, p["user"], "tenant", status="removed")
    r = await client.get(f"/api/v1/people/{p['user']}", headers=admin["headers"])
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["full_name"], body["email"], body["phone"], body["erased"]) == (
        NAME,
        p["email"],
        "07700 900123",
        False,
    )
    assert body["memberships"] == [{"role_key": "applicant", "status": "active"}]
    assert {a["id"] for a in body["applications"]} == {
        str(p["rejected"]),
        str(p["withdrawn"]),
        str(p["other_app"]),
    }
    assert body["applications"][0]["property_address"].startswith("15 Alder Court")
    assert body["tenancies"] == []
    assert body["can_erase"] is True and body["erase_blockers"] == []


async def test_unknown_or_other_agency_person_is_not_found(
    client: AsyncClient, admin: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    other = await create_agency(migrator_engine)
    stranger = await create_user(migrator_engine)
    await create_membership(migrator_engine, other, stranger, "tenant")
    for user_id in (stranger, uuid4()):
        assert (
            await client.get(f"/api/v1/people/{user_id}", headers=admin["headers"])
        ).status_code == 404
        r = await client.post(
            f"/api/v1/people/{user_id}/erase",
            headers=admin["headers"],
            json={"confirm_name": "Test User"},
        )
        assert r.status_code == 404


async def test_staff_can_view_but_not_erase_and_landlord_cannot_view(
    client: AsyncClient,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    staff = await bearer_for_role(issuer, idp, migrator_engine, "agency_staff")
    agency = staff["agency"]
    p = await _person(migrator_engine, agency)
    seen = await client.get(f"/api/v1/people/{p['user']}", headers=staff["headers"])
    assert seen.status_code == 200 and seen.json()["can_erase"] is False
    r = await client.post(
        f"/api/v1/people/{p['user']}/erase", headers=staff["headers"], json={"confirm_name": NAME}
    )
    assert r.status_code == 403
    landlord = await bearer_for_role(issuer, idp, migrator_engine, "landlord", agency)
    assert (
        await client.get(f"/api/v1/people/{p['user']}", headers=landlord["headers"])
    ).status_code == 403
    denied = {
        d["action"] for d in await audit_rows(migrator_engine, agency) if d["outcome"] == "denied"
    }
    assert {"permission.personal_data.erase", "permission.people.view"} <= denied


async def test_erase_blanks_every_listed_field(
    client: AsyncClient,
    admin: dict[str, Any],
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    agency = admin["agency"]
    p = await _person(migrator_engine, agency)
    r = await client.post(
        f"/api/v1/people/{p['user']}/erase",
        headers=admin["headers"],
        json={"confirm_name": f" {NAME} "},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["full_name"], body["email"], body["phone"], body["erased"]) == (
        "Erased person",
        None,
        None,
        True,
    )
    assert body["memberships"] == [] and body["erase_blockers"] == ["already_erased"]
    assert body["can_erase"] is False

    async with migrator_engine.connect() as conn:
        user = (
            await conn.execute(
                text("SELECT full_name, phone, email::text, erased_at FROM users WHERE id = :u"),
                {"u": p["user"]},
            )
        ).one()
        people = (
            await conn.execute(
                text(
                    "SELECT id, full_name, email, employment_status, annual_income_pence "
                    "FROM application_people WHERE application_id = ANY(:a) OR user_id = :u "
                    "OR id = :e"
                ),
                {"a": [p["rejected"], p["withdrawn"]], "u": p["user"], "e": p["by_email"]},
            )
        ).all()
        apps = (
            await conn.execute(
                text(
                    "SELECT id, message, pets_detail, decision_reason, erased_at, status "
                    "FROM applications WHERE id = ANY(:a)"
                ),
                {"a": [p["rejected"], p["withdrawn"]]},
            )
        ).all()
        note = (
            await conn.execute(
                text("SELECT note FROM application_checks WHERE application_person_id = :p"),
                {"p": p["joint"]},
            )
        ).scalar_one()
        invite = (
            await conn.execute(
                text("SELECT invite_full_name, invite_email FROM tenancy_tenants WHERE id = :i"),
                {"i": p["invite"]},
            )
        ).one()
        memberships = (
            (
                await conn.execute(
                    text("SELECT status FROM memberships WHERE user_id = :u AND agency_id = :a"),
                    {"u": p["user"], "a": agency},
                )
            )
            .scalars()
            .all()
        )
    assert (user[0], user[1], user[2]) == ("", None, f"erased+{p['user']}@invalid") and user[3]
    assert {row[0] for row in people} >= {p["joint"], p["as_joint"], p["by_email"]}
    assert all(row[1:] == ("", None, None, None) for row in people)
    for _id, message, pets, reason, erased_at, status in apps:
        assert (message, pets) == (None, None) and erased_at is not None
        assert reason == ("" if status == "rejected" else None)
    assert note is None and tuple(invite) == ("", "")
    assert set(memberships) == {"removed"}
    assert idp.disabled == [p["sub"]]
    erase = (await audit_rows(migrator_engine, agency, "person.erase"))[-1]
    assert erase["target_id"] == str(p["user"]) and erase["target_type"] == "person"
    assert erase["metadata"] == {
        "applications_erased": 2,
        "invites_erased": 1,
        "memberships_removed": 1,
    }
    assert await audit_rows(migrator_engine, agency, "person.erase.idp_disable") == []
    # Erased people render as "Erased person" in lists.
    listed = await client.get("/api/v1/applications", headers=admin["headers"])
    names = {i["id"]: i["lead_name"] for i in listed.json()["items"]}
    assert names[str(p["rejected"])] == "Erased person"


@pytest.mark.parametrize(
    "blocker",
    ["active_tenancy", "open_application", "other_agency", "other_agency_pending", "staff_member"],
)
async def test_erase_refusals(
    client: AsyncClient,
    admin: dict[str, Any],
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    blocker: str,
) -> None:
    agency = admin["agency"]
    user = await create_user(migrator_engine, full_name=NAME)
    await create_membership(migrator_engine, agency, user, "tenant")
    if blocker == "active_tenancy":
        tenancy = await create_tenancy(
            migrator_engine, agency, await create_property(migrator_engine, agency), status="active"
        )
        await add_tenancy_tenant(migrator_engine, agency, tenancy, user_id=user, is_lead=True)
    elif blocker == "open_application":
        listing = await create_listing(
            migrator_engine,
            agency,
            await create_property(migrator_engine, agency),
            status="published",
        )
        await create_application(migrator_engine, agency, listing, user, status="under_review")
    elif blocker.startswith("other_agency"):
        status = "pending" if blocker.endswith("pending") else "active"
        await create_membership(
            migrator_engine, await create_agency(migrator_engine), user, "tenant", status=status
        )
    elif blocker == "staff_member":
        await create_membership(migrator_engine, agency, user, "agency_staff", status="pending")
    expected = "other_agency" if blocker.startswith("other_agency") else blocker
    seen = (await client.get(f"/api/v1/people/{user}", headers=admin["headers"])).json()
    assert seen["erase_blockers"] == [expected] and seen["can_erase"] is False
    r = await client.post(
        f"/api/v1/people/{user}/erase", headers=admin["headers"], json={"confirm_name": NAME}
    )
    assert r.status_code == 409
    assert erasure.BLOCKER_TEXT[expected] in r.json()["detail"]
    assert idp.disabled == []


async def test_erase_needs_the_exact_current_name_and_only_once(
    client: AsyncClient, admin: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    p = await _person(migrator_engine, admin["agency"])
    url = f"/api/v1/people/{p['user']}/erase"
    wrong = await client.post(url, headers=admin["headers"], json={"confirm_name": "amelia grant"})
    assert wrong.status_code == 400
    assert (
        await client.post(url, headers=admin["headers"], json={"confirm_name": NAME})
    ).status_code == 200
    again = await client.post(url, headers=admin["headers"], json={"confirm_name": NAME})
    assert again.status_code == 409
    assert again.json()["detail"] == (
        "This person's data can't be erased: their personal data has already been erased"
    )


async def test_identity_disable_is_retried_then_succeeds(
    client: AsyncClient,
    admin: dict[str, Any],
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    p = await _person(migrator_engine, admin["agency"])
    idp.disable_failures = 3  # first attempt and two retries fail, the last retry works
    r = await client.post(
        f"/api/v1/people/{p['user']}/erase", headers=admin["headers"], json={"confirm_name": NAME}
    )
    assert r.status_code == 200
    assert idp.disabled == [p["sub"]] and idp.disable_failures == 0
    assert await audit_rows(migrator_engine, admin["agency"], "person.erase.idp_disable") == []


async def test_identity_disable_final_failure_is_audited_and_retried_by_cli(
    client: AsyncClient,
    admin: dict[str, Any],
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    settings: Settings,
    capsys: pytest.CaptureFixture[str],
) -> None:
    agency = admin["agency"]
    p = await _person(migrator_engine, agency)
    idp.disable_failures = 4
    r = await client.post(
        f"/api/v1/people/{p['user']}/erase", headers=admin["headers"], json={"confirm_name": NAME}
    )
    assert r.status_code == 200 and r.json()["erased"] is True  # the erasure itself committed
    assert idp.disabled == []
    failed = await audit_rows(migrator_engine, agency, "person.erase.idp_disable")
    assert [(f["outcome"], f["target_id"]) for f in failed] == [("denied", str(p["user"]))]

    await cli._run(
        argparse.Namespace(command="retry-erasure-disable", user_id=p["user"]), settings, idp=idp
    )
    assert json.loads(capsys.readouterr().out) == {"user_id": str(p["user"]), "disabled": True}
    assert idp.disabled == [p["sub"]]
    async with migrator_engine.connect() as conn:
        global_row = (
            await conn.execute(
                text(
                    "SELECT outcome FROM audit_log WHERE agency_id IS NULL "
                    "AND action = 'person.erase.idp_disable' AND target_id = :t"
                ),
                {"t": str(p["user"])},
            )
        ).scalar_one()
    assert global_row == "allowed"


async def test_cli_retry_refuses_a_person_who_was_not_erased(
    migrator_engine: AsyncEngine, settings: Settings, idp: FakeIdentityProvider
) -> None:
    user = await create_user(migrator_engine)
    with pytest.raises(erasure.RetryRefused, match="not been erased"):
        await cli._run(
            argparse.Namespace(command="retry-erasure-disable", user_id=user), settings, idp=idp
        )
    with pytest.raises(erasure.RetryRefused, match="no such user"):
        await cli._run(
            argparse.Namespace(command="retry-erasure-disable", user_id=uuid4()), settings, idp=idp
        )


def test_cli_main_reports_a_refused_retry_on_stderr(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def refuse(args: argparse.Namespace, s: Settings) -> None:
        raise erasure.RetryRefused("this person has not been erased; nothing to retry")

    monkeypatch.setattr(cli, "_run", refuse)
    monkeypatch.setattr("sys.argv", ["app.cli", "retry-erasure-disable", str(uuid4())])
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 1
    assert "not been erased" in capsys.readouterr().err


async def test_other_agency_function_needs_scope_and_answers_only_a_boolean(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    a, b = await create_agency(migrator_engine), await create_agency(migrator_engine)
    user = await create_user(migrator_engine)
    await create_membership(migrator_engine, a, user, "applicant")
    await create_membership(migrator_engine, b, user, "tenant", status="pending")
    async with app_engine.begin() as conn:
        unscoped = (
            await conn.execute(text("SELECT person_other_agency_membership(:u)"), {"u": user})
        ).scalar_one()
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(a)})
        scoped = (
            await conn.execute(text("SELECT person_other_agency_membership(:u)"), {"u": user})
        ).scalar_one()
        # app_user itself still cannot read agency B's memberships.
        visible_b = (
            await conn.execute(
                text("SELECT count(*) FROM memberships WHERE agency_id = :b"), {"b": b}
            )
        ).scalar_one()
    assert (unscoped, scoped, visible_b) == (False, True, 0)
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `cd backend && uv run pytest -q tests/integration/test_people_api.py`
Expected: FAIL - collection stops with `ModuleNotFoundError: No module named 'app.people'`.

- [ ] **Step 3: Write migration 0007**

`backend/migrations/versions/0007_people.py`:
```python
"""people: lookup of a person's memberships in other agencies (for the erasure refusal)

Revision ID: 0007
Revises: 0006
"""

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

AGENCY = "nullif(current_setting('app.agency_id', true), '')::uuid"

UPGRADE = [
    # Lets the owner (and so the SECURITY DEFINER function below) read memberships across
    # agencies. app_user never gets this policy.
    "CREATE POLICY memberships_owner_select ON memberships FOR SELECT TO app_migrator USING (true)",
    # True when the person holds an active or pending membership in an agency other than the
    # caller's current scope. Returns only a boolean, and only for the scoped agency.
    f"""
    CREATE FUNCTION person_other_agency_membership(p_user uuid) RETURNS boolean
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $fn$
        SELECT {AGENCY} IS NOT NULL AND EXISTS (
          SELECT 1 FROM memberships
          WHERE user_id = p_user AND agency_id <> {AGENCY} AND status IN ('active', 'pending')
        )
    $fn$
    """,  # noqa: S608 - constants only, no user input
    "REVOKE ALL ON FUNCTION person_other_agency_membership(uuid) FROM PUBLIC",
    "GRANT EXECUTE ON FUNCTION person_other_agency_membership(uuid) TO app_user",
]


def upgrade() -> None:
    for stmt in UPGRADE:
        op.execute(stmt)


def downgrade() -> None:
    op.execute("DROP FUNCTION person_other_agency_membership(uuid)")
    op.execute("DROP POLICY memberships_owner_select ON memberships")
```

- [ ] **Step 4: Create the package**

`backend/app/people/__init__.py`: an empty file.

- [ ] **Step 5: Write the schemas**

`backend/app/people/schemas.py`:
```python
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.applications.schemas import ApplicationStatus
from app.properties.schemas import MembershipStatusOut, TenancyStatus

EraseBlocker = Literal[
    "active_tenancy", "open_application", "other_agency", "staff_member", "already_erased"
]


class PersonMembershipOut(BaseModel):
    role_key: str
    status: MembershipStatusOut


class PersonTenancyOut(BaseModel):
    id: UUID
    property_address: str
    status: TenancyStatus


class PersonApplicationOut(BaseModel):
    id: UUID
    property_address: str
    status: ApplicationStatus


class PersonOut(BaseModel):
    """A person as this agency knows them. Never shows other agencies' data."""

    user_id: UUID
    full_name: str
    email: str | None
    phone: str | None
    erased: bool
    memberships: list[PersonMembershipOut]
    tenancies: list[PersonTenancyOut]
    applications: list[PersonApplicationOut]
    can_erase: bool
    erase_blockers: list[EraseBlocker]


class EraseIn(BaseModel):
    confirm_name: str = Field(min_length=1, max_length=200)
```

- [ ] **Step 6: Write the repository**

`backend/app/people/repository.py`:
```python
"""Person lookups. Every query runs under the caller's agency scope (row-level security), so
only this agency's rows are seen; other agencies are reached only through the boolean
`person_other_agency_membership` function."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import exists, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.access.models import Membership, Permission, Role, User, role_permissions
from app.applications.models import OPEN_APPLICATION_STATUSES, Application, ApplicationPerson
from app.properties.address import property_address_expr
from app.properties.models import Property, PropertyLandlord
from app.tenancies.models import Tenancy, TenancyTenant

STAFF_PERMISSION = "people.view"  # held only by agency staff roles


@dataclass(frozen=True)
class UserRecord:
    id: UUID
    cognito_sub: str
    full_name: str
    email: str
    phone: str | None
    erased_at: datetime | None


@dataclass(frozen=True)
class LinkRow:
    id: UUID
    property_address: str
    status: str


async def is_known_to_agency(db: AsyncSession, agency_id: UUID, user_id: UUID) -> bool:
    """Any membership (even removed), application person, tenancy tenant or landlord link."""
    stmt = select(
        or_(
            exists().where(Membership.agency_id == agency_id, Membership.user_id == user_id),
            exists().where(ApplicationPerson.user_id == user_id),
            exists().where(TenancyTenant.user_id == user_id),
            exists().where(PropertyLandlord.user_id == user_id),
        )
    )
    return bool((await db.execute(stmt)).scalar_one())


async def get_user_record(
    db: AsyncSession, user_id: UUID, *, for_update: bool = False
) -> UserRecord | None:
    stmt = select(
        User.id, User.cognito_sub, User.full_name, User.email, User.phone, User.erased_at
    ).where(User.id == user_id)
    if for_update:
        stmt = stmt.with_for_update(of=User)
    row = (await db.execute(stmt)).one_or_none()
    return UserRecord(*row) if row else None


async def memberships(db: AsyncSession, agency_id: UUID, user_id: UUID) -> list[tuple[str, str]]:
    stmt = (
        select(Role.key, Membership.status)
        .join(Role, Role.id == Membership.role_id)
        .where(
            Membership.agency_id == agency_id,
            Membership.user_id == user_id,
            Membership.status != "removed",
        )
        .order_by(Role.id)
    )
    return [(r[0], r[1]) for r in await db.execute(stmt)]


async def tenancies(db: AsyncSession, user_id: UUID) -> list[LinkRow]:
    stmt = (
        select(Tenancy.id, property_address_expr(), Tenancy.status)
        .join(TenancyTenant, TenancyTenant.tenancy_id == Tenancy.id)
        .join(Property, Property.id == Tenancy.property_id)
        .where(TenancyTenant.user_id == user_id)
        .order_by(Tenancy.start_date.desc(), Tenancy.id)
    )
    return [LinkRow(*r) for r in await db.execute(stmt)]


async def applications(db: AsyncSession, user_id: UUID) -> list[LinkRow]:
    stmt = (
        select(Application.id, property_address_expr(), Application.status)
        .join(ApplicationPerson, ApplicationPerson.application_id == Application.id)
        .join(Property, Property.id == Application.property_id)
        .where(ApplicationPerson.user_id == user_id)
        .order_by(Application.created_at.desc(), Application.id)
    )
    return [LinkRow(*r) for r in await db.execute(stmt)]


async def has_active_tenancy(db: AsyncSession, user_id: UUID) -> bool:
    stmt = select(
        exists().where(
            TenancyTenant.user_id == user_id,
            TenancyTenant.tenancy_id == Tenancy.id,
            Tenancy.status == "active",
        )
    )
    return bool((await db.execute(stmt)).scalar_one())


async def has_open_application(db: AsyncSession, user_id: UUID) -> bool:
    stmt = select(
        exists().where(
            ApplicationPerson.user_id == user_id,
            ApplicationPerson.application_id == Application.id,
            Application.status.in_(OPEN_APPLICATION_STATUSES),
        )
    )
    return bool((await db.execute(stmt)).scalar_one())


async def has_other_agency_membership(db: AsyncSession, user_id: UUID) -> bool:
    stmt = text("SELECT person_other_agency_membership(:u)")
    return bool((await db.execute(stmt, {"u": user_id})).scalar_one())


async def is_staff_member(db: AsyncSession, agency_id: UUID, user_id: UUID) -> bool:
    """An active or pending membership whose role carries a staff-only permission."""
    stmt = select(
        exists().where(
            Membership.agency_id == agency_id,
            Membership.user_id == user_id,
            Membership.status.in_(("active", "pending")),
            role_permissions.c.role_id == Membership.role_id,
            role_permissions.c.permission_id == Permission.id,
            Permission.key == STAFF_PERMISSION,
        )
    )
    return bool((await db.execute(stmt)).scalar_one())


async def led_application_ids(db: AsyncSession, user_id: UUID) -> list[UUID]:
    stmt = select(Application.id).where(Application.lead_user_id == user_id)
    return list((await db.execute(stmt)).scalars())
```

- [ ] **Step 7: Write the erasure module**

`backend/app/people/erasure.py`:
```python
"""Personal-data erasure (spec 5.5) and the shared application blanking used by retention.

Field list blanked by `erase_person`:
- users: full_name -> '', phone -> NULL, email -> 'erased+<id>@invalid', erased_at set.
- application_people rows of the person (by user id or matching email): full_name -> '',
  email, employment_status, annual_income_pence -> NULL.
- applications they lead, via `blank_application_personal_data` (all statuses, including
  withdrawn): every person row as above, message and pets_detail -> NULL, decision_reason ->
  '' (rejected) or NULL, check notes -> NULL, erased_at set.
- tenancy invite rows with their email (only drafts have invite rows): invite_full_name and
  invite_email -> ''. The draft then shows "Erased person" and cannot be activated until the
  row is replaced.
- memberships in this agency: removed.
After the commit the identity-provider user is disabled (retried); a final failure is audited
as `person.erase.idp_disable` (denied) for `python -m app.cli retry-erasure-disable <user_id>`.
"""

import asyncio
import logging
from uuid import UUID

from botocore.exceptions import BotoCoreError, ClientError
from sqlalchemy import case, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.access.models import Membership, User
from app.access.service import audit
from app.applications.models import Application, ApplicationCheck, ApplicationPerson
from app.auth.deps import Ctx
from app.auth.idp import IdentityProvider
from app.core.db import set_db_scope
from app.core.errors import BadRequest, Conflict, NotFound
from app.people import repository as repo
from app.tenancies.models import TenancyTenant

log = logging.getLogger(__name__)

# One attempt plus three retries.
RETRY_DELAYS_SECONDS: tuple[float, ...] = (0.5, 1.0, 2.0)

# Refusal reasons in words, for the 409 detail shown to the admin.
BLOCKER_TEXT = {
    "active_tenancy": "they have an active tenancy",
    "open_application": "they have an open application",
    "other_agency": "they have access to another agency",
    "staff_member": "they are a member of agency staff",
    "already_erased": "their personal data has already been erased",
}


async def blank_application_personal_data(db: AsyncSession, *, application_ids: list[UUID]) -> None:
    """Blank the personal fields of these applications and all their people. Needs the agency
    scope. Ids, statuses and dates stay so the history (and audit trail) still makes sense."""
    if not application_ids:
        return
    people = select(ApplicationPerson.id).where(
        ApplicationPerson.application_id.in_(application_ids)
    )
    await db.execute(
        update(ApplicationPerson)
        .where(ApplicationPerson.application_id.in_(application_ids))
        .values(
            full_name="",
            email=None,
            employment_status=None,
            annual_income_pence=None,
            updated_at=func.now(),
        )
    )
    await db.execute(
        update(ApplicationCheck)
        .where(ApplicationCheck.application_person_id.in_(people))
        .values(note=None)
    )
    await db.execute(
        update(Application)
        .where(Application.id.in_(application_ids))
        .values(
            message=None,
            pets_detail=None,
            decision_reason=case((Application.status == "rejected", ""), else_=None),
            erased_at=func.now(),
            updated_at=func.now(),
        )
    )


async def erase_blockers(ctx: Ctx, user: repo.UserRecord) -> list[str]:
    if user.erased_at is not None:
        return ["already_erased"]
    blockers = []
    if await repo.has_active_tenancy(ctx.db, user.id):
        blockers.append("active_tenancy")
    if await repo.has_open_application(ctx.db, user.id):
        blockers.append("open_application")
    if await repo.has_other_agency_membership(ctx.db, user.id):
        blockers.append("other_agency")
    if await repo.is_staff_member(ctx.db, ctx.agency_id, user.id):
        blockers.append("staff_member")
    return blockers


async def disable_identity(idp: IdentityProvider, sub: str) -> bool:
    """Disable the identity-provider user: one attempt plus retries. True on success."""
    for attempt in range(len(RETRY_DELAYS_SECONDS) + 1):
        try:
            await idp.disable_user(sub)
            return True
        except (ClientError, BotoCoreError) as exc:
            log.warning(
                "identity provider disable failed",
                extra={"fields": {"attempt": attempt + 1, "error_type": type(exc).__name__}},
            )
            if attempt < len(RETRY_DELAYS_SECONDS):
                await asyncio.sleep(RETRY_DELAYS_SECONDS[attempt])
    return False


async def erase_person(
    ctx: Ctx, idp: IdentityProvider, *, user_id: UUID, confirm_name: str
) -> None:
    """Erase in one transaction (committed here), then disable the identity-provider user.
    On return the session is scoped to the caller's agency again, ready for reads."""
    if not await repo.is_known_to_agency(ctx.db, ctx.agency_id, user_id):
        raise NotFound("person not found")
    user = await repo.get_user_record(ctx.db, user_id, for_update=True)
    if user is None:  # pragma: no cover - known to the agency implies the row exists
        raise NotFound("person not found")
    blockers = await erase_blockers(ctx, user)
    if blockers:
        reasons = "; ".join(BLOCKER_TEXT[b] for b in blockers)
        raise Conflict(f"This person's data can't be erased: {reasons}")
    if confirm_name.strip() != user.full_name:
        raise BadRequest("The name you typed does not match this person's current name")

    email = user.email.lower()
    led = await repo.led_application_ids(ctx.db, user_id)
    await blank_application_personal_data(ctx.db, application_ids=led)
    await ctx.db.execute(
        update(ApplicationPerson)
        .where(
            (ApplicationPerson.user_id == user_id) | (func.lower(ApplicationPerson.email) == email)
        )
        .values(
            full_name="",
            email=None,
            employment_status=None,
            annual_income_pence=None,
            updated_at=func.now(),
        )
    )
    invites = (
        await ctx.db.execute(
            update(TenancyTenant)
            .where(TenancyTenant.user_id.is_(None), TenancyTenant.invite_email == email)
            .values(invite_full_name="", invite_email="")
            .returning(TenancyTenant.id)
        )
    ).all()
    removed = (
        await ctx.db.execute(
            update(Membership)
            .where(
                Membership.agency_id == ctx.agency_id,
                Membership.user_id == user_id,
                Membership.status != "removed",
            )
            .values(status="removed", updated_at=func.now())
            .returning(Membership.id)
        )
    ).all()
    await ctx.db.execute(
        update(User)
        .where(User.id == user_id)
        .values(
            full_name="",
            phone=None,
            email=f"erased+{user_id}@invalid",
            erased_at=func.now(),
            updated_at=func.now(),
        )
    )
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action="person.erase",
        outcome="allowed",
        target_type="person",
        target_id=str(user_id),
        metadata={
            "applications_erased": len(led),
            "invites_erased": len(invites),
            "memberships_removed": len(removed),
        },
    )
    await ctx.db.commit()

    if not await disable_identity(idp, user.cognito_sub):
        log.error(
            "erased person's sign-in could not be disabled",
            extra={"fields": {"user_id": str(user_id)}},
        )
        await set_db_scope(ctx.db, agency_id=ctx.agency_id, user_id=ctx.user_id)
        await audit(
            ctx.db,
            agency_id=ctx.agency_id,
            actor_user_id=ctx.user_id,
            action="person.erase.idp_disable",
            outcome="denied",
            target_type="person",
            target_id=str(user_id),
            metadata={"retry": "python -m app.cli retry-erasure-disable"},
        )
        await ctx.db.commit()
    await set_db_scope(ctx.db, agency_id=ctx.agency_id, user_id=ctx.user_id)


class RetryRefused(Exception):
    """The retry cannot run: unknown or not-erased person, or the provider still fails."""


async def retry_erasure_disable(db: AsyncSession, idp: IdentityProvider, user_id: UUID) -> None:
    """Operator retry of the post-erasure disable. Audited with no agency (it is global)."""
    user = await repo.get_user_record(db, user_id)
    if user is None:
        raise RetryRefused("no such user")
    if user.erased_at is None:
        raise RetryRefused("this person has not been erased; nothing to retry")
    if not await disable_identity(idp, user.cognito_sub):
        raise RetryRefused("the identity provider still refuses; try again later")
    await audit(
        db,
        agency_id=None,
        actor_user_id=None,
        action="person.erase.idp_disable",
        outcome="allowed",
        target_type="person",
        target_id=str(user_id),
    )
```

- [ ] **Step 8: Write the service**

`backend/app/people/service.py`:
```python
from uuid import UUID

from app.auth.deps import Ctx
from app.core.display import display_email, display_name
from app.core.errors import NotFound
from app.people import repository as repo
from app.people.erasure import erase_blockers
from app.people.schemas import (
    PersonApplicationOut,
    PersonMembershipOut,
    PersonOut,
    PersonTenancyOut,
)


async def get_person_detail(ctx: Ctx, user_id: UUID) -> PersonOut:
    if not await repo.is_known_to_agency(ctx.db, ctx.agency_id, user_id):
        raise NotFound("person not found")
    user = await repo.get_user_record(ctx.db, user_id)
    if user is None:  # pragma: no cover - known to the agency implies the row exists
        raise NotFound("person not found")
    erased = user.erased_at is not None
    blockers = await erase_blockers(ctx, user)
    return PersonOut(
        user_id=user.id,
        full_name=display_name(user.full_name, erased=erased),
        email=display_email(user.email, erased=erased),
        phone=None if erased else user.phone,
        erased=erased,
        memberships=[
            PersonMembershipOut(role_key=role, status=status)
            for role, status in await repo.memberships(ctx.db, ctx.agency_id, user_id)
        ],
        tenancies=[
            PersonTenancyOut(id=t.id, property_address=t.property_address, status=t.status)
            for t in await repo.tenancies(ctx.db, user_id)
        ],
        applications=[
            PersonApplicationOut(id=a.id, property_address=a.property_address, status=a.status)
            for a in await repo.applications(ctx.db, user_id)
        ],
        can_erase=ctx.has("personal_data.erase") and not blockers,
        erase_blockers=blockers,
    )
```

- [ ] **Step 9: Write the router**

`backend/app/people/router.py`:
```python
from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.auth.deps import Ctx, require
from app.people import erasure, service
from app.people.schemas import EraseIn, PersonOut

router = APIRouter(prefix="/api/v1/people", tags=["people"])


@router.get("/{user_id}", response_model=PersonOut)
async def get_person(user_id: UUID, ctx: Ctx = Depends(require("people.view"))) -> PersonOut:
    return await service.get_person_detail(ctx, user_id)


@router.post("/{user_id}/erase", response_model=PersonOut)
async def erase_person(
    user_id: UUID,
    body: EraseIn,
    request: Request,
    ctx: Ctx = Depends(require("personal_data.erase")),
) -> PersonOut:
    """Commits inside the service (the identity-provider disable runs after the commit)."""
    await erasure.erase_person(
        ctx, request.app.state.idp, user_id=user_id, confirm_name=body.confirm_name
    )
    return await service.get_person_detail(ctx, user_id)
```

- [ ] **Step 10: Register the router**

`backend/app/main.py` (apply these insertions; each anchor line is unique in the file):

Immediately before the line `from app.properties.resolver import PropertyResolver` insert:
```python
from app.people.router import router as people_router
```

Immediately before the line `    return app` insert:
```python
    app.include_router(people_router)
```

- [ ] **Step 11: Add the `retry-erasure-disable` command**

`backend/app/cli.py` (apply this change):
```diff
--- a/backend/app/cli.py
+++ b/backend/app/cli.py
@@ -17,6 +17,7 @@
 from app.auth.idp import CognitoIdentityProvider, IdentityProvider
 from app.core.config import Settings, get_settings
 from app.core.db import set_db_scope
+from app.people.erasure import RetryRefused, retry_erasure_disable
 
 
 class SeedRefused(Exception):
@@ -95,8 +96,19 @@
     path.write_text(json.dumps(spec, indent=2, sort_keys=True) + "\n")
 
 
-async def _run(args: argparse.Namespace, settings: Settings) -> None:
-    engine = create_async_engine(settings.migrator_database_url, hide_parameters=True)
+# Maintenance commands run as the runtime role (subject to row-level security), not the owner.
+APP_USER_COMMANDS = frozenset({"retry-erasure-disable"})
+
+
+async def _run(
+    args: argparse.Namespace, settings: Settings, idp: IdentityProvider | None = None
+) -> None:
+    url = (
+        settings.database_url
+        if args.command in APP_USER_COMMANDS
+        else settings.migrator_database_url
+    )
+    engine = create_async_engine(url, hide_parameters=True)
     try:
         if args.command == "seed-agency":
             agency_id, membership_id = await seed_agency(
@@ -113,6 +125,12 @@
                 raise SystemExit("PP_APP_USER_PASSWORD must be set (16+ characters)")
             await set_app_user_password(engine, password)
             print("app_user password updated")
+        elif args.command == "retry-erasure-disable":
+            async with engine.begin() as conn:
+                await retry_erasure_disable(
+                    AsyncSession(bind=conn), idp or CognitoIdentityProvider(settings), args.user_id
+                )
+            print(json.dumps({"user_id": str(args.user_id), "disabled": True}))
     finally:
         await engine.dispose()
 
@@ -125,6 +143,8 @@
     seed.add_argument("--admin-email", required=True)
     seed.add_argument("--admin-name", required=True)
     sub.add_parser("set-app-user-password")
+    retry = sub.add_parser("retry-erasure-disable")
+    retry.add_argument("user_id", type=UUID)
     exp = sub.add_parser("export-openapi")
     exp.add_argument("--out", required=True, type=Path)
     args = parser.parse_args()
@@ -133,7 +153,7 @@
         return
     try:
         asyncio.run(_run(args, get_settings()))
-    except SeedRefused as exc:
+    except (SeedRefused, RetryRefused) as exc:
         print(f"error: {exc}", file=sys.stderr)
         raise SystemExit(1) from None
```

- [ ] **Step 12: Run the tests to verify they pass**

Run: `cd backend && uv run pytest -q tests/integration/test_people_api.py`
Expected: 15 passed.

- [ ] **Step 13: Lint and type-check**

Run: `cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app`
Expected: no findings; `Success: no issues found`.

- [ ] **Step 14: Commit**

```bash
git add backend/tests/integration/test_people_api.py backend/migrations/versions/0007_people.py backend/app/people/__init__.py backend/app/people/schemas.py backend/app/people/repository.py backend/app/people/erasure.py backend/app/people/service.py backend/app/people/router.py backend/app/main.py backend/app/cli.py
git commit -m "feat(backend): person record, personal-data erasure and retry-erasure-disable command

Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task B13: Retention - `purge-applications`

**Depends on:** B12 (wave 7).

**Files:**
- Create: `backend/migrations/versions/0008_retention.py`, `backend/app/people/retention.py`
- Modify: `backend/app/cli.py`
- Test: `backend/tests/integration/test_retention.py`

**Interfaces:**
- Consumes: `blank_application_personal_data` (B12); `remove_role_membership` (B5); `audit`, `set_db_scope` (Foundation); setting `application_retention_days`; `cli._run`, `APP_USER_COMMANDS` (B12).
- Produces:
  - CLI `python -m app.cli purge-applications` (prints `{"purged": n}`), run daily by the infra lane.
  - `app.people.retention.purge_applications(engine, *, retention_days, now=None) -> int`, `purge_agency(db, agency_id, *, retention_days, now) -> int`.
  - Migration `0008`: `SECURITY DEFINER` function `agencies_for_maintenance() RETURNS SETOF uuid` (EXECUTE to `app_user`).
  - Audit action `application.purge` (no actor; metadata `retention_days` only).
  - Module names (signatures as in the code below):
    - `app.people.retention`: `async purge_agency(db: AsyncSession, agency_id: UUID, *, retention_days: int, now: datetime) -> int`, `async purge_applications(engine: AsyncEngine, *, retention_days: int, now: datetime | None=None) -> int`

Rules implemented here. The job runs as `app_user` (row-level security applies). It gets the agency ids from `agencies_for_maintenance()` and handles each agency in its own transaction under that agency's scope. An application is purged when it is `rejected` (counted from `decided_at`) or `withdrawn` (counted from `withdrawn_at`), not yet erased, and older than `application_retention_days`. Purging applies the same blanking as erasure to the application rows only, writes one `application.purge` row per application, and removes the lead's `applicant` membership in that agency when they lead no other unerased application there. Users are never deleted. Running it again purges nothing (erased applications are skipped).

- [ ] **Step 1: Write the failing tests**

`backend/tests/integration/test_retention.py`:
```python
import argparse
import json
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app import cli
from app.core.config import Settings
from app.people.retention import purge_applications
from tests.factories import (
    add_application_person,
    audit_rows,
    create_agency,
    create_application,
    create_application_check,
    create_listing,
    create_membership,
    create_property,
    create_user,
)

pytestmark = pytest.mark.integration
NOW = datetime(2027, 6, 1, 3, 0, tzinfo=UTC)
DAYS = 180


async def _ended(
    engine: AsyncEngine, agency: UUID, listing: UUID, lead: UUID, status: str, age_days: int
) -> UUID:
    application = await create_application(
        engine, agency, listing, lead, status=status, lead_full_name="Amelia Grant"
    )
    column = "decided_at" if status in ("rejected", "approved") else "withdrawn_at"
    async with engine.begin() as conn:
        await conn.execute(
            text(f"UPDATE applications SET {column} = :t, message = 'Hello' WHERE id = :a"),  # noqa: S608
            {"t": NOW - timedelta(days=age_days), "a": application},
        )
    return application


async def _world(engine: AsyncEngine) -> dict[str, Any]:
    agency = await create_agency(engine)
    listing = await create_listing(
        engine, agency, await create_property(engine, agency), status="published"
    )
    old_lead = await create_user(engine)
    await create_membership(engine, agency, old_lead, "applicant")
    keeps_lead = await create_user(engine)
    await create_membership(engine, agency, keeps_lead, "applicant")
    old_rejected = await _ended(engine, agency, listing, old_lead, "rejected", DAYS + 1)
    old_withdrawn = await _ended(engine, agency, listing, old_lead, "withdrawn", DAYS + 30)
    joint = await add_application_person(
        engine,
        agency,
        old_rejected,
        kind="joint_applicant",
        full_name="Sam Grant",
        email="sam@example.com",
        employment_status="employed",
        annual_income_pence=100,
    )
    await create_application_check(
        engine, agency, joint, "right_to_rent", status="failed", checked_by=old_lead
    )
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE application_checks SET note = 'Visa expired' "
                "WHERE application_person_id = :p"
            ),
            {"p": joint},
        )
    keeps_old = await _ended(engine, agency, listing, keeps_lead, "rejected", DAYS + 5)
    keeps_recent = await _ended(engine, agency, listing, keeps_lead, "withdrawn", DAYS - 1)
    approved_old = await _ended(engine, agency, listing, await create_user(engine), "approved", 900)
    submitted = await create_application(engine, agency, listing, await create_user(engine))
    return {
        "agency": agency,
        "old_lead": old_lead,
        "keeps_lead": keeps_lead,
        "purged": {old_rejected, old_withdrawn, keeps_old},
        "kept": {keeps_recent, approved_old, submitted},
        "old_rejected": old_rejected,
    }


async def _applications(engine: AsyncEngine, ids: set[UUID]) -> dict[UUID, tuple[Any, ...]]:
    async with engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT a.id, a.erased_at IS NOT NULL, a.message, a.decision_reason, "
                "array_agg(p.full_name ORDER BY p.kind) "
                "FROM applications a JOIN application_people p ON p.application_id = a.id "
                "WHERE a.id = ANY(:ids) GROUP BY a.id"
            ),
            {"ids": list(ids)},
        )
        return {r[0]: tuple(r[1:]) for r in rows}


async def _applicant_status(engine: AsyncEngine, agency: UUID, user: UUID) -> str:
    async with engine.connect() as conn:
        status: str = (
            await conn.execute(
                text(
                    "SELECT m.status FROM memberships m JOIN roles r ON r.id = m.role_id "
                    "WHERE m.agency_id = :a AND m.user_id = :u AND r.key = 'applicant'"
                ),
                {"a": agency, "u": user},
            )
        ).scalar_one()
    return status


async def test_purge_blanks_only_expired_ended_applications(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    world = await _world(migrator_engine)
    purged = await purge_applications(app_engine, retention_days=DAYS, now=NOW)
    assert purged >= 3  # other tests' agencies may hold expired rows too
    rows = await _applications(migrator_engine, world["purged"] | world["kept"])
    for application in world["purged"]:
        erased, message, reason, names = rows[application]
        assert (erased, message) == (True, None) and set(names) == {""}
        assert reason in ("", None)
    for application in world["kept"]:
        assert rows[application][0] is False and rows[application][1] in ("Hello", None)
    async with migrator_engine.connect() as conn:
        joint = (
            await conn.execute(
                text(
                    "SELECT p.email, p.employment_status, p.annual_income_pence, c.note "
                    "FROM application_people p JOIN application_checks c "
                    "ON c.application_person_id = p.id WHERE p.application_id = :a"
                ),
                {"a": world["old_rejected"]},
            )
        ).one()
    assert tuple(joint) == (None, None, None, None)
    audits = await audit_rows(migrator_engine, world["agency"], "application.purge")
    assert {a["target_id"] for a in audits} == {str(i) for i in world["purged"]}
    assert all(a["actor_user_id"] is None for a in audits)
    assert all(a["metadata"] == {"retention_days": DAYS} for a in audits)
    # Lead with nothing left loses the applicant membership; the other lead keeps it.
    assert await _applicant_status(migrator_engine, world["agency"], world["old_lead"]) == "removed"
    assert (
        await _applicant_status(migrator_engine, world["agency"], world["keeps_lead"]) == "active"
    )
    async with migrator_engine.connect() as conn:
        users = (
            await conn.execute(
                text("SELECT count(*) FROM users WHERE id = ANY(:u)"),
                {"u": [world["old_lead"], world["keeps_lead"]]},
            )
        ).scalar_one()
    assert users == 2  # users are never deleted

    again = await purge_applications(app_engine, retention_days=DAYS, now=NOW)
    assert again == 0
    assert len(await audit_rows(migrator_engine, world["agency"], "application.purge")) == 3


async def test_cli_purge_applications_runs_as_app_user(
    migrator_engine: AsyncEngine, settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    agency = await create_agency(migrator_engine)
    listing = await create_listing(
        migrator_engine, agency, await create_property(migrator_engine, agency), status="published"
    )
    application = await _ended(
        migrator_engine, agency, listing, await create_user(migrator_engine), "rejected", 10_000
    )
    await cli._run(argparse.Namespace(command="purge-applications"), settings)
    assert json.loads(capsys.readouterr().out)["purged"] >= 1
    rows = await _applications(migrator_engine, {application})
    assert rows[application][0] is True
    await cli._run(argparse.Namespace(command="purge-applications"), settings)
    assert json.loads(capsys.readouterr().out) == {"purged": 0}


async def test_maintenance_function_returns_ids_only_to_app_user(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine
) -> None:
    agency = await create_agency(migrator_engine)
    async with app_engine.connect() as conn:
        ids = set((await conn.execute(text("SELECT agencies_for_maintenance()"))).scalars())
        visible = (await conn.execute(text("SELECT count(*) FROM agencies"))).scalar_one()
    assert agency in ids and visible == 0
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `cd backend && uv run pytest -q tests/integration/test_retention.py`
Expected: FAIL - collection stops with `ModuleNotFoundError: No module named 'app.people.retention'`.

- [ ] **Step 3: Write migration 0008**

`backend/migrations/versions/0008_retention.py`:
```python
"""retention: agency ids for maintenance jobs run as app_user (purge-applications)

Revision ID: 0008
Revises: 0007
"""

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

UPGRADE = [
    # app_user cannot list agencies (RLS). Jobs get the ids only, then scope each transaction
    # to one agency so every row they touch is still filtered by row-level security.
    """
    CREATE FUNCTION agencies_for_maintenance() RETURNS SETOF uuid
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $fn$
        SELECT id FROM agencies ORDER BY id
    $fn$
    """,
    "REVOKE ALL ON FUNCTION agencies_for_maintenance() FROM PUBLIC",
    "GRANT EXECUTE ON FUNCTION agencies_for_maintenance() TO app_user",
]


def upgrade() -> None:
    for stmt in UPGRADE:
        op.execute(stmt)


def downgrade() -> None:
    op.execute("DROP FUNCTION agencies_for_maintenance()")
```

- [ ] **Step 4: Write the retention module**

`backend/app/people/retention.py`:
```python
"""Application data retention (spec 5.6): `python -m app.cli purge-applications`, daily.

Applications that ended `rejected` or `withdrawn` more than `application_retention_days` ago
(from `decided_at` or `withdrawn_at`) get the same blanking as erasure, application rows only.
A lead with no remaining (unerased) application in the agency loses their `applicant`
membership there; users are never deleted. Idempotent: erased applications are skipped.
"""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import case, exists, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.access.service import audit, remove_role_membership
from app.applications.models import Application
from app.core.db import set_db_scope
from app.people.erasure import blank_application_personal_data


async def _expired(db: AsyncSession, cutoff: datetime) -> list[tuple[UUID, UUID]]:
    ended_at = case(
        (Application.status == "rejected", Application.decided_at),
        else_=Application.withdrawn_at,
    )
    stmt = select(Application.id, Application.lead_user_id).where(
        Application.status.in_(("rejected", "withdrawn")),
        Application.erased_at.is_(None),
        ended_at < cutoff,
    )
    return [(r[0], r[1]) for r in await db.execute(stmt)]


async def _has_live_application(db: AsyncSession, user_id: UUID) -> bool:
    stmt = select(
        exists().where(Application.lead_user_id == user_id, Application.erased_at.is_(None))
    )
    return bool((await db.execute(stmt)).scalar_one())


async def purge_agency(
    db: AsyncSession, agency_id: UUID, *, retention_days: int, now: datetime
) -> int:
    await set_db_scope(db, agency_id=agency_id)
    expired = await _expired(db, now - timedelta(days=retention_days))
    if not expired:
        return 0
    await blank_application_personal_data(db, application_ids=[a for a, _ in expired])
    for application_id, _ in expired:
        await audit(
            db,
            agency_id=agency_id,
            actor_user_id=None,
            action="application.purge",
            outcome="allowed",
            target_type="application",
            target_id=str(application_id),
            metadata={"retention_days": retention_days},
        )
    for lead in sorted({lead for _, lead in expired}):
        if not await _has_live_application(db, lead):
            await remove_role_membership(
                db, agency_id=agency_id, user_id=lead, role_key="applicant"
            )
    return len(expired)


async def purge_applications(
    engine: AsyncEngine, *, retention_days: int, now: datetime | None = None
) -> int:
    """One transaction per agency; returns the number of applications purged."""
    moment = now or datetime.now(UTC)
    async with AsyncSession(engine) as db:
        async with db.begin():
            agencies = list((await db.execute(text("SELECT agencies_for_maintenance()"))).scalars())
    total = 0
    for agency_id in agencies:
        async with AsyncSession(engine) as db:
            async with db.begin():
                total += await purge_agency(
                    db, agency_id, retention_days=retention_days, now=moment
                )
    return total
```

- [ ] **Step 5: Add the `purge-applications` command**

`backend/app/cli.py` (apply this change):
```diff
--- a/backend/app/cli.py
+++ b/backend/app/cli.py
@@ -18,6 +18,7 @@
 from app.core.config import Settings, get_settings
 from app.core.db import set_db_scope
 from app.people.erasure import RetryRefused, retry_erasure_disable
+from app.people.retention import purge_applications
 
 
 class SeedRefused(Exception):
@@ -97,7 +98,7 @@
 
 
 # Maintenance commands run as the runtime role (subject to row-level security), not the owner.
-APP_USER_COMMANDS = frozenset({"retry-erasure-disable"})
+APP_USER_COMMANDS = frozenset({"retry-erasure-disable", "purge-applications"})
 
 
 async def _run(
@@ -131,6 +132,11 @@
                     AsyncSession(bind=conn), idp or CognitoIdentityProvider(settings), args.user_id
                 )
             print(json.dumps({"user_id": str(args.user_id), "disabled": True}))
+        elif args.command == "purge-applications":
+            purged = await purge_applications(
+                engine, retention_days=settings.application_retention_days
+            )
+            print(json.dumps({"purged": purged}))
     finally:
         await engine.dispose()
 
@@ -145,6 +151,7 @@
     sub.add_parser("set-app-user-password")
     retry = sub.add_parser("retry-erasure-disable")
     retry.add_argument("user_id", type=UUID)
+    sub.add_parser("purge-applications")
     exp = sub.add_parser("export-openapi")
     exp.add_argument("--out", required=True, type=Path)
     args = parser.parse_args()
```

- [ ] **Step 6: Run the tests to verify they pass**

Run: `cd backend && uv run pytest -q tests/integration/test_retention.py`
Expected: 3 passed.

- [ ] **Step 7: Lint and type-check**

Run: `cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app`
Expected: no findings; `Success: no issues found`.

- [ ] **Step 8: Commit**

```bash
git add backend/tests/integration/test_retention.py backend/migrations/versions/0008_retention.py backend/app/people/retention.py backend/app/cli.py
git commit -m "feat(backend): purge-applications retention job

Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task B14: Isolation matrix extension, OpenAPI export, full backend gate

**Depends on:** B11, B12, B13 (wave 8).

**Files:**
- Test: `backend/tests/isolation/test_isolation_matrix.py`

**Interfaces:**
- Consumes: Every route of B7 to B13; `login_with_role`, `bearer_for_role`, `login_as`, `me`, factories, `audit_rows` (part A test helpers).
- Produces:
  - Extended `tests/isolation/test_isolation_matrix.py`: a table of every record route (`RECORD_ENDPOINTS`, `LIST_ENDPOINTS`, `COLLECTION_ROUTES`) with a test that fails when a new lettings route is missing from it.
  - Regenerated `frontend/openapi.json`.

What the matrix checks, for agency admin, agency staff, landlord, tenant and applicant, each with a cookie session and with a bearer token: every record route aimed at another agency's records answers 404 when the role holds the route's permission and 403 (with a denied audit row) when it does not, and nothing in the other agency changes (properties, landlords, tenancies, tenants, listings, photos, applications, checks, users, no invites, no identity disable); every list, with and without a `property_id` filter for the other agency's property, never returns its rows; within one agency, a landlord, a tenant and an applicant see their own property, tenancy and application and get 404 for another person's; and a signed-in user with no membership gets 403 from every agency route. The route-coverage test reads the OpenAPI document, so adding a lettings route without adding it to the matrix fails the build.

- [ ] **Step 1: Write the failing tests**

`backend/tests/isolation/test_isolation_matrix.py` (apply this change):
```diff
--- a/backend/tests/isolation/test_isolation_matrix.py
+++ b/backend/tests/isolation/test_isolation_matrix.py
@@ -1,13 +1,28 @@
+import re
+from datetime import date, timedelta
 from typing import Any
 from uuid import UUID, uuid4
 
 import pytest
+from fastapi import FastAPI
 from httpx import AsyncClient
 from sqlalchemy import text
 from sqlalchemy.ext.asyncio import AsyncEngine
 
-from tests.auth_helpers import login_with_role
-from tests.factories import create_agency, create_membership, create_user
+from tests.auth_helpers import bearer_for_role, login_as, login_with_role, me
+from tests.factories import (
+    add_tenancy_tenant,
+    audit_rows,
+    create_agency,
+    create_application,
+    create_landlord_link,
+    create_listing,
+    create_listing_photo,
+    create_membership,
+    create_property,
+    create_tenancy,
+    create_user,
+)
 from tests.fakes import FakeIdentityProvider
 from tests.oidc_fakes import FakeCognito, FakeIssuer
 
@@ -275,3 +290,413 @@
             )
         ).one()
     assert tuple(row) == ("Real Name", email)
+
+
+# ---------------------------------------------------------------------------------------------
+# Part B: every properties, tenancies, listings, applications and people endpoint.
+# ---------------------------------------------------------------------------------------------
+
+LETTINGS_ROLES = ["agency_admin", "agency_staff", "landlord", "tenant", "applicant"]
+AUTH_MODES = ["cookie", "bearer"]
+FUTURE = (date.today() + timedelta(days=60)).isoformat()
+
+
+async def _lettings_world(engine: AsyncEngine, agency: UUID | None = None) -> dict[str, UUID]:
+    """One agency's records: a property with a landlord, a draft tenancy with a tenant, a
+    published listing with a photo, and an application whose lead is an applicant member."""
+    agency = agency or await create_agency(engine)
+    prop = await create_property(engine, agency, approval_authority="agency")
+    landlord = await create_user(engine, full_name="Lorna Landlord")
+    await create_membership(engine, agency, landlord, "landlord")
+    await create_landlord_link(engine, agency, prop, landlord)
+    tenant = await create_user(engine, full_name="Tom Tenant")
+    await create_membership(engine, agency, tenant, "tenant")
+    tenancy = await create_tenancy(engine, agency, prop)
+    await add_tenancy_tenant(engine, agency, tenancy, user_id=tenant, is_lead=True)
+    listing = await create_listing(engine, agency, prop, status="published")
+    photo = await create_listing_photo(engine, agency, listing)
+    applicant = await create_user(engine, full_name="Amelia Grant")
+    await create_membership(engine, agency, applicant, "applicant")
+    application = await create_application(
+        engine, agency, listing, applicant, lead_full_name="Amelia Grant"
+    )
+    async with engine.connect() as conn:
+        person = (
+            await conn.execute(
+                text("SELECT id FROM application_people WHERE application_id = :a"),
+                {"a": application},
+            )
+        ).scalar_one()
+    return {
+        "agency": agency,
+        "property": prop,
+        "landlord": landlord,
+        "tenant": tenant,
+        "tenancy": tenancy,
+        "listing": listing,
+        "photo": photo,
+        "applicant": applicant,
+        "application": application,
+        "person": person,
+    }
+
+
+# (method, path template, json body, permission checked by the route)
+RECORD_ENDPOINTS: list[tuple[str, str, Any, str]] = [
+    ("GET", "/api/v1/properties/{property}", None, "properties.view"),
+    ("PATCH", "/api/v1/properties/{property}", {"bedrooms": 3}, "properties.manage"),
+    ("POST", "/api/v1/properties/{property}/archive", None, "properties.manage"),
+    (
+        "PUT",
+        "/api/v1/properties/{property}/approval-authority",
+        {"approval_authority": "landlord"},
+        "properties.set_approval",
+    ),
+    (
+        "POST",
+        "/api/v1/properties/{property}/landlords",
+        {"invite": {"email": "new-landlord@example.com", "full_name": "New Landlord"}},
+        "properties.manage",
+    ),
+    ("DELETE", "/api/v1/properties/{property}/landlords/{landlord}", None, "properties.manage"),
+    (
+        "PUT",
+        "/api/v1/properties/{property}/landlords/{landlord}/primary",
+        None,
+        "properties.manage",
+    ),
+    (
+        "POST",
+        "/api/v1/properties/{property}/listing",
+        {
+            "headline": "Flat",
+            "description": "A flat.",
+            "area_label": "Bow",
+            "rent_pence": 100000,
+            "rent_frequency": "monthly",
+            "available_from": FUTURE,
+        },
+        "listings.manage",
+    ),
+    (
+        "POST",
+        "/api/v1/tenancies",
+        {
+            "property_id": "{property}",
+            "start_date": FUTURE,
+            "rent_pence": 100000,
+            "rent_frequency": "monthly",
+        },
+        "tenancies.manage",
+    ),
+    ("GET", "/api/v1/tenancies/{tenancy}", None, "tenancies.view"),
+    ("PATCH", "/api/v1/tenancies/{tenancy}", {"rent_pence": 120000}, "tenancies.manage"),
+    (
+        "PUT",
+        "/api/v1/tenancies/{tenancy}/tenants",
+        {"tenants": [{"user_id": "{tenant}", "is_lead": True}]},
+        "tenancies.manage",
+    ),
+    ("POST", "/api/v1/tenancies/{tenancy}/activate", None, "tenancies.manage"),
+    (
+        "POST",
+        "/api/v1/tenancies/{tenancy}/end",
+        {"ended_on": FUTURE, "end_reason": "other"},
+        "tenancies.manage",
+    ),
+    ("GET", "/api/v1/listings/{listing}", None, "listings.manage"),
+    ("PATCH", "/api/v1/listings/{listing}", {"headline": "Changed"}, "listings.manage"),
+    ("POST", "/api/v1/listings/{listing}/publish", None, "listings.manage"),
+    ("POST", "/api/v1/listings/{listing}/close", None, "listings.manage"),
+    ("POST", "/api/v1/listings/{listing}/photos", None, "listings.manage"),
+    ("POST", "/api/v1/listings/{listing}/photos/{photo}/complete", None, "listings.manage"),
+    (
+        "PUT",
+        "/api/v1/listings/{listing}/photos/order",
+        {"photo_ids": ["{photo}"]},
+        "listings.manage",
+    ),
+    ("DELETE", "/api/v1/listings/{listing}/photos/{photo}", None, "listings.manage"),
+    ("GET", "/api/v1/applications/{application}", None, "applications.view"),
+    ("POST", "/api/v1/applications/{application}/withdraw", None, "applications.apply"),
+    (
+        "PUT",
+        "/api/v1/applications/{application}/people/{person}/checks/{check_type_key}",
+        {"status": "passed"},
+        "applications.review",
+    ),
+    ("POST", "/api/v1/applications/{application}/approve", None, "applications.decide"),
+    (
+        "POST",
+        "/api/v1/applications/{application}/reject",
+        {"reason": "No"},
+        "applications.decide",
+    ),
+    ("GET", "/api/v1/people/{applicant}", None, "people.view"),
+    (
+        "POST",
+        "/api/v1/people/{applicant}/erase",
+        {"confirm_name": "Amelia Grant"},
+        "personal_data.erase",
+    ),
+]
+
+# Collection routes: checked by the list tests below instead of RECORD_ENDPOINTS.
+LIST_ENDPOINTS: list[tuple[str, str, str]] = [
+    ("/api/v1/properties", "properties.view", "property_id"),
+    ("/api/v1/tenancies", "tenancies.view", "property_id"),
+    ("/api/v1/listings", "listings.manage", "property_id"),
+    ("/api/v1/applications", "applications.view", "property_id"),
+]
+COLLECTION_ROUTES = {
+    ("GET", "/api/v1/properties"),
+    ("POST", "/api/v1/properties"),
+    ("GET", "/api/v1/tenancies"),
+    ("GET", "/api/v1/listings"),
+    ("GET", "/api/v1/applications"),
+}
+LETTINGS_PREFIXES = ("/properties", "/tenancies", "/listings", "/applications", "/people")
+
+
+def _fill(value: Any, world: dict[str, UUID]) -> Any:
+    if isinstance(value, str):
+        return value.format(check_type_key="right_to_rent", **{k: str(v) for k, v in world.items()})
+    if isinstance(value, list):
+        return [_fill(v, world) for v in value]
+    if isinstance(value, dict):
+        return {k: _fill(v, world) for k, v in value.items()}
+    return value
+
+
+def _template(path: str) -> str:
+    """'/api/v1/properties/{property}' -> '/api/v1/properties/{}' for route comparison."""
+    return re.sub(r"\{[a-z_]+\}", "{}", path)
+
+
+async def _role_permissions(engine: AsyncEngine, role: str) -> set[str]:
+    async with engine.connect() as conn:
+        rows = await conn.execute(
+            text(
+                "SELECT p.key FROM role_permissions rp JOIN roles r ON r.id = rp.role_id "
+                "JOIN permissions p ON p.id = rp.permission_id WHERE r.key = :r"
+            ),
+            {"r": role},
+        )
+        return {r[0] for r in rows}
+
+
+async def _caller(
+    mode: str,
+    role: str,
+    client: AsyncClient,
+    cognito: FakeCognito,
+    idp: FakeIdentityProvider,
+    issuer: FakeIssuer,
+    engine: AsyncEngine,
+    agency: UUID,
+) -> dict[str, str]:
+    if mode == "cookie":
+        me_a = await login_with_role(client, cognito, idp, engine, role, agency)
+        return {"X-CSRF-Token": me_a["csrf"]}
+    bearer = await bearer_for_role(issuer, idp, engine, role, agency)
+    client.cookies.clear()
+    headers: dict[str, str] = bearer["headers"]
+    return headers
+
+
+SNAPSHOT_SQL: list[tuple[str, str]] = [
+    ("SELECT archived_at, bedrooms, approval_authority FROM properties WHERE id = :id", "property"),
+    (
+        "SELECT count(*), bool_or(is_primary) FROM property_landlords WHERE property_id = :id",
+        "property",
+    ),
+    ("SELECT status, rent_pence FROM tenancies WHERE id = :id", "tenancy"),
+    ("SELECT count(*) FROM tenancy_tenants WHERE tenancy_id = :id", "tenancy"),
+    (
+        "SELECT status, headline, accepting_applications FROM listings WHERE id = :id",
+        "listing",
+    ),
+    ("SELECT count(*), max(status) FROM listing_photos WHERE listing_id = :id", "listing"),
+    ("SELECT status FROM applications WHERE id = :id", "application"),
+    (
+        "SELECT count(*) FROM application_checks WHERE application_person_id = :id "
+        "AND status <> 'pending'",
+        "person",
+    ),
+    ("SELECT full_name, erased_at FROM users WHERE id = :id", "applicant"),
+    ("SELECT count(*) FROM tenancies WHERE property_id = :id", "property"),
+    ("SELECT count(*) FROM listings WHERE property_id = :id", "property"),
+]
+
+
+async def _snapshot(engine: AsyncEngine, world: dict[str, UUID]) -> list[tuple[Any, ...]]:
+    """Everything the endpoints could change in one agency's world."""
+    rows = []
+    async with engine.connect() as conn:
+        for sql, key in SNAPSHOT_SQL:
+            rows.append(tuple((await conn.execute(text(sql), {"id": world[key]})).one()))
+    return rows
+
+
+def test_matrix_covers_every_lettings_route(app: FastAPI) -> None:
+    """A new lettings route fails this test until it is added to the matrix."""
+    routes = {
+        (method.upper(), _template(path))
+        for path, operations in app.openapi()["paths"].items()
+        if path.startswith(tuple(f"/api/v1{p}" for p in LETTINGS_PREFIXES))
+        for method in operations
+    }
+    covered = {(m, _template(p)) for m, p, _, _ in RECORD_ENDPOINTS} | COLLECTION_ROUTES
+    assert routes == covered
+
+
+@pytest.mark.parametrize("mode", AUTH_MODES)
+@pytest.mark.parametrize("role", LETTINGS_ROLES)
+async def test_lettings_records_of_other_agency_are_unreachable(
+    role: str,
+    mode: str,
+    client: AsyncClient,
+    cognito: FakeCognito,
+    idp: FakeIdentityProvider,
+    issuer: FakeIssuer,
+    migrator_engine: AsyncEngine,
+) -> None:
+    world_b = await _lettings_world(migrator_engine)
+    before = await _snapshot(migrator_engine, world_b)
+    agency_a = await create_agency(migrator_engine)
+    h = await _caller(mode, role, client, cognito, idp, issuer, migrator_engine, agency_a)
+    permissions = await _role_permissions(migrator_engine, role)
+    invited_before = dict(idp.users)
+    got, expected = {}, {}
+    for method, path, body, permission in RECORD_ENDPOINTS:
+        r = await client.request(method, _fill(path, world_b), headers=h, json=_fill(body, world_b))
+        got[(method, path)] = r.status_code
+        expected[(method, path)] = 404 if permission in permissions else 403
+    assert got == expected
+    assert await _snapshot(migrator_engine, world_b) == before
+    assert idp.users == invited_before and idp.disabled == []  # no invite, no disable
+    if 403 in expected.values():
+        denied = await audit_rows(migrator_engine, agency_a)
+        assert any(d["outcome"] == "denied" for d in denied)
+
+
+@pytest.mark.parametrize("mode", AUTH_MODES)
+@pytest.mark.parametrize("role", LETTINGS_ROLES)
+async def test_lettings_lists_never_show_other_agency(
+    role: str,
+    mode: str,
+    client: AsyncClient,
+    cognito: FakeCognito,
+    idp: FakeIdentityProvider,
+    issuer: FakeIssuer,
+    migrator_engine: AsyncEngine,
+) -> None:
+    world_b = await _lettings_world(migrator_engine)
+    agency_a = await create_agency(migrator_engine)
+    h = await _caller(mode, role, client, cognito, idp, issuer, migrator_engine, agency_a)
+    permissions = await _role_permissions(migrator_engine, role)
+    b_ids = {str(v) for v in world_b.values()}
+    for path, permission, filter_name in LIST_ENDPOINTS:
+        for url in (f"{path}?limit=100", f"{path}?{filter_name}={world_b['property']}"):
+            r = await client.get(url, headers=h)
+            if permission not in permissions:
+                assert r.status_code == 403, (url, r.text)
+                continue
+            assert r.status_code == 200, (url, r.text)
+            assert b_ids.isdisjoint({i["id"] for i in r.json()["items"]}), url
+
+
+@pytest.mark.parametrize("mode", AUTH_MODES)
+async def test_resolvers_keep_people_to_their_own_records(
+    mode: str,
+    client: AsyncClient,
+    cognito: FakeCognito,
+    idp: FakeIdentityProvider,
+    issuer: FakeIssuer,
+    migrator_engine: AsyncEngine,
+) -> None:
+    """Same agency: landlord, tenant and applicant A see their records; B's are not found."""
+    world_a = await _lettings_world(migrator_engine)
+    world_b = await _lettings_world(migrator_engine, world_a["agency"])
+    own = {
+        "landlord": [
+            f"/api/v1/properties/{world_a['property']}",
+            f"/api/v1/tenancies/{world_a['tenancy']}",
+            f"/api/v1/applications/{world_a['application']}",
+        ],
+        "tenant": [f"/api/v1/tenancies/{world_a['tenancy']}"],
+        "applicant": [f"/api/v1/applications/{world_a['application']}"],
+    }
+    lists = {
+        "landlord": ["/api/v1/properties", "/api/v1/tenancies", "/api/v1/applications"],
+        "tenant": ["/api/v1/tenancies"],
+        "applicant": ["/api/v1/applications"],
+    }
+    for role, paths in own.items():
+        if mode == "cookie":
+            await login_as(
+                client,
+                cognito,
+                sub=await _sub(migrator_engine, world_a[role]),
+                email=f"{role}-{uuid4().hex[:6]}@example.com",
+            )
+            h: dict[str, str] = {}
+        else:
+            client.cookies.clear()
+            bearer = await bearer_for_role(
+                issuer, idp, migrator_engine, role, world_a["agency"], world_a[role]
+            )
+            h = bearer["headers"]
+        for path in paths:
+            assert (await client.get(path, headers=h)).status_code == 200, (role, path)
+            other = path.replace(str(world_a[_kind(path)]), str(world_b[_kind(path)]))
+            assert (await client.get(other, headers=h)).status_code == 404, (role, other)
+        b_ids = {str(v) for v in world_b.values()}
+        for path in lists[role]:
+            items = (await client.get(path, headers=h)).json()["items"]
+            assert items and b_ids.isdisjoint({i["id"] for i in items}), (role, path)
+        landlord_only = f"/api/v1/applications/{world_a['application']}/approve"
+        if role == "applicant":
+            assert (await client.post(landlord_only, headers=h)).status_code == 403
+
+
+def _kind(path: str) -> str:
+    return {
+        "properties": "property",
+        "tenancies": "tenancy",
+        "applications": "application",
+    }[path.split("/")[3]]
+
+
+async def _sub(engine: AsyncEngine, user: UUID) -> str:
+    async with engine.connect() as conn:
+        sub: str = (
+            await conn.execute(text("SELECT cognito_sub FROM users WHERE id = :u"), {"u": user})
+        ).scalar_one()
+    return sub
+
+
+@pytest.mark.parametrize("mode", AUTH_MODES)
+async def test_signed_in_user_without_membership_reaches_no_agency_route(
+    mode: str,
+    client: AsyncClient,
+    cognito: FakeCognito,
+    issuer: FakeIssuer,
+    migrator_engine: AsyncEngine,
+) -> None:
+    world = await _lettings_world(migrator_engine)
+    sub = f"sub-{uuid4()}"
+    email = f"nobody-{uuid4().hex[:8]}@example.com"
+    if mode == "cookie":
+        await login_as(client, cognito, sub=sub, email=email)
+        h = {"X-CSRF-Token": (await me(client))["csrf_token"]}
+    else:
+        await create_user(migrator_engine, sub=sub, email=email)
+        h = {"Authorization": f"Bearer {issuer.access_token(sub)}"}
+    before = await _snapshot(migrator_engine, world)
+    for method, path, body, _ in RECORD_ENDPOINTS:
+        r = await client.request(method, _fill(path, world), headers=h, json=_fill(body, world))
+        assert r.status_code == 403, (method, path, r.text)
+    for path, _, _ in LIST_ENDPOINTS:
+        assert (await client.get(path, headers=h)).status_code == 403
+    assert await _snapshot(migrator_engine, world) == before
```

- [ ] **Step 2: Run the matrix**

Run: `cd backend && uv run pytest -q tests/isolation/test_isolation_matrix.py`
Expected: 37 passed. This task adds no production code: it checks the code of B7 to B13. A failure here is an isolation bug in the task that owns the endpoint; fix it there (and add a test in that task's file) before continuing. Do not weaken the matrix.

- [ ] **Step 3: Lint and type-check**

Run: `cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app`
Expected: no findings; `Success: no issues found`.

- [ ] **Step 4: Full backend gate**

Run: `cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest --cov=app --cov-fail-under=85 -q`
Expected: 532 passed; total coverage about 96.90% (gate 85%).

- [ ] **Step 5: Dependency audit**

Run: `cd backend && uv run pip-audit` (or the Foundation CI audit step).
Expected: no known vulnerabilities. Part B adds no dependencies; this re-checks the lockfile part A pinned.

- [ ] **Step 6: Export the OpenAPI document for the frontend**

Run: `cd backend && uv run python -m app.cli export-openapi --out ../frontend/openapi.json`
Expected: the file is rewritten with 47 paths, including `/api/v1/tenancies`, `/api/v1/listings/{listing_id}/photos/{photo_id}/complete`, `/api/v1/public/listings/{slug}`, `/api/v1/apply/{slug}`, `/api/v1/applications/{application_id}/people/{person_id}/checks/{check_type_key}`, `/api/v1/people/{user_id}/erase`; the frontend lane regenerates `src/api/schema.d.ts` from it (the CI diff check compares the two).

- [ ] **Step 7: Commit**

```bash
git add backend/tests/isolation/test_isolation_matrix.py frontend/openapi.json
git commit -m "test(backend): isolation matrix over every lettings endpoint; regenerate openapi.json

Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```
