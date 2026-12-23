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

test("a pending invite is offered on the no-access screen and accepting it opens the workspace", async () => {
  let accepted = 0;
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(accepted ? meFixture("agency_staff") : { ...NO_ACCESS, pending_invites: [pendingInvite()] })),
    http.post("*/api/v1/auth/me/invites/accept", async () => {
      accepted += 1;
      await delay(50);
      return new HttpResponse(null, { status: 204 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/" });
  const card = await screen.findByRole("region", { name: "Invites" });
  expect(within(card).getByRole("heading", { name: "You have been invited" })).toBeInTheDocument();
  expect(within(card).getByText("Prime Property Management - Agency staff, invited 20 Dec 2026")).toBeInTheDocument();
  const button = within(card).getByRole("button", { name: "Accept" });
  fireEvent.click(button);
  fireEvent.click(button);
  expect(await screen.findByRole("heading", { level: 1, name: /Emma/ })).toBeInTheDocument();
  expect(screen.getByText("Invite accepted")).toHaveAttribute("role", "status");
  expect(accepted).toBe(1);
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

test("a refused Accept shows the API's sentence", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json({ ...NO_ACCESS, pending_invites: [pendingInvite()] })),
    http.post("*/api/v1/auth/me/invites/accept", () =>
      HttpResponse.json({ type: "workspace-suspended", title: "Conflict", status: 409, detail: SUSPENDED_INVITE }, { status: 409 }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/" });
  await userEvent.click(await screen.findByRole("button", { name: "Accept" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(SUSPENDED_INVITE);
  expect(screen.getByRole("button", { name: "Accept" })).toBeEnabled();
});

test("the join link accepts a pending invite and goes Home", async () => {
  let accepted = 0;
  const joined = meFixture("agency_staff", { new_memberships: [{ id: membershipFixture().id, agency_name: "Prime Property Management", agency_kind: "agency", role: "agency_staff" }] });
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(accepted ? joined : { ...NO_ACCESS, pending_invites: [pendingInvite()] })),
    http.post("*/api/v1/auth/me/invites/accept", () => {
      accepted += 1;
      return new HttpResponse(null, { status: 204 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/join", strict: true });
  expect(await screen.findByRole("heading", { level: 1, name: /Emma/ })).toBeInTheDocument();
  expect(screen.getByRole("region", { name: "New access" })).toHaveTextContent("You've been added as Agency staff at Prime Property Management");
  expect(screen.queryByRole("heading", { name: "Nothing to accept" })).toBeNull();
  expect(accepted).toBe(1);
});

test("the join link says so when there is nothing to accept", async () => {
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

test("the join link shows why an invite cannot be accepted yet, and can be tried again", async () => {
  let reinstated = false;
  server.use(
    http.get("*/api/v1/auth/me", () =>
      HttpResponse.json(reinstated ? meFixture("landlord") : { ...NO_ACCESS, pending_invites: [pendingInvite({ role: "landlord", agency_status: "suspended" })] }),
    ),
    http.post("*/api/v1/auth/me/invites/accept", () =>
      reinstated
        ? new HttpResponse(null, { status: 204 })
        : HttpResponse.json({ type: "workspace-suspended", title: "Conflict", status: 409, detail: SUSPENDED_INVITE }, { status: 409 }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/join" });
  expect(await screen.findByRole("heading", { level: 1, name: "This invite could not be accepted" })).toBeInTheDocument();
  expect(screen.getByRole("alert")).toHaveTextContent(SUSPENDED_INVITE);
  expect(screen.getByRole("link", { name: "Go to Home" })).toHaveAttribute("href", "/");
  reinstated = true;
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByRole("heading", { level: 1, name: /Emma/ })).toBeInTheDocument();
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
