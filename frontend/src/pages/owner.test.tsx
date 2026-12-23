import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { homePath, roleGroup } from "@/layout/nav";
import { AppRoutes } from "@/routes";
import {
  LANDLORD_JAMES, PROPERTY_LIST, applicationFixture, TENANCY_LIST, listingFixture, meFixture, peoplePage, peopleRow, personFixture, propertyFixture, tenancyFixture, membershipFixture,
} from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

const OWNER_TENANT = peopleRow({ membership_id: "m-sarah", user_id: "u-sarah", full_name: "Sarah Williams", email: "sarah@example.test", role: "tenant", tenancies: 1 });

// Owners lack staff.view, so GET /members would answer 403: no owner screen may call it.
let membersCalls = 0;
afterEach(() => expect(membersCalls).toBe(0));

function signInAsOwner() {
  membersCalls = 0;
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("owner_landlord"))),
    http.get("*/api/v1/properties", () => HttpResponse.json({ items: PROPERTY_LIST, next_cursor: null })),
    http.get("*/api/v1/properties/p-riverside", () => HttpResponse.json(propertyFixture())),
    http.get("*/api/v1/applications/a-amelia", () => HttpResponse.json(applicationFixture())),
    http.get("*/api/v1/members", () => {
      membersCalls += 1;
      return HttpResponse.json({ type: "forbidden", title: "You don't have permission", status: 403 }, { status: 403 });
    }),
    http.get("*/api/v1/people", ({ request }) =>
      HttpResponse.json(peoplePage(new URL(request.url).searchParams.get("group") === "tenants" ? [OWNER_TENANT] : [])),
    ),
  );
}

test("owners get their own navigation, without Team", async () => {
  signInAsOwner();
  renderWithProviders(<AppRoutes />, { route: "/" });
  expect(await screen.findByRole("heading", { level: 1, name: /Emma/ })).toBeInTheDocument();
  const main = screen.getByRole("navigation", { name: "Main" });
  expect(within(main).getAllByRole("link").map((a) => a.textContent)).toEqual([
    "Dashboard", "Properties", "Listings", "Applications", "Viewings", "Tenancies", "Rent", "Finance", "Agreements", "Inspections", "Issues", "Complaints", "Messages", "People", "Activity", "Get started", "Workspace settings", "Profile",
  ]);
  const tabs = screen.getByRole("navigation", { name: "Tabs" });
  expect(within(tabs).getAllByRole("link").map((a) => a.textContent)).toEqual(["Home", "Properties", "Applications", "Tenancies", "Profile"]);
  expect(screen.getByText("Owner")).toBeInTheDocument();
  expect(roleGroup("owner_landlord")).toBe("owner");
  expect(homePath("owner")).toBe("/home");
});

test.each(["/home", "/profile", "/team", "/people", "/people?tab=tenants", "/get-started", "/listings", "/tenancies", "/applications", "/properties/new", "/properties/p-riverside", "/applications/a-amelia"])("owner copy on %s never says agency", async (route) => {
  signInAsOwner();
  renderWithProviders(<AppRoutes />, { route });
  await screen.findByRole("navigation", { name: "Main" });
  await screen.findByRole("heading", { level: 1 });
  expect(document.body.textContent).not.toMatch(/agency/i);
});

test("the old Team address opens People for an owner, and the profile links to People, never Team", async () => {
  signInAsOwner();
  const first = renderWithProviders(<AppRoutes />, { route: "/team" });
  expect(await screen.findByRole("heading", { level: 1, name: "People" })).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "Team" })).toBeNull();
  first.unmount();
  renderWithProviders(<AppRoutes />, { route: "/profile" });
  await screen.findByRole("button", { name: "Log out" });
  expect(screen.queryByRole("button", { name: /Team/ })).toBeNull();
  await userEvent.click(within(screen.getByRole("region", { name: "Settings" })).getByRole("button", { name: /People/ }));
  expect(await screen.findByRole("heading", { level: 1, name: "People" })).toBeInTheDocument();
});

test("the listings page lists every listing and opens its editor", async () => {
  signInAsOwner();
  server.use(
    http.get("*/api/v1/listings", () =>
      HttpResponse.json({ items: [listingFixture({ status: "published", published_at: "2026-12-01T09:00:00Z" })], next_cursor: null }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/listings" });
  const row = await screen.findByRole("link", { name: /Bright two-bed flat near the river/ });
  expect(row).toHaveAttribute("href", "/properties/p-alder/listing");
  expect(within(row).getByText("15 Alder Court, London E14 9XY")).toBeInTheDocument();
  expect(within(row).getByText("£1,450 / month")).toBeInTheDocument();
});

test("the listings page explains how to start when there are none", async () => {
  signInAsOwner();
  renderWithProviders(<AppRoutes />, { route: "/listings" });
  expect(await screen.findByText("No listings yet")).toBeInTheDocument();
});

test("the tenancies page lists tenancies and links to each", async () => {
  signInAsOwner();
  server.use(http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: TENANCY_LIST, next_cursor: null })));
  renderWithProviders(<AppRoutes />, { route: "/tenancies" });
  const row = await screen.findByRole("link", { name: /24 Riverside Apartments/ });
  expect(row).toHaveAttribute("href", "/tenancies/t-riverside");
  expect(within(row).getByText("Sarah Williams")).toBeInTheDocument();
  expect(within(row).getByText("01 Dec 2026 to 30 Nov 2027")).toBeInTheDocument();
});

test("an owner's People lists landlords and tenants, with no team and nobody to invite", async () => {
  signInAsOwner();
  renderWithProviders(<AppRoutes />, { route: "/people" });
  expect(await screen.findByRole("heading", { level: 1, name: "People" })).toBeInTheDocument();
  expect(screen.getByText("Add a joint landlord from the property's page.")).toBeInTheDocument();
  expect(within(screen.getByRole("navigation", { name: "People lists" })).getAllByRole("link").map((a) => a.textContent)).toEqual(["Landlords", "Tenants"]);
  expect(screen.queryByRole("button", { name: "Invite" })).toBeNull();
  await userEvent.click(screen.getByRole("link", { name: "Tenants" }));
  const sarah = (await screen.findByRole("link", { name: "Sarah Williams" })).closest("li")!;
  expect(within(sarah).getByText("1 tenancy")).toBeInTheDocument();
  expect(within(sarah).getByRole("button", { name: "Remove access" })).toBeInTheDocument();
});

test("landlords cannot open the tenancies list and tenants cannot open the listings list", async () => {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("landlord"))));
  const first = renderWithProviders(<AppRoutes />, { route: "/tenancies" });
  expect(await screen.findByRole("heading", { name: "You don't have access to this page" })).toBeInTheDocument();
  first.unmount();
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("tenant"))));
  renderWithProviders(<AppRoutes />, { route: "/listings" });
  expect(await screen.findByRole("heading", { name: "You don't have access to this page" })).toBeInTheDocument();
});

test("the property form has no landlord or approval step; the owner is the landlord and decides", async () => {
  signInAsOwner();
  let body: Record<string, unknown> = {};
  server.use(
    http.post("*/api/v1/properties", async ({ request }) => {
      body = (await request.json()) as Record<string, unknown>;
      return HttpResponse.json(propertyFixture({ id: "p-new", address_line1: "15 Alder Court" }), { status: 201 });
    }),
    http.get("*/api/v1/properties/p-new", () => HttpResponse.json(propertyFixture({ id: "p-new", address_line1: "15 Alder Court" }))),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/new" });
  await screen.findByRole("heading", { level: 1, name: "Add property" });
  expect(screen.queryByLabelText("Who decides applications")).toBeNull();
  expect(screen.queryByLabelText("How to add the landlord")).toBeNull();
  expect(screen.queryByRole("region", { name: "Landlord and applications" })).toBeNull();
  expect(screen.getByLabelText("Your reference (optional)")).toHaveAccessibleDescription("Your own reference for this property.");
  await userEvent.type(screen.getByLabelText("Address line 1"), "15 Alder Court");
  await userEvent.type(screen.getByLabelText("Town or city"), "London");
  await userEvent.type(screen.getByLabelText("Postcode"), "e14 9xy");
  await userEvent.click(screen.getByRole("button", { name: "Add property" }));
  expect(await screen.findByRole("heading", { level: 1, name: "15 Alder Court" })).toBeInTheDocument();
  expect(body).toMatchObject({ address_line1: "15 Alder Court", town: "London", postcode: "E14 9XY", landlord: null, approval_authority: "landlord" });
});

test("owners invite a co-owner from the Landlords card by name and email", async () => {
  signInAsOwner();
  let body: unknown = null;
  server.use(
    http.get("*/api/v1/properties/p-riverside", () => HttpResponse.json(propertyFixture({ landlords: [{ ...LANDLORD_JAMES, full_name: "Emma Carter" }] }))),
    http.post("*/api/v1/properties/p-riverside/landlords", async ({ request }) => {
      body = await request.json();
      return HttpResponse.json(propertyFixture(), { status: 201 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  await userEvent.click(await screen.findByRole("button", { name: "Invite co-owner" }));
  const dialog = screen.getByRole("dialog", { name: "Invite a co-owner" });
  expect(within(dialog).queryByLabelText("How to add the landlord")).toBeNull();
  await userEvent.click(within(dialog).getByRole("button", { name: "Send invitation" }));
  expect(within(dialog).getByLabelText("Landlord's full name")).toHaveFocus();
  await userEvent.type(within(dialog).getByLabelText("Landlord's full name"), "Noah Bennett");
  await userEvent.type(within(dialog).getByLabelText("Landlord's email"), "noah@example.test");
  await userEvent.click(within(dialog).getByRole("button", { name: "Send invitation" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Co-owner invited");
  expect(body).toEqual({ user_id: null, invite: { full_name: "Noah Bennett", email: "noah@example.test" } });
});

test("a new tenancy invites tenants by email because owners cannot list members", async () => {
  signInAsOwner();
  server.use(
    http.get("*/api/v1/properties/p-alder", () =>
      HttpResponse.json(propertyFixture({ id: "p-alder", address_line1: "15 Alder Court", postcode: "E14 9XY", occupancy: "vacant", current_tenancy: null })),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/new?property=p-alder" });
  expect(await screen.findByRole("heading", { level: 1, name: "New tenancy" })).toBeInTheDocument();
  const who = screen.getByLabelText("Who");
  expect(within(who).getAllByRole("option").map((o) => o.textContent)).toEqual(["A new person (invited when the tenancy starts)"]);
  expect(screen.getByLabelText("Full name")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Add tenant" }));
  expect(screen.getAllByLabelText("Email")).toHaveLength(2);
});

test("person records and erasure use owner wording", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("owner_landlord"))),
    http.get("*/api/v1/people/u-amelia", () => HttpResponse.json(personFixture({ can_erase: false, erase_blockers: ["active_tenancy", "other_agency"] }))),
  );
  renderWithProviders(<AppRoutes />, { route: "/people/u-amelia" });
  expect(await screen.findByRole("region", { name: "Access" })).toBeInTheDocument();
  const section = screen.getByRole("region", { name: "Personal data" });
  expect(within(section).getByText("They have an active tenancy at your properties.")).toBeInTheDocument();
  expect(within(section).getByText("They also have access to properties managed by someone else.")).toBeInTheDocument();
  expect(document.body.textContent).not.toMatch(/agency/i);
});

test("the owner's own blockers, including staff_member, never say agency", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("owner_landlord"))),
    http.get("*/api/v1/people/u-amelia", () =>
      HttpResponse.json(personFixture({ can_erase: false, erase_blockers: ["staff_member", "owns_workspace_properties"] })),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/people/u-amelia" });
  const section = await screen.findByRole("region", { name: "Personal data" });
  expect(within(section).getByText("They help manage your properties.")).toBeInTheDocument();
  expect(within(section).getByText(/Archive or hand over the properties first/)).toBeInTheDocument();
  expect(document.body.textContent).not.toMatch(/agency/i);
});

test("the Landlords card offers owners no Make primary and no Remove on the owner", async () => {
  signInAsOwner();
  const owner = { ...LANDLORD_JAMES, user_id: "u-owner", full_name: "Emma Carter", is_primary: true };
  const coOwner = { ...LANDLORD_JAMES, user_id: "u-co", full_name: "Noah Bennett", is_primary: false };
  server.use(
    http.get("*/api/v1/properties/p-riverside", () => HttpResponse.json(propertyFixture({ landlords: [owner, coOwner] }))),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  expect(await screen.findByRole("button", { name: "Remove Noah Bennett" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /Make primary/ })).toBeNull();
  expect(screen.queryByRole("button", { name: "Remove Emma Carter" })).toBeNull();
});

test("the erase dialog names the owner's properties", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("owner_landlord"))),
    http.get("*/api/v1/people/u-amelia", () => HttpResponse.json(personFixture())),
  );
  renderWithProviders(<AppRoutes />, { route: "/people/u-amelia" });
  await userEvent.click(await screen.findByRole("button", { name: "Erase personal data" }));
  const dialog = screen.getByRole("dialog");
  expect(within(dialog).getByText("Their access to your properties ends and their sign-in account is disabled.")).toBeInTheDocument();
});

test("the applications page tells owners they decide", async () => {
  signInAsOwner();
  renderWithProviders(<AppRoutes />, { route: "/applications" });
  expect(await screen.findByText("You decide every application for your properties.")).toBeInTheDocument();
});

test("a draft tenancy from an approved application names its existing tenant without agency wording", async () => {
  signInAsOwner();
  server.use(http.get("*/api/v1/tenancies/t-draft", () => HttpResponse.json(tenancyFixture({ id: "t-draft", status: "draft" }))));
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-draft" });
  const who = await screen.findByLabelText("Who");
  expect(within(who).getAllByRole("option").map((o) => o.textContent)).toEqual([
    "Someone already on the platform",
    "A new person (invited when the tenancy starts)",
  ]);
  expect(document.body.textContent).not.toMatch(/agency/i);
});

test("co-owners (landlords in a self-managed workspace) never see agency wording either", async () => {
  const base = meFixture("landlord");
  // The API leaves out the `_own` permissions outside an agency (migration 0012).
  const coOwner = {
    ...base,
    memberships: base.memberships.map((m) => ({ ...m, agency_kind: "self_managed" as const })),
    permissions: base.permissions.filter((p) => !p.endsWith(".manage_own")),
  };
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(coOwner)),
    http.get("*/api/v1/properties", () => HttpResponse.json({ items: [], next_cursor: null })),
  );
  const first = renderWithProviders(<AppRoutes />, { route: "/applications" });
  expect(await screen.findByText("You decide every application for your properties.")).toBeInTheDocument();
  expect(document.body.textContent).not.toMatch(/agency/i);
  first.unmount();
  renderWithProviders(<AppRoutes />, { route: "/properties" });
  expect(await screen.findByText("No properties yet")).toBeInTheDocument();
  expect(document.body.textContent).not.toMatch(/agency/i);
});

test("a failed first page offers Retry", async () => {
  signInAsOwner();
  let calls = 0;
  server.use(
    http.get("*/api/v1/listings", () => {
      calls += 1;
      return calls === 1
        ? HttpResponse.json({ type: "server", title: "Server error", status: 500 }, { status: 500 })
        : HttpResponse.json({ items: [listingFixture()], next_cursor: null });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/listings" });
  await userEvent.click(await screen.findByRole("button", { name: "Retry" }));
  expect(await screen.findByRole("link", { name: /Bright two-bed flat near the river/ })).toBeInTheDocument();
});

test("/people is the agency's page too, where it starts on the team", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("agency_admin"))),
    http.get("*/api/v1/people", () => HttpResponse.json(peoplePage([]))),
  );
  renderWithProviders(<AppRoutes />, { route: "/people" });
  expect(await screen.findByRole("heading", { level: 1, name: "People" })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Team" })).toHaveAttribute("aria-current", "page");
});

test("the agency property form still asks who decides applications", async () => {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("agency_admin"))));
  renderWithProviders(<AppRoutes />, { route: "/properties/new" });
  expect(await screen.findByLabelText("Who decides applications")).toBeInTheDocument();
});

function signInToPrivateLandlordAs(role: "tenant" | "landlord") {
  const m = membershipFixture({ id: "m-pl", agency_id: "a-pl", agency_name: "Private landlord", agency_kind: "self_managed", role });
  server.use(
    http.get("*/api/v1/auth/me", () =>
      HttpResponse.json(meFixture(role, { memberships: [m], active_membership_id: "m-pl", permissions: ["profile.view", "tenancies.view"] })),
    ),
  );
}

test("a private landlord's tenant gets tenant wording, not owner wording", async () => {
  signInToPrivateLandlordAs("tenant");
  const first = renderWithProviders(<AppRoutes />, { route: "/properties" });
  expect(await screen.findByRole("heading", { name: "You don't have access to this page" })).toBeInTheDocument();
  expect(screen.getByText("If you think you should, ask your landlord.")).toBeInTheDocument();
  expect(document.body.textContent).not.toMatch(/your own properties|agency/i);
  first.unmount();
  renderWithProviders(<AppRoutes />, { route: "/home" });
  expect(await screen.findByText("See your tenancy and rent, report issues, raise complaints and message your landlord from the menu.")).toBeInTheDocument();
  expect(document.body.textContent).not.toMatch(/co-own|agency/i);
});

test("a co-owner asks the owner when a page is not theirs", async () => {
  signInToPrivateLandlordAs("landlord");
  renderWithProviders(<AppRoutes />, { route: "/team" });
  expect(await screen.findByText("If you think you should, ask the owner of these properties.")).toBeInTheDocument();
});
