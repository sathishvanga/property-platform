import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import {
  TENANCY_LIST,
  complaintItemFixture,
  issueItemFixture,
  meFixture,
  personFixture,
  propertyFixture,
  tenancyFixture,
  type Role,
} from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

function signIn(role: Role) {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))));
}

const SUMMARY = { open_by_status: { submitted: 2, in_progress: 1 }, open_by_priority: { normal: 2, urgent: 1 }, unassigned: 2 };

test("the managing side's home shows open issue and complaint counts", async () => {
  signIn("agency_staff");
  server.use(
    http.get("*/api/v1/issues/summary", () => HttpResponse.json(SUMMARY)),
    http.get("*/api/v1/complaints/summary", () => HttpResponse.json({ open: 3, overdue: 1, escalated: 1 })),
  );
  renderWithProviders(<AppRoutes />, { route: "/home" });
  const issues = await screen.findByRole("region", { name: "Open issues" });
  expect(await within(issues).findByText("Submitted: 2")).toBeInTheDocument();
  expect(within(issues).getByText("In progress: 1")).toBeInTheDocument();
  expect(within(issues).getByText("Urgent: 1")).toBeInTheDocument();
  expect(within(issues).getByText("Unassigned: 2")).toBeInTheDocument();
  expect(within(issues).getByRole("link", { name: "View issues" })).toHaveAttribute("href", "/issues");
  const complaints = screen.getByRole("region", { name: "Open complaints" });
  expect(await within(complaints).findByText("Open: 3")).toBeInTheDocument();
  expect(within(complaints).getByText("Overdue: 1")).toBeInTheDocument();
  expect(within(complaints).getByText("Escalated: 1")).toBeInTheDocument();
});

test("a landlord's home shows counts without unassigned or escalated", async () => {
  signIn("landlord");
  server.use(
    http.get("*/api/v1/issues/summary", () => HttpResponse.json({ ...SUMMARY, unassigned: null })),
    http.get("*/api/v1/complaints/summary", () => HttpResponse.json({ open: 1, overdue: 0, escalated: 0 })),
  );
  renderWithProviders(<AppRoutes />, { route: "/home" });
  const issues = await screen.findByRole("region", { name: "Open issues" });
  expect(await within(issues).findByText("Submitted: 2")).toBeInTheDocument();
  expect(within(issues).queryByText(/Unassigned/)).toBeNull();
  const complaints = screen.getByRole("region", { name: "Open complaints" });
  expect(await within(complaints).findByText("Open: 1")).toBeInTheDocument();
  expect(within(complaints).queryByText(/Escalated/)).toBeNull();
});

test("a tenant's home shows their issues and, when they have any, their complaints", async () => {
  signIn("tenant");
  server.use(
    http.get("*/api/v1/issues", () => HttpResponse.json({ items: [issueItemFixture({ status: "under_review" })], next_cursor: null })),
    http.get("*/api/v1/complaints", () => HttpResponse.json({ items: [complaintItemFixture()], next_cursor: null })),
  );
  renderWithProviders(<AppRoutes />, { route: "/home" });
  const issues = await screen.findByRole("region", { name: "Your issues" });
  const row = await within(issues).findByRole("link", { name: /ISS-00001/ });
  expect(within(row).getByText("Under review")).toBeInTheDocument();
  expect(within(row).queryByText(/priority/)).toBeNull();
  expect(within(issues).getByRole("link", { name: "Report an issue" })).toHaveAttribute("href", "/issues/new");
  const complaints = await screen.findByRole("region", { name: "Your complaints" });
  expect(within(complaints).getByRole("link", { name: /CMP-00001/ })).toBeInTheDocument();
  expect(screen.queryByRole("region", { name: "Open issues" })).toBeNull();
});

test("a tenant without complaints sees no complaints card", async () => {
  signIn("tenant");
  renderWithProviders(<AppRoutes />, { route: "/home" });
  expect(await screen.findByText("You have no open issues.")).toBeInTheDocument();
  expect(screen.queryByRole("region", { name: "Your complaints" })).toBeNull();
});

test("the tenancy page lists its issues with a record link", async () => {
  signIn("agency_staff");
  const asked: string[] = [];
  server.use(
    http.get("*/api/v1/tenancies/t-riverside", () => HttpResponse.json(tenancyFixture({ status: "active" }))),
    http.get("*/api/v1/issues", ({ request }) => {
      asked.push(new URL(request.url).searchParams.get("tenancy_id") ?? "");
      return HttpResponse.json({ items: [issueItemFixture()], next_cursor: null });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=repairs" });
  const card = await screen.findByRole("region", { name: "Issues" });
  expect(await within(card).findByRole("link", { name: /ISS-00001/ })).toHaveAttribute("href", "/issues/i-leak");
  expect(within(card).getByRole("link", { name: "Record an issue" })).toHaveAttribute("href", expect.stringContaining("tenancy=t-riverside"));
  expect(asked).toContain("t-riverside");
});

test("the property page shows open issues before resolved ones", async () => {
  signIn("landlord");
  server.use(
    http.get("*/api/v1/properties/p-riverside", () => HttpResponse.json(propertyFixture({ can_manage: false }))),
    http.get("*/api/v1/issues", () =>
      HttpResponse.json({
        items: [issueItemFixture({ id: "i-old", reference: "ISS-00002", status: "resolved" }), issueItemFixture({ status: "in_progress" })],
        next_cursor: null,
      }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside?section=repairs" });
  const card = await screen.findByRole("region", { name: "Issues" });
  await within(card).findByRole("link", { name: /ISS-00002/ });
  expect(within(card).getAllByRole("link", { name: /ISS-/ }).map((a) => a.getAttribute("href"))).toEqual(["/issues/i-leak", "/issues/i-old"]);
  expect(within(card).queryByRole("link", { name: "Record an issue" })).toBeNull();
});

test("My tenancy shows the tenancy's issues and a report link", async () => {
  signIn("tenant");
  server.use(
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: TENANCY_LIST, next_cursor: null })),
    http.get("*/api/v1/tenancies/t-riverside", () => HttpResponse.json(tenancyFixture({ status: "active" }))),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancy?section=repairs" });
  const card = await screen.findByRole("region", { name: "Issues" });
  expect(within(card).getByRole("link", { name: "Report an issue" })).toHaveAttribute("href", "/issues/new?tenancy=t-riverside");
});

test("the profile has email switches for issues and complaints", async () => {
  signIn("tenant");
  const saved: unknown[] = [];
  server.use(
    http.put("*/api/v1/me/notification-preferences", async ({ request }) => {
      saved.push(await request.json());
      return HttpResponse.json({ categories: [{ category: "issues", email_enabled: false }] });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/profile" });
  const issues = await screen.findByRole("checkbox", { name: "Email me about issues" });
  expect(screen.getByRole("checkbox", { name: "Email me about complaints" })).toBeChecked();
  await userEvent.click(issues);
  await vi.waitFor(() => expect(saved).toEqual([{ categories: [{ category: "issues", email_enabled: false }] }]));
});

test("an open complaint is explained as an erasure blocker", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("agency_admin"))),
    http.get("*/api/v1/people/u-amelia", () => HttpResponse.json(personFixture({ can_erase: false, erase_blockers: ["open_complaint"] }))),
  );
  renderWithProviders(<AppRoutes />, { route: "/people/u-amelia" });
  const section = await screen.findByRole("region", { name: "Personal data" });
  expect(within(section).getByText("They have an open complaint. Close it first.")).toBeInTheDocument();
});
