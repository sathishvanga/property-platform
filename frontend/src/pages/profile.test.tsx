import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { delay, http, HttpResponse } from "msw";
import { externalRedirect } from "@/auth/externalRedirect";
import { AppRoutes } from "@/routes";
import { meFixture, membershipFixture, pendingInvite } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

const TWO = meFixture("landlord", {
  memberships: [
    membershipFixture({ id: "m-landlord", agency_id: "a1", agency_name: "Prime Property Management", agency_kind: "agency", role: "landlord" }),
    membershipFixture({ id: "m-tenant", agency_id: "a2", agency_name: "Riverside Lettings", agency_kind: "agency", role: "tenant" }),
  ],
  active_membership_id: "m-landlord",
});

/** The row of one workspace in the Your workspaces card. */
const workspaceRow = (name: string) => within(screen.getByRole("region", { name: "Your workspaces" })).getByText(name).closest("li")!;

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
  await userEvent.click(within(workspaceRow("Riverside Lettings")).getByRole("button", { name: "Switch" }));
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
  await userEvent.click(within(workspaceRow("Riverside Lettings")).getByRole("button", { name: "Switch" }));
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
  await screen.findByRole("region", { name: "Your workspaces" });
  const row = workspaceRow("Private landlord");
  expect(within(row).getByText("Tenant")).toBeInTheDocument();
  // Only the workspace the person owns is called "Your properties", and it is the one that is open.
  expect(within(workspaceRow("Your properties")).getByText("Current")).toBeInTheDocument();
  expect(screen.getAllByText("Your properties")).toHaveLength(1);
  await userEvent.click(within(row).getByRole("button", { name: "Switch" }));
  expect(switched).toEqual({ membership_id: "m-tenant" });
  expect(await screen.findByRole("status")).toHaveTextContent("Now viewing as Tenant");
});

test("Your workspaces lists every workspace with Current, Switch, Suspended and Leave", async () => {
  let left = 0;
  let sent: unknown;
  const me = meFixture("agency_staff", {
    memberships: [
      membershipFixture({ id: "m-staff", agency_id: "a1", role: "agency_staff" }),
      membershipFixture({ id: "m-tenant", agency_id: "a2", agency_name: "Riverside Lettings", role: "tenant", agency_status: "suspended" }),
    ],
    active_membership_id: "m-staff",
  });
  const after = { ...me, memberships: [me.memberships[1]], active_membership_id: null, permissions: [], role_lost: true };
  let askedAfterLeaving = 0;
  const own = (body: object) => () => {
    if (left) askedAfterLeaving += 1;
    return HttpResponse.json(body);
  };
  server.use(
    http.get("*/api/v1/me/notification-preferences", own({ categories: [] })),
    http.get("*/api/v1/me/notification-deliveries", own({ items: [], next_cursor: null })),
    http.get("*/api/v1/auth/me", () => HttpResponse.json(left ? after : me)),
    http.post("*/api/v1/members/leave", async ({ request }) => {
      left += 1;
      sent = await request.json();
      await delay(100);
      return new HttpResponse(null, { status: 204 });
    }),
  );
  const { queryClient } = renderWithProviders(<AppRoutes />, { route: "/profile" });
  await screen.findByRole("region", { name: "Your workspaces" });
  const mine = workspaceRow("Prime Property Management");
  expect(within(mine).getByText("Agency staff")).toBeInTheDocument();
  expect(within(mine).getByText("Current")).toBeInTheDocument();
  expect(within(mine).queryByRole("button", { name: "Switch" })).toBeNull();
  const other = workspaceRow("Riverside Lettings");
  expect(within(other).getByText("Tenant")).toBeInTheDocument();
  expect(within(other).getByText("Suspended")).toBeInTheDocument();
  expect(within(other).getByRole("button", { name: "Switch" })).toHaveAccessibleDescription("Riverside Lettings");
  expect(within(other).queryByRole("button", { name: "Leave" })).toBeNull();
  // The old card is gone.
  expect(screen.queryByRole("region", { name: "Switch role" })).toBeNull();

  queryClient.setQueryData(["properties", { q: "" }], { items: [{ id: "left-behind" }] });
  await userEvent.click(within(mine).getByRole("button", { name: "Leave" }));
  const dialog = await screen.findByRole("dialog", { name: "Leave Prime Property Management?" });
  expect(within(dialog).getByText("You will lose access at once. An admin can invite you again.")).toBeInTheDocument();
  // Staying sends nothing.
  await userEvent.click(within(dialog).getByRole("button", { name: "Stay" }));
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(left).toBe(0);
  await userEvent.click(within(mine).getByRole("button", { name: "Leave" }));
  const leave = within(await screen.findByRole("dialog")).getByRole("button", { name: "Leave" });
  fireEvent.click(leave);
  fireEvent.click(leave);
  expect(await screen.findByText("You have left Prime Property Management")).toHaveAttribute("role", "status");
  expect(left).toBe(1);
  // The request names the workspace the dialog named, so it can never leave another one (D61).
  expect(sent).toEqual({ workspace_id: "a1" });
  // The person lands where they choose what to open next, with nothing kept from the workspace they left.
  expect(await screen.findByRole("heading", { level: 1, name: "Your access has changed" })).toBeInTheDocument();
  expect(queryClient.getQueryData(["properties", { q: "" }])).toBeUndefined();
  // With no workspace open the API refuses these two: they are not asked for again (V-L8), and
  // the recent emails of the workspace that was left are not kept.
  await new Promise((resolve) => setTimeout(resolve, 50));
  expect(askedAfterLeaving).toBe(0);
  expect(queryClient.getQueryData(["me", "notification-deliveries"])).toBeUndefined();
});

test("the last admin is told why they cannot leave, in the dialog", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("agency_admin"))),
    http.post("*/api/v1/members/leave", () =>
      HttpResponse.json({ type: "conflict", title: "Conflict", status: 409, detail: "An agency must keep at least one active admin." }, { status: 409 }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/profile" });
  await userEvent.click(await screen.findByRole("button", { name: "Leave" }));
  const dialog = await screen.findByRole("dialog", { name: "Leave Prime Property Management?" });
  await userEvent.click(within(dialog).getByRole("button", { name: "Leave" }));
  expect(await within(dialog).findByRole("alert")).toHaveTextContent("An agency must keep at least one active admin.");
  expect(within(dialog).getByRole("button", { name: "Stay" })).toBeEnabled();
});

test("leaving a workspace that is no longer the open one is refused in the dialog, and nothing is left", async () => {
  // Another tab has switched to Riverside since this page was read.
  const here = meFixture("agency_staff", {
    memberships: [
      membershipFixture({ id: "m-prime", agency_id: "a1", role: "agency_staff" }),
      membershipFixture({ id: "m-river", agency_id: "a2", agency_name: "Riverside Lettings", role: "agency_staff" }),
    ],
    active_membership_id: "m-prime",
  });
  let switched = false;
  let sent: unknown;
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(switched ? { ...here, active_membership_id: "m-river" } : here)),
    http.post("*/api/v1/members/leave", async ({ request }) => {
      sent = await request.json();
      return HttpResponse.json(
        { type: "conflict", title: "Conflict", status: 409, detail: "You are now in a different workspace. Reload the page and try again." },
        { status: 409 },
      );
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/profile" });
  await screen.findByRole("region", { name: "Your workspaces" });
  await userEvent.click(within(workspaceRow("Prime Property Management")).getByRole("button", { name: "Leave" }));
  const dialog = await screen.findByRole("dialog", { name: "Leave Prime Property Management?" });
  switched = true;
  await userEvent.click(within(dialog).getByRole("button", { name: "Leave" }));
  expect(await within(dialog).findByRole("alert")).toHaveTextContent("You are now in a different workspace. Reload the page and try again.");
  expect(sent).toEqual({ workspace_id: "a1" });
  // No toast claims the person has left, and the page now shows which workspace is really open.
  expect(screen.queryByText(/You have left/)).toBeNull();
  await userEvent.click(within(dialog).getByRole("button", { name: "Stay" }));
  expect(await within(workspaceRow("Riverside Lettings")).findByText("Current")).toBeInTheDocument();
  // The Leave button that opened the question has gone with "Current": focus is on the list.
  await vi.waitFor(() => expect(screen.getByRole("list", { name: "Your workspaces" })).toHaveFocus());
});

test.each([
  ["a landlord", meFixture("landlord")],
  ["a tenant", meFixture("tenant")],
  ["an owner", meFixture("owner_landlord")],
  ["staff of a suspended agency", meFixture("agency_staff", { memberships: [membershipFixture({ role: "agency_staff", agency_status: "suspended" })] })],
])("%s is not offered Leave", async (_who, me) => {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(me)));
  renderWithProviders(<AppRoutes />, { route: "/profile" });
  const card = await screen.findByRole("region", { name: "Your workspaces" });
  expect(within(card).getByText("Current")).toBeInTheDocument();
  expect(within(card).queryByRole("button", { name: "Leave" })).toBeNull();
});

test("pending invites are offered on Profile, above the workspaces", async () => {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("tenant", { pending_invites: [pendingInvite()] }))));
  renderWithProviders(<AppRoutes />, { route: "/profile" });
  const invites = await screen.findByRole("region", { name: "Invites" });
  expect(within(invites).getByText("Prime Property Management - Agency staff, invited 20 Dec 2026")).toBeInTheDocument();
  expect(within(invites).getByText("Only accept an invite from an agent or landlord you know.")).toBeInTheDocument();
  expect(within(invites).getByRole("button", { name: "Accept" })).toBeInTheDocument();
  const workspaces = screen.getByRole("region", { name: "Your workspaces" });
  expect(invites.compareDocumentPosition(workspaces) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
});

test("the Settings card links to People, the workspace's settings and Get started by permission", async () => {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("agency_admin"))));
  const admin = renderWithProviders(<AppRoutes />, { route: "/profile" });
  const settings = await screen.findByRole("region", { name: "Settings" });
  expect(within(settings).getAllByRole("button").map((b) => b.textContent)).toEqual([
    "PeopleInvite and manage people",
    "Agency settingsYour agency's details and what your listings show",
    "Get startedThe steps to set up your workspace",
    "Manage my own propertiesLet and manage your own properties",
  ]);
  admin.unmount();
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("agency_staff"))));
  const staff = renderWithProviders(<AppRoutes />, { route: "/profile" });
  expect(within(await screen.findByRole("region", { name: "Settings" })).getAllByRole("button").map((b) => b.textContent)).toEqual([
    "PeopleInvite and manage people",
    "Manage my own propertiesLet and manage your own properties",
  ]);
  staff.unmount();
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("owner_landlord"))));
  renderWithProviders(<AppRoutes />, { route: "/profile" });
  const owner = await screen.findByRole("region", { name: "Settings" });
  expect(within(owner).getAllByRole("button").map((b) => b.textContent)).toEqual([
    "PeopleInvite and manage people",
    "Workspace settingsThe names your workspace and listings go by",
    "Get startedThe steps to set up your workspace",
  ]);
  expect(document.body.textContent).not.toMatch(/agency/i);
});
