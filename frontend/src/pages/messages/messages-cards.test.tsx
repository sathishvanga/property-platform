import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import {
  TENANCY_LIST,
  agreementFixture,
  agreementListItem,
  conversationFixture,
  conversationItemFixture,
  meFixture,
  propertyFixture,
  tenancyFixture,
  type Role,
} from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

function signIn(role: Role) {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))));
}

test("the property page lists its conversations and starts one about the property", async () => {
  signIn("agency_staff");
  const asked: string[] = [];
  let sent: unknown = null;
  server.use(
    http.get("*/api/v1/properties/p-riverside", () => HttpResponse.json(propertyFixture())),
    http.get("*/api/v1/conversations", ({ request }) => {
      asked.push(new URL(request.url).searchParams.get("property_id") ?? "");
      return HttpResponse.json({ items: [conversationItemFixture()], next_cursor: null });
    }),
    http.post("*/api/v1/conversations", async ({ request }) => {
      sent = await request.json();
      return HttpResponse.json(conversationFixture({ id: "c-roof", kind: "property", subject: "Roof" }), { status: 201 });
    }),
    http.get("*/api/v1/conversations/:id", () => HttpResponse.json(conversationFixture({ id: "c-roof", kind: "property", subject: "Roof" }))),
    http.get("*/api/v1/conversations/:id/messages", () => HttpResponse.json({ items: [], next_cursor: null })),
    http.post("*/api/v1/conversations/:id/read", () => new HttpResponse(null, { status: 204 })),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside?section=activity" });
  const card = await screen.findByRole("region", { name: "Messages" });
  const row = await within(card).findByRole("link", { name: /Boiler access/ });
  expect(row).toHaveAttribute("href", "/messages/c-boiler");
  expect(within(row).getByText("2 unread")).toBeInTheDocument();
  expect(asked).toContain("p-riverside");
  await userEvent.click(within(card).getByRole("button", { name: "Start a conversation" }));
  const dialog = await screen.findByRole("dialog", { name: "New conversation" });
  expect(within(dialog).queryByLabelText("About")).toBeNull();
  expect(within(dialog).queryByLabelText("Property")).toBeNull();
  await userEvent.type(within(dialog).getByLabelText("Subject"), "Roof");
  await userEvent.type(within(dialog).getByLabelText("Message"), "The roof leaks");
  await userEvent.click(within(dialog).getByRole("button", { name: "Send" }));
  expect(await screen.findByRole("heading", { level: 1, name: "Roof" })).toBeInTheDocument();
  expect(sent).toEqual({ kind: "property", tenancy_id: null, property_id: "p-riverside", subject: "Roof", body: "The roof leaks" });
});

test("an archived property shows its conversations but starts none", async () => {
  signIn("landlord");
  server.use(http.get("*/api/v1/properties/p-riverside", () => HttpResponse.json(propertyFixture({ archived_at: "2027-01-01T00:00:00Z", can_manage: false }))));
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside?section=activity" });
  const card = await screen.findByRole("region", { name: "Messages" });
  expect(await within(card).findByText("No conversations yet.")).toBeInTheDocument();
  expect(within(card).queryByRole("button", { name: "Start a conversation" })).toBeNull();
});

test("tenancy conversations are on the tenancy page for the managing side only", async () => {
  signIn("agency_staff");
  server.use(http.get("*/api/v1/tenancies/t-riverside", () => HttpResponse.json(tenancyFixture())));
  const { unmount } = renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=activity" });
  const card = await screen.findByRole("region", { name: "Messages" });
  expect(within(card).getByRole("button", { name: "Start a conversation" })).toBeInTheDocument();
  unmount();

  signIn("landlord");
  server.use(http.get("*/api/v1/tenancies/t-riverside", () => HttpResponse.json(tenancyFixture({ can_manage: false }))));
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=activity" });
  expect(await screen.findByRole("region", { name: "Activity" })).toBeInTheDocument();
  expect(screen.queryByRole("region", { name: "Messages" })).toBeNull();
});

test("an ended tenancy keeps its history but starts no conversation", async () => {
  signIn("agency_admin");
  server.use(http.get("*/api/v1/tenancies/t-riverside", () => HttpResponse.json(tenancyFixture({ status: "ended", ended_on: "2027-06-01", end_reason: "other" }))));
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=activity" });
  const card = await screen.findByRole("region", { name: "Messages" });
  expect(within(card).queryByRole("button", { name: "Start a conversation" })).toBeNull();
});

test("My tenancy has a Messages card for the tenant", async () => {
  signIn("tenant");
  server.use(
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: TENANCY_LIST, next_cursor: null })),
    http.get("*/api/v1/tenancies/t-riverside", () => HttpResponse.json(tenancyFixture({ can_manage: false }))),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancy?section=activity" });
  const card = await screen.findByRole("region", { name: "Messages" });
  expect(within(card).getByRole("button", { name: "Message the agent" })).toBeInTheDocument();
  expect(within(card).getByRole("link", { name: "View all messages" })).toHaveAttribute("href", "/messages");
});

test("in a self-managed workspace the My tenancy button messages the owner", async () => {
  const me = meFixture("tenant");
  server.use(
    http.get("*/api/v1/auth/me", () =>
      HttpResponse.json({ ...me, memberships: me.memberships.map((m) => ({ ...m, agency_name: "Lorna's lets", agency_kind: "self_managed" as const })) }),
    ),
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: TENANCY_LIST, next_cursor: null })),
    http.get("*/api/v1/tenancies/t-riverside", () => HttpResponse.json(tenancyFixture({ can_manage: false }))),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancy?section=activity" });
  const card = await screen.findByRole("region", { name: "Messages" });
  expect(within(card).getByRole("button", { name: "Message the owner" })).toBeInTheDocument();
  expect(within(card).queryByRole("button", { name: "Message the agent" })).toBeNull();
});

test("an applicant on a draft tenancy reads its conversations from Your agreement but starts none", async () => {
  signIn("applicant");
  const asked: string[] = [];
  server.use(
    http.get("*/api/v1/agreements", () => HttpResponse.json({ items: [agreementListItem()], next_cursor: null })),
    http.get("*/api/v1/tenancies/t-riverside/agreement", () => HttpResponse.json(agreementFixture())),
    http.get("*/api/v1/conversations", ({ request }) => {
      asked.push(new URL(request.url).searchParams.get("tenancy_id") ?? "");
      return HttpResponse.json({ items: [conversationItemFixture()], next_cursor: null });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/agreements" });
  const card = await screen.findByRole("region", { name: "Messages" });
  expect(await within(card).findByRole("link", { name: /Boiler access/ })).toHaveAttribute("href", "/messages/c-boiler");
  expect(asked).toContain("t-riverside");
  expect(within(card).queryByRole("button")).toBeNull();
  // Owner decision 2 and plan note 9: no Messages menu entry for applicants.
  const main = screen.getByRole("navigation", { name: "Main" });
  expect(within(main).queryByRole("link", { name: /Messages/ })).toBeNull();
});

test("the Messages menu entry shows unread message notifications", async () => {
  signIn("tenant");
  server.use(http.get("*/api/v1/notifications/summary", () => HttpResponse.json({ unread: 5, unread_messages: 3 })));
  renderWithProviders(<AppRoutes />, { route: "/home" });
  const main = await screen.findByRole("navigation", { name: "Main" });
  const messages = within(main).getByRole("link", { name: /Messages/ });
  expect(await within(messages).findByLabelText("3 unread")).toHaveTextContent("3");
  expect(screen.getByRole("link", { name: "Notifications, 5 unread" })).toBeInTheDocument();
});
