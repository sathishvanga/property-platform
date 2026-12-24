import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { delay, http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { meFixture, peoplePage, peopleRow, type Role } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";
import { resendAllResult } from "./PeopleDialogs";
import { rowActions } from "./PeopleRow";

const EMMA = peopleRow({ membership_id: "m-emma", user_id: "u1", full_name: "Emma Carter", email: "emma.carter@example.test", role: "agency_admin", is_you: true });
const SAM = peopleRow();
const INVITED = peopleRow({ membership_id: "m-ivy", user_id: "u-ivy", full_name: "Ivy Invited", email: "ivy@example.com", state: "invited", invited_at: "2026-12-20T10:00:00Z", invite_expires_at: "2026-12-27T10:00:00Z", since: "2026-12-20T10:00:00Z" });
const EXPIRED = peopleRow({ membership_id: "m-eli", user_id: "u-eli", full_name: "Eli Expired", email: "eli@example.com", state: "invite_expired", invited_at: "2026-12-01T10:00:00Z", invite_expires_at: "2026-12-08T10:00:00Z", since: "2026-12-01T10:00:00Z" });
const GONE = peopleRow({ membership_id: "m-gone", user_id: "u-gone", full_name: "Gone Person", email: "gone@example.com", state: "removed", since: "2026-12-10T10:00:00Z" });
const QUIET = peopleRow({ membership_id: "m-lara", user_id: "u-lara", full_name: "Lara Landlord", email: "lara@example.com", role: "landlord", state: "not_invited", since: "2026-12-05T10:00:00Z", properties: 2 });
const TESS = peopleRow({ membership_id: "m-tess", user_id: "u-tess", full_name: "Tess Tenant", email: "tess@example.com", role: "tenant", tenancies: 1 });

type Row = ReturnType<typeof peopleRow>;
const GROUP_ROLES: Record<string, string[]> = { team: ["agency_admin", "agency_staff"], landlords: ["landlord"], tenants: ["tenant"] };

/** Serves the people list from `rows` the way the API does (by group and state; "All" leaves out
 * removed people) and remembers each query. */
function peopleApi(rows: Row[], role: Role = "agency_admin", overrides: Parameters<typeof peoplePage>[1] = {}) {
  const seen: Record<string, string>[] = [];
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))),
    http.get("*/api/v1/people", ({ request }) => {
      const query = Object.fromEntries(new URL(request.url).searchParams);
      seen.push(query);
      const shown = rows
        .filter((r) => GROUP_ROLES[query.group].includes(r.role))
        .filter((r) => (query.state ? r.state === query.state : r.state !== "removed"))
        .filter((r) => !query.q || r.full_name.toLowerCase().includes(query.q.toLowerCase()));
      return HttpResponse.json(peoplePage(shown, { page: Number(query.page ?? 1), ...overrides }));
    }),
  );
  return seen;
}

const rowOf = (name: string) => screen.getByRole("link", { name }).closest("li")!;
const problem = (status: number, detail: string, type = "conflict") => HttpResponse.json({ type, title: "Conflict", status, detail }, { status });

afterEach(() => vi.unstubAllGlobals());

test("rowActions follows the state, the role and the permissions", () => {
  const admin = (p: string) => ["staff.invite", "staff.remove", "people.manage"].includes(p);
  const staff = (p: string) => p === "people.manage";
  expect(rowActions(SAM, admin, false)).toEqual(["make_admin", "remove"]);
  expect(rowActions({ ...SAM, role: "agency_admin" }, admin, false)).toEqual(["make_staff", "remove"]);
  expect(rowActions(EMMA, admin, false)).toEqual([]); // your own row: you leave from Profile
  expect(rowActions(INVITED, admin, false)).toEqual(["resend", "cancel"]);
  expect(rowActions(EXPIRED, admin, false)).toEqual(["resend", "cancel"]);
  expect(rowActions(GONE, admin, false)).toEqual(["restore"]);
  expect(rowActions(QUIET, admin, false)).toEqual(["send", "remove_record"]);
  expect(rowActions(TESS, admin, false)).toEqual(["remove"]);
  // Staff manage landlords and tenants, never the team.
  expect(rowActions(SAM, staff, false)).toEqual([]);
  expect(rowActions(INVITED, staff, false)).toEqual([]);
  expect(rowActions(QUIET, staff, false)).toEqual(["send", "remove_record"]);
  // An owner manages the landlords and tenants already there.
  expect(rowActions(TESS, staff, true)).toEqual(["remove"]);
  expect(rowActions({ ...SAM, role: "applicant" }, admin, false)).toEqual([]);
  expect(rowActions({ ...SAM, role: "owner_landlord" }, admin, true)).toEqual([]);
});

test("resendAllResult names what was sent, skipped and not sent", () => {
  expect(resendAllResult({ sent: 3, skipped: 0, failed: 0 })).toBe("3 sent");
  expect(resendAllResult({ sent: 3, skipped: 1, failed: 2 })).toBe("3 sent, 1 skipped because they were sent one in the last 10 minutes, 2 could not be sent");
});

test("the team tab lists people with their state in words and their dates", async () => {
  const seen = peopleApi([EMMA, SAM, INVITED, EXPIRED, GONE, QUIET]);
  renderWithProviders(<AppRoutes />, { route: "/people" });
  expect(await screen.findByRole("heading", { name: "People", level: 1 })).toBeInTheDocument();
  expect(screen.getByText("Everyone with access to Prime Property Management")).toBeInTheDocument();
  const emma = (await screen.findByRole("link", { name: "Emma Carter" })).closest("li")!;
  expect(within(emma).getByRole("link", { name: "Emma Carter" })).toHaveAttribute("href", "/people/u1");
  expect(within(emma).getByText("You")).toBeInTheDocument();
  expect(within(emma).getByText("emma.carter@example.test")).toBeInTheDocument();
  expect(within(emma).getByText("Agency admin")).toBeInTheDocument();
  expect(within(emma).getByText("Active")).toBeInTheDocument();
  expect(within(emma).getByText("Active since 02 Dec 2026")).toBeInTheDocument();
  expect(within(emma).queryByRole("button")).toBeNull();
  const ivy = rowOf("Ivy Invited");
  expect(within(ivy).getByText("Invited")).toBeInTheDocument();
  expect(within(ivy).getByText("Invited 20 Dec 2026 - expires 27 Dec 2026")).toBeInTheDocument();
  const eli = rowOf("Eli Expired");
  expect(within(eli).getByText("Invite expired")).toBeInTheDocument();
  expect(within(eli).getByText("Invite expired 08 Dec 2026")).toBeInTheDocument();
  // "All" leaves out people whose access was removed, and the tab lists the team only.
  expect(screen.queryByRole("link", { name: "Gone Person" })).toBeNull();
  expect(screen.queryByRole("link", { name: "Lara Landlord" })).toBeNull();
  expect(seen[0]).toEqual({ group: "team", page: "1" });
  expect(screen.getByText("4 people")).toHaveAttribute("role", "status");
  const tabs = within(screen.getByRole("navigation", { name: "People lists" }));
  expect(tabs.getAllByRole("link").map((a) => [a.textContent, a.getAttribute("href"), a.getAttribute("aria-current")])).toEqual([
    ["Team", "/people?tab=team", "page"],
    ["Landlords", "/people?tab=landlords", null],
    ["Tenants", "/people?tab=tenants", null],
  ]);
  expect(screen.getByRole("button", { name: "Resend all pending (2)" })).toBeInTheDocument();
  // An action is never read out on its own: each button is tied to the person's name.
  expect(within(rowOf("Sam Staff")).getByRole("button", { name: "Remove access" })).toHaveAccessibleDescription("Sam Staff");
});

test("landlords and tenants show what they are linked to", async () => {
  peopleApi([QUIET, TESS, peopleRow({ membership_id: "m-leo", user_id: "u-leo", full_name: "Leo Landlord", email: "leo@example.com", role: "landlord" })]);
  renderWithProviders(<AppRoutes />, { route: "/people?tab=landlords" });
  const lara = (await screen.findByRole("link", { name: "Lara Landlord" })).closest("li")!;
  expect(within(lara).getByText("Not invited")).toBeInTheDocument();
  expect(within(lara).getByText("Added 05 Dec 2026 - not invited")).toBeInTheDocument();
  expect(within(lara).getByText("2 properties")).toBeInTheDocument();
  expect(within(rowOf("Leo Landlord")).getByText("No properties yet")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("link", { name: "Tenants" }));
  const tess = (await screen.findByRole("link", { name: "Tess Tenant" })).closest("li")!;
  expect(within(tess).getByText("1 tenancy")).toBeInTheDocument();
  expect(within(tess).getByText("Tenant")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Tenants" })).toHaveAttribute("aria-current", "page");
});

test("search waits for two letters, the state filter is sent, and a search with no match says so", async () => {
  const seen = peopleApi([EMMA, SAM, GONE], "agency_admin", { total_pages: 3 });
  renderWithProviders(<AppRoutes />, { route: "/people?tab=team&page=2" });
  await screen.findByRole("link", { name: "Sam Staff" });
  expect(seen.at(-1)).toEqual({ group: "team", page: "2" });
  const search = screen.getByRole("searchbox", { name: "Search by name or email" });
  await userEvent.type(search, "s");
  await delay(400);
  expect(seen.some((q) => "q" in q)).toBe(false);
  await userEvent.type(search, "a");
  // A new search starts at the first page.
  await vi.waitFor(() => expect(seen.at(-1)).toEqual({ group: "team", q: "sa", page: "1" }));
  expect(seen.some((q) => q.q === "s")).toBe(false);
  await vi.waitFor(() => expect(screen.queryByRole("link", { name: "Emma Carter" })).toBeNull());
  await userEvent.clear(search);
  await screen.findByRole("link", { name: "Emma Carter" });
  await userEvent.selectOptions(screen.getByLabelText("State"), "Access removed");
  const gone = (await screen.findByRole("link", { name: "Gone Person" })).closest("li")!;
  expect(within(gone).getByText("Access removed 10 Dec 2026")).toBeInTheDocument();
  expect(seen.at(-1)).toEqual({ group: "team", state: "removed", page: "1" });
  expect(within(screen.getByLabelText("State")).getAllByRole("option").map((o) => o.textContent)).toEqual([
    "All", "Not invited", "Invited", "Invite expired", "Active", "Access removed",
  ]);
  await userEvent.selectOptions(screen.getByLabelText("State"), "Not invited");
  expect(await screen.findByText("Nobody matches that search")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Invite" })).toBeInTheDocument(); // the header's, not an empty state's
  expect(screen.getAllByRole("button", { name: "Invite" })).toHaveLength(1);
});

test("a long list is paged", async () => {
  const seen = peopleApi([EMMA, SAM], "agency_admin", { total: 52, total_pages: 3 });
  renderWithProviders(<AppRoutes />, { route: "/people?tab=team" });
  await screen.findByRole("link", { name: "Sam Staff" });
  const pages = within(screen.getByRole("navigation", { name: "Pages" }));
  expect(pages.getByText("Page 1 of 3")).toBeInTheDocument();
  expect(pages.getByRole("button", { name: "Previous" })).toBeDisabled();
  expect(screen.getByText("52 people")).toHaveAttribute("role", "status");
  await userEvent.click(pages.getByRole("button", { name: "Next" }));
  await vi.waitFor(() => expect(seen.at(-1)).toEqual({ group: "team", page: "2" }));
  expect(await screen.findByText("Page 2 of 3")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Previous" }));
  await vi.waitFor(() => expect(seen.at(-1)).toEqual({ group: "team", page: "1" }));
});

test("the tabs explain where landlords and tenants come from", async () => {
  peopleApi([]);
  const first = renderWithProviders(<AppRoutes />, { route: "/people?tab=tenants" });
  expect(await screen.findByText("Tenants are invited when their tenancy is made active.")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Go to tenancies" })).toHaveAttribute("href", "/tenancies");
  expect(await screen.findByText("No tenants yet")).toBeInTheDocument();
  expect(screen.getByText("Tenants appear here when you create their tenancy.")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Invite" })).toBeNull();
  first.unmount();
  renderWithProviders(<AppRoutes />, { route: "/people?tab=landlords" });
  expect(await screen.findByText("No landlords yet")).toBeInTheDocument();
  expect(screen.getByText("Add the landlords whose properties you manage.")).toBeInTheDocument();
  // One in the header, one in the empty state.
  expect(screen.getAllByRole("button", { name: "Invite" })).toHaveLength(2);
});

test("a team of one is told so, with a way to invite", async () => {
  peopleApi([EMMA]);
  renderWithProviders(<AppRoutes />, { route: "/people?tab=team" });
  await screen.findByRole("link", { name: "Emma Carter" });
  expect(screen.getByText("Only you so far")).toBeInTheDocument();
  expect(screen.getByText("Invite the people who work with you.")).toBeInTheDocument();
  expect(screen.getAllByRole("button", { name: "Invite" })).toHaveLength(2);
});

test("the list offers a retry when it cannot be loaded", async () => {
  let fail = true;
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("agency_admin"))),
    http.get("*/api/v1/people", () => (fail ? HttpResponse.json({ title: "Server error", status: 500 }, { status: 500 }) : HttpResponse.json(peoplePage([EMMA, SAM])))),
  );
  renderWithProviders(<AppRoutes />, { route: "/people" });
  expect(await screen.findByText("Couldn't load this list")).toBeInTheDocument();
  fail = false;
  await userEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(await screen.findByRole("link", { name: "Sam Staff" })).toBeInTheDocument();
});

test("inviting a team member sends the invite, once", async () => {
  peopleApi([EMMA]);
  const bodies: unknown[] = [];
  server.use(
    http.post("*/api/v1/members/invite", async ({ request }) => {
      bodies.push(await request.json());
      await delay(100);
      return HttpResponse.json(
        { membership_id: "m-new", user_id: "u-new", email: "nina@example.com", full_name: "Nina New", role: "agency_admin", status: "pending", state: "invited", created_at: "2026-12-23T09:00:00Z", email_sent: true },
        { status: 201 },
      );
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/people?tab=team" });
  await screen.findByRole("link", { name: "Emma Carter" });
  await userEvent.click(screen.getAllByRole("button", { name: "Invite" })[0]);
  const dialog = await screen.findByRole("dialog", { name: "Invite someone" });
  // Role comes first, as radio buttons with the explanation tied to each.
  const roles = within(dialog).getAllByRole("radio");
  expect(roles.map((r) => r.getAttribute("value"))).toEqual(["agency_admin", "agency_staff", "landlord"]);
  expect(within(dialog).getByRole("radio", { name: "Staff" })).toBeChecked();
  expect(within(dialog).getByRole("radio", { name: "Admin" })).toHaveAccessibleDescription(
    "Can do everything, including inviting and removing team members and changing agency settings.",
  );
  expect(within(dialog).getByRole("radio", { name: "Staff" })).toHaveAccessibleDescription(
    "Manages properties, tenancies, listings, repairs and rent. Can add landlords. Cannot invite or remove team members or change agency settings.",
  );
  expect(within(dialog).getByRole("radio", { name: "Landlord" })).toHaveAccessibleDescription(
    "Sees their own properties, tenancies, rent and reports, and decides applications when a property is set up that way.",
  );
  expect(within(dialog).getByText("Tenants are invited when their tenancy is made active.")).toBeInTheDocument();
  expect(within(dialog).queryByRole("radio", { name: /Tenant/ })).toBeNull();
  // How long an invite lasts is the API's setting, so no number of days is written here.
  expect(within(dialog).getByText("The invite can be used until the date shown on their row.")).toBeInTheDocument();
  expect(dialog).not.toHaveTextContent(/\d+ days/);
  // Focus starts on the role that is chosen, so a press of Space cannot change it by surprise.
  expect(within(dialog).getByRole("radio", { name: "Staff" })).toHaveFocus();
  // The box to hold back the invite is for landlords only.
  expect(within(dialog).queryByRole("checkbox")).toBeNull();
  await userEvent.click(within(dialog).getByRole("radio", { name: "Admin" }));

  // Nothing is sent until the name and the email are there; focus goes to the first problem.
  await userEvent.type(within(dialog).getByLabelText("Email"), "nina");
  await userEvent.click(within(dialog).getByRole("button", { name: "Send invite" }));
  expect(within(dialog).getByLabelText("Full name")).toHaveAccessibleDescription("Enter their full name");
  expect(within(dialog).getByLabelText("Email")).toHaveAccessibleDescription("Enter an email address");
  expect(within(dialog).getByLabelText("Full name")).toHaveFocus();
  expect(bodies).toEqual([]);
  await userEvent.type(within(dialog).getByLabelText("Full name"), " Nina New ");
  expect(within(dialog).getByLabelText("Full name")).not.toHaveAccessibleDescription("Enter their full name");
  await userEvent.type(within(dialog).getByLabelText("Email"), "@example.com");
  const form = within(dialog).getByLabelText("Email").closest("form")!;
  fireEvent.submit(form);
  fireEvent.submit(form);
  expect(await screen.findByText("Invite sent to nina@example.com")).toHaveAttribute("role", "status");
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(bodies).toEqual([{ full_name: "Nina New", email: "nina@example.com", role: "agency_admin", send_invite: true }]);
});

test("inviting a landlord without sending adds them to the records", async () => {
  peopleApi([]);
  let body: unknown = null;
  server.use(
    http.post("*/api/v1/members/invite", async ({ request }) => {
      body = await request.json();
      return HttpResponse.json(
        { membership_id: "m-lara", user_id: "u-lara", email: "lara@example.com", full_name: "Lara Landlord", role: "landlord", status: "pending", state: "not_invited", created_at: "2026-12-23T09:00:00Z", email_sent: false },
        { status: 201 },
      );
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/people?tab=landlords" });
  await userEvent.click((await screen.findAllByRole("button", { name: "Invite" }))[0]);
  const dialog = await screen.findByRole("dialog", { name: "Invite someone" });
  expect(within(dialog).getByRole("radio", { name: "Landlord" })).toBeChecked();
  await userEvent.type(within(dialog).getByLabelText("Full name"), "Lara Landlord");
  await userEvent.type(within(dialog).getByLabelText("Email"), "lara@example.com");
  const box = within(dialog).getByRole("checkbox", { name: "Send the invite now" });
  expect(box).toBeChecked();
  expect(box).toHaveAccessibleDescription("Untick to add the landlord to your records without giving them access yet.");
  await userEvent.click(box);
  // No invite is sent, so nothing is said about how long one lasts.
  expect(within(dialog).queryByText(/The invite can be used/)).toBeNull();
  await userEvent.click(within(dialog).getByRole("button", { name: "Add landlord" }));
  expect(await screen.findByText("Lara Landlord added. They have not been invited.")).toBeInTheDocument();
  expect(body).toEqual({ full_name: "Lara Landlord", email: "lara@example.com", role: "landlord", send_invite: false });
});

test("a refused invite shows the API's words, under the field or in the dialog", async () => {
  peopleApi([EMMA]);
  let answer: () => Response = () =>
    HttpResponse.json(
      { type: "validation-error", title: "Invalid request", status: 422, errors: [{ loc: ["body", "email"], msg: "Enter an email address" }] },
      { status: 422 },
    );
  server.use(http.post("*/api/v1/members/invite", () => answer()));
  renderWithProviders(<AppRoutes />, { route: "/people?tab=team" });
  await screen.findByRole("link", { name: "Emma Carter" });
  await userEvent.click(screen.getAllByRole("button", { name: "Invite" })[0]);
  const dialog = await screen.findByRole("dialog", { name: "Invite someone" });
  await userEvent.type(within(dialog).getByLabelText("Full name"), "Sam Staff");
  await userEvent.type(within(dialog).getByLabelText("Email"), "sam@example.com");
  await userEvent.click(within(dialog).getByRole("button", { name: "Send invite" }));
  await vi.waitFor(() =>
    expect(within(dialog).getByLabelText("Email")).toHaveAccessibleDescription("Enter an email address"),
  );
  expect(within(dialog).getByLabelText("Email")).toHaveFocus();
  answer = () => problem(409, "This person is already on the team. Change their role instead.");
  await userEvent.click(within(dialog).getByRole("button", { name: "Send invite" }));
  expect(await within(dialog).findByText("This person is already on the team. Change their role instead.")).toHaveAttribute("role", "alert");
  expect(within(dialog).getByRole("button", { name: "Send invite" })).toBeEnabled();
  await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
  expect(screen.queryByRole("dialog")).toBeNull();
});

test("staff see the team without actions and can add landlords only", async () => {
  peopleApi([EMMA, SAM, INVITED, QUIET], "agency_staff");
  renderWithProviders(<AppRoutes />, { route: "/people?tab=team" });
  const sam = (await screen.findByRole("link", { name: "Sam Staff" })).closest("li")!;
  expect(screen.queryByRole("button", { name: "Invite" })).toBeNull();
  expect(within(sam).queryByRole("button")).toBeNull();
  expect(within(rowOf("Ivy Invited")).queryByRole("button")).toBeNull();
  expect(screen.queryByRole("button", { name: /Resend all pending/ })).toBeNull();
  await userEvent.click(screen.getByRole("link", { name: "Landlords" }));
  const lara = (await screen.findByRole("link", { name: "Lara Landlord" })).closest("li")!;
  expect(within(lara).getAllByRole("button").map((b) => b.textContent)).toEqual(["Send invite", "Remove"]);
  await userEvent.click(screen.getByRole("button", { name: "Invite" }));
  const dialog = await screen.findByRole("dialog", { name: "Invite someone" });
  expect(within(dialog).getAllByRole("radio")).toHaveLength(1);
  expect(within(dialog).getByRole("radio", { name: "Landlord" })).toBeChecked();
});

/** Records every write on a membership as one line, and answers it. */
function memberWrites(answers: { role?: () => Response; remove?: () => Response | Promise<Response>; resend?: () => Response; restore?: () => Response; pending?: () => Response } = {}) {
  const calls: string[] = [];
  const ok = () => new HttpResponse(null, { status: 204 });
  // What the API answers when the invite email really went (spec D63).
  const sent = () => HttpResponse.json({ email_sent: true });
  server.use(
    http.post("*/api/v1/members/resend-pending", async ({ request }) => {
      calls.push(`resend-pending ${JSON.stringify(await request.json())}`);
      return (answers.pending ?? (() => HttpResponse.json({ sent: 3, skipped: 1, failed: 0 })))();
    }),
    http.post("*/api/v1/members/:id/role", async ({ params, request }) => {
      calls.push(`role ${params.id} ${JSON.stringify(await request.json())}`);
      return (answers.role ?? (() => HttpResponse.json({})))();
    }),
    http.delete("*/api/v1/members/:id", ({ params, request }) => {
      // With what the screen said it saw, when it said so: "delete m-ivy?expect=pending".
      calls.push(`delete ${params.id}${new URL(request.url).search}`);
      return (answers.remove ?? ok)();
    }),
    http.post("*/api/v1/members/:id/resend-invite", ({ params }) => {
      calls.push(`resend ${params.id}`);
      return (answers.resend ?? sent)();
    }),
    http.post("*/api/v1/members/:id/restore", ({ params }) => {
      calls.push(`restore ${params.id}`);
      return (answers.restore ?? sent)();
    }),
  );
  return calls;
}

test("changing a role and removing access ask first, send their request once and say what happened", async () => {
  peopleApi([EMMA, SAM, peopleRow({ membership_id: "m-ada", user_id: "u-ada", full_name: "Ada Admin", email: "ada@example.com", role: "agency_admin" })]);
  const calls = memberWrites({
    remove: async () => {
      await delay(100);
      return new HttpResponse(null, { status: 204 });
    },
  });
  renderWithProviders(<AppRoutes />, { route: "/people?tab=team" });
  const sam = (await screen.findByRole("link", { name: "Sam Staff" })).closest("li")!;
  expect(within(sam).getAllByRole("button").map((b) => b.textContent)).toEqual(["Make admin", "Remove access"]);
  await userEvent.click(within(sam).getByRole("button", { name: "Make admin" }));
  let dialog = await screen.findByRole("dialog", { name: "Make Sam Staff an admin?" });
  expect(within(dialog).getByText("Admins can do everything, including inviting and removing team members.")).toBeInTheDocument();
  // Cancel sends nothing.
  await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(calls).toEqual([]);
  await userEvent.click(within(sam).getByRole("button", { name: "Make admin" }));
  await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Make admin" }));
  expect(await screen.findByText("Sam Staff is now an admin")).toHaveAttribute("role", "status");
  expect(calls).toEqual(['role m-sam {"role":"agency_admin"}']);
  expect(screen.queryByRole("dialog")).toBeNull();

  await userEvent.click(within(rowOf("Ada Admin")).getByRole("button", { name: "Make staff" }));
  dialog = await screen.findByRole("dialog", { name: "Make Ada Admin staff?" });
  expect(within(dialog).getByText("They will no longer be able to invite or remove team members or change agency settings.")).toBeInTheDocument();
  await userEvent.click(within(dialog).getByRole("button", { name: "Make staff" }));
  expect(await screen.findByText("Ada Admin is now staff")).toBeInTheDocument();
  expect(calls.at(-1)).toBe('role m-ada {"role":"agency_staff"}');

  await userEvent.click(within(rowOf("Sam Staff")).getByRole("button", { name: "Remove access" }));
  dialog = await screen.findByRole("dialog", { name: "Remove access?" });
  expect(
    within(dialog).getByText("Sam Staff will no longer be able to open Prime Property Management. Their records stay. You can restore their access later."),
  ).toBeInTheDocument();
  expect(within(dialog).getByRole("button", { name: "Keep" })).toBeInTheDocument();
  const yes = within(dialog).getByRole("button", { name: "Remove access" });
  fireEvent.click(yes);
  fireEvent.click(yes);
  // "Access removed" is also a choice in the State filter: this is the toast.
  expect(await screen.findByText("Access removed", { selector: "[role=status]" })).toBeInTheDocument();
  expect(calls.filter((c) => c === "delete m-sam")).toHaveLength(1);
});

test("a refused action shows the API's reason in the dialog, which stays open", async () => {
  peopleApi([EMMA, peopleRow({ membership_id: "m-ada", user_id: "u-ada", full_name: "Ada Admin", email: "ada@example.com", role: "agency_admin" })]);
  memberWrites({ role: () => problem(409, "An agency must keep at least one active admin.") });
  renderWithProviders(<AppRoutes />, { route: "/people?tab=team" });
  await userEvent.click(within((await screen.findByRole("link", { name: "Ada Admin" })).closest("li")!).getByRole("button", { name: "Make staff" }));
  const dialog = await screen.findByRole("dialog", { name: "Make Ada Admin staff?" });
  await userEvent.click(within(dialog).getByRole("button", { name: "Make staff" }));
  expect(await within(dialog).findByRole("alert")).toHaveTextContent("An agency must keep at least one active admin.");
  expect(within(dialog).getByRole("button", { name: "Make staff" })).toBeEnabled();
  // Opening the question again starts without the old answer.
  await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
  await userEvent.click(within(rowOf("Ada Admin")).getByRole("button", { name: "Make staff" }));
  expect(within(await screen.findByRole("dialog")).queryByRole("alert")).toBeNull();
});

test("invites are sent, resent, cancelled and restored from the row", async () => {
  peopleApi([EMMA, INVITED, GONE, QUIET]);
  let resendRefused = false;
  const calls = memberWrites({
    resend: () => (resendRefused ? problem(409, "An invite was sent to this person in the last 10 minutes.") : HttpResponse.json({ email_sent: true })),
  });
  renderWithProviders(<AppRoutes />, { route: "/people?tab=team" });
  const ivy = (await screen.findByRole("link", { name: "Ivy Invited" })).closest("li")!;
  expect(within(ivy).getAllByRole("button").map((b) => b.textContent)).toEqual(["Resend invite", "Cancel invite"]);
  // Resending asks nothing.
  await userEvent.click(within(ivy).getByRole("button", { name: "Resend invite" }));
  expect(await screen.findByText("Invite sent to ivy@example.com")).toHaveAttribute("role", "status");
  expect(calls).toEqual(["resend m-ivy"]);
  resendRefused = true;
  await userEvent.click(within(rowOf("Ivy Invited")).getByRole("button", { name: "Resend invite" }));
  // No question was asked, so the refusal is said on the row, where it stays to be read.
  expect(await within(rowOf("Ivy Invited")).findByRole("alert")).toHaveTextContent("An invite was sent to this person in the last 10 minutes.");
  expect(within(rowOf("Emma Carter")).queryByRole("alert")).toBeNull();

  await userEvent.click(within(rowOf("Ivy Invited")).getByRole("button", { name: "Cancel invite" }));
  let dialog = await screen.findByRole("dialog", { name: "Cancel this invite?" });
  expect(within(dialog).getByText("Ivy Invited will not be able to join with the invite they were sent.")).toBeInTheDocument();
  expect(within(dialog).getByRole("button", { name: "Keep" })).toBeInTheDocument();
  await userEvent.click(within(dialog).getByRole("button", { name: "Cancel invite" }));
  expect(await screen.findByText("Invite cancelled")).toBeInTheDocument();
  // The request says the screen showed an invite, so a person who has accepted since is never removed by it (D62).
  expect(calls.at(-1)).toBe("delete m-ivy?expect=pending");

  await userEvent.selectOptions(screen.getByLabelText("State"), "Access removed");
  const gone = (await screen.findByRole("link", { name: "Gone Person" })).closest("li")!;
  await userEvent.click(within(gone).getByRole("button", { name: "Restore access" }));
  dialog = await screen.findByRole("dialog", { name: "Restore access?" });
  expect(within(dialog).getByText("Gone Person will be sent a new invite.")).toBeInTheDocument();
  await userEvent.click(within(dialog).getByRole("button", { name: "Restore access" }));
  expect(await screen.findByText("Gone Person has been sent a new invite")).toBeInTheDocument();
  expect(calls.at(-1)).toBe("restore m-gone");

  // A landlord who was added without an invite: the first send, and removing the record.
  resendRefused = false;
  await userEvent.click(screen.getByRole("link", { name: "Landlords" }));
  const lara = (await screen.findByRole("link", { name: "Lara Landlord" })).closest("li")!;
  await userEvent.click(within(lara).getByRole("button", { name: "Send invite" }));
  expect(await screen.findByText("Invite sent to lara@example.com")).toBeInTheDocument();
  expect(calls.at(-1)).toBe("resend m-lara");
  await userEvent.click(within(rowOf("Lara Landlord")).getByRole("button", { name: "Remove" }));
  dialog = await screen.findByRole("dialog", { name: "Remove Lara Landlord?" });
  expect(
    within(dialog).getByText("Lara Landlord was added but never invited, so nothing changes for them. Their records stay. You can restore them later, which sends them an invite."),
  ).toBeInTheDocument();
  await userEvent.click(within(dialog).getByRole("button", { name: "Remove" }));
  expect(await screen.findByText("Lara Landlord removed")).toBeInTheDocument();
  expect(calls.at(-1)).toBe("delete m-lara?expect=pending");
});

test("resend all pending asks first, names the group and reports the result", async () => {
  peopleApi([EMMA, INVITED]);
  let refuse = true;
  const calls = memberWrites({
    pending: () => (refuse ? problem(429, "Too many invites were sent in a short time. Try again in a minute.", "rate-limited") : HttpResponse.json({ sent: 3, skipped: 1, failed: 0 })),
  });
  renderWithProviders(<AppRoutes />, { route: "/people?tab=team" });
  await userEvent.click(await screen.findByRole("button", { name: "Resend all pending (1)" }));
  const dialog = await screen.findByRole("dialog", { name: "Resend all pending invites?" });
  expect(within(dialog).getByText("1 person will be sent a new invite. Earlier invites stop working.")).toBeInTheDocument();
  await userEvent.click(within(dialog).getByRole("button", { name: "Resend all" }));
  expect(await within(dialog).findByRole("alert")).toHaveTextContent("Too many invites were sent in a short time. Try again in a minute.");
  refuse = false;
  await userEvent.click(within(dialog).getByRole("button", { name: "Resend all" }));
  expect(await screen.findByText("3 sent, 1 skipped because they were sent one in the last 10 minutes")).toHaveAttribute("role", "status");
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(calls).toEqual(['resend-pending {"group":"team"}', 'resend-pending {"group":"team"}']);
});

test("on a small screen a row's actions sit behind one Actions button", async () => {
  vi.stubGlobal("matchMedia", () => ({ matches: false, addEventListener: () => {}, removeEventListener: () => {} }));
  peopleApi([EMMA, SAM]);
  memberWrites();
  renderWithProviders(<AppRoutes />, { route: "/people?tab=team" });
  const sam = (await screen.findByRole("link", { name: "Sam Staff" })).closest("li")!;
  expect(within(sam).getAllByRole("button").map((b) => b.textContent)).toEqual(["Actions"]);
  const actions = within(sam).getByRole("button", { name: "Actions" });
  expect(actions).toHaveAttribute("aria-expanded", "false");
  expect(actions).toHaveAccessibleDescription("Sam Staff");
  expect(within(rowOf("Emma Carter")).queryByRole("button")).toBeNull();
  await userEvent.click(actions);
  expect(actions).toHaveAttribute("aria-expanded", "true");
  const menu = within(sam).getByRole("group", { name: "Actions" });
  expect(within(menu).getAllByRole("button").map((b) => b.textContent)).toEqual(["Make admin", "Remove access"]);
  await userEvent.click(within(menu).getByRole("button", { name: "Remove access" }));
  const dialog = await screen.findByRole("dialog", { name: "Remove access?" });
  expect(within(sam).queryByRole("group", { name: "Actions" })).toBeNull();
  // Closing the question puts focus back on the row's Actions button.
  await userEvent.click(within(dialog).getByRole("button", { name: "Keep" }));
  expect(within(rowOf("Sam Staff")).getByRole("button", { name: "Actions" })).toHaveFocus();
});

test("the old Team address opens People; an owner has no Team tab and invites nobody", async () => {
  const seen = peopleApi([EMMA]);
  const first = renderWithProviders(<AppRoutes />, { route: "/team" });
  expect(await screen.findByRole("heading", { name: "People", level: 1 })).toBeInTheDocument();
  expect(await screen.findByRole("link", { name: "Team" })).toHaveAttribute("aria-current", "page");
  expect(seen[0]).toMatchObject({ group: "team" });
  first.unmount();

  const owned = peopleApi([peopleRow({ membership_id: "m-jo", user_id: "u-jo", full_name: "Jo Joint", email: "jo@example.com", role: "landlord", state: "invited", invited_at: "2026-12-20T10:00:00Z", invite_expires_at: "2026-12-27T10:00:00Z" })], "owner_landlord");
  renderWithProviders(<AppRoutes />, { route: "/people?tab=team" });
  expect(await screen.findByText("Add a joint landlord from the property's page.")).toBeInTheDocument();
  expect(screen.getByText("Everyone with access to My properties")).toBeInTheDocument();
  const tabs = within(screen.getByRole("navigation", { name: "People lists" }));
  expect(tabs.getAllByRole("link").map((a) => a.textContent)).toEqual(["Landlords", "Tenants"]);
  expect(owned[0]).toMatchObject({ group: "landlords" });
  // The owner manages the people already there, and adds nobody from here.
  const jo = (await screen.findByRole("link", { name: "Jo Joint" })).closest("li")!;
  expect(within(jo).getAllByRole("button").map((b) => b.textContent)).toEqual(["Resend invite", "Cancel invite"]);
  expect(screen.queryByRole("button", { name: "Invite" })).toBeNull();
  expect(screen.getByRole("button", { name: "Resend all pending (1)" })).toBeInTheDocument();
});

test("an owner with no landlords reads where joint landlords come from", async () => {
  peopleApi([], "owner_landlord");
  renderWithProviders(<AppRoutes />, { route: "/people" });
  expect(await screen.findByText("No landlords yet")).toBeInTheDocument();
  expect(screen.getByText("Joint landlords appear here when you add them to a property.")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Invite" })).toBeNull();
  expect(document.body.textContent).not.toMatch(/agency/i);
});

test.each(["tenant", "landlord", "applicant"] as const)("a %s cannot open People and asks for no list", async (role) => {
  const seen = peopleApi([EMMA], role);
  renderWithProviders(<AppRoutes />, { route: "/people" });
  expect(await screen.findByRole("heading", { name: "You don't have access to this page" })).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "People" })).toBeNull();
  expect(seen).toEqual([]);
});

test("an invite that sent no email is never called sent", async () => {
  peopleApi([EMMA, INVITED]);
  memberWrites({ resend: () => HttpResponse.json({ email_sent: false }) });
  server.use(
    http.post("*/api/v1/members/invite", () =>
      // Asked again inside ten minutes: the person is on the list and no email goes (spec 8.3a).
      HttpResponse.json(
        { membership_id: "m-ivy", user_id: "u-ivy", email: "ivy@example.com", full_name: "Ivy Invited", role: "agency_staff", status: "pending", state: "invited", created_at: "2026-12-20T10:00:00Z", email_sent: false },
        { status: 201 },
      ),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/people?tab=team" });
  await screen.findByRole("link", { name: "Ivy Invited" });
  await userEvent.click(screen.getAllByRole("button", { name: "Invite" })[0]);
  const dialog = await screen.findByRole("dialog", { name: "Invite someone" });
  await userEvent.type(within(dialog).getByLabelText("Full name"), "Ivy Invited");
  await userEvent.type(within(dialog).getByLabelText("Email"), "ivy@example.com");
  await userEvent.click(within(dialog).getByRole("button", { name: "Send invite" }));
  const words = "No new email was sent to ivy@example.com yet. Try Resend invite in a few minutes.";
  expect(await screen.findByText(words)).toHaveAttribute("role", "alert");
  expect(screen.queryByText(/Invite sent/)).toBeNull();
  // The same from the row, when the email could not be sent.
  await userEvent.click(within(rowOf("Ivy Invited")).getByRole("button", { name: "Resend invite" }));
  await vi.waitFor(() => expect(screen.getAllByText(words).length).toBeGreaterThan(0));
  expect(screen.queryByText(/Invite sent/)).toBeNull();
});

test("Cancel invite never removes a person who has accepted since, and the list is read again", async () => {
  // The list was read while Ivy was Invited; she accepted a moment ago.
  let accepted = false;
  const rows = () => [EMMA, accepted ? { ...INVITED, state: "active" as const, since: "2026-12-24T09:00:00Z" } : INVITED];
  const calls: string[] = [];
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("agency_admin"))),
    http.get("*/api/v1/people", () => HttpResponse.json(peoplePage(rows()))),
    http.delete("*/api/v1/members/:id", ({ params, request }) => {
      calls.push(`delete ${params.id}${new URL(request.url).search}`);
      return problem(409, "This person has already accepted. Use Remove access.");
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/people?tab=team" });
  const row = (await screen.findByRole("link", { name: "Ivy Invited" })).closest("li")!;
  await userEvent.click(within(row).getByRole("button", { name: "Cancel invite" }));
  const dialog = await screen.findByRole("dialog", { name: "Cancel this invite?" });
  accepted = true;
  await userEvent.click(within(dialog).getByRole("button", { name: "Cancel invite" }));
  expect(await within(dialog).findByRole("alert")).toHaveTextContent("This person has already accepted. Use Remove access.");
  expect(calls).toEqual(["delete m-ivy?expect=pending"]);
  expect(screen.queryByText("Invite cancelled")).toBeNull();
  // The row was out of date: it now reads Active and offers Remove access.
  await userEvent.click(within(dialog).getByRole("button", { name: "Keep" }));
  const now = rowOf("Ivy Invited");
  expect(await within(now).findByText("Active")).toBeInTheDocument();
  expect(within(now).getByRole("button", { name: "Remove access" })).toBeInTheDocument();
  expect(within(now).queryByRole("button", { name: "Cancel invite" })).toBeNull();
});

test("removing the only person on the last page goes to the page before, not to an empty list", async () => {
  let removed = false;
  const asked: string[] = [];
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("agency_admin"))),
    http.get("*/api/v1/people", async ({ request }) => {
      const page = Number(new URL(request.url).searchParams.get("page"));
      asked.push(`page ${page}`);
      // The API does not clamp the page: past the end it answers no rows and the real total.
      if (page === 2) return HttpResponse.json(removed ? peoplePage([], { page: 2, total: 50, total_pages: 1 }) : peoplePage([TESS], { page: 2, total: 51, total_pages: 2 }));
      await delay(80);
      return HttpResponse.json(peoplePage([{ ...TESS, membership_id: "m-tom", user_id: "u-tom", full_name: "Tom Tenant" }], { page: 1, total: 50, total_pages: 1 }));
    }),
    http.delete("*/api/v1/members/m-tess", () => {
      removed = true;
      return new HttpResponse(null, { status: 204 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/people?tab=tenants&page=2" });
  await userEvent.click(within((await screen.findByRole("link", { name: "Tess Tenant" })).closest("li")!).getByRole("button", { name: "Remove access" }));
  await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Remove access" }));
  // Not even while the last page is on its way.
  await vi.waitFor(() => expect(asked.at(-1)).toBe("page 1"));
  expect(screen.queryByText("No tenants yet")).toBeNull();
  expect(await screen.findByRole("link", { name: "Tom Tenant" })).toBeInTheDocument();
  expect(screen.getByText("50 people")).toBeInTheDocument();
  expect(screen.queryByText("No tenants yet")).toBeNull();
  expect(asked.at(-1)).toBe("page 1");
});

test("after a row has left the list, focus is on the list and not lost", async () => {
  let removed = false;
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("agency_admin"))),
    http.get("*/api/v1/people", () => HttpResponse.json(peoplePage(removed ? [EMMA] : [EMMA, SAM]))),
    http.delete("*/api/v1/members/:id", () => {
      removed = true;
      return new HttpResponse(null, { status: 204 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/people?tab=team" });
  await userEvent.click(within((await screen.findByRole("link", { name: "Sam Staff" })).closest("li")!).getByRole("button", { name: "Remove access" }));
  await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Remove access" }));
  await vi.waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(screen.queryByRole("link", { name: "Sam Staff" })).toBeNull();
  expect(screen.getByRole("group", { name: "Team list" })).toHaveFocus();
});

test("a person who has not accepted goes by their email when no name was typed", async () => {
  peopleApi([EMMA, { ...INVITED, full_name: "" }]);
  renderWithProviders(<AppRoutes />, { route: "/people?tab=team" });
  const row = (await screen.findByRole("link", { name: "ivy@example.com" })).closest("li")!;
  // The email is the row's title, and is written once.
  expect(within(row).getAllByText("ivy@example.com")).toHaveLength(1);
  expect(within(row).getByText("Invited")).toBeInTheDocument();
  expect(within(row).getByRole("button", { name: "Resend invite" })).toHaveAccessibleDescription("ivy@example.com");
});

test("a click outside the invite dialog does not throw away what was typed", async () => {
  peopleApi([EMMA]);
  renderWithProviders(<AppRoutes />, { route: "/people?tab=team" });
  await screen.findByRole("link", { name: "Emma Carter" });
  await userEvent.click(screen.getAllByRole("button", { name: "Invite" })[0]);
  const dialog = await screen.findByRole("dialog", { name: "Invite someone" });
  await userEvent.type(within(dialog).getByLabelText("Full name"), "Nina New");
  // The dimmed page around the dialog.
  await userEvent.click(dialog.parentElement!);
  expect(screen.getByRole("dialog", { name: "Invite someone" })).toBeInTheDocument();
  expect(within(dialog).getByLabelText("Full name")).toHaveValue("Nina New");
  await userEvent.keyboard("{Escape}");
  expect(screen.queryByRole("dialog")).toBeNull();
});

test("a refusal about someone whose row has gone is still shown, by name, with the focus", async () => {
  let gone = false;
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("agency_admin"))),
    http.get("*/api/v1/people", () => HttpResponse.json(peoplePage(gone ? [EMMA] : [EMMA, INVITED]))),
    http.post("*/api/v1/members/:id/resend-invite", () => {
      gone = true; // cancelled in another tab a moment ago
      return problem(409, "This membership is not waiting for an invite.");
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/people?tab=team" });
  const button = within((await screen.findByRole("link", { name: "Ivy Invited" })).closest("li")!).getByRole("button", { name: "Resend invite" });
  await userEvent.click(button);
  const said = await screen.findByText("Ivy Invited: This membership is not waiting for an invite.");
  expect(said).toHaveAttribute("role", "alert");
  expect(screen.queryByRole("link", { name: "Ivy Invited" })).toBeNull();
  await vi.waitFor(() => expect(said).toHaveFocus());
  // It is about this list: another tab does not show it.
  await userEvent.click(screen.getByRole("link", { name: "Landlords" }));
  await vi.waitFor(() => expect(screen.queryByText(/not waiting for an invite/)).toBeNull());
});

test("a page number larger than the API takes goes to the last page", async () => {
  const asked: number[] = [];
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("agency_admin"))),
    http.get("*/api/v1/people", ({ request }) => {
      const page = Number(new URL(request.url).searchParams.get("page"));
      asked.push(page);
      if (page > 10_000) return HttpResponse.json({ type: "validation-error", title: "Invalid request", status: 422 }, { status: 422 });
      return HttpResponse.json(peoplePage(page > 2 ? [] : [SAM], { page, total: 51, total_pages: 2 }));
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/people?tab=team&page=99999999999" });
  expect(await screen.findByRole("link", { name: "Sam Staff" })).toBeInTheDocument();
  expect(asked).toEqual([10_000, 2]);
});

test("a name that takes two lines keeps its place above what follows it", async () => {
  // jsdom has no layout: this pins that the link's own box is not pulled over the badge.
  peopleApi([SAM]);
  renderWithProviders(<AppRoutes />, { route: "/people?tab=team" });
  const link = await screen.findByRole("link", { name: "Sam Staff" });
  expect(link.className).not.toMatch(/(^| )-m[ytb]?-/);
  expect(link).toHaveClass("after:-inset-y-3");
});
