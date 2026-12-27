import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { delay, http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { meFixture, moveOutFixture, tenancyFixture, TENANCY_LIST } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

const BASE = "*/api/v1/tenancies/t-riverside";

function signIn(moveOut = moveOutFixture(), tenancy = tenancyFixture()) {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("agency_staff"))),
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: TENANCY_LIST, next_cursor: null })),
    http.get(BASE, () => HttpResponse.json(tenancy)),
    http.get(`${BASE}/move-out`, () => HttpResponse.json(moveOut)),
  );
}

/** A slow answer, so a second click arrives while the first request is still out. */
function slow(count: { n: number }, body: unknown = {}) {
  return async () => {
    count.n += 1;
    await delay(150);
    return HttpResponse.json(body as object);
  };
}

const NOTICE = {
  id: "n1",
  given_by: "tenant" as const,
  given_on: "2027-03-10",
  last_day: "2027-04-09",
  note: "",
  recorded_by: "Emma Clarke",
  recorded_at: "2027-03-10T10:00:00Z",
};

test("a fast double click records a notice once", async () => {
  signIn();
  const count = { n: 0 };
  server.use(http.post(`${BASE}/notice`, slow(count, moveOutFixture())));
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=move-out" });
  await userEvent.click(await screen.findByRole("button", { name: "Record notice" }));
  const dialog = screen.getByRole("dialog", { name: "Record notice" });
  await userEvent.selectOptions(within(dialog).getByLabelText("Given by"), "tenant");
  await userEvent.type(within(dialog).getByLabelText("Last day"), "2027-04-09");
  const form = within(dialog).getByLabelText("Last day").closest("form")!;
  fireEvent.submit(form);
  fireEvent.submit(form);
  await new Promise((r) => setTimeout(r, 300));
  expect(count.n).toBe(1);
});

test("a fast double click withdraws a notice once", async () => {
  signIn(moveOutFixture({ last_day: "2027-04-09", end_reason: "notice_given", open: true, notice: NOTICE, can_withdraw_notice: true }));
  const count = { n: 0 };
  server.use(http.post(`${BASE}/notice/withdraw`, slow(count, moveOutFixture())));
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=move-out" });
  await userEvent.click(await screen.findByRole("button", { name: "Withdraw notice" }));
  const dialog = screen.getByRole("dialog", { name: "Withdraw the notice" });
  await userEvent.type(within(dialog).getByLabelText("Reason"), "Changed their mind");
  const form = within(dialog).getByLabelText("Reason").closest("form")!;
  fireEvent.submit(form);
  fireEvent.submit(form);
  await new Promise((r) => setTimeout(r, 300));
  expect(count.n).toBe(1);
});

test("a fast double click saves the move-out details once", async () => {
  signIn(moveOutFixture({ last_day: "2027-04-09", end_reason: "notice_given", open: true, notice: NOTICE, can_edit: true }));
  const count = { n: 0 };
  server.use(http.put(`${BASE}/move-out`, slow(count, moveOutFixture())));
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=move-out" });
  await userEvent.click(await screen.findByRole("button", { name: "Edit move-out details" }));
  const dialog = screen.getByRole("dialog", { name: "Move-out details" });
  const form = dialog.querySelector("form")!;
  fireEvent.submit(form);
  fireEvent.submit(form);
  await new Promise((r) => setTimeout(r, 300));
  expect(count.n).toBe(1);
});

test("a fast double click gives a forwarding address once", async () => {
  signIn(moveOutFixture({ last_day: "2027-04-09", end_reason: "notice_given", open: true, notice: NOTICE, can_give_address: true }));
  const count = { n: 0 };
  server.use(http.put(`${BASE}/move-out/forwarding-address`, slow(count, moveOutFixture())));
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=move-out" });
  await userEvent.click(await screen.findByRole("button", { name: "Forwarding address" }));
  const dialog = screen.getByRole("dialog", { name: "Forwarding address" });
  const field = dialog.querySelector("textarea, input")!;
  await userEvent.type(field as HTMLElement, "1 New Street");
  const form = dialog.querySelector("form")!;
  fireEvent.submit(form);
  fireEvent.submit(form);
  await new Promise((r) => setTimeout(r, 300));
  expect(count.n).toBe(1);
});

test("a fast double click archives once", async () => {
  signIn(moveOutFixture({ tenancy_status: "ended", last_day: "2027-03-01", open: true, can_archive: true }), tenancyFixture({ status: "ended", can_archive: true }));
  const count = { n: 0 };
  server.use(http.post(`${BASE}/archive`, slow(count, tenancyFixture({ status: "ended" }))));
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=move-out" });
  await userEvent.click(await screen.findByRole("button", { name: "Archive tenancy" }));
  const dialog = screen.getByRole("dialog", { name: "Archive this tenancy?" });
  const button = within(dialog).getByRole("button", { name: "Archive" });
  fireEvent.click(button);
  fireEvent.click(button);
  await new Promise((r) => setTimeout(r, 300));
  expect(count.n).toBe(1);
});

test("a fast double click starts a renewal once", async () => {
  signIn();
  const count = { n: 0 };
  server.use(http.post(`${BASE}/renewal`, slow(count, tenancyFixture({ id: "t-next", status: "draft", renews_tenancy_id: "t-riverside" }))));
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=move-out" });
  const card = within(await screen.findByRole("region", { name: "Renewal" }));
  await userEvent.click(card.getByRole("button", { name: "Start a renewal" }));
  const dialog = screen.getByRole("dialog", { name: "Start a renewal" });
  const form = dialog.querySelector("form")!;
  fireEvent.submit(form);
  fireEvent.submit(form);
  await new Promise((r) => setTimeout(r, 300));
  expect(count.n).toBe(1);
});

test("a fast double click saves the renewal reminders once", async () => {
  signIn();
  const count = { n: 0 };
  server.use(http.put("*/api/v1/renewal-settings", slow(count, { enabled: true, lead_days: 60, updated_at: "2027-03-10T10:00:00Z" })));
  renderWithProviders(<AppRoutes />, { route: "/tenancies" });
  const card = within(await screen.findByRole("region", { name: "Renewal reminders" }));
  const form = (await card.findByLabelText("Days before the fixed term ends")).closest("form")!;
  fireEvent.submit(form);
  fireEvent.submit(form);
  await new Promise((r) => setTimeout(r, 300));
  expect(count.n).toBe(1);
});
