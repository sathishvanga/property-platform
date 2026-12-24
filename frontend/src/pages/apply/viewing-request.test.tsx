import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { delay, http, HttpResponse } from "msw";
import { loginRedirect } from "@/auth/loginRedirect";
import { todayIso } from "@/lib/format";
import { AppRoutes } from "@/routes";
import { meFixture, PUBLIC_LISTING, viewingFixture } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

const ROUTE = "/apply/k3J9xQ2mP0aZ";
const NEW_USER = meFixture("applicant", { memberships: [], active_membership_id: null, permissions: [] });

afterEach(() => vi.restoreAllMocks());

function listing(overrides: Partial<typeof PUBLIC_LISTING> = {}) {
  server.use(http.get("*/api/v1/public/listings/k3J9xQ2mP0aZ", () => HttpResponse.json({ ...PUBLIC_LISTING, ...overrides })));
}

function inDays(days: number): string {
  const d = new Date();
  d.setDate(d.getDate() + days);
  return todayIso(d);
}

test("signed-out visitors are asked to sign in to request a viewing", async () => {
  const go = vi.spyOn(loginRedirect, "go").mockImplementation(() => {});
  listing();
  renderWithProviders(<AppRoutes />, { route: `${ROUTE}#viewing` });
  const card = await screen.findByRole("region", { name: "Request a viewing" });
  expect(within(card).getByText("Sign in or create an account to request a viewing. You'll come straight back here afterwards.")).toBeInTheDocument();
  await userEvent.click(within(card).getByRole("button", { name: "Sign in to request a viewing" }));
  expect(go).toHaveBeenCalledWith(`${ROUTE}#viewing`);
});

test("the card starts closed unless the link points at it", async () => {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(NEW_USER)));
  listing();
  renderWithProviders(<AppRoutes />, { route: ROUTE });
  const card = await screen.findByRole("region", { name: "Request a viewing" });
  expect(within(card).queryByLabelText("Your full name")).toBeNull();
  await userEvent.click(within(card).getByRole("button", { name: "Request a viewing" }));
  expect(within(card).getByLabelText("Your full name")).toHaveValue("Emma Carter");
});

test("a signed-in person requests a viewing with up to three times, then can still apply", async () => {
  let body: unknown = null;
  let meCalls = 0;
  server.use(
    http.get("*/api/v1/auth/me", () => {
      meCalls += 1;
      return HttpResponse.json(NEW_USER);
    }),
    http.post("*/api/v1/viewings/request/k3J9xQ2mP0aZ", async ({ request }) => {
      body = await request.json();
      return HttpResponse.json(viewingFixture(), { status: 201 });
    }),
  );
  listing();
  renderWithProviders(<AppRoutes />, { route: `${ROUTE}#viewing` });
  const card = await screen.findByRole("region", { name: "Request a viewing" });
  const first = within(card).getByRole("group", { name: "Preferred time 1" });
  await userEvent.click(within(card).getByRole("button", { name: "Add another time" }));
  await userEvent.click(within(card).getByRole("button", { name: "Add another time" }));
  expect(within(card).getByRole("button", { name: "Add another time" })).toBeDisabled();
  await userEvent.click(within(card).getByRole("button", { name: "Remove preferred time 3" }));
  const second = within(card).getByRole("group", { name: "Preferred time 2" });

  await userEvent.type(within(card).getByLabelText("Phone number (optional)"), "07700-900123");
  await userEvent.click(within(card).getByRole("button", { name: "Request viewing" }));
  expect(within(first).getByLabelText("Date")).toHaveFocus();
  expect(within(first).getByLabelText("Date")).toHaveAccessibleDescription("Choose a date");
  expect(within(card).getByLabelText("Phone number (optional)")).toHaveAccessibleDescription(
    "Saved to your account Enter a phone number using digits, spaces and an optional + at the start",
  );

  fireEvent.change(within(first).getByLabelText("Date"), { target: { value: inDays(3) } });
  fireEvent.change(within(second).getByLabelText("Date"), { target: { value: inDays(3) } });
  await userEvent.click(within(card).getByRole("button", { name: "Request viewing" }));
  expect(within(second).getByLabelText("Part of the day")).toHaveAccessibleDescription("Each preferred time must be different");

  await userEvent.selectOptions(within(second).getByLabelText("Part of the day"), "evening");
  await userEvent.clear(within(card).getByLabelText("Phone number (optional)"));
  await userEvent.type(within(card).getByLabelText("Phone number (optional)"), "+44 7700 900123");
  await userEvent.type(within(card).getByLabelText("Message (optional)"), "Before work if possible");
  const callsBefore = meCalls;
  await userEvent.click(within(card).getByRole("button", { name: "Request viewing" }));
  expect(await within(card).findByRole("status")).toHaveTextContent(
    "Viewing requested. The agent or landlord will offer a time, which will appear under My viewings.",
  );
  expect(body).toEqual({
    full_name: "Emma Carter",
    preferred_times: [
      { date: inDays(3), part: "morning" },
      { date: inDays(3), part: "evening" },
    ],
    phone: "+44 7700 900123",
    message: "Before work if possible",
  });
  expect(meCalls).toBeGreaterThan(callsBefore); // the new applicant membership is picked up
  expect(screen.getByRole("button", { name: "Send application" })).toBeInTheDocument();
});

test.each([
  ["fails", () => HttpResponse.json({ detail: "Service unavailable" }, { status: 503 })],
  ["is still loading", async () => {
    await delay("infinite");
    return HttpResponse.json(NEW_USER);
  }],
])("the request shows as sent even when the account refresh after it %s", async (_case, afterRequest) => {
  let requested = false;
  server.use(
    http.get("*/api/v1/auth/me", () => (requested ? afterRequest() : HttpResponse.json(NEW_USER))),
    http.post("*/api/v1/viewings/request/k3J9xQ2mP0aZ", () => {
      requested = true;
      return HttpResponse.json(viewingFixture(), { status: 201 });
    }),
  );
  listing();
  renderWithProviders(<AppRoutes />, { route: `${ROUTE}#viewing` });
  const card = await screen.findByRole("region", { name: "Request a viewing" });
  fireEvent.change(within(card).getByLabelText("Date"), { target: { value: inDays(2) } });
  await userEvent.click(within(card).getByRole("button", { name: "Request viewing" }));
  expect(await within(card).findByRole("status")).toHaveTextContent("Viewing requested.");
  expect(within(card).queryByRole("alert")).toBeNull();
});

test("the server's refusal is shown on the card", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(NEW_USER)),
    http.post("*/api/v1/viewings/request/k3J9xQ2mP0aZ", () =>
      HttpResponse.json(
        { type: "conflict", title: "Conflict", status: 409, detail: "You already have a viewing request for this listing" },
        { status: 409 },
      ),
    ),
  );
  listing();
  renderWithProviders(<AppRoutes />, { route: `${ROUTE}#viewing` });
  const card = await screen.findByRole("region", { name: "Request a viewing" });
  fireEvent.change(within(card).getByLabelText("Date"), { target: { value: inDays(2) } });
  await userEvent.click(within(card).getByRole("button", { name: "Request viewing" }));
  expect(await within(card).findByRole("alert")).toHaveTextContent("You already have a viewing request for this listing");
});

test("no viewing card when the listing is not accepting applications", async () => {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(NEW_USER)));
  listing({ accepting_applications: false });
  renderWithProviders(<AppRoutes />, { route: `${ROUTE}#viewing` });
  expect(await screen.findByText("This property isn't accepting applications at the moment.")).toBeInTheDocument();
  expect(screen.queryByRole("region", { name: "Request a viewing" })).toBeNull();
});

test("the header says view or apply until the listing loads", async () => {
  server.use(
    http.get("*/api/v1/public/listings/k3J9xQ2mP0aZ", () => HttpResponse.json({ type: "not-found", title: "Not found", status: 404 }, { status: 404 })),
  );
  renderWithProviders(<AppRoutes />, { route: ROUTE });
  expect(await screen.findByText("This listing isn't available")).toBeInTheDocument();
  expect(screen.getByText("View or apply for a property")).toBeInTheDocument();
});

test("after requesting a viewing there is a way to My viewings", async () => {
  const applicant = meFixture("applicant");
  let requested = false;
  let switched: unknown = null;
  server.use(
    http.get("*/api/v1/auth/me", () => {
      if (!requested) return HttpResponse.json(NEW_USER);
      return HttpResponse.json(switched ? applicant : { ...applicant, active_membership_id: null, permissions: [] });
    }),
    http.post("*/api/v1/viewings/request/k3J9xQ2mP0aZ", () => {
      requested = true;
      return HttpResponse.json(viewingFixture(), { status: 201 });
    }),
    http.post("*/api/v1/auth/switch-membership", async ({ request }) => {
      switched = await request.json();
      return new HttpResponse(null, { status: 204 });
    }),
    http.get("*/api/v1/viewings", () => HttpResponse.json({ items: [], next_cursor: null })),
  );
  listing();
  renderWithProviders(<AppRoutes />, { route: `${ROUTE}#viewing` });
  const card = await screen.findByRole("region", { name: "Request a viewing" });
  fireEvent.change(within(card).getByLabelText("Date"), { target: { value: inDays(2) } });
  await userEvent.click(within(card).getByRole("button", { name: "Request viewing" }));
  await userEvent.click(await within(card).findByRole("button", { name: "View my viewings" }));
  expect(await screen.findByRole("heading", { name: "My viewings" })).toBeInTheDocument();
  expect(switched).toEqual({ membership_id: applicant.memberships[0].id });
});
