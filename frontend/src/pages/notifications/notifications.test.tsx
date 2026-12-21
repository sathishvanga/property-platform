import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import type { components } from "@/api/schema";
import { AppRoutes } from "@/routes";
import { meFixture } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

type NotificationOut = components["schemas"]["NotificationOut"];

function entry(overrides: Partial<NotificationOut> = {}): NotificationOut {
  return {
    id: "n-1",
    type: "message.received",
    category: "messages",
    target_type: "conversation",
    target_id: "c-1",
    title: "New message about 24 Riverside Apartments, London E14 2AB: Boiler access",
    link: "/messages/c-1",
    read_at: null,
    created_at: "2027-01-14T10:30:00Z",
    ...overrides,
  };
}

const ENTRIES = [
  entry(),
  entry({
    id: "n-2",
    type: "agreement.released",
    category: "agreements",
    target_type: "agreement",
    target_id: "ag-1",
    title: "Your agreement for 24 Riverside Apartments, London E14 2AB is ready to sign",
    link: "/agreements",
    read_at: "2027-01-13T09:00:00Z",
    created_at: "2027-01-13T08:00:00Z",
  }),
  entry({ id: "n-3", title: "This item is no longer available", link: null, created_at: "2027-01-12T08:00:00Z" }),
];

function signIn(unread = 2) {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("tenant"))),
    http.get("*/api/v1/notifications/summary", () => HttpResponse.json({ unread, unread_messages: 1 })),
  );
}

test("the header bell shows the unread count and opens the notification centre", async () => {
  signIn();
  server.use(http.get("*/api/v1/notifications", () => HttpResponse.json({ items: ENTRIES, next_cursor: null })));
  renderWithProviders(<AppRoutes />, { route: "/home" });
  await userEvent.click(await screen.findByRole("link", { name: "Notifications, 2 unread" }));
  expect(await screen.findByRole("heading", { level: 1, name: "Notifications" })).toBeInTheDocument();
  const first = screen.getByRole("button", { name: /Boiler access/ });
  expect(within(first).getByText("New message · 14 Jan 2027, 10:30 · Unread")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: /ready to sign/ })).toHaveTextContent("Agreement ready to sign");
  // A target that is gone has no link and stays a plain entry.
  expect(screen.getByRole("button", { name: /no longer available/ })).toBeEnabled();
});

test("opening an entry marks it read and follows its link", async () => {
  signIn();
  const read: string[] = [];
  server.use(
    http.get("*/api/v1/notifications", () =>
      HttpResponse.json({ items: [{ ...ENTRIES[1], read_at: null }], next_cursor: null }),
    ),
    http.post("*/api/v1/notifications/:id/read", ({ params }) => {
      read.push(String(params.id));
      return new HttpResponse(null, { status: 204 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/notifications" });
  await userEvent.click(await screen.findByRole("button", { name: /ready to sign/ }));
  await vi.waitFor(() => expect(read).toEqual(["n-2"]));
  expect(await screen.findByRole("heading", { level: 1, name: "Your agreement" })).toBeInTheDocument();
});

test("unread filter and mark all as read", async () => {
  signIn();
  const asked: string[] = [];
  let markedAll = false;
  server.use(
    http.get("*/api/v1/notifications", ({ request }) => {
      asked.push(new URL(request.url).searchParams.get("unread") ?? "");
      return HttpResponse.json({ items: [ENTRIES[0]], next_cursor: null });
    }),
    http.post("*/api/v1/notifications/read-all", () => {
      markedAll = true;
      return new HttpResponse(null, { status: 204 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/notifications" });
  await screen.findByRole("button", { name: /Boiler access/ });
  await userEvent.selectOptions(screen.getByLabelText("Show"), "unread");
  await vi.waitFor(() => expect(asked).toContain("true"));
  await userEvent.click(screen.getByRole("button", { name: "Mark all as read" }));
  expect(await screen.findByRole("status")).toHaveTextContent("All notifications marked as read");
  expect(markedAll).toBe(true);
});

test("an empty centre says so", async () => {
  signIn(0);
  server.use(http.get("*/api/v1/notifications", () => HttpResponse.json({ items: [], next_cursor: null })));
  renderWithProviders(<AppRoutes />, { route: "/notifications" });
  expect(await screen.findByText("No notifications yet")).toBeInTheDocument();
  expect(screen.getByText("Updates about agreements, rent, messages, issues, complaints and inspections appear here.")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Notifications" })).toBeInTheDocument();
});

test("profile notification settings switch emails per category and list recent emails", async () => {
  signIn();
  let saved: unknown = null;
  server.use(
    http.get("*/api/v1/me/notification-preferences", () =>
      HttpResponse.json({
        categories: [
          { category: "agreements", email_enabled: true },
          { category: "messages", email_enabled: true },
        ],
      }),
    ),
    http.put("*/api/v1/me/notification-preferences", async ({ request }) => {
      saved = await request.json();
      return HttpResponse.json({
        categories: [
          { category: "agreements", email_enabled: true },
          { category: "messages", email_enabled: false },
        ],
      });
    }),
    http.get("*/api/v1/me/notification-deliveries", () =>
      HttpResponse.json({
        items: [
          { id: "d-1", type: "message.received", channel: "email", status: "suppressed", created_at: "2027-01-14T10:30:00Z" },
          { id: "d-2", type: "agreement.released", channel: "email", status: "sent", created_at: "2027-01-13T08:00:00Z" },
        ],
        next_cursor: null,
      }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/profile" });
  const messages = await screen.findByRole("checkbox", { name: "Email me about messages" });
  expect(messages).toBeChecked();
  expect(screen.getByRole("checkbox", { name: "Email me about agreements" })).toBeChecked();
  await userEvent.click(messages);
  expect(saved).toEqual({ categories: [{ category: "messages", email_enabled: false }] });
  expect(await screen.findByRole("status")).toHaveTextContent("Notification settings saved");
  expect(screen.getByRole("checkbox", { name: "Email me about messages" })).not.toBeChecked();
  const recent = screen.getByRole("region", { name: "Recent emails" });
  expect(within(recent).getByText("Email off")).toBeInTheDocument();
  expect(within(recent).getByText("Emailed")).toBeInTheDocument();
  expect(within(recent).getByText("Agreement ready to sign")).toBeInTheDocument();
});
