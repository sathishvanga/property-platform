import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { loginRedirect } from "@/auth/loginRedirect";
import { AppRoutes } from "@/routes";
import { meFixture, myApplicationOut, MY_APPLICATIONS, PUBLIC_LISTING, membershipFixture } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

const ROUTE = "/apply/k3J9xQ2mP0aZ";
const APPLICANT_MEMBERSHIP = membershipFixture({ id: "m-app", role: "applicant" });

afterEach(() => vi.restoreAllMocks());

function listing(overrides: Partial<typeof PUBLIC_LISTING> = {}) {
  server.use(http.get("*/api/v1/public/listings/k3J9xQ2mP0aZ", () => HttpResponse.json({ ...PUBLIC_LISTING, ...overrides })));
}

test("signed-out visitors see the listing summary and can sign in to apply", async () => {
  const go = vi.spyOn(loginRedirect, "go").mockImplementation(() => {});
  listing();
  renderWithProviders(<AppRoutes />, { route: ROUTE });
  expect(await screen.findByRole("heading", { level: 1, name: "Bright two-bed flat near the river" })).toBeInTheDocument();
  expect(screen.getByText("Canary Wharf, E14")).toBeInTheDocument();
  expect(screen.getByText("£1,450 / month")).toBeInTheDocument();
  expect(screen.getByText("15 Jan 2027")).toBeInTheDocument();
  expect(screen.getByRole("img", { name: "Photo 1 of 1" })).toHaveAttribute("src", PUBLIC_LISTING.photos[0].large_url);
  expect(screen.queryByRole("button", { name: "Log in" })).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Sign in to apply" }));
  expect(go).toHaveBeenCalledWith(ROUTE);
});

test("unpublished or unknown listings are not available", async () => {
  server.use(
    http.get("*/api/v1/public/listings/k3J9xQ2mP0aZ", () => HttpResponse.json({ type: "not-found", title: "Not found", status: 404 }, { status: 404 })),
  );
  renderWithProviders(<AppRoutes />, { route: ROUTE });
  expect(await screen.findByText("This listing isn't available")).toBeInTheDocument();
});

test("a malformed link is rejected without calling the API", async () => {
  renderWithProviders(<AppRoutes />, { route: "/apply/not-a-slug" });
  expect(await screen.findByText("This listing isn't available")).toBeInTheDocument();
});

test("listings that are not accepting applications say so", async () => {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("tenant"))));
  listing({ accepting_applications: false });
  renderWithProviders(<AppRoutes />, { route: ROUTE });
  expect(await screen.findByText("This property isn't accepting applications at the moment.")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Send application" })).toBeNull();
});

test("a new user applies, then opens My applications", async () => {
  let phase: "new" | "applied" | "switched" = "new";
  let body: unknown = null;
  let switchedTo: unknown = null;
  server.use(
    http.get("*/api/v1/auth/me", () =>
      HttpResponse.json(
        phase === "new"
          ? meFixture("applicant", { memberships: [], active_membership_id: null, permissions: [] })
          : phase === "applied"
            ? meFixture("applicant", { memberships: [APPLICANT_MEMBERSHIP], active_membership_id: null, permissions: [] })
            : meFixture("applicant", { memberships: [APPLICANT_MEMBERSHIP], active_membership_id: "m-app" }),
      ),
    ),
    http.post("*/api/v1/apply/k3J9xQ2mP0aZ", async ({ request }) => {
      body = await request.json();
      phase = "applied";
      return HttpResponse.json(myApplicationOut({ id: "a-new" }), { status: 201 });
    }),
    http.post("*/api/v1/auth/switch-membership", async ({ request }) => {
      switchedTo = await request.json();
      phase = "switched";
      return new HttpResponse(null, { status: 204 });
    }),
    http.get("*/api/v1/applications", () => HttpResponse.json({ items: [MY_APPLICATIONS[0]], next_cursor: null })),
  );
  listing();
  renderWithProviders(<AppRoutes />, { route: ROUTE });

  const name = await screen.findByLabelText("Your full name");
  expect(name).toHaveValue("Emma Carter");
  // Changing it renames the account, so the tenancy shows the same name: say so.
  expect(name).toHaveAccessibleDescription("This is also the name on your account.");
  fireEvent.change(screen.getByLabelText("Move-in date"), { target: { value: "2020-01-01" } });
  await userEvent.click(screen.getByLabelText("I have pets"));
  await userEvent.click(screen.getByRole("button", { name: "Add a joint applicant" }));
  const joint = screen.getByRole("group", { name: "Joint applicant 1" });
  await userEvent.type(within(joint).getByLabelText("Full name"), "Noah Bennett");
  await userEvent.type(within(joint).getByLabelText("Email"), "emma.carter@example.test");
  await userEvent.click(screen.getByRole("button", { name: "Send application" }));
  expect(screen.getByLabelText("Move-in date")).toHaveFocus();
  expect(screen.getByLabelText("Move-in date")).toHaveAccessibleDescription("The move-in date can't be in the past");
  expect(screen.getByLabelText("About your pets")).toHaveAccessibleDescription("0 of 500 characters Tell us what pets you have");
  expect(within(joint).getByLabelText("Email")).toHaveAccessibleDescription("Use a different email from your own");

  fireEvent.change(screen.getByLabelText("Move-in date"), { target: { value: "2099-02-01" } });
  await userEvent.clear(screen.getByLabelText("Number of children"));
  await userEvent.type(screen.getByLabelText("Number of children"), "1");
  await userEvent.type(screen.getByLabelText("About your pets"), "One cat");
  await userEvent.type(screen.getByLabelText("Your annual income (£, optional)"), "42,000");
  await userEvent.clear(within(joint).getByLabelText("Email"));
  await userEvent.type(within(joint).getByLabelText("Email"), "noah@example.test");
  await userEvent.selectOptions(within(joint).getByLabelText("Employment status"), "self_employed");
  await userEvent.selectOptions(screen.getByLabelText("Your employment status"), "employed");
  await userEvent.click(screen.getByRole("button", { name: "Add another adult who will live here" }));
  await userEvent.type(within(screen.getByRole("group", { name: "Other adult 1" })).getByLabelText("Full name"), "Ben Grant");
  await userEvent.click(screen.getByRole("button", { name: "Send application" }));

  const done = await screen.findByRole("heading", { name: "Application sent" });
  expect(done).toHaveFocus();
  expect(body).toEqual({
    move_in_date: "2099-02-01",
    children_count: 1,
    has_pets: true,
    pets_detail: "One cat",
    message: null,
    lead: { full_name: "Emma Carter", employment_status: "employed", annual_income_pence: 4200000 },
    joint_applicants: [{ full_name: "Noah Bennett", email: "noah@example.test", employment_status: "self_employed", annual_income_pence: null }],
    occupiers: [{ full_name: "Ben Grant", email: null }],
  });

  await userEvent.click(screen.getByRole("button", { name: "View my applications" }));
  expect(await screen.findByRole("heading", { level: 1, name: "My applications" })).toBeInTheDocument();
  expect(switchedTo).toEqual({ membership_id: "m-app" });
  expect(await screen.findByText("Awaiting review")).toBeInTheDocument();
});

test.each([
  [409, "Conflict", "you already have an open application for this listing"],
  [403, "Forbidden", "You cannot apply to this agency"],
  [429, "Too many requests", "Too many applications, try again later"],
])("a %i answer shows the server's message", async (status, title, detail) => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("applicant", { memberships: [], active_membership_id: null, permissions: [] }))),
    http.post("*/api/v1/apply/k3J9xQ2mP0aZ", () => HttpResponse.json({ type: "problem", title, status, detail }, { status })),
  );
  listing();
  renderWithProviders(<AppRoutes />, { route: ROUTE });
  fireEvent.change(await screen.findByLabelText("Move-in date"), { target: { value: "2099-02-01" } });
  await userEvent.selectOptions(screen.getByLabelText("Your employment status"), "employed");
  await userEvent.click(screen.getByRole("button", { name: "Send application" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(detail);
});

test("the add buttons stop at 10 people", async () => {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("applicant", { memberships: [], active_membership_id: null, permissions: [] }))));
  listing();
  renderWithProviders(<AppRoutes />, { route: ROUTE });
  const addAdult = await screen.findByRole("button", { name: "Add another adult who will live here" });
  for (let i = 0; i < 9; i += 1) await userEvent.click(addAdult);
  expect(addAdult).toBeDisabled();
  expect(screen.getByRole("button", { name: "Add a joint applicant" })).toBeDisabled();
  expect(screen.getByText("10 of 10 people, including you.")).toBeInTheDocument();
});

test("the deposit is shown when the listing has one", async () => {
  listing({ deposit_pence: 150000 });
  renderWithProviders(<AppRoutes />, { route: ROUTE });
  expect(await screen.findByText("Deposit")).toBeInTheDocument();
  expect(screen.getByText("£1,500")).toBeInTheDocument();
});

test("a landlord is told at once that the home is theirs, with no form to fill in", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("landlord"))),
    http.get("*/api/v1/apply/k3J9xQ2mP0aZ", () => HttpResponse.json({ own_listing: true })),
  );
  listing();
  renderWithProviders(<AppRoutes />, { route: ROUTE });
  const card = await screen.findByRole("region", { name: "This is your property" });
  expect(within(card).getByRole("link", { name: "See applications" })).toHaveAttribute("href", "/applications");
  expect(screen.queryByRole("button", { name: "Send application" })).toBeNull();
  expect(screen.queryByRole("button", { name: /viewing/i })).toBeNull();
});
