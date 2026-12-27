import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { afterSignOut } from "@/auth/afterSignOut";
import { loginRedirect } from "@/auth/loginRedirect";
import { externalRedirect } from "@/auth/externalRedirect";
import { AppRoutes } from "@/routes";
import { meFixture, membershipFixture, PUBLIC_LISTING } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

const ROUTE = "/apply/k3J9xQ2mP0aZ";

beforeEach(() => {
  afterSignOut.forget();
  server.use(http.get("*/api/v1/public/listings/k3J9xQ2mP0aZ", () => HttpResponse.json(PUBLIC_LISTING)));
});

const signedIn = (me: ReturnType<typeof meFixture>) => server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(me)));

test.each([
  ["an agency admin", meFixture("agency_admin")],
  ["agency staff", meFixture("agency_staff")],
  ["staff who are using another role", meFixture("applicant", { memberships: [membershipFixture({ id: "m-a", role: "applicant" }), membershipFixture({ id: "m-s", role: "agency_staff" })], active_membership_id: "m-a" })],
  ["an operator", meFixture("applicant", { memberships: [], active_membership_id: null, permissions: [], operator_permissions: ["marketplace.moderate"] })],
])("%s is asked to use a personal account", async (_who, me) => {
  signedIn(me);
  renderWithProviders(<AppRoutes />, { route: ROUTE });
  expect(await screen.findByRole("region", { name: "Use a personal account" })).toHaveTextContent("emma.carter@example.test");
  expect(screen.queryByRole("region", { name: "Request a viewing" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Send application" })).toBeNull();
});

test.each(["landlord", "owner_landlord", "tenant", "applicant"] as const)("a %s can still apply and ask to view", async (role) => {
  signedIn(meFixture(role));
  renderWithProviders(<AppRoutes />, { route: ROUTE });
  expect(await screen.findByRole("button", { name: "Send application" })).toBeInTheDocument();
  expect(screen.getByRole("region", { name: "Request a viewing" })).toBeInTheDocument();
  expect(screen.queryByRole("region", { name: "Use a personal account" })).toBeNull();
});

test("Use a different account signs out, and the first page leads back to the listing once", async () => {
  const go = vi.spyOn(externalRedirect, "go").mockImplementation(() => {});
  signedIn(meFixture("agency_admin"));
  server.use(http.post("*/api/v1/auth/logout", () => HttpResponse.json({ logout_url: "https://login.example.test/logout" })));
  const view = renderWithProviders(<AppRoutes />, { route: `${ROUTE}#viewing` });
  await userEvent.click(await screen.findByRole("button", { name: "Use a different account" }));
  await waitFor(() => expect(go).toHaveBeenCalledWith("https://login.example.test/logout"));
  view.unmount();
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json({ type: "unauthorized", title: "Unauthorized", status: 401 }, { status: 401 })));
  const back = renderWithProviders(<AppRoutes />, { route: "/" });
  expect(await screen.findByRole("button", { name: "Sign in to request a viewing" })).toBeInTheDocument();
  back.unmount();
  const signIn = vi.spyOn(loginRedirect, "go").mockImplementation(() => {});
  renderWithProviders(<AppRoutes />, { route: "/" });
  await waitFor(() => expect(signIn).toHaveBeenCalledTimes(1));
});
