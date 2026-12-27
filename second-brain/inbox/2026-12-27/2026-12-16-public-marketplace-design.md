# Public marketplace with operator tools (sub-project 5a): design

Status: draft for owner review, 2026-12-16. Sub-project 5 is split into 5a (this spec, public marketplace) and 5b (viewings, separate spec). 5a is built before Agreements (sub-project 4).

## 1. Purpose

Anyone, without signing in, can browse and search every published rental listing on the platform, across all agencies and private landlords, in one UK marketplace that search engines can index. The platform operator (us, not an agency) can act on reports about listings by taking them down or restoring them. Listings gain an optional deposit amount.

Blueprint basis: section 7 "Prospective tenants browse and request a viewing" and "The listing is reviewed and published"; section 3 tenant navigation "Find Properties"; section 16 phase 2 "Search, viewing requests, applications and decisions"; section 7 listing content "deposit information where applicable".

## 2. Owner decisions (2026-12-16)

| Decision | Value |
|---|---|
| Browsing | Public, no sign-in. Sign-in only to apply (and to request a viewing in 5b). |
| Marketplace | One site-wide marketplace across all agencies and private landlords. |
| Launch country | UK first. |
| Search engines | Listings indexable by Google from launch (server-rendered pages). |
| Location search | Town or area name and postcode district, plus radius search. |
| Radius position | The postcode sector centre of the property (for example LS6 2), never the full postcode. |
| Operator tools | Included: public "Report this listing", operator reports queue, take down, restore, dismiss. |
| Listing review | After publication, on report ("reviewed" in the blueprint is met by operator review of reports). No pre-publication approval. |
| Two-factor sign-in | Not required for anyone, operators included. This departs from blueprint section 13 (MFA for privileged users) by owner decision; section 7.6 lists the compensating controls. |
| Deposit | Added to listings, optional. |
| Data model approach | A separate public copy of listings (approach 1), a Next.js public site, own copy of ONS postcode data. |

## 3. Scope

In scope:

1. `marketplace_listings`: a public copy of published listings holding public fields only, kept in step in the same transaction as every change that affects it, with a rebuild command.
2. `postcode_sectors` and `postcodes` reference tables loaded from the ONS Postcode Directory by a command.
3. Public marketplace API (no session): search with filters and radius, listing detail, location suggestions, area summaries for the sitemap, report submission.
4. Public site (Next.js, server-rendered) at `/to-rent`, `/to-rent/{town}`, `/to-rent/{town}/{district}`, `/property/{slug}`, `sitemap.xml`, `robots.txt`.
5. Listing deposit amount, with the England cap check.
6. Platform operator role, operator API and operator screens in the existing app: reports queue, take down, restore, dismiss, listing lookup.
7. Take-down banner for the listing's agency or landlord.
8. Infrastructure: public site container locally and in AWS behind the existing CloudFront.

Out of scope (later or never in 5a): viewings (5b); map view; saved searches and alerts; favourites; featured or paid placement; pre-publication review; email notifications; analytics and tracking; Northern Ireland radius search; deposit caps outside England; listing edits by the operator; operator access to any private data.

Prerequisite (separate step before 5a's build): rebase the `remove-two-factor` branch onto `main`, review it, and merge it, per the owner's two-factor decision.

## 4. Architecture

```
 Agency / landlord app (existing)          Public site (new, Next.js, server-rendered)
   publish / edit / close listing             /to-rent, /to-rent/{town}[/{district}]
   property edit, archive, erasure            /property/{slug}, sitemap.xml
   operator take down / restore                        |
          | same DB transaction                        | HTTP, no credentials
          v                                            v
   marketplace_listings  <-------------  Public marketplace API (/api/v1/public/marketplace)
   (public fields only, no RLS)            rate limited per IP, Cache-Control 60 s
   postcode_sectors, postcodes  <------
```

- The public API reads only `marketplace_listings`, `postcode_sectors` and `postcodes`. It never sets an agency scope and never reads agency tables. These three tables hold no private data and have no row-level security; the database role used by the API may select from them (reference data, like the existing `permissions` tables).
- The public site has no database access and no secrets; it calls the public API over the internal network (locally the compose network, in AWS the internal API address).
- The existing single-listing public route and apply links keep working unchanged.

## 5. Data

### 5.1 `marketplace_listings`

One row per listing that is published and not taken down. Columns:

| Column | Source and rule |
|---|---|
| `listing_id` (primary key) | listing id; never exposed by the public API |
| `slug` | listing slug (the only public identifier) |
| `agency_id` | for the sync and erasure jobs only; never exposed |
| `headline`, `description`, `area_label` | listing |
| `postcode_district` | derived from the property postcode (as the existing public payload does) |
| `postcode_sector` | derived from the property postcode (outward code plus first digit of the inward code) |
| `sector_lat`, `sector_lng` | centre of the sector from `postcode_sectors`; null when the sector is unknown or in Northern Ireland |
| `town` | the sector's town name from `postcode_sectors` when known, else the property town |
| `property_type`, `bedrooms`, `bathrooms`, `furnishing` | property |
| `rent_pence`, `rent_frequency` | listing (displayed as entered) |
| `rent_pcm_pence` | monthly equivalent for filtering and sorting: monthly as is, weekly times 52 divided by 12, rounded to the nearest penny |
| `deposit_pence` | listing (nullable) |
| `available_from`, `accepting_applications`, `published_at` | listing |
| `advertiser_label` | the agency's public name, or "Private landlord" for a self-managed workspace (as today) |
| `photos` | ordered list of public photo keys with width and height (ready photos only) |
| `hidden_at`, `hidden_reason` | set by an operator take-down; a hidden row is excluded from every public read |
| `updated_at` | last sync |

Never stored: street address lines, full postcode, landlord or tenant names, emails, application or tenancy data, internal references.

### 5.2 Keeping the copy in step

A single function `sync_marketplace_listing(db, listing_id)` recomputes the row from the source tables inside the caller's transaction: it upserts the row when the listing is published (keeping any existing `hidden_at` and `hidden_reason`), and deletes it otherwise. It is called by:

- listing publish, update (any public field), close, photo add, remove and reorder;
- property update (postcode, town, type, bedrooms, bathrooms, furnishing) and property archive, for every listing of that property;
- agency workspace name change (advertiser label) for every listing of the agency;
- erasure and retention purges that remove listings or properties.

If the sync fails, the whole change rolls back. A command `rebuild-marketplace` recomputes every row from the source (first load and repair) and reports rows added, updated and removed. Take-down state lives in a separate `listing_moderation` record (section 7.3) so a rebuild never loses it.

### 5.3 Postcode reference data

- Source: ONS Postcode Directory (ONSPD), quarterly. Command `import-postcodes <file>` loads live (not terminated) GB postcodes into `postcodes` (postcode normalised, latitude, longitude, sector) and computes `postcode_sectors` (sector, centre latitude and longitude as the mean of its postcodes, district, town name).
- Northern Ireland (BT) postcodes are not loaded until their licence terms are confirmed; NI listings are searchable by town and district only.
- Licence: Open Government Licence with attribution. The required attribution text is confirmed against the ONS licence page during planning and shown in the public site footer.
- The import replaces both tables in one transaction and then recomputes the sector position and town of every `marketplace_listings` row.

### 5.4 Listing deposit

- New nullable column `listings.deposit_pence`, editable on the listing form, shown on the public listing page as "Deposit £X" when set.
- Validation: not negative. For properties with jurisdiction England: at most 5 weeks' rent when the annual rent is under £50,000, at most 6 weeks' rent otherwise (Tenant Fees Act 2019). Weekly rent is the monthly rent times 12 divided by 52 when the listing is monthly. Error: "The deposit cannot be more than {n} weeks' rent (£{cap}) for a property in England."
- Other jurisdictions: not-negative check only. Legal confirmation of Scotland, Wales and Northern Ireland rules is required before launch (open question 13.2).

## 6. Public marketplace API and site

### 6.1 API (prefix `/api/v1/public/marketplace`, no session, no CSRF)

| Route | Purpose |
|---|---|
| `GET /search` | Filters: `location` (town, area or district text), or `near` (postcode, district or town) with `radius_miles` in {0.5, 1, 3, 5, 10, 20}; `min_rent_pcm`, `max_rent_pcm`, `min_beds`, `max_beds`, `property_type` (repeatable), `furnishing` (repeatable), `available_by` (date), `accepting_applications`; `sort` in {newest, price_asc, price_desc, nearest} (nearest only with `near`); `page` (24 per page); `town` and `district` (exact town or postcode district only, used by the area pages because `location` also matches area labels). Returns summary cards with district, town, area label, rent as displayed, rent per month, beds, type, first photo, advertiser label, and distance rounded to the nearest half mile as "about N miles" when `near` is used. |
| `GET /listings/{slug}` | Full public listing from the copy (fields in 5.1 except internal ones). Hidden or absent listings return 410 with a reason-free body. |
| `GET /locations?q=` | Up to 10 suggestions of towns, areas and districts that have live listings. |
| `GET /areas` | Towns and districts with live listing counts, for area pages and the sitemap. |
| `GET /sitemap` | Live slugs with the time of their last public change, newest first, at most 50,000, for `sitemap.xml` in one call. Its own per-IP rate limit (`rate_limit_sitemap_per_minute`, default 10), so the crawler's public limit does not break the sitemap. |
| `POST /reports` | Report a listing (section 7.1). |

Unknown `near` value: 422 "We couldn't find that postcode or place". Bad filter values: 422 with field errors. Distance uses the great-circle distance between sector centres; listings without a position are excluded from radius results only. All responses carry `Cache-Control: public, max-age=60` except reports. Rate limit per IP: search and detail share the existing public limit setting; reports have their own (section 7.1).

### 6.2 Public site

- Next.js (App Router, TypeScript), server-rendered, in a new top-level `public-site/` folder, typed against the generated OpenAPI schema.
- Pages: `/to-rent` (search form and results, filters in the query string), `/to-rent/{town}` and `/to-rent/{town}/{district}` (rendered only when `/areas` lists live listings, otherwise 404), `/property/{slug}` (photos, rent, deposit, details, advertiser, district-level map placeholder without a map provider, Apply link to the existing app, Report this listing), `sitemap.xml` (listing and area pages), `robots.txt` (allow public pages, disallow everything else).
- Removed listings: `/property/{slug}` answers 410 with "This property is no longer available" and links to a search for the same district.
- Each page has a title, meta description, canonical URL and schema.org structured data for the listing. No cookies, no tracking, no third-party scripts.
- If the API is unreachable the site answers 503 with a "temporarily unavailable" page that is not cached.
- Pages are readable without JavaScript; filters work as plain form submissions.

## 7. Reports and operator tools

### 7.1 Reporting a listing

- Public form on the listing page. Reason (required): `scam`, `discriminatory`, `misleading`, `already_let`, `offensive`, `other`. Note (optional, up to 1,000 characters). Contact email (optional, for a reply).
- Abuse controls: at most 5 reports per hour per IP; one report per IP per listing per day (duplicates return the same success response without storing); a hidden honeypot field (a filled honeypot returns success without storing). No CAPTCHA.
- Storage: `listing_reports` (id, listing id, reason, note, contact email, salted hash of the IP, created at, resolved at, resolution). The IP hash is cleared after 30 days; resolved reports are deleted 12 months after resolution by the retention job. Report notes and emails are never logged or put in audit metadata.

### 7.2 Operator role

- New platform-level role `platform_operator`, held through a `platform_operators` table (user id, created at, created by), not an agency membership. Granted and revoked only by a command (`grant-operator <email>`, `revoke-operator <email>`); there is no invite, sign-up or self-service path.
- Operators sign in through the same Cognito pool. After sign-in, an operator with no agency membership lands in the Operator area; an operator who also has memberships can switch to it from Profile.
- Operator sessions have a 30-minute idle timeout (agency sessions keep the current timeout).
- New permission set for operators only: `marketplace.reports.view`, `marketplace.listings.view`, `marketplace.listings.moderate`.

### 7.3 Operator actions

| Screen or route | Behaviour |
|---|---|
| Reports queue | Open reports grouped by listing: reason counts, latest report time, newest first. |
| Report detail | The listing as the public sees it, every open report with reason, note and contact email. |
| Take down | Required reason (`scam`, `discriminatory`, `misleading`, `already_let`, `offensive`, `other`) and an operator note. Writes `listing_moderation` (listing id, hidden at, reason, note, operator id) and sets `hidden_at` on the copy in the same transaction. The listing leaves search at once, its page answers 410, and its apply link stops accepting new applications (existing applications are untouched). Open reports on the listing are resolved as `taken_down`. The public photo objects are deleted (the private ones are kept; the operator sees them through signed URLs); copies already cached by the CDN or a browser expire within an hour. |
| Restore | Required note. Clears the moderation record and the copy's hidden fields; the listing returns to search if it is still published, and its photos are published again from the private copies. |
| Dismiss | Resolves the listing's open reports as `dismissed` without changing the listing. |
| Listing lookup | Find a published or hidden listing by slug or headline text, public fields only. |

Every operator action writes an audit row (action `marketplace.take_down`, `marketplace.restore`, `marketplace.dismiss`; target the listing; metadata holds the reason code only). Operators cannot read or write any agency, property, application, tenancy, membership or people route: every such route answers 403 for an operator with no membership, and the isolation matrix pins it.

### 7.4 Agency and landlord side

- A listing with a moderation record shows a banner on its page in the app: "Removed from the marketplace by the platform: {reason label}. Contact support to appeal."
- The listing can still be edited, closed or reopened. Editing does not clear the take-down; only an operator restore does.
- No email in 5a; the banner is the notification.

### 7.5 What the operator never sees

Street addresses, full postcodes, landlord, tenant or applicant identities, applications, tenancies, agency members or workspace data. The operator API returns public listing fields and report contents only.

### 7.6 Compensating controls for no two-factor

Command-only operator creation; 30-minute idle timeout; narrow operator permissions (hide and restore only); audit of every operator action; operator accounts listed by a command for periodic review. Cognito's own sign-in protections stay as configured.

## 8. Frontend (existing app)

- Operator area: sidebar with Reports and Listings; reports queue, report detail with Take down, Restore and Dismiss dialogs; listing lookup.
- Listing editor: Deposit field with the England cap message; take-down banner.
- Public listing page in the app (the apply route) shows the deposit when set.

## 9. Infrastructure

- Local: `public-site` service in `docker-compose.yml` on port 3000, pointing at the API service.
- AWS: a second ECS Fargate service for the public site in the existing app service stack, behind the existing CloudFront distribution, with path behaviours `/to-rent*`, `/property/*`, `/sitemap.xml` and `/robots.txt` routed to it; all other paths unchanged. CloudFront caches public pages for 60 seconds. Infra tests cover the new behaviours and that the public site task has no database or secret access.
- CI: build, lint, type-check and test the public site; the OpenAPI drift check covers the new routes.

## 10. Error handling summary

| Case | Result |
|---|---|
| Bad filter value | 422 with field errors; the site shows the message beside the filter |
| Unknown `near` | 422 "We couldn't find that postcode or place" |
| Hidden, closed or unknown listing | API 410; site page 410 "This property is no longer available" |
| Area with no live listings | 404 |
| Report rate limit exceeded | 429 "Too many reports, please try again later" |
| Sync failure | The triggering change rolls back and returns its usual error |
| API down | Site 503, not cached |
| Deposit over the England cap | 422 with the cap message (section 5.4) |

## 11. Testing

- Backend: the copy matches the source after every trigger in 5.2; the copy never contains a private column (schema test); rebuild idempotence; filters, radius, sort and paging; the 410 rules; locations and areas only list live listings; report limits, duplicate and honeypot behaviour, IP-hash expiry; operator permissions and the isolation matrix (403 on every non-operator route, operator routes refuse non-operators); take down, restore and dismiss effects and audit rows; deposit cap rules; postcode import on a small fixture file.
- Public site: rendering of each page type, 410 and 404 pages, sitemap and robots content, structured data, works with JavaScript disabled.
- App frontend: operator screens, take-down banner, deposit field.
- End to end (operator's live run, documented in the runbook): publish a listing, find it on `/to-rent`, report it, take it down as operator, see the banner, restore it.

## 12. Delivery order

1. Prerequisite: rebase, review and merge `remove-two-factor`.
2. Backend: copy, sync and rebuild; postcode import; deposit.
3. Backend: public marketplace API.
4. Backend: reports, operator role and operator API.
5. Public site.
6. App frontend: operator area, banner, deposit.
7. Infrastructure and CI.
8. Runbook and final verification.

## 13. Open questions (do not block the plan)

1. Exact ONS attribution wording and confirmation of the Open Government Licence terms for the fields used.
2. Deposit rules for Scotland, Wales and Northern Ireland (legal confirmation before launch).
3. Northern Ireland postcode licence terms for radius search.
4. Product name and domain for the public site (blueprint section 17 decision).
5. Support contact for appeals named in the take-down banner.
