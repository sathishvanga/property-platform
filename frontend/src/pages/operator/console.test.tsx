import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { delay, http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { OPERATOR_PERMS, operatorMe, type Schemas } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

type Account = Schemas["AccountOut"];
type Membership = Schemas["AccountMembershipOut"];

const YOU = { user_id: "u1", full_name: "Emma Carter", email: "emma.carter@example.test", granted_at: "2026-12-01T09:00:00Z", granted_by: "Command line", is_you: true };
const OLIVE = { user_id: "u-olive", full_name: "Olive Operator", email: "olive@example.test", granted_at: "2026-12-10T09:00:00Z", granted_by: "Emma Carter", is_you: false };
const REASON = "Joined the support rota this week";

const refusal = (detail: string, status = 409) => HttpResponse.json({ type: "conflict", title: "Conflict", status, detail }, { status });
const without = (...keys: string[]) => operatorMe(false, OPERATOR_PERMS.filter((p) => !keys.includes(p)));

beforeEach(() => server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(operatorMe()))));

function operatorsApi() {
  const sent: { path: string; body: unknown }[] = [];
  let list = [YOU, OLIVE];
  const record =
    (change: () => typeof list, status = 200) =>
    async ({ request }: { request: Request }) => {
      sent.push({ path: new URL(request.url).pathname, body: await request.json() });
      list = change();
      return HttpResponse.json(list, { status });
    };
  server.use(
    http.get("*/api/v1/operator/operators", () => HttpResponse.json(list)),
    http.post("*/api/v1/operator/operators", record(() => [...list, { user_id: "u-nia", full_name: "Nia New", email: "nia@example.com", granted_at: "2026-12-23T09:00:00Z", granted_by: "Emma Carter", is_you: false }], 201)),
    http.post("*/api/v1/operator/operators/u-olive/remove", record(() => list.filter((o) => o.user_id !== "u-olive"))),
  );
  return sent;
}

test("operators are listed with who granted them, and can be added and removed with a reason", async () => {
  const sent = operatorsApi();
  renderWithProviders(<AppRoutes />, { route: "/operator/operators" });
  expect(await screen.findByRole("heading", { name: "Operators", level: 1 })).toBeInTheDocument();
  expect(screen.getByText("People who can use this console")).toBeInTheDocument();
  // The operator's own email is also in the page's header: the rows are looked for in the list.
  const list = await screen.findByRole("list", { name: "Operators" });
  const you = within(list).getByText("emma.carter@example.test").closest("li")!;
  expect(within(you).getByText("Emma Carter")).toBeInTheDocument();
  expect(within(you).getByText("You")).toBeInTheDocument();
  expect(within(you).getByText("Granted 01 Dec 2026 by command line")).toBeInTheDocument();
  expect(within(you).queryByRole("button")).toBeNull();
  const olive = within(list).getByText("olive@example.test").closest("li")!;
  expect(within(olive).getByText("Granted 10 Dec 2026 by Emma Carter")).toBeInTheDocument();
  expect(within(olive).queryByText("You")).toBeNull();
  // The button says what it does, and whose row it is on.
  expect(within(olive).getByRole("button", { name: "Remove" })).toHaveAccessibleDescription("Olive Operator");

  const add = screen.getByRole("button", { name: "Add an operator" });
  await userEvent.click(add);
  let dialog = await screen.findByRole("dialog", { name: "Add an operator" });
  const email = within(dialog).getByLabelText("Email");
  expect(email).toHaveAccessibleDescription("The exact email of someone who has signed in before.");
  expect(within(dialog).getByText("At least 10 characters. Do not include personal details.")).toBeInTheDocument();
  await userEvent.click(within(dialog).getByRole("button", { name: "Add operator" }));
  expect(email).toHaveFocus();
  expect(email).toHaveAccessibleDescription(expect.stringContaining("Enter their email address"));
  expect(within(dialog).getByLabelText("Reason")).toHaveAccessibleDescription(expect.stringContaining("Give a reason of at least 10 characters"));
  expect(sent).toEqual([]);
  await userEvent.type(email, " nia@example.com ");
  await userEvent.type(within(dialog).getByLabelText("Reason"), REASON);
  await userEvent.click(within(dialog).getByRole("button", { name: "Add operator" }));
  expect(await screen.findByText("Operator added")).toBeInTheDocument();
  expect(sent[0]).toEqual({ path: "/api/v1/operator/operators", body: { email: "nia@example.com", reason: REASON } });
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(add).toHaveFocus();
  // The answer is the new list: no second request is needed to show it.
  expect(screen.getByText("nia@example.com")).toBeInTheDocument();

  await userEvent.click(within(olive).getByRole("button", { name: "Remove" }));
  dialog = await screen.findByRole("dialog", { name: "Remove Olive Operator as an operator?" });
  expect(within(dialog).getByText("They lose access to this console at once and are emailed.")).toBeInTheDocument();
  expect(within(dialog).queryByLabelText("Email")).toBeNull();
  await userEvent.type(within(dialog).getByLabelText("Reason"), "Left the support rota");
  await userEvent.click(within(dialog).getByRole("button", { name: "Remove operator" }));
  expect(await screen.findByText("Operator removed")).toBeInTheDocument();
  expect(sent[1]).toEqual({ path: "/api/v1/operator/operators/u-olive/remove", body: { reason: "Left the support rota" } });
  expect(screen.queryByText("olive@example.test")).toBeNull();
  // The row and its button are gone, so focus goes to the list.
  expect(list).toHaveFocus();
});

test("an operator the API will not add or remove says why in the open dialog", async () => {
  operatorsApi();
  let calls = 0;
  server.use(
    http.post("*/api/v1/operator/operators", async () => {
      calls += 1;
      await delay(60);
      return refusal("No account uses this email. The person must sign in once first.");
    }),
    http.post("*/api/v1/operator/operators/u-olive/remove", () => refusal("The last operator cannot be removed.")),
  );
  renderWithProviders(<AppRoutes />, { route: "/operator/operators" });
  await userEvent.click(await screen.findByRole("button", { name: "Add an operator" }));
  let dialog = await screen.findByRole("dialog");
  await userEvent.type(within(dialog).getByLabelText("Email"), "nobody@example.com");
  await userEvent.type(within(dialog).getByLabelText("Reason"), REASON);
  const add = within(dialog).getByRole("button", { name: "Add operator" });
  fireEvent.click(add);
  fireEvent.click(add);
  expect(await within(dialog).findByRole("alert")).toHaveTextContent("No account uses this email. The person must sign in once first.");
  expect(calls).toBe(1);
  expect(within(dialog).getByLabelText("Email")).toHaveValue("nobody@example.com");
  expect(within(dialog).getByLabelText("Reason")).toHaveValue(REASON);
  await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));

  await userEvent.click(screen.getByRole("button", { name: "Remove" }));
  dialog = await screen.findByRole("dialog", { name: "Remove Olive Operator as an operator?" });
  await userEvent.type(within(dialog).getByLabelText("Reason"), "Left the support rota");
  await userEvent.click(within(dialog).getByRole("button", { name: "Remove operator" }));
  expect(await within(dialog).findByRole("alert")).toHaveTextContent("The last operator cannot be removed.");
  expect(screen.getByText("olive@example.test", { ignore: "[aria-hidden]" })).toBeInTheDocument();
});

test("a list of operators that cannot be loaded offers a retry", async () => {
  let fail = true;
  server.use(http.get("*/api/v1/operator/operators", () => (fail ? HttpResponse.json({ type: "server-error", title: "Server error", status: 500 }, { status: 500 }) : HttpResponse.json([YOU]))));
  renderWithProviders(<AppRoutes />, { route: "/operator/operators" });
  expect(await screen.findByText("Couldn't load this list")).toBeInTheDocument();
  fail = false;
  await userEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(await within(await screen.findByRole("list", { name: "Operators" })).findByText("emma.carter@example.test")).toBeInTheDocument();
});

const ACTIVITY = [
  { id: 4, at: "2026-12-22T10:30:00Z", action: "operator.workspace_suspend", operator_name: "Olive Operator", target_type: "workspace", target_id: "ws-prime", target_label: "Prime Property Management", reason: "Reports about adverts" },
  { id: 3, at: "2026-12-21T15:05:00Z", action: "marketplace.take_down", operator_name: "Olive Operator", target_type: "listing", target_id: "k3J9xQ2mP0aZ", target_label: "Bright flat", reason: "Asked for money first" },
  { id: 2, at: "2026-12-20T08:00:00Z", action: "operator.account_lookup", operator_name: "Emma Carter", target_type: "user", target_id: "u-lara", target_label: null, reason: null },
  { id: 1, at: "2026-12-01T09:00:00Z", action: "operator.grant", operator_name: null, target_type: "user", target_id: "u1", target_label: "Emma Carter", reason: null },
];

function activityApi(items: unknown[] = ACTIVITY, total_pages = 1) {
  const seen: Record<string, string>[] = [];
  server.use(
    http.get("*/api/v1/operator/operators", () => HttpResponse.json([YOU, OLIVE])),
    http.get("*/api/v1/operator/activity", ({ request }) => {
      const query = Object.fromEntries(new URL(request.url).searchParams);
      seen.push(query);
      return HttpResponse.json({ items, page: Number(query.page), total: items.length, total_pages });
    }),
  );
  return seen;
}

test("activity lists what operators did and filters by action and operator", async () => {
  const seen = activityApi();
  renderWithProviders(<AppRoutes />, { route: "/operator/activity" });
  expect(await screen.findByRole("heading", { name: "Operator activity", level: 1 })).toBeInTheDocument();
  expect(screen.getByText("What operators did, newest first")).toBeInTheDocument();
  // A row reads as one line; a part there is nothing for is left out; its target is a link in the line.
  const rows = async () => (await within(screen.getByRole("main")).findAllByRole("listitem")).map((li) => li.textContent);
  expect(await rows()).toEqual([
    "22 Dec 2026, 10:30 - Olive Operator - Workspace suspended - Prime Property Management - Reports about adverts",
    "21 Dec 2026, 15:05 - Olive Operator - Listing taken down - Bright flat - Asked for money first",
    "20 Dec 2026, 08:00 - Emma Carter - Account looked up",
    "01 Dec 2026, 09:00 - Command line - Operator added - Emma Carter",
  ]);
  expect(screen.getByRole("link", { name: "Prime Property Management" })).toHaveAttribute("href", "/operator/workspaces/ws-prime");
  expect(screen.getByRole("link", { name: "Bright flat" })).toHaveAttribute("href", "/operator/listings/k3J9xQ2mP0aZ");
  expect(within(screen.getByRole("main")).queryByRole("link", { name: "Emma Carter" })).toBeNull();
  expect(screen.getByRole("status")).toHaveTextContent("4 actions");
  expect(seen).toEqual([{ page: "1" }]);

  const actions = within(screen.getByRole("combobox", { name: "Action" })).getAllByRole("option").map((o) => o.textContent);
  expect(actions).toEqual([
    "All actions", "Agency created", "Advertising approved", "Advertising refused", "Workspace suspended", "Workspace reinstated", "Admin invited",
    "Listing taken down", "Listing restored", "Report dismissed", "Operator added", "Operator removed", "Account looked up", "Invite resent",
  ]);
  await userEvent.selectOptions(screen.getByRole("combobox", { name: "Action" }), "Workspace suspended");
  await waitFor(() => expect(seen.at(-1)).toEqual({ action: "operator.workspace_suspend", page: "1" }));
  expect(await within(screen.getByRole("combobox", { name: "Operator" })).findByRole("option", { name: "Olive Operator" })).toBeInTheDocument();
  await userEvent.selectOptions(screen.getByRole("combobox", { name: "Operator" }), "Olive Operator");
  await waitFor(() => expect(seen.at(-1)).toEqual({ action: "operator.workspace_suspend", operator: "u-olive", page: "1" }));
  await userEvent.selectOptions(screen.getByRole("combobox", { name: "Action" }), "All actions");
  await waitFor(() => expect(seen.at(-1)).toEqual({ operator: "u-olive", page: "1" }));
});

test("activity pages, keeps its filters in the address and says when nothing matches", async () => {
  const seen = activityApi(ACTIVITY, 3);
  const first = renderWithProviders(<AppRoutes />, { route: "/operator/activity?action=operator.grant&page=2" });
  const pages = await screen.findByRole("navigation", { name: "Pages" });
  expect(seen[0]).toEqual({ action: "operator.grant", page: "2" });
  expect(screen.getByRole("combobox", { name: "Action" })).toHaveValue("operator.grant");
  expect(within(pages).getByText("Page 2 of 3")).toBeInTheDocument();
  await userEvent.click(within(pages).getByRole("button", { name: "Next" }));
  await waitFor(() => expect(seen.at(-1)).toEqual({ action: "operator.grant", page: "3" }));
  // Changing a filter starts again at the first page.
  await userEvent.selectOptions(screen.getByRole("combobox", { name: "Action" }), "Operator removed");
  await waitFor(() => expect(seen.at(-1)).toEqual({ action: "operator.revoke", page: "1" }));
  first.unmount();

  activityApi([]);
  renderWithProviders(<AppRoutes />, { route: "/operator/activity" });
  expect(await screen.findByText("No actions match")).toBeInTheDocument();
});

test("a page number past the end of the activity goes to the last page, and an action that does not exist is not sent", async () => {
  const seen: Record<string, string>[] = [];
  server.use(
    http.get("*/api/v1/operator/operators", () => HttpResponse.json([YOU, OLIVE])),
    http.get("*/api/v1/operator/activity", ({ request }) => {
      const query = Object.fromEntries(new URL(request.url).searchParams);
      seen.push(query);
      // The API does not clamp the page: past the end it answers no rows and the real total.
      const page = Number(query.page);
      return HttpResponse.json({ items: page <= 2 ? ACTIVITY : [], page, total: 54, total_pages: 2 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/operator/activity?action=made.up&page=9" });
  expect(await within(await screen.findByRole("navigation", { name: "Pages" })).findByText("Page 2 of 2")).toBeInTheDocument();
  expect(screen.queryByText("No actions match")).toBeNull();
  expect(screen.queryByText("Couldn't load this list")).toBeNull();
  // The made-up action was never sent, and the filter reads "All actions".
  expect(seen.every((q) => !("action" in q))).toBe(true);
  expect(seen.at(-1)).toEqual({ page: "2" });
  expect(screen.getByRole("combobox", { name: "Action" })).toHaveValue("");
});

test("an operator who cannot list operators has no operator filter, and targets they cannot open are words", async () => {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(operatorMe(false, ["platform.activity.view"]))));
  let asked = 0;
  const seen = activityApi();
  server.use(
    http.get("*/api/v1/operator/operators", () => {
      asked += 1;
      return HttpResponse.json([YOU, OLIVE]);
    }),
  );
  // The console opens on the one page this operator may see.
  renderWithProviders(<AppRoutes />, { route: "/operator?operator=u-olive" });
  expect(await screen.findByRole("heading", { name: "Operator activity", level: 1 })).toBeInTheDocument();
  expect(await screen.findByText("Prime Property Management")).toBeInTheDocument();
  expect(screen.getByRole("combobox", { name: "Action" })).toBeInTheDocument();
  expect(screen.queryByRole("combobox", { name: "Operator" })).toBeNull();
  expect(within(screen.getByRole("main")).queryByRole("link")).toBeNull();
  expect(within(screen.getByRole("navigation", { name: "Operator" })).getAllByRole("link").map((a) => a.textContent)).toEqual(["Activity"]);
  expect(seen).toEqual([{ page: "1" }]);
  expect(asked).toBe(0);
});

test("activity that cannot be loaded shows the API's reason and a retry", async () => {
  let fail = true;
  activityApi();
  server.use(
    http.get("*/api/v1/operator/activity", () =>
      fail ? HttpResponse.json({ type: "validation-error", title: "Validation error", status: 422, detail: "Choose an operator from the list." }, { status: 422 }) : HttpResponse.json({ items: [], page: 1, total: 0, total_pages: 0 }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/operator/activity?operator=u-gone" });
  expect(await screen.findByText("Couldn't load this list")).toBeInTheDocument();
  expect(screen.getByText("Choose an operator from the list.")).toBeInTheDocument();
  // An operator from a kept address who is no longer one is still named in the filter.
  expect(await within(screen.getByRole("combobox", { name: "Operator" })).findByRole("option", { name: "No longer an operator" })).toBeInTheDocument();
  expect(screen.getByRole("combobox", { name: "Operator" })).toHaveValue("u-gone");
  fail = false;
  await userEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(await screen.findByText("No actions match")).toBeInTheDocument();
});

const membership = (overrides: Partial<Membership> = {}): Membership => ({
  membership_id: "m-lara",
  workspace_id: "ws-prime",
  workspace_name: "Prime Property Management",
  workspace_kind: "agency",
  workspace_status: "active",
  role: "landlord",
  state: "invite_expired",
  invited_at: "2026-12-01T09:00:00Z",
  invite_expires_at: "2026-12-08T09:00:00Z",
  since: "2026-12-01T09:00:00Z",
  can_resend: true,
  ...overrides,
});
const LARA: Account = { found: true, user_id: "u-lara", full_name: "Lara Landlord", last_sign_in_at: null, erased: false, memberships: [membership()] };

/** `email_sent` is what a resend answers: whether the invite email really went (spec D63). */
function accountsApi(account: Account = LARA, email_sent = true) {
  const calls = { bodies: [] as unknown[], resent: [] as string[] };
  server.use(
    http.post("*/api/v1/operator/accounts/lookup", async ({ request }) => {
      // The email travels in the body only: an address would be kept in logs and history.
      expect(new URL(request.url).search).toBe("");
      calls.bodies.push(await request.json());
      return HttpResponse.json(account);
    }),
    http.post("*/api/v1/operator/memberships/:id/resend-invite", ({ params }) => {
      calls.resent.push(String(params.id));
      return HttpResponse.json({ email_sent });
    }),
  );
  return calls;
}

test("account lookup sends the email in the body and shows only access facts", async () => {
  const calls = accountsApi();
  renderWithProviders(<AppRoutes />, { route: "/operator/accounts" });
  expect(await screen.findByRole("heading", { name: "Account lookup", level: 1 })).toBeInTheDocument();
  expect(screen.getByText("Type the exact email of the person. Every lookup is recorded.")).toBeInTheDocument();
  const email = screen.getByLabelText("Email");
  expect(email).toHaveAttribute("autocomplete", "off");
  // Nothing is looked up, or recorded, for something that is not an email.
  await userEvent.click(screen.getByRole("button", { name: "Look up" }));
  expect(email).toHaveAccessibleDescription("Enter an email address");
  await userEvent.type(email, "lara");
  await userEvent.click(screen.getByRole("button", { name: "Look up" }));
  expect(email).toHaveAccessibleDescription("Enter an email address");
  expect(calls.bodies).toEqual([]);
  await userEvent.type(email, "@example.com ");
  await userEvent.click(screen.getByRole("button", { name: "Look up" }));
  // The result names the email it is about.
  const result = await screen.findByRole("region", { name: "Account found for lara@example.com" });
  expect(calls.bodies).toEqual([{ email: "lara@example.com" }]);
  expect(result.parentElement).toHaveAttribute("aria-live", "polite");
  expect(within(result).getByText("Name: Lara Landlord")).toBeInTheDocument();
  expect(within(result).getByText("Has never signed in")).toBeInTheDocument();
  expect(within(result).queryByText("This person's data has been erased.")).toBeNull();
  expect(within(result).getByRole("heading", { name: "Workspaces", level: 3 })).toBeInTheDocument();
  const link = within(result).getByRole("link", { name: "Prime Property Management" });
  expect(link).toHaveAttribute("href", "/operator/workspaces/ws-prime");
  const row = link.closest("li")!;
  expect(within(row).getByText("Agency")).toBeInTheDocument();
  expect(within(row).getByText("Landlord")).toBeInTheDocument();
  expect(within(row).getByText("Invite expired")).toBeInTheDocument();
  expect(within(row).getByText("Invite expired 08 Dec 2026")).toBeInTheDocument();
  expect(within(row).queryByText("Workspace suspended")).toBeNull();
  const resend = within(row).getByRole("button", { name: "Resend invite" });
  expect(resend).toHaveAccessibleDescription("Prime Property Management");
  fireEvent.click(resend);
  fireEvent.click(resend);
  expect(await screen.findByText("Invite sent to lara@example.com")).toHaveAttribute("role", "status");
  expect(calls.resent).toEqual(["m-lara"]);
  // The row is changed where it is: the lookup is a recorded action and is not run again.
  expect(within(row).getByText("Invited")).toBeInTheDocument();
  expect(within(row).queryByText("Invite expired")).toBeNull();
  expect(within(row).getByText("A new invite was sent to lara@example.com just now.")).toBeInTheDocument();
  expect(within(row).queryByRole("button", { name: "Resend invite" })).toBeNull();
  expect(calls.bodies).toHaveLength(1);
  // A result is about the email that was sent: it goes when the field is changed.
  await userEvent.type(email, "x");
  expect(screen.queryByRole("region", { name: /Account found/ })).toBeNull();
});

test("an answer that arrives after the email was changed is never shown beside the other email", async () => {
  let release = () => {};
  const held = new Promise<void>((resolve) => (release = resolve));
  server.use(
    http.post("*/api/v1/operator/accounts/lookup", async () => {
      await held;
      return HttpResponse.json(LARA);
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/operator/accounts" });
  const email = await screen.findByLabelText("Email");
  await userEvent.type(email, "lara@example.com");
  await userEvent.click(screen.getByRole("button", { name: "Look up" }));
  // While the answer is on its way the operator types another email.
  await userEvent.clear(email);
  await userEvent.type(email, "someone.else@example.com");
  release();
  await waitFor(() => expect(screen.getByRole("button", { name: "Look up" })).toBeEnabled());
  expect(screen.queryByRole("region")).toBeNull();
  expect(screen.queryByText("Name: Lara Landlord")).toBeNull();
  expect(screen.queryByRole("button", { name: "Resend invite" })).toBeNull();
});

test("an invite that cannot be sent again says why and has no button; one that sent no email is not called sent", async () => {
  const calls = accountsApi(
    {
      ...LARA,
      memberships: [
        // Nobody is invited into a suspended workspace (spec D54): the API says so with can_resend.
        membership({ membership_id: "m-susp", workspace_id: "ws-susp", workspace_name: "Suspended Lets", workspace_status: "suspended", can_resend: false }),
        membership({ membership_id: "m-ok", workspace_id: "ws-ok", workspace_name: "Open Lets", state: "invited", invite_expires_at: "2026-12-30T09:00:00Z" }),
      ],
    },
    false,
  );
  renderWithProviders(<AppRoutes />, { route: "/operator/accounts" });
  await userEvent.type(await screen.findByLabelText("Email"), "lara@example.com{Enter}");
  const result = await screen.findByRole("region", { name: "Account found for lara@example.com" });
  const [suspended, open] = within(result).getAllByRole("listitem");
  expect(within(suspended).getByText("Workspace suspended")).toBeInTheDocument();
  expect(within(suspended).getByText("No invite can be sent while the workspace is suspended. Reinstate it first.")).toBeInTheDocument();
  expect(within(suspended).queryByRole("button")).toBeNull();
  // The email could not be sent: the row says so and keeps its button.
  await userEvent.click(within(open).getByRole("button", { name: "Resend invite" }));
  expect(await within(open).findByRole("alert")).toHaveTextContent("No new email was sent to lara@example.com yet. Try Resend invite in a few minutes.");
  expect(screen.queryByText(/Invite sent/)).toBeNull();
  expect(within(open).getByRole("button", { name: "Resend invite" })).toBeEnabled();
  expect(within(open).getByText("Invited 01 Dec 2026 - expires 30 Dec 2026")).toBeInTheDocument();
  expect(calls.resent).toEqual(["m-ok"]);
});

test("an account's facts are worded for each case, and a resend the API refuses says why", async () => {
  accountsApi({
    found: true,
    user_id: "u-sam",
    full_name: "",
    last_sign_in_at: "2026-12-20T09:00:00Z",
    erased: true,
    memberships: [
      membership({ membership_id: "m-1", workspace_id: "ws-carter", workspace_name: "My properties", workspace_kind: "self_managed", workspace_status: "active", role: "owner_landlord", state: "active", can_resend: false, since: "2026-11-02T09:00:00Z" }),
      membership({ membership_id: "m-2", workspace_status: "active", role: "agency_staff", state: "invited", invite_expires_at: "2026-12-30T09:00:00Z" }),
      // An erased person is never invited again: the API says so with can_resend.
      membership({ membership_id: "m-3", workspace_id: "ws-old", workspace_name: "Old Lets", state: "invite_expired", can_resend: false }),
    ],
  });
  // The second answer is the one the API gives for a workspace suspended since the lookup (D54).
  let refusals = 0;
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(without("platform.workspaces.view", "platform.workspaces.manage"))),
    http.post("*/api/v1/operator/memberships/m-2/resend-invite", () => {
      refusals += 1;
      return refusal(refusals === 1 ? "An invite was sent to this person in the last 10 minutes." : "This workspace is suspended, so nobody can be invited into it. Reinstate it first.");
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/operator/accounts" });
  await userEvent.type(await screen.findByLabelText("Email"), "sam@example.com{Enter}");
  const result = await screen.findByRole("region", { name: "Account found for sam@example.com" });
  expect(within(result).getByText("Name: Not recorded")).toBeInTheDocument();
  expect(within(result).getByText("Last signed in: 20 Dec 2026")).toBeInTheDocument();
  expect(within(result).getByText("This person's data has been erased.")).toBeInTheDocument();
  // Without the right to see workspaces, a workspace's name is words, not a link.
  expect(within(result).queryByRole("link")).toBeNull();
  const [own, staff, old] = within(result).getAllByRole("listitem");
  expect(within(own).getByText("My properties")).toBeInTheDocument();
  expect(within(own).getByText("Private landlord")).toBeInTheDocument();
  expect(within(own).getByText("Owner")).toBeInTheDocument();
  expect(within(own).getByText("Active")).toBeInTheDocument();
  expect(within(own).getByText("Active since 02 Nov 2026")).toBeInTheDocument();
  expect(within(own).queryByText("Workspace suspended")).toBeNull();
  expect(within(own).queryByRole("button")).toBeNull();
  expect(within(staff).getByText("Agency staff")).toBeInTheDocument();
  expect(within(staff).getByText("Invited 01 Dec 2026 - expires 30 Dec 2026")).toBeInTheDocument();
  expect(within(old).getByText("No invite can be sent: this person's data has been erased.")).toBeInTheDocument();
  expect(within(old).queryByRole("button")).toBeNull();
  // No dialog is open, so the API's sentence is said on the row, where it stays to be read.
  await userEvent.click(within(staff).getByRole("button", { name: "Resend invite" }));
  expect(await within(staff).findByRole("alert")).toHaveTextContent("An invite was sent to this person in the last 10 minutes.");
  expect(within(own).queryByRole("alert")).toBeNull();
  await userEvent.click(within(staff).getByRole("button", { name: "Resend invite" }));
  await waitFor(() => expect(within(staff).getByRole("alert")).toHaveTextContent("This workspace is suspended, so nobody can be invited into it. Reinstate it first."));
  expect(screen.getAllByRole("alert")).toHaveLength(1);
});

test("an unknown email, and an account in no workspace, say so in plain words", async () => {
  accountsApi({ found: false, erased: false, memberships: [] });
  renderWithProviders(<AppRoutes />, { route: "/operator/accounts" });
  await userEvent.type(await screen.findByLabelText("Email"), "nobody@example.com");
  await userEvent.click(screen.getByRole("button", { name: "Look up" }));
  const result = await screen.findByRole("region", { name: "No account uses nobody@example.com" });
  expect(within(result).getByText("The person has never signed in and has not been invited.")).toBeInTheDocument();
  expect(within(result).queryByText("Workspaces")).toBeNull();

  accountsApi({ ...LARA, memberships: [] });
  await userEvent.clear(screen.getByLabelText("Email"));
  await userEvent.type(screen.getByLabelText("Email"), "lara@example.com");
  await userEvent.click(screen.getByRole("button", { name: "Look up" }));
  const found = await screen.findByRole("region", { name: "Account found for lara@example.com" });
  expect(within(found).getByText("This account does not belong to any workspace.")).toBeInTheDocument();
});

test("a lookup the API refuses shows its reason, and a double press looks up once", async () => {
  let calls = 0;
  let answer: () => Response = () => refusal("Too many lookups. Try again in a minute.", 429);
  server.use(
    http.post("*/api/v1/operator/accounts/lookup", async () => {
      calls += 1;
      await delay(60);
      return answer();
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/operator/accounts" });
  const email = await screen.findByLabelText("Email");
  await userEvent.type(email, "lara@example.com");
  const button = screen.getByRole("button", { name: "Look up" });
  fireEvent.click(button);
  fireEvent.click(button);
  expect(await screen.findByRole("alert")).toHaveTextContent("Too many lookups. Try again in a minute.");
  expect(calls).toBe(1);
  expect(screen.queryByRole("region")).toBeNull();
  // The API's own message about the email goes under the field.
  answer = () => HttpResponse.json({ type: "validation-error", title: "Validation error", status: 422, errors: [{ loc: ["body", "email"], msg: "Value error, Enter an email address" }] }, { status: 422 });
  await userEvent.click(button);
  await waitFor(() => expect(email).toHaveAccessibleDescription("Enter an email address"));
  expect(calls).toBe(2);
});

test("each page is not found for an operator without its permission, and asks the API nothing", async () => {
  let asked = 0;
  const count = () => {
    asked += 1;
    return HttpResponse.json([]);
  };
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(operatorMe(false, ["marketplace.reports.view"]))),
    http.get("*/api/v1/operator/operators", count),
    http.get("*/api/v1/operator/activity", count),
  );
  for (const route of ["/operator/operators", "/operator/activity", "/operator/accounts"]) {
    const page = renderWithProviders(<AppRoutes />, { route });
    expect(await screen.findByRole("heading", { name: "Page not found" })).toBeInTheDocument();
    page.unmount();
  }
  expect(asked).toBe(0);
});
