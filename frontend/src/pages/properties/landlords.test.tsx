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
  const invited = within(await screen.findByText("Olivia Brown").then((el) => el.closest("li") as HTMLElement));
  expect(await invited.findByText("Invited")).toBeInTheDocument();
  expect(within(screen.getByText("James Anderson").closest("li") as HTMLElement).queryByText("Invited")).toBeNull();
  expect(screen.queryByRole("button", { name: "Make primary landlord: James Anderson" })).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Make primary landlord: Olivia Brown" }));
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

test("landlords see the list and Edit, but no landlord or archive controls", async () => {
  setup("landlord", { can_manage: false, landlords: [LANDLORD_JAMES, LANDLORD_OLIVIA] });
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  expect(await screen.findByText("Olivia Brown")).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "James Anderson" })).toBeNull();
  for (const name of ["Add landlord", "Remove Olivia Brown", "Make primary landlord: Olivia Brown", "Archive"]) {
    expect(screen.queryByRole("button", { name })).toBeNull();
  }
  expect(screen.getByRole("link", { name: "Edit" })).toHaveAttribute("href", "/properties/p-riverside/edit");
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
    http.get("*/api/v1/properties/p-riverside", () =>
      HttpResponse.json(propertyFixture({ current_tenancy: null, occupancy: "vacant", archived_at: archived ? "2026-12-12T10:00:00Z" : null })),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  await userEvent.click(await screen.findByRole("button", { name: "Archive" }));
  await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Archive property" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Property archived");
  expect(archived).toBe(true);
  await vi.waitFor(() => expect(screen.getByRole("heading", { level: 1 })).toHaveFocus());
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(screen.queryByRole("button", { name: "Archive" })).toBeNull();
});

test("archived properties offer no edit, archive or landlord controls", async () => {
  setup("agency_admin", { archived_at: "2026-12-12T10:00:00Z", landlords: [LANDLORD_JAMES, LANDLORD_OLIVIA] });
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  expect(await screen.findByText("Olivia Brown")).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "Edit" })).toBeNull();
  for (const name of ["Archive", "Add landlord", "Remove Olivia Brown"]) {
    expect(screen.queryByRole("button", { name })).toBeNull();
  }
});

test("add landlord dialog focuses the first invalid field", async () => {
  setup("agency_admin");
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  await userEvent.click(await screen.findByRole("button", { name: "Add landlord" }));
  const dialog = screen.getByRole("dialog", { name: "Add a landlord" });
  await userEvent.click(within(dialog).getByRole("button", { name: "Add landlord" }));
  const select = within(dialog).getByLabelText("Existing landlord");
  expect(select).toHaveAccessibleDescription("Choose a landlord");
  expect(select).toHaveFocus();
});

test("add landlord dialog focuses a field with a server error", async () => {
  setup("agency_admin");
  server.use(
    http.post("*/api/v1/properties/p-riverside/landlords", () =>
      HttpResponse.json(
        { type: "validation-error", title: "Invalid request", status: 422, errors: [{ loc: ["body", "invite", "email"], msg: "Email is already used" }] },
        { status: 422 },
      ),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  await userEvent.click(await screen.findByRole("button", { name: "Add landlord" }));
  const dialog = screen.getByRole("dialog", { name: "Add a landlord" });
  await userEvent.selectOptions(within(dialog).getByLabelText("How to add the landlord"), "invite");
  await userEvent.type(within(dialog).getByLabelText("Landlord's full name"), "Noah Bennett");
  await userEvent.type(within(dialog).getByLabelText("Landlord's email"), "noah@example.test");
  await userEvent.click(within(dialog).getByRole("button", { name: "Add landlord" }));
  await vi.waitFor(() => expect(within(dialog).getByLabelText("Landlord's email")).toHaveFocus());
  expect(within(dialog).getByLabelText("Landlord's email")).toHaveAccessibleDescription(/Email is already used/);
});

test("removing a landlord sends the request and confirms", async () => {
  setup("agency_admin", { landlords: [LANDLORD_JAMES, LANDLORD_OLIVIA] });
  let removed = "";
  server.use(
    http.delete("*/api/v1/properties/p-riverside/landlords/:userId", ({ params }) => {
      removed = String(params.userId);
      return new HttpResponse(null, { status: 204 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  await userEvent.click(await screen.findByRole("button", { name: "Remove Olivia Brown" }));
  await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Remove" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Landlord removed");
  expect(removed).toBe("u-olivia");
  expect(screen.queryByRole("dialog")).toBeNull();
});

test("cancelling the remove and archive dialogs sends no request", async () => {
  setup("agency_admin", { landlords: [LANDLORD_JAMES, LANDLORD_OLIVIA] });
  let calls = 0;
  server.use(
    http.delete("*/api/v1/properties/p-riverside/landlords/:userId", () => {
      calls += 1;
      return new HttpResponse(null, { status: 204 });
    }),
    http.post("*/api/v1/properties/p-riverside/archive", () => {
      calls += 1;
      return HttpResponse.json(propertyFixture());
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  await userEvent.click(await screen.findByRole("button", { name: "Remove Olivia Brown" }));
  await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Cancel" }));
  expect(screen.queryByRole("dialog")).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Archive" }));
  await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Cancel" }));
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(calls).toBe(0);
});

test("a failed member load is reported instead of 'No landlords yet'", async () => {
  setup("agency_admin");
  server.use(http.get("*/api/v1/members", () => HttpResponse.json({ type: "x", title: "Server error", status: 500 }, { status: 500 })));
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  await userEvent.click(await screen.findByRole("button", { name: "Add landlord" }));
  const dialog = screen.getByRole("dialog", { name: "Add a landlord" });
  expect(await within(dialog).findByText(/Could not load your landlords/)).toBeInTheDocument();
});
