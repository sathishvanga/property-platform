import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { agreementFileFixture, agreementFixture, meFixture, TENANCY_LIST, tenancyFixture } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

function asTenant() {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("tenant"))));
}

test("tenant sees the prototype My tenancy page", async () => {
  asTenant();
  const executed = agreementFileFixture({ id: "f-exec", kind: "executed", display_filename: "Signed AST.pdf", is_current: false });
  server.use(
    http.get("*/api/v1/tenancies/t-riverside/agreement", () =>
      HttpResponse.json(
        agreementFixture({ status: "completed", tenancy_status: "active", title: "Assured shorthold tenancy", files: [executed], executed_file_id: "f-exec" }),
      ),
    ),
    http.get("*/api/v1/tenancies", ({ request }) => {
      expect(new URL(request.url).searchParams.get("archived")).toBe("false");
      return HttpResponse.json({ items: TENANCY_LIST, next_cursor: null });
    }),
    http.get("*/api/v1/tenancies/t-riverside", () => HttpResponse.json(tenancyFixture({ can_manage: false }))),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancy" });
  expect(await screen.findByRole("heading", { level: 1, name: "My tenancy" })).toBeInTheDocument();
  expect(await screen.findByText("01 Dec 2026 to 30 Nov 2027")).toBeInTheDocument();
  const details = screen.getByRole("region", { name: "Tenancy details" });
  expect(within(details).getByText("Monthly rent")).toBeInTheDocument();
  expect(within(details).getByText("£1,850")).toBeInTheDocument();
  expect(within(details).getByText("England")).toBeInTheDocument();
  expect(within(details).getByText("30 days")).toBeInTheDocument();
  const docs = screen.getByRole("region", { name: "Your agreement" });
  expect(await within(docs).findByText("Your agreement is complete. You can download the final signed copy.")).toBeInTheDocument();
  expect(within(docs).getByRole("button", { name: "Download the final signed agreement" })).toBeInTheDocument();
  const property = screen.getByRole("region", { name: "Property information" });
  expect(within(property).getByText("24 Riverside Apartments, London E14 2AB")).toBeInTheDocument();
  expect(within(property).getByText("Flat")).toBeInTheDocument();
  const landlord = screen.getByRole("region", { name: "Landlord details" });
  expect(within(landlord).getByText("James Anderson")).toBeInTheDocument();
  expect(within(landlord).getByText("Through your landlord or agency")).toBeInTheDocument();
  expect(screen.getByText("Prime Property Management", { selector: "dd" })).toBeInTheDocument();
});

test("a periodic weekly tenancy is shown as such", async () => {
  asTenant();
  server.use(
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: TENANCY_LIST, next_cursor: null })),
    http.get("*/api/v1/tenancies/t-riverside", () =>
      HttpResponse.json(tenancyFixture({ end_date: null, rent_pence: 42500, rent_frequency: "weekly" })),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancy" });
  const details = await screen.findByRole("region", { name: "Tenancy details" });
  expect(await within(details).findByText("Weekly rent")).toBeInTheDocument();
  expect(within(details).getByText("£425")).toBeInTheDocument();
  expect(within(details).getByText("Periodic (no fixed end)")).toBeInTheDocument();
});

test("no active tenancy shows an explanation", async () => {
  asTenant();
  server.use(http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: [], next_cursor: null })));
  renderWithProviders(<AppRoutes />, { route: "/tenancy" });
  expect(await screen.findByText("You don't have a current tenancy")).toBeInTheDocument();
});

test("with two active tenancies the tenant can choose", async () => {
  asTenant();
  const second = { ...TENANCY_LIST[0], id: "t-canal", property_address: "Flat 3, Canal House, London N1 7AA", start_date: "2027-02-01" };
  server.use(
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: [second, TENANCY_LIST[0]], next_cursor: null })),
    http.get("*/api/v1/tenancies/t-riverside", () => HttpResponse.json(tenancyFixture())),
    http.get("*/api/v1/tenancies/t-canal", () =>
      HttpResponse.json(tenancyFixture({ id: "t-canal", property_address: "Flat 3, Canal House, London N1 7AA", start_date: "2027-02-01" })),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancy" });
  const select = await screen.findByLabelText("Tenancy");
  expect(select).toHaveValue("t-riverside");
  await userEvent.selectOptions(select, "t-canal");
  const property = await screen.findByRole("region", { name: "Property information" });
  expect(await within(property).findByText("Flat 3, Canal House, London N1 7AA")).toBeInTheDocument();
});

test("a tenant who opens an agency tenancy URL is sent to My tenancy", async () => {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("tenant"))));
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  await vi.waitFor(() => expect(screen.queryByRole("heading", { name: "You don't have access to this page" })).toBeNull());
  expect(await screen.findByRole("heading", { level: 1, name: /tenancy/i })).toBeInTheDocument();
});
