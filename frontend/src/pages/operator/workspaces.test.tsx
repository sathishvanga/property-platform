import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { delay, http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { OPERATOR_OVERVIEW, OPERATOR_PERMS, operatorLandlordWorkspace, operatorMe, operatorWorkspace, pendingInvite, type Schemas } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";
import { actionResult, countsLine, validateReason } from "./labels";

type Workspace = Schemas["OperatorWorkspaceOut"];

const REASON = "Details read and the name is theirs";
const VIEW_ONLY = OPERATOR_PERMS.filter((p) => p !== "platform.workspaces.manage");
const PAGE = "/operator/workspaces/ws-prime";
const API = "/api/v1/operator/workspaces";

const refusal = (detail: string, type = "conflict") => HttpResponse.json({ type, title: "Conflict", status: 409, detail }, { status: 409 });

/** The console's API over one workspace. Each write changes it as the real one does and is kept
 * in `sent`; `seen` is every query of the list. */
function consoleApi(workspace: Workspace = operatorWorkspace(), me = operatorMe()) {
  const seen: Record<string, string>[] = [];
  const sent: { path: string; body: Record<string, unknown> }[] = [];
  const state = { current: workspace, items: [workspace] as Workspace[], total_pages: 1 };
  const act =
    (change: (body: Record<string, unknown>) => Partial<Workspace>, status = 200, invite_email_sent: boolean | null = null) =>
    async ({ request }: { request: Request }) => {
      const body = (await request.json()) as Record<string, unknown>;
      sent.push({ path: new URL(request.url).pathname, body });
      state.current = { ...state.current, ...change(body) };
      return HttpResponse.json({ workspace: state.current, emails_sent: invite_email_sent ? 0 : 2, emails_failed: 0, invite_email_sent }, { status });
    };
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(me)),
    http.get("*/api/v1/operator/overview", () => HttpResponse.json(OPERATOR_OVERVIEW)),
    http.get(`*${API}`, ({ request }) => {
      const query = Object.fromEntries(new URL(request.url).searchParams);
      seen.push(query);
      return HttpResponse.json({ items: state.items, page: Number(query.page), total: state.items.length, total_pages: state.total_pages });
    }),
    http.get(`*${API}/ws-prime`, () => HttpResponse.json(state.current)),
    http.post(`*${API}/ws-prime/advertising`, act((body) => ({ advertising_status: body.decision === "approve" ? "approved" : "refused", advertising_note: body.decision === "refuse" ? String(body.reason) : "" }))),
    http.post(`*${API}/ws-prime/suspend`, act((body) => ({ status: "suspended", suspension_note: String(body.reason) }))),
    http.post(`*${API}/ws-prime/reinstate`, act(() => ({ status: "active", suspension_note: "" }))),
    http.post(
      `*${API}/ws-prime/admins`,
      act((body) => ({ people: [...state.current.people, { user_id: "u-new", full_name: String(body.full_name), email: String(body.email), role: "agency_admin", state: "invited" }] })),
    ),
    http.post(`*${API}`, act(() => ({}), 201, true)),
  );
  return { seen, sent, state };
}

test("the words of a reason, a result and the counts", () => {
  expect(validateReason("too short")).toBe("Give a reason of at least 10 characters");
  expect(validateReason(`  ${"x".repeat(9)}  `)).toBe("Give a reason of at least 10 characters");
  expect(validateReason(REASON)).toBeUndefined();
  expect(validateReason("x".repeat(501))).toBe("Enter up to 500 characters");
  expect(actionResult({ emails_sent: 2, emails_failed: 0 })).toBe("Done. 2 emails sent.");
  expect(actionResult({ emails_sent: 1, emails_failed: 0 })).toBe("Done. 1 email sent.");
  expect(actionResult({ emails_sent: 1, emails_failed: 1 })).toBe("Done. 1 email sent, 1 could not be sent.");
  expect(countsLine(operatorWorkspace())).toBe("1 admin - 2 staff - 14 properties - 9 active tenancies - 0 live listings");
  expect(countsLine({ admins: 2, staff: 1, properties: 1, active_tenancies: 1, live_listings: 1 })).toBe("2 admins - 1 staff - 1 property - 1 active tenancy - 1 live listing");
});

test("an operator with no membership lands on Overview and sees the whole menu", async () => {
  consoleApi();
  renderWithProviders(<AppRoutes />, { route: "/" });
  expect(await screen.findByRole("heading", { name: "Overview", level: 1 })).toBeInTheDocument();
  const menu = screen.getByRole("navigation", { name: "Operator" });
  expect(within(menu).getAllByRole("link").map((a) => a.textContent)).toEqual(["Overview", "Agencies", "Reports", "Listings", "Accounts", "Activity", "Operators"]);
  expect(within(menu).getByRole("link", { name: "Overview" })).toHaveAttribute("aria-current", "page");
  expect(within(menu).getByRole("link", { name: "Agencies" })).not.toHaveAttribute("aria-current");
  // Each tile is a link whose words carry the count (spec 13).
  const tile = (name: string) => screen.getByRole("link", { name });
  // A tile that counts active workspaces opens a list of active ones, so the two numbers agree.
  expect(await screen.findByRole("link", { name: "Agencies - 12 active" })).toHaveAttribute("href", "/operator/workspaces?kind=agency&status=active");
  expect(tile("Private landlords - 30 active")).toHaveAttribute("href", "/operator/workspaces?kind=self_managed&status=active");
  expect(tile("Waiting to advertise - 3")).toHaveAttribute("href", "/operator/workspaces?tab=waiting");
  expect(tile("Listings with open reports - 2")).toHaveAttribute("href", "/operator/reports");
  expect(tile("New in the last 7 days - 4")).toHaveAttribute("href", "/operator/workspaces?created_days=7");
  expect(tile("New in the last 30 days - 9")).toHaveAttribute("href", "/operator/workspaces?created_days=30");
  expect(tile("Suspended - 1")).toHaveAttribute("href", "/operator/workspaces?tab=suspended");
  // What waits for an operator comes first.
  const queues = within(screen.getByRole("region", { name: "Waiting for an operator" })).getAllByRole("link");
  expect(queues.map((a) => a.textContent)).toEqual(["Waiting to advertise - 3", "Listings with open reports - 2"]);
  expect(within(screen.getByRole("region", { name: "Workspaces" })).getAllByRole("link")).toHaveLength(5);
  expect(screen.getByText("Counts only. Nothing here opens a workspace's records.")).toBeInTheDocument();
});

test("an overview that cannot be loaded offers a retry", async () => {
  consoleApi();
  let fail = true;
  server.use(http.get("*/api/v1/operator/overview", () => (fail ? HttpResponse.json({ type: "server-error", title: "Server error", status: 500 }, { status: 500 }) : HttpResponse.json(OPERATOR_OVERVIEW))));
  renderWithProviders(<AppRoutes />, { route: "/operator" });
  expect(await screen.findByText("Couldn't load this page")).toBeInTheDocument();
  fail = false;
  await userEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(await screen.findByRole("link", { name: "Waiting to advertise - 3" })).toBeInTheDocument();
});

test("on a small screen the menu sits behind one button and closes when a page is chosen", async () => {
  consoleApi();
  renderWithProviders(<AppRoutes />, { route: "/operator" });
  const button = await screen.findByRole("button", { name: "Menu" });
  expect(button).toHaveAttribute("aria-expanded", "false");
  await userEvent.click(button);
  expect(button).toHaveAttribute("aria-expanded", "true");
  expect(button).toHaveAttribute("aria-controls", screen.getByRole("navigation", { name: "Operator" }).id);
  await userEvent.click(within(screen.getByRole("navigation", { name: "Operator" })).getByRole("link", { name: "Agencies" }));
  expect(await screen.findByRole("heading", { name: "Agencies and landlords", level: 1 })).toBeInTheDocument();
  expect(button).toHaveAttribute("aria-expanded", "false");
  // The link that was pressed is hidden with the menu: focus is on the page that opened, not lost.
  expect(screen.getByRole("main")).toHaveFocus();
});

test("an operator with an invite waiting sees it on Overview, with its own Accept", async () => {
  const invite = pendingInvite({ role: "agency_admin" });
  consoleApi(operatorWorkspace(), { ...operatorMe(), pending_invites: [invite] });
  let body: unknown = null;
  server.use(
    http.post("*/api/v1/auth/me/invites/accept", async ({ request }) => {
      body = await request.json();
      return refusal("This workspace is suspended, so the invite cannot be accepted yet. You can accept it once the workspace is reinstated.", "workspace-suspended");
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/operator" });
  const card = await screen.findByRole("region", { name: "Invites" });
  expect(within(card).getByText("Only accept an invite from an agent or landlord you know.")).toBeInTheDocument();
  await userEvent.click(within(card).getByRole("button", { name: "Accept" }));
  expect(await within(card).findByRole("alert")).toHaveTextContent("This workspace is suspended, so the invite cannot be accepted yet.");
  expect(body).toEqual({ membership_id: invite.membership_id });
});

test("the agencies list filters by tab, kind and search, and shows counts only", async () => {
  const { seen } = consoleApi();
  renderWithProviders(<AppRoutes />, { route: "/operator/workspaces?tab=waiting" });
  expect(await screen.findByRole("heading", { name: "Agencies and landlords", level: 1 })).toBeInTheDocument();
  const link = await screen.findByRole("link", { name: "Prime Property Management" });
  expect(link).toHaveAttribute("href", PAGE);
  const row = link.closest("li")!;
  expect(within(row).getByText("Agency")).toBeInTheDocument();
  expect(within(row).getByText("Active")).toBeInTheDocument();
  expect(within(row).getByText("Waiting")).toBeInTheDocument();
  expect(within(row).getByText("Name shown on listings: Prime Lettings")).toBeInTheDocument();
  expect(within(row).getByText("Created 20 Dec 2026")).toBeInTheDocument();
  expect(within(row).getByText("1 admin - 2 staff - 14 properties - 9 active tenancies - 0 live listings")).toBeInTheDocument();
  expect(within(row).getByText("Last team sign-in 22 Dec 2026")).toBeInTheDocument();
  expect(screen.getByRole("status")).toHaveTextContent("1 workspace, oldest first");
  expect(seen[0]).toEqual({ advertising: "waiting", page: "1" });

  const tabs = screen.getByRole("navigation", { name: "Workspaces" });
  expect(within(tabs).getAllByRole("link").map((a) => a.textContent)).toEqual(["All", "Waiting to advertise (3)", "Suspended"]);
  expect(within(tabs).getByRole("link", { name: "Waiting to advertise (3)" })).toHaveAttribute("aria-current", "page");
  expect(within(tabs).getByRole("link", { name: "All" })).not.toHaveAttribute("aria-current");

  await userEvent.selectOptions(screen.getByLabelText("Kind"), "Private landlords");
  await waitFor(() => expect(seen.at(-1)).toEqual({ advertising: "waiting", kind: "self_managed", page: "1" }));
  // A tab keeps the kind that was chosen.
  expect(within(tabs).getByRole("link", { name: "Suspended" })).toHaveAttribute("href", "/operator/workspaces?tab=suspended&kind=self_managed");

  // One letter is not a search; from two the list is asked again, once the typing stops.
  const search = screen.getByRole("searchbox", { name: "Search by name, or an admin's exact email" });
  const before = seen.length;
  await userEvent.type(search, "p");
  await act(() => new Promise((done) => setTimeout(done, 400)));
  expect(seen).toHaveLength(before);
  await userEvent.type(search, "rime ");
  await waitFor(() => expect(seen.at(-1)).toEqual({ advertising: "waiting", kind: "self_managed", q: "prime", page: "1" }));
  expect(seen).toHaveLength(before + 1);

  expect(screen.getByRole("link", { name: "Create an agency" })).toHaveAttribute("href", "/operator/workspaces/new");
  await userEvent.click(within(tabs).getByRole("link", { name: "Suspended" }));
  await waitFor(() => expect(seen.at(-1)).toEqual({ status: "suspended", kind: "self_managed", q: "prime", page: "1" }));
});

test("a private landlord goes by the owner's name, and a new name on listings is shown", async () => {
  const api = consoleApi();
  api.state.items = [
    operatorLandlordWorkspace(),
    operatorLandlordWorkspace({ id: "ws-ito", owner_name: "Ken Ito", public_label: "Ito Homes", advertising_status: "waiting", last_team_sign_in: null, status: "suspended" }),
  ];
  renderWithProviders(<AppRoutes />, { route: "/operator/workspaces?kind=self_managed" });
  const jane = (await screen.findByRole("link", { name: "Jane Carter" })).closest("li")!;
  expect(within(jane).getAllByText("Private landlord")).toHaveLength(2); // the kind, and the line under the name
  expect(within(jane).getByText("Can advertise")).toBeInTheDocument();
  expect(within(jane).queryByText(/Name shown on listings/)).toBeNull();
  expect(within(jane).getByText("1 admin - 0 staff - 2 properties - 1 active tenancy - 1 live listing")).toBeInTheDocument();
  const ken = screen.getByRole("link", { name: "Ken Ito" }).closest("li")!;
  expect(within(ken).getByText("Name shown on listings: Ito Homes")).toBeInTheDocument();
  expect(within(ken).getByText("Suspended")).toBeInTheDocument();
  expect(within(ken).getByText("Waiting")).toBeInTheDocument();
  expect(within(ken).getByText("No team sign-in yet")).toBeInTheDocument();
  expect(screen.getByLabelText("Kind")).toHaveValue("self_managed");
  expect(api.seen[0]).toEqual({ kind: "self_managed", page: "1" });
  expect(screen.getByRole("status")).toHaveTextContent("2 workspaces, newest first");
});

test("the list says what it is narrowed to, pages, and says when nothing matches", async () => {
  const api = consoleApi(operatorWorkspace(), operatorMe(false, VIEW_ONLY));
  api.state.total_pages = 3;
  renderWithProviders(<AppRoutes />, { route: "/operator/workspaces?created_days=7&page=2" });
  expect(await screen.findByText("Created in the last 7 days.")).toBeInTheDocument();
  expect(api.seen[0]).toEqual({ created_days: "7", page: "2" });
  expect(screen.getByRole("link", { name: "Show all" })).toHaveAttribute("href", "/operator/workspaces");
  // Without the right to change workspaces there is nothing to create.
  expect(screen.queryByRole("link", { name: "Create an agency" })).toBeNull();
  const pages = await screen.findByRole("navigation", { name: "Pages" });
  expect(within(pages).getByText("Page 2 of 3")).toBeInTheDocument();
  await userEvent.click(within(pages).getByRole("button", { name: "Next" }));
  await waitFor(() => expect(api.seen.at(-1)).toEqual({ created_days: "7", page: "3" }));
  expect(await within(pages).findByText("Page 3 of 3")).toBeInTheDocument();
  expect(within(pages).getByRole("button", { name: "Next" })).toBeDisabled();
  await userEvent.click(within(pages).getByRole("button", { name: "Previous" }));
  await waitFor(() => expect(api.seen.at(-1)).toEqual({ created_days: "7", page: "2" }));

  api.state.items = [];
  api.state.total_pages = 0;
  await userEvent.click(screen.getByRole("link", { name: "Show all" }));
  expect(await screen.findByText("No workspaces match")).toBeInTheDocument();
  expect(api.seen.at(-1)).toEqual({ page: "1" });
  // A number of days the API does not take is dropped, not sent.
  expect(screen.queryByText(/Created in the last/)).toBeNull();
});

test("a list opened from a tile shows active workspaces only, and says so", async () => {
  const { seen } = consoleApi();
  renderWithProviders(<AppRoutes />, { route: "/operator/workspaces?kind=agency&status=active" });
  expect(await screen.findByText("Active workspaces only.")).toBeInTheDocument();
  expect(seen[0]).toEqual({ status: "active", kind: "agency", page: "1" });
  expect(screen.getByRole("link", { name: "Show suspended too" })).toHaveAttribute("href", "/operator/workspaces?kind=agency");
  // Another kind keeps the list to active ones; another tab is its own list.
  await userEvent.selectOptions(screen.getByLabelText("Kind"), "Private landlords");
  await waitFor(() => expect(seen.at(-1)).toEqual({ status: "active", kind: "self_managed", page: "1" }));
  expect(within(screen.getByRole("navigation", { name: "Workspaces" })).getByRole("link", { name: "Suspended" })).toHaveAttribute("href", "/operator/workspaces?tab=suspended&kind=self_managed");
  await userEvent.click(screen.getByRole("link", { name: "Show suspended too" }));
  await waitFor(() => expect(seen.at(-1)).toEqual({ kind: "self_managed", page: "1" }));
  expect(screen.queryByText("Active workspaces only.")).toBeNull();
});

test("a page number past the end of the list goes to the last page, not to an empty list", async () => {
  const seen: string[] = [];
  consoleApi();
  server.use(
    http.get(`*${API}`, ({ request }) => {
      const page = Number(new URL(request.url).searchParams.get("page"));
      seen.push(`page ${page}`);
      // The API does not clamp the page: past the end it answers no rows and the real total.
      return HttpResponse.json({ items: page === 1 ? [operatorWorkspace()] : [], page, total: 25, total_pages: 1 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/operator/workspaces?tab=waiting&page=2" });
  expect(await screen.findByRole("link", { name: "Prime Property Management" })).toBeInTheDocument();
  expect(screen.queryByText("No workspaces match")).toBeNull();
  expect(seen).toEqual(["page 2", "page 1"]);
  expect(screen.getByRole("status")).toHaveTextContent("25 workspaces, oldest first");
});

test("another tab never shows the rows of the tab before while it loads", async () => {
  consoleApi();
  server.use(
    http.get(`*${API}`, async ({ request }) => {
      const suspended = new URL(request.url).searchParams.get("status") === "suspended";
      if (suspended) await delay(150);
      return HttpResponse.json({ items: suspended ? [] : [operatorWorkspace()], page: 1, total: suspended ? 0 : 1, total_pages: suspended ? 0 : 1 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/operator/workspaces" });
  expect(await screen.findByRole("link", { name: "Prime Property Management" })).toBeInTheDocument();
  await userEvent.click(within(screen.getByRole("navigation", { name: "Workspaces" })).getByRole("link", { name: "Suspended" }));
  // The rows of "All" are links to workspaces that are not suspended: they go at once.
  expect(screen.queryByRole("link", { name: "Prime Property Management" })).toBeNull();
  expect(await screen.findByText("No workspace is suspended.")).toBeInTheDocument();
});

test("a list that cannot be loaded offers a retry, and the API's reason is shown", async () => {
  consoleApi();
  let fail = true;
  server.use(http.get(`*${API}`, () => (fail ? HttpResponse.json({ type: "server-error", title: "Server error", status: 500, detail: "The list is not available at the moment." }, { status: 500 }) : HttpResponse.json({ items: [], page: 1, total: 0, total_pages: 0 }))));
  renderWithProviders(<AppRoutes />, { route: "/operator/workspaces?created_days=14" });
  expect(await screen.findByText("Couldn't load this list")).toBeInTheDocument();
  expect(screen.getByText("The list is not available at the moment.")).toBeInTheDocument();
  expect(screen.queryByText(/Created in the last/)).toBeNull();
  fail = false;
  await userEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(await screen.findByText("No workspaces match")).toBeInTheDocument();
});

test("the workspace page shows what the agent stated and warns about a shared name", async () => {
  consoleApi(
    operatorWorkspace({
      same_name_workspaces: 2,
      redress_scheme: null,
      redress_number: "",
      office_address: "",
      terms_accepted_at: null,
      listings: [
        { slug: "k3J9xQ2mP0aZ", headline: "Bright flat", town: "Leeds", hidden: false, not_public: null },
        { slug: "a1B2c3D4e5F6", headline: "Garden flat", town: "York", hidden: true, not_public: "taken_down" },
      ],
    }),
  );
  renderWithProviders(<AppRoutes />, { route: PAGE });
  expect(await screen.findByRole("heading", { name: "Prime Property Management", level: 1 })).toBeInTheDocument();
  expect(screen.getByText("Created 20 Dec 2026")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Back" })).toHaveAttribute("href", "/operator/workspaces");

  const details = screen.getByRole("region", { name: "Details" });
  const value = (region: HTMLElement, label: string) => within(region).getByText(label).nextElementSibling;
  expect(value(details, "Agency name")).toHaveTextContent("Prime Property Management");
  expect(value(details, "Name shown on listings")).toHaveTextContent("Prime Lettings");
  expect(value(details, "Contact email")).toHaveTextContent("office@example.com");
  expect(value(details, "Contact phone")).toHaveTextContent("020 7946 0000");
  expect(value(details, "Office address")).toHaveTextContent("Not recorded");
  expect(value(details, "Office postcode")).toHaveTextContent("E14 5AB");
  expect(within(details).getByText("Terms: Not recorded")).toBeInTheDocument();
  expect(within(details).getByRole("note")).toHaveTextContent("2 other workspaces use this name on listings. Check before approving.");

  const stated = screen.getByRole("region", { name: "As stated by the agent" });
  expect(value(stated, "Redress scheme")).toHaveTextContent("Not recorded");
  expect(value(stated, "Client money protection")).toHaveTextContent("Propertymark, membership number C0123");
  const fees = within(stated).getByRole("link", { name: "https://prime.example.com/fees" });
  expect(fees).toHaveAttribute("rel", "noopener noreferrer");
  expect(fees).toHaveAttribute("target", "_blank");
  expect(within(stated).getByText("The platform has not checked these.")).toBeInTheDocument();

  const people = screen.getByRole("region", { name: "People who run it" });
  const emma = within(people).getByText("Emma Carter").closest("li")!;
  expect(within(emma).getByText("emma.carter@example.test")).toBeInTheDocument();
  expect(within(emma).getByText("Agency admin")).toBeInTheDocument();
  expect(within(emma).getByText("Active")).toBeInTheDocument();

  const counts = screen.getByRole("region", { name: "Counts" });
  // Worded for one and for many: never "1 Admins".
  expect(value(counts, "Admin")).toHaveTextContent("1");
  expect(within(counts).queryByText("Admins")).toBeNull();
  expect(value(counts, "Properties")).toHaveTextContent("14");
  expect(value(counts, "Active tenancies")).toHaveTextContent("9");
  expect(within(counts).getByText("Last team sign-in 22 Dec 2026")).toBeInTheDocument();
  expect(within(counts).getByText("Counts only.")).toBeInTheDocument();

  const listings = screen.getByRole("region", { name: "Public listings" });
  const bright = within(listings).getByRole("link", { name: /Bright flat/ });
  expect(bright).toHaveAttribute("href", "/operator/listings/k3J9xQ2mP0aZ");
  expect(bright).toHaveTextContent("Leeds");
  expect(bright).toHaveTextContent("Live");
  expect(within(listings).getByRole("link", { name: /Garden flat/ })).toHaveTextContent("Taken down");
  expect(within(screen.getByRole("region", { name: "History" })).getByText("No operator actions yet")).toBeInTheDocument();

  const decisions = screen.getByRole("region", { name: "Decisions" });
  expect(within(decisions).getAllByRole("button").map((b) => b.textContent)).toEqual(["Approve advertising", "Refuse", "Suspend"]);
  expect(within(people).getByRole("button", { name: "Invite an admin" })).toBeInTheDocument();
});

test("the page words what is and is not recorded, the reasons the admins read, and the history", async () => {
  consoleApi(
    operatorWorkspace({
      status: "suspended",
      advertising_status: "refused",
      advertising_note: "Add your redress scheme",
      suspension_note: "Adverts taken down twice",
      same_name_workspaces: 1,
      redress_scheme: "other",
      redress_number: "",
      cmp_state: "no_client_money",
      cmp_scheme: null,
      cmp_number: "",
      fees_url: "javascript:alert(1)",
      people: [],
      history: [
        { id: "h2", action: "workspace.suspend", reason: "Adverts taken down twice", operator_name: "Olive Operator", created_at: "2026-12-22T10:00:00Z" },
        { id: "h1", action: "advertising.refuse", reason: "Add your redress scheme", operator_name: "Olive Operator", created_at: "2026-12-21T10:00:00Z" },
      ],
    }),
  );
  renderWithProviders(<AppRoutes />, { route: PAGE });
  const decisions = await screen.findByRole("region", { name: "Decisions" });
  expect(within(decisions).getByText("Refused")).toBeInTheDocument();
  expect(within(decisions).getByText("Reason its admins read: Add your redress scheme")).toBeInTheDocument();
  expect(within(decisions).getByText("Suspended")).toBeInTheDocument();
  expect(within(decisions).getByText("Reason its admins read: Adverts taken down twice")).toBeInTheDocument();
  expect(within(decisions).getAllByRole("button").map((b) => b.textContent)).toEqual(["Approve advertising", "Reinstate"]);
  expect(screen.getByRole("note")).toHaveTextContent("1 other workspace uses this name on listings. Check before approving.");
  const stated = screen.getByRole("region", { name: "As stated by the agent" });
  expect(within(stated).getByText("Another scheme")).toBeInTheDocument();
  expect(within(stated).getByText("States that it does not hold client money")).toBeInTheDocument();
  // Only an https address is made a link.
  expect(within(stated).queryByRole("link")).toBeNull();
  expect(within(screen.getByRole("region", { name: "People who run it" })).getByText("No admins")).toBeInTheDocument();
  expect(within(screen.getByRole("region", { name: "Public listings" })).getByText("No public listings")).toBeInTheDocument();
  const rows = within(screen.getByRole("region", { name: "History" })).getAllByRole("listitem");
  expect(rows.map((li) => li.textContent)).toEqual([
    "22 Dec 2026 - Workspace suspended - Olive Operator - Adverts taken down twice",
    "21 Dec 2026 - Advertising refused - Olive Operator - Add your redress scheme",
  ]);
});

test("a private landlord's page has the two names, the owner and no agency details", async () => {
  server.use(http.get(`*${API}/ws-carter`, () => HttpResponse.json(operatorLandlordWorkspace({ listings: [{ slug: "k3J9xQ2mP0aZ", headline: "Bright flat", town: "Leeds", hidden: false, not_public: null }] }))));
  consoleApi(operatorWorkspace(), operatorMe(false, ["platform.workspaces.view", "platform.workspaces.manage"]));
  renderWithProviders(<AppRoutes />, { route: "/operator/workspaces/ws-carter" });
  expect(await screen.findByRole("heading", { name: "My properties", level: 1 })).toBeInTheDocument();
  const details = screen.getByRole("region", { name: "Details" });
  expect(within(details).getByText("Workspace name")).toBeInTheDocument();
  expect(within(details).getByText("Name shown on listings").nextElementSibling).toHaveTextContent("Private landlord");
  expect(within(details).queryByText("Contact email")).toBeNull();
  expect(within(details).queryByText(/Terms/)).toBeNull();
  expect(screen.queryByRole("region", { name: "As stated by the agent" })).toBeNull();
  const people = screen.getByRole("region", { name: "People who run it" });
  expect(within(people).getByText("Jane Carter")).toBeInTheDocument();
  expect(within(people).getByText("Owner")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Invite an admin" })).toBeNull();
  // "Private landlord" was never reviewed, so there is no approval to withdraw (spec D46): the
  // button is not offered, and a line says what to do instead.
  const decisions = screen.getByRole("region", { name: "Decisions" });
  expect(within(decisions).getAllByRole("button").map((b) => b.textContent)).toEqual(["Suspend"]);
  expect(within(decisions).getByText("This name needs no review. Suspend the workspace if it must stop advertising.")).toBeInTheDocument();
  // Without the right to open a listing, its row is words only.
  const listings = screen.getByRole("region", { name: "Public listings" });
  expect(within(listings).getByText("Bright flat")).toBeInTheDocument();
  expect(within(listings).queryByRole("link")).toBeNull();
});

test("a private landlord with a name of their own can have its approval withdrawn", async () => {
  server.use(http.get(`*${API}/ws-carter`, () => HttpResponse.json(operatorLandlordWorkspace({ public_label: "Carter Homes" }))));
  consoleApi();
  renderWithProviders(<AppRoutes />, { route: "/operator/workspaces/ws-carter" });
  const decisions = await screen.findByRole("region", { name: "Decisions" });
  expect(within(decisions).getAllByRole("button").map((b) => b.textContent)).toEqual(["Withdraw approval", "Suspend"]);
  expect(within(decisions).queryByText(/needs no review/)).toBeNull();
});

test("approving needs a reason and sends the name the operator was shown", async () => {
  const { sent } = consoleApi(operatorWorkspace({ same_name_workspaces: 1 }));
  renderWithProviders(<AppRoutes />, { route: PAGE });
  await userEvent.click(await screen.findByRole("button", { name: "Approve advertising" }));
  const dialog = await screen.findByRole("dialog", { name: "Approve advertising for Prime Property Management?" });
  expect(within(dialog).getByText("Its listings can be public from now. Its admins are emailed. Only operators see this reason.")).toBeInTheDocument();
  expect(within(dialog).getByText("At least 10 characters. Do not include personal details.")).toBeInTheDocument();
  expect(dialog).toHaveTextContent("Name shown on listings: Prime Lettings");
  expect(within(dialog).getByRole("note")).toHaveTextContent("1 other workspace uses this name on listings. Check before approving.");
  const reason = within(dialog).getByLabelText("Reason");
  expect(reason).toHaveFocus();
  await userEvent.click(within(dialog).getByRole("button", { name: "Approve" }));
  expect(await within(dialog).findByText("Give a reason of at least 10 characters")).toBeInTheDocument();
  expect(reason).toHaveFocus();
  expect(reason).toHaveAttribute("aria-invalid", "true");
  expect(sent).toEqual([]);
  await userEvent.type(reason, `  ${REASON} `);
  expect(reason).not.toHaveAttribute("aria-invalid");
  await userEvent.click(within(dialog).getByRole("button", { name: "Approve" }));
  expect(await screen.findByText("Done. 2 emails sent.")).toBeInTheDocument();
  expect(sent).toEqual([{ path: `${API}/ws-prime/advertising`, body: { decision: "approve", reason: REASON, public_label: "Prime Lettings" } }]);
  expect(screen.queryByRole("dialog")).toBeNull();
  const decisions = screen.getByRole("region", { name: "Decisions" });
  expect(await within(decisions).findByRole("button", { name: "Withdraw approval" })).toBeInTheDocument();
  expect(within(decisions).getByText("Can advertise")).toBeInTheDocument();
  expect(within(decisions).queryByRole("button", { name: "Approve advertising" })).toBeNull();
  // The button that opened the dialog is gone, so focus goes to the decisions, not nowhere.
  expect(decisions).toHaveFocus();
});

test("a name changed while the operator was reading is not approved unseen", async () => {
  const { sent, state } = consoleApi();
  server.use(
    http.post(`*${API}/ws-prime/advertising`, async ({ request }) => {
      sent.push({ path: new URL(request.url).pathname, body: (await request.json()) as Record<string, unknown> });
      state.current = { ...state.current, public_label: "Prime Homes" };
      return refusal("The name shown on listings changed while you were reading. Reload and look again.", "out-of-date");
    }),
  );
  renderWithProviders(<AppRoutes />, { route: PAGE });
  await userEvent.click(await screen.findByRole("button", { name: "Approve advertising" }));
  const dialog = await screen.findByRole("dialog");
  await userEvent.type(within(dialog).getByLabelText("Reason"), REASON);
  await userEvent.click(within(dialog).getByRole("button", { name: "Approve" }));
  // The refusal is read in the open dialog, in the API's words, and what was typed is kept.
  expect(await within(dialog).findByRole("alert")).toHaveTextContent("The name shown on listings changed while you were reading. Reload and look again.");
  expect(within(dialog).getByLabelText("Reason")).toHaveValue(REASON);
  // The page behind is read again, so the new name is there to look at.
  const details = screen.getByRole("region", { name: "Details", hidden: true });
  await waitFor(() => expect(within(details).getByText("Name shown on listings").nextElementSibling).toHaveTextContent("Prime Homes"));
  // The open dialog still stands for the name that was read. It can never approve the new one,
  // so it says what the name is now and how to go on, and Approve is not a dead end to press.
  expect(dialog).toHaveTextContent("Name shown on listings: Prime Lettings");
  expect(await within(dialog).findByRole("status")).toHaveTextContent("The name is now: Prime Homes. Close this and open it again to approve it.");
  expect(within(dialog).getByRole("button", { name: "Approve" })).toBeDisabled();
  fireEvent.submit(within(dialog).getByLabelText("Reason").closest("form")!);
  expect(sent).toHaveLength(1);
  await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
  await userEvent.click(screen.getByRole("button", { name: "Approve advertising" }));
  expect(await screen.findByRole("dialog")).toHaveTextContent("Name shown on listings: Prime Homes");
});

test("refusing and withdrawing approval are the same decision in their own words, and the admins read the reason", async () => {
  const { sent } = consoleApi();
  renderWithProviders(<AppRoutes />, { route: PAGE });
  await userEvent.click(await screen.findByRole("button", { name: "Refuse" }));
  let dialog = await screen.findByRole("dialog", { name: "Refuse advertising for Prime Property Management?" });
  expect(dialog).toHaveTextContent("Its listings stay off the public site. Its admins will read this reason, so say what they need to change.");
  expect(within(dialog).getByText("Its admins will read this reason").tagName).toBe("STRONG");
  await userEvent.type(within(dialog).getByLabelText("Reason"), "Add your redress scheme");
  await userEvent.click(within(dialog).getByRole("button", { name: "Refuse" }));
  expect(await screen.findByText("Done. 2 emails sent.")).toBeInTheDocument();
  // A refusal names no name: there is nothing the operator must have been shown.
  expect(sent[0]).toEqual({ path: `${API}/ws-prime/advertising`, body: { decision: "refuse", reason: "Add your redress scheme" } });
  const decisions = screen.getByRole("region", { name: "Decisions" });
  expect(await within(decisions).findByText("Reason its admins read: Add your redress scheme")).toBeInTheDocument();

  await userEvent.click(within(decisions).getByRole("button", { name: "Approve advertising" }));
  dialog = await screen.findByRole("dialog");
  await userEvent.type(within(dialog).getByLabelText("Reason"), REASON);
  await userEvent.click(within(dialog).getByRole("button", { name: "Approve" }));
  await userEvent.click(await within(decisions).findByRole("button", { name: "Withdraw approval" }));
  // The listings are live now, so the words say that they leave the site, not that they stay off it.
  dialog = await screen.findByRole("dialog", { name: "Withdraw approval for Prime Property Management?" });
  expect(dialog).toHaveTextContent("Its listings leave the public site at once. Its admins will read this reason, so say what they need to change.");
  expect(dialog).not.toHaveTextContent("stay off the public site");
  expect(within(dialog).getByText("Its admins will read this reason").tagName).toBe("STRONG");
  await userEvent.type(within(dialog).getByLabelText("Reason"), "The name is another firm's");
  await userEvent.click(within(dialog).getByRole("button", { name: "Withdraw approval" }));
  await waitFor(() => expect(sent).toHaveLength(3));
  expect(sent[2].body).toEqual({ decision: "refuse", reason: "The name is another firm's" });
  expect(await within(decisions).findByText("Refused")).toBeInTheDocument();
});

test("a refusal by the API is shown in the open dialog, whatever the action", async () => {
  const D46 = "This workspace advertises as Private landlord, which needs no review, so there is nothing to refuse. Suspend the workspace if it must stop advertising.";
  consoleApi(operatorWorkspace({ advertising_status: "approved" }));
  let asked = 0;
  server.use(
    http.post(`*${API}/ws-prime/advertising`, () => {
      asked += 1;
      return refusal(D46);
    }),
    http.post(`*${API}/ws-prime/suspend`, () => refusal("Nothing to change: the workspace is already in that state.", "no-change")),
  );
  renderWithProviders(<AppRoutes />, { route: PAGE });
  await userEvent.click(await screen.findByRole("button", { name: "Withdraw approval" }));
  let dialog = await screen.findByRole("dialog");
  await userEvent.type(within(dialog).getByLabelText("Reason"), "Reports about this advert");
  await userEvent.click(within(dialog).getByRole("button", { name: "Withdraw approval" }));
  expect(await within(dialog).findByRole("alert")).toHaveTextContent(D46);
  expect(asked).toBe(1);
  expect(screen.queryByText(/^Done\./)).toBeNull();
  await userEvent.keyboard("{Escape}");
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(screen.getByRole("button", { name: "Withdraw approval" })).toHaveFocus();

  await userEvent.click(screen.getByRole("button", { name: "Suspend" }));
  dialog = await screen.findByRole("dialog", { name: "Suspend Prime Property Management?" });
  // A dialog opened again starts empty.
  expect(within(dialog).getByLabelText("Reason")).toHaveValue("");
  expect(within(dialog).queryByRole("alert")).toBeNull();
  await userEvent.type(within(dialog).getByLabelText("Reason"), "Reports about this advert");
  await userEvent.click(within(dialog).getByRole("button", { name: "Suspend" }));
  expect(await within(dialog).findByRole("alert")).toHaveTextContent("Nothing to change: the workspace is already in that state.");
});

test("the API's own message about a reason goes under the field", async () => {
  consoleApi();
  server.use(
    http.post(`*${API}/ws-prime/suspend`, () =>
      HttpResponse.json({ type: "validation-error", title: "Validation error", status: 422, errors: [{ loc: ["body", "reason"], msg: "Value error, Give a reason of at least 10 characters" }] }, { status: 422 }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: PAGE });
  await userEvent.click(await screen.findByRole("button", { name: "Suspend" }));
  const dialog = await screen.findByRole("dialog");
  const reason = within(dialog).getByLabelText("Reason");
  await userEvent.type(reason, "ten spaces          ok");
  await userEvent.click(within(dialog).getByRole("button", { name: "Suspend" }));
  await waitFor(() => expect(reason).toHaveAccessibleDescription(expect.stringContaining("Give a reason of at least 10 characters")));
  expect(reason).toHaveFocus();
  expect(within(dialog).getByRole("alert")).toHaveTextContent("Check the highlighted fields and try again.");
});

test("suspending warns that the admins read the reason, and reinstating puts the workspace back", async () => {
  const { sent } = consoleApi(operatorWorkspace({ advertising_status: "approved" }));
  renderWithProviders(<AppRoutes />, { route: PAGE });
  await userEvent.click(await screen.findByRole("button", { name: "Suspend" }));
  let dialog = await screen.findByRole("dialog", { name: "Suspend Prime Property Management?" });
  expect(dialog).toHaveTextContent("Its listings leave the public site at once. Its people can sign in and read, but cannot change anything. Its admins will read this reason.");
  expect(within(dialog).getByText("Its admins will read this reason.").tagName).toBe("STRONG");
  await userEvent.type(within(dialog).getByLabelText("Reason"), "Reports about adverts taken down twice");
  await userEvent.click(within(dialog).getByRole("button", { name: "Suspend" }));
  await waitFor(() => expect(sent[0]).toEqual({ path: `${API}/ws-prime/suspend`, body: { reason: "Reports about adverts taken down twice" } }));
  const decisions = screen.getByRole("region", { name: "Decisions" });
  expect(await within(decisions).findByText("Reason its admins read: Reports about adverts taken down twice")).toBeInTheDocument();
  expect(within(decisions).queryByRole("button", { name: "Suspend" })).toBeNull();

  await userEvent.click(within(decisions).getByRole("button", { name: "Reinstate" }));
  dialog = await screen.findByRole("dialog", { name: "Reinstate Prime Property Management?" });
  expect(within(dialog).getByText("Its people can work again and its listings return if it can advertise. Only operators see this reason.")).toBeInTheDocument();
  await userEvent.type(within(dialog).getByLabelText("Reason"), "The adverts were put right");
  await userEvent.click(within(dialog).getByRole("button", { name: "Reinstate" }));
  await waitFor(() => expect(sent[1]).toEqual({ path: `${API}/ws-prime/reinstate`, body: { reason: "The adverts were put right" } }));
  expect(await within(decisions).findByRole("button", { name: "Suspend" })).toBeInTheDocument();
  expect(within(decisions).queryByText(/^Reason its admins read/)).toBeNull();
});

test("a fast double press sends one action, and emails that failed are not good news", async () => {
  const { state } = consoleApi();
  let calls = 0;
  server.use(
    http.post(`*${API}/ws-prime/suspend`, async () => {
      calls += 1;
      await delay(80);
      return HttpResponse.json({ workspace: { ...state.current, status: "suspended" }, emails_sent: 1, emails_failed: 1 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: PAGE });
  await userEvent.click(await screen.findByRole("button", { name: "Suspend" }));
  const dialog = await screen.findByRole("dialog");
  await userEvent.type(within(dialog).getByLabelText("Reason"), "Reports about adverts taken down twice");
  const suspend = within(dialog).getByRole("button", { name: "Suspend" });
  fireEvent.click(suspend);
  fireEvent.click(suspend);
  // While it is sent the dialog cannot be closed from under it.
  await waitFor(() => expect(within(dialog).getByRole("button", { name: "Cancel" })).toBeDisabled());
  const toast = await screen.findByText("Done. 1 email sent, 1 could not be sent.");
  expect(toast).toHaveAttribute("role", "alert");
  expect(calls).toBe(1);
});

test("inviting an admin checks the form, sends it and says what happened", async () => {
  const { sent, state } = consoleApi();
  renderWithProviders(<AppRoutes />, { route: PAGE });
  await userEvent.click(await screen.findByRole("button", { name: "Invite an admin" }));
  let form = await screen.findByRole("dialog", { name: "Invite an admin to Prime Property Management" });
  expect(within(form).getByText("Use this when an agency has no admin who can sign in. The agency's admins, if any, are told.")).toBeInTheDocument();
  await userEvent.click(within(form).getByRole("button", { name: "Invite admin" }));
  const name = within(form).getByLabelText("Full name");
  expect(name).toHaveFocus();
  expect(name).toHaveAccessibleDescription("Enter their full name");
  expect(within(form).getByLabelText("Email")).toHaveAccessibleDescription("Enter their email address");
  expect(within(form).getByLabelText("Reason")).toHaveAccessibleDescription(expect.stringContaining("Give a reason of at least 10 characters"));
  expect(sent).toEqual([]);
  await userEvent.type(name, "Nia New");
  await userEvent.type(within(form).getByLabelText("Email"), "nia");
  await userEvent.type(within(form).getByLabelText("Reason"), "The only admin has left the firm");
  await userEvent.click(within(form).getByRole("button", { name: "Invite admin" }));
  expect(within(form).getByLabelText("Email")).toHaveAccessibleDescription("Enter an email address");
  await userEvent.type(within(form).getByLabelText("Email"), "@example.com");
  await userEvent.click(within(form).getByRole("button", { name: "Invite admin" }));
  expect(await screen.findByText("Invite sent")).toBeInTheDocument();
  expect(sent[0]).toEqual({ path: `${API}/ws-prime/admins`, body: { full_name: "Nia New", email: "nia@example.com", reason: "The only admin has left the firm" } });
  const people = screen.getByRole("region", { name: "People who run it" });
  const nia = (await within(people).findByText("Nia New")).closest("li")!;
  expect(within(nia).getByText("Invited")).toBeInTheDocument();
  expect(within(people).getByRole("button", { name: "Invite an admin" })).toHaveFocus();

  // Someone already on the team is made an admin at once; the toast says so.
  server.use(
    http.post(`*${API}/ws-prime/admins`, () =>
      HttpResponse.json({ workspace: { ...state.current, people: [...state.current.people, { user_id: "u-sam", full_name: "Sam Staff", email: "sam@example.com", role: "agency_admin", state: "active" }] }, emails_sent: 2, emails_failed: 0 }),
    ),
  );
  await userEvent.click(within(people).getByRole("button", { name: "Invite an admin" }));
  form = await screen.findByRole("dialog");
  await userEvent.type(within(form).getByLabelText("Full name"), "Sam");
  await userEvent.type(within(form).getByLabelText("Email"), "Sam@Example.com");
  await userEvent.type(within(form).getByLabelText("Reason"), "Asked for by the director");
  await userEvent.click(within(form).getByRole("button", { name: "Invite admin" }));
  expect(await screen.findByText("Sam Staff was already on the team and is now an admin")).toBeInTheDocument();

  // A refusal stays in the dialog with what was typed.
  server.use(http.post(`*${API}/ws-prime/admins`, () => refusal("This person is already an admin of this agency.")));
  await userEvent.click(within(people).getByRole("button", { name: "Invite an admin" }));
  form = await screen.findByRole("dialog");
  await userEvent.type(within(form).getByLabelText("Full name"), "Emma Carter");
  await userEvent.type(within(form).getByLabelText("Email"), "emma.carter@example.com");
  await userEvent.type(within(form).getByLabelText("Reason"), "Asked for by the director");
  await userEvent.click(within(form).getByRole("button", { name: "Invite admin" }));
  expect(await within(form).findByRole("alert")).toHaveTextContent("This person is already an admin of this agency.");
  expect(within(form).getByLabelText("Email")).toHaveValue("emma.carter@example.com");
});

test("an admin invite whose email did not go is never called sent", async () => {
  const { state } = consoleApi();
  const invited = () => ({ ...state.current, people: [...state.current.people, { user_id: "u-new", full_name: "Nia New", email: "nia@example.com", role: "agency_admin", state: "invited" }] });
  let answer = { emails_sent: 0, emails_failed: 2, invite_email_sent: false as boolean | null };
  server.use(http.post(`*${API}/ws-prime/admins`, () => HttpResponse.json({ workspace: invited(), ...answer })));
  renderWithProviders(<AppRoutes />, { route: PAGE });
  const invite = async () => {
    await userEvent.click(await screen.findByRole("button", { name: "Invite an admin" }));
    const form = await screen.findByRole("dialog");
    await userEvent.type(within(form).getByLabelText("Full name"), "Nia New");
    await userEvent.type(within(form).getByLabelText("Email"), "nia@example.com");
    await userEvent.type(within(form).getByLabelText("Reason"), "The only admin has left the firm");
    await userEvent.click(within(form).getByRole("button", { name: "Invite admin" }));
  };
  // This is the way back in for an agency with no working admin: a failure must be read.
  await invite();
  expect(await screen.findByText("The invite email to nia@example.com could not be sent. Send it again from Account lookup in a few minutes.")).toHaveAttribute("role", "alert");
  expect(screen.queryByText("Invite sent")).toBeNull();
  // The invite went, but an email telling the agency's admins did not.
  answer = { emails_sent: 1, emails_failed: 1, invite_email_sent: true };
  await invite();
  expect(await screen.findByText("Done. 1 email sent, 1 could not be sent.")).toHaveAttribute("role", "alert");
  expect(screen.queryByText("Invite sent")).toBeNull();
});

test.each([
  ["an operator", "A platform operator cannot be made an admin of an agency from the console. The agency's own admin can invite them."],
  ["someone invited a moment ago", "An invite was sent to this person in the last 10 minutes."],
  ["a suspended agency", "This workspace is suspended, so nobody can be invited into it. Reinstate it first."],
])("inviting an admin is refused for %s, and the open dialog says why", async (_case, sentence) => {
  consoleApi();
  server.use(http.post(`*${API}/ws-prime/admins`, () => refusal(sentence)));
  renderWithProviders(<AppRoutes />, { route: PAGE });
  await userEvent.click(await screen.findByRole("button", { name: "Invite an admin" }));
  const form = await screen.findByRole("dialog");
  await userEvent.type(within(form).getByLabelText("Full name"), "Olive Operator");
  await userEvent.type(within(form).getByLabelText("Email"), "olive@example.com");
  await userEvent.type(within(form).getByLabelText("Reason"), "Asked for by the director");
  await userEvent.click(within(form).getByRole("button", { name: "Invite admin" }));
  expect(await within(form).findByRole("alert")).toHaveTextContent(sentence);
  // What was typed is kept, and nothing says it worked.
  expect(within(form).getByLabelText("Email")).toHaveValue("olive@example.com");
  expect(screen.queryByText("Invite sent")).toBeNull();
  expect(screen.getAllByRole("alert")).toHaveLength(1);
});

test("an API message under a field of a dialog goes when the field is edited, and a click outside keeps what was typed", async () => {
  consoleApi();
  server.use(
    http.post(`*${API}/ws-prime/admins`, () =>
      HttpResponse.json({ type: "validation-error", title: "Validation error", status: 422, errors: [{ loc: ["body", "email"], msg: "Value error, Enter an email address" }] }, { status: 422 }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: PAGE });
  await userEvent.click(await screen.findByRole("button", { name: "Invite an admin" }));
  const form = await screen.findByRole("dialog");
  const email = within(form).getByLabelText("Email");
  await userEvent.type(within(form).getByLabelText("Full name"), "Nia New");
  await userEvent.type(email, "nia@example.com");
  await userEvent.type(within(form).getByLabelText("Reason"), "The only admin has left the firm");
  await userEvent.click(within(form).getByRole("button", { name: "Invite admin" }));
  await waitFor(() => expect(email).toHaveAccessibleDescription("Enter an email address"));
  expect(email).toHaveFocus();
  // The same as on the pages: the message no longer describes what is typed, so it goes.
  await userEvent.type(email, "x");
  expect(email).not.toHaveAttribute("aria-invalid");
  // A reason of up to 500 characters is not thrown away by a slip of the thumb.
  await userEvent.click(form.parentElement!);
  expect(screen.getByRole("dialog")).toBeInTheDocument();
  expect(within(form).getByLabelText("Reason")).toHaveValue("The only admin has left the firm");
});

test("creating an agency checks the form, sends it and opens the new workspace", async () => {
  const { sent } = consoleApi();
  renderWithProviders(<AppRoutes />, { route: "/operator/workspaces/new" });
  expect(await screen.findByRole("heading", { name: "Create an agency for someone", level: 1 })).toBeInTheDocument();
  expect(screen.getByText("The agency starts waiting to advertise, like any other. The admin is sent an invite.")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Back" })).toHaveAttribute("href", "/operator/workspaces");
  await userEvent.click(screen.getByRole("button", { name: "Create agency" }));
  const name = screen.getByLabelText("Agency name");
  expect(name).toHaveFocus();
  expect(name).toHaveAccessibleDescription("Enter the agency's name");
  expect(screen.getByLabelText("Name shown on listings")).toHaveAccessibleDescription("Enter the name shown on listings");
  expect(screen.getByLabelText("Admin's full name")).toHaveAccessibleDescription("Enter the admin's full name");
  expect(screen.getByLabelText("Admin's email")).toHaveAccessibleDescription("Enter the admin's email address");
  expect(screen.getByLabelText("Reason")).toHaveAccessibleDescription(expect.stringContaining("Give a reason of at least 10 characters"));
  expect(sent).toEqual([]);
  for (const [label, value] of [
    ["Agency name", "Harbour Homes"],
    ["Name shown on listings", " Harbour Homes"],
    ["Admin's full name", "Hal Harbour"],
    ["Admin's email", "hal@example.com"],
    ["Reason", "Asked for by phone, could not sign up"],
  ]) {
    await userEvent.type(screen.getByLabelText(label), value);
  }
  expect(name).not.toHaveAttribute("aria-invalid");
  await userEvent.click(screen.getByRole("button", { name: "Create agency" }));
  expect(await screen.findByText("Agency created. Invite sent to hal@example.com.")).toBeInTheDocument();
  expect(sent).toEqual([
    { path: API, body: { name: "Harbour Homes", public_label: "Harbour Homes", admin_full_name: "Hal Harbour", admin_email: "hal@example.com", reason: "Asked for by phone, could not sign up" } },
  ]);
  // Then the workspace page of the agency the API answered with.
  expect(await screen.findByRole("heading", { name: "Prime Property Management", level: 1 })).toBeInTheDocument();
});

test("an agency the API will not make says why, under the field or in the form", async () => {
  consoleApi();
  let answer: () => Response = () =>
    HttpResponse.json(
      { type: "validation-error", title: "Validation error", status: 422, errors: [{ loc: ["body", "public_label"], msg: "Value error, A name cannot include the platform's name" }] },
      { status: 422 },
    );
  let calls = 0;
  server.use(
    http.post(`*${API}`, async () => {
      calls += 1;
      await delay(40);
      return answer();
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/operator/workspaces/new" });
  await userEvent.type(await screen.findByLabelText("Agency name"), "Harbour Homes");
  const label = screen.getByLabelText("Name shown on listings");
  await userEvent.type(label, "Property Platform Lets");
  await userEvent.type(screen.getByLabelText("Admin's full name"), "Hal Harbour");
  await userEvent.type(screen.getByLabelText("Admin's email"), "hal@example.com");
  await userEvent.type(screen.getByLabelText("Reason"), "Asked for by phone, could not sign up");
  const create = screen.getByRole("button", { name: "Create agency" });
  fireEvent.click(create);
  fireEvent.click(create);
  await waitFor(() => expect(label).toHaveAccessibleDescription("A name cannot include the platform's name"));
  expect(label).toHaveFocus();
  expect(calls).toBe(1);
  // The message goes when the field is edited.
  await userEvent.type(label, "!");
  expect(label).not.toHaveAttribute("aria-invalid");
  // An operator is never made an admin from the console (spec D52).
  const D52 = "A platform operator cannot be made an admin of an agency from the console. The agency's own admin can invite them.";
  answer = () => refusal(D52);
  await userEvent.click(create);
  expect(await screen.findByRole("alert")).toHaveTextContent(D52);
  expect(screen.getByLabelText("Admin's email")).toHaveValue("hal@example.com");
  expect(screen.getByRole("heading", { name: "Create an agency for someone" })).toBeInTheDocument();
});

test("an operator who may only look has no buttons, and no page to create an agency", async () => {
  consoleApi(operatorWorkspace(), operatorMe(false, VIEW_ONLY));
  const page = renderWithProviders(<AppRoutes />, { route: PAGE });
  expect(await screen.findByRole("heading", { name: "Prime Property Management", level: 1 })).toBeInTheDocument();
  const decisions = screen.getByRole("region", { name: "Decisions" });
  expect(within(decisions).getByText("Waiting")).toBeInTheDocument();
  expect(within(decisions).getByText("Active")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /Approve|Refuse|Suspend|Reinstate|Invite an admin/ })).toBeNull();
  page.unmount();
  renderWithProviders(<AppRoutes />, { route: "/operator/workspaces/new" });
  expect(await screen.findByRole("heading", { name: "Page not found" })).toBeInTheDocument();
});

test("an operator without the workspaces permission gets not found on each of its pages", async () => {
  let asked = 0;
  consoleApi(operatorWorkspace(), operatorMe(false, ["marketplace.reports.view", "marketplace.listings.view"]));
  server.use(
    http.get("*/api/v1/operator/overview", () => {
      asked += 1;
      return HttpResponse.json(OPERATOR_OVERVIEW);
    }),
    http.get(`*${API}`, () => {
      asked += 1;
      return HttpResponse.json({ items: [], page: 1, total: 0, total_pages: 0 });
    }),
    http.get(`*${API}/ws-prime`, () => {
      asked += 1;
      return HttpResponse.json(operatorWorkspace());
    }),
  );
  for (const route of ["/operator/workspaces", PAGE]) {
    const page = renderWithProviders(<AppRoutes />, { route });
    expect(await screen.findByRole("heading", { name: "Page not found" })).toBeInTheDocument();
    expect(within(screen.getByRole("navigation", { name: "Operator" })).getAllByRole("link").map((a) => a.textContent)).toEqual(["Reports", "Listings"]);
    page.unmount();
  }
  // Nothing was asked of the API for pages this operator may not see.
  expect(asked).toBe(0);
});

test("a workspace that does not exist says so", async () => {
  consoleApi();
  server.use(http.get(`*${API}/ws-gone`, () => HttpResponse.json({ type: "not-found", title: "Not found", status: 404, detail: "Not found" }, { status: 404 })));
  renderWithProviders(<AppRoutes />, { route: "/operator/workspaces/ws-gone" });
  expect(await screen.findByText("Workspace not found")).toBeInTheDocument();
});

test("an agency whose invite did not go says so, never a count of emails", async () => {
  consoleApi();
  server.use(http.post(`*${API}`, () => HttpResponse.json({ workspace: operatorWorkspace(), emails_sent: 0, emails_failed: 1, invite_email_sent: false }, { status: 201 })));
  renderWithProviders(<AppRoutes />, { route: "/operator/workspaces/new" });
  for (const [label, value] of [
    ["Agency name", "Harbour Homes"],
    ["Name shown on listings", "Harbour Homes"],
    ["Admin's full name", "Hal Harbour"],
    ["Admin's email", "hal@example.com"],
    ["Reason", "Asked for by phone, could not sign up"],
  ]) {
    await userEvent.type(await screen.findByLabelText(label), value);
  }
  await userEvent.click(screen.getByRole("button", { name: "Create agency" }));
  expect(
    await screen.findByText("Agency created, but the invite email to hal@example.com was not sent. Send it again from Account lookup in a few minutes."),
  ).toHaveAttribute("role", "alert");
  expect(screen.queryByText(/emails sent/)).toBeNull();
});

test("a home of a suspended workspace is not called live on the workspace page", async () => {
  consoleApi(operatorWorkspace({ status: "suspended", live_listings: 0, listings: [{ slug: "k3J9xQ2mP0aZ", headline: "Bright flat", town: "Leeds", hidden: false, not_public: "suspended" }] }));
  renderWithProviders(<AppRoutes />, { route: PAGE });
  const listings = await screen.findByRole("region", { name: "Public listings" });
  expect(within(listings).getByText("Not public: workspace suspended")).toBeInTheDocument();
  expect(within(listings).queryByText("Live")).toBeNull();
});

test("a malformed workspace address is a plain not found, with nothing to retry", async () => {
  consoleApi();
  server.use(
    http.get(`*${API}/abc`, () =>
      HttpResponse.json({ type: "validation-error", title: "Invalid request", status: 422, errors: [{ loc: ["path", "workspace_id"], msg: "Input should be a valid UUID" }] }, { status: 422 }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/operator/workspaces/abc" });
  expect(await screen.findByText("Workspace not found")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
  expect(screen.queryByText("Invalid request")).toBeNull();
});

test("a reason of one very long word wraps beside the decisions", async () => {
  const LONG = "x".repeat(500);
  consoleApi(operatorWorkspace({ advertising_status: "refused", advertising_note: LONG }));
  renderWithProviders(<AppRoutes />, { route: PAGE });
  expect((await screen.findByText(`Reason its admins read: ${LONG}`)).parentElement).toHaveClass("min-w-0", "[overflow-wrap:anywhere]");
});
