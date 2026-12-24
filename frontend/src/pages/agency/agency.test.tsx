import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { delay, http, HttpResponse } from "msw";
import type { Me } from "@/api/client";
import { loginRedirect } from "@/auth/loginRedirect";
import { AppRoutes } from "@/routes";
import { agencyCreatedFixture, meFixture, membershipFixture, pendingInvite } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";
import { agencyBody, EMPTY_AGENCY, optionLabel, REDRESS_OPTIONS, validateAgency } from "./agencyForm";

const NO_ACCESS: Me = meFixture("tenant", { memberships: [], active_membership_id: null, permissions: [] });
const FILLED = {
  ...EMPTY_AGENCY,
  name: "Prime Property Management",
  public_label: "Prime Lettings",
  contact_email: "office@example.com",
  contact_phone: "020 7946 0000",
  office_postcode: "E14 5AB",
};
const SUSPENDED_INVITE = "This workspace is suspended, so the invite cannot be accepted yet. You can accept it once the workspace is reinstated.";

afterEach(() => vi.restoreAllMocks());

async function fillRequired() {
  await userEvent.type(await screen.findByLabelText("Agency name"), FILLED.name);
  await userEvent.type(screen.getByLabelText("Name shown on listings"), FILLED.public_label);
  await userEvent.type(screen.getByLabelText("Contact email"), FILLED.contact_email);
  await userEvent.type(screen.getByLabelText("Contact phone"), FILLED.contact_phone);
  await userEvent.type(screen.getByLabelText("Office postcode"), FILLED.office_postcode);
}

/** `/auth/me` answers "no access" until the new agency is opened, then the admin of it. */
function signUpApi(create: () => Response | Promise<Response>) {
  const calls = { created: [] as unknown[], switched: null as unknown };
  const after = meFixture("agency_admin", { memberships: [membershipFixture({ advertising_status: "waiting" })] });
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(calls.switched ? after : NO_ACCESS)),
    http.post("*/api/v1/agencies", async ({ request }) => {
      calls.created.push(await request.json());
      return create();
    }),
    http.post("*/api/v1/auth/switch-membership", async ({ request }) => {
      calls.switched = await request.json();
      return new HttpResponse(null, { status: 204 });
    }),
  );
  return calls;
}

test("validateAgency asks for the required fields and the terms, in the API's words", () => {
  expect(validateAgency(EMPTY_AGENCY, { terms: false })).toEqual({
    name: "Enter the agency's name",
    public_label: "Enter the name shown on listings",
    contact_email: "Enter a contact email",
    contact_phone: "Enter a contact phone number",
    office_postcode: "Enter your office postcode",
    accept_terms: "You must agree to the terms to continue",
  });
  expect(validateAgency(FILLED, { terms: true })).toEqual({});
  expect(validateAgency(FILLED, { terms: null })).toEqual({});
  expect(validateAgency({ ...FILLED, cmp_state: "member" }, { terms: true })).toEqual({ cmp_scheme: "Choose a scheme" });
  expect(validateAgency({ ...FILLED, name: "x", public_label: "y".repeat(81) }, { terms: true })).toEqual({
    name: "Enter between 2 and 120 characters",
    public_label: "Enter between 2 and 80 characters",
  });
  expect(
    validateAgency({ ...FILLED, contact_email: "office", contact_phone: "12", office_postcode: "nowhere", fees_url: "http://prime.example.com/fees" }, { terms: true }),
  ).toEqual({
    contact_email: "Enter an email address",
    contact_phone: "Enter a phone number of 7 to 20 digits",
    office_postcode: "Enter a full UK postcode",
    fees_url: "Enter a link that starts with https://",
  });
  expect(validateAgency({ ...FILLED, contact_phone: "+44 (0)20 7946-0000", office_postcode: "e145ab", fees_url: "https://prime.example.com/fees" }, { terms: true })).toEqual({});
  expect(validateAgency({ ...FILLED, fees_url: "HTTPS://prime.example.com/fees" }, { terms: true })).toEqual({});
});

test("agencyBody sends empty optional fields as null and a scheme only for a member", () => {
  expect(agencyBody({ ...FILLED, redress_number: "T1", cmp_state: "no_client_money", cmp_scheme: "rics", cmp_number: "C1", fees_url: " " })).toEqual({
    name: "Prime Property Management",
    public_label: "Prime Lettings",
    contact_email: "office@example.com",
    contact_phone: "020 7946 0000",
    office_postcode: "E14 5AB",
    office_address: null,
    redress_scheme: null,
    redress_number: null,
    cmp_state: "no_client_money",
    cmp_scheme: null,
    cmp_number: null,
    fees_url: null,
  });
  expect(agencyBody({ ...FILLED, redress_scheme: "tpo", redress_number: " T1 ", cmp_state: "member", cmp_scheme: "rics", cmp_number: "C1" })).toMatchObject({
    redress_scheme: "tpo",
    redress_number: "T1",
    cmp_state: "member",
    cmp_scheme: "rics",
    cmp_number: "C1",
  });
  expect(optionLabel(REDRESS_OPTIONS, "tpo")).toBe("The Property Ombudsman");
  expect(optionLabel(REDRESS_OPTIONS, null)).toBe("Not recorded");
});

test("the no-access screen offers both ways to start and explains invites", async () => {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(NO_ACCESS)));
  renderWithProviders(<AppRoutes />, { route: "/" });
  expect(await screen.findByRole("heading", { name: "Welcome to Property Platform" })).toBeInTheDocument();
  expect(
    screen.getByText("If a letting agent or landlord invited you, use the email address they invited. You can also start your own workspace."),
  ).toBeInTheDocument();
  expect(screen.getByText("Signed in as emma.carter@example.test")).toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "You have been invited" })).toBeNull();
  expect(screen.getByRole("button", { name: "Manage my own properties" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Log out" })).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Set up a letting agency" }));
  const heading = await screen.findByRole("heading", { level: 1, name: "Set up your letting agency" });
  expect(heading).toHaveFocus();
  expect(screen.getByText("This takes about two minutes. You will be the admin and can invite your team straight away.")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Back" })).toHaveAttribute("href", "/");
});

test("the form has the fields of the spec, with the scheme fields shown only when they apply", async () => {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(NO_ACCESS)));
  renderWithProviders(<AppRoutes />, { route: "/start-agency" });
  expect(await screen.findByLabelText("Agency name")).toHaveAccessibleDescription("The name your team, landlords and tenants will see.");
  expect(screen.getByLabelText("Name shown on listings")).toHaveAccessibleDescription(
    "The name the public sees on your adverts. We look at it before your first listing goes live.",
  );
  expect(screen.getByLabelText("Office address (optional)")).toBeInTheDocument();
  const stated = within(screen.getByRole("region", { name: "Details shown on your listings" }));
  expect(
    stated.getByText("You can add these now or later. They are shown on your adverts as stated by you. Agencies that leave them empty usually wait longer for review."),
  ).toBeInTheDocument();
  expect(within(stated.getByLabelText("Redress scheme")).getAllByRole("option").map((o) => o.textContent)).toEqual([
    "Not recorded", "The Property Ombudsman", "Property Redress", "Another scheme",
  ]);
  expect(within(stated.getByLabelText("Client money protection")).getAllByRole("option").map((o) => o.textContent)).toEqual([
    "Not recorded", "We are a member of a scheme", "We do not hold client money",
  ]);
  expect(stated.getByLabelText("Link to your fees")).toHaveAccessibleDescription("The page on your website that lists your fees.");
  expect(stated.queryByLabelText("Membership number")).toBeNull();
  expect(stated.queryByLabelText("Scheme")).toBeNull();
  await userEvent.selectOptions(stated.getByLabelText("Redress scheme"), "tpo");
  expect(stated.getByLabelText("Membership number")).toBeInTheDocument();
  await userEvent.selectOptions(stated.getByLabelText("Client money protection"), "member");
  expect(within(stated.getByLabelText("Scheme")).getAllByRole("option").map((o) => o.textContent)).toEqual([
    "Choose a scheme", "Client Money Protect", "Money Shield", "Propertymark", "RICS", "Safeagent", "UKALA", "Another scheme",
  ]);
  expect(stated.getByLabelText("Client money scheme membership number")).toBeInTheDocument();
  const terms = screen.getByRole("link", { name: "terms of use" });
  expect(terms).toHaveAttribute("href", "/terms");
  expect(terms).toHaveAttribute("target", "_blank");
});

test("creating an agency sends the form, opens the agency and says it is ready", async () => {
  const calls = signUpApi(() => HttpResponse.json(agencyCreatedFixture(), { status: 201 }));
  renderWithProviders(<AppRoutes />, { route: "/start-agency" });
  await fillRequired();
  await userEvent.selectOptions(screen.getByLabelText("Client money protection"), "member");
  await userEvent.click(screen.getByRole("button", { name: "Create agency" }));
  // Nothing is sent until the terms are agreed and the scheme is chosen; focus goes to the first problem.
  expect(screen.getByRole("checkbox", { name: /I agree to the terms of use/ })).toHaveAccessibleDescription("You must agree to the terms to continue");
  expect(screen.getByLabelText("Scheme")).toHaveAccessibleDescription("Choose a scheme");
  expect(screen.getByLabelText("Scheme")).toHaveFocus();
  expect(calls.created).toEqual([]);
  await userEvent.selectOptions(screen.getByLabelText("Scheme"), "propertymark");
  expect(screen.getByLabelText("Scheme")).not.toHaveAccessibleDescription("Choose a scheme");
  await userEvent.click(screen.getByRole("checkbox", { name: /I agree to the terms of use/ }));
  await userEvent.click(screen.getByRole("button", { name: "Create agency" }));
  expect(await screen.findByText("Your agency is ready")).toHaveAttribute("role", "status");
  expect(calls.created).toEqual([
    {
      name: "Prime Property Management",
      public_label: "Prime Lettings",
      contact_email: "office@example.com",
      contact_phone: "020 7946 0000",
      office_postcode: "E14 5AB",
      office_address: null,
      redress_scheme: null,
      redress_number: null,
      cmp_state: "member",
      cmp_scheme: "propertymark",
      cmp_number: null,
      fees_url: null,
      accept_terms: true,
    },
  ]);
  expect(calls.switched).toEqual({ membership_id: agencyCreatedFixture().membership_id });
  expect(await screen.findByRole("heading", { level: 1, name: /Emma/ })).toBeInTheDocument();
});

test("a fast double press creates one agency", async () => {
  const calls = signUpApi(async () => {
    await delay(150);
    return HttpResponse.json(agencyCreatedFixture(), { status: 201 });
  });
  renderWithProviders(<AppRoutes />, { route: "/start-agency" });
  await fillRequired();
  await userEvent.click(screen.getByRole("checkbox", { name: /I agree to the terms of use/ }));
  const form = screen.getByLabelText("Agency name").closest("form")!;
  fireEvent.submit(form);
  fireEvent.submit(form);
  expect(await screen.findByRole("heading", { level: 1, name: /Emma/ })).toBeInTheDocument();
  expect(calls.created).toHaveLength(1);
});

test("an agency that was created but could not be opened is opened on the next press, never created twice", async () => {
  let switches = 0;
  const created: unknown[] = [];
  const after = meFixture("agency_admin", { memberships: [membershipFixture({ advertising_status: "waiting" })] });
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(switches >= 2 ? after : NO_ACCESS)),
    http.post("*/api/v1/agencies", async ({ request }) => {
      created.push(await request.json());
      return HttpResponse.json(agencyCreatedFixture(), { status: 201 });
    }),
    http.post("*/api/v1/auth/switch-membership", () => {
      switches += 1;
      // The first try fails: a dropped connection, or the session store is busy.
      if (switches === 1) return HttpResponse.json({ type: "unavailable", title: "Service unavailable", status: 503, detail: "Please try again." }, { status: 503 });
      return new HttpResponse(null, { status: 204 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/start-agency" });
  await fillRequired();
  await userEvent.click(screen.getByRole("checkbox", { name: /I agree to the terms of use/ }));
  await userEvent.click(screen.getByRole("button", { name: "Create agency" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Your agency was created but could not be opened. Try again.");
  // The agency exists: the form can no longer be changed or sent, only the opening is tried again.
  expect(screen.queryByRole("button", { name: "Create agency" })).toBeNull();
  expect(screen.getByLabelText("Agency name")).toBeDisabled();
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByText("Your agency is ready")).toHaveAttribute("role", "status");
  expect(await screen.findByRole("heading", { level: 1, name: /Emma/ })).toBeInTheDocument();
  expect(created).toHaveLength(1);
  expect(switches).toBe(2);
});

test("the API's refusal of a field is shown under that field, in its own words", async () => {
  signUpApi(() =>
    HttpResponse.json(
      {
        type: "validation-error",
        title: "Invalid request",
        status: 422,
        errors: [{ loc: ["body", "public_label"], msg: "Value error, A name cannot include the platform's name" }],
      },
      { status: 422 },
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/start-agency" });
  await fillRequired();
  await userEvent.click(screen.getByRole("checkbox", { name: /I agree to the terms of use/ }));
  await userEvent.click(screen.getByRole("button", { name: "Create agency" }));
  const label = screen.getByLabelText("Name shown on listings");
  await vi.waitFor(() => expect(label).toHaveAccessibleDescription(/A name cannot include the platform's name$/));
  expect(label).toHaveFocus();
  expect(screen.getByRole("alert")).toHaveTextContent("Check the highlighted fields and try again.");
  expect(screen.queryByText(/Value error/)).toBeNull();
  // The message goes when the person starts to put the field right.
  await userEvent.type(label, " Ltd");
  expect(label).not.toHaveAccessibleDescription(/A name cannot include/);
});

test("the limit of three agencies is the API's sentence, with the support address when there is one", async () => {
  const limit = "You have already set up 3 agencies with this account. Contact support if you need another.";
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json({ ...NO_ACCESS, support_email: "help@example.com" })),
    http.post("*/api/v1/agencies", () => HttpResponse.json({ type: "agency-limit", title: "Conflict", status: 409, detail: limit }, { status: 409 })),
  );
  renderWithProviders(<AppRoutes />, { route: "/start-agency" });
  await fillRequired();
  await userEvent.click(screen.getByRole("checkbox", { name: /I agree to the terms of use/ }));
  await userEvent.click(screen.getByRole("button", { name: "Create agency" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(limit);
  expect(screen.getByRole("link", { name: "help@example.com" })).toHaveAttribute("href", "mailto:help@example.com");
  expect(screen.getByRole("button", { name: "Create agency" })).toBeEnabled();
});

const INVITE = pendingInvite();
const OTHER_INVITE = pendingInvite({ membership_id: "00000000-0000-0000-0000-0000000000c2", agency_name: "Harbour Homes", role: "landlord" });
const CAUTION = "Only accept an invite from an agent or landlord you know.";
/** `/auth/me` once the invite has been accepted: the workspace it was for is there, and open. */
const JOINED = meFixture("agency_staff", {
  memberships: [membershipFixture({ id: INVITE.membership_id, role: "agency_staff" })],
  active_membership_id: INVITE.membership_id,
});
const inviteRow = (card: HTMLElement, text: RegExp) => within(card).getByText(text).closest("li")!;

test("a pending invite is offered on the no-access screen and accepting it opens the workspace", async () => {
  const accepted: unknown[] = [];
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(accepted.length ? JOINED : { ...NO_ACCESS, pending_invites: [INVITE] })),
    http.post("*/api/v1/auth/me/invites/accept", async ({ request }) => {
      accepted.push(await request.json());
      await delay(50);
      return new HttpResponse(null, { status: 204 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/" });
  const card = await screen.findByRole("region", { name: "Invites" });
  expect(within(card).getByRole("heading", { name: "You have been invited" })).toBeInTheDocument();
  expect(within(card).getByText(CAUTION)).toBeInTheDocument();
  expect(within(card).getByText("Prime Property Management - Agency staff, invited 20 Dec 2026")).toBeInTheDocument();
  const button = within(card).getByRole("button", { name: "Accept" });
  // The button is read with the invite it accepts.
  expect(button).toHaveAccessibleDescription("Prime Property Management - Agency staff, invited 20 Dec 2026");
  fireEvent.click(button);
  fireEvent.click(button);
  expect(await screen.findByRole("heading", { level: 1, name: /Emma/ })).toBeInTheDocument();
  expect(screen.getByText("Invite accepted")).toHaveAttribute("role", "status");
  // One request, for the one invite that was pressed (D64).
  expect(accepted).toEqual([{ membership_id: INVITE.membership_id }]);
});

test("each invite has its own Accept, and only the one pressed is accepted", async () => {
  const accepted: unknown[] = [];
  server.use(
    http.get("*/api/v1/auth/me", () =>
      HttpResponse.json(
        accepted.length
          ? { ...JOINED, memberships: [membershipFixture({ id: OTHER_INVITE.membership_id, agency_name: "Harbour Homes", role: "landlord" })], active_membership_id: OTHER_INVITE.membership_id, pending_invites: [INVITE] }
          : { ...NO_ACCESS, pending_invites: [INVITE, OTHER_INVITE] },
      ),
    ),
    http.post("*/api/v1/auth/me/invites/accept", async ({ request }) => {
      accepted.push(await request.json());
      return new HttpResponse(null, { status: 204 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/" });
  const card = await screen.findByRole("region", { name: "Invites" });
  expect(within(card).getAllByRole("button", { name: "Accept" })).toHaveLength(2);
  await userEvent.click(within(inviteRow(card, /Harbour Homes - Landlord/)).getByRole("button", { name: "Accept" }));
  expect(await screen.findByText("Invite accepted")).toBeInTheDocument();
  expect(accepted).toEqual([{ membership_id: OTHER_INVITE.membership_id }]);
  // Home, in the workspace that was accepted, still offers the invite that was not.
  expect(await screen.findByRole("heading", { level: 1, name: /Emma/ })).toBeInTheDocument();
  const left = within(screen.getByRole("region", { name: "Invites" }));
  expect(left.getByText(/Prime Property Management - Agency staff/)).toBeInTheDocument();
  expect(left.queryByText(/Harbour Homes/)).toBeNull();
});

test("an invite into a suspended workspace is listed with the reason it waits and no Accept button", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () =>
      HttpResponse.json({ ...NO_ACCESS, pending_invites: [pendingInvite({ agency_name: "Harbour Homes", role: "landlord", agency_status: "suspended" })] }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/" });
  const card = await screen.findByRole("region", { name: "Invites" });
  expect(within(card).getByText(/Harbour Homes - Landlord, invited 20 Dec 2026/)).toBeInTheDocument();
  expect(within(card).getByText("This workspace is suspended. The invite can be accepted once it is reinstated.")).toBeInTheDocument();
  expect(within(card).queryByRole("button", { name: "Accept" })).toBeNull();
});

test("a refused Accept shows the API's sentence beside the invite it is about", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json({ ...NO_ACCESS, pending_invites: [OTHER_INVITE, INVITE] })),
    http.post("*/api/v1/auth/me/invites/accept", () =>
      HttpResponse.json({ type: "workspace-suspended", title: "Conflict", status: 409, detail: SUSPENDED_INVITE }, { status: 409 }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/" });
  const card = await screen.findByRole("region", { name: "Invites" });
  const row = inviteRow(card, /Prime Property Management - Agency staff/);
  await userEvent.click(within(row).getByRole("button", { name: "Accept" }));
  // In the card, in the row of that invite, and it stays: not a toast that goes after a moment.
  expect(await within(row).findByRole("alert")).toHaveTextContent(SUSPENDED_INVITE);
  expect(within(inviteRow(card, /Harbour Homes/)).queryByRole("alert")).toBeNull();
  expect(within(row).getByRole("button", { name: "Accept" })).toBeEnabled();
});

test("an invite that is no longer waiting says so in place, and leaves the list", async () => {
  let asked = false;
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json({ ...NO_ACCESS, pending_invites: asked ? [] : [INVITE] })),
    http.post("*/api/v1/auth/me/invites/accept", () => {
      asked = true;
      return HttpResponse.json({ type: "not-found", title: "Not found", status: 404, detail: "invite not found" }, { status: 404 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/" });
  await userEvent.click(await screen.findByRole("button", { name: "Accept" }));
  const card = screen.getByRole("region", { name: "Invites" });
  expect(await within(card).findByRole("alert")).toHaveTextContent(
    "The invite from Prime Property Management can no longer be used. Ask the person who invited you to send it again.",
  );
  expect(within(card).queryByRole("button", { name: "Accept" })).toBeNull();
  expect(screen.queryByText("Invite accepted")).toBeNull();
  // The pressed button has gone with the invite: focus is on what is said about it.
  await vi.waitFor(() => expect(within(screen.getByRole("region", { name: "Invites" })).getByRole("alert")).toHaveFocus());
});

test("an invite that was accepted a moment ago in another tab counts as accepted", async () => {
  let asked = false;
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(asked ? JOINED : { ...NO_ACCESS, pending_invites: [INVITE] })),
    http.post("*/api/v1/auth/me/invites/accept", () => {
      asked = true;
      return HttpResponse.json({ type: "not-found", title: "Not found", status: 404, detail: "invite not found" }, { status: 404 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/" });
  await userEvent.click(await screen.findByRole("button", { name: "Accept" }));
  expect(await screen.findByRole("heading", { level: 1, name: /Emma/ })).toBeInTheDocument();
  expect(screen.queryByRole("alert")).toBeNull();
});

test("Home offers a waiting invite to a person who already has a workspace", async () => {
  const accepted: unknown[] = [];
  const added = { id: INVITE.membership_id, agency_name: "Harbour Homes", agency_kind: "agency", role: "landlord" };
  const invite = pendingInvite({ agency_name: "Harbour Homes", role: "landlord" });
  const before = meFixture("tenant", { pending_invites: [invite] });
  const after = meFixture("tenant", {
    memberships: [membershipFixture({ role: "tenant" }), membershipFixture({ id: INVITE.membership_id, agency_name: "Harbour Homes", role: "landlord" })],
    new_memberships: [added] as Me["new_memberships"],
  });
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(accepted.length ? after : before)),
    http.post("*/api/v1/auth/me/invites/accept", async ({ request }) => {
      accepted.push(await request.json());
      return new HttpResponse(null, { status: 204 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/home" });
  await screen.findByRole("heading", { level: 1, name: /Emma/ });
  const card = screen.getByRole("region", { name: "Invites" });
  expect(within(card).getByText(CAUTION)).toBeInTheDocument();
  expect(within(card).getByText("Harbour Homes - Landlord, invited 20 Dec 2026")).toBeInTheDocument();
  await userEvent.click(within(card).getByRole("button", { name: "Accept" }));
  expect(await screen.findByText("Invite accepted")).toHaveAttribute("role", "status");
  expect(accepted).toEqual([{ membership_id: INVITE.membership_id }]);
  // The card goes, the notice about the new access names what was added, and the person stays where they were.
  expect(await screen.findByRole("region", { name: "New access" })).toHaveTextContent("You've been added as Landlord at Harbour Homes");
  expect(screen.queryByRole("region", { name: "Invites" })).toBeNull();
});

test("the join link shows who invited the person and accepts nothing by itself", async () => {
  const accepted: unknown[] = [];
  const both = { ...JOINED, memberships: [...JOINED.memberships, membershipFixture({ id: OTHER_INVITE.membership_id, agency_name: "Harbour Homes", role: "landlord" })] };
  server.use(
    http.get("*/api/v1/auth/me", () =>
      HttpResponse.json(accepted.length > 1 ? both : accepted.length ? { ...JOINED, pending_invites: [OTHER_INVITE] } : { ...NO_ACCESS, pending_invites: [INVITE, OTHER_INVITE] }),
    ),
    http.post("*/api/v1/auth/me/invites/accept", async ({ request }) => {
      accepted.push(await request.json());
      return new HttpResponse(null, { status: 204 });
    }),
  );
  // Strict, as the dev server runs: the page is mounted twice and still sends nothing by itself.
  renderWithProviders(<AppRoutes />, { route: "/join", strict: true });
  const heading = await screen.findByRole("heading", { level: 1, name: "Your invites" });
  expect(heading).toHaveFocus();
  const card = screen.getByRole("region", { name: "Invites" });
  expect(within(card).getByText(CAUTION)).toBeInTheDocument();
  expect(within(card).getByText("Prime Property Management - Agency staff, invited 20 Dec 2026")).toBeInTheDocument();
  expect(within(card).getByText("Harbour Homes - Landlord, invited 20 Dec 2026")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Go to Home" })).toHaveAttribute("href", "/");
  await new Promise((resolve) => setTimeout(resolve, 50));
  expect(accepted).toEqual([]);
  // One is accepted: the page stays while another waits, so the person can read it too.
  await userEvent.click(within(inviteRow(card, /Prime Property Management/)).getByRole("button", { name: "Accept" }));
  expect(await screen.findByText("Invite accepted")).toBeInTheDocument();
  expect(accepted).toEqual([{ membership_id: INVITE.membership_id }]);
  expect(screen.getByRole("heading", { level: 1, name: "Your invites" })).toBeInTheDocument();
  expect(screen.queryByText(/Prime Property Management - Agency staff/)).toBeNull();
  // The last one is accepted: nothing waits, so the person goes Home.
  await userEvent.click(screen.getByRole("button", { name: "Accept" }));
  expect(await screen.findByRole("heading", { level: 1, name: /Emma/ })).toBeInTheDocument();
  expect(accepted).toHaveLength(2);
});

test("the join link goes Home when the invite has been accepted already", async () => {
  // What `/auth/me` answers after a first ever sign-in accepted the one invite (D51), or after
  // Accept on another screen: a workspace is open and nothing waits.
  let asked = 0;
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("agency_staff"))),
    http.post("*/api/v1/auth/me/invites/accept", () => {
      asked += 1;
      return new HttpResponse(null, { status: 204 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/join" });
  expect(await screen.findByRole("heading", { level: 1, name: /Emma/ })).toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "Nothing to accept" })).toBeNull();
  expect(screen.queryByText(/Ask the person who invited you to send it again/)).toBeNull();
  expect(asked).toBe(0);
});

test("the join link says so when there is nothing to accept and no workspace is open", async () => {
  let asked = 0;
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(NO_ACCESS)),
    http.post("*/api/v1/auth/me/invites/accept", () => {
      asked += 1;
      return new HttpResponse(null, { status: 204 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/join" });
  const heading = await screen.findByRole("heading", { level: 1, name: "Nothing to accept" });
  expect(heading).toHaveFocus();
  expect(
    screen.getByText("This invite has already been used, has expired or was cancelled. Ask the person who invited you to send it again."),
  ).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Go to Home" })).toHaveAttribute("href", "/");
  expect(asked).toBe(0);
});

test("the join link shows why an invite cannot be accepted yet, and it can be tried again", async () => {
  let reinstated = false;
  let accepted = false;
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(accepted ? JOINED : { ...NO_ACCESS, pending_invites: [INVITE] })),
    http.post("*/api/v1/auth/me/invites/accept", () => {
      if (!reinstated) return HttpResponse.json({ type: "workspace-suspended", title: "Conflict", status: 409, detail: SUSPENDED_INVITE }, { status: 409 });
      accepted = true;
      return new HttpResponse(null, { status: 204 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/join" });
  await userEvent.click(await screen.findByRole("button", { name: "Accept" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(SUSPENDED_INVITE);
  expect(screen.getByRole("heading", { level: 1, name: "Your invites" })).toBeInTheDocument();
  reinstated = true;
  await userEvent.click(screen.getByRole("button", { name: "Accept" }));
  expect(await screen.findByRole("heading", { level: 1, name: /Emma/ })).toBeInTheDocument();
});

test("on the join link, a last invite that can no longer be used is said before anything else", async () => {
  let asked = false;
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("tenant", { pending_invites: asked ? [] : [INVITE] }))),
    http.post("*/api/v1/auth/me/invites/accept", () => {
      asked = true;
      return HttpResponse.json({ type: "not-found", title: "Not found", status: 404, detail: "invite not found" }, { status: 404 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/join" });
  await userEvent.click(await screen.findByRole("button", { name: "Accept" }));
  // The person has a workspace, but is not sent Home past the reason.
  expect(await screen.findByRole("alert")).toHaveTextContent("The invite from Prime Property Management can no longer be used.");
  expect(screen.getByRole("heading", { level: 1, name: "Nothing to accept" })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Go to Home" })).toBeInTheDocument();
});

test("signed out, the join and start-agency links go to sign-in and come back", async () => {
  const go = vi.spyOn(loginRedirect, "go").mockImplementation(() => undefined);
  const join = renderWithProviders(<AppRoutes />, { route: "/join" });
  await vi.waitFor(() => expect(go).toHaveBeenCalledWith("/join"));
  join.unmount();
  renderWithProviders(<AppRoutes />, { route: "/start-agency" });
  await vi.waitFor(() => expect(go).toHaveBeenCalledWith("/start-agency"));
  expect(screen.queryByLabelText("Agency name")).toBeNull();
});

test("someone who already works in a workspace can start an agency too", async () => {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("landlord"))));
  renderWithProviders(<AppRoutes />, { route: "/start-agency" });
  expect(await screen.findByRole("heading", { level: 1, name: "Set up your letting agency" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Create agency" })).toBeInTheDocument();
});

test("a person who already has agencies is told so and can open one, or still set up another", async () => {
  let switched: unknown = null;
  const mine = [
    membershipFixture({ id: "m-prime" }),
    membershipFixture({ id: "m-river", agency_id: "a2", agency_name: "Riverside Lettings" }),
    membershipFixture({ id: "m-staff", agency_id: "a3", agency_name: "Harbour Homes", role: "agency_staff" }),
  ];
  const none = { ...NO_ACCESS, memberships: mine };
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(switched ? meFixture("agency_admin", { memberships: mine, active_membership_id: "m-river" }) : none)),
    http.post("*/api/v1/auth/switch-membership", async ({ request }) => {
      switched = await request.json();
      return new HttpResponse(null, { status: 204 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/start-agency" });
  const notice = await screen.findByRole("region", { name: "Your agencies" });
  expect(within(notice).getAllByRole("listitem").map((li) => li.querySelector("span")?.textContent)).toEqual([
    "You already have an agency called Prime Property Management",
    "You already have an agency called Riverside Lettings",
  ]);
  const form = screen.getByLabelText("Agency name");
  expect(notice.compareDocumentPosition(form) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(screen.getByRole("button", { name: "Create agency" })).toBeEnabled();
  await userEvent.click(within(notice).getByRole("button", { name: "Open Riverside Lettings" }));
  expect(await screen.findByRole("heading", { level: 1, name: /Emma/ })).toBeInTheDocument();
  expect(switched).toEqual({ membership_id: "m-river" });
});

test("someone with no agency is told nothing about one", async () => {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("agency_staff"))));
  renderWithProviders(<AppRoutes />, { route: "/start-agency" });
  expect(await screen.findByRole("button", { name: "Create agency" })).toBeInTheDocument();
  expect(screen.queryByRole("region", { name: "Your agencies" })).toBeNull();
});

test("the terms link goes to the public site, wherever the API says it is", async () => {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json({ ...NO_ACCESS, public_site_url: "http://localhost:3000" })));
  renderWithProviders(<AppRoutes />, { route: "/start-agency" });
  expect(await screen.findByRole("link", { name: "terms of use" })).toHaveAttribute("href", "http://localhost:3000/terms");
});
