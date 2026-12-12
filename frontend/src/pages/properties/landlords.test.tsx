import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { LANDLORD_JAMES, LANDLORD_OLIVIA, MEMBERS, meFixture, propertyFixture, type Role } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

function setup(role: Role, overrides: Parameters<typeof propertyFixture>[0] = {}) {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))),
    http.get("*/api/v1/members", () => HttpResponse.json({ items: MEMBERS, next_cursor: null })),
    http.get("*/api/v1/properties/p-riverside", () => HttpResponse.json(propertyFixture(overrides))),
  );
}

test("agency adds an existing landlord from a dialog", async () => {
  setup("agency_admin");
  let body: unknown = null;
  server.use(
    http.post("*/api/v1/properties/p-riverside/landlords", async ({ request }) => {
      body = await request.json();
      return HttpResponse.json(propertyFixture({ landlords: [LANDLORD_JAMES, LANDLORD_OLIVIA] }), { status: 201 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  await userEvent.click(await screen.findByRole("button", { name: "Add landlord" }));
  const dialog = screen.getByRole("dialog", { name: "Add a landlord" });
  expect(within(dialog).queryByRole("option", { name: /James Anderson/ })).toBeNull();
  await within(dialog).findByRole("option", { name: "Olivia Brown (olivia@example.test)" });
  await userEvent.selectOptions(within(dialog).getByLabelText("Existing landlord"), "u-olivia");
  await userEvent.click(within(dialog).getByRole("button", { name: "Add landlord" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Landlord added");
  expect(body).toEqual({ user_id: "u-olivia", invite: null });
  expect(screen.queryByRole("dialog")).toBeNull();
});

test("agency makes another landlord primary", async () => {
  setup("agency_admin", { landlords: [LANDLORD_JAMES, LANDLORD_OLIVIA] });
  let called = "";
  server.use(
    http.put("*/api/v1/properties/p-riverside/landlords/:userId/primary", ({ params }) => {
      called = String(params.userId);
      return HttpResponse.json(propertyFixture());
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  expect(await screen.findByText("Invited")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Make James Anderson the primary landlord" })).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Make Olivia Brown the primary landlord" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Primary landlord updated");
  expect(called).toBe("u-olivia");
});

test("removing a landlord is confirmed and server refusals are shown", async () => {
  setup("agency_admin", { landlords: [LANDLORD_JAMES, LANDLORD_OLIVIA] });
  server.use(
    http.delete("*/api/v1/properties/p-riverside/landlords/u-olivia", () =>
      HttpResponse.json({ type: "conflict", title: "Conflict", status: 409, detail: "the last landlord cannot be removed" }, { status: 409 }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  await userEvent.click(await screen.findByRole("button", { name: "Remove Olivia Brown" }));
  const dialog = screen.getByRole("dialog", { name: "Remove Olivia Brown?" });
  await userEvent.click(within(dialog).getByRole("button", { name: "Remove" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("the last landlord cannot be removed");
});

test("the only landlord cannot be removed", async () => {
  setup("agency_admin");
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  expect(await screen.findByText("A property always needs at least one landlord.")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /^Remove / })).toBeNull();
});

test("landlord names link to the person record for agency staff", async () => {
  setup("agency_staff");
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  expect(await screen.findByRole("link", { name: "James Anderson" })).toHaveAttribute("href", "/people/u-james");
});

test("landlords see the list but no management controls", async () => {
  setup("landlord", { can_manage: false, landlords: [LANDLORD_JAMES, LANDLORD_OLIVIA] });
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  expect(await screen.findByText("Olivia Brown")).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "James Anderson" })).toBeNull();
  for (const name of ["Add landlord", "Remove Olivia Brown", "Make Olivia Brown the primary landlord", "Archive"]) {
    expect(screen.queryByRole("button", { name })).toBeNull();
  }
  expect(screen.queryByRole("link", { name: "Edit" })).toBeNull();
});

test("archive is confirmed and refusals stay in the dialog", async () => {
  setup("agency_admin");
  server.use(
    http.post("*/api/v1/properties/p-riverside/archive", () =>
      HttpResponse.json({ type: "conflict", title: "Conflict", status: 409, detail: "the property has an active tenancy" }, { status: 409 }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  expect(await screen.findByRole("link", { name: "Edit" })).toHaveAttribute("href", "/properties/p-riverside/edit");
  await userEvent.click(screen.getByRole("button", { name: "Archive" }));
  const dialog = screen.getByRole("dialog", { name: "Archive this property?" });
  await userEvent.click(within(dialog).getByRole("button", { name: "Archive property" }));
  expect(await within(dialog).findByRole("alert")).toHaveTextContent("the property has an active tenancy");
});

test("archive succeeds", async () => {
  setup("agency_admin", { current_tenancy: null, occupancy: "vacant" });
  let archived = false;
  server.use(
    http.post("*/api/v1/properties/p-riverside/archive", () => {
      archived = true;
      return HttpResponse.json(propertyFixture({ archived_at: "2026-12-12T10:00:00Z" }));
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  await userEvent.click(await screen.findByRole("button", { name: "Archive" }));
  await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Archive property" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Property archived");
  expect(archived).toBe(true);
});
