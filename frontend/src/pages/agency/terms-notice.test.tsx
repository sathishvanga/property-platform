import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { delay, http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { meFixture, membershipFixture, workspaceFixture } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

const workspace = (terms_accepted_at: string | null) => {
  const base = workspaceFixture();
  return { ...base, details: { ...base.details!, terms_accepted_at } };
};

function home(me = meFixture("agency_admin"), accepted: string | null = null) {
  let read = 0;
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json({ ...me, public_site_url: "http://localhost:3000" })),
    http.get("*/api/v1/workspaces/current", () => {
      read += 1;
      return HttpResponse.json(workspace(accepted));
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/home" });
  return { read: () => read };
}

test("an admin of an agency with no acceptance reads and accepts the terms on Home", async () => {
  let sent = 0;
  let body = "?";
  let fail = true;
  server.use(
    http.post("*/api/v1/workspaces/current/terms", async ({ request }) => {
      sent += 1;
      body = await request.text();
      await delay(40);
      if (fail) return HttpResponse.json({ type: "server-error", title: "Server error", status: 500, detail: "Not available at the moment." }, { status: 500 });
      return HttpResponse.json(workspace("2026-12-24T09:00:00Z"));
    }),
  );
  home();
  const notice = await screen.findByRole("region", { name: "Terms of use" });
  expect(notice).toHaveTextContent("Please read and accept the terms of use");
  expect(within(notice).getByRole("link", { name: "terms of use" })).toHaveAttribute("href", "http://localhost:3000/terms");
  // It blocks nothing: the rest of Home is there.
  expect(screen.getByText("What you can do now")).toBeInTheDocument();
  const accept = within(notice).getByRole("button", { name: "Accept" });
  fireEvent.click(accept);
  fireEvent.click(accept);
  expect(await within(notice).findByRole("alert")).toHaveTextContent("Not available at the moment.");
  expect(sent).toBe(1);
  fail = false;
  fireEvent.click(within(notice).getByRole("button", { name: "Accept" }));
  expect(await screen.findByText("Terms of use accepted")).toHaveAttribute("role", "status");
  expect(screen.queryByRole("region", { name: "Terms of use" })).toBeNull();
  // The button went with the notice: focus is on the page, not nowhere.
  await waitFor(() => expect(screen.getByRole("main")).toHaveFocus());
  // The version is the server's: nothing is sent with the press.
  expect(body).toBe("");
});

test("an agency whose terms were accepted is not asked", async () => {
  const page = home(undefined, "2026-12-01T09:00:00Z");
  await screen.findByRole("heading", { level: 1, name: /Emma/ });
  await vi.waitFor(() => expect(page.read()).toBeGreaterThan(0));
  await new Promise((resolve) => setTimeout(resolve, 30));
  expect(screen.queryByRole("region", { name: "Terms of use" })).toBeNull();
});

test.each([
  ["staff", meFixture("agency_staff")],
  ["a tenant", meFixture("tenant")],
  ["an owner", meFixture("owner_landlord")],
  ["the admin of a suspended agency", meFixture("agency_admin", { memberships: [membershipFixture({ agency_status: "suspended" })] })],
])("%s is not asked", async (_who, me) => {
  home(me);
  await screen.findByRole("heading", { level: 1, name: /Emma/ });
  await new Promise((resolve) => setTimeout(resolve, 50));
  expect(screen.queryByRole("region", { name: "Terms of use" })).toBeNull();
});
