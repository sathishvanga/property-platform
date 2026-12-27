import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { meFixture, moveOutFixture, tenancyFixture, TENANCY_LIST, type Schemas } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

const BASE = "*/api/v1/tenancies/t-riverside";

function problem(status: number, detail: string) {
  return HttpResponse.json({ type: status === 409 ? "conflict" : "validation", title: "Request failed", status, detail }, { status });
}

function signIn(moveOut = moveOutFixture(), tenancy = tenancyFixture()) {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("agency_staff"))),
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: TENANCY_LIST, next_cursor: null })),
    http.get(BASE, () => HttpResponse.json(tenancy)),
    http.get(`${BASE}/move-out`, () => HttpResponse.json(moveOut)),
  );
}

test("a 409 on recording a notice shows the server's message", async () => {
  signIn();
  server.use(http.post(`${BASE}/notice`, () => problem(409, "a notice is already recorded for this tenancy")));
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=move-out" });
  await userEvent.click(await screen.findByRole("button", { name: "Record notice" }));
  const dialog = screen.getByRole("dialog", { name: "Record notice" });
  await userEvent.selectOptions(within(dialog).getByLabelText("Given by"), "tenant");
  await userEvent.type(within(dialog).getByLabelText("Last day"), "2027-04-09");
  await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
  expect(await within(dialog).findByRole("alert")).toHaveTextContent("a notice is already recorded for this tenancy");
});

test("a 422 on starting a renewal shows the server's message", async () => {
  signIn();
  server.use(http.post(`${BASE}/renewal`, () => problem(422, "the renewal must start after the tenancy ends")));
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=move-out" });
  const card = within(await screen.findByRole("region", { name: "Renewal" }));
  await userEvent.click(card.getByRole("button", { name: "Start a renewal" }));
  const dialog = screen.getByRole("dialog", { name: "Start a renewal" });
  await userEvent.click(within(dialog).getByRole("button", { name: "Create the renewal draft" }));
  expect(await within(dialog).findByRole("alert")).toHaveTextContent("the renewal must start after the tenancy ends");
});

test("a 409 on activating a renewal draft shows the server's message", async () => {
  const draft: Schemas["TenancyOut"] = tenancyFixture({ status: "draft", renews_tenancy_id: "t-old", agreement_status: "completed", can_renew: false });
  signIn(moveOutFixture(), draft);
  server.use(http.post(`${BASE}/activate`, () => problem(409, "the tenancy this renews has not ended")));
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  await userEvent.click(await screen.findByRole("button", { name: "Activate tenancy" }));
  const dialog = screen.getByRole("dialog", { name: "Activate this tenancy?" });
  await userEvent.click(within(dialog).getByRole("button", { name: "Activate" }));
  expect(await within(dialog).findByRole("alert")).toHaveTextContent("the tenancy this renews has not ended");
});

test("a 422 on saving a deduction shows the server's message", async () => {
  const deposit: Schemas["DepositReturnOut"] = {
    recorded: true,
    carried_over_to_renewal: false,
    carried_from_earlier_tenancy: false,
    carried_from_tenancy_id: null,
    amount_pence: 120000,
    held_by: "scheme",
    scheme_name: "Deposit Protection",
    deductions: [],
    deductions_pence: 0,
    balance_pence: 120000,
    response: "not_recorded",
    returned_on: null,
    rent_unpaid_pence: 0,
    can_add_deduction: true,
  };
  signIn(moveOutFixture({ tenancy_status: "ended", last_day: "2027-03-01", end_reason: "notice_given", open: true, can_edit: true, deposit }));
  server.use(http.post(`${BASE}/deposit/deductions`, () => problem(422, "deductions cannot be more than the deposit")));
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=move-out" });
  const s = within(await screen.findByRole("region", { name: "Deposit return" }));
  await userEvent.click(s.getByRole("button", { name: "Add deduction" }));
  const dialog = screen.getByRole("dialog", { name: "Add deduction" });
  await userEvent.selectOptions(within(dialog).getByLabelText("For"), "damage");
  await userEvent.type(within(dialog).getByLabelText("Description"), "Broken shelf");
  await userEvent.type(within(dialog).getByLabelText("Amount (£)"), "45");
  await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
  expect(await within(dialog).findByRole("alert")).toHaveTextContent("deductions cannot be more than the deposit");
});
