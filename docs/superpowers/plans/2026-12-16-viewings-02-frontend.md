# Viewings Part 02: App Frontend Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** In the React app: the "Request a viewing" card on `/apply/:slug` (anchor `#viewing`), "My viewings" for applicants with confirm and cancel, the "Viewings" list with a count badge for agencies and owners, the viewing detail with the Offer a time, Move, Cancel and Record outcome dialogs (read only for landlords), the Viewings card on the property page, the Viewing row on the application, and the erasure blocker text.

**Architecture:** New folder `frontend/src/pages/viewings/` (labels, client validation, pages, dialogs, badge, card). Data comes through the typed `openapi-fetch` client with TanStack Query, as the existing pages do (`useCursorList` for lists, `useMutation` plus a toast for actions). Times are shown and entered in Europe/London: `formatTime`, `formatDateTime` and `londonToIso` join `src/lib/format.ts`. Every screen is tested with MSW against the regenerated schema.

**Tech Stack:** As the existing frontend (React 18, Vite, TypeScript, TanStack Query, openapi-fetch, MSW, Vitest, Testing Library). No new dependencies.

**Spec:** `docs/superpowers/specs/2026-12-16-viewings-design.md`, sections 4, 6.3, 8 and 11 (frontend items). Overview: `docs/superpowers/plans/2026-12-16-viewings-00-overview.md`. Builds on part 01 (the regenerated `frontend/src/api/schema.d.ts`).

## Global Constraints

Everything in the overview's "Global Constraints" applies. In addition, for this part:

- Run every command from `frontend/` after `export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"`.
- Copy towards applicants says "agent or landlord"; owners never see the word "agency" (the existing owner copy test covers `/viewings/...` through the outcome test).
- MSW fails any request without a handler (`onUnhandledRequest: "error"`), so the default handlers gain `GET /api/v1/viewings` and `GET /api/v1/viewings/summary` (empty), which the sidebar badge and the property card call on agency screens.

## Plan-writer notes

The overview's notes apply. Specific to this part:

1. **The request card starts closed** with a "Request a viewing" button, and starts open when the URL hash is `#viewing` (the public site's link), scrolling itself into view. This keeps one "Your full name" field on the page in the usual apply flow, so the existing apply tests stay unchanged, while the link from the public site lands on the open form. After signing in, the login redirect returns to `/apply/{slug}` (the allowed return paths are unchanged), where the card is one click away.
2. **The card is hidden** when the listing is not accepting applications (the existing notice stays), and stays on the page after the person has requested a viewing or applied, so they can do both in either order (spec D5).
3. **After a request** the card calls `refresh()` on the session, because the request may have created the applicant membership.
4. **The list filter** "Outcome needed" sends `outcome_needed=true`; the other choices send `status`. The filter lives in the URL (`?filter=`), like the applications filters.
5. **Booking time.** The dialog takes a date and a start time in UK time and sends ISO 8601 with the London offset of that day (`londonToIso`), so the API stores the instant the person meant, including on the days the clocks change. The dialog checks the API's future and 90-day rules before sending.
6. **The property card** lists the property's viewings (open first, then ended, at most five) through `GET /viewings?property_id=`; landlords see it read only and without "View all viewings".
7. **Loading text, not a spinner, in the property card**: the spinner has `role="status"`, which would collide with the toast that existing property-page tests look up by role.

## File Structure

| File | Responsibility | Task |
|---|---|---|
| `frontend/src/test/fixtures.ts`, `frontend/src/test/handlers.ts` (modify) | Viewing permissions in the role fixtures, `viewingListItem`, `viewingFixture`; default viewings handlers | F-1 |
| `frontend/src/lib/format.ts`, `format.test.ts` (modify) | `formatTime`, `formatDateTime` (F-1); `londonToIso` (F-2) | F-1, F-2 |
| `frontend/src/pages/viewings/labels.tsx`, `validate.ts`, `validate.test.ts` (create) | Labels, badge, booked time; client rules of the request | F-1 |
| `frontend/src/pages/apply/ViewingRequestCard.tsx`, `viewing-request.test.tsx` (create); `ApplyPage.tsx` (modify) | The request card and the header text | F-1 |
| `frontend/src/pages/viewings/MyViewings.tsx`, `my-viewings.test.tsx` (create) | My viewings | F-1 |
| `frontend/src/layout/nav.ts`, `layout.test.tsx`, `frontend/src/routes.tsx` (modify) | Applicant navigation and route (F-1); agency and owner item with badge, list and detail routes (F-2) | F-1, F-2 |
| `frontend/src/pages/viewings/ViewingsList.tsx`, `ViewingDetail.tsx`, `ViewingDialogs.tsx`, `ViewingsBadge.tsx`, `ViewingsCard.tsx`, `viewings.test.tsx` (create) | Agency, owner and landlord screens | F-2 |
| `frontend/src/layout/AppLayout.tsx`, `frontend/src/pages/properties/PropertyDetail.tsx`, `frontend/src/pages/applications/ApplicationDetail.tsx`, `frontend/src/pages/people/PersonPage.tsx`, `frontend/src/pages/owner.test.tsx` (modify) | Badge, property card, application row, blocker text, owner navigation | F-2 |

## Task graph

| ID | Task | Depends on |
|---|---|---|
| F-1 | Request card on the apply page, My viewings, applicant navigation | B-4 |
| F-2 | Viewings list with badge, detail and dialogs, property card, application row, blocker text | F-1 |

---

### Task F-1: Request card on the apply page, My viewings, applicant navigation

**Depends on:** B-4 (the regenerated schema).

**Files:**
- Create: `frontend/src/pages/apply/ViewingRequestCard.tsx`, `frontend/src/pages/apply/viewing-request.test.tsx`, `frontend/src/pages/viewings/MyViewings.tsx`, `frontend/src/pages/viewings/labels.tsx`, `frontend/src/pages/viewings/my-viewings.test.tsx`, `frontend/src/pages/viewings/validate.test.ts`, `frontend/src/pages/viewings/validate.ts`
- Modify: `frontend/src/layout/layout.test.tsx`, `frontend/src/layout/nav.ts`, `frontend/src/lib/format.test.ts`, `frontend/src/lib/format.ts`, `frontend/src/pages/apply/ApplyPage.tsx`, `frontend/src/routes.tsx`, `frontend/src/test/fixtures.ts`, `frontend/src/test/handlers.ts`

**Interfaces:**
- Consumes: paths `POST /api/v1/viewings/request/{slug}`, `GET /api/v1/viewings`, `POST /api/v1/viewings/{viewing_id}/confirm`, `POST /api/v1/viewings/{viewing_id}/cancel`; schemas `ViewingListItem`, `ViewingOut`; `useAuth` (`me`, `refresh`, `can`, `role`), `loginRedirect`, `useCursorList`, `todayIso`, UI kit.
- Produces:
  - `src/lib/format.ts`: `formatTime(iso) -> "10:30"`, `formatDateTime(iso) -> "14 Jan 2027, 10:30"` (Europe/London).
  - `src/pages/viewings/labels.tsx`: `DAY_PART_LABELS`, `APPLICANT_CANCEL_REASON_LABELS`, `STAFF_CANCEL_REASON_LABELS`, `STAFF_CANCEL_CHOICES`, `viewingStatusLabel`, `ViewingStatus` (component), `bookedTime(startsAt, minutes)`, types `CancelReason`, `Audience`.
  - `src/pages/viewings/validate.ts`: `MAX_TIMES`, `lastPreferredDate`, `validateRequest`, types `PreferredRow`, `RequestValues`.
  - `ViewingRequestCard({ slug })`, `MyViewings()`; route `/my-viewings`; applicant navigation item "My viewings" (icon `clip`).
  - Fixtures `viewingListItem(overrides)`, `viewingFixture(overrides)`; viewing permissions in `meFixture` roles; default handlers for the viewings list and summary.

What this task proves: signed out, the card asks the person to sign in and returns them to the apply page; signed in, the card starts closed unless the link points at it; the form prefills the name, allows one to three preferred times, checks dates, duplicates and the phone format with the API's limits, focuses the first error, sends the exact body, shows the success text and refreshes the session, and the application form stays available; the server's refusal is shown on the card; there is no card when the listing is not accepting applications; the header says "View or apply for a property" until a listing loads; My viewings shows the applicant labels, booked time and length, the address and instructions while booked and the cancel reason label, with Confirm and Cancel (and its dialog) and their toasts; applicants get My viewings in the sidebar and tabs.

- [ ] **Step 1: Write the failing tests**

`frontend/src/layout/layout.test.tsx` (change):
```diff
diff --git a/frontend/src/layout/layout.test.tsx b/frontend/src/layout/layout.test.tsx
index 380e533..52851c5 100644
--- a/frontend/src/layout/layout.test.tsx
+++ b/frontend/src/layout/layout.test.tsx
@@ -56,9 +56,9 @@ test("applicants get their own navigation and land on My applications", async ()
   renderWithProviders(<AppRoutes />, { route: "/" });
   expect(await screen.findByRole("heading", { name: "My applications" })).toBeInTheDocument();
   const main = screen.getByRole("navigation", { name: "Main" });
-  expect(within(main).getAllByRole("link").map((a) => a.textContent)).toEqual(["My applications", "Profile"]);
+  expect(within(main).getAllByRole("link").map((a) => a.textContent)).toEqual(["My applications", "My viewings", "Profile"]);
   const tabs = screen.getByRole("navigation", { name: "Tabs" });
-  expect(within(tabs).getAllByRole("link").map((a) => a.textContent)).toEqual(["My applications", "Profile"]);
+  expect(within(tabs).getAllByRole("link").map((a) => a.textContent)).toEqual(["My applications", "My viewings", "Profile"]);
 });
 
 test("other roles still land on home", async () => {
```

`frontend/src/lib/format.test.ts` (change):
```diff
diff --git a/frontend/src/lib/format.test.ts b/frontend/src/lib/format.test.ts
index b1b26fc..9bab2ec 100644
--- a/frontend/src/lib/format.test.ts
+++ b/frontend/src/lib/format.test.ts
@@ -1,4 +1,12 @@
-import { formatDate, formatMoney, formatRent, penceToPounds, poundsToPence, todayIso } from "./format";
+import { formatDate, formatDateTime, formatMoney, formatRent, formatTime, penceToPounds, poundsToPence, todayIso } from "./format";
+
+test("formatTime and formatDateTime show London wall-clock time", () => {
+  expect(formatTime("2027-01-14T10:30:00Z")).toBe("10:30"); // GMT in winter
+  expect(formatTime("2027-06-14T09:05:00Z")).toBe("10:05"); // BST in summer
+  expect(formatDateTime("2027-01-14T10:30:00Z")).toBe("14 Jan 2027, 10:30");
+  expect(formatDateTime("2026-09-05T23:30:00Z")).toBe("06 Sep 2026, 00:30");
+  expect(formatTime("nope")).toBe("nope");
+});
 
 test("formatMoney drops pence only when whole pounds", () => {
   expect(formatMoney(185000)).toBe("£1,850");
```

`frontend/src/pages/apply/viewing-request.test.tsx` (create):
```tsx
import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { loginRedirect } from "@/auth/loginRedirect";
import { todayIso } from "@/lib/format";
import { AppRoutes } from "@/routes";
import { meFixture, PUBLIC_LISTING, viewingFixture } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

const ROUTE = "/apply/k3J9xQ2mP0aZ";
const NEW_USER = meFixture("applicant", { memberships: [], active_membership_id: null, permissions: [] });

afterEach(() => vi.restoreAllMocks());

function listing(overrides: Partial<typeof PUBLIC_LISTING> = {}) {
  server.use(http.get("*/api/v1/public/listings/k3J9xQ2mP0aZ", () => HttpResponse.json({ ...PUBLIC_LISTING, ...overrides })));
}

function inDays(days: number): string {
  const d = new Date();
  d.setDate(d.getDate() + days);
  return todayIso(d);
}

test("signed-out visitors are asked to sign in to request a viewing", async () => {
  const go = vi.spyOn(loginRedirect, "go").mockImplementation(() => {});
  listing();
  renderWithProviders(<AppRoutes />, { route: `${ROUTE}#viewing` });
  const card = await screen.findByRole("region", { name: "Request a viewing" });
  expect(within(card).getByText("Sign in or create an account to request a viewing. You'll come straight back here afterwards.")).toBeInTheDocument();
  await userEvent.click(within(card).getByRole("button", { name: "Sign in to request a viewing" }));
  expect(go).toHaveBeenCalledWith(ROUTE);
});

test("the card starts closed unless the link points at it", async () => {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(NEW_USER)));
  listing();
  renderWithProviders(<AppRoutes />, { route: ROUTE });
  const card = await screen.findByRole("region", { name: "Request a viewing" });
  expect(within(card).queryByLabelText("Your full name")).toBeNull();
  await userEvent.click(within(card).getByRole("button", { name: "Request a viewing" }));
  expect(within(card).getByLabelText("Your full name")).toHaveValue("Emma Carter");
});

test("a signed-in person requests a viewing with up to three times, then can still apply", async () => {
  let body: unknown = null;
  let meCalls = 0;
  server.use(
    http.get("*/api/v1/auth/me", () => {
      meCalls += 1;
      return HttpResponse.json(NEW_USER);
    }),
    http.post("*/api/v1/viewings/request/k3J9xQ2mP0aZ", async ({ request }) => {
      body = await request.json();
      return HttpResponse.json(viewingFixture(), { status: 201 });
    }),
  );
  listing();
  renderWithProviders(<AppRoutes />, { route: `${ROUTE}#viewing` });
  const card = await screen.findByRole("region", { name: "Request a viewing" });
  const first = within(card).getByRole("group", { name: "Preferred time 1" });
  await userEvent.click(within(card).getByRole("button", { name: "Add another time" }));
  await userEvent.click(within(card).getByRole("button", { name: "Add another time" }));
  expect(within(card).getByRole("button", { name: "Add another time" })).toBeDisabled();
  await userEvent.click(within(card).getByRole("button", { name: "Remove preferred time 3" }));
  const second = within(card).getByRole("group", { name: "Preferred time 2" });

  await userEvent.type(within(card).getByLabelText("Phone number (optional)"), "07700-900123");
  await userEvent.click(within(card).getByRole("button", { name: "Request viewing" }));
  expect(within(first).getByLabelText("Date")).toHaveFocus();
  expect(within(first).getByLabelText("Date")).toHaveAccessibleDescription("Choose a date");
  expect(within(card).getByLabelText("Phone number (optional)")).toHaveAccessibleDescription(
    "Saved to your account Enter a phone number using digits, spaces and an optional + at the start",
  );

  fireEvent.change(within(first).getByLabelText("Date"), { target: { value: inDays(3) } });
  fireEvent.change(within(second).getByLabelText("Date"), { target: { value: inDays(3) } });
  await userEvent.click(within(card).getByRole("button", { name: "Request viewing" }));
  expect(within(second).getByLabelText("Part of the day")).toHaveAccessibleDescription("Each preferred time must be different");

  await userEvent.selectOptions(within(second).getByLabelText("Part of the day"), "evening");
  await userEvent.clear(within(card).getByLabelText("Phone number (optional)"));
  await userEvent.type(within(card).getByLabelText("Phone number (optional)"), "+44 7700 900123");
  await userEvent.type(within(card).getByLabelText("Message (optional)"), "Before work if possible");
  const callsBefore = meCalls;
  await userEvent.click(within(card).getByRole("button", { name: "Request viewing" }));
  expect(await within(card).findByRole("status")).toHaveTextContent(
    "Viewing requested. The agent or landlord will offer a time, which will appear under My viewings.",
  );
  expect(body).toEqual({
    full_name: "Emma Carter",
    preferred_times: [
      { date: inDays(3), part: "morning" },
      { date: inDays(3), part: "evening" },
    ],
    phone: "+44 7700 900123",
    message: "Before work if possible",
  });
  expect(meCalls).toBeGreaterThan(callsBefore); // the new applicant membership is picked up
  expect(screen.getByRole("button", { name: "Send application" })).toBeInTheDocument();
});

test("the server's refusal is shown on the card", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(NEW_USER)),
    http.post("*/api/v1/viewings/request/k3J9xQ2mP0aZ", () =>
      HttpResponse.json(
        { type: "conflict", title: "Conflict", status: 409, detail: "You already have a viewing request for this listing" },
        { status: 409 },
      ),
    ),
  );
  listing();
  renderWithProviders(<AppRoutes />, { route: `${ROUTE}#viewing` });
  const card = await screen.findByRole("region", { name: "Request a viewing" });
  fireEvent.change(within(card).getByLabelText("Date"), { target: { value: inDays(2) } });
  await userEvent.click(within(card).getByRole("button", { name: "Request viewing" }));
  expect(await within(card).findByRole("alert")).toHaveTextContent("You already have a viewing request for this listing");
});

test("no viewing card when the listing is not accepting applications", async () => {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(NEW_USER)));
  listing({ accepting_applications: false });
  renderWithProviders(<AppRoutes />, { route: `${ROUTE}#viewing` });
  expect(await screen.findByText("This property isn't accepting applications at the moment.")).toBeInTheDocument();
  expect(screen.queryByRole("region", { name: "Request a viewing" })).toBeNull();
});

test("the header says view or apply until the listing loads", async () => {
  server.use(
    http.get("*/api/v1/public/listings/k3J9xQ2mP0aZ", () => HttpResponse.json({ type: "not-found", title: "Not found", status: 404 }, { status: 404 })),
  );
  renderWithProviders(<AppRoutes />, { route: ROUTE });
  expect(await screen.findByText("This listing isn't available")).toBeInTheDocument();
  expect(screen.getByText("View or apply for a property")).toBeInTheDocument();
});
```

`frontend/src/pages/viewings/my-viewings.test.tsx` (create):
```tsx
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { meFixture, viewingFixture, viewingListItem } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

const MINE = [
  viewingListItem({ id: "v-requested", headline: "Garden flat", status: "requested" }),
  viewingListItem({
    id: "v-booked",
    headline: "Bright two-bed flat near the river",
    status: "scheduled",
    address: "15 Alder Court, London E14 9XY",
    starts_at: "2027-01-14T10:30:00Z",
    duration_minutes: 30,
    arrival_instructions: "Ring flat 2",
    can_confirm: true,
  }),
  viewingListItem({ id: "v-closed", headline: "Riverside studio", status: "cancelled", cancel_reason: "listing_closed", can_cancel: false }),
];

function signInAsApplicant() {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("applicant"))),
    http.get("*/api/v1/viewings", () => HttpResponse.json({ items: MINE, next_cursor: null })),
  );
}

test("applicants see their viewings with plain labels", async () => {
  signInAsApplicant();
  renderWithProviders(<AppRoutes />, { route: "/my-viewings" });
  expect(await screen.findByRole("heading", { level: 1, name: "My viewings" })).toBeInTheDocument();
  const requested = await screen.findByRole("listitem", { name: "Garden flat" });
  expect(within(requested).getByText("Requested")).toBeInTheDocument();
  expect(within(requested).getByText("Canary Wharf")).toBeInTheDocument();
  expect(within(requested).queryByRole("button", { name: /Confirm/ })).toBeNull();

  const booked = screen.getByRole("listitem", { name: "Bright two-bed flat near the river" });
  expect(within(booked).getByText("Booked")).toBeInTheDocument();
  expect(within(booked).getByText("Please confirm")).toBeInTheDocument();
  expect(within(booked).getByText("14 Jan 2027, 10:30 (30 minutes)")).toBeInTheDocument();
  expect(within(booked).getByText("15 Alder Court, London E14 9XY")).toBeInTheDocument();
  expect(within(booked).getByText("Ring flat 2")).toBeInTheDocument();

  const closed = screen.getByRole("listitem", { name: "Riverside studio" });
  expect(within(closed).getByText("Cancelled")).toBeInTheDocument();
  expect(within(closed).getByText("The listing has closed")).toBeInTheDocument();
  expect(within(closed).queryByRole("button")).toBeNull();
});

test("confirming and cancelling", async () => {
  signInAsApplicant();
  const calls: string[] = [];
  let cancelBody: unknown = null;
  server.use(
    http.post("*/api/v1/viewings/:id/confirm", ({ params }) => {
      calls.push(`confirm ${String(params.id)}`);
      return HttpResponse.json(viewingFixture({ id: String(params.id), status: "scheduled" }));
    }),
    http.post("*/api/v1/viewings/:id/cancel", async ({ params, request }) => {
      calls.push(`cancel ${String(params.id)}`);
      cancelBody = await request.json();
      return HttpResponse.json(viewingFixture({ id: String(params.id), status: "cancelled" }));
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/my-viewings" });
  const booked = await screen.findByRole("listitem", { name: "Bright two-bed flat near the river" });
  await userEvent.click(within(booked).getByRole("button", { name: "Confirm I can attend the viewing of Bright two-bed flat near the river" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Viewing confirmed");

  const requested = screen.getByRole("listitem", { name: "Garden flat" });
  await userEvent.click(within(requested).getByRole("button", { name: "Cancel the viewing of Garden flat" }));
  const dialog = screen.getByRole("dialog", { name: "Cancel this viewing?" });
  await userEvent.click(within(dialog).getByRole("button", { name: "Cancel viewing" }));
  expect(await screen.findByText("Viewing cancelled")).toBeInTheDocument();
  expect(calls).toEqual(["confirm v-booked", "cancel v-requested"]);
  expect(cancelBody).toEqual({ reason: "applicant_cancelled" });
});

test("no viewings yet", async () => {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("applicant"))));
  renderWithProviders(<AppRoutes />, { route: "/my-viewings" });
  expect(await screen.findByText("You haven't asked to view any properties yet")).toBeInTheDocument();
});
```

`frontend/src/pages/viewings/validate.test.ts` (create):
```ts
import { lastPreferredDate, validateRequest, type RequestValues } from "./validate";

const TODAY = "2027-01-10";
const ok: RequestValues = {
  fullName: "Amelia Grant",
  times: [{ key: "a", date: "2027-01-12", part: "morning" }],
  phone: "",
  message: "",
};

test("a complete request has no errors", () => {
  expect(validateRequest(ok, TODAY)).toEqual({});
  expect(validateRequest({ ...ok, phone: "+44 7700 900123" }, TODAY)).toEqual({});
});

test("the last preferred date is 60 days ahead", () => {
  expect(lastPreferredDate(TODAY)).toBe("2027-03-11");
  expect(validateRequest({ ...ok, times: [{ key: "a", date: "2027-03-11", part: "evening" }] }, TODAY)).toEqual({});
});

test("each rule has its own message", () => {
  const errors = validateRequest(
    {
      fullName: " ",
      times: [
        { key: "a", date: "", part: "morning" },
        { key: "b", date: "2027-01-09", part: "morning" },
        { key: "c", date: "2027-01-12", part: "evening" },
        { key: "d", date: "2027-01-12", part: "evening" },
      ],
      phone: "07700-900123",
      message: "x".repeat(1001),
    },
    TODAY,
  );
  expect(errors).toEqual({
    full_name: "Enter your full name",
    "preferred_times.0.date": "Choose a date",
    "preferred_times.1.date": "Choose a date from today to 60 days ahead",
    "preferred_times.3.part": "Each preferred time must be different",
    phone: "Enter a phone number using digits, spaces and an optional + at the start",
    message: "Keep your message to 1,000 characters",
  });
});
```

`frontend/src/test/fixtures.ts` (change):
```diff
diff --git a/frontend/src/test/fixtures.ts b/frontend/src/test/fixtures.ts
index c230eb5..e155922 100644
--- a/frontend/src/test/fixtures.ts
+++ b/frontend/src/test/fixtures.ts
@@ -7,6 +7,7 @@ export type Role = "agency_admin" | "agency_staff" | "landlord" | "tenant" | "ap
 const AGENCY_PERMS = [
   "applications.decide", "applications.review", "applications.view", "listings.manage", "people.view",
   "profile.view", "properties.manage", "properties.view", "staff.view", "tenancies.manage", "tenancies.view",
+  "viewings.manage", "viewings.view",
 ];
 
 const ADMIN_PERMS = [...AGENCY_PERMS, "audit.view", "personal_data.erase", "staff.invite", "staff.remove"].sort();
@@ -20,10 +21,10 @@ const PERMS: Record<Role, string[]> = {
   // listings.manage_own and properties.manage_own: migration 0012 (agency landlords only).
   landlord: [
     "applications.decide", "applications.view", "listings.manage_own", "profile.view", "properties.manage_own",
-    "properties.set_approval", "properties.view", "tenancies.view",
+    "properties.set_approval", "properties.view", "tenancies.view", "viewings.view",
   ],
   tenant: ["profile.view", "tenancies.view"],
-  applicant: ["applications.apply", "applications.view", "profile.view"],
+  applicant: ["applications.apply", "applications.view", "profile.view", "viewings.request", "viewings.view"],
 };
 
 export function meFixture(role: Role, overrides: Partial<Me> = {}): Me {
@@ -455,3 +456,57 @@ export function propertyAccessFixture(overrides: Partial<PropertyAccess> = {}):
     ...overrides,
   };
 }
+
+// ---- Viewings (sub-project 5b) ----
+export function viewingListItem(overrides: Partial<Schemas["ViewingListItem"]> = {}): Schemas["ViewingListItem"] {
+  return {
+    id: "v-amelia",
+    listing_id: "l-alder",
+    property_id: "p-alder",
+    headline: "Bright two-bed flat near the river",
+    address: "Canary Wharf",
+    requester_name: "Amelia Grant",
+    status: "requested",
+    starts_at: null,
+    duration_minutes: null,
+    arrival_instructions: null,
+    applicant_confirmed: false,
+    outcome_needed: false,
+    cancel_reason: null,
+    created_at: "2026-12-10T09:00:00Z",
+    can_confirm: false,
+    can_cancel: true,
+    ...overrides,
+  };
+}
+
+export function viewingFixture(overrides: Partial<Schemas["ViewingOut"]> = {}): Schemas["ViewingOut"] {
+  return {
+    id: "v-amelia",
+    listing_id: "l-alder",
+    property_id: "p-alder",
+    headline: "Bright two-bed flat near the river",
+    address: "15 Alder Court, London E14 9XY",
+    status: "requested",
+    requester: { name: "Amelia Grant", email: "amelia@example.test", phone: "+44 7700 900123" },
+    preferred_times: [
+      { date: "2027-01-14", part: "morning" },
+      { date: "2027-01-15", part: "evening" },
+    ],
+    message: "Could I see it before work?",
+    starts_at: null,
+    duration_minutes: null,
+    arrival_instructions: null,
+    applicant_confirmed_at: null,
+    outcome_at: null,
+    staff_note: null,
+    cancel_reason: null,
+    cancelled_at: null,
+    created_at: "2026-12-10T09:00:00Z",
+    can_schedule: true,
+    can_confirm: false,
+    can_cancel: true,
+    can_record_outcome: false,
+    ...overrides,
+  };
+}
```

`frontend/src/test/handlers.ts` (change):
```diff
diff --git a/frontend/src/test/handlers.ts b/frontend/src/test/handlers.ts
index dc6d39a..9ff186a 100644
--- a/frontend/src/test/handlers.ts
+++ b/frontend/src/test/handlers.ts
@@ -7,6 +7,9 @@ export const handlers = [
   http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: [], next_cursor: null })),
   http.get("*/api/v1/listings", () => HttpResponse.json({ items: [], next_cursor: null })),
   http.get("*/api/v1/applications", () => HttpResponse.json({ items: [], next_cursor: null })),
+  // Viewings (5b): the agency sidebar badge and the property card ask on every agency screen.
+  http.get("*/api/v1/viewings", () => HttpResponse.json({ items: [], next_cursor: null })),
+  http.get("*/api/v1/viewings/summary", () => HttpResponse.json({ awaiting_time: 0, outcome_needed: 0 })),
   // S-F3: landlords' property pages ask who can access the property; 404 means the card stays hidden.
   http.get("*/api/v1/properties/:propertyId/access", () =>
     HttpResponse.json({ type: "not-found", title: "Not found", status: 404 }, { status: 404 }),
```

- [ ] **Step 2: Run the tests to verify they fail**

Run (from `frontend/`): `export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH" && npx vitest run src/pages/apply/viewing-request.test.tsx src/pages/viewings src/lib/format.test.ts src/layout/layout.test.tsx`
Expected: FAIL: `validate.test.ts` cannot import `./validate`, `formatTime` is undefined, the request card and My viewings are not rendered, and the layout test misses "My viewings".

- [ ] **Step 3: Add the formatting helpers, labels, validation, the request card, My viewings, navigation and route**

`frontend/src/layout/nav.ts` (change):
```diff
diff --git a/frontend/src/layout/nav.ts b/frontend/src/layout/nav.ts
index 1270868..4e025e6 100644
--- a/frontend/src/layout/nav.ts
+++ b/frontend/src/layout/nav.ts
@@ -61,6 +61,7 @@ export const MOBILE_TABS: Record<RoleGroup, NavItem[]> = {
   ],
   applicant: [
     { label: "My applications", to: "/my-applications", icon: "file" },
+    { label: "My viewings", to: "/my-viewings", icon: "clip" },
     { label: "Profile", to: "/profile", icon: "user" },
   ],
 };
@@ -115,6 +116,7 @@ export const SIDEBAR: Record<RoleGroup, NavItem[]> = {
   ],
   applicant: [
     { label: "My applications", to: "/my-applications", icon: "file" },
+    { label: "My viewings", to: "/my-viewings", icon: "clip" },
     { label: "Profile", to: "/profile", icon: "user" },
   ],
 };
```

`frontend/src/lib/format.ts` (change):
```diff
diff --git a/frontend/src/lib/format.ts b/frontend/src/lib/format.ts
index 8a7f43b..fedf53e 100644
--- a/frontend/src/lib/format.ts
+++ b/frontend/src/lib/format.ts
@@ -2,6 +2,7 @@ const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "
 const WHOLE = new Intl.NumberFormat("en-GB", { style: "currency", currency: "GBP", minimumFractionDigits: 0, maximumFractionDigits: 0 });
 const WITH_PENCE = new Intl.NumberFormat("en-GB", { style: "currency", currency: "GBP", minimumFractionDigits: 2, maximumFractionDigits: 2 });
 const LONDON = new Intl.DateTimeFormat("en-GB", { timeZone: "Europe/London", year: "numeric", month: "2-digit", day: "2-digit" });
+const LONDON_TIME = new Intl.DateTimeFormat("en-GB", { timeZone: "Europe/London", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
 const DATE_ONLY = /^(\d{4})-(\d{2})-(\d{2})$/;
 const POUNDS = /^(\d{1,9})(?:\.(\d{1,2}))?$/;
 const GROUPED = /^\d{1,3}(,\d{3})+$/;
@@ -36,6 +37,19 @@ export function formatDate(iso: string): string {
   return `${String(day).padStart(2, "0")} ${MONTHS[month - 1]} ${year}`;
 }
 
+/** "10:30": the time of a timestamp in London. */
+export function formatTime(iso: string): string {
+  const when = new Date(iso);
+  if (Number.isNaN(when.getTime())) return iso;
+  const parts = Object.fromEntries(LONDON_TIME.formatToParts(when).map((p) => [p.type, p.value]));
+  return `${parts.hour}:${parts.minute}`;
+}
+
+/** "14 Jan 2027, 10:30" in London time. */
+export function formatDateTime(iso: string): string {
+  return `${formatDate(iso)}, ${formatTime(iso)}`;
+}
+
 /** Same ceilings as the API: rent per period £1,000,000, yearly income £100m. */
 export const MAX_RENT_PENCE = 100_000_000;
 export const MAX_INCOME_PENCE = 10_000_000_000;
```

`frontend/src/pages/apply/ApplyPage.tsx` (change):
```diff
diff --git a/frontend/src/pages/apply/ApplyPage.tsx b/frontend/src/pages/apply/ApplyPage.tsx
index 78e3aea..78540a0 100644
--- a/frontend/src/pages/apply/ApplyPage.tsx
+++ b/frontend/src/pages/apply/ApplyPage.tsx
@@ -10,6 +10,7 @@ import { Icon } from "@/layout/Icon";
 import { Button, Card, EmptyState, Spinner, useToast } from "@/ui";
 import { ApplyForm } from "./ApplyForm";
 import { ListingSummary } from "./ListingSummary";
+import { ViewingRequestCard } from "./ViewingRequestCard";
 
 type PublicListingOut = components["schemas"]["PublicListingOut"];
 const SLUG = /^[A-Za-z0-9]{12}$/;
@@ -30,7 +31,7 @@ export function ApplyPage() {
           <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-primary" aria-hidden>
             <Icon name="home" />
           </span>
-          <p className="truncate text-sm font-semibold">{listing.data?.agency.name ?? "Apply for a property"}</p>
+          <p className="truncate text-sm font-semibold">{listing.data?.agency.name ?? "View or apply for a property"}</p>
         </div>
       </header>
       <main className="mx-auto max-w-3xl space-y-4 px-5 py-6 pb-16">
@@ -54,6 +55,7 @@ function ApplyContent({ listing, slug }: { listing: PublicListingOut; slug: stri
   return (
     <>
       <ListingSummary listing={listing} />
+      {listing.accepting_applications && <ViewingRequestCard slug={slug} />}
       {submitted ? (
         <Submitted listing={listing} />
       ) : !listing.accepting_applications ? (
```

`frontend/src/pages/apply/ViewingRequestCard.tsx` (create):
```tsx
import { useMutation } from "@tanstack/react-query";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { useLocation } from "react-router-dom";
import { api } from "@/api/client";
import { fieldErrors, unwrap, type FieldErrors } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { loginRedirect } from "@/auth/loginRedirect";
import { todayIso } from "@/lib/format";
import { toOptions } from "@/lib/labels";
import { Button, Card, DateField, FormError, SelectField, TextArea, TextField, useFocusFirstError } from "@/ui";
import { DAY_PART_LABELS } from "../viewings/labels";
import { MAX_TIMES, lastPreferredDate, validateRequest, type PreferredRow, type RequestValues } from "../viewings/validate";

type DayPart = "morning" | "afternoon" | "evening";
const PART_OPTIONS = toOptions(DAY_PART_LABELS);
let keyCounter = 0;
const nextKey = () => `t${(keyCounter += 1)}`;
const blankRow = (): PreferredRow => ({ key: nextKey(), date: "", part: "morning" });

/** Spec 2026-12-16 viewings, 4.1: the "Request a viewing" card on /apply/:slug (anchor #viewing). */
export function ViewingRequestCard({ slug }: { slug: string }) {
  const { me } = useAuth();
  const { hash } = useLocation();
  const ref = useRef<HTMLDivElement>(null);
  const linked = hash === "#viewing";
  useEffect(() => {
    if (linked) ref.current?.scrollIntoView?.({ block: "start" });
  }, [linked]);
  return (
    <div id="viewing" ref={ref}>
      {me ? <RequestViewing slug={slug} startOpen={linked} /> : <SignedOut slug={slug} />}
    </div>
  );
}

function SignedOut({ slug }: { slug: string }) {
  return (
    <Card title="Request a viewing">
      <p className="text-sm text-body">Sign in or create an account to request a viewing. You'll come straight back here afterwards.</p>
      <Button className="mt-3 w-full md:w-auto" onClick={() => loginRedirect.go(`/apply/${slug}`)}>Sign in to request a viewing</Button>
    </Card>
  );
}

function RequestViewing({ slug, startOpen }: { slug: string; startOpen: boolean }) {
  const { me, refresh } = useAuth();
  const formRef = useRef<HTMLFormElement>(null);
  const [open, setOpen] = useState(startOpen);
  const [sent, setSent] = useState(false);
  const [values, setValues] = useState<RequestValues>(() => ({
    fullName: me?.user.full_name ?? "",
    times: [blankRow()],
    phone: "",
    message: "",
  }));
  const [clientErrors, setClientErrors] = useState<FieldErrors>({});
  const [attempt, setAttempt] = useState(0);
  useFocusFirstError(formRef, attempt);
  const today = todayIso();

  const submit = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/viewings/request/{slug}", {
          params: { path: { slug } },
          body: {
            full_name: values.fullName.trim(),
            preferred_times: values.times.map((t) => ({ date: t.date, part: t.part as DayPart })),
            phone: values.phone.trim() || null,
            message: values.message.trim() || null,
          },
        }),
      ),
    onSuccess: async () => {
      await refresh(); // the request made the person an applicant of this agency
      setSent(true);
    },
    onError: () => setAttempt((a) => a + 1),
  });
  const errors: FieldErrors = { ...fieldErrors(submit.error), ...clientErrors };
  const patchRow = (i: number, change: Partial<PreferredRow>) =>
    setValues((prev) => ({ ...prev, times: prev.times.map((t, k) => (k === i ? { ...t, ...change } : t)) }));

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    const found = validateRequest(values, today);
    setClientErrors(found);
    if (Object.keys(found).length > 0) {
      setAttempt((a) => a + 1);
      return;
    }
    submit.mutate();
  };

  if (sent) {
    return (
      <Card title="Request a viewing">
        <p role="status" className="text-sm font-semibold text-navy">
          Viewing requested. The agent or landlord will offer a time, which will appear under My viewings.
        </p>
      </Card>
    );
  }
  if (!open) {
    return (
      <Card title="Request a viewing">
        <p className="text-sm text-body">Ask the agent or landlord to show you round. You can apply with or without a viewing.</p>
        <Button variant="secondary" className="mt-3 w-full md:w-auto" aria-expanded={false} onClick={() => setOpen(true)}>Request a viewing</Button>
      </Card>
    );
  }
  return (
    <Card title="Request a viewing">
      <form ref={formRef} noValidate onSubmit={onSubmit} className="space-y-3">
        <TextField label="Your full name" name="full_name" value={values.fullName} onChange={(fullName) => setValues((p) => ({ ...p, fullName }))} error={errors.full_name} hint="This is also the name on your account." maxLength={200} autoComplete="name" required />
        <div className="space-y-3">
          <p className="text-sm font-semibold text-navy">When could you come? Choose up to {MAX_TIMES} times.</p>
          {errors.preferred_times && <p role="alert" className="text-xs font-semibold text-red-700">{errors.preferred_times}</p>}
          {values.times.map((t, i) => (
            <fieldset key={t.key} className="grid gap-3 rounded-xl border border-line p-3 md:grid-cols-[1fr_1fr_auto] md:items-end">
              <legend className="px-1 text-sm font-semibold text-navy">Preferred time {i + 1}</legend>
              <DateField label="Date" name={`preferred_times.${i}.date`} value={t.date} min={today} max={lastPreferredDate(today)} onChange={(date) => patchRow(i, { date })} error={errors[`preferred_times.${i}.date`]} required />
              <SelectField label="Part of the day" name={`preferred_times.${i}.part`} value={t.part} options={PART_OPTIONS} onChange={(part) => patchRow(i, { part })} error={errors[`preferred_times.${i}.part`]} />
              {values.times.length > 1 && (
                <Button type="button" variant="ghost" aria-label={`Remove preferred time ${i + 1}`} onClick={() => setValues((p) => ({ ...p, times: p.times.filter((_, k) => k !== i) }))}>Remove</Button>
              )}
            </fieldset>
          ))}
          <Button type="button" variant="secondary" disabled={values.times.length >= MAX_TIMES} onClick={() => setValues((p) => ({ ...p, times: [...p.times, blankRow()] }))}>
            Add another time
          </Button>
        </div>
        <TextField label="Phone number (optional)" name="phone" type="tel" value={values.phone} onChange={(phone) => setValues((p) => ({ ...p, phone }))} error={errors.phone} hint="Saved to your account" maxLength={20} autoComplete="tel" />
        <TextArea label="Message (optional)" name="message" value={values.message} onChange={(message) => setValues((p) => ({ ...p, message }))} error={errors.message} maxLength={1000} rows={3} />
        <FormError error={submit.error} fallback="Could not send your request. Please try again." />
        <Button type="submit" className="w-full md:w-auto" loading={submit.isPending}>Request viewing</Button>
      </form>
    </Card>
  );
}
```

`frontend/src/pages/viewings/MyViewings.tsx` (create):
```tsx
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import { Navigate } from "react-router-dom";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { errorText, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { roleGroup } from "@/layout/nav";
import { useCursorList } from "@/lib/useCursorList";
import { Button, Card, Dialog, EmptyState, PageHeader, Spinner, useToast } from "@/ui";
import { Forbidden } from "../Forbidden";
import { APPLICANT_CANCEL_REASON_LABELS, ViewingStatus, bookedTime } from "./labels";

type ViewingListItem = components["schemas"]["ViewingListItem"];

/** Spec 2026-12-16 viewings, section 8: the applicant's own viewings in the active membership. */
export function MyViewings() {
  const { can, role } = useAuth();
  if (roleGroup(role) !== "applicant") return <Navigate to="/viewings" replace />;
  if (!can("viewings.view")) return <Forbidden />;
  return <MyViewingsBody />;
}

function Row({ v, onConfirm, onCancel, confirming }: { v: ViewingListItem; onConfirm: () => void; onCancel: () => void; confirming: boolean }) {
  const titleId = useId();
  return (
    <li aria-labelledby={titleId} className="flex flex-col gap-2 py-3 md:flex-row md:items-start">
      <div className="min-w-0 flex-1 space-y-1">
        <p id={titleId} className="truncate text-sm font-semibold text-navy">{v.headline}</p>
        <p className="text-xs text-body">{v.address}</p>
        <ViewingStatus status={v.status} audience="applicant" confirmed={v.applicant_confirmed} />
        {v.starts_at && v.status !== "cancelled" && <p className="text-sm text-navy">{bookedTime(v.starts_at, v.duration_minutes)}</p>}
        {v.status === "scheduled" && v.arrival_instructions && <p className="whitespace-pre-line text-xs text-body">{v.arrival_instructions}</p>}
        {v.cancel_reason && <p className="text-xs text-body">{APPLICANT_CANCEL_REASON_LABELS[v.cancel_reason]}</p>}
      </div>
      <div className="flex flex-col gap-2 md:flex-row">
        {v.can_confirm && (
          <Button aria-label={`Confirm I can attend the viewing of ${v.headline}`} loading={confirming} onClick={onConfirm}>Confirm I can attend</Button>
        )}
        {v.can_cancel && (
          <Button variant="destructive" aria-label={`Cancel the viewing of ${v.headline}`} onClick={onCancel}>Cancel viewing</Button>
        )}
      </div>
    </li>
  );
}

function MyViewingsBody() {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [toCancel, setToCancel] = useState<ViewingListItem | null>(null);
  const list = useCursorList<ViewingListItem>(["viewings", { mine: true }], async (cursor) =>
    unwrap(await api.GET("/api/v1/viewings", { params: { query: { cursor: cursor ?? undefined, limit: 25 } } })),
  );
  const done = async (message: string) => {
    await queryClient.invalidateQueries({ queryKey: ["viewings"] });
    toast.show(message);
  };
  const confirm = useMutation({
    mutationFn: async (id: string) =>
      unwrap(await api.POST("/api/v1/viewings/{viewing_id}/confirm", { params: { path: { viewing_id: id } } })),
    onSuccess: () => done("Viewing confirmed"),
    onError: (e) => toast.show(errorText(e, "Could not confirm the viewing"), "error"),
  });
  const cancel = useMutation({
    mutationFn: async (id: string) =>
      unwrap(
        await api.POST("/api/v1/viewings/{viewing_id}/cancel", {
          params: { path: { viewing_id: id } },
          body: { reason: "applicant_cancelled" },
        }),
      ),
    onSuccess: () => done("Viewing cancelled"),
    onError: (e) => toast.show(errorText(e, "Could not cancel the viewing"), "error"),
    onSettled: () => setToCancel(null),
  });
  return (
    <div className="space-y-4">
      <PageHeader title="My viewings" />
      {list.isLoading ? (
        <Spinner />
      ) : list.error ? (
        <EmptyState title="Couldn't load your viewings" text={errorText(list.error, "Please try again.")} />
      ) : list.items.length === 0 ? (
        <EmptyState title="You haven't asked to view any properties yet" text="Open a listing and choose Request a viewing to ask the agent or landlord for a time." />
      ) : (
        <Card>
          <ul className="divide-y divide-surface">
            {list.items.map((v) => (
              <Row
                key={v.id}
                v={v}
                confirming={confirm.isPending && confirm.variables === v.id}
                onConfirm={() => confirm.mutate(v.id)}
                onCancel={() => setToCancel(v)}
              />
            ))}
          </ul>
          {list.hasMore && (
            <Button variant="secondary" className="mt-3 w-full" loading={list.isLoadingMore} onClick={list.loadMore}>Load more</Button>
          )}
        </Card>
      )}
      <Dialog
        open={toCancel !== null}
        title="Cancel this viewing?"
        onClose={() => setToCancel(null)}
        actions={
          <>
            <Button variant="secondary" onClick={() => setToCancel(null)}>Keep it</Button>
            <Button variant="destructive" loading={cancel.isPending} onClick={() => toCancel && cancel.mutate(toCancel.id)}>Cancel viewing</Button>
          </>
        }
      >
        The agent or landlord will see that you cancelled. You can ask for another viewing while the listing is open.
      </Dialog>
    </div>
  );
}
```

`frontend/src/pages/viewings/labels.tsx` (create):
```tsx
import type { components } from "@/api/schema";
import { formatDateTime } from "@/lib/format";
import { Badge, type BadgeTone } from "@/ui";

type Status = components["schemas"]["ViewingOut"]["status"];
export type CancelReason = NonNullable<components["schemas"]["ViewingOut"]["cancel_reason"]>;
export type Audience = "applicant" | "staff";

export const DAY_PART_LABELS: Record<string, string> = { morning: "Morning", afternoon: "Afternoon", evening: "Evening" };

// Spec 2026-12-16 viewings, section 8: what the requester reads.
export const APPLICANT_CANCEL_REASON_LABELS: Record<CancelReason, string> = {
  applicant_cancelled: "You cancelled this viewing",
  no_longer_available: "The property is no longer available",
  no_suitable_time: "No suitable time could be found",
  listing_closed: "The listing has closed",
  other: "The agent or landlord cancelled this viewing",
};

// What the agency, owner and landlord read.
export const STAFF_CANCEL_REASON_LABELS: Record<CancelReason, string> = {
  applicant_cancelled: "Cancelled by the applicant",
  no_longer_available: "The property is no longer available",
  no_suitable_time: "No suitable time could be found",
  listing_closed: "The listing closed",
  other: "Other",
};

/** The reasons staff may choose when cancelling (listing_closed is set only by closing the listing). */
export const STAFF_CANCEL_CHOICES: CancelReason[] = ["no_longer_available", "no_suitable_time", "other"];

const LABELS: Record<Audience, Record<Status, [string, BadgeTone]>> = {
  applicant: {
    requested: ["Requested", "amber"],
    scheduled: ["Booked", "blue"],
    attended: ["Viewed", "green"],
    no_show: ["Missed", "gray"],
    cancelled: ["Cancelled", "gray"],
  },
  staff: {
    requested: ["Awaiting a time", "amber"],
    scheduled: ["Booked", "blue"],
    attended: ["Attended", "green"],
    no_show: ["No-show", "red"],
    cancelled: ["Cancelled", "gray"],
  },
};

export function viewingStatusLabel(status: Status, audience: Audience): string {
  return LABELS[audience][status][0];
}

/** The status badge, plus the confirmation badge on a booked viewing and "Outcome needed" for staff. */
export function ViewingStatus({
  status, audience, confirmed, outcomeNeeded = false,
}: { status: Status; audience: Audience; confirmed: boolean; outcomeNeeded?: boolean }) {
  const [text, tone] = LABELS[audience][status];
  let extra: [string, BadgeTone] | null = null;
  if (status === "scheduled" && audience === "staff" && outcomeNeeded) extra = ["Outcome needed", "red"];
  else if (status === "scheduled") extra = confirmed ? ["Confirmed", "green"] : [audience === "staff" ? "Not confirmed yet" : "Please confirm", "amber"];
  return (
    <span className="inline-flex flex-wrap gap-1">
      <Badge tone={tone}>{text}</Badge>
      {extra && <Badge tone={extra[1]}>{extra[0]}</Badge>}
    </span>
  );
}

/** "14 Jan 2027, 10:30 (30 minutes)". */
export function bookedTime(startsAt: string, minutes: number | null): string {
  return minutes ? `${formatDateTime(startsAt)} (${minutes} minutes)` : formatDateTime(startsAt);
}
```

`frontend/src/pages/viewings/validate.ts` (create):
```ts
import type { FieldErrors } from "@/api/errors";

export type PreferredRow = { key: string; date: string; part: string };
export type RequestValues = { fullName: string; times: PreferredRow[]; phone: string; message: string };

export const MAX_TIMES = 3;
const PHONE = /^\+?[0-9][0-9 ]*$/;

function addDays(iso: string, days: number): string {
  const [y, m, d] = iso.split("-").map(Number);
  const next = new Date(Date.UTC(y, m - 1, d + days));
  return next.toISOString().slice(0, 10);
}

export function lastPreferredDate(today: string): string {
  return addDays(today, 60);
}

/** The same limits as the API (spec 2026-12-16 viewings, section 7). */
export function validateRequest(v: RequestValues, today: string): FieldErrors {
  const errors: FieldErrors = {};
  if (!v.fullName.trim()) errors.full_name = "Enter your full name";
  const last = lastPreferredDate(today);
  const seen = new Set<string>();
  v.times.forEach((t, i) => {
    if (!t.date) errors[`preferred_times.${i}.date`] = "Choose a date";
    else if (t.date < today || t.date > last) errors[`preferred_times.${i}.date`] = "Choose a date from today to 60 days ahead";
    const key = `${t.date}|${t.part}`;
    if (t.date && seen.has(key)) errors[`preferred_times.${i}.part`] = "Each preferred time must be different";
    seen.add(key);
  });
  const phone = v.phone.trim();
  if (phone && (phone.length < 7 || phone.length > 20 || !PHONE.test(phone))) {
    errors.phone = "Enter a phone number using digits, spaces and an optional + at the start";
  }
  if (v.message.length > 1000) errors.message = "Keep your message to 1,000 characters";
  return errors;
}
```

`frontend/src/routes.tsx` (change):
```diff
diff --git a/frontend/src/routes.tsx b/frontend/src/routes.tsx
index 9afdfce..41bb113 100644
--- a/frontend/src/routes.tsx
+++ b/frontend/src/routes.tsx
@@ -22,6 +22,7 @@ import { PropertiesList } from "@/pages/properties/PropertiesList";
 import { PropertyEdit, PropertyNew } from "@/pages/properties/PropertyForm";
 import { PropertyDetail } from "@/pages/properties/PropertyDetail";
 import { MyTenancy } from "@/pages/tenancies/MyTenancy";
+import { MyViewings } from "@/pages/viewings/MyViewings";
 import { TenanciesList } from "@/pages/tenancies/TenanciesList";
 import { TenancyDetail } from "@/pages/tenancies/TenancyDetail";
 import { TenancyNew } from "@/pages/tenancies/TenancyNew";
@@ -110,6 +111,7 @@ function MainRoutes() {
         <Route path="/applications" element={<ApplicationsList />} />
         <Route path="/applications/:applicationId" element={<ApplicationDetail />} />
         <Route path="/my-applications" element={<MyApplications />} />
+        <Route path="/my-viewings" element={<MyViewings />} />
         <Route path="/start-workspace" element={<StartWorkspace />} />
         {COMING_SOON_ROUTES.map((r) => (
           <Route key={r.path} path={r.path} element={<ComingSoon title={r.title} />} />
```

- [ ] **Step 4: Run the tests and the gate**

Run (from `frontend/`): `export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH" && npm run lint && npm run typecheck && npm test`
Expected: PASS (318 tests).

- [ ] **Step 5: Commit**

```bash
git add frontend/src/layout/layout.test.tsx frontend/src/layout/nav.ts frontend/src/lib/format.test.ts frontend/src/lib/format.ts frontend/src/pages/apply/ApplyPage.tsx frontend/src/pages/apply/ViewingRequestCard.tsx frontend/src/pages/apply/viewing-request.test.tsx frontend/src/pages/viewings/MyViewings.tsx frontend/src/pages/viewings/labels.tsx frontend/src/pages/viewings/my-viewings.test.tsx frontend/src/pages/viewings/validate.test.ts frontend/src/pages/viewings/validate.ts frontend/src/routes.tsx frontend/src/test/fixtures.ts frontend/src/test/handlers.ts
git commit -m "feat(viewings): request card on the apply page and My viewings for applicants" \
  --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```

---

### Task F-2: Viewings list with badge, detail and dialogs, property card, application row, blocker text

**Depends on:** F-1.

**Files:**
- Create: `frontend/src/pages/viewings/ViewingDetail.tsx`, `frontend/src/pages/viewings/ViewingDialogs.tsx`, `frontend/src/pages/viewings/ViewingsBadge.tsx`, `frontend/src/pages/viewings/ViewingsCard.tsx`, `frontend/src/pages/viewings/ViewingsList.tsx`, `frontend/src/pages/viewings/viewings.test.tsx`
- Modify: `frontend/src/layout/AppLayout.tsx`, `frontend/src/layout/nav.ts`, `frontend/src/lib/format.test.ts`, `frontend/src/lib/format.ts`, `frontend/src/pages/applications/ApplicationDetail.tsx`, `frontend/src/pages/owner.test.tsx`, `frontend/src/pages/people/PersonPage.tsx`, `frontend/src/pages/properties/PropertyDetail.tsx`, `frontend/src/routes.tsx`

**Interfaces:**
- Consumes: F-1's labels, fixtures and handlers; paths `GET /api/v1/viewings`, `GET /api/v1/viewings/summary`, `GET /api/v1/viewings/{viewing_id}`, `POST .../schedule`, `.../cancel`, `.../outcome`; `ApplicationOut.viewing`; `PersonOut.erase_blockers` with `open_viewing`.
- Produces:
  - `londonToIso(date, time)` in `src/lib/format.ts`.
  - `ViewingsList()` and `viewingLines(item)`, `ViewingDetail()`, `ScheduleDialog`, `CancelDialog`, `OutcomeDialog`, `bookingErrors(date, time, now?)`, `ViewingsBadge()` and `SUMMARY_KEY`, `ViewingsCard({ propertyId })`; `viewingSummary(viewing)` in `ApplicationDetail.tsx`.
  - Routes `/viewings` and `/viewings/:viewingId`; `NavItem.badge?: "viewings"`; sidebar item "Viewings" (permission `viewings.manage`) for agency and owner.

What this task proves: agencies and owners have "Viewings" in the sidebar with the number needing attention; the list shows requests, bookings and "Outcome needed", and the filter sends `status` or `outcome_needed`; staff offer a time in UK time (sent with the London offset), with the API's booking rules checked first, and the page then offers "Move viewing"; staff cancel with a reason and an internal note; owners record the outcome once the time has passed, and never read "agency"; landlords read a viewing of their property with its internal note but no contact details and no actions, and cannot open the list; applicants opening `/viewings` go to My viewings and staff opening `/my-viewings` go to Viewings; the property page lists its viewings; the application shows "14 Jan 2027, 10:30 - Attended" with the note, or "No viewing"; the open-viewing blocker is explained on the person page.

- [ ] **Step 1: Write the failing tests**

`frontend/src/lib/format.test.ts` (change):
```diff
diff --git a/frontend/src/lib/format.test.ts b/frontend/src/lib/format.test.ts
index 9bab2ec..a26d0ee 100644
--- a/frontend/src/lib/format.test.ts
+++ b/frontend/src/lib/format.test.ts
@@ -1,4 +1,11 @@
-import { formatDate, formatDateTime, formatMoney, formatRent, formatTime, penceToPounds, poundsToPence, todayIso } from "./format";
+import { formatDate, formatDateTime, formatMoney, formatRent, formatTime, londonToIso, penceToPounds, poundsToPence, todayIso } from "./format";
+
+test("londonToIso adds the London offset of that day", () => {
+  expect(londonToIso("2027-01-14", "10:30")).toBe("2027-01-14T10:30:00+00:00");
+  expect(londonToIso("2027-06-14", "10:30")).toBe("2027-06-14T10:30:00+01:00");
+  expect(londonToIso("2027-03-28", "09:00")).toBe("2027-03-28T09:00:00+01:00"); // the day the clocks go forward
+  expect(new Date(londonToIso("2027-06-14", "10:30")).toISOString()).toBe("2027-06-14T09:30:00.000Z");
+});
 
 test("formatTime and formatDateTime show London wall-clock time", () => {
   expect(formatTime("2027-01-14T10:30:00Z")).toBe("10:30"); // GMT in winter
```

`frontend/src/pages/owner.test.tsx` (change):
```diff
diff --git a/frontend/src/pages/owner.test.tsx b/frontend/src/pages/owner.test.tsx
index 0a09914..69e89b7 100644
--- a/frontend/src/pages/owner.test.tsx
+++ b/frontend/src/pages/owner.test.tsx
@@ -33,7 +33,7 @@ test("owners get their own navigation, without Team", async () => {
   expect(await screen.findByRole("heading", { level: 1, name: /Emma/ })).toBeInTheDocument();
   const main = screen.getByRole("navigation", { name: "Main" });
   expect(within(main).getAllByRole("link").map((a) => a.textContent)).toEqual([
-    "Dashboard", "Properties", "Listings", "Applications", "Tenancies", "People", "Profile",
+    "Dashboard", "Properties", "Listings", "Applications", "Viewings", "Tenancies", "People", "Profile",
   ]);
   const tabs = screen.getByRole("navigation", { name: "Tabs" });
   expect(within(tabs).getAllByRole("link").map((a) => a.textContent)).toEqual(["Home", "Properties", "Applications", "Tenancies", "Profile"]);
```

`frontend/src/pages/viewings/viewings.test.tsx` (create):
```tsx
import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { londonToIso, todayIso } from "@/lib/format";
import { AppRoutes } from "@/routes";
import { applicationFixture, meFixture, personFixture, propertyFixture, viewingFixture, viewingListItem, type Role } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";
import { bookingErrors } from "./ViewingDialogs";

const LIST = [
  viewingListItem({ id: "v-new", requester_name: "Amelia Grant", address: "15 Alder Court, London E14 9XY" }),
  viewingListItem({
    id: "v-late",
    requester_name: "Noah Bennett",
    status: "scheduled",
    address: "15 Alder Court, London E14 9XY",
    starts_at: "2026-12-01T10:30:00Z",
    duration_minutes: 30,
    outcome_needed: true,
  }),
];

function signIn(role: Role) {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))));
}

function inDays(days: number): string {
  const d = new Date();
  d.setDate(d.getDate() + days);
  return todayIso(d);
}

function detail(viewing: ReturnType<typeof viewingFixture>) {
  server.use(http.get("*/api/v1/viewings/v-amelia", () => HttpResponse.json(viewing)));
}

test("the agency sidebar shows Viewings with what needs attention", async () => {
  signIn("agency_staff");
  server.use(http.get("*/api/v1/viewings/summary", () => HttpResponse.json({ awaiting_time: 2, outcome_needed: 1 })));
  renderWithProviders(<AppRoutes />, { route: "/home" });
  const main = await screen.findByRole("navigation", { name: "Main" });
  const link = within(main).getByRole("link", { name: /Viewings/ });
  expect(link).toHaveAttribute("href", "/viewings");
  expect(await within(link).findByLabelText("3 need attention")).toHaveTextContent("3");
});

test("the list orders by what needs doing and filters by status or outcome needed", async () => {
  signIn("agency_admin");
  const urls: string[] = [];
  server.use(
    http.get("*/api/v1/viewings", ({ request }) => {
      urls.push(new URL(request.url).search);
      return HttpResponse.json({ items: LIST, next_cursor: null });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/viewings" });
  expect(await screen.findByRole("heading", { level: 1, name: "Viewings" })).toBeInTheDocument();
  const first = await screen.findByRole("link", { name: /Amelia Grant/ });
  expect(first).toHaveAttribute("href", "/viewings/v-new");
  expect(within(first).getByText("Awaiting a time")).toBeInTheDocument();
  const late = screen.getByRole("link", { name: /Noah Bennett/ });
  expect(within(late).getByText("Outcome needed")).toBeInTheDocument();
  expect(within(late).getByText("15 Alder Court, London E14 9XY · 01 Dec 2026, 10:30 (30 minutes)")).toBeInTheDocument();

  await userEvent.selectOptions(screen.getByLabelText("Show"), "outcome_needed");
  await userEvent.selectOptions(screen.getByLabelText("Show"), "requested");
  await screen.findAllByRole("link", { name: /Amelia Grant/ });
  expect(urls).toEqual(["?limit=25", "?outcome_needed=true&limit=25", "?status=requested&limit=25"]);
});

test("staff offer a time, with the London offset and the API's booking rules", async () => {
  signIn("agency_staff");
  detail(viewingFixture());
  let body: unknown = null;
  server.use(
    http.post("*/api/v1/viewings/v-amelia/schedule", async ({ request }) => {
      body = await request.json();
      return HttpResponse.json(viewingFixture({ status: "scheduled", starts_at: londonToIso(inDays(5), "10:30"), duration_minutes: 45 }));
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/viewings/v-amelia" });
  expect(await screen.findByRole("heading", { level: 1, name: "Amelia Grant" })).toBeInTheDocument();
  const request = screen.getByRole("region", { name: "Request" });
  expect(within(request).getByText("14 Jan 2027, morning")).toBeInTheDocument();
  expect(within(request).getByText("amelia@example.test")).toBeInTheDocument();
  expect(within(request).getByText("Could I see it before work?")).toBeInTheDocument();

  await userEvent.click(screen.getByRole("button", { name: "Offer a time" }));
  const dialog = screen.getByRole("dialog", { name: "Offer a time" });
  await userEvent.click(within(dialog).getByRole("button", { name: "Book viewing" }));
  expect(within(dialog).getByLabelText("Date")).toHaveAccessibleDescription("Choose a date");
  fireEvent.change(within(dialog).getByLabelText("Date"), { target: { value: inDays(5) } });
  fireEvent.change(within(dialog).getByLabelText("Start time"), { target: { value: "10:30" } });
  await userEvent.selectOptions(within(dialog).getByLabelText("Length"), "45");
  await userEvent.type(within(dialog).getByLabelText("Arrival instructions (optional)"), "Ring flat 2");
  await userEvent.click(within(dialog).getByRole("button", { name: "Book viewing" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Viewing booked");
  expect(body).toEqual({ starts_at: londonToIso(inDays(5), "10:30"), duration_minutes: 45, arrival_instructions: "Ring flat 2" });
  expect(await screen.findByRole("button", { name: "Move viewing" })).toBeInTheDocument();
});

test("booking rules match the API", () => {
  const now = new Date("2027-01-10T12:00:00Z");
  expect(bookingErrors("", "10:00", now)).toEqual({ date: "Choose a date" });
  expect(bookingErrors("2027-01-11", "", now)).toEqual({ time: "Choose a start time" });
  expect(bookingErrors("2027-01-10", "11:59", now)).toEqual({ starts_at: "The viewing time must be in the future" });
  expect(bookingErrors("2027-04-11", "13:00", now)).toEqual({ starts_at: "The viewing must be within the next 90 days" });
  expect(bookingErrors("2027-01-11", "09:00", now)).toEqual({});
});

test("staff cancel with a reason and an internal note", async () => {
  signIn("agency_staff");
  detail(viewingFixture({ status: "scheduled", starts_at: "2027-01-14T10:30:00Z", duration_minutes: 30, applicant_confirmed_at: "2027-01-10T09:00:00Z" }));
  let body: unknown = null;
  server.use(
    http.post("*/api/v1/viewings/v-amelia/cancel", async ({ request }) => {
      body = await request.json();
      return HttpResponse.json(viewingFixture({ status: "cancelled", cancel_reason: "no_suitable_time", can_cancel: false, can_schedule: false }));
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/viewings/v-amelia" });
  const booking = await screen.findByRole("region", { name: "Booking" });
  expect(within(booking).getByText("14 Jan 2027, 10:30 (30 minutes)")).toBeInTheDocument();
  expect(within(booking).getByText("Confirmed")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Cancel viewing" }));
  const dialog = screen.getByRole("dialog", { name: "Cancel viewing" });
  await userEvent.selectOptions(within(dialog).getByLabelText("Reason"), "no_suitable_time");
  await userEvent.type(within(dialog).getByLabelText("Internal note (optional)"), "Only weekends");
  await userEvent.click(within(dialog).getByRole("button", { name: "Cancel viewing" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Viewing cancelled");
  expect(body).toEqual({ reason: "no_suitable_time", note: "Only weekends" });
  expect(await screen.findByText("No suitable time could be found")).toBeInTheDocument();
});

test("staff record the outcome once the time has passed", async () => {
  signIn("owner_landlord");
  detail(viewingFixture({ status: "scheduled", starts_at: "2026-12-01T10:30:00Z", duration_minutes: 30, can_record_outcome: true }));
  let body: unknown = null;
  server.use(
    http.post("*/api/v1/viewings/v-amelia/outcome", async ({ request }) => {
      body = await request.json();
      return HttpResponse.json(viewingFixture({ status: "no_show", starts_at: "2026-12-01T10:30:00Z", outcome_at: "2026-12-01T12:00:00Z", can_record_outcome: true, can_schedule: false, can_cancel: false }));
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/viewings/v-amelia" });
  expect(await screen.findByText("Outcome needed")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Record outcome" }));
  const dialog = screen.getByRole("dialog", { name: "Record outcome" });
  await userEvent.click(within(dialog).getByLabelText("No-show"));
  await userEvent.click(within(dialog).getByRole("button", { name: "Save outcome" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Outcome saved");
  expect(body).toEqual({ outcome: "no_show", note: null });
  expect(await screen.findByText("No-show")).toBeInTheDocument();
  expect(document.body.textContent).not.toMatch(/agency/i);
});

test("landlords read viewings of their properties but cannot act", async () => {
  signIn("landlord");
  detail(
    viewingFixture({
      status: "cancelled",
      requester: { name: "Amelia Grant", email: null, phone: null },
      staff_note: "Moved abroad",
      cancel_reason: "other",
      can_schedule: false,
      can_cancel: false,
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/viewings/v-amelia" });
  expect(await screen.findByRole("heading", { level: 1, name: "Amelia Grant" })).toBeInTheDocument();
  expect(screen.queryByRole("button")).toBeNull();
  expect(screen.getByText("Moved abroad")).toBeInTheDocument();
  expect(screen.queryByText("amelia@example.test")).toBeNull();
  expect(screen.getByRole("link", { name: "Back" })).toHaveAttribute("href", "/properties/p-alder");
});

test("the viewings list is for those who coordinate; applicants and staff are sent to their own page", async () => {
  signIn("landlord");
  const first = renderWithProviders(<AppRoutes />, { route: "/viewings" });
  expect(await screen.findByRole("heading", { name: "You don't have access to this page" })).toBeInTheDocument();
  first.unmount();
  signIn("applicant");
  const second = renderWithProviders(<AppRoutes />, { route: "/viewings" });
  expect(await screen.findByRole("heading", { level: 1, name: "My viewings" })).toBeInTheDocument();
  second.unmount();
  signIn("agency_staff");
  renderWithProviders(<AppRoutes />, { route: "/my-viewings" });
  expect(await screen.findByRole("heading", { level: 1, name: "Viewings" })).toBeInTheDocument();
});

test("the property page lists its viewings", async () => {
  signIn("landlord");
  const asked: string[] = [];
  server.use(
    http.get("*/api/v1/properties/p-riverside", () => HttpResponse.json(propertyFixture())),
    http.get("*/api/v1/viewings", ({ request }) => {
      asked.push(new URL(request.url).search);
      return HttpResponse.json({ items: [LIST[1]], next_cursor: null });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  const card = await screen.findByRole("region", { name: "Viewings" });
  const row = await within(card).findByRole("link", { name: /Noah Bennett/ });
  expect(row).toHaveAttribute("href", "/viewings/v-late");
  expect(within(card).queryByRole("link", { name: "View all viewings" })).toBeNull();
  expect(asked).toEqual(["?property_id=p-riverside&limit=5"]);
});

test("the application shows its viewing and the internal note", async () => {
  signIn("agency_staff");
  server.use(
    http.get("*/api/v1/applications/a-amelia", () =>
      HttpResponse.json(applicationFixture({ viewing: { starts_at: "2027-01-14T10:30:00Z", status: "attended", note: "Keen, asked about parking" } })),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/applications/a-amelia" });
  const summary = await screen.findByRole("region", { name: "Application" });
  expect(within(summary).getByText("14 Jan 2027, 10:30 - Attended")).toBeInTheDocument();
  expect(within(summary).getByText("Keen, asked about parking")).toBeInTheDocument();
});

test("an application without a viewing says so", async () => {
  signIn("agency_staff");
  server.use(http.get("*/api/v1/applications/a-amelia", () => HttpResponse.json(applicationFixture())));
  renderWithProviders(<AppRoutes />, { route: "/applications/a-amelia" });
  const summary = await screen.findByRole("region", { name: "Application" });
  expect(within(summary).getByText("No viewing")).toBeInTheDocument();
});

test("an open viewing is explained as an erasure blocker", async () => {
  signIn("agency_admin");
  server.use(
    http.get("*/api/v1/people/u-amelia", () => HttpResponse.json(personFixture({ can_erase: false, erase_blockers: ["open_viewing"] }))),
  );
  renderWithProviders(<AppRoutes />, { route: "/people/u-amelia" });
  const section = await screen.findByRole("region", { name: "Personal data" });
  expect(within(section).getByText("They have an open viewing. Cancel it first.")).toBeInTheDocument();
});
```

- [ ] **Step 2: Run the tests to verify they fail**

Run (from `frontend/`): `export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH" && npx vitest run src/pages/viewings/viewings.test.tsx src/lib/format.test.ts src/pages/owner.test.tsx`
Expected: FAIL: `./ViewingDialogs` and `londonToIso` do not exist; the owner navigation misses "Viewings".

- [ ] **Step 3: Add `londonToIso`, the list, detail, dialogs, badge and card, and wire the routes, sidebar, property page, application and person pages**

`frontend/src/layout/AppLayout.tsx` (change):
```diff
diff --git a/frontend/src/layout/AppLayout.tsx b/frontend/src/layout/AppLayout.tsx
index 939002d..41b939d 100644
--- a/frontend/src/layout/AppLayout.tsx
+++ b/frontend/src/layout/AppLayout.tsx
@@ -1,5 +1,6 @@
 import { NavLink, Outlet } from "react-router-dom";
 import { useAuth } from "@/auth/AuthProvider";
+import { ViewingsBadge } from "@/pages/viewings/ViewingsBadge";
 import { Icon } from "./Icon";
 import { MOBILE_TABS, ROLE_LABELS, SIDEBAR, initials, roleGroup } from "./nav";
 
@@ -27,6 +28,7 @@ export function AppLayout() {
             >
               <Icon name={item.icon} />
               {item.label}
+              {item.badge === "viewings" && <ViewingsBadge />}
             </NavLink>
           ))}
         </nav>
```

`frontend/src/layout/nav.ts` (change):
```diff
diff --git a/frontend/src/layout/nav.ts b/frontend/src/layout/nav.ts
index 4e025e6..c1fd2a3 100644
--- a/frontend/src/layout/nav.ts
+++ b/frontend/src/layout/nav.ts
@@ -1,7 +1,7 @@
 import type { IconName } from "./Icon";
 
 export type RoleGroup = "agency" | "owner" | "landlord" | "tenant" | "applicant";
-export type NavItem = { label: string; to: string; icon: IconName; permission?: string };
+export type NavItem = { label: string; to: string; icon: IconName; permission?: string; badge?: "viewings" };
 
 export const ROLE_LABELS: Record<string, string> = {
   agency_admin: "Agency admin",
@@ -72,6 +72,7 @@ export const SIDEBAR: Record<RoleGroup, NavItem[]> = {
     { label: "Properties", to: "/properties", icon: "building" },
     { label: "Agreements", to: "/agreements", icon: "file" },
     { label: "Applications", to: "/applications", icon: "users" },
+    { label: "Viewings", to: "/viewings", icon: "clip", permission: "viewings.manage", badge: "viewings" },
     { label: "Finance", to: "/finance", icon: "wallet" },
     { label: "Inspections", to: "/inspections", icon: "clip" },
     { label: "Issues and complaints", to: "/issues", icon: "alert" },
@@ -87,6 +88,7 @@ export const SIDEBAR: Record<RoleGroup, NavItem[]> = {
     { label: "Properties", to: "/properties", icon: "building" },
     { label: "Listings", to: "/listings", icon: "photo" },
     { label: "Applications", to: "/applications", icon: "users" },
+    { label: "Viewings", to: "/viewings", icon: "clip", permission: "viewings.manage", badge: "viewings" },
     { label: "Tenancies", to: "/tenancies", icon: "file" },
     { label: "People", to: "/people", icon: "team" },
     { label: "Profile", to: "/profile", icon: "user" },
```

`frontend/src/lib/format.ts` (change):
```diff
diff --git a/frontend/src/lib/format.ts b/frontend/src/lib/format.ts
index fedf53e..f738131 100644
--- a/frontend/src/lib/format.ts
+++ b/frontend/src/lib/format.ts
@@ -3,6 +3,9 @@ const WHOLE = new Intl.NumberFormat("en-GB", { style: "currency", currency: "GBP
 const WITH_PENCE = new Intl.NumberFormat("en-GB", { style: "currency", currency: "GBP", minimumFractionDigits: 2, maximumFractionDigits: 2 });
 const LONDON = new Intl.DateTimeFormat("en-GB", { timeZone: "Europe/London", year: "numeric", month: "2-digit", day: "2-digit" });
 const LONDON_TIME = new Intl.DateTimeFormat("en-GB", { timeZone: "Europe/London", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
+const LONDON_WALL = new Intl.DateTimeFormat("en-GB", {
+  timeZone: "Europe/London", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
+});
 const DATE_ONLY = /^(\d{4})-(\d{2})-(\d{2})$/;
 const POUNDS = /^(\d{1,9})(?:\.(\d{1,2}))?$/;
 const GROUPED = /^\d{1,3}(,\d{3})+$/;
@@ -50,6 +53,23 @@ export function formatDateTime(iso: string): string {
   return `${formatDate(iso)}, ${formatTime(iso)}`;
 }
 
+function londonOffsetMinutes(utcMillis: number): number {
+  const p = Object.fromEntries(LONDON_WALL.formatToParts(new Date(utcMillis)).map((x) => [x.type, x.value]));
+  const wall = Date.UTC(Number(p.year), Number(p.month) - 1, Number(p.day), Number(p.hour), Number(p.minute));
+  return Math.round((wall - utcMillis) / 60000);
+}
+
+/** A London date and wall-clock time as ISO 8601 with its offset: ("2027-06-14", "10:30") -> "2027-06-14T10:30:00+01:00". */
+export function londonToIso(date: string, time: string): string {
+  const [y, m, d] = date.split("-").map(Number);
+  const [h, min] = time.split(":").map(Number);
+  const wall = Date.UTC(y, m - 1, d, h, min);
+  const offset = londonOffsetMinutes(wall - londonOffsetMinutes(wall) * 60000);
+  const sign = offset < 0 ? "-" : "+";
+  const abs = Math.abs(offset);
+  return `${date}T${time}:00${sign}${String(Math.floor(abs / 60)).padStart(2, "0")}:${String(abs % 60).padStart(2, "0")}`;
+}
+
 /** Same ceilings as the API: rent per period £1,000,000, yearly income £100m. */
 export const MAX_RENT_PENCE = 100_000_000;
 export const MAX_INCOME_PENCE = 10_000_000_000;
```

`frontend/src/pages/applications/ApplicationDetail.tsx` (change):
```diff
diff --git a/frontend/src/pages/applications/ApplicationDetail.tsx b/frontend/src/pages/applications/ApplicationDetail.tsx
index 4a70a6c..6741d1c 100644
--- a/frontend/src/pages/applications/ApplicationDetail.tsx
+++ b/frontend/src/pages/applications/ApplicationDetail.tsx
@@ -6,7 +6,7 @@ import type { components } from "@/api/schema";
 import { unwrap } from "@/api/errors";
 import { useAuth } from "@/auth/AuthProvider";
 import { roleGroup } from "@/layout/nav";
-import { formatDate, formatMoney } from "@/lib/format";
+import { formatDate, formatDateTime, formatMoney } from "@/lib/format";
 import { EMPLOYMENT_STATUS_LABELS, PERSON_KIND_LABELS, label } from "@/lib/labels";
 import { Badge, Button, Card, KeyValue, LoadError, PageHeader, Spinner, StatusBadge } from "@/ui";
 import { Forbidden } from "../Forbidden";
@@ -57,6 +57,20 @@ function ApplicationDetailBody({ applicationId }: { applicationId: string }) {
   );
 }
 
+const VIEWING_STATUS: Record<NonNullable<ApplicationOut["viewing"]>["status"], string> = {
+  requested: "Requested",
+  scheduled: "Booked",
+  attended: "Attended",
+  no_show: "No-show",
+};
+
+/** Spec 2026-12-16 viewings, 4.5: "14 Jan 2027, 10:30 - Attended", "Requested" or "No viewing". */
+export function viewingSummary(viewing: ApplicationOut["viewing"]): string {
+  if (!viewing) return "No viewing";
+  if (!viewing.starts_at) return VIEWING_STATUS[viewing.status];
+  return `${formatDateTime(viewing.starts_at)} - ${VIEWING_STATUS[viewing.status]}`;
+}
+
 function ApplicationSummary({ application: a }: { application: ApplicationOut }) {
   return (
     <Card title="Application">
@@ -66,8 +80,15 @@ function ApplicationSummary({ application: a }: { application: ApplicationOut })
           { label: "Move-in date", value: formatDate(a.move_in_date) },
           { label: "Children", value: String(a.children_count) },
           { label: "Pets", value: a.has_pets ? `Yes${a.pets_detail ? ` - ${a.pets_detail}` : ""}` : "No" },
+          { label: "Viewing", value: viewingSummary(a.viewing) },
         ]}
       />
+      {a.viewing?.note && (
+        <div className="mt-3">
+          <p className="text-sm text-body">Viewing note</p>
+          <p className="whitespace-pre-line text-sm text-navy">{a.viewing.note}</p>
+        </div>
+      )}
       {a.message && (
         <div className="mt-3">
           <p className="text-sm text-body">Message</p>
```

`frontend/src/pages/people/PersonPage.tsx` (change):
```diff
diff --git a/frontend/src/pages/people/PersonPage.tsx b/frontend/src/pages/people/PersonPage.tsx
index c4e7dcf..9d70322 100644
--- a/frontend/src/pages/people/PersonPage.tsx
+++ b/frontend/src/pages/people/PersonPage.tsx
@@ -16,6 +16,7 @@ type PersonOut = components["schemas"]["PersonOut"];
 const BLOCKERS: Record<string, string> = {
   active_tenancy: "They have an active tenancy with your agency.",
   open_application: "They have an open application.",
+  open_viewing: "They have an open viewing. Cancel it first.",
   other_agency: "They have access to another agency.",
   staff_member: "They are a member of agency staff.",
   already_erased: "Their personal data has already been erased.",
```

`frontend/src/pages/properties/PropertyDetail.tsx` (change):
```diff
diff --git a/frontend/src/pages/properties/PropertyDetail.tsx b/frontend/src/pages/properties/PropertyDetail.tsx
index 550da13..05ebffd 100644
--- a/frontend/src/pages/properties/PropertyDetail.tsx
+++ b/frontend/src/pages/properties/PropertyDetail.tsx
@@ -12,6 +12,7 @@ import { ListingCard } from "../listings/ListingCard";
 import { ApprovalToggle } from "./ApprovalToggle";
 import { PropertyActions } from "./PropertyActions";
 import { TenanciesCard } from "../tenancies/TenanciesCard";
+import { ViewingsCard } from "../viewings/ViewingsCard";
 import { LandlordsCard } from "./LandlordsCard";
 import { PropertyAccessCard } from "./PropertyAccessCard";
 import { usePropertyQuery } from "./queries";
@@ -100,6 +101,7 @@ function PropertyDetailBody({ propertyId }: { propertyId: string }) {
         {p.can_set_approval && <ApprovalToggle property={p} />}
         {canAny("listings.manage", "listings.manage_own") && !p.archived_at && <ListingCard propertyId={p.id} />}
         {can("applications.view") && <ApplicationsCard propertyId={p.id} />}
+        {can("viewings.view") && <ViewingsCard propertyId={p.id} />}
         {showAccess && <PropertyAccessCard propertyId={p.id} />}
       </div>
     </div>
```

`frontend/src/pages/viewings/ViewingDetail.tsx` (create):
```tsx
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Navigate, useParams } from "react-router-dom";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { roleGroup } from "@/layout/nav";
import { formatDate, formatDateTime } from "@/lib/format";
import { Button, Card, KeyValue, LoadError, PageHeader, Spinner } from "@/ui";
import { Forbidden } from "../Forbidden";
import { DAY_PART_LABELS, STAFF_CANCEL_REASON_LABELS, ViewingStatus, bookedTime } from "./labels";
import { CancelDialog, OutcomeDialog, ScheduleDialog } from "./ViewingDialogs";

type ViewingOut = components["schemas"]["ViewingOut"];
type Open = "schedule" | "cancel" | "outcome" | null;

export function ViewingDetail() {
  const { viewingId = "" } = useParams();
  const { can, role } = useAuth();
  if (roleGroup(role) === "applicant") return <Navigate to="/my-viewings" replace />;
  if (!can("viewings.view")) return <Forbidden />;
  return <ViewingDetailBody viewingId={viewingId} />;
}

function ViewingDetailBody({ viewingId }: { viewingId: string }) {
  const { can } = useAuth();
  const [open, setOpen] = useState<Open>(null);
  const query = useQuery({
    queryKey: ["viewing", viewingId],
    queryFn: async () => unwrap(await api.GET("/api/v1/viewings/{viewing_id}", { params: { path: { viewing_id: viewingId } } })),
  });
  if (query.isPending) return <Spinner />;
  if (query.isError) return <LoadError error={query.error} thing="viewing" />;
  const v = query.data;
  const outcomeNeeded = v.status === "scheduled" && v.can_record_outcome;
  const actions = (
    <>
      {v.can_schedule && <Button onClick={() => setOpen("schedule")}>{v.status === "scheduled" ? "Move viewing" : "Offer a time"}</Button>}
      {v.can_record_outcome && <Button variant="secondary" onClick={() => setOpen("outcome")}>Record outcome</Button>}
      {v.can_cancel && <Button variant="destructive" onClick={() => setOpen("cancel")}>Cancel viewing</Button>}
    </>
  );
  return (
    <div className="space-y-4">
      <PageHeader
        back={can("viewings.manage") ? "/viewings" : `/properties/${v.property_id}`}
        title={v.requester.name}
        subtitle={`${v.headline} · ${v.address}`}
        actions={v.can_schedule || v.can_cancel || v.can_record_outcome ? actions : undefined}
      />
      <ViewingStatus status={v.status} audience="staff" confirmed={v.applicant_confirmed_at !== null} outcomeNeeded={outcomeNeeded} />
      <div className="grid gap-4 md:grid-cols-2">
        <RequestCard viewing={v} />
        <BookingCard viewing={v} />
      </div>
      {open === "schedule" && <ScheduleDialog viewing={v} onClose={() => setOpen(null)} />}
      {open === "cancel" && <CancelDialog viewing={v} onClose={() => setOpen(null)} />}
      {open === "outcome" && <OutcomeDialog viewing={v} onClose={() => setOpen(null)} />}
    </div>
  );
}

function RequestCard({ viewing: v }: { viewing: ViewingOut }) {
  return (
    <Card title="Request">
      <KeyValue
        rows={[
          { label: "Asked on", value: formatDate(v.created_at) },
          ...(v.requester.email ? [{ label: "Email", value: v.requester.email }] : []),
          ...(v.requester.phone ? [{ label: "Phone", value: v.requester.phone }] : []),
        ]}
      />
      <p className="mt-3 text-sm text-body">Preferred times</p>
      <ul className="text-sm font-semibold text-navy">
        {v.preferred_times.map((t) => (
          <li key={`${t.date}-${t.part}`}>{`${formatDate(t.date)}, ${DAY_PART_LABELS[t.part].toLowerCase()}`}</li>
        ))}
      </ul>
      {v.message && (
        <div className="mt-3">
          <p className="text-sm text-body">Message</p>
          <p className="whitespace-pre-line text-sm text-navy">{v.message}</p>
        </div>
      )}
    </Card>
  );
}

function BookingCard({ viewing: v }: { viewing: ViewingOut }) {
  const rows = [
    { label: "Time", value: v.starts_at ? bookedTime(v.starts_at, v.duration_minutes) : "Not booked yet" },
    ...(v.starts_at && v.status === "scheduled" ? [{ label: "Applicant", value: v.applicant_confirmed_at ? "Confirmed" : "Not confirmed yet" }] : []),
    ...(v.arrival_instructions ? [{ label: "Arrival instructions", value: v.arrival_instructions }] : []),
    ...(v.outcome_at ? [{ label: "Outcome recorded", value: formatDateTime(v.outcome_at) }] : []),
    ...(v.cancel_reason ? [{ label: "Cancelled", value: STAFF_CANCEL_REASON_LABELS[v.cancel_reason] }] : []),
  ];
  return (
    <Card title="Booking">
      <KeyValue rows={rows} />
      {v.staff_note && (
        <div className="mt-3">
          <p className="text-sm text-body">Internal note</p>
          <p className="whitespace-pre-line text-sm text-navy">{v.staff_note}</p>
        </div>
      )}
    </Card>
  );
}
```

`frontend/src/pages/viewings/ViewingDialogs.tsx` (create):
```tsx
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { fieldErrors, unwrap, type FieldErrors } from "@/api/errors";
import { londonToIso, todayIso } from "@/lib/format";
import { Button, DateField, Dialog, FormError, SelectField, TextArea, TextField, useToast } from "@/ui";
import { STAFF_CANCEL_CHOICES, STAFF_CANCEL_REASON_LABELS, type CancelReason } from "./labels";

type ViewingOut = components["schemas"]["ViewingOut"];
type Duration = 15 | 30 | 45 | 60;
const DURATIONS = [
  { value: "15", label: "15 minutes" },
  { value: "30", label: "30 minutes" },
  { value: "45", label: "45 minutes" },
  { value: "60", label: "60 minutes" },
];
const DAY_MS = 86_400_000;
const TIME = /^\d{2}:\d{2}$/;

function useSaved(viewing: ViewingOut, onClose: () => void) {
  const queryClient = useQueryClient();
  const toast = useToast();
  return async (updated: ViewingOut, message: string) => {
    queryClient.setQueryData(["viewing", viewing.id], updated);
    await queryClient.invalidateQueries({ queryKey: ["viewings"] });
    toast.show(message);
    onClose();
  };
}

/** The booking rules of the API (spec 7), checked before sending. */
export function bookingErrors(date: string, time: string, now: Date = new Date()): FieldErrors {
  if (!date) return { date: "Choose a date" };
  if (!TIME.test(time)) return { time: "Choose a start time" };
  const starts = new Date(londonToIso(date, time)).getTime();
  if (starts <= now.getTime()) return { starts_at: "The viewing time must be in the future" };
  if (starts > now.getTime() + 90 * DAY_MS) return { starts_at: "The viewing must be within the next 90 days" };
  return {};
}

export function ScheduleDialog({ viewing, onClose }: { viewing: ViewingOut; onClose: () => void }) {
  const moving = viewing.status === "scheduled";
  const saved = useSaved(viewing, onClose);
  const [date, setDate] = useState("");
  const [time, setTime] = useState("");
  const [duration, setDuration] = useState("30");
  const [instructions, setInstructions] = useState(viewing.arrival_instructions ?? "");
  const [clientErrors, setClientErrors] = useState<FieldErrors>({});
  const save = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/viewings/{viewing_id}/schedule", {
          params: { path: { viewing_id: viewing.id } },
          body: { starts_at: londonToIso(date, time), duration_minutes: Number(duration) as Duration, arrival_instructions: instructions.trim() || null },
        }),
      ),
    onSuccess: (updated) => saved(updated, moving ? "Viewing moved" : "Viewing booked"),
  });
  const errors = { ...fieldErrors(save.error), ...clientErrors };
  const submit = () => {
    const found = bookingErrors(date, time);
    setClientErrors(found);
    if (Object.keys(found).length === 0) save.mutate();
  };
  return (
    <Dialog
      open
      title={moving ? "Move viewing" : "Offer a time"}
      onClose={onClose}
      actions={
        <>
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button loading={save.isPending} onClick={submit}>{moving ? "Move viewing" : "Book viewing"}</Button>
        </>
      }
    >
      <div className="space-y-3">
        <p>Times are UK time (Europe/London).{moving ? " Moving the viewing asks the applicant to confirm again." : ""}</p>
        <DateField label="Date" name="date" value={date} min={todayIso()} onChange={setDate} error={errors.date} required />
        <TextField label="Start time" name="time" type="time" value={time} onChange={setTime} error={errors.time ?? errors.starts_at} required />
        <SelectField label="Length" name="duration_minutes" value={duration} onChange={setDuration} options={DURATIONS} />
        <TextArea label="Arrival instructions (optional)" name="arrival_instructions" value={instructions} onChange={setInstructions} maxLength={500} rows={2} hint="For example: Ring flat 2, the agent will meet you outside." error={errors.arrival_instructions} />
        <FormError error={save.error} fallback="Could not save the viewing. Please try again." />
      </div>
    </Dialog>
  );
}

export function CancelDialog({ viewing, onClose }: { viewing: ViewingOut; onClose: () => void }) {
  const saved = useSaved(viewing, onClose);
  const [reason, setReason] = useState<CancelReason>("no_longer_available");
  const [note, setNote] = useState("");
  const save = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/viewings/{viewing_id}/cancel", {
          params: { path: { viewing_id: viewing.id } },
          body: { reason, note: note.trim() || null },
        }),
      ),
    onSuccess: (updated) => saved(updated, "Viewing cancelled"),
  });
  return (
    <Dialog
      open
      title="Cancel viewing"
      onClose={onClose}
      actions={
        <>
          <Button variant="secondary" onClick={onClose}>Keep it</Button>
          <Button variant="destructive" loading={save.isPending} onClick={() => save.mutate()}>Cancel viewing</Button>
        </>
      }
    >
      <div className="space-y-3">
        <SelectField
          label="Reason"
          name="reason"
          value={reason}
          onChange={(v) => setReason(v as CancelReason)}
          options={STAFF_CANCEL_CHOICES.map((value) => ({ value, label: STAFF_CANCEL_REASON_LABELS[value] }))}
        />
        <TextArea label="Internal note (optional)" name="note" value={note} onChange={setNote} maxLength={1000} rows={2} hint="Never shown to the applicant." />
        <FormError error={save.error} fallback="Could not cancel the viewing. Please try again." />
      </div>
    </Dialog>
  );
}

export function OutcomeDialog({ viewing, onClose }: { viewing: ViewingOut; onClose: () => void }) {
  const saved = useSaved(viewing, onClose);
  const [outcome, setOutcome] = useState<"attended" | "no_show">(viewing.status === "no_show" ? "no_show" : "attended");
  const [note, setNote] = useState("");
  const save = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/viewings/{viewing_id}/outcome", {
          params: { path: { viewing_id: viewing.id } },
          body: { outcome, note: note.trim() || null },
        }),
      ),
    onSuccess: (updated) => saved(updated, "Outcome saved"),
  });
  return (
    <Dialog
      open
      title="Record outcome"
      onClose={onClose}
      actions={
        <>
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button loading={save.isPending} onClick={() => save.mutate()}>Save outcome</Button>
        </>
      }
    >
      <div className="space-y-3">
        <fieldset className="space-y-2">
          <legend className="text-sm font-semibold text-navy">Did they attend?</legend>
          {(["attended", "no_show"] as const).map((value) => (
            <label key={value} className="flex min-h-11 items-center gap-3 text-sm text-navy">
              <input type="radio" name="outcome" value={value} checked={outcome === value} onChange={() => setOutcome(value)} className="h-5 w-5" />
              {value === "attended" ? "Attended" : "No-show"}
            </label>
          ))}
        </fieldset>
        <TextArea label="Internal note (optional)" name="note" value={note} onChange={setNote} maxLength={1000} rows={2} hint="Never shown to the applicant." />
        <FormError error={save.error} fallback="Could not save the outcome. Please try again." />
      </div>
    </Dialog>
  );
}
```

`frontend/src/pages/viewings/ViewingsBadge.tsx` (create):
```tsx
import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";

export const SUMMARY_KEY = ["viewings", "summary"] as const;

/** Requests awaiting a time plus booked viewings that need an outcome (spec 2026-12-16 viewings, 8). */
export function ViewingsBadge() {
  const { can } = useAuth();
  const summary = useQuery({
    queryKey: SUMMARY_KEY,
    enabled: can("viewings.manage"),
    queryFn: async () => unwrap(await api.GET("/api/v1/viewings/summary")),
  });
  const count = summary.data ? summary.data.awaiting_time + summary.data.outcome_needed : 0;
  if (count === 0) return null;
  return (
    <span className="ml-auto rounded-full bg-primary px-2 py-0.5 text-xs font-bold text-white" aria-label={`${count} need attention`}>
      {count}
    </span>
  );
}
```

`frontend/src/pages/viewings/ViewingsCard.tsx` (create):
```tsx
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "@/api/client";
import { errorText, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { Card, LinkRow } from "@/ui";
import { ViewingStatus } from "./labels";
import { viewingLines } from "./ViewingsList";

/** Open and recent viewings of a property's listings, on the property page (read only for landlords). */
export function ViewingsCard({ propertyId }: { propertyId: string }) {
  const { can } = useAuth();
  const query = useQuery({
    queryKey: ["viewings", { propertyId }],
    queryFn: async () => unwrap(await api.GET("/api/v1/viewings", { params: { query: { property_id: propertyId, limit: 5 } } })),
  });
  return (
    <Card title="Viewings">
      {query.isPending ? (
        <p className="text-sm text-body">Loading viewings</p>
      ) : query.isError ? (
        <p className="text-sm text-body">{errorText(query.error, "Couldn't load viewings.")}</p>
      ) : query.data.items.length === 0 ? (
        <p className="text-sm text-body">No viewings yet. Requests appear here when people ask to view the listing.</p>
      ) : (
        <ul className="divide-y divide-surface">
          {query.data.items.map((v) => (
            <li key={v.id}>
              <LinkRow
                to={`/viewings/${v.id}`}
                icon="clip"
                title={v.requester_name}
                lines={viewingLines(v).slice(1)}
                badge={<ViewingStatus status={v.status} audience="staff" confirmed={v.applicant_confirmed} outcomeNeeded={v.outcome_needed} />}
              />
            </li>
          ))}
        </ul>
      )}
      {can("viewings.manage") && (
        <Link to="/viewings" className="mt-3 inline-flex h-11 items-center text-sm font-semibold text-primary">View all viewings</Link>
      )}
    </Card>
  );
}
```

`frontend/src/pages/viewings/ViewingsList.tsx` (create):
```tsx
import { Navigate, useSearchParams } from "react-router-dom";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { errorText, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { roleGroup } from "@/layout/nav";
import { formatDate } from "@/lib/format";
import { useCursorList } from "@/lib/useCursorList";
import { Button, Card, EmptyState, LinkRow, PageHeader, SelectField, Spinner } from "@/ui";
import { Forbidden } from "../Forbidden";
import { ViewingStatus, bookedTime } from "./labels";

type ViewingListItem = components["schemas"]["ViewingListItem"];
type Status = ViewingListItem["status"];

// "outcome_needed" is a filter of its own; the rest are statuses.
const FILTER_OPTIONS = [
  { value: "", label: "All viewings" },
  { value: "requested", label: "Awaiting a time" },
  { value: "scheduled", label: "Booked" },
  { value: "outcome_needed", label: "Outcome needed" },
  { value: "attended", label: "Attended" },
  { value: "no_show", label: "No-show" },
  { value: "cancelled", label: "Cancelled" },
];

export function ViewingsList() {
  const { can, role } = useAuth();
  if (roleGroup(role) === "applicant") return <Navigate to="/my-viewings" replace />;
  if (!can("viewings.manage")) return <Forbidden />;
  return <ViewingsListBody />;
}

export function viewingLines(v: ViewingListItem): string[] {
  const when = v.starts_at && v.status !== "requested" ? bookedTime(v.starts_at, v.duration_minutes) : `Asked ${formatDate(v.created_at)}`;
  return [v.headline, `${v.address} · ${when}`];
}

function ViewingsListBody() {
  const [params, setParams] = useSearchParams();
  const filter = params.get("filter") ?? "";
  const setFilter = (value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set("filter", value);
    else next.delete("filter");
    setParams(next, { replace: true });
  };
  const list = useCursorList<ViewingListItem>(["viewings", { filter }], async (cursor) =>
    unwrap(
      await api.GET("/api/v1/viewings", {
        params: {
          query: {
            status: filter && filter !== "outcome_needed" ? (filter as Status) : undefined,
            outcome_needed: filter === "outcome_needed" ? true : undefined,
            cursor: cursor ?? undefined,
            limit: 25,
          },
        },
      }),
    ),
  );
  return (
    <div className="space-y-4">
      <PageHeader title="Viewings" subtitle="Requests awaiting a time come first, then booked viewings by time." />
      <div className="md:w-1/2">
        <SelectField label="Show" name="filter" value={filter} onChange={setFilter} options={FILTER_OPTIONS} />
      </div>
      {list.isLoading ? (
        <Spinner />
      ) : list.error && list.items.length === 0 ? (
        <EmptyState title="Couldn't load viewings" text={errorText(list.error, "Please try again.")} />
      ) : list.items.length === 0 ? (
        <EmptyState title="No viewings here" text="Viewing requests appear here when people ask to view a published listing." />
      ) : (
        <Card className="p-2 md:p-3">
          <ul className="divide-y divide-surface">
            {list.items.map((v) => (
              <li key={v.id}>
                <LinkRow
                  to={`/viewings/${v.id}`}
                  icon="clip"
                  title={v.requester_name}
                  lines={viewingLines(v)}
                  badge={<ViewingStatus status={v.status} audience="staff" confirmed={v.applicant_confirmed} outcomeNeeded={v.outcome_needed} />}
                />
              </li>
            ))}
          </ul>
          {list.hasMore && (
            <Button variant="secondary" className="mt-3 w-full" loading={list.isLoadingMore} onClick={list.loadMore}>
              Load more
            </Button>
          )}
        </Card>
      )}
    </div>
  );
}
```

`frontend/src/routes.tsx` (change):
```diff
diff --git a/frontend/src/routes.tsx b/frontend/src/routes.tsx
index 41bb113..ec2c219 100644
--- a/frontend/src/routes.tsx
+++ b/frontend/src/routes.tsx
@@ -23,6 +23,8 @@ import { PropertyEdit, PropertyNew } from "@/pages/properties/PropertyForm";
 import { PropertyDetail } from "@/pages/properties/PropertyDetail";
 import { MyTenancy } from "@/pages/tenancies/MyTenancy";
 import { MyViewings } from "@/pages/viewings/MyViewings";
+import { ViewingDetail } from "@/pages/viewings/ViewingDetail";
+import { ViewingsList } from "@/pages/viewings/ViewingsList";
 import { TenanciesList } from "@/pages/tenancies/TenanciesList";
 import { TenancyDetail } from "@/pages/tenancies/TenancyDetail";
 import { TenancyNew } from "@/pages/tenancies/TenancyNew";
@@ -112,6 +114,8 @@ function MainRoutes() {
         <Route path="/applications/:applicationId" element={<ApplicationDetail />} />
         <Route path="/my-applications" element={<MyApplications />} />
         <Route path="/my-viewings" element={<MyViewings />} />
+        <Route path="/viewings" element={<ViewingsList />} />
+        <Route path="/viewings/:viewingId" element={<ViewingDetail />} />
         <Route path="/start-workspace" element={<StartWorkspace />} />
         {COMING_SOON_ROUTES.map((r) => (
           <Route key={r.path} path={r.path} element={<ComingSoon title={r.title} />} />
```

- [ ] **Step 4: Run the tests and the gate**

Run (from `frontend/`): `export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH" && npm run lint && npm run typecheck && npm test && npm run build`
Expected: PASS (331 tests); the build succeeds.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/layout/AppLayout.tsx frontend/src/layout/nav.ts frontend/src/lib/format.test.ts frontend/src/lib/format.ts frontend/src/pages/applications/ApplicationDetail.tsx frontend/src/pages/owner.test.tsx frontend/src/pages/people/PersonPage.tsx frontend/src/pages/properties/PropertyDetail.tsx frontend/src/pages/viewings/ViewingDetail.tsx frontend/src/pages/viewings/ViewingDialogs.tsx frontend/src/pages/viewings/ViewingsBadge.tsx frontend/src/pages/viewings/ViewingsCard.tsx frontend/src/pages/viewings/ViewingsList.tsx frontend/src/pages/viewings/viewings.test.tsx frontend/src/routes.tsx
git commit -m "feat(viewings): Viewings list with badge, viewing detail and dialogs, property card and application row" \
  --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```

---
