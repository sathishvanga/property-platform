import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { agreementFixture, agreementListItem, meFixture, propertyFixture, TENANCY_LIST, tenancyFixture } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";
import { activityLink, CATEGORY_OPTIONS } from "./links";
import type { ActivityItem } from "./queries";

const BANNED = /compliant|\bvalid\b|\blegal\b|statutory|lawful|deadline|\u2014|\u2013/i;

function item(overrides: Partial<ActivityItem> = {}): ActivityItem {
  return {
    id: "rent:1:payment",
    occurred_at: "2026-12-20T10:00:00Z",
    category: "rent",
    text: "Payment of £850.00 recorded",
    property_id: "p-riverside",
    property_label: "24 Riverside Apartments",
    tenancy_id: "t-riverside",
    link_kind: "rent",
    link_id: "t-riverside",
    ...overrides,
  };
}

const ISSUE = item({
  id: "issue:2",
  occurred_at: "2026-12-19T09:00:00Z",
  category: "issues",
  text: "Issue ISS-00012 reported",
  link_kind: "issue",
  link_id: "i-12",
});

function as(role: Parameters<typeof meFixture>[0]) {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))));
}

test("the Activity page lists lines with UK dates, links, filters and Load more", async () => {
  as("agency_admin");
  const seen: URLSearchParams[] = [];
  server.use(
    http.get("*/api/v1/activity", ({ request }) => {
      const q = new URL(request.url).searchParams;
      seen.push(q);
      if (q.get("cursor") === "next") return HttpResponse.json({ items: [ISSUE], next_cursor: null });
      if (q.get("date_from")) return HttpResponse.json({ items: [], next_cursor: null });
      if (q.get("category") === "issues") return HttpResponse.json({ items: [ISSUE], next_cursor: null });
      return HttpResponse.json({ items: [item()], next_cursor: "next" });
    }),
  );
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/activity" });
  expect(await screen.findByRole("heading", { level: 1, name: "Activity" })).toBeInTheDocument();
  expect(screen.queryByText("Coming soon")).not.toBeInTheDocument();
  expect(await screen.findByText("Payment of £850.00 recorded")).toBeInTheDocument();
  expect(screen.getByText("20 Dec 2026 · 24 Riverside Apartments")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Open: Payment of £850.00 recorded" })).toHaveAttribute("href", "/tenancies/t-riverside/rent");

  await user.click(screen.getByRole("button", { name: "Load more" }));
  expect(await screen.findByRole("link", { name: "Open: Issue ISS-00012 reported" })).toHaveAttribute("href", "/issues/i-12");
  expect(screen.queryByRole("button", { name: "Load more" })).not.toBeInTheDocument();

  await user.selectOptions(screen.getByLabelText("Type"), "issues");
  await waitFor(() => expect(seen.some((q) => q.get("category") === "issues")).toBe(true));
  await waitFor(() => expect(screen.queryByText("Payment of £850.00 recorded")).not.toBeInTheDocument());
  expect(screen.getByText("Issue ISS-00012 reported")).toBeInTheDocument();

  fireEvent.change(screen.getByLabelText("From"), { target: { value: "2026-12-21" } });
  expect(await screen.findByText("Nothing matches these filters.")).toBeInTheDocument();
  expect(seen.some((q) => q.get("date_from") === "2026-12-21" && q.get("category") === "issues")).toBe(true);

  fireEvent.change(screen.getByLabelText("To"), { target: { value: "2026-12-01" } });
  expect(await screen.findByText("The start date must be on or before the end date")).toBeInTheDocument();
});

test("an empty feed says so", async () => {
  as("landlord");
  renderWithProviders(<AppRoutes />, { route: "/activity" });
  expect(await screen.findByText("No activity yet.")).toBeInTheDocument();
});

test("Home shows Recent activity for the managing side and landlords, not tenants", async () => {
  server.use(http.get("*/api/v1/activity", () => HttpResponse.json({ items: [item(), ISSUE], next_cursor: "more" })));
  for (const role of ["agency_staff", "owner_landlord", "landlord"] as const) {
    as(role);
    const { unmount } = renderWithProviders(<AppRoutes />, { route: "/home" });
    const card = await screen.findByRole("region", { name: "Recent activity" });
    expect(await within(card).findByText("Issue ISS-00012 reported")).toBeInTheDocument();
    expect(within(card).getByRole("link", { name: "See all activity" })).toHaveAttribute("href", "/activity");
    expect(within(card).queryByRole("button", { name: "Load more" })).not.toBeInTheDocument();
    unmount();
  }
  as("tenant");
  renderWithProviders(<AppRoutes />, { route: "/home" });
  await screen.findByRole("heading", { level: 1 });
  expect(screen.queryByRole("region", { name: "Recent activity" })).not.toBeInTheDocument();
});

test("the property page shows that property's timeline", async () => {
  as("agency_admin");
  let scope: string | null = null;
  server.use(
    http.get("*/api/v1/properties/p-riverside", () => HttpResponse.json(propertyFixture())),
    http.get("*/api/v1/activity", ({ request }) => {
      scope = new URL(request.url).searchParams.get("property_id");
      return HttpResponse.json({ items: [ISSUE], next_cursor: null });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside?section=activity" });
  const card = await screen.findByRole("region", { name: "Activity" });
  expect(await within(card).findByText("Issue ISS-00012 reported")).toBeInTheDocument();
  expect(within(card).getByText("19 Dec 2026")).toBeInTheDocument();
  expect(scope).toBe("p-riverside");
});

test("the tenant's My tenancy timeline links to their own pages", async () => {
  as("tenant");
  let scope: string | null = null;
  server.use(
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: TENANCY_LIST, next_cursor: null })),
    http.get("*/api/v1/tenancies/t-riverside", () => HttpResponse.json(tenancyFixture({ can_manage: false }))),
    http.get("*/api/v1/activity", ({ request }) => {
      scope = new URL(request.url).searchParams.get("tenancy_id");
      return HttpResponse.json({
        items: [item(), item({ id: "tenancy:1:activated", category: "tenancy", text: "Tenancy started on 01 Dec 2026", link_kind: "tenancy" })],
        next_cursor: null,
      });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancy?section=activity" });
  const card = await screen.findByRole("region", { name: "Activity" });
  expect(await within(card).findByRole("link", { name: "Open: Payment of £850.00 recorded" })).toHaveAttribute("href", "/payments?tenancy=t-riverside");
  expect(within(card).getByRole("link", { name: "Open: Tenancy started on 01 Dec 2026" })).toHaveAttribute("href", "/tenancy?tenancy=t-riverside");
  expect(scope).toBe("t-riverside");
  expect(card.textContent ?? "").not.toMatch(BANNED);
});

test("a deposit line opens the page that has the Deposit card", async () => {
  const deposit = item({ id: "deposit:1", text: "Deposit recorded", link_kind: "tenancy" });
  server.use(
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: TENANCY_LIST, next_cursor: null })),
    http.get("*/api/v1/tenancies/t-riverside", () => HttpResponse.json(tenancyFixture({ can_manage: false }))),
    http.get("*/api/v1/activity", () => HttpResponse.json({ items: [deposit], next_cursor: null })),
  );
  as("landlord");
  const { unmount } = renderWithProviders(<AppRoutes />, { route: "/activity" });
  expect(await screen.findByRole("link", { name: "Open: Deposit recorded" })).toHaveAttribute("href", "/tenancies/t-riverside");
  unmount();
  as("tenant");
  renderWithProviders(<AppRoutes />, { route: "/tenancy?section=activity" });
  const card = await screen.findByRole("region", { name: "Activity" });
  expect(await within(card).findByRole("link", { name: "Open: Deposit recorded" })).toHaveAttribute("href", "/tenancy?tenancy=t-riverside");
});

test("a tenant's line opens its own tenancy, and has no link when they have no page for it", async () => {
  as("tenant");
  const first = TENANCY_LIST[0];
  const ended = { ...first, id: "t-old", status: "ended" as const, ended_on: "2026-11-30", property_address: "9 Old Road, Leeds LS1 1AA" };
  const draft = { ...first, id: "t-draft", status: "draft" as const };
  const line = (id: string, text: string, tenancy: string, link_kind: ActivityItem["link_kind"] = "tenancy") =>
    item({ id, text, tenancy_id: tenancy, link_id: tenancy, link_kind, category: link_kind === "rent" ? "rent" : "tenancy" });
  server.use(
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: [first, ended, draft], next_cursor: null })),
    http.get("*/api/v1/tenancies/:id", ({ params }) => HttpResponse.json(tenancyFixture({ id: String(params.id), can_manage: false }))),
    http.get("*/api/v1/activity", ({ request }) => {
      if (new URL(request.url).searchParams.get("tenancy_id")) return HttpResponse.json({ items: [], next_cursor: null });
      return HttpResponse.json({
        items: [
          line("tenancy:old:ended", "Tenancy ended on 30 Nov 2026", "t-old"),
          line("rent:old:payment", "Payment of £700.00 recorded", "t-old", "rent"),
          line("tenancy:draft:created", "Tenancy drafted, starting 01 Jan 2027", "t-draft"),
          line("deposit:gone", "Deposit recorded", "t-cancelled"),
          line("rent:gone:payment", "Payment of £1.00 recorded", "t-cancelled", "rent"),
        ],
        next_cursor: null,
      });
    }),
  );
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/activity" });
  expect(await screen.findByRole("link", { name: "Open: Tenancy ended on 30 Nov 2026" })).toHaveAttribute("href", "/tenancy?tenancy=t-old");
  expect(screen.getByRole("link", { name: "Open: Payment of £700.00 recorded" })).toHaveAttribute("href", "/payments?tenancy=t-old");
  // A draft or cancelled tenancy is not on My tenancy or Payments: the line stays, as plain text.
  for (const text of ["Tenancy drafted, starting 01 Jan 2027", "Deposit recorded", "Payment of £1.00 recorded"]) {
    expect(screen.getByText(text)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: `Open: ${text}` })).not.toBeInTheDocument();
  }
  await user.click(screen.getByRole("link", { name: "Open: Tenancy ended on 30 Nov 2026" }));
  expect(await screen.findByLabelText("Tenancy")).toHaveValue("t-old");
});

test("a tenant's agreement line opens that agreement: on My tenancy, or in the full Agreements list", async () => {
  as("tenant");
  const agreement = (tenancy: string, text: string) =>
    item({ id: `agreement:${tenancy}`, category: "agreements", text, tenancy_id: tenancy, link_kind: "agreement", link_id: `ag-${tenancy}` });
  const asked: (string | null)[] = [];
  server.use(
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: TENANCY_LIST, next_cursor: null })),
    http.get("*/api/v1/tenancies/t-riverside", () => HttpResponse.json(tenancyFixture({ can_manage: false }))),
    http.get("*/api/v1/tenancies/:id/agreement", ({ params }) =>
      HttpResponse.json(
        agreementFixture({ id: `ag-${String(params.id)}`, tenancy_id: String(params.id), status: params.id === "t-riverside" ? "completed" : "cancelled" }),
      ),
    ),
    http.get("*/api/v1/agreements", ({ request }) => {
      asked.push(new URL(request.url).searchParams.get("include_closed"));
      return HttpResponse.json({
        items: [
          agreementListItem({ status: "completed" }),
          agreementListItem({ id: "ag-t-gone", tenancy_id: "t-gone", status: "cancelled", property_address: "9 Old Road, Leeds LS1 1AA" }),
        ],
        next_cursor: null,
      });
    }),
    http.get("*/api/v1/activity", ({ request }) => {
      if (new URL(request.url).searchParams.get("tenancy_id")) return HttpResponse.json({ items: [], next_cursor: null });
      return HttpResponse.json({ items: [agreement("t-riverside", "Agreement completed"), agreement("t-gone", "Agreement cancelled")], next_cursor: null });
    }),
  );
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/activity" });
  // The tenancy is on My tenancy, whose "Your agreement" card shows that one agreement.
  expect(await screen.findByRole("link", { name: "Open: Agreement completed" })).toHaveAttribute("href", "/tenancy?tenancy=t-riverside");
  // A cancelled draft is not: the Agreements page lists every agreement of theirs, closed ones too.
  const cancelled = screen.getByRole("link", { name: "Open: Agreement cancelled" });
  expect(cancelled).toHaveAttribute("href", "/agreements");
  await user.click(cancelled);
  const section = await screen.findByRole("region", { name: "9 Old Road, Leeds LS1 1AA" });
  expect(await within(section).findByText("This agreement was cancelled. The agent or landlord will tell you what happens next.")).toBeInTheDocument();
  expect(asked).toEqual(["true"]);
});

test("My tenancy opens the tenancy named by ?tenancy= when the tenant is on it", async () => {
  as("tenant");
  const first = TENANCY_LIST[0];
  const two = [first, { ...first, id: "t-second", property_address: "2 Second Street, Leeds LS1 1AA" }];
  server.use(
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: two, next_cursor: null })),
    http.get("*/api/v1/tenancies/:id", ({ params }) => HttpResponse.json(tenancyFixture({ id: String(params.id), can_manage: false }))),
  );
  const { unmount } = renderWithProviders(<AppRoutes />, { route: "/tenancy?tenancy=t-second" });
  expect(await screen.findByLabelText("Tenancy")).toHaveValue("t-second");
  unmount();
  renderWithProviders(<AppRoutes />, { route: "/tenancy?tenancy=t-not-mine" });
  expect(await screen.findByLabelText("Tenancy")).toHaveValue("t-riverside");
});

test("the tenancy page shows that tenancy's timeline", async () => {
  as("agency_admin");
  let scope: string | null = null;
  server.use(
    http.get("*/api/v1/tenancies/t-riverside", () => HttpResponse.json(tenancyFixture())),
    http.get("*/api/v1/activity", ({ request }) => {
      scope = new URL(request.url).searchParams.get("tenancy_id");
      return HttpResponse.json({ items: [item()], next_cursor: null });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=activity" });
  const card = await screen.findByRole("region", { name: "Activity" });
  expect(await within(card).findByText("Payment of £850.00 recorded")).toBeInTheDocument();
  expect(scope).toBe("t-riverside");
});

function countActivity() {
  const calls = { n: 0 };
  server.use(
    http.get("*/api/v1/activity", () => {
      calls.n += 1;
      return HttpResponse.json({ items: [item()], next_cursor: null });
    }),
  );
  return calls;
}

test("saving on the tenancy page refreshes its timeline", async () => {
  as("agency_admin");
  const calls = countActivity();
  server.use(
    http.get("*/api/v1/tenancies/t-riverside", () => HttpResponse.json(tenancyFixture())),
    http.patch("*/api/v1/tenancies/t-riverside", () => HttpResponse.json(tenancyFixture({ notice_period_days: 60 }))),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=activity" });
  const card = await screen.findByRole("region", { name: "Activity" });
  await within(card).findByText("Payment of £850.00 recorded");
  const before = calls.n;
  await userEvent.click(within(screen.getByRole("navigation", { name: "Tenancy sections" })).getByRole("link", { name: "Overview" }));
  const notice = await screen.findByLabelText("Notice period (days)");
  await userEvent.clear(notice);
  await userEvent.type(notice, "60");
  await userEvent.click(screen.getByRole("button", { name: "Save notice period" }));
  await screen.findByRole("status");
  await userEvent.click(within(screen.getByRole("navigation", { name: "Tenancy sections" })).getByRole("link", { name: "Messages and activity" }));
  await waitFor(() => expect(calls.n).toBeGreaterThan(before));
});

test("archiving a property marks every cached timeline stale", async () => {
  as("agency_admin");
  const calls = countActivity();
  server.use(
    http.get("*/api/v1/properties/p-riverside", () => HttpResponse.json(propertyFixture({ current_tenancy: null }))),
    http.post("*/api/v1/properties/p-riverside/archive", () => HttpResponse.json(propertyFixture({ archived_at: "2026-12-23T10:00:00Z" }))),
  );
  const { queryClient } = renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside?section=activity" });
  const card = await screen.findByRole("region", { name: "Activity" });
  await within(card).findByText("Payment of £850.00 recorded");
  // A timeline cached elsewhere (Home) goes stale too.
  queryClient.setQueryData(["activity", { limit: 5 }], { pages: [], pageParams: [] });
  const before = calls.n;
  await userEvent.click(screen.getByRole("button", { name: "Archive" }));
  await userEvent.click(await screen.findByRole("button", { name: "Archive property" }));
  await waitFor(() => expect(queryClient.getQueryState(["activity", { limit: 5 }])?.isInvalidated).toBe(true));
  await waitFor(() => expect(calls.n).toBeGreaterThan(before));
});

test("links per role and plain wording", () => {
  expect(activityLink({ link_kind: "agreement", link_id: "a", tenancy_id: "t" }, "tenant")).toBe("/agreements");
  for (const group of ["agency", "owner", "landlord"] as const) {
    expect(activityLink({ link_kind: "agreement", link_id: "a", tenancy_id: "t" }, group)).toBe("/tenancies/t?section=documents");
    expect(activityLink({ link_kind: "agreement", link_id: "a", tenancy_id: null }, group)).toBe("/agreements");
  }
  expect(activityLink({ link_kind: "inspection", link_id: "x", tenancy_id: null }, "landlord")).toBe("/inspections/x");
  expect(activityLink({ link_kind: "tenancy", link_id: "t", tenancy_id: "t" }, "owner")).toBe("/tenancies/t");
  const mine = new Set(["t"]);
  expect(activityLink({ link_kind: "rent", link_id: "t", tenancy_id: "t" }, "tenant", mine)).toBe("/payments?tenancy=t");
  expect(activityLink({ link_kind: "tenancy", link_id: "t", tenancy_id: "t" }, "tenant", mine)).toBe("/tenancy?tenancy=t");
  // No page of the tenant shows a tenancy that is not on My tenancy (a draft, a cancelled one), and
  // nothing is linked before their tenancies are known.
  for (const known of [mine, undefined]) {
    expect(activityLink({ link_kind: "rent", link_id: "x", tenancy_id: "x" }, "tenant", known)).toBeNull();
    expect(activityLink({ link_kind: "tenancy", link_id: "x", tenancy_id: "x" }, "tenant", known)).toBeNull();
  }
  expect(activityLink({ link_kind: "issue", link_id: "i", tenancy_id: "x" }, "tenant", mine)).toBe("/issues/i");
  expect(activityLink({ link_kind: "agreement", link_id: "a", tenancy_id: "t" }, "tenant", mine)).toBe("/tenancy?tenancy=t");
  expect(activityLink({ link_kind: "agreement", link_id: "a", tenancy_id: "x" }, "tenant", mine)).toBe("/agreements");
  expect(activityLink({ link_kind: "agreement", link_id: "a", tenancy_id: "t" }, "applicant", mine)).toBe("/agreements");
  expect(CATEGORY_OPTIONS.length).toBe(7);
  for (const { label } of CATEGORY_OPTIONS) {
    expect(label).not.toMatch(BANNED);
  }
});
