import { act, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { delay, http, HttpResponse } from "msw";
import type { Me } from "@/api/client";
import { isSelfManaged, membershipTitle } from "@/auth/workspace";
import { AppRoutes } from "@/routes";
import { OWNER_MEMBERSHIP, meFixture, workspaceCreatedFixture } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";
import { validateWorkspace } from "./StartWorkspace";

const NO_ACCESS = meFixture("tenant", { memberships: [], active_membership_id: null, permissions: [] });
const OWNER_ACTIVE = meFixture("owner_landlord", { memberships: [OWNER_MEMBERSHIP], active_membership_id: OWNER_MEMBERSHIP.id });

/** /me answers `before` until the switch, then `after`. Records the create and switch bodies. */
function workspaceApi({ before, after, create }: { before: Me; after: Me; create?: () => Response }) {
  const calls = { created: null as unknown, switched: null as unknown, csrf: "" };
  let switched = false;
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(switched ? after : before)),
    http.post("*/api/v1/workspaces", async ({ request }) => {
      calls.created = await request.json();
      calls.csrf = request.headers.get("X-CSRF-Token") ?? "";
      return create ? create() : HttpResponse.json(workspaceCreatedFixture(), { status: 201 });
    }),
    http.post("*/api/v1/auth/switch-membership", async ({ request }) => {
      calls.switched = await request.json();
      switched = true;
      return new HttpResponse(null, { status: 204 });
    }),
  );
  return calls;
}

test("validateWorkspace mirrors the API limits", () => {
  expect(validateWorkspace({ name: "My properties", public_label: "Private landlord" })).toEqual({});
  expect(validateWorkspace({ name: " ", public_label: "" })).toEqual({
    name: "Enter a workspace name",
    public_label: "Enter the name shown on listings",
  });
  expect(validateWorkspace({ name: "x".repeat(121), public_label: "y".repeat(81) })).toEqual({
    name: "Use 120 characters or fewer",
    public_label: "Use 80 characters or fewer",
  });
});

test("helpers read the active membership's kind", () => {
  expect(isSelfManaged(OWNER_ACTIVE)).toBe(true);
  expect(isSelfManaged(meFixture("agency_admin"))).toBe(false);
  expect(isSelfManaged(NO_ACCESS)).toBe(false);
  expect(membershipTitle(OWNER_MEMBERSHIP)).toBe("Your properties");
  expect(membershipTitle(meFixture("landlord").memberships[0])).toBe("Landlord · Prime Property Management");
});

test("a user with no access starts a workspace from the access screen and lands on the dashboard", async () => {
  const calls = workspaceApi({ before: NO_ACCESS, after: OWNER_ACTIVE });
  renderWithProviders(<AppRoutes />, { route: "/home" });
  await userEvent.click(await screen.findByRole("button", { name: "Manage my own properties" }));
  const heading = await screen.findByRole("heading", { level: 1, name: "Start managing your properties" });
  expect(heading).toHaveFocus();
  expect(screen.getByLabelText("Workspace name")).toHaveValue("My properties");
  expect(screen.getByLabelText("Name shown on listings")).toHaveValue("Private landlord");
  await userEvent.clear(screen.getByLabelText("Workspace name"));
  await userEvent.type(screen.getByLabelText("Workspace name"), "  Carter lettings  ");
  await userEvent.click(screen.getByRole("button", { name: "Create workspace" }));
  expect(await screen.findByRole("heading", { level: 1, name: /Emma/ })).toBeInTheDocument();
  expect(calls.created).toEqual({ name: "Carter lettings", public_label: "Private landlord" });
  expect(calls.csrf).toBe("csrf-test");
  expect(calls.switched).toEqual({ membership_id: OWNER_MEMBERSHIP.id });
  expect(screen.getAllByText("My properties").length).toBeGreaterThan(0);
});

test("empty fields are refused before calling the API", async () => {
  const calls = workspaceApi({ before: NO_ACCESS, after: OWNER_ACTIVE });
  renderWithProviders(<AppRoutes />, { route: "/start-workspace" });
  await userEvent.clear(await screen.findByLabelText("Workspace name"));
  await userEvent.clear(screen.getByLabelText("Name shown on listings"));
  await userEvent.click(screen.getByRole("button", { name: "Create workspace" }));
  expect(screen.getByLabelText("Workspace name")).toHaveFocus();
  expect(screen.getByLabelText("Workspace name")).toHaveAccessibleDescription(/Enter a workspace name/);
  expect(screen.getByLabelText("Name shown on listings")).toHaveAttribute("aria-invalid", "true");
  expect(calls.created).toBeNull();
});

test("server validation errors land on the matching field", async () => {
  workspaceApi({
    before: NO_ACCESS,
    after: OWNER_ACTIVE,
    create: () =>
      HttpResponse.json(
        { type: "validation-error", title: "Invalid request", status: 422, errors: [{ loc: ["body", "public_label"], msg: "Use plain text" }] },
        { status: 422 },
      ),
  });
  renderWithProviders(<AppRoutes />, { route: "/start-workspace" });
  await userEvent.click(await screen.findByRole("button", { name: "Create workspace" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Check the highlighted fields and try again.");
  expect(screen.getByLabelText("Name shown on listings")).toHaveAccessibleDescription(/Use plain text/);
});

test("a workspace that already exists is opened instead of failing", async () => {
  let refetched = false;
  const calls = { switched: null as unknown };
  let switched = false;
  server.use(
    http.get("*/api/v1/auth/me", () => {
      if (switched) return HttpResponse.json(OWNER_ACTIVE);
      // The first /me predates the workspace; the refetch after the 409 includes it.
      const me = refetched ? { ...NO_ACCESS, memberships: [OWNER_MEMBERSHIP] } : NO_ACCESS;
      return HttpResponse.json(me);
    }),
    http.post("*/api/v1/workspaces", () => {
      refetched = true;
      return HttpResponse.json(
        { type: "workspace-exists", title: "Conflict", status: 409, detail: "You already have a workspace for your properties" },
        { status: 409 },
      );
    }),
    http.post("*/api/v1/auth/switch-membership", async ({ request }) => {
      calls.switched = await request.json();
      switched = true;
      return new HttpResponse(null, { status: 204 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/start-workspace" });
  await userEvent.click(await screen.findByRole("button", { name: "Create workspace" }));
  expect(await screen.findByRole("heading", { level: 1, name: /Emma/ })).toBeInTheDocument();
  expect(calls.switched).toEqual({ membership_id: OWNER_MEMBERSHIP.id });
});

test("other conflicts are shown, not treated as an existing workspace", async () => {
  workspaceApi({
    before: NO_ACCESS,
    after: OWNER_ACTIVE,
    create: () =>
      HttpResponse.json({ type: "conflict", title: "Conflict", status: 409, detail: "Someone else changed this at the same time. Please try again." }, { status: 409 }),
  });
  renderWithProviders(<AppRoutes />, { route: "/start-workspace" });
  await userEvent.click(await screen.findByRole("button", { name: "Create workspace" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Someone else changed this at the same time.");
});

test("a user who already owns a workspace is offered to open it", async () => {
  const calls = workspaceApi({ before: { ...NO_ACCESS, memberships: [OWNER_MEMBERSHIP] }, after: OWNER_ACTIVE });
  renderWithProviders(<AppRoutes />, { route: "/start-workspace" });
  expect(await screen.findByText("You already manage your own properties")).toBeInTheDocument();
  expect(screen.queryByLabelText("Workspace name")).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Open your properties" }));
  expect(await screen.findByRole("heading", { level: 1, name: /Emma/ })).toBeInTheDocument();
  expect(calls.switched).toEqual({ membership_id: OWNER_MEMBERSHIP.id });
});

test("the profile links to starting a workspace and the switcher names it", async () => {
  const agencyLandlord = meFixture("landlord");
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(agencyLandlord)));
  const first = renderWithProviders(<AppRoutes />, { route: "/profile" });
  const settings = await screen.findByRole("region", { name: "Settings" });
  expect(within(settings).getByRole("button", { name: /Manage my own properties/ })).toBeInTheDocument();
  first.unmount();

  const both = meFixture("landlord", { memberships: [agencyLandlord.memberships[0], OWNER_MEMBERSHIP] });
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(both)),
    http.post("*/api/v1/auth/switch-membership", () => new HttpResponse(null, { status: 204 })),
  );
  renderWithProviders(<AppRoutes />, { route: "/profile" });
  const switcher = await screen.findByRole("region", { name: "Your workspaces" });
  expect(screen.queryByRole("button", { name: /Manage my own properties/ })).toBeNull();
  const own = within(switcher).getByText("Your properties").closest("li")!;
  expect(within(own).getByText("Owner · My properties")).toBeInTheDocument();
  await userEvent.click(within(own).getByRole("button", { name: "Switch" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Now viewing your properties");
});

test("the form has a way back and says beforehand which names are looked at", async () => {
  workspaceApi({ before: NO_ACCESS, after: OWNER_ACTIVE });
  renderWithProviders(<AppRoutes />, { route: "/start-workspace" });
  expect(await screen.findByRole("link", { name: "Back" })).toHaveAttribute("href", "/");
  expect(screen.getByLabelText("Name shown on listings")).toHaveAccessibleDescription(
    "Applicants see this instead of your name. Private landlord can be used straight away. We look at any other name, such as a business name, before your adverts are shown.",
  );
});

test("a multiple press creates one workspace", async () => {
  let created = 0;
  workspaceApi({ before: NO_ACCESS, after: OWNER_ACTIVE });
  server.use(
    http.post("*/api/v1/workspaces", async () => {
      created += 1;
      await delay(100);
      return HttpResponse.json(workspaceCreatedFixture(), { status: 201 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/start-workspace" });
  const form = (await screen.findByLabelText("Workspace name")).closest("form")!;
  // All three in one tick, before the button can be drawn as busy.
  act(() => {
    for (let i = 0; i < 3; i += 1) form.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
  });
  expect(await screen.findByRole("heading", { level: 1, name: /Emma/ })).toBeInTheDocument();
  expect(created).toBe(1);
});
