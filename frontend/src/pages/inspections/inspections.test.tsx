import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { PROPERTY_LIST, TENANCY_LIST, inspectionFixture, inspectionItemFixture, meFixture, type Role } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

function signIn(role: Role) {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))));
}

const FUTURE = "2099-01-20";
const PAST = "2020-01-06";

test("the managing side sees its tabs, rows, filters and the properties due an inspection", async () => {
  signIn("agency_staff");
  const asked: URLSearchParams[] = [];
  server.use(
    http.get("*/api/v1/properties", () => HttpResponse.json({ items: PROPERTY_LIST, next_cursor: null })),
    http.get("*/api/v1/inspections", ({ request }) => {
      asked.push(new URL(request.url).searchParams);
      return HttpResponse.json({ items: [inspectionItemFixture({ latest_version: 2, tenant_response: "suits" })], next_cursor: null });
    }),
    http.get("*/api/v1/inspections/due-properties", () =>
      HttpResponse.json({ items: [{ property_id: "p-alder", address: "15 Alder Court, London E14 9XY", next_due_on: "2027-01-02" }], next_cursor: null }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/inspections" });
  const row = await screen.findByRole("link", { name: /INS-00001 · Routine inspection/ });
  expect(within(row).getByText("Scheduled")).toBeInTheDocument();
  expect(within(row).getByText("20 Jan 2027, 10:00 to 12:00 · Report v2 · Tenant: This time suits me")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Schedule an inspection" })).toHaveAttribute("href", "/inspections/new");
  const tabs = screen.getByRole("navigation", { name: "Inspection lists" });
  expect(within(tabs).getAllByRole("button").map((b) => b.textContent)).toEqual(["Upcoming", "Overdue", "Awaiting report", "Requests", "All", "Follow-ups"]);
  expect(asked[0].get("bucket")).toBe("upcoming");
  await userEvent.click(within(tabs).getByRole("button", { name: "Overdue" }));
  await vi.waitFor(() => expect(asked.at(-1)?.get("bucket")).toBe("overdue"));
  expect(await screen.findByText("15 Alder Court, London E14 9XY: inspection due since 02 Jan 2027")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Schedule" })).toHaveAttribute("href", "/inspections/new?property=p-alder");
  await userEvent.click(within(tabs).getByRole("button", { name: "All" }));
  await vi.waitFor(() => expect(asked.at(-1)?.has("bucket")).toBe(false));
  await userEvent.selectOptions(screen.getByLabelText("Status"), "missed");
  await vi.waitFor(() => expect(asked.at(-1)?.get("status")).toBe("missed"));
  await userEvent.selectOptions(screen.getByLabelText("Purpose"), "check_in");
  await vi.waitFor(() => expect(asked.at(-1)?.get("purpose")).toBe("check_in"));
});

test("landlords request and tenants see their two lists without filters or replies", async () => {
  signIn("landlord");
  const { unmount } = renderWithProviders(<AppRoutes />, { route: "/inspections" });
  expect(await screen.findByText("No inspections yet")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Request an inspection" })).toBeInTheDocument();
  const tabs = screen.getByRole("navigation", { name: "Inspection lists" });
  expect(within(tabs).getAllByRole("button").map((b) => b.textContent)).toEqual(["Upcoming", "Overdue", "To acknowledge", "Requests", "All", "Follow-ups"]);
  unmount();

  signIn("tenant");
  const asked: URLSearchParams[] = [];
  server.use(
    http.get("*/api/v1/inspections", ({ request }) => {
      asked.push(new URL(request.url).searchParams);
      return HttpResponse.json({ items: [inspectionItemFixture({ tenant_response: "suits" })], next_cursor: null });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/inspections" });
  const row = await screen.findByRole("link", { name: /INS-00001/ });
  expect(within(row).getByText("20 Jan 2027, 10:00 to 12:00")).toBeInTheDocument();
  expect(screen.queryByLabelText("Purpose")).toBeNull();
  expect(screen.queryByRole("link", { name: /an inspection/ })).toBeNull();
  const tenantTabs = screen.getByRole("navigation", { name: "Inspection lists" });
  await userEvent.click(within(tenantTabs).getByRole("button", { name: "Reports" }));
  await vi.waitFor(() => expect(asked.at(-1)?.get("status")).toBe("completed"));
});

test("people without inspections.view are refused and the menus follow the permission", async () => {
  signIn("applicant");
  const { unmount } = renderWithProviders(<AppRoutes />, { route: "/inspections" });
  expect(await screen.findByRole("heading", { name: "You don't have access to this page" })).toBeInTheDocument();
  unmount();
  signIn("owner_landlord");
  renderWithProviders(<AppRoutes />, { route: "/home" });
  const main = await screen.findByRole("navigation", { name: "Main" });
  const labels = within(main).getAllByRole("link").map((a) => a.textContent);
  expect(labels.indexOf("Inspections")).toBe(labels.indexOf("Agreements") + 1);
  expect(within(main).getByRole("link", { name: "Inspections" })).toHaveAttribute("href", "/inspections");
});

test("the managing side proposes a visit with the last message prefilled and the checks of the form", async () => {
  signIn("agency_admin");
  let sent: unknown = null;
  server.use(
    http.get("*/api/v1/properties", () => HttpResponse.json({ items: PROPERTY_LIST, next_cursor: null })),
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: TENANCY_LIST, next_cursor: null })),
    http.get("*/api/v1/inspections/last-message", () => HttpResponse.json({ notice_message: "Ring the bell twice." })),
    http.post("*/api/v1/inspections", async ({ request }) => {
      sent = await request.json();
      return HttpResponse.json(inspectionFixture({ id: "ins-new" }), { status: 201 });
    }),
  );
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/inspections/new" });
  expect(await screen.findByRole("heading", { name: "Schedule an inspection" })).toBeInTheDocument();
  expect(await screen.findByDisplayValue("Ring the bell twice.")).toBeInTheDocument();
  expect(screen.getByText("Include any notice or access details you need to give. The app does not add any legal wording.")).toBeInTheDocument();
  expect(screen.getByRole("note")).toHaveTextContent("The app does not check notice periods or give anyone a right of entry.");
  await user.selectOptions(screen.getByLabelText("Purpose"), "check_in");
  expect(screen.getByLabelText("Allow tenants to comment on reports")).toBeChecked(); // on for check-in (D14)
  await user.type(screen.getByLabelText("From (optional)"), "10:00");
  await user.click(screen.getByRole("button", { name: "Propose visit" }));
  expect(await screen.findByText("Choose a property")).toBeInTheDocument();
  expect(screen.getByText("Choose an active tenancy for this inspection")).toBeInTheDocument();
  expect(screen.getByText("Choose a date")).toBeInTheDocument();
  expect(screen.getByText("Enter both times, with the end after the start")).toBeInTheDocument();
  await user.selectOptions(screen.getByLabelText("Property"), "p-riverside");
  await user.selectOptions(await screen.findByLabelText("Tenancy"), "t-riverside");
  await user.type(screen.getByLabelText("To (optional)"), "12:00");
  await user.type(screen.getByLabelText("Date"), FUTURE);
  await user.click(screen.getByRole("button", { name: "Propose visit" }));
  await vi.waitFor(() => expect(sent).not.toBeNull());
  expect(sent).toEqual({
    property_id: "p-riverside",
    tenancy_id: "t-riverside",
    purpose: "check_in",
    purpose_label: "",
    planned_on: FUTURE,
    time_from: "10:00",
    time_to: "12:00",
    notice_message: "Ring the bell twice.",
    tenant_comments_enabled: true,
    request_note: "",
  });
});

test("a past date records an inspection that already took place without a message", async () => {
  signIn("agency_staff");
  let sent: Record<string, unknown> | null = null;
  server.use(
    http.get("*/api/v1/properties", () => HttpResponse.json({ items: PROPERTY_LIST, next_cursor: null })),
    http.post("*/api/v1/inspections", async ({ request }) => {
      sent = (await request.json()) as Record<string, unknown>;
      return HttpResponse.json(inspectionFixture({ id: "ins-past", status: "completed" }), { status: 201 });
    }),
  );
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/inspections/new?property=p-riverside" });
  await user.type(await screen.findByLabelText("Date"), PAST);
  expect(screen.getByRole("heading", { name: "Record an inspection that has already taken place" })).toBeInTheDocument();
  expect(screen.queryByLabelText("Message to the tenants")).toBeNull();
  expect(screen.getByText("Tenants are not notified about a past visit.")).toBeInTheDocument();
  await user.selectOptions(screen.getByLabelText("Purpose"), "other");
  await user.click(screen.getByRole("button", { name: "Record inspection" }));
  expect(await screen.findByText("Say what this inspection is for in up to 80 characters")).toBeInTheDocument();
  await user.type(screen.getByLabelText("What is it for?"), "Insurance survey");
  await user.click(screen.getByRole("button", { name: "Record inspection" }));
  await vi.waitFor(() => expect(sent).not.toBeNull());
  expect(sent).toMatchObject({ property_id: "p-riverside", purpose: "other", purpose_label: "Insurance survey", planned_on: PAST, notice_message: "" });
});

test("a landlord requests an inspection and sees the confirmation", async () => {
  signIn("landlord");
  let sent: unknown = null;
  server.use(
    http.get("*/api/v1/properties", () => HttpResponse.json({ items: PROPERTY_LIST, next_cursor: null })),
    http.post("*/api/v1/inspections", async ({ request }) => {
      sent = await request.json();
      return HttpResponse.json(inspectionFixture({ id: "ins-req", reference: "INS-00002", status: "requested", level: "landlord" }), { status: 201 });
    }),
  );
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/inspections/new" });
  expect(await screen.findByRole("heading", { name: "Request an inspection" })).toBeInTheDocument();
  expect(screen.getByRole("note")).toHaveTextContent(/^Your agent will arrange the visit\.$/); // no tenancy, so no tenants to contact
  await user.click(screen.getByRole("button", { name: "Send request" }));
  expect(await screen.findByText("Choose a property")).toBeInTheDocument();
  await user.selectOptions(screen.getByLabelText("Property"), "p-riverside");
  await user.type(screen.getByLabelText("Note for your agent (optional)"), "Damp in the bathroom");
  await user.click(screen.getByRole("button", { name: "Send request" }));
  expect(await screen.findByRole("heading", { name: "Request INS-00002 sent" })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "View request" })).toHaveAttribute("href", "/inspections/ins-req");
  expect(sent).toEqual({
    property_id: "p-riverside",
    tenancy_id: null,
    purpose: "routine",
    purpose_label: "",
    preferred_on: null,
    request_note: "Damp in the bathroom",
    notice_message: "",
  });
});

test("a landlord's request is for the property's active tenancy unless they choose no tenancy", async () => {
  signIn("landlord");
  const sent: Record<string, unknown>[] = [];
  server.use(
    http.get("*/api/v1/properties", () => HttpResponse.json({ items: PROPERTY_LIST, next_cursor: null })),
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: TENANCY_LIST, next_cursor: null })),
    http.post("*/api/v1/inspections", async ({ request }) => {
      sent.push((await request.json()) as Record<string, unknown>);
      return HttpResponse.json(inspectionFixture({ id: "ins-req", reference: "INS-00002", status: "requested", level: "landlord" }), { status: 201 });
    }),
  );
  const user = userEvent.setup();
  const { unmount } = renderWithProviders(<AppRoutes />, { route: "/inspections/new?property=p-riverside" });
  const tenancy = await screen.findByLabelText("Tenancy (optional)");
  await vi.waitFor(() => expect(tenancy).toHaveValue("t-riverside"));
  expect(screen.queryByText("Tenants will not be told about this visit")).toBeNull();
  expect(screen.getByText("Your agent will arrange the visit and contact the tenants.")).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Send request" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Your agent will arrange the visit and contact the tenants.");
  expect(sent[0]).toMatchObject({ property_id: "p-riverside", tenancy_id: "t-riverside" });
  unmount();

  renderWithProviders(<AppRoutes />, { route: "/inspections/new?property=p-riverside" });
  const again = await screen.findByLabelText("Tenancy (optional)");
  await vi.waitFor(() => expect(again).toHaveValue("t-riverside"));
  await user.selectOptions(again, "");
  expect(screen.getByText("Tenants will not be told about this visit")).toBeInTheDocument();
  expect(screen.queryByText(/contact the tenants/)).toBeNull();
  expect(screen.getByText("Your agent will arrange the visit.")).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Send request" }));
  expect(await screen.findByRole("status")).toHaveTextContent(/^Your agent will arrange the visit\.$/);
  expect(sent[1]).toMatchObject({ property_id: "p-riverside", tenancy_id: null });
});

test("the schedule form preselects the active tenancy for any purpose and says when tenants are not told", async () => {
  signIn("agency_staff");
  let sent: Record<string, unknown> | null = null;
  server.use(
    http.get("*/api/v1/properties", () => HttpResponse.json({ items: PROPERTY_LIST, next_cursor: null })),
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: TENANCY_LIST, next_cursor: null })),
    http.get("*/api/v1/inspections/last-message", () => HttpResponse.json({ notice_message: "Ring the bell twice." })),
    http.post("*/api/v1/inspections", async ({ request }) => {
      sent = (await request.json()) as Record<string, unknown>;
      return HttpResponse.json(inspectionFixture({ id: "ins-new" }), { status: 201 });
    }),
  );
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/inspections/new?property=p-riverside" });
  const tenancy = await screen.findByLabelText("Tenancy (optional)");
  await vi.waitFor(() => expect(tenancy).toHaveValue("t-riverside"));
  expect(await screen.findByDisplayValue("Ring the bell twice.")).toBeInTheDocument();
  await user.selectOptions(tenancy, "");
  expect(screen.getByText("Tenants will not be told about this visit")).toBeInTheDocument();
  expect(screen.queryByLabelText("Message to the tenants")).toBeNull();
  await user.type(screen.getByLabelText("Date"), FUTURE);
  await user.click(screen.getByRole("button", { name: "Propose visit" }));
  await vi.waitFor(() => expect(sent).not.toBeNull());
  expect(sent).toMatchObject({ property_id: "p-riverside", tenancy_id: null, purpose: "routine", notice_message: "" });
});

test("the schedule form says there is no tenant to tell once it knows the property has no active tenancy", async () => {
  signIn("agency_staff");
  let sent: Record<string, unknown> | null = null;
  let asked = false;
  let release = () => {};
  const held = new Promise<void>((resolve) => {
    release = resolve;
  });
  server.use(
    http.get("*/api/v1/properties", () => HttpResponse.json({ items: PROPERTY_LIST, next_cursor: null })),
    http.get("*/api/v1/tenancies", async () => {
      asked = true;
      await held;
      return HttpResponse.json({ items: [], next_cursor: null });
    }),
    http.get("*/api/v1/inspections/last-message", () => HttpResponse.json({ notice_message: "Ring the bell twice." })),
    http.post("*/api/v1/inspections", async ({ request }) => {
      sent = (await request.json()) as Record<string, unknown>;
      return HttpResponse.json(inspectionFixture({ id: "ins-new" }), { status: 201 });
    }),
  );
  const note = "There is no tenant to tell about this visit";
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/inspections/new?property=p-riverside" });
  expect(await screen.findByDisplayValue("Ring the bell twice.")).toBeInTheDocument();
  await vi.waitFor(() => expect(asked).toBe(true));
  expect(screen.queryByText(note)).toBeNull();
  release();
  expect(await screen.findByText(note)).toBeInTheDocument();
  expect(screen.queryByText("Tenants will not be told about this visit")).toBeNull();
  expect(screen.queryByLabelText("Message to the tenants")).toBeNull();
  await user.type(screen.getByLabelText("Date"), FUTURE);
  await user.click(screen.getByRole("button", { name: "Propose visit" }));
  await vi.waitFor(() => expect(sent).not.toBeNull());
  expect(sent).toMatchObject({ property_id: "p-riverside", tenancy_id: null, notice_message: "" });
});

test("scheduling a request starts from the preferred date", async () => {
  signIn("agency_staff");
  let sent: unknown = null;
  const requested = inspectionFixture({
    id: "ins-req",
    status: "requested",
    planned_on: null,
    time_from: null,
    time_to: null,
    request: { requested_by_name: "James Anderson", requested_by_me: false, preferred_on: FUTURE, note: "Damp" },
  });
  server.use(
    http.get("*/api/v1/inspections/:id", () => HttpResponse.json(requested)),
    http.get("*/api/v1/inspections/:id/updates", () => HttpResponse.json({ items: [], next_cursor: null })),
    http.post("*/api/v1/inspections/:id/schedule", async ({ request }) => {
      sent = await request.json();
      return HttpResponse.json(inspectionFixture({ id: "ins-req" }));
    }),
  );
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/inspections/new?request=ins-req" });
  expect(await screen.findByRole("heading", { name: "Schedule requested inspection" })).toBeInTheDocument();
  expect(screen.getByText(/Requested by James Anderson, preferred date 20 Jan 2099/)).toBeInTheDocument();
  expect(screen.getByLabelText("Date")).toHaveValue(FUTURE);
  await user.type(screen.getByLabelText("Message to the tenants"), "Ten o'clock");
  await user.click(screen.getByRole("button", { name: "Propose visit" }));
  await vi.waitFor(() => expect(sent).toEqual({ planned_on: FUTURE, time_from: null, time_to: null, notice_message: "Ten o'clock" }));
});

test("scheduling a request with no tenancy says tenants will not be told and sends no message", async () => {
  signIn("agency_staff");
  let sent: unknown = null;
  const requested = inspectionFixture({
    id: "ins-req",
    tenancy_id: null,
    status: "requested",
    planned_on: null,
    time_from: null,
    time_to: null,
    notice_message: "",
    request: { requested_by_name: "James Anderson", requested_by_me: false, preferred_on: FUTURE, note: "" },
  });
  server.use(
    http.get("*/api/v1/inspections/:id", () => HttpResponse.json(requested)),
    http.get("*/api/v1/inspections/:id/updates", () => HttpResponse.json({ items: [], next_cursor: null })),
    http.post("*/api/v1/inspections/:id/schedule", async ({ request }) => {
      sent = await request.json();
      return HttpResponse.json(inspectionFixture({ id: "ins-req" }));
    }),
  );
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/inspections/new?request=ins-req" });
  expect(await screen.findByText("Tenants will not be told about this visit")).toBeInTheDocument();
  expect(screen.queryByLabelText("Message to the tenants")).toBeNull();
  await user.click(screen.getByRole("button", { name: "Propose visit" }));
  await vi.waitFor(() => expect(sent).toEqual({ planned_on: FUTURE, time_from: null, time_to: null, notice_message: "" }));
});

test("the landlord request form offers no check-in or check-out, which need a tenancy", async () => {
  signIn("landlord");
  server.use(http.get("*/api/v1/properties", () => HttpResponse.json({ items: PROPERTY_LIST, next_cursor: null })));
  renderWithProviders(<AppRoutes />, { route: "/inspections/new" });
  const purpose = await screen.findByLabelText("Purpose");
  expect(within(purpose).getAllByRole("option").map((o) => o.textContent)).toEqual(["Routine inspection", "Other"]);
});

test("the chosen property stays among the options when the results do not hold it", async () => {
  signIn("agency_staff");
  const far = { ...PROPERTY_LIST[0], id: "p-far", address_line1: "9 Far Lane" };
  const sent: Record<string, unknown>[] = [];
  server.use(
    http.get("*/api/v1/properties", ({ request }) =>
      HttpResponse.json({ items: new URL(request.url).searchParams.get("q") ? [] : PROPERTY_LIST, next_cursor: null }),
    ),
    http.get("*/api/v1/properties/:id", () => HttpResponse.json(far)),
    http.post("*/api/v1/inspections", async ({ request }) => {
      sent.push((await request.json()) as Record<string, unknown>);
      return HttpResponse.json({}, { status: 500 });
    }),
  );
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/inspections/new?property=p-far" });
  const select = await screen.findByLabelText("Property");
  expect(await within(select).findByRole("option", { name: /9 Far Lane/ })).toBeInTheDocument();
  expect(select).toHaveValue("p-far");
  await user.selectOptions(select, "p-riverside");
  await user.type(screen.getByLabelText("Search by address"), "zzz");
  await vi.waitFor(() => expect(within(select).getAllByRole("option")).toHaveLength(2));
  expect(select).toHaveValue("p-riverside");
  await user.type(screen.getByLabelText("Date"), FUTURE);
  await user.click(screen.getByRole("button", { name: "Propose visit" }));
  await vi.waitFor(() => expect(sent[0]?.property_id).toBe("p-riverside"));
});

test("a property that cannot be read is never submitted unseen", async () => {
  signIn("landlord");
  server.use(http.get("*/api/v1/properties", () => HttpResponse.json({ items: PROPERTY_LIST, next_cursor: null })));
  server.use(http.get("*/api/v1/properties/:id", () => HttpResponse.json({}, { status: 404 })));
  renderWithProviders(<AppRoutes />, { route: "/inspections/new?property=p-gone" });
  await userEvent.click(await screen.findByRole("button", { name: "Send request" }));
  expect(await screen.findByText("Choose a property")).toBeInTheDocument();
});

test("a status chosen on All is not sent from other tabs", async () => {
  signIn("agency_staff");
  const asked: URLSearchParams[] = [];
  server.use(
    http.get("*/api/v1/properties", () => HttpResponse.json({ items: PROPERTY_LIST, next_cursor: null })),
    http.get("*/api/v1/inspections", ({ request }) => {
      asked.push(new URL(request.url).searchParams);
      return HttpResponse.json({ items: [], next_cursor: null });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/inspections?tab=all&status=missed" });
  expect(await screen.findByText("No inspections yet")).toBeInTheDocument();
  await vi.waitFor(() => expect(asked.at(-1)?.get("status")).toBe("missed"));
  await userEvent.click(screen.getByRole("button", { name: "Upcoming" }));
  await vi.waitFor(() => expect(asked.at(-1)?.get("bucket")).toBe("upcoming"));
  expect(asked.at(-1)?.has("status")).toBe(false);
});

test("a second visit in one session is prefilled with the newer last message", async () => {
  signIn("agency_staff");
  let message = "First message";
  server.use(
    http.get("*/api/v1/properties", () => HttpResponse.json({ items: PROPERTY_LIST, next_cursor: null })),
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: TENANCY_LIST, next_cursor: null })),
    http.get("*/api/v1/inspections/last-message", () => HttpResponse.json({ notice_message: message })),
    http.get("*/api/v1/inspections/:id", () => HttpResponse.json(inspectionFixture({ id: "ins-new" }))),
    http.get("*/api/v1/inspections/:id/updates", () => HttpResponse.json({ items: [], next_cursor: null })),
    http.post("*/api/v1/inspections", () => {
      message = "Second message";
      return HttpResponse.json(inspectionFixture({ id: "ins-new" }), { status: 201 });
    }),
  );
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/inspections/new?property=p-riverside" });
  expect(await screen.findByDisplayValue("First message")).toBeInTheDocument();
  await vi.waitFor(() => expect(screen.getByLabelText("Tenancy (optional)")).toHaveValue("t-riverside"));
  await user.type(screen.getByLabelText("Date"), FUTURE);
  await user.click(screen.getByRole("button", { name: "Propose visit" }));
  await screen.findByRole("heading", { name: /INS-00001/ }); // the form has its own Back link
  await user.click(screen.getByRole("link", { name: "Back" }));
  await user.click(await screen.findByRole("link", { name: "Schedule an inspection" }));
  expect(await screen.findByDisplayValue("Second message")).toBeInTheDocument();
});

test("a request that has already been scheduled opens the inspection, even from a cached copy", async () => {
  signIn("agency_staff");
  let current = inspectionFixture({
    status: "requested",
    planned_on: null,
    request: { requested_by_name: "James Anderson", requested_by_me: false, preferred_on: null, note: "" },
  });
  server.use(
    http.get("*/api/v1/inspections/:id", () => HttpResponse.json(current)),
    http.get("*/api/v1/inspections/:id/updates", () => HttpResponse.json({ items: [], next_cursor: null })),
  );
  renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1" });
  const link = await screen.findByRole("link", { name: "Schedule" });
  current = inspectionFixture();
  await userEvent.click(link);
  expect(await screen.findByRole("button", { name: "Change date" })).toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "Schedule requested inspection" })).toBeNull();
});

test("a preferred date in the past is refused in the request form", async () => {
  signIn("landlord");
  let calls = 0;
  server.use(
    http.get("*/api/v1/properties", () => HttpResponse.json({ items: PROPERTY_LIST, next_cursor: null })),
    http.post("*/api/v1/inspections", () => {
      calls += 1;
      return HttpResponse.json(inspectionFixture({ status: "requested" }), { status: 201 });
    }),
  );
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/inspections/new" });
  await screen.findByRole("heading", { name: "Request an inspection" });
  await user.selectOptions(await screen.findByLabelText("Property"), "p-riverside");
  const preferred = screen.getByLabelText("Preferred date (optional)");
  fireEvent.change(preferred, { target: { value: PAST } });
  await user.click(screen.getByRole("button", { name: "Send request" }));
  expect(preferred).toHaveAccessibleDescription("Choose today or a later date");
  expect(calls).toBe(0);
});
