import { fireEvent, screen, within } from "@testing-library/react";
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

test("payment and adjustment dates are limited to the account's range", async () => {
  signIn("agency_staff");
  let calls = 0;
  server.use(
    http.get(RENT, () => HttpResponse.json(rentAccountFixture({ earliest_entry_on: "2025-12-01", latest_adjustment_on: "2028-03-10" }))),
    http.post(`${RENT}/:what`, () => {
      calls += 1;
      return HttpResponse.json(rentEntryFixture(), { status: 201 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-1/rent" });
  await userEvent.click(await screen.findByRole("button", { name: "Record a payment" }));
  let dialog = screen.getByRole("dialog", { name: "Record a payment" });
  const received = within(dialog).getByLabelText("Date received");
  expect(received).toHaveAttribute("min", "2025-12-01");
  fireEvent.change(received, { target: { value: "1900-01-01" } });
  await userEvent.click(within(dialog).getByRole("button", { name: "Record payment" }));
  expect(received).toHaveAccessibleDescription("Enter a date on or after 01 Dec 2025");
  await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));

  await userEvent.click(screen.getByRole("button", { name: "Add an adjustment" }));
  dialog = screen.getByRole("dialog", { name: "Add an adjustment" });
  const date = within(dialog).getByLabelText("Date");
  expect(date).toHaveAttribute("min", "2025-12-01");
  expect(date).toHaveAttribute("max", "2028-03-10");
  fireEvent.change(date, { target: { value: "9999-12-31" } });
  await userEvent.click(within(dialog).getByRole("button", { name: "Add adjustment" }));
  expect(date).toHaveAccessibleDescription("Enter a date on or before 10 Mar 2028");
  fireEvent.change(date, { target: { value: "0001-01-01" } });
  await userEvent.click(within(dialog).getByRole("button", { name: "Add adjustment" }));
  expect(date).toHaveAccessibleDescription("Enter a date on or after 01 Dec 2025");
  expect(calls).toBe(0);
});

test("O3: a charge restored after a reversed one for the same date is labelled, both stay listed", async () => {
  signIn("agency_staff");
  const charge = { kind: "charge" as const, method: null, reference: "", receipt_number: null, amount_pence: 185000, effective_on: "2027-04-01" };
  server.use(
    http.get(RENT, () => HttpResponse.json(rentAccountFixture())),
    http.get(`${RENT}/entries`, () =>
      HttpResponse.json({
        items: [
          rentEntryFixture({ ...charge, id: "e-new", status: "due", can_reverse: false }),
          rentEntryFixture({
            ...charge,
            id: "e-old",
            reversed: true,
            reversed_at: "2027-03-20T10:00:00Z",
            reversed_by: "Sam Staff",
            reversal_reason: "After the tenancy's last day",
            can_reverse: false,
          }),
          rentEntryFixture({ ...charge, id: "e-march", effective_on: "2027-03-01", status: "paid", can_reverse: false }),
        ],
        next_cursor: null,
      }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-1/rent" });
  const ledger = await screen.findByRole("region", { name: "Ledger" });
  const rows = await within(ledger).findAllByRole("listitem");
  expect(rows).toHaveLength(3);
  expect(within(rows[0]).getByText("Restored")).toBeInTheDocument();
  expect(within(rows[0]).getByText("Charged again after the earlier charge for this date was reversed")).toBeInTheDocument();
  expect(within(rows[1]).getByText("Reversed")).toBeInTheDocument();
  expect(within(rows[1]).queryByText("Restored")).toBeNull();
  expect(within(rows[2]).queryByText("Restored")).toBeNull();
});
