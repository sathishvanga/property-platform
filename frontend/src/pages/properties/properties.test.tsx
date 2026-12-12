import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { meFixture, PROPERTY_LIST, propertyFixture, type Role } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

function signIn(role: Role) {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))));
}

function listReturns(items = PROPERTY_LIST, next_cursor: string | null = null) {
  const seen: URLSearchParams[] = [];
  server.use(
    http.get("*/api/v1/properties", ({ request }) => {
      seen.push(new URL(request.url).searchParams);
      return HttpResponse.json({ items, next_cursor });
    }),
  );
  return seen;
}

test("agency sees the prototype property list", async () => {
  signIn("agency_admin");
  listReturns();
  renderWithProviders(<AppRoutes />, { route: "/properties" });
  expect(await screen.findByRole("heading", { level: 1, name: "Properties" })).toBeInTheDocument();
  const occupied = await screen.findByRole("link", { name: /24 Riverside Apartments/ });
  expect(occupied).toHaveAttribute("href", "/properties/p-riverside");
  expect(within(occupied).getByText("London E14 2AB")).toBeInTheDocument();
  expect(within(occupied).getByText("£1,850 / month · Sarah Williams")).toBeInTheDocument();
  expect(within(occupied).getByText("Occupied")).toBeInTheDocument();
  const vacant = screen.getByRole("link", { name: /15 Alder Court/ });
  expect(within(vacant).getByText("No tenant")).toBeInTheDocument();
  expect(within(vacant).getByText("Vacant")).toBeInTheDocument();
  expect(screen.getByText("2 shown")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Add property" })).toHaveAttribute("href", "/properties/new");
});

test("search, occupancy and archived filters are sent to the API", async () => {
  signIn("agency_staff");
  const seen = listReturns();
  renderWithProviders(<AppRoutes />, { route: "/properties" });
  await screen.findByRole("link", { name: /24 Riverside Apartments/ });
  await userEvent.type(screen.getByLabelText("Search properties"), "alder");
  await waitFor(() => expect(seen.at(-1)?.get("q")).toBe("alder"));
  await userEvent.selectOptions(screen.getByLabelText("Occupancy"), "vacant");
  await waitFor(() => expect(seen.at(-1)?.get("occupancy")).toBe("vacant"));
  await userEvent.click(screen.getByLabelText("Show archived only"));
  await waitFor(() => expect(seen.at(-1)?.get("archived")).toBe("true"));
  expect(seen[0].get("q")).toBeNull();
  expect(seen[0].get("archived")).toBeNull();
});

test("landlord sees My properties without management controls", async () => {
  signIn("landlord");
  listReturns([PROPERTY_LIST[0]]);
  renderWithProviders(<AppRoutes />, { route: "/properties" });
  expect(await screen.findByRole("heading", { level: 1, name: "My properties" })).toBeInTheDocument();
  expect(await screen.findByText("1 shown")).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "Add property" })).toBeNull();
  expect(screen.queryByLabelText("Show archived only")).toBeNull();
});

test("tenants cannot open the properties page", async () => {
  signIn("tenant");
  renderWithProviders(<AppRoutes />, { route: "/properties" });
  expect(await screen.findByRole("heading", { name: "You don't have access to this page" })).toBeInTheDocument();
});

test("load more fetches the next page", async () => {
  signIn("agency_admin");
  const cursors: (string | null)[] = [];
  server.use(
    http.get("*/api/v1/properties", ({ request }) => {
      const cursor = new URL(request.url).searchParams.get("cursor");
      cursors.push(cursor);
      return HttpResponse.json(cursor ? { items: [PROPERTY_LIST[1]], next_cursor: null } : { items: [PROPERTY_LIST[0]], next_cursor: "c2" });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties" });
  await screen.findByRole("link", { name: /24 Riverside Apartments/ });
  await userEvent.click(screen.getByRole("button", { name: "Load more" }));
  expect(await screen.findByRole("link", { name: /15 Alder Court/ })).toBeInTheDocument();
  expect(cursors).toEqual([null, "c2"]);
});

test("empty list explains what to do", async () => {
  signIn("agency_admin");
  listReturns([]);
  renderWithProviders(<AppRoutes />, { route: "/properties" });
  expect(await screen.findByText("No properties yet")).toBeInTheDocument();
});

test("agency sees property details, current tenancy and landlords", async () => {
  signIn("agency_admin");
  server.use(http.get("*/api/v1/properties/p-riverside", () => HttpResponse.json(propertyFixture())));
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  expect(await screen.findByRole("heading", { level: 1, name: "24 Riverside Apartments" })).toBeInTheDocument();
  const details = screen.getByRole("region", { name: "Property details" });
  expect(within(details).getByText("RIV-24")).toBeInTheDocument();
  expect(within(details).getByText("Flat")).toBeInTheDocument();
  expect(within(details).getByText("England")).toBeInTheDocument();
  expect(within(details).getByText("Landlord decides applications")).toBeInTheDocument();
  const tenancy = screen.getByRole("region", { name: "Current tenancy" });
  expect(within(tenancy).getByText("£1,850 / month")).toBeInTheDocument();
  expect(within(tenancy).getByText("01 Dec 2026 to 30 Nov 2027")).toBeInTheDocument();
  expect(within(tenancy).getByText("Sarah Williams")).toBeInTheDocument();
  expect(within(tenancy).getByRole("link", { name: "View tenancy" })).toHaveAttribute("href", "/tenancies/t-riverside");
  const landlords = screen.getByRole("region", { name: "Landlords" });
  expect(within(landlords).getByText("James Anderson")).toBeInTheDocument();
  expect(within(landlords).getByText("Primary")).toBeInTheDocument();
  expect(screen.queryByRole("switch")).toBeNull();
});

test("vacant property shows no current tenancy", async () => {
  signIn("agency_admin");
  server.use(
    http.get("*/api/v1/properties/p-alder", () =>
      HttpResponse.json(propertyFixture({ id: "p-alder", address_line1: "15 Alder Court", occupancy: "vacant", current_tenancy: null })),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-alder" });
  const tenancy = await screen.findByRole("region", { name: "Current tenancy" });
  expect(within(tenancy).getByText("No current tenancy.")).toBeInTheDocument();
  expect(screen.getByText("Vacant")).toBeInTheDocument();
});

test("landlord toggles approval authority", async () => {
  signIn("landlord");
  let body: unknown = null;
  let authority: "landlord" | "agency" = "landlord";
  server.use(
    http.get("*/api/v1/properties/p-riverside", () =>
      HttpResponse.json(propertyFixture({ can_manage: false, can_set_approval: true, approval_authority: authority })),
    ),
    http.put("*/api/v1/properties/p-riverside/approval-authority", async ({ request }) => {
      body = await request.json();
      authority = "agency";
      return HttpResponse.json(propertyFixture({ can_manage: false, can_set_approval: true, approval_authority: "agency" }));
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  const toggle = await screen.findByRole("switch", { name: "Let the agency decide applications" });
  expect(toggle).toHaveAttribute("aria-checked", "false");
  expect(screen.queryByRole("link", { name: "View tenancy" })).toBeNull();
  await userEvent.click(toggle);
  expect(body).toEqual({ approval_authority: "agency" });
  expect(await screen.findByRole("status")).toHaveTextContent("Approval authority updated");
  await waitFor(() => expect(screen.getByRole("switch", { name: "Let the agency decide applications" })).toHaveAttribute("aria-checked", "true"));
});

test("unknown property shows not found", async () => {
  signIn("landlord");
  server.use(
    http.get("*/api/v1/properties/nope", () =>
      HttpResponse.json({ type: "not-found", title: "Not found", status: 404 }, { status: 404 }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/nope" });
  expect(await screen.findByText("Property not found")).toBeInTheDocument();
});
