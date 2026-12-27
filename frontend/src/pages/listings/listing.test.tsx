import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { ALDER, listingFixture, meFixture, PHOTO_1, PHOTO_2, type Role, type Schemas } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";
import { s3Upload, UploadError } from "./upload";

afterEach(() => vi.restoreAllMocks());

function setup(role: Role, listing: Schemas["ListingOut"] | null) {
  const state = { listing };
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))),
    http.get("*/api/v1/properties/p-alder", () => HttpResponse.json(ALDER)),
    http.get("*/api/v1/listings", ({ request }) => {
      expect(new URL(request.url).searchParams.get("property_id")).toBe("p-alder");
      return HttpResponse.json({ items: state.listing ? [state.listing] : [], next_cursor: null });
    }),
  );
  return state;
}

test("tenants cannot open the listing editor", async () => {
  setup("tenant", null);
  renderWithProviders(<AppRoutes />, { route: "/properties/p-alder/listing" });
  expect(await screen.findByRole("heading", { name: "You don't have access to this page" })).toBeInTheDocument();
});

test("creates a draft listing after client-side validation", async () => {
  const state = setup("agency_staff", null);
  let body: unknown = null;
  server.use(
    http.post("*/api/v1/properties/p-alder/listing", async ({ request }) => {
      body = await request.json();
      state.listing = listingFixture({ photos: [] });
      return HttpResponse.json(state.listing, { status: 201 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-alder/listing" });
  expect(await screen.findByRole("heading", { level: 1, name: "Listing" })).toBeInTheDocument();
  expect(screen.getByText("15 Alder Court, London E14 9XY")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Create draft listing" }));
  expect(screen.getByLabelText("Headline")).toHaveFocus();
  expect(screen.getByLabelText("Rent (£)")).toHaveAccessibleDescription("Enter the rent in pounds, like 1450");
  expect(screen.getByLabelText("Available from")).toHaveAttribute("aria-invalid", "true");

  await userEvent.type(screen.getByLabelText("Headline"), "Bright two-bed flat near the river");
  await userEvent.type(screen.getByLabelText("Description"), "A bright flat with a balcony.");
  await userEvent.type(screen.getByLabelText("Area shown to applicants"), "Canary Wharf");
  await userEvent.type(screen.getByLabelText("Rent (£)"), "1,450");
  fireEvent.change(screen.getByLabelText("Available from"), { target: { value: "2027-01-15" } });
  await userEvent.click(screen.getByRole("button", { name: "Create draft listing" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Draft listing created");
  expect(body).toEqual({
    headline: "Bright two-bed flat near the river",
    description: "A bright flat with a balcony.",
    area_label: "Canary Wharf",
    rent_pence: 145000,
    rent_frequency: "monthly",
    deposit_pence: null,
    available_from: "2027-01-15",
    accepting_applications: true,
  });
  expect(await screen.findByRole("region", { name: "Photos" })).toBeInTheDocument();
  expect(screen.getByText("No photos yet. Add at least one before publishing.")).toBeInTheDocument();
});

test("edits a draft and shows publish refusals", async () => {
  setup("agency_admin", listingFixture());
  let patch: unknown = null;
  server.use(
    http.patch("*/api/v1/listings/l-alder", async ({ request }) => {
      patch = await request.json();
      return HttpResponse.json(listingFixture({ rent_pence: 150000 }));
    }),
    http.post("*/api/v1/listings/l-alder/publish", () =>
      HttpResponse.json({ type: "conflict", title: "Conflict", status: 409, detail: "the property is not vacant on the available date" }, { status: 409 }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-alder/listing" });
  const rent = await screen.findByLabelText("Rent (£)");
  expect(rent).toHaveValue("1450");
  await userEvent.clear(rent);
  await userEvent.type(rent, "1500");
  await userEvent.click(screen.getByRole("button", { name: "Save listing" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Listing saved");
  expect(patch).toMatchObject({ rent_pence: 150000, headline: "Bright two-bed flat near the river" });

  const status = screen.getByRole("region", { name: "Status" });
  expect(within(status).getByText("Draft")).toBeInTheDocument();
  await userEvent.click(within(status).getByRole("button", { name: "Publish listing" }));
  expect(await within(status).findByRole("alert")).toHaveTextContent("the property is not vacant on the available date");
});

test("published listing shows and copies the apply link, and can be closed", async () => {
  const user = userEvent.setup();
  const state = setup("agency_admin", listingFixture({ status: "published", published_at: "2026-12-10T09:00:00Z" }));
  let closed = false;
  server.use(
    http.post("*/api/v1/listings/l-alder/close", () => {
      closed = true;
      state.listing = null;
      return HttpResponse.json(listingFixture({ status: "closed" }));
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-alder/listing" });
  const status = await screen.findByRole("region", { name: "Status" });
  expect(within(status).getByText("Published")).toBeInTheDocument();
  expect(within(status).getByText("Published 10 Dec 2026")).toBeInTheDocument();
  const link = within(status).getByLabelText("Apply link") as HTMLInputElement;
  expect(link.value).toMatch(/\/apply\/k3J9xQ2mP0aZ$/);
  expect(link).toHaveAttribute("readonly");
  await user.click(within(status).getByRole("button", { name: "Copy apply link" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Apply link copied");
  expect(await navigator.clipboard.readText()).toBe(link.value);

  await user.click(within(status).getByRole("button", { name: "Close listing" }));
  const dialog = screen.getByRole("dialog", { name: "Close this listing?" });
  await user.click(within(dialog).getByRole("button", { name: "Close listing" }));
  await vi.waitFor(() => expect(closed).toBe(true));
  expect(await screen.findByRole("button", { name: "Create draft listing" })).toBeInTheDocument();
});

test("uploads a photo with progress and completes it", async () => {
  const user = userEvent.setup();
  const state = setup("agency_admin", listingFixture({ photos: [PHOTO_1] }));
  const post = vi.spyOn(s3Upload, "post").mockImplementation(async (_upload, _file, onProgress) => {
    onProgress(40);
    onProgress(100);
  });
  let completed = false;
  const photo3: Schemas["PhotoOut"] = { ...PHOTO_2, id: "ph-3", position: 1 };
  server.use(
    http.post("*/api/v1/listings/l-alder/photos", () =>
      HttpResponse.json({ photo_id: "ph-3", upload: { url: "https://bucket.test/", fields: { key: "uploads/a/ph-3" } } }, { status: 201 }),
    ),
    http.post("*/api/v1/listings/l-alder/photos/ph-3/complete", () => {
      completed = true;
      state.listing = listingFixture({ photos: [PHOTO_1, photo3] });
      return HttpResponse.json(photo3);
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-alder/listing" });
  await user.upload(await screen.findByLabelText("Add photos"), new File(["x"], "kitchen.jpg", { type: "image/jpeg" }));
  expect(await screen.findByText("Uploaded")).toBeInTheDocument();
  expect(post).toHaveBeenCalledWith({ url: "https://bucket.test/", fields: { key: "uploads/a/ph-3" } }, expect.any(File), expect.any(Function));
  expect(completed).toBe(true);
  expect(await screen.findByRole("img", { name: "Photo 2" })).toHaveAttribute("src", PHOTO_2.thumb_url);
});

test("rejects wrong types and oversized files before calling the API", async () => {
  const user = userEvent.setup({ applyAccept: false });
  setup("agency_admin", listingFixture());
  const post = vi.spyOn(s3Upload, "post");
  renderWithProviders(<AppRoutes />, { route: "/properties/p-alder/listing" });
  const big = new File(["x"], "huge.jpg", { type: "image/jpeg" });
  Object.defineProperty(big, "size", { value: 10485761 });
  await user.upload(await screen.findByLabelText("Add photos"), [new File(["x"], "notes.pdf", { type: "application/pdf" }), big]);
  const alerts = await screen.findAllByRole("alert");
  expect(alerts.map((a) => a.textContent)).toEqual([
    "notes.pdf: Only JPEG, PNG or WebP images can be uploaded.",
    "huge.jpg: This file is larger than 10 MB.",
  ]);
  expect(post).not.toHaveBeenCalled();
});

test("an invalid image reported by the server is shown against the file", async () => {
  const user = userEvent.setup();
  setup("agency_admin", listingFixture());
  vi.spyOn(s3Upload, "post").mockResolvedValue(undefined);
  server.use(
    http.post("*/api/v1/listings/l-alder/photos", () =>
      HttpResponse.json({ photo_id: "ph-9", upload: { url: "https://bucket.test/", fields: {} } }, { status: 201 }),
    ),
    http.post("*/api/v1/listings/l-alder/photos/ph-9/complete", () =>
      HttpResponse.json({ type: "validation-error", title: "Invalid image", status: 422 }, { status: 422 }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-alder/listing" });
  await user.upload(await screen.findByLabelText("Add photos"), new File(["x"], "fake.png", { type: "image/png" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("fake.png: This file isn't a valid JPEG, PNG or WebP image.");
});

test("photos are reordered with buttons and deleted after confirmation", async () => {
  setup("agency_admin", listingFixture());
  let order: unknown = null;
  let deleted = "";
  server.use(
    http.put("*/api/v1/listings/l-alder/photos/order", async ({ request }) => {
      order = await request.json();
      return HttpResponse.json(listingFixture({ photos: [{ ...PHOTO_2, position: 0 }, { ...PHOTO_1, position: 1 }] }));
    }),
    http.delete("*/api/v1/listings/l-alder/photos/:photoId", ({ params }) => {
      deleted = String(params.photoId);
      return new HttpResponse(null, { status: 204 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-alder/listing" });
  expect(await screen.findByRole("button", { name: "Move photo 1 earlier" })).toHaveAttribute("aria-disabled", "true");
  expect(screen.getByRole("button", { name: "Move photo 2 later" })).toHaveAttribute("aria-disabled", "true");
  await userEvent.click(screen.getByRole("button", { name: "Move photo 2 earlier" }));
  await vi.waitFor(() => expect(order).toEqual({ photo_ids: ["ph-2", "ph-1"] }));
  await userEvent.click(screen.getByRole("button", { name: "Delete photo 1" }));
  await userEvent.click(within(screen.getByRole("dialog", { name: "Delete this photo?" })).getByRole("button", { name: "Delete photo" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Photo deleted");
  expect(deleted).toBe("ph-1");
});

test("property detail shows the listing card to agency users", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("agency_admin"))),
    http.get("*/api/v1/properties/p-alder", () => HttpResponse.json(ALDER)),
    http.get("*/api/v1/listings", () => HttpResponse.json({ items: [listingFixture({ status: "published" })], next_cursor: null })),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-alder?section=letting" });
  const card = await screen.findByRole("region", { name: "Listing" });
  expect(await within(card).findByText("Published")).toBeInTheDocument();
  expect(within(card).getByText("£1,450 / month")).toBeInTheDocument();
  expect(within(card).getByRole("link", { name: "Manage listing" })).toHaveAttribute("href", "/properties/p-alder/listing");
});
test("a rejected photo is flagged, cannot be moved and does not count towards the limit", async () => {
  const rejected: Schemas["PhotoOut"] = { ...PHOTO_2, status: "rejected", thumb_url: null, large_url: null };
  setup("agency_admin", listingFixture({ photos: [PHOTO_1, rejected] }));
  renderWithProviders(<AppRoutes />, { route: "/properties/p-alder/listing" });
  expect(await screen.findByText("Rejected")).toBeInTheDocument();
  expect(screen.getByText("This photo was rejected. Delete it and upload a valid image.")).toBeInTheDocument();
  expect(screen.getByText(/^1 of 20\./)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Move photo 2 earlier" })).not.toBeInTheDocument();
});

test("a closed listing is not editable: the editor offers a new draft", async () => {
  setup("agency_admin", listingFixture({ status: "closed" }));
  server.use(
    http.get("*/api/v1/listings", () => HttpResponse.json({ items: [listingFixture({ status: "closed" })], next_cursor: null })),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-alder/listing" });
  expect(await screen.findByRole("button", { name: "Create draft listing" })).toBeInTheDocument();
  expect(screen.queryByLabelText("Add photos")).not.toBeInTheDocument();
});

function photoHandlers(calls: string[], photoId = "ph-9", complete?: () => Response | ReturnType<typeof HttpResponse.json>) {
  server.use(
    http.post("*/api/v1/listings/l-alder/photos", () => {
      calls.push("presign");
      return HttpResponse.json({ photo_id: photoId, upload: { url: "https://bucket.test/", fields: {} } }, { status: 201 });
    }),
    http.post(`*/api/v1/listings/l-alder/photos/${photoId}/complete`, () => {
      calls.push("complete");
      return complete ? complete() : HttpResponse.json({ ...PHOTO_2, id: photoId });
    }),
  );
}

test("uploads run presign, then S3, then complete, and progress is shown", async () => {
  const user = userEvent.setup();
  setup("agency_admin", listingFixture());
  const calls: string[] = [];
  photoHandlers(calls);
  let finish: () => void = () => {};
  vi.spyOn(s3Upload, "post").mockImplementation(
    (_u, _f, onProgress) =>
      new Promise<void>((resolve) => {
        calls.push("s3");
        onProgress(40);
        finish = resolve;
      }),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-alder/listing" });
  await user.upload(await screen.findByLabelText("Add photos"), new File(["x"], "a.jpg", { type: "image/jpeg" }));
  const bar = await screen.findByRole("progressbar", { name: "Uploading a.jpg" });
  expect(bar).toHaveAttribute("value", "40");
  expect(screen.getByText("40%")).toBeInTheDocument();
  finish();
  expect(await screen.findByText("Uploaded")).toBeInTheDocument();
  expect(calls).toEqual(["presign", "s3", "complete"]);
});

test("a failed S3 upload is shown against the file and complete is not called", async () => {
  const user = userEvent.setup();
  setup("agency_admin", listingFixture());
  const calls: string[] = [];
  photoHandlers(calls);
  vi.spyOn(s3Upload, "post").mockRejectedValue(new UploadError("upload failed"));
  renderWithProviders(<AppRoutes />, { route: "/properties/p-alder/listing" });
  await user.upload(await screen.findByLabelText("Add photos"), new File(["x"], "a.jpg", { type: "image/jpeg" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("a.jpg: The upload failed. Please try again.");
  expect(calls).toEqual(["presign"]);
});

test("a second batch chosen during an upload keeps the first rows and their errors", async () => {
  const user = userEvent.setup();
  setup("agency_admin", listingFixture());
  const calls: string[] = [];
  photoHandlers(calls);
  let fail: (e: Error) => void = () => {};
  const post = vi.spyOn(s3Upload, "post");
  post.mockImplementationOnce(() => new Promise<void>((_r, reject) => (fail = reject)));
  post.mockResolvedValue(undefined);
  renderWithProviders(<AppRoutes />, { route: "/properties/p-alder/listing" });
  const input = await screen.findByLabelText("Add photos");
  await user.upload(input, new File(["x"], "first.jpg", { type: "image/jpeg" }));
  await screen.findByRole("progressbar", { name: "Uploading first.jpg" });
  await user.upload(input, new File(["x"], "second.jpg", { type: "image/jpeg" }));
  expect(screen.getByText("first.jpg")).toBeInTheDocument();
  expect(screen.getByText("second.jpg")).toBeInTheDocument();
  fail(new UploadError("boom"));
  expect(await screen.findByRole("alert")).toHaveTextContent("first.jpg: The upload failed. Please try again.");
});

test("a 422 from the presign step is not reported as an invalid image", async () => {
  const user = userEvent.setup();
  setup("agency_admin", listingFixture());
  server.use(
    http.post("*/api/v1/listings/l-alder/photos", () =>
      HttpResponse.json({ type: "validation-error", title: "Too many photos", status: 422, detail: "A listing can have at most 20 photos" }, { status: 422 }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-alder/listing" });
  await user.upload(await screen.findByLabelText("Add photos"), new File(["x"], "a.jpg", { type: "image/jpeg" }));
  const alert = await screen.findByRole("alert");
  expect(alert).not.toHaveTextContent("valid JPEG");
  expect(alert).toHaveTextContent("A listing can have at most 20 photos");
});

test("the 20 photo cap disables the input and shows why", async () => {
  const photos = Array.from({ length: 20 }, (_, i): Schemas["PhotoOut"] => ({ ...PHOTO_1, id: `ph-${i}`, position: i }));
  setup("agency_admin", listingFixture({ photos }));
  renderWithProviders(<AppRoutes />, { route: "/properties/p-alder/listing" });
  expect(await screen.findByLabelText("Add photos")).toBeDisabled();
  expect(screen.getByText("This listing has the maximum of 20 photos.")).toBeInTheDocument();
});

test("files beyond the cap are refused with a message", async () => {
  const user = userEvent.setup();
  const many = Array.from({ length: 19 }, (_, i): Schemas["PhotoOut"] => ({ ...PHOTO_1, id: `ph-${i}`, position: i }));
  setup("agency_admin", listingFixture({ photos: many }));
  const calls: string[] = [];
  photoHandlers(calls);
  vi.spyOn(s3Upload, "post").mockResolvedValue(undefined);
  renderWithProviders(<AppRoutes />, { route: "/properties/p-alder/listing" });
  await user.upload(await screen.findByLabelText("Add photos"), [
    new File(["x"], "one.jpg", { type: "image/jpeg" }),
    new File(["x"], "two.jpg", { type: "image/jpeg" }),
  ]);
  expect(await screen.findByText("two.jpg: A listing can have at most 20 photos.")).toBeInTheDocument();
  expect(calls.filter((c) => c === "presign")).toHaveLength(1);
});

test("a pending photo is labelled so it can be deleted and retried", async () => {
  const pending: Schemas["PhotoOut"] = { ...PHOTO_2, status: "pending", thumb_url: null, large_url: null };
  setup("agency_admin", listingFixture({ photos: [PHOTO_1, pending] }));
  renderWithProviders(<AppRoutes />, { route: "/properties/p-alder/listing" });
  expect(await screen.findByText("Processing or failed - delete it to retry")).toBeInTheDocument();
});

test("publishing succeeds and shows the apply link", async () => {
  const state = setup("agency_admin", listingFixture());
  server.use(
    http.post("*/api/v1/listings/l-alder/publish", () => {
      state.listing = listingFixture({ status: "published", published_at: "2026-12-10T09:00:00Z" });
      return HttpResponse.json(state.listing);
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-alder/listing" });
  await userEvent.click(await screen.findByRole("button", { name: "Publish listing" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Listing published");
  expect(await screen.findByLabelText("Apply link")).toBeInTheDocument();
});

test("a publish refusal naming a missing photo is shown and the listing is refetched", async () => {
  const state = setup("agency_admin", listingFixture());
  let gets = 0;
  server.use(
    http.get("*/api/v1/listings", () => {
      gets += 1;
      return HttpResponse.json({ items: [state.listing], next_cursor: null });
    }),
    http.post("*/api/v1/listings/l-alder/publish", () => {
      state.listing = listingFixture({ photos: [PHOTO_1] });
      return HttpResponse.json(
        { type: "conflict", title: "Conflict", status: 409, detail: "photo ph-2 is missing from storage; delete it and upload it again" },
        { status: 409 },
      );
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-alder/listing" });
  await userEvent.click(await screen.findByRole("button", { name: "Publish listing" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("photo ph-2 is missing from storage");
  await vi.waitFor(() => expect(gets).toBe(2));
  await vi.waitFor(() => expect(screen.queryByRole("img", { name: "Photo 2" })).not.toBeInTheDocument());
});

test("closing succeeds with a toast and the dialog closes", async () => {
  const user = userEvent.setup();
  const state = setup("agency_admin", listingFixture({ status: "published", published_at: "2026-12-10T09:00:00Z" }));
  server.use(
    http.post("*/api/v1/listings/l-alder/close", () => {
      const closed = listingFixture({ status: "closed" });
      state.listing = null;
      return HttpResponse.json(closed);
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-alder/listing" });
  await user.click(await screen.findByRole("button", { name: "Close listing" }));
  await user.click(within(screen.getByRole("dialog", { name: "Close this listing?" })).getByRole("button", { name: "Close listing" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Listing closed");
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

test("a close refused because the listing is already closed shows the error and refetches", async () => {
  const user = userEvent.setup();
  const state = setup("agency_admin", listingFixture({ status: "published", published_at: "2026-12-10T09:00:00Z" }));
  server.use(
    http.post("*/api/v1/listings/l-alder/close", () => {
      state.listing = null;
      return HttpResponse.json({ type: "conflict", title: "Conflict", status: 409, detail: "This listing is closed" }, { status: 409 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-alder/listing" });
  await user.click(await screen.findByRole("button", { name: "Close listing" }));
  await user.click(within(screen.getByRole("dialog", { name: "Close this listing?" })).getByRole("button", { name: "Close listing" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("This listing is closed");
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(await screen.findByRole("button", { name: "Create draft listing" })).toBeInTheDocument();
});

test("reordering updates the rendered order, keeps focus on a move button and announces the move", async () => {
  const user = userEvent.setup();
  const state = setup("agency_admin", listingFixture());
  server.use(
    http.put("*/api/v1/listings/l-alder/photos/order", () => {
      state.listing = listingFixture({ photos: [{ ...PHOTO_2, position: 0 }, { ...PHOTO_1, position: 1 }] });
      return HttpResponse.json(state.listing);
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-alder/listing" });
  await user.click(await screen.findByRole("button", { name: "Move photo 2 earlier" }));
  await vi.waitFor(() => expect(screen.getAllByRole("img").map((i) => i.getAttribute("src"))).toEqual([PHOTO_2.thumb_url, PHOTO_1.thumb_url]));
  expect(screen.getByText("Photo moved to position 1 of 2")).toBeInTheDocument();
  await vi.waitFor(() => expect(document.activeElement).toHaveAccessibleName("Move photo 1 later"));
});

test("a failed reorder shows a toast and refetches", async () => {
  setup("agency_admin", listingFixture());
  server.use(
    http.put("*/api/v1/listings/l-alder/photos/order", () =>
      HttpResponse.json({ type: "conflict", title: "Conflict", status: 409, detail: "This listing is closed" }, { status: 409 }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-alder/listing" });
  await userEvent.click(await screen.findByRole("button", { name: "Move photo 2 earlier" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("This listing is closed");
});

test("a listing that fails to load is reported on the property card", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("agency_admin"))),
    http.get("*/api/v1/properties/p-alder", () => HttpResponse.json(ALDER)),
    http.get("*/api/v1/listings", () => HttpResponse.json({ type: "internal", title: "Server error", status: 500 }, { status: 500 })),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-alder?section=letting" });
  const card = await screen.findByRole("region", { name: "Listing" });
  expect(await within(card).findByText("Could not load the listing.")).toBeInTheDocument();
  expect(within(card).queryByText("No open listing.")).not.toBeInTheDocument();
});

test("the deposit is optional, checked as pounds and refused by the API over the England cap", async () => {
  setup("agency_staff", listingFixture({ deposit_pence: 150000 }));
  const bodies: unknown[] = [];
  server.use(
    http.patch("*/api/v1/listings/l-alder", async ({ request }) => {
      bodies.push(await request.json());
      return HttpResponse.json(
        {
          type: "validation-error",
          title: "Invalid request",
          status: 422,
          errors: [{ loc: ["body", "deposit_pence"], msg: "The deposit cannot be more than 5 weeks' rent (£1,673.07) for a property in England." }],
        },
        { status: 422 },
      );
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-alder/listing" });
  const deposit = await screen.findByLabelText("Deposit (£, optional)");
  expect(deposit).toHaveValue("1500");
  await userEvent.clear(deposit);
  await userEvent.type(deposit, "lots");
  await userEvent.click(screen.getByRole("button", { name: "Save listing" }));
  expect(await screen.findByLabelText("Deposit (£, optional)")).toHaveAccessibleDescription(
    expect.stringContaining("Enter the deposit in pounds, like 1500, or leave it empty"),
  );
  expect(bodies).toEqual([]);
  await userEvent.clear(deposit);
  await userEvent.type(deposit, "1,700");
  await userEvent.click(screen.getByRole("button", { name: "Save listing" }));
  expect(await screen.findByText("The deposit cannot be more than 5 weeks' rent (£1,673.07) for a property in England.")).toBeInTheDocument();
  expect(bodies).toHaveLength(1);
  expect(bodies[0]).toMatchObject({ deposit_pence: 170000 });
});

test("a listing taken down by the platform shows the banner and can still be edited", async () => {
  setup("agency_admin", listingFixture({ status: "published", moderation: { reason: "misleading", hidden_at: "2026-12-16T10:00:00Z" } }));
  renderWithProviders(<AppRoutes />, { route: "/properties/p-alder/listing" });
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Removed from the marketplace by the platform: Misleading information. Contact support to appeal.",
  );
  expect(screen.getByRole("button", { name: "Save listing" })).toBeEnabled();
});

test("a publish refusal about photos goes once a photo is ready", async () => {
  const user = userEvent.setup();
  const state = setup("agency_admin", listingFixture({ photos: [] }));
  vi.spyOn(s3Upload, "post").mockResolvedValue(undefined);
  server.use(
    http.post("*/api/v1/listings/l-alder/publish", () =>
      HttpResponse.json({ type: "conflict", title: "Conflict", status: 409, detail: "Add at least one photo before publishing" }, { status: 409 }),
    ),
    http.post("*/api/v1/listings/l-alder/photos", () =>
      HttpResponse.json({ photo_id: "ph-1", upload: { url: "https://bucket.test/", fields: {} } }, { status: 201 }),
    ),
    http.post("*/api/v1/listings/l-alder/photos/ph-1/complete", () => {
      state.listing = listingFixture({ photos: [PHOTO_1] });
      return HttpResponse.json(PHOTO_1);
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-alder/listing" });
  const status = await screen.findByRole("region", { name: "Status" });
  await user.click(within(status).getByRole("button", { name: "Publish listing" }));
  expect(await within(status).findByRole("alert")).toHaveTextContent("Add at least one photo before publishing");
  await user.upload(screen.getByLabelText("Add photos"), new File(["x"], "kitchen.jpg", { type: "image/jpeg" }));
  await vi.waitFor(() => expect(within(status).queryByRole("alert")).toBeNull());
});
