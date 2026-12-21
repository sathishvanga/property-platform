import { onlineManager } from "@tanstack/react-query";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { meFixture, rentAccountFixture, type Role } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

function signIn(role: Role) {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))));
}

const RENT = "*/api/v1/tenancies/t-riverside/rent";
const PAUSE = "*/api/v1/tenancies/t-riverside/rent/reminders";

test("the managing side pauses reminders with a note and resumes them", async () => {
  signIn("agency_staff");
  const sent: unknown[] = [];
  let account = rentAccountFixture({ tenancy_id: "t-riverside" });
  server.use(
    http.get(RENT, () => HttpResponse.json(account)),
    http.put(PAUSE, async ({ request }) => {
      const body = (await request.json()) as { paused: boolean; note: string };
      sent.push(body);
      account = rentAccountFixture({ tenancy_id: "t-riverside", reminders_paused: body.paused, reminders_pause_note: body.note });
      return HttpResponse.json(account);
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside/rent" });
  const summary = await screen.findByRole("region", { name: "Summary" });
  expect(within(summary).getByText("Not paused")).toBeInTheDocument();
  await userEvent.click(within(summary).getByRole("button", { name: "Pause reminders" }));
  const dialog = await screen.findByRole("dialog", { name: "Pause rent reminders?" });
  await userEvent.type(within(dialog).getByRole("textbox", { name: "Note (optional)" }), "  Payment plan agreed ");
  await userEvent.click(within(dialog).getByRole("button", { name: "Pause reminders" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Reminders paused");
  expect(sent[0]).toEqual({ paused: true, note: "Payment plan agreed" });
  expect(await within(summary).findByText("Paused: Payment plan agreed")).toBeInTheDocument();
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

  await userEvent.click(within(summary).getByRole("button", { name: "Resume reminders" }));
  expect(await within(summary).findByText("Not paused")).toBeInTheDocument();
  expect(sent[1]).toEqual({ paused: false, note: "" });
});

test("a failed pause keeps the note and says why", async () => {
  signIn("owner_landlord");
  server.use(
    http.get(RENT, () => HttpResponse.json(rentAccountFixture({ tenancy_id: "t-riverside" }))),
    http.put(PAUSE, () =>
      HttpResponse.json({ type: "conflict", title: "Conflict", status: 409, detail: "This rent record was removed under the retention policy" }, { status: 409 }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside/rent" });
  await userEvent.click(await screen.findByRole("button", { name: "Pause reminders" }));
  const dialog = await screen.findByRole("dialog", { name: "Pause rent reminders?" });
  const note = within(dialog).getByRole("textbox", { name: "Note (optional)" });
  await userEvent.type(note, "Away until May");
  await userEvent.click(within(dialog).getByRole("button", { name: "Pause reminders" }));
  expect(await within(dialog).findByText("This rent record was removed under the retention policy")).toBeInTheDocument();
  expect(note).toHaveValue("Away until May");
});

test("tenants and landlords never see the pause or its note", async () => {
  for (const role of ["tenant", "landlord"] as Role[]) {
    signIn(role);
    server.use(
      http.get(RENT, () =>
        HttpResponse.json(
          rentAccountFixture({ tenancy_id: "t-riverside", can_record: false, can_pause: false, reminders_paused: null, reminders_pause_note: null }),
        ),
      ),
    );
    const { unmount } = renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside/rent" });
    await screen.findByRole("region", { name: "Summary" });
    expect(screen.queryByText(/Reminders:/)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Pause reminders" })).not.toBeInTheDocument();
    unmount();
  }
});

test("offline, a pause fails at once and keeps the note", async () => {
  signIn("agency_staff");
  server.use(
    http.get(RENT, () => HttpResponse.json(rentAccountFixture({ tenancy_id: "t-riverside" }))),
    http.put(PAUSE, () => HttpResponse.error()),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside/rent" });
  await userEvent.click(await screen.findByRole("button", { name: "Pause reminders" }));
  const dialog = await screen.findByRole("dialog", { name: "Pause rent reminders?" });
  const note = within(dialog).getByRole("textbox", { name: "Note (optional)" });
  await userEvent.type(note, "Away until May");
  onlineManager.setOnline(false);
  try {
    await userEvent.click(within(dialog).getByRole("button", { name: "Pause reminders" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("Could not pause the reminders");
    expect(within(dialog).getByRole("button", { name: "Pause reminders" })).toBeEnabled();
    expect(note).toHaveValue("Away until May");
  } finally {
    onlineManager.setOnline(true);
  }
});

test("offline, a resume fails at once with a message", async () => {
  signIn("agency_staff");
  server.use(
    http.get(RENT, () => HttpResponse.json(rentAccountFixture({ tenancy_id: "t-riverside", reminders_paused: true }))),
    http.put(PAUSE, () => HttpResponse.error()),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside/rent" });
  const resume = await screen.findByRole("button", { name: "Resume reminders" });
  onlineManager.setOnline(false);
  try {
    await userEvent.click(resume);
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not resume the reminders");
    expect(resume).toBeEnabled();
  } finally {
    onlineManager.setOnline(true);
  }
});

test("a failed save refreshes the record, because the server may have taken it", async () => {
  signIn("agency_staff");
  let paused = true;
  server.use(
    http.get(RENT, () => HttpResponse.json(rentAccountFixture({ tenancy_id: "t-riverside", reminders_paused: paused }))),
    http.put(PAUSE, () => {
      paused = false;
      return HttpResponse.error();
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside/rent" });
  await userEvent.click(await screen.findByRole("button", { name: "Resume reminders" }));
  expect(await screen.findByText("Not paused")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Pause reminders" })).toBeInTheDocument();
});

test("a saved pause also refreshes the record", async () => {
  signIn("agency_staff");
  let reads = 0;
  server.use(
    http.get(RENT, () => {
      reads += 1;
      return HttpResponse.json(rentAccountFixture({ tenancy_id: "t-riverside", reminders_paused: reads > 1 }));
    }),
    http.put(PAUSE, () => HttpResponse.json(rentAccountFixture({ tenancy_id: "t-riverside", reminders_paused: true }))),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside/rent" });
  await userEvent.click(await screen.findByRole("button", { name: "Pause reminders" }));
  const dialog = await screen.findByRole("dialog", { name: "Pause rent reminders?" });
  await userEvent.click(within(dialog).getByRole("button", { name: "Pause reminders" }));
  await waitFor(() => expect(reads).toBe(2));
});

test("a note keeps its line breaks and wraps long words", async () => {
  signIn("agency_staff");
  server.use(
    http.get(RENT, () =>
      HttpResponse.json(rentAccountFixture({ tenancy_id: "t-riverside", reminders_paused: true, reminders_pause_note: "Plan agreed\nReview in May" })),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside/rent" });
  const line = await screen.findByText(/Plan agreed/);
  expect(line).toHaveClass("whitespace-pre-line", "break-words");
  expect(line.textContent).toContain("Plan agreed\nReview in May");
});

test.each([
  ["an ended tenancy", { tenancy_status: "ended" as const, can_pause: true }],
  ["a purged record", { purged: true, can_record: false, can_pause: false }],
])("no reminder line or button on %s", async (_, overrides) => {
  signIn("agency_staff");
  server.use(http.get(RENT, () => HttpResponse.json(rentAccountFixture({ tenancy_id: "t-riverside", reminders_paused: true, ...overrides }))));
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside/rent" });
  await screen.findByRole("region", { name: "Summary" });
  expect(screen.queryByText(/Reminders:/)).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /reminders/ })).not.toBeInTheDocument();
});
