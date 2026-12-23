import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { meFixture, personFixture, type Role, type Schemas } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

function setup(role: Role, person: Schemas["PersonOut"] = personFixture()) {
  const state = { person };
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))),
    http.get("*/api/v1/people/u-amelia", () => HttpResponse.json(state.person)),
  );
  return state;
}

test("landlords cannot open person records", async () => {
  setup("landlord");
  renderWithProviders(<AppRoutes />, { route: "/people/u-amelia" });
  expect(await screen.findByRole("heading", { name: "You don't have access to this page" })).toBeInTheDocument();
});

test("staff see the record but cannot erase", async () => {
  setup("agency_staff", personFixture({ tenancies: [{ id: "t-riverside", property_address: "24 Riverside Apartments, London E14 2AB", status: "ended" }] }));
  renderWithProviders(<AppRoutes />, { route: "/people/u-amelia" });
  expect(await screen.findByRole("heading", { level: 1, name: "Amelia Grant" })).toBeInTheDocument();
  const contact = screen.getByRole("region", { name: "Contact details" });
  expect(within(contact).getByText("amelia@example.test")).toBeInTheDocument();
  expect(within(contact).getByText("07700 900123")).toBeInTheDocument();
  const access = screen.getByRole("region", { name: "Access" });
  expect(within(access).getByText("Applicant")).toBeInTheDocument();
  expect(within(access).getByText("Active since 01 Nov 2026")).toBeInTheDocument();
  // Nobody manages an applicant's access from here.
  expect(within(access).queryByRole("button")).toBeNull();
  expect(screen.getByRole("link", { name: /24 Riverside Apartments/ })).toHaveAttribute("href", "/tenancies/t-riverside");
  expect(screen.getByRole("link", { name: /15 Alder Court/ })).toHaveAttribute("href", "/applications/a-amelia");
  expect(screen.queryByRole("region", { name: "Personal data" })).toBeNull();
});

test("admin erases personal data after typing the exact name", async () => {
  const state = setup("agency_admin");
  let body: unknown = null;
  server.use(
    http.post("*/api/v1/people/u-amelia/erase", async ({ request }) => {
      body = await request.json();
      state.person = personFixture({
        full_name: "Erased person",
        email: null,
        phone: null,
        erased: true,
        memberships: [],
        can_erase: false,
        erase_blockers: ["already_erased"],
      });
      return HttpResponse.json(state.person);
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/people/u-amelia" });
  const section = await screen.findByRole("region", { name: "Personal data" });
  const open = within(section).getByRole("button", { name: "Erase personal data" });
  await userEvent.click(open);
  const dialog = screen.getByRole("dialog", { name: "Erase Amelia Grant's personal data?" });
  const confirm = within(dialog).getByLabelText('Type "Amelia Grant" to confirm');
  expect(confirm).toHaveFocus();
  const erase = within(dialog).getByRole("button", { name: "Erase personal data" });
  expect(erase).toBeDisabled();
  await userEvent.type(confirm, "amelia grant");
  expect(erase).toBeDisabled();
  await userEvent.clear(confirm);
  await userEvent.type(confirm, " Amelia Grant ");
  expect(erase).toBeEnabled();
  await userEvent.click(erase);
  expect(await screen.findByRole("status")).toHaveTextContent("Personal data erased");
  expect(body).toEqual({ confirm_name: "Amelia Grant" });
  expect(await screen.findByRole("heading", { level: 1, name: "Erased person" })).toBeInTheDocument();
  expect(screen.getByText("Erased")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Erase personal data" })).toBeNull();
});

test("a repeated Enter sends the erase once, and the warning sits above the input", async () => {
  setup("agency_admin");
  let posts = 0;
  server.use(
    http.post("*/api/v1/people/u-amelia/erase", async () => {
      posts += 1;
      await new Promise((r) => setTimeout(r, 50));
      return HttpResponse.json(personFixture({ full_name: "Erased person", erased: true, can_erase: false, erase_blockers: ["already_erased"] }));
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/people/u-amelia" });
  await userEvent.click(await screen.findByRole("button", { name: "Erase personal data" }));
  const dialog = screen.getByRole("dialog");
  const confirm = within(dialog).getByLabelText('Type "Amelia Grant" to confirm');
  const warning = within(dialog).getByText("This can't be undone.");
  expect(warning.compareDocumentPosition(confirm) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  await userEvent.type(confirm, "Amelia Grant{Enter}{Enter}{Enter}");
  expect(await screen.findByRole("status")).toHaveTextContent("Personal data erased");
  expect(posts).toBe(1);
});

test("a person with no stored name is confirmed by email, ignoring case and spaces", async () => {
  setup("agency_admin", personFixture({ full_name: "", email: "Sam.Jones@example.test", erase_confirm_with: "email" }));
  let body: unknown = null;
  server.use(
    http.post("*/api/v1/people/u-amelia/erase", async ({ request }) => {
      body = await request.json();
      return HttpResponse.json(personFixture({ full_name: "Erased person", erased: true, can_erase: false, erase_blockers: ["already_erased"] }));
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/people/u-amelia" });
  await userEvent.click(await screen.findByRole("button", { name: "Erase personal data" }));
  const dialog = screen.getByRole("dialog");
  const confirm = within(dialog).getByLabelText('Type the email address "Sam.Jones@example.test" to confirm');
  const erase = within(dialog).getByRole("button", { name: "Erase personal data" });
  await userEvent.type(confirm, "sam.jones@example.tes");
  expect(erase).toBeDisabled();
  await userEvent.type(confirm, "t ");
  expect(erase).toBeEnabled();
  await userEvent.click(erase);
  expect(await screen.findByRole("status")).toHaveTextContent("Personal data erased");
  expect(body).toEqual({ confirm_name: "sam.jones@example.test" });
});

test("a named person is still confirmed by exact name, not email", async () => {
  setup("agency_admin");
  renderWithProviders(<AppRoutes />, { route: "/people/u-amelia" });
  await userEvent.click(await screen.findByRole("button", { name: "Erase personal data" }));
  const dialog = screen.getByRole("dialog");
  const erase = within(dialog).getByRole("button", { name: "Erase personal data" });
  await userEvent.type(within(dialog).getByLabelText('Type "Amelia Grant" to confirm'), "amelia@example.test");
  expect(erase).toBeDisabled();
});

test("server refusals stay in the dialog", async () => {
  setup("agency_admin");
  server.use(
    http.post("*/api/v1/people/u-amelia/erase", () =>
      HttpResponse.json({ type: "conflict", title: "Conflict", status: 409, detail: "the person has an open application" }, { status: 409 }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/people/u-amelia" });
  await userEvent.click(await screen.findByRole("button", { name: "Erase personal data" }));
  const dialog = screen.getByRole("dialog");
  await userEvent.type(within(dialog).getByLabelText('Type "Amelia Grant" to confirm'), "Amelia Grant");
  await userEvent.click(within(dialog).getByRole("button", { name: "Erase personal data" }));
  expect(await within(dialog).findByRole("alert")).toHaveTextContent("the person has an open application");
});

test("blockers are explained when erasure is not possible", async () => {
  setup("agency_admin", personFixture({ can_erase: false, erase_blockers: ["active_tenancy", "other_agency"] }));
  renderWithProviders(<AppRoutes />, { route: "/people/u-amelia" });
  const section = await screen.findByRole("region", { name: "Personal data" });
  expect(within(section).getByText("They have an active tenancy with your agency.")).toBeInTheDocument();
  expect(within(section).getByText("They have access to another agency.")).toBeInTheDocument();
  expect(within(section).queryByRole("button")).toBeNull();
});

test.each<Role>(["agency_admin", "owner_landlord"])("%s sees why a workspace owner cannot be erased yet", async (role) => {
  setup(role, personFixture({ can_erase: false, erase_blockers: ["owns_workspace_properties"] }));
  renderWithProviders(<AppRoutes />, { route: "/people/u-amelia" });
  const section = await screen.findByRole("region", { name: "Personal data" });
  expect(within(section).getByText("They manage their own properties. Archive or hand over the properties first.")).toBeInTheDocument();
  expect(within(section).queryByText("owns_workspace_properties")).toBeNull();
  expect(within(section).queryByRole("button")).toBeNull();
});

test("a platform operator cannot be erased, and the reason is in plain words", async () => {
  setup("agency_admin", personFixture({ can_erase: false, erase_blockers: ["platform_operator"] }));
  renderWithProviders(<AppRoutes />, { route: "/people/u-amelia" });
  const section = await screen.findByRole("region", { name: "Personal data" });
  expect(within(section).getByText("They are a platform operator.")).toBeInTheDocument();
  expect(within(section).queryByText("platform_operator")).toBeNull();
  expect(within(section).queryByRole("button")).toBeNull();
});

test("a person who has not accepted shows the typed name and email only: no phone and no Erase", async () => {
  // What the API answers until the person accepts (spec D47, D48): what the workspace typed,
  // no phone, and no blocker, because any blocker would say something about the person.
  setup(
    "agency_admin",
    personFixture({
      full_name: "",
      phone: null,
      applications: [],
      memberships: [{ role_key: "landlord", status: "pending" }],
      access: [{ membership_id: "m-amelia", role: "landlord", state: "invited", invited_at: "2026-12-20T10:00:00Z", invite_expires_at: "2026-12-27T10:00:00Z", since: "2026-12-20T10:00:00Z" }],
      can_erase: false,
      erase_blockers: [],
      erase_confirm_with: "email",
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/people/u-amelia" });
  // With no name typed, the page goes by the email.
  expect(await screen.findByRole("heading", { level: 1, name: "amelia@example.test" })).toBeInTheDocument();
  const contact = screen.getByRole("region", { name: "Contact details" });
  expect(within(contact).getByText("amelia@example.test")).toBeInTheDocument();
  expect(within(contact).queryByText("Phone")).toBeNull();
  const section = screen.getByRole("region", { name: "Personal data" });
  expect(section).toHaveTextContent(
    "This person has not accepted an invite to this workspace, so their data cannot be erased here. You can remove their access instead.",
  );
  expect(within(section).queryByText(/can't be erased yet/)).toBeNull();
  expect(within(section).queryByRole("button")).toBeNull();
  // Their access is still managed from here.
  expect(within(screen.getByRole("region", { name: "Access" })).getByRole("button", { name: "Cancel invite" })).toHaveAccessibleDescription("amelia@example.test");
});

test("erasing a person reads the People lists again, so the old name is not shown there", async () => {
  const state = setup("agency_admin");
  server.use(
    http.post("*/api/v1/people/u-amelia/erase", () => {
      state.person = personFixture({ full_name: "Erased person", email: null, phone: null, erased: true, memberships: [], can_erase: false, erase_blockers: ["already_erased"] });
      return HttpResponse.json(state.person);
    }),
  );
  const { queryClient } = renderWithProviders(<AppRoutes />, { route: "/people/u-amelia" });
  // A list read earlier in the visit, still in the cache with the name on it.
  queryClient.setQueryData(["people", "tenants", "", "", 1], { items: [{ full_name: "Amelia Grant" }], page: 1, total: 1, total_pages: 1, pending: 0 });
  await userEvent.click(await screen.findByRole("button", { name: "Erase personal data" }));
  const dialog = screen.getByRole("dialog");
  await userEvent.type(within(dialog).getByLabelText('Type "Amelia Grant" to confirm'), "Amelia Grant");
  await userEvent.click(within(dialog).getByRole("button", { name: "Erase personal data" }));
  expect(await screen.findByText("Personal data erased")).toBeInTheDocument();
  expect(queryClient.getQueryState(["people", "tenants", "", "", 1])?.isInvalidated).toBe(true);
});

test("unknown people show not found", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("agency_admin"))),
    http.get("*/api/v1/people/nobody", () => HttpResponse.json({ type: "not-found", title: "Not found", status: 404 }, { status: 404 })),
  );
  renderWithProviders(<AppRoutes />, { route: "/people/nobody" });
  expect(await screen.findByText("Person not found")).toBeInTheDocument();
});

test("cancel closes the dialog and sends nothing", async () => {
  setup("agency_admin");
  let posted = false;
  server.use(http.post("*/api/v1/people/u-amelia/erase", () => { posted = true; return HttpResponse.json(personFixture()); }));
  renderWithProviders(<AppRoutes />, { route: "/people/u-amelia" });
  const open = await screen.findByRole("button", { name: "Erase personal data" });
  await userEvent.click(open);
  const dialog = screen.getByRole("dialog");
  expect(within(dialog).getByText("This can't be undone.")).toBeInTheDocument();
  await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(posted).toBe(false);
});

test("a kept agreement is explained, and erasure of the rest is offered when allowed", async () => {
  setup("agency_admin", personFixture({ can_erase: true, erase_blockers: [], erase_notice: "A signed agreement must be kept until 1 March 2032" }));
  renderWithProviders(<AppRoutes />, { route: "/people/u-amelia" });
  const section = await screen.findByRole("region", { name: "Personal data" });
  expect(
    within(section).getByText(
      "A signed agreement must be kept until 1 March 2032. Their other personal data can still be erased; the signed agreement is not changed.",
    ),
  ).toBeInTheDocument();
});

test("an agreement in progress blocks erasure and the notice does not promise erasure", async () => {
  setup(
    "agency_admin",
    personFixture({
      can_erase: false,
      erase_blockers: ["open_agreement"],
      erase_notice: "A signed agreement must be kept until 1 March 2032",
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/people/u-amelia" });
  const section = await screen.findByRole("region", { name: "Personal data" });
  expect(within(section).getByText("They are signing a tenancy agreement that is still in progress.")).toBeInTheDocument();
  expect(within(section).getByText("A signed agreement must be kept until 1 March 2032.")).toBeInTheDocument();
  expect(within(section).queryByText(/can still be erased/)).toBeNull();
});
