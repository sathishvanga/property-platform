import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import type { components } from "@/api/schema";
import { externalRedirect } from "@/auth/externalRedirect";
import { s3Upload } from "@/pages/listings/upload";
import { AppRoutes } from "@/routes";
import {
  TENANCY_LIST,
  conversationFixture,
  conversationItemFixture,
  meFixture,
  messageFixture,
  type Role,
} from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

type Schemas = components["schemas"];
function signIn(role: Role) {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))));
}

function thread(c: Schemas["ConversationOut"], pages: Record<string, Schemas["MessageOut"][]>, next: Record<string, string | null> = {}) {
  const reads: string[] = [];
  server.use(
    http.get("*/api/v1/conversations/:id", () => HttpResponse.json(c)),
    http.get("*/api/v1/conversations/:id/messages", ({ request }) => {
      const before = new URL(request.url).searchParams.get("before") ?? "";
      return HttpResponse.json({ items: pages[before] ?? [], next_cursor: next[before] ?? null });
    }),
    http.post("*/api/v1/conversations/:id/read", ({ params }) => {
      reads.push(String(params.id));
      return new HttpResponse(null, { status: 204 });
    }),
  );
  return reads;
}

test("the list shows conversations with unread counts and filters to unread", async () => {
  signIn("tenant");
  const asked: string[] = [];
  server.use(
    http.get("*/api/v1/conversations", ({ request }) => {
      asked.push(new URL(request.url).searchParams.get("unread") ?? "");
      return HttpResponse.json({
        items: [conversationItemFixture(), conversationItemFixture({ id: "c-keys", subject: "Keys", unread_count: 0, writable: false, last_sender_role: "Agent" })],
        next_cursor: null,
      });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/messages" });
  const boiler = await screen.findByRole("link", { name: /Boiler access/ });
  expect(within(boiler).getByText("2 unread")).toBeInTheDocument();
  expect(within(boiler).getByText("Tenant · 14 Jan 2027, 10:30")).toBeInTheDocument();
  expect(within(screen.getByRole("link", { name: /Keys/ })).getByText("Agent · 14 Jan 2027, 10:30 · Closed")).toBeInTheDocument();
  await userEvent.selectOptions(screen.getByLabelText("Show"), "unread");
  await vi.waitFor(() => expect(asked).toContain("true"));
});

test("a tenant starts a conversation about their tenancy", async () => {
  signIn("tenant");
  let sent: unknown = null;
  thread(conversationFixture({ id: "c-new" }), { "": [messageFixture({ id: "m-new", sender: { name: "Emma Carter", role_label: "Tenant", is_me: true } })] });
  server.use(
    http.get("*/api/v1/conversations", () => HttpResponse.json({ items: [], next_cursor: null })),
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: TENANCY_LIST, next_cursor: null })),
    http.post("*/api/v1/conversations", async ({ request }) => {
      sent = await request.json();
      return HttpResponse.json(conversationFixture({ id: "c-new" }), { status: 201 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/messages" });
  expect(await screen.findByText("No conversations yet")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "New conversation" }));
  const dialog = await screen.findByRole("dialog", { name: "New conversation" });
  expect(within(dialog).queryByLabelText("About")).toBeNull();
  expect(await within(dialog).findByLabelText("Tenancy")).toHaveDisplayValue("24 Riverside Apartments, London E14 2AB");
  await userEvent.type(within(dialog).getByLabelText("Subject"), "Boiler access");
  await userEvent.type(within(dialog).getByLabelText("Message"), "Can someone look at the boiler?");
  await userEvent.click(within(dialog).getByRole("button", { name: "Send" }));
  expect(await screen.findByRole("heading", { level: 1, name: "Boiler access" })).toBeInTheDocument();
  expect(sent).toEqual({
    kind: "tenancy",
    tenancy_id: "t-riverside",
    property_id: null,
    subject: "Boiler access",
    body: "Can someone look at the boiler?",
  });
});

test("the managing side chooses the kind; validation errors show on the fields", async () => {
  signIn("agency_staff");
  server.use(
    http.get("*/api/v1/conversations", () => HttpResponse.json({ items: [], next_cursor: null })),
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: TENANCY_LIST, next_cursor: null })),
    http.get("*/api/v1/properties", () =>
      HttpResponse.json({ items: [{ id: "p-alder", address_line1: "15 Alder Court", town: "London", postcode: "E14 9XY" }], next_cursor: null }),
    ),
    http.post("*/api/v1/conversations", () =>
      HttpResponse.json(
        { type: "validation-error", title: "Invalid request", status: 422, errors: [{ loc: ["body", "subject"], msg: "Enter a subject of up to 120 characters" }] },
        { status: 422 },
      ),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/messages" });
  await userEvent.click(await screen.findByRole("button", { name: "New conversation" }));
  const dialog = await screen.findByRole("dialog", { name: "New conversation" });
  await userEvent.selectOptions(within(dialog).getByLabelText("About"), "property");
  expect(await within(dialog).findByLabelText("Property")).toHaveDisplayValue("15 Alder Court, London E14 9XY");
  expect(within(dialog).getByText(/landlords of this property/)).toBeInTheDocument();
  await userEvent.type(within(dialog).getByLabelText("Message"), "Roof");
  await userEvent.click(within(dialog).getByRole("button", { name: "Send" }));
  expect(await within(dialog).findByText("Enter a subject of up to 120 characters")).toBeInTheDocument();
});

test("applicants have no New conversation button", async () => {
  signIn("applicant");
  server.use(http.get("*/api/v1/conversations", () => HttpResponse.json({ items: [], next_cursor: null })));
  renderWithProviders(<AppRoutes />, { route: "/messages" });
  expect(await screen.findByText("No conversations yet")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "New conversation" })).toBeNull();
});

test("the thread reads oldest to newest, loads earlier messages and is marked read", async () => {
  signIn("tenant");
  const reads = thread(
    conversationFixture(),
    {
      "": [
        messageFixture({ id: "m-3", body: "Thursday then", sender: { name: "Emma Carter", role_label: "Tenant", is_me: true }, created_at: "2027-01-14T12:00:00Z" }),
        messageFixture({ id: "m-2", body: "We can come on Thursday", sender: { name: "Priya Shah", role_label: "Agent", is_me: false }, created_at: "2027-01-14T11:00:00Z" }),
      ],
      "cur-1": [messageFixture({ id: "m-1", body: "", blanked: true, sender: { name: "Erased person", role_label: "Tenant", is_me: false } })],
    },
    { "": "cur-1" },
  );
  renderWithProviders(<AppRoutes />, { route: "/messages/c-boiler" });
  expect(await screen.findByRole("heading", { level: 1, name: "Boiler access" })).toBeInTheDocument();
  expect(screen.getByText("24 Riverside Apartments, London E14 2AB · Tenants of this tenancy and the agency")).toBeInTheDocument();
  const list = await screen.findByRole("list", { name: "Messages" });
  expect(within(list).getAllByRole("listitem").map((li) => li.getAttribute("aria-label"))).toEqual(["Priya Shah, Agent", "Emma Carter, Tenant"]);
  await vi.waitFor(() => expect(reads).toEqual(["c-boiler"]));
  await userEvent.click(screen.getByRole("button", { name: "Load earlier messages" }));
  expect(await screen.findByText("This message was removed under the retention policy.")).toBeInTheDocument();
  expect(within(list).getAllByRole("listitem")[0]).toHaveAccessibleName("Erased person, Tenant");
  expect(screen.queryByRole("button", { name: "Delivery" })).toBeNull();
});

test("attachments show their scan state and clean ones download", async () => {
  signIn("tenant");
  const go = vi.spyOn(externalRedirect, "go").mockImplementation(() => {});
  thread(conversationFixture(), {
    "": [
      messageFixture({
        attachments: [
          { id: "a-clean", display_filename: "invoice.pdf", content_type: "application/pdf", size_bytes: 52_000, scan_status: "clean" },
          { id: "a-pending", display_filename: "photo.jpg", content_type: "image/jpeg", size_bytes: 2_000_000, scan_status: "pending" },
          { id: "a-bad", display_filename: "virus.pdf", content_type: "application/pdf", size_bytes: 1000, scan_status: "infected" },
        ],
      }),
    ],
  });
  server.use(
    http.get("*/api/v1/conversations/:id/attachments/:aid/download", () =>
      HttpResponse.json({ url: "https://documents.test/get/invoice", expires_in: 300 }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/messages/c-boiler" });
  expect(await screen.findByText("51 KB")).toBeInTheDocument();
  expect(screen.getByText("Checking file")).toBeInTheDocument();
  expect(screen.getByText("This file could not be accepted")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Download photo.jpg" })).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Download invoice.pdf" }));
  await vi.waitFor(() => expect(go).toHaveBeenCalledWith("https://documents.test/get/invoice"));
});

test("the composer uploads attachments and sends them with the message", async () => {
  signIn("tenant");
  thread(conversationFixture(), { "": [messageFixture()] });
  const post = vi.spyOn(s3Upload, "post").mockImplementation(async (_upload, _file, onProgress) => {
    onProgress(100);
  });
  let sent: unknown = null;
  server.use(
    http.post("*/api/v1/conversations/:id/attachments/presign", () =>
      HttpResponse.json({ attachment_id: "a-new", upload: { url: "https://bucket.test/", fields: { key: "incoming/x" } }, max_bytes: 10485760 }),
    ),
    http.post("*/api/v1/conversations/:id/attachments/:aid/confirm", () =>
      HttpResponse.json({ id: "a-new", display_filename: "leak.png", content_type: "image/png", size_bytes: 3, scan_status: "pending" }),
    ),
    http.post("*/api/v1/conversations/:id/messages", async ({ request }) => {
      sent = await request.json();
      return HttpResponse.json(messageFixture({ id: "m-2" }), { status: 201 });
    }),
  );
  const user = userEvent.setup({ applyAccept: false });
  renderWithProviders(<AppRoutes />, { route: "/messages/c-boiler" });
  const picker = await screen.findByLabelText("Attach files");
  await user.upload(picker, [
    new File(["png"], "leak.png", { type: "image/png" }),
    new File(["doc"], "notes.docx", { type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document" }),
  ]);
  expect(screen.getByRole("alert")).toHaveTextContent("notes.docx: Attach a PDF, JPEG or PNG file");
  const attached = await screen.findByRole("list", { name: "Attached files" });
  expect(await within(attached).findByText("Checking file")).toBeInTheDocument();
  expect(post).toHaveBeenCalledTimes(1);
  await user.type(screen.getByLabelText("Your message"), "Photo attached");
  await user.click(screen.getByRole("button", { name: "Send" }));
  await vi.waitFor(() => expect(sent).toEqual({ body: "Photo attached", attachment_ids: ["a-new"] }));
  await vi.waitFor(() => expect(screen.queryByRole("list", { name: "Attached files" })).toBeNull());
});

function composerServer(scan: string, sent: unknown[]) {
  vi.spyOn(s3Upload, "post").mockImplementation(async (_upload, _file, onProgress) => {
    onProgress(100);
  });
  server.use(
    http.post("*/api/v1/conversations/:id/attachments/presign", () =>
      HttpResponse.json({ attachment_id: "a-new", upload: { url: "https://bucket.test/", fields: { key: "incoming/x" } }, max_bytes: 10485760 }),
    ),
    http.post("*/api/v1/conversations/:id/attachments/:aid/confirm", () =>
      HttpResponse.json({ id: "a-new", display_filename: "leak.png", content_type: "image/png", size_bytes: 3, scan_status: scan }),
    ),
    http.post("*/api/v1/conversations/:id/messages", async ({ request }) => {
      sent.push(await request.json());
      return HttpResponse.json(messageFixture({ id: "m-2" }), { status: 201 });
    }),
  );
}

test("the composer announces file status politely", async () => {
  signIn("tenant");
  thread(conversationFixture(), { "": [messageFixture()] });
  composerServer("clean", []);
  const user = userEvent.setup({ applyAccept: false });
  renderWithProviders(<AppRoutes />, { route: "/messages/c-boiler" });
  await user.upload(await screen.findByLabelText("Attach files"), new File(["png"], "leak.png", { type: "image/png" }));
  const announced = await screen.findByText("leak.png: Ready");
  expect(announced.closest('[role="status"]')).not.toBeNull();
});

test("after sending, focus returns to the message box", async () => {
  signIn("tenant");
  thread(conversationFixture(), { "": [messageFixture()] });
  const sent: unknown[] = [];
  composerServer("clean", sent);
  const user = userEvent.setup({ applyAccept: false });
  renderWithProviders(<AppRoutes />, { route: "/messages/c-boiler" });
  await user.type(await screen.findByLabelText("Your message"), "Thanks");
  await user.click(screen.getByRole("button", { name: "Send" }));
  await vi.waitFor(() => expect(sent).toHaveLength(1));
  await vi.waitFor(() => expect(screen.getByLabelText("Your message")).toHaveFocus());
});

test("the composer announces an upload error in the status region", async () => {
  signIn("tenant");
  thread(conversationFixture(), { "": [messageFixture()] });
  server.use(
    http.post("*/api/v1/conversations/:id/attachments/presign", () =>
      HttpResponse.json({ type: "rate-limited", title: "Too many uploads. Try again later.", status: 429 }, { status: 429 }),
    ),
  );
  const user = userEvent.setup({ applyAccept: false });
  renderWithProviders(<AppRoutes />, { route: "/messages/c-boiler" });
  await user.upload(await screen.findByLabelText("Attach files"), new File(["png"], "leak.png", { type: "image/png" }));
  const announced = await screen.findByText(/^leak\.png: /, { selector: '[role="status"] *' });
  expect(announced).toHaveTextContent("leak.png: Too many uploads. Try again later.");
});

test("a file that could not be accepted blocks sending until it is removed", async () => {
  signIn("tenant");
  thread(conversationFixture(), { "": [messageFixture()] });
  const sent: unknown[] = [];
  composerServer("infected", sent);
  const user = userEvent.setup({ applyAccept: false });
  renderWithProviders(<AppRoutes />, { route: "/messages/c-boiler" });
  await user.upload(await screen.findByLabelText("Attach files"), new File(["png"], "leak.png", { type: "image/png" }));
  const attached = await screen.findByRole("list", { name: "Attached files" });
  expect(await within(attached).findByText("This file could not be accepted")).toBeInTheDocument();
  await user.type(screen.getByLabelText("Your message"), "Photo attached");
  expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
  await user.click(screen.getByRole("button", { name: "Remove leak.png" }));
  await user.click(screen.getByRole("button", { name: "Send" }));
  await vi.waitFor(() => expect(sent).toEqual([{ body: "Photo attached", attachment_ids: [] }]));
});

test("a closed conversation has no composer", async () => {
  signIn("tenant");
  thread(conversationFixture({ can_send: false, writable: false, closed_reason: "This conversation is closed because the tenancy has ended" }), { "": [messageFixture()] });
  renderWithProviders(<AppRoutes />, { route: "/messages/c-boiler" });
  const note = await screen.findByRole("note");
  expect(note).toHaveTextContent("This conversation is closed");
  expect(note).toHaveTextContent("This conversation is closed because the tenancy has ended.");
  expect(screen.queryByLabelText("Your message")).toBeNull();
});

test("the managing side sees the delivery lines under a message", async () => {
  signIn("agency_staff");
  thread(conversationFixture(), { "": [messageFixture({ id: "m-1", sender: { name: "Emma Carter", role_label: "Agent", is_me: true } })] });
  server.use(
    http.get("*/api/v1/conversations/:id/messages/:mid/deliveries", () =>
      HttpResponse.json([
        { recipient_role: "Tenant", recipient_name: "Sarah Williams", channel: "email", status: "sent", at: "2027-01-14T10:31:00Z" },
        { recipient_role: "Tenant", recipient_name: "Tom Reid", channel: "email", status: "suppressed", at: "2027-01-14T10:31:00Z" },
      ]),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/messages/c-boiler" });
  await userEvent.click(await screen.findByRole("button", { name: "Delivery" }));
  const lines = await screen.findByRole("list", { name: "Delivery" });
  expect(within(lines).getByText("Tenant, Sarah Williams: emailed")).toBeInTheDocument();
  expect(within(lines).getByText("Tenant, Tom Reid: email off")).toBeInTheDocument();
});

test("a conversation the person cannot see is not found", async () => {
  signIn("landlord");
  server.use(
    http.get("*/api/v1/conversations/:id", () =>
      HttpResponse.json({ type: "not-found", title: "Not found", status: 404, detail: "conversation not found" }, { status: 404 }),
    ),
    http.get("*/api/v1/conversations/:id/messages", () =>
      HttpResponse.json({ type: "not-found", title: "Not found", status: 404, detail: "conversation not found" }, { status: 404 }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/messages/c-boiler" });
  expect(await screen.findByText("Conversation not found")).toBeInTheDocument();
});
