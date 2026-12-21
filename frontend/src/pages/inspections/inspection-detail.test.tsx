import { act, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import type { components } from "@/api/schema";
import { AppRoutes } from "@/routes";
import { followUpFixture, inspectionFixture, inspectionUpdateFixture, meFixture, reportItemFixture, type Role } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

type Schemas = components["schemas"];

function signIn(role: Role) {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))));
}

function inspectionServer(inspection: Schemas["InspectionOut"], updates: Schemas["InspectionUpdateOut"][] = []) {
  server.use(
    http.get("*/api/v1/inspections/:id", () => HttpResponse.json(inspection)),
    http.get("*/api/v1/inspections/:id/updates", () => HttpResponse.json({ items: updates, next_cursor: null })),
  );
}

test("the managing side sees the visit, replies, reports, timeline and comment audiences", async () => {
  signIn("agency_staff");
  let comment: unknown = null;
  let patched: unknown = null;
  inspectionServer(
    inspectionFixture({ tenant_response: "another_time", tenant_response_note: "Afternoons please", tenant_response_at: "2027-01-15T09:00:00Z" }),
    [
      inspectionUpdateFixture({ id: "u-1", kind: "scheduled", planned_on: "2027-01-20", time_from: "10:00:00", time_to: "12:00:00", author: { name: "Emma Carter", role_label: "Agent", is_me: true } }),
      inspectionUpdateFixture({ id: "u-2", kind: "comment", visibility: "landlords", body: "Boiler service due", author: { name: "James Anderson", role_label: "Landlord", is_me: false } }),
    ],
  );
  server.use(
    http.post("*/api/v1/inspections/:id/comments", async ({ request }) => {
      comment = await request.json();
      return HttpResponse.json(inspectionUpdateFixture({ id: "u-3" }), { status: 201 });
    }),
    http.patch("*/api/v1/inspections/:id", async ({ request }) => {
      patched = await request.json();
      return HttpResponse.json(inspectionFixture({ tenant_comments_enabled: true }));
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1" });
  expect(await screen.findByRole("heading", { name: "INS-00001 · Routine inspection" })).toBeInTheDocument();
  expect(screen.getByText("Planned for 20 Jan 2027, 10:00 to 12:00")).toBeInTheDocument();
  expect(screen.getByText("Asked for another time: Afternoons please")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Write report" })).toHaveAttribute("href", "/inspections/ins-1/report");
  expect(await screen.findByText("No report published yet")).toBeInTheDocument();
  const timeline = screen.getByRole("list", { name: "Timeline" });
  expect(within(timeline).getByText("You proposed a visit for 20 Jan 2027, 10:00 to 12:00")).toBeInTheDocument();
  expect(within(timeline).getByText("Not visible to tenants")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("switch", { name: "Tenant comments" }));
  await vi.waitFor(() => expect(patched).toEqual({ tenant_comments_enabled: true }));
  expect(screen.getByLabelText("Who can see it")).toHaveValue("landlords");
  await userEvent.click(screen.getByRole("button", { name: "Post comment" }));
  expect(await screen.findByText("Enter a comment of up to 2,000 characters")).toBeInTheDocument();
  await userEvent.type(screen.getByLabelText(/Add a comment/), "Keys with the porter");
  await userEvent.selectOptions(screen.getByLabelText("Who can see it"), "everyone");
  await userEvent.click(screen.getByRole("button", { name: "Post comment" }));
  await vi.waitFor(() => expect(comment).toEqual({ body: "Keys with the porter", report_version: null, audience: "everyone" }));
});

test("changing the date, cancelling and recording a visit that did not go ahead", async () => {
  signIn("agency_admin");
  const sent: Record<string, unknown> = {};
  inspectionServer(inspectionFixture({ can_mark_missed: true }));
  for (const path of ["schedule", "cancel", "missed"]) {
    server.use(
      http.post(`*/api/v1/inspections/:id/${path}`, async ({ request }) => {
        sent[path] = await request.json();
        return HttpResponse.json(inspectionFixture());
      }),
    );
  }
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1" });
  await user.click(await screen.findByRole("button", { name: "Change date" }));
  const dialog = screen.getByRole("dialog", { name: "Change date" });
  expect(within(dialog).getByLabelText("Date")).toHaveValue("2027-01-20");
  await user.clear(within(dialog).getByLabelText("Date"));
  await user.type(within(dialog).getByLabelText("Date"), "2099-02-01");
  await user.click(within(dialog).getByRole("button", { name: "Save new date" }));
  await vi.waitFor(() =>
    expect(sent.schedule).toEqual({ planned_on: "2099-02-01", time_from: "10:00", time_to: "12:00", notice_message: "Please leave the hall clear." }),
  );
  await user.click(screen.getByRole("button", { name: "Cancel visit" }));
  const cancel = screen.getByRole("dialog", { name: "Cancel visit" });
  await user.click(within(cancel).getByRole("button", { name: "Cancel visit" }));
  expect(within(cancel).getByText("Give a reason")).toBeInTheDocument();
  await user.type(within(cancel).getByLabelText(/Reason \(tenants will see this\)/), "Boiler replacement");
  await user.click(within(cancel).getByRole("button", { name: "Cancel visit" }));
  await vi.waitFor(() => expect(sent.cancel).toEqual({ reason: "Boiler replacement" }));
  await user.click(screen.getByRole("button", { name: "Did not go ahead" }));
  const missed = screen.getByRole("dialog", { name: "Did not go ahead" });
  expect(within(missed).getByRole("note")).toHaveTextContent("Only you and the landlords will see this");
  await user.type(within(missed).getByLabelText(/What happened\?/), "Nobody answered");
  await user.click(within(missed).getByRole("button", { name: "Record" }));
  await vi.waitFor(() => expect(sent.missed).toEqual({ reason: "Nobody answered" }));
});

test("changing the date with no tenancy says tenants will not be told and clears the message", async () => {
  signIn("agency_admin");
  let sent: unknown = null;
  inspectionServer(inspectionFixture({ tenancy_id: null }));
  server.use(
    http.post("*/api/v1/inspections/:id/schedule", async ({ request }) => {
      sent = await request.json();
      return HttpResponse.json(inspectionFixture({ tenancy_id: null }));
    }),
  );
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1" });
  await user.click(await screen.findByRole("button", { name: "Change date" }));
  const dialog = screen.getByRole("dialog", { name: "Change date" });
  expect(within(dialog).getByText("Tenants will not be told about this visit")).toBeInTheDocument();
  expect(within(dialog).queryByLabelText("Message to the tenants")).toBeNull();
  await user.clear(within(dialog).getByLabelText("Date"));
  await user.type(within(dialog).getByLabelText("Date"), "2099-02-01");
  await user.click(within(dialog).getByRole("button", { name: "Save new date" }));
  await vi.waitFor(() => expect(sent).toEqual({ planned_on: "2099-02-01", time_from: "10:00", time_to: "12:00", notice_message: "" }));
});

test("a request shows who asked, with Schedule and Decline", async () => {
  signIn("agency_staff");
  let declined: unknown = null;
  inspectionServer(
    inspectionFixture({
      status: "requested",
      planned_on: null,
      time_from: null,
      time_to: null,
      can_cancel: false,
      can_decline: true,
      request: { requested_by_name: "James Anderson", requested_by_me: false, preferred_on: "2027-02-01", note: "Damp in the bathroom" },
    }),
  );
  server.use(
    http.post("*/api/v1/inspections/:id/decline", async ({ request }) => {
      declined = await request.json();
      return HttpResponse.json(inspectionFixture({ status: "cancelled" }));
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1" });
  expect(await screen.findByText("Requested by James Anderson on 10 Jan 2027")).toBeInTheDocument();
  expect(screen.getByText("Preferred date: 01 Feb 2027")).toBeInTheDocument();
  expect(screen.getByText("Damp in the bathroom")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Schedule" })).toHaveAttribute("href", "/inspections/new?request=ins-1");
  await userEvent.click(screen.getByRole("button", { name: "Decline" }));
  await userEvent.type(screen.getByLabelText(/Why are you declining\?/), "Inspected last month");
  await userEvent.click(screen.getByRole("button", { name: "Decline request" }));
  await vi.waitFor(() => expect(declined).toEqual({ reason: "Inspected last month" }));
});

test("a tenant reads the proposed visit and replies", async () => {
  signIn("tenant");
  const replies: unknown[] = [];
  let current = inspectionFixture({ level: "tenant", can_reply: true, can_comment: false, can_cancel: false, can_schedule: false, scheduled_by_label: "Agent", has_draft: null });
  server.use(
    http.get("*/api/v1/inspections/:id", () => HttpResponse.json(current)),
    http.get("*/api/v1/inspections/:id/updates", () => HttpResponse.json({ items: [], next_cursor: null })),
    http.post("*/api/v1/inspections/:id/response", async ({ request }) => {
      replies.push(await request.json());
      current = { ...current, tenant_response: "suits", tenant_response_at: "2027-01-15T09:00:00Z" };
      return HttpResponse.json(inspectionUpdateFixture({ kind: "response", response: "suits" }), { status: 201 });
    }),
  );
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1" });
  expect(await screen.findByText("Your agent has proposed an inspection visit on 20 Jan 2027, between 10:00 and 12:00.")).toBeInTheDocument();
  expect(screen.getByText("Purpose: Routine inspection")).toBeInTheDocument();
  expect(screen.getByText("Message from your agent:")).toBeInTheDocument();
  expect(screen.getByText("This app records the proposed visit and your reply. It does not decide whether a visit can go ahead.")).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "View tenancy" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Cancel visit" })).toBeNull();
  await user.click(screen.getByRole("button", { name: "Ask for another time" }));
  await user.click(screen.getByRole("button", { name: "Send reply" }));
  expect(screen.getByText("Say which times would suit you better")).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Cancel" }));
  await user.click(screen.getByRole("button", { name: "This time suits me" }));
  expect(await screen.findByText("You replied: This time suits me on 15 Jan 2027")).toBeInTheDocument();
  expect(replies).toEqual([{ response: "suits", note: "" }]);
  await user.click(screen.getByRole("button", { name: "Change reply" }));
  expect(screen.getByRole("button", { name: "Ask for another time" })).toBeInTheDocument();
});

test("an ended tenancy keeps the shared reports readable", async () => {
  signIn("tenant");
  inspectionServer(inspectionFixture({ level: "tenant", status: "completed", tenancy_status: "ended", can_reply: false, can_comment: false, latest_version: 1 }));
  server.use(http.get("*/api/v1/inspections/:id/reports", () => HttpResponse.json([reportItemFixture({ published_by: "Agent", shared_with_tenants_at: "2027-01-21T09:00:00Z" })])));
  renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1" });
  expect(await screen.findByText("This tenancy has ended. You can still read the shared reports.")).toBeInTheDocument();
  expect(await screen.findByText("Version 1, published 21 Jan 2027 by Agent")).toBeInTheDocument();
  expect(screen.queryByText("Shared with tenants")).toBeNull();
  expect(screen.getByRole("link", { name: "Read report" })).toHaveAttribute("href", "/inspections/ins-1/reports/1");
});

test("landlords acknowledge versions, read follow-ups and are told tenants will not see their comments", async () => {
  signIn("landlord");
  let acknowledged = "";
  inspectionServer(inspectionFixture({ level: "landlord", status: "completed", can_schedule: false, can_cancel: false, can_edit_report: false }));
  server.use(
    http.get("*/api/v1/inspections/:id/reports", () => HttpResponse.json([reportItemFixture({ version: 2 }), reportItemFixture({ my_acknowledgement: "2027-01-22T09:00:00Z" })])),
    http.get("*/api/v1/inspections/:id/follow-ups", () => HttpResponse.json([followUpFixture()])),
    http.post("*/api/v1/inspections/:id/reports/:version/acknowledge", ({ params }) => {
      acknowledged = String(params.version);
      return HttpResponse.json({ acknowledged_at: "2027-01-23T09:00:00Z" }, { status: 201 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1" });
  expect(await screen.findByText("You acknowledged this version on 22 Jan 2027")).toBeInTheDocument();
  expect(screen.getAllByRole("button", { name: "Acknowledge" })).toHaveLength(1);
  const meaning = "Acknowledging means you have read the report. It does not mean you agree with it.";
  expect(screen.getByText(meaning)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Acknowledge" })).toHaveAccessibleDescription(meaning);
  await userEvent.click(screen.getByRole("button", { name: "Acknowledge" }));
  await vi.waitFor(() => expect(acknowledged).toBe("2"));
  const followUps = screen.getByRole("list", { name: "Follow-ups" });
  expect(within(followUps).getByText("Bathroom: Dripping tap")).toBeInTheDocument();
  expect(within(followUps).queryByRole("button", { name: /Mark as done/ })).toBeNull();
  expect(screen.getByRole("note")).toHaveTextContent("Tenants will not see your comments");
  expect(screen.queryByRole("switch")).toBeNull();
});

test("the managing side marks a follow-up as done, here and in the Follow-ups list", async () => {
  signIn("agency_staff");
  const notes: unknown[] = [];
  inspectionServer(inspectionFixture({ status: "completed", latest_version: 1 }));
  server.use(
    http.get("*/api/v1/inspections/:id/follow-ups", () => HttpResponse.json([followUpFixture()])),
    http.get("*/api/v1/inspection-follow-ups", () => HttpResponse.json({ items: [followUpFixture({ in_latest_version: false })], next_cursor: null })),
    http.post("*/api/v1/inspection-follow-ups/:id/done", async ({ request }) => {
      notes.push(await request.json());
      return HttpResponse.json(followUpFixture({ status: "done" }));
    }),
  );
  const { unmount } = renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1" });
  await userEvent.click(await screen.findByRole("button", { name: "Mark as done: Bathroom" }));
  await userEvent.type(screen.getByLabelText(/What was done\?/), "Washer replaced");
  await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Mark as done" }));
  await vi.waitFor(() => expect(notes).toEqual([{ note: "Washer replaced" }]));
  unmount();
  renderWithProviders(<AppRoutes />, { route: "/inspections?tab=follow_ups" });
  const list = await screen.findByRole("list", { name: "Follow-ups" });
  expect(within(list).getByText("INS-00001 · 24 Riverside Apartments, London E14 2AB")).toBeInTheDocument();
  expect(within(list).getByText("Not in the latest version")).toBeInTheDocument();
  await userEvent.click(within(list).getByRole("button", { name: "Mark as done: Bathroom" }));
  await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Mark as done" }));
  await vi.waitFor(() => expect(notes).toEqual([{ note: "Washer replaced" }, { note: "" }]));
});

test("a purged inspection says so and offers no actions", async () => {
  signIn("agency_staff");
  inspectionServer(inspectionFixture({ status: "completed", purged: true, purged_at: "2033-06-01T03:00:00Z", notice_message: "", can_cancel: false, can_schedule: false }));
  renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1" });
  expect(
    await screen.findByText("The details of this inspection were removed under the retention policy on 01 Jun 2033. The reference, dates and status are kept."),
  ).toBeInTheDocument();
  expect(screen.queryByRole("switch")).toBeNull();
  expect(screen.queryByRole("link", { name: "Write report" })).toBeNull();
  expect(screen.queryByLabelText(/Add a comment/)).toBeNull();
});

test("cancelling moves focus to the status once the button has gone; a background change does not", async () => {
  signIn("agency_staff");
  let current = inspectionFixture();
  server.use(
    http.get("*/api/v1/inspections/:id", () => HttpResponse.json(current)),
    http.get("*/api/v1/inspections/:id/updates", () => HttpResponse.json({ items: [], next_cursor: null })),
    http.post("*/api/v1/inspections/:id/cancel", () => {
      current = inspectionFixture({ status: "cancelled", can_cancel: false, can_schedule: false });
      return HttpResponse.json(current);
    }),
  );
  const { unmount } = renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1" });
  await userEvent.click(await screen.findByRole("button", { name: "Cancel visit" }));
  await userEvent.type(screen.getByLabelText(/Reason/), "Ill");
  await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Cancel visit" }));
  await vi.waitFor(() => expect(screen.queryByRole("button", { name: "Cancel visit" })).toBeNull());
  await vi.waitFor(() => expect(screen.getAllByRole("status")[0]).toHaveFocus());
  unmount();

  current = inspectionFixture();
  const second = renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1" });
  const box = await screen.findByLabelText(/Add a comment/);
  await userEvent.click(box);
  current = inspectionFixture({ status: "cancelled", can_cancel: false });
  await act(async () => {
    await second.queryClient.invalidateQueries({ queryKey: ["inspection", "ins-1"] });
    await new Promise((done) => setTimeout(done, 0)); // react-query notifies on the next tick
  });
  await vi.waitFor(() => expect(screen.getByText("Cancelled")).toBeInTheDocument());
  expect(box).toHaveFocus();
});

test.each([
  ["cancel", "Cancel visit", /Reason/, "Cancel visit"],
  ["missed", "Did not go ahead", /What happened\?/, "Record"],
  ["decline", "Decline", /Why are you declining\?/, "Decline request"],
])("a refused %s does not keep its error when the dialog is reopened", async (path, open, label, submit) => {
  signIn("agency_staff");
  inspectionServer(
    inspectionFixture({
      can_mark_missed: true,
      can_decline: true,
      status: path === "decline" ? "requested" : "scheduled",
      request: { requested_by_name: "James Anderson", requested_by_me: false, preferred_on: null, note: "" },
    }),
  );
  server.use(http.post(`*/api/v1/inspections/:id/${path}`, () => HttpResponse.json({ title: "Conflict", detail: "Already changed" }, { status: 409 })));
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1" });
  await user.click(await screen.findByRole("button", { name: open }));
  await user.type(screen.getByLabelText(label), "Ill");
  await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: submit }));
  expect(await within(screen.getByRole("dialog")).findByRole("alert")).toBeInTheDocument();
  await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Cancel" }));
  await user.click(screen.getByRole("button", { name: open }));
  expect(within(screen.getByRole("dialog")).queryByRole("alert")).toBeNull();
});
