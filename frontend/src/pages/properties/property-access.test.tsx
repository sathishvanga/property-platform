import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { meFixture, propertyAccessFixture, propertyFixture, type Role } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

const REGION = "Who can access this property";

function setup(role: Role, access?: () => Response) {
  const calls = { access: 0 };
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))),
    http.get("*/api/v1/properties/p-riverside", () => HttpResponse.json(propertyFixture({ can_manage: false }))),
    http.get("*/api/v1/properties/p-riverside/access", () => {
      calls.access += 1;
      return access ? access() : HttpResponse.json(propertyAccessFixture());
    }),
  );
  return calls;
}

test("a landlord under an agency sees the agency, since when, and who can open the property", async () => {
  setup("landlord");
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  const card = await screen.findByRole("region", { name: REGION });
  expect(await within(card).findByText("Prime Property Management")).toBeInTheDocument();
  expect(within(card).getByText("14 Mar 2026")).toBeInTheDocument();
  const rows = within(card).getAllByRole("listitem").map((li) => li.textContent);
  expect(rows).toEqual(["Emma CarterAgency admin", "Liam PatelAgency staff"]);
  expect(card.textContent).not.toMatch(/@/);
});

test("the card shows a loading line first", async () => {
  setup("landlord");
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  const card = await screen.findByRole("region", { name: REGION });
  expect(within(card).getByText("Loading who can access this property")).toBeInTheDocument();
  await within(card).findByText("Prime Property Management");
});

test("an agency with no active members says so", async () => {
  setup("landlord", () => HttpResponse.json(propertyAccessFixture({ members: [] })));
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  const card = await screen.findByRole("region", { name: REGION });
  expect(await within(card).findByText("No one at the agency can open it at the moment.")).toBeInTheDocument();
});

test("a 404 hides the card without retrying", async () => {
  const calls = setup("landlord", () => HttpResponse.json({ type: "not-found", title: "Not found", status: 404 }, { status: 404 }));
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  expect(await screen.findByRole("region", { name: "Landlords" })).toBeInTheDocument();
  await waitFor(() => expect(calls.access).toBe(1));
  await waitFor(() => expect(screen.queryByRole("region", { name: REGION })).toBeNull());
  // Let the other cards finish loading so no update lands after the test ends.
  await waitFor(() => expect(screen.queryByText("Loading tenancies")).toBeNull());
});

test("other errors are retried once, then shown in the card", async () => {
  const calls = setup("landlord", () => new HttpResponse(null, { status: 500 }));
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  const card = await screen.findByRole("region", { name: REGION });
  // The card's own retry rule (one retry, TanStack's default 1 s delay) applies even in tests.
  expect(await within(card).findByRole("alert", {}, { timeout: 3000 })).toHaveTextContent("Couldn't load who can access this property.");
  expect(calls.access).toBe(2);
});

test.each<Role>(["agency_admin", "agency_staff", "owner_landlord"])("%s does not see the card or call the endpoint", async (role) => {
  const calls = setup(role);
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  expect(await screen.findByRole("region", { name: "Landlords" })).toBeInTheDocument();
  expect(screen.queryByRole("region", { name: REGION })).toBeNull();
  expect(calls.access).toBe(0);
});

test("a co-owner (landlord) in a self-managed workspace does not see the card", async () => {
  const coOwner = meFixture("landlord");
  coOwner.memberships = [{ ...coOwner.memberships[0], agency_kind: "self_managed", agency_name: "My properties" }];
  const calls = setup("landlord");
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(coOwner)));
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  expect(await screen.findByRole("region", { name: "Landlords" })).toBeInTheDocument();
  expect(screen.queryByRole("region", { name: REGION })).toBeNull();
  expect(calls.access).toBe(0);
});
