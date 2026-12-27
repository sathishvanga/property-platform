import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { meFixture, moveOutFixture, tenancyFixture, TENANCY_LIST, type Role } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

function signIn(role: Role, tenancy = tenancyFixture()) {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))),
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: TENANCY_LIST, next_cursor: null })),
    http.get("*/api/v1/tenancies/t-riverside", () => HttpResponse.json(tenancy)),
  );
}

test("an archived tenancy shows a badge and the read-only line, and offers no changes", async () => {
  signIn(
    "agency_staff",
    tenancyFixture({
      status: "ended",
      ended_on: "2026-11-30",
      end_reason: "notice_given",
      renewal_state: "ended",
      archived_at: "2027-02-01T09:00:00Z",
      can_renew: false,
    }),
  );
  server.use(
    http.get("*/api/v1/tenancies/t-riverside/move-out", () =>
      HttpResponse.json(moveOutFixture({ tenancy_status: "ended", archived: true, last_day: "2026-11-30", can_record_notice: false })),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  expect(await screen.findByText("Archived")).toBeInTheDocument();
  expect(screen.getByText("Archived on 01 Feb 2027. This tenancy is read-only.")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Archive tenancy" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Record notice" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Edit move-out details" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Forwarding address" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Start a renewal" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "End tenancy" })).not.toBeInTheDocument();
});

test("the end form never offers the renewed reason", async () => {
  signIn("agency_staff");
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=move-out" });
  await userEvent.click(await screen.findByRole("button", { name: "End tenancy" }));
  const dialog = screen.getByRole("dialog");
  expect(within(dialog).getByRole("option", { name: "Other" })).toBeInTheDocument();
  expect(within(dialog).queryByRole("option", { name: "Renewed" })).not.toBeInTheDocument();
});

test("a renewed tenancy shows Renewed and its last day cannot be changed or cancelled", async () => {
  signIn(
    "agency_staff",
    tenancyFixture({ ended_on: "2027-11-30", end_reason: "renewed", renewal_state: "renewed", renewal_tenancy_id: "t-next", can_renew: false }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=move-out" });
  expect(await screen.findByText(/This tenancy was renewed, so its last day is set by the renewal/)).toBeInTheDocument();
  expect(screen.getByText("Renewed")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Change the last day" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Cancel the scheduled end" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "End tenancy" })).not.toBeInTheDocument();
});

test("a renewed tenancy that already had a scheduled end offers nothing the server refuses", async () => {
  // Activity browser test F5: the end was set with the End form for the day before the renewal starts. Once
  // the renewal is active the old tenancy is renewed like any other, move-out record included.
  signIn(
    "agency_staff",
    tenancyFixture({ ended_on: "2027-11-30", end_reason: "renewed", renewal_state: "renewed", renewal_tenancy_id: "t-next", can_renew: false }),
  );
  server.use(
    http.get("*/api/v1/tenancies/t-riverside/move-out", () =>
      HttpResponse.json(
        moveOutFixture({ renewed: true, end_reason: "renewed", last_day: "2027-11-30", move_out_on: "2027-11-30", keys_note: "Two sets", can_record_notice: false }),
      ),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=move-out" });
  const moveOut = await screen.findByRole("region", { name: "Move-out" });
  expect(await within(moveOut).findByText("This tenancy was renewed: nobody is moving out.")).toBeInTheDocument();
  expect(within(moveOut).queryByText("Two sets")).not.toBeInTheDocument();
  expect(await screen.findByText(/This tenancy was renewed, so its last day is set by the renewal/)).toBeInTheDocument();
  for (const name of ["Change the last day", "Cancel the scheduled end", "End tenancy", "Edit move-out details", "Forwarding address", "Record notice", "Withdraw notice"]) {
    expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
  }
});

test("an earlier end kept by an active renewal cannot be changed or cancelled from the page", async () => {
  // Spec 9, D3: an end before the day the renewal needs is left alone, so somebody does move out
  // and the move-out record stays open; the server refuses any change to that last day.
  signIn(
    "agency_staff",
    tenancyFixture({ ended_on: "2027-10-31", end_reason: "notice_given", renewal_state: "renewed", renewal_tenancy_id: "t-next", can_renew: false }),
  );
  server.use(
    http.get("*/api/v1/tenancies/t-riverside/move-out", () =>
      HttpResponse.json(moveOutFixture({ open: true, end_reason: "notice_given", last_day: "2027-10-31", can_edit: true, can_record_notice: false })),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=move-out" });
  const end = await screen.findByRole("region", { name: "Scheduled end" });
  expect(within(end).getByText("Ends on 31 Oct 2027.")).toBeInTheDocument();
  expect(within(end).getByText(/Its renewal is active, so this last day cannot be changed or cancelled\./)).toBeInTheDocument();
  expect(within(end).queryByRole("button")).not.toBeInTheDocument();
  for (const name of ["Change the last day", "Cancel the scheduled end", "End tenancy", "Record notice"]) {
    expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
  }
  expect(await screen.findByRole("button", { name: "Edit move-out details" })).toBeInTheDocument();
});

test("the tenancies list filters archived tenancies and marks them", async () => {
  signIn("agency_staff");
  const seen: (string | null)[] = [];
  server.use(
    http.get("*/api/v1/tenancies", ({ request }) => {
      const archived = new URL(request.url).searchParams.get("archived");
      seen.push(archived);
      const items = archived === "true" ? [{ ...TENANCY_LIST[0], status: "ended" as const, archived: true }] : TENANCY_LIST;
      return HttpResponse.json({ items, next_cursor: null });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies" });
  await screen.findByText(TENANCY_LIST[0].property_address);
  expect(seen[0]).toBe("false");
  await userEvent.selectOptions(screen.getByLabelText("Show"), "archived");
  expect(await screen.findByText("Archived", { selector: "span" })).toBeInTheDocument();
  expect(seen).toContain("true");
  await userEvent.selectOptions(screen.getByLabelText("Show"), "all");
  await screen.findByText(TENANCY_LIST[0].property_address);
  expect(seen).toContain(null);
});

test("the tenancy category has its own email switch", async () => {
  signIn("tenant");
  renderWithProviders(<AppRoutes />, { route: "/profile" });
  expect(await screen.findByLabelText("Email me about tenancy renewals and move-out")).toBeInTheDocument();
  expect(screen.getByText("Fixed terms ending soon, notices and deposit returns")).toBeInTheDocument();
});
