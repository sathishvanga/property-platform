import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { MEMBERS, meFixture, propertyFixture, TENANCY_LIST, tenancyFixture, type Role, type Schemas } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

const SCHEDULED = { ended_on: "2027-06-30", end_reason: "notice_given" } as const;

function signIn(role: Role) {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))),
    http.get("*/api/v1/members", () => HttpResponse.json({ items: MEMBERS, next_cursor: null })),
  );
}

function tenancyReturns(initial: Schemas["TenancyOut"]) {
  const state = { t: initial };
  server.use(http.get(`*/api/v1/tenancies/${initial.id}`, () => HttpResponse.json(state.t)));
  return state;
}

const details = () => screen.findByRole("region", { name: "Tenancy details" });

test("a last day after today schedules the end and the tenancy stays active", async () => {
  signIn("agency_staff");
  const state = tenancyReturns(tenancyFixture());
  server.use(
    http.post("*/api/v1/tenancies/t-riverside/end", () => {
      state.t = tenancyFixture(SCHEDULED);
      return HttpResponse.json(state.t);
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=move-out" });
  await userEvent.click(await screen.findByRole("button", { name: "End tenancy" }));
  const dialog = screen.getByRole("dialog", { name: "End this tenancy?" });
  fireEvent.change(within(dialog).getByLabelText("Last day of the tenancy"), { target: { value: "2027-06-30" } });
  await userEvent.selectOptions(within(dialog).getByLabelText("Reason"), "notice_given");
  await userEvent.click(within(dialog).getByRole("button", { name: "End tenancy" }));
  await vi.waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("Tenancy will end on 30 Jun 2027"));
  const card = await screen.findByRole("region", { name: "Scheduled end" });
  expect(within(card).getByText(/Ends on 30 Jun 2027/)).toBeInTheDocument();
  await userEvent.click(within(screen.getByRole("navigation", { name: "Tenancy sections" })).getByRole("link", { name: "Overview" }));
  expect(within(await details()).getByText("Ends on")).toBeInTheDocument();
  expect(within(await details()).queryByText("Ended on")).toBeNull();
  expect(screen.getByLabelText("Notice period (days)")).toBeInTheDocument();
});

test("the scheduled last day can be changed", async () => {
  signIn("agency_staff");
  const state = tenancyReturns(tenancyFixture(SCHEDULED));
  let body: unknown = null;
  server.use(
    http.post("*/api/v1/tenancies/t-riverside/end", async ({ request }) => {
      body = await request.json();
      state.t = tenancyFixture({ ...SCHEDULED, ended_on: "2027-07-31" });
      return HttpResponse.json(state.t);
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=move-out" });
  await userEvent.click(await screen.findByRole("button", { name: "Change the last day" }));
  const dialog = screen.getByRole("dialog", { name: "Change the last day" });
  const day = within(dialog).getByLabelText("Last day of the tenancy");
  expect(day).toHaveValue("2027-06-30");
  expect(within(dialog).getByLabelText("Reason")).toHaveValue("notice_given");
  fireEvent.change(day, { target: { value: "2027-07-31" } });
  await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
  await vi.waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("Tenancy will end on 31 Jul 2027"));
  expect(body).toEqual({ ended_on: "2027-07-31", end_reason: "notice_given" });
});

test("the scheduled end can be cancelled, and a refusal is shown", async () => {
  signIn("agency_staff");
  const state = tenancyReturns(tenancyFixture(SCHEDULED));
  let refuse = true;
  server.use(
    http.delete("*/api/v1/tenancies/t-riverside/end", () => {
      if (refuse) {
        refuse = false;
        return HttpResponse.json({ type: "about:blank", title: "Conflict", status: 409, detail: "The end cannot be cancelled: another tenancy on this property starts after it" }, { status: 409 });
      }
      state.t = tenancyFixture();
      return HttpResponse.json(state.t);
    }),
  );
  const { queryClient } = renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=move-out" });
  const rentSummary = ["rent", "summary"];
  queryClient.setQueryData(rentSummary, {});
  await userEvent.click(await screen.findByRole("button", { name: "Cancel the scheduled end" }));
  const dialog = screen.getByRole("dialog", { name: "Cancel the scheduled end?" });
  await userEvent.click(within(dialog).getByRole("button", { name: "Cancel the end" }));
  expect(await within(dialog).findByText(/another tenancy on this property starts after it/)).toBeInTheDocument();
  await userEvent.click(within(dialog).getByRole("button", { name: "Cancel the end" }));
  await vi.waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("Scheduled end cancelled"));
  expect(await screen.findByRole("button", { name: "End tenancy" })).toBeInTheDocument();
  await vi.waitFor(() => expect(queryClient.getQueryState(rentSummary)?.isInvalidated).toBe(true));
});

test("landlords see the last day but cannot change it", async () => {
  signIn("landlord");
  tenancyReturns(tenancyFixture({ ...SCHEDULED, can_manage: false }));
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  expect(within(await details()).getByText("30 Jun 2027")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Change the last day" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Cancel the scheduled end" })).toBeNull();
});

test("the tenant sees when the tenancy ends", async () => {
  signIn("tenant");
  server.use(
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: TENANCY_LIST, next_cursor: null })),
    http.get("*/api/v1/tenancies/t-riverside", () => HttpResponse.json(tenancyFixture({ ...SCHEDULED, can_manage: false }))),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancy" });
  const card = await details();
  expect(within(card).getByText("Ends on")).toBeInTheDocument();
  expect(within(card).getByText("30 Jun 2027")).toBeInTheDocument();
});

test("the property page shows the scheduled last day", async () => {
  signIn("agency_admin");
  const property = propertyFixture();
  server.use(
    http.get(`*/api/v1/properties/${property.id}`, () =>
      HttpResponse.json({ ...property, current_tenancy: { ...property.current_tenancy!, ended_on: "2027-06-30" } }),
    ),
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: [{ ...TENANCY_LIST[0], ended_on: "2027-06-30" }], next_cursor: null })),
  );
  renderWithProviders(<AppRoutes />, { route: `/properties/${property.id}` });
  const current = await screen.findByRole("region", { name: "Current tenancy" });
  expect(within(current).getByText("Ends on")).toBeInTheDocument();
  expect(within(current).getByText("30 Jun 2027")).toBeInTheDocument();
  await userEvent.click(within(screen.getByRole("navigation", { name: "Property sections" })).getByRole("link", { name: "Tenancies" }));
  const list = await screen.findByRole("region", { name: "Tenancies" });
  expect(await within(list).findByText("Ends on 30 Jun 2027")).toBeInTheDocument();
});

test("the tenancies list shows the scheduled last day", async () => {
  signIn("agency_admin");
  server.use(http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: [{ ...TENANCY_LIST[0], ended_on: "2027-06-30" }], next_cursor: null })));
  renderWithProviders(<AppRoutes />, { route: "/tenancies" });
  expect(await screen.findByText(/Ends on 30 Jun 2027/)).toBeInTheDocument();
});

test("O2: a periodic tenancy with a scheduled end shows that day, never periodic", async () => {
  const periodic = tenancyFixture({ ...SCHEDULED, end_date: null });
  signIn("agency_staff");
  tenancyReturns(periodic);
  const first = renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  const box = await details();
  expect(within(box).getByText("Ends on")).toBeInTheDocument();
  expect(within(box).getByText("30 Jun 2027")).toBeInTheDocument();
  expect(within(box).queryByText("Periodic (no fixed end)")).toBeNull();
  expect(await screen.findByText(/to 30 Jun 2027/)).toBeInTheDocument();
  expect(document.body.textContent).not.toMatch(/periodic/i);
  first.unmount();

  signIn("tenant");
  server.use(http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: TENANCY_LIST, next_cursor: null })));
  const second = renderWithProviders(<AppRoutes />, { route: "/tenancy" });
  const mine = await details();
  expect(within(mine).getByText("Ends on")).toBeInTheDocument();
  expect(within(mine).queryByText("Periodic (no fixed end)")).toBeNull();
  expect(await screen.findByText("01 Dec 2026 to 30 Jun 2027")).toBeInTheDocument();
  second.unmount();

  signIn("agency_staff");
  const property = propertyFixture();
  server.use(
    http.get("*/api/v1/properties/p-riverside", () =>
      HttpResponse.json({ ...property, current_tenancy: { ...property.current_tenancy!, end_date: null, ended_on: "2027-06-30" } }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  const current = await screen.findByRole("region", { name: "Current tenancy" });
  expect(within(current).getByText("01 Dec 2026 to 30 Jun 2027")).toBeInTheDocument();
  expect(within(current).getByText("Ends on")).toBeInTheDocument();
  expect(current.textContent).not.toMatch(/periodic/i);
});
