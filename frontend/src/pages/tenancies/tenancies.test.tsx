import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import {
  MEMBERS, meFixture, PROPERTY_LIST, propertyFixture, TENANCY_LIST, tenancyFixture, TENANT_SARAH, TENANT_TOM_INVITE, type Role, type Schemas,
} from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

const ALDER_PROPERTY = propertyFixture({ id: "p-alder", address_line1: "15 Alder Court", postcode: "E14 9XY", occupancy: "vacant", current_tenancy: null });

function signIn(role: Role) {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))),
    http.get("*/api/v1/members", () => HttpResponse.json({ items: MEMBERS, next_cursor: null })),
    http.get("*/api/v1/properties", () => HttpResponse.json({ items: PROPERTY_LIST, next_cursor: null })),
    http.get("*/api/v1/properties/p-alder", () => HttpResponse.json(ALDER_PROPERTY)),
  );
}

function tenancyReturns(initial: Schemas["TenancyOut"]) {
  const state = { t: initial };
  server.use(http.get(`*/api/v1/tenancies/${initial.id}`, () => HttpResponse.json(state.t)));
  return state;
}

test("tenants cannot create tenancies", async () => {
  signIn("tenant");
  renderWithProviders(<AppRoutes />, { route: "/tenancies/new?property=p-alder" });
  expect(await screen.findByRole("heading", { name: "You don't have access to this page" })).toBeInTheDocument();
});

test("creates a draft tenancy with an existing tenant and an invited joint tenant", async () => {
  signIn("agency_staff");
  let body: unknown = null;
  server.use(
    http.post("*/api/v1/tenancies", async ({ request }) => {
      body = await request.json();
      return HttpResponse.json(tenancyFixture({ id: "t-new", status: "draft", property_id: "p-alder" }), { status: 201 });
    }),
  );
  tenancyReturns(
    tenancyFixture({ id: "t-new", status: "draft", property_id: "p-alder", property_address: "15 Alder Court, London E14 9XY", agreement_status: null }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/new?property=p-alder" });
  expect(await screen.findByRole("heading", { level: 1, name: "New tenancy" })).toBeInTheDocument();
  expect(await screen.findByText("15 Alder Court, London E14 9XY")).toBeInTheDocument();
  expect(screen.queryByLabelText("Property")).toBeNull();

  fireEvent.change(screen.getByLabelText("Start date"), { target: { value: "2027-01-20" } });
  fireEvent.change(screen.getByLabelText("End date (optional)"), { target: { value: "2028-01-19" } });
  await userEvent.type(screen.getByLabelText("Rent (£)"), "1450");
  expect(screen.getByLabelText("Notice period (days)")).toHaveValue("30");

  const first = screen.getByRole("group", { name: "Tenant 1" });
  await within(first).findByRole("option", { name: "Sarah Williams (sarah@example.test)" });
  expect(within(first).queryByRole("option", { name: /James Anderson/ })).toBeNull();
  await userEvent.selectOptions(within(first).getByLabelText("Person"), "u-sarah");
  expect(within(first).getByLabelText(/^Lead tenant/)).toBeChecked();

  await userEvent.click(screen.getByRole("button", { name: "Add tenant" }));
  const second = screen.getByRole("group", { name: "Tenant 2" });
  await userEvent.selectOptions(within(second).getByLabelText("Who"), "new");
  await userEvent.type(within(second).getByLabelText("Full name"), "Tom Reid");
  await userEvent.type(within(second).getByLabelText("Email"), "tom@example.test");

  await userEvent.click(screen.getByRole("button", { name: "Create draft tenancy" }));
  expect(await screen.findByRole("heading", { level: 1, name: "15 Alder Court" })).toBeInTheDocument();
  expect(screen.getAllByRole("status").some((s) => s.textContent?.includes("Draft tenancy created"))).toBe(true);
  expect(body).toEqual({
    property_id: "p-alder",
    start_date: "2027-01-20",
    end_date: "2028-01-19",
    rent_pence: 145000,
    rent_frequency: "monthly",
    notice_period_days: 30,
    tenants: [
      { user_id: "u-sarah", full_name: null, email: null, is_lead: true },
      { user_id: null, full_name: "Tom Reid", email: "tom@example.test", is_lead: false },
    ],
  });
});

test("create form validates dates, rent and tenants", async () => {
  signIn("agency_admin");
  renderWithProviders(<AppRoutes />, { route: "/tenancies/new" });
  await screen.findByRole("heading", { level: 1, name: "New tenancy" });
  await screen.findByRole("option", { name: "15 Alder Court, London E14 9XY" });
  await userEvent.click(screen.getByRole("button", { name: "Create draft tenancy" }));
  expect(screen.getByLabelText("Property")).toHaveFocus();
  expect(screen.getByLabelText("Start date")).toHaveAccessibleDescription("Choose a start date");
  expect(screen.getByLabelText("Rent (£)")).toHaveAccessibleDescription("Enter the rent in pounds, like 1850");
  expect(within(screen.getByRole("group", { name: "Tenant 1" })).getByLabelText("Person")).toHaveAccessibleDescription("Choose a person");

  await userEvent.selectOptions(screen.getByLabelText("Property"), "p-alder");
  fireEvent.change(screen.getByLabelText("Start date"), { target: { value: "2027-01-20" } });
  fireEvent.change(screen.getByLabelText("End date (optional)"), { target: { value: "2027-01-01" } });
  await userEvent.clear(screen.getByLabelText("Notice period (days)"));
  await userEvent.type(screen.getByLabelText("Notice period (days)"), "400");
  await userEvent.click(screen.getByRole("button", { name: "Remove tenant 1" }));
  await userEvent.click(screen.getByRole("button", { name: "Create draft tenancy" }));
  expect(screen.getByLabelText("End date (optional)")).toHaveFocus();
  expect(screen.getByLabelText("End date (optional)")).toHaveAccessibleDescription("Leave blank for a periodic tenancy. The end date must be after the start date");
  expect(screen.getByLabelText("Notice period (days)")).toHaveAccessibleDescription("Enter a number of days from 0 to 365");
  expect(screen.getByText("Add at least one tenant")).toBeInTheDocument();
});

test("activation waits for unsaved edits and shows what will be locked", async () => {
  signIn("agency_admin");
  tenancyReturns(tenancyFixture({ status: "draft", tenants: [TENANT_SARAH, TENANT_TOM_INVITE] }));
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  const activate = await screen.findByRole("button", { name: "Activate tenancy" });
  expect(activate).toBeEnabled();
  const terms = screen.getByRole("region", { name: "Edit draft" });
  const rent = within(terms).getByLabelText("Rent (£)");
  await userEvent.clear(rent);
  await userEvent.type(rent, "1950");
  expect(activate).toBeDisabled();
  expect(screen.getByText(/Save or discard your changes first/)).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Discard changes" }));
  expect(rent).toHaveValue("1850");
  expect(activate).toBeEnabled();
  await userEvent.click(activate);
  const dialog = screen.getByRole("dialog", { name: "Activate this tenancy?" });
  expect(within(dialog).getByText("£1,850 / month")).toBeInTheDocument();
  expect(within(dialog).getByText("Sarah Williams")).toBeInTheDocument();
});

test("draft tenancy: edit terms, save tenants and activate", async () => {
  signIn("agency_admin");
  const state = tenancyReturns(tenancyFixture({ status: "draft", tenants: [TENANT_SARAH, TENANT_TOM_INVITE] }));
  let patch: unknown = null;
  let tenants: unknown = null;
  let activateCalls = 0;
  server.use(
    http.patch("*/api/v1/tenancies/t-riverside", async ({ request }) => {
      patch = await request.json();
      state.t = { ...state.t, rent_pence: (patch as { rent_pence: number }).rent_pence };
      return HttpResponse.json(state.t);
    }),
    http.put("*/api/v1/tenancies/t-riverside/tenants", async ({ request }) => {
      tenants = await request.json();
      state.t = { ...state.t, tenants: state.t.tenants.map((t) => ({ ...t, is_lead: !t.is_lead })) };
      return HttpResponse.json(state.t);
    }),
    http.post("*/api/v1/tenancies/t-riverside/activate", () => {
      activateCalls += 1;
      if (activateCalls === 1) {
        return HttpResponse.json(
          { type: "conflict", title: "Conflict", status: 409, detail: "another active tenancy overlaps these dates" },
          { status: 409 },
        );
      }
      state.t = tenancyFixture({ status: "active", tenants: [TENANT_SARAH, { ...TENANT_TOM_INVITE, user_id: "u-tom", pending_invite: false }] });
      return HttpResponse.json(state.t);
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  expect(await screen.findByText("Draft")).toBeInTheDocument();
  const tenantsCard = screen.getByRole("region", { name: "Tenants" });
  expect(within(tenantsCard).getByText("Invite pending")).toBeInTheDocument();

  const terms = screen.getByRole("region", { name: "Edit draft" });
  const rent = within(terms).getByLabelText("Rent (£)");
  expect(rent).toHaveValue("1850");
  await userEvent.clear(rent);
  await userEvent.type(rent, "1900");
  await userEvent.click(within(terms).getByRole("button", { name: "Save terms" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Tenancy updated");
  expect(patch).toEqual({ start_date: "2026-12-01", end_date: "2027-11-30", rent_pence: 190000, rent_frequency: "monthly", notice_period_days: 30 });

  const editor = screen.getByRole("region", { name: "Edit tenants" });
  await userEvent.click(within(within(editor).getByRole("group", { name: "Tenant 2" })).getByLabelText(/^Lead tenant/));
  await userEvent.click(within(editor).getByRole("button", { name: "Save tenants" }));
  await vi.waitFor(() =>
    expect(tenants).toEqual({
      tenants: [
        { user_id: "u-sarah", full_name: null, email: null, is_lead: false },
        { user_id: null, full_name: "Tom Reid", email: "tom@example.test", is_lead: true },
      ],
    }),
  );

  await userEvent.click(screen.getByRole("button", { name: "Activate tenancy" }));
  const dialog = screen.getByRole("dialog", { name: "Activate this tenancy?" });
  await userEvent.click(within(dialog).getByRole("button", { name: "Activate" }));
  expect(await within(dialog).findByRole("alert")).toHaveTextContent("another active tenancy overlaps these dates");
  await userEvent.click(within(dialog).getByRole("button", { name: "Activate" }));
  // an earlier toast may still be showing, so wait for the text rather than the first status element
  await vi.waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("Tenancy activated"));
  expect(await screen.findByText("Active")).toBeInTheDocument();
  expect(screen.queryByRole("region", { name: "Edit draft" })).toBeNull();
});

test("active tenancy: only notice period and lead can change, and it can be ended", async () => {
  signIn("agency_admin");
  const tom = { ...TENANT_TOM_INVITE, user_id: "u-tom", pending_invite: false };
  const state = tenancyReturns(tenancyFixture({ tenants: [TENANT_SARAH, tom] }));
  let patch: unknown = null;
  let tenants: unknown = null;
  let ended: unknown = null;
  server.use(
    http.patch("*/api/v1/tenancies/t-riverside", async ({ request }) => {
      patch = await request.json();
      return HttpResponse.json(state.t);
    }),
    http.put("*/api/v1/tenancies/t-riverside/tenants", async ({ request }) => {
      tenants = await request.json();
      return HttpResponse.json(state.t);
    }),
    http.post("*/api/v1/tenancies/t-riverside/end", async ({ request }) => {
      ended = await request.json();
      state.t = tenancyFixture({ status: "ended", ended_on: "2027-06-30", end_reason: "notice_given", tenants: [TENANT_SARAH, tom] });
      return HttpResponse.json(state.t);
    }),
  );
  const { queryClient } = renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  // Cached as if /rent and Home had been visited: ending the tenancy changes both.
  const rentList = ["rent", "list", "all", null];
  const rentSummary = ["rent", "summary"];
  queryClient.setQueryData(rentList, { pages: [], pageParams: [] });
  queryClient.setQueryData(rentSummary, {});
  const notice = await screen.findByLabelText("Notice period (days)");
  expect(screen.queryByLabelText("Start date")).toBeNull();
  expect(screen.queryByLabelText("Rent (£)")).toBeNull();
  await userEvent.clear(notice);
  await userEvent.type(notice, "60");
  await userEvent.click(screen.getByRole("button", { name: "Save notice period" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Notice period updated");
  expect(patch).toEqual({ notice_period_days: 60 });

  const lead = screen.getByRole("group", { name: "Lead tenant" });
  await userEvent.click(within(lead).getByLabelText("Tom Reid"));
  await userEvent.click(screen.getByRole("button", { name: "Change lead tenant" }));
  await vi.waitFor(() =>
    expect(tenants).toEqual({
      tenants: [
        { user_id: "u-sarah", full_name: null, email: null, is_lead: false },
        { user_id: "u-tom", full_name: null, email: null, is_lead: true },
      ],
    }),
  );

  await userEvent.click(within(screen.getByRole("navigation", { name: "Tenancy sections" })).getByRole("link", { name: "Renewal and move-out" }));
  await userEvent.click(await screen.findByRole("button", { name: "End tenancy" }));
  const dialog = screen.getByRole("dialog", { name: "End this tenancy?" });
  fireEvent.change(within(dialog).getByLabelText("Last day of the tenancy"), { target: { value: "2026-11-01" } });
  await userEvent.click(within(dialog).getByRole("button", { name: "End tenancy" }));
  expect(within(dialog).getByLabelText("Last day of the tenancy")).toHaveAccessibleDescription("The end date can't be before the start date (01 Dec 2026)");
  fireEvent.change(within(dialog).getByLabelText("Last day of the tenancy"), { target: { value: "2027-06-30" } });
  await userEvent.selectOptions(within(dialog).getByLabelText("Reason"), "notice_given");
  await userEvent.click(within(dialog).getByRole("button", { name: "End tenancy" }));
  await vi.waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("Tenancy ended"));
  expect(ended).toEqual({ ended_on: "2027-06-30", end_reason: "notice_given" });
  await vi.waitFor(() => expect([rentList, rentSummary].map((key) => queryClient.getQueryState(key)?.isInvalidated)).toEqual([true, true]));
  await userEvent.click(within(screen.getByRole("navigation", { name: "Tenancy sections" })).getByRole("link", { name: "Overview" }));
  const details = await screen.findByRole("region", { name: "Tenancy details" });
  expect(await within(details).findByText("30 Jun 2027")).toBeInTheDocument();
  expect(within(details).getByText("Notice given")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "End tenancy" })).toBeNull();
});

test("landlords see the tenancy read-only", async () => {
  signIn("landlord");
  tenancyReturns(tenancyFixture({ can_manage: false }));
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  expect(await screen.findByText("Sarah Williams")).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "Sarah Williams" })).toBeNull();
  expect(screen.queryByLabelText("Notice period (days)")).toBeNull();
  expect(screen.queryByRole("button", { name: "End tenancy" })).toBeNull();
});

test("agency staff can open a tenant's person record", async () => {
  signIn("agency_staff");
  tenancyReturns(tenancyFixture());
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  expect(await screen.findByRole("link", { name: "Sarah Williams" })).toHaveAttribute("href", "/people/u-sarah");
});

test("property detail lists tenancies and offers to create one", async () => {
  signIn("agency_admin");
  server.use(
    http.get("*/api/v1/tenancies", ({ request }) => {
      expect(new URL(request.url).searchParams.get("property_id")).toBe("p-alder");
      return HttpResponse.json({ items: TENANCY_LIST, next_cursor: null });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-alder?section=tenancies" });
  const card = await screen.findByRole("region", { name: "Tenancies" });
  const row = await within(card).findByRole("link", { name: /Sarah Williams/ });
  expect(row).toHaveAttribute("href", "/tenancies/t-riverside");
  expect(within(row).getByText("01 Dec 2026 to 30 Nov 2027")).toBeInTheDocument();
  expect(within(card).getByRole("link", { name: "Create tenancy" })).toHaveAttribute("href", "/tenancies/new?property=p-alder");
});

test("delete draft is hidden for active tenancies and for people who cannot manage", async () => {
  signIn("agency_admin");
  tenancyReturns(tenancyFixture({ status: "active" }));
  const first = renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=move-out" });
  await screen.findByRole("button", { name: "End tenancy" });
  expect(screen.queryByRole("button", { name: "Delete draft" })).toBeNull();
  first.unmount();

  tenancyReturns(tenancyFixture({ status: "draft", can_manage: false }));
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=move-out" });
  await screen.findByText("Draft");
  expect(screen.queryByRole("button", { name: "Delete draft" })).toBeNull();
});

test("cancelling the delete confirmation sends nothing", async () => {
  signIn("agency_admin");
  tenancyReturns(tenancyFixture({ status: "draft" , agreement_status: "awaiting_agency_upload"}));
  let calls = 0;
  server.use(
    http.delete("*/api/v1/tenancies/t-riverside", () => {
      calls += 1;
      return new HttpResponse(null, { status: 204 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  await userEvent.click(await screen.findByRole("button", { name: "Delete draft" }));
  const dialog = screen.getByRole("dialog", { name: "Delete this draft tenancy?" });
  await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(calls).toBe(0);
  expect(screen.getByRole("heading", { level: 1, name: "24 Riverside Apartments" })).toBeInTheDocument();
});

test("deleting a draft returns to the property", async () => {
  signIn("agency_admin");
  tenancyReturns(tenancyFixture({ status: "draft", property_id: "p-alder" , agreement_status: "awaiting_agency_upload"}));
  let calls = 0;
  server.use(
    http.delete("*/api/v1/tenancies/t-riverside", () => {
      calls += 1;
      return new HttpResponse(null, { status: 204 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  await userEvent.click(await screen.findByRole("button", { name: "Delete draft" }));
  const dialog = screen.getByRole("dialog", { name: "Delete this draft tenancy?" });
  await userEvent.click(within(dialog).getByRole("button", { name: "Delete draft" }));
  expect(await screen.findByRole("heading", { level: 1, name: "15 Alder Court" })).toBeInTheDocument();
  // The page's own cards may still be loading (each a "status"), so the toast is found by its words.
  expect(await screen.findByText("Draft tenancy deleted")).toHaveAttribute("role", "status");
  expect(calls).toBe(1);
});

test("a refused delete shows the server's reason", async () => {
  signIn("agency_admin");
  tenancyReturns(tenancyFixture({ status: "draft" , agreement_status: "awaiting_agency_upload"}));
  server.use(
    http.delete("*/api/v1/tenancies/t-riverside", () =>
      HttpResponse.json({ type: "conflict", title: "Conflict", status: 409, detail: "Only a draft tenancy can be deleted" }, { status: 409 }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  await userEvent.click(await screen.findByRole("button", { name: "Delete draft" }));
  const dialog = screen.getByRole("dialog", { name: "Delete this draft tenancy?" });
  await userEvent.click(within(dialog).getByRole("button", { name: "Delete draft" }));
  expect(await within(dialog).findByRole("alert")).toHaveTextContent("Only a draft tenancy can be deleted");
});

test("a draft whose earlier agreement was cancelled says the delete cancels it", async () => {
  signIn("agency_admin");
  // The open agreement is fresh, but the cancelled one has history: the server says so.
  tenancyReturns(tenancyFixture({ status: "draft", agreement_status: "awaiting_agency_upload", delete_cancels: true }));
  server.use(http.delete("*/api/v1/tenancies/t-riverside", () => new HttpResponse(null, { status: 204 })));
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  expect(await screen.findByRole("region", { name: "Cancel the draft" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Delete draft" })).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Cancel draft" }));
  const dialog = screen.getByRole("dialog", { name: "Cancel this draft tenancy?" });
  expect(dialog).toHaveTextContent("Every file stays in the history.");
  expect(dialog).not.toHaveTextContent("removed");
  await userEvent.click(within(dialog).getByRole("button", { name: "Cancel draft" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Draft tenancy cancelled");
});

test("a draft with a completed agreement says the agreement is kept", async () => {
  signIn("agency_admin");
  tenancyReturns(tenancyFixture({ status: "draft", agreement_status: "completed", delete_cancels: true }));
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  await userEvent.click(await screen.findByRole("button", { name: "Cancel draft" }));
  const dialog = screen.getByRole("dialog", { name: "Cancel this draft tenancy?" });
  expect(dialog).toHaveTextContent("The draft is cancelled. The completed agreement is kept, with every file, for the record.");
  expect(dialog).not.toHaveTextContent("its agreement are cancelled");
});

test("a draft with nothing to keep says the delete removes it", async () => {
  signIn("agency_admin");
  tenancyReturns(tenancyFixture({ status: "draft", agreement_status: "agency_draft_uploaded", delete_cancels: false }));
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  expect(await screen.findByRole("region", { name: "Delete the draft" })).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Delete draft" }));
  expect(screen.getByRole("dialog", { name: "Delete this draft tenancy?" })).toHaveTextContent("The draft and its tenant list are removed.");
});

const ANN_INVITE: Schemas["TenancyTenantOut"] = { id: "tt-ann", user_id: null, full_name: "Ann Lee", email: "ann@example.test", is_lead: false, pending_invite: true };
const TOM_ACCOUNT: Schemas["TenancyTenantOut"] = { ...TENANT_TOM_INVITE, user_id: "u-tom", pending_invite: false };

test("changing the lead on an active tenancy keeps pending invitees in the list", async () => {
  signIn("agency_admin");
  const state = tenancyReturns(tenancyFixture({ tenants: [TENANT_SARAH, TOM_ACCOUNT, ANN_INVITE] }));
  let tenants: unknown = null;
  server.use(
    http.put("*/api/v1/tenancies/t-riverside/tenants", async ({ request }) => {
      tenants = await request.json();
      return HttpResponse.json(state.t);
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  const lead = await screen.findByRole("group", { name: "Lead tenant" });
  await userEvent.click(within(lead).getByLabelText("Tom Reid"));
  await userEvent.click(screen.getByRole("button", { name: "Change lead tenant" }));
  await vi.waitFor(() =>
    expect(tenants).toEqual({
      tenants: [
        { user_id: "u-sarah", full_name: null, email: null, is_lead: false },
        { user_id: "u-tom", full_name: null, email: null, is_lead: true },
        { user_id: null, full_name: "Ann Lee", email: "ann@example.test", is_lead: false },
      ],
    }),
  );
});

test("when the lead is an invitee the lead can still be changed, and only to someone else", async () => {
  signIn("agency_admin");
  const state = tenancyReturns(tenancyFixture({ tenants: [{ ...TENANT_SARAH, is_lead: false }, { ...TENANT_TOM_INVITE, is_lead: true }] }));
  let tenants: unknown = null;
  server.use(
    http.put("*/api/v1/tenancies/t-riverside/tenants", async ({ request }) => {
      tenants = await request.json();
      return HttpResponse.json(state.t);
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  const lead = await screen.findByRole("group", { name: "Lead tenant" });
  expect(within(lead).getByLabelText("Tom Reid")).toBeChecked();
  const change = screen.getByRole("button", { name: "Change lead tenant" });
  expect(change).toBeDisabled();
  await userEvent.click(within(lead).getByLabelText("Sarah Williams"));
  expect(change).toBeEnabled();
  await userEvent.click(change);
  await vi.waitFor(() =>
    expect(tenants).toEqual({
      tenants: [
        { user_id: "u-sarah", full_name: null, email: null, is_lead: true },
        { user_id: null, full_name: "Tom Reid", email: "tom@example.test", is_lead: false },
      ],
    }),
  );
});

test("the property's tenancies card shows a load failure, not an empty list", async () => {
  signIn("agency_admin");
  server.use(http.get("*/api/v1/tenancies", () => HttpResponse.json({ type: "boom", title: "Boom", status: 500, detail: "The database is down" }, { status: 500 })));
  renderWithProviders(<AppRoutes />, { route: "/properties/p-alder?section=tenancies" });
  const card = await screen.findByRole("region", { name: "Tenancies" });
  expect(await within(card).findByRole("alert")).toHaveTextContent("The database is down");
  expect(within(card).queryByText("No tenancies yet.")).toBeNull();
});

test("the property's tenancies card can show more", async () => {
  signIn("agency_admin");
  const older = { ...TENANCY_LIST[0], id: "t-old", lead_tenant_name: "Olive Older", status: "ended" };
  server.use(
    http.get("*/api/v1/tenancies", ({ request }) => {
      const cursor = new URL(request.url).searchParams.get("cursor");
      return HttpResponse.json(cursor ? { items: [older], next_cursor: null } : { items: TENANCY_LIST, next_cursor: "c2" });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-alder?section=tenancies" });
  const card = await screen.findByRole("region", { name: "Tenancies" });
  await within(card).findByRole("link", { name: /Sarah Williams/ });
  await userEvent.click(within(card).getByRole("button", { name: "Show more" }));
  expect(await within(card).findByRole("link", { name: /Olive Older/ })).toBeInTheDocument();
  expect(within(card).queryByRole("button", { name: "Show more" })).toBeNull();
});

test("My tenancy is only for tenants", async () => {
  signIn("agency_admin");
  const first = renderWithProviders(<AppRoutes />, { route: "/tenancy" });
  expect(await screen.findByRole("heading", { name: "You don't have access to this page" })).toBeInTheDocument();
  first.unmount();
  signIn("landlord");
  renderWithProviders(<AppRoutes />, { route: "/tenancy" });
  expect(await screen.findByRole("heading", { name: "You don't have access to this page" })).toBeInTheDocument();
});

test("a tenancy cannot be started for a property that cannot be loaded or is archived", async () => {
  signIn("agency_admin");
  server.use(
    http.get("*/api/v1/properties/p-missing", () => HttpResponse.json({ type: "not-found", title: "Not found", status: 404 }, { status: 404 })),
    http.get("*/api/v1/properties/p-old", () => HttpResponse.json(propertyFixture({ id: "p-old", archived_at: "2026-01-01T00:00:00Z" }))),
  );
  const first = renderWithProviders(<AppRoutes />, { route: "/tenancies/new?property=p-missing" });
  expect(await screen.findByText("Property not found")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Create draft tenancy" })).toBeNull();
  first.unmount();
  renderWithProviders(<AppRoutes />, { route: "/tenancies/new?property=p-old" });
  expect(await screen.findByText("This property is archived, so it can't have a new tenancy")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Create draft tenancy" })).toBeNull();
});

test("tenants without an email on show render cleanly", async () => {
  signIn("agency_staff");
  tenancyReturns(tenancyFixture({ tenants: [{ ...TENANT_SARAH, email: null }] }));
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  const card = await screen.findByRole("region", { name: "Tenants" });
  expect(within(card).getByText("Sarah Williams")).toBeInTheDocument();
  expect(within(card).queryByText(/null/)).toBeNull();
});

test("a draft the caller cannot manage shows no edit panels", async () => {
  signIn("landlord");
  tenancyReturns(tenancyFixture({ status: "draft", can_manage: false }));
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  await screen.findByText("Draft");
  expect(screen.queryByRole("region", { name: "Edit draft" })).toBeNull();
  expect(screen.queryByRole("region", { name: "Edit tenants" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Activate tenancy" })).toBeNull();
});

test("a tenancy can end on its first day", async () => {
  signIn("agency_admin");
  tenancyReturns(tenancyFixture());
  let ended: unknown = null;
  server.use(
    http.post("*/api/v1/tenancies/t-riverside/end", async ({ request }) => {
      ended = await request.json();
      return HttpResponse.json(tenancyFixture({ status: "ended", ended_on: "2026-12-01", end_reason: "created_in_error" }));
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=move-out" });
  await userEvent.click(await screen.findByRole("button", { name: "End tenancy" }));
  const dialog = screen.getByRole("dialog", { name: "End this tenancy?" });
  fireEvent.change(within(dialog).getByLabelText("Last day of the tenancy"), { target: { value: "2026-12-01" } });
  await userEvent.selectOptions(within(dialog).getByLabelText("Reason"), "created_in_error");
  await userEvent.click(within(dialog).getByRole("button", { name: "End tenancy" }));
  await vi.waitFor(() => expect(ended).toEqual({ ended_on: "2026-12-01", end_reason: "created_in_error" }));
});

test("ending a tenancy has no preselected reason and says it is final", async () => {
  signIn("agency_admin");
  tenancyReturns(tenancyFixture());
  let posts = 0;
  server.use(http.post("*/api/v1/tenancies/t-riverside/end", () => { posts += 1; return HttpResponse.json(tenancyFixture()); }));
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=move-out" });
  await userEvent.click(await screen.findByRole("button", { name: "End tenancy" }));
  const dialog = screen.getByRole("dialog", { name: "End this tenancy?" });
  expect(within(dialog).getByText(/ends the tenancy now: that can't be undone. Tenants keep access to the ended tenancy until it is archived./)).toBeInTheDocument();
  expect(within(dialog).getByLabelText("Reason")).toHaveValue("");
  fireEvent.change(within(dialog).getByLabelText("Last day of the tenancy"), { target: { value: "2026-12-01" } });
  await userEvent.click(within(dialog).getByRole("button", { name: "End tenancy" }));
  expect(within(dialog).getByLabelText("Reason")).toHaveAccessibleDescription("Choose why the tenancy is ending");
  expect(posts).toBe(0);
});
