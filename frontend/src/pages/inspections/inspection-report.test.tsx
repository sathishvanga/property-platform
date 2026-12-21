import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import {
  TENANCY_LIST,
  inspectionFixture,
  inspectionItemFixture,
  meFixture,
  propertyFixture,
  reportFixture,
  reportItemFixture,
  tenancyFixture,
  type Role,
} from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

function signIn(role: Role) {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))));
}

function reportServer(inspection = inspectionFixture({ status: "completed", latest_version: 2 }), report = reportFixture()) {
  server.use(
    http.get("*/api/v1/inspections/:id", () => HttpResponse.json(inspection)),
    http.get("*/api/v1/inspections/:id/reports", () => HttpResponse.json([reportItemFixture({ version: 2 }), reportItemFixture()])),
    http.get("*/api/v1/inspections/:id/reports/:version", () => HttpResponse.json(report)),
    http.get("*/api/v1/evidence/:id/thumbnail", ({ params }) => HttpResponse.json({ url: `https://documents.test/thumb/${String(params.id)}`, expires_in: 300 })),
  );
}

test("a published version shows its rooms, photos with their dates, observations and meters", async () => {
  signIn("agency_staff");
  reportServer(undefined, reportFixture({ latest: false, total_versions: 2, acknowledgements: [{ name: "Olivia Bennett", role_label: "Landlord", acknowledged_at: "2027-01-22T09:00:00Z", is_me: false }] }));
  renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1/reports/1" });
  expect(await screen.findByRole("heading", { name: "Inspection report INS-00001, version 1" })).toBeInTheDocument();
  expect(screen.getByRole("note")).toHaveTextContent("A newer version of this report exists");
  const versions = screen.getByRole("navigation", { name: "Versions" });
  expect(within(versions).getByText("Version 1 of 2")).toBeInTheDocument();
  expect(await within(versions).findByRole("link", { name: "Version 2" })).toHaveAttribute("href", "/inspections/ins-1/reports/2");
  const bathroom = screen.getByRole("region", { name: "Bathroom" });
  expect(within(bathroom).getByText("Fair")).toBeInTheDocument();
  expect(within(bathroom).getByText("Grout needs cleaning")).toBeInTheDocument();
  const photos = within(bathroom).getByRole("list", { name: "Bathroom photos" });
  expect(within(photos).getByText("Taken 20 Jan 2027, 10:15 (device time, not verified)")).toBeInTheDocument();
  expect(within(photos).getByText("Added 20 Jan 2027, 11:00")).toBeInTheDocument();
  const observations = within(bathroom).getByRole("list", { name: "Bathroom observations" });
  expect(within(observations).getByText("Dripping tap")).toBeInTheDocument();
  expect(within(observations).getByText("Needs follow-up")).toBeInTheDocument();
  const meters = screen.getByRole("region", { name: "Meter readings" });
  expect(within(meters).getByRole("row", { name: /Electricity Main E123 012345.6 kWh/ })).toBeInTheDocument();
  expect(screen.getByRole("region", { name: "Acknowledgements" })).toHaveTextContent("Olivia Bennett (Landlord), 22 Jan 2027");
  expect(screen.getByRole("button", { name: "Print" })).toBeInTheDocument();
});

test("the managing side shares a version only after confirming", async () => {
  signIn("agency_staff");
  let shared = 0;
  reportServer(undefined, reportFixture({ can_share: true }));
  server.use(
    http.post("*/api/v1/inspections/:id/reports/:version/share", () => {
      shared += 1;
      return HttpResponse.json(reportFixture({ shared_with_tenants_at: "2027-01-22T09:00:00Z" }));
    }),
  );
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1/reports/1" });
  await user.click(await screen.findByRole("button", { name: "Share with the tenants" }));
  const dialog = screen.getByRole("dialog", { name: "Share with the tenants" });
  expect(dialog).toHaveTextContent("The tenants will be able to read this version. This cannot be undone.");
  expect(shared).toBe(0);
  await user.click(within(dialog).getByRole("button", { name: "Share version 1" }));
  await vi.waitFor(() => expect(shared).toBe(1));
});

test("a tenant acknowledges without agreeing and comments on the version", async () => {
  signIn("tenant");
  const comments: unknown[] = [];
  let acknowledged = 0;
  reportServer(inspectionFixture({ level: "tenant", status: "completed", latest_version: 1, can_comment: true }), reportFixture({ can_acknowledge: true }));
  server.use(
    http.post("*/api/v1/inspections/:id/reports/:version/acknowledge", () => {
      acknowledged += 1;
      return HttpResponse.json({ acknowledged_at: "2027-01-22T09:00:00Z" });
    }),
    http.post("*/api/v1/inspections/:id/comments", async ({ request }) => {
      comments.push(await request.json());
      return HttpResponse.json({}, { status: 201 });
    }),
  );
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1/reports/1" });
  const box = await screen.findByRole("region", { name: "I have read this report" });
  expect(box).toHaveTextContent("Acknowledging means you have read the report. It does not mean you agree with it.");
  await user.click(within(box).getByRole("button", { name: "Acknowledge" }));
  await vi.waitFor(() => expect(acknowledged).toBe(1));
  expect(screen.queryByRole("region", { name: "Acknowledgements" })).toBeNull();
  await user.type(screen.getByLabelText(/Add a comment about this report/), "The tap was already reported");
  await user.click(screen.getByRole("button", { name: "Post comment" }));
  await vi.waitFor(() => expect(comments).toEqual([expect.objectContaining({ body: "The tap was already reported", report_version: 1 })]));
});

test("a removed report says so instead of showing content", async () => {
  signIn("landlord");
  reportServer(inspectionFixture({ level: "landlord", status: "completed", latest_version: 1, can_comment: false }), reportFixture({ purged: true, my_acknowledgement: "2027-01-22T09:00:00Z" }));
  renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1/reports/1" });
  expect(await screen.findByText("The content of this report was removed under the retention policy.")).toBeInTheDocument();
  expect(screen.queryByRole("region", { name: "Bathroom" })).toBeNull();
  expect(screen.getByRole("status")).toHaveTextContent("You acknowledged this version on 22 Jan 2027");
});

test("home shows inspection counts that link to the tabs", async () => {
  signIn("agency_staff");
  server.use(
    http.get("*/api/v1/inspections/summary", () =>
      HttpResponse.json({ upcoming: 3, overdue: 1, awaiting_report: 2, requests: 1, awaiting_acknowledgement: null, replies_outstanding: null }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/home" });
  const card = await screen.findByRole("region", { name: "Inspections" });
  const counts = await within(card).findByRole("list", { name: "Inspection counts" });
  expect(within(counts).getAllByRole("link").map((a) => [a.textContent, a.getAttribute("href")])).toEqual([
    ["Upcoming: 3", "/inspections"],
    ["Overdue: 1", "/inspections?tab=overdue"],
    ["Awaiting report: 2", "/inspections?tab=awaiting_report"],
    ["Requests: 1", "/inspections?tab=requests"],
  ]);
});

test("a tenant's home shows the next proposed visit and reports to read", async () => {
  signIn("tenant");
  server.use(
    http.get("*/api/v1/inspections/summary", () =>
      HttpResponse.json({ upcoming: 1, overdue: null, awaiting_report: null, requests: null, awaiting_acknowledgement: 1, replies_outstanding: 1 }),
    ),
    http.get("*/api/v1/inspections", () => HttpResponse.json({ items: [inspectionItemFixture()], next_cursor: null })),
  );
  renderWithProviders(<AppRoutes />, { route: "/home" });
  const card = await screen.findByRole("region", { name: "Inspections" });
  expect(await within(card).findByRole("link", { name: /Next proposed visit: 20 Jan 2027, 10:00 to 12:00/ })).toHaveTextContent("Reply needed");
  expect(within(card).getByText("Reports to read: 1")).toBeInTheDocument();
});

test("the property card shows the plan, and the managing side changes it", async () => {
  signIn("agency_staff");
  const saved: unknown[] = [];
  server.use(
    http.get("*/api/v1/properties/p-riverside", () => HttpResponse.json(propertyFixture())),
    http.get("*/api/v1/properties/:id/inspection-plan", () =>
      HttpResponse.json({ property_id: "p-riverside", interval_months: 6, starts_on: "2026-06-01", next_due_on: "2027-06-01", overdue: false }),
    ),
    http.put("*/api/v1/properties/:id/inspection-plan", async ({ request }) => {
      saved.push(await request.json());
      return HttpResponse.json({ property_id: "p-riverside", interval_months: 3, starts_on: "2027-02-01", next_due_on: "2027-02-01", overdue: false });
    }),
    http.get("*/api/v1/inspections", () =>
      HttpResponse.json({ items: [inspectionItemFixture(), inspectionItemFixture({ id: "ins-0", reference: "INS-00000", status: "completed", latest_version: 1 })], next_cursor: null }),
    ),
  );
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  const card = await screen.findByRole("region", { name: "Inspections" });
  expect(await within(card).findByText(/Every 6 months, next due 01 Jun 2027/)).toBeInTheDocument();
  expect(await within(card).findByText("Next visit: 20 Jan 2027, 10:00 to 12:00")).toBeInTheDocument();
  expect(within(card).getByRole("link", { name: "Latest report: INS-00000, version 1" })).toHaveAttribute("href", "/inspections/ins-0/reports/1");
  expect(within(card).getByRole("link", { name: "Schedule an inspection" })).toHaveAttribute("href", "/inspections/new?property=p-riverside");
  await user.click(within(card).getByRole("button", { name: "Change inspection plan" }));
  const dialog = screen.getByRole("dialog", { name: "Regular inspections" });
  await user.selectOptions(within(dialog).getByLabelText("How often?"), "3");
  await user.clear(within(dialog).getByLabelText(/First due on/));
  await user.click(within(dialog).getByRole("button", { name: "Save" }));
  expect(within(dialog).getByText("Choose when the first inspection is due")).toBeInTheDocument();
  await user.type(within(dialog).getByLabelText(/First due on/), "2027-02-01");
  await user.click(within(dialog).getByRole("button", { name: "Save" }));
  await vi.waitFor(() => expect(saved).toEqual([{ interval_months: 3, starts_on: "2027-02-01" }]));
});

test("landlords see the plan without a change button and may request an inspection", async () => {
  signIn("landlord");
  server.use(http.get("*/api/v1/properties/p-riverside", () => HttpResponse.json(propertyFixture({ can_manage: false }))));
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  const card = await screen.findByRole("region", { name: "Inspections" });
  expect(await within(card).findByText("No regular inspections")).toBeInTheDocument();
  expect(within(card).queryByRole("button", { name: "Change inspection plan" })).toBeNull();
  expect(within(card).getByRole("link", { name: "Request an inspection" })).toBeInTheDocument();
});

test("the tenancy card lists check-in and check-out first", async () => {
  signIn("agency_staff");
  server.use(
    http.get("*/api/v1/tenancies/t-riverside", () => HttpResponse.json(tenancyFixture({ status: "active" }))),
    http.get("*/api/v1/inspections", () =>
      HttpResponse.json({ items: [inspectionItemFixture({ purpose: "check_in", status: "completed", planned_on: "2026-12-01", latest_version: 1 })], next_cursor: null }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  const card = await screen.findByRole("region", { name: "Inspections" });
  const moves = await within(card).findByRole("list", { name: "Check-in and check-out" });
  expect(within(moves).getAllByRole("listitem").map((li) => li.textContent)).toEqual(["Check-in: completed 01 Dec 2026", "Check-out: not recorded"]);
  expect(within(card).getByRole("link", { name: "Schedule an inspection" })).toHaveAttribute("href", "/inspections/new?property=p-riverside&tenancy=t-riverside");
});

test("My tenancy shows the proposed visit with the reply and the shared reports", async () => {
  signIn("tenant");
  server.use(
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: TENANCY_LIST, next_cursor: null })),
    http.get("*/api/v1/tenancies/t-riverside", () => HttpResponse.json(tenancyFixture({ status: "active" }))),
    http.get("*/api/v1/inspections", () =>
      HttpResponse.json({
        items: [
          inspectionItemFixture({ tenant_response: "suits" }),
          inspectionItemFixture({ id: "ins-0", reference: "INS-00000", purpose: "check_in", status: "completed", latest_version: 1, bucket_flags: [] }),
        ],
        next_cursor: null,
      }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancy" });
  const card = await screen.findByRole("region", { name: "Inspections" });
  expect(await within(card).findByRole("link", { name: /Proposed visit: 20 Jan 2027, 10:00 to 12:00 · You replied: / })).toHaveAttribute("href", "/inspections/ins-1");
  expect(within(card).getByRole("link", { name: "INS-00000 report, version 1" })).toHaveAttribute("href", "/inspections/ins-0/reports/1");
});

test("the profile has an email switch for inspections", async () => {
  signIn("landlord");
  const saved: unknown[] = [];
  server.use(
    http.put("*/api/v1/me/notification-preferences", async ({ request }) => {
      saved.push(await request.json());
      return HttpResponse.json({ categories: [{ category: "inspections", email_enabled: false }] });
    }),
  );
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/profile" });
  await user.click(await screen.findByRole("checkbox", { name: "Email me about inspections" }));
  await vi.waitFor(() => expect(saved).toEqual([{ categories: [{ category: "inspections", email_enabled: false }] }]));
});
