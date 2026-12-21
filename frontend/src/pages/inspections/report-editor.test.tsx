import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { BrowserRouter, useNavigate } from "react-router-dom";
import type { components } from "@/api/schema";
import { AuthProvider } from "@/auth/AuthProvider";
import { s3Upload } from "@/pages/listings/upload";
import { AppRoutes } from "@/routes";
import { draftFixture, evidenceFixture, inspectionFixture, meFixture, reportContent } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";
import { ToastProvider } from "@/ui";

type Schemas = components["schemas"];
type Body = { revision: number; conducted_on: string | null; content: { rooms: { name: string; condition: string | null; photo_ids: string[]; observations: unknown[] }[]; meters: unknown[] } };

function signIn() {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("agency_staff"))));
}

/** A draft server that keeps what was saved and counts revisions like the API. */
function editorServer(inspection: Schemas["InspectionOut"], first: Schemas["DraftOut"] = draftFixture()) {
  const saved: Body[] = [];
  const published: unknown[] = [];
  let current = first;
  server.use(
    http.get("*/api/v1/inspections/:id", () => HttpResponse.json(inspection)),
    http.get("*/api/v1/inspections/:id/updates", () => HttpResponse.json({ items: [], next_cursor: null })),
    http.get("*/api/v1/inspections/:id/draft", () => HttpResponse.json(current)),
    http.put("*/api/v1/inspections/:id/draft", async ({ request }) => {
      const body = (await request.json()) as Body;
      saved.push(body);
      current = { ...current, revision: body.revision + 1, conducted_on: body.conducted_on, content: reportContent(body.content) };
      return HttpResponse.json(current);
    }),
    http.post("*/api/v1/inspections/:id/reports", async ({ request }) => {
      published.push(await request.json());
      return HttpResponse.json({}, { status: 201 });
    }),
  );
  return { saved, published };
}

afterEach(() => vi.restoreAllMocks());

test("the editor starts from the starter rooms and saves by revision", async () => {
  signIn();
  const { saved } = editorServer(inspectionFixture());
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1/report" });
  expect(await screen.findByRole("heading", { name: "Inspection report: INS-00001" })).toBeInTheDocument();
  const rooms = screen.getByRole("region", { name: "Rooms" });
  expect(within(rooms).getAllByLabelText("Room name").map((i) => (i as HTMLInputElement).value)).toEqual(["Kitchen", "Bathroom"]);
  await user.clear(within(rooms).getAllByLabelText("Room name")[1]);
  await user.click(screen.getByRole("button", { name: "Save draft" }));
  expect(screen.getByRole("alert")).toHaveTextContent("Room 2: Enter a room name of up to 80 characters");
  expect(saved).toEqual([]);
  await user.type(within(rooms).getAllByLabelText("Room name")[1], "Bathroom");
  await user.selectOptions(within(rooms).getAllByLabelText("Condition")[0], "good");
  await user.click(screen.getByRole("button", { name: "Save draft" }));
  expect(await screen.findByText("Draft saved")).toBeInTheDocument();
  expect(saved[0].revision).toBe(0);
  expect(saved[0].content.rooms.map((r) => [r.name, r.condition])).toEqual([["Kitchen", "good"], ["Bathroom", null]]);
  await user.type(screen.getByLabelText("Who attended"), "Sam");
  await user.click(screen.getByRole("button", { name: "Save draft" }));
  await vi.waitFor(() => expect(saved[1]?.revision).toBe(1));
});

test("publishing checks the draft, then asks before publishing version 1", async () => {
  signIn();
  const { published, saved } = editorServer(inspectionFixture({ purpose: "check_in" }));
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1/report" });
  const rooms = await screen.findByRole("region", { name: "Rooms" });
  await user.click(screen.getByRole("button", { name: "Add meter" }));
  await user.type(screen.getByLabelText("Reading"), "12a");
  await user.click(screen.getByRole("button", { name: "Publish" }));
  const alert = screen.getByRole("alert");
  expect(alert).toHaveTextContent("Enter the date the inspection was carried out (not in the future)");
  expect(alert).toHaveTextContent("Choose a condition for every room before publishing");
  expect(alert).toHaveTextContent("Meter 1: Enter the reading as digits, for example 012345.6");
  await user.clear(screen.getByLabelText("Reading"));
  await user.type(screen.getByLabelText("Reading"), "012345.6");
  await user.type(screen.getByLabelText("Date carried out"), "2026-12-01");
  for (const select of within(rooms).getAllByLabelText("Condition")) await user.selectOptions(select, "fair");
  await user.click(within(rooms).getAllByRole("button", { name: "Add observation" })[0]);
  await user.type(within(rooms).getByLabelText(/What did you see\?/), "Cracked tile");
  await user.selectOptions(within(rooms).getByLabelText("Severity"), "attention");
  await user.click(within(rooms).getByLabelText("Needs follow-up"));
  await user.click(screen.getByRole("button", { name: "Publish" }));
  const dialog = screen.getByRole("dialog", { name: "Publish version 1?" });
  expect(within(dialog).queryByLabelText(/What changed\?/)).toBeNull();
  expect(within(dialog).getByLabelText("Share with the tenants")).toBeChecked(); // check-in
  expect(within(dialog).getByRole("note")).toHaveTextContent("Published versions cannot be changed. Corrections are published as a new version.");
  await user.click(within(dialog).getByRole("button", { name: "Publish version 1" }));
  expect(await screen.findByRole("heading", { name: "INS-00001 · Check-in" })).toBeInTheDocument();
  expect(saved).toHaveLength(1); // unsaved changes are saved first
  expect(saved[0].content.rooms[0].observations).toEqual([
    expect.objectContaining({ text: "Cracked tile", severity: "attention", follow_up: true, photo_ids: [] }),
  ]);
  expect(published).toEqual([{ revision: 1, change_note: "", share_with_tenants: true }]);
});

test("a correction needs a note on what changed", async () => {
  signIn();
  const ready = draftFixture({
    revision: 3,
    conducted_on: "2026-12-01",
    next_version: 2,
    content: reportContent({ rooms: [{ id: "00000000-0000-4000-8000-000000000001", name: "Kitchen", condition: "good", notes: "", inventory_changes: "", photo_ids: [], observations: [] }], meters: [] }),
  });
  const { published } = editorServer(inspectionFixture({ status: "completed" }), ready);
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1/report" });
  await user.click(await screen.findByRole("button", { name: "Publish" }));
  const dialog = screen.getByRole("dialog", { name: "Publish version 2?" });
  expect(within(dialog).getByLabelText("Share with the tenants")).not.toBeChecked();
  await user.click(within(dialog).getByRole("button", { name: "Publish version 2" }));
  expect(within(dialog).getByText("Say what changed in this version")).toBeInTheDocument();
  await user.type(within(dialog).getByLabelText(/What changed\?/), "Corrected the kitchen");
  await user.click(within(dialog).getByRole("button", { name: "Publish version 2" }));
  await vi.waitFor(() => expect(published).toEqual([{ revision: 3, change_note: "Corrected the kitchen", share_with_tenants: false }]));
});

test("a revision conflict shows the message and Reload", async () => {
  signIn();
  let reads = 0;
  server.use(
    http.get("*/api/v1/inspections/:id", () => HttpResponse.json(inspectionFixture())),
    http.get("*/api/v1/inspections/:id/draft", () => {
      reads += 1;
      return HttpResponse.json(draftFixture({ revision: reads }));
    }),
    http.put("*/api/v1/inspections/:id/draft", () =>
      HttpResponse.json(
        { type: "conflict", title: "Conflict", status: 409, detail: "This draft was changed by someone else. Reload to see the latest version." },
        { status: 409 },
      ),
    ),
  );
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1/report" });
  await user.type(await screen.findByLabelText("Who attended"), "Sam");
  await user.click(screen.getByRole("button", { name: "Save draft" }));
  expect(await screen.findByText("This draft was changed by someone else. Reload to see the latest version.")).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Reload" }));
  const ask = screen.getByRole("dialog", { name: "Reload the draft?" });
  expect(ask).toHaveTextContent("Your unsaved changes will be replaced by the latest saved draft. Copy anything you want to keep first.");
  await user.click(within(ask).getByRole("button", { name: "Keep editing" }));
  expect(screen.getByLabelText("Who attended")).toHaveValue("Sam");
  expect(reads).toBe(1);
  await user.click(screen.getByRole("button", { name: "Reload" }));
  await user.click(within(screen.getByRole("dialog", { name: "Reload the draft?" })).getByRole("button", { name: "Reload" }));
  await vi.waitFor(() => expect(reads).toBe(2));
  await vi.waitFor(() => expect(screen.getByLabelText("Who attended")).toHaveValue(""));
});

test("room photos are linked to the inspection, show their dates, and failed uploads block saving", async () => {
  signIn();
  const { saved } = editorServer(inspectionFixture());
  vi.spyOn(s3Upload, "post").mockImplementation(async (_upload, _file, onProgress) => {
    onProgress(100);
  });
  const linked: unknown[] = [];
  let confirms = 0;
  server.use(
    http.post("*/api/v1/inspections/:id/files/presign", () =>
      HttpResponse.json({ file_id: `f-${confirms + 1}`, upload: { url: "https://bucket.test/", fields: { key: "incoming/x" } }, max_bytes: 10485760 }),
    ),
    http.post("*/api/v1/evidence/:id/confirm", ({ params }) => {
      confirms += 1;
      const id = String(params.id);
      return HttpResponse.json(
        confirms === 1
          ? evidenceFixture({ id, display_filename: "hall.jpg", captured_at: "2027-01-02T09:15:00Z", created_at: "2027-01-02T10:00:00Z" })
          : evidenceFixture({ id, display_filename: "bad.jpg", scan_status: "infected" }),
      );
    }),
    http.post("*/api/v1/inspections/:id/files", async ({ request }) => {
      const body = (await request.json()) as { file_ids: string[] };
      linked.push(body);
      return HttpResponse.json([evidenceFixture({ id: body.file_ids[0], display_filename: "hall.jpg", captured_at: "2027-01-02T09:15:00Z", created_at: "2027-01-02T10:00:00Z" })]);
    }),
    http.get("*/api/v1/evidence/:id/thumbnail", ({ params }) => HttpResponse.json({ url: `https://documents.test/thumb/${String(params.id)}`, expires_in: 300 })),
  );
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1/report" });
  const rooms = await screen.findByRole("region", { name: "Rooms" });
  await user.upload(within(rooms).getAllByLabelText("Add photos")[0], new File(["jpg"], "hall.jpg", { type: "image/jpeg" }));
  const photos = await within(rooms).findByRole("list", { name: "Kitchen photos" });
  expect(within(photos).getByText("Taken 02 Jan 2027, 09:15 (device time, not verified)")).toBeInTheDocument();
  expect(within(photos).getByText("Added 02 Jan 2027, 10:00")).toBeInTheDocument();
  expect(linked).toEqual([{ file_ids: ["f-1"] }]);
  await user.upload(within(rooms).getAllByLabelText("Add photos")[0], new File(["jpg"], "bad.jpg", { type: "image/jpeg" }));
  expect(await within(rooms).findByText("This file could not be accepted")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Save draft" })).toBeDisabled();
  expect(screen.getByRole("button", { name: "Publish" })).toBeDisabled();
  await user.click(within(rooms).getByRole("button", { name: "Remove bad.jpg" }));
  await vi.waitFor(() => expect(screen.getByRole("button", { name: "Save draft" })).toBeEnabled());
  await user.click(screen.getByRole("button", { name: "Save draft" }));
  await vi.waitFor(() => expect(saved[0]?.content.rooms[0].photo_ids).toEqual(["f-1"]));
});

test("starting from the last report replaces the rooms", async () => {
  signIn();
  let asked: unknown = null;
  editorServer(inspectionFixture(), draftFixture({ can_start_from_previous: true }));
  server.use(
    http.post("*/api/v1/inspections/:id/draft/start-from-previous", async ({ request }) => {
      asked = await request.json();
      return HttpResponse.json(
        draftFixture({
          revision: 1,
          content: reportContent({ rooms: [{ id: "00000000-0000-4000-8000-000000000009", name: "Loft", condition: "fair", notes: "Dusty", inventory_changes: "", photo_ids: [], observations: [] }], meters: [] }),
        }),
      );
    }),
  );
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1/report" });
  await user.selectOptions(await screen.findByLabelText("What to copy"), "rooms_and_notes");
  await user.click(screen.getByRole("button", { name: "Start from the last report" }));
  await vi.waitFor(() => expect(screen.getAllByLabelText("Room name").map((i) => (i as HTMLInputElement).value)).toEqual(["Loft"]));
  expect(asked).toEqual({ revision: 0, include: "rooms_and_notes" });
  expect(screen.getByLabelText("Notes")).toHaveValue("Dusty");
});

test("rooms move and are removed only after confirming", async () => {
  signIn();
  editorServer(inspectionFixture());
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1/report" });
  await user.click(await screen.findByRole("button", { name: "Move Bathroom up" }));
  expect(screen.getAllByLabelText("Room name").map((i) => (i as HTMLInputElement).value)).toEqual(["Bathroom", "Kitchen"]);
  await user.click(screen.getByRole("button", { name: "Remove Kitchen" }));
  const dialog = screen.getByRole("dialog", { name: "Remove room?" });
  await user.click(within(dialog).getByRole("button", { name: "Keep room" }));
  expect(screen.getAllByLabelText("Room name")).toHaveLength(2);
  await user.click(screen.getByRole("button", { name: "Remove Kitchen" }));
  await user.click(within(screen.getByRole("dialog", { name: "Remove room?" })).getByRole("button", { name: "Remove room" }));
  expect(screen.getAllByLabelText("Room name").map((i) => (i as HTMLInputElement).value)).toEqual(["Bathroom"]);
  await user.click(screen.getByRole("button", { name: "Add room" }));
  expect(screen.getAllByLabelText("Room name")).toHaveLength(2);
});

test("leaving with unsaved changes asks first", async () => {
  signIn();
  editorServer(inspectionFixture());
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1/report" });
  await user.type(await screen.findByLabelText("Summary"), "Tidy");
  await user.click(screen.getByRole("link", { name: /Back/ }));
  const dialog = screen.getByRole("dialog", { name: "Leave without saving?" });
  await user.click(within(dialog).getByRole("button", { name: "Stay" }));
  expect(screen.getByLabelText("Summary")).toHaveValue("Tidy");
  await user.click(screen.getByRole("link", { name: /Back/ }));
  await user.click(within(screen.getByRole("dialog", { name: "Leave without saving?" })).getByRole("button", { name: "Leave" }));
  expect(await screen.findByRole("heading", { name: "INS-00001 · Routine inspection" })).toBeInTheDocument();
});

/** A promise the test resolves when it wants a held response to go out. */
function gate() {
  let open!: () => void;
  const opened = new Promise<void>((resolve) => (open = resolve));
  return { opened, open };
}

/** Uploads go straight through; each link waits for its own gate. */
function photoServer() {
  vi.spyOn(s3Upload, "post").mockImplementation(async (_upload, _file, onProgress) => {
    onProgress(100);
  });
  let presigns = 0;
  const holds: Record<string, ReturnType<typeof gate>> = {};
  const hold = (id: string) => (holds[id] ??= gate());
  server.use(
    http.post("*/api/v1/inspections/:id/files/presign", () => {
      presigns += 1;
      return HttpResponse.json({ file_id: `f-${presigns}`, upload: { url: "https://bucket.test/", fields: { key: "incoming/x" } }, max_bytes: 10485760 });
    }),
    http.post("*/api/v1/evidence/:id/confirm", ({ params }) => HttpResponse.json(evidenceFixture({ id: String(params.id), display_filename: `${String(params.id)}.jpg` }))),
    http.post("*/api/v1/inspections/:id/files", async ({ request }) => {
      const body = (await request.json()) as { file_ids: string[] };
      await hold(body.file_ids[0]).opened;
      return HttpResponse.json([evidenceFixture({ id: body.file_ids[0], display_filename: `${body.file_ids[0]}.jpg` })]);
    }),
    http.get("*/api/v1/evidence/:id/thumbnail", ({ params }) => HttpResponse.json({ url: `https://documents.test/thumb/${String(params.id)}`, expires_in: 300 })),
  );
  return { release: (id: string) => hold(id).open() };
}

const jpg = (name: string) => new File(["jpg"], name, { type: "image/jpeg" });

test("photos whose links finish at the same time are all kept", async () => {
  signIn();
  const { saved } = editorServer(inspectionFixture());
  const { release } = photoServer();
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1/report" });
  const rooms = await screen.findByRole("region", { name: "Rooms" });
  await user.upload(within(rooms).getAllByLabelText("Add photos")[0], [jpg("a.jpg"), jpg("b.jpg")]);
  await vi.waitFor(() => expect(within(rooms).getAllByText("Ready · 234 KB")).toHaveLength(2));
  release("f-2");
  release("f-1");
  const photos = await within(rooms).findByRole("list", { name: "Kitchen photos" });
  await vi.waitFor(() => expect(within(photos).getAllByRole("listitem")).toHaveLength(2));
  await user.click(screen.getByRole("button", { name: "Save draft" }));
  await vi.waitFor(() => expect(saved[0]?.content.rooms[0].photo_ids.slice().sort()).toEqual(["f-1", "f-2"]));
});

test("edits and moves made while a photo is being linked are kept", async () => {
  signIn();
  const { saved } = editorServer(inspectionFixture());
  const { release } = photoServer();
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1/report" });
  const rooms = await screen.findByRole("region", { name: "Rooms" });
  await user.upload(within(rooms).getAllByLabelText("Add photos")[0], jpg("a.jpg"));
  await within(rooms).findByText("Ready · 234 KB");
  await user.type(within(rooms).getAllByLabelText("Notes")[0], "Damp by the window");
  await user.click(screen.getByRole("button", { name: "Move Kitchen down" }));
  await user.type(within(rooms).getAllByLabelText("Notes")[0], "Clean");
  release("f-1");
  await within(rooms).findByRole("list", { name: "Kitchen photos" });
  expect(within(rooms).getAllByLabelText("Room name").map((i) => (i as HTMLInputElement).value)).toEqual(["Bathroom", "Kitchen"]);
  expect(within(rooms).getAllByLabelText("Notes").map((i) => (i as HTMLTextAreaElement).value)).toEqual(["Clean", "Damp by the window"]);
  expect(within(rooms).queryByRole("list", { name: "Bathroom photos" })).toBeNull();
  await user.click(screen.getByRole("button", { name: "Save draft" }));
  await vi.waitFor(() => expect(saved).toHaveLength(1));
  expect(saved[0].content.rooms.map((r) => [r.name, r.photo_ids])).toEqual([["Bathroom", []], ["Kitchen", ["f-1"]]]);
});

test("removing a room with a failed upload lets the draft be saved again", async () => {
  signIn();
  editorServer(inspectionFixture());
  vi.spyOn(s3Upload, "post").mockRejectedValue(new Error("network"));
  server.use(
    http.post("*/api/v1/inspections/:id/files/presign", () =>
      HttpResponse.json({ file_id: "f-1", upload: { url: "https://bucket.test/", fields: { key: "incoming/x" } }, max_bytes: 10485760 }),
    ),
  );
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1/report" });
  const rooms = await screen.findByRole("region", { name: "Rooms" });
  await user.upload(within(rooms).getAllByLabelText("Add photos")[0], jpg("a.jpg"));
  await within(rooms).findByText("The file could not be uploaded");
  expect(screen.getByRole("button", { name: "Save draft" })).toBeDisabled();
  await user.click(screen.getByRole("button", { name: "Remove Kitchen" }));
  await user.click(within(screen.getByRole("dialog", { name: "Remove room?" })).getByRole("button", { name: "Remove room" }));
  await vi.waitFor(() => expect(screen.getByRole("button", { name: "Save draft" })).toBeEnabled());
  expect(screen.getByRole("button", { name: "Publish" })).toBeEnabled();
});

test("typing during a save is kept, and Publish waits for the save", async () => {
  signIn();
  const { saved } = editorServer(inspectionFixture());
  const held = gate();
  let puts = 0;
  server.use(
    http.put("*/api/v1/inspections/:id/draft", async ({ request }) => {
      puts += 1;
      const body = (await request.json()) as Body;
      saved.push(body);
      if (puts === 1) await held.opened;
      return HttpResponse.json(draftFixture({ revision: body.revision + 1, attendees: "Sam", content: reportContent(body.content) }));
    }),
  );
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1/report" });
  await user.type(await screen.findByLabelText("Who attended"), "Sam");
  await user.click(screen.getByRole("button", { name: "Save draft" }));
  await vi.waitFor(() => expect(saved).toHaveLength(1));
  expect(screen.getByRole("button", { name: "Publish" })).toBeDisabled();
  await user.type(screen.getByLabelText("Summary"), "All fine");
  held.open();
  expect(await screen.findByText("Draft saved")).toBeInTheDocument();
  expect(screen.getByLabelText("Summary")).toHaveValue("All fine");
  expect(screen.getByLabelText("Who attended")).toHaveValue("Sam");
  await vi.waitFor(() => expect(screen.getByRole("button", { name: "Publish" })).toBeEnabled());
  await user.click(screen.getByRole("button", { name: "Save draft" }));
  await vi.waitFor(() => expect(saved).toHaveLength(2));
  expect(saved[1]).toEqual(expect.objectContaining({ revision: 1, summary: "All fine" }));
});

function GoElsewhere() {
  const navigate = useNavigate();
  return (
    <button type="button" onClick={() => navigate("/inspections/ins-1")}>
      Go elsewhere
    </button>
  );
}

test("programmatic navigation and uploads in progress also ask before leaving", async () => {
  signIn();
  editorServer(inspectionFixture());
  vi.spyOn(s3Upload, "post").mockImplementation(() => new Promise(() => undefined));
  server.use(
    http.post("*/api/v1/inspections/:id/files/presign", () =>
      HttpResponse.json({ file_id: "f-1", upload: { url: "https://bucket.test/", fields: { key: "incoming/x" } }, max_bytes: 10485760 }),
    ),
  );
  const user = userEvent.setup();
  renderWithProviders(
    <>
      <GoElsewhere />
      <AppRoutes />
    </>,
    { route: "/inspections/ins-1/report" },
  );
  const rooms = await screen.findByRole("region", { name: "Rooms" });
  await user.upload(within(rooms).getAllByLabelText("Add photos")[0], jpg("a.jpg"));
  await user.click(screen.getByRole("link", { name: /Back/ }));
  await user.click(within(screen.getByRole("dialog", { name: "Leave without saving?" })).getByRole("button", { name: "Stay" }));
  await user.click(screen.getByRole("button", { name: "Go elsewhere" }));
  const dialog = screen.getByRole("dialog", { name: "Leave without saving?" });
  await user.click(within(dialog).getByRole("button", { name: "Leave" }));
  expect(await screen.findByRole("heading", { name: "INS-00001 · Routine inspection" })).toBeInTheDocument();
});

test("the browser back button asks before leaving unsaved changes", async () => {
  signIn();
  editorServer(inspectionFixture());
  server.use(http.get("*/api/v1/inspections/:id/reports", () => HttpResponse.json([])));
  window.history.replaceState(null, "", "/inspections/ins-1");
  window.history.pushState(null, "", "/inspections/ins-1/report");
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <ToastProvider>
        <AuthProvider>
          <BrowserRouter>
            <AppRoutes />
          </BrowserRouter>
        </AuthProvider>
      </ToastProvider>
    </QueryClientProvider>,
  );
  const user = userEvent.setup();
  await user.type(await screen.findByLabelText("Summary"), "Tidy");
  window.history.back();
  const dialog = await screen.findByRole("dialog", { name: "Leave without saving?" });
  await user.click(within(dialog).getByRole("button", { name: "Stay" }));
  expect(screen.getByLabelText("Summary")).toHaveValue("Tidy");
  expect(window.location.pathname).toBe("/inspections/ins-1/report");
  window.history.back();
  await user.click(within(await screen.findByRole("dialog", { name: "Leave without saving?" })).getByRole("button", { name: "Leave" }));
  expect(await screen.findByRole("heading", { name: "INS-00001 · Routine inspection" })).toBeInTheDocument();
  expect(window.location.pathname).toBe("/inspections/ins-1");
});

test("starting from the last report asks before replacing unsaved work and waits for uploads", async () => {
  signIn();
  editorServer(inspectionFixture(), draftFixture({ can_start_from_previous: true }));
  let asked = 0;
  server.use(
    http.post("*/api/v1/inspections/:id/draft/start-from-previous", () => {
      asked += 1;
      return HttpResponse.json(draftFixture({ revision: 1, content: reportContent({ rooms: [], meters: [] }) }));
    }),
    http.post("*/api/v1/inspections/:id/files/presign", () =>
      HttpResponse.json({ file_id: "f-1", upload: { url: "https://bucket.test/", fields: { key: "incoming/x" } }, max_bytes: 10485760 }),
    ),
  );
  const upload = gate();
  vi.spyOn(s3Upload, "post").mockImplementation(() => upload.opened.then(() => Promise.reject(new Error("network"))));
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1/report" });
  await user.type(await screen.findByLabelText("Summary"), "Tidy");
  await user.click(screen.getByRole("button", { name: "Start from the last report" }));
  const ask = screen.getByRole("dialog", { name: "Replace your unsaved changes?" });
  await user.click(within(ask).getByRole("button", { name: "Keep my changes" }));
  expect(asked).toBe(0);
  expect(screen.getByLabelText("Summary")).toHaveValue("Tidy");
  const rooms = screen.getByRole("region", { name: "Rooms" });
  await user.upload(within(rooms).getAllByLabelText("Add photos")[0], jpg("a.jpg"));
  expect(screen.getByRole("button", { name: "Start from the last report" })).toBeDisabled();
  upload.open();
  await user.click(await within(rooms).findByRole("button", { name: "Remove a.jpg" }));
  await vi.waitFor(() => expect(screen.getByRole("button", { name: "Start from the last report" })).toBeEnabled());
  await user.click(screen.getByRole("button", { name: "Start from the last report" }));
  await user.click(within(screen.getByRole("dialog", { name: "Replace your unsaved changes?" })).getByRole("button", { name: "Replace" }));
  await vi.waitFor(() => expect(asked).toBe(1));
});

test("a saved draft is shown again after leaving and coming back", async () => {
  signIn();
  const { saved } = editorServer(inspectionFixture());
  server.use(http.get("*/api/v1/inspections/:id/reports", () => HttpResponse.json([])));
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1/report" });
  await user.type(await screen.findByLabelText("Date carried out"), "2026-12-01");
  await user.click(screen.getByRole("button", { name: "Save draft" }));
  expect(await screen.findByText("Draft saved")).toBeInTheDocument();
  await user.click(screen.getByRole("link", { name: /Back/ }));
  await user.click(await screen.findByRole("link", { name: /Write report|Edit draft/ }));
  await vi.waitFor(() => expect(screen.getByLabelText("Date carried out")).toHaveValue("2026-12-01"));
  await user.type(screen.getByLabelText("Who attended"), "Sam");
  await user.click(screen.getByRole("button", { name: "Save draft" }));
  await vi.waitFor(() => expect(saved[1]?.revision).toBe(1));
});

const READY = draftFixture({
  revision: 3,
  conducted_on: "2026-12-01",
  content: reportContent({ rooms: [{ id: "00000000-0000-4000-8000-000000000001", name: "Kitchen", condition: "good", notes: "", inventory_changes: "", photo_ids: [], observations: [] }], meters: [] }),
});

test("a conflict on publishing is shown inside the publish dialog", async () => {
  signIn();
  editorServer(inspectionFixture(), READY);
  server.use(
    http.post("*/api/v1/inspections/:id/reports", () =>
      HttpResponse.json({ type: "conflict", title: "Conflict", status: 409, detail: "This draft was changed by someone else. Reload to see the latest version." }, { status: 409 }),
    ),
  );
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1/report" });
  await user.click(await screen.findByRole("button", { name: "Publish" }));
  const dialog = screen.getByRole("dialog", { name: "Publish version 1?" });
  await user.click(within(dialog).getByRole("button", { name: "Publish version 1" }));
  expect(await within(dialog).findByText("This draft was changed by someone else. Reload to see the latest version.")).toBeInTheDocument();
});

test("when the server asks what changed, the publish dialog lets the person say", async () => {
  signIn();
  editorServer(inspectionFixture(), READY);
  const sent: unknown[] = [];
  server.use(
    http.post("*/api/v1/inspections/:id/reports", async ({ request }) => {
      const body = (await request.json()) as { change_note: string };
      sent.push(body);
      if (body.change_note === "")
        return HttpResponse.json(
          { type: "validation", title: "Invalid", status: 422, errors: [{ loc: ["body", "change_note"], msg: "Say what changed in this version" }] },
          { status: 422 },
        );
      return HttpResponse.json({}, { status: 201 });
    }),
  );
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1/report" });
  await user.click(await screen.findByRole("button", { name: "Publish" }));
  await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Publish version 1" }));
  const dialog = await screen.findByRole("dialog", { name: "Publish a new version?" });
  expect(await within(dialog).findByText("Say what changed in this version")).toBeInTheDocument();
  await user.type(within(dialog).getByLabelText(/What changed\?/), "Second visit");
  await user.click(within(dialog).getByRole("button", { name: "Publish new version" }));
  expect(await screen.findByRole("heading", { name: "INS-00001 · Routine inspection" })).toBeInTheDocument();
  expect(sent).toHaveLength(2);
});

function browserEditor() {
  window.history.replaceState(null, "", "/inspections/ins-1");
  window.history.pushState(null, "", "/inspections/ins-1/report");
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <ToastProvider>
        <AuthProvider>
          <BrowserRouter>
            <AppRoutes />
          </BrowserRouter>
        </AuthProvider>
      </ToastProvider>
    </QueryClientProvider>,
  );
}

test("going back, then forward again, keeps the guard on", async () => {
  signIn();
  editorServer(inspectionFixture());
  server.use(http.get("*/api/v1/inspections/:id/reports", () => HttpResponse.json([])));
  browserEditor();
  const user = userEvent.setup();
  await user.type(await screen.findByLabelText("Summary"), "Tidy");
  window.history.back();
  expect(await screen.findByRole("dialog", { name: "Leave without saving?" })).toBeInTheDocument();
  window.history.forward(); // back onto the guard: the same as Stay
  await vi.waitFor(() => expect(screen.queryByRole("dialog", { name: "Leave without saving?" })).toBeNull());
  expect(window.location.pathname).toBe("/inspections/ins-1/report");
  window.history.back();
  await user.click(within(await screen.findByRole("dialog", { name: "Leave without saving?" })).getByRole("button", { name: "Leave" }));
  expect(await screen.findByRole("heading", { name: "INS-00001 · Routine inspection" })).toBeInTheDocument();
  expect(window.location.pathname).toBe("/inspections/ins-1");
});

test("the draft cannot be edited while the last report is being copied in", async () => {
  signIn();
  editorServer(inspectionFixture(), draftFixture({ can_start_from_previous: true }));
  const copied = gate();
  server.use(
    http.post("*/api/v1/inspections/:id/draft/start-from-previous", async () => {
      await copied.opened;
      return HttpResponse.json(draftFixture({ revision: 1, summary: "From the last report", content: reportContent({ rooms: [], meters: [] }) }));
    }),
  );
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1/report" });
  await user.click(await screen.findByRole("button", { name: "Start from the last report" }));
  const summary = screen.getByLabelText("Summary");
  await vi.waitFor(() => expect(summary).toBeDisabled());
  expect(screen.getByRole("button", { name: "Add room" })).toBeDisabled();
  expect(screen.getByRole("button", { name: "Save draft" })).toBeDisabled();
  copied.open();
  await vi.waitFor(() => expect(screen.getByLabelText("Summary")).toBeEnabled());
  expect(screen.getByLabelText("Summary")).toHaveValue("From the last report");
});

test("Reload asks first while photos are still uploading", async () => {
  signIn();
  let reads = 0;
  server.use(
    http.get("*/api/v1/inspections/:id", () => HttpResponse.json(inspectionFixture())),
    http.get("*/api/v1/inspections/:id/draft", () => {
      reads += 1;
      return HttpResponse.json(draftFixture({ revision: reads }));
    }),
    http.put("*/api/v1/inspections/:id/draft", () =>
      HttpResponse.json(
        { type: "conflict", title: "Conflict", status: 409, detail: "This draft was changed by someone else. Reload to see the latest version." },
        { status: 409 },
      ),
    ),
    http.post("*/api/v1/inspections/:id/files/presign", () =>
      HttpResponse.json({ file_id: "f-1", upload: { url: "https://bucket.test/", fields: { key: "incoming/x" } }, max_bytes: 10485760 }),
    ),
  );
  vi.spyOn(s3Upload, "post").mockImplementation(() => new Promise(() => undefined));
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/inspections/ins-1/report" });
  await user.click(await screen.findByRole("button", { name: "Save draft" }));
  expect(await screen.findByText("This draft was changed by someone else. Reload to see the latest version.")).toBeInTheDocument();
  const rooms = screen.getByRole("region", { name: "Rooms" });
  await user.upload(within(rooms).getAllByLabelText("Add photos")[0], jpg("a.jpg"));
  await user.click(screen.getByRole("button", { name: "Reload" }));
  const ask = screen.getByRole("dialog", { name: "Reload the draft?" });
  expect(ask).toHaveTextContent("Photos that are still uploading will be lost.");
  await user.click(within(ask).getByRole("button", { name: "Keep editing" }));
  expect(reads).toBe(1);
});
