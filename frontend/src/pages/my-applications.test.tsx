import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { meFixture, myApplicationOut, MY_APPLICATIONS } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

const MINE = [{ ...MY_APPLICATIONS[0], status: "under_review" as const }, MY_APPLICATIONS[1]];

test("applicants see plain statuses and can withdraw an open application", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("applicant"))),
    http.get("*/api/v1/applications", () => HttpResponse.json({ items: MINE, next_cursor: null })),
  );
  let withdrawn = "";
  server.use(
    http.post("*/api/v1/applications/:id/withdraw", ({ params }) => {
      withdrawn = String(params.id);
      return HttpResponse.json(myApplicationOut({ id: String(params.id), status: "withdrawn", can_withdraw: false }));
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/my-applications" });
  expect(await screen.findByRole("heading", { level: 1, name: "My applications" })).toBeInTheDocument();
  const open = await screen.findByRole("listitem", { name: "Bright two-bed flat near the river" });
  expect(within(open).getByText("Canary Wharf · applied 27 Nov 2026")).toBeInTheDocument();
  expect(within(open).getByText("Under review")).toBeInTheDocument();
  const old = screen.getByRole("listitem", { name: "Garden flat" });
  expect(within(old).getByText("Unsuccessful")).toBeInTheDocument();
  expect(within(old).queryByRole("button", { name: /Withdraw/ })).toBeNull();

  await userEvent.click(within(open).getByRole("button", { name: "Withdraw application for Bright two-bed flat near the river" }));
  const dialog = screen.getByRole("dialog", { name: "Withdraw this application?" });
  await userEvent.click(within(dialog).getByRole("button", { name: "Withdraw" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Application withdrawn");
  expect(withdrawn).toBe("a-amelia");
});

test("no applications yet", async () => {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("applicant"))));
  renderWithProviders(<AppRoutes />, { route: "/my-applications" });
  expect(await screen.findByText("You haven't applied for any properties yet")).toBeInTheDocument();
});

test("the no-access screen offers My applications to applicants", async () => {
  let active: string | null = null;
  server.use(
    http.get("*/api/v1/auth/me", () =>
      HttpResponse.json(
        meFixture("applicant", {
          memberships: [{ id: "m-app", agency_id: "a1", agency_name: "Prime Property Management", agency_kind: "agency", role: "applicant" }],
          active_membership_id: active,
          permissions: active ? ["applications.apply", "applications.view", "profile.view"] : [],
        }),
      ),
    ),
    http.post("*/api/v1/auth/switch-membership", () => {
      active = "m-app";
      return new HttpResponse(null, { status: 204 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/home" });
  await userEvent.click(await screen.findByRole("button", { name: "My applications" }));
  expect(await screen.findByRole("heading", { level: 1, name: "My applications" })).toBeInTheDocument();
});

test("a signed-in user with no memberships is told how to continue", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("applicant", { memberships: [], active_membership_id: null, permissions: [] }))),
  );
  renderWithProviders(<AppRoutes />, { route: "/home" });
  expect(await screen.findByText("You don't have access to any properties yet")).toBeInTheDocument();
  expect(screen.getByText(/open that link again to continue/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "My applications" })).toBeNull();
});

test("staff who open /my-applications are sent to the agency list", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("agency_staff"))),
    http.get("*/api/v1/applications", () => HttpResponse.json({ items: [], next_cursor: null })),
    http.get("*/api/v1/properties", () => HttpResponse.json({ items: [], next_cursor: null })),
  );
  renderWithProviders(<AppRoutes />, { route: "/my-applications" });
  expect(await screen.findByRole("heading", { level: 1, name: "Applications" })).toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "My applications" })).toBeNull();
});

test("applicants who open an agency application URL are sent to My applications", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("applicant"))),
    http.get("*/api/v1/applications", () => HttpResponse.json({ items: MINE, next_cursor: null })),
  );
  renderWithProviders(<AppRoutes />, { route: "/applications/a-amelia" });
  expect(await screen.findByRole("heading", { level: 1, name: "My applications" })).toBeInTheDocument();
});

test("someone who applies to more than one advertiser is told whose applications these are", async () => {
  const here = meFixture("applicant").memberships[0];
  const there = { ...here, id: "m-2", agency_id: "a-2", agency_name: "Harbour Homes", agency_kind: "self_managed" as const };
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("applicant", { memberships: [here, there] }))),
    http.get("*/api/v1/applications", () => HttpResponse.json({ items: [], next_cursor: null })),
  );
  renderWithProviders(<AppRoutes />, { route: "/my-applications" });
  const note = await screen.findByRole("note");
  expect(note).toHaveTextContent("These are your applications with Prime Property Management only.");
  expect(note).toHaveTextContent("To see your applications with Harbour Homes, open Profile and use Switch role.");
  expect(within(note).getByRole("link", { name: "Profile" })).toHaveAttribute("href", "/profile");
});

test("with one advertiser there is no switching note on applications", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("applicant"))),
    http.get("*/api/v1/applications", () => HttpResponse.json({ items: [], next_cursor: null })),
  );
  renderWithProviders(<AppRoutes />, { route: "/my-applications" });
  expect(await screen.findByText(/You haven't/)).toBeInTheDocument();
  expect(screen.queryByRole("note")).toBeNull();
});
