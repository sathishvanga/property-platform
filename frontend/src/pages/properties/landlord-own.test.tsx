import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { ALDER, listingFixture, meFixture, PROPERTY_LIST, propertyFixture } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

// Spec 2026-12-15: a landlord in an agency adds and edits their own properties and runs their
// listings. Landlords lack staff.view, so no landlord screen may call GET /members.
let membersCalls = 0;
afterEach(() => expect(membersCalls).toBe(0));

function signInAsLandlord(me = meFixture("landlord")) {
  membersCalls = 0;
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(me)),
    http.get("*/api/v1/properties", () => HttpResponse.json({ items: PROPERTY_LIST, next_cursor: null })),
    http.get("*/api/v1/properties/p-riverside", () => HttpResponse.json(propertyFixture({ can_manage: false }))),
    http.get("*/api/v1/properties/p-alder", () => HttpResponse.json({ ...ALDER, can_manage: false })),
    http.get("*/api/v1/members", () => {
      membersCalls += 1;
      return HttpResponse.json({ type: "forbidden", title: "You don't have permission", status: 403 }, { status: 403 });
    }),
  );
}

test("the landlord sidebar has Listings after My properties", async () => {
  signInAsLandlord();
  renderWithProviders(<AppRoutes />, { route: "/home" });
  const main = await screen.findByRole("navigation", { name: "Main" });
  expect(within(main).getAllByRole("link").map((a) => a.textContent)).toEqual([
    "Dashboard", "Messages", "My properties", "Listings", "Applications", "Agreements", "Finance", "Issues", "Inspections", "Complaints", "Activity", "Profile",
  ]);
});

test("a co-owner in a private landlord's workspace gets no Listings item", async () => {
  const base = meFixture("landlord");
  signInAsLandlord({
    ...base,
    memberships: base.memberships.map((m) => ({ ...m, agency_kind: "self_managed" as const })),
    permissions: base.permissions.filter((p) => !p.endsWith(".manage_own")),
  });
  renderWithProviders(<AppRoutes />, { route: "/home" });
  const main = await screen.findByRole("navigation", { name: "Main" });
  expect(within(main).queryByRole("link", { name: "Listings" })).toBeNull();
});

test("the add form hides the landlord and approval fields and sends the landlord as decider", async () => {
  signInAsLandlord();
  let body: Record<string, unknown> = {};
  server.use(
    http.post("*/api/v1/properties", async ({ request }) => {
      body = (await request.json()) as Record<string, unknown>;
      return HttpResponse.json(propertyFixture({ id: "p-new", address_line1: "7 Mill Lane", can_manage: false }), { status: 201 });
    }),
    http.get("*/api/v1/properties/p-new", () =>
      HttpResponse.json(propertyFixture({ id: "p-new", address_line1: "7 Mill Lane", can_manage: false })),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/new" });
  await screen.findByRole("heading", { level: 1, name: "Add property" });
  expect(screen.getByText("You will be this property's landlord and decide its applications.")).toBeInTheDocument();
  expect(screen.queryByLabelText("How to add the landlord")).toBeNull();
  expect(screen.queryByLabelText("Who decides applications")).toBeNull();
  expect(screen.queryByRole("region", { name: "Landlord and applications" })).toBeNull();
  expect(screen.getByLabelText("Your reference (optional)")).toHaveAccessibleDescription("Your agency's own reference for this property.");
  await userEvent.type(screen.getByLabelText("Address line 1"), "7 Mill Lane");
  await userEvent.type(screen.getByLabelText("Town or city"), "York");
  await userEvent.type(screen.getByLabelText("Postcode"), "yo1 7aa");
  await userEvent.click(screen.getByRole("button", { name: "Add property" }));
  expect(await screen.findByRole("heading", { level: 1, name: "7 Mill Lane" })).toBeInTheDocument();
  expect(body).toMatchObject({ address_line1: "7 Mill Lane", town: "York", postcode: "YO1 7AA", landlord: null, approval_authority: "landlord" });
});

test("on their own property a landlord sees Edit and the listing card, but no archive or landlord controls", async () => {
  signInAsLandlord();
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside?section=letting" });
  expect(await screen.findByRole("link", { name: "Edit" })).toHaveAttribute("href", "/properties/p-riverside/edit");
  const card = await screen.findByRole("region", { name: "Listing" });
  expect(await within(card).findByRole("link", { name: "Create listing" })).toHaveAttribute("href", "/properties/p-riverside/listing");
  for (const name of ["Archive", "Add landlord"]) {
    expect(screen.queryByRole("button", { name })).toBeNull();
  }
});

test("a landlord opens the edit form for their property", async () => {
  signInAsLandlord();
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside/edit" });
  expect(await screen.findByRole("heading", { level: 1, name: "Edit property" })).toBeInTheDocument();
  expect(screen.getByLabelText("Address line 1")).toHaveValue("24 Riverside Apartments");
});

test("a landlord opens the listing editor and the listings page", async () => {
  signInAsLandlord();
  server.use(
    http.get("*/api/v1/listings", ({ request }) => {
      const propertyId = new URL(request.url).searchParams.get("property_id");
      return HttpResponse.json({ items: propertyId === "p-alder" ? [] : [listingFixture()], next_cursor: null });
    }),
  );
  const first = renderWithProviders(<AppRoutes />, { route: "/properties/p-alder/listing" });
  expect(await screen.findByRole("heading", { level: 1, name: "Listing" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Create draft listing" })).toBeInTheDocument();
  first.unmount();
  renderWithProviders(<AppRoutes />, { route: "/listings" });
  expect(await screen.findByRole("heading", { level: 1, name: "Listings" })).toBeInTheDocument();
  expect(await screen.findByRole("link", { name: /Bright two-bed flat near the river/ })).toHaveAttribute("href", "/properties/p-alder/listing");
});
