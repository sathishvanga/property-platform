import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { meFixture, viewingFixture, viewingListItem } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

const MINE = [
  viewingListItem({ id: "v-requested", headline: "Garden flat", status: "requested" }),
  viewingListItem({
    id: "v-booked",
    headline: "Bright two-bed flat near the river",
    status: "scheduled",
    address: "15 Alder Court, London E14 9XY",
    starts_at: "2027-01-14T10:30:00Z",
    duration_minutes: 30,
    arrival_instructions: "Ring flat 2",
    can_confirm: true,
  }),
  viewingListItem({ id: "v-closed", headline: "Riverside studio", status: "cancelled", cancel_reason: "listing_closed", can_cancel: false }),
];

function signInAsApplicant() {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("applicant"))),
    http.get("*/api/v1/viewings", () => HttpResponse.json({ items: MINE, next_cursor: null })),
  );
}

test("applicants see their viewings with plain labels", async () => {
  signInAsApplicant();
  renderWithProviders(<AppRoutes />, { route: "/my-viewings" });
  expect(await screen.findByRole("heading", { level: 1, name: "My viewings" })).toBeInTheDocument();
  const requested = await screen.findByRole("listitem", { name: "Garden flat" });
  expect(within(requested).getByText("Requested")).toBeInTheDocument();
  expect(within(requested).getByText("Canary Wharf")).toBeInTheDocument();
  expect(within(requested).queryByRole("button", { name: /Confirm/ })).toBeNull();

  const booked = screen.getByRole("listitem", { name: "Bright two-bed flat near the river" });
  expect(within(booked).getByText("Booked")).toBeInTheDocument();
  expect(within(booked).getByText("Please confirm")).toBeInTheDocument();
  expect(within(booked).getByText("14 Jan 2027, 10:30 (30 minutes)")).toBeInTheDocument();
  expect(within(booked).getByText("15 Alder Court, London E14 9XY")).toBeInTheDocument();
  expect(within(booked).getByText("Ring flat 2")).toBeInTheDocument();

  const closed = screen.getByRole("listitem", { name: "Riverside studio" });
  expect(within(closed).getByText("Cancelled")).toBeInTheDocument();
  expect(within(closed).getByText("The listing has closed")).toBeInTheDocument();
  expect(within(closed).queryByRole("button")).toBeNull();
});

test("confirming and cancelling", async () => {
  signInAsApplicant();
  const calls: string[] = [];
  let cancelBody: unknown = null;
  server.use(
    http.post("*/api/v1/viewings/:id/confirm", ({ params }) => {
      calls.push(`confirm ${String(params.id)}`);
      return HttpResponse.json(viewingFixture({ id: String(params.id), status: "scheduled" }));
    }),
    http.post("*/api/v1/viewings/:id/cancel", async ({ params, request }) => {
      calls.push(`cancel ${String(params.id)}`);
      cancelBody = await request.json();
      return HttpResponse.json(viewingFixture({ id: String(params.id), status: "cancelled" }));
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/my-viewings" });
  const booked = await screen.findByRole("listitem", { name: "Bright two-bed flat near the river" });
  await userEvent.click(within(booked).getByRole("button", { name: "Confirm I can attend the viewing of Bright two-bed flat near the river" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Viewing confirmed");

  const requested = screen.getByRole("listitem", { name: "Garden flat" });
  await userEvent.click(within(requested).getByRole("button", { name: "Cancel the viewing of Garden flat" }));
  const dialog = screen.getByRole("dialog", { name: "Cancel this viewing?" });
  await userEvent.click(within(dialog).getByRole("button", { name: "Cancel viewing" }));
  expect(await screen.findByText("Viewing cancelled")).toBeInTheDocument();
  expect(calls).toEqual(["confirm v-booked", "cancel v-requested"]);
  expect(cancelBody).toEqual({ reason: "applicant_cancelled" });
});

test.each([
  ["confirm", "Confirm I can attend the viewing of Bright two-bed flat near the river", "This viewing is already finished or cancelled"],
  ["cancel", "Cancel the viewing of Bright two-bed flat near the river", "This viewing is already finished or cancelled"],
])("a refused %s refreshes the list so the buttons match", async (action, button, detail) => {
  let loads = 0;
  const cancelledNow = viewingListItem({ ...MINE[1], status: "cancelled", cancel_reason: "no_suitable_time", can_confirm: false, can_cancel: false });
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("applicant"))),
    http.get("*/api/v1/viewings", () => {
      loads += 1;
      return HttpResponse.json({ items: loads === 1 ? MINE : [MINE[0], cancelledNow, MINE[2]], next_cursor: null });
    }),
    http.post(`*/api/v1/viewings/:id/${action}`, () => HttpResponse.json({ type: "conflict", title: "Conflict", status: 409, detail }, { status: 409 })),
  );
  renderWithProviders(<AppRoutes />, { route: "/my-viewings" });
  const booked = await screen.findByRole("listitem", { name: "Bright two-bed flat near the river" });
  await userEvent.click(within(booked).getByRole("button", { name: button }));
  if (action === "cancel") {
    const dialog = screen.getByRole("dialog", { name: "Cancel this viewing?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel viewing" }));
  }
  expect(await screen.findByText(detail)).toBeInTheDocument();
  const refreshed = await screen.findByRole("listitem", { name: "Bright two-bed flat near the river" });
  await within(refreshed).findByText("Cancelled");
  expect(within(refreshed).queryByRole("button")).toBeNull();
  expect(loads).toBe(2);
});

test("no viewings yet", async () => {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("applicant"))));
  renderWithProviders(<AppRoutes />, { route: "/my-viewings" });
  expect(await screen.findByText("You haven't asked to view any properties yet")).toBeInTheDocument();
});

test("someone who applies to more than one advertiser is told whose viewings these are", async () => {
  const here = meFixture("applicant").memberships[0];
  const there = { ...here, id: "m-2", agency_id: "a-2", agency_name: "Harbour Homes", agency_kind: "self_managed" as const };
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("applicant", { memberships: [here, there] }))),
    http.get("*/api/v1/viewings", () => HttpResponse.json({ items: [], next_cursor: null })),
  );
  renderWithProviders(<AppRoutes />, { route: "/my-viewings" });
  const note = await screen.findByRole("note");
  expect(note).toHaveTextContent("These are your viewings with Prime Property Management only.");
  expect(note).toHaveTextContent("To see your viewings with Harbour Homes, open Profile and switch under Your workspaces.");
  expect(within(note).getByRole("link", { name: "Profile" })).toHaveAttribute("href", "/profile");
});

test("with one advertiser there is no switching note on viewings", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("applicant"))),
    http.get("*/api/v1/viewings", () => HttpResponse.json({ items: [], next_cursor: null })),
  );
  renderWithProviders(<AppRoutes />, { route: "/my-viewings" });
  expect(await screen.findByText(/You haven't/)).toBeInTheDocument();
  expect(screen.queryByRole("note")).toBeNull();
});
