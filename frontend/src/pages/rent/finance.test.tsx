import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { deductionFixture, landlordFixture, meFixture, statementFixture, type Role } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";
import type { components } from "@/api/schema";
import { periodProblems, type Landlord } from "./statements";

function signIn(role: Role) {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))));
}

test("period rules match the server", () => {
  expect(periodProblems("2027-03-01", "2027-03-11", "2027-03-10")).toEqual({ to: "Choose an end date on or before today" });
  expect(periodProblems("2027-03-05", "2027-03-01", "2027-03-10")).toEqual({ from: "The start date must be on or before the end date" });
  expect(periodProblems("2025-01-31", "2027-01-31", "2027-03-10")).toEqual({ to: "Choose a period of up to 24 months" });
  expect(periodProblems("2025-01-31", "2027-01-30", "2027-03-10")).toEqual({});
});

test("the managing side opens a landlord's statement with totals, marks and the record notice", async () => {
  signIn("agency_staff");
  const asked: string[] = [];
  server.use(
    http.get("*/api/v1/rent/landlords", () => HttpResponse.json([landlordFixture(), landlordFixture({ user_id: "u-sam", name: "Sam Second" })])),
    http.get("*/api/v1/rent/statements/:id", ({ request, params }) => {
      asked.push(`${String(params.id)}?${new URL(request.url).searchParams.toString()}`);
      return HttpResponse.json(statementFixture());
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/finance" });
  expect(await screen.findByRole("heading", { name: "Finance" })).toBeInTheDocument();
  expect(await screen.findByText("This statement is a record. It does not mean money has been sent.")).toBeInTheDocument();
  expect(asked[0]).toMatch(/^u-lorna\?from=\d{4}-\d{2}-01&to=\d{4}-\d{2}-\d{2}$/);
  const property = screen.getByRole("region", { name: "1 High Street, London E1 1AA" });
  expect(within(property).getByText("Shared with other landlords")).toBeInTheDocument();
  expect(within(property).getByText("RCT-00013")).toBeInTheDocument();
  expect(within(property).getAllByText("Reversed").length).toBeGreaterThan(0);
  expect(within(property).getByText("£1,665")).toBeInTheDocument();
  expect(screen.getByText(/Produced/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Print" })).toBeInTheDocument();

  await userEvent.selectOptions(screen.getByLabelText("Landlord"), "u-sam");
  await vi.waitFor(() => expect(asked.some((a) => a.startsWith("u-sam?"))).toBe(true));
});

test("a landlord sees only their own statement and cannot add deductions", async () => {
  signIn("landlord");
  server.use(
    http.get("*/api/v1/rent/landlords", () => HttpResponse.json([landlordFixture({ user_id: "00000000-0000-0000-0000-0000000000u1", name: "Emma Carter" })])),
    http.get("*/api/v1/rent/statements/:id", () =>
      HttpResponse.json(statementFixture({ can_add_deduction: false, properties: [{ ...statementFixture().properties[0], deductions: [deductionFixture({ can_reverse: false })] }] })),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/finance" });
  expect(await screen.findByText("This statement is a record. It does not mean money has been sent.")).toBeInTheDocument();
  expect(screen.queryByLabelText("Landlord")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Add a deduction" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /Reverse/ })).not.toBeInTheDocument();
});

test("a deduction is added with a request key and reversed with a reason", async () => {
  signIn("agency_staff");
  const sent: Record<string, unknown>[] = [];
  const reversed: Record<string, unknown>[] = [];
  server.use(
    http.get("*/api/v1/rent/landlords", () => HttpResponse.json([landlordFixture()])),
    http.get("*/api/v1/rent/statements/:id", () => HttpResponse.json(statementFixture())),
    http.post("*/api/v1/properties/p-1/rent-deductions", async ({ request }) => {
      sent.push((await request.json()) as Record<string, unknown>);
      return HttpResponse.json(deductionFixture({ id: "d-2", amount_pence: 9500 }), { status: 201 });
    }),
    http.post("*/api/v1/rent-deductions/d-1/reverse", async ({ request }) => {
      reversed.push((await request.json()) as Record<string, unknown>);
      return HttpResponse.json(deductionFixture({ reversed: true }));
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/finance" });
  await userEvent.click(await screen.findByRole("button", { name: "Add a deduction" }));
  const dialog = screen.getByRole("dialog", { name: "Add a deduction" });
  await userEvent.click(within(dialog).getByRole("button", { name: "Add deduction" }));
  expect(within(dialog).getByText("Choose what the deduction is for", { selector: "p" })).toBeInTheDocument();
  expect(within(dialog).getByText("Describe the deduction", { selector: "p" })).toBeInTheDocument();
  await userEvent.selectOptions(within(dialog).getByLabelText("For"), "repair");
  await userEvent.type(within(dialog).getByLabelText("Amount (£)"), "95");
  await userEvent.type(within(dialog).getByLabelText("Description"), "New tap");
  await userEvent.click(within(dialog).getByRole("button", { name: "Add deduction" }));
  expect(await screen.findByText("Deduction of £95 added")).toBeInTheDocument();
  expect(sent[0]).toMatchObject({ category: "repair", amount_pence: 9500, description: "New tap" });
  expect(String(sent[0].request_key)).toMatch(/^[0-9a-f-]{36}$/);

  await userEvent.click(screen.getByRole("button", { name: "Reverse deduction Management fee March" }));
  const reverse = screen.getByRole("dialog", { name: "Reverse this deduction?" });
  await userEvent.type(within(reverse).getByLabelText("Reason"), "Duplicate");
  await userEvent.click(within(reverse).getByRole("button", { name: "Reverse" }));
  expect(await screen.findByText("Deduction reversed")).toBeInTheDocument();
  expect(reversed).toEqual([{ reason: "Duplicate" }]);
});

test("tenants have no Finance page and never ask for statements", async () => {
  signIn("tenant");
  let asked = 0;
  server.use(http.get("*/api/v1/rent/landlords", () => {
    asked += 1;
    return HttpResponse.json([]);
  }));
  renderWithProviders(<AppRoutes />, { route: "/finance" });
  expect(await screen.findByRole("heading", { name: "You don't have access to this page" })).toBeInTheDocument();
  expect(asked).toBe(0);
});

test("the Rent page links to landlord statements and exports", async () => {
  signIn("agency_staff");
  renderWithProviders(<AppRoutes />, { route: "/rent" });
  expect(await screen.findByRole("link", { name: "Landlord statements and exports" })).toHaveAttribute("href", "/finance");
});

test("the landlord type is the statement's landlord list item", () => {
  expectTypeOf<Landlord>().toEqualTypeOf<components["schemas"]["StatementLandlordOut"]>();
});

test("only the statement prints: the filters card and the Exports card are hidden from print", async () => {
  signIn("agency_staff");
  server.use(
    http.get("*/api/v1/rent/landlords", () => HttpResponse.json([landlordFixture()])),
    http.get("*/api/v1/rent/statements/:id", () => HttpResponse.json(statementFixture())),
  );
  renderWithProviders(<AppRoutes />, { route: "/finance" });
  await screen.findByText("This statement is a record. It does not mean money has been sent.");
  expect(screen.getByRole("region", { name: "Statement" })).toHaveClass("print:hidden");
  expect(screen.getByRole("region", { name: "Exports" })).toHaveClass("print:hidden");
  expect(screen.getByRole("region", { name: "All properties" })).not.toHaveClass("print:hidden");
});
