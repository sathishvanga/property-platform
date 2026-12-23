import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { meFixture, personFixture, type Role } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

const LANDLORD = personFixture({
  user_id: "u-lara",
  full_name: "Lara Landlord",
  email: "lara@example.com",
  memberships: [{ role_key: "landlord", status: "pending" }],
  access: [{ membership_id: "m-lara", role: "landlord", state: "invite_expired", invited_at: "2026-12-01T09:00:00Z", invite_expires_at: "2026-12-08T09:00:00Z", since: "2026-12-01T09:00:00Z" }],
  history: [
    { at: "2026-12-05T09:00:00Z", action: "member.resend_invite", role: null, by_name: "Emma Carter" },
    { at: "2026-12-01T09:00:00Z", action: "member.invite", role: null, by_name: "" },
  ],
});

function show(person: ReturnType<typeof personFixture>, role: Role = "agency_admin") {
  let current = person;
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))),
    http.get(`*/api/v1/people/${person.user_id}`, () => HttpResponse.json(current)),
  );
  renderWithProviders(<AppRoutes />, { route: `/people/${person.user_id}` });
  return { becomes: (next: ReturnType<typeof personFixture>) => (current = next) };
}

test("the person page shows each role's access with its actions, and the history", async () => {
  let resent = "";
  server.use(
    http.post("*/api/v1/members/:id/resend-invite", ({ params }) => {
      resent = String(params.id);
      return HttpResponse.json({ email_sent: true });
    }),
  );
  const page = show(LANDLORD, "agency_staff");
  const access = await screen.findByRole("region", { name: "Access" });
  expect(within(access).getByText("Landlord")).toBeInTheDocument();
  expect(within(access).getByText("Invite expired")).toBeInTheDocument();
  expect(within(access).getByText("Invite expired 08 Dec 2026")).toBeInTheDocument();
  expect(within(access).getAllByRole("button").map((b) => b.textContent)).toEqual(["Resend invite", "Cancel invite"]);
  expect(within(access).getByRole("button", { name: "Resend invite" })).toHaveAccessibleDescription("Lara Landlord");
  // Access comes first on the page, then its history.
  const regions = screen.getAllByRole("region").map((r) => r.getAttribute("aria-labelledby") && r.querySelector("h2")?.textContent);
  expect(regions.slice(0, 3)).toEqual(["Access", "Access history", "Contact details"]);
  const history = screen.getByRole("region", { name: "Access history" });
  expect(within(history).getAllByRole("listitem").map((li) => li.textContent)).toEqual(["05 Dec 2026 - Invite resent - Emma Carter", "01 Dec 2026 - Invited"]);

  // The page is read again after the action, so the new state shows.
  page.becomes({
    ...LANDLORD,
    access: [{ ...LANDLORD.access[0], state: "invited", invited_at: "2026-12-23T09:00:00Z", invite_expires_at: "2026-12-30T09:00:00Z" }],
    history: [{ at: "2026-12-23T09:00:00Z", action: "member.resend_invite", role: null, by_name: "Emma Carter" }, ...LANDLORD.history],
  });
  await userEvent.click(within(access).getByRole("button", { name: "Resend invite" }));
  expect(await screen.findByText("Invite sent to lara@example.com")).toHaveAttribute("role", "status");
  expect(resent).toBe("m-lara");
  expect(await within(access).findByText("Invited 23 Dec 2026 - expires 30 Dec 2026")).toBeInTheDocument();
  expect(within(history).getAllByRole("listitem")).toHaveLength(3);
});

test("a team member's role is changed from their page, after the question", async () => {
  const SAM = personFixture({
    user_id: "u-sam",
    full_name: "Sam Staff",
    email: "sam@example.com",
    memberships: [{ role_key: "agency_staff", status: "active" }],
    applications: [],
    access: [
      { membership_id: "m-sam", role: "agency_staff", state: "active", invited_at: "2026-12-01T09:00:00Z", invite_expires_at: null, since: "2026-12-02T09:00:00Z" },
      { membership_id: "m-sam-old", role: "landlord", state: "removed", invited_at: null, invite_expires_at: null, since: "2026-11-20T09:00:00Z" },
    ],
    history: [
      { at: "2026-12-02T09:00:00Z", action: "membership.activate", role: null, by_name: "Sam Staff" },
      { at: "2026-11-20T09:00:00Z", action: "member.remove", role: null, by_name: "Emma Carter" },
      { at: "2026-11-10T09:00:00Z", action: "member.role_change", role: "agency_admin", by_name: "Emma Carter" },
      { at: "2026-11-09T09:00:00Z", action: "member.role_change", role: "agency_staff", by_name: "Emma Carter" },
      { at: "2026-11-08T09:00:00Z", action: "member.restore", role: null, by_name: "Emma Carter" },
      { at: "2026-11-07T09:00:00Z", action: "member.leave", role: null, by_name: "Sam Staff" },
    ],
  });
  let body: unknown = null;
  server.use(
    http.post("*/api/v1/members/m-sam/role", async ({ request }) => {
      body = await request.json();
      return HttpResponse.json({});
    }),
  );
  show(SAM);
  const access = await screen.findByRole("region", { name: "Access" });
  const rows = within(access).getAllByRole("listitem");
  expect(rows).toHaveLength(2);
  expect(within(rows[0]).getByText("Agency staff")).toBeInTheDocument();
  expect(within(rows[0]).getByText("Active since 02 Dec 2026")).toBeInTheDocument();
  expect(within(rows[0]).getAllByRole("button").map((b) => b.textContent)).toEqual(["Make admin", "Remove access"]);
  expect(within(rows[1]).getByText("Access removed 20 Nov 2026")).toBeInTheDocument();
  expect(within(rows[1]).getAllByRole("button").map((b) => b.textContent)).toEqual(["Restore access"]);
  expect(within(screen.getByRole("region", { name: "Access history" })).getAllByRole("listitem").map((li) => li.textContent)).toEqual([
    "02 Dec 2026 - Joined - Sam Staff",
    "20 Nov 2026 - Access removed - Emma Carter",
    "10 Nov 2026 - Made admin - Emma Carter",
    "09 Nov 2026 - Made staff - Emma Carter",
    "08 Nov 2026 - Access restored - Emma Carter",
    "07 Nov 2026 - Left - Sam Staff",
  ]);
  await userEvent.click(within(rows[0]).getByRole("button", { name: "Make admin" }));
  const dialog = await screen.findByRole("dialog", { name: "Make Sam Staff an admin?" });
  await userEvent.click(within(dialog).getByRole("button", { name: "Make admin" }));
  expect(await screen.findByText("Sam Staff is now an admin")).toBeInTheDocument();
  expect(body).toEqual({ role: "agency_admin" });
});

test("no history reads as none recorded, and an erased person has no actions", async () => {
  show({ ...LANDLORD, erased: true, full_name: "", email: null, history: [], access: [{ ...LANDLORD.access[0], state: "removed" }] });
  expect(await screen.findByText("No access changes recorded")).toBeInTheDocument();
  const access = screen.getByRole("region", { name: "Access" });
  expect(within(access).getByText("Access removed")).toBeInTheDocument();
  expect(within(access).queryByRole("button")).toBeNull();
});

test("your own page has no actions and points to Profile for leaving", async () => {
  const me = meFixture("agency_admin");
  show(
    personFixture({
      user_id: me.user.id,
      full_name: "Emma Carter",
      email: "emma.carter@example.test",
      applications: [],
      access: [{ membership_id: "m-emma", role: "agency_admin", state: "active", invited_at: null, invite_expires_at: null, since: "2026-11-01T09:00:00Z" }],
    }),
  );
  const access = await screen.findByRole("region", { name: "Access" });
  expect(within(access).getByText("Agency admin")).toBeInTheDocument();
  expect(within(access).queryByRole("button")).toBeNull();
  expect(within(access).getByText(/This is you\. To leave, open/)).toBeInTheDocument();
  expect(within(access).getByRole("link", { name: "Profile" })).toHaveAttribute("href", "/profile");
});

test("someone with no access here reads so", async () => {
  show(personFixture({ access: [] }));
  expect(await within(await screen.findByRole("region", { name: "Access" })).findByText("No current access.")).toBeInTheDocument();
});

test("after access is removed from the person page, focus is on the list of roles and not lost", async () => {
  const sam = personFixture({
    user_id: "u-sam",
    full_name: "Sam Staff",
    email: "sam@example.com",
    applications: [],
    access: [{ membership_id: "m-sam", role: "agency_staff", state: "active", invited_at: "2026-12-01T09:00:00Z", invite_expires_at: null, since: "2026-12-02T09:00:00Z" }],
  });
  server.use(http.delete("*/api/v1/members/m-sam", () => new HttpResponse(null, { status: 204 })));
  const page = show(sam);
  const access = await screen.findByRole("region", { name: "Access" });
  // "Remove access" is replaced by "Restore access", so the button that opened the question goes.
  page.becomes({ ...sam, access: [{ ...sam.access[0], state: "removed", since: "2026-12-24T09:00:00Z" }] });
  await userEvent.click(within(access).getByRole("button", { name: "Remove access" }));
  await userEvent.click(within(await screen.findByRole("dialog", { name: "Remove access?" })).getByRole("button", { name: "Remove access" }));
  expect(await within(access).findByRole("button", { name: "Restore access" })).toBeInTheDocument();
  await vi.waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(within(access).getByRole("list", { name: "Access" })).toHaveFocus();
});

test("an invite the API will not send again says why on the role it is about", async () => {
  server.use(
    http.post("*/api/v1/members/:id/resend-invite", () =>
      HttpResponse.json({ type: "conflict", title: "Conflict", status: 409, detail: "An invite was sent to this person in the last 10 minutes." }, { status: 409 }),
    ),
  );
  show(LANDLORD);
  const access = await screen.findByRole("region", { name: "Access" });
  await userEvent.click(within(access).getByRole("button", { name: "Resend invite" }));
  expect(await within(access).findByRole("alert")).toHaveTextContent("An invite was sent to this person in the last 10 minutes.");
});
