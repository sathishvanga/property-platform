import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import {
  APPLICATION_LIST, applicationFixture, checkFixture, meFixture, PROPERTY_LIST, propertyFixture, type Role, type Schemas,
} from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

function signIn(role: Role) {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))),
    http.get("*/api/v1/properties", () => HttpResponse.json({ items: PROPERTY_LIST, next_cursor: null })),
  );
}

function listReturns(items = APPLICATION_LIST) {
  const seen: URLSearchParams[] = [];
  server.use(
    http.get("*/api/v1/applications", ({ request }) => {
      seen.push(new URL(request.url).searchParams);
      return HttpResponse.json({ items, next_cursor: null });
    }),
  );
  return seen;
}

function detailReturns(initial: Schemas["ApplicationOut"]) {
  const state = { app: initial };
  server.use(http.get("*/api/v1/applications/a-amelia", () => HttpResponse.json(state.app)));
  return state;
}

test("agency sees the prototype applications list with filters", async () => {
  signIn("agency_admin");
  const seen = listReturns();
  renderWithProviders(<AppRoutes />, { route: "/applications" });
  expect(await screen.findByRole("heading", { level: 1, name: "Applications" })).toBeInTheDocument();
  const amelia = await screen.findByRole("link", { name: /Amelia Grant/ });
  expect(amelia).toHaveAttribute("href", "/applications/a-amelia");
  expect(within(amelia).getByText("15 Alder Court, London E14 9XY")).toBeInTheDocument();
  expect(within(amelia).getByText("Applied 27 Nov 2026")).toBeInTheDocument();
  expect(within(amelia).getByText("Awaiting review")).toBeInTheDocument();
  expect(within(screen.getByRole("link", { name: /Noah Bennett/ })).getByText("Under review")).toBeInTheDocument();
  expect(screen.getByText("Agency approval applies only where the landlord has delegated it.")).toBeInTheDocument();

  await screen.findByRole("option", { name: "15 Alder Court, London E14 9XY" });
  await userEvent.selectOptions(screen.getByLabelText("Property"), "p-alder");
  await vi.waitFor(() => expect(seen.at(-1)?.get("property_id")).toBe("p-alder"));
  await userEvent.selectOptions(screen.getByLabelText("Status"), "under_review");
  await vi.waitFor(() => expect(seen.at(-1)?.get("status")).toBe("under_review"));
  expect(seen[0].get("property_id")).toBeNull();
});

test("the property filter can come from the URL", async () => {
  signIn("agency_staff");
  const seen = listReturns();
  renderWithProviders(<AppRoutes />, { route: "/applications?property_id=p-alder" });
  await screen.findByRole("link", { name: /Amelia Grant/ });
  expect(seen[0].get("property_id")).toBe("p-alder");
  await vi.waitFor(() => expect(screen.getByLabelText("Property")).toHaveValue("p-alder"));
});

test("landlords see their own approval note", async () => {
  signIn("landlord");
  listReturns([]);
  renderWithProviders(<AppRoutes />, { route: "/applications" });
  expect(await screen.findByText("No applications yet")).toBeInTheDocument();
  expect(screen.getByText("You decide applications for your properties unless you have let the agency decide.")).toBeInTheDocument();
});

test("applicants are sent to My applications", async () => {
  signIn("applicant");
  listReturns([]);
  renderWithProviders(<AppRoutes />, { route: "/applications" });
  expect(await screen.findByRole("heading", { level: 1, name: "My applications" })).toBeInTheDocument();
});

test("detail shows the application, people and checks", async () => {
  signIn("agency_admin");
  detailReturns(applicationFixture());
  renderWithProviders(<AppRoutes />, { route: "/applications/a-amelia" });
  expect(await screen.findByRole("heading", { level: 1, name: "Amelia Grant" })).toBeInTheDocument();
  const summary = screen.getByRole("region", { name: "Application" });
  expect(within(summary).getByText("20 Jan 2027")).toBeInTheDocument();
  expect(within(summary).getByText("Yes - One cat")).toBeInTheDocument();
  expect(within(summary).getByText("We would love to rent the flat.")).toBeInTheDocument();
  const lead = screen.getByRole("region", { name: "Amelia Grant" });
  expect(within(lead).getByText("Lead applicant")).toBeInTheDocument();
  expect(within(lead).getByText("£42,000 a year")).toBeInTheDocument();
  expect(within(lead).getByText("Right to Rent")).toBeInTheDocument();
  expect(within(lead).getByText("Required")).toBeInTheDocument();
  const occupier = screen.getByRole("region", { name: "Ben Grant" });
  expect(within(occupier).getByText("Adult occupier")).toBeInTheDocument();
  expect(within(occupier).queryByText("Affordability")).toBeNull();
});

test("agency records a check result", async () => {
  signIn("agency_staff");
  const state = detailReturns(applicationFixture());
  let put: { url: string; body: unknown } | null = null;
  server.use(
    http.put("*/api/v1/applications/a-amelia/people/:personId/checks/:key", async ({ request, params }) => {
      put = { url: `${params.personId}/${params.key}`, body: await request.json() };
      const recorded = checkFixture("right_to_rent", { status: "passed", checked_by_name: "Emma Carter", checked_at: "2026-12-12T10:00:00Z", follow_up_on: "2027-06-01" });
      state.app = applicationFixture({
        status: "under_review",
        people: [{ ...applicationFixture().people[0], checks: [recorded, checkFixture("affordability")] }, applicationFixture().people[1]],
      });
      return HttpResponse.json(recorded);
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/applications/a-amelia" });
  await userEvent.click(await screen.findByRole("button", { name: "Record Right to Rent result for Amelia Grant" }));
  const dialog = screen.getByRole("dialog", { name: "Right to Rent: Amelia Grant" });
  await userEvent.selectOptions(within(dialog).getByLabelText("Result"), "passed");
  await userEvent.type(within(dialog).getByLabelText("Note (optional)"), "Share code checked");
  fireEvent.change(within(dialog).getByLabelText("Follow-up date (optional)"), { target: { value: "2027-06-01" } });
  await userEvent.click(within(dialog).getByRole("button", { name: "Save result" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Check recorded");
  expect(put).toEqual({ url: "pp-amelia/right_to_rent", body: { status: "passed", note: "Share code checked", follow_up_on: "2027-06-01" } });
  const lead = await screen.findByRole("region", { name: "Amelia Grant" });
  expect(await within(lead).findByText("Passed")).toBeInTheDocument();
  expect(within(lead).getByText("Checked by Emma Carter on 12 Dec 2026")).toBeInTheDocument();
  expect(within(lead).getByText("Follow up by 01 Jun 2027")).toBeInTheDocument();
});

test("filtering by a property missing from the options still names it", async () => {
  signIn("agency_admin");
  listReturns();
  renderWithProviders(<AppRoutes />, { route: "/applications?property_id=p-archived" });
  expect(await screen.findByRole("heading", { level: 1, name: "Applications" })).toBeInTheDocument();
  expect(screen.queryByText("This property")).toBeNull();
  await screen.findByRole("link", { name: /Amelia Grant/ });
  expect(screen.getByLabelText("Property")).toHaveValue("p-archived");
  expect(screen.getByText("15 Alder Court, London E14 9XY", { selector: "p" })).toBeInTheDocument();
});

test("a failed load-more keeps the loaded applications on screen", async () => {
  signIn("agency_admin");
  let calls = 0;
  server.use(
    http.get("*/api/v1/applications", () => {
      calls += 1;
      if (calls === 1) return HttpResponse.json({ items: APPLICATION_LIST, next_cursor: "c2" });
      return HttpResponse.json({ type: "x", title: "Server error", status: 500 }, { status: 500 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/applications" });
  await screen.findByRole("link", { name: /Amelia Grant/ });
  await userEvent.click(screen.getByRole("button", { name: "Load more" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't load more applications");
  expect(screen.getByRole("link", { name: /Amelia Grant/ })).toBeInTheDocument();
});

test("a check result must be chosen: saving with no choice sends nothing", async () => {
  signIn("agency_staff");
  detailReturns(applicationFixture());
  let puts = 0;
  server.use(http.put("*/api/v1/applications/a-amelia/people/:personId/checks/:key", () => { puts += 1; return HttpResponse.json(checkFixture("right_to_rent")); }));
  renderWithProviders(<AppRoutes />, { route: "/applications/a-amelia" });
  await userEvent.click(await screen.findByRole("button", { name: "Record Right to Rent result for Amelia Grant" }));
  const dialog = screen.getByRole("dialog", { name: "Right to Rent: Amelia Grant" });
  expect(within(dialog).getByLabelText("Result")).toHaveValue("");
  await userEvent.click(within(dialog).getByRole("button", { name: "Save result" }));
  expect(within(dialog).getByLabelText("Result")).toHaveAccessibleDescription("Choose a result");
  expect(within(dialog).getByLabelText("Result")).toHaveFocus();
  expect(puts).toBe(0);
});

test("approve creates a draft tenancy and links to it", async () => {
  signIn("agency_admin");
  const state = detailReturns(applicationFixture({ status: "under_review" }));
  server.use(
    http.post("*/api/v1/applications/a-amelia/approve", () => {
      state.app = applicationFixture({
        status: "approved",
        can_decide: false,
        can_review: false,
        tenancy_id: "t-new",
        decision: { decided_at: "2026-12-12T11:00:00Z", decided_by_name: "Emma Carter", reason: null },
      });
      return HttpResponse.json({ tenancy_id: "t-new" });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/applications/a-amelia" });
  await userEvent.click(await screen.findByRole("button", { name: "Approve" }));
  const dialog = screen.getByRole("dialog", { name: "Approve this application?" });
  expect(within(dialog).getByText(/starting on 20 Jan 2027/)).toBeInTheDocument();
  await userEvent.click(within(dialog).getByRole("button", { name: "Approve application" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Application approved. A draft tenancy has been created.");
  expect(await screen.findByRole("link", { name: "View draft tenancy" })).toHaveAttribute("href", "/tenancies/t-new");
  expect(screen.getAllByText("Approved").length).toBeGreaterThan(0);
  expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
  await vi.waitFor(() => expect(screen.getByRole("heading", { level: 1 })).toHaveFocus());
});

test("a missing check is named and Approve waits for it", async () => {
  signIn("agency_admin");
  detailReturns(applicationFixture({ status: "under_review", missing_checks: ["Right to Rent"] }));
  const first = renderWithProviders(<AppRoutes />, { route: "/applications/a-amelia" });
  expect(await screen.findByText("Right to Rent must be recorded before you can approve.")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
  expect(screen.getByRole("button", { name: "Reject" })).toBeInTheDocument();
  first.unmount();
  // The landlord decides but cannot record checks: they are told who does.
  signIn("landlord");
  detailReturns(applicationFixture({ status: "under_review", missing_checks: ["Right to Rent"], can_decide: true, can_review: false }));
  renderWithProviders(<AppRoutes />, { route: "/applications/a-amelia" });
  expect(await screen.findByText(/The agency records it, and we will tell you when it is done/)).toBeInTheDocument();
});

test("approve refusals are shown in the dialog", async () => {
  signIn("agency_admin");
  detailReturns(applicationFixture());
  server.use(
    http.post("*/api/v1/applications/a-amelia/approve", () =>
      HttpResponse.json({ type: "conflict", title: "Conflict", status: 409, detail: "required checks are not complete" }, { status: 409 }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/applications/a-amelia" });
  await userEvent.click(await screen.findByRole("button", { name: "Approve" }));
  const dialog = screen.getByRole("dialog", { name: "Approve this application?" });
  await userEvent.click(within(dialog).getByRole("button", { name: "Approve application" }));
  expect(await within(dialog).findByRole("alert")).toHaveTextContent("required checks are not complete");
});

test("reject needs an internal reason", async () => {
  signIn("agency_admin");
  const state = detailReturns(applicationFixture());
  let body: unknown = null;
  server.use(
    http.post("*/api/v1/applications/a-amelia/reject", async ({ request }) => {
      body = await request.json();
      state.app = applicationFixture({
        status: "rejected",
        can_decide: false,
        can_review: false,
        decision: { decided_at: "2026-12-12T11:00:00Z", decided_by_name: "Emma Carter", reason: "Income below the affordability threshold" },
      });
      return HttpResponse.json(state.app);
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/applications/a-amelia" });
  await userEvent.click(await screen.findByRole("button", { name: "Reject" }));
  const dialog = screen.getByRole("dialog", { name: "Reject this application?" });
  await userEvent.click(within(dialog).getByRole("button", { name: "Reject application" }));
  const reason = within(dialog).getByLabelText("Reason (internal)");
  expect(reason).toHaveFocus();
  expect(reason).toHaveAttribute("aria-invalid", "true");
  await userEvent.type(reason, "Income below the affordability threshold");
  await userEvent.click(within(dialog).getByRole("button", { name: "Reject application" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Application rejected");
  expect(body).toEqual({ reason: "Income below the affordability threshold" });
});

test("a landlord without approval authority sees no decision or review controls", async () => {
  signIn("landlord");
  detailReturns(applicationFixture({ can_review: false, can_decide: false }));
  renderWithProviders(<AppRoutes />, { route: "/applications/a-amelia" });
  expect(await screen.findByText("Waiting for a decision from whoever holds approval authority for this property.")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
  expect(screen.queryByRole("button", { name: /^Record / })).toBeNull();
});

test("a landlord with approval authority can decide", async () => {
  signIn("landlord");
  detailReturns(applicationFixture({ can_review: false, can_decide: true }));
  renderWithProviders(<AppRoutes />, { route: "/applications/a-amelia" });
  expect(await screen.findByRole("button", { name: "Approve" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Reject" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /^Record / })).toBeNull();
});

test("a decided application shows the decision and reason", async () => {
  signIn("agency_admin");
  detailReturns(
    applicationFixture({
      status: "rejected",
      can_decide: false,
      can_review: false,
      decision: { decided_at: "2026-12-11T15:00:00Z", decided_by_name: "James Anderson", reason: "Chose another applicant" },
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/applications/a-amelia" });
  const decision = await screen.findByRole("region", { name: "Decision" });
  expect(within(decision).getByText("11 Dec 2026")).toBeInTheDocument();
  expect(within(decision).getByText("James Anderson")).toBeInTheDocument();
  expect(within(decision).getByText("Chose another applicant")).toBeInTheDocument();
});

test("property detail links to its applications", async () => {
  signIn("landlord");
  server.use(http.get("*/api/v1/properties/p-alder", () => HttpResponse.json(propertyFixture({ id: "p-alder", can_manage: false }))));
  renderWithProviders(<AppRoutes />, { route: "/properties/p-alder?section=letting" });
  const card = await screen.findByRole("region", { name: "Applications" });
  expect(within(card).getByRole("link", { name: "View applications" })).toHaveAttribute("href", "/applications?property_id=p-alder");
});
