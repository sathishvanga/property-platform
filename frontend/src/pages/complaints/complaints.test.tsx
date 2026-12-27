import { act, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import type { components } from "@/api/schema";
import { s3Upload } from "@/pages/listings/upload";
import { AppRoutes } from "@/routes";
import {
  PROPERTY_LIST,
  TENANCY_LIST,
  TENANT_SARAH,
  complaintFixture,
  complaintItemFixture,
  complaintSummaryFixture,
  complaintUpdateFixture,
  evidenceFixture,
  meFixture,
  tenancyFixture,
  type Role,
} from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

type Schemas = components["schemas"];

afterEach(() => vi.restoreAllMocks());

function signIn(role: Role) {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))));
}

function complaintServer(c: Schemas["ComplaintOut"] | Schemas["ComplaintSummaryOut"], updates: Schemas["ComplaintUpdateOut"][] = []) {
  server.use(
    http.get("*/api/v1/complaints/:id", () => HttpResponse.json(c)),
    http.get("*/api/v1/complaints/:id/updates", () => HttpResponse.json({ items: updates, next_cursor: null })),
  );
}

test("the managing side lists complaints with an overdue badge and filters", async () => {
  signIn("agency_staff");
  const asked: URLSearchParams[] = [];
  server.use(
    http.get("*/api/v1/properties", () => HttpResponse.json({ items: PROPERTY_LIST, next_cursor: null })),
    http.get("*/api/v1/complaints", ({ request }) => {
      asked.push(new URL(request.url).searchParams);
      return HttpResponse.json({ items: [complaintItemFixture({ overdue: true })], next_cursor: null });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/complaints" });
  const row = await screen.findByRole("link", { name: /CMP-00001 · Unexpected admin fee/ });
  expect(within(row).getByText("Overdue")).toBeInTheDocument();
  expect(within(row).getByText("Fees and charges · Received 14 Jan 2027")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Record a complaint" })).toBeInTheDocument();
  await userEvent.click(screen.getByLabelText("Overdue only"));
  await vi.waitFor(() => expect(asked.at(-1)?.get("overdue")).toBe("true"));
});

test("landlords see summaries without the summary text and no filters", async () => {
  signIn("landlord");
  server.use(
    http.get("*/api/v1/complaints", () => HttpResponse.json({ items: [complaintItemFixture({ level: "summary", title: null })], next_cursor: null })),
  );
  renderWithProviders(<AppRoutes />, { route: "/complaints" });
  expect(await screen.findByRole("link", { name: /^CMP-00001/ })).toBeInTheDocument();
  expect(screen.queryByText(/Unexpected admin fee/)).toBeNull();
  expect(screen.queryByLabelText("Status")).toBeNull();
  expect(screen.queryByRole("link", { name: /a complaint$/ })).toBeNull();
});

test("a tenant makes a complaint and sees the confirmation", async () => {
  signIn("tenant");
  let sent: unknown = null;
  server.use(
    http.get("*/api/v1/complaints", () => HttpResponse.json({ items: [], next_cursor: null })),
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: TENANCY_LIST, next_cursor: null })),
    http.post("*/api/v1/complaints", async ({ request }) => {
      sent = await request.json();
      return HttpResponse.json(complaintFixture({ can_manage: false }), { status: 201 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/complaints" });
  expect(await screen.findByText("No complaints")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("link", { name: "Make a complaint" }));
  expect(await screen.findByRole("heading", { name: "Make a complaint" })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "report an issue" })).toHaveAttribute("href", "/issues/new");
  expect(screen.getByRole("option", { name: "Service from the agency" })).toBeInTheDocument();
  await userEvent.selectOptions(screen.getByLabelText(/Category/), "fees_charges");
  await userEvent.type(screen.getByLabelText(/Short summary/), "Unexpected admin fee");
  await userEvent.type(screen.getByLabelText(/Your complaint/), "Not in my agreement.");
  await userEvent.click(screen.getByRole("button", { name: "Submit complaint" }));
  expect(await screen.findByRole("heading", { name: "Complaint CMP-00001 received" })).toBeInTheDocument();
  expect(screen.getByText("You will see updates here.")).toBeInTheDocument();
  expect(sent).toEqual({ tenancy_id: "t-riverside", category: "fees_charges", title: "Unexpected admin fee", description: "Not in my agreement.", file_ids: [] });
});

test("the managing side records a complaint for a tenant with the date received", async () => {
  signIn("agency_admin");
  let sent: unknown = null;
  server.use(
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: TENANCY_LIST, next_cursor: null })),
    http.get("*/api/v1/tenancies/:id", () => HttpResponse.json(tenancyFixture())),
    http.post("*/api/v1/complaints", async ({ request }) => {
      sent = await request.json();
      return HttpResponse.json(complaintFixture(), { status: 201 });
    }),
  );
  complaintServer(complaintFixture());
  renderWithProviders(<AppRoutes />, { route: "/complaints/new" });
  await userEvent.click(await screen.findByRole("button", { name: "Submit complaint" }));
  expect(await screen.findByText("Choose a tenancy")).toBeInTheDocument();
  expect(screen.getByText("Choose a tenant of this tenancy")).toBeInTheDocument();
  await userEvent.selectOptions(screen.getByLabelText(/^Tenancy/), "t-riverside");
  await userEvent.selectOptions(await screen.findByLabelText(/^Tenant/), String(TENANT_SARAH.user_id));
  await userEvent.type(screen.getByLabelText(/Date received/), "2027-01-10");
  await userEvent.selectOptions(screen.getByLabelText(/Category/), "communication");
  await userEvent.type(screen.getByLabelText(/Short summary/), "No replies");
  await userEvent.type(screen.getByLabelText(/Your complaint/), "Phoned three times.");
  await userEvent.click(screen.getByRole("button", { name: "Submit complaint" }));
  await vi.waitFor(() =>
    expect(sent).toEqual({
      tenancy_id: "t-riverside",
      category: "communication",
      title: "No replies",
      description: "Phoned three times.",
      file_ids: [],
      complainant_user_id: TENANT_SARAH.user_id,
      received_on: "2027-01-10",
    }),
  );
});

test("the managing side sees internal notes, acknowledges and sends a confirmed response", async () => {
  signIn("agency_staff");
  complaintServer(complaintFixture(), [
    complaintUpdateFixture({ id: "cu-0", kind: "submitted", body: "" }),
    complaintUpdateFixture({ id: "cu-1", kind: "internal_note", visibility: "internal", author: { name: "Sam Patel", role_label: "Agent", is_me: false }, body: "Check the fee schedule." }),
  ]);
  const statuses: unknown[] = [];
  let sent: unknown = null;
  server.use(
    http.post("*/api/v1/complaints/:id/status", async ({ request }) => {
      statuses.push(await request.json());
      return HttpResponse.json(complaintUpdateFixture({ id: "cu-s", kind: "status_change" }));
    }),
    http.post("*/api/v1/complaints/:id/updates", async ({ request }) => {
      sent = await request.json();
      return HttpResponse.json(complaintUpdateFixture({ id: "cu-r", kind: "response" }), { status: 201 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/complaints/c-fees" });
  expect(await screen.findByText("Complainant: Sarah Williams")).toBeInTheDocument();
  expect(screen.getByText("Response due 11 Feb 2027")).toBeInTheDocument();
  expect(screen.getByText("Unassigned")).toBeInTheDocument();
  const timeline = await screen.findByRole("list", { name: "Timeline" });
  const note = within(timeline).getByRole("listitem", { name: "Sam Patel added an internal note" });
  expect(within(note).getByText("Internal note: not visible to the tenant")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Acknowledge" }));
  await vi.waitFor(() => expect(statuses).toEqual([{ status: "acknowledged", note: "" }]));
  expect(screen.getByLabelText("Type")).toHaveDisplayValue("Internal note");
  await userEvent.selectOptions(screen.getByLabelText("Type"), "response");
  await userEvent.type(screen.getByLabelText(/^Response to the tenant/), "We are refunding the fee.");
  await userEvent.click(screen.getByRole("button", { name: "Send response" }));
  const confirm = await screen.findByRole("dialog", { name: "Send this response?" });
  expect(confirm).toHaveTextContent("The tenant will see this response.");
  expect(sent).toBeNull();
  await userEvent.click(within(confirm).getByRole("button", { name: "Send response" }));
  await vi.waitFor(() => expect(sent).toEqual({ kind: "response", body: "We are refunding the fee.", file_ids: [] }));
});

test("escalating asks why and closing asks for an outcome and a final response", async () => {
  signIn("agency_admin");
  complaintServer(complaintFixture({ status: "under_investigation" }));
  const statuses: unknown[] = [];
  let closed: unknown = null;
  server.use(
    http.post("*/api/v1/complaints/:id/status", async ({ request }) => {
      statuses.push(await request.json());
      return HttpResponse.json(complaintUpdateFixture({ id: "cu-s", kind: "status_change" }));
    }),
    http.post("*/api/v1/complaints/:id/close", async ({ request }) => {
      closed = await request.json();
      return HttpResponse.json(complaintUpdateFixture({ id: "cu-c", kind: "closed" }));
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/complaints/c-fees" });
  expect(await screen.findByRole("button", { name: "Escalate" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Acknowledge" })).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Escalate" }));
  const why = await screen.findByRole("dialog", { name: "Escalate complaint" });
  expect(why).toHaveTextContent("The tenant will see this reason.");
  await userEvent.type(within(why).getByLabelText(/Why is this being escalated\?/), "Tenant asked for a manager.");
  await userEvent.click(within(why).getByRole("button", { name: "Escalate" }));
  await vi.waitFor(() => expect(statuses).toEqual([{ status: "escalated", note: "Tenant asked for a manager." }]));
  await userEvent.click(screen.getByRole("button", { name: "Close complaint" }));
  const dialog = await screen.findByRole("dialog", { name: "Close complaint" });
  await userEvent.click(within(dialog).getByRole("button", { name: "Close complaint" }));
  expect(await within(dialog).findByText("Choose an outcome")).toBeInTheDocument();
  expect(within(dialog).getByText("Write the final response to the tenant")).toBeInTheDocument();
  await userEvent.selectOptions(within(dialog).getByLabelText(/Outcome/), "partly_upheld");
  await userEvent.type(within(dialog).getByLabelText(/Final response to the tenant/), "We will refund half.");
  await userEvent.click(within(dialog).getByRole("button", { name: "Close complaint" }));
  await vi.waitFor(() => expect(closed).toEqual({ outcome: "partly_upheld", final_response: "We will refund half.", file_ids: [] }));
});

test("the complainant sees no handler, adds to the complaint, and sees the outcome once closed", async () => {
  signIn("tenant");
  complaintServer(complaintFixture({ can_manage: false, complainant: { name: "Emma Carter", is_me: true } }));
  let sent: unknown = null;
  server.use(
    http.post("*/api/v1/complaints/:id/updates", async ({ request }) => {
      sent = await request.json();
      return HttpResponse.json(complaintUpdateFixture(), { status: 201 });
    }),
  );
  const view = renderWithProviders(<AppRoutes />, { route: "/complaints/c-fees" });
  expect(await screen.findByText("Being handled by your agent")).toBeInTheDocument();
  expect(screen.queryByText("Unassigned")).toBeNull();
  expect(screen.queryByLabelText("Type")).toBeNull();
  await userEvent.type(screen.getByLabelText(/Add to your complaint/), "Any news?");
  await userEvent.click(screen.getByRole("button", { name: "Add to your complaint" }));
  await vi.waitFor(() => expect(sent).toEqual({ kind: "comment", body: "Any news?", file_ids: [] }));
  view.unmount();
  complaintServer(complaintFixture({ status: "closed", outcome: "upheld", can_manage: false, can_comment: false }), [
    complaintUpdateFixture({ id: "cu-c", kind: "closed", outcome: "upheld", body: "We are sorry and have refunded the fee." }),
  ]);
  renderWithProviders(<AppRoutes />, { route: "/complaints/c-fees" });
  const outcome = await screen.findByRole("region", { name: "Outcome" });
  expect(within(outcome).getByText("Outcome: Upheld")).toBeInTheDocument();
  expect(within(outcome).getByText("We are sorry and have refunded the fee.")).toBeInTheDocument();
  expect(screen.queryByLabelText(/Add to your complaint/)).toBeNull();
});

test("a landlord sees the summary card only", async () => {
  signIn("landlord");
  complaintServer(complaintSummaryFixture());
  renderWithProviders(<AppRoutes />, { route: "/complaints/c-fees" });
  expect(await screen.findByRole("heading", { name: "Complaint CMP-00001" })).toBeInTheDocument();
  expect(screen.getByText("Complaint details are kept confidential between the tenant and the agency.")).toBeInTheDocument();
  expect(screen.getByText("Acknowledged")).toBeInTheDocument();
  expect(screen.getByText("Yes")).toBeInTheDocument();
  expect(screen.queryByRole("list", { name: "Timeline" })).toBeNull();
});

test("a landlord gets no title, description, timeline, composer or files and the updates are never requested", async () => {
  signIn("landlord");
  let updatesAsked = false;
  complaintServer(complaintSummaryFixture());
  server.use(
    http.get("*/api/v1/complaints/:id/updates", () => {
      updatesAsked = true;
      return HttpResponse.json({ items: [complaintUpdateFixture({ kind: "internal_note", visibility: "internal", body: "Secret" })], next_cursor: null });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/complaints/c-fees" });
  expect(await screen.findByRole("heading", { name: "Complaint CMP-00001" })).toBeInTheDocument();
  expect(screen.queryByText(/Unexpected admin fee/)).toBeNull();
  expect(screen.queryByText("Complaint")).toBeNull();
  expect(screen.queryByRole("list", { name: "Timeline" })).toBeNull();
  expect(screen.queryByRole("textbox")).toBeNull();
  expect(within(screen.getByRole("main")).queryByRole("button")).toBeNull();
  expect(screen.queryByText("Complaint files")).toBeNull();
  expect(screen.queryByText("Secret")).toBeNull();
  expect(updatesAsked).toBe(false);
});

test("the complainant never sees internal notes or the handler's name", async () => {
  signIn("tenant");
  complaintServer(complaintFixture({ can_manage: false, handler_user_id: "u-sam", handler_name: "Sam Patel", complainant: { name: "Emma Carter", is_me: true } }), [
    complaintUpdateFixture({ id: "cu-0", kind: "submitted", body: "" }),
    complaintUpdateFixture({ id: "cu-1", kind: "internal_note", visibility: "internal", author: { name: "Sam Patel", role_label: "Agent", is_me: false }, body: "Check the fee schedule." }),
    complaintUpdateFixture({ id: "cu-2", kind: "handler_change", visibility: "internal", author: { name: "Sam Patel", role_label: "Agent", is_me: false }, handler_name: "Sam Patel", body: "" }),
    complaintUpdateFixture({ id: "cu-3", kind: "response", author: { name: "Priya Shah", role_label: "Agent", is_me: false }, body: "We are looking into it." }),
  ]);
  renderWithProviders(<AppRoutes />, { route: "/complaints/c-fees" });
  const timeline = await screen.findByRole("list", { name: "Timeline" });
  expect(await within(timeline).findByText("We are looking into it.")).toBeInTheDocument();
  expect(screen.queryByText("Check the fee schedule.")).toBeNull();
  expect(screen.queryByText(/Internal note/)).toBeNull();
  expect(screen.queryByText(/Sam Patel/)).toBeNull();
  expect(screen.queryByText(/Handler:/)).toBeNull();
});

const TENANT_FILES = () =>
  server.use(
    http.get("*/api/v1/complaints", () => HttpResponse.json({ items: [], next_cursor: null })),
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: TENANCY_LIST.slice(0, 1), next_cursor: null })),
    http.post("*/api/v1/complaints/files/presign", () =>
      HttpResponse.json({ file_id: "f-fee", upload: { url: "https://bucket.test/", fields: { key: "incoming/x" } }, max_bytes: 10485760 }),
    ),
  );

test("a rejected or failed file blocks the complaint form until it is removed", async () => {
  signIn("tenant");
  vi.spyOn(s3Upload, "post").mockImplementation(async (_u, _f, onProgress) => onProgress(100));
  TENANT_FILES();
  server.use(http.post("*/api/v1/evidence/:id/confirm", () => HttpResponse.json(evidenceFixture({ scan_status: "infected" }))));
  const user = userEvent.setup({ applyAccept: false });
  renderWithProviders(<AppRoutes />, { route: "/complaints/new" });
  await user.upload(await screen.findByLabelText("Add supporting files"), new File(["jpg"], "fee.jpg", { type: "image/jpeg" }));
  const list = await screen.findByRole("list", { name: "Attached files" });
  expect(await within(list).findByText("This file could not be accepted")).toBeInTheDocument();
  const submit = screen.getByRole("button", { name: "Submit complaint" });
  expect(submit).toBeDisabled();
  expect(submit).toHaveAccessibleDescription(/remove any that failed/);
  await user.click(screen.getByRole("button", { name: "Remove fee.jpg" }));
  expect(screen.getByRole("button", { name: "Submit complaint" })).toBeEnabled();

  vi.restoreAllMocks();
  vi.spyOn(s3Upload, "post").mockRejectedValue(new Error("network"));
  await user.upload(screen.getByLabelText("Add supporting files"), new File(["jpg"], "fee2.jpg", { type: "image/jpeg" }));
  await vi.waitFor(() => expect(screen.getByRole("button", { name: "Submit complaint" })).toBeDisabled());
  await user.click(screen.getByRole("button", { name: "Remove fee2.jpg" }));
  expect(screen.getByRole("button", { name: "Submit complaint" })).toBeEnabled();
});

test("posting an update returns focus to the text box and announces it", async () => {
  signIn("agency_staff");
  complaintServer(complaintFixture());
  server.use(http.post("*/api/v1/complaints/:id/updates", () => HttpResponse.json(complaintUpdateFixture({ kind: "internal_note" }), { status: 201 })));
  renderWithProviders(<AppRoutes />, { route: "/complaints/c-fees" });
  const box = await screen.findByLabelText(/^Internal note/);
  await userEvent.type(box, "Called the tenant.");
  await userEvent.click(screen.getByRole("button", { name: "Add note" }));
  await vi.waitFor(() => expect(screen.getAllByRole("status").some((el) => el.textContent === "Update posted")).toBe(true));
  expect(screen.getByLabelText(/^Internal note/)).toHaveFocus();
  expect(screen.getByLabelText(/^Internal note/)).toHaveValue("");
});

test("closing moves focus to the status region once, after this user's own action", async () => {
  signIn("agency_admin");
  let closedNow = false;
  server.use(
    http.get("*/api/v1/complaints/:id", () => HttpResponse.json(complaintFixture({ status: closedNow ? "closed" : "under_investigation", outcome: closedNow ? "upheld" : null }))),
    http.get("*/api/v1/complaints/:id/updates", () => HttpResponse.json({ items: [], next_cursor: null })),
    http.post("*/api/v1/complaints/:id/close", () => {
      closedNow = true;
      return HttpResponse.json(complaintUpdateFixture({ kind: "closed" }));
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/complaints/c-fees" });
  await userEvent.click(await screen.findByRole("button", { name: "Close complaint" }));
  const dialog = await screen.findByRole("dialog", { name: "Close complaint" });
  await userEvent.selectOptions(within(dialog).getByLabelText(/Outcome/), "upheld");
  await userEvent.type(within(dialog).getByLabelText(/Final response to the tenant/), "Refunded.");
  await userEvent.click(within(dialog).getByRole("button", { name: "Close complaint" }));
  await vi.waitFor(() => expect(screen.queryByRole("button", { name: "Close complaint" })).toBeNull());
  await vi.waitFor(() => expect(screen.getByText("Closed").closest("[role=status]")).toHaveFocus());
  expect(screen.queryByLabelText(/^Internal note/)).toBeNull();
});

test("a background change to closed does not steal focus", async () => {
  signIn("tenant");
  let closedNow = false;
  server.use(
    http.get("*/api/v1/complaints/:id", () => HttpResponse.json(complaintFixture({ can_manage: false, status: closedNow ? "closed" : "acknowledged", can_comment: !closedNow }))),
    http.get("*/api/v1/complaints/:id/updates", () => HttpResponse.json({ items: [], next_cursor: null })),
  );
  const view = renderWithProviders(<AppRoutes />, { route: "/complaints/c-fees" });
  await screen.findByLabelText(/Add to your complaint/);
  closedNow = true;
  await act(async () => {
    await view.queryClient.invalidateQueries({ queryKey: ["complaint"] });
  });
  await vi.waitFor(() => expect(screen.queryByLabelText(/Add to your complaint/)).toBeNull());
  expect(screen.getByText("Closed").closest("[role=status]")).not.toHaveFocus();
});

test("the managing side sees internal entries, the complainant and no actions on a closed complaint", async () => {
  signIn("agency_staff");
  complaintServer(complaintFixture({ status: "closed", outcome: "upheld", can_manage: false, can_comment: false, handler_name: "Sam Patel" }), [
    complaintUpdateFixture({ id: "cu-1", kind: "internal_note", visibility: "internal", author: { name: "Sam Patel", role_label: "Agent", is_me: false }, body: "Check the fee schedule." }),
    complaintUpdateFixture({ id: "cu-2", kind: "handler_change", visibility: "internal", author: { name: "Sam Patel", role_label: "Agent", is_me: false }, handler_name: "Sam Patel", body: "" }),
    complaintUpdateFixture({ id: "cu-3", kind: "closed", outcome: "upheld", body: "Refunded." }),
  ]);
  renderWithProviders(<AppRoutes />, { route: "/complaints/c-fees" });
  expect(await screen.findByText("Complainant: Sarah Williams")).toBeInTheDocument();
  expect(await screen.findByText("Check the fee schedule.")).toBeInTheDocument();
  expect(screen.getByRole("listitem", { name: "Sam Patel assigned this to Sam Patel" })).toBeInTheDocument();
  expect(screen.queryByText("Being handled by your agent")).toBeNull();
  expect(screen.queryByRole("button", { name: "Close complaint" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Acknowledge" })).toBeNull();
  expect(screen.queryByLabelText("Type")).toBeNull();
  expect(screen.queryByRole("region", { name: "Outcome" })).toBeNull();
});

test("the managing side can record a complaint on an ended tenancy", async () => {
  signIn("agency_staff");
  const asked: (string | null)[] = [];
  server.use(
    http.get("*/api/v1/tenancies", ({ request }) => {
      const status = new URL(request.url).searchParams.get("status");
      asked.push(status);
      return HttpResponse.json({ items: status === "ended" ? [{ ...TENANCY_LIST[0], id: "t-old", property_address: "9 Old Road, London E1 1AA", status: "ended" as const }] : TENANCY_LIST.slice(0, 1), next_cursor: null });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/complaints/new" });
  expect(await screen.findByRole("option", { name: "9 Old Road, London E1 1AA (ended)" })).toBeInTheDocument();
  expect(screen.getByRole("option", { name: TENANCY_LIST[0].property_address })).toBeInTheDocument();
  expect(asked.sort()).toEqual(["active", "ended"]);
});

test("a failed confirmed response shows its error inside the dialog and keeps the text", async () => {
  signIn("agency_staff");
  complaintServer(complaintFixture());
  server.use(http.post("*/api/v1/complaints/:id/updates", () => HttpResponse.json({ type: "validation-error", title: "Check the form", status: 422, errors: [{ loc: ["body", "body"], msg: "Enter up to 5,000 characters" }] }, { status: 422 })));
  renderWithProviders(<AppRoutes />, { route: "/complaints/c-fees" });
  await userEvent.selectOptions(await screen.findByLabelText("Type"), "response");
  await userEvent.type(screen.getByLabelText(/^Response to the tenant/), "We are refunding the fee.");
  await userEvent.click(screen.getByRole("button", { name: "Send response" }));
  const confirm = await screen.findByRole("dialog", { name: "Send this response?" });
  await userEvent.click(within(confirm).getByRole("button", { name: "Send response" }));
  await vi.waitFor(() => expect(within(confirm).getByRole("alert")).toHaveTextContent("Enter up to 5,000 characters"));
  expect(screen.getByLabelText(/^Response to the tenant/)).toHaveValue("We are refunding the fee.");
});
