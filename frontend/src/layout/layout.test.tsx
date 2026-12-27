import { focusManager } from "@tanstack/react-query";
import { act, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { APP_QUERIES } from "@/lib/queryClient";
import { AppRoutes } from "@/routes";
import { meFixture, peoplePage, peopleRow, workspaceDetails, workspaceFixture } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";
import { homePath, initials, roleGroup } from "./nav";

function signIn(role: Parameters<typeof meFixture>[0]) {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))));
}

test("agency admin sees the full agency sidebar including People", async () => {
  signIn("agency_admin");
  renderWithProviders(<AppRoutes />, { route: "/home" });
  const main = await screen.findByRole("navigation", { name: "Main" });
  for (const label of ["Dashboard", "Properties", "Agreements", "Applications", "Issues", "Complaints", "People", "Get started", "Profile"]) {
    expect(within(main).getByRole("link", { name: label })).toBeInTheDocument();
  }
  expect(within(main).getByRole("link", { name: "People" })).toHaveAttribute("href", "/people");
  expect(within(main).queryByRole("link", { name: "Team" })).toBeNull();
  const tabs = screen.getByRole("navigation", { name: "Tabs" });
  expect(within(tabs).getAllByRole("link").map((a) => a.textContent)).toEqual(["Home", "Properties", "Applications", "Messages"]);
});

test("tenant navigation has tenancy items and no People", async () => {
  signIn("tenant");
  renderWithProviders(<AppRoutes />, { route: "/home" });
  const main = await screen.findByRole("navigation", { name: "Main" });
  expect(within(main).getByRole("link", { name: "My tenancy" })).toBeInTheDocument();
  expect(within(main).queryByRole("link", { name: "People" })).toBeNull();
  expect(within(main).queryByRole("link", { name: "Get started" })).toBeNull();
  const tabs = screen.getByRole("navigation", { name: "Tabs" });
  expect(within(tabs).getAllByRole("link").map((a) => a.textContent)).toEqual(["Home", "My tenancy", "Payments", "Messages"]);
  expect(within(main).getByRole("link", { name: "Issues" })).toHaveAttribute("href", "/issues");
  expect(within(main).getByRole("link", { name: "Complaints" })).toHaveAttribute("href", "/complaints");
  expect(within(main).queryByRole("link", { name: "Support" })).toBeNull();
});

test("the old support address opens Issues", async () => {
  signIn("tenant");
  renderWithProviders(<AppRoutes />, { route: "/support" });
  expect(await screen.findByRole("heading", { name: "Issues" })).toBeInTheDocument();
});

test("a phone reaches every page of the menu from More", async () => {
  signIn("agency_staff");
  renderWithProviders(<AppRoutes />, { route: "/home" });
  const tabs = await screen.findByRole("navigation", { name: "Tabs" });
  await userEvent.click(within(tabs).getByRole("button", { name: "More" }));
  const all = await screen.findByRole("dialog", { name: "All pages" });
  const inMenu = within(screen.getByRole("navigation", { name: "Main", hidden: true })).getAllByRole("link", { hidden: true }).map((a) => a.getAttribute("href"));
  expect(within(all).getAllByRole("link").map((a) => a.getAttribute("href"))).toEqual(inMenu);
  await userEvent.click(within(all).getByRole("link", { name: "Profile" }));
  expect(await screen.findByRole("heading", { level: 1, name: "Profile" })).toBeInTheDocument();
  expect(screen.queryByRole("dialog")).toBeNull();
});

test("no menu offers a page that is not built", async () => {
  signIn("landlord");
  renderWithProviders(<AppRoutes />, { route: "/documents" });
  expect(await screen.findByRole("heading", { name: "Page not found" })).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "Documents" })).toBeNull();
  expect(screen.getAllByRole("link", { name: "Applications" })[0]).toHaveAttribute("href", "/applications");
});

test("unknown routes show Not found", async () => {
  signIn("landlord");
  renderWithProviders(<AppRoutes />, { route: "/nope" });
  expect(await screen.findByRole("heading", { name: "Page not found" })).toBeInTheDocument();
});

test("helpers", () => {
  expect(initials("Emma Carter")).toBe("EC");
  expect(initials("Cher")).toBe("C");
  expect(roleGroup("agency_staff")).toBe("agency");
  expect(roleGroup("tenant")).toBe("tenant");
});

test("applicants get their own navigation and land on My applications", async () => {
  signIn("applicant");
  renderWithProviders(<AppRoutes />, { route: "/" });
  expect(await screen.findByRole("heading", { name: "My applications" })).toBeInTheDocument();
  const main = screen.getByRole("navigation", { name: "Main" });
  expect(within(main).getAllByRole("link").map((a) => a.textContent)).toEqual(["My applications", "My viewings", "Agreement", "Profile"]);
  const tabs = screen.getByRole("navigation", { name: "Tabs" });
  expect(within(tabs).getAllByRole("link").map((a) => a.textContent)).toEqual(["Applications", "Viewings", "Agreement", "Profile"]);
});

test("other roles still land on home", async () => {
  signIn("landlord");
  renderWithProviders(<AppRoutes />, { route: "/" });
  expect(await screen.findByRole("heading", { name: /Emma/ })).toBeInTheDocument();
  expect(roleGroup("applicant")).toBe("applicant");
  expect(homePath("applicant")).toBe("/my-applications");
  expect(homePath("agency")).toBe("/home");
});

function suspended(role: "agency_admin" | "agency_staff" | "tenant" | "owner_landlord", support_email: string | null) {
  const me = meFixture(role);
  me.memberships[0] = { ...me.memberships[0], agency_status: "suspended" };
  return { ...me, support_email };
}

test("a suspended workspace says so on every page, with the reason for people who manage it", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(suspended("agency_admin", "help@example.com"))),
    http.get("*/api/v1/workspaces/current", () =>
      HttpResponse.json(workspaceFixture({ status: "suspended", details: workspaceDetails({ suspension_note: "Reports about adverts" }) })),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/profile" });
  const banner = await screen.findByRole("region", { name: "Workspace suspended" });
  expect(banner).toHaveTextContent("This workspace is suspended. You can read your records but cannot change anything.");
  expect(await within(banner).findByText("Reason: Reports about adverts")).toBeInTheDocument();
  expect(banner).toHaveTextContent("Contact support: help@example.com");
  expect(within(banner).getByRole("link", { name: "help@example.com" })).toHaveAttribute("href", "mailto:help@example.com");
  // Before the page's own content, in reading order (spec 13).
  const main = screen.getByRole("main");
  expect(banner.compareDocumentPosition(main) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
});

test("with no support address the banner says to contact support in plain words", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(suspended("owner_landlord", null))),
    http.get("*/api/v1/workspaces/current", () =>
      HttpResponse.json(workspaceFixture({ kind: "self_managed", status: "suspended", details: workspaceDetails({ suspension_note: "" }) })),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/home" });
  const banner = await screen.findByRole("region", { name: "Workspace suspended" });
  expect(within(banner).getByText("Contact support.")).toBeInTheDocument();
  expect(within(banner).queryByText(/^Reason:/)).toBeNull();
});

test("a tenant or a staff member of a suspended workspace reads the banner without the reason", async () => {
  let asked = 0;
  server.use(
    http.get("*/api/v1/workspaces/current", () => {
      asked += 1;
      return HttpResponse.json(workspaceFixture());
    }),
  );
  for (const role of ["tenant", "agency_staff"] as const) {
    server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(suspended(role, "help@example.com"))));
    const view = renderWithProviders(<AppRoutes />, { route: "/profile" });
    const banner = await screen.findByRole("region", { name: "Workspace suspended" });
    expect(banner).toHaveTextContent("This workspace is suspended. You can read your records but cannot change anything.");
    expect(within(banner).queryByText(/^Reason:/)).toBeNull();
    expect(banner).not.toHaveTextContent("Contact support");
    view.unmount();
  }
  expect(asked).toBe(0);
});

test("when the reason cannot be loaded the banner still shows and offers to try again", async () => {
  let fail = true;
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(suspended("agency_admin", null))),
    http.get("*/api/v1/workspaces/current", () =>
      fail
        ? HttpResponse.json({ type: "http-error", title: "Request failed", status: 500 }, { status: 500 })
        : HttpResponse.json(workspaceFixture({ status: "suspended", details: workspaceDetails({ suspension_note: "Reports about adverts" }) })),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/profile" });
  const banner = await screen.findByRole("region", { name: "Workspace suspended" });
  expect(await within(banner).findByText(/The reason could not be loaded/)).toBeInTheDocument();
  fail = false;
  await userEvent.click(within(banner).getByRole("button", { name: "Try again" }));
  expect(await within(banner).findByText("Reason: Reports about adverts")).toBeInTheDocument();
  expect(within(banner).queryByText(/The reason could not be loaded/)).toBeNull();
});

test("an active workspace has no banner", async () => {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("agency_admin"))));
  renderWithProviders(<AppRoutes />, { route: "/profile" });
  expect(await screen.findByRole("heading", { name: "Profile" })).toBeInTheDocument();
  expect(screen.queryByRole("region", { name: "Workspace suspended" })).toBeNull();
});

const SUSPENDED_SENTENCE = "This workspace is suspended. You can read your records but cannot change anything.";

test("a write refused because the workspace was suspended a moment ago brings the banner, with no reload", async () => {
  let isSuspended = false;
  const tess = peopleRow({ membership_id: "m-tess", user_id: "u-tess", full_name: "Tess Tenant", email: "tess@example.com", role: "tenant", tenancies: 1 });
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(isSuspended ? suspended("agency_admin", "help@example.com") : meFixture("agency_admin"))),
    http.get("*/api/v1/workspaces/current", () =>
      HttpResponse.json(workspaceFixture({ status: "suspended", details: workspaceDetails({ suspension_note: "Reports about adverts" }) })),
    ),
    http.get("*/api/v1/people", () => HttpResponse.json(peoplePage([tess]))),
    http.delete("*/api/v1/members/m-tess", () => HttpResponse.json({ type: "workspace-suspended", title: "Conflict", status: 409, detail: SUSPENDED_SENTENCE }, { status: 409 })),
  );
  renderWithProviders(<AppRoutes />, { route: "/people?tab=tenants", queries: APP_QUERIES });
  const row = (await screen.findByRole("link", { name: "Tess Tenant" })).closest("li")!;
  expect(screen.queryByRole("region", { name: "Workspace suspended" })).toBeNull();
  isSuspended = true; // an operator suspends the workspace while the page is open
  await userEvent.click(within(row).getByRole("button", { name: "Remove access" }));
  const dialog = await screen.findByRole("dialog");
  await userEvent.click(within(dialog).getByRole("button", { name: "Remove access" }));
  // The refusal is the API's sentence, in the dialog; the banner and its reason follow at once.
  expect(await within(dialog).findByRole("alert")).toHaveTextContent(SUSPENDED_SENTENCE);
  const banner = await screen.findByRole("region", { name: "Workspace suspended" });
  expect(await within(banner).findByText("Reason: Reports about adverts")).toBeInTheDocument();
});

test("coming back to the window reads who the person is again, at most once a minute", async () => {
  let isSuspended = false;
  let asked = 0;
  server.use(
    http.get("*/api/v1/auth/me", () => {
      asked += 1;
      return HttpResponse.json(isSuspended ? suspended("agency_staff", null) : meFixture("agency_staff"));
    }),
  );
  // Only the clock is faked, so a minute can pass; requests and the screen run as usual.
  vi.useFakeTimers({ toFake: ["Date"] });
  const lookAway = () => act(() => focusManager.setFocused(false));
  const comeBack = () => act(() => focusManager.setFocused(true));
  try {
    // The app's own settings: no list is read again on focus, `/auth/me` alone is.
    renderWithProviders(<AppRoutes />, { route: "/profile", queries: APP_QUERIES });
    await screen.findByRole("heading", { name: "Profile" });
    isSuspended = true;
    lookAway();
    comeBack();
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(asked).toBe(1);
    vi.setSystemTime(Date.now() + 61_000);
    lookAway();
    comeBack();
    expect(await screen.findByRole("region", { name: "Workspace suspended" })).toBeInTheDocument();
    expect(asked).toBe(2);
  } finally {
    vi.useRealTimers();
    focusManager.setFocused(undefined);
  }
});
