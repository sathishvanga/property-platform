import { act, screen, within } from "@testing-library/react";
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
        return HttpResponse.json({ items: [rentRowFixture({ id: "t-3", address: "3 Oak Lane, London N1 1AA", tracked: false, next_due_on: null, next_due_pence: null, balance_pence: null, arrears_pence: null })], next_cursor: null });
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
  // Balance and next due are separate lines, so neither is cut off on a narrow screen.
  expect(within(first).getByText("Balance £925")).toBeInTheDocument();
  expect(within(first).getByText("Next due £400 on 01 Apr 2027")).toBeInTheDocument();
  expect(within(first).getByText("£925 in arrears")).toBeInTheDocument();
  expect(within(screen.getByRole("link", { name: /9 Birch Road/ })).getByText("£50 paid ahead")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Load more" }));
  const third = await screen.findByRole("link", { name: /3 Oak Lane/ });
  expect(within(third).getByText("Rent not tracked")).toBeInTheDocument();
  expect(third).toHaveAttribute("href", "/tenancies/t-3/rent");

  const figures = screen.getByRole("region", { name: "Rent this month" });
  expect(within(figures).getByText("£55,500")).toBeInTheDocument();
  expect(within(figures).getByText("30 active tenancies are tracked. 2 active tenancies are not tracked. The figures include tenancies that have ended.")).toBeInTheDocument();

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
  let asked = 0;
  server.use(
    http.get("*/api/v1/rent", () => {
      asked += 1;
      return HttpResponse.json({ items: [], next_cursor: null });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/rent" });
  expect(await screen.findByRole("heading", { name: "You don't have access to this page" })).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "Rent" })).not.toBeInTheDocument();
  expect(screen.queryByRole("region", { name: "Rent this month" })).not.toBeInTheDocument();
  expect(asked).toBe(0);
});

test("with no active tenancy tracked, the figures are still explained", async () => {
  signIn("agency_staff");
  server.use(http.get("*/api/v1/rent/summary", () => HttpResponse.json({ ...SUMMARY, tracked: 0, untracked: 1 })));
  renderWithProviders(<AppRoutes />, { route: "/home" });
  const card = await screen.findByRole("region", { name: "Rent this month" });
  expect(
    await within(card).findByText("0 active tenancies are tracked. 1 active tenancy is not tracked. The figures include tenancies that have ended."),
  ).toBeInTheDocument();
  expect(screen.queryByText(/rent[^.]*next releases/i)).not.toBeInTheDocument();
});

test("a failed background refetch keeps the figures and shows the error beside them", async () => {
  signIn("agency_staff");
  let fail = false;
  server.use(
    http.get("*/api/v1/rent/summary", () =>
      fail
        ? HttpResponse.json({ type: "about:blank", title: "Error", status: 500, detail: "Server error" }, { status: 500 })
        : HttpResponse.json(SUMMARY),
    ),
  );
  const { queryClient } = renderWithProviders(<AppRoutes />, { route: "/home" });
  const card = await screen.findByRole("region", { name: "Rent this month" });
  expect(await within(card).findByText("£37,000")).toBeInTheDocument();
  fail = true;
  await act(() => queryClient.invalidateQueries({ queryKey: ["rent", "summary"] }));
  expect(await within(card).findByRole("alert")).toHaveTextContent("Server error");
  expect(within(card).getByText("£37,000")).toBeInTheDocument();
  fail = false;
  await userEvent.click(within(card).getByRole("button", { name: "Retry" }));
  await vi.waitFor(() => expect(within(card).queryByRole("alert")).not.toBeInTheDocument());
});

test("a failed Load more keeps the rows already shown and can be tried again", async () => {
  signIn("agency_staff");
  let fail = true;
  server.use(
    http.get("*/api/v1/rent/summary", () => HttpResponse.json(SUMMARY)),
    http.get("*/api/v1/rent", ({ request }) => {
      if (!new URL(request.url).searchParams.get("cursor")) return HttpResponse.json({ items: [rentRowFixture()], next_cursor: "c-2" });
      if (fail) return HttpResponse.json({ type: "about:blank", title: "Error", status: 500, detail: "Server error" }, { status: 500 });
      return HttpResponse.json({ items: [rentRowFixture({ id: "t-2", address: "9 Birch Road, London E2 7QR" })], next_cursor: null });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/rent" });
  await userEvent.click(await screen.findByRole("button", { name: "Load more" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Server error");
  expect(screen.getByRole("link", { name: /12 Elm Street/ })).toBeInTheDocument();
  fail = false;
  await userEvent.click(screen.getByRole("button", { name: "Load more" }));
  expect(await screen.findByRole("link", { name: /9 Birch Road/ })).toBeInTheDocument();
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
});
