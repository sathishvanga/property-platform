import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { s3Upload } from "@/pages/listings/upload";
import { AppRoutes } from "@/routes";
import { PROPERTY_LIST, TENANCY_LIST, evidenceFixture, issueFixture, issueItemFixture, meFixture, type Role } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

function signIn(role: Role) {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))));
}

afterEach(() => vi.restoreAllMocks());

test("the list shows open issues and filters them", async () => {
  signIn("agency_staff");
  const asked: URLSearchParams[] = [];
  server.use(
    http.get("*/api/v1/properties", () => HttpResponse.json({ items: PROPERTY_LIST, next_cursor: null })),
    http.get("*/api/v1/issues", ({ request }) => {
      asked.push(new URL(request.url).searchParams);
      return HttpResponse.json({ items: [issueItemFixture({ priority: "urgent", status: "in_progress" })], next_cursor: null });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/issues" });
  const row = await screen.findByRole("link", { name: /ISS-00001 · Leak under the kitchen sink/ });
  expect(within(row).getByText("In progress")).toBeInTheDocument();
  expect(within(row).getByText("Plumbing and water · Urgent priority · Updated 14 Jan 2027")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Record an issue" })).toHaveAttribute("href", "/issues/new");
  expect(asked[0].get("open")).toBe("true");
  await userEvent.click(screen.getByLabelText("Assigned to me"));
  await vi.waitFor(() => expect(asked.at(-1)?.get("handler")).toBe("me"));
  await userEvent.click(screen.getByLabelText("Open only"));
  await vi.waitFor(() => expect(asked.at(-1)?.get("open")).toBe("false"));
  await userEvent.selectOptions(screen.getByLabelText("Priority"), "urgent");
  await vi.waitFor(() => expect(asked.at(-1)?.get("priority")).toBe("urgent"));
});

test("tenants see no priority or property filter and an empty state", async () => {
  signIn("tenant");
  server.use(http.get("*/api/v1/issues", () => HttpResponse.json({ items: [], next_cursor: null })));
  renderWithProviders(<AppRoutes />, { route: "/issues" });
  expect(await screen.findByText("No issues reported")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Report an issue" })).toBeInTheDocument();
  expect(screen.queryByLabelText("Priority")).toBeNull();
  expect(screen.queryByLabelText("Property")).toBeNull();
  expect(screen.queryByLabelText("Assigned to me")).toBeNull();
});

test("people without issues.view are refused", async () => {
  signIn("applicant");
  renderWithProviders(<AppRoutes />, { route: "/issues" });
  expect(await screen.findByRole("heading", { name: "You don't have access to this page" })).toBeInTheDocument();
});

test("a tenant reports an issue with a photo and sees the confirmation", async () => {
  signIn("tenant");
  vi.spyOn(s3Upload, "post").mockImplementation(async (_upload, _file, onProgress) => {
    onProgress(100);
  });
  let presigned: unknown = null;
  let sent: unknown = null;
  server.use(
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: TENANCY_LIST.slice(0, 1), next_cursor: null })),
    http.post("*/api/v1/issues/files/presign", async ({ request }) => {
      presigned = await request.json();
      return HttpResponse.json({ file_id: "f-leak", upload: { url: "https://bucket.test/", fields: { key: "incoming/x" } }, max_bytes: 10485760 });
    }),
    http.post("*/api/v1/evidence/:id/confirm", () => HttpResponse.json(evidenceFixture({ scan_status: "pending" }))),
    http.post("*/api/v1/issues", async ({ request }) => {
      sent = await request.json();
      return HttpResponse.json(issueFixture(), { status: 201 });
    }),
  );
  const user = userEvent.setup({ applyAccept: false });
  renderWithProviders(<AppRoutes />, { route: "/issues/new" });
  expect(await screen.findByRole("heading", { name: "Report an issue" })).toBeInTheDocument();
  expect(screen.getByRole("note")).toHaveTextContent("Your agent arranges any repair. This app records your report and their updates.");
  expect(screen.queryByLabelText("Tenancy")).toBeNull();
  const picker = screen.getByLabelText("Add photos or files");
  expect(picker).toHaveAttribute("accept", "image/jpeg,image/png,image/webp,application/pdf");
  await user.upload(picker, [new File(["jpg"], "leak.jpg", { type: "image/jpeg" }), new File(["x"], "notes.docx", { type: "application/msword" })]);
  expect(screen.getByRole("alert")).toHaveTextContent("notes.docx: Attach a photo (JPEG, PNG or WebP) or a PDF");
  const attached = await screen.findByRole("list", { name: "Attached files" });
  expect(await within(attached).findByText("Checking file")).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Submit issue" }));
  expect(await screen.findByText("Choose a category")).toBeInTheDocument();
  expect(screen.getByText("Enter a short summary of up to 120 characters")).toBeInTheDocument();
  await user.selectOptions(screen.getByLabelText(/Category/), "plumbing");
  await user.type(screen.getByLabelText(/Short summary/), "Leak under the kitchen sink");
  await user.type(screen.getByLabelText(/What is the problem/), "Water drips from the trap.");
  await user.click(screen.getByRole("button", { name: "Submit issue" }));
  expect(await screen.findByRole("heading", { name: "Issue ISS-00001 received" })).toBeInTheDocument();
  expect(screen.getByText(/We have let your agent know. You can follow its progress here./)).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "View issue" })).toHaveAttribute("href", "/issues/i-leak");
  expect(presigned).toEqual({ tenancy_id: TENANCY_LIST[0].id, filename: "leak.jpg", size_bytes: 3 });
  expect(sent).toEqual({
    tenancy_id: TENANCY_LIST[0].id,
    category: "plumbing",
    title: "Leak under the kitchen sink",
    description: "Water drips from the trap.",
    file_ids: ["f-leak"],
  });
});

test("the managing side records an issue against a property and opens it", async () => {
  signIn("agency_admin");
  let sent: unknown = null;
  server.use(
    http.get("*/api/v1/properties", () => HttpResponse.json({ items: PROPERTY_LIST, next_cursor: null })),
    http.post("*/api/v1/issues", async ({ request }) => {
      sent = await request.json();
      return HttpResponse.json(issueFixture({ id: "i-new" }), { status: 201 });
    }),
    http.get("*/api/v1/issues/:id", () => HttpResponse.json(issueFixture({ id: "i-new" }))),
    http.get("*/api/v1/issues/:id/updates", () => HttpResponse.json({ items: [], next_cursor: null })),
  );
  renderWithProviders(<AppRoutes />, { route: "/issues/new" });
  await userEvent.click(await screen.findByRole("button", { name: "Submit issue" }));
  expect(await screen.findByText("Choose a property")).toBeInTheDocument();
  await userEvent.selectOptions(screen.getByLabelText(/^Property/), PROPERTY_LIST[0].id);
  await userEvent.selectOptions(screen.getByLabelText(/Category/), "heating");
  await userEvent.type(screen.getByLabelText(/Short summary/), "No hot water");
  await userEvent.type(screen.getByLabelText(/What is the problem/), "Boiler shows an error.");
  await userEvent.click(screen.getByRole("button", { name: "Submit issue" }));
  await vi.waitFor(() =>
    expect(sent).toEqual({ property_id: PROPERTY_LIST[0].id, category: "heating", title: "No hot water", description: "Boiler shows an error.", file_ids: [] }),
  );
  expect(await screen.findByRole("heading", { name: /ISS-00001 · Leak under the kitchen sink/ })).toBeInTheDocument();
});

test("server field errors show on the form", async () => {
  signIn("tenant");
  server.use(
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: TENANCY_LIST.slice(0, 1), next_cursor: null })),
    http.post("*/api/v1/issues", () =>
      HttpResponse.json(
        { type: "validation-error", title: "Check the form", status: 422, errors: [{ loc: ["body", "tenancy_id"], msg: "This tenancy is not active, so you cannot add to it" }] },
        { status: 422 },
      ),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/issues/new" });
  await userEvent.selectOptions(await screen.findByLabelText(/Category/), "gas");
  await userEvent.type(screen.getByLabelText(/Short summary/), "Gas smell");
  await userEvent.type(screen.getByLabelText(/What is the problem/), "In the hall.");
  await userEvent.click(screen.getByRole("button", { name: "Submit issue" }));
  expect(await screen.findByText("This tenancy is not active, so you cannot add to it")).toBeInTheDocument();
});

const TENANT_MOCKS = () =>
  server.use(
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: TENANCY_LIST.slice(0, 1), next_cursor: null })),
    http.post("*/api/v1/issues/files/presign", () =>
      HttpResponse.json({ file_id: "f-leak", upload: { url: "https://bucket.test/", fields: { key: "incoming/x" } }, max_bytes: 10485760 }),
    ),
  );

async function fillTenantForm(user: ReturnType<typeof userEvent.setup>) {
  await user.selectOptions(await screen.findByLabelText(/Category/), "plumbing");
  await user.type(screen.getByLabelText(/Short summary/), "Leak under the kitchen sink");
  await user.type(screen.getByLabelText(/What is the problem/), "Water drips from the trap.");
}

test("a rejected file blocks submit until it is removed", async () => {
  signIn("tenant");
  vi.spyOn(s3Upload, "post").mockImplementation(async (_u, _f, onProgress) => onProgress(100));
  TENANT_MOCKS();
  server.use(http.post("*/api/v1/evidence/:id/confirm", () => HttpResponse.json(evidenceFixture({ scan_status: "infected" }))));
  const user = userEvent.setup({ applyAccept: false });
  renderWithProviders(<AppRoutes />, { route: "/issues/new" });
  await fillTenantForm(user);
  await user.upload(screen.getByLabelText("Add photos or files"), new File(["jpg"], "leak.jpg", { type: "image/jpeg" }));
  const list = await screen.findByRole("list", { name: "Attached files" });
  expect(await within(list).findByText("This file could not be accepted")).toBeInTheDocument();
  const submit = screen.getByRole("button", { name: "Submit issue" });
  expect(submit).toBeDisabled();
  expect(submit).toHaveAccessibleDescription(/remove any that failed/);
  await user.click(screen.getByRole("button", { name: "Remove leak.jpg" }));
  expect(screen.getByRole("button", { name: "Submit issue" })).toBeEnabled();
});

test("a failed upload blocks submit until it is removed", async () => {
  signIn("tenant");
  vi.spyOn(s3Upload, "post").mockRejectedValue(new Error("network"));
  TENANT_MOCKS();
  const user = userEvent.setup({ applyAccept: false });
  renderWithProviders(<AppRoutes />, { route: "/issues/new" });
  await fillTenantForm(user);
  await user.upload(screen.getByLabelText("Add photos or files"), new File(["jpg"], "leak.jpg", { type: "image/jpeg" }));
  await vi.waitFor(() => expect(screen.getByRole("button", { name: "Submit issue" })).toBeDisabled());
  await user.click(screen.getByRole("button", { name: "Remove leak.jpg" }));
  expect(screen.getByRole("button", { name: "Submit issue" })).toBeEnabled();
});

test("the file count and size limits are refused with their messages", async () => {
  signIn("tenant");
  vi.spyOn(s3Upload, "post").mockImplementation(async (_u, _f, onProgress) => onProgress(100));
  TENANT_MOCKS();
  server.use(http.post("*/api/v1/evidence/:id/confirm", () => HttpResponse.json(evidenceFixture({ scan_status: "pending" }))));
  const user = userEvent.setup({ applyAccept: false });
  renderWithProviders(<AppRoutes />, { route: "/issues/new" });
  const picker = await screen.findByLabelText("Add photos or files");
  const big = new File(["x"], "huge.jpg", { type: "image/jpeg" });
  Object.defineProperty(big, "size", { value: 10 * 1024 * 1024 + 1 });
  await user.upload(picker, big);
  expect(screen.getByRole("alert")).toHaveTextContent("huge.jpg: Each file must be 10 MB or smaller");
  const six = Array.from({ length: 6 }, (_, i) => new File(["x"], `p${i}.jpg`, { type: "image/jpeg" }));
  await user.upload(picker, six);
  expect(screen.getByRole("alert")).toHaveTextContent("You can attach up to 5 files at a time");
  expect(within(await screen.findByRole("list", { name: "Attached files" })).getAllByRole("listitem")).toHaveLength(5);
});

test("a landlord cannot report an issue", async () => {
  signIn("landlord");
  server.use(http.get("*/api/v1/properties", () => HttpResponse.json({ items: PROPERTY_LIST, next_cursor: null })));
  server.use(http.get("*/api/v1/issues", () => HttpResponse.json({ items: [], next_cursor: null })));
  const list = renderWithProviders(<AppRoutes />, { route: "/issues" });
  await screen.findByText(/No (open )?issues/);
  expect(screen.queryByRole("link", { name: /Report an issue|Record an issue/ })).toBeNull();
  list.unmount();
  renderWithProviders(<AppRoutes />, { route: "/issues/new" });
  expect(await screen.findByRole("heading", { name: "You don't have access to this page" })).toBeInTheDocument();
});
