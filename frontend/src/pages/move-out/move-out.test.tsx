import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { meFixture, moveOutFixture, tenancyFixture, TENANCY_LIST, type Role } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

const BASE = "*/api/v1/tenancies/t-riverside";

function signIn(role: Role, tenancy = tenancyFixture()) {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))),
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: TENANCY_LIST, next_cursor: null })),
    http.get(BASE, () => HttpResponse.json(tenancy)),
  );
}

async function card() {
  const region = await screen.findByRole("region", { name: "Move-out" });
  await waitFor(() => expect(within(region).queryByRole("status")).not.toBeInTheDocument());
  await within(region).findAllByText(/notice/i);
  return within(region);
}

const ENDING = moveOutFixture({
  last_day: "2027-04-09",
  end_reason: "notice_given",
  open: true,
  notice: {
    id: "n1",
    given_by: "tenant",
    given_on: "2027-03-10",
    last_day: "2027-04-09",
    note: "Moving abroad",
    recorded_by: "Emma Clarke",
    recorded_at: "2027-03-10T10:00:00Z",
  },
  forwarding: { address: "", given_on: null, kept_until: "2028-04-08", blanked: false },
  can_edit: true,
  can_give_address: true,
  can_record_notice: false,
  can_withdraw_notice: true,
});

test("the managing side records a notice and the form checks it first", async () => {
  signIn("agency_staff");
  let recorded = false;
  const sent: Record<string, unknown>[] = [];
  server.use(
    http.get(`${BASE}/move-out`, () => HttpResponse.json(recorded ? ENDING : moveOutFixture())),
    http.post(`${BASE}/notice`, async ({ request }) => {
      sent.push((await request.json()) as Record<string, unknown>);
      recorded = true;
      return HttpResponse.json(ENDING, { status: 201 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=move-out" });
  const c = await card();
  expect(c.getByText("No notice recorded")).toBeInTheDocument();
  await userEvent.click(c.getByRole("button", { name: "Record notice" }));
  const dialog = screen.getByRole("dialog", { name: "Record notice" });
  expect(within(dialog).getByText(/The app does not check whether a notice meets any requirement/)).toBeInTheDocument();
  await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
  expect(within(dialog).getByText("Choose who gave notice", { selector: "p" })).toBeInTheDocument();
  expect(within(dialog).getByText("Enter the last day the notice gives")).toBeInTheDocument();
  expect(sent).toHaveLength(0);
  await userEvent.selectOptions(within(dialog).getByLabelText("Given by"), "tenant");
  await userEvent.type(within(dialog).getByLabelText("Last day"), "2027-04-09");
  await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
  expect(await screen.findByText("Notice recorded")).toBeInTheDocument();
  expect(sent[0]).toEqual({ given_by: "tenant", given_on: "2027-03-10", last_day: "2027-04-09", note: "" });
  const after = await card();
  expect(await after.findByText("Moving abroad")).toBeInTheDocument();
  expect(after.getByText(/The app does not check whether a notice meets any requirement/)).toBeInTheDocument();
});

test("a self-managed workspace cannot say the agency gave notice", async () => {
  signIn("owner_landlord");
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=move-out" });
  server.use(http.get(`${BASE}/move-out`, () => HttpResponse.json(moveOutFixture())));
  const c = await card();
  await userEvent.click(c.getByRole("button", { name: "Record notice" }));
  const dialog = screen.getByRole("dialog", { name: "Record notice" });
  expect(within(dialog).getByRole("option", { name: "The tenant" })).toBeInTheDocument();
  expect(within(dialog).queryByRole("option", { name: "The agency" })).not.toBeInTheDocument();
});

test("the managing side withdraws a notice with a reason", async () => {
  signIn("agency_staff", tenancyFixture({ ended_on: "2027-04-09", end_reason: "notice_given", renewal_state: "ending" }));
  const sent: Record<string, unknown>[] = [];
  server.use(
    http.get(`${BASE}/move-out`, () => HttpResponse.json(ENDING)),
    http.post(`${BASE}/notice/withdraw`, async ({ request }) => {
      sent.push((await request.json()) as Record<string, unknown>);
      return HttpResponse.json(moveOutFixture());
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=move-out" });
  const c = await card();
  await userEvent.click(c.getByRole("button", { name: "Withdraw notice" }));
  const dialog = screen.getByRole("dialog", { name: "Withdraw the notice" });
  await userEvent.click(within(dialog).getByRole("button", { name: "Withdraw" }));
  expect(within(dialog).getByText("Give a reason", { selector: "p" })).toBeInTheDocument();
  await userEvent.type(within(dialog).getByLabelText("Reason"), "Tenant changed their mind");
  await userEvent.click(within(dialog).getByRole("button", { name: "Withdraw" }));
  expect(await screen.findByText("Notice withdrawn")).toBeInTheDocument();
  expect(sent[0]).toEqual({ reason: "Tenant changed their mind" });
});

test("dated items show Not recorded and the managing side saves them", async () => {
  signIn("agency_staff", tenancyFixture({ ended_on: "2027-04-09", end_reason: "notice_given", renewal_state: "ending" }));
  const sent: Record<string, unknown>[] = [];
  server.use(
    http.get(`${BASE}/move-out`, () => HttpResponse.json(ENDING)),
    http.put(`${BASE}/move-out`, async ({ request }) => {
      sent.push((await request.json()) as Record<string, unknown>);
      return HttpResponse.json({ ...ENDING, keys_returned_on: "2027-03-10", keys_note: "Two sets" });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=move-out" });
  const c = await card();
  expect(c.getAllByText("Not recorded").length).toBeGreaterThan(3);
  expect(c.getByText("Forwarding address", { selector: "dt" })).toBeInTheDocument();
  await userEvent.click(c.getByRole("button", { name: "Edit move-out details" }));
  const dialog = screen.getByRole("dialog", { name: "Move-out details" });
  await userEvent.type(within(dialog).getByLabelText("Keys returned on"), "2027-03-11");
  await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
  expect(within(dialog).getByText("A date cannot be in the future", { selector: "p" })).toBeInTheDocument();
  expect(sent).toHaveLength(0);
  await userEvent.clear(within(dialog).getByLabelText("Keys returned on"));
  await userEvent.type(within(dialog).getByLabelText("Keys returned on"), "2027-03-10");
  await userEvent.type(within(dialog).getByLabelText("Keys note (optional)"), "Two sets");
  await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
  expect(await screen.findByText("Move-out details saved")).toBeInTheDocument();
  expect(sent[0]).toMatchObject({ keys_returned_on: "2027-03-10", keys_note: "Two sets", deposit_response: "not_recorded", move_out_on: null });
});

test("a tenant sees an ended tenancy on My tenancy and gives a forwarding address", async () => {
  signIn("tenant", tenancyFixture({ status: "ended", ended_on: "2027-03-01", end_reason: "notice_given", renewal_state: "ended", can_manage: false, can_renew: false }));
  const seen: (string | null)[] = [];
  const sent: Record<string, unknown>[] = [];
  server.use(
    http.get("*/api/v1/tenancies", ({ request }) => {
      seen.push(new URL(request.url).searchParams.get("archived"));
      return HttpResponse.json({ items: [{ ...TENANCY_LIST[0], status: "ended", ended_on: "2027-03-01" }], next_cursor: null });
    }),
    http.get(`${BASE}/move-out`, () =>
      HttpResponse.json({ ...ENDING, tenancy_status: "ended", last_day: "2027-03-01", can_edit: false, can_withdraw_notice: false }),
    ),
    http.put(`${BASE}/move-out/forwarding-address`, async ({ request }) => {
      sent.push((await request.json()) as Record<string, unknown>);
      return HttpResponse.json({ ...ENDING, forwarding: { address: "9 Harbour Road", given_on: "2027-03-10", kept_until: "2028-04-08", blanked: false } });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancy?section=move-out" });
  const c = await card();
  expect(seen[0]).toBe("false");
  expect(c.queryByRole("button", { name: "Edit move-out details" })).not.toBeInTheDocument();
  expect(c.queryByRole("button", { name: "Record notice" })).not.toBeInTheDocument();
  await userEvent.click(c.getByRole("button", { name: "Give a forwarding address" }));
  const dialog = screen.getByRole("dialog", { name: "Forwarding address" });
  expect(within(dialog).getByText(/kept until 08 Apr 2028/i)).toBeInTheDocument();
  await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
  expect(within(dialog).getByText("Enter the forwarding address", { selector: "p" })).toBeInTheDocument();
  await userEvent.type(within(dialog).getByLabelText("Address"), "9 Harbour Road");
  await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
  expect(await screen.findByText("Forwarding address saved")).toBeInTheDocument();
  expect(sent[0]).toEqual({ address: "9 Harbour Road" });
});

test("the landlord reads the notice without the forwarding address", async () => {
  signIn("landlord", tenancyFixture({ ended_on: "2027-04-09", end_reason: "notice_given", renewal_state: "ending", can_manage: false, can_renew: false }));
  server.use(
    http.get(`${BASE}/move-out`, () =>
      HttpResponse.json({ ...ENDING, forwarding: null, can_edit: false, can_give_address: false, can_withdraw_notice: false }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=move-out" });
  const c = await card();
  expect(c.getByText("Moving abroad")).toBeInTheDocument();
  expect(c.queryByText("Forwarding address")).not.toBeInTheDocument();
  expect(c.queryByRole("button")).not.toBeInTheDocument();
});

test("the check-out inspection is linked and an unshared report is flagged", async () => {
  signIn("agency_staff", tenancyFixture({ ended_on: "2027-04-09", end_reason: "notice_given", renewal_state: "ending" }));
  server.use(
    http.get(`${BASE}/move-out`, () =>
      HttpResponse.json({
        ...ENDING,
        check_out: {
          inspection_id: "i-9",
          reference: "INS-0009",
          status: "completed",
          planned_on: "2027-04-08",
          completed_at: "2027-04-08T15:00:00Z",
          shared_with_tenants: false,
        },
      }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=move-out" });
  const c = await card();
  expect(c.getByRole("link", { name: "INS-0009" })).toHaveAttribute("href", "/inspections/i-9");
  expect(c.getByText("The check-out report has not been shared with the tenants.")).toBeInTheDocument();
});

test("without a check-out inspection the managing side is offered to schedule one", async () => {
  signIn("agency_staff", tenancyFixture({ ended_on: "2027-04-09", end_reason: "notice_given", renewal_state: "ending" }));
  server.use(http.get(`${BASE}/move-out`, () => HttpResponse.json(ENDING)));
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=move-out" });
  const c = await card();
  expect(c.getByRole("link", { name: "Schedule an inspection" })).toHaveAttribute(
    "href",
    "/inspections/new?property=p-riverside&tenancy=t-riverside",
  );
});

test("a renewed tenancy says nobody is moving out", async () => {
  signIn("agency_staff", tenancyFixture({ ended_on: "2027-11-30", end_reason: "renewed", renewal_state: "renewed", can_renew: false }));
  server.use(http.get(`${BASE}/move-out`, () => HttpResponse.json(moveOutFixture({ renewed: true, end_reason: "renewed", last_day: "2027-11-30", can_record_notice: false }))));
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=move-out" });
  const region = await screen.findByRole("region", { name: "Move-out" });
  expect(await within(region).findByText("This tenancy was renewed: nobody is moving out.")).toBeInTheDocument();
  expect(within(region).queryByRole("button")).not.toBeInTheDocument();
});

test("the managing side archives an ended tenancy after confirming", async () => {
  signIn(
    "agency_staff",
    tenancyFixture({ status: "ended", ended_on: "2026-11-30", end_reason: "notice_given", renewal_state: "ended", can_archive: true, can_renew: false }),
  );
  let archived = false;
  server.use(
    http.get(`${BASE}/move-out`, () => HttpResponse.json({ ...ENDING, tenancy_status: "ended", can_archive: true, can_withdraw_notice: false })),
    http.post(`${BASE}/archive`, () => {
      archived = true;
      return HttpResponse.json(tenancyFixture({ status: "ended", archived_at: "2027-03-10T10:00:00Z" }));
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=move-out" });
  await card();
  await userEvent.click(screen.getByRole("button", { name: "Archive tenancy" }));
  const dialog = screen.getByRole("dialog", { name: "Archive this tenancy?" });
  expect(
    within(dialog).getByText(
      "It becomes read-only history. Tenants without another tenancy here lose access. This cannot be undone.",
    ),
  ).toBeInTheDocument();
  await userEvent.click(within(dialog).getByRole("button", { name: "Archive" }));
  expect(await screen.findByText("Tenancy archived")).toBeInTheDocument();
  expect(archived).toBe(true);
});

test("withdrawn notices are listed as a short history line with dates only", async () => {
  signIn("landlord");
  server.use(
    http.get(`${BASE}/move-out`, () =>
      HttpResponse.json(
        moveOutFixture({
          ...ENDING,
          can_edit: false,
          can_record_notice: false,
          can_withdraw_notice: false,
          can_give_address: false,
          forwarding: null,
          withdrawn_notices: [
            { given_on: "2027-01-05", last_day: "2027-03-01", withdrawn_on: "2027-01-20", replaced: false },
            { given_on: "2027-02-01", last_day: "2027-03-31", withdrawn_on: "2027-02-03", replaced: false },
          ],
        }),
      ),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=move-out" });
  const c = await card();
  expect(
    c.getByText(
      "Earlier notices: given 05 Jan 2027, last day 01 Mar 2027, withdrawn 20 Jan 2027; given 01 Feb 2027, last day 31 Mar 2027, withdrawn 03 Feb 2027",
    ),
  ).toBeInTheDocument();
});

test("withdrawn notices stay visible to the tenant and the landlord when there is no last day", async () => {
  // Activity browser test F7: the notice was withdrawn, so the tenancy has no last day and no live notice.
  const WITHDRAWN = "Earlier notices: given 05 Jan 2027, last day 01 Mar 2027, withdrawn 20 Jan 2027";
  const plain = moveOutFixture({ can_record_notice: false });
  const withdrawn = { ...plain, withdrawn_notices: [{ given_on: "2027-01-05", last_day: "2027-03-01", withdrawn_on: "2027-01-20", replaced: false }] };
  for (const [role, route] of [
    ["tenant", "/tenancy?section=move-out"],
    ["landlord", "/tenancies/t-riverside?section=move-out"],
  ] as const) {
    signIn(role, tenancyFixture({ can_manage: false, can_renew: false }));
    server.use(http.get(`${BASE}/move-out`, () => HttpResponse.json(withdrawn)));
    const shown = renderWithProviders(<AppRoutes />, { route });
    const c = await card();
    expect(c.getByText(WITHDRAWN)).toBeInTheDocument();
    expect(c.getByText("No notice recorded")).toBeInTheDocument();
    expect(c.queryByText("Last day")).not.toBeInTheDocument();
    expect(c.queryByRole("button")).not.toBeInTheDocument();
    shown.unmount();

    // With nothing to show, the landlord sees no card and the tenant reads why the section is empty.
    server.use(http.get(`${BASE}/move-out`, () => HttpResponse.json(plain)));
    const empty = renderWithProviders(<AppRoutes />, { route });
    if (role === "tenant") expect(await screen.findByText(/No last day is set for this tenancy/)).toBeInTheDocument();
    else await screen.findByRole("region", { name: "Renewal" });
    expect(screen.queryByText("No notice recorded")).toBeNull();
    empty.unmount();
  }
});

test("a renewed tenancy still lists its withdrawn notices", async () => {
  signIn("landlord", tenancyFixture({ ended_on: "2027-11-30", end_reason: "renewed", renewal_state: "renewed", can_manage: false, can_renew: false }));
  server.use(
    http.get(`${BASE}/move-out`, () =>
      HttpResponse.json(
        moveOutFixture({
          renewed: true,
          end_reason: "renewed",
          last_day: "2027-11-30",
          can_record_notice: false,
          withdrawn_notices: [{ given_on: "2027-01-05", last_day: "2027-03-01", withdrawn_on: "2027-01-20", replaced: false }],
        }),
      ),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=move-out" });
  const region = await screen.findByRole("region", { name: "Move-out" });
  expect(await within(region).findByText("This tenancy was renewed: nobody is moving out.")).toBeInTheDocument();
  expect(within(region).getByText("Earlier notices: given 05 Jan 2027, last day 01 Mar 2027, withdrawn 20 Jan 2027")).toBeInTheDocument();
});

test("landlords see only the date of the last change; the managing side sees who and when", async () => {
  signIn("landlord");
  server.use(
    http.get(`${BASE}/move-out`, () =>
      HttpResponse.json(
        moveOutFixture({ ...ENDING, can_edit: false, can_record_notice: false, can_withdraw_notice: false, can_give_address: false, forwarding: null, updated_by: null, updated_at: null, updated_on: "2027-03-12" }),
      ),
    ),
  );
  const { unmount } = renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=move-out" });
  const c = await card();
  expect(c.getByText("Updated 12 Mar 2027")).toBeInTheDocument();
  expect(c.queryByText(/Last changed by/)).not.toBeInTheDocument();
  unmount();

  signIn("agency_staff");
  server.use(
    http.get(`${BASE}/move-out`, () =>
      HttpResponse.json(moveOutFixture({ ...ENDING, updated_by: "Tara Tenant", updated_at: "2027-03-12T10:00:00Z", updated_on: "2027-03-12" })),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=move-out" });
  const staff = await card();
  expect(staff.getByText(/Last changed by Tara Tenant/)).toBeInTheDocument();
  expect(staff.queryByText("Updated 12 Mar 2027")).not.toBeInTheDocument();
});

test("a tenant reads who really made the last change: themself, another tenant or the agent", async () => {
  // Activity browser test F8: the server sends tenants a label, never a name (spec 9, D31).
  for (const [by, line] of [
    ["you", "Last changed by you, 12 Mar 2027, 10:00"],
    ["Tenant", "Last changed by Tenant, 12 Mar 2027, 10:00"],
    ["Agent", "Last changed by Agent, 12 Mar 2027, 10:00"],
  ]) {
    signIn("tenant", tenancyFixture({ ended_on: "2027-04-09", end_reason: "notice_given", renewal_state: "ending", can_manage: false, can_renew: false }));
    server.use(
      http.get(`${BASE}/move-out`, () =>
        HttpResponse.json(
          moveOutFixture({ ...ENDING, can_edit: false, can_withdraw_notice: false, updated_by: by, updated_at: "2027-03-12T10:00:00Z", updated_on: "2027-03-12" }),
        ),
      ),
    );
    const { unmount } = renderWithProviders(<AppRoutes />, { route: "/tenancy?section=move-out" });
    const c = await card();
    expect(c.getByText(line)).toBeInTheDocument();
    unmount();
  }
});

test("a notice left on a renewed tenancy reads as no longer applying", async () => {
  signIn("agency_staff", tenancyFixture({ ended_on: "2027-11-30", end_reason: "renewed", renewal_state: "renewed", can_renew: false }));
  server.use(
    http.get(`${BASE}/move-out`, () =>
      HttpResponse.json(moveOutFixture({ renewed: true, end_reason: "renewed", last_day: "2027-11-30", can_record_notice: false, notice: { ...ENDING.notice!, given_on: "2027-10-01", last_day: "2027-12-15" } })),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=move-out" });
  const region = await screen.findByRole("region", { name: "Move-out" });
  expect(await within(region).findByText("The notice given on 01 Oct 2027, last day 15 Dec 2027, no longer applies.")).toBeInTheDocument();
  expect(within(region).queryByRole("button")).toBeNull();
});
