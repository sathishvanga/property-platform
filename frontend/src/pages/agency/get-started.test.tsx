import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { delay, http, HttpResponse } from "msw";
import type { Me } from "@/api/client";
import { AppRoutes } from "@/routes";
import { gettingStarted, meFixture, workspaceDetails, workspaceFixture } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

type Role = "agency_admin" | "owner_landlord" | "agency_staff";

/** Someone in a workspace whose advertising is in the given state. */
function inWorkspace(advertising_status: string, role: Role = "agency_admin", agency_status = "active"): Me {
  const me = meFixture(role);
  return { ...me, memberships: [{ ...me.memberships[0], advertising_status, agency_status }] };
}

const WAITING = "Waiting for review. Your agency can be used now. Listings can be published once we have looked at your agency. We will email you.";

test("a new agency sees that it is waiting and what is left to set up", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(inWorkspace("waiting"))),
    http.get("*/api/v1/workspaces/current/getting-started", () => HttpResponse.json(gettingStarted(["property"]))),
  );
  renderWithProviders(<AppRoutes />, { route: "/home" });
  const notice = await screen.findByRole("region", { name: "Advertising" });
  expect(notice).toHaveTextContent(WAITING);
  expect(await within(notice).findByRole("link", { name: "Complete your agency details" })).toHaveAttribute("href", "/settings/agency");
  const card = await screen.findByRole("region", { name: "Get started" });
  expect(within(card).getByText("1 of 6 done")).toBeInTheDocument();
  const links = within(card).getAllByRole("link").map((a) => [a.textContent, a.getAttribute("href")]);
  expect(links).toEqual([
    ["Complete your agency details", "/settings/agency"],
    ["Invite your team", "/people?tab=team"],
    ["Add a landlord", "/people?tab=landlords"],
    ["Add a property", "/properties/new"],
    ["Create a tenancy and invite the tenant", "/tenancies"],
    ["Publish a listing", "/listings"],
  ]);
  // Done is said in words, on the step that is done and no other.
  const rows = within(card).getAllByRole("listitem");
  expect(rows.map((li) => li.textContent)).toEqual([
    "Complete your agency details", "Invite your team", "Add a landlord", "Add a propertyDone", "Create a tenancy and invite the tenant", "Publish a listing",
  ]);
  // The card sits above the work cards, under the notice.
  expect(notice.compareDocumentPosition(card) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
});

test("the link to the agency details goes once they are complete", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(inWorkspace("waiting"))),
    http.get("*/api/v1/workspaces/current/getting-started", () => HttpResponse.json(gettingStarted(["details"]))),
  );
  renderWithProviders(<AppRoutes />, { route: "/home" });
  const card = await screen.findByRole("region", { name: "Get started" });
  expect(within(card).getByText("1 of 6 done")).toBeInTheDocument();
  expect(within(screen.getByRole("region", { name: "Advertising" })).queryByRole("link")).toBeNull();
});

test("the list can be hidden, once, and is still under Get started in the menu", async () => {
  let dismissals = 0;
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(inWorkspace("approved"))),
    http.get("*/api/v1/workspaces/current/getting-started", () => HttpResponse.json(gettingStarted([], { dismissed: dismissals > 0 }))),
    http.post("*/api/v1/workspaces/current/getting-started/dismiss", async () => {
      dismissals += 1;
      await delay(100);
      return new HttpResponse(null, { status: 204 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/home" });
  const card = await screen.findByRole("region", { name: "Get started" });
  expect(screen.queryByRole("region", { name: "Advertising" })).toBeNull();
  await userEvent.click(within(card).getByRole("button", { name: "Hide this" }));
  const dialog = await screen.findByRole("dialog", { name: "Hide this list?" });
  // A phone has no menu: the sentence says where the list is there too.
  expect(within(dialog).getByText("You can always find this list under Get started in the menu, or on your Profile on a phone.")).toBeInTheDocument();
  await userEvent.click(within(dialog).getByRole("button", { name: "Keep it" }));
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(dismissals).toBe(0);
  await userEvent.click(within(card).getByRole("button", { name: "Hide this" }));
  const hide = within(await screen.findByRole("dialog")).getByRole("button", { name: "Hide this" });
  fireEvent.click(hide);
  fireEvent.click(hide);
  await vi.waitFor(() => expect(screen.queryByRole("region", { name: "Get started" })).toBeNull());
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(dismissals).toBe(1);
  // The card and its button are gone: focus is on the page's heading, not lost.
  await vi.waitFor(() => expect(screen.getByRole("heading", { level: 1 })).toHaveFocus());
  await userEvent.click(within(screen.getByRole("navigation", { name: "Main" })).getByRole("link", { name: "Get started" }));
  expect(await screen.findByRole("heading", { name: "Get started", level: 1 })).toBeInTheDocument();
  expect(screen.getByText("Each step is ticked when it is really done.")).toBeInTheDocument();
  expect(await screen.findByText("0 of 6 done")).toBeInTheDocument();
  expect(within(screen.getByRole("region", { name: "Steps" })).getAllByRole("link")).toHaveLength(6);
});

test("when the list cannot be hidden the API's reason is shown and the dialog stays", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(inWorkspace("approved"))),
    http.get("*/api/v1/workspaces/current/getting-started", () => HttpResponse.json(gettingStarted())),
    http.post("*/api/v1/workspaces/current/getting-started/dismiss", () =>
      HttpResponse.json({ type: "workspace-suspended", title: "Conflict", status: 409, detail: "This workspace is suspended. Nothing can be changed." }, { status: 409 }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/home" });
  await userEvent.click(await screen.findByRole("button", { name: "Hide this" }));
  const dialog = await screen.findByRole("dialog");
  await userEvent.click(within(dialog).getByRole("button", { name: "Hide this" }));
  // In the dialog, where it stays to be read: not a toast that goes by itself.
  expect(await within(dialog).findByRole("alert")).toHaveTextContent("This workspace is suspended. Nothing can be changed.");
  expect(screen.getAllByRole("alert")).toHaveLength(1);
  expect(screen.getByRole("dialog", { name: "Hide this list?" })).toBeInTheDocument();
  // Opening the question again starts without the old answer.
  await userEvent.click(within(dialog).getByRole("button", { name: "Keep it" }));
  await userEvent.click(screen.getByRole("button", { name: "Hide this" }));
  expect(within(await screen.findByRole("dialog")).queryByRole("alert")).toBeNull();
});

test("the card goes from Home when every step is done, and the page says so", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(inWorkspace("approved", "owner_landlord"))),
    http.get("*/api/v1/workspaces/current/getting-started", () =>
      HttpResponse.json(gettingStarted(["property", "tenancy", "listing"], { selfManaged: true })),
    ),
  );
  const home = renderWithProviders(<AppRoutes />, { route: "/home" });
  expect(await screen.findByRole("heading", { level: 1, name: /Emma/ })).toBeInTheDocument();
  await screen.findByRole("region", { name: "What you can do now" });
  expect(screen.queryByRole("region", { name: "Get started" })).toBeNull();
  home.unmount();
  renderWithProviders(<AppRoutes />, { route: "/get-started" });
  const steps = await screen.findByRole("region", { name: "Steps" });
  expect(within(steps).getByText("Everything is set up.")).toBeInTheDocument();
  expect(within(steps).getAllByText("Done")).toHaveLength(3);
  // A done step keeps its link: the person may want to add another.
  expect(within(steps).getByRole("link", { name: "Add a property" })).toHaveAttribute("href", "/properties/new");
});

test("the page offers a retry when the list cannot be loaded", async () => {
  let fail = true;
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(inWorkspace("approved"))),
    http.get("*/api/v1/workspaces/current/getting-started", () =>
      fail ? HttpResponse.json({ title: "Server error", status: 500 }, { status: 500 }) : HttpResponse.json(gettingStarted(["team"])),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/get-started" });
  expect(await screen.findByText("Couldn't load this list")).toBeInTheDocument();
  fail = false;
  await userEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(await screen.findByText("1 of 6 done")).toBeInTheDocument();
});

test("a refused agency reads the reason and can ask for another review, once", async () => {
  let asked = 0;
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(inWorkspace(asked ? "waiting" : "refused"))),
    http.get("*/api/v1/workspaces/current", () =>
      HttpResponse.json(workspaceFixture({ advertising_status: "refused", details: workspaceDetails({ advertising_note: "Add your redress scheme" }) })),
    ),
    http.post("*/api/v1/workspaces/current/advertising-review", async () => {
      asked += 1;
      await delay(100);
      return HttpResponse.json(workspaceFixture({ advertising_status: "waiting" }));
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/home" });
  const notice = await screen.findByRole("region", { name: "Advertising" });
  expect(notice).toHaveTextContent("Your agency cannot advertise yet.");
  expect(await within(notice).findByText("Reason: Add your redress scheme")).toBeInTheDocument();
  expect(within(notice).getByRole("link", { name: "Open agency settings" })).toHaveAttribute("href", "/settings/agency");
  const ask = within(notice).getByRole("button", { name: "Ask for another review" });
  fireEvent.click(ask);
  fireEvent.click(ask);
  expect(await screen.findByText("Review requested")).toHaveAttribute("role", "status");
  expect(screen.getByRole("region", { name: "Advertising" })).toHaveTextContent(WAITING);
  expect(screen.queryByRole("button", { name: "Ask for another review" })).toBeNull();
  expect(asked).toBe(1);
});

test("a refused review request shows the API's reason; a reason that fails to load can be tried again", async () => {
  let fail = true;
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(inWorkspace("refused"))),
    http.get("*/api/v1/workspaces/current", () =>
      fail
        ? HttpResponse.json({ title: "Server error", status: 500 }, { status: 500 })
        : HttpResponse.json(workspaceFixture({ advertising_status: "refused", details: workspaceDetails({ advertising_note: "The name is too close to another agency's" }) })),
    ),
    http.post("*/api/v1/workspaces/current/advertising-review", () =>
      HttpResponse.json({ type: "conflict", title: "Conflict", status: 409, detail: "A review has already been asked for." }, { status: 409 }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/home" });
  const notice = await screen.findByRole("region", { name: "Advertising" });
  expect(await within(notice).findByText(/The reason could not be loaded\./)).toBeInTheDocument();
  fail = false;
  await userEvent.click(within(notice).getByRole("button", { name: "Try again" }));
  expect(await within(notice).findByText("Reason: The name is too close to another agency's")).toBeInTheDocument();
  await userEvent.click(within(notice).getByRole("button", { name: "Ask for another review" }));
  // In the notice, beside the button that was pressed.
  expect(await within(notice).findByRole("alert")).toHaveTextContent("A review has already been asked for.");
  expect(screen.getAllByRole("alert")).toHaveLength(1);
  expect(within(notice).getByRole("button", { name: "Ask for another review" })).toBeEnabled();
});

test("an owner reads about the name on their listings and never the word agency", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(inWorkspace("waiting", "owner_landlord"))),
    http.get("*/api/v1/workspaces/current/getting-started", () => HttpResponse.json(gettingStarted([], { selfManaged: true }))),
  );
  const waiting = renderWithProviders(<AppRoutes />, { route: "/home" });
  const notice = await screen.findByRole("region", { name: "Advertising" });
  expect(notice).toHaveTextContent(
    "Waiting for review. The name shown on your listings is being looked at. Your listings are off the public site until then.",
  );
  const card = await screen.findByRole("region", { name: "Get started" });
  expect(within(card).getByText("0 of 3 done")).toBeInTheDocument();
  expect(within(notice).queryByRole("link")).toBeNull();
  expect(notice).not.toHaveTextContent(/agency/i);
  expect(card).not.toHaveTextContent(/agency/i);
  expect(within(screen.getByRole("navigation", { name: "Main" })).getByRole("link", { name: "Get started" })).toHaveAttribute("href", "/get-started");
  waiting.unmount();

  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(inWorkspace("refused", "owner_landlord"))),
    http.get("*/api/v1/workspaces/current", () =>
      HttpResponse.json(workspaceFixture({ kind: "self_managed", advertising_status: "refused", details: workspaceDetails({ advertising_note: "Use your own name" }) })),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/home" });
  const refused = await screen.findByRole("region", { name: "Advertising" });
  expect(refused).toHaveTextContent("Your listings cannot be advertised yet.");
  expect(await within(refused).findByText("Reason: Use your own name")).toBeInTheDocument();
  expect(within(refused).getByRole("link", { name: "Open workspace settings" })).toHaveAttribute("href", "/settings/agency");
  expect(refused).not.toHaveTextContent(/agency/i);
});

test("staff see no notice, no card and no menu item, and cannot open the page", async () => {
  let asked = 0;
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(inWorkspace("waiting", "agency_staff"))),
    http.get("*/api/v1/workspaces/current/getting-started", () => {
      asked += 1;
      return HttpResponse.json(gettingStarted());
    }),
  );
  const home = renderWithProviders(<AppRoutes />, { route: "/home" });
  expect(await screen.findByRole("heading", { level: 1, name: /Emma/ })).toBeInTheDocument();
  await screen.findByRole("region", { name: "What you can do now" });
  expect(screen.queryByRole("region", { name: "Advertising" })).toBeNull();
  expect(screen.queryByRole("region", { name: "Get started" })).toBeNull();
  expect(screen.queryByRole("link", { name: "Get started" })).toBeNull();
  home.unmount();
  renderWithProviders(<AppRoutes />, { route: "/get-started" });
  expect(await screen.findByRole("heading", { level: 1, name: "You don't have access to this page" })).toBeInTheDocument();
  expect(asked).toBe(0);
});

test("a suspended workspace shows its banner, and neither the advertising notice nor the Get started card", async () => {
  let asked = 0;
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(inWorkspace("waiting", "agency_admin", "suspended"))),
    http.get("*/api/v1/workspaces/current/getting-started", () => {
      asked += 1;
      return HttpResponse.json(gettingStarted(["property"]));
    }),
  );
  const home = renderWithProviders(<AppRoutes />, { route: "/home" });
  expect(await screen.findByRole("region", { name: "Workspace suspended" })).toBeInTheDocument();
  await screen.findByRole("region", { name: "What you can do now" });
  expect(screen.queryByRole("region", { name: "Advertising" })).toBeNull();
  // No step can be done while suspended, and the banner already takes the top of the page.
  expect(screen.queryByRole("region", { name: "Get started" })).toBeNull();
  expect(asked).toBe(0);
  // The page in the menu is still there to read.
  home.unmount();
  renderWithProviders(<AppRoutes />, { route: "/get-started" });
  expect(await screen.findByText("1 of 6 done")).toBeInTheDocument();
});
