# Inspections (Sub-project 8b-1) Part 03: Frontend

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Read `2026-12-17-inspections-00-overview.md` first: its Global Constraints, owner decisions, plan-writer notes and shared contracts apply to every task here.

**Spec:** `docs/superpowers/specs/2026-12-17-inspections-design.md` (binding).

### Task F-1: Inspections list, schedule and request forms, navigation

`/inspections` replaces the coming-soon page: tabs per role through `?tab=` (managing side: Upcoming, Overdue, Awaiting report, Requests, All; landlords: Upcoming, Overdue, To acknowledge, Requests, All; tenants: Upcoming and Reports), filters for purpose, status and property, and the "Properties due an inspection" card. `/inspections/new` serves the schedule form (property search, tenancy required for check-in and check-out, purpose, date and optional window, message to the tenants prefilled from the last one, the reminder that the app records a proposal only; a past date turns it into "Record an inspection that has already taken place"), `?request=` (schedule a landlord's request) and the landlord request form with its confirmation. The menus gain Inspections (`inspections.view`), the owner sidebar gains it after Agreements.

**Files:**

- Modify: `frontend/src/layout/nav.ts`
- Create: `frontend/src/pages/inspections/InspectionNew.tsx`
- Create: `frontend/src/pages/inspections/InspectionsList.tsx`
- Create: `frontend/src/pages/inspections/inspections.test.tsx`
- Create: `frontend/src/pages/inspections/labels.ts`
- Create: `frontend/src/pages/inspections/queries.ts`
- Modify: `frontend/src/pages/owner.test.tsx`
- Modify: `frontend/src/routes.tsx`
- Modify: `frontend/src/test/fixtures.ts`
- Modify: `frontend/src/test/handlers.ts`

**Interfaces:**

- `src/pages/inspections/labels.ts`: `MAX_MESSAGE`, `MAX_NOTE`, `MAX_LABEL`, `MAX_COMMENT`, `STATUSES`, `PURPOSES`, `REPLIES`, `SEVERITIES`, `CONDITIONS`, `TENANT_PRESENT`, `purposeText`, `hhmm`, `visitText`, `agentWord(selfManaged, start)`, `statusLabel`.
- `queries.ts`: `InspectionItem`, `Inspection`, `InspectionUpdate`, `InspectionBucket`, `INSPECTIONS_KEY`, `inspectionKey(id)`, `useRefreshInspections()`.
- `InspectionsList.tsx`: `InspectionsList`, `InspectionRow`, `InspectionStatusBadge`, `inspectionLines`; `InspectionNew.tsx`: `InspectionNew`, `VisitFields`, `visitProblems`, `windowProblem`, `NOTICE_NOTE`, `MESSAGE_HINT`.
- `src/test/fixtures.ts`: inspection permissions per role, `inspectionItemFixture`, `inspectionFixture`; `handlers.ts` defaults for `/inspections`, `/inspections/due-properties`, `/inspections/last-message`.

- [ ] **Step 1: Write the tests**

New file `frontend/src/pages/inspections/inspections.test.tsx`:

````tsx
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { PROPERTY_LIST, TENANCY_LIST, inspectionFixture, inspectionItemFixture, meFixture, type Role } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

function signIn(role: Role) {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))));
}

const FUTURE = "2099-01-20";
const PAST = "2020-01-06";

test("the managing side sees its tabs, rows, filters and the properties due an inspection", async () => {
  signIn("agency_staff");
  const asked: URLSearchParams[] = [];
  server.use(
    http.get("*/api/v1/properties", () => HttpResponse.json({ items: PROPERTY_LIST, next_cursor: null })),
    http.get("*/api/v1/inspections", ({ request }) => {
      asked.push(new URL(request.url).searchParams);
      return HttpResponse.json({ items: [inspectionItemFixture({ latest_version: 2, tenant_response: "suits" })], next_cursor: null });
    }),
    http.get("*/api/v1/inspections/due-properties", () =>
      HttpResponse.json({ items: [{ property_id: "p-alder", address: "15 Alder Court, London E14 9XY", next_due_on: "2027-01-02" }], next_cursor: null }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/inspections" });
  const row = await screen.findByRole("link", { name: /INS-00001 · Routine inspection/ });
  expect(within(row).getByText("Scheduled")).toBeInTheDocument();
  expect(within(row).getByText("20 Jan 2027, 10:00 to 12:00 · Report v2 · Tenant: This time suits me")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Schedule an inspection" })).toHaveAttribute("href", "/inspections/new");
  const tabs = screen.getByRole("navigation", { name: "Inspection lists" });
  expect(within(tabs).getAllByRole("button").map((b) => b.textContent)).toEqual(["Upcoming", "Overdue", "Awaiting report", "Requests", "All"]);
  expect(asked[0].get("bucket")).toBe("upcoming");
  await userEvent.click(within(tabs).getByRole("button", { name: "Overdue" }));
  await vi.waitFor(() => expect(asked.at(-1)?.get("bucket")).toBe("overdue"));
  expect(await screen.findByText("15 Alder Court, London E14 9XY: inspection due since 02 Jan 2027")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Schedule" })).toHaveAttribute("href", "/inspections/new?property=p-alder");
  await userEvent.click(within(tabs).getByRole("button", { name: "All" }));
  await vi.waitFor(() => expect(asked.at(-1)?.has("bucket")).toBe(false));
  await userEvent.selectOptions(screen.getByLabelText("Status"), "missed");
  await vi.waitFor(() => expect(asked.at(-1)?.get("status")).toBe("missed"));
  await userEvent.selectOptions(screen.getByLabelText("Purpose"), "check_in");
  await vi.waitFor(() => expect(asked.at(-1)?.get("purpose")).toBe("check_in"));
});

test("landlords request and tenants see their two lists without filters or replies", async () => {
  signIn("landlord");
  const { unmount } = renderWithProviders(<AppRoutes />, { route: "/inspections" });
  expect(await screen.findByText("No inspections yet")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Request an inspection" })).toBeInTheDocument();
  const tabs = screen.getByRole("navigation", { name: "Inspection lists" });
  expect(within(tabs).getAllByRole("button").map((b) => b.textContent)).toEqual(["Upcoming", "Overdue", "To acknowledge", "Requests", "All"]);
  unmount();

  signIn("tenant");
  const asked: URLSearchParams[] = [];
  server.use(
    http.get("*/api/v1/inspections", ({ request }) => {
      asked.push(new URL(request.url).searchParams);
      return HttpResponse.json({ items: [inspectionItemFixture({ tenant_response: "suits" })], next_cursor: null });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/inspections" });
  const row = await screen.findByRole("link", { name: /INS-00001/ });
  expect(within(row).getByText("20 Jan 2027, 10:00 to 12:00")).toBeInTheDocument();
  expect(screen.queryByLabelText("Purpose")).toBeNull();
  expect(screen.queryByRole("link", { name: /an inspection/ })).toBeNull();
  const tenantTabs = screen.getByRole("navigation", { name: "Inspection lists" });
  await userEvent.click(within(tenantTabs).getByRole("button", { name: "Reports" }));
  await vi.waitFor(() => expect(asked.at(-1)?.get("status")).toBe("completed"));
});

test("people without inspections.view are refused and the menus follow the permission", async () => {
  signIn("applicant");
  const { unmount } = renderWithProviders(<AppRoutes />, { route: "/inspections" });
  expect(await screen.findByRole("heading", { name: "You don't have access to this page" })).toBeInTheDocument();
  unmount();
  signIn("owner_landlord");
  renderWithProviders(<AppRoutes />, { route: "/home" });
  const main = await screen.findByRole("navigation", { name: "Main" });
  const labels = within(main).getAllByRole("link").map((a) => a.textContent);
  expect(labels.indexOf("Inspections")).toBe(labels.indexOf("Agreements") + 1);
  expect(within(main).getByRole("link", { name: "Inspections" })).toHaveAttribute("href", "/inspections");
});

test("the managing side proposes a visit with the last message prefilled and the checks of the form", async () => {
  signIn("agency_admin");
  let sent: unknown = null;
  server.use(
    http.get("*/api/v1/properties", () => HttpResponse.json({ items: PROPERTY_LIST, next_cursor: null })),
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: TENANCY_LIST, next_cursor: null })),
    http.get("*/api/v1/inspections/last-message", () => HttpResponse.json({ notice_message: "Ring the bell twice." })),
    http.post("*/api/v1/inspections", async ({ request }) => {
      sent = await request.json();
      return HttpResponse.json(inspectionFixture({ id: "ins-new" }), { status: 201 });
    }),
  );
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/inspections/new" });
  expect(await screen.findByRole("heading", { name: "Schedule an inspection" })).toBeInTheDocument();
  expect(await screen.findByDisplayValue("Ring the bell twice.")).toBeInTheDocument();
  expect(screen.getByText("Include any notice or access details you need to give. The app does not add any legal wording.")).toBeInTheDocument();
  expect(screen.getByRole("note")).toHaveTextContent("The app does not check notice periods or give anyone a right of entry.");
  await user.selectOptions(screen.getByLabelText("Purpose"), "check_in");
  expect(screen.getByLabelText("Allow tenants to comment on reports")).toBeChecked(); // on for check-in (D14)
  await user.type(screen.getByLabelText("From (optional)"), "10:00");
  await user.click(screen.getByRole("button", { name: "Propose visit" }));
  expect(await screen.findByText("Choose a property")).toBeInTheDocument();
  expect(screen.getByText("Choose an active tenancy for this inspection")).toBeInTheDocument();
  expect(screen.getByText("Choose a date")).toBeInTheDocument();
  expect(screen.getByText("Enter both times, with the end after the start")).toBeInTheDocument();
  await user.selectOptions(screen.getByLabelText("Property"), "p-riverside");
  await user.selectOptions(await screen.findByLabelText("Tenancy"), "t-riverside");
  await user.type(screen.getByLabelText("To (optional)"), "12:00");
  await user.type(screen.getByLabelText("Date"), FUTURE);
  await user.click(screen.getByRole("button", { name: "Propose visit" }));
  await vi.waitFor(() => expect(sent).not.toBeNull());
  expect(sent).toEqual({
    property_id: "p-riverside",
    tenancy_id: "t-riverside",
    purpose: "check_in",
    purpose_label: "",
    planned_on: FUTURE,
    time_from: "10:00",
    time_to: "12:00",
    notice_message: "Ring the bell twice.",
    tenant_comments_enabled: true,
    request_note: "",
  });
});

test("a past date records an inspection that already took place without a message", async () => {
  signIn("agency_staff");
  let sent: Record<string, unknown> | null = null;
  server.use(
    http.get("*/api/v1/properties", () => HttpResponse.json({ items: PROPERTY_LIST, next_cursor: null })),
    http.post("*/api/v1/inspections", async ({ request }) => {
      sent = (await request.json()) as Record<string, unknown>;
      return HttpResponse.json(inspectionFixture({ id: "ins-past", status: "completed" }), { status: 201 });
    }),
  );
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/inspections/new?property=p-riverside" });
  await user.type(await screen.findByLabelText("Date"), PAST);
  expect(screen.getByRole("heading", { name: "Record an inspection that has already taken place" })).toBeInTheDocument();
  expect(screen.queryByLabelText("Message to the tenants")).toBeNull();
  expect(screen.getByText("Tenants are not notified about a past visit.")).toBeInTheDocument();
  await user.selectOptions(screen.getByLabelText("Purpose"), "other");
  await user.click(screen.getByRole("button", { name: "Record inspection" }));
  expect(await screen.findByText("Say what this inspection is for in up to 80 characters")).toBeInTheDocument();
  await user.type(screen.getByLabelText("What is it for?"), "Insurance survey");
  await user.click(screen.getByRole("button", { name: "Record inspection" }));
  await vi.waitFor(() => expect(sent).not.toBeNull());
  expect(sent).toMatchObject({ property_id: "p-riverside", purpose: "other", purpose_label: "Insurance survey", planned_on: PAST, notice_message: "" });
});

test("a landlord requests an inspection and sees the confirmation", async () => {
  signIn("landlord");
  let sent: unknown = null;
  server.use(
    http.get("*/api/v1/properties", () => HttpResponse.json({ items: PROPERTY_LIST, next_cursor: null })),
    http.post("*/api/v1/inspections", async ({ request }) => {
      sent = await request.json();
      return HttpResponse.json(inspectionFixture({ id: "ins-req", reference: "INS-00002", status: "requested", level: "landlord" }), { status: 201 });
    }),
  );
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/inspections/new" });
  expect(await screen.findByRole("heading", { name: "Request an inspection" })).toBeInTheDocument();
  expect(screen.getByRole("note")).toHaveTextContent("Your agent will arrange the visit and contact the tenants.");
  await user.click(screen.getByRole("button", { name: "Send request" }));
  expect(await screen.findByText("Choose a property")).toBeInTheDocument();
  await user.selectOptions(screen.getByLabelText("Property"), "p-riverside");
  await user.type(screen.getByLabelText("Note for your agent (optional)"), "Damp in the bathroom");
  await user.click(screen.getByRole("button", { name: "Send request" }));
  expect(await screen.findByRole("heading", { name: "Request INS-00002 sent" })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "View request" })).toHaveAttribute("href", "/inspections/ins-req");
  expect(sent).toEqual({
    property_id: "p-riverside",
    purpose: "routine",
    purpose_label: "",
    preferred_on: null,
    request_note: "Damp in the bathroom",
    notice_message: "",
  });
});

test("scheduling a request starts from the preferred date", async () => {
  signIn("agency_staff");
  let sent: unknown = null;
  const requested = inspectionFixture({
    id: "ins-req",
    status: "requested",
    planned_on: null,
    time_from: null,
    time_to: null,
    request: { requested_by_name: "James Anderson", requested_by_me: false, preferred_on: FUTURE, note: "Damp" },
  });
  server.use(
    http.get("*/api/v1/inspections/:id", () => HttpResponse.json(requested)),
    http.get("*/api/v1/inspections/:id/updates", () => HttpResponse.json({ items: [], next_cursor: null })),
    http.post("*/api/v1/inspections/:id/schedule", async ({ request }) => {
      sent = await request.json();
      return HttpResponse.json(inspectionFixture({ id: "ins-req" }));
    }),
  );
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/inspections/new?request=ins-req" });
  expect(await screen.findByRole("heading", { name: "Schedule requested inspection" })).toBeInTheDocument();
  expect(screen.getByText(/Requested by James Anderson, preferred date 20 Jan 2099/)).toBeInTheDocument();
  expect(screen.getByLabelText("Date")).toHaveValue(FUTURE);
  await user.type(screen.getByLabelText("Message to the tenants"), "Ten o'clock");
  await user.click(screen.getByRole("button", { name: "Propose visit" }));
  await vi.waitFor(() => expect(sent).toEqual({ planned_on: FUTURE, time_from: null, time_to: null, notice_message: "Ten o'clock" }));
});
````

Diff for `frontend/src/pages/owner.test.tsx`:

````diff
diff --git a/frontend/src/pages/owner.test.tsx b/frontend/src/pages/owner.test.tsx
index b1762a2..fef73a0 100644
--- a/frontend/src/pages/owner.test.tsx
+++ b/frontend/src/pages/owner.test.tsx
@@ -33,7 +33,7 @@ test("owners get their own navigation, without Team", async () => {
   expect(await screen.findByRole("heading", { level: 1, name: /Emma/ })).toBeInTheDocument();
   const main = screen.getByRole("navigation", { name: "Main" });
   expect(within(main).getAllByRole("link").map((a) => a.textContent)).toEqual([
-    "Dashboard", "Properties", "Listings", "Applications", "Viewings", "Tenancies", "Agreements", "Issues", "Complaints", "Messages", "People", "Profile",
+    "Dashboard", "Properties", "Listings", "Applications", "Viewings", "Tenancies", "Agreements", "Inspections", "Issues", "Complaints", "Messages", "People", "Profile",
   ]);
   const tabs = screen.getByRole("navigation", { name: "Tabs" });
   expect(within(tabs).getAllByRole("link").map((a) => a.textContent)).toEqual(["Home", "Properties", "Applications", "Tenancies", "Profile"]);
````

Diff for `frontend/src/test/fixtures.ts`:

````diff
diff --git a/frontend/src/test/fixtures.ts b/frontend/src/test/fixtures.ts
index d0a6bf8..aab599b 100644
--- a/frontend/src/test/fixtures.ts
+++ b/frontend/src/test/fixtures.ts
@@ -10,6 +10,7 @@ const AGENCY_PERMS = [
   "profile.view", "properties.manage", "properties.view", "staff.view", "tenancies.manage", "tenancies.view",
   "viewings.manage", "viewings.view", "messages.manage", "messages.use",
   "issues.view", "issues.update", "issues.manage", "complaints.view", "complaints.manage",
+  "inspections.view", "inspections.manage",
 ];
 
 const ADMIN_PERMS = [...AGENCY_PERMS, "audit.view", "personal_data.erase", "staff.invite", "staff.remove"].sort();
@@ -26,10 +27,12 @@ const PERMS: Record<Role, string[]> = {
     "applications.decide", "applications.view", "listings.manage_own", "profile.view", "properties.manage_own",
     "properties.set_approval", "properties.view", "tenancies.view", "viewings.view", "messages.use",
     "issues.view", "issues.update", "complaints.view",
+    "inspections.view", "inspections.request", "inspections.respond",
   ],
   tenant: [
     "agreements.sign", "agreements.view", "profile.view", "tenancies.view", "messages.use",
     "issues.view", "issues.report", "complaints.view", "complaints.raise",
+    "inspections.view", "inspections.respond",
   ],
   applicant: ["agreements.sign", "agreements.view", "applications.apply", "applications.view", "profile.view", "viewings.request", "viewings.view", "messages.use"],
 };
@@ -803,3 +806,54 @@ export function complaintUpdateFixture(overrides: Partial<Schemas["ComplaintUpda
     ...overrides,
   };
 }
+
+// ---- Inspections (8b) ----
+export function inspectionItemFixture(overrides: Partial<Schemas["InspectionListItem"]> = {}): Schemas["InspectionListItem"] {
+  return {
+    id: "ins-1",
+    reference: "INS-00001",
+    purpose: "routine",
+    purpose_label: "",
+    status: "scheduled",
+    property_id: "p-riverside",
+    address: "24 Riverside Apartments, London E14 2AB",
+    tenancy_id: "t-riverside",
+    planned_on: "2027-01-20",
+    time_from: "10:00:00",
+    time_to: "12:00:00",
+    latest_version: null,
+    tenant_response: "none",
+    bucket_flags: ["upcoming"],
+    last_activity_at: "2027-01-14T10:30:00Z",
+    purged: false,
+    ...overrides,
+  };
+}
+
+export function inspectionFixture(overrides: Partial<Schemas["InspectionOut"]> = {}): Schemas["InspectionOut"] {
+  return {
+    ...inspectionItemFixture(),
+    level: "manage",
+    tenancy_status: "active",
+    notice_message: "Please leave the hall clear.",
+    request: null,
+    tenant_response_at: null,
+    tenant_response_note: "",
+    scheduled_by_label: "Emma Carter",
+    tenant_comments_enabled: false,
+    completed_at: null,
+    closed_reason: "",
+    has_draft: false,
+    can_schedule: true,
+    can_cancel: true,
+    can_decline: false,
+    can_mark_missed: false,
+    can_reply: false,
+    can_edit_report: true,
+    can_comment: true,
+    can_share: false,
+    purged_at: null,
+    created_at: "2027-01-10T09:00:00Z",
+    ...overrides,
+  };
+}
````

Diff for `frontend/src/test/handlers.ts`:

````diff
diff --git a/frontend/src/test/handlers.ts b/frontend/src/test/handlers.ts
index f79ec0f..6be7166 100644
--- a/frontend/src/test/handlers.ts
+++ b/frontend/src/test/handlers.ts
@@ -47,6 +47,10 @@ export const handlers = [
   http.get("*/api/v1/issues/summary", () => HttpResponse.json({ open_by_status: {}, open_by_priority: {}, unassigned: 0 })),
   http.get("*/api/v1/complaints", () => HttpResponse.json({ items: [], next_cursor: null })),
   http.get("*/api/v1/complaints/summary", () => HttpResponse.json({ open: 0, overdue: 0, escalated: 0 })),
+  // Inspections (8b): the list, Home cards and the property, tenancy and My tenancy cards.
+  http.get("*/api/v1/inspections", () => HttpResponse.json({ items: [], next_cursor: null })),
+  http.get("*/api/v1/inspections/due-properties", () => HttpResponse.json({ items: [], next_cursor: null })),
+  http.get("*/api/v1/inspections/last-message", () => HttpResponse.json({ notice_message: "" })),
   // S-F3: landlords' property pages ask who can access the property; 404 means the card stays hidden.
   http.get("*/api/v1/properties/:propertyId/access", () =>
     HttpResponse.json({ type: "not-found", title: "Not found", status: 404 }, { status: 404 }),
````

- [ ] **Step 2: Run them and see them fail**

```bash
export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"
cd frontend && npx vitest run src/pages/inspections src/pages/owner.test.tsx
```

Expected: 8 failed, 30 passed in the verified run: all seven tests in `inspections.test.tsx` fail (`/inspections` still renders the coming-soon page and `/inspections/new` is not found), and the owner navigation test fails on the missing "Inspections" entry.

- [ ] **Step 3: Implement**

Diff for `frontend/src/layout/nav.ts`:

````diff
diff --git a/frontend/src/layout/nav.ts b/frontend/src/layout/nav.ts
index 25b2b3a..efdf73a 100644
--- a/frontend/src/layout/nav.ts
+++ b/frontend/src/layout/nav.ts
@@ -75,7 +75,7 @@ export const SIDEBAR: Record<RoleGroup, NavItem[]> = {
     { label: "Applications", to: "/applications", icon: "users" },
     { label: "Viewings", to: "/viewings", icon: "clip", permission: "viewings.manage", badge: "viewings" },
     { label: "Finance", to: "/finance", icon: "wallet" },
-    { label: "Inspections", to: "/inspections", icon: "clip" },
+    { label: "Inspections", to: "/inspections", icon: "clip", permission: "inspections.view" },
     { label: "Issues", to: "/issues", icon: "alert", permission: "issues.view" },
     { label: "Complaints", to: "/complaints", icon: "flag", permission: "complaints.view" },
     { label: "Messages", to: "/messages", icon: "msg", permission: "messages.use", badge: "messages" },
@@ -93,6 +93,7 @@ export const SIDEBAR: Record<RoleGroup, NavItem[]> = {
     { label: "Viewings", to: "/viewings", icon: "clip", permission: "viewings.manage", badge: "viewings" },
     { label: "Tenancies", to: "/tenancies", icon: "file" },
     { label: "Agreements", to: "/agreements", icon: "receipt" },
+    { label: "Inspections", to: "/inspections", icon: "clip", permission: "inspections.view" },
     { label: "Issues", to: "/issues", icon: "alert", permission: "issues.view" },
     { label: "Complaints", to: "/complaints", icon: "flag", permission: "complaints.view" },
     { label: "Messages", to: "/messages", icon: "msg", permission: "messages.use", badge: "messages" },
@@ -106,7 +107,7 @@ export const SIDEBAR: Record<RoleGroup, NavItem[]> = {
     { label: "Listings", to: "/listings", icon: "photo", permission: "listings.manage_own" },
     { label: "Agreements", to: "/agreements", icon: "file" },
     { label: "Finance", to: "/finance", icon: "wallet" },
-    { label: "Inspections", to: "/inspections", icon: "clip" },
+    { label: "Inspections", to: "/inspections", icon: "clip", permission: "inspections.view" },
     { label: "Issues", to: "/issues", icon: "alert", permission: "issues.view" },
     { label: "Complaints", to: "/complaints", icon: "flag", permission: "complaints.view" },
     { label: "Messages", to: "/messages", icon: "msg", permission: "messages.use", badge: "messages" },
@@ -118,7 +119,7 @@ export const SIDEBAR: Record<RoleGroup, NavItem[]> = {
     { label: "My tenancy", to: "/tenancy", icon: "building" },
     { label: "Agreement", to: "/agreements", icon: "file" },
     { label: "Payments", to: "/payments", icon: "wallet" },
-    { label: "Inspections", to: "/inspections", icon: "clip" },
+    { label: "Inspections", to: "/inspections", icon: "clip", permission: "inspections.view" },
     { label: "Issues", to: "/issues", icon: "alert", permission: "issues.view" },
     { label: "Complaints", to: "/complaints", icon: "flag", permission: "complaints.view" },
     { label: "Messages", to: "/messages", icon: "msg", permission: "messages.use", badge: "messages" },
@@ -141,7 +142,6 @@ export const OPERATOR_SIDEBAR: NavItem[] = [
 
 export const COMING_SOON_ROUTES = [
   { path: "/finance", title: "Finance" },
-  { path: "/inspections", title: "Inspections" },
   { path: "/documents", title: "Documents" },
   { path: "/activity", title: "Activity" },
   { path: "/payments", title: "Payments" },
````

New file `frontend/src/pages/inspections/InspectionNew.tsx`:

````tsx
import { useMutation, useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api } from "@/api/client";
import { fieldErrors, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { useSelfManaged } from "@/auth/workspace";
import { formatDate, todayIso } from "@/lib/format";
import { Button, Card, CheckboxField, DateField, FormError, LoadError, PageHeader, SelectField, Spinner, TextArea, TextField, useFocusFirstError } from "@/ui";
import { Forbidden } from "../Forbidden";
import { options } from "../cases/labels";
import { MAX_LABEL, MAX_MESSAGE, MAX_NOTE, PURPOSES, agentWord, purposeText } from "./labels";
import { inspectionKey, type Inspection, useRefreshInspections } from "./queries";

export const MESSAGE_HINT = "Include any notice or access details you need to give. The app does not add any legal wording.";
export const NOTICE_NOTE =
  "Check the notice and consent needed for this property before you propose a visit. The app does not check notice periods or give anyone a right of entry.";
const WINDOW = "Enter both times, with the end after the start";
const MOVES = new Set(["check_in", "check_out"]);

type Problems = Record<string, string | undefined>;

/** Both times or neither, the end after the start (spec 7.2). */
export function windowProblem(from: string, to: string): string | undefined {
  if (!from && !to) return undefined;
  return from && to && to > from ? undefined : WINDOW;
}

function tooLong(value: string, max: number, message: string): string | undefined {
  return value.trim().length > max ? message : undefined;
}

/** Schedule an inspection, record a past one, schedule a request (managing side) or request one
 * (landlords), spec 8b, section 11. */
export function InspectionNew() {
  const { can } = useAuth();
  const [params] = useSearchParams();
  const request = params.get("request");
  if (can("inspections.manage")) return request ? <ScheduleRequest id={request} /> : <ScheduleForm />;
  if (can("inspections.request")) return <RequestForm />;
  return <Forbidden />;
}

function usePropertySearch(q: string) {
  return useQuery({
    queryKey: ["properties", "inspection-target", q],
    queryFn: async () => {
      const page = unwrap(await api.GET("/api/v1/properties", { params: { query: { q: q || undefined, limit: 25 } } }));
      return page.items.map((p) => ({ value: p.id, label: `${p.address_line1}, ${p.town} ${p.postcode}` }));
    },
  });
}

function usePropertyTenancies(propertyId: string) {
  return useQuery({
    queryKey: ["tenancies", { property_id: propertyId, status: "active" }],
    enabled: propertyId !== "",
    queryFn: async () => {
      const page = unwrap(await api.GET("/api/v1/tenancies", { params: { query: { property_id: propertyId, status: "active", limit: 25 } } }));
      return page.items.map((t) => ({ value: t.id, label: t.lead_tenant_name ? `${t.property_address} (${t.lead_tenant_name})` : t.property_address }));
    },
  });
}

/** The date, the window and the message, shared by the new form, a request and "Change date". */
export function VisitFields({
  date,
  from,
  to,
  message,
  onChange,
  errors,
  past,
}: {
  date: string;
  from: string;
  to: string;
  message: string;
  onChange: (change: Partial<{ date: string; from: string; to: string; message: string }>) => void;
  errors: Problems;
  past: boolean;
}) {
  return (
    <>
      <DateField label="Date" name="planned_on" value={date} onChange={(v) => onChange({ date: v })} error={errors.planned_on} required />
      <div className="grid gap-3 md:grid-cols-2">
        <TextField label="From (optional)" name="time_from" type="time" value={from} onChange={(v) => onChange({ from: v })} error={errors.time_from} />
        <TextField label="To (optional)" name="time_to" type="time" value={to} onChange={(v) => onChange({ to: v })} error={errors.time_to} />
      </div>
      {past ? (
        <p role="note" className="text-sm text-body">Tenants are not notified about a past visit.</p>
      ) : (
        <TextArea
          label="Message to the tenants"
          name="notice_message"
          value={message}
          onChange={(v) => onChange({ message: v })}
          maxLength={MAX_MESSAGE}
          hint={MESSAGE_HINT}
          rows={4}
          error={errors.notice_message}
        />
      )}
    </>
  );
}

export function visitProblems(v: { date: string; from: string; to: string; message: string }): Problems {
  return {
    planned_on: v.date ? undefined : "Choose a date",
    time_from: windowProblem(v.from, v.to),
    notice_message: tooLong(v.message, MAX_MESSAGE, "Enter up to 2,000 characters"),
  };
}

function ScheduleForm() {
  const navigate = useNavigate();
  const refresh = useRefreshInspections();
  const [params] = useSearchParams();
  const [search, setSearch] = useState("");
  const [propertyId, setPropertyId] = useState(params.get("property") ?? "");
  const [tenancyId, setTenancyId] = useState(params.get("tenancy") ?? "");
  const [purpose, setPurpose] = useState("routine");
  const [label, setLabel] = useState("");
  const [visit, setVisit] = useState({ date: "", from: "", to: "", message: "" });
  const [comments, setComments] = useState<boolean | null>(null);
  const [problems, setProblems] = useState<Problems>({});
  const [attempt, setAttempt] = useState(0);
  const form = useRef<HTMLFormElement>(null);
  useFocusFirstError(form, attempt);
  const properties = usePropertySearch(search.trim());
  const tenancies = usePropertyTenancies(propertyId);
  const last = useQuery({
    queryKey: [...inspectionKey("new"), "last-message"],
    queryFn: async () => unwrap(await api.GET("/api/v1/inspections/last-message")),
  });
  const prefilled = useRef(false);
  useEffect(() => {
    if (!prefilled.current && last.data) {
      prefilled.current = true;
      setVisit((v) => (v.message ? v : { ...v, message: last.data.notice_message }));
    }
  }, [last.data]);
  const past = visit.date !== "" && visit.date < todayIso();
  const commentsOn = comments ?? MOVES.has(purpose);
  const submit = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/inspections", {
          body: {
            property_id: propertyId,
            tenancy_id: tenancyId || null,
            purpose,
            purpose_label: purpose === "other" ? label : "",
            planned_on: visit.date,
            time_from: visit.from || null,
            time_to: visit.to || null,
            notice_message: past ? "" : visit.message,
            tenant_comments_enabled: commentsOn,
            request_note: "",
          },
        }),
      ),
    onSuccess: async (out) => {
      await refresh();
      navigate(`/inspections/${out.id}`);
    },
    onError: () => setAttempt((n) => n + 1),
  });
  const errors = { ...fieldErrors(submit.error), ...Object.fromEntries(Object.entries(problems).filter(([, v]) => v)) } as Problems;
  const check = () => {
    const found: Problems = {
      property_id: propertyId ? undefined : "Choose a property",
      tenancy_id: MOVES.has(purpose) && !tenancyId ? "Choose an active tenancy for this inspection" : undefined,
      purpose_label:
        purpose === "other" && (label.trim() === "" || label.trim().length > MAX_LABEL) ? "Say what this inspection is for in up to 80 characters" : undefined,
      ...visitProblems({ ...visit, message: past ? "" : visit.message }),
    };
    setProblems(found);
    return Object.values(found).every((v) => !v);
  };
  const title = past ? "Record an inspection that has already taken place" : "Schedule an inspection";
  return (
    <div className="space-y-4">
      <PageHeader title={title} back="/inspections" />
      <form
        ref={form}
        noValidate
        className="space-y-4 rounded-card border border-line bg-white p-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (check()) submit.mutate();
          else setAttempt((n) => n + 1);
        }}
      >
        <TextField label="Search by address" name="property-search" value={search} onChange={setSearch} />
        <SelectField
          label="Property"
          name="property_id"
          value={propertyId}
          onChange={(v) => {
            setPropertyId(v);
            setTenancyId("");
          }}
          options={[{ value: "", label: properties.isPending ? "Loading properties" : "Select a property" }, ...(properties.data ?? [])]}
          error={errors.property_id}
          required
        />
        <SelectField
          label={MOVES.has(purpose) ? "Tenancy" : "Tenancy (optional)"}
          name="tenancy_id"
          value={tenancyId}
          onChange={setTenancyId}
          options={[{ value: "", label: "No tenancy" }, ...(tenancies.data ?? [])]}
          error={errors.tenancy_id}
        />
        <SelectField label="Purpose" name="purpose" value={purpose} onChange={setPurpose} options={options(PURPOSES)} error={errors.purpose} required />
        {purpose === "other" && (
          <TextField label="What is it for?" name="purpose_label" value={label} onChange={setLabel} maxLength={MAX_LABEL} error={errors.purpose_label} required />
        )}
        <VisitFields date={visit.date} from={visit.from} to={visit.to} message={visit.message} onChange={(c) => setVisit((v) => ({ ...v, ...c }))} errors={errors} past={past} />
        <CheckboxField label="Allow tenants to comment on reports" name="tenant_comments_enabled" checked={commentsOn} onChange={setComments} />
        {!past && (
          <p role="note" className="rounded-xl bg-surface p-3 text-sm text-body">
            {NOTICE_NOTE}
          </p>
        )}
        <FormError error={submit.error} fallback="Could not save the inspection" />
        <Button type="submit" loading={submit.isPending}>
          {past ? "Record inspection" : "Propose visit"}
        </Button>
      </form>
    </div>
  );
}

function ScheduleRequest({ id }: { id: string }) {
  const request = useQuery({
    queryKey: inspectionKey(id),
    queryFn: async () => unwrap(await api.GET("/api/v1/inspections/{inspection_id}", { params: { path: { inspection_id: id } } })),
  });
  if (request.isPending) return <Spinner />;
  if (request.error) return <LoadError error={request.error} thing="inspection" onRetry={() => void request.refetch()} />;
  return <ScheduleRequestForm inspection={request.data} />;
}

function ScheduleRequestForm({ inspection }: { inspection: Inspection }) {
  const navigate = useNavigate();
  const refresh = useRefreshInspections();
  const [visit, setVisit] = useState({ date: inspection.request?.preferred_on ?? "", from: "", to: "", message: "" });
  const [problems, setProblems] = useState<Problems>({});
  const [attempt, setAttempt] = useState(0);
  const form = useRef<HTMLFormElement>(null);
  useFocusFirstError(form, attempt);
  const schedule = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/inspections/{inspection_id}/schedule", {
          params: { path: { inspection_id: inspection.id } },
          body: { planned_on: visit.date, time_from: visit.from || null, time_to: visit.to || null, notice_message: visit.message },
        }),
      ),
    onSuccess: async () => {
      await refresh(inspection.id);
      navigate(`/inspections/${inspection.id}`);
    },
    onError: () => setAttempt((n) => n + 1),
  });
  const errors = { ...fieldErrors(schedule.error), ...Object.fromEntries(Object.entries(problems).filter(([, v]) => v)) } as Problems;
  return (
    <div className="space-y-4">
      <PageHeader title="Schedule requested inspection" back={`/inspections/${inspection.id}`} />
      <Card>
        <p className="text-sm font-semibold text-navy">{inspection.address}</p>
        <p className="text-sm text-body">{`${inspection.reference} · ${purposeText(inspection.purpose, inspection.purpose_label)}`}</p>
        {inspection.request && (
          <p className="mt-2 text-sm text-body">
            {`Requested by ${inspection.request.requested_by_name}`}
            {inspection.request.preferred_on ? `, preferred date ${formatDate(inspection.request.preferred_on)}` : ""}
          </p>
        )}
      </Card>
      <form
        ref={form}
        noValidate
        className="space-y-4 rounded-card border border-line bg-white p-4"
        onSubmit={(e) => {
          e.preventDefault();
          const found = { ...visitProblems(visit), planned_on: visit.date && visit.date < todayIso() ? "This visit date has passed" : visitProblems(visit).planned_on };
          setProblems(found);
          if (Object.values(found).every((v) => !v)) schedule.mutate();
          else setAttempt((n) => n + 1);
        }}
      >
        <VisitFields date={visit.date} from={visit.from} to={visit.to} message={visit.message} onChange={(c) => setVisit((v) => ({ ...v, ...c }))} errors={errors} past={false} />
        <p role="note" className="rounded-xl bg-surface p-3 text-sm text-body">
          {NOTICE_NOTE}
        </p>
        <FormError error={schedule.error} fallback="Could not schedule the inspection" />
        <Button type="submit" loading={schedule.isPending}>
          Propose visit
        </Button>
      </form>
    </div>
  );
}

function RequestForm() {
  const selfManaged = useSelfManaged();
  const refresh = useRefreshInspections();
  const [params] = useSearchParams();
  const [propertyId, setPropertyId] = useState(params.get("property") ?? "");
  const [purpose, setPurpose] = useState("routine");
  const [label, setLabel] = useState("");
  const [preferred, setPreferred] = useState("");
  const [note, setNote] = useState("");
  const [problems, setProblems] = useState<Problems>({});
  const [attempt, setAttempt] = useState(0);
  const [sent, setSent] = useState<Inspection | null>(null);
  const form = useRef<HTMLFormElement>(null);
  useFocusFirstError(form, attempt);
  const properties = usePropertySearch("");
  const submit = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/inspections", {
          body: {
            property_id: propertyId,
            purpose,
            purpose_label: purpose === "other" ? label : "",
            preferred_on: preferred || null,
            request_note: note,
            notice_message: "",
          },
        }),
      ),
    onSuccess: async (out) => {
      await refresh();
      setSent(out);
    },
    onError: () => setAttempt((n) => n + 1),
  });
  if (sent) {
    return (
      <div className="space-y-4">
        <PageHeader title={`Request ${sent.reference} sent`} />
        <Card>
          <p role="status" className="text-sm text-body">{`${agentWord(selfManaged, true)} will arrange the visit and contact the tenants.`}</p>
          <Link to={`/inspections/${sent.id}`} className="mt-3 inline-flex h-11 items-center text-sm font-semibold text-primary">
            View request
          </Link>
        </Card>
      </div>
    );
  }
  const errors = { ...fieldErrors(submit.error), ...Object.fromEntries(Object.entries(problems).filter(([, v]) => v)) } as Problems;
  const check = () => {
    const found: Problems = {
      property_id: propertyId ? undefined : "Choose a property",
      purpose_label:
        purpose === "other" && (label.trim() === "" || label.trim().length > MAX_LABEL) ? "Say what this inspection is for in up to 80 characters" : undefined,
      request_note: tooLong(note, MAX_NOTE, "Enter up to 1,000 characters"),
    };
    setProblems(found);
    return Object.values(found).every((v) => !v);
  };
  return (
    <div className="space-y-4">
      <PageHeader title="Request an inspection" back="/inspections" />
      <form
        ref={form}
        noValidate
        className="space-y-4 rounded-card border border-line bg-white p-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (check()) submit.mutate();
          else setAttempt((n) => n + 1);
        }}
      >
        <SelectField
          label="Property"
          name="property_id"
          value={propertyId}
          onChange={setPropertyId}
          options={[{ value: "", label: properties.isPending ? "Loading properties" : "Select a property" }, ...(properties.data ?? [])]}
          error={errors.property_id}
          required
        />
        <SelectField label="Purpose" name="purpose" value={purpose} onChange={setPurpose} options={options(PURPOSES)} error={errors.purpose} required />
        {purpose === "other" && (
          <TextField label="What is it for?" name="purpose_label" value={label} onChange={setLabel} maxLength={MAX_LABEL} error={errors.purpose_label} required />
        )}
        <DateField label="Preferred date (optional)" name="preferred_on" value={preferred} onChange={setPreferred} min={todayIso()} error={errors.preferred_on} />
        <TextArea label={`Note for ${agentWord(selfManaged)} (optional)`} name="request_note" value={note} onChange={setNote} maxLength={MAX_NOTE} rows={3} error={errors.request_note} />
        <p role="note" className="text-sm text-body">{`${agentWord(selfManaged, true)} will arrange the visit and contact the tenants.`}</p>
        <FormError error={submit.error} fallback="Could not send the request" />
        <Button type="submit" loading={submit.isPending}>
          Send request
        </Button>
      </form>
    </div>
  );
}
````

New file `frontend/src/pages/inspections/InspectionsList.tsx`:

````tsx
import { useQuery } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "@/api/client";
import { errorText, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { formatDate } from "@/lib/format";
import { useCursorList } from "@/lib/useCursorList";
import { Badge, Button, Card, EmptyState, LinkRow, PageHeader, SelectField, Spinner } from "@/ui";
import { Forbidden } from "../Forbidden";
import { options } from "../cases/labels";
import { PURPOSES, REPLIES, STATUSES, purposeText, visitText } from "./labels";
import { INSPECTIONS_KEY, type InspectionBucket, type InspectionItem } from "./queries";

const LINK = "inline-flex h-11 w-full items-center justify-center rounded-xl bg-primary px-4 text-sm font-semibold text-white hover:bg-primary-dark md:w-auto";

type Tab = { key: string; label: string; bucket?: InspectionBucket; status?: InspectionItem["status"] };

const MANAGE_TABS: Tab[] = [
  { key: "upcoming", label: "Upcoming", bucket: "upcoming" },
  { key: "overdue", label: "Overdue", bucket: "overdue" },
  { key: "awaiting_report", label: "Awaiting report", bucket: "awaiting_report" },
  { key: "requests", label: "Requests", bucket: "requests" },
  { key: "all", label: "All" },
];
const LANDLORD_TABS: Tab[] = [
  { key: "upcoming", label: "Upcoming", bucket: "upcoming" },
  { key: "overdue", label: "Overdue", bucket: "overdue" },
  { key: "to_acknowledge", label: "To acknowledge", bucket: "awaiting_acknowledgement" },
  { key: "requests", label: "Requests", bucket: "requests" },
  { key: "all", label: "All" },
];
const TENANT_TABS: Tab[] = [
  { key: "upcoming", label: "Upcoming", bucket: "upcoming" },
  { key: "reports", label: "Reports", status: "completed" },
];

export function InspectionStatusBadge({ status }: { status: string }) {
  const [text, tone] = STATUSES[status] ?? [status, "gray"];
  return <Badge tone={tone}>{text}</Badge>;
}

/** Address, then the visit, the latest report version and (not for tenants) the reply. */
export function inspectionLines(i: InspectionItem, showReply: boolean): string[] {
  const second = [
    visitText(i),
    i.latest_version ? `Report v${i.latest_version}` : null,
    showReply && i.tenant_response && i.status === "scheduled" ? `Tenant: ${REPLIES[i.tenant_response]}` : null,
  ];
  return [i.address, second.filter(Boolean).join(" · ")];
}

export function InspectionRow({ inspection, showReply }: { inspection: InspectionItem; showReply: boolean }) {
  return (
    <LinkRow
      to={`/inspections/${inspection.id}`}
      icon="clip"
      title={`${inspection.reference} · ${purposeText(inspection.purpose, inspection.purpose_label)}`}
      lines={inspectionLines(inspection, showReply)}
      badge={<InspectionStatusBadge status={inspection.status} />}
    />
  );
}

function usePropertyOptions(enabled: boolean) {
  return useQuery({
    queryKey: ["properties", "inspection-filter"],
    enabled,
    queryFn: async () => {
      const page = unwrap(await api.GET("/api/v1/properties", { params: { query: { limit: 100 } } }));
      return page.items.map((p) => ({ value: p.id, label: `${p.address_line1}, ${p.town} ${p.postcode}` }));
    },
  });
}

/** Properties a plan made due before today with nothing arranged (the Overdue tab). */
function DueProperties({ manage }: { manage: boolean }) {
  const due = useQuery({
    queryKey: [...INSPECTIONS_KEY, "due-properties"],
    queryFn: async () => unwrap(await api.GET("/api/v1/inspections/due-properties", { params: { query: { limit: 100 } } })),
  });
  const items = due.data?.items ?? [];
  if (items.length === 0) return null;
  return (
    <Card title="Properties due an inspection">
      <ul className="divide-y divide-surface">
        {items.map((d) => (
          <li key={d.property_id} className="flex flex-wrap items-center justify-between gap-2 py-3 text-sm">
            <span className="text-navy">{`${d.address}: inspection due since ${formatDate(d.next_due_on)}`}</span>
            <Link className="inline-flex min-h-11 items-center font-semibold text-primary" to={`/inspections/new?property=${d.property_id}`}>
              {manage ? "Schedule" : "Request"}
            </Link>
          </li>
        ))}
      </ul>
    </Card>
  );
}

/** Inspections the person can see (spec 8b, section 11): tabs by role, filters, overdue properties. */
export function InspectionsList() {
  const { can } = useAuth();
  if (!can("inspections.view")) return <Forbidden />;
  return <InspectionsListBody />;
}

function InspectionsListBody() {
  const { can } = useAuth();
  const [params, setParams] = useSearchParams();
  const manage = can("inspections.manage");
  const landlord = can("inspections.request");
  const tenant = !manage && !landlord;
  const tabs = manage ? MANAGE_TABS : landlord ? LANDLORD_TABS : TENANT_TABS;
  const tab = tabs.find((t) => t.key === params.get("tab")) ?? tabs[0];
  const purpose = params.get("purpose") ?? "";
  const status = params.get("status") ?? "";
  const property = params.get("property") ?? "";
  const set = (key: string, value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    setParams(next, { replace: true });
  };
  const properties = usePropertyOptions(!tenant);
  const filters = { tab: tab.key, purpose, status, property };
  const list = useCursorList<InspectionItem>([...INSPECTIONS_KEY, filters], async (cursor) =>
    unwrap(
      await api.GET("/api/v1/inspections", {
        params: {
          query: {
            bucket: tab.bucket,
            status: (tab.status ?? (status || undefined)) as InspectionItem["status"] | undefined,
            purpose: (purpose || undefined) as InspectionItem["purpose"] | undefined,
            property_id: property || undefined,
            cursor: cursor ?? undefined,
            limit: 25,
          },
        },
      }),
    ),
  );
  const action = manage ? (
    <Link to="/inspections/new" className={LINK}>Schedule an inspection</Link>
  ) : landlord ? (
    <Link to="/inspections/new" className={LINK}>Request an inspection</Link>
  ) : null;
  return (
    <div className="space-y-4">
      <PageHeader title="Inspections" actions={action} />
      <nav aria-label="Inspection lists" className="flex flex-wrap gap-2">
        {tabs.map((t) => (
          <button
            key={t.key}
            type="button"
            aria-pressed={t.key === tab.key}
            onClick={() => set("tab", t.key === tabs[0].key ? "" : t.key)}
            className={`min-h-11 rounded-xl px-4 text-sm font-semibold ${t.key === tab.key ? "bg-primary text-white" : "bg-white text-navy ring-1 ring-line"}`}
          >
            {t.label}
          </button>
        ))}
      </nav>
      {!tenant && (
        <Card>
          <div className="grid gap-3 md:grid-cols-3">
            <SelectField label="Purpose" name="purpose" value={purpose} onChange={(v) => set("purpose", v)} options={[{ value: "", label: "Any purpose" }, ...options(PURPOSES)]} />
            {tab.key === "all" && (
              <SelectField
                label="Status"
                name="status"
                value={status}
                onChange={(v) => set("status", v)}
                options={[{ value: "", label: "Any status" }, ...options(Object.fromEntries(Object.entries(STATUSES).map(([k, [t]]) => [k, t])))]}
              />
            )}
            <SelectField label="Property" name="property" value={property} onChange={(v) => set("property", v)} options={[{ value: "", label: "All properties" }, ...(properties.data ?? [])]} />
          </div>
        </Card>
      )}
      {tab.key === "overdue" && <DueProperties manage={manage} />}
      {list.isLoading ? (
        <Spinner />
      ) : list.error && list.items.length === 0 ? (
        <EmptyState title="Couldn't load inspections" text={errorText(list.error, "Please try again.")} />
      ) : list.items.length === 0 ? (
        <EmptyState title="No inspections yet" text="Inspections you can see appear here." />
      ) : (
        <Card className="p-2 md:p-3">
          <ul className="divide-y divide-surface">
            {list.items.map((i) => (
              <li key={i.id}>
                <InspectionRow inspection={i} showReply={!tenant} />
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
````

New file `frontend/src/pages/inspections/labels.ts`:

````ts
import type { BadgeTone } from "@/ui";
import { formatDate } from "@/lib/format";

/** Limits shared with the API (spec 8b, sections 5 and 7.8). */
export const MAX_MESSAGE = 2000;
export const MAX_NOTE = 1000;
export const MAX_LABEL = 80;
export const MAX_COMMENT = 2000;

export const STATUSES: Record<string, [string, BadgeTone]> = {
  requested: ["Requested", "amber"],
  scheduled: ["Scheduled", "blue"],
  completed: ["Completed", "green"],
  cancelled: ["Cancelled", "gray"],
  missed: ["Did not go ahead", "red"],
};

export const PURPOSES: Record<string, string> = {
  routine: "Routine inspection",
  check_in: "Check-in",
  check_out: "Check-out",
  other: "Other",
};

export const REPLIES: Record<string, string> = {
  suits: "This time suits me",
  another_time: "Asked for another time",
  none: "No reply yet",
};

export const SEVERITIES: Record<string, [string, BadgeTone]> = {
  info: ["For information", "gray"],
  minor: ["Minor", "blue"],
  attention: ["Needs attention", "amber"],
  urgent: ["Urgent", "red"],
};

export const CONDITIONS: Record<string, [string, BadgeTone]> = {
  good: ["Good", "green"],
  fair: ["Fair", "amber"],
  poor: ["Poor", "red"],
  not_inspected: ["Not inspected", "gray"],
};

export const TENANT_PRESENT: Record<string, string> = { yes: "Yes", no: "No", not_recorded: "Not recorded" };

/** "Routine inspection", or the label given for "Other". */
export function purposeText(purpose: string, label: string): string {
  return purpose === "other" ? label || "Other" : PURPOSES[purpose] ?? purpose;
}

/** "10:30" from the API's "10:30:00". */
export function hhmm(time: string | null | undefined): string {
  return time ? time.slice(0, 5) : "";
}

/** "14 Jan 2027, 10:00 to 12:00", "14 Jan 2027", or "Not scheduled yet". */
export function visitText(v: { planned_on: string | null; time_from: string | null; time_to: string | null }): string {
  if (!v.planned_on) return "Not scheduled yet";
  const day = formatDate(v.planned_on);
  return v.time_from && v.time_to ? `${day}, ${hhmm(v.time_from)} to ${hhmm(v.time_to)}` : day;
}

/** "{Agent}": "your agent" in an agency workspace, "the owner" in a self-managed one. */
export function agentWord(selfManaged: boolean, start = false): string {
  const word = selfManaged ? "the owner" : "your agent";
  return start ? word[0].toUpperCase() + word.slice(1) : word;
}

export function statusLabel(status: string): string {
  return STATUSES[status]?.[0] ?? status;
}
````

New file `frontend/src/pages/inspections/queries.ts`:

````ts
import { useQueryClient } from "@tanstack/react-query";
import type { components } from "@/api/schema";
import { SUMMARY_KEY } from "@/pages/notifications/queries";

export type InspectionItem = components["schemas"]["InspectionListItem"];
export type Inspection = components["schemas"]["InspectionOut"];
export type InspectionUpdate = components["schemas"]["InspectionUpdateOut"];
export type InspectionBucket = components["schemas"]["InspectionListItem"]["bucket_flags"][number];

export const INSPECTIONS_KEY = ["inspections"] as const;

export function inspectionKey(id: string) {
  return ["inspection", id] as const;
}

/** After any change: the lists and cards, the inspection with its timeline, reports and
 * follow-ups, and the bell. */
export function useRefreshInspections() {
  const queryClient = useQueryClient();
  return async (id?: string) => {
    await queryClient.invalidateQueries({ queryKey: INSPECTIONS_KEY });
    await queryClient.invalidateQueries({ queryKey: SUMMARY_KEY });
    if (id) await queryClient.invalidateQueries({ queryKey: inspectionKey(id) });
  };
}
````

Diff for `frontend/src/routes.tsx`:

````diff
diff --git a/frontend/src/routes.tsx b/frontend/src/routes.tsx
index b9a848b..ca81e57 100644
--- a/frontend/src/routes.tsx
+++ b/frontend/src/routes.tsx
@@ -9,6 +9,8 @@ import { AppLayout } from "@/layout/AppLayout";
 import { COMING_SOON_ROUTES, homePath, roleGroup } from "@/layout/nav";
 import { ComingSoon } from "@/pages/ComingSoon";
 import { Home } from "@/pages/Home";
+import { InspectionNew } from "@/pages/inspections/InspectionNew";
+import { InspectionsList } from "@/pages/inspections/InspectionsList";
 import { IssueDetail } from "@/pages/issues/IssueDetail";
 import { IssueNew } from "@/pages/issues/IssueNew";
 import { IssuesList } from "@/pages/issues/IssuesList";
@@ -114,6 +116,8 @@ function MainRoutes() {
         <Route path="/support" element={<Navigate to="/issues" replace />} />
         <Route path="/issues/new" element={<IssueNew />} />
         <Route path="/issues/:issueId" element={<IssueDetail />} />
+        <Route path="/inspections" element={<InspectionsList />} />
+        <Route path="/inspections/new" element={<InspectionNew />} />
         <Route path="/complaints" element={<ComplaintsList />} />
         <Route path="/complaints/new" element={<ComplaintNew />} />
         <Route path="/complaints/:complaintId" element={<ComplaintDetail />} />
````

- [ ] **Step 4: Run the tests and the gate**

```bash
export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"
cd frontend && npm run lint && npm run typecheck && npm test
```

Expected: clean lint and type-check; every frontend test passes (437 in the verified build).

- [ ] **Step 5: Commit**

```bash
git add frontend/src/layout/nav.ts frontend/src/pages/inspections/InspectionNew.tsx frontend/src/pages/inspections/InspectionsList.tsx frontend/src/pages/inspections/inspections.test.tsx frontend/src/pages/inspections/labels.ts frontend/src/pages/inspections/queries.ts frontend/src/pages/owner.test.tsx frontend/src/routes.tsx frontend/src/test/fixtures.ts frontend/src/test/handlers.ts
git commit -m "feat(inspections): inspections list, schedule and request forms, navigation" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```

### Task F-2: Inspection detail for each audience, replies, timeline, comments and follow-ups

`/inspections/:inspectionId`: the header with the visit, who arranged it and the actions (Change date, Cancel visit, Did not go ahead, each with its dialog and audience note), the tenant comments switch, the request block with Schedule and Decline, the tenants' replies for the managing side, the neutral notice for tenants with "This time suits me", "Ask for another time" and "Change reply", the reports panel (versions, Read report, Acknowledge for landlords, Write report, Edit draft or Publish a correction), follow-ups with "Mark as done", the timeline (landlord-only entries marked "Not visible to tenants") and the comment box (audience choice for the managing side; landlords are told tenants will not see their comments). Focus moves to the status only after the user's own action. The list gains the Follow-ups tab.

**Files:**

- Create: `frontend/src/pages/inspections/CommentBox.tsx`
- Create: `frontend/src/pages/inspections/FollowUps.tsx`
- Create: `frontend/src/pages/inspections/InspectionDetail.tsx`
- Create: `frontend/src/pages/inspections/InspectionTimeline.tsx`
- Modify: `frontend/src/pages/inspections/InspectionsList.tsx`
- Create: `frontend/src/pages/inspections/NoteDialog.tsx`
- Create: `frontend/src/pages/inspections/inspection-detail.test.tsx`
- Modify: `frontend/src/pages/inspections/inspections.test.tsx`
- Modify: `frontend/src/routes.tsx`
- Modify: `frontend/src/test/fixtures.ts`
- Modify: `frontend/src/test/handlers.ts`

**Interfaces:**

- `NoteDialog.tsx`: `NoteDialog({ title, label, submitLabel, field, required, missing, note, saving, error, onSave, onClose })`.
- `InspectionTimeline.tsx`: `InspectionTimeline`, `updateHeadline`; `CommentBox.tsx`: `CommentBox({ inspectionId, level, version, label, onPosted })`; `FollowUps.tsx`: `FollowUpList`, `FollowUp`.
- `InspectionDetail.tsx`: `InspectionDetail`, `PurgedNote`.
- `src/test/fixtures.ts`: `inspectionUpdateFixture`, `reportItemFixture`, `followUpFixture`.

- [ ] **Step 1: Write the tests**

New file `frontend/src/pages/inspections/inspection-detail.test.tsx`:

````tsx
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import type { components } from "@/api/schema";
import { AppRoutes } from "@/routes";
import { followUpFixture, inspectionFixture, inspectionUpdateFixture, meFixture, reportItemFixture, type Role } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

type Schemas = components["schemas"];

function signIn(role: Role) {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))));
}

function inspectionServer(inspection: Schemas["InspectionOut"], updates: Schemas["InspectionUpdateOut"][] = []) {
  server.use(
    http.get("*/api/v1/inspections/:id", () => HttpResponse.json(inspection)),
    http.get("*/api/v1/inspections/:id/updates", () => HttpResponse.json({ items: updates, next_cursor: null })),
  );
}

test("the managing side sees the visit, replies, reports, timeline and comment audiences", async () => {
  signIn("agency_staff");
  let comment: unknown = null;
  let patched: unknown = null;
  inspectionServer(
    inspectionFixture({ tenant_response: "another_time", tenant_response_note: "Afternoons please", tenant_response_at: "2027-01-15T09:00:00Z" }),
    [
      inspectionUpdateFixture({ id: "u-1", kind: "scheduled", planned_on: "2027-01-20", time_from: "10:00:00", time_to: "12:00:00", author: { name: "Emma Carter", role_label: "Agent", is_me: true } }),
      inspectionUpdateFixture({ id: "u-2", kind: "comment", visibility: "landlords", body: "Boiler service due", author: { name: "James Anderson", role_label: "Landlord", is_me: false } }),
    ],
  );
  server.use(
    http.post("*/api/v1/inspections/:id/comments", async ({ request }) => {
      comment = await request.json();
      return HttpResponse.json(inspectionUpdateFixture({ id: "u-3" }), { status: 201 });
    }),
    http.patch("*/api/v1/inspections/:id", async ({ request }) => {
      patched = await request.json();
      return HttpResponse.json(inspectionFixture({ tenant_comments_enabled: true }));
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1" });
  expect(await screen.findByRole("heading", { name: "INS-00001 · Routine inspection" })).toBeInTheDocument();
  expect(screen.getByText("Planned for 20 Jan 2027, 10:00 to 12:00")).toBeInTheDocument();
  expect(screen.getByText("Asked for another time: Afternoons please")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Write report" })).toHaveAttribute("href", "/inspections/ins-1/report");
  expect(await screen.findByText("No report published yet")).toBeInTheDocument();
  const timeline = screen.getByRole("list", { name: "Timeline" });
  expect(within(timeline).getByText("You proposed a visit for 20 Jan 2027, 10:00 to 12:00")).toBeInTheDocument();
  expect(within(timeline).getByText("Not visible to tenants")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("switch", { name: "Tenant comments" }));
  await vi.waitFor(() => expect(patched).toEqual({ tenant_comments_enabled: true }));
  expect(screen.getByLabelText("Who can see it")).toHaveValue("landlords");
  await userEvent.click(screen.getByRole("button", { name: "Post comment" }));
  expect(await screen.findByText("Enter a comment of up to 2,000 characters")).toBeInTheDocument();
  await userEvent.type(screen.getByLabelText(/Add a comment/), "Keys with the porter");
  await userEvent.selectOptions(screen.getByLabelText("Who can see it"), "everyone");
  await userEvent.click(screen.getByRole("button", { name: "Post comment" }));
  await vi.waitFor(() => expect(comment).toEqual({ body: "Keys with the porter", report_version: null, audience: "everyone" }));
});

test("changing the date, cancelling and recording a visit that did not go ahead", async () => {
  signIn("agency_admin");
  const sent: Record<string, unknown> = {};
  inspectionServer(inspectionFixture({ can_mark_missed: true }));
  for (const path of ["schedule", "cancel", "missed"]) {
    server.use(
      http.post(`*/api/v1/inspections/:id/${path}`, async ({ request }) => {
        sent[path] = await request.json();
        return HttpResponse.json(inspectionFixture());
      }),
    );
  }
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1" });
  await user.click(await screen.findByRole("button", { name: "Change date" }));
  const dialog = screen.getByRole("dialog", { name: "Change date" });
  expect(within(dialog).getByLabelText("Date")).toHaveValue("2027-01-20");
  await user.clear(within(dialog).getByLabelText("Date"));
  await user.type(within(dialog).getByLabelText("Date"), "2099-02-01");
  await user.click(within(dialog).getByRole("button", { name: "Save new date" }));
  await vi.waitFor(() =>
    expect(sent.schedule).toEqual({ planned_on: "2099-02-01", time_from: "10:00", time_to: "12:00", notice_message: "Please leave the hall clear." }),
  );
  await user.click(screen.getByRole("button", { name: "Cancel visit" }));
  const cancel = screen.getByRole("dialog", { name: "Cancel visit" });
  await user.click(within(cancel).getByRole("button", { name: "Cancel visit" }));
  expect(within(cancel).getByText("Give a reason")).toBeInTheDocument();
  await user.type(within(cancel).getByLabelText(/Reason \(tenants will see this\)/), "Boiler replacement");
  await user.click(within(cancel).getByRole("button", { name: "Cancel visit" }));
  await vi.waitFor(() => expect(sent.cancel).toEqual({ reason: "Boiler replacement" }));
  await user.click(screen.getByRole("button", { name: "Did not go ahead" }));
  const missed = screen.getByRole("dialog", { name: "Did not go ahead" });
  expect(within(missed).getByRole("note")).toHaveTextContent("Only you and the landlords will see this");
  await user.type(within(missed).getByLabelText(/What happened\?/), "Nobody answered");
  await user.click(within(missed).getByRole("button", { name: "Record" }));
  await vi.waitFor(() => expect(sent.missed).toEqual({ reason: "Nobody answered" }));
});

test("a request shows who asked, with Schedule and Decline", async () => {
  signIn("agency_staff");
  let declined: unknown = null;
  inspectionServer(
    inspectionFixture({
      status: "requested",
      planned_on: null,
      time_from: null,
      time_to: null,
      can_cancel: false,
      can_decline: true,
      request: { requested_by_name: "James Anderson", requested_by_me: false, preferred_on: "2027-02-01", note: "Damp in the bathroom" },
    }),
  );
  server.use(
    http.post("*/api/v1/inspections/:id/decline", async ({ request }) => {
      declined = await request.json();
      return HttpResponse.json(inspectionFixture({ status: "cancelled" }));
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1" });
  expect(await screen.findByText("Requested by James Anderson on 10 Jan 2027")).toBeInTheDocument();
  expect(screen.getByText("Preferred date: 01 Feb 2027")).toBeInTheDocument();
  expect(screen.getByText("Damp in the bathroom")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Schedule" })).toHaveAttribute("href", "/inspections/new?request=ins-1");
  await userEvent.click(screen.getByRole("button", { name: "Decline" }));
  await userEvent.type(screen.getByLabelText(/Why are you declining\?/), "Inspected last month");
  await userEvent.click(screen.getByRole("button", { name: "Decline request" }));
  await vi.waitFor(() => expect(declined).toEqual({ reason: "Inspected last month" }));
});

test("a tenant reads the proposed visit and replies", async () => {
  signIn("tenant");
  const replies: unknown[] = [];
  let current = inspectionFixture({ level: "tenant", can_reply: true, can_comment: false, can_cancel: false, can_schedule: false, scheduled_by_label: "Agent", has_draft: null });
  server.use(
    http.get("*/api/v1/inspections/:id", () => HttpResponse.json(current)),
    http.get("*/api/v1/inspections/:id/updates", () => HttpResponse.json({ items: [], next_cursor: null })),
    http.post("*/api/v1/inspections/:id/response", async ({ request }) => {
      replies.push(await request.json());
      current = { ...current, tenant_response: "suits", tenant_response_at: "2027-01-15T09:00:00Z" };
      return HttpResponse.json(inspectionUpdateFixture({ kind: "response", response: "suits" }), { status: 201 });
    }),
  );
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1" });
  expect(await screen.findByText("Your agent has proposed an inspection visit on 20 Jan 2027, between 10:00 and 12:00.")).toBeInTheDocument();
  expect(screen.getByText("Purpose: Routine inspection")).toBeInTheDocument();
  expect(screen.getByText("Message from your agent:")).toBeInTheDocument();
  expect(screen.getByText("This app records the proposed visit and your reply. It does not decide whether a visit can go ahead.")).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "View tenancy" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Cancel visit" })).toBeNull();
  await user.click(screen.getByRole("button", { name: "Ask for another time" }));
  await user.click(screen.getByRole("button", { name: "Send reply" }));
  expect(screen.getByText("Say which times would suit you better")).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Cancel" }));
  await user.click(screen.getByRole("button", { name: "This time suits me" }));
  expect(await screen.findByText("You replied: This time suits me on 15 Jan 2027")).toBeInTheDocument();
  expect(replies).toEqual([{ response: "suits", note: "" }]);
  await user.click(screen.getByRole("button", { name: "Change reply" }));
  expect(screen.getByRole("button", { name: "Ask for another time" })).toBeInTheDocument();
});

test("an ended tenancy keeps the shared reports readable", async () => {
  signIn("tenant");
  inspectionServer(inspectionFixture({ level: "tenant", status: "completed", tenancy_status: "ended", can_reply: false, can_comment: false, latest_version: 1 }));
  server.use(http.get("*/api/v1/inspections/:id/reports", () => HttpResponse.json([reportItemFixture({ published_by: "Agent", shared_with_tenants_at: "2027-01-21T09:00:00Z" })])));
  renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1" });
  expect(await screen.findByText("This tenancy has ended. You can still read the shared reports.")).toBeInTheDocument();
  expect(await screen.findByText("Version 1, published 21 Jan 2027 by Agent")).toBeInTheDocument();
  expect(screen.queryByText("Shared with tenants")).toBeNull();
  expect(screen.getByRole("link", { name: "Read report" })).toHaveAttribute("href", "/inspections/ins-1/reports/1");
});

test("landlords acknowledge versions, read follow-ups and are told tenants will not see their comments", async () => {
  signIn("landlord");
  let acknowledged = "";
  inspectionServer(inspectionFixture({ level: "landlord", status: "completed", can_schedule: false, can_cancel: false, can_edit_report: false }));
  server.use(
    http.get("*/api/v1/inspections/:id/reports", () => HttpResponse.json([reportItemFixture({ version: 2 }), reportItemFixture({ my_acknowledgement: "2027-01-22T09:00:00Z" })])),
    http.get("*/api/v1/inspections/:id/follow-ups", () => HttpResponse.json([followUpFixture()])),
    http.post("*/api/v1/inspections/:id/reports/:version/acknowledge", ({ params }) => {
      acknowledged = String(params.version);
      return HttpResponse.json({ acknowledged_at: "2027-01-23T09:00:00Z" }, { status: 201 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1" });
  expect(await screen.findByText("You acknowledged this version on 22 Jan 2027")).toBeInTheDocument();
  expect(screen.getAllByRole("button", { name: "Acknowledge" })).toHaveLength(1);
  await userEvent.click(screen.getByRole("button", { name: "Acknowledge" }));
  await vi.waitFor(() => expect(acknowledged).toBe("2"));
  const followUps = screen.getByRole("list", { name: "Follow-ups" });
  expect(within(followUps).getByText("Bathroom: Dripping tap")).toBeInTheDocument();
  expect(within(followUps).queryByRole("button", { name: /Mark as done/ })).toBeNull();
  expect(screen.getByRole("note")).toHaveTextContent("Tenants will not see your comments");
  expect(screen.queryByRole("switch")).toBeNull();
});

test("the managing side marks a follow-up as done, here and in the Follow-ups list", async () => {
  signIn("agency_staff");
  const notes: unknown[] = [];
  inspectionServer(inspectionFixture({ status: "completed", latest_version: 1 }));
  server.use(
    http.get("*/api/v1/inspections/:id/follow-ups", () => HttpResponse.json([followUpFixture()])),
    http.get("*/api/v1/inspection-follow-ups", () => HttpResponse.json({ items: [followUpFixture({ in_latest_version: false })], next_cursor: null })),
    http.post("*/api/v1/inspection-follow-ups/:id/done", async ({ request }) => {
      notes.push(await request.json());
      return HttpResponse.json(followUpFixture({ status: "done" }));
    }),
  );
  const { unmount } = renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1" });
  await userEvent.click(await screen.findByRole("button", { name: "Mark as done: Bathroom" }));
  await userEvent.type(screen.getByLabelText(/What was done\?/), "Washer replaced");
  await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Mark as done" }));
  await vi.waitFor(() => expect(notes).toEqual([{ note: "Washer replaced" }]));
  unmount();
  renderWithProviders(<AppRoutes />, { route: "/inspections?tab=follow_ups" });
  const list = await screen.findByRole("list", { name: "Follow-ups" });
  expect(within(list).getByText("INS-00001 · 24 Riverside Apartments, London E14 2AB")).toBeInTheDocument();
  expect(within(list).getByText("Not in the latest version")).toBeInTheDocument();
  await userEvent.click(within(list).getByRole("button", { name: "Mark as done: Bathroom" }));
  await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Mark as done" }));
  await vi.waitFor(() => expect(notes).toEqual([{ note: "Washer replaced" }, { note: "" }]));
});

test("a purged inspection says so and offers no actions", async () => {
  signIn("agency_staff");
  inspectionServer(inspectionFixture({ status: "completed", purged: true, purged_at: "2033-06-01T03:00:00Z", notice_message: "", can_cancel: false, can_schedule: false }));
  renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1" });
  expect(
    await screen.findByText("The details of this inspection were removed under the retention policy on 01 Jun 2033. The reference, dates and status are kept."),
  ).toBeInTheDocument();
  expect(screen.queryByRole("switch")).toBeNull();
  expect(screen.queryByRole("link", { name: "Write report" })).toBeNull();
  expect(screen.queryByLabelText(/Add a comment/)).toBeNull();
});

test("cancelling moves focus to the status once the button has gone; a background change does not", async () => {
  signIn("agency_staff");
  let current = inspectionFixture();
  server.use(
    http.get("*/api/v1/inspections/:id", () => HttpResponse.json(current)),
    http.get("*/api/v1/inspections/:id/updates", () => HttpResponse.json({ items: [], next_cursor: null })),
    http.post("*/api/v1/inspections/:id/cancel", () => {
      current = inspectionFixture({ status: "cancelled", can_cancel: false, can_schedule: false });
      return HttpResponse.json(current);
    }),
  );
  const { unmount } = renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1" });
  await userEvent.click(await screen.findByRole("button", { name: "Cancel visit" }));
  await userEvent.type(screen.getByLabelText(/Reason/), "Ill");
  await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Cancel visit" }));
  await vi.waitFor(() => expect(screen.queryByRole("button", { name: "Cancel visit" })).toBeNull());
  await vi.waitFor(() => expect(screen.getAllByRole("status")[0]).toHaveFocus());
  unmount();

  current = inspectionFixture();
  const second = renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1" });
  const box = await screen.findByLabelText(/Add a comment/);
  await userEvent.click(box);
  current = inspectionFixture({ status: "cancelled", can_cancel: false });
  await second.queryClient.invalidateQueries({ queryKey: ["inspection", "ins-1"] });
  await vi.waitFor(() => expect(screen.getByText("Cancelled")).toBeInTheDocument());
  expect(box).toHaveFocus();
});
````

Diff for `frontend/src/pages/inspections/inspections.test.tsx`:

````diff
diff --git a/frontend/src/pages/inspections/inspections.test.tsx b/frontend/src/pages/inspections/inspections.test.tsx
index 40f7f8f..133b810 100644
--- a/frontend/src/pages/inspections/inspections.test.tsx
+++ b/frontend/src/pages/inspections/inspections.test.tsx
@@ -32,7 +32,7 @@ test("the managing side sees its tabs, rows, filters and the properties due an i
   expect(within(row).getByText("20 Jan 2027, 10:00 to 12:00 · Report v2 · Tenant: This time suits me")).toBeInTheDocument();
   expect(screen.getByRole("link", { name: "Schedule an inspection" })).toHaveAttribute("href", "/inspections/new");
   const tabs = screen.getByRole("navigation", { name: "Inspection lists" });
-  expect(within(tabs).getAllByRole("button").map((b) => b.textContent)).toEqual(["Upcoming", "Overdue", "Awaiting report", "Requests", "All"]);
+  expect(within(tabs).getAllByRole("button").map((b) => b.textContent)).toEqual(["Upcoming", "Overdue", "Awaiting report", "Requests", "All", "Follow-ups"]);
   expect(asked[0].get("bucket")).toBe("upcoming");
   await userEvent.click(within(tabs).getByRole("button", { name: "Overdue" }));
   await vi.waitFor(() => expect(asked.at(-1)?.get("bucket")).toBe("overdue"));
@@ -52,7 +52,7 @@ test("landlords request and tenants see their two lists without filters or repli
   expect(await screen.findByText("No inspections yet")).toBeInTheDocument();
   expect(screen.getByRole("link", { name: "Request an inspection" })).toBeInTheDocument();
   const tabs = screen.getByRole("navigation", { name: "Inspection lists" });
-  expect(within(tabs).getAllByRole("button").map((b) => b.textContent)).toEqual(["Upcoming", "Overdue", "To acknowledge", "Requests", "All"]);
+  expect(within(tabs).getAllByRole("button").map((b) => b.textContent)).toEqual(["Upcoming", "Overdue", "To acknowledge", "Requests", "All", "Follow-ups"]);
   unmount();
 
   signIn("tenant");
````

Diff for `frontend/src/test/fixtures.ts`:

````diff
diff --git a/frontend/src/test/fixtures.ts b/frontend/src/test/fixtures.ts
index aab599b..b355785 100644
--- a/frontend/src/test/fixtures.ts
+++ b/frontend/src/test/fixtures.ts
@@ -857,3 +857,61 @@ export function inspectionFixture(overrides: Partial<Schemas["InspectionOut"]> =
     ...overrides,
   };
 }
+
+export function inspectionUpdateFixture(overrides: Partial<Schemas["InspectionUpdateOut"]> = {}): Schemas["InspectionUpdateOut"] {
+  return {
+    id: "iu-1",
+    kind: "comment",
+    visibility: "everyone",
+    author: { name: "Emma Carter", role_label: "Agent", is_me: false },
+    planned_on: null,
+    time_from: null,
+    time_to: null,
+    response: null,
+    report_version: null,
+    comments_enabled: null,
+    follow_up_id: null,
+    issue_reference: null,
+    body: "",
+    blanked: false,
+    created_at: "2027-01-14T10:30:00Z",
+    ...overrides,
+  };
+}
+
+export function reportItemFixture(overrides: Partial<Schemas["ReportListItem"]> = {}): Schemas["ReportListItem"] {
+  return {
+    version: 1,
+    conducted_on: "2027-01-20",
+    published_at: "2027-01-21T09:00:00Z",
+    published_by: "Emma Carter",
+    shared_with_tenants_at: null,
+    change_note: "",
+    observations_total: 1,
+    my_acknowledgement: null,
+    purged: false,
+    ...overrides,
+  };
+}
+
+export function followUpFixture(overrides: Partial<Schemas["FollowUpOut"]> = {}): Schemas["FollowUpOut"] {
+  return {
+    id: "fu-1",
+    inspection_id: "ins-1",
+    inspection_reference: "INS-00001",
+    property_id: "p-riverside",
+    address: "24 Riverside Apartments, London E14 2AB",
+    room_name: "Bathroom",
+    observation_text: "Dripping tap",
+    severity: "attention",
+    raised_in_version: 1,
+    in_latest_version: true,
+    status: "open",
+    done_note: "",
+    done_by_name: null,
+    done_at: null,
+    issue: null,
+    created_at: "2027-01-21T09:00:00Z",
+    ...overrides,
+  };
+}
````

Diff for `frontend/src/test/handlers.ts`:

````diff
diff --git a/frontend/src/test/handlers.ts b/frontend/src/test/handlers.ts
index 6be7166..f2b9d21 100644
--- a/frontend/src/test/handlers.ts
+++ b/frontend/src/test/handlers.ts
@@ -51,6 +51,9 @@ export const handlers = [
   http.get("*/api/v1/inspections", () => HttpResponse.json({ items: [], next_cursor: null })),
   http.get("*/api/v1/inspections/due-properties", () => HttpResponse.json({ items: [], next_cursor: null })),
   http.get("*/api/v1/inspections/last-message", () => HttpResponse.json({ notice_message: "" })),
+  http.get("*/api/v1/inspections/:inspectionId/reports", () => HttpResponse.json([])),
+  http.get("*/api/v1/inspections/:inspectionId/follow-ups", () => HttpResponse.json([])),
+  http.get("*/api/v1/inspection-follow-ups", () => HttpResponse.json({ items: [], next_cursor: null })),
   // S-F3: landlords' property pages ask who can access the property; 404 means the card stays hidden.
   http.get("*/api/v1/properties/:propertyId/access", () =>
     HttpResponse.json({ type: "not-found", title: "Not found", status: 404 }, { status: 404 }),
````

- [ ] **Step 2: Run them and see them fail**

```bash
export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"
cd frontend && npx vitest run src/pages/inspections
```

Expected: 11 failed, 5 passed in the verified run: the nine detail tests fail (`/inspections/:inspectionId` is not found) and the two list tests fail on the missing "Follow-ups" tab.

- [ ] **Step 3: Implement**

New file `frontend/src/pages/inspections/CommentBox.tsx`:

````tsx
import { useMutation } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { api } from "@/api/client";
import { fieldErrors, unwrap } from "@/api/errors";
import { Button, FormError, SelectField, TextArea } from "@/ui";
import { MAX_COMMENT } from "./labels";

const AUDIENCES = [
  { value: "landlords", label: "Landlords only" },
  { value: "everyone", label: "Landlords and tenants" },
];

/** A comment on the inspection or on one report version (spec D14): the managing side chooses the
 * audience, landlords' comments never reach tenants. */
export function CommentBox({
  inspectionId,
  level,
  version,
  label = "Add a comment",
  onPosted,
}: {
  inspectionId: string;
  level: "manage" | "landlord" | "tenant";
  version?: number;
  label?: string;
  onPosted: () => Promise<void>;
}) {
  const [body, setBody] = useState("");
  const [audience, setAudience] = useState<"landlords" | "everyone">("landlords");
  const [problem, setProblem] = useState<string | undefined>();
  const [posted, setPosted] = useState(false);
  const box = useRef<HTMLTextAreaElement>(null);
  const post = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/inspections/{inspection_id}/comments", {
          params: { path: { inspection_id: inspectionId } },
          body: { body, report_version: version ?? null, audience },
        }),
      ),
    onSuccess: async () => {
      setBody("");
      setProblem(undefined);
      setPosted(true);
      box.current?.focus();
      await onPosted();
    },
  });
  const server = fieldErrors(post.error).body;
  return (
    <form
      noValidate
      className="space-y-3 rounded-card border border-line bg-white p-4"
      onSubmit={(e) => {
        e.preventDefault();
        const length = body.trim().length;
        if (length === 0 || length > MAX_COMMENT) setProblem("Enter a comment of up to 2,000 characters");
        else post.mutate();
      }}
    >
      <TextArea
        label={label}
        name="body"
        value={body}
        onChange={(v) => {
          setBody(v);
          setPosted(false);
        }}
        inputRef={box}
        maxLength={MAX_COMMENT}
        rows={3}
        required
        error={problem ?? server}
      />
      {level === "manage" && (
        <SelectField label="Who can see it" name="audience" value={audience} onChange={(v) => setAudience(v as "landlords" | "everyone")} options={AUDIENCES} />
      )}
      {level === "landlord" && <p role="note" className="text-xs text-body">Tenants will not see your comments</p>}
      <FormError error={post.error && !server ? post.error : null} fallback="Could not post the comment" />
      <p role="status" className="sr-only">
        {posted ? "Comment posted" : ""}
      </p>
      <Button type="submit" loading={post.isPending}>
        Post comment
      </Button>
    </form>
  );
}
````

New file `frontend/src/pages/inspections/FollowUps.tsx`:

````tsx
import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "@/api/client";
import { unwrap } from "@/api/errors";
import type { components } from "@/api/schema";
import { formatDate } from "@/lib/format";
import { Badge, Button } from "@/ui";
import { SEVERITIES } from "./labels";
import { NoteDialog } from "./NoteDialog";

export type FollowUp = components["schemas"]["FollowUpOut"];

function FollowUpRow({ item, manage, showInspection, onDone }: { item: FollowUp; manage: boolean; showInspection: boolean; onDone: () => Promise<void> }) {
  const [open, setOpen] = useState(false);
  const done = useMutation({
    mutationFn: async (note: string) =>
      unwrap(await api.POST("/api/v1/inspection-follow-ups/{follow_up_id}/done", { params: { path: { follow_up_id: item.id } }, body: { note } })),
    onSuccess: async () => {
      setOpen(false);
      await onDone();
    },
  });
  const [severity, tone] = SEVERITIES[item.severity ?? ""] ?? ["", "gray"];
  return (
    <li className="space-y-1 py-3 text-sm">
      <p className="font-semibold text-navy">{`${item.room_name}: ${item.observation_text}`}</p>
      {showInspection && <p className="text-xs text-body">{`${item.inspection_reference} · ${item.address}`}</p>}
      <p className="flex flex-wrap items-center gap-2 text-xs text-body">
        {severity && <Badge tone={tone}>{severity}</Badge>}
        <span>{`Raised in version ${item.raised_in_version}`}</span>
        {!item.in_latest_version && <span>Not in the latest version</span>}
        <Badge tone={item.status === "done" ? "green" : "amber"}>{item.status === "done" ? "Done" : "Open"}</Badge>
      </p>
      {item.status === "done" && (
        <p className="text-xs text-body">
          {`Done${item.done_by_name ? ` by ${item.done_by_name}` : ""}${item.done_at ? ` on ${formatDate(item.done_at)}` : ""}`}
          {item.done_note ? `: ${item.done_note}` : ""}
        </p>
      )}
      {item.issue && <p className="text-xs text-body">{`Issue ${item.issue.reference}: ${item.issue.status}`}</p>}
      {manage && item.status === "open" && (
        <Button variant="secondary" onClick={() => setOpen(true)} aria-label={`Mark as done: ${item.room_name}`}>
          Mark as done
        </Button>
      )}
      {open && (
        <NoteDialog
          title="Mark as done"
          label="What was done? (optional)"
          submitLabel="Mark as done"
          field="note"
          required={false}
          saving={done.isPending}
          error={done.error}
          onSave={(note) => done.mutate(note)}
          onClose={() => {
            setOpen(false);
            done.reset();
          }}
        />
      )}
    </li>
  );
}

/** Follow-up actions from flagged observations (spec 7.5): read only for landlords. */
export function FollowUpList({ items, manage, showInspection = false, onDone }: { items: FollowUp[]; manage: boolean; showInspection?: boolean; onDone: () => Promise<void> }) {
  if (items.length === 0) return <p className="text-sm text-body">No follow-ups</p>;
  return (
    <ul aria-label="Follow-ups" className="divide-y divide-surface">
      {items.map((f) => (
        <FollowUpRow key={f.id} item={f} manage={manage} showInspection={showInspection} onDone={onDone} />
      ))}
    </ul>
  );
}
````

New file `frontend/src/pages/inspections/InspectionDetail.tsx`:

````tsx
import { useInfiniteQuery, useMutation, useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState, type RefObject } from "react";
import { Link, useParams } from "react-router-dom";
import { api } from "@/api/client";
import { fieldErrors, unwrap } from "@/api/errors";
import { useSelfManaged } from "@/auth/workspace";
import { formatDate, todayIso } from "@/lib/format";
import { Button, Card, Dialog, FormError, LoadError, PageHeader, Spinner } from "@/ui";
import { CommentBox } from "./CommentBox";
import { FollowUpList } from "./FollowUps";
import { InspectionTimeline } from "./InspectionTimeline";
import { InspectionStatusBadge } from "./InspectionsList";
import { NOTICE_NOTE, VisitFields, visitProblems } from "./InspectionNew";
import { REPLIES, agentWord, hhmm, purposeText, visitText } from "./labels";
import { NoteDialog } from "./NoteDialog";
import { inspectionKey, type Inspection, useRefreshInspections } from "./queries";

type Refresh = () => Promise<void>;

function useInspection(id: string) {
  return useQuery({
    queryKey: inspectionKey(id),
    queryFn: async () => unwrap(await api.GET("/api/v1/inspections/{inspection_id}", { params: { path: { inspection_id: id } } })),
  });
}

/** "The details of this inspection were removed under the retention policy on {date}." */
export function PurgedNote({ purgedAt }: { purgedAt: string }) {
  return (
    <div role="note" className="rounded-card border border-line bg-surface p-4 text-sm text-body">
      {`The details of this inspection were removed under the retention policy on ${formatDate(purgedAt)}. The reference, dates and status are kept.`}
    </div>
  );
}

function RescheduleDialog({ inspection, onClose, onDone }: { inspection: Inspection; onClose: () => void; onDone: Refresh }) {
  const [visit, setVisit] = useState({
    date: inspection.planned_on ?? "",
    from: hhmm(inspection.time_from),
    to: hhmm(inspection.time_to),
    message: inspection.notice_message,
  });
  const [problems, setProblems] = useState<Record<string, string | undefined>>({});
  const save = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/inspections/{inspection_id}/schedule", {
          params: { path: { inspection_id: inspection.id } },
          body: { planned_on: visit.date, time_from: visit.from || null, time_to: visit.to || null, notice_message: visit.message },
        }),
      ),
    onSuccess: async () => {
      onClose();
      await onDone();
    },
  });
  const errors = { ...fieldErrors(save.error), ...Object.fromEntries(Object.entries(problems).filter(([, v]) => v)) };
  return (
    <Dialog open title="Change date" onClose={onClose}>
      <form
        noValidate
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          const found = visitProblems(visit);
          if (visit.date && visit.date < todayIso()) found.planned_on = "This visit date has passed";
          setProblems(found);
          if (Object.values(found).every((v) => !v)) save.mutate();
        }}
      >
        <VisitFields date={visit.date} from={visit.from} to={visit.to} message={visit.message} onChange={(c) => setVisit((v) => ({ ...v, ...c }))} errors={errors} past={false} />
        <p role="note" className="text-xs text-body">{NOTICE_NOTE}</p>
        <FormError error={Object.keys(fieldErrors(save.error)).length ? null : save.error} fallback="Could not change the date" />
        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" loading={save.isPending}>
            Save new date
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

type Action = "reschedule" | "cancel" | "missed" | "decline" | null;

function useAction(inspection: Inspection, path: "cancel" | "missed" | "decline", done: () => void, refresh: Refresh) {
  return useMutation({
    mutationFn: async (reason: string) =>
      unwrap(
        await api.POST(`/api/v1/inspections/{inspection_id}/${path}`, {
          params: { path: { inspection_id: inspection.id } },
          body: { reason },
        }),
      ),
    onSuccess: async () => {
      done();
      await refresh();
    },
  });
}

function Header({ inspection, statusRef, onChange }: { inspection: Inspection; statusRef: RefObject<HTMLDivElement>; onChange: Refresh }) {
  const [action, setAction] = useState<Action>(null);
  const close = () => setAction(null);
  const cancel = useAction(inspection, "cancel", close, onChange);
  const missed = useAction(inspection, "missed", close, onChange);
  const decline = useAction(inspection, "decline", close, onChange);
  const manage = inspection.level === "manage";
  const toggle = useMutation({
    mutationFn: async (enabled: boolean) =>
      unwrap(
        await api.PATCH("/api/v1/inspections/{inspection_id}", {
          params: { path: { inspection_id: inspection.id } },
          body: { tenant_comments_enabled: enabled },
        }),
      ),
    onSuccess: onChange,
  });
  const live = !inspection.purged;
  return (
    <Card>
      <div ref={statusRef} tabIndex={-1} role="status" className="flex flex-wrap items-center gap-2 outline-none">
        <InspectionStatusBadge status={inspection.status} />
        <span className="text-sm font-semibold text-navy">{purposeText(inspection.purpose, inspection.purpose_label)}</span>
      </div>
      <dl className="mt-3 space-y-1 text-sm text-body">
        <div>
          <dt className="sr-only">Address</dt>
          <dd className="font-semibold text-navy">{inspection.address}</dd>
        </div>
        {inspection.tenancy_id && inspection.level !== "tenant" && (
          <div>
            <dt className="sr-only">Tenancy</dt>
            <dd>
              <Link className="font-semibold text-primary" to={`/tenancies/${inspection.tenancy_id}`}>
                View tenancy
              </Link>
            </dd>
          </div>
        )}
        {inspection.planned_on && (
          <div>
            <dt className="sr-only">Visit</dt>
            <dd>{`Planned for ${visitText(inspection)}`}</dd>
          </div>
        )}
        {inspection.scheduled_by_label && (
          <div>
            <dt className="sr-only">Arranged by</dt>
            <dd>{`Arranged by ${inspection.scheduled_by_label}`}</dd>
          </div>
        )}
        {inspection.closed_reason && (
          <div>
            <dt className="sr-only">Reason</dt>
            <dd>{`Reason: ${inspection.closed_reason}`}</dd>
          </div>
        )}
      </dl>
      {manage && live && (
        <div className="mt-3 flex flex-wrap gap-2">
          {inspection.can_schedule && inspection.status === "scheduled" && (
            <Button variant="secondary" onClick={() => setAction("reschedule")}>
              Change date
            </Button>
          )}
          {inspection.can_cancel && (
            <Button variant="secondary" onClick={() => setAction("cancel")}>
              Cancel visit
            </Button>
          )}
          {inspection.can_mark_missed && (
            <Button variant="secondary" onClick={() => setAction("missed")}>
              Did not go ahead
            </Button>
          )}
        </div>
      )}
      {manage && live && (
        <div className="mt-3 flex items-center gap-3 text-sm">
          <span id="comments-label" className="font-semibold text-navy">Tenant comments</span>
          <button
            type="button"
            role="switch"
            aria-checked={inspection.tenant_comments_enabled}
            aria-labelledby="comments-label"
            disabled={toggle.isPending}
            onClick={() => toggle.mutate(!inspection.tenant_comments_enabled)}
            className="min-h-11 rounded-xl px-3 font-semibold text-primary ring-1 ring-line"
          >
            {inspection.tenant_comments_enabled ? "On" : "Off"}
          </button>
          <FormError error={toggle.error} fallback="Could not change the setting" />
        </div>
      )}
      {inspection.request && (
        <div className="mt-4 rounded-xl bg-surface p-3 text-sm text-body">
          <p className="font-semibold text-navy">
            {`Requested by ${inspection.request.requested_by_me ? "you" : inspection.request.requested_by_name} on ${formatDate(inspection.created_at)}`}
          </p>
          {inspection.request.preferred_on && <p>{`Preferred date: ${formatDate(inspection.request.preferred_on)}`}</p>}
          {inspection.request.note && <p className="whitespace-pre-wrap break-words">{inspection.request.note}</p>}
          {manage && live && inspection.status === "requested" && (
            <div className="mt-2 flex flex-wrap gap-2">
              <Link to={`/inspections/new?request=${inspection.id}`} className="inline-flex h-11 items-center rounded-xl bg-primary px-4 text-sm font-semibold text-white">
                Schedule
              </Link>
              {inspection.can_decline && (
                <Button variant="secondary" onClick={() => setAction("decline")}>
                  Decline
                </Button>
              )}
            </div>
          )}
        </div>
      )}
      {action === "reschedule" && <RescheduleDialog inspection={inspection} onClose={close} onDone={onChange} />}
      {action === "cancel" && (
        <NoteDialog title="Cancel visit" label="Reason (tenants will see this)" submitLabel="Cancel visit" field="reason" required saving={cancel.isPending} error={cancel.error} onSave={(r) => cancel.mutate(r)} onClose={close} />
      )}
      {action === "missed" && (
        <NoteDialog
          title="Did not go ahead"
          label="What happened?"
          submitLabel="Record"
          field="reason"
          required
          note="Only you and the landlords will see this"
          saving={missed.isPending}
          error={missed.error}
          onSave={(r) => missed.mutate(r)}
          onClose={close}
        />
      )}
      {action === "decline" && (
        <NoteDialog title="Decline request" label="Why are you declining?" submitLabel="Decline request" field="reason" required saving={decline.isPending} error={decline.error} onSave={(r) => decline.mutate(r)} onClose={close} />
      )}
    </Card>
  );
}

function TenantReplies({ inspection }: { inspection: Inspection }) {
  if (inspection.status !== "scheduled" || !inspection.tenancy_id || inspection.tenant_response === null) return null;
  const text =
    inspection.tenant_response === "another_time"
      ? `${REPLIES.another_time}${inspection.tenant_response_note ? `: ${inspection.tenant_response_note}` : ""}`
      : REPLIES[inspection.tenant_response];
  return (
    <Card title="Tenant replies">
      <p className="text-sm text-navy">{text}</p>
      {inspection.tenant_response_at && <p className="text-xs text-body">{formatDate(inspection.tenant_response_at)}</p>}
    </Card>
  );
}

/** What a tenant sees about a proposed visit, and the reply buttons (spec 7.3, D8). */
function TenantNotice({ inspection, onChange }: { inspection: Inspection; onChange: Refresh }) {
  const selfManaged = useSelfManaged();
  const [asking, setAsking] = useState(false);
  const [changing, setChanging] = useState(false);
  const reply = useMutation({
    mutationFn: async (body: { response: "suits" | "another_time"; note: string }) =>
      unwrap(await api.POST("/api/v1/inspections/{inspection_id}/response", { params: { path: { inspection_id: inspection.id } }, body })),
    onSuccess: async () => {
      setAsking(false);
      setChanging(false);
      await onChange();
    },
  });
  if (inspection.status !== "scheduled" || !inspection.planned_on) return null;
  const agent = agentWord(selfManaged, true);
  const when =
    inspection.time_from && inspection.time_to
      ? `on ${formatDate(inspection.planned_on)}, between ${hhmm(inspection.time_from)} and ${hhmm(inspection.time_to)}`
      : `on ${formatDate(inspection.planned_on)}`;
  const replied = inspection.tenant_response && inspection.tenant_response !== "none" && inspection.tenant_response_at;
  return (
    <Card>
      <p className="text-sm font-semibold text-navy">{`${agent} has proposed an inspection visit ${when}.`}</p>
      <p className="mt-1 text-sm text-body">{`Purpose: ${purposeText(inspection.purpose, inspection.purpose_label)}`}</p>
      {inspection.notice_message && (
        <div className="mt-2 text-sm">
          <p className="font-semibold text-navy">{`Message from ${agentWord(selfManaged)}:`}</p>
          <p className="whitespace-pre-wrap break-words text-body">{inspection.notice_message}</p>
        </div>
      )}
      <p className="mt-3 text-xs text-body">This app records the proposed visit and your reply. It does not decide whether a visit can go ahead.</p>
      {inspection.can_reply && replied && !changing ? (
        <div className="mt-3 flex flex-wrap items-center gap-2 text-sm">
          <p role="status">{`You replied: ${REPLIES[inspection.tenant_response ?? "none"]} on ${formatDate(inspection.tenant_response_at ?? "")}`}</p>
          <Button variant="secondary" onClick={() => setChanging(true)}>
            Change reply
          </Button>
        </div>
      ) : (
        inspection.can_reply && (
          <div className="mt-3 flex flex-wrap gap-2">
            <Button loading={reply.isPending && !asking} onClick={() => reply.mutate({ response: "suits", note: "" })}>
              This time suits me
            </Button>
            <Button variant="secondary" onClick={() => setAsking(true)}>
              Ask for another time
            </Button>
          </div>
        )
      )}
      <FormError error={asking ? null : reply.error} fallback="Could not send your reply" />
      {asking && (
        <NoteDialog
          title="Ask for another time"
          label="Which times would suit you better?"
          submitLabel="Send reply"
          field="note"
          required
          missing="Say which times would suit you better"
          saving={reply.isPending}
          error={reply.error}
          onSave={(note) => reply.mutate({ response: "another_time", note })}
          onClose={() => {
            setAsking(false);
            reply.reset();
          }}
        />
      )}
    </Card>
  );
}

function Reports({ inspection, onChange }: { inspection: Inspection; onChange: Refresh }) {
  const reports = useQuery({
    queryKey: [...inspectionKey(inspection.id), "reports"],
    queryFn: async () => unwrap(await api.GET("/api/v1/inspections/{inspection_id}/reports", { params: { path: { inspection_id: inspection.id } } })),
  });
  const acknowledge = useMutation({
    mutationFn: async (version: number) =>
      unwrap(await api.POST("/api/v1/inspections/{inspection_id}/reports/{version}/acknowledge", { params: { path: { inspection_id: inspection.id, version } } })),
    onSuccess: onChange,
  });
  const versions = reports.data ?? [];
  const manage = inspection.level === "manage";
  const editLabel = versions.length > 0 ? "Publish a correction" : inspection.has_draft ? "Edit draft" : "Write report";
  if (!manage && versions.length === 0) return null;
  return (
    <Card title="Reports">
      {reports.isPending ? (
        <Spinner />
      ) : reports.error ? (
        <LoadError error={reports.error} thing="reports" onRetry={() => void reports.refetch()} />
      ) : versions.length === 0 ? (
        <p className="text-sm text-body">No report published yet</p>
      ) : (
        <ul aria-label="Report versions" className="divide-y divide-surface">
          {versions.map((v) => (
            <li key={v.version} className="flex flex-wrap items-center justify-between gap-2 py-3 text-sm">
              <span>
                <span className="block font-semibold text-navy">{`Version ${v.version}, published ${formatDate(v.published_at)} by ${v.published_by}`}</span>
                {inspection.level !== "tenant" && (
                  <span className="block text-xs text-body">{v.shared_with_tenants_at ? "Shared with tenants" : "Not shared"}</span>
                )}
                {v.my_acknowledgement && <span className="block text-xs text-body">{`You acknowledged this version on ${formatDate(v.my_acknowledgement)}`}</span>}
              </span>
              <span className="flex flex-wrap gap-2">
                <Link className="inline-flex min-h-11 items-center font-semibold text-primary" to={`/inspections/${inspection.id}/reports/${v.version}`}>
                  Read report
                </Link>
                {inspection.level === "landlord" && !v.my_acknowledgement && !v.purged && (
                  <Button variant="secondary" loading={acknowledge.isPending && acknowledge.variables === v.version} onClick={() => acknowledge.mutate(v.version)}>
                    Acknowledge
                  </Button>
                )}
              </span>
            </li>
          ))}
        </ul>
      )}
      <FormError error={acknowledge.error} fallback="Could not acknowledge the report" />
      {manage && inspection.can_edit_report && !inspection.purged && (
        <Link to={`/inspections/${inspection.id}/report`} className="mt-3 inline-flex h-11 items-center rounded-xl bg-primary px-4 text-sm font-semibold text-white">
          {editLabel}
        </Link>
      )}
    </Card>
  );
}

function FollowUpsPanel({ inspection, onChange }: { inspection: Inspection; onChange: Refresh }) {
  const followUps = useQuery({
    queryKey: [...inspectionKey(inspection.id), "follow-ups"],
    queryFn: async () => unwrap(await api.GET("/api/v1/inspections/{inspection_id}/follow-ups", { params: { path: { inspection_id: inspection.id } } })),
  });
  const items = followUps.data ?? [];
  if (items.length === 0) return null;
  return (
    <Card title="Follow-ups">
      <FollowUpList items={items} manage={inspection.level === "manage" && !inspection.purged} onDone={onChange} />
    </Card>
  );
}

/** One inspection (spec 8b, section 11), as the managing side, a landlord or a tenant sees it. */
export function InspectionDetail() {
  const { inspectionId = "" } = useParams();
  const inspection = useInspection(inspectionId);
  const refresh = useRefreshInspections();
  const updates = useInfiniteQuery({
    queryKey: [...inspectionKey(inspectionId), "updates"],
    initialPageParam: null as string | null,
    queryFn: async ({ pageParam }) =>
      unwrap(
        await api.GET("/api/v1/inspections/{inspection_id}/updates", {
          params: { path: { inspection_id: inspectionId }, query: { cursor: pageParam ?? undefined, limit: 50 } },
        }),
      ),
    getNextPageParam: (last) => last.next_cursor ?? null,
  });
  const statusRef = useRef<HTMLDivElement>(null);
  const status = inspection.data?.status;
  const previous = useRef(status);
  // An action that changes the status closes its dialog and can drop focus: put it at the status.
  // A background refetch leaves focus where it is (the 8a ruling).
  useEffect(() => {
    const lost = !document.activeElement || document.activeElement === document.body;
    if (previous.current !== undefined && status !== previous.current && lost) statusRef.current?.focus();
    previous.current = status;
  }, [status]);
  if (inspection.isPending) return <Spinner />;
  if (inspection.error) return <LoadError error={inspection.error} thing="inspection" onRetry={() => void inspection.refetch()} />;
  const i = inspection.data;
  const after = async () => {
    await refresh(i.id);
  };
  const ended = i.level === "tenant" && i.tenancy_status !== null && i.tenancy_status !== "active";
  return (
    <div className="space-y-4">
      <PageHeader title={`${i.reference} · ${purposeText(i.purpose, i.purpose_label)}`} back="/inspections" />
      {i.purged_at && <PurgedNote purgedAt={i.purged_at} />}
      {i.level === "tenant" && !i.purged && <TenantNotice inspection={i} onChange={after} />}
      <Header inspection={i} statusRef={statusRef} onChange={after} />
      {ended && (
        <div role="note" className="rounded-card border border-line bg-surface p-4 text-sm text-body">
          This tenancy has ended. You can still read the shared reports.
        </div>
      )}
      {i.level !== "tenant" && <TenantReplies inspection={i} />}
      <Reports inspection={i} onChange={after} />
      {i.level !== "tenant" && <FollowUpsPanel inspection={i} onChange={after} />}
      {updates.isPending ? (
        <Spinner />
      ) : updates.error ? (
        <LoadError error={updates.error} thing="timeline" onRetry={() => void updates.refetch()} />
      ) : (
        <InspectionTimeline updates={(updates.data?.pages ?? []).flatMap((p) => p.items)} />
      )}
      {updates.hasNextPage && (
        <Button variant="secondary" className="w-full" loading={updates.isFetchingNextPage} onClick={() => void updates.fetchNextPage()}>
          Load more
        </Button>
      )}
      {i.can_comment && !i.purged && <CommentBox inspectionId={i.id} level={i.level} onPosted={after} />}
    </div>
  );
}
````

New file `frontend/src/pages/inspections/InspectionTimeline.tsx`:

````tsx
import { formatDateTime } from "@/lib/format";
import { REPLIES, visitText } from "./labels";
import type { InspectionUpdate } from "./queries";

/** The headline of one entry: "Emma Carter proposed a visit for 20 Jan 2027, 10:00 to 12:00". */
export function updateHeadline(u: InspectionUpdate): string {
  const who = u.author.is_me ? "You" : u.author.name;
  const version = u.report_version ?? "";
  switch (u.kind) {
    case "requested":
      return `${who} requested this inspection`;
    case "scheduled":
      return `${who} proposed a visit for ${visitText(u)}`;
    case "rescheduled":
      return `${who} changed the proposed visit to ${visitText(u)}`;
    case "response":
      return `${who} replied: ${REPLIES[u.response ?? "none"]}`;
    case "declined":
      return `${who} declined the request`;
    case "cancelled":
      return `${who} cancelled the inspection`;
    case "missed":
      return `${who} recorded that the visit did not go ahead`;
    case "published":
      return `${who} published report version ${version}`;
    case "shared":
      return `${who} shared report version ${version} with the tenants`;
    case "comments_setting":
      return `${who} turned tenant comments ${u.comments_enabled ? "on" : "off"}`;
    case "follow_up_done":
      return `${who} marked a follow-up as done`;
    case "issue_created":
      return `${who} created issue ${u.issue_reference ?? ""}`;
    default:
      return u.report_version ? `${who} commented on version ${version}` : who;
  }
}

/** Oldest to newest; entries for landlords only are marked for the people who see them. */
export function InspectionTimeline({ updates }: { updates: InspectionUpdate[] }) {
  if (updates.length === 0) return null;
  return (
    <ol aria-label="Timeline" className="space-y-3">
      {updates.map((u) => (
        <li key={u.id} aria-label={updateHeadline(u)} className="space-y-2 rounded-card border border-line bg-white p-3">
          <p className="text-xs text-body">
            <span className="font-semibold text-navy">{updateHeadline(u)}</span> · {u.author.role_label} · {formatDateTime(u.created_at)}
            {u.visibility === "landlords" && <span className="ml-2 font-semibold text-warning">Not visible to tenants</span>}
          </p>
          {u.blanked ? (
            <p className="text-sm italic text-body">This entry was removed under the retention policy.</p>
          ) : (
            u.body && <p className="whitespace-pre-wrap break-words text-sm text-navy">{u.body}</p>
          )}
        </li>
      ))}
    </ol>
  );
}
````

Diff for `frontend/src/pages/inspections/InspectionsList.tsx`:

````diff
diff --git a/frontend/src/pages/inspections/InspectionsList.tsx b/frontend/src/pages/inspections/InspectionsList.tsx
index 79f2f68..7afd019 100644
--- a/frontend/src/pages/inspections/InspectionsList.tsx
+++ b/frontend/src/pages/inspections/InspectionsList.tsx
@@ -9,7 +9,8 @@ import { Badge, Button, Card, EmptyState, LinkRow, PageHeader, SelectField, Spin
 import { Forbidden } from "../Forbidden";
 import { options } from "../cases/labels";
 import { PURPOSES, REPLIES, STATUSES, purposeText, visitText } from "./labels";
-import { INSPECTIONS_KEY, type InspectionBucket, type InspectionItem } from "./queries";
+import { FollowUpList, type FollowUp } from "./FollowUps";
+import { INSPECTIONS_KEY, type InspectionBucket, type InspectionItem, useRefreshInspections } from "./queries";
 
 const LINK = "inline-flex h-11 w-full items-center justify-center rounded-xl bg-primary px-4 text-sm font-semibold text-white hover:bg-primary-dark md:w-auto";
 
@@ -21,6 +22,7 @@ const MANAGE_TABS: Tab[] = [
   { key: "awaiting_report", label: "Awaiting report", bucket: "awaiting_report" },
   { key: "requests", label: "Requests", bucket: "requests" },
   { key: "all", label: "All" },
+  { key: "follow_ups", label: "Follow-ups" },
 ];
 const LANDLORD_TABS: Tab[] = [
   { key: "upcoming", label: "Upcoming", bucket: "upcoming" },
@@ -28,6 +30,7 @@ const LANDLORD_TABS: Tab[] = [
   { key: "to_acknowledge", label: "To acknowledge", bucket: "awaiting_acknowledgement" },
   { key: "requests", label: "Requests", bucket: "requests" },
   { key: "all", label: "All" },
+  { key: "follow_ups", label: "Follow-ups" },
 ];
 const TENANT_TABS: Tab[] = [
   { key: "upcoming", label: "Upcoming", bucket: "upcoming" },
@@ -96,6 +99,31 @@ function DueProperties({ manage }: { manage: boolean }) {
   );
 }
 
+/** Open follow-ups across inspections (the "Follow-ups" filter, spec 8b, section 11). */
+function FollowUpsTab({ manage, property }: { manage: boolean; property: string }) {
+  const refresh = useRefreshInspections();
+  const list = useCursorList<FollowUp>([...INSPECTIONS_KEY, "follow-ups", property], async (cursor) =>
+    unwrap(
+      await api.GET("/api/v1/inspection-follow-ups", {
+        params: { query: { status: "open", property_id: property || undefined, cursor: cursor ?? undefined, limit: 25 } },
+      }),
+    ),
+  );
+  if (list.isLoading) return <Spinner />;
+  if (list.error && list.items.length === 0) return <EmptyState title="Couldn't load follow-ups" text={errorText(list.error, "Please try again.")} />;
+  if (list.items.length === 0) return <EmptyState title="No open follow-ups" text="Observations flagged for follow-up in a published report appear here." />;
+  return (
+    <Card className="p-2 md:p-3">
+      <FollowUpList items={list.items} manage={manage} showInspection onDone={async () => refresh()} />
+      {list.hasMore && (
+        <Button variant="secondary" className="mt-3 w-full" loading={list.isLoadingMore} onClick={list.loadMore}>
+          Load more
+        </Button>
+      )}
+    </Card>
+  );
+}
+
 /** Inspections the person can see (spec 8b, section 11): tabs by role, filters, overdue properties. */
 export function InspectionsList() {
   const { can } = useAuth();
@@ -177,7 +205,9 @@ function InspectionsListBody() {
         </Card>
       )}
       {tab.key === "overdue" && <DueProperties manage={manage} />}
-      {list.isLoading ? (
+      {tab.key === "follow_ups" ? (
+        <FollowUpsTab manage={manage} property={property} />
+      ) : list.isLoading ? (
         <Spinner />
       ) : list.error && list.items.length === 0 ? (
         <EmptyState title="Couldn't load inspections" text={errorText(list.error, "Please try again.")} />
````

New file `frontend/src/pages/inspections/NoteDialog.tsx`:

````tsx
import { useState } from "react";
import { fieldErrors } from "@/api/errors";
import { Button, Dialog, FormError, TextArea } from "@/ui";
import { MAX_NOTE } from "./labels";

/** A dialog with one note of up to 1,000 characters: a reason, "What happened?", "What was done?". */
export function NoteDialog({
  title,
  label,
  submitLabel,
  field,
  saving,
  error,
  required,
  missing,
  note,
  onSave,
  onClose,
}: {
  title: string;
  label: string;
  submitLabel: string;
  field: string;
  saving: boolean;
  error: unknown;
  required: boolean;
  missing?: string;
  note?: string;
  onSave: (value: string) => void;
  onClose: () => void;
}) {
  const [value, setValue] = useState("");
  const [problem, setProblem] = useState<string | undefined>();
  const server = fieldErrors(error)[field];
  return (
    <Dialog open title={title} onClose={onClose}>
      <form
        noValidate
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          const length = value.trim().length;
          if (required && length === 0) setProblem(missing ?? "Give a reason");
          else if (length > MAX_NOTE) setProblem("Enter up to 1,000 characters");
          else onSave(value);
        }}
      >
        <TextArea label={label} name={field} value={value} onChange={setValue} maxLength={MAX_NOTE} rows={4} required={required} error={problem ?? server} />
        {note && <p role="note" className="text-xs text-body">{note}</p>}
        <FormError error={server ? null : error} fallback="Could not save the change" />
        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" loading={saving}>
            {submitLabel}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
````

Diff for `frontend/src/routes.tsx`:

````diff
diff --git a/frontend/src/routes.tsx b/frontend/src/routes.tsx
index ca81e57..1f64943 100644
--- a/frontend/src/routes.tsx
+++ b/frontend/src/routes.tsx
@@ -9,6 +9,7 @@ import { AppLayout } from "@/layout/AppLayout";
 import { COMING_SOON_ROUTES, homePath, roleGroup } from "@/layout/nav";
 import { ComingSoon } from "@/pages/ComingSoon";
 import { Home } from "@/pages/Home";
+import { InspectionDetail } from "@/pages/inspections/InspectionDetail";
 import { InspectionNew } from "@/pages/inspections/InspectionNew";
 import { InspectionsList } from "@/pages/inspections/InspectionsList";
 import { IssueDetail } from "@/pages/issues/IssueDetail";
@@ -118,6 +119,7 @@ function MainRoutes() {
         <Route path="/issues/:issueId" element={<IssueDetail />} />
         <Route path="/inspections" element={<InspectionsList />} />
         <Route path="/inspections/new" element={<InspectionNew />} />
+        <Route path="/inspections/:inspectionId" element={<InspectionDetail />} />
         <Route path="/complaints" element={<ComplaintsList />} />
         <Route path="/complaints/new" element={<ComplaintNew />} />
         <Route path="/complaints/:complaintId" element={<ComplaintDetail />} />
````

- [ ] **Step 4: Run the tests and the gate**

```bash
export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"
cd frontend && npm run lint && npm run typecheck && npm test
```

Expected: clean lint and type-check; every frontend test passes (446 in the verified build).

- [ ] **Step 5: Commit**

```bash
git add frontend/src/pages/inspections/CommentBox.tsx frontend/src/pages/inspections/FollowUps.tsx frontend/src/pages/inspections/InspectionDetail.tsx frontend/src/pages/inspections/InspectionTimeline.tsx frontend/src/pages/inspections/InspectionsList.tsx frontend/src/pages/inspections/NoteDialog.tsx frontend/src/pages/inspections/inspection-detail.test.tsx frontend/src/pages/inspections/inspections.test.tsx frontend/src/routes.tsx frontend/src/test/fixtures.ts frontend/src/test/handlers.ts
git commit -m "feat(inspections): inspection detail for each audience, replies, timeline, comments and follow-ups" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```

### Task F-3: Report editor with rooms, observations, meters, photos and publishing

`/inspections/:inspectionId/report`: the draft (date carried out, attendees, tenant present, summary), rooms (collapsible; add, move, remove after "Remove room?"), observations (severity, "Needs follow-up", photos), meters, photos per room, observation and meter (linked to the inspection as soon as each upload is confirmed; each shows "Taken ... (device time, not verified)" and "Added ..."), "Start from the last report", Save draft by revision (409 shows the message and Reload), Publish with the client checks that mirror the API, the dialog "Publish version {n}?" ("What changed?" from version 2, "Share with the tenants" ticked for check-in and check-out only, and the note that published versions cannot be changed). A file still uploading or failed blocks saving and publishing until it is removed; leaving with unsaved changes asks "Leave without saving?". `EvidenceUploader` gains `maxFiles` and `batchMessage`; `FileGallery` exports `Thumbnail`.

**Files:**

- Modify: `frontend/src/pages/cases/EvidenceUploader.tsx`
- Modify: `frontend/src/pages/cases/FileGallery.tsx`
- Create: `frontend/src/pages/inspections/PhotoField.tsx`
- Create: `frontend/src/pages/inspections/ReportEditor.tsx`
- Create: `frontend/src/pages/inspections/draft.ts`
- Create: `frontend/src/pages/inspections/report-editor.test.tsx`
- Modify: `frontend/src/routes.tsx`
- Modify: `frontend/src/test/fixtures.ts`

**Interfaces:**

- `draft.ts`: `Draft`, `Room`, `Observation`, `Meter`, `LIMITS`, `READING`, `METER_TYPES`, `newId`, `fromOut`, `toBody`, `emptyRoom`, `emptyObservation`, `emptyMeter`, `saveProblems`, `publishProblems(draft, today)`.
- `PhotoField.tsx`: `PhotoField({ inspectionId, label, ids, files, max, onAdd, onRemove, onBlocking })`, `photoDates(file)`; `ReportEditor.tsx`: `ReportEditor`.
- `src/test/fixtures.ts`: `reportContent(content)`, `draftFixture`.

- [ ] **Step 1: Write the tests**

New file `frontend/src/pages/inspections/report-editor.test.tsx`:

````tsx
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import type { components } from "@/api/schema";
import { s3Upload } from "@/pages/listings/upload";
import { AppRoutes } from "@/routes";
import { draftFixture, evidenceFixture, inspectionFixture, meFixture, reportContent } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

type Schemas = components["schemas"];
type Body = { revision: number; conducted_on: string | null; content: { rooms: { name: string; condition: string | null; photo_ids: string[]; observations: unknown[] }[]; meters: unknown[] } };

function signIn() {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("agency_staff"))));
}

/** A draft server that keeps what was saved and counts revisions like the API. */
function editorServer(inspection: Schemas["InspectionOut"], first: Schemas["DraftOut"] = draftFixture()) {
  const saved: Body[] = [];
  const published: unknown[] = [];
  let current = first;
  server.use(
    http.get("*/api/v1/inspections/:id", () => HttpResponse.json(inspection)),
    http.get("*/api/v1/inspections/:id/updates", () => HttpResponse.json({ items: [], next_cursor: null })),
    http.get("*/api/v1/inspections/:id/draft", () => HttpResponse.json(current)),
    http.put("*/api/v1/inspections/:id/draft", async ({ request }) => {
      const body = (await request.json()) as Body;
      saved.push(body);
      current = { ...current, revision: body.revision + 1, conducted_on: body.conducted_on, content: reportContent(body.content) };
      return HttpResponse.json(current);
    }),
    http.post("*/api/v1/inspections/:id/reports", async ({ request }) => {
      published.push(await request.json());
      return HttpResponse.json({}, { status: 201 });
    }),
  );
  return { saved, published };
}

afterEach(() => vi.restoreAllMocks());

test("the editor starts from the starter rooms and saves by revision", async () => {
  signIn();
  const { saved } = editorServer(inspectionFixture());
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1/report" });
  expect(await screen.findByRole("heading", { name: "Inspection report: INS-00001" })).toBeInTheDocument();
  const rooms = screen.getByRole("region", { name: "Rooms" });
  expect(within(rooms).getAllByLabelText("Room name").map((i) => (i as HTMLInputElement).value)).toEqual(["Kitchen", "Bathroom"]);
  await user.clear(within(rooms).getAllByLabelText("Room name")[1]);
  await user.click(screen.getByRole("button", { name: "Save draft" }));
  expect(screen.getByRole("alert")).toHaveTextContent("Room 2: Enter a room name of up to 80 characters");
  expect(saved).toEqual([]);
  await user.type(within(rooms).getAllByLabelText("Room name")[1], "Bathroom");
  await user.selectOptions(within(rooms).getAllByLabelText("Condition")[0], "good");
  await user.click(screen.getByRole("button", { name: "Save draft" }));
  expect(await screen.findByText("Draft saved")).toBeInTheDocument();
  expect(saved[0].revision).toBe(0);
  expect(saved[0].content.rooms.map((r) => [r.name, r.condition])).toEqual([["Kitchen", "good"], ["Bathroom", null]]);
  await user.type(screen.getByLabelText("Who attended"), "Sam");
  await user.click(screen.getByRole("button", { name: "Save draft" }));
  await vi.waitFor(() => expect(saved[1]?.revision).toBe(1));
});

test("publishing checks the draft, then asks before publishing version 1", async () => {
  signIn();
  const { published, saved } = editorServer(inspectionFixture({ purpose: "check_in" }));
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1/report" });
  const rooms = await screen.findByRole("region", { name: "Rooms" });
  await user.click(screen.getByRole("button", { name: "Add meter" }));
  await user.type(screen.getByLabelText("Reading"), "12a");
  await user.click(screen.getByRole("button", { name: "Publish" }));
  const alert = screen.getByRole("alert");
  expect(alert).toHaveTextContent("Enter the date the inspection was carried out (not in the future)");
  expect(alert).toHaveTextContent("Choose a condition for every room before publishing");
  expect(alert).toHaveTextContent("Meter 1: Enter the reading as digits, for example 012345.6");
  await user.clear(screen.getByLabelText("Reading"));
  await user.type(screen.getByLabelText("Reading"), "012345.6");
  await user.type(screen.getByLabelText("Date carried out"), "2026-12-01");
  for (const select of within(rooms).getAllByLabelText("Condition")) await user.selectOptions(select, "fair");
  await user.click(within(rooms).getAllByRole("button", { name: "Add observation" })[0]);
  await user.type(within(rooms).getByLabelText(/What did you see\?/), "Cracked tile");
  await user.selectOptions(within(rooms).getByLabelText("Severity"), "attention");
  await user.click(within(rooms).getByLabelText("Needs follow-up"));
  await user.click(screen.getByRole("button", { name: "Publish" }));
  const dialog = screen.getByRole("dialog", { name: "Publish version 1?" });
  expect(within(dialog).queryByLabelText(/What changed\?/)).toBeNull();
  expect(within(dialog).getByLabelText("Share with the tenants")).toBeChecked(); // check-in
  expect(within(dialog).getByRole("note")).toHaveTextContent("Published versions cannot be changed. Corrections are published as a new version.");
  await user.click(within(dialog).getByRole("button", { name: "Publish version 1" }));
  expect(await screen.findByRole("heading", { name: "INS-00001 · Check-in" })).toBeInTheDocument();
  expect(saved).toHaveLength(1); // unsaved changes are saved first
  expect(saved[0].content.rooms[0].observations).toEqual([
    expect.objectContaining({ text: "Cracked tile", severity: "attention", follow_up: true, photo_ids: [] }),
  ]);
  expect(published).toEqual([{ revision: 1, change_note: "", share_with_tenants: true }]);
});

test("a correction needs a note on what changed", async () => {
  signIn();
  const ready = draftFixture({
    revision: 3,
    conducted_on: "2026-12-01",
    next_version: 2,
    content: reportContent({ rooms: [{ id: "00000000-0000-4000-8000-000000000001", name: "Kitchen", condition: "good", notes: "", inventory_changes: "", photo_ids: [], observations: [] }], meters: [] }),
  });
  const { published } = editorServer(inspectionFixture({ status: "completed" }), ready);
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1/report" });
  await user.click(await screen.findByRole("button", { name: "Publish" }));
  const dialog = screen.getByRole("dialog", { name: "Publish version 2?" });
  expect(within(dialog).getByLabelText("Share with the tenants")).not.toBeChecked();
  await user.click(within(dialog).getByRole("button", { name: "Publish version 2" }));
  expect(within(dialog).getByText("Say what changed in this version")).toBeInTheDocument();
  await user.type(within(dialog).getByLabelText(/What changed\?/), "Corrected the kitchen");
  await user.click(within(dialog).getByRole("button", { name: "Publish version 2" }));
  await vi.waitFor(() => expect(published).toEqual([{ revision: 3, change_note: "Corrected the kitchen", share_with_tenants: false }]));
});

test("a revision conflict shows the message and Reload", async () => {
  signIn();
  let reads = 0;
  server.use(
    http.get("*/api/v1/inspections/:id", () => HttpResponse.json(inspectionFixture())),
    http.get("*/api/v1/inspections/:id/draft", () => {
      reads += 1;
      return HttpResponse.json(draftFixture({ revision: reads }));
    }),
    http.put("*/api/v1/inspections/:id/draft", () =>
      HttpResponse.json(
        { type: "conflict", title: "Conflict", status: 409, detail: "This draft was changed by someone else. Reload to see the latest version." },
        { status: 409 },
      ),
    ),
  );
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1/report" });
  await user.type(await screen.findByLabelText("Who attended"), "Sam");
  await user.click(screen.getByRole("button", { name: "Save draft" }));
  expect(await screen.findByText("This draft was changed by someone else. Reload to see the latest version.")).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Reload" }));
  await vi.waitFor(() => expect(reads).toBe(2));
  await vi.waitFor(() => expect(screen.getByLabelText("Who attended")).toHaveValue(""));
});

test("room photos are linked to the inspection, show their dates, and failed uploads block saving", async () => {
  signIn();
  const { saved } = editorServer(inspectionFixture());
  vi.spyOn(s3Upload, "post").mockImplementation(async (_upload, _file, onProgress) => {
    onProgress(100);
  });
  const linked: unknown[] = [];
  let confirms = 0;
  server.use(
    http.post("*/api/v1/inspections/:id/files/presign", () =>
      HttpResponse.json({ file_id: `f-${confirms + 1}`, upload: { url: "https://bucket.test/", fields: { key: "incoming/x" } }, max_bytes: 10485760 }),
    ),
    http.post("*/api/v1/evidence/:id/confirm", ({ params }) => {
      confirms += 1;
      const id = String(params.id);
      return HttpResponse.json(
        confirms === 1
          ? evidenceFixture({ id, display_filename: "hall.jpg", captured_at: "2027-01-02T09:15:00Z", created_at: "2027-01-02T10:00:00Z" })
          : evidenceFixture({ id, display_filename: "bad.jpg", scan_status: "infected" }),
      );
    }),
    http.post("*/api/v1/inspections/:id/files", async ({ request }) => {
      const body = (await request.json()) as { file_ids: string[] };
      linked.push(body);
      return HttpResponse.json([evidenceFixture({ id: body.file_ids[0], display_filename: "hall.jpg", captured_at: "2027-01-02T09:15:00Z", created_at: "2027-01-02T10:00:00Z" })]);
    }),
    http.get("*/api/v1/evidence/:id/thumbnail", ({ params }) => HttpResponse.json({ url: `https://documents.test/thumb/${String(params.id)}`, expires_in: 300 })),
  );
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1/report" });
  const rooms = await screen.findByRole("region", { name: "Rooms" });
  await user.upload(within(rooms).getAllByLabelText("Add photos")[0], new File(["jpg"], "hall.jpg", { type: "image/jpeg" }));
  const photos = await within(rooms).findByRole("list", { name: "Kitchen photos" });
  expect(within(photos).getByText("Taken 02 Jan 2027, 09:15 (device time, not verified)")).toBeInTheDocument();
  expect(within(photos).getByText("Added 02 Jan 2027, 10:00")).toBeInTheDocument();
  expect(linked).toEqual([{ file_ids: ["f-1"] }]);
  await user.upload(within(rooms).getAllByLabelText("Add photos")[0], new File(["jpg"], "bad.jpg", { type: "image/jpeg" }));
  expect(await within(rooms).findByText("This file could not be accepted")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Save draft" })).toBeDisabled();
  expect(screen.getByRole("button", { name: "Publish" })).toBeDisabled();
  await user.click(within(rooms).getByRole("button", { name: "Remove bad.jpg" }));
  await vi.waitFor(() => expect(screen.getByRole("button", { name: "Save draft" })).toBeEnabled());
  await user.click(screen.getByRole("button", { name: "Save draft" }));
  await vi.waitFor(() => expect(saved[0]?.content.rooms[0].photo_ids).toEqual(["f-1"]));
});

test("starting from the last report replaces the rooms", async () => {
  signIn();
  let asked: unknown = null;
  editorServer(inspectionFixture(), draftFixture({ can_start_from_previous: true }));
  server.use(
    http.post("*/api/v1/inspections/:id/draft/start-from-previous", async ({ request }) => {
      asked = await request.json();
      return HttpResponse.json(
        draftFixture({
          revision: 1,
          content: reportContent({ rooms: [{ id: "00000000-0000-4000-8000-000000000009", name: "Loft", condition: "fair", notes: "Dusty", inventory_changes: "", photo_ids: [], observations: [] }], meters: [] }),
        }),
      );
    }),
  );
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1/report" });
  await user.selectOptions(await screen.findByLabelText("What to copy"), "rooms_and_notes");
  await user.click(screen.getByRole("button", { name: "Start from the last report" }));
  await vi.waitFor(() => expect(screen.getAllByLabelText("Room name").map((i) => (i as HTMLInputElement).value)).toEqual(["Loft"]));
  expect(asked).toEqual({ revision: 0, include: "rooms_and_notes" });
  expect(screen.getByLabelText("Notes")).toHaveValue("Dusty");
});

test("rooms move and are removed only after confirming", async () => {
  signIn();
  editorServer(inspectionFixture());
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1/report" });
  await user.click(await screen.findByRole("button", { name: "Move Bathroom up" }));
  expect(screen.getAllByLabelText("Room name").map((i) => (i as HTMLInputElement).value)).toEqual(["Bathroom", "Kitchen"]);
  await user.click(screen.getByRole("button", { name: "Remove Kitchen" }));
  const dialog = screen.getByRole("dialog", { name: "Remove room?" });
  await user.click(within(dialog).getByRole("button", { name: "Keep room" }));
  expect(screen.getAllByLabelText("Room name")).toHaveLength(2);
  await user.click(screen.getByRole("button", { name: "Remove Kitchen" }));
  await user.click(within(screen.getByRole("dialog", { name: "Remove room?" })).getByRole("button", { name: "Remove room" }));
  expect(screen.getAllByLabelText("Room name").map((i) => (i as HTMLInputElement).value)).toEqual(["Bathroom"]);
  await user.click(screen.getByRole("button", { name: "Add room" }));
  expect(screen.getAllByLabelText("Room name")).toHaveLength(2);
});

test("leaving with unsaved changes asks first", async () => {
  signIn();
  editorServer(inspectionFixture());
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1/report" });
  await user.type(await screen.findByLabelText("Summary"), "Tidy");
  await user.click(screen.getByRole("link", { name: /Back/ }));
  const dialog = screen.getByRole("dialog", { name: "Leave without saving?" });
  await user.click(within(dialog).getByRole("button", { name: "Stay" }));
  expect(screen.getByLabelText("Summary")).toHaveValue("Tidy");
  await user.click(screen.getByRole("link", { name: /Back/ }));
  await user.click(within(screen.getByRole("dialog", { name: "Leave without saving?" })).getByRole("button", { name: "Leave" }));
  expect(await screen.findByRole("heading", { name: "INS-00001 · Routine inspection" })).toBeInTheDocument();
});
````

Diff for `frontend/src/test/fixtures.ts`:

````diff
diff --git a/frontend/src/test/fixtures.ts b/frontend/src/test/fixtures.ts
index b355785..a966cc0 100644
--- a/frontend/src/test/fixtures.ts
+++ b/frontend/src/test/fixtures.ts
@@ -915,3 +915,27 @@ export function followUpFixture(overrides: Partial<Schemas["FollowUpOut"]> = {})
     ...overrides,
   };
 }
+
+/** Report content is free-form JSON in the API schema (`Record<string, never>` in the client
+ * types), so fixtures cast the shape the editor and the report page read. */
+export function reportContent(content: { rooms: unknown[]; meters: unknown[] }): Schemas["DraftOut"]["content"] {
+  return content as unknown as Schemas["DraftOut"]["content"];
+}
+
+export function draftFixture(overrides: Partial<Schemas["DraftOut"]> = {}): Schemas["DraftOut"] {
+  const room = (id: string, name: string) => ({ id, name, condition: null, notes: "", inventory_changes: "", photo_ids: [], observations: [] });
+  return {
+    revision: 0,
+    conducted_on: null,
+    attendees: "",
+    tenant_present: "not_recorded",
+    summary: "",
+    content: reportContent({ rooms: [room("00000000-0000-4000-8000-000000000001", "Kitchen"), room("00000000-0000-4000-8000-000000000002", "Bathroom")], meters: [] }),
+    files: [],
+    next_version: 1,
+    can_start_from_previous: false,
+    updated_at: null,
+    updated_by_name: null,
+    ...overrides,
+  };
+}
````

- [ ] **Step 2: Run them and see them fail**

```bash
export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"
cd frontend && npx vitest run src/pages/inspections/report-editor.test.tsx
```

Expected: all 8 tests fail: `/inspections/:inspectionId/report` is not found.

- [ ] **Step 3: Implement**

Diff for `frontend/src/pages/cases/EvidenceUploader.tsx`:

````diff
diff --git a/frontend/src/pages/cases/EvidenceUploader.tsx b/frontend/src/pages/cases/EvidenceUploader.tsx
index 4a18b96..b6a5474 100644
--- a/frontend/src/pages/cases/EvidenceUploader.tsx
+++ b/frontend/src/pages/cases/EvidenceUploader.tsx
@@ -30,7 +30,7 @@ export function blocking(uploads: Upload[]): boolean {
   return uploads.some((u) => !u.file || (u.file !== undefined && u.file.scan_status !== "clean" && u.file.scan_status !== "pending"));
 }
 
-/** "Photos or files" (spec 8a, section 11): up to 5 photos or PDFs, each uploaded straight to storage
+/** "Photos or files" (spec 8a, section 11): up to 5 photos or PDFs (or `maxFiles`), each uploaded straight to storage
  * with progress, then confirmed (cleaned and checked) before the form is sent. Works from a phone camera. */
 export function EvidenceUploader({
   label,
@@ -39,6 +39,8 @@ export function EvidenceUploader({
   onChange,
   presign,
   disabled = false,
+  maxFiles = MAX_FILES,
+  batchMessage = "You can attach up to 5 files at a time",
 }: {
   label: string;
   hint?: string;
@@ -46,6 +48,9 @@ export function EvidenceUploader({
   onChange: (change: (current: Upload[]) => Upload[]) => void;
   presign: (file: File) => Promise<Presigned>;
   disabled?: boolean;
+  /** How many files the list may hold at once, and what to say past it (spec 8b, section 8). */
+  maxFiles?: number;
+  batchMessage?: string;
 }) {
   const [problems, setProblems] = useState<string[]>([]);
   const input = useRef<HTMLInputElement>(null);
@@ -66,8 +71,8 @@ export function EvidenceUploader({
   const choose = (list: FileList | null) => {
     const chosen = Array.from(list ?? []);
     const found: string[] = [];
-    const room = MAX_FILES - uploads.length;
-    if (chosen.length > room) found.push("You can attach up to 5 files at a time");
+    const room = maxFiles - uploads.length;
+    if (chosen.length > room) found.push(batchMessage);
     const accepted = chosen.slice(0, Math.max(room, 0)).filter((f) => {
       const problem = fileProblem(f);
       if (problem) found.push(problem);
@@ -90,7 +95,7 @@ export function EvidenceUploader({
           multiple
           accept={ACCEPT}
           className="sr-only"
-          disabled={disabled || uploads.length >= MAX_FILES}
+          disabled={disabled || uploads.length >= maxFiles}
           onChange={(e) => choose(e.target.files)}
         />
       </label>
````

Diff for `frontend/src/pages/cases/FileGallery.tsx`:

````diff
diff --git a/frontend/src/pages/cases/FileGallery.tsx b/frontend/src/pages/cases/FileGallery.tsx
index 3b6a241..68f545a 100644
--- a/frontend/src/pages/cases/FileGallery.tsx
+++ b/frontend/src/pages/cases/FileGallery.tsx
@@ -16,7 +16,7 @@ export function fileState(f: FileOut): string | null {
   return null;
 }
 
-function Thumbnail({ file }: { file: FileOut }) {
+export function Thumbnail({ file }: { file: FileOut }) {
   const link = useQuery({
     queryKey: ["evidence-thumbnail", file.id],
     staleTime: 4 * 60 * 1000,
````

New file `frontend/src/pages/inspections/PhotoField.tsx`:

````tsx
import { useEffect, useRef, useState } from "react";
import { api } from "@/api/client";
import { errorText, fieldErrors, unwrap } from "@/api/errors";
import { formatDateTime } from "@/lib/format";
import { EvidenceUploader, type Upload } from "../cases/EvidenceUploader";
import { Thumbnail } from "../cases/FileGallery";
import type { FileOut } from "./draft";

const PER_BATCH = 10;

/** "Taken 14 Jan 2027, 10:30 (device time, not verified)" and "Added 14 Jan 2027, 10:32". */
export function photoDates(f: FileOut): string[] {
  return [f.captured_at ? `Taken ${formatDateTime(f.captured_at)} (device time, not verified)` : null, `Added ${formatDateTime(f.created_at)}`].filter(
    (x): x is string => x !== null,
  );
}

/** Photos of a room, an observation or a meter: each upload is confirmed, linked to the
 * inspection, then referred to by id in the draft. A file still uploading, failed or refused
 * stays in the list and blocks saving until it is removed. */
export function PhotoField({
  inspectionId,
  label,
  ids,
  files,
  max,
  onAdd,
  onRemove,
  onBlocking,
}: {
  inspectionId: string;
  label: string;
  ids: string[];
  files: Record<string, FileOut>;
  max: number;
  onAdd: (file: FileOut) => void;
  onRemove: (id: string) => void;
  onBlocking: (blocked: boolean) => void;
}) {
  const [uploads, setUploads] = useState<Upload[]>([]);
  const linking = useRef(new Set<string>());
  const blocked = uploads.length > 0;
  useEffect(() => onBlocking(blocked), [blocked, onBlocking]);
  useEffect(() => {
    for (const u of uploads) {
      if (!u.file || u.error || linking.current.has(u.key)) continue;
      if (u.file.scan_status !== "clean" && u.file.scan_status !== "pending") continue;
      linking.current.add(u.key);
      const file = u.file;
      void (async () => {
        try {
          const linked = unwrap(
            await api.POST("/api/v1/inspections/{inspection_id}/files", {
              params: { path: { inspection_id: inspectionId } },
              body: { file_ids: [file.id] },
            }),
          );
          onAdd(linked[0] ?? file);
          setUploads((current) => current.filter((x) => x.key !== u.key));
        } catch (e) {
          const issues = Object.values(fieldErrors(e));
          setUploads((current) => current.map((x) => (x.key === u.key ? { ...x, error: issues[0] ?? errorText(e, "The photo could not be added") } : x)));
        }
      })();
    }
  }, [uploads, inspectionId, onAdd]);
  const room = Math.max(max - ids.length, 0);
  return (
    <div className="space-y-2">
      {ids.length > 0 && (
        <ul aria-label={label} className="space-y-1">
          {ids.map((id) => {
            const f = files[id];
            return (
              <li key={id} className="flex items-center justify-between gap-3 rounded-xl border border-line px-3 py-2 text-sm">
                <span className="flex min-w-0 items-center gap-3">
                  {f?.has_thumbnail && <Thumbnail file={f} />}
                  <span className="min-w-0">
                    <span className="block truncate font-semibold text-navy">{f?.display_filename || "Photo"}</span>
                    {f && photoDates(f).map((line) => <span key={line} className="block text-xs text-body">{line}</span>)}
                  </span>
                </span>
                <button type="button" className="min-h-11 text-xs font-semibold text-primary" onClick={() => onRemove(id)} aria-label={`Remove ${f?.display_filename || "photo"}`}>
                  Remove
                </button>
              </li>
            );
          })}
        </ul>
      )}
      {room > 0 && (
        <EvidenceUploader
          label="Add photos"
          uploads={uploads}
          onChange={setUploads}
          maxFiles={Math.min(PER_BATCH, room)}
          batchMessage={room < PER_BATCH ? `You can add ${room} more here` : "You can add up to 10 files at a time"}
          presign={async (file) =>
            unwrap(
              await api.POST("/api/v1/inspections/{inspection_id}/files/presign", {
                params: { path: { inspection_id: inspectionId } },
                body: { filename: file.name, size_bytes: file.size },
              }),
            )
          }
        />
      )}
    </div>
  );
}
````

New file `frontend/src/pages/inspections/ReportEditor.tsx`:

````tsx
import { useMutation, useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api } from "@/api/client";
import { ApiError, fieldErrors, unwrap } from "@/api/errors";
import { todayIso } from "@/lib/format";
import { Button, Card, CheckboxField, DateField, Dialog, FormError, LoadError, PageHeader, SelectField, Spinner, TextArea, TextField } from "@/ui";
import { options } from "../cases/labels";
import {
  LIMITS,
  METER_TYPES,
  emptyMeter,
  emptyObservation,
  emptyRoom,
  fromOut,
  publishProblems,
  saveProblems,
  toBody,
  type Draft,
  type DraftOut,
  type FileOut,
  type Meter,
  type Observation,
  type Room,
} from "./draft";
import { CONDITIONS, SEVERITIES, TENANT_PRESENT } from "./labels";
import { PhotoField } from "./PhotoField";
import { inspectionKey, type Inspection, useRefreshInspections } from "./queries";

const MOVES = new Set(["check_in", "check_out"]);
const labelsOf = (m: Record<string, [string, unknown]>) => Object.fromEntries(Object.entries(m).map(([k, [t]]) => [k, t]));

/** Asks "Leave without saving?" before a link takes the person away from unsaved changes, and
 * lets the browser warn before the tab closes. */
function useLeaveGuard(dirty: boolean): { leaving: string | null; stay: () => void; leave: () => void } {
  const navigate = useNavigate();
  const [leaving, setLeaving] = useState<string | null>(null);
  useEffect(() => {
    if (!dirty) return;
    const onClick = (e: MouseEvent) => {
      const link = (e.target as HTMLElement | null)?.closest?.("a[href]") as HTMLAnchorElement | null;
      if (!link || link.target === "_blank" || e.defaultPrevented) return;
      const url = new URL(link.href, window.location.href);
      if (url.origin !== window.location.origin) return;
      e.preventDefault();
      e.stopPropagation();
      setLeaving(`${url.pathname}${url.search}`);
    };
    const onUnload = (e: BeforeUnloadEvent) => e.preventDefault();
    document.addEventListener("click", onClick, true);
    window.addEventListener("beforeunload", onUnload);
    return () => {
      document.removeEventListener("click", onClick, true);
      window.removeEventListener("beforeunload", onUnload);
    };
  }, [dirty]);
  return {
    leaving,
    stay: () => setLeaving(null),
    leave: () => {
      const to = leaving;
      setLeaving(null);
      if (to) navigate(to);
    },
  };
}

type Editors = {
  inspectionId: string;
  files: Record<string, FileOut>;
  addFile: (f: FileOut) => void;
  blockers: (key: string) => (blocked: boolean) => void;
};

function ObservationEditor({ value, onChange, onRemove, editors }: { value: Observation; onChange: (o: Observation) => void; onRemove: () => void; editors: Editors }) {
  return (
    <li className="space-y-2 rounded-xl border border-line p-3">
      <TextArea label="What did you see?" name={`observation-${value.id}`} value={value.text} onChange={(text) => onChange({ ...value, text })} maxLength={LIMITS.observation} rows={2} required />
      <SelectField label="Severity" name={`severity-${value.id}`} value={value.severity} onChange={(v) => onChange({ ...value, severity: v as Observation["severity"] })} options={options(labelsOf(SEVERITIES))} />
      <CheckboxField label="Needs follow-up" name={`follow-up-${value.id}`} checked={value.follow_up} onChange={(follow_up) => onChange({ ...value, follow_up })} />
      <PhotoField
        inspectionId={editors.inspectionId}
        label="Observation photos"
        ids={value.photo_ids}
        files={editors.files}
        max={LIMITS.observationPhotos}
        onAdd={(f) => {
          editors.addFile(f);
          onChange({ ...value, photo_ids: [...value.photo_ids, f.id] });
        }}
        onRemove={(id) => onChange({ ...value, photo_ids: value.photo_ids.filter((x) => x !== id) })}
        onBlocking={editors.blockers(`o-${value.id}`)}
      />
      <Button variant="ghost" onClick={onRemove}>
        Remove observation
      </Button>
    </li>
  );
}

function RoomEditor({
  room,
  index,
  count,
  onChange,
  onMove,
  onRemove,
  editors,
}: {
  room: Room;
  index: number;
  count: number;
  onChange: (r: Room) => void;
  onMove: (by: number) => void;
  onRemove: () => void;
  editors: Editors;
}) {
  const title = room.name.trim() || `Room ${index + 1}`;
  const setObservation = (i: number, o: Observation) => onChange({ ...room, observations: room.observations.map((x, j) => (j === i ? o : x)) });
  return (
    <details open className="rounded-card border border-line bg-white p-4">
      <summary className="min-h-11 cursor-pointer text-sm font-semibold text-navy">{title}</summary>
      <div className="mt-3 space-y-3">
        <TextField label="Room name" name={`room-name-${room.id}`} value={room.name} onChange={(name) => onChange({ ...room, name })} maxLength={LIMITS.roomName} required />
        <SelectField
          label="Condition"
          name={`condition-${room.id}`}
          value={room.condition ?? ""}
          onChange={(v) => onChange({ ...room, condition: (v || null) as Room["condition"] })}
          options={[{ value: "", label: "Choose a condition" }, ...options(labelsOf(CONDITIONS))]}
        />
        <TextArea label="Notes" name={`notes-${room.id}`} value={room.notes} onChange={(notes) => onChange({ ...room, notes })} maxLength={LIMITS.text} rows={3} />
        <TextArea label="Inventory changes" name={`inventory-${room.id}`} value={room.inventory_changes} onChange={(v) => onChange({ ...room, inventory_changes: v })} maxLength={LIMITS.text} rows={2} />
        <div>
          <p className="text-sm font-semibold text-navy">Photos</p>
          <PhotoField
            inspectionId={editors.inspectionId}
            label={`${title} photos`}
            ids={room.photo_ids}
            files={editors.files}
            max={LIMITS.roomPhotos}
            onAdd={(f) => {
              editors.addFile(f);
              onChange({ ...room, photo_ids: [...room.photo_ids, f.id] });
            }}
            onRemove={(id) => onChange({ ...room, photo_ids: room.photo_ids.filter((x) => x !== id) })}
            onBlocking={editors.blockers(`r-${room.id}`)}
          />
        </div>
        <div>
          <p className="text-sm font-semibold text-navy">Observations</p>
          <ul aria-label={`${title} observations`} className="mt-2 space-y-2">
            {room.observations.map((o, i) => (
              <ObservationEditor
                key={o.id}
                value={o}
                onChange={(next) => setObservation(i, next)}
                onRemove={() => onChange({ ...room, observations: room.observations.filter((x) => x.id !== o.id) })}
                editors={editors}
              />
            ))}
          </ul>
          <Button
            variant="secondary"
            className="mt-2"
            disabled={room.observations.length >= LIMITS.observations}
            onClick={() => onChange({ ...room, observations: [...room.observations, emptyObservation()] })}
          >
            Add observation
          </Button>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button variant="ghost" disabled={index === 0} onClick={() => onMove(-1)} aria-label={`Move ${title} up`}>
            Move up
          </Button>
          <Button variant="ghost" disabled={index === count - 1} onClick={() => onMove(1)} aria-label={`Move ${title} down`}>
            Move down
          </Button>
          <Button variant="ghost" onClick={onRemove} aria-label={`Remove ${title}`}>
            Remove room
          </Button>
        </div>
      </div>
    </details>
  );
}

function MeterEditor({ meter, index, onChange, onRemove, editors }: { meter: Meter; index: number; onChange: (m: Meter) => void; onRemove: () => void; editors: Editors }) {
  return (
    <li className="space-y-2 rounded-xl border border-line p-3">
      <p className="text-sm font-semibold text-navy">{`Meter ${index + 1}`}</p>
      <SelectField label="Type" name={`meter-type-${meter.id}`} value={meter.type} onChange={(v) => onChange({ ...meter, type: v as Meter["type"] })} options={options(METER_TYPES)} />
      <div className="grid gap-3 md:grid-cols-2">
        <TextField label="Label" name={`meter-label-${meter.id}`} value={meter.label} onChange={(label) => onChange({ ...meter, label })} maxLength={80} />
        <TextField label="Serial number" name={`meter-serial-${meter.id}`} value={meter.serial} onChange={(serial) => onChange({ ...meter, serial })} maxLength={40} />
        <TextField label="Reading" name={`meter-reading-${meter.id}`} value={meter.reading} onChange={(reading) => onChange({ ...meter, reading })} maxLength={20} inputMode="decimal" />
        <TextField label="Unit" name={`meter-unit-${meter.id}`} value={meter.unit} onChange={(unit) => onChange({ ...meter, unit })} maxLength={10} />
      </div>
      <PhotoField
        inspectionId={editors.inspectionId}
        label={`Meter ${index + 1} photo`}
        ids={meter.photo_id ? [meter.photo_id] : []}
        files={editors.files}
        max={1}
        onAdd={(f) => {
          editors.addFile(f);
          onChange({ ...meter, photo_id: f.id });
        }}
        onRemove={() => onChange({ ...meter, photo_id: null })}
        onBlocking={editors.blockers(`m-${meter.id}`)}
      />
      <Button variant="ghost" onClick={onRemove}>
        Remove meter
      </Button>
    </li>
  );
}

function PublishDialog({
  inspection,
  version,
  saving,
  error,
  onPublish,
  onClose,
}: {
  inspection: Inspection;
  version: number;
  saving: boolean;
  error: unknown;
  onPublish: (body: { change_note: string; share_with_tenants: boolean }) => void;
  onClose: () => void;
}) {
  const [note, setNote] = useState("");
  const [share, setShare] = useState(MOVES.has(inspection.purpose));
  const [problem, setProblem] = useState<string | undefined>();
  const needsNote = version >= 2;
  return (
    <Dialog open title={`Publish version ${version}?`} onClose={onClose}>
      <form
        noValidate
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          if (needsNote && note.trim() === "") setProblem("Say what changed in this version");
          else if (note.trim().length > 1000) setProblem("Enter up to 1,000 characters");
          else onPublish({ change_note: note, share_with_tenants: inspection.tenancy_id !== null && share });
        }}
      >
        {needsNote && (
          <TextArea label="What changed?" name="change_note" value={note} onChange={setNote} maxLength={1000} rows={3} required error={problem ?? fieldErrors(error).change_note} />
        )}
        {inspection.tenancy_id && <CheckboxField label="Share with the tenants" name="share_with_tenants" checked={share} onChange={setShare} />}
        <p role="note" className="text-xs text-body">Published versions cannot be changed. Corrections are published as a new version.</p>
        <FormError error={fieldErrors(error).change_note ? null : error} fallback="Could not publish the report" />
        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" loading={saving}>
            {`Publish version ${version}`}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function firstMessage(error: unknown): string | null {
  const messages = Object.values(fieldErrors(error));
  return messages[0] ?? null;
}

/** The report editor (spec 8b, section 11): one draft per inspection, saved by revision. */
export function ReportEditor() {
  const { inspectionId = "" } = useParams();
  const inspection = useQuery({
    queryKey: inspectionKey(inspectionId),
    queryFn: async () => unwrap(await api.GET("/api/v1/inspections/{inspection_id}", { params: { path: { inspection_id: inspectionId } } })),
  });
  const draft = useQuery({
    queryKey: [...inspectionKey(inspectionId), "draft"],
    queryFn: async () => unwrap(await api.GET("/api/v1/inspections/{inspection_id}/draft", { params: { path: { inspection_id: inspectionId } } })),
    staleTime: Infinity,
  });
  if (inspection.isPending || draft.isPending) return <Spinner />;
  if (inspection.error) return <LoadError error={inspection.error} thing="inspection" onRetry={() => void inspection.refetch()} />;
  if (draft.error) return <LoadError error={draft.error} thing="draft" onRetry={() => void draft.refetch()} />;
  return <Editor key={`${draft.dataUpdatedAt}`} inspection={inspection.data} out={draft.data} reload={() => void draft.refetch()} />;
}

function Editor({ inspection, out, reload }: { inspection: Inspection; out: DraftOut; reload: () => void }) {
  const navigate = useNavigate();
  const refresh = useRefreshInspections();
  const [value, setValue] = useState<Draft>(() => fromOut(out));
  const [saved, setSaved] = useState(() => JSON.stringify(fromOut(out)));
  const [files, setFiles] = useState<Record<string, FileOut>>(() => Object.fromEntries(out.files.map((f) => [f.id, f])));
  const [blocked, setBlocked] = useState<Record<string, boolean>>({});
  const [problems, setProblems] = useState<string[]>([]);
  const [publishing, setPublishing] = useState(false);
  const [removing, setRemoving] = useState<string | null>(null);
  const [include, setInclude] = useState<"rooms" | "rooms_and_notes">("rooms");
  const [announcement, setAnnouncement] = useState("");
  const dirty = JSON.stringify(value) !== saved;
  const guard = useLeaveGuard(dirty);
  const anyBlocked = Object.values(blocked).some(Boolean);
  const editors = useMemo<Editors>(
    () => ({
      inspectionId: inspection.id,
      files,
      addFile: (f) => setFiles((current) => ({ ...current, [f.id]: f })),
      blockers: (key) => (b) => setBlocked((current) => (current[key] === b ? current : { ...current, [key]: b })),
    }),
    [inspection.id, files],
  );
  const accept = (next: DraftOut) => {
    const d = fromOut(next);
    setValue(d);
    setSaved(JSON.stringify(d));
    setFiles((current) => ({ ...current, ...Object.fromEntries(next.files.map((f) => [f.id, f])) }));
  };
  const save = useMutation({
    mutationFn: async (d: Draft) =>
      unwrap(await api.PUT("/api/v1/inspections/{inspection_id}/draft", { params: { path: { inspection_id: inspection.id } }, body: toBody(d) })),
    onSuccess: (next) => {
      accept(next);
      setAnnouncement("Draft saved");
    },
  });
  const start = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/inspections/{inspection_id}/draft/start-from-previous", {
          params: { path: { inspection_id: inspection.id } },
          body: { revision: value.revision, include },
        }),
      ),
    onSuccess: (next) => {
      accept(next);
      setAnnouncement("Rooms copied from the last report");
    },
  });
  const publish = useMutation({
    mutationFn: async (body: { change_note: string; share_with_tenants: boolean }) => {
      const current = dirty ? await save.mutateAsync(value) : null;
      const revision = current ? current.revision : value.revision;
      return unwrap(
        await api.POST("/api/v1/inspections/{inspection_id}/reports", {
          params: { path: { inspection_id: inspection.id } },
          body: { revision, ...body },
        }),
      );
    },
    onSuccess: async () => {
      setPublishing(false);
      await refresh(inspection.id);
      navigate(`/inspections/${inspection.id}`);
    },
  });
  const conflict = [save.error, start.error, publish.error].find((e) => e instanceof ApiError && e.problem.status === 409) as ApiError | undefined;
  const setRoom = (i: number, r: Room) => setValue((v) => ({ ...v, rooms: v.rooms.map((x, j) => (j === i ? r : x)) }));
  const moveRoom = (i: number, by: number) =>
    setValue((v) => {
      const rooms = [...v.rooms];
      const [room] = rooms.splice(i, 1);
      rooms.splice(i + by, 0, room);
      return { ...v, rooms };
    });
  const setMeter = (i: number, m: Meter) => setValue((v) => ({ ...v, meters: v.meters.map((x, j) => (j === i ? m : x)) }));
  const onSave = () => {
    const found = saveProblems(value);
    setProblems(found);
    if (found.length === 0) save.mutate(value);
  };
  const onPublish = () => {
    const found = publishProblems(value, todayIso());
    setProblems(found);
    if (found.length === 0) setPublishing(true);
  };
  const roomToRemove = value.rooms.find((r) => r.id === removing);
  return (
    <div className="space-y-4">
      <PageHeader title={`Inspection report: ${inspection.reference}`} back={`/inspections/${inspection.id}`} />
      {conflict ? (
        <div role="alert" className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-red-50 px-3 py-2 text-sm text-red-700">
          <span>{conflict.message}</span>
          <Button variant="secondary" onClick={reload}>
            Reload
          </Button>
        </div>
      ) : null}
      {out.can_start_from_previous && (
        <Card title="Start from the last report">
          <div className="flex flex-wrap items-end gap-3">
            <SelectField
              label="What to copy"
              name="include"
              value={include}
              onChange={(v) => setInclude(v as "rooms" | "rooms_and_notes")}
              options={[
                { value: "rooms", label: "Room names only" },
                { value: "rooms_and_notes", label: "Room names, conditions and notes" },
              ]}
            />
            <Button variant="secondary" loading={start.isPending} onClick={() => start.mutate()}>
              Start from the last report
            </Button>
          </div>
          <p className="mt-2 text-xs text-body">This replaces the rooms in the draft. Photos and observations are not copied.</p>
          <FormError error={start.error && !conflict ? start.error : null} fallback="Could not copy the last report" />
        </Card>
      )}
      <Card>
        <div className="space-y-3">
          <DateField label="Date carried out" name="conducted_on" value={value.conducted_on} max={todayIso()} onChange={(conducted_on) => setValue((v) => ({ ...v, conducted_on }))} />
          <TextField label="Who attended" name="attendees" value={value.attendees} onChange={(attendees) => setValue((v) => ({ ...v, attendees }))} maxLength={LIMITS.attendees} />
          <SelectField
            label="Was a tenant present?"
            name="tenant_present"
            value={value.tenant_present}
            onChange={(t) => setValue((v) => ({ ...v, tenant_present: t as Draft["tenant_present"] }))}
            options={options(TENANT_PRESENT)}
          />
          <TextArea label="Summary" name="summary" value={value.summary} onChange={(summary) => setValue((v) => ({ ...v, summary }))} maxLength={LIMITS.summary} rows={4} />
        </div>
      </Card>
      <section aria-label="Rooms" className="space-y-3">
        {value.rooms.map((r, i) => (
          <RoomEditor key={r.id} room={r} index={i} count={value.rooms.length} onChange={(next) => setRoom(i, next)} onMove={(by) => moveRoom(i, by)} onRemove={() => setRemoving(r.id)} editors={editors} />
        ))}
        <Button variant="secondary" disabled={value.rooms.length >= LIMITS.rooms} onClick={() => setValue((v) => ({ ...v, rooms: [...v.rooms, emptyRoom()] }))}>
          Add room
        </Button>
      </section>
      <Card title="Meter readings">
        <ul aria-label="Meters" className="space-y-2">
          {value.meters.map((m, i) => (
            <MeterEditor key={m.id} meter={m} index={i} onChange={(next) => setMeter(i, next)} onRemove={() => setValue((v) => ({ ...v, meters: v.meters.filter((x) => x.id !== m.id) }))} editors={editors} />
          ))}
        </ul>
        <Button variant="secondary" className="mt-2" disabled={value.meters.length >= LIMITS.meters} onClick={() => setValue((v) => ({ ...v, meters: [...v.meters, emptyMeter()] }))}>
          Add meter
        </Button>
      </Card>
      {problems.length > 0 && (
        <ul role="alert" className="rounded-xl bg-red-50 px-3 py-2 text-sm text-red-700">
          {problems.map((p) => (
            <li key={p}>{p}</li>
          ))}
        </ul>
      )}
      {!conflict && save.error ? (
        <p role="alert" className="rounded-xl bg-red-50 px-3 py-2 text-sm text-red-700">
          {firstMessage(save.error) ?? "Could not save the draft"}
        </p>
      ) : null}
      {anyBlocked && <p className="text-sm text-body">Wait for your photos to finish uploading, or remove any that failed, before you save.</p>}
      <p role="status" className="sr-only">
        {announcement}
      </p>
      <div className="flex flex-wrap gap-2">
        <Button variant="secondary" loading={save.isPending && !publishing} disabled={anyBlocked} onClick={onSave}>
          Save draft
        </Button>
        <Button disabled={anyBlocked} onClick={onPublish}>
          Publish
        </Button>
      </div>
      {publishing && (
        <PublishDialog
          inspection={inspection}
          version={out.next_version}
          saving={publish.isPending}
          error={conflict ? null : (publish.error ?? null)}
          onPublish={(body) => publish.mutate(body)}
          onClose={() => {
            setPublishing(false);
            publish.reset();
          }}
        />
      )}
      {roomToRemove && (
        <Dialog open title="Remove room?" onClose={() => setRemoving(null)}>
          <p>{`${roomToRemove.name || "This room"} and its observations will be removed from the draft.`}</p>
          <div className="mt-4 flex justify-end gap-2">
            <Button variant="secondary" onClick={() => setRemoving(null)}>
              Keep room
            </Button>
            <Button
              onClick={() => {
                setValue((v) => ({ ...v, rooms: v.rooms.filter((r) => r.id !== removing) }));
                setRemoving(null);
              }}
            >
              Remove room
            </Button>
          </div>
        </Dialog>
      )}
      {guard.leaving && (
        <Dialog open title="Leave without saving?" onClose={guard.stay}>
          <p>Your changes to the draft have not been saved.</p>
          <div className="mt-4 flex justify-end gap-2">
            <Button variant="secondary" onClick={guard.stay}>
              Stay
            </Button>
            <Button onClick={guard.leave}>Leave</Button>
          </div>
        </Dialog>
      )}
    </div>
  );
}
````

New file `frontend/src/pages/inspections/draft.ts`:

````ts
import type { components } from "@/api/schema";

export type FileOut = components["schemas"]["FileOut"];
export type DraftOut = components["schemas"]["DraftOut"];
export type Observation = { id: string; text: string; severity: "info" | "minor" | "attention" | "urgent"; follow_up: boolean; photo_ids: string[] };
export type Room = {
  id: string;
  name: string;
  condition: "good" | "fair" | "poor" | "not_inspected" | null;
  notes: string;
  inventory_changes: string;
  photo_ids: string[];
  observations: Observation[];
};
export type Meter = { id: string; type: "electricity" | "gas" | "water" | "heat" | "other"; label: string; serial: string; reading: string; unit: string; photo_id: string | null };
export type Draft = {
  revision: number;
  conducted_on: string;
  attendees: string;
  tenant_present: "yes" | "no" | "not_recorded";
  summary: string;
  rooms: Room[];
  meters: Meter[];
};

/** Limits shared with the API (spec 8b, section 5.5). */
export const LIMITS = { rooms: 40, observations: 30, meters: 10, roomPhotos: 30, observationPhotos: 10, roomName: 80, text: 2000, observation: 1000, attendees: 500, summary: 5000 };
export const READING = /^\d+(\.\d+)?$/;
export const METER_TYPES: Record<string, string> = { electricity: "Electricity", gas: "Gas", water: "Water", heat: "Heat", other: "Other" };

/** A random id for a new room, observation or meter (the API keeps the ids the editor sends). */
export function newId(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

export function fromOut(out: DraftOut): Draft {
  const content = out.content as { rooms?: Room[]; meters?: Meter[] };
  return {
    revision: out.revision,
    conducted_on: out.conducted_on ?? "",
    attendees: out.attendees,
    tenant_present: out.tenant_present,
    summary: out.summary,
    rooms: content.rooms ?? [],
    meters: content.meters ?? [],
  };
}

export function toBody(d: Draft) {
  return {
    revision: d.revision,
    conducted_on: d.conducted_on || null,
    attendees: d.attendees,
    tenant_present: d.tenant_present,
    summary: d.summary,
    content: { rooms: d.rooms, meters: d.meters },
  };
}

export function emptyRoom(): Room {
  return { id: newId(), name: "", condition: null, notes: "", inventory_changes: "", photo_ids: [], observations: [] };
}

export function emptyObservation(): Observation {
  return { id: newId(), text: "", severity: "info", follow_up: false, photo_ids: [] };
}

export function emptyMeter(): Meter {
  return { id: newId(), type: "electricity", label: "", serial: "", reading: "", unit: "", photo_id: null };
}

/** Checks made before a save: the lengths the API refuses (spec 7.8). */
export function saveProblems(d: Draft): string[] {
  const found: string[] = [];
  if (d.attendees.trim().length > LIMITS.attendees) found.push("Who attended: Enter up to 500 characters");
  if (d.summary.trim().length > LIMITS.summary) found.push("Summary: Enter up to 5,000 characters");
  d.rooms.forEach((r, i) => {
    const name = r.name.trim() || `Room ${i + 1}`;
    if (r.name.trim() === "" || r.name.trim().length > LIMITS.roomName) found.push(`Room ${i + 1}: Enter a room name of up to 80 characters`);
    if (r.notes.trim().length > LIMITS.text || r.inventory_changes.trim().length > LIMITS.text) found.push(`${name}: Enter up to 2,000 characters`);
    r.observations.forEach((o) => {
      if (o.text.trim() === "" || o.text.trim().length > LIMITS.observation) found.push(`${name}: Describe the observation in up to 1,000 characters`);
    });
  });
  d.meters.forEach((m, i) => {
    if (m.reading !== "" && !READING.test(m.reading)) found.push(`Meter ${i + 1}: Enter the reading as digits, for example 012345.6`);
  });
  return found;
}

/** The extra rules for publishing (spec 7.4). */
export function publishProblems(d: Draft, today: string): string[] {
  const found = saveProblems(d);
  if (!d.conducted_on || d.conducted_on > today) found.unshift("Enter the date the inspection was carried out (not in the future)");
  if (d.rooms.length === 0) found.push("Add at least one room before publishing");
  else if (d.rooms.some((r) => r.condition === null)) found.push("Choose a condition for every room before publishing");
  d.meters.forEach((m, i) => {
    if (!READING.test(m.reading)) found.push(`Meter ${i + 1}: Enter the reading as digits, for example 012345.6`);
  });
  return Array.from(new Set(found));
}
````

Diff for `frontend/src/routes.tsx`:

````diff
diff --git a/frontend/src/routes.tsx b/frontend/src/routes.tsx
index 1f64943..af607c9 100644
--- a/frontend/src/routes.tsx
+++ b/frontend/src/routes.tsx
@@ -12,6 +12,7 @@ import { Home } from "@/pages/Home";
 import { InspectionDetail } from "@/pages/inspections/InspectionDetail";
 import { InspectionNew } from "@/pages/inspections/InspectionNew";
 import { InspectionsList } from "@/pages/inspections/InspectionsList";
+import { ReportEditor } from "@/pages/inspections/ReportEditor";
 import { IssueDetail } from "@/pages/issues/IssueDetail";
 import { IssueNew } from "@/pages/issues/IssueNew";
 import { IssuesList } from "@/pages/issues/IssuesList";
@@ -120,6 +121,7 @@ function MainRoutes() {
         <Route path="/inspections" element={<InspectionsList />} />
         <Route path="/inspections/new" element={<InspectionNew />} />
         <Route path="/inspections/:inspectionId" element={<InspectionDetail />} />
+        <Route path="/inspections/:inspectionId/report" element={<ReportEditor />} />
         <Route path="/complaints" element={<ComplaintsList />} />
         <Route path="/complaints/new" element={<ComplaintNew />} />
         <Route path="/complaints/:complaintId" element={<ComplaintDetail />} />
````

- [ ] **Step 4: Run the tests and the gate**

```bash
export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"
cd frontend && npm run lint && npm run typecheck && npm test
```

Expected: clean lint and type-check; every frontend test passes (454 in the verified build).

- [ ] **Step 5: Commit**

```bash
git add frontend/src/pages/cases/EvidenceUploader.tsx frontend/src/pages/cases/FileGallery.tsx frontend/src/pages/inspections/PhotoField.tsx frontend/src/pages/inspections/ReportEditor.tsx frontend/src/pages/inspections/draft.ts frontend/src/pages/inspections/report-editor.test.tsx frontend/src/routes.tsx frontend/src/test/fixtures.ts
git commit -m "feat(inspections): report editor with rooms, observations, meters, photos and publishing" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```

### Task F-4: Report page, acknowledgements, sharing, plan and inspection cards, email switch

`/inspections/:inspectionId/reports/:version`: details, "Version n of total" with links to the others, the banner "A newer version of this report exists", rooms with condition, photos with their dates, observations, the meter table, Print, "Share with the tenants" after a confirmation, the acknowledge box (tenants are told it does not mean agreeing), the acknowledgement list for the managing side, the per-version comment and the text for a removed report. Cards: Home (counts linking to the tabs; tenants see the next proposed visit and reports to read), property (plan with the "Regular inspections" dialog for the managing side, next visit, latest report, Schedule or Request), tenancy (check-in and check-out first) and My tenancy. The profile gains "Email me about inspections" and the notification type labels.

**Files:**

- Modify: `frontend/src/pages/Home.tsx`
- Create: `frontend/src/pages/inspections/InspectionCards.tsx`
- Create: `frontend/src/pages/inspections/ReportView.tsx`
- Create: `frontend/src/pages/inspections/inspection-report.test.tsx`
- Modify: `frontend/src/pages/notifications/labels.ts`
- Modify: `frontend/src/pages/properties/PropertyDetail.tsx`
- Modify: `frontend/src/pages/tenancies/MyTenancy.tsx`
- Modify: `frontend/src/pages/tenancies/TenancyDetail.tsx`
- Modify: `frontend/src/routes.tsx`
- Modify: `frontend/src/test/fixtures.ts`
- Modify: `frontend/src/test/handlers.ts`

**Interfaces:**

- `ReportView.tsx`: `ReportView`; `InspectionCards.tsx`: `HomeInspectionsCard`, `PropertyInspectionsCard({ propertyId, archived })`, `TenancyInspectionsCard({ tenancyId, propertyId, active })`, `MyTenancyInspectionsCard({ tenancyId })`.
- `src/pages/notifications/labels.ts`: category `inspections` and the ten type labels.
- `src/test/fixtures.ts`: `reportFixture`; `handlers.ts` defaults for `/inspections/summary`, `/properties/:id/inspection-plan` and the `inspections` preference.

- [ ] **Step 1: Write the tests**

New file `frontend/src/pages/inspections/inspection-report.test.tsx`:

````tsx
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import {
  TENANCY_LIST,
  inspectionFixture,
  inspectionItemFixture,
  meFixture,
  propertyFixture,
  reportFixture,
  reportItemFixture,
  tenancyFixture,
  type Role,
} from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

function signIn(role: Role) {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))));
}

function reportServer(inspection = inspectionFixture({ status: "completed", latest_version: 2 }), report = reportFixture()) {
  server.use(
    http.get("*/api/v1/inspections/:id", () => HttpResponse.json(inspection)),
    http.get("*/api/v1/inspections/:id/reports", () => HttpResponse.json([reportItemFixture({ version: 2 }), reportItemFixture()])),
    http.get("*/api/v1/inspections/:id/reports/:version", () => HttpResponse.json(report)),
    http.get("*/api/v1/evidence/:id/thumbnail", ({ params }) => HttpResponse.json({ url: `https://documents.test/thumb/${String(params.id)}`, expires_in: 300 })),
  );
}

test("a published version shows its rooms, photos with their dates, observations and meters", async () => {
  signIn("agency_staff");
  reportServer(undefined, reportFixture({ latest: false, total_versions: 2, acknowledgements: [{ name: "Olivia Bennett", role_label: "Landlord", acknowledged_at: "2027-01-22T09:00:00Z", is_me: false }] }));
  renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1/reports/1" });
  expect(await screen.findByRole("heading", { name: "Inspection report INS-00001, version 1" })).toBeInTheDocument();
  expect(screen.getByRole("note")).toHaveTextContent("A newer version of this report exists");
  const versions = screen.getByRole("navigation", { name: "Versions" });
  expect(within(versions).getByText("Version 1 of 2")).toBeInTheDocument();
  expect(await within(versions).findByRole("link", { name: "Version 2" })).toHaveAttribute("href", "/inspections/ins-1/reports/2");
  const bathroom = screen.getByRole("region", { name: "Bathroom" });
  expect(within(bathroom).getByText("Fair")).toBeInTheDocument();
  expect(within(bathroom).getByText("Grout needs cleaning")).toBeInTheDocument();
  const photos = within(bathroom).getByRole("list", { name: "Bathroom photos" });
  expect(within(photos).getByText("Taken 20 Jan 2027, 10:15 (device time, not verified)")).toBeInTheDocument();
  expect(within(photos).getByText("Added 20 Jan 2027, 11:00")).toBeInTheDocument();
  const observations = within(bathroom).getByRole("list", { name: "Bathroom observations" });
  expect(within(observations).getByText("Dripping tap")).toBeInTheDocument();
  expect(within(observations).getByText("Needs follow-up")).toBeInTheDocument();
  const meters = screen.getByRole("region", { name: "Meter readings" });
  expect(within(meters).getByRole("row", { name: /Electricity Main E123 012345.6 kWh/ })).toBeInTheDocument();
  expect(screen.getByRole("region", { name: "Acknowledgements" })).toHaveTextContent("Olivia Bennett (Landlord), 22 Jan 2027");
  expect(screen.getByRole("button", { name: "Print" })).toBeInTheDocument();
});

test("the managing side shares a version only after confirming", async () => {
  signIn("agency_staff");
  let shared = 0;
  reportServer(undefined, reportFixture({ can_share: true }));
  server.use(
    http.post("*/api/v1/inspections/:id/reports/:version/share", () => {
      shared += 1;
      return HttpResponse.json(reportFixture({ shared_with_tenants_at: "2027-01-22T09:00:00Z" }));
    }),
  );
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1/reports/1" });
  await user.click(await screen.findByRole("button", { name: "Share with the tenants" }));
  const dialog = screen.getByRole("dialog", { name: "Share with the tenants" });
  expect(dialog).toHaveTextContent("The tenants will be able to read this version. This cannot be undone.");
  expect(shared).toBe(0);
  await user.click(within(dialog).getByRole("button", { name: "Share version 1" }));
  await vi.waitFor(() => expect(shared).toBe(1));
});

test("a tenant acknowledges without agreeing and comments on the version", async () => {
  signIn("tenant");
  const comments: unknown[] = [];
  let acknowledged = 0;
  reportServer(inspectionFixture({ level: "tenant", status: "completed", latest_version: 1, can_comment: true }), reportFixture({ can_acknowledge: true }));
  server.use(
    http.post("*/api/v1/inspections/:id/reports/:version/acknowledge", () => {
      acknowledged += 1;
      return HttpResponse.json({ acknowledged_at: "2027-01-22T09:00:00Z" });
    }),
    http.post("*/api/v1/inspections/:id/comments", async ({ request }) => {
      comments.push(await request.json());
      return HttpResponse.json({}, { status: 201 });
    }),
  );
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1/reports/1" });
  const box = await screen.findByRole("region", { name: "I have read this report" });
  expect(box).toHaveTextContent("Acknowledging means you have read the report. It does not mean you agree with it.");
  await user.click(within(box).getByRole("button", { name: "Acknowledge" }));
  await vi.waitFor(() => expect(acknowledged).toBe(1));
  expect(screen.queryByRole("region", { name: "Acknowledgements" })).toBeNull();
  await user.type(screen.getByLabelText(/Add a comment about this report/), "The tap was already reported");
  await user.click(screen.getByRole("button", { name: "Post comment" }));
  await vi.waitFor(() => expect(comments).toEqual([expect.objectContaining({ body: "The tap was already reported", report_version: 1 })]));
});

test("a removed report says so instead of showing content", async () => {
  signIn("landlord");
  reportServer(inspectionFixture({ level: "landlord", status: "completed", latest_version: 1, can_comment: false }), reportFixture({ purged: true, my_acknowledgement: "2027-01-22T09:00:00Z" }));
  renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1/reports/1" });
  expect(await screen.findByText("The content of this report was removed under the retention policy.")).toBeInTheDocument();
  expect(screen.queryByRole("region", { name: "Bathroom" })).toBeNull();
  expect(screen.getByRole("status")).toHaveTextContent("You acknowledged this version on 22 Jan 2027");
});

test("home shows inspection counts that link to the tabs", async () => {
  signIn("agency_staff");
  server.use(
    http.get("*/api/v1/inspections/summary", () =>
      HttpResponse.json({ upcoming: 3, overdue: 1, awaiting_report: 2, requests: 1, awaiting_acknowledgement: null, replies_outstanding: null }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/home" });
  const card = await screen.findByRole("region", { name: "Inspections" });
  const counts = await within(card).findByRole("list", { name: "Inspection counts" });
  expect(within(counts).getAllByRole("link").map((a) => [a.textContent, a.getAttribute("href")])).toEqual([
    ["Upcoming: 3", "/inspections"],
    ["Overdue: 1", "/inspections?tab=overdue"],
    ["Awaiting report: 2", "/inspections?tab=awaiting_report"],
    ["Requests: 1", "/inspections?tab=requests"],
  ]);
});

test("a tenant's home shows the next proposed visit and reports to read", async () => {
  signIn("tenant");
  server.use(
    http.get("*/api/v1/inspections/summary", () =>
      HttpResponse.json({ upcoming: 1, overdue: null, awaiting_report: null, requests: null, awaiting_acknowledgement: 1, replies_outstanding: 1 }),
    ),
    http.get("*/api/v1/inspections", () => HttpResponse.json({ items: [inspectionItemFixture()], next_cursor: null })),
  );
  renderWithProviders(<AppRoutes />, { route: "/home" });
  const card = await screen.findByRole("region", { name: "Inspections" });
  expect(await within(card).findByRole("link", { name: /Next proposed visit: 20 Jan 2027, 10:00 to 12:00/ })).toHaveTextContent("Reply needed");
  expect(within(card).getByText("Reports to read: 1")).toBeInTheDocument();
});

test("the property card shows the plan, and the managing side changes it", async () => {
  signIn("agency_staff");
  const saved: unknown[] = [];
  server.use(
    http.get("*/api/v1/properties/p-riverside", () => HttpResponse.json(propertyFixture())),
    http.get("*/api/v1/properties/:id/inspection-plan", () =>
      HttpResponse.json({ property_id: "p-riverside", interval_months: 6, starts_on: "2026-06-01", next_due_on: "2027-06-01", overdue: false }),
    ),
    http.put("*/api/v1/properties/:id/inspection-plan", async ({ request }) => {
      saved.push(await request.json());
      return HttpResponse.json({ property_id: "p-riverside", interval_months: 3, starts_on: "2027-02-01", next_due_on: "2027-02-01", overdue: false });
    }),
    http.get("*/api/v1/inspections", () =>
      HttpResponse.json({ items: [inspectionItemFixture(), inspectionItemFixture({ id: "ins-0", reference: "INS-00000", status: "completed", latest_version: 1 })], next_cursor: null }),
    ),
  );
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  const card = await screen.findByRole("region", { name: "Inspections" });
  expect(await within(card).findByText(/Every 6 months, next due 01 Jun 2027/)).toBeInTheDocument();
  expect(await within(card).findByText("Next visit: 20 Jan 2027, 10:00 to 12:00")).toBeInTheDocument();
  expect(within(card).getByRole("link", { name: "Latest report: INS-00000, version 1" })).toHaveAttribute("href", "/inspections/ins-0/reports/1");
  expect(within(card).getByRole("link", { name: "Schedule an inspection" })).toHaveAttribute("href", "/inspections/new?property=p-riverside");
  await user.click(within(card).getByRole("button", { name: "Change inspection plan" }));
  const dialog = screen.getByRole("dialog", { name: "Regular inspections" });
  await user.selectOptions(within(dialog).getByLabelText("How often?"), "3");
  await user.clear(within(dialog).getByLabelText(/First due on/));
  await user.click(within(dialog).getByRole("button", { name: "Save" }));
  expect(within(dialog).getByText("Choose when the first inspection is due")).toBeInTheDocument();
  await user.type(within(dialog).getByLabelText(/First due on/), "2027-02-01");
  await user.click(within(dialog).getByRole("button", { name: "Save" }));
  await vi.waitFor(() => expect(saved).toEqual([{ interval_months: 3, starts_on: "2027-02-01" }]));
});

test("landlords see the plan without a change button and may request an inspection", async () => {
  signIn("landlord");
  server.use(http.get("*/api/v1/properties/p-riverside", () => HttpResponse.json(propertyFixture({ can_manage: false }))));
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  const card = await screen.findByRole("region", { name: "Inspections" });
  expect(await within(card).findByText("No regular inspections")).toBeInTheDocument();
  expect(within(card).queryByRole("button", { name: "Change inspection plan" })).toBeNull();
  expect(within(card).getByRole("link", { name: "Request an inspection" })).toBeInTheDocument();
});

test("the tenancy card lists check-in and check-out first", async () => {
  signIn("agency_staff");
  server.use(
    http.get("*/api/v1/tenancies/t-riverside", () => HttpResponse.json(tenancyFixture({ status: "active" }))),
    http.get("*/api/v1/inspections", () =>
      HttpResponse.json({ items: [inspectionItemFixture({ purpose: "check_in", status: "completed", planned_on: "2026-12-01", latest_version: 1 })], next_cursor: null }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  const card = await screen.findByRole("region", { name: "Inspections" });
  const moves = await within(card).findByRole("list", { name: "Check-in and check-out" });
  expect(within(moves).getAllByRole("listitem").map((li) => li.textContent)).toEqual(["Check-in: completed 01 Dec 2026", "Check-out: not recorded"]);
  expect(within(card).getByRole("link", { name: "Schedule an inspection" })).toHaveAttribute("href", "/inspections/new?property=p-riverside&tenancy=t-riverside");
});

test("My tenancy shows the proposed visit with the reply and the shared reports", async () => {
  signIn("tenant");
  server.use(
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: TENANCY_LIST, next_cursor: null })),
    http.get("*/api/v1/tenancies/t-riverside", () => HttpResponse.json(tenancyFixture({ status: "active" }))),
    http.get("*/api/v1/inspections", () =>
      HttpResponse.json({
        items: [
          inspectionItemFixture({ tenant_response: "suits" }),
          inspectionItemFixture({ id: "ins-0", reference: "INS-00000", purpose: "check_in", status: "completed", latest_version: 1, bucket_flags: [] }),
        ],
        next_cursor: null,
      }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancy" });
  const card = await screen.findByRole("region", { name: "Inspections" });
  expect(await within(card).findByRole("link", { name: /Proposed visit: 20 Jan 2027, 10:00 to 12:00 · You replied: / })).toHaveAttribute("href", "/inspections/ins-1");
  expect(within(card).getByRole("link", { name: "INS-00000 report, version 1" })).toHaveAttribute("href", "/inspections/ins-0/reports/1");
});

test("the profile has an email switch for inspections", async () => {
  signIn("landlord");
  const saved: unknown[] = [];
  server.use(
    http.put("*/api/v1/me/notification-preferences", async ({ request }) => {
      saved.push(await request.json());
      return HttpResponse.json({ categories: [{ category: "inspections", email_enabled: false }] });
    }),
  );
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/profile" });
  await user.click(await screen.findByRole("checkbox", { name: "Email me about inspections" }));
  await vi.waitFor(() => expect(saved).toEqual([{ categories: [{ category: "inspections", email_enabled: false }] }]));
});
````

Diff for `frontend/src/test/fixtures.ts`:

````diff
diff --git a/frontend/src/test/fixtures.ts b/frontend/src/test/fixtures.ts
index a966cc0..6a132b2 100644
--- a/frontend/src/test/fixtures.ts
+++ b/frontend/src/test/fixtures.ts
@@ -939,3 +939,42 @@ export function draftFixture(overrides: Partial<Schemas["DraftOut"]> = {}): Sche
     ...overrides,
   };
 }
+
+export function reportFixture(overrides: Partial<Schemas["app__inspections__schemas__ReportOut"]> = {}): Schemas["app__inspections__schemas__ReportOut"] {
+  return {
+    version: 1,
+    total_versions: 1,
+    latest: true,
+    conducted_on: "2027-01-20",
+    attendees: "Emma Carter, Liam Patel",
+    tenant_present: "yes",
+    summary: "The flat is in good order.",
+    content: reportContent({
+      rooms: [
+        {
+          id: "00000000-0000-4000-8000-000000000001",
+          name: "Bathroom",
+          condition: "fair",
+          notes: "Grout needs cleaning",
+          inventory_changes: "",
+          photo_ids: ["ph-1"],
+          observations: [{ id: "00000000-0000-4000-8000-000000000011", text: "Dripping tap", severity: "attention", follow_up: true, photo_ids: [] }],
+        },
+      ],
+      meters: [{ id: "00000000-0000-4000-8000-000000000021", type: "electricity", label: "Main", serial: "E123", reading: "012345.6", unit: "kWh", photo_id: null }],
+    }),
+    files: [evidenceFixture({ id: "ph-1", display_filename: "bath.jpg", captured_at: "2027-01-20T10:15:00Z", created_at: "2027-01-20T11:00:00Z" })],
+    published_at: "2027-01-21T09:00:00Z",
+    published_by: "Emma Carter",
+    shared_with_tenants_at: null,
+    change_note: "",
+    observations_total: 1,
+    observations_new: 1,
+    acknowledgements: [],
+    my_acknowledgement: null,
+    can_acknowledge: false,
+    can_share: false,
+    purged: false,
+    ...overrides,
+  };
+}
````

Diff for `frontend/src/test/handlers.ts`:

````diff
diff --git a/frontend/src/test/handlers.ts b/frontend/src/test/handlers.ts
index f2b9d21..49a104c 100644
--- a/frontend/src/test/handlers.ts
+++ b/frontend/src/test/handlers.ts
@@ -36,6 +36,7 @@ export const handlers = [
         { category: "messages", email_enabled: true },
         { category: "issues", email_enabled: true },
         { category: "complaints", email_enabled: true },
+        { category: "inspections", email_enabled: true },
       ],
     }),
   ),
@@ -49,6 +50,12 @@ export const handlers = [
   http.get("*/api/v1/complaints/summary", () => HttpResponse.json({ open: 0, overdue: 0, escalated: 0 })),
   // Inspections (8b): the list, Home cards and the property, tenancy and My tenancy cards.
   http.get("*/api/v1/inspections", () => HttpResponse.json({ items: [], next_cursor: null })),
+  http.get("*/api/v1/inspections/summary", () =>
+    HttpResponse.json({ upcoming: 0, overdue: 0, awaiting_report: 0, requests: 0, awaiting_acknowledgement: null, replies_outstanding: null }),
+  ),
+  http.get("*/api/v1/properties/:propertyId/inspection-plan", ({ params }) =>
+    HttpResponse.json({ property_id: params.propertyId, interval_months: null, starts_on: null, next_due_on: null, overdue: false }),
+  ),
   http.get("*/api/v1/inspections/due-properties", () => HttpResponse.json({ items: [], next_cursor: null })),
   http.get("*/api/v1/inspections/last-message", () => HttpResponse.json({ notice_message: "" })),
   http.get("*/api/v1/inspections/:inspectionId/reports", () => HttpResponse.json([])),
````

- [ ] **Step 2: Run them and see them fail**

```bash
export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"
cd frontend && npx vitest run src/pages/inspections/inspection-report.test.tsx
```

Expected: all 11 tests fail: the report page route, the four cards and the email switch do not exist yet.

- [ ] **Step 3: Implement**

Diff for `frontend/src/pages/Home.tsx`:

````diff
diff --git a/frontend/src/pages/Home.tsx b/frontend/src/pages/Home.tsx
index e8d7e2b..e92ebe1 100644
--- a/frontend/src/pages/Home.tsx
+++ b/frontend/src/pages/Home.tsx
@@ -7,6 +7,7 @@ import { useSelfManaged } from "@/auth/workspace";
 import { ROLE_LABELS } from "@/layout/nav";
 import { ActionNeededCard, AgreementSummaryCard } from "@/pages/agreements/AgreementsPage";
 import { OpenComplaintsCard, OpenIssuesCard, YourComplaintsCard, YourIssuesCard } from "@/pages/cases/HomeCards";
+import { HomeInspectionsCard } from "@/pages/inspections/InspectionCards";
 import { Button, Card, Hero, useToast } from "@/ui";
 
 function greeting(date = new Date()): string {
@@ -69,6 +70,7 @@ export function Home() {
           {can("complaints.raise") && <YourComplaintsCard />}
         </div>
       )}
+      {can("inspections.view") && <HomeInspectionsCard />}
       <Hero title="Your dashboard is on its way" subtitle="Properties, agreements, rent and issues arrive in the next releases." />
       <Card title="What you can do now">
         <p className="text-sm text-body">
````

New file `frontend/src/pages/inspections/InspectionCards.tsx`:

````tsx
import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "@/api/client";
import { errorText, fieldErrors, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { formatDate } from "@/lib/format";
import { Button, Card, DateField, Dialog, FormError, SelectField } from "@/ui";
import { InspectionRow } from "./InspectionsList";
import { REPLIES, visitText } from "./labels";
import { INSPECTIONS_KEY, type InspectionItem } from "./queries";

const MORE = "inline-flex h-11 items-center text-sm font-semibold text-primary";
const ACTION = "inline-flex h-11 items-center rounded-xl border border-line px-4 text-sm font-semibold text-navy hover:bg-surface";
const INTERVALS = [1, 2, 3, 4, 6, 12];

function useInspections(filter: { property_id?: string; tenancy_id?: string }, key: string) {
  return useQuery({
    queryKey: [...INSPECTIONS_KEY, key, filter],
    queryFn: async () => unwrap(await api.GET("/api/v1/inspections", { params: { query: { ...filter, limit: 25 } } })).items,
  });
}

function CountLink({ label, count, tab }: { label: string; count: number | null | undefined; tab: string }) {
  if (count === null || count === undefined) return null;
  return (
    <li>
      <Link className="inline-flex min-h-11 items-center text-sm text-navy hover:text-primary" to={tab ? `/inspections?tab=${tab}` : "/inspections"}>
        {`${label}: ${count}`}
      </Link>
    </li>
  );
}

/** Home "Inspections" (spec 8b, section 11): counts for the managing side and landlords, the next
 * proposed visit and reports to read for tenants. */
export function HomeInspectionsCard() {
  const { can } = useAuth();
  const manage = can("inspections.manage");
  const landlord = can("inspections.request");
  const summary = useQuery({
    queryKey: [...INSPECTIONS_KEY, "summary"],
    queryFn: async () => unwrap(await api.GET("/api/v1/inspections/summary")),
  });
  const next = useQuery({
    queryKey: [...INSPECTIONS_KEY, "next"],
    enabled: !manage && !landlord,
    queryFn: async () => unwrap(await api.GET("/api/v1/inspections", { params: { query: { bucket: "upcoming", limit: 1 } } })).items[0] ?? null,
  });
  const s = summary.data;
  return (
    <Card title="Inspections">
      {summary.isPending ? (
        <p className="text-sm text-body">Loading inspections</p>
      ) : summary.isError ? (
        <p className="text-sm text-body">{errorText(summary.error, "Couldn't load inspections.")}</p>
      ) : manage || landlord ? (
        <ul aria-label="Inspection counts">
          <CountLink label="Upcoming" count={s?.upcoming} tab="" />
          <CountLink label="Overdue" count={s?.overdue} tab="overdue" />
          {manage && <CountLink label="Awaiting report" count={s?.awaiting_report} tab="awaiting_report" />}
          <CountLink label="Requests" count={s?.requests} tab="requests" />
          {landlord && <CountLink label="Reports to acknowledge" count={s?.awaiting_acknowledgement} tab="to_acknowledge" />}
        </ul>
      ) : (
        <div className="space-y-2 text-sm">
          {next.data ? (
            <Link className="block font-semibold text-navy hover:text-primary" to={`/inspections/${next.data.id}`}>
              {`Next proposed visit: ${visitText(next.data)}`}
              {next.data.tenant_response === "none" && <span className="ml-2 text-warning">Reply needed</span>}
            </Link>
          ) : (
            <p className="text-body">No visit proposed</p>
          )}
          <p className="text-navy">{`Reports to read: ${s?.awaiting_acknowledgement ?? 0}`}</p>
        </div>
      )}
      <Link to="/inspections" className={MORE}>View inspections</Link>
    </Card>
  );
}

function PlanDialog({ propertyId, interval, startsOn, onClose }: { propertyId: string; interval: number | null; startsOn: string | null; onClose: () => void }) {
  const [months, setMonths] = useState(interval ? String(interval) : "");
  const [start, setStart] = useState(startsOn ?? "");
  const [problem, setProblem] = useState<Record<string, string | undefined>>({});
  const save = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.PUT("/api/v1/properties/{property_id}/inspection-plan", {
          params: { path: { property_id: propertyId } },
          body: { interval_months: months ? Number(months) : null, starts_on: months ? start : null },
        }),
      ),
    onSuccess: onClose,
  });
  const server = fieldErrors(save.error);
  return (
    <Dialog open title="Regular inspections" onClose={onClose}>
      <form
        noValidate
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          const found = { starts_on: months && !start ? "Choose when the first inspection is due" : undefined };
          setProblem(found);
          if (!found.starts_on) save.mutate();
        }}
      >
        <SelectField
          label="How often?"
          name="interval_months"
          value={months}
          onChange={setMonths}
          options={[{ value: "", label: "No regular inspections" }, ...INTERVALS.map((m) => ({ value: String(m), label: m === 1 ? "Every month" : `Every ${m} months` }))]}
          error={server.interval_months}
        />
        {months && <DateField label="First due on" name="starts_on" value={start} onChange={setStart} error={problem.starts_on ?? server.starts_on} required />}
        <FormError error={Object.keys(server).length ? null : save.error} fallback="Could not save the plan" />
        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" loading={save.isPending}>
            Save
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

/** The property's "Inspections" card: the plan, the next visit, the latest report and the action. */
export function PropertyInspectionsCard({ propertyId, archived }: { propertyId: string; archived: boolean }) {
  const { can } = useAuth();
  const manage = can("inspections.manage");
  const [editing, setEditing] = useState(false);
  const plan = useQuery({
    queryKey: [...INSPECTIONS_KEY, "plan", propertyId],
    queryFn: async () => unwrap(await api.GET("/api/v1/properties/{property_id}/inspection-plan", { params: { path: { property_id: propertyId } } })),
  });
  const list = useInspections({ property_id: propertyId }, "property-card");
  const items = list.data ?? [];
  const upcoming = items.find((i) => i.status === "scheduled");
  const latest = items.find((i) => i.latest_version !== null);
  const p = plan.data;
  const planText = p?.interval_months
    ? `Every ${p.interval_months === 1 ? "month" : `${p.interval_months} months`}${p.next_due_on ? `, next due ${formatDate(p.next_due_on)}` : ""}`
    : "No regular inspections";
  return (
    <Card title="Inspections">
      <div className="space-y-2 text-sm">
        <p className="flex flex-wrap items-center gap-2 text-navy">
          {plan.isPending ? "Loading plan" : planText}
          {manage && !archived && (
            <button type="button" className="min-h-11 font-semibold text-primary" aria-label="Change inspection plan" onClick={() => setEditing(true)}>
              Change
            </button>
          )}
        </p>
        {upcoming && <p className="text-body">{`Next visit: ${visitText(upcoming)}`}</p>}
        {latest && (
          <Link className="font-semibold text-primary" to={`/inspections/${latest.id}/reports/${latest.latest_version}`}>
            {`Latest report: ${latest.reference}, version ${latest.latest_version}`}
          </Link>
        )}
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-3">
        {!archived && (manage || can("inspections.request")) && (
          <Link to={`/inspections/new?property=${propertyId}`} className={ACTION}>
            {manage ? "Schedule an inspection" : "Request an inspection"}
          </Link>
        )}
        <Link to={`/inspections?property=${propertyId}&tab=all`} className={MORE}>View all inspections</Link>
      </div>
      {editing && p && <PlanDialog propertyId={propertyId} interval={p.interval_months} startsOn={p.starts_on} onClose={() => {
        setEditing(false);
        void plan.refetch();
      }} />}
    </Card>
  );
}

function moveLine(items: InspectionItem[], purpose: "check_in" | "check_out", label: string): string {
  const done = items.find((i) => i.purpose === purpose && i.status === "completed");
  return done ? `${label}: completed ${done.planned_on ? formatDate(done.planned_on) : ""}`.trim() : `${label}: not recorded`;
}

/** The tenancy's "Inspections" card: check-in and check-out, then the other inspections. */
export function TenancyInspectionsCard({ tenancyId, propertyId, active }: { tenancyId: string; propertyId: string; active: boolean }) {
  const { can } = useAuth();
  const list = useInspections({ tenancy_id: tenancyId }, "tenancy-card");
  const items = list.data ?? [];
  return (
    <Card title="Inspections">
      {list.isPending ? (
        <p className="text-sm text-body">Loading inspections</p>
      ) : (
        <>
          <ul aria-label="Check-in and check-out" className="text-sm text-navy">
            <li>{moveLine(items, "check_in", "Check-in")}</li>
            <li>{moveLine(items, "check_out", "Check-out")}</li>
          </ul>
          {items.length > 0 && (
            <ul className="mt-2 divide-y divide-surface">
              {items.map((i) => (
                <li key={i.id}>
                  <InspectionRow inspection={i} showReply />
                </li>
              ))}
            </ul>
          )}
        </>
      )}
      {active && can("inspections.manage") && (
        <Link to={`/inspections/new?property=${propertyId}&tenancy=${tenancyId}`} className={`${ACTION} mt-3`}>
          Schedule an inspection
        </Link>
      )}
    </Card>
  );
}

/** My tenancy "Inspections": the next proposed visit with the reply status, and shared reports. */
export function MyTenancyInspectionsCard({ tenancyId }: { tenancyId: string }) {
  const list = useInspections({ tenancy_id: tenancyId }, "my-tenancy-card");
  const items = list.data ?? [];
  const next = items.find((i) => i.bucket_flags.includes("upcoming"));
  const reports = items.filter((i) => i.latest_version !== null);
  return (
    <Card title="Inspections">
      {list.isPending ? (
        <p className="text-sm text-body">Loading inspections</p>
      ) : (
        <div className="space-y-2 text-sm">
          {next ? (
            <Link className="block font-semibold text-navy hover:text-primary" to={`/inspections/${next.id}`}>
              {`Proposed visit: ${visitText(next)} · ${next.tenant_response === "none" || !next.tenant_response ? "Reply needed" : `You replied: ${REPLIES[next.tenant_response]}`}`}
            </Link>
          ) : (
            <p className="text-body">No visit proposed</p>
          )}
          {reports.length === 0 ? (
            <p className="text-body">No reports shared with you yet</p>
          ) : (
            <ul aria-label="Shared reports">
              {reports.map((i) => (
                <li key={i.id}>
                  <Link className="inline-flex min-h-11 items-center font-semibold text-primary" to={`/inspections/${i.id}/reports/${i.latest_version}`}>
                    {`${i.reference} report, version ${i.latest_version}`}
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      <Link to="/inspections" className={MORE}>View inspections</Link>
    </Card>
  );
}
````

New file `frontend/src/pages/inspections/ReportView.tsx`:

````tsx
import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api } from "@/api/client";
import { unwrap } from "@/api/errors";
import { formatDate } from "@/lib/format";
import { Badge, Button, Card, Dialog, FormError, LoadError, PageHeader, Spinner } from "@/ui";
import { Thumbnail } from "../cases/FileGallery";
import { CommentBox } from "./CommentBox";
import { METER_TYPES, type FileOut, type Meter, type Room } from "./draft";
import { CONDITIONS, SEVERITIES, TENANT_PRESENT } from "./labels";
import { photoDates } from "./PhotoField";
import { inspectionKey, type Inspection, useRefreshInspections } from "./queries";

type Report = NonNullable<ReturnType<typeof useReport>["data"]>;

function useReport(id: string, version: number) {
  return useQuery({
    queryKey: [...inspectionKey(id), "reports", version],
    queryFn: async () =>
      unwrap(await api.GET("/api/v1/inspections/{inspection_id}/reports/{version}", { params: { path: { inspection_id: id, version } } })),
  });
}

function Photos({ ids, files, label }: { ids: string[]; files: Record<string, FileOut>; label: string }) {
  const shown = ids.filter((id) => files[id]);
  if (shown.length === 0) return null;
  return (
    <ul aria-label={label} className="mt-2 grid gap-2 sm:grid-cols-2">
      {shown.map((id) => (
        <li key={id} className="flex items-center gap-3 rounded-xl border border-line p-2 text-xs text-body">
          {files[id].has_thumbnail && <Thumbnail file={files[id]} />}
          <span>
            {photoDates(files[id]).map((line) => (
              <span key={line} className="block">{line}</span>
            ))}
          </span>
        </li>
      ))}
    </ul>
  );
}

function RoomSection({ room, files }: { room: Room; files: Record<string, FileOut> }) {
  const [condition, tone] = CONDITIONS[room.condition ?? ""] ?? ["", "gray"];
  return (
    <section aria-label={room.name} className="rounded-card border border-line bg-white p-4 print:break-inside-avoid">
      <h2 className="flex flex-wrap items-center gap-2 text-base font-bold text-navy">
        {room.name}
        {condition && <Badge tone={tone}>{condition}</Badge>}
      </h2>
      {room.notes && <p className="mt-2 whitespace-pre-wrap break-words text-sm text-navy">{room.notes}</p>}
      {room.inventory_changes && <p className="mt-2 whitespace-pre-wrap break-words text-sm text-body">{`Inventory changes: ${room.inventory_changes}`}</p>}
      <Photos ids={room.photo_ids} files={files} label={`${room.name} photos`} />
      {room.observations.length > 0 && (
        <ul aria-label={`${room.name} observations`} className="mt-3 space-y-2">
          {room.observations.map((o) => {
            const [severity, sTone] = SEVERITIES[o.severity] ?? [o.severity, "gray"];
            return (
              <li key={o.id} className="rounded-xl bg-surface p-3 text-sm">
                <p className="flex flex-wrap items-center gap-2">
                  <Badge tone={sTone}>{severity}</Badge>
                  {o.follow_up && <span className="text-xs font-semibold text-body">Needs follow-up</span>}
                </p>
                <p className="mt-1 whitespace-pre-wrap break-words text-navy">{o.text}</p>
                <Photos ids={o.photo_ids} files={files} label="Observation photos" />
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

function Meters({ meters }: { meters: Meter[] }) {
  if (meters.length === 0) return null;
  return (
    <Card title="Meter readings">
      <table className="w-full text-left text-sm">
        <thead className="text-xs text-body">
          <tr>
            <th className="py-1">Type</th>
            <th className="py-1">Label</th>
            <th className="py-1">Serial number</th>
            <th className="py-1">Reading</th>
          </tr>
        </thead>
        <tbody>
          {meters.map((m) => (
            <tr key={m.id} className="border-t border-line">
              <td className="py-1">{METER_TYPES[m.type] ?? m.type}</td>
              <td className="py-1">{m.label}</td>
              <td className="py-1">{m.serial}</td>
              <td className="py-1">{`${m.reading}${m.unit ? ` ${m.unit}` : ""}`}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Card>
  );
}

function AcknowledgeBox({ inspection, report, onDone }: { inspection: Inspection; report: Report; onDone: () => Promise<void> }) {
  const acknowledge = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/inspections/{inspection_id}/reports/{version}/acknowledge", {
          params: { path: { inspection_id: inspection.id, version: report.version } },
        }),
      ),
    onSuccess: onDone,
  });
  if (report.my_acknowledgement) {
    return (
      <Card>
        <p role="status" className="text-sm text-navy">{`You acknowledged this version on ${formatDate(report.my_acknowledgement)}`}</p>
      </Card>
    );
  }
  if (!report.can_acknowledge) return null;
  return (
    <Card title="I have read this report">
      {inspection.level === "tenant" && (
        <p className="text-sm text-body">Acknowledging means you have read the report. It does not mean you agree with it.</p>
      )}
      <FormError error={acknowledge.error} fallback="Could not acknowledge the report" />
      <Button className="mt-3 print:hidden" loading={acknowledge.isPending} onClick={() => acknowledge.mutate()}>
        Acknowledge
      </Button>
    </Card>
  );
}

function ShareBox({ inspection, report, onDone }: { inspection: Inspection; report: Report; onDone: () => Promise<void> }) {
  const [asking, setAsking] = useState(false);
  const share = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/inspections/{inspection_id}/reports/{version}/share", {
          params: { path: { inspection_id: inspection.id, version: report.version } },
        }),
      ),
    onSuccess: async () => {
      setAsking(false);
      await onDone();
    },
  });
  return (
    <>
      <Button variant="secondary" className="print:hidden" onClick={() => setAsking(true)}>
        Share with the tenants
      </Button>
      {asking && (
        <Dialog open title="Share with the tenants" onClose={() => setAsking(false)}>
          <p>The tenants will be able to read this version. This cannot be undone.</p>
          <FormError error={share.error} fallback="Could not share the report" />
          <div className="mt-4 flex justify-end gap-2">
            <Button variant="secondary" onClick={() => setAsking(false)}>
              Cancel
            </Button>
            <Button loading={share.isPending} onClick={() => share.mutate()}>
              Share version {report.version}
            </Button>
          </div>
        </Dialog>
      )}
    </>
  );
}

/** One published version (spec 8b, section 11), as the reader may see it. */
export function ReportView() {
  const { inspectionId = "", version = "1" } = useParams();
  const number = Number(version);
  const refresh = useRefreshInspections();
  const inspection = useQuery({
    queryKey: inspectionKey(inspectionId),
    queryFn: async () => unwrap(await api.GET("/api/v1/inspections/{inspection_id}", { params: { path: { inspection_id: inspectionId } } })),
  });
  const report = useReport(inspectionId, number);
  const versions = useQuery({
    queryKey: [...inspectionKey(inspectionId), "reports"],
    queryFn: async () => unwrap(await api.GET("/api/v1/inspections/{inspection_id}/reports", { params: { path: { inspection_id: inspectionId } } })),
  });
  if (inspection.isPending || report.isPending) return <Spinner />;
  if (inspection.error) return <LoadError error={inspection.error} thing="inspection" onRetry={() => void inspection.refetch()} />;
  if (report.error) return <LoadError error={report.error} thing="report" onRetry={() => void report.refetch()} />;
  const i = inspection.data;
  const r = report.data;
  const content = r.content as unknown as { rooms?: Room[]; meters?: Meter[] };
  const files = Object.fromEntries(r.files.map((f) => [f.id, f]));
  const after = async () => {
    await refresh(i.id);
  };
  const others = (versions.data ?? []).map((v) => v.version).sort((a, b) => a - b);
  return (
    <div className="space-y-4">
      <PageHeader title={`Inspection report ${i.reference}, version ${r.version}`} back={`/inspections/${i.id}`} />
      {!r.latest && (
        <div role="note" className="rounded-card border border-line bg-amber-50 p-4 text-sm text-warning">
          A newer version of this report exists
        </div>
      )}
      <Card>
        <dl className="space-y-1 text-sm text-body">
          <div>{`Carried out on ${formatDate(r.conducted_on)}`}</div>
          {r.attendees && <div>{`Attended by: ${r.attendees}`}</div>}
          <div>{`Tenant present: ${TENANT_PRESENT[r.tenant_present] ?? r.tenant_present}`}</div>
          <div>{`Published ${formatDate(r.published_at)}`}</div>
          {r.version >= 2 && r.change_note && <div>{`What changed: ${r.change_note}`}</div>}
        </dl>
        <nav aria-label="Versions" className="mt-3 flex flex-wrap items-center gap-2 text-sm print:hidden">
          <span className="text-body">{`Version ${r.version} of ${r.total_versions}`}</span>
          {others
            .filter((v) => v !== r.version)
            .map((v) => (
              <Link key={v} className="inline-flex min-h-11 items-center font-semibold text-primary" to={`/inspections/${i.id}/reports/${v}`}>
                {`Version ${v}`}
              </Link>
            ))}
        </nav>
        <div className="mt-3 flex flex-wrap gap-2 print:hidden">
          <Button variant="secondary" onClick={() => window.print()}>
            Print
          </Button>
          {r.can_share && <ShareBox inspection={i} report={r} onDone={after} />}
        </div>
      </Card>
      {r.purged ? (
        <div role="note" className="rounded-card border border-line bg-surface p-4 text-sm text-body">
          The content of this report was removed under the retention policy.
        </div>
      ) : (
        <>
          {r.summary && (
            <Card title="Summary">
              <p className="whitespace-pre-wrap break-words text-sm text-navy">{r.summary}</p>
            </Card>
          )}
          {(content.rooms ?? []).map((room) => (
            <RoomSection key={room.id} room={room} files={files} />
          ))}
          <Meters meters={content.meters ?? []} />
        </>
      )}
      <AcknowledgeBox inspection={i} report={r} onDone={after} />
      {i.level === "manage" && r.acknowledgements.length > 0 && (
        <Card title="Acknowledgements">
          <ul className="text-sm text-navy">
            {r.acknowledgements.map((a) => (
              <li key={`${a.name}-${a.acknowledged_at}`}>{`${a.name} (${a.role_label}), ${formatDate(a.acknowledged_at)}`}</li>
            ))}
          </ul>
        </Card>
      )}
      {i.can_comment && !i.purged && (
        <div className="print:hidden">
          <CommentBox inspectionId={i.id} level={i.level} version={r.version} label={i.level === "tenant" ? "Add a comment about this report" : "Add a comment"} onPosted={after} />
        </div>
      )}
    </div>
  );
}
````

Diff for `frontend/src/pages/notifications/labels.ts`:

````diff
diff --git a/frontend/src/pages/notifications/labels.ts b/frontend/src/pages/notifications/labels.ts
index 2af692e..7661385 100644
--- a/frontend/src/pages/notifications/labels.ts
+++ b/frontend/src/pages/notifications/labels.ts
@@ -6,6 +6,7 @@ export const CATEGORIES = [
   { key: "messages", label: "Messages", hint: "New messages about your properties and tenancies" },
   { key: "issues", label: "Issues", hint: "New issues, updates, status changes and issues assigned to you" },
   { key: "complaints", label: "Complaints", hint: "New complaints, responses, outcomes and complaints assigned to you" },
+  { key: "inspections", label: "Inspections", hint: "Proposed visits, replies, reports and comments on inspections" },
 ] as const;
 
 const TYPE_LABELS: Record<string, string> = {
@@ -25,6 +26,16 @@ const TYPE_LABELS: Record<string, string> = {
   "complaint.assigned": "Complaint assigned to you",
   "complaint.internal_note": "Internal note on a complaint",
   "complaint.closed": "Complaint closed",
+  "inspection.requested": "Inspection requested",
+  "inspection.proposed": "Inspection visit proposed",
+  "inspection.rescheduled": "Inspection visit moved",
+  "inspection.cancelled": "Inspection cancelled",
+  "inspection.reply": "Reply about an inspection",
+  "inspection.missed": "Inspection did not go ahead",
+  "inspection.report_published": "Inspection report published",
+  "inspection.report_shared": "Inspection report shared",
+  "inspection.comment": "Comment on an inspection",
+  "inspection.acknowledged": "Inspection report acknowledged",
 };
 
 export function typeLabel(type: string): string {
````

Diff for `frontend/src/pages/properties/PropertyDetail.tsx`:

````diff
diff --git a/frontend/src/pages/properties/PropertyDetail.tsx b/frontend/src/pages/properties/PropertyDetail.tsx
index 35c07e2..e81f46d 100644
--- a/frontend/src/pages/properties/PropertyDetail.tsx
+++ b/frontend/src/pages/properties/PropertyDetail.tsx
@@ -12,6 +12,7 @@ import { ListingCard } from "../listings/ListingCard";
 import { ApprovalToggle } from "./ApprovalToggle";
 import { PropertyActions } from "./PropertyActions";
 import { TenanciesCard } from "../tenancies/TenanciesCard";
+import { PropertyInspectionsCard } from "../inspections/InspectionCards";
 import { IssuesCard } from "../issues/IssuesCard";
 import { MessagesCard } from "../messages/MessagesCard";
 import { ViewingsCard } from "../viewings/ViewingsCard";
@@ -114,6 +115,7 @@ function PropertyDetailBody({ propertyId }: { propertyId: string }) {
             action={can("issues.manage") && !p.archived_at ? { label: "Record an issue", to: `/issues/new?property=${p.id}` } : undefined}
           />
         )}
+        {can("inspections.view") && <PropertyInspectionsCard propertyId={p.id} archived={p.archived_at !== null} />}
       </div>
     </div>
   );
````

Diff for `frontend/src/pages/tenancies/MyTenancy.tsx`:

````diff
diff --git a/frontend/src/pages/tenancies/MyTenancy.tsx b/frontend/src/pages/tenancies/MyTenancy.tsx
index ff96ee3..5022db7 100644
--- a/frontend/src/pages/tenancies/MyTenancy.tsx
+++ b/frontend/src/pages/tenancies/MyTenancy.tsx
@@ -9,6 +9,7 @@ import { JURISDICTION_LABELS, PROPERTY_TYPE_LABELS, label } from "@/lib/labels";
 import { Badge, Card, EmptyState, KeyValue, LoadError, PageHeader, SelectField, Spinner } from "@/ui";
 import { YourAgreement } from "../agreements/YourAgreement";
 import { Forbidden } from "../Forbidden";
+import { MyTenancyInspectionsCard } from "../inspections/InspectionCards";
 import { IssuesCard } from "../issues/IssuesCard";
 import { MessagesCard } from "../messages/MessagesCard";
 import { termText, useTenancyQuery } from "./queries";
@@ -108,6 +109,7 @@ function MyTenancyBody() {
               action={can("issues.report") ? { label: "Report an issue", to: `/issues/new?tenancy=${t.id}` } : undefined}
             />
           )}
+          {can("inspections.view") && <MyTenancyInspectionsCard tenancyId={t.id} />}
           {t.tenants.length > 1 && (
             <Card title="Tenants">
               <ul className="divide-y divide-surface">
````

Diff for `frontend/src/pages/tenancies/TenancyDetail.tsx`:

````diff
diff --git a/frontend/src/pages/tenancies/TenancyDetail.tsx b/frontend/src/pages/tenancies/TenancyDetail.tsx
index 756b06b..e2b8be3 100644
--- a/frontend/src/pages/tenancies/TenancyDetail.tsx
+++ b/frontend/src/pages/tenancies/TenancyDetail.tsx
@@ -7,6 +7,7 @@ import { END_REASON_LABELS, JURISDICTION_LABELS, label } from "@/lib/labels";
 import { Badge, Card, KeyValue, LoadError, PageHeader, Spinner, StatusBadge } from "@/ui";
 import { AgreementCard } from "../agreements/AgreementCard";
 import { Forbidden } from "../Forbidden";
+import { TenancyInspectionsCard } from "../inspections/InspectionCards";
 import { IssuesCard } from "../issues/IssuesCard";
 import { MessagesCard } from "../messages/MessagesCard";
 import { ActiveManagement } from "./ActiveManagement";
@@ -87,6 +88,7 @@ function TenancyDetailBody({ tenancyId }: { tenancyId: string }) {
             action={can("issues.manage") && t.status === "active" ? { label: "Record an issue", to: `/issues/new?property=${t.property_id}&tenancy=${t.id}` } : undefined}
           />
         )}
+        {can("inspections.view") && <TenancyInspectionsCard tenancyId={t.id} propertyId={t.property_id} active={t.status === "active"} />}
       </div>
       {t.agreement_status && can("agreements.view") && <AgreementCard tenancyId={t.id} />}
       {t.can_manage && t.status === "draft" && <DraftManagement key={`${t.id}-draft`} tenancy={t} />}
````

Diff for `frontend/src/routes.tsx`:

````diff
diff --git a/frontend/src/routes.tsx b/frontend/src/routes.tsx
index af607c9..53238ce 100644
--- a/frontend/src/routes.tsx
+++ b/frontend/src/routes.tsx
@@ -13,6 +13,7 @@ import { InspectionDetail } from "@/pages/inspections/InspectionDetail";
 import { InspectionNew } from "@/pages/inspections/InspectionNew";
 import { InspectionsList } from "@/pages/inspections/InspectionsList";
 import { ReportEditor } from "@/pages/inspections/ReportEditor";
+import { ReportView } from "@/pages/inspections/ReportView";
 import { IssueDetail } from "@/pages/issues/IssueDetail";
 import { IssueNew } from "@/pages/issues/IssueNew";
 import { IssuesList } from "@/pages/issues/IssuesList";
@@ -122,6 +123,7 @@ function MainRoutes() {
         <Route path="/inspections/new" element={<InspectionNew />} />
         <Route path="/inspections/:inspectionId" element={<InspectionDetail />} />
         <Route path="/inspections/:inspectionId/report" element={<ReportEditor />} />
+        <Route path="/inspections/:inspectionId/reports/:version" element={<ReportView />} />
         <Route path="/complaints" element={<ComplaintsList />} />
         <Route path="/complaints/new" element={<ComplaintNew />} />
         <Route path="/complaints/:complaintId" element={<ComplaintDetail />} />
````

- [ ] **Step 4: Run the tests and the gate**

```bash
export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"
cd frontend && npm run lint && npm run typecheck && npm test
```

Expected: clean lint and type-check; every frontend test passes (465 in the verified build).

- [ ] **Step 5: Commit**

```bash
git add frontend/src/pages/Home.tsx frontend/src/pages/inspections/InspectionCards.tsx frontend/src/pages/inspections/ReportView.tsx frontend/src/pages/inspections/inspection-report.test.tsx frontend/src/pages/notifications/labels.ts frontend/src/pages/properties/PropertyDetail.tsx frontend/src/pages/tenancies/MyTenancy.tsx frontend/src/pages/tenancies/TenancyDetail.tsx frontend/src/routes.tsx frontend/src/test/fixtures.ts frontend/src/test/handlers.ts
git commit -m "feat(inspections): report page, acknowledgements, sharing, plan and inspection cards, email switch" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```

