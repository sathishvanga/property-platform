import { fireEvent, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { MEMBERS, meFixture, propertyFixture, type Role } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";
import { validateProperty } from "./PropertyForm";

function signIn(role: Role) {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))),
    http.get("*/api/v1/members", () => HttpResponse.json({ items: MEMBERS, next_cursor: null })),
  );
}

async function fillAddress() {
  await userEvent.type(screen.getByLabelText("Address line 1"), "15 Alder Court");
  await userEvent.type(screen.getByLabelText("Town or city"), "London");
  await userEvent.type(screen.getByLabelText("Postcode"), "e14 9xy");
  await userEvent.clear(screen.getByLabelText("Bedrooms"));
  await userEvent.type(screen.getByLabelText("Bedrooms"), "2");
}

test("validateProperty enforces the API limits", () => {
  const ok = {
    reference: "", address_line1: "1 High Street", address_line2: "", town: "London", postcode: "E14 5AB",
    jurisdiction: "england", property_type: "flat", bedrooms: "0", bathrooms: "20", furnishing: "furnished", approval_authority: "landlord",
  };
  expect(validateProperty(ok)).toEqual({});
  expect(validateProperty({ ...ok, bedrooms: "21", bathrooms: "-1", postcode: "E14", town: " " })).toEqual({
    bedrooms: "Enter a number from 0 to 20",
    bathrooms: "Enter a number from 0 to 20",
    postcode: "Enter a full UK postcode, like E14 5AB",
    town: "Enter the town or city",
  });
});

test("submitting an empty form shows linked errors and focuses the first", async () => {
  signIn("agency_admin");
  renderWithProviders(<AppRoutes />, { route: "/properties/new" });
  await screen.findByRole("heading", { level: 1, name: "Add property" });
  await userEvent.click(screen.getByRole("button", { name: "Add property" }));
  expect(screen.getByLabelText("Address line 1")).toHaveFocus();
  expect(screen.getByLabelText("Address line 1")).toHaveAccessibleDescription("Enter the first line of the address");
  expect(screen.getByLabelText("Town or city")).toHaveAttribute("aria-invalid", "true");
  expect(screen.getByLabelText("Postcode")).toHaveAccessibleDescription("Enter a full UK postcode, like E14 5AB");
  expect(screen.getByLabelText("Existing landlord")).toHaveAccessibleDescription("Choose a landlord");
});

test("creates a property with an existing landlord and delegated approval", async () => {
  signIn("agency_staff");
  let body: unknown = null;
  server.use(
    http.post("*/api/v1/properties", async ({ request }) => {
      body = await request.json();
      return HttpResponse.json(propertyFixture({ id: "p-new", address_line1: "15 Alder Court" }), { status: 201 });
    }),
    http.get("*/api/v1/properties/p-new", () => HttpResponse.json(propertyFixture({ id: "p-new", address_line1: "15 Alder Court" }))),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/new" });
  await screen.findByRole("heading", { level: 1, name: "Add property" });
  await fillAddress();
  await userEvent.selectOptions(screen.getByLabelText("Furnishing"), "unfurnished");
  await screen.findByRole("option", { name: "James Anderson (james@example.test)" });
  expect(screen.queryByRole("option", { name: /Sarah Williams/ })).toBeNull();
  expect(screen.queryByRole("option", { name: /Removed Landlord/ })).toBeNull();
  await userEvent.selectOptions(screen.getByLabelText("Existing landlord"), "u-james");
  await userEvent.selectOptions(screen.getByLabelText("Who decides applications"), "agency");
  await userEvent.click(screen.getByRole("button", { name: "Add property" }));
  expect(await screen.findByRole("heading", { level: 1, name: "15 Alder Court" })).toBeInTheDocument();
  // The page's own cards may still be loading (each a "status"), so the toast is found by its words.
  expect(await screen.findByText("Property added")).toHaveAttribute("role", "status");
  expect(body).toEqual({
    reference: null,
    address_line1: "15 Alder Court",
    address_line2: null,
    town: "London",
    postcode: "E14 9XY",
    jurisdiction: "england",
    property_type: "flat",
    bedrooms: 2,
    bathrooms: 1,
    furnishing: "unfurnished",
    approval_authority: "agency",
    landlord: { user_id: "u-james", invite: null },
  });
});

test("can invite a new landlord while creating", async () => {
  signIn("agency_admin");
  let body: { landlord?: unknown } = {};
  server.use(
    http.post("*/api/v1/properties", async ({ request }) => {
      body = (await request.json()) as { landlord?: unknown };
      return HttpResponse.json(propertyFixture({ id: "p-new" }), { status: 201 });
    }),
    http.get("*/api/v1/properties/p-new", () => HttpResponse.json(propertyFixture({ id: "p-new" }))),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/new" });
  await screen.findByRole("heading", { level: 1, name: "Add property" });
  await fillAddress();
  await userEvent.selectOptions(screen.getByLabelText("How to add the landlord"), "invite");
  await userEvent.type(screen.getByLabelText("Landlord's full name"), "Noah Bennett");
  await userEvent.type(screen.getByLabelText("Landlord's email"), "not-an-email");
  await userEvent.click(screen.getByRole("button", { name: "Add property" }));
  expect(screen.getByLabelText("Landlord's email")).toHaveFocus();
  await userEvent.clear(screen.getByLabelText("Landlord's email"));
  await userEvent.type(screen.getByLabelText("Landlord's email"), "noah@example.test");
  await userEvent.click(screen.getByRole("button", { name: "Add property" }));
  await screen.findByRole("status");
  expect(body.landlord).toEqual({ user_id: null, invite: { full_name: "Noah Bennett", email: "noah@example.test" } });
});

test("server validation errors land on the matching field", async () => {
  signIn("agency_admin");
  server.use(
    http.post("*/api/v1/properties", () =>
      HttpResponse.json(
        { type: "validation-error", title: "Invalid request", status: 422, errors: [{ loc: ["body", "address_line1"], msg: "Address is too long" }] },
        { status: 422 },
      ),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/new" });
  await screen.findByRole("heading", { level: 1, name: "Add property" });
  await fillAddress();
  await screen.findByRole("option", { name: "James Anderson (james@example.test)" });
  await userEvent.selectOptions(screen.getByLabelText("Existing landlord"), "u-james");
  await userEvent.click(screen.getByRole("button", { name: "Add property" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Check the highlighted fields and try again.");
  expect(screen.getByLabelText("Address line 1")).toHaveAccessibleDescription("Address is too long");
  await vi.waitFor(() => expect(screen.getByLabelText("Address line 1")).toHaveFocus());
});

test("edit form is prefilled and sends a PATCH without landlord or approval fields", async () => {
  signIn("agency_admin");
  let body: unknown = null;
  server.use(
    http.get("*/api/v1/properties/p-riverside", () => HttpResponse.json(propertyFixture())),
    http.patch("*/api/v1/properties/p-riverside", async ({ request }) => {
      body = await request.json();
      return HttpResponse.json(propertyFixture({ town: "Greenwich" }));
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside/edit" });
  expect(await screen.findByLabelText("Address line 1")).toHaveValue("24 Riverside Apartments");
  expect(screen.queryByLabelText("Who decides applications")).toBeNull();
  const town = screen.getByLabelText("Town or city");
  fireEvent.change(town, { target: { value: "Greenwich" } });
  await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Property updated");
  expect(body).toEqual({
    reference: "RIV-24",
    address_line1: "24 Riverside Apartments",
    address_line2: null,
    town: "Greenwich",
    postcode: "E14 2AB",
    jurisdiction: "england",
    property_type: "flat",
    bedrooms: 2,
    bathrooms: 1,
    furnishing: "furnished",
  });
});

test("tenants cannot open the create form", async () => {
  signIn("tenant");
  renderWithProviders(<AppRoutes />, { route: "/properties/new" });
  expect(await screen.findByRole("heading", { name: "You don't have access to this page" })).toBeInTheDocument();
});

test("server errors on landlord fields show in the create form", async () => {
  signIn("agency_admin");
  server.use(
    http.post("*/api/v1/properties", () =>
      HttpResponse.json(
        { type: "validation-error", title: "Invalid request", status: 422, errors: [{ loc: ["body", "landlord", "invite", "email"], msg: "That email belongs to staff" }] },
        { status: 422 },
      ),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/new" });
  await screen.findByRole("heading", { level: 1, name: "Add property" });
  await fillAddress();
  await userEvent.selectOptions(screen.getByLabelText("How to add the landlord"), "invite");
  await userEvent.type(screen.getByLabelText("Landlord's full name"), "Noah Bennett");
  await userEvent.type(screen.getByLabelText("Landlord's email"), "noah@example.test");
  await userEvent.click(screen.getByRole("button", { name: "Add property" }));
  await vi.waitFor(() => expect(screen.getByLabelText("Landlord's email")).toHaveAccessibleDescription(/That email belongs to staff/));
});

test("an archived property has no edit form", async () => {
  signIn("agency_admin");
  server.use(http.get("*/api/v1/properties/p-old", () => HttpResponse.json(propertyFixture({ id: "p-old", archived_at: "2026-12-01T09:00:00Z" }))));
  renderWithProviders(<AppRoutes />, { route: "/properties/p-old/edit" });
  expect(await screen.findByText("This property is archived")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Save changes" })).toBeNull();
  expect(screen.queryByLabelText("Address line 1")).toBeNull();
  expect(screen.getByRole("link", { name: "Back" })).toHaveAttribute("href", "/properties/p-old");
});
