import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { meFixture, rentAccountFixture, TENANCY_LIST } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

function asTenant(items: typeof TENANCY_LIST) {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("tenant"))),
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items, next_cursor: null })),
    http.get("*/api/v1/tenancies/:id/rent", ({ params }) =>
      HttpResponse.json(rentAccountFixture({ tenancy_id: String(params.id), can_record: false, can_set_up: false, can_change_setup: false, can_pause: false })),
    ),
  );
}

test("a tenant's Payments shows their rent", async () => {
  asTenant(TENANCY_LIST.slice(0, 1));
  renderWithProviders(<AppRoutes />, { route: "/payments" });
  expect(await screen.findByRole("heading", { level: 1, name: "Payments" })).toBeInTheDocument();
  expect(await screen.findByRole("region", { name: "Summary" })).toBeInTheDocument();
  expect(screen.getByRole("region", { name: "Ledger" })).toBeInTheDocument();
  expect(screen.queryByText("Coming soon")).toBeNull();
});

test("a tenant with two tenancies chooses which rent to see", async () => {
  const first = TENANCY_LIST[0];
  asTenant([first, { ...first, id: "t-second", property_address: "2 Second Street, Leeds LS1 1AA", start_date: "2099-01-01" }]);
  renderWithProviders(<AppRoutes />, { route: "/payments" });
  await userEvent.selectOptions(await screen.findByLabelText("Tenancy"), "t-second");
  expect(await screen.findByRole("region", { name: "Summary" })).toBeInTheDocument();
  expect(screen.getByLabelText("Tenancy")).toHaveValue("t-second");
});

test("?tenancy= opens that tenancy's rent when the tenant is on it, and is ignored otherwise", async () => {
  const first = TENANCY_LIST[0];
  const two = [first, { ...first, id: "t-second", property_address: "2 Second Street, Leeds LS1 1AA" }];
  asTenant(two);
  const { unmount } = renderWithProviders(<AppRoutes />, { route: "/payments?tenancy=t-second" });
  expect(await screen.findByLabelText("Tenancy")).toHaveValue("t-second");
  unmount();
  asTenant(two);
  renderWithProviders(<AppRoutes />, { route: "/payments?tenancy=t-someone-else" });
  expect(await screen.findByLabelText("Tenancy")).toHaveValue("t-riverside");
});

test("a tenant without an active tenancy is told so", async () => {
  asTenant([]);
  renderWithProviders(<AppRoutes />, { route: "/payments" });
  expect(await screen.findByText("You don't have a current tenancy")).toBeInTheDocument();
});
