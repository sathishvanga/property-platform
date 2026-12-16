# Viewings Part 03: Public Site, Runbook and Final Verification Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The public listing page links to the request card; the runbooks describe the live end-to-end run, the purge output, the erasure blocker and the deploy notes; the whole branch passes every gate.

**Architecture:** The public site's listing view (`public-site/src/views/listing.ts`) adds a second link built exactly like the apply link, with the `#viewing` fragment; it stays plain escaped HTML from a route handler, with no script and no cookie. The runbooks gain one section each.

**Tech Stack:** As the marketplace public site (Next.js 16.5.2 route handlers, Vitest). No new dependencies.

**Spec:** `docs/superpowers/specs/2026-12-16-viewings-design.md`, sections 9, 11 (public site and end to end) and 12 (item 6). Overview: `docs/superpowers/plans/2026-12-16-viewings-00-overview.md`.

## Global Constraints

Everything in the overview's "Global Constraints" applies. Site commands run from `public-site/` after `export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"`.

## File Structure

| File | Responsibility | Task |
|---|---|---|
| `public-site/src/views/listing.ts`, `public-site/src/views/layout.ts`, `public-site/tests/pages.test.ts` (modify) | Second link and its style; rendering tests | P-1 |
| `docs/runbooks/local-dev.md`, `docs/runbooks/dev-setup.md` (modify) | Live run; deploy, purge and erasure notes | R-1 |

## Task graph

| ID | Task | Depends on |
|---|---|---|
| P-1 | "Request a viewing" link on the public listing page | B-4 |
| R-1 | Runbook: viewings live run and operations | F-2, P-1 |
| V-1 | Final verification | R-1 |

---

### Task P-1: "Request a viewing" link on the public listing page

**Depends on:** B-4 (the regenerated site schema; nothing in it is used here, but the site must type-check against it).

**Files:**
- Modify: `public-site/src/views/layout.ts`, `public-site/src/views/listing.ts`, `public-site/tests/pages.test.ts`

**Interfaces:**
- Consumes: `listingBody(listing, cfg, notice)`, `applyHref` (`public-site/src/views/listing.ts`), the page style in `layout.ts`, the test harness in `tests/pages.test.ts` (`FakeApi`, `LISTING`).
- Produces: on `/property/{slug}`, when `accepting_applications`, `<a class="button secondary" href="{APP_URL}/apply/{slug}#viewing">Request a viewing</a>` next to "Apply for this home"; neither link when not accepting.

What this task proves: the listing page shows both links, pointing at the app's apply page and its `#viewing` anchor, when the listing accepts applications, and neither (only the existing notice) when it does not; still no scripts or cookies.

- [ ] **Step 1: Write the failing tests**

`public-site/tests/pages.test.ts` (change):
```diff
diff --git a/public-site/tests/pages.test.ts b/public-site/tests/pages.test.ts
index 75baec4..f66d37b 100644
--- a/public-site/tests/pages.test.ts
+++ b/public-site/tests/pages.test.ts
@@ -125,7 +125,8 @@ describe("listing page", () => {
     expect(body).toContain(`<link rel="canonical" href="${SITE}/property/k3J9xQ2mP0aZ">`);
     expect(body).toContain("<dt>Deposit</dt><dd>£1,500</dd>");
     expect(body).toContain("A bright flat &lt;b&gt;with&lt;/b&gt; a balcony.");
-    expect(body).toContain('href="https://app.example.com/apply/k3J9xQ2mP0aZ"');
+    expect(body).toContain('href="https://app.example.com/apply/k3J9xQ2mP0aZ">Apply for this home</a>');
+    expect(body).toContain('href="https://app.example.com/apply/k3J9xQ2mP0aZ#viewing">Request a viewing</a>');
     expect(body).toContain('href="/property/k3J9xQ2mP0aZ/report"');
     expect(body).toContain("Around LS6, Leeds");
     const ld = JSON.parse(body.match(/<script type="application\/ld\+json">([\s\S]*?)<\/script>/)?.[1] ?? "{}");
@@ -135,6 +136,16 @@ describe("listing page", () => {
     expect(ld.contentLocation.address).toEqual({ "@type": "PostalAddress", addressLocality: "Leeds", postalCode: "LS6", addressCountry: "GB" });
   });
 
+  test("a listing not accepting applications offers neither apply nor a viewing", async () => {
+    api.on("GET", paths.listing(LISTING.slug), { status: 200, body: { ...LISTING, accepting_applications: false } });
+    const r = await listingRoute(req(`/property/${LISTING.slug}`), params({ slug: LISTING.slug }));
+    const body = await r.text();
+    expect(r.status).toBe(200);
+    expect(body).toContain("This home is not accepting applications at the moment.");
+    expect(body).not.toContain("/apply/");
+    expect(body).not.toContain("Request a viewing");
+  });
+
   test("structured data lists only safe image URLs", async () => {
     const photos = [{ ...PHOTO, large_url: "javascript:alert(1)" }, { ...PHOTO }];
     api.on("GET", paths.listing(LISTING.slug), { status: 200, body: { ...LISTING, photos } });
```

- [ ] **Step 2: Run the tests to verify they fail**

Run (from `public-site/`): `export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH" && npm test`
Expected: FAIL: the listing page test does not find the `#viewing` link, and the new not-accepting test passes already (it pins the notice).

- [ ] **Step 3: Add the link and its style**

`public-site/src/views/layout.ts` (change):
```diff
diff --git a/public-site/src/views/layout.ts b/public-site/src/views/layout.ts
index af65fca..84bb91c 100644
--- a/public-site/src/views/layout.ts
+++ b/public-site/src/views/layout.ts
@@ -13,6 +13,7 @@ label{display:block;font-size:.9rem;font-weight:600}input,select{width:100%;padd
 fieldset{border:1px solid #c7cbd6;border-radius:8px}fieldset label{font-weight:400;display:flex;gap:6px;align-items:center}fieldset input{width:auto}
 .error{color:#b42318;font-size:.85rem}.notice{background:#fff;border-left:4px solid #1d4ed8;padding:12px;margin:12px 0}
 button,.button{display:inline-block;background:#1d4ed8;color:#fff;border:0;border-radius:8px;padding:10px 16px;font:inherit;font-weight:600;text-decoration:none;cursor:pointer}
+.button.secondary{background:#fff;color:#1d4ed8;border:1px solid #1d4ed8}.actions{display:flex;flex-wrap:wrap;gap:8px}
 ul.cards{list-style:none;padding:0;display:grid;gap:16px;grid-template-columns:repeat(auto-fill,minmax(260px,1fr))}
 .card{background:#fff;border-radius:12px;overflow:hidden}.card img{width:100%;height:auto;aspect-ratio:3/2;object-fit:cover;display:block}.card div{padding:12px}
 .price{font-weight:700;font-size:1.1rem}.muted{color:#5b6478;font-size:.9rem}
```

`public-site/src/views/listing.ts` (change):
```diff
diff --git a/public-site/src/views/listing.ts b/public-site/src/views/listing.ts
index dacfe8b..aabf854 100644
--- a/public-site/src/views/listing.ts
+++ b/public-site/src/views/listing.ts
@@ -43,7 +43,7 @@ ${listing.description.split(/\n+/).map((para) => html`<p>${para}</p>`)}
 <p class="muted">Listed by ${listing.advertiser_label}</p>
 ${
   listing.accepting_applications
-    ? html`<p><a class="button" href="${applyHref(listing, cfg)}">Apply for this home</a></p>`
+    ? html`<p class="actions"><a class="button" href="${applyHref(listing, cfg)}">Apply for this home</a> <a class="button secondary" href="${applyHref(listing, cfg)}#viewing">Request a viewing</a></p>`
     : html`<p class="notice">This home is not accepting applications at the moment.</p>`
 }
 <p><a href="/property/${listing.slug}/report" rel="nofollow">Report this listing</a></p>
```

- [ ] **Step 4: Run the tests and the gate**

Run (from `public-site/`): `export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH" && npm run lint && npm run typecheck && npm test`
Expected: PASS (24 tests).

- [ ] **Step 5: Commit**

```bash
git add public-site/src/views/layout.ts public-site/src/views/listing.ts public-site/tests/pages.test.ts
git commit -m "feat(site): Request a viewing link on the listing page" \
  --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```

---

### Task R-1: Runbook: viewings live run and operations

**Depends on:** F-2, P-1.

**Files:**
- Modify: `docs/runbooks/dev-setup.md`, `docs/runbooks/local-dev.md`

**Interfaces:**
- Consumes: the behaviour built in B-1 to P-1; the existing runbook sections "Trying the public marketplace locally" (`local-dev.md`) and 10.3, 10.4 and 12 (`dev-setup.md`).
- Produces: `local-dev.md` section "Trying viewings locally" (the spec's end-to-end run) and the purge note; `dev-setup.md` section "13. Viewings (sub-project 5b)".

What this task proves: an operator can run the spec's end-to-end check (find a listing on `/to-rent`, request a viewing after signing up, book it, confirm it, record attended after a short booking, apply, and see the viewing on the application) from the runbook alone, and knows what the deploy, purge and erasure changes are.

- [ ] **Step 1: Add the runbook sections**

`docs/runbooks/dev-setup.md` (change):
```diff
diff --git a/docs/runbooks/dev-setup.md b/docs/runbooks/dev-setup.md
index 29e16e2..36bfe5b 100644
--- a/docs/runbooks/dev-setup.md
+++ b/docs/runbooks/dev-setup.md
@@ -668,6 +668,27 @@ Reports are kept in `listing_reports`. The daily `purge-applications` job also c
 and deletes resolved reports 12 months after resolution; its output now has `report_ip_hashes_cleared` and
 `reports_deleted`. Report notes and emails are never logged.
 
+## 13. Viewings (sub-project 5b)
+
+What changes: migration `0014` adds the `viewings` table (row-level security, no `DELETE` for the runtime role) and the
+permissions `viewings.view`, `viewings.manage` and `viewings.request`; the normal deploy runs it (3d and 3e). No new
+infrastructure, schedule or secret.
+
+- **Setting:** `PP_VIEWING_REQUEST_RATE_PER_HOUR` (default 5) limits successful viewing requests per person per hour.
+  Leave it unset unless the default needs changing. Requests also share the per-IP limit of applying.
+- **Daily purge:** the `purge-applications` job (10.4) also blanks the message and internal note of viewings that ended
+  (attended, no-show or cancelled) more than `PP_APPLICATION_RETENTION_DAYS` days ago, audited as `viewing.purge`. Its
+  output gains `viewings_purged`. A person whose only link to an agency was a viewing loses the `applicant` membership
+  once that viewing is purged.
+- **Erasure:** an open viewing (requested or booked) blocks erasing the person: "They have an open viewing. Cancel it
+  first." Erasure blanks the message and internal note of the person's ended viewings; dates and outcomes stay.
+- **Closing a listing** (by hand or by activating a tenancy) cancels its open viewings with "The listing has closed";
+  approving an application cancels other people's open viewings with "The property is no longer available". An operator
+  take-down leaves viewings alone.
+- **Live check:** after the first deploy that includes this release, follow "Trying viewings locally" in
+  `docs/runbooks/local-dev.md` on `https://dev.<domain>` (the public listing page is `/property/<slug>`, the request
+  card is on `/apply/<slug>#viewing`).
+
 ## Cost control (dev)
 
 Roughly USD 90-130 per month, mostly NAT gateway, ALB and RDS. Out of hours:
```

`docs/runbooks/local-dev.md` (change):
```diff
diff --git a/docs/runbooks/local-dev.md b/docs/runbooks/local-dev.md
index 5db6d30..95ac217 100644
--- a/docs/runbooks/local-dev.md
+++ b/docs/runbooks/local-dev.md
@@ -96,8 +96,34 @@ access: it calls the API on the compose network. This is the live check for sub-
    "Removed from the marketplace by the platform: ... Contact support to appeal."
 8. As the operator choose **Restore** with a note: the listing is back in search and its page loads again.
 
+## Trying viewings locally
+
+A signed-in person asks to view a listing; the agency (or the owner of a workspace) books a time, the person confirms,
+and the agency records whether they came. This is the live check for sub-project 5b; agents do not run it.
+
+1. As the agency admin, publish a listing as in the apply flow above (with the marketplace set up as in the section
+   above so it appears on http://localhost:3000/to-rent).
+2. In a private window open http://localhost:3000/to-rent, open the listing and choose **Request a viewing**. You land
+   on the app's apply page at the **Request a viewing** card. Choose **Sign in to request a viewing**, then **Sign up**
+   on the Cognito page with a throwaway address on a real inbox. Back on the apply page, choose **Request a viewing**,
+   pick one to three preferred times, optionally a phone number, and choose **Request viewing**. The card says
+   "Viewing requested."
+3. As the agency admin, the sidebar shows **Viewings** with a count. Open the request: the preferred times, message,
+   email and phone are shown. Choose **Offer a time**, pick today and a start time about five minutes from now, length
+   15 minutes, add arrival instructions and choose **Book viewing**. The toast says "Viewing booked".
+4. As the applicant, open **My viewings** (switch to the agency's membership from the no-access page or Profile if
+   asked). The booking shows the full address, the time and the instructions. Choose **Confirm I can attend**.
+5. Once the start time has passed, as the admin open the viewing: it shows **Outcome needed**. Choose
+   **Record outcome**, pick **Attended** and save.
+6. As the applicant, apply for the same listing from its apply page. As the admin, open the application: the
+   **Viewing** row reads "<date>, <time> - Attended".
+7. Optional: request a viewing of another listing, then close that listing as the admin. The applicant's viewing shows
+   "The listing has closed".
+
 Running the retention purge by hand: `docker compose run --rm api python -m app.cli purge-applications` (it also clears
-reporters' IP hashes after 30 days and deletes resolved reports 12 months after resolution).
+reporters' IP hashes after 30 days, deletes resolved reports 12 months after resolution, and blanks the message and
+internal note of viewings that ended more than `PP_APPLICATION_RETENTION_DAYS` days ago; its output has
+`viewings_purged`).
 
 ## Using the dev S3 bucket from your laptop
 
```

- [ ] **Step 2: Run the tests and the gate**

Run (from the repository root): `git diff HEAD -- docs/runbooks | perl -CSD -ne 'print if /^\+/ && /\x{2014}/'`
Expected: no output (no em dash added). Read both sections once against the spec's section 11 end-to-end item.

- [ ] **Step 3: Commit**

```bash
git add docs/runbooks/dev-setup.md docs/runbooks/local-dev.md
git commit -m "docs(runbook): viewings live run, purge output and erasure blocker" \
  --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```

---

### Task V-1: Final verification

**Depends on:** R-1.

**Files:** none changed (fix any failure in the task that introduced it, with its own commit).

**Interfaces:**
- Consumes: everything above.
- Produces: a clean branch ready for review; nothing is pushed.

- [ ] **Step 1: Backend lint, format, types and the full suite with the coverage gate**

Run (from `backend/`): `uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest --cov=app --cov-report=term-missing --cov-fail-under=85 -q`
Expected: PASS (991 tests), total coverage about 98% (the gate is 85%). Re-run the one known flaky test alone if it fails (part 01, B-4 step 5).

- [ ] **Step 2: OpenAPI drift check for both clients (the CI step)**

Run (from the repository root): `export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH" && (cd backend && uv run python -m app.cli export-openapi --out ../frontend/openapi.json) && (cd frontend && npm run gen:api) && (cd public-site && npm run gen:api) && git diff --exit-code -- frontend/openapi.json frontend/src/api/schema.d.ts public-site/src/api/schema.d.ts`
Expected: exit code 0.

- [ ] **Step 3: Frontend**

Run (from `frontend/`): `export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH" && npm run lint && npm run typecheck && npm test && npm run build`
Expected: PASS (331 tests); the build succeeds.

- [ ] **Step 4: Public site**

Run (from `public-site/`): `export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH" && npm run lint && npm run typecheck && npm test && npm run build && npm run test:http`
Expected: PASS (24 and 4 tests); the build succeeds.

- [ ] **Step 5: No em dashes and no company names added on the branch**

Run (from the repository root): `git diff a1ed2a6 HEAD | perl -CSD -ne 'print if /^\+/ && /\x{2014}/'`
Expected: no output. Read the added lines for any company or product name other than "Property Platform".

- [ ] **Step 6: Scope check**

Run (from the repository root): `git diff --name-only a1ed2a6 HEAD` and `git status --short`
Expected: exactly the files in the three parts' File Structure tables, plus the spec and these plans if the controller committed them on the branch; nothing staged or modified. Do not push; hand the branch to review (superpowers:requesting-code-review, then superpowers:finishing-a-development-branch). The live run in the runbook is for the operator.

---

## Self-review against the spec

| Spec item | Where |
|---|---|
| 2 D1, 4.1: signed-in request from a published listing accepting applications; same gate as applying | B-2 `test_a_user_without_membership_requests_a_viewing`, `test_request_refusals` |
| 2 D2, 7: one to three preferred times, phone, message, with the verbatim 422 messages | B-2 `test_request_field_rules`, `test_viewing_rules.py`; F-1 `validate.test.ts` |
| 2 D3, 4.2: book a single time, move clears the confirmation, confirm | B-2 `test_book_confirm_and_move`, `test_booking_time_rules`, `test_confirm_rules`; F-2 offer-a-time test |
| 2 D4, 4.4: outcome after the start time, correction, never back to booked | B-2 `test_outcome_rules_and_correction`; F-2 record-outcome test |
| 2 D5: viewing optional; applying still works | B-2 `test_a_person_may_ask_again_after_cancelling_and_may_apply_without_a_viewing`; F-1 request test (form stays) |
| 2 D6, 4.5: application viewing derived at read time, note for staff only | B-3 `test_the_application_shows_the_leads_latest_viewing_that_was_not_cancelled`; F-2 application tests |
| 2 D7, 6.1, 6.2: agency and owner coordinate; landlords read only; resolver | B-2 `test_who_sees_what_and_who_may_act`, `test_the_owner_of_a_workspace_coordinates_its_viewings`; matrix |
| 2 D8, 6.3: address only while booked for the requester; who sees what | B-2 `test_book_confirm_and_move`, `test_who_sees_what_and_who_may_act`; F-1 My viewings test |
| 2 D9: no notifications; My viewings and the Viewings badge | F-1 My viewings; F-2 sidebar badge test |
| 2 D10: phone saved to the account, blanked by erasure | B-2 request test (`_account`); existing erasure blanks `users.phone` |
| 2 D11, 4.3: listing close and tenancy activation cancel; take-down does not | B-3 close, activation and take-down tests |
| 2 D12, 10.2: open viewing blocks erasure; blanking | B-4 erasure tests; F-2 blocker text |
| 5.1: table, constraints, indexes, grants | B-1 `test_viewings_schema.py` |
| 5.2: permissions 24 to 26 and role grants; non-superuser upgrade and downgrade | B-1 `test_reference_data.py`, `test_migrations_nonsuperuser.py` (downgrades through 0014 and upgrades again as a non-superuser owner), matrix `test_role_permissions_match_the_spec` |
| 5.3: per-user hourly limit, shared per-IP limit | B-2 `test_requests_are_limited_per_user_and_refusals_do_not_count`, `test_requests_share_the_per_ip_limit` |
| 6.2: every route in the isolation matrix, cookie and bearer, each role, other agency | B-2 matrix changes |
| 7: routes, shapes, 409 on a lost race | B-2 `test_conditional_updates_let_exactly_one_of_two_concurrent_actions_win` |
| 8: frontend screens and copy | F-1, F-2 |
| 9: public site link | P-1 |
| 10.1: audit actions with codes only | B-2 `test_audit_metadata_never_holds_personal_text_or_times`, B-3 cancel audits |
| 10.3: retention and the membership rule | B-4 retention tests |
| 11: end to end documented | R-1 |
| 12: delivery order | B-1 to V-1 |

Placeholder scan: no "TBD", "TODO", "similar to Task", or step without its code. Every diff and file above was generated from commits that were applied and tested in order in a scratch clone of this repository (results in the overview).
