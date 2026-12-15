# Public Marketplace Part 04: App Frontend, Infrastructure, CI and Runbook Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** In the React app: the deposit field with the England cap message, the take-down banner on a listing, the deposit on the apply page, and the operator area (reports queue, report detail with Take down, Restore and Dismiss, listing lookup). In AWS (code only): the public site as a second Fargate service behind the existing CloudFront and load balancer, private DNS for the API, the report salt secret, and infra tests that pin the new behaviours and that the site has no database or secret access. CI builds, lints, type-checks and tests the site and the deploy workflow ships its image. The runbook covers the operator's live run. Then the final verification of the whole branch.

**Architecture:** The app reads `operator_permissions` from `/auth/me` (`isOperator`, `canOperate` in `AuthProvider`); `/operator/*` routes render inside their own `OperatorLayout`; an operator without a membership is sent there. `ListingForm` sends `deposit_pence` (null when empty) and shows the API's field error; `ListingEditor` shows the banner from `ListingOut.moderation`. In CDK, `AppStack` gains the site task, service, security group and target group, two listener rules ahead of the API rule, a Cloud Map namespace with the API registered as `api`, and the `pp-<env>/report-ip-salt` secret; `WebStack` gains four behaviours with a 60-second cache policy; `RegistryStack` a second repository; the CI role may push it and record its tag.

**Tech Stack:** React 18, Vite, TypeScript, TanStack Query, openapi-fetch, MSW, Vitest; AWS CDK (Python) with `aws_servicediscovery`; GitHub Actions.

**Spec:** `docs/superpowers/specs/2026-12-16-public-marketplace-design.md`, sections 7.4, 8, 9, 11 (app frontend, end to end), 12 (items 6 to 8). Overview, contracts and plan-writer notes: `docs/superpowers/plans/2026-12-16-marketplace-00-overview.md`. Needs parts 02 (API types) and 03 (the site, for infra and CI).

## Global Constraints

Everything in the overview's "Global Constraints" applies. In addition, for this part:

- Frontend copy, verbatim: banner `Removed from the marketplace by the platform: {reason label}. Contact support to appeal.`; deposit label `Deposit (£, optional)`, hint `In England a deposit can be at most 5 weeks' rent (6 weeks when the rent is £50,000 a year or more).`, client error `Enter the deposit in pounds, like 1500, or leave it empty`; operator nav `Reports`, `Listings`; Profile row `Operator area`; toasts `Listing taken down`, `Listing restored`, `Reports dismissed`.
- Agents never run `cdk deploy`, never call AWS, never push images; infra is verified by its tests (which synthesise the whole app with no credentials).
- Infra code keeps the existing line length (110) and style; the CI role stays least-privilege.

## Plan-writer notes

The overview's notes 2, 3, 5, 26, 28 to 30 apply to this part. Specific to it:

1. **Operator area without the agency shell.** It is not inside `AppLayout` (whose menus come from membership roles); it has its own layout, so an operator never sees an agency menu (spec 7.5).
2. **The operator is sent to the area** when they have no active membership; `/operator/*` for anyone without operator permissions shows "Page not found", the same as any unknown path.
3. **Deposit on the form** is entered in pounds like the rent; empty means no deposit (sent as `null`, which also removes an existing deposit). The England cap is enforced by the API; the hint explains it; the API's message appears under the field.
4. **Report salt secret in the migration task too.** The settings refuse to load outside `local` without it, and the migration task runs CLI commands (including `grant-operator`) with the same settings.
5. **Site health and scale.** 256 CPU and 512 MB, the same desired count as the API (so `apiDesiredCount=0` on first install also holds the site at zero), container and target-group health on `/robots.txt` (no API call).
6. **Deploy workflow.** The site image is tagged with the commit SHA like the API image, in its own immutable repository, and its tag is recorded in `/pp/dev/site-image-tag` before `cdk deploy`; the smoke test checks `/robots.txt` and `/to-rent` through CloudFront.

## File Structure

| File | Responsibility | Task |
|---|---|---|
| `frontend/src/lib/labels.ts` (modify) | `REPORT_REASON_LABELS` | F-1 |
| `frontend/src/pages/listings/ListingForm.tsx`, `ListingEditor.tsx`, `listing.test.tsx` (modify) | Deposit field; banner; tests | F-1 |
| `frontend/src/pages/apply/ListingSummary.tsx`, `apply.test.tsx` (modify) | Deposit on the apply page | F-1 |
| `frontend/src/auth/AuthProvider.tsx` (modify) | `isOperator`, `canOperate` | F-2 |
| `frontend/src/layout/nav.ts` (modify) | `OPERATOR_SIDEBAR` | F-2 |
| `frontend/src/routes.tsx` (modify) | `/operator/*` routes; landing for operators | F-2 |
| `frontend/src/pages/Profile.tsx` (modify) | "Operator area" row | F-2 |
| `frontend/src/pages/operator/{OperatorLayout,ReportsQueue,OperatorListing,ListingLookup}.tsx`, `queries.ts`, `operator.test.tsx` (create) | The operator area | F-2 |
| `infra/pp_infra/app_service.py` (modify) | Site task, service, security group, target group, listener rules, Cloud Map, report salt | I-1 |
| `infra/pp_infra/web.py` (modify) | Four CloudFront behaviours, cache and origin request policies | I-1 |
| `infra/pp_infra/registry.py`, `config.py`, `cicd.py`, `infra/app.py` (modify) | Site repository, tag parameter, CI role, wiring | I-1 |
| `infra/tests/test_app_service.py`, `test_web.py`, `test_cicd.py`, `test_monitoring.py` (modify) | New behaviours; no database or secret access for the site | I-1 |
| `.github/workflows/ci.yml`, `deploy-dev.yml` (modify) | Site job and image scan; build, push and record the site image; smoke test | I-2 |
| `docs/runbooks/local-dev.md`, `dev-setup.md` (modify) | Local marketplace and the live run; AWS operations | R-1 |

## Task graph

| ID | Task | Depends on |
|---|---|---|
| F-1 | Deposit field, take-down banner, deposit on the apply page | part 02 |
| F-2 | Operator area | F-1 |
| I-1 | Infrastructure for the site, private DNS and the report salt | part 03 |
| I-2 | CI and deploy workflow for the site | I-1 |
| R-1 | Runbook | F-2, I-2 |
| V-1 | Final verification | R-1 |

F-1 and F-2 can run in parallel with part 03 and I-1 (they touch different directories).

---

### Task F-1: Deposit field, take-down banner, deposit on the apply page

**Depends on:** part 02 (the generated types carry `deposit_pence` and `moderation`).

**Files:**
- Modify: `frontend/src/lib/labels.ts`, `frontend/src/pages/apply/ListingSummary.tsx`, `frontend/src/pages/apply/apply.test.tsx`, `frontend/src/pages/listings/ListingEditor.tsx`, `frontend/src/pages/listings/ListingForm.tsx`, `frontend/src/pages/listings/listing.test.tsx`

**Interfaces:**
- Consumes: `ListingOut.deposit_pence`, `ListingOut.moderation`, `PublicListingOut.deposit_pence`, `ListingIn.deposit_pence`; `poundsToPence`, `penceToPounds`, `formatMoney`; `label`.
- Produces: `REPORT_REASON_LABELS` in `@/lib/labels`; `ListingForm` value `deposit` and `validateListing` error key `deposit_pence`.

What this task proves: the deposit field shows the saved deposit, refuses text that is not money before calling the API, sends pence (or null) and shows the API's England cap message under the field; a taken-down listing shows the banner with the reason label and can still be edited; the apply page shows the deposit when set; the create body now carries `deposit_pence: null`.

- [ ] **Step 1: Write the failing tests**

`frontend/src/pages/apply/apply.test.tsx` (change):
```diff
diff --git a/frontend/src/pages/apply/apply.test.tsx b/frontend/src/pages/apply/apply.test.tsx
index 6673df2..b8c122e 100644
--- a/frontend/src/pages/apply/apply.test.tsx
+++ b/frontend/src/pages/apply/apply.test.tsx
@@ -155,3 +155,10 @@ test("the add buttons stop at 10 people", async () => {
   expect(screen.getByRole("button", { name: "Add a joint applicant" })).toBeDisabled();
   expect(screen.getByText("10 of 10 people, including you.")).toBeInTheDocument();
 });
+
+test("the deposit is shown when the listing has one", async () => {
+  listing({ deposit_pence: 150000 });
+  renderWithProviders(<AppRoutes />, { route: ROUTE });
+  expect(await screen.findByText("Deposit")).toBeInTheDocument();
+  expect(screen.getByText("£1,500")).toBeInTheDocument();
+});
```

`frontend/src/pages/listings/listing.test.tsx` (change):
```diff
diff --git a/frontend/src/pages/listings/listing.test.tsx b/frontend/src/pages/listings/listing.test.tsx
index 14cd4da..1e317f9 100644
--- a/frontend/src/pages/listings/listing.test.tsx
+++ b/frontend/src/pages/listings/listing.test.tsx
@@ -59,6 +59,7 @@ test("creates a draft listing after client-side validation", async () => {
     area_label: "Canary Wharf",
     rent_pence: 145000,
     rent_frequency: "monthly",
+    deposit_pence: null,
     available_from: "2027-01-15",
     accepting_applications: true,
   });
@@ -464,3 +465,47 @@ test("a listing that fails to load is reported on the property card", async () =
   expect(await within(card).findByText("Could not load the listing.")).toBeInTheDocument();
   expect(within(card).queryByText("No open listing.")).not.toBeInTheDocument();
 });
+
+test("the deposit is optional, checked as pounds and refused by the API over the England cap", async () => {
+  setup("agency_staff", listingFixture({ deposit_pence: 150000 }));
+  const bodies: unknown[] = [];
+  server.use(
+    http.patch("*/api/v1/listings/l-alder", async ({ request }) => {
+      bodies.push(await request.json());
+      return HttpResponse.json(
+        {
+          type: "validation-error",
+          title: "Invalid request",
+          status: 422,
+          errors: [{ loc: ["body", "deposit_pence"], msg: "The deposit cannot be more than 5 weeks' rent (£1,673.07) for a property in England." }],
+        },
+        { status: 422 },
+      );
+    }),
+  );
+  renderWithProviders(<AppRoutes />, { route: "/properties/p-alder/listing" });
+  const deposit = await screen.findByLabelText("Deposit (£, optional)");
+  expect(deposit).toHaveValue("1500");
+  await userEvent.clear(deposit);
+  await userEvent.type(deposit, "lots");
+  await userEvent.click(screen.getByRole("button", { name: "Save listing" }));
+  expect(await screen.findByLabelText("Deposit (£, optional)")).toHaveAccessibleDescription(
+    expect.stringContaining("Enter the deposit in pounds, like 1500, or leave it empty"),
+  );
+  expect(bodies).toEqual([]);
+  await userEvent.clear(deposit);
+  await userEvent.type(deposit, "1,700");
+  await userEvent.click(screen.getByRole("button", { name: "Save listing" }));
+  expect(await screen.findByText("The deposit cannot be more than 5 weeks' rent (£1,673.07) for a property in England.")).toBeInTheDocument();
+  expect(bodies).toHaveLength(1);
+  expect(bodies[0]).toMatchObject({ deposit_pence: 170000 });
+});
+
+test("a listing taken down by the platform shows the banner and can still be edited", async () => {
+  setup("agency_admin", listingFixture({ status: "published", moderation: { reason: "misleading", hidden_at: "2026-12-16T10:00:00Z" } }));
+  renderWithProviders(<AppRoutes />, { route: "/properties/p-alder/listing" });
+  expect(await screen.findByRole("alert")).toHaveTextContent(
+    "Removed from the marketplace by the platform: Misleading information. Contact support to appeal.",
+  );
+  expect(screen.getByRole("button", { name: "Save listing" })).toBeEnabled();
+});
```

- [ ] **Step 2: Run the tests to verify they fail**

Run (from `frontend/`): `export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH" && npx vitest run src/pages/listings/listing.test.tsx src/pages/apply/apply.test.tsx`
Expected: FAIL: no field labelled `Deposit (£, optional)`, no banner, no `Deposit` fact, and the create body lacks `deposit_pence`.

- [ ] **Step 3: Add the deposit field, the banner and the apply page deposit**

`frontend/src/lib/labels.ts` (change):
```diff
diff --git a/frontend/src/lib/labels.ts b/frontend/src/lib/labels.ts
index 1e0142f..87892f0 100644
--- a/frontend/src/lib/labels.ts
+++ b/frontend/src/lib/labels.ts
@@ -61,3 +61,13 @@ export const PERSON_KIND_LABELS: Record<string, string> = {
   joint_applicant: "Joint applicant",
   occupier: "Adult occupier",
 };
+
+// Spec 2026-12-16, 7.1: why a listing was reported or taken down.
+export const REPORT_REASON_LABELS: Record<string, string> = {
+  scam: "Suspected scam",
+  discriminatory: "Discriminatory content",
+  misleading: "Misleading information",
+  already_let: "Already let",
+  offensive: "Offensive content",
+  other: "Other",
+};
```

`frontend/src/pages/apply/ListingSummary.tsx` (change):
```diff
diff --git a/frontend/src/pages/apply/ListingSummary.tsx b/frontend/src/pages/apply/ListingSummary.tsx
index b27bb8c..9b2bc83 100644
--- a/frontend/src/pages/apply/ListingSummary.tsx
+++ b/frontend/src/pages/apply/ListingSummary.tsx
@@ -1,6 +1,6 @@
 import { useState } from "react";
 import type { components } from "@/api/schema";
-import { formatDate, formatRent } from "@/lib/format";
+import { formatDate, formatMoney, formatRent } from "@/lib/format";
 import { FURNISHING_LABELS, PROPERTY_TYPE_LABELS, label } from "@/lib/labels";
 import { Card } from "@/ui";
 
@@ -12,6 +12,7 @@ export function ListingSummary({ listing }: { listing: PublicListingOut }) {
   const main = photos[current];
   const facts = [
     { label: "Rent", value: formatRent(listing.rent_pence, listing.rent_frequency) },
+    ...(listing.deposit_pence != null ? [{ label: "Deposit", value: formatMoney(listing.deposit_pence) }] : []),
     { label: "Available from", value: formatDate(listing.available_from) },
     { label: "Bedrooms", value: String(listing.bedrooms) },
     { label: "Bathrooms", value: String(listing.bathrooms) },
```

`frontend/src/pages/listings/ListingEditor.tsx` (change):
```diff
diff --git a/frontend/src/pages/listings/ListingEditor.tsx b/frontend/src/pages/listings/ListingEditor.tsx
index 30fb29c..1557d5c 100644
--- a/frontend/src/pages/listings/ListingEditor.tsx
+++ b/frontend/src/pages/listings/ListingEditor.tsx
@@ -1,5 +1,6 @@
 import { useParams } from "react-router-dom";
 import { useAuth } from "@/auth/AuthProvider";
+import { REPORT_REASON_LABELS, label } from "@/lib/labels";
 import { LoadError, PageHeader, Spinner } from "@/ui";
 import { Forbidden } from "../Forbidden";
 import { usePropertyQuery } from "../properties/queries";
@@ -26,6 +27,11 @@ function ListingEditorBody({ propertyId }: { propertyId: string }) {
   return (
     <div className="space-y-4">
       <PageHeader back={`/properties/${propertyId}`} title="Listing" subtitle={`${p.address_line1}, ${p.town} ${p.postcode}`} />
+      {l?.moderation && (
+        <p role="alert" className="rounded-card border border-red-200 bg-red-50 p-4 text-sm font-semibold text-red-700">
+          {`Removed from the marketplace by the platform: ${label(REPORT_REASON_LABELS, l.moderation.reason)}. Contact support to appeal.`}
+        </p>
+      )}
       {l ? (
         <>
           <PublishPanel listing={l} />
```

`frontend/src/pages/listings/ListingForm.tsx` (change):
```diff
diff --git a/frontend/src/pages/listings/ListingForm.tsx b/frontend/src/pages/listings/ListingForm.tsx
index e81d522..29dadcc 100644
--- a/frontend/src/pages/listings/ListingForm.tsx
+++ b/frontend/src/pages/listings/ListingForm.tsx
@@ -16,6 +16,7 @@ type Values = {
   area_label: string;
   rent: string;
   rent_frequency: string;
+  deposit: string;
   available_from: string;
   accepting_applications: boolean;
 };
@@ -27,6 +28,10 @@ export function validateListing(v: Values): FieldErrors {
   if (!v.area_label.trim()) errors.area_label = "Enter the area, for example Canary Wharf";
   const pence = poundsToPence(v.rent);
   if (pence === null || pence <= 0 || pence > MAX_RENT_PENCE) errors.rent_pence = "Enter the rent in pounds, like 1450";
+  if (v.deposit.trim()) {
+    const deposit = poundsToPence(v.deposit);
+    if (deposit === null || deposit > MAX_RENT_PENCE) errors.deposit_pence = "Enter the deposit in pounds, like 1500, or leave it empty";
+  }
   if (!v.available_from) errors.available_from = "Choose the date the property is available from";
   return errors;
 }
@@ -39,10 +44,11 @@ function initial(listing: ListingOut | null): Values {
         area_label: listing.area_label,
         rent: penceToPounds(listing.rent_pence),
         rent_frequency: listing.rent_frequency,
+        deposit: listing.deposit_pence == null ? "" : penceToPounds(listing.deposit_pence),
         available_from: listing.available_from,
         accepting_applications: listing.accepting_applications,
       }
-    : { headline: "", description: "", area_label: "", rent: "", rent_frequency: "monthly", available_from: "", accepting_applications: true };
+    : { headline: "", description: "", area_label: "", rent: "", rent_frequency: "monthly", deposit: "", available_from: "", accepting_applications: true };
 }
 
 export function ListingForm({ propertyId, listing }: { propertyId: string; listing: ListingOut | null }) {
@@ -63,6 +69,7 @@ export function ListingForm({ propertyId, listing }: { propertyId: string; listi
         area_label: values.area_label.trim(),
         rent_pence: poundsToPence(values.rent) ?? 0,
         rent_frequency: values.rent_frequency as ListingIn["rent_frequency"],
+        deposit_pence: values.deposit.trim() ? poundsToPence(values.deposit) : null,
         available_from: values.available_from,
         accepting_applications: values.accepting_applications,
       };
@@ -108,6 +115,16 @@ export function ListingForm({ propertyId, listing }: { propertyId: string; listi
           <DateField label="Available from" name="available_from" value={values.available_from} onChange={set("available_from")} error={errors.available_from} required />
           <TextField label="Rent (£)" name="rent" value={values.rent} onChange={set("rent")} error={errors.rent_pence} inputMode="decimal" maxLength={13} required />
           <SelectField label="Rent is paid" name="rent_frequency" value={values.rent_frequency} onChange={set("rent_frequency")} options={toOptions(RENT_FREQUENCY_LABELS)} error={errors.rent_frequency} />
+          <TextField
+            label="Deposit (£, optional)"
+            name="deposit"
+            value={values.deposit}
+            onChange={set("deposit")}
+            error={errors.deposit_pence}
+            inputMode="decimal"
+            maxLength={13}
+            hint="In England a deposit can be at most 5 weeks' rent (6 weeks when the rent is £50,000 a year or more)."
+          />
           <div className="md:col-span-2">
             <CheckboxField
               label="Accepting applications"
```

- [ ] **Step 4: Run the tests and the gate**

Run (from `frontend/`): `export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH" && npm run lint && npm run typecheck && npm test`
Expected: PASS (297 tests).

- [ ] **Step 5: Commit**

```bash
git add frontend/src/lib/labels.ts frontend/src/pages/apply/ListingSummary.tsx frontend/src/pages/apply/apply.test.tsx frontend/src/pages/listings/ListingEditor.tsx frontend/src/pages/listings/ListingForm.tsx frontend/src/pages/listings/listing.test.tsx
git commit -m "feat(frontend): listing deposit field, take-down banner and deposit on the apply page" \
  --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```

---

### Task F-2: Operator area

**Depends on:** F-1.

**Files:**
- Create: `frontend/src/pages/operator/ListingLookup.tsx`, `frontend/src/pages/operator/OperatorLayout.tsx`, `frontend/src/pages/operator/OperatorListing.tsx`, `frontend/src/pages/operator/ReportsQueue.tsx`, `frontend/src/pages/operator/operator.test.tsx`, `frontend/src/pages/operator/queries.ts`
- Modify: `frontend/src/auth/AuthProvider.tsx`, `frontend/src/layout/nav.ts`, `frontend/src/pages/Profile.tsx`, `frontend/src/routes.tsx`

**Interfaces:**
- Consumes: `MeOut.operator_permissions`; operator API types (`ReportGroupsOut`, `OperatorListingDetailOut`, `OperatorListingOut`, `TakeDownIn`); `REPORT_REASON_LABELS`; UI kit (`Dialog`, `Card`, `KeyValue`, `LinkRow`, `Badge`, `SelectField`, `TextArea`, `TextField`, `FormError`, `PageHeader`, `useToast`).
- Produces: `useAuth().isOperator`, `useAuth().canOperate(permission)`; `OPERATOR_SIDEBAR`; routes `/operator` (to `/operator/reports`), `/operator/reports`, `/operator/listings`, `/operator/listings/:slug`; components `OperatorLayout`, `ReportsQueue`, `OperatorListing`, `ListingLookup`; queries `useReportGroups(page)`, `useOperatorListing(slug)`, `useListingLookup(q)` under the `["operator", ...]` keys.

What this task proves: an operator without a membership lands on the reports queue with its own menu and no agency menu; non-operators get "Page not found" at `/operator/...`; an operator with a membership reaches the area from Profile and has a way back; take down needs a reason and a note, posts them and shows the take-down; restore needs a note; dismiss confirms first; lookup lists published and taken-down listings.

- [ ] **Step 1: Write the failing tests**

`frontend/src/pages/operator/operator.test.tsx` (new file):
```tsx
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { meFixture, type Schemas } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

const OPERATOR_PERMISSIONS = ["marketplace.listings.moderate", "marketplace.listings.view", "marketplace.reports.view"];

function operatorMe(withMembership = false) {
  const base = meFixture("agency_admin");
  return withMembership
    ? { ...base, operator_permissions: OPERATOR_PERMISSIONS }
    : { ...base, memberships: [], active_membership_id: null, permissions: [], operator_permissions: OPERATOR_PERMISSIONS };
}

const LISTING: Schemas["OperatorListingOut"] = {
  slug: "k3J9xQ2mP0aZ",
  headline: "Bright two-bed flat near the park",
  description: "A bright flat.",
  area_label: "Headingley",
  town: "Leeds",
  postcode_district: "LS6",
  property_type: "flat",
  bedrooms: 2,
  bathrooms: 1,
  furnishing: "furnished",
  rent_pence: 145000,
  rent_frequency: "monthly",
  rent_pcm_pence: 145000,
  deposit_pence: null,
  available_from: "2027-01-15",
  accepting_applications: true,
  published_at: "2026-12-10T09:00:00Z",
  advertiser_label: "Prime Property Management",
  photos: [],
  apply_path: "/apply/k3J9xQ2mP0aZ",
  hidden_at: null,
  hidden_reason: null,
};

function detail(overrides: Partial<Schemas["OperatorListingDetailOut"]> = {}): Schemas["OperatorListingDetailOut"] {
  return {
    slug: LISTING.slug,
    listing: LISTING,
    moderation: null,
    open_reports: [
      { id: "r1", reason: "scam", note: "Asked for money first", contact_email: "reporter@example.test", created_at: "2026-12-15T09:00:00Z" },
    ],
    ...overrides,
  };
}

test("an operator without a membership lands on the reports queue", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(operatorMe())),
    http.get("*/api/v1/operator/reports", () =>
      HttpResponse.json({
        items: [
          { slug: LISTING.slug, headline: LISTING.headline, town: "Leeds", on_marketplace: true, hidden: false, open_reports: 3, reasons: { misleading: 1, scam: 2 }, latest_report_at: "2026-12-15T09:00:00Z" },
          { slug: "gonegonegone", headline: null, town: null, on_marketplace: false, hidden: false, open_reports: 1, reasons: { other: 1 }, latest_report_at: "2026-12-14T09:00:00Z" },
        ],
        page: 1,
        total: 2,
        total_pages: 1,
      }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/" });
  expect(await screen.findByRole("heading", { level: 1, name: "Reports" })).toBeInTheDocument();
  const nav = screen.getByRole("navigation", { name: "Operator" });
  expect(within(nav).getAllByRole("link").map((l) => l.textContent)).toEqual(["Reports", "Listings"]);
  expect(screen.getByText("3 open reports: Misleading information (1), Suspected scam (2)")).toBeInTheDocument();
  expect(screen.getByText("Live")).toBeInTheDocument();
  expect(screen.getByText("No longer on the marketplace")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: /Bright two-bed flat near the park/ })).toHaveAttribute("href", `/operator/listings/${LISTING.slug}`);
  expect(screen.queryByRole("navigation", { name: "Main" })).toBeNull(); // no agency menu at all
});

test("people who are not operators never see the operator area", async () => {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("agency_admin"))));
  renderWithProviders(<AppRoutes />, { route: "/operator/reports" });
  expect(await screen.findByRole("heading", { name: "Page not found" })).toBeInTheDocument();
});

test("an operator with a membership reaches the area from Profile", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(operatorMe(true))),
    http.get("*/api/v1/operator/reports", () => HttpResponse.json({ items: [], page: 1, total: 0, total_pages: 1 })),
  );
  renderWithProviders(<AppRoutes />, { route: "/profile" });
  await userEvent.click(await screen.findByRole("button", { name: /Operator area/ }));
  expect(await screen.findByText("No open reports")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Back to the app" })).toHaveAttribute("href", "/home");
});

test("take down needs a reason and a note, then shows the take-down", async () => {
  let body: unknown = null;
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(operatorMe())),
    http.get(`*/api/v1/operator/listings/${LISTING.slug}`, () => HttpResponse.json(detail())),
    http.post(`*/api/v1/operator/listings/${LISTING.slug}/take-down`, async ({ request }) => {
      body = await request.json();
      return HttpResponse.json(
        detail({
          listing: { ...LISTING, hidden_at: "2026-12-16T10:00:00Z", hidden_reason: "misleading" },
          moderation: { reason: "misleading", note: "Rent does not match", hidden_at: "2026-12-16T10:00:00Z" },
          open_reports: [],
        }),
      );
    }),
    http.get("*/api/v1/operator/reports", () => HttpResponse.json({ items: [], page: 1, total: 0, total_pages: 1 })),
  );
  renderWithProviders(<AppRoutes />, { route: `/operator/listings/${LISTING.slug}` });
  expect(await screen.findByRole("heading", { level: 1, name: LISTING.headline })).toBeInTheDocument();
  expect(screen.getByText("Asked for money first")).toBeInTheDocument();
  expect(screen.getByText("Reply to reporter@example.test")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Take down" }));
  const dialog = screen.getByRole("dialog", { name: "Take down this listing?" });
  const confirm = within(dialog).getByRole("button", { name: "Take down" });
  expect(confirm).toBeDisabled();
  await userEvent.selectOptions(within(dialog).getByLabelText("Reason"), "misleading");
  await userEvent.type(within(dialog).getByLabelText("Note for the record"), "Rent does not match");
  await userEvent.click(confirm);
  expect(await screen.findByRole("status")).toHaveTextContent("Listing taken down");
  expect(body).toEqual({ reason: "misleading", note: "Rent does not match" });
  expect(screen.getByText("Taken down")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Restore" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Take down" })).toBeNull();
});

test("restore and dismiss", async () => {
  const calls: string[] = [];
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(operatorMe())),
    http.get(`*/api/v1/operator/listings/${LISTING.slug}`, () =>
      HttpResponse.json(detail({ moderation: { reason: "scam", note: "Fake", hidden_at: "2026-12-16T10:00:00Z" }, open_reports: [] })),
    ),
    http.post(`*/api/v1/operator/listings/${LISTING.slug}/restore`, async ({ request }) => {
      calls.push(JSON.stringify(await request.json()));
      return HttpResponse.json(detail({ moderation: null }));
    }),
    http.post(`*/api/v1/operator/listings/${LISTING.slug}/dismiss`, () => {
      calls.push("dismiss");
      return HttpResponse.json(detail({ open_reports: [] }));
    }),
    http.get("*/api/v1/operator/reports", () => HttpResponse.json({ items: [], page: 1, total: 0, total_pages: 1 })),
  );
  renderWithProviders(<AppRoutes />, { route: `/operator/listings/${LISTING.slug}` });
  await userEvent.click(await screen.findByRole("button", { name: "Restore" }));
  const dialog = screen.getByRole("dialog", { name: "Restore this listing?" });
  await userEvent.type(within(dialog).getByLabelText("Note for the record"), "Checked with the agency");
  await userEvent.click(within(dialog).getByRole("button", { name: "Restore" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Listing restored");
  await userEvent.click(screen.getByRole("button", { name: "Dismiss reports" }));
  await userEvent.click(within(screen.getByRole("dialog", { name: "Dismiss these reports?" })).getByRole("button", { name: "Dismiss reports" }));
  expect(await screen.findByText("Reports dismissed")).toBeInTheDocument();
  expect(calls).toEqual([JSON.stringify({ note: "Checked with the agency" }), "dismiss"]);
});

test("listing lookup finds published and taken-down listings", async () => {
  let asked = "";
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(operatorMe())),
    http.get("*/api/v1/operator/listings", ({ request }) => {
      asked = new URL(request.url).searchParams.get("q") ?? "";
      return HttpResponse.json([LISTING, { ...LISTING, slug: "hiddenhidden", hidden_at: "2026-12-16T10:00:00Z", hidden_reason: "offensive" }]);
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/operator/listings" });
  await userEvent.type(await screen.findByLabelText("Listing code or headline"), "flat");
  await userEvent.click(screen.getByRole("button", { name: "Search" }));
  expect(await screen.findByText("Taken down: Offensive content")).toBeInTheDocument();
  expect(asked).toBe("flat");
  expect(screen.getAllByRole("link", { name: /Bright two-bed flat/ })).toHaveLength(2);
});
```

- [ ] **Step 2: Run the tests to verify they fail**

Run (from `frontend/`): `export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH" && npx vitest run src/pages/operator/operator.test.tsx`
Expected: FAIL: the operator routes do not exist (`Page not found` or the access page instead of the queue).

- [ ] **Step 3: Add the operator flags, navigation, routes, Profile entry and the operator pages**

`frontend/src/auth/AuthProvider.tsx` (change):
```diff
diff --git a/frontend/src/auth/AuthProvider.tsx b/frontend/src/auth/AuthProvider.tsx
index db5a7eb..b5766fd 100644
--- a/frontend/src/auth/AuthProvider.tsx
+++ b/frontend/src/auth/AuthProvider.tsx
@@ -18,6 +18,9 @@ type AuthApi = {
   can: (permission: string) => boolean;
   /** True when the user holds any of the permissions (for example `properties.manage` or its `_own` variant). */
   canAny: (...permissions: string[]) => boolean;
+  /** A platform operator (held through the platform, never through a membership). */
+  isOperator: boolean;
+  canOperate: (permission: string) => boolean;
 };
 
 const AuthContext = createContext<AuthApi | null>(null);
@@ -66,6 +69,8 @@ export function AuthProvider({ children }: { children: ReactNode }) {
       role: activeMembership?.role ?? null,
       can: (permission) => me?.permissions.includes(permission) ?? false,
       canAny: (...permissions) => permissions.some((p) => me?.permissions.includes(p) ?? false),
+      isOperator: (me?.operator_permissions.length ?? 0) > 0,
+      canOperate: (permission) => me?.operator_permissions.includes(permission) ?? false,
     };
   }, [me, query.isPending, query.isError, refetch, queryClient]);
 
```

`frontend/src/layout/nav.ts` (change):
```diff
diff --git a/frontend/src/layout/nav.ts b/frontend/src/layout/nav.ts
index 3be25b8..1270868 100644
--- a/frontend/src/layout/nav.ts
+++ b/frontend/src/layout/nav.ts
@@ -119,6 +119,12 @@ export const SIDEBAR: Record<RoleGroup, NavItem[]> = {
   ],
 };
 
+/** The platform operator's area (spec 2026-12-16, section 8). */
+export const OPERATOR_SIDEBAR: NavItem[] = [
+  { label: "Reports", to: "/operator/reports", icon: "alert", permission: "marketplace.reports.view" },
+  { label: "Listings", to: "/operator/listings", icon: "search", permission: "marketplace.listings.view" },
+];
+
 export const COMING_SOON_ROUTES = [
   { path: "/agreements", title: "Agreements" },
   { path: "/finance", title: "Finance" },
```

`frontend/src/pages/Profile.tsx` (change):
```diff
diff --git a/frontend/src/pages/Profile.tsx b/frontend/src/pages/Profile.tsx
index 93bcd3b..b284030 100644
--- a/frontend/src/pages/Profile.tsx
+++ b/frontend/src/pages/Profile.tsx
@@ -8,7 +8,7 @@ import { ROLE_LABELS } from "@/layout/nav";
 import { Button, Card, KeyValue, ListRow, useToast } from "@/ui";
 
 export function Profile() {
-  const { me, activeMembership, switchMembership, logout: signOut, can } = useAuth();
+  const { me, activeMembership, switchMembership, logout: signOut, can, isOperator } = useAuth();
   const toast = useToast();
   const navigate = useNavigate();
 
@@ -57,6 +57,11 @@ export function Profile() {
           ))}
         </Card>
       )}
+      {isOperator && (
+        <Card title="Platform">
+          <ListRow title="Operator area" subtitle="Reports and listings on the marketplace" onClick={() => navigate("/operator/reports")} />
+        </Card>
+      )}
       {(can("staff.view") || !ownWorkspaceMembership(me)) && (
         <Card title="Settings">
           {can("staff.view") && <ListRow title="Team" subtitle="Invite and manage people" onClick={() => navigate("/team")} />}
```

`frontend/src/pages/operator/ListingLookup.tsx` (new file):
```tsx
import { useState, type FormEvent } from "react";
import { formatRent } from "@/lib/format";
import { REPORT_REASON_LABELS, label } from "@/lib/labels";
import { Badge, Button, Card, EmptyState, LinkRow, LoadError, PageHeader, Spinner, TextField } from "@/ui";
import { useListingLookup } from "./queries";

/** Find a published or taken-down listing by its slug or headline (spec 7.3). */
export function ListingLookup() {
  const [text, setText] = useState("");
  const [q, setQ] = useState("");
  const found = useListingLookup(q);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    setQ(text.trim());
  };
  return (
    <div className="space-y-4">
      <PageHeader title="Listings" subtitle="Find a listing on the marketplace" />
      <form onSubmit={submit} className="flex items-end gap-2" role="search">
        <div className="flex-1">
          <TextField label="Listing code or headline" name="q" value={text} onChange={setText} hint="At least 2 characters" />
        </div>
        <Button type="submit" disabled={text.trim().length < 2}>Search</Button>
      </form>
      {q.length >= 2 &&
        (found.isPending ? (
          <Spinner />
        ) : found.isError ? (
          <LoadError error={found.error} thing="listings" />
        ) : found.data.length === 0 ? (
          <EmptyState title="No listings found" text="Check the code, or try fewer words." />
        ) : (
          <Card>
            <ul className="divide-y divide-line">
              {found.data.map((l) => (
                <li key={l.slug}>
                  <LinkRow
                    to={`/operator/listings/${l.slug}`}
                    icon="photo"
                    title={l.headline}
                    lines={[`${l.town} ${l.postcode_district} · ${formatRent(l.rent_pence, l.rent_frequency)}`, `${l.slug} · ${l.advertiser_label}`]}
                    badge={l.hidden_reason ? <Badge tone="red">{`Taken down: ${label(REPORT_REASON_LABELS, l.hidden_reason)}`}</Badge> : undefined}
                  />
                </li>
              ))}
            </ul>
          </Card>
        ))}
    </div>
  );
}
```

`frontend/src/pages/operator/OperatorLayout.tsx` (new file):
```tsx
import { useMutation } from "@tanstack/react-query";
import { NavLink, Outlet } from "react-router-dom";
import { useAuth } from "@/auth/AuthProvider";
import { externalRedirect } from "@/auth/externalRedirect";
import { Icon } from "@/layout/Icon";
import { OPERATOR_SIDEBAR } from "@/layout/nav";
import { Button, useToast } from "@/ui";
import { NotFound } from "../NotFound";

/** The platform operator's area: reports and listings only, never agency data (spec 7.5). */
export function OperatorLayout() {
  const { me, isOperator, canOperate, logout } = useAuth();
  const toast = useToast();
  const signOut = useMutation({
    mutationFn: logout,
    onSuccess: (url) => externalRedirect.go(url),
    onError: () => toast.show("Could not log out, please try again", "error"),
  });
  if (!isOperator) return <NotFound />;
  const items = OPERATOR_SIDEBAR.filter((i) => !i.permission || canOperate(i.permission));
  return (
    <div className="min-h-screen md:flex">
      <aside className="flex shrink-0 flex-col bg-navy p-4 text-white md:w-64">
        <div className="mb-6 flex items-center gap-3 px-2">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-primary"><Icon name="shield" /></div>
          <p className="text-sm font-semibold">Platform operator</p>
        </div>
        <nav aria-label="Operator" className="flex flex-row gap-1 md:flex-col">
          {items.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              className={({ isActive }) => `flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-medium ${isActive ? "bg-white/10 text-white" : "text-white/70 hover:bg-white/5"}`}
            >
              <Icon name={item.icon} />
              {item.label}
            </NavLink>
          ))}
        </nav>
      </aside>
      <div className="flex min-h-screen flex-1 flex-col">
        <header className="flex items-center justify-between gap-3 px-5 pb-2 pt-6 md:px-8">
          <p className="truncate text-sm font-semibold text-body">{me?.user.email}</p>
          <div className="flex gap-2">
            {me?.active_membership_id && <NavLink to="/home" className="text-sm font-semibold text-primary">Back to the app</NavLink>}
            <Button variant="secondary" loading={signOut.isPending} onClick={() => signOut.mutate()}>Log out</Button>
          </div>
        </header>
        <main className="mx-auto w-full max-w-5xl flex-1 px-5 pb-10 md:px-8">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
```

`frontend/src/pages/operator/OperatorListing.tsx` (new file):
```tsx
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useParams } from "react-router-dom";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { fieldErrors, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { formatDate, formatMoney, formatRent } from "@/lib/format";
import { FURNISHING_LABELS, PROPERTY_TYPE_LABELS, REPORT_REASON_LABELS, label, toOptions } from "@/lib/labels";
import { Badge, Button, Card, Dialog, FormError, KeyValue, LoadError, PageHeader, SelectField, Spinner, TextArea, useToast } from "@/ui";
import { OPERATOR_KEY, useOperatorListing, type OperatorListingDetail } from "./queries";

type TakeDown = components["schemas"]["TakeDownIn"];
type Action = "take-down" | "restore" | "dismiss";
const DONE: Record<Action, string> = { "take-down": "Listing taken down", restore: "Listing restored", dismiss: "Reports dismissed" };

/** A listing as the public sees it, its take-down and its open reports (spec 7.3). */
export function OperatorListing() {
  const { slug = "" } = useParams();
  const detail = useOperatorListing(slug);
  if (detail.isPending) return <Spinner />;
  if (detail.isError) return <LoadError error={detail.error} thing="listing" />;
  return <OperatorListingBody detail={detail.data} />;
}

function OperatorListingBody({ detail }: { detail: OperatorListingDetail }) {
  const { canOperate } = useAuth();
  const queryClient = useQueryClient();
  const toast = useToast();
  const [open, setOpen] = useState<Action | null>(null);
  const [reason, setReason] = useState("scam");
  const [note, setNote] = useState("");
  const { listing, moderation, open_reports: reports, slug } = detail;

  const act = useMutation({
    mutationFn: async (action: Action) => {
      const path = { params: { path: { slug } } };
      if (action === "take-down") return unwrap(await api.POST("/api/v1/operator/listings/{slug}/take-down", { ...path, body: { reason: reason as TakeDown["reason"], note } }));
      if (action === "restore") return unwrap(await api.POST("/api/v1/operator/listings/{slug}/restore", { ...path, body: { note } }));
      return unwrap(await api.POST("/api/v1/operator/listings/{slug}/dismiss", path));
    },
    onSuccess: async (updated, action) => {
      queryClient.setQueryData([OPERATOR_KEY, "listing", slug], updated);
      await queryClient.invalidateQueries({ queryKey: [OPERATOR_KEY, "reports"] });
      setOpen(null);
      setNote("");
      toast.show(DONE[action]);
    },
  });
  const errors = fieldErrors(act.error);
  const close = () => {
    setOpen(null);
    act.reset();
  };
  const moderate = canOperate("marketplace.listings.moderate");

  return (
    <div className="space-y-4">
      <PageHeader
        back="/operator/reports"
        title={listing?.headline ?? slug}
        subtitle={listing ? `${listing.area_label}, ${listing.town} ${listing.postcode_district}` : "No longer on the marketplace"}
        actions={
          moderate && (
            <>
              {listing && !moderation && <Button variant="destructive" onClick={() => setOpen("take-down")}>Take down</Button>}
              {moderation && <Button onClick={() => setOpen("restore")}>Restore</Button>}
              {reports.length > 0 && !moderation && <Button variant="secondary" onClick={() => setOpen("dismiss")}>Dismiss reports</Button>}
            </>
          )
        }
      />
      {moderation && (
        <Card title="Taken down">
          <KeyValue
            rows={[
              { label: "Reason", value: label(REPORT_REASON_LABELS, moderation.reason) },
              { label: "Since", value: formatDate(moderation.hidden_at) },
              { label: "Note", value: moderation.note },
            ]}
          />
        </Card>
      )}
      {listing && (
        <Card title="The listing as the public sees it">
          {listing.photos[0] && <img src={listing.photos[0].thumb_url} alt="First photo" className="mb-3 h-40 rounded-card object-cover" />}
          <KeyValue
            rows={[
              { label: "Rent", value: formatRent(listing.rent_pence, listing.rent_frequency) },
              { label: "Deposit", value: listing.deposit_pence == null ? "-" : formatMoney(listing.deposit_pence) },
              { label: "Available from", value: formatDate(listing.available_from) },
              { label: "Home", value: `${listing.bedrooms} bed ${label(PROPERTY_TYPE_LABELS, listing.property_type).toLowerCase()}, ${label(FURNISHING_LABELS, listing.furnishing).toLowerCase()}` },
              { label: "Listed by", value: listing.advertiser_label },
              { label: "Code", value: listing.slug },
            ]}
          />
          <p className="mt-3 whitespace-pre-line text-sm text-navy">{listing.description}</p>
        </Card>
      )}
      <Card title={`Open reports (${reports.length})`}>
        {reports.length === 0 ? (
          <p className="text-sm text-body">No open reports.</p>
        ) : (
          <ul className="divide-y divide-line">
            {reports.map((r) => (
              <li key={r.id} className="space-y-1 py-3">
                <div className="flex items-center gap-2">
                  <Badge tone="amber">{label(REPORT_REASON_LABELS, r.reason)}</Badge>
                  <span className="text-xs text-body">{formatDate(r.created_at)}</span>
                </div>
                {r.note && <p className="whitespace-pre-line text-sm text-navy">{r.note}</p>}
                {r.contact_email && <p className="text-xs text-body">{`Reply to ${r.contact_email}`}</p>}
              </li>
            ))}
          </ul>
        )}
      </Card>

      <Dialog
        open={open === "take-down"}
        title="Take down this listing?"
        onClose={close}
        actions={
          <>
            <Button variant="secondary" onClick={close}>Cancel</Button>
            <Button variant="destructive" loading={act.isPending} disabled={!note.trim()} onClick={() => act.mutate("take-down")}>Take down</Button>
          </>
        }
      >
        <p className="mb-3">It leaves search at once, its page shows it is no longer available and new applications stop. The agency or landlord sees the reason.</p>
        <div className="space-y-3">
          <SelectField label="Reason" name="reason" value={reason} onChange={setReason} options={toOptions(REPORT_REASON_LABELS)} error={errors.reason} />
          <TextArea label="Note for the record" name="note" value={note} onChange={setNote} maxLength={1000} error={errors.note} required />
          <FormError error={act.error} fallback="Could not take the listing down. Please try again." />
        </div>
      </Dialog>
      <Dialog
        open={open === "restore"}
        title="Restore this listing?"
        onClose={close}
        actions={
          <>
            <Button variant="secondary" onClick={close}>Cancel</Button>
            <Button loading={act.isPending} disabled={!note.trim()} onClick={() => act.mutate("restore")}>Restore</Button>
          </>
        }
      >
        <p className="mb-3">It returns to search if it is still published.</p>
        <TextArea label="Note for the record" name="restore-note" value={note} onChange={setNote} maxLength={1000} error={errors.note} required />
        <FormError error={act.error} fallback="Could not restore the listing. Please try again." />
      </Dialog>
      <Dialog
        open={open === "dismiss"}
        title="Dismiss these reports?"
        onClose={close}
        actions={
          <>
            <Button variant="secondary" onClick={close}>Cancel</Button>
            <Button loading={act.isPending} onClick={() => act.mutate("dismiss")}>Dismiss reports</Button>
          </>
        }
      >
        The listing stays as it is. The reports leave the queue.
        <FormError error={act.error} fallback="Could not dismiss the reports. Please try again." />
      </Dialog>
    </div>
  );
}
```

`frontend/src/pages/operator/ReportsQueue.tsx` (new file):
```tsx
import { useState } from "react";
import { formatDate } from "@/lib/format";
import { REPORT_REASON_LABELS, label } from "@/lib/labels";
import { Badge, Button, Card, EmptyState, LinkRow, LoadError, PageHeader, Spinner } from "@/ui";
import { useReportGroups, type ReportGroup } from "./queries";

function reasons(group: ReportGroup): string {
  return Object.entries(group.reasons)
    .map(([reason, count]) => `${label(REPORT_REASON_LABELS, reason)} (${count})`)
    .join(", ");
}

function state(group: ReportGroup) {
  if (!group.on_marketplace) return <Badge tone="gray">No longer on the marketplace</Badge>;
  if (group.hidden) return <Badge tone="red">Taken down</Badge>;
  return <Badge tone="amber">Live</Badge>;
}

/** Open reports grouped by listing, newest report first (spec 7.3). */
export function ReportsQueue() {
  const [page, setPage] = useState(1);
  const groups = useReportGroups(page);
  if (groups.isPending) return <Spinner />;
  if (groups.isError) return <LoadError error={groups.error} thing="reports" onRetry={() => void groups.refetch()} />;
  const { items, total_pages } = groups.data;
  return (
    <div className="space-y-4">
      <PageHeader title="Reports" subtitle="Open reports about marketplace listings" />
      {items.length === 0 ? (
        <EmptyState title="No open reports" text="Reports people send about listings appear here." />
      ) : (
        <Card>
          <ul className="divide-y divide-line">
            {items.map((g) => (
              <li key={g.slug}>
                <LinkRow
                  to={`/operator/listings/${g.slug}`}
                  icon="alert"
                  title={g.headline ?? g.slug}
                  lines={[`${g.open_reports} open ${g.open_reports === 1 ? "report" : "reports"}: ${reasons(g)}`, `Latest ${formatDate(g.latest_report_at)}${g.town ? ` · ${g.town}` : ""}`]}
                  badge={state(g)}
                />
              </li>
            ))}
          </ul>
        </Card>
      )}
      {total_pages > 1 && (
        <div className="flex items-center gap-3">
          <Button variant="secondary" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>Previous</Button>
          <span className="text-sm text-body">{`Page ${page} of ${total_pages}`}</span>
          <Button variant="secondary" disabled={page >= total_pages} onClick={() => setPage((p) => p + 1)}>Next</Button>
        </div>
      )}
    </div>
  );
}
```

`frontend/src/pages/operator/queries.ts` (new file):
```ts
import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { unwrap } from "@/api/errors";

export type OperatorListingDetail = components["schemas"]["OperatorListingDetailOut"];
export type ReportGroup = components["schemas"]["ReportGroupOut"];
export const OPERATOR_KEY = "operator";

export function useReportGroups(page: number) {
  return useQuery({
    queryKey: [OPERATOR_KEY, "reports", page],
    queryFn: async () => unwrap(await api.GET("/api/v1/operator/reports", { params: { query: { page } } })),
  });
}

export function useOperatorListing(slug: string) {
  return useQuery({
    queryKey: [OPERATOR_KEY, "listing", slug],
    queryFn: async () => unwrap(await api.GET("/api/v1/operator/listings/{slug}", { params: { path: { slug } } })),
  });
}

export function useListingLookup(q: string) {
  return useQuery({
    queryKey: [OPERATOR_KEY, "lookup", q],
    enabled: q.length >= 2,
    queryFn: async () => unwrap(await api.GET("/api/v1/operator/listings", { params: { query: { q } } })),
  });
}
```

`frontend/src/routes.tsx` (change):
```diff
diff --git a/frontend/src/routes.tsx b/frontend/src/routes.tsx
index 2bcc886..9afdfce 100644
--- a/frontend/src/routes.tsx
+++ b/frontend/src/routes.tsx
@@ -9,6 +9,10 @@ import { COMING_SOON_ROUTES, homePath, roleGroup } from "@/layout/nav";
 import { ComingSoon } from "@/pages/ComingSoon";
 import { Home } from "@/pages/Home";
 import { MyApplications } from "@/pages/MyApplications";
+import { ListingLookup } from "@/pages/operator/ListingLookup";
+import { OperatorLayout } from "@/pages/operator/OperatorLayout";
+import { OperatorListing } from "@/pages/operator/OperatorListing";
+import { ReportsQueue } from "@/pages/operator/ReportsQueue";
 import { NotFound } from "@/pages/NotFound";
 import { Profile } from "@/pages/Profile";
 import { ListingEditor } from "@/pages/listings/ListingEditor";
@@ -52,8 +56,20 @@ export function AppRoutes() {
   );
 }
 
+/** The platform operator's area; OperatorLayout answers "not found" to everyone else. */
+function operatorRoutes() {
+  return (
+    <Route path="/operator" element={<OperatorLayout />}>
+      <Route index element={<Navigate to="/operator/reports" replace />} />
+      <Route path="reports" element={<ReportsQueue />} />
+      <Route path="listings" element={<ListingLookup />} />
+      <Route path="listings/:slug" element={<OperatorListing />} />
+    </Route>
+  );
+}
+
 function MainRoutes() {
-  const { me, role } = useAuth();
+  const { me, role, isOperator } = useAuth();
   if (!me) {
     return (
       <Routes>
@@ -62,16 +78,19 @@ function MainRoutes() {
     );
   }
   if (!me.active_membership_id) {
+    // An operator without a membership lands in the operator area (spec 7.2).
     return (
       <Routes>
         <Route path="/start-workspace" element={<StartWorkspace />} />
-        <Route path="*" element={<AccessChanged />} />
+        {operatorRoutes()}
+        <Route path="*" element={isOperator ? <Navigate to="/operator/reports" replace /> : <AccessChanged />} />
       </Routes>
     );
   }
   return (
     <Routes>
       <Route path="/" element={<Navigate to={homePath(roleGroup(role))} replace />} />
+      {operatorRoutes()}
       <Route element={<AppLayout />}>
         <Route path="/home" element={<Home />} />
         <Route path="/profile" element={<Profile />} />
```

- [ ] **Step 4: Run the tests and the gate**

Run (from `frontend/`): `export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH" && npm run lint && npm run typecheck && npm test && npm run build`
Expected: PASS (303 tests); the build writes `dist/` (ignored by git).

- [ ] **Step 5: Commit**

```bash
git add frontend/src/auth/AuthProvider.tsx frontend/src/layout/nav.ts frontend/src/pages/Profile.tsx frontend/src/pages/operator/ListingLookup.tsx frontend/src/pages/operator/OperatorLayout.tsx frontend/src/pages/operator/OperatorListing.tsx frontend/src/pages/operator/ReportsQueue.tsx frontend/src/pages/operator/operator.test.tsx frontend/src/pages/operator/queries.ts frontend/src/routes.tsx
git commit -m "feat(frontend): platform operator area with reports, take down, restore, dismiss and lookup" \
  --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```

---

### Task I-1: Infrastructure for the site, private DNS and the report salt

**Depends on:** part 03 (the site and its Dockerfile).

**Files:**
- Modify: `infra/app.py`, `infra/pp_infra/app_service.py`, `infra/pp_infra/cicd.py`, `infra/pp_infra/config.py`, `infra/pp_infra/registry.py`, `infra/pp_infra/web.py`, `infra/tests/test_app_service.py`, `infra/tests/test_cicd.py`, `infra/tests/test_monitoring.py`, `infra/tests/test_web.py`

**Interfaces:**
- Consumes: `EnvConfig`, `DataStack`, `AuthStack`, `ORIGIN_HEADER`; the site's port 3000 and `/robots.txt`.
- Produces:
  - `EnvConfig.site_image_tag_param` (`/pp/<env>/site-image-tag`); `RegistryStack.site_repo` (`pp-<env>-public-site`).
  - `AppStack(..., repo, site_repo, ...)`; `app_service.SITE_PATHS`, `SITE_PORT`; `AppStack.site_service`, `AppStack.site_target_group`; output `SiteServiceName`; secret `pp-<env>/report-ip-salt`; namespace `pp-<env>.internal`; the API registered as `api`.
  - `WebStack` behaviours for `SITE_PATHS` with cache policy and origin request policy `pp-<env>-site`.
  - CI role: push to both repositories, put both tag parameters.

What this task proves: the site repository and tag parameter exist; the site task has no secrets, no task-role policy, port 3000 and the three settings pointing at the API's private name; the site's security group reaches the API on 8000 only and is reached by the load balancer on 3000 only (never the database or Redis); the API registers in private DNS; site paths are routed before the API rule within the load balancer's condition limits; the API and migration tasks get the report salt; CloudFront sends the four paths to the load balancer origin with a 60-second cache keyed on the query string only, allows POST only on `/property/*`, forwards no cookies or viewer headers, and leaves every other path unchanged; the CI role may push the site image and record its tag; the whole app still synthesises with no warnings.

- [ ] **Step 1: Write the failing tests**

`infra/tests/test_app_service.py` (change):
```diff
diff --git a/infra/tests/test_app_service.py b/infra/tests/test_app_service.py
index 62ff0cb..3441912 100644
--- a/infra/tests/test_app_service.py
+++ b/infra/tests/test_app_service.py
@@ -26,7 +26,17 @@ def build(cfg: EnvConfig, context: dict[str, object] | None = None) -> tuple[Tem
         env=env,
     )
     reg = RegistryStack(app, "Reg", cfg=cfg, env=env)
-    stack = AppStack(app, "App", cfg=cfg, vpc=net.vpc, data=data, auth=auth, repo=reg.repo, env=env)
+    stack = AppStack(
+        app,
+        "App",
+        cfg=cfg,
+        vpc=net.vpc,
+        data=data,
+        auth=auth,
+        repo=reg.repo,
+        site_repo=reg.site_repo,
+        env=env,
+    )
     return Template.from_stack(stack), Template.from_stack(reg)
 
 
@@ -70,7 +80,7 @@ def test_service_and_task(cfg: EnvConfig) -> None:
                         "Name": "api",
                         "PortMappings": [Match.object_like({"ContainerPort": 8000})],
                         "Environment": Match.array_with([{"Name": "PP_ENV", "Value": "dev"}]),
-                        "Secrets": [Match.object_like({"Name": "PP_DATABASE_SECRET"})],
+                        "Secrets": Match.array_with([Match.object_like({"Name": "PP_DATABASE_SECRET"})]),
                     }
                 )
             ],
@@ -412,3 +422,92 @@ def test_jobs_security_group_reaches_database_only(cfg: EnvConfig) -> None:
         if jobs_id in json.dumps(r["Properties"].get("SourceSecurityGroupId", ""))
     ]
     assert [r["FromPort"] for r in from_jobs] == [5432]
+
+
+# ---- Public marketplace site (sub-project 5a) ----
+
+
+def _task(t: Template, family: str) -> dict:
+    (td,) = t.find_resources("AWS::ECS::TaskDefinition", {"Properties": {"Family": family}}).values()
+    return td["Properties"]
+
+
+def test_site_repository_and_image_tag(cfg: EnvConfig) -> None:
+    t, reg = build(cfg)
+    reg.has_resource_properties(
+        "AWS::ECR::Repository",
+        {"RepositoryName": "pp-dev-public-site", "ImageTagMutability": "IMMUTABLE"},
+    )
+    params = t.to_json()["Parameters"]
+    assert any(p.get("Default") == "/pp/dev/site-image-tag" for p in params.values())
+
+
+def test_site_task_has_no_secrets_and_calls_the_api_inside_the_vpc(cfg: EnvConfig) -> None:
+    t, _ = build(cfg)
+    td = _task(t, "pp-dev-public-site")
+    (container,) = td["ContainerDefinitions"]
+    assert "Secrets" not in container
+    assert container["PortMappings"] == [{"ContainerPort": 3000, "Protocol": "tcp"}]
+    env = {e["Name"]: e["Value"] for e in container["Environment"]}
+    assert env == {
+        "MARKETPLACE_API_URL": "http://api.pp-dev.internal:8000",
+        "SITE_URL": "https://dev.example.com",
+        "APP_URL": "https://dev.example.com",
+    }
+    # The site's task role has no policy at all: no S3, Cognito, Secrets Manager or database.
+    role_ref = td["TaskRoleArn"]["Fn::GetAtt"][0]
+    attached = [
+        p
+        for p in t.find_resources("AWS::IAM::Policy").values()
+        if any(r["Ref"] == role_ref for r in p["Properties"]["Roles"])
+    ]
+    assert attached == []
+
+
+def test_site_reaches_the_api_only_never_the_database_or_redis(cfg: EnvConfig) -> None:
+    t, _ = build(cfg)
+    (site_sg,) = t.find_resources(
+        "AWS::EC2::SecurityGroup", {"Properties": {"GroupDescription": "Public site tasks - API only"}}
+    ).keys()
+    ingress = [r["Properties"] for r in t.find_resources("AWS::EC2::SecurityGroupIngress").values()]
+    from_site = [
+        r for r in ingress if r.get("SourceSecurityGroupId", {}).get("Fn::GetAtt", [None])[0] == site_sg
+    ]
+    assert [(r["FromPort"], r["ToPort"]) for r in from_site] == [(8000, 8000)]
+    to_site = [r for r in ingress if r.get("GroupId", {}).get("Fn::GetAtt", [None])[0] == site_sg]
+    assert [(r["FromPort"], r["ToPort"]) for r in to_site] == [(3000, 3000)]
+
+
+def test_api_registers_in_private_dns_for_the_site(cfg: EnvConfig) -> None:
+    t, _ = build(cfg)
+    t.has_resource_properties("AWS::ServiceDiscovery::PrivateDnsNamespace", {"Name": "pp-dev.internal"})
+    t.has_resource_properties(
+        "AWS::ServiceDiscovery::Service",
+        {"Name": "api", "DnsConfig": Match.object_like({"DnsRecords": [{"TTL": 10, "Type": "A"}]})},
+    )
+
+
+def test_site_paths_go_to_the_site_before_the_api_rule(cfg: EnvConfig) -> None:
+    t, _ = build(cfg)
+    rules = [r["Properties"] for r in t.find_resources("AWS::ElasticLoadBalancingV2::ListenerRule").values()]
+    by_priority = {r["Priority"]: r for r in rules}
+    assert sorted(by_priority) == [5, 6, 10]
+    paths = []
+    for priority in (5, 6):
+        conditions = by_priority[priority]["Conditions"]
+        assert {c["Field"] for c in conditions} == {"http-header", "path-pattern"}
+        values = [c for c in conditions if c["Field"] == "path-pattern"][0]["PathPatternConfig"]["Values"]
+        assert len(values) + 1 <= 5  # the load balancer's limit on condition values per rule
+        paths += values
+    assert paths == ["/to-rent*", "/property/*", "/sitemap.xml", "/robots.txt"]
+    t.has_resource_properties(
+        "AWS::ElasticLoadBalancingV2::TargetGroup", {"Port": 3000, "HealthCheckPath": "/robots.txt"}
+    )
+
+
+def test_api_and_migrate_get_the_report_salt_secret(cfg: EnvConfig) -> None:
+    t, _ = build(cfg)
+    t.has_resource_properties("AWS::SecretsManager::Secret", {"Name": "pp-dev/report-ip-salt"})
+    for family in ("pp-dev-api", "pp-dev-migrate"):
+        (container,) = _task(t, family)["ContainerDefinitions"]
+        assert "PP_REPORT_IP_SALT" in {s["Name"] for s in container["Secrets"]}
```

`infra/tests/test_cicd.py` (change):
```diff
diff --git a/infra/tests/test_cicd.py b/infra/tests/test_cicd.py
index 111b6ac..8069cea 100644
--- a/infra/tests/test_cicd.py
+++ b/infra/tests/test_cicd.py
@@ -141,3 +141,23 @@ def test_deploy_role_has_no_media_or_scheduler_access(cfg: EnvConfig) -> None:
         assert "ppdata" not in rendered.lower(), st
         actions = [st["Action"]] if isinstance(st["Action"], str) else st["Action"]
         assert not any(a.startswith("scheduler:") for a in actions), st
+
+
+def test_can_push_the_public_site_image_and_record_its_tag(cfg: EnvConfig) -> None:
+    t = build(cfg)
+    statements = [
+        s
+        for p in t.find_resources("AWS::IAM::Policy").values()
+        for s in p["Properties"]["PolicyDocument"]["Statement"]
+    ]
+    push = [s for s in statements if "ecr:PutImage" in s["Action"]]
+    assert len(push) == 1
+    assert push[0]["Resource"] == [
+        "arn:aws:ecr:eu-west-2:111122223333:repository/pp-dev-api",
+        "arn:aws:ecr:eu-west-2:111122223333:repository/pp-dev-public-site",
+    ]
+    tags = [s for s in statements if s["Action"] == ["ssm:GetParameter", "ssm:PutParameter"]]
+    assert tags[0]["Resource"] == [
+        "arn:aws:ssm:eu-west-2:111122223333:parameter/pp/dev/image-tag",
+        "arn:aws:ssm:eu-west-2:111122223333:parameter/pp/dev/site-image-tag",
+    ]
```

`infra/tests/test_monitoring.py` (change):
```diff
diff --git a/infra/tests/test_monitoring.py b/infra/tests/test_monitoring.py
index 2103f83..a026110 100644
--- a/infra/tests/test_monitoring.py
+++ b/infra/tests/test_monitoring.py
@@ -26,7 +26,17 @@ def build(cfg: EnvConfig) -> Template:
         env=env,
     )
     reg = RegistryStack(app, "Reg", cfg=cfg, env=env)
-    a = AppStack(app, "App", cfg=cfg, vpc=net.vpc, data=data, auth=auth, repo=reg.repo, env=env)
+    a = AppStack(
+        app,
+        "App",
+        cfg=cfg,
+        vpc=net.vpc,
+        data=data,
+        auth=auth,
+        repo=reg.repo,
+        site_repo=reg.site_repo,
+        env=env,
+    )
     mon = MonitoringStack(
         app,
         "Mon",
```

`infra/tests/test_web.py` (change):
```diff
diff --git a/infra/tests/test_web.py b/infra/tests/test_web.py
index 9d72ccc..4804f91 100644
--- a/infra/tests/test_web.py
+++ b/infra/tests/test_web.py
@@ -242,3 +242,47 @@ def test_csp_allows_media_bucket_for_uploads_and_previews_only(cfg: EnvConfig) -
     assert directives["default-src"] == "'self'"
     assert directives["frame-ancestors"] == "'none'"
     assert directives["form-action"] == "'self' https://*.amazoncognito.com"
+
+
+def test_public_site_paths_are_cached_for_sixty_seconds(cfg: EnvConfig) -> None:
+    web, _ = build(cfg)
+    (policy,) = [
+        p["Properties"]["CachePolicyConfig"]
+        for p in web.find_resources("AWS::CloudFront::CachePolicy").values()
+        if p["Properties"]["CachePolicyConfig"]["Name"] == "pp-dev-site"
+    ]
+    assert (policy["DefaultTTL"], policy["MinTTL"], policy["MaxTTL"]) == (60, 0, 60)
+    key = policy["ParametersInCacheKeyAndForwardedToOrigin"]
+    assert key["QueryStringsConfig"] == {"QueryStringBehavior": "all"}
+    assert key["CookiesConfig"] == {"CookieBehavior": "none"}
+    assert key["HeadersConfig"] == {"HeaderBehavior": "none"}
+    for path in ("/to-rent*", "/property/*", "/sitemap.xml", "/robots.txt"):
+        behaviour = _behaviour(web, path)
+        assert behaviour["TargetOriginId"] == _behaviour(web, "/api/*")["TargetOriginId"]
+        assert behaviour["ViewerProtocolPolicy"] == "redirect-to-https"
+        assert (
+            "POST" in behaviour["AllowedMethods"]
+            if path == "/property/*"
+            else "POST" not in behaviour["AllowedMethods"]
+        )
+    # Every other path is unchanged: the app from S3, /api/* to the API, /media/* from the bucket.
+    paths = [b["PathPattern"] for b in _distribution_config(web)["CacheBehaviors"]]
+    assert sorted(paths) == sorted(
+        ["/to-rent*", "/property/*", "/sitemap.xml", "/robots.txt", "/api/*", "/media/*"]
+    )
+
+
+def test_public_site_gets_no_cookies_or_viewer_headers(cfg: EnvConfig) -> None:
+    web, _ = build(cfg)
+    web.has_resource_properties(
+        "AWS::CloudFront::OriginRequestPolicy",
+        {
+            "OriginRequestPolicyConfig": {
+                "Name": "pp-dev-site",
+                "Comment": Match.any_value(),
+                "CookiesConfig": {"CookieBehavior": "none"},
+                "HeadersConfig": {"HeaderBehavior": "none"},
+                "QueryStringsConfig": {"QueryStringBehavior": "all"},
+            }
+        },
+    )
```

- [ ] **Step 2: Run the tests to verify they fail**

Run (from `infra/`): `uv run pytest -q tests/test_app_service.py tests/test_web.py tests/test_cicd.py`
Expected: FAIL: `RegistryStack` has no `site_repo`, `AppStack` takes no `site_repo`, and the site resources and behaviours are missing.

- [ ] **Step 3: Add the site service, private DNS, the salt, the behaviours, the repository and the CI permissions**

`infra/app.py` (change):
```diff
diff --git a/infra/app.py b/infra/app.py
index eb26422..d482054 100644
--- a/infra/app.py
+++ b/infra/app.py
@@ -29,7 +29,15 @@ auth = AuthStack(
 data = DataStack(app, f"PpData-{cfg.env}", cfg=cfg, vpc=network.vpc, env=env)
 registry = RegistryStack(app, f"PpRegistry-{cfg.env}", cfg=cfg, env=env)
 app_stack = AppStack(
-    app, f"PpApp-{cfg.env}", cfg=cfg, vpc=network.vpc, data=data, auth=auth, repo=registry.repo, env=env
+    app,
+    f"PpApp-{cfg.env}",
+    cfg=cfg,
+    vpc=network.vpc,
+    data=data,
+    auth=auth,
+    repo=registry.repo,
+    site_repo=registry.site_repo,
+    env=env,
 )
 us_east = cdk.Environment(account=cfg.account, region="us-east-1")
 edge = EdgeCertStack(app, f"PpEdgeCert-{cfg.env}", cfg=cfg, env=us_east, cross_region_references=True)
```

`infra/pp_infra/app_service.py` (change):
```diff
diff --git a/infra/pp_infra/app_service.py b/infra/pp_infra/app_service.py
index e770742..b1aa26c 100644
--- a/infra/pp_infra/app_service.py
+++ b/infra/pp_infra/app_service.py
@@ -13,6 +13,7 @@ from aws_cdk import aws_route53 as route53
 from aws_cdk import aws_route53_targets as targets
 from aws_cdk import aws_scheduler as scheduler
 from aws_cdk import aws_secretsmanager as secretsmanager
+from aws_cdk import aws_servicediscovery as servicediscovery
 from aws_cdk import aws_ssm as ssm
 from aws_cdk import custom_resources as cr
 from constructs import Construct
@@ -26,6 +27,10 @@ APPLICATION_RETENTION_DAYS = 180
 PURGE_COMMAND = ["python", "-m", "app.cli", "purge-applications"]
 # ECS task group of the scheduled purge task; PpMonitoring matches stopped tasks on it.
 PURGE_TASK_GROUP = "purge-applications"
+# Paths CloudFront and the load balancer send to the public marketplace site (spec 5a, section 9).
+# Two listener rules: a rule allows at most five condition values in total.
+SITE_PATHS = (("/to-rent*", "/property/*"), ("/sitemap.xml", "/robots.txt"))
+SITE_PORT = 3000
 
 
 class AppStack(cdk.Stack):
@@ -39,6 +44,7 @@ class AppStack(cdk.Stack):
         data: DataStack,
         auth: AuthStack,
         repo: ecr.IRepository,
+        site_repo: ecr.IRepository,
         **kwargs: Any,
     ) -> None:
         super().__init__(scope, construct_id, **kwargs)
@@ -66,8 +72,23 @@ class AppStack(cdk.Stack):
             ),
         )
 
+        # Key for the salted hash of reporters' IP addresses (public "Report this listing").
+        report_salt = secretsmanager.Secret(
+            self,
+            "ReportIpSalt",
+            secret_name=f"{cfg.prefix}/report-ip-salt",
+            description="Key for hashing the IP address of people who report a listing",
+            generate_secret_string=secretsmanager.SecretStringGenerator(
+                exclude_punctuation=True, password_length=48
+            ),
+        )
+
         # --- Containers -------------------------------------------------------------------------
         self.cluster = ecs.Cluster(self, "Cluster", cluster_name=cfg.prefix, vpc=vpc)
+        # Private DNS so the public site reaches the API inside the VPC (api.<prefix>.internal).
+        namespace = self.cluster.add_default_cloud_map_namespace(
+            name=f"{cfg.prefix}.internal", vpc=vpc, use_for_service_connect=False
+        )
         log_group = logs.LogGroup(
             self,
             "ApiLogs",
@@ -111,7 +132,10 @@ class AppStack(cdk.Stack):
                 "PP_MEDIA_PUBLIC_BASE_URL": f"https://{cfg.web_host}/media",
                 "PP_APPLICATION_RETENTION_DAYS": str(APPLICATION_RETENTION_DAYS),
             },
-            secrets={"PP_DATABASE_SECRET": ecs.Secret.from_secrets_manager(data.db_app_secret)},
+            secrets={
+                "PP_DATABASE_SECRET": ecs.Secret.from_secrets_manager(data.db_app_secret),
+                "PP_REPORT_IP_SALT": ecs.Secret.from_secrets_manager(report_salt),
+            },
             logging=ecs.LogDrivers.aws_logs(stream_prefix="api", log_group=log_group),
             # The slim image has no curl; liveness only (readiness needs the DB login, see desired count).
             health_check=ecs.HealthCheck(
@@ -146,6 +170,8 @@ class AppStack(cdk.Stack):
             secrets={
                 "PP_MIGRATOR_DATABASE_SECRET": ecs.Secret.from_secrets_manager(data.db_migrator_secret),
                 "PP_APP_USER_PASSWORD": ecs.Secret.from_secrets_manager(data.db_app_secret, "password"),
+                # The settings refuse to load outside local without it (CLI commands included).
+                "PP_REPORT_IP_SALT": ecs.Secret.from_secrets_manager(report_salt),
             },
             logging=ecs.LogDrivers.aws_logs(stream_prefix="migrate", log_group=log_group),
         )
@@ -225,6 +251,70 @@ class AppStack(cdk.Stack):
             min_healthy_percent=100,
             max_healthy_percent=200,
             health_check_grace_period=cdk.Duration.seconds(60),
+            cloud_map_options=ecs.CloudMapOptions(
+                name="api",
+                cloud_map_namespace=namespace,
+                dns_record_type=servicediscovery.DnsRecordType.A,
+                dns_ttl=cdk.Duration.seconds(10),
+            ),
+        )
+
+        # --- Public marketplace site --------------------------------------------------------------
+        # No database, no Redis, no secrets and no AWS permissions: it calls the API only.
+        site_logs = logs.LogGroup(
+            self,
+            "SiteLogs",
+            log_group_name=f"/{cfg.prefix}/site",
+            retention=logs.RetentionDays.ONE_MONTH,
+            removal_policy=cdk.RemovalPolicy.DESTROY,
+        )
+        site_tag = ssm.StringParameter.value_for_string_parameter(self, cfg.site_image_tag_param)
+        site_task = ecs.FargateTaskDefinition(
+            self,
+            "SiteTask",
+            family=f"{cfg.prefix}-public-site",
+            cpu=256,
+            memory_limit_mib=512,
+            runtime_platform=platform,
+        )
+        site_task.add_container(
+            "site",
+            container_name="site",
+            image=ecs.ContainerImage.from_ecr_repository(site_repo, tag=site_tag),
+            port_mappings=[ecs.PortMapping(container_port=SITE_PORT)],
+            environment={
+                "MARKETPLACE_API_URL": f"http://api.{cfg.prefix}.internal:8000",
+                "SITE_URL": f"https://{cfg.web_host}",
+                "APP_URL": f"https://{cfg.web_host}",
+            },
+            logging=ecs.LogDrivers.aws_logs(stream_prefix="site", log_group=site_logs),
+            health_check=ecs.HealthCheck(
+                command=[
+                    "CMD-SHELL",
+                    f"wget -q -O /dev/null http://127.0.0.1:{SITE_PORT}/robots.txt || exit 1",
+                ],
+                interval=cdk.Duration.seconds(30),
+                timeout=cdk.Duration.seconds(5),
+                retries=3,
+                start_period=cdk.Duration.seconds(30),
+            ),
+        )
+        site_sg = ec2.SecurityGroup(self, "SiteSg", vpc=vpc, description="Public site tasks - API only")
+        service_sg.add_ingress_rule(site_sg, ec2.Port.tcp(8000), "API from the public site")
+        self.site_service = ecs.FargateService(
+            self,
+            "SiteService",
+            service_name=f"{cfg.prefix}-public-site",
+            cluster=self.cluster,
+            task_definition=site_task,
+            desired_count=desired_count,
+            vpc_subnets=private,
+            security_groups=[site_sg],
+            assign_public_ip=False,
+            circuit_breaker=ecs.DeploymentCircuitBreaker(enable=True, rollback=True),
+            min_healthy_percent=100,
+            max_healthy_percent=200,
+            health_check_grace_period=cdk.Duration.seconds(60),
         )
 
         # --- Load balancer (CloudFront only) -------------------------------------------------------
@@ -258,6 +348,7 @@ class AppStack(cdk.Stack):
             allow_all_outbound=False,
         )
         alb_sg.add_egress_rule(service_sg, ec2.Port.tcp(8000), "API tasks only")
+        alb_sg.add_egress_rule(site_sg, ec2.Port.tcp(SITE_PORT), "Public site tasks only")
         ec2.CfnSecurityGroupIngress(
             self,
             "AlbFromCloudFront",
@@ -269,6 +360,7 @@ class AppStack(cdk.Stack):
             description="HTTPS from CloudFront",
         )
         service_sg.add_ingress_rule(alb_sg, ec2.Port.tcp(8000), "API from ALB")
+        site_sg.add_ingress_rule(alb_sg, ec2.Port.tcp(SITE_PORT), "Public site from ALB")
 
         self.alb = elbv2.ApplicationLoadBalancer(
             self,
@@ -309,6 +401,30 @@ class AppStack(cdk.Stack):
                 path="/api/health/ready", healthy_threshold_count=2, interval=cdk.Duration.seconds(15)
             ),
         )
+        self.site_target_group = elbv2.ApplicationTargetGroup(
+            self,
+            "SiteTargets",
+            vpc=vpc,
+            port=SITE_PORT,
+            protocol=elbv2.ApplicationProtocol.HTTP,
+            target_type=elbv2.TargetType.IP,
+            targets=[self.site_service],
+            deregistration_delay=cdk.Duration.seconds(30),
+            health_check=elbv2.HealthCheck(
+                path="/robots.txt", healthy_threshold_count=2, interval=cdk.Duration.seconds(15)
+            ),
+        )
+        origin_header = elbv2.ListenerCondition.http_header(
+            ORIGIN_HEADER, [self.origin_secret.secret_value.unsafe_unwrap()]
+        )
+        # Before the API rule (priority 10), which matches every path from CloudFront.
+        for n, paths in enumerate(SITE_PATHS):
+            listener.add_action(
+                f"SiteFromCloudFront{n + 1}",
+                priority=5 + n,
+                conditions=[origin_header, elbv2.ListenerCondition.path_patterns(list(paths))],
+                action=elbv2.ListenerAction.forward([self.site_target_group]),
+            )
         listener.add_action(
             "FromCloudFront",
             priority=10,
@@ -398,6 +514,7 @@ class AppStack(cdk.Stack):
 
         cdk.CfnOutput(self, "ClusterName", value=self.cluster.cluster_name)
         cdk.CfnOutput(self, "ServiceName", value=self.service.service_name)
+        cdk.CfnOutput(self, "SiteServiceName", value=self.site_service.service_name)
         cdk.CfnOutput(self, "MigrateTaskFamily", value=f"{cfg.prefix}-migrate")
         cdk.CfnOutput(self, "MigrateSecurityGroupId", value=migrate_sg.security_group_id)
 
```

`infra/pp_infra/cicd.py` (change):
```diff
diff --git a/infra/pp_infra/cicd.py b/infra/pp_infra/cicd.py
index 356e023..2c35e70 100644
--- a/infra/pp_infra/cicd.py
+++ b/infra/pp_infra/cicd.py
@@ -49,11 +49,17 @@ class CicdStack(cdk.Stack):
                 "ecr:BatchGetImage",
                 "ecr:DescribeImages",
             ],
-            [f"arn:aws:ecr:{region}:{acct}:repository/{p}-api"],
+            [
+                f"arn:aws:ecr:{region}:{acct}:repository/{p}-api",
+                f"arn:aws:ecr:{region}:{acct}:repository/{p}-public-site",
+            ],
         )
         allow(
             ["ssm:GetParameter", "ssm:PutParameter"],
-            [f"arn:aws:ssm:{region}:{acct}:parameter{cfg.image_tag_param}"],
+            [
+                f"arn:aws:ssm:{region}:{acct}:parameter{cfg.image_tag_param}",
+                f"arn:aws:ssm:{region}:{acct}:parameter{cfg.site_image_tag_param}",
+            ],
         )
         allow(
             [
```

`infra/pp_infra/config.py` (change):
```diff
diff --git a/infra/pp_infra/config.py b/infra/pp_infra/config.py
index 4407587..66c32e5 100644
--- a/infra/pp_infra/config.py
+++ b/infra/pp_infra/config.py
@@ -41,6 +41,10 @@ class EnvConfig:
     def image_tag_param(self) -> str:
         return f"/pp/{self.env}/image-tag"
 
+    @property
+    def site_image_tag_param(self) -> str:
+        return f"/pp/{self.env}/site-image-tag"
+
     @property
     def cognito_domain_prefix(self) -> str:
         return f"pp-{self.env}-{self.account}"
```

`infra/pp_infra/registry.py` (change):
```diff
diff --git a/infra/pp_infra/registry.py b/infra/pp_infra/registry.py
index fdc73cb..ce94e5d 100644
--- a/infra/pp_infra/registry.py
+++ b/infra/pp_infra/registry.py
@@ -20,3 +20,14 @@ class RegistryStack(cdk.Stack):
             removal_policy=cdk.RemovalPolicy.DESTROY,
             empty_on_delete=True,
         )
+        # The public marketplace site (Next.js), sub-project 5a.
+        self.site_repo = ecr.Repository(
+            self,
+            "PublicSite",
+            repository_name=f"{cfg.prefix}-public-site",
+            image_tag_mutability=ecr.TagMutability.IMMUTABLE,
+            image_scan_on_push=True,
+            lifecycle_rules=[ecr.LifecycleRule(max_image_count=30)],
+            removal_policy=cdk.RemovalPolicy.DESTROY,
+            empty_on_delete=True,
+        )
```

`infra/pp_infra/web.py` (change):
```diff
diff --git a/infra/pp_infra/web.py b/infra/pp_infra/web.py
index dd2c768..86ba144 100644
--- a/infra/pp_infra/web.py
+++ b/infra/pp_infra/web.py
@@ -10,7 +10,7 @@ from aws_cdk import aws_s3 as s3
 from aws_cdk import aws_secretsmanager as secretsmanager
 from constructs import Construct
 
-from pp_infra.app_service import ORIGIN_HEADER
+from pp_infra.app_service import ORIGIN_HEADER, SITE_PATHS
 from pp_infra.config import EnvConfig
 
 MEDIA_BEHAVIOUR = "/media/*"
@@ -150,11 +150,53 @@ class WebStack(cdk.Stack):
             header_behavior=cloudfront.CacheHeaderBehavior.none(),
             query_string_behavior=cloudfront.CacheQueryStringBehavior.none(),
         )
+        # Public marketplace pages (spec 5a, section 9): cached for 60 seconds, keyed on the query
+        # string (search filters) only; no cookies or viewer headers reach the site. CloudFront
+        # adds X-Forwarded-For itself, so the API still sees the visitor's address.
+        site_cache = cloudfront.CachePolicy(
+            self,
+            "SiteCache",
+            cache_policy_name=f"{cfg.prefix}-site",
+            comment="Public marketplace pages",
+            default_ttl=cdk.Duration.seconds(60),
+            min_ttl=cdk.Duration.seconds(0),
+            max_ttl=cdk.Duration.seconds(60),
+            cookie_behavior=cloudfront.CacheCookieBehavior.none(),
+            header_behavior=cloudfront.CacheHeaderBehavior.none(),
+            query_string_behavior=cloudfront.CacheQueryStringBehavior.all(),
+            enable_accept_encoding_gzip=True,
+            enable_accept_encoding_brotli=True,
+        )
+        site_request = cloudfront.OriginRequestPolicy(
+            self,
+            "SiteRequest",
+            origin_request_policy_name=f"{cfg.prefix}-site",
+            comment="Public marketplace pages: query string only",
+            cookie_behavior=cloudfront.OriginRequestCookieBehavior.none(),
+            header_behavior=cloudfront.OriginRequestHeaderBehavior.none(),
+            query_string_behavior=cloudfront.OriginRequestQueryStringBehavior.all(),
+        )
         api_origin = origins.HttpOrigin(
             cfg.origin_host,
             protocol_policy=cloudfront.OriginProtocolPolicy.HTTPS_ONLY,
             custom_headers={ORIGIN_HEADER: origin_secret.secret_value.unsafe_unwrap()},
         )
+        site_behaviours = {
+            path: cloudfront.BehaviorOptions(
+                origin=api_origin,
+                viewer_protocol_policy=cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
+                # The report form posts to /property/{slug}/report.
+                allowed_methods=cloudfront.AllowedMethods.ALLOW_ALL
+                if path == "/property/*"
+                else cloudfront.AllowedMethods.ALLOW_GET_HEAD,
+                cache_policy=site_cache,
+                origin_request_policy=site_request,
+                response_headers_policy=headers,
+                compress=True,
+            )
+            for paths in SITE_PATHS
+            for path in paths
+        }
         self.distribution = cloudfront.Distribution(
             self,
             "Cdn",
@@ -177,6 +219,7 @@ class WebStack(cdk.Stack):
                 ],
             ),
             additional_behaviors={
+                **site_behaviours,
                 # CloudFront -> ALB -> ECS: X-Forwarded-For ends with client, CloudFront (2 trusted hops).
                 "/api/*": cloudfront.BehaviorOptions(
                     origin=api_origin,
```

- [ ] **Step 4: Run the tests and the gate**

Run (from `infra/`): `export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH" && uv run ruff check . && uv run ruff format --check . && uv run mypy pp_infra && uv run pytest -q`
Expected: PASS (102 tests, including the whole-app synth with no warnings).

- [ ] **Step 5: Commit**

```bash
git add infra/app.py infra/pp_infra/app_service.py infra/pp_infra/cicd.py infra/pp_infra/config.py infra/pp_infra/registry.py infra/pp_infra/web.py infra/tests/test_app_service.py infra/tests/test_cicd.py infra/tests/test_monitoring.py infra/tests/test_web.py
git commit -m "feat(infra): public site service behind CloudFront, private DNS for the API, report salt secret" \
  --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```

---

### Task I-2: CI and deploy workflow for the site

**Depends on:** I-1.

**Files:**
- Modify: `.github/workflows/ci.yml`, `.github/workflows/deploy-dev.yml`

**Interfaces:**
- Consumes: `public-site` scripts (`gen:api`, `lint`, `typecheck`, `test`, `build`, `test:http`); repository `pp-dev-public-site`; parameter `/pp/dev/site-image-tag`.
- Produces: CI job `public-site`; site image build and Trivy scan in the `security` job; deploy steps that build, push and record the site image; smoke checks for `/robots.txt` and `/to-rent`.

What this task proves: CI builds, lints, type-checks and tests the site (including the HTTP tests and a type drift check), and the deploy ships the site image with the same tag as the API.

- [ ] **Step 1: Change the workflows**

`.github/workflows/ci.yml` (change):
```diff
diff --git a/.github/workflows/ci.yml b/.github/workflows/ci.yml
index 24175ab..1120187 100644
--- a/.github/workflows/ci.yml
+++ b/.github/workflows/ci.yml
@@ -59,6 +59,27 @@ jobs:
       - run: npm audit --omit=dev --audit-level=high
         working-directory: frontend
 
+  public-site:
+    runs-on: ubuntu-24.04
+    timeout-minutes: 20
+    defaults: { run: { working-directory: public-site } }
+    steps:
+      - uses: actions/checkout@v4
+      - uses: actions/setup-node@v4
+        with: { node-version: "20", cache: npm, cache-dependency-path: public-site/package-lock.json }
+      - run: npm ci
+      # The site's types come from frontend/openapi.json, which the frontend job checks against
+      # the backend export.
+      - name: OpenAPI types drift check
+        run: npm run gen:api && git diff --exit-code -- src/api/schema.d.ts
+      - run: npm run lint
+      - run: npm run typecheck
+      - run: npm test
+      - run: npm run build
+      - name: Pages over HTTP without JavaScript (built site, fake API)
+        run: npm run test:http
+      - run: npm audit --omit=dev --audit-level=high
+
   infra:
     runs-on: ubuntu-24.04
     timeout-minutes: 20
@@ -102,3 +123,12 @@ jobs:
           severity: CRITICAL,HIGH
           ignore-unfixed: true
           exit-code: "1"
+      - name: Build public site image
+        run: docker build -t pp-public-site:ci public-site
+      - name: Public site image scan
+        uses: aquasecurity/trivy-action@0.28.0
+        with:
+          image-ref: pp-public-site:ci
+          severity: CRITICAL,HIGH
+          ignore-unfixed: true
+          exit-code: "1"
```

`.github/workflows/deploy-dev.yml` (change):
```diff
diff --git a/.github/workflows/deploy-dev.yml b/.github/workflows/deploy-dev.yml
index de63e45..c5f79b2 100644
--- a/.github/workflows/deploy-dev.yml
+++ b/.github/workflows/deploy-dev.yml
@@ -63,11 +63,24 @@ jobs:
           fi
           echo "IMAGE=$IMAGE" >> "$GITHUB_ENV"
 
+      - name: Build and push the public site image (linux/arm64, tag = commit SHA)
+        env:
+          REGISTRY: ${{ steps.ecr.outputs.registry }}
+        run: |
+          SITE_IMAGE="${REGISTRY}/pp-dev-public-site:${IMAGE_TAG}"
+          if aws ecr describe-images --repository-name pp-dev-public-site --image-ids "imageTag=${IMAGE_TAG}" >/dev/null 2>&1; then
+            echo "Image ${SITE_IMAGE} already exists, skipping build"
+          else
+            docker buildx build --platform linux/arm64 -t "$SITE_IMAGE" --push public-site
+          fi
+
       - name: Run database migrations with the new image
         run: scripts/run-migrations.sh "$IMAGE"
 
-      - name: Record image tag
-        run: aws ssm put-parameter --name /pp/dev/image-tag --type String --value "$IMAGE_TAG" --overwrite
+      - name: Record image tags
+        run: |
+          aws ssm put-parameter --name /pp/dev/image-tag --type String --value "$IMAGE_TAG" --overwrite
+          aws ssm put-parameter --name /pp/dev/site-image-tag --type String --value "$IMAGE_TAG" --overwrite
 
       - uses: astral-sh/setup-uv@v4
         with: { version: "0.5.11", enable-cache: true }
@@ -112,3 +125,6 @@ jobs:
           code="$(curl -s -o /dev/null --max-time 10 -w '%{http_code}' "https://origin.dev.${PP_DOMAIN_NAME}/api/health/ready" || true)"
           case "$code" in 403|000) echo "origin protected ($code)";; *) echo "origin reachable without CloudFront (got $code)" >&2; exit 1;; esac
           test "$(curl -s -o /dev/null --max-time 10 -w '%{http_code}' "https://dev.${PP_DOMAIN_NAME}/team")" = "200"
+          # The public site answers its own paths (robots.txt needs no database).
+          curl -fsS --max-time 10 "https://dev.${PP_DOMAIN_NAME}/robots.txt" | grep -q "Allow: /to-rent"
+          test "$(curl -s -o /dev/null --max-time 10 -w '%{http_code}' "https://dev.${PP_DOMAIN_NAME}/to-rent")" = "200"
```

- [ ] **Step 2: Check the YAML parses and the CI commands run locally**

Run (from the repository root): `uv run --with pyyaml --no-project python -c "import yaml; [yaml.safe_load(open(f)) for f in ['.github/workflows/ci.yml', '.github/workflows/deploy-dev.yml']]; print('yaml ok')"`
Expected: `yaml ok`.

Run (from `public-site/`): `export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH" && npm ci && npm run gen:api && git diff --exit-code -- src/api/schema.d.ts && npm run lint && npm run typecheck && npm test && npm run build && npm run test:http && npm audit --omit=dev --audit-level=high`
Expected: every command passes; `found 0 vulnerabilities`.

- [ ] **Step 3: Run the tests and the gate**

Run (from the repository root): `git diff -- .github | perl -CSD -ne 'print if /^\+/ && /\x{2014}/'`
Expected: no output (run before committing: no em dash added).

- [ ] **Step 4: Commit**

```bash
git add .github/workflows/ci.yml .github/workflows/deploy-dev.yml
git commit -m "ci: build, lint, type-check and test the public site; deploy its image" \
  --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```

---

### Task R-1: Runbook: the marketplace, operators and the live run

**Depends on:** F-2, I-2.

**Files:**
- Modify: `docs/runbooks/dev-setup.md`, `docs/runbooks/local-dev.md`

**Interfaces:**
- Consumes: the commands and screens of parts 01 to 04; the fixture files under `backend/tests/fixtures/`.
- Produces: `docs/runbooks/local-dev.md` section "Trying the public marketplace locally" (the spec's end-to-end run for the operator); `docs/runbooks/dev-setup.md` step 3b for the site image and section 12 (deploy checks, filling the marketplace, operators, reports retention).

What this task proves: the operator has written steps for the spec's live run (publish, find on `/to-rent`, report, take down, banner, restore) and for running the new commands in dev.

- [ ] **Step 1: Add the sections**

`docs/runbooks/dev-setup.md` (change):
````diff
diff --git a/docs/runbooks/dev-setup.md b/docs/runbooks/dev-setup.md
index a7c3ce7..e63a518 100644
--- a/docs/runbooks/dev-setup.md
+++ b/docs/runbooks/dev-setup.md
@@ -107,6 +107,9 @@ TAG="$(git rev-parse HEAD)"    # REGISTRY and TAG are used again in 3d
   aws ecr get-login-password | docker login --username AWS --password-stdin "$REGISTRY"
   docker buildx build --platform linux/arm64 -t "$REGISTRY/pp-dev-api:$TAG" --push backend
   aws ssm put-parameter --name /pp/dev/image-tag --type String --value "$TAG"
+  # The public marketplace site (repository pp-dev-public-site): same tag, its own parameter.
+  docker buildx build --platform linux/arm64 -t "$REGISTRY/pp-dev-public-site:$TAG" --push public-site
+  aws ssm put-parameter --name /pp/dev/site-image-tag --type String --value "$TAG"
 )
 ```
 
@@ -598,6 +601,57 @@ is audited as `property.access_view`.
 - **Renaming:** only the owner can change the workspace name or the name shown on listings (`PATCH
   /api/v1/workspaces/current`); agencies cannot rename themselves in this release.
 
+## 12. Public marketplace and platform operators (sub-project 5a)
+
+What the stacks add: repository `pp-dev-public-site`; in `PpApp-dev` a second Fargate service `pp-dev-public-site`
+(256 CPU, 512 MB, no secrets, no task role permissions, security group reaching the API only), a private DNS namespace
+`pp-dev.internal` where the API registers as `api`, two load balancer rules that send `/to-rent*`, `/property/*`,
+`/sitemap.xml` and `/robots.txt` to the site, and the secret `pp-dev/report-ip-salt` (given to the API and migration
+tasks as `PP_REPORT_IP_SALT`); in `PpWeb-dev` four CloudFront behaviours for those paths that cache pages for 60 seconds.
+
+### 12.1 Before the first deploy that includes it
+
+The API service gains a service-discovery registration. Run `npx cdk diff PpApp-dev` from `infra/` and check the API
+service (`Service`) is updated in place, not replaced; if CloudFormation would replace it, deploy in a quiet period.
+`Deploy dev` builds and pushes the site image and records `/pp/dev/site-image-tag` before `cdk deploy`.
+
+### 12.2 After the first deploy: fill the marketplace
+
+Run `rebuild-marketplace` once as in 10.3 with
+`COMMAND='["python","-m","app.cli","rebuild-marketplace"]'`. It is safe to repeat and prints `added`, `updated` and
+`removed`. Until postcode data is loaded, town and district search work and a search near a place answers "We couldn't
+find that postcode or place". Loading the ONS Postcode Directory in dev needs the file inside a task (the command reads a
+local path); it is a separate operator step, not automated here.
+
+### 12.3 Platform operators
+
+Operators are granted and revoked only by command, on the **migration** task definition (the commands use the owner
+login). The person must have signed in once (or signed up) first.
+
+```bash
+out() { aws cloudformation describe-stacks --stack-name PpApp-dev \
+  --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text; }
+CLUSTER="$(out ClusterName)"; FAMILY="$(out MigrateTaskFamily)"
+SG="$(out MigrateSecurityGroupId)"; SUBNETS="$(out PrivateSubnetIds)"
+COMMAND='["python","-m","app.cli","grant-operator","<email>","--by","<your name>"]'
+# or: '["python","-m","app.cli","revoke-operator","<email>"]' or '["python","-m","app.cli","list-operators"]'
+OVERRIDES="$(jq -n --argjson c "$COMMAND" '{containerOverrides:[{name:"migrate",command:$c}]}')"
+aws ecs run-task --cluster "$CLUSTER" --task-definition "$FAMILY" --launch-type FARGATE --group manual-job \
+  --network-configuration "awsvpcConfiguration={subnets=[$SUBNETS],securityGroups=[$SG],assignPublicIp=DISABLED}" \
+  --overrides "$OVERRIDES" --query 'tasks[0].taskArn' --output text
+```
+
+Read the result in the `/pp-dev/api` log group, stream `migrate/migrate/<task id>`. Review the list of operators every
+month with `list-operators` and revoke anyone who no longer needs access. Operators have no two-factor sign-in (owner
+decision); their sessions end after 30 minutes without activity, they can only take down and restore listings, and every
+action is audited (`marketplace.take_down`, `marketplace.restore`, `marketplace.dismiss`, no agency).
+
+### 12.4 Reports and their retention
+
+Reports are kept in `listing_reports`. The daily `purge-applications` job also clears reporters' IP hashes after 30 days
+and deletes resolved reports 12 months after resolution; its output now has `report_ip_hashes_cleared` and
+`reports_deleted`. Report notes and emails are never logged.
+
 ## Cost control (dev)
 
 Roughly USD 90-130 per month, mostly NAT gateway, ALB and RDS. Out of hours:
````

`docs/runbooks/local-dev.md` (change):
```diff
diff --git a/docs/runbooks/local-dev.md b/docs/runbooks/local-dev.md
index d61edce..5db6d30 100644
--- a/docs/runbooks/local-dev.md
+++ b/docs/runbooks/local-dev.md
@@ -70,7 +70,34 @@ migration 0012). This is the live check for that change; agents do not run it.
    the property and close the listing.
 5. Invite a second landlord the same way: they see neither the first landlord's property nor its listing.
 
-Running the retention purge by hand: `docker compose run --rm api python -m app.cli purge-applications`.
+## Trying the public marketplace locally
+
+The public site (`public-site/`, Next.js) runs as the `public-site` service on http://localhost:3000. It has no database
+access: it calls the API on the compose network. This is the live check for sub-project 5a; agents do not run it.
+
+1. `docker compose up --build` starts it with the rest of the stack. Search pages are `/to-rent`,
+   `/to-rent/<town>` and `/to-rent/<town>/<district>`; a listing is `/property/<slug>`.
+2. Load the small sample of postcode data (sectors in LS6, LS1, E14, CF10 and EH1; real data is the ONS Postcode
+   Directory, loaded the same way):
+   `docker compose run --rm -v "$PWD/backend/tests/fixtures:/data:ro" migrate python -m app.cli import-postcodes /data/onspd_sample.csv --names /data/onspd_names.csv`
+3. Copy listings published before this release into the marketplace (safe to repeat; it prints rows added, updated and
+   removed): `docker compose run --rm api python -m app.cli rebuild-marketplace`.
+4. Make a platform operator: sign in once at http://localhost:5173 with a throwaway address on a real inbox (you see the
+   "no access" page), then
+   `docker compose run --rm migrate python -m app.cli grant-operator <that address> --by "<your name>"`.
+   `python -m app.cli list-operators` lists operators; `revoke-operator <address>` removes one.
+5. As the agency admin, publish a listing for a property with postcode `E14 5AB` and a deposit. Open
+   http://localhost:3000/to-rent: the listing is there; search **near** `E14 5AB` within 1 mile and it shows
+   "about 0.5 miles". Open it: rent, deposit, photos and **Apply for this home** (back to the app) are shown.
+6. Choose **Report this listing**, pick a reason and send it. The page thanks you.
+7. Sign in as the operator in a private window: you land on **Reports** with the listing. Open it, choose **Take down**,
+   pick a reason, write a note and confirm. Reload the listing on :3000: "This property is no longer available" (410),
+   and the search no longer shows it. As the admin, the listing's page in the app shows the banner
+   "Removed from the marketplace by the platform: ... Contact support to appeal."
+8. As the operator choose **Restore** with a note: the listing is back in search and its page loads again.
+
+Running the retention purge by hand: `docker compose run --rm api python -m app.cli purge-applications` (it also clears
+reporters' IP hashes after 30 days and deletes resolved reports 12 months after resolution).
 
 ## Using the dev S3 bucket from your laptop
 
```

- [ ] **Step 2: Run the tests and the gate**

Run (from the repository root): `git diff -- docs/runbooks | perl -CSD -ne 'print if /^\+/ && /\x{2014}/'`
Expected: no output (no em dash added).

- [ ] **Step 3: Commit**

```bash
git add docs/runbooks/dev-setup.md docs/runbooks/local-dev.md
git commit -m "docs: runbook for the public marketplace, operators and the live run" \
  --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```

---

### Task V-1: Final verification

**Depends on:** R-1.

**Files:** none changed (fix any failure in the task that introduced it, with its own commit).

**Interfaces:**
- Consumes: everything above.
- Produces: a clean branch ready for review; nothing is pushed.

- [ ] **Step 1: Full backend suite, lint, format and types**

Run (from `backend/`): `uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest --cov=app --cov-report=term-missing --cov-fail-under=85 -q`
Expected: PASS (about 887 tests), coverage about 98%. Re-run the one flaky test alone if needed (overview note 32).

- [ ] **Step 2: OpenAPI drift check for both clients (the CI steps)**

Run (from the repository root): `export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH" && (cd backend && uv run python -m app.cli export-openapi --out ../frontend/openapi.json) && (cd frontend && npm run gen:api) && (cd public-site && npm run gen:api) && git diff --exit-code -- frontend/openapi.json frontend/src/api/schema.d.ts public-site/src/api/schema.d.ts`
Expected: exit code 0.

- [ ] **Step 3: Frontend**

Run (from `frontend/`): `npm test && npm run typecheck && npm run lint && npm run build`
Expected: PASS (303 tests).

- [ ] **Step 4: Public site**

Run (from `public-site/`): `npm run lint && npm run typecheck && npm test && npm run build && npm run test:http && npm audit --omit=dev --audit-level=high`
Expected: PASS (20 and 4 tests), no vulnerabilities.

- [ ] **Step 5: Infrastructure**

Run (from `infra/`): `uv run ruff check . && uv run ruff format --check . && uv run mypy pp_infra && uv run pytest -q`
Expected: PASS (102 tests).

- [ ] **Step 6: No em dashes and no company names added anywhere on the branch**

Run (from the repository root): `git diff $(git merge-base main HEAD) HEAD | perl -CSD -ne 'print if /^\+/ && /\x{2014}/'`
Expected: no output. Read the added lines for any company or product name other than "Property Platform".

- [ ] **Step 7: Scope check**

Run (from the repository root): `git diff --name-only $(git merge-base main HEAD) HEAD`
Expected: exactly the files in the four parts' File Structure tables (plus the plans and the spec), and `git status --short` shows nothing staged or modified. Do not push; hand the branch to review (superpowers:requesting-code-review, then superpowers:finishing-a-development-branch). The live run in the runbook is for the operator.

---

## Self-review against the spec

| Spec item | Where |
|---|---|
| 8 operator area: sidebar with Reports and Listings; queue; detail with Take down, Restore and Dismiss dialogs; listing lookup | F-2 `operator.test.tsx` |
| 7.2 operator with no membership lands in the Operator area; with memberships, switch from Profile | `an operator without a membership lands on the reports queue`, `an operator with a membership reaches the area from Profile` |
| 7.4 take-down banner text; listing still editable; editing does not clear it | F-1 `a listing taken down by the platform shows the banner ...`; part 02 `test_the_agency_sees_the_take_down_and_editing_does_not_clear_it` |
| 8 listing editor deposit field with the England cap message | F-1 deposit test |
| 8 public listing page in the app (apply route) shows the deposit | F-1 `the deposit is shown when the listing has one` |
| 9 second Fargate service in the app stack behind the existing CloudFront | I-1 `test_site_task_...`, `test_site_paths_go_to_the_site_before_the_api_rule` |
| `/to-rent*`, `/property/*`, `/sitemap.xml`, `/robots.txt` to the site; all other paths unchanged | I-1 `test_public_site_paths_are_cached_for_sixty_seconds` |
| CloudFront caches public pages for 60 seconds | same test |
| Site task has no database or secret access | `test_site_task_has_no_secrets_and_calls_the_api_inside_the_vpc`, `test_site_reaches_the_api_only_never_the_database_or_redis` |
| CI builds, lints, type-checks and tests the site; drift check covers the new routes | I-2 |
| 11 end to end (operator's live run) documented | R-1 |
| 12 delivery order | Parts 01 to 04 and their task graphs |

Placeholder scan: no "TBD", "TODO", "similar to Task", or step without its code. Every diff and file above was generated from commits that were applied and tested in order in a scratch clone (results in the overview).
