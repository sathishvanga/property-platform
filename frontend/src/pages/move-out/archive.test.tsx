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
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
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
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  expect(await screen.findByText(/This tenancy was renewed, so its last day is set by the renewal/)).toBeInTheDocument();
  expect(screen.getAllByText("Renewed").length).toBe(2); // the end reason and the Renewal card
  expect(screen.queryByRole("button", { name: "Change the last day" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Cancel the scheduled end" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "End tenancy" })).not.toBeInTheDocument();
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
