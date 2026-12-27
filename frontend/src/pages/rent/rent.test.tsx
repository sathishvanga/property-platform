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
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=money" });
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
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=money" });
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
  renderWithProviders(<AppRoutes />, { route: "/tenancy?section=money" });
  const card = await screen.findByRole("region", { name: "Rent" });
  await userEvent.click(await within(card).findByRole("link", { name: "Open the rent ledger" }));
  expect(await screen.findByRole("region", { name: "Summary" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Record a payment" })).not.toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Back" })).toHaveAttribute("href", "/tenancy?section=money");
});

test("an archived tenancy's rent page offers no write: the flags from the server are all false", async () => {
  signIn("agency_staff");
  server.use(
    http.get(RENT, () =>
      HttpResponse.json(
        rentAccountFixture({
          tenancy_id: "t-riverside", tenancy_status: "ended", can_set_up: false, can_record: false,
          can_change_setup: false, can_pause: false, reminders_paused: false,
        }),
      ),
    ),
    http.get(`${RENT}/entries`, () =>
      HttpResponse.json({
        items: [
          rentEntryFixture({ can_reverse: false }),
          rentEntryFixture({ id: "e-2", kind: "charge", method: null, receipt_number: null, recorded_by: "System", status: "due", can_reverse: false }),
        ],
        next_cursor: null,
      }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside/rent" });
  const ledger = await screen.findByRole("region", { name: "Ledger" });
  expect(await within(ledger).findByRole("link", { name: "Receipt RCT-00012" })).toBeInTheDocument();
  for (const name of ["Record a payment", "Add an adjustment", "Change setup", "Reverse", "Pause reminders", "Resume reminders", "Set up rent tracking"]) {
    expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
  }
});
