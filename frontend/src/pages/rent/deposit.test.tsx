import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { formatDate } from "@/lib/format";
import { AppRoutes } from "@/routes";
import { depositFixture, evidenceFixture, meFixture, tenancyFixture, TENANCY_LIST, type Role } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

/** Signs in and serves the tenancy page and My tenancy (the active tenancy `t-riverside`). */
function signIn(role: Role) {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))),
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: TENANCY_LIST, next_cursor: null })),
    http.get("*/api/v1/tenancies/t-riverside", () => HttpResponse.json(tenancyFixture({ can_manage: role.startsWith("agency") }))),
  );
}

const DEPOSIT = "*/api/v1/tenancies/t-riverside/deposit";

/** The card once its load has settled (the spinner is gone). */
async function depositCard() {
  const region = await screen.findByRole("region", { name: "Deposit" });
  await waitFor(() => expect(within(region).queryByText("Loading")).not.toBeInTheDocument());
  return within(region);
}

test("the managing side records a deposit; the form checks the fields before sending", async () => {
  signIn("agency_staff");
  const sent: Record<string, unknown>[] = [];
  server.use(
    http.get(DEPOSIT, () => HttpResponse.json(depositFixture({ recorded: false, amount_pence: null, received_on: null, held_by: null, scheme_name: "", reference: "", note: "", unprotected_notice: false, updated_by: null, updated_at: null, can_record: true, can_edit: false, can_add_files: false }))),
    http.put(DEPOSIT, async ({ request }) => {
      sent.push((await request.json()) as Record<string, unknown>);
      return HttpResponse.json(depositFixture());
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=money" });
  const card = await depositCard();
  expect(card.getByText("No deposit recorded")).toBeInTheDocument();
  expect(card.getByText("A deposit is a record only: it does not change the rent balance.")).toBeInTheDocument();
  await userEvent.click(card.getByRole("button", { name: "Record the deposit" }));
  const dialog = screen.getByRole("dialog", { name: "Record the deposit" });
  expect(within(dialog).getByLabelText("Date received")).toHaveAttribute("max", "2027-03-10");
  expect(within(dialog).getByLabelText("Date received")).toHaveAttribute("min", "2026-01-01");
  await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
  expect(within(dialog).getByText(/Enter an amount between/)).toBeInTheDocument();
  expect(within(dialog).getByText("Choose who holds the deposit", { selector: "p" })).toBeInTheDocument();
  expect(sent).toHaveLength(0);

  await userEvent.type(within(dialog).getByLabelText("Amount (£)"), "1200");
  await userEvent.selectOptions(within(dialog).getByLabelText("Who holds it"), "scheme");
  await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
  expect(within(dialog).getByText("Enter the scheme name", { selector: "p" })).toBeInTheDocument();
  await userEvent.type(within(dialog).getByLabelText("Scheme name"), "Deposit Protection");
  await userEvent.type(within(dialog).getByLabelText("Reference (optional)"), " DP-0042 ");
  await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
  expect(await screen.findByText("Deposit saved")).toBeInTheDocument();
  expect(sent[0]).toMatchObject({ amount_pence: 120000, received_on: "2027-03-10", held_by: "scheme", scheme_name: "Deposit Protection", reference: "DP-0042", protected_on: null, information_given_on: null });
});

test("only the managing side sees Not recorded as protected; others read the record", async () => {
  signIn("agency_staff");
  server.use(http.get(DEPOSIT, () => HttpResponse.json(depositFixture())));
  const view = renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=money" });
  let card = await depositCard();
  expect(card.getByText("£1,200")).toBeInTheDocument();
  expect(card.getByText("Not recorded as protected")).toBeInTheDocument();
  expect(card.getByText("DP-0042")).toBeInTheDocument();
  expect(card.getByRole("button", { name: "Edit" })).toBeInTheDocument();
  view.unmount();

  signIn("landlord");
  server.use(http.get(DEPOSIT, () => HttpResponse.json(depositFixture({ unprotected_notice: false, can_edit: false, can_add_files: false }))));
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=money" });
  card = await depositCard();
  expect(card.queryByText("Not recorded as protected")).not.toBeInTheDocument();
  expect(card.getByText("Not recorded")).toBeInTheDocument();
  expect(card.queryByRole("button", { name: "Edit" })).not.toBeInTheDocument();
  expect(card.getByText("Paid with the first month")).toBeInTheDocument();
});

test("the date the deposit information was given is shown and checked", async () => {
  signIn("agency_staff");
  const sent: Record<string, unknown>[] = [];
  server.use(
    http.get(DEPOSIT, () => HttpResponse.json(depositFixture({ information_given_on: "2027-01-05" }))),
    http.put(DEPOSIT, async ({ request }) => {
      sent.push((await request.json()) as Record<string, unknown>);
      return HttpResponse.json(depositFixture());
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=money" });
  const card = await depositCard();
  expect(card.getByText("Information given on")).toBeInTheDocument();
  expect(card.getByText(formatDate("2027-01-05"))).toBeInTheDocument();
  await userEvent.click(card.getByRole("button", { name: "Edit" }));
  const dialog = screen.getByRole("dialog", { name: "Edit the deposit" });
  const given = within(dialog).getByLabelText("Deposit information given on (optional)");
  expect(given).toHaveValue("2027-01-05");
  expect(given).toHaveAttribute("max", "2027-03-10");
  fireEvent.change(given, { target: { value: "2026-12-31" } });
  await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
  expect(within(dialog).getByText("The date the information was given cannot be before the deposit was received", { selector: "p" })).toBeInTheDocument();
  expect(sent).toHaveLength(0);
  fireEvent.change(given, { target: { value: "2027-01-06" } });
  await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
  expect(await screen.findByText("Deposit saved")).toBeInTheDocument();
  expect(sent[0]).toMatchObject({ information_given_on: "2027-01-06" });
});

test("a failed load says so and offers Retry, never No deposit recorded", async () => {
  signIn("agency_staff");
  let calls = 0;
  server.use(
    http.get(DEPOSIT, () => {
      calls += 1;
      return calls === 1
        ? HttpResponse.json({ type: "about:blank", title: "Error", status: 500, detail: "Server error" }, { status: 500 })
        : HttpResponse.json(depositFixture());
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=money" });
  const card = await depositCard();
  expect(await card.findByText("Server error")).toBeInTheDocument();
  expect(card.queryByText("No deposit recorded")).not.toBeInTheDocument();
  await userEvent.click(card.getByRole("button", { name: "Retry" }));
  expect(await card.findByText("£1,200")).toBeInTheDocument();
});

test("certificate files are listed and new ones are added to the deposit", async () => {
  signIn("agency_staff");
  const { s3Upload } = await import("@/pages/listings/upload");
  vi.spyOn(s3Upload, "post").mockImplementation(async (_u, _f, onProgress) => onProgress(100));
  const linked: unknown[] = [];
  const certificate = evidenceFixture({ id: "f-cert", display_filename: "certificate.pdf", content_type: "application/pdf", has_thumbnail: false, width: null, height: null });
  server.use(
    http.get(DEPOSIT, () => HttpResponse.json(depositFixture({ files: linked.length ? [certificate] : [] }))),
    http.post(`${DEPOSIT}/files/presign`, () => HttpResponse.json({ file_id: "f-cert", upload: { url: "https://bucket.test/", fields: { key: "incoming/x" } }, max_bytes: 10485760 })),
    http.post("*/api/v1/evidence/:id/confirm", () => HttpResponse.json(certificate)),
    http.post(`${DEPOSIT}/files`, async ({ request }) => {
      linked.push(await request.json());
      return HttpResponse.json(depositFixture({ files: [certificate] }));
    }),
  );
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=money" });
  const card = await depositCard();
  await user.upload(card.getByLabelText("Add certificate files"), new File(["%PDF"], "certificate.pdf", { type: "application/pdf" }));
  await user.click(await card.findByRole("button", { name: "Add to the deposit" }));
  expect(await card.findByRole("list", { name: "Certificate files" })).toBeInTheDocument();
  expect(linked).toEqual([{ file_ids: ["f-cert"] }]);
});

test("My tenancy shows the deposit card to the tenant", async () => {
  signIn("tenant");
  server.use(http.get(DEPOSIT, () => HttpResponse.json(depositFixture({ unprotected_notice: false, can_edit: false, can_add_files: false, updated_by: "Agent" }))));
  renderWithProviders(<AppRoutes />, { route: "/tenancy?section=money" });
  const card = await depositCard();
  expect(card.getByText("£1,200")).toBeInTheDocument();
  expect(card.getByText("Not recorded")).toBeInTheDocument();
});

test("a double click on Add to the deposit sends one request", async () => {
  signIn("agency_staff");
  const { s3Upload } = await import("@/pages/listings/upload");
  vi.spyOn(s3Upload, "post").mockImplementation(async (_u, _f, onProgress) => onProgress(100));
  let posts = 0;
  const certificate = evidenceFixture({ id: "f-cert", display_filename: "certificate.pdf", content_type: "application/pdf", has_thumbnail: false, width: null, height: null });
  server.use(
    http.get(DEPOSIT, () => HttpResponse.json(depositFixture({ files: posts ? [certificate] : [] }))),
    http.post(`${DEPOSIT}/files/presign`, () => HttpResponse.json({ file_id: "f-cert", upload: { url: "https://bucket.test/", fields: { key: "incoming/x" } }, max_bytes: 10485760 })),
    http.post("*/api/v1/evidence/:id/confirm", () => HttpResponse.json(certificate)),
    http.post(`${DEPOSIT}/files`, async () => {
      posts += 1;
      await new Promise((r) => setTimeout(r, 50));
      return HttpResponse.json(depositFixture({ files: [certificate] }));
    }),
  );
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=money" });
  const card = await depositCard();
  await user.upload(card.getByLabelText("Add certificate files"), new File(["%PDF"], "certificate.pdf", { type: "application/pdf" }));
  const add = await card.findByRole("button", { name: "Add to the deposit" });
  await vi.waitFor(() => expect(add).toBeEnabled());
  await user.dblClick(add);
  await card.findByRole("list", { name: "Certificate files" });
  expect(posts).toBe(1);
});

test("a refused file does not stop the accepted ones being added", async () => {
  signIn("agency_staff");
  const { s3Upload } = await import("@/pages/listings/upload");
  vi.spyOn(s3Upload, "post").mockImplementation(async (_u, _f, onProgress) => onProgress(100));
  const sent: unknown[] = [];
  const good = evidenceFixture({ id: "f-good", display_filename: "good.pdf", content_type: "application/pdf", has_thumbnail: false, width: null, height: null });
  const bad = { ...good, id: "f-bad", display_filename: "bad.pdf", scan_status: "infected" as const };
  let n = 0;
  server.use(
    http.get(DEPOSIT, () => HttpResponse.json(depositFixture({ files: sent.length ? [good] : [] }))),
    http.post(`${DEPOSIT}/files/presign`, () => {
      n += 1;
      return HttpResponse.json({ file_id: n === 1 ? "f-good" : "f-bad", upload: { url: "https://bucket.test/", fields: { key: "incoming/x" } }, max_bytes: 10485760 });
    }),
    http.post("*/api/v1/evidence/:id/confirm", ({ params }) => HttpResponse.json(params.id === "f-good" ? good : bad)),
    http.post(`${DEPOSIT}/files`, async ({ request }) => {
      sent.push(await request.json());
      return HttpResponse.json(depositFixture({ files: [good] }));
    }),
  );
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=money" });
  const card = await depositCard();
  await user.upload(card.getByLabelText("Add certificate files"), [new File(["%PDF"], "good.pdf", { type: "application/pdf" }), new File(["%PDF"], "bad.pdf", { type: "application/pdf" })]);
  const add = await card.findByRole("button", { name: "Add to the deposit" });
  await vi.waitFor(() => expect(add).toBeEnabled());
  await user.click(add);
  await card.findByRole("list", { name: "Certificate files" });
  expect(sent).toEqual([{ file_ids: ["f-good"] }]);
});

test("a deposit carried over says so on both tenancies, and the renewal links to the earlier one", async () => {
  signIn("agency_staff");
  server.use(http.get(DEPOSIT, () => HttpResponse.json(depositFixture({ carried_to_renewal: true, can_edit: false }))));
  const { unmount } = renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=money" });
  const card = await depositCard();
  expect(await card.findByText("Carried over to the renewal")).toBeInTheDocument();
  expect(card.queryByRole("button", { name: "Edit" })).not.toBeInTheDocument();
  unmount();

  server.use(http.get(DEPOSIT, () => HttpResponse.json(depositFixture({ carried_from_earlier_tenancy: true, carried_from_tenancy_id: "t-old" }))));
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=money" });
  const renewal = await depositCard();
  expect(await renewal.findByRole("link", { name: "Open the earlier tenancy" })).toHaveAttribute("href", "/tenancies/t-old");
  expect(renewal.getByText(/Carried over from the tenancy this renews, where the certificate files stay\./)).toBeInTheDocument();
  expect(renewal.queryByText("Carried over to the renewal")).not.toBeInTheDocument();
});

test("a tenant on a renewal is told the deposit was carried over, with no link to the earlier tenancy", async () => {
  // Activity browser test F9: tenants are not sent the earlier tenancy's id, only that it was carried over.
  signIn("tenant");
  server.use(
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: TENANCY_LIST, next_cursor: null })),
    http.get("*/api/v1/tenancies/t-riverside", () => HttpResponse.json(tenancyFixture({ can_manage: false }))),
    http.get(DEPOSIT, () =>
      HttpResponse.json(depositFixture({ carried_from_earlier_tenancy: true, carried_from_tenancy_id: null, can_edit: false, can_add_files: false, unprotected_notice: false, updated_by: "Agent" })),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancy?section=money" });
  const card = await depositCard();
  expect(await card.findByText("Carried over from the tenancy this renews, where the certificate files stay.")).toBeInTheDocument();
  expect(card.queryByRole("link")).not.toBeInTheDocument();
  expect(card.queryByText("Carried over to the renewal")).not.toBeInTheDocument();
});
