# Rent tracking (Sub-project 6a) Part 03: Frontend

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Read `2026-12-21-rent-00-overview.md` first: its Global Constraints, decisions and shared contracts apply to every task here.

**Spec:** `docs/superpowers/specs/2026-12-21-rent-and-money-design.md` (binding; part 6a only).

### Task F-1: Rent card, rent page with setup and ledger, entry dialogs and receipts

The tenancy page (managing side and landlords) and My tenancy (tenants) get a **Rent** card: balance, arrears and next
due date from the server, "Rent not tracked" with **Set up rent tracking** when untracked, and on a failed load an error
with **Retry**, never "Rent not tracked" or "None". `/tenancies/:tenancyId/rent` shows the setup form (untracked), the
summary with **Record a payment**, **Add an adjustment** and **Change setup** (only while `can_change_setup`), and the
ledger a page at a time with **Load more**, each debit's state as the server worked it out, reversed entries struck through
with who and why, and receipt links. Forms take their starting values once when they open (the setup form is keyed and
each dialog is mounted only while open), never refill from a refetch, keep what was typed when a save fails, and the
payment and adjustment dialogs create their `request_key` once per opening, so a retry after a lost response is refused
as a duplicate instead of recorded twice. `/rent/receipts/:entryId` is a printable receipt marked "Cancelled" once its
payment is reversed. Query keys sit under `["tenancy", id]`, so ending a tenancy refreshes its rent.

**Files:**

- Create: `frontend/src/pages/rent/EntryDialogs.tsx`
- Create: `frontend/src/pages/rent/ReceiptPage.tsx`
- Create: `frontend/src/pages/rent/RentCards.tsx`
- Create: `frontend/src/pages/rent/RentPage.tsx`
- Create: `frontend/src/pages/rent/labels.ts`
- Create: `frontend/src/pages/rent/queries.ts`
- Create: `frontend/src/pages/rent/rent-entries.test.tsx`
- Create: `frontend/src/pages/rent/rent.test.tsx`
- Create: `frontend/src/pages/rent/requestKey.ts`
- Modify: `frontend/src/pages/tenancies/MyTenancy.tsx`
- Modify: `frontend/src/pages/tenancies/TenancyDetail.tsx`
- Modify: `frontend/src/routes.tsx`
- Modify: `frontend/src/test/fixtures.ts`
- Modify: `frontend/src/test/handlers.ts`

**Interfaces:**

- Consumes: the regenerated `components["schemas"]` (B-4); `@/api/client` `api`; `@/api/errors` `unwrap`, `errorText`,
  `fieldErrors`; `@/lib/useCursorList`; `@/lib/format` `formatMoney`, `formatRent`, `formatDate`, `formatDateTime`,
  `poundsToPence`, `penceToPounds`; `@/ui` components; `useAuth().can`, `role`; `roleGroup`.
- Produces: `src/pages/rent/queries.ts`: `rentKey(tenancyId) => ["tenancy", tenancyId, "rent"]`, `RENT_KEY = ["rent"]`,
  `useRentAccount(tenancyId)`, `useRentEntries(tenancyId)`, `useRentList(filter, propertyId)`, `useRentSummary()`,
  `useRefreshRent(tenancyId)`; types `RentAccount`, `RentEntry`, `RentRow`, `RentFilter`.
- Produces: `TenancyRentCard({ tenancyId })` and `HomeRentCard()` (used by F-2) in `RentCards.tsx`; `RentPage`, `ReceiptPage`;
  `PaymentDialog`, `AdjustmentDialog`, `ReverseDialog`; `newRequestKey(): string`; labels in `labels.ts`.
- Produces: test fixtures `rentAccountFixture`, `rentEntryFixture`, `rentRowFixture`, `receiptFixture`; default MSW handlers
  for the four rent GET routes; `rent.view` and `rent.manage` in the fixture permissions.

- [ ] **Step 1: Write the tests**

New file `frontend/src/pages/rent/rent-entries.test.tsx`:

````tsx
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { meFixture, receiptFixture, rentAccountFixture, rentEntryFixture, type Role } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";
import { newRequestKey } from "./requestKey";

function signIn(role: Role) {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))));
}

const RENT = "*/api/v1/tenancies/t-1/rent";

test("request keys are version 4 UUIDs and differ each time", () => {
  const a = newRequestKey();
  expect(a).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
  expect(newRequestKey()).not.toBe(a);
});

test("a payment is checked, a failed save keeps the input and its retry reuses the request key", async () => {
  signIn("agency_staff");
  const sent: Record<string, unknown>[] = [];
  server.use(
    http.get(RENT, () => HttpResponse.json(rentAccountFixture())),
    http.post(`${RENT}/payments`, async ({ request }) => {
      sent.push((await request.json()) as Record<string, unknown>);
      return sent.length === 1
        ? HttpResponse.json({ type: "about:blank", title: "Error", status: 503, detail: "Try again shortly" }, { status: 503 })
        : HttpResponse.json(rentEntryFixture(), { status: 201 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-1/rent" });
  await userEvent.click(await screen.findByRole("button", { name: "Record a payment" }));
  const dialog = screen.getByRole("dialog", { name: "Record a payment" });
  expect(within(dialog).getByLabelText("Date received")).toHaveValue("2027-03-10");
  expect(within(dialog).getByLabelText("Date received")).toHaveAttribute("max", "2027-03-10");
  await userEvent.click(within(dialog).getByRole("button", { name: "Record payment" }));
  expect(within(dialog).getByText(/Enter an amount between/)).toBeInTheDocument();
  expect(within(dialog).getByText("Choose how it was paid", { selector: "p" })).toBeInTheDocument();
  expect(sent).toHaveLength(0);

  await userEvent.type(within(dialog).getByLabelText("Amount (£)"), "925");
  await userEvent.selectOptions(within(dialog).getByLabelText("How it was paid"), "bank_transfer");
  await userEvent.type(within(dialog).getByLabelText("Reference (optional)"), " BACS 0042 ");
  await userEvent.click(within(dialog).getByRole("button", { name: "Record payment" }));
  expect(await within(dialog).findByText("Try again shortly")).toBeInTheDocument();
  expect(within(dialog).getByLabelText("Amount (£)")).toHaveValue("925");
  await userEvent.click(within(dialog).getByRole("button", { name: "Record payment" }));
  expect(await screen.findByText("Payment of £925 recorded, receipt RCT-00012")).toBeInTheDocument();
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(sent[0]).toMatchObject({ amount_pence: 92500, received_on: "2027-03-10", method: "bank_transfer", reference: "BACS 0042" });
  expect(sent[1].request_key).toBe(sent[0].request_key);

  // Opening the dialog again starts empty with a new key.
  await userEvent.click(screen.getByRole("button", { name: "Record a payment" }));
  expect(within(screen.getByRole("dialog")).getByLabelText("Amount (£)")).toHaveValue("");
});

test("an adjustment needs a type and a reason", async () => {
  signIn("owner_landlord");
  const sent: Record<string, unknown>[] = [];
  server.use(
    http.get(RENT, () => HttpResponse.json(rentAccountFixture())),
    http.post(`${RENT}/adjustments`, async ({ request }) => {
      sent.push((await request.json()) as Record<string, unknown>);
      return HttpResponse.json(rentEntryFixture({ kind: "credit", amount_pence: 5000, method: null, receipt_number: null, note: "Boiler" }), { status: 201 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-1/rent" });
  await userEvent.click(await screen.findByRole("button", { name: "Add an adjustment" }));
  const dialog = screen.getByRole("dialog", { name: "Add an adjustment" });
  await userEvent.click(within(dialog).getByRole("button", { name: "Add adjustment" }));
  expect(within(dialog).getByText("Choose a credit or an extra charge", { selector: "p" })).toBeInTheDocument();
  expect(within(dialog).getByText("Give a reason for the adjustment")).toBeInTheDocument();
  await userEvent.selectOptions(within(dialog).getByLabelText("Type"), "credit");
  await userEvent.type(within(dialog).getByLabelText("Amount (£)"), "50");
  await userEvent.type(within(dialog).getByLabelText("Reason"), "Boiler");
  await userEvent.click(within(dialog).getByRole("button", { name: "Add adjustment" }));
  expect(await screen.findByText("Credit of £50 added")).toBeInTheDocument();
  expect(sent[0]).toMatchObject({ kind: "credit", amount_pence: 5000, note: "Boiler", effective_on: "2027-03-10" });
});

test("a reversal asks for a reason and a duplicate shows the server's message", async () => {
  signIn("agency_staff");
  server.use(
    http.get(RENT, () => HttpResponse.json(rentAccountFixture())),
    http.get(`${RENT}/entries`, () => HttpResponse.json({ items: [rentEntryFixture()], next_cursor: null })),
    http.post("*/api/v1/rent/entries/e-1/reverse", () =>
      HttpResponse.json({ type: "conflict", title: "Conflict", status: 409, detail: "This entry is already reversed" }, { status: 409 }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-1/rent" });
  const ledger = await screen.findByRole("region", { name: "Ledger" });
  await userEvent.click(await within(ledger).findByRole("button", { name: "Reverse" }));
  const dialog = screen.getByRole("dialog", { name: "Reverse this payment?" });
  expect(within(dialog).getByText(/Its receipt is marked cancelled/)).toBeInTheDocument();
  await userEvent.click(within(dialog).getByRole("button", { name: "Reverse" }));
  expect(within(dialog).getByText("Give a reason")).toBeInTheDocument();
  await userEvent.type(within(dialog).getByLabelText("Reason"), "Bounced");
  await userEvent.click(within(dialog).getByRole("button", { name: "Reverse" }));
  expect(await within(dialog).findByText("This entry is already reversed")).toBeInTheDocument();
  expect(within(dialog).getByLabelText("Reason")).toHaveValue("Bounced");
});

test("a receipt prints its details and shows when it was cancelled", async () => {
  signIn("tenant");
  server.use(
    http.get("*/api/v1/rent/receipts/e-1", () =>
      HttpResponse.json(receiptFixture({ cancelled: true, cancelled_at: "2027-03-05T09:00:00Z" })),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/rent/receipts/e-1" });
  expect(await screen.findByRole("heading", { level: 1, name: "Receipt RCT-00012" })).toBeInTheDocument();
  expect(screen.getByText(/^Cancelled/)).toBeInTheDocument();
  const card = screen.getByRole("region", { name: "Payment received" });
  expect(within(card).getByText("£925")).toBeInTheDocument();
  expect(within(card).getByText("Bank transfer")).toBeInTheDocument();
  expect(within(card).getByText(/^Agent, /)).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Back" })).toHaveAttribute("href", "/tenancies/t-1/rent");
});

test("a missing receipt says not found", async () => {
  signIn("tenant");
  server.use(
    http.get("*/api/v1/rent/receipts/e-9", () =>
      HttpResponse.json({ type: "not-found", title: "Not found", status: 404, detail: "receipt not found" }, { status: 404 }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/rent/receipts/e-9" });
  expect(await screen.findByText("Receipt not found")).toBeInTheDocument();
});
````

New file `frontend/src/pages/rent/rent.test.tsx`:

````tsx
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { meFixture, rentAccountFixture, rentEntryFixture, tenancyFixture, TENANCY_LIST, type Role } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

function signIn(role: Role) {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))));
}

const RENT = "*/api/v1/tenancies/t-riverside/rent";
const UNTRACKED = rentAccountFixture({
  tenancy_id: "t-riverside", tracked: false, first_due_on: null, balance_pence: null, arrears_pence: null,
  next_due_on: null, next_due_pence: null, can_set_up: true, can_record: false,
});

test("the tenancy card says rent is not tracked and links to the setup", async () => {
  signIn("agency_staff");
  server.use(
    http.get("*/api/v1/tenancies/t-riverside", () => HttpResponse.json(tenancyFixture())),
    http.get(RENT, () => HttpResponse.json(UNTRACKED)),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  const card = await screen.findByRole("region", { name: "Rent" });
  expect(await within(card).findByText("Rent not tracked")).toBeInTheDocument();
  expect(within(card).getByRole("link", { name: "Set up rent tracking" })).toHaveAttribute("href", "/tenancies/t-riverside/rent");
});

test("a failed rent load says so on the card and never reads as not tracked", async () => {
  signIn("agency_staff");
  let calls = 0;
  server.use(
    http.get("*/api/v1/tenancies/t-riverside", () => HttpResponse.json(tenancyFixture())),
    http.get(RENT, () => {
      calls += 1;
      return calls === 1
        ? HttpResponse.json({ type: "about:blank", title: "Error", status: 500, detail: "Server error" }, { status: 500 })
        : HttpResponse.json(rentAccountFixture({ tenancy_id: "t-riverside" }));
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  const card = await screen.findByRole("region", { name: "Rent" });
  await userEvent.click(await within(card).findByRole("button", { name: "Retry" }));
  expect(within(card).queryByText("Rent not tracked")).not.toBeInTheDocument();
  expect(await within(card).findAllByText("£925")).toHaveLength(2); // balance and arrears
  expect(within(card).getByText("£1,850 on 01 Apr 2027")).toBeInTheDocument();
});

test("setup checks the form, keeps what was typed on a refusal and then starts tracking", async () => {
  signIn("agency_staff");
  const sent: unknown[] = [];
  server.use(
    http.get(RENT, () => HttpResponse.json(UNTRACKED)),
    http.put(RENT, async ({ request }) => {
      const body = await request.json();
      sent.push(body);
      if (sent.length === 1) {
        return HttpResponse.json(
          { type: "validation-error", title: "Invalid request", status: 422, errors: [{ loc: ["body", "first_due_on"], msg: "The first due date cannot be before the tenancy started" }] },
          { status: 422 },
        );
      }
      return HttpResponse.json(rentAccountFixture({ tenancy_id: "t-riverside", opening: { kind: "owed", amount_pence: 25000 } }));
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside/rent" });
  await screen.findByRole("region", { name: "Set up rent tracking" });
  await userEvent.click(screen.getByRole("button", { name: "Start tracking" }));
  expect(screen.getByText("Choose the first due date")).toBeInTheDocument();
  expect(sent).toHaveLength(0);

  await userEvent.type(screen.getByLabelText("First due date"), "2026-11-01");
  await userEvent.selectOptions(screen.getByLabelText("Before tracking starts"), "owed");
  await userEvent.click(screen.getByRole("button", { name: "Start tracking" }));
  expect(screen.getByText(/Enter an amount between/)).toBeInTheDocument();
  await userEvent.type(screen.getByLabelText("Amount (£)"), "250");
  await userEvent.click(screen.getByRole("button", { name: "Start tracking" }));
  expect(await screen.findByText("The first due date cannot be before the tenancy started")).toBeInTheDocument();
  expect(screen.getByLabelText("Amount (£)")).toHaveValue("250");
  expect(sent[0]).toEqual({ first_due_on: "2026-11-01", opening: "owed", opening_pence: 25000 });

  await userEvent.clear(screen.getByLabelText("First due date"));
  await userEvent.type(screen.getByLabelText("First due date"), "2026-12-01");
  server.use(http.get(RENT, () => HttpResponse.json(rentAccountFixture({ tenancy_id: "t-riverside" }))));
  await userEvent.click(screen.getByRole("button", { name: "Start tracking" }));
  expect(await screen.findByRole("region", { name: "Summary" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Record a payment" })).toBeInTheDocument();
});

test("the ledger shows states from the server and loads every page", async () => {
  signIn("agency_staff");
  const cursors: (string | null)[] = [];
  server.use(
    http.get(RENT, () => HttpResponse.json(rentAccountFixture({ tenancy_id: "t-riverside" }))),
    http.get(`${RENT}/entries`, ({ request }) => {
      const cursor = new URL(request.url).searchParams.get("cursor");
      cursors.push(cursor);
      return cursor
        ? HttpResponse.json({
            items: [rentEntryFixture({ id: "e-3", kind: "charge", amount_pence: 185000, effective_on: "2027-02-01", method: null, reference: "", receipt_number: null, recorded_by: "System", status: "overdue", outstanding_pence: 92500, can_reverse: true })],
            next_cursor: null,
          })
        : HttpResponse.json({
            items: [
              rentEntryFixture({ id: "e-2", kind: "charge", amount_pence: 185000, effective_on: "2027-04-01", method: null, reference: "", receipt_number: null, recorded_by: "System", status: "due", outstanding_pence: 185000 }),
              rentEntryFixture({ reversed: true, reversed_by: "Sam Staff", reversal_reason: "Bounced", reversed_at: "2027-03-05T09:00:00Z", can_reverse: false }),
            ],
            next_cursor: "c-2",
          });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside/rent" });
  const ledger = await screen.findByRole("region", { name: "Ledger" });
  expect(await within(ledger).findByText("01 Apr 2027 · Rent due · +£1,850")).toBeInTheDocument();
  expect(within(ledger).getByText("Due: £1,850 left")).toBeInTheDocument();
  expect(within(ledger).getByText(/Reversed .* by Sam Staff: Bounced/)).toBeInTheDocument();
  expect(within(ledger).getByRole("link", { name: "Receipt RCT-00012" })).toHaveAttribute("href", "/rent/receipts/e-1");
  await userEvent.click(within(ledger).getByRole("button", { name: "Load more" }));
  expect(await within(ledger).findByText("Overdue: £925 left")).toBeInTheDocument();
  expect(cursors).toEqual([null, "c-2"]);
  expect(within(ledger).queryByRole("button", { name: "Load more" })).not.toBeInTheDocument();
});

test("a tenant sees the rent card on My tenancy and a read-only ledger", async () => {
  signIn("tenant");
  server.use(
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: TENANCY_LIST, next_cursor: null })),
    http.get("*/api/v1/tenancies/t-riverside", () => HttpResponse.json(tenancyFixture({ can_manage: false }))),
    http.get(RENT, () => HttpResponse.json(rentAccountFixture({ tenancy_id: "t-riverside", can_record: false }))),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancy" });
  const card = await screen.findByRole("region", { name: "Rent" });
  await userEvent.click(await within(card).findByRole("link", { name: "Open the rent ledger" }));
  expect(await screen.findByRole("region", { name: "Summary" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Record a payment" })).not.toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Back" })).toHaveAttribute("href", "/tenancy");
});
````

Diff for `frontend/src/test/fixtures.ts`:

````diff
diff --git a/frontend/src/test/fixtures.ts b/frontend/src/test/fixtures.ts
index 6a132b2..00a571e 100644
--- a/frontend/src/test/fixtures.ts
+++ b/frontend/src/test/fixtures.ts
@@ -11,6 +11,7 @@ const AGENCY_PERMS = [
   "viewings.manage", "viewings.view", "messages.manage", "messages.use",
   "issues.view", "issues.update", "issues.manage", "complaints.view", "complaints.manage",
   "inspections.view", "inspections.manage",
+  "rent.view", "rent.manage",
 ];
 
 const ADMIN_PERMS = [...AGENCY_PERMS, "audit.view", "personal_data.erase", "staff.invite", "staff.remove"].sort();
@@ -28,11 +29,13 @@ const PERMS: Record<Role, string[]> = {
     "properties.set_approval", "properties.view", "tenancies.view", "viewings.view", "messages.use",
     "issues.view", "issues.update", "complaints.view",
     "inspections.view", "inspections.request", "inspections.respond",
+    "rent.view",
   ],
   tenant: [
     "agreements.sign", "agreements.view", "profile.view", "tenancies.view", "messages.use",
     "issues.view", "issues.report", "complaints.view", "complaints.raise",
     "inspections.view", "inspections.respond",
+    "rent.view",
   ],
   applicant: ["agreements.sign", "agreements.view", "applications.apply", "applications.view", "profile.view", "viewings.request", "viewings.view", "messages.use"],
 };
@@ -978,3 +981,88 @@ export function reportFixture(overrides: Partial<Schemas["app__inspections__sche
     ...overrides,
   };
 }
+
+// ---- Rent (6a) ----
+
+export function rentAccountFixture(overrides: Partial<Schemas["RentAccountOut"]> = {}): Schemas["RentAccountOut"] {
+  return {
+    tenancy_id: "t-1",
+    tenancy_status: "active",
+    tracked: true,
+    purged: false,
+    rent_pence: 185000,
+    rent_frequency: "monthly",
+    first_due_on: "2027-01-01",
+    opening: null,
+    balance_pence: 92500,
+    arrears_pence: 92500,
+    next_due_on: "2027-04-01",
+    next_due_pence: 185000,
+    today: "2027-03-10",
+    can_set_up: false,
+    can_change_setup: false,
+    can_record: true,
+    ...overrides,
+  };
+}
+
+export function rentEntryFixture(overrides: Partial<Schemas["RentEntryOut"]> = {}): Schemas["RentEntryOut"] {
+  return {
+    id: "e-1",
+    tenancy_id: "t-1",
+    kind: "payment",
+    amount_pence: 92500,
+    effective_on: "2027-03-02",
+    method: "bank_transfer",
+    reference: "BACS 0042",
+    note: "",
+    receipt_number: "RCT-00012",
+    recorded_by: "Sam Staff",
+    recorded_at: "2027-03-02T10:00:00Z",
+    reversed: false,
+    reversed_at: null,
+    reversed_by: null,
+    reversal_reason: "",
+    status: null,
+    outstanding_pence: null,
+    can_reverse: true,
+    ...overrides,
+  };
+}
+
+export function rentRowFixture(overrides: Partial<Schemas["RentRowOut"]> = {}): Schemas["RentRowOut"] {
+  return {
+    id: "t-1",
+    property_id: "p-1",
+    address: "12 Elm Street, London E1 6AN",
+    lead_tenant_name: "Tom Tenant",
+    tenancy_status: "active",
+    tracked: true,
+    rent_pence: 185000,
+    rent_frequency: "monthly",
+    next_due_on: "2027-04-01",
+    balance_pence: 92500,
+    arrears_pence: 92500,
+    ...overrides,
+  };
+}
+
+export function receiptFixture(overrides: Partial<Schemas["ReceiptOut"]> = {}): Schemas["ReceiptOut"] {
+  return {
+    id: "e-1",
+    tenancy_id: "t-1",
+    number: "RCT-00012",
+    received_on: "2027-03-02",
+    amount_pence: 92500,
+    method: "bank_transfer",
+    reference: "BACS 0042",
+    property_address: "12 Elm Street, London E1 6AN",
+    tenant_names: ["Tom Tenant"],
+    workspace_name: "Prime Lettings",
+    recorded_by: "Agent",
+    recorded_at: "2027-03-02T10:00:00Z",
+    cancelled: false,
+    cancelled_at: null,
+    ...overrides,
+  };
+}
````

Diff for `frontend/src/test/handlers.ts`:

````diff
diff --git a/frontend/src/test/handlers.ts b/frontend/src/test/handlers.ts
index 49a104c..dfb1654 100644
--- a/frontend/src/test/handlers.ts
+++ b/frontend/src/test/handlers.ts
@@ -61,6 +61,19 @@ export const handlers = [
   http.get("*/api/v1/inspections/:inspectionId/reports", () => HttpResponse.json([])),
   http.get("*/api/v1/inspections/:inspectionId/follow-ups", () => HttpResponse.json([])),
   http.get("*/api/v1/inspection-follow-ups", () => HttpResponse.json({ items: [], next_cursor: null })),
+  // Rent (6a): Home, the tenancy and My tenancy cards, the rent page and the /rent list.
+  http.get("*/api/v1/tenancies/:tenancyId/rent", ({ params }) =>
+    HttpResponse.json({
+      tenancy_id: params.tenancyId, tenancy_status: "active", tracked: false, purged: false, rent_pence: 185000,
+      rent_frequency: "monthly", first_due_on: null, opening: null, balance_pence: null, arrears_pence: null,
+      next_due_on: null, next_due_pence: null, today: "2027-03-10", can_set_up: false, can_change_setup: false, can_record: false,
+    }),
+  ),
+  http.get("*/api/v1/tenancies/:tenancyId/rent/entries", () => HttpResponse.json({ items: [], next_cursor: null })),
+  http.get("*/api/v1/rent", () => HttpResponse.json({ items: [], next_cursor: null })),
+  http.get("*/api/v1/rent/summary", () =>
+    HttpResponse.json({ month_start: "2027-03-01", expected_pence: 0, received_pence: 0, outstanding_pence: 0, tracked: 0, untracked: 0 }),
+  ),
   // S-F3: landlords' property pages ask who can access the property; 404 means the card stays hidden.
   http.get("*/api/v1/properties/:propertyId/access", () =>
     HttpResponse.json({ type: "not-found", title: "Not found", status: 404 }, { status: 404 }),
````

- [ ] **Step 2: Run them and see them fail**

````bash
cd frontend
export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"
npx vitest run src/pages/rent
````

Expected: `Test Files  2 failed`: `rent-entries.test.tsx` cannot import `./requestKey`, and the 5 tests of `rent.test.tsx` time out waiting for the **Rent** card and the rent routes.

- [ ] **Step 3: Implement**

New file `frontend/src/pages/rent/EntryDialogs.tsx`:

````tsx
import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "@/api/client";
import { fieldErrors, unwrap } from "@/api/errors";
import { formatMoney, poundsToPence } from "@/lib/format";
import { Button, DateField, Dialog, FormError, SelectField, TextArea, TextField, useToast } from "@/ui";
import { AMOUNT_MESSAGE, KIND_LABELS, MAX_AMOUNT_PENCE, MAX_NOTE, MAX_REFERENCE, METHOD_OPTIONS } from "./labels";
import { useRefreshRent, type RentEntry } from "./queries";
import { newRequestKey } from "./requestKey";

type Problems = Record<string, string | undefined>;

function amountProblem(text: string): string | undefined {
  const pence = poundsToPence(text);
  return pence === null || pence < 1 || pence > MAX_AMOUNT_PENCE ? AMOUNT_MESSAGE : undefined;
}

function Actions({ saving, submitLabel, onClose }: { saving: boolean; submitLabel: string; onClose: () => void }) {
  return (
    <div className="flex justify-end gap-2">
      <Button type="button" variant="secondary" onClick={onClose}>
        Cancel
      </Button>
      <Button type="submit" loading={saving}>
        {submitLabel}
      </Button>
    </div>
  );
}

/** Mounted only while open: its fields and its request key start fresh on each opening and are
 * never refilled from refetched data. A failed save keeps what was typed and the same key, so a
 * retry of a payment that did reach the server is refused instead of recorded twice. */
export function PaymentDialog({ tenancyId, today, onClose }: { tenancyId: string; today: string; onClose: () => void }) {
  const [requestKey] = useState(newRequestKey);
  const [amount, setAmount] = useState("");
  const [receivedOn, setReceivedOn] = useState(today);
  const [method, setMethod] = useState("");
  const [reference, setReference] = useState("");
  const [problems, setProblems] = useState<Problems>({});
  const refresh = useRefreshRent(tenancyId);
  const toast = useToast();
  const save = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/tenancies/{tenancy_id}/rent/payments", {
          params: { path: { tenancy_id: tenancyId } },
          body: {
            request_key: requestKey,
            amount_pence: poundsToPence(amount),
            received_on: receivedOn,
            method,
            reference: reference.trim(),
          },
        }),
      ),
    onSuccess: async (entry) => {
      await refresh();
      toast.show(`Payment of ${formatMoney(entry.amount_pence)} recorded${entry.receipt_number ? `, receipt ${entry.receipt_number}` : ""}`);
      onClose();
    },
  });
  const server = fieldErrors(save.error);
  const shown = (field: string) => problems[field] ?? server[field];
  return (
    <Dialog open title="Record a payment" onClose={onClose}>
      <form
        noValidate
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          const next: Problems = {
            amount_pence: amountProblem(amount),
            received_on: !receivedOn ? "Enter the date the payment was received" : receivedOn > today ? "A payment cannot be dated in the future" : undefined,
            method: method ? undefined : "Choose how it was paid",
            reference: reference.trim().length > MAX_REFERENCE ? "Enter up to 100 characters" : undefined,
          };
          setProblems(next);
          if (Object.values(next).every((v) => v === undefined)) save.mutate();
        }}
      >
        <TextField label="Amount (£)" name="amount_pence" value={amount} onChange={setAmount} inputMode="decimal" required error={shown("amount_pence")} />
        <DateField label="Date received" name="received_on" value={receivedOn} onChange={setReceivedOn} max={today} required error={shown("received_on")} />
        <SelectField label="How it was paid" name="method" value={method} onChange={setMethod} options={METHOD_OPTIONS} required error={shown("method")} />
        <TextField label="Reference (optional)" name="reference" value={reference} onChange={setReference} maxLength={MAX_REFERENCE} hint="For example the bank reference" error={shown("reference")} />
        <FormError error={Object.keys(server).length ? null : save.error} fallback="Could not record the payment" />
        <Actions saving={save.isPending} submitLabel="Record payment" onClose={onClose} />
      </form>
    </Dialog>
  );
}

export function AdjustmentDialog({ tenancyId, today, onClose }: { tenancyId: string; today: string; onClose: () => void }) {
  const [requestKey] = useState(newRequestKey);
  const [kind, setKind] = useState("");
  const [amount, setAmount] = useState("");
  const [effectiveOn, setEffectiveOn] = useState(today);
  const [note, setNote] = useState("");
  const [problems, setProblems] = useState<Problems>({});
  const refresh = useRefreshRent(tenancyId);
  const toast = useToast();
  const save = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/tenancies/{tenancy_id}/rent/adjustments", {
          params: { path: { tenancy_id: tenancyId } },
          body: { request_key: requestKey, kind, amount_pence: poundsToPence(amount), effective_on: effectiveOn, note: note.trim() },
        }),
      ),
    onSuccess: async (entry) => {
      await refresh();
      toast.show(`${KIND_LABELS[entry.kind]} of ${formatMoney(entry.amount_pence)} added`);
      onClose();
    },
  });
  const server = fieldErrors(save.error);
  const shown = (field: string) => problems[field] ?? server[field];
  return (
    <Dialog open title="Add an adjustment" onClose={onClose}>
      <form
        noValidate
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          const length = note.trim().length;
          const next: Problems = {
            kind: kind ? undefined : "Choose a credit or an extra charge",
            amount_pence: amountProblem(amount),
            effective_on: effectiveOn ? undefined : "Choose a date",
            note: length === 0 ? "Give a reason for the adjustment" : length > MAX_NOTE ? "Enter up to 500 characters" : undefined,
          };
          setProblems(next);
          if (Object.values(next).every((v) => v === undefined)) save.mutate();
        }}
      >
        <SelectField
          label="Type"
          name="kind"
          value={kind}
          onChange={setKind}
          required
          options={[
            { value: "", label: "Choose a credit or an extra charge" },
            { value: "credit", label: "Credit (reduces what is owed)" },
            { value: "debit", label: "Extra charge (adds to what is owed)" },
          ]}
          error={shown("kind")}
        />
        <TextField label="Amount (£)" name="amount_pence" value={amount} onChange={setAmount} inputMode="decimal" required error={shown("amount_pence")} />
        <DateField label="Date" name="effective_on" value={effectiveOn} onChange={setEffectiveOn} required error={shown("effective_on")} />
        <TextArea label="Reason" name="note" value={note} onChange={setNote} maxLength={MAX_NOTE} rows={3} required error={shown("note")} />
        <FormError error={Object.keys(server).length ? null : save.error} fallback="Could not add the adjustment" />
        <Actions saving={save.isPending} submitLabel="Add adjustment" onClose={onClose} />
      </form>
    </Dialog>
  );
}

export function ReverseDialog({ entry, onClose }: { entry: RentEntry; onClose: () => void }) {
  const [reason, setReason] = useState("");
  const [problem, setProblem] = useState<string | undefined>();
  const refresh = useRefreshRent(entry.tenancy_id);
  const toast = useToast();
  const save = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/rent/entries/{entry_id}/reverse", {
          params: { path: { entry_id: entry.id } },
          body: { reason: reason.trim() },
        }),
      ),
    onSuccess: async () => {
      await refresh();
      toast.show(`${KIND_LABELS[entry.kind]} reversed`);
      onClose();
    },
  });
  const server = fieldErrors(save.error).reason;
  return (
    <Dialog open title={`Reverse this ${KIND_LABELS[entry.kind].toLowerCase()}?`} onClose={onClose}>
      <form
        noValidate
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          const length = reason.trim().length;
          const next = length === 0 ? "Give a reason" : length > MAX_NOTE ? "Enter up to 500 characters" : undefined;
          setProblem(next);
          if (!next) save.mutate();
        }}
      >
        <p className="text-sm text-body">
          {formatMoney(entry.amount_pence)} stays in the ledger, marked reversed, and no longer counts.
          {entry.kind === "payment" && " Its receipt is marked cancelled."}
        </p>
        <TextArea label="Reason" name="reason" value={reason} onChange={setReason} maxLength={MAX_NOTE} rows={3} required error={problem ?? server} />
        <FormError error={server ? null : save.error} fallback="Could not reverse the entry" />
        <Actions saving={save.isPending} submitLabel="Reverse" onClose={onClose} />
      </form>
    </Dialog>
  );
}
````

New file `frontend/src/pages/rent/ReceiptPage.tsx`:

````tsx
import { useQuery } from "@tanstack/react-query";
import { useParams } from "react-router-dom";
import { api } from "@/api/client";
import { unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { formatDate, formatDateTime, formatMoney } from "@/lib/format";
import { Badge, Button, Card, KeyValue, LoadError, PageHeader, Spinner } from "@/ui";
import { Forbidden } from "../Forbidden";
import { METHOD_LABELS } from "./labels";

/** A printable receipt. A reversed payment keeps its receipt, marked cancelled. */
export function ReceiptPage() {
  const { entryId = "" } = useParams();
  const { can } = useAuth();
  const query = useQuery({
    queryKey: ["rent-receipt", entryId],
    enabled: can("rent.view"),
    queryFn: async () => unwrap(await api.GET("/api/v1/rent/receipts/{entry_id}", { params: { path: { entry_id: entryId } } })),
  });
  if (!can("rent.view")) return <Forbidden />;
  if (query.isPending) return <Spinner />;
  if (query.isError) return <LoadError error={query.error} thing="receipt" onRetry={() => void query.refetch()} />;
  const r = query.data;
  return (
    <div className="space-y-4">
      <PageHeader
        back={`/tenancies/${r.tenancy_id}/rent`}
        title={`Receipt ${r.number}`}
        subtitle={r.workspace_name}
        actions={
          <Button variant="secondary" onClick={() => window.print()}>
            Print
          </Button>
        }
      />
      {r.cancelled && (
        <p role="note">
          <Badge tone="red">Cancelled{r.cancelled_at ? ` ${formatDateTime(r.cancelled_at)}` : ""}</Badge>
        </p>
      )}
      <Card title="Payment received">
        <KeyValue
          rows={[
            { label: "Amount", value: formatMoney(r.amount_pence) },
            { label: "Date received", value: formatDate(r.received_on) },
            { label: "How it was paid", value: METHOD_LABELS[r.method] },
            ...(r.reference ? [{ label: "Reference", value: r.reference }] : []),
            { label: "Property", value: r.property_address },
            { label: "Tenants", value: r.tenant_names.join(", ") || "-" },
            { label: "Recorded by", value: `${r.recorded_by}, ${formatDateTime(r.recorded_at)}` },
          ]}
        />
      </Card>
      <p className="text-xs text-body">This receipt records a payment. The app does not take or hold money.</p>
    </div>
  );
}
````

New file `frontend/src/pages/rent/RentCards.tsx`:

````tsx
import { Link } from "react-router-dom";
import { errorText } from "@/api/errors";
import { formatDate, formatMoney } from "@/lib/format";
import { Badge, Button, Card, KeyValue, Spinner } from "@/ui";
import { useRentAccount, useRentSummary, type RentAccount } from "./queries";

const LINK = "text-sm font-semibold text-primary";

function figures(a: RentAccount) {
  const balance = a.balance_pence ?? 0;
  return [
    {
      label: "Balance",
      value: balance < 0 ? `${formatMoney(-balance)} paid ahead` : formatMoney(balance),
    },
    {
      label: "Arrears",
      value: (a.arrears_pence ?? 0) > 0 ? <Badge tone="red">{formatMoney(a.arrears_pence ?? 0)}</Badge> : "None",
    },
    {
      label: "Next due",
      value: a.next_due_on ? `${formatMoney(a.next_due_pence ?? 0)} on ${formatDate(a.next_due_on)}` : "Nothing scheduled",
    },
  ];
}

/** The rent card on a tenancy page and on My tenancy. A failed load says so; it never reads as
 * "Rent not tracked" or as zero arrears. */
export function TenancyRentCard({ tenancyId }: { tenancyId: string }) {
  const query = useRentAccount(tenancyId);
  const ledger = `/tenancies/${tenancyId}/rent`;
  return (
    <Card title="Rent">
      {query.isPending ? (
        <Spinner />
      ) : query.isError ? (
        <div className="space-y-2">
          <p className="text-sm text-body">{errorText(query.error, "Couldn't load the rent record.")}</p>
          <Button variant="secondary" onClick={() => void query.refetch()}>
            Retry
          </Button>
        </div>
      ) : !query.data.tracked ? (
        <div className="space-y-2">
          <p className="text-sm text-body">Rent not tracked</p>
          {query.data.can_set_up && (
            <Link className={LINK} to={ledger}>
              Set up rent tracking
            </Link>
          )}
        </div>
      ) : (
        <div className="space-y-2">
          <KeyValue rows={figures(query.data)} />
          <Link className={LINK} to={ledger}>
            Open the rent ledger
          </Link>
        </div>
      )}
    </Card>
  );
}

/** Home for the managing side: this month's figures over every tracked tenancy (server totals,
 * never added up from one page), and how many active tenancies are not tracked. */
export function HomeRentCard() {
  const query = useRentSummary();
  return (
    <Card title="Rent this month">
      {query.isPending ? (
        <Spinner />
      ) : query.isError ? (
        <div className="space-y-2">
          <p className="text-sm text-body">{errorText(query.error, "Couldn't load the rent figures.")}</p>
          <Button variant="secondary" onClick={() => void query.refetch()}>
            Retry
          </Button>
        </div>
      ) : (
        <div className="space-y-2">
          <KeyValue
            rows={[
              { label: "Expected", value: formatMoney(query.data.expected_pence) },
              { label: "Received", value: formatMoney(query.data.received_pence) },
              { label: "In arrears", value: formatMoney(query.data.outstanding_pence) },
            ]}
          />
          <p className="text-xs text-body">
            Across {query.data.tracked} tracked {query.data.tracked === 1 ? "tenancy" : "tenancies"}.
            {query.data.untracked > 0 &&
              ` ${query.data.untracked} active ${query.data.untracked === 1 ? "tenancy is" : "tenancies are"} not tracked.`}
          </p>
          <div className="flex flex-wrap gap-4">
            <Link className={LINK} to="/rent?filter=arrears">
              See arrears
            </Link>
            {query.data.untracked > 0 && (
              <Link className={LINK} to="/rent?filter=untracked">
                Set up tracking
              </Link>
            )}
          </div>
        </div>
      )}
    </Card>
  );
}
````

New file `frontend/src/pages/rent/RentPage.tsx`:

````tsx
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api } from "@/api/client";
import { fieldErrors, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { roleGroup } from "@/layout/nav";
import { formatDate, formatDateTime, formatMoney, formatRent, penceToPounds, poundsToPence } from "@/lib/format";
import { Badge, Button, Card, DateField, EmptyState, FormError, KeyValue, LoadError, PageHeader, SelectField, Spinner, TextField, useToast } from "@/ui";
import { Forbidden } from "../Forbidden";
import { AdjustmentDialog, PaymentDialog, ReverseDialog } from "./EntryDialogs";
import { AMOUNT_MESSAGE, KIND_LABELS, MAX_AMOUNT_PENCE, METHOD_LABELS, STATUS, isCredit } from "./labels";
import { RENT_KEY, rentKey, useRentAccount, useRentEntries, type RentAccount, type RentEntry } from "./queries";

export function RentPage() {
  const { tenancyId = "" } = useParams();
  const { can } = useAuth();
  if (!can("rent.view")) return <Forbidden />;
  return <RentPageBody tenancyId={tenancyId} />;
}

function RentPageBody({ tenancyId }: { tenancyId: string }) {
  const { role } = useAuth();
  const query = useRentAccount(tenancyId);
  const [changing, setChanging] = useState(false);
  const [dialog, setDialog] = useState<"payment" | "adjustment" | null>(null);
  const back = roleGroup(role) === "tenant" ? "/tenancy" : `/tenancies/${tenancyId}`;
  if (query.isPending) return <Spinner />;
  if (query.isError) return <LoadError error={query.error} thing="rent record" onRetry={() => void query.refetch()} />;
  const a = query.data;
  return (
    <div className="space-y-4">
      <PageHeader back={back} title="Rent" subtitle={formatRent(a.rent_pence, a.rent_frequency)} />
      {a.purged && (
        <p role="note" className="rounded-card border border-line bg-surface p-3 text-sm text-body">
          This rent record was removed under the retention policy: amounts and dates are kept, references and notes are not.
        </p>
      )}
      {!a.tracked ? (
        a.can_set_up ? (
          <SetupForm key="new" account={a} />
        ) : (
          <EmptyState title="Rent not tracked" text="Rent for this tenancy is not recorded in the app." />
        )
      ) : changing ? (
        <SetupForm key="change" account={a} onDone={() => setChanging(false)} />
      ) : (
        <Card title="Summary">
          <KeyValue
            rows={[
              { label: "Balance", value: (a.balance_pence ?? 0) < 0 ? `${formatMoney(-(a.balance_pence ?? 0))} paid ahead` : formatMoney(a.balance_pence ?? 0) },
              { label: "Arrears", value: (a.arrears_pence ?? 0) > 0 ? <Badge tone="red">{formatMoney(a.arrears_pence ?? 0)}</Badge> : "None" },
              { label: "Next due", value: a.next_due_on ? `${formatMoney(a.next_due_pence ?? 0)} on ${formatDate(a.next_due_on)}` : "Nothing scheduled" },
              { label: "First due date", value: a.first_due_on ? formatDate(a.first_due_on) : "-" },
            ]}
          />
          {(a.can_record || a.can_change_setup) && (
            <div className="mt-3 flex flex-wrap gap-2">
              {a.can_record && <Button onClick={() => setDialog("payment")}>Record a payment</Button>}
              {a.can_record && (
                <Button variant="secondary" onClick={() => setDialog("adjustment")}>
                  Add an adjustment
                </Button>
              )}
              {a.can_change_setup && (
                <Button variant="ghost" onClick={() => setChanging(true)}>
                  Change setup
                </Button>
              )}
            </div>
          )}
        </Card>
      )}
      {a.tracked && <Ledger tenancyId={tenancyId} />}
      {dialog === "payment" && <PaymentDialog tenancyId={tenancyId} today={a.today} onClose={() => setDialog(null)} />}
      {dialog === "adjustment" && <AdjustmentDialog tenancyId={tenancyId} today={a.today} onClose={() => setDialog(null)} />}
    </div>
  );
}

/** Starts from the account as it was when the form opened (its key remounts it per use) and
 * is never refilled by a refetch, so typing is never overwritten. */
function SetupForm({ account, onDone }: { account: RentAccount; onDone?: () => void }) {
  const [firstDue, setFirstDue] = useState(account.first_due_on ?? "");
  const [opening, setOpening] = useState<string>(account.opening?.kind ?? "none");
  const [amount, setAmount] = useState(account.opening ? penceToPounds(account.opening.amount_pence) : "");
  const [problems, setProblems] = useState<Record<string, string | undefined>>({});
  const queryClient = useQueryClient();
  const toast = useToast();
  const save = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.PUT("/api/v1/tenancies/{tenancy_id}/rent", {
          params: { path: { tenancy_id: account.tenancy_id } },
          body: { first_due_on: firstDue || null, opening, opening_pence: opening === "none" ? null : poundsToPence(amount) },
        }),
      ),
    onSuccess: async (saved) => {
      queryClient.setQueryData(rentKey(account.tenancy_id), saved);
      await queryClient.invalidateQueries({ queryKey: rentKey(account.tenancy_id) });
      await queryClient.invalidateQueries({ queryKey: RENT_KEY });
      toast.show(account.tracked ? "Rent tracking updated" : "Rent tracking set up");
      onDone?.();
    },
  });
  const server = fieldErrors(save.error);
  const shown = (field: string) => problems[field] ?? server[field];
  return (
    <Card title={account.tracked ? "Change rent tracking" : "Set up rent tracking"}>
      <form
        noValidate
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          const pence = poundsToPence(amount);
          const next = {
            first_due_on: firstDue ? undefined : "Choose the first due date",
            opening_pence: opening !== "none" && (pence === null || pence < 1 || pence > MAX_AMOUNT_PENCE) ? AMOUNT_MESSAGE : undefined,
          };
          setProblems(next);
          if (!next.first_due_on && !next.opening_pence) save.mutate();
        }}
      >
        <p className="text-sm text-body">
          Charges of {formatRent(account.rent_pence, account.rent_frequency)} are created from the first due date, up to 35 days ahead. The app records rent; it never takes or holds money.
        </p>
        <DateField label="First due date" name="first_due_on" value={firstDue} onChange={setFirstDue} required error={shown("first_due_on")} />
        <SelectField
          label="Before tracking starts"
          name="opening"
          value={opening}
          onChange={setOpening}
          options={[
            { value: "none", label: "Nothing owed" },
            { value: "owed", label: "An amount is owed" },
            { value: "credit", label: "An amount was paid ahead" },
          ]}
          error={shown("opening")}
        />
        {opening !== "none" && (
          <TextField label="Amount (£)" name="opening_pence" value={amount} onChange={setAmount} inputMode="decimal" required error={shown("opening_pence")} />
        )}
        <FormError error={Object.keys(server).length ? null : save.error} fallback="Could not save rent tracking" />
        <div className="flex justify-end gap-2">
          {onDone && (
            <Button type="button" variant="secondary" onClick={onDone}>
              Cancel
            </Button>
          )}
          <Button type="submit" loading={save.isPending}>
            {account.tracked ? "Save changes" : "Start tracking"}
          </Button>
        </div>
      </form>
    </Card>
  );
}

function EntryRow({ entry, onReverse }: { entry: RentEntry; onReverse: (e: RentEntry) => void }) {
  const status = entry.status ? STATUS[entry.status] : null;
  const sign = isCredit(entry.kind) ? "-" : "+";
  const details = [
    entry.method ? METHOD_LABELS[entry.method] : null,
    entry.reference || null,
    entry.note || null,
    `Recorded by ${entry.recorded_by}`,
  ].filter(Boolean);
  return (
    <li className="flex flex-wrap items-start justify-between gap-3 py-3">
      <div className="min-w-0 flex-1 space-y-0.5">
        <p className={`text-sm font-semibold text-navy ${entry.reversed ? "line-through" : ""}`}>
          {formatDate(entry.effective_on)} · {KIND_LABELS[entry.kind]} · {sign}
          {formatMoney(entry.amount_pence)}
        </p>
        <p className="text-xs text-body [overflow-wrap:anywhere]">{details.join(" · ")}</p>
        {entry.reversed && (
          <p className="text-xs text-body">
            Reversed{entry.reversed_at ? ` ${formatDateTime(entry.reversed_at)}` : ""}
            {entry.reversed_by ? ` by ${entry.reversed_by}` : ""}
            {entry.reversal_reason ? `: ${entry.reversal_reason}` : ""}
          </p>
        )}
        {entry.receipt_number && (
          <Link className="text-xs font-semibold text-primary" to={`/rent/receipts/${entry.id}`}>
            Receipt {entry.receipt_number}
          </Link>
        )}
      </div>
      <div className="flex items-center gap-2">
        {entry.reversed ? (
          <Badge tone="gray">Reversed</Badge>
        ) : (
          status && (
            <Badge tone={status.tone}>
              {status.label}
              {entry.outstanding_pence && entry.status !== "paid" ? `: ${formatMoney(entry.outstanding_pence)} left` : ""}
            </Badge>
          )
        )}
        {entry.can_reverse && (
          <Button variant="ghost" onClick={() => onReverse(entry)}>
            Reverse
          </Button>
        )}
      </div>
    </li>
  );
}

function Ledger({ tenancyId }: { tenancyId: string }) {
  const list = useRentEntries(tenancyId);
  const [reversing, setReversing] = useState<RentEntry | null>(null);
  return (
    <Card title="Ledger">
      {list.isLoading ? (
        <Spinner />
      ) : list.error ? (
        <LoadError error={list.error} thing="ledger" onRetry={list.refetch} />
      ) : list.items.length === 0 ? (
        <p className="text-sm text-body">No entries yet.</p>
      ) : (
        <ul className="divide-y divide-surface">
          {list.items.map((e) => (
            <EntryRow key={e.id} entry={e} onReverse={setReversing} />
          ))}
        </ul>
      )}
      {list.hasMore && (
        <Button variant="secondary" className="mt-3 w-full" loading={list.isLoadingMore} onClick={list.loadMore}>
          Load more
        </Button>
      )}
      {reversing && <ReverseDialog entry={reversing} onClose={() => setReversing(null)} />}
    </Card>
  );
}
````

New file `frontend/src/pages/rent/labels.ts`:

````ts
import type { BadgeTone } from "@/ui";

export const MAX_REFERENCE = 100;
export const MAX_NOTE = 500;
export const MAX_AMOUNT_PENCE = 100_000_000;
export const AMOUNT_MESSAGE = "Enter an amount between £0.01 and £1,000,000";

export const KIND_LABELS: Record<string, string> = {
  charge: "Rent due",
  opening_owed: "Owed before tracking",
  opening_credit: "Paid ahead before tracking",
  payment: "Payment",
  debit: "Extra charge",
  credit: "Credit",
};

export const METHOD_LABELS: Record<string, string> = {
  bank_transfer: "Bank transfer",
  standing_order: "Standing order",
  cash: "Cash",
  cheque: "Cheque",
  card: "Card",
  other: "Other",
};

export const METHOD_OPTIONS = [
  { value: "", label: "Choose how it was paid" },
  ...Object.entries(METHOD_LABELS).map(([value, label]) => ({ value, label })),
];

export const STATUS: Record<string, { label: string; tone: BadgeTone }> = {
  paid: { label: "Paid", tone: "green" },
  part_paid: { label: "Part paid", tone: "amber" },
  due: { label: "Due", tone: "blue" },
  overdue: { label: "Overdue", tone: "red" },
};

/** Credits (payments, credits, paid ahead) reduce the balance; everything else adds to it. */
export function isCredit(kind: string): boolean {
  return kind === "payment" || kind === "credit" || kind === "opening_credit";
}
````

New file `frontend/src/pages/rent/queries.ts`:

````ts
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import { unwrap } from "@/api/errors";
import type { components } from "@/api/schema";
import { useCursorList } from "@/lib/useCursorList";

export type RentAccount = components["schemas"]["RentAccountOut"];
export type RentEntry = components["schemas"]["RentEntryOut"];
export type RentRow = components["schemas"]["RentRowOut"];
export type RentFilter = "all" | "arrears" | "untracked";

/** Under the tenancy's key, so a tenancy change (ending it) refreshes its rent too. */
export const rentKey = (tenancyId: string) => ["tenancy", tenancyId, "rent"];
/** The managing-side list and the Home figures. */
export const RENT_KEY = ["rent"];

export function useRentAccount(tenancyId: string) {
  return useQuery({
    queryKey: rentKey(tenancyId),
    enabled: tenancyId !== "",
    queryFn: async () =>
      unwrap(await api.GET("/api/v1/tenancies/{tenancy_id}/rent", { params: { path: { tenancy_id: tenancyId } } })),
  });
}

/** The ledger, newest first, a page at a time; states come from the server over every entry. */
export function useRentEntries(tenancyId: string) {
  return useCursorList<RentEntry>([...rentKey(tenancyId), "entries"], async (cursor) =>
    unwrap(
      await api.GET("/api/v1/tenancies/{tenancy_id}/rent/entries", {
        params: { path: { tenancy_id: tenancyId }, query: { limit: 25, cursor: cursor ?? undefined } },
      }),
    ),
  );
}

export function useRentList(filter: RentFilter, propertyId: string | null) {
  return useCursorList<RentRow>([...RENT_KEY, "list", filter, propertyId], async (cursor) =>
    unwrap(
      await api.GET("/api/v1/rent", {
        params: { query: { filter, property_id: propertyId ?? undefined, limit: 25, cursor: cursor ?? undefined } },
      }),
    ),
  );
}

export function useRentSummary() {
  return useQuery({
    queryKey: [...RENT_KEY, "summary"],
    queryFn: async () => unwrap(await api.GET("/api/v1/rent/summary")),
  });
}

export function useRefreshRent(tenancyId: string) {
  const queryClient = useQueryClient();
  return async () => {
    await queryClient.invalidateQueries({ queryKey: rentKey(tenancyId) });
    await queryClient.invalidateQueries({ queryKey: RENT_KEY });
  };
}
````

New file `frontend/src/pages/rent/requestKey.ts`:

````ts
/** A version 4 UUID for a write's request_key: made once when a form opens, sent again on a
 * retry, so the server refuses a second copy of the same payment or adjustment. */
export function newRequestKey(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}
````

Diff for `frontend/src/pages/tenancies/MyTenancy.tsx`:

````diff
diff --git a/frontend/src/pages/tenancies/MyTenancy.tsx b/frontend/src/pages/tenancies/MyTenancy.tsx
index 5022db7..6af2de4 100644
--- a/frontend/src/pages/tenancies/MyTenancy.tsx
+++ b/frontend/src/pages/tenancies/MyTenancy.tsx
@@ -12,6 +12,7 @@ import { Forbidden } from "../Forbidden";
 import { MyTenancyInspectionsCard } from "../inspections/InspectionCards";
 import { IssuesCard } from "../issues/IssuesCard";
 import { MessagesCard } from "../messages/MessagesCard";
+import { TenancyRentCard } from "../rent/RentCards";
 import { termText, useTenancyQuery } from "./queries";
 
 export function MyTenancy() {
@@ -110,6 +111,7 @@ function MyTenancyBody() {
             />
           )}
           {can("inspections.view") && <MyTenancyInspectionsCard tenancyId={t.id} />}
+          {can("rent.view") && <TenancyRentCard tenancyId={t.id} />}
           {t.tenants.length > 1 && (
             <Card title="Tenants">
               <ul className="divide-y divide-surface">
````

Diff for `frontend/src/pages/tenancies/TenancyDetail.tsx`:

````diff
diff --git a/frontend/src/pages/tenancies/TenancyDetail.tsx b/frontend/src/pages/tenancies/TenancyDetail.tsx
index e2b8be3..ff5aa77 100644
--- a/frontend/src/pages/tenancies/TenancyDetail.tsx
+++ b/frontend/src/pages/tenancies/TenancyDetail.tsx
@@ -10,6 +10,7 @@ import { Forbidden } from "../Forbidden";
 import { TenancyInspectionsCard } from "../inspections/InspectionCards";
 import { IssuesCard } from "../issues/IssuesCard";
 import { MessagesCard } from "../messages/MessagesCard";
+import { TenancyRentCard } from "../rent/RentCards";
 import { ActiveManagement } from "./ActiveManagement";
 import { DraftManagement } from "./DraftManagement";
 import { termText, useTenancyQuery } from "./queries";
@@ -89,6 +90,7 @@ function TenancyDetailBody({ tenancyId }: { tenancyId: string }) {
           />
         )}
         {can("inspections.view") && <TenancyInspectionsCard tenancyId={t.id} propertyId={t.property_id} active={t.status === "active"} />}
+        {can("rent.view") && (t.status === "active" || t.status === "ended") && <TenancyRentCard tenancyId={t.id} />}
       </div>
       {t.agreement_status && can("agreements.view") && <AgreementCard tenancyId={t.id} />}
       {t.can_manage && t.status === "draft" && <DraftManagement key={`${t.id}-draft`} tenancy={t} />}
````

Diff for `frontend/src/routes.tsx`:

````diff
diff --git a/frontend/src/routes.tsx b/frontend/src/routes.tsx
index 53238ce..bf5445a 100644
--- a/frontend/src/routes.tsx
+++ b/frontend/src/routes.tsx
@@ -14,6 +14,8 @@ import { InspectionNew } from "@/pages/inspections/InspectionNew";
 import { InspectionsList } from "@/pages/inspections/InspectionsList";
 import { ReportEditor } from "@/pages/inspections/ReportEditor";
 import { ReportView } from "@/pages/inspections/ReportView";
+import { ReceiptPage } from "@/pages/rent/ReceiptPage";
+import { RentPage } from "@/pages/rent/RentPage";
 import { IssueDetail } from "@/pages/issues/IssueDetail";
 import { IssueNew } from "@/pages/issues/IssueNew";
 import { IssuesList } from "@/pages/issues/IssuesList";
@@ -124,6 +126,8 @@ function MainRoutes() {
         <Route path="/inspections/:inspectionId" element={<InspectionDetail />} />
         <Route path="/inspections/:inspectionId/report" element={<ReportEditor />} />
         <Route path="/inspections/:inspectionId/reports/:version" element={<ReportView />} />
+        <Route path="/rent/receipts/:entryId" element={<ReceiptPage />} />
+        <Route path="/tenancies/:tenancyId/rent" element={<RentPage />} />
         <Route path="/complaints" element={<ComplaintsList />} />
         <Route path="/complaints/new" element={<ComplaintNew />} />
         <Route path="/complaints/:complaintId" element={<ComplaintDetail />} />
````

- [ ] **Step 4: Run the gate**

````bash
cd frontend
export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"
npm run lint && npm run typecheck && npm test
````

Expected: lint and typecheck clean; every test file passes.

- [ ] **Step 5: Commit**

````bash
git add frontend/src
git commit -m "feat(rent): rent card, rent page, entry dialogs and receipts" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
````

### Task F-2: The /rent list, Home figures and navigation

`/rent` (managing side only) lists active tenancies and tracked ended ones in the server's order (newest tenancy first,
never by activity), with **All**, **In arrears** and **Not tracked** filters sent to the server, a `property_id` filter
read from the address (with **Show all properties**, so there is no select built from one page of properties), each row's
balance, arrears and next due date as the server worked them out, and **Load more** until the server says there is no more.
A failed load shows an error, never an empty list. Home gets **Rent this month** with the server's totals and the tracked
and untracked counts. The agency and owner sidebars get **Rent** (`rent.manage`); landlords' and tenants' menus do not
change (tenants keep "Payments" as coming soon).

**Files:**

- Modify: `frontend/src/layout/nav.ts`
- Modify: `frontend/src/pages/Home.tsx`
- Modify: `frontend/src/pages/owner.test.tsx`
- Create: `frontend/src/pages/rent/RentList.tsx`
- Create: `frontend/src/pages/rent/rent-list.test.tsx`
- Modify: `frontend/src/routes.tsx`

**Interfaces:**

- Consumes: F-1's `useRentList`, `HomeRentCard`, `RentFilter`, `RentRow`; `@/layout/nav` `SIDEBAR`.
- Produces: `RentList` at `/rent`; the **Rent** sidebar entries; `HomeRentCard` on Home for `rent.manage`.

- [ ] **Step 1: Write the tests**

Diff for `frontend/src/pages/owner.test.tsx`:

````diff
diff --git a/frontend/src/pages/owner.test.tsx b/frontend/src/pages/owner.test.tsx
index fef73a0..20546d0 100644
--- a/frontend/src/pages/owner.test.tsx
+++ b/frontend/src/pages/owner.test.tsx
@@ -33,7 +33,7 @@ test("owners get their own navigation, without Team", async () => {
   expect(await screen.findByRole("heading", { level: 1, name: /Emma/ })).toBeInTheDocument();
   const main = screen.getByRole("navigation", { name: "Main" });
   expect(within(main).getAllByRole("link").map((a) => a.textContent)).toEqual([
-    "Dashboard", "Properties", "Listings", "Applications", "Viewings", "Tenancies", "Agreements", "Inspections", "Issues", "Complaints", "Messages", "People", "Profile",
+    "Dashboard", "Properties", "Listings", "Applications", "Viewings", "Tenancies", "Rent", "Agreements", "Inspections", "Issues", "Complaints", "Messages", "People", "Profile",
   ]);
   const tabs = screen.getByRole("navigation", { name: "Tabs" });
   expect(within(tabs).getAllByRole("link").map((a) => a.textContent)).toEqual(["Home", "Properties", "Applications", "Tenancies", "Profile"]);
````

New file `frontend/src/pages/rent/rent-list.test.tsx`:

````tsx
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { meFixture, rentRowFixture, type Role } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

function signIn(role: Role) {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))));
}

const SUMMARY = { month_start: "2027-03-01", expected_pence: 5550000, received_pence: 3700000, outstanding_pence: 92500, tracked: 30, untracked: 2 };

test("the managing side sees every page of rows, the filters and the month's figures", async () => {
  signIn("agency_staff");
  const asked: URLSearchParams[] = [];
  server.use(
    http.get("*/api/v1/rent/summary", () => HttpResponse.json(SUMMARY)),
    http.get("*/api/v1/rent", ({ request }) => {
      const params = new URL(request.url).searchParams;
      asked.push(params);
      if (params.get("cursor")) {
        return HttpResponse.json({ items: [rentRowFixture({ id: "t-3", address: "3 Oak Lane, London N1 1AA", tracked: false, next_due_on: null, balance_pence: null, arrears_pence: null })], next_cursor: null });
      }
      return HttpResponse.json({
        items: [rentRowFixture(), rentRowFixture({ id: "t-2", address: "9 Birch Road, London E2 7QR", arrears_pence: 0, balance_pence: -5000, lead_tenant_name: null })],
        next_cursor: "c-2",
      });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/rent" });
  const first = await screen.findByRole("link", { name: /12 Elm Street/ });
  expect(within(first).getByText("Tom Tenant · £1,850 / month")).toBeInTheDocument();
  expect(within(first).getByText("Balance £925 · next due 01 Apr 2027")).toBeInTheDocument();
  expect(within(first).getByText("£925 in arrears")).toBeInTheDocument();
  expect(within(screen.getByRole("link", { name: /9 Birch Road/ })).getByText("£50 paid ahead · next due 01 Apr 2027")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Load more" }));
  const third = await screen.findByRole("link", { name: /3 Oak Lane/ });
  expect(within(third).getByText("Rent not tracked")).toBeInTheDocument();
  expect(third).toHaveAttribute("href", "/tenancies/t-3/rent");

  const figures = screen.getByRole("region", { name: "Rent this month" });
  expect(within(figures).getByText("£55,500")).toBeInTheDocument();
  expect(within(figures).getByText(/Across 30 tracked tenancies\. 2 active tenancies are not tracked\./)).toBeInTheDocument();

  const tabs = screen.getByRole("navigation", { name: "Rent lists" });
  await userEvent.click(within(tabs).getByRole("button", { name: "In arrears" }));
  await vi.waitFor(() => expect(asked.at(-1)?.get("filter")).toBe("arrears"));
  expect(asked[0].get("filter")).toBe("all");
});

test("a property's rent list is filtered on the server and can be cleared", async () => {
  signIn("owner_landlord");
  const asked: URLSearchParams[] = [];
  server.use(
    http.get("*/api/v1/rent", ({ request }) => {
      asked.push(new URL(request.url).searchParams);
      return HttpResponse.json({ items: [], next_cursor: null });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/rent?property_id=p-1&filter=untracked" });
  expect(await screen.findByText("Every active tenancy is tracked.")).toBeInTheDocument();
  expect(asked[0].get("property_id")).toBe("p-1");
  expect(asked[0].get("filter")).toBe("untracked");
  expect(screen.getByRole("link", { name: "Show all properties" })).toHaveAttribute("href", "/rent?filter=untracked");
});

test("failed loads show errors, never an empty list or £0", async () => {
  signIn("agency_admin");
  const failure = () => HttpResponse.json({ type: "about:blank", title: "Error", status: 500, detail: "Server error" }, { status: 500 });
  server.use(http.get("*/api/v1/rent", failure), http.get("*/api/v1/rent/summary", failure));
  renderWithProviders(<AppRoutes />, { route: "/rent" });
  expect(await screen.findByText("Couldn't load this rent list")).toBeInTheDocument();
  const figures = screen.getByRole("region", { name: "Rent this month" });
  expect(await within(figures).findByText("Server error")).toBeInTheDocument();
  expect(within(figures).queryByText("£0")).not.toBeInTheDocument();
  expect(screen.queryByText("No active or tracked tenancies yet.")).not.toBeInTheDocument();
});

test("Home shows the rent figures to the managing side only", async () => {
  signIn("agency_staff");
  server.use(http.get("*/api/v1/rent/summary", () => HttpResponse.json(SUMMARY)));
  renderWithProviders(<AppRoutes />, { route: "/home" });
  const card = await screen.findByRole("region", { name: "Rent this month" });
  expect(await within(card).findByText("£37,000")).toBeInTheDocument();
  expect(within(card).getByRole("link", { name: "See arrears" })).toHaveAttribute("href", "/rent?filter=arrears");
  expect(within(card).getByRole("link", { name: "Set up tracking" })).toHaveAttribute("href", "/rent?filter=untracked");
});

test("landlords and tenants have no rent list", async () => {
  signIn("landlord");
  renderWithProviders(<AppRoutes />, { route: "/rent" });
  expect(await screen.findByRole("heading", { name: "You don't have access to this page" })).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "Rent" })).not.toBeInTheDocument();
  expect(screen.queryByRole("region", { name: "Rent this month" })).not.toBeInTheDocument();
});
````

- [ ] **Step 2: Run them and see them fail**

````bash
cd frontend
export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"
npx vitest run src/pages/rent/rent-list.test.tsx src/pages/owner.test.tsx
````

Expected: `Test Files  2 failed`, `Tests  6 failed | 30 passed`: `/rent` is not found yet, Home has no rent card and the owner sidebar has no **Rent**.

- [ ] **Step 3: Implement**

Diff for `frontend/src/layout/nav.ts`:

````diff
diff --git a/frontend/src/layout/nav.ts b/frontend/src/layout/nav.ts
index efdf73a..d5b12c4 100644
--- a/frontend/src/layout/nav.ts
+++ b/frontend/src/layout/nav.ts
@@ -74,6 +74,7 @@ export const SIDEBAR: Record<RoleGroup, NavItem[]> = {
     { label: "Agreements", to: "/agreements", icon: "file" },
     { label: "Applications", to: "/applications", icon: "users" },
     { label: "Viewings", to: "/viewings", icon: "clip", permission: "viewings.manage", badge: "viewings" },
+    { label: "Rent", to: "/rent", icon: "wallet", permission: "rent.manage" },
     { label: "Finance", to: "/finance", icon: "wallet" },
     { label: "Inspections", to: "/inspections", icon: "clip", permission: "inspections.view" },
     { label: "Issues", to: "/issues", icon: "alert", permission: "issues.view" },
@@ -92,6 +93,7 @@ export const SIDEBAR: Record<RoleGroup, NavItem[]> = {
     { label: "Applications", to: "/applications", icon: "users" },
     { label: "Viewings", to: "/viewings", icon: "clip", permission: "viewings.manage", badge: "viewings" },
     { label: "Tenancies", to: "/tenancies", icon: "file" },
+    { label: "Rent", to: "/rent", icon: "wallet", permission: "rent.manage" },
     { label: "Agreements", to: "/agreements", icon: "receipt" },
     { label: "Inspections", to: "/inspections", icon: "clip", permission: "inspections.view" },
     { label: "Issues", to: "/issues", icon: "alert", permission: "issues.view" },
````

Diff for `frontend/src/pages/Home.tsx`:

````diff
diff --git a/frontend/src/pages/Home.tsx b/frontend/src/pages/Home.tsx
index e92ebe1..51e2f13 100644
--- a/frontend/src/pages/Home.tsx
+++ b/frontend/src/pages/Home.tsx
@@ -8,6 +8,7 @@ import { ROLE_LABELS } from "@/layout/nav";
 import { ActionNeededCard, AgreementSummaryCard } from "@/pages/agreements/AgreementsPage";
 import { OpenComplaintsCard, OpenIssuesCard, YourComplaintsCard, YourIssuesCard } from "@/pages/cases/HomeCards";
 import { HomeInspectionsCard } from "@/pages/inspections/InspectionCards";
+import { HomeRentCard } from "@/pages/rent/RentCards";
 import { Button, Card, Hero, useToast } from "@/ui";
 
 function greeting(date = new Date()): string {
@@ -70,6 +71,7 @@ export function Home() {
           {can("complaints.raise") && <YourComplaintsCard />}
         </div>
       )}
+      {can("rent.manage") && <HomeRentCard />}
       {can("inspections.view") && <HomeInspectionsCard />}
       <Hero title="Your dashboard is on its way" subtitle="Properties, agreements, rent and issues arrive in the next releases." />
       <Card title="What you can do now">
````

New file `frontend/src/pages/rent/RentList.tsx`:

````tsx
import { Link, useSearchParams } from "react-router-dom";
import { useAuth } from "@/auth/AuthProvider";
import { formatDate, formatMoney, formatRent } from "@/lib/format";
import { Badge, Button, Card, EmptyState, LinkRow, LoadError, PageHeader, Spinner } from "@/ui";
import { Forbidden } from "../Forbidden";
import { HomeRentCard } from "./RentCards";
import { useRentList, type RentFilter, type RentRow } from "./queries";

const TABS: { key: RentFilter; label: string; empty: string }[] = [
  { key: "all", label: "All", empty: "No active or tracked tenancies yet." },
  { key: "arrears", label: "In arrears", empty: "No tenancy is in arrears." },
  { key: "untracked", label: "Not tracked", empty: "Every active tenancy is tracked." },
];

function lines(r: RentRow): string[] {
  const who = [r.lead_tenant_name, formatRent(r.rent_pence, r.rent_frequency)].filter(Boolean).join(" · ");
  if (!r.tracked) return [who, "Rent not tracked"];
  const balance = r.balance_pence ?? 0;
  const owed = balance < 0 ? `${formatMoney(-balance)} paid ahead` : `Balance ${formatMoney(balance)}`;
  return [who, [owed, r.next_due_on ? `next due ${formatDate(r.next_due_on)}` : null, r.tenancy_status === "ended" ? "ended" : null].filter(Boolean).join(" · ")];
}

/** Ordered by tenancy (newest first), never by recent activity; the server works out each
 * row's next due date and arrears, and "Load more" reaches every row. */
export function RentList() {
  const { can } = useAuth();
  const [params, setParams] = useSearchParams();
  const filter = (TABS.find((t) => t.key === params.get("filter"))?.key ?? "all") as RentFilter;
  const propertyId = params.get("property_id");
  const list = useRentList(filter, can("rent.manage") ? propertyId : null);
  if (!can("rent.manage")) return <Forbidden />;
  const tab = TABS.find((t) => t.key === filter) ?? TABS[0];
  const choose = (key: RentFilter) => {
    const next = new URLSearchParams(params);
    if (key === "all") next.delete("filter");
    else next.set("filter", key);
    setParams(next, { replace: true });
  };
  return (
    <div className="space-y-4">
      <PageHeader title="Rent" subtitle="Rent due and received, as recorded. The app never takes or holds money." />
      {!propertyId && <HomeRentCard />}
      <nav aria-label="Rent lists" className="flex flex-wrap gap-2">
        {TABS.map((t) => (
          <button
            key={t.key}
            type="button"
            aria-pressed={t.key === filter}
            onClick={() => choose(t.key)}
            className={`min-h-11 rounded-xl px-4 text-sm font-semibold ${t.key === filter ? "bg-primary text-white" : "bg-white text-navy ring-1 ring-line"}`}
          >
            {t.label}
          </button>
        ))}
      </nav>
      {propertyId && (
        <p className="text-sm text-body">
          Showing one property.{" "}
          <Link className="font-semibold text-primary" to={filter === "all" ? "/rent" : `/rent?filter=${filter}`}>
            Show all properties
          </Link>
        </p>
      )}
      {list.isLoading ? (
        <Spinner />
      ) : list.error ? (
        <LoadError error={list.error} thing="rent list" onRetry={list.refetch} />
      ) : list.items.length === 0 ? (
        <EmptyState title={tab.empty} />
      ) : (
        <Card>
          <ul className="divide-y divide-surface">
            {list.items.map((r) => (
              <li key={r.id}>
                <LinkRow
                  to={`/tenancies/${r.id}/rent`}
                  icon="wallet"
                  title={r.address}
                  lines={lines(r)}
                  badge={(r.arrears_pence ?? 0) > 0 ? <Badge tone="red">{formatMoney(r.arrears_pence ?? 0)} in arrears</Badge> : undefined}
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
````

Diff for `frontend/src/routes.tsx`:

````diff
diff --git a/frontend/src/routes.tsx b/frontend/src/routes.tsx
index bf5445a..0ee5a17 100644
--- a/frontend/src/routes.tsx
+++ b/frontend/src/routes.tsx
@@ -15,6 +15,7 @@ import { InspectionsList } from "@/pages/inspections/InspectionsList";
 import { ReportEditor } from "@/pages/inspections/ReportEditor";
 import { ReportView } from "@/pages/inspections/ReportView";
 import { ReceiptPage } from "@/pages/rent/ReceiptPage";
+import { RentList } from "@/pages/rent/RentList";
 import { RentPage } from "@/pages/rent/RentPage";
 import { IssueDetail } from "@/pages/issues/IssueDetail";
 import { IssueNew } from "@/pages/issues/IssueNew";
@@ -126,6 +127,7 @@ function MainRoutes() {
         <Route path="/inspections/:inspectionId" element={<InspectionDetail />} />
         <Route path="/inspections/:inspectionId/report" element={<ReportEditor />} />
         <Route path="/inspections/:inspectionId/reports/:version" element={<ReportView />} />
+        <Route path="/rent" element={<RentList />} />
         <Route path="/rent/receipts/:entryId" element={<ReceiptPage />} />
         <Route path="/tenancies/:tenancyId/rent" element={<RentPage />} />
         <Route path="/complaints" element={<ComplaintsList />} />
````

- [ ] **Step 4: Run the gate**

````bash
cd frontend
export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"
npm run lint && npm run typecheck && npm test
````

Expected: lint and typecheck clean; every test file passes.

- [ ] **Step 5: Commit**

````bash
git add frontend/src
git commit -m "feat(rent): rent list, Home figures and navigation" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
````
