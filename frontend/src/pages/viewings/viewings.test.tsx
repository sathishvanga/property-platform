import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { QueryClient } from "@tanstack/react-query";
import { http, HttpResponse } from "msw";
import { londonToIso, todayIso } from "@/lib/format";
import { AppRoutes } from "@/routes";
import { applicationFixture, meFixture, personFixture, propertyFixture, viewingFixture, viewingListItem, type Role } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";
import { bookingErrors } from "./ViewingDialogs";

const LIST = [
  viewingListItem({ id: "v-new", requester_name: "Amelia Grant", address: "15 Alder Court, London E14 9XY" }),
  viewingListItem({
    id: "v-late",
    requester_name: "Noah Bennett",
    status: "scheduled",
    address: "15 Alder Court, London E14 9XY",
    starts_at: "2026-12-01T10:30:00Z",
    duration_minutes: 30,
    outcome_needed: true,
  }),
];

function signIn(role: Role) {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))));
}

function inDays(days: number): string {
  const d = new Date();
  d.setDate(d.getDate() + days);
  return todayIso(d);
}

/** An application already in the cache, as when staff came from its page (the Viewing row). */
function cachedApplication(queryClient: QueryClient) {
  queryClient.setQueryData(["application", "app-1"], applicationFixture());
  return () => queryClient.getQueryState(["application", "app-1"])?.isInvalidated;
}

function detail(viewing: ReturnType<typeof viewingFixture>) {
  server.use(http.get("*/api/v1/viewings/v-amelia", () => HttpResponse.json(viewing)));
}

test("the agency sidebar shows Viewings with what needs attention", async () => {
  signIn("agency_staff");
  server.use(http.get("*/api/v1/viewings/summary", () => HttpResponse.json({ awaiting_time: 2, outcome_needed: 1 })));
  renderWithProviders(<AppRoutes />, { route: "/home" });
  const main = await screen.findByRole("navigation", { name: "Main" });
  const link = within(main).getByRole("link", { name: /Viewings/ });
  expect(link).toHaveAttribute("href", "/viewings");
  expect(await within(link).findByLabelText("3 need attention")).toHaveTextContent("3");
});

test("the list orders by what needs doing and filters by status or outcome needed", async () => {
  signIn("agency_admin");
  const urls: string[] = [];
  server.use(
    http.get("*/api/v1/viewings", ({ request }) => {
      urls.push(new URL(request.url).search);
      return HttpResponse.json({ items: LIST, next_cursor: null });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/viewings" });
  expect(await screen.findByRole("heading", { level: 1, name: "Viewings" })).toBeInTheDocument();
  const first = await screen.findByRole("link", { name: /Amelia Grant/ });
  expect(first).toHaveAttribute("href", "/viewings/v-new");
  expect(within(first).getByText("Awaiting a time")).toBeInTheDocument();
  const late = screen.getByRole("link", { name: /Noah Bennett/ });
  expect(within(late).getByText("Outcome needed")).toBeInTheDocument();
  expect(within(late).getByText("15 Alder Court, London E14 9XY · 01 Dec 2026, 10:30 (30 minutes)")).toBeInTheDocument();

  await userEvent.selectOptions(screen.getByLabelText("Show"), "outcome_needed");
  await userEvent.selectOptions(screen.getByLabelText("Show"), "requested");
  await screen.findAllByRole("link", { name: /Amelia Grant/ });
  expect(urls).toEqual(["?limit=25", "?outcome_needed=true&limit=25", "?status=requested&limit=25"]);
});

test("staff offer a time, with the London offset and the API's booking rules", async () => {
  signIn("agency_staff");
  detail(viewingFixture());
  let body: unknown = null;
  server.use(
    http.post("*/api/v1/viewings/v-amelia/schedule", async ({ request }) => {
      body = await request.json();
      return HttpResponse.json(viewingFixture({ status: "scheduled", starts_at: londonToIso(inDays(5), "10:30"), duration_minutes: 45 }));
    }),
  );
  const { queryClient } = renderWithProviders(<AppRoutes />, { route: "/viewings/v-amelia" });
  const applicationStale = cachedApplication(queryClient);
  expect(await screen.findByRole("heading", { level: 1, name: "Amelia Grant" })).toBeInTheDocument();
  const request = screen.getByRole("region", { name: "Request" });
  expect(within(request).getByText("14 Jan 2027, morning")).toBeInTheDocument();
  expect(within(request).getByText("amelia@example.test")).toBeInTheDocument();
  expect(within(request).getByText("Could I see it before work?")).toBeInTheDocument();

  await userEvent.click(screen.getByRole("button", { name: "Offer a time" }));
  const dialog = screen.getByRole("dialog", { name: "Offer a time" });
  await userEvent.click(within(dialog).getByRole("button", { name: "Book viewing" }));
  expect(within(dialog).getByLabelText("Date")).toHaveAccessibleDescription("Choose a date");
  fireEvent.change(within(dialog).getByLabelText("Date"), { target: { value: inDays(5) } });
  fireEvent.change(within(dialog).getByLabelText("Start time"), { target: { value: "10:30" } });
  await userEvent.selectOptions(within(dialog).getByLabelText("Length"), "45");
  await userEvent.type(within(dialog).getByLabelText("Arrival instructions (optional)"), "Ring flat 2");
  await userEvent.click(within(dialog).getByRole("button", { name: "Book viewing" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Viewing booked");
  expect(applicationStale()).toBe(true);
  expect(body).toEqual({ starts_at: londonToIso(inDays(5), "10:30"), duration_minutes: 45, arrival_instructions: "Ring flat 2" });
  expect(await screen.findByRole("button", { name: "Move viewing" })).toBeInTheDocument();
});

test("booking rules match the API", () => {
  const now = new Date("2027-01-10T12:00:00Z");
  expect(bookingErrors("", "10:00", now)).toEqual({ date: "Choose a date" });
  expect(bookingErrors("2027-01-11", "", now)).toEqual({ time: "Choose a start time" });
  expect(bookingErrors("2027-01-10", "11:59", now)).toEqual({ starts_at: "The viewing time must be in the future" });
  expect(bookingErrors("2027-04-11", "13:00", now)).toEqual({ starts_at: "The viewing must be within the next 90 days" });
  expect(bookingErrors("2027-01-11", "09:00", now)).toEqual({});
});

test("staff cancel with a reason and an internal note", async () => {
  signIn("agency_staff");
  detail(viewingFixture({ status: "scheduled", starts_at: "2027-01-14T10:30:00Z", duration_minutes: 30, applicant_confirmed_at: "2027-01-10T09:00:00Z" }));
  let body: unknown = null;
  server.use(
    http.post("*/api/v1/viewings/v-amelia/cancel", async ({ request }) => {
      body = await request.json();
      return HttpResponse.json(viewingFixture({ status: "cancelled", cancel_reason: "no_suitable_time", can_cancel: false, can_schedule: false }));
    }),
  );
  const { queryClient } = renderWithProviders(<AppRoutes />, { route: "/viewings/v-amelia" });
  const applicationStale = cachedApplication(queryClient);
  const booking = await screen.findByRole("region", { name: "Booking" });
  expect(within(booking).getByText("14 Jan 2027, 10:30 (30 minutes)")).toBeInTheDocument();
  expect(within(booking).getByText("Confirmed")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Cancel viewing" }));
  const dialog = screen.getByRole("dialog", { name: "Cancel viewing" });
  await userEvent.selectOptions(within(dialog).getByLabelText("Reason"), "no_suitable_time");
  await userEvent.type(within(dialog).getByLabelText("Internal note (optional)"), "Only weekends");
  await userEvent.click(within(dialog).getByRole("button", { name: "Cancel viewing" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Viewing cancelled");
  expect(applicationStale()).toBe(true);
  expect(body).toEqual({ reason: "no_suitable_time", note: "Only weekends" });
  expect(await screen.findByText("No suitable time could be found")).toBeInTheDocument();
});

test("staff record the outcome once the time has passed", async () => {
  signIn("owner_landlord");
  detail(viewingFixture({ status: "scheduled", starts_at: "2026-12-01T10:30:00Z", duration_minutes: 30, can_record_outcome: true }));
  let body: unknown = null;
  server.use(
    http.post("*/api/v1/viewings/v-amelia/outcome", async ({ request }) => {
      body = await request.json();
      return HttpResponse.json(viewingFixture({ status: "no_show", starts_at: "2026-12-01T10:30:00Z", outcome_at: "2026-12-01T12:00:00Z", can_record_outcome: true, can_schedule: false, can_cancel: false }));
    }),
  );
  const { queryClient } = renderWithProviders(<AppRoutes />, { route: "/viewings/v-amelia" });
  const applicationStale = cachedApplication(queryClient);
  expect(await screen.findByText("Outcome needed")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Record outcome" }));
  const dialog = screen.getByRole("dialog", { name: "Record outcome" });
  await userEvent.click(within(dialog).getByLabelText("No-show"));
  await userEvent.click(within(dialog).getByRole("button", { name: "Save outcome" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Outcome saved");
  expect(applicationStale()).toBe(true);
  expect(body).toEqual({ outcome: "no_show", note: null });
  expect(await screen.findByText("No-show")).toBeInTheDocument();
  expect(document.body.textContent).not.toMatch(/agency/i);
});

test("landlords read viewings of their properties but cannot act", async () => {
  signIn("landlord");
  detail(
    viewingFixture({
      status: "cancelled",
      requester: { name: "Amelia Grant", email: null, phone: null },
      staff_note: "Moved abroad",
      cancel_reason: "other",
      can_schedule: false,
      can_cancel: false,
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/viewings/v-amelia" });
  expect(await screen.findByRole("heading", { level: 1, name: "Amelia Grant" })).toBeInTheDocument();
  expect(within(screen.getByRole("main")).queryByRole("button")).toBeNull();
  expect(screen.getByText("Moved abroad")).toBeInTheDocument();
  expect(screen.queryByText("amelia@example.test")).toBeNull();
  expect(screen.getByRole("link", { name: "Back" })).toHaveAttribute("href", "/properties/p-alder");
});

test("the viewings list is for those who coordinate; applicants and staff are sent to their own page", async () => {
  signIn("landlord");
  const first = renderWithProviders(<AppRoutes />, { route: "/viewings" });
  expect(await screen.findByRole("heading", { name: "You don't have access to this page" })).toBeInTheDocument();
  first.unmount();
  signIn("applicant");
  const second = renderWithProviders(<AppRoutes />, { route: "/viewings" });
  expect(await screen.findByRole("heading", { level: 1, name: "My viewings" })).toBeInTheDocument();
  second.unmount();
  signIn("agency_staff");
  renderWithProviders(<AppRoutes />, { route: "/my-viewings" });
  expect(await screen.findByRole("heading", { level: 1, name: "Viewings" })).toBeInTheDocument();
});

test("the property page lists its viewings", async () => {
  signIn("landlord");
  const asked: string[] = [];
  server.use(
    http.get("*/api/v1/properties/p-riverside", () => HttpResponse.json(propertyFixture())),
    http.get("*/api/v1/viewings", ({ request }) => {
      asked.push(new URL(request.url).search);
      return HttpResponse.json({ items: [LIST[1]], next_cursor: null });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside?section=letting" });
  const card = await screen.findByRole("region", { name: "Viewings" });
  const row = await within(card).findByRole("link", { name: /Noah Bennett/ });
  expect(row).toHaveAttribute("href", "/viewings/v-late");
  expect(within(card).queryByRole("link", { name: "View all viewings" })).toBeNull();
  expect(asked).toEqual(["?property_id=p-riverside&limit=5"]);
});

test("the application shows its viewing and the internal note", async () => {
  signIn("agency_staff");
  server.use(
    http.get("*/api/v1/applications/a-amelia", () =>
      HttpResponse.json(applicationFixture({ viewing: { starts_at: "2027-01-14T10:30:00Z", status: "attended", note: "Keen, asked about parking" } })),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/applications/a-amelia" });
  const summary = await screen.findByRole("region", { name: "Application" });
  expect(within(summary).getByText("14 Jan 2027, 10:30 - Attended")).toBeInTheDocument();
  expect(within(summary).getByText("Keen, asked about parking")).toBeInTheDocument();
});

test("an application without a viewing says so", async () => {
  signIn("agency_staff");
  server.use(http.get("*/api/v1/applications/a-amelia", () => HttpResponse.json(applicationFixture())));
  renderWithProviders(<AppRoutes />, { route: "/applications/a-amelia" });
  const summary = await screen.findByRole("region", { name: "Application" });
  expect(within(summary).getByText("No viewing")).toBeInTheDocument();
});

test("an open viewing is explained as an erasure blocker", async () => {
  signIn("agency_admin");
  server.use(
    http.get("*/api/v1/people/u-amelia", () => HttpResponse.json(personFixture({ can_erase: false, erase_blockers: ["open_viewing"] }))),
  );
  renderWithProviders(<AppRoutes />, { route: "/people/u-amelia" });
  const section = await screen.findByRole("region", { name: "Personal data" });
  expect(within(section).getByText("They have an open viewing. Cancel it first.")).toBeInTheDocument();
});
