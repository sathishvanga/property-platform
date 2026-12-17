import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import type { components } from "@/api/schema";
import { externalRedirect } from "@/auth/externalRedirect";
import { s3Upload } from "@/pages/listings/upload";
import { AppRoutes } from "@/routes";
import { evidenceFixture, issueFixture, issueUpdateFixture, meFixture, type Role } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

type Schemas = components["schemas"];

function signIn(role: Role) {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))));
}

function issueServer(issue: Schemas["IssueOut"], updates: Schemas["IssueUpdateOut"][] = []) {
  server.use(
    http.get("*/api/v1/issues/:id", () => HttpResponse.json(issue)),
    http.get("*/api/v1/issues/:id/updates", () => HttpResponse.json({ items: updates, next_cursor: null })),
    http.get("*/api/v1/evidence/:id/thumbnail", ({ params }) => HttpResponse.json({ url: `https://documents.test/thumb/${String(params.id)}`, expires_in: 300 })),
  );
}

afterEach(() => vi.restoreAllMocks());

test("the managing side sees the header, files, timeline and the repair note", async () => {
  signIn("agency_staff");
  issueServer(
    issueFixture({
      priority: "high",
      handler_name: "Sam Patel",
      files: [evidenceFixture(), evidenceFixture({ id: "f-pdf", display_filename: "quote.pdf", content_type: "application/pdf", has_thumbnail: false }), evidenceFixture({ id: "f-bad", display_filename: "bad.png", scan_status: "infected", has_thumbnail: false })],
    }),
    [
      issueUpdateFixture({ id: "u-0", kind: "reported", body: "" }),
      issueUpdateFixture({ id: "u-1", kind: "status_change", from_status: "submitted", to_status: "in_progress", author: { name: "Sam Patel", role_label: "Agent", is_me: false }, body: "Plumber booked." }),
      issueUpdateFixture({ id: "u-2", kind: "handler_change", handler_name: "Sam Patel", author: { name: "Emma Carter", role_label: "Agent", is_me: true }, body: "" }),
    ],
  );
  const go = vi.spyOn(externalRedirect, "go").mockImplementation(() => undefined);
  server.use(http.get("*/api/v1/evidence/:id/download", () => HttpResponse.json({ url: "https://documents.test/get/quote", expires_in: 300 })));
  renderWithProviders(<AppRoutes />, { route: "/issues/i-leak" });
  expect(await screen.findByRole("heading", { name: "ISS-00001 · Leak under the kitchen sink" })).toBeInTheDocument();
  expect(screen.getByText("High priority")).toBeInTheDocument();
  expect(screen.getByText("Reported by Sarah Williams (Tenant) on 14 Jan 2027")).toBeInTheDocument();
  expect(screen.getByText("Handler: Sam Patel")).toBeInTheDocument();
  const files = screen.getByRole("list", { name: "Issue files" });
  expect(within(files).getByText("This file could not be accepted")).toBeInTheDocument();
  expect(within(files).queryByRole("button", { name: "Download bad.png" })).toBeNull();
  await vi.waitFor(() => expect(files.querySelector("img")).toHaveAttribute("src", "https://documents.test/thumb/f-leak"));
  await userEvent.click(within(files).getByRole("button", { name: "Download quote.pdf" }));
  await vi.waitFor(() => expect(go).toHaveBeenCalledWith("https://documents.test/get/quote"));
  const timeline = await screen.findByRole("list", { name: "Timeline" });
  expect(within(timeline).getByText("Sarah Williams reported this issue")).toBeInTheDocument();
  expect(within(timeline).getByText("Sam Patel changed the status to In progress")).toBeInTheDocument();
  expect(within(timeline).getByText("You assigned this to Sam Patel")).toBeInTheDocument();
  expect(screen.getByText("Arrange any repair yourself outside the app, then record progress here.")).toBeInTheDocument();
});

test("an updater resolves an issue with the required note", async () => {
  signIn("agency_staff");
  issueServer(issueFixture({ status: "in_progress", allowed_statuses: ["submitted", "under_review", "resolved"] }));
  let sent: unknown = null;
  server.use(
    http.post("*/api/v1/issues/:id/updates", async ({ request }) => {
      sent = await request.json();
      return HttpResponse.json(issueUpdateFixture({ id: "u-new" }), { status: 201 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/issues/i-leak" });
  await userEvent.selectOptions(await screen.findByLabelText("Change status to"), "resolved");
  expect(screen.getByLabelText(/What was done to resolve it\?/)).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Post update" }));
  expect(await screen.findByText("Say what was done to resolve it")).toBeInTheDocument();
  await userEvent.type(screen.getByLabelText(/What was done to resolve it\?/), "Replaced the trap.");
  await userEvent.click(screen.getByRole("button", { name: "Post update" }));
  await vi.waitFor(() => expect(sent).toEqual({ body: "Replaced the trap.", status: "resolved", file_ids: [] }));
});

test("the managing side changes the handler", async () => {
  signIn("agency_admin");
  issueServer(issueFixture());
  let patched: unknown = null;
  server.use(
    http.get("*/api/v1/handlers", () => HttpResponse.json([{ user_id: "u-sam", name: "Sam Patel" }])),
    http.patch("*/api/v1/issues/:id", async ({ request }) => {
      patched = await request.json();
      return HttpResponse.json(issueFixture({ handler_name: "Sam Patel", handler_user_id: "u-sam" }));
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/issues/i-leak" });
  expect(await screen.findByText("Unassigned")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Change handler" }));
  const dialog = await screen.findByRole("dialog", { name: "Change handler" });
  await userEvent.selectOptions(within(dialog).getByLabelText("Handler"), "u-sam");
  await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
  await vi.waitFor(() => expect(patched).toEqual({ handler_user_id: "u-sam" }));
  await vi.waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
});

test("a tenant comments, sees no handler or priority, and reopens a resolved issue", async () => {
  signIn("tenant");
  issueServer(issueFixture({ status: "resolved", can_update: false, can_comment: true, can_reopen: true, allowed_statuses: [] }));
  let reopened: unknown = null;
  server.use(
    http.post("*/api/v1/issues/:id/reopen", async ({ request }) => {
      reopened = await request.json();
      return HttpResponse.json(issueUpdateFixture({ id: "u-new" }), { status: 201 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/issues/i-leak" });
  expect(await screen.findByText("Resolved")).toBeInTheDocument();
  expect(screen.queryByText(/priority/i)).toBeNull();
  expect(screen.queryByText("Unassigned")).toBeNull();
  expect(screen.queryByLabelText("Add a comment")).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Report that this is not fixed" }));
  const dialog = await screen.findByRole("dialog", { name: "Report that this is not fixed" });
  await userEvent.type(within(dialog).getByLabelText(/What is still wrong\?/), "Still dripping.");
  await userEvent.click(within(dialog).getByRole("button", { name: "Reopen issue" }));
  await vi.waitFor(() => expect(reopened).toEqual({ reason: "Still dripping.", file_ids: [] }));
});

test("a tenant adds a comment on an open issue", async () => {
  signIn("tenant");
  issueServer(issueFixture({ can_update: false, allowed_statuses: [] }));
  let sent: unknown = null;
  server.use(
    http.post("*/api/v1/issues/:id/updates", async ({ request }) => {
      sent = await request.json();
      return HttpResponse.json(issueUpdateFixture(), { status: 201 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/issues/i-leak" });
  expect(screen.queryByLabelText("Change status to")).toBeNull();
  await userEvent.type(await screen.findByLabelText(/Add a comment/), "It is getting worse.");
  await userEvent.click(screen.getByRole("button", { name: "Post comment" }));
  await vi.waitFor(() => expect(sent).toEqual({ body: "It is getting worse.", status: null, file_ids: [] }));
});

test("a tenant whose tenancy ended can read but not add", async () => {
  signIn("tenant");
  issueServer(issueFixture({ tenancy_status: "ended", can_update: false, can_comment: false, allowed_statuses: [] }));
  renderWithProviders(<AppRoutes />, { route: "/issues/i-leak" });
  expect(await screen.findByText("This tenancy has ended. You can still read this issue.")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Post comment" })).toBeNull();
});

function uploadServer(scan: "clean" | "infected") {
  vi.spyOn(s3Upload, "post").mockImplementation(async (_u, _f, onProgress) => onProgress(100));
  server.use(
    http.post("*/api/v1/issues/:id/files/presign", () =>
      HttpResponse.json({ file_id: "f-new", upload: { url: "https://bucket.test/", fields: { key: "incoming/x" } }, max_bytes: 10485760 }),
    ),
    http.post("*/api/v1/evidence/:id/confirm", () => HttpResponse.json(evidenceFixture({ id: "f-new", scan_status: scan }))),
  );
}

test("a refused file blocks posting until it is removed", async () => {
  signIn("agency_staff");
  issueServer(issueFixture());
  uploadServer("infected");
  renderWithProviders(<AppRoutes />, { route: "/issues/i-leak" });
  await userEvent.type(await screen.findByLabelText(/Add an update/), "Photo attached.");
  await userEvent.upload(screen.getByLabelText("Attach photos or files"), new File(["jpg"], "leak.jpg", { type: "image/jpeg" }));
  await vi.waitFor(() => expect(screen.getAllByText("This file could not be accepted").length).toBeGreaterThan(0));
  expect(screen.getByRole("button", { name: "Post update" })).toBeDisabled();
  await userEvent.click(screen.getByRole("button", { name: "Remove leak.jpg" }));
  expect(screen.getByRole("button", { name: "Post update" })).toBeEnabled();
});

test("a failed upload blocks posting", async () => {
  signIn("agency_staff");
  issueServer(issueFixture());
  vi.spyOn(s3Upload, "post").mockRejectedValue(new Error("network"));
  server.use(
    http.post("*/api/v1/issues/:id/files/presign", () =>
      HttpResponse.json({ file_id: "f-new", upload: { url: "https://bucket.test/", fields: { key: "incoming/x" } }, max_bytes: 10485760 }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/issues/i-leak" });
  await userEvent.type(await screen.findByLabelText(/Add an update/), "Photo attached.");
  await userEvent.upload(screen.getByLabelText("Attach photos or files"), new File(["jpg"], "leak.jpg", { type: "image/jpeg" }));
  await vi.waitFor(() => expect(screen.getByText("The file could not be uploaded")).toBeInTheDocument());
  expect(screen.getByRole("button", { name: "Post update" })).toBeDisabled();
});

test("a refused handler change shows the reason in the dialog", async () => {
  signIn("agency_admin");
  issueServer(issueFixture());
  server.use(
    http.get("*/api/v1/handlers", () => HttpResponse.json([{ user_id: "u-sam", name: "Sam Patel" }])),
    http.patch("*/api/v1/issues/:id", () => HttpResponse.json({ type: "forbidden", title: "Forbidden", status: 403, detail: "You cannot assign handlers here" }, { status: 403 })),
  );
  renderWithProviders(<AppRoutes />, { route: "/issues/i-leak" });
  await userEvent.click(await screen.findByRole("button", { name: "Change handler" }));
  const dialog = await screen.findByRole("dialog", { name: "Change handler" });
  await userEvent.selectOptions(within(dialog).getByLabelText("Handler"), "u-sam");
  await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
  expect(await within(dialog).findByText("You cannot assign handlers here")).toBeInTheDocument();
});

test("a landlord can change the priority but not the handler", async () => {
  signIn("landlord");
  issueServer(issueFixture());
  let patched: unknown = null;
  server.use(
    http.patch("*/api/v1/issues/:id", async ({ request }) => {
      patched = await request.json();
      return HttpResponse.json(issueFixture({ priority: "urgent" }));
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/issues/i-leak" });
  await userEvent.click(await screen.findByRole("button", { name: "Change priority" }));
  expect(screen.queryByRole("button", { name: "Change handler" })).toBeNull();
  expect(screen.queryByText("Unassigned")).toBeNull();
  const dialog = await screen.findByRole("dialog", { name: "Change priority" });
  await userEvent.selectOptions(within(dialog).getByLabelText("Priority"), "urgent");
  await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
  await vi.waitFor(() => expect(patched).toEqual({ priority: "urgent" }));
});

test("a tenant has no change buttons", async () => {
  signIn("tenant");
  issueServer(issueFixture({ can_update: false, allowed_statuses: [] }));
  renderWithProviders(<AppRoutes />, { route: "/issues/i-leak" });
  await screen.findByRole("heading", { name: "ISS-00001 · Leak under the kitchen sink" });
  expect(screen.queryByRole("button", { name: "Change handler" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Change priority" })).toBeNull();
});

test("reopening without a note asks for one", async () => {
  signIn("tenant");
  issueServer(issueFixture({ status: "resolved", can_update: false, can_comment: true, can_reopen: true, allowed_statuses: [] }));
  renderWithProviders(<AppRoutes />, { route: "/issues/i-leak" });
  await userEvent.click(await screen.findByRole("button", { name: "Report that this is not fixed" }));
  const dialog = await screen.findByRole("dialog", { name: "Report that this is not fixed" });
  await userEvent.click(within(dialog).getByRole("button", { name: "Reopen issue" }));
  expect(await within(dialog).findByText("Add a note to explain this change")).toBeInTheDocument();
});

test("after posting, the announcement is made and focus returns to the box", async () => {
  signIn("agency_staff");
  issueServer(issueFixture());
  server.use(http.post("*/api/v1/issues/:id/updates", () => HttpResponse.json(issueUpdateFixture({ id: "u-new" }), { status: 201 })));
  renderWithProviders(<AppRoutes />, { route: "/issues/i-leak" });
  const box = await screen.findByLabelText(/Add an update/);
  await userEvent.type(box, "Plumber booked.");
  await userEvent.click(screen.getByRole("button", { name: "Post update" }));
  expect(await screen.findByText("Update posted")).toBeInTheDocument();
  expect(box).toHaveFocus();
});

test("resolving moves focus to the status when the composer goes away", async () => {
  signIn("agency_staff");
  let current = issueFixture({ status: "in_progress", allowed_statuses: ["resolved"] });
  server.use(
    http.get("*/api/v1/issues/:id", () => HttpResponse.json(current)),
    http.get("*/api/v1/issues/:id/updates", () => HttpResponse.json({ items: [], next_cursor: null })),
    http.post("*/api/v1/issues/:id/updates", () => {
      current = issueFixture({ status: "resolved", allowed_statuses: [] });
      return HttpResponse.json(issueUpdateFixture({ id: "u-new" }), { status: 201 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/issues/i-leak" });
  await userEvent.selectOptions(await screen.findByLabelText("Change status to"), "resolved");
  await userEvent.type(screen.getByLabelText(/What was done to resolve it\?/), "Fixed.");
  await userEvent.click(screen.getByRole("button", { name: "Post update" }));
  await vi.waitFor(() => expect(screen.queryByLabelText("Change status to")).toBeNull());
  await vi.waitFor(() => expect(screen.getAllByRole("status")[0]).toHaveFocus());
});

test("a post that changes the status but keeps the composer leaves focus in the box", async () => {
  signIn("agency_staff");
  let current = issueFixture({ status: "in_progress", allowed_statuses: ["under_review"] });
  server.use(
    http.get("*/api/v1/issues/:id", () => HttpResponse.json(current)),
    http.get("*/api/v1/issues/:id/updates", () => HttpResponse.json({ items: [], next_cursor: null })),
    http.post("*/api/v1/issues/:id/updates", () => {
      current = issueFixture({ status: "under_review", allowed_statuses: ["resolved"] });
      return HttpResponse.json(issueUpdateFixture({ id: "u-new" }), { status: 201 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/issues/i-leak" });
  const box = await screen.findByLabelText(/Add an update/);
  await userEvent.selectOptions(screen.getByLabelText("Change status to"), "under_review");
  await userEvent.type(box, "Reviewing.");
  await userEvent.click(screen.getByRole("button", { name: "Post update" }));
  await vi.waitFor(() => expect(screen.getByText("Under review")).toBeInTheDocument());
  expect(screen.getByLabelText(/Add an update/)).toHaveFocus();
});

test("a background status change does not pull focus out of the box", async () => {
  signIn("agency_staff");
  let current = issueFixture({ status: "in_progress", allowed_statuses: ["resolved"] });
  server.use(
    http.get("*/api/v1/issues/:id", () => HttpResponse.json(current)),
    http.get("*/api/v1/issues/:id/updates", () => HttpResponse.json({ items: [], next_cursor: null })),
  );
  const { queryClient } = renderWithProviders(<AppRoutes />, { route: "/issues/i-leak" });
  const box = await screen.findByLabelText(/Add an update/);
  await userEvent.click(box);
  current = issueFixture({ status: "under_review", allowed_statuses: ["resolved"] });
  await queryClient.invalidateQueries({ queryKey: ["issue", "i-leak"] });
  await vi.waitFor(() => expect(screen.getByText("Under review")).toBeInTheDocument());
  expect(box).toHaveFocus();
});
