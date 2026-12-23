import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { meFixture, OPERATOR_OVERVIEW, operatorMe, type Schemas } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

/** An operator of the marketplace alone: no workspaces, accounts, activity or operators. */
const MARKETPLACE_ONLY = ["marketplace.listings.moderate", "marketplace.listings.view", "marketplace.reports.view"];

const LISTING: Schemas["OperatorListingOut"] = {
  slug: "k3J9xQ2mP0aZ",
  headline: "Bright two-bed flat near the park",
  description: "A bright flat.",
  area_label: "Headingley",
  town: "Leeds",
  postcode_district: "LS6",
  property_type: "flat",
  bedrooms: 2,
  bathrooms: 1,
  furnishing: "furnished",
  rent_pence: 145000,
  rent_frequency: "monthly",
  rent_pcm_pence: 145000,
  deposit_pence: null,
  available_from: "2027-01-15",
  accepting_applications: true,
  published_at: "2026-12-10T09:00:00Z",
  advertiser_label: "Prime Property Management",
  photos: [],
  apply_path: "/apply/k3J9xQ2mP0aZ",
  hidden_at: null,
  hidden_reason: null,
};

function detail(overrides: Partial<Schemas["OperatorListingDetailOut"]> = {}): Schemas["OperatorListingDetailOut"] {
  return {
    slug: LISTING.slug,
    listing: LISTING,
    moderation: null,
    open_reports: [
      { id: "r1", reason: "scam", note: "Asked for money first", contact_email: "reporter@example.test", created_at: "2026-12-15T09:00:00Z" },
    ],
    ...overrides,
  };
}

test("an operator of the marketplace alone lands on the reports queue, with only its menu", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(operatorMe(false, MARKETPLACE_ONLY))),
    http.get("*/api/v1/operator/reports", () =>
      HttpResponse.json({
        items: [
          { slug: LISTING.slug, headline: LISTING.headline, town: "Leeds", on_marketplace: true, hidden: false, open_reports: 3, reasons: { misleading: 1, scam: 2 }, latest_report_at: "2026-12-15T09:00:00Z" },
          { slug: "gonegonegone", headline: null, town: null, on_marketplace: false, hidden: false, open_reports: 1, reasons: { other: 1 }, latest_report_at: "2026-12-14T09:00:00Z" },
        ],
        page: 1,
        total: 2,
        total_pages: 1,
      }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/" });
  expect(await screen.findByRole("heading", { level: 1, name: "Reports" })).toBeInTheDocument();
  const nav = screen.getByRole("navigation", { name: "Operator" });
  expect(within(nav).getAllByRole("link").map((l) => l.textContent)).toEqual(["Reports", "Listings"]);
  expect(screen.getByText("3 open reports: Misleading information (1), Suspected scam (2)")).toBeInTheDocument();
  expect(screen.getByText("Live")).toBeInTheDocument();
  expect(screen.getByText("No longer on the marketplace")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: /Bright two-bed flat near the park/ })).toHaveAttribute("href", `/operator/listings/${LISTING.slug}`);
  expect(screen.queryByRole("navigation", { name: "Main" })).toBeNull(); // no agency menu at all
});

test("people who are not operators never see the operator area", async () => {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("agency_admin"))));
  renderWithProviders(<AppRoutes />, { route: "/operator/reports" });
  expect(await screen.findByRole("heading", { name: "Page not found" })).toBeInTheDocument();
});

test("an operator with a membership reaches the console from Profile", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(operatorMe(true))),
    http.get("*/api/v1/operator/overview", () => HttpResponse.json(OPERATOR_OVERVIEW)),
  );
  renderWithProviders(<AppRoutes />, { route: "/profile" });
  const row = await screen.findByRole("button", { name: /Operator console/ });
  expect(row).toHaveTextContent("Agencies, reports and listings on the platform");
  await userEvent.click(row);
  expect(await screen.findByRole("heading", { name: "Overview", level: 1 })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Back to the app" })).toHaveAttribute("href", "/home");
});

test("an operator of the marketplace alone goes from Profile to the reports queue", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(operatorMe(true, MARKETPLACE_ONLY))),
    http.get("*/api/v1/operator/reports", () => HttpResponse.json({ items: [], page: 1, total: 0, total_pages: 1 })),
  );
  renderWithProviders(<AppRoutes />, { route: "/profile" });
  await userEvent.click(await screen.findByRole("button", { name: /Operator console/ }));
  expect(await screen.findByText("No open reports")).toBeInTheDocument();
});

test("take down needs a reason and a note, then shows the take-down", async () => {
  let body: unknown = null;
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(operatorMe())),
    http.get(`*/api/v1/operator/listings/${LISTING.slug}`, () => HttpResponse.json(detail())),
    http.post(`*/api/v1/operator/listings/${LISTING.slug}/take-down`, async ({ request }) => {
      body = await request.json();
      return HttpResponse.json(
        detail({
          listing: { ...LISTING, hidden_at: "2026-12-16T10:00:00Z", hidden_reason: "misleading" },
          moderation: { reason: "misleading", note: "Rent does not match", hidden_at: "2026-12-16T10:00:00Z" },
          open_reports: [],
        }),
      );
    }),
    http.get("*/api/v1/operator/reports", () => HttpResponse.json({ items: [], page: 1, total: 0, total_pages: 1 })),
  );
  renderWithProviders(<AppRoutes />, { route: `/operator/listings/${LISTING.slug}` });
  expect(await screen.findByRole("heading", { level: 1, name: LISTING.headline })).toBeInTheDocument();
  expect(screen.getByText("Asked for money first")).toBeInTheDocument();
  expect(screen.getByText("Reply to reporter@example.test")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Take down" }));
  const dialog = screen.getByRole("dialog", { name: "Take down this listing?" });
  const confirm = within(dialog).getByRole("button", { name: "Take down" });
  expect(confirm).toBeDisabled();
  await userEvent.selectOptions(within(dialog).getByLabelText("Reason"), "misleading");
  await userEvent.type(within(dialog).getByLabelText("Note for the record"), "Rent does not match");
  await userEvent.click(confirm);
  expect(await screen.findByRole("status")).toHaveTextContent("Listing taken down");
  expect(body).toEqual({ reason: "misleading", note: "Rent does not match" });
  expect(screen.getByText("Taken down")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Restore" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Take down" })).toBeNull();
});

test("restore and dismiss", async () => {
  const calls: string[] = [];
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(operatorMe())),
    http.get(`*/api/v1/operator/listings/${LISTING.slug}`, () =>
      HttpResponse.json(detail({ moderation: { reason: "scam", note: "Fake", hidden_at: "2026-12-16T10:00:00Z" }, open_reports: [] })),
    ),
    http.post(`*/api/v1/operator/listings/${LISTING.slug}/restore`, async ({ request }) => {
      calls.push(JSON.stringify(await request.json()));
      return HttpResponse.json(detail({ moderation: null }));
    }),
    http.post(`*/api/v1/operator/listings/${LISTING.slug}/dismiss`, () => {
      calls.push("dismiss");
      return HttpResponse.json(detail({ open_reports: [] }));
    }),
    http.get("*/api/v1/operator/reports", () => HttpResponse.json({ items: [], page: 1, total: 0, total_pages: 1 })),
  );
  renderWithProviders(<AppRoutes />, { route: `/operator/listings/${LISTING.slug}` });
  await userEvent.click(await screen.findByRole("button", { name: "Restore" }));
  const dialog = screen.getByRole("dialog", { name: "Restore this listing?" });
  await userEvent.type(within(dialog).getByLabelText("Note for the record"), "Checked with the agency");
  await userEvent.click(within(dialog).getByRole("button", { name: "Restore" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Listing restored");
  await userEvent.click(screen.getByRole("button", { name: "Dismiss reports" }));
  await userEvent.click(within(screen.getByRole("dialog", { name: "Dismiss these reports?" })).getByRole("button", { name: "Dismiss reports" }));
  expect(await screen.findByText("Reports dismissed")).toBeInTheDocument();
  expect(calls).toEqual([JSON.stringify({ note: "Checked with the agency" }), "dismiss"]);
});

test("listing lookup finds published and taken-down listings", async () => {
  let asked = "";
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(operatorMe())),
    http.get("*/api/v1/operator/listings", ({ request }) => {
      asked = new URL(request.url).searchParams.get("q") ?? "";
      return HttpResponse.json([LISTING, { ...LISTING, slug: "hiddenhidden", hidden_at: "2026-12-16T10:00:00Z", hidden_reason: "offensive" }]);
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/operator/listings" });
  await userEvent.type(await screen.findByLabelText("Listing code or headline"), "flat");
  await userEvent.click(screen.getByRole("button", { name: "Search" }));
  expect(await screen.findByText("Taken down: Offensive content")).toBeInTheDocument();
  expect(asked).toBe("flat");
  expect(screen.getAllByRole("link", { name: /Bright two-bed flat/ })).toHaveLength(2);
});

test("a listing that has left the marketplace shows its record and reports", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(operatorMe())),
    http.get(`*/api/v1/operator/listings/${LISTING.slug}`, () =>
      HttpResponse.json(detail({ listing: null, moderation: { reason: "scam", note: "Fake", hidden_at: "2026-12-16T10:00:00Z" } })),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: `/operator/listings/${LISTING.slug}` });
  expect(await screen.findByRole("heading", { level: 1, name: LISTING.slug })).toBeInTheDocument();
  expect(screen.getByText("This listing is no longer on the marketplace.")).toBeInTheDocument();
  expect(screen.getByText("Fake")).toBeInTheDocument();
  expect(screen.getByText("Asked for money first")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Take down" })).toBeNull();
  expect(screen.getByRole("button", { name: "Restore" })).toBeInTheDocument();
});

test("an action that leaves the listing off the marketplace still renders", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(operatorMe())),
    http.get(`*/api/v1/operator/listings/${LISTING.slug}`, () => HttpResponse.json(detail())),
    http.post(`*/api/v1/operator/listings/${LISTING.slug}/dismiss`, () => HttpResponse.json(detail({ listing: null, open_reports: [] }))),
    http.get("*/api/v1/operator/reports", () => HttpResponse.json({ items: [], page: 1, total: 0, total_pages: 1 })),
  );
  renderWithProviders(<AppRoutes />, { route: `/operator/listings/${LISTING.slug}` });
  await userEvent.click(await screen.findByRole("button", { name: "Dismiss reports" }));
  await userEvent.click(within(screen.getByRole("dialog", { name: "Dismiss these reports?" })).getByRole("button", { name: "Dismiss reports" }));
  expect(await screen.findByText("Reports dismissed")).toBeInTheDocument();
  expect(screen.getByText("This listing is no longer on the marketplace.")).toBeInTheDocument();
  expect(screen.getByText("No open reports.")).toBeInTheDocument();
});
