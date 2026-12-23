import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { delay, http, HttpResponse } from "msw";
import type { Me } from "@/api/client";
import { AppRoutes } from "@/routes";
import { ALDER, listingFixture, meFixture, workspaceDetails, workspaceFixture, type Schemas } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";
import { valuesFromWorkspace, workspaceChanges } from "./agencyForm";

type Workspace = Schemas["WorkspaceOut"];
type Role = "agency_admin" | "owner_landlord" | "agency_staff";

const STATED = "These details are shown on your public listings as stated by you. Property Platform does not check them.";

/** The settings API of one workspace: a PATCH changes what was sent, and a new name on listings
 * sends the workspace back to waiting, as the database does. */
function settingsApi(workspace: Workspace = workspaceFixture(), role: Role = "agency_admin") {
  const sent: Record<string, unknown>[] = [];
  let current = workspace;
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))),
    http.get("*/api/v1/workspaces/current", () => HttpResponse.json(current)),
    http.patch("*/api/v1/workspaces/current", async ({ request }) => {
      const body = (await request.json()) as Record<string, unknown>;
      sent.push(body);
      const { name, public_label, ...details } = body;
      const renamed = typeof public_label === "string" && public_label !== current.public_label;
      current = {
        ...current,
        ...(typeof name === "string" ? { name } : {}),
        ...(renamed ? { public_label, advertising_status: "waiting" } : {}),
        details: current.details ? { ...current.details, ...details } : null,
      } as Workspace;
      return HttpResponse.json(current);
    }),
  );
  return sent;
}

const refusedAnswer = (detail: string, type = "conflict") => HttpResponse.json({ type, title: "Conflict", status: 409, detail }, { status: 409 });

test("only what changed is sent, in the form the API takes", () => {
  const saved = workspaceFixture();
  const values = valuesFromWorkspace(saved);
  expect(workspaceChanges(values, saved)).toEqual({});
  expect(workspaceChanges({ ...values, contact_phone: " 020 7946 0999 " }, saved)).toEqual({ contact_phone: "020 7946 0999" });
  // An emptied text field goes as "", never null; a scheme that is no longer chosen goes as null with its number emptied.
  expect(workspaceChanges({ ...values, office_address: "", fees_url: " ", redress_scheme: "" }, saved)).toEqual({
    office_address: "",
    fees_url: "",
    redress_scheme: null,
    redress_number: "",
  });
  // The scheme always travels with its state.
  expect(workspaceChanges({ ...values, cmp_scheme: "rics" }, saved)).toEqual({ cmp_state: "member", cmp_scheme: "rics" });
  expect(workspaceChanges({ ...values, cmp_state: "no_client_money" }, saved)).toEqual({ cmp_state: "no_client_money", cmp_scheme: null, cmp_number: "" });
  // A workspace with nothing recorded and nothing typed has nothing to send.
  const bare = workspaceFixture({ details: workspaceDetails({ office_address: "", redress_scheme: null, redress_number: "", cmp_state: "not_recorded", cmp_scheme: null, cmp_number: "", fees_url: "" }) });
  expect(workspaceChanges(valuesFromWorkspace(bare), bare)).toEqual({});
  // A self-managed workspace has the two names only.
  const own = workspaceFixture({ kind: "self_managed", name: "My properties", public_label: "Private landlord" });
  expect(workspaceChanges({ ...valuesFromWorkspace(own), name: "Carter homes", contact_phone: "0113 496 0000" }, own)).toEqual({ name: "Carter homes" });
});

test("a scheme this form does not know is left as it is saved, never emptied by a save of something else", () => {
  // The API gained a choice that this screen was not built with.
  const saved = workspaceFixture({ details: workspaceDetails({ redress_scheme: "a_new_scheme", cmp_state: "member", cmp_scheme: "a_new_cmp_scheme" }) });
  const values = valuesFromWorkspace(saved);
  expect(values.redress_scheme).toBe("");
  expect(values.cmp_scheme).toBe("");
  expect(workspaceChanges({ ...values, contact_phone: "020 7946 0999" }, saved)).toEqual({ contact_phone: "020 7946 0999" });
  // Choosing one that is known is a change like any other.
  expect(workspaceChanges({ ...values, redress_scheme: "tpo" }, saved)).toEqual({ redress_scheme: "tpo" });
});

test("an admin edits the agency's details and reads how they are shown", async () => {
  const sent = settingsApi();
  renderWithProviders(<AppRoutes />, { route: "/settings/agency" });
  expect(await screen.findByRole("heading", { name: "Agency settings", level: 1 })).toBeInTheDocument();
  expect(await screen.findByRole("region", { name: "Your agency" })).toBeInTheDocument();
  expect(within(screen.getByRole("region", { name: "Details shown on your listings" })).getByText(STATED)).toBeInTheDocument();
  const advertising = screen.getByRole("region", { name: "Advertising" });
  expect(within(advertising).getByText("Can advertise")).toBeInTheDocument();
  expect(within(advertising).queryByRole("button")).toBeNull();
  expect(screen.queryByRole("checkbox", { name: /terms of use/ })).toBeNull();
  expect(screen.getByLabelText("Agency name")).toHaveValue("Prime Property Management");
  expect(screen.getByLabelText("Scheme")).toHaveValue("propertymark");
  const phone = screen.getByLabelText("Contact phone");
  await userEvent.clear(phone);
  await userEvent.type(phone, "020 7946 0999");
  await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
  const toast = await screen.findByText("Saved");
  expect(toast).toHaveAttribute("role", "status");
  expect(sent).toEqual([{ contact_phone: "020 7946 0999" }]);
  expect(screen.queryByRole("dialog")).toBeNull();
  // Saving again with nothing changed sends nothing.
  await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
  expect(await screen.findByText("Nothing has changed")).toBeInTheDocument();
  expect(sent).toHaveLength(1);
});

test("the menu and Profile lead to the settings", async () => {
  settingsApi();
  renderWithProviders(<AppRoutes />, { route: "/home" });
  const menu = await screen.findByRole("navigation", { name: "Main" });
  await userEvent.click(within(menu).getByRole("link", { name: "Agency settings" }));
  expect(await screen.findByRole("heading", { name: "Agency settings", level: 1 })).toBeInTheDocument();
});

test("changing the name on listings of an agency that can advertise asks first", async () => {
  const sent = settingsApi();
  renderWithProviders(<AppRoutes />, { route: "/settings/agency" });
  const label = await screen.findByLabelText("Name shown on listings");
  await userEvent.clear(label);
  await userEvent.type(label, "Prime Homes");
  const saveButton = screen.getByRole("button", { name: "Save changes" });
  await userEvent.click(saveButton);
  const dialog = await screen.findByRole("dialog", { name: "Change the name on your listings?" });
  expect(within(dialog).getByText("Your listings will come off the public site until we have looked at the new name.")).toBeInTheDocument();
  expect(within(dialog).queryByText(/Private landlord/)).toBeNull();
  await userEvent.click(within(dialog).getByRole("button", { name: "Keep the current name" }));
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(saveButton).toHaveFocus();
  expect(sent).toEqual([]);
  await userEvent.click(saveButton);
  await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Change name" }));
  expect(await screen.findByText("Saved")).toBeInTheDocument();
  expect(sent).toEqual([{ public_label: "Prime Homes" }]);
  expect(screen.queryByRole("dialog")).toBeNull();
  const advertising = screen.getByRole("region", { name: "Advertising" });
  expect(await within(advertising).findByText("Waiting for review")).toBeInTheDocument();
  expect(within(advertising).getByText("Listings can be published once we have looked at your agency. We will email you.")).toBeInTheDocument();
});

test("a fast double press on Change name saves once", async () => {
  const sent = settingsApi();
  let calls = 0;
  server.use(
    http.patch("*/api/v1/workspaces/current", async () => {
      calls += 1;
      await delay(80);
      return HttpResponse.json(workspaceFixture({ public_label: "Prime Homes", advertising_status: "waiting" }));
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/settings/agency" });
  const label = await screen.findByLabelText("Name shown on listings");
  await userEvent.clear(label);
  await userEvent.type(label, "Prime Homes");
  await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
  const change = within(await screen.findByRole("dialog")).getByRole("button", { name: "Change name" });
  fireEvent.click(change);
  fireEvent.click(change);
  expect(await screen.findByText("Saved")).toBeInTheDocument();
  expect(calls).toBe(1);
  expect(sent).toEqual([]);
});

test("a name that is not being advertised under is changed without a question", async () => {
  const sent = settingsApi(workspaceFixture({ advertising_status: "waiting" }));
  renderWithProviders(<AppRoutes />, { route: "/settings/agency" });
  const label = await screen.findByLabelText("Name shown on listings");
  await userEvent.clear(label);
  await userEvent.type(label, "Prime Homes");
  await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
  expect(await screen.findByText("Saved")).toBeInTheDocument();
  expect(sent).toEqual([{ public_label: "Prime Homes" }]);
});

test("the form is checked before it is sent, and the API's own messages go under their fields", async () => {
  const sent = settingsApi();
  server.use(
    http.patch("*/api/v1/workspaces/current", async ({ request }) => {
      sent.push((await request.json()) as Record<string, unknown>);
      return HttpResponse.json(
        {
          type: "validation-error",
          title: "Validation error",
          status: 422,
          errors: [{ loc: ["body", "name"], msg: "Value error, A name cannot include the platform's name" }],
        },
        { status: 422 },
      );
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/settings/agency" });
  const email = await screen.findByLabelText("Contact email");
  await userEvent.clear(email);
  await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
  expect(email).toHaveFocus();
  expect(email).toHaveAccessibleDescription("Enter a contact email");
  expect(sent).toEqual([]);
  await userEvent.type(email, "office@example.com");
  const name = screen.getByLabelText("Agency name");
  await userEvent.clear(name);
  await userEvent.type(name, "Property Platform Help");
  await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
  await vi.waitFor(() => expect(name).toHaveFocus());
  expect(name).toHaveAccessibleDescription(expect.stringContaining("A name cannot include the platform's name"));
  expect(screen.getByRole("alert")).toHaveTextContent("Check the highlighted fields and try again.");
  expect(sent).toEqual([{ name: "Property Platform Help" }]);
  // The message goes as soon as the field is being put right.
  await userEvent.type(name, "!");
  expect(name).not.toHaveAttribute("aria-invalid");
});

test("a save that is refused shows the API's reason and keeps what was typed", async () => {
  settingsApi();
  server.use(
    http.patch("*/api/v1/workspaces/current", () =>
      refusedAnswer("This workspace is suspended. You can read your records but cannot change anything.", "workspace-suspended"),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/settings/agency" });
  const label = await screen.findByLabelText("Name shown on listings");
  await userEvent.clear(label);
  await userEvent.type(label, "Prime Homes");
  await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
  await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Change name" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("This workspace is suspended. You can read your records but cannot change anything.");
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(label).toHaveValue("Prime Homes");
  expect(within(screen.getByRole("region", { name: "Advertising" })).getByText("Can advertise")).toBeInTheDocument();
});

test("a refused agency reads the reason here and can ask for another review", async () => {
  settingsApi(workspaceFixture({ advertising_status: "refused", details: workspaceDetails({ advertising_note: "Add your redress scheme" }) }));
  let asked = 0;
  server.use(
    http.post("*/api/v1/workspaces/current/advertising-review", () => {
      asked += 1;
      return asked === 1 ? refusedAnswer("Your agency is not waiting on a decision you can ask about.") : HttpResponse.json(workspaceFixture({ advertising_status: "waiting" }));
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/settings/agency" });
  const advertising = await screen.findByRole("region", { name: "Advertising" });
  expect(within(advertising).getByText("Cannot advertise")).toBeInTheDocument();
  expect(within(advertising).getByText("Reason: Add your redress scheme")).toBeInTheDocument();
  // A refusal to ask is shown in the card, in the API's words.
  await userEvent.click(within(advertising).getByRole("button", { name: "Ask for another review" }));
  expect(await within(advertising).findByRole("alert")).toHaveTextContent("Your agency is not waiting on a decision you can ask about.");
  await userEvent.click(within(advertising).getByRole("button", { name: "Ask for another review" }));
  expect(await within(advertising).findByText("Waiting for review")).toBeInTheDocument();
  expect(await screen.findByText("Review requested")).toBeInTheDocument();
  expect(within(advertising).queryByRole("button")).toBeNull();
  expect(within(advertising).queryByText(/^Reason:/)).toBeNull();
});

test("an owner has the two names only, is asked before a new name, and is told the way back", async () => {
  const sent = settingsApi(workspaceFixture({ kind: "self_managed", name: "My properties", public_label: "Private landlord", details: workspaceDetails({ contact_email: "", contact_phone: "", office_address: "", office_postcode: "", redress_scheme: null, redress_number: "", cmp_state: "not_recorded", cmp_scheme: null, cmp_number: "", fees_url: "", terms_accepted_at: null }) }), "owner_landlord");
  renderWithProviders(<AppRoutes />, { route: "/settings/agency" });
  expect(await screen.findByRole("heading", { name: "Workspace settings", level: 1 })).toBeInTheDocument();
  expect(await screen.findByLabelText("Workspace name")).toHaveValue("My properties");
  expect(screen.queryByLabelText("Contact email")).toBeNull();
  expect(screen.queryByText(STATED)).toBeNull();
  expect(within(screen.getByRole("navigation", { name: "Main" })).getByRole("link", { name: "Workspace settings" })).toHaveAttribute("href", "/settings/agency");
  const label = screen.getByLabelText("Name shown on listings");
  await userEvent.clear(label);
  await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
  expect(label).toHaveAccessibleDescription(expect.stringContaining("Enter the name shown on listings"));
  await userEvent.type(label, "Carter Lets");
  await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
  const dialog = await screen.findByRole("dialog", { name: "Change the name on your listings?" });
  expect(within(dialog).getByText("Your listings will come off the public site until we have looked at the new name.")).toBeInTheDocument();
  expect(within(dialog).getByText("Changing it back to Private landlord puts your listings back at once.")).toBeInTheDocument();
  await userEvent.click(within(dialog).getByRole("button", { name: "Change name" }));
  expect(await screen.findByText("Saved")).toBeInTheDocument();
  expect(sent).toEqual([{ public_label: "Carter Lets" }]);
  expect(within(screen.getByRole("region", { name: "Advertising" })).getByText("The name shown on your listings is being looked at. Your listings are off the public site until then.")).toBeInTheDocument();
});

test("an owner who goes back to Private landlord is not asked", async () => {
  // The API puts the default name straight back on the site (spec D9); this one says so.
  const custom = workspaceFixture({ kind: "self_managed", name: "My properties", public_label: "Carter Lets" });
  const sent = settingsApi(custom, "owner_landlord");
  server.use(
    http.patch("*/api/v1/workspaces/current", async ({ request }) => {
      sent.push((await request.json()) as Record<string, unknown>);
      return HttpResponse.json({ ...custom, public_label: "Private landlord" });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/settings/agency" });
  const label = await screen.findByLabelText("Name shown on listings");
  await userEvent.clear(label);
  await userEvent.type(label, "private landlord");
  await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
  expect(await screen.findByText("Saved")).toBeInTheDocument();
  expect(sent).toEqual([{ public_label: "private landlord" }]);
  expect(label).toHaveValue("Private landlord");
});

test("staff and landlords cannot open the settings, and have no menu item for them", async () => {
  settingsApi(workspaceFixture({ details: null }), "agency_staff");
  renderWithProviders(<AppRoutes />, { route: "/settings/agency" });
  expect(await screen.findByRole("heading", { name: "You don't have access to this page" })).toBeInTheDocument();
  expect(within(screen.getByRole("navigation", { name: "Main" })).queryByRole("link", { name: "Agency settings" })).toBeNull();
});

test("settings that cannot be loaded offer a retry", async () => {
  let fail = true;
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("agency_admin"))),
    http.get("*/api/v1/workspaces/current", () => (fail ? HttpResponse.json({ type: "server-error", title: "Server error", status: 500 }, { status: 500 }) : HttpResponse.json(workspaceFixture()))),
  );
  renderWithProviders(<AppRoutes />, { route: "/settings/agency" });
  expect(await screen.findByText("Couldn't load this page")).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "Agency settings", level: 1 })).toBeInTheDocument();
  fail = false;
  await userEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(await screen.findByLabelText("Agency name")).toHaveValue("Prime Property Management");
});

/** Someone in a workspace whose advertising is in the given state. */
function inWorkspace(advertising_status: string, role: Role | "landlord" = "agency_admin"): Me {
  const me = meFixture(role);
  return { ...me, memberships: [{ ...me.memberships[0], advertising_status }] };
}

test("the Listings pages say why nothing is public yet, to the people who can act on it", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(inWorkspace("waiting"))),
    http.get("*/api/v1/properties/p-alder", () => HttpResponse.json(ALDER)),
    http.get("*/api/v1/listings", () => HttpResponse.json({ items: [listingFixture({ status: "draft" })], next_cursor: null })),
  );
  const list = renderWithProviders(<AppRoutes />, { route: "/listings" });
  expect(await screen.findByRole("heading", { name: "Listings", level: 1 })).toBeInTheDocument();
  expect(await screen.findByRole("region", { name: "Advertising" })).toHaveTextContent(
    "Waiting for review. Your agency can be used now. Listings can be published once we have looked at your agency. We will email you.",
  );
  list.unmount();

  const editor = renderWithProviders(<AppRoutes />, { route: "/properties/p-alder/listing" });
  expect(await screen.findByRole("heading", { name: "Listing", level: 1 })).toBeInTheDocument();
  const notice = await screen.findByRole("region", { name: "Advertising" });
  expect(notice).toHaveTextContent("Waiting for review.");
  // The notice comes before the listing's own status, under the page's heading.
  expect(notice.compareDocumentPosition(screen.getByRole("region", { name: "Status" })) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  editor.unmount();

  // A landlord who runs their own listings cannot change the agency, so is not shown its notice.
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(inWorkspace("waiting", "landlord"))));
  renderWithProviders(<AppRoutes />, { route: "/listings" });
  expect(await screen.findByRole("heading", { name: "Listings", level: 1 })).toBeInTheDocument();
  expect(await screen.findByText("Bright two-bed flat near the river")).toBeInTheDocument();
  expect(screen.queryByRole("region", { name: "Advertising" })).toBeNull();
});

test("a refused workspace reads the reason on the Listings page and goes to the settings from there", async () => {
  settingsApi(workspaceFixture({ advertising_status: "refused", details: workspaceDetails({ advertising_note: "Add your redress scheme" }) }));
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(inWorkspace("refused"))));
  renderWithProviders(<AppRoutes />, { route: "/listings" });
  const notice = await screen.findByRole("region", { name: "Advertising" });
  expect(await within(notice).findByText("Reason: Add your redress scheme")).toBeInTheDocument();
  await userEvent.click(within(notice).getByRole("link", { name: "Open agency settings" }));
  expect(await screen.findByRole("heading", { name: "Agency settings", level: 1 })).toBeInTheDocument();
  expect(within(screen.getByRole("region", { name: "Advertising" })).getByText("Cannot advertise")).toBeInTheDocument();
});
