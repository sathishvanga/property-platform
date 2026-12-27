import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { meFixture, tenancyFixture, TENANCY_LIST, type Role } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

function signIn(tenancy = tenancyFixture(), role: Role = "agency_staff") {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))),
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: TENANCY_LIST, next_cursor: null })),
    http.get("*/api/v1/tenancies/t-riverside", () => HttpResponse.json(tenancy)),
  );
}

test("the managing side starts a renewal and lands on the new draft", async () => {
  signIn();
  const sent: Record<string, unknown>[] = [];
  server.use(
    http.post("*/api/v1/tenancies/t-riverside/renewal", async ({ request }) => {
      sent.push((await request.json()) as Record<string, unknown>);
      return HttpResponse.json(
        tenancyFixture({ id: "t-next", status: "draft", renews_tenancy_id: "t-riverside", start_date: "2027-12-01", can_renew: false }),
        { status: 201 },
      );
    }),
    http.get("*/api/v1/tenancies/t-next", () =>
      HttpResponse.json(tenancyFixture({ id: "t-next", status: "draft", renews_tenancy_id: "t-riverside", start_date: "2027-12-01", can_renew: false })),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=move-out" });
  const card = within(await screen.findByRole("region", { name: "Renewal" }));
  expect(card.getByText("Fixed term ends 30 Nov 2027")).toBeInTheDocument();
  expect(card.getByText("No decision recorded")).toBeInTheDocument();
  await userEvent.click(card.getByRole("button", { name: "Start a renewal" }));
  const dialog = screen.getByRole("dialog", { name: "Start a renewal" });
  expect(
    within(dialog).getByText(
      "The renewal is a new tenancy. Upload the agreement you will use for it; the tenant signs and uploads it back, as for any tenancy.",
    ),
  ).toBeInTheDocument();
  expect(within(dialog).getByLabelText("Start date")).toHaveValue("2027-12-01");
  expect(within(dialog).getByLabelText("Rent (£)")).toHaveValue("1850");
  await userEvent.clear(within(dialog).getByLabelText("Start date"));
  await userEvent.click(within(dialog).getByRole("button", { name: "Create the renewal draft" }));
  expect(within(dialog).getByText("Choose a start date")).toBeInTheDocument();
  expect(sent).toHaveLength(0);
  await userEvent.type(within(dialog).getByLabelText("Start date"), "2027-12-01");
  await userEvent.clear(within(dialog).getByLabelText("Rent (£)"));
  await userEvent.type(within(dialog).getByLabelText("Rent (£)"), "1900");
  await userEvent.click(within(dialog).getByRole("button", { name: "Create the renewal draft" }));
  expect(await screen.findByText("Renews an earlier tenancy.")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Open the tenancy it renews" })).toHaveAttribute("href", "/tenancies/t-riverside");
  expect(sent[0]).toMatchObject({ start_date: "2027-12-01", end_date: "2028-11-30", rent_pence: 190000, rent_frequency: "monthly" });
});

test("a renewal in progress links the draft and cannot be started twice", async () => {
  signIn(tenancyFixture({ renewal_state: "in_progress", renewal_tenancy_id: "t-next", can_renew: false }));
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=move-out" });
  const card = within(await screen.findByRole("region", { name: "Renewal" }));
  expect(card.getByText("Renewal in progress")).toBeInTheDocument();
  expect(card.getByRole("link", { name: "Open the renewal" })).toHaveAttribute("href", "/tenancies/t-next");
  expect(card.queryByRole("button", { name: "Start a renewal" })).not.toBeInTheDocument();
});

test("a landlord sees the renewal state without the button", async () => {
  signIn(tenancyFixture({ renewal_state: "ending", ended_on: "2027-05-31", can_manage: false, can_renew: false }), "landlord");
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=move-out" });
  const card = within(await screen.findByRole("region", { name: "Renewal" }));
  expect(card.getByText("Ending on 31 May 2027")).toBeInTheDocument();
  expect(card.queryByRole("button", { name: "Start a renewal" })).not.toBeInTheDocument();
});

test("the reminder settings save the lead time and check the range", async () => {
  signIn();
  const sent: Record<string, unknown>[] = [];
  server.use(
    http.put("*/api/v1/renewal-settings", async ({ request }) => {
      const body = (await request.json()) as Record<string, unknown>;
      sent.push(body);
      return HttpResponse.json({ ...body, updated_at: "2027-03-10T10:00:00Z" });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies" });
  const card = within(await screen.findByRole("region", { name: "Renewal reminders" }));
  const days = await card.findByLabelText("Days before the fixed term ends");
  expect(days).toHaveValue("60");
  await userEvent.clear(days);
  await userEvent.type(days, "200");
  await userEvent.click(card.getByRole("button", { name: "Save" }));
  expect(card.getByText("Choose between 14 and 180 days")).toBeInTheDocument();
  expect(sent).toHaveLength(0);
  await userEvent.clear(days);
  await userEvent.type(days, "90");
  await userEvent.click(card.getByRole("button", { name: "Save" }));
  expect(await screen.findByText("Renewal reminders saved")).toBeInTheDocument();
  expect(sent[0]).toEqual({ enabled: true, lead_days: 90 });
});

test("staff without move-out management see no reminder settings", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () =>
      HttpResponse.json(meFixture("agency_staff", { permissions: meFixture("agency_staff").permissions.filter((p) => p !== "move_out.manage") })),
    ),
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: TENANCY_LIST, next_cursor: null })),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies" });
  await screen.findByText(TENANCY_LIST[0].property_address);
  expect(screen.queryByRole("region", { name: "Renewal reminders" })).not.toBeInTheDocument();
});

test("a rolling tenancy with no fixed end date has no Renewal card", async () => {
  signIn(tenancyFixture({ end_date: null, renewal_state: "not_fixed_term", can_renew: false }));
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  await screen.findByRole("region", { name: "Rent" }).catch(() => screen.findAllByText("Active"));
  expect(screen.queryByRole("region", { name: "Renewal" })).not.toBeInTheDocument();
});

test("a renewal start less than 7 days after the current start is caught before sending", async () => {
  signIn(tenancyFixture({ start_date: "2027-11-01", end_date: "2027-11-30" }));
  const sent: unknown[] = [];
  server.use(http.post("*/api/v1/tenancies/t-riverside/renewal", () => {
    sent.push(1);
    return HttpResponse.json(tenancyFixture(), { status: 201 });
  }));
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=move-out" });
  const card = within(await screen.findByRole("region", { name: "Renewal" }));
  await userEvent.click(card.getByRole("button", { name: "Start a renewal" }));
  const dialog = screen.getByRole("dialog", { name: "Start a renewal" });
  await userEvent.clear(within(dialog).getByLabelText("Start date"));
  await userEvent.type(within(dialog).getByLabelText("Start date"), "2027-11-07");
  await userEvent.click(within(dialog).getByRole("button", { name: "Create the renewal draft" }));
  expect(within(dialog).getByText("The renewal must start at least 7 days after the current tenancy started")).toBeInTheDocument();
  expect(sent).toHaveLength(0);
});
