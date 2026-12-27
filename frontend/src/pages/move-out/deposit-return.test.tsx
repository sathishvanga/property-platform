import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { meFixture, moveOutFixture, tenancyFixture, TENANCY_LIST, type Role, type Schemas } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

const BASE = "*/api/v1/tenancies/t-riverside";
const LINE: Schemas["DepositDeductionOut"] = {
  id: "d1",
  category: "cleaning",
  description: "Oven clean",
  amount_pence: 15000,
  recorded_by: "Emma Clarke",
  recorded_at: "2027-03-10T10:00:00Z",
  reversed: false,
  reversed_at: null,
  reversal_reason: "",
  can_reverse: true,
};
const REVERSED: Schemas["DepositDeductionOut"] = {
  ...LINE,
  id: "d0",
  description: "Typed twice",
  amount_pence: 5000,
  reversed: true,
  reversed_at: "2027-03-10T11:00:00Z",
  reversal_reason: "Entered twice",
  can_reverse: false,
};
const DEPOSIT: Schemas["DepositReturnOut"] = {
  recorded: true,
  carried_over_to_renewal: false,
  carried_from_earlier_tenancy: false,
  carried_from_tenancy_id: null,
  amount_pence: 120000,
  held_by: "scheme",
  scheme_name: "Deposit Protection",
  deductions: [REVERSED, LINE],
  deductions_pence: 15000,
  balance_pence: 105000,
  response: "not_recorded",
  returned_on: null,
  rent_unpaid_pence: 0,
  can_add_deduction: true,
};
const ENDED = moveOutFixture({
  tenancy_status: "ended",
  last_day: "2027-03-01",
  end_reason: "notice_given",
  open: true,
  can_edit: true,
  can_record_notice: false,
  deposit: DEPOSIT,
});

function signIn(role: Role, moveOut: Schemas["MoveOutOut"] = ENDED) {
  const tenancy = tenancyFixture({ status: "ended", ended_on: "2027-03-01", end_reason: "notice_given", renewal_state: "ended", can_renew: false });
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))),
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: [{ ...TENANCY_LIST[0], status: "ended" }], next_cursor: null })),
    http.get(BASE, () => HttpResponse.json(tenancy)),
    http.get(`${BASE}/move-out`, () => HttpResponse.json(moveOut)),
  );
}

async function section() {
  return within(await screen.findByRole("region", { name: "Deposit return" }));
}

test("the summary shows the deposit, the lines, the balance and says no money moves", async () => {
  signIn("agency_staff");
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=move-out" });
  const s = await section();
  expect(s.getByText("£1,200")).toBeInTheDocument();
  expect(s.getByText("Cleaning: Oven clean")).toBeInTheDocument();
  expect(s.getByText("Cleaning: Typed twice")).toHaveClass("line-through");
  expect(s.getByText("Reversed: Entered twice")).toBeInTheDocument();
  expect(s.getByText("Balance to return (as recorded)")).toBeInTheDocument();
  expect(s.getByText("£1,050")).toBeInTheDocument();
  expect(s.getByText("Rent due and not recorded as received")).toBeInTheDocument();
  expect(s.getByText("This is a record. The app does not hold, pay or return deposit money.")).toBeInTheDocument();
  expect(s.getByText("Tenant's response")).toBeInTheDocument();
  expect(s.getAllByText("Not recorded").length).toBe(2);
});

test("the managing side adds a deduction with a request key and the form checks it", async () => {
  signIn("agency_staff");
  const sent: Record<string, unknown>[] = [];
  server.use(
    http.post(`${BASE}/deposit/deductions`, async ({ request }) => {
      sent.push((await request.json()) as Record<string, unknown>);
      return HttpResponse.json(ENDED, { status: 201 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=move-out" });
  const s = await section();
  await userEvent.click(s.getByRole("button", { name: "Add deduction" }));
  const dialog = screen.getByRole("dialog", { name: "Add deduction" });
  await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
  expect(within(dialog).getByText("Choose what the deduction is for", { selector: "p" })).toBeInTheDocument();
  expect(within(dialog).getByText("Describe the deduction", { selector: "p" })).toBeInTheDocument();
  await userEvent.selectOptions(within(dialog).getByLabelText("For"), "damage");
  await userEvent.type(within(dialog).getByLabelText("Description"), "Broken shelf");
  await userEvent.type(within(dialog).getByLabelText("Amount (£)"), "1100");
  await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
  expect(within(dialog).getByText("Deductions cannot be more than the deposit recorded", { selector: "p" })).toBeInTheDocument();
  expect(sent).toHaveLength(0);
  await userEvent.clear(within(dialog).getByLabelText("Amount (£)"));
  await userEvent.type(within(dialog).getByLabelText("Amount (£)"), "45");
  await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
  expect(await screen.findByText("Deduction recorded")).toBeInTheDocument();
  expect(sent[0]).toMatchObject({ category: "damage", description: "Broken shelf", amount_pence: 4500 });
  expect(typeof sent[0].request_key).toBe("string");
});

test("the managing side reverses a deduction with a reason", async () => {
  signIn("agency_staff");
  const sent: Record<string, unknown>[] = [];
  server.use(
    http.post("*/api/v1/deposit-deductions/d1/reverse", async ({ request }) => {
      sent.push((await request.json()) as Record<string, unknown>);
      return HttpResponse.json(ENDED);
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=move-out" });
  const s = await section();
  await userEvent.click(s.getByRole("button", { name: "Reverse Cleaning: Oven clean" }));
  const dialog = screen.getByRole("dialog", { name: "Reverse this deduction" });
  await userEvent.click(within(dialog).getByRole("button", { name: "Reverse" }));
  expect(within(dialog).getByText("Give a reason", { selector: "p" })).toBeInTheDocument();
  await userEvent.type(within(dialog).getByLabelText("Reason"), "Typed twice");
  await userEvent.click(within(dialog).getByRole("button", { name: "Reverse" }));
  expect(await screen.findByText("Deduction reversed")).toBeInTheDocument();
  expect(sent[0]).toEqual({ reason: "Typed twice" });
});

test("the response and the return date are recorded in the move-out dialog", async () => {
  signIn("agency_staff");
  const sent: Record<string, unknown>[] = [];
  server.use(
    http.put(`${BASE}/move-out`, async ({ request }) => {
      sent.push((await request.json()) as Record<string, unknown>);
      return HttpResponse.json(ENDED);
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=move-out" });
  await section();
  await userEvent.click(screen.getByRole("button", { name: "Edit move-out details" }));
  const dialog = screen.getByRole("dialog", { name: "Move-out details" });
  await userEvent.selectOptions(within(dialog).getByLabelText("Tenant's response to the deposit return"), "agreed");
  await userEvent.type(within(dialog).getByLabelText("Balance recorded as returned on (optional)"), "2027-03-09");
  await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
  expect(await screen.findByText("Move-out details saved")).toBeInTheDocument();
  expect(sent[0]).toMatchObject({ deposit_response: "agreed", deposit_returned_on: "2027-03-09" });
});

test("once a return date is recorded deductions are locked and the date is shown", async () => {
  signIn("agency_staff", {
    ...ENDED,
    deposit: { ...DEPOSIT, response: "agreed", returned_on: "2027-03-09", can_add_deduction: false, deductions: [{ ...LINE, can_reverse: false }] },
  });
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=move-out" });
  const s = await section();
  expect(s.getByText("09 Mar 2027")).toBeInTheDocument();
  expect(s.getByText("Agreed")).toBeInTheDocument();
  expect(s.getByText("Clear the return date to change deductions.")).toBeInTheDocument();
  expect(s.queryByRole("button")).not.toBeInTheDocument();
});

test("tenants read the summary without any change buttons", async () => {
  signIn("tenant", {
    ...ENDED,
    can_edit: false,
    deposit: { ...DEPOSIT, can_add_deduction: false, deductions: [{ ...LINE, can_reverse: false }] },
  });
  renderWithProviders(<AppRoutes />, { route: "/tenancy?section=move-out" });
  const s = await section();
  expect(s.getByText("Cleaning: Oven clean")).toBeInTheDocument();
  expect(s.queryByRole("button")).not.toBeInTheDocument();
});

test("a deposit carried over to a renewal shows a line instead of the summary", async () => {
  signIn("agency_staff", { ...ENDED, renewed: true, end_reason: "renewed", deposit: { ...DEPOSIT, carried_over_to_renewal: true, deductions: [], can_add_deduction: false } });
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=move-out" });
  const s = await section();
  expect(s.getByText("Carried over to the renewal.")).toBeInTheDocument();
  expect(s.queryByText("Balance to return (as recorded)")).not.toBeInTheDocument();
  expect(s.queryByRole("button")).not.toBeInTheDocument();
});

test("the summary of a deposit carried over from the earlier tenancy says so, with a link only for those sent the id", async () => {
  const carried = { ...DEPOSIT, carried_from_earlier_tenancy: true, deductions: [], deductions_pence: 0, balance_pence: 120000 };
  signIn("agency_staff", { ...ENDED, deposit: { ...carried, carried_from_tenancy_id: "t-old" } });
  const staff = renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=move-out" });
  let s = await section();
  expect(s.getByText("Carried over from the tenancy this one renews.")).toBeInTheDocument();
  expect(s.getByRole("link", { name: "Open it" })).toHaveAttribute("href", "/tenancies/t-old");
  staff.unmount();

  // Activity browser test F9: a tenant is not sent the id, and still reads the sentence.
  signIn("tenant", { ...ENDED, can_edit: false, deposit: { ...carried, can_add_deduction: false } });
  renderWithProviders(<AppRoutes />, { route: "/tenancy?section=move-out" });
  s = await section();
  expect(s.getByText("Carried over from the tenancy this one renews.")).toBeInTheDocument();
  expect(s.queryByRole("link", { name: "Open it" })).not.toBeInTheDocument();
});

test("no deposit recorded says so", async () => {
  signIn("agency_staff", { ...ENDED, deposit: { ...DEPOSIT, recorded: false, amount_pence: null, balance_pence: null, deductions: [], deductions_pence: 0, can_add_deduction: false } });
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=move-out" });
  const s = await section();
  expect(s.getByText("No deposit recorded. Record it in the Deposit card first.")).toBeInTheDocument();
});

test("amounts stay on one line on a narrow screen: the label wraps, the money does not", async () => {
  signIn("tenant", { ...ENDED, can_edit: false, deposit: { ...DEPOSIT, rent_unpaid_pence: 850000, can_add_deduction: false } });
  renderWithProviders(<AppRoutes />, { route: "/tenancy?section=move-out" });
  const s = await section();
  for (const amount of ["£8,500", "£1,200", "£1,050", "£150"]) {
    const value = s.getAllByText(amount).find((el) => el.tagName === "DD");
    expect(value, amount).toHaveClass("whitespace-nowrap");
    expect(value).not.toHaveClass("[overflow-wrap:anywhere]");
  }
  expect(s.getByText("Rent due and not recorded as received")).toHaveClass("min-w-0");
});
