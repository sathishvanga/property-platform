import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { download, filenameOf } from "@/lib/download";
import { AppRoutes } from "@/routes";
import { landlordFixture, meFixture, statementFixture, type Role } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

function signIn(role: Role) {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))),
    http.get("*/api/v1/rent/landlords", () => HttpResponse.json([landlordFixture()])),
    http.get("*/api/v1/rent/statements/:id", () => HttpResponse.json(statementFixture())),
  );
}

function csv(name: string) {
  return new HttpResponse("\ufeffDate received\r\n", {
    headers: { "Content-Type": "text/csv; charset=utf-8", "Content-Disposition": `attachment; filename="${name}"; filename*=UTF-8''${name}` },
  });
}

test("the file name comes from Content-Disposition", () => {
  const r = new Response("", { headers: { "Content-Disposition": "attachment; filename=\"a.csv\"; filename*=UTF-8''b%20c.csv" } });
  expect(filenameOf(r, "x.csv")).toBe("b c.csv");
  expect(filenameOf(new Response(""), "x.csv")).toBe("x.csv");
});

test("payments are exported for the chosen period and saved with the server's name", async () => {
  signIn("agency_staff");
  const save = vi.spyOn(download, "save").mockImplementation(() => {});
  const asked: string[] = [];
  server.use(
    http.get("*/api/v1/rent/exports/payments", ({ request }) => {
      asked.push(new URL(request.url).searchParams.toString());
      return csv("rent-payments-2027-03-01-to-2027-03-10.csv");
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/finance" });
  const card = within(await screen.findByRole("region", { name: "Exports" }));
  await userEvent.selectOptions(card.getByLabelText("What to export"), "payments");
  await userEvent.click(card.getByRole("button", { name: "Download CSV" }));
  await vi.waitFor(() => expect(save).toHaveBeenCalledTimes(1));
  expect(save.mock.calls[0][1]).toBe("rent-payments-2027-03-01-to-2027-03-10.csv");
  expect(asked[0]).toMatch(/^from=\d{4}-\d{2}-01&to=\d{4}-\d{2}-\d{2}$/);
});

test("arrears take one date and a refused export shows the server's message", async () => {
  signIn("agency_staff");
  vi.spyOn(download, "save").mockImplementation(() => {});
  server.use(
    http.get("*/api/v1/rent/exports/arrears", () =>
      HttpResponse.json(
        { type: "validation-error", title: "Invalid", status: 422, errors: [{ loc: ["query", "on"], msg: "This export has more than 50,000 rows. Choose a shorter period." }] },
        { status: 422 },
      ),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/finance" });
  const card = within(await screen.findByRole("region", { name: "Exports" }));
  await userEvent.selectOptions(card.getByLabelText("What to export"), "arrears");
  expect(card.getByLabelText("On")).toBeInTheDocument();
  expect(card.queryByLabelText("From")).not.toBeInTheDocument();
  await userEvent.click(card.getByRole("button", { name: "Download CSV" }));
  expect(await card.findByText("This export has more than 50,000 rows. Choose a shorter period.")).toBeInTheDocument();
});

test("the statement downloads as CSV for its landlord and period", async () => {
  signIn("landlord");
  const save = vi.spyOn(download, "save").mockImplementation(() => {});
  server.use(http.get("*/api/v1/rent/statements/:id/export", () => csv("landlord-statement-2027-03-01-to-2027-03-10.csv")));
  renderWithProviders(<AppRoutes />, { route: "/finance" });
  await userEvent.click(await screen.findByRole("button", { name: "Download as CSV" }));
  await vi.waitFor(() => expect(save).toHaveBeenCalledTimes(1));
  expect(save.mock.calls[0][1]).toBe("landlord-statement-2027-03-01-to-2027-03-10.csv");
});

describe("London date", () => {
  const zone = process.env.TZ;
  beforeEach(() => {
    process.env.TZ = "Asia/Kolkata";
    vi.useFakeTimers({ toFake: ["Date"] });
    // 00:30 on 6 Dec in India, 19:00 on 5 Dec in London.
    vi.setSystemTime(new Date("2026-12-05T19:00:00Z"));
  });
  afterEach(() => {
    vi.useRealTimers();
    if (zone === undefined) delete process.env.TZ;
    else process.env.TZ = zone;
  });

  test("the export defaults and date limits use London's date, not the browser's", async () => {
    signIn("agency_staff");
    const asked: string[] = [];
    server.use(
      http.get("*/api/v1/rent/exports/payments", ({ request }) => {
        asked.push(new URL(request.url).searchParams.toString());
        return csv("rent-payments.csv");
      }),
    );
    vi.spyOn(download, "save").mockImplementation(() => {});
    renderWithProviders(<AppRoutes />, { route: "/finance" });
    const card = within(await screen.findByRole("region", { name: "Exports" }));
    expect(card.getByLabelText("To")).toHaveValue("2026-12-05");
    expect(card.getByLabelText("To")).toHaveAttribute("max", "2026-12-05");
    await userEvent.selectOptions(card.getByLabelText("What to export"), "payments");
    await userEvent.click(card.getByRole("button", { name: "Download CSV" }));
    await vi.waitFor(() => expect(asked).toHaveLength(1));
    expect(asked[0]).toBe("from=2026-12-01&to=2026-12-05");
  });
});
