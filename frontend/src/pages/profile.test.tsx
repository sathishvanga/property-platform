import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { externalRedirect } from "@/auth/externalRedirect";
import { AppRoutes } from "@/routes";
import { meFixture, membershipFixture } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

const TWO = meFixture("landlord", {
  memberships: [
    membershipFixture({ id: "m-landlord", agency_id: "a1", agency_name: "Prime Property Management", agency_kind: "agency", role: "landlord" }),
    membershipFixture({ id: "m-tenant", agency_id: "a2", agency_name: "Riverside Lettings", agency_kind: "agency", role: "tenant" }),
  ],
  active_membership_id: "m-landlord",
});

test("profile shows details and switches membership", async () => {
  let switched: unknown = null;
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(TWO)),
    http.post("*/api/v1/auth/switch-membership", async ({ request }) => {
      switched = await request.json();
      return new HttpResponse(null, { status: 204 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/profile" });
  expect(await screen.findByText("emma.carter@example.test")).toBeInTheDocument();
  expect(screen.queryByText(/two-factor/i)).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: /Tenant.*Riverside Lettings/ }));
  expect(switched).toEqual({ membership_id: "m-tenant" });
  expect(await screen.findByRole("status")).toHaveTextContent("Now viewing as Tenant");
});

test("logout redirects to the Cognito logout url", async () => {
  const go = vi.spyOn(externalRedirect, "go").mockImplementation(() => {});
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("tenant"))),
    http.post("*/api/v1/auth/logout", () => HttpResponse.json({ logout_url: "https://auth.test/logout?x=1" })),
  );
  renderWithProviders(<AppRoutes />, { route: "/profile" });
  await userEvent.click(await screen.findByRole("button", { name: "Log out" }));
  await vi.waitFor(() => expect(go).toHaveBeenCalledWith("https://auth.test/logout?x=1"));
});

test("switching role drops cached data from the previous role", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(TWO)),
    http.post("*/api/v1/auth/switch-membership", () => new HttpResponse(null, { status: 204 })),
  );
  const { queryClient } = renderWithProviders(<AppRoutes />, { route: "/profile" });
  await screen.findByText("emma.carter@example.test");
  queryClient.setQueryData(["properties", { q: "" }], { items: [{ id: "agency-a-property" }] });
  queryClient.setQueryData(["property", "p1"], { id: "p1" });
  await userEvent.click(screen.getByRole("button", { name: /Tenant.*Riverside Lettings/ }));
  expect(await screen.findByRole("status")).toHaveTextContent("Now viewing as Tenant");
  expect(queryClient.getQueryData(["properties", { q: "" }])).toBeUndefined();
  expect(queryClient.getQueryData(["property", "p1"])).toBeUndefined();
  expect(queryClient.getQueryData(["me"])).toBeDefined();
});

test("logging out drops all cached data", async () => {
  const go = vi.spyOn(externalRedirect, "go").mockImplementation(() => {});
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(TWO)),
    http.post("*/api/v1/auth/logout", () => HttpResponse.json({ logout_url: "https://auth.test/logout" })),
  );
  const { queryClient } = renderWithProviders(<AppRoutes />, { route: "/profile" });
  await screen.findByText("emma.carter@example.test");
  queryClient.setQueryData(["tenancies", {}], { items: [] });
  await userEvent.click(await screen.findByRole("button", { name: "Log out" }));
  await vi.waitFor(() => expect(go).toHaveBeenCalledWith("https://auth.test/logout"));
  expect(queryClient.getQueryData(["tenancies", {}])).toBeUndefined();
});

test("a tenant membership in someone else's workspace is not called Your properties", async () => {
  let switched: unknown = null;
  const me = meFixture("owner_landlord", {
    memberships: [
      membershipFixture({ id: "m-own", agency_id: "w1", agency_name: "My flats", agency_kind: "self_managed", role: "owner_landlord" }),
      membershipFixture({ id: "m-tenant", agency_id: "w2", agency_name: "Private landlord", agency_kind: "self_managed", role: "tenant" }),
    ],
    active_membership_id: "m-own",
  });
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(me)),
    http.post("*/api/v1/auth/switch-membership", async ({ request }) => {
      switched = await request.json();
      return new HttpResponse(null, { status: 204 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/profile" });
  const row = await screen.findByRole("button", { name: /Tenant.*Private landlord/ });
  expect(screen.queryByRole("button", { name: /Your properties/ })).toBeNull();
  await userEvent.click(row);
  expect(switched).toEqual({ membership_id: "m-tenant" });
  expect(await screen.findByRole("status")).toHaveTextContent("Now viewing as Tenant");
});
