import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { externalRedirect } from "@/auth/externalRedirect";
import { AppRoutes } from "@/routes";
import { meFixture, membershipFixture } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

const MEMBERSHIPS = [
  membershipFixture({ id: "m-landlord", agency_id: "a1", agency_name: "Prime Property Management", role: "landlord" }),
  membershipFixture({ id: "m-tenant", agency_id: "a2", agency_name: "Riverside Lettings", role: "tenant" }),
];

test("home shows a dismissible notice for newly added roles", async () => {
  let dismissed = false;
  server.use(
    http.get("*/api/v1/auth/me", () =>
      HttpResponse.json(
        meFixture("landlord", {
          memberships: MEMBERSHIPS,
          active_membership_id: "m-landlord",
          new_memberships: dismissed ? [] : [{ id: "m-tenant", agency_name: "Riverside Lettings", agency_kind: "agency", role: "tenant" }],
        }),
      ),
    ),
    http.post("*/api/v1/auth/me/notices/dismiss", () => {
      dismissed = true;
      return new HttpResponse(null, { status: 204 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/home" });
  expect(await screen.findByText("You've been added as Tenant at Riverside Lettings")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Your workspaces" })).toHaveAttribute("href", "/profile");
  await userEvent.click(screen.getByRole("button", { name: "Dismiss" }));
  await vi.waitFor(() => expect(screen.queryByText(/You've been added as/)).toBeNull());
  expect(dismissed).toBe(true);
});

test("home shows no notice when nothing is new", async () => {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("tenant"))));
  renderWithProviders(<AppRoutes />, { route: "/home" });
  expect(await screen.findByRole("heading", { name: /Emma|Good/ })).toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: /new role|added to new roles/i })).toBeNull();
  expect(screen.queryByText(/You've been added as/)).toBeNull();
});

test("a lost active membership shows the access-changed screen and lets the user pick another", async () => {
  let switched: unknown = null;
  server.use(
    http.get("*/api/v1/auth/me", () =>
      HttpResponse.json(
        switched
          ? meFixture("tenant", { memberships: MEMBERSHIPS, active_membership_id: "m-tenant" })
          : meFixture("tenant", { memberships: MEMBERSHIPS, active_membership_id: null, permissions: [], role_lost: true }),
      ),
    ),
    http.post("*/api/v1/auth/switch-membership", async ({ request }) => {
      switched = await request.json();
      return new HttpResponse(null, { status: 204 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/home" });
  expect(await screen.findByRole("heading", { name: "Your access has changed" })).toBeInTheDocument();
  expect(screen.queryByRole("navigation", { name: "Tabs" })).toBeNull();
  expect(screen.getByRole("heading", { name: "Your access has changed" })).toHaveFocus();
  await userEvent.click(screen.getByRole("button", { name: /Tenant.*Riverside Lettings/ }));
  expect(switched).toEqual({ membership_id: "m-tenant" });
  await vi.waitFor(() => expect(screen.queryByRole("heading", { name: "Your access has changed" })).toBeNull());
});

test("with no memberships left the user is told and can log out", async () => {
  const go = vi.spyOn(externalRedirect, "go").mockImplementation(() => {});
  server.use(
    http.get("*/api/v1/auth/me", () =>
      HttpResponse.json(meFixture("tenant", { memberships: [], active_membership_id: null, permissions: [] })),
    ),
    http.post("*/api/v1/auth/logout", () => HttpResponse.json({ logout_url: "https://auth.test/logout?x=1" })),
  );
  renderWithProviders(<AppRoutes />, { route: "/home" });
  // New users land here too, so the screen welcomes them instead of saying their access changed.
  expect(await screen.findByRole("heading", { level: 1, name: "Welcome to Property Platform" })).toHaveFocus();
  expect(screen.queryByText("Your access has changed")).toBeNull();
  expect(screen.getByText("You don't have access to any properties yet")).toBeInTheDocument();
  expect(screen.getByText(/If a letting agent or landlord invited you, use the email address they invited\./)).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Log out" }));
  await vi.waitFor(() => expect(go).toHaveBeenCalledWith("https://auth.test/logout?x=1"));
});

test("someone who never had a role is not told their access changed, and can open their viewings", async () => {
  const applicant = meFixture("applicant");
  let switched: unknown = null;
  server.use(
    http.get("*/api/v1/auth/me", () =>
      HttpResponse.json(switched ? applicant : { ...applicant, active_membership_id: null, permissions: [], role_lost: false }),
    ),
    http.post("*/api/v1/auth/switch-membership", async ({ request }) => {
      switched = await request.json();
      return new HttpResponse(null, { status: 204 });
    }),
    http.get("*/api/v1/viewings", () => HttpResponse.json({ items: [], next_cursor: null })),
  );
  renderWithProviders(<AppRoutes />, { route: "/" });
  expect(await screen.findByRole("heading", { level: 1, name: "Welcome to Property Platform" })).toBeInTheDocument();
  expect(screen.queryByText(/access has changed|no longer available/)).toBeNull();
  expect(screen.getByText("Choose where to continue.")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "My applications" })).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "My viewings" }));
  expect(await screen.findByRole("heading", { name: "My viewings" })).toBeInTheDocument();
  expect(switched).toEqual({ membership_id: applicant.memberships[0].id });
});

test("the tenant's home describes what is there, with no placeholder", async () => {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("tenant"))));
  renderWithProviders(<AppRoutes />, { route: "/home" });
  expect(await screen.findByText("See your tenancy and rent, report issues, raise complaints and message your agent from the menu.")).toBeInTheDocument();
  expect(screen.queryByText(/on its way|next releases/)).toBeNull();
});
