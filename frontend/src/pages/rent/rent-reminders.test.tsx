import { onlineManager } from "@tanstack/react-query";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { delay, http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { meFixture, type Role } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";
import { REMINDER_SETTINGS_KEY } from "./ReminderSettings";

function signIn(role: Role) {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))));
}

const OFF = { enabled: false, before_days: 3, after_days: 3, final_days: 14, enabled_on: null };

async function openForm() {
  renderWithProviders(<AppRoutes />, { route: "/rent" });
  const card = await screen.findByRole("region", { name: "Rent reminders" });
  await userEvent.click(await within(card).findByRole("button", { name: "Change reminders" }));
  return card;
}

test("reminders are off until the managing side turns them on with its own timings", async () => {
  signIn("agency_staff");
  let saved: unknown = null;
  server.use(
    http.put("*/api/v1/rent/reminder-settings", async ({ request }) => {
      saved = await request.json();
      return HttpResponse.json({ enabled: true, before_days: 5, after_days: 3, final_days: 21, enabled_on: "2027-03-10" });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/rent" });
  const card = await screen.findByRole("region", { name: "Rent reminders" });
  expect(await within(card).findByText("Reminders are off")).toBeInTheDocument();
  // While off, nothing is described as being sent.
  expect(
    within(card).getByText(
      "Nothing is sent while reminders are off. Once they are on, tenants are reminded 3 days before rent is due, then 3 days and 14 days after it if it is not fully paid.",
    ),
  ).toBeInTheDocument();
  expect(within(card).queryByText(/Tenants get an email/)).not.toBeInTheDocument();

  await userEvent.click(within(card).getByRole("button", { name: "Change reminders" }));
  await userEvent.click(within(card).getByRole("checkbox", { name: "Send rent reminders to tenants" }));
  const before = within(card).getByRole("textbox", { name: "Days before the due date" });
  await userEvent.clear(before);
  await userEvent.type(before, "5");
  const last = within(card).getByRole("textbox", { name: "Days after the due date, last reminder" });
  await userEvent.clear(last);
  await userEvent.type(last, "21");
  await userEvent.click(within(card).getByRole("button", { name: "Save reminders" }));

  expect(await screen.findByRole("status")).toHaveTextContent("Reminder settings saved");
  expect(saved).toEqual({ enabled: true, before_days: 5, after_days: 3, final_days: 21 });
  expect(await within(card).findByText("On since 10 Mar 2027")).toBeInTheDocument();
  expect(
    within(card).getByText(
      "Tenants get an email and a notification 5 days before rent is due, then 3 days and 21 days after it if it is not fully paid. Emails never show amounts or dates.",
    ),
  ).toBeInTheDocument();
});

test("timings are checked before anything is sent", async () => {
  signIn("owner_landlord");
  let calls = 0;
  server.use(
    http.put("*/api/v1/rent/reminder-settings", () => {
      calls += 1;
      return HttpResponse.json(OFF);
    }),
  );
  const card = await openForm();
  const before = within(card).getByRole("textbox", { name: "Days before the due date" });
  await userEvent.clear(before);
  await userEvent.type(before, "0");
  const after = within(card).getByRole("textbox", { name: "Days after the due date" });
  await userEvent.clear(after);
  await userEvent.type(after, "14");
  await userEvent.click(within(card).getByRole("button", { name: "Save reminders" }));
  expect(within(card).getByText("Choose between 1 and 14 days")).toBeInTheDocument();
  expect(within(card).getByText("The last reminder must come later than the first one after the due date")).toBeInTheDocument();
  expect(calls).toBe(0);
});

test("a refused save shows the server's message and keeps what was typed", async () => {
  signIn("agency_admin");
  server.use(
    http.put("*/api/v1/rent/reminder-settings", () =>
      HttpResponse.json(
        { type: "validation-error", title: "Invalid request", status: 422, errors: [{ loc: ["body", "after_days"], msg: "Choose between 1 and 29 days" }] },
        { status: 422 },
      ),
    ),
  );
  const card = await openForm();
  const after = within(card).getByRole("textbox", { name: "Days after the due date" });
  await userEvent.clear(after);
  await userEvent.type(after, "7");
  await userEvent.click(within(card).getByRole("checkbox", { name: "Send rent reminders to tenants" }));
  await userEvent.click(within(card).getByRole("button", { name: "Save reminders" }));
  expect(await within(card).findByText("Choose between 1 and 29 days")).toBeInTheDocument();
  expect(after).toHaveValue("7");
  expect(within(card).getByRole("checkbox", { name: "Send rent reminders to tenants" })).toBeChecked();
});

test("a failed load shows an error, never that reminders are off", async () => {
  signIn("agency_staff");
  server.use(
    http.get("*/api/v1/rent/reminder-settings", () =>
      HttpResponse.json({ type: "about:blank", title: "Error", status: 500, detail: "Server error" }, { status: 500 }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/rent" });
  const card = await screen.findByRole("region", { name: "Rent reminders" });
  expect(await within(card).findByText("Couldn't load this reminder setup")).toBeInTheDocument();
  expect(within(card).queryByText("Reminders are off")).not.toBeInTheDocument();
});

test("rent has its own email switch and names its notifications", async () => {
  signIn("tenant");
  server.use(
    http.get("*/api/v1/me/notification-preferences", () =>
      HttpResponse.json({ categories: [{ category: "rent", email_enabled: true }] }),
    ),
    http.get("*/api/v1/me/notification-deliveries", () =>
      HttpResponse.json({
        items: [{ id: "d-1", type: "rent.unpaid", channel: "email", status: "sent", created_at: "2027-03-13T07:00:00Z" }],
        next_cursor: null,
      }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/profile" });
  expect(await screen.findByRole("checkbox", { name: "Email me about rent" })).toBeChecked();
  // The late rent alerts are in the app only: the email switch does not mention them.
  expect(screen.getByText("Reminders before and after rent is due")).toBeInTheDocument();
  expect(screen.queryByText(/late rent alerts/)).not.toBeInTheDocument();
  const recent = screen.getByRole("region", { name: "Recent emails" });
  expect(await within(recent).findByText("Rent payment not recorded")).toBeInTheDocument();
});

const DOWN = { type: "about:blank", title: "Error", status: 500, detail: "Server error" };
const ON = { ...OFF, enabled: true, enabled_on: "2027-03-01" };
const SWITCH = { name: "Send rent reminders to tenants" };

function countSaves() {
  const sent: unknown[] = [];
  server.use(
    http.put("*/api/v1/rent/reminder-settings", async ({ request }) => {
      sent.push(await request.json());
      return HttpResponse.json(OFF);
    }),
  );
  return sent;
}

test("a failed background refetch keeps what was typed and the saved settings", async () => {
  signIn("agency_staff");
  server.use(http.get("*/api/v1/rent/reminder-settings", () => HttpResponse.json(ON)));
  const { queryClient } = renderWithProviders(<AppRoutes />, { route: "/rent" });
  const card = await screen.findByRole("region", { name: "Rent reminders" });
  await userEvent.click(await within(card).findByRole("button", { name: "Change reminders" }));
  const before = within(card).getByRole("textbox", { name: "Days before the due date" });
  await userEvent.clear(before);
  await userEvent.type(before, "9");
  server.use(http.get("*/api/v1/rent/reminder-settings", () => HttpResponse.json(DOWN, { status: 500 })));
  await queryClient.invalidateQueries({ queryKey: REMINDER_SETTINGS_KEY });
  await waitFor(() => expect(queryClient.getQueryState(REMINDER_SETTINGS_KEY)?.status).toBe("error"));
  expect(before).toHaveValue("9");
  expect(within(card).getByRole("checkbox", SWITCH)).toBeChecked();
  await userEvent.click(within(card).getByRole("button", { name: "Cancel" }));
  expect(within(card).getByText("On since 01 Mar 2027")).toBeInTheDocument();
  expect(within(card).getByRole("alert")).toHaveTextContent("may be out of date");
  server.use(http.get("*/api/v1/rent/reminder-settings", () => HttpResponse.json(ON)));
  await userEvent.click(within(card).getByRole("button", { name: "Retry" }));
  await waitFor(() => expect(within(card).queryByRole("alert")).not.toBeInTheDocument());
});

test("a form opened on out-of-date settings cannot turn reminders off", async () => {
  signIn("agency_staff");
  const sent = countSaves();
  const card = await openForm();
  // Someone else turns reminders on after this form was opened.
  server.use(http.get("*/api/v1/rent/reminder-settings", () => HttpResponse.json(ON)));
  const before = within(card).getByRole("textbox", { name: "Days before the due date" });
  await userEvent.clear(before);
  await userEvent.type(before, "5");
  await userEvent.click(within(card).getByRole("button", { name: "Save reminders" }));
  expect(await within(card).findByRole("alert")).toHaveTextContent("have changed since you opened them");
  await userEvent.click(within(card).getByRole("button", { name: "Save reminders" }));
  expect(await within(card).findByRole("alert")).toHaveTextContent("have changed since you opened them");
  expect(sent).toEqual([]);
  expect(before).toHaveValue("5");
  await userEvent.click(within(card).getByRole("button", { name: "Cancel" }));
  await userEvent.click(within(card).getByRole("button", { name: "Change reminders" }));
  expect(within(card).getByRole("checkbox", SWITCH)).toBeChecked();
});

test("nothing is saved when the current settings cannot be checked", async () => {
  signIn("agency_staff");
  const sent = countSaves();
  const card = await openForm();
  server.use(http.get("*/api/v1/rent/reminder-settings", () => HttpResponse.json(DOWN, { status: 500 })));
  await userEvent.click(within(card).getByRole("checkbox", SWITCH));
  await userEvent.click(within(card).getByRole("button", { name: "Save reminders" }));
  expect(await within(card).findByRole("alert")).toHaveTextContent("Server error");
  expect(within(card).getByRole("checkbox", SWITCH)).toBeChecked();
  expect(sent).toEqual([]);
});

test("offline, a save fails at once and keeps what was typed", async () => {
  signIn("agency_staff");
  const card = await openForm();
  server.use(http.get("*/api/v1/rent/reminder-settings", () => HttpResponse.error()));
  const before = within(card).getByRole("textbox", { name: "Days before the due date" });
  await userEvent.clear(before);
  await userEvent.type(before, "5");
  onlineManager.setOnline(false);
  try {
    await userEvent.click(within(card).getByRole("button", { name: "Save reminders" }));
    expect(await within(card).findByRole("alert")).toHaveTextContent("Could not save the reminder settings");
    expect(within(card).getByRole("button", { name: "Save reminders" })).toBeEnabled();
    expect(before).toHaveValue("5");
  } finally {
    onlineManager.setOnline(true);
  }
});

test("the form cannot be cancelled while saving", async () => {
  signIn("agency_staff");
  server.use(http.put("*/api/v1/rent/reminder-settings", async () => delay("infinite")));
  const card = await openForm();
  await userEvent.click(within(card).getByRole("button", { name: "Save reminders" }));
  expect(within(card).getByRole("button", { name: "Cancel" })).toBeDisabled();
});

test("turning reminders off says so", async () => {
  signIn("agency_staff");
  server.use(http.get("*/api/v1/rent/reminder-settings", () => HttpResponse.json(ON)));
  const sent = countSaves();
  const card = await openForm();
  await userEvent.click(within(card).getByRole("checkbox", SWITCH));
  await userEvent.click(within(card).getByRole("button", { name: "Save reminders" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Reminder settings saved. Reminders are off");
  expect(sent).toEqual([{ enabled: false, before_days: 3, after_days: 3, final_days: 14 }]);
});

test("a single day is written as 1 day", async () => {
  signIn("agency_staff");
  server.use(http.get("*/api/v1/rent/reminder-settings", () => HttpResponse.json({ ...ON, before_days: 1, after_days: 1 })));
  renderWithProviders(<AppRoutes />, { route: "/rent" });
  const card = await screen.findByRole("region", { name: "Rent reminders" });
  expect(await within(card).findByText(/1 day before rent is due, then 1 day and 14 days after it/)).toBeInTheDocument();
});

test("the late payment alert is described only while reminders are on, with who receives it", async () => {
  signIn("agency_staff");
  server.use(http.get("*/api/v1/rent/reminder-settings", () => HttpResponse.json(ON)));
  const { unmount } = renderWithProviders(<AppRoutes />, { route: "/rent" });
  expect(
    await screen.findByText(
      /one notification in the app goes to the person who set up rent tracking for that tenancy, or to everyone who manages rent if that person no longer does/,
    ),
  ).toBeInTheDocument();
  unmount();

  server.use(http.get("*/api/v1/rent/reminder-settings", () => HttpResponse.json(OFF)));
  renderWithProviders(<AppRoutes />, { route: "/rent" });
  expect(await screen.findByText(/No late payment alerts are sent while reminders are off/)).toBeInTheDocument();
  expect(screen.queryByText(/one notification in the app/)).not.toBeInTheDocument();
});
