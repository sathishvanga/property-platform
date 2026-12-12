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
